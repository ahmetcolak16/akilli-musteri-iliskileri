"""CSV içe aktarma doğrulama servisi (HTTP'den bağımsız).

Yüklenen dosyanın baytlarını alır; dosya düzeyinde kontrolleri yapar, her veri satırını
`ml.schema.validate_subscriber_row` kurallarıyla doğrular ve geçerli satırları tipli
`SubscriberRecord` nesnelerine çevirir.

İsterler: FR-002, FR-003, FR-004, FR-006, FR-007, FR-052, NFR-011.
Görev Planı §2 (CSV kuralları) ve §4 (yanıt kodları).

Satır numaraları dosyadaki fiziksel satırlardır: başlık 1, ilk veri satırı 2. Destek
mesajı birden fazla satıra yayılıyorsa kaydın başladığı satır bildirilir.

Satır içeriği ne olursa olsun bu modül istisna fırlatmaz: hatalı değer o satırın
doğrulama hatası olarak bildirilir, HTTP 500'e dönüşmez.
"""

from __future__ import annotations

import csv
import io
import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime

from ml.schema import (
    INTEGER_COLUMNS,
    LABEL_COLUMN,
    MAX_CSV_BYTES,
    REQUIRED_COLUMNS,
    _parse_iso_timestamptz,
    validate_subscriber_row,
)

logger = logging.getLogger(__name__)

# Dosya bütünüyle reddedildiğinde kullanılan kodlar (Görev Planı §4 tablosu).
FILE_TOO_LARGE = "file_too_large"
INVALID_CSV = "invalid_csv"
EMPTY_CSV = "empty_csv"
MISSING_REQUIRED_COLUMNS = "missing_required_columns"
UNEXPECTED_LABEL_COLUMN = "unexpected_label_column"
DUPLICATE_COLUMNS = "duplicate_columns"
EMPTY_COLUMN_HEADERS = "empty_column_headers"

# PostgreSQL metin alanları NUL (U+0000) karakterini saklayamaz.
_NUL = "\x00"

# Sayaç sütunları PostgreSQL INTEGER (32 bit işaretli) olarak saklanır.
INT32_MAX = 2_147_483_647

# Python'un csv modülü varsayılan olarak 128 KB'tan uzun hücrede tüm dosyayı reddeder.
# Dosyanın kendisi zaten 10 MB ile sınırlı; uzun hücreler satır düzeyinde ele alınır.
if csv.field_size_limit() < MAX_CSV_BYTES:
    csv.field_size_limit(MAX_CSV_BYTES)

# Veritabanındaki benzersizlik dizini yaklaşık 2700 bayttan uzun anahtarı alamaz ve tek satır
# bütün yüklemeyi düşürür. 255 karakter UTF-8'de en çok 1020 bayttır.
MAX_SUBSCRIBER_ID_LENGTH = 255

_PLACEHOLDER = "?"  # şemanın çökmeden "geçersiz değer" diyeceği yer tutucu
_UNEXPECTED_ROW_ERROR = "Satırdaki değerler doğrulanamadı; geçersiz karakter veya değer içeriyor."


@dataclass(frozen=True)
class RowError:
    row: int
    message: str


@dataclass(frozen=True)
class FileError:
    code: str
    message: str
    missing_columns: list[str] = field(default_factory=list)
    duplicate_columns: list[str] = field(default_factory=list)
    empty_column_positions: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class SubscriberRecord:
    """Doğrulamadan geçmiş, veritabanına yazılmaya hazır abone kaydı."""

    source_row: int
    subscriber_id: str
    full_name: str
    snapshot_date: date
    last_login_at: datetime | None
    logins_last_30d: int
    logins_prev_30d: int
    usage_minutes_last_30d: int
    subscription_started_at: date
    payments_due_last_90d: int
    late_payments_last_90d: int
    latest_support_message: str | None
    subscription_plan: str

    @property
    def key(self) -> tuple[str, date]:
        """Benzersizlik anahtarı: aynı abonenin aynı tarih için tek kaydı olur (Görev Planı §2)."""
        return (self.subscriber_id, self.snapshot_date)


@dataclass(frozen=True)
class ImportValidation:
    """Doğrulama sonucu. `file_error` doluysa dosya bütünüyle reddedilmiştir ve kayıt oluşturulmaz."""

    file_error: FileError | None = None
    valid_records: list[SubscriberRecord] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)
    rejected_count: int = 0

    @property
    def is_rejected_file(self) -> bool:
        return self.file_error is not None


def _reject(
    code: str,
    message: str,
    missing_columns: list[str] | None = None,
    duplicate_columns: list[str] | None = None,
    empty_column_positions: list[int] | None = None,
) -> ImportValidation:
    return ImportValidation(
        file_error=FileError(
            code,
            message,
            missing_columns or [],
            duplicate_columns or [],
            empty_column_positions or [],
        )
    )


def _is_blank_line(raw_row: list[str]) -> bool:
    """Hiç ayırıcı içermeyen boş (ya da yalnızca boşluklu) satır."""
    return not raw_row or (len(raw_row) == 1 and not raw_row[0].strip())


def _duplicate_headers(headers: list[str]) -> list[str]:
    counts = Counter(h for h in headers if h)
    return [h for h in dict.fromkeys(headers) if h and counts[h] > 1]


def _harden_row(row: dict[str, str], line: int) -> tuple[list[RowError], dict[str, str]]:
    """Ortak şema doğrulamasını çökertebilecek ya da veritabanına sığmayacak değerleri ayıklar.

    Dönen sözlük `validate_subscriber_row`'a güvenle verilebilir ve geçerli satırda
    tipli kayda dönüştürmek için de bu sözlük kullanılır:
    - NUL (\\x00) içeren hücre için hata eklenir; karakter çıkarılarak aynı hücre için
      ikinci bir biçim hatası üretilmesi önlenir.
    - Veritabanı dizinine sığmayan uzunluktaki `subscriber_id` için hata eklenir.
    - ASCII dışı rakamlar (ör. '²', '١٢') yer tutucuyla değiştirilir; şema bunlar için
      "sıfır veya pozitif tam sayı olmalıdır" hatasını üretir.
    - Sayaçların baştaki sıfırları atılır ('0005' → '5'); böylece binlerce sıfırla
      başlayan bir değer de int()'in basamak sınırına takılmaz.
    - INTEGER üst sınırını aşan sayaçlar için burada hata eklenir ve değer sınıra çekilir;
      böylece şema ne çöker ne de aynı hücre için ikinci bir hata yazar.
    - UTC'ye çevrildiğinde tarih aralığından taşan `last_login_at` yer tutucuyla değiştirilir.
    """
    errors: list[RowError] = []
    safe = dict(row)

    for col in REQUIRED_COLUMNS:
        value = safe.get(col) or ""
        if _NUL in value:
            errors.append(
                RowError(
                    line,
                    f"{col} geçersiz bir karakter (NUL, \\x00) içeriyor; bu karakter veritabanında saklanamaz.",
                )
            )
            safe[col] = value.replace(_NUL, "")

    if len((safe.get("subscriber_id") or "").strip()) > MAX_SUBSCRIBER_ID_LENGTH:
        errors.append(
            RowError(line, f"subscriber_id en fazla {MAX_SUBSCRIBER_ID_LENGTH} karakter olabilir.")
        )

    for col in INTEGER_COLUMNS:
        text = (safe.get(col) or "").strip()
        if not text.isascii():
            safe[col] = _PLACEHOLDER
        elif text.isdigit():
            significant = text.lstrip("0") or "0"
            # Uzunluk önce denetlenir: binlerce basamaklı metin int()'e hiç verilmez.
            if len(significant) > len(str(INT32_MAX)) or int(significant) > INT32_MAX:
                errors.append(RowError(line, f"{col} en fazla 2.147.483.647 olabilir."))
                safe[col] = str(INT32_MAX)
            else:
                safe[col] = significant

    last_login = (safe.get("last_login_at") or "").strip()
    if last_login:
        try:
            _parse_iso_timestamptz(last_login)
        except (OverflowError, ValueError):
            safe["last_login_at"] = _PLACEHOLDER

    return errors, safe


def _validate_row(row: dict[str, str], line: int) -> tuple[list[RowError], dict[str, str]]:
    """Satır hatalarını ve tipli kayda dönüştürülecek güvenli sözlüğü döndürür."""
    hardening_errors, safe_row = _harden_row(row, line)
    schema_errors = [RowError(e.row, e.message) for e in validate_subscriber_row(safe_row, row_num=line)]
    return hardening_errors + schema_errors, safe_row


def _to_record(row: dict[str, str], source_row: int) -> SubscriberRecord:
    """Doğrulanmış satırı tipli kayda çevirir. Boş bırakılabilen iki hücre None olur."""
    ints = {col: int(row[col].strip()) for col in INTEGER_COLUMNS}
    last_login_raw = (row.get("last_login_at") or "").strip()
    message_raw = row.get("latest_support_message") or ""
    return SubscriberRecord(
        source_row=source_row,
        subscriber_id=row["subscriber_id"].strip(),
        full_name=row["full_name"].strip(),
        snapshot_date=date.fromisoformat(row["snapshot_date"].strip()),
        last_login_at=_parse_iso_timestamptz(last_login_raw) if last_login_raw else None,
        subscription_started_at=date.fromisoformat(row["subscription_started_at"].strip()),
        latest_support_message=message_raw.strip() or None,
        subscription_plan=row["subscription_plan"].strip(),
        **ints,
    )


def parse_and_validate(data: bytes) -> ImportValidation:
    """Yüklenen CSV baytlarını doğrular. Hiçbir koşulda istisna fırlatmaz."""
    if len(data) > MAX_CSV_BYTES:
        return _reject(FILE_TOO_LARGE, "CSV dosyası en fazla 10 MB olabilir.")

    try:
        # utf-8-sig: Excel'in eklediği BOM işareti başlığın parçası sayılmaz.
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return _reject(
            INVALID_CSV,
            "CSV dosyası UTF-8 kodlamasıyla okunamadı. Dosyayı UTF-8 olarak kaydedip tekrar deneyin.",
        )

    if not text.strip():
        return _reject(EMPTY_CSV, "CSV dosyası boş. İçe aktarılabilecek veri bulunmuyor.")

    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        headers = [h.strip() for h in next(reader)]
        records: list[tuple[int, list[str]]] = []
        while True:
            start_line = reader.line_num + 1
            try:
                raw_row = next(reader)
            except StopIteration:
                break
            records.append((start_line, raw_row))
    except csv.Error as exc:
        return _reject(
            INVALID_CSV,
            f"İçerik CSV olarak okunamıyor (satır {reader.line_num}): {exc}. "
            "Tırnak işaretlerini ve ayırıcıları kontrol edin.",
        )

    # Yalnızca dosya sonundaki boş satırlar yok sayılır; aradaki boş satırlar bildirilir.
    while records and _is_blank_line(records[-1][1]):
        records.pop()

    empty_positions = [i for i, name in enumerate(headers, start=1) if not name]
    if empty_positions:
        positions = ", ".join(f"{p}." for p in empty_positions)
        return _reject(
            EMPTY_COLUMN_HEADERS,
            f"CSV başlık satırında adı boş sütun var ({positions} sütun). "
            "Her sütunun bir adı olmalıdır; boş sütunları silip tekrar deneyin.",
            empty_column_positions=empty_positions,
        )

    duplicates = _duplicate_headers(headers)
    if duplicates:
        return _reject(
            DUPLICATE_COLUMNS,
            "CSV dosyasında aynı sütun başlığı birden fazla kez yer alıyor: "
            f"{', '.join(duplicates)}. Her sütun yalnızca bir kez bulunmalıdır.",
            duplicate_columns=duplicates,
        )

    missing = [col for col in REQUIRED_COLUMNS if col not in headers]
    if missing:
        return _reject(
            MISSING_REQUIRED_COLUMNS,
            "CSV dosyasında zorunlu sütun eksik.",
            missing_columns=missing,
        )

    if LABEL_COLUMN in headers:
        return _reject(
            UNEXPECTED_LABEL_COLUMN,
            f"Yükleme dosyasında eğitim etiketi ({LABEL_COLUMN}) yer almamalıdır. "
            "Bu sütunu kaldırıp tekrar deneyin.",
        )

    if not records:
        return _reject(EMPTY_CSV, "CSV dosyasında içe aktarılabilecek veri satırı bulunmuyor.")

    valid_records: list[SubscriberRecord] = []
    errors: list[RowError] = []
    rejected_count = 0
    seen_keys: set[tuple[str, str]] = set()

    for start_line, raw_row in records:
        if _is_blank_line(raw_row) or all(not cell.strip() for cell in raw_row):
            rejected_count += 1
            errors.append(RowError(start_line, "Satır boş; hiçbir hücrede veri bulunmuyor."))
            continue

        if len(raw_row) != len(headers):
            rejected_count += 1
            errors.append(
                RowError(
                    start_line,
                    f"Satırdaki hücre sayısı ({len(raw_row)}) başlıktaki sütun sayısıyla "
                    f"({len(headers)}) uyuşmuyor.",
                )
            )
            continue

        row = dict(zip(headers, raw_row))
        safe_row = row
        try:
            row_errors, safe_row = _validate_row(row, start_line)
        except Exception:  # son güvenlik ağı: beklenmeyen içerik 500 değil satır hatası olur
            logger.exception("CSV satırı %d doğrulanırken beklenmeyen hata", start_line)
            row_errors = [RowError(start_line, _UNEXPECTED_ROW_ERROR)]

        key = (row["subscriber_id"].strip(), row["snapshot_date"].strip())
        if key[0] and key[1] and key in seen_keys:
            row_errors.append(
                RowError(
                    start_line,
                    f"Yinelenen kayıt: {key[0]} abonesinin {key[1]} tarihli kaydı dosyada daha önce yer alıyor.",
                )
            )

        if row_errors:
            rejected_count += 1
            errors.extend(row_errors)
            continue

        try:
            record = _to_record(safe_row, start_line)
        except Exception:
            logger.exception("CSV satırı %d kayda dönüştürülürken beklenmeyen hata", start_line)
            rejected_count += 1
            errors.append(RowError(start_line, _UNEXPECTED_ROW_ERROR))
            continue

        seen_keys.add(key)
        valid_records.append(record)

    return ImportValidation(
        file_error=None,
        valid_records=valid_records,
        errors=errors,
        rejected_count=rejected_count,
    )


def _main(argv: list[str]) -> int:
    """Elle deneme: `python -m app.services.csv_import dosya.csv` sonucu JSON olarak yazdırır."""
    import json
    import sys
    from pathlib import Path

    if len(argv) != 1:
        print("Kullanım: python -m app.services.csv_import <dosya.csv>", file=sys.stderr)
        return 2
    result = parse_and_validate(Path(argv[0]).read_bytes())
    if result.file_error is not None:
        output = {
            "code": result.file_error.code,
            "message": result.file_error.message,
            "missing_columns": result.file_error.missing_columns,
            "duplicate_columns": result.file_error.duplicate_columns,
            "empty_column_positions": result.file_error.empty_column_positions,
        }
    else:
        output = {
            "valid_count": len(result.valid_records),
            "rejected_count": result.rejected_count,
            "errors": [{"row": e.row, "message": e.message} for e in result.errors],
        }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(_main(sys.argv[1:]))
