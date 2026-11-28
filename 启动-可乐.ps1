# 可乐：启动后台常驻与桌面形象，再打开统一控制中心。数据完整保留。
$ErrorActionPreference = 'Stop'
$project = $PSScriptRoot
$pythonw = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonw)) {
    $command = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    if ($command) { $pythonw = $command.Source } else { throw '没有找到 Python，请查看可乐的使用说明。' }
}
$entry = Join-Path $project 'desktop_companion.py'
Start-Process -FilePath $pythonw -ArgumentList @(('"' + $entry + '"'), '--control-center') -WorkingDirectory $project -WindowStyle Hidden | Out-Null
