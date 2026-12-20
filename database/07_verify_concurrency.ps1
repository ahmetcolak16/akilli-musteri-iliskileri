# ============================================================================
# BMT-315 Akıllı Müşteri İlişkileri
# Dosya: database/07_verify_concurrency.ps1
# Sorumlu: Talha Baloğlu (feat/db-schema)
# Açıklama:
#   İki ayrı eşzamanlı PostgreSQL bağlantısı (iki bağımsız psql.exe arka uç
#   oturumu ve farklı pg_backend_pid()) kullanarak FOR UPDATE satır kilidi
#   korumasını gerçek zamanlı doğrular (TC-DB-32):
#     - TC-DB-32a: 100 TL bütçe kaldığında aynı anda iki adet 80 TL'lik
#                  müdahale rezervasyonu -> yalnızca 1 işlem başarılı olur,
#                  diğeri SQLSTATE 23514 ile reddedilir (kalan bütçe: 20 TL).
#     - TC-DB-32b: Yalnızca 1 destek kapasitesi (slot) kaldığında aynı anda
#                  iki adet 1 slotluk müdahale rezervasyonu -> yalnızca 1 işlem
#                  başarılı olur, diğeri SQLSTATE 23514 ile reddedilir.
#     - TC-DB-32c: Aynı müdahale önerisine eşzamanlı iki yetkili onayı ->
#                  yalnızca 1 karar kaydedilir ve kaynak tek kez tüketilir,
#                  diğeri SQLSTATE 23505 ile reddedilir.
#     - TC-DB-32d: Kaynaksız rehber (guided_reengagement, 0 TL / 0 hak,
#                  resource_status='none') önerisine iki ayrı bağlantıdan
#                  eşzamanlı karar (onay vs ret) -> yalnızca 1 karar kaydedilir,
#                  resource_status 'none' kalır, diğeri SQLSTATE 23505 ile reddedilir (T5).
# ============================================================================

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$PsqlExe,
    [Parameter(Mandatory = $true)][string]$Database,
    [string]$DbHost = "127.0.0.1",
    [int]$DbPort = 5432,
    [string]$AppUser = "akilli_musteri_app"
)

$ErrorActionPreference = "Stop"
$env:PGCLIENTENCODING = "UTF8"
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

function Invoke-ScalarQuery {
    param([Parameter(Mandatory = $true)][string]$Sql)

    $out = & $PsqlExe -w -X -q -t -A -h $DbHost -p "$DbPort" -U $AppUser -d $Database -v ON_ERROR_STOP=1 -c $Sql
    if ($LASTEXITCODE -ne 0) {
        throw "Sorgu hatası ($LASTEXITCODE): $Sql"
    }
    return (($out -join "`n").Trim())
}

function Invoke-SqlBlock {
    param([Parameter(Mandatory = $true)][string]$SqlContent)

    $tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("akilli_conc_" + [Guid]::NewGuid().ToString("N") + ".sql")
    try {
        [System.IO.File]::WriteAllText($tmp, ("SET client_encoding = 'UTF8';`n" + $SqlContent), $Utf8NoBom)
        & $PsqlExe -w -X -q -h $DbHost -p "$DbPort" -U $AppUser -d $Database -v ON_ERROR_STOP=1 -f $tmp | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "SQL blok hazırlığı başarısız oldu ($LASTEXITCODE)."
        }
    }
    finally {
        if (Test-Path $tmp) {
            Remove-Item -Path $tmp -Force -ErrorAction SilentlyContinue
        }
    }
}

function Start-PsqlSession {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $PsqlExe
    $psi.Arguments = "-w -X -q -t -A -h $DbHost -p $DbPort -U $AppUser -d $Database -v ON_ERROR_STOP=1"
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true
    $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8

    $proc = New-Object System.Diagnostics.Process
    $proc.StartInfo = $psi
    [void]$proc.Start()
    return $proc
}

function Read-UntilMarker {
    param(
        [Parameter(Mandatory = $true)][System.Diagnostics.Process]$Process,
        [Parameter(Mandatory = $true)][string]$Marker,
        [int]$TimeoutMs = 15000
    )

    $lines = New-Object System.Collections.Generic.List[string]
    $task = $Process.StandardOutput.ReadLineAsync()
    $sw = [System.Diagnostics.Stopwatch]::StartNew()

    while ($sw.ElapsedMilliseconds -lt $TimeoutMs) {
        if ($task.Wait(100)) {
            $line = $task.Result
            if ($null -eq $line) {
                break
            }
            $lines.Add($line)
            if ($line.Contains($Marker)) {
                return ($lines -join "`n")
            }
            $task = $Process.StandardOutput.ReadLineAsync()
        }
    }

    $errSoFar = ""
    if ($Process.HasExited) {
        $errSoFar = $Process.StandardError.ReadToEnd()
    }
    throw "Zaman aşımı veya beklenmeyen çıkış (Marker=$Marker). Çıktı: $($lines -join ' | ') Hata: $errSoFar"
}

function Invoke-TwoConnectionRace {
    param(
        [Parameter(Mandatory = $true)][string]$ScenarioLabel,
        [Parameter(Mandatory = $true)][string]$StatementA,
        [Parameter(Mandatory = $true)][string]$StatementB,
        [Parameter(Mandatory = $true)][string]$ExpectedErrorState
    )

    $procA = Start-PsqlSession
    $procB = Start-PsqlSession

    try {
        # 1) Bağlantı A ve B'nin farklı PostgreSQL backend PID'lerine sahip olduğunu doğrula
        $procA.StandardInput.WriteLine("SELECT 'PIDA:' || pg_backend_pid();")
        $procA.StandardInput.Flush()
        $outPidA = Read-UntilMarker -Process $procA -Marker "PIDA:"
        $pidA = ($outPidA -split "PIDA:")[1].Trim()

        $procB.StandardInput.WriteLine("SELECT 'PIDB:' || pg_backend_pid();")
        $procB.StandardInput.Flush()
        $outPidB = Read-UntilMarker -Process $procB -Marker "PIDB:"
        $pidB = ($outPidB -split "PIDB:")[1].Trim()

        if ([string]::IsNullOrWhiteSpace($pidA) -or [string]::IsNullOrWhiteSpace($pidB) -or $pidA -eq $pidB) {
            throw "$ScenarioLabel HATASI: İki ayrı bağlantı oluşmadı (pidA=$pidA, pidB=$pidB)!"
        }

        # 2) Bağlantı A işlemini başlatır ve satır kilidini (FOR UPDATE) alır, henüz COMMIT etmez
        $procA.StandardInput.WriteLine("BEGIN;")
        $procA.StandardInput.WriteLine($StatementA)
        $procA.StandardInput.WriteLine("SELECT 'LOCK_HELD_A';")
        $procA.StandardInput.Flush()
        [void](Read-UntilMarker -Process $procA -Marker "LOCK_HELD_A")

        # 3) Bağlantı B aynı anda rakip işlemi gönderir ve Bağlantı A'nın kilidinde beklemeye girer
        $procB.StandardInput.WriteLine("BEGIN;")
        $procB.StandardInput.WriteLine($StatementB)
        $procB.StandardInput.WriteLine("COMMIT;")
        $procB.StandardInput.Flush()
        $procB.StandardInput.Close()

        # pg_stat_activity üzerinden Bağlantı B'nin gerçekten Lock beklediğini gözlemle
        $observedLockWait = $false
        $swWait = [System.Diagnostics.Stopwatch]::StartNew()
        while ($swWait.ElapsedMilliseconds -lt 5000) {
            $waitState = Invoke-ScalarQuery -Sql "SELECT COALESCE(wait_event_type, '') FROM pg_stat_activity WHERE pid = $pidB;"
            if ($waitState -eq "Lock") {
                $observedLockWait = $true
                break
            }
            if ($procB.HasExited) {
                break
            }
            Start-Sleep -Milliseconds 40
        }

        if (-not $observedLockWait) {
            throw "$ScenarioLabel HATASI: Bağlantı B (PID=$pidB) satır kilidinde (wait_event_type='Lock') beklerken gözlemlenemedi!"
        }

        # 4) Bağlantı A işlemini COMMIT eder -> Bağlantı B kilitten çıkar ve kısıt hatasıyla reddedilir
        $procA.StandardInput.WriteLine("SELECT 'COMMIT_SENT_A';")
        $procA.StandardInput.WriteLine("COMMIT;")
        $procA.StandardInput.Flush()
        $procA.StandardInput.Close()

        if (-not $procA.WaitForExit(15000)) {
            throw "$ScenarioLabel HATASI: Bağlantı A zamanında tamamlanmadı."
        }
        if (-not $procB.WaitForExit(15000)) {
            throw "$ScenarioLabel HATASI: Bağlantı B zamanında tamamlanmadı."
        }

        $errA = $procA.StandardError.ReadToEnd()
        $errB = $procB.StandardError.ReadToEnd()

        if ($procA.ExitCode -ne 0) {
            throw "$ScenarioLabel HATASI: İlk bağlantı (PID=$pidA) başarılı olmalıydı, çıkış kodu=$($procA.ExitCode), hata=$errA"
        }
        if ($procB.ExitCode -eq 0) {
            throw "$ScenarioLabel HATASI: İkinci eşzamanlı bağlantı (PID=$pidB) reddedilmeliydi fakat başarılı oldu!"
        }

        Write-Host "   [DOĞRULANDI] $ScenarioLabel -> Bağlantı A (PID=$pidA) COMMIT etti, Bağlantı B (PID=$pidB, Lock bekledi) reddedildi (Beklenen SQLSTATE=$ExpectedErrorState)." -ForegroundColor Green
    }
    finally {
        foreach ($p in @($procA, $procB)) {
            if ($null -ne $p) {
                try {
                    if (-not $p.HasExited) {
                        $p.Kill()
                    }
                    $p.Dispose()
                } catch {}
            }
        }
    }
}

# ----------------------------------------------------------------------------
# Ortak Eşzamanlılık Test Verisini Hazırla
# ----------------------------------------------------------------------------
$setupSql = @"
DO `$`$
DECLARE
    v_off_id  BIGINT;
    v_s1_id   BIGINT;
    v_s2_id   BIGINT;
    v_s3_id   BIGINT;
    v_s4_id   BIGINT;
    v_rb_id   BIGINT;
    v_rs_id   BIGINT;
    v_rd_id   BIGINT;
    v_rg_id   BIGINT;
    v_cd_id   BIGINT;
    v_cg_id   BIGINT;
BEGIN
    SELECT id INTO v_off_id FROM public.user_accounts WHERE username = 'yetkili';

    INSERT INTO public.subscribers (
        subscriber_id, full_name, snapshot_date, last_login_at,
        logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
        subscription_started_at, payments_due_last_90d, late_payments_last_90d,
        latest_support_message, subscription_plan
    )
    VALUES
        ('CONC-SUB-01', 'Conc Sub 1', DATE '2026-12-07', TIMESTAMPTZ '2026-11-25T10:00:00Z', 3, 11, 45, DATE '2026-01-15', 3, 1, NULL, 'Premium'),
        ('CONC-SUB-02', 'Conc Sub 2', DATE '2026-12-07', TIMESTAMPTZ '2026-11-22T10:00:00Z', 2, 10, 30, DATE '2026-02-10', 3, 1, NULL, 'Standard'),
        ('CONC-SUB-03', 'Conc Sub 3', DATE '2026-12-07', TIMESTAMPTZ '2026-11-20T10:00:00Z', 1,  9, 20, DATE '2026-03-05', 3, 2, NULL, 'Premium'),
        ('CONC-SUB-04', 'Conc Guide', DATE '2026-12-07', TIMESTAMPTZ '2026-11-24T10:00:00Z', 4, 10, 50, DATE '2026-04-01', 3, 1, NULL, 'Basic');

    SELECT id INTO v_s1_id FROM public.subscribers WHERE subscriber_id = 'CONC-SUB-01';
    SELECT id INTO v_s2_id FROM public.subscribers WHERE subscriber_id = 'CONC-SUB-02';
    SELECT id INTO v_s3_id FROM public.subscribers WHERE subscriber_id = 'CONC-SUB-03';
    SELECT id INTO v_s4_id FROM public.subscribers WHERE subscriber_id = 'CONC-SUB-04';

    -- 1) TC-DB-32a analizi: Kalan bütçe 100.00 TL, iki adet 80.00 TL aday
    INSERT INTO public.analysis_runs (
        run_code, dataset_snapshot_id, status, analyzed_subscriber_count,
        churn_model_name, churn_model_version, selection_algorithm_name, selection_algorithm_version,
        initial_budget_try, initial_support_slots, initiated_by_user_id
    )
    VALUES (
        'RUN-CONC-BUDGET-100', 'SNAP-CONC', 'completed', 2,
        'random_forest_calibrated', '1.0.0', 'value_cost_greedy', '1.1.0',
        100.00, 10, v_off_id
    )
    RETURNING id INTO v_rb_id;

    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status
    )
    VALUES
        (v_rb_id, v_s1_id, 'completed', 0.72000, U&'Y\00FCksek', 'completed', 30.00, U&'D\00FC\015F\00FCk', U&'D\00FC\015F\00FC\015F', 326, U&'Yerle\015Fik', U&'K\0131smen D\00FCzenli', 66.67, 48.00, U&'Destek mesaj\0131 yok'),
        (v_rb_id, v_s2_id, 'completed', 0.69000, U&'Y\00FCksek', 'completed', 32.00, U&'D\00FC\015F\00FCk', U&'D\00FC\015F\00FC\015F', 300, U&'Yerle\015Fik', U&'K\0131smen D\00FCzenli', 66.67, 49.00, U&'Destek mesaj\0131 yok');

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES
        (v_rb_id, v_s1_id, 'retention_discount', 'Discount 80A', 80.00, 0, 0.28000, 220.00, 140.00, 2.7500, 'eligible'),
        (v_rb_id, v_s2_id, 'retention_discount', 'Discount 80B', 80.00, 0, 0.28000, 210.00, 130.00, 2.6250, 'eligible');

    -- 2) TC-DB-32b analizi: Kalan destek kapasitesi 1 slot, iki adet 1 slotluk aday
    INSERT INTO public.analysis_runs (
        run_code, dataset_snapshot_id, status, analyzed_subscriber_count,
        churn_model_name, churn_model_version, selection_algorithm_name, selection_algorithm_version,
        initial_budget_try, initial_support_slots, initiated_by_user_id
    )
    VALUES (
        'RUN-CONC-SLOT-1', 'SNAP-CONC', 'completed', 2,
        'random_forest_calibrated', '1.0.0', 'value_cost_greedy', '1.1.0',
        1000.00, 1, v_off_id
    )
    RETURNING id INTO v_rs_id;

    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status
    )
    VALUES
        (v_rs_id, v_s1_id, 'completed', 0.72000, U&'Y\00FCksek', 'completed', 30.00, U&'D\00FC\015F\00FCk', U&'D\00FC\015F\00FC\015F', 326, U&'Yerle\015Fik', U&'K\0131smen D\00FCzenli', 66.67, 48.00, U&'Destek mesaj\0131 yok'),
        (v_rs_id, v_s2_id, 'completed', 0.69000, U&'Y\00FCksek', 'completed', 32.00, U&'D\00FC\015F\00FCk', U&'D\00FC\015F\00FC\015F', 300, U&'Yerle\015Fik', U&'K\0131smen D\00FCzenli', 66.67, 49.00, U&'Destek mesaj\0131 yok');

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES
        (v_rs_id, v_s1_id, 'technical_support_call', 'Support Call 1A', 50.00, 1, 0.42000, 260.00, 210.00, 5.2000, 'eligible'),
        (v_rs_id, v_s2_id, 'technical_support_call', 'Support Call 1B', 50.00, 1, 0.42000, 250.00, 200.00, 5.0000, 'eligible');

    -- 3) TC-DB-32c analizi: Aynı öneriye iki eşzamanlı onay denemesi
    INSERT INTO public.analysis_runs (
        run_code, dataset_snapshot_id, status, analyzed_subscriber_count,
        churn_model_name, churn_model_version, selection_algorithm_name, selection_algorithm_version,
        initial_budget_try, initial_support_slots, initiated_by_user_id
    )
    VALUES (
        'RUN-CONC-DECISION', 'SNAP-CONC', 'completed', 1,
        'random_forest_calibrated', '1.0.0', 'value_cost_greedy', '1.1.0',
        500.00, 5, v_off_id
    )
    RETURNING id INTO v_rd_id;

    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status
    )
    VALUES
        (v_rd_id, v_s3_id, 'completed', 0.81000, U&'Y\00FCksek', 'completed', 20.00, U&'D\00FC\015F\00FCk', U&'D\00FC\015F\00FC\015F', 277, U&'Yerle\015Fik', U&'D\00FCzensiz', 33.33, 34.00, U&'Destek mesaj\0131 yok');

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_rd_id, v_s3_id, 'vip_retention_bundle', 'VIP Bundle 120',
        120.00, 1, 0.50000, 390.00, 270.00, 3.2500, 'eligible'
    )
    RETURNING id INTO v_cd_id;

    INSERT INTO public.intervention_recommendations (
        analysis_run_id, subscriber_record_id, selected_candidate_id,
        selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
    )
    VALUES (
        v_rd_id, v_s3_id, v_cd_id,
        'Concurrent double-approval protection target', 'value_cost_greedy', FALSE, 270.00
    );

    -- 4) TC-DB-32d analizi: Kaynaksız rehber (guided_reengagement, 0 TL / 0 hak) eşzamanlı karar
    INSERT INTO public.analysis_runs (
        run_code, dataset_snapshot_id, status, analyzed_subscriber_count,
        churn_model_name, churn_model_version, selection_algorithm_name, selection_algorithm_version,
        initial_budget_try, initial_support_slots, initiated_by_user_id
    )
    VALUES (
        'RUN-CONC-GUIDE-ZERO', 'SNAP-CONC', 'completed', 1,
        'LogisticRegression', '1.0.0', 'value_cost_greedy', '1.1.0',
        500.00, 5, v_off_id
    )
    RETURNING id INTO v_rg_id;

    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status
    )
    VALUES
        (v_rg_id, v_s4_id, 'completed', 0.38000, 'Orta', 'completed', 44.00, 'Orta', U&'D\00FC\015F\00FC\015F', 250, U&'Yerle\015Fik', U&'K\0131smen D\00FCzenli', 66.67, 51.00, U&'Destek mesaj\0131 yok');

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_rg_id, v_s4_id, 'guided_reengagement', 'Zero Cost Guide',
        0.00, 0, 0.08000, 36.00, 34.00, 17.0000, 'eligible'
    )
    RETURNING id INTO v_cg_id;

    INSERT INTO public.intervention_recommendations (
        analysis_run_id, subscriber_record_id, selected_candidate_id,
        selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
    )
    VALUES (
        v_rg_id, v_s4_id, v_cg_id,
        'Concurrent zero-resource guide target', 'value_cost_greedy', FALSE, 34.00
    );
END `$`$;
"@
Invoke-SqlBlock -SqlContent $setupSql

# Kimlikleri oku
$runBudgetId = Invoke-ScalarQuery -Sql "SELECT id FROM public.analysis_runs WHERE run_code = 'RUN-CONC-BUDGET-100';"
$candB1 = Invoke-ScalarQuery -Sql "SELECT c.id FROM public.intervention_candidates c JOIN public.subscribers s ON s.id = c.subscriber_record_id WHERE c.analysis_run_id = $runBudgetId AND s.subscriber_id = 'CONC-SUB-01';"
$sub1Id = Invoke-ScalarQuery -Sql "SELECT id FROM public.subscribers WHERE subscriber_id = 'CONC-SUB-01';"
$candB2 = Invoke-ScalarQuery -Sql "SELECT c.id FROM public.intervention_candidates c JOIN public.subscribers s ON s.id = c.subscriber_record_id WHERE c.analysis_run_id = $runBudgetId AND s.subscriber_id = 'CONC-SUB-02';"
$sub2Id = Invoke-ScalarQuery -Sql "SELECT id FROM public.subscribers WHERE subscriber_id = 'CONC-SUB-02';"

# --- TC-DB-32a: 100 TL kalan bütçede 2 x 80 TL eşzamanlı rezervasyon ---
$stmtBudgetA = "INSERT INTO public.intervention_recommendations (analysis_run_id, subscriber_record_id, selected_candidate_id, selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try) VALUES ($runBudgetId, $sub1Id, $candB1, 'Concurrent 80 TL A', 'value_cost_greedy', FALSE, 140.00);"
$stmtBudgetB = "INSERT INTO public.intervention_recommendations (analysis_run_id, subscriber_record_id, selected_candidate_id, selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try) VALUES ($runBudgetId, $sub2Id, $candB2, 'Concurrent 80 TL B', 'value_cost_greedy', FALSE, 130.00);"

Invoke-TwoConnectionRace -ScenarioLabel "TC-DB-32a (100 TL Butcede 2x80 TL Eszamanli Rezervasyon)" `
    -StatementA $stmtBudgetA -StatementB $stmtBudgetB -ExpectedErrorState "23514"

$budgetCheck = Invoke-ScalarQuery -Sql "SELECT (SELECT COUNT(*) FROM public.intervention_recommendations WHERE analysis_run_id = $runBudgetId) || '|' || reserved_budget_try || '|' || remaining_budget_try FROM public.analysis_runs WHERE id = $runBudgetId;"
if ($budgetCheck -ne "1|80.00|20.00") {
    throw "TC-DB-32a SONUÇ HATASI: Beklenen '1|80.00|20.00', gözlenen '$budgetCheck'!"
}

# --- TC-DB-32b: 1 kalan destek kapasitesinde 2 x 1 slot eşzamanlı rezervasyon ---
$runSlotId = Invoke-ScalarQuery -Sql "SELECT id FROM public.analysis_runs WHERE run_code = 'RUN-CONC-SLOT-1';"
$candS1 = Invoke-ScalarQuery -Sql "SELECT id FROM public.intervention_candidates WHERE analysis_run_id = $runSlotId AND subscriber_record_id = $sub1Id;"
$candS2 = Invoke-ScalarQuery -Sql "SELECT id FROM public.intervention_candidates WHERE analysis_run_id = $runSlotId AND subscriber_record_id = $sub2Id;"

$stmtSlotA = "INSERT INTO public.intervention_recommendations (analysis_run_id, subscriber_record_id, selected_candidate_id, selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try) VALUES ($runSlotId, $sub1Id, $candS1, 'Concurrent 1 Slot A', 'value_cost_greedy', FALSE, 210.00);"
$stmtSlotB = "INSERT INTO public.intervention_recommendations (analysis_run_id, subscriber_record_id, selected_candidate_id, selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try) VALUES ($runSlotId, $sub2Id, $candS2, 'Concurrent 1 Slot B', 'value_cost_greedy', FALSE, 200.00);"

Invoke-TwoConnectionRace -ScenarioLabel "TC-DB-32b (1 Destek Slotunda 2x1 Slot Eszamanli Rezervasyon)" `
    -StatementA $stmtSlotA -StatementB $stmtSlotB -ExpectedErrorState "23514"

$slotCheck = Invoke-ScalarQuery -Sql "SELECT (SELECT COUNT(*) FROM public.intervention_recommendations WHERE analysis_run_id = $runSlotId) || '|' || reserved_support_slots || '|' || remaining_support_slots FROM public.analysis_runs WHERE id = $runSlotId;"
if ($slotCheck -ne "1|1|0") {
    throw "TC-DB-32b SONUÇ HATASI: Beklenen '1|1|0', gözlenen '$slotCheck'!"
}

# --- TC-DB-32c: Aynı öneriye 2 ayrı bağlantıdan eşzamanlı onay ---
$runDecId = Invoke-ScalarQuery -Sql "SELECT id FROM public.analysis_runs WHERE run_code = 'RUN-CONC-DECISION';"
$recDecId = Invoke-ScalarQuery -Sql "SELECT id FROM public.intervention_recommendations WHERE analysis_run_id = $runDecId;"
$officerId = Invoke-ScalarQuery -Sql "SELECT id FROM public.user_accounts WHERE username = 'yetkili';"

$stmtApproveA = "INSERT INTO public.intervention_decisions (recommendation_id, decided_by_user_id, decision, decision_reason) VALUES ($recDecId, $officerId, 'approved', 'Concurrent Approval A');"
$stmtApproveB = "INSERT INTO public.intervention_decisions (recommendation_id, decided_by_user_id, decision, decision_reason) VALUES ($recDecId, $officerId, 'approved', 'Concurrent Approval B');"

Invoke-TwoConnectionRace -ScenarioLabel "TC-DB-32c (Ayni Oneriye Eszamanli Cift Onay)" `
    -StatementA $stmtApproveA -StatementB $stmtApproveB -ExpectedErrorState "23505"

$decCheck = Invoke-ScalarQuery -Sql "SELECT (SELECT COUNT(*) FROM public.intervention_decisions WHERE recommendation_id = $recDecId) || '|' || reserved_budget_try || '|' || consumed_budget_try || '|' || consumed_support_slots FROM public.analysis_runs WHERE id = $runDecId;"
if ($decCheck -ne "1|0.00|120.00|1") {
    throw "TC-DB-32c SONUÇ HATASI: Beklenen '1|0.00|120.00|1', gözlenen '$decCheck'!"
}

# --- TC-DB-32d: Kaynaksız rehber (0 TL / 0 hak) önerisine 2 ayrı bağlantıdan eşzamanlı karar (T5) ---
$runGuideId = Invoke-ScalarQuery -Sql "SELECT id FROM public.analysis_runs WHERE run_code = 'RUN-CONC-GUIDE-ZERO';"
$recGuideId = Invoke-ScalarQuery -Sql "SELECT id FROM public.intervention_recommendations WHERE analysis_run_id = $runGuideId;"

$stmtGuideA = "INSERT INTO public.intervention_decisions (recommendation_id, decided_by_user_id, decision, decision_reason) VALUES ($recGuideId, $officerId, 'approved', 'Concurrent Guide Approval A');"
$stmtGuideB = "INSERT INTO public.intervention_decisions (recommendation_id, decided_by_user_id, decision, decision_reason) VALUES ($recGuideId, $officerId, 'rejected', 'Concurrent Guide Reject B');"

Invoke-TwoConnectionRace -ScenarioLabel "TC-DB-32d (Kaynaksiz Rehberde Eszamanli Karar Yarisi)" `
    -StatementA $stmtGuideA -StatementB $stmtGuideB -ExpectedErrorState "23505"

$guideCheck = Invoke-ScalarQuery -Sql "SELECT (SELECT COUNT(*) FROM public.intervention_decisions WHERE recommendation_id = $recGuideId) || '|' || (SELECT decision FROM public.intervention_decisions WHERE recommendation_id = $recGuideId) || '|' || (SELECT resource_status FROM public.intervention_recommendations WHERE id = $recGuideId) || '|' || consumed_budget_try || '|' || consumed_support_slots FROM public.analysis_runs WHERE id = $runGuideId;"
if ($guideCheck -ne "1|approved|none|0.00|0") {
    throw "TC-DB-32d SONUÇ HATASI: Beklenen '1|approved|none|0.00|0', gözlenen '$guideCheck'!"
}

Write-Host "[GEÇTİ] TC-DB-32: İki ayrı eşzamanlı PostgreSQL bağlantısıyla bütçe (32a), destek kapasitesi (32b), ücretli çift onay (32c) ve kaynaksız rehber çift karar (32d) koruması doğrulandı." -ForegroundColor Green
