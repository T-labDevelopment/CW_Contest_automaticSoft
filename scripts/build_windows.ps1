# Windows x64 portable folder build. RF transmission remains disabled.
# Non-self-extracting distribution: the EXE and its dependencies remain separate files.
$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $project

py -3.13 -m venv .venv-build
if ($LASTEXITCODE -ne 0) { throw 'Python 3.13 x64 is required for the build' }
$python = Join-Path $project '.venv-build\Scripts\python.exe'
& $python -m pip install --disable-pip-version-check 'pyinstaller==6.22.3' 'setuptools==81.0.0'
if ($LASTEXITCODE -ne 0) { throw 'Build dependency installation failed' }
& $python -m pip install --no-build-isolation -e '.[radio,audio]'
if ($LASTEXITCODE -ne 0) { throw 'Application dependency installation failed' }

# Deliberately do not use --onefile, UPX, hidden extraction or executable packing.
& $python -m PyInstaller --noconfirm --clean --onedir --noupx --windowed `
  --name ICOM_CW_AutoContest --paths src `
  --collect-all sounddevice --hidden-import serial.tools.list_ports `
  --add-data "scripts/deepcw_stream_worker.py;scripts" `
  scripts/run_desktop.py
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller folder build failed' }

$folder = Join-Path $project 'dist\ICOM_CW_AutoContest'
$exe = Join-Path $folder 'ICOM_CW_AutoContest.exe'
if (!(Test-Path -LiteralPath $exe)) { throw 'Portable executable not found' }
Write-Host "Built portable folder: $folder"
Write-Host 'Copy the COMPLETE folder; do not copy the EXE alone.'
Write-Host 'No automatic RF transmission. Apex One compatibility is NOT verified on this build PC.'
