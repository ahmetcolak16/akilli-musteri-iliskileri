# Müşteri Kaybı (Churn), Sadakat, Laya ve Müdahale Değerlendirme Raporu

**Proje:** BMT-315 Akıllı Müşteri İlişkileri  
**Sorumlu:** Alp Eren Solak (`feat/ml-analysis`)  
**Ortam:** Windows 11 (64 bit), Python 3.14.7, `scikit-learn==1.9.1`, `xgboost==3.4.1`, `laya==0.4.34`, `convaiinnovations/laya-multilingual` (revizyon `1720e3e`, CPU)  
**İlgili İsterler:** NFR-002, NFR-016, NFR-017, NFR-018, NFR-020, İK-001, İK-002, İK-003, İK-005, İK-006, §6.3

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

### 2.4 Ayrılmış Nihai Test Seti Sonucu ve Yeniden Üretim Kanıtı (`NFR-016`, `A7`)

Model seçimi ve eşik belirleme tamamlandıktan sonra hiç dokunulmamış 585 satırlık (400 benzersiz aboneli, eğitim/doğrulama ile **0** abone çakışmalı) test setinde tek sefer ölçülen sonuçlar:
- **Model ve Sürüm:** `LogisticRegression` (untuned, `max_iter=1000`, `random_state=42`, ölçekleme açık), `version = "1.0.0"`
- **Eşikler:** `low_max = 0,16`, `medium_max = 0,54`
- **Yerel Model Dosyası SHA-256 (`ml/artifacts/churn_model.joblib`, git dışı):** `3671031492eb551e809c2db89af067b25197cec8ef8b8323408d332ced533c6e`
- **Doğrulama Eşlik Kontrolü:** `ROC-AUC = 0,8966`, `PR-AUC = 0,7154`, `Brier = 0,1121`
- **Test ROC-AUC:** **`0,8957`** (Hedef `>= 0,75` — **KARŞILANDI**)
- **Test PR-AUC:** `0,7392`
- **Test Brier Skoru:** **`0,1174`**
- **Yeniden Üretim Komutları:** `python -m ml.train_churn`, `python -m ml.evaluate_laya`, `python -m ml.demo_pipeline`, `python -m ml.research_benchmark --seed 42`, `pytest -v`.

---

## 3. Laya Multilingual Destek Mesajı Değerlendirmesi (NFR-020)

- **Model:** `convaiinnovations/laya-multilingual`, revizyon `1720e3e`, `device="cpu"`, `fast=True`, `max_len=128`, `sort_by_length=True`
- **Sorgu ve Kalibrasyon Tasarımı:** Tek ileri besleme içinde 3 bağımsız `noul` kategori sorusu (`Ödeme`, `Teknik Sorun`, `İptal Talebi`) çalıştırılmıştır (4. yedek iptal niyeti sorgusu kaldırılarak CPU çıkarım süresi belirgin biçimde düşürülmüştür). Birincil kategorilerin bağımsız `noul` olasılıkları sınıf eşiklerine göre ölçeklenmiştir (`Ödeme: 0,45`, `Teknik Sorun: 0,80`, `İptal Talebi: 0,72`); hiçbir sınıf eşiği geçmezse `Diğer` atanır. İptal niyeti (`Evet`/`Hayır`) ise `İptal Talebi` `noul` olasılığının `0,50` eşiği ile belirlenir. Toplu çıkarımda eksik sonuç dönmesi hâlinde tekil `predict` yedekleme mekanizması devreye girer.

### 3.1 Birincil Değerlendirme (`data/eval/support_messages_eval.csv` — 120 Mesaj)

- **Çalışma Süresi (CPU):** **18,629 saniye** toplam (**155,24 ms / mesaj**), **`failed_count = 0`**
- **Makro F1:** **`0,8062`** (Hedef `>= 0,70` — **KARŞILANDI**, önceki `0,7675`)
- **Genel Doğruluk (Accuracy):** **`%80,83`** (`confusion_matrix_total = 120`)
- **İptal Niyeti Makro F1:** **`0,8965`** (Doğruluk: `%90,00`, Hata Matrisi: `[[43, 6], [6, 65]]`, `confusion_matrix_total = 120`)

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

- **Çalışma Süresi (CPU):** **13,032 saniye** toplam (**108,60 ms / mesaj**), **`failed_count = 0`**
- **Makro F1:** **`0,7587`** (Hedef `>= 0,70` — **KARŞILANDI**)
- **Genel Doğruluk (Accuracy):** **`%75,83`** (`confusion_matrix_total = 120`)
- **İptal Niyeti Makro F1:** **`0,8875`** (Doğruluk: `%89,17`, Hata Matrisi: `[[42, 7], [6, 65]]`, `confusion_matrix_total = 120`)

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

İki ayrı 1.000 abonelik senaryoda `SubscriberAnalyzer.analyze_batch` (Churn + Doğrulamalı 3 Sadakat Göstergesi + Laya + Çok Seçenekli Değer/Maliyet Müdahale Optimizasyonu) uçtan uca ölçülmüştür:
- **Standart Demo CSV (`data/examples/subscribers_1000.csv` — 212 mesaj, 16 benzersiz):** **`2,153 saniye`** (524 müdahale önerisi, optimize edici katkısı **`18,208 ms`**, **NFR-002 `<= 60 saniye` KARŞILANDI**)
- **Çeşitli Mesaj Stres Testi (1.000 abone, 212 tamamen benzersiz Türkçe destek mesajı — 3 ardışık koşu):** Gereksiz 4. Laya sorgusunun kaldırılması ve `A4` ham skor doğrulamasının eklenmesinin ardından `python -m ml.demo_pipeline` ile art arda **3 koşu** (`[22,992; 22,922; 23,109]` sn) ölçülmüştür; **medyan süre `22,992 saniye`**, **maksimum süre `23,109 saniye`** olarak gerçekleşmiştir (531 müdahale önerisi, `19.331,67 TL` beklenen net fayda, optimize edici katkısı **`18,389 ms`**). Hem medyan hem de maksimum süre **`<= 60 saniye` NFR-002 hedefini açık farkla karşılamıştır**.

---

## 5. Çok Seçenekli Müdahale Optimizasyonu ve Ar-Ge Karşılaştırması

### 5.1 Ekonomik Net Fayda Modeli ve Sentetik Varsayımlar

Her abone $i$ için uygun tüm müdahale alternatifleri (`guided_reengagement`, `retention_discount`, `technical_support_call`, `flexible_payment_plan`, `vip_retention_bundle`) ayrı ayrı üretilir; tanınmayan paketler reddedilir (`199 TL` varsayımı uygulanmaz) ve yalnızca beklenen net faydası pozitif olan seçenekler değerlendirmeye alınır:

- **Abonenin 3 Aylık Brüt Katkı Değeri:** $V_i = P_{\text{paket},i} \times 0{,}75 \times 3{,}0$
- **Toplam Ekonomik Maliyet:** $C_{ij}^{\text{toplam}} = c_{ij}^{\text{nakit}} + s_{ij} \times 49{,}0\text{ TL} + c_{ij}^{\text{ops}}$ *(destek slotu fırsat maliyeti varsayılan `49 TL`, rehber operasyon gideri `2 TL`)*
- **Beklenen Elde Tutma Kazancı ve Net Fayda:** $\Delta r_{ij} = p_i \cdot \eta_{ij}$, $\text{Net Fayda}_{ij} = \Delta r_{ij} \cdot V_i - C_{ij}^{\text{toplam}}$

> **Önemli Not (Sentetik Varsayım Sınırı):** Müdahale etkililik öncülleri (`effectiveness_priors`: `guided_reengagement: 0.08/0.03`, `retention_discount: 0.28/0.20`, `technical_support_call: 0.42/0.05`, `flexible_payment_plan: 0.42/0.06`, `vip_retention_bundle: 0.50/0.30`) şu aşamada gerçek A/B müdahale verisinden öğrenilmemiştir; `ScenarioConstraints` içinde değiştirilebilir senaryo varsayımları olarak tanımlanmıştır. Abonenin ayrılma olasılığı (`churn_probability`) hiçbir zaman doğrudan müdahale başarı olasılığı olarak kullanılmaz.

### 5.2 Mevcut Kural Sistemi vs. Değer/Maliyet Sıralaması (`subscribers_1000.csv`, 15 Destek Slotu)

Eski tek seçenekli kural motoru (`legacy_risk_rule`) destek slotu dolduğunda kalan nakit bütçeyi kullanamayıp tüm talepleri `0 TL` rehbere çevirirken, yeni değer/maliyet sıralaması (`value_cost_greedy`) slotsuz indirim gibi uygun alternatiflere geçerek hem bütçeyi verimli değerlendirmekte hem de negatif net faydalı atamaları sıfırlamaktadır (`ml/artifacts/sample_outputs.json`):

| Bütçe / Slot Rejimi | Yöntem | Kullanılan Bütçe (TL) | Kullanılan Slot | Öneri Sayısı | Toplam Beklenen Net Fayda (TL) | Negatif Faydalı Atama | Kısıt İhlali | Süre (ms) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `2.500 TL` / `15 Slot` | `legacy_risk_rule` | 807,60 | 15 | 615 | 14.169,80 | 91 | 0 | 6,69 |
| `2.500 TL` / `15 Slot` | **`value_cost_greedy`** | **2.489,40** | 15 | 524 | **19.298,29** | **0** | 0 | 18,09 |
| `5.000 TL` / `15 Slot` | `legacy_risk_rule` | 807,60 | 15 | 615 | 14.169,80 | 91 | 0 | 6,67 |
| `5.000 TL` / `15 Slot` | **`value_cost_greedy`** | **4.990,80** | 15 | 524 | **20.907,83** | **0** | 0 | 20,39 |

### 5.3 Ar-Ge Optimizasyon Yöntemlerinin Karşılaştırması (`ml/artifacts/optimization_benchmark.json`)

**Tek Kanonik Deney Protokolü ve Tekrarlanabilir Komut (`seed=42`):**
```powershell
python -m ml.research_benchmark --cohorts 5 --n-rows 1000 --replications 15 --planning-scenarios 40 --budget 2500.0 --slots 15 --seed 42
```
*(Varsayılan `python -m ml.research_benchmark --seed 42` komutuyla birebir aynıdır: 5 bağımsız 1.000 abonelik kohort [`4201..4205`] × 8 senaryo × 15 tekrar = yöntem başına **600** ortak rastgele sayılı değerlendirme; 40 planlama senaryosu, `gamma_ratio=0.35`, `cvar_weight=0.25`, `alpha=0.10`. Tüm TL değerleri simüle edilmiş ekonomik fayda / karar kaybıdır.)*

**Normal Senaryo (`S1`) Sonuçları (`2.500 TL` / `15 Slot`):**

| Yöntem | Net Fayda (TL) | Kullanılan Bütçe (TL) | Kalan Bütçe (TL) | Kullanılan Slot | Ort. Karar Kaybı (TL) | CVaR-%10 Kuyruk Kaybı (TL) | Medyan Süre (ms) | Kısıt İhlali |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `B1_LegacyRiskRule` | 13.011,03 | 1.990,12 | 509,88 | 15,00 | 6.434,10 | 6.681,18 | 9,58 | 0 |
| **`B3_ValueCostGreedy`** | **18.720,43** | **2.487,67** | 12,33 | 15,00 | **724,71** | **928,15** | **22,69** | 0 |
| `B4_NominalMILP` | 18.809,02 | 2.497,44 | 2,56 | 15,00 | 636,11 | 853,82 | 103,98 | 0 |
| `B5_RobustBertsimasSim` | 15.563,81 | 12,96 | 2.487,03 | 13,80 | 3.881,32 | 4.094,51 | 1.077,64 | 0 |
| `B6_CVaRUtility` | 16.611,58 | 754,09 | 1.745,91 | 15,00 | 2.833,55 | 3.066,60 | 122,91 | 0 |

**Olumsuz Senaryolar (`S2–S8` Ortalaması — Churn Sapması, Yüksek NLP Hatası, Düşük Etki, Kayıp-Vaka, Dağılım Kayması, Ters Tepki):**

| Yöntem | Net Fayda (TL) | Kullanılan Bütçe (TL) | Kalan Bütçe (TL) | Kullanılan Slot | Ort. Karar Kaybı (TL) | CVaR-%10 Kuyruk Kaybı (TL) | Medyan Süre (ms) | Kısıt İhlali |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `B1_LegacyRiskRule` | 8.495,09 | 1.990,12 | 509,88 | 15,00 | 5.499,10 | 5.977,32 | 9,58 | 0 |
| **`B3_ValueCostGreedy`** | **12.133,12** | **2.487,67** | 12,33 | 15,00 | **1.861,07** | **2.577,02** | **22,69** | 0 |
| `B4_NominalMILP` | 12.195,60 | 2.497,44 | 2,56 | 15,00 | 1.798,59 | 2.521,49 | 103,98 | 0 |
| `B5_RobustBertsimasSim` | 11.631,20 | 12,96 | 2.487,03 | 13,80 | 2.362,99 | 2.831,37 | 1.077,64 | 0 |
| `B6_CVaRUtility` | 12.139,37 | 754,09 | 1.745,91 | 15,00 | 1.854,82 | **2.287,54** | 122,91 | 0 |

**Nesnel Bulgular:**
- Ürün varsayılanı olan **`B3_ValueCostGreedy`**, eski tek seçenekli kural sistemine (`B1`) göre Normal senaryoda **+%43,9** (`13.011 -> 18.720 TL`), Olumsuz senaryolarda **+%42,8** (`8.495 -> 12.133 TL`) net fayda artışı sağlamış; `B4_NominalMILP` kesin optimumunun **`%99,5`** düzeyini yalnızca **`22,69 ms`** sürede yakalamıştır.
- Olumsuz senaryolarda `B6_CVaRUtility` kuyruk karar kaybını (`CVaR-%10`: `2.287,54 TL` vs `B3`: `2.577,02 TL`) düşürmüş ve ortalama net faydayı hafifçe korumuş (`12.139,37 TL`), ancak bunu Normal senaryo faydasından (`16.611,58 vs 18.720,43 TL`) ve nakit bütçe kullanımından (`754,09 TL`) ödün vererek gerçekleştirmiştir. `B5_RobustBertsimasSim` ise aşırı muhafazakâr belirsizlik bütçesi altında nakit bütçenin yalnızca `12,96 TL`'sini kullanmıştır. Bu nedenle ilk ürün sürümünde `B3_ValueCostGreedy` tercih edilmiş, kesin çözücüler (`nominal_milp` vb.) karşılaştırma/Ar-Ge katmanında sunulmuştur.
