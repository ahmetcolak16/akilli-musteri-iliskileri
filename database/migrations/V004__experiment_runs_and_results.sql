-- ============================================================================
-- BMT-315 Akıllı Müşteri İlişkileri
-- Migration: V004__experiment_runs_and_results.sql
-- Sorumlu: Talha Baloğlu (feat/db-schema)
-- Açıklama:
--   TEYDEB raporu kapsamındaki çok seçenekli müdahale ve belirsizlik altında
--   karar optimizasyonu Ar-Ge deneylerinin tekrar üretilebilir biçimde kayıt
--   altına alınması için `experiment_runs` ve `experiment_results` tabloları.
--   Deney kayıtları salt-eklenir (append-only) korunur; `akilli_musteri_app`
--   hesabına `experiment_results` üzerinde UPDATE veya DELETE izni verilmez.
-- ============================================================================

SET client_encoding = 'UTF8';

BEGIN;

CREATE TABLE IF NOT EXISTS public.experiment_runs (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    experiment_code TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    dataset_name TEXT NOT NULL,
    dataset_size INTEGER NOT NULL,
    random_seed INTEGER NOT NULL,
    budget_limit_try NUMERIC(12, 2) NOT NULL,
    support_slot_limit INTEGER NOT NULL,
    experiment_parameters JSONB NOT NULL DEFAULT '{}'::jsonb,
    started_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMPTZ,
    created_by TEXT,

    CONSTRAINT chk_experiment_runs_nonempty
        CHECK (
            btrim(experiment_code) <> ''
            AND btrim(title) <> ''
            AND btrim(dataset_name) <> ''
        ),

    CONSTRAINT chk_experiment_runs_dataset_size
        CHECK (dataset_size > 0),

    CONSTRAINT chk_experiment_runs_limits_nonneg
        CHECK (budget_limit_try >= 0 AND support_slot_limit >= 0),

    CONSTRAINT chk_experiment_runs_timestamps
        CHECK (completed_at IS NULL OR completed_at >= started_at)
);

CREATE TABLE IF NOT EXISTS public.experiment_results (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    experiment_run_id BIGINT NOT NULL
        REFERENCES public.experiment_runs(id) ON DELETE RESTRICT,
    algorithm_name TEXT NOT NULL,
    algorithm_version TEXT NOT NULL,
    scenario_name TEXT NOT NULL,
    replication_index INTEGER NOT NULL DEFAULT 1,
    dataset_size INTEGER NOT NULL,
    random_seed INTEGER NOT NULL,
    run_parameters JSONB NOT NULL DEFAULT '{}'::jsonb,
    budget_limit_try NUMERIC(12, 2) NOT NULL,
    support_slot_limit INTEGER NOT NULL,
    expected_total_net_benefit_try NUMERIC(14, 2) NOT NULL,
    mean_decision_regret_try NUMERIC(14, 2),
    tail_decision_regret_cvar_try NUMERIC(14, 2),
    runtime_ms NUMERIC(12, 3) NOT NULL,
    constraint_violation_count INTEGER NOT NULL DEFAULT 0,
    solver_status TEXT NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    -- Farklı algoritmaların, sürümlerin, senaryoların ve tekrarların sonuçları birbirine karışmaz
    CONSTRAINT uq_experiment_results_identity
        UNIQUE (experiment_run_id, algorithm_name, algorithm_version, scenario_name, replication_index),

    -- Karşılaştırılan Ar-Ge yöntemleri:
    -- 1) Mevcut risk öncelikli kural sistemi (risk_priority_rules / current_rule_engine)
    -- 2) Değer/maliyet sıralaması (value_cost_ranking)
    -- 3) Nominal MILP (nominal_milp)
    -- 4) Robust optimizasyon (robust_optimization)
    -- 5) CVaR tabanlı optimizasyon (cvar_optimization)
    -- + Referans müdahalesiz taban (no_intervention)
    CONSTRAINT chk_experiment_results_algorithm
        CHECK (
            algorithm_name IN (
                'no_intervention',
                'current_rule_engine',
                'risk_priority_rules',
                'value_cost_ranking',
                'nominal_milp',
                'robust_optimization',
                'cvar_optimization'
            )
        ),

    CONSTRAINT chk_experiment_results_text_nonempty
        CHECK (btrim(algorithm_version) <> '' AND btrim(scenario_name) <> ''),

    CONSTRAINT chk_experiment_results_counts_and_limits
        CHECK (
            replication_index >= 1
            AND dataset_size > 0
            AND budget_limit_try >= 0
            AND support_slot_limit >= 0
            AND runtime_ms >= 0
            AND constraint_violation_count >= 0
        ),

    CONSTRAINT chk_experiment_results_regret_nonneg
        CHECK (
            (mean_decision_regret_try IS NULL OR mean_decision_regret_try >= 0)
            AND (tail_decision_regret_cvar_try IS NULL OR tail_decision_regret_cvar_try >= 0)
        ),

    CONSTRAINT chk_experiment_results_solver_status
        CHECK (
            solver_status IN (
                'optimal',
                'feasible',
                'heuristic_completed',
                'timeout',
                'infeasible',
                'failed'
            )
        )
);

CREATE INDEX IF NOT EXISTS idx_experiment_results_run_algo
    ON public.experiment_results (experiment_run_id, algorithm_name, scenario_name);

-- Uygulama rolü izinleri: Deney kayıtları silinemez; sonuç satırları değiştirilemez (append-only)
REVOKE ALL ON TABLE public.experiment_runs FROM akilli_musteri_app;
GRANT SELECT, INSERT, UPDATE ON TABLE public.experiment_runs TO akilli_musteri_app;
GRANT USAGE, SELECT ON SEQUENCE public.experiment_runs_id_seq TO akilli_musteri_app;

REVOKE ALL ON TABLE public.experiment_results FROM akilli_musteri_app;
GRANT SELECT, INSERT ON TABLE public.experiment_results TO akilli_musteri_app;
GRANT USAGE, SELECT ON SEQUENCE public.experiment_results_id_seq TO akilli_musteri_app;

INSERT INTO public.schema_migrations (version, description)
VALUES ('V004', 'Ar-Ge algoritma karşılaştırma deney çalışmaları (experiment_runs) ve sonuçları (experiment_results)')
ON CONFLICT (version) DO NOTHING;

COMMIT;
