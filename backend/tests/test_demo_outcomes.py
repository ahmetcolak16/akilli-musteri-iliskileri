import csv
from collections import Counter

from app.services.demo_outcomes import EXAMPLES, find_demo_outcome, identity, load_demo_outcomes


def test_large_demo_is_complete_fixed_and_independent():
    small, large = load_demo_outcomes()
    with (EXAMPLES / "subscribers_1000.csv").open(encoding="utf-8-sig", newline="") as f:
        source = list(csv.DictReader(f))
    assert len(large) == len(source) == 1000
    assert set(large) == {identity(r) for r in source}
    assert Counter(x.status for x in large.values()) == {
        "Geri döndü": 334, "Dönmedi": 333, "Sonuç bekliyor": 333,
    }
    assert len(small) == 5
    for row in source:
        outcome = find_demo_outcome({**row, "offer_type": "Any approved offer"})
        assert outcome == large[identity(row)]
        assert outcome == find_demo_outcome({**row, "offer_type": "Another offer"})
        assert find_demo_outcome({**row, "full_name": "Different", "offer_type": "Any offer"}) is None


def test_small_demo_requires_exact_identity_and_offer():
    with (EXAMPLES / "demo_subscribers_small.csv").open(encoding="utf-8-sig", newline="") as f:
        source = {r["subscriber_id"]: r for r in csv.DictReader(f)}
    row = source["DEMO-012"]
    outcome = find_demo_outcome({**row, "offer_type": "Özel Tutundurma İndirimi (%20 - 1 Ay)"})
    assert (outcome.status, outcome.resubscribed, outcome.logins) == ("Geri döndü", True, 2)
    assert find_demo_outcome({**row, "offer_type": "Wrong offer"}) is None
    assert find_demo_outcome({**row, "snapshot_date": "2099-01-01", "offer_type": "Özel Tutundurma İndirimi (%20 - 1 Ay)"}) is None
    assert find_demo_outcome({**source["DEMO-004"], "offer_type": "Any offer"}) is None
