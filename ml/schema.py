"""CSV şema doğrulama modülü (BMT315_Gorev_Plani.md §2 ve FR-002..FR-004, FR-052)."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

REQUIRED_COLUMNS: tuple[str, ...] = (
    "subscriber_id",
    "full_name",
    "snapshot_date",
    "last_login_at",
    "logins_last_30d",
    "logins_prev_30d",
    "usage_minutes_last_30d",
    "subscription_started_at",
    "payments_due_last_90d",
    "late_payments_last_90d",
    "latest_support_message",
    "subscription_plan",
)

NULLABLE_COLUMNS: frozenset[str] = frozenset({"last_login_at", "latest_support_message"})
VALID_PLANS: tuple[str, ...] = ("Basic", "Standard", "Premium")
LABEL_COLUMN: str = "churned_next_30d"
MAX_CSV_BYTES: int = 10_000_000

INTEGER_COLUMNS: tuple[str, ...] = (
    "logins_last_30d",
    "logins_prev_30d",
    "usage_minutes_last_30d",
    "payments_due_last_90d",
    "late_payments_last_90d",
)


@dataclass(frozen=True)
class RowError:
    row: int
    message: str


@dataclass(frozen=True)
class ValidationResult:
    valid: bool
    code: str | None
    message: str
    missing_columns: list[str]
    total_rows: int
    valid_rows: int
    rejected_rows: int
    errors: list[RowError]


def _parse_iso_date(value: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _parse_iso_timestamptz(value: str) -> datetime | None:
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc)


def _parse_non_negative_int(value: str) -> int | None:
    text = value.strip()
    if not text:
        return None
    if text.startswith("+") or text.startswith("-"):
        return None
    if not text.isdigit():
        return None
    return int(text)


def parse_csv_records(path: str | Path) -> tuple[list[str], list[tuple[int, list[str]]]]:
    """UTF-8 CSV dosyasını çok satırlı hücreleri koruyarak ve fiziksel başlangıç satır numarasıyla okur."""
    raw_text = Path(path).read_text(encoding="utf-8")
    if not raw_text.strip():
        return [], []

    reader = csv.reader(io.StringIO(raw_text, newline=""), strict=True)
    try:
        headers = [h.strip() for h in next(reader)]
    except StopIteration:
        return [], []

    records: list[tuple[int, list[str]]] = []
    while True:
        start_line = reader.line_num + 1
        try:
            raw_row = next(reader)
        except StopIteration:
            break
        records.append((start_line, raw_row))
    return headers, records


def validate_subscriber_row(
    row: dict[str, Any],
    row_num: int,
    expect_label: bool = False,
) -> list[RowError]:
    """Tek bir abone satırını §2 ve giriş/kullanım tutarlılığı kurallarına göre doğrular."""
    errors: list[RowError] = []

    subscriber_id = str(row.get("subscriber_id") or "").strip()
    if not subscriber_id:
        errors.append(RowError(row=row_num, message="subscriber_id boş olamaz."))

    full_name = str(row.get("full_name") or "").strip()
    if not full_name:
        errors.append(RowError(row=row_num, message="full_name boş olamaz."))

    plan = str(row.get("subscription_plan") or "").strip()
    if not plan:
        errors.append(RowError(row=row_num, message="subscription_plan boş olamaz."))
    elif plan not in VALID_PLANS:
        errors.append(
            RowError(
                row=row_num,
                message=f"Geçersiz subscription_plan değeri: '{plan}'. Geçerli değerler: {', '.join(VALID_PLANS)}.",
            )
        )

    snapshot_str = str(row.get("snapshot_date") or "").strip()
    snapshot_dt = _parse_iso_date(snapshot_str) if snapshot_str else None
    if snapshot_dt is None:
        errors.append(
            RowError(row=row_num, message="snapshot_date geçerli YYYY-MM-DD biçiminde olmalıdır.")
        )

    started_str = str(row.get("subscription_started_at") or "").strip()
    started_dt = _parse_iso_date(started_str) if started_str else None
    if started_dt is None:
        errors.append(
            RowError(
                row=row_num,
                message="subscription_started_at geçerli YYYY-MM-DD biçiminde olmalıdır.",
            )
        )
    elif snapshot_dt is not None and started_dt > snapshot_dt:
        errors.append(
            RowError(
                row=row_num,
                message="subscription_started_at kayıt tarihinden (snapshot_date) sonra olamaz.",
            )
        )

    last_login_raw = row.get("last_login_at")
    last_login_str = "" if last_login_raw is None else str(last_login_raw).strip()
    last_login_dt: datetime | None = None
    last_login_valid = True
    if last_login_str:
        last_login_dt = _parse_iso_timestamptz(last_login_str)
        if last_login_dt is None:
            last_login_valid = False
            errors.append(
                RowError(
                    row=row_num,
                    message="last_login_at saat dilimi içeren geçerli ISO-8601 biçiminde olmalıdır (ör. 2026-12-03T15:00:00Z).",
                )
            )
        elif snapshot_dt is not None and last_login_dt.date() > snapshot_dt:
            last_login_valid = False
            errors.append(
                RowError(
                    row=row_num,
                    message="last_login_at UTC tarihi kayıt tarihinden (snapshot_date) sonra olamaz.",
                )
            )

    parsed_ints: dict[str, int] = {}
    for col in INTEGER_COLUMNS:
        raw_val = "" if row.get(col) is None else str(row.get(col)).strip()
        val = _parse_non_negative_int(raw_val)
        if val is None:
            errors.append(
                RowError(row=row_num, message=f"{col} sıfır veya pozitif tam sayı olmalıdır.")
            )
        else:
            parsed_ints[col] = val

    if "payments_due_last_90d" in parsed_ints and "late_payments_last_90d" in parsed_ints:
        if parsed_ints["late_payments_last_90d"] > parsed_ints["payments_due_last_90d"]:
            errors.append(
                RowError(
                    row=row_num,
                    message="Geciken ödeme sayısı toplam ödeme sayısını aşamaz.",
                )
            )

    # Giriş sayısı ile kullanım süresi tutarlılığı
    if "logins_last_30d" in parsed_ints and "usage_minutes_last_30d" in parsed_ints:
        if parsed_ints["logins_last_30d"] == 0 and parsed_ints["usage_minutes_last_30d"] != 0:
            errors.append(
                RowError(
                    row=row_num,
                    message="Son 30 günde giriş sayısı sıfırken kullanım süresi de sıfır olmalıdır.",
                )
            )

    # Son giriş tarihi ile giriş sayıları tutarlılığı
    if (
        last_login_dt is not None
        and last_login_valid
        and snapshot_dt is not None
        and "logins_last_30d" in parsed_ints
        and "logins_prev_30d" in parsed_ints
    ):
        days_ago = (snapshot_dt - last_login_dt.date()).days
        logins_last = parsed_ints["logins_last_30d"]
        logins_prev = parsed_ints["logins_prev_30d"]

        if logins_last > 0 and not (0 <= days_ago <= 29):
            errors.append(
                RowError(
                    row=row_num,
                    message="Son 30 günlük giriş sayısı sıfırdan büyükken son giriş tarihi son 30 günlük pencere içinde olmalıdır.",
                )
            )
        elif logins_last == 0 and logins_prev > 0 and not (30 <= days_ago <= 59):
            errors.append(
                RowError(
                    row=row_num,
                    message="Son 30 günde giriş yokken ve önceki 30 günde giriş varken son giriş tarihi önceki 30 günlük pencere içinde olmalıdır.",
                )
            )
        elif logins_last == 0 and logins_prev == 0 and days_ago < 60:
            errors.append(
                RowError(
                    row=row_num,
                    message="Her iki dönemde de giriş sayısı sıfırken son giriş tarihi iki 30 günlük pencerenin dışında olmalıdır.",
                )
            )

    if expect_label:
        label_raw = "" if row.get(LABEL_COLUMN) is None else str(row.get(LABEL_COLUMN)).strip()
        if label_raw not in ("0", "1"):
            errors.append(
                RowError(row=row_num, message="churned_next_30d 0 veya 1 olmalıdır.")
            )

    return errors


def validate_csv_file(path: str | Path, expect_label: bool = False) -> ValidationResult:
    """CSV dosyasını dosya düzeyi ve satır düzeyi kurallara göre doğrular."""
    file_path = Path(path)
    if not file_path.exists():
        return ValidationResult(
            valid=False,
            code="file_not_found",
            message=f"Dosya bulunamadı: {file_path}",
            missing_columns=[],
            total_rows=0,
            valid_rows=0,
            rejected_rows=0,
            errors=[],
        )

    file_size = file_path.stat().st_size
    if file_size > MAX_CSV_BYTES:
        return ValidationResult(
            valid=False,
            code="file_too_large",
            message="CSV dosyası en fazla 10 MB olabilir.",
            missing_columns=[],
            total_rows=0,
            valid_rows=0,
            rejected_rows=0,
            errors=[],
        )

    try:
        headers, data_records = parse_csv_records(file_path)
    except UnicodeDecodeError:
        return ValidationResult(
            valid=False,
            code="invalid_csv",
            message="CSV dosyası UTF-8 kodlamasıyla okunamadı.",
            missing_columns=[],
            total_rows=0,
            valid_rows=0,
            rejected_rows=0,
            errors=[],
        )
    except csv.Error as exc:
        return ValidationResult(
            valid=False,
            code="invalid_csv",
            message=f"İçerik CSV olarak okunamıyor: {exc}",
            missing_columns=[],
            total_rows=0,
            valid_rows=0,
            rejected_rows=0,
            errors=[],
        )

    if not headers:
        return ValidationResult(
            valid=False,
            code="empty_csv",
            message="CSV dosyası boş veya içe aktarılabilecek veri bulunmuyor.",
            missing_columns=[],
            total_rows=0,
            valid_rows=0,
            rejected_rows=0,
            errors=[],
        )

    required_set = list(REQUIRED_COLUMNS) + ([LABEL_COLUMN] if expect_label else [])
    missing = [col for col in required_set if col not in headers]
    if missing:
        return ValidationResult(
            valid=False,
            code="missing_required_columns",
            message="CSV dosyasında zorunlu sütun eksik.",
            missing_columns=missing,
            total_rows=len(data_records),
            valid_rows=0,
            rejected_rows=0,
            errors=[],
        )

    if not expect_label and LABEL_COLUMN in headers:
        return ValidationResult(
            valid=False,
            code="unexpected_label_column",
            message="Yükleme CSV dosyasında eğitim etiketi (churned_next_30d) yer almamalıdır.",
            missing_columns=[],
            total_rows=len(data_records),
            valid_rows=0,
            rejected_rows=len(data_records),
            errors=[],
        )

    if not data_records:
        return ValidationResult(
            valid=False,
            code="empty_csv",
            message="CSV dosyasında içe aktarılabilecek veri satırı bulunmuyor.",
            missing_columns=[],
            total_rows=0,
            valid_rows=0,
            rejected_rows=0,
            errors=[],
        )

    seen_keys: set[tuple[str, str]] = set()
    all_errors: list[RowError] = []
    valid_count = 0
    rejected_count = 0

    for start_line, raw_row in data_records:
        if len(raw_row) != len(headers):
            rejected_count += 1
            all_errors.append(
                RowError(
                    row=start_line,
                    message=f"Satır sütun sayısı ({len(raw_row)}) başlık sayısıyla ({len(headers)}) uyuşmuyor.",
                )
            )
            continue

        row_dict = dict(zip(headers, raw_row))
        row_errors = validate_subscriber_row(row_dict, row_num=start_line, expect_label=expect_label)
        key = (
            str(row_dict.get("subscriber_id") or "").strip(),
            str(row_dict.get("snapshot_date") or "").strip(),
        )
        if key[0] and key[1] and key in seen_keys:
            row_errors.append(
                RowError(
                    row=start_line,
                    message=f"Yinelenen kayıt: ({key[0]}, {key[1]}) dosya içinde zaten mevcut.",
                )
            )

        if row_errors:
            rejected_count += 1
            all_errors.extend(row_errors)
        else:
            valid_count += 1
            if key[0] and key[1]:
                seen_keys.add(key)

    return ValidationResult(
        valid=(rejected_count == 0 and valid_count > 0),
        code=None if rejected_count == 0 else "row_validation_errors",
        message="Doğrulama başarılı." if rejected_count == 0 else f"{rejected_count} satırda doğrulama hatası bulundu.",
        missing_columns=[],
        total_rows=len(data_records),
        valid_rows=valid_count,
        rejected_rows=rejected_count,
        errors=all_errors,
    )
