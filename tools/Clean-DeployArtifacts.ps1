
$ErrorActionPreference = "Continue"
Write-Host "=== INITIALIZING PRODUCTION RECONCILIATION CLEANUP LOOP ===" -ForegroundColor Cyan

$TargetDirectories = @("D:\Claude\BadBlood\", "D:\Claude\FCOMiC\")

foreach ($Dir in $TargetDirectories) {
    if (Test-Path $Dir) {
        Write-Host "Cleaning intermediate artifacts inside folder path: $Dir" -ForegroundColor Yellow

        Get-ChildItem -Path $Dir -Include "*.log", "*.pdb", "CapricaCache*" -Recurse | Remove-Item -Force -Confirm:$false

        if (Test-Path (Join-Path $Dir "C:\temp")) {
            Remove-Item -Path "C:\temp" -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

Write-Host "=== ENVIRONMENT SANITIZATION COMPLETION COMPLETE ===" -ForegroundColor Green