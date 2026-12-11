# Veri Sözlüğü (Data Dictionary)

**Proje:** BMT-315 Akıllı Müşteri İlişkileri — Web Tabanlı Müşteri Analizi ve Karar Destek Sistemi  
**Hazırlayan:** Alp Eren Solak (`feat/ml-data`)  
**İlgili İsterler:** Dİ-002, Dİ-004, İK-001, İK-005, `BMT315_Gorev_Plani.md` §2 ve §5

---

## 1. Yükleme CSV Şeması (12 Zorunlu Başlık)

Aşağıdaki 12 sütun başlığı, sisteme yüklenen tüm sentetik CSV dosyalarında **eksiksiz** olarak bulunmalıdır. Dosyalar **UTF-8** kodlamasında, **virgül (`,`)** ayraçlı ve en fazla **10.000.000 bayt (10 MB)** boyutunda olmalıdır.

| # | Sütun Adı | PostgreSQL Tipi | Hücre Zorunlu mu? | Anlamı ve İş Kuralı | Geçerli Değer Örneği |
|---|---|---|---|---|---|
| 1 | `subscriber_id` | `TEXT NOT NULL` | Evet | Sentetik abone kimliği. Boş metin kabul edilmez. `snapshot_date` ile birlikte benzersizdir. | `A001` |
| 2 | `full_name` | `TEXT NOT NULL` | Evet | Arayüzde gösterilen sentetik abone adı ve soyadı. Boş metin kabul edilmez. | `Deniz Örnek` |
| 3 | `snapshot_date` | `DATE NOT NULL` | Evet | Kayıt (görüntü) tarihi. UTC takvim gününün sonundaki durumu temsil eder. Biçim: `YYYY-MM-DD`. | `2026-12-07` |
| 4 | `last_login_at` | `TIMESTAMPTZ` | Hayır (`NULL` olabilir) | Varsa saat dilimi içeren son giriş zamanı (`Z` UTC’yi belirtir). UTC tarihi `snapshot_date` tarihinden sonra olamaz. | `2026-12-03T15:00:00Z` |
| 5 | `logins_last_30d` | `INTEGER NOT NULL` | Evet | Kayıt günü dâhil son 30 gündeki giriş sayısı. Sıfır veya pozitif tam sayı (`>= 0`). | `4` |
| 6 | `logins_prev_30d` | `INTEGER NOT NULL` | Evet | Son 30 günlük pencerenin hemen öncesindeki 30 gündeki giriş sayısı. Sıfır veya pozitif tam sayı (`>= 0`). | `12` |
| 7 | `usage_minutes_last_30d` | `INTEGER NOT NULL` | Evet | Kayıt günü dâhil son 30 gündeki toplam kullanım dakikası. Sıfır veya pozitif tam sayı (`>= 0`). | `95` |
| 8 | `subscription_started_at` | `DATE NOT NULL` | Evet | Ücretli aboneliğin başlangıç tarihi (`YYYY-MM-DD`). `snapshot_date` tarihinden sonra olamaz. | `2026-03-10` |
| 9 | `payments_due_last_90d` | `INTEGER NOT NULL` | Evet | Kayıt günü dâhil son 90 gündeki ödeme yükümlülüğü sayısı (`>= 0`). `0` ise ödeme düzeni değerlendirilemez. | `3` |
| 10 | `late_payments_last_90d` | `INTEGER NOT NULL` | Evet | Son 90 gündeki geciken ödeme sayısı. `0 <= late_payments_last_90d <= payments_due_last_90d` olmalıdır. | `1` |
| 11 | `latest_support_message` | `TEXT` | Hayır (`NULL` olabilir) | Varsa son sentetik destek mesajı metni. Virgül içeren metinler CSV içinde çift tırnak (`"..."`) ile sarılmalıdır. | `"Faturamda iki kez çekim görünüyor, iade rica ederim."` |
| 12 | `subscription_plan` | `TEXT NOT NULL` | Evet | Ücretli paket düzeyi. Boş bırakılamaz. Geçerli paketler: `Basic`, `Standard`, `Premium`. | `Premium` |

---

## 2. Kohort, Zaman Penceresi ve Boş Değer Politikası

- **Aktif Ücretli Abone Kuralı:** CSV’deki her satır, `snapshot_date` tarihinde **aktif ücretli** durumda olan bir aboneyi temsil eder. Bu nedenle abonelik durumu bu kohortta `active` olarak türetilir ve `subscription_plan` geçerli ücretli paket düzeyidir.
- **Zaman Penceresi ve Veri Sızıntısı Önleme:**
  - `snapshot_date`, UTC takvim gününün sonundaki durumu gösterir.
  - Son 30 günlük (`logins_last_30d`, `usage_minutes_last_30d`) ve son 90 günlük (`payments_due_last_90d`, `late_payments_last_90d`) pencereler **kayıt gününü içerir**.
  - `logins_prev_30d`, son 30 günlük pencerenin hemen öncesindeki 30 günlük dönemi kapsar.
  - Eğitim ve çıkarım yalnızca kayıt günü sonuna kadar bilinen veriyi kullanır; kayıt tarihinden sonraki hiçbir olay tahmin girdisi olarak kullanılmaz.
- **Boş Değer (`NULL`) Politikası:**
  - Yalnızca `last_login_at` ve `latest_support_message` hücreleri boş bırakılabilir (veritabanında `NULL` olarak saklanır).
  - Diğer 10 alanda değer zorunludur. Sayaç sütunlarında `0`, ölçülen değerin sıfır olduğunu ifade eder; boş hücre satır hatası üretir.
- **Yinelenen Kayıt Kuralı:**
  - `(subscriber_id, snapshot_date)` ikilisi benzersizdir. Aynı abone farklı tarihlerde birden fazla satırda yer alabilir; ancak aynı abone ve aynı tarih tekrar ederse önceki kayıt korunur ve yeni satır reddedilir.

---

## 3. Eğitim Etiketi (`churned_next_30d`)

`churned_next_30d` sütunu **yalnızca etiketli eğitim/test veri kümesinde** (`data/training/subscribers_training.csv`) bulunur; canlı/demo yükleme CSV dosyalarında (`data/examples/*.csv`) **kesinlikle yer almaz**.

| Özellik | Açıklama |
|---|---|
| **Sütun Adı** | `churned_next_30d` |
| **Veri Türü** | Tam sayı (`0` veya `1`) |
| **Pozitif Sınıf (`1`)** | Kayıt tarihinde aktif olan abonenin ücretli aboneliği, takip eden 30 gün içinde sona ererse `1` yazılır. Ücretsiz kullanıma geçiş ücretli aboneliği bitiriyorsa `1` kabul edilir. |
| **Negatif Sınıf (`0`)** | Ücretli abonelik 30 günlük takip penceresi boyunca sürerse `0` yazılır. Ücretli paketler arasındaki geçişlerde (`Basic` ↔ `Standard` ↔ `Premium`) abonelik devam ettiği için `0` olur. |
| **İptal Talebi vs. Fiili Bitiş** | İptal talebi verilmiş ancak ücretli dönem henüz devam ediyorsa, olay tarihi aboneliğin **gerçekten sona erdiği** gündür. |
| **Takip Penceresi** | Kayıt gününden (`snapshot_date`) sonraki ilk gün başlar ve 30. günün sonunda biter. 30 günlük takip süresi tamamlanmamış ve ayrılma gözlenmemiş kayıtlar etiketli eğitim kümesine alınmaz. |

---

## 4. Eğitim Etiketi ile Demo Müdahale Sonucu Ayrımı (İK-005)

- **`churned_next_30d` (Eğitim Etiketi):** Sentetik abonenin takip eden 30 gündeki gerçekleşen/etiketli ücretli abonelik sonucunu gösterir (`0` veya `1`). Yalnızca model eğitimi ve değerlendirmesi için kullanılır.
- **`scenario_outcome` (Demo Müdahale Sonucu):** Müdahale Sonuçları ekranında gösterilen **`Geri döndü`**, **`Dönmedi`** veya **`Sonuç bekliyor`** değerleridir. Önceden tanımlanmış demo senaryo verisinden (`data/examples/demo_intervention_outcomes.json`) okunur ve yetkilinin onay/ret kararından (`Onaylandı`, `Reddedildi`, `Beklemede`) ayrı alanda tutulur. Aynı teklif türünde farklı aboneler için farklı sonuçlar (`Geri döndü` ve `Dönmedi`) gösterilebilir.
