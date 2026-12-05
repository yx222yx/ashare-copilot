from dataclasses import dataclass
from typing import Literal

import httpx

from app.config import Settings, settings

UNCONFIGURED_MESSAGE = (
    "DEEPSEEK_API_KEY is not configured in .env. Fill your key or use Antigravity/Codex via MCP."
)
CompletionStatus = Literal["ok", "unconfigured", "error"]


@dataclass(frozen=True)
class CompletionResult:
    configured: bool
    status: CompletionStatus
    message: str | None = None
    model: str | None = None
    content: str | None = None


class DeepSeekClient:
    def __init__(self, config: Settings = settings, *, client: httpx.Client | None = None):
        self.config = config
        self.client = client

    @property
    def configured(self) -> bool:
        return self.config.deepseek_api_key.get_secret_value().strip() not in ("", "your_deepseek_api_key_here")

    def complete(
        self, messages: list[dict[str, str]], *, reasoner: bool = False, json_output: bool = False,
    ) -> CompletionResult:
        if not self.configured:
            return CompletionResult(False, "unconfigured", UNCONFIGURED_MESSAGE)

        model = self.config.deepseek_model_reasoner if reasoner else self.config.deepseek_model_chat
        payload = {"model": model, "messages": messages, "max_tokens": 4096 if reasoner else 2048}
        if json_output:
            payload["response_format"] = {"type": "json_object"}
        try:
            if self.client is None:
                with httpx.Client(timeout=60) as client:
                    response = self._post(client, payload)
            else:
                response = self._post(self.client, payload)
            response.raise_for_status()
        except (httpx.HTTPError, httpx.InvalidURL):
            return CompletionResult(True, "error", "DeepSeek request failed.", model)

        try:
            choice = response.json()["choices"][0]
            content = choice["message"]["content"]
            if choice.get("finish_reason", "stop") != "stop" or not isinstance(content, str) or not content.strip():
                raise ValueError("Incomplete response")
        except (IndexError, KeyError, TypeError, ValueError):
            return CompletionResult(True, "error", "DeepSeek returned an incomplete or invalid response.", model)
        return CompletionResult(True, "ok", model=model, content=content)

    def _post(self, client: httpx.Client, payload: dict) -> httpx.Response:
        return client.post(
            f"{self.config.deepseek_base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {self.config.deepseek_api_key.get_secret_value().strip()}"},
            json=payload,
            follow_redirects=False,
        )
