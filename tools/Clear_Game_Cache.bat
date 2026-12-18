@echo off
chcp 65001 > nul
title Clear Game and GPU Cache Utility
color 0B

:: ==========================================
:: Check for Administrator Privileges
:: ==========================================
>nul 2>&1 "%SYSTEMROOT%\system32\cacls.exe" "%SYSTEMROOT%\system32\config\system"
if '%errorlevel%' NEQ '0' (
    echo.
    echo [WARNING] Requesting Administrator privileges to clean system files...
    goto UACPrompt
) else ( goto gotAdmin )

:UACPrompt
    echo Set UAC = CreateObject^("Shell.Application"^) > "%temp%\getadmin.vbs"
    echo UAC.ShellExecute "%~s0", "", "", "runas", 1 >> "%temp%\getadmin.vbs"
    "%temp%\getadmin.vbs"
    exit /B

:gotAdmin
    if exist "%temp%\getadmin.vbs" ( del "%temp%\getadmin.vbs" )
    pushd "%CD%"
    CD /D "%~dp0"

:: ==========================================
:: Start Cache Cleaning
:: ==========================================
cls
echo ========================================================
echo Clear Game ^& GPU Cache Utility
echo Developed by: Nod Nuat Translator
echo ========================================================
echo.
echo [WARNING] 
echo Please CLOSE Steam, Epic Games, and all games before continuing!
echo.
pause

echo.
echo [1/4] Clearing GPU Cache (NVIDIA / AMD / DirectX)...
:: NVIDIA
del /q /s /f "%LocalAppData%\NVIDIA\DXCache\*.*" >nul 2>&1
del /q /s /f "%LocalAppData%\NVIDIA\GLCache\*.*" >nul 2>&1
del /q /s /f "%LocalAppData%\NVIDIA Corporation\NV_Cache\*.*" >nul 2>&1
rd /s /q "%LocalAppData%\NVIDIA\DXCache" >nul 2>&1
rd /s /q "%LocalAppData%\NVIDIA\GLCache" >nul 2>&1
:: AMD
del /q /s /f "%LocalAppData%\AMD\DxCache\*.*" >nul 2>&1
del /q /s /f "%LocalAppData%\AMD\GLCache\*.*" >nul 2>&1
:: DirectX
del /q /s /f "%LocalAppData%\D3DSCache\*.*" >nul 2>&1

echo.
echo [2/4] Clearing System Cache (Windows Temp)...
:: Clear system temp files that can cause crashes
del /q /s /f "%TEMP%\*.*" >nul 2>&1
del /q /s /f "C:\Windows\Temp\*.*" >nul 2>&1

echo.
echo [3/4] Clearing Steam Cache...
:: Clear Steam download and web cache
if exist "C:\Program Files (x86)\Steam" (
    rd /s /q "C:\Program Files (x86)\Steam\appcache\httpcache" >nul 2>&1
    rd /s /q "C:\Program Files (x86)\Steam\config\htmlcache" >nul 2>&1
    del /q /s /f "C:\Program Files (x86)\Steam\steamapps\downloading\*.*" >nul 2>&1
)
if exist "%LocalAppData%\Steam\htmlcache" (
    rd /s /q "%LocalAppData%\Steam\htmlcache" >nul 2>&1
)

echo.
echo [4/4] Clearing Epic Games Launcher Cache...
:: Clear Epic webcache folders
if exist "%LocalAppData%\EpicGamesLauncher\Saved\webcache" (
    rd /s /q "%LocalAppData%\EpicGamesLauncher\Saved\webcache" >nul 2>&1
)
if exist "%LocalAppData%\EpicGamesLauncher\Saved\webcache_4147" (
    rd /s /q "%LocalAppData%\EpicGamesLauncher\Saved\webcache_4147" >nul 2>&1
)
if exist "%LocalAppData%\EpicGamesLauncher\Saved\webcache_4430" (
    rd /s /q "%LocalAppData%\EpicGamesLauncher\Saved\webcache_4430" >nul 2>&1
)

echo.
echo ========================================================
echo COMPLETE! All cache files have been cleared.
echo Game crashes, stutters, or black screen issues should be resolved.
echo It is highly recommended to "RESTART YOUR COMPUTER" before playing!
echo ========================================================
echo Press any key to exit...
pause >nul
exit
