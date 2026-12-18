@echo off
setlocal
set SCRIPT_DIR=%~dp0
set ENTRY=%SCRIPT_DIR%src\run_mergenasty.py

where py >nul 2>nul
if %ERRORLEVEL%==0 (
    py -3 "%ENTRY%" %*
    goto :eof
)

where python >nul 2>nul
if %ERRORLEVEL%==0 (
    python "%ENTRY%" %*
    goto :eof
)

where python3 >nul 2>nul
if %ERRORLEVEL%==0 (
    python3 "%ENTRY%" %*
    goto :eof
)

echo.
echo MERGEnasty needs Python 3 (3.9 or newer) to run, and it wasn't found on
echo your PATH. Install it from https://www.python.org/downloads/ (check
echo "Add python.exe to PATH" during setup) and run this again.
echo.
echo If you'd rather have a single MERGEnasty.exe with no Python prompt at
echo all, see BUILD_EXE.bat in this folder -- it's a one-time step.
echo.
pause
