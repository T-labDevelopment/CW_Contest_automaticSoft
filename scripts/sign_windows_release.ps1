# Sign a previously tested PyInstaller onedir release with a trusted Authenticode
# code-signing certificate in the local Windows certificate store.
# The original build remains untouched. No private key is ever exported.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$CertificateThumbprint,
    [ValidateSet('CurrentUser', 'LocalMachine')][string]$StoreLocation = 'CurrentUser',
    [string]$SourceFolder = 'dist\ICOM_CW_AutoContest',
    [string]$Destination = 'release-signed',
    [string]$TimestampUrl = 'http://timestamp.digicert.com',
    [string]$SignToolPath = ''
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if ($env:OS -ne 'Windows_NT') { throw 'Authenticode release signing requires Windows.' }
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$thumbprint = ($CertificateThumbprint -replace '[\s:]', '').ToUpperInvariant()
if ($thumbprint -notmatch '^[0-9A-F]{40}$') { throw 'Expected a 40-character SHA-1 certificate thumbprint.' }

$certPath = "Cert:\$StoreLocation\My\$thumbprint"
$cert = Get-Item -LiteralPath $certPath -ErrorAction Stop
if (-not $cert.HasPrivateKey) { throw 'Certificate private key is unavailable (hardware token/HSM may not be connected).' }
if ($cert.Subject -eq $cert.Issuer) { throw 'Self-signed certificate is not accepted for a public Windows release.' }
$now = Get-Date
if ($cert.NotBefore -gt $now -or $cert.NotAfter -le $now) { throw 'Code-signing certificate is not currently valid.' }
$eku = @($cert.EnhancedKeyUsageList | ForEach-Object { $_.ObjectId.Value })
if ($eku -notcontains '1.3.6.1.5.5.7.3.3') { throw 'Certificate does not explicitly permit Code Signing EKU.' }

if ($SignToolPath) {
    $signTool = (Resolve-Path -LiteralPath $SignToolPath).Path
} else {
    $cmd = Get-Command 'signtool.exe' -ErrorAction SilentlyContinue
    if ($cmd) {
        $signTool = $cmd.Source
    } else {
        $kits = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\bin'
        if (-not (Test-Path -LiteralPath $kits)) { throw 'Windows SDK SignTool is missing.' }
        $found = @(Get-ChildItem -LiteralPath $kits -Directory | Where-Object { $_.Name -match '^\d+\.\d+\.\d+\.\d+$' } |
            Sort-Object { [version]$_.Name } -Descending |
            ForEach-Object { Join-Path $_.FullName 'x64\signtool.exe' } |
            Where-Object { Test-Path -LiteralPath $_ })
        if ($found.Count -eq 0) { throw 'Windows SDK x64 SignTool is missing.' }
        $signTool = $found[0]
    }
}

$source = [IO.Path]::GetFullPath((Join-Path $root $SourceFolder))
$sourceExe = Join-Path $source 'ICOM_CW_AutoContest.exe'
if (-not (Test-Path -LiteralPath $sourceExe -PathType Leaf)) { throw 'Missing built EXE; build and test the onedir folder first.' }
$dest = [IO.Path]::GetFullPath((Join-Path $root $Destination))
if (Test-Path -LiteralPath $dest) { throw 'Destination already exists. Select a fresh directory to avoid stale release artifacts.' }
New-Item -Path $dest -ItemType Directory -Force | Out-Null
$staging = Join-Path $dest 'ICOM_CW_AutoContest'
New-Item -Path $staging -ItemType Directory | Out-Null
Get-ChildItem -LiteralPath $source -Force | Copy-Item -Destination $staging -Recurse -Force
$exe = Join-Path $staging 'ICOM_CW_AutoContest.exe'

# /sha1 selects the certificate. /sm selects LocalMachine, if requested.
$signArgs = @('sign', '/v', '/s', 'My', '/sha1', $thumbprint, '/fd', 'SHA256', '/tr', $TimestampUrl, '/td', 'SHA256')
if ($StoreLocation -eq 'LocalMachine') { $signArgs += '/sm' }
$signArgs += $exe
& $signTool @signArgs
if ($LASTEXITCODE -ne 0) { throw "Authenticode SignTool signing failed (exit $LASTEXITCODE)." }

& $signTool 'verify' '/pa' '/all' '/v' $exe
if ($LASTEXITCODE -ne 0) { throw "Signed EXE verification failed (exit $LASTEXITCODE)." }
$signature = Get-AuthenticodeSignature -LiteralPath $exe
if ($signature.Status -ne 'Valid') { throw "Signature status is not valid: $($signature.Status)." }
if ($null -eq $signature.SignerCertificate -or $signature.SignerCertificate.Thumbprint -ne $thumbprint) {
    throw 'EXE signer does not match the requested certificate thumbprint.'
}
if ($null -eq $signature.TimeStamperCertificate) { throw 'RFC3161 timestamp was not found; refuse to package as signed.' }

# Compute hashes only AFTER signing, because Authenticode changes the EXE bytes.
$files = @(Get-ChildItem -LiteralPath $staging -File -Recurse | Sort-Object FullName)
$shaLines = foreach ($file in $files) {
    $relative = $file.FullName.Substring($staging.Length + 1).Replace('\', '/')
    '{0}  {1}' -f (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant(), $relative
}
$shaLines | Set-Content -LiteralPath (Join-Path $dest 'SHA256SUMS.txt') -Encoding UTF8
$pyproject = Get-Content -LiteralPath (Join-Path $root 'pyproject.toml') -Raw
$version = if ($pyproject -match '(?m)^version\s*=\s*"([^"]+)"') { $Matches[1] } else { 'unknown' }
$metadata = [ordered]@{
    version = $version
    build_type = 'PyInstaller onedir; noupx; windowed; Authenticode'
    code_signed = $true
    timestamped = $true
    signer = $signature.SignerCertificate.Subject
    certificate_thumbprint = $thumbprint
    sha256_exe = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
    automatic_rf_transmission = $false
    apex_one_validation = 'NOT tested; valid signing does not guarantee detection-free behavior'
}
$metadata | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $dest 'build-info.json') -Encoding UTF8
$archive = Join-Path $dest "ICOM_CW_AutoContest_v${version}_Windows_x64_SIGNED.zip"
Compress-Archive -Path $staging -DestinationPath $archive -CompressionLevel Optimal
Write-Host "Authenticode SIGNED and VERIFIED: $exe"
Write-Host "Signed package: $archive"
Write-Host "Signer: $($signature.SignerCertificate.Subject)"
