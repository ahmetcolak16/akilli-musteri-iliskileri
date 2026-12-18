-- ============================================================================
-- BMT-315 Akıllı Müşteri İlişkileri
-- Dosya: database/06_verify_workflow_and_constraints.sql
-- Sorumlu: Talha Baloğlu (feat/db-schema)
-- Açıklama: Ortak Sözleşme v1.2 (Ekip Paketi v1.3, Görevler T1..T7) kapsamındaki
--           analiz, yükleme-analiz kapsamı, kalıcı inceleme, tek katmanlı bütçe/
--           kapasite yönetimi, kesin (terminal) karar, onaylı takip sonuçları ve
--           Ar-Ge deney tablolarının doğrulama testleri:
--   - TC-DB-17: Aynı aboneye aynı analizde iki müdahale seçilmesinin engellenmesi
--               (17a: aynı kayıt; 17b: aynı subscriber_id'ye sahip farklı tarihli kayıt)
--   - TC-DB-18: Aynı abonenin farklı analizlerde değerlendirilebilmesi ve geçmişin korunması
--   - TC-DB-19: Var olmayan aboneye analiz sonucu eklenememesi
--   - TC-DB-20: Başka aboneye/analize ait veya uygunsuz alternatifin seçilememesi + no_intervention
--   - TC-DB-21: Negatif değerlerin ve bütçe/kapasite aşımının engellenmesi (per_analysis + global_pool)
--   - TC-DB-22: Aynı müdahalenin iki kez onaylanamaması, çift kaynak tüketimi ve eski öneri onayı engeli
--   - TC-DB-23: Onay/ret geçmişinin korunması ve onaylı gerçek müdahale sonuçları
--   - TC-DB-24: Kesin (terminal) karar koruması — uygulama rolünde geri alma ve karar değiştirme engeli (T5/T7)
--   - TC-DB-25: Analiz bileşen hatalarında NULL vs 0 ayrımı ve yarım kayıt kalmaması
--   - TC-DB-26: Kanonik Ar-Ge algoritmalarının deney sonuçlarının karışmaması ve silinemezliği
--   - TC-DB-29: Alp'in gerçek Ar-Ge deney çıktılarıyla (optimization_benchmark.json) uyumluluk testi
--   - TC-DB-30: Yalnız aktif onaylı gerçek öneriye tek takip, resolved_at ve istatistik kuralları (T6)
--   - TC-DB-31: akilli_musteri_app en az yetki ve sütun bazlı izin matrisi denetimi (T3/T5/T7)
--   - TC-DB-33: T1 sonuç kısıtları — A1 (3 ödeme / 1 gecikme -> Kısmen Düzenli, 66.7), açık NLP NULL ve NaN engeli
--   - TC-DB-34: T2 yükleme bağlantısı — analysis_run_subscribers ile 9 kabul kaydın bağlanması ve eksik sonuç engeli
--   - TC-DB-35: T3 inceleme durumu — ilk inceleme zamanının korunması, teklifsiz inceleme ve yeni analiz izolasyonu
--   - TC-DB-36: T4 tek katmanlı kaynak yönetimi — 2.500 TL / 15 hak -> Premium VIP (89,85 TL / 1 hak) -> 2.410,15 TL / 14 hak
--   - TC-DB-37: T5/T6 + farklar.json — no_intervention karar/takip engeli, başarısız churn/sadakat teklif engeli ve demo istatistikleri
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
    v_sub6_id          BIGINT;
    v_admin_id         BIGINT;
    v_officer_id       BIGINT;
    v_officer2_id      BIGINT;

    v_run1_id          BIGINT;
    v_run2_id          BIGINT;
    v_run3_id          BIGINT;
    v_run_t2_id        BIGINT;
    v_run_t4a_id       BIGINT;
    v_run_t4b_id       BIGINT;
    v_run_t6_id        BIGINT;

    v_ar_r1_a001       BIGINT;
    v_ar_r2_a001       BIGINT;
    v_ar_r2_s3_nooffer BIGINT;

    v_cand_r1_disc     BIGINT;
    v_cand_r1_call     BIGINT;
    v_cand_r1_prev     BIGINT;
    v_cand_r2_a001     BIGINT;
    v_cand_r2_s2_inel  BIGINT;
    v_cand_r2_s2_overb BIGINT;
    v_cand_r2_s2_overs BIGINT;
    v_cand_r2_s2_ok    BIGINT;
    v_cand_r2_s3_none  BIGINT;
    v_cand_r2_s5_guide BIGINT;
    v_cand_r2_s6_pend  BIGINT;
    v_cand_r3_s4_overg BIGINT;

    v_rec_r1_a001      BIGINT;
    v_rec_r2_a001      BIGINT;
    v_rec_r2_s2        BIGINT;
    v_rec_r2_s3        BIGINT;
    v_rec_r2_s5        BIGINT;
    v_rec_r2_s6        BIGINT;

    v_dec_a001_1       BIGINT;
    v_dec_s2_rej       BIGINT;
    v_dec_s5_app       BIGINT;
    v_out_a001_1       BIGINT;
    v_exp_run_id       BIGINT;
    v_alp_exp_id       BIGINT;

    v_first_rev_at     TIMESTAMPTZ;
    v_first_rev_uid    BIGINT;
    v_run_row          RECORD;
    v_rec_row          RECORD;
    v_set_row          RECORD;
    v_stat_row         RECORD;
    v_cnt              BIGINT;
    v_constraint       TEXT;
    v_best_algo        TEXT;
    v_mix_ids          BIGINT[];
    v_idx              INTEGER;
    v_tmp_sub_id       BIGINT;
    v_tmp_cand_id      BIGINT;
    v_tmp_rec_id       BIGINT;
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

    INSERT INTO public.user_accounts (
        username, display_name, role, password_hash, status, is_protected
    )
    VALUES (
        'yetkili_iki',
        'Mert Kaya',
        'Müşteri İlişkileri Yetkilisi',
        'pbkdf2_sha256$600000$demo_salt_off2$5a4b3c2d1e0f9a8b7c6d5e4f3a2b1c0d9e8f7a6b5c4d3e2f1a0b9c8d7e6f5a4b',
        'active',
        FALSE
    )
    RETURNING id INTO v_officer2_id;

    -- A001 abonesi için farklı tarihli (2026-11-07) ikinci bir anlık görüntü kaydı ekle (TC-DB-17b)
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

    -- Test senaryoları için sentetik abone kayıtları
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
        'WF-SUB-05', 'Rehber Onay Test Abonesi', DATE '2026-12-07', TIMESTAMPTZ '2026-11-25T09:00:00Z',
        3, 9, 50, DATE '2026-05-01', 3, 1,
        'Son güncellemeden sonra hız düştü.', 'Basic'
    )
    RETURNING id INTO v_sub5_id;

    INSERT INTO public.subscribers (
        subscriber_id, full_name, snapshot_date, last_login_at,
        logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
        subscription_started_at, payments_due_last_90d, late_payments_last_90d,
        latest_support_message, subscription_plan
    )
    VALUES (
        'WF-SUB-06', 'Kararsız Bekleyen Test Abonesi', DATE '2026-12-07', TIMESTAMPTZ '2026-11-28T09:00:00Z',
        4, 11, 60, DATE '2026-04-15', 3, 1,
        NULL, 'Standard'
    )
    RETURNING id INTO v_sub6_id;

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
        2, 'LogisticRegression', '1.0.0', 'convaiinnovations/laya-multilingual@1720e3e',
        'legacy_risk_rule', '1.0.0',
        500.00, 3, v_officer_id
    )
    RETURNING id INTO v_run1_id;

    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level, primary_risk_signal,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status, support_message_category, cancellation_intent, laya_confidence_score
    )
    VALUES (
        v_run1_id, v_a001_id,
        'completed', 0.68420, 'Yüksek', 'Giriş sıklığında %66 düşüş',
        'completed', 38.50, 'Orta', 'Düşüş',
        272, 'Yerleşik',
        'Kısmen Düzenli', 66.67, 54.20,
        'Destek mesajı yok', NULL, NULL, NULL
    )
    RETURNING id INTO v_ar_r1_a001;

    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level, primary_risk_signal,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status
    )
    VALUES (
        v_run1_id, v_a001_prev_id,
        'completed', 0.34000, 'Orta', 'Önceki dönem izleme kaydı',
        'completed', 70.00, 'Yüksek', 'İstikrarlı',
        242, 'Yerleşik',
        'Düzenli', 100.00, 78.00,
        'Destek mesajı yok'
    );

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run1_id, v_a001_id, 'retention_discount', 'Bir aylık %20 indirim',
        210.00, 0, 0.24000, 520.00, 310.00, 2.4762, 'eligible'
    )
    RETURNING id INTO v_cand_r1_disc;

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run1_id, v_a001_id, 'vip_retention_bundle', 'Temsilci görüşmesi ve %15 indirim',
        320.00, 1, 0.36000, 780.00, 460.00, 2.4375, 'eligible'
    )
    RETURNING id INTO v_cand_r1_call;

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run1_id, v_a001_prev_id, 'guided_reengagement', 'Kullanım rehberi ve hatırlatma',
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
        5, 'LogisticRegression', '1.0.0', 'convaiinnovations/laya-multilingual@1720e3e',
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
        support_analysis_status
    )
    VALUES (
        v_run2_id, v_a001_id,
        'completed', 0.68420, 'Yüksek', 'Giriş sıklığında %66 düşüş',
        'completed', 38.50, 'Orta', 'Düşüş',
        272, 'Yerleşik',
        'Kısmen Düzenli', 66.67, 54.20,
        'Destek mesajı yok'
    )
    RETURNING id INTO v_ar_r2_a001;

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run2_id, v_a001_id, 'vip_retention_bundle', 'Temsilci görüşmesi ve %15 indirim',
        320.00, 1, 0.36000, 780.00, 460.00, 2.4375, 'eligible'
    )
    RETURNING id INTO v_cand_r2_a001;

    INSERT INTO public.intervention_recommendations (
        analysis_run_id, subscriber_record_id, selected_candidate_id,
        selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
    )
    VALUES (
        v_run2_id, v_a001_id, v_cand_r2_a001,
        'Çok seçenekli değer/maliyet sıralaması (value_cost_greedy) VIP paketini seçti.',
        'value_cost_greedy', FALSE, 460.00
    )
    RETURNING id INTO v_rec_r2_a001;

    SELECT is_current, superseded_at, resource_status INTO v_rec_row
    FROM public.intervention_recommendations
    WHERE id = v_rec_r1_a001;

    IF v_rec_row.is_current OR v_rec_row.superseded_at IS NULL OR v_rec_row.resource_status <> 'released' THEN
        RAISE EXCEPTION 'TC-DB-18 HATASI: Eski öneri düşürülmedi veya kaynağı bırakılmadı! (%)', v_rec_row;
    END IF;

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
            180, 'Yerleşik',
            'Düzenli', 100.00, 82.00,
            'Destek mesajı yok'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Var olmayan aboneye analiz sonucu eklenebildi!';
    EXCEPTION
        WHEN foreign_key_violation THEN
            RAISE NOTICE '[GEÇTİ] TC-DB-19: Var olmayan aboneye analiz sonucu eklenmesi foreign_key_violation ile engellendi.';
    END;

    -- ========================================================================
    -- TC-DB-20: Başka aboneye/analize ait veya uygunsuz alternatifin seçilememesi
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
            v_run2_id, v_sub5_id,
            'completed', 0.41000, 'Orta', 'Kullanım sıklığında azalma',
            'completed', 48.00, 'Orta', 'Düşüş',
            220, 'Yerleşik',
            'Kısmen Düzenli', 66.67, 55.00,
            'Sınıflandırıldı', 'Teknik Sorun', 'Hayır', 0.84200
        ),
        (
            v_run2_id, v_sub6_id,
            'completed', 0.39000, 'Orta', 'Giriş sıklığı azaldı',
            'completed', 45.00, 'Orta', 'Düşüş',
            236, 'Yerleşik',
            'Kısmen Düzenli', 66.67, 53.00,
            'Destek mesajı yok', NULL, NULL, NULL
        );

    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level, primary_risk_signal,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status
    )
    VALUES (
        v_run2_id, v_sub3_id,
        'completed', 0.04200, 'Düşük', 'Düzenli yüksek kullanım',
        'completed', 92.00, 'Yüksek', 'Artış',
        571, 'Uzun Süreli',
        'Veri yok', NULL, 90.50,
        'Destek mesajı yok'
    )
    RETURNING id INTO v_ar_r2_s3_nooffer;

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
        v_run2_id, v_sub2_id, 'flexible_payment_plan', 'Esnek ödeme planı ve fatura desteği',
        180.00, 1, 0.30000, 560.00, 380.00, 3.1111, 'eligible'
    )
    RETURNING id INTO v_cand_r2_s2_ok;

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run2_id, v_sub3_id, 'no_intervention', 'Müdahale Yapılmaması (İç Değerlendirme)',
        0.00, 0, 0.00000, 0.00, 0.00, 0.0000, 'eligible'
    )
    RETURNING id INTO v_cand_r2_s3_none;

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run2_id, v_sub5_id, 'guided_reengagement', 'Kullanım rehberi ve hatırlatma',
        0.00, 0, 0.08000, 42.00, 40.00, 20.0000, 'eligible'
    )
    RETURNING id INTO v_cand_r2_s5_guide;

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run2_id, v_sub6_id, 'guided_reengagement', 'Kullanım rehberi ve hatırlatma',
        0.00, 0, 0.08000, 38.00, 36.00, 18.0000, 'eligible'
    )
    RETURNING id INTO v_cand_r2_s6_pend;

    BEGIN
        INSERT INTO public.intervention_recommendations (
            analysis_run_id, subscriber_record_id, selected_candidate_id,
            selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
        )
        VALUES (
            v_run2_id, v_sub2_id, v_cand_r2_a001,
            'Başka abonenin alternatifi seçilememeli.', 'value_cost_greedy', FALSE, 460.00
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Başka aboneye ait alternatif seçilebildi!';
    EXCEPTION
        WHEN foreign_key_violation THEN NULL;
    END;

    BEGIN
        INSERT INTO public.intervention_recommendations (
            analysis_run_id, subscriber_record_id, selected_candidate_id,
            selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
        )
        VALUES (
            v_run2_id, v_sub2_id, v_cand_r1_disc,
            'Başka analize ait alternatif seçilememeli.', 'value_cost_greedy', FALSE, 310.00
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Başka analize ait alternatif seçilebildi!';
    EXCEPTION
        WHEN foreign_key_violation THEN NULL;
    END;

    BEGIN
        INSERT INTO public.intervention_recommendations (
            analysis_run_id, subscriber_record_id, selected_candidate_id,
            selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
        )
        VALUES (
            v_run2_id, v_sub2_id, v_cand_r2_s2_inel,
            'Uygunsuz alternatif seçilememeli.', 'value_cost_greedy', FALSE, 140.00
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Uygun olmayan (ineligible) alternatif seçilebildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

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

    INSERT INTO public.intervention_recommendations (
        analysis_run_id, subscriber_record_id, selected_candidate_id,
        selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
    )
    VALUES (
        v_run2_id, v_sub5_id, v_cand_r2_s5_guide,
        'Sıfır kaynaklı kullanım rehberi gerçek teklif olarak önerildi.',
        'value_cost_greedy', FALSE, 40.00
    )
    RETURNING id INTO v_rec_r2_s5;

    INSERT INTO public.intervention_recommendations (
        analysis_run_id, subscriber_record_id, selected_candidate_id,
        selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
    )
    VALUES (
        v_run2_id, v_sub6_id, v_cand_r2_s6_pend,
        'Onay bekleyen rehber önerisi.',
        'value_cost_greedy', FALSE, 36.00
    )
    RETURNING id INTO v_rec_r2_s6;

    RAISE NOTICE '[GEÇTİ] TC-DB-20: Başka aboneye/analize ait ve uygunsuz alternatif seçimi engellendi; kaynaksız rehber ve no_intervention ayrımı doğrulandı.';

    -- ========================================================================
    -- TC-DB-21: Negatif değerler ve bütçe-kapasite aşımı engeli
    -- ========================================================================
    BEGIN
        INSERT INTO public.analysis_runs (
            dataset_snapshot_id, churn_model_name, churn_model_version,
            selection_algorithm_name, selection_algorithm_version,
            initial_budget_try, initial_support_slots
        )
        VALUES ('SNAP-NEG', 'LogisticRegression', '1.0', 'value_cost_greedy', '1.0', -100.00, 5);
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
        VALUES ('SNAP-NEG', 'LogisticRegression', '1.0', 'value_cost_greedy', '1.0', 100.00, -1);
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

    INSERT INTO public.intervention_recommendations (
        analysis_run_id, subscriber_record_id, selected_candidate_id,
        selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
    )
    VALUES (
        v_run2_id, v_sub2_id, v_cand_r2_s2_ok,
        'Bütçe kısıtı altında esnek ödeme planı seçildi.',
        'value_cost_greedy', TRUE, 380.00
    )
    RETURNING id INTO v_rec_r2_s2;

    UPDATE public.system_settings
    SET budget_mode               = 'global_pool',
        global_budget_limit_try   = 550.00,
        global_support_slot_limit = 2,
        updated_by_user_id        = v_admin_id
    WHERE id = 1;

    INSERT INTO public.analysis_runs (
        run_code, dataset_snapshot_id, status, analyzed_subscriber_count,
        churn_model_name, churn_model_version, selection_algorithm_name, selection_algorithm_version,
        initial_budget_try, initial_support_slots, initiated_by_user_id
    )
    VALUES (
        'RUN-TEST-003', 'SNAP-2026-12-07-B', 'completed', 1,
        'LogisticRegression', '1.0.0', 'value_cost_greedy', '1.1.0',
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
        241, 'Yerleşik',
        'Kısmen Düzenli', 66.67, 39.00,
        'Sınıflandırıldı', 'Teknik Sorun', 'Hayır', 0.88000
    );

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run3_id, v_sub4_id, 'technical_support_call', 'Öncelikli teknik destek görüşmesi',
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

    -- Sonraki testler için varsayılan analiz bazlı bütçe moduna dön
    UPDATE public.system_settings
    SET budget_mode = 'per_analysis',
        updated_by_user_id = v_admin_id
    WHERE id = 1;

    RAISE NOTICE '[GEÇTİ] TC-DB-21: Negatif değerler ile analiz bazlı ve ortak havuz (global_pool) bütçe/kapasite aşımları engellendi.';

    -- ========================================================================
    -- TC-DB-22: Eski öneri onayı ve çift onay / çift kaynak tüketimi engeli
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
        'Yüksek riskli yerleşik abone için temsilci görüşmesi onaylandı.'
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
    -- TC-DB-23: Onay ve ret geçmişinin korunması + onaylı gerçek müdahalelerin
    --           takip sonuçları (kaynaksız rehber dâhil)
    -- ========================================================================
    BEGIN
        INSERT INTO public.intervention_decisions (
            recommendation_id, decided_by_user_id, decision, decision_reason
        )
        VALUES (v_rec_r2_s2, v_admin_id, 'rejected', 'Yönetici karar verememeli');
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Sistem Yöneticisi müdahale kararı verebildi!';
    EXCEPTION
        WHEN insufficient_privilege THEN NULL;
    END;

    -- WF-SUB-02 reddedilir -> rezerve 180 TL serbest kalır, sonuç kaydı açılmaz
    INSERT INTO public.intervention_decisions (
        recommendation_id, decided_by_user_id, decision, decision_reason
    )
    VALUES (
        v_rec_r2_s2, v_officer_id, 'rejected',
        'Farklı iletişim kanalı seçildiği için öneri reddedildi.'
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

    -- Onaylı A001 için takip başlar (Sonuç bekliyor -> Geri döndü)
    INSERT INTO public.intervention_outcomes (
        recommendation_id, outcome_status, followup_started_at, followup_ends_at, notes
    )
    VALUES (
        v_rec_r2_a001, 'Sonuç bekliyor',
        TIMESTAMPTZ '2026-12-15T12:00:00Z', NULL,
        'Takip süreci başlatıldı.'
    )
    RETURNING id INTO v_out_a001_1;

    UPDATE public.intervention_outcomes
    SET outcome_status           = 'Geri döndü',
        resolved_at              = TIMESTAMPTZ '2026-12-28T09:30:00Z',
        resubscribed_in_followup = FALSE,
        followup_window_logins   = 7,
        updated_at               = CURRENT_TIMESTAMP
    WHERE id = v_out_a001_1;

    -- Kaynaksız gerçek teklif (WF-SUB-05: guided_reengagement, 0 TL / 0 hak) onaylanır -> resource_status 'none' kalır
    INSERT INTO public.intervention_decisions (
        recommendation_id, decided_by_user_id, decision, decision_reason
    )
    VALUES (
        v_rec_r2_s5, v_officer_id, 'approved',
        'Kaynaksız kullanım rehberi onaylandı.'
    )
    RETURNING id INTO v_dec_s5_app;

    IF (SELECT resource_status FROM public.intervention_recommendations WHERE id = v_rec_r2_s5) <> 'none' THEN
        RAISE EXCEPTION 'TC-DB-23 HATASI: Kaynaksız rehber onaylandığında resource_status none kalmadı!';
    END IF;

    INSERT INTO public.intervention_outcomes (
        recommendation_id, outcome_status, followup_started_at,
        resolved_at, resubscribed_in_followup, followup_window_logins
    )
    VALUES (
        v_rec_r2_s5, 'Dönmedi',
        TIMESTAMPTZ '2026-12-15T12:00:00Z',
        TIMESTAMPTZ '2027-01-14T12:00:00Z', FALSE, 0
    );

    RAISE NOTICE '[GEÇTİ] TC-DB-23: Onay/ret geçmişi ve onaylı gerçek müdahalelerin (ücretli + kaynaksız rehber) takip sonuçları doğrulandı.';

    -- ========================================================================
    -- TC-DB-24 (T5 / T7 Güncel Beklenti): Kayıtlı karar kesindir (terminal);
    --           uygulama rolünde geri alma (is_revoked), karar değiştirme,
    --           karşı karar ekleme ve silme yolları tamamen kapalıdır!
    -- ========================================================================
    BEGIN
        UPDATE public.intervention_decisions
        SET is_revoked         = TRUE,
            revoked_at         = CURRENT_TIMESTAMP,
            revoked_by_user_id = v_officer_id,
            revocation_reason  = 'Geri alma yolu kapalı olmalı'
        WHERE id = v_dec_a001_1;
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Kaydedilmiş karar uygulama rolünde geri alınabildi!';
    EXCEPTION
        WHEN insufficient_privilege OR check_violation THEN NULL;
    END;

    BEGIN
        UPDATE public.intervention_decisions
        SET decision = 'rejected'
        WHERE id = v_dec_a001_1;
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Kaydedilmiş karar türü değiştirilebildi!';
    EXCEPTION
        WHEN insufficient_privilege OR check_violation THEN NULL;
    END;

    BEGIN
        DELETE FROM public.intervention_decisions WHERE id = v_dec_s2_rej;
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Karar geçmişi satırı silinebildi!';
    EXCEPTION
        WHEN insufficient_privilege THEN NULL;
    END;

    BEGIN
        INSERT INTO public.intervention_decisions (
            recommendation_id, decided_by_user_id, decision, decision_reason
        )
        VALUES (v_rec_r2_a001, v_officer_id, 'rejected', 'Onay sonrası karşı karara geçiş denemesi');
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Onaylı öneriye sonradan ret kararı eklenebildi!';
    EXCEPTION
        WHEN unique_violation THEN NULL;
    END;

    RAISE NOTICE '[GEÇTİ] TC-DB-24: Kesin (terminal) karar kuralı doğrulandı; geri alma, karar değiştirme, silme ve karşı karar ekleme engellendi.';

    -- ========================================================================
    -- TC-DB-25: Analiz sırasında oluşan hatalarda veri bütünlüğünün korunması
    --           (NULL vs 0 ayrımı ve hata anında yarım kayıt kalmaması)
    -- ========================================================================
    BEGIN
        INSERT INTO public.analysis_results (
            analysis_run_id, subscriber_record_id,
            churn_status, churn_probability, risk_level, churn_error,
            loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
            subscription_tenure_days, subscription_tenure_level,
            payment_regularity_status, payment_regularity_score, combined_loyalty_score,
            support_analysis_status, support_message_category, cancellation_intent, laya_confidence_score
        )
        VALUES (
            v_run1_id, v_sub2_id,
            'failed', 0.00000, NULL, 'Model zaman aşımı',
            'completed', 50.00, 'Orta', 'İstikrarlı', 100, 'Gelişen', 'Düzenli', 100.00, 65.00,
            'Sınıflandırıldı', 'İptal Talebi', 'Evet', 0.90000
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
            v_run1_id, v_sub3_id,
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
        90, 'Gelişen',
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
    -- TC-DB-26: Kanonik Ar-Ge algoritmalarının deney sonuçlarının izolasyonu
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
        UPDATE public.experiment_results
        SET expected_total_net_benefit_try = 0.00
        WHERE experiment_run_id = v_exp_run_id AND algorithm_name = 'value_cost_greedy';
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: experiment_results satırı güncellenebildi!';
    EXCEPTION
        WHEN insufficient_privilege THEN NULL;
    END;

    BEGIN
        DELETE FROM public.experiment_results WHERE experiment_run_id = v_exp_run_id;
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: experiment_results satırı silinebildi!';
    EXCEPTION
        WHEN insufficient_privilege THEN NULL;
    END;

    RAISE NOTICE '[GEÇTİ] TC-DB-26: 6 kanonik Ar-Ge algoritmasının deney sonuçları ayrıştırılmış ve salt-eklenir (UPDATE/DELETE engelli) biçimde doğrulandı.';

    -- ========================================================================
    -- TC-DB-29: Alp'in gerçek deney çıktılarıyla (optimization_benchmark.json) uyumluluk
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
        '{"command":"python -m ml.research_benchmark --seed 42","cohort_seeds":[4201,4202,4203,4204,4205]}'::jsonb,
        TIMESTAMPTZ '2026-12-17T19:27:00Z',
        TIMESTAMPTZ '2026-12-17T19:27:13.745035Z',
        'Alp Eren Solak (feat/ml-analysis@60eeda6)'
    )
    RETURNING id INTO v_alp_exp_id;

    INSERT INTO public.experiment_results (
        experiment_run_id, algorithm_name, algorithm_version, scenario_name, replication_index,
        dataset_size, random_seed, run_parameters, budget_limit_try, support_slot_limit,
        used_budget_try, used_support_slots, intervened_subscribers, negative_utility_assignments,
        expected_total_net_benefit_try, mean_decision_regret_try, tail_decision_regret_cvar_try,
        runtime_ms, p95_runtime_ms, constraint_violation_count, solver_status
    )
    VALUES
        (v_alp_exp_id, 'legacy_risk_rule',     '1.0.0', 'normal_scenario_S1',          1, 1000, 42, '{"benchmark_key":"B1_LegacyRiskRule"}'::jsonb,     2500.00, 15, 1990.12, 15.00, NULL, NULL, 13011.03, 6434.10, 6681.18,    9.580,   13.480, 0, 'HEURISTIC'),
        (v_alp_exp_id, 'value_cost_greedy',    '1.0.0', 'normal_scenario_S1',          1, 1000, 42, '{"benchmark_key":"B3_ValueCostGreedy"}'::jsonb,    2500.00, 15, 2487.67, 15.00, NULL, NULL, 18720.43,  724.71,  928.15,   22.690,   28.420, 0, 'HEURISTIC'),
        (v_alp_exp_id, 'nominal_milp',         '1.0.0', 'normal_scenario_S1',          1, 1000, 42, '{"benchmark_key":"B4_NominalMILP"}'::jsonb,        2500.00, 15, 2497.44, 15.00, NULL, NULL, 18809.02,  636.11,  853.82,  103.980,  119.440, 0, 'OPTIMAL'),
        (v_alp_exp_id, 'robust_bertsimas_sim', '1.0.0', 'normal_scenario_S1',          1, 1000, 42, '{"benchmark_key":"B5_RobustBertsimasSim"}'::jsonb, 2500.00, 15,   12.96, 13.80, NULL, NULL, 15563.81, 3881.32, 4094.51, 1077.640, 1314.470, 0, 'OPTIMAL'),
        (v_alp_exp_id, 'cvar_utility',         '1.0.0', 'normal_scenario_S1',          1, 1000, 42, '{"benchmark_key":"B6_CVaRUtility"}'::jsonb,        2500.00, 15,  754.09, 15.00, NULL, NULL, 16611.58, 2833.55, 3066.60,  122.910,  187.400, 0, 'OPTIMAL'),
        (v_alp_exp_id, 'legacy_risk_rule',     '1.0.0', 'adverse_scenarios_S2_to_S8',  1, 1000, 42, '{"benchmark_key":"B1_LegacyRiskRule"}'::jsonb,     2500.00, 15, 1990.12, 15.00, NULL, NULL,  8495.09, 5499.10, 5977.32,    9.580,   13.480, 0, 'HEURISTIC'),
        (v_alp_exp_id, 'value_cost_greedy',    '1.0.0', 'adverse_scenarios_S2_to_S8',  1, 1000, 42, '{"benchmark_key":"B3_ValueCostGreedy"}'::jsonb,    2500.00, 15, 2487.67, 15.00, NULL, NULL, 12133.12, 1861.07, 2577.02,   22.690,   28.420, 0, 'HEURISTIC'),
        (v_alp_exp_id, 'nominal_milp',         '1.0.0', 'adverse_scenarios_S2_to_S8',  1, 1000, 42, '{"benchmark_key":"B4_NominalMILP"}'::jsonb,        2500.00, 15, 2497.44, 15.00, NULL, NULL, 12195.60, 1798.59, 2521.49,  103.980,  119.440, 0, 'OPTIMAL'),
        (v_alp_exp_id, 'robust_bertsimas_sim', '1.0.0', 'adverse_scenarios_S2_to_S8',  1, 1000, 42, '{"benchmark_key":"B5_RobustBertsimasSim"}'::jsonb, 2500.00, 15,   12.96, 13.80, NULL, NULL, 11631.20, 2362.99, 2831.37, 1077.640, 1314.470, 0, 'OPTIMAL'),
        (v_alp_exp_id, 'cvar_utility',         '1.0.0', 'adverse_scenarios_S2_to_S8',  1, 1000, 42, '{"benchmark_key":"B6_CVaRUtility"}'::jsonb,        2500.00, 15,  754.09, 15.00, NULL, NULL, 12139.37, 1854.82, 2287.54,  122.910,  187.400, 0, 'OPTIMAL'),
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

    RAISE NOTICE '[GEÇTİ] TC-DB-29: Alp''in optimization_benchmark.json gerçek deney çıktılarından 15 kanonik kayıt eksiksiz aktarıldı.';

    -- ========================================================================
    -- TC-DB-30 (T6): Reddedilen, kararsız ve müdahalesiz (no_intervention)
    --                kayıtlara takip açılamaması; resolved_at ve kesinleşme kuralları
    -- ========================================================================
    -- 30a) Reddedilen müdahaleye (WF-SUB-02) takip açılamaz
    BEGIN
        INSERT INTO public.intervention_outcomes (
            recommendation_id, outcome_status, followup_started_at, resolved_at
        )
        VALUES (
            v_rec_r2_s2, 'Dönmedi',
            TIMESTAMPTZ '2026-12-15T12:00:00Z', TIMESTAMPTZ '2027-01-14T12:00:00Z'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Reddedilen müdahaleye Dönmedi sonucu atanabildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- 30b) Henüz karar verilmemiş ('Beklemede') öneriye (WF-SUB-06) takip açılamaz
    BEGIN
        INSERT INTO public.intervention_outcomes (
            recommendation_id, outcome_status, followup_started_at
        )
        VALUES (v_rec_r2_s6, 'Sonuç bekliyor', TIMESTAMPTZ '2026-12-15T12:00:00Z');
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Onaylanmamış müdahaleye takip sonucu atanabildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- 30c) Aynı onaylı öneriye (A001) ikinci bir takip kaydı açılamaz
    BEGIN
        INSERT INTO public.intervention_outcomes (
            recommendation_id, outcome_status, followup_started_at
        )
        VALUES (v_rec_r2_a001, 'Sonuç bekliyor', TIMESTAMPTZ '2026-12-16T12:00:00Z');
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Aynı onaylı öneriye ikinci takip kaydı açılabildi!';
    EXCEPTION
        WHEN unique_violation THEN NULL;
    END;

    -- 30d) Kesinleşmiş sonuç tekrar 'Sonuç bekliyor' durumuna dönemez
    BEGIN
        UPDATE public.intervention_outcomes
        SET outcome_status = 'Sonuç bekliyor', resolved_at = NULL
        WHERE id = v_out_a001_1;
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Kesinleşmiş Geri döndü sonucu tekrar Sonuç bekliyor yapılabildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- 30e) Run 2 aktif istatistik görünümü: yalnız 2 onaylı gerçek müdahale (1 Geri döndü, 1 Dönmedi -> %50.00)
    SELECT total_applied_count, returned_count, not_returned_count, pending_count, resolved_return_rate_pct
    INTO v_stat_row
    FROM public.v_active_intervention_outcome_stats
    WHERE analysis_run_id = v_run2_id;

    IF v_stat_row.total_applied_count <> 2
       OR v_stat_row.returned_count <> 1
       OR v_stat_row.not_returned_count <> 1
       OR v_stat_row.pending_count <> 0
       OR v_stat_row.resolved_return_rate_pct <> 50.00 THEN
        RAISE EXCEPTION 'TC-DB-30 HATASI: Aktif müdahale istatistik görünümü hatalı! (%)', v_stat_row;
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-30: Reddedilen ve kararsız müdahalelere takip açılması, ikinci takip ve kesinleşmiş sonucun geri çevrilmesi engellendi; istatistik görünümü doğrulandı.';

    -- ========================================================================
    -- TC-DB-31 (T3 / T5 / T7): akilli_musteri_app Uygulama Rolü İzin Matrisi Denetimi
    -- ========================================================================
    IF has_table_privilege('akilli_musteri_app', 'public.intervention_decisions', 'UPDATE')
       OR has_table_privilege('akilli_musteri_app', 'public.intervention_decisions', 'DELETE') THEN
        RAISE EXCEPTION 'TC-DB-31 HATASI: akilli_musteri_app rolünde intervention_decisions UPDATE/DELETE açık kalmış!';
    END IF;

    IF has_table_privilege('akilli_musteri_app', 'public.analysis_results', 'UPDATE')
       OR has_table_privilege('akilli_musteri_app', 'public.analysis_results', 'DELETE') THEN
        RAISE EXCEPTION 'TC-DB-31 HATASI: akilli_musteri_app rolünde analysis_results tablo geneli UPDATE/DELETE açık kalmış!';
    END IF;

    IF (NOT has_column_privilege('akilli_musteri_app', 'public.analysis_results', 'reviewed_at', 'UPDATE'))
       OR (NOT has_column_privilege('akilli_musteri_app', 'public.analysis_results', 'reviewed_by_user_id', 'UPDATE'))
       OR has_column_privilege('akilli_musteri_app', 'public.analysis_results', 'churn_probability', 'UPDATE') THEN
        RAISE EXCEPTION 'TC-DB-31 HATASI: analysis_results sütun bazlı inceleme UPDATE yetkisi beklenen şekilde değil!';
    END IF;

    IF has_table_privilege('akilli_musteri_app', 'public.analysis_run_subscribers', 'UPDATE')
       OR has_table_privilege('akilli_musteri_app', 'public.analysis_run_subscribers', 'DELETE')
       OR has_table_privilege('akilli_musteri_app', 'public.analysis_result_reviews', 'UPDATE')
       OR has_table_privilege('akilli_musteri_app', 'public.analysis_result_reviews', 'DELETE') THEN
        RAISE EXCEPTION 'TC-DB-31 HATASI: Bağlantı/inceleme tablolarında UPDATE veya DELETE izni olmamalıdır!';
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-31: akilli_musteri_app rol izin matrisi doğrulandı (kararlarda UPDATE/DELETE kapalı; analysis_results üzerinde yalnız inceleme sütunları güncellenebilir).';

    -- ========================================================================
    -- TC-DB-33 (T1): A1 Kısmi Ödeme (3 ödeme / 1 gecikme -> Kısmen Düzenli, 66.7),
    --                NLP açık NULL kontrolü, çapraz mesaj/ödeme ve NaN/aralık engeli
    -- ========================================================================
    INSERT INTO public.subscribers (
        subscriber_id, full_name, snapshot_date, last_login_at,
        logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
        subscription_started_at, payments_due_last_90d, late_payments_last_90d,
        latest_support_message, subscription_plan
    )
    VALUES (
        'T1-A1-SUB', 'A1 Kısmi Ödeme Abonesi', DATE '2026-12-07', TIMESTAMPTZ '2026-12-03T15:00:00Z',
        4, 12, 95, DATE '2026-03-10', 3, 1,
        'Fatura düzelmezse iptal edeceğim.', 'Premium'
    )
    RETURNING id INTO v_tmp_sub_id;

    -- 33a) A1 ortak sözleşme satırının gerçek INSERT doğrulaması (3 ödeme, 1 gecikme -> Kısmen Düzenli, 66.7)
    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level, primary_risk_signal, risk_signals,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status, support_message_category, cancellation_intent, laya_confidence_score
    )
    VALUES (
        v_run1_id, v_tmp_sub_id,
        'completed', 0.72000, 'Yüksek', 'Giriş sıklığı düştü', '["Giriş sıklığı düştü"]'::jsonb,
        'completed', 40.00, 'Orta', 'Düşüş',
        272, 'Yerleşik',
        'Kısmen Düzenli', 66.70, 48.70,
        'Sınıflandırıldı', 'Ödeme', 'Evet', 0.90000
    );

    -- 33b) Eski ML etiketi ('Kısmen Gecikmeli') SQL CHECK tarafından reddedilmeli
    BEGIN
        INSERT INTO public.analysis_results (
            analysis_run_id, subscriber_record_id,
            churn_status, churn_probability, risk_level,
            loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
            subscription_tenure_days, subscription_tenure_level,
            payment_regularity_status, payment_regularity_score, combined_loyalty_score,
            support_analysis_status, support_message_category, cancellation_intent, laya_confidence_score
        )
        VALUES (
            v_run2_id, v_tmp_sub_id,
            'completed', 0.72000, 'Yüksek',
            'completed', 40.00, 'Orta', 'Düşüş', 272, 'Yerleşik',
            'Kısmen Gecikmeli', 66.70, 48.70,
            'Sınıflandırıldı', 'Ödeme', 'Evet', 0.90000
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Ortaklaştırılmamış Kısmen Gecikmeli etiketi kabul edildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- 33c) Başarılı NLP ('Sınıflandırıldı') durumunda NULL kategori ve NULL niyet engellenmeli (3-değerli mantık testi!)
    BEGIN
        INSERT INTO public.analysis_results (
            analysis_run_id, subscriber_record_id,
            churn_status, churn_probability, risk_level,
            loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
            subscription_tenure_days, subscription_tenure_level,
            payment_regularity_status, payment_regularity_score, combined_loyalty_score,
            support_analysis_status, support_message_category, cancellation_intent, laya_confidence_score
        )
        VALUES (
            v_run2_id, v_tmp_sub_id,
            'completed', 0.72000, 'Yüksek',
            'completed', 40.00, 'Orta', 'Düşüş', 272, 'Yerleşik',
            'Kısmen Düzenli', 66.70, 48.70,
            'Sınıflandırıldı', NULL, 'Evet', 0.90000
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Sınıflandırıldı durumunda NULL kategori kabul edildi!';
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
            support_analysis_status, support_message_category, cancellation_intent, laya_confidence_score
        )
        VALUES (
            v_run2_id, v_tmp_sub_id,
            'completed', 0.72000, 'Yüksek',
            'completed', 40.00, 'Orta', 'Düşüş', 272, 'Yerleşik',
            'Kısmen Düzenli', 66.70, 48.70,
            'Sınıflandırıldı', 'Ödeme', NULL, 0.90000
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Sınıflandırıldı durumunda NULL cancellation_intent kabul edildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- 33d) Hatalı NLP ('Destek mesajı sınıflandırılamadı') durumunda NULL kategori/niyet veya boş hata metni engellenmeli
    BEGIN
        INSERT INTO public.analysis_results (
            analysis_run_id, subscriber_record_id,
            churn_status, churn_probability, risk_level,
            loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
            subscription_tenure_days, subscription_tenure_level,
            payment_regularity_status, payment_regularity_score, combined_loyalty_score,
            support_analysis_status, support_message_category, cancellation_intent, support_analysis_error
        )
        VALUES (
            v_run2_id, v_tmp_sub_id,
            'completed', 0.72000, 'Yüksek',
            'completed', 40.00, 'Orta', 'Düşüş', 272, 'Yerleşik',
            'Kısmen Düzenli', 66.70, 48.70,
            'Destek mesajı sınıflandırılamadı', NULL, 'Belirlenemedi', 'Laya hatası'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: NLP hatasında NULL kategori kabul edildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- 33e) Geçersiz risk puanları (-0.05, 1.20, NaN) ve mesajsız sınıflandırma engellenmeli
    BEGIN
        INSERT INTO public.analysis_results (
            analysis_run_id, subscriber_record_id,
            churn_status, churn_probability, risk_level,
            loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
            subscription_tenure_days, subscription_tenure_level,
            payment_regularity_status, payment_regularity_score, combined_loyalty_score,
            support_analysis_status, support_message_category, cancellation_intent, laya_confidence_score
        )
        VALUES (
            v_run2_id, v_tmp_sub_id,
            'completed', 'NaN'::numeric, 'Yüksek',
            'completed', 40.00, 'Orta', 'Düşüş', 272, 'Yerleşik',
            'Kısmen Düzenli', 66.70, 48.70,
            'Sınıflandırıldı', 'Ödeme', 'Evet', 0.90000
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: NaN churn_probability kabul edildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    BEGIN
        -- A001'in destek mesajı NULL olduğu hâlde 'Sınıflandırıldı' yazma denemesi (farklar.json: Mesajsız sınıflandırma)
        INSERT INTO public.analysis_results (
            analysis_run_id, subscriber_record_id,
            churn_status, churn_probability, risk_level,
            loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
            subscription_tenure_days, subscription_tenure_level,
            payment_regularity_status, payment_regularity_score, combined_loyalty_score,
            support_analysis_status, support_message_category, cancellation_intent, laya_confidence_score
        )
        VALUES (
            v_run3_id, v_a001_id,
            'completed', 0.50000, 'Orta',
            'completed', 40.00, 'Orta', 'Düşüş', 272, 'Yerleşik',
            'Kısmen Düzenli', 66.70, 48.70,
            'Sınıflandırıldı', 'Ödeme', 'Hayır', 0.80000
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Mesajsız aboneye Sınıflandırıldı sonucu yazılabildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    RAISE NOTICE '[GEÇTİ] TC-DB-33 (T1): A1 (3 ödeme / 1 gecikme -> Kısmen Düzenli, 66.7) gerçek INSERT, açık NLP NULL kontrolü, NaN ve çapraz mesaj/ödeme kısıtları doğrulandı.';

    -- ========================================================================
    -- TC-DB-34 (T2): Karma CSV (9 kabul + 1 ret) Yükleme-Analiz Bağlantısı
    --                (`analysis_run_subscribers`), Kapsam İzolasyonu ve Tamamlama Koruması
    -- ========================================================================
    INSERT INTO public.analysis_runs (
        run_code, dataset_snapshot_id, status,
        churn_model_name, churn_model_version, laya_model_version,
        selection_algorithm_name, selection_algorithm_version,
        initial_budget_try, initial_support_slots, initiated_by_user_id
    )
    VALUES (
        'RUN-MIXED-9-1', 'IMPORT-MIXED-20261218', 'pending',
        'LogisticRegression', '1.0.0', 'convaiinnovations/laya-multilingual@1720e3e',
        'value_cost_greedy', '1.1.0',
        2500.00, 15, v_officer_id
    )
    RETURNING id INTO v_run_t2_id;

    v_mix_ids := ARRAY[]::BIGINT[];
    FOR v_idx IN 1..9 LOOP
        INSERT INTO public.subscribers (
            subscriber_id, full_name, snapshot_date, last_login_at,
            logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
            subscription_started_at, payments_due_last_90d, late_payments_last_90d,
            latest_support_message, subscription_plan
        )
        VALUES (
            format('MIX-T2-%s', lpad(v_idx::text, 3, '0')),
            format('Karma Abone %s', v_idx),
            DATE '2026-12-07',
            TIMESTAMPTZ '2026-12-02T10:00:00Z',
            4, 10, 80,
            DATE '2026-03-01', 3, 1,
            NULL, 'Standard'
        )
        RETURNING id INTO v_tmp_sub_id;

        v_mix_ids := array_append(v_mix_ids, v_tmp_sub_id);

        -- Fiziksel satır 7 hatalı olup reddedildiği için kabul edilenler satır 2..6 ve 8..11 olur
        INSERT INTO public.analysis_run_subscribers (
            analysis_run_id, subscriber_record_id, source_row, import_order
        )
        VALUES (
            v_run_t2_id,
            v_tmp_sub_id,
            CASE WHEN v_idx <= 5 THEN v_idx + 1 ELSE v_idx + 2 END,
            v_idx
        );
    END LOOP;

    -- 34a) Kapsamda olmayan eski bir abone (A001) bu analize karışamaz!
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
            v_run_t2_id, v_a001_id,
            'completed', 0.55000, 'Yüksek',
            'completed', 40.00, 'Orta', 'Düşüş', 272, 'Yerleşik', 'Kısmen Düzenli', 66.67, 50.00,
            'Destek mesajı yok'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Yükleme kapsamı dışındaki eski abone (A001) yeni analize yazılabildi!';
    EXCEPTION
        WHEN foreign_key_violation THEN NULL;
    END;

    -- 34b) İlk 8 kaydın sonucu yazıldığında eksik kayıtla 'completed' yapılamaz!
    UPDATE public.analysis_runs SET status = 'running' WHERE id = v_run_t2_id;

    FOR v_idx IN 1..8 LOOP
        INSERT INTO public.analysis_results (
            analysis_run_id, subscriber_record_id,
            churn_status, churn_probability, risk_level,
            loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
            subscription_tenure_days, subscription_tenure_level,
            payment_regularity_status, payment_regularity_score, combined_loyalty_score,
            support_analysis_status
        )
        VALUES (
            v_run_t2_id, v_mix_ids[v_idx],
            'completed', 0.35000, 'Orta',
            'completed', 45.00, 'Orta', 'Düşüş', 281, 'Yerleşik', 'Kısmen Düzenli', 66.67, 54.00,
            'Destek mesajı yok'
        );
    END LOOP;

    BEGIN
        UPDATE public.analysis_runs
        SET status = 'completed', completed_at = CURRENT_TIMESTAMP
        WHERE id = v_run_t2_id;
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: 9 kabul kaydından yalnızca 8 sonuç varken analiz completed yapılabildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- 34c) 9. kaydın da sonucu eklendiğinde analiz eksiksiz 'completed' olur
    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status
    )
    VALUES (
        v_run_t2_id, v_mix_ids[9],
        'completed', 0.35000, 'Orta',
        'completed', 45.00, 'Orta', 'Düşüş', 281, 'Yerleşik', 'Kısmen Düzenli', 66.67, 54.00,
        'Destek mesajı yok'
    );

    UPDATE public.analysis_runs
    SET status = 'completed', completed_at = CURRENT_TIMESTAMP, elapsed_ms = 920
    WHERE id = v_run_t2_id;

    IF (SELECT analyzed_subscriber_count FROM public.analysis_runs WHERE id = v_run_t2_id) <> 9 THEN
        RAISE EXCEPTION 'TC-DB-34 HATASI: Tamamlanan analizin abone sayısı 9 değil!';
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-34 (T2): Kabul edilen 9 kayıt analysis_run_subscribers ile kalıcı ilişkilendirildi; eski kayıt sızıntısı ve eksik kayıtla tamamlama engellendi.';

    -- ========================================================================
    -- TC-DB-35 (T3): Analiz Sonucu Başına Kalıcı İnceleme Durumu (`review_status`)
    -- ========================================================================
    IF (SELECT review_status FROM public.analysis_results WHERE id = v_ar_r1_a001) <> 'unreviewed' THEN
        RAISE EXCEPTION 'TC-DB-35 HATASI: Yeni analiz sonucu unreviewed başlamadı!';
    END IF;

    -- 35a) İlk inceleme (PUT) zamanı ve kullanıcı kimliğini kaydeder
    UPDATE public.analysis_results
    SET reviewed_at         = TIMESTAMPTZ '2026-12-18T14:01:00Z',
        reviewed_by_user_id = v_officer_id
    WHERE id = v_ar_r1_a001;

    SELECT reviewed_at, reviewed_by_user_id INTO v_first_rev_at, v_first_rev_uid
    FROM public.analysis_results
    WHERE id = v_ar_r1_a001;

    IF v_first_rev_at <> TIMESTAMPTZ '2026-12-18T14:01:00Z' OR v_first_rev_uid <> v_officer_id THEN
        RAISE EXCEPTION 'TC-DB-35 HATASI: İlk inceleme bilgisi doğru kaydedilmedi!';
    END IF;

    -- 35b) Tekrarlanan PUT (farklı zaman ve farklı kullanıcıyla bile!) ilk inceleme zamanını ve kullanıcısını değiştirmez
    UPDATE public.analysis_results
    SET reviewed_at         = TIMESTAMPTZ '2026-12-18T16:45:00Z',
        reviewed_by_user_id = v_officer2_id
    WHERE id = v_ar_r1_a001;

    IF (SELECT reviewed_at FROM public.analysis_results WHERE id = v_ar_r1_a001) <> TIMESTAMPTZ '2026-12-18T14:01:00Z'
       OR (SELECT reviewed_by_user_id FROM public.analysis_results WHERE id = v_ar_r1_a001) <> v_officer_id
       OR (SELECT review_status FROM public.analysis_results WHERE id = v_ar_r1_a001) <> 'reviewed' THEN
        RAISE EXCEPTION 'TC-DB-35 HATASI: Tekrarlanan inceleme PUT işlemi ilk zamanı/kullanıcıyı değiştirdi!';
    END IF;

    -- 35c) Teklifsiz bir sonuç da (WF-SUB-03) analysis_result_reviews üzerinden incelenebilir; karar ve bütçe değişmez
    INSERT INTO public.analysis_result_reviews (analysis_result_id, reviewed_by_user_id, reviewed_at)
    VALUES (v_ar_r2_s3_nooffer, v_officer_id, TIMESTAMPTZ '2026-12-18T14:05:00Z')
    ON CONFLICT (analysis_result_id) DO NOTHING;

    IF (SELECT review_status FROM public.analysis_results WHERE id = v_ar_r2_s3_nooffer) <> 'reviewed' THEN
        RAISE EXCEPTION 'TC-DB-35 HATASI: Teklifsiz analiz sonucu incelenemedi!';
    END IF;

    -- 35d) Yeni analiz (Run 2 - A001) eski analizin (Run 1 - A001) incelemesini devralmaz!
    IF (SELECT review_status FROM public.analysis_results WHERE id = v_ar_r2_a001) <> 'unreviewed' THEN
        RAISE EXCEPTION 'TC-DB-35 HATASI: Yeni analiz eski inceleme durumunu devraldı!';
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-35 (T3): İlk inceleme zamanı/kullanıcısı tekrar PUT karşısında korundu, teklifsiz sonuç incelendi ve yeni analiz eski incelemeyi devralmadı.';

    -- ========================================================================
    -- TC-DB-36 (T4): Tek Katmanlı Kaynak Yönetimi ve 2.500 TL / 15 Hak ->
    --                Premium VIP (89,85 TL / 1 Hak) -> 2.410,15 TL / 14 Hak Akışı
    -- ========================================================================
    -- 36a) Yeni analiz başlatılırken doğrudan reserved/consumed yazılamaz (çift rezervasyon engeli!)
    BEGIN
        INSERT INTO public.analysis_runs (
            dataset_snapshot_id, churn_model_name, churn_model_version,
            selection_algorithm_name, selection_algorithm_version,
            initial_budget_try, initial_support_slots, reserved_budget_try
        )
        VALUES ('SNAP-T4-BAD', 'LogisticRegression', '1.0', 'value_cost_greedy', '1.1', 2500.00, 15, 89.85);
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Doğrudan manuel reserved_budget_try ile analiz başlatılabildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- 36b) Onay senaryosu: 2500.00 TL / 15 hak -> rezerve sonrası 2410.15 TL / 14 hak -> onayda ikinci kesinti yok!
    INSERT INTO public.analysis_runs (
        run_code, dataset_snapshot_id, status, analyzed_subscriber_count,
        churn_model_name, churn_model_version, selection_algorithm_name, selection_algorithm_version,
        initial_budget_try, initial_support_slots, initiated_by_user_id
    )
    VALUES (
        'RUN-T4-APPROVE', 'SNAP-T4', 'completed', 1,
        'LogisticRegression', '1.0.0', 'value_cost_greedy', '1.1.0',
        2500.00, 15, v_officer_id
    )
    RETURNING id INTO v_run_t4a_id;

    -- Doğrudan UPDATE ile kaynak sayacı değiştirilemez
    BEGIN
        UPDATE public.analysis_runs SET reserved_budget_try = 50.00 WHERE id = v_run_t4a_id;
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Uygulama doğrudan reserved_budget_try güncelleyebildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    INSERT INTO public.subscribers (
        subscriber_id, full_name, snapshot_date, last_login_at,
        logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
        subscription_started_at, payments_due_last_90d, late_payments_last_90d,
        latest_support_message, subscription_plan
    )
    VALUES (
        'T4-VIP-APP', 'Premium VIP Onay Abonesi', DATE '2026-12-07', TIMESTAMPTZ '2026-11-25T12:00:00Z',
        2, 14, 30, DATE '2025-10-01', 3, 1, NULL, 'Premium'
    )
    RETURNING id INTO v_tmp_sub_id;

    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status
    )
    VALUES (
        v_run_t4a_id, v_tmp_sub_id,
        'completed', 0.78000, 'Yüksek',
        'completed', 25.00, 'Düşük', 'Düşüş', 432, 'Uzun Süreli', 'Kısmen Düzenli', 66.67, 52.00,
        'Destek mesajı yok'
    );

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run_t4a_id, v_tmp_sub_id, 'vip_retention_bundle', 'Temsilci görüşmesi ve %15 indirim',
        89.85, 1, 0.50000, 673.88, 535.03, 5.9547, 'eligible'
    )
    RETURNING id INTO v_tmp_cand_id;

    INSERT INTO public.intervention_recommendations (
        analysis_run_id, subscriber_record_id, selected_candidate_id,
        selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
    )
    VALUES (
        v_run_t4a_id, v_tmp_sub_id, v_tmp_cand_id,
        'Premium yüksek riskli abone için VIP paketi seçildi.', 'value_cost_greedy', FALSE, 535.03
    )
    RETURNING id INTO v_tmp_rec_id;

    SELECT reserved_budget_try, consumed_budget_try, remaining_budget_try,
           reserved_support_slots, consumed_support_slots, remaining_support_slots
    INTO v_run_row
    FROM public.analysis_runs WHERE id = v_run_t4a_id;

    IF v_run_row.reserved_budget_try <> 89.85
       OR v_run_row.consumed_budget_try <> 0.00
       OR v_run_row.remaining_budget_try <> 2410.15
       OR v_run_row.reserved_support_slots <> 1
       OR v_run_row.consumed_support_slots <> 0
       OR v_run_row.remaining_support_slots <> 14 THEN
        RAISE EXCEPTION 'TC-DB-36 HATASI (Rezervasyon): Beklenen 2410.15 TL / 14 hak, gözlenen (%)!', v_run_row;
    END IF;

    INSERT INTO public.intervention_decisions (recommendation_id, decided_by_user_id, decision)
    VALUES (v_tmp_rec_id, v_officer_id, 'approved');

    SELECT reserved_budget_try, consumed_budget_try, remaining_budget_try,
           reserved_support_slots, consumed_support_slots, remaining_support_slots
    INTO v_run_row
    FROM public.analysis_runs WHERE id = v_run_t4a_id;

    IF v_run_row.reserved_budget_try <> 0.00
       OR v_run_row.consumed_budget_try <> 89.85
       OR v_run_row.remaining_budget_try <> 2410.15
       OR v_run_row.reserved_support_slots <> 0
       OR v_run_row.consumed_support_slots <> 1
       OR v_run_row.remaining_support_slots <> 14 THEN
        RAISE EXCEPTION 'TC-DB-36 HATASI (Onay): Onayda ikinci kesinti oluştu veya değerler hatalı (%)!', v_run_row;
    END IF;

    -- 36c) Ret senaryosu: 2500.00 TL / 15 hak -> rezerve 89.85 / 1 -> ret sonrası 2500.00 TL / 15 hak!
    INSERT INTO public.analysis_runs (
        run_code, dataset_snapshot_id, status, analyzed_subscriber_count,
        churn_model_name, churn_model_version, selection_algorithm_name, selection_algorithm_version,
        initial_budget_try, initial_support_slots, initiated_by_user_id
    )
    VALUES (
        'RUN-T4-REJECT', 'SNAP-T4-R', 'completed', 1,
        'LogisticRegression', '1.0.0', 'value_cost_greedy', '1.1.0',
        2500.00, 15, v_officer_id
    )
    RETURNING id INTO v_run_t4b_id;

    INSERT INTO public.subscribers (
        subscriber_id, full_name, snapshot_date, last_login_at,
        logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
        subscription_started_at, payments_due_last_90d, late_payments_last_90d,
        latest_support_message, subscription_plan
    )
    VALUES (
        'T4-VIP-REJ', 'Premium VIP Ret Abonesi', DATE '2026-12-07', TIMESTAMPTZ '2026-11-25T12:00:00Z',
        2, 14, 30, DATE '2025-10-01', 3, 1, NULL, 'Premium'
    )
    RETURNING id INTO v_tmp_sub_id;

    INSERT INTO public.analysis_results (
        analysis_run_id, subscriber_record_id,
        churn_status, churn_probability, risk_level,
        loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
        subscription_tenure_days, subscription_tenure_level,
        payment_regularity_status, payment_regularity_score, combined_loyalty_score,
        support_analysis_status
    )
    VALUES (
        v_run_t4b_id, v_tmp_sub_id,
        'completed', 0.78000, 'Yüksek',
        'completed', 25.00, 'Düşük', 'Düşüş', 432, 'Uzun Süreli', 'Kısmen Düzenli', 66.67, 52.00,
        'Destek mesajı yok'
    );

    INSERT INTO public.intervention_candidates (
        analysis_run_id, subscriber_record_id, offer_code, offer_type,
        estimated_cost_try, support_slots_required, estimated_retention_lift,
        expected_economic_benefit_try, expected_net_benefit_try, value_cost_score, eligibility_status
    )
    VALUES (
        v_run_t4b_id, v_tmp_sub_id, 'vip_retention_bundle', 'Temsilci görüşmesi ve %15 indirim',
        89.85, 1, 0.50000, 673.88, 535.03, 5.9547, 'eligible'
    )
    RETURNING id INTO v_tmp_cand_id;

    INSERT INTO public.intervention_recommendations (
        analysis_run_id, subscriber_record_id, selected_candidate_id,
        selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
    )
    VALUES (
        v_run_t4b_id, v_tmp_sub_id, v_tmp_cand_id,
        'Premium yüksek riskli abone için VIP paketi seçildi.', 'value_cost_greedy', FALSE, 535.03
    )
    RETURNING id INTO v_tmp_rec_id;

    INSERT INTO public.intervention_decisions (recommendation_id, decided_by_user_id, decision)
    VALUES (v_tmp_rec_id, v_officer_id, 'rejected');

    SELECT reserved_budget_try, consumed_budget_try, remaining_budget_try,
           reserved_support_slots, consumed_support_slots, remaining_support_slots
    INTO v_run_row
    FROM public.analysis_runs WHERE id = v_run_t4b_id;

    IF v_run_row.reserved_budget_try <> 0.00
       OR v_run_row.consumed_budget_try <> 0.00
       OR v_run_row.remaining_budget_try <> 2500.00
       OR v_run_row.reserved_support_slots <> 0
       OR v_run_row.consumed_support_slots <> 0
       OR v_run_row.remaining_support_slots <> 15 THEN
        RAISE EXCEPTION 'TC-DB-36 HATASI (Ret): Rette başlangıç değerlerine (2500.00 TL / 15 hak) dönülmedi (%)!', v_run_row;
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-36 (T4): Tek katmanlı kaynak yönetimi doğrulandı (2500/15 -> Premium VIP 89.85/1 -> 2410.15/14; onayda çift kesinti yok, rette 2500/15''e dönüş).';

    -- ========================================================================
    -- TC-DB-37 (T5 / T6 + farklar.json): no_intervention karar/takip engeli,
    --           başarısız churn/sadakat teklif engeli, resolved_at / Dönmedi
    --           kuralları ve demo 5 onaylı + 1 reddedilmiş (INT-001..006) özeti
    -- ========================================================================
    -- 37a) no_intervention için karar ve takip kaydı yolları kapalıdır
    BEGIN
        INSERT INTO public.intervention_decisions (
            recommendation_id, decided_by_user_id, decision
        )
        VALUES (v_rec_r2_s3, v_officer_id, 'approved');
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: no_intervention önerisine onay kararı yazılabildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    BEGIN
        INSERT INTO public.intervention_outcomes (
            recommendation_id, outcome_status, followup_started_at
        )
        VALUES (v_rec_r2_s3, 'Sonuç bekliyor', CURRENT_TIMESTAMP);
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: no_intervention önerisine takip sonucu yazılabildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- 37b) Başarısız churn veya sadakat kaydına (Run 1 - WF-SUB-03) gerçek müdahale adayı eklenemez (farklar.json #7, #8)
    BEGIN
        INSERT INTO public.intervention_candidates (
            analysis_run_id, subscriber_record_id, offer_code, offer_type,
            estimated_cost_try, support_slots_required,
            expected_economic_benefit_try, expected_net_benefit_try
        )
        VALUES (
            v_run1_id, v_sub3_id, 'guided_reengagement', 'Kullanım rehberi ve hatırlatma',
            0.00, 0, 20.00, 18.00
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Başarısız churn/sadakat sonucu için teklif üretilebildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- 37c) Kesinleşmiş sonuçta resolved_at NULL olamaz; bekleyen sonuçta resolved_at dolu olamaz;
    --      'Dönmedi' iken resubscribed_in_followup = TRUE olamaz (farklar.json #11)
    INSERT INTO public.intervention_decisions (recommendation_id, decided_by_user_id, decision)
    VALUES (v_rec_r2_s6, v_officer_id, 'approved');

    BEGIN
        INSERT INTO public.intervention_outcomes (
            recommendation_id, outcome_status, followup_started_at, resolved_at
        )
        VALUES (v_rec_r2_s6, 'Geri döndü', TIMESTAMPTZ '2026-12-18T10:00:00Z', NULL);
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Geri döndü durumunda resolved_at=NULL kabul edildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    BEGIN
        INSERT INTO public.intervention_outcomes (
            recommendation_id, outcome_status, followup_started_at, resolved_at
        )
        VALUES (
            v_rec_r2_s6, 'Sonuç bekliyor',
            TIMESTAMPTZ '2026-12-18T10:00:00Z', TIMESTAMPTZ '2026-12-19T10:00:00Z'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Sonuç bekliyor durumunda dolu resolved_at kabul edildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    BEGIN
        INSERT INTO public.intervention_outcomes (
            recommendation_id, outcome_status, followup_started_at, resolved_at, resubscribed_in_followup
        )
        VALUES (
            v_rec_r2_s6, 'Dönmedi',
            TIMESTAMPTZ '2026-12-18T10:00:00Z', TIMESTAMPTZ '2026-12-25T10:00:00Z', TRUE
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Dönmedi ve resubscribed_in_followup=TRUE çelişkisi kabul edildi!';
    EXCEPTION
        WHEN check_violation THEN NULL;
    END;

    -- 37d) Demo INT-001..006 dağılım doğrulaması: 5 onaylı (3 Geri döndü, 1 Dönmedi, 1 Sonuç bekliyor) +
    --      1 reddedilmiş (INT-006 hariç) -> kesinleşmiş dönüş oranı %75.00!
    INSERT INTO public.analysis_runs (
        run_code, dataset_snapshot_id, status, analyzed_subscriber_count,
        churn_model_name, churn_model_version, selection_algorithm_name, selection_algorithm_version,
        initial_budget_try, initial_support_slots, initiated_by_user_id
    )
    VALUES (
        'RUN-DEMO-OUTCOMES', 'SNAP-DEMO-INT', 'completed', 6,
        'LogisticRegression', '1.0.0', 'value_cost_greedy', '1.1.0',
        2500.00, 15, v_officer_id
    )
    RETURNING id INTO v_run_t6_id;

    FOR v_idx IN 1..6 LOOP
        INSERT INTO public.subscribers (
            subscriber_id, full_name, snapshot_date, last_login_at,
            logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
            subscription_started_at, payments_due_last_90d, late_payments_last_90d,
            latest_support_message, subscription_plan
        )
        VALUES (
            format('INT-SUB-%s', v_idx), format('Demo Sonuç %s', v_idx),
            DATE '2026-12-07', TIMESTAMPTZ '2026-12-01T10:00:00Z',
            3, 11, 55, DATE '2026-02-01', 3, 1, NULL, 'Standard'
        )
        RETURNING id INTO v_tmp_sub_id;

        INSERT INTO public.analysis_results (
            analysis_run_id, subscriber_record_id,
            churn_status, churn_probability, risk_level,
            loyalty_status, usage_continuity_score, usage_continuity_level, usage_trend,
            subscription_tenure_days, subscription_tenure_level,
            payment_regularity_status, payment_regularity_score, combined_loyalty_score,
            support_analysis_status
        )
        VALUES (
            v_run_t6_id, v_tmp_sub_id,
            'completed', 0.65000, 'Yüksek',
            'completed', 32.00, 'Düşük', 'Düşüş', 309, 'Yerleşik', 'Kısmen Düzenli', 66.67, 46.00,
            'Destek mesajı yok'
        );

        INSERT INTO public.intervention_candidates (
            analysis_run_id, subscriber_record_id, offer_code, offer_type,
            estimated_cost_try, support_slots_required,
            expected_economic_benefit_try, expected_net_benefit_try
        )
        VALUES (
            v_run_t6_id, v_tmp_sub_id, 'retention_discount', 'Bir aylık %20 indirim',
            69.80, 0, 220.00, 150.20
        )
        RETURNING id INTO v_tmp_cand_id;

        INSERT INTO public.intervention_recommendations (
            analysis_run_id, subscriber_record_id, selected_candidate_id,
            selection_rationale, selection_algorithm, constraint_affected, expected_net_benefit_try
        )
        VALUES (
            v_run_t6_id, v_tmp_sub_id, v_tmp_cand_id,
            'Demo takip dağılımı testi', 'value_cost_greedy', FALSE, 150.20
        )
        RETURNING id INTO v_tmp_rec_id;

        IF v_idx = 6 THEN
            -- INT-006 reddedildi -> takip açılmaz, istatistiklere girmez
            INSERT INTO public.intervention_decisions (recommendation_id, decided_by_user_id, decision)
            VALUES (v_tmp_rec_id, v_officer_id, 'rejected');
        ELSE
            INSERT INTO public.intervention_decisions (recommendation_id, decided_by_user_id, decision)
            VALUES (v_tmp_rec_id, v_officer_id, 'approved');

            IF v_idx IN (1, 2, 5) THEN
                INSERT INTO public.intervention_outcomes (
                    recommendation_id, outcome_status, followup_started_at, resolved_at,
                    resubscribed_in_followup, followup_window_logins
                )
                VALUES (
                    v_tmp_rec_id, 'Geri döndü',
                    TIMESTAMPTZ '2026-12-08T10:00:00Z', TIMESTAMPTZ '2026-12-20T10:00:00Z',
                    (v_idx = 2), 2
                );
            ELSIF v_idx = 3 THEN
                INSERT INTO public.intervention_outcomes (
                    recommendation_id, outcome_status, followup_started_at, resolved_at,
                    resubscribed_in_followup, followup_window_logins
                )
                VALUES (
                    v_tmp_rec_id, 'Dönmedi',
                    TIMESTAMPTZ '2026-12-08T10:00:00Z', TIMESTAMPTZ '2026-12-22T10:00:00Z',
                    FALSE, 0
                );
            ELSE
                -- INT-004: 1 giriş olmasına rağmen hâlâ Sonuç bekliyor
                INSERT INTO public.intervention_outcomes (
                    recommendation_id, outcome_status, followup_started_at, followup_window_logins
                )
                VALUES (
                    v_tmp_rec_id, 'Sonuç bekliyor',
                    TIMESTAMPTZ '2026-12-08T10:00:00Z', 1
                );
            END IF;
        END IF;
    END LOOP;

    SELECT total_applied_count, returned_count, not_returned_count, pending_count, resolved_return_rate_pct
    INTO v_stat_row
    FROM public.v_active_intervention_outcome_stats
    WHERE analysis_run_id = v_run_t6_id;

    IF v_stat_row.total_applied_count <> 5
       OR v_stat_row.returned_count <> 3
       OR v_stat_row.not_returned_count <> 1
       OR v_stat_row.pending_count <> 1
       OR v_stat_row.resolved_return_rate_pct <> 75.00 THEN
        RAISE EXCEPTION 'TC-DB-37 HATASI: INT-001..006 demo istatistik dağılımı hatalı (%)!', v_stat_row;
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-37 (T5/T6): no_intervention karar/takip engeli, başarısız churn/sadakat teklif engeli, resolved_at/Dönmedi kısıtları ve demo 3/1/1 (%%75.00, INT-006 hariç) dağılımı doğrulandı.';
END $$;

ROLLBACK;
