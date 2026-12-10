# NexusAgents

A **DAG + State-Machine Agent Orchestration System** with parallel fan-out/fan-in execution, a typed tool registry with Human-in-the-Loop (HITL) approval gates, durable SQLite checkpointing, live SSE trace streaming, and a React + TypeScript console.

---

## Architecture

```
POST /api/v1/runs (Goal / WorkflowDAG)
  │
  ▼
WorkflowDAG (Kahn's Cycle Detection + Parallel Topological Waves)
  │
  ▼
DAGOrchestrator (asyncio.Semaphore Bounded Parallelism)
  ├── Wave 1 (Parallel): [runbook_researcher]  [slo_calculator]
  │
  └── Wave 2 (Fan-In):   [incident_commander] ──► ToolRegistry (Allowlist + Pydantic + Timeout)
                                                    ├── AUTO: execute immediately
                                                    └── HITL: checkpoint WAITING_APPROVAL ──► POST /approve
```

### Core Capabilities
- **Deterministic DAG Scheduling**: Validates acyclicity via Kahn's algorithm and executes independent nodes concurrently within bounded-semaphore waves.
- **Typed Tool Registry & Security**: Enforces per-node `allowed_tools`, Pydantic JSON-Schema input validation, AST-safe arithmetic (`calculator`), `asyncio.wait_for` timeouts, and `requires_approval` HITL gates.
- **Durable SQLite Checkpointing**: Persists `RunState` and `TraceEvent`s in SQLite WAL mode so paused HITL runs survive process restarts and resume from the exact checkpoint.
- **Loop & Budget Guardrails**: Caps each node at `max_steps` to prevent runaway LLM tool loops.
- **Observability**: Exposes `nexus_runs_total`, `nexus_node_duration_seconds`, and `nexus_tool_calls_total` at `/metrics`, plus `/api/v1/runs/{run_id}/events?stream=true` SSE tracing.

---

## Quickstart

```bash
# 1. Install backend dependencies
uv sync

# 2. Start the orchestrator API (:8090)
make dev-api

# 3. Start the React console (:5173)
cd frontend && npm install && npm run dev
```

### Run Tests, Linting & Type-Checking

```bash
make lint        # ruff check .
make typecheck   # mypy --strict backend
make test        # pytest with coverage
```

### Docker Compose

```bash
docker compose up --build -d
```
