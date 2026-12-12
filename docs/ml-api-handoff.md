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

# 3. Laya değerlendirmesi ve uçtan uca demo + 1.000 kayıt ölçümü
python -m ml.evaluate_laya
python -m ml.demo_pipeline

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
analyzer = SubscriberAnalyzer(use_laya=True)

# CSV içe aktarma sonrası arka plan analiz görevinde:
result = analyzer.analyze_batch(validated_records)
```

- **Girdi Alanları:** `BMT315_Gorev_Plani.md` §2’deki 12 CSV sütunu.
- **Sadakat Süresi Kuralı:** `subscription_started_at` yeniden abone olan müşterilerde mevcut kesintisiz ücretli abonelik döneminin başlangıcını gösterdiği için `ml/loyalty.py` bu tarihten itibaren süre hesaplar.
- **Performans (NFR-002):** `subscribers_1000.csv` (1.000 abone, 212 destek mesajı) CPU üzerinde **`3,982 saniye`** içinde tamamlanır (sınır: `<= 60 saniye`).

---

## 3. Çıktı JSON Yapısı ve Uç Durum Sözleşmeleri

### 3.1 Normal Akış (`DEMO-001`)

```json
{
  "subscriber_id": "DEMO-001",
  "full_name": "Deniz Örnek",
  "snapshot_date": "2026-12-07",
  "subscription_plan": "Premium",
  "churn": {
    "status": "completed",
    "churn_probability": 0.684,
    "risk_level": "Orta",
    "risk_signals": [
      "Giriş sıklığı önceki döneme göre belirgin düştü (14 -> 1)",
      "14 gündür aktif oturum yok",
      "Aylık kullanım süresi çok düşük (18 dk)",
      "Son 90 günde 1/3 gecikmiş ödeme"
    ],
    "primary_risk_signal": "Giriş sıklığı önceki döneme göre belirgin düştü (14 -> 1)",
    "error": null
  },
  "loyalty": {
    "usage_continuity": { "score": 6.3, "level": "Düşük", "trend": "Düşüş" },
    "subscription_tenure": { "days": 272, "months": 8.9, "level": "Yerleşik" },
    "payment_regularity": { "has_data": true, "status": "Kısmen Gecikmeli", "score": 66.7 },
    "combined_loyalty_score": 35.2,
    "plan_priority": { "tier": "Premium", "rank": 3, "label": "Yüksek Öncelik" }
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
    "constraint_applied": false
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

### 3.4 Risk Modeli Hatası Durumu (`FR-015`, `FR-053`, `NFR-015`)

```json
"churn": {
  "status": "failed",
  "churn_probability": null,
  "risk_level": null,
  "risk_signals": [],
  "primary_risk_signal": null,
  "error": "Geciken ödeme sayısı toplam ödeme sayısını aşamaz."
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

### 3.6 Müdahale Önerisi Olmayan Düşük Riskli Abone (`FR-032`)

```json
"intervention_recommendation": {
  "has_recommendation": false,
  "offer_code": null,
  "offer_title": null,
  "estimated_cost_try": 0.0,
  "support_slots_required": 0,
  "message": "Bu abone için müdahale önerisi bulunmuyor."
}
```

---

## 4. Demo Müdahale Sonuçları (`data/examples/demo_intervention_outcomes.json`)

- **İK-005 Kuralı:** `churned_next_30d` (eğitim etiketi), `officer_decision` (`Onaylandı` / `Reddedildi`) ve `scenario_outcome` (`Geri döndü` / `Dönmedi` / `Sonuç bekliyor`) birbirinden bağımsız alanlardır.
- Takip penceresinin başlangıç kuralı ve uzunluğu `scenario_settings` altında değiştirilebilir senaryo ayarları olarak saklanır.
- Aynı teklif türünde (`Özel Tutundurma İndirimi (%20 - 1 Ay)`) hem ayrılıp takip içinde yeniden abone olarak `Geri döndü` (`DEMO-012`) hem `Dönmedi` (`DEMO-017`) sonucu gösterilmiştir.
