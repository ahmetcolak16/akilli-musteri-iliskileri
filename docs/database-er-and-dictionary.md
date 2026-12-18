# Veritabanı ER Diyagramı, Tablo İlişkileri ve Veri Sözlüğü

**Proje:** BMT-315 Akıllı Müşteri İlişkileri — Web Tabanlı Müşteri Analizi ve Karar Destek Sistemi  
**Sorumlu:** Talha Baloğlu (`feat/db-schema`)  
**Veritabanı Motoru:** PostgreSQL 16 (`UTF8`), uygulama rolü `akilli_musteri_app`  
**İlgili Dosyalar:** `database/01_schema.sql`, `database/02_app_role.sql`, `database/migrations/V001..V005`, `docs/data-dictionary.md`

---

## 1. Güncel Varlık-İlişki (ER) Diyagramı

Mevcut `subscribers` tablosu ve uygulanmış migration geçmişi (`V001`–`V004`) korunarak `V005__shared_contract_alignment.sql` ile Ortak Sözleşme v1.2'ye uyarlanan PostgreSQL veri modeli toplam **14 tablo** (13 iş tablosu + `schema_migrations`) ve **2 istatistik görünümünden** (`v_active_intervention_outcomes`, `v_active_intervention_outcome_stats`) oluşur:

```mermaid
erDiagram
    analysis_runs ||--o{ analysis_run_subscribers : "kapsam (analysis_run_id)"
    subscribers ||--o{ analysis_run_subscribers : "kabul edilen kayit (subscriber_record_id)"
    subscribers ||--o{ analysis_results : "analiz edilir (subscriber_record_id)"
    analysis_runs ||--o{ analysis_results : "uretir (analysis_run_id)"
    analysis_results ||--o| analysis_result_reviews : "ilk inceleme (analysis_result_id)"
    user_accounts ||--o{ analysis_results : "inceler (reviewed_by_user_id)"
    user_accounts ||--o{ analysis_result_reviews : "ilk inceleyen (reviewed_by_user_id)"
    analysis_results ||--o{ intervention_candidates : "alternatifler (run_id, subscriber_record_id)"
    intervention_candidates ||--o| intervention_recommendations : "secilir (id, run_id, subscriber_record_id)"
    analysis_runs ||--o{ intervention_recommendations : "kapsar (analysis_run_id)"
    subscribers ||--o{ intervention_recommendations : "onerilir (id, subscriber_id)"
    intervention_recommendations ||--o| intervention_decisions : "kesin karar (recommendation_id)"
    intervention_recommendations ||--o| intervention_outcomes : "tek takip (recommendation_id)"
    intervention_decisions ||--o| intervention_outcomes : "onayli uygulama (approval_decision_id)"
    user_accounts ||--o{ analysis_runs : "baslatir (initiated_by_user_id)"
    user_accounts ||--o{ intervention_decisions : "karar verir (decided_by_user_id)"
    user_accounts ||--o{ system_settings : "gunceller (updated_by_user_id)"
    experiment_runs ||--o{ experiment_results : "karsilastirir (experiment_run_id)"

    subscribers {
        bigint id PK
        text subscriber_id UK "snapshot_date ve id ile UNIQUE"
        text full_name
        date snapshot_date UK
        timestamptz last_login_at
        int logins_last_30d
        int logins_prev_30d
        int usage_minutes_last_30d
        date subscription_started_at
        int payments_due_last_90d
        int late_payments_last_90d
        text latest_support_message
        text subscription_plan "Basic | Standard | Premium"
        timestamptz created_at
    }

    user_accounts {
        bigint id PK
        text username UK
        text display_name
        text role "Sistem Yoneticisi | Musteri Iliskileri Yetkilisi"
        text password_hash
        text status "active | inactive"
        boolean is_protected
        timestamptz created_at
        timestamptz updated_at
    }

    system_settings {
        int id PK "id = 1 (singleton)"
        int session_timeout_minutes "5..120"
        boolean notifications_enabled
        text budget_mode "per_analysis | global_pool"
        numeric global_budget_limit_try
        int global_support_slot_limit
        numeric global_reserved_budget_try
        int global_reserved_support_slots
        numeric global_consumed_budget_try
        int global_consumed_support_slots
        numeric global_remaining_budget_try "GENERATED"
        int global_remaining_support_slots "GENERATED"
        bigint updated_by_user_id FK
        timestamptz updated_at
    }

    analysis_runs {
        bigint id PK
        text run_code UK
        text dataset_snapshot_id
        text status "pending | running | completed | completed_with_errors | failed"
        timestamptz started_at
        timestamptz completed_at
        int elapsed_ms
        int analyzed_subscriber_count
        text churn_model_name
        text churn_model_version
        text laya_model_version
        text selection_algorithm_name "value_cost_greedy vb."
        text selection_algorithm_version
        numeric initial_budget_try
        int initial_support_slots
        numeric reserved_budget_try "SQL tek katman"
        int reserved_support_slots "SQL tek katman"
        numeric consumed_budget_try "SQL tek katman"
        int consumed_support_slots "SQL tek katman"
        numeric remaining_budget_try "GENERATED"
        int remaining_support_slots "GENERATED"
        bigint initiated_by_user_id FK
        text error_message
    }

    analysis_run_subscribers {
        bigint analysis_run_id PK, FK
        bigint subscriber_record_id PK, FK
        int source_row "CSV satir numarasi >= 2"
        timestamptz linked_at
    }

    analysis_results {
        bigint id PK
        bigint analysis_run_id FK, UK
        bigint subscriber_record_id FK, UK
        text churn_status "completed | failed"
        numeric churn_probability "0..1, NaN engelli, failed ise NULL"
        text risk_level "Dusuk | Orta | Yuksek"
        text loyalty_status "completed | failed"
        numeric usage_continuity_score
        int subscription_tenure_days
        text payment_regularity_status "Duzenli | Kismen Duzenli | Duzensiz | Veri yok"
        numeric payment_regularity_score "Veri yok / failed ise NULL"
        numeric combined_loyalty_score
        text support_analysis_status "Siniflandirildi | Destek mesaji yok | Destek mesaji siniflandirilamadi"
        text support_message_category "Acik IS NOT NULL kontrolu"
        text cancellation_intent "Acik IS NOT NULL kontrolu"
        numeric laya_confidence_score "0..1, NaN engelli"
        text review_status "GENERATED: unreviewed | reviewed"
        timestamptz reviewed_at "Ilk inceleme zamani (korumali)"
        bigint reviewed_by_user_id FK "Ilk inceleyen kullanici (korumali)"
        timestamptz created_at
    }

    analysis_result_reviews {
        bigint analysis_result_id PK, FK
        bigint reviewed_by_user_id FK
        timestamptz first_reviewed_at
    }

    intervention_candidates {
        bigint id PK
        bigint analysis_run_id FK, UK
        bigint subscriber_record_id FK, UK
        text offer_code UK "no_intervention dahil"
        text offer_type
        boolean is_no_intervention "GENERATED"
        numeric estimated_cost_try
        int support_slots_required
        numeric estimated_retention_lift
        numeric expected_economic_benefit_try
        numeric expected_net_benefit_try
        numeric value_cost_score
        text eligibility_status "eligible | ineligible | filtered_by_constraint"
        text non_selection_reason
    }

    intervention_recommendations {
        bigint id PK
        bigint analysis_run_id FK, UK
        bigint subscriber_record_id FK, UK
        text subscriber_id FK, UK "UNIQUE (analysis_run_id, subscriber_id)"
        bigint selected_candidate_id FK
        text selection_rationale
        text selection_algorithm
        boolean constraint_affected
        numeric expected_net_benefit_try
        numeric allocated_budget_try
        int allocated_support_slots
        text resource_status "none | reserved | consumed | released"
        boolean has_active_decision
        boolean is_current
        timestamptz superseded_at
        timestamptz created_at
    }

    intervention_decisions {
        bigint id PK
        bigint recommendation_id FK "Kesin (terminal) karar"
        bigint decided_by_user_id FK
        text decision "approved | rejected"
        text decision_label "GENERATED: Onaylandi | Reddedildi"
        text decision_reason
        timestamptz decided_at
        boolean is_revoked "V005: daima FALSE (geri alma kapali)"
    }

    intervention_outcomes {
        bigint id PK
        bigint recommendation_id FK, UK "UNIQUE (recommendation_id)"
        bigint approval_decision_id FK, UK
        text outcome_status "Geri dondu | Donmedi | Sonuc bekliyor"
        timestamptz followup_started_at
        timestamptz followup_ends_at
        timestamptz resolved_at "Bekliyorsa NULL, kesinlesmisse NOT NULL"
        boolean resubscribed_in_followup
        int followup_window_logins
        boolean is_simulated_scenario
        boolean is_active_for_statistics
    }

    experiment_runs {
        bigint id PK
        text experiment_code UK
        text title
        text dataset_name
        int dataset_size
        int random_seed
        numeric budget_limit_try
        int support_slot_limit
        jsonb experiment_parameters
        timestamptz started_at
        timestamptz completed_at
    }

    experiment_results {
        bigint id PK
        bigint experiment_run_id FK, UK
        text algorithm_name UK
        text algorithm_version UK
        text scenario_name UK
        int replication_index UK
        int dataset_size
        int random_seed
        jsonb run_parameters
        numeric budget_limit_try
        int support_slot_limit
        numeric used_budget_try
        numeric used_support_slots
        int intervened_subscribers
        int negative_utility_assignments
        numeric expected_total_net_benefit_try
        numeric mean_decision_regret_try
        numeric tail_decision_regret_cvar_try
        numeric runtime_ms
        numeric p95_runtime_ms
        int constraint_violation_count
        text solver_status
    }
```

---

## 2. Tablo İlişkileri, Ortak Sözleşme v1.2 Kısıtları ve En Az Yetki Matrisi

### 2.1 Kritik İlişkisel Güvenceler (`T1`–`T6`)

1. **Sonuç Kısıtları, Açık NLP `NULL` Kontrolü ve `NaN` Engeli (`T1` · `V005`):**
   - `analysis_results` üzerinde tüm olasılık ve sadakat/Laya skorlarında PostgreSQL `'NaN'::numeric` değerleri açıkça reddedilir.
   - `support_analysis_status = 'Sınıflandırıldı'` iken `support_message_category IS NOT NULL`, `cancellation_intent IS NOT NULL` (`'Belirlenemedi'` olamaz) ve `laya_confidence_score` `0..1` aralığında zorunludur (SQL 3 değerli mantığındaki `NULL IN (...) -> UNKNOWN` boşluğu kapatılmıştır).
   - `'Destek mesajı yok'` durumunda kategori, niyet, skor ve hata metni `NULL` olmalıdır; `'Destek mesajı sınıflandırılamadı'` durumunda ise `support_message_category = 'Belirlenemedi'`, `cancellation_intent = 'Belirlenemedi'`, `laya_confidence_score IS NULL` ve boş olmayan `support_analysis_error` zorunludur.
   - `trg_analysis_results_validate_and_review` tetikleyicisi `subscribers.latest_support_message` ve `subscribers.payments_due_last_90d` ile çapraz kontrol yapar (`payments_due_last_90d = 0` ise yalnızca `'Veri yok'` ve `NULL` skor; `> 0` ise `'Veri yok'` yasak; örn. `3` ödeme / `1` gecikme -> `'Kısmen Düzenli'`, `66.70`).
   - `churn_status <> 'completed'` veya `loyalty_status <> 'completed'` olan bir abone sonucu için gerçek aksiyon teklifi (`offer_code <> 'no_intervention'`) aday veya öneri olarak yazılamaz.
2. **Yalnız Kabul Edilen Kayıtların Analizle Kalıcı Bağlantısı (`T2` · `V005`):**
   - `analysis_run_subscribers (analysis_run_id, subscriber_record_id, source_row)` tablosu CSV yüklemesinde kabul edilen abone satırlarını ilgili `analysis_run_id` ile kalıcı olarak eşleştirir.
   - Kapsam tanımlanmış bir analizde (`analysis_run_subscribers` içinde kaydı bulunan `analysis_run_id`), kapsama bağlı olmayan eski bir `subscribers` kaydına `analysis_results` yazılması ve eksik sonuç varken analizin `'completed'` / `'completed_with_errors'` durumuna geçirilmesi tetikleyici seviyesinde engellenir.
3. **Analiz Sonucu Başına İdempotent İlk İnceleme Kaydı (`T3` · `V005`):**
   - `analysis_results` üzerindeki `reviewed_at`, `reviewed_by_user_id` ve `review_status` (`'unreviewed'` | `'reviewed'`) sütunları ile `analysis_result_reviews` tablosu iki yönlü senkron çalışır.
   - İlk geçerli kullanıcı incelemesinden sonra yapılan tekrar `PUT` (`UPDATE` veya `INSERT`) çağrıları idempotent olarak mevcut ilk `reviewed_at` ve `reviewed_by_user_id` değerlerini korur; ML skor ve sinyal sütunları hiçbir şekilde değiştirilemez.
   - Müdahale önerisi olmayan (`no_intervention` veya teklifsiz) sonuçlar da karar veya bütçeyi etkilemeden incelenebilir; yeni bir analiz çalışması kendi `analysis_result_id` satırlarıyla daima `'unreviewed'` başlar.
4. **Tek Katmanlı Kaynak Rezervasyonu ve Mantıksal Abone Tekilliği (`T4` · `V003` + `V005`):**
   - `analysis_runs` üzerindeki `reserved_budget_try`, `reserved_support_slots`, `consumed_budget_try` ve `consumed_support_slots` alanlarını yalnızca SQL öneri ve karar tetikleyicileri güncelleyebilir; uygulama katmanından doğrudan yapılan manuel güncellemeler `pg_trigger_depth() = 1` kontrolüyle reddedilir.
   - `UNIQUE (analysis_run_id, subscriber_id)` (`uq_recommendations_one_per_run_logical_subscriber`) aynı analiz içinde farklı `snapshot_date` satırları olsa bile her benzersiz aboneye en fazla tek müdahale seçilmesini garanti eder.
   - Örnek akış: `2.500,00 TL / 15 hak` başlangıçta `89,85 TL / 1 hak` (Premium VIP) önerisi rezerve edildiğinde kalan kullanılabilir kaynak `2.410,15 TL / 14 hak` olur; onayda ikinci kesinti yapılmadan `reserved -> consumed` aktarılır (`remaining = 2.410,15 TL / 14 hak`), rette ise rezervasyon serbest bırakılarak `2.500,00 TL / 15 hak` değerine dönülür.
5. **Kesin (Terminal) Karar Kuralı ve Kaynaksız Rehber Yarış Koruması (`T5` · `V005`):**
   - `akilli_musteri_app` rolünün `intervention_decisions` üzerindeki `UPDATE` ve `DELETE` yetkileri kaldırılmış, ayrıca tetikleyici seviyesinde geri alma (`is_revoked`), karar değiştirme ve `no_intervention` kaydına karar yazma yolları tamamen kapatılmıştır.
   - Kaynaksız kullanım rehberi (`guided_reengagement`, `0,00 TL / 0 hak`, `resource_status = 'none'`) gerçek bir aksiyon teklifidir ve onay/ret akışına tabidir; `FOR UPDATE` satır kilidi + `uq_decisions_one_active_per_recommendation` sayesinde hem ücretli tekliflerde hem `0 TL / 0 hak` kaynaksız rehberde iki eşzamanlı istekten yalnızca biri karar yazabilir.
6. **Yalnız Aktif Onaylı Gerçek Tekliflere Tek Takip Kaydı ve İstatistik Görünümü (`T6` · `V005`):**
   - `intervention_outcomes` üzerinde `UNIQUE (recommendation_id)` kısıtı öneri başına en fazla 1 takip kaydına izin verir; yalnızca `decision = 'approved'` ve `offer_code <> 'no_intervention'` olan önerilere takip açılabilir.
   - `outcome_status = 'Sonuç bekliyor'` iken `resolved_at IS NULL` (ve `resubscribed_in_followup IS NULL`), `'Geri döndü'` veya `'Dönmedi'` iken `resolved_at IS NOT NULL` zorunludur; `'Dönmedi'` durumunda `resubscribed_in_followup = TRUE` verilemez ve kesinleşmiş bir takip sonucu tekrar `'Sonuç bekliyor'` durumuna döndürülemez.
   - `v_active_intervention_outcomes` ve `v_active_intervention_outcome_stats` görünümleri reddedilen teklifleri ve `no_intervention` senaryolarını dışarıda tutar; kesinleşen takipler üzerinden `resolved_return_rate_pct` yüzdesini hesaplar.

### 2.2 Ortaklaştırılmış Kanonik Algoritma İsimleri (ML – Backend – Veritabanı)

`analysis_runs.selection_algorithm_name`, `intervention_recommendations.selection_algorithm` ve `experiment_results.algorithm_name` sütunlarında ortak sözleşmedeki kanonik isimler kullanılır:

| Kanonik Veritabanı / API Adı | `optimization_benchmark.json` Anahtarı | Rolü |
|---|---|---|
| `no_intervention` | — | Müdahale yapılmaması taban referansı |
| `legacy_risk_rule` | `B1_LegacyRiskRule` | Eski tek seçenekli risk öncelikli kural motoru |
| `risk_priority_multi_offer` | `B2_RiskPriorityMultiOffer` | Çok seçenekli risk öncelikli sıralama |
| `value_cost_greedy` | `B3_ValueCostGreedy` | **Ürün varsayılanı:** çift kaynaklı değer/maliyet sıralaması |
| `nominal_milp` | `B4_NominalMILP` | HiGHS kesin nominal tamsayılı doğrusal optimizasyon |
| `robust_bertsimas_sim` | `B5_RobustBertsimasSim` | Kesin Bertsimas–Sim (Teorem 3) dayanıklı optimizasyon |
| `cvar_utility` | `B6_CVaRUtility` | Rockafellar–Uryasev Ortalama–CVaR stokastik MILP optimizasyonu |

### 2.3 `akilli_musteri_app` Uygulama Hesabı Yetki Matrisi (`V005` Sonrası)

| Nesne | Tür / Migration | `akilli_musteri_app` İzinleri | `DELETE` İzni |
|---|---|---|---|
| `subscribers` | Tablo (`01_schema.sql`) | `SELECT, INSERT, UPDATE, DELETE` | Var (`ON DELETE RESTRICT` korumalı) |
| `schema_migrations` | Tablo (`V001`) | `SELECT` | **Yok** |
| `user_accounts` | Tablo (`V001`) | `SELECT, INSERT, UPDATE` | **Yok** (`status='inactive'` kullanılır) |
| `system_settings` | Tablo (`V001`) | `SELECT, INSERT, UPDATE` | **Yok** |
| `analysis_runs` | Tablo (`V002` + `V005`) | `SELECT, INSERT, UPDATE` (`reserved_*/consumed_*` doğrudan güncellenemez) | **Yok** |
| `analysis_run_subscribers` | Tablo (`V005`) | `SELECT, INSERT` | **Yok** (`UPDATE` de yok) |
| `analysis_results` | Tablo (`V002` + `V005`) | `SELECT, INSERT, UPDATE (reviewed_at, reviewed_by_user_id)` | **Yok** (ML skor sütunlarında `UPDATE` yok) |
| `analysis_result_reviews` | Tablo (`V005`) | `SELECT, INSERT, UPDATE` (ilk incelemeyi koruyan idempotent tetikleyici) | **Yok** |
| `intervention_candidates` | Tablo (`V003` + `V005`) | `SELECT, INSERT` | **Yok** (`UPDATE` de yok) |
| `intervention_recommendations` | Tablo (`V003` + `V005`) | `SELECT, INSERT, UPDATE` (kimlik/tutar alanları tetikleyici korumalı) | **Yok** |
| `intervention_decisions` | Tablo (`V003` + `V005`) | `SELECT, INSERT` (`UPDATE` **Yok** — kesin karar) | **Yok** |
| `intervention_outcomes` | Tablo (`V003` + `V005`) | `SELECT, INSERT, UPDATE` (kesinleşmiş sonuç geri çevrilemez) | **Yok** |
| `v_active_intervention_outcomes` | Görünüm (`V005`) | `SELECT` | — |
| `v_active_intervention_outcome_stats` | Görünüm (`V005`) | `SELECT` | — |
| `experiment_runs` | Tablo (`V004`) | `SELECT, INSERT, UPDATE` | **Yok** |
| `experiment_results` | Tablo (`V004`) | `SELECT, INSERT` | **Yok** (`UPDATE` de yok — salt-eklenir) |

---

## 3. Bütçe, Destek Kapasitesi ve Eşzamanlılık (Transaction & Kilitleme) Tasarımı

1. **Tek Katmanlı Ayrılan (`reserved`) ve Kullanılan (`consumed`) Kaynak Yönetimi:** Öneri eklendiğinde kaynak rezervasyonu ve karar kaydedildiğinde `reserved -> consumed` (veya rette `released`) geçişi yalnızca veritabanı tetikleyicileri tarafından atomik olarak yönetilir; `remaining_*` sütunları `GENERATED ALWAYS AS (initial - reserved - consumed) STORED` olarak hesaplanır.
2. **İki Bağlantılı Eşzamanlı Kilit Sırası (`FOR UPDATE`):** Yarış durumunu ve deadlock riskini önlemek için tüm tetikleyiciler kilitleri her zaman `intervention_recommendations (FOR UPDATE)` -> `analysis_runs (FOR UPDATE)` -> `system_settings WHERE id = 1 (FOR UPDATE)` sırasıyla alır (`database/07_verify_concurrency.ps1` üzerinde `TC-DB-32a..32d` ile hem ücretli tekliflerde hem `0 TL / 0 hak` kaynaksız rehberde doğrulanmıştır).

---

## 4. Veritabanı Veri Sözlüğü (Özet Tablo Alanları)

> Not: `subscribers` tablosunun 12 CSV sütunu ve zaman penceresi kuralları için `docs/data-dictionary.md` belgesine bakınız.

- **`user_accounts` (`V001`):** `id` (PK), `username` (`UNIQUE`), `display_name`, `role` (`'Sistem Yöneticisi'` | `'Müşteri İlişkileri Yetkilisi'`), `password_hash` (tuzlu özet, >= 20 kr.), `status` (`'active'` | `'inactive'`), `is_protected`, `created_at`, `updated_at`.
- **`system_settings` (`V001`):** `id = 1` (PK), `session_timeout_minutes` (`5..120`), `notifications_enabled`, `budget_mode` (`'per_analysis'` | `'global_pool'`), `global_budget_limit_try`, `global_support_slot_limit`, `global_reserved_budget_try`, `global_reserved_support_slots`, `global_consumed_budget_try`, `global_consumed_support_slots`, `global_remaining_budget_try` (GENERATED), `global_remaining_support_slots` (GENERATED), `default_followup_window_days`, `followup_window_start_rule`, `updated_by_user_id` (FK), `updated_at`.
- **`analysis_runs` (`V002` + `V005`):** `id` (PK), `run_code` (`UNIQUE`), `dataset_snapshot_id`, `status`, `started_at`, `completed_at`, `elapsed_ms`, `analyzed_subscriber_count`, `churn_model_name`, `churn_model_version`, `laya_model_version`, `selection_algorithm_name` (kanonik algoritma `CHECK`), `selection_algorithm_version`, `initial_budget_try`, `initial_support_slots`, `reserved_budget_try` (SQL tek katman), `reserved_support_slots` (SQL tek katman), `consumed_budget_try` (SQL tek katman), `consumed_support_slots` (SQL tek katman), `remaining_budget_try` (GENERATED), `remaining_support_slots` (GENERATED), `initiated_by_user_id` (FK), `error_message`.
- **`analysis_run_subscribers` (`V005`):** `analysis_run_id` (PK, FK -> `analysis_runs.id`), `subscriber_record_id` (PK, FK -> `subscribers.id`), `source_row` (`INTEGER >= 2`, kabul edilen CSV satır numarası), `linked_at`.
- **`analysis_results` (`V002` + `V005`):** `id` (PK), `analysis_run_id` (FK), `subscriber_record_id` (FK), `churn_status`, `churn_probability` (`0..1`, `NaN` engelli, `'failed'` iken `NULL` zorunlu), `risk_level`, `primary_risk_signal`, `risk_signals` (`JSONB`, `'failed'` iken `'[]'`), `churn_error`, `loyalty_status`, `usage_continuity_score`, `usage_continuity_level`, `usage_trend`, `subscription_tenure_days`, `subscription_tenure_level`, `payment_regularity_status` (`'Düzenli'` | `'Kısmen Düzenli'` | `'Düzensiz'` | `'Veri yok'`), `payment_regularity_score` (`'Veri yok'` veya `'failed'` iken `NULL` zorunlu), `combined_loyalty_score`, `loyalty_error`, `support_analysis_status`, `support_message_category` (açık `IS NOT NULL` kontrolü), `cancellation_intent` (açık `IS NOT NULL` kontrolü), `laya_confidence_score` (`0..1`, `NaN` engelli, mesaj yoksa veya sınıflandırılamadıysa `NULL` zorunlu), `laya_scores` (`JSONB`), `support_analysis_error`, `reviewed_at` (ilk inceleme zamanı), `reviewed_by_user_id` (FK -> `user_accounts.id`), `review_status` (GENERATED: `'unreviewed'` | `'reviewed'`), `created_at`.
- **`analysis_result_reviews` (`V005`):** `analysis_result_id` (PK, FK -> `analysis_results.id`), `reviewed_by_user_id` (FK -> `user_accounts.id`), `first_reviewed_at`.
- **`intervention_candidates` (`V003` + `V005`):** `id` (PK), `analysis_run_id` (FK), `subscriber_record_id` (FK), `offer_code` (`'no_intervention'` dâhil), `offer_type`, `is_no_intervention` (GENERATED), `estimated_cost_try` (`>= 0`), `support_slots_required` (`>= 0`), `estimated_retention_lift`, `expected_economic_benefit_try`, `expected_net_benefit_try`, `value_cost_score`, `eligibility_status`, `non_selection_reason`, `created_at`.
- **`intervention_recommendations` (`V003` + `V005`):** `id` (PK), `analysis_run_id` (FK), `subscriber_record_id` (FK), `subscriber_id` (`UNIQUE (analysis_run_id, subscriber_id)` ve `WHERE is_current = TRUE` kısmi `UNIQUE`), `selected_candidate_id` (bileşik sahiplik FK), `selection_rationale`, `selection_algorithm` (kanonik algoritma `CHECK`), `constraint_affected`, `expected_net_benefit_try`, `allocated_budget_try`, `allocated_support_slots`, `resource_status` (`'none'` | `'reserved'` | `'consumed'` | `'released'`), `has_active_decision`, `is_current`, `superseded_at`, `created_at`.
- **`intervention_decisions` (`V003` + `V005`):** `id` (PK), `recommendation_id` (FK — `no_intervention` hariç), `decided_by_user_id` (FK — etkin `Müşteri İlişkileri Yetkilisi`), `decision` (`'approved'` | `'rejected'`), `decision_label` (GENERATED: `'Onaylandı'` | `'Reddedildi'`), `decision_reason`, `decided_at`, `is_revoked` (`V005`: kesin karar kuralı gereği daima `FALSE`; `UPDATE`/`DELETE` kapalı).
- **`intervention_outcomes` (`V003` + `V005`):** `id` (PK), `recommendation_id` (`UNIQUE` FK — öneri başına tek takip), `approval_decision_id` (`UNIQUE` FK — aktif onaylı gerçek teklife bağlı), `outcome_status` (`'Geri döndü'` | `'Dönmedi'` | `'Sonuç bekliyor'`), `followup_started_at`, `followup_ends_at`, `resolved_at` (`'Sonuç bekliyor'` iken `NULL`, kesinleştiğinde `NOT NULL`), `resubscribed_in_followup` (`'Dönmedi'` iken `TRUE` olamaz), `followup_window_logins`, `is_simulated_scenario`, `is_active_for_statistics`, `invalidated_at`, `invalidation_reason`, `notes`, `updated_at`.
- **`experiment_runs` & `experiment_results` (`V004`):** `experiment_runs` (`id`, `experiment_code`, `title`, `dataset_name`, `dataset_size`, `random_seed`, `budget_limit_try`, `support_slot_limit`, `experiment_parameters` `JSONB`, `started_at`, `completed_at`, `created_by`); `experiment_results` (`id`, `experiment_run_id`, `algorithm_name`, `algorithm_version`, `scenario_name`, `replication_index`, `dataset_size`, `random_seed`, `run_parameters` `JSONB`, `budget_limit_try`, `support_slot_limit`, `used_budget_try`, `used_support_slots` `NUMERIC(10,2)`, `intervened_subscribers`, `negative_utility_assignments`, `expected_total_net_benefit_try`, `mean_decision_regret_try`, `tail_decision_regret_cvar_try`, `runtime_ms`, `p95_runtime_ms`, `constraint_violation_count`, `solver_status`, `recorded_at`).
