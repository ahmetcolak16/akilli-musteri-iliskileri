-- ============================================================================
-- BMT-315 Akıllı Müşteri İlişkileri
-- Dosya: database/02_app_role.sql
-- Sorumlu: Talha Baloğlu (feat/db-schema)
-- Açıklama: FastAPI arka ucunun postgres yönetici (superuser) hesabı yerine
--           en az yetki ilkesiyle (least privilege) bağlanması için
--           sınırlı yetkili `akilli_musteri_app` uygulama rolünü kurar ve
--           yetki sınırlarını otomatik doğrular (NFR-022).
-- Not: Bu betik yönetici hesapla (ör. -U postgres) çalıştırılır.
--      Parola kaynak koda yazılmaz; yerel parola için `\password akilli_musteri_app`
--      veya pgpass.conf / backend/.env kullanılır.
-- ============================================================================

SET client_encoding = 'UTF8';

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'akilli_musteri_app') THEN
        CREATE ROLE akilli_musteri_app WITH
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOINHERIT
            NOREPLICATION
            NOBYPASSRLS;
    ELSE
        -- Mevcut yerel parolayı ezmeden yetki bayraklarını sınırlandırır.
        ALTER ROLE akilli_musteri_app WITH
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOINHERIT
            NOREPLICATION
            NOBYPASSRLS;
    END IF;

    -- Mevcut veritabanına yalnızca bağlantı (CONNECT) izni ver; CREATE/TEMPORARY verme.
    EXECUTE format('REVOKE ALL ON DATABASE %I FROM akilli_musteri_app', current_database());
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO akilli_musteri_app', current_database());
END $$;

-- public şemasında DDL (tablo oluşturma) yetkisini kapat, yalnızca USAGE ver.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM akilli_musteri_app;
GRANT USAGE ON SCHEMA public TO akilli_musteri_app;

-- subscribers tablosunda yalnızca gerekli DML (SELECT, INSERT, UPDATE, DELETE) izinlerini ver;
-- TRUNCATE, TRIGGER, REFERENCES veya DDL/sahiplik yetkisi verilmez.
REVOKE ALL ON TABLE public.subscribers FROM akilli_musteri_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.subscribers TO akilli_musteri_app;

-- Identity / sequence kullanımı için yalnızca USAGE ve SELECT ver.
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO akilli_musteri_app;

-- Sonraki fazlarda eklenecek uygulama tabloları ve sequence'ler için varsayılan en az yetkiler:
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO akilli_musteri_app;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO akilli_musteri_app;

-- ============================================================================
-- TC-DB-15: Uygulama rolü en az yetki doğrulaması (BEGIN ... ROLLBACK)
-- ============================================================================
BEGIN;

DO $$
DECLARE
    v_rol RECORD;
BEGIN
    SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls, rolcanlogin
    INTO v_rol
    FROM pg_roles
    WHERE rolname = 'akilli_musteri_app';

    IF NOT FOUND OR NOT v_rol.rolcanlogin THEN
        RAISE EXCEPTION 'ROL HATASI: akilli_musteri_app giriş yapabilir durumda değil!';
    END IF;

    IF v_rol.rolsuper OR v_rol.rolcreatedb OR v_rol.rolcreaterole OR v_rol.rolreplication OR v_rol.rolbypassrls THEN
        RAISE EXCEPTION 'YETKİ HATASI: akilli_musteri_app yönetici bayraklarına sahip olmamalıdır!';
    END IF;

    RAISE NOTICE '[GEÇTİ] TC-DB-15a: akilli_musteri_app rol bayrakları doğrulandı (superuser=false, createdb=false, createrole=false, login=true).';
END $$;

SET LOCAL ROLE akilli_musteri_app;

DO $$
DECLARE
    v_cnt BIGINT;
BEGIN
    -- 1) İzin verilen DML işlemleri (INSERT / SELECT / DELETE) çalışmalı:
    INSERT INTO public.subscribers (
        subscriber_id, full_name, snapshot_date, last_login_at,
        logins_last_30d, logins_prev_30d, usage_minutes_last_30d,
        subscription_started_at, payments_due_last_90d, late_payments_last_90d,
        latest_support_message, subscription_plan
    )
    VALUES (
        'ROLE-TEST-01', 'Yetki Testi', DATE '2026-12-07', TIMESTAMPTZ '2026-12-03T15:00:00Z',
        4, 12, 95,
        DATE '2026-03-10', 3, 1,
        NULL, 'Basic'
    );

    SELECT COUNT(*) INTO v_cnt
    FROM public.subscribers
    WHERE subscriber_id = 'ROLE-TEST-01' AND snapshot_date = DATE '2026-12-07';

    IF v_cnt <> 1 THEN
        RAISE EXCEPTION 'DML HATASI: akilli_musteri_app geçerli kaydı ekleyemedi veya okuyamadı!';
    END IF;

    DELETE FROM public.subscribers
    WHERE subscriber_id = 'ROLE-TEST-01' AND snapshot_date = DATE '2026-12-07';

    RAISE NOTICE '[GEÇTİ] TC-DB-15b: akilli_musteri_app ile SELECT / INSERT / DELETE işlemleri doğrulandı.';

    -- 2) Yetkisiz DDL: CREATE TABLE engellenmeli
    BEGIN
        EXECUTE 'CREATE TABLE public.unauthorized_test_table (id INT)';
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: akilli_musteri_app tablo oluşturabildi!';
    EXCEPTION
        WHEN insufficient_privilege THEN
            RAISE NOTICE '[GEÇTİ] TC-DB-15c (CREATE TABLE engeli): insufficient_privilege ile reddedildi.';
    END;

    -- 3) Yetkisiz DDL: DROP TABLE engellenmeli
    BEGIN
        EXECUTE 'DROP TABLE public.subscribers';
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: akilli_musteri_app subscribers tablosunu silebildi!';
    EXCEPTION
        WHEN insufficient_privilege THEN
            RAISE NOTICE '[GEÇTİ] TC-DB-15d (DROP TABLE engeli): insufficient_privilege ile reddedildi.';
    END;

    -- 4) Yetkisiz TRUNCATE engellenmeli
    BEGIN
        EXECUTE 'TRUNCATE TABLE public.subscribers';
        RAISE EXCEPTION 'BEKLENMEYEN BAŞARI: akilli_musteri_app TRUNCATE çalıştırabildi!';
    EXCEPTION
        WHEN insufficient_privilege THEN
            RAISE NOTICE '[GEÇTİ] TC-DB-15e (TRUNCATE engeli): insufficient_privilege ile reddedildi.';
    END;
END $$;

ROLLBACK;
