# Verify a signed folder package after extraction, independently of its metadata.
[CmdletBinding()]
param(
    [string]$ReleaseFolder = 'release-signed',
    [string]$SignToolPath = ''
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Windows signature verification must run on Windows.' }
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$release = [IO.Path]::GetFullPath((Join-Path $root $ReleaseFolder))
$exe = Join-Path $release 'ICOM_CW_AutoContest\ICOM_CW_AutoContest.exe'
$metadataPath = Join-Path $release 'build-info.json'
$shaPath = Join-Path $release 'SHA256SUMS.txt'
foreach ($path in @($exe, $metadataPath, $shaPath)) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing signed release file: $path" }
}
$info = Get-Content -LiteralPath $metadataPath -Raw | ConvertFrom-Json
if ($info.code_signed -ne $true -or $info.timestamped -ne $true) { throw 'Metadata does not mark this package signed/timestamped.' }
$sig = Get-AuthenticodeSignature -LiteralPath $exe
if ($sig.Status -ne 'Valid' -or $null -eq $sig.SignerCertificate -or $null -eq $sig.TimeStamperCertificate) {
    throw 'A valid timestamped Authenticode signature was not found.'
}
if ($sig.SignerCertificate.Thumbprint -ne $info.certificate_thumbprint) { throw 'Signer thumbprint differs from metadata.' }
$folder = Join-Path $release 'ICOM_CW_AutoContest'
$expected = @{}
foreach ($line in Get-Content -LiteralPath $shaPath) {
    if ([string]::IsNullOrWhiteSpace($line)) { continue }
    if ($line -notmatch '^([a-fA-F0-9]{64})  (.+)$') { throw "Invalid SHA256SUMS line: $line" }
    $hash = $Matches[1].ToUpperInvariant()
    $relative = $Matches[2]
    if ([IO.Path]::IsPathRooted($relative) -or $relative -match '(^|/)\.\.(/|$)') { throw 'Unsafe file path in manifest.' }
    $expected[$relative] = $hash
}
$all = @(Get-ChildItem -LiteralPath $folder -Recurse -File)
if ($expected.Count -ne $all.Count) { throw 'Manifest file count differs from package content.' }
foreach ($file in $all) {
    $relative = $file.FullName.Substring($folder.Length + 1).Replace('\', '/')
    if (-not $expected.ContainsKey($relative)) { throw "Unsigned manifest entry for file: $relative" }
    $hash = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToUpperInvariant()
    if ($hash -ne $expected[$relative]) { throw "SHA256 mismatch: $relative" }
}
$exeHash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
if ($info.sha256_exe -ne $exeHash) { throw 'EXE hash does not match build-info.' }
Write-Host "VALID signed release: $($info.signer) / $($all.Count) files / SHA-256 OK"
