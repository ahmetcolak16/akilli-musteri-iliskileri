# Test Kayıtları — FastAPI Arka Ucu ve Ortak Sözleşme (B1–B8)

**Sorumlu:** Abdulsamet Pamuk (`feat/api-workflow`)  
**Tarih:** 19.12.2026  
**Ortam:** Windows 10 Pro (64 bit), Python 3.14.10, PostgreSQL 18.7, FastAPI 0.163.1, `pytest 9.2.0`, CPU  
**Son Çalıştırma:** `481 passed` (0 kalan, 0 atlanan; 60 sn, boş veritabanı, gerçek model ve Laya)

## 1. Nasıl çalıştırıldı

Testler, yalnız bu iş için açılan ayrı bir PostgreSQL sunucusunda, içinde hiç abone ve analiz bulunmayan bir
veritabanında çalıştırıldı. Şema `database/README.md` sırasıyla kuruldu (`01_schema.sql`, `02_app_role.sql`,
`V001`–`V005`). Kod, `feat/api-workflow`, `feat/db-schema` ve `feat/ml-analysis` dallarının yerel birleşimidir.
Churn modeli aynı kopyada `ml.generate_data --seed 42` ve `ml.train_churn` ile yeniden eğitildi.

| Koşul | Geçen | Kalan | Atlanan | Atlanma nedeni |
|---|---:|---:|---:|---|
| Bütün bileşenler hazır | 481 | 0 | 0 | — |
| Yalnız `backend/requirements.txt` kurulu, PostgreSQL var | 473 | 0 | 8 | ML paketleri yok (`tests/ml`) |
| Yalnız `backend/requirements.txt` kurulu, `.env` örnekteki gibi | 287 | 0 | 194 | `TEST_DATABASE_URL` tanımlı değil, ML paketleri yok |

| Test grubu | Test sayısı |
|---|---:|
| `tests/` (veritabanı gerektirmeyen) | 284 |
| `tests/db/` (gerçek PostgreSQL) | 189 |
| `tests/ml/` (eğitilmiş model ve Laya) | 8 |

## 2. Senaryolar

| Test ID | İlgili İster No | Test Senaryosu | Girdi | Beklenen Sonuç | Gözlenen Sonuç | Durum |
|---|---|---|---|---|---|---|
| `TC-API-01` | Ortak sözleşme 1.2 | Üretilen `/openapi.json` ile hedef sözleşmenin karşılaştırılması | `hedef_openapi.json`, 15 işlem | Adres, durum kodu, oturum koşulu, parametre, istek gövdesi ve başarı alanları aynı | 15/15 işlem eşleşti. İlk çalıştırmada belgede 3 fark bulundu ve giderildi (Bölüm 3) | **Geçti** |
| `TC-API-02` | Ortak sözleşme 1.2 | Sözleşmedeki hata kodlarının gerçekten üretilmesi | `hatalar.json`, 25 kod | Her kod doğru HTTP durumu ve şemaya uyan gövdeyle döner | 25/25 kod üretildi; listede olmayan kod çıkmadı | **Geçti** |
| `TC-API-03` | FR-001, FR-016, FR-017, FR-022, FR-029, FR-037 | Giriş → yükleme → analiz → liste → detay → inceleme → onay → takip → çıkış | `mixed_9_valid_1_invalid.csv` | Kimlikler adımlar arasında tutarlı; her yanıt şemaya uyar | 9 abone, 1 onay ve 1 "Sonuç bekliyor" kaydı; çıkıştan sonra 401 | **Geçti** |
| `TC-API-04` | FR-001–FR-007, FR-052 | Karma CSV ve aynı dosyanın yeniden yüklenmesi | 9 geçerli + 1 hatalı satır | 9 kabul, satır 7 ret; ikinci yüklemede 0 kabul ve `analysis_id = null` | Beklenen sayılar; ilk kayıt korundu, ikinci analiz açılmadı | **Geçti** |
| `TC-API-05` | NFR-001 (yalnız API ve veritabanı) | 1.000 satırın doğrulanıp kaydedilmesi | 1.000 satırlık sentetik CSV | 10 saniyenin altında | 0,78 sn. Tarayıcı dahil uçtan uca ölçüm değildir | **Geçti** |
| `TC-API-06` | FR-005 | Yükleme sırasında veritabanı hatası | Analiz kaydında ve son yazmada hata | Abone, analiz ve bağlantılar birlikte geri alınır; 503 `storage_error` | Yarım kayıt kalmadı | **Geçti** |
| `TC-API-07` | FR-013–FR-016, NFR-014, NFR-015 | Analizin arka planda çalışması ve hatalı çıktı | Geçerli ve bozuk analizör çıktıları | Geçerlide her kayda 1 sonuç; bozukta `failed` ve 0 sonuç | Durumlar sırayla ilerledi; yarıda kalan analiz sunucu açılışında `failed` oldu | **Geçti** |
| `TC-API-08` | FR-008–FR-013 | Gerçek churn modeli ve Laya ile uçtan uca analiz | Sentetik aboneler; Laya açık ve kapalı | Bütün sonuçlar şema sınırlarında; Laya kapalıyken churn ve sadakat kaydedilir | 8/8 test geçti; Laya kapalıyken `completed_with_errors` | **Geçti** |
| `TC-API-09` | FR-017–FR-022, FR-024 | Arama, filtre, sıralama, sayfalama ve detay | Türkçe adlar, boş değerler, 18 demo abone | Filtre sayfalamadan önce uygulanır; `IŞIK` = `ışık`; değeri olmayan kayıt sonda | Her kayıt sayfalarda bir kez göründü; demo sonuçları şemaya uydu | **Geçti** |
| `TC-API-10` | FR-020 | İnceleme kaydı | Aynı sonucu iki kullanıcının incelemesi | İlk kullanıcı ve ilk zaman korunur; okumak inceleme sayılmaz | Eşzamanlı isteklerde de tek inceleyen kaldı | **Geçti** |
| `TC-API-11` | FR-029, FR-030, FR-033 | Onay ve ret | Ücretli teklif ve kaynaksız rehber | Onayda kaynak harcanır ve takip açılır; rette kaynak serbest kalır, takip açılmaz | Beklenen kaynak hareketi; rehberde kaynak değişmedi | **Geçti** |
| `TC-API-12` | FR-033, FR-054 | Kararın kesinliği ve yarış durumları | İkinci karar, eşzamanlı iki karar, eski öneri, kayıt hatası | Tek karar kaydedilir; 409 ya da 503 döner, hatada hiçbir şey değişmez | Kaynak bir kez hareket etti; yeni analizle aynı anda verilen karar kilitlenmedi | **Geçti** |
| `TC-API-13` | FR-034–FR-039 | Takip listesi ve özeti | Onaylı, reddedilen ve kararsız öneriler | Yalnız onaylananlar; özet filtreden etkilenmez; sonuç uydurulmaz | Kayıtlar "Sonuç bekliyor", bitiş tarihi boş | **Geçti** |
| `TC-API-14` | FR-050, FR-051, NFR-007–NFR-010 | Giriş, zaman aşımı, pasif hesap ve oturumsuz istek | Yanlış parola, pasif hesap, süresi dolan oturum | Giriş ve sağlık kontrolü dışında oturumsuz her istek 401 | Beklenen kodlar; günlüklerde parola ve çerez yok | **Geçti** |
| `TC-API-15` | FR-041, FR-043–FR-047 | Kullanıcı ve ayar yönetimi | İki rol; 4, 5, 120, 121 dakika | Yetkili 403; korumalı hesap 409; yalnız 5–120 tam sayı kabul | Geçersiz değerde eski ayar kaldı; parola özeti hiçbir yanıtta yok | **Geçti** |
| `TC-API-16` | NFR-023 | SQL parçası içeren girdi | `subscriber_id` içinde SQL metni | Metin olarak saklanır, çalıştırılmaz | Kayıt olduğu gibi okundu, tablo değişmedi | **Geçti** |
| `TC-API-17` | NFR-018, NFR-022 | README ile sıfırdan kurulum | Boş klasör, yeni sanal ortam, boş veritabanı | Kurulum, parola belirleme, sunucu ve README'deki `curl` komutları çalışır | 6 komut da çalıştı; abone listesi analiz sürerken 409 `analysis_not_ready`, bitince 9 abone döndü. Gerçek modelle iki analiz `completed` | **Geçti** |

## 3. Karşılaştırmada bulunan farklar

Üçü de yalnız API belgesindeydi; yanıtların içeriği sözleşmeye zaten uyuyordu.

| İşlem | Fark | Düzeltme |
|---|---|---|
| `GET /api/health` | `status` alanı belgede yoktu | Yanıt modeli eklendi |
| `POST /api/imports` | Dosya zorunlu görünmüyordu | Belgede zorunlu yapıldı; eksik dosya yine `file_required` döner |
| `POST /api/session` | Giriş, oturum istiyor görünüyordu | Belgede herkese açık |

Yeni testlerin hata yakaladığını görmek için koda geçici olarak 9 hata eklendi (ör. yanlış durum kodu, fazladan
alan, değişen sayfa sınırı, karışan hata kodu). Dokuzunda da test kaldı; değişiklikler geri alındı.

## 4. Kapsam dışı

- React ekranlarıyla tarayıcı denemesi ve NFR-001, NFR-002 için uçtan uca süre ölçümü yapılmadı.
- FR-023, FR-025, FR-031, FR-040 gibi ekran davranışı isteyen isterler burada sınanmadı.
- README denemesinde ML paketleri yeniden indirilmedi (yaklaşık 1,3 GB); kurulu paketler kullanıldı.

## 5. Yeniden çalıştırma

`backend/.env` içinde `TEST_DATABASE_URL` tanımlı ve model eğitilmiş olmalıdır. `backend` klasöründe:

```powershell
.venv\Scripts\python -m pytest -q
```
