"""列出录音设备并给出建议（用系统命令，不用 COM 接口）。

COM 音频接口在受限环境会被拒绝，改用 Get-CimInstance / Get-PnpDevice，
这些在本机和用户机器上都能用。
"""

import subprocess
import sys
import tempfile
from pathlib import Path

PS = "powershell"

SCRIPT = r"""
$ErrorActionPreference = 'Continue'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

Write-Output "=== A. 音频输入类设备（PnpDevice）==="
try {
    $devs = Get-PnpDevice -Class AudioEndpoint -ErrorAction Stop |
            Where-Object { $_.FriendlyName -match '麦克风|Microphone|Mic|输入|Input' }
    if ($devs) {
        foreach ($d in $devs) {
            Write-Output ("DEV|{0}|{1}" -f $d.Status, $d.FriendlyName)
        }
    } else {
        Write-Output "DEV|?|（AudioEndpoint 类里没找到麦克风）"
    }
} catch {
    Write-Output "DEV|?|Get-PnpDevice 不可用：$($_.Exception.Message)"
}

Write-Output ""
Write-Output "=== B. 声音输入设备（Win32_SoundDevice 全量）==="
try {
    Get-CimInstance Win32_SoundDevice -ErrorAction Stop | ForEach-Object {
        Write-Output ("SND|{0}|{1}" -f $_.Status, $_.Name)
    }
} catch {
    Write-Output "SND|?|$($_.Exception.Message)"
}

Write-Output ""
Write-Output "=== C. 当前默认录音设备（注册表）==="
try {
    $base = 'HKCU:\Software\Microsoft\Multimedia\Sound Mapper'
    if (Test-Path $base) {
        Get-ItemProperty $base | Select-Object -Property * -ExcludeProperty PS* |
            ForEach-Object { $_.PSObject.Properties | ForEach-Object {
                Write-Output ("MAP|{0} = {1}" -f $_.Name, $_.Value) } }
    } else {
        Write-Output "MAP|（没有 Sound Mapper 记录，说明用的是系统默认）"
    }
} catch { Write-Output "MAP|$($_.Exception.Message)" }

Write-Output ""
Write-Output "=== D. 麦克风音效增强（可能削掉语音）==="
try {
    $fx = Get-ChildItem 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Capture' -ErrorAction Stop
    $found = 0
    foreach ($key in $fx) {
        $propPath = Join-Path $key.PSPath 'Properties'
        if (Test-Path $propPath) {
            $props = Get-ItemProperty $propPath
            $name = $props.'{a45c254e-df1c-4efd-8020-67d146a850e0},2'
            if ($name) { Write-Output ("CAP|{0}" -f $name); $found++ }
        }
    }
    if ($found -eq 0) { Write-Output "CAP|（读不到设备名）" }
} catch { Write-Output "CAP|$($_.Exception.Message)" }
"""


def main() -> int:
    path = Path(tempfile.gettempdir()) / "list_mics2.ps1"
    path.write_text("\ufeff" + SCRIPT, encoding="utf-8")
    try:
        result = subprocess.run(
            [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path)],
            capture_output=True, timeout=180,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (result.stdout or b"").decode("utf-8", "replace")
        err = (result.stderr or b"").decode("utf-8", "replace")
        if not out.strip():
            print("没有输出。stderr：")
            print(err.strip()[:800])
            return 1
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("DEV|"):
                _, status, name = line.split("|", 2)
                print(f"   [{status}] {name}")
            elif line.startswith("SND|"):
                _, status, name = line.split("|", 2)
                print(f"   [{status}] {name}")
            elif line.startswith("CAP|"):
                print(f"   · {line[4:]}")
            elif line.startswith("MAP|"):
                print(f"   {line[4:]}")
            elif line.startswith("==="):
                print()
                print(line)
        return 0
    finally:
        try:
            path.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
