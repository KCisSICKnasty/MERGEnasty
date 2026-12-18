@echo off
setlocal
set SCRIPT_DIR=%~dp0
cd "%SCRIPT_DIR%"

where py >nul 2>nul
if %ERRORLEVEL%==0 (set PY=py -3) else (set PY=python)

%PY% -m pip show pyinstaller >nul 2>nul
if not %ERRORLEVEL%==0 (
    echo Installing PyInstaller...
    %PY% -m pip install --user pyinstaller
)

dotnet publish "vendor\standalone-fomod\src\StandaloneFomodInstaller\StandaloneFomodInstaller.csproj" -c Release -r win-x64 --self-contained true -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -p:EnableCompressionInSingleFile=true -p:DebugType=none -o "dist\tools\standalone-fomod"
if errorlevel 1 exit /b 1
copy /Y "vendor\standalone-fomod\LICENSE" "dist\tools\standalone-fomod\LICENSE" >nul
copy /Y "vendor\standalone-fomod\ThirdParty\fomod-installer\LICENSE.md" "dist\tools\standalone-fomod\Nexus-Fomod-LICENSE.md" >nul
copy /Y "vendor\standalone-fomod\README.md" "dist\tools\standalone-fomod\UPSTREAM-README.md" >nul

%PY% -m PyInstaller --noconfirm --onefile --console ^
    --name MERGEnasty ^
    --icon "assets\mergenasty.ico" ^
    --version-file "tools\version_info.txt" ^
    --manifest "app.manifest" ^
    --distpath "dist" ^
    --paths "src" ^
    --add-data "assets;assets" ^
    --add-data "schemas;schemas" ^
    --add-data "src\mergenasty\esp\fo4_formid_schema.json;mergenasty\esp" ^
    --add-data "src\mergenasty\esp\fo4_ctda_functions.json;mergenasty\esp" ^
    --add-data "src\mergenasty\esp\fo4_xedit_layouts.json;mergenasty\esp" ^
    "src\run_mergenasty.py"

echo.
echo Done. Run dist\MERGEnasty.exe and keep dist\tools beside it.
pause
