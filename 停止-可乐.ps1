# 退出桌面常驻和本项目后台；不会清理聊天、记忆、日记或作品。
$ErrorActionPreference = 'Stop'
$project = $PSScriptRoot
$python = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
if (-not (Test-Path -LiteralPath $python)) { $python = (Get-Command python.exe -ErrorAction Stop).Source }
& $python (Join-Path $project 'desktop_companion.py') --stop
$port = 8722
try { $port = [int](Get-Content -LiteralPath (Join-Path $project 'launch.json') -Raw -Encoding UTF8 | ConvertFrom-Json).port } catch { }
$address = 'http://127.0.0.1:' + $port
# 先退出守护，再停止服务；只请求本地可乐的管理接口。
for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Milliseconds 500
    $status = $null
    try { $status = Get-Content -LiteralPath (Join-Path $project 'data\desktop-companion\status.json') -Raw -Encoding UTF8 | ConvertFrom-Json } catch { }
    if (-not $status -or -not $status.running) { break }
}
try {
    $health = Invoke-RestMethod ($address + '/api/health') -TimeoutSec 3
    if ($health.ok -and $health.managed) {
        Invoke-RestMethod ($address + '/api/shutdown') -Method Post -Body '{}' -ContentType 'application/json' -TimeoutSec 5 | Out-Null
    }
} catch { }
Write-Host '已请求退出可乐，聊天和记忆保留。下次可从原快捷方式打开。'
