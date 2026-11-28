# Stop only the selected local profile. Personal data is never cleared.
param([string]$Profile = "")
$ErrorActionPreference = 'Stop'
$project = $PSScriptRoot
$python = Join-Path $project '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { $python = (Get-Command python.exe -ErrorAction Stop).Source }
$arguments = @((Join-Path $project 'stop.py'))
if ($Profile) { $arguments += @('--profile', $Profile) }
& $python @arguments
