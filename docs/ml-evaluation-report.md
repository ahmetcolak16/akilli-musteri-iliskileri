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
  - `data/examples/demo_intervention_outcomes.json`: **6** senaryo kaydı (`Geri döndü`, `Dönmedi`, `Sonuç bekliyor`)

---

## 2. Müşteri Kaybı (Churn) Model Karşılaştırması ve Seçimi

### 2.1 İlk Karşılaştırma (Aynı Eğitim → Doğrulama Bölümü)

Tüm modeller aynı `SubscriberFeatureBuilder` + `ColumnTransformer` (`SimpleImputer` + `OneHotEncoder`) `Pipeline` yapısı içinde yalnızca eğitim verisinden öğrenerek karşılaştırılmıştır. `subscriber_id`, `full_name`, `latest_support_message` ve `churned_next_30d` girdi dışı tutulmuştur.

| Model | Doğrulama ROC-AUC | Doğrulama PR-AUC | Brier Skoru | Eğitim Süresi (sn) | 1.000 Satır Tahmin (ms) |
|---|---:|---:|---:|---:|---:|
| `DummyClassifier` (Referans) | 0,5000 | 0,2634 | 0,1940 | 0,0129 | 12,80 |
| **`LogisticRegression`** | **0,8966** | **0,7154** | **0,1121** | 0,0343 | 12,40 |
| `RandomForestClassifier` | 0,8840 | 0,6827 | 0,1175 | 0,3121 | 51,48 |
| `DecisionTreeClassifier` | 0,8671 | 0,6541 | 0,1259 | 0,0234 | 11,95 |
| `HistGradientBoostingClassifier` | 0,8605 | 0,6249 | 0,1403 | 0,2388 | 14,44 |
| `XGBoost` | 0,8538 | 0,6156 | 0,1485 | 0,1884 | **9,86** |

### 2.2 En İyi 2 Adayın Hiperparametre Ayarı (`StratifiedGroupKFold`, 5 Katlı)

| Aday Model | En İyi Parametreler | CV ROC-AUC | Doğrulama ROC-AUC | Doğrulama PR-AUC | 1.000 Satır Tahmin (ms) |
|---|---|---:|---:|---:|---:|
| **`LogisticRegression`** | `C=0.1`, `class_weight='balanced'` | 0,8883 | **0,8961** | **0,7164** | **11,35** |
| `RandomForestClassifier` | `max_depth=None`, `min_samples_leaf=15`, `n_estimators=150` | **0,8890** | 0,8873 | 0,6930 | 56,15 |

**Nihai Model Seçimi:** Doğrulama ROC-AUC başarısı (**0,8961**) en yüksek ve 1.000 satır toplu tahmin süresi (**11,35 ms**) en hızlı olan **`LogisticRegression`** seçilmiştir.

### 2.3 Risk Eşikleri ve Doğrulama Kalibrasyonu (İK-002)

Doğrulama seti olasılık dağılımından belirlenen ve aynı analizdeki tüm abonelere eşit uygulanan sabit eşikler:
- **Düşük Risk:** `p < 0,35`
- **Orta Risk:** `0,35 <= p < 0,75`
- **Yüksek Risk:** `p >= 0,75`

| Risk Düzeyi | Doğrulama Abone Sayısı | Pay | Gözlenen Gerçek Ayrılma Oranı |
|---|---:|---:|---:|
| **Düşük** | 298 | %50,00 | **%2,68** |
| **Orta** | 177 | %29,70 | **%31,64** |
| **Yüksek** | 121 | %20,30 | **%76,86** |

### 2.4 Ayrılmış Nihai Test Seti Sonucu (NFR-016)

Model seçimi ve eşik belirleme tamamlandıktan sonra hiç dokunulmamış 585 satırlık (400 benzersiz aboneli) test setinde tek sefer ölçülen sonuçlar:
- **Test ROC-AUC:** **`0,8930`** (Hedef `>= 0,75` — **KARŞILANDI**)
- **Test PR-AUC:** `0,7237`
- **Test Brier Skoru:** `0,1387`

---

## 3. Laya Multilingual Destek Mesajı Değerlendirmesi (NFR-020)

- **Model:** `convaiinnovations/laya-multilingual`, revizyon `1720e3e`, `device="cpu"`
- **Veri Kümesi:** 120 önceden etiketlenmiş benzersiz sentetik Türkçe destek mesajı (her kategoriden 30 mesaj)
- **Çalışma Süresi (CPU):** **38,461 saniye** toplam (**320,51 ms / mesaj**)
- **Sorgu Tasarımı:** Tek ileri besleme (single forward pass) içinde 3 bağımsız `noul` kategori sorusu (`Ödeme`, `Teknik Sorun`, `İptal Talebi`) ve 1 `cancellation_intent` (`noul`) sorusu çalıştırılmış; birincil kategori olasılığı `0,72` altında kaldığında `Diğer` sınıfına atanmıştır.

### 3.1 Kategori Sınıflandırma Başarımı

- **Makro F1:** **`0,7675`** (Hedef `>= 0,70` — **KARŞILANDI**)
- **Genel Doğruluk (Accuracy):** **`%78,33`**

| Kategori | Precision | Recall | F1 Skoru | Destek |
|---|---:|---:|---:|---:|
| `Ödeme` | 0,9286 | 0,4333 | 0,5909 | 30 |
| `Teknik Sorun` | 0,7273 | 0,8000 | 0,7619 | 30 |
| `İptal Talebi` | 0,8571 | 1,0000 | 0,9231 | 30 |
| `Diğer` | 0,7105 | 0,9000 | 0,7941 | 30 |

### 3.2 Sınıf Bazında Hata Tablosu (Confusion Matrix)

*(Satırlar: Gerçek sınıf, Sütunlar: Tahmin edilen sınıf)*

| Gerçek \ Tahmin | `Ödeme` | `Teknik Sorun` | `İptal Talebi` | `Diğer` |
|---|---:|---:|---:|---:|
| **`Ödeme`** | **13** | 6 | 4 | 7 |
| **`Teknik Sorun`** | 1 | **24** | 1 | 4 |
| **`İptal Talebi`** | 0 | 0 | **30** | 0 |
| **`Diğer`** | 0 | 3 | 0 | **27** |

### 3.3 İptal Niyeti (`Evet` / `Hayır`) Başarımı

- **İptal Niyeti Makro F1:** **`0,9026`**
- **İptal Niyeti Doğruluk:** **`%90,83`**
- **Hata Matrisi (`Evet`, `Hayır`):** `[[40, 9], [2, 69]]`

### 3.4 Örnek Sınıflandırma ve Gerekçeler

| ID | Mesaj | Tahmin Sınıfı | İptal Niyeti | Gerekçe |
|---|---|---|---|---|
| `MSG-001` | "Bu ay kredi kartımdan iki kez ücret çekilmiş, fazla ödemenin iadesini istiyorum." | `Ödeme` | `Hayır` | Mesaj `'Ödeme'` kategorisinde sınıflandırıldı; iptal niyeti `'Hayır'` olarak işaretlendi. |
| `MSG-031` | "Son güncellemeden sonra masaüstü uygulaması açılışta çöküyor." | `Teknik Sorun` | `Hayır` | Mesaj `'Teknik Sorun'` kategorisinde sınıflandırıldı; iptal niyeti `'Hayır'` olarak işaretlendi. |
| `MSG-061` | "Aboneliğimi nasıl iptal edebilirim? Ay sonunda yenileme yapılmasını istemiyorum." | `İptal Talebi` | `Evet` | Mesaj `'İptal Talebi'` kategorisinde sınıflandırıldı; iptal niyeti `'Evet'` olarak işaretlendi. |
| `MSG-091` | "Basic paketten Standard pakete geçersem mevcut kayıtlarım korunur mu?" | `Diğer` | `Hayır` | Mesaj `'Diğer'` kategorisinde sınıflandırıldı; iptal niyeti `'Hayır'` olarak işaretlendi. |

---

## 4. Uçtan Uca 1.000 Abone Performans Ölçümü (NFR-002)

`data/examples/subscribers_1000.csv` üzerinde `SubscriberAnalyzer.analyze_batch` (Churn + 3 Sadakat Göstergesi + 212 destek mesajında grup içi tekilleştirmeli Laya sınıflandırması + Bütçe/Kapasite Kısıtlı 599 Müdahale Önerisi):
- **Toplam Süre (CPU):** **`3,982 saniye`** (`batch_size=32` ve grup içi aynı metin tekilleştirmesi ile; 120 tamamen benzersiz mesajlık tekil çıkarım hızı `320,51 ms/mesaj` ölçülmüştür).
- **NFR-002 Hedefi (`<= 60 saniye`):** **KARŞILANDI**
