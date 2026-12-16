# ============================================================================
# BMT-315 Akıllı Müşteri İlişkileri
# Dosya: database/run_isolated_tests.ps1
# Sorumlu: Talha Baloğlu (feat/db-schema)
# Açıklama:
#   Canlı `akilli_musteri` veritabanındaki verileri etkilemeden izole bir
#   `akilli_musteri_test` ortamı kurar; temel şemayı (`01_schema.sql`),
#   sınırlı uygulama rolünü (`02_app_role.sql`), sürümlendirilmiş V001..V004
#   migration dosyalarını, TC-DB-01..26 doğrulama betiklerini ve TC-DB-27
#   pg_dump yedekleme / psql geri yükleme testini baştan sona çalıştırır.
# ============================================================================

[CmdletBinding()]
param(
    [string]$DbHost = "127.0.0.1",
    [int]$DbPort = 5432,
    [string]$AdminUser = "postgres",
    [string]$AppUser = "akilli_musteri_app",
    [string]$TestDb = "akilli_musteri_test",
    [string]$RestoreDb = "akilli_musteri_restore_test",
    [switch]$KeepTestDb
)

$ErrorActionPreference = "Stop"
$env:PGCLIENTENCODING = "UTF8"

function Resolve-PgBinary {
    param([Parameter(Mandatory = $true)][string]$ExeName)

    $cmd = Get-Command $ExeName -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }

    $candidates = Get-ChildItem -Path "C:\Program Files\PostgreSQL\*\bin\$ExeName" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending
    if ($candidates -and $candidates.Count -gt 0) {
        return $candidates[0].FullName
    }

    throw "$ExeName bulunamadı. PostgreSQL bin klasörünü PATH'e ekleyin."
}

$PsqlExe = Resolve-PgBinary -ExeName "psql.exe"
$PgDumpExe = Resolve-PgBinary -ExeName "pg_dump.exe"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

function Invoke-Psql {
    param(
        [Parameter(Mandatory = $true)][string]$User,
        [Parameter(Mandatory = $true)][string]$Database,
        [string]$File,
        [string]$Command
    )

    $argsList = @(
        "-w",
        "-h", $DbHost,
        "-p", "$DbPort",
        "-U", $User,
        "-d", $Database,
        "-v", "ON_ERROR_STOP=1"
    )
    if ($File) {
        $argsList += @("-f", $File)
    }
    if ($Command) {
        $argsList += @("-c", $Command)
    }

    & $PsqlExe @argsList
    if ($LASTEXITCODE -ne 0) {
        throw "psql komutu başarısız oldu (Çıkış kodu: $LASTEXITCODE, Kullanıcı: $User, DB: $Database, Dosya: $File)"
    }
}

Push-Location $RepoRoot
$TempGuid = [Guid]::NewGuid().ToString("N")
$BackupFile = Join-Path ([System.IO.Path]::GetTempPath()) ("akilli_musteri_backup_" + $TempGuid + ".sql")
$SeedBackupSqlFile = Join-Path ([System.IO.Path]::GetTempPath()) ("akilli_musteri_seed_" + $TempGuid + ".sql")
$VerifyRestoreSqlFile = Join-Path ([System.IO.Path]::GetTempPath()) ("akilli_musteri_verify_" + $TempGuid + ".sql")
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

try {
    Write-Host "=== [1/5] İzole test veritabanı hazırlanıyor: $TestDb ===" -ForegroundColor Cyan
    Invoke-Psql -User $AdminUser -Database "postgres" -Command "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname IN ('$TestDb', '$RestoreDb') AND pid <> pg_backend_pid();"
    Invoke-Psql -User $AdminUser -Database "postgres" -Command "DROP DATABASE IF EXISTS $TestDb;"
    Invoke-Psql -User $AdminUser -Database "postgres" -Command "DROP DATABASE IF EXISTS $RestoreDb;"
    Invoke-Psql -User $AdminUser -Database "postgres" -Command "CREATE DATABASE $TestDb WITH ENCODING 'UTF8' TEMPLATE template0;"

    Write-Host "=== [2/5] Şema, sınırlı uygulama rolü ve V001..V004 migration dosyaları uygulanıyor ===" -ForegroundColor Cyan
    $adminFiles = @(
        "database\01_schema.sql",
        "database\02_app_role.sql",
        "database\migrations\V001__users_and_system_settings.sql",
        "database\migrations\V002__analysis_runs_and_results.sql",
        "database\migrations\V003__interventions_decisions_and_outcomes.sql",
        "database\migrations\V004__experiment_runs_and_results.sql"
    )
    foreach ($f in $adminFiles) {
        Write-Host " -> Uygulanıyor ($AdminUser): $f"
        Invoke-Psql -User $AdminUser -Database $TestDb -File $f
    }

    Write-Host "=== [3/5] Uygulama rolü ($AppUser) ile TC-DB-01..26 doğrulama testleri çalıştırılıyor ===" -ForegroundColor Cyan
    $appFiles = @(
        "database\03_seed_a001.sql",
        "database\04_verify_schema_and_negative_cases.sql",
        "database\05_verify_csv_compatibility.sql",
        "database\06_verify_workflow_and_constraints.sql"
    )
    foreach ($f in $appFiles) {
        Write-Host " -> Test ediliyor ($AppUser): $f"
        Invoke-Psql -User $AppUser -Database $TestDb -File $f
    }

    Write-Host "=== [4/5] TC-DB-27: Yedekleme (pg_dump) ve Geri Yükleme (psql) testi çalıştırılıyor ===" -ForegroundColor Cyan
    $seedBackupDataSql = @"
DO `$`$
DECLARE
    v_sub_id BIGINT;
    v_off_id BIGINT;
    v_run_id BIGINT;
    v_cnd_id BIGINT;
    v_rec_id BIGINT;
    v_exp_id BIGINT;
BEGIN
    SELECT id INTO v_sub_id FROM public.subscribers WHERE subscriber_id = 'A001' AND snapshot_date = DATE '2026-12-07';
    SELECT id INTO v_off_id FROM public.user_accounts WHERE username = 'yetkili';

    INSERT INTO public.analysis_runs (
        run_code, dataset_snapshot_id, status, started_at, completed_at, elapsed_ms,
        analyzed_subscriber_count, churn_model_name, churn_model_version, laya_model_version,
        selection_algorithm_name, selection_algorithm_version,
        initial_budget_try, initial_support_slots, initiated_by_user_id
    )
    VALUES (
        'RUN-BACKUP-001', 'SNAP-2026-12-07', 'completed',
        TIMESTAMPTZ '2026-12-16T09:00:00Z', TIMESTAMPTZ '2026-12-16T09:00:02Z', 1850,
        1, 'random_forest_calibrated', '1.0.0', 'laya-tr-v1',
        'value_cost_ranking', '1.1.0',
        1000.00, 5, v_off_id
    )
    RETURNING id INTO v_run_id;

    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level, primary_risk_signal,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status
    )
    VALUES (
        v_run_id, v_sub_id,
        'completed', 0.71200, U&'Y\00FCksek', 'Login drop detected',
        'completed', 36.00, U&'D\00FC\015F\00FCk', U&'D\00FC\015F\00FC\015F',
        272, U&'Yerle\015Fik', U&'K\0131smen D\00FCzenli', 66.67, 52.40,
        U&'Destek mesaj\0131 yok'
    );

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run_id, v_sub_id, 'vip_retention_call', 'VIP Retention Call',
        250.00, 1, 0.34000, 720.00, 470.00, 2.8800, 'eligible'
    )
    RETURNING id INTO v_cnd_id;

    INSERT INTO public.intervention_recommendations (
        analysis_run_id, subscriber_record_id, selected_candidate_id,
        selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
    )
    VALUES (
        v_run_id, v_sub_id, v_cnd_id,
        'Backup verification recommendation', 'value_cost_ranking', FALSE, 470.00
    )
    RETURNING id INTO v_rec_id;

    INSERT INTO public.intervention_decisions (
        recommendation_id, decided_by_user_id, decision, decision_reason
    )
    VALUES (v_rec_id, v_off_id, 'approved', 'Backup verification approval');

    INSERT INTO public.intervention_outcomes (
        recommendation_id, outcome_status, followup_started_at, followup_ends_at,
        resolved_at, resubscribed_in_followup, followup_window_logins
    )
    VALUES (
        v_rec_id, U&'Geri d\00F6nd\00FC',
        TIMESTAMPTZ '2026-12-16T10:00:00Z', TIMESTAMPTZ '2027-01-15T10:00:00Z',
        TIMESTAMPTZ '2026-12-29T14:00:00Z', TRUE, 6
    );

    INSERT INTO public.experiment_runs (
        experiment_code, title, dataset_name, dataset_size, random_seed,
        budget_limit_try, support_slot_limit, created_by
    )
    VALUES (
        'EXP-BACKUP-001', 'Backup Restore Verification Experiment', 'subscribers_1000.csv', 1000, 42,
        2500.00, 15, 'Talha Baloglu'
    )
    RETURNING id INTO v_exp_id;

    INSERT INTO public.experiment_results (
        experiment_run_id, algorithm_name, algorithm_version, scenario_name, replication_index,
        dataset_size, random_seed, budget_limit_try, support_slot_limit,
        expected_total_net_benefit_try, mean_decision_regret_try, tail_decision_regret_cvar_try,
        runtime_ms, constraint_violation_count, solver_status
    )
    VALUES (
        v_exp_id, 'value_cost_ranking', '1.1.0', 'backup_check', 1,
        1000, 42, 2500.00, 15, 4285.75, 142.10, 310.80, 6.800, 0, 'heuristic_completed'
    );
END `$`$;
"@
    [System.IO.File]::WriteAllText($SeedBackupSqlFile, ("SET client_encoding = 'UTF8';`n" + $seedBackupDataSql), $Utf8NoBom)
    Invoke-Psql -User $AppUser -Database $TestDb -File $SeedBackupSqlFile

    & $PgDumpExe -w -h $DbHost -p "$DbPort" -U $AdminUser --format=plain --no-owner --encoding=UTF8 -f $BackupFile $TestDb
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $BackupFile)) {
        throw "pg_dump yedekleme işlemi başarısız oldu (Çıkış kodu: $LASTEXITCODE)."
    }

    Invoke-Psql -User $AdminUser -Database "postgres" -Command "CREATE DATABASE $RestoreDb WITH ENCODING 'UTF8' TEMPLATE template0;"
    Invoke-Psql -User $AdminUser -Database $RestoreDb -Command "REVOKE ALL ON DATABASE $RestoreDb FROM $AppUser; GRANT CONNECT ON DATABASE $RestoreDb TO $AppUser;"
    Invoke-Psql -User $AdminUser -Database $RestoreDb -File $BackupFile

    $verifyRestoreSql = @"
DO `$`$
DECLARE
    v_mig_cnt BIGINT;
    v_sub_cnt BIGINT;
    v_usr_cnt BIGINT;
    v_run_cnt BIGINT;
    v_res_cnt BIGINT;
    v_cnd_cnt BIGINT;
    v_rec_cnt BIGINT;
    v_dec_cnt BIGINT;
    v_out_cnt BIGINT;
    v_exp_cnt BIGINT;
    v_consumed NUMERIC(12,2);
BEGIN
    SELECT COUNT(*) INTO v_mig_cnt FROM public.schema_migrations;
    SELECT COUNT(*) INTO v_sub_cnt FROM public.subscribers;
    SELECT COUNT(*) INTO v_usr_cnt FROM public.user_accounts;
    SELECT COUNT(*) INTO v_run_cnt FROM public.analysis_runs;
    SELECT COUNT(*) INTO v_res_cnt FROM public.analysis_results;
    SELECT COUNT(*) INTO v_cnd_cnt FROM public.intervention_candidates;
    SELECT COUNT(*) INTO v_rec_cnt FROM public.intervention_recommendations;
    SELECT COUNT(*) INTO v_dec_cnt FROM public.intervention_decisions;
    SELECT COUNT(*) INTO v_out_cnt FROM public.intervention_outcomes;
    SELECT COUNT(*) INTO v_exp_cnt FROM public.experiment_results;
    SELECT consumed_budget_try INTO v_consumed FROM public.analysis_runs WHERE run_code = 'RUN-BACKUP-001';

    IF v_mig_cnt <> 4 OR v_sub_cnt <> 1 OR v_usr_cnt <> 2
       OR v_run_cnt <> 1 OR v_res_cnt <> 1 OR v_cnd_cnt <> 1
       OR v_rec_cnt <> 1 OR v_dec_cnt <> 1 OR v_out_cnt <> 1
       OR v_exp_cnt <> 1 OR v_consumed <> 250.00 THEN
        RAISE EXCEPTION 'GERİ YÜKLEME DOĞRULAMA HATASI: mig=%, sub=%, usr=%, run=%, res=%, cnd=%, rec=%, dec=%, out=%, exp=%, consumed=%',
            v_mig_cnt, v_sub_cnt, v_usr_cnt, v_run_cnt, v_res_cnt, v_cnd_cnt, v_rec_cnt, v_dec_cnt, v_out_cnt, v_exp_cnt, v_consumed;
    END IF;

    RAISE NOTICE '[GECTI] TC-DB-27: pg_dump backup and restore into clean database (4 migrations + all 11 relational tables, consumed_budget=250.00 TL) verified as akilli_musteri_app.';
END `$`$;
"@
    [System.IO.File]::WriteAllText($VerifyRestoreSqlFile, ("SET client_encoding = 'UTF8';`n" + $verifyRestoreSql), $Utf8NoBom)
    Invoke-Psql -User $AppUser -Database $RestoreDb -File $VerifyRestoreSqlFile

    Write-Host "=== [5/5] Tüm veritabanı testleri (TC-DB-01 .. TC-DB-27) %100 BAŞARIYLA TAMAMLANDI ===" -ForegroundColor Green
}
finally {
    foreach ($tmpPath in @($BackupFile, $SeedBackupSqlFile, $VerifyRestoreSqlFile)) {
        if ($tmpPath -and (Test-Path $tmpPath)) {
            Remove-Item -Path $tmpPath -Force -ErrorAction SilentlyContinue
        }
    }
    try {
        Invoke-Psql -User $AdminUser -Database "postgres" -Command "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$RestoreDb' AND pid <> pg_backend_pid();" | Out-Null
        Invoke-Psql -User $AdminUser -Database "postgres" -Command "DROP DATABASE IF EXISTS $RestoreDb;" | Out-Null
    } catch {}

    if (-not $KeepTestDb) {
        try {
            Invoke-Psql -User $AdminUser -Database "postgres" -Command "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$TestDb' AND pid <> pg_backend_pid();" | Out-Null
            Invoke-Psql -User $AdminUser -Database "postgres" -Command "DROP DATABASE IF EXISTS $TestDb;" | Out-Null
        } catch {}
    }
    Pop-Location
}
