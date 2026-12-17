# Akıllı Müşteri İlişkileri — PostgreSQL Veritabanı Şeması, Sürümlü Migrationlar ve Doğrulama

**Sorumlu:** Talha Baloğlu (`feat/db-schema`)  
**İlgili Belgeler:** `BMT315_Gorev_Plani.md`, `docs/data-dictionary.md`, `docs/database-er-and-dictionary.md`, `docs/test-records/db_schema_test_records.md`

Bu klasör; temel abone şemasını (`01_schema.sql`), en az yetki ilkesiyle yapılandırılmış `akilli_musteri_app` uygulama rolünü (`02_app_role.sql`), mevcut verileri kaybetmeden uygulanan sürümlendirilmiş SQL migration dosyalarını (`database/migrations/V001..V004`), doğrulama testlerini (`03`–`07`) ve güvenli izole test/yedekleme çalıştırıcısını (`run_isolated_tests.ps1`) içerir.

---

## 1. Dosya Yapısı ve Çalıştırma Sırası

| Sıra | Dosya | Çalıştıracak Hesap | Amaç |
|---:|---|---|---|
| 1 | `database/01_schema.sql` | Yönetici (`postgres`) | Temel `subscribers` tablosunu, `(subscriber_id, snapshot_date)` benzersizlik kısıtını ve tarih/sayaç/pencere `CHECK` kısıtlarını kurar. |
| 2 | `database/02_app_role.sql` | Yönetici (`postgres`) | Sınırlı `akilli_musteri_app` rolünü kurar; `ALTER DEFAULT PRIVILEGES` sızıntısını kapatır; `SELECT/INSERT/UPDATE/DELETE` ve DDL engellerini doğrular (`TC-DB-15`). |
| 3 | `database/migrations/V001__users_and_system_settings.sql` | Yönetici (`postgres`) | `schema_migrations`, `user_accounts` (`Sistem Yöneticisi`, `Müşteri İlişkileri Yetkilisi`) ve `system_settings` (`per_analysis` / `global_pool` bütçe modu, oturum zaman aşımı 5–120 dk) tablolarını ekler. |
| 4 | `database/migrations/V002__analysis_runs_and_results.sql` | Yönetici (`postgres`) | Kanonik algoritma kısıtlı `analysis_runs` ve `NULL` vs `0` kısıt korumalı `analysis_results` tablolarını ekler. |
| 5 | `database/migrations/V003__interventions_decisions_and_outcomes.sql` | Yönetici (`postgres`) | `intervention_candidates`, mantıksal `subscriber_id` tekilliğine sahip `intervention_recommendations`, rol korumalı karar/geri alma kurallarına sahip `intervention_decisions`, yalnızca onaylı müdahaleleri kabul eden `intervention_outcomes` ve aktif istatistik görünümlerini (`v_active_intervention_outcome_stats`) ekler. |
| 6 | `database/migrations/V004__experiment_runs_and_results.sql` | Yönetici (`postgres`) | Alp’in kanonik algoritma isimleriyle (`legacy_risk_rule`, `risk_priority_multi_offer`, `value_cost_greedy`, `nominal_milp`, `robust_bertsimas_sim`, `cvar_utility`) uyumlu, salt-eklenir `experiment_runs` ve `experiment_results` tablolarını ekler. |
| 7 | `database/03_seed_a001.sql` | Uygulama (`akilli_musteri_app`) | `A001` (`Deniz Örnek`, `2026-12-07`) örnek abone kaydını ekler ve sorgular (`TC-DB-01`). |
| 8 | `database/04_verify_schema_and_negative_cases.sql` | Uygulama (`akilli_musteri_app`) | Olumsuz abone kısıt testlerini (`TC-DB-01..13`) ve `0, 29, 30, 59, 60` günlük geçerli sınır değerlerini (`TC-DB-16`) doğrular. |
| 9 | `database/05_verify_csv_compatibility.sql` | Uygulama (`akilli_musteri_app`) | `DELETE FROM subscribers` kullanmadan izole ortamda 18 ve 1.000 satırlık sentetik CSV dosyalarının şema uyumunu doğrular (`TC-DB-14`). |
| 10 | `database/06_verify_workflow_and_constraints.sql` | Uygulama (`akilli_musteri_app`) | Tekil `subscriber_id` çoklu tarih kontrolü (`TC-DB-17`), bütçe/kapasite sınırları, `NULL` vs `0` hata bütünlüğü, Alp’in `optimization_benchmark.json` gerçek deney uyumluluğu (`TC-DB-29`), onaylı takip sonucu ve istatistik görünümü (`TC-DB-30`) ile karar geri alma rol yetkisi (`TC-DB-31`) testlerini çalıştırır. |
| 11 | `database/07_verify_concurrency.ps1` | PowerShell (`2 x akilli_musteri_app`) | İki ayrı eşzamanlı PostgreSQL bağlantısıyla (`pg_backend_pid()`) `100 TL` bütçede `2 x 80 TL` rezervasyon, `1` destek slotunda `2 x 1` slot rezervasyon ve aynı öneriye eşzamanlı çift onay korumalarını doğrular (`TC-DB-32a..32c`). |
| 12 | `database/run_isolated_tests.ps1` | PowerShell (`postgres` + `akilli_musteri_app`) | Önceden var olan hiçbir veritabanına dokunmadan benzersiz isimli (`akilli_musteri_isotest_<UTC>_<token>`) izole veritabanları oluşturur; `TC-DB-01..32` testlerinin tamamını çalıştırır ve yalnızca kendi oluşturduğu geçici veritabanlarını temizler (`TC-DB-28`). |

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
  -f database\migrations\V004__experiment_runs_and_results.sql
```

### B) Mevcut `akilli_musteri` Veritabanına Veri Kaybetmeden Migration Uygulama

```powershell
psql -h 127.0.0.1 -p 5432 -U postgres -d akilli_musteri -v ON_ERROR_STOP=1 `
  -f database\02_app_role.sql `
  -f database\migrations\V001__users_and_system_settings.sql `
  -f database\migrations\V002__analysis_runs_and_results.sql `
  -f database\migrations\V003__interventions_decisions_and_outcomes.sql `
  -f database\migrations\V004__experiment_runs_and_results.sql
```

### C) Güvenli İzole Ortamda Tüm Testleri (`TC-DB-01`..`TC-DB-32`) Tek Komutla Çalıştırma

`run_isolated_tests.ps1` dışarıdan silinecek veritabanı adı parametresi kabul etmez; her çalıştırmada `akilli_musteri_isotest_<UTC>_<token>` biçiminde benzersiz bir veritabanı oluşturur, önceden mevcut veritabanlarını (`akilli_musteri` vb.) kesinlikle silmez ve bitişte yalnızca o çalıştırmada oluşturduğu geçici veritabanlarını kaldırır:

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

## 4. FastAPI (`feat/csv-import`) ve ML (`feat/ml-analysis`) Bütünleştirme Sözleşmesi

- **Bağlantı (`backend/.env`, Git'e eklenmez — NFR-022):**
  ```env
  DATABASE_URL=postgresql://akilli_musteri_app@127.0.0.1:5432/akilli_musteri
  ```
- **Ortaklaştırılmış Algoritma İsimleri (`selection_algorithm_name` / `selection_algorithm` / `algorithm_name`):**
  `value_cost_greedy` (varsayılan), `legacy_risk_rule`, `risk_priority_multi_offer`, `nominal_milp`, `robust_bertsimas_sim`, `cvar_utility`, `no_intervention`.
- **Güncel Müdahale Önerilerini Sorgulama:**
  ```sql
  SELECT
      r.id AS recommendation_id,
      r.analysis_run_id,
      r.subscriber_id,
      s.full_name,
      s.snapshot_date,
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
    ON o.recommendation_id = r.id AND o.is_active_for_statistics = TRUE
  WHERE r.is_current = TRUE
  ORDER BY r.expected_net_benefit_try DESC, r.subscriber_id;
  ```
- **Aktif ve Uygulanan Müdahale Sonuç İstatistiklerini Sorgulama (Reddedilen ve Geri Alınanlar Hariç):**
  ```sql
  SELECT
      analysis_run_id,
      total_applied_count,
      returned_count,
      not_returned_count,
      pending_count
  FROM public.v_active_intervention_outcome_stats;
  ```
