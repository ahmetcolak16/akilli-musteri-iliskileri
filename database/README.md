# Akıllı Müşteri İlişkileri — PostgreSQL Veritabanı Şeması ve Doğrulama

**Sorumlu:** Talha Baloğlu (`feat/db-schema`)  
**İlgili Bölüm ve İsterler:** `BMT315_Gorev_Plani.md` §2–§3, `docs/data-dictionary.md`, FR-002..FR-007, FR-052, NFR-022, Dİ-001, Dİ-005

Bu klasör, sisteme yüklenen sentetik abone kayıtlarının saklandığı PostgreSQL `subscribers` tablosunun şemasını, `A001` örnek abone kaydını ve hem olumlu hem olumsuz doğrulama sorgularını içerir.

---

## 1. Dosya Yapısı ve Çalıştırma Sırası

Temiz bir PostgreSQL veritabanında dosyalar aşağıdaki sırayla çalıştırılır:

| Sıra | Dosya | Amaç |
|---:|---|---|
| 1 | `database/01_schema.sql` | `subscribers` tablosunu, `(subscriber_id, snapshot_date)` benzersizlik kısıtını, tarih/sayaç/paket `CHECK` kısıtlarını ve dizinleri oluşturur. |
| 2 | `database/02_seed_a001.sql` | Görev Planı §2–§3'teki `A001` (`Deniz Örnek`, `2026-12-07`) örnek kaydını ekler ve `SELECT` ile geri okur. |
| 3 | `database/03_verify_schema_and_negative_cases.sql` | `A001` alanlarını doğrular; yinelenen kimlik-tarih, boş paket ve `geciken ödeme > toplam ödeme` dâhil olumsuz senaryoları çalıştırır ve her hatadan sonra önceki kayıtların korunduğunu kanıtlar. |

---

## 2. Parolasız / Güvenli Yerel Bağlantı (NFR-022)

Veritabanı parolaları **kesinlikle kaynak koda veya Git deposuna yazılmaz**. Yerel Windows 11 ortamında üç güvenli yöntemden biri kullanılır:

1. **`pgpass.conf` (Önerilen):** `%APPDATA%\postgresql\pgpass.conf` dosyasına `127.0.0.1:5432:*:postgres:PAROLANIZ` satırını ekleyin.
2. **Geçici PowerShell oturum değişkeni:** Yalnızca açık terminal penceresi için `$env:PGPASSWORD = "..."` tanımlayın (dosyaya kaydetmeyin).
3. **FastAPI arka ucu için `backend/.env`:** Git tarafından yok sayılan `backend/.env` dosyasında `DATABASE_URL=postgresql://postgres@127.0.0.1:5432/akilli_musteri` tanımlayın.

---

## 3. Temiz Veritabanında Kurulum ve Doğrulama (Windows 11 PowerShell)

PostgreSQL `bin` klasörü `PATH` içinde değilse `psql` yerine `& 'C:\Program Files\PostgreSQL\16\bin\psql.exe'` (veya kurulu sürüm yolunu) kullanın.

### Adım 1 — Boş test veritabanını oluşturun

```powershell
psql -h 127.0.0.1 -p 5432 -U postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE akilli_musteri WITH ENCODING 'UTF8' TEMPLATE template0;"
```

### Adım 2 — Şemayı, `A001` kaydını ve doğrulama testlerini sırayla çalıştırın

Depo kök dizininden (`akilli-musteri-iliskileri/`):

```powershell
psql -h 127.0.0.1 -p 5432 -U postgres -d akilli_musteri -v ON_ERROR_STOP=1 `
  -f database\01_schema.sql `
  -f database\02_seed_a001.sql `
  -f database\03_verify_schema_and_negative_cases.sql
```

### Beklenen Çıktı Özeti

- `02_seed_a001.sql` sonrasında `A001` sorgulandığında:
  - `subscription_plan` = `Premium`
  - `logins_last_30d` = `4`
  - `late_payments_last_90d` = `1`
  - `latest_support_message` = `NULL` (`support_message_is_null = t`)
- `03_verify_schema_and_negative_cases.sql` sonrasında tüm `[GEÇTİ] TC-DB-01 .. TC-DB-07` bildirimleri üretilir ve `total_records_after_negative_tests = 1` olarak kalır.

---

## 4. Tekil Olumsuz Sorguları Etkileşimli Deneme (İsteğe Bağlı)

`03_verify_schema_and_negative_cases.sql` dosyası hem `psql` hem `pgAdmin 4 Query Tool` içinde kesintisiz çalışması için olumsuz denemeleri `DO $$ ... $$` bloğu içinde doğrular. Ham PostgreSQL hata mesajlarını tek tek görmek isterseniz aşağıdaki sorguları doğrudan çalıştırabilirsiniz:

```sql
-- 1) Yinelenen (subscriber_id, snapshot_date) -> ERROR: duplicate key value violates unique constraint "uq_subscribers_subscriber_snapshot"
INSERT INTO subscribers (subscriber_id, full_name, snapshot_date, last_login_at, logins_last_30d, logins_prev_30d, usage_minutes_last_30d, subscription_started_at, payments_due_last_90d, late_payments_last_90d, latest_support_message, subscription_plan)
VALUES ('A001', 'İkinci Ekleme', DATE '2026-12-07', NULL, 1, 1, 10, DATE '2026-03-10', 3, 0, NULL, 'Basic');

-- 2) Boş subscription_plan -> ERROR: new row for relation "subscribers" violates check constraint "chk_subscribers_subscription_plan"
INSERT INTO subscribers (subscriber_id, full_name, snapshot_date, last_login_at, logins_last_30d, logins_prev_30d, usage_minutes_last_30d, subscription_started_at, payments_due_last_90d, late_payments_last_90d, latest_support_message, subscription_plan)
VALUES ('A002', 'Boş Paket', DATE '2026-12-07', NULL, 0, 0, 0, DATE '2026-03-10', 3, 0, NULL, '');

-- 3) Geciken ödeme > toplam ödeme -> ERROR: new row for relation "subscribers" violates check constraint "chk_subscribers_late_payments_range"
INSERT INTO subscribers (subscriber_id, full_name, snapshot_date, last_login_at, logins_last_30d, logins_prev_30d, usage_minutes_last_30d, subscription_started_at, payments_due_last_90d, late_payments_last_90d, latest_support_message, subscription_plan)
VALUES ('A003', 'Hatalı Ödeme', DATE '2026-12-07', NULL, 0, 0, 0, DATE '2026-03-10', 3, 4, NULL, 'Standard');

-- Her hatadan sonra A001 kaydının korunduğunu kontrol edin:
SELECT COUNT(*) AS kayit_sayisi FROM subscribers;
```

---

## 5. FastAPI (`feat/csv-import`) Bütünleştirme ve Ortak Kabul Testi Notları

### `PostgresSubscriberRepository` için SQL Sözleşmesi

- **Veritabanı adresi (`backend/.env`):** `DATABASE_URL=postgresql://postgres@127.0.0.1:5432/akilli_musteri`
- **Tablo adı:** `subscribers`
- **Parametreli ekleme ve yinelenen kayıt tespiti (`save_many`):**
  Tek bir veritabanı işlemi (transaction) içinde aşağıdaki parametreli sorgu kullanıldığında mevcut `(subscriber_id, snapshot_date)` kayıtları korunur; yalnızca yeni eklenen anahtarlar `RETURNING` ile döner, dönmeyen satırlar `conflicts` listesine ayrılır:

```sql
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
    %(subscriber_id)s,
    %(full_name)s,
    %(snapshot_date)s,
    %(last_login_at)s,
    %(logins_last_30d)s,
    %(logins_prev_30d)s,
    %(usage_minutes_last_30d)s,
    %(subscription_started_at)s,
    %(payments_due_last_90d)s,
    %(late_payments_last_90d)s,
    %(latest_support_message)s,
    %(subscription_plan)s
)
ON CONFLICT (subscriber_id, snapshot_date) DO NOTHING
RETURNING subscriber_id, snapshot_date;
```

### Ortak Kabul Testi (`mixed_9_valid_1_invalid.csv` — 9 Geçerli + 1 Hatalı Satır) Kontrol Sorguları

Temiz test öncesi ve API/React yüklemesi sonrası PostgreSQL kayıt sayısını doğrulamak için:

```sql
-- Test öncesi MIX-* kayıtlarını temizlemek gerekirse:
DELETE FROM subscribers WHERE subscriber_id LIKE 'MIX-%';

-- Yükleme öncesi ve sonrası toplam kayıt farkını kontrol et (beklenen artış: +9):
SELECT COUNT(*) AS toplam_kayit FROM subscribers;

-- MIX-* kayıtlarını listele (MIX-001..MIX-005 ve MIX-007..MIX-010 görünmeli; hatalı 7. satırdaki MIX-006 bulunmamalı):
SELECT subscriber_id, full_name, snapshot_date, payments_due_last_90d, late_payments_last_90d, subscription_plan
FROM subscribers
WHERE subscriber_id LIKE 'MIX-%'
ORDER BY subscriber_id;
```
