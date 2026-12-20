$ErrorActionPreference = "Stop"

$Root = $PSScriptRoot
$StateFile = Join-Path $Root ".runtime\processes.json"

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "   STOPPING APPLICATION" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

if (!(Test-Path $StateFile)) {
    Write-Host "[INFO] No managed application found."
    exit 0
}

$State = Get-Content $StateFile -Raw | ConvertFrom-Json
$Remaining = @()

foreach ($Item in $State) {
    try {
        $Process = Get-Process `
            -Id $Item.Id `
            -ErrorAction SilentlyContinue

        if (!$Process) {
            Write-Host "[INFO] $($Item.Name) is already stopped."
            continue
        }

        $ActualStartTime = $Process.StartTime.ToUniversalTime().Ticks.ToString()

        if ($ActualStartTime -ne $Item.StartTime) {
            Write-Warning "Process identity mismatch. Skipping $($Item.Name)."
            continue
        }

        Stop-Process -InputObject $Process -Force
        $Process.WaitForExit(5000) | Out-Null

        if (!$Process.HasExited) {
            throw "Process is still running."
        }

        Write-Host "[OK] $($Item.Name) stopped." -ForegroundColor Green
    }
    catch {
        $Remaining += $Item
        Write-Warning "Could not stop $($Item.Name)."
    }
}

if ($Remaining.Count -gt 0) {
    ConvertTo-Json -InputObject @($Remaining) |
        Set-Content $StateFile -Encoding UTF8

    exit 1
}

Remove-Item $StateFile -Force

Write-Host ""
Write-Host "[OK] Application stopped." -ForegroundColor Green
Write-Host "[INFO] PostgreSQL and saved data were preserved."