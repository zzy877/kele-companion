# Create profile-specific shortcuts; never move or replace existing user shortcuts.
param([string]$Profile = '', [string]$DataHome = '', [switch]$StartMenu, [switch]$NoShortcuts)
$ErrorActionPreference = 'Stop'
$project = $PSScriptRoot
$python = Join-Path $project '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { $python = (Get-Command python.exe -ErrorAction Stop).Source }
$pythonw = Join-Path (Split-Path $python -Parent) 'pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonw)) { $pythonw = $python }
if ($Profile) { $env:KELE_PROFILE = $Profile }
if ($DataHome) { $env:KELE_HOME = $DataHome }

# Read persona.name from the selected config.json through the common resolver.
Push-Location -LiteralPath $project
try {
    $previousEncoding = $env:PYTHONIOENCODING
    $env:PYTHONIOENCODING = 'utf-8'
    $info = & $python -B -X utf8 (Join-Path $project 'tools\profile_info.py')
    if ($LASTEXITCODE -ne 0) { throw 'Could not resolve the selected profile.' }
    $profileInfo = $info | ConvertFrom-Json
} finally {
    $env:PYTHONIOENCODING = $previousEncoding
    Pop-Location
}
if ($NoShortcuts) { Write-Host 'Profile resolved; no shortcuts were changed.'; exit 0 }
$safeName = [regex]::Replace($profileInfo.name, '[<>:"/\\|?*\x00-\x1f]', '_').Trim().TrimEnd('.')
if (-not $safeName) { $safeName = 'Kele' }
$label = $safeName + ' (' + $profileInfo.profile + '-' + $profileInfo.instance.Substring(0,8) + ')'
$scopeArgs = ''
if ($profileInfo.managed) { $scopeArgs = ' --profile "' + $profileInfo.profile + '" --data-home "' + $profileInfo.home + '"' }
$shell = New-Object -ComObject WScript.Shell
$toolbox = Join-Path $profileInfo.data 'desktop-companion\toolbox'
New-Item -ItemType Directory -Path $toolbox -Force | Out-Null
$icon = Join-Path $profileInfo.data 'icons\kola.ico'
function Add-KeleShortcut([string]$Folder, [string]$Name, [string]$Script, [string]$Options = '') {
    $path = Join-Path $Folder ($Name + '.lnk')
    if (Test-Path -LiteralPath $path) { Write-Host "Preserved existing shortcut: $path"; return }
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $pythonw
    $link.Arguments = '"' + (Join-Path $project $Script) + '"' + $scopeArgs + $Options
    $link.WorkingDirectory = $project
    $link.WindowStyle = 7
    if (Test-Path -LiteralPath $icon) { $link.IconLocation = "$icon,0" }
    $link.Description = 'Kele Companion - ' + $profileInfo.profile
    $link.Save()
    Write-Host "Created: $path"
}
$desktop = [Environment]::GetFolderPath('Desktop')
if ($desktop -and (Test-Path -LiteralPath $desktop)) { Add-KeleShortcut $desktop $label 'desktop_companion.py' ' --control-center' }
Add-KeleShortcut $toolbox ($label + ' - Chat') 'start.py'
if ($StartMenu) {
    $programs = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
    if (Test-Path -LiteralPath $programs) { Add-KeleShortcut $programs $label 'desktop_companion.py' ' --control-center' }
}
Write-Host 'Shortcuts are ready. Open the desktop entry to start this profile.'
