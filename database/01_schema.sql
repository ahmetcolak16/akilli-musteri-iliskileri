-- ============================================================================
-- BMT-315 Akıllı Müşteri İlişkileri
-- Dosya: database/01_schema.sql
-- Sorumlu: Talha Baloğlu (feat/db-schema)
-- Açıklama: Görev Planı §2 ve §3 ile Veri Sözlüğü kurallarına uygun
--           PostgreSQL abone anlık görüntü (subscribers) tablosu ve kısıtları.
-- ============================================================================

SET client_encoding = 'UTF8';

CREATE TABLE IF NOT EXISTS subscribers (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    subscriber_id TEXT NOT NULL,
    full_name TEXT NOT NULL,
    snapshot_date DATE NOT NULL,
    last_login_at TIMESTAMPTZ,
    logins_last_30d INTEGER NOT NULL,
    logins_prev_30d INTEGER NOT NULL,
    usage_minutes_last_30d INTEGER NOT NULL,
    subscription_started_at DATE NOT NULL,
    payments_due_last_90d INTEGER NOT NULL,
    late_payments_last_90d INTEGER NOT NULL,
    latest_support_message TEXT,
    subscription_plan TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    -- Aynı abonenin aynı kayıt tarihi (snapshot_date) için tek kaydı olabilir (§2).
    CONSTRAINT uq_subscribers_subscriber_snapshot
        UNIQUE (subscriber_id, snapshot_date),

    -- Zorunlu metin alanları boş veya yalnızca boşluk olamaz (§2).
    CONSTRAINT chk_subscribers_subscriber_id_nonempty
        CHECK (btrim(subscriber_id) <> ''),

    CONSTRAINT chk_subscribers_full_name_nonempty
        CHECK (btrim(full_name) <> ''),

    CONSTRAINT chk_subscribers_subscription_plan
        CHECK (
            btrim(subscription_plan) <> ''
            AND subscription_plan IN ('Basic', 'Standard', 'Premium')
        ),

    -- Abonelik başlangıç tarihi kayıt tarihinden sonra olamaz (§2).
    CONSTRAINT chk_subscribers_started_not_after_snapshot
        CHECK (subscription_started_at <= snapshot_date),

    -- Son girişin UTC tarihi kayıt tarihinden sonra olamaz (§2).
    CONSTRAINT chk_subscribers_last_login_not_after_snapshot
        CHECK (
            last_login_at IS NULL
            OR (last_login_at AT TIME ZONE 'UTC')::date <= snapshot_date
        ),

    -- Tüm sayaçlar sıfır veya pozitif tam sayı olmalıdır (§2).
    CONSTRAINT chk_subscribers_non_negative_counts
        CHECK (
            logins_last_30d >= 0
            AND logins_prev_30d >= 0
            AND usage_minutes_last_30d >= 0
            AND payments_due_last_90d >= 0
            AND late_payments_last_90d >= 0
        ),

    -- Geciken ödeme sayısı toplam ödeme yükümlülüğü sayısını aşamaz (§2).
    CONSTRAINT chk_subscribers_late_payments_range
        CHECK (late_payments_last_90d <= payments_due_last_90d),

    -- Son 30 günde giriş yoksa kullanım süresi de sıfır olmalıdır (Veri Sözlüğü §2).
    CONSTRAINT chk_subscribers_zero_logins_zero_usage
        CHECK (logins_last_30d <> 0 OR usage_minutes_last_30d = 0),

    -- Son giriş tarihi biliniyorsa (ve snapshot_date sonrasına düşmüyorsa)
    -- 30 günlük giriş sayaçlarıyla tutarlı olmalıdır (Veri Sözlüğü §2).
    CONSTRAINT chk_subscribers_last_login_window_consistency
        CHECK (
            last_login_at IS NULL
            OR (last_login_at AT TIME ZONE 'UTC')::date > snapshot_date
            OR (
                (
                    logins_last_30d > 0
                    AND (snapshot_date - (last_login_at AT TIME ZONE 'UTC')::date) BETWEEN 0 AND 29
                )
                OR (
                    logins_last_30d = 0
                    AND logins_prev_30d > 0
                    AND (snapshot_date - (last_login_at AT TIME ZONE 'UTC')::date) BETWEEN 30 AND 59
                )
                OR (
                    logins_last_30d = 0
                    AND logins_prev_30d = 0
                    AND (snapshot_date - (last_login_at AT TIME ZONE 'UTC')::date) >= 60
                )
            )
        )
);

CREATE INDEX IF NOT EXISTS idx_subscribers_snapshot_date
    ON subscribers (snapshot_date DESC);

CREATE INDEX IF NOT EXISTS idx_subscribers_subscription_plan
    ON subscribers (subscription_plan);

CREATE INDEX IF NOT EXISTS idx_subscribers_last_login_at
    ON subscribers (last_login_at DESC);

COMMENT ON TABLE subscribers IS
    'Kayıt tarihinde aktif ücretli olan abonelerin anlık görüntü (snapshot) kayıtları (Görev Planı §2-§3).';
COMMENT ON COLUMN subscribers.subscriber_id IS
    'Sentetik abone kimliği; snapshot_date ile birlikte benzersizdir.';
COMMENT ON COLUMN subscribers.last_login_at IS
    'Biliniyorsa saat dilimli son giriş zamanı (NULL olabilir).';
COMMENT ON COLUMN subscribers.latest_support_message IS
    'Varsa son sentetik Türkçe destek mesajı (NULL olabilir).';
