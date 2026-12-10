# 01-setup.ps1 - one-time setup inside the NotePilot project folder only.
# Run from the project folder:
#   powershell -ExecutionPolicy Bypass -File scripts\windows\01-setup.ps1
# (-ExecutionPolicy Bypass applies to this one process; no system setting is changed.)
#
# What it does (approved scope, Review 006 / D-32):
#   1. Checks Windows x64 and finds an installed 64-bit Python 3.11, 3.12 or 3.13. It does NOT install Python.
#   2. Creates .venv in the project folder. System-wide Python packages are not touched.
#   3. Installs the hash-pinned packages from requirements\win-py3XX.lock (wheels only) and NotePilot itself.
#   4. Downloads a portable FFmpeg (gyan.dev release essentials, GPLv3) into tools\ffmpeg after SHA-256 check.
#   5. Writes run-logs\<time>-setup.log and run-logs\sysinfo.json.
# It does NOT install CUDA, cuDNN, PyTorch or Ollama, and it does NOT download any model.

. (Join-Path $PSScriptRoot "_env.ps1")
$Log = Join-Path $Logs "$(Stamp)-setup.log"
Start-Transcript -Path $Log | Out-Null
try {
    Write-Host "== NotePilot setup in $Root"
    if (-not [Environment]::Is64BitOperatingSystem) { throw "64-bit Windows is required." }
    Write-Host "OS: $([Environment]::OSVersion.VersionString); PowerShell $($PSVersionTable.PSVersion)"
    if ($Root -match "OneDrive") { Write-Warning "Project folder is inside OneDrive. Models and recordings may sync to the cloud." }

    # 1. Find Python (64-bit 3.12 preferred, then 3.11, then 3.13) via the py launcher.
    $chosen = $null; $tag = $null
    $launcher = Get-Command py -ErrorAction SilentlyContinue
    if ($launcher) {
        Write-Host "Installed Pythons (py -0p):"; & py -0p
        foreach ($v in @("3.12", "3.11", "3.13")) {
            $exe = & py "-$v-64" -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $exe) { $chosen = $exe.Trim(); $tag = $v.Replace(".", ""); break }
        }
    }
    if (-not $chosen) {
        throw "No 64-bit Python 3.11/3.12/3.13 found via the 'py' launcher. Installing Python needs separate approval: python.org Windows installer (64-bit) 3.12 recommended."
    }
    Write-Host "Using Python $tag at $chosen"
    $lock = Join-Path $Root "requirements\win-py$tag.lock"
    if (-not (Test-Path $lock)) { throw "Lock file missing: $lock" }

    # 2. Project virtual environment.
    if (-not (Test-Path $Py)) { & $chosen -m venv $Venv; if ($LASTEXITCODE -ne 0) { throw "venv creation failed" } }

    # 3. Hash-pinned dependencies (wheels only), then NotePilot without re-resolving dependencies.
    & $Py -m pip install --require-hashes --only-binary=:all: -r $lock
    if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed (see log)" }
    # pytest and its Windows-only colorama dependency are in the same hash-pinned lock file.
    & $Py -m pip install --no-deps -e "$Root" ; if ($LASTEXITCODE -ne 0) { throw "NotePilot install failed" }

    # 4. Portable FFmpeg inside the project.
    if (-not $FfmpegExe) {
        New-Item -ItemType Directory -Force -Path $FfmpegDir | Out-Null
        $zip = Join-Path $FfmpegDir "ffmpeg-release-essentials.zip"
        $base = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Write-Host "Downloading FFmpeg from $base"
        Invoke-WebRequest -UseBasicParsing -Uri $base -OutFile $zip
        $expected = ((Invoke-WebRequest -UseBasicParsing -Uri "$base.sha256").Content.Trim() -split "\s+")[0].ToLower()
        $actual = (Get-FileHash -Algorithm SHA256 $zip).Hash.ToLower()
        if ($expected -ne $actual) { Remove-Item $zip; throw "FFmpeg checksum mismatch (expected $expected, got $actual)" }
        Write-Host "FFmpeg SHA-256 verified: $actual"
        Expand-Archive -Path $zip -DestinationPath $FfmpegDir -Force
        Remove-Item $zip
        . (Join-Path $PSScriptRoot "_env.ps1")  # pick up ffmpeg paths
    }
    & $env:NOTEPILOT_FFMPEG -hide_banner -version | Select-Object -First 1

    # 5. Record the environment.
    & $Py -m notepilot.cli sysinfo | Tee-Object -FilePath (Join-Path $Logs "sysinfo.json")
    & $Py -m pip freeze | Out-File -Encoding utf8 (Join-Path $Logs "pip-freeze.txt")
    Write-Host "== Setup finished OK"
}
catch {
    Write-Host "SETUP FAILED: $($_.Exception.Message)"
    exit 1
}
finally {
    Stop-Transcript | Out-Null
}
