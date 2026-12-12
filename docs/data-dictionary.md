# Veri Sözlüğü (Data Dictionary)

**Proje:** BMT-315 Akıllı Müşteri İlişkileri — Web Tabanlı Müşteri Analizi ve Karar Destek Sistemi  
**Hazırlayan:** Alp Eren Solak (`feat/ml-data`)  
**İlgili İsterler:** Dİ-002, Dİ-004, İK-001, İK-005, `BMT315_Gorev_Plani.md` §2 ve §5

---

## 1. Yükleme CSV Şeması (12 Zorunlu Başlık)

Aşağıdaki 12 sütun başlığı, sisteme yüklenen tüm sentetik CSV dosyalarında **eksiksiz** olarak bulunmalıdır. Dosyalar **UTF-8** kodlamasında, **virgül (`,`)** ayraçlı ve en fazla **10.000.000 bayt (10 MB)** boyutunda olmalıdır.

| # | Sütun Adı | PostgreSQL Tipi | Hücre Zorunlu mu? | Anlamı ve İş Kuralı | Geçerli Değer Örneği |
|---|---|---|---|---|---|
| 1 | `subscriber_id` | `TEXT NOT NULL` | Evet | Sentetik abone kimliği. Boş metin kabul edilmez. Yeniden abone olan müşteride değişmez. `snapshot_date` ile birlikte benzersizdir. | `A001` |
| 2 | `full_name` | `TEXT NOT NULL` | Evet | Arayüzde gösterilen sentetik abone adı ve soyadı. Boş metin kabul edilmez. Yeniden abonelikte değişmez. | `Deniz Örnek` |
| 3 | `snapshot_date` | `DATE NOT NULL` | Evet | Kayıt (görüntü) tarihi. UTC takvim gününün sonundaki durumu temsil eder. Biçim: `YYYY-MM-DD`. | `2026-12-07` |
| 4 | `last_login_at` | `TIMESTAMPTZ` | Hayır (`NULL` olabilir) | Varsa saat dilimi içeren son giriş zamanı (`Z` UTC’yi belirtir). UTC tarihi `snapshot_date` tarihinden sonra olamaz ve giriş sayılarıyla tutarlı olmalıdır. | `2026-12-03T15:00:00Z` |
| 5 | `logins_last_30d` | `INTEGER NOT NULL` | Evet | Kayıt günü dâhil son 30 gündeki giriş sayısı (`>= 0`). `0` ise `usage_minutes_last_30d` da `0` olmalıdır. | `4` |
| 6 | `logins_prev_30d` | `INTEGER NOT NULL` | Evet | Son 30 günlük pencerenin hemen öncesindeki 30 gündeki giriş sayısı (`>= 0`). | `12` |
| 7 | `usage_minutes_last_30d` | `INTEGER NOT NULL` | Evet | Kayıt günü dâhil son 30 gündeki toplam kullanım dakikası (`>= 0`). `logins_last_30d = 0` iken `0` olmalıdır. | `95` |
| 8 | `subscription_started_at` | `DATE NOT NULL` | Evet | **Mevcut kesintisiz ücretli abonelik döneminin** başlangıç tarihi (`YYYY-MM-DD`). `snapshot_date` tarihinden sonra olamaz; yeniden abonelikte yeni dönem başlangıcına güncellenir. | `2026-03-10` |
| 9 | `payments_due_last_90d` | `INTEGER NOT NULL` | Evet | Kayıt günü dâhil son 90 gündeki ödeme yükümlülüğü sayısı (`>= 0`). `0` ise ödeme düzeni değerlendirilemez. | `3` |
| 10 | `late_payments_last_90d` | `INTEGER NOT NULL` | Evet | Son 90 gündeki geciken ödeme sayısı. `0 <= late_payments_last_90d <= payments_due_last_90d` olmalıdır. | `1` |
| 11 | `latest_support_message` | `TEXT` | Hayır (`NULL` olabilir) | Varsa son sentetik destek mesajı metni. Virgül veya satır sonu içeren metinler CSV içinde çift tırnak (`"..."`) ile sarılır ve satır sonları korunur. | `"Faturamda iki kez çekim görünüyor, iade rica ederim."` |
| 12 | `subscription_plan` | `TEXT NOT NULL` | Evet | Ücretli paket düzeyi. Boş bırakılamaz. Geçerli paketler: `Basic`, `Standard`, `Premium`. | `Premium` |

---

## 2. Kohort, Zaman Penceresi, Giriş Tutarlılığı ve CSV Kuralları

- **Aktif Ücretli Abone Kuralı:** CSV’deki her satır, `snapshot_date` tarihinde **aktif ücretli** durumda olan bir aboneyi temsil eder. Aktif ücretli aboneliği bulunmadığı tarihlerde müşteri için aktif abone kaydı oluşturulmaz.
- **Zaman Penceresi ve Veri Sızıntısı Önleme:**
  - `snapshot_date`, UTC takvim gününün sonundaki durumu gösterir.
  - Son 30 günlük (`logins_last_30d`, `usage_minutes_last_30d`) ve son 90 günlük (`payments_due_last_90d`, `late_payments_last_90d`) pencereler **kayıt gününü içerir**.
  - `logins_prev_30d`, son 30 günlük pencerenin hemen öncesindeki 30 günlük dönemi kapsar.
  - Eğitim ve çıkarım yalnızca kayıt günü sonuna kadar bilinen veriyi kullanır; geleceğe ait abonelik bitiş (`subscription_end_date`) veya yeniden abonelik (`resubscription_date`) bilgileri CSV’ye ve model girdilerine kesinlikle eklenmez.
- **Son Giriş Tarihi, Giriş Sayısı ve Kullanım Süresi Tutarlılık Kuralları:**
  - `logins_last_30d > 0` ve `last_login_at` biliniyorsa, son giriş tarihi **son 30 günlük pencere içinde** (`0 <= (snapshot_date - last_login_utc_date) <= 29` gün) olmalıdır.
  - `logins_last_30d = 0`, `logins_prev_30d > 0` ve `last_login_at` biliniyorsa, son giriş tarihi **önceki 30 günlük pencere içinde** (`30 <= (snapshot_date - last_login_utc_date) <= 59` gün) olmalıdır.
  - Her iki dönemde de giriş sayısı sıfır (`logins_last_30d = 0` ve `logins_prev_30d = 0`) ise, bilinen `last_login_at` tarihi **iki 30 günlük pencerenin dışında** (`>= 60` gün önce) olmalıdır.
  - Son giriş bilgisinin bilinmediği durumlarda `last_login_at` boş bırakılabilir (`NULL`).
  - `logins_last_30d = 0` ise `usage_minutes_last_30d` değeri de **`0`** olmalıdır.
- **Boş Değer (`NULL`) Politikası:**
  - Yalnızca `last_login_at` ve `latest_support_message` hücreleri boş bırakılabilir. Diğer 10 alanda değer zorunludur.
- **Çok Satırlı Mesajlar, Fiziksel Satır Numarası ve Yinelenen Kayıt Kuralı:**
  - Çift tırnak içindeki çok satırlı destek mesajlarının satır sonları (`\n`) korunur; hata bildirimlerinde sonraki kayıtların gerçek **fiziksel başlangıç satır numarası** raporlanır.
  - `(subscriber_id, snapshot_date)` ikilisi yalnızca **geçerli ve kabul edilmiş** satırlar arasında benzersizdir. Geçersiz olduğu için reddedilen bir satır, ardından gelen aynı kimlik-tarihli geçerli bir kaydın yinelenen kayıt olarak reddedilmesine neden olmaz.

---

## 3. Kronolojik Abonelik Dönemleri, Yeniden Abonelik ve `churned_next_30d`

Müşteriler aboneliklerini sonlandırdıktan sonra yeniden abone olabilir. Bu durum kronolojik abonelik dönemleriyle modellenir:

- Her müşterinin ücretli abonelik dönemleri birbiriyle çakışmadan kronolojik olarak oluşturulur.
- Yeniden abone olan müşterinin `subscriber_id` ve `full_name` değerleri korunur; `subscription_started_at` ise **yeni kesintisiz ücretli abonelik döneminin başlangıcını** gösterir.
- Giriş ve ödeme geçmişi, müşterinin ilgili pencerelerdeki aktif abonelik dönemleriyle tutarlıdır.
- Ücretli paketler arasındaki geçişler (`Basic` ↔ `Standard` ↔ `Premium`) müşteri kaybı veya yeni abonelik başlangıcı sayılmaz.
- Aynı müşterinin farklı abonelik dönemleri olsa dahi bütün kayıtları aynı eğitim, doğrulama veya test kümesinde tutulur (abone bazlı bölünme).

### Eğitim Etiketi (`churned_next_30d`) Kuralları

`churned_next_30d` sütunu **yalnızca etiketli eğitim/test veri kümesinde** (`data/training/subscribers_training.csv`) bulunur; yükleme CSV dosyalarında yer almaz.

| Durum | `churned_next_30d` |
|---|---:|
| Ücretli abonelik takip eden 30 gün boyunca devam etti. | `0` |
| Ücretli abonelik takip eden 30 gün içinde sona erdi. | `1` |
| Müşteri 30 gün içinde ayrıldı ve yeniden abone oldu. | `1` |
| Müşteri iptal talebinde bulundu ancak ücretli aboneliği 30 gün içinde sona ermedi. | `0` |
| Müşteri başka bir ücretli pakete geçti ve aboneliğini sürdürdü. | `0` |
| Müşteri ücretli aboneliğini sonlandırarak ücretsiz kullanıma geçti. | `1` |

- Müşterinin sonradan yeniden abone olması, geçmişteki `churned_next_30d` etiketini değiştirmez.
- Takip penceresi, kayıt gününden (`snapshot_date`) sonraki ilk gün başlar ve 30. günün sonunda biter. Bu 30 günlük takip süresi tamamlanmamış ve henüz ayrılma gözlenmemiş kayıtlar etiketli eğitim kümesine alınmaz.

---

## 4. Müdahale Sonuçları ve Yeniden Abonelik İlişkisi (İK-005)

Aşağıdaki üç bilgi birbirinden tamamen ayrı tutulur:
1. **`churned_next_30d`:** Modelin eğitim etiketi (`0` veya `1`).
2. **Müdahale kararı:** Müşteri İlişkileri Yetkilisinin onay veya ret kararı (`Onaylandı`, `Reddedildi`, `Beklemede`).
3. **`scenario_outcome`:** Önceden tanımlanmış sentetik demo senaryo verisinden gelen müdahale sonucu:

| Müdahale Sonucu (`scenario_outcome`) | Anlamı |
|---|---|
| **`Geri döndü`** | Riskli müşteri ayrılmaktan vazgeçti veya ayrıldıktan sonra takip süresi içinde yeniden abone oldu. |
| **`Dönmedi`** | Müşteri ayrıldı ve takip süresi içinde yeniden abone olmadı. |
| **`Sonuç bekliyor`** | Takip süreci devam ediyor ve sonuç henüz kesinleşmedi. |

- Örneğin bir müşteri 30 gün içinde ayrılıp tekrar abone olmuşsa eğitim etiketi `churned_next_30d = 1`, örnek müdahale sonucu ise `Geri döndü` olabilir.
- Sonuçlar nedensellik kanıtı değil, sentetik senaryo verisi olarak değerlendirilir; takip süresinin başlangıcı ve uzunluğu değiştirilebilir senaryo ayarlarıdır.
