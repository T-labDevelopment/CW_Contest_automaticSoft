# Alternative Windows pilot: run directly from checked-out Python source.
# Requires locally installed official Python 3.13 x64 and internet for initial pip install.
param([switch]$Reinstall, [switch]$IC705Pilot)
$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $project
$venv = Join-Path $project '.venv-pilot'
$python = Join-Path $venv 'Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) {
    py -3.13 -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.13 x64 is required. Install it from python.org.' }
    $Reinstall = $true
}
if ($Reinstall) {
    & $python -m pip install --disable-pip-version-check 'setuptools==81.0.0'
    if ($LASTEXITCODE -ne 0) { throw 'setuptools installation failed' }
    & $python -m pip install --no-build-isolation -e '.[radio,audio]'
    if ($LASTEXITCODE -ne 0) { throw 'App dependency installation failed' }
}
$env:PYTHONPATH = Join-Path $project 'src'
if ($IC705Pilot) {
    & $python scripts/run_desktop.py --ic705-receive
} else {
    & $python scripts/run_desktop.py
}
if ($LASTEXITCODE -ne 0) { throw "GUI exited with error code $LASTEXITCODE" }
