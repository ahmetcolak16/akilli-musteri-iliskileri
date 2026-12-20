"""Bellek içi depo ve içe aktarma akışı testleri (HTTP'siz)."""

from __future__ import annotations

from datetime import date
from typing import Sequence

import pytest

from app import REPO_ROOT
from app.dependencies import get_subscriber_repository
from app.repositories.base import ImportSaveResult, NewRun, RepositoryError, SubscriberRepository
from app.repositories.analysis_jobs import InMemoryAnalysisJobStore
from app.repositories.memory import InMemorySubscriberRepository
from app.services.analyzer import FakeAnalyzer
from app.services.csv_import import MISSING_REQUIRED_COLUMNS, SubscriberRecord, parse_and_validate
from app.services.importer import run_import
from ml.schema import REQUIRED_COLUMNS
from tests.test_csv_import_service import build_csv, valid_line

DEMO_CSV = REPO_ROOT / "data" / "examples" / "demo_subscribers_small.csv"

INFO = FakeAnalyzer.info


class FailingRepository:
    """Veritabanı yazma hatasını taklit eder."""

    analyses = InMemoryAnalysisJobStore()

    def save_import(self, records: Sequence[SubscriberRecord], run: NewRun) -> ImportSaveResult:
        raise RepositoryError("bağlantı koptu")


def _records(*lines: str) -> list[SubscriberRecord]:
    return parse_and_validate(build_csv(*lines)).valid_records


# --- Depo ---------------------------------------------------------------------


def test_memory_repository_saves_and_reads_back() -> None:
    repo = InMemorySubscriberRepository()
    result = repo.save_many(_records(valid_line("A001")))
    assert [r.subscriber_id for r in result.saved] == ["A001"]
    assert result.conflicts == []
    assert repo.count() == 1
    stored = repo.get("A001", date(2026, 12, 7))
    assert stored is not None
    assert stored.subscription_plan == "Premium"
    assert stored.latest_support_message is None


def test_memory_repository_keeps_existing_record_on_conflict() -> None:
    repo = InMemorySubscriberRepository()
    repo.save_many(_records(valid_line("A001", full_name="İlk Ad")))
    result = repo.save_many(_records(valid_line("A001", full_name="Yeni Ad"), valid_line("A002")))
    assert [r.subscriber_id for r in result.saved] == ["A002"]
    assert [r.subscriber_id for r in result.conflicts] == ["A001"]
    assert repo.get("A001", date(2026, 12, 7)).full_name == "İlk Ad"
    assert repo.count() == 2


def test_memory_repository_satisfies_protocol() -> None:
    repo: SubscriberRepository = InMemorySubscriberRepository()
    run = NewRun.for_analyzer("ozet", INFO)
    first = repo.save_import(_records(valid_line("A1"), valid_line("A2")), run)
    assert [s.record_id for s in first.saved] == [1, 2]
    assert repo.analyses.get(first.analysis_id).subscriber_count == 2
    assert repo.save_import(_records(valid_line("A1")), run).analysis_id is None


def test_dependency_returns_same_repository_instance() -> None:
    assert get_subscriber_repository() is get_subscriber_repository()


# --- İçe aktarma akışı --------------------------------------------------------


def test_first_upload_imports_all_demo_rows() -> None:
    repo = InMemorySubscriberRepository()
    outcome = run_import(DEMO_CSV.read_bytes(), repo, INFO)
    assert outcome.file_error is None
    assert outcome.imported_count == 18
    assert outcome.rejected_count == 0
    assert repo.count() == 18


def test_second_upload_of_same_file_imports_nothing() -> None:
    repo = InMemorySubscriberRepository()
    data = DEMO_CSV.read_bytes()
    run_import(data, repo, INFO)
    outcome = run_import(data, repo, INFO)

    assert outcome.imported_count == 0
    assert outcome.rejected_count == 18
    assert len(outcome.errors) == 18
    assert all("sistemde zaten var" in e.message for e in outcome.errors)
    assert [e.row for e in outcome.errors] == sorted(e.row for e in outcome.errors)
    assert repo.count() == 18


def test_mixed_upload_combines_validation_and_conflict_errors_in_row_order() -> None:
    repo = InMemorySubscriberRepository()
    repo.save_many(_records(valid_line("C003")))
    lines = [valid_line(f"C{i:03d}") for i in range(1, 6)]
    lines[0] = valid_line("C001", subscription_plan="")  # satır 2: doğrulama hatası
    outcome = run_import(build_csv(*lines), repo, INFO)

    assert outcome.imported_count == 3  # C002, C004, C005
    assert outcome.rejected_count == 2
    assert [e.row for e in outcome.errors] == [2, 4]
    assert repo.count() == 4


def test_rejected_file_creates_no_records() -> None:
    repo = InMemorySubscriberRepository()
    header_without_id = ",".join(REQUIRED_COLUMNS[1:])
    line_without_id = ",".join(valid_line().split(",")[1:])
    outcome = run_import(build_csv(line_without_id, header=header_without_id), repo, INFO)
    assert outcome.file_error is not None
    assert outcome.file_error.code == MISSING_REQUIRED_COLUMNS
    assert repo.count() == 0


def test_all_invalid_rows_do_not_touch_repository() -> None:
    outcome = run_import(build_csv(valid_line("Z1", subscription_plan="")), FailingRepository(), INFO)
    assert outcome.imported_count == 0
    assert outcome.rejected_count == 1


def test_repository_failure_is_not_reported_as_success() -> None:
    with pytest.raises(RepositoryError):
        run_import(build_csv(valid_line("F1")), FailingRepository(), INFO)
