# ============================================================================
# BMT-315 Akıllı Müşteri İlişkileri
# Dosya: database/run_isolated_tests.ps1
# Sorumlu: Talha Baloğlu (feat/db-schema)
# Açıklama:
#   Mevcut proje veritabanını (`akilli_musteri`) veya önceden var olan herhangi
#   bir veritabanını ASLA silmeden; her çalıştırmaya özgü benzersiz isimlerle
#   (`akilli_musteri_isotest_<UTC>_<token>`) sıfırdan temiz bir izole test
#   veritabanı oluşturur, tüm şema/migration/kısıt/eşzamanlılık/yedekleme
#   testlerini (`TC-DB-01` .. `TC-DB-32`) çalıştırır ve yalnızca bu çalıştırma
#   sırasında kendi oluşturduğu geçici veritabanlarını temizler.
# Güvenlik Kuralları (TC-DB-28):
#   1) Dışarıdan silinecek veritabanı adı parametresi kabul edilmez.
#   2) Oluşturma öncesinde `DROP DATABASE` kesinlikle çalıştırılmaz; hedef ad
#      önceden mevcutsa betik hiçbir veritabanına dokunmadan durur.
#   3) Temizlik aşamasında yalnızca `$OwnedDatabases` kümesine `CREATE DATABASE`
#      sonrasında eklenmiş ve `^akilli_musteri_iso(test|restore)_[0-9]{8}_[0-9]{6}_[a-f0-9]{8}$`
#      kalıbına uyan veritabanları silinir; `akilli_musteri`, `postgres`,
#      `template0`, `template1` ve önceden mevcut tüm veritabanları korumalıdır.
# ============================================================================

[CmdletBinding()]
param(
    [string]$DbHost = "127.0.0.1",
    [int]$DbPort = 5432,
    [string]$AdminUser = "postgres",
    [string]$AppUser = "akilli_musteri_app",
    [switch]$KeepTestDb
)

$ErrorActionPreference = "Stop"
$env:PGCLIENTENCODING = "UTF8"

$ProtectedDatabaseNames = @(
    "akilli_musteri",
    "postgres",
    "template0",
    "template1"
)
$AllowedEphemeralDbPattern = '^akilli_musteri_iso(test|restore)_[0-9]{8}_[0-9]{6}_[a-f0-9]{8}$'
$OwnedDatabases = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)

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
        [string]$Command,
        [switch]$QuietScalar
    )

    $argsList = @(
        "-w",
        "-X",
        "-h", $DbHost,
        "-p", "$DbPort",
        "-U", $User,
        "-d", $Database,
        "-v", "ON_ERROR_STOP=1"
    )
    if ($QuietScalar) {
        $argsList += @("-q", "-t", "-A")
    }
    if ($File) {
        $argsList += @("-f", $File)
    }
    if ($Command) {
        $argsList += @("-c", $Command)
    }

    $output = & $PsqlExe @argsList
    if ($LASTEXITCODE -ne 0) {
        throw "psql komutu başarısız oldu (Çıkış kodu: $LASTEXITCODE, Kullanıcı: $User, DB: $Database, Dosya: $File)"
    }
    if ($QuietScalar) {
        return (($output -join "`n").Trim())
    }
}

function Test-DatabaseExists {
    param([Parameter(Mandatory = $true)][string]$DbName)

    if ($DbName -notmatch '^[a-z0-9_]+$') {
        throw "Geçersiz veritabanı tanımlayıcısı: '$DbName'"
    }
    $cnt = Invoke-Psql -User $AdminUser -Database "postgres" -QuietScalar `
        -Command "SELECT COUNT(*) FROM pg_database WHERE datname = '$DbName';"
    return ([int]$cnt -gt 0)
}

function New-RunOwnedDatabase {
    param([Parameter(Mandatory = $true)][string]$DbName)

    if ($ProtectedDatabaseNames -contains $DbName.ToLowerInvariant()) {
        throw "GÜVENLİK ENGELİ: Korumalı veritabanı adı ('$DbName') test veritabanı olarak kullanılamaz!"
    }
    if ($DbName -notmatch $AllowedEphemeralDbPattern) {
        throw "GÜVENLİK ENGELİ: Test veritabanı adı ('$DbName') güvenli geçici isim kalıbına uymuyor!"
    }
    if (Test-DatabaseExists -DbName $DbName) {
        throw "GÜVENLİK ENGELİ: '$DbName' veritabanı zaten mevcut! Önceden var olan hiçbir veritabanı silinmez veya üzerine yazılmaz."
    }

    Invoke-Psql -User $AdminUser -Database "postgres" `
        -Command "CREATE DATABASE $DbName WITH ENCODING 'UTF8' TEMPLATE template0;" | Out-Null
    [void]$OwnedDatabases.Add($DbName)
}

function Remove-RunOwnedDatabase {
    param([Parameter(Mandatory = $true)][string]$DbName)

    if ($ProtectedDatabaseNames -contains $DbName.ToLowerInvariant()) {
        throw "GÜVENLİK ENGELİ: Korumalı veritabanı ('$DbName') kesinlikle silinemez!"
    }
    if ($DbName -notmatch $AllowedEphemeralDbPattern) {
        throw "GÜVENLİK ENGELİ: Geçici isim kalıbına uymayan veritabanı ('$DbName') silinemez!"
    }
    if (-not $OwnedDatabases.Contains($DbName)) {
        throw "GÜVENLİK ENGELİ: Bu test çalıştırması tarafından oluşturulmamış veritabanı ('$DbName') silinemez!"
    }

    Invoke-Psql -User $AdminUser -Database "postgres" `
        -Command "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$DbName' AND pid <> pg_backend_pid();" | Out-Null
    Invoke-Psql -User $AdminUser -Database "postgres" `
        -Command "DROP DATABASE IF EXISTS $DbName;" | Out-Null
    [void]$OwnedDatabases.Remove($DbName)
}

function Invoke-SafetySelfCheck {
    # TC-DB-28a: Korumalı proje veritabanı ('akilli_musteri') silme girişimi engellenmeli
    $blockedProtected = $false
    try {
        Remove-RunOwnedDatabase -DbName "akilli_musteri"
    } catch {
        $blockedProtected = $true
    }
    if (-not $blockedProtected) {
        throw "TC-DB-28 HATASI: Korumalı 'akilli_musteri' silme koruması devreye girmedi!"
    }

    # TC-DB-28b: Geçerli kalıpta olsa bile bu çalıştırmada oluşturulmamış bir DB silinememeli
    $blockedUnowned = $false
    try {
        Remove-RunOwnedDatabase -DbName "akilli_musteri_isotest_20260101_000000_deadbeef"
    } catch {
        $blockedUnowned = $true
    }
    if (-not $blockedUnowned) {
        throw "TC-DB-28 HATASI: Sahipliği doğrulanmamış veritabanı silme koruması devreye girmedi!"
    }

    # TC-DB-28c: Önceden var olan 'postgres' sistem veritabanı üzerinde oluşturma/silme engellenmeli
    $blockedExisting = $false
    try {
        New-RunOwnedDatabase -DbName "postgres"
    } catch {
        $blockedExisting = $true
    }
    if (-not $blockedExisting) {
        throw "TC-DB-28 HATASI: Mevcut veritabanı üzerine yazma koruması devreye girmedi!"
    }

    Write-Host "[GEÇTİ] TC-DB-28: İzole test betiği güvenlik kontrolleri doğrulandı (korumalı ve önceden mevcut veritabanları silinemez)." -ForegroundColor Green
}

$RunStamp = (Get-Date).ToUniversalTime().ToString("yyyyMMdd_HHmmss")
$RunToken = [Guid]::NewGuid().ToString("N").Substring(0, 8).ToLowerInvariant()
$TestDb = "akilli_musteri_isotest_${RunStamp}_${RunToken}"
$RestoreDb = "akilli_musteri_isorestore_${RunStamp}_${RunToken}"

Push-Location $RepoRoot
$TempGuid = [Guid]::NewGuid().ToString("N")
$BackupFile = Join-Path ([System.IO.Path]::GetTempPath()) ("akilli_musteri_backup_" + $TempGuid + ".sql")
$SeedBackupSqlFile = Join-Path ([System.IO.Path]::GetTempPath()) ("akilli_musteri_seed_" + $TempGuid + ".sql")
$VerifyRestoreSqlFile = Join-Path ([System.IO.Path]::GetTempPath()) ("akilli_musteri_verify_" + $TempGuid + ".sql")
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

try {
    Write-Host "=== [1/6] TC-DB-28 Güvenlik Öz-Denetimi ve Benzersiz İzole Veritabanı Oluşturma ===" -ForegroundColor Cyan
    $preExistingDbs = (Invoke-Psql -User $AdminUser -Database "postgres" -QuietScalar `
        -Command "SELECT string_agg(datname, ',' ORDER BY datname) FROM pg_database WHERE NOT datistemplate;")
    Invoke-SafetySelfCheck

    Write-Host " -> Yeni izole test veritabanı oluşturuluyor: $TestDb"
    New-RunOwnedDatabase -DbName $TestDb

    Write-Host "=== [2/6] Şema, sınırlı uygulama rolü ve V001..V005 migration dosyaları uygulanıyor ===" -ForegroundColor Cyan
    $adminFiles = @(
        "database\01_schema.sql",
        "database\02_app_role.sql",
        "database\migrations\V001__users_and_system_settings.sql",
        "database\migrations\V002__analysis_runs_and_results.sql",
        "database\migrations\V003__interventions_decisions_and_outcomes.sql",
        "database\migrations\V004__experiment_runs_and_results.sql",
        "database\migrations\V005__shared_contract_alignment.sql"
    )
    foreach ($f in $adminFiles) {
        Write-Host " -> Uygulanıyor ($AdminUser): $f"
        Invoke-Psql -User $AdminUser -Database $TestDb -File $f
    }

    Write-Host "=== [3/6] Uygulama rolü ($AppUser) ile TC-DB-01..26, TC-DB-29..31 ve TC-DB-33..37 doğrulama testleri ===" -ForegroundColor Cyan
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

    Write-Host "=== [4/6] TC-DB-32: İki Ayrı PostgreSQL Bağlantısıyla Eşzamanlı Bütçe, Kapasite ve Çift Onay Testi ===" -ForegroundColor Cyan
    & ".\database\07_verify_concurrency.ps1" `
        -PsqlExe $PsqlExe -Database $TestDb -DbHost $DbHost -DbPort $DbPort -AppUser $AppUser

    Write-Host "=== [5/6] TC-DB-27: Yedekleme (pg_dump) ve Geri Yükleme (psql) testi çalıştırılıyor ===" -ForegroundColor Cyan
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
        1, 'LogisticRegression', '1.0.0', 'convaiinnovations/laya-multilingual@1720e3e',
        'value_cost_greedy', '1.1.0',
        1000.00, 5, v_off_id
    )
    RETURNING id INTO v_run_id;

    INSERT INTO public.analysis_run_subscribers (
        analysis_run_id, subscriber_record_id, source_row, import_order
    )
    VALUES (v_run_id, v_sub_id, 2, 1);

    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level, primary_risk_signal,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status, reviewed_at, reviewed_by_user_id
    )
    VALUES (
        v_run_id, v_sub_id,
        'completed', 0.71200, U&'Y\00FCksek', 'Login drop detected',
        'completed', 36.00, 'Orta', U&'D\00FC\015F\00FC\015F',
        272, U&'Yerle\015Fik', U&'K\0131smen D\00FCzenli', 66.67, 52.40,
        U&'Destek mesaj\0131 yok', TIMESTAMPTZ '2026-12-16T09:05:00Z', v_off_id
    );

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run_id, v_sub_id, 'vip_retention_bundle', 'VIP Retention Call',
        250.00, 1, 0.34000, 720.00, 470.00, 2.8800, 'eligible'
    )
    RETURNING id INTO v_cnd_id;

    INSERT INTO public.intervention_recommendations (
        analysis_run_id, subscriber_record_id, selected_candidate_id,
        selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
    )
    VALUES (
        v_run_id, v_sub_id, v_cnd_id,
        'Backup verification recommendation', 'value_cost_greedy', FALSE, 470.00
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
        v_exp_id, 'value_cost_greedy', '1.1.0', 'backup_check', 1,
        1000, 42, 2500.00, 15, 18720.43, 724.71, 928.15, 22.690, 0, 'HEURISTIC'
    );
END `$`$;
"@
    [System.IO.File]::WriteAllText($SeedBackupSqlFile, ("SET client_encoding = 'UTF8';`n" + $seedBackupDataSql), $Utf8NoBom)
    Invoke-Psql -User $AppUser -Database $TestDb -File $SeedBackupSqlFile

    $sourceSnapshot = Invoke-Psql -User $AppUser -Database $TestDb -QuietScalar -Command @"
SELECT
    (SELECT COUNT(*) FROM public.schema_migrations) || '|' ||
    (SELECT COUNT(*) FROM public.subscribers) || '|' ||
    (SELECT COUNT(*) FROM public.user_accounts) || '|' ||
    (SELECT COUNT(*) FROM public.analysis_runs) || '|' ||
    (SELECT COUNT(*) FROM public.analysis_run_subscribers) || '|' ||
    (SELECT COUNT(*) FROM public.analysis_results) || '|' ||
    (SELECT COUNT(*) FROM public.analysis_result_reviews) || '|' ||
    (SELECT COUNT(*) FROM public.intervention_candidates) || '|' ||
    (SELECT COUNT(*) FROM public.intervention_recommendations) || '|' ||
    (SELECT COUNT(*) FROM public.intervention_decisions) || '|' ||
    (SELECT COUNT(*) FROM public.intervention_outcomes) || '|' ||
    (SELECT COUNT(*) FROM public.v_active_intervention_outcomes) || '|' ||
    (SELECT COUNT(*) FROM public.experiment_runs) || '|' ||
    (SELECT COUNT(*) FROM public.experiment_results);
"@

    & $PgDumpExe -w -h $DbHost -p "$DbPort" -U $AdminUser --format=plain --no-owner --encoding=UTF8 -f $BackupFile $TestDb
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $BackupFile)) {
        throw "pg_dump yedekleme işlemi başarısız oldu (Çıkış kodu: $LASTEXITCODE)."
    }

    Write-Host " -> Yeni geri yükleme doğrulama veritabanı oluşturuluyor: $RestoreDb"
    New-RunOwnedDatabase -DbName $RestoreDb
    Invoke-Psql -User $AdminUser -Database $RestoreDb -Command "REVOKE ALL ON DATABASE $RestoreDb FROM $AppUser; GRANT CONNECT ON DATABASE $RestoreDb TO $AppUser;"
    Invoke-Psql -User $AdminUser -Database $RestoreDb -File $BackupFile

    $restoredSnapshot = Invoke-Psql -User $AppUser -Database $RestoreDb -QuietScalar -Command @"
SELECT
    (SELECT COUNT(*) FROM public.schema_migrations) || '|' ||
    (SELECT COUNT(*) FROM public.subscribers) || '|' ||
    (SELECT COUNT(*) FROM public.user_accounts) || '|' ||
    (SELECT COUNT(*) FROM public.analysis_runs) || '|' ||
    (SELECT COUNT(*) FROM public.analysis_run_subscribers) || '|' ||
    (SELECT COUNT(*) FROM public.analysis_results) || '|' ||
    (SELECT COUNT(*) FROM public.analysis_result_reviews) || '|' ||
    (SELECT COUNT(*) FROM public.intervention_candidates) || '|' ||
    (SELECT COUNT(*) FROM public.intervention_recommendations) || '|' ||
    (SELECT COUNT(*) FROM public.intervention_decisions) || '|' ||
    (SELECT COUNT(*) FROM public.intervention_outcomes) || '|' ||
    (SELECT COUNT(*) FROM public.v_active_intervention_outcomes) || '|' ||
    (SELECT COUNT(*) FROM public.experiment_runs) || '|' ||
    (SELECT COUNT(*) FROM public.experiment_results);
"@

    if ($sourceSnapshot -ne $restoredSnapshot) {
        throw "GERİ YÜKLEME DOĞRULAMA HATASI: Kaynak ($sourceSnapshot) ile geri yüklenen ($restoredSnapshot) tablo sayıları eşleşmiyor!"
    }

    Write-Host "[GEÇTİ] TC-DB-27: pg_dump yedekleme ve yeni veritabanına geri yükleme (14 tablo/görünüm anlık görüntüsü: $restoredSnapshot) akilli_musteri_app rolüyle doğrulandı." -ForegroundColor Green
    Write-Host "=== [6/6] Tüm veritabanı testleri (TC-DB-01 .. TC-DB-37) %100 BAŞARIYLA TAMAMLANDI ===" -ForegroundColor Green
}
finally {
    foreach ($tmpPath in @($BackupFile, $SeedBackupSqlFile, $VerifyRestoreSqlFile)) {
        if ($tmpPath -and (Test-Path $tmpPath)) {
            Remove-Item -Path $tmpPath -Force -ErrorAction SilentlyContinue
        }
    }

    if ($OwnedDatabases.Contains($RestoreDb)) {
        try {
            Remove-RunOwnedDatabase -DbName $RestoreDb
        } catch {
            Write-Warning "Geçici geri yükleme veritabanı temizlenemedi ($RestoreDb): $_"
        }
    }

    if ((-not $KeepTestDb) -and $OwnedDatabases.Contains($TestDb)) {
        try {
            Remove-RunOwnedDatabase -DbName $TestDb
        } catch {
            Write-Warning "Geçici test veritabanı temizlenemedi ($TestDb): $_"
        }
    }

    $postExistingDbs = (Invoke-Psql -User $AdminUser -Database "postgres" -QuietScalar `
        -Command "SELECT string_agg(datname, ',' ORDER BY datname) FROM pg_database WHERE NOT datistemplate;")
    if ((-not $KeepTestDb) -and $preExistingDbs -and ($preExistingDbs -ne $postExistingDbs)) {
        Write-Warning "Uyarı: Çalıştırma öncesi ($preExistingDbs) ve sonrası ($postExistingDbs) veritabanı listesi farklı!"
    }

    Pop-Location
}
