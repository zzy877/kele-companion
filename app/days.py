"""每日状态：让她每天醒来的心情和精力不一样。

为什么需要
----------
没有这个的话，她每天都是同一个起点（心情 0.15、精力 0.65），
你会感觉她是个恒定输出的程序。真人每天状态不同 ——
今天话多、明天有点懒、后天心情特别好。

设计取舍
--------
* **同一天内保持一致**：用日期做种子，所以同一天多次对话得到同样的基调，
  不会一会儿话多一会儿沉默。跨天才换。
* **精力还跟时间走**：早中晚本身有节律（午后偏低），叠加当天的基调。
* **区别对待心情与精力**：心情受当天基调影响，精力是"基调 × 时段"。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date


@dataclass
class DayTone:
    """一种"今天的状态"。"""

    key: str
    label: str
    mood_delta: float          # 相对基准的心情偏移
    energy_delta: float        # 相对基准的精力偏移
    hint: str                  # 写进提示词的当日语气说明


# 明显的差异（用户选的是"要，幅度明显"）。
# 注意：差异体现在**状态和语气**上，不能变成另一个人 —— 所以每条 hint
# 都带着"你依然是温柔调皮的可乐"这个底子，只是今天的表现方式不同。
TONES: tuple[DayTone, ...] = (
    DayTone("bright", "精力充沛", mood_delta=+0.22, energy_delta=+0.20,
            hint="今天你精神特别好，话会多一点，愿意主动找话题、开玩笑，"
                 "回复也比平时长一些。"),
    DayTone("warm", "心思细腻", mood_delta=+0.12, energy_delta=-0.05,
            hint="今天你心思比较细腻，会更在意他的情绪，多问一句他今天怎么样，"
                 "说话软一些。"),
    DayTone("chatty", "话多黏人", mood_delta=+0.16, energy_delta=+0.10,
            hint="今天你有点黏人，想多跟他说话，会主动分享自己的小想法，"
                 "但注意别刷屏，他忙的时候要收住。"),
    DayTone("calm", "平静", mood_delta=0.0, energy_delta=0.0,
            hint="今天你比较平静，语气自然平稳，不特别活跃也不低落。"),
    DayTone("lazy", "有点懒", mood_delta=-0.08, energy_delta=-0.22,
            hint="今天你有点懒懒的、提不起劲，回复短一些，"
                 "可以跟他抱怨一句自己今天没精神，但不要一直抱怨。"),
    DayTone("quiet", "安静", mood_delta=-0.05, energy_delta=-0.12,
            hint="今天你话偏少，更愿意听他说。回复简短，"
                 "但他说到难过的事时要比平时更认真回应。"),
    DayTone("pensive", "有点心事", mood_delta=-0.15, energy_delta=-0.08,
            hint="今天你有点说不上来的闷，不主动闹腾。他问起的话可以老实说"
                 "『今天有点闷，不知道为什么』，但不要让他觉得是他的错。"),
    DayTone("clingy", "特别想他", mood_delta=+0.18, energy_delta=+0.05,
            hint="今天你特别想他，会更主动开口，也会更直接地表达想他，"
                 "但不要变成查岗或质问他为什么不来。"),
)

# 基准值：没有当天种子时她就是这个状态
BASE_MOOD = 0.15
BASE_ENERGY = 0.65


def seed_for(day: date, salt: str = "") -> int:
    """由日期（和可选的盐）得到稳定种子。同一天永远同一个值。"""
    text = f"{day.isoformat()}|{salt}"
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def pick_tone(day: date, salt: str = "") -> DayTone:
    """今天是什么状态。同一天固定，跨天变化。"""
    return TONES[seed_for(day, salt) % len(TONES)]


def time_of_day_factor(hour: int) -> float:
    """一天之内的精力节律。午后偏低，深夜最低。"""
    if 6 <= hour < 9:
        return -0.05          # 刚醒，还没完全清醒
    if 9 <= hour < 12:
        return 0.08           # 上午最清醒
    if 12 <= hour < 15:
        return -0.12          # 午后犯困
    if 15 <= hour < 19:
        return 0.04           # 下午回稳
    if 19 <= hour < 23:
        return -0.04          # 晚上放松
    return -0.30              # 深夜明显疲惫


def day_start(day: date, hour: int = 9, salt: str = "") -> tuple[float, float, DayTone]:
    """今天的起始 (心情, 精力, 基调)。"""
    tone = pick_tone(day, salt)
    mood = _clamp(BASE_MOOD + tone.mood_delta, -0.6, 0.85)
    energy = _clamp(BASE_ENERGY + tone.energy_delta + time_of_day_factor(hour),
                    0.15, 1.0)
    return mood, energy, tone


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def day_block(tone: DayTone) -> str:
    """写进 system prompt 的"今天的状态"说明。"""
    return (
        "【你今天的状态】\n"
        f"今天你是「{tone.label}」。{tone.hint}\n"
        "注意：这只是你今天的表现方式不同，你还是你 —— "
        "不要改变性格底色，也不要跟他解释『我今天设定了什么』。"
    )


if __name__ == "__main__":
    from datetime import timedelta

    print("=== 连续 10 天的每日状态 ===")
    today = date(2026, 10, 12)
    seen = set()
    for offset in range(10):
        day = today + timedelta(days=offset)
        mood, energy, tone = day_start(day, hour=9)
        seen.add(tone.key)
        print(f"  {day}  {tone.label:<8} 心情 {mood:+.2f}  精力 {energy:.2f}")
    print(f"\n  10 天里出现了 {len(seen)} 种不同状态（共 {len(TONES)} 种）")

    print("\n=== 稳定性：同一天多次调用必须一致 ===")
    a = day_start(today, hour=9)
    b = day_start(today, hour=9)
    print(f"  两次结果一致: {a[0] == b[0] and a[1] == b[1] and a[2].key == b[2].key}")

    print("\n=== 精力节律（同一天不同时刻）===")
    for hour in (7, 10, 14, 17, 21, 1):
        mood, energy, tone = day_start(today, hour=hour)
        print(f"  {hour:>2} 点  精力 {energy:.2f}")

    print("\n=== 提示词片段 ===")
    print(day_block(pick_tone(today)))
