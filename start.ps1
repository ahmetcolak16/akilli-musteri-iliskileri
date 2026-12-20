param(
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"

$Root = $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Python = Join-Path $Backend ".venv\Scripts\python.exe"
$Vite = Join-Path $Frontend "node_modules\vite\bin\vite.js"
$StateFile = Join-Path $Root ".runtime\processes.json"

$BackendPort = 8000
$FrontendPort = 5173
$BackendUrl = "http://127.0.0.1:$BackendPort"
$FrontendUrl = "http://localhost:$FrontendPort"

$StartedProcesses = @()

function Write-Step {
    param([string]$Message)
    Write-Host "[INFO] $Message" -ForegroundColor Cyan
}

function Assert-PortAvailable {
    param([int]$Port)

    $Listener = Get-NetTCPConnection `
        -LocalPort $Port `
        -State Listen `
        -ErrorAction SilentlyContinue

    if ($Listener) {
        throw "Port $Port is already in use."
    }
}

function Wait-Http {
    param(
        [string]$Url,
        [System.Diagnostics.Process]$Process,
        [int]$TimeoutSeconds = 90
    )

    $Deadline = (Get-Date).AddSeconds($TimeoutSeconds)

    while ((Get-Date) -lt $Deadline) {
        $Process.Refresh()

        if ($Process.HasExited) {
            throw "Application process exited unexpectedly."
        }

        try {
            $Response = Invoke-WebRequest `
                -Uri $Url `
                -UseBasicParsing `
                -TimeoutSec 3

            if ($Response.StatusCode -eq 200) {
                return
            }
        }
        catch {
            Start-Sleep -Seconds 1
        }
    }

    throw "Startup timeout: $Url"
}

Clear-Host

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "   AKILLI MUSTERI ILISKILERI" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

try {
    Write-Step "Checking dependencies..."

    if (Test-Path $StateFile) {
        throw "Runtime state exists. Run stop.ps1 first."
    }

    if (!(Test-Path $Python)) {
        throw "Python virtual environment is missing."
    }

    if (!(Test-Path (Join-Path $Backend ".env"))) {
        throw "Backend .env file is missing."
    }

    if (!(Test-Path $Vite)) {
        throw "Frontend dependencies are missing. Run npm ci."
    }

    $Node = (Get-Command node.exe -ErrorAction Stop).Source

    Assert-PortAvailable $BackendPort
    Assert-PortAvailable $FrontendPort

    Write-Step "Checking database connection..."

    $DatabaseCheck = @'
from app.config import get_settings
from app.db import create_pool

settings = get_settings()

if settings.app_host != "127.0.0.1" or settings.app_port != 8000:
    raise SystemExit("Unsupported backend host or port.")

if not settings.database_url:
    raise SystemExit("DATABASE_URL is missing.")

if settings.analyzer != "real":
    raise SystemExit("ANALYZER must be real.")

try:
    with create_pool(settings.database_url) as pool:
        with pool.connection() as connection:
            connection.execute("SELECT 1").fetchone()
except Exception:
    raise SystemExit("Database connection failed.")

print("Database connection: OK")
'@

    Push-Location $Backend

    try {
        $DatabaseCheck | & $Python -

        if ($LASTEXITCODE -ne 0) {
            throw "Database or configuration check failed."
        }
    }
    finally {
        Pop-Location
    }

    Write-Step "Starting backend..."

    $BackendProcess = Start-Process `
        -FilePath $Python `
        -ArgumentList "-m", "app" `
        -WorkingDirectory $Backend `
        -PassThru

    $StartedProcesses += $BackendProcess

    Wait-Http `
        -Url "$BackendUrl/api/health" `
        -Process $BackendProcess

    Write-Host "[OK] Backend ready." -ForegroundColor Green

    Write-Step "Starting frontend..."

    $FrontendProcess = Start-Process `
        -FilePath $Node `
        -ArgumentList "`"$Vite`" --host localhost --port $FrontendPort --strictPort" `
        -WorkingDirectory $Frontend `
        -PassThru

    $StartedProcesses += $FrontendProcess

    Wait-Http `
        -Url $FrontendUrl `
        -Process $FrontendProcess

    Write-Host "[OK] Frontend ready." -ForegroundColor Green

    New-Item `
        -ItemType Directory `
        -Path (Split-Path $StateFile) `
        -Force | Out-Null

    $State = @(
        @{
            Name = "Backend"
            Id = $BackendProcess.Id
            StartTime = $BackendProcess.StartTime.ToUniversalTime().Ticks.ToString()
        },
        @{
            Name = "Frontend"
            Id = $FrontendProcess.Id
            StartTime = $FrontendProcess.StartTime.ToUniversalTime().Ticks.ToString()
        }
    )

    $State | ConvertTo-Json |
        Set-Content $StateFile -Encoding UTF8

    Write-Host ""
    Write-Host "========================================" -ForegroundColor Green
    Write-Host "   APPLICATION READY" -ForegroundColor Green
    Write-Host "========================================" -ForegroundColor Green
    Write-Host "Frontend : $FrontendUrl"
    Write-Host "Backend  : $BackendUrl"
    Write-Host "API Docs : $BackendUrl/docs"
    Write-Host ""
    Write-Host "Run stop.ps1 to stop the application."

    if (!$NoBrowser) {
        try {
            Start-Process $FrontendUrl
        }
        catch {
            Write-Warning "Browser could not be opened automatically."
        }
    }
}
catch {
    Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red

    foreach ($Process in $StartedProcesses) {
        try {
            $Process.Refresh()

            if (!$Process.HasExited) {
                Stop-Process -InputObject $Process -Force
            }
        }
        catch {
            Write-Warning "A process could not be stopped."
        }
    }

    exit 1
}