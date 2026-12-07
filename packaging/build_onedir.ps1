<#
.SYNOPSIS
    Build ban production PyInstaller --onedir cho Mod CLI ngay trong repo (dist\ModCLI).
#>

[CmdletBinding()]
param(
    [string]$PythonExe = "python",
    [switch]$SkipClean
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$SpecPath = Join-Path $PSScriptRoot "modcli.spec"
$WorkPath = Join-Path $RepoRoot "build\pyinstaller"
$DistRoot = Join-Path $RepoRoot "dist"
$AppDist = Join-Path $DistRoot "ModCLI"

if (-not (Test-Path $SpecPath)) {
    throw "Khong tim thay PyInstaller spec: $SpecPath"
}

if (-not $SkipClean) {
    if (Test-Path $WorkPath) {
        Remove-Item -Recurse -Force $WorkPath
    }
    if (Test-Path $AppDist) {
        Remove-Item -Recurse -Force $AppDist
    }
}

New-Item -ItemType Directory -Force -Path $WorkPath | Out-Null
New-Item -ItemType Directory -Force -Path $DistRoot | Out-Null

Write-Host "=== [1/4] Building PyInstaller --onedir (mod.exe + modw.exe) ===" -ForegroundColor Cyan
& $PythonExe -m PyInstaller --noconfirm --clean `
    --workpath "$WorkPath" `
    --distpath "$DistRoot" `
    "$SpecPath"

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed voi exit code $LASTEXITCODE"
}

Write-Host "=== [2/4] Copying lock-keyboard .bat launchers to AppRoot\launchers ===" -ForegroundColor Cyan
$LaunchersSrc = Join-Path $RepoRoot "src\features\lock_keyboard\launchers"
$LaunchersDst = Join-Path $AppDist "launchers"
New-Item -ItemType Directory -Force -Path $LaunchersDst | Out-Null
Copy-Item -Path (Join-Path $LaunchersSrc "*.bat") -Destination $LaunchersDst -Force

Write-Host "=== [3/4] Auditing dist\ModCLI hygiene ===" -ForegroundColor Cyan
$RequiredPaths = @(
    (Join-Path $AppDist "mod.exe"),
    (Join-Path $AppDist "modw.exe"),
    (Join-Path $AppDist "launchers\unlock.bat"),
    (Join-Path $AppDist "launchers\toggle.bat"),
    (Join-Path $AppDist "launchers\lock.bat"),
    (Join-Path $AppDist "launchers\status.bat"),
    (Join-Path $AppDist "_internal\src\contents\help.txt"),
    (Join-Path $AppDist "_internal\src\contents\app_features.yml"),
    (Join-Path $AppDist "_internal\src\features\gist\README.md"),
    (Join-Path $AppDist "_internal\features\sync_to_gdrive\AUTH_GUIDE.txt"),
    (Join-Path $AppDist "_internal\data\media\audio\burnttoast-notification-sound.mp3")
)

foreach ($req in $RequiredPaths) {
    if (-not (Test-Path $req)) {
        throw "Thieu thanh phan bat buoc trong ban build: $req"
    }
}

$LeakedSensitive = Get-ChildItem -Path $AppDist -Recurse -Force -Include ".env", ".env.*", ".mod_history", "credentials*", "sensitive"
if ($LeakedSensitive) {
    $paths = ($LeakedSensitive | ForEach-Object { $_.FullName }) -join "; "
    throw "Phat hien file nhay cam/ca nhan trong dist\ModCLI: $paths"
}

Write-Host "=== [4/4] Build summary ===" -ForegroundColor Green
$Stats = Get-ChildItem -Path $AppDist -Recurse -File | Measure-Object -Property Length -Sum
$TotalMB = [math]::Round(($Stats.Sum / 1MB), 2)
Write-Host "  Output : $AppDist"
Write-Host "  Files  : $($Stats.Count)"
Write-Host "  Size   : $TotalMB MB"
Write-Host "Build completed successfully." -ForegroundColor Green
