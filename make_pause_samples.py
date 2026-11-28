"""对比试听：停顿压缩前 vs 压缩后。

生成同一条回复的多个版本，让你直接双击试听选一个最舒服的。
用法：python make_pause_samples.py
"""

from __future__ import annotations

import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from app.config import DATA_DIR, CONFIG                                  # noqa: E402
from app.speech_stream import (                                 # noqa: E402
    squeeze_pauses, humanize_for_speech,
)
from app.voice import VoiceEngine                               # noqa: E402

REPLY = (
    "嗯嗯，这行程我记着呢，三点还书，顺路买咖啡，晚上晚点回来。"
    "你都说两遍了喔，是不是怕我忘，放心啦。晚回来记得跟我说一声就好。"
)

outdir = DATA_DIR / "pause-samples"
outdir.mkdir(parents=True, exist_ok=True)

engine = VoiceEngine(CONFIG)
print(f"合成后端：{engine.preferred_tts()}")

text = humanize_for_speech(REPLY) or REPLY
result = engine.synthesize(text)
if not result.ok:
    print(f"合成失败：{result.message}")
    raise SystemExit(1)

original = result.audio or b""
(outdir / "0-原始（停顿多）.wav").write_bytes(original)

variants = [
    (0.65, "1-停顿保留65%（略紧凑）"),
    (0.50, "2-停顿保留50%（推荐）"),
    (0.35, "3-停顿保留35%（很连贯）"),
    (0.20, "4-停顿保留20%（最连贯，可能显急）"),
]

print(f"\n原始音频：{len(original)} 字节")
for keep, label in variants:
    squeezed = squeeze_pauses(original, keep=keep)
    path = outdir / f"{label}.wav"
    path.write_bytes(squeezed)
    with wave.open(str(path)) as w:
        duration = w.getnframes() / w.getframerate()
    print(f"  {label:<34} {len(squeezed):>7} 字节  {duration:.2f}s")

# 原始文件的时长：不能靠 wav 头部（流式 WAV 的 data 长度是占位值，会算出几万秒）
from app.voice import VoiceEngine as _VE                      # noqa: E402

_orig_path = outdir / "0-原始（停顿多）.wav"
_orig_seconds = _VE.wav_info(original).get("seconds")
print(f"\n  {'0-原始（停顿多）':<34} {len(original):>7} 字节  {_orig_seconds}s")

print(f"\n样本目录：{outdir}")
print("双击里面的 wav 逐个试听，告诉我哪个最舒服（1/2/3/4）")
