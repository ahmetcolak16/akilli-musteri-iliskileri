# İçe aktarma senaryo dosyaları

`POST /api/imports` uç noktasını denemek için hazırlanmış sentetik CSV dosyaları.
Satırlar `data/examples/demo_subscribers_small.csv` dosyasından üretilmiştir (`generate_fixtures.py`).
Her dosyanın abone kimlik ön eki farklıdır; dosyalar aynı sunucuya art arda yüklenebilir.

| Dosya | Senaryo | HTTP | Beklenen yanıt |
|---|---|---|---|
| `valid_10.csv` | Tamamen geçerli 10 satır | 200 | `imported_count: 10`, `rejected_count: 0`, `errors: []` |
| `missing_column.csv` | `subscriber_id` başlığı yok | 422 | `code: missing_required_columns`, `missing_columns: ["subscriber_id"]` |
| `mixed_9_valid_1_invalid.csv` | 9 geçerli + 1 hatalı satır | 200 | `imported_count: 9`, `rejected_count: 1`, `errors: [{row: 7, message: "Geciken ödeme sayısı toplam ödeme sayısını aşamaz."}]` |
| `header_only.csv` | Yalnızca başlık satırı | 422 | `code: empty_csv` |
| `empty.csv` | 0 baytlık dosya | 422 | `code: empty_csv` |
| `invalid_encoding.csv` | UTF-8 değil (Windows-1254) | 422 | `code: invalid_csv` |
| `all_invalid.csv` | 3 satırın tamamı hatalı | 200 | `imported_count: 0`, `rejected_count: 3`, hata satırları 2, 3, 4 |
| `duplicate_rows.csv` | 5. satır 2. satırın kimlik-tarih tekrarı | 200 | `imported_count: 3`, `rejected_count: 1`, `errors[0].row: 5` |
| `no_support_message.csv` | Destek mesajı boş 5 abone | 200 | `imported_count: 5`, `rejected_count: 0` |
| `duplicate_column.csv` | `subscriber_id` başlığı iki kez var | 422 | `code: duplicate_columns`, `duplicate_columns: ["subscriber_id"]` |
| `edge_values.csv` | Satır 3 `²`, satır 4 5.000 basamaklı sayı, satır 5 `2147483648`, satır 6 bütün hücreler boş; sonda boş satırlar | 200 | `imported_count: 2`, `rejected_count: 4`, hata satırları 3, 4, 5, 6 |

Aynı dosya ikinci kez yüklenirse satırlar "Yinelenen kayıt ... Önceki kayıt korundu." hatasıyla reddedilir
(`imported_count: 0`). Kayıtlar şimdilik bellekte tutulduğundan sunucu yeniden başlatılınca sıfırlanır.

10 MB sınırı (`413 file_too_large`) için repoya büyük dosya konmamıştır; bu senaryo
`tests/test_imports_api.py` içinde bellekte üretilen veriyle denenir.

Dosyaları yeniden üretmek için (backend klasöründe):

```powershell
.venv\Scripts\python tests\fixtures\generate_fixtures.py
```

`ml_examples.json`: Alp Eren'in `feat/ml-analysis` dalındaki (`6e3b481`) `ml/artifacts/sample_outputs.json` dosyasından alınan örnek analiz çıktıları. Sentetik veridir; tablo alanlarına dönüşümü sınamak için kullanılır.
