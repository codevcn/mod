@echo off
setlocal
chcp 65001 >nul 2>&1

call :find_mod
if defined MOD_EXE (
    echo === Trang thai Mod Keyboard Lock ===
    "%MOD_EXE%" run lock-keyboard status
    echo.
    pause
    exit /b 0
)

set "SCRIPT=%~dp0..\lock_keyboard.py"
if exist "%SCRIPT%" (
    call :find_python
    if "%PY_EXE%"=="" (
        echo [ERROR] Khong tim thay Python ^(python.exe / py.exe^).
        echo Vui long cai dat Python 3.12+ va them vao PATH.
        pause
        exit /b 1
    )
    echo === Trang thai Mod Keyboard Lock ===
    "%PY_EXE%" "%SCRIPT%" status
    echo.
    pause
    exit /b 0
)

echo [ERROR] Khong tim thay mod.exe hoac lock_keyboard.py.
pause
exit /b 1

:find_mod
set "MOD_EXE="
if exist "%~dp0..\mod.exe" set "MOD_EXE=%~dp0..\mod.exe" & exit /b 0
if exist "%~dp0mod.exe" set "MOD_EXE=%~dp0mod.exe" & exit /b 0
if exist "%~dp0..\..\..\..\mod.exe" set "MOD_EXE=%~dp0..\..\..\..\mod.exe" & exit /b 0
for /f "delims=" %%I in ('where mod.exe 2^>nul') do if not defined MOD_EXE set "MOD_EXE=%%I"
if defined MOD_EXE exit /b 0
if exist "%LOCALAPPDATA%\Programs\ModCLI\mod.exe" set "MOD_EXE=%LOCALAPPDATA%\Programs\ModCLI\mod.exe" & exit /b 0
if exist "%ProgramFiles%\ModCLI\mod.exe" set "MOD_EXE=%ProgramFiles%\ModCLI\mod.exe" & exit /b 0
exit /b 0

:find_python
set "PY_EXE="
for /f "delims=" %%I in ('where python.exe 2^>nul') do if not defined PY_EXE set "PY_EXE=%%I"
if defined PY_EXE exit /b 0
for /f "delims=" %%I in ('where py.exe 2^>nul') do if not defined PY_EXE set "PY_EXE=%%I"
if defined PY_EXE exit /b 0
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
    if exist "%%~D\python.exe" if not defined PY_EXE set "PY_EXE=%%~D\python.exe"
)
exit /b 0
