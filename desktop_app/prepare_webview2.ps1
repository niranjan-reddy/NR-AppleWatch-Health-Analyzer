$ErrorActionPreference = "Stop"
$PayloadDir = Join-Path $PSScriptRoot "installer\payload"
$Installer = Join-Path $PayloadDir "MicrosoftEdgeWebView2RuntimeInstallerX64.exe"
New-Item -ItemType Directory -Force -Path $PayloadDir | Out-Null
Invoke-WebRequest `
    -Uri "https://go.microsoft.com/fwlink/p/?LinkId=2124701" `
    -OutFile $Installer
$RuntimeFile = Get-Item $Installer
$RuntimeSignature = Get-AuthenticodeSignature $Installer
if ($RuntimeFile.Length -lt 100MB -or $RuntimeSignature.Status -ne "Valid" -or
    $RuntimeSignature.SignerCertificate.Subject -notmatch "Microsoft Corporation") {
    throw "The downloaded WebView2 payload did not verify as Microsoft's signed standalone x64 installer."
}
Write-Host "Downloaded the official Microsoft WebView2 Evergreen Standalone x64 installer."
