-- ============================================================================
-- BMT-315 Akıllı Müşteri İlişkileri
-- Dosya: database/04_verify_schema_and_negative_cases.sql
-- Sorumlu: Talha Baloğlu (feat/db-schema)
-- Açıklama: Görev Planı §2-§3 ve Veri Sözlüğü §2 kapsamındaki tüm kısıtların
--           ve sınır değerlerinin doğrulama testleri (TC-DB-01 .. TC-DB-13 ve TC-DB-16):
--   - TC-DB-01: A001 kaydının beklenen alanlarla okunması
--   - TC-DB-02: Aynı (subscriber_id, snapshot_date) çiftini ikinci kez ekleme
--   - TC-DB-03: subscription_plan alanını boş gönderme
--   - TC-DB-04: Geciken ödeme sayısını toplam ödemeden büyük gönderme
--   - TC-DB-05: Abonelik başlangıç tarihinin kayıt tarihinden sonra olması
--   - TC-DB-06: Son giriş tarihinin (last_login_at UTC) kayıt tarihinden sonra olması
--   - TC-DB-07: Negatif sayaç değeri gönderme
--   - TC-DB-08: Son 30 günlük giriş sayısı 0 iken kullanım süresinin pozitif olması
--   - TC-DB-09..12: Son giriş tarihi ile 30 günlük giriş sayaçlarının tutarsız olduğu 4 durum
--   - TC-DB-13: Tüm olumsuz denemeler sonrasında mevcut kayıtların korunduğunun doğrulanması
--   - TC-DB-16: Son giriş tarihi pencerelerinde 0, 29, 30, 59 ve 60 günlük geçerli sınır değerleri
--   Hem psql (-v ON_ERROR_STOP=1 dâhil) hem pgAdmin Query Tool içinde,
--   sınırlı yetkili `akilli_musteri_app` hesabıyla çalıştırılabilir.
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
    -- TC-DB-01: A001 örnek kaydının mevcut ve beklenen değerlerde olduğunu doğrula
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
        RAISE EXCEPTION 'ÖN KOŞUL HATASI: A001 (2026-12-07) kaydı bulunamadı. Önce 03_seed_a001.sql dosyasını çalıştırın.';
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
    -- TC-DB-02 (§3 Adım 4.1): Aynı kimlik-tarihi (A001, 2026-12-07) ikinci kez ekle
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
    -- TC-DB-03 (§3 Adım 4.2): subscription_plan alanını boş metin gönder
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
    -- TC-DB-04 (§3 Adım 4.3): Geciken ödeme sayısını toplam ödemeden büyük yap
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
    -- TC-DB-05: Abonelik başlangıç tarihinin kayıt tarihinden (snapshot_date) sonra olması
    -- ------------------------------------------------------------------------
    BEGIN
        INSERT INTO subscribers (
            subscriber_id, full_name, snapshot_date, last_login_at,
            logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
            subscription_started_at, payments_due_last_90d, late_payments_last_90d,
            latest_support_message, subscription_plan
        )
        VALUES (
            'NEG-START-01', 'Gelecek Başlangıç Tarihi', DATE '2026-12-07', NULL,
            4, 12, 95,
            DATE '2026-12-08', 3, 1,
            NULL, 'Basic'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Kayıt tarihinden sonraki subscription_started_at engellenmedi!';
    EXCEPTION
        WHEN check_violation THEN
            GET STACKED DIAGNOSTICS
                v_constraint = CONSTRAINT_NAME,
                v_err_msg    = MESSAGE_TEXT;
            IF v_constraint <> 'chk_subscribers_started_not_after_snapshot' THEN
                RAISE EXCEPTION 'Yanlış kısıt tetiklendi: %', v_constraint;
            END IF;
            RAISE NOTICE '[GEÇTİ] TC-DB-05 (Gelecek abonelik başlangıç tarihi reddi): kısıt=% | mesaj=%', v_constraint, v_err_msg;
    END;

    -- ------------------------------------------------------------------------
    -- TC-DB-06: Son giriş tarihinin (last_login_at UTC) kayıt tarihinden sonra olması
    -- ------------------------------------------------------------------------
    BEGIN
        INSERT INTO subscribers (
            subscriber_id, full_name, snapshot_date, last_login_at,
            logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
            subscription_started_at, payments_due_last_90d, late_payments_last_90d,
            latest_support_message, subscription_plan
        )
        VALUES (
            'NEG-LOGIN-FUTURE-01', 'Gelecek Son Giriş Testi', DATE '2026-12-07', TIMESTAMPTZ '2026-12-08T00:15:00Z',
            4, 12, 95,
            DATE '2026-03-10', 3, 1,
            NULL, 'Basic'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: Kayıt tarihinden sonraki last_login_at engellenmedi!';
    EXCEPTION
        WHEN check_violation THEN
            GET STACKED DIAGNOSTICS
                v_constraint = CONSTRAINT_NAME,
                v_err_msg    = MESSAGE_TEXT;
            IF v_constraint <> 'chk_subscribers_last_login_not_after_snapshot' THEN
                RAISE EXCEPTION 'Yanlış kısıt tetiklendi: %', v_constraint;
            END IF;
            RAISE NOTICE '[GEÇTİ] TC-DB-06 (Kayıt tarihinden sonraki son giriş tarihi reddi): kısıt=% | mesaj=%', v_constraint, v_err_msg;
    END;

    -- ------------------------------------------------------------------------
    -- TC-DB-07: Sayaç alanına negatif tam sayı gönderilmesi
    -- ------------------------------------------------------------------------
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
            GET STACKED DIAGNOSTICS
                v_constraint = CONSTRAINT_NAME,
                v_err_msg    = MESSAGE_TEXT;
            IF v_constraint <> 'chk_subscribers_non_negative_counts' THEN
                RAISE EXCEPTION 'Yanlış kısıt tetiklendi: %', v_constraint;
            END IF;
            RAISE NOTICE '[GEÇTİ] TC-DB-07 (Negatif sayaç reddi): kısıt=% | mesaj=%', v_constraint, v_err_msg;
    END;

    -- ------------------------------------------------------------------------
    -- TC-DB-08: Son 30 günlük giriş sayısı 0 iken kullanım süresinin pozitif olması
    -- ------------------------------------------------------------------------
    BEGIN
        INSERT INTO subscribers (
            subscriber_id, full_name, snapshot_date, last_login_at,
            logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
            subscription_started_at, payments_due_last_90d, late_payments_last_90d,
            latest_support_message, subscription_plan
        )
        VALUES (
            'NEG-ZERO-LOGIN-USAGE-01', 'Sıfır Giriş Pozitif Kullanım', DATE '2026-12-07', NULL,
            0, 8, 45,
            DATE '2026-03-10', 3, 0,
            NULL, 'Standard'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: logins_last_30d=0 iken usage_minutes_last_30d>0 engellenmedi!';
    EXCEPTION
        WHEN check_violation THEN
            GET STACKED DIAGNOSTICS
                v_constraint = CONSTRAINT_NAME,
                v_err_msg    = MESSAGE_TEXT;
            IF v_constraint <> 'chk_subscribers_zero_logins_zero_usage' THEN
                RAISE EXCEPTION 'Yanlış kısıt tetiklendi: %', v_constraint;
            END IF;
            RAISE NOTICE '[GEÇTİ] TC-DB-08 (Sıfır girişte pozitif kullanım süresi reddi): kısıt=% | mesaj=%', v_constraint, v_err_msg;
    END;

    -- ------------------------------------------------------------------------
    -- TC-DB-09: logins_last_30d > 0 iken last_login_at tarihinin son 30 gün (0..29 gün) dışında olması
    -- ------------------------------------------------------------------------
    BEGIN
        INSERT INTO subscribers (
            subscriber_id, full_name, snapshot_date, last_login_at,
            logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
            subscription_started_at, payments_due_last_90d, late_payments_last_90d,
            latest_support_message, subscription_plan
        )
        VALUES (
            'NEG-WIN-01', 'Pencere Tutarsızlığı Son 30 Gün Dışı', DATE '2026-12-07', TIMESTAMPTZ '2026-10-28T12:00:00Z',
            3, 5, 60,
            DATE '2026-03-10', 3, 0,
            NULL, 'Premium'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: logins_last_30d>0 iken 40 gün önceki last_login_at engellenmedi!';
    EXCEPTION
        WHEN check_violation THEN
            GET STACKED DIAGNOSTICS
                v_constraint = CONSTRAINT_NAME,
                v_err_msg    = MESSAGE_TEXT;
            IF v_constraint <> 'chk_subscribers_last_login_window_consistency' THEN
                RAISE EXCEPTION 'Yanlış kısıt tetiklendi: %', v_constraint;
            END IF;
            RAISE NOTICE '[GEÇTİ] TC-DB-09 (logins_last_30d>0 iken son 30 gün dışı son giriş reddi): kısıt=% | mesaj=%', v_constraint, v_err_msg;
    END;

    -- ------------------------------------------------------------------------
    -- TC-DB-10: logins_last_30d = 0 ve logins_prev_30d > 0 iken last_login_at < 30 gün
    -- ------------------------------------------------------------------------
    BEGIN
        INSERT INTO subscribers (
            subscriber_id, full_name, snapshot_date, last_login_at,
            logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
            subscription_started_at, payments_due_last_90d, late_payments_last_90d,
            latest_support_message, subscription_plan
        )
        VALUES (
            'NEG-WIN-02', 'Pencere Tutarsızlığı Önceki Dönem Yakın Tarih', DATE '2026-12-07', TIMESTAMPTZ '2026-11-27T12:00:00Z',
            0, 5, 0,
            DATE '2026-03-10', 3, 0,
            NULL, 'Standard'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: logins_last_30d=0, logins_prev_30d>0 iken 10 gün önceki last_login_at engellenmedi!';
    EXCEPTION
        WHEN check_violation THEN
            GET STACKED DIAGNOSTICS
                v_constraint = CONSTRAINT_NAME,
                v_err_msg    = MESSAGE_TEXT;
            IF v_constraint <> 'chk_subscribers_last_login_window_consistency' THEN
                RAISE EXCEPTION 'Yanlış kısıt tetiklendi: %', v_constraint;
            END IF;
            RAISE NOTICE '[GEÇTİ] TC-DB-10 (logins_last_30d=0, logins_prev_30d>0 iken <30 gün son giriş reddi): kısıt=% | mesaj=%', v_constraint, v_err_msg;
    END;

    -- ------------------------------------------------------------------------
    -- TC-DB-11: logins_last_30d = 0 ve logins_prev_30d > 0 iken last_login_at > 59 gün
    -- ------------------------------------------------------------------------
    BEGIN
        INSERT INTO subscribers (
            subscriber_id, full_name, snapshot_date, last_login_at,
            logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
            subscription_started_at, payments_due_last_90d, late_payments_last_90d,
            latest_support_message, subscription_plan
        )
        VALUES (
            'NEG-WIN-03', 'Pencere Tutarsızlığı Önceki Dönem Eski Tarih', DATE '2026-12-07', TIMESTAMPTZ '2026-09-23T12:00:00Z',
            0, 5, 0,
            DATE '2026-03-10', 3, 0,
            NULL, 'Standard'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: logins_last_30d=0, logins_prev_30d>0 iken 75 gün önceki last_login_at engellenmedi!';
    EXCEPTION
        WHEN check_violation THEN
            GET STACKED DIAGNOSTICS
                v_constraint = CONSTRAINT_NAME,
                v_err_msg    = MESSAGE_TEXT;
            IF v_constraint <> 'chk_subscribers_last_login_window_consistency' THEN
                RAISE EXCEPTION 'Yanlış kısıt tetiklendi: %', v_constraint;
            END IF;
            RAISE NOTICE '[GEÇTİ] TC-DB-11 (logins_last_30d=0, logins_prev_30d>0 iken >59 gün son giriş reddi): kısıt=% | mesaj=%', v_constraint, v_err_msg;
    END;

    -- ------------------------------------------------------------------------
    -- TC-DB-12: Her iki 30 günlük dönemde de giriş sayısı 0 iken last_login_at < 60 gün
    -- ------------------------------------------------------------------------
    BEGIN
        INSERT INTO subscribers (
            subscriber_id, full_name, snapshot_date, last_login_at,
            logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
            subscription_started_at, payments_due_last_90d, late_payments_last_90d,
            latest_support_message, subscription_plan
        )
        VALUES (
            'NEG-WIN-04', 'Pencere Tutarsızlığı İki Dönem Sıfır Giriş', DATE '2026-12-07', TIMESTAMPTZ '2026-11-17T12:00:00Z',
            0, 0, 0,
            DATE '2026-03-10', 3, 0,
            NULL, 'Basic'
        );
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: İki dönemde 0 giriş varken 20 gün önceki last_login_at engellenmedi!';
    EXCEPTION
        WHEN check_violation THEN
            GET STACKED DIAGNOSTICS
                v_constraint = CONSTRAINT_NAME,
                v_err_msg    = MESSAGE_TEXT;
            IF v_constraint <> 'chk_subscribers_last_login_window_consistency' THEN
                RAISE EXCEPTION 'Yanlış kısıt tetiklendi: %', v_constraint;
            END IF;
            RAISE NOTICE '[GEÇTİ] TC-DB-12 (İki dönemde 0 giriş varken <60 gün son giriş reddi): kısıt=% | mesaj=%', v_constraint, v_err_msg;
    END;

    -- ------------------------------------------------------------------------
    -- TC-DB-13: Önceki kayıtların korunduğunu doğrula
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

    RAISE NOTICE '[GEÇTİ] TC-DB-13: Tüm olumsuz denemeler sonrasında mevcut kayıtlar korundu (toplam kayıt=%).', v_after_count;
END $$;

-- ============================================================================
-- TC-DB-16: Son giriş tarihi pencerelerinde 0, 29, 30, 59 ve 60 günlük
--           geçerli sınır değerlerinin kabul edildiğini doğrula (BEGIN ... ROLLBACK)
-- ============================================================================
BEGIN;

DO $$
DECLARE
    v_bnd_count BIGINT;
    v_days_arr  INTEGER[];
BEGIN
    -- snapshot_date = 2026-12-07 için tam sınır tarihleri:
    -- 0 gün  : 2026-12-07T23:59:59Z (logins_last_30d = 1, logins_prev_30d = 0)
    -- 29 gün : 2026-11-08T00:00:00Z (logins_last_30d = 1, logins_prev_30d = 4)
    -- 30 gün : 2026-11-07T23:59:59Z (logins_last_30d = 0, logins_prev_30d = 1)
    -- 59 gün : 2026-10-09T00:00:00Z (logins_last_30d = 0, logins_prev_30d = 1)
    -- 60 gün : 2026-10-08T23:59:59Z (logins_last_30d = 0, logins_prev_30d = 0)
    INSERT INTO subscribers (
        subscriber_id, full_name, snapshot_date, last_login_at,
        logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
        subscription_started_at, payments_due_last_90d, late_payments_last_90d,
        latest_support_message, subscription_plan
    )
    VALUES
        ('BND-00D', 'Sınır 0 Gün',  DATE '2026-12-07', TIMESTAMPTZ '2026-12-07T23:59:59Z', 1, 0, 15, DATE '2026-01-10', 3, 0, NULL, 'Basic'),
        ('BND-29D', 'Sınır 29 Gün', DATE '2026-12-07', TIMESTAMPTZ '2026-11-08T00:00:00Z', 1, 4, 20, DATE '2026-01-10', 3, 0, NULL, 'Standard'),
        ('BND-30D', 'Sınır 30 Gün', DATE '2026-12-07', TIMESTAMPTZ '2026-11-07T23:59:59Z', 0, 1,  0, DATE '2026-01-10', 3, 0, NULL, 'Standard'),
        ('BND-59D', 'Sınır 59 Gün', DATE '2026-12-07', TIMESTAMPTZ '2026-10-09T00:00:00Z', 0, 1,  0, DATE '2026-01-10', 3, 0, NULL, 'Premium'),
        ('BND-60D', 'Sınır 60 Gün', DATE '2026-12-07', TIMESTAMPTZ '2026-10-08T23:59:59Z', 0, 0,  0, DATE '2026-01-10', 3, 0, NULL, 'Basic');

    SELECT
        COUNT(*),
        ARRAY_AGG((snapshot_date - (last_login_at AT TIME ZONE 'UTC')::date) ORDER BY subscriber_id)
    INTO v_bnd_count, v_days_arr
    FROM subscribers
    WHERE subscriber_id IN ('BND-00D', 'BND-29D', 'BND-30D', 'BND-59D', 'BND-60D')
      AND snapshot_date = DATE '2026-12-07';

    IF v_bnd_count <> 5 OR v_days_arr <> ARRAY[0, 29, 30, 59, 60] THEN
        RAISE EXCEPTION 'SINIR DEĞER HATASI: Beklenen 5 kayıt ve [0,29,30,59,60] gün farkı; gözlenen adet=%, günler=%',
            v_bnd_count, v_days_arr;
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-16: Giriş tarihi pencerelerinde 0, 29, 30, 59 ve 60 günlük 5 geçerli sınır değeri (gün farkları=%) başarıyla kabul edildi.', v_days_arr;
END $$;

ROLLBACK;

-- Son durum özeti:
SELECT
    COUNT(*) AS total_records_after_negative_and_boundary_tests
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
