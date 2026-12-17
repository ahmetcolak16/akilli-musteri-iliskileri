-- ============================================================================
-- BMT-315 Akıllı Müşteri İlişkileri
-- Dosya: database/06_verify_workflow_and_constraints.sql
-- Sorumlu: Talha Baloğlu (feat/db-schema)
-- Açıklama: Yeni Ar-Ge yönü, TEYDEB raporu ve PR son inceleme geri bildirimleri
--           kapsamındaki analiz, çok seçenekli müdahale, bütçe/kapasite kilidi,
--           yetkili karar geçmişi, onaylı takip sonuçları ve Ar-Ge deney
--           tablolarının doğrulama testleri:
--   - TC-DB-17: Aynı aboneye aynı analizde iki müdahale seçilmesinin engellenmesi
--               (17a: aynı kayıt; 17b: aynı subscriber_id'ye sahip farklı tarihli kayıt)
--   - TC-DB-18: Aynı abonenin farklı analizlerde değerlendirilebilmesi ve geçmişin korunması
--   - TC-DB-19: Var olmayan aboneye analiz sonucu eklenememesi
--   - TC-DB-20: Başka aboneye/analize ait veya uygunsuz alternatifin seçilememesi + no_intervention
--   - TC-DB-21: Negatif değerlerin ve bütçe/kapasite aşımının engellenmesi (per_analysis + global_pool)
--   - TC-DB-22: Aynı müdahalenin iki kez onaylanamaması, çift kaynak tüketimi ve eski öneri onayı engeli
--   - TC-DB-23: Onay/ret geçmişinin korunması (DELETE/UPDATE engeli) ve onaylı müdahale sonuçları
--   - TC-DB-24: Geri alınan kararların tutarlılığı ve kaynakların serbest bırakılması
--   - TC-DB-25: Analiz bileşen hatalarında NULL vs 0 ayrımı ve yarım kayıt kalmaması
--   - TC-DB-26: Kanonik Ar-Ge algoritmalarının deney sonuçlarının karışmaması ve silinemezliği
--   - TC-DB-29: Alp'in gerçek Ar-Ge deney çıktılarıyla (optimization_benchmark.json) uyumluluk testi
--   - TC-DB-30: Reddedilen/onaysız müdahalelere sonuç atanamaması ve geri almada istatistik tutarlılığı
--   - TC-DB-31: Karar geri alma işleminde yetkisiz rol ve pasif kullanıcı engeli
-- Not: Sınırlı yetkili `akilli_musteri_app` hesabıyla çalıştırılır.
--      Tüm test verisi `BEGIN ... ROLLBACK` bloğu içinde izole çalışır.
-- ============================================================================

\set ON_ERROR_STOP on
SET client_encoding = 'UTF8';
SET TIME ZONE 'UTC';

BEGIN;

DO $$
DECLARE
    v_a001_id          BIGINT;
    v_a001_prev_id     BIGINT;
    v_sub2_id          BIGINT;
    v_sub3_id          BIGINT;
    v_sub4_id          BIGINT;
    v_sub5_id          BIGINT;
    v_admin_id         BIGINT;
    v_officer_id       BIGINT;
    v_inactive_off_id  BIGINT;

    v_run1_id          BIGINT;
    v_run2_id          BIGINT;
    v_run3_id          BIGINT;

    v_cand_r1_disc     BIGINT;
    v_cand_r1_call     BIGINT;
    v_cand_r1_prev     BIGINT;
    v_cand_r2_a001     BIGINT;
    v_cand_r2_s2_inel  BIGINT;
    v_cand_r2_s2_overb BIGINT;
    v_cand_r2_s2_overs BIGINT;
    v_cand_r2_s2_ok    BIGINT;
    v_cand_r2_s3_none  BIGINT;
    v_cand_r2_s5_pend  BIGINT;
    v_cand_r3_s4_overg BIGINT;

    v_rec_r1_a001      BIGINT;
    v_rec_r2_a001      BIGINT;
    v_rec_r2_s2        BIGINT;
    v_rec_r2_s3        BIGINT;
    v_rec_r2_s5        BIGINT;

    v_dec_a001_1       BIGINT;
    v_dec_a001_2       BIGINT;
    v_dec_a001_3       BIGINT;
    v_dec_s2_rej       BIGINT;
    v_dec_s3_app       BIGINT;
    v_out_a001_1       BIGINT;
    v_out_a001_2       BIGINT;
    v_exp_run_id       BIGINT;
    v_alp_exp_id       BIGINT;

    v_run_row          RECORD;
    v_rec_row          RECORD;
    v_set_row          RECORD;
    v_out_row          RECORD;
    v_stat_row         RECORD;
    v_cnt              BIGINT;
    v_constraint       TEXT;
    v_best_algo        TEXT;
BEGIN
    -- Ön koşul: A001 ve varsayılan kullanıcı hesapları mevcut olmalı
    SELECT id INTO v_a001_id
    FROM public.subscribers
    WHERE subscriber_id = 'A001' AND snapshot_date = DATE '2026-12-07';

    IF NOT FOUND THEN
        RAISE EXCEPTION 'ÖN KOŞUL HATASI: A001 kaydı bulunamadı. Önce 03_seed_a001.sql çalıştırılmalıdır.';
    END IF;

    SELECT id INTO v_admin_id   FROM public.user_accounts WHERE username = 'admin';
    SELECT id INTO v_officer_id FROM public.user_accounts WHERE username = 'yetkili';

    IF v_admin_id IS NULL OR v_officer_id IS NULL THEN
        RAISE EXCEPTION 'ÖN KOŞUL HATASI: Varsayılan admin/yetkili hesapları bulunamadı (V001).';
    END IF;

    -- A001 abonesi için farklı tarihli (2026-11-07) ikinci bir anlık görüntü kaydı ekle (TC-DB-17b için)
    INSERT INTO public.subscribers (
        subscriber_id, full_name, snapshot_date, last_login_at,
        logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
        subscription_started_at, payments_due_last_90d, late_payments_last_90d,
        latest_support_message, subscription_plan
    )
    VALUES (
        'A001', 'Deniz Örnek', DATE '2026-11-07', TIMESTAMPTZ '2026-11-05T14:00:00Z',
        12, 14, 240, DATE '2026-03-10', 3, 0,
        NULL, 'Premium'
    )
    RETURNING id INTO v_a001_prev_id;

    -- Test senaryoları için ek sentetik abone kayıtları oluştur (ROLLBACK ile geri alınır)
    INSERT INTO public.subscribers (
        subscriber_id, full_name, snapshot_date, last_login_at,
        logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
        subscription_started_at, payments_due_last_90d, late_payments_last_90d,
        latest_support_message, subscription_plan
    )
    VALUES (
        'WF-SUB-02', 'Bütçe Test Abonesi', DATE '2026-12-07', TIMESTAMPTZ '2026-11-20T10:00:00Z',
        2, 10, 35, DATE '2026-02-01', 3, 2,
        'Fiyat yüksek geliyor, aboneliğimi iptal etmeyi düşünüyorum.', 'Standard'
    )
    RETURNING id INTO v_sub2_id;

    INSERT INTO public.subscribers (
        subscriber_id, full_name, snapshot_date, last_login_at,
        logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
        subscription_started_at, payments_due_last_90d, late_payments_last_90d,
        latest_support_message, subscription_plan
    )
    VALUES (
        'WF-SUB-03', 'Düşük Risk Abonesi', DATE '2026-12-07', TIMESTAMPTZ '2026-12-06T18:00:00Z',
        18, 16, 420, DATE '2025-05-15', 0, 0,
        NULL, 'Basic'
    )
    RETURNING id INTO v_sub3_id;

    INSERT INTO public.subscribers (
        subscriber_id, full_name, snapshot_date, last_login_at,
        logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
        subscription_started_at, payments_due_last_90d, late_payments_last_90d,
        latest_support_message, subscription_plan
    )
    VALUES (
        'WF-SUB-04', 'Ortak Havuz Test Abonesi', DATE '2026-12-07', TIMESTAMPTZ '2026-11-05T12:00:00Z',
        0, 6, 0, DATE '2026-04-10', 3, 1,
        'Uygulama sürekli donuyor.', 'Premium'
    )
    RETURNING id INTO v_sub4_id;

    INSERT INTO public.subscribers (
        subscriber_id, full_name, snapshot_date, last_login_at,
        logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
        subscription_started_at, payments_due_last_90d, late_payments_last_90d,
        latest_support_message, subscription_plan
    )
    VALUES (
        'WF-SUB-05', 'Onay Bekleyen Test Abonesi', DATE '2026-12-07', TIMESTAMPTZ '2026-11-25T09:00:00Z',
        3, 9, 50, DATE '2026-05-01', 3, 1,
        'Son güncellemeden sonra hız düştü.', 'Basic'
    )
    RETURNING id INTO v_sub5_id;

    -- ========================================================================
    -- TC-DB-17: Aynı aboneye aynı analizde iki müdahale seçilmesinin engellenmesi
    --           (17a: aynı subscriber_record_id; 17b: aynı subscriber_id, farklı tarih)
    -- ========================================================================
    INSERT INTO public.analysis_runs (
        run_code, dataset_snapshot_id, status, started_at, completed_at, elapsed_ms,
        analyzed_subscriber_count, churn_model_name, churn_model_version, laya_model_version,
        selection_algorithm_name, selection_algorithm_version,
        initial_budget_try, initial_support_slots, initiated_by_user_id
    )
    VALUES (
        'RUN-TEST-001', 'SNAP-2026-12-07', 'completed',
        TIMESTAMPTZ '2026-12-15T10:00:00Z', TIMESTAMPTZ '2026-12-15T10:00:02Z', 2150,
        2, 'random_forest_calibrated', '1.0.0', 'convaiinnovations/laya-multilingual@1720e3e',
        'legacy_risk_rule', '1.0.0',
        500.00, 3, v_officer_id
    )
    RETURNING id INTO v_run1_id;

    -- A001'in hem 2026-12-07 hem de 2026-11-07 tarihli kayıtları aynı analizde incelenmiş olsun
    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level, primary_risk_signal,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status, support_message_category, cancellation_intent, laya_confidence_score
    )
    VALUES
        (
            v_run1_id, v_a001_id,
            'completed', 0.68420, 'Yüksek', 'Giriş sıklığında %66 düşüş',
            'completed', 38.50, 'Düşük', 'Düşüş',
            272, 'Yerleşik',
            'Kısmen Düzenli', 66.67, 54.20,
            'Destek mesajı yok', NULL, NULL, NULL
        ),
        (
            v_run1_id, v_a001_prev_id,
            'completed', 0.34000, 'Orta', 'Önceki dönem izleme kaydı',
            'completed', 70.00, 'Yüksek', 'İstikrarlı',
            242, 'Gelişen',
            'Düzenli', 100.00, 78.00,
            'Destek mesajı yok', NULL, NULL, NULL
        );

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run1_id, v_a001_id, 'retention_discount', 'Özel Tutundurma İndirimi (%20 - 1 Ay)',
        210.00, 0, 0.24000, 520.00, 310.00, 2.4762, 'eligible'
    )
    RETURNING id INTO v_cand_r1_disc;

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run1_id, v_a001_id, 'vip_retention_bundle', 'Özel Müşteri Temsilcisi Görüşmesi + %15 İndirim',
        320.00, 1, 0.36000, 780.00, 460.00, 2.4375, 'eligible'
    )
    RETURNING id INTO v_cand_r1_call;

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run1_id, v_a001_prev_id, 'guided_reengagement', 'Kişiselleştirilmiş Kullanım Rehberi ve Hatırlatma',
        0.00, 0, 0.08000, 45.00, 43.00, 21.5000, 'eligible'
    )
    RETURNING id INTO v_cand_r1_prev;

    INSERT INTO public.intervention_recommendations (
        analysis_run_id, subscriber_record_id, selected_candidate_id,
        selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
    )
    VALUES (
        v_run1_id, v_a001_id, v_cand_r1_disc,
        'Eski kural motoru yüksek riskli güncel A001 kaydına indirim atadı.',
        'legacy_risk_rule', FALSE, 310.00
    )
    RETURNING id INTO v_rec_r1_a001;

    -- 17a) Aynı analizde aynı subscriber_record_id için ikinci öneri denemesi -> engellenmeli
    BEGIN
        INSERT INTO public.intervention_recommendations (
            analysis_run_id, subscriber_record_id, selected_candidate_id,
            selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
        )
        VALUES (
            v_run1_id, v_a001_id, v_cand_r1_call,
            'Aynı analizde aynı kayda ikinci öneri denemesi reddedilmelidir.',
            'legacy_risk_rule', FALSE, 460.00
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Aynı analizde aynı abone kaydına ikinci müdahale seçilebildi!';
    EXCEPTION
        WHEN unique_violation THEN
            GET STACKED DIAGNOSTICS v_constraint = CONSTRAINT_NAME;
            IF v_constraint <> 'uq_recommendations_one_per_run_subscriber' THEN
                RAISE EXCEPTION 'TC-DB-17a yanlış kısıt: %', v_constraint;
            END IF;
    END;

    -- 17b) Aynı analizde FARKLI snapshot_date kaydına (2026-11-07) sahip AYNI subscriber_id ('A001')
    --      için ikinci müdahale seçme denemesi -> uq_recommendations_one_per_run_logical_subscriber ile engellenmeli!
    BEGIN
        INSERT INTO public.intervention_recommendations (
            analysis_run_id, subscriber_record_id, selected_candidate_id,
            selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
        )
        VALUES (
            v_run1_id, v_a001_prev_id, v_cand_r1_prev,
            'Aynı analizde A001 abonesinin eski tarihli kaydına ikinci müdahale atanamaz.',
            'legacy_risk_rule', FALSE, 43.00
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Aynı analizde aynı subscriber_id (A001) farklı tarihli kaydına ikinci müdahale seçilebildi!';
    EXCEPTION
        WHEN unique_violation THEN
            GET STACKED DIAGNOSTICS v_constraint = CONSTRAINT_NAME;
            IF v_constraint <> 'uq_recommendations_one_per_run_logical_subscriber' THEN
                RAISE EXCEPTION 'TC-DB-17b yanlış kısıt: %', v_constraint;
            END IF;
    END;

    -- Reddedilen denemelerden sonra ilk önerinin güncel ve rezerve olarak korunduğunu doğrula
    SELECT is_current, resource_status, subscriber_id INTO v_rec_row
    FROM public.intervention_recommendations
    WHERE id = v_rec_r1_a001;

    IF NOT v_rec_row.is_current OR v_rec_row.resource_status <> 'reserved' OR v_rec_row.subscriber_id <> 'A001' THEN
        RAISE EXCEPTION 'TC-DB-17 HATASI: İlk geçerli önerinin durumu bozuldu! (%)', v_rec_row;
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-17: Aynı analizde hem aynı kayıt (17a) hem farklı tarihli aynı subscriber_id=A001 kaydı (17b: %) için ikinci müdahale seçimi engellendi.', v_constraint;

    -- ========================================================================
    -- TC-DB-18: Aynı abonenin farklı analizlerde değerlendirilebilmesi,
    --           önceki geçmişin korunması ve eski önerinin güncelliğini yitirmesi
    -- ========================================================================
    INSERT INTO public.analysis_runs (
        run_code, dataset_snapshot_id, status, started_at, completed_at, elapsed_ms,
        analyzed_subscriber_count, churn_model_name, churn_model_version, laya_model_version,
        selection_algorithm_name, selection_algorithm_version,
        initial_budget_try, initial_support_slots, initiated_by_user_id
    )
    VALUES (
        'RUN-TEST-002', 'SNAP-2026-12-07', 'completed',
        TIMESTAMPTZ '2026-12-15T11:00:00Z', TIMESTAMPTZ '2026-12-15T11:00:03Z', 2480,
        4, 'random_forest_calibrated', '1.0.0', 'convaiinnovations/laya-multilingual@1720e3e',
        'value_cost_greedy', '1.1.0',
        600.00, 4, v_officer_id
    )
    RETURNING id INTO v_run2_id;

    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level, primary_risk_signal,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status, support_message_category, cancellation_intent, laya_confidence_score
    )
    VALUES (
        v_run2_id, v_a001_id,
        'completed', 0.68420, 'Yüksek', 'Giriş sıklığında %66 düşüş',
        'completed', 38.50, 'Düşük', 'Düşüş',
        272, 'Yerleşik',
        'Kısmen Düzenli', 66.67, 54.20,
        'Destek mesajı yok', NULL, NULL, NULL
    );

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run2_id, v_a001_id, 'vip_retention_bundle', 'Özel Müşteri Temsilcisi Görüşmesi + %15 İndirim',
        320.00, 1, 0.36000, 780.00, 460.00, 2.4375, 'eligible'
    )
    RETURNING id INTO v_cand_r2_a001;

    INSERT INTO public.intervention_recommendations (
        analysis_run_id, subscriber_record_id, selected_candidate_id,
        selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
    )
    VALUES (
        v_run2_id, v_a001_id, v_cand_r2_a001,
        'Çok seçenekli değer/maliyet sıralaması (value_cost_greedy) en yüksek net faydalı VIP paketini seçti.',
        'value_cost_greedy', FALSE, 460.00
    )
    RETURNING id INTO v_rec_r2_a001;

    SELECT COUNT(*) INTO v_cnt
    FROM public.intervention_recommendations
    WHERE subscriber_id = 'A001' AND analysis_run_id IN (v_run1_id, v_run2_id);

    IF v_cnt <> 2 THEN
        RAISE EXCEPTION 'TC-DB-18 HATASI: A001 için 2 farklı analiz önerisi geçmişte korunmadı (adet=%)!', v_cnt;
    END IF;

    SELECT is_current, superseded_at, resource_status INTO v_rec_row
    FROM public.intervention_recommendations
    WHERE id = v_rec_r1_a001;

    IF v_rec_row.is_current OR v_rec_row.superseded_at IS NULL OR v_rec_row.resource_status <> 'released' THEN
        RAISE EXCEPTION 'TC-DB-18 HATASI: Eski öneri düşürülmedi veya kaynağı bırakılmadı! (%)', v_rec_row;
    END IF;

    SELECT reserved_budget_try, remaining_budget_try INTO v_run_row
    FROM public.analysis_runs
    WHERE id = v_run1_id;

    IF v_run_row.reserved_budget_try <> 0.00 OR v_run_row.remaining_budget_try <> 500.00 THEN
        RAISE EXCEPTION 'TC-DB-18 HATASI: Eski analizin rezerve bütçesi serbest kalmadı! (%)', v_run_row;
    END IF;

    BEGIN
        UPDATE public.intervention_recommendations
        SET is_current = TRUE, superseded_at = NULL
        WHERE id = v_rec_r1_a001;
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Güncelliğini yitirmiş öneri tekrar aktif edilebildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    RAISE NOTICE '[GEÇTİ] TC-DB-18: Aynı abone farklı analizde tekrar değerlendirildi; önceki analiz/öneri geçmişi korundu, eski öneri is_current=false ve released yapıldı.';

    -- ========================================================================
    -- TC-DB-19: Var olmayan aboneye analiz sonucu eklenememesi
    -- ========================================================================
    BEGIN
        INSERT INTO public.analysis_results (
            analysis_run_id, subscriber_record_id,
            churn_status, churn_probability, risk_level,
            loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
            subscription_tenure_days, subscription_tenure_level,
            payment_regularity_status, payment_regularity_score, combined_loyalty_score,
            support_analysis_status
        )
        VALUES (
            v_run2_id, -999999,
            'completed', 0.25000, 'Düşük',
            'completed', 75.00, 'Yüksek', 'İstikrarlı',
            180, 'Gelişen',
            'Düzenli', 100.00, 82.00,
            'Destek mesajı yok'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Var olmayan aboneye analiz sonucu eklenebildi!';
    EXCEPTION
        WHEN foreign_key_violation THEN
            RAISE NOTICE '[GEÇTİ] TC-DB-19: Var olmayan aboneye analiz sonucu eklenmesi foreign_key_violation ile engellendi.';
    END;

    -- ========================================================================
    -- TC-DB-20: Başka aboneye veya başka analize ait alternatifin seçilememesi,
    --           uygun olmayan alternatif engeli ve müdahale yapılmaması seçeneği
    -- ========================================================================
    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level, primary_risk_signal,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status, support_message_category, cancellation_intent, laya_confidence_score
    )
    VALUES
        (
            v_run2_id, v_sub2_id,
            'completed', 0.79500, 'Yüksek', 'İptal niyeti içeren mesaj ve geciken ödemeler',
            'completed', 22.00, 'Düşük', 'Düşüş',
            309, 'Yerleşik',
            'Düzensiz', 33.33, 35.10,
            'Sınıflandırıldı', 'İptal Talebi', 'Evet', 0.91400
        ),
        (
            v_run2_id, v_sub3_id,
            'completed', 0.04200, 'Düşük', 'Düzenli yüksek kullanım',
            'completed', 92.00, 'Yüksek', 'Artış',
            571, 'Uzun Süreli',
            'Veri yok', NULL, 90.50,
            'Destek mesajı yok', NULL, NULL, NULL
        ),
        (
            v_run2_id, v_sub5_id,
            'completed', 0.41000, 'Orta', 'Kullanım sıklığında azalma',
            'completed', 48.00, 'Orta', 'Düşüş',
            220, 'Gelişen',
            'Kısmen Düzenli', 66.67, 55.00,
            'Sınıflandırıldı', 'Teknik Sorun', 'Hayır', 0.84200
        );

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score,
        eligibility_status, non_selection_reason
    )
    VALUES (
        v_run2_id, v_sub2_id, 'annual_upgrade_only_basic', 'Yalnızca Basic Pakete Özel Yıllık Teklif',
        120.00, 0, 0.15000, 260.00, 140.00, 2.1667,
        'ineligible', 'Abone Standard pakette olduğu için uygun değil.'
    )
    RETURNING id INTO v_cand_r2_s2_inel;

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score,
        eligibility_status, non_selection_reason
    )
    VALUES (
        v_run2_id, v_sub2_id, 'heavy_bundle_credit', 'Yüksek Tutarlı Paket Kredisi',
        350.00, 1, 0.42000, 820.00, 470.00, 2.3429,
        'eligible', 'Kalan bütçe (280 TL) sınırı nedeniyle elendi.'
    )
    RETURNING id INTO v_cand_r2_s2_overb;

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score,
        eligibility_status, non_selection_reason
    )
    VALUES (
        v_run2_id, v_sub2_id, 'intensive_onboarding_team', '4 Temsilci Seanslı Yoğun Destek',
        100.00, 4, 0.31000, 510.00, 410.00, 5.1000,
        'eligible', 'Kalan destek kapasitesi (3 slot) sınırı nedeniyle elendi.'
    )
    RETURNING id INTO v_cand_r2_s2_overs;

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run2_id, v_sub2_id, 'flexible_payment_plan', 'Esnek Ödeme Planı ve Fatura Desteği',
        180.00, 1, 0.30000, 560.00, 380.00, 3.1111, 'eligible'
    )
    RETURNING id INTO v_cand_r2_s2_ok;

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run2_id, v_sub3_id, 'no_intervention', 'Müdahale Yapılmaması (İzleme)',
        0.00, 0, 0.00000, 0.00, 0.00, 0.0000, 'eligible'
    )
    RETURNING id INTO v_cand_r2_s3_none;

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run2_id, v_sub5_id, 'guided_reengagement', 'Kişiselleştirilmiş Kullanım Rehberi ve Hatırlatma',
        0.00, 0, 0.08000, 42.00, 40.00, 20.0000, 'eligible'
    )
    RETURNING id INTO v_cand_r2_s5_pend;

    -- 20a) Başka aboneye ait alternatifi seçme denemesi -> engellenmeli
    BEGIN
        INSERT INTO public.intervention_recommendations (
            analysis_run_id, subscriber_record_id, selected_candidate_id,
            selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
        )
        VALUES (
            v_run2_id, v_sub2_id, v_cand_r2_a001,
            'Başka abonenin alternatifi seçilememeli.',
            'value_cost_greedy', FALSE, 460.00
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Başka aboneye ait alternatif seçilebildi!';
    EXCEPTION
        WHEN foreign_key_violation THEN NULL;
    END;

    -- 20b) Başka analize ait alternatifi seçme denemesi -> engellenmeli
    BEGIN
        INSERT INTO public.intervention_recommendations (
            analysis_run_id, subscriber_record_id, selected_candidate_id,
            selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
        )
        VALUES (
            v_run2_id, v_sub2_id, v_cand_r1_disc,
            'Başka analize ait alternatif seçilememeli.',
            'value_cost_greedy', FALSE, 310.00
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Başka analize ait alternatif seçilebildi!';
    EXCEPTION
        WHEN foreign_key_violation THEN NULL;
    END;

    -- 20c) Uygun olmayan ('ineligible') alternatifi seçme denemesi -> engellenmeli
    BEGIN
        INSERT INTO public.intervention_recommendations (
            analysis_run_id, subscriber_record_id, selected_candidate_id,
            selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
        )
        VALUES (
            v_run2_id, v_sub2_id, v_cand_r2_s2_inel,
            'Uygunsuz alternatif seçilememeli.',
            'value_cost_greedy', FALSE, 140.00
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Uygun olmayan (ineligible) alternatif seçilebildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- 20d) Müdahale yapılmaması ('no_intervention') seçeneği 0 kaynakla kaydedilebilmeli
    INSERT INTO public.intervention_recommendations (
        analysis_run_id, subscriber_record_id, selected_candidate_id,
        selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
    )
    VALUES (
        v_run2_id, v_sub3_id, v_cand_r2_s3_none,
        'Düşük ayrılma olasılığı nedeniyle kaynak tüketen müdahale önerilmedi.',
        'value_cost_greedy', FALSE, 0.00
    )
    RETURNING id INTO v_rec_r2_s3;

    -- Onay bekleyen ('Beklemede') test önerisi (TC-DB-30 için)
    INSERT INTO public.intervention_recommendations (
        analysis_run_id, subscriber_record_id, selected_candidate_id,
        selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
    )
    VALUES (
        v_run2_id, v_sub5_id, v_cand_r2_s5_pend,
        'Sıfır maliyetli kullanım rehberi önerildi.',
        'value_cost_greedy', FALSE, 40.00
    )
    RETURNING id INTO v_rec_r2_s5;

    SELECT allocated_budget_try, allocated_support_slots, resource_status INTO v_rec_row
    FROM public.intervention_recommendations
    WHERE id = v_rec_r2_s3;

    IF v_rec_row.allocated_budget_try <> 0.00 OR v_rec_row.allocated_support_slots <> 0 OR v_rec_row.resource_status <> 'none' THEN
        RAISE EXCEPTION 'TC-DB-20 HATASI: no_intervention önerisi sıfır kaynak/none durumunda değil! (%)', v_rec_row;
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-20: Başka aboneye/analize ait ve uygunsuz alternatif seçimi engellendi; no_intervention seçeneği doğrulandı.';

    -- ========================================================================
    -- TC-DB-21: Negatif bütçe/kapasite/maliyet ve bütçe-kapasite aşımının
    --           engellenmesi (hem analiz bazlı hem ortak havuz global_pool modunda)
    -- ========================================================================
    BEGIN
        INSERT INTO public.analysis_runs (
            dataset_snapshot_id, churn_model_name, churn_model_version,
            selection_algorithm_name, selection_algorithm_version,
            initial_budget_try, initial_support_slots
        )
        VALUES ('SNAP-NEG', 'rf', '1.0', 'value_cost_greedy', '1.0', -100.00, 5);
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Negatif başlangıç bütçesi kabul edildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    BEGIN
        INSERT INTO public.analysis_runs (
            dataset_snapshot_id, churn_model_name, churn_model_version,
            selection_algorithm_name, selection_algorithm_version,
            initial_budget_try, initial_support_slots
        )
        VALUES ('SNAP-NEG', 'rf', '1.0', 'value_cost_greedy', '1.0', 100.00, -1);
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Negatif destek kapasitesi kabul edildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    BEGIN
        INSERT INTO public.intervention_candidates (
            analysis_run_id, subscriber_record_id, offer_code, offer_type,
            estimated_cost_try, support_slots_required,
            expected_economic_benefit_try, expected_net_benefit_try
        )
        VALUES (v_run2_id, v_sub2_id, 'neg_cost_offer', 'Hatalı Negatif Teklif', -15.00, 0, 100.00, 115.00);
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Negatif müdahale maliyeti kabul edildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- Analiz bütçesi aşımı engeli (Run 2 kalan bütçe: 600 - 320 = 280 TL; aday: 350 TL)
    BEGIN
        INSERT INTO public.intervention_recommendations (
            analysis_run_id, subscriber_record_id, selected_candidate_id,
            selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
        )
        VALUES (
            v_run2_id, v_sub2_id, v_cand_r2_s2_overb,
            'Bütçe aşımı denemesi', 'value_cost_greedy', TRUE, 470.00
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Analiz bütçesini aşan öneri kabul edildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- Analiz destek kapasitesi aşımı engeli (Run 2 kalan kapasite: 4 - 1 = 3 slot; aday: 4 slot)
    BEGIN
        INSERT INTO public.intervention_recommendations (
            analysis_run_id, subscriber_record_id, selected_candidate_id,
            selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
        )
        VALUES (
            v_run2_id, v_sub2_id, v_cand_r2_s2_overs,
            'Kapasite aşımı denemesi', 'value_cost_greedy', TRUE, 410.00
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Analiz destek kapasitesini aşan öneri kabul edildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- Bütçe ve kapasite sınırı içindeki alternatif seçilebilmeli (180 TL, 1 slot -> toplam rezerve: 500 TL, 2 slot)
    INSERT INTO public.intervention_recommendations (
        analysis_run_id, subscriber_record_id, selected_candidate_id,
        selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
    )
    VALUES (
        v_run2_id, v_sub2_id, v_cand_r2_s2_ok,
        'Bütçe kısıtı altında en yüksek değer/maliyet puanlı esnek ödeme planı seçildi.',
        'value_cost_greedy', TRUE, 380.00
    )
    RETURNING id INTO v_rec_r2_s2;

    -- Ortak bütçe (global_pool) moduna geçiş ve ortak bütçe aşım engeli
    UPDATE public.system_settings
    SET budget_mode               = 'global_pool',
        global_budget_limit_try   = 550.00,
        global_support_slot_limit = 2,
        updated_by_user_id        = v_admin_id
    WHERE id = 1;

    SELECT global_reserved_budget_try, global_reserved_support_slots,
           global_remaining_budget_try, global_remaining_support_slots
    INTO v_set_row
    FROM public.system_settings
    WHERE id = 1;

    IF v_set_row.global_reserved_budget_try <> 500.00
       OR v_set_row.global_reserved_support_slots <> 2
       OR v_set_row.global_remaining_budget_try <> 50.00
       OR v_set_row.global_remaining_support_slots <> 0 THEN
        RAISE EXCEPTION 'TC-DB-21 HATASI: Ortak havuz senkronizasyonu beklenen değerde değil! (%)', v_set_row;
    END IF;

    INSERT INTO public.analysis_runs (
        run_code, dataset_snapshot_id, status, analyzed_subscriber_count,
        churn_model_name, churn_model_version, selection_algorithm_name, selection_algorithm_version,
        initial_budget_try, initial_support_slots, initiated_by_user_id
    )
    VALUES (
        'RUN-TEST-003', 'SNAP-2026-12-07-B', 'completed', 1,
        'random_forest_calibrated', '1.0.0', 'value_cost_greedy', '1.1.0',
        1000.00, 10, v_officer_id
    )
    RETURNING id INTO v_run3_id;

    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status, support_message_category, cancellation_intent, laya_confidence_score
    )
    VALUES (
        v_run3_id, v_sub4_id,
        'completed', 0.62000, 'Yüksek',
        'completed', 15.00, 'Düşük', 'Hareketsiz',
        241, 'Gelişen',
        'Kısmen Düzenli', 66.67, 39.00,
        'Sınıflandırıldı', 'Teknik Sorun', 'Hayır', 0.88000
    );

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run3_id, v_sub4_id, 'technical_support_call', 'Öncelikli Teknik Destek Görüşmesi',
        100.00, 1, 0.25000, 420.00, 320.00, 4.2000, 'eligible'
    )
    RETURNING id INTO v_cand_r3_s4_overg;

    BEGIN
        INSERT INTO public.intervention_recommendations (
            analysis_run_id, subscriber_record_id, selected_candidate_id,
            selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
        )
        VALUES (
            v_run3_id, v_sub4_id, v_cand_r3_s4_overg,
            'Ortak sistem bütçesini aşma denemesi', 'value_cost_greedy', FALSE, 320.00
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Ortak sistem bütçe/kapasite havuzunu aşan öneri kabul edildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    RAISE NOTICE '[GEÇTİ] TC-DB-21: Negatif değerler ile analiz bazlı ve ortak havuz (global_pool) bütçe/kapasite aşımları engellendi.';

    -- ========================================================================
    -- TC-DB-22: Güncelliğini yitirmiş önerinin onaylanamaması, onayda ayrılan ->
    --           kullanılan kaynak geçişi ve çift onay / çift kaynak tüketimi engeli
    -- ========================================================================
    BEGIN
        INSERT INTO public.intervention_decisions (
            recommendation_id, decided_by_user_id, decision, decision_reason
        )
        VALUES (v_rec_r1_a001, v_officer_id, 'approved', 'Eski öneri onaylanamamalı');
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Güncelliğini yitirmiş öneri onaylanabildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    INSERT INTO public.intervention_decisions (
        recommendation_id, decided_by_user_id, decision, decision_reason
    )
    VALUES (
        v_rec_r2_a001, v_officer_id, 'approved',
        'Yüksek riskli yerleşik abone için temsilci araması onaylandı.'
    )
    RETURNING id INTO v_dec_a001_1;

    SELECT reserved_budget_try, consumed_budget_try, remaining_budget_try,
           reserved_support_slots, consumed_support_slots, remaining_support_slots
    INTO v_run_row
    FROM public.analysis_runs
    WHERE id = v_run2_id;

    IF v_run_row.reserved_budget_try <> 180.00
       OR v_run_row.consumed_budget_try <> 320.00
       OR v_run_row.remaining_budget_try <> 100.00
       OR v_run_row.reserved_support_slots <> 1
       OR v_run_row.consumed_support_slots <> 1
       OR v_run_row.remaining_support_slots <> 2 THEN
        RAISE EXCEPTION 'TC-DB-22 HATASI: Onay sonrası reserved/consumed kaynak ayrımı hatalı! (%)', v_run_row;
    END IF;

    BEGIN
        INSERT INTO public.intervention_decisions (
            recommendation_id, decided_by_user_id, decision, decision_reason
        )
        VALUES (v_rec_r2_a001, v_officer_id, 'approved', 'İkinci kez onay denemesi');
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Aynı müdahale önerisi iki defa onaylanabildi!';
    EXCEPTION
        WHEN unique_violation THEN NULL;
    END;

    RAISE NOTICE '[GEÇTİ] TC-DB-22: Eski öneri onayı ve çift onay engellendi; ayrılan (180 TL) ile kullanılan (320 TL) kaynaklar çift tüketim olmadan ayrıldı.';

    -- ========================================================================
    -- TC-DB-23: Onay ve ret geçmişinin korunması (yetki ve silme engelleri) +
    --           YALNIZCA onaylı müdahalelerin takip sonuçlarının ayrı saklanması
    -- ========================================================================
    -- 23a) Sistem Yöneticisi ('admin') müdahale onaylayamaz/reddedemez
    BEGIN
        INSERT INTO public.intervention_decisions (
            recommendation_id, decided_by_user_id, decision, decision_reason
        )
        VALUES (v_rec_r2_s2, v_admin_id, 'rejected', 'Yönetici karar verememeli');
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Sistem Yöneticisi müdahale kararı verebildi!';
    EXCEPTION
        WHEN insufficient_privilege THEN NULL;
    END;

    -- 23b) WF-SUB-02 önerisini Yetkili ile reddet -> rezerve kaynaklar serbest kalmalı
    INSERT INTO public.intervention_decisions (
        recommendation_id, decided_by_user_id, decision, decision_reason
    )
    VALUES (
        v_rec_r2_s2, v_officer_id, 'rejected',
        'Aboneyle farklı kanaldan iletişime geçildiği için bu öneri reddedildi.'
    )
    RETURNING id INTO v_dec_s2_rej;

    SELECT reserved_budget_try, consumed_budget_try, remaining_budget_try INTO v_run_row
    FROM public.analysis_runs
    WHERE id = v_run2_id;

    IF v_run_row.reserved_budget_try <> 0.00
       OR v_run_row.consumed_budget_try <> 320.00
       OR v_run_row.remaining_budget_try <> 280.00 THEN
        RAISE EXCEPTION 'TC-DB-23 HATASI: Ret sonrası rezerve kaynak serbest kalmadı! (%)', v_run_row;
    END IF;

    -- 23c) Karar geçmişi silinemez ve geçmiş karar türü değiştirilemez
    BEGIN
        DELETE FROM public.intervention_decisions WHERE id = v_dec_s2_rej;
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Karar geçmişi satırı silinebildi!';
    EXCEPTION
        WHEN insufficient_privilege THEN NULL;
    END;

    BEGIN
        UPDATE public.intervention_decisions
        SET decision = 'approved'
        WHERE id = v_dec_s2_rej;
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Karar geçmişinin karar türü sonradan değiştirilebildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- 23d) Onaylı müdahalelerde takip sonuçları (Sonuç bekliyor -> Geri döndü / Dönmedi) ayrı saklanır
    -- (Not: Reddedilen WF-SUB-02'ye sonuç ATANMAZ; WF-SUB-03 onaylanarak Dönmedi senaryosu doğrulanır)
    INSERT INTO public.intervention_outcomes (
        recommendation_id, outcome_status, followup_started_at, followup_ends_at, notes
    )
    VALUES (
        v_rec_r2_a001, 'Sonuç bekliyor',
        TIMESTAMPTZ '2026-12-15T12:00:00Z', TIMESTAMPTZ '2027-01-14T12:00:00Z',
        '30 günlük takip penceresi başlatıldı.'
    )
    RETURNING id INTO v_out_a001_1;

    UPDATE public.intervention_outcomes
    SET outcome_status           = 'Geri döndü',
        resolved_at              = TIMESTAMPTZ '2026-12-28T09:30:00Z',
        resubscribed_in_followup = TRUE,
        followup_window_logins   = 7,
        updated_at               = CURRENT_TIMESTAMP
    WHERE id = v_out_a001_1;

    INSERT INTO public.intervention_decisions (
        recommendation_id, decided_by_user_id, decision, decision_reason
    )
    VALUES (
        v_rec_r2_s3, v_officer_id, 'approved',
        'İzleme kararı onaylandı.'
    )
    RETURNING id INTO v_dec_s3_app;

    INSERT INTO public.intervention_outcomes (
        recommendation_id, outcome_status, followup_started_at, followup_ends_at,
        resolved_at, resubscribed_in_followup, followup_window_logins
    )
    VALUES (
        v_rec_r2_s3, 'Dönmedi',
        TIMESTAMPTZ '2026-12-15T12:00:00Z', TIMESTAMPTZ '2027-01-14T12:00:00Z',
        TIMESTAMPTZ '2027-01-14T12:00:00Z', FALSE, 0
    );

    RAISE NOTICE '[GEÇTİ] TC-DB-23: Onay/ret geçmişi DELETE ve UPDATE değişimine karşı korundu; onaylı müdahalelerin takip sonuçları (Sonuç bekliyor / Geri döndü / Dönmedi) ayrı olarak doğrulandı.';

    -- ========================================================================
    -- TC-DB-24: Geri alınan kararların tutarlılığı (eski kayıt silinmeden
    --           kaynakların iadesi ve yeni karar verilebilmesi)
    -- ========================================================================
    UPDATE public.intervention_decisions
    SET is_revoked         = TRUE,
        revoked_at         = CURRENT_TIMESTAMP,
        revoked_by_user_id = v_officer_id,
        revocation_reason  = 'Müşteri talebiyle teklif paketi revize edilmek üzere geri alındı.'
    WHERE id = v_dec_a001_1;

    SELECT consumed_budget_try, consumed_support_slots, remaining_budget_try, remaining_support_slots
    INTO v_run_row
    FROM public.analysis_runs
    WHERE id = v_run2_id;

    SELECT global_consumed_budget_try, global_remaining_budget_try
    INTO v_set_row
    FROM public.system_settings
    WHERE id = 1;

    IF v_run_row.consumed_budget_try <> 0.00
       OR v_run_row.consumed_support_slots <> 0
       OR v_run_row.remaining_budget_try <> 600.00
       OR v_set_row.global_consumed_budget_try <> 0.00
       OR v_set_row.global_remaining_budget_try <> 550.00 THEN
        RAISE EXCEPTION 'TC-DB-24 HATASI: Karar geri alındığında tüketilen kaynaklar serbest kalmadı! (run=%, set=%)', v_run_row, v_set_row;
    END IF;

    BEGIN
        UPDATE public.intervention_decisions
        SET is_revoked = FALSE, revoked_at = NULL, revoked_by_user_id = NULL
        WHERE id = v_dec_a001_1;
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Geri alınmış karar tekrar aktif hâle getirilebildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    INSERT INTO public.intervention_decisions (
        recommendation_id, decided_by_user_id, decision, decision_reason
    )
    VALUES (
        v_rec_r2_a001, v_officer_id, 'approved',
        'Doğrulama sonrası müdahale yeniden onaylandı.'
    )
    RETURNING id INTO v_dec_a001_2;

    SELECT COUNT(*) INTO v_cnt
    FROM public.intervention_decisions
    WHERE recommendation_id = v_rec_r2_a001;

    IF v_cnt <> 2 THEN
        RAISE EXCEPTION 'TC-DB-24 HATASI: Geri alınan ve yeni onaylanan karar geçmişi birlikte korunmadı (adet=%)!', v_cnt;
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-24: Karar geri alındığında eski kayıt silinmeden kaynaklar tutarlı biçimde iade edildi ve yeniden onay geçmişiyle korundu.';

    -- ========================================================================
    -- TC-DB-25: Analiz sırasında oluşan hatalarda veri bütünlüğünün korunması
    --           (eksik sonuçların 0 olarak kaydedilememesi ve atomik geri alma)
    -- ========================================================================
    BEGIN
        INSERT INTO public.analysis_results (
            analysis_run_id, subscriber_record_id,
            churn_status, churn_probability, risk_level, churn_error,
            loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
            subscription_tenure_days, subscription_tenure_level,
            payment_regularity_status, payment_regularity_score, combined_loyalty_score,
            support_analysis_status
        )
        VALUES (
            v_run1_id, v_sub2_id,
            'failed', 0.00000, NULL, 'Model zaman aşımı',
            'completed', 50.00, 'Orta', 'İstikrarlı', 100, 'Gelişen', 'Düzenli', 100.00, 65.00,
            'Destek mesajı yok'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Hatalı churn sonucu 0.00000 olarak kaydedilebildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    BEGIN
        INSERT INTO public.analysis_results (
            analysis_run_id, subscriber_record_id,
            churn_status, churn_probability, risk_level,
            loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
            subscription_tenure_days, subscription_tenure_level,
            payment_regularity_status, payment_regularity_score, combined_loyalty_score,
            support_analysis_status, support_message_category, cancellation_intent,
            laya_confidence_score, support_analysis_error
        )
        VALUES (
            v_run1_id, v_sub2_id,
            'completed', 0.50000, 'Orta',
            'completed', 50.00, 'Orta', 'İstikrarlı', 100, 'Gelişen', 'Düzenli', 100.00, 65.00,
            'Destek mesajı sınıflandırılamadı', 'Belirlenemedi', 'Belirlenemedi',
            0.00000, 'Laya servis yanıtı alınamadı'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Hatalı Laya güven puanı 0.00000 olarak kaydedilebildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    BEGIN
        INSERT INTO public.analysis_results (
            analysis_run_id, subscriber_record_id,
            churn_status, churn_probability, risk_level,
            loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
            subscription_tenure_days, subscription_tenure_level,
            payment_regularity_status, payment_regularity_score, combined_loyalty_score,
            support_analysis_status
        )
        VALUES (
            v_run1_id, v_sub2_id,
            'completed', 0.10000, 'Düşük',
            'completed', 80.00, 'Yüksek', 'İstikrarlı', 45, 'Yeni', 'Veri yok', 0.00, 75.00,
            'Destek mesajı yok'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Ödeme verisi yokken payment_regularity_score=0 kaydedilebildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status, support_message_category, cancellation_intent,
        laya_confidence_score, support_analysis_error
    )
    VALUES (
        v_run1_id, v_sub2_id,
        'completed', 0.00000, 'Düşük',
        'completed', 0.00, 'Düşük', 'Hareketsiz',
        90, 'Yeni',
        'Düzensiz', 0.00, 10.00,
        'Destek mesajı sınıflandırılamadı', 'Belirlenemedi', 'Belirlenemedi',
        NULL, 'Laya HTTP 503 zaman aşımı'
    );

    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level, churn_error,
        loyalty_status, loyalty_error,
        support_analysis_status
    )
    VALUES (
        v_run1_id, v_sub3_id,
        'failed', NULL, NULL, 'Özellik vektörü eksik',
        'failed', 'Sadakat hesaplayıcı hatası',
        'Destek mesajı yok'
    );

    SELECT COUNT(*) INTO v_cnt FROM public.analysis_results WHERE analysis_run_id = v_run3_id;

    BEGIN
        INSERT INTO public.analysis_results (
            analysis_run_id, subscriber_record_id,
            churn_status, churn_probability, risk_level,
            loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
            subscription_tenure_days, subscription_tenure_level,
            payment_regularity_status, payment_regularity_score, combined_loyalty_score,
            support_analysis_status
        )
        VALUES (
            v_run3_id, v_a001_id,
            'completed', 0.45000, 'Orta',
            'completed', 50.00, 'Orta', 'İstikrarlı', 272, 'Yerleşik', 'Kısmen Düzenli', 66.67, 55.00,
            'Destek mesajı yok'
        );

        INSERT INTO public.analysis_results (
            analysis_run_id, subscriber_record_id,
            churn_status, churn_probability, risk_level,
            loyalty_status, loyalty_error,
            support_analysis_status
        )
        VALUES (
            v_run3_id, v_sub2_id,
            'completed', 1.50000, 'Yüksek',
            'failed', 'Test hatası',
            'Destek mesajı yok'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Geçersiz churn_probability=1.5 kabul edildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    IF (SELECT COUNT(*) FROM public.analysis_results WHERE analysis_run_id = v_run3_id) <> v_cnt THEN
        RAISE EXCEPTION 'TC-DB-25 HATASI: Hatalı toplu işlem sonrasında yarım kayıt kaldı!';
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-25: Hatalı/eksik analiz çıktılarının 0 olarak kaydı engellendi (NULL vs 0 ayrımı) ve hata anında yarım kayıt kalmadığı doğrulandı.';

    -- ========================================================================
    -- TC-DB-26: Kanonik Ar-Ge algoritmalarının deney sonuçlarının birbirine
    --           karışmaması ve deney kayıtlarının silinemezliği / değiştirilemezliği
    -- ========================================================================
    INSERT INTO public.experiment_runs (
        experiment_code, title, dataset_name, dataset_size, random_seed,
        budget_limit_try, support_slot_limit, experiment_parameters,
        completed_at, created_by
    )
    VALUES (
        'EXP-TEYDEB-B4-01',
        'Belirsizlik ve Kaynak Kısıtları Altında Çok Seçenekli Müdahale Optimizasyonu',
        'subscribers_1000.csv', 1000, 42,
        2500.00, 15,
        '{"planning_scenarios": 40, "gamma_ratio": 0.35, "cvar_weight": 0.25}'::jsonb,
        CURRENT_TIMESTAMP, 'Alp Eren Solak'
    )
    RETURNING id INTO v_exp_run_id;

    INSERT INTO public.experiment_results (
        experiment_run_id, algorithm_name, algorithm_version, scenario_name, replication_index,
        dataset_size, random_seed, run_parameters, budget_limit_try, support_slot_limit,
        expected_total_net_benefit_try, mean_decision_regret_try, tail_decision_regret_cvar_try,
        runtime_ms, constraint_violation_count, solver_status
    )
    VALUES
        (v_exp_run_id, 'legacy_risk_rule',          '1.0.0', 'medium_uncertainty', 1, 1000, 42, '{}'::jsonb, 2500.00, 15, 13011.03, 6434.10, 6681.18,    9.580, 0, 'HEURISTIC'),
        (v_exp_run_id, 'risk_priority_multi_offer', '1.0.0', 'medium_uncertainty', 1, 1000, 42, '{}'::jsonb, 2500.00, 15, 15840.25, 3604.88, 3912.40,   11.200, 0, 'HEURISTIC'),
        (v_exp_run_id, 'value_cost_greedy',         '1.1.0', 'medium_uncertainty', 1, 1000, 42, '{}'::jsonb, 2500.00, 15, 18720.43,  724.71,  928.15,   22.690, 0, 'HEURISTIC'),
        (v_exp_run_id, 'nominal_milp',              '1.0.0', 'medium_uncertainty', 1, 1000, 42, '{}'::jsonb, 2500.00, 15, 18809.02,  636.11,  853.82,  103.980, 0, 'OPTIMAL'),
        (v_exp_run_id, 'robust_bertsimas_sim',      '1.0.0', 'medium_uncertainty', 1, 1000, 42, '{"gamma_ratio": 0.35}'::jsonb, 2500.00, 15, 15563.81, 3881.32, 4094.51, 1077.640, 0, 'OPTIMAL'),
        (v_exp_run_id, 'cvar_utility',              '1.0.0', 'medium_uncertainty', 1, 1000, 42, '{"cvar_weight": 0.25}'::jsonb, 2500.00, 15, 16611.58, 2833.55, 3066.60,  122.910, 0, 'OPTIMAL');

    BEGIN
        INSERT INTO public.experiment_results (
            experiment_run_id, algorithm_name, algorithm_version, scenario_name, replication_index,
            dataset_size, random_seed, budget_limit_try, support_slot_limit,
            expected_total_net_benefit_try, runtime_ms, solver_status
        )
        VALUES (
            v_exp_run_id, 'value_cost_greedy', '1.1.0', 'medium_uncertainty', 1,
            1000, 42, 2500.00, 15, 9999.99, 1.000, 'HEURISTIC'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Aynı algoritma/senaryo deney kaydının üzerine yazılabildi!';
    EXCEPTION
        WHEN unique_violation THEN NULL;
    END;

    BEGIN
        UPDATE public.experiment_results
        SET expected_total_net_benefit_try = 0.00
        WHERE experiment_run_id = v_exp_run_id AND algorithm_name = 'value_cost_greedy';
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: experiment_results satırı güncellenebildi!';
    EXCEPTION
        WHEN insufficient_privilege THEN NULL;
    END;

    BEGIN
        DELETE FROM public.experiment_results
        WHERE experiment_run_id = v_exp_run_id;
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: experiment_results satırı silinebildi!';
    EXCEPTION
        WHEN insufficient_privilege THEN NULL;
    END;

    RAISE NOTICE '[GEÇTİ] TC-DB-26: 6 kanonik Ar-Ge algoritmasının deney sonuçları ayrıştırılmış ve salt-eklenir (UPDATE/DELETE engelli) biçimde doğrulandı.';

    -- ========================================================================
    -- TC-DB-29: Alp'in gerçek deney çıktılarıyla (ml/artifacts/optimization_benchmark.json)
    --           birebir şema ve kısıt uyumluluk testi + eski algoritma adlarının reddi
    -- ========================================================================
    INSERT INTO public.experiment_runs (
        experiment_code, title, dataset_name, dataset_size, random_seed,
        budget_limit_try, support_slot_limit, experiment_parameters,
        started_at, completed_at, created_by
    )
    VALUES (
        'EXP-ALP-CANONICAL-SEED42',
        'ml.research_benchmark Kanonik Protokol (5 Kohort x 15 Tekrar x S1..S8 + subscribers_1000)',
        'subscribers_1000.csv', 1000, 42,
        2500.00, 15,
        '{"command":"python -m ml.research_benchmark --cohorts 5 --n-rows 1000 --replications 15 --planning-scenarios 40 --budget 2500.0 --slots 15 --seed 42","cohort_seeds":[4201,4202,4203,4204,4205],"gamma_ratio":0.35,"cvar_weight":0.25,"total_crn_evals_per_method":600}'::jsonb,
        TIMESTAMPTZ '2026-12-17T19:27:00Z',
        TIMESTAMPTZ '2026-12-17T19:27:13.745035Z',
        'Alp Eren Solak (feat/ml-analysis@60eeda6)'
    )
    RETURNING id INTO v_alp_exp_id;

    -- Alp'in `ml/artifacts/optimization_benchmark.json` dosyasındaki gerçek S1, S2..S8 ve
    -- subscribers_1000_budget_comparison (2500 TL & 5000 TL) çıktıları (ondalıklı ortalama slot = 13.80 dâhil):
    INSERT INTO public.experiment_results (
        experiment_run_id, algorithm_name, algorithm_version, scenario_name, replication_index,
        dataset_size, random_seed, run_parameters, budget_limit_try, support_slot_limit,
        used_budget_try, used_support_slots, intervened_subscribers, negative_utility_assignments,
        expected_total_net_benefit_try, mean_decision_regret_try, tail_decision_regret_cvar_try,
        runtime_ms, p95_runtime_ms, constraint_violation_count, solver_status
    )
    VALUES
        -- Normal Senaryo (S1)
        (v_alp_exp_id, 'legacy_risk_rule',     '1.0.0', 'normal_scenario_S1',          1, 1000, 42, '{"benchmark_key":"B1_LegacyRiskRule"}'::jsonb,     2500.00, 15, 1990.12, 15.00, NULL, NULL, 13011.03, 6434.10, 6681.18,    9.580,   13.480, 0, 'HEURISTIC'),
        (v_alp_exp_id, 'value_cost_greedy',    '1.0.0', 'normal_scenario_S1',          1, 1000, 42, '{"benchmark_key":"B3_ValueCostGreedy"}'::jsonb,    2500.00, 15, 2487.67, 15.00, NULL, NULL, 18720.43,  724.71,  928.15,   22.690,   28.420, 0, 'HEURISTIC'),
        (v_alp_exp_id, 'nominal_milp',         '1.0.0', 'normal_scenario_S1',          1, 1000, 42, '{"benchmark_key":"B4_NominalMILP"}'::jsonb,        2500.00, 15, 2497.44, 15.00, NULL, NULL, 18809.02,  636.11,  853.82,  103.980,  119.440, 0, 'OPTIMAL'),
        (v_alp_exp_id, 'robust_bertsimas_sim', '1.0.0', 'normal_scenario_S1',          1, 1000, 42, '{"benchmark_key":"B5_RobustBertsimasSim"}'::jsonb, 2500.00, 15,   12.96, 13.80, NULL, NULL, 15563.81, 3881.32, 4094.51, 1077.640, 1314.470, 0, 'OPTIMAL'),
        (v_alp_exp_id, 'cvar_utility',         '1.0.0', 'normal_scenario_S1',          1, 1000, 42, '{"benchmark_key":"B6_CVaRUtility"}'::jsonb,        2500.00, 15,  754.09, 15.00, NULL, NULL, 16611.58, 2833.55, 3066.60,  122.910,  187.400, 0, 'OPTIMAL'),
        -- Olumsuz Senaryolar Ortalaması (S2..S8)
        (v_alp_exp_id, 'legacy_risk_rule',     '1.0.0', 'adverse_scenarios_S2_to_S8',  1, 1000, 42, '{"benchmark_key":"B1_LegacyRiskRule"}'::jsonb,     2500.00, 15, 1990.12, 15.00, NULL, NULL,  8495.09, 5499.10, 5977.32,    9.580,   13.480, 0, 'HEURISTIC'),
        (v_alp_exp_id, 'value_cost_greedy',    '1.0.0', 'adverse_scenarios_S2_to_S8',  1, 1000, 42, '{"benchmark_key":"B3_ValueCostGreedy"}'::jsonb,    2500.00, 15, 2487.67, 15.00, NULL, NULL, 12133.12, 1861.07, 2577.02,   22.690,   28.420, 0, 'HEURISTIC'),
        (v_alp_exp_id, 'nominal_milp',         '1.0.0', 'adverse_scenarios_S2_to_S8',  1, 1000, 42, '{"benchmark_key":"B4_NominalMILP"}'::jsonb,        2500.00, 15, 2497.44, 15.00, NULL, NULL, 12195.60, 1798.59, 2521.49,  103.980,  119.440, 0, 'OPTIMAL'),
        (v_alp_exp_id, 'robust_bertsimas_sim', '1.0.0', 'adverse_scenarios_S2_to_S8',  1, 1000, 42, '{"benchmark_key":"B5_RobustBertsimasSim"}'::jsonb, 2500.00, 15,   12.96, 13.80, NULL, NULL, 11631.20, 2362.99, 2831.37, 1077.640, 1314.470, 0, 'OPTIMAL'),
        (v_alp_exp_id, 'cvar_utility',         '1.0.0', 'adverse_scenarios_S2_to_S8',  1, 1000, 42, '{"benchmark_key":"B6_CVaRUtility"}'::jsonb,        2500.00, 15,  754.09, 15.00, NULL, NULL, 12139.37, 1854.82, 2287.54,  122.910,  187.400, 0, 'OPTIMAL'),
        -- subscribers_1000.csv (2500 TL / 15 slot)
        (v_alp_exp_id, 'legacy_risk_rule',     '1.0.0', 'subscribers_1000_b2500_s15',  1, 1000, 42, '{"source":"subscribers_1000.csv"}'::jsonb,         2500.00, 15,  807.60, 15.00,  615,   91, 14169.80,    NULL,    NULL,   10.091,     NULL, 0, 'HEURISTIC'),
        (v_alp_exp_id, 'value_cost_greedy',    '1.0.0', 'subscribers_1000_b2500_s15',  1, 1000, 42, '{"source":"subscribers_1000.csv"}'::jsonb,         2500.00, 15, 2489.40, 15.00,  524,    0, 19298.29,    NULL,    NULL,   25.349,     NULL, 0, 'HEURISTIC'),
        (v_alp_exp_id, 'nominal_milp',         '1.0.0', 'subscribers_1000_b2500_s15',  1, 1000, 42, '{"source":"subscribers_1000.csv"}'::jsonb,         2500.00, 15, 2499.60, 15.00,  524,    0, 19312.03,    NULL,    NULL,   92.331,     NULL, 0, 'OPTIMAL'),
        (v_alp_exp_id, 'robust_bertsimas_sim', '1.0.0', 'subscribers_1000_b2500_s15',  1, 1000, 42, '{"source":"subscribers_1000.csv"}'::jsonb,         2500.00, 15, 2469.60, 15.00,  524,    0, 19290.51,    NULL,    NULL,  229.575,     NULL, 0, 'OPTIMAL'),
        (v_alp_exp_id, 'cvar_utility',         '1.0.0', 'subscribers_1000_b2500_s15',  1, 1000, 42, '{"source":"subscribers_1000.csv"}'::jsonb,         2500.00, 15, 2499.60, 15.00,  524,    0, 19312.03,    NULL,    NULL,   65.812,     NULL, 0, 'OPTIMAL');

    SELECT COUNT(*),
           (SELECT algorithm_name FROM public.experiment_results
            WHERE experiment_run_id = v_alp_exp_id AND scenario_name = 'normal_scenario_S1'
            ORDER BY expected_total_net_benefit_try DESC LIMIT 1)
    INTO v_cnt, v_best_algo
    FROM public.experiment_results
    WHERE experiment_run_id = v_alp_exp_id;

    IF v_cnt <> 15 OR v_best_algo <> 'nominal_milp' THEN
        RAISE EXCEPTION 'TC-DB-29 HATASI: Alp deney çıktıları beklenen şekilde aktarılmadı (cnt=%, best=%)!', v_cnt, v_best_algo;
    END IF;

    -- Eski/uyumsuz algoritma adları (current_rule_engine, value_cost_ranking, risk_priority_rules) reddedilmeli
    BEGIN
        INSERT INTO public.experiment_results (
            experiment_run_id, algorithm_name, algorithm_version, scenario_name, replication_index,
            dataset_size, random_seed, budget_limit_try, support_slot_limit,
            expected_total_net_benefit_try, runtime_ms, solver_status
        )
        VALUES (
            v_alp_exp_id, 'value_cost_ranking', '1.0.0', 'legacy_name_check', 1,
            1000, 42, 2500.00, 15, 1000.00, 5.000, 'HEURISTIC'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Ortaklaştırılmamış eski algoritma adı (value_cost_ranking) kabul edildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    RAISE NOTICE '[GEÇTİ] TC-DB-29: Alp''in optimization_benchmark.json gerçek deney çıktılarından 15 kanonik kayıt eksiksiz aktarıldı ve eski algoritma adları engellendi.';

    -- ========================================================================
    -- TC-DB-30: Reddedilen / onaylanmamış müdahalelere sonuç atanamaması ve
    --           onay geri alındığında geçmişi kaybetmeden istatistik tutarlılığı
    -- ========================================================================
    -- 30a) Reddedilen müdahaleye (WF-SUB-02) Dönmedi / Geri döndü / Sonuç bekliyor atanamaz
    BEGIN
        INSERT INTO public.intervention_outcomes (
            recommendation_id, outcome_status, followup_started_at, followup_ends_at,
            resolved_at, resubscribed_in_followup, followup_window_logins
        )
        VALUES (
            v_rec_r2_s2, 'Dönmedi',
            TIMESTAMPTZ '2026-12-15T12:00:00Z', TIMESTAMPTZ '2027-01-14T12:00:00Z',
            TIMESTAMPTZ '2027-01-14T12:00:00Z', FALSE, 0
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Reddedilen müdahaleye Dönmedi sonucu atanabildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- 30b) Henüz onaylanmamış ('Beklemede') müdahaleye (WF-SUB-05) takip sonucu atanamaz
    BEGIN
        INSERT INTO public.intervention_outcomes (
            recommendation_id, outcome_status, followup_started_at
        )
        VALUES (v_rec_r2_s5, 'Sonuç bekliyor', TIMESTAMPTZ '2026-12-15T12:00:00Z');
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Onaylanmamış müdahaleye takip sonucu atanabildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- 30c) TC-DB-24'te A001'in ilk onayı (v_dec_a001_1) geri alındığında ilk takip sonucu (v_out_a001_1)
    --      silinmeden is_active_for_statistics=false olmuş ve istatistik görünümünden düşmüş olmalı:
    SELECT outcome_status, is_active_for_statistics, invalidated_at, invalidation_reason
    INTO v_out_row
    FROM public.intervention_outcomes
    WHERE id = v_out_a001_1;

    IF v_out_row.outcome_status <> 'Geri döndü'
       OR v_out_row.is_active_for_statistics
       OR v_out_row.invalidated_at IS NULL
       OR v_out_row.invalidation_reason IS NULL THEN
        RAISE EXCEPTION 'TC-DB-30 HATASI: Onay geri alındığında eski takip sonucu beklenen şekilde pasifleştirilmedi! (%)', v_out_row;
    END IF;

    SELECT total_applied_count, returned_count, not_returned_count, pending_count
    INTO v_stat_row
    FROM public.v_active_intervention_outcome_stats
    WHERE analysis_run_id = v_run2_id;

    -- Şu an yalnızca WF-SUB-03'ün onaylı 'Dönmedi' sonucu aktif olmalı (A001'in ilk sonucu pasif, ikinci onayına henüz sonuç girilmedi)
    IF v_stat_row.total_applied_count <> 1
       OR v_stat_row.returned_count <> 0
       OR v_stat_row.not_returned_count <> 1 THEN
        RAISE EXCEPTION 'TC-DB-30 HATASI: Geri alma sonrası aktif istatistik görünümü yanlış! (%)', v_stat_row;
    END IF;

    -- 30d) A001'in yeni aktif onayına (v_dec_a001_2) yeni bir takip sonucu girilebilmeli;
    --      eski pasif kayıt geçmişte korunurken aktif istatistik 2'ye (1 Geri döndü + 1 Dönmedi) güncellenmeli:
    INSERT INTO public.intervention_outcomes (
        recommendation_id, outcome_status, followup_started_at, followup_ends_at,
        resolved_at, resubscribed_in_followup, followup_window_logins
    )
    VALUES (
        v_rec_r2_a001, 'Geri döndü',
        TIMESTAMPTZ '2026-12-16T12:00:00Z', TIMESTAMPTZ '2027-01-15T12:00:00Z',
        TIMESTAMPTZ '2026-12-30T10:00:00Z', FALSE, 4
    )
    RETURNING id INTO v_out_a001_2;

    SELECT COUNT(*) INTO v_cnt
    FROM public.intervention_outcomes
    WHERE recommendation_id = v_rec_r2_a001;

    SELECT total_applied_count, returned_count, not_returned_count
    INTO v_stat_row
    FROM public.v_active_intervention_outcome_stats
    WHERE analysis_run_id = v_run2_id;

    IF v_cnt <> 2
       OR v_stat_row.total_applied_count <> 2
       OR v_stat_row.returned_count <> 1
       OR v_stat_row.not_returned_count <> 1 THEN
        RAISE EXCEPTION 'TC-DB-30 HATASI: Yeniden onay sonrası geçmiş (adet=%) veya istatistik (%) tutarsız!', v_cnt, v_stat_row;
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-30: Reddedilen ve onaysız müdahalelere sonuç atanması engellendi; onay geri alındığında geçmiş sonuç silinmeden istatistik kapsamı dışına çıkarıldı.';

    -- ========================================================================
    -- TC-DB-31: Karar geri alma işleminde rol ve aktiflik yetkisi doğrulaması
    -- ========================================================================
    INSERT INTO public.user_accounts (
        username, display_name, role, password_hash, status, is_protected
    )
    VALUES (
        'yetkili_pasif',
        'Pasif Müşteri Yetkilisi',
        'Müşteri İlişkileri Yetkilisi',
        'pbkdf2_sha256$600000$demo_salt_inactive$9f8e7d6c5b4a3f2e1d0c9b8a7f6e5d4c3b2a1f0e9d8c7b6a5f4e3d2c1b0a9f8e',
        'inactive',
        FALSE
    )
    RETURNING id INTO v_inactive_off_id;

    -- 31a) Etkin olsa bile Sistem Yöneticisi ('admin') müdahale kararını geri alamaz
    BEGIN
        UPDATE public.intervention_decisions
        SET is_revoked         = TRUE,
            revoked_at         = CURRENT_TIMESTAMP,
            revoked_by_user_id = v_admin_id,
            revocation_reason  = 'Yönetici yetkisiz geri alma denemesi'
        WHERE id = v_dec_a001_2;
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Sistem Yöneticisi müdahale kararını geri alabildi!';
    EXCEPTION
        WHEN insufficient_privilege THEN NULL;
    END;

    -- 31b) Pasif durumdaki Müşteri İlişkileri Yetkilisi ('yetkili_pasif') kararı geri alamaz
    BEGIN
        UPDATE public.intervention_decisions
        SET is_revoked         = TRUE,
            revoked_at         = CURRENT_TIMESTAMP,
            revoked_by_user_id = v_inactive_off_id,
            revocation_reason  = 'Pasif yetkili geri alma denemesi'
        WHERE id = v_dec_a001_2;
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Pasif durumdaki yetkili kararı geri alabildi!';
    EXCEPTION
        WHEN insufficient_privilege THEN NULL;
    END;

    -- 31c) Etkin Müşteri İlişkileri Yetkilisi ('yetkili') kararı geri alabilmeli
    UPDATE public.intervention_decisions
    SET is_revoked         = TRUE,
        revoked_at         = CURRENT_TIMESTAMP,
        revoked_by_user_id = v_officer_id,
        revocation_reason  = 'Etkin müşteri ilişkileri yetkilisi tarafından geri alındı.'
    WHERE id = v_dec_a001_2;

    -- Geri alma sonrasında onay artık aktif olmadığı için yeni sonuç atanamamalı
    BEGIN
        INSERT INTO public.intervention_outcomes (
            recommendation_id, outcome_status, followup_started_at
        )
        VALUES (v_rec_r2_a001, 'Sonuç bekliyor', CURRENT_TIMESTAMP);
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Onayı geri alınmış müdahaleye yeni takip sonucu atanabildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- Bitiş kontrolü için tekrar onayla (v_dec_a001_3)
    INSERT INTO public.intervention_decisions (
        recommendation_id, decided_by_user_id, decision, decision_reason
    )
    VALUES (v_rec_r2_a001, v_officer_id, 'approved', 'Son doğrulama onayı')
    RETURNING id INTO v_dec_a001_3;

    RAISE NOTICE '[GEÇTİ] TC-DB-31: Sistem Yöneticisi ve pasif yetkilinin karar geri alma denemeleri insufficient_privilege (42501) ile engellendi; yalnızca etkin Müşteri İlişkileri Yetkilisi geri alabildi.';
END $$;

ROLLBACK;
