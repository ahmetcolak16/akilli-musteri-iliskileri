"""Yanıtları ortak sözleşmenin (tests/contract/hedef_openapi.json) şemalarıyla doğrular."""

from __future__ import annotations

import json
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx
from jsonschema import Draft202012Validator

CONTRACT_DIR = Path(__file__).parent / "contract"


def _loads(text: str) -> Any:
    # Ondalıklar Decimal okunur; yoksa "0.01'in katı" kuralı kayan nokta hatasıyla yanlış sonuç verir.
    return json.loads(text, parse_float=Decimal)


@lru_cache
def contract() -> dict[str, Any]:
    return _loads((CONTRACT_DIR / "hedef_openapi.json").read_text(encoding="utf-8"))


@lru_cache
def examples() -> dict[str, Any]:
    return _loads((CONTRACT_DIR / "ornekler.json").read_text(encoding="utf-8"))


def schema_errors(schema: dict[str, Any], value: Any) -> list[str]:
    validator = Draft202012Validator({**schema, "components": contract()["components"]})
    return [f"{list(e.absolute_path)}: {e.message}" for e in validator.iter_errors(value)]


def assert_contract(response: httpx.Response, method: str, path: str) -> None:
    """Yanıtın durum kodu ve gövdesi, hedef OpenAPI'deki işlemin tanımına uymalıdır."""
    responses = contract()["paths"][path][method]["responses"]
    code = str(response.status_code)
    assert code in responses, f"{method.upper()} {path} için {code} sözleşmede yok: {response.text}"
    schema = responses[code]["content"]["application/json"]["schema"]
    errors = schema_errors(schema, _loads(response.text))
    assert not errors, f"{errors}\n{response.text}"
