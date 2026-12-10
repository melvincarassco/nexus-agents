import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.api.main import create_app
from backend.app.core.config import Settings
from backend.app.storage.sqlite_store import SQLiteCheckpointStore
from tests.test_orchestrator_hitl import ScriptedLLM


def test_api_runs_hitl_approve_and_reject(tmp_path: Path) -> None:
    store = SQLiteCheckpointStore(db_path=str(tmp_path / "api_test.db"))
    llm = ScriptedLLM(
        responses={
            "runbook_researcher": [json.dumps({"action": "final", "answer": "Latency runbook"})],
            "slo_calculator": [json.dumps({"action": "final", "answer": "SLO=99.9%"})],
            "incident_commander": [
                json.dumps(
                    {
                        "action": "tool",
                        "tool_name": "create_incident_ticket",
                        "arguments": {
                            "title": "Latency spike",
                            "severity": "SEV-1",
                            "summary": "p99 > 1500ms",
                        },
                    }
                ),
                json.dumps(
                    {
                        "action": "tool",
                        "tool_name": "create_incident_ticket",
                        "arguments": {
                            "title": "Second run",
                            "severity": "SEV-2",
                            "summary": "Minor spike",
                        },
                    }
                ),
            ],
        }
    )
    app = create_app(settings=Settings(env="test"), llm=llm, store=store)
    client = TestClient(app)

    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 200
    assert client.get("/metrics").status_code == 200
    assert len(client.get("/api/v1/tools").json()) == 3

    # Start run -> pauses at HITL gate
    r1 = client.post("/api/v1/runs", json={"goal": "Investigate p99 latency"})
    assert r1.status_code == 200
    run_id = r1.json()["run_id"]
    assert r1.json()["status"] == "waiting_approval"

    # Approve -> completes
    approved = client.post(f"/api/v1/runs/{run_id}/approve")
    assert approved.status_code == 200
    assert approved.json()["status"] == "completed"
    assert len(client.get(f"/api/v1/runs/{run_id}/events").json()) >= 4

    # Start second run -> reject
    r2 = client.post("/api/v1/runs", json={"goal": "Minor spike"})
    run_id_2 = r2.json()["run_id"]
    rejected = client.post(f"/api/v1/runs/{run_id_2}/reject")
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    store.close()
