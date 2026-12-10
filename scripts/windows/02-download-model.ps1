# 02-download-model.ps1 - explicit, approved model download (Review 006, D-26).
#   powershell -ExecutionPolicy Bypass -File scripts\windows\02-download-model.ps1 -Size base
# Shows the download plan (repository, exact revision, files, size) and asks you to type YES.
# Only sizes marked approved in src\notepilot\localmodels.py can be downloaded (Base at present).
param([Parameter(Mandatory = $true)][ValidateSet("tiny", "base", "small")][string]$Size)

. (Join-Path $PSScriptRoot "_env.ps1")
Require-Venv
$Log = Join-Path $Logs "$(Stamp)-download-$Size.log"
Start-Transcript -Path $Log | Out-Null
try {
    Remove-Item Env:HF_HUB_OFFLINE -ErrorAction SilentlyContinue   # network needed for this approved download only
    & $Py -m notepilot.cli models download $Size
    if ($LASTEXITCODE -ne 0) { throw "Plan step failed (exit $LASTEXITCODE)" }
    $answer = Read-Host "Type YES to download the files listed above"
    if ($answer -ne "YES") { Write-Host "Cancelled. Nothing downloaded."; exit 0 }
    & $Py -m notepilot.cli models download $Size --yes
    if ($LASTEXITCODE -ne 0) { throw "Download failed (exit $LASTEXITCODE)" }
    $env:HF_HUB_OFFLINE = "1"
    & $Py -m notepilot.cli models verify $Size
    & $Py -m notepilot.cli models list
    Write-Host "== Model $Size installed and verified"
}
catch { Write-Host "DOWNLOAD FAILED: $($_.Exception.Message)"; exit 1 }
finally { Stop-Transcript | Out-Null }
