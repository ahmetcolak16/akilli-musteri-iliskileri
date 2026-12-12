# Test Kayıtları — Churn Karşılaştırması, Laya, Sadakat ve Müdahale (Dİ-005)

**Sorumlu:** Alp Eren Solak (`feat/ml-analysis`)  
**Ortam:** Windows 11 (64 bit), Python 3.14.7, CPU, `pytest 9.2.0`  
**Son Çalıştırma:** `17 passed in 9.06s` (`pytest -v` — İlk ve İkinci Teslim tüm testler birlikte)

| Test ID | İlgili İster No | Test Senaryosu | Girdi | Beklenen Sonuç | Gözlenen Sonuç | Durum |
|---|---|---|---|---|---|---|
| `TC-ML-01` | Dİ-002, Dİ-004, İK-001 | Sentetik CSV şema ve tutarlılık doğrulaması | `demo_subscribers_small.csv` (18), `subscribers_1000.csv` (1000), `subscribers_training.csv` (3000) | 12 başlık tam; giriş/kullanım/ortak giriş geçmişi ve kronolojik dönemler tutarlı | Tüm dosyalar `validate_csv_file` ve `test_first_delivery.py` ile 0 hatayla geçti | **Geçti** |
| `TC-ML-02` | NFR-016 | 6 model karşılaştırması, ayar ve test ROC-AUC | `subscribers_training.csv` -> Train (1819), Val (596), Test (585) | Sıfır abone çakışması; en iyi 2 adayın ayarı; test `ROC-AUC >= 0,75` | `LogisticRegression` seçildi (Val `0,8961`); ayrılmış test `ROC-AUC = 0,8930` | **Geçti** |
| `TC-ML-03` | FR-008, İK-002, İK-003 | Veri sızıntısız tahmin ve tek tip risk eşiği | Aynı yapılandırılmış veride farklı `subscriber_id`, `full_name` ve destek mesajı | Churn olasılığı değişmemeli; tüm abonelere `0,35` ve `0,75` eşikleri uygulanmalı | İki kayıt için birebir aynı olasılık; eşik sınırları doğrulandı | **Geçti** |
| `TC-ML-04` | FR-015, FR-053, NFR-015 | Churn tahmin hatasında sahte puan üretilmemesi | `late_payments_last_90d=5 > payments_due_last_90d=2` | `status="failed"`, `churn_probability=null`, `risk_level=null`, hata mesajı | `status="failed"`, puan `null`, öneri üretilmedi | **Geçti** |
| `TC-ML-05` | FR-009 | Üç sadakat göstergesi, 0 ödeme ve yeniden abonelik süresi | `payments_due_last_90d=0` ve yeniden abone olan müşterinin 2. dönem kaydı | 3 ayrı gösterge; 0 ödemede `Veri yok`; yeniden abonelikte yeni başlangıç tarihi esas alınmalı | `status="Veri yok"`, 2. dönem süresi `< 60` gün (`Yeni`) olarak hesaplandı | **Geçti** |
| `TC-ML-06` | FR-012, §4.2 Tablo 10 | Destek mesajı yok ve Laya hatası izolasyonu | Boş mesaj ve arızalı `_BrokenLayaAgent` | Boşta `Destek mesajı yok`; hatada `Destek mesajı sınıflandırılamadı` + `Belirlenemedi`, risk/sadakat tamamlanır | Beklenen sabit metinler döndü; churn ve sadakat `completed` kaldı | **Geçti** |
| `TC-ML-07` | FR-010, FR-011, NFR-020 | Laya Multilingual 120 mesajlık değerlendirme | `data/eval/support_messages_eval.csv` (4 sınıf × 30 benzersiz mesaj) | Sabit 4 sınıf, `Evet`/`Hayır` iptal niyeti, Makro `F1 >= 0,70` | Makro `F1 = 0,7675` (İptal niyeti Makro `F1 = 0,9026`), süre `38,46 sn` | **Geçti** |
| `TC-ML-08` | FR-026, FR-027, FR-028, FR-032 | Müdahale kuralları, bütçe/kapasite ve düşük risk | `max_budget_try=100`, `max_support_slots=1`, 1 düşük + 2 yüksek riskli abone | Düşük riskte `Bu abone için müdahale önerisi bulunmuyor.`; bütçe ve slot aşılmaz | `used_budget <= 100`, `used_slots <= 1`, fazla talep 0 maliyetli rehbere uyarlandı | **Geçti** |
| `TC-ML-09` | İK-005 | Demo senaryo sonuçlarının eğitim etiketinden ayrımı | `data/examples/demo_intervention_outcomes.json` | 3 durum (`Geri döndü`, `Dönmedi`, `Sonuç bekliyor`), aynı teklifte 2 farklı sonuç, `churned_next_30d` yok | Tüm koşullar ve yeniden abonelik senaryosu doğrulandı | **Geçti** |
| `TC-ML-10` | NFR-002 | 1.000 abone toplu analiz süresi | `data/examples/subscribers_1000.csv` (1.000 satır, 212 mesaj) | Toplam analiz süresi `<= 60` saniye | CPU üzerinde **`3,982 saniye`** ölçüldü | **Geçti** |
