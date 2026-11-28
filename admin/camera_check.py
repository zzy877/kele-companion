"""检测这台机器能不能用摄像头抓一帧画面。

为什么单独做这个工具：视觉系统的第一步是"拿到一张照片"。
Windows 上这事意外地麻烦（没有 OpenCV 时），所以先确认可行性，
再决定要不要做完整功能。

会尝试多种方式，并把每一种的结果都打印出来：
  1. PowerShell + Windows.Media（系统相机 API）
  2. PowerShell + WIA（Windows 图像采集，老接口）
  3. ffmpeg（如果装过）
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.runtime_paths import PATHS
OUT = PATHS.data / "camera-test.jpg"


def run(cmd: list[str], timeout: int = 60) -> tuple[int, str]:
    try:
        result = subprocess.run(cmd, capture_output=True, text=True,
                                timeout=timeout, errors="replace")
        return result.returncode, ((result.stdout or "") + (result.stderr or "")).strip()
    except subprocess.TimeoutExpired:
        return -1, "超时"
    except Exception as exc:
        return -2, f"{type(exc).__name__}: {exc}"


def try_powershell(script: str, label: str) -> bool:
    probe = Path(tempfile.gettempdir()) / f"cam-{label}.ps1"
    probe.write_text("\ufeff" + script, encoding="utf-8")
    code, out = run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                     "-File", str(probe)])
    ok = OUT.is_file() and OUT.stat().st_size > 5000
    print(f"  返回码 {code} | 文件 {'生成' if ok else '未生成'}")
    for line in out.splitlines()[:6]:
        print(f"    {line[:110]}")
    return ok


def main() -> int:
    print("=" * 64)
    print("  摄像头抓帧检测")
    print("=" * 64)

    print("\n=== 0) 设备列表 ===")
    code, out = run(["powershell", "-NoProfile", "-Command",
                     "Get-CimInstance Win32_PnPEntity | "
                     "Where-Object { $_.PNPClass -eq 'Camera' -or $_.Name -match 'Camera' } | "
                     "Select-Object -ExpandProperty Name"])
    for line in (out or "（无）").splitlines()[:6]:
        print(f"  {line}")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    if OUT.exists():
        OUT.unlink()

    print("\n=== 1) Windows.Media（系统相机 API）===")
    media_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }})[0]
function Await($op, $type) {{
  $m = $asTaskGeneric.MakeGenericMethod($type)
  $t = $m.Invoke($null, @($op))
  $t.Wait(20000) | Out-Null
  $t.Result
}}
$null = [Windows.Media.Capture.MediaCapture, Windows.Media.Capture, ContentType=WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Media.MediaProperties.ImageEncodingProperties, Windows.Media, ContentType=WindowsRuntime]

$capture = New-Object Windows.Media.Capture.MediaCapture
Await ($capture.InitializeAsync()) ([object]) | Out-Null
$props = [Windows.Media.MediaProperties.ImageEncodingProperties]::CreateJpeg()
$folder = Await ([Windows.Storage.StorageFolder]::GetFolderFromPathAsync('{OUT.parent}')) ([Windows.Storage.StorageFolder])
$file = Await ($folder.CreateFileAsync('{OUT.name}', [Windows.Storage.CreationCollisionOption]::ReplaceExisting)) ([Windows.Storage.StorageFile])
Await ($capture.CapturePhotoToStorageFileAsync($props, $file)) ([object]) | Out-Null
$capture.Dispose()
Write-Output "DONE"
"""
    if try_powershell(media_script, "media"):
        print("  ✅ Windows.Media 抓帧成功")
    else:
        print("  ❌ Windows.Media 不行")

        print("\n=== 2) WIA（老接口）===")
        wia_script = f"""
$ErrorActionPreference = 'Stop'
$dialog = New-Object -ComObject WIA.CommonDialog
$image = $dialog.ShowAcquireImage(2)
if ($image) {{
  $image.SaveFile('{OUT}')
  Write-Output "DONE"
}} else {{
  Write-Output "NOIMAGE"
}}
"""
        if try_powershell(wia_script, "wia"):
            print("  ✅ WIA 抓帧成功")
        else:
            print("  ❌ WIA 也不行")

            print("\n=== 3) ffmpeg ===")
            code, out = run(["ffmpeg", "-version"])
            if code == 0:
                code, out = run(["ffmpeg", "-y", "-f", "dshow", "-i", "video=Integrated Camera",
                                 "-frames:v", "1", str(OUT)])
                print(f"  ffmpeg 返回码 {code}")
            else:
                print("  ❌ 没装 ffmpeg")

    print("\n" + "=" * 64)
    if OUT.is_file() and OUT.stat().st_size > 5000:
        size = OUT.stat().st_size
        print(f"  ✅ 能抓帧：{OUT}")
        print(f"     大小 {size // 1024} KB")
        print("     可以打开这张图确认是不是拍到了画面。")
        return 0
    print("  ❌ 这台机器上没抓到画面")
    print("     可以试：打开系统「相机」应用，看能不能用摄像头。")
    print("     如果系统相机也用不了，说明是权限或驱动问题，需要先解决那个。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
