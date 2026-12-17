"""PR #6 incelemesinde istenen sınır durumları (Ahmet'in geri bildirimi).

1. Yinelenen sütun başlığı dosyayı reddeder.
2. Sayaçlar PostgreSQL INTEGER üst sınırını (2.147.483.647) aşamaz.
3. Geçersiz Unicode rakamlar, aşırı uzun sayılar ve taşan tarihler 500 değil satır hatasıdır.
4. Bütün hücreleri boş satırlar bildirilir; yalnızca dosya sonundaki boş satırlar yok sayılır.

İkinci inceleme:
5. NUL (\\x00) içeren hücre satır hatasıdır (PostgreSQL metin alanı saklayamaz).
6. Adı boş ya da yalnızca boşluk olan sütun başlığı dosyayı reddeder.
7. Binlerce sıfırla başlayan sayı beklenmeyen hataya düşmeden doğrulanır.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.repositories.memory import InMemorySubscriberRepository
from app.services import csv_import
from app.services.csv_import import (
    DUPLICATE_COLUMNS,
    EMPTY_COLUMN_HEADERS,
    EMPTY_CSV,
    INT32_MAX,
    parse_and_validate,
)
from ml.schema import INTEGER_COLUMNS, REQUIRED_COLUMNS
from tests.helpers import import_summary
from tests.test_csv_import_service import HEADER, build_csv, valid_line
from tests.test_imports_api import upload

EMPTY_ROW = "," * (len(HEADER.split(",")) - 1)


def messages(result: csv_import.ImportValidation) -> list[str]:
    return [e.message for e in result.errors]


# --- 1. Yinelenen sütun başlığı ------------------------------------------------


def test_duplicate_required_column_rejects_file() -> None:
    result = parse_and_validate(build_csv(valid_line() + ",T999", header=HEADER + ",subscriber_id"))
    assert result.file_error is not None
    assert result.file_error.code == DUPLICATE_COLUMNS
    assert result.file_error.duplicate_columns == ["subscriber_id"]
    assert result.valid_records == []


def test_duplicate_extra_column_also_rejects_file() -> None:
    header = HEADER + ",not,not"
    result = parse_and_validate(build_csv(valid_line() + ",a,b", header=header))
    assert result.file_error is not None
    assert result.file_error.code == DUPLICATE_COLUMNS
    assert result.file_error.duplicate_columns == ["not"]


def test_duplicate_header_detected_after_trimming_spaces() -> None:
    header = HEADER + ", full_name "
    result = parse_and_validate(build_csv(valid_line() + ",Başka", header=header))
    assert result.file_error is not None
    assert result.file_error.duplicate_columns == ["full_name"]


def test_duplicate_columns_api_response(
    client: TestClient, repo: InMemorySubscriberRepository
) -> None:
    response = upload(client, build_csv(valid_line() + ",T999", header=HEADER + ",subscriber_id"))
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "duplicate_columns"
    assert body["duplicate_columns"] == ["subscriber_id"]
    assert "missing_columns" not in body
    assert repo.count() == 0


# --- 2. PostgreSQL INTEGER üst sınırı ------------------------------------------


def test_int32_max_is_accepted() -> None:
    result = parse_and_validate(build_csv(valid_line(usage_minutes_last_30d=str(INT32_MAX))))
    assert result.errors == []
    assert result.valid_records[0].usage_minutes_last_30d == INT32_MAX


@pytest.mark.parametrize("column", INTEGER_COLUMNS)
def test_int32_max_plus_one_is_rejected(column: str) -> None:
    result = parse_and_validate(build_csv(valid_line(**{column: str(INT32_MAX + 1)})))
    assert result.valid_records == []
    assert result.rejected_count == 1
    assert f"{column} en fazla 2.147.483.647 olabilir." in messages(result)
    assert result.errors[0].row == 2


def test_leading_zeros_do_not_count_against_limit() -> None:
    result = parse_and_validate(build_csv(valid_line(logins_last_30d="000000000004")))
    assert result.errors == []
    assert result.valid_records[0].logins_last_30d == 4


# --- 3. 500 hatası yerine satır hatası -----------------------------------------


@pytest.mark.parametrize("value", ["²", "١٢", "１２", "৩", "4²"])
def test_non_ascii_digits_are_row_errors(value: str) -> None:
    result = parse_and_validate(build_csv(valid_line(logins_last_30d=value)))
    assert result.valid_records == []
    assert messages(result) == ["logins_last_30d sıfır veya pozitif tam sayı olmalıdır."]


@pytest.mark.parametrize("length", [11, 5_000, 200_000])
def test_very_long_number_is_single_row_error(length: int) -> None:
    # 5.000 basamak int() sınırını (4.300), 200.000 basamak csv modülünün 128 KB hücre sınırını aşar.
    result = parse_and_validate(build_csv(valid_line(usage_minutes_last_30d="9" * length)))
    assert result.file_error is None
    assert result.valid_records == []
    assert messages(result) == ["usage_minutes_last_30d en fazla 2.147.483.647 olabilir."]


@pytest.mark.parametrize(
    "value", ["0001-01-01T00:00:00+01:00", "9999-12-31T23:00:00-05:00"]
)
def test_timestamp_overflowing_utc_is_row_error(value: str) -> None:
    result = parse_and_validate(build_csv(valid_line(last_login_at=value)))
    assert result.valid_records == []
    assert result.rejected_count == 1
    assert any(m.startswith("last_login_at") for m in messages(result))


def test_non_ascii_digits_in_dates_are_row_errors() -> None:
    result = parse_and_validate(build_csv(valid_line(snapshot_date="٢٠٢٦-١٢-٠٧")))
    assert result.valid_records == []
    assert "snapshot_date geçerli YYYY-MM-DD biçiminde olmalıdır." in messages(result)


def test_unexpected_validation_failure_becomes_row_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(row: dict[str, str], row_num: int) -> list:
        if row["subscriber_id"] == "BOOM":
            raise RuntimeError("beklenmeyen")
        return []

    monkeypatch.setattr(csv_import, "validate_subscriber_row", explode)
    result = parse_and_validate(build_csv(valid_line("OK1"), valid_line("BOOM"), valid_line("OK2")))
    assert [r.subscriber_id for r in result.valid_records] == ["OK1", "OK2"]
    assert [(e.row, e.message) for e in result.errors] == [(3, csv_import._UNEXPECTED_ROW_ERROR)]


def test_bad_values_return_200_with_row_errors_over_http(
    client: TestClient, repo: InMemorySubscriberRepository
) -> None:
    lines = [
        valid_line("H001"),
        valid_line("H002", logins_last_30d="²"),
        valid_line("H003", usage_minutes_last_30d="9" * 5_000),
        valid_line("H004", payments_due_last_90d=str(INT32_MAX + 1)),
        valid_line("H005", last_login_at="0001-01-01T00:00:00+01:00"),
    ]
    response = upload(client, build_csv(*lines))
    assert response.status_code == 200
    body = response.json()
    assert body["imported_count"] == 1
    assert body["rejected_count"] == 4
    assert sorted({e["row"] for e in body["errors"]}) == [3, 4, 5, 6]
    assert repo.count() == 1


# --- 4. Boş satırlar -----------------------------------------------------------


def test_row_of_empty_cells_is_reported() -> None:
    result = parse_and_validate(build_csv(valid_line("B1"), EMPTY_ROW, valid_line("B2")))
    assert len(result.valid_records) == 2
    assert result.rejected_count == 1
    assert [(e.row, e.message) for e in result.errors] == [
        (3, "Satır boş; hiçbir hücrede veri bulunmuyor.")
    ]


def test_row_of_whitespace_cells_is_reported() -> None:
    row = ",".join(["  "] * len(HEADER.split(",")))
    result = parse_and_validate(build_csv(valid_line(), row))
    assert result.rejected_count == 1
    assert result.errors[0].row == 3


def test_empty_cell_row_at_end_of_file_is_still_reported() -> None:
    result = parse_and_validate(build_csv(valid_line(), EMPTY_ROW))
    assert result.rejected_count == 1
    assert result.errors[0].row == 3


def test_empty_cell_row_with_wrong_cell_count_is_reported_as_empty() -> None:
    result = parse_and_validate(build_csv(valid_line(), ",,,"))
    assert messages(result) == ["Satır boş; hiçbir hücrede veri bulunmuyor."]


def test_blank_line_between_rows_is_reported() -> None:
    data = build_csv(valid_line("B1"), "", valid_line("B2"))
    result = parse_and_validate(data)
    assert len(result.valid_records) == 2
    assert [e.row for e in result.errors] == [3]


def test_trailing_blank_lines_of_any_kind_are_ignored() -> None:
    data = build_csv(valid_line()) + b"\n\r\n   \n\n"
    result = parse_and_validate(data)
    assert result.errors == []
    assert result.rejected_count == 0
    assert len(result.valid_records) == 1


def test_header_followed_only_by_blank_lines_is_empty_csv() -> None:
    result = parse_and_validate((HEADER + "\n\n\n").encode("utf-8"))
    assert result.file_error is not None
    assert result.file_error.code == EMPTY_CSV


def test_file_with_only_empty_cell_rows_is_processed_and_rejected() -> None:
    result = parse_and_validate(build_csv(EMPTY_ROW, EMPTY_ROW))
    assert result.file_error is None
    assert result.valid_records == []
    assert [e.row for e in result.errors] == [2, 3]


def test_empty_cell_row_over_http(
    client: TestClient, repo: InMemorySubscriberRepository
) -> None:
    response = upload(client, build_csv(valid_line(), EMPTY_ROW))
    assert response.status_code == 200
    assert import_summary(response) == {
        "imported_count": 1,
        "rejected_count": 1,
        "errors": [{"row": 3, "message": "Satır boş; hiçbir hücrede veri bulunmuyor."}],
    }


# --- 5. NUL karakteri ------------------------------------------------------------


def nul_message(column: str) -> str:
    return f"{column} geçersiz bir karakter (NUL, \\x00) içeriyor; bu karakter veritabanında saklanamaz."


@pytest.mark.parametrize("column", REQUIRED_COLUMNS)
def test_nul_in_any_column_rejects_row(column: str) -> None:
    cells = valid_line().split(",")
    index = REQUIRED_COLUMNS.index(column)
    cells[index] = (cells[index] or "Mesaj") + "\x00"  # boş mesaj hücresine de içerik ver
    result = parse_and_validate(build_csv(",".join(cells)))
    assert result.valid_records == []
    assert result.rejected_count == 1
    assert nul_message(column) in messages(result)


def test_nul_yields_single_error_for_otherwise_valid_cell() -> None:
    # Karakter atıldıktan sonra tarih geçerli: ikinci bir "biçim" hatası üretilmez.
    result = parse_and_validate(build_csv(valid_line(snapshot_date="2026-12-07\x00")))
    assert messages(result) == [nul_message("snapshot_date")]


def test_nul_inside_quoted_multiline_message() -> None:
    message = '"Birinci satır\nikinci\x00satır"'
    result = parse_and_validate(build_csv(valid_line("Q1", latest_support_message=message), valid_line("Q2")))
    assert [r.subscriber_id for r in result.valid_records] == ["Q2"]
    assert [(e.row, e.message) for e in result.errors] == [(2, nul_message("latest_support_message"))]


def test_nul_over_http_is_row_error(client: TestClient, repo: InMemorySubscriberRepository) -> None:
    response = upload(client, build_csv(valid_line("OK"), valid_line("BAD", full_name="Deniz\x00Örnek")))
    assert response.status_code == 200
    assert import_summary(response) == {
        "imported_count": 1,
        "rejected_count": 1,
        "errors": [{"row": 3, "message": nul_message("full_name")}],
    }
    assert repo.count() == 1


# --- 6. Adı boş sütun başlıkları -----------------------------------------------


@pytest.mark.parametrize(
    ("header", "extra", "positions"),
    [
        (HEADER + ",,", ",,", [13, 14]),
        (HEADER + ",   ", ",x", [13]),
        (",".join(["", *REQUIRED_COLUMNS]), "", [1]),
        (HEADER + ',"  "', ",y", [13]),
    ],
    ids=["sonda_iki_bos", "yalnizca_bosluk", "basta_bos", "tirnakli_bosluk"],
)
def test_blank_header_rejects_file(header: str, extra: str, positions: list[int]) -> None:
    line = ("x," + valid_line()) if header.startswith(",") else valid_line() + extra
    result = parse_and_validate(build_csv(line, header=header))
    assert result.file_error is not None
    assert result.file_error.code == EMPTY_COLUMN_HEADERS
    assert result.file_error.empty_column_positions == positions
    assert result.valid_records == []


def test_blank_header_api_response(client: TestClient, repo: InMemorySubscriberRepository) -> None:
    response = upload(client, build_csv(valid_line() + ",,", header=HEADER + ",,"))
    assert response.status_code == 422
    assert import_summary(response) == {
        "code": "empty_column_headers",
        "message": "CSV başlık satırında adı boş sütun var (13., 14. sütun). "
        "Her sütunun bir adı olmalıdır; boş sütunları silip tekrar deneyin.",
        "empty_column_positions": [13, 14],
    }
    assert repo.count() == 0


# --- 7. Baştaki aşırı uzun sıfırlar ----------------------------------------------


@pytest.mark.parametrize("column", INTEGER_COLUMNS)
def test_thousands_of_leading_zeros_are_normalised(column: str) -> None:
    value = "0" * 5_000 + ("1" if column != "late_payments_last_90d" else "0")
    result = parse_and_validate(build_csv(valid_line(**{column: value})))
    assert result.errors == []
    assert getattr(result.valid_records[0], column) == int(value.lstrip("0") or "0")


def test_leading_zeros_do_not_hit_safety_net(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise AssertionError("güvenlik ağına düşmemeli")

    monkeypatch.setattr(csv_import.logger, "exception", fail)
    result = parse_and_validate(build_csv(valid_line(usage_minutes_last_30d="0" * 5_000 + "5")))
    assert result.valid_records[0].usage_minutes_last_30d == 5


def test_leading_zeros_then_too_large_is_limit_error() -> None:
    result = parse_and_validate(build_csv(valid_line(usage_minutes_last_30d="0" * 5_000 + "9" * 11)))
    assert messages(result) == ["usage_minutes_last_30d en fazla 2.147.483.647 olabilir."]


def test_only_zeros_is_zero() -> None:
    result = parse_and_validate(build_csv(valid_line(late_payments_last_90d="0" * 5_000)))
    assert result.valid_records[0].late_payments_last_90d == 0
