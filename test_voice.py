#!/usr/bin/env python3
"""语音诊断：先确认这台机器能不能说话、能不能听。

为什么需要它：开发环境的沙箱会拦住 Windows 语音子系统，
导致 SAPI / OneCore 全部报"语音未安装"，看起来像机器有问题。
所以请在**你自己的电脑上直接双击/运行**这个脚本看结论。

用法：
    python test_voice.py          # 只检测，不发出声音
    python test_voice.py --play   # 检测并真的朗读一句（会出声）
    python test_voice.py --listen # 额外测试麦克风识别（需要麦克风）
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

PS = "powershell"


def run_ps(script: str, timeout: int = 180) -> tuple[int, str, str]:
    """跑一段 PowerShell，返回 (返回码, 标准输出, 错误输出)。全程 UTF-8。"""
    prelude = (
        "$ErrorActionPreference = 'Continue';"
        "try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { };"
        "try { Add-Type -AssemblyName System.Speech -ErrorAction Stop } "
        "catch { [void][System.Reflection.Assembly]::LoadWithPartialName('System.Speech') };"
    )
    path = Path(tempfile.gettempdir()) / f"agf_voice_{int(time.time() * 1000)}.ps1"
    path.write_text("\ufeff" + prelude + "\n" + script, encoding="utf-8")
    try:
        result = subprocess.run(
            [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path)],
            capture_output=True, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return (
            result.returncode,
            result.stdout.decode("utf-8", "replace") if result.stdout else "",
            result.stderr.decode("utf-8", "replace") if result.stderr else "",
        )
    finally:
        try:
            path.unlink()
        except OSError:
            pass


def section(title: str) -> None:
    print()
    print("-" * 58)
    print(title)
    print("-" * 58)


def test_sapi_voices() -> dict:
    section("1) Windows 自带语音（SAPI）")
    code, out, err = run_ps("""
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
Write-Output "COUNT:$($s.GetInstalledVoices().Count)"
foreach ($v in $s.GetInstalledVoices()) {
    $i = $v.VoiceInfo
    Write-Output ("VOICE|{0}|{1}|enabled={2}|gender={3}" -f $i.Name, $i.Culture.Name, $v.Enabled, $i.Gender)
}
try { $s.SelectVoice(($s.GetInstalledVoices() | Select-Object -First 1).VoiceInfo.Name); Write-Output "SELECT:ok" }
catch { Write-Output "SELECT:failed|$($_.Exception.Message)" }
$s.Dispose()
""")
    print(out.strip() or err.strip()[:400])
    voices = [line.split("|")[1] for line in out.splitlines() if line.startswith("VOICE|")]
    selectable = "SELECT:ok" in out
    print()
    print(f"  => 找到 {len(voices)} 个语音，可选中: {selectable}")
    return {"voices": voices, "selectable": selectable}


def test_sapi_play(play: bool) -> bool:
    section("2) 真的朗读一句" + ("（会出声）" if play else "（静默检测）"))
    if play:
        script = """
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$zh = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'zh*' } | Select-Object -First 1
if ($zh) { try { $s.SelectVoice($zh.VoiceInfo.Name) } catch { } }
$s.Speak([char]0x4F60 + [char]0x597D + [char]0xFF0C + [char]0x6211 + [char]0x662F + [char]0x53EF + [char]0x4E50)
Write-Output "SPEAK:ok"
$s.Dispose()
"""
    else:
        script = """
$out = Join-Path $env:TEMP 'agf_voice_probe.wav'
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$zh = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'zh*' } | Select-Object -First 1
if ($zh) { try { $s.SelectVoice($zh.VoiceInfo.Name) } catch { } }
try {
  $s.SetOutputToWaveFile($out)
  $s.Speak([char]0x4F60 + [char]0x597D)
  $s.Dispose()
  Write-Output "SPEAK:ok|$((Get-Item $out).Length)"
} catch {
  Write-Output "SPEAK:failed|$($_.Exception.Message)"
}
"""
    code, out, err = run_ps(script)
    print((out.strip() or err.strip()[:500]))
    ok = "SPEAK:ok" in out
    if ok:
        size = ""
        if "|" in out.split("SPEAK:ok", 1)[1]:
            size = out.split("SPEAK:ok|", 1)[-1].splitlines()[0].strip()
        print(f"\n  => 语音合成可用 {'（生成 ' + size + ' 字节音频）' if size else '（已出声）'}")
    else:
        print("\n  => 语音合成**不可用**")
        print("     如果这里失败但上面能列出语音，通常是：")
        print("     · 语音包只装了列表没装引擎 → 设置 → 时间和语言 → 语音 → 管理语音，添加中文语音")
        print("     · 或运行环境限制了语音子系统（在沙箱/服务里跑会出现）")
    return ok


def test_recognizers() -> dict:
    section("3) Windows 自带语音识别（STT）")
    code, out, err = run_ps("""
$list = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers()
Write-Output "COUNT:$($list.Count)"
foreach ($r in $list) { Write-Output ("REC|{0}|{1}" -f $r.Id, $r.Culture.Name) }
""")
    print(out.strip() or err.strip()[:400])
    recs = [line.split("|")[1] for line in out.splitlines() if line.startswith("REC|")]
    zh = [line for line in out.splitlines() if line.startswith("REC|") and "zh" in line.lower()]
    print(f"\n  => 找到 {len(recs)} 个识别器，其中中文 {len(zh)} 个")
    if not recs:
        print("     Windows 自带识别不可用；语音输入需要靠云端识别接口（见下面第 4 项）")
    return {"recognizers": recs, "chinese": bool(zh)}


def test_microphone() -> dict:
    section("4) 麦克风设备")
    code, out, err = run_ps("""
$devs = Get-CimInstance Win32_PnPEntity -ErrorAction SilentlyContinue |
  Where-Object { $_.PNPClass -eq 'AudioEndpoint' -or $_.Name -match '麦克风|Microphone|扬声器|Speaker|Realtek|Audio' } |
  Select-Object -ExpandProperty Name
if ($devs) { $devs | ForEach-Object { Write-Output "DEV|$_" } } else { Write-Output "DEV|(查不到音频设备)" }
""", timeout=90)
    print(out.strip() or "(无输出)")
    mics = [l.split("|", 1)[1] for l in out.splitlines() if l.startswith("DEV|") and
            ("麦克风" in l or "Microphone" in l or "Mic" in l)]
    print(f"\n  => 看起来像麦克风的设备：{len(mics)} 个")
    return {"mics": mics}


def test_edge_tts() -> bool:
    section("5) 可选的更自然人声：edge-tts")
    try:
        import asyncio

        import edge_tts
    except ImportError:
        print("  未安装。想要更自然的中文女声（晓晓/晓伊），运行：")
        print("      python -m pip install edge-tts")
        return False
    print(f"  已安装 edge-tts {getattr(edge_tts, '__version__', '')}，测试合成…")
    try:
        async def collect() -> bytes:
            comm = edge_tts.Communicate("你好，我是可乐。", "zh-CN-XiaoxiaoNeural")
            buf = bytearray()
            async for chunk in comm.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    buf.extend(chunk["data"])
            return bytes(buf)

        audio = asyncio.run(collect())
        print(f"  => 可用，收到 {len(audio)} 字节音频（音质明显好于系统自带）")
        return True
    except Exception as exc:
        print(f"  => 失败：{type(exc).__name__}: {exc}")
        print("     可能是网络无法访问微软的语音服务（需要能连外网）")
        return False


def test_listen() -> None:
    section("6) 麦克风识别回环（需要麦克风，且需要系统识别引擎）")
    print("  说明：这一步需要真的对着麦克风说话 3 秒。")
    script = """
Write-Output "LISTEN:start"
$rec = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() |
  Where-Object { $_.Culture.Name -like 'zh*' } | Select-Object -First 1
if (-not $rec) { Write-Output "LISTEN:no-engine"; return }
$engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine($rec.Id)
$engine.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
$engine.SetInputToDefaultAudioDevice()
try {
  $result = $engine.Recognize([TimeSpan]::FromSeconds(6))
  if ($result) { Write-Output "LISTEN:ok|$($result.Text)" } else { Write-Output "LISTEN:nothing" }
} catch {
  Write-Output "LISTEN:failed|$($_.Exception.Message)"
}
$engine.Dispose()
"""
    code, out, err = run_ps(script, timeout=120)
    print((out.strip() or err.strip()[:500]))


def main() -> int:
    parser = argparse.ArgumentParser(description="可乐/可乐 语音能力诊断")
    parser.add_argument("--play", action="store_true", help="真的朗读一句（会出声）")
    parser.add_argument("--listen", action="store_true", help="额外测试麦克风识别")
    args = parser.parse_args()

    print("=" * 58)
    print("  语音能力诊断")
    print("=" * 58)

    sapi = test_sapi_voices()
    speak_ok = test_sapi_play(args.play)
    stt = test_recognizers()
    mic = test_microphone()
    edge_ok = test_edge_tts()
    if args.listen:
        test_listen()

    section("结论 / 建议")
    if speak_ok:
        print("  · 她可以立刻说话：用系统自带语音，零安装零费用（音色偏导航音）")
    elif edge_ok:
        print("  · 系统自带语音不可用，但 edge-tts 可用 → 用 edge-tts，音质更好")
    else:
        print("  · 两个合成后端都不可用。请到「设置 → 时间和语言 → 语音」添加中文语音包，")
        print("    或运行 python -m pip install edge-tts 走在线语音")

    if stt["chinese"]:
        print("  · 她能听懂你说话：用系统自带中文识别（离线、免费，准确率一般）")
    else:
        print("  · 系统没有中文识别引擎 → 想让她听懂，需要配置云端识别接口")

    if not mic["mics"]:
        print("  · 没检测到麦克风设备。笔记本自带麦克风一般会显示为「麦克风阵列」")
        print("    如果用外接设备（小盒子/蓝牙耳机），插上后重跑本脚本确认")

    print()
    print("  把这里的输出发给我，我按实际可用的后端把声音接上。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
