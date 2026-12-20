from app.repositories.analysis_jobs import InMemoryAnalysisJobStore
from tests.contract_schema import contract, schema_errors


def test_latest_analysis_empty_and_numeric_order() -> None:
    store = InMemoryAnalysisJobStore()
    schema = contract()["paths"]["/api/analyses/latest"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert store.get_latest() is None
    assert not schema_errors(schema, {"analysis_id": None})
    for _ in range(12):
        job = store.create([])
    assert store.get_latest().analysis_id == job.analysis_id == "12"
    assert not schema_errors(schema, {"analysis_id": job.analysis_id})
    assert schema_errors(schema, {})
    assert schema_errors(schema, {"analysis_id": 12})
