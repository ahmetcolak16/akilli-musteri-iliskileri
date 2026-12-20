"""CSV doğrulama servisinin HTTP'siz birim testleri (NFR-018)."""

from __future__ import annotations

from datetime import date, datetime, timezone

from app import REPO_ROOT
from app.services.csv_import import (
    EMPTY_CSV,
    FILE_TOO_LARGE,
    INVALID_CSV,
    MISSING_REQUIRED_COLUMNS,
    UNEXPECTED_LABEL_COLUMN,
    parse_and_validate,
)
from ml.schema import MAX_CSV_BYTES, REQUIRED_COLUMNS

HEADER = ",".join(REQUIRED_COLUMNS)


def valid_line(subscriber_id: str = "T001", **overrides: str) -> str:
    values = {
        "subscriber_id": subscriber_id,
        "full_name": "Deniz Örnek",
        "snapshot_date": "2026-12-07",
        "last_login_at": "2026-12-03T15:00:00Z",
        "logins_last_30d": "4",
        "logins_prev_30d": "12",
        "usage_minutes_last_30d": "95",
        "subscription_started_at": "2026-03-10",
        "payments_due_last_90d": "3",
        "late_payments_last_90d": "1",
        "latest_support_message": "",
        "subscription_plan": "Premium",
    }
    values.update(overrides)
    return ",".join(values[col] for col in REQUIRED_COLUMNS)


def build_csv(*lines: str, header: str = HEADER) -> bytes:
    return ("\n".join([header, *lines]) + "\n").encode("utf-8")


# --- Örnek dosyalar (Alp Eren'in demo verisi) ---------------------------------


def test_demo_small_csv_is_fully_valid() -> None:
    data = (REPO_ROOT / "data" / "examples" / "demo_subscribers_small.csv").read_bytes()
    result = parse_and_validate(data)
    assert result.file_error is None
    assert len(result.valid_records) == 18
    assert result.rejected_count == 0
    assert result.errors == []


def test_1000_record_csv_is_fully_valid() -> None:
    data = (REPO_ROOT / "data" / "examples" / "subscribers_1000.csv").read_bytes()
    result = parse_and_validate(data)
    assert result.file_error is None
    assert len(result.valid_records) == 1000
    assert result.rejected_count == 0


# --- Tipli kayda dönüşüm ------------------------------------------------------


def test_valid_row_is_converted_to_typed_record() -> None:
    result = parse_and_validate(build_csv(valid_line()))
    record = result.valid_records[0]
    assert record.source_row == 2
    assert record.subscriber_id == "T001"
    assert record.snapshot_date == date(2026, 12, 7)
    assert record.last_login_at == datetime(2026, 12, 3, 15, 0, tzinfo=timezone.utc)
    assert record.logins_last_30d == 4
    assert record.late_payments_last_90d == 1
    assert record.subscription_plan == "Premium"
    assert record.key == ("T001", date(2026, 12, 7))


def test_nullable_cells_become_none() -> None:
    line = valid_line(
        last_login_at="",
        logins_last_30d="0",
        logins_prev_30d="0",
        usage_minutes_last_30d="0",
        latest_support_message="",
    )
    record = parse_and_validate(build_csv(line)).valid_records[0]
    assert record.last_login_at is None
    assert record.latest_support_message is None


# --- Dosya düzeyinde ret (kayıt oluşmaz) --------------------------------------


def test_missing_required_column_lists_column_names() -> None:
    header = ",".join(c for c in REQUIRED_COLUMNS if c not in ("subscriber_id", "full_name"))
    line = ",".join(valid_line().split(",")[2:])
    result = parse_and_validate(build_csv(line, header=header))
    assert result.file_error is not None
    assert result.file_error.code == MISSING_REQUIRED_COLUMNS
    assert result.file_error.missing_columns == ["subscriber_id", "full_name"]
    assert result.valid_records == []


def test_header_only_file_is_empty_csv() -> None:
    result = parse_and_validate(build_csv())
    assert result.file_error is not None
    assert result.file_error.code == EMPTY_CSV
    assert "veri satırı" in result.file_error.message


def test_zero_byte_file_is_empty_csv() -> None:
    result = parse_and_validate(b"")
    assert result.file_error is not None
    assert result.file_error.code == EMPTY_CSV


def test_non_utf8_file_is_invalid_csv() -> None:
    data = (HEADER + "\n" + valid_line(full_name="Işık Çağ")).encode("cp1254")
    result = parse_and_validate(data)
    assert result.file_error is not None
    assert result.file_error.code == INVALID_CSV
    assert "UTF-8" in result.file_error.message


def test_unclosed_quote_is_invalid_csv() -> None:
    data = build_csv(valid_line(latest_support_message='"kapanmayan tırnak'))
    result = parse_and_validate(data)
    assert result.file_error is not None
    assert result.file_error.code == INVALID_CSV


def test_training_label_column_is_rejected() -> None:
    data = build_csv(valid_line() + ",0", header=HEADER + ",churned_next_30d")
    result = parse_and_validate(data)
    assert result.file_error is not None
    assert result.file_error.code == UNEXPECTED_LABEL_COLUMN


def test_file_over_size_limit_is_rejected() -> None:
    result = parse_and_validate(b"x" * (MAX_CSV_BYTES + 1))
    assert result.file_error is not None
    assert result.file_error.code == FILE_TOO_LARGE
    assert result.file_error.message == "CSV dosyası en fazla 10 MB olabilir."


def test_file_exactly_at_size_limit_is_not_rejected_for_size() -> None:
    result = parse_and_validate(b"x" * MAX_CSV_BYTES)
    assert result.file_error is None or result.file_error.code != FILE_TOO_LARGE


# --- Satır düzeyinde hatalar --------------------------------------------------


def test_mixed_file_keeps_9_valid_rows_and_reports_row_7() -> None:
    lines = [valid_line(f"M{i:03d}") for i in range(1, 11)]
    # 6. veri satırı = dosyanın 7. satırı (başlık 1. satır)
    lines[5] = valid_line("M006", payments_due_last_90d="1", late_payments_last_90d="2")
    result = parse_and_validate(build_csv(*lines))

    assert result.file_error is None
    assert len(result.valid_records) == 9
    assert result.rejected_count == 1
    assert [(e.row, e.message) for e in result.errors] == [
        (7, "Geciken ödeme sayısı toplam ödeme sayısını aşamaz.")
    ]


def test_all_rows_invalid_returns_zero_valid_records() -> None:
    lines = [valid_line(f"X{i}", subscription_plan="") for i in range(3)]
    result = parse_and_validate(build_csv(*lines))
    assert result.file_error is None
    assert result.valid_records == []
    assert result.rejected_count == 3
    assert {e.row for e in result.errors} == {2, 3, 4}


def test_cell_count_mismatch_is_row_error() -> None:
    result = parse_and_validate(build_csv(valid_line("A"), "B,eksik,satir"))
    assert len(result.valid_records) == 1
    assert result.rejected_count == 1
    assert result.errors[0].row == 3
    assert "hücre sayısı" in result.errors[0].message


def test_duplicate_id_and_date_in_same_file_is_rejected() -> None:
    result = parse_and_validate(build_csv(valid_line("D1"), valid_line("D1")))
    assert len(result.valid_records) == 1
    assert result.rejected_count == 1
    assert result.errors[0].row == 3
    assert "Yinelenen kayıt" in result.errors[0].message


def test_same_subscriber_on_different_dates_is_allowed() -> None:
    result = parse_and_validate(
        build_csv(valid_line("D1"), valid_line("D1", snapshot_date="2026-12-08"))
    )
    assert len(result.valid_records) == 2
    assert result.rejected_count == 0


def test_multiline_message_reports_starting_physical_row() -> None:
    multiline = '"Birinci satır,\nikinci satır"'
    lines = [valid_line("L1", latest_support_message=multiline), valid_line("L2", subscription_plan="")]
    result = parse_and_validate(build_csv(*lines))
    assert len(result.valid_records) == 1
    assert result.valid_records[0].latest_support_message == "Birinci satır,\nikinci satır"
    # L1 kaydı 2-3. fiziksel satırları kaplar; L2 4. satırda başlar.
    assert result.errors[0].row == 4


def test_utf8_bom_is_accepted() -> None:
    result = parse_and_validate(b"\xef\xbb\xbf" + build_csv(valid_line()))
    assert result.file_error is None
    assert len(result.valid_records) == 1


def test_trailing_blank_lines_are_ignored() -> None:
    data = build_csv(valid_line()) + b"\n\n"
    result = parse_and_validate(data)
    assert result.rejected_count == 0
    assert len(result.valid_records) == 1
