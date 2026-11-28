#!/usr/bin/env python3
"""可乐 · 语音对话（对着电脑说话）

用法：
    python voice.py            # 开始语音对话，Ctrl+C 退出
    python voice.py --once     # 只说一轮
    python voice.py --text "你好"   # 不录音，直接让她说这句话的回复（用来测声音）
    python voice.py --say "测试"    # 只朗读一段文字，不经过模型
    python voice.py --no-listen     # 不用麦克风，改成键盘输入（她说话你打字）

原理：
    录音（系统自带 WASAPI）→ 系统中文识别 → 可乐（真模型）→ 系统语音朗读
    除了模型调用，其余全部在本机完成，不需要装任何 Python 包。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from app.agent import ChatAgent          # noqa: E402
from app.config import CONFIG            # noqa: E402
from app.db import Store                 # noqa: E402
from app.llm import LLM                  # noqa: E402
from app.util_text import clip           # noqa: E402
from app.voice import VoiceEngine        # noqa: E402

DATA_DIR = ROOT / "data"
REC = ROOT / "record_and_recognize.py"


def banner(text: str) -> None:
    print()
    print("-" * 60)
    print(text)
    print("-" * 60)


def voice_command(text: str) -> str:
    import re
    normalized = re.sub(r"[\s，。！？、,.!?]", "", text or "")
    return "stop" if normalized in {"结束语音", "停止语音", "退出语音", "可乐停止语音", "可乐结束语音"} else ""

def recording_limit(explicit: int | None, mode: str, configured: int = 30) -> int:
    """自动/手动输入允许长句，仍保留防误录的安全上限。"""
    limit = explicit if explicit is not None else (configured if mode == "fixed" else max(300, configured))
    return max(1, min(1800, int(limit)))


def _make_test_tone(seconds: float = 2.0, rate: int = 16000) -> bytes:
    """生成一段 16kHz 单声道 WAV，用于在合成不可用时验证云端识别链路。"""
    import io as _io
    import math
    import struct
    import wave as _wave

    frames = bytearray()
    total = int(rate * seconds)
    for i in range(total):
        # 220Hz 正弦 + 淡入淡出，避免爆音
        value = int(12000 * math.sin(2 * math.pi * 220 * i / rate))
        frames += struct.pack("<h", max(-32768, min(32767, value)))
    buffer = _io.BytesIO()
    with _wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(bytes(frames))
    return buffer.getvalue()


def listen(seconds: int, engine: VoiceEngine, mic: int = 0) -> str:
    """录一段并识别。返回空字符串表示没听清。

    两种结束方式（配置 voice.listen_mode）：
      * "auto"（默认）—— **听到你说完就结束**：检测到连续静音就停，
        seconds 只作为"最长上限"。这样你不用掐着秒表说话。
      * "manual"—— 按回车才结束，适合说很长的话。
      * "fixed"—— 老行为，录满 seconds。

    为什么原来用固定时长：系统识别引擎边录边判断"说完了没有"，念快时会在
    句子中间收尾，后半句根本没进过模型。所以云端识别改成"先录完再上传"。
    但固定时长太生硬，所以现在改成**录完 + 静音检测自动结束**。
    """
    use_cloud = engine.probe()["preferred_stt"] == "cloud"
    tmp_wav = ROOT / "data" / "last-voice.wav"

    if use_cloud:
        from app import recorder

        mode = str(CONFIG.get("voice", "listen_mode", "auto") or "auto").lower()
        silence_ms = int(CONFIG.get("voice", "silence_stop_ms", 1100) or 0)
        min_speech = int(CONFIG.get("voice", "min_speech_ms", 350) or 0)
        start_timeout = int(CONFIG.get("voice", "start_timeout_ms", 5000) or 0)

        if mode == "auto":
            print("  🎤 请说话（说完停一下就行，也可按回车结束）…",
                  end="", flush=True)
        elif mode == "manual":
            print("  🎤 正在录（按回车结束）…",
                  end="", flush=True)
        else:
            print(f"  🎤 请说话（{seconds} 秒，录满整段再说）…", end="", flush=True)

        if mode in {"manual", "auto"}:
            # 两种模式都可按回车收尾；录音自行结束或失败时无需再等输入。
            import threading
            import msvcrt
            holder: dict = {}
            recorder.clear_stop()

            def _rec() -> None:
                holder["r"] = recorder.record(
                    tmp_wav.resolve(), seconds, mic,
                    silence_stop_ms=silence_ms if mode == "auto" else 0,
                    min_speech_ms=min_speech if mode == "auto" else 0,
                    start_timeout_ms=start_timeout if mode == "auto" else 0,
                    clear_stop_flag=False)

            worker = threading.Thread(target=_rec, daemon=True)
            worker.start()
            try:
                while worker.is_alive():
                    if msvcrt.kbhit():
                        key = msvcrt.getwch()
                        if key in {"\r", "\n"}:
                            recorder.request_stop()
                        elif key == "\x03":
                            raise KeyboardInterrupt
                    worker.join(timeout=0.05)
            except (EOFError, KeyboardInterrupt):
                recorder.request_stop()
                worker.join(timeout=10)
                raise
            ok, message = holder.get("r", (False, "录音线程没有返回"))
        else:
            ok, message = recorder.record(
                tmp_wav.resolve(), seconds, mic,
                silence_stop_ms=silence_ms if mode == "auto" else 0,
                min_speech_ms=min_speech if mode == "auto" else 0,
                start_timeout_ms=start_timeout if mode == "auto" else 0)

        print("\r" + " " * 52 + "\r", end="")
        if not ok:
            print(f"  ⚠️ 录音失败：{message}")
            print("     可以运行 python app/recorder.py --list 看有哪些麦克风")
            return ""
        # 音量太低 / 根本没开口
        if "rms=" in message:
            try:
                rms = int(message.split("rms=")[1].split("，")[0].split("|")[0])
            except (IndexError, ValueError):
                rms = -1
            if 0 <= rms < 60:
                print(f"  ⚠️ 几乎没录到声音（音量 {rms}）。检查麦克风是否静音/被占用")
                return ""
        if "speech=" in message:
            try:
                speech = int(message.split("speech=")[1].split("，")[0].split("|")[0])
            except (IndexError, ValueError):
                speech = -1
            if speech == 0:
                print("  👤 （没听到你说话，再试一次）")
                return ""
        result = engine.transcribe(tmp_wav.read_bytes(), "audio/wav", language="zh")
        if not result["ok"]:
            print(f"  ⚠️ 识别失败：{result.get('message')}")
            return ""
        text = (result.get("text") or "").strip()
        if not text:
            print("  👤 （没听清，再说一次）")
            return ""
        print(f"  👤 我：{text}")
        return text

    # 离线路径：系统识别引擎
    print(f"  🎤 请说话（最多 {seconds} 秒）…", end="", flush=True)
    try:
        result = subprocess.run(
            [sys.executable, str(REC), "--seconds", str(seconds)],
            capture_output=True, timeout=seconds + 90,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        print("\r  （录音超时）" + " " * 20)
        return ""
    out = result.stdout.decode("utf-8", "replace") if result.stdout else ""
    err = result.stderr.decode("utf-8", "replace") if result.stderr else ""
    line = next((l.strip() for l in out.splitlines() if l.startswith("REC|")), "")
    print("\r" + " " * 40 + "\r", end="")
    if line.startswith("REC|ok|"):
        text = line.split("|", 2)[2].strip()
        print(f"  👤 我：{text}")
        return text
    if line.startswith("REC|empty"):
        print("  👤 （没听清，再说一次）")
        return ""
    detail = line.split("|", 2)[-1] if line else (err.strip()[:200] or "录音失败")
    print(f"  ⚠️ 识别失败：{detail}")
    return ""


PRESETS = {
    "siliconflow": {
        "base_url": "https://api.siliconflow.cn/v1",
        "model": "FunAudioLLM/SenseVoiceSmall",
        "note": "语音识别目前免费，需实名；地址必须是 .cn",
    },
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "model": "whisper-large-v3-turbo",
        "note": "Whisper，免费 2000 次/日",
    },
    "azure": {
        "base_url": "",
        "model": "",
        "note": "Azure Speech：需要 stt_region，F0 层每月 5 小时",
    },
    "openai": {
        "base_url": "https://api.openai.com/v1",
        "model": "whisper-1",
        "note": "官方 Whisper（付费）",
    },
}


def _set_stt_key(provider: str) -> int:
    """交互式设置云端识别密钥：粘贴 → 写配置 → 立刻实测。

    密钥只从标准输入读，不进命令行参数也不进 shell 历史。
    """
    import getpass
    import json as _json

    preset = PRESETS.get(provider, PRESETS["siliconflow"])
    print()
    print("-" * 60)
    print(f"设置云端识别密钥（{provider}）")
    print("-" * 60)
    print(f"  接口地址：{preset['base_url'] or '（Azure 不需要）'}")
    print(f"  模型：{preset['model'] or '（Azure 不需要）'}")
    print(f"  说明：{preset['note']}")
    print()
    print("  请把密钥粘贴到下面并按回车（不会显示在屏幕上，也不会进命令历史）：")

    try:
        key = getpass.getpass("  密钥: ").strip()
    except (KeyboardInterrupt, EOFError):
        print("\n  已取消。")
        return 1

    if not key:
        print("  没有输入内容，已取消。")
        return 1

    if key != key.strip() or any(c.isspace() for c in key):
        print("  提示：密钥里有空格或换行，已自动去掉首尾空白。")
        key = "".join(key.split())

    config_path = ROOT / "config.json"
    try:
        data = _json.loads(config_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"  读取 config.json 失败：{exc}")
        return 1

    voice_cfg = data.setdefault("voice", {})
    voice_cfg["stt_backend"] = "cloud"
    voice_cfg["stt_provider"] = provider
    if preset["base_url"]:
        voice_cfg["stt_base_url"] = preset["base_url"]
    if preset["model"]:
        voice_cfg["stt_model"] = preset["model"]
    voice_cfg["stt_api_key"] = key
    config_path.write_text(_json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"  ✅ 已写入 config.json（密钥长度 {len(key)}）")

    CONFIG.update({"voice": voice_cfg})
    engine = VoiceEngine(CONFIG)

    print("  正在验证密钥…")
    audio = _make_test_tone(1.2)
    result = engine.transcribe(audio, "audio/wav", language="zh")
    if result["ok"]:
        print(f"  ✅ 密钥可用，接口返回：{(result.get('text') or '').strip()!r}")
        print("     现在可以双击「可乐·语音对话」说话了。")
        return 0

    message = str(result.get("message") or "")
    print(f"  ❌ 验证失败：{message[:300]}")
    if "401" in message or "invalid" in message.lower():
        print()
        print("  密钥被拒。请到服务商控制台确认：")
        print("   1. 这个 Key 是否真的还在列表里（有些控制台要再点一次「保存」）")
        print("   2. 账号是否已完成实名认证")
        print("   3. 重新创建一个 Key，复制时不要漏字符")
    return 1


def _ab_voices(voices: list[str]) -> int:
    """A/B 对比：同一句话用不同音色轮流念，方便直接听出差别。

    为什么需要它：合成有随机性（同一参数两次结果都不同），
    声学指标的差异落在噪声范围内，**最终只能靠人耳判断**。
    """
    engine = VoiceEngine(CONFIG)
    if engine.preferred_tts() != "siliconflow":
        print(f"\n  A/B 对比需要硅基流动合成，当前后端：{engine.preferred_tts()}")
        return 1

    current = (CONFIG.get("voice", "tts_voice") or "").strip()
    speed = float(CONFIG.get("voice", "tts_speed") or 1.15)
    text = "诶你回来啦，我等你好久了。今天过得怎么样呀？"

    print()
    print("-" * 60)
    print("  音色 A/B 对比")
    print("-" * 60)
    print(f"  内容：{text}")
    print(f"  语速：{speed}")
    print()
    seen: list[str] = []
    for round_no in range(2):          # 每轮换顺序，减少顺序偏见
        order = voices if round_no == 0 else list(reversed(voices))
        print(f"  ── 第 {round_no + 1} 轮（顺序：{' → '.join(order)}）")
        for name in order:
            CONFIG.update({"voice": {"tts_voice": name}})
            result = engine.speak(text)
            seen.append(name)
            mark = " ✅" if result.get("ok") else f" ❌ {result.get('message')}"
            print(f"     [{name}]{mark}")

    CONFIG.update({"voice": {"tts_voice": current or "diana"}})
    print()
    print(f"  已恢复为：{current or 'diana'}")
    print("  选定：python voice.py --set-voice <名字>")
    return 0


def _preview_voices() -> int:
    """依次朗读多个音色，让你挑一个最顺耳的。

    客观指标只能说明基频高低（女声/男声），"温柔不温柔"必须你自己听。
    """
    import json as _json

    engine = VoiceEngine(CONFIG)
    if engine.preferred_tts() != "siliconflow":
        print()
        print("  试听功能需要硅基流动的语音合成。当前后端：", engine.preferred_tts())
        print("  在 config.json 的 voice 段设置 tts_backend = siliconflow")
        return 1

    # 按实测基频排序的女声（越高越清亮，越低越沉稳）
    voices = [
        ("bella", "212Hz 语速最慢，最温柔（当前默认）"),
        ("claire", "255Hz 语速中等，清晰"),
        ("anna", "255Hz 语速中等"),
        ("diana", "289Hz 偏高，偏清脆"),
    ]
    sample = "今天辛苦了，早点回家休息吧。我在这儿陪着你呢。"

    print()
    print("-" * 60)
    print("  音色试听")
    print("-" * 60)
    print(f"  朗读内容：{sample}")
    print()
    print("  每个音色会依次朗读，听完告诉我你选哪个。")
    print("  想只试一个：python voice.py --say \"你好\" --voice diana")
    print()

    current = (CONFIG.get("voice", "tts_voice") or "").strip()
    for name, note in voices:
        mark = "（当前）" if name == current else ""
        print(f"  ▶ {name}  {note} {mark}")
        CONFIG.update({"voice": {"tts_voice": name}})
        engine.reload() if hasattr(engine, "reload") else None
        result = engine.speak(sample)
        if result.get("ok"):
            print("      ✅ 已朗读")
        else:
            print(f"      ❌ {result.get('message')}")

    CONFIG.update({"voice": {"tts_voice": current or "bella"}})
    print()
    print(f"  试听结束，已恢复为：{current or 'bella'}")
    print("  换音色：python voice.py --set-voice <名字>")
    return 0


def _set_voice(name: str) -> int:
    """把选定的音色写进配置。"""
    import json as _json

    path = ROOT / "config.json"
    data = _json.loads(path.read_text(encoding="utf-8"))
    voice = data.setdefault("voice", {})
    voice["tts_backend"] = "siliconflow"
    voice.setdefault("tts_model", "FunAudioLLM/CosyVoice2-0.5B")
    voice["tts_voice"] = name
    path.write_text(_json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    CONFIG.update({"voice": voice})

    engine = VoiceEngine(CONFIG)
    print(f"已保存音色：{name}，正在试听…")
    result = engine.speak("你好，我是可乐。以后就用这个声音跟你说话了。")
    if result.get("ok"):
        print("✅ 完成。双击「可乐·语音对话」就会用这个声音。")
        return 0
    print(f"❌ 朗读失败：{result.get('message')}")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="可乐 · 语音对话")
    parser.add_argument("--seconds", type=int, default=None, help="可选录音安全上限；自动/手动模式默认至少 5 分钟")
    parser.add_argument("--listen-mode", choices=["auto", "manual", "fixed"],
                        help="本次录音的结束方式，auto 和 manual 都支持按回车结束")
    parser.add_argument("--once", action="store_true", help="只说一轮就退出")
    parser.add_argument("--loop", action="store_true", help="循环模式：每轮说完自动进入下一轮（双击启动用）")
    parser.add_argument("--text", default="", help="不录音，直接用这句话问可乐（测试用）")
    parser.add_argument("--say", default="", help="只朗读这段文字，不走模型")
    parser.add_argument("--demo", action="store_true",
                        help="朗读一句固定的演示文本（供快捷方式调用，避免中文经过 cmd 传参被弄坏）")
    parser.add_argument("--diag-mic", action="store_true", help="诊断麦克风与识别引擎后退出")
    parser.add_argument("--test-stt", action="store_true",
                        help="用她自己的声音测一遍云端识别（不需要你录音）")
    parser.add_argument("--set-stt-key", action="store_true",
                        help="交互式设置云端识别密钥：粘贴后自动写入配置并立刻测试")
    parser.add_argument("--stt-provider", default="siliconflow",
                        choices=["siliconflow", "groq", "azure", "openai"],
                        help="配合 --set-stt-key 使用，默认 siliconflow")
    parser.add_argument("--mic", type=int, default=0, help="用第几个麦克风（默认 0，用 --list-mics 查看）")
    parser.add_argument("--list-mics", action="store_true", help="列出麦克风后退出")
    parser.add_argument("--preview-voices", action="store_true",
                        help="依次朗读多个音色，挑一个最顺耳的")
    parser.add_argument("--ab-voices", default="",
                        help="A/B 对比两个音色，例如 --ab-voices bella,diana")
    parser.add_argument("--set-voice", default="", help="换音色，例如 --set-voice bella")
    parser.add_argument("--voice", default="", help="配合 --say 临时用某个音色")
    parser.add_argument("--no-listen", action="store_true", help="改用键盘输入")
    parser.add_argument("--no-speak", action="store_true", help="不要朗读她的回复")
    args = parser.parse_args()
    if args.listen_mode:
        CONFIG.update({"voice": {"listen_mode": args.listen_mode}}, persist=False)
    args.seconds = recording_limit(args.seconds, CONFIG.get("voice", "listen_mode", "auto"),
                                   int(CONFIG.get("voice", "listen_seconds", 30)))

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

    if args.ab_voices:
        names = [v.strip() for v in args.ab_voices.split(",") if v.strip()]
        if len(names) < 2:
            print("至少给两个音色，例如：--ab-voices bella,diana")
            return 1
        return _ab_voices(names)

    if args.preview_voices:
        return _preview_voices()

    if args.set_voice:
        return _set_voice(args.set_voice)

    if args.voice:
        CONFIG.update({"voice": {"tts_voice": args.voice}})

    if args.list_mics:
        from app import recorder

        print()
        print("麦克风列表（winmm 视角）：")
        for line in recorder.list_devices():
            if line.startswith("MIC|"):
                parts = (line.split("|") + ["", "", ""])[:4]
                print(f"  [{parts[1]}] {parts[2]}   {parts[3]}")
            elif line.startswith("COUNT|"):
                print(f"  设备总数：{line[6:]}")
            else:
                print(f"  {line}")
        print()
        print("  换麦克风：python voice.py --mic 1")
        return 0

    if args.set_stt_key:
        return _set_stt_key(args.stt_provider)

    if args.test_stt:
        banner("云端识别自测（不需要你录音）")
        engine = VoiceEngine(CONFIG)
        probe = engine.probe()
        print(f"  识别后端：{probe['preferred_stt']}   合成后端：{probe['preferred_tts']}")

        if probe["preferred_stt"] != "cloud":
            print()
            print("  现在用的是系统自带识别（离线但准确率一般）。")
            print("  想换成准确率高得多的云端识别，在 config.json 的 voice 段填：")
            print()
            print('    "stt_provider": "siliconflow",')
            print('    "stt_base_url": "https://api.siliconflow.cn/v1",')
            print('    "stt_model": "FunAudioLLM/SenseVoiceSmall",')
            print('    "stt_api_key": "你的硅基流动密钥"')
            return 0

        sample = "今天天气不错，我想吃火锅，但是不要放香菜"
        audio, mime, source = None, "audio/wav", ""

        # 优先用她自己的声音当素材；合成不可用时退化成程序生成的音频，
        # 至少能把"密钥/地址/上传格式"这条链路验证掉
        tts = engine.synthesize(sample)
        if tts.ok:
            audio, mime = tts.audio or b"", tts.mime
            source = "可乐的合成语音"
            info = engine.wav_info(audio) if "wav" in mime else {}
            print(f"  第一步：合成测试语音 → 得到 {len(audio)} 字节（{mime}）{info or ''}")
        else:
            print(f"  第一步：合成不可用（{tts.message}）")
            print("          改用程序生成的测试音频，只验证接口链路")
            audio = _make_test_tone(2.0)
            mime = "audio/wav"
            source = "程序生成的音频"
            print(f"          → 生成 {len(audio)} 字节 16kHz 单声道 WAV")

        print(f"  第二步：把{source}发给云端识别（{engine._cfg('stt_model')}）")
        import time as _time
        started = _time.time()
        result = engine.transcribe(audio, mime, language="zh")
        used = _time.time() - started
        print(f"    后端={result.get('backend')} 耗时={used:.1f}s")

        if not result["ok"]:
            print(f"    ❌ 失败：{result.get('message')}")
            return 1

        heard = (result.get("text") or "").strip()
        print(f"    ✅ 接口调用成功（密钥、地址、上传格式都通），返回文字：{heard!r}")
        if source == "可乐的合成语音":
            same = sum(1 for a, b in zip(sample, heard) if a == b) / max(1, len(sample))
            print(f"    原文：{sample}")
            print(f"    识别：{heard}")
            print(f"    字符重合度：{same:.0%}")
            print("    ✅ 可以正常使用" if same > 0.6
                  else "    ⚠️ 重合度偏低，但接口是通的，真实录音通常比合成语音更好识别")
        else:
            if heard:
                print("    接口返回了内容，说明整条链路正常")
            else:
                print("    （返回为空是正常的——生成的音频里没有说话声）")
            print("    ✅ 云端识别配置正确，可以按回车说话试试了")
        return 0

    if args.diag_mic:
        banner("麦克风与识别引擎诊断")
        try:
            result = subprocess.run(
                [sys.executable, str(REC), "--diag"],
                capture_output=True, timeout=180,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            out = (result.stdout or b"").decode("utf-8", "replace")
            err = (result.stderr or b"").decode("utf-8", "replace").strip()
            printed = False
            for line in out.splitlines():
                line = line.strip()
                if line:
                    print(f"  {line}")
                    printed = True
            if err and not printed:
                print(f"  {err[:400]}")
        except subprocess.TimeoutExpired:
            print("  诊断超时（麦克风可能被占用）")
        print()
        print("  结论提示：")
        print("   · 「麦克风=可用」+ 有识别器 → 直接双击「可乐·语音对话」即可")
        print("   · 「识别引擎无法初始化」→ 到 设置→隐私和安全性→语音 打开语音识别")
        print("   · 「麦克风=不可用」→ 关掉正在占用麦克风的程序，或检查麦克风权限")
        return 0

    engine = VoiceEngine(CONFIG)
    info = engine.probe()

    banner("可乐 · 语音对话")
    print(f"  语音合成：{info['preferred_tts']}   （可选边-tts / sapi）")
    print(f"  语音识别：{info['preferred_stt']}")
    print(f"  模型：{LLM(CONFIG).model}")

    if args.demo:
        args.say = "你好，我是可乐。声音通了，我们以后可以这样说话。"

    if args.say:
        print(f"\n  朗读：{args.say}")
        result = engine.speak(args.say)
        print(f"  {'✅ 已朗读' if result.get('ok') else '❌ ' + str(result.get('message'))}")
        return 0 if result.get("ok") else 1

    if info["preferred_tts"] == "none":
        print("\n  ⚠️ 没有可用的语音合成后端，无法说话。")
        print("     可以运行：python -m pip install edge-tts  然后重试")
        return 1

    if not args.no_listen and not args.text and info["preferred_stt"] == "none":
        print("\n  ⚠️ 没有可用的语音识别后端，改用键盘输入模式。")
        args.no_listen = True

    from app.audio_coord import AudioLease
    audio_lease = AudioLease()
    if not audio_lease.acquire():
        audio_lease.close()
        print("  已有语音正在进行，请先关闭另一个语音窗口，再重新打开。")
        return 1
    store = Store(DATA_DIR / "app.db")
    agent = ChatAgent(CONFIG, store, LLM(CONFIG))

    def respond(user_text: str) -> None:
        from app.speech_stream import ContinuousSpeaker, SentenceSplitter
        from app import player

        print("  💭 她正在想…", end="", flush=True)
        started = time.time()
        reply_parts: list[str] = []

        # 分句 + 后台"合成并连续播放"：
        #   · 文字一出来就同步开始念，不用等整段回复生成完（原来要干等 2 秒多）
        #   · 多句拼成一个音频再播，避免每句一次 play() 造成的断断续续
        splitter = SentenceSplitter()
        base_keep = float(CONFIG.get("voice", "pause_keep_ratio", 0.5) or 0.5)
        speaker = ContinuousSpeaker(
            synthesize_func=engine.synthesize,
            play_func=lambda path: player.play(path.resolve(), wait=True),
            workdir=DATA_DIR / "speech",
            on_event=lambda msg: print(f"\n  ⚠️ {msg}"),
            enabled=not args.no_speak,
            # 裁短句内长停顿，否则 TTS 在每个逗号后都停 0.3~0.8 秒，听着断断续续。
            # 可在 config.json 的 voice.pause_keep_ratio 调整（0=不压缩）。
            squeeze=base_keep,
        )
        speaker.start()
        emotion_shown = False

        for event in agent.chat_stream(user_text, voice_mode=not args.no_speak,
                                          ):
            if event["type"] == "delta":
                piece = event["text"]
                if not reply_parts:
                    # 第一段文字到达：结束"正在想…"那一行（只做一次）
                    print("\r", end="")
                    print("  💬 可乐：", end="", flush=True)
                reply_parts.append(piece)
                print(piece, end="", flush=True)
                for sentence in splitter.feed(piece):
                    speaker.say(sentence)
            elif event["type"] == "ack":
                print("\n  👀 " + event["text"])
                speaker.say(event["text"])
            elif event["type"] == "emotion":
                # 心情变了就提示一下，并在声音上体现
                mood = float(event.get("mood") or 0.0)
                energy = float(event.get("energy") or 0.65)
                print(f"\n  💗 {event.get('reason')}（心情 {mood:+.2f}）")
                from app.emotion import EmotionState
                state = EmotionState(mood=mood, energy=energy)
                if bool(CONFIG.get("emotion", "affect_voice", True)):
                    speaker.speed_scale = state.speed_scale()
                if bool(CONFIG.get("emotion", "affect_pauses", True)):
                    # 心情越好停顿越短（说话紧凑），越低落停顿越长
                    speaker._squeeze = max(0.0, min(1.0, base_keep * state.pause_keep_scale()))
                emotion_shown = True
            elif event["type"] == "memory_saved":
                names = "；".join(m["content"] for m in event["memories"])
                print(f"\n  📝 记住了：{names}")
            elif event["type"] == "notice":
                print(f"\n  ℹ️ {event['message']}")

        rest = splitter.flush()
        if rest:
            speaker.say(rest)

        # 等念完，避免下一轮的声音和这一轮重叠
        speaker.finish(wait=True)

        reply = "".join(reply_parts).strip()
        print()
        if not reply_parts:
            print(f"  💬 可乐：{reply}")
        if speaker.errors:
            print(f"  ⚠️ 有 {len(speaker.errors)} 段没念出来：{speaker.errors[0][:80]}")

    try:
        if args.text:
            print(f"\n  👤 我：{args.text}")
            respond(args.text)
            return 0

        print("\n  你说完她会回复，她说完自动接着听。说「结束语音」或按 Ctrl+C 退出。")
        turn = 0
        while True:
            turn += 1
            banner(f"第 {turn} 轮")
            if args.no_listen:
                try:
                    text = input("  👤 我（打字）：").strip()
                except EOFError:
                    break
                if not text:
                    continue
                if text.lower() in ("exit", "quit", "退出", "再见"):
                    break
            else:
                text = listen(args.seconds, engine, args.mic)
                if not text:
                    time.sleep(0.3)
                    continue
                if voice_command(text) == "stop":
                    print("  好，语音聊天已结束。")
                    break
            respond(text)
            if not args.no_listen:
                time.sleep(0.25)  # 音箱尾音散去后再开麦，避免把她自己当用户
            if args.once:
                break
    except KeyboardInterrupt:
        print("\n\n  已退出。")
    finally:
        try:
            agent.close()
            store.close()
        finally:
            audio_lease.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
