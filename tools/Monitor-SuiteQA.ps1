
$LogPath = [System.IO.Path]::Combine([Environment]::GetFolderPath("MyDocuments"), "My Games\Fallout4\F4SE\badblood.log")
Write-Host "=== INITIALIZING LIVE RUNTIME QA TELEMETRY MONITOR ===" -ForegroundColor Cyan
Write-Host "Attaching persistent anchor tail loop stream to path: $LogPath" -ForegroundColor Yellow

if (-not (Test-Path $LogPath)) {
    Write-Host "  [WAIT] Awaiting target log generation from game boot..." -ForegroundColor Gray
}

try {
    $Stream = New-Object System.IO.FileStream($LogPath, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
    $Reader = New-Object System.IO.StreamReader($Stream)
    $Stream.Position = $Stream.Length

    while ($true) {
        $Line = $Reader.ReadLine()
        if ($Line -ne $null) {
            if ($Line -like "*OnUnitTestAssertionFailed*" -or $Line -like "*[ASSERTION_FAILED]*") {
                Write-Host "`n[CRITICAL ASSERTION CRASH DETECTED]" -ForegroundColor Red
                Write-Host "  Payload: $Line" -ForegroundColor Yellow
                [System.Media.SystemSounds]::Hand.Play()
            } elseif ($Line -like "*[ASSERTION_SUCCESS]*") {
                Write-Host "  [QA_PASS] $Line" -ForegroundColor Green
            } else {
                Write-Host "  [TRACE] $Line" -ForegroundColor Gray
            }
        } else {
            Start-Sleep -Milliseconds 250
        }
    }
}
catch {
    Write-Host "[INFO] Telemetry loop suspended or trace closed cleanly." -ForegroundColor Gray
}