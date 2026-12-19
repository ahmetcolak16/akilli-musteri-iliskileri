"""Adım 11: yüklemenin PostgreSQL'e tek işlemde yazılması (B1, B2)."""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from psycopg_pool import ConnectionPool

from app import REPO_ROOT
from app.db import create_pool
from app.dependencies import get_analyzer
from app.main import app
from app.repositories.base import NewRun, RepositoryError
from app.repositories.postgres_imports import PostgresSubscriberRepository
from app.services.analyzer import FakeAnalyzer
from app.services.csv_import import SubscriberRecord, parse_and_validate
from tests.contract_schema import assert_contract
from tests.db.conftest import require_test_database
from tests.test_csv_import_service import build_csv, valid_line
from tests.test_imports_api import upload

FIXTURES = Path(__file__).parent.parent / "fixtures"
Scalar = Callable[..., object]

SUBSCRIBERS = "SELECT count(*) FROM subscribers WHERE starts_with(subscriber_id, %s)"
RUNS = "SELECT count(*) FROM analysis_runs WHERE dataset_snapshot_id = %s"
LINKS = "SELECT count(*) FROM analysis_run_subscribers WHERE analysis_run_id = %s"


def mixed_csv(uid: str) -> bytes:
    return (FIXTURES / "mixed_9_valid_1_invalid.csv").read_bytes().replace(b"MIX-", uid.encode())


def records(*lines: str) -> list[SubscriberRecord]:
    validation = parse_and_validate(build_csv(*lines))
    assert validation.errors == []
    return validation.valid_records


def new_run(snapshot_id: str, **changes: object) -> NewRun:
    return replace(NewRun.for_analyzer(snapshot_id, FakeAnalyzer().info), **changes)


def test_mixed_csv_writes_subscribers_run_and_links(
    pg_client: TestClient, pool: ConnectionPool, scalar: Scalar, uid: str
) -> None:
    data = mixed_csv(uid)
    response = upload(pg_client, data)
    assert_contract(response, "post", "/api/imports")
    body = response.json()
    assert (body["imported_count"], body["rejected_count"]) == (9, 1)
    assert [e["row"] for e in body["errors"]] == [7]
    assert scalar(SUBSCRIBERS, uid) == 9

    with pool.connection() as conn:
        run = conn.execute(
            "SELECT id, status, churn_model_name, initial_budget_try, initial_support_slots, completed_at"
            " FROM analysis_runs WHERE dataset_snapshot_id = %s",
            (hashlib.sha256(data).hexdigest(),),
        ).fetchall()
        links = conn.execute(
            "SELECT l.source_row, l.import_order, s.subscriber_id FROM analysis_run_subscribers l"
            " JOIN subscribers s ON s.id = l.subscriber_record_id"
            " WHERE l.analysis_run_id = %s ORDER BY l.import_order",
            (body["analysis_id"],),
        ).fetchall()
    assert run == [(int(body["analysis_id"]), "pending", "fake", 2500, 15, None)]
    assert [row for row, _, _ in links] == [2, 3, 4, 5, 6, 8, 9, 10, 11]
    assert [order for _, order, _ in links] == list(range(1, 10))
    assert [sid for _, _, sid in links] == [f"{uid}{n:03d}" for n in (1, 2, 3, 4, 5, 7, 8, 9, 10)]


def test_same_file_twice_adds_nothing(pg_client: TestClient, scalar: Scalar, uid: str) -> None:
    data = mixed_csv(uid)
    upload(pg_client, data)
    again = upload(pg_client, data)
    assert_contract(again, "post", "/api/imports")
    body = again.json()
    assert (body["imported_count"], body["rejected_count"], body["analysis_id"]) == (0, 10, None)
    assert scalar(SUBSCRIBERS, uid) == 9
    assert scalar(RUNS, hashlib.sha256(data).hexdigest()) == 1


def test_same_subscriber_on_another_date_is_accepted(pg_client: TestClient, uid: str) -> None:
    upload(pg_client, build_csv(valid_line(f"{uid}1")))
    body = upload(pg_client, build_csv(valid_line(f"{uid}1", snapshot_date="2026-12-08"))).json()
    assert body["imported_count"] == 1


def test_conflict_keeps_first_record_and_links_only_new_one(
    pg_client: TestClient, scalar: Scalar, uid: str
) -> None:
    upload(pg_client, build_csv(valid_line(f"{uid}1", full_name="İlk Ad")))
    body = upload(
        pg_client, build_csv(valid_line(f"{uid}1", full_name="Yeni Ad"), valid_line(f"{uid}2"))
    ).json()
    assert (body["imported_count"], body["errors"][0]["row"]) == (1, 2)
    assert scalar("SELECT full_name FROM subscribers WHERE subscriber_id = %s", f"{uid}1") == "İlk Ad"
    assert scalar(LINKS, body["analysis_id"]) == 1


def test_stored_values_round_trip(pg_client: TestClient, pool: ConnectionPool, uid: str) -> None:
    line = valid_line(
        f"{uid}1",
        full_name="Işıl Çağrı Öğüt",
        last_login_at="2026-12-03T18:00:00+03:00",
        latest_support_message='"Ödemem geçmedi; DROP, %s 😀"',
    )
    upload(pg_client, build_csv(line, valid_line(f"{uid}2", last_login_at="")))
    with pool.connection() as conn:
        rows = conn.execute(
            "SELECT full_name, snapshot_date, (last_login_at AT TIME ZONE 'UTC')::text,"
            " latest_support_message FROM subscribers WHERE starts_with(subscriber_id, %s) ORDER BY subscriber_id",
            (uid,),
        ).fetchall()
    assert rows[0] == (
        "Işıl Çağrı Öğüt", date(2026, 12, 7), "2026-12-03 15:00:00", "Ödemem geçmedi; DROP, %s 😀"
    )
    assert rows[1][2:] == (None, None)


def test_sql_in_subscriber_id_is_plain_text(pg_client: TestClient, scalar: Scalar, uid: str) -> None:
    evil = f"{uid}'; DROP TABLE subscribers; --"
    assert upload(pg_client, build_csv(valid_line(evil))).json()["imported_count"] == 1
    assert scalar("SELECT count(*) FROM subscribers WHERE subscriber_id = %s", evil) == 1


def test_all_invalid_file_opens_no_run(pg_client: TestClient, scalar: Scalar) -> None:
    data = (FIXTURES / "all_invalid.csv").read_bytes()
    assert upload(pg_client, data).json()["analysis_id"] is None
    assert scalar(RUNS, hashlib.sha256(data).hexdigest()) == 0


# --- Ya hep ya hiç ------------------------------------------------------------


def test_failure_opening_run_rolls_back_subscribers(
    pg_repo: PostgresSubscriberRepository, scalar: Scalar, uid: str
) -> None:
    # Geçersiz algoritma adı, aboneler eklendikten sonra veritabanı kısıtına takılır.
    run = new_run(uid, selection_algorithm_name="uydurma")
    with pytest.raises(RepositoryError):
        pg_repo.save_import(records(valid_line(f"{uid}1")), run)
    assert (scalar(SUBSCRIBERS, uid), scalar(RUNS, uid)) == (0, 0)


def test_failure_in_last_write_rolls_back_everything(
    pg_repo: PostgresSubscriberRepository, scalar: Scalar, uid: str
) -> None:
    # source_row >= 2 kısıtı son tabloda, yani aboneler ve analiz yazıldıktan sonra hata verir.
    good, bad = records(valid_line(f"{uid}1"), valid_line(f"{uid}2"))
    with pytest.raises(RepositoryError):
        pg_repo.save_import([good, replace(bad, source_row=1)], new_run(uid))
    assert (scalar(SUBSCRIBERS, uid), scalar(RUNS, uid)) == (0, 0)
    # Havuza dönen bağlantı kullanılabilir durumda kalır.
    assert pg_repo.save_import([good], new_run(uid)).analysis_id is not None


def test_database_error_is_503_over_http(pg_client: TestClient, scalar: Scalar, uid: str) -> None:
    class BadInfo(FakeAnalyzer):
        info = replace(FakeAnalyzer.info, selection_algorithm_name="uydurma")

    app.dependency_overrides[get_analyzer] = BadInfo
    response = upload(pg_client, build_csv(valid_line(f"{uid}1")))
    assert_contract(response, "post", "/api/imports")
    assert (response.status_code, response.json()["code"]) == (503, "storage_error")
    assert "uydurma" not in response.text and "chk_" not in response.text
    assert scalar(SUBSCRIBERS, uid) == 0


def test_unreachable_server_is_repository_error() -> None:
    with create_pool("postgresql://x@127.0.0.1:1/yok_test", timeout=1) as dead:
        with pytest.raises(RepositoryError):
            PostgresSubscriberRepository(dead).save_import(records(valid_line()), new_run("x"))


# --- Eşzamanlılık, süre, kalıcılık ---------------------------------------------


@pytest.mark.parametrize("reverse", [False, True], ids=["ayni_sira", "ters_sira"])
def test_concurrent_uploads_save_each_row_once(
    pg_client: TestClient, scalar: Scalar, uid: str, reverse: bool
) -> None:
    lines = [valid_line(f"{uid}{i:04d}") for i in range(500)]
    files = [build_csv(*lines), build_csv(*(reversed(lines) if reverse else lines))]
    with ThreadPoolExecutor(2) as threads:
        responses = list(threads.map(lambda data: upload(TestClient(app), data), files))
    assert [r.status_code for r in responses] == [200, 200], [r.text[:200] for r in responses]
    assert sum(r.json()["imported_count"] for r in responses) == 500
    assert scalar(SUBSCRIBERS, uid) == 500


def test_1000_rows_under_10_seconds(pg_client: TestClient, uid: str) -> None:
    text = (REPO_ROOT / "data" / "examples" / "subscribers_1000.csv").read_text(encoding="utf-8")
    header, *lines = text.splitlines()
    data = "\n".join([header, *(uid + line for line in lines)]).encode()
    started = time.perf_counter()
    body = upload(pg_client, data).json()
    assert time.perf_counter() - started < 10
    assert (body["imported_count"], body["rejected_count"]) == (1000, 0)


def test_run_survives_a_new_connection_pool(
    pg_client: TestClient, db_url: str, uid: str
) -> None:
    analysis_id = upload(pg_client, mixed_csv(uid)).json()["analysis_id"]
    response = pg_client.get(f"/api/analyses/{analysis_id}")
    assert_contract(response, "get", "/api/analyses/{analysis_id}")
    assert response.json()["status"] == "pending"
    assert response.json()["started_at"].endswith("Z")  # bellek deposuyla aynı: UTC
    assert response.json()["resources"]["remaining_budget_try"] == 2500
    with create_pool(db_url) as fresh:
        job = PostgresSubscriberRepository(fresh).analyses.get(analysis_id)
    assert (job.analysis_id, job.status, job.subscriber_count) == (analysis_id, "pending", 9)


@pytest.mark.parametrize("missing", ["9223372036854775807", "99999999999999999999"])
def test_unknown_run_is_404(pg_client: TestClient, missing: str) -> None:
    assert pg_client.get(f"/api/analyses/{missing}").status_code == 404


# --- Sınır değerler ve güvenlik ------------------------------------------------


@pytest.mark.parametrize("name", ["edge_values", "valid_10", "no_support_message", "duplicate_rows"])
def test_every_row_we_accept_fits_the_schema(
    pg_repo: PostgresSubscriberRepository, uid: str, name: str
) -> None:
    valid = parse_and_validate((FIXTURES / f"{name}.csv").read_bytes()).valid_records
    mine = [replace(r, subscriber_id=uid + r.subscriber_id) for r in valid]
    assert valid and len(pg_repo.save_import(mine, new_run(uid)).saved) == len(mine)


def test_oversized_subscriber_id_rejects_only_its_row(pg_client: TestClient, uid: str) -> None:
    # Benzersizlik dizini ~2700 baytı aşan anahtarı alamaz; tek satır bütün dosyayı düşürmemeli.
    huge = uid + "".join(hashlib.sha256(str(i).encode()).hexdigest() for i in range(100))
    response = upload(pg_client, build_csv(valid_line(huge), valid_line(f"{uid}2")))
    assert response.status_code == 200, response.text[:200]
    body = response.json()
    assert (body["imported_count"], [e["row"] for e in body["errors"]]) == (1, [2])


def test_pgpassword_does_not_override_pgpass(db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PGPASSWORD", "yanlis-parola")
    with create_pool(db_url, timeout=5) as own, own.connection() as conn:
        assert conn.execute("SELECT 1").fetchone() == (1,)


def test_refuses_databases_not_named_test() -> None:
    with pytest.raises(RuntimeError, match="_test"):
        require_test_database("postgresql://akilli_musteri_app@127.0.0.1:5432/akilli_musteri")
