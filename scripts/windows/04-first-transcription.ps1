# 04-first-transcription.ps1 - first real offline transcription (Review 006 steps 4-6).
#   powershell -ExecutionPolicy Bypass -File scripts\windows\04-first-transcription.ps1 -Audio eval\datasets\pilot\clip.wav -Reference eval\datasets\pilot\clip.txt
# Use a short, non-confidential, authorised recording. Runs fully offline with the Base model.
# Writes the transcript to output\ and the WER to run-logs\.
param(
    [Parameter(Mandatory = $true)][string]$Audio,
    [string]$Reference = "",
    [ValidateSet("tiny", "base", "small")][string]$Model = "base"
)
. (Join-Path $PSScriptRoot "_env.ps1")
Require-Venv
$s = Stamp
$Log = Join-Path $Logs "$s-first-transcription.log"
Start-Transcript -Path $Log | Out-Null
try {
    Push-Location $Root
    & $Py -m notepilot.cli transcribe $Audio --provider local-whisper --model $Model --out (Join-Path $Root "output")
    if ($LASTEXITCODE -ne 0) { throw "Transcription failed (exit $LASTEXITCODE)" }
    $stem = [IO.Path]::GetFileNameWithoutExtension($Audio)
    if ($Reference) {
        & $Py -m notepilot.cli wer --ref $Reference --hyp (Join-Path $Root "output\$stem.transcript.json")
    }
    & $Py -m notepilot.cli ledger --recent 3
    Pop-Location
}
catch { Write-Host "FAILED: $($_.Exception.Message)"; exit 1 }
finally { Stop-Transcript | Out-Null }
