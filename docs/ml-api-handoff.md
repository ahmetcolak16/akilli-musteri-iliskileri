# ML, Laya, Sadakat ve Müdahale API Bütünleştirme Rehberi

**Hazırlayan:** Alp Eren Solak (`feat/ml-analysis`)  
**Hedef Ekip Üyeleri:** Abdulsamet Pamuk (`backend/`), Ahmet Çolak (`frontend/`), Talha Baloğlu (`database/`)  
**İlgili İsterler:** FR-008–FR-015, FR-026–FR-028, FR-032, FR-053, NFR-002, NFR-015, NFR-017, İK-002, İK-003, İK-005

---

## 1. Windows 11 Yerel Kurulum ve Çalıştırma Adımları

```powershell
# 1. Sanal ortamı oluştur ve bağımlılıkları kur
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r ml/requirements.txt

# 2. Veri ve model dosyalarını hazırla
python -m ml.generate_data --seed 42
python -m ml.train_baseline
python -m ml.train_churn

# 3. Laya değerlendirmesi, uçtan uca demo ve Ar-Ge optimizasyon kıyaslaması
python -m ml.evaluate_laya
python -m ml.demo_pipeline
python -m ml.research_benchmark --seed 42

# 4. Tüm otomatik testleri çalıştır
pytest -v
```

> **Not:** İlk çalıştırmada `convaiinnovations/laya-multilingual` (revizyon `1720e3e`) Hugging Face Hub üzerinden indirilir; sonraki çalıştırmalarda yerel önbellekten yüklenir. GPU zorunlu değildir; tüm bileşenler CPU üzerinde çalışır.

---

## 2. FastAPI Arka Uç Çağrı Sözleşmesi (`SubscriberAnalyzer`)

Abdulsamet Pamuk’un `backend/` servisinde doğrulanan CSV satırları (12 sütun sözlüğü listesi) doğrudan `SubscriberAnalyzer` sınıfına verilebilir:

```python
from ml.analyzer import SubscriberAnalyzer

# Uygulama başlangıcında bir kez yüklenir (model ve Laya bellekte tutulur)
# Varsayılan seçim yöntemi: "value_cost_greedy"
# Diğer seçenekler: "legacy_risk_rule", "risk_priority_multi_offer", "nominal_milp"
analyzer = SubscriberAnalyzer(use_laya=True, selection_method="value_cost_greedy")

# CSV içe aktarma sonrası arka plan analiz görevinde:
result = analyzer.analyze_batch(validated_records)
```

- **Girdi Alanları:** `BMT315_Gorev_Plani.md` §2’deki 12 CSV sütunu.
- **Geçersiz Paket Kontrolü:** Tanınmayan `subscription_plan` değerleri sessizce `199 TL` olarak fiyatlandırılmaz; geçersiz veri olarak reddedilir ve müdahale önerisi üretilmez.
- **Senaryo Ekonomisi ve Sentetik Etkililik Ayarları (`ScenarioConstraints`):** `gross_contribution_margin=0.75`, `retention_horizon_months=3.0`, `support_slot_opportunity_cost_try=49.0`, `guided_reengagement_ops_cost_try=2.0` ve değiştirilebilir `effectiveness_priors` sözlüğü parametre olarak geçirilebilir.
- **Sadakat Süresi Kuralı:** `subscription_started_at` yeniden abone olan müşterilerde mevcut kesintisiz ücretli abonelik döneminin başlangıcını gösterdiği için `ml/loyalty.py` bu tarihten itibaren süre hesaplar.
- **Performans (NFR-002):** `subscribers_1000.csv` (1.000 abone, 212 mesaj / 16 benzersiz) CPU üzerinde **`2,153 saniye`** içinde tamamlanır; 212 tamamen benzersiz Türkçe destek mesajlı 1.000 abonelik stres testinde 3 ardışık koşuda **medyan `22,992 saniye`**, **maksimum `23,109 saniye`** ölçülmüştür (sınır: `<= 60 saniye`); değer/maliyet optimizasyonu adımı yalnızca **`~18 ms`** sürmektedir.
- **Ödeme Düzeni Etiketi (`A1`):** `ml/loyalty.py` (`compute_payment_regularity`) kısmi gecikmede SQL sözlüğüyle uyumlu kanonik **`"Kısmen Düzenli"`** değerini üretir (`due=3, late=1` -> `"Kısmen Düzenli"`, puan `66,7`; `due=0` -> `"Veri yok"`, `score=null`; `due=3, late=3` -> `"Düzensiz"`, puan `0,0`). Eski `"Kısmen Gecikmeli"` etiketi demo, 1.000 kayıtlık CSV ve karma 9+1 CSV çıktılarında **0** kez üretilir.
- **Ortak Doğrulayıcı (`A2` — `ml/schema.py`):** `CSV-01`..`CSV-14` kontrollerinin tamamı kapatılmıştır: sıkı `YYYY-MM-DD`, UTC taşma koruması, ASCII INT32 (`<= 2.147.483.647`, 5.000+ basamak taşması `int()` öncesi yakalanır), NUL (`\x00`) reddi, UTF-8 BOM (`utf-8-sig`), boş/yinelenen başlık (`empty_column_headers`, `duplicate_columns`), ortadaki boş satır reddi / sondaki boş satır yok sayma ve tipli `(subscriber_id, date)` benzersizlik anahtarı.
- **Tahmin Güvenilirliği ve Karışık UTC (`A3`):** `ml/churn_service.py` yuvarlama öncesinde sonluluk ve `[0, 1]` aralığını satır bazında doğrular (`NaN`/`inf`/`<0`/`>1` -> `status="failed"`, puanlar `null`; gerçek `0.0` -> `completed`, `"Düşük"`). `ml/features.py` karışık ISO-8601 UTC biçimlerini (`Z` ve `.000Z`) birlikte destekler.
- **Laya Ham Skor Doğrulaması (`A4`):** `ml/laya_classifier.py` eksik, `bool`, `NaN`, sonsuz, negatif ve `1` üstü ham skorları yuvarlama ve ölçeklemeden önce yakalayarak yalnızca ilgili mesajı `"Destek mesajı sınıflandırılamadı"` durumuna çevirir (`laya_scores=null`). Kategori ve iptal niyeti ayrı taşınır; optimizasyon çağrısı sonrasında API sınırında `Evet -> true`, `Hayır -> false`, `Belirlenemedi/null -> null` dönüşümü yapılır.
- **Sonuç Hizalama Garantisi (`A5`):** `SubscriberAnalyzer.analyze_batch` birleştirme (`zip(..., strict=True)`) öncesinde `churn`, `loyalty`, `laya` ve `interventions` uzunluklarını açıkça doğrular; kısa liste sessizce kesilmez (`RuntimeError`). Churn veya sadakat başarısızsa o satırda `has_recommendation=false` zorunludur. `summary.model_info` alanında model adı, sürümü, Laya kimliği ve revizyonu taşınır.
- **Benzersiz Abone ve Mükerrer Tarih Kuralı (`ml/optimizer.py`):** Aynı `subscriber_id` için farklı `snapshot_date` kayıtları geldiğinde tüm geçmiş kayıtlar çıktı dizisinde korunur (`has_recommendation=false`), ancak optimizasyona yalnızca en güncel `snapshot_date` kaydı alınarak abone başına en fazla bir müdahale atanır. Aynı `(subscriber_id, snapshot_date)` ikilisine sahip mükerrer kayıtlar ise kontrollü olarak reddedilir.
- **Geri Kazanılan Kaynakla Elenme Gerekçesi:** Bir abonenin alternatif teklifi elendiğinde veya `constraint_impact` değerlendirildiğinde seçilen teklifin tükettiği bütçe ve destek slotu geri kazanılarak uygunluk kontrolü yapılır; dolayısıyla uygulanabilir olduğu hâlde daha düşük fayda/verimlilik nedeniyle elenen alternatiflere yanlış bütçe/kapasite yetersizliği gerekçesi verilmez.
- **Kanonik Ar-Ge Kıyaslama Komutu:** `python -m ml.research_benchmark --cohorts 5 --n-rows 1000 --replications 15 --planning-scenarios 40 --budget 2500.0 --slots 15 --seed 42` (varsayılan `python -m ml.research_benchmark --seed 42`).
- **Toplu Çıkarım Hizalama Garantisi:** Laya toplu tahmin beklenenden az çıktı döndürse bile tekil yedek çıkarıma düşülür; hiçbir abone düşürülmez, girdi-çıktı sayısı her zaman birebir eşleşir.
- **Sadakat Giriş Doğrulaması:** Geçersiz kayıtlar (ör. `late_payments_last_90d > payments_due_last_90d`) `validate_subscriber_row` ile reddedilir ve sahte puan yerine `loyalty.status = "failed"` döner.

---

## 3. Çıktı JSON Yapısı ve Uç Durum Sözleşmeleri

### 3.1 Normal Akış (`DEMO-003` — Yüksek Riskli ve İptal Sinyalli Abone)

```json
{
  "subscriber_id": "DEMO-003",
  "full_name": "Kerem Aksoy",
  "snapshot_date": "2026-12-07",
  "subscription_plan": "Standard",
  "churn": {
    "status": "completed",
    "churn_probability": 0.6767,
    "risk_level": "Yüksek",
    "risk_signals": [
      "Giriş sıklığı önceki döneme göre belirgin düştü (11 -> 2)",
      "18 gündür aktif oturum yok",
      "Aylık kullanım süresi çok düşük (30 dk)",
      "Son 90 günde 2/3 gecikmiş ödeme"
    ],
    "primary_risk_signal": "Giriş sıklığı önceki döneme göre belirgin düştü (11 -> 2)",
    "error": null
  },
  "loyalty": {
    "status": "completed",
    "error": null,
    "usage_continuity": { "score": 12.8, "level": "Düşük", "trend": "Düşüş" },
    "subscription_tenure": { "days": 189, "months": 6.2, "level": "Yerleşik" },
    "payment_regularity": { "has_data": true, "status": "Düzensiz", "score": 33.3 },
    "combined_loyalty_score": 23.2,
    "plan_priority": { "tier": "Standard", "rank": 2, "label": "Orta Öncelik" }
  },
  "support_message_analysis": {
    "status": "Sınıflandırıldı",
    "category": "İptal Talebi",
    "cancellation_intent": "Evet",
    "rationale": "Mesaj 'İptal Talebi' kategorisinde sınıflandırıldı; iptal niyeti 'Evet' olarak işaretlendi."
  },
  "intervention_recommendation": {
    "has_recommendation": true,
    "offer_code": "flexible_payment_plan",
    "offer_title": "Esnek Ödeme Planı ve Fatura Desteği",
    "estimated_cost_try": 0.0,
    "support_slots_required": 1,
    "support_opportunity_cost_try": 49.0,
    "total_economic_cost_try": 49.0,
    "expected_net_benefit_try": 174.18,
    "subscriber_economic_value_try": 785.25,
    "based_on_signals": [
      "Giriş sıklığı önceki döneme göre belirgin düştü (11 -> 2)",
      "18 gündür aktif oturum yok",
      "Aylık kullanım süresi çok düşük (30 dk)",
      "Son 90 günde 2/3 gecikmiş ödeme",
      "Destek mesajı sınıfı: İptal Talebi",
      "Destek mesajında iptal niyeti tespit edildi",
      "Sadakat süresi: 6 aydır abone (189 gün, Yerleşik)."
    ],
    "rationale": "Yüksek ayrılma riski ve son 90 gündeki ödeme gecikmesi nedeniyle esnek ödeme planı ve fatura desteği önerildi.",
    "selection_method": "value_cost_greedy",
    "constraint_applied": false,
    "constraint_impact": null,
    "evaluated_alternatives": [
      {
        "offer_code": "guided_reengagement",
        "offer_title": "Kişiselleştirilmiş Kullanım Rehberi ve Hatırlatma",
        "estimated_cost_try": 0.0,
        "support_slots_required": 0,
        "expected_net_benefit_try": 40.51,
        "selected": false,
        "elimination_reason": "Seçilen müdahalenin beklenen net faydası veya değer/maliyet verimliliği daha yüksek olduğu için elendi."
      },
      {
        "offer_code": "flexible_payment_plan",
        "offer_title": "Esnek Ödeme Planı ve Fatura Desteği",
        "estimated_cost_try": 0.0,
        "support_slots_required": 1,
        "expected_net_benefit_try": 174.18,
        "selected": true,
        "elimination_reason": null
      }
    ],
    "eliminated_alternatives": [
      {
        "offer_code": "guided_reengagement",
        "offer_title": "Kişiselleştirilmiş Kullanım Rehberi ve Hatırlatma",
        "expected_net_benefit_try": 40.51,
        "estimated_cost_try": 0.0,
        "support_slots_required": 0,
        "elimination_reason": "Seçilen müdahalenin beklenen net faydası veya değer/maliyet verimliliği daha yüksek olduğu için elendi."
      }
    ],
    "message": "Esnek Ödeme Planı ve Fatura Desteği"
  }
}
```

### 3.2 Destek Mesajı Yok Durumu (`FR-012`)

```json
"support_message_analysis": {
  "status": "Destek mesajı yok",
  "category": null,
  "cancellation_intent": null,
  "rationale": "Aboneye ait destek mesajı bulunmuyor.",
  "laya_scores": null,
  "error": null
}
```

### 3.3 Laya Sınıflandırma Hatası Durumu (`§4.2 Tablo 10`)

```json
"support_message_analysis": {
  "status": "Destek mesajı sınıflandırılamadı",
  "category": "Belirlenemedi",
  "cancellation_intent": "Belirlenemedi",
  "rationale": "Destek mesajı sınıflandırma bileşeni geçerli bir sonuç üretemedi.",
  "laya_scores": null,
  "error": "Simüle edilmiş Laya model hatası"
}
```

### 3.4 Geçersiz Veri Hatası Durumu (`churn` ve `loyalty` — `FR-015`, `FR-053`, `NFR-015`)

```json
"churn": {
  "status": "failed",
  "churn_probability": null,
  "risk_level": null,
  "risk_signals": [],
  "primary_risk_signal": null,
  "error": "Geciken ödeme sayısı toplam ödeme sayısını aşamaz."
},
"loyalty": {
  "status": "failed",
  "error": "Geciken ödeme sayısı toplam ödeme sayısını aşamaz.",
  "usage_continuity": null,
  "subscription_tenure": null,
  "payment_regularity": null,
  "combined_loyalty_score": null,
  "scenario_weights_used": null
}
```

### 3.5 Ödeme Yükümlülüğü Sıfır Olan Abone (`payments_due_last_90d = 0`)

```json
"payment_regularity": {
  "has_data": false,
  "status": "Veri yok",
  "score": null,
  "on_time_rate": null,
  "summary": "Son 90 günde ödeme yükümlülüğü bulunmadığından ödeme düzeni değerlendirilemedi."
}
```

### 3.6 Müdahale Önerisi Olmayan Kayıt ve Aday Eşlemesi (`A6`, `FR-032`)

**Örnek Seçilmiş Aday (`DEMO-003` — `value_cost_greedy` / `B3`):**

```json
{
  "subscriber_id": "DEMO-003",
  "offer_code": "flexible_payment_plan",
  "offer_title": "Esnek Ödeme Planı ve Fatura Desteği",
  "estimated_cost_try": 0.0,
  "support_slots_required": 1,
  "expected_economic_benefit_try": 223.18,
  "total_economic_cost_try": 49.0,
  "expected_net_benefit_try": 174.18,
  "selected_candidate": {
    "offer_code": "flexible_payment_plan",
    "offer_title": "Esnek Ödeme Planı ve Fatura Desteği",
    "estimated_cost_try": 0.0,
    "support_slots_required": 1,
    "estimated_retention_lift": 0.2842,
    "expected_retention_gain": 0.2842,
    "expected_economic_benefit_try": 223.18,
    "total_economic_cost_try": 49.0,
    "expected_net_benefit_try": 174.18
  }
}
```

**Örnek Önerisiz Kayıt (`DEMO-006`):**

```json
"intervention_recommendation": {
  "has_recommendation": false,
  "offer_code": null,
  "offer_title": null,
  "estimated_cost_try": 0.0,
  "support_slots_required": 0,
  "support_opportunity_cost_try": 0.0,
  "total_economic_cost_try": 0.0,
  "expected_economic_benefit_try": 0.0,
  "expected_net_benefit_try": 0.0,
  "subscriber_economic_value_try": 1347.75,
  "based_on_signals": [],
  "rationale": "Uygun alternatiflerin beklenen net ekonomik faydası pozitif olmadığı için müdahale önerilmedi.",
  "selection_method": "value_cost_greedy",
  "constraint_applied": false,
  "constraint_impact": null,
  "evaluated_alternatives": [],
  "eliminated_alternatives": [],
  "message": "Uygun alternatiflerin beklenen net ekonomik faydası pozitif olmadığı için müdahale önerilmedi."
}
```

> **Not:** `guided_reengagement` (`estimated_cost_try=0.0`, `support_slots_required=0`) bütçe/kapasite tüketmese de **`has_recommendation=true`** olan gerçek bir müdahale teklifidir ve onay/ret akışına tabidir.

**V003 SQL Eşleme Özeti (`intervention_candidates` / `intervention_recommendations`):**

| ML Alanı | SQL Sütunu | Anlam |
|---|---|---|
| `offer_code` / `offer_title` | `offer_code` / `offer_type` (katalog eşlemesi) | Kararlı kod ve görünen başlık |
| `estimated_cost_try` | `estimated_cost_try` / `allocated_budget_try` | Doğrudan nakit bütçe maliyeti (TRY) |
| `support_slots_required` | `support_slots_required` / `allocated_support_slots` | Destek kapasitesi |
| `estimated_retention_lift` (`expected_retention_gain`) | `estimated_retention_lift` | Beklenen elde tutma artışı (`0–1`) |
| `expected_economic_benefit_try` | `expected_economic_benefit_try` | **Brüt** beklenen ekonomik fayda (`round(delta_r * V, 2)`) |
| `expected_net_benefit_try` | `expected_net_benefit_try` | **Net** fayda (`expected_economic_benefit_try - total_economic_cost_try`) |
| `rationale` / `selection_method` / `constraint_applied` | `selection_rationale` / `selection_algorithm` / `constraint_affected` | Seçim açıklaması, algoritma (`value_cost_greedy`) ve kısıt etkisi |

### 3.7 Toplu Özet Alanları (`demo_small_summary.budget_and_capacity`)

```json
"budget_and_capacity": {
  "selection_method": "value_cost_greedy",
  "max_budget_try": 2500.0,
  "used_budget_try": 0.0,
  "remaining_budget_try": 2500.0,
  "max_support_slots": 15,
  "used_support_slots": 8,
  "remaining_support_slots": 7,
  "downgraded_due_to_constraints": 0,
  "total_expected_net_benefit_try": 1091.31,
  "skipped_negative_net_benefit_count": 2,
  "no_eligible_offer_count": 6,
  "duplicate_snapshot_rejected_count": 0,
  "historical_snapshots_skipped_count": 0,
  "constraint_violations": 0,
  "duplicate_subscriber_violation": 0,
  "negative_utility_assignments": 0,
  "solve_ms": 0.98
}
```

---

## 4. Demo Müdahale Sonuçları (`data/examples/demo_intervention_outcomes.json`)

- **İK-005 Kuralı:** `churned_next_30d` (eğitim etiketi), `officer_decision` (`Onaylandı` / `Reddedildi`) ve `scenario_outcome` (`Geri döndü` / `Dönmedi` / `Sonuç bekliyor`) birbirinden bağımsız alanlardır.
- Takip penceresinin başlangıç kuralı (`followup_window_start_rule`) ve süresi (`followup_window_days`) ekip kararı ile kesinleştirilmek üzere hem `ScenarioConstraints` içinde hem `demo_intervention_outcomes.json` `scenario_settings` bölümünde `null` / değiştirilebilir parametre (`configurable: true`) olarak bırakılmıştır.
- Aynı teklif türünde (`Özel Tutundurma İndirimi (%20 - 1 Ay)`) hem ayrılıp takip içinde yeniden abone olarak `Geri döndü` (`DEMO-012`) hem `Dönmedi` (`DEMO-017`) sonucu gösterilmiştir.
