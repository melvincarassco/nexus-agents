import asyncio
import time
import uuid
from collections import defaultdict
from datetime import UTC, datetime

from backend.app.core.config import Settings
from backend.app.core.logging import get_logger, node_id_ctx, run_id_ctx
from backend.app.core.metrics import NODE_DURATION_SECONDS, RUNS_TOTAL
from backend.app.core.schemas import (
    ApprovalRequest,
    NodeState,
    NodeStatus,
    RunState,
    RunStatus,
    TaskNode,
    TraceEvent,
    WorkflowDAG,
)
from backend.app.runtime.agent_runner import AgentRunner
from backend.app.runtime.llm_client import AgentLLMProtocol
from backend.app.storage.sqlite_store import SQLiteCheckpointStore
from backend.app.tools.registry import ToolError, ToolRegistry

logger = get_logger(__name__)


class RunNotFoundError(KeyError):
    pass


class InvalidRunStateError(ValueError):
    pass


class DAGOrchestrator:
    """Executes WorkflowDAGs in parallel topological waves with HITL & SQLite checkpoints."""

    def __init__(
        self,
        llm: AgentLLMProtocol,
        registry: ToolRegistry,
        store: SQLiteCheckpointStore,
        settings: Settings,
    ) -> None:
        self._llm = llm
        self._registry = registry
        self._store = store
        self._settings = settings
        self._runner = AgentRunner(llm=llm, registry=registry)
        self._subscribers: dict[str, list[asyncio.Queue[TraceEvent]]] = defaultdict(list)

    def subscribe(self, run_id: str) -> asyncio.Queue[TraceEvent]:
        q: asyncio.Queue[TraceEvent] = asyncio.Queue()
        self._subscribers[run_id].append(q)
        return q

    def unsubscribe(self, run_id: str, q: asyncio.Queue[TraceEvent]) -> None:
        subs = self._subscribers.get(run_id, [])
        if q in subs:
            subs.remove(q)

    def _emit(
        self,
        run_id: str,
        event_type: str,
        message: str,
        node_id: str | None = None,
        payload: dict[str, object] | None = None,
    ) -> None:
        ev = TraceEvent(
            event_type=event_type,
            run_id=run_id,
            node_id=node_id,
            message=message,
            payload=payload or {},
        )
        self._store.append_event(ev)
        for q in list(self._subscribers.get(run_id, [])):
            q.put_nowait(ev)

    def _save(self, state: RunState) -> None:
        state.updated_at = datetime.now(UTC).isoformat()
        self._store.save_run(state)

    async def start_run(self, goal: str, dag: WorkflowDAG) -> RunState:
        run_id = f"run-{uuid.uuid4().hex[:12]}"
        node_states = {
            n.node_id: NodeState(node_id=n.node_id, role=n.role) for n in dag.nodes
        }
        state = RunState(
            run_id=run_id,
            goal=goal,
            status=RunStatus.RUNNING,
            dag=dag,
            node_states=node_states,
        )
        self._save(state)
        self._emit(run_id, "run_started", f"Started run for goal: {goal}")
        return await self._execute_remaining(state)

    async def _execute_remaining(self, state: RunState) -> RunState:
        run_id_ctx.set(state.run_id)
        sem = asyncio.Semaphore(self._settings.max_concurrent_nodes)
        waves = state.dag.topological_waves()

        for wave in waves:
            pending_nodes = [
                n
                for n in wave
                if state.node_states[n.node_id].status == NodeStatus.PENDING
            ]
            if not pending_nodes:
                continue

            await asyncio.gather(
                *(self._run_single_node(state, node, sem) for node in pending_nodes)
            )
            self._save(state)

            if state.status == RunStatus.WAITING_APPROVAL:
                RUNS_TOTAL.labels(status=RunStatus.WAITING_APPROVAL.value).inc()
                return state

            failed = [
                ns
                for ns in state.node_states.values()
                if ns.status == NodeStatus.FAILED
            ]
            if failed:
                state.status = RunStatus.FAILED
                self._save(state)
                RUNS_TOTAL.labels(status=RunStatus.FAILED.value).inc()
                self._emit(state.run_id, "run_failed", f"Node '{failed[0].node_id}' failed.")
                return state

        # All waves finished
        terminal_nodes = waves[-1]
        state.final_output = "\n\n".join(
            state.node_states[n.node_id].output or "" for n in terminal_nodes
        ).strip()
        state.status = RunStatus.COMPLETED
        self._save(state)
        RUNS_TOTAL.labels(status=RunStatus.COMPLETED.value).inc()
        self._emit(state.run_id, "run_completed", "Workflow completed successfully.")
        return state

    async def _run_single_node(
        self,
        state: RunState,
        node: TaskNode,
        sem: asyncio.Semaphore,
    ) -> None:
        async with sem:
            node_id_ctx.set(node.node_id)
            ns = state.node_states[node.node_id]
            ns.status = NodeStatus.RUNNING
            self._emit(
                state.run_id,
                "node_started",
                f"Running node '{node.node_id}' ({node.role})",
                node_id=node.node_id,
            )

            upstream_outputs = {
                dep: state.node_states[dep].output or ""
                for dep in node.depends_on
            }

            t0 = time.perf_counter()
            res = await self._runner.run_node(node=node, upstream_outputs=upstream_outputs)
            dur_sec = time.perf_counter() - t0
            ns.latency_ms = round(dur_sec * 1000, 2)
            ns.steps_used = res.steps_used
            ns.tool_calls = res.tool_calls or []

            if res.status == "waiting_approval" and res.pending_tool_name is not None:
                ns.status = NodeStatus.WAITING_APPROVAL
                approval = ApprovalRequest(
                    approval_id=f"apr-{uuid.uuid4().hex[:10]}",
                    run_id=state.run_id,
                    node_id=node.node_id,
                    tool_name=res.pending_tool_name,
                    arguments=res.pending_tool_args or {},
                )
                state.pending_approval = approval
                state.status = RunStatus.WAITING_APPROVAL
                self._emit(
                    state.run_id,
                    "approval_required",
                    f"Approval required for tool '{approval.tool_name}' on node '{node.node_id}'",
                    node_id=node.node_id,
                    payload=approval.model_dump(),
                )
                return

            if res.status == "failed":
                ns.status = NodeStatus.FAILED
                ns.error = res.error
                NODE_DURATION_SECONDS.labels(role=node.role, status="failed").observe(dur_sec)
                self._emit(
                    state.run_id,
                    "node_failed",
                    res.error or "Node failed",
                    node_id=node.node_id,
                )
                return

            ns.status = NodeStatus.COMPLETED
            ns.output = res.output
            NODE_DURATION_SECONDS.labels(role=node.role, status="completed").observe(dur_sec)
            self._emit(
                state.run_id,
                "node_completed",
                f"Completed node '{node.node_id}'",
                node_id=node.node_id,
            )

    async def approve_and_resume(self, run_id: str) -> RunState:
        state = self._store.get_run(run_id)
        if state is None:
            raise RunNotFoundError(f"Unknown run_id: {run_id}")
        if state.status != RunStatus.WAITING_APPROVAL or state.pending_approval is None:
            raise InvalidRunStateError(f"Run '{run_id}' is not awaiting approval.")

        approval = state.pending_approval
        node_spec = next(n for n in state.dag.nodes if n.node_id == approval.node_id)
        ns = state.node_states[approval.node_id]

        try:
            output, dur_ms = await self._registry.execute(
                tool_name=approval.tool_name,
                arguments=approval.arguments,
                allowed_tools=node_spec.allowed_tools,
                pre_approved=True,
            )
            if ns.tool_calls:
                ns.tool_calls[-1].output = output
                ns.tool_calls[-1].duration_ms = dur_ms
                ns.tool_calls[-1].approved = True
            ns.status = NodeStatus.COMPLETED
            ns.output = output
            approval.status = "approved"
            state.pending_approval = None
            state.status = RunStatus.RUNNING
            self._save(state)
            self._emit(
                run_id,
                "approval_granted",
                f"Approved tool '{approval.tool_name}' on node '{approval.node_id}'",
                node_id=approval.node_id,
            )
            return await self._execute_remaining(state)
        except ToolError as exc:
            ns.status = NodeStatus.FAILED
            ns.error = str(exc)
            state.status = RunStatus.FAILED
            state.pending_approval = None
            self._save(state)
            return state

    def reject_run(self, run_id: str) -> RunState:
        state = self._store.get_run(run_id)
        if state is None:
            raise RunNotFoundError(f"Unknown run_id: {run_id}")
        if state.status != RunStatus.WAITING_APPROVAL or state.pending_approval is None:
            raise InvalidRunStateError(f"Run '{run_id}' is not awaiting approval.")

        approval = state.pending_approval
        approval.status = "rejected"
        state.node_states[approval.node_id].status = NodeStatus.SKIPPED
        state.pending_approval = None
        state.status = RunStatus.REJECTED
        self._save(state)
        RUNS_TOTAL.labels(status=RunStatus.REJECTED.value).inc()
        self._emit(
            run_id,
            "run_rejected",
            f"Human rejected tool '{approval.tool_name}' on node '{approval.node_id}'",
            node_id=approval.node_id,
        )
        return state
