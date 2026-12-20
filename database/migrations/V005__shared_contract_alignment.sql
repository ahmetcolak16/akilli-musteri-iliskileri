-- ============================================================================
-- BMT-315 Akıllı Müşteri İlişkileri
-- Migration: V005__shared_contract_alignment.sql
-- Sorumlu: Talha Baloğlu (feat/db-schema)
-- Kapsam (Ekip Paketi v1.3 / Ortak Sözleşme v1.2 — Görevler T1..T6):
--   - T1 (Sonuç kısıtları):
--       * `analysis_results` üzerinde başarılı NLP ('Sınıflandırıldı') ve hatalı NLP
--         ('Destek mesajı sınıflandırılamadı') durumlarında kategori/niyet için açık
--         `IS NOT NULL` kontrolü (SQL 3-değerli mantık UNKNOWN boşluğunu kapatır).
--       * `NaN` sayısal değerlerin churn, sadakat ve Laya skorlarında engellenmesi;
--         başarısız churn durumunda `primary_risk_signal IS NULL` ve `risk_signals = '[]'`.
--       * Abone kaydındaki `latest_support_message` ve `payments_due_last_90d` ile
--         analiz sonucu durumlarının (`Destek mesajı yok`, `Veri yok`) çapraz doğrulanması.
--       * Churn veya sadakat başarısız (`failed`) ise müdahale teklifi üretiminin engellenmesi.
--   - T2 (Yükleme bağlantısı):
--       * Yalnız kabul edilen abone kayıtlarının kimliklerini (`subscriber_record_id`)
--         ve fiziksel CSV satır numaralarını (`source_row`) ilgili analiz çalışmasıyla
--         kalıcı ilişkilendiren `analysis_run_subscribers` tablosu.
--       * Kapsamı tanımlı analizlerde kapsam dışı kayda sonuç yazılmasının ve eksik
--         sonuçla analizin `completed` / `completed_with_errors` yapılmasının engellenmesi.
--   - T3 (İnceleme):
--       * Analiz sonucu (`analysis_results.id`) başına ilk inceleme zamanını (`reviewed_at`),
--         inceleyen kullanıcıyı (`reviewed_by_user_id`) ve `review_status` ('unreviewed' /
--         'reviewed') bilgisini saklama (`analysis_result_reviews` + `analysis_results`).
--       * Tekrarlanan inceleme (PUT) isteklerinde ilk inceleme zamanının ve kullanıcısının
--         korunması; teklifsiz sonuçların da incelenebilmesi; yeni analizin eski incelemeyi
--         devralmaması.
--   - T4 (Kaynaklar — tek katman yönetimi):
--       * `analysis_runs` üzerinde `reserved_*` ve `consumed_*` sayaçlarının doğrudan
--         INSERT/UPDATE ile değiştirilmesini engelleyip rezervasyon ve tüketimi tek
--         katman olarak yalnızca SQL öneri/karar tetikleyicilerine bırakma.
--   - T5 (Kesin karar):
--       * `akilli_musteri_app` rolünden `intervention_decisions` üzerindeki `UPDATE` ve
--         `DELETE` yetkilerinin kaldırılması; tetikleyici seviyesinde de karar geri alma
--         (`is_revoked`) ve karar değiştirme yollarının tamamen kapatılması.
--       * `no_intervention` (müdahale yapılmaması) kayıtları için karar ve sonuç
--         kayıt yollarının kapatılması; kaynaksız rehber (`guided_reengagement`, 0 TL / 0 hak)
--         dâhil tüm önerilerde eşzamanlı çift kararın engellenmesi.
--   - T6 (Sonuçlar):
--       * `intervention_outcomes` üzerinde her onaylı öneriye en fazla tek takip kaydı,
--         `Sonuç bekliyor` durumunda `resolved_at IS NULL`, kesinleşmiş (`Geri döndü` /
--         `Dönmedi`) sonuçlarda `resolved_at IS NOT NULL`, `Dönmedi` durumunda
--         `resubscribed_in_followup` değerinin `TRUE` olamaması ve kesinleşmiş sonucun
--         tekrar `Sonuç bekliyor` durumuna dönememesi.
--       * Reddedilen tekliflerin ve `no_intervention` senaryolarının aktif müdahale
--         istatistik görünümlerinden (`v_active_intervention_outcome_stats`) hariç tutulması.
-- Not: Uygulanmış `01_schema.sql` ve `V001`..`V004` geçmişi aynen korunmuştur.
-- ============================================================================

SET client_encoding = 'UTF8';

BEGIN;

-- ============================================================================
-- 1. T1 — analysis_results Açık NULL, NaN ve Çapraz Kayıt Tutarlılığı Kısıtları
-- ============================================================================

ALTER TABLE public.analysis_results
    DROP CONSTRAINT IF EXISTS chk_analysis_results_churn_range;
ALTER TABLE public.analysis_results
    ADD CONSTRAINT chk_analysis_results_churn_range
    CHECK (
        churn_probability IS NULL
        OR (
            churn_probability <> 'NaN'::numeric
            AND churn_probability >= 0
            AND churn_probability <= 1
        )
    );

ALTER TABLE public.analysis_results
    DROP CONSTRAINT IF EXISTS chk_analysis_results_churn_nullability;
ALTER TABLE public.analysis_results
    ADD CONSTRAINT chk_analysis_results_churn_nullability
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
            AND primary_risk_signal IS NULL
            AND risk_signals = '[]'::jsonb
            AND churn_error IS NOT NULL
            AND btrim(churn_error) <> ''
        )
    );

ALTER TABLE public.analysis_results
    DROP CONSTRAINT IF EXISTS chk_analysis_results_loyalty_ranges;
ALTER TABLE public.analysis_results
    ADD CONSTRAINT chk_analysis_results_loyalty_ranges
    CHECK (
        (usage_continuity_score IS NULL OR (usage_continuity_score <> 'NaN'::numeric AND usage_continuity_score >= 0 AND usage_continuity_score <= 100))
        AND (usage_continuity_level IS NULL OR usage_continuity_level IN ('Düşük', 'Orta', 'Yüksek'))
        AND (usage_trend IS NULL OR usage_trend IN ('Hareketsiz', 'Düşüş', 'İstikrarlı', 'Artış'))
        AND (subscription_tenure_days IS NULL OR subscription_tenure_days >= 0)
        AND (subscription_tenure_level IS NULL OR subscription_tenure_level IN ('Yeni', 'Gelişen', 'Yerleşik', 'Uzun Süreli'))
        AND (payment_regularity_status IS NULL OR payment_regularity_status IN ('Düzenli', 'Kısmen Düzenli', 'Düzensiz', 'Veri yok'))
        AND (payment_regularity_score IS NULL OR (payment_regularity_score <> 'NaN'::numeric AND payment_regularity_score >= 0 AND payment_regularity_score <= 100))
        AND (combined_loyalty_score IS NULL OR (combined_loyalty_score <> 'NaN'::numeric AND combined_loyalty_score >= 0 AND combined_loyalty_score <= 100))
    );

ALTER TABLE public.analysis_results
    DROP CONSTRAINT IF EXISTS chk_analysis_results_laya_confidence_range;
ALTER TABLE public.analysis_results
    ADD CONSTRAINT chk_analysis_results_laya_confidence_range
    CHECK (
        laya_confidence_score IS NULL
        OR (
            laya_confidence_score <> 'NaN'::numeric
            AND laya_confidence_score >= 0
            AND laya_confidence_score <= 1
        )
    );

-- SQL 3-değerli mantıkta `NULL IN (...)` UNKNOWN döndürdüğü için başarılı ve
-- hatalı NLP dallarında `IS NOT NULL` açıkça zorunlu tutulur (T1):
ALTER TABLE public.analysis_results
    DROP CONSTRAINT IF EXISTS chk_analysis_results_laya_nullability;
ALTER TABLE public.analysis_results
    ADD CONSTRAINT chk_analysis_results_laya_nullability
    CHECK (
        (
            support_analysis_status = 'Sınıflandırıldı'
            AND support_message_category IS NOT NULL
            AND support_message_category IN ('Ödeme', 'Teknik Sorun', 'İptal Talebi', 'Diğer')
            AND cancellation_intent IS NOT NULL
            AND cancellation_intent IN ('Evet', 'Hayır')
            AND laya_confidence_score IS NOT NULL
            AND support_analysis_error IS NULL
        )
        OR (
            support_analysis_status = 'Destek mesajı yok'
            AND support_message_category IS NULL
            AND cancellation_intent IS NULL
            AND laya_confidence_score IS NULL
            AND laya_scores IS NULL
            AND support_analysis_error IS NULL
        )
        OR (
            support_analysis_status = 'Destek mesajı sınıflandırılamadı'
            AND support_message_category IS NOT NULL
            AND support_message_category = 'Belirlenemedi'
            AND cancellation_intent IS NOT NULL
            AND cancellation_intent = 'Belirlenemedi'
            AND laya_confidence_score IS NULL
            AND laya_scores IS NULL
            AND support_analysis_error IS NOT NULL
            AND btrim(support_analysis_error) <> ''
        )
    );

-- ============================================================================
-- 2. T2 — Yükleme Kabul Kümesi ile Analiz Çalışmasının Kalıcı İlişkisi
-- ============================================================================

CREATE TABLE IF NOT EXISTS public.analysis_run_subscribers (
    analysis_run_id BIGINT NOT NULL
        REFERENCES public.analysis_runs(id) ON DELETE RESTRICT,
    subscriber_record_id BIGINT NOT NULL
        REFERENCES public.subscribers(id) ON DELETE RESTRICT,
    source_row INTEGER,
    import_order INTEGER NOT NULL DEFAULT 1,
    linked_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT pk_analysis_run_subscribers
        PRIMARY KEY (analysis_run_id, subscriber_record_id),

    CONSTRAINT chk_analysis_run_subscribers_source_row
        CHECK (source_row IS NULL OR source_row >= 2),

    CONSTRAINT chk_analysis_run_subscribers_import_order
        CHECK (import_order >= 1)
);

CREATE INDEX IF NOT EXISTS idx_analysis_run_subscribers_order
    ON public.analysis_run_subscribers (analysis_run_id, import_order);

-- ============================================================================
-- 3. T3 — Analiz Sonucu Başına Kalıcı İlk İnceleme Durumu (review_status)
-- ============================================================================

ALTER TABLE public.analysis_results
    ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS reviewed_by_user_id BIGINT
        REFERENCES public.user_accounts(id) ON DELETE RESTRICT;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'analysis_results'
          AND column_name = 'review_status'
    ) THEN
        ALTER TABLE public.analysis_results
            ADD COLUMN review_status TEXT GENERATED ALWAYS AS (
                CASE
                    WHEN reviewed_at IS NOT NULL THEN 'reviewed'
                    ELSE 'unreviewed'
                END
            ) STORED;
    END IF;
END $$;

ALTER TABLE public.analysis_results
    DROP CONSTRAINT IF EXISTS chk_analysis_results_review_consistency;
ALTER TABLE public.analysis_results
    ADD CONSTRAINT chk_analysis_results_review_consistency
    CHECK (
        (reviewed_at IS NULL AND reviewed_by_user_id IS NULL)
        OR (reviewed_at IS NOT NULL AND reviewed_by_user_id IS NOT NULL)
    );

CREATE INDEX IF NOT EXISTS idx_analysis_results_run_review_status
    ON public.analysis_results (analysis_run_id, review_status);

CREATE TABLE IF NOT EXISTS public.analysis_result_reviews (
    analysis_result_id BIGINT PRIMARY KEY
        REFERENCES public.analysis_results(id) ON DELETE RESTRICT,
    reviewed_by_user_id BIGINT NOT NULL
        REFERENCES public.user_accounts(id) ON DELETE RESTRICT,
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- T1 + T2 + T3 doğrulama tetikleyicisi (analysis_results üzerinde):
CREATE OR REPLACE FUNCTION public.fn_analysis_results_validate_and_review()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_sub      RECORD;
    v_has_msg  BOOLEAN;
    v_reviewer RECORD;
BEGIN
    IF TG_OP = 'INSERT' THEN
        -- 1) T2: Analiz çalışmasının kabul kümesi (analysis_run_subscribers) tanımlıysa,
        --        yalnızca bu çalışmaya bağlı kabul edilmiş abone kayıtlarına sonuç yazılabilir:
        IF EXISTS (
            SELECT 1 FROM public.analysis_run_subscribers
            WHERE analysis_run_id = NEW.analysis_run_id
        ) THEN
            IF NOT EXISTS (
                SELECT 1 FROM public.analysis_run_subscribers
                WHERE analysis_run_id = NEW.analysis_run_id
                  AND subscriber_record_id = NEW.subscriber_record_id
            ) THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23503',
                    MESSAGE = 'Abone kaydı bu analiz çalışmasının kabul edilen yükleme kümesine (analysis_run_subscribers) ait değil.';
            END IF;
        END IF;

        -- 2) T1: Abone kaydının mesaj ve ödeme yükümlülüğü ile analiz durumunun çapraz tutarlılığı:
        SELECT id, latest_support_message, payments_due_last_90d
        INTO v_sub
        FROM public.subscribers
        WHERE id = NEW.subscriber_record_id;

        IF NOT FOUND THEN
            RAISE EXCEPTION USING
                ERRCODE = '23503',
                MESSAGE = 'Analiz sonucu eklenecek abone kaydı bulunamadı.';
        END IF;

        v_has_msg := (v_sub.latest_support_message IS NOT NULL AND btrim(v_sub.latest_support_message) <> '');

        IF (NOT v_has_msg) AND NEW.support_analysis_status <> 'Destek mesajı yok' THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Destek mesajı bulunmayan abone için support_analysis_status ''Destek mesajı yok'' olmalıdır.';
        ELSIF v_has_msg AND NEW.support_analysis_status = 'Destek mesajı yok' THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Dolu destek mesajı bulunan abone ''Destek mesajı yok'' olarak işaretlenemez.';
        END IF;

        IF NEW.loyalty_status = 'completed' THEN
            IF v_sub.payments_due_last_90d = 0 AND NEW.payment_regularity_status <> 'Veri yok' THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23514',
                    MESSAGE = 'Son 90 günde ödeme yükümlülüğü olmayan abonede ödeme düzeni ''Veri yok'' ve puan NULL olmalıdır.';
            ELSIF v_sub.payments_due_last_90d > 0 AND NEW.payment_regularity_status = 'Veri yok' THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23514',
                    MESSAGE = 'Ödeme yükümlülüğü bulunan abonede ödeme düzeni ''Veri yok'' olamaz.';
            END IF;
        END IF;

        -- 3) T3: Yeni analiz sonucu her zaman incelenmemiş (unreviewed) başlamalı;
        --        doğrudan incelemeli ekleniyorsa aktif kullanıcı doğrulanır:
        IF NEW.reviewed_by_user_id IS NOT NULL THEN
            SELECT id, status INTO v_reviewer
            FROM public.user_accounts
            WHERE id = NEW.reviewed_by_user_id;

            IF NOT FOUND OR v_reviewer.status <> 'active' THEN
                RAISE EXCEPTION USING
                    ERRCODE = '42501',
                    MESSAGE = 'İnceleme kaydı yalnızca etkin kullanıcı hesabı ile oluşturulabilir.';
            END IF;
            IF NEW.reviewed_at IS NULL THEN
                NEW.reviewed_at := CURRENT_TIMESTAMP;
            END IF;
        END IF;

        RETURN NEW;

    ELSIF TG_OP = 'UPDATE' THEN
        -- Analiz çıktı alanları kesinlikle değiştirilemez; yalnız ilk inceleme alanları yazılabilir:
        IF NEW.analysis_run_id <> OLD.analysis_run_id
           OR NEW.subscriber_record_id <> OLD.subscriber_record_id
           OR NEW.churn_status <> OLD.churn_status
           OR NEW.churn_probability IS DISTINCT FROM OLD.churn_probability
           OR NEW.risk_level IS DISTINCT FROM OLD.risk_level
           OR NEW.primary_risk_signal IS DISTINCT FROM OLD.primary_risk_signal
           OR NEW.risk_signals IS DISTINCT FROM OLD.risk_signals
           OR NEW.churn_error IS DISTINCT FROM OLD.churn_error
           OR NEW.loyalty_status <> OLD.loyalty_status
           OR NEW.usage_continuity_score IS DISTINCT FROM OLD.usage_continuity_score
           OR NEW.usage_continuity_level IS DISTINCT FROM OLD.usage_continuity_level
           OR NEW.usage_trend IS DISTINCT FROM OLD.usage_trend
           OR NEW.subscription_tenure_days IS DISTINCT FROM OLD.subscription_tenure_days
           OR NEW.subscription_tenure_level IS DISTINCT FROM OLD.subscription_tenure_level
           OR NEW.payment_regularity_status IS DISTINCT FROM OLD.payment_regularity_status
           OR NEW.payment_regularity_score IS DISTINCT FROM OLD.payment_regularity_score
           OR NEW.combined_loyalty_score IS DISTINCT FROM OLD.combined_loyalty_score
           OR NEW.loyalty_error IS DISTINCT FROM OLD.loyalty_error
           OR NEW.support_analysis_status <> OLD.support_analysis_status
           OR NEW.support_message_category IS DISTINCT FROM OLD.support_message_category
           OR NEW.cancellation_intent IS DISTINCT FROM OLD.cancellation_intent
           OR NEW.laya_confidence_score IS DISTINCT FROM OLD.laya_confidence_score
           OR NEW.laya_scores IS DISTINCT FROM OLD.laya_scores
           OR NEW.support_analysis_error IS DISTINCT FROM OLD.support_analysis_error
           OR NEW.created_at <> OLD.created_at THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Analiz sonucu puanları ve sınıflandırma çıktıları sonradan değiştirilemez.';
        END IF;

        -- T3: Daha önce incelenmiş bir sonucun incelemesi silinemez ve ilk inceleme zamanı/kullanıcısı değişmez!
        IF OLD.reviewed_at IS NOT NULL THEN
            IF NEW.reviewed_at IS NULL AND NEW.reviewed_by_user_id IS NULL THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23514',
                    MESSAGE = 'Kaydedilmiş inceleme durumu tekrar incelenmedi (unreviewed) yapılamaz.';
            END IF;
            NEW.reviewed_at         := OLD.reviewed_at;
            NEW.reviewed_by_user_id := OLD.reviewed_by_user_id;
            RETURN NEW;
        END IF;

        IF NEW.reviewed_by_user_id IS NOT NULL THEN
            SELECT id, status INTO v_reviewer
            FROM public.user_accounts
            WHERE id = NEW.reviewed_by_user_id;

            IF NOT FOUND OR v_reviewer.status <> 'active' THEN
                RAISE EXCEPTION USING
                    ERRCODE = '42501',
                    MESSAGE = 'İnceleme kaydı yalnızca etkin kullanıcı hesabı ile oluşturulabilir.';
            END IF;

            IF NEW.reviewed_at IS NULL THEN
                NEW.reviewed_at := CURRENT_TIMESTAMP;
            END IF;
        END IF;

        RETURN NEW;
    END IF;

    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS trg_analysis_results_validate_and_review ON public.analysis_results;
CREATE TRIGGER trg_analysis_results_validate_and_review
    BEFORE INSERT OR UPDATE ON public.analysis_results
    FOR EACH ROW
    EXECUTE FUNCTION public.fn_analysis_results_validate_and_review();

CREATE OR REPLACE FUNCTION public.fn_analysis_results_sync_review_table()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.reviewed_at IS NOT NULL AND (TG_OP = 'INSERT' OR OLD.reviewed_at IS NULL) THEN
        INSERT INTO public.analysis_result_reviews (
            analysis_result_id, reviewed_by_user_id, reviewed_at
        )
        VALUES (NEW.id, NEW.reviewed_by_user_id, NEW.reviewed_at)
        ON CONFLICT (analysis_result_id) DO NOTHING;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_analysis_results_sync_review_table ON public.analysis_results;
CREATE TRIGGER trg_analysis_results_sync_review_table
    AFTER INSERT OR UPDATE OF reviewed_at ON public.analysis_results
    FOR EACH ROW
    EXECUTE FUNCTION public.fn_analysis_results_sync_review_table();

CREATE OR REPLACE FUNCTION public.fn_review_table_before_insert_and_sync()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_reviewer RECORD;
BEGIN
    SELECT id, status INTO v_reviewer
    FROM public.user_accounts
    WHERE id = NEW.reviewed_by_user_id;

    IF NOT FOUND OR v_reviewer.status <> 'active' THEN
        RAISE EXCEPTION USING
            ERRCODE = '42501',
            MESSAGE = 'İnceleme kaydı yalnızca etkin kullanıcı hesabı ile oluşturulabilir.';
    END IF;

    IF NEW.reviewed_at IS NULL THEN
        NEW.reviewed_at := CURRENT_TIMESTAMP;
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_review_table_before_insert ON public.analysis_result_reviews;
CREATE TRIGGER trg_review_table_before_insert
    BEFORE INSERT ON public.analysis_result_reviews
    FOR EACH ROW
    EXECUTE FUNCTION public.fn_review_table_before_insert_and_sync();

CREATE OR REPLACE FUNCTION public.fn_review_table_after_insert_sync()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    UPDATE public.analysis_results
    SET reviewed_at         = NEW.reviewed_at,
        reviewed_by_user_id = NEW.reviewed_by_user_id
    WHERE id = NEW.analysis_result_id
      AND reviewed_at IS NULL;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_review_table_after_insert_sync ON public.analysis_result_reviews;
CREATE TRIGGER trg_review_table_after_insert_sync
    AFTER INSERT ON public.analysis_result_reviews
    FOR EACH ROW
    EXECUTE FUNCTION public.fn_review_table_after_insert_sync();

-- ============================================================================
-- 4. T4 & T2 — Tek Katmanlı Kaynak Yönetimi ve Eksik Kayıtla Tamamlama Engeli
-- ============================================================================

CREATE OR REPLACE FUNCTION public.fn_analysis_runs_single_layer_and_scope_guard()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_scope_cnt  BIGINT;
    v_result_cnt BIGINT;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.reserved_budget_try <> 0
           OR NEW.reserved_support_slots <> 0
           OR NEW.consumed_budget_try <> 0
           OR NEW.consumed_support_slots <> 0 THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Yeni analiz çalışması sıfır rezerve/tüketim ile başlatılmalıdır; kaynak rezervasyonunu tek katman olarak SQL öneri/karar tetikleyicileri yönetir.';
        END IF;
        RETURN NEW;

    ELSIF TG_OP = 'UPDATE' THEN
        -- Doğrudan uygulama/SQL güncellemesinde (pg_trigger_depth() = 1) kaynak sayaçlarına
        -- müdahale edilemez; yalnız öneri/karar tetikleyicileri (pg_trigger_depth() > 1) güncelleyebilir:
        IF pg_trigger_depth() = 1 THEN
            IF NEW.initial_budget_try <> OLD.initial_budget_try
               OR NEW.initial_support_slots <> OLD.initial_support_slots
               OR NEW.reserved_budget_try <> OLD.reserved_budget_try
               OR NEW.reserved_support_slots <> OLD.reserved_support_slots
               OR NEW.consumed_budget_try <> OLD.consumed_budget_try
               OR NEW.consumed_support_slots <> OLD.consumed_support_slots THEN
                RAISE EXCEPTION USING
                    ERRCODE = '23514',
                    MESSAGE = 'Analiz bütçe ve kapasite sayaçları doğrudan güncellenemez; rezervasyon ve tüketim tek katman olarak SQL öneri/karar tetikleyicileri tarafından yönetilir.';
            END IF;
        END IF;

        -- T2 / B3: Yükleme kapsamı (analysis_run_subscribers) bağlı bir çalışma tamamlandı
        -- işaretlenirken tüm kabul edilen kayıtların analiz sonucu eksiksiz yazılmış olmalıdır:
        IF NEW.status IN ('completed', 'completed_with_errors')
           AND (OLD.status IS DISTINCT FROM NEW.status) THEN
            SELECT COUNT(*) INTO v_scope_cnt
            FROM public.analysis_run_subscribers
            WHERE analysis_run_id = NEW.id;

            IF v_scope_cnt > 0 THEN
                SELECT COUNT(*) INTO v_result_cnt
                FROM public.analysis_results
                WHERE analysis_run_id = NEW.id;

                IF v_result_cnt <> v_scope_cnt THEN
                    RAISE EXCEPTION USING
                        ERRCODE = '23514',
                        MESSAGE = format(
                            'Eksik analiz sonucu ile çalışma tamamlanamaz: beklenen %s kayıt, bulunan %s sonuç.',
                            v_scope_cnt,
                            v_result_cnt
                        );
                END IF;

                NEW.analyzed_subscriber_count := v_result_cnt::integer;
            END IF;
        END IF;

        RETURN NEW;
    END IF;

    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS trg_analysis_runs_single_layer_and_scope_guard ON public.analysis_runs;
CREATE TRIGGER trg_analysis_runs_single_layer_and_scope_guard
    BEFORE INSERT OR UPDATE ON public.analysis_runs
    FOR EACH ROW
    EXECUTE FUNCTION public.fn_analysis_runs_single_layer_and_scope_guard();

-- Başarısız churn veya başarısız sadakat sonucunda gerçek müdahale adayı / önerisi üretilemez:
CREATE OR REPLACE FUNCTION public.fn_candidates_require_completed_analysis()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_ar RECORD;
BEGIN
    SELECT churn_status, loyalty_status
    INTO v_ar
    FROM public.analysis_results
    WHERE analysis_run_id = NEW.analysis_run_id
      AND subscriber_record_id = NEW.subscriber_record_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION USING
            ERRCODE = '23503',
            MESSAGE = 'Müdahale alternatifi için eşleşen analiz sonucu bulunamadı.';
    END IF;

    IF NEW.offer_code <> 'no_intervention'
       AND (v_ar.churn_status <> 'completed' OR v_ar.loyalty_status <> 'completed') THEN
        RAISE EXCEPTION USING
            ERRCODE = '23514',
            MESSAGE = 'Churn veya sadakat analizi başarısız (failed) olan abone kaydı için müdahale teklifi üretilemez.';
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_candidates_require_completed_analysis ON public.intervention_candidates;
CREATE TRIGGER trg_candidates_require_completed_analysis
    BEFORE INSERT ON public.intervention_candidates
    FOR EACH ROW
    EXECUTE FUNCTION public.fn_candidates_require_completed_analysis();

-- fn_recommendations_before_insert içinde de başarısız churn/sadakat kontrolü ekle:
CREATE OR REPLACE FUNCTION public.fn_recommendations_before_insert()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_cand                  RECORD;
    v_ar                    RECORD;
    v_run                   RECORD;
    v_settings              RECORD;
    v_logical_subscriber_id TEXT;
    v_old_rec               RECORD;
BEGIN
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

    SELECT churn_status, loyalty_status
    INTO v_ar
    FROM public.analysis_results
    WHERE analysis_run_id = NEW.analysis_run_id
      AND subscriber_record_id = NEW.subscriber_record_id;

    IF v_cand.offer_code <> 'no_intervention'
       AND (v_ar.churn_status <> 'completed' OR v_ar.loyalty_status <> 'completed') THEN
        RAISE EXCEPTION USING
            ERRCODE = '23514',
            MESSAGE = 'Churn veya sadakat analizi başarısız olan abone için müdahale önerisi seçilemez.';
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

    IF EXISTS (
        SELECT 1
        FROM public.intervention_recommendations r
        WHERE r.analysis_run_id = NEW.analysis_run_id
          AND (r.subscriber_record_id = NEW.subscriber_record_id OR r.subscriber_id = v_logical_subscriber_id)
    ) THEN
        RETURN NEW;
    END IF;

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

-- ============================================================================
-- 5. T5 — Kesin (Terminal) Karar: Geri Alma, Karar Değiştirme ve
--         `no_intervention` Karar Kaydı Yollarının Kapatılması
-- ============================================================================

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'uq_decisions_terminal_one_per_recommendation'
          AND conrelid = 'public.intervention_decisions'::regclass
    ) THEN
        ALTER TABLE public.intervention_decisions
            ADD CONSTRAINT uq_decisions_terminal_one_per_recommendation
            UNIQUE (recommendation_id);
    END IF;
END $$;

CREATE OR REPLACE FUNCTION public.fn_decisions_enforce_rules_and_resources()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_user            RECORD;
    v_rec             RECORD;
    v_cand            RECORD;
    v_run             RECORD;
    v_settings        RECORD;
    v_next_res_status TEXT;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        -- T5: Kaydedilmiş karar kesindir (terminal); değiştirilemez ve geri alınamaz!
        RAISE EXCEPTION USING
            ERRCODE = '23514',
            MESSAGE = 'Kaydedilmiş müdahale kararı kesindir (terminal); değiştirilemez ve geri alınamaz.';
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF NEW.is_revoked THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Karar geri alınmış (is_revoked=true) olarak kaydedilemez; geri alma yolu kapalıdır.';
        END IF;

        -- 1) Yetkili rol ve hesap durumu kontrolü
        SELECT id, role, status INTO v_user
        FROM public.user_accounts
        WHERE id = NEW.decided_by_user_id;

        IF NOT FOUND OR v_user.status <> 'active' OR v_user.role <> 'Müşteri İlişkileri Yetkilisi' THEN
            RAISE EXCEPTION USING
                ERRCODE = '42501',
                MESSAGE = 'Müdahale önerisini yalnızca etkin durumdaki Müşteri İlişkileri Yetkilisi onaylayabilir veya reddedebilir.';
        END IF;

        -- 2) Öneriyi kilitle (FOR UPDATE) — kaynaksız rehber (0 TL / 0 hak) dâhil tüm eşzamanlı istekleri serileştirir
        SELECT * INTO v_rec
        FROM public.intervention_recommendations
        WHERE id = NEW.recommendation_id
        FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION USING
                ERRCODE = '23503',
                MESSAGE = 'Karar verilecek müdahale önerisi bulunamadı.';
        END IF;

        -- T5: no_intervention için karar kaydı yolu tamamen kapalıdır!
        SELECT id, offer_code, is_no_intervention INTO v_cand
        FROM public.intervention_candidates
        WHERE id = v_rec.selected_candidate_id;

        IF v_cand.offer_code = 'no_intervention' OR v_cand.is_no_intervention THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Bu kayıt için uygulanabilir teklif yok (no_intervention karar kaydına kapalıdır).';
        END IF;

        IF NOT v_rec.is_current THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Güncelliğini yitirmiş (eski analize ait) müdahale önerisi onaylanamaz veya reddedilemez.';
        END IF;

        -- Eşzamanlı çift karar koruması (kaynaksız rehber dâhil!)
        IF v_rec.has_active_decision OR EXISTS (
            SELECT 1 FROM public.intervention_decisions
            WHERE recommendation_id = NEW.recommendation_id
        ) THEN
            RAISE EXCEPTION USING
                ERRCODE = '23505',
                MESSAGE = 'Bu müdahale önerisi için karar zaten kaydedildi (ikinci karar engellendi).';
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

        -- 3) Kaynak durumunu tutarlı biçimde güncelle (onayda ikinci kesinti olmaz, rette başlangıca dönülür)
        IF NEW.decision = 'approved' THEN
            IF v_rec.allocated_budget_try > 0 OR v_rec.allocated_support_slots > 0 THEN
                IF v_rec.resource_status <> 'reserved' THEN
                    RAISE EXCEPTION USING
                        ERRCODE = '23505',
                        MESSAGE = 'Öneri kaynağı ayrılmış (reserved) durumda değil; çift kaynak tüketimi engellendi.';
                END IF;

                UPDATE public.analysis_runs
                SET reserved_budget_try    = reserved_budget_try - v_rec.allocated_budget_try,
                    consumed_budget_try    = consumed_budget_try + v_rec.allocated_budget_try,
                    reserved_support_slots = reserved_support_slots - v_rec.allocated_support_slots,
                    consumed_support_slots = consumed_support_slots + v_rec.allocated_support_slots
                WHERE id = v_rec.analysis_run_id;

                IF FOUND AND v_settings.budget_mode = 'global_pool' THEN
                    UPDATE public.system_settings
                    SET global_reserved_budget_try    = GREATEST(global_reserved_budget_try - v_rec.allocated_budget_try, 0),
                        global_consumed_budget_try    = global_consumed_budget_try + v_rec.allocated_budget_try,
                        global_reserved_support_slots = GREATEST(global_reserved_support_slots - v_rec.allocated_support_slots, 0),
                        global_consumed_support_slots = global_consumed_support_slots + v_rec.allocated_support_slots,
                        updated_at                    = CURRENT_TIMESTAMP
                    WHERE id = 1;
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
    END IF;

    RETURN NULL;
END;
$$;

-- ============================================================================
-- 6. T6 — Yalnız Aktif Onaylı Gerçek Öneriye Tek Takip, `resolved_at` Zorunluluğu
--         ve Kesinleşmiş Sonuç Kuralları
-- ============================================================================

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'uq_outcomes_one_per_recommendation'
          AND conrelid = 'public.intervention_outcomes'::regclass
    ) THEN
        ALTER TABLE public.intervention_outcomes
            ADD CONSTRAINT uq_outcomes_one_per_recommendation
            UNIQUE (recommendation_id);
    END IF;
END $$;

ALTER TABLE public.intervention_outcomes
    DROP CONSTRAINT IF EXISTS chk_outcomes_pending_consistency;
ALTER TABLE public.intervention_outcomes
    ADD CONSTRAINT chk_outcomes_pending_consistency
    CHECK (
        (
            outcome_status = 'Sonuç bekliyor'
            AND resolved_at IS NULL
            AND resubscribed_in_followup IS NULL
        )
        OR (
            outcome_status = 'Geri döndü'
            AND resolved_at IS NOT NULL
        )
        OR (
            outcome_status = 'Dönmedi'
            AND resolved_at IS NOT NULL
            AND (resubscribed_in_followup IS NULL OR resubscribed_in_followup = FALSE)
        )
    );

CREATE OR REPLACE FUNCTION public.fn_outcomes_enforce_active_approval()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    v_rec             RECORD;
    v_cand            RECORD;
    v_active_approval RECORD;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NOT NEW.is_active_for_statistics THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Yeni müdahale takip sonucu doğrudan pasif olarak eklenemez.';
        END IF;

        SELECT * INTO v_rec
        FROM public.intervention_recommendations
        WHERE id = NEW.recommendation_id
        FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION USING
                ERRCODE = '23503',
                MESSAGE = 'Takip sonucu eklenecek müdahale önerisi bulunamadı.';
        END IF;

        SELECT offer_code, is_no_intervention INTO v_cand
        FROM public.intervention_candidates
        WHERE id = v_rec.selected_candidate_id;

        IF v_cand.offer_code = 'no_intervention' OR v_cand.is_no_intervention THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Müdahalesiz senaryo (no_intervention) için takip sonucu açılamaz.';
        END IF;

        SELECT id, decision, is_revoked INTO v_active_approval
        FROM public.intervention_decisions
        WHERE recommendation_id = NEW.recommendation_id
          AND decision = 'approved'
          AND is_revoked = FALSE;

        IF NOT FOUND THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Reddedilen veya onaylanmamış müdahalelere müşteri takip sonucu atanamaz.';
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
           OR NEW.approval_decision_id <> OLD.approval_decision_id
           OR NEW.is_active_for_statistics <> OLD.is_active_for_statistics THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Takip sonucunun öneri, onay kararı veya istatistik aktiflik alanları değiştirilemez.';
        END IF;

        -- Kesinleşmiş ('Geri döndü' / 'Dönmedi') sonuç tekrar 'Sonuç bekliyor' durumuna dönemez
        IF OLD.outcome_status IN ('Geri döndü', 'Dönmedi')
           AND NEW.outcome_status <> OLD.outcome_status THEN
            RAISE EXCEPTION USING
                ERRCODE = '23514',
                MESSAGE = 'Kesinleşmiş müdahale takip sonucu (Geri döndü / Dönmedi) sonradan değiştirilemez.';
        END IF;

        RETURN NEW;
    END IF;

    RETURN NULL;
END;
$$;

-- Aktif müdahale sonuçları ve istatistik görünümleri (reddedilen teklifler ve
-- müdahalesiz `no_intervention` senaryoları kesin olarak hariç tutulur):
DROP VIEW IF EXISTS public.v_active_intervention_outcome_stats;
DROP VIEW IF EXISTS public.v_active_intervention_outcomes;

CREATE VIEW public.v_active_intervention_outcomes AS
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
 AND c.offer_code <> 'no_intervention'
WHERE o.is_active_for_statistics = TRUE;

CREATE VIEW public.v_active_intervention_outcome_stats AS
SELECT
    analysis_run_id,
    COUNT(*) AS total_applied_count,
    COUNT(*) FILTER (WHERE outcome_status = 'Geri döndü') AS returned_count,
    COUNT(*) FILTER (WHERE outcome_status = 'Dönmedi') AS not_returned_count,
    COUNT(*) FILTER (WHERE outcome_status = 'Sonuç bekliyor') AS pending_count,
    ROUND(
        (
            COUNT(*) FILTER (WHERE outcome_status = 'Geri döndü')::numeric
            / NULLIF(
                COUNT(*) FILTER (WHERE outcome_status IN ('Geri döndü', 'Dönmedi')),
                0
            )
        ) * 100.0,
        2
    ) AS resolved_return_rate_pct
FROM public.v_active_intervention_outcomes
GROUP BY analysis_run_id;

-- ============================================================================
-- 7. Sınırlı Yetkili Uygulama Hesabı (`akilli_musteri_app`) İzin Sıkılaştırması
-- ============================================================================

-- T2: Yükleme-analiz bağlantı tablosu salt-eklenir (SELECT, INSERT)
REVOKE ALL ON TABLE public.analysis_run_subscribers FROM akilli_musteri_app;
GRANT SELECT, INSERT ON TABLE public.analysis_run_subscribers TO akilli_musteri_app;

-- T3: İnceleme tablosu salt-eklenir (SELECT, INSERT) + analysis_results üzerinde
--     yalnızca (reviewed_at, reviewed_by_user_id) sütunlarına UPDATE izni!
REVOKE ALL ON TABLE public.analysis_result_reviews FROM akilli_musteri_app;
GRANT SELECT, INSERT ON TABLE public.analysis_result_reviews TO akilli_musteri_app;

REVOKE ALL ON TABLE public.analysis_results FROM akilli_musteri_app;
GRANT SELECT, INSERT ON TABLE public.analysis_results TO akilli_musteri_app;
GRANT UPDATE (reviewed_at, reviewed_by_user_id) ON TABLE public.analysis_results TO akilli_musteri_app;
GRANT USAGE, SELECT ON SEQUENCE public.analysis_results_id_seq TO akilli_musteri_app;

-- T5: Uygulama rolünde karar geri alma ve karar değiştirme (UPDATE/DELETE) tamamen kapatıldı!
REVOKE ALL ON TABLE public.intervention_decisions FROM akilli_musteri_app;
GRANT SELECT, INSERT ON TABLE public.intervention_decisions TO akilli_musteri_app;
GRANT USAGE, SELECT ON SEQUENCE public.intervention_decisions_id_seq TO akilli_musteri_app;

GRANT SELECT ON TABLE public.v_active_intervention_outcomes TO akilli_musteri_app;
GRANT SELECT ON TABLE public.v_active_intervention_outcome_stats TO akilli_musteri_app;

INSERT INTO public.schema_migrations (version, description)
VALUES (
    'V005',
    'Ortak sözleşme v1.2 uyumu: açık NLP/NaN kısıtları (T1), analiz-abone bağlantısı (T2), kalıcı ilk inceleme (T3), tek katmanlı kaynak yönetimi (T4), kesin karar (T5) ve takip sonuç kuralları (T6)'
)
ON CONFLICT (version) DO UPDATE
SET description = EXCLUDED.description;

COMMIT;
