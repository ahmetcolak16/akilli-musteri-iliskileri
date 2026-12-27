# Akıllı Müşteri İlişkileri: FastAPI arka ucu

Sorumlu: Abdulsamet Pamuk · Görev Planı §4 · İsterler §4.1–4.2 (FR-001–FR-007, FR-014, FR-016, FR-052), NFR-011, NFR-014, NFR-015

Sağlık kontrolü ve giriş dışındaki bütün işlemler oturum ister. Uç noktalar:
- `POST`, `GET`, `DELETE /api/session`: giriş, aktif kullanıcı, çıkış.
- `POST /api/imports`: CSV içe aktarma. En az bir kayıt yazılırsa analiz arka planda başlar.
- `GET /api/analyses/{analysis_id}`: analizin durumu (`pending | running | completed | completed_with_errors | failed`).
- `GET /api/analyses/{analysis_id}/subscribers`: analizdeki aboneler; arama, filtre, sıralama ve sayfalama.
- `GET /api/results/{analysis_result_id}`: tek abonenin ayrıntısı.
- `PUT /api/results/{analysis_result_id}/review`: aboneyi "incelendi" yapar.
- `POST /api/recommendations/{recommendation_id}/decision`: öneriyi onaylama ya da reddetme (yalnız Müşteri İlişkileri Yetkilisi).
- `GET /api/analyses/{analysis_id}/outcomes`: onaylanan önerilerin takip listesi ve özeti.
- `GET /api/users`, `PATCH /api/users/{user_id}/status`: hesap listesi ve hesabı pasife alma (yalnız Sistem Yöneticisi).
- `GET`, `PUT /api/settings`: oturum süresi ve bildirim ayarı (yalnız Sistem Yöneticisi).

Yanıtlar ortak ekip sözleşmesine (1.2 taslağı, `tests/contract/hedef_openapi.json`) uyar.

Analizi Alp Eren'in `ml.analyzer.SubscriberAnalyzer` sınıfı yapar (churn, sadakat, Laya, öneri).
Kurulumu aşağıda, "Gerçek analiz modeli" başlığındadır.

Kayıtların nereye yazıldığını `backend/.env` içindeki `DATABASE_URL` belirler:

| `DATABASE_URL` | Kayıtlar | Analiz |
|---|---|---|
| Tanımlı | PostgreSQL'de kalıcı. Aboneler, analiz ve aralarındaki bağlantılar tek işlemde yazılır | Sonuçlar, değerlendirilen seçenekler ve öneriler tek işlemde yazılır |
| Tanımlı değil | Yazılamaz: hesaplar PostgreSQL'de olduğu için giriş yapılamaz, işlemler 500 döner | Yok |

Sunucu açılırken hangisini kullandığını pencereye yazar. Önceki kapanışta yarıda kalan analizleri de
`failed` yapar; aynı veritabanını kullanan başka bir sunucu açıksa bu temizliği atlar.

CSV kuralları Alp Eren'in `ml/schema.py` modülünden alınır. Kurallar tek yerde tutulur.

## Kurulum (Windows 11)

Gerekenler: **Python 3.14.10** (İsterler Tablo 3). Kontrol: `py -3.14 --version`

PowerShell'de depo kök klasöründen:

```powershell
cd backend
py -3.14 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

### PostgreSQL bağlantısı

1. Talha'nın `database/README.md` adımlarıyla şemayı kurun (`01_schema.sql`, `02_app_role.sql`, `V001`–`V005`).
2. `akilli_musteri_app` parolasını `%APPDATA%\postgresql\pgpass.conf` dosyasına ekleyin:
   `127.0.0.1:5432:*:akilli_musteri_app:PAROLA`. Parola `.env` dosyasına ya da Git'e yazılmaz.
3. `.env` içindeki `DATABASE_URL` satırının başındaki `#` işaretini kaldırın.

Backend `PGPASSWORD` ortam değişkenini kullanmaz; başka projeden kalan değer bağlantıyı bozmaz.
Veritabanı kapalıysa sunucu yine açılır; oturum denetlenemediği için istekler 5 saniye sonra 500 döner.

### Demo hesaplarının parolası

Talha'nın `admin` (Sistem Yöneticisi) ve `yetkili` (Müşteri İlişkileri Yetkilisi) hesaplarının bilinen
bir parolası yoktur. Her bilgisayarda bir kez belirlenir; parola ekranda görünmez ve Git'e girmez:

```powershell
.venv\Scripts\python scripts\set_password.py yetkili
.venv\Scripts\python scripts\set_password.py admin
```

### Gerçek analiz modeli

`ml/analyzer.py` Alp'in `feat/ml-analysis` dalındadır; bu dal birleşmeden gerçek analiz çalışmaz.
Churn model dosyası Git'te tutulmaz, her bilgisayarda bir kez eğitilir. Depo kök klasöründen:

```powershell
backend\.venv\Scripts\python -m pip install -r ml\requirements.txt   # yaklaşık 1,3 GB
backend\.venv\Scripts\python -m ml.generate_data --seed 42
backend\.venv\Scripts\python -m ml.train_churn
```

Laya modeli (yaklaşık 680 MB) ilk destek mesajında Hugging Face'ten indirilir. Sonraki
analizlerde internet gerekmez. Sunucu açıldıktan sonraki ilk analiz, Laya belleğe yüklendiği
için birkaç saniye uzun sürer.

Analizörü `.env` içindeki `ANALYZER` seçer:

| `ANALYZER` | Davranış |
|---|---|
| `real` (varsayılan) | Gerçek model. Yüklenemezse **sahteye geçilmez**: sunucu açılır, kayıtlar saklanır, yeni analizler `failed` olur. Nedeni sunucu penceresinde yazar. |
| `fake` | Model gerektirmeyen örnek sonuçlar; yalnız geliştirme içindir. Sunucu açılırken uyarı verir. |

Yalnız Laya çalışmazsa churn, sadakat ve öneriler yine kaydedilir; durum `completed_with_errors` olur.

## Çalıştırma

```powershell
cd backend
.venv\Scripts\python -m app
```

- Sunucu yalnızca bu bilgisayardan erişilebilir: `http://127.0.0.1:8000`
- Etkileşimli API belgesi: http://localhost:8000/docs. Önce **POST /api/session** ile giriş yapılır; sayfadaki sonraki istekler çerezi kendiliğinden gönderir.
- Sağlık kontrolü: `GET /api/health` → `{"status":"ok"}`
- React geliştirme sunucusu (`npm run dev`, port 5173) ve önizleme modu (`npm run preview`, port 4173) için CORS izni açıktır (`localhost` ve `127.0.0.1`). Farklı adres gerekirse `.env` içindeki `CORS_ORIGINS` değiştirilir.
- Durdurmak için: `Ctrl+C`

### Baştan sona deneme

`/docs` sayfasında, `yetkili` hesabıyla. Kimlikler her veritabanında farklıdır; bir önceki yanıttan alınır.

1. `POST /api/session` → giriş.
2. `POST /api/imports`, `tests/fixtures/mixed_9_valid_1_invalid.csv` → 9 kabul, 1 ret (satır 7) ve `analysis_id`.
3. `GET /api/analyses/{analysis_id}` → `completed` olana kadar yinelenir.
4. `GET /api/analyses/{analysis_id}/subscribers` → 9 abone; birinin `analysis_result_id` değeri alınır.
5. `GET /api/results/{analysis_result_id}` → ayrıntı ve öneri. `PUT .../review` → "incelendi".
6. `has_recommendation: true` ise `POST /api/recommendations/{recommendation_id}/decision` → 201.
7. `GET /api/analyses/{analysis_id}/outcomes` → onaylanan kayıt tanımlı sentetik senaryo sonucunu; eşleşme yoksa "Sonuç bekliyor" durumunu gösterir.

Aynı CSV aynı veritabanına ikinci kez yüklenirse 0 kabul döner ve analiz başlamaz.

## Testler

```powershell
cd backend
.venv\Scripts\python -m pytest -q
```

`tests/db/` gerçek PostgreSQL ister ve `.env` içindeki `TEST_DATABASE_URL` ile çalışır. Adres tanımlı
değilse bu testler atlanır (`skipped`). Veritabanı adı `_test` ile bitmiyorsa çalışmayı reddeder. Bu testler
kayıt silmez; her çalıştırma test veritabanına kendine özgü kimliklerle yeni kayıt ekler.

Testler sahte analizörle çalışır. `tests/ml/` gerçek modeli dener; model, ML paketleri ya da Laya
bilgisayarda yoksa atlanır. Test sırasında model indirilmez.

`test_openapi_contract.py`, üretilen API belgesini 15 işlem için hedef sözleşmeyle karşılaştırır.
`db/test_contract_end_to_end.py` iş akışını baştan sona çalıştırır ve sözleşmedeki 25 hata kodunun hepsini üretir.
Son sonuçlar: [docs/test-records/backend_test_records.md](../docs/test-records/backend_test_records.md).

Doğrulama servisi arayüz ve HTTP olmadan da denenebilir (NFR-018):

```powershell
.venv\Scripts\python -m app.services.csv_import tests\fixtures\mixed_9_valid_1_invalid.csv
```

## Oturum: /api/session

| İstek | Başarılı | Hata |
|---|---|---|
| `POST` `{"username": "...", "password": "..."}` | 200, kullanıcı bilgisi ve `session` çerezi | 401 `invalid_credentials`, 403 `account_inactive` (parola doğru, hesap pasif) |
| `GET` | 200, aktif kullanıcı | 401 `session_invalid` |
| `DELETE` | 200 `{"logged_out": true}` | 401 `session_invalid` |

- Çerez `HttpOnly`, `Secure`, `SameSite=Lax`; JavaScript okuyamaz. Tarayıcılar `Secure` çerezi `http://localhost` için kabul eder.
- Oturum, `system_settings.session_timeout_minutes` (başlangıçta 30) dakika istek gelmezse kapanır. Her istek süreyi baştan başlatır.
- Hesap pasife alınırsa ya da parolası değişirse açık oturumları bir sonraki istekte kapanır. Sunucu yeniden başlarsa herkes tekrar giriş yapar.
- Kullanıcı ve rol yalnız oturumdan alınır; istekle gönderilen kullanıcı kimliği dikkate alınmaz.

**React için:** Sayfa ile API aynı adı kullanmalıdır. Sayfa `localhost:5173`, API `127.0.0.1:8000` ise giriş 200
döner ama tarayıcı çerezi geri göndermez, sonraki istekler 401 alır (Chrome'da denendi). En kolayı Vite
proxy'sidir; istekler `/api/...` diye yazılır ve CORS da gerekmez:

```js
// vite.config.js
server: { proxy: { "/api": "http://127.0.0.1:8000" } }
```

Proxy kullanılmazsa API adresi `http://localhost:8000` yazılmalı ve her `fetch` `credentials: "include"` almalıdır.

## POST /api/imports

- İstek: `multipart/form-data`, dosya alanının adı **`file`**, uzantı `.csv`, UTF-8, en fazla 10.000.000 bayt.
- Satır numaraları dosyadaki fiziksel satırdır: başlık **1**, ilk veri satırı **2**.
- `imported_count` yalnızca depoya başarıyla yazılan satırları sayar. Dosya bütünüyle reddedilirse hiçbir kayıt oluşmaz.
- En az bir kayıt yazıldıysa **`analysis_id`** sayı metni olarak döner (ör. `"1"`) ve analiz arka planda başlar. Yanıt analizin bitmesini beklemez. Hiç kayıt yazılmadıysa (tamamı hatalı ya da tamamı yinelenen) değer **`null`** olur ve analiz başlamaz. Analiz yalnızca bu yüklemede yeni yazılan kayıtları kapsar.
- Aynı `subscriber_id` + `snapshot_date` daha önce yüklendiyse önceki kayıt korunur, yeni satır reddedilir.
- Sayaç sütunları (`logins_last_30d` vb.) yalnızca ASCII rakamlardan oluşan, 0 ile 2.147.483.647 (PostgreSQL INTEGER) arasındaki tam sayılardır. ASCII dışı rakam (`²`, `١٢`), aşırı uzun sayı veya taşan tarih yalnızca o satırı reddeder; sunucu 500 dönmez.
- Baştaki sıfırlar atılır (`0005` → 5); binlerce sıfırla başlayan değer de böyle doğrulanır.
- `subscriber_id` en fazla 255 karakterdir. Veritabanındaki benzersizlik dizini çok uzun kimliği alamaz ve tek satır bütün yüklemeyi düşürürdü.
- Herhangi bir hücrede NUL (`\x00`) karakteri varsa satır reddedilir, çünkü PostgreSQL metin alanları bu karakteri saklayamaz.
- Başlık satırında adı boş ya da yalnızca boşluktan oluşan sütun varsa dosya bütünüyle reddedilir.
- Bütün hücreleri boş olan satırlar (ör. `,,,,`) ve veri satırları arasındaki boş satırlar hatalı satır olarak bildirilir. Yalnızca dosya sonundaki boş satırlar yok sayılır.

| Durum | HTTP | `code` |
|---|---|---|
| Dosya işlendi (geçerli satır olsun olmasın) | 200 | (özet döner) |
| Zorunlu sütun eksik | 422 | `missing_required_columns` (+ `missing_columns`) |
| Aynı sütun başlığı birden fazla kez var | 422 | `duplicate_columns` (+ `duplicate_columns`) |
| Adı boş ya da yalnızca boşluk olan sütun başlığı var | 422 | `empty_column_headers` (+ `empty_column_positions`, 1'den başlayan sütun sırası) |
| Boş dosya veya yalnızca başlık | 422 | `empty_csv` |
| UTF-8 değil, CSV olarak okunamıyor veya `.csv` değil | 422 | `invalid_csv` |
| Eğitim etiketi `churned_next_30d` sütunu var | 422 | `unexpected_label_column` |
| `file` alanı gönderilmedi | 422 | `file_required` |
| `file` alanında dosya yerine metin var ya da istek gövdesi okunamadı | 422 | `validation_error` |
| 10 MB sınırı aşıldı | 413 | `file_too_large` |
| Kayıtlar depoya yazılamadı | 503 | `storage_error` |
| Beklenmeyen hata (ayrıntı yalnızca sunucu günlüğünde) | 500 | `internal_error` |

### Örnek istekler ve yanıtlar

Senaryo dosyaları `tests/fixtures/` klasöründedir; ayrıntılar [fixtures/README.md](tests/fixtures/README.md) dosyasında.
Aşağıdaki komutlar `backend` klasöründe, sunucu açıkken ikinci bir PowerShell penceresinde çalıştırılır.
Önce giriş yapılır; oturum çerezi geçici bir dosyada tutulur ve sonraki komutlar onu gönderir:

```powershell
curl.exe -s -c $env:TEMP\cerez.txt -H "Content-Type: application/json" -d '{\"username\":\"yetkili\",\"password\":\"PAROLANIZ\"}' http://localhost:8000/api/session
```

Adres `localhost` olmalıdır; `curl` `Secure` çerezi `http://127.0.0.1` adresine göndermez. Yanıtta Türkçe harfler
bozuk görünürse önce `chcp 65001` çalıştırılır; veri doğrudur.

**1. Tamamen geçerli dosya**

```powershell
curl.exe -s -b $env:TEMP\cerez.txt -F "file=@tests\fixtures\valid_10.csv" http://localhost:8000/api/imports
```

```json
HTTP 200
{"imported_count": 10, "rejected_count": 0, "errors": [], "analysis_id": "1"}
```

`analysis_id` her yüklemede farklıdır. Metin olarak taşınır; React'te sayıya çevrilmemelidir.

**2. Zorunlu sütunu eksik dosya**

```powershell
curl.exe -s -b $env:TEMP\cerez.txt -F "file=@tests\fixtures\missing_column.csv" http://localhost:8000/api/imports
```

```json
HTTP 422
{
  "code": "missing_required_columns",
  "message": "CSV dosyasında zorunlu sütun eksik.",
  "missing_columns": ["subscriber_id"]
}
```

**3. 9 geçerli + 1 hatalı satır**

```powershell
curl.exe -s -b $env:TEMP\cerez.txt -F "file=@tests\fixtures\mixed_9_valid_1_invalid.csv" http://localhost:8000/api/imports
```

```json
HTTP 200
{
  "imported_count": 9,
  "rejected_count": 1,
  "errors": [
    {"row": 7, "message": "Geciken ödeme sayısı toplam ödeme sayısını aşamaz."}
  ],
  "analysis_id": "2"
}
```

**Diğer ret yanıtları**

```json
HTTP 422  {"code": "duplicate_columns", "message": "CSV dosyasında aynı sütun başlığı birden fazla kez yer alıyor: subscriber_id. Her sütun yalnızca bir kez bulunmalıdır.", "duplicate_columns": ["subscriber_id"]}
HTTP 422  {"code": "empty_column_headers", "message": "CSV başlık satırında adı boş sütun var (13., 14. sütun). Her sütunun bir adı olmalıdır; boş sütunları silip tekrar deneyin.", "empty_column_positions": [13, 14]}
HTTP 422  {"code": "empty_csv", "message": "CSV dosyasında içe aktarılabilecek veri satırı bulunmuyor."}
HTTP 422  {"code": "invalid_csv", "message": "CSV dosyası UTF-8 kodlamasıyla okunamadı. Dosyayı UTF-8 olarak kaydedip tekrar deneyin."}
HTTP 422  {"code": "file_required", "message": "Yüklenecek bir CSV dosyası seçin (form alanı: file)."}
HTTP 422  {"code": "validation_error", "message": "Gönderilen alanlar geçersiz."}
HTTP 413  {"code": "file_too_large", "message": "CSV dosyası en fazla 10 MB olabilir."}
```

**Aynı dosya ikinci kez yüklenirse** (örnek kısaltılmıştır):

```json
HTTP 200
{
  "imported_count": 0,
  "rejected_count": 10,
  "errors": [
    {"row": 2, "message": "Yinelenen kayıt: VAL-001 abonesinin 2026-12-07 tarihli kaydı sistemde zaten var. Önceki kayıt korundu."}
  ],
  "analysis_id": null
}
```

## GET /api/analyses/{analysis_id}

Yükleme yanıtındaki `analysis_id` ile analizin durumu sorgulanır. Ön yüz bu adresi birkaç saniyede
bir çağırır, `status` artık `pending` ya da `running` değilse izlemeyi bırakır (NFR-014).

| `status` | Anlamı |
|---|---|
| `pending` | İş oluşturuldu, henüz başlamadı. |
| `running` | Analiz sürüyor. |
| `completed` | Bütün kayıtlar için sonuç üretildi. |
| `completed_with_errors` | Bütün kayıtlar işlendi, bazılarında churn, sadakat ya da Laya sonuç üretemedi. Kaç abone olduğu `error_message` içinde yazar. Destek mesajının olmaması hata sayılmaz. |
| `failed` | Analiz yarıda kaldı. **Hiçbir sonuç saklanmaz**, nedeni `error_message` verir. Yüklenen kayıtlar silinmez (NFR-015). |

`resources` analizin bütçe ve destek kapasitesidir: kalan = başlangıç - ayrılan - tüketilen.
PostgreSQL'de bu sayaçları yalnız Talha'nın tetikleyicileri değiştirir. Bellek deposu kaynak ayırmaz.

```powershell
curl.exe -s -b $env:TEMP\cerez.txt http://localhost:8000/api/analyses/1
```

```json
HTTP 200
{
  "analysis_id": "1",
  "status": "completed",
  "started_at": "2026-12-19T11:20:15.223984Z",
  "completed_at": "2026-12-19T11:20:15.224780Z",
  "analyzed_subscriber_count": 9,
  "error_message": null,
  "resources": {
    "initial_budget_try": 2500.0,
    "initial_support_slots": 15,
    "reserved_budget_try": 179.7,
    "reserved_support_slots": 2,
    "consumed_budget_try": 0.0,
    "consumed_support_slots": 0,
    "remaining_budget_try": 2320.3,
    "remaining_support_slots": 13
  }
}
```

```json
HTTP 404  {"code": "analysis_not_found", "message": "İstenen analiz bulunamadı."}
HTTP 422  {"code": "validation_error", "message": "Gönderilen alanlar geçersiz."}
```

Kimlik sayı değilse 422, sayı ama böyle bir analiz yoksa 404 döner. PostgreSQL'de numaralar
sunucu kapansa da sürer; bellek deposunda yeniden 1'den başlar.

## GET /api/analyses/{analysis_id}/subscribers

Biten analizin abonelerini listeler. Filtreler birlikte uygulanır, sayfalamadan önce bütün kümede
çalışır. `total`, filtreye uyan bütün kayıtların sayısıdır. PostgreSQL gerekir.

| Parametre | Değer | Not |
|---|---|---|
| `page`, `page_size` | 1'den başlar; en çok 100 | Yazılmazsa 1 ve 20. Son sayfadan sonrası boş `items` döner |
| `q` | Metin | Ad ve ana risk sinyalinde arar. Türkçe büyük/küçük harf farkı yoktur (`IŞIK` = `ışık`) |
| `risk_level` | `Düşük`, `Orta`, `Yüksek` | |
| `review_status` | `reviewed`, `unreviewed` | |
| `decision` | `approved`, `rejected`, `undecided` | `undecided` kararı olmayan herkestir; teklif çıkmayan aboneler de buna girer |
| `category` | `Ödeme`, `Teknik Sorun`, `İptal Talebi`, `Diğer` | |
| `cancellation_intent` | `true`, `false` | `false` yalnız "Hayır" sonucudur; mesajı olmayan ya da sınıflandırılamayan gelmez |
| `last_login_window` | `day0`, `last7`, `last30` | Kayıt gününe göre 0, 0–6, 0–29 gün (UTC). Girişi bilinmeyen gelmez |
| `sort` | `risk_desc`, `risk_asc`, `name_asc`, `last_login_desc` | Yazılmazsa `risk_desc`. Değeri olmayan kayıt hep sondadır |

```powershell
curl.exe -s -b $env:TEMP\cerez.txt "http://localhost:8000/api/analyses/1/subscribers?page_size=5&sort=risk_desc"
```

| Durum | HTTP | `code` |
|---|---|---|
| Analiz yok | 404 | `analysis_not_found` |
| Analiz sürüyor ya da `failed` | 409 | `analysis_not_ready` |
| Geçersiz filtre, sayfa ya da sıralama | 422 | `validation_error` |

## GET /api/results/{analysis_result_id}

Listedeki `analysis_result_id` ile abonenin ayrıntısını verir: listedeki alanlar, destek mesajı,
ödeme sayıları, sadakat göstergeleri ve öneri. Olmayan kimlik 404 `result_not_found` döner.

- Okumak inceleme kaydı **oluşturmaz**; `review_status` değişmez.
- Bir bileşen sonuç üretemediyse `error` kısa bir Türkçe metindir. Teknik ayrıntı veritabanında kalır.
- `is_current: false`, aynı abone için daha yeni bir analizin bu önerinin yerini aldığını gösterir.

## PUT /api/results/{analysis_result_id}/review

Abone detayı ekranda açıldığında çağrılır ve sonucu "incelendi" yapar. İlk inceleyen kullanıcı ve ilk
zaman saklanır; tekrar çağrılırsa aynı kayıt döner. Teklif çıkmayan sonuç da incelenebilir. Aynı abonenin
yeni analizdeki sonucu yeniden `unreviewed` başlar.

```json
HTTP 200  {"review_status": "reviewed", "reviewed_at": "2026-12-19T12:40:11.250000Z", "reviewed_by_user_id": "2"}
```

## POST /api/recommendations/{recommendation_id}/decision

Gövde `{"decision": "approved"}` ya da `{"decision": "rejected"}`. Yalnız Müşteri İlişkileri Yetkilisi karar
verebilir; Sistem Yöneticisi 403 alır. `recommendation_id`, abone ayrıntısındaki öneriden gelir.

```json
HTTP 201  {"decision_id": "90", "recommendation_id": "82", "decision": "approved", "decided_at": "2026-12-19T14:02:00Z", "resource_status": "consumed", "outcome_status": "Sonuç bekliyor"}
```

| Karar | Ayrılan bütçe ve destek hakkı | Takip |
|---|---|---|
| Onay | Harcanır (`consumed`) | Tanımlı demo sonucu veya "Sonuç bekliyor" kaydı açılır, bitiş tarihi boştur |
| Ret | Serbest kalır (`released`) | Açılmaz, yeni teklif de üretilmez |

Kaynak gerektirmeyen kullanım rehberinde `resource_status` iki kararda da `none` kalır.

| Hata | Anlamı |
|---|---|
| 404 `recommendation_not_found` | Böyle bir öneri yok |
| 409 `no_actionable_offer` | Kayıtta uygulanacak teklif yok |
| 409 `decision_already_recorded` | Karar daha önce verildi; aynı kararı yeniden göndermek de bu yanıtı alır |
| 409 `recommendation_superseded` | Daha yeni bir analiz bu önerinin yerini aldı |
| 503 `decision_storage_error` | Kayıt yazılamadı; karar, takip ve kaynak birlikte geri alınır |

- Karar kesindir, geri alınamaz. Aynı anda gelen iki istekten yalnız biri kaydedilir, kaynak bir kez hareket eder.
- Yeni bir analiz önerileri yazarken gelen karar kısa süre bekler; ikisi birbirini düşürmez.

## GET /api/analyses/{analysis_id}/outcomes

Yalnız onaylanan teklifleri listeler, son onaylanan en üsttedir. Reddedilen, karar verilmeyen ve teklif çıkmayan
aboneler girmez. Parametreler: `page` (1), `page_size` (20, en çok 100), `outcome_status`
(`Sonuç bekliyor | Geri döndü | Dönmedi`). İki rol de görebilir. Analiz yoksa 404 `analysis_not_found`;
bitmemiş analizde liste boştur.

- `summary` (`returned_count`, `not_returned_count`, `pending_count`) bütün onaylı takipleri sayar; filtre ve sayfa
  değiştirmez. `total` ise filtreye uyanların sayısıdır.
- Takip süresi ekipçe kararlaşmadığı için `followup_ends_at` boştur. Sonucu değiştiren bir işlem sözleşmede yoktur;
  API yalnızca önceden tanımlı örnek senaryoları uygular; eşleşmeyen kayıtlar "Sonuç bekliyor" kalır. Küçük örnek JSON ve 1000 abonelik sabit CSV kullanılır, gerçek müdahale başarısı ölçülmez. Eski boş takipler sunucu açılışında doldurulur; kararlar ve bütçe değişmez.
- `is_simulated_scenario: true` olan kayıtta ekran sentetik senaryo etiketi göstermelidir.

## Kullanıcılar ve ayarlar: /api/users, /api/settings

Yalnız Sistem Yöneticisi kullanabilir; Müşteri İlişkileri Yetkilisi 403 `forbidden` alır.

| İstek | Başarılı | Hata |
|---|---|---|
| `GET /api/users?page=1&page_size=20` | 200, kimliğe göre sıralı hesaplar ve `total` | 422 |
| `PATCH /api/users/{user_id}/status` `{"status": "inactive"}` | 200, hesabın son hali | 404 `user_not_found`, 409 `protected_account`, 422 |
| `GET /api/settings` | 200 | |
| `PUT /api/settings` `{"session_timeout_minutes": 45, "notifications_enabled": true}` | 200, kaydedilen değerler | 422 |

- Parola özeti hiçbir yanıtta yoktur.
- Korumalı hesaba (`admin`) gönderilen her durum isteği 409 alır, aynı durum gönderilse bile.
- Pasife alınan kullanıcının sonraki isteği 401 alır. Yeni oturum süresi açık oturumlara da hemen uygulanır.
- Süre 5–120 arası tam sayıdır. İki ayar birlikte gönderilir; `"45"` metni, eksik ya da fazla alan 422 alır ve eski ayar kalır.
- Bütçe modu ve kaynak sayaçları bu işlemlerle değişmez.

## Klasör yapısı

```text
backend/
  app/
    main.py               uygulama ve CORS ayarı
    config.py             .env / ortam değişkenleri (NFR-022)
    dependencies.py       depo, analiz kaydı ve analizör bağımlılıkları
    db.py                 PostgreSQL bağlantı havuzu
    api/                  HTTP uç noktaları (health, session, imports, analyses, results, decisions, admin)
      schemas.py          sözleşmedeki yanıt modelleri
      errors.py           ortak hata biçimi
    services/
      csv_import.py       dosya ve satır doğrulama, tipli kayda dönüşüm
      importer.py         doğrula → kaydet → özetle akışı
      analyzer.py         Analyzer arayüzü ve FakeAnalyzer
      real_analyzer.py    Alp'in SubscriberAnalyzer sınıfını yükler ve bağlar
      analysis_jobs.py    analiz işini çalıştırma ve sonucu doğrulama
      security.py         parola özeti
      sessions.py         açık oturumlar (sunucu belleğinde)
      mapping.py          analizör çıktısı → tablo alanları → API yanıtı dönüşümleri
    repositories/
      base.py             depo arayüzü
      postgres_imports.py yüklemeyi PostgreSQL'e tek işlemde yazar
      postgres_analyses.py analiz durumunu okur, sonuçları tek işlemde yazar
      postgres_results.py abone listesi, detay ve inceleme kaydı
      postgres_decisions.py onay/ret kararı, takip kaydı ve takip listesi
      postgres_users.py   kullanıcı hesapları ve sistem ayarları
      memory.py           bellek içi abone deposu
      analysis_jobs.py    bellek içi analiz iş kaydı
  scripts/
    set_password.py       demo hesaplarının yerel parolası
  tests/
    db/                   gerçek PostgreSQL testleri
    ml/                   eğitilmiş model ve Laya ile uçtan uca testler
    contract/             ortak ekip sözleşmesi (paketten kopya)
    fixtures/             senaryo CSV'leri, üretim betiği ve Alp'in örnek çıktıları
```
