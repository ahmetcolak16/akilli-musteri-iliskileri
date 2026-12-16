-- ============================================================================
-- BMT-315 Akıllı Müşteri İlişkileri
-- Dosya: database/05_verify_csv_compatibility.sql
-- Sorumlu: Talha Baloğlu (feat/db-schema)
-- Açıklama: Depodaki 18 satırlık (`data/examples/demo_subscribers_small.csv`) ve
--           1.000 satırlık (`data/examples/subscribers_1000.csv`) sentetik CSV
--           veri kümelerinin PostgreSQL `subscribers` şeması ve tüm CHECK/UNIQUE
--           kısıtlarıyla %100 uyumlu olduğunu izole bir test veritabanında
--           (`akilli_musteri_test`) tekrar çalıştırılabilir şekilde doğrular.
-- Önemli Tasarım Notu:
--   `analysis_results`, `intervention_candidates` ve `intervention_recommendations`
--   tablolarının `subscribers(id)` üzerine kurduğu yabancı anahtar (ON DELETE RESTRICT)
--   ilişkilerini bozmamak için bu betikte `DELETE FROM subscribers` KULLANILMAZ.
--   İzole test veritabanında `BEGIN ... ROLLBACK` içinde ekleme farkı (+18 ve +1000)
--   ölçülerek doğrulama yapılır ve işlem sonunda veritabanı önceki durumuna döner.
-- ============================================================================

\set ON_ERROR_STOP on
SET client_encoding = 'UTF8';
SET TIME ZONE 'UTC';

SELECT COUNT(*) AS count_before_csv_test FROM subscribers;

BEGIN;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM subscribers
        WHERE subscriber_id LIKE 'DEMO-%' OR subscriber_id LIKE 'SUB-%'
    ) THEN
        RAISE EXCEPTION 'İZOLE ORTAM UYARISI: Bu veritabanında zaten DEMO-* veya SUB-* kayıtları bulunuyor. Mevcut ilişkili verileri silmemek için CSV uyumluluk testini izole test veritabanında (akilli_musteri_test / database\run_isolated_tests.ps1) çalıştırın.';
    END IF;
END $$;

-- 1) 18 satırlık demo CSV dosyasını içe aktar ve doğrula
\copy subscribers (subscriber_id, full_name, snapshot_date, last_login_at, logins_last_30d, logins_prev_30d, usage_minutes_last_30d, subscription_started_at, payments_due_last_90d, late_payments_last_90d, latest_support_message, subscription_plan) FROM 'data/examples/demo_subscribers_small.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')

DO $$
DECLARE
    v_demo_count     BIGINT;
    v_null_login_cnt BIGINT;
    v_null_msg_cnt   BIGINT;
    v_zero_due_cnt   BIGINT;
BEGIN
    SELECT COUNT(*) INTO v_demo_count
    FROM subscribers
    WHERE subscriber_id LIKE 'DEMO-%';

    IF v_demo_count <> 18 THEN
        RAISE EXCEPTION 'CSV UYUMLULUK HATASI (demo_subscribers_small.csv): Beklenen 18 satır, gözlenen %', v_demo_count;
    END IF;

    SELECT COUNT(*) INTO v_null_login_cnt FROM subscribers WHERE subscriber_id LIKE 'DEMO-%' AND last_login_at IS NULL;
    SELECT COUNT(*) INTO v_null_msg_cnt   FROM subscribers WHERE subscriber_id LIKE 'DEMO-%' AND latest_support_message IS NULL;
    SELECT COUNT(*) INTO v_zero_due_cnt   FROM subscribers WHERE subscriber_id LIKE 'DEMO-%' AND payments_due_last_90d = 0;

    IF v_null_login_cnt < 1 OR v_null_msg_cnt < 1 OR v_zero_due_cnt < 1 THEN
        RAISE EXCEPTION 'CSV KENAR DURUM HATASI: NULL son giriş (%), NULL mesaj (%) veya 0 ödeme yükümlülüğü (%) beklenen şekilde aktarılmadı!',
            v_null_login_cnt, v_null_msg_cnt, v_zero_due_cnt;
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-14a: demo_subscribers_small.csv (18/18 satır; null_login=%, null_msg=%, zero_due=%) DELETE kullanılmadan doğrulandı.',
        v_null_login_cnt, v_null_msg_cnt, v_zero_due_cnt;
END $$;

-- 2) 1.000 satırlık sentetik abone CSV dosyasını içe aktar ve doğrula
\copy subscribers (subscriber_id, full_name, snapshot_date, last_login_at, logins_last_30d, logins_prev_30d, usage_minutes_last_30d, subscription_started_at, payments_due_last_90d, late_payments_last_90d, latest_support_message, subscription_plan) FROM 'data/examples/subscribers_1000.csv' WITH (FORMAT csv, HEADER true, NULL '', ENCODING 'UTF8')

DO $$
DECLARE
    v_sub_count  BIGINT;
    v_both_count BIGINT;
BEGIN
    SELECT COUNT(*) INTO v_sub_count
    FROM subscribers
    WHERE subscriber_id LIKE 'SUB-%';

    SELECT COUNT(*) INTO v_both_count
    FROM subscribers
    WHERE subscriber_id LIKE 'DEMO-%' OR subscriber_id LIKE 'SUB-%';

    IF v_sub_count <> 1000 OR v_both_count <> 1018 THEN
        RAISE EXCEPTION 'CSV UYUMLULUK HATASI (subscribers_1000.csv): Beklenen 1000 (toplam 1018), gözlenen % (toplam %)',
            v_sub_count, v_both_count;
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-14b: subscribers_1000.csv (1000/1000 satır; toplam 1018/1018) DELETE kullanılmadan doğrulandı.';
END $$;

ROLLBACK;

SELECT COUNT(*) AS count_after_rollback FROM subscribers;
