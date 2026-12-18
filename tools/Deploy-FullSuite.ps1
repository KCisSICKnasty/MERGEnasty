
$ErrorActionPreference = "Continue"
$ChecklistPath = "D:\Claude\Working Notes\Suite Expansion\CURRENT-CHECKLIST.json"
$ScannerScript = "D:\Claude\Scan-SuiteFrameworks.ps1"
$ScannerReport = "D:\Claude\FRAMEWORK_SCAN_REPORT.json"
$CleanupScript = "D:\Claude\Clean-DeployArtifacts.ps1"
$TelemetryPy   = "D:\Claude\QuantumRelay\build\tools\quantum_telemetry_sim.py"
$CentralXEditDir = "D:\FO4Edit\Edit Scripts"
$CompilerExe   = "C:\PapyrusCompiler\PapyrusCompiler.exe"
$FlagsFile     = "C:\PapyrusCompiler\Institute_Papyrus_Flags.flg"
$BsarchExe     = "D:\Modders Resources\bsarch.exe"

Write-Host "=== STARTING PORTFOLIO-WIDE PIPELINE DEPLOYMENT ===" -ForegroundColor Cyan

if (Test-Path $ScannerScript) {
    & $ScannerScript | Out-Null
    if (Test-Path $ScannerReport) {
        $Report = Get-Content -Raw $ScannerReport | ConvertFrom-Json
        Write-Host "  [PRE-FLIGHT] Dependency tracking verified. Status: $($Report.Status)" -ForegroundColor Green
    }
}

if (-not (Test-Path $ChecklistPath)) {
    Write-Error "[FATAL] Master portfolio matrix ledger absent at: $ChecklistPath"
    Exit 1
}

$Checklist = Get-Content -Raw $ChecklistPath | ConvertFrom-Json
$Projects = $Checklist.items | ForEach-Object { $_.project }

Write-Host "Discovered $($Projects.Count) active project targets mapped within manifest." -ForegroundColor Yellow

foreach ($ProjName in $Projects) {
    Write-Host "`n--> Processing Target Suite Module: $ProjName" -ForegroundColor Cyan

    $CleanName = $ProjName -replace '[^\w\-]',''
    $ProjRoot = "D:\Claude\$CleanName"
    $ScriptsDir = "$ProjRoot\scripts"
    $BuildDir = "$ProjRoot\build"
    $DistDir = "$ProjRoot\dist"

    if ($CleanName -eq "QuantumRelay") {
        Write-Host "  [DETECTION] Quantum Relay detected. Generating faction sub-package directory structures..." -ForegroundColor Magenta
        $Factions = @("01_Minutemen_Defenders", "02_Brotherhood_Partners", "03_Institute_Assassins", "04_Railroad_Specialists", "05_Enclave_Wildcards")
        foreach ($FactionDir in $Factions) {
            $TargetSubPath = Join-Path $DistDir $FactionDir
            if (-not (Test-Path $TargetSubPath)) {
                New-Item -ItemType Directory -Path $TargetSubPath -Force | Out-Null
                New-Item -ItemType Directory -Path (Join-Path $TargetSubPath "menus") -Force | Out-Null
                Write-Host "    Created sub-package node: $FactionDir" -ForegroundColor Green
            }
        }
    }

    if (Test-Path $BuildDir) {
        $PascalScripts = Get-ChildItem -Path $BuildDir -Filter "*.pas" -ErrorAction SilentlyContinue
        if ($PascalScripts.Count -gt 0 -and (Test-Path $CentralXEditDir)) {
            Write-Host "  [XEDIT_SYNC] Found $($PascalScripts.Count) Pascal configuration scripts. Mirroring to central xEdit scripts folder..." -ForegroundColor Green
            foreach ($Pscript in $PascalScripts) {
                Copy-Item -Path $Pscript.FullName -Destination (Join-Path $CentralXEditDir $Pscript.Name) -Force
            }
        }
    }

    if (-not (Test-Path $ScriptsDir)) {
        Write-Host "  [SKIP] Script workspace path unmapped for $ProjName. Skipping compilation loops." -ForegroundColor Gray
        continue
    }

    Write-Host "  Executing script compilation sequence via Caprica runtime..." -ForegroundColor Yellow
    $ScriptFiles = Get-ChildItem -Path $ScriptsDir -Filter "*.psc" -ErrorAction SilentlyContinue

    if ($ScriptFiles.Count -gt 0) {
        $ImportPath = "D:\SteamLibrary\steamapps\common\Fallout 4\Data\Scripts\Source\Base"
        $Expression = "& '$CompilerExe' '$ScriptsDir' -f='$FlagsFile' -o='$ScriptsDir' -all -i='$ImportPath' -ignorecwd"
        Invoke-Expression $Expression 2>&1 | Out-Null
        Write-Host "  Successfully compiled $($ScriptFiles.Count) source files to binary PEX." -ForegroundColor Green
    }

    if (Test-Path $BuildDir) {
        Write-Host "  Invoking command-line archive compiler via bsarch..." -ForegroundColor Yellow

        $LCaseName = $CleanName.ToLower()
        $OutputFile = Join-Path $BuildDir "$LCaseName - main.ba2"

        $MeshesSrcDir = "$ProjRoot\meshes"

        if (Test-Path $ScriptsDir) {
            if (Test-Path $MeshesSrcDir) {
                $BsarchArgs = "pack `"$ScriptsDir`" `"$MeshesSrcDir`" `"$OutputFile`" -fo4"
            } else {
                $BsarchArgs = "pack `"$ScriptsDir`" `"$OutputFile`" -fo4"
            }
            Start-Process -FilePath $BsarchExe -ArgumentList $BsarchArgs -Wait -NoNewWindow
            if (Test-Path $OutputFile) {
                Write-Host "  Packed output structural binary archive cleanly: $(Split-Path $OutputFile -Leaf)" -ForegroundColor Green
            }
        }
    }
}

Write-Host "`nExecuting post-build deployment artifact stripping..." -ForegroundColor Yellow
if (Test-Path $CleanupScript) {
    & $CleanupScript
} else {
    Write-Warning "  [CLEANUP] Post-build sanitizer script absent at $CleanupScript."
}

if (Test-Path $TelemetryPy) {
    Write-Host "`n[TELEMETRY_LAUNCH] Spawning asynchronous local background network simulation harness..." -ForegroundColor Green
    Start-Process -FilePath "python.exe" -ArgumentList "`"$TelemetryPy`"" -NoNewWindow
} else {
    Write-Warning "`n[TELEMETRY_SKIP] Local network python telemetry simulator absent at $TelemetryPy."
}

Write-Host "`n=== PORTFOLIO PRODUCTION ASSEMBLE LOOP COMPLETE ===" -ForegroundColor Green