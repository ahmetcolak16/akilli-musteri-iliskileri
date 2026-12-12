"""CSV içe aktarma doğrulama servisi (HTTP'den bağımsız).

Yüklenen dosyanın baytlarını alır; dosya düzeyinde kontrolleri yapar, her veri satırını
`ml.schema.validate_subscriber_row` kurallarıyla doğrular ve geçerli satırları tipli
`SubscriberRecord` nesnelerine çevirir.

İsterler: FR-002, FR-003, FR-004, FR-006, FR-007, FR-052, NFR-011.
Görev Planı §2 (CSV kuralları) ve §4 (yanıt kodları).

Satır numaraları dosyadaki fiziksel satırlardır: başlık 1, ilk veri satırı 2. Destek
mesajı birden fazla satıra yayılıyorsa kaydın başladığı satır bildirilir.
"""

from __future__ import annotations

import csv
import io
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

# Dosya bütünüyle reddedildiğinde kullanılan kodlar (Görev Planı §4 tablosu).
FILE_TOO_LARGE = "file_too_large"
INVALID_CSV = "invalid_csv"
EMPTY_CSV = "empty_csv"
MISSING_REQUIRED_COLUMNS = "missing_required_columns"
UNEXPECTED_LABEL_COLUMN = "unexpected_label_column"


@dataclass(frozen=True)
class RowError:
    row: int
    message: str


@dataclass(frozen=True)
class FileError:
    code: str
    message: str
    missing_columns: list[str] = field(default_factory=list)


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


def _reject(code: str, message: str, missing_columns: list[str] | None = None) -> ImportValidation:
    return ImportValidation(file_error=FileError(code, message, missing_columns or []))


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
            if not raw_row or all(not cell.strip() for cell in raw_row):
                continue  # tamamen boş satırlar (ör. dosya sonundaki boş satır) yok sayılır
            records.append((start_line, raw_row))
    except csv.Error as exc:
        return _reject(
            INVALID_CSV,
            f"İçerik CSV olarak okunamıyor (satır {reader.line_num}): {exc}. "
            "Tırnak işaretlerini ve ayırıcıları kontrol edin.",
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
        row_errors = [
            RowError(e.row, e.message) for e in validate_subscriber_row(row, row_num=start_line)
        ]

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

        seen_keys.add(key)
        valid_records.append(_to_record(row, start_line))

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
