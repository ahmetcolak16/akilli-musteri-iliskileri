-- ============================================================================
-- BMT-315 Akıllı Müşteri İlişkileri
-- Dosya: database/03_seed_a001.sql
-- Sorumlu: Talha Baloğlu (feat/db-schema)
-- Açıklama: Görev Planı §2 ve §3 Adım 3 kapsamındaki A001 örnek abone kaydını
--           ekler ve sorguyla geri okuyarak doğrular.
--           Sınırlı yetkili `akilli_musteri_app` hesabıyla çalıştırılabilir.
-- ============================================================================

SET client_encoding = 'UTF8';
SET TIME ZONE 'UTC';

INSERT INTO subscribers (
    subscriber_id,
    full_name,
    snapshot_date,
    last_login_at,
    logins_last_30d,
    logins_prev_30d,
    usage_minutes_last_30d,
    subscription_started_at,
    payments_due_last_90d,
    late_payments_last_90d,
    latest_support_message,
    subscription_plan
)
VALUES (
    'A001',
    'Deniz Örnek',
    DATE '2026-12-07',
    TIMESTAMPTZ '2026-12-03T15:00:00Z',
    4,
    12,
    95,
    DATE '2026-03-10',
    3,
    1,
    NULL,
    'Premium'
)
ON CONFLICT (subscriber_id, snapshot_date) DO NOTHING;

-- Doğrulama sorgusu (§3 Adım 3):
-- Paket = 'Premium', logins_last_30d = 4, late_payments_last_90d = 1, latest_support_message = NULL
SELECT
    subscriber_id,
    full_name,
    snapshot_date,
    last_login_at,
    logins_last_30d,
    logins_prev_30d,
    usage_minutes_last_30d,
    subscription_started_at,
    payments_due_last_90d,
    late_payments_last_90d,
    latest_support_message,
    (latest_support_message IS NULL) AS support_message_is_null,
    subscription_plan
FROM subscribers
WHERE subscriber_id = 'A001'
  AND snapshot_date = DATE '2026-12-07';
