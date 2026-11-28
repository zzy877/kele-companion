"""检查三个语音合成后端在当前机器上的实际可用性，并试听。

用来回答："到底是 edge 还是硅基流动在说话？edge 能不能用？"
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from app import player, vendorpath            # noqa: E402
from app.config import CONFIG                  # noqa: E402
from app.voice import VoiceEngine              # noqa: E402

TEXT = "诶你回来啦，我等你好久了。今天过得怎么样呀？"

print("=" * 62)
print("  语音后端检查")
print("=" * 62)

print(f"\n  vendor 目录：{'存在' if vendorpath.enable() else '不存在'}")
print(f"  vendor 里的包：{', '.join(vendorpath.available_packages()[:12])}")

engine = VoiceEngine(CONFIG)
info = engine.probe()
print(f"\n  探测结果：")
for name, ok in info["tts"].items():
    print(f"    {name:<14} {'可用' if ok else '不可用'}")
print(f"  自动选择：{info['preferred_tts']}")

print(f"\n{'=' * 62}")
print("  逐个后端实测（合成同一句话）")
print("=" * 62)

backends = [
    ("edge", engine._tts_edge, "微软晓晓/晓伊/台湾腔，最自然，免费"),
    ("siliconflow", engine._tts_siliconflow, "CosyVoice2-0.5B，有轻微合成感"),
    ("sapi", engine._tts_sapi, "Windows 自带，机械"),
]

ok_backends = []
for name, func, note in backends:
    started = time.time()
    try:
        result = func(TEXT)
    except Exception as exc:
        print(f"\n  ❌ {name}：{type(exc).__name__}: {exc}")
        continue
    elapsed = time.time() - started
    if result.ok:
        ok_backends.append(name)
        size = len(result.audio or b"")
        print(f"\n  ✅ {name}（{elapsed:.1f}s，{size} 字节，{result.mime}）")
        print(f"     {note}")
        out = ROOT / "data" / f"check-{name}.{'mp3' if 'mpeg' in result.mime else 'wav'}"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(result.audio or b"")
        print(f"     样本：{out.relative_to(ROOT)}")
        if name == "edge":
            try:
                wait = player.play(out.resolve(), wait=True, expected_seconds=None)
                print(f"     播放：{wait[1] if wait[0] else wait}")
            except Exception as exc:
                print(f"     播放失败：{type(exc).__name__}: {exc}")
    else:
        print(f"\n  ❌ {name}（{elapsed:.1f}s）")
        print(f"     {(result.message or '')[:200]}")

print(f"\n{'=' * 62}")
print("  结论")
print("=" * 62)
if "edge" in ok_backends:
    print("  ✅ edge-tts 可用 —— 她说话会很自然，而且免费。")
    print("     想换音色（含台湾腔），在 config.json 里改 edge_voice：")
    for v in ("zh-CN-XiaoxiaoNeural", "zh-CN-XiaoyiNeural",
              "zh-TW-HsiaoChenNeural", "zh-TW-HsiaoYuNeural"):
        print(f"       {v}")
elif "siliconflow" in ok_backends:
    print("  ⚠️ edge-tts 不可用（多半是网络到不了微软的语音服务）。")
    print("     现在会自动使用硅基流动，声音仍然可用，只是略带合成感。")
    print("     如果你的网络需要代理才能访问境外服务，给代理放行")
    print("     speech.platform.bing.com 之后重跑本检查。")
else:
    print("  ❌ 没有可用的合成后端。")
    print("     检查 config.json 的 voice 段是否配了硅基流动的密钥。")
