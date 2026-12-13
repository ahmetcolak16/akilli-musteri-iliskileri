-- ============================================================================
-- BMT-315 Akıllı Müşteri İlişkileri
-- Dosya: database/05_verify_csv_compatibility.sql
-- Sorumlu: Talha Baloğlu (feat/db-schema)
-- Açıklama: Depodaki 18 satırlık (`data/examples/demo_subscribers_small.csv`) ve
--           1.000 satırlık (`data/examples/subscribers_1000.csv`) sentetik CSV
--           veri kümelerinin PostgreSQL `subscribers` şeması ve tüm CHECK/UNIQUE
--           kısıtlarıyla %100 uyumlu olduğunu tekrar çalıştırılabilir şekilde doğrular.
-- Not: Depo kök dizininden (`akilli-musteri-iliskileri/`) psql ile çalıştırılır.
--      İşlem `BEGIN ... ROLLBACK` içinde yürütüldüğü için mevcut verileri bozmaz
--      ve sınırlı yetkili `akilli_musteri_app` hesabıyla doğrudan çalışır.
-- ============================================================================

\set ON_ERROR_STOP on
SET client_encoding = 'UTF8';
SET TIME ZONE 'UTC';

SELECT COUNT(*) AS count_before_csv_test FROM subscribers;

BEGIN;

-- Önceki deneme kayıtlarıyla kimlik çakışması olmaması için yalnızca bu
-- işlem (transaction) içinde tabloyu boşaltıyoruz; sonda ROLLBACK ile geri alınır.
DELETE FROM subscribers;

-- 1) 18 satırlık demo CSV dosyasını içe aktar ve doğrula
\copy subscribers (subscriber_id, full_name, snapshot_date, last_login_at, logins_last_30d, logins_prev_30d, usage_minutes_last_30d, subscription_started_at, payments_due_last_90d, late_payments_last_90d, latest_support_message, subscription_plan) FROM 'data/examples/demo_subscribers_small.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')

DO $$
DECLARE
    v_demo_count     BIGINT;
    v_null_login_cnt BIGINT;
    v_null_msg_cnt   BIGINT;
    v_zero_due_cnt   BIGINT;
BEGIN
    SELECT COUNT(*) INTO v_demo_count FROM subscribers;
    IF v_demo_count <> 18 THEN
        RAISE EXCEPTION 'CSV UYUMLULUK HATASI (demo_subscribers_small.csv): Beklenen 18 satır, gözlenen %', v_demo_count;
    END IF;

    SELECT COUNT(*) INTO v_null_login_cnt FROM subscribers WHERE last_login_at IS NULL;
    SELECT COUNT(*) INTO v_null_msg_cnt   FROM subscribers WHERE latest_support_message IS NULL;
    SELECT COUNT(*) INTO v_zero_due_cnt   FROM subscribers WHERE payments_due_last_90d = 0;

    IF v_null_login_cnt < 1 OR v_null_msg_cnt < 1 OR v_zero_due_cnt < 1 THEN
        RAISE EXCEPTION 'CSV KENAR DURUM HATASI: NULL son giriş (%), NULL mesaj (%) veya 0 ödeme yükümlülüğü (%) beklenen şekilde aktarılmadı!',
            v_null_login_cnt, v_null_msg_cnt, v_zero_due_cnt;
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-14a: demo_subscribers_small.csv (18/18 satır; null_login=%, null_msg=%, zero_due=%) şema kısıtlarıyla doğrulandı.',
        v_null_login_cnt, v_null_msg_cnt, v_zero_due_cnt;
END $$;

-- 2) 1.000 satırlık sentetik abone CSV dosyasını içe aktar ve doğrula
\copy subscribers (subscriber_id, full_name, snapshot_date, last_login_at, logins_last_30d, logins_prev_30d, usage_minutes_last_30d, subscription_started_at, payments_due_last_90d, late_payments_last_90d, latest_support_message, subscription_plan) FROM 'data/examples/subscribers_1000.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')

DO $$
DECLARE
    v_total_count BIGINT;
BEGIN
    SELECT COUNT(*) INTO v_total_count FROM subscribers;
    IF v_total_count <> 1018 THEN
        RAISE EXCEPTION 'CSV UYUMLULUK HATASI (subscribers_1000.csv): Beklenen toplam 1018 satır (18 + 1000), gözlenen %', v_total_count;
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-14b: subscribers_1000.csv (1000/1000 satır; toplam 1018/1018) şema kısıtlarıyla doğrulandı.';
END $$;

ROLLBACK;

SELECT COUNT(*) AS count_after_rollback FROM subscribers;
