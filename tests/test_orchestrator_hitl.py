import json
from pathlib import Path

from backend.app.core.config import Settings
from backend.app.core.schemas import NodeStatus, RunStatus, TaskNode, WorkflowDAG
from backend.app.runtime.llm_client import AgentLLMProtocol
from backend.app.runtime.orchestrator import DAGOrchestrator
from backend.app.storage.sqlite_store import SQLiteCheckpointStore
from backend.app.tools.builtins import build_default_tool_registry


class ScriptedLLM(AgentLLMProtocol):
    """Deterministic scripted LLM for testing parallel waves, tools, and HITL."""

    def __init__(self, responses: dict[str, list[str]]) -> None:
        self._responses = {k: list(v) for k, v in responses.items()}

    async def is_healthy(self) -> bool:
        return True

    async def chat(self, system_prompt: str, messages: list[dict[str, str]]) -> str:
        for role_key, queue in self._responses.items():
            if role_key in system_prompt and queue:
                return queue.pop(0)
        return json.dumps({"action": "final", "answer": "done"})


async def test_parallel_dag_hitl_pause_and_sqlite_resume(tmp_path: Path) -> None:
    db_path = str(tmp_path / "checkpoints.db")
    store = SQLiteCheckpointStore(db_path=db_path)
    registry = build_default_tool_registry()
    settings = Settings(env="test", db_path=db_path, max_concurrent_nodes=2)

    llm = ScriptedLLM(
        responses={
            "math_agent": [
                json.dumps(
                    {
                        "action": "tool",
                        "tool_name": "calculator",
                        "arguments": {"expression": "10 * 5"},
                    }
                ),
                json.dumps({"action": "final", "answer": "Computed 50"}),
            ],
            "runbook_agent": [
                json.dumps(
                    {
                        "action": "tool",
                        "tool_name": "knowledge_lookup",
                        "arguments": {"query": "latency"},
                    }
                ),
                json.dumps({"action": "final", "answer": "Check /metrics"}),
            ],
            "escalator": [
                json.dumps(
                    {
                        "action": "tool",
                        "tool_name": "create_incident_ticket",
                        "arguments": {
                            "title": "High p99 latency",
                            "severity": "SEV-1",
                            "summary": "Latency exceeded 1500ms",
                        },
                    }
                )
            ],
        }
    )

    dag = WorkflowDAG(
        nodes=[
            TaskNode(
                node_id="calc",
                role="math_agent",
                instruction="Compute metric",
                allowed_tools=["calculator"],
            ),
            TaskNode(
                node_id="lookup",
                role="runbook_agent",
                instruction="Lookup latency runbook",
                allowed_tools=["knowledge_lookup"],
            ),
            TaskNode(
                node_id="ticket",
                role="escalator",
                instruction="Open incident ticket",
                depends_on=["calc", "lookup"],
                allowed_tools=["create_incident_ticket"],
            ),
        ]
    )

    orch = DAGOrchestrator(llm=llm, registry=registry, store=store, settings=settings)
    paused = await orch.start_run(goal="Triage latency spike", dag=dag)

    assert paused.status == RunStatus.WAITING_APPROVAL
    assert paused.pending_approval is not None
    assert paused.pending_approval.tool_name == "create_incident_ticket"
    assert paused.node_states["calc"].status == NodeStatus.COMPLETED
    assert paused.node_states["lookup"].status == NodeStatus.COMPLETED

    # Simulate process restart: new orchestrator instance reading same SQLite DB
    store.close()
    reloaded_store = SQLiteCheckpointStore(db_path=db_path)
    orch_reloaded = DAGOrchestrator(
        llm=llm, registry=registry, store=reloaded_store, settings=settings
    )
    resumed = await orch_reloaded.approve_and_resume(paused.run_id)

    assert resumed.status == RunStatus.COMPLETED
    assert "Created ticket [SEV-1]" in (resumed.final_output or "")
    events = reloaded_store.get_events(paused.run_id)
    assert any(e.event_type == "approval_required" for e in events)
    assert any(e.event_type == "approval_granted" for e in events)
    reloaded_store.close()


async def test_max_steps_guardrail_prevents_infinite_loop(tmp_path: Path) -> None:
    store = SQLiteCheckpointStore(db_path=str(tmp_path / "loop.db"))
    registry = build_default_tool_registry()
    settings = Settings(env="test")
    infinite_llm = ScriptedLLM(
        responses={
            "looper": [
                json.dumps(
                    {
                        "action": "tool",
                        "tool_name": "calculator",
                        "arguments": {"expression": "1 + 1"},
                    }
                )
                for _ in range(5)
            ]
        }
    )
    dag = WorkflowDAG(
        nodes=[
            TaskNode(
                node_id="loop_node",
                role="looper",
                instruction="Loop forever",
                allowed_tools=["calculator"],
                max_steps=2,
            )
        ]
    )
    orch = DAGOrchestrator(llm=infinite_llm, registry=registry, store=store, settings=settings)
    failed = await orch.start_run(goal="Test loop guard", dag=dag)
    assert failed.status == RunStatus.FAILED
    assert "Exceeded max_steps" in (failed.node_states["loop_node"].error or "")
    store.close()
