import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError

from backend.app.core.metrics import TOOL_CALLS_TOTAL


class ToolError(Exception):
    """Base error for tool execution failures."""


class ToolNotFoundError(ToolError):
    pass


class ToolAuthorizationError(ToolError):
    """Raised when an agent attempts to call a tool outside its node allowlist."""


class ToolValidationError(ToolError):
    """Raised when tool arguments fail Pydantic JSON-schema validation."""


class ApprovalRequiredError(ToolError):
    """Raised when a mutating/high-risk tool requires Human-in-the-Loop approval."""

    def __init__(self, tool_name: str, arguments: dict[str, object]) -> None:
        super().__init__(f"Tool '{tool_name}' requires human approval before execution.")
        self.tool_name = tool_name
        self.arguments = arguments


@dataclass(frozen=True)
class ToolSpec:
    """Typed tool contract registered in ToolRegistry."""

    name: str
    description: str
    input_model: type[BaseModel]
    handler: Callable[[BaseModel], Awaitable[str]]
    requires_approval: bool = False
    timeout_seconds: float = 10.0
    max_retries: int = 1


class ToolMetadata(BaseModel):
    name: str
    description: str
    requires_approval: bool
    input_schema: dict[str, object]


class ToolRegistry:
    """Central registry enforcing allowlists, schema validation, timeouts, and HITL gates."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec:
        spec = self._tools.get(name)
        if spec is None:
            raise ToolNotFoundError(f"Unknown tool: {name}")
        return spec

    def list_metadata(self, allowed_tools: list[str] | None = None) -> list[ToolMetadata]:
        names = (
            [n for n in allowed_tools if n in self._tools]
            if allowed_tools is not None
            else sorted(self._tools.keys())
        )
        return [
            ToolMetadata(
                name=self._tools[n].name,
                description=self._tools[n].description,
                requires_approval=self._tools[n].requires_approval,
                input_schema=self._tools[n].input_model.model_json_schema(),
            )
            for n in names
        ]

    async def execute(
        self,
        tool_name: str,
        arguments: dict[str, object],
        allowed_tools: list[str] | None = None,
        pre_approved: bool = False,
    ) -> tuple[str, float]:
        """Validate, authorize, and execute a tool with timeout & retry protection."""
        if allowed_tools is not None and tool_name not in allowed_tools:
            TOOL_CALLS_TOTAL.labels(tool_name=tool_name, status="unauthorized").inc()
            raise ToolAuthorizationError(
                f"Tool '{tool_name}' is not in node allowlist {allowed_tools}."
            )

        spec = self.get(tool_name)

        try:
            parsed_input = spec.input_model.model_validate(arguments)
        except ValidationError as exc:
            TOOL_CALLS_TOTAL.labels(tool_name=tool_name, status="validation_error").inc()
            raise ToolValidationError(f"Invalid arguments for '{tool_name}': {exc}") from exc

        if spec.requires_approval and not pre_approved:
            TOOL_CALLS_TOTAL.labels(tool_name=tool_name, status="awaiting_approval").inc()
            raise ApprovalRequiredError(
                tool_name=tool_name, arguments=parsed_input.model_dump()
            )

        t0 = time.perf_counter()
        last_exc: Exception | None = None
        for _attempt in range(1 + spec.max_retries):
            try:
                output = await asyncio.wait_for(
                    spec.handler(parsed_input), timeout=spec.timeout_seconds
                )
                duration_ms = round((time.perf_counter() - t0) * 1000, 2)
                TOOL_CALLS_TOTAL.labels(tool_name=tool_name, status="ok").inc()
                return output, duration_ms
            except TimeoutError as exc:
                last_exc = ToolError(
                    f"Tool '{tool_name}' timed out after {spec.timeout_seconds}s"
                )
                last_exc.__cause__ = exc
            except Exception as exc:
                last_exc = exc

        TOOL_CALLS_TOTAL.labels(tool_name=tool_name, status="failed").inc()
        raise ToolError(f"Tool '{tool_name}' failed: {last_exc}") from last_exc
