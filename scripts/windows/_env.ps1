# Shared settings for NotePilot Windows scripts. Dot-sourced by the other scripts.
# Everything stays inside the project folder (SEC-13): venv, models, data, tools, logs.
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Venv = Join-Path $Root ".venv"
$Py = Join-Path $Venv "Scripts\python.exe"
$Logs = Join-Path $Root "run-logs"
New-Item -ItemType Directory -Force -Path $Logs | Out-Null

$FfmpegDir = Join-Path $Root "tools\ffmpeg"
$FfmpegExe = Get-ChildItem -Path $FfmpegDir -Recurse -Filter "ffmpeg.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
$FfprobeExe = Get-ChildItem -Path $FfmpegDir -Recurse -Filter "ffprobe.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
if ($FfmpegExe) { $env:NOTEPILOT_FFMPEG = $FfmpegExe.FullName }
if ($FfprobeExe) { $env:NOTEPILOT_FFPROBE = $FfprobeExe.FullName }
if ($FfmpegExe) { $env:PATH = "$($FfmpegExe.DirectoryName);$env:PATH" }  # tests call ffmpeg by name

$env:NOTEPILOT_DATA_DIR = Join-Path $Root "data"
$env:NOTEPILOT_MODELS_DIR = Join-Path $Root "models"
$env:HF_HUB_OFFLINE = "1"            # only 02-download-model.ps1 lifts this, for the approved download
$env:HF_HUB_DISABLE_TELEMETRY = "1"
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"

function Stamp { (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ") }
function Require-Venv {
    if (-not (Test-Path $Py)) { throw "Virtual environment not found. Run scripts\windows\01-setup.ps1 first." }
}
