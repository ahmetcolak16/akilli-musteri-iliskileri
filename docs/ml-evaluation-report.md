# Müşteri Kaybı (Churn), Sadakat, Laya ve Müdahale Değerlendirme Raporu

**Proje:** BMT-315 Akıllı Müşteri İlişkileri  
**Sorumlu:** Alp Eren Solak (`feat/ml-analysis`)  
**Ortam:** Windows 11 (64 bit), Python 3.14.7, `scikit-learn==1.9.1`, `xgboost==3.4.1`, `laya==0.4.34`, `convaiinnovations/laya-multilingual` (revizyon `1720e3e`, CPU)  
**İlgili İsterler:** NFR-002, NFR-016, NFR-017, NFR-018, NFR-020, İK-001, İK-002, İK-003, İK-005, §6.3

---

## 1. Sentetik Veri ve Abone Bazlı Bölümleme Özeti

- **Rastgelelik Tohumu (`--seed`):** `42`
- **Eğitim/Değerlendirme Veri Kümesi (`data/training/subscribers_training.csv`):**
  - Toplam satır: **3.000** (2.000 benzersiz abone; kronolojik abonelik dönemleri ve ortak abone giriş geçmişiyle üretildi; **284** yeniden abonelik)
  - Pozitif sınıf (`churned_next_30d = 1`): **795 (%26,50)** · Negatif sınıf (`0`): **2.205 (%73,50)**
- **Abone Bazlı Katmanlı Bölünme (Sıfır Abone Çakışması):**
  - **Eğitim (`train`):** 1.819 satır · 1.200 benzersiz abone · 478 pozitif (%26,28)
  - **Doğrulama (`validation`):** 596 satır · 400 benzersiz abone · 157 pozitif (%26,34)
  - **Ayrılmış Nihai Test (`test`):** 585 satır · 400 benzersiz abone · 160 pozitif (%27,35)
- **Değerlendirme ve Senaryo Verileri:**
  - `data/eval/support_messages_eval.csv`: **120** benzersiz önceden etiketlenmiş Türkçe destek mesajı (4 sabit sınıfta 30’ar mesaj)
  - `data/eval/support_messages_holdout_eval.csv`: Geliştirme setiyle sıfır metin çakışmalı **120** ayrı doğrulama (holdout) destek mesajı (4 sabit sınıfta 30’ar mesaj)
  - `data/examples/demo_intervention_outcomes.json`: **6** senaryo kaydı (`Geri döndü`, `Dönmedi`, `Sonuç bekliyor`; takip penceresi parametreleri ekip kararı için `null` / değiştirilebilir bırakılmıştır)

---

## 2. Müşteri Kaybı (Churn) Model Karşılaştırması ve Seçimi

### 2.1 İlk Karşılaştırma (Aynı Eğitim → Doğrulama Bölümü)

Tüm modeller aynı `SubscriberFeatureBuilder` + `ColumnTransformer` (`SimpleImputer` + `OneHotEncoder`) `Pipeline` yapısı içinde yalnızca eğitim verisinden öğrenerek karşılaştırılmıştır. `subscriber_id`, `full_name`, `latest_support_message` ve `churned_next_30d` girdi dışı tutulmuştur.

| Model | Doğrulama ROC-AUC | Doğrulama PR-AUC | Brier Skoru | Eğitim Süresi (sn) | 1.000 Satır Tahmin (ms) |
|---|---:|---:|---:|---:|---:|
| `DummyClassifier` (Referans) | 0,5000 | 0,2634 | 0,1940 | 0,0122 | 6,60 |
| **`LogisticRegression`** | **0,8966** | **0,7154** | **0,1121** | 0,0187 | **6,09** |
| `RandomForestClassifier` | 0,8840 | 0,6827 | 0,1175 | 0,2000 | 33,41 |
| `DecisionTreeClassifier` | 0,8671 | 0,6541 | 0,1259 | 0,0124 | 6,49 |
| `HistGradientBoostingClassifier` | 0,8605 | 0,6249 | 0,1403 | 0,1804 | 12,61 |
| `XGBoost` | 0,8538 | 0,6156 | 0,1485 | 0,1616 | 10,62 |

### 2.2 En İyi 2 Adayın Hiperparametre Ayarı (`StratifiedGroupKFold`, 5 Katlı) ve Kalibrasyon Karşılaştırması

Önceki ayarda `class_weight="balanced"` kullanımı doğrulama ROC-AUC skorunu `0,8966 -> 0,8961` düzeyine düşürmüş ve Brier skorunu `0,1121 -> 0,1339` şeklinde bozmuştu. Olasılık kalibrasyonunu korumak için `class_weight=None` korunarak optimize edilmiş ve edilmemiş Top-2 adayları hem **ROC-AUC** hem **Brier skoru** ile birlikte değerlendirilmiştir:

| Aday Model | En İyi Parametreler | CV ROC-AUC | Doğrulama ROC-AUC | Doğrulama PR-AUC | Doğrulama Brier | 1.000 Satır Tahmin (ms) |
|---|---|---:|---:|---:|---:|---:|
| `LogisticRegression` (Tuned) | `C=0.05`, `class_weight=None` | 0,8879 | 0,8956 | 0,7108 | 0,1132 | 6,93 |
| `RandomForestClassifier` (Tuned) | `max_depth=None`, `min_samples_leaf=15`, `n_estimators=150` | **0,8890** | 0,8873 | 0,6930 | 0,1164 | 34,04 |

**Nihai Model Seçimi:** Doğrulama ROC-AUC bandı (`0,8966 ± 0,003`) içinde en düşük Brier skoru (**`0,1121`**, en iyi olasılık güvenilirliği), en yüksek ROC-AUC (**`0,8966`**) ve en hızlı toplu tahmin süresi (**`6,09 ms`**) sunan **`LogisticRegression (untuned)`** seçilmiştir.

### 2.3 Risk Eşikleri ve Doğrulama Kalibrasyonu (İK-002)

Doğrulama seti olasılık dağılımından belirlenen ve aynı analizdeki tüm abonelere eşit uygulanan sabit eşikler:
- **Düşük Risk:** `p < 0,16`
- **Orta Risk:** `0,16 <= p < 0,54`
- **Yüksek Risk:** `p >= 0,54`

| Risk Düzeyi | Doğrulama Abone Sayısı | Pay | Gözlenen Gerçek Ayrılma Oranı |
|---|---:|---:|---:|
| **Düşük** | 297 | %49,83 | **%2,69** |
| **Orta** | 180 | %30,20 | **%32,78** |
| **Yüksek** | 119 | %19,97 | **%75,63** |

### 2.4 Ayrılmış Nihai Test Seti Sonucu (NFR-016)

Model seçimi ve eşik belirleme tamamlandıktan sonra hiç dokunulmamış 585 satırlık (400 benzersiz aboneli) test setinde tek sefer ölçülen sonuçlar:
- **Test ROC-AUC:** **`0,8957`** (Hedef `>= 0,75` — **KARŞILANDI**)
- **Test PR-AUC:** `0,7392`
- **Test Brier Skoru:** **`0,1174`**

---

## 3. Laya Multilingual Destek Mesajı Değerlendirmesi (NFR-020)

- **Model:** `convaiinnovations/laya-multilingual`, revizyon `1720e3e`, `device="cpu"`, `fast=True`, `max_len=128`, `sort_by_length=True`
- **Sorgu ve Kalibrasyon Tasarımı:** Tek ileri besleme içinde 3 bağımsız `noul` kategori sorusu (`Ödeme`, `Teknik Sorun`, `İptal Talebi`) ve 1 `cancellation_intent` sorusu çalıştırılmıştır. Birincil kategorilerin bağımsız `noul` olasılıkları sınıf eşiklerine göre ölçeklenmiştir (`Ödeme: 0,45`, `Teknik Sorun: 0,80`, `İptal Talebi: 0,72`); hiçbir sınıf eşiği geçmezse `Diğer` atanır. Toplu çıkarımda eksik sonuç dönmesi hâlinde tekil `predict` yedekleme mekanizması devreye girer.

### 3.1 Birincil Değerlendirme (`data/eval/support_messages_eval.csv` — 120 Mesaj)

- **Çalışma Süresi (CPU):** **26,337 saniye** toplam (**219,47 ms / mesaj**)
- **Makro F1:** **`0,8062`** (Hedef `>= 0,70` — **KARŞILANDI**, önceki `0,7675`)
- **Genel Doğruluk (Accuracy):** **`%80,83`**
- **İptal Niyeti Makro F1:** **`0,9026`** (Doğruluk: `%90,83`, Hata Matrisi: `[[40, 9], [2, 69]]`)

| Kategori | Precision | Recall | F1 Skoru | Destek |
|---|---:|---:|---:|---:|
| `Ödeme` | 0,7857 | **0,7333** | 0,7586 | 30 |
| `Teknik Sorun` | 0,8400 | 0,7000 | 0,7636 | 30 |
| `İptal Talebi` | 0,9091 | **1,0000** | 0,9524 | 30 |
| `Diğer` | 0,7059 | 0,8000 | 0,7500 | 30 |

**Hata Tablosu (`support_messages_eval.csv`):**

| Gerçek \ Tahmin | `Ödeme` | `Teknik Sorun` | `İptal Talebi` | `Diğer` |
|---|---:|---:|---:|---:|
| **`Ödeme`** | **22** | 2 | 2 | 4 |
| **`Teknik Sorun`** | 2 | **21** | 1 | 6 |
| **`İptal Talebi`** | 0 | 0 | **30** | 0 |
| **`Diğer`** | 4 | 2 | 0 | **24** |

### 3.2 Ayrı Doğrulama (Holdout) Değerlendirmesi (`data/eval/support_messages_holdout_eval.csv` — 120 Mesaj)

Geliştirme kümesiyle sıfır metin çakışması bulunan ayrı 120 mesajlık veri kümesinde eşik/yönerge değişikliği yapılmadan doğrudan ölçülen genelleme sonuçları:

- **Çalışma Süresi (CPU):** **26,170 saniye** toplam (**218,08 ms / mesaj**)
- **Makro F1:** **`0,7587`** (Hedef `>= 0,70` — **KARŞILANDI**)
- **Genel Doğruluk (Accuracy):** **`%75,83`**
- **İptal Niyeti Makro F1:** **`0,9034`** (Doğruluk: `%90,83`, Hata Matrisi: `[[41, 8], [3, 68]]`)

| Kategori | Precision | Recall | F1 Skoru | Destek |
|---|---:|---:|---:|---:|
| `Ödeme` | 0,7037 | **0,6333** | 0,6667 | 30 |
| `Teknik Sorun` | 0,8400 | 0,7000 | 0,7636 | 30 |
| `İptal Talebi` | 0,9032 | **0,9333** | 0,9180 | 30 |
| `Diğer` | 0,6216 | 0,7667 | 0,6866 | 30 |

**Hata Tablosu (`support_messages_holdout_eval.csv`):**

| Gerçek \ Tahmin | `Ödeme` | `Teknik Sorun` | `İptal Talebi` | `Diğer` |
|---|---:|---:|---:|---:|
| **`Ödeme`** | **19** | 2 | 2 | 7 |
| **`Teknik Sorun`** | 2 | **21** | 0 | 7 |
| **`İptal Talebi`** | 2 | 0 | **28** | 0 |
| **`Diğer`** | 4 | 2 | 1 | **23** |

### 3.3 Örnek Sınıflandırma ve Gerekçeler

| ID | Mesaj | Tahmin Sınıfı | İptal Niyeti | Gerekçe |
|---|---|---|---|---|
| `MSG-001` | "Bu ay kredi kartımdan iki kez ücret çekilmiş, fazla ödemenin iadesini istiyorum." | `Ödeme` | `Hayır` | Mesaj `'Ödeme'` kategorisinde sınıflandırıldı; iptal niyeti `'Hayır'` olarak işaretlendi. |
| `MSG-031` | "Son güncellemeden sonra masaüstü uygulaması açılışta çöküyor." | `Teknik Sorun` | `Hayır` | Mesaj `'Teknik Sorun'` kategorisinde sınıflandırıldı; iptal niyeti `'Hayır'` olarak işaretlendi. |
| `MSG-061` | "Aboneliğimi nasıl iptal edebilirim? Ay sonunda yenileme yapılmasını istemiyorum." | `İptal Talebi` | `Evet` | Mesaj `'İptal Talebi'` kategorisinde sınıflandırıldı; iptal niyeti `'Evet'` olarak işaretlendi. |
| `HLD-061` | "Mevcut ücretli aboneliğimi bugünden geçerli olmak üzere iptal etmek istiyorum." | `İptal Talebi` | `Evet` | Mesaj `'İptal Talebi'` kategorisinde sınıflandırıldı; iptal niyeti `'Evet'` olarak işaretlendi. |

---

## 4. Uçtan Uca 1.000 Abone Performans Ölçümü (NFR-002)

İki ayrı 1.000 abonelik senaryoda `SubscriberAnalyzer.analyze_batch` (Churn + Doğrulamalı 3 Sadakat Göstergesi + Laya + Bütçe/Kapasite Kısıtlı Müdahale Önerisi) uçtan uca ölçülmüştür:
- **Standart Demo CSV (`data/examples/subscribers_1000.csv` — 212 mesaj, 16 benzersiz):** **`2,454 saniye`** (615 müdahale önerisi, **NFR-002 KARŞILANDI**)
- **Çeşitli Mesaj Stres Testi (1.000 abone, 212 tamamen benzersiz Türkçe destek mesajı):** **`37,032 saniye`** (628 müdahale önerisi, **NFR-002 `<= 60 saniye` sınırı KARŞILANDI**)
