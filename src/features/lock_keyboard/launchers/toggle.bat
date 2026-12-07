@echo off
setlocal
chcp 65001 >nul 2>&1

set "SCRIPT=%~dp0..\lock_keyboard.py"
if not exist "%SCRIPT%" (
    echo [ERROR] Khong tim thay file: "%SCRIPT%"
    pause
    exit /b 1
)

call :find_pythonw
if "%PYW_EXE%"=="" (
    echo [ERROR] Khong tim thay Python ^(pythonw.exe / pyw.exe / python.exe^).
    echo Vui long cai dat Python 3.12+ va them vao PATH.
    pause
    exit /b 1
)

"%PYW_EXE%" "%SCRIPT%" toggle %*
if errorlevel 1 (
    echo [ERROR] Khong the toggle khoa ban phim ^(exit code %ERRORLEVEL%^).
    pause
    exit /b %ERRORLEVEL%
)
exit /b 0

:find_pythonw
set "PYW_EXE="
for /f "delims=" %%I in ('where pythonw.exe 2^>nul') do if not defined PYW_EXE set "PYW_EXE=%%I"
if defined PYW_EXE exit /b 0
for /f "delims=" %%I in ('where pyw.exe 2^>nul') do if not defined PYW_EXE set "PYW_EXE=%%I"
if defined PYW_EXE exit /b 0
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
    if exist "%%~D\pythonw.exe" if not defined PYW_EXE set "PYW_EXE=%%~D\pythonw.exe"
)
if defined PYW_EXE exit /b 0
for /f "delims=" %%I in ('where python.exe 2^>nul') do if not defined PYW_EXE set "PYW_EXE=%%I"
if defined PYW_EXE exit /b 0
for /f "delims=" %%I in ('where py.exe 2^>nul') do if not defined PYW_EXE set "PYW_EXE=%%I"
exit /b 0
