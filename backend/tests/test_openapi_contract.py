"""Adım 19: üretilen API belgesi (/openapi.json) ile hedef sözleşmenin karşılaştırılması (B8).

Yanıtların gerçek içeriğini `assert_contract` sınar. Buradaki testler belgenin kendisini sınar:
React ekibi adresleri, alanları ve hata kodlarını bu belgeden okur.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.main import app
from tests.contract_schema import contract

GENERATED = app.openapi()
TARGET = contract()
OPERATIONS = [(method, path) for path, methods in TARGET["paths"].items() for method in methods]
each_operation = pytest.mark.parametrize(
    ("method", "path"), OPERATIONS, ids=[f"{method} {path}" for method, path in OPERATIONS]
)


def pair(method: str, path: str) -> tuple[dict[str, Any], dict[str, Any]]:
    return GENERATED["paths"][path][method], TARGET["paths"][path][method]


def fields(schema: dict[str, Any], document: dict[str, Any], prefix: str = "") -> set[str]:
    """Şemadaki bütün alanların yolları, ör. `items.[].churn.risk_level`."""
    if "$ref" in schema:
        found: Any = document
        for key in schema["$ref"].removeprefix("#/").split("/"):
            found = found[key]
        return fields(found, document, prefix)
    paths: set[str] = set()
    for keyword in ("oneOf", "anyOf", "allOf"):
        for option in schema.get(keyword, []):
            paths |= fields(option, document, prefix)
    children = dict(schema.get("properties", {}))
    if "items" in schema:
        children["[]"] = schema["items"]
    for name, child in children.items():
        paths |= {prefix + name} | fields(child, document, f"{prefix}{name}.")
    return paths


def body_fields(content: dict[str, Any], document: dict[str, Any]) -> dict[str, set[str]]:
    return {media: fields(value["schema"], document) for media, value in content.items()}


def test_all_fifteen_operations_exist_and_nothing_else() -> None:
    generated = {(method, path) for path, methods in GENERATED["paths"].items() for method in methods}
    assert len(OPERATIONS) == 15
    assert generated == set(OPERATIONS)


@each_operation
def test_status_codes(method: str, path: str) -> None:
    ours, target = pair(method, path)
    assert set(ours["responses"]) == set(target["responses"])


@each_operation
def test_session_requirement(method: str, path: str) -> None:
    ours, target = pair(method, path)
    assert ours.get("security", []) == target.get("security", TARGET["security"])


@each_operation
def test_parameters(method: str, path: str) -> None:
    def described(operation: dict[str, Any]) -> dict[tuple[str, str], tuple[Any, ...]]:
        found = {}
        for parameter in operation.get("parameters", []):
            schemas = [parameter["schema"], *parameter["schema"].get("anyOf", [])]
            values = sorted(v for s in schemas for v in s.get("enum", []))
            limits = [s[k] for k in ("minimum", "maximum", "pattern") for s in schemas if k in s]
            key = (parameter["in"], parameter["name"])
            found[key] = (parameter.get("required", False), *values, *limits)
        return found

    ours, target = pair(method, path)
    assert described(ours) == described(target)


@each_operation
def test_request_body(method: str, path: str) -> None:
    ours, target = (operation.get("requestBody", {}) for operation in pair(method, path))
    assert ours.get("required") == target.get("required")
    assert body_fields(ours.get("content", {}), GENERATED) == body_fields(target.get("content", {}), TARGET)


@each_operation
def test_success_body_fields(method: str, path: str) -> None:
    ours, target = pair(method, path)
    [status] = [code for code in target["responses"] if code.startswith("2")]
    [our_fields] = body_fields(ours["responses"][status]["content"], GENERATED).values()
    [target_fields] = body_fields(target["responses"][status]["content"], TARGET).values()
    assert target_fields - our_fields == set()
    # Sözleşmenin içini tanımlamadığı nesnelerde (ör. loyalty.usage_continuity) ayrıntı verebiliriz.
    open_objects = {f for f in target_fields if not any(other.startswith(f + ".") for other in target_fields)}
    undocumented = {f for f in our_fields - target_fields if f.rpartition(".")[0] not in open_objects}
    assert undocumented == set()
