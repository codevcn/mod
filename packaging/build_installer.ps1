<#
.SYNOPSIS
    Build tron goi bo cai dat Inno Setup cho Mod CLI (PyInstaller --onedir -> ModCLI-Setup-v<version>.exe).
#>

[CmdletBinding()]
param(
    [string]$PythonExe = "python",
    [string]$IsccExe = "",
    [switch]$SkipPyInstaller
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$VersionFile = Join-Path $RepoRoot "src\configs\version.py"
$IssPath = Join-Path $PSScriptRoot "modcli.iss"
$IconScript = Join-Path $PSScriptRoot "generate_icon.py"
$IconPath = Join-Path $PSScriptRoot "assets\modcli.ico"
$InstallerOutDir = Join-Path $RepoRoot "dist\installer"

if (-not (Test-Path $VersionFile)) {
    throw "Khong tim thay file version: $VersionFile"
}
if (-not (Test-Path $IssPath)) {
    throw "Khong tim thay Inno Setup script: $IssPath"
}

$VersionRaw = Get-Content -Path $VersionFile -Raw -Encoding UTF8
if ($VersionRaw -notmatch '__version__\s*=\s*"([^"]+)"') {
    throw "Khong doc duoc __version__ tu $VersionFile"
}
$AppVersion = $Matches[1].Trim()

if (-not (Test-Path $IconPath)) {
    Write-Host "=== [0/3] Generating modcli.ico ===" -ForegroundColor Cyan
    & $PythonExe "$IconScript"
    if ($LASTEXITCODE -ne 0) {
        throw "Khong the tao icon $IconPath"
    }
}

if (-not $SkipPyInstaller) {
    Write-Host "=== [1/3] Running PyInstaller --onedir build ===" -ForegroundColor Cyan
    & powershell -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "build_onedir.ps1") -PythonExe $PythonExe
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller --onedir build that bai"
    }
} else {
    $AppDist = Join-Path $RepoRoot "dist\ModCLI"
    if (-not (Test-Path (Join-Path $AppDist "mod.exe"))) {
        throw "Chua co dist\ModCLI\mod.exe. Hay bo -SkipPyInstaller de build truoc."
    }
}

Write-Host "=== [2/3] Locating Inno Setup Compiler (ISCC.exe) ===" -ForegroundColor Cyan
if (-not $IsccExe) {
    $Candidates = @(
        (Get-Command ISCC.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source),
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
    ) | Where-Object { $_ -and (Test-Path $_) }
    $IsccExe = $Candidates | Select-Object -First 1
}

if (-not $IsccExe -or -not (Test-Path $IsccExe)) {
    throw "Khong tim thay ISCC.exe (Inno Setup 6). Hay cai Inno Setup 6 hoac truyen -IsccExe <path>."
}
Write-Host "  Using ISCC: $IsccExe"

New-Item -ItemType Directory -Force -Path $InstallerOutDir | Out-Null

Write-Host "=== [3/3] Compiling Inno Setup installer (v$AppVersion) ===" -ForegroundColor Cyan
& "$IsccExe" "/DMyAppVersion=$AppVersion" "$IssPath"
if ($LASTEXITCODE -ne 0) {
    throw "ISCC.exe bien dich that bai voi exit code $LASTEXITCODE"
}

$SetupExe = Join-Path $InstallerOutDir "ModCLI-Setup-v$AppVersion.exe"
if (-not (Test-Path $SetupExe)) {
    throw "Khong tim thay file cai dat dau ra: $SetupExe"
}

$FileInfo = Get-Item $SetupExe
$SizeMB = [math]::Round(($FileInfo.Length / 1MB), 2)
$Hash = (Get-FileHash -Path $SetupExe -Algorithm SHA256).Hash

$AppDistDir = Join-Path $RepoRoot "dist\ModCLI"
$PortableZip = Join-Path $InstallerOutDir "ModCLI-Portable-v$AppVersion-win64.zip"
if (Test-Path $PortableZip) {
    Remove-Item -Force $PortableZip
}
Compress-Archive -Path $AppDistDir -DestinationPath $PortableZip -CompressionLevel Optimal
$ZipInfo = Get-Item $PortableZip
$ZipSizeMB = [math]::Round(($ZipInfo.Length / 1MB), 2)
$ZipHash = (Get-FileHash -Path $PortableZip -Algorithm SHA256).Hash

$ChecksumFile = Join-Path $InstallerOutDir "SHA256SUMS.txt"
$ChecksumLines = @(
    "$($Hash.ToLowerInvariant())  $($FileInfo.Name)",
    "$($ZipHash.ToLowerInvariant())  $($ZipInfo.Name)"
)
[System.IO.File]::WriteAllLines($ChecksumFile, $ChecksumLines, [System.Text.UTF8Encoding]::new($false))

Write-Host "Installer build completed successfully:" -ForegroundColor Green
Write-Host "  Installer : $SetupExe ($SizeMB MB)"
Write-Host "  Portable  : $PortableZip ($ZipSizeMB MB)"
Write-Host "  Checksums : $ChecksumFile"
Write-Host "  SHA256(Setup) : $Hash"
