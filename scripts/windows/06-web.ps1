# 06-web.ps1 - start the NotePilot local web page (this PC only, offline providers only).
#   powershell -ExecutionPolicy Bypass -File scripts\windows\06-web.ps1 [-Port 8765] [-MinFreeRamGb 0.5] [-NoBrowser]
# Opens http://127.0.0.1:<port>/ . Stop with Ctrl+C.
param([int]$Port = 8765, [string]$MinFreeRamGb = "", [switch]$NoBrowser)
. (Join-Path $PSScriptRoot "_env.ps1")
Require-Venv
if ($MinFreeRamGb) { $env:NOTEPILOT_MIN_FREE_RAM_GB = $MinFreeRamGb }  # lower the free-RAM pre-check (Base peaks near 0.32 GB)
Push-Location $Root
try {
    $argsList = @("-m", "notepilot.web", "--port", "$Port")
    if ($NoBrowser) { $argsList += "--no-browser" }
    & $Py @argsList
}
finally { Pop-Location }
