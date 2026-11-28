# Launch the selected local companion without changing any existing profile.
param([string]$Profile = '', [string]$DataHome = '')
$ErrorActionPreference = 'Stop'
$project = $PSScriptRoot
$pythonw = Join-Path $project '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonw)) { $pythonw = (Get-Command pythonw.exe -ErrorAction Stop).Source }
$arguments = @(('"' + (Join-Path $project 'desktop_companion.py') + '"'), '--control-center')
if ($Profile) { $arguments += @('--profile', ('"' + $Profile + '"')) }
if ($DataHome) { $arguments += @('--data-home', ('"' + $DataHome + '"')) }
Start-Process -FilePath $pythonw -ArgumentList $arguments -WorkingDirectory $project -WindowStyle Hidden | Out-Null
