
$ErrorActionPreference = "Stop"
$ReportFile = "D:\Claude\CLINE_ENV_REPORT.json"

function Write-Header ([string]$text) { Write-Host "`n=== $text ===" -ForegroundColor Cyan }
function Write-Pass ([string]$text) { Write-Host "  [PASS] $text" -ForegroundColor Green }
function Write-Fail ([string]$text) { Write-Host "  [FAIL] $text" -ForegroundColor Red }
function Write-Warn ([string]$text) { Write-Host "  [WARN] $text" -ForegroundColor Yellow }

$EnvMetrics = @{
    Timestamp = (Get-Date -Format "yyyy-MM-dd HH:mm:ss")
    PathsChecked = @()
    Status = "SUCCESS"
}

Write-Header "PHASE 1: PATH DIRECTORY AND BINARY SANITY AUDIT"

$TargetTools = @(
    @{ Name = "FO4Edit Executable"; Path = "D:\FO4Edit\FO4Edit.exe"; Type = "File" }
    @{ Name = "xEdit 4.1.5q Binary"; Path = "D:\xEdit 4.1.5q\xFOEdit.exe"; Type = "File" }
    @{ Name = "MERGEnasty Core Engine"; Path = "D:\Claude\MERGEnasty\src\mergenasty\main.py"; Type = "File" }
    @{ Name = "Papyrus Headless Compiler"; Path = "C:\PapyrusCompiler\PapyrusCompiler.exe"; Type = "File" }
    @{ Name = "Institute Papyrus Flags"; Path = "C:\PapyrusCompiler\Institute_Papyrus_Flags.flg"; Type = "File" }
    @{ Name = "DirectX Texture Converter"; Path = "D:\Modders Resources\VRAMr\VRAMr\tools\texconv.exe"; Type = "File" }
    @{ Name = "BA2 Archive Compiler"; Path = "D:\Modders Resources\bsarch.exe"; Type = "File" }
    @{ Name = "Runalip Lip-Sync Engine"; Path = "D:\Modders Resources\Runalip\Runalip.exe"; Type = "File" }
    @{ Name = "Blender 3D Suite"; Path = "D:\Blender\blender.exe"; Type = "File" }
)

foreach ($Tool in $TargetTools) {
    $PathExists = Test-Path -Path $Tool.Path
    $ItemResult = @{ Name = $Tool.Name; Path = $Tool.Path; Valid = $PathExists }
    if ($PathExists) {
        Write-Pass ("Found " + $Tool.Name + " at: " + $Tool.Path)
    } else {
        Write-Fail ("MISSING " + $Tool.Name + " at destination: " + $Tool.Path)
        $EnvMetrics.Status = "CRITICAL_PATH_FAILURE"
    }
    $EnvMetrics.PathsChecked += $ItemResult
}

Write-Header "PHASE 2: PROJECT ROOT AND PORTFOLIO METRICS INTEGRITY"

$RootDirs = @(
    "D:\Claude\BadBlood\"
    "D:\Claude\BadBlood\scripts\"
    "D:\Claude\BadBlood\build\"
    "D:\Claude\BadBlood\dist\Bad Blood Installer\"
)

foreach ($Dir in $RootDirs) {
    if (Test-Path -Path $Dir -PathType Container) {
        Write-Pass "Verified active deployment vector footprint: $Dir"
    } else {
        Write-Warn "Workspace structural directory absent or unmapped: $Dir"
    }
}

$Manifests = @("D:\Claude\Working Notes\Suite Expansion\CURRENT-CHECKLIST.json")
foreach ($File in $Manifests) {
    if (Test-Path -Path $File) {
        Write-Pass "Master matrix ledger verified: $(Split-Path $File -Leaf)"
    } else {
        Write-Fail "MISSING MANDATORY MATRIX PROFILE LAYER: $File"
        $EnvMetrics.Status = "METADATA_UNALIGNED"
    }
}

Write-Header "PHASE 3: ENVIRONMENT CAPABILITY RUNTIME CHECKS"

try {
    $PyVersion = py --version 2>&1
    Write-Pass "Python Engine Interfacing Successful: $PyVersion"
} catch {
    Write-Fail "Python runtime call failed."
    $EnvMetrics.Status = "ENVIRONMENT_BLOCKED"
}

$EnvMetrics | ConvertTo-Json -Depth 4 | Out-File -FilePath $ReportFile -Encoding utf8
Write-Header "ENVIRONMENT SANITY PASSOVER COMPLETE"
Write-Host "Diagnostic metrics journaled cleanly straight to: $ReportFile`n" -ForegroundColor Yellow