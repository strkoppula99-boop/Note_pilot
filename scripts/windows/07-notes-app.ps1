# 07-notes-app.ps1 - start the NotePilot meeting notes app (this PC only).
#   powershell -ExecutionPolicy Bypass -File scripts\windows\07-notes-app.ps1 [-Language en|auto] [-MinFreeRamGb 0.5]
# Watches for calls (any app using the microphone), asks before recording, records you (mic) and
# the other participants (speaker loopback), then transcribes offline and writes notes with the
# local Ollama model. Notes open at http://127.0.0.1:8765/ . Close with the Quit button.
# Needs once: requirements\win-py312-notes.lock installed, Ollama installed, `ollama pull qwen3:1.7b`.
param([string]$Language = "en", [string]$MinFreeRamGb = "0.5")
. (Join-Path $PSScriptRoot "_env.ps1")
Require-Venv
if ($MinFreeRamGb) { $env:NOTEPILOT_MIN_FREE_RAM_GB = $MinFreeRamGb }
$env:NOTEPILOT_MEETINGS_DIR = Join-Path $Root "output\meetings"

# Local AI for notes: start Ollama if it is installed but not running. It listens on 127.0.0.1 only.
$ollama = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
try { Invoke-RestMethod "http://127.0.0.1:11434/api/version" -TimeoutSec 3 | Out-Null }
catch {
    if (Test-Path $ollama) { Start-Process -FilePath $ollama -ArgumentList "serve" -WindowStyle Hidden; Start-Sleep -Seconds 3 }
    else { Write-Warning "Ollama is not installed: transcripts will be saved but notes cannot be written." }
}
Push-Location $Root
try { & $Py -m notepilot.meeting.agent --language $Language }
finally { Pop-Location }
