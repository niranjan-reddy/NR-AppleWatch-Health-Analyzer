$ErrorActionPreference = "Stop"
$PayloadDir = Join-Path $PSScriptRoot "installer\payload"
$WebViewInstaller = Join-Path $PayloadDir "MicrosoftEdgeWebView2RuntimeInstallerX64.exe"
$InnoCandidates = @(
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
    (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"),
    (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe")
)
$InnoCompiler = $InnoCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
$BuildDir = Join-Path $PSScriptRoot "build\pyinstaller"
$DistDir = Join-Path $PSScriptRoot "dist"

if (-not [Environment]::Is64BitOperatingSystem) {
    throw "The offline installer currently targets 64-bit Windows."
}
if (-not (Test-Path $WebViewInstaller)) {
    throw "Missing $WebViewInstaller. Run .\prepare_webview2.ps1 while online to include the official offline WebView2 runtime."
}
$RuntimeFile = Get-Item $WebViewInstaller
$RuntimeSignature = Get-AuthenticodeSignature $WebViewInstaller
if ($RuntimeFile.Length -lt 100MB -or $RuntimeSignature.Status -ne "Valid" -or
    $RuntimeSignature.SignerCertificate.Subject -notmatch "Microsoft Corporation") {
    throw "The WebView2 payload must be Microsoft's signed Evergreen Standalone x64 installer, not the small online bootstrapper."
}
if (-not (Test-Path $InnoCompiler)) {
    throw "Install Inno Setup 6 to compile the offline installer."
}

Push-Location $PSScriptRoot
try {
    python -m pip install --upgrade -r requirements-build.txt
    if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }

    python -m PyInstaller --noconfirm --clean --onedir `
        --name AppleHealthAnalyzer `
        --add-data "healthdesk\ui;healthdesk\ui" `
        --collect-all webview `
        --collect-all matplotlib `
        --collect-all reportlab `
        --collect-all pythonnet `
        --collect-all clr_loader `
        --hidden-import webview.platforms.edgechromium `
        --hidden-import webview.platforms.winforms `
        --distpath $DistDir `
        --workpath $BuildDir `
        run_app.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }

    python -m PyInstaller --noconfirm --clean --onefile --windowed `
        --name AppleHealthVersionManager `
        --distpath (Join-Path $DistDir "AppleHealthAnalyzer") `
        --workpath (Join-Path $BuildDir "version-manager") `
        run_version_manager.py
    if ($LASTEXITCODE -ne 0) { throw "Version manager build failed." }

    & $InnoCompiler (Join-Path $PSScriptRoot "installer\AppleHealthAnalyzer.iss")
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed." }
    Write-Host "Offline installer created in $DistDir\installer"
}
finally {
    Pop-Location
}
