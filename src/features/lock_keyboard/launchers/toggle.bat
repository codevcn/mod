@echo off
setlocal
chcp 65001 >nul 2>&1

call :find_modw
if defined MODW_EXE (
    "%MODW_EXE%" run lock-keyboard toggle %*
    if errorlevel 1 (
        echo [ERROR] Khong the toggle khoa ban phim ^(exit code %ERRORLEVEL%^).
        pause
        exit /b %ERRORLEVEL%
    )
    exit /b 0
)

set "SCRIPT=%~dp0..\lock_keyboard.py"
if exist "%SCRIPT%" (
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
)

echo [ERROR] Khong tim thay modw.exe hoac lock_keyboard.py.
pause
exit /b 1

:find_modw
set "MODW_EXE="
if exist "%~dp0..\modw.exe" set "MODW_EXE=%~dp0..\modw.exe" & exit /b 0
if exist "%~dp0modw.exe" set "MODW_EXE=%~dp0modw.exe" & exit /b 0
if exist "%~dp0..\..\..\..\modw.exe" set "MODW_EXE=%~dp0..\..\..\..\modw.exe" & exit /b 0
for /f "delims=" %%I in ('where modw.exe 2^>nul') do if not defined MODW_EXE set "MODW_EXE=%%I"
if defined MODW_EXE exit /b 0
if exist "%LOCALAPPDATA%\Programs\ModCLI\modw.exe" set "MODW_EXE=%LOCALAPPDATA%\Programs\ModCLI\modw.exe" & exit /b 0
if exist "%ProgramFiles%\ModCLI\modw.exe" set "MODW_EXE=%ProgramFiles%\ModCLI\modw.exe" & exit /b 0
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
