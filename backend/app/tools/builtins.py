import ast
import operator
from collections.abc import Callable

from pydantic import BaseModel, Field

from backend.app.tools.registry import ToolRegistry, ToolSpec

_BIN_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
}

_UNARY_OPS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def safe_eval_math(expression: str) -> float:
    """Safely evaluate arithmetic expressions using AST traversal (no eval())."""
    tree = ast.parse(expression.strip(), mode="eval")

    def _eval_node(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval_node(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            return _BIN_OPS[type(node.op)](_eval_node(node.left), _eval_node(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return _UNARY_OPS[type(node.op)](_eval_node(node.operand))
        raise ValueError(f"Disallowed expression node: {type(node).__name__}")

    return _eval_node(tree)


class CalculatorInput(BaseModel):
    expression: str = Field(..., description="Arithmetic expression such as '(120 * 0.15) + 4'")


class KnowledgeLookupInput(BaseModel):
    query: str = Field(..., description="Topic or keyword to search in local runbooks")


class CreateTicketInput(BaseModel):
    title: str = Field(..., min_length=3, description="Short incident ticket title")
    severity: str = Field(default="SEV-2", description="Severity level (SEV-1, SEV-2, SEV-3)")
    summary: str = Field(..., min_length=5, description="Root-cause or triage summary")


_RUNBOOK_SNIPPETS: dict[str, str] = {
    "latency": "If p99 latency > 1500ms, inspect /metrics and reduce batch size or enable cache.",
    "qdrant": "Qdrant pre-filtering enforces tenant_id and acl_groups before HNSW vector scoring.",
    "circuit": "Circuit breakers trip OPEN after 3 consecutive 5xx/timeout errors for 30s.",
    "oncall": "SEV-1 incidents page #platform-oncall if unresolved after 15 minutes.",
}


async def _handle_calculator(data: BaseModel) -> str:
    parsed = CalculatorInput.model_validate(data)
    result = safe_eval_math(parsed.expression)
    return f"{parsed.expression} = {result:g}"


async def _handle_knowledge_lookup(data: BaseModel) -> str:
    parsed = KnowledgeLookupInput.model_validate(data)
    q = parsed.query.lower()
    matches = [f"[{k}] {v}" for k, v in _RUNBOOK_SNIPPETS.items() if k in q]
    if not matches:
        return "No matching runbook entries found."
    return "\n".join(matches)


async def _handle_create_ticket(data: BaseModel) -> str:
    parsed = CreateTicketInput.model_validate(data)
    return f"Created ticket [{parsed.severity}] '{parsed.title}': {parsed.summary}"


def build_default_tool_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="calculator",
            description="Evaluate arithmetic expressions safely.",
            input_model=CalculatorInput,
            handler=_handle_calculator,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="knowledge_lookup",
            description="Search internal operations runbooks by keyword.",
            input_model=KnowledgeLookupInput,
            handler=_handle_knowledge_lookup,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="create_incident_ticket",
            description="Create an external incident ticket (requires human approval).",
            input_model=CreateTicketInput,
            handler=_handle_create_ticket,
            requires_approval=True,
        )
    )
    return registry
