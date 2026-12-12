-- ============================================================================
-- BMT-315 Akıllı Müşteri İlişkileri
-- Dosya: database/03_verify_schema_and_negative_cases.sql
-- Sorumlu: Talha Baloğlu (feat/db-schema)
-- Açıklama: Görev Planı §3 Adım 3 ve Adım 4 kapsamındaki doğrulama testleri:
--   1) A001 kaydının beklenen alanlarla okunması
--   2) Olumsuz Senaryo 1: Aynı (subscriber_id, snapshot_date) çiftini ikinci kez ekleme
--   3) Olumsuz Senaryo 2: subscription_plan alanını boş gönderme
--   4) Olumsuz Senaryo 3: Geciken ödeme sayısını toplam ödemeden büyük gönderme
--   5) Ek tarih/sayaç kısıtları (gelecekteki başlangıç/giriş tarihi ve negatif sayaç)
--   Her hatada önceki kayıtların korunduğu otomatik olarak doğrulanır.
--   Hem psql (-v ON_ERROR_STOP=1 dâhil) hem pgAdmin Query Tool içinde çalışır.
-- ============================================================================

SET client_encoding = 'UTF8';
SET TIME ZONE 'UTC';

DO $$
DECLARE
    v_initial_count BIGINT;
    v_after_count   BIGINT;
    v_rec           RECORD;
    v_constraint    TEXT;
    v_err_msg       TEXT;
BEGIN
    -- ------------------------------------------------------------------------
    -- 0. Ön koşul: A001 örnek kaydının mevcut ve beklenen değerlerde olduğunu doğrula
    -- ------------------------------------------------------------------------
    SELECT COUNT(*) INTO v_initial_count FROM subscribers;

    SELECT
        subscriber_id,
        full_name,
        snapshot_date,
        logins_last_30d,
        late_payments_last_90d,
        latest_support_message,
        subscription_plan
    INTO v_rec
    FROM subscribers
    WHERE subscriber_id = 'A001'
      AND snapshot_date = DATE '2026-12-07';

    IF NOT FOUND THEN
        RAISE EXCEPTION 'ÖN KOŞUL HATASI: A001 (2026-12-07) kaydı bulunamadı. Önce 02_seed_a001.sql dosyasını çalıştırın.';
    END IF;

    IF v_rec.subscription_plan <> 'Premium'
       OR v_rec.logins_last_30d <> 4
       OR v_rec.late_payments_last_90d <> 1
       OR v_rec.latest_support_message IS NOT NULL THEN
        RAISE EXCEPTION 'A001 DOĞRULAMA HATASI: Beklenen (Premium, 4, 1, NULL), gözlenen (%, %, %, %)',
            v_rec.subscription_plan, v_rec.logins_last_30d, v_rec.late_payments_last_90d, v_rec.latest_support_message;
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-01: A001 kaydı doğrulandı (plan=%, logins_last_30d=%, late_payments=%, support_msg_is_null=true). Başlangıç kayıt sayısı: %',
        v_rec.subscription_plan, v_rec.logins_last_30d, v_rec.late_payments_last_90d, v_initial_count;

    -- ------------------------------------------------------------------------
    -- 1. Olumsuz Durum 1 (§3 Adım 4.1): Aynı kimlik-tarihi (A001, 2026-12-07) ikinci kez ekle
    -- ------------------------------------------------------------------------
    BEGIN
        INSERT INTO subscribers (
            subscriber_id, full_name, snapshot_date, last_login_at,
            logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
            subscription_started_at, payments_due_last_90d, late_payments_last_90d,
            latest_support_message, subscription_plan
        )
        VALUES (
            'A001', 'Üzerine Yazma Denemesi', DATE '2026-12-07', TIMESTAMPTZ '2026-12-05T10:00:00Z',
            10, 10, 200,
            DATE '2026-01-01', 3, 0,
            'Bu kayıt reddedilmelidir.', 'Basic'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Yinelenen (A001, 2026-12-07) kaydı engellenmedi!';
    EXCEPTION
        WHEN unique_violation THEN
            GET STACKED DIAGNOSTICS
                v_constraint = CONSTRAINT_NAME,
                v_err_msg    = MESSAGE_TEXT;
            IF v_constraint <> 'uq_subscribers_subscriber_snapshot' THEN
                RAISE EXCEPTION 'Yanlış kısıt tetiklendi: %', v_constraint;
            END IF;
            RAISE NOTICE '[GEÇTİ] TC-DB-02 (Yinelenen kimlik-tarih reddi): kısıt=% | mesaj=%', v_constraint, v_err_msg;
    END;

    -- ------------------------------------------------------------------------
    -- 2. Olumsuz Durum 2 (§3 Adım 4.2): subscription_plan alanını boş metin gönder
    -- ------------------------------------------------------------------------
    BEGIN
        INSERT INTO subscribers (
            subscriber_id, full_name, snapshot_date, last_login_at,
            logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
            subscription_started_at, payments_due_last_90d, late_payments_last_90d,
            latest_support_message, subscription_plan
        )
        VALUES (
            'NEG-PLAN-01', 'Boş Paket Testi', DATE '2026-12-07', TIMESTAMPTZ '2026-12-03T15:00:00Z',
            4, 12, 95,
            DATE '2026-03-10', 3, 1,
            NULL, ''
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Boş subscription_plan engellenmedi!';
    EXCEPTION
        WHEN check_violation THEN
            GET STACKED DIAGNOSTICS
                v_constraint = CONSTRAINT_NAME,
                v_err_msg    = MESSAGE_TEXT;
            IF v_constraint <> 'chk_subscribers_subscription_plan' THEN
                RAISE EXCEPTION 'Yanlış kısıt tetiklendi: %', v_constraint;
            END IF;
            RAISE NOTICE '[GEÇTİ] TC-DB-03 (Boş paket adı reddi): kısıt=% | mesaj=%', v_constraint, v_err_msg;
    END;

    -- ------------------------------------------------------------------------
    -- 3. Olumsuz Durum 3 (§3 Adım 4.3): Geciken ödeme sayısını toplam ödemeden büyük yap
    -- ------------------------------------------------------------------------
    BEGIN
        INSERT INTO subscribers (
            subscriber_id, full_name, snapshot_date, last_login_at,
            logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
            subscription_started_at, payments_due_last_90d, late_payments_last_90d,
            latest_support_message, subscription_plan
        )
        VALUES (
            'NEG-PAY-01', 'Geciken Ödeme Testi', DATE '2026-12-07', TIMESTAMPTZ '2026-12-03T15:00:00Z',
            4, 12, 95,
            DATE '2026-03-10', 3, 4,
            NULL, 'Standard'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: late_payments_last_90d > payments_due_last_90d engellenmedi!';
    EXCEPTION
        WHEN check_violation THEN
            GET STACKED DIAGNOSTICS
                v_constraint = CONSTRAINT_NAME,
                v_err_msg    = MESSAGE_TEXT;
            IF v_constraint <> 'chk_subscribers_late_payments_range' THEN
                RAISE EXCEPTION 'Yanlış kısıt tetiklendi: %', v_constraint;
            END IF;
            RAISE NOTICE '[GEÇTİ] TC-DB-04 (Geciken ödeme > toplam ödeme reddi): kısıt=% | mesaj=%', v_constraint, v_err_msg;
    END;

    -- ------------------------------------------------------------------------
    -- 4. Ek Tarih ve Sayısal Kontroller (§3 Adım 2: Tarih ve sayısal kontrolleri SQL'de koru)
    -- ------------------------------------------------------------------------
    BEGIN
        INSERT INTO subscribers (
            subscriber_id, full_name, snapshot_date, last_login_at,
            logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
            subscription_started_at, payments_due_last_90d, late_payments_last_90d,
            latest_support_message, subscription_plan
        )
        VALUES (
            'NEG-DATE-01', 'Gelecek Başlangıç Tarihi', DATE '2026-12-07', NULL,
            4, 12, 95,
            DATE '2026-12-08', 3, 1,
            NULL, 'Basic'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Kayıt tarihinden sonraki subscription_started_at engellenmedi!';
    EXCEPTION
        WHEN check_violation THEN
            GET STACKED DIAGNOSTICS v_constraint = CONSTRAINT_NAME;
            IF v_constraint <> 'chk_subscribers_started_not_after_snapshot' THEN
                RAISE EXCEPTION 'Yanlış kısıt tetiklendi: %', v_constraint;
            END IF;
            RAISE NOTICE '[GEÇTİ] TC-DB-05 (Gelecek abonelik başlangıç tarihi reddi): kısıt=%', v_constraint;
    END;

    BEGIN
        INSERT INTO subscribers (
            subscriber_id, full_name, snapshot_date, last_login_at,
            logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
            subscription_started_at, payments_due_last_90d, late_payments_last_90d,
            latest_support_message, subscription_plan
        )
        VALUES (
            'NEG-CNT-01', 'Negatif Sayaç Testi', DATE '2026-12-07', NULL,
            -1, 12, 95,
            DATE '2026-03-10', 3, 1,
            NULL, 'Basic'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Negatif sayaç engellenmedi!';
    EXCEPTION
        WHEN check_violation THEN
            GET STACKED DIAGNOSTICS v_constraint = CONSTRAINT_NAME;
            IF v_constraint <> 'chk_subscribers_non_negative_counts' THEN
                RAISE EXCEPTION 'Yanlış kısıt tetiklendi: %', v_constraint;
            END IF;
            RAISE NOTICE '[GEÇTİ] TC-DB-06 (Negatif sayaç reddi): kısıt=%', v_constraint;
    END;

    -- ------------------------------------------------------------------------
    -- 5. Önceki kayıtların korunduğunu doğrula (§3 Adım 4: Her hatada önceki kayıtlar korunmalı)
    -- ------------------------------------------------------------------------
    SELECT COUNT(*) INTO v_after_count FROM subscribers;
    IF v_after_count <> v_initial_count THEN
        RAISE EXCEPTION 'VERİ KORUMA HATASI: Kayıt sayısı değişti! Önce: %, Sonra: %', v_initial_count, v_after_count;
    END IF;

    SELECT full_name, subscription_plan, logins_last_30d, late_payments_last_90d, latest_support_message
    INTO v_rec
    FROM subscribers
    WHERE subscriber_id = 'A001' AND snapshot_date = DATE '2026-12-07';

    IF v_rec.full_name <> 'Deniz Örnek' OR v_rec.subscription_plan <> 'Premium' THEN
        RAISE EXCEPTION 'VERİ KORUMA HATASI: A001 kaydının içeriği bozuldu!';
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-07: Tüm olumsuz denemeler sonrasında mevcut kayıtlar korundu (toplam kayıt=%).', v_after_count;
END $$;

-- Son durum özeti:
SELECT
    COUNT(*) AS total_records_after_negative_tests
FROM subscribers;

SELECT
    subscriber_id,
    full_name,
    snapshot_date,
    logins_last_30d,
    late_payments_last_90d,
    latest_support_message,
    subscription_plan
FROM subscribers
WHERE subscriber_id = 'A001'
  AND snapshot_date = DATE '2026-12-07';
