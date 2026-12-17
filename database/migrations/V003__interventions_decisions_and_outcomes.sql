-- ============================================================================
-- BMT-315 Akıllı Müşteri İlişkileri
-- Migration: V003__interventions_decisions_and_outcomes.sql
-- Sorumlu: Talha Baloğlu (feat/db-schema)
-- Açıklama:
--   1) Çok seçenekli müdahale alternatifleri (`intervention_candidates`,
--      `no_intervention` / müdahale yapılmaması seçeneği dâhil)
--   2) Optimizasyon sonucunda seçilen müdahale önerisi (`intervention_recommendations`):
--      - Aynı analizde aynı `subscriber_record_id` VE aynı mantıksal abone (`subscriber_id`)
--        için en fazla 1 müdahale seçilebilmesi (`UNIQUE (analysis_run_id, subscriber_id)`)
--      - Başka aboneye veya başka analize ait alternatifin seçilmesini engelleyen
--        bileşik yabancı anahtar (`FOREIGN KEY (selected_candidate_id, analysis_run_id, subscriber_record_id)`)
--      - Tekrar analizde eski öneriyi silmeden `is_current = FALSE` yapma ve bekleyen
--        rezerve bütçe/kapasiteyi serbest bırakma
--   3) Yetkili onay/ret kararları (`intervention_decisions`):
--      - Satır kilitlemeli (`FOR UPDATE`) bütçe ve kapasite koruması (`reserved` -> `consumed` / `released`)
--      - Güncelliğini yitirmiş (`is_current = FALSE`) önerilerin onaylanmasını engelleme
--      - Eşzamanlı çift onay ve çift kaynak tüketimini `has_active_decision` + kısmi UNIQUE dizinle engelleme
--      - Karar geri alma (`is_revoked = TRUE`) işleminde de etkin `Müşteri İlişkileri Yetkilisi`
--        rolünü zorunlu kılma, geçmişi silmeden kaynakları serbest bırakma ve varsa ilişkili
--        takip sonucunu istatistik kapsamı dışına (`is_active_for_statistics = FALSE`) çıkarma
--   4) Müdahale takip sonuçları (`intervention_outcomes`: `Geri döndü`, `Dönmedi`, `Sonuç bekliyor`):
--      - Yalnızca aktif onay (`approved` ve `is_revoked = FALSE`) kararı bulunan müdahalelere
--        sonuç atanabilmesi (reddedilen/onaysız müdahalelere sonuç atanmasının engellenmesi)
--      - Geçmişi silmeden doğru istatistik hesabı için `v_active_intervention_outcomes` ve
--        `v_active_intervention_outcome_stats` görünümleri
-- ============================================================================

SET client_encoding = 'UTF8';

BEGIN;

-- `01_schema.sql` dosyasına dokunmadan, mantıksal abone kimliği (`subscriber_id`) ile
-- kayıt kimliğini (`id`) birlikte doğrulayan bileşik anahtarı güvenceye al:
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'uq_subscribers_id_subscriber_id'
          AND conrelid = 'public.subscribers'::regclass
    ) THEN
        ALTER TABLE public.subscribers
            ADD CONSTRAINT uq_subscribers_id_subscriber_id UNIQUE (id, subscriber_id);
    END IF;
END $$;

-- ----------------------------------------------------------------------------
-- 1. Çok Seçenekli Müdahale Alternatifleri (intervention_candidates)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.intervention_candidates (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    analysis_run_id BIGINT NOT NULL,
    subscriber_record_id BIGINT NOT NULL,
    offer_code TEXT NOT NULL,
    offer_type TEXT NOT NULL,
    is_no_intervention BOOLEAN GENERATED ALWAYS AS (offer_code = 'no_intervention') STORED,
    estimated_cost_try NUMERIC(12, 2) NOT NULL,
    support_slots_required INTEGER NOT NULL,
    estimated_retention_lift NUMERIC(6, 5),
    expected_economic_benefit_try NUMERIC(12, 2) NOT NULL,
    expected_net_benefit_try NUMERIC(12, 2) NOT NULL,
    value_cost_score NUMERIC(12, 4),
    eligibility_status TEXT NOT NULL DEFAULT 'eligible',
    non_selection_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_candidates_analysis_result
        FOREIGN KEY (analysis_run_id, subscriber_record_id)
        REFERENCES public.analysis_results (analysis_run_id, subscriber_record_id)
        ON DELETE RESTRICT,

    -- Aynı analiz ve abone kaydı için her teklif kodu en fazla bir kez yer alır
    CONSTRAINT uq_candidates_run_subscriber_offer
        UNIQUE (analysis_run_id, subscriber_record_id, offer_code),

    -- Öneri tablosunun sahiplik doğrulaması (bileşik FK) için benzersiz anahtar
    CONSTRAINT uq_candidates_id_run_subscriber
        UNIQUE (id, analysis_run_id, subscriber_record_id),

    CONSTRAINT chk_candidates_offer_nonempty
        CHECK (btrim(offer_code) <> '' AND btrim(offer_type) <> ''),

    -- Maliyet ve kapasite negatif olamaz
    CONSTRAINT chk_candidates_cost_and_slots_nonneg
        CHECK (estimated_cost_try >= 0 AND support_slots_required >= 0),

    CONSTRAINT chk_candidates_lift_range
        CHECK (
            estimated_retention_lift IS NULL
            OR (estimated_retention_lift >= 0 AND estimated_retention_lift <= 1)
        ),

    CONSTRAINT chk_candidates_benefit_nonneg
        CHECK (expected_economic_benefit_try >= 0),

    -- Müdahale yapılmaması ('no_intervention') seçeneğinde maliyet, kapasite ve beklenen ek fayda 0 olmalıdır
    CONSTRAINT chk_candidates_no_intervention_zero
        CHECK (
            offer_code <> 'no_intervention'
            OR (
                estimated_cost_try = 0
                AND support_slots_required = 0
                AND expected_economic_benefit_try = 0
                AND expected_net_benefit_try = 0
            )
        ),

    CONSTRAINT chk_candidates_eligibility_status
        CHECK (eligibility_status IN ('eligible', 'ineligible', 'filtered_by_constraint'))
);

CREATE INDEX IF NOT EXISTS idx_candidates_run_subscriber
    ON public.intervention_candidates (analysis_run_id, subscriber_record_id);

-- ----------------------------------------------------------------------------
-- 2. Optimizasyon Sonucunda Seçilen Müdahale Önerisi (intervention_recommendations)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.intervention_recommendations (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    analysis_run_id BIGINT NOT NULL,
    subscriber_record_id BIGINT NOT NULL,
    subscriber_id TEXT NOT NULL,
    selected_candidate_id BIGINT NOT NULL,
    selection_rationale TEXT NOT NULL,
    selection_algorithm TEXT NOT NULL,
    constraint_affected BOOLEAN NOT NULL DEFAULT FALSE,
    expected_net_benefit_try NUMERIC(12, 2) NOT NULL,
    allocated_budget_try NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    allocated_support_slots INTEGER NOT NULL DEFAULT 0,
    resource_status TEXT NOT NULL DEFAULT 'reserved',
    has_active_decision BOOLEAN NOT NULL DEFAULT FALSE,
    is_current BOOLEAN NOT NULL DEFAULT TRUE,
    superseded_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    -- Her analiz içerisinde aynı abone anlık görüntü kaydına en fazla bir müdahale seçilebilir
    CONSTRAINT uq_recommendations_one_per_run_subscriber
        UNIQUE (analysis_run_id, subscriber_record_id),

    -- Farklı tarihli (snapshot_date) kayıtları bulunsa bile aynı analiz içerisinde
    -- her benzersiz mantıksal aboneye (subscriber_id) en fazla bir müdahale seçilebilir
    CONSTRAINT uq_recommendations_one_per_run_logical_subscriber
        UNIQUE (analysis_run_id, subscriber_id),

    -- Kaydedilen subscriber_id mutlaka ilgili subscribers satırının kimliğiyle eşleşmelidir
    CONSTRAINT fk_recommendations_subscriber_identity
        FOREIGN KEY (subscriber_record_id, subscriber_id)
        REFERENCES public.subscribers (id, subscriber_id)
        ON DELETE RESTRICT,

    -- Seçilen alternatif mutlaka AYNI analiz ve AYNI abone kaydına ait olmalıdır
    CONSTRAINT fk_recommendations_selected_candidate_owner
        FOREIGN KEY (selected_candidate_id, analysis_run_id, subscriber_record_id)
        REFERENCES public.intervention_candidates (id, analysis_run_id, subscriber_record_id)
        ON DELETE RESTRICT,

    CONSTRAINT chk_recommendations_text_nonempty
        CHECK (
            btrim(subscriber_id) <> ''
            AND btrim(selection_rationale) <> ''
            AND btrim(selection_algorithm) <> ''
        ),

    CONSTRAINT chk_recommendations_selection_algorithm
        CHECK (
            selection_algorithm IN (
                'no_intervention',
                'legacy_risk_rule',
                'risk_priority_multi_offer',
                'value_cost_greedy',
                'nominal_milp',
                'robust_bertsimas_sim',
                'cvar_utility'
            )
        ),

    CONSTRAINT chk_recommendations_allocated_nonneg
        CHECK (allocated_budget_try >= 0 AND allocated_support_slots >= 0),

    CONSTRAINT chk_recommendations_resource_status
        CHECK (resource_status IN ('none', 'reserved', 'consumed', 'released')),

    CONSTRAINT chk_recommendations_currency_consistency
        CHECK (
            (is_current = TRUE AND superseded_at IS NULL)
            OR (is_current = FALSE)
        )
);

-- Mevcut veritabanında önceki V003 tablosu varsa kayıpsız yükseltme (idempotent upgrade)
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'intervention_recommendations'
          AND column_name = 'subscriber_id'
    ) THEN
        ALTER TABLE public.intervention_recommendations
            ADD COLUMN subscriber_id TEXT;

        UPDATE public.intervention_recommendations r
        SET subscriber_id = s.subscriber_id
        FROM public.subscribers s
        WHERE s.id = r.subscriber_record_id;

        ALTER TABLE public.intervention_recommendations
            ALTER COLUMN subscriber_id SET NOT NULL;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'intervention_recommendations'
          AND column_name = 'has_active_decision'
    ) THEN
        ALTER TABLE public.intervention_recommendations
            ADD COLUMN has_active_decision BOOLEAN NOT NULL DEFAULT FALSE;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'uq_recommendations_one_per_run_logical_subscriber'
          AND conrelid = 'public.intervention_recommendations'::regclass
    ) THEN
        ALTER TABLE public.intervention_recommendations
            ADD CONSTRAINT uq_recommendations_one_per_run_logical_subscriber
            UNIQUE (analysis_run_id, subscriber_id);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'fk_recommendations_subscriber_identity'
          AND conrelid = 'public.intervention_recommendations'::regclass
    ) THEN
        ALTER TABLE public.intervention_recommendations
            ADD CONSTRAINT fk_recommendations_subscriber_identity
            FOREIGN KEY (subscriber_record_id, subscriber_id)
            REFERENCES public.subscribers (id, subscriber_id)
            ON DELETE RESTRICT;
    END IF;
END $$;

ALTER TABLE public.intervention_recommendations
    DROP CONSTRAINT IF EXISTS chk_recommendations_selection_algorithm;
ALTER TABLE public.intervention_recommendations
    ADD CONSTRAINT chk_recommendations_selection_algorithm
    CHECK (
        selection_algorithm IN (
            'no_intervention',
            'legacy_risk_rule',
            'risk_priority_multi_offer',
            'value_cost_greedy',
            'nominal_milp',
            'robust_bertsimas_sim',
            'cvar_utility'
        )
    );

-- Bir mantıksal abone (subscriber_id) için tüm tarihler genelinde aynı anda en fazla 1 güncel öneri bulunabilir
DROP INDEX IF EXISTS public.uq_recommendations_current_per_record;
CREATE UNIQUE INDEX IF NOT EXISTS uq_recommendations_current_per_logical_subscriber
    ON public.intervention_recommendations (subscriber_id)
    WHERE is_current = TRUE;

CREATE INDEX IF NOT EXISTS idx_recommendations_current
    ON public.intervention_recommendations (is_current, analysis_run_id);

-- ----------------------------------------------------------------------------
-- Trigger: Öneri oluşturulurken mantıksal abone kimliği doğrulaması, uygunluk
-- kontrolü, önceki analize ait güncel önerinin geçmişi korunarak düşürülmesi
-- ve bütçe/kapasite rezervasyonu (FOR UPDATE)
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.fn_recommendations_before_insert()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_cand                  RECORD;
    v_run                   RECORD;
    v_settings              RECORD;
    v_logical_subscriber_id TEXT;
    v_old_rec               RECORD;
BEGIN
    -- 1) İlgili abone kaydını ve mantıksal subscriber_id değerini doğrula
    SELECT subscriber_id INTO v_logical_subscriber_id
    FROM public.subscribers
    WHERE id = NEW.subscriber_record_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION USING
            ERRCODE = '23503',
            MESSAGE = 'Öneri oluşturulacak abone kaydı (subscriber_record_id) bulunamadı.';
    END IF;

    IF NEW.subscriber_id IS NULL OR btrim(NEW.subscriber_id) = '' THEN
        NEW.subscriber_id := v_logical_subscriber_id;
    ELSIF NEW.subscriber_id <> v_logical_subscriber_id THEN
        RAISE EXCEPTION USING
            ERRCODE = '23503',
            MESSAGE = format(
                'Gönderilen subscriber_id (%s) abone kaydının gerçek kimliğiyle (%s) eşleşmiyor.',
                NEW.subscriber_id,
                v_logical_subscriber_id
            );
    END IF;

    NEW.has_active_decision := FALSE;

    -- 2) Seçilen adayı doğrula ve gerçek maliyet/kapasite değerlerini adaydan al
    SELECT
        id,
        offer_code,
        estimated_cost_try,
        support_slots_required,
        expected_net_benefit_try,
        eligibility_status
    INTO v_cand
    FROM public.intervention_candidates
    WHERE id = NEW.selected_candidate_id
       AND analysis_run_id = NEW.analysis_run_id
       AND subscriber_record_id = NEW.subscriber_record_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION USING
            ERRCODE = '23503',
            MESSAGE = 'Seçilen müdahale alternatifi ilgili abone ve analiz çalışmasına ait değil.';
    END IF;

    IF v_cand.eligibility_status <> 'eligible' THEN
        RAISE EXCEPTION USING
            ERRCODE = '23514',
            MESSAGE = format(
                'Uygun olmayan (%s) müdahale alternatifi öneri olarak seçilemez.',
                v_cand.eligibility_status
            );
    END IF;

    NEW.allocated_budget_try    := v_cand.estimated_cost_try;
    NEW.allocated_support_slots := v_cand.support_slots_required;

    -- Aynı analiz çalışması içinde aynı abone kaydı veya aynı mantıksal subscriber_id için
    -- zaten bir öneri varsa bütçe/geçmiş güncellemesi yapmadan doğrudan tablo UNIQUE kısıtına bırak:
    IF EXISTS (
        SELECT 1
        FROM public.intervention_recommendations r
        WHERE r.analysis_run_id = NEW.analysis_run_id
          AND (r.subscriber_record_id = NEW.subscriber_record_id OR r.subscriber_id = v_logical_subscriber_id)
    ) THEN
        RETURN NEW;
    END IF;

    -- 3) Farklı (önceki) analizlere ait güncel öneri varsa silmeden is_current = FALSE yap
    --    ve bekleyen ('reserved') kaynaklarını serbest bırak
    IF NEW.is_current THEN
        FOR v_old_rec IN
            SELECT r.id, r.analysis_run_id, r.allocated_budget_try, r.allocated_support_slots, r.resource_status
            FROM public.intervention_recommendations r
            WHERE r.subscriber_id = v_logical_subscriber_id
              AND r.analysis_run_id <> NEW.analysis_run_id
              AND r.is_current = TRUE
            ORDER BY r.analysis_run_id, r.id
            FOR UPDATE OF r
        LOOP
            IF v_old_rec.resource_status = 'reserved' THEN
                UPDATE public.analysis_runs
                SET reserved_budget_try    = reserved_budget_try - v_old_rec.allocated_budget_try,
                    reserved_support_slots = reserved_support_slots - v_old_rec.allocated_support_slots
                WHERE id = v_old_rec.analysis_run_id;

                SELECT * INTO v_settings
                FROM public.system_settings
                WHERE id = 1
                FOR UPDATE;

                IF FOUND AND v_settings.budget_mode = 'global_pool' THEN
                    UPDATE public.system_settings
                    SET global_reserved_budget_try    = GREATEST(global_reserved_budget_try - v_old_rec.allocated_budget_try, 0),
                        global_reserved_support_slots = GREATEST(global_reserved_support_slots - v_old_rec.allocated_support_slots, 0),
                        updated_at                    = CURRENT_TIMESTAMP
                    WHERE id = 1;
                END IF;

                UPDATE public.intervention_recommendations
                SET is_current      = FALSE,
                    superseded_at   = CURRENT_TIMESTAMP,
                    resource_status = 'released'
                WHERE id = v_old_rec.id;
            ELSE
                UPDATE public.intervention_recommendations
                SET is_current    = FALSE,
                    superseded_at = CURRENT_TIMESTAMP
                WHERE id = v_old_rec.id;
            END IF;
        END LOOP;
    ELSE
        IF NEW.superseded_at IS NULL THEN
            NEW.superseded_at := CURRENT_TIMESTAMP;
        END IF;
    END IF;

    -- 4) Yeni öneri için bütçe ve destek kapasitesini satır kilidiyle (FOR UPDATE) ayır
    IF NEW.is_current AND (NEW.allocated_budget_try > 0 OR NEW.allocated_support_slots > 0) THEN
        SELECT * INTO v_run
        FROM public.analysis_runs
        WHERE id = NEW.analysis_run_id
        FOR UPDATE;

        IF v_run.reserved_budget_try + v_run.consumed_budget_try + NEW.allocated_budget_try > v_run.initial_budget_try THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = format(
                    'Analiz bütçesi aşıldı: kalan bütçe %s TL, gereken %s TL.',
                    v_run.initial_budget_try - v_run.reserved_budget_try - v_run.consumed_budget_try,
                    NEW.allocated_budget_try
                );
        END IF;

        IF v_run.reserved_support_slots + v_run.consumed_support_slots + NEW.allocated_support_slots > v_run.initial_support_slots THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = format(
                    'Analiz destek kapasitesi aşıldı: kalan slot %s, gereken %s.',
                    v_run.initial_support_slots - v_run.reserved_support_slots - v_run.consumed_support_slots,
                    NEW.allocated_support_slots
                );
        END IF;

        SELECT * INTO v_settings
        FROM public.system_settings
        WHERE id = 1
        FOR UPDATE;

        IF FOUND AND v_settings.budget_mode = 'global_pool' THEN
            IF v_settings.global_reserved_budget_try + v_settings.global_consumed_budget_try + NEW.allocated_budget_try > v_settings.global_budget_limit_try THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23514',
                    MESSAGE = 'Ortak sistem bütçesi sınırı bu öneri rezervasyonu için yetersiz.';
            END IF;
            IF v_settings.global_reserved_support_slots + v_settings.global_consumed_support_slots + NEW.allocated_support_slots > v_settings.global_support_slot_limit THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23514',
                    MESSAGE = 'Ortak sistem destek kapasitesi sınırı bu öneri rezervasyonu için yetersiz.';
            END IF;

            UPDATE public.system_settings
            SET global_reserved_budget_try    = global_reserved_budget_try + NEW.allocated_budget_try,
                global_reserved_support_slots = global_reserved_support_slots + NEW.allocated_support_slots,
                updated_at                    = CURRENT_TIMESTAMP
            WHERE id = 1;
        END IF;

        UPDATE public.analysis_runs
        SET reserved_budget_try    = reserved_budget_try + NEW.allocated_budget_try,
            reserved_support_slots = reserved_support_slots + NEW.allocated_support_slots
        WHERE id = NEW.analysis_run_id;

        NEW.resource_status := 'reserved';
    ELSE
        NEW.resource_status := 'none';
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_recommendations_before_insert ON public.intervention_recommendations;
CREATE TRIGGER trg_recommendations_before_insert
    BEFORE INSERT ON public.intervention_recommendations
    FOR EACH ROW
    EXECUTE FUNCTION public.fn_recommendations_before_insert();

CREATE OR REPLACE FUNCTION public.fn_recommendations_protect_identity()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.analysis_run_id <> OLD.analysis_run_id
       OR NEW.subscriber_record_id <> OLD.subscriber_record_id
       OR NEW.subscriber_id <> OLD.subscriber_id
       OR NEW.selected_candidate_id <> OLD.selected_candidate_id
       OR NEW.allocated_budget_try <> OLD.allocated_budget_try
       OR NEW.allocated_support_slots <> OLD.allocated_support_slots THEN
        RAISE EXCEPTION USING
            ERRCODE = '23514',
            MESSAGE = 'Önerinin kimlik, abone, alternatif ve kaynak tutarı alanları sonradan değiştirilemez.';
    END IF;

    IF NOT OLD.is_current AND NEW.is_current THEN
        RAISE EXCEPTION USING
            ERRCODE = '23514',
            MESSAGE = 'Güncelliğini yitirmiş (superseded) bir öneri tekrar güncel hâle getirilemez.';
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_recommendations_protect_identity ON public.intervention_recommendations;
CREATE TRIGGER trg_recommendations_protect_identity
    BEFORE UPDATE ON public.intervention_recommendations
    FOR EACH ROW
    EXECUTE FUNCTION public.fn_recommendations_protect_identity();

-- ----------------------------------------------------------------------------
-- 3. Yetkili Onay / Ret Kararları (intervention_decisions)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.intervention_decisions (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    recommendation_id BIGINT NOT NULL
        REFERENCES public.intervention_recommendations(id) ON DELETE RESTRICT,
    decided_by_user_id BIGINT NOT NULL
        REFERENCES public.user_accounts(id) ON DELETE RESTRICT,
    decision TEXT NOT NULL,
    decision_label TEXT GENERATED ALWAYS AS (
        CASE decision
            WHEN 'approved' THEN 'Onaylandı'
            WHEN 'rejected' THEN 'Reddedildi'
        END
    ) STORED,
    decision_reason TEXT,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    is_revoked BOOLEAN NOT NULL DEFAULT FALSE,
    revoked_at TIMESTAMPTZ,
    revoked_by_user_id BIGINT
        REFERENCES public.user_accounts(id) ON DELETE RESTRICT,
    revocation_reason TEXT,

    CONSTRAINT chk_decisions_type
        CHECK (decision IN ('approved', 'rejected')),

    CONSTRAINT chk_decisions_revocation_consistency
        CHECK (
            (is_revoked = FALSE AND revoked_at IS NULL AND revoked_by_user_id IS NULL)
            OR (is_revoked = TRUE AND revoked_at IS NOT NULL AND revoked_by_user_id IS NOT NULL AND revoked_at >= decided_at)
        )
);

-- Aynı müdahale önerisi için aynı anda yalnızca TEK bir aktif (geri alınmamış) karar olabilir
CREATE UNIQUE INDEX IF NOT EXISTS uq_decisions_one_active_per_recommendation
    ON public.intervention_decisions (recommendation_id)
    WHERE is_revoked = FALSE;

CREATE INDEX IF NOT EXISTS idx_decisions_recommendation_history
    ON public.intervention_decisions (recommendation_id, decided_at DESC);

CREATE OR REPLACE FUNCTION public.fn_decisions_enforce_rules_and_resources()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_user            RECORD;
    v_rev_user        RECORD;
    v_rec             RECORD;
    v_run             RECORD;
    v_settings        RECORD;
    v_next_res_status TEXT;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.is_revoked THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Yeni karar doğrudan geri alınmış (is_revoked=true) olarak eklenemez.';
        END IF;

        -- 1) Yetkili rol ve hesap durumu kontrolü (Görev Planı §4.5)
        SELECT id, role, status INTO v_user
        FROM public.user_accounts
        WHERE id = NEW.decided_by_user_id;

        IF NOT FOUND OR v_user.status <> 'active' OR v_user.role <> 'Müşteri İlişkileri Yetkilisi' THEN
            RAISE EXCEPTION USING
                ERRCODE = '42501',
                MESSAGE = 'Müdahale önerisini yalnızca etkin durumdaki Müşteri İlişkileri Yetkilisi onaylayabilir veya reddedebilir.';
        END IF;

        -- 2) Öneriyi, analiz çalışmasını ve sistem ayarlarını deterministik sırayla kilitle (FOR UPDATE)
        SELECT * INTO v_rec
        FROM public.intervention_recommendations
        WHERE id = NEW.recommendation_id
        FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION USING
                ERRCODE = '23503',
                MESSAGE = 'Karar verilecek müdahale önerisi bulunamadı.';
        END IF;

        IF NOT v_rec.is_current THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Güncelliğini yitirmiş (eski analize ait) müdahale önerisi onaylanamaz veya reddedilemez.';
        END IF;

        -- Eşzamanlı çift onay/karar koruması: FOR UPDATE ile yeniden okunan has_active_decision bayrağı
        -- sayesinde 0 TL / 0 slot öneriler dâhil tüm eşzamanlı bağlantılarda ikinci karar anında reddedilir
        IF v_rec.has_active_decision OR EXISTS (
            SELECT 1 FROM public.intervention_decisions
            WHERE recommendation_id = NEW.recommendation_id
              AND is_revoked = FALSE
        ) THEN
            RAISE EXCEPTION USING
                ERRCODE = '23505',
                MESSAGE = 'Bu müdahale önerisi için zaten aktif bir karar bulunuyor (çift onay/karar engellendi).';
        END IF;

        SELECT * INTO v_run
        FROM public.analysis_runs
        WHERE id = v_rec.analysis_run_id
        FOR UPDATE;

        SELECT * INTO v_settings
        FROM public.system_settings
        WHERE id = 1
        FOR UPDATE;

        v_next_res_status := v_rec.resource_status;

        -- 3) Kaynak durumunu tutarlı biçimde güncelle (çift kaynak tüketimi engellenir)
        IF NEW.decision = 'approved' THEN
            IF v_rec.allocated_budget_try > 0 OR v_rec.allocated_support_slots > 0 THEN
                IF v_rec.resource_status = 'consumed' THEN
                    RAISE EXCEPTION USING
                        ERRCODE = '23505',
                        MESSAGE = 'Bu müdahale zaten kaynak tüketmektedir.';
                ELSIF v_rec.resource_status = 'reserved' THEN
                    UPDATE public.analysis_runs
                    SET reserved_budget_try    = reserved_budget_try - v_rec.allocated_budget_try,
                        consumed_budget_try    = consumed_budget_try + v_rec.allocated_budget_try,
                        reserved_support_slots = reserved_support_slots - v_rec.allocated_support_slots,
                        consumed_support_slots = consumed_support_slots + v_rec.allocated_support_slots
                    WHERE id = v_rec.analysis_run_id;
                ELSIF v_rec.resource_status = 'released' THEN
                    IF v_run.reserved_budget_try + v_run.consumed_budget_try + v_rec.allocated_budget_try > v_run.initial_budget_try
                       OR v_run.reserved_support_slots + v_run.consumed_support_slots + v_rec.allocated_support_slots > v_run.initial_support_slots THEN
                        RAISE EXCEPTION USING
                            ERRCODE = '23514',
                            MESSAGE = 'Yeniden onay için analiz bütçesi veya destek kapasitesi yetersiz.';
                    END IF;

                    UPDATE public.analysis_runs
                    SET consumed_budget_try    = consumed_budget_try + v_rec.allocated_budget_try,
                        consumed_support_slots = consumed_support_slots + v_rec.allocated_support_slots
                    WHERE id = v_rec.analysis_run_id;
                END IF;

                IF FOUND AND v_settings.budget_mode = 'global_pool' THEN
                    IF v_rec.resource_status = 'reserved' THEN
                        UPDATE public.system_settings
                        SET global_reserved_budget_try    = GREATEST(global_reserved_budget_try - v_rec.allocated_budget_try, 0),
                            global_consumed_budget_try    = global_consumed_budget_try + v_rec.allocated_budget_try,
                            global_reserved_support_slots = GREATEST(global_reserved_support_slots - v_rec.allocated_support_slots, 0),
                            global_consumed_support_slots = global_consumed_support_slots + v_rec.allocated_support_slots,
                            updated_at                    = CURRENT_TIMESTAMP
                        WHERE id = 1;
                    ELSIF v_rec.resource_status = 'released' THEN
                        IF v_settings.global_reserved_budget_try + v_settings.global_consumed_budget_try + v_rec.allocated_budget_try > v_settings.global_budget_limit_try
                           OR v_settings.global_reserved_support_slots + v_settings.global_consumed_support_slots + v_rec.allocated_support_slots > v_settings.global_support_slot_limit THEN
                            RAISE EXCEPTION USING
                                ERRCODE = '23514',
                                MESSAGE = 'Eşzamanlı onay kontrolü: Ortak sistem bütçesi veya destek kapasitesi aşıldı.';
                        END IF;

                        UPDATE public.system_settings
                        SET global_consumed_budget_try    = global_consumed_budget_try + v_rec.allocated_budget_try,
                            global_consumed_support_slots = global_consumed_support_slots + v_rec.allocated_support_slots,
                            updated_at                    = CURRENT_TIMESTAMP
                        WHERE id = 1;
                    END IF;
                END IF;

                v_next_res_status := 'consumed';
            END IF;

        ELSIF NEW.decision = 'rejected' THEN
            IF v_rec.resource_status = 'reserved' THEN
                UPDATE public.analysis_runs
                SET reserved_budget_try    = reserved_budget_try - v_rec.allocated_budget_try,
                    reserved_support_slots = reserved_support_slots - v_rec.allocated_support_slots
                WHERE id = v_rec.analysis_run_id;

                IF FOUND AND v_settings.budget_mode = 'global_pool' THEN
                    UPDATE public.system_settings
                    SET global_reserved_budget_try    = GREATEST(global_reserved_budget_try - v_rec.allocated_budget_try, 0),
                        global_reserved_support_slots = GREATEST(global_reserved_support_slots - v_rec.allocated_support_slots, 0),
                        updated_at                    = CURRENT_TIMESTAMP
                    WHERE id = 1;
                END IF;

                v_next_res_status := 'released';
            END IF;
        END IF;

        UPDATE public.intervention_recommendations
        SET resource_status     = v_next_res_status,
            has_active_decision = TRUE
        WHERE id = v_rec.id;

        RETURN NEW;

    ELSIF TG_OP = 'UPDATE' THEN
        -- Karar geçmişinin temel alanları kesinlikle değiştirilemez
        IF NEW.recommendation_id <> OLD.recommendation_id
           OR NEW.decided_by_user_id <> OLD.decided_by_user_id
           OR NEW.decision <> OLD.decision
           OR NEW.decided_at <> OLD.decided_at
           OR NEW.decision_reason IS DISTINCT FROM OLD.decision_reason THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Karar geçmişi kayıtlarının karar türü, zamanı, kullanıcısı veya gerekçesi değiştirilemez.';
        END IF;

        IF OLD.is_revoked THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Geri alınmış bir karar kaydı tekrar aktif hâle getirilemez; yeni karar kaydı oluşturulmalıdır.';
        END IF;

        IF NOT NEW.is_revoked THEN
            RETURN NEW;
        END IF;

        -- Geri alma işlemini YALNIZCA etkin durumdaki Müşteri İlişkileri Yetkilisi yapabilir
        SELECT id, role, status INTO v_rev_user
        FROM public.user_accounts
        WHERE id = NEW.revoked_by_user_id;

        IF NOT FOUND OR v_rev_user.status <> 'active' OR v_rev_user.role <> 'Müşteri İlişkileri Yetkilisi' THEN
            RAISE EXCEPTION USING
                ERRCODE = '42501',
                MESSAGE = 'Müdahale kararını yalnızca etkin durumdaki Müşteri İlişkileri Yetkilisi geri alabilir.';
        END IF;

        IF NEW.revoked_at IS NULL THEN
            NEW.revoked_at := CURRENT_TIMESTAMP;
        END IF;

        -- Öneriyi, analiz çalışmasını ve sistem ayarlarını deterministik sırayla kilitle
        SELECT * INTO v_rec
        FROM public.intervention_recommendations
        WHERE id = NEW.recommendation_id
        FOR UPDATE;

        SELECT * INTO v_run
        FROM public.analysis_runs
        WHERE id = v_rec.analysis_run_id
        FOR UPDATE;

        SELECT * INTO v_settings
        FROM public.system_settings
        WHERE id = 1
        FOR UPDATE;

        v_next_res_status := v_rec.resource_status;

        IF OLD.decision = 'approved' AND v_rec.resource_status = 'consumed' THEN
            UPDATE public.analysis_runs
            SET consumed_budget_try    = consumed_budget_try - v_rec.allocated_budget_try,
                consumed_support_slots = consumed_support_slots - v_rec.allocated_support_slots
            WHERE id = v_rec.analysis_run_id;

            IF FOUND AND v_settings.budget_mode = 'global_pool' THEN
                UPDATE public.system_settings
                SET global_consumed_budget_try    = GREATEST(global_consumed_budget_try - v_rec.allocated_budget_try, 0),
                    global_consumed_support_slots = GREATEST(global_consumed_support_slots - v_rec.allocated_support_slots, 0),
                    updated_at                    = CURRENT_TIMESTAMP
                WHERE id = 1;
            END IF;

            v_next_res_status := 'released';
        END IF;

        UPDATE public.intervention_recommendations
        SET resource_status     = v_next_res_status,
            has_active_decision = FALSE
        WHERE id = v_rec.id;

        -- Onay kararı geri alındığında varsa mevcut takip sonucunu silmeden geçmişte koru,
        -- ancak istatistik kapsamı dışına çıkar (is_active_for_statistics = FALSE):
        IF OLD.decision = 'approved' THEN
            UPDATE public.intervention_outcomes
            SET is_active_for_statistics = FALSE,
                invalidated_at           = NEW.revoked_at,
                invalidation_reason      = COALESCE(
                    NULLIF(btrim(NEW.revocation_reason), ''),
                    'İlgili müdahale onay kararı geri alındığı için takip sonucu istatistik kapsamı dışına çıkarıldı.'
                ),
                updated_at               = CURRENT_TIMESTAMP
            WHERE recommendation_id = NEW.recommendation_id
              AND is_active_for_statistics = TRUE;
        END IF;

        RETURN NEW;
    END IF;

    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS trg_decisions_enforce_rules_and_resources ON public.intervention_decisions;
CREATE TRIGGER trg_decisions_enforce_rules_and_resources
    BEFORE INSERT OR UPDATE ON public.intervention_decisions
    FOR EACH ROW
    EXECUTE FUNCTION public.fn_decisions_enforce_rules_and_resources();

-- Ortak havuz (global_pool) moduna geçildiğinde mevcut aktif öneri/onay kaynaklarını otomatik senkronize et
CREATE OR REPLACE FUNCTION public.fn_system_settings_sync_global_pool()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.budget_mode = 'global_pool' AND OLD.budget_mode IS DISTINCT FROM 'global_pool' THEN
        SELECT
            COALESCE(SUM(allocated_budget_try) FILTER (WHERE is_current = TRUE AND resource_status = 'reserved'), 0.00),
            COALESCE(SUM(allocated_support_slots) FILTER (WHERE is_current = TRUE AND resource_status = 'reserved'), 0),
            COALESCE(SUM(allocated_budget_try) FILTER (WHERE resource_status = 'consumed'), 0.00),
            COALESCE(SUM(allocated_support_slots) FILTER (WHERE resource_status = 'consumed'), 0)
        INTO
            NEW.global_reserved_budget_try,
            NEW.global_reserved_support_slots,
            NEW.global_consumed_budget_try,
            NEW.global_consumed_support_slots
        FROM public.intervention_recommendations;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_system_settings_sync_global_pool ON public.system_settings;
CREATE TRIGGER trg_system_settings_sync_global_pool
    BEFORE UPDATE ON public.system_settings
    FOR EACH ROW
    EXECUTE FUNCTION public.fn_system_settings_sync_global_pool();

-- ----------------------------------------------------------------------------
-- 4. Müdahale Takip Sonuçları (intervention_outcomes)
--    Yetkilinin onay kararından ayrı saklanır (İK-005); ancak YALNIZCA aktif
--    onay (`approved` ve `is_revoked = FALSE`) kararı bulunan müdahalelere
--    atanabilir. Onay geri alındığında satır silinmez, `is_active_for_statistics`
--    `FALSE` yapılarak istatistik bütünlüğü korunur.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.intervention_outcomes (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    recommendation_id BIGINT NOT NULL
        REFERENCES public.intervention_recommendations(id) ON DELETE RESTRICT,
    approval_decision_id BIGINT NOT NULL
        REFERENCES public.intervention_decisions(id) ON DELETE RESTRICT,
    outcome_status TEXT NOT NULL DEFAULT 'Sonuç bekliyor',
    followup_started_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    followup_ends_at TIMESTAMPTZ,
    resolved_at TIMESTAMPTZ,
    resubscribed_in_followup BOOLEAN,
    followup_window_logins INTEGER,
    is_simulated_scenario BOOLEAN NOT NULL DEFAULT TRUE,
    is_active_for_statistics BOOLEAN NOT NULL DEFAULT TRUE,
    invalidated_at TIMESTAMPTZ,
    invalidation_reason TEXT,
    notes TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT uq_outcomes_one_per_approval_decision
        UNIQUE (approval_decision_id),

    CONSTRAINT chk_outcomes_status
        CHECK (outcome_status IN ('Geri döndü', 'Dönmedi', 'Sonuç bekliyor')),

    CONSTRAINT chk_outcomes_followup_dates
        CHECK (
            (followup_ends_at IS NULL OR followup_ends_at >= followup_started_at)
            AND (resolved_at IS NULL OR resolved_at >= followup_started_at)
        ),

    CONSTRAINT chk_outcomes_logins_nonneg
        CHECK (followup_window_logins IS NULL OR followup_window_logins >= 0),

    CONSTRAINT chk_outcomes_pending_consistency
        CHECK (
            (outcome_status = 'Sonuç bekliyor' AND resolved_at IS NULL AND resubscribed_in_followup IS NULL)
            OR (outcome_status IN ('Geri döndü', 'Dönmedi'))
        ),

    CONSTRAINT chk_outcomes_validity_consistency
        CHECK (
            (is_active_for_statistics = TRUE AND invalidated_at IS NULL AND invalidation_reason IS NULL)
            OR (
                is_active_for_statistics = FALSE
                AND invalidated_at IS NOT NULL
                AND invalidation_reason IS NOT NULL
                AND btrim(invalidation_reason) <> ''
            )
        )
);

-- Mevcut veritabanında önceki V003 tablosu varsa kayıpsız yükseltme (idempotent upgrade)
ALTER TABLE public.intervention_outcomes
    DROP CONSTRAINT IF EXISTS intervention_outcomes_recommendation_id_key;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'intervention_outcomes'
          AND column_name = 'approval_decision_id'
    ) THEN
        ALTER TABLE public.intervention_outcomes
            ADD COLUMN approval_decision_id BIGINT
            REFERENCES public.intervention_decisions(id) ON DELETE RESTRICT;

        UPDATE public.intervention_outcomes o
        SET approval_decision_id = d.id
        FROM public.intervention_decisions d
        WHERE d.recommendation_id = o.recommendation_id
          AND d.decision = 'approved'
          AND d.is_revoked = FALSE;

        ALTER TABLE public.intervention_outcomes
            ALTER COLUMN approval_decision_id SET NOT NULL;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'intervention_outcomes'
          AND column_name = 'is_active_for_statistics'
    ) THEN
        ALTER TABLE public.intervention_outcomes
            ADD COLUMN is_active_for_statistics BOOLEAN NOT NULL DEFAULT TRUE,
            ADD COLUMN invalidated_at TIMESTAMPTZ,
            ADD COLUMN invalidation_reason TEXT;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'uq_outcomes_one_per_approval_decision'
          AND conrelid = 'public.intervention_outcomes'::regclass
    ) THEN
        ALTER TABLE public.intervention_outcomes
            ADD CONSTRAINT uq_outcomes_one_per_approval_decision UNIQUE (approval_decision_id);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_outcomes_validity_consistency'
          AND conrelid = 'public.intervention_outcomes'::regclass
    ) THEN
        ALTER TABLE public.intervention_outcomes
            ADD CONSTRAINT chk_outcomes_validity_consistency
            CHECK (
                (is_active_for_statistics = TRUE AND invalidated_at IS NULL AND invalidation_reason IS NULL)
                OR (
                    is_active_for_statistics = FALSE
                    AND invalidated_at IS NOT NULL
                    AND invalidation_reason IS NOT NULL
                    AND btrim(invalidation_reason) <> ''
                )
            );
    END IF;
END $$;

-- Aynı müdahale önerisi için aynı anda en fazla TEK aktif (istatistiğe dâhil) takip sonucu bulunabilir
CREATE UNIQUE INDEX IF NOT EXISTS uq_outcomes_one_active_per_recommendation
    ON public.intervention_outcomes (recommendation_id)
    WHERE is_active_for_statistics = TRUE;

CREATE OR REPLACE FUNCTION public.fn_outcomes_enforce_active_approval()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_active_approval RECORD;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NOT NEW.is_active_for_statistics THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Yeni müdahale takip sonucu doğrudan pasif (is_active_for_statistics=false) olarak eklenemez.';
        END IF;

        PERFORM 1
        FROM public.intervention_recommendations
        WHERE id = NEW.recommendation_id
        FOR UPDATE;

        SELECT id, decision, is_revoked INTO v_active_approval
        FROM public.intervention_decisions
        WHERE recommendation_id = NEW.recommendation_id
          AND decision = 'approved'
          AND is_revoked = FALSE;

        IF NOT FOUND THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Reddedilen, onaylanmamış veya onayı geri alınmış müdahalelere müşteri takip sonucu (Geri döndü / Dönmedi / Sonuç bekliyor) atanamaz.';
        END IF;

        IF NEW.approval_decision_id IS NULL THEN
            NEW.approval_decision_id := v_active_approval.id;
        ELSIF NEW.approval_decision_id <> v_active_approval.id THEN
            RAISE EXCEPTION USING
                ERRCODE = '23503',
                MESSAGE = 'Gönderilen approval_decision_id ilgili önerinin aktif onay kararıyla eşleşmiyor.';
        END IF;

        RETURN NEW;

    ELSIF TG_OP = 'UPDATE' THEN
        IF NEW.recommendation_id <> OLD.recommendation_id
           OR NEW.approval_decision_id <> OLD.approval_decision_id THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Takip sonucunun bağlı olduğu öneri ve onay kararı kimlikleri değiştirilemez.';
        END IF;

        IF NOT OLD.is_active_for_statistics THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'İstatistik kapsamı dışına çıkarılmış (onayı geri alınmış) geçmiş takip sonucu değiştirilemez veya yeniden aktif edilemez.';
        END IF;

        -- Karar geri alındığında tetiklenen pasifleştirme geçişi (geçmiş outcome_status korunur)
        IF OLD.is_active_for_statistics AND NOT NEW.is_active_for_statistics THEN
            IF NEW.outcome_status <> OLD.outcome_status THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23514',
                    MESSAGE = 'Takip sonucu pasifleştirilirken geçmiş sonuç durumu (outcome_status) değiştirilemez.';
            END IF;
            IF NEW.invalidated_at IS NULL THEN
                NEW.invalidated_at := CURRENT_TIMESTAMP;
            END IF;
            RETURN NEW;
        END IF;

        -- Aktif sonuç güncellenirken (ör. Sonuç bekliyor -> Geri döndü / Dönmedi) onay kararı hâlâ aktif olmalı
        IF NOT EXISTS (
            SELECT 1
            FROM public.intervention_decisions
            WHERE id = NEW.approval_decision_id
              AND recommendation_id = NEW.recommendation_id
              AND decision = 'approved'
              AND is_revoked = FALSE
        ) THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Aktif onay kararı bulunmayan veya onayı geri alınmış müdahalenin takip sonucu güncellenemez.';
        END IF;

        RETURN NEW;
    END IF;

    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS trg_outcomes_enforce_active_approval ON public.intervention_outcomes;
CREATE TRIGGER trg_outcomes_enforce_active_approval
    BEFORE INSERT OR UPDATE ON public.intervention_outcomes
    FOR EACH ROW
    EXECUTE FUNCTION public.fn_outcomes_enforce_active_approval();

-- ----------------------------------------------------------------------------
-- 5. Aktif Müdahale Sonuçları ve Doğru İstatistik Görünümleri
--    Reddedilen veya onayı geri alınan müdahaleleri dışarıda bırakarak
--    yalnızca aktif onaylı ve uygulanan müdahalelerin istatistiklerini hesaplar.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE VIEW public.v_active_intervention_outcomes AS
SELECT
    o.id AS outcome_id,
    r.analysis_run_id,
    r.id AS recommendation_id,
    r.subscriber_record_id,
    r.subscriber_id,
    c.offer_code,
    c.offer_type,
    d.id AS approval_decision_id,
    d.decided_by_user_id,
    d.decided_at,
    o.outcome_status,
    o.followup_started_at,
    o.followup_ends_at,
    o.resolved_at,
    o.resubscribed_in_followup,
    o.followup_window_logins,
    o.is_simulated_scenario,
    o.notes
FROM public.intervention_outcomes o
JOIN public.intervention_decisions d
  ON d.id = o.approval_decision_id
 AND d.decision = 'approved'
 AND d.is_revoked = FALSE
JOIN public.intervention_recommendations r
  ON r.id = o.recommendation_id
JOIN public.intervention_candidates c
  ON c.id = r.selected_candidate_id
WHERE o.is_active_for_statistics = TRUE;

CREATE OR REPLACE VIEW public.v_active_intervention_outcome_stats AS
SELECT
    analysis_run_id,
    COUNT(*) AS total_applied_count,
    COUNT(*) FILTER (WHERE outcome_status = 'Geri döndü') AS returned_count,
    COUNT(*) FILTER (WHERE outcome_status = 'Dönmedi') AS not_returned_count,
    COUNT(*) FILTER (WHERE outcome_status = 'Sonuç bekliyor') AS pending_count
FROM public.v_active_intervention_outcomes
GROUP BY analysis_run_id;

-- ----------------------------------------------------------------------------
-- Sınırlı Yetkili Uygulama Hesabı İzinleri (En Az Yetki: HİÇBİRİNDE DELETE YOK!)
-- ----------------------------------------------------------------------------
REVOKE ALL ON TABLE public.intervention_candidates FROM akilli_musteri_app;
GRANT SELECT, INSERT ON TABLE public.intervention_candidates TO akilli_musteri_app;
GRANT USAGE, SELECT ON SEQUENCE public.intervention_candidates_id_seq TO akilli_musteri_app;

REVOKE ALL ON TABLE public.intervention_recommendations FROM akilli_musteri_app;
GRANT SELECT, INSERT, UPDATE ON TABLE public.intervention_recommendations TO akilli_musteri_app;
GRANT USAGE, SELECT ON SEQUENCE public.intervention_recommendations_id_seq TO akilli_musteri_app;

REVOKE ALL ON TABLE public.intervention_decisions FROM akilli_musteri_app;
GRANT SELECT, INSERT, UPDATE ON TABLE public.intervention_decisions TO akilli_musteri_app;
GRANT USAGE, SELECT ON SEQUENCE public.intervention_decisions_id_seq TO akilli_musteri_app;

REVOKE ALL ON TABLE public.intervention_outcomes FROM akilli_musteri_app;
GRANT SELECT, INSERT, UPDATE ON TABLE public.intervention_outcomes TO akilli_musteri_app;
GRANT USAGE, SELECT ON SEQUENCE public.intervention_outcomes_id_seq TO akilli_musteri_app;

GRANT SELECT ON TABLE public.v_active_intervention_outcomes TO akilli_musteri_app;
GRANT SELECT ON TABLE public.v_active_intervention_outcome_stats TO akilli_musteri_app;

INSERT INTO public.schema_migrations (version, description)
VALUES (
    'V003',
    'Çok seçenekli müdahale alternatifleri, tekil abone önerileri, bütçe/kapasite kilitleri, yetkili karar geçmişi ve onaylı takip sonuçları'
)
ON CONFLICT (version) DO UPDATE
SET description = EXCLUDED.description;

COMMIT;
