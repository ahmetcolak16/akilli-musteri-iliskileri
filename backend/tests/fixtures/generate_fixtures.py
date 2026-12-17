"""İçe aktarma senaryo CSV'lerini Alp Eren'in demo verisinden üretir.

Çalıştırma (backend klasöründe):  .venv\\Scripts\\python tests\\fixtures\\generate_fixtures.py

Her dosyanın abone kimlikleri farklı bir ön ek taşır; böylece dosyalar aynı sunucuya
art arda yüklendiğinde birbirleriyle "yinelenen kayıt" çakışması yaşamaz.
Beklenen sonuçlar README.md dosyasındadır ve tests/test_import_fixtures.py ile doğrulanır.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

FIXTURES_DIR = Path(__file__).resolve().parent
DEMO_CSV = FIXTURES_DIR.parents[2] / "data" / "examples" / "demo_subscribers_small.csv"


def _read_demo() -> tuple[list[str], list[dict[str, str]]]:
    with DEMO_CSV.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        return list(reader.fieldnames or []), list(reader)


def _write(name: str, header: list[str], rows: list[dict[str, str]], encoding: str = "utf-8") -> None:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=header, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    (FIXTURES_DIR / name).write_bytes(buffer.getvalue().encode(encoding))


def _with_ids(rows: list[dict[str, str]], prefix: str) -> list[dict[str, str]]:
    return [{**row, "subscriber_id": f"{prefix}-{i:03d}"} for i, row in enumerate(rows, start=1)]


def main() -> None:
    header, demo = _read_demo()

    # 1) Tamamen geçerli: 10 satır
    _write("valid_10.csv", header, _with_ids(demo[:10], "VAL"))

    # 2) Zorunlu sütun eksik: subscriber_id başlığı yok
    no_id_header = [c for c in header if c != "subscriber_id"]
    _write(
        "missing_column.csv",
        no_id_header,
        [{k: v for k, v in row.items() if k != "subscriber_id"} for row in demo[:3]],
    )

    # 3) 9 geçerli + 1 hatalı: 7. satırda (6. veri satırı) geciken ödeme toplamı aşıyor
    mixed = _with_ids(demo[:10], "MIX")
    mixed[5] = {**mixed[5], "payments_due_last_90d": "1", "late_payments_last_90d": "2"}
    _write("mixed_9_valid_1_invalid.csv", header, mixed)

    # 4) Yalnızca başlık
    _write("header_only.csv", header, [])

    # 5) Sıfır baytlık dosya
    (FIXTURES_DIR / "empty.csv").write_bytes(b"")

    # 6) UTF-8 olmayan kodlama (Windows-1254 / Türkçe ANSI)
    _write("invalid_encoding.csv", header, _with_ids(demo[:3], "ENC"), encoding="cp1254")

    # 7) Bütün satırlar hatalı: her satırda farklı bir neden
    bad = _with_ids(demo[:3], "BAD")
    bad[0] = {**bad[0], "subscription_plan": ""}
    bad[1] = {**bad[1], "snapshot_date": "07.12.2026"}
    bad[2] = {**bad[2], "logins_last_30d": "-3"}
    _write("all_invalid.csv", header, bad)

    # 8) Dosya içinde yinelenen kimlik-tarih: 4. satır 2. satırın tekrarı
    dup = _with_ids(demo[:3], "DUP")
    dup.append({**dup[0], "full_name": "Aynı Kayıt Tekrar"})
    _write("duplicate_rows.csv", header, dup)

    # 9) Destek mesajı olmayan aboneler (latest_support_message boş)
    _write(
        "no_support_message.csv",
        header,
        [{**row, "latest_support_message": ""} for row in _with_ids(demo[:5], "NOMSG")],
    )

    # 10) Aynı sütun başlığı iki kez: subscriber_id sonda tekrar ediyor
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow([*header, "subscriber_id"])
    for row in _with_ids(demo[:3], "DCOL"):
        writer.writerow([*(row[c] for c in header), "BASKA-KIMLIK"])
    (FIXTURES_DIR / "duplicate_column.csv").write_bytes(buffer.getvalue().encode("utf-8"))

    # 11) Sınır değerleri: 500 yerine satır hatası beklenir; sondaki boş satırlar yok sayılır
    edge = _with_ids(demo[:6], "EDGE")
    edge[1] = {**edge[1], "logins_last_30d": "²"}  # 3. satır: ASCII dışı rakam
    edge[2] = {**edge[2], "usage_minutes_last_30d": "9" * 5000}  # 4. satır: aşırı uzun sayı
    edge[3] = {**edge[3], "payments_due_last_90d": "2147483648"}  # 5. satır: INTEGER sınırı + 1
    edge[4] = {col: "" for col in header}  # 6. satır: bütün hücreler boş
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=header, lineterminator="\n")
    writer.writeheader()
    writer.writerows(edge)
    (FIXTURES_DIR / "edge_values.csv").write_bytes((buffer.getvalue() + "\n\n").encode("utf-8"))


if __name__ == "__main__":
    main()
    print(f"Senaryo dosyaları üretildi: {FIXTURES_DIR}")
