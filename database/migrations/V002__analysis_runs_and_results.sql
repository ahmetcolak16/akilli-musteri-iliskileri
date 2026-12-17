-- ============================================================================
-- BMT-315 Akıllı Müşteri İlişkileri
-- Migration: V002__analysis_runs_and_results.sql
-- Sorumlu: Talha Baloğlu (feat/db-schema)
-- Açıklama:
--   1) Analiz çalışmalarının koşullarını ve bütçe/kapasite durumunu saklayan
--      `analysis_runs` tablosu (aynı veri kümesi farklı algoritmalarla tekrar
--      analiz edilebilir, önceki çalışmalar korunur).
--   2) Abone bazlı churn, sadakat (3 ayrı gösterge) ve Laya destek mesajı analiz
--      sonuçlarını saklayan `analysis_results` tablosu.
--      Hata durumlarında veya veri olmadığında eksik puanların `0` olarak
--      kaydedilmesi SQL CHECK kısıtlarıyla engellenir (`NULL` vs `0` ayrımı).
-- ============================================================================

SET client_encoding = 'UTF8';

BEGIN;

CREATE TABLE IF NOT EXISTS public.analysis_runs (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_code TEXT UNIQUE,
    dataset_snapshot_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    started_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMPTZ,
    elapsed_ms INTEGER,
    analyzed_subscriber_count INTEGER NOT NULL DEFAULT 0,
    churn_model_name TEXT NOT NULL,
    churn_model_version TEXT NOT NULL,
    laya_model_version TEXT,
    selection_algorithm_name TEXT NOT NULL,
    selection_algorithm_version TEXT NOT NULL,
    initial_budget_try NUMERIC(12, 2) NOT NULL,
    initial_support_slots INTEGER NOT NULL,
    reserved_budget_try NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    reserved_support_slots INTEGER NOT NULL DEFAULT 0,
    consumed_budget_try NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    consumed_support_slots INTEGER NOT NULL DEFAULT 0,
    remaining_budget_try NUMERIC(12, 2) GENERATED ALWAYS AS (
        initial_budget_try - reserved_budget_try - consumed_budget_try
    ) STORED,
    remaining_support_slots INTEGER GENERATED ALWAYS AS (
        initial_support_slots - reserved_support_slots - consumed_support_slots
    ) STORED,
    initiated_by_user_id BIGINT REFERENCES public.user_accounts(id) ON DELETE SET NULL,
    error_message TEXT,

    CONSTRAINT chk_analysis_runs_code_nonempty
        CHECK (run_code IS NULL OR btrim(run_code) <> ''),

    CONSTRAINT chk_analysis_runs_dataset_nonempty
        CHECK (btrim(dataset_snapshot_id) <> ''),

    CONSTRAINT chk_analysis_runs_status
        CHECK (status IN ('pending', 'running', 'completed', 'completed_with_errors', 'failed')),

    CONSTRAINT chk_analysis_runs_timestamps
        CHECK (completed_at IS NULL OR completed_at >= started_at),

    CONSTRAINT chk_analysis_runs_elapsed_nonneg
        CHECK (elapsed_ms IS NULL OR elapsed_ms >= 0),

    CONSTRAINT chk_analysis_runs_subscriber_count_nonneg
        CHECK (analyzed_subscriber_count >= 0),

    CONSTRAINT chk_analysis_runs_model_nonempty
        CHECK (
            btrim(churn_model_name) <> ''
            AND btrim(churn_model_version) <> ''
            AND btrim(selection_algorithm_name) <> ''
            AND btrim(selection_algorithm_version) <> ''
        ),

    -- Alp ve Abdulsamet ile ortaklaştırılmış kanonik müdahale seçim algoritması adları
    CONSTRAINT chk_analysis_runs_selection_algorithm
        CHECK (
            selection_algorithm_name IN (
                'no_intervention',
                'legacy_risk_rule',
                'risk_priority_multi_offer',
                'value_cost_greedy',
                'nominal_milp',
                'robust_bertsimas_sim',
                'cvar_utility'
            )
        ),

    -- Negatif bütçe ve kapasite girilemez
    CONSTRAINT chk_analysis_runs_budget_nonneg
        CHECK (
            initial_budget_try >= 0
            AND reserved_budget_try >= 0
            AND consumed_budget_try >= 0
        ),

    CONSTRAINT chk_analysis_runs_slots_nonneg
        CHECK (
            initial_support_slots >= 0
            AND reserved_support_slots >= 0
            AND consumed_support_slots >= 0
        ),

    -- Toplam ayrılan (reserved) + onaylanıp kullanılan (consumed) kaynak başlangıç sınırını aşamaz
    CONSTRAINT chk_analysis_runs_budget_not_exceeded
        CHECK (reserved_budget_try + consumed_budget_try <= initial_budget_try),

    CONSTRAINT chk_analysis_runs_slots_not_exceeded
        CHECK (reserved_support_slots + consumed_support_slots <= initial_support_slots)
);

CREATE INDEX IF NOT EXISTS idx_analysis_runs_dataset_started
    ON public.analysis_runs (dataset_snapshot_id, started_at DESC);

CREATE INDEX IF NOT EXISTS idx_analysis_runs_status
    ON public.analysis_runs (status);

-- Mevcut veritabanında tablo önceden oluşturulmuşsa algoritma kısıtını kayıpsız güncelle
ALTER TABLE public.analysis_runs
    DROP CONSTRAINT IF EXISTS chk_analysis_runs_selection_algorithm;
ALTER TABLE public.analysis_runs
    ADD CONSTRAINT chk_analysis_runs_selection_algorithm
    CHECK (
        selection_algorithm_name IN (
            'no_intervention',
            'legacy_risk_rule',
            'risk_priority_multi_offer',
            'value_cost_greedy',
            'nominal_milp',
            'robust_bertsimas_sim',
            'cvar_utility'
        )
    );

CREATE TABLE IF NOT EXISTS public.analysis_results (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    analysis_run_id BIGINT NOT NULL
        REFERENCES public.analysis_runs(id) ON DELETE RESTRICT,
    subscriber_record_id BIGINT NOT NULL
        REFERENCES public.subscribers(id) ON DELETE RESTRICT,

    -- Churn tahmin bileşeni
    churn_status TEXT NOT NULL,
    churn_probability NUMERIC(6, 5),
    risk_level TEXT,
    primary_risk_signal TEXT,
    risk_signals JSONB NOT NULL DEFAULT '[]'::jsonb,
    churn_error TEXT,

    -- Sadakat bileşeni (3 ayrı gösterge + birleşik puan)
    loyalty_status TEXT NOT NULL,
    usage_continuity_score NUMERIC(5, 2),
    usage_continuity_level TEXT,
    usage_trend TEXT,
    subscription_tenure_days INTEGER,
    subscription_tenure_level TEXT,
    payment_regularity_status TEXT,
    payment_regularity_score NUMERIC(5, 2),
    combined_loyalty_score NUMERIC(5, 2),
    loyalty_error TEXT,

    -- Laya Türkçe destek mesajı analizi bileşeni
    support_analysis_status TEXT NOT NULL,
    support_message_category TEXT,
    cancellation_intent TEXT,
    laya_confidence_score NUMERIC(6, 5),
    laya_scores JSONB,
    support_analysis_error TEXT,

    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    -- Aynı analiz çalışması içinde bir abone kaydı tek sonuç satırına sahiptir;
    -- farklı analiz çalışmalarında aynı abone tekrar analiz edilebilir.
    CONSTRAINT uq_analysis_results_run_subscriber
        UNIQUE (analysis_run_id, subscriber_record_id),

    CONSTRAINT chk_analysis_results_churn_status
        CHECK (churn_status IN ('completed', 'failed')),

    CONSTRAINT chk_analysis_results_churn_range
        CHECK (churn_probability IS NULL OR (churn_probability >= 0 AND churn_probability <= 1)),

    CONSTRAINT chk_analysis_results_risk_level
        CHECK (risk_level IS NULL OR risk_level IN ('Düşük', 'Orta', 'Yüksek')),

    -- Eksik/hatalı churn sonucu sıfır (0) olarak kaydedilemez; NULL olmak zorundadır.
    -- Gerçek 0.00000 olasılık ise yalnızca churn_status = 'completed' iken saklanır.
    CONSTRAINT chk_analysis_results_churn_nullability
        CHECK (
            (
                churn_status = 'completed'
                AND churn_probability IS NOT NULL
                AND risk_level IS NOT NULL
                AND churn_error IS NULL
            )
            OR (
                churn_status = 'failed'
                AND churn_probability IS NULL
                AND risk_level IS NULL
                AND churn_error IS NOT NULL
                AND btrim(churn_error) <> ''
            )
        ),

    CONSTRAINT chk_analysis_results_loyalty_status
        CHECK (loyalty_status IN ('completed', 'failed')),

    CONSTRAINT chk_analysis_results_loyalty_ranges
        CHECK (
            (usage_continuity_score IS NULL OR (usage_continuity_score >= 0 AND usage_continuity_score <= 100))
            AND (usage_continuity_level IS NULL OR usage_continuity_level IN ('Düşük', 'Orta', 'Yüksek'))
            AND (usage_trend IS NULL OR usage_trend IN ('Hareketsiz', 'Düşüş', 'İstikrarlı', 'Artış'))
            AND (subscription_tenure_days IS NULL OR subscription_tenure_days >= 0)
            AND (subscription_tenure_level IS NULL OR subscription_tenure_level IN ('Yeni', 'Gelişen', 'Yerleşik', 'Uzun Süreli'))
            AND (payment_regularity_status IS NULL OR payment_regularity_status IN ('Düzenli', 'Kısmen Düzenli', 'Düzensiz', 'Veri yok'))
            AND (payment_regularity_score IS NULL OR (payment_regularity_score >= 0 AND payment_regularity_score <= 100))
            AND (combined_loyalty_score IS NULL OR (combined_loyalty_score >= 0 AND combined_loyalty_score <= 100))
        ),

    -- Sadakat hata durumunda tüm puanlar NULL olmalı; ayrıca ödeme yükümlülüğü 0 olan abonede
    -- ('Veri yok') payment_regularity_score 0 değil NULL olmalı (tüm ödemeleri geciken '0.00' aboneden ayrılır).
    CONSTRAINT chk_analysis_results_loyalty_nullability
        CHECK (
            (
                loyalty_status = 'completed'
                AND usage_continuity_score IS NOT NULL
                AND usage_continuity_level IS NOT NULL
                AND usage_trend IS NOT NULL
                AND subscription_tenure_days IS NOT NULL
                AND subscription_tenure_level IS NOT NULL
                AND payment_regularity_status IS NOT NULL
                AND (
                    (payment_regularity_status = 'Veri yok' AND payment_regularity_score IS NULL)
                    OR (payment_regularity_status <> 'Veri yok' AND payment_regularity_score IS NOT NULL)
                )
                AND combined_loyalty_score IS NOT NULL
                AND loyalty_error IS NULL
            )
            OR (
                loyalty_status = 'failed'
                AND usage_continuity_score IS NULL
                AND usage_continuity_level IS NULL
                AND usage_trend IS NULL
                AND subscription_tenure_days IS NULL
                AND subscription_tenure_level IS NULL
                AND payment_regularity_status IS NULL
                AND payment_regularity_score IS NULL
                AND combined_loyalty_score IS NULL
                AND loyalty_error IS NOT NULL
                AND btrim(loyalty_error) <> ''
            )
        ),

    CONSTRAINT chk_analysis_results_laya_status
        CHECK (
            support_analysis_status IN (
                'Sınıflandırıldı',
                'Destek mesajı yok',
                'Destek mesajı sınıflandırılamadı'
            )
        ),

    CONSTRAINT chk_analysis_results_laya_confidence_range
        CHECK (
            laya_confidence_score IS NULL
            OR (laya_confidence_score >= 0 AND laya_confidence_score <= 1)
        ),

    -- Laya sonucu alınamadığında veya mesaj olmadığında laya_confidence_score 0 olarak kaydedilemez;
    -- mutlaka NULL olmalıdır (FR-012, FR-015, NFR-015).
    CONSTRAINT chk_analysis_results_laya_nullability
        CHECK (
            (
                support_analysis_status = 'Sınıflandırıldı'
                AND support_message_category IN ('Ödeme', 'Teknik Sorun', 'İptal Talebi', 'Diğer')
                AND cancellation_intent IN ('Evet', 'Hayır')
                AND laya_confidence_score IS NOT NULL
                AND support_analysis_error IS NULL
            )
            OR (
                support_analysis_status = 'Destek mesajı yok'
                AND support_message_category IS NULL
                AND cancellation_intent IS NULL
                AND laya_confidence_score IS NULL
                AND support_analysis_error IS NULL
            )
            OR (
                support_analysis_status = 'Destek mesajı sınıflandırılamadı'
                AND support_message_category = 'Belirlenemedi'
                AND cancellation_intent = 'Belirlenemedi'
                AND laya_confidence_score IS NULL
                AND support_analysis_error IS NOT NULL
                AND btrim(support_analysis_error) <> ''
            )
        )
);

CREATE INDEX IF NOT EXISTS idx_analysis_results_subscriber
    ON public.analysis_results (subscriber_record_id, analysis_run_id DESC);

CREATE INDEX IF NOT EXISTS idx_analysis_results_churn_prob
    ON public.analysis_results (analysis_run_id, churn_probability DESC NULLS LAST);

-- Uygulama rolü izinleri: geçmiş analiz çalışmaları ve sonuçları silinemez (DELETE yok!)
REVOKE ALL ON TABLE public.analysis_runs FROM akilli_musteri_app;
GRANT SELECT, INSERT, UPDATE ON TABLE public.analysis_runs TO akilli_musteri_app;
GRANT USAGE, SELECT ON SEQUENCE public.analysis_runs_id_seq TO akilli_musteri_app;

REVOKE ALL ON TABLE public.analysis_results FROM akilli_musteri_app;
GRANT SELECT, INSERT ON TABLE public.analysis_results TO akilli_musteri_app;
GRANT USAGE, SELECT ON SEQUENCE public.analysis_results_id_seq TO akilli_musteri_app;

INSERT INTO public.schema_migrations (version, description)
VALUES ('V002', 'Analiz çalışmaları (analysis_runs) ve abone analiz sonuçları (analysis_results) tabloları')
ON CONFLICT (version) DO NOTHING;

COMMIT;
