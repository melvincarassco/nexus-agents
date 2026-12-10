import json
from dataclasses import dataclass

from backend.app.core.schemas import TaskNode, ToolCallRecord
from backend.app.runtime.llm_client import AgentLLMProtocol
from backend.app.tools.registry import ApprovalRequiredError, ToolError, ToolRegistry


@dataclass
class AgentExecutionResult:
    status: str  # "completed" | "waiting_approval" | "failed"
    output: str | None = None
    error: str | None = None
    steps_used: int = 0
    tool_calls: list[ToolCallRecord] | None = None
    pending_tool_name: str | None = None
    pending_tool_args: dict[str, object] | None = None


def _build_system_prompt(node: TaskNode, registry: ToolRegistry) -> str:
    tools_meta = registry.list_metadata(allowed_tools=node.allowed_tools)
    tools_json = json.dumps([t.model_dump() for t in tools_meta], indent=2)
    return (
        f"You are an autonomous agent acting as '{node.role}'.\n"
        f"Available tools (JSON Schema):\n{tools_json}\n\n"
        "Respond strictly with JSON in one of two formats:\n"
        '1) Call a tool: {"action": "tool", "tool_name": "<name>", "arguments": {...}}\n'
        '2) Final answer: {"action": "final", "answer": "<your concise result>"}'
    )


def _parse_action(raw: str) -> dict[str, object]:
    stripped = raw.strip()
    if stripped.startswith("```"):
        lines = [ln for ln in stripped.splitlines() if not ln.strip().startswith("```")]
        stripped = "\n".join(lines).strip()
    try:
        parsed = json.loads(stripped)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    return {"action": "final", "answer": raw}


class AgentRunner:
    """Executes a bounded ReAct loop for a single TaskNode."""

    def __init__(self, llm: AgentLLMProtocol, registry: ToolRegistry) -> None:
        self._llm = llm
        self._registry = registry

    async def run_node(
        self,
        node: TaskNode,
        upstream_outputs: dict[str, str],
    ) -> AgentExecutionResult:
        system_prompt = _build_system_prompt(node, self._registry)
        context_str = (
            "\n".join(f"[{k}]: {v}" for k, v in upstream_outputs.items())
            if upstream_outputs
            else "None"
        )
        messages: list[dict[str, str]] = [
            {
                "role": "user",
                "content": f"Task: {node.instruction}\n\nUpstream outputs:\n{context_str}",
            }
        ]
        tool_calls: list[ToolCallRecord] = []

        for step in range(1, node.max_steps + 1):
            raw_reply = await self._llm.chat(system_prompt=system_prompt, messages=messages)
            action = _parse_action(raw_reply)

            if action.get("action") == "tool":
                tool_name = str(action.get("tool_name", ""))
                raw_args = action.get("arguments", {})
                args = raw_args if isinstance(raw_args, dict) else {}

                try:
                    output, dur_ms = await self._registry.execute(
                        tool_name=tool_name,
                        arguments=args,
                        allowed_tools=node.allowed_tools,
                        pre_approved=False,
                    )
                    tool_calls.append(
                        ToolCallRecord(
                            tool_name=tool_name,
                            arguments=args,
                            output=output,
                            duration_ms=dur_ms,
                            approved=True,
                        )
                    )
                    messages.append({"role": "assistant", "content": raw_reply})
                    messages.append(
                        {"role": "user", "content": f"Tool '{tool_name}' output:\n{output}"}
                    )
                except ApprovalRequiredError as exc:
                    tool_calls.append(
                        ToolCallRecord(
                            tool_name=exc.tool_name,
                            arguments=exc.arguments,
                            approved=False,
                        )
                    )
                    return AgentExecutionResult(
                        status="waiting_approval",
                        steps_used=step,
                        tool_calls=tool_calls,
                        pending_tool_name=exc.tool_name,
                        pending_tool_args=exc.arguments,
                    )
                except ToolError as exc:
                    tool_calls.append(
                        ToolCallRecord(
                            tool_name=tool_name,
                            arguments=args,
                            error=str(exc),
                        )
                    )
                    messages.append({"role": "assistant", "content": raw_reply})
                    messages.append(
                        {"role": "user", "content": f"Tool '{tool_name}' error: {exc}"}
                    )
                continue

            answer = str(action.get("answer", raw_reply))
            return AgentExecutionResult(
                status="completed",
                output=answer,
                steps_used=step,
                tool_calls=tool_calls,
            )

        return AgentExecutionResult(
            status="failed",
            error=f"Exceeded max_steps ({node.max_steps}) without final answer.",
            steps_used=node.max_steps,
            tool_calls=tool_calls,
        )
