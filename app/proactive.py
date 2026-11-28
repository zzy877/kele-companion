"""主动联系引擎：事件判定 + 安静时段 + 频次上限 + 可选 webhook 推送。

设计原则
--------
频率靠**多种自然场景**堆出来，不是靠缩短同一种触发的间隔。
例如"他午休了""昨晚那件事他后来怎么样""他刚才情绪不太对"——
这些都是真实的关心理由，而不是定时问候。

为了不显得机械，加了两道闸：
  1. **两条消息之间至少间隔 min_gap_minutes**（默认 70 分钟）
  2. 每小时上限可配置（默认 2 条）
这样每天 6~10 次是分散在 8:00~23:00 的活跃时段里的，不会连续轰炸。
"""

from __future__ import annotations

import json
import threading
import time
import urllib.request
from datetime import date, datetime, timedelta

from .util_text import clip
from .util_time import as_local_text, humanize, iso, now, parse_iso
from . import entertainment

CHECK_INTERVAL_SECONDS = 20


def _aware(dt: datetime | None) -> datetime | None:
    """把时间统一成"带时区"，避免 naive 与 aware 相减报 TypeError。

    踩过的坑：now() 返回带时区的时间（+08:00），而数据库里早先写入的
    时间戳可能不带时区，两者相减会直接抛
    "can't subtract offset-naive and offset-aware datetimes"。
    只要存在一条历史数据就会崩，所以必须在比较前统一。
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.astimezone()
    return dt


class ProactiveEngine:
    """规则驱动的主动联系：不由模型自由决定何时发消息。"""

    def __init__(self, config, store, agent, broadcaster=None, speaker=None) -> None:
        self.config = config
        self.store = store
        self.agent = agent
        self.broadcaster = broadcaster
        # 出声函数：签名 (text) -> (bool, 说明)。由服务端注入，
        # 避免这里直接依赖语音模块（无头环境也能跑）。
        self.speaker = speaker
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._busy = threading.Lock()
        self._speak_lock = threading.Lock()
        self.last_result: dict | None = None
        self.last_voice_result: dict | None = None

    # -- 生命周期 -------------------------------------------------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="proactive", daemon=True)
        self._thread.start()
        print("[proactive] 主动联系引擎已启动（每 20 秒检查一次）")

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join()

    def _loop(self) -> None:
        # 启动后先等一会儿，避免刚打开就冒消息
        if self._stop.wait(8):
            return
        while not self._stop.is_set():
            try:
                self.tick()
                if not self.paused_by_user() and not self.is_quiet_now():
                    from . import companion_needs
                    companion_needs.notify(self.store,self.broadcaster)
            except Exception as exc:
                print(f"[proactive] 检查出错：{type(exc).__name__}: {exc}")
            if self._stop.wait(CHECK_INTERVAL_SECONDS):
                break

    # -- 规则 -----------------------------------------------------------
    def _settings(self) -> dict:
        return {
            "enabled": bool(self.config.get("proactive", "enabled", True)),
            "daily_limit": int(self.config.get("proactive", "daily_limit", 8)),
            "max_per_hour": int(self.config.get("proactive", "max_per_hour", 2)),
            "min_gap_minutes": int(self.config.get("proactive", "min_gap_minutes", 70)),
            "quiet_hours": self.config.get("proactive", "quiet_hours", [23, 8]),
            "inactivity_hours": float(self.config.get("proactive", "inactivity_hours", 20)),
            "reengage_hours": float(self.config.get("proactive", "reengage_hours", 2.5)),
            "reminder_lead_minutes": int(self.config.get("proactive", "reminder_lead_minutes", 30)),
            "morning": bool(self.config.get("proactive", "morning_greeting", True)),
            "evening": bool(self.config.get("proactive", "evening_greeting", True)),
            "mealtime": bool(self.config.get("proactive", "mealtime_checkin", True)),
            "winding_down": bool(self.config.get("proactive", "winding_down", True)),
            "followup": bool(self.config.get("proactive", "followup_enabled", True)),
            # 主动找他时是否也出声。少写这一项会导致界面上关不掉它。
            "voice_on_proactive": bool(
                self.config.get("proactive", "voice_on_proactive", True)),
            "random_enabled": bool(self.config.get("proactive", "random_enabled", False)),
            "webhook_url": self.config.get("proactive", "webhook_url", ""),
            "entertainment_enabled": bool(self.config.get("proactive", "entertainment_enabled", True)),
            "entertainment_interval_minutes": int(self.config.get("proactive", "entertainment_interval_minutes", 20)),
            "entertainment_idle_minutes": int(self.config.get("proactive", "entertainment_idle_minutes", 10)),
        }

    def is_quiet_now(self, quiet: list[int] | None = None) -> bool:
        quiet = quiet or self._settings()["quiet_hours"]
        try:
            start_hour, end_hour = int(quiet[0]), int(quiet[1])
        except (TypeError, ValueError, IndexError):
            start_hour, end_hour = 23, 8
        hour = now().hour
        if start_hour == end_hour:
            return False
        if start_hour < end_hour:
            return start_hour <= hour < end_hour
        return hour >= start_hour or hour < end_hour   # 跨零点

    def paused_by_user(self) -> bool:
        return bool(self.store.get_state("proactive_paused", False))

    def last_user_at(self):
        stamp = self.store.get_state("last_user_activity")
        dt = _aware(parse_iso(stamp))
        if dt:
            return dt
        last = self.store.last_message("user")
        return _aware(parse_iso(last["created_at"])) if last else None

    def idle_hours(self) -> float | None:
        """他多久没说话了。

        踩过的坑：原来直接用 last_user_at()，如果他从没说过话（全新安装），
        返回 None，于是 reengage 和 inactivity **两个触发都会静默失效** ——
        她永远不会主动找你。这里用"服务启动时刻"兜底：
        即使他一句话没说，过了足够久她也该开口。
        """
        last = self.last_user_at()
        if last is not None:
            return (now() - _aware(last)).total_seconds() / 3600.0
        started = _aware(parse_iso(self.store.get_state("first_seen_at")))
        if started is None:
            # 第一次检查：记下此刻，作为"她开始等他"的起点
            self.store.set_state("first_seen_at", iso())
            return 0.0
        return (now() - started).total_seconds() / 3600.0

    def minutes_since_last_proactive(self) -> float | None:
        last = self.store.last_proactive()
        dt = _aware(parse_iso(last["created_at"])) if last else None
        if not dt:
            return None
        return (now() - dt).total_seconds() / 60.0

    def _recent_messages(self, limit: int = 20) -> list[dict]:
        try:
            return [m for m in (self.store.recent_messages(limit=limit) or []) if m.get('source')!='shared_story']
        except Exception:
            return []

    def _last_user_said(self, limit: int = 12) -> str:
        """他最近说过的话（用来判断有没有未完结的话题）。"""
        parts = []
        for message in reversed(self._recent_messages(limit)):
            if message.get("role") == "user":
                parts.append((message.get("content") or "").strip())
                if len(parts) >= 3:
                    break
        return " / ".join(reversed(parts))

    def _followup_material(self) -> str:
        """找一条值得追一下的旧话题：他提过的、有情绪或有时间点的内容。

        这是"她记着他的事"的体现，比随机问候自然得多。
        """
        if self.config.get('experience','enabled',True):
            from . import experience
            return experience.followup(self.store)
        keywords = ("面试", "考试", "加班", "熬夜", "感冒", "发烧", "失眠", "压力",
                    "难过", "焦虑", "项目", "论文", "答辩", "开会", "出差", "回家",
                    "医院", "体检", "deadline", "截止", "汇报")
        for message in reversed(self._recent_messages(24)):
            if message.get("role") != "user":
                continue
            if message.get("source") in {"test", "benchmark", "diagnostic"}:
                continue
            text = (message.get("content") or "").strip()
            if len(text) < 6 or len(text) > 120:
                continue
            if any(word in text for word in keywords):
                stamp = _aware(parse_iso(message.get("created_at")))
                if stamp is None or now() - stamp > timedelta(days=3):
                    continue
                if any(word in text for word in ("已经完成", "考完了", "结束了", "通过了", "取消了", "搞定了")):
                    continue
                ago = humanize(stamp) if stamp else "之前"
                return (f"他在 {as_local_text(stamp)}（{ago}）提到：{clip(text, 100)}。"
                        "先辨清原话是计划还是已经发生，不能假定计划已完成")
        return ""

    # -- 触发判定 -------------------------------------------------------
    def evaluate(self) -> list[dict]:
        """返回本轮所有命中的触发原因（不做发送）。

        触发场景按"优先级"排序，每轮只取最高的一条：
          约定提醒 > 未完结的旧话题 > 他的情绪需要跟 > 久未互动 >
          重新开启对话 > 饭点 > 早晚问候 > 睡前提醒 > 随机
        """
        s = self._settings()
        triggers: list[dict] = []
        if not s["enabled"] or self.paused_by_user():
            return triggers
        requested_quiet=False
        if self.config.get('experience','enabled',True):
            from . import experience,mind
            if mind.quiet():return triggers
            requested_quiet=bool(experience.quiet_until())
        if self.is_quiet_now(s["quiet_hours"]):
            return triggers
        if self.store.proactive_count_today() >= s["daily_limit"]:
            return triggers
        if self.store.proactive_count_hour() >= s["max_per_hour"]:
            return triggers

        # 两条消息之间要有间隔，否则会连着冒消息
        gap = self.minutes_since_last_proactive()
        if gap is not None and gap < s["min_gap_minutes"]:
            return triggers

        hour = now().hour

        # 1) 约定提醒（最高优先级，误了就是事故）
        for reminder in self.store.due_reminders(s["reminder_lead_minutes"]):
            due = parse_iso(reminder["due_at"])
            detail = f"{reminder['title']}（{as_local_text(due)}，{humanize(due)}）"
            if reminder.get("detail"):
                detail += f"，备注：{reminder['detail']}"
            triggers.append({
                "reason": "reminder",
                "priority": 100,
                "detail": detail,
                "reminder_id": reminder["id"],
            })

        # 2) 未完结的旧话题（"他面试怎么样了"）
        if requested_quiet:return sorted(triggers,key=lambda t:-t['priority'])
        if (s["followup"] and not self._already_consumed("followup")
                and not self._recently_chosen("followup")
                and self.store.get_state("followed_up_today") != now().date().isoformat()):
            material = self._followup_material() if (self.idle_hours() or 0)>=.5 else ''
            if material:
                triggers.append({
                    "reason": "followup",
                    "priority": 78,
                    "detail": material + "。自然地关心一下进展，不要像在查进度。",
                })

        # 3) 他的情绪需要跟一下（刚才不太开心）
        if (s["followup"] and hour >= 9 and not self._already_consumed("care")
                and not self._recently_chosen("care")):
            mood = self.store.get_state("last_user_mood")
            mood_at = _aware(parse_iso(self.store.get_state("last_user_mood_at")))
            if mood is not None and mood_at and float(mood) <= -0.2:
                hours_ago = (now() - mood_at).total_seconds() / 3600.0
                if 1.0 <= hours_ago <= 12:
                    triggers.append({
                        "reason": "care",
                        "priority": 74,
                        "detail": f"他大约 {hours_ago:.0f} 小时前情绪不太好，"
                                  "温和地问一句现在好点没，别追问细节。",
                    })

        # 4) 久未互动。
        # 踩过的坑：inactivity 的优先级原本是 62，比饭点(45)、早晚问候(40)都高，
        # 于是"他整天没消息"那天它一路刷屏 —— 实测发了 9 条 inactivity，
        # 而 reengage（更自然的"重新起话头"）被它完全遮住，从来没机会出现。
        # 现在把 inactivity 压到 30 当兜底：只在没有更具体的理由时才用它。
        last_user = self.last_user_at()
        idle_value = self.idle_hours()
        if idle_value is not None:
            idle_hours = idle_value
            if idle_hours >= s["inactivity_hours"]:
                triggers.append({
                    "reason": "inactivity",
                    "priority": 30,
                    "detail": f"对方已经 {idle_hours:.0f} 小时没说话了"
                              f"（上次互动：{humanize(last_user) if last_user else '还没聊过'}）",
                })
            elif (idle_hours >= s["reengage_hours"] and 9 <= hour <= 22
                  and not self._recently_chosen("reengage")):
                # 重新开启对话：比"久未互动"轻一档，是日常主力触发
                triggers.append({
                    "reason": "reengage",
                    "priority": 55,
                    "detail": f"他有 {idle_hours:.1f} 小时没消息了，"
                              "自然地起个话头，别像在催他。",
                })

        today = now().date().isoformat()

        # 5) 饭点关心（每顿饭最多一次）
        # 踩过的坑：原来用 hour // 6 分档，18 点会翻档，
        # 于是晚饭窗口在 17:15 和 18:30 各发了一次，同一顿饭问两遍。
        meal_slot = "lunch" if 11 <= hour <= 12 else ("dinner" if 17 <= hour <= 18 else "")
        if (s["mealtime"] and meal_slot
                and self.store.get_state("mealtime_slot") != f"{today}-{meal_slot}"):
            if meal_slot == "lunch":
                triggers.append({"reason": "mealtime", "priority": 45,
                                 "detail": "到饭点了，问一句他吃了没，别唠叨。"})
            else:
                triggers.append({"reason": "mealtime", "priority": 45,
                                 "detail": "晚饭时间，关心一下他今天吃什么。"})

        # 6) 早晚问候（每天各一次）
        if (s["morning"] and 8 <= hour <= 10 and not self._already_consumed("morning")
                and self.store.get_state("greeted_morning") != today):
            triggers.append({"reason": "morning", "priority": 40, "detail": "新的一天开始"})
        if (s["evening"] and 20 <= hour <= 22 and not self._already_consumed("evening")
                and self.store.get_state("greeted_evening") != today):
            triggers.append({"reason": "evening", "priority": 40,
                             "detail": "一天结束，问问今天过得怎么样"})

        # 7) 睡前提醒（他还在熬夜）
        if (s["winding_down"] and hour == 23 and not self._already_consumed("winding_down")
                and self.store.get_state("wound_down") != today):
            triggers.append({"reason": "winding_down", "priority": 38,
                             "detail": "他还在熬夜，软软地劝他休息，不要教训他。"})

        # 8) 受限制的随机问候（默认关闭）
        if s["random_enabled"] and gap is not None and gap >= 3 * 60:
            triggers.append({"reason": "random", "priority": 10,
                             "detail": "随机问候窗口（受频次与安静时段限制）"})

        triggers.sort(key=lambda t: -t["priority"])
        return triggers[:1]   # 每轮最多发一条，避免轰炸

    # 这些触发每天最多一次。
    # 靠"状态 + 时间窗"计算的触发（care 看他的心情、followup 看旧消息）
    # 如果不登记，就会在两小时的时间窗内反复命中。
    ONCE_PER_DAY = {"followup", "care", "morning", "evening", "winding_down"}

    def _recently_chosen(self, reason: str) -> bool:
        """这个触发刚刚是否已经被选中过（不管最后有没有发出去）。

        为什么需要：evaluate() 是"只看不发"的探测，不写 proactive 日志，
        所以"每小时计数"不会增长。如果不记录"我刚选过什么"，
        同一件旧事会在同一小时里被反复选中、反复撞上每小时上限，
        把其他触发全挡住 —— 实测导致一整天只发出 2 条消息。
        """
        last = self.store.get_state("last_chosen_trigger")
        at = _aware(parse_iso(self.store.get_state("last_chosen_at")))
        if last != reason or at is None:
            return False
        return (now() - at).total_seconds() / 60.0 < self._settings()["min_gap_minutes"]

    def _note_chosen(self, reason: str) -> None:
        try:
            self.store.set_state("last_chosen_trigger", reason)
            self.store.set_state("last_chosen_at", iso())
        except Exception:
            pass

    def evaluate_and_consume(self) -> list[dict]:
        """判定，登记所有"一次性"标记，返回选中项。

        为什么所有标记都在这里写（而不是等消息发出去之后）：
        evaluate() 是"只看不发"的探测，不写 proactive 日志，所以
        "每小时间隔"和"刚选过什么"都不会自然生效。如果标记写得晚，
        同一件事会被反复选中、反复撞上限，把别的触发全挡住 ——
        实测导致一整天只发出 2 条消息，而且都是同一条旧话题。
        标记写晚还会漏：饭点标记原来只在 tick 里写，
        于是模拟里同一顿晚饭在 17:15 和 18:30 各发了一次。

        注意：**这里不消费每日/每小时额度**。那些额度只在消息真的
        记进数据库之后才算，否则模型判断"此刻不该开口"时会把机会白白用掉。
        """
        triggers = self.evaluate()
        if not triggers:
            return []
        reason = triggers[0]["reason"]
        self._consume_once(reason)
        self._note_chosen(reason)
        self._mark_greeted(reason)
        return triggers

    def _consumed_today(self) -> list[str]:
        used = self.store.get_state("consumed_triggers")
        if not isinstance(used, list):
            return []
        if self.store.get_state("consumed_triggers_day") != now().date().isoformat():
            return []
        return [str(x) for x in used]

    def _consume_once(self, reason: str) -> None:
        if reason not in self.ONCE_PER_DAY:
            return
        used = self._consumed_today()
        if reason not in used:
            used.append(reason)
        try:
            self.store.set_state("consumed_triggers", used)
            self.store.set_state("consumed_triggers_day", now().date().isoformat())
        except Exception:
            pass

    def _already_consumed(self, reason: str) -> bool:
        return reason in self._consumed_today()

    # -- 执行 -----------------------------------------------------------
    def tick(self, force: bool = False) -> dict:
        """跑一轮判定。force=True 是界面上的"立即测试"：跳过安静时段与频次上限，
        但总开关和「暂停主动联系」是绝对的，测试也不能越过。"""
        if not self._busy.acquire(blocking=False):
            return {"sent": False, "why": "上一轮还在处理"}
        try:
            from . import companion_hub
            companion_hub.tick(self)
            if not self.config.get("proactive", "enabled", True):
                self.last_result = {"sent": False, "why": "主动联系总开关已关闭", "at": iso()}
                return self.last_result
            if self.paused_by_user():
                self.last_result = {"sent": False, "why": "主动联系已暂停（在顶栏恢复）", "at": iso()}
                return self.last_result
            if self.config.get('experience','enabled',True):
                from . import mind
                if mind.quiet():
                    self.last_result={'sent':False,'why':'正在按你的要求安静陪伴','at':iso()}
                    return self.last_result

            web_voice = _aware(parse_iso(self.store.get_state('hub_voice_until')))
            from .call_session import active_call
            if active_call() or (web_voice and web_voice > now()) or companion_hub.get('focus', {}).get('state') == 'running':
                self.last_result = {"sent": False, "why": "正在连续语音或一起专注，稍后再安排主动活动", "at": iso()}
                return self.last_result

            from . import life
            life.tick(self)
            try:
                from . import agency
                agency.tick(self)
            except Exception as exc:
                print('[agency] 调度检查失败：'+type(exc).__name__)

            triggers = self.evaluate_and_consume()
            if not triggers and not force:
                self._maybe_entertain()
                self._maybe_reflect()
                self.last_result = {"sent": False, "why": "无触发条件", "at": iso()}
                return self.last_result
            if force:
                triggers = [{"reason": "manual", "detail": "手动测试主动联系", "priority": 0}]
            trigger = triggers[0]
            text = self.agent.proactive_message(trigger["reason"], trigger["detail"])
            if not text:
                if trigger.get("reminder_id"):
                    self.store.mark_reminder_notified(trigger["reminder_id"])
                result = {"sent": False, "why": "模型判断此刻不适合开口", "trigger": trigger, "at": iso()}
                self.last_result = result
                return result

            text = clip(text, 600).strip()
            previous = self.store.last_proactive()
            if (not force and trigger["reason"] != "reminder" and previous
                    and self._same_message(text, previous.get("content", ""))):
                result = {"sent": False, "why": "与上一条主动消息重复，跳过", "at": iso()}
                self.last_result = result
                return result
            message = self.store.add_message("assistant", text, source="proactive")
            self.store.log_proactive(trigger["reason"], text, message["id"])
            if self.config.get('experience','enabled',True):
                from . import experience
                experience.record(message)
            # 一次性标记已在 evaluate_and_consume 登记，这里不再重复
            if trigger.get("reminder_id"):
                self.store.mark_reminder_notified(trigger["reminder_id"])
            result = {
                "sent": True,
                "reason": trigger["reason"],
                "detail": trigger["detail"],
                "text": text,
                "message": message,
                "at": iso(),
            }
            self.last_result = result
            self._deliver(result)
            print(f"[proactive] 已主动发送（{trigger['reason']}）：{clip(text, 60)}")
            return result
        finally:
            self._busy.release()

    @staticmethod
    def _same_message(first: str, second: str) -> bool:
        import difflib
        import re
        a = re.sub(r"\W+", "", first)
        b = re.sub(r"\W+", "", second)
        return bool(a and b and difflib.SequenceMatcher(None, a, b).ratio() >= 0.88)

    def _maybe_entertain(self) -> None:
        """用户离开时做一个低频、可回看的本地活动。"""
        from . import agency
        if not agency.allowed('autonomous') or agency.BUSY.locked():return
        attempt=agency.get('autonomous_attempt')
        if attempt:
            from datetime import datetime
            try:
                if (agency.space.now()-datetime.fromisoformat(attempt)).total_seconds()<120:return
            except (ValueError,TypeError):pass
        settings = self._settings()
        if not settings.get("entertainment_enabled") or self.is_quiet_now():
            return
        last = _aware(parse_iso(self.store.get_state("last_entertainment_at")))
        interval = max(15, settings.get("entertainment_interval_minutes", 20)) * 60
        if last is not None and (now() - last).total_seconds() < interval:
            return
        idle = self.idle_hours()
        if idle is None or idle < max(5,settings.get('entertainment_idle_minutes',10))/60:
            return
        try:
            from . import entertainment
            emotion = getattr(self.agent, "current_emotion", lambda: None)()
            mood = emotion.mood_word() if emotion else "平静"
            activity = entertainment.run(self.store, mood=mood, config=self.config)
            if self.broadcaster:
                self.broadcaster({"type": "entertainment", **activity})
            print(f"[entertainment] 可乐独处时做了：{activity['title']}")
        except Exception as exc:
            print(f"[entertainment] 活动失败（忽略）：{type(exc).__name__}: {exc}")

    def _maybe_reflect(self) -> None:
        """让她偶尔自己想想事情。至少隔 30 分钟，且不在安静时段。

        为什么放在空闲轮次：她"想事情"应该发生在没事的时候，
        而不是每次对话都插一条 —— 那样就成了刻意表演。
        """
        if not bool(self.config.get("emotion", "journal", True)):
            return
        last = _aware(parse_iso(self.store.get_state("last_reflect_at")))
        if last is not None and (now() - last).total_seconds() < 1800:
            return
        if self.is_quiet_now():
            return
        try:
            self.store.set_state("last_reflect_at", iso())
            reflect = getattr(self.agent, "reflect_quietly", None)
            if callable(reflect):
                reflect()
        except Exception as exc:
            print(f"[proactive] 反思失败（忽略）：{type(exc).__name__}: {exc}")

    def _mark_greeted(self, reason: str) -> None:
        """记录一次性触发，避免同一天重复发同类消息。"""
        today = now().date().isoformat()
        if reason == "morning":
            self.store.set_state("greeted_morning", today)
        elif reason == "evening":
            self.store.set_state("greeted_evening", today)
        elif reason == "winding_down":
            self.store.set_state("wound_down", today)
        elif reason == "followup":
            self.store.set_state("followed_up_today", today)
        elif reason == "mealtime":
            hour = now().hour
            slot = "lunch" if 11 <= hour <= 12 else "dinner"
            self.store.set_state("mealtime_slot", f"{today}-{slot}")

    def _deliver(self, result: dict) -> None:
        # 先把"这次会不会出声"告诉前端，它就不用猜、也不会重复播放。
        # 设计取舍：出声由**本机服务端**负责（一套逻辑，网页端和语音对话都能听见），
        # 所以网页端**不播放音频** —— 否则同一句话会有两个音源（回声）。
        result.setdefault(
            "voice_on_proactive",
            bool(self._settings()["voice_on_proactive"]) and self.speaker is not None,
        )
        if self.broadcaster:
            try:
                self.broadcaster({"type": "proactive", **result})
            except Exception as exc:
                print(f"[proactive] 推送失败：{type(exc).__name__}: {exc}")
        # 出声：主动找他的时候也让他听见
        self._speak(result)
        webhook = self._settings()["webhook_url"]
        if webhook:
            try:
                req = urllib.request.Request(
                    webhook,
                    data=json.dumps({
                        "type": "proactive",
                        "reason": result["reason"],
                        "text": result["text"],
                        "at": result["at"],
                    }, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                urllib.request.urlopen(req, timeout=10).close()
            except Exception as exc:
                print(f"[proactive] webhook 调用失败：{type(exc).__name__}: {exc}")

    # -- 出声 -----------------------------------------------------------
    def _speak(self, result: dict) -> None:
        """把主动消息念出来。

        为什么放后台线程：合成一句要 0.5~2 秒，而 tick() 是在定时线程里跑的。
        如果在这里同步合成，会拖慢整个检查循环，还可能和下一次检查撞上。

        为什么用 _speak_lock：防止两条主动消息的朗读叠在一起
        （同时说话会完全听不清）。
        """
        if self.speaker is None:
            return
        if not bool(self.config.get("proactive", "voice_on_proactive", True)):
            return
        text = (result.get("text") or "").strip()
        if not text:
            return

        def worker() -> None:
            if not self._speak_lock.acquire(blocking=False):
                print("[proactive] 上一句还在念，跳过这次出声")
                return
            try:
                ok, message = self.speaker(text)
                self.last_voice_result = {
                    "ok": bool(ok), "message": str(message), "at": iso(),
                    "skipped": not ok and str(message).startswith("跳过："),
                }
                if self.broadcaster:
                    self.broadcaster({"type": "proactive_voice", **self.last_voice_result})
                if self.last_voice_result["skipped"]:
                    print(f"[proactive] {message}")
                elif not ok:
                    print(f"[proactive] 出声失败：{message}")
                else:
                    print(f"[proactive] 已出声：{clip(text, 40)}")
            except Exception as exc:
                self.last_voice_result = {
                    "ok": False,
                    "message": f"{type(exc).__name__}: {exc}",
                    "at": iso(),
                }
                print(f"[proactive] 出声异常：{type(exc).__name__}: {exc}")
            finally:
                self._speak_lock.release()

        threading.Thread(target=worker, name="proactive-voice", daemon=True).start()

    # -- 供前端展示 -----------------------------------------------------
    def state(self) -> dict:
        s = self._settings()
        last_user = self.last_user_at()
        return {
            **s,
            "quiet_now": self.is_quiet_now(s["quiet_hours"]),
            "paused": self.paused_by_user(),
            "count_today": self.store.proactive_count_today(),
            "count_hour": self.store.proactive_count_hour(),
            "last_user_at": as_local_text(last_user),
            "last_user_ago": humanize(last_user) if last_user else "",
            "last_result": self.last_result,
            "last_voice_result": self.last_voice_result,
            "last_entertainment": entertainment.last(self.store),
            "next_check_seconds": CHECK_INTERVAL_SECONDS,
            "triggers_now": [{k: v for k, v in t.items() if k != "priority"} for t in self._peek()],
        }

    def _peek(self) -> list[dict]:
        """只用于展示，不改状态。"""
        try:
            s = self._settings()
            if not s["enabled"]:
                return []
            result = []
            for reminder in self.store.due_reminders(s["reminder_lead_minutes"]):
                result.append({"reason": "reminder", "detail": reminder["title"]})
            last_user = self.last_user_at()
            if last_user:
                idle = (now() - _aware(last_user)).total_seconds() / 3600
                if idle >= s["inactivity_hours"]:
                    result.append({"reason": "inactivity", "detail": f"{idle:.0f} 小时未互动"})
            if self.is_quiet_now(s["quiet_hours"]):
                result.append({"reason": "quiet", "detail": "当前处于安静时段，不会打扰"})
            if self.store.proactive_count_today() >= s["daily_limit"]:
                result.append({"reason": "limit", "detail": "已到今日主动联系上限"})
            return result
        except Exception:
            return []


__all__ = ["ProactiveEngine", "CHECK_INTERVAL_SECONDS"]
