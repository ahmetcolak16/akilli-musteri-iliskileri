# Akıllı Müşteri İlişkileri — PostgreSQL Veritabanı Şeması ve Doğrulama

**Sorumlu:** Talha Baloğlu (`feat/db-schema`)  
**İlgili Bölüm ve İsterler:** `BMT315_Gorev_Plani.md` §2–§3, `docs/data-dictionary.md`, FR-002..FR-007, FR-052, NFR-011, NFR-022, Dİ-001, Dİ-002, Dİ-004, Dİ-005

Bu klasör, sisteme yüklenen sentetik abone kayıtlarının saklandığı PostgreSQL `subscribers` tablosunun şemasını, en az yetki ilkesiyle yapılandırılmış `akilli_musteri_app` uygulama hesabını, `A001` örnek abone kaydını, olumsuz kısıt doğrulamalarını ve 18 + 1.000 satırlık sentetik CSV uyumluluk betiğini içerir.

---

## 1. Dosya Yapısı ve Çalıştırma Sırası

Temiz bir PostgreSQL veritabanında dosyalar aşağıdaki sırayla çalıştırılır:

| Sıra | Dosya | Çalıştıracak Hesap | Amaç |
|---:|---|---|---|
| 1 | `database/01_schema.sql` | Yönetici (`postgres`) | `subscribers` tablosunu, `(subscriber_id, snapshot_date)` benzersizlik kısıtını, tarih/sayaç/paket/pencere `CHECK` kısıtlarını ve dizinleri kurar. |
| 2 | `database/02_app_role.sql` | Yönetici (`postgres`) | Sınırlı yetkili `akilli_musteri_app` uygulama rolünü kurar; yalnızca gerekli DML (`SELECT`, `INSERT`, `UPDATE`, `DELETE`) ve sequence (`USAGE`, `SELECT`) izinlerini verir; `CREATE`/`DROP`/`TRUNCATE` engellerini doğrular. |
| 3 | `database/03_seed_a001.sql` | Uygulama (`akilli_musteri_app`) | Görev Planı §2–§3'teki `A001` (`Deniz Örnek`, `2026-12-07`) örnek kaydını ekler ve `SELECT` ile geri okur. |
| 4 | `database/04_verify_schema_and_negative_cases.sql` | Uygulama (`akilli_musteri_app`) | `A001` alanlarını doğrular; yinelenen kimlik-tarih, boş paket, `geciken ödeme > toplam ödeme`, gelecek başlangıç/son giriş tarihleri, sıfır girişte pozitif kullanım ve 4 pencere tutarsızlığı senaryosunu dener; önceki kayıtların korunduğunu doğrular. |
| 5 | `database/05_verify_csv_compatibility.sql` | Uygulama (`akilli_musteri_app`) | `data/examples/demo_subscribers_small.csv` (18 satır) ve `data/examples/subscribers_1000.csv` (1.000 satır) dosyalarını `BEGIN ... ROLLBACK` içinde `\copy` ile şemaya karşı test eder; mevcut kayıtları bozmadan tekrar çalıştırılabilir. |

---

## 2. Sınırlı Yetkili Uygulama Hesabı ve Parolasız / Güvenli Bağlantı (NFR-022)

- **Uygulama hesabı:** FastAPI arka ucu veritabanına **`postgres` yönetici (superuser) hesabı yerine** yalnızca veri okuma/yazma yetkisine sahip **`akilli_musteri_app`** rolüyle bağlanır. Bu rol `NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS` bayraklarıyla sınırlandırılmıştır; tablo oluşturamaz, silemez ve `TRUNCATE` çalıştıramaz.
- **Parola güvenliği:** Veritabanı parolaları **kesinlikle kaynak koda veya Git deposuna yazılmaz**. Yerel Windows 11 ortamında parola belirlemek ve güvenli bağlanmak için:
  1. `psql -U postgres` içinde etkileşimli olarak `\password akilli_musteri_app` komutuyla yerel parolanızı belirleyin (komut geçmişine düz metin parola düşmez).
  2. `%APPDATA%\postgresql\pgpass.conf` dosyasına `127.0.0.1:5432:akilli_musteri:akilli_musteri_app:PAROLANIZ` satırını ekleyin **veya** Git tarafından yok sayılan `backend/.env` dosyasında yerel `DATABASE_URL` değerini tanımlayın.

---

## 3. Temiz Veritabanında Kurulum ve Doğrulama (Windows 11 PowerShell)

PostgreSQL `bin` klasörü `PATH` içinde değilse `psql` yerine `& 'C:\Program Files\PostgreSQL\16\bin\psql.exe'` (veya kurulu sürüm yolunu) kullanın. Tüm komutlar **depo kök dizininden** (`akilli-musteri-iliskileri/`) çalıştırılır.

### Adım 1 — Veritabanını, şemayı ve sınırlı uygulama rolünü oluşturun (Yönetici `postgres` ile)

```powershell
psql -h 127.0.0.1 -p 5432 -U postgres -v ON_ERROR_STOP=1 `
  -c "CREATE DATABASE akilli_musteri WITH ENCODING 'UTF8' TEMPLATE template0;"

psql -h 127.0.0.1 -p 5432 -U postgres -d akilli_musteri -v ON_ERROR_STOP=1 `
  -f database\01_schema.sql `
  -f database\02_app_role.sql
```

### Adım 2 — `A001` kaydını, olumsuz kısıt testlerini ve CSV uyumluluk betiğini çalıştırın (`akilli_musteri_app` ile)

```powershell
psql -h 127.0.0.1 -p 5432 -U akilli_musteri_app -d akilli_musteri -v ON_ERROR_STOP=1 `
  -f database\03_seed_a001.sql `
  -f database\04_verify_schema_and_negative_cases.sql `
  -f database\05_verify_csv_compatibility.sql
```

*(CSV uyumluluk testini dilediğiniz zaman tek başına tekrar çalıştırmak için:)*

```powershell
psql -h 127.0.0.1 -p 5432 -U akilli_musteri_app -d akilli_musteri -v ON_ERROR_STOP=1 `
  -f database\05_verify_csv_compatibility.sql
```

---

## 4. FastAPI (`feat/csv-import`) Bütünleştirme ve Ortak Kabul Testi Notları

### `PostgresSubscriberRepository` için Bağlantı ve SQL Sözleşmesi

- **Veritabanı adresi (`backend/.env`):**
  ```env
  DATABASE_URL=postgresql://akilli_musteri_app@127.0.0.1:5432/akilli_musteri
  ```
  *(Yerel parola tanımlıysa ve `pgpass.conf` kullanılmıyorsa yalnızca Git'e girmeyen `backend/.env` içinde `postgresql://akilli_musteri_app:YEREL_PAROLA@127.0.0.1:5432/akilli_musteri` biçiminde yazılır.)*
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

Temiz test öncesi ve API/React yüklemesi sonrası PostgreSQL kayıt sayısını `akilli_musteri_app` hesabıyla doğrulamak için:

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
