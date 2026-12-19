"""İçe aktarma akışı: doğrula → depoya yaz → sonucu özetle (HTTP'den bağımsız).

`imported_count` yalnızca depoya başarıyla yazılan satırları sayar (Görev Planı §4).
Depoda zaten bulunan kimlik-tarih satırları reddedilir; önceki kayıt korunur.
Depolama hatası `RepositoryError` olarak yukarı iletilir; başarı olarak bildirilmez.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from app.repositories.base import NewRun, SubscriberRepository
from app.services.analyzer import AnalyzerInfo
from app.services.csv_import import FileError, RowError, SubscriberRecord, parse_and_validate


@dataclass(frozen=True)
class ImportOutcome:
    file_error: FileError | None = None
    imported_count: int = 0
    rejected_count: int = 0
    errors: list[RowError] = field(default_factory=list)
    saved_records: list[SubscriberRecord] = field(default_factory=list)
    """Bu yüklemede depoya yazılan kayıtlar; analiz yalnızca bunlar için başlar."""
    analysis_id: str | None = None
    """Kayıtlarla birlikte açılan analiz; kayıt yazılmadıysa None."""


def run_import(
    data: bytes, repository: SubscriberRepository, analyzer_info: AnalyzerInfo
) -> ImportOutcome:
    validation = parse_and_validate(data)
    if validation.file_error is not None:
        return ImportOutcome(file_error=validation.file_error)

    errors = list(validation.errors)
    rejected_count = validation.rejected_count
    saved_records: list[SubscriberRecord] = []
    analysis_id: str | None = None

    if validation.valid_records:
        run = NewRun.for_analyzer(hashlib.sha256(data).hexdigest(), analyzer_info)
        result = repository.save_import(validation.valid_records, run)
        saved_records = [s.record for s in result.saved]
        analysis_id = result.analysis_id
        rejected_count += len(result.conflicts)
        errors.extend(
            RowError(
                record.source_row,
                f"Yinelenen kayıt: {record.subscriber_id} abonesinin "
                f"{record.snapshot_date.isoformat()} tarihli kaydı sistemde zaten var. "
                "Önceki kayıt korundu.",
            )
            for record in result.conflicts
        )

    errors.sort(key=lambda e: e.row)
    return ImportOutcome(
        imported_count=len(saved_records),
        rejected_count=rejected_count,
        errors=errors,
        saved_records=saved_records,
        analysis_id=analysis_id,
    )
