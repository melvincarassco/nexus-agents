from typing import Protocol, runtime_checkable

import httpx


@runtime_checkable
class AgentLLMProtocol(Protocol):
    """Minimal chat interface for agent reasoning steps."""

    async def is_healthy(self) -> bool: ...

    async def chat(self, system_prompt: str, messages: list[dict[str, str]]) -> str: ...


class UnifiedLLMClient(AgentLLMProtocol):
    """Connects to local Ollama or any OpenAI-compatible gateway (e.g. PrismGateway)."""

    def __init__(
        self,
        provider: str = "ollama",
        base_url: str = "http://localhost:11434",
        model: str = "llama3.2:3b",
        api_key: str = "",
        timeout_seconds: float = 60.0,
    ) -> None:
        self._provider = provider
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._api_key = api_key
        self._timeout = timeout_seconds

    async def is_healthy(self) -> bool:
        path = "/api/tags" if self._provider == "ollama" else "/healthz"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{self._base_url}{path}")
                return resp.status_code == 200
        except Exception:
            return False

    async def chat(self, system_prompt: str, messages: list[dict[str, str]]) -> str:
        full_messages = [{"role": "system", "content": system_prompt}, *messages]
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            if self._provider == "ollama":
                resp = await client.post(
                    f"{self._base_url}/api/chat",
                    json={
                        "model": self._model,
                        "messages": full_messages,
                        "stream": False,
                        "options": {"temperature": 0.1},
                    },
                )
                resp.raise_for_status()
                return str(resp.json().get("message", {}).get("content", "")).strip()

            headers = {"Content-Type": "application/json"}
            if self._api_key:
                headers["Authorization"] = f"Bearer {self._api_key}"
            resp = await client.post(
                f"{self._base_url}/v1/chat/completions",
                headers=headers,
                json={
                    "model": self._model,
                    "messages": full_messages,
                    "temperature": 0.1,
                    "stream": False,
                },
            )
            resp.raise_for_status()
            return str(resp.json()["choices"][0]["message"]["content"]).strip()
