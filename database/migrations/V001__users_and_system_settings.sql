-- ============================================================================
-- BMT-315 Akıllı Müşteri İlişkileri
-- Migration: V001__users_and_system_settings.sql
-- Sorumlu: Talha Baloğlu (feat/db-schema)
-- Açıklama:
--   1) Sürümlendirilmiş şema geçiş kaydı tablosu (`schema_migrations`)
--   2) Sistem Yöneticisi ve Müşteri İlişkileri Yetkilisi kullanıcı hesapları (`user_accounts`)
--   3) Oturum zaman aşımı, bildirim ve bütçe modu (analiz bazlı / ortak havuz)
--      sistem ayarları (`system_settings`)
-- Not: Mevcut `subscribers` tablosuna ve verilerine dokunmaz.
-- ============================================================================

SET client_encoding = 'UTF8';

BEGIN;

CREATE TABLE IF NOT EXISTS public.schema_migrations (
    version TEXT PRIMARY KEY,
    description TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_schema_migrations_version_nonempty CHECK (btrim(version) <> '')
);

CREATE TABLE IF NOT EXISTS public.user_accounts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username TEXT NOT NULL,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    is_protected BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT uq_user_accounts_username
        UNIQUE (username),

    CONSTRAINT chk_user_accounts_username_nonempty
        CHECK (btrim(username) <> ''),

    CONSTRAINT chk_user_accounts_display_name_nonempty
        CHECK (btrim(display_name) <> ''),

    CONSTRAINT chk_user_accounts_role
        CHECK (role IN ('Sistem Yöneticisi', 'Müşteri İlişkileri Yetkilisi')),

    -- Parolalar düz metin tutulmaz; yalnızca tuz eklenmiş özet (hash) kabul edilir (NFR-022).
    CONSTRAINT chk_user_accounts_password_hash_nonempty
        CHECK (btrim(password_hash) <> '' AND length(btrim(password_hash)) >= 20),

    CONSTRAINT chk_user_accounts_status
        CHECK (status IN ('active', 'inactive')),

    -- Korumalı birincil yönetici hesabı pasife alınamaz.
    CONSTRAINT chk_user_accounts_protected_active
        CHECK (NOT is_protected OR status = 'active')
);

CREATE TABLE IF NOT EXISTS public.system_settings (
    id INTEGER PRIMARY KEY DEFAULT 1,
    session_timeout_minutes INTEGER NOT NULL DEFAULT 30,
    notifications_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    budget_mode TEXT NOT NULL DEFAULT 'per_analysis',
    global_budget_limit_try NUMERIC(12, 2) NOT NULL DEFAULT 2500.00,
    global_support_slot_limit INTEGER NOT NULL DEFAULT 15,
    global_reserved_budget_try NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    global_reserved_support_slots INTEGER NOT NULL DEFAULT 0,
    global_consumed_budget_try NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    global_consumed_support_slots INTEGER NOT NULL DEFAULT 0,
    global_remaining_budget_try NUMERIC(12, 2) GENERATED ALWAYS AS (
        global_budget_limit_try - global_reserved_budget_try - global_consumed_budget_try
    ) STORED,
    global_remaining_support_slots INTEGER GENERATED ALWAYS AS (
        global_support_slot_limit - global_reserved_support_slots - global_consumed_support_slots
    ) STORED,
    default_followup_window_days INTEGER,
    followup_window_start_rule TEXT,
    updated_by_user_id BIGINT REFERENCES public.user_accounts(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    -- Tek satırlı (singleton) sistem yapılandırması
    CONSTRAINT chk_system_settings_singleton
        CHECK (id = 1),

    -- Görev Planı §4.5 ve frontend doğrulanması: 5-120 dakika dâhil tam sayı
    CONSTRAINT chk_system_settings_session_timeout
        CHECK (session_timeout_minutes BETWEEN 5 AND 120),

    -- Bütçe modu: analiz bazlı (per_analysis) veya ortak havuz (global_pool)
    CONSTRAINT chk_system_settings_budget_mode
        CHECK (budget_mode IN ('per_analysis', 'global_pool')),

    CONSTRAINT chk_system_settings_global_budget_nonneg
        CHECK (
            global_budget_limit_try >= 0
            AND global_reserved_budget_try >= 0
            AND global_consumed_budget_try >= 0
        ),

    CONSTRAINT chk_system_settings_global_budget_not_exceeded
        CHECK (
            budget_mode <> 'global_pool'
            OR (global_reserved_budget_try + global_consumed_budget_try <= global_budget_limit_try)
        ),

    CONSTRAINT chk_system_settings_global_slots_nonneg
        CHECK (
            global_support_slot_limit >= 0
            AND global_reserved_support_slots >= 0
            AND global_consumed_support_slots >= 0
        ),

    CONSTRAINT chk_system_settings_global_slots_not_exceeded
        CHECK (
            budget_mode <> 'global_pool'
            OR (global_reserved_support_slots + global_consumed_support_slots <= global_support_slot_limit)
        ),

    CONSTRAINT chk_system_settings_followup_days
        CHECK (default_followup_window_days IS NULL OR default_followup_window_days > 0)
);

-- Demo kullanıcı rolleri (parola alanı tuzlu PBKDF2-SHA256 yer tutucu özettir; gerçek parola Git'e girmez)
INSERT INTO public.user_accounts (username, display_name, role, password_hash, status, is_protected)
VALUES
    (
        'admin',
        'Ahmet Çolak',
        'Sistem Yöneticisi',
        'pbkdf2_sha256$600000$demo_salt_admin$8f9d2b7a1c4e6f0a3b5c7d9e1f2a3b4c5d6e7f8a9b0c1d2e3f4a5b6c7d8e9f0a',
        'active',
        TRUE
    ),
    (
        'yetkili',
        'Selin Yılmaz',
        'Müşteri İlişkileri Yetkilisi',
        'pbkdf2_sha256$600000$demo_salt_officer$1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b',
        'active',
        FALSE
    )
ON CONFLICT (username) DO NOTHING;

INSERT INTO public.system_settings (
    id,
    session_timeout_minutes,
    notifications_enabled,
    budget_mode,
    global_budget_limit_try,
    global_support_slot_limit
)
VALUES (1, 30, TRUE, 'per_analysis', 2500.00, 15)
ON CONFLICT (id) DO NOTHING;

-- Sınırlı yetkili uygulama hesabı izinleri (DELETE yetkisi verilmez; hesaplar pasife alınır)
REVOKE ALL ON TABLE public.schema_migrations FROM akilli_musteri_app;
GRANT SELECT ON TABLE public.schema_migrations TO akilli_musteri_app;

REVOKE ALL ON TABLE public.user_accounts FROM akilli_musteri_app;
GRANT SELECT, INSERT, UPDATE ON TABLE public.user_accounts TO akilli_musteri_app;
GRANT USAGE, SELECT ON SEQUENCE public.user_accounts_id_seq TO akilli_musteri_app;

REVOKE ALL ON TABLE public.system_settings FROM akilli_musteri_app;
GRANT SELECT, INSERT, UPDATE ON TABLE public.system_settings TO akilli_musteri_app;

INSERT INTO public.schema_migrations (version, description)
VALUES ('V001', 'Kullanıcı hesapları (user_accounts) ve sistem ayarları (system_settings) tabloları')
ON CONFLICT (version) DO NOTHING;

COMMIT;
