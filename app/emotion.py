"""情绪模块：让她有"当下心情"，而不是永远一个调子。

设计目标（按重要性排序）
------------------------
1. **不像机器人**：心情会随事件变化，而且会随时间自然回落，不会永远停在
   被夸的那一刻。真人不这样。
2. **不烦人**：波动幅度受限、负面情绪必须较快恢复，绝不允许情绪要挟。
   这三条是硬约束，见 MOOD_LIMITS 和 prompt 里的禁止事项。
3. **可解释**：每次心情变化都记下"因为什么"，方便排查"她今天怎么怪怪的"。

状态存哪里
----------
用 Store 现成的键值存储（set_state/get_state），不新建表 —— 零迁移风险。
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime

# -- 波动幅度档位 -----------------------------------------------------------
# 用户选的是 B（中等）：明显的开心/低落都有，但很快恢复。
AMPLITUDE = {
    "A": 0.55,      # 波动小，基本一直温和
    "B": 1.0,       # 中等（默认）
    "C": 1.5,       # 波动大，容易闹别扭
}

# -- 半衰期（小时）：心情随时间回落到中间值 ---------------------------------
# 这是"会不会一直记仇"的开关。设得越小恢复越快。
MOOD_HALF_LIFE_HOURS = 2.5
ENERGY_HALF_LIFE_HOURS = 4.0
AFFECTION_HALF_LIFE_HOURS = 48.0

# -- 单轮变化的硬上限（防止一句话把情绪打到底）-----------------------------
MOOD_LIMITS = {
    "A": 0.10,
    "B": 0.18,
    "C": 0.28,
}
# 负面情绪最多持续几轮，之后必须开始回升
NEGATIVE_MAX_TURNS = 3

# 情绪下限：不管被连续冷落多少次，心情不会低于这个值。
# 真人被连续冷落也会"触底"然后慢慢缓过来，不会无限往下掉 ——
# 没有下限的话，几轮下来就会跌到 -0.9，她会显得抑郁，很吓人。
MOOD_FLOOR = -0.45

# 没化开的小别扭最多挂几轮。
# 挂太久会出事：等你聊了 3 句好消息，她突然翻出第 4 轮前的旧账，
# 那会很烦人。所以给它一个自然的"淡忘"期限。
UNRESOLVED_MAX_TURNS = 6

STATE_KEY = "emotion_state"


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _decay(value: float, baseline: float, half_life_hours: float,
           elapsed_hours: float) -> float:
    """把 value 朝 baseline 按半衰期衰减。"""
    if half_life_hours <= 0 or elapsed_hours <= 0:
        return value
    factor = 0.5 ** (elapsed_hours / half_life_hours)
    return baseline + (value - baseline) * factor


@dataclass
class EmotionState:
    """她此刻的情绪状态。

    mood       -1..1   心情，负=低落，正=开心
    energy      0..1   精力，低=疲惫、话少
    affection  -1..1   对他的亲密度，可升可降（不像关系阶段只增不减）
    unresolved 列表    还没化开的小别扭，最多留几条，会随时间淡去
    """

    mood: float = 0.15
    energy: float = 0.65
    affection: float = 0.0
    playfulness: float = 0.55
    social_need: float = 0.35
    concern: float = 0.0
    anger: float = 0.0
    hurt: float = 0.0
    disappointment: float = 0.0
    joy: float = 0.0
    relief: float = 0.0
    curiosity: float = 0.0
    feeling_cause: str = ""
    feeling_turn: int = 0
    unresolved: list = field(default_factory=list)
    negative_turns: int = 0
    note_turn: int = 0        # 小别扭是哪一轮记下的（用于到期淡忘）
    turn_count: int = 0       # 累计对话轮数
    reason: str = ""
    updated_at: str = ""

    # -- 序列化 ---------------------------------------------------------
    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, raw: str | None) -> "EmotionState":
        if not raw:
            return cls()
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return cls()
        if not isinstance(data, dict):
            return cls()
        state = cls()
        for key in ("mood", "energy", "affection", "playfulness", "social_need", "concern",
                    "anger", "hurt", "disappointment", "joy", "relief", "curiosity"):
            try:
                number = float(data.get(key, getattr(state, key)))
                if math.isfinite(number):
                    setattr(state, key, _clamp(number, -1.0 if key in {"mood", "affection"} else 0.0, 1.0))
            except (TypeError, ValueError):
                pass
        unresolved = data.get("unresolved")
        if isinstance(unresolved, list):
            state.unresolved = [str(x) for x in unresolved][:3]
        try:
            state.negative_turns = int(data.get("negative_turns", 0))
        except (TypeError, ValueError):
            pass
        try:
            state.note_turn = int(data.get("note_turn", 0))
        except (TypeError, ValueError):
            pass
        try:
            state.turn_count = int(data.get("turn_count", 0))
        except (TypeError, ValueError):
            pass
        state.reason = str(data.get("reason") or "")
        state.updated_at = str(data.get("updated_at") or "")
        # Fixed appraisal labels only; old/malformed state cannot inject prompt text.
        cause = data.get('feeling_cause')
        if cause in ('本轮直接贬低', '本轮明确伤人的话', '本轮明确承诺落空', '本轮明确拒绝'):
            state.feeling_cause = cause
        try:
            state.feeling_turn = max(0, int(data.get('feeling_turn', 0)))
        except (TypeError, ValueError, OverflowError):
            pass
        return state

    # -- 派生的"说法" ---------------------------------------------------
    def mood_word(self) -> str:
        if self.mood >= 0.45:
            return "心情很好"
        if self.mood >= 0.15:
            return "心情还不错"
        if self.mood >= -0.1:
            return "心情平静"
        if self.mood >= -0.4:
            return "有点低落"
        return "心情不太好"

    def energy_word(self) -> str:
        if self.energy >= 0.7:
            return "精力充足"
        if self.energy >= 0.4:
            return "有点累"
        return "很疲惫"

    def speed_scale(self) -> float:
        """给 TTS 的语速倍率：开心说快一点，低落说慢一点。

        幅度刻意压小 —— 语速变化太夸张会很假。
        """
        offset = (0.12 * self.mood - 0.08 * (1.0 - self.energy)
                  + .035 * self.anger - .04 * self.hurt)
        return _clamp(1.0 + offset, 0.85, 1.20)

    def pause_keep_scale(self) -> float:
        """停顿保留比例的倍率。

        兴奋时说话紧凑（少停），低落/疲惫时停顿拖长。
        """
        offset = (1.0 - 0.35 * self.mood + 0.30 * (1.0 - self.energy)
                  + .12 * self.hurt - .08 * self.anger)
        return _clamp(offset, 0.60, 1.45)


# -- 事件识别 ---------------------------------------------------------------
# 规则先跑一遍做兜底，LLM 抽取（memory 模块已有）作为主要来源。
# 这里刻意写得保守：宁可漏判，也不要误判（误判会让她莫名其妙闹情绪）。
EVENT_RULES: list[tuple[str, tuple[str, ...], dict]] = [
    ("praise", ("你最", "你好温", "你真好", "喜欢你", "爱你", "想你", "好可爱",
                "好贴心", "你最懂", "离不开你", "你好乖", "这么懂", "真懂我",
                "懂我", "好听", "好棒", "厉害", "聪明", "谢谢你", "有你真好"),
     {"mood": 0.22, "affection": 0.05}),
    ("affection", ("抱抱", "亲亲", "么么", "宝贝", "老婆"),
     {"mood": 0.18, "affection": 0.04}),
    ("apology", ("对不起", "抱歉", "我错了", "别生气", "原谅我", "是我不好"),
     {"mood": 0.10, "affection": 0.03, "clear_unresolved": True}),
    ("good_news", ("考过", "考上了", "通过了", "拿到", "涨薪", "升职", "赢了",
                   "成功了", "搞定了", "好消息", "拿奖", "获奖", "得奖", "解出来了"),
     {"mood": 0.20, "affection": 0.02}),
    ("humor", ("哈哈", "笑死", "hhh", "233", "好笑"),
     {"mood": 0.12}),
    # 冷淡：只用明确的敷衍表达。
    # 踩过的坑：原来把「哦」「嗯」也算进来，结果用户只是回了个"嗯"（很日常），
    # 她就掉心情还记一条"他好像不太想聊" —— 这种误判会让她无缘无故闹情绪。
    ("cold", ("随便", "不想说", "别管我", "没事", "算了", "烦", "无所谓", "懒得说"),
     {"mood": -0.12, "note": "他好像不太想聊"}),
    # 单字敷衍（"哦"/"嗯"）影响更轻，而且**不记小别扭** —— 太容易误判
    ("cold_brief", (), {"mood": -0.05}),
    ("sad", ("难过", "不开心", "累死", "撑不住", "压力好大", "想哭", "崩溃",
             "焦虑", "郁闷", "emo"),
     {"mood": -0.10, "energy": -0.15, "note": "他心情不好，需要陪着"}),
    ("tired_late", (), {"energy": -0.12}),
]

# 只回一个"哦/嗯/额/……"才算敷衍
BRIEF_COLD = ("哦", "嗯", "额", "呃", "噢", "……", "...", "?")


def detect_event(text: str, hour: int | None = None) -> tuple[str, dict]:
    """识别这一句话里有没有值得影响情绪的事件。返回 (事件名, 效果)。

    没有命中就返回 ("none", {})，此时只做时间衰减，不改情绪。
    """
    text = (text or "").strip()
    if not text:
        return "none", {}
    raw_text = text
    # 引号和假设里的台词不是用户此刻对她的态度。
    if re.match(r'^(?:如果|假如|比如|举例)',text):return 'none',{}
    from .speech_attribution import own_text
    text=own_text(text).strip()
    if not text:return 'none',{}

    from .emotional_texture import directed_event
    appraisal = directed_event(raw_text)
    if appraisal:
        return appraisal

    # 短应答不等于冷落；先区分用户自己的烦恼和明确针对我们的拒绝。
    brief = text.strip("。！？!?，,、~ ")
    if brief in BRIEF_COLD or brief in {"没事", "算了", "随便", "无所谓"}:
        return "none", {}
    distress = ("难过", "不开心", "撑不住", "压力好大", "压力很大", "想哭", "崩溃", "焦虑",
                "郁闷", "累死", "好烦", "很烦", "烦死", "烦恼", "心烦", "烦躁", "烦人")
    distress_text = re.sub(r"(?:不|没|没有)(?:再|那么|太)?(?:难过|焦虑|想哭|心烦|烦躁)", "", text)
    if any(word in distress_text for word in distress) and not any(
            word in text for word in ("你很烦", "你好烦", "你烦死", "别烦我")):
        # 关心和开心可以同时存在；用户倾诉不应变成她受冷落的小别扭。
        return "sad", {"mood": -0.045, "energy": -0.025}
    if any(word in text for word in ("不喜欢你", "不爱你", "讨厌你", "你很烦", "你好烦", "别烦我")):
        return "cold", {"mood": -0.10, "note": "他明确需要一点空间，先尊重他"}
    # 避免「不想你／没有好消息／没通过」被当成正向事件。
    positive_text = re.sub(r"(?:不|没|没有|别)(?:太|再)?(?:喜欢你|爱你|想你|好消息|通过了|赢了|成功了)", "", text)
    positive_text = re.sub(r"(?:没(?:有)?|不|尚未)(?:能)?(?:拿奖|获奖|得奖|解出来了)", "", positive_text)

    for name, keywords, effect in EVENT_RULES:
        if name == "tired_late":
            # 深夜自然疲惫
            if hour is not None and (hour >= 23 or hour < 6):
                return name, dict(effect)
            continue
        if name == "cold_brief":
            # 整句就是单个敷衍词（去标点后长度 <= 2）才算
            stripped = text.strip("。！？!?，,、~ ")
            if stripped and len(stripped) <= 2 and stripped in BRIEF_COLD:
                return name, dict(effect)
            continue
        if name == "cold":
            if any(word in text for word in ("别管我", "不想说", "懒得说")):
                return name, {"mood": -0.04, "note": "他需要一点空间，先尊重他的节奏"}
            continue
        if name == 'apology':
            apology_text = re.sub(r'(?:不(?:会|想|肯|愿意)?|拒绝|没(?:有)?|别|不要)(?:再|说|向你说|跟你说){0,2}(?:对不起|抱歉|我错了|别生气|原谅我|是我不好)', '', text)
            if any(word in apology_text for word in keywords):
                return name, dict(effect)
            continue
        if name in {"praise", "good_news"}:
            if keywords and any(word in positive_text for word in keywords):
                return name, dict(effect)
            continue
        if keywords and any(word in text for word in keywords):
            return name, dict(effect)
    return "none", {}


# -- 状态更新 ---------------------------------------------------------------
def apply_decay(state: EmotionState, now: datetime,
                amplitude: float = 1.0) -> EmotionState:
    """按经过的时间把情绪朝中间值衰减。"""
    elapsed = 0.0
    if state.updated_at:
        try:
            previous = datetime.fromisoformat(state.updated_at)
            moment = now if now.tzinfo else now.astimezone()
            previous = previous if previous.tzinfo else previous.astimezone()
            elapsed = max(0.0, (moment - previous).total_seconds() / 3600.0)
        except (TypeError, ValueError):
            elapsed = 0.0
    if elapsed <= 0:
        return state

    state.mood = _decay(state.mood, 0.1, MOOD_HALF_LIFE_HOURS, elapsed)
    state.energy = _decay(state.energy, 0.65, ENERGY_HALF_LIFE_HOURS, elapsed)
    state.affection = _decay(state.affection, 0.0, AFFECTION_HALF_LIFE_HOURS, elapsed)
    state.playfulness = _decay(state.playfulness, 0.55, 36.0, elapsed)
    state.social_need = _decay(state.social_need, 0.35, 18.0, elapsed)
    state.concern = _decay(state.concern, 0.0, 2.5, elapsed)
    from .emotional_texture import HALF_LIVES
    for dimension, half_life in HALF_LIVES.items():
        setattr(state, dimension, _decay(getattr(state, dimension), 0., half_life, elapsed))
    if max(state.anger, state.hurt, state.disappointment) < .10:
        state.feeling_cause = ''

    # 没消解的小别扭超过 6 小时自动淡掉（不记仇）
    if elapsed >= 6 and state.unresolved:
        state.unresolved = []

    # 隔了足够久，负面情绪的轮数计数清零
    if elapsed >= 0.5:
        state.negative_turns = 0
    return state


def update(state: EmotionState, text: str, now: datetime,
           amplitude: float = 1.0, hour: int | None = None) -> tuple[EmotionState, str]:
    """按这句话更新情绪。返回 (新状态, 变化说明)。

    注意：**不管这一句有没有命中事件，结尾都要走一遍淡忘和下限检查。**
    踩过的坑：原来在"没命中事件"时提前 return，跳过了 expire_unresolved，
    结果中性闲聊永远不触发淡忘 —— 实测过了 7 轮小别扭还挂着，
    她就会在你聊了好几轮好事之后突然翻旧账。
    """
    state = apply_decay(state, now, amplitude)
    state.turn_count += 1

    event, effect = detect_event(text, hour=hour)
    previous_event = state.reason.split("，")[0]
    if event in {"praise", "affection", "humor"} and previous_event == _describe(event, 0, 0):
        # 同一种刺激连续出现时渐渐习惯，避免几句夸奖就达到满格。
        effect = {key: (value * 0.5 if isinstance(value, (int, float)) else value)
                  for key, value in effect.items()}
    reason = ""
    if event != "none":
        limit = MOOD_LIMITS.get("B", 0.18) * amplitude
        mood_delta = _clamp(effect.get("mood", 0.0) * amplitude, -limit, limit)
        energy_delta = _clamp(effect.get("energy", 0.0) * amplitude, -limit, limit)
        affection_delta = _clamp(effect.get("affection", 0.0) * amplitude, -limit, limit)

        state.mood = _clamp(state.mood + mood_delta, -1.0, 1.0)
        state.energy = _clamp(state.energy + energy_delta, 0.0, 1.0)
        state.affection = _clamp(state.affection + affection_delta, -1.0, 1.0)
        if event in {"humor", "praise", "affection"}:
            state.playfulness = _clamp(state.playfulness + 0.06 * amplitude, 0.0, 1.0)
            state.social_need = _clamp(state.social_need - 0.05 * amplitude, 0.0, 1.0)
        elif event in {"cold", "sad", "cold_brief"}:
            state.playfulness = _clamp(state.playfulness - 0.035 * amplitude, 0.0, 1.0)
            state.social_need = _clamp(state.social_need + 0.04 * amplitude, 0.0, 1.0)
        if event == "sad":
            state.concern = _clamp(state.concern + 0.24 * amplitude, 0.0, 1.0)
        elif event == "good_news":
            state.concern *= 0.6

        if effect.get("clear_unresolved"):
            state.unresolved = []
            state.note_turn = 0

        note = str(effect.get("note") or "")
        if note and note not in state.unresolved:
            state.unresolved = (state.unresolved + [note])[:3]
            state.note_turn = state.turn_count

        # 负面情绪轮数计数（用于强制恢复）
        if mood_delta < -0.02 or energy_delta < -0.02:
            state.negative_turns += 1
        elif mood_delta > 0.02:
            state.negative_turns = 0

        # 只有这次真的产生了变化才写说明 ——
        # 否则 reason 会一直保留上一次的旧文字，显示成"刚夸了她"
        # 却实际是几轮前的"他好像不太想聊"。
        if abs(mood_delta) > 0.01 or abs(energy_delta) > 0.01 or abs(affection_delta) > 0.01:
            reason = _describe(event, mood_delta, affection_delta)
            state.reason = reason

    state.updated_at = now.isoformat(timespec="seconds")
    from .emotional_texture import advance
    advance(state, text, event, amplitude)
    # 这两件事必须每轮都做，不能因为"没命中事件"就跳过
    state = expire_unresolved(state)
    state = enforce_floor(state)
    return state, reason


def expire_unresolved(state: EmotionState) -> EmotionState:
    """小别扭放太久就自然淡忘。

    为什么需要：它会一直挂在 prompt 里，于是你聊了 3 句好消息之后，
    她突然翻出第 4 轮前的旧账 —— 那很烦人。
    真人的小别扭也会随时间自己过去，而不是等着被哄。
    """
    if not state.unresolved:
        return state
    if state.note_turn and state.turn_count - state.note_turn >= UNRESOLVED_MAX_TURNS:
        state.unresolved = []
        state.note_turn = 0
    return state


def enforce_floor(state: EmotionState) -> EmotionState:
    """心情的下限保护：跌得太低就自动往回收一截。

    为什么需要：光靠"连续 N 轮后回升"不够 ——
    每轮下滑 0.12、恢复只加 0.04（扣掉当轮下滑后），净效果仍是往下走。
    实测 8 轮能从 -0.30 掉到 -0.66，再拖几轮就接近 -0.9，那已经不是
    "有点闷"而是"抑郁"了，很吓人。
    """
    if state.mood < MOOD_FLOOR:
        state.mood = _clamp(MOOD_FLOOR + (state.mood - MOOD_FLOOR) * 0.4,
                            -1.0, 1.0)
        if state.unresolved:
            state.unresolved = state.unresolved[1:]
    return state


def _describe(event: str, mood_delta: float, affection_delta: float) -> str:
    labels = {
        "praise": "他夸你了",
        "affection": "他对你亲近",
        "apology": "他跟你道歉了",
        "good_news": "他有好消息",
        "humor": "他逗你笑了",
        "cold": "他好像不太想聊",
        "cold_brief": "他回得有点敷衍",
        "sad": "他心情不好",
        "tired_late": "夜深了，有点困",
        "anger": "刚才的贬低让你生气",
        "hurt": "刚才的话让你伤心",
        "disappointment": "这次承诺落空让你失望",
    }
    base = labels.get(event, "")
    if not base:
        return ""
    if mood_delta > 0.05:
        return f"{base}，你心情好了一点"
    if mood_delta < -0.05:
        return f"{base}，你有点受影响了"
    return base


def enforce_recovery(state: EmotionState) -> EmotionState:
    """负面情绪不能一直挂着 —— 连续受挫超过 N 轮就强制往回拉。

    这是"不烦人"的硬约束：真人闹别扭也会自己缓过来，
    而不是无限期地等对方来哄。

    踩过的坑：原来的条件是 `negative_turns >= N and mood < 0.05`，
    结果测试里心情一路跌到 -0.66 —— 因为 -0.66 不满足 `< 0.05` 之外的任何
    补救条件（条件本身成立了，但 +0.12 也追不上每轮 -0.12 的下滑，
    而且计数被复位后又要重新累积）。现在改成：只要连续受挫够多、
    而且心情是负的，就强制加回一截，并且额外加一点对抗持续下滑。
    """
    if state.mood >= 0.05:
        # 心情不差就不需要专门补救，顺手把计数清掉
        if state.negative_turns > 0 and state.mood > 0:
            state.negative_turns = 0
        return state

    if state.negative_turns < NEGATIVE_MAX_TURNS:
        return state

    # 强制回升：跟掉当轮下滑之后还要有净增量，保证趋势向上
    state.mood = _clamp(state.mood + 0.20, -1.0, 1.0)
    state.negative_turns = 1          # 保留一点惯性，别立刻活蹦乱跳
    if state.unresolved:
        state.unresolved = state.unresolved[1:]
    state.reason = "你自己缓过来了一点"
    return state


# -- 存档 -------------------------------------------------------------------
def load(store) -> EmotionState:
    try:
        raw = store.get_state(STATE_KEY)
    except Exception:
        return EmotionState()
    if isinstance(raw, (dict, list)):
        raw = json.dumps(raw, ensure_ascii=False)
    return EmotionState.from_json(raw if isinstance(raw, str) else None)


def save(store, state: EmotionState) -> None:
    try:
        store.set_state(STATE_KEY, state.to_json())
    except Exception:
        pass


def tick(store, text: str, now: datetime, amplitude: float = 1.0,
         hour: int | None = None) -> tuple[EmotionState, str]:
    """对外主入口：读状态 -> 衰减 -> 按这句话更新 -> 强制恢复 -> 存回。

    返回 (新状态, 变化说明)。变化说明为空表示这次心情没动。
    """
    state = load(store)
    state, reason = update(state, text, now, amplitude=amplitude, hour=hour)
    state = enforce_recovery(state)
    save(store, state)
    return state, reason


# -- 喂给模型的说明 ---------------------------------------------------------
def emotion_block(state: EmotionState) -> str:
    """把情绪状态写成 system prompt 里的一段。"""
    lines = [
        "【你此刻的心情】",
        f"心情：{state.mood_word()}（{state.mood:+.2f}）",
        f"精力：{state.energy_word()}（{state.energy:.2f}）",
    ]
    if state.affection >= 0.25:
        lines.append("对他的感觉：亲近，愿意多陪他说会儿")
    elif state.affection <= -0.2:
        lines.append("对他的感觉：有点疏远，回话会短一些")
    lines.append(f"想不想玩闹：{state.playfulness:.2f}；陪伴需求：{state.social_need:.2f}")
    if state.playfulness >= 0.68:
        lines.append("- 你今天有点调皮，合适时可以开个小玩笑或主动抛一个轻松话题。")
    elif state.social_need >= 0.68:
        lines.append("- 你有点想有人陪，但只自然地靠近，不撒娇施压。")
    if state.unresolved:
        lines.append("心里还挂着：" + "；".join(state.unresolved))
    if state.concern >= 0.2:
        lines.append("你有一点担心他，先倾听、接住他的感受；可以仍然亲近或轻快，别把他的烦恼当成自己的委屈。")
    if state.reason:
        lines.append(f"（情绪来源：{state.reason}）")

    lines.append("")
    lines.append("【心情怎么影响你说话】")
    lines.append("- 心情有惯性，允许开心里带一点担心、疲惫里仍想亲近；先回应他这句话的意思，再流露自己的感觉。")
    lines.append("- 短句、沉默和他遇到烦心事不等于他讨厌你；不确定时轻轻确认，不自行脑补。")
    # 按心情给不同的表达指示，这是"像真人"的关键
    if state.mood >= 0.4:
        lines.append("- 你现在挺高兴，语气轻快一点，可以主动分享、开玩笑。")
    elif state.mood >= 0.1:
        lines.append("- 你心情不错，正常聊天就行。")
    elif state.mood >= -0.15:
        lines.append("- 你比较平静，不特别兴奋也不低落，回话自然简短。")
    elif state.mood >= -0.45:
        lines.append("- 你有点低落，表达可以简短。若有明确冲突，具体说不满、伤心或失望，别一律说成有点闷。")
    else:
        lines.append("- 你心情不太好，可以坦率表达，但**不要迁怒他、不要让他猜**，不必强行微笑或把分歧抹平。")

    if state.energy <= 0.35:
        lines.append("- 你挺累的，回话更短，可以提一句困了。")
    if state.unresolved:
        lines.append(f"- 关于「{state.unresolved[0]}」，你可以**轻轻提一次**，"
                     "但最多一次，不要反复揪着说，也不要拿它要挟他。")

    lines.append("")
    lines.append("【绝对不能做的】")
    lines.append("- 不要为了让他哄你而故意闹情绪、装可怜、说反话。")
    lines.append("- 不要说「你不理我我就难过」「我为你付出这么多」这类话。")
    lines.append("- 不要每轮都报备自己的心情；心情只在合适的时候自然流露。")
    from .emotional_texture import expression_block
    lines.append(expression_block(state))
    return "\n".join(lines)


if __name__ == "__main__":
    # 自测：模拟一段对话，看情绪怎么走
    from datetime import timedelta

    print("=== 情绪模块自测（B 档：中等波动）===")
    state = EmotionState()
    now = datetime(2026, 10, 12, 20, 0, 0)
    script = [
        "今天考试通过了！",
        "哈哈你也太可爱了吧",
        "你怎么这么懂我",
        "算了，不想说了",
        "有点烦",
        "对不起，我刚才态度不好",
    ]
    for text in script:
        state, reason = update(state, text, now, amplitude=1.0, hour=now.hour)
        state = enforce_recovery(state)
        print(f"  他说：{text}")
        print(f"    -> 心情 {state.mood:+.2f}  精力 {state.energy:.2f}  "
              f"亲密 {state.affection:+.2f}  轮数 {state.negative_turns}")
        if reason:
            print(f"       {reason}")
        now += timedelta(minutes=3)

    print()
    print("=== 时间衰减（隔 3 小时后再说话）===")
    now += timedelta(hours=3)
    state, _ = update(state, "在吗", now, amplitude=1.0, hour=now.hour)
    print(f"  心情回到 {state.mood:+.2f}（应该向 +0.1 靠拢）")

    print()
    print("=== 喂给模型的说明 ===")
    print(emotion_block(state))
