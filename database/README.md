# Akıllı Müşteri İlişkileri — PostgreSQL Veritabanı Şeması, Sürümlü Migrationlar ve Doğrulama

**Sorumlu:** Talha Baloğlu (`feat/db-schema`)  
**İlgili Belgeler:** `BMT315_Gorev_Plani.md`, `docs/data-dictionary.md`, `docs/database-er-and-dictionary.md`, `docs/test-records/db_schema_test_records.md`

Bu klasör; temel abone şemasını (`01_schema.sql`), en az yetki ilkesiyle yapılandırılmış `akilli_musteri_app` uygulama rolünü (`02_app_role.sql`), uygulanmış geçmişi bozmadan artımlı olarak uygulanan sürümlendirilmiş SQL migration dosyalarını (`database/migrations/V001..V005`), doğrulama testlerini (`03`–`07`) ve güvenli izole test/yedekleme çalıştırıcısını (`run_isolated_tests.ps1`) içerir.

---

## 1. Dosya Yapısı ve Çalıştırma Sırası

| Sıra | Dosya | Çalıştıracak Hesap | Amaç |
|---:|---|---|---|
| 1 | `database/01_schema.sql` | Yönetici (`postgres`) | Temel `subscribers` tablosunu, `(subscriber_id, snapshot_date)` benzersizlik kısıtını ve tarih/sayaç/pencere `CHECK` kısıtlarını kurar. |
| 2 | `database/02_app_role.sql` | Yönetici (`postgres`) | Sınırlı `akilli_musteri_app` rolünü kurar; `ALTER DEFAULT PRIVILEGES` sızıntısını kapatır; `SELECT/INSERT/UPDATE/DELETE` ve DDL engellerini doğrular (`TC-DB-15`). |
| 3 | `database/migrations/V001__users_and_system_settings.sql` | Yönetici (`postgres`) | `schema_migrations`, `user_accounts` (`Sistem Yöneticisi`, `Müşteri İlişkileri Yetkilisi`) ve `system_settings` (`per_analysis` / `global_pool` bütçe modu, oturum zaman aşımı 5–120 dk) tablolarını ekler. |
| 4 | `database/migrations/V002__analysis_runs_and_results.sql` | Yönetici (`postgres`) | Kanonik algoritma kısıtlı `analysis_runs` ve `NULL` vs `0` kısıt korumalı `analysis_results` tablolarını ekler. |
| 5 | `database/migrations/V003__interventions_decisions_and_outcomes.sql` | Yönetici (`postgres`) | `intervention_candidates`, mantıksal `subscriber_id` tekilliğine sahip `intervention_recommendations`, `intervention_decisions`, `intervention_outcomes` ve aktif istatistik görünümlerini kurar. |
| 6 | `database/migrations/V004__experiment_runs_and_results.sql` | Yönetici (`postgres`) | Alp’in kanonik algoritma isimleriyle (`legacy_risk_rule`, `risk_priority_multi_offer`, `value_cost_greedy`, `nominal_milp`, `robust_bertsimas_sim`, `cvar_utility`) uyumlu, salt-eklenir `experiment_runs` ve `experiment_results` tablolarını ekler. |
| 7 | `database/migrations/V005__shared_contract_alignment.sql` | Yönetici (`postgres`) | **Ortak Sözleşme v1.2 (`T1`–`T6`):** Açık NLP `IS NOT NULL` ve `NaN` engelleri (`T1`), `analysis_run_subscribers` yükleme-analiz kapsam bağlantısı (`T2`), idempotent ilk inceleme kaydı (`T3`), tek katmanlı kaynak rezervasyonu (`T4`), kesin (terminal) karar ve `no_intervention` karar/takip engeli (`T5`) ile tek takip / `resolved_at` / istatistik kurallarını (`T6`) uygular. |
| 8 | `database/03_seed_a001.sql` | Uygulama (`akilli_musteri_app`) | `A001` (`Deniz Örnek`, `2026-12-07`) örnek abone kaydını ekler ve sorgular (`TC-DB-01`). |
| 9 | `database/04_verify_schema_and_negative_cases.sql` | Uygulama (`akilli_musteri_app`) | Olumsuz abone kısıt testlerini (`TC-DB-01..13`) ve `0, 29, 30, 59, 60` günlük geçerli sınır değerlerini (`TC-DB-16`) doğrular. |
| 10 | `database/05_verify_csv_compatibility.sql` | Uygulama (`akilli_musteri_app`) | `DELETE FROM subscribers` kullanmadan izole ortamda 18 ve 1.000 satırlık sentetik CSV dosyalarının şema uyumunu doğrular (`TC-DB-14`). |
| 11 | `database/06_verify_workflow_and_constraints.sql` | Uygulama (`akilli_musteri_app`) | `TC-DB-17..26`, `TC-DB-29..31` ve yeni Ortak Sözleşme v1.2 doğrulamalarını (`TC-DB-33` [`T1`], `TC-DB-34` [`T2`], `TC-DB-35` [`T3`], `TC-DB-36` [`T4`], `TC-DB-37` [`T5`/`T6`]) çalıştırır. |
| 12 | `database/07_verify_concurrency.ps1` | PowerShell (`2 x akilli_musteri_app`) | İki ayrı eşzamanlı PostgreSQL bağlantısıyla (`pg_backend_pid()`) `100 TL` bütçede `2 x 80 TL` rezervasyon (`32a`), `1` slotta `2 x 1` slot rezervasyon (`32b`), ücretli teklifte çift onay (`32c`) ve `0 TL / 0 hak` kaynaksız rehberde çift karar (`32d`) yarış korumalarını doğrular. |
| 13 | `database/run_isolated_tests.ps1` | PowerShell (`postgres` + `akilli_musteri_app`) | Önceden var olan hiçbir veritabanına dokunmadan benzersiz isimli (`akilli_musteri_isotest_<UTC>_<token>`) izole veritabanları oluşturur; `TC-DB-01..37` testlerinin tamamını ve 14 tablo/görünüm `pg_dump` yedekten geri yükleme testini çalıştırır (`TC-DB-27`, `TC-DB-28`). |

---

## 2. Kurulum, Mevcut Veritabanını Güncelleme ve Güvenli İzole Test Çalıştırma

Tüm komutlar **depo kök dizininden** (`akilli-musteri-iliskileri/`) çalıştırılır.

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
  -f database\migrations\V004__experiment_runs_and_results.sql `
  -f database\migrations\V005__shared_contract_alignment.sql
```

### B) Mevcut `akilli_musteri` Veritabanına Veri Kaybetmeden `V005` Uygulama

`V001`–`V004` kurulu bir veritabanında mevcut abone ve geçmiş kayıtlarını silmeden yalnızca yeni ortak sözleşme migration dosyasını uygulamak için:

```powershell
psql -h 127.0.0.1 -p 5432 -U postgres -d akilli_musteri -v ON_ERROR_STOP=1 `
  -f database\migrations\V005__shared_contract_alignment.sql
```

### C) Güvenli İzole Ortamda Tüm Testleri (`TC-DB-01`..`TC-DB-37`) Tek Komutla Çalıştırma

```powershell
powershell -ExecutionPolicy Bypass -File database\run_isolated_tests.ps1
```

---

## 3. Veritabanı Yedekleme ve Geri Yükleme

```powershell
pg_dump -h 127.0.0.1 -p 5432 -U postgres --format=plain --no-owner --encoding=UTF8 `
  -f akilli_musteri_backup.sql akilli_musteri

psql -h 127.0.0.1 -p 5432 -U postgres -v ON_ERROR_STOP=1 `
  -c "CREATE DATABASE akilli_musteri_restored WITH ENCODING 'UTF8' TEMPLATE template0;"
psql -h 127.0.0.1 -p 5432 -U postgres -d akilli_musteri_restored -v ON_ERROR_STOP=1 `
  -f akilli_musteri_backup.sql
```

---

## 4. FastAPI (`feat/csv-import`), ML (`feat/ml-analysis`) ve React (`feat/system-management`) Ortak Sözleşme v1.2 Kılavuzu

- **Bağlantı (`backend/.env`, Git'e eklenmez — NFR-022):**
  ```env
  DATABASE_URL=postgresql://akilli_musteri_app@127.0.0.1:5432/akilli_musteri
  ```
- **1. CSV Yüklemesinde Yalnız Kabul Edilen Kayıtları Analizle İlişkilendirme (`T2` + `B1` + `B2`):**
  Satır bazlı `SAVEPOINT` ile geçerli satırları `subscribers` tablosuna ekleyin; `imported_count > 0` ise aynı transaction içinde `analysis_runs` (`status = 'pending'`) ve kabul edilen her satır için `analysis_run_subscribers (analysis_run_id, subscriber_record_id, source_row)` kayıtlarını oluşturun. `imported_count = 0` ise `analysis_runs` kaydı açmayın (`analysis_id = NULL`). Analiz motoru yalnızca bu kapsamı okur:
  ```sql
  SELECT s.*
  FROM public.analysis_run_subscribers ars
  JOIN public.subscribers s ON s.id = ars.subscriber_record_id
  WHERE ars.analysis_run_id = :analysis_run_id
  ORDER BY ars.source_row, ars.subscriber_record_id;
  ```
- **2. Tek Katmanlı Kaynak Yönetimi (`T4` + `B4` + `B7`):**
  `analysis_runs` oluştururken `reserved_*` ve `consumed_*` alanlarını `0` bırakın ve uygulama kodundan doğrudan güncellemeyin (`pg_trigger_depth() = 1` engeller). `intervention_recommendations` satırı eklendiğinde SQL tetikleyicisi `allocated_budget_try` / `allocated_support_slots` değerini otomatik rezerve eder (`remaining_*` düşer); `intervention_decisions` satırı eklendiğinde onayda ikinci kesinti yapmadan `reserved -> consumed` aktarır, rette rezervasyonu iade eder.
- **3. Abone Detay İncelemesi (`PUT /api/subscribers/{analysis_result_id}/review` — `T3` + `B5`):**
  ```sql
  UPDATE public.analysis_results
     SET reviewed_at = COALESCE(reviewed_at, CURRENT_TIMESTAMP),
         reviewed_by_user_id = COALESCE(reviewed_by_user_id, :current_user_id)
   WHERE id = :analysis_result_id
  RETURNING id AS analysis_result_id, review_status, reviewed_at, reviewed_by_user_id;
  ```
  Tekrar `PUT` çağrılarında veritabanı tetikleyicisi ilk `reviewed_at` ve `reviewed_by_user_id` değerlerini otomatik korur; teklifsiz sonuçlar da aynı sorguyla incelenir.
- **4. Kesin (Terminal) Karar ve Onayda Bekleyen Takip Açma (`T5` + `T6` + `B7`):**
  Kararlar kesindir (`UPDATE` / `DELETE` ve `no_intervention` için karar kapalıdır; `guided_reengagement` `0 TL / 0 hak` gerçek teklif olduğu için karar akışına dahildir). Onay (`decision = 'approved'`) verildiğinde aynı transaction içinde tek `Sonuç bekliyor` takip satırı açılabilir:
  ```sql
  WITH ins_decision AS (
      INSERT INTO public.intervention_decisions (
          recommendation_id, decided_by_user_id, decision, decision_reason
      ) VALUES (:recommendation_id, :current_user_id, :decision, :decision_reason)
      RETURNING id, recommendation_id, decision, decided_at
  )
  INSERT INTO public.intervention_outcomes (
      recommendation_id, approval_decision_id, outcome_status,
      followup_started_at, followup_ends_at, resolved_at
  )
  SELECT
      d.recommendation_id, d.id, 'Sonuç bekliyor',
      d.decided_at, d.decided_at + INTERVAL '30 days', NULL
  FROM ins_decision d
  WHERE d.decision = 'approved';
  ```
- **5. Aktif ve Uygulanan Müdahale Sonuç İstatistikleri (`T6` — Reddedilenler ve `no_intervention` Hariç):**
  ```sql
  SELECT
      analysis_run_id,
      total_applied_count,
      returned_count,
      not_returned_count,
      pending_count,
      resolved_return_rate_pct
  FROM public.v_active_intervention_outcome_stats;
  ```
