"""Testlerde ortak yardımcılar."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import httpx

from app.repositories.base import SavedRecord, UserAccount
from app.services.csv_import import SubscriberRecord
from tests.contract_schema import assert_contract

# Oturumu sınamayan testlerde isteği yapan kullanıcı.
TEST_USER = UserAccount(1, "deneme", "Deneme", "Müşteri İlişkileri Yetkilisi", "active", False, "")


def as_scope(records: Sequence[SubscriberRecord]) -> list[SavedRecord]:
    return [SavedRecord(i, record) for i, record in enumerate(records, start=1)]


def import_summary(response: httpx.Response) -> dict[str, Any]:
    """Yükleme yanıtını sözleşmeyle doğrular ve `analysis_id` olmadan döndürür.

    Şema, kayıt yazıldıysa sayısal bir kimlik, hiç yazılmadıysa null bekler. Dosya
    reddinde (422, 413, 503) alan yanıtta hiç bulunmaz.
    """
    assert_contract(response, "post", "/api/imports")
    body = dict(response.json())
    assert ("analysis_id" in body) == (response.status_code == 200), body
    body.pop("analysis_id", None)
    return body
