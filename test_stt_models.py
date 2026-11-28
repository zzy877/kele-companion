#!/usr/bin/env python3
"""用你自己的真实录音，对比所有识别模型 —— 找出对你最准的那个。

为什么需要它：用合成语音测试时所有模型都是 100%，分不出高下。
只有拿你真实麦克风录的音频测，才能看出差距。

用法：
    python test_stt_models.py              # 录 8 秒，然后跑所有模型对比
    python test_stt_models.py --seconds 10
    python test_stt_models.py --wav 录音.wav   # 用已有的录音文件测（可反复测同一段）
    python test_stt_models.py --save 我的录音.wav  # 顺便把这次录音存下来
"""

from __future__ import annotations

import argparse
import json
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from app.config import DATA_DIR, CONFIG
from app.voice import VoiceEngine

RECORDER = ROOT / "record_and_recognize.py"
ctx = ssl.create_default_context()

# 硅基流动上全部 5 个识别模型（按之前的实测速度排序）
MODELS = [
    "Qwen/Qwen3-ASR-1.7B",
    "XingChenAGI/XingChenASR-V3.2",
    "FunAudioLLM/SenseVoiceSmall",
    "XingChenAGI/XingChenASR-Diarize-V3.0",
    "XingChenAGI/XingChenASR-V3.2-Ultra",
]


def record_via_recognizer(seconds: int, save_to: Path) -> bool:
    """录音到 WAV。

    优先用 app.recorder（WASAPI，16k 单声道，最适合云端识别）；
    如果本机不允许，再退回到 record_and_recognize.py 的路径试一次。
    """
    from app.recorder import record as wasapi_record

    ok, message = wasapi_record(save_to.resolve(), seconds)
    if ok:
        print(f"  录音完成（WASAPI）：{message}")
        return True

    print(f"  WASAPI 录音不可用：{message}")
    print("  改用备选录音路径…")
    result = subprocess.run(
        [sys.executable, str(RECORDER), "--seconds", str(seconds)],
        capture_output=True, timeout=seconds + 150,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    out = (result.stdout or b"").decode("utf-8", "replace")
    for line in out.splitlines():
        if line.startswith("REC|"):
            print(f"  {line}")
    return save_to.is_file() and save_to.stat().st_size > 1000


def transcribe(model: str, audio: bytes, base: str, key: str) -> tuple[bool, str, float]:
    boundary = "----cmp"
    body = bytearray()
    body += f"--{boundary}\r\n".encode()
    body += b'Content-Disposition: form-data; name="model"\r\n\r\n'
    body += model.encode() + b"\r\n"
    body += f"--{boundary}\r\n".encode()
    body += b'Content-Disposition: form-data; name="file"; filename="audio.wav"\r\n'
    body += b"Content-Type: audio/wav\r\n\r\n"
    body += audio + b"\r\n"
    body += f"--{boundary}--\r\n".encode()

    req = urllib.request.Request(
        f"{base}/audio/transcriptions", data=bytes(body), method="POST",
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=180, context=ctx) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        return True, (data.get("text") or "").strip(), time.time() - started
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:150]}", time.time() - started
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}", time.time() - started


def main() -> int:
    parser = argparse.ArgumentParser(description="用真实录音对比所有识别模型")
    parser.add_argument("--seconds", type=int, default=8, help="录多久，默认 8 秒")
    parser.add_argument("--wav", default="", help="用已有录音文件，不再录新的")
    parser.add_argument("--save", default="", help="把这次录音保存到指定文件")
    args = parser.parse_args()

    base = CONFIG.get("voice", "stt_base_url") or "https://api.siliconflow.cn/v1"
    key = CONFIG.get("voice", "stt_api_key") or ""
    if not key:
        print("还没有配置识别密钥。先运行： python voice.py --set-stt-key")
        return 1

    engine = VoiceEngine(CONFIG)

    if args.wav:
        wav_path = Path(args.wav)
        if not wav_path.is_file():
            print(f"找不到录音文件：{wav_path}")
            return 1
        audio = wav_path.read_bytes()
        print(f"使用已有录音：{wav_path}（{len(audio)} 字节）")
    else:
        print("=" * 60)
        print("  真实录音对比测试")
        print("=" * 60)
        print(f"  即将录 {args.seconds} 秒。请用平时的语速说一句完整的话，")
        print("  比如：今天下午三点我要去图书馆还书，顺便买杯咖啡。")
        print()

        # 让 record_and_recognize 录音并留档：它内部用系统引擎识别，
        # 这里借它的录音能力 —— 但那个脚本不导出音频，所以改用 voice 模块的录音路径：
        # 直接用 PowerShell 录 WAV（和 voice.log 里同一套）。
        wav_path = Path(args.save) if args.save else (DATA_DIR / "my-voice.wav")
        wav_path.parent.mkdir(parents=True, exist_ok=True)

        print(f"  开始录音 {args.seconds} 秒，请说话…")
        if not record_via_recognizer(args.seconds, wav_path):
            print("  录音失败。可以换成 --wav 指定一个已有的 wav 文件重测。")
            return 1
        audio = wav_path.read_bytes()
        print(f"  录音完成：{wav_path}（{len(audio)} 字节，{args.seconds}s）")

    info = engine.wav_info(audio) if audio[:4] == b"RIFF" else {}
    print(f"  音频信息：{info}")
    print()
    print("=" * 60)
    print("  各模型识别结果")
    print("=" * 60)

    results = []
    for model in MODELS:
        ok, text, seconds = transcribe(model, audio, base, key)
        if not ok:
            print(f"\n  ❌ {model}")
            print(f"     {text}")
            continue
        results.append((model, text, seconds))
        print(f"\n  【{model}】  耗时 {seconds:.1f}s")
        print(f"    {text or '（空）'}")

    if not results:
        print("\n所有模型都失败了，检查密钥和余额。")
        return 1

    print()
    print("=" * 60)
    print("  怎么选")
    print("=" * 60)
    print("  把上面各模型的结果和你说的话对比：")
    print("   · 哪个最接近你说的内容 -> 就选那个")
    print("   · 都差不多 -> 选最快的（Qwen3-ASR 0.5s 左右）")
    print("   · 都错得离谱 -> 问题在录音，不在模型（见下面提示）")
    print()
    print("  告诉我你选了哪个，或直接发我上面的输出，我来改配置。")
    print()
    print("  如果全都识别不准，先查这三件事：")
    print("   1. python voice.py --diag-mic   看是不是用错了麦克风")
    print("   2. Windows 设置→系统→声音→输入，确认默认设备是你在用的那个麦克风")
    print("   3. 看看有没有开着降噪/回声消除（Nahimic、NVIDIA Broadcast 之类），")
    print("      它们会把语音削掉一部分，导致识别变差")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
