# Test Kayıtları — PostgreSQL Abone Şeması ve Doğrulama (Dİ-005)

**Sorumlu:** Talha Baloğlu (`feat/db-schema`)  
**Ortam:** Windows 11 (64 bit), PostgreSQL 16.15 (Visual C++ build 1944, 64-bit), `UTF8` veritabanı (`akilli_musteri`)  
**Çalıştırılan Komut:**

```powershell
psql -h 127.0.0.1 -p 5432 -U postgres -d akilli_musteri -v ON_ERROR_STOP=1 `
  -f database\01_schema.sql `
  -f database\02_seed_a001.sql `
  -f database\03_verify_schema_and_negative_cases.sql
```

| Test ID | İlgili İster No | Test Senaryosu | Girdi | Beklenen Sonuç | Gözlenen Sonuç | Durum |
|---|---|---|---|---|---|---|
| `TC-DB-01` | FR-002, FR-003, FR-005, Görev Planı §3.3 | `subscribers` tablosunun kurulması ve `A001` örnek kaydının eklenip sorgulanması | `01_schema.sql` + `02_seed_a001.sql` (`A001`, `Deniz Örnek`, `2026-12-07`, `2026-12-03T15:00:00Z`, `4`, `12`, `95`, `2026-03-10`, `3`, `1`, `NULL`, `Premium`) | Kayıt hatasız eklenmeli; sorguda `subscription_plan='Premium'`, `logins_last_30d=4`, `late_payments_last_90d=1`, `latest_support_message IS NULL` dönmeli | `INSERT 0 1`; sorgu sonucunda `Premium`, `4`, `1` ve `support_message_is_null = t` (`NULL`) doğrulandı | **Geçti** |
| `TC-DB-02` | FR-004, FR-052, Görev Planı §2 ve §3.4 | Aynı `(subscriber_id, snapshot_date)` kimlik-tarih çiftinin ikinci kez eklenmesi | `('A001', 'Üzerine Yazma Denemesi', '2026-12-07', ..., 'Basic')` | `UNIQUE` kısıtı ihlaliyle reddedilmeli; önceki `A001` kaydı (`Deniz Örnek`, `Premium`) korunmalı | `unique_violation` (`uq_subscribers_subscriber_snapshot`) fırlatıldı; mevcut `A001` kaydı korundu | **Geçti** |
| `TC-DB-03` | FR-003, FR-006, Görev Planı §3.4 | Zorunlu `subscription_plan` alanının boş metin (`''`) olarak gönderilmesi | `('NEG-PLAN-01', ..., subscription_plan='')` | `CHECK` kısıtı ihlaliyle reddedilmeli; tabloya kayıt eklenmemeli | `check_violation` (`chk_subscribers_subscription_plan`) fırlatıldı; kayıt sayısı değişmedi | **Geçti** |
| `TC-DB-04` | FR-003, FR-006, Görev Planı §3.4 | Geciken ödeme sayısının toplam ödeme yükümlülüğü sayısından büyük olması | `('NEG-PAY-01', ..., payments_due_last_90d=3, late_payments_last_90d=4)` | `CHECK` kısıtı ihlaliyle reddedilmeli; tabloya kayıt eklenmemeli | `check_violation` (`chk_subscribers_late_payments_range`) fırlatıldı; kayıt sayısı değişmedi | **Geçti** |
| `TC-DB-05` | FR-003, Görev Planı §2 ve §3.2 | Abonelik başlangıç tarihinin kayıt tarihinden (`snapshot_date`) sonra olması | `('NEG-DATE-01', snapshot_date='2026-12-07', subscription_started_at='2026-12-08')` | `CHECK` kısıtı ihlaliyle reddedilmeli | `check_violation` (`chk_subscribers_started_not_after_snapshot`) fırlatıldı | **Geçti** |
| `TC-DB-06` | FR-003, Görev Planı §2 ve §3.2 | Sayaç alanına negatif tam sayı gönderilmesi | `('NEG-CNT-01', logins_last_30d=-1)` | `CHECK` kısıtı ihlaliyle reddedilmeli | `check_violation` (`chk_subscribers_non_negative_counts`) fırlatıldı | **Geçti** |
| `TC-DB-07` | FR-007, NFR-011, Görev Planı §3.4 | Olumsuz denemeler sonrasında mevcut verilerin bütünlüğünün korunması | `TC-DB-02`..`TC-DB-06` hata denemeleri sonrası `SELECT COUNT(*)` ve `A001` sorgusu | Kayıt sayısı `1` kalmalı ve `A001` alanları değişmemiş olmalı | `total_records_after_negative_tests = 1`; `A001` kaydı eksiksiz korundu | **Geçti** |
| `TC-DB-08` | Dİ-002, Dİ-004, Görev Planı §2 | Sentetik demo ve 1.000 abonelik CSV veri kümelerinin PostgreSQL şemasıyla uyumu | `data/examples/demo_subscribers_small.csv` (18 satır) ve `data/examples/subscribers_1000.csv` (1.000 satır) `\copy` işlemi (`BEGIN ... ROLLBACK`) | Boş bırakılabilen `last_login_at` / `latest_support_message` (`NULL`) ve tüm tarih/sayaç kısıtlarıyla 1.018 satırın tamamı hatasız kabul edilmeli | `COPY 18` ve `COPY 1000` sıfır hatayla tamamlandı (`1019` kayıt doğrulandı, `ROLLBACK` ile temiz `A001` durumuna dönüldü) | **Geçti** |
