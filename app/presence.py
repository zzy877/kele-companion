"""存在感：她能察觉你在不在、离开多久、被开启过几次。

为什么这个最能"像人"
--------------------
真人聊天的开场白取决于对方的状态：
  · 你刚坐下 → "来啦"
  · 你半天没说话 → "在忙吗"
  · 你好几天没来 → "你终于出现了"
  · 上次聊到一半你走了 → "你昨天说到一半就走了"
AI 不看这些，所以无论什么时候都一个腔调，这就是"AI 感"的主要来源。

这里提供三样真实数据：
  1. **你在不在**：最近一次互动距今多久（在线 / 短暂离开 / 很久没来）
  2. **她的记忆连续性**：她被开启过几次、上次是什么时候
  3. **真实的冷热**：室外温度（联网获取）与机器已经开了多久

注意：温度只报**真实读数**，不编造"我觉得冷"这种感受。
"""

from __future__ import annotations

import json
import ssl
import sys
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

AWAY_KEY = "his_last_seen"         # 他最后一次说话
SESSION_COUNT_KEY = "her_session_count"
LAST_START_KEY = "her_last_start"
WX_CACHE_KEY = "weather_cache"

AWAY_AFTER_MIN = 30                # 超过这么久算"离开过"
LONG_GONE_HOURS = 20               # 超过这么久算"很久没来"
WEATHER_TTL_MIN = 30               # 天气缓存时长
WEATHER_STALE_MIN = 180            # 超过这么久才必须联网刷新（旧值先顶着用）

# 连续运行时长的缓存（避免每条消息都起 PowerShell 进程）
_UPTIME_CACHE: float | None = None
_UPTIME_AT: float | None = None
_WEATHER_REFRESHING = False        # 防止多个线程同时刷新天气


@dataclass
class Context:
    """此刻的"存在感"信息。"""

    away_minutes: float | None = None
    away_label: str = ""           # 他离开的状态描述
    session_count: int = 0
    uptime_hours: float = 0.0
    fast_startup: bool = False   # 开着快速启动时，关机不会重置连续运行时长
    outdoor: str = ""              # 室外温度和天气（真实读数）
    first_time_today: bool = False

    def is_fresh(self) -> bool:
        return bool(self.away_label)


def _now() -> datetime:
    return datetime.now().astimezone()


def _parse(text) -> datetime | None:
    if not text:
        return None
    try:
        value = datetime.fromisoformat(str(text))
    except (TypeError, ValueError):
        return None
    if value.tzinfo is None:
        value = value.astimezone()
    return value


# -- 会话（开启 / 关闭）-----------------------------------------------------
def session_start(store) -> dict:
    """服务启动时调用一次：记下"她又醒了一次"。"""
    count = 0
    try:
        count = int(store.get_state(SESSION_COUNT_KEY) or 0)
    except (TypeError, ValueError):
        count = 0
    count += 1
    moment = _now()
    try:
        store.set_state(SESSION_COUNT_KEY, count)
        store.set_state(LAST_START_KEY, moment.isoformat(timespec="seconds"))
    except Exception:
        pass
    return {"count": count, "at": moment.isoformat(timespec="seconds")}


def session_info(store) -> dict:
    count = 0
    try:
        count = int(store.get_state(SESSION_COUNT_KEY) or 0)
    except (TypeError, ValueError):
        count = 0
    return {"count": count, "last_start": _parse(store.get_state(LAST_START_KEY))}


# -- 他的存在 ---------------------------------------------------------------
def note_seen(store, moment: datetime | None = None) -> None:
    """记录"他刚说话"。"""
    try:
        store.set_state(AWAY_KEY, (moment or _now()).isoformat(timespec="seconds"))
    except Exception:
        pass


def away_minutes(store) -> float | None:
    last = _parse(store.get_state(AWAY_KEY))
    if last is None:
        # 也从聊天记录兜底（旧数据可能没写这个键）
        try:
            message = store.last_message("user")
            last = _parse(message.get("created_at")) if message else None
        except Exception:
            last = None
    if last is None:
        return None
    return max(0.0, (_now() - last).total_seconds() / 60.0)


def away_label(minutes: float | None) -> str:
    """把他的离开状态说成一句人话。"""
    if minutes is None:
        return ""                      # 第一次聊，没有参照
    if minutes < AWAY_AFTER_MIN:
        return ""                      # 一直在聊，不用提
    hours = minutes / 60.0
    if hours < 1:
        return f"他刚离开大约 {minutes:.0f} 分钟"
    if hours < LONG_GONE_HOURS:
        return f"他大约 {hours:.0f} 小时没出现了"
    days = hours / 24.0
    if days < 2:
        return "他隔了一天才回来"
    return f"他有 {days:.0f} 天没来了"


# -- 真实的冷热 -------------------------------------------------------------
def outdoor_weather(store) -> str:
    """室外温度和天气（真实读数）。

    **性能关键**：永远**立刻**返回已有值，联网刷新放到后台线程。
    踩过的坑：原来是同步联网，缓存一过期这条消息就要等网络 ——
    而天气几分钟内不会变，为了"最新"让用户干等完全不值。

    取不到就返回空字符串，绝不编造 —— 编造的温度最容易被识破。
    """
    cached = store.get_state(WX_CACHE_KEY)
    if isinstance(cached, str):
        try:
            cached = json.loads(cached)
        except (TypeError, ValueError):
            cached = None
    text = ""
    at = None
    if isinstance(cached, dict):
        text = str(cached.get("text") or "")
        at = _parse(cached.get("at"))

    age_min = ((_now() - at).total_seconds() / 60.0) if at else 1e9
    if age_min < WEATHER_TTL_MIN:
        return text                      # 还很新，直接用
    # 有点旧、或者从来没有过：**先把现有值给他**，联网刷新丢后台。
    # 为什么不在这里等：天气几分钟内不会变，为了"最新"让用户干等
    # 完全不值（一次联网就要 1~2 秒）。首次没有值时返回空字符串，
    # 她这次不提天气就是了 —— 下次就有了。
    _refresh_weather_async(store)
    return text


def _refresh_weather_async(store) -> None:
    """后台刷新天气，不阻塞对话。"""
    global _WEATHER_REFRESHING
    if _WEATHER_REFRESHING:
        return
    _WEATHER_REFRESHING = True

    def worker() -> None:
        global _WEATHER_REFRESHING
        try:
            _fetch_weather(store)
        finally:
            _WEATHER_REFRESHING = False

    try:
        import threading

        threading.Thread(target=worker, daemon=True).start()
    except Exception:
        _WEATHER_REFRESHING = False


def _fetch_weather(store) -> str:
    """真正联网取一次天气并写缓存。"""
    text = ""
    try:
        request = urllib.request.Request(
            "https://wttr.in/?format=j1", headers={"User-Agent": "curl/8"})
        with urllib.request.urlopen(request, timeout=10,
                                    context=ssl.create_default_context()) as response:
            data = json.loads(response.read().decode("utf-8", "replace"))
        current = data["current_condition"][0]
        area = data["nearest_area"][0]
        place = area["areaName"][0]["value"]
        temp = current["temp_C"]
        feels = current["FeelsLikeC"]
        desc = current["weatherDesc"][0]["value"]
        # 拼成一句自然的话，注意别出现"现在……现在"这种重复
        text = f"{place} {temp}°C（体感 {feels}°C），{desc}"
    except Exception:
        text = ""

    try:
        store.set_state(WX_CACHE_KEY, json.dumps(
            {"at": _now().isoformat(timespec="seconds"), "text": text},
            ensure_ascii=False))
    except Exception:
        pass
    return text


def fast_startup_on() -> bool:
    """Windows「快速启动」是否开启。

    为什么必须查这个：开着快速启动时，用户点「关机」并**不会**重置
    内核会话 —— 系统把内核状态存成休眠映像，下次开机直接恢复。
    所以按 LastBootUpTime 算出来的"连续运行时长"会跨过很多次关机一直累积。

    踩过的坑：用户每天关机，但系统显示 92 小时未重启。她照着这个数据说
    「你电脑是不是没关过」，用户立刻反驳「我每晚都关」——
    两边说的都是事实，错在我把"内核会话时长"讲成了"你没关机"。
    """
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\Session Manager\Power",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "HiberbootEnabled")
            return int(value) == 1
    except Exception:
        return False


def uptime_hours() -> float:
    """系统连续运行了多少小时（内核会话时长）。

    **性能关键**：这个值变化很慢，所以只读一次，之后靠本地时间推算。
    踩过的坑：原来是每条消息都起一个 PowerShell 进程去读，
    实测白花 **1.65 秒/条** —— 用户感觉"她怎么反应这么慢"，
    其实慢在我这里，跟模型和视觉都没关系。

    注意：这个数字在开了快速启动的机器上**会跨过关机累积**，
    所以它不代表"用户没关过电脑"。措辞时必须说清楚（见 prompt_block）。
    """
    global _UPTIME_CACHE, _UPTIME_AT

    moment = time.monotonic()
    if _UPTIME_CACHE is not None and _UPTIME_AT is not None:
        # 已经读过，加上本地走过的秒数即可（零开销）
        return round(_UPTIME_CACHE + (moment - _UPTIME_AT) / 3600.0, 1)

    value = _read_uptime_once()
    _UPTIME_CACHE = value
    _UPTIME_AT = moment
    return value


def _read_uptime_once() -> float:
    """真正去系统里读一次（只在进程内第一次调用时执行）。"""
    # 优先用性能计数器：它和任务管理器显示的"正常运行时间"一致，
    # 而且比 WMI 更少被权限拦住（WMI 在受限环境会返回"拒绝访问"）。
    try:
        import subprocess

        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-Counter '\\System\\System Up Time').CounterSamples[0].CookedValue"],
            capture_output=True, text=True, timeout=25, errors="replace")
        raw = (result.stdout or "").strip().replace(",", ".")
        if raw:
            return round(float(raw) / 3600.0, 1)
    except Exception:
        pass

    # 退路：WMI 的启动时间
    try:
        import subprocess

        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToString('o')"],
            capture_output=True, text=True, timeout=20, errors="replace")
        boot = _parse((result.stdout or "").strip())
        if boot:
            return round((_now() - boot).total_seconds() / 3600.0, 1)
    except Exception:
        pass
    return 0.0


# -- 汇总 -------------------------------------------------------------------
def gather(store, with_weather: bool = False) -> Context:
    """收集当前的存在感信息。"""
    minutes = away_minutes(store)
    info = session_info(store)
    context = Context(
        away_minutes=minutes,
        away_label=away_label(minutes),
        session_count=info["count"],
        uptime_hours=uptime_hours(),
        fast_startup=fast_startup_on(),
    )
    if with_weather:
        context.outdoor = outdoor_weather(store)
    started = info["last_start"]
    context.first_time_today = bool(
        started and started.date() == _now().date() and context.session_count <= 1)
    return context


def prompt_block(context: Context, config=None) -> str:
    """把存在感写成提示词的一段。

    措辞上刻意区分两件事：
      · 她**能察觉**你离开多久、她被开启过几次 —— 这些是真实数据
      · 她**不能**真的感觉到温度，所以只允许她提"外面多少度"这种读数，
        不许说"我觉得冷"。编出来的体感最容易被识破。
    """
    lines = ["【此刻的状况】"]
    if context.away_label:
        lines.append(f"- {context.away_label}。")
        lines.append("  开头可以自然体现你注意到了这一点（比如「来啦」「你终于回来了」"
                     "「昨天说到一半你就跑了」），但**不要每次都提**，也别抱怨。")
    else:
        lines.append("- 你们正在连着聊，不需要特意招呼。")

    if context.session_count > 1:
        lines.append(f"- 这是你第 {context.session_count} 次被打开，"
                     "你记得之前聊过什么（见记忆部分）。")
    if context.uptime_hours >= 48:
        if context.fast_startup:
            # 关键：说清"内核会话时长 != 你没关机"。
            # 开着快速启动时，每晚关机也不会重置这个计时器。
            lines.append(
                f"- 系统内核已经连续运行 {context.uptime_hours:.0f} 小时了"
                "（他电脑开了快速启动，所以**每天晚上正常关机也不会重置这个数字**）。")
            lines.append(
                "  你可以提这个，但**绝对不要说他「没关过电脑」或「好几天没关」**——"
                "他很可能每天都关了，那是快速启动的特性，不是他的习惯问题。"
                "如果想提，就说成「系统好久没完全重启过了」这种准确的说法。")
        else:
            lines.append(
                f"- 这台机器已经连续运行 {context.uptime_hours:.0f} 小时，"
                "中间没有重启过。")

    if context.outdoor:
        lines.append(f"- 他那边：{context.outdoor}（真实读数）。")
        lines.append("  你可以提这个读数，但**不要说自己的体感**"
                     "（不说「我觉得冷/热」）—— 你读的是天气，不是身体感觉。")

    if len(lines) == 1:
        return ""
    return "\n".join(lines)
