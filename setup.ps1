param(
    [switch]$SkipML,
    [ValidateSet("akilli_musteri", "akilli_musteri_setup_test")]
    [string]$DatabaseName = "akilli_musteri"
)

$ErrorActionPreference = "Stop"

$Root = $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Database = Join-Path $Root "database"
$Python = Join-Path $Backend ".venv\Scripts\python.exe"
$EnvFile = Join-Path $Backend ".env"

$DbName = $DatabaseName
$DbHost = "127.0.0.1"
$DbPort = "5432"
$DbAdmin = "postgres"
$DbApp = "akilli_musteri_app"

function Write-Step {
    param([string]$Message)
    Write-Host "`n[INFO] $Message" -ForegroundColor Cyan
}

function Write-OK {
    param([string]$Message)
    Write-Host "[OK] $Message" -ForegroundColor Green
}

function Invoke-Checked {
    param(
        [string]$Executable,
        [string[]]$Arguments
    )

    & $Executable @Arguments

    if ($LASTEXITCODE -ne 0) {
        throw "Command failed: $Executable (exit $LASTEXITCODE)"
    }
}

function Find-Psql {
    $Command = Get-Command psql.exe -ErrorAction SilentlyContinue

    if ($Command) {
        return $Command.Source
    }

    $InstallRoot = Join-Path $env:ProgramFiles "PostgreSQL"

    if (Test-Path $InstallRoot) {
        $Candidate = Get-ChildItem $InstallRoot -Directory |
            Where-Object {
                Test-Path (Join-Path $_.FullName "bin\psql.exe")
            } |
            Sort-Object Name -Descending |
            Select-Object -First 1

        if ($Candidate) {
            return (Join-Path $Candidate.FullName "bin\psql.exe")
        }
    }

    throw "PostgreSQL command line tools not found."
}

function Invoke-DbQuery {
    param(
        [string]$TargetDatabase,
        [string]$Sql
    )

    $Result = & $Psql `
        -X -w `
        -h $DbHost `
        -p $DbPort `
        -U $DbAdmin `
        -d $TargetDatabase `
        -v ON_ERROR_STOP=1 `
        -t -A `
        -c $Sql

    if ($LASTEXITCODE -ne 0) {
        throw "Database query failed."
    }

    return (($Result | Out-String).Trim())
}

Clear-Host

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "   AKILLI MUSTERI ILISKILERI - SETUP" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

try {
    # 1. Prerequisites

    Write-Step "Checking prerequisites..."

    if (Test-Path (Join-Path $Root ".runtime\processes.json")) {
        throw "Stop the application before running setup."
    }

    $Py = (Get-Command py.exe -ErrorAction Stop).Source
    $Node = (Get-Command node.exe -ErrorAction Stop).Source
    $Npm = (Get-Command npm.cmd -ErrorAction Stop).Source
    $Psql = Find-Psql

    Invoke-Checked $Py @("-3.14", "--version")
    Invoke-Checked $Node @("--version")
    Invoke-Checked $Npm @("--version")
    Invoke-Checked $Psql @("--version")

    Write-OK "Prerequisites found."

    # 2. PostgreSQL authentication

    Write-Step "Checking PostgreSQL administrator connection..."

    $PgPassDir = Join-Path $env:APPDATA "postgresql"
    $PgPassFile = Join-Path $PgPassDir "pgpass.conf"

    $null = New-Item `
        -ItemType Directory `
        -Path $PgPassDir `
        -Force

    if (!(Test-Path $PgPassFile)) {
        New-Item -ItemType File -Path $PgPassFile | Out-Null
    }

    $null = & $Psql `
        -X -w `
        -h $DbHost `
        -p $DbPort `
        -U $DbAdmin `
        -d postgres `
        -c "SELECT 1;" 2>$null

    if ($LASTEXITCODE -ne 0) {
        Write-Host "Configure PostgreSQL credentials in:"
        Write-Host $PgPassFile

        Write-Host ""
        Write-Host "Required administrator entry:"
        Write-Host "127.0.0.1:5432:*:postgres:YOUR_PASSWORD"

        Start-Process notepad.exe `
            -ArgumentList "`"$PgPassFile`"" `
            -Wait

        $null = Invoke-DbQuery "postgres" "SELECT 1;"
    }

    Write-OK "PostgreSQL administrator connection ready."

    # 3. Python environment

    Write-Step "Preparing Python virtual environment..."

    if (!(Test-Path $Python)) {
        Invoke-Checked $Py @(
            "-3.14",
            "-m",
            "venv",
            (Join-Path $Backend ".venv")
        )
    }
    else {
        Write-OK "Existing virtual environment preserved."
    }

    Invoke-Checked $Python @(
        "-c",
        "import sys; assert sys.version_info[:2] == (3,14)"
    )

    Write-Step "Installing backend dependencies..."

    Invoke-Checked $Python @(
        "-m",
        "pip",
        "install",
        "-r",
        (Join-Path $Backend "requirements.txt")
    )

    if (!$SkipML) {
        Write-Step "Installing ML and NLP dependencies..."

        Invoke-Checked $Python @(
            "-m",
            "pip",
            "install",
            "-r",
            (Join-Path $Root "ml\requirements.txt")
        )
    }

    Invoke-Checked $Python @("-m", "pip", "check")

    # 4. Frontend dependencies

    Write-Step "Installing frontend dependencies..."

    Push-Location $Frontend

    try {
        Invoke-Checked $Npm @("ci")
    }
    finally {
        Pop-Location
    }

    Write-OK "Frontend dependencies ready."

    # 5. Database initialization

    Write-Step "Checking application database..."

    $Exists = Invoke-DbQuery "postgres" `
        "SELECT 1 FROM pg_database WHERE datname = '$DbName';"

    $RoleHasPassword = Invoke-DbQuery "postgres" "SELECT 1 FROM pg_authid WHERE rolname = '$DbApp' AND rolpassword IS NOT NULL;"
    $NewDatabase = $false

    if ($Exists -ne "1") {
        $null = Invoke-DbQuery "postgres" `
            "CREATE DATABASE $DbName WITH ENCODING 'UTF8' TEMPLATE template0;"

        $NewDatabase = $true
        Write-OK "Application database created."
    }
    else {
        Write-OK "Existing database found."
    }

    $TableCount = Invoke-DbQuery $DbName `
        "SELECT COUNT(*) FROM pg_tables WHERE schemaname = 'public';"

    if ($TableCount -eq "0") {
        Write-Step "Installing database schema and migrations..."

        $SqlFiles = @(
            (Join-Path $Database "01_schema.sql"),
            (Join-Path $Database "02_app_role.sql")
        )

        $SqlFiles += @(
            Get-ChildItem `
                (Join-Path $Database "migrations") `
                -Filter "V*.sql" |
                Sort-Object Name |
                ForEach-Object { $_.FullName }
        )

        foreach ($SqlFile in $SqlFiles) {
            Write-Step "Applying $(Split-Path $SqlFile -Leaf)"

            Invoke-Checked $Psql @(
                "-X",
                "-w",
                "-h", $DbHost,
                "-p", $DbPort,
                "-U", $DbAdmin,
                "-d", $DbName,
                "-v", "ON_ERROR_STOP=1",
                "-f", $SqlFile
            )
        }

        $NewDatabase = $true
        Write-OK "Database schema installed."
    }
    else {
        Write-OK "Existing database schema preserved."
    }

    # Verify required tables without changing data.

    $RequiredTables = @(
        "subscribers",
        "schema_migrations",
        "user_accounts",
        "system_settings",
        "analysis_runs",
        "analysis_results",
        "analysis_run_subscribers",
        "analysis_result_reviews",
        "intervention_candidates",
        "intervention_recommendations",
        "intervention_decisions",
        "intervention_outcomes",
        "experiment_runs",
        "experiment_results"
    )

    foreach ($Table in $RequiredTables) {
        $Found = Invoke-DbQuery $DbName `
            "SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tablename = '$Table';"

        if ($Found -ne "1") {
            throw "Incomplete database schema: $Table is missing."
        }
    }

    Write-OK "All required database tables found."

    # 6. Application role authentication

    Write-Step "Checking application database credentials..."

    $null = & $Psql `
        -X -w `
        -h $DbHost `
        -p $DbPort `
        -U $DbApp `
        -d $DbName `
        -c "SELECT 1;" 2>$null

    if ($LASTEXITCODE -ne 0) {
        Write-Host ""
        if ($RoleHasPassword -eq "1") {
            Write-Host "Existing shared role password will not be reset. Correct pgpass.conf."
            Start-Process notepad.exe -ArgumentList "`"$PgPassFile`"" -Wait
            Invoke-Checked $Psql @("-X", "-w", "-h", $DbHost, "-p", $DbPort, "-U", $DbApp, "-d", $DbName, "-c", "SELECT 1;")
        } else {
        Write-Host "Set a local password for $DbApp."
        Write-Host "This password will not be stored in Git."

        Invoke-Checked $Psql @(
            "-X",
            "-w",
            "-h", $DbHost,
            "-p", $DbPort,
            "-U", $DbAdmin,
            "-d", $DbName,
            "-c", "\password $DbApp"
        )

        Write-Host ""
        Write-Host "Add or update the following entry:"
        Write-Host "127.0.0.1:5432:*:akilli_musteri_app:YOUR_PASSWORD"

        Start-Process notepad.exe `
            -ArgumentList "`"$PgPassFile`"" `
            -Wait

        Invoke-Checked $Psql @(
            "-X",
            "-w",
            "-h", $DbHost,
            "-p", $DbPort,
            "-U", $DbApp,
            "-d", $DbName,
            "-c", "SELECT current_user;"
        )
        }
    }

    Write-OK "Application database credentials ready."

    # 7. Environment configuration

    Write-Step "Preparing backend environment..."

    if (!(Test-Path $EnvFile)) {
        $EnvContent = Get-Content `
            (Join-Path $Backend ".env.example") `
            -Raw -Encoding UTF8

        $EnvContent = $EnvContent -replace `
            '(?m)^# DATABASE_URL=', 'DATABASE_URL='

        $EnvContent = $EnvContent -replace '(?m)^DATABASE_URL=.*$', "DATABASE_URL=postgresql://akilli_musteri_app@127.0.0.1:5432/$DbName"
        $Utf8 = New-Object System.Text.UTF8Encoding($false)

        [System.IO.File]::WriteAllText(
            $EnvFile,
            $EnvContent,
            $Utf8
        )

        Write-OK "Backend .env created."
    }
    else {
        Write-OK "Existing .env preserved."
    }

    # 8. Application account passwords

    Write-Step "Checking application accounts..."

    # Validate the effective URL before changing any account password.
    $TargetCheck = @'
import sys
from app.config import get_settings
from psycopg.conninfo import conninfo_to_dict
import psycopg
url = get_settings().database_url
if not url:
    raise SystemExit("DATABASE_URL missing")
d = conninfo_to_dict(url)
if (d.get("host"), str(d.get("port", "5432")), d.get("user"), d.get("dbname")) != ("127.0.0.1", "5432", "akilli_musteri_app", sys.argv[1]):
    raise SystemExit("DATABASE_URL does not match selected local database; no account changes made.")
with psycopg.connect(url) as conn:
    if conn.execute("SELECT current_database(), current_user").fetchone() != (sys.argv[1], "akilli_musteri_app"):
        raise SystemExit("Database identity mismatch")
'@
    Push-Location $Backend
    try {
        $TargetCheck | & $Python - $DbName
        if ($LASTEXITCODE -ne 0) { throw "Database target validation failed." }
        foreach ($Account in @("admin", "yetkili")) {
            $Seed = Invoke-DbQuery $DbName "SELECT 1 FROM user_accounts WHERE username = '$Account' AND split_part(password_hash, chr(36), 3) IN ('demo_salt_admin', 'demo_salt_officer');"
            if ($Seed -eq "1") {
                Write-Step "Set password for $Account (minimum 8 characters)."
                Invoke-Checked $Python @("scripts\set_password.py", $Account)
            } else {
                Write-OK "Existing password preserved for $Account."
            }
        }
    }
    finally { Pop-Location }

    # 9. Model preparation

    if (!$SkipML) {
        Write-Step "Checking trained models..."

        $TrainingData = Join-Path `
            $Root "data\training\subscribers_training.csv"

        $ChurnModel = Join-Path `
            $Root "ml\artifacts\churn_model.joblib"

        $BaselineModel = Join-Path `
            $Root "ml\artifacts\baseline_model.joblib"

        Push-Location $Root

        try {
            if (!(Test-Path $TrainingData)) {
                Write-Step "Generating training data..."

                Invoke-Checked $Python @(
                    "-m", "ml.generate_data",
                    "--seed", "42"
                )
            }

            if (!(Test-Path $ChurnModel)) {
                Write-Step "Training churn model..."

                Invoke-Checked $Python @(
                    "-m", "ml.train_churn"
                )
            }
            else {
                Write-OK "Existing churn model preserved."
            }

            if (!(Test-Path $BaselineModel)) {
                Write-Step "Training baseline model..."

                Invoke-Checked $Python @(
                    "-m", "ml.train_baseline"
                )
            }
            else {
                Write-OK "Existing baseline model preserved."
            }
        }
        finally {
            Pop-Location
        }
    }
    else {
        Write-Warning "ML installation skipped. Real analysis may not work."
    }

    # 10. Final validation

    Write-Step "Validating backend database connection..."

    $DatabaseCheck = @'
from app.config import get_settings
from app.db import create_pool

settings = get_settings()

if not settings.database_url:
    raise SystemExit("DATABASE_URL is missing.")

with create_pool(settings.database_url) as pool:
    with pool.connection() as connection:
        connection.execute("SELECT 1").fetchone()

print("Database connection: OK")
'@

    Push-Location $Backend

    try {
        $DatabaseCheck | & $Python -

        if ($LASTEXITCODE -ne 0) {
            throw "Backend database validation failed."
        }
    }
    finally {
        Pop-Location
    }

    Write-Step "Building frontend..."

    Push-Location $Frontend

    try {
        Invoke-Checked $Npm @("run", "build")
    }
    finally {
        Pop-Location
    }

    Write-Host ""
    Write-Host "========================================" -ForegroundColor Green
    Write-Host "   SETUP COMPLETED" -ForegroundColor Green
    Write-Host "========================================" -ForegroundColor Green
    Write-Host ""
    Write-Host "Start the application:"
    Write-Host "powershell -ExecutionPolicy Bypass -File .\start.ps1"
    Write-Host ""
    Write-Host "Stop the application:"
    Write-Host "powershell -ExecutionPolicy Bypass -File .\stop.ps1"

    Write-Host ""
    Write-Host "Note: Laya may download model files on first use."
}
catch {
    Write-Host ""
    Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Setup stopped. Existing data was not intentionally removed."
    exit 1
}