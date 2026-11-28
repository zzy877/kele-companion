# 安装统一桌面入口，语音工具集中到可乐工具箱；不会删除旧快捷方式。
param(
    [switch]$StartMenu,
    [switch]$NoShortcuts
)

$ErrorActionPreference = 'Stop'
$project = $PSScriptRoot
$launcher = Join-Path $project '启动-可乐.ps1'
$powershellExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$iconDir = Join-Path $project 'data\icons'

if (-not (Test-Path $launcher)) {
    Write-Error "找不到启动器：$launcher"
    exit 1
}
if (-not (Test-Path $powershellExe)) {
    $powershellExe = 'powershell.exe'
}

# 用她的名字命名（config.json 是 UTF-8，必须显式指定编码读）
$personaName = '可乐'
try {
    $cfgText = Get-Content (Join-Path $project 'config.json') -Raw -Encoding UTF8
    $name = ($cfgText | ConvertFrom-Json).persona.name
    if ($name) { $personaName = $name }
} catch {
    Write-Host "提示：读取 config.json 失败，改用默认名字 $personaName"
}

$shell = New-Object -ComObject WScript.Shell

function New-Shortcut {
    param(
        [string]$Path,
        [string]$Target,
        [string]$WorkDir,
        [string]$Icon,
        [string]$Desc,
        [string]$Arguments = '',
        [int]$WindowStyle = 1
    )
    if ((Split-Path $Path -Parent) -eq (Join-Path $project 'data\desktop-companion\toolbox') -and (Test-Path -LiteralPath $Path)) { return }
    $shortcut = $shell.CreateShortcut($Path)
    $shortcut.TargetPath = $Target
    if ($Arguments) { $shortcut.Arguments = $Arguments }
    $shortcut.WorkingDirectory = $WorkDir
    if ($Icon -and (Test-Path $Icon)) { $shortcut.IconLocation = "$Icon,0" }
    $shortcut.Description = $Desc
    $shortcut.WindowStyle = $WindowStyle
    $shortcut.Save()
}

function Get-IconPath {
    param([string]$Name)
    $path = Join-Path $iconDir $Name
    if (Test-Path $path) { return $path }
    return "$env:SystemRoot\System32\shell32.dll,229"
}

$iconKola = Get-IconPath 'kola.ico'
$iconVoice = Get-IconPath 'voice.ico'
$iconTest = Get-IconPath 'test.ico'
$iconDiag = Get-IconPath 'diag.ico'
$hiddenArgs = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $launcher + '"'

$desktop = [Environment]::GetFolderPath('Desktop')
$toolbox = Join-Path $project 'data\desktop-companion\toolbox'
New-Item -ItemType Directory -Path $toolbox -Force | Out-Null
$created = @()

if (-not $NoShortcuts -and $desktop -and (Test-Path $desktop)) {

    $link = Join-Path $desktop ($personaName + '.lnk')
    New-Shortcut -Path $link -Target $powershellExe -Arguments $hiddenArgs -WorkDir $project `
                 -Icon $iconKola -Desc ("启动" + $personaName + "（本地 AI 伴侣），打开统一控制中心")
    $created += $link

    $link = Join-Path $toolbox ($personaName + '·语音对话.lnk')
    New-Shortcut -Path $link -Target (Join-Path $project '语音对话.cmd') -WorkDir $project `
                 -Icon $iconVoice -Desc ("和" + $personaName + "语音对话：你说话→她听懂→她回答")
    $created += $link

    $link = Join-Path $toolbox ($personaName + '·语音测试.lnk')
    New-Shortcut -Path $link -Target (Join-Path $project '语音测试-纯朗读.cmd') -WorkDir $project `
                 -Icon $iconTest -Desc '只朗读一句话，用来确认声音能否正常播放'
    $created += $link

    $link = Join-Path $toolbox ($personaName + '·诊断.lnk')
    New-Shortcut -Path $link -Target (Join-Path $project '语音诊断.cmd') -WorkDir $project `
                 -Icon $iconDiag -Desc '检查语音合成、语音识别、麦克风与模型连接'
    $created += $link

    $link = Join-Path $toolbox ($personaName + '·换声音.lnk')
    New-Shortcut -Path $link -Target (Join-Path $project 'change-voice.cmd') -WorkDir $project `
                 -Icon $iconVoice -Desc '换音色：自动装 edge-tts、测连通、选音色（含台湾腔）并试听'
    $created += $link

    $link = Join-Path $toolbox ($personaName + '·调声音.lnk')
    New-Shortcut -Path $link -Target (Join-Path $project 'tune-voice.cmd') -WorkDir $project `
                 -Icon $iconTest -Desc '调语速、音色和说话语气，改完自动试听'
    $created += $link

    # 只收纳本项目工具，不删除、不覆盖已有文件。
    foreach ($oldLink in (Get-ChildItem -LiteralPath $desktop -Filter '*.lnk' -ErrorAction SilentlyContinue)) {
        if ($oldLink.FullName -eq (Join-Path $desktop ($personaName + '.lnk'))) { continue }
        $existing = $shell.CreateShortcut($oldLink.FullName)
        $isOurs = ($existing.WorkingDirectory -eq $project) -or
                  ($existing.Arguments -like "*$project*") -or
                  ($existing.TargetPath -like "$project\*")
        if (-not $isOurs) { continue }
        $destination = Join-Path $toolbox $oldLink.Name
        if (Test-Path -LiteralPath $destination) {
            $destination = Join-Path $toolbox ($oldLink.BaseName + '-保留-' + [guid]::NewGuid().ToString('N') + '.lnk')
        }
        Move-Item -LiteralPath $oldLink.FullName -Destination $destination
    }
}

if ($StartMenu) {
    $startDir = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
    if (Test-Path $startDir) {
        $link = Join-Path $startDir ($personaName + '.lnk')
        New-Shortcut -Path $link -Target $powershellExe -Arguments $hiddenArgs -WorkDir $project `
                     -Icon $iconKola -Desc ("启动" + $personaName + "（本地 AI 伴侣）")
        $created += $link
    }
}

# 确保服务已启动（按 launch.json 的端口）
$port = 8721
$configPath = Join-Path $project 'launch.json'
if (Test-Path $configPath) {
    try {
        $cfg = Get-Content $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($cfg.port) { $port = [int]$cfg.port }
    } catch { }
}

$running = $false
try {
    Invoke-RestMethod "http://127.0.0.1:$port/api/health" -TimeoutSec 2 | Out-Null
    $running = $true
} catch { $running = $false }

if (-not $running -and -not $NoShortcuts) {
    Write-Host '正在后台启动服务…'
    Start-Process -FilePath 'powershell.exe' `
        -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $launcher) `
        -WindowStyle Hidden | Out-Null
    for ($i = 0; $i -lt 25; $i++) {
        Start-Sleep -Milliseconds 800
        try {
            Invoke-RestMethod "http://127.0.0.1:$port/api/health" -TimeoutSec 2 | Out-Null
            $running = $true
            break
        } catch { }
    }
}

Write-Host ''
Write-Host '=== 结果 ==='
foreach ($path in $created) { Write-Host "  已创建：$path" }
if ($running) {
    Write-Host "  服务正在运行：http://127.0.0.1:$port/"
} else {
    Write-Host '  服务未启动（双击「启动-显示窗口.cmd」可看到原因）'
}
