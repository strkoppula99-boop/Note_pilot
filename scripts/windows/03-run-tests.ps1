# 03-run-tests.ps1 - full automated test suite on Windows (ISS-001), then the ISS-010 timeline check.
#   powershell -ExecutionPolicy Bypass -File scripts\windows\03-run-tests.ps1
# Writes run-logs\<time>-tests.log and run-logs\<time>-junit.xml; integrity report to eval\results.
# The tests block network access and need no model download.
. (Join-Path $PSScriptRoot "_env.ps1")
Require-Venv
$s = Stamp
$Log = Join-Path $Logs "$s-tests.log"
Start-Transcript -Path $Log | Out-Null
try {
    Push-Location $Root
    & $Py -m pytest -v -o addopts="" -p no:cacheprovider --junitxml (Join-Path $Logs "$s-junit.xml")
    $code = $LASTEXITCODE
    Write-Host "pytest exit code: $code"
    & $Py -m notepilot.cli integrity --out (Join-Path $Root "eval\results")
    Write-Host "integrity exit code: $LASTEXITCODE"
    Pop-Location
    exit $code
}
finally { Stop-Transcript | Out-Null }
