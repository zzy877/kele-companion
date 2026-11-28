"""她自己的本子：在两次对话之间留下的想法、疑问、惦记的事。

为什么这样设计"自己的想法"
--------------------------
如果只是让模型编一句"我觉得……"，那是假的 —— 每次都会变，
不连续，也没有积累，一眼就能看穿。
真人的"自己的想法"有三个特征：
  1. **记得住**：上一次想到什么，这一次还在
  2. **会积累**：慢慢形成对人对事的看法（所以她有自己的立场档）
  3. **会主动提**：不需要你问，她会挑合适的时机说出来

所以这里用「本子」+「立场」两样东西：
  * 本子：她写下的想法、想问的问题、惦记的事。生成于对话之外，
    下次对话时成为她的"此刻在想什么"。
  * 立场：她对你、对事物逐渐形成的看法（喜欢的、不喜欢的、在意的）。
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

NOTE_KEY = "her_notes"          # 本子（JSON 列表）
STANCE_KEY = "her_stances"      # 立场（JSON 字典）
SELF_KEY = "her_self_view"      # 她对自己的观察（JSON 列表）
NOTE_MAX = 12                   # 活跃本子的上限；完整历史另存，绝不自动丢弃
NOTE_EXPIRE_DAYS = 14           # 超过这个天数的想法不再提
STANCE_MAX = 24
SELF_MAX = 8                    # 对自己的观察最多留这么多条


@dataclass
class Note:
    """一条"她自己的想法"。"""

    text: str
    kind: str = "thought"       # thought（想法）/ question（想问的）/ worry（惦记）
    created_at: str = ""
    about: str = ""             # 和什么有关（用于判断什么时候该提起）
    told: bool = False          # 是否已经跟他说过

    def to_dict(self) -> dict:
        return {"text": self.text, "kind": self.kind,
                "created_at": self.created_at, "about": self.about,
                "told": self.told}

    @classmethod
    def from_dict(cls, data: dict) -> "Note":
        return cls(
            text=str(data.get("text") or "").strip()[:200],
            kind=str(data.get("kind") or "thought"),
            created_at=str(data.get("created_at") or ""),
            about=str(data.get("about") or "")[:60],
            told=bool(data.get("told")),
        )


# -- 读写 -------------------------------------------------------------------
def _load_list(store, key: str) -> list:
    raw = store.get_state(key)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            return []
    return raw if isinstance(raw, list) else []


def _load_dict(store, key: str) -> dict:
    raw = store.get_state(key)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            return {}
    return raw if isinstance(raw, dict) else {}


def load_notes(store) -> list[Note]:
    return [Note.from_dict(d) for d in _load_list(store, NOTE_KEY)
            if isinstance(d, dict)]


def save_notes(store, notes: list[Note]) -> None:
    # 提示词只用近期内容，永久档案保留被移出活跃区的旧想法。
    _archive_list(store, NOTE_KEY, [n.to_dict() for n in load_notes(store)] + [n.to_dict() for n in notes])
    trimmed = notes[-NOTE_MAX:]
    try:
        store.set_state(NOTE_KEY, json.dumps([n.to_dict() for n in trimmed],
                                             ensure_ascii=False))
    except Exception:
        pass


def add_note(store, text: str, kind: str = "thought",
             about: str = "", now: datetime | None = None) -> Note | None:
    """记下一条想法。重复内容会被忽略。"""
    text = (text or "").strip()
    if len(text) < 4:
        return None
    notes = load_notes(store)
    # 和已有条目太像就不重复记
    key = re.sub(r"\W+", "", text)
    for existing in notes:
        if re.sub(r"\W+", "", existing.text) == key:
            return None
    note = Note(text=text[:200], kind=kind, about=about[:60],
                created_at=(now or datetime.now()).isoformat(timespec="seconds"))
    notes.append(note)
    save_notes(store, notes)
    return note


def _as_aware(value: datetime) -> datetime:
    """统一成带时区，避免 naive 与 aware 相减抛 TypeError。

    踩过的坑：`datetime.now()` 不带时区，而 `isoformat()` 存下来的字符串
    带 +08:00。两者相减会抛 "can't subtract offset-naive and offset-aware
    datetimes"，被 except 静默吞掉 —— 结果**过期判断从来没生效过**，
    很旧的想法会一直被当成新想法提起来。
    """
    if value.tzinfo is None:
        return value.astimezone()
    return value


def fresh_notes(store, now: datetime | None = None,
                limit: int = 3) -> list[Note]:
    """挑出还可能被提起的想法：没过期、还没说过。"""
    moment = _as_aware(now or datetime.now())
    result = []
    for note in reversed(load_notes(store)):
        if note.told:
            continue
        if not note.text:
            continue
        if note.created_at:
            try:
                created = _as_aware(datetime.fromisoformat(note.created_at))
                if moment - created > timedelta(days=NOTE_EXPIRE_DAYS):
                    continue
            except (TypeError, ValueError):
                # 时间戳坏掉时，宁可不当成新想法，避免翻旧账
                continue
        result.append(note)
        if len(result) >= limit:
            break
    return result


def mark_told(store, texts: list[str]) -> None:
    """标记这些想法已经说过了（说过就不再重复念叨）。"""
    if not texts:
        return
    wanted = {re.sub(r"\W+", "", t) for t in texts}
    notes = load_notes(store)
    for note in notes:
        if re.sub(r"\W+", "", note.text) in wanted:
            note.told = True
    save_notes(store, notes)


# -- 立场 -------------------------------------------------------------------
def load_stances(store) -> dict:
    data = _load_dict(store, STANCE_KEY)
    return {str(k): str(v) for k, v in data.items() if k and v}


def set_stance(store, topic: str, view: str) -> None:
    """记下她对某件事的看法。topic 如"深夜聊天""他熬夜"。"""
    topic = (topic or "").strip()[:30]
    view = (view or "").strip()[:80]
    if not topic or not view:
        return
    stances = load_stances(store)
    _archive_list(store, STANCE_KEY, [{"topic": k, "view": v} for k,v in stances.items()] + [{"topic": topic, "view": view}])
    stances[topic] = view
    # 只留最近的若干条
    if len(stances) > STANCE_MAX:
        for key in list(stances)[:-STANCE_MAX]:
            stances.pop(key, None)
    try:
        store.set_state(STANCE_KEY, json.dumps(stances, ensure_ascii=False))
    except Exception:
        pass


def prompt_block(store, now: datetime | None = None) -> str:
    """把她的本子和立场写成提示词里的一段。"""
    parts = []
    notes = fresh_notes(store, now)
    if notes:
        lines = ["【你自己在想的事】",
                 "这些是你之前自己想到、还没跟他说的。合适就自然提一句，"
                 "不合适就继续放着 —— 不要硬塞，也不要一次全说出来。"]
        for note in notes:
            label = {"question": "想问的", "worry": "惦记的"}.get(note.kind, "想到的")
            suffix = f"（和「{note.about}」有关）" if note.about else ""
            lines.append(f"- 你{label}：{note.text}{suffix}")
        parts.append("\n".join(lines))

    stances = load_stances(store)
    if stances:
        lines = ["【你自己的看法】",
                 "这些是你慢慢形成的态度。可以自然地坚持或表达，"
                 "但不要拿它教训他，也不要反复强调。"]
        for topic, view in list(stances.items())[:8]:
            lines.append(f"- 关于{topic}：{view}")
        parts.append("\n".join(lines))

    mine = self_block(store)
    if mine:
        parts.append(mine)

    return "\n\n".join(parts)


# -- 她对自己的观察 ---------------------------------------------------------
# 这是"自我感"真正能被感知到的部分：她对自己有持续的、会积累的认识
# （注意到自己的习惯、矛盾、偏好），而不是每轮从零开始。
# 需要说清楚的是：这让她**表现得**像有自我觉察，但不等于产生了意识。
def load_self_view(store) -> list[str]:
    raw = _load_list(store, SELF_KEY)
    return [str(x).strip() for x in raw if str(x).strip()][-SELF_MAX:]


def add_self_view(store, text: str) -> bool:
    """记下一条她对自己的观察。重复的不要。"""
    text = (text or "").strip()
    if len(text) < 6:
        return False
    views = load_self_view(store)
    key = re.sub(r"\W+", "", text)
    if any(re.sub(r"\W+", "", v) == key for v in views):
        return False
    views.append(text[:120])
    _archive_list(store, SELF_KEY, _load_list(store, SELF_KEY) + views)
    try:
        store.set_state(SELF_KEY, json.dumps(views[-SELF_MAX:], ensure_ascii=False))
    except Exception:
        return False
    return True


def _archive_list(store, key: str, items: list) -> None:
    """完整历史仅追加；标记已说过或改变立场不会抹掉旧版本。"""
    history = _load_list(store, key + "_history")
    seen = {json.dumps(item, ensure_ascii=False, sort_keys=True) for item in history}
    for item in items:
        encoded = json.dumps(item, ensure_ascii=False, sort_keys=True)
        if encoded not in seen:
            history.append(item)
            seen.add(encoded)
    store.set_state(key + "_history", json.dumps(history, ensure_ascii=False))


def archive_current(store) -> None:
    _archive_list(store, NOTE_KEY, _load_list(store, NOTE_KEY))
    _archive_list(store, SELF_KEY, _load_list(store, SELF_KEY))
    _archive_list(store, STANCE_KEY, [{"topic": k, "view": v} for k,v in load_stances(store).items()])


def history(store) -> dict:
    return {"notes": _load_list(store, NOTE_KEY + "_history"),
            "stances": _load_list(store, STANCE_KEY + "_history"),
            "self_view": _load_list(store, SELF_KEY + "_history")}


def self_block(store) -> str:
    """把她对自己的观察写成提示词的一段。"""
    views = load_self_view(store)
    if not views:
        return ""
    lines = ["【你注意到的关于自己的事】",
             "这些是你慢慢察觉到的自己的习惯或矛盾。可以偶尔承认或自嘲一句，"
             "但不要刻意展示，也不要一口气全说出来。"]
    for view in views:
        lines.append(f"- {view}")
    return "\n".join(lines)


# -- 让模型产生"自己的想法" -------------------------------------------------
REFLECT_PROMPT = """你在自言自语，不是跟他说话。

请根据下面的情况，写下你此刻真实的想法 —— 就像一个人在安静的间隙会想事情那样。

要求：
- 只写 1~2 条，每条一句话，10~40 字。
- **必须和具体的事有关**（他提过的、你看过的、你惦记的），不要写空泛的感慨。
- 可以是想问他的问题、放不下的事、或者你自己的判断。
- 他与我的话已经标出说话者和时间。我的角色日常不是他现实中发生过的事。
- 不补造他说过的经历，不推断朋友的性别、身份或关系；不确定的事只能写成待确认的问题。
- 计划不等于完成；保留日期和原话中的不确定性，不把昨天的事当今天的新进展。
- 不要写"作为AI""我没有情感"这类话，也不要写你在扮演谁。
- 如果确实没什么值得记的，只回一个词：NONE。

输出格式（每行一条，前缀标明类型）：
想法|......
想问|......
惦记|......
自己|......（你注意到的关于自己的习惯或矛盾，例如"我好像每次都会先问他吃饭没"）

他最近说过的话：
{recent}

你目前的心情：{mood}
你记得的关于他的事：
{memories}
"""


def reflect(store, llm, recent_text: str = "", mood: str = "",
            memories: str = "", now: datetime | None = None) -> list[Note]:
    """让模型在对话之外想点东西，存进本子。

    生成失败不影响主流程，返回空列表即可。
    """
    if not llm or not getattr(llm, "available", False):
        return []
    prompt = REFLECT_PROMPT.format(
        recent=(recent_text or "（暂无）")[:800],
        mood=mood or "平常",
        memories=(memories or "（暂无）")[:600],
    )
    try:
        # 同样要留思考余量（推理模型只给 200 会空手而归）
        from .llm import REASONING_MIN_BUDGET
        text = llm.complete(
            messages=[{"role": "user", "content": prompt}],
            temperature=1.0, max_tokens=REASONING_MIN_BUDGET,
        ).strip()
    except Exception:
        return []

    if not text or text.strip().upper().startswith("NONE"):
        return []

    added: list[Note] = []
    for line in text.splitlines():
        line = line.strip().lstrip("-•* ").strip()
        if not line or "|" not in line:
            continue
        kind_raw, _, body = line.partition("|")
        label = kind_raw.strip()
        if label == "自己":
            add_self_view(store, body)
            continue
        kind = {"想问": "question", "惦记": "worry"}.get(label, "thought")
        note = add_note(store, body, kind=kind, now=now)
        if note:
            added.append(note)
    return added


if __name__ == "__main__":
    import tempfile
    from app.db import Store

    tmp = Path(tempfile.mkdtemp())
    store = Store(tmp / "notes.db", wal=False)
    print("=" * 66)
    print("  她的本子 自测")
    print("=" * 66)

    add_note(store, "他今天说面试通过了，我一直在想他当时是什么表情", kind="thought",
             about="面试")
    add_note(store, "想问又没问：他昨晚几点睡的", kind="question", about="作息")
    add_note(store, "他感冒刚好，别又熬夜", kind="worry", about="身体")
    add_note(store, "他今天说面试通过了，我一直在想他当时是什么表情", kind="thought")

    notes = load_notes(store)
    print(f"\n  本子里有 {len(notes)} 条（重复的没进去）：")
    for note in notes:
        print(f"    [{note.kind}] {note.text}")

    print("\n  还没跟他说过的：")
    for note in fresh_notes(store):
        print(f"    {note.text}")

    mark_told(store, [notes[0].text])
    print("\n  标记第一条已说之后，还剩：")
    for note in fresh_notes(store):
        print(f"    {note.text}")

    set_stance(store, "深夜聊天", "觉得他该早点睡，但不想每次都催")
    set_stance(store, "他熬夜", "会担心，但说过一次就不重复念")
    print("\n  提示词片段：")
    print(prompt_block(store))

    store.close()
