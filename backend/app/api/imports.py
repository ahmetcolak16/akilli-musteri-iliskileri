"""POST /api/imports: sentetik abone CSV dosyasını içe aktarır.

Görev Planı §4 yanıt sözleşmesi (Ahmet'in `frontend/src/api/importsClient.js` örnekleriyle aynı):

| Durum                                   | HTTP | Gövde                                         |
|-----------------------------------------|------|-----------------------------------------------|
| Dosya işlendi                           | 200  | imported_count, rejected_count, errors        |
| ... ve en az bir kayıt yazıldı          | 200  | + analysis_id (analiz arka planda başladı)    |
| Zorunlu sütun eksik                     | 422  | code=missing_required_columns, missing_columns|
| Aynı sütun başlığı birden fazla kez var | 422  | code=duplicate_columns, duplicate_columns     |
| Adı boş sütun başlığı var               | 422  | code=empty_column_headers, empty_column_positions |
| Dosya boş / yalnızca başlık             | 422  | code=empty_csv                                |
| CSV olarak okunamıyor / .csv değil      | 422  | code=invalid_csv                              |
| Eğitim etiketi sütunu var               | 422  | code=unexpected_label_column                  |
| `file` alanı gönderilmedi               | 422  | code=file_required                            |
| 10.000.000 bayt sınırı aşıldı           | 413  | code=file_too_large                           |
| Kayıtlar depoya yazılamadı              | 503  | code=storage_error                            |

İsterler: FR-001, FR-005, FR-006, FR-007, FR-052, NFR-011.
"""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, File, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.dependencies import get_analysis_job_store, get_analyzer, get_subscriber_repository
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


class RowErrorOut(BaseModel):
    row: int = Field(description="Dosyadaki fiziksel satır numarası (başlık = 1).")
    message: str


class ImportSummary(BaseModel):
    imported_count: int = Field(description="Depoya başarıyla yazılan satır sayısı.")
    rejected_count: int = Field(description="Reddedilen veri satırı sayısı.")
    errors: list[RowErrorOut]
    analysis_id: str | None = Field(
        default=None,
        description=(
            "Yalnızca en az bir kayıt yazıldığında döner; analiz arka planda başlamıştır. "
            "Durum: GET /api/analyses/{analysis_id}. Kayıt yazılmadıysa alan yer almaz."
        ),
    )


class ImportFileError(BaseModel):
    code: str
    message: str
    missing_columns: list[str] | None = Field(
        default=None, description="Yalnızca code=missing_required_columns olduğunda döner."
    )
    duplicate_columns: list[str] | None = Field(
        default=None, description="Yalnızca code=duplicate_columns olduğunda döner."
    )
    empty_column_positions: list[int] | None = Field(
        default=None,
        description="Yalnızca code=empty_column_headers olduğunda döner; adı boş sütunların 1'den başlayan sırası.",
    )


_STATUS_BY_CODE = {FILE_TOO_LARGE: 413, STORAGE_ERROR: 503}


def _file_error_response(error: FileError) -> JSONResponse:
    status = _STATUS_BY_CODE.get(error.code, 422)
    body: dict[str, object] = {"code": error.code, "message": error.message}
    if error.code == MISSING_REQUIRED_COLUMNS:
        body["missing_columns"] = error.missing_columns
    if error.code == DUPLICATE_COLUMNS:
        body["duplicate_columns"] = error.duplicate_columns
    if error.code == EMPTY_COLUMN_HEADERS:
        body["empty_column_positions"] = error.empty_column_positions
    return JSONResponse(status_code=status, content=body)


@router.post(
    "/imports",
    response_model=ImportSummary,
    response_model_exclude_none=True,
    summary="Sentetik abone CSV dosyasını içe aktar",
    responses={
        413: {"model": ImportFileError, "description": "Dosya 10 MB sınırını aşıyor."},
        422: {"model": ImportFileError, "description": "Dosya bütünüyle reddedildi; kayıt oluşturulmadı."},
        503: {"model": ImportFileError, "description": "Kayıtlar depoya yazılamadı; kayıt oluşturulmadı."},
    },
)
async def import_subscribers(
    background_tasks: BackgroundTasks,
    file: UploadFile | None = File(default=None, description="UTF-8, virgülle ayrılmış .csv dosyası"),
    repository: SubscriberRepository = Depends(get_subscriber_repository),
    job_store: InMemoryAnalysisJobStore = Depends(get_analysis_job_store),
    analyzer: Analyzer = Depends(get_analyzer),
) -> ImportSummary | JSONResponse:
    if file is None:
        return _file_error_response(
            FileError(FILE_REQUIRED, "Yüklenecek bir CSV dosyası seçin (form alanı: file).")
        )

    filename = (file.filename or "").lower()
    if not filename.endswith(".csv"):
        return _file_error_response(
            FileError(INVALID_CSV, "Yalnızca .csv uzantılı dosyalar yüklenebilir.")
        )

    # Sınırın bir bayt fazlası okunur; böylece sınırı aşan dosya tamamen belleğe alınmadan anlaşılır.
    data = await file.read(MAX_CSV_BYTES + 1)

    try:
        outcome = run_import(data, repository)
    except RepositoryError:
        return _file_error_response(
            FileError(
                STORAGE_ERROR,
                "Kayıtlar veritabanına yazılamadı. Hiçbir kayıt eklenmedi; lütfen tekrar deneyin.",
            )
        )

    if outcome.file_error is not None:
        return _file_error_response(outcome.file_error)

    # Geçerli kayıt yazılmadıysa analiz başlamaz (Görev Planı §4).
    analysis_id = None
    if outcome.saved_records:
        job = job_store.create(len(outcome.saved_records))
        analysis_id = job.analysis_id
        # Yanıt gönderildikten sonra çalışır; yükleme analizi beklemez.
        background_tasks.add_task(
            run_analysis_job, analysis_id, outcome.saved_records, analyzer, job_store
        )

    return ImportSummary(
        imported_count=outcome.imported_count,
        rejected_count=outcome.rejected_count,
        errors=[RowErrorOut(row=e.row, message=e.message) for e in outcome.errors],
        analysis_id=analysis_id,
    )
