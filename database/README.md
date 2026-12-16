# Akıllı Müşteri İlişkileri — PostgreSQL Veritabanı Şeması, Sürümlü Migrationlar ve Doğrulama

**Sorumlu:** Talha Baloğlu (`feat/db-schema`)  
**İlgili Belgeler:** `BMT315_Gorev_Plani.md`, `docs/data-dictionary.md`, `docs/database-er-and-dictionary.md`, `docs/test-records/db_schema_test_records.md`

Bu klasör; temel abone şemasını (`01_schema.sql`), en az yetki ilkesiyle yapılandırılmış `akilli_musteri_app` uygulama rolünü (`02_app_role.sql`), mevcut verileri kaybetmeden uygulanan sürümlendirilmiş SQL migration dosyalarını (`database/migrations/V001..V004`), doğrulama testlerini (`03`–`06`) ve izole test/yedekleme çalıştırıcısını (`run_isolated_tests.ps1`) içerir.

---

## 1. Dosya Yapısı ve Çalıştırma Sırası

| Sıra | Dosya | Çalıştıracak Hesap | Amaç |
|---:|---|---|---|
| 1 | `database/01_schema.sql` | Yönetici (`postgres`) | Temel `subscribers` tablosunu, `(subscriber_id, snapshot_date)` benzersizlik kısıtını ve tarih/sayaç/pencere `CHECK` kısıtlarını kurar. |
| 2 | `database/02_app_role.sql` | Yönetici (`postgres`) | Sınırlı `akilli_musteri_app` rolünü kurar; `ALTER DEFAULT PRIVILEGES` sızıntısını kapatır (`SELECT` dışındaki otomatik yetkileri kaldırır); `SELECT/INSERT/UPDATE/DELETE` ve DDL engellerini doğrular (`TC-DB-15`). |
| 3 | `database/migrations/V001__users_and_system_settings.sql` | Yönetici (`postgres`) | `schema_migrations`, `user_accounts` (`Sistem Yöneticisi`, `Müşteri İlişkileri Yetkilisi`) ve `system_settings` (`per_analysis` / `global_pool` bütçe modu, oturum zaman aşımı 5–120 dk) tablolarını ekler. |
| 4 | `database/migrations/V002__analysis_runs_and_results.sql` | Yönetici (`postgres`) | `analysis_runs` ve `NULL` vs `0` kısıt korumalı `analysis_results` tablolarını ekler. |
| 5 | `database/migrations/V003__interventions_decisions_and_outcomes.sql` | Yönetici (`postgres`) | `intervention_candidates` (`no_intervention` dâhil), `intervention_recommendations`, `intervention_decisions`, `intervention_outcomes` tablolarını ve `FOR UPDATE` satır kilitli bütçe/kapasite/karar geçmişi tetikleyicilerini ekler. |
| 6 | `database/migrations/V004__experiment_runs_and_results.sql` | Yönetici (`postgres`) | TEYDEB Ar-Ge algoritma karşılaştırmaları için salt-eklenir (`append-only`) `experiment_runs` ve `experiment_results` tablolarını ekler. |
| 7 | `database/03_seed_a001.sql` | Uygulama (`akilli_musteri_app`) | `A001` (`Deniz Örnek`, `2026-12-07`) örnek abone kaydını ekler ve sorgular (`TC-DB-01`). |
| 8 | `database/04_verify_schema_and_negative_cases.sql` | Uygulama (`akilli_musteri_app`) | Olumsuz abone kısıt testlerini (`TC-DB-01..13`) ve `0, 29, 30, 59, 60` günlük geçerli sınır değerlerini (`TC-DB-16`) doğrular. |
| 9 | `database/05_verify_csv_compatibility.sql` | Uygulama (`akilli_musteri_app`) | `DELETE FROM subscribers` kullanmadan izole ortamda 18 ve 1.000 satırlık sentetik CSV dosyalarının şema uyumunu doğrular (`TC-DB-14`). |
| 10 | `database/06_verify_workflow_and_constraints.sql` | Uygulama (`akilli_musteri_app`) | Analiz, çok seçenekli müdahale, bütçe/kapasite aşımı, çift onay engeli, karar geri alma, `NULL` vs `0` hata bütünlüğü ve Ar-Ge deney izolasyonu testlerini çalıştırır (`TC-DB-17..26`). |
| 11 | `database/run_isolated_tests.ps1` | PowerShell (`postgres` + `akilli_musteri_app`) | İzole `akilli_musteri_test` veritabanında tüm kurulum ve testleri (`TC-DB-01..26`) + `pg_dump` yedekleme ve `psql` geri yükleme testini (`TC-DB-27`) tek komutla çalıştırır. |

---

## 2. Kurulum ve Mevcut Veritabanını Veri Kaybı Olmadan Güncelleme

Tüm komutlar **depo kök dizininden** (`akilli-musteri-iliskileri/`) çalıştırılır. (`psql` `PATH` içinde değilse `& "C:\Program Files\PostgreSQL\16\bin\psql.exe"` kullanın.)

### A) Sıfırdan Temiz Kurulum

```powershell
psql -h 127.0.0.1 -p 5432 -U postgres -v ON_ERROR_STOP=1 `
  -c "CREATE DATABASE akilli_musteri WITH ENCODING 'UTF8' TEMPLATE template0;"

psql -h 127.0.0.1 -p 5432 -U postgres -d akilli_musteri -v ON_ERROR_STOP=1 `
  -f database\01_schema.sql `
  -f database\02_app_role.sql `
  -f database\migrations\V001__users_and_system_settings.sql `
  -f database\migrations\V002__analysis_runs_and_results.sql `
  -f database\migrations\V003__interventions_decisions_and_outcomes.sql `
  -f database\migrations\V004__experiment_runs_and_results.sql
```

### B) Mevcut `akilli_musteri` Veritabanına Veri Kaybetmeden Migration Uygulama

`01_schema.sql` ile kurulmuş mevcut `subscribers` verilerine hiç dokunmadan yeni tabloları ve sıkılaştırılmış rol izinlerini eklemek için:

```powershell
psql -h 127.0.0.1 -p 5432 -U postgres -d akilli_musteri -v ON_ERROR_STOP=1 `
  -f database\02_app_role.sql `
  -f database\migrations\V001__users_and_system_settings.sql `
  -f database\migrations\V002__analysis_runs_and_results.sql `
  -f database\migrations\V003__interventions_decisions_and_outcomes.sql `
  -f database\migrations\V004__experiment_runs_and_results.sql

psql -h 127.0.0.1 -p 5432 -U akilli_musteri_app -d akilli_musteri -v ON_ERROR_STOP=1 `
  -c "SELECT version, description, applied_at FROM public.schema_migrations ORDER BY version;"
```

### C) İzole Test Ortamında Tüm Testleri (`TC-DB-01`..`TC-DB-27`) Çalıştırma

Canlı `akilli_musteri` veritabanındaki kayıtlara dokunmadan izole `akilli_musteri_test` ortamında tüm kısıt, CSV uyumu, iş akışı ve yedekleme/geri yükleme testlerini doğrulamak için:

```powershell
powershell -ExecutionPolicy Bypass -File database\run_isolated_tests.ps1
```

---

## 3. Veritabanı Yedekleme ve Geri Yükleme

```powershell
# UTF-8 SQL yedeği alma:
pg_dump -h 127.0.0.1 -p 5432 -U postgres --format=plain --no-owner --encoding=UTF8 `
  -f akilli_musteri_backup.sql akilli_musteri

# Yedeği yeni/hedef veritabanına geri yükleme:
psql -h 127.0.0.1 -p 5432 -U postgres -v ON_ERROR_STOP=1 `
  -c "CREATE DATABASE akilli_musteri_restored WITH ENCODING 'UTF8' TEMPLATE template0;"
psql -h 127.0.0.1 -p 5432 -U postgres -d akilli_musteri_restored -v ON_ERROR_STOP=1 `
  -f akilli_musteri_backup.sql
```

---

## 4. FastAPI (`feat/csv-import`) ve ML (`feat/ml-analysis`) Bütünleştirme Sözleşmesi

- **Bağlantı (`backend/.env`, Git'e eklenmez — NFR-022):**
  ```env
  DATABASE_URL=postgresql://akilli_musteri_app@127.0.0.1:5432/akilli_musteri
  ```
- **Atomik CSV Yükleme (hatalı yüklemede yarım kayıt kalmaması):**
  - Şema/başlık hatası (`422 missing_required_columns`) tespit edildiğinde veritabanı işlemi hiç başlatılmaz (`0` kayıt).
  - Satır doğrulamalı yüklemede (`9 geçerli + 1 hatalı satır`) yalnızca uygulama doğrulamasından geçen geçerli satırlar **tek bir veritabanı transaction bloğu** (`with conn.transaction():`) içinde `INSERT INTO subscribers ... ON CONFLICT (subscriber_id, snapshot_date) DO NOTHING RETURNING id, subscriber_id, snapshot_date` ile yazılır; beklenmeyen veritabanı hatasında tüm blok `ROLLBACK` edilerek yarım kayıt bırakılmaz.
- **Analiz ve Öneri Kaydı Sırası (Tek Transaction İçinde):**
  1. `INSERT INTO analysis_runs (...) VALUES (...) RETURNING id;`
  2. Her abone için `INSERT INTO analysis_results (...)` — hata veren veya verisi olmayan bileşenlerde (`churn_status = 'failed'`, `payment_regularity_status = 'Veri yok'`, `support_analysis_status IN ('Destek mesajı yok', 'Destek mesajı sınıflandırılamadı')`) ilgili puan sütunlarına **`0` değil `None` (`NULL`)** gönderilir.
  3. Her abone için uygun alternatifler (`offer_code = 'no_intervention'` dâhil) `INSERT INTO intervention_candidates (...) RETURNING id, offer_code` ile kaydedilir.
  4. Optimizasyonun seçtiği alternatif `INSERT INTO intervention_recommendations (...)` ile eklendiğinde veritabanı tetikleyicisi eski güncel öneriyi otomatik `is_current = FALSE` yapar ve bütçe/destek kapasitesi rezervasyonunu `FOR UPDATE` kilidiyle günceller.
- **Güncel Müdahale Önerilerini Sorgulama:**
  ```sql
  SELECT
      r.id AS recommendation_id,
      r.analysis_run_id,
      s.subscriber_id,
      s.full_name,
      s.subscription_plan,
      ar.churn_probability,
      ar.risk_level,
      ar.combined_loyalty_score,
      ar.support_message_category,
      ar.cancellation_intent,
      c.offer_code,
      c.offer_type,
      r.allocated_budget_try,
      r.allocated_support_slots,
      r.expected_net_benefit_try,
      r.selection_rationale,
      r.constraint_affected,
      r.resource_status,
      COALESCE(d.decision_label, 'Beklemede') AS decision_status,
      o.outcome_status
  FROM public.intervention_recommendations r
  JOIN public.subscribers s ON s.id = r.subscriber_record_id
  JOIN public.analysis_results ar
    ON ar.analysis_run_id = r.analysis_run_id
   AND ar.subscriber_record_id = r.subscriber_record_id
  JOIN public.intervention_candidates c ON c.id = r.selected_candidate_id
  LEFT JOIN public.intervention_decisions d
    ON d.recommendation_id = r.id AND d.is_revoked = FALSE
  LEFT JOIN public.intervention_outcomes o
    ON o.recommendation_id = r.id
  WHERE r.is_current = TRUE
  ORDER BY r.expected_net_benefit_try DESC, s.subscriber_id;
  ```
- **Kalıcı Onay / Ret ve Karar Geri Alma:**
  - Onay/ret: `INSERT INTO public.intervention_decisions (recommendation_id, decided_by_user_id, decision, decision_reason) VALUES (%(rec_id)s, %(user_id)s, %(decision)s, %(reason)s) RETURNING id, decided_at;`
  - Geri alma (satır silinmeden): `UPDATE public.intervention_decisions SET is_revoked = TRUE, revoked_at = CURRENT_TIMESTAMP, revoked_by_user_id = %(user_id)s, revocation_reason = %(reason)s WHERE id = %(decision_id)s;`
