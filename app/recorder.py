"""录音到 WAV（Windows 自带 winmm 的 waveIn 接口，不需要装任何 Python 包）。

为什么用 winmm 而不是 WASAPI：
    WASAPI 需要自己封送 IMMDevice / IAudioClient / IAudioCaptureClient 三个 COM 接口，
    代码又长又容易在 Marshal 上翻车（实测报"指定的转换无效"）。
    winmm 的 waveIn 系列是四个简单函数调用，从 Windows 3.1 活到今天，稳定得多。

关键点：**边录边判断你什么时候说完**。
    Windows 自带识别会在它认为"说完了"时提前收尾，念得快时会把后半句剪掉，
    所以我们自己录、自己判断端点：
      · 检测到连续静音（默认 1.1 秒）就结束，不用掐秒表
      · seconds 只是**最长上限**，说多久都行（只要不停顿太久）
      · 也可以手动结束（按回车），靠临时目录里的标记文件通知 C# 那边收尾

用法：
    python -m app.recorder 5 out.wav       # 录 5 秒
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
from pathlib import Path

PS = "powershell"

CSHARP = r"""
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

public static class KolaMic
{
    [StructLayout(LayoutKind.Sequential)]
    public struct WAVEFORMATEX
    {
        public ushort wFormatTag;
        public ushort nChannels;
        public uint nSamplesPerSec;
        public uint nAvgBytesPerSec;
        public ushort nBlockAlign;
        public ushort wBitsPerSample;
        public ushort cbSize;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct WAVEHDR
    {
        public IntPtr lpData;
        public uint dwBufferLength;
        public uint dwBytesRecorded;
        public IntPtr dwUser;
        public uint dwFlags;
        public uint dwLoops;
        public IntPtr lpNext;
        public IntPtr reserved;
    }

    [DllImport("winmm.dll", SetLastError = true)]
    static extern int waveInGetNumDevs();

    // 必须显式声明 CharSet.Unicode：winmm 的设备名是宽字符，
    // 不声明会被当 ANSI 读，中文设备名变成乱码。
    [DllImport("winmm.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern int waveInGetDevCaps(IntPtr deviceID, ref WAVEOUTCAPS caps, int size);

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    public struct WAVEOUTCAPS
    {
        public ushort wMid;
        public ushort wPid;
        public uint vDriverVersion;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)]
        public string szPname;
        public uint dwFormats;
        public ushort wChannels;
        public ushort wReserved1;
        public uint dwSupport;
    }

    [DllImport("winmm.dll", SetLastError = true)]
    static extern int waveInOpen(out IntPtr hwi, uint deviceID, ref WAVEFORMATEX fmt,
                                 IntPtr callback, IntPtr instance, uint flags);

    [DllImport("winmm.dll", SetLastError = true)]
    static extern int waveInPrepareHeader(IntPtr hwi, ref WAVEHDR hdr, int size);

    [DllImport("winmm.dll", SetLastError = true)]
    static extern int waveInUnprepareHeader(IntPtr hwi, ref WAVEHDR hdr, int size);

    [DllImport("winmm.dll", SetLastError = true)]
    static extern int waveInAddBuffer(IntPtr hwi, ref WAVEHDR hdr, int size);

    [DllImport("winmm.dll", SetLastError = true)]
    static extern int waveInStart(IntPtr hwi);

    [DllImport("winmm.dll", SetLastError = true)]
    static extern int waveInStop(IntPtr hwi);

    [DllImport("winmm.dll", SetLastError = true)]
    static extern int waveInReset(IntPtr hwi);

    [DllImport("winmm.dll", SetLastError = true)]
    static extern int waveInClose(IntPtr hwi);

    public static string DeviceCount()
    {
        return waveInGetNumDevs().ToString();
    }

    public static string DeviceNames()
    {
        int n = waveInGetNumDevs();
        var sb = new System.Text.StringBuilder();
        for (int i = 0; i < n; i++)
        {
            WAVEOUTCAPS caps = new WAVEOUTCAPS();
            int hr = waveInGetDevCaps((IntPtr)i, ref caps, Marshal.SizeOf(caps));
            if (hr == 0) sb.AppendLine("MIC|" + i + "|" + caps.szPname +
                                       "|ch=" + caps.wChannels);
            else sb.AppendLine("MIC|" + i + "|(读取失败 hr=" + hr + ")");
        }
        return sb.ToString();
    }

    public static string Record(string path, int seconds, int deviceId)
    {
        return RecordSmart(path, seconds, deviceId, 0, 0, 0, 0, "");
    }

    // 边录边判断"他说完了没有"。
    //   maxSeconds    : 最长录多久（安全上限，防止一直录下去）
    //   silenceStopMs : 检测到这么久的静音就结束（0 = 不自动结束）
    //   minSpeechMs   : 至少要听到这么久的说话声才允许自动结束
    //   startTimeoutMs: 一直没有说话的话，等这么久就放弃
    public static string RecordSmart(string path, int maxSeconds, int deviceId,
                                     int silenceStopMs, int minSpeechMs,
                                     int startTimeoutMs, int silenceFloor,
                                     string stopFlag)
    {
        int devices = waveInGetNumDevs();
        if (devices <= 0)
            return "ERROR|系统报告 0 个录音设备（waveInGetNumDevs=0）：麦克风没接好或被禁用";

        WAVEFORMATEX fmt = new WAVEFORMATEX();
        fmt.wFormatTag = 1;                 // WAVE_FORMAT_PCM
        fmt.nChannels = 1;                  // 单声道，识别首选
        fmt.nSamplesPerSec = 16000;         // 16kHz，识别首选
        fmt.wBitsPerSample = 16;
        fmt.nBlockAlign = (ushort)(fmt.nChannels * fmt.wBitsPerSample / 8);
        fmt.nAvgBytesPerSec = fmt.nSamplesPerSec * fmt.nBlockAlign;
        fmt.cbSize = 0;

        IntPtr hwi;
        int hr = waveInOpen(out hwi, (uint)deviceId, ref fmt, IntPtr.Zero, IntPtr.Zero, 0);
        if (hr != 0)
        {
            string hint = "";
            if (hr == 32) hint = "（设备正在被其它程序独占：会议/通话/录音软件占着麦克风）";
            else if (hr == 2) hint = "（设备 ID 不存在）";
            else if (hr == 4) hint = "（不支持这个格式：该麦克风不支持 16kHz 单声道）";
            return "ERROR|打开录音设备失败 code=" + hr + hint;
        }

        int bufSize = (int)(fmt.nAvgBytesPerSec * maxSeconds);
        IntPtr buffer = Marshal.AllocHGlobal(bufSize);
        WAVEHDR hdr = new WAVEHDR();
        hdr.lpData = buffer;
        hdr.dwBufferLength = (uint)bufSize;
        hdr.dwBytesRecorded = 0;
        hdr.dwFlags = 0;

        int size = Marshal.SizeOf(hdr);
        hr = waveInPrepareHeader(hwi, ref hdr, size);
        if (hr != 0) { Marshal.FreeHGlobal(buffer); waveInClose(hwi); return "ERROR|prepareHeader 失败 code=" + hr; }

        hr = waveInAddBuffer(hwi, ref hdr, size);
        if (hr != 0) { waveInUnprepareHeader(hwi, ref hdr, size); Marshal.FreeHGlobal(buffer); waveInClose(hwi); return "ERROR|addBuffer 失败 code=" + hr; }

        hr = waveInStart(hwi);
        if (hr != 0) { waveInUnprepareHeader(hwi, ref hdr, size); Marshal.FreeHGlobal(buffer); waveInClose(hwi); return "ERROR|start 失败 code=" + hr; }

        // ---- 边录边判断，而不是睡满整个时间窗 ----
        // 为什么要这样：固定时长会逼用户掐着秒表说话，
        // 说长一点就被截断，说短一点就浪费一半时间，很不自然。
        int stepMs = 100;
        int waited = 0;
        int silenceRunMs = 0;
        int speechMs = 0;
        int speechPeak = 0;
        bool autoStopped = false;

        while (waited < maxSeconds * 1000)
        {
            Thread.Sleep(stepMs);
            waited += stepMs;

            // 即使尚未收到音频，也要响应手动停止和没开口超时。
            if (!string.IsNullOrEmpty(stopFlag) && File.Exists(stopFlag))
            {
                autoStopped = true;
                break;
            }
            if (startTimeoutMs > 0 && speechMs == 0 && waited >= startTimeoutMs)
                break;

            int recorded = (int)hdr.dwBytesRecorded;
            if (recorded <= 0) continue;

            // 只看最近 100ms 的样本算音量
            // 注意：nAvgBytesPerSec 是 uint，直接除会报"无法隐式转换为 int"
            int windowBytes = (int)(fmt.nAvgBytesPerSec / 10);
            if (windowBytes > recorded) windowBytes = recorded;
            int start = recorded - windowBytes;
            if (start < 0) start = 0;

            long sum = 0;
            int count = 0;
            for (int i = start; i + 1 < recorded; i += 2)
            {
                short s = (short)(Marshal.ReadByte(buffer, i) |
                                  (Marshal.ReadByte(buffer, i + 1) << 8));
                sum += (long)s * s;
                count++;
            }
            if (count == 0) continue;
            int rms = (int)Math.Sqrt(sum / (double)count);
            if (rms > speechPeak) speechPeak = rms;

            int floor = silenceFloor > 0 ? silenceFloor : 350;
            if (rms >= floor)
            {
                speechMs += stepMs;
                silenceRunMs = 0;
            }
            else if (speechMs >= minSpeechMs)
            {
                silenceRunMs += stepMs;
                if (silenceStopMs > 0 && silenceRunMs >= silenceStopMs)
                {
                    autoStopped = true;
                    break;
                }
            }

            // 手动结束：标记文件出现就收尾（按回车时 Python 会建这个文件）
            if (!string.IsNullOrEmpty(stopFlag) && File.Exists(stopFlag))
            {
                autoStopped = true;
                break;
            }

            // 一直没开口：别干等满 maxSeconds
            if (startTimeoutMs > 0 && speechMs == 0 && waited >= startTimeoutMs)
            {
                break;
            }
        }

        waveInStop(hwi);
        waveInReset(hwi);
        waveInUnprepareHeader(hwi, ref hdr, size);
        waveInClose(hwi);

        int finalRecorded = (int)hdr.dwBytesRecorded;
        if (finalRecorded <= 0) finalRecorded = (int)(fmt.nAvgBytesPerSec * (waited / 1000));
        if (finalRecorded > bufSize) finalRecorded = bufSize;
        int lengthBytes = finalRecorded;       // 别叫 recorded：循环里已有一个同名变量
        byte[] data = new byte[lengthBytes];
        Marshal.Copy(buffer, data, 0, lengthBytes);
        Marshal.FreeHGlobal(buffer);

        using (BinaryWriter w = new BinaryWriter(File.Create(path)))
        {
            w.Write(new char[] { 'R','I','F','F' });
            w.Write(36 + lengthBytes);
            w.Write(new char[] { 'W','A','V','E' });
            w.Write(new char[] { 'f','m','t',' ' });
            w.Write(16);
            w.Write(fmt.wFormatTag);
            w.Write(fmt.nChannels);
            w.Write(fmt.nSamplesPerSec);
            w.Write(fmt.nAvgBytesPerSec);
            w.Write(fmt.nBlockAlign);
            w.Write(fmt.wBitsPerSample);
            w.Write(new char[] { 'd','a','t','a' });
            w.Write(lengthBytes);
            w.Write(data);
        }

        // 顺便算一下音量，判断是不是根本没录到声音
        // 变量名别和循环里的重名（sum / recorded 都踩过）
        long totalSum = 0;
        int peak = 0;
        for (int i = 0; i + 1 < data.Length; i += 2)
        {
            short s = (short)(data[i] | (data[i + 1] << 8));
            int v = Math.Abs((int)s);
            if (v > peak) peak = v;
            totalSum += (long)v * v;
        }
        double rms2 = data.Length > 2 ? Math.Sqrt((double)totalSum / (data.Length / 2)) : 0;
        return "OK|16000|1|16|" + lengthBytes + "|peak=" + peak + "|rms=" + (int)rms2
             + "|dev=" + deviceId + "|ms=" + waited
             + "|speech=" + speechMs + "|auto=" + (autoStopped ? 1 : 0);
    }
}
"""


def _run(script: str, timeout: int = 180, csharp: str = CSHARP) -> tuple[int, str, str]:
    prelude = (
        "$ErrorActionPreference = 'Continue';\n"
        "try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }\n"
        "Add-Type -TypeDefinition @'\n" + csharp + "\n'@\n"
    )
    path = Path(tempfile.gettempdir()) / f"kola_mic_{int(time.time() * 1000)}.ps1"
    path.write_text("\ufeff" + prelude + script, encoding="utf-8")
    try:
        result = subprocess.run(
            [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path)],
            capture_output=True, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return (
            result.returncode,
            (result.stdout or b"").decode("utf-8", "replace"),
            (result.stderr or b"").decode("utf-8", "replace"),
        )
    finally:
        try:
            path.unlink()
        except OSError:
            pass


def list_devices() -> list[str]:
    """列出可用的录音设备（winmm 视角）。"""
    code, out, err = _run(
        "if (-not ('KolaMic' -as [type])) { Write-Output 'FAIL|编译失败'; return }\n"
        "Write-Output ('COUNT|' + [KolaMic]::DeviceCount())\n"
        "Write-Output ([KolaMic]::DeviceNames())\n",
        timeout=60,
    )
    lines = [l.strip() for l in out.splitlines() if l.strip()]
    return lines or [f"FAIL|{(err or out).strip()[:200]}"]


# 手动结束录音用的标记文件。
# 为什么用文件而不是命名管道：录音器是一个**独立的 PowerShell 进程**，
# 而 DSH 沙箱不允许进程间走命名管道，用文件当信号最简单可靠。
_STOP_FLAG = Path(tempfile.gettempdir()) / "kola_record_stop.flag"


def request_stop() -> None:
    """请求正在进行的录音尽快结束（手动模式用）。

    做法：在临时目录放一个标记文件，C# 那边每 100ms 检查一次。
    为什么不用更"正规"的 IPC：这个录音器是一个**独立的 PowerShell 进程**，
    而 DSH 沙箱不允许进程间走命名管道，所以用文件当信号最简单可靠。
    """
    try:
        _STOP_FLAG.parent.mkdir(parents=True, exist_ok=True)
        _STOP_FLAG.write_text("stop", encoding="utf-8")
    except Exception:
        pass


def clear_stop() -> None:
    """清掉停止标记（每次开始录音前调用）。"""
    try:
        _STOP_FLAG.unlink(missing_ok=True)
    except Exception:
        pass


def record(path: Path, seconds: int = 60, device_id: int = 0,
           silence_stop_ms: int = 0, min_speech_ms: int = 0,
           start_timeout_ms: int = 0, silence_floor: int = 0,
           clear_stop_flag: bool = True) -> tuple[bool, str]:
    """录一段音频到 path。返回 (是否成功, 说明)。

    两种模式：
      * silence_stop_ms = 0  -> 录满 seconds（老行为）
      * silence_stop_ms > 0  -> **听到你说完就停**：至少说够 min_speech_ms，
        然后连续静音 silence_stop_ms 就结束。seconds 变成"最长上限"。

    为什么要第二种：固定时长会逼你掐着秒表说话 ——
    说长一点被截断，说短一点浪费一半时间，很不自然。
    """
    if clear_stop_flag:
        clear_stop()
    seconds = max(1, min(1800, int(seconds)))
    escaped_path = str(path).replace("'", "''")
    escaped_flag = str(_STOP_FLAG).replace("'", "''")
    code, out, err = _run(
        "if (-not ('KolaMic' -as [type])) { Write-Output 'ERROR|录音组件编译失败'; return }\n"
        f"Write-Output ([KolaMic]::RecordSmart('{escaped_path}', {seconds}, {device_id}, "
        f"{silence_stop_ms}, {min_speech_ms}, {start_timeout_ms}, {silence_floor}, "
        f"'{escaped_flag}'))\n",
        # 现在 seconds 是"最长上限"，实际往往几秒就结束；
        # 但超时必须按上限算，否则说长一点会被外层提前掐掉。
        timeout=int(seconds) + 100,
    )
    line = next((l.strip() for l in out.splitlines() if l.startswith(("OK|", "ERROR|"))), "")
    if line.startswith("OK|"):
        parts = line.split("|")
        detail = f"{parts[1]}Hz/{parts[2]}ch/{parts[3]}bit，{parts[4]} 字节"
        extra = [p for p in parts[5:] if "=" in p]
        if extra:
            detail += "，" + "，".join(extra)
        return True, detail
    if line.startswith("ERROR|"):
        return False, line[6:]
    return False, (err.strip()[:400] or out.strip()[:400] or "没有输出")


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1 and sys.argv[1] in ("--list", "-l"):
        print("录音设备：")
        for line in list_devices():
            if line.startswith("MIC|"):
                _, idx, name, extra = (line.split("|") + ["", ""])[:4]
                print(f"  [{idx}] {name}  {extra}")
            elif line.startswith("COUNT|"):
                print(f"  设备总数：{line[6:]}")
            else:
                print(f"  {line}")
        raise SystemExit(0)

    seconds = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    target = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("mic-test.wav")
    print(f"录 {seconds} 秒到 {target} …")
    ok, message = record(target.resolve(), seconds)
    print(("✅ " if ok else "❌ ") + message)
    raise SystemExit(0 if ok else 1)
