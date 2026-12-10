from collections import deque
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator


class RunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    REJECTED = "rejected"


class NodeStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class TaskNode(BaseModel):
    """Single unit of agent work inside a WorkflowDAG."""

    node_id: str = Field(..., min_length=1)
    role: str = Field(..., min_length=1)
    instruction: str = Field(..., min_length=1)
    depends_on: list[str] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    max_steps: int = Field(default=5, ge=1, le=20)


class WorkflowDAG(BaseModel):
    """Validated acyclic task graph supporting parallel topological waves."""

    nodes: list[TaskNode] = Field(..., min_length=1)

    @model_validator(mode="after")
    def validate_acyclic_and_refs(self) -> "WorkflowDAG":
        node_map = {n.node_id: n for n in self.nodes}
        if len(node_map) != len(self.nodes):
            raise ValueError("Duplicate node_id detected in WorkflowDAG.")

        for node in self.nodes:
            for dep in node.depends_on:
                if dep not in node_map:
                    raise ValueError(f"Node '{node.node_id}' depends on unknown node '{dep}'.")
                if dep == node.node_id:
                    raise ValueError(f"Node '{node.node_id}' cannot depend on itself.")

        # Validate acyclicity via Kahn's algorithm
        self.topological_waves()
        return self

    def topological_waves(self) -> list[list[TaskNode]]:
        """Group nodes into parallel execution waves; raises ValueError on cycles."""
        node_map = {n.node_id: n for n in self.nodes}
        in_degree: dict[str, int] = {n.node_id: len(n.depends_on) for n in self.nodes}
        children: dict[str, list[str]] = {n.node_id: [] for n in self.nodes}
        for n in self.nodes:
            for dep in n.depends_on:
                children[dep].append(n.node_id)

        queue: deque[str] = deque(nid for nid, deg in in_degree.items() if deg == 0)
        waves: list[list[TaskNode]] = []
        visited = 0

        while queue:
            wave_ids = list(queue)
            queue.clear()
            waves.append([node_map[nid] for nid in wave_ids])
            visited += len(wave_ids)
            for nid in wave_ids:
                for child_id in children[nid]:
                    in_degree[child_id] -= 1
                    if in_degree[child_id] == 0:
                        queue.append(child_id)

        if visited != len(self.nodes):
            raise ValueError("Cycle detected in WorkflowDAG.")
        return waves


class ToolCallRecord(BaseModel):
    tool_name: str
    arguments: dict[str, object]
    output: str | None = None
    error: str | None = None
    duration_ms: float = 0.0
    approved: bool = True


class ApprovalRequest(BaseModel):
    approval_id: str
    run_id: str
    node_id: str
    tool_name: str
    arguments: dict[str, object]
    status: str = "pending"  # pending | approved | rejected
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class NodeState(BaseModel):
    node_id: str
    role: str
    status: NodeStatus = NodeStatus.PENDING
    output: str | None = None
    error: str | None = None
    steps_used: int = 0
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)
    latency_ms: float = 0.0


class TraceEvent(BaseModel):
    event_type: str
    run_id: str
    node_id: str | None = None
    message: str
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    payload: dict[str, object] = Field(default_factory=dict)


class RunState(BaseModel):
    run_id: str
    goal: str
    status: RunStatus = RunStatus.PENDING
    dag: WorkflowDAG
    node_states: dict[str, NodeState] = Field(default_factory=dict)
    pending_approval: ApprovalRequest | None = None
    final_output: str | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
