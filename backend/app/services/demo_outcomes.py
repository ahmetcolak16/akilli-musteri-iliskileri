"""Predefined, illustrative follow-up outcomes; never inferred from churn or approval."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

EXAMPLES = Path(__file__).resolve().parents[3] / "data" / "examples"
PENDING = "Sonuç bekliyor"
STATUSES = {PENDING, "Geri döndü", "Dönmedi"}


@dataclass(frozen=True)
class DemoOutcome:
    status: str
    resubscribed: bool | None
    logins: int | None
    note: str


def identity(row: dict[str, Any]) -> tuple[str, str, str, str]:
    return (
        row["subscriber_id"], str(row["snapshot_date"]),
        row["full_name"], row["subscription_plan"],
    )


@lru_cache(maxsize=1)
def load_demo_outcomes() -> tuple[dict, dict]:
    with (EXAMPLES / "demo_subscribers_small.csv").open(encoding="utf-8-sig", newline="") as f:
        small_subscribers = {r["subscriber_id"]: r for r in csv.DictReader(f)}
    small = {}
    records = json.loads((EXAMPLES / "demo_intervention_outcomes.json").read_text(encoding="utf-8-sig"))
    for r in records["records"]:
        if r["officer_decision"] != "Onaylandı":
            continue
        source = small_subscribers[r["subscriber_id"]]
        if (source["full_name"], source["subscription_plan"]) != (r["full_name"], r["subscription_plan"]):
            raise ValueError("Demo subscriber identity mismatch")
        small[(*identity(source), r["offer_type"])] = DemoOutcome(
            r["scenario_outcome"], r["resubscribed_in_followup"], r["followup_window_logins"],
            r["note"],
        )
    large = {}
    with (EXAMPLES / "demo_intervention_outcomes_1000.csv").open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            flag = r["resubscribed_in_followup"]
            large[identity(r)] = DemoOutcome(
                r["scenario_outcome"], {"": None, "true": True, "false": False}[flag],
                int(r["followup_window_logins"]) if r["followup_window_logins"] else None,
                "Önceden tanımlı sentetik senaryo; gerçek müşteri davranışı veya müdahale etkisi değildir.",
            )
    for outcome in (*small.values(), *large.values()):
        if outcome.status not in STATUSES:
            raise ValueError("Invalid demo outcome status")
        if outcome.status == PENDING and outcome.resubscribed is not None:
            raise ValueError("Pending demo outcome cannot have a resubscription result")
        if outcome.status == "Dönmedi" and outcome.resubscribed is True:
            raise ValueError("Inconsistent demo outcome")
    return small, large


def find_demo_outcome(row: dict[str, Any]) -> DemoOutcome | None:
    small, large = load_demo_outcomes()
    key = identity(row)
    return small.get((*key, row["offer_type"])) or large.get(key)
