# 05-benchmark.ps1 - benchmark installed local models on the authorised dataset (Review 006 steps 7-9).
#   powershell -ExecutionPolicy Bypass -File scripts\windows\05-benchmark.ps1 -Manifest eval\datasets\pilot\manifest.json -Models base
#   ... -Models base,small            (after Small is approved and downloaded)
#   ... -Models base -Variant opus    (ISS-010 accuracy comparison: wav | flac | opus)
# Close other heavy applications first; free RAM at start is recorded in the report.
param(
    [Parameter(Mandatory = $true)][string]$Manifest,
    [string[]]$Models = @("base"),
    [ValidateSet("wav", "flac", "opus")][string]$Variant = "wav",
    [int]$Threads = 0
)
. (Join-Path $PSScriptRoot "_env.ps1")
Require-Venv
$Log = Join-Path $Logs "$(Stamp)-benchmark.log"
Start-Transcript -Path $Log | Out-Null
try {
    Push-Location $Root
    $argsList = @("-m", "notepilot.cli", "benchmark", "--manifest", $Manifest, "--variant", $Variant,
                  "--out", (Join-Path $Root "eval\results"))
    foreach ($m in $Models) { $argsList += @("--model", $m) }
    if ($Threads -gt 0) { $argsList += @("--threads", "$Threads") }
    & $Py @argsList
    if ($LASTEXITCODE -ne 0) { throw "Benchmark failed (exit $LASTEXITCODE)" }
    Pop-Location
}
catch { Write-Host "FAILED: $($_.Exception.Message)"; exit 1 }
finally { Stop-Transcript | Out-Null }
