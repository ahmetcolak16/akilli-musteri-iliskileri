"""Testlerde ortak yardımcılar."""

from __future__ import annotations

import re
from typing import Any

import httpx

ANALYSIS_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")


def import_summary(response: httpx.Response) -> dict[str, Any]:
    """Yükleme yanıtını `analysis_id` olmadan döndürür ve o alanın kuralını doğrular.

    En az bir kayıt yazıldıysa `analysis_id` bulunmalı; hiç kayıt yazılmadıysa alan
    yanıtta hiç yer almamalı (analiz başlamaz).
    """
    body = dict(response.json())
    analysis_id = body.pop("analysis_id", None)
    if body.get("imported_count", 0) > 0:
        assert analysis_id is not None and ANALYSIS_ID_PATTERN.match(analysis_id), body
    else:
        assert "analysis_id" not in response.json(), response.json()
    return body
