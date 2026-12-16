# Veritabanı ER Diyagramı, Tablo İlişkileri ve Veri Sözlüğü

**Proje:** BMT-315 Akıllı Müşteri İlişkileri — Web Tabanlı Müşteri Analizi ve Karar Destek Sistemi  
**Sorumlu:** Talha Baloğlu (`feat/db-schema`)  
**Veritabanı Motoru:** PostgreSQL 16 (`UTF8`), uygulama rolü `akilli_musteri_app`  
**İlgili Dosyalar:** `database/01_schema.sql`, `database/02_app_role.sql`, `database/migrations/V001..V004`, `docs/data-dictionary.md`

---

## 1. Güncel Varlık-İlişki (ER) Diyagramı

Mevcut `subscribers` tablosu korunarak sürümlendirilmiş migration dosyalarıyla (`V001`–`V004`) genişletilen PostgreSQL veri modeli toplam **12 tablodan** (11 iş tablosu + `schema_migrations`) oluşur:

```mermaid
erDiagram
    subscribers ||--o{ analysis_results : "analiz edilir (subscriber_record_id)"
    analysis_runs ||--o{ analysis_results : "üretir (analysis_run_id)"
    analysis_results ||--o{ intervention_candidates : "alternatifler (run_id, subscriber_record_id)"
    intervention_candidates ||--o| intervention_recommendations : "seçilir (id, run_id, subscriber_record_id)"
    analysis_runs ||--o{ intervention_recommendations : "kapsar (analysis_run_id)"
    subscribers ||--o{ intervention_recommendations : "önerilir (subscriber_record_id)"
    intervention_recommendations ||--o{ intervention_decisions : "karar geçmişi (recommendation_id)"
    intervention_recommendations ||--o| intervention_outcomes : "takip sonucu (recommendation_id)"
    user_accounts ||--o{ analysis_runs : "başlatır (initiated_by_user_id)"
    user_accounts ||--o{ intervention_decisions : "karar verir / geri alır"
    user_accounts ||--o{ system_settings : "günceller (updated_by_user_id)"
    experiment_runs ||--o{ experiment_results : "karşılaştırır (experiment_run_id)"

    subscribers {
        bigint id PK
        text subscriber_id UK "snapshot_date ile UNIQUE"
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
        text selection_algorithm_name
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
        bigint selected_candidate_id FK
        text selection_rationale
        text selection_algorithm
        boolean constraint_affected
        numeric expected_net_benefit_try
        numeric allocated_budget_try
        int allocated_support_slots
        text resource_status "none | reserved | consumed | released"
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
        bigint recommendation_id FK, UK
        text outcome_status "Geri döndü | Dönmedi | Sonuç bekliyor"
        timestamptz followup_started_at
        timestamptz followup_ends_at
        timestamptz resolved_at
        boolean resubscribed_in_followup
        int followup_window_logins
        boolean is_simulated_scenario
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
        numeric expected_total_net_benefit_try
        numeric mean_decision_regret_try
        numeric tail_decision_regret_cvar_try
        numeric runtime_ms
        int constraint_violation_count
        text solver_status
    }
```

---

## 2. Tablo İlişkileri, Sahiplik Kısıtları ve En Az Yetki Matrisi

### 2.1 Kritik İlişkisel Güvenceler

1. **Aynı veri setinin farklı algoritmalarla tekrar analizi:** `analysis_results` tablosunda benzersizlik `(analysis_run_id, subscriber_record_id)` çiftindedir. Aynı abone kaydı farklı `analysis_runs` çalışmalarında tekrar değerlendirilebilir ve önceki analiz sonuçları silinmez.
2. **Başka aboneye veya başka analize ait alternatifin seçilememesi:** `intervention_candidates` tablosunda `UNIQUE (id, analysis_run_id, subscriber_record_id)` anahtarı tanımlanmış; `intervention_recommendations` tablosunda ise `FOREIGN KEY (selected_candidate_id, analysis_run_id, subscriber_record_id)` bileşik yabancı anahtarı kurulmuştur. Böylece A abonesine ait alternatifin B abonesi için seçilmesi veya eski analize ait bir alternatifin yeni analizde seçilmesi doğrudan PostgreSQL motoru tarafından `foreign_key_violation` ile engellenir.
3. **Analiz başına abone başına en fazla tek müdahale önerisi:** `intervention_recommendations` üzerindeki `UNIQUE (analysis_run_id, subscriber_record_id)` kısıtı her analizde bir aboneye en fazla bir müdahale seçilmesini garanti eder.
4. **Tek aktif öneri ve güncellik koruması:** `uq_recommendations_current_per_record` kısmi benzersiz dizini (`WHERE is_current = TRUE`) ve `trg_recommendations_before_insert` tetikleyicisi, abone yeniden analiz edildiğinde eski öneriyi silmeden otomatik olarak `is_current = FALSE` yapar, `superseded_at` zamanını yazar ve onaylanmamış rezerve kaynakları serbest bırakır. Güncelliğini yitirmiş (`is_current = FALSE`) önerilerin onaylanması veya reddedilmesi veritabanı seviyesinde engellenir.
5. **Çift onay engeli ve karar geçmişinin korunması:** `uq_decisions_one_active_per_recommendation` kısmi benzersiz dizini (`WHERE is_revoked = FALSE`) aynı öneriye iki aktif karar verilmesini önler. Karar geri alındığında satır silinmez; `is_revoked = TRUE`, `revoked_at`, `revoked_by_user_id` ve `revocation_reason` alanlarıyla geçmiş korunur.

### 2.2 `akilli_musteri_app` Uygulama Hesabı Yetki Matrisi (En Az Yetki İlkesi)

`02_app_role.sql` içinde `ALTER DEFAULT PRIVILEGES` yalnızca `SELECT` olarak daraltılmıştır; yeni oluşturulan tablolara otomatik `INSERT`, `UPDATE` veya `DELETE` yetkisi sızmaz. Her tablonun yetkisi kendi migration dosyasında açıkça tanımlanmıştır:

| Tablo | Migration | `akilli_musteri_app` İzinleri | `DELETE` İzni | Gerekçe |
|---|---|---|---|---|
| `subscribers` | `01_schema.sql` | `SELECT, INSERT, UPDATE, DELETE` | Var (`ON DELETE RESTRICT` korumalı) | Analiz ilişkisi bulunmayan yükleme düzeltmelerine izin verir; ilişkili abone silinemez |
| `schema_migrations` | `V001` | `SELECT` | **Yok** | Şema sürüm geçmişi uygulama tarafından değiştirilemez |
| `user_accounts` | `V001` | `SELECT, INSERT, UPDATE` | **Yok** | Kullanıcılar silinmez; `status = 'inactive'` ile pasife alınır |
| `system_settings` | `V001` | `SELECT, INSERT, UPDATE` | **Yok** | Tek satırlı (`id = 1`) sistem yapılandırması silinemez |
| `analysis_runs` | `V002` | `SELECT, INSERT, UPDATE` | **Yok** | Geçmiş analiz çalışmalarının koşulları ve bütçe izi silinemez |
| `analysis_results` | `V002` | `SELECT, INSERT` | **Yok** (`UPDATE` de yok) | Üretilen analiz çıktıları değiştirilemez (salt-eklenir) |
| `intervention_candidates` | `V003` | `SELECT, INSERT` | **Yok** (`UPDATE` de yok) | Değerlendirilen müdahale alternatifleri değiştirilemez |
| `intervention_recommendations` | `V003` | `SELECT, INSERT, UPDATE` | **Yok** | Yalnızca `is_current`, `superseded_at`, `resource_status` tetikleyiciyle güncellenir; kimlik/tutar alanları kilitlidir |
| `intervention_decisions` | `V003` | `SELECT, INSERT, UPDATE` | **Yok** | Karar geçmişi silinemez; `UPDATE` yalnızca `is_revoked = TRUE` geçişine izin verir |
| `intervention_outcomes` | `V003` | `SELECT, INSERT, UPDATE` | **Yok** | Takip durumu (`Sonuç bekliyor` -> `Geri döndü` / `Dönmedi`) güncellenir, kayıt silinmez |
| `experiment_runs` | `V004` | `SELECT, INSERT, UPDATE` | **Yok** | Ar-Ge deney üst verisi (`completed_at`) tamamlanır, silinmez |
| `experiment_results` | `V004` | `SELECT, INSERT` | **Yok** (`UPDATE` de yok) | Ar-Ge algoritma karşılaştırma metrikleri salt-eklenir (`append-only`) korunur |

---

## 3. Bütçe, Destek Kapasitesi ve Eşzamanlılık (Transaction & Kilitleme) Tasarımı

1. **Ayrılan (`reserved`) ve Kullanılan (`consumed`) Kaynak Ayrımı:**
   - Hem `analysis_runs` hem de `system_settings` tablolarında öneri aşamasında ayrılan kaynaklar (`reserved_budget_try`, `reserved_support_slots`) ile Müşteri İlişkileri Yetkilisi onayladığında fiilen kullanılan kaynaklar (`consumed_budget_try`, `consumed_support_slots`) ayrı sütunlarda tutulur.
   - Kalan kaynaklar `GENERATED ALWAYS AS (initial - reserved - consumed) STORED` olarak otomatik hesaplanır ve `reserved + consumed <= initial` `CHECK` kısıtıyla korunur.
2. **Kaynak Yaşam Döngüsü (`resource_status`):**
   - `none`: Maliyet ve kapasitesi `0` olan `no_intervention` önerisi.
   - `reserved`: Öneri oluşturulduğunda kaynak ayrıldı, yetkili kararı bekleniyor.
   - `consumed`: Yetkili öneriyi onayladı (`reserved` düşüldü, `consumed` artırıldı; çift kaynak tüketimi olmaz).
   - `released`: Öneri reddedildi, yeni bir analizle güncelliğini yitirdi (`superseded`) veya onay kararı geri alındı (`is_revoked = TRUE`); kaynak kalan havuza iade edildi.
3. **Analiz Bazlı (`per_analysis`) ve Ortak Havuz (`global_pool`) Modları + Satır Kilitleme (`FOR UPDATE`):**
   - `system_settings.budget_mode = 'per_analysis'` (varsayılan) iken her analiz kendi `initial_budget_try` ve `initial_support_slots` sınırları içinde korunur.
   - `system_settings.budget_mode = 'global_pool'` seçildiğinde tüm analizler ve eşzamanlı yetkili onayları ortak sistem bütçesini (`global_budget_limit_try`, `global_support_slot_limit`) paylaşır.
   - Eşzamanlı işlemlerde yarış durumunu (race condition) ve kilitlenmeyi (deadlock) önlemek için tüm tetikleyiciler satır kilitlerini her zaman **aynı deterministik sırayla** alır:  
     `intervention_recommendations (FOR UPDATE)` -> `analysis_runs (FOR UPDATE)` -> `system_settings WHERE id = 1 (FOR UPDATE)`.

---

## 4. Veritabanı Veri Sözlüğü

> Not: `subscribers` tablosunun 12 CSV sütunu ve zaman penceresi kuralları için ayrıca `docs/data-dictionary.md` belgesine bakınız.

### 4.1 `user_accounts` (`V001`)

| Sütun | Tip | Zorunlu | Kısıt / İş Kuralı |
|---|---|---|---|
| `id` | `BIGINT IDENTITY` | Evet (PK) | Otomatik artan kullanıcı kimliği |
| `username` | `TEXT` | Evet (`UNIQUE`) | Boş olamaz (`admin`, `yetkili` vb.) |
| `display_name` | `TEXT` | Evet | Arayüzde görünen ad soyad |
| `role` | `TEXT` | Evet | `'Sistem Yöneticisi'` veya `'Müşteri İlişkileri Yetkilisi'` |
| `password_hash` | `TEXT` | Evet | En az 20 karakterli tuzlu parola özeti; düz metin parola tutulmaz (NFR-022) |
| `status` | `TEXT` | Evet | `'active'` veya `'inactive'` |
| `is_protected` | `BOOLEAN` | Evet | `TRUE` olan birincil yönetici hesabı `'inactive'` yapılamaz |
| `created_at`, `updated_at` | `TIMESTAMPTZ` | Evet | Oluşturulma ve son güncelleme zamanları |

### 4.2 `system_settings` (`V001`)

| Sütun | Tip | Zorunlu | Kısıt / İş Kuralı |
|---|---|---|---|
| `id` | `INTEGER` | Evet (PK) | `CHECK (id = 1)` ile tek satırlı (singleton) ayar kaydı |
| `session_timeout_minutes` | `INTEGER` | Evet | `BETWEEN 5 AND 120` dakika (varsayılan `30`) |
| `notifications_enabled` | `BOOLEAN` | Evet | Bildirim anahtarı (varsayılan `TRUE`) |
| `budget_mode` | `TEXT` | Evet | `'per_analysis'` veya `'global_pool'` |
| `global_budget_limit_try` | `NUMERIC(12,2)` | Evet | `>= 0` (varsayılan `2500.00`) |
| `global_support_slot_limit` | `INTEGER` | Evet | `>= 0` (varsayılan `15`) |
| `global_reserved_budget_try` | `NUMERIC(12,2)` | Evet | `>= 0`; onay bekleyen önerilerin ortak bütçe rezervasyonu |
| `global_reserved_support_slots` | `INTEGER` | Evet | `>= 0`; onay bekleyen önerilerin ortak slot rezervasyonu |
| `global_consumed_budget_try` | `NUMERIC(12,2)` | Evet | `>= 0`; onaylanmış müdahalelerin kullandığı ortak bütçe |
| `global_consumed_support_slots` | `INTEGER` | Evet | `>= 0`; onaylanmış müdahalelerin kullandığı ortak slot |
| `global_remaining_budget_try` | `NUMERIC(12,2)` | Otomatik | `GENERATED ALWAYS AS (limit - reserved - consumed) STORED` |
| `global_remaining_support_slots` | `INTEGER` | Otomatik | `GENERATED ALWAYS AS (limit - reserved - consumed) STORED` |
| `default_followup_window_days` | `INTEGER` | Hayır | Varsa `> 0` (varsayılan takip penceresi gün sayısı) |
| `followup_window_start_rule` | `TEXT` | Hayır | Takip başlangıç kuralı açıklaması |
| `updated_by_user_id` | `BIGINT` | Hayır (FK) | `user_accounts(id)` referansı |

### 4.3 `analysis_runs` (`V002`)

| Sütun | Tip | Zorunlu | Kısıt / İş Kuralı |
|---|---|---|---|
| `id` | `BIGINT IDENTITY` | Evet (PK) | Analiz kimliği |
| `run_code` | `TEXT` | Hayır (`UNIQUE`) | Okunabilir analiz kodu (ör. `RUN-2026-001`) |
| `dataset_snapshot_id` | `TEXT` | Evet | Veri kümesi / anlık görüntü kimliği |
| `status` | `TEXT` | Evet | `'pending'`, `'running'`, `'completed'`, `'completed_with_errors'`, `'failed'` |
| `started_at`, `completed_at` | `TIMESTAMPTZ` | `started_at` Evet | `completed_at >= started_at` |
| `elapsed_ms` | `INTEGER` | Hayır | `>= 0`; toplam işlem süresi (ms) |
| `analyzed_subscriber_count` | `INTEGER` | Evet | `>= 0`; analiz edilen abone sayısı |
| `churn_model_name`, `churn_model_version` | `TEXT` | Evet | Kullanılan ayrılma tahmin modeli ve sürümü |
| `laya_model_version` | `TEXT` | Hayır | Laya sınıflandırıcı sürümü |
| `selection_algorithm_name`, `selection_algorithm_version` | `TEXT` | Evet | Müdahale seçim algoritması ve sürümü (ör. `value_cost_ranking`, `1.1.0`) |
| `initial_budget_try` | `NUMERIC(12,2)` | Evet | `>= 0`; başlangıç bütçesi (TL) |
| `initial_support_slots` | `INTEGER` | Evet | `>= 0`; kullanılabilir destek kapasitesi |
| `reserved_budget_try`, `reserved_support_slots` | `NUMERIC` / `INT` | Evet | `>= 0`; öneriler için ayrılan bütçe ve kapasite |
| `consumed_budget_try`, `consumed_support_slots` | `NUMERIC` / `INT` | Evet | `>= 0`; yetkili onayıyla fiilen kullanılan bütçe ve kapasite |
| `remaining_budget_try`, `remaining_support_slots` | `NUMERIC` / `INT` | Otomatik | `GENERATED ALWAYS AS (initial - reserved - consumed) STORED`; `reserved + consumed <= initial` |
| `initiated_by_user_id` | `BIGINT` | Hayır (FK) | Analizi başlatan kullanıcı (`user_accounts.id`) |
| `error_message` | `TEXT` | Hayır | Hata durumunda özet hata iletisi |

### 4.4 `analysis_results` (`V002`) — `NULL` vs `0` Korumalı

| Sütun | Tip | Zorunlu | Kısıt / İş Kuralı |
|---|---|---|---|
| `id` | `BIGINT IDENTITY` | Evet (PK) | Sonuç kimliği |
| `analysis_run_id` | `BIGINT` | Evet (FK) | `analysis_runs(id)` (`ON DELETE RESTRICT`) |
| `subscriber_record_id` | `BIGINT` | Evet (FK) | `subscribers(id)` (`ON DELETE RESTRICT`); `(analysis_run_id, subscriber_record_id)` `UNIQUE` |
| `churn_status` | `TEXT` | Evet | `'completed'` veya `'failed'` |
| `churn_probability` | `NUMERIC(6,5)` | Koşullu | `'completed'` iken `0..1` zorunlu; `'failed'` iken **`NULL` zorunlu** (asla sahte `0` yazılmaz) |
| `risk_level` | `TEXT` | Koşullu | `'Düşük'`, `'Orta'`, `'Yüksek'`; `'failed'` iken `NULL` |
| `primary_risk_signal`, `risk_signals`, `churn_error` | `TEXT` / `JSONB` | Koşullu | `'failed'` iken `churn_error` dolu olmak zorundadır |
| `loyalty_status` | `TEXT` | Evet | `'completed'` veya `'failed'` |
| `usage_continuity_score`, `usage_continuity_level`, `usage_trend` | `NUMERIC(5,2)` / `TEXT` | Koşullu | `0..100`; `'Düşük'|'Orta'|'Yüksek'`; `'Hareketsiz'|'Düşüş'|'İstikrarlı'|'Artış'` (`'failed'` iken `NULL`) |
| `subscription_tenure_days`, `subscription_tenure_level` | `INTEGER` / `TEXT` | Koşullu | `>= 0` gün; `'Yeni'|'Gelişen'|'Yerleşik'|'Uzun Süreli'` (`'failed'` iken `NULL`) |
| `payment_regularity_status` | `TEXT` | Koşullu | `'Düzenli'`, `'Kısmen Düzenli'`, `'Düzensiz'`, `'Veri yok'` |
| `payment_regularity_score` | `NUMERIC(5,2)` | Koşullu | `0..100`; **`'Veri yok'` veya `'failed'` iken `NULL` zorunlu** (tüm ödemeleri geciken gerçek `0.00` aboneden ayrılır) |
| `combined_loyalty_score`, `loyalty_error` | `NUMERIC(5,2)` / `TEXT` | Koşullu | `0..100`; `'failed'` iken puan `NULL`, `loyalty_error` dolu |
| `support_analysis_status` | `TEXT` | Evet | `'Sınıflandırıldı'`, `'Destek mesajı yok'`, `'Destek mesajı sınıflandırılamadı'` |
| `support_message_category` | `TEXT` | Koşullu | `'Ödeme'`, `'Teknik Sorun'`, `'İptal Talebi'`, `'Diğer'` (hata durumunda `'Belirlenemedi'`, mesaj yoksa `NULL`) |
| `cancellation_intent` | `TEXT` | Koşullu | `'Evet'`, `'Hayır'` (hata durumunda `'Belirlenemedi'`, mesaj yoksa `NULL`) |
| `laya_confidence_score` | `NUMERIC(6,5)` | Koşullu | Yalnızca `'Sınıflandırıldı'` iken `0..1`; **mesaj yoksa veya Laya hata verdiyse `NULL` zorunlu** |
| `laya_scores`, `support_analysis_error` | `JSONB` / `TEXT` | Koşullu | `'Destek mesajı sınıflandırılamadı'` iken `support_analysis_error` dolu olmalıdır |

### 4.5 `intervention_candidates` (`V003`)

| Sütun | Tip | Zorunlu | Kısıt / İş Kuralı |
|---|---|---|---|
| `id` | `BIGINT IDENTITY` | Evet (PK) | Alternatif kimliği |
| `analysis_run_id`, `subscriber_record_id` | `BIGINT` | Evet (FK) | `analysis_results(analysis_run_id, subscriber_record_id)` bileşik FK |
| `offer_code` | `TEXT` | Evet | Müdahale kodu (`'no_intervention'` müdahalesizlik seçeneği dâhil); `(run, subscriber, offer_code)` `UNIQUE` |
| `offer_type` | `TEXT` | Evet | Müdahale türü / açıklaması |
| `is_no_intervention` | `BOOLEAN` | Otomatik | `GENERATED ALWAYS AS (offer_code = 'no_intervention') STORED` |
| `estimated_cost_try` | `NUMERIC(12,2)` | Evet | `>= 0` (`no_intervention` için `= 0`) |
| `support_slots_required` | `INTEGER` | Evet | `>= 0` (`no_intervention` için `= 0`) |
| `estimated_retention_lift` | `NUMERIC(6,5)` | Hayır | `0..1` arası tahmini elde tutma etkisi |
| `expected_economic_benefit_try` | `NUMERIC(12,2)` | Evet | `>= 0` beklenen brüt ekonomik fayda (`no_intervention` için `= 0`) |
| `expected_net_benefit_try` | `NUMERIC(12,2)` | Evet | Beklenen net ekonomik fayda (`no_intervention` için `= 0`) |
| `value_cost_score` | `NUMERIC(12,4)` | Hayır | Değer/maliyet sıralama puanı |
| `eligibility_status` | `TEXT` | Evet | `'eligible'`, `'ineligible'`, `'filtered_by_constraint'` |
| `non_selection_reason` | `TEXT` | Hayır | Seçilmeme veya elenme gerekçesi |

### 4.6 `intervention_recommendations` (`V003`)

| Sütun | Tip | Zorunlu | Kısıt / İş Kuralı |
|---|---|---|---|
| `id` | `BIGINT IDENTITY` | Evet (PK) | Öneri kimliği |
| `analysis_run_id`, `subscriber_record_id` | `BIGINT` | Evet | `UNIQUE (analysis_run_id, subscriber_record_id)` — analiz başına abone başına en fazla 1 öneri |
| `selected_candidate_id` | `BIGINT` | Evet (FK) | `(selected_candidate_id, analysis_run_id, subscriber_record_id)` bileşik FK ile sahiplik güvencesi |
| `selection_rationale` | `TEXT` | Evet | Seçim gerekçesi |
| `selection_algorithm` | `TEXT` | Evet | Seçimi yapan algoritma adı |
| `constraint_affected` | `BOOLEAN` | Evet | Bütçe veya kapasite kısıtının seçimi etkileyip etkilemediği |
| `expected_net_benefit_try` | `NUMERIC(12,2)` | Evet | Beklenen net fayda (TL) |
| `allocated_budget_try`, `allocated_support_slots` | `NUMERIC` / `INT` | Otomatik | Seçilen alternatifin maliyet ve slot değerlerinden tetikleyiciyle atanır (`>= 0`) |
| `resource_status` | `TEXT` | Evet | `'none'`, `'reserved'`, `'consumed'`, `'released'` |
| `is_current`, `superseded_at` | `BOOLEAN` / `TIMESTAMPTZ` | Evet / Koşullu | Güncellik durumu; abone tekrar analiz edildiğinde `is_current = FALSE` ve `superseded_at` dolar |

### 4.7 `intervention_decisions` ve `intervention_outcomes` (`V003`)

- **`intervention_decisions`:** `id`, `recommendation_id` (FK), `decided_by_user_id` (FK — yalnızca aktif `'Müşteri İlişkileri Yetkilisi'`), `decision` (`'approved'` | `'rejected'`), `decision_label` (`'Onaylandı'` | `'Reddedildi'`), `decision_reason`, `decided_at`, `is_revoked`, `revoked_at`, `revoked_by_user_id`, `revocation_reason`.
- **`intervention_outcomes`:** `id`, `recommendation_id` (`UNIQUE` FK), `outcome_status` (`'Geri döndü'` | `'Dönmedi'` | `'Sonuç bekliyor'`), `followup_started_at`, `followup_ends_at`, `resolved_at`, `resubscribed_in_followup`, `followup_window_logins`, `is_simulated_scenario`, `notes`, `updated_at`.

### 4.8 `experiment_runs` ve `experiment_results` (`V004`)

- **`experiment_runs`:** `id`, `experiment_code` (`UNIQUE`), `title`, `dataset_name`, `dataset_size` (`> 0`), `random_seed`, `budget_limit_try` (`>= 0`), `support_slot_limit` (`>= 0`), `experiment_parameters` (`JSONB`), `started_at`, `completed_at`, `created_by`.
- **`experiment_results`:** `id`, `experiment_run_id` (FK), `algorithm_name` (`'no_intervention'`, `'current_rule_engine'`, `'risk_priority_rules'`, `'value_cost_ranking'`, `'nominal_milp'`, `'robust_optimization'`, `'cvar_optimization'`), `algorithm_version`, `scenario_name`, `replication_index`, `dataset_size`, `random_seed`, `run_parameters` (`JSONB`), `budget_limit_try`, `support_slot_limit`, `expected_total_net_benefit_try`, `mean_decision_regret_try`, `tail_decision_regret_cvar_try`, `runtime_ms`, `constraint_violation_count`, `solver_status` (`'optimal'`, `'feasible'`, `'heuristic_completed'`, `'timeout'`, `'infeasible'`, `'failed'`), `recorded_at`.

---

## 5. Ekip İçi Bütünleştirme Notları (Alp & Abdulsamet ile Netleştirme Noktaları)

1. **Bütçe modu seçimi (`system_settings.budget_mode`):** Şema hem analiz bazlı bütçeyi (`'per_analysis'`, varsayılan) hem de sistem genelinde ortak bütçe havuzunu (`'global_pool'`, `SELECT ... FOR UPDATE` satır kilitli) yerel olarak desteklemektedir. FastAPI sistem ayarları uç noktasından ek şema değişikliğine gerek kalmadan değiştirilebilir.
2. **Alp'in çok seçenekli müdahale çıktısı (`intervention_candidates`):** `offer_code` alanı metin tabanlı (`TEXT`) bırakıldığı için Alp'in `ml/interventions.py` içinde üreteceği tüm teklif kodlarını ve `'no_intervention'` seçeneğini doğrudan kabul eder.
