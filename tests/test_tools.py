import asyncio

import pytest
from pydantic import BaseModel

from backend.app.tools.builtins import build_default_tool_registry
from backend.app.tools.registry import (
    ApprovalRequiredError,
    ToolAuthorizationError,
    ToolError,
    ToolSpec,
    ToolValidationError,
)


async def test_calculator_safe_ast_and_blocks_code_injection() -> None:
    registry = build_default_tool_registry()
    out, _ = await registry.execute("calculator", {"expression": "(10 + 5) * 2"})
    assert "30" in out

    with pytest.raises(ToolError):
        await registry.execute("calculator", {"expression": "__import__('os').system('ls')"})


async def test_allowlist_and_hitl_approval_gate() -> None:
    registry = build_default_tool_registry()

    # Unauthorized tool blocked
    with pytest.raises(ToolAuthorizationError):
        await registry.execute(
            "create_incident_ticket",
            {"title": "DB down", "summary": "Timeout on primary"},
            allowed_tools=["calculator"],
        )

    # Authorized but requires HITL approval
    with pytest.raises(ApprovalRequiredError) as exc_info:
        await registry.execute(
            "create_incident_ticket",
            {"title": "DB down", "summary": "Timeout on primary"},
            allowed_tools=["create_incident_ticket"],
            pre_approved=False,
        )
    assert exc_info.value.tool_name == "create_incident_ticket"

    # With pre_approved=True, executes cleanly
    out, _ = await registry.execute(
        "create_incident_ticket",
        {"title": "DB down", "summary": "Timeout on primary"},
        allowed_tools=["create_incident_ticket"],
        pre_approved=True,
    )
    assert "Created ticket" in out


async def test_tool_timeout_and_validation() -> None:
    registry = build_default_tool_registry()

    class SlowInput(BaseModel):
        ms: int

    async def slow_handler(_: BaseModel) -> str:
        await asyncio.sleep(0.2)
        return "done"

    registry.register(
        ToolSpec(
            name="slow_tool",
            description="Sleeps",
            input_model=SlowInput,
            handler=slow_handler,
            timeout_seconds=0.02,
            max_retries=0,
        )
    )

    with pytest.raises(ToolValidationError):
        await registry.execute("slow_tool", {"wrong_field": 1})

    with pytest.raises(ToolError, match="timed out"):
        await registry.execute("slow_tool", {"ms": 200})
