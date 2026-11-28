"""调声音性格：语速、音色、语气，不用手动编辑 config.json。

用法：python 调声音.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
CONFIG_PATH = ROOT / "config.json"

SAMPLE = "嗯嗯，我在的。今天辛苦了，早点休息吧，我在这儿陪着你。"

SF_SPEEDS = [
    (0.9, "更慢更柔，适合睡前"),
    (1.0, "默认，自然"),
    (1.15, "更活泼，偏甜"),
    (1.3, "很轻快，赶时间时用"),
]

SF_VOICES = [
    ("claire", "音调偏高 261Hz、语速最快", "偏甜（推荐）"),
    ("diana", "音调最高 308Hz", "偏小孩，可能显小"),
    ("bella", "语速最慢 240Hz", "偏成熟，像老师"),
    ("anna", "音调中等 231Hz", "中性"),
]

TONES = {
    "1": ("dian", "甜一点", "句尾多用语气词，语气轻快、尾音上扬，像在撒娇但别腻"),
    "2": ("wenrou", "温柔一点", "语气放软、语速慢一点，多关心他的状态"),
    "3": ("huopo", "活泼一点", "语气明快有活力，多用感叹和玩笑"),
    "4": ("chengshu", "成熟一点", "语气沉稳，少用语气词，像姐姐一样"),
    "5": ("yuanzhuang", "恢复默认", ""),
}


def load() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def save(data: dict) -> None:
    backup = CONFIG_PATH.with_suffix(".json.bak")
    backup.write_bytes(CONFIG_PATH.read_bytes())
    CONFIG_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"  ✅ 已保存（旧配置备份在 {backup.name}）")


def rule(title: str) -> None:
    print()
    print("=" * 60)
    print(f"  {title}")
    print("=" * 60)


def choose(options: list[tuple], prompt: str) -> int:
    for index, item in enumerate(options, 1):
        if len(item) == 3:
            print(f"  {index}. {item[0]:<10} {item[1]:<28} {item[2]}")
        else:
            print(f"  {index}. {item[0]:<6} {item[1]}")
    raw = input(f"\n  {prompt}（直接回车跳过）: ").strip()
    if not raw:
        return -1
    try:
        value = int(raw)
        if 1 <= value <= len(options):
            return value - 1
    except ValueError:
        pass
    print("  输入无效，跳过。")
    return -1


def preview(backend: str, voice: str | None, speed: float | None,
            tone_prompt: str | None) -> None:
    """试听当前设置。"""
    print("\n  正在试听…")
    try:
        from app.config import Config
        from app.voice import VoiceEngine

        config = Config(CONFIG_PATH)
        engine = VoiceEngine(config)
        result = engine.speak(SAMPLE)
        if result.get("ok"):
            print(f"  ✅ 出声了（{result.get('backend')}）")
        else:
            print(f"  ❌ 没出声：{result.get('message')}")
    except Exception as exc:
        print(f"  ⚠️ 试听出错：{type(exc).__name__}: {exc}")


def main() -> int:
    print()
    print("  可乐 · 调声音性格")
    print("  每项都可以跳过（直接回车），只改你想改的。")

    data = load()
    voice_section = data.setdefault("voice", {})

    backend = voice_section.get("tts_backend", "auto")
    print(f"\n  当前配置：")
    print(f"    后端     = {backend}")
    print(f"    硅基流动音色 = {voice_section.get('tts_voice')}")
    print(f"    语速     = {voice_section.get('tts_speed')}")
    print(f"    edge 音色 = {voice_section.get('edge_voice')}")

    # ---- 1. 语速 ----
    rule("1. 语速（影响最明显）")
    current_speed = float(voice_section.get("tts_speed") or 1.0)
    print(f"  当前：{current_speed}\n")
    options = [(f"{value}", note) for value, note in SF_SPEEDS]
    picked = choose(options, "选一个语速编号")
    if picked >= 0:
        speed = SF_SPEEDS[picked][0]
        voice_section["tts_speed"] = speed
        # edge 的语速是百分比字符串，四舍五入避免 1.15 → +14% 这种误差
        voice_section["edge_rate"] = f"{round((speed - 1) * 100):+d}%"
        print(f"  → 语速改为 {speed}")
    preview(backend, None, None, None)

    # ---- 2. 音色 ----
    rule("2. 音色")
    print(f"  当前：{voice_section.get('tts_voice')}\n")
    if backend == "edge":
        edge_voices = [
            ("zh-CN-XiaoxiaoNeural", "普通话·晓晓", "最自然"),
            ("zh-CN-XiaoyiNeural", "普通话·晓伊", "年轻活泼"),
            ("zh-TW-HsiaoChenNeural", "台湾·晓臻", "台湾腔"),
            ("zh-TW-HsiaoYuNeural", "台湾·晓雨", "台湾腔温柔"),
        ]
        picked = choose([(a, b, c) for a, b, c in edge_voices], "选一个音色编号")
        if picked >= 0:
            voice_section["edge_voice"] = edge_voices[picked][0]
            print(f"  → edge 音色改为 {edge_voices[picked][0]}")
    else:
        picked = choose(SF_VOICES, "选一个音色编号")
        if picked >= 0:
            voice_section["tts_voice"] = SF_VOICES[picked][0]
            print(f"  → 音色改为 {SF_VOICES[picked][0]}")
    preview(backend, None, None, None)

    # ---- 3. 说话连贯度（停顿长度）----
    rule("3. 说话连贯度（停顿长度）")
    current_keep = float(voice_section.get("pause_keep_ratio") or 0.5)
    print("  这个 TTS 在每个标点后都停 0.3~0.8 秒，句内逗号也停，")
    print("  听感就是『断着念、连不上』。这一项把过长的停顿裁短。")
    print(f"\n  当前：{'不处理' if current_keep == 0 else f'保留 {current_keep:.0%}'}\n")
    squeeze_options = [
        ("0.8", "几乎不裁 —— 停顿最完整，但可能显断"),
        ("0.65", "略紧凑"),
        ("0.5", "推荐（默认）"),
        ("0.35", "很连贯"),
        ("0.2", "最连贯 —— 可能显急、像抢话"),
        ("0", "不处理（保留原始停顿）"),
    ]
    picked = choose([(a, b) for a, b in squeeze_options], "选一个编号")
    if picked >= 0:
        value = float(squeeze_options[picked][0])
        voice_section["pause_keep_ratio"] = value
        print(f"  → 停顿{'不处理' if value == 0 else f'保留 {value:.0%}'}")
    preview(backend, None, None, None)

    # ---- 4. 说话语气 ----
    rule("4. 说话语气（写进角色设定，她说话会真的变）")
    for key, (_, label, _note) in sorted(TONES.items()):
        print(f"  {key}. {label}")
    raw = input("\n  输入编号（直接回车跳过）: ").strip()
    if raw in TONES:
        _, label, prompt = TONES[raw]
        persona = data.setdefault("persona", {})
        base = (persona.get("extra_prompt") or "").strip()
        # 去掉上一次工具加的标注，避免越堆越多
        import re

        base = re.sub(r"【说话语气】.*?(?=【|$)", "", base, flags=re.S).strip()
        if label == "恢复默认":
            persona["extra_prompt"] = base
            print("  → 已恢复默认语气")
        else:
            persona["extra_prompt"] = (base + f"\n【说话语气】{prompt}").strip()
            print(f"  → 语气设为「{label}」")

    # ---- 5. 情绪波动幅度 ----
    rule("5. 情绪波动幅度（她会不会有明显心情起伏）")
    emo = data.setdefault("emotion", {})
    enabled = bool(emo.get("enabled", True))
    current_amp = str(emo.get("amplitude", "B")).upper()
    state_label = "已开启" if enabled else "已关闭"
    print(f"\n  当前：{state_label}，幅度 {current_amp}\n")
    amp_options = [
        ("A", "波动小 —— 基本一直温和，只在明显事件上有点起伏（最省心）"),
        ("B", "波动中等 —— 会开心、会闷、会有点小别扭，但很快恢复（推荐）"),
        ("C", "波动大 —— 明显情绪化，会闹别扭、需要哄（容易变烦）"),
        ("off", "关闭情绪模块（回到永远一个调子）"),
    ]
    picked = choose([(a, b) for a, b in amp_options], "选一个编号")
    if picked >= 0:
        value = amp_options[picked][0]
        if value == "off":
            emo["enabled"] = False
            print("  → 已关闭情绪模块")
        else:
            emo["enabled"] = True
            emo["amplitude"] = value
            print(f"  → 情绪幅度设为 {value}")
    preview(backend, None, None, None)

    save(data)

    rule("完成")
    print("  现在双击「可乐·语音对话」就能听到新设置了。")
    print(f"  （想退回旧配置：把 {CONFIG_PATH.with_suffix('.json.bak').name} "
          f"改名成 config.json）")
    try:
        input("\n  按回车退出…")
    except (EOFError, KeyboardInterrupt):
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
