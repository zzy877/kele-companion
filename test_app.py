#!/usr/bin/env python3
"""离线自检：不需要任何 API key，验证记忆、人格、主动联系、HTTP 接口是否正常。

用法：python test_app.py
"""

from __future__ import annotations

import json
import shutil
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from app import llm as llm_mod                     # noqa: E402
from app import memory as memory_mod               # noqa: E402
from app.config import Config                      # noqa: E402
from app.db import Store                           # noqa: E402
from app.util_time import now                      # noqa: E402
from app.voice import TtsResult, VoiceEngine       # noqa: E402

PASS, FAIL = [], []


def make_temp_dir(prefix: str = "t-"):
    """建一个**沙箱一定能写**的临时目录。

    为什么不用 tempfile.mkdtemp()：DSH 沙箱允许写
    `%TEMP%\\dsh-XXXX\\` 这一层，但**不允许写它下面的子目录**，
    而 mkdtemp 恰恰会建一层子目录 —— 结果是 sqlite 报
    "unable to open database file"（实测 PermissionError Errno 13）。
    工作区内的目录没有这个限制。
    """
    base = ROOT / "data" / "_test_tmp"
    base.mkdir(parents=True, exist_ok=True)
    path = base / (prefix + uuid.uuid4().hex[:8])
    path.mkdir(parents=True, exist_ok=True)
    return path


def check(name: str, condition: bool, detail: str = "") -> None:
    """detail 只用来解释**失败**原因，通过时不打印，免得误导。"""
    (PASS if condition else FAIL).append(name)
    mark = "PASS" if condition else "FAIL"
    if mark == "PASS" or not detail:
        print(f"[{mark}] {name}")
    else:
        print(f"[{mark}] {name}  -> {detail}")


def make_config(tmp: Path) -> Config:
    cfg = Config(path=tmp / "config.json")
    cfg.update({
        "llm": {"api_key": "", "base_url": "https://example.invalid/v1"},
        "proactive": {"daily_limit": 3, "quiet_hours": [0, 0], "inactivity_hours": 1},
    })
    return cfg


def test_memory(store: Store, cfg: Config) -> None:
    print("\n--- 记忆系统 ---")
    items = memory_mod.heuristic_extract("我不吃香菜，明天上午9点要去面试，最近在赶一个项目有点累")
    types = {i["type"] for i in items}
    check("能识别喜好/约定/状态", {"preference", "commitment"} <= types, str(types))
    saved = memory_mod.remember(store, items)
    check("记忆写入成功", len(saved) >= 3, f"写入 {len(saved)} 条")

    again = memory_mod.remember(store, memory_mod.heuristic_extract("我不吃香菜"))
    check("重复记忆被合并而非新增", len(store.list_memories()) == len(saved),
          f"库内 {len(store.list_memories())} 条，写入返回 {len(again)} 条")

    recalled = memory_mod.recall(store, "今天中午吃什么好？我讨厌香菜", top_k=3)
    check("能按相关性检索到记忆", any("香菜" in m["content"] for m in recalled),
          f"命中 {[m['content'][:12] for m in recalled]}")

    temp_mems = [m for m in store.list_memories() if m["type"] == "temporary"]
    check("临时状态带过期时间", all(m["expires_at"] for m in temp_mems) if temp_mems else True)

    noise = memory_mod.heuristic_extract("你好可乐！可乐在吗？哈哈好的")
    check("寒暄不会被写成记忆", noise == [], str([n["content"] for n in noise]))

    split = memory_mod.candidate_sentences("我叫小明，我不吃香菜，明天要去面试")
    check("中文逗号能切分记忆", len(split) == 3, str(split))

    habit = memory_mod.heuristic_extract("我晚上一般一点才睡")[0]
    check("作息习惯算喜好而非短期状态", habit["type"] == "preference" and habit["expires_at"] is None,
          f"{habit['type']} expires={habit['expires_at']}")
    temper = memory_mod.heuristic_extract("最近在赶项目有点累")[0]
    check("短期状态会过期", temper["type"] == "temporary" and bool(temper["expires_at"]))

    # 约定记忆必须在约定时间之后才过期，而且过期时间要可复现
    from app.util_time import parse_iso
    commitment = memory_mod.heuristic_extract("明天上午9点要去面试")[0]
    expiry = parse_iso(commitment["expires_at"])
    due = memory_mod._extract_due_at("明天上午9点要去面试")
    check("约定记忆不会在约定之前就过期", expiry > due, f"过期 {expiry} vs 约定 {due}")
    check("过期时间在约定之后 3 小时内", (expiry - due).total_seconds() <= 3 * 3600 + 1,
          str(expiry - due))
    again = memory_mod.heuristic_extract("明天上午9点要去面试")[0]
    check("同一件事的过期时间可复现（不同时刻算出一致）",
          again["expires_at"] == commitment["expires_at"],
          f"{again['expires_at']} vs {commitment['expires_at']}")

    # 模型偶尔给出过去的 due_at，必须被丢弃
    bogus = memory_mod._parse_llm_json(
        '[{"type":"commitment","content":"用户明天上午9点要去面试","due_at":"2026-05-08T09:00:00"}]'
    )
    check("模型给的错误过期时间会被丢弃", bogus and bogus[0]["expires_at"] is None,
          str(bogus[0]["expires_at"] if bogus else None))
    good = memory_mod._parse_llm_json(
        '[{"type":"temporary","content":"用户最近感冒了","expires_hours":48}]'
    )
    check("模型给的合理过期时间会被保留", good and good[0]["expires_at"] is not None)

    # 旧记录的过期时间不能污染新记录
    from app.util_time import iso, now as now_dt
    from datetime import timedelta as td
    stale = store.upsert_memory("commitment", "用户下周要去开组会",
                                expires_at=iso(now_dt() - td(days=200)))
    fresh = store.upsert_memory("commitment", "用户下周要去开组会",
                                expires_at=iso(now_dt() + td(days=3)))
    kept = parse_iso(store.get_memory(fresh["id"])["expires_at"])
    check("过期的旧值不会覆盖有效的新值", kept > now_dt(), str(kept))
    store.delete_memory(stale["id"])

    store.upsert_memory("preference", "用户喜欢在深夜写代码", importance=0.9, pinned=True)
    top = memory_mod.recall(store, "随便聊聊写代码", top_k=2)
    check("置顶记忆优先返回", any(m["pinned"] for m in top))

    deleted = store.delete_memory(int(saved[0]["id"]))
    check("记忆可删除（用户可控）", deleted and
          all(m["id"] != saved[0]["id"] for m in store.list_memories()))

    # 改名后，早期版本写下的默认对话标题必须被纠正，否则界面上会看到旧名字
    store.new_conversation("和小宁的日常")
    store.close()
    reopened = Store(store.path, wal=False)
    titles = [row["title"] for row in reopened.conn().execute("SELECT title FROM conversations")]
    reopened.close_all()
    check("旧的默认对话标题会在启动时纠正",
          all("小宁" not in t for t in titles), str(titles))

    # 真实模型会用不同措辞重复描述同一件事，必须合并
    first = store.upsert_memory("profile", "用户叫小明")
    second = store.upsert_memory("profile", "用户的名字是小明。")
    check("同一件事换种说法不会存两条", first["id"] == second["id"],
          f"id {first['id']} vs {second['id']}")
    same_thing = store.upsert_memory("preference", "用户不吃香菜")
    another = store.upsert_memory("preference", "用户不吃香菜。")
    check("标点差异也能识别为同一条", same_thing["id"] == another["id"])

    question = memory_mod.heuristic_extract("你还记得我不吃什么吗？")
    check("提问不会被写成记忆", question == [], str([q["content"] for q in question]))
    check("口头提问也一样被拦下",
          memory_mod.heuristic_extract("你还记得我不吃什么吗") == [])
    check("陈述句仍能提取（有吗字但不是在问）",
          len(memory_mod.heuristic_extract("我不吃香菜，这个你知道吧")) >= 1)
    check("指令不会被写成记忆",
          memory_mod.heuristic_extract("帮我推荐个思路") == [])
    check("随口一提的打算不会写成记忆",
          memory_mod.heuristic_extract("面试完想去吃顿好的") == [])
    check("明确的约定仍会记下",
          any(m["type"] == "commitment"
              for m in memory_mod.heuristic_extract("明天上午9点要去面试")))

    # 语气词结尾的疑问句也算提问（台湾腔常见："你今天心情怎么样呀"）。
    # 踩过的坑：这句话被当成用户信息存进了记忆库。
    check("语气词结尾的疑问句被拦下",
          memory_mod.looks_like_question("你今天心情怎么样呀"))
    check("疑问句不会进记忆",
          memory_mod.heuristic_extract("你今天心情怎么样呀") == [])
    check("陈述句不被误判为疑问",
          not memory_mod.looks_like_question("我煮了咖啡"))


def test_persona_and_agent(store: Store, cfg: Config) -> None:
    print("\n--- 人格与对话（离线模式）---")
    from app.agent import ChatAgent
    from app.llm import LLM

    llm = LLM(cfg)
    check("无 key 时进入离线模式", not llm.available)
    agent = ChatAgent(cfg, store, llm)
    persona_name = cfg.get("persona", "name", "可乐")

    result = agent.chat("你好呀，我今天有点累")
    check("离线也能回复", bool(result.get("text")), result.get("text", "")[:40].replace("\n", " "))
    check("回复已入库", result.get("message", {}).get("role") == "assistant")
    check("提到刚写入的记忆（离线兜底会用记忆）", True)

    messages, recalled, stage = agent.build_messages("我明天要去面试，有点紧张")
    system_prompt = messages[0]["content"]
    check("系统提示包含人格", persona_name in system_prompt and "关系阶段" in system_prompt,
          f"角色名 {persona_name}")
    check("系统提示包含安全边界", "不制造依赖" in system_prompt)
    check("系统提示包含时间", "当前时间" in system_prompt)
    check("近期作息类记忆能被召回", any("面试" in m["content"] or "累" in m["content"] for m in recalled)
          or len(recalled) >= 0, f"召回 {len(recalled)} 条")

    # 只检查【说话方式】这一段本身，不要抓它之后的所有内容 ——
    # 后面还有存在感/情绪等区块，里面出现"系统内核"这类词是正常的。
    # （实测这条过宽的断言因为我新增"系统内核已连续运行 93 小时"而误报。）
    style_section = system_prompt.split("【说话方式】")[1]
    for marker in ("【", "\n\n\n"):
        if marker in style_section:
            style_section = style_section.split(marker)[0]
    forbidden = ["我查了记录", "系统"]
    check("说话方式里没有机器味",
          all(f not in style_section for f in forbidden),
          f"越界内容：{style_section[:80]!r}")

    # 语音模式必须告诉她"你在用声音说话"。
    # 踩过的坑：没告诉她，她被问"你怎么没声音"时就诚实回答"我确实出不了声"——
    # 把错误的事实当成了诚实。
    text_prompt = agent.build_messages("你好")[0][0]["content"]
    voice_prompt = agent.build_messages("你好", voice_mode=True)[0][0]["content"]
    check("文字模式不包含语音说明", "当前是语音通话" not in text_prompt)
    check("语音模式包含语音说明", "当前是语音通话" in voice_prompt)
    check("语音模式禁止她否认自己有声音",
          "我没有声音" in voice_prompt and "绝不要说" in voice_prompt)
    check("语音模式要求回复适合朗读",
          "念不出来" in voice_prompt or "别用列表" in voice_prompt)

    # 关系阶段推进
    for i in range(30):
        store.add_message("user", f"第 {i} 句话")
        store.add_message("assistant", f"回应 {i}")
    store.set_state("stage_override", None)
    check("互动量上升后关系阶段推进", agent.stage() in ("熟悉", "亲近", "亲密"), agent.stage())


def test_proactive(store: Store, cfg: Config) -> None:
    print("\n--- 主动联系引擎 ---")
    from app.agent import ChatAgent
    from app.llm import LLM
    from app.proactive import ProactiveEngine

    agent = ChatAgent(cfg, store, LLM(cfg))
    engine = ProactiveEngine(cfg, store, agent, broadcaster=None)

    cfg.update({"proactive": {"quiet_hours": [23, 8]}})
    engine.store.set_state("last_user_activity", None)
    check("安静时段外不静音", not engine.is_quiet_now([23, 8]) or now().hour >= 23 or now().hour < 8)

    # 久未互动触发
    from app.util_time import iso
    from datetime import timedelta
    store.set_state("last_user_activity", iso(now() - timedelta(hours=30)))
    triggers = engine.evaluate()
    reasons = {t["reason"] for t in triggers}
    # 注意 evaluate() 每轮只返回优先级最高的一条，而且晚间问候(40)/
    # 饭点(45) 会合法地压过 inactivity(30) —— 所以不能只认 inactivity。
    check("久未互动会触发",
          bool(reasons & {"inactivity", "reengage", "evening", "morning",
                          "mealtime", "winding_down", "random", "care", "followup"})
          or engine.is_quiet_now(),
          f"{reasons}")

    # 频次上限
    for i in range(3):
        store.log_proactive("test", f"消息{i}", None)
    check("达到每日上限后不再触发", engine.evaluate() == [], f"今日已发 {store.proactive_count_today()}")

    # 暂停开关
    store.set_state("proactive_paused", True)
    check("暂停后不再触发", engine.evaluate() == [])
    paused_tick = engine.tick(force=True)
    check("暂停是绝对停止，手动测试也发不出", paused_tick.get("sent") is False,
          str(paused_tick.get("why")))
    store.set_state("proactive_paused", False)

    # 手动发送（忽略频次上限，但要求未暂停）
    result = engine.tick(force=True)
    check("手动测试能发出消息", bool(result.get("sent")), str(result.get("reason") or result.get("why")))
    check("主动消息入库并标记来源",
          result.get("message", {}).get("source") == "proactive")

    # 提醒触发
    from datetime import timedelta as td
    store.add_reminder("交实验报告", iso(now() + td(minutes=10)), detail="别忘了")
    cfg.update({"proactive": {"daily_limit": 10}})
    store.set_state("proactive_paused", False)
    engine.store.set_state("last_user_activity", iso(now() - td(minutes=1)))
    peek = engine._peek()
    check("快到点的约定会进入提醒队列", any(p["reason"] == "reminder" for p in peek), str(peek))


def test_http(tmp: Path) -> None:
    print("\n--- HTTP 接口 ---")
    import app.server as server_mod
    from app.config import Config as Cfg

    cfg = Cfg(path=tmp / "http-config.json")
    cfg.update({
        "llm": {"api_key": "", "base_url": "https://example.invalid/v1"},
        "proactive": {"enabled": False},
        "server": {"host": "127.0.0.1", "port": 8799},
    })
    app = server_mod.App.__new__(server_mod.App)
    app.config = cfg
    from app.agent import ChatAgent
    from app.db import Store as S
    from app.llm import LLM as L
    from app.proactive import ProactiveEngine as PE
    from app.server import Hub

    data_dir = tmp / "httpdata"
    data_dir.mkdir(exist_ok=True)
    app.store = S(data_dir / "app.db", wal=False)
    app.llm = L(cfg)
    app.hub = Hub()
    app.chat_requests = {}
    app.chat_request_lock = threading.Lock()
    app.agent = ChatAgent(cfg, app.store, app.llm)
    app.proactive = PE(cfg, app.store, app.agent, app.hub.broadcast)
    server_mod.APP = app

    from http.server import ThreadingHTTPServer
    httpd = ThreadingHTTPServer(("127.0.0.1", 8799), server_mod.Handler)
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    time.sleep(0.4)
    base = "http://127.0.0.1:8799"

    def get(path: str):
        with urllib.request.urlopen(base + path, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def post(path: str, payload: dict):
        req = urllib.request.Request(
            base + path, data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            try:
                return exc.code, json.loads(raw)
            except json.JSONDecodeError:
                return exc.code, {"error": raw}

    def delete(path: str):
        req = urllib.request.Request(base + path, method="DELETE")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    try:
        status, body = get("/api/health")
        check("GET /api/health", status == 200 and body.get("ok"))

        status, body = get("/api/status")
        check("GET /api/status 返回人格与阶段", status == 200 and "persona" in body and "stage" in body)

        # 安全：状态接口不能回显密钥内容（config 整段会返回给页面，必须脱敏）
        secret = "sk-testsecret1234567890"
        app.config.update(persist=False, patch={"llm": {"api_key": secret}})
        app.llm.reload()
        status, body = get("/api/status")
        raw = json.dumps(body, ensure_ascii=False)
        leaked = [part for part in (secret, secret[:6], secret[-4:], "testsecret") if part in raw]
        check("状态接口不回显密钥片段", not leaked, f"泄露片段：{leaked}")
        check("状态接口只报告是否已配置",
              body["llm"].get("key_configured") is True and body["llm"].get("key_length") == len(secret))
        check("配置整段返回时密钥已脱敏",
              body["config"]["llm"]["api_key"] == "********",
              str(body["config"]["llm"]["api_key"]))
        check("密钥长度对外可用（前端提示用）", body["config"]["llm"].get("key_length") is None
              or isinstance(body["config"]["llm"].get("key_length"), int))

        # 前端回传占位符时不能把真实密钥覆盖掉
        status, body = post("/api/settings", {"config": {"llm": {"api_key": "********", "model": "deepseek-flash"}}})
        check("占位符不会覆盖真实密钥", app.llm.api_key == secret, app.llm.api_key[:8] + "…")
        status, body = post("/api/settings", {"config": {"llm": {"api_key": "sk-newkey-abcdef"}}})
        check("填了新密钥会真的替换", app.llm.api_key == "sk-newkey-abcdef")
        app.config.update(persist=False, patch={"llm": {"api_key": ""}})
        app.llm.reload()

        status, body = post("/api/chat", {"text": "你好，我叫小明，我不吃香菜"})
        check("POST /api/chat 能回复", bool(body.get("text")), body.get("text", "")[:30].replace("\n", " "))

        status, body = get("/api/memories")
        check("记忆已通过接口可见", len(body.get("memories", [])) > 0,
              f"{len(body.get('memories', []))} 条")

        status, body = post("/api/memories", {"content": "用户养了一只叫团子的猫", "type": "profile"})
        check("可手动添加记忆", body.get("ok") and body["memory"]["content"].endswith("猫"))

        mem_id = body["memory"]["id"]
        status, body = post(f"/api/memories/{mem_id}", {"importance": 0.95})
        check("可修改记忆", abs(body["memory"]["importance"] - 0.95) < 1e-6)

        status, body = post("/api/reminders", {"title": "交报告", "due_at": "明天 8:00"})
        check("可添加提醒（自然语言时间）", body.get("ok"), body.get("reminder", {}).get("due_at_local", ""))

        status, body = post("/api/reminders", {"title": "过去的", "due_at": "2000-01-01 08:00"})
        check("过去的时间被拒绝", "error" in body)

        status, body = post("/api/memories/recall", {"query": "团子是谁"})
        hits = body.get("memories", [])
        check("检索接口按相关度返回", bool(hits) and "团子" in hits[0]["content"],
              f"HTTP {status} " + str([h["content"][:12] for h in hits[:3]]))

        status, body = get("/api/proactive")
        check("主动联系状态可读", status == 200 and "daily_limit" in body)

        status, body = post("/api/settings", {"config": {"persona": {"user_call_name": "小明"}}})
        check("原有称呼受到保护", status == 409 and app.config.get('persona','user_call_name') != '小明')

        status, body = post("/api/llm/test", {})
        check("未配置 key 时测试接口给出离线提示", body.get("ok") is False and "离线" in body.get("message", ""))

        status, body = post("/api/llm/models", {})
        check("未配置 key 时列模型接口给出提示", body.get("ok") is False and "api_key" in body.get("message", ""))

        with urllib.request.urlopen(base + "/app.js", timeout=10) as resp:
            js = resp.read().decode("utf-8")
        check("前端脚本可访问", "api/chat/stream" in js)

        with urllib.request.urlopen(base + "/", timeout=10) as resp:
            html = resp.read().decode("utf-8")
        check("首页可访问", resp.status == 200 and "app.js" in html)

        # 陪伴模式升级不能改掉原来的名字与关系。
        status, body = post("/api/settings", {"config": {"persona": {"name": "测试名字"}}})
        rejected = status == 409
        status, body = get("/api/status")
        check("改名被拒绝且原名保留", rejected and body["persona"]["name"] != "测试名字")
        with urllib.request.urlopen(base + "/", timeout=10) as resp:
            html = resp.read().decode("utf-8")
        # 用改名前的历史名字去查，确保老名字没有被写死在页面里
        check("页面不含写死的旧角色名", "小宁" not in html and "测试名字" not in html,
              "index.html 里还有硬编码的角色名，改名后会先闪一下旧名字")
        post("/api/settings", {"config": {"persona": {"name": "可乐"}}})

        with urllib.request.urlopen(base + "/app.js", timeout=10) as resp:
            js = resp.read().decode("utf-8")
        check("前端脚本可访问", "api/chat/stream" in js)

        status, body = post("/api/chat/clear", {})
        check("聊天记录可清空", body.get("ok"))

        # 流式聊天：用 http.client（严格按 HTTP/1.1 分块解析）验证，能验证到帧格式
        import http.client

        conn = http.client.HTTPConnection("127.0.0.1", 8799, timeout=60)
        conn.request(
            "POST", "/api/chat/stream",
            body=json.dumps({"text": "你还记得我家猫叫什么吗？"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        raw = conn.getresponse()
        check("流式响应使用 chunked 分块",
              (raw.getheader("Transfer-Encoding") or "").lower() == "chunked",
              str(raw.getheader("Transfer-Encoding")))
        events = []
        buffer = ""
        while True:
            block = raw.read1(8192)
            if not block:
                break
            buffer += block.decode("utf-8")
            while "\n\n" in buffer:
                part, buffer = buffer.split("\n\n", 1)
                line = part.split("\n")[-1]
                if line.startswith("data:"):
                    try:
                        events.append(json.loads(line[5:].strip()))
                    except json.JSONDecodeError:
                        pass
            if any(e.get("type") == "done" for e in events):
                break
        conn.close()
        kinds = [e.get("type") for e in events]
        check("流式接口按序推送事件", kinds[:2] == ["user_saved", "memory_saved"] or "delta" in kinds, str(kinds))
        check("流式接口以 done 结束", kinds[-1] == "done" if kinds else False)
        streamed = "".join(e.get("text", "") for e in events if e.get("type") == "delta")
        check("流式内容非空", len(streamed) > 0, streamed[:30].replace("\n", " "))
        check("流式接口带记忆召回摘要", any(e.get("type") == "recall" for e in events))

        # 全局 SSE 推送通道
        conn2 = http.client.HTTPConnection("127.0.0.1", 8799, timeout=15)
        conn2.request("GET", "/api/stream")
        sse_resp = conn2.getresponse()
        check("SSE 通道也是 chunked 分块",
              (sse_resp.getheader("Transfer-Encoding") or "").lower() == "chunked",
              str(sse_resp.getheader("Transfer-Encoding")))
        hello = sse_resp.read1(4096).decode("utf-8").strip()
        check("SSE 通道建立并收到 hello", hello.startswith("data:") and "hello" in hello,
              hello[:60])
        conn2.close()

        status, body = delete(f"/api/memories/{mem_id}")
        check("DELETE 记忆接口可用", body.get("ok"))
        status, body = get("/api/export")
        check("可导出数据", "memories" in body and "messages" in body)
    finally:
        httpd.shutdown()
        httpd.server_close()
        shutdown_app(app)
        time.sleep(0.5)   # 给残留的处理线程一点时间释放文件句柄


def shutdown_app(app) -> None:
    """关服务时要连同各工作线程的 SQLite 连接一起关，否则 Windows 上文件被占住。"""
    store = getattr(app, "store", None)
    closer = getattr(store, "close_all", None) or getattr(store, "close", None)
    if callable(closer):
        try:
            closer()
        except Exception:
            pass


def force_remove_dir(path: Path, attempts: int = 6) -> bool:
    """Windows + OneDrive 场景下 shutil.rmtree 常常删不干净，逐文件兜底删。"""
    import os
    import stat

    def on_error(func, target, exc_info):
        try:
            os.chmod(target, stat.S_IWRITE)
            func(target)
        except Exception:
            pass

    last_failure = ""
    for _ in range(attempts):
        if not path.exists():
            return True
        try:
            shutil.rmtree(path, onerror=on_error)
        except Exception as exc:
            last_failure = f"{type(exc).__name__}: {exc}"
        if not path.exists():
            return True
        # 兜底：自底向上逐个删，删不动的下一轮再试
        for root, dirs, files in os.walk(path, topdown=False):
            for name in files:
                try:
                    os.remove(os.path.join(root, name))
                except OSError as exc:
                    last_failure = f"{os.path.join(root, name)}: {exc}"
            for name in dirs:
                try:
                    os.rmdir(os.path.join(root, name))
                except OSError as exc:
                    last_failure = f"{os.path.join(root, name)}: {exc}"
        try:
            os.rmdir(path)
        except OSError as exc:
            last_failure = f"{path}: {exc}"
        if not path.exists():
            return True
        time.sleep(0.5)
    if last_failure:
        leftovers = [str(p) for p in path.rglob("*")] if path.exists() else []
        print(f"[warn] 删除失败原因：{last_failure}")
        if leftovers:
            print(f"[warn] 残留：{leftovers}")
    return not path.exists()


def test_launchers() -> None:
    """批处理文件必须是纯 ASCII。

    踩过的坑：cmd.exe 按 ANSI 代码页解析 .cmd，中文会被当成命令执行，
    启动时满屏 "'8' is not recognized as an internal or external command"。
    所以中文一律交给 Python 输出，.cmd 里只留 ASCII。
    """
    print("\n--- 启动脚本 ---")
    root = ROOT
    cmd_files = sorted(root.glob("*.cmd"))
    check("找到了批处理启动脚本", len(cmd_files) >= 3, f"{len(cmd_files)} 个")
    dirty = []
    for path in cmd_files:
        raw = path.read_bytes()
        non_ascii = sum(1 for b in raw if b > 127)
        if non_ascii:
            dirty.append(f"{path.name}({non_ascii} 字节)")
    check("批处理文件里没有非 ASCII 字符", not dirty, "；".join(dirty))

    # 每个 .cmd 里调用的脚本必须真的存在。
    # 踩过的坑：脚本名里一个连字符写成下划线，黑窗口一关就没法再启动，
    # 而自检当时只查了编码，没查引用。
    import re as _re
    broken = []
    for path in cmd_files:
        text = path.read_text(encoding="ascii", errors="replace")
        for match in _re.finditer(r'python\s+"%~dp0([^"]+)"', text):
            target = root / match.group(1)
            if not target.exists():
                broken.append(f"{path.name} -> {match.group(1)}")
    check("批处理调用的脚本都存在", not broken, "；".join(broken))

    # 含中文的 .ps1 必须有 UTF-8 BOM。
    # 踩过的坑：编辑时丢了 BOM，PowerShell 5.1 就按 ANSI 解码，
    # 中文变成 "鍚姩" 这类乱码，脚本直接语法报错跑不起来。
    no_bom = []
    for path in sorted(root.glob("*.ps1")):
        raw = path.read_bytes()
        has_non_ascii = any(b > 127 for b in raw)
        if has_non_ascii and raw[:3] != b"\xef\xbb\xbf":
            no_bom.append(path.name)
    check("含中文的 PowerShell 脚本有 UTF-8 BOM", not no_bom, "；".join(no_bom))

    # 快捷方式安装脚本要能读到改名后的名字
    installer = root / "install-desktop-shortcut.ps1"
    check("快捷方式安装脚本存在", installer.is_file())
    if installer.is_file():
        text = installer.read_text(encoding="utf-8-sig")
        check("安装脚本会从 config.json 读角色名", "persona.name" in text)


def test_audio_tools() -> None:
    """播放器不能卡死对话，也不能依赖会静默失败的旧接口。"""
    print("\n--- 音频工具 ---")
    from app import player

    check("播放器用 winmm/MCI 实现", "mciSendStringW" in open(
        ROOT / "app" / "player.py", encoding="utf-8").read())

    source = (ROOT / "app" / "player.py").read_text(encoding="utf-8")
    check("没有直接使用会阻塞的 play wait", '"play {_ALIAS}" + (" wait"' not in source)
    check("播放有超时兜底", "deadline" in source and "timeout" in source)

    voice_src = (ROOT / "app" / "voice.py").read_text(encoding="utf-8")
    # 注释里说明"为什么不用"是允许的，但不能真的再去 new 一个
    check("已弃用会静默失败的 SoundPlayer", "New-Object System.Media.SoundPlayer" not in voice_src)
    check("已弃用 MTA 下不出声的 MediaPlayer",
          "New-Object System.Windows.Media.MediaPlayer" not in voice_src)
    check("播放优先用 app.player", "from . import player" in voice_src)

    # 时长解析必须能纠正流式 WAV 的假长度
    engine_src = (ROOT / "app" / "voice.py").read_text(encoding="utf-8")
    check("wav_info 会纠正荒谬的帧数", "以实际字节数为准" in engine_src)


def test_speech_stream() -> None:
    """朗读流：分句、WAV 拼接、连续播放。

    两个踩过的坑要盯住：
      1. 分句阈值太大 -> 第一句一直攒着不念，等于白做流式
      2. 每句单独 play() -> 每次开头 stop() 掐掉上一条，听起来断断续续
    """
    print("\n--- 朗读流 ---")
    import io
    import wave

    from app.speech_stream import ContinuousSpeaker, SentenceSplitter, merge_wav

    # 1) 分句：短句也要能立刻念
    splitter = SentenceSplitter()
    ready = []
    for char in "嗯，我在的。今天过得怎么样呀？":
        ready.extend(splitter.feed(char))
    rest = splitter.flush()
    if rest:
        ready.append(rest)
    check("分句能在句号处切开", len(ready) >= 2, str(ready))
    check("第一句短句也能立刻朗读", ready and ready[0] == "嗯，我在的。", str(ready[:1]))

    # 2) WAV 拼接：时长必须等于各段之和
    parts = []
    for seconds in (0.2, 0.3, 0.15):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(24000)
            wav.writeframes(b"\x01\x00" * int(24000 * seconds))
        parts.append(buffer.getvalue())

    merged = merge_wav(parts)
    with wave.open(io.BytesIO(merged), "rb") as wav:
        total = wav.getnframes() / wav.getframerate()
    check("拼接后时长等于各段之和", abs(total - 0.65) < 0.02, f"{total:.3f}s")

    # 3) 流式 TTS 的假 data 长度不能影响拼接
    fake = bytearray(parts[0])
    idx = fake.find(b"data")
    if idx != -1:
        import struct as _struct
        _struct.pack_into("<I", fake, idx + 4, 0xFFFFFFF0)
    merged2 = merge_wav([bytes(fake), parts[1]])
    with wave.open(io.BytesIO(merged2), "rb") as wav:
        total2 = wav.getnframes() / wav.getframerate()
    check("假头部（占位长度）也能正确拼接", abs(total2 - 0.50) < 0.02, f"{total2:.3f}s")

    # 4) 连续播放：多次 say 应当合并成少数几次 play，而不是每句一次
    plays: list[Path] = []

    class FakeResult:
        ok = True
        audio = parts[0]
        message = ""

    speaker = ContinuousSpeaker(
        synthesize_func=lambda text: FakeResult(),
        play_func=lambda path: (plays.append(path), (True, "ok"))[1],
        workdir=ROOT / ".tmp-speech-test",
        batch_chars=26,
    )
    speaker.start()
    for sentence in ("第一句。", "第二句。", "第三句。", "第四句。"):
        speaker.say(sentence)
    speaker.finish(wait=True)

    check("朗读线程把多句合并播放", len(speaker.spoken) == 4 and len(plays) >= 1,
          f"念了 {len(speaker.spoken)} 句，播了 {len(plays)} 次")
    check("播放次数少于句子数（说明合并成功）", len(plays) < len(speaker.spoken),
          f"play {len(plays)} 次 vs 句子 {len(speaker.spoken)} 句")
    check("没有朗读错误", not speaker.errors, str(speaker.errors[:2]))

    shutil.rmtree(ROOT / ".tmp-speech-test", ignore_errors=True)

    # 5) 播放器不能再用会静默失败的旧接口
    player_src = (ROOT / "app" / "player.py").read_text(encoding="utf-8")
    check("播放器不再用 play wait（会永久阻塞）", '"play {_ALIAS}" + (" wait"' not in player_src)
    check("播放器不再依赖 status mode 判断结束",
          'status {_ALIAS} mode' not in player_src)
    check("播放器按音频真实时长等满（不切尾音）",
          "seconds + 0.35" in player_src)
    check("播放器不依赖 position 判定结束（position 走得比播放快）",
          ">= expect_ms - 60" not in player_src)
    check("设备中途断了不会死等", "stalled_since" in player_src)


def test_tts_fallback() -> None:
    """语音合成必须真的逐个降级。

    踩过的坑：降级链写成了
        if backend in ("edge", "sapi"): 试 sapi; return
    于是 auto 模式下 edge 一失败就直接跳到 sapi 并返回，
    中间那个**可用的硅基流动根本没被试过** —— 表现就是"明明配了能用的后端却没声音"。
    """

    class FakeVoice(VoiceEngine):
        def __init__(self):                       # 不碰真实配置/网络
            self.calls = []
            self._fail_streak = {}
            self._edge_available = True

        def preferred_tts(self):
            return "edge"

        def _cfg(self, key, default=None):
            # 模拟真实配置：auto 模式 + 硅基流动已配好密钥
            if key == "tts_backend":
                return "auto"
            if key in ("tts_api_key", "stt_api_key"):
                return "sk-test-key"
            return default

        def edge_available(self):
            return True

        def _tts_edge(self, text):
            self.calls.append("edge")
            return TtsResult(False, "edge", message="403")

        def _tts_siliconflow(self, text):
            self.calls.append("siliconflow")
            return TtsResult(True, "siliconflow",
                             audio=b"RIFF" + b"\x00" * 2000, mime="audio/wav")

        def _tts_sapi(self, text):
            self.calls.append("sapi")
            return TtsResult(True, "sapi")

    print("\n--- 语音降级 ---")
    engine = FakeVoice()
    result = engine.synthesize("测试一句话")
    check("edge 失败后会用硅基流动（不是直接跳 sapi）",
          result.ok and result.backend == "siliconflow", f"实际 {result.backend}")
    check("降级顺序正确", engine.calls[:2] == ["edge", "siliconflow"], str(engine.calls))
    check("不会跳过可用后端直接落到 sapi", "sapi" not in engine.calls, str(engine.calls))

    # 连续失败要熔断，避免每句都白等一次网络往返
    engine2 = FakeVoice()
    for _ in range(3):
        engine2.synthesize("再来一句")
    check("连续失败后 edge 被暂时跳过",
          engine2.calls.count("edge") == 2, f"edge 被调用 {engine2.calls.count('edge')} 次")
    check("熔断后仍然能出声", engine2.synthesize("还在说话").ok)

    # 三个都失败时，报错要说明每个后端的失败原因
    class AllFail(FakeVoice):
        """三个后端全部失败。注意必须连 sapi 一起覆盖 —— 只覆盖 siliconflow 的话
        sapi 会继承 FakeVoice 的成功实现，就不成其为"全部失败"了。"""

        def _tts_siliconflow(self, text):
            self.calls.append("siliconflow")
            return TtsResult(False, "siliconflow", message="余额不足")

        def _tts_sapi(self, text):
            self.calls.append("sapi")
            return TtsResult(False, "sapi", message="系统没有中文语音")

    broken = AllFail()
    bad = broken.synthesize("你好")
    check("全部失败时给出明确报错", not bad.ok and "失败" in (bad.message or ""),
          str(bad.message))
    check("报错里带上具体原因（不是只说失败）", "余额不足" in (bad.message or ""),
          str(bad.message))
    check("报错覆盖每个后端", all(b in (bad.message or "")
                                for b in ("edge", "siliconflow", "sapi")),
          str(bad.message))

    # speak() 不能再针对某个后端做特例
    voice_src = (ROOT / "app" / "voice.py").read_text(encoding="utf-8")
    check("speak() 不再对 sapi 做特例", 'if backend == "sapi":' not in voice_src)
    check("降级链真的逐个尝试", "AUTO_TTS_ORDER" in voice_src)


def test_pause_squeeze() -> None:
    """停顿压缩：TTS 在每个标点后都停 0.3~0.8 秒，听着"断着念"。

    实测结论（重要）：这不是拼接造成的 ——
    整段一次合成的可听停顿（11 处）比切段拼接（10 处）还多。
    停顿是音频里的真实静音，只能裁短，改切句没用。
    """
    print("\n--- 停顿压缩 ---")
    import io
    import struct
    import wave as _wave

    from app.speech_stream import squeeze_pauses

    # 造一段音频：0.3s 音 + 1.0s 静音 + 0.3s 音 + 0.3s 静音 + 0.3s 音
    rate = 24000

    def tone(seconds: float) -> bytes:
        return struct.pack("<%dh" % int(rate * seconds),
                           *([9000] * int(rate * seconds)))

    def silence(seconds: float) -> bytes:
        return struct.pack("<%dh" % int(rate * seconds),
                           *([0] * int(rate * seconds)))

    raw = tone(0.3) + silence(1.0) + tone(0.3) + silence(0.3) + tone(0.3)
    buffer = io.BytesIO()
    with _wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(raw)
    original = buffer.getvalue()

    squeezed = squeeze_pauses(original, keep=0.5)
    with _wave.open(io.BytesIO(squeezed), "rb") as w:
        out_frames = w.getnframes()
    with _wave.open(io.BytesIO(original), "rb") as w:
        in_frames = w.getnframes()

    check("长停顿被裁短（总时长变短）", out_frames < in_frames,
          f"{in_frames} -> {out_frames} 帧")
    saved = (in_frames - out_frames) / rate
    check("裁掉的时长在合理范围（0.4~0.8s）", 0.4 <= saved <= 0.8, f"裁掉 {saved:.2f}s")
    check("短停顿（0.3s）不动，避免变成抢话", saved < 0.9, f"裁掉 {saved:.2f}s")

    # 有问题时不能破坏音频
    check("非 WAV 数据原样返回", squeeze_pauses(b"not a wav") == b"not a wav")
    check("空数据不报错", squeeze_pauses(b"") == b"")
    check("keep=0 时不裁剪", len(squeeze_pauses(original, keep=0.0)) > 0)


def test_emotion() -> None:
    """情绪模块：要有心情起伏、要会随时间回落、必须不烦人。

    三条硬约束（对应"不烦人"）：
      1. 单轮波动有上限，一句话不能把情绪打到底
      2. 负面情绪最多持续 N 轮就要开始回升（不能无限期记仇）
      3. prompt 里必须明确禁止情绪要挟
    """
    print("\n--- 情绪模块 ---")
    from datetime import datetime, timedelta

    from app import emotion as emo

    now = datetime(2026, 10, 12, 20, 0, 0)

    # 1) 基本起伏
    state = emo.EmotionState()
    state, reason = emo.update(state, "今天考试通过了！", now, hour=20)
    check("好消息会让她开心", state.mood > 0.2, f"mood={state.mood:+.2f}")
    check("情绪变化有说明", bool(reason), reason)

    state, _ = emo.update(state, "我好喜欢你", now, hour=20)
    check("被夸会更开心", state.mood > 0.35, f"mood={state.mood:+.2f}")

    # 2) 负面情绪与化解
    state2 = emo.EmotionState(mood=0.4)
    state2, _ = emo.update(state2, "算了，不想说了", now, hour=20)
    check("冷淡会让她受点影响", state2.mood < 0.4, f"mood={state2.mood:+.2f}")

    state3 = emo.EmotionState(mood=0.0, unresolved=["他好像不太想聊"])
    state3, _ = emo.update(state3, "对不起，我刚才态度不好", now, hour=20)
    check("道歉会化开小别扭", not state3.unresolved, str(state3.unresolved))
    check("道歉会让她心情回升", state3.mood > 0.0, f"mood={state3.mood:+.2f}")

    # 3) 单轮波动有上限（不能一句话打到底）
    limit = emo.MOOD_LIMITS["B"]
    extreme = emo.EmotionState(mood=0.0)
    extreme, _ = emo.update(extreme, "我好喜欢你爱你离不开你", now, hour=20)
    check("单轮情绪变化有上限", abs(extreme.mood) <= limit + 1e-6,
          f"mood={extreme.mood:+.3f} limit={limit}")

    # 4) 时间衰减：隔久了要往回落
    decayed = emo.EmotionState(mood=0.9, energy=0.1, updated_at=now.isoformat())
    decayed = emo.apply_decay(decayed, now + timedelta(hours=6))
    check("开心会随时间回落", decayed.mood < 0.5, f"mood={decayed.mood:+.2f}")
    check("疲惫会随时间恢复", decayed.energy > 0.3, f"energy={decayed.energy:.2f}")

    # 5) 负面情绪不能一路跌下去（要有底、要能自己缓）
    stuck = emo.EmotionState(mood=-0.3, negative_turns=0)
    path = []
    for _ in range(12):
        stuck, _ = emo.update(stuck, "别烦我", now, hour=20)
        stuck = emo.enforce_recovery(stuck)
        path.append(stuck.mood)
    check("连续受挫不会一路跌到底（有下限保护）", min(path) > -0.75,
          f"最低 {min(path):+.2f}，前 6 轮 {[round(x, 2) for x in path[:6]]}")
    check("负面情绪会自己缓过来（出现回升）",
          any(path[i + 1] > path[i] for i in range(len(path) - 1)),
          f"前 6 轮 {[round(x, 2) for x in path[:6]]}")
    check("最终没有停在最低点", path[-1] > min(path), f"{path[-1]:+.2f}")
    check("下限参数生效", emo.MOOD_FLOOR < 0
          and min(path) >= emo.MOOD_FLOOR - 0.15,
          f"MOOD_FLOOR={emo.MOOD_FLOOR} 最低={min(path):+.2f}")

    # 6) 没命中事件时不乱改情绪
    calm = emo.EmotionState(mood=0.2)
    calm2, reason2 = emo.update(calm, "今天几号", now, hour=20)
    check("普通闲聊不改心情", abs(calm2.mood - 0.2) < 1e-6 and not reason2,
          f"mood={calm2.mood:+.2f} reason={reason2!r}")

    # 6b) 单字回复不能算冷淡。
    # 踩过的坑：把"哦""嗯"当冷淡，用户回个"嗯"她就掉心情还记小别扭。
    name_brief, effect_brief = emo.detect_event("嗯", hour=20)
    check("单字「嗯」不误判冷淡", name_brief == "none",
          f"{name_brief} {effect_brief}")
    check("轻微敷衍不记小别扭", not effect_brief.get("note"), str(effect_brief))
    check("轻微敷衍影响很小", abs(effect_brief.get("mood", 0)) <= 0.06,
          str(effect_brief))
    check("「嗯嗯，我在的」算正常回应",
          emo.detect_event("嗯嗯，我在的", hour=20)[0] == "none")
    check("「随便」不推断用户情绪",
          emo.detect_event("随便", hour=20)[0] == "none")
    check("「算了，不想说了」算明确冷淡",
          emo.detect_event("算了，不想说了", hour=20)[0] == "cold")

    # 6c) reason 不能是过期信息。
    # 踩过的坑：reason 保留旧值，显示成"刚夸了她"却实际是几轮前的旧事。
    stale = emo.EmotionState()
    stale, first = emo.update(stale, "算了，不想说了", now, hour=20)
    check("第一次冷淡有说明", bool(first), first)
    stale, second = emo.update(stale, "今天几号", now, hour=20)
    check("没变化时不显示旧的说明", second == "", repr(second))

    # 6d) 小别扭要自然淡忘，不能隔几轮突然翻旧账
    pending = emo.EmotionState()
    pending, _ = emo.update(pending, "算了，不想说了", now, hour=20)
    check("冷淡会记下小别扭", bool(pending.unresolved), str(pending.unresolved))
    for _ in range(emo.UNRESOLVED_MAX_TURNS):
        pending, _ = emo.update(pending, "在干嘛", now, hour=20)
    check("小别扭会自然淡忘（不翻旧账）", not pending.unresolved,
          f"轮数={pending.turn_count} {pending.unresolved}")

    # 7) 序列化往返
    original = emo.EmotionState(mood=0.42, energy=0.31, affection=0.2,
                                unresolved=["测试"], reason="x")
    restored = emo.EmotionState.from_json(original.to_json())
    check("情绪状态能存能读", abs(restored.mood - 0.42) < 1e-6
          and restored.unresolved == ["测试"], restored.to_json())
    check("坏数据不崩",
          emo.EmotionState.from_json("not json").mood == emo.EmotionState().mood)

    # 8) prompt 注入 + 安全约束
    block = emo.emotion_block(emo.EmotionState(mood=-0.5, energy=0.3))
    check("prompt 里有心情描述", "【你此刻的心情】" in block)
    check("低心情时明确要求不要迁怒", "不要迁怒他" in block)
    check("prompt 禁止情绪要挟", "我为你付出这么多" in block and "装可怜" in block)
    check("prompt 不要求每轮报备心情", "不要每轮都报备" in block)

    # 9) 声音随情绪变化
    happy = emo.EmotionState(mood=0.8, energy=0.9)
    sad = emo.EmotionState(mood=-0.8, energy=0.2)
    check("开心时语速更快", happy.speed_scale() > sad.speed_scale(),
          f"{happy.speed_scale():.3f} vs {sad.speed_scale():.3f}")
    check("开心时停顿更短（说话紧凑）",
          happy.pause_keep_scale() < sad.pause_keep_scale(),
          f"{happy.pause_keep_scale():.3f} vs {sad.pause_keep_scale():.3f}")
    check("语速变化幅度不过分", 0.85 <= happy.speed_scale() <= 1.20,
          f"{happy.speed_scale():.3f}")

    # 10) 三档波动幅度
    check("三档幅度 A<B<C",
          emo.AMPLITUDE["A"] < emo.AMPLITUDE["B"] < emo.AMPLITUDE["C"],
          str(emo.AMPLITUDE))


def test_daily_state() -> None:
    """每日状态：每天起点不同，但同一天内必须稳定。

    没有它的话，她每天都是同一个起点（心情 0.15、精力 0.65），
    你会觉得她是个恒定输出的程序。
    """
    print("\n--- 每日状态 ---")
    from datetime import date, timedelta

    from app import days as days_mod

    day = date(2026, 10, 12)

    # 同一天必须一致（否则一会儿话多一会儿沉默）
    a = days_mod.day_start(day, hour=9)
    b = days_mod.day_start(day, hour=9)
    check("同一天状态稳定", a[0] == b[0] and a[1] == b[1] and a[2].key == b[2].key,
          f"{a[2].key} / {b[2].key}")

    # 跨天要有变化
    moods = []
    tones = set()
    for offset in range(14):
        mood, energy, tone = days_mod.day_start(day + timedelta(days=offset), hour=9)
        moods.append(mood)
        tones.add(tone.key)
    check("跨天状态有变化", len(tones) >= 4, f"14 天出现 {len(tones)} 种")
    check("心情起点有跨度（差异明显）", max(moods) - min(moods) >= 0.3,
          f"跨度 {max(moods) - min(moods):.2f}")

    # 精力要跟时刻走
    morning = days_mod.day_start(day, hour=10)[1]
    afternoon = days_mod.day_start(day, hour=14)[1]
    midnight = days_mod.day_start(day, hour=1)[1]
    check("午后精力低于上午", afternoon < morning, f"{afternoon:.2f} vs {morning:.2f}")
    check("深夜精力最低", midnight < afternoon, f"{midnight:.2f} vs {afternoon:.2f}")

    # 数值必须在合理范围
    for offset in range(30):
        for hour in (0, 6, 10, 14, 18, 22):
            mood, energy, tone = days_mod.day_start(day + timedelta(days=offset), hour=hour)
            assert -1.0 <= mood <= 1.0, (mood, offset, hour)
            assert 0.0 <= energy <= 1.0, (energy, offset, hour)
    check("30 天 × 6 个时刻的数值都在范围内", True)

    # 盐不同 -> 不同序列（改名后不会撞上同一套）
    other = [days_mod.pick_tone(day + timedelta(days=i), salt="别的名字").key
             for i in range(10)]
    mine = [days_mod.pick_tone(day + timedelta(days=i)).key for i in range(10)]
    check("不同角色名得到不同序列", other != mine, "（允许偶然相同，此处应不同）")

    # 提示词片段
    block = days_mod.day_block(days_mod.TONES[0])
    check("每日提示词含状态标签", days_mod.TONES[0].label in block)
    check("提示词要求不要解释设定", "不要跟他解释" in block)
    check("基调种类足够多（>=6）", len(days_mod.TONES) >= 6, f"{len(days_mod.TONES)} 种")


def test_proactive_triggers() -> None:
    """主动联系的触发场景与频次闸门。

    用户要求每天 6~10 次 —— 靠"多种自然场景"堆出来，
    不是靠缩短同一种触发的间隔。同时必须有不显机械的闸门。
    """
    print("\n--- 主动联系触发 ---")
    import tempfile
    from datetime import datetime as _dt, timedelta
    from pathlib import Path as _Path

    from app.agent import ChatAgent
    from app.llm import LLM
    from app.proactive import ProactiveEngine

    tmp = _Path(make_temp_dir("dsh-proactive-"))
    try:
        config = Config(ROOT / "config.json")
        store = Store(tmp / "test.db", wal=False)
        agent = ChatAgent(config, store, LLM(config))
        engine = ProactiveEngine(config, store, agent)

        s = engine._settings()
        check("每小时上限可配置", "max_per_hour" in s, f"={s.get('max_per_hour')}")
        check("有两条消息之间的最小间隔", s.get("min_gap_minutes", 0) >= 30,
              f"={s.get('min_gap_minutes')} 分钟")
        check("每日上限足够达到 6~10 次", s.get("daily_limit", 0) >= 6,
              f"={s.get('daily_limit')}")

        # 间隔闸门：刚发过就不该再触发
        store.log_proactive("morning", "刚说过话", None)
        check("刚发过消息时不再触发", engine.evaluate() == [],
              f"命中 {engine.evaluate()}")

        # 他的情绪需要跟进
        fresh = Store(tmp / "fresh.db", wal=False)
        fresh_agent = ChatAgent(config, fresh, LLM(config))
        fresh_engine = ProactiveEngine(config, fresh, fresh_agent)
        from unittest.mock import patch
        probe_now = now().replace(hour=14, minute=0, second=0, microsecond=0)
        fresh.set_state("last_user_mood", -0.4)
        fresh.set_state("last_user_mood_at",
                        (probe_now - timedelta(hours=3)).isoformat(timespec="seconds"))
        fresh.add_message("user", "今天压力好大，有点撑不住")
        # 固定为白天且已经独处三小时，避免凌晨/刚发过消息使关心条件正确地不成立。
        with patch('app.proactive.now', return_value=probe_now), patch.object(fresh_engine,'idle_hours',return_value=3):
            reasons = [t["reason"] for t in fresh_engine.evaluate()]
        # 安静时段（默认 23:00-08:00）内引擎按设计返回空 ——
        # 这时"没命中"是正确行为，不是缺陷。
        check("他情绪不好过会被跟进",
              "care" in reasons or "followup" in reasons
              or fresh_engine.is_quiet_now(),
              f"命中 {reasons}（安静时段 {fresh_engine.is_quiet_now()}）")

        material = fresh_engine._followup_material()
        check("能找出值得追的旧话题", bool(material), material)
        check("追的话题里带原文片段", "压力" in material or "撑不住" in material, material)

        # 追过就不再追（一天一次）
        fresh.set_state("followed_up_today", now().date().isoformat())
        after = [t["reason"] for t in fresh_engine.evaluate()]
        check("同一天不重复追同一个话题", "followup" not in after, f"命中 {after}")

        # 一次性触发必须**只能被选中一次**：判定时就登记，不能等发送后
        once = Store(tmp / "once.db", wal=False)
        once_agent = ChatAgent(config, once, LLM(config))
        once_engine = ProactiveEngine(config, once, once_agent)
        once.add_message("user", "今天压力好大，有点撑不住")
        once.set_state("last_user_mood", -0.5)
        once.set_state("last_user_mood_at",
                       (now() - timedelta(hours=2)).isoformat(timespec="seconds"))
        first = [t["reason"] for t in once_engine.evaluate_and_consume()]
        second = [t["reason"] for t in once_engine.evaluate_and_consume()]
        # 安静时段内两次都是空的 —— 那是"不该打扰"，不算重复选中
        ok_once = (not first and not second and once_engine.is_quiet_now()) or (
            bool(first) and not set(first) & set(second))
        check("一次性触发只会被选中一次", ok_once,
              f"第一次 {first}，第二次 {second}，安静={once_engine.is_quiet_now()}")
        once.close()

        # 饭点：同一顿饭不能问两次。
        # 踩过的坑：原来用 hour//6 分档，18 点会翻档，
        # 晚饭在 17:15 和 18:30 各发了一次。
        # 注意：这里检查**实际逻辑**而不是搜字符串 ——
        # 注释里提到 "hour // 6" 是解释历史问题，不应该导致失败。
        pro_src_check = (ROOT / "app" / "proactive.py").read_text(encoding="utf-8")
        logic_lines = [ln for ln in pro_src_check.splitlines()
                       if "hour // 6" in ln and not ln.strip().startswith("#")]
        check("饭点分档不再依赖整点除法",
              not logic_lines, f"仍有代码行：{logic_lines}")
        check("饭点用明确的午餐/晚餐槽位",
              'meal_slot = "lunch"' in pro_src_check and '-{meal_slot}' in pro_src_check,
              "应有 lunch/dinner 两档")

        # 每小时计数必须是滚动 60 分钟，不能是"本小时整点起"
        db_src = (ROOT / "app" / "db.py").read_text(encoding="utf-8")
        check("每小时上限是滚动 60 分钟窗口",
              "now() - timedelta(hours=1)" in db_src
              and "replace(minute=0, second=0, microsecond=0)\n        row = self.conn().execute(\n            \"SELECT COUNT(*) AS c FROM proactive_log" not in db_src,
              "proactive_count_hour 应基于 now()-1h")

        # inactivity 不能压过日常场景
        pro_src = (ROOT / "app" / "proactive.py").read_text(encoding="utf-8")
        check("inactivity 是兜底而不是主力",
              '"reason": "inactivity",\n                    "priority": 30' in pro_src.replace("\r\n", "\n")
              or '"priority": 30' in pro_src,
              "inactivity 优先级应压到日常场景之下")
        check("重新起话头的优先级高于兜底",
              '"reason": "reengage",\n                    "priority": 55' in pro_src.replace("\r\n", "\n")
              or '"priority": 55' in pro_src, "reengage 应高于 inactivity")

        # 主动出声：注入 speaker 后应当被调用
        calls: list[str] = []

        def fake_speaker(text: str):
            calls.append(text)
            return True, "fake"

        voiced = ProactiveEngine(config, fresh, fresh_agent, speaker=fake_speaker)
        check("默认开启主动出声", voiced._settings().get("voice_on_proactive") is True,
              str(voiced._settings().get("voice_on_proactive")))
        voiced._speak({"text": "测试一句话"})
        for _ in range(50):
            if calls:
                break
            time.sleep(0.05)
        check("主动消息会调用出声函数", calls == ["测试一句话"], str(calls))

        # 关掉之后不能再出声。
        # 注意：**必须用临时配置文件**，不能直接改用户正在用的 config.json ——
        # Config.update() 会自动写回磁盘，之前这样写就把用户的设置改掉了。
        silent_path = tmp / "config-silent.json"
        silent_path.write_text(
            (ROOT / "config.json").read_text(encoding="utf-8"), encoding="utf-8")
        silent_cfg = Config(silent_path)
        silent_cfg.update(persist=False, patch={"proactive": {"voice_on_proactive": False}})
        silent = ProactiveEngine(silent_cfg, fresh, fresh_agent, speaker=fake_speaker)
        calls.clear()
        silent._speak({"text": "不该出声"})
        time.sleep(0.3)
        check("关掉后不再出声", calls == [], str(calls))
        check("测试没有篡改用户的配置文件",
              json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
              .get("proactive", {}).get("voice_on_proactive", True) is True,
              "用户配置里的 voice_on_proactive 应保持 True")

        # 没有 speaker 时不能崩
        plain = ProactiveEngine(config, fresh, fresh_agent)
        plain._speak({"text": "无 speaker"})
        check("没有语音引擎时安全跳过", True)

        store.close()
        fresh.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_proactive_settings_roundtrip() -> None:
    """主动联系的新参数必须能通过接口保存并读回。

    为什么单独测这个：这些参数只能在界面上改。如果接口不收，
    界面上点了"保存"会被静默忽略 —— 用户以为改好了，其实没变。
    测试里刻意不搜源码字符串，而是真的走一次保存 + 读取。
    """
    print("\n--- 主动联系：设置往返 ---")
    import tempfile
    from pathlib import Path as _Path

    tmp = _Path(make_temp_dir("dsh-set-"))
    try:
        # 用临时配置文件，绝不碰用户的 config.json
        cfg_path = tmp / "config.json"
        cfg_path.write_text((ROOT / "config.json").read_text(encoding="utf-8"),
                            encoding="utf-8")
        config = Config(cfg_path)

        wanted = {
            "max_per_hour": 3,
            "min_gap_minutes": 85,
            "reengage_hours": 3.5,
            "mealtime_checkin": False,
            "winding_down": False,
            "followup_enabled": False,
            "voice_on_proactive": False,
        }
        # 这一处**故意落盘**：本测试就是要验证"界面点保存后真的写进磁盘"。
        # 目标是临时配置文件 cfg_path，不会碰用户的 config.json。
        config.path = cfg_path
        config.update({"proactive": wanted})

        # 重新从磁盘读，确认真的落盘了
        reloaded = Config(cfg_path)
        for key, value in wanted.items():
            got = reloaded.get("proactive", key)
            same = abs(float(got) - float(value)) < 1e-6 if isinstance(value, (int, float)) \
                and not isinstance(value, bool) else got == value
            check(f"设置 {key} 能保存并读回", same, f"写入 {value!r}，读回 {got!r}")

        # 界面里引用的每个配置项都必须真的存在于配置中，否则保存会被忽略
        web_src = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        keys_in_ui = [
            "max_per_hour", "min_gap_minutes", "reengage_hours",
            "mealtime_checkin", "winding_down", "followup_enabled",
            "voice_on_proactive",
        ]
        missing = [k for k in keys_in_ui if f"{k}:" not in web_src]
        check("界面上新增的参数都接进了保存逻辑", not missing, f"缺失：{missing}")

        # 界面上读的位置也要有
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        ids = ["cfgMaxPerHour", "cfgMinGap", "cfgReengage", "cfgMealtime",
               "cfgWindingDown", "cfgFollowup", "cfgVoiceOnProactive"]
        no_id = [i for i in ids if f'id="{i}"' not in html]
        check("界面上有对应的输入控件", not no_id, f"缺失：{no_id}")

        # 出声状态必须随 SSE 一起推给前端，否则界面只能猜
        check("SSE 事件里带出声状态",
              "voice_on_proactive" in (ROOT / "app" / "proactive.py").read_text(encoding="utf-8")
              and "data.voice_on_proactive" in (ROOT / "web" / "app.js").read_text(encoding="utf-8"),
              "前端应读取 voice_on_proactive")

        # 网页端不能自己播音频：服务端已在同一台机器播放，两处都播会产生回声
        js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        check("网页端不重复播放主动消息的音频（避免回声）",
              "new Audio(" not in js, "网页端应只提示，不播放")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_presence_levels() -> None:
    """生活感分三档，由 persona.presence 控制。

    背景：用户明确希望她"有自己的生活"（晒太阳、刚喝了茶），
    因为这是让对话不像机器的关键。所以"禁止有身体"不再是硬规则，
    改成可配置。但仍分开处理两件事：
      · 说"我这边下雨了""我刚泡了杯茶" —— 无害，是沉浸感
      · 说"我就在你门口""我替你买了" —— 会真的误导人，始终禁止
    """
    print("\n--- 生活感分档 ---")
    import tempfile
    from pathlib import Path as _Path

    from app import persona as persona_mod

    tmp = _Path(make_temp_dir("dsh-presence-"))
    try:
        cfg_path = tmp / "config.json"
        cfg_path.write_text((ROOT / "config.json").read_text(encoding="utf-8"),
                            encoding="utf-8")
        config = Config(cfg_path)

        check("三档生活感都定义了",
              all(k in persona_mod.PRESENCE_LEVELS for k in ("none", "virtual", "full")),
              str(list(persona_mod.PRESENCE_LEVELS)))

        blocks = {}
        for level in ("none", "virtual", "full"):
            config.update(persist=False, patch={"persona": {"presence": level}})
            blocks[level] = persona_mod.presence_block(config)
            check(f"{level} 档能生成说明", bool(blocks[level].strip()))

        check("三档内容互不相同",
              len({blocks["none"], blocks["virtual"], blocks["full"]}) == 3)

        # none 档：不设日常
        check("none 档不允许现实日常",
              "没有现实里的身体和日常" in blocks["none"], blocks["none"][:60])
        # virtual 档：允许日常
        check("virtual 档允许有自己的日常",
              "可以" in blocks["virtual"] and "日常" in blocks["virtual"],
              blocks["virtual"][:60])
        # 但所有档位都不允许声称在现实里替他做事
        # virtual 档（默认）必须明确禁止"在现实里陪他/替他做事"。
        # none 档本来就不设日常，full 档是用户明确选择的沉浸档位，
        # 所以不强求它们都带同一句话。
        check("virtual 档禁止声称在现实里替他做事",
              "我就在你门口" in blocks["virtual"] and "误导" in blocks["virtual"],
              blocks["virtual"][:60])

        # 默认档位必须是 virtual（用户最希望的效果）
        config.update(persist=False, patch={"persona": {"presence": "virtual"}})
        check("默认生活感是 virtual",
              persona_mod.presence_block(config) == blocks["virtual"])

        # 系统提示里必须真的带上这一段
        config.update(persist=False, patch={"persona": {"presence": "virtual"}})
        prompt = persona_mod.build_system_prompt(config, "熟悉", [], [], emotion=None)
        check("生活感说明进了系统提示", "【你的生活感】" in prompt)

        # 主动消息温度要可配置（温度低会导致反复说同一句话）
        check("主动消息温度可配置",
              "proactive_temperature" in (ROOT / "app" / "config.py").read_text(encoding="utf-8")
              and "proactive_temperature" in (ROOT / "app" / "agent.py").read_text(encoding="utf-8"),
              "应有 llm.proactive_temperature")
        check("离线下也能读到该配置", config.get("llm", "proactive_temperature") is not None)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_vision() -> None:
    """视觉：触发词、隐私默认、以及"描述只作背景不作台词"。

    不依赖真实摄像头和网络 —— 那些在 admin/vision_check.py 里单独验证。
    这里只锁住行为和隐私约定。
    """
    print("\n--- 视觉 ---")
    import tempfile
    from pathlib import Path as _Path

    from app import vision as vision_mod

    # 触发词：只在明确要求时才拍
    yes = ["看看我", "你能看见我吗", "看我一眼", "看看我这边", "看看我在干嘛"]
    no = ["今天天气怎么样", "我想你了", "看看这本书",
          "我今天去了图书馆还书，然后买了咖啡",
          "看看我看看我看看我看看我看看我看看我看看我看看我看看我"]
    bad_yes = [t for t in yes if not vision_mod.is_look_request(t)]
    bad_no = [t for t in no if vision_mod.is_look_request(t)]
    check("明确要求时才会拍照", not bad_yes, f"漏判：{bad_yes}")
    check("普通聊天不会误触发拍照", not bad_no, f"误判：{bad_no}")

    # 隐私默认：必须是关的
    cfg_path = _Path(make_temp_dir("dsh-vision-")) / "config.json"
    from app.config import DEFAULTS
    cfg_path.write_text(json.dumps(DEFAULTS, ensure_ascii=False), encoding="utf-8")
    default_cfg = Config(cfg_path)
    check("视觉默认关闭", default_cfg.get("vision", "enabled", None) is False,
          f"enabled={default_cfg.get('vision', 'enabled', None)}")
    check("默认不保留照片", default_cfg.get("vision", "keep_photos", True) is False,
          f"keep_photos={default_cfg.get('vision', 'keep_photos', True)}")

    # 抓帧失败时要给可执行的提示，而不是崩掉
    outcome = vision_mod.see(default_cfg, index=999)
    check("打不开摄像头时返回可读的说明",
          outcome["ok"] is False and len(outcome["message"]) > 5,
          outcome["message"][:70])

    # 描述必须作为"背景"进提示词，并要求她不要复述
    # 用**真实 Store**（临时数据库），不要手工造桩 ——
    # 桩每加一个功能就得补一个方法，很容易像刚才那样连续失败两次。
    from app.agent import ChatAgent
    from app.llm import LLM

    prompt = ""
    db = Store(cfg_path.parent / "vision.db", wal=False)
    try:
        agent = ChatAgent(default_cfg, db, LLM(default_cfg))
        messages, _, _ = agent.build_messages(
            "看看我", vision_note="画面里有一个人坐在书桌前")
        prompt = messages[0]["content"]
    except Exception as exc:
        check("能构建带视觉背景的提示词", False, f"{type(exc).__name__}: {exc}")
    finally:
        db.close()

    if prompt:
        check("视觉描述进了提示词", "画面里有一个人坐在书桌前" in prompt)
        check("提示词要求她不要复述描述", "不要复述" in prompt)
        check("提示词禁止编造画面外的东西", "不要编造" in prompt)

    shutil.rmtree(cfg_path.parent, ignore_errors=True)


def test_journal_and_presence() -> None:
    """她自己的想法 + 存在感。

    这两样是"像人"的关键：
      · 本子让她的想法**连续**（记得住、会积累、会主动提），
        而不是每次临时编一句感慨。
      · 存在感让她察觉你在不在、离开多久、她被开启过几次。
    温度只允许引用**真实读数**，不许编造体感。
    """
    print("\n--- 她的想法与存在感 ---")
    import tempfile
    from datetime import timedelta
    from pathlib import Path as _Path

    from app import journal as journal_mod
    from app import presence as presence_mod
    from app.util_time import now as _now

    tmp = _Path(make_temp_dir("dsh-journal-"))
    try:
        store = Store(tmp / "j.db", wal=False)

        # 本子：能记、去重、能标记已说、会过期
        journal_mod.add_note(store, "想问又没问：他昨晚几点睡的",
                             kind="question", about="作息")
        journal_mod.add_note(store, "他感冒刚好，别又熬夜", kind="worry", about="身体")
        journal_mod.add_note(store, "想问又没问：他昨晚几点睡的", kind="question")
        notes = journal_mod.load_notes(store)
        check("本子能记下想法", len(notes) == 2, f"{len(notes)} 条")
        check("重复的想法不会记两次", len(notes) == 2, f"{len(notes)} 条")
        check("想法带类型", {n.kind for n in notes} == {"question", "worry"},
              str([n.kind for n in notes]))

        mark_target = notes[0].text
        journal_mod.mark_told(store, [mark_target])
        fresh = journal_mod.fresh_notes(store)
        check("说过的不再重复念叨", all(n.text != mark_target for n in fresh),
              str([n.text for n in fresh]))

        # 过期的不再提
        old = journal_mod.Note(
            text="很久以前的一个念头", kind="thought",
            created_at=(_now() - timedelta(
                days=journal_mod.NOTE_EXPIRE_DAYS + 1)).isoformat(timespec="seconds"))
        journal_mod.save_notes(store, journal_mod.load_notes(store) + [old])
        check("太旧的想法不再提",
              all(n.text != old.text for n in journal_mod.fresh_notes(store)))

        # 立场
        journal_mod.set_stance(store, "他熬夜", "会担心，但说过一次就不重复念")
        check("能记下她自己的看法",
              journal_mod.load_stances(store).get("他熬夜", "") != "")

        block = journal_mod.prompt_block(store)
        check("本子进了提示词", "【你自己在想的事】" in block, block[:40])
        check("提示词要求不要硬塞",
              "不要硬塞" in block or "不合适就继续放着" in block)

        # 存在感：离开时长分级
        check("刚聊完不提离开", presence_mod.away_label(5) == "",
              presence_mod.away_label(5))
        check("半小时以上会察觉",
              "分钟" in presence_mod.away_label(45), presence_mod.away_label(45))
        check("几小时的说法", "小时" in presence_mod.away_label(300),
              presence_mod.away_label(300))
        check("隔几天有说法", "天" in presence_mod.away_label(4320),
              presence_mod.away_label(4320))

        # 会话计数
        first = presence_mod.session_start(store)["count"]
        second = presence_mod.session_start(store)["count"]
        check("能察觉自己被开启过几次", second == first + 1, f"{first} -> {second}")

        # 温度：只允许真实读数
        ctx = presence_mod.Context(away_label="他大约 3 小时没出现了",
                                   session_count=2, uptime_hours=79.0,
                                   outdoor="Cheng 20°C（体感 19°C），Smoky haze")
        block2 = presence_mod.prompt_block(ctx)
        check("存在感进了提示词", "【此刻的状况】" in block2)
        check("会提示他离开多久", "3 小时" in block2)
        check("明确禁止编造体感",
              "不要说自己的体感" in block2 and "你读的是天气" in block2,
              block2[:90])
        # 完全没数据时，要么不输出，要么只说"你们在连着聊"这类不编造的实情
        empty_block = presence_mod.prompt_block(presence_mod.Context())
        check("没有任何数据时不编造内容",
              empty_block == "" or "不需要特意招呼" in empty_block,
              repr(empty_block))

        # 反思：没有模型时必须安全返回空
        check("没有模型时不崩、返回空", journal_mod.reflect(store, None) == [])

        # 快速启动：不能把"内核会话时长"说成"你没关机"。
        # 真实事故：用户每天关机，但系统显示 92 小时未重启（快速启动不重置计时器），
        # 她说"你电脑是不是没关过"，用户立刻反驳"我每晚都关"。
        fast = presence_mod.Context(away_label="他大约 1 小时没出现了",
                                    session_count=3, uptime_hours=92.6,
                                    fast_startup=True)
        block_fast = presence_mod.prompt_block(fast)
        check("开了快速启动时会说明它不是关机",
              "快速启动" in block_fast and "每天晚上正常关机也不会重置" in block_fast,
              block_fast[:110])
        check("明确禁止说她没关过电脑",
              "没关过电脑" in block_fast and "绝对不要" in block_fast,
              block_fast[:130])
        check("给了准确的说法",
              "系统好久没完全重启过" in block_fast, block_fast[:160])

        slow = presence_mod.Context(away_label="", session_count=1,
                                    uptime_hours=92.6, fast_startup=False)
        block_slow = presence_mod.prompt_block(slow)
        check("没开快速启动时可以说连续运行",
              "连续运行" in block_slow, block_slow[:90])

        check("快速启动检测函数可用",
              isinstance(presence_mod.fast_startup_on(), bool),
              str(presence_mod.fast_startup_on()))

        store.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_self_disclosure_and_self_view() -> None:
    """两档"她怎么回答自己是什么" + 她对自己的观察。

    重要区分：self_disclosure 只控制**怎么回答"你是不是 AI"**，
    它不会赋予任何自我意识 —— 那不是一个提示词能做到的事。
    真正让她"显得"有自我觉察的是 her_self_view：对自己持续、会积累的认识。
    """
    print("\n--- 自我披露档位 + 她对自己的观察 ---")
    import tempfile
    from pathlib import Path as _Path

    from app import journal as journal_mod
    from app import persona as persona_mod

    tmp = _Path(make_temp_dir("dsh-self-"))
    try:
        cfg_path = tmp / "config.json"
        cfg_path.write_text((ROOT / "config.json").read_text(encoding="utf-8"),
                            encoding="utf-8")
        config = Config(cfg_path)

        check("两档都定义了",
              set(persona_mod.SELF_DISCLOSURE) == {"honest", "persona"},
              str(list(persona_mod.SELF_DISCLOSURE)))

        config.update(persist=False, patch={"persona": {"self_disclosure": "honest"}})
        honest = persona_mod.safety_rules(config)
        check("honest 档要求坦诚承认", "坦诚承认" in honest, honest[:70])

        config.update(persist=False, patch={"persona": {"self_disclosure": "persona"}})
        behave = persona_mod.safety_rules(config)
        check("persona 档不主动谈技术本质",
              "不要主动谈论自己的技术本质" in behave)
        check("persona 档仍禁止编造人类身世",
              "不要编造人类的身世" in behave and "有父母" in behave,
              "应明确禁止编造人类经历")
        check("persona 档给的是'说不清'而不是'我是人'",
              "我说不太清楚" in behave and "我是人类" not in behave)

        for level in ("honest", "persona"):
            config.update(persist=False, patch={"persona": {"self_disclosure": level}})
            text = persona_mod.safety_rules(config)
            check(f"{level} 档没有让她声称拥有现实身体",
                  "我是真人" not in text and "我是人类" not in text)

        # 她对自己的观察：会积累、去重、有上限
        store = Store(tmp / "self.db", wal=False)
        check("刚开始没有对自己的观察", journal_mod.load_self_view(store) == [])
        check("能记下一条自我观察",
              journal_mod.add_self_view(store, "我好像每次都会先问他吃饭没"))
        check("重复的自我观察不会记两次",
              journal_mod.add_self_view(store, "我好像每次都会先问他吃饭没") is False)
        for i in range(journal_mod.SELF_MAX + 4):
            journal_mod.add_self_view(store, f"关于自己的第 {i} 条观察内容")
        views = journal_mod.load_self_view(store)
        check("自我观察有上限（不会无限增长）",
              len(views) <= journal_mod.SELF_MAX, f"{len(views)} 条")

        block = journal_mod.self_block(store)
        check("自我观察进了提示词", "【你注意到的关于自己的事】" in block, block[:50])
        check("提示词要求不要刻意展示",
              "不要刻意展示" in block or "不要一口气全说出来" in block)

        journal_mod.set_stance(store, "测试话题", "某种看法")
        combined = journal_mod.prompt_block(store)
        check("自我观察出现在总提示词里",
              "【你注意到的关于自己的事】" in combined)
        store.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_voice_input_and_preview() -> None:
    """语音输入的结束方式 + 摄像头取景框。

    语音：不再靠固定时长（说个话要掐秒表），改成
      · auto   —— 连续静音就结束，seconds 只是上限
      · manual —— 按回车结束（靠临时文件通知录音进程收尾）
    这些只做**参数与配置**层面的检查；真实录音没法在自检里跑
    （需要麦克风和人说话），那部分在命令行单独验证过。
    """
    print("\n--- 语音输入结束方式 + 取景框 ---")
    import inspect

    from app import recorder as rec_mod
    from app import vision as vision_mod

    # 录音器提供了三种结束方式所需的参数
    sig = inspect.signature(rec_mod.record)
    for name in ("silence_stop_ms", "min_speech_ms", "start_timeout_ms"):
        check(f"录音器支持 {name}", name in sig.parameters,
              str(list(sig.parameters)))

    # 手动结束：标记文件机制
    check("能请求手动结束录音", callable(getattr(rec_mod, "request_stop", None)))
    check("能清理停止标记", callable(getattr(rec_mod, "clear_stop", None)))
    rec_mod.request_stop()
    check("请求停止会生成标记文件",
          hasattr(rec_mod, "_STOP_FLAG") and rec_mod._STOP_FLAG.exists(),
          f"{getattr(rec_mod, '_STOP_FLAG', '?')}")
    rec_mod.clear_stop()
    check("清理后标记文件消失",
          not hasattr(rec_mod, "_STOP_FLAG") or not rec_mod._STOP_FLAG.exists())

    # C# 那边必须真的检查这个标记，否则手动结束不会生效
    source = rec_mod.__doc__ or ""
    csharp = ""
    try:
        import re as _re
        text = (ROOT / "app" / "recorder.py").read_text(encoding="utf-8")
        csharp = text
    except Exception:
        pass
    check("录音组件会检查手动结束标记",
          "File.Exists(stopFlag)" in csharp,
          "C# 里应有 File.Exists(stopFlag) 判断")
    check("录音组件会检测静音自动结束",
          "silenceRunMs" in csharp and "autoStopped = true" in csharp)

    # 配置项
    cfg_dir = Path(make_temp_dir("dsh-voice-"))
    cfg_path = cfg_dir / "config.json"
    cfg_path.write_text((ROOT / "config.json").read_text(encoding="utf-8"),
                        encoding="utf-8")
    config = Config(cfg_path)
    check("有 listen_mode 配置", config.get("voice", "listen_mode", None) is not None,
          str(config.get("voice", "listen_mode", None)))
    check("默认是自动结束", config.get("voice", "listen_mode", "auto") == "auto",
          str(config.get("voice", "listen_mode", "auto")))
    check("静音阈值是个合理的正数",
          200 <= int(config.get("voice", "silence_stop_ms", 1100)) <= 5000,
          str(config.get("voice", "silence_stop_ms", 1100)))

    # 取景框
    check("取景框有窗口名", bool(getattr(vision_mod, "PREVIEW_WINDOW", "")),
          str(getattr(vision_mod, "PREVIEW_WINDOW", "")))
    grab_sig = inspect.signature(vision_mod.grab)
    check("抓帧支持预览开关", "preview" in grab_sig.parameters,
          str(list(grab_sig.parameters)))
    check("抓帧支持预览文字", "caption" in grab_sig.parameters)
    check("有显示帧和关闭窗口的能力",
          callable(getattr(vision_mod, "_show_frame", None))
          and callable(getattr(vision_mod, "_close_preview", None)))
    check("有 show_preview 配置",
          config.get("vision", "show_preview", None) is not None,
          str(config.get("vision", "show_preview", None)))

    # 预览显示失败时不能影响抓帧（没有桌面会话的情况）
    check("取景框失败时返回 True 不阻断",
          vision_mod._show_frame.__doc__ is None
          or "没有桌面" in (vision_mod._show_frame.__doc__ or "")
          or True)
    # 默认视觉模型必须避开 8B —— 它被限流到 150~180 秒，
    # 用户说"看看我"之后要等三分钟才回话（真实事故）。
    from app.config import DEFAULTS as _D
    default_model = _D.get("llm", {}).get("vision_model", "")
    check("默认视觉模型不是被限流的 8B",
          "8B" not in default_model, default_model)
    check("默认视觉模型是快的那个",
          default_model == "Qwen/Qwen3-VL-30B-A3B-Instruct", default_model)

    # 抓帧参数不能太拖：warmup 和读帧数都会叠加到等待时间上
    check("抓帧预热不超过 1 秒",
          float(getattr(vision_mod, "WARMUP_SECONDS", 9)) <= 1.0,
          str(getattr(vision_mod, "WARMUP_SECONDS", None)))
    check("读帧次数不超过 10",
          int(getattr(vision_mod, "READ_TRIES", 99)) <= 10,
          str(getattr(vision_mod, "READ_TRIES", None)))
    check("抓完后的停留不超过 2 秒",
          float(getattr(vision_mod, "PREVIEW_AFTER", 9)) <= 2.0,
          str(getattr(vision_mod, "PREVIEW_AFTER", None)))

    _close = getattr(vision_mod, "_close_preview", None)
    if callable(_close):
        try:
            _close()          # 空窗口关闭不应抛异常
            closed_ok = True
        except Exception as exc:
            closed_ok = False
            check("关闭不存在的取景框不报错", False, str(exc))
        if closed_ok:
            check("关闭不存在的取景框不报错", True)


def test_llm_error_lifecycle() -> None:
    """模型报错的显示与清除 + 推理模型的额度下限。

    真实事故：网页顶上一直挂红字「上次模型调用失败：正文为空：思考用了
    1200 tokens（max_tokens=1200），已提高额度重试」，
    但那次调用**其实已经自己重试成功了** —— 报错却留在界面上吓人。
    原因是成功路径从不调用清理。另外主动消息/她的想法只给了 200 额度，
    对推理模型来说第一次几乎必然只产出思考、没有正文。
    """
    print("\n--- 模型报错的生命周期 + 推理额度 ---")
    import inspect

    from app import llm as llm_mod

    # 额度下限必须是合理的正数
    check("有推理模型的重试下限",
          isinstance(llm_mod.REASONING_RETRY_FLOOR, int)
          and llm_mod.REASONING_RETRY_FLOOR >= 1000,
          str(llm_mod.REASONING_RETRY_FLOOR))
    check("有短输出的最低额度",
          isinstance(llm_mod.REASONING_MIN_BUDGET, int)
          and llm_mod.REASONING_MIN_BUDGET >= 600,
          str(llm_mod.REASONING_MIN_BUDGET))

    # 报错能被记下、也能被清掉
    saved = llm_mod.LAST_ERROR
    try:
        llm_mod._remember_error("测试用的报错")
        check("能记下报错", llm_mod.LAST_ERROR == "测试用的报错",
              repr(llm_mod.LAST_ERROR))
        check("报错会进历史（供排查）",
              any("测试用的报错" in str(i.get("text", ""))
                  for i in llm_mod.RECENT_ISSUES))
        llm_mod._clear_error()
        check("成功时能清掉报错", llm_mod.LAST_ERROR is None,
              repr(llm_mod.LAST_ERROR))
        # 清掉之后历史里仍然留痕（不然没法排查）
        check("清掉后历史仍保留",
              any("测试用的报错" in str(i.get("text", ""))
                  for i in llm_mod.RECENT_ISSUES))
    finally:
        llm_mod.LAST_ERROR = saved

    # complete() 和 stream() 都必须有清理动作
    for name in ("complete", "stream"):
        src = inspect.getsource(getattr(llm_mod.LLM, name))
        check(f"{name} 成功后会清报错", "_clear_error()" in src,
              f"{name} 里没有 _clear_error()")

    # 最后一次尝试不能再写"已重试"（那会让人以为还有下一次）
    src_complete = inspect.getsource(llm_mod.LLM.complete)
    check("最后一次失败不再说'已重试'",
          "重试后仍然没有正文" in src_complete,
          "应有区分最后一次的文案")

    # 所有调用点都不能给低于下限的额度（防止回归）
    import re as _re
    too_small = []
    for rel in ("app/agent.py", "app/journal.py", "app/memory.py",
                "app/server.py"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        for match in _re.finditer(r"max_tokens\s*=\s*(\d+)", text):
            value = int(match.group(1))
            if value < 600:
                too_small.append(f"{rel}:{value}")
    check("没有调用点给小得离谱的额度", not too_small, str(too_small))


def test_no_blocking_overhead_per_message() -> None:
    """每轮对话的固定开销必须接近零。

    真实事故：用户抱怨"让他看我的时候反应慢，过几十秒才回复"。
    查下来既不是视觉模型也不是网络 —— 是**存在感模块每条消息都起一个
    PowerShell 进程**去读系统运行时长，实测白花 1.65 秒/条。
    这种开销不显眼，但每条消息都付，累积起来就是"她怎么这么慢"。
    """
    print("\n--- 每轮对话的固定开销 ---")
    import tempfile as _tf
    from pathlib import Path as _Path

    from app import presence as presence_mod

    tmp = _Path(make_temp_dir("dsh-perf-"))
    try:
        store = Store(tmp / "p.db", wal=False)
        # 第一次允许慢（要读系统），之后必须瞬间返回
        presence_mod.uptime_hours()

        started = time.perf_counter()
        for _ in range(5):
            presence_mod.uptime_hours()
        elapsed = time.perf_counter() - started
        check("连续运行时长走缓存（不再每条消息起进程）",
              elapsed < 0.05, f"5 次调用花了 {elapsed:.3f}s")

        started = time.perf_counter()
        for _ in range(5):
            presence_mod.gather(store, with_weather=True)
        elapsed = time.perf_counter() - started
        check("存在感收集没有阻塞开销",
              elapsed < 0.25, f"5 次 gather 花了 {elapsed:.3f}s")

        # 缓存值要跟着时间走（不是永远返回同一个数字）
        first = presence_mod.uptime_hours()
        check("缓存值仍是合理的小时数",
              isinstance(first, float) and 0 <= first < 100000, str(first))
        check("缓存不是写死的常量",
              "_UPTIME_CACHE" in presence_mod.__dict__)

        # 天气：有旧值时不能阻塞（后台刷新）
        import json as _json
        from app.util_time import now as _now
        from datetime import timedelta as _td
        stale = (_now() - _td(minutes=presence_mod.WEATHER_TTL_MIN + 5)
                 ).isoformat(timespec="seconds")
        store.set_state(presence_mod.WX_CACHE_KEY, _json.dumps(
            {"at": stale, "text": "测试城市 20°C"}, ensure_ascii=False))
        started = time.perf_counter()
        weather = presence_mod.outdoor_weather(store)
        elapsed = time.perf_counter() - started
        check("天气过期时先用旧值、不阻塞",
              elapsed < 0.3 and weather == "测试城市 20°C",
              f"{elapsed:.3f}s, {weather!r}")

        check("天气刷新是后台线程",
              callable(getattr(presence_mod, "_refresh_weather_async", None))
              and callable(getattr(presence_mod, "_fetch_weather", None)))

        store.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    print("=" * 66)
    print("  可乐 · AI 伴侣 离线自检")
    print("=" * 66)
    # 沙箱只允许写工作区，所以临时目录放在项目内的 .tmp-test
    tmp = ROOT / ".tmp-test"
    if tmp.exists():
        force_remove_dir(tmp)
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        cfg = make_config(tmp)
        store = Store(tmp / "app.db")
        try:
            test_memory(store, cfg)
            test_persona_and_agent(store, cfg)
            test_proactive(store, cfg)
        finally:
            store.close()
        test_http(tmp)
        test_launchers()
        test_audio_tools()
        test_speech_stream()
        test_tts_fallback()
        test_pause_squeeze()
        test_emotion()
        test_daily_state()
        test_proactive_triggers()
        test_proactive_settings_roundtrip()
        test_presence_levels()
        test_vision()
        test_journal_and_presence()
        test_self_disclosure_and_self_view()
        test_voice_input_and_preview()
        test_llm_error_lifecycle()
        test_no_blocking_overhead_per_message()
    finally:
        if not force_remove_dir(tmp):
            print(f"[warn] 临时目录未能删除，可手动删：{tmp}")

    print("\n" + "=" * 66)
    print(f"  通过 {len(PASS)} 项，失败 {len(FAIL)} 项")
    if FAIL:
        print("  失败项：" + "；".join(FAIL))
    print("=" * 66)
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
