import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field

from backend.app.core.schemas import RunState, TaskNode, TraceEvent, WorkflowDAG
from backend.app.runtime.llm_client import AgentLLMProtocol
from backend.app.runtime.orchestrator import (
    DAGOrchestrator,
    InvalidRunStateError,
    RunNotFoundError,
)
from backend.app.storage.sqlite_store import SQLiteCheckpointStore
from backend.app.tools.registry import ToolMetadata, ToolRegistry

router = APIRouter()


class StartRunRequest(BaseModel):
    goal: str = Field(..., min_length=1)
    dag: WorkflowDAG | None = None


def build_default_incident_dag(goal: str) -> WorkflowDAG:
    """Default 3-node parallel-fanout + HITL-escalation DAG when none is supplied."""
    return WorkflowDAG(
        nodes=[
            TaskNode(
                node_id="triage_runbook",
                role="runbook_researcher",
                instruction=f"Look up operational guidance for: {goal}",
                allowed_tools=["knowledge_lookup"],
            ),
            TaskNode(
                node_id="impact_calc",
                role="slo_calculator",
                instruction=f"Calculate any numeric SLA/impact metrics relevant to: {goal}",
                allowed_tools=["calculator"],
            ),
            TaskNode(
                node_id="escalate_ticket",
                role="incident_commander",
                instruction=(
                    "Synthesize upstream findings and open an incident ticket if needed "
                    f"for: {goal}"
                ),
                depends_on=["triage_runbook", "impact_calc"],
                allowed_tools=["create_incident_ticket"],
            ),
        ]
    )


def get_orchestrator(request: Request) -> DAGOrchestrator:
    return request.app.state.orchestrator  # type: ignore[no-any-return]


def get_store(request: Request) -> SQLiteCheckpointStore:
    return request.app.state.store  # type: ignore[no-any-return]


def get_registry(request: Request) -> ToolRegistry:
    return request.app.state.registry  # type: ignore[no-any-return]


def get_llm(request: Request) -> AgentLLMProtocol:
    return request.app.state.llm  # type: ignore[no-any-return]


@router.get("/healthz", tags=["ops"])
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz", tags=["ops"])
async def readyz(llm: Annotated[AgentLLMProtocol, Depends(get_llm)]) -> Response:
    llm_ok = await llm.is_healthy()
    return Response(
        content=json.dumps({"status": "ready" if llm_ok else "degraded", "llm": llm_ok}),
        media_type="application/json",
        status_code=200 if llm_ok else 503,
    )


@router.get("/metrics", tags=["ops"])
async def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@router.get("/api/v1/tools", response_model=list[ToolMetadata], tags=["tools"])
async def list_tools(
    registry: Annotated[ToolRegistry, Depends(get_registry)],
) -> list[ToolMetadata]:
    return registry.list_metadata()


@router.post("/api/v1/runs", response_model=RunState, tags=["runs"])
async def start_run(
    payload: StartRunRequest,
    orch: Annotated[DAGOrchestrator, Depends(get_orchestrator)],
) -> RunState:
    dag = payload.dag or build_default_incident_dag(payload.goal)
    return await orch.start_run(goal=payload.goal, dag=dag)


@router.get("/api/v1/runs", response_model=list[RunState], tags=["runs"])
async def list_runs(
    store: Annotated[SQLiteCheckpointStore, Depends(get_store)],
    limit: int = Query(default=25, ge=1, le=100),
) -> list[RunState]:
    return store.list_runs(limit=limit)


@router.get("/api/v1/runs/{run_id}", response_model=RunState, tags=["runs"])
async def get_run(
    run_id: str,
    store: Annotated[SQLiteCheckpointStore, Depends(get_store)],
) -> RunState:
    state = store.get_run(run_id)
    if state is None:
        raise HTTPException(status_code=404, detail=f"Unknown run_id: {run_id}")
    return state


@router.post("/api/v1/runs/{run_id}/approve", response_model=RunState, tags=["runs"])
async def approve_run(
    run_id: str,
    orch: Annotated[DAGOrchestrator, Depends(get_orchestrator)],
) -> RunState:
    try:
        return await orch.approve_and_resume(run_id)
    except RunNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidRunStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/api/v1/runs/{run_id}/reject", response_model=RunState, tags=["runs"])
async def reject_run(
    run_id: str,
    orch: Annotated[DAGOrchestrator, Depends(get_orchestrator)],
) -> RunState:
    try:
        return orch.reject_run(run_id)
    except RunNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidRunStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/api/v1/runs/{run_id}/events", response_model=None, tags=["runs"])
async def get_run_events(
    run_id: str,
    store: Annotated[SQLiteCheckpointStore, Depends(get_store)],
    orch: Annotated[DAGOrchestrator, Depends(get_orchestrator)],
    stream: bool = Query(default=False),
) -> list[TraceEvent] | StreamingResponse:
    if store.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail=f"Unknown run_id: {run_id}")

    if not stream:
        return store.get_events(run_id)

    async def sse_events() -> AsyncIterator[str]:
        q = orch.subscribe(run_id)
        try:
            for existing in store.get_events(run_id):
                yield f"event: {existing.event_type}\ndata: {existing.model_dump_json()}\n\n"
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield f"event: {ev.event_type}\ndata: {ev.model_dump_json()}\n\n"
                    if ev.event_type in {"run_completed", "run_failed", "run_rejected"}:
                        break
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            orch.unsubscribe(run_id, q)

    return StreamingResponse(sse_events(), media_type="text/event-stream")
