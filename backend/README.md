# Akıllı Müşteri İlişkileri: FastAPI arka ucu

Sorumlu: Abdulsamet Pamuk · Görev Planı §4 · İsterler §4.1–4.2 (FR-001–FR-007, FR-014, FR-016, FR-052), NFR-011, NFR-014, NFR-015

Bu klasör şu an iki uç nokta içerir:
- `POST /api/imports`: CSV içe aktarma. En az bir kayıt yazılırsa analiz arka planda başlar.
- `GET /api/analyses/{analysis_id}`: analizin durumu (`pending | running | completed | failed`).

Analiz şimdilik **sahte analizörle** (`FakeAnalyzer`) yapılır; sonuçlar gerçek model çıktısı değildir ve
`summary.analyzer: "fake"` ile işaretlenir. Alp Eren'in `feat/ml-analysis` dalı main'e birleşince
gerçek `SubscriberAnalyzer` bağlanacak.

Kayıtlar ve analiz işleri şimdilik **bellekte** tutulur (Görev Planı §4 adım 4'teki test bileşeni).
Sunucu yeniden başlatılınca kayıtlar silinir. PostgreSQL bağlantısı Talha'nın şeması hazır olunca eklenecek.

CSV kuralları Alp Eren'in `ml/schema.py` modülünden alınır. Kurallar tek yerde tutulur.

## Kurulum (Windows 11)

Gerekenler: **Python 3.14.10** (İsterler Tablo 3). Kontrol: `py -3.14 --version`

PowerShell'de depo kök klasöründen:

```powershell
cd backend
py -3.14 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env      # isteğe bağlı; varsayılanlar zaten çalışır
```

## Çalıştırma

```powershell
cd backend
.venv\Scripts\python -m app
```

- Sunucu yalnızca bu bilgisayardan erişilebilir: `http://127.0.0.1:8000`
- Etkileşimli API belgesi: http://127.0.0.1:8000/docs. **POST /api/imports** → *Try it out* ile dosya yüklenebilir.
- Sağlık kontrolü: `GET /api/health` → `{"status":"ok"}`
- React geliştirme sunucusu (`npm run dev`, port 5173) ve önizleme modu (`npm run preview`, port 4173) için CORS izni açıktır (`localhost` ve `127.0.0.1`). Farklı adres gerekirse `.env` içindeki `CORS_ORIGINS` değiştirilir.
- Durdurmak için: `Ctrl+C`

## Testler

```powershell
cd backend
.venv\Scripts\python -m pytest -q
```

Doğrulama servisi arayüz ve HTTP olmadan da denenebilir (NFR-018):

```powershell
.venv\Scripts\python -m app.services.csv_import tests\fixtures\mixed_9_valid_1_invalid.csv
```

## POST /api/imports

- İstek: `multipart/form-data`, dosya alanının adı **`file`**, uzantı `.csv`, UTF-8, en fazla 10.000.000 bayt.
- Satır numaraları dosyadaki fiziksel satırdır: başlık **1**, ilk veri satırı **2**.
- `imported_count` yalnızca depoya başarıyla yazılan satırları sayar. Dosya bütünüyle reddedilirse hiçbir kayıt oluşmaz.
- En az bir kayıt yazıldıysa yanıta **`analysis_id`** eklenir ve analiz arka planda başlar. Yanıt analizin bitmesini beklemez. Hiç kayıt yazılmadıysa (tamamı hatalı, tamamı yinelenen ya da dosya reddedildi) `analysis_id` alanı yanıtta **yer almaz** ve analiz başlamaz. Analiz yalnızca bu yüklemede yeni yazılan kayıtları kapsar.
- Aynı `subscriber_id` + `snapshot_date` daha önce yüklendiyse önceki kayıt korunur, yeni satır reddedilir.
- Sayaç sütunları (`logins_last_30d` vb.) yalnızca ASCII rakamlardan oluşan, 0 ile 2.147.483.647 (PostgreSQL INTEGER) arasındaki tam sayılardır. ASCII dışı rakam (`²`, `١٢`), aşırı uzun sayı veya taşan tarih yalnızca o satırı reddeder; sunucu 500 dönmez.
- Baştaki sıfırlar atılır (`0005` → 5); binlerce sıfırla başlayan değer de böyle doğrulanır.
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
| 10 MB sınırı aşıldı | 413 | `file_too_large` |
| Kayıtlar depoya yazılamadı | 503 | `storage_error` |

### Örnek istekler ve yanıtlar

Senaryo dosyaları `tests/fixtures/` klasöründedir; ayrıntılar [fixtures/README.md](tests/fixtures/README.md) dosyasında.
Aşağıdaki komutlar `backend` klasöründe, sunucu açıkken ikinci bir PowerShell penceresinde çalıştırılır.

**1. Tamamen geçerli dosya**

```powershell
curl.exe -s -F "file=@tests\fixtures\valid_10.csv" http://127.0.0.1:8000/api/imports
```

```json
HTTP 200
{"imported_count": 10, "rejected_count": 0, "errors": [], "analysis_id": "9f2c4e7a1b8d4c03a5e6f7081920a3b4"}
```

`analysis_id` her yüklemede farklıdır (32 karakterlik onaltılık metin).

**2. Zorunlu sütunu eksik dosya**

```powershell
curl.exe -s -F "file=@tests\fixtures\missing_column.csv" http://127.0.0.1:8000/api/imports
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
curl.exe -s -F "file=@tests\fixtures\mixed_9_valid_1_invalid.csv" http://127.0.0.1:8000/api/imports
```

```json
HTTP 200
{
  "imported_count": 9,
  "rejected_count": 1,
  "errors": [
    {"row": 7, "message": "Geciken ödeme sayısı toplam ödeme sayısını aşamaz."}
  ],
  "analysis_id": "931157bcb94b49ef938ef5a47f51559d"
}
```

**Diğer ret yanıtları**

```json
HTTP 422  {"code": "duplicate_columns", "message": "CSV dosyasında aynı sütun başlığı birden fazla kez yer alıyor: subscriber_id. Her sütun yalnızca bir kez bulunmalıdır.", "duplicate_columns": ["subscriber_id"]}
HTTP 422  {"code": "empty_column_headers", "message": "CSV başlık satırında adı boş sütun var (13., 14. sütun). Her sütunun bir adı olmalıdır; boş sütunları silip tekrar deneyin.", "empty_column_positions": [13, 14]}
HTTP 422  {"code": "empty_csv", "message": "CSV dosyasında içe aktarılabilecek veri satırı bulunmuyor."}
HTTP 422  {"code": "invalid_csv", "message": "CSV dosyası UTF-8 kodlamasıyla okunamadı. Dosyayı UTF-8 olarak kaydedip tekrar deneyin."}
HTTP 422  {"code": "file_required", "message": "Yüklenecek bir CSV dosyası seçin (form alanı: file)."}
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
  ]
}
```

## GET /api/analyses/{analysis_id}

Yükleme yanıtındaki `analysis_id` ile analizin durumu sorgulanır. Ön yüz bu adresi birkaç saniyede
bir çağırır, `status` `completed` ya da `failed` olunca izlemeyi bırakır (NFR-014).

| `status` | Anlamı |
|---|---|
| `pending` | İş oluşturuldu, henüz başlamadı. `started_at` ve `summary` null. |
| `running` | Analiz sürüyor. `summary` null. |
| `completed` | Bütün kayıtlar için sonuç üretildi. `summary` dolu. Risk tahmini yapılamayan abone varsa `failed_count` ile ve mesajda bildirilir. |
| `failed` | Analiz yarıda kaldı. **Hiçbir sonuç saklanmaz**, `summary` null, `message` nedeni verir. Yüklenen kayıtlar silinmez (NFR-015). |

```powershell
curl.exe -s http://127.0.0.1:8000/api/analyses/931157bcb94b49ef938ef5a47f51559d
```

```json
HTTP 200
{
  "analysis_id": "931157bcb94b49ef938ef5a47f51559d",
  "status": "completed",
  "message": "Analiz tamamlandı: 9 abone analiz edildi.",
  "subscriber_count": 9,
  "analyzed_count": 9,
  "failed_count": 0,
  "created_at": "2026-12-17T11:15:22.223984Z",
  "started_at": "2026-12-17T11:15:22.224566Z",
  "finished_at": "2026-12-17T11:15:22.224780Z",
  "summary": {
    "analyzer": "fake",
    "total_subscribers": 9,
    "churn_completed": 9,
    "churn_failed": 0,
    "loyalty_completed": 9,
    "loyalty_failed": 0,
    "laya_classified": 6,
    "laya_no_message": 3,
    "laya_failed": 0,
    "recommendations_created": 6,
    "risk_thresholds": {"low_max": 0.16, "medium_max": 0.54}
  }
}
```

Başarısız analiz örneği:

```json
HTTP 200
{"analysis_id": "...", "status": "failed", "message": "Analiz tamamlanamadı; hiçbir analiz sonucu kaydedilmedi. Neden: Analiz bileşeni beklenmeyen bir hata verdi.", "analyzed_count": 0, "failed_count": 0, "summary": null, "...": "..."}
```

Bilinmeyen kimlik (ör. sunucu yeniden başlatıldıktan sonra):

```json
HTTP 404
{"code": "analysis_not_found", "message": "Bu kimlikle bir analiz bulunamadı. Sunucu yeniden başlatıldıysa analiz kaydı silinmiş olabilir."}
```

## Klasör yapısı

```text
backend/
  app/
    main.py               uygulama ve CORS ayarı
    config.py             .env / ortam değişkenleri (NFR-022)
    dependencies.py       depo, analiz kaydı ve analizör bağımlılıkları
    api/                  HTTP uç noktaları (health, imports, analyses)
    services/
      csv_import.py       dosya ve satır doğrulama, tipli kayda dönüşüm
      importer.py         doğrula → kaydet → özetle akışı
      analyzer.py         Analyzer arayüzü ve geçici FakeAnalyzer
      analysis_jobs.py    analiz işini çalıştırma ve sonucu doğrulama
    repositories/
      base.py             depo arayüzü
      memory.py           bellek içi abone deposu
      analysis_jobs.py    bellek içi analiz iş kaydı
  tests/
    fixtures/             senaryo CSV'leri ve üretim betiği
```
