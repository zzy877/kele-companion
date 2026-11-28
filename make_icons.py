"""用 Windows 自带绘图能力生成 .ico 图标（不需要 Pillow、不需要联网）。

生成四个图标：
    data/icons/kola.ico        可乐（主程序）
    data/icons/voice.ico       语音对话
    data/icons/test.ico        语音测试/朗读
    data/icons/diag.ico        诊断工具
"""

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
from app.runtime_paths import PATHS
OUT = PATHS.data / "icons"

# 用 PowerShell + System.Drawing 画图并保存为多尺寸 .ico
SCRIPT = r"""
Add-Type -AssemblyName System.Drawing

$outDir = $args[0]
New-Item -ItemType Directory -Force -Path $outDir | Out-Null

function New-RoundIcon {
    param(
        [string]$Path,
        [string]$Glyph,          # 显示的字（一个汉字或符号）
        [string]$ColorTop,       # 渐变起始色 #RRGGBB
        [string]$ColorBottom,    # 渐变结束色
        [string]$FontName = 'Microsoft YaHei'
    )

    $sizes = @(256, 128, 64, 48, 32, 16)
    $images = @()

    foreach ($size in $sizes) {
        $bmp = New-Object System.Drawing.Bitmap($size, $size)
        $g = [System.Drawing.Graphics]::FromImage($bmp)
        $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
        $g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit
        $g.Clear([System.Drawing.Color]::Transparent)

        # 圆形渐变底
        $rect = New-Object System.Drawing.Rectangle(0, 0, $size, $size)
        $brush = New-Object System.Drawing.Drawing2D.LinearGradientBrush(
            $rect,
            [System.Drawing.ColorTranslator]::FromHtml($ColorTop),
            [System.Drawing.ColorTranslator]::FromHtml($ColorBottom),
            [System.Drawing.Drawing2D.LinearGradientMode]::ForwardDiagonal
        )
        $g.FillEllipse($brush, 0, 0, ($size - 1), ($size - 1))
        $brush.Dispose()

        # 中间的字
        $fontSize = [Math]::Max(7, [int]($size * 0.52))
        $font = New-Object System.Drawing.Font($FontName, $fontSize, [System.Drawing.FontStyle]::Bold, [System.Drawing.GraphicsUnit]::Pixel)
        $fmt = New-Object System.Drawing.StringFormat
        $fmt.Alignment = [System.Drawing.StringAlignment]::Center
        $fmt.LineAlignment = [System.Drawing.StringAlignment]::Center
        $textRect = New-Object System.Drawing.RectangleF(0, 0, $size, $size)
        $g.DrawString($Glyph, $font, [System.Drawing.Brushes]::White, $textRect, $fmt)
        $font.Dispose()
        $g.Dispose()
        $images += $bmp
    }

    # 手工拼 ICO：ICONDIR + ICONDIRENTRY[] + PNG 数据（Vista 以后支持 PNG 压缩的 ICO）
    $pngBytes = @()
    foreach ($img in $images) {
        $ms = New-Object System.IO.MemoryStream
        $img.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
        $pngBytes += ,$ms.ToArray()
        $ms.Dispose()
        $img.Dispose()
    }

    $fs = [System.IO.File]::Create($Path)
    $bw = New-Object System.IO.BinaryWriter($fs)
    $bw.Write([UInt16]0)                 # reserved
    $bw.Write([UInt16]1)                 # type = icon
    $bw.Write([UInt16]$sizes.Count)      # count
    $offset = 6 + 16 * $sizes.Count
    for ($i = 0; $i -lt $sizes.Count; $i++) {
        $s = $sizes[$i]
        $bw.Write([Byte]$(if ($s -ge 256) { 0 } else { $s }))   # width
        $bw.Write([Byte]$(if ($s -ge 256) { 0 } else { $s }))   # height
        $bw.Write([Byte]0)               # palette
        $bw.Write([Byte]0)               # reserved
        $bw.Write([UInt16]1)             # planes
        $bw.Write([UInt16]32)            # bpp
        $bw.Write([UInt32]$pngBytes[$i].Length)
        $bw.Write([UInt32]$offset)
        $offset += $pngBytes[$i].Length
    }
    foreach ($data in $pngBytes) { $bw.Write($data) }
    $bw.Close()
    $fs.Close()
    Write-Output "OK|$Path"
}

New-RoundIcon -Path (Join-Path $outDir 'kola.ico')  -Glyph ([char]0x53EF) -ColorTop '#FF7AB6' -ColorBottom '#8B7BFF'
New-RoundIcon -Path (Join-Path $outDir 'voice.ico') -Glyph ([char]0x58F0) -ColorTop '#6EC5FF' -ColorBottom '#2C7BE5'
New-RoundIcon -Path (Join-Path $outDir 'test.ico')  -Glyph ([char]0x542C) -ColorTop '#7CE0B0' -ColorBottom '#22A06B'
New-RoundIcon -Path (Join-Path $outDir 'diag.ico')  -Glyph ([char]0x8BCA) -ColorTop '#FFC46B' -ColorBottom '#E8892B'
"""


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.gettempdir()) / "make_icons.ps1"
    path.write_text("\ufeff" + SCRIPT, encoding="utf-8")
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path), str(OUT)],
            capture_output=True, timeout=180,
        )
        out = result.stdout.decode("utf-8", "replace") if result.stdout else ""
        err = result.stderr.decode("utf-8", "replace") if result.stderr else ""
        print(out.strip() or err.strip()[:800])
        made = [l.split("|", 1)[1] for l in out.splitlines() if l.startswith("OK|")]
        print(f"\n生成 {len(made)} 个图标：")
        for item in made:
            p = Path(item)
            print(f"  {p.name}  {p.stat().st_size if p.exists() else 0} 字节")
        return 0 if made else 1
    finally:
        try:
            path.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
