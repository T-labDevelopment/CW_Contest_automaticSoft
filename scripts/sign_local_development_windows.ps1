# Local development ONLY. Not a publicly trusted publisher certificate.
# Does NOT import into Trusted Root / Trusted Publishers and does not bypass AV.
[CmdletBinding()]
param(
    [string]$SourceFolder = 'dist\ICOM_CW_AutoContest',
    [string]$Destination = 'release-local-test',
    [string]$Subject = 'CN=CW AutoContest Local Development',
    [string]$SignToolPath = ''
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'This script requires Windows.' }
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$source = [IO.Path]::GetFullPath((Join-Path $root $SourceFolder))
$dest = [IO.Path]::GetFullPath((Join-Path $root $Destination))
$sourceExe = Join-Path $source 'ICOM_CW_AutoContest.exe'
if (!(Test-Path -LiteralPath $sourceExe -PathType Leaf)) { throw 'Build the onedir EXE first.' }
if (Test-Path -LiteralPath $dest) { throw 'Destination already exists; choose another path to avoid mixed builds.' }

# Local-user personal store only. No root trust, no system policy modification.
$now = Get-Date
$certs = @(Get-ChildItem Cert:\CurrentUser\My | Where-Object {
    $_.Subject -eq $Subject -and $_.HasPrivateKey -and $_.NotAfter -gt $now -and
    @($_.EnhancedKeyUsageList | ForEach-Object { $_.ObjectId.Value }) -contains '1.3.6.1.5.5.7.3.3'
})
if ($certs.Count -eq 0) {
    $cert = New-SelfSignedCertificate -Type CodeSigningCert -Subject $Subject `
        -CertStoreLocation 'Cert:\CurrentUser\My' -KeyAlgorithm RSA -KeyLength 3072 `
        -HashAlgorithm SHA256 -NotAfter $now.AddYears(1)
} else {
    $cert = $certs | Sort-Object NotAfter -Descending | Select-Object -First 1
}

if ($SignToolPath) {
    $signtool = (Resolve-Path -LiteralPath $SignToolPath).Path
} else {
    $found = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if ($found) { $signtool = $found.Source }
    else {
        $kits = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\bin'
        if (!(Test-Path -LiteralPath $kits)) { throw 'Windows SDK SignTool not installed (free Windows SDK). Certificate remains in CurrentUser\\My.' }
        $exe = @(Get-ChildItem -LiteralPath $kits -Directory |
            Where-Object { $_.Name -match '^\d+\.\d+\.\d+\.\d+$' } |
            Sort-Object { [version]$_.Name } -Descending |
            ForEach-Object { Join-Path $_.FullName 'x64\signtool.exe' } |
            Where-Object { Test-Path -LiteralPath $_ })
        if ($exe.Count -eq 0) { throw 'Windows SDK x64 SignTool not found.' }
        $signtool = $exe[0]
    }
}

New-Item -ItemType Directory -Path $dest | Out-Null
$staging = Join-Path $dest 'ICOM_CW_AutoContest'
Copy-Item -LiteralPath $source -Destination $staging -Recurse
$target = Join-Path $staging 'ICOM_CW_AutoContest.exe'
& $signtool sign /s My /sha1 $cert.Thumbprint /fd SHA256 $target
if ($LASTEXITCODE -ne 0) { throw 'Local Authenticode signing failed.' }
$sig = Get-AuthenticodeSignature -LiteralPath $target
if ($null -eq $sig.SignerCertificate -or $sig.SignerCertificate.Thumbprint -ne $cert.Thumbprint) {
    throw 'No matching Authenticode signer found. Reject output.'
}
$manifest = @(Get-ChildItem -LiteralPath $staging -Recurse -File | Sort-Object FullName | ForEach-Object {
    $relative = $_.FullName.Substring($staging.Length + 1).Replace('\','/')
    '{0}  {1}' -f (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant(), $relative
})
$manifest | Set-Content -Encoding UTF8 (Join-Path $dest 'SHA256SUMS.txt')
[ordered]@{
    code_signed = $true
    publicly_trusted = $false
    self_signed = $true
    signer = $cert.Subject
    thumbprint = $cert.Thumbprint
    authenticode_status = [string]$sig.Status
    timestamped = $false
    apex_one_validation = 'NOT TESTED; no antivirus exclusions or bypass configured'
} | ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $dest 'build-info.json')
Write-Host "LOCAL DEV SIGNED: $target"
Write-Host "Status: $($sig.Status) (NotTrusted/UnknownError is expected without local trust setup)."
Write-Host 'This is NOT public trusted signing and does NOT remove antivirus warnings.'
