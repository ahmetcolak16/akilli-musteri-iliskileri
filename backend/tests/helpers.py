"""Testlerde ortak yardımcılar."""

from __future__ import annotations

from typing import Any

import httpx

from tests.contract_schema import assert_contract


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
