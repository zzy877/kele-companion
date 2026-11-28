"""把生成的 .ico 里的 PNG 图取出来，拼成一张预览图，方便确认图标长得对不对。"""

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
from app.runtime_paths import PATHS
ICON_DIR = PATHS.data / "icons"


def extract_largest_png(ico_path: Path) -> bytes | None:
    data = ico_path.read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    if kind != 1:
        return None
    best = None
    for i in range(count):
        off = 6 + 16 * i
        width, height, _colors, _res, _planes, _bpp, size, offset = struct.unpack_from(
            "<BBBBHHII", data, off
        )
        real = 256 if width == 0 else width
        payload = data[offset:offset + size]
        if payload[:8] == b"\x89PNG\r\n\x1a\n":
            if best is None or real > best[0]:
                best = (real, payload)
    return best[1] if best else None


def build_sheet(entries: list[tuple[str, bytes]], out: Path, size: int = 128) -> None:
    """用 PowerShell 拼图（没有任何第三方图像库也能做）。"""
    import subprocess
    import tempfile

    work = ICON_DIR / "_preview"
    work.mkdir(parents=True, exist_ok=True)
    files = []
    for name, png in entries:
        path = work / f"{name}.png"
        path.write_bytes(png)
        files.append(str(path))

    script = """
Add-Type -AssemblyName System.Drawing
$out = $args[0]
$size = [int]$args[1]
$files = $args[2..($args.Count - 1)]
$pad = 30
$sheet = New-Object System.Drawing.Bitmap (($files.Count * ($size + $pad)), ($size + $pad))
$g = [System.Drawing.Graphics]::FromImage($sheet)
$g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
$g.Clear([System.Drawing.Color]::FromArgb(26,26,34))
$font = New-Object System.Drawing.Font('Segoe UI', 10)
for ($i = 0; $i -lt $files.Count; $i++) {
    $img = [System.Drawing.Image]::FromFile($files[$i])
    $x = $i * ($size + $pad) + 15
    $g.DrawImage($img, $x, 15, $size, $size)
    $name = [System.IO.Path]::GetFileNameWithoutExtension($files[$i])
    $g.DrawString($name, $font, [System.Drawing.Brushes]::White, $x, ($size + 18))
    $img.Dispose()
}
$g.Dispose()
$sheet.Save($out, [System.Drawing.Imaging.ImageFormat]::Png)
$sheet.Dispose()
Write-Output "OK"
"""
    path = Path(tempfile.gettempdir()) / "sheet.ps1"
    path.write_text("\ufeff" + script, encoding="utf-8")
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path),
            str(out), str(size)] + files
    result = subprocess.run(args, capture_output=True, timeout=120)
    print(result.stdout.decode("utf-8", "replace").strip())
    if result.stderr:
        print(result.stderr.decode("utf-8", "replace")[:400])


def main() -> int:
    entries = []
    for ico in sorted(ICON_DIR.glob("*.ico")):
        png = extract_largest_png(ico)
        if png:
            entries.append((ico.stem, png))
            print(f"  {ico.name}: 取到 {len(png)} 字节的 PNG")
        else:
            print(f"  {ico.name}: 没找到内嵌 PNG")
    if not entries:
        print("没有可预览的图标")
        return 1
    out = ICON_DIR / "icon-preview.png"
    build_sheet(entries, out)
    print(f"\n预览已生成：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
