@echo off
setlocal
chcp 65001 >nul 2>&1

set "SCRIPT=%~dp0..\lock_keyboard.py"
if not exist "%SCRIPT%" (
    echo [ERROR] Khong tim thay file: "%SCRIPT%"
    pause
    exit /b 1
)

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
