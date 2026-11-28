"""逐步诊断语音为什么没声音。

按顺序检查，每一步都打印"做了没有 + 花了多久"，卡在哪一环一目了然：
    1. 配置读对了吗（用的是哪个后端）
    2. 合成这一环能不能出音频
    3. 音频文件能不能写出来（格式对不对）
    4. 播放这一步有没有真的出声
    5. 完整走一遍 voice.py 的路径（合成 → 播放）

用法：
    python diagnose_voice.py          # 全部检查，会出声
    python diagnose_voice.py --quiet  # 不播放，只检查合成
"""

from __future__ import annotations

import argparse
import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from app import player, vendorpath                     # noqa: E402
from app.config import DATA_DIR, CONFIG                          # noqa: E402
from app.voice import VoiceEngine                      # noqa: E402

SENTENCE = "诶你回来啦，我等你好久了。今天过得怎么样呀？"


def line(title: str) -> None:
    print()
    print("-" * 62)
    print(f"  {title}")
    print("-" * 62)


def main() -> int:
    parser = argparse.ArgumentParser(description="语音没声音时逐步诊断")
    parser.add_argument("--quiet", action="store_true", help="不播放，只检查合成")
    args = parser.parse_args()

    print("=" * 62)
    print("  语音逐步诊断")
    print("=" * 62)

    # ------ 第 1 步：配置 ------
    line("1. 配置检查")
    voice_cfg = CONFIG.section("voice")
    print(f"  tts_backend   = {voice_cfg.get('tts_backend')!r}")
    print(f"  tts_voice     = {voice_cfg.get('tts_voice')!r}（硅基流动用）")
    print(f"  edge_voice    = {voice_cfg.get('edge_voice')!r}（edge 用）")
    print(f"  tts_speed     = {voice_cfg.get('tts_speed')!r}")
    vendor_ok = vendorpath.enable()
    print(f"  vendor 目录   = {'存在' if vendor_ok else '不存在'}")

    engine = VoiceEngine(CONFIG)
    info = engine.probe()
    chosen = info["preferred_tts"]
    print(f"\n  各后端可用性：")
    for name, ok in info["tts"].items():
        print(f"    {name:<14} {'可用' if ok else '不可用'}")
    print(f"\n  >>> 自动选择的后端：{chosen}")

    if chosen == "edge":
        print("      （edge 排在最前。如果它被网络拒绝，每个句子都会先撞一次失败）")

    # ------ 第 2 步：合成 ------
    line("2. 合成这一环")
    results = {}
    for name, func in (("edge", engine._tts_edge),
                       ("siliconflow", engine._tts_siliconflow),
                       ("sapi", engine._tts_sapi)):
        started = time.time()
        try:
            result = func(SENTENCE)
        except Exception as exc:
            print(f"  {name:<14} 抛异常 {type(exc).__name__}: {str(exc)[:80]}")
            results[name] = None
            continue
        elapsed = time.time() - started
        if result.ok:
            size = len(result.audio or b"")
            print(f"  {name:<14} ✅ {elapsed:>5.1f}s  {size:>7} 字节  {result.mime}")
            results[name] = result
        else:
            print(f"  {name:<14} ❌ {elapsed:>5.1f}s  {(result.message or '')[:70]}")
            results[name] = None

    usable = {k: v for k, v in results.items() if v}
    if not usable:
        print("\n  >>> 三个后端全部失败，没有声音可播。")
        return 1

    # ------ 第 3 步：写文件 ------
    line("3. 音频文件检查")
    outdir = DATA_DIR / "diag"
    outdir.mkdir(parents=True, exist_ok=True)
    written = {}
    for name, result in usable.items():
        ext = ".mp3" if "mpeg" in result.mime else ".wav"
        path = outdir / f"diag-{name}{ext}"
        path.write_bytes(result.audio or b"")
        extra = ""
        if ext == ".wav":
            info2 = VoiceEngine.wav_info(result.audio or b"")
            extra = (f"  {info2.get('seconds')}s {info2.get('channels')}ch "
                     f"{info2.get('rate')}Hz")
        print(f"  {name:<14} -> {path.name}  {path.stat().st_size} 字节{extra}")
        written[name] = path

    # ------ 第 4 步：播放 ------
    if args.quiet:
        line("4. 播放（已跳过，--quiet）")
    else:
        line("4. 播放这一步（会出声，注意听）")
        for name, path in written.items():
            print(f"\n  播放 {name} 的音频（{path.name}）…")
            expected = None
            if path.suffix == ".wav":
                info2 = VoiceEngine.wav_info(path.read_bytes())
                if isinstance(info2.get("seconds"), (int, float)):
                    expected = float(info2["seconds"])
                    print(f"    音频时长 {expected:.2f}s，播放器会等它放完")
            started = time.time()
            try:
                ok, message = player.play(path.resolve(), wait=True,
                                          expected_seconds=expected)
            except Exception as exc:
                print(f"    ❌ 抛异常：{type(exc).__name__}: {exc}")
                continue
            elapsed = time.time() - started
            if ok:
                flag = "✅" if elapsed >= (expected or 0) * 0.5 else "⚠️ "
                print(f"    {flag} 播放调用返回：{message}（耗时 {elapsed:.1f}s）")
                if expected and elapsed < expected * 0.5:
                    print(f"       ⚠️ 只用了 {elapsed:.1f}s，明显短于音频时长 "
                          f"{expected:.1f}s —— 可能被提前掐断")
            else:
                print(f"    ❌ 播放失败：{message}")

    # ------ 第 5 步：结论 ------
    line("5. 结论与建议")
    if chosen == "edge" and not results.get("edge"):
        print("  · edge 被拒（网络到不了微软语音服务）")
        print("    它排在 auto 的第一位，所以每次都要先试一次再降级，会拖慢出声。")
        print("    >>> 建议：把 config.json 里的 tts_backend 改成 \"siliconflow\"，")
        print("        直接跳过 edge，出声更快。")
        print('        （或改回 "auto" 但要接受每次先撞一次失败）')
    elif chosen == "edge" and results.get("edge"):
        print("  · edge 可用 —— 这是最自然的声音，保持即可。")

    if results.get("siliconflow"):
        print("  · 硅基流动可用，她是能出声的。")
    if results.get("sapi"):
        print("  · 系统自带语音也可用（作为最后兜底）。")

    print()
    print(f"  样本文件都在：{outdir}")
    print("  可以直接双击这些 mp3/wav 确认是不是你要的声音。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
