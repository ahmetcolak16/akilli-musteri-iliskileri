"""POST /api/imports: sentetik abone CSV dosyasını içe aktarır.

Yanıtlar ortak sözleşmeye (1.2 taslağı, `tests/contract/`) uyar:

| Durum                                   | HTTP | Gövde                                         |
|-----------------------------------------|------|-----------------------------------------------|
| Dosya işlendi                           | 200  | imported_count, rejected_count, errors        |
| ... ve en az bir kayıt yazıldı          | 200  | analysis_id = "41" (analiz kaydı açıldı)     |
| ... ama hiç kayıt yazılmadı             | 200  | analysis_id = null (analiz başlamaz)          |
| Zorunlu sütun eksik                     | 422  | code=missing_required_columns, missing_columns|
| Aynı sütun başlığı birden fazla kez var | 422  | code=duplicate_columns, duplicate_columns     |
| Adı boş sütun başlığı var               | 422  | code=empty_column_headers, empty_column_positions |
| Dosya boş / yalnızca başlık             | 422  | code=empty_csv                                |
| CSV olarak okunamıyor / .csv değil      | 422  | code=invalid_csv                              |
| Eğitim etiketi sütunu var               | 422  | code=unexpected_label_column                  |
| `file` alanı gönderilmedi               | 422  | code=file_required                            |
| `file` alanında dosya yerine metin var  | 422  | code=validation_error                         |
| 10.000.000 bayt sınırı aşıldı           | 413  | code=file_too_large                           |
| Kayıtlar depoya yazılamadı              | 503  | code=storage_error                            |

İsterler: FR-001, FR-005, FR-006, FR-007, FR-052, NFR-011.
"""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, File, UploadFile

from app.api.errors import ApiError, error_responses
from app.api.schemas import ImportOut, RowErrorOut
from app.dependencies import get_analyzer, get_subscriber_repository
from app.repositories.analysis_jobs import InMemoryAnalysisJobStore
from app.repositories.base import RepositoryError, SubscriberRepository
from app.services.analysis_jobs import run_analysis_job
from app.services.analyzer import Analyzer
from app.services.csv_import import (
    DUPLICATE_COLUMNS,
    EMPTY_COLUMN_HEADERS,
    FILE_TOO_LARGE,
    INVALID_CSV,
    MISSING_REQUIRED_COLUMNS,
    FileError,
)
from app.services.importer import run_import
from ml.schema import MAX_CSV_BYTES

router = APIRouter(prefix="/api", tags=["içe aktarma"])

FILE_REQUIRED = "file_required"
STORAGE_ERROR = "storage_error"


_STATUS_BY_CODE = {FILE_TOO_LARGE: 413, STORAGE_ERROR: 503}


def _api_error(error: FileError) -> ApiError:
    extra: dict[str, object] = {}
    if error.code == MISSING_REQUIRED_COLUMNS:
        extra["missing_columns"] = error.missing_columns
    if error.code == DUPLICATE_COLUMNS:
        extra["duplicate_columns"] = error.duplicate_columns
    if error.code == EMPTY_COLUMN_HEADERS:
        extra["empty_column_positions"] = error.empty_column_positions
    return ApiError(_STATUS_BY_CODE.get(error.code, 422), error.code, error.message, **extra)


@router.post(
    "/imports",
    response_model=ImportOut,
    summary="Sentetik abone CSV dosyasını içe aktar",
    responses=error_responses(413, 422, 500, 503),
)
def import_subscribers(
    background_tasks: BackgroundTasks,
    file: UploadFile | None = File(default=None, description="UTF-8, virgülle ayrılmış .csv dosyası"),
    repository: SubscriberRepository = Depends(get_subscriber_repository),
    analyzer: Analyzer = Depends(get_analyzer),
) -> ImportOut:
    if file is None:
        raise _api_error(
            FileError(FILE_REQUIRED, "Yüklenecek bir CSV dosyası seçin (form alanı: file).")
        )

    filename = (file.filename or "").lower()
    if not filename.endswith(".csv"):
        raise _api_error(
            FileError(INVALID_CSV, "Yalnızca .csv uzantılı dosyalar yüklenebilir.")
        )

    # Sınırın bir bayt fazlası okunur; böylece sınırı aşan dosya tamamen belleğe alınmadan anlaşılır.
    data = file.file.read(MAX_CSV_BYTES + 1)

    try:
        outcome = run_import(data, repository, analyzer.info)
    except RepositoryError as exc:
        raise _api_error(
            FileError(
                STORAGE_ERROR,
                "Kayıtlar veritabanına yazılamadı. Hiçbir kayıt eklenmedi; lütfen tekrar deneyin.",
            )
        ) from exc

    if outcome.file_error is not None:
        raise _api_error(outcome.file_error)

    # Geçerli kayıt yazılmadıysa analiz başlamaz (Görev Planı §4).
    # PostgreSQL'deki analiz şimdilik `pending` kalır; sonuç yazma B3 ile eklenecek.
    if outcome.analysis_id and isinstance(repository.analyses, InMemoryAnalysisJobStore):
        # Yanıt gönderildikten sonra çalışır; yükleme analizi beklemez.
        background_tasks.add_task(
            run_analysis_job,
            outcome.analysis_id,
            outcome.saved_records,
            analyzer,
            repository.analyses,
        )

    return ImportOut(
        imported_count=outcome.imported_count,
        rejected_count=outcome.rejected_count,
        errors=[RowErrorOut(row=e.row, message=e.message) for e in outcome.errors],
        analysis_id=outcome.analysis_id,
    )
