# Veritabanı ER Diyagramı, Tablo İlişkileri ve Veri Sözlüğü

**Proje:** BMT-315 Akıllı Müşteri İlişkileri — Web Tabanlı Müşteri Analizi ve Karar Destek Sistemi  
**Sorumlu:** Talha Baloğlu (`feat/db-schema`)  
**Veritabanı Motoru:** PostgreSQL 16 (`UTF8`), uygulama rolü `akilli_musteri_app`  
**İlgili Dosyalar:** `database/01_schema.sql`, `database/02_app_role.sql`, `database/migrations/V001..V004`, `docs/data-dictionary.md`

---

## 1. Güncel Varlık-İlişki (ER) Diyagramı

Mevcut `subscribers` tablosu korunarak sürümlendirilmiş migration dosyalarıyla (`V001`–`V004`) genişletilen PostgreSQL veri modeli toplam **12 tablo** (11 iş tablosu + `schema_migrations`) ve **2 istatistik görünümünden** (`v_active_intervention_outcomes`, `v_active_intervention_outcome_stats`) oluşur:

```mermaid
erDiagram
    subscribers ||--o{ analysis_results : "analiz edilir (subscriber_record_id)"
    analysis_runs ||--o{ analysis_results : "üretir (analysis_run_id)"
    analysis_results ||--o{ intervention_candidates : "alternatifler (run_id, subscriber_record_id)"
    intervention_candidates ||--o| intervention_recommendations : "seçilir (id, run_id, subscriber_record_id)"
    analysis_runs ||--o{ intervention_recommendations : "kapsar (analysis_run_id)"
    subscribers ||--o{ intervention_recommendations : "önerilir (id, subscriber_id)"
    intervention_recommendations ||--o{ intervention_decisions : "karar geçmişi (recommendation_id)"
    intervention_recommendations ||--o{ intervention_outcomes : "takip geçmişi (recommendation_id)"
    intervention_decisions ||--o| intervention_outcomes : "onaylı uygulama (approval_decision_id)"
    user_accounts ||--o{ analysis_runs : "başlatır (initiated_by_user_id)"
    user_accounts ||--o{ intervention_decisions : "karar verir / geri alır"
    user_accounts ||--o{ system_settings : "günceller (updated_by_user_id)"
    experiment_runs ||--o{ experiment_results : "karşılaştırır (experiment_run_id)"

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
        text role "Sistem Yöneticisi | Müşteri İlişkileri Yetkilisi"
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
        numeric reserved_budget_try
        int reserved_support_slots
        numeric consumed_budget_try
        int consumed_support_slots
        numeric remaining_budget_try "GENERATED"
        int remaining_support_slots "GENERATED"
        bigint initiated_by_user_id FK
        text error_message
    }

    analysis_results {
        bigint id PK
        bigint analysis_run_id FK, UK
        bigint subscriber_record_id FK, UK
        text churn_status "completed | failed"
        numeric churn_probability "NULL if failed"
        text risk_level "Düşük | Orta | Yüksek"
        text loyalty_status "completed | failed"
        numeric usage_continuity_score
        int subscription_tenure_days
        text payment_regularity_status "Düzenli | Kısmen Düzenli | Düzensiz | Veri yok"
        numeric payment_regularity_score "NULL if Veri yok / failed"
        numeric combined_loyalty_score
        text support_analysis_status "Sınıflandırıldı | Destek mesajı yok | Destek mesajı sınıflandırılamadı"
        text support_message_category
        text cancellation_intent
        numeric laya_confidence_score "NULL if yok / sınıflandırılamadı"
        timestamptz created_at
    }

    intervention_candidates {
        bigint id PK
        bigint analysis_run_id FK, UK
        bigint subscriber_record_id FK, UK
        text offer_code UK "no_intervention dâhil"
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
        bigint recommendation_id FK
        bigint decided_by_user_id FK
        text decision "approved | rejected"
        text decision_label "GENERATED"
        text decision_reason
        timestamptz decided_at
        boolean is_revoked
        timestamptz revoked_at
        bigint revoked_by_user_id FK
        text revocation_reason
    }

    intervention_outcomes {
        bigint id PK
        bigint recommendation_id FK
        bigint approval_decision_id FK, UK
        text outcome_status "Geri döndü | Dönmedi | Sonuç bekliyor"
        timestamptz followup_started_at
        timestamptz followup_ends_at
        timestamptz resolved_at
        boolean resubscribed_in_followup
        int followup_window_logins
        boolean is_simulated_scenario
        boolean is_active_for_statistics
        timestamptz invalidated_at
        text invalidation_reason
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

## 2. Tablo İlişkileri, Sahiplik Kısıtları ve En Az Yetki Matrisi

### 2.1 Kritik İlişkisel Güvenceler

1. **Aynı analiz içinde her benzersiz aboneye (`subscriber_id`) en fazla tek müdahale:**
   - `subscribers` tablosunda aynı `subscriber_id` değerine sahip farklı `snapshot_date` kayıtları farklı `id` (`subscriber_record_id`) değerleri alır.
   - `intervention_recommendations` tablosunda hem `UNIQUE (analysis_run_id, subscriber_record_id)` hem de **`UNIQUE (analysis_run_id, subscriber_id)`** (`uq_recommendations_one_per_run_logical_subscriber`) kısıtları tanımlanmıştır; ayrıca `FOREIGN KEY (subscriber_record_id, subscriber_id) REFERENCES subscribers (id, subscriber_id)` bileşik yabancı anahtarıyla kimlik tutarlılığı korunur.
   - Böylece aynı analiz içinde bir abonenin farklı tarihli iki kaydına iki ayrı müdahale atanması doğrudan veritabanı seviyesinde `unique_violation` ile engellenir (`ml/optimizer.py` içindeki `_entity_groups` kuralıyla birebir uyumlu).
2. **Farklı analizlerde geçmişin korunması ve güncellik kontrolü:**
   - `uq_recommendations_current_per_logical_subscriber` kısmi benzersiz dizini (`ON intervention_recommendations (subscriber_id) WHERE is_current = TRUE`) her abone için tüm tarihler genelinde aynı anda en fazla 1 güncel öneri bulunmasını garanti eder.
   - Yeni bir analizde aynı `subscriber_id` için öneri üretildiğinde `trg_recommendations_before_insert` önceki analizin önerisini silmeden `is_current = FALSE`, `superseded_at = CURRENT_TIMESTAMP` yapar ve onaylanmamış rezerve kaynaklarını iade eder. Güncelliğini yitirmiş (`is_current = FALSE`) öneriler onaylanamaz/reddedilemez.
3. **Başka aboneye veya başka analize ait alternatifin seçilememesi:**
   - `FOREIGN KEY (selected_candidate_id, analysis_run_id, subscriber_record_id) REFERENCES intervention_candidates (id, analysis_run_id, subscriber_record_id)` bileşik yabancı anahtarı, yanlış abone veya yanlış analiz adayının seçilmesini engeller.
4. **Eşzamanlı çift onay engeli ve karar geri alma rol yetkisi:**
   - `FOR UPDATE` satır kilidi altında güncellenen `has_active_decision` bayrağı ve `uq_decisions_one_active_per_recommendation` kısmi benzersiz dizini (`WHERE is_revoked = FALSE`), iki eşzamanlı bağlantının aynı öneriyi onaylamasını ve çift kaynak tüketmesini önler.
   - Hem karar verme (`INSERT`) hem de **kararı geri alma (`UPDATE ... SET is_revoked = TRUE`)** işlemlerinde kullanıcının `status = 'active'` **ve** `role = 'Müşteri İlişkileri Yetkilisi'` olması veritabanı tetikleyicisiyle zorunlu tutulur (`Sistem Yöneticisi` veya pasif hesaplar karar veremez ve karar geri alamaz).
5. **Yalnızca aktif onaylı müdahalelere takip sonucu atanması ve geri almada istatistik bütünlüğü:**
   - Reddedilen (`rejected`), henüz onaylanmamış (`Beklemede`) veya onayı geri alınmış (`is_revoked = TRUE`) müdahaleler müşteriye uygulanmadığından `intervention_outcomes` tablosuna `Geri döndü`, `Dönmedi` veya `Sonuç bekliyor` kaydı eklenmesi `trg_outcomes_enforce_active_approval` tetikleyicisiyle engellenir.
   - Onaylanmış ve takip sonucu girilmiş bir karar sonradan geri alındığında (`is_revoked = TRUE`), mevcut `intervention_outcomes` satırı **silinmez**; otomatik olarak `is_active_for_statistics = FALSE`, `invalidated_at` ve `invalidation_reason` alanları doldurularak geçmişte korunur.
   - `v_active_intervention_outcomes` ve `v_active_intervention_outcome_stats` görünümleri yalnızca `is_active_for_statistics = TRUE` ve bağlı onayı aktif (`decision = 'approved' AND is_revoked = FALSE`) olan kayıtları sayarak istatistiklerin her zaman doğru hesaplanmasını sağlar.

### 2.2 Ortaklaştırılmış Kanonik Algoritma İsimleri (ML – Backend – Veritabanı)

`analysis_runs.selection_algorithm_name`, `intervention_recommendations.selection_algorithm` ve `experiment_results.algorithm_name` sütunlarında Alp’in `ml/optimizer.py` ve `ml/research_benchmark.py` modülleriyle birebir ortaklaştırılan kanonik isimler kullanılır:

| Kanonik Veritabanı / API Adı | `optimization_benchmark.json` Anahtarı | Rolü |
|---|---|---|
| `no_intervention` | — | Müdahale yapılmaması taban referansı |
| `legacy_risk_rule` | `B1_LegacyRiskRule` | Eski tek seçenekli risk öncelikli kural motoru |
| `risk_priority_multi_offer` | `B2_RiskPriorityMultiOffer` | Çok seçenekli risk öncelikli sıralama |
| `value_cost_greedy` | `B3_ValueCostGreedy` | **Ürün varsayılanı:** çift kaynaklı değer/maliyet sıralaması |
| `nominal_milp` | `B4_NominalMILP` | HiGHS kesin nominal tamsayılı doğrusal optimizasyon |
| `robust_bertsimas_sim` | `B5_RobustBertsimasSim` | Kesin Bertsimas–Sim (Teorem 3) dayanıklı optimizasyon |
| `cvar_utility` | `B6_CVaRUtility` | Rockafellar–Uryasev Ortalama–CVaR stokastik MILP optimizasyonu |

### 2.3 `akilli_musteri_app` Uygulama Hesabı Yetki Matrisi

| Nesne | Tür / Migration | `akilli_musteri_app` İzinleri | `DELETE` İzni |
|---|---|---|---|
| `subscribers` | Tablo (`01_schema.sql`) | `SELECT, INSERT, UPDATE, DELETE` | Var (`ON DELETE RESTRICT` korumalı) |
| `schema_migrations` | Tablo (`V001`) | `SELECT` | **Yok** |
| `user_accounts` | Tablo (`V001`) | `SELECT, INSERT, UPDATE` | **Yok** (`status='inactive'` kullanılır) |
| `system_settings` | Tablo (`V001`) | `SELECT, INSERT, UPDATE` | **Yok** |
| `analysis_runs` | Tablo (`V002`) | `SELECT, INSERT, UPDATE` | **Yok** |
| `analysis_results` | Tablo (`V002`) | `SELECT, INSERT` | **Yok** (`UPDATE` de yok) |
| `intervention_candidates` | Tablo (`V003`) | `SELECT, INSERT` | **Yok** (`UPDATE` de yok) |
| `intervention_recommendations` | Tablo (`V003`) | `SELECT, INSERT, UPDATE` | **Yok** |
| `intervention_decisions` | Tablo (`V003`) | `SELECT, INSERT, UPDATE` | **Yok** |
| `intervention_outcomes` | Tablo (`V003`) | `SELECT, INSERT, UPDATE` | **Yok** |
| `v_active_intervention_outcomes` | Görünüm (`V003`) | `SELECT` | — |
| `v_active_intervention_outcome_stats` | Görünüm (`V003`) | `SELECT` | — |
| `experiment_runs` | Tablo (`V004`) | `SELECT, INSERT, UPDATE` | **Yok** |
| `experiment_results` | Tablo (`V004`) | `SELECT, INSERT` | **Yok** (`UPDATE` de yok — salt-eklenir) |

---

## 3. Bütçe, Destek Kapasitesi ve Eşzamanlılık (Transaction & Kilitleme) Tasarımı

1. **Ayrılan (`reserved`) ve Kullanılan (`consumed`) Kaynak Ayrımı:** Öneri aşamasında ayrılan kaynaklar ile yetkili onayında fiilen tüketilen kaynaklar hem `analysis_runs` hem `system_settings` üzerinde ayrı sütunlarda tutulur; `remaining_*` sütunları `GENERATED ALWAYS AS (initial - reserved - consumed) STORED` olarak hesaplanır.
2. **İki Bağlantılı Eşzamanlı Kilit Sırası (`FOR UPDATE`):** Yarış durumunu ve deadlock riskini önlemek için tüm tetikleyiciler kilitleri her zaman `intervention_recommendations (FOR UPDATE)` -> `analysis_runs (FOR UPDATE)` -> `system_settings WHERE id = 1 (FOR UPDATE)` sırasıyla alır (`database/07_verify_concurrency.ps1` ile doğrulanmıştır).

---

## 4. Veritabanı Veri Sözlüğü (Özet Tablo Alanları)

> Not: `subscribers` tablosunun 12 CSV sütunu ve zaman penceresi kuralları için `docs/data-dictionary.md` belgesine bakınız.

- **`user_accounts` (`V001`):** `id` (PK), `username` (`UNIQUE`), `display_name`, `role` (`'Sistem Yöneticisi'` | `'Müşteri İlişkileri Yetkilisi'`), `password_hash` (tuzlu özet, >= 20 kr.), `status` (`'active'` | `'inactive'`), `is_protected`, `created_at`, `updated_at`.
- **`system_settings` (`V001`):** `id = 1` (PK), `session_timeout_minutes` (`5..120`), `notifications_enabled`, `budget_mode` (`'per_analysis'` | `'global_pool'`), `global_budget_limit_try`, `global_support_slot_limit`, `global_reserved_budget_try`, `global_reserved_support_slots`, `global_consumed_budget_try`, `global_consumed_support_slots`, `global_remaining_budget_try` (GENERATED), `global_remaining_support_slots` (GENERATED), `default_followup_window_days`, `followup_window_start_rule`, `updated_by_user_id` (FK), `updated_at`.
- **`analysis_runs` (`V002`):** `id` (PK), `run_code` (`UNIQUE`), `dataset_snapshot_id`, `status`, `started_at`, `completed_at`, `elapsed_ms`, `analyzed_subscriber_count`, `churn_model_name`, `churn_model_version`, `laya_model_version`, `selection_algorithm_name` (kanonik algoritma `CHECK`), `selection_algorithm_version`, `initial_budget_try`, `initial_support_slots`, `reserved_budget_try`, `reserved_support_slots`, `consumed_budget_try`, `consumed_support_slots`, `remaining_budget_try` (GENERATED), `remaining_support_slots` (GENERATED), `initiated_by_user_id` (FK), `error_message`.
- **`analysis_results` (`V002`):** `id` (PK), `analysis_run_id` (FK), `subscriber_record_id` (FK), `churn_status`, `churn_probability` (`'failed'` iken `NULL` zorunlu), `risk_level`, `primary_risk_signal`, `risk_signals` (`JSONB`), `churn_error`, `loyalty_status`, `usage_continuity_score`, `usage_continuity_level`, `usage_trend`, `subscription_tenure_days`, `subscription_tenure_level`, `payment_regularity_status`, `payment_regularity_score` (`'Veri yok'` veya `'failed'` iken `NULL` zorunlu), `combined_loyalty_score`, `loyalty_error`, `support_analysis_status`, `support_message_category`, `cancellation_intent`, `laya_confidence_score` (mesaj yoksa veya sınıflandırılamadıysa `NULL` zorunlu), `laya_scores` (`JSONB`), `support_analysis_error`, `created_at`.
- **`intervention_candidates` (`V003`):** `id` (PK), `analysis_run_id` (FK), `subscriber_record_id` (FK), `offer_code` (`'no_intervention'` dâhil), `offer_type`, `is_no_intervention` (GENERATED), `estimated_cost_try` (`>= 0`), `support_slots_required` (`>= 0`), `estimated_retention_lift`, `expected_economic_benefit_try`, `expected_net_benefit_try`, `value_cost_score`, `eligibility_status`, `non_selection_reason`, `created_at`.
- **`intervention_recommendations` (`V003`):** `id` (PK), `analysis_run_id` (FK), `subscriber_record_id` (FK), `subscriber_id` (mantıksal abone kimliği; `UNIQUE (analysis_run_id, subscriber_id)` ve `WHERE is_current = TRUE` kısmi `UNIQUE`), `selected_candidate_id` (bileşik sahiplik FK), `selection_rationale`, `selection_algorithm` (kanonik algoritma `CHECK`), `constraint_affected`, `expected_net_benefit_try`, `allocated_budget_try`, `allocated_support_slots`, `resource_status` (`'none'` | `'reserved'` | `'consumed'` | `'released'`), `has_active_decision`, `is_current`, `superseded_at`, `created_at`.
- **`intervention_decisions` (`V003`):** `id` (PK), `recommendation_id` (FK), `decided_by_user_id` (FK — etkin `Müşteri İlişkileri Yetkilisi`), `decision` (`'approved'` | `'rejected'`), `decision_label` (GENERATED), `decision_reason`, `decided_at`, `is_revoked`, `revoked_at`, `revoked_by_user_id` (FK — etkin `Müşteri İlişkileri Yetkilisi`), `revocation_reason`.
- **`intervention_outcomes` (`V003`):** `id` (PK), `recommendation_id` (FK), `approval_decision_id` (`UNIQUE` FK — aktif onay kararına bağlı), `outcome_status` (`'Geri döndü'` | `'Dönmedi'` | `'Sonuç bekliyor'`), `followup_started_at`, `followup_ends_at`, `resolved_at`, `resubscribed_in_followup`, `followup_window_logins`, `is_simulated_scenario`, `is_active_for_statistics` (onay geri alındığında `FALSE`), `invalidated_at`, `invalidation_reason`, `notes`, `updated_at`.
- **`experiment_runs` & `experiment_results` (`V004`):** `experiment_runs` (`id`, `experiment_code`, `title`, `dataset_name`, `dataset_size`, `random_seed`, `budget_limit_try`, `support_slot_limit`, `experiment_parameters` `JSONB`, `started_at`, `completed_at`, `created_by`); `experiment_results` (`id`, `experiment_run_id`, `algorithm_name`, `algorithm_version`, `scenario_name`, `replication_index`, `dataset_size`, `random_seed`, `run_parameters` `JSONB`, `budget_limit_try`, `support_slot_limit`, `used_budget_try`, `used_support_slots` `NUMERIC(10,2)`, `intervened_subscribers`, `negative_utility_assignments`, `expected_total_net_benefit_try`, `mean_decision_regret_try`, `tail_decision_regret_cvar_try`, `runtime_ms`, `p95_runtime_ms`, `constraint_violation_count`, `solver_status`, `recorded_at`).
