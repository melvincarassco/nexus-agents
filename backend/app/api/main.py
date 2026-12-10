from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api.routes import router as api_router
from backend.app.core.config import Settings, get_settings
from backend.app.core.logging import configure_logging
from backend.app.runtime.llm_client import AgentLLMProtocol, UnifiedLLMClient
from backend.app.runtime.orchestrator import DAGOrchestrator
from backend.app.storage.sqlite_store import SQLiteCheckpointStore
from backend.app.tools.builtins import build_default_tool_registry
from backend.app.tools.registry import ToolRegistry


def create_app(
    settings: Settings | None = None,
    llm: AgentLLMProtocol | None = None,
    registry: ToolRegistry | None = None,
    store: SQLiteCheckpointStore | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    configure_logging(log_level=cfg.log_level, json_logs=cfg.env == "prod")

    def _init_state(target_app: FastAPI) -> None:
        resolved_llm = llm or UnifiedLLMClient(
            provider=cfg.llm_provider,
            base_url=cfg.llm_base_url,
            model=cfg.llm_model,
            api_key=cfg.llm_api_key,
            timeout_seconds=cfg.llm_timeout_seconds,
        )
        resolved_registry = registry or build_default_tool_registry()
        resolved_store = store or SQLiteCheckpointStore(db_path=cfg.db_path)
        target_app.state.llm = resolved_llm
        target_app.state.registry = resolved_registry
        target_app.state.store = resolved_store
        target_app.state.orchestrator = DAGOrchestrator(
            llm=resolved_llm,
            registry=resolved_registry,
            store=resolved_store,
            settings=cfg,
        )

    @asynccontextmanager
    async def lifespan(target_app: FastAPI) -> AsyncIterator[None]:
        if not hasattr(target_app.state, "orchestrator"):
            _init_state(target_app)
        yield

    app = FastAPI(
        title="NexusAgents",
        version="0.1.0",
        description="DAG + State-Machine Agent Orchestration System with HITL & Checkpoints.",
        lifespan=lifespan,
    )
    if store is not None:
        _init_state(app)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router)
    return app


app = create_app()


def run() -> None:
    uvicorn.run("backend.app.api.main:app", host="0.0.0.0", port=8090, reload=False)
