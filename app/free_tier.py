"""Free-tier providers behind one route.

Every provider here speaks the OpenAI chat-completions format and has a free tier.
The ``free`` route tries the configured ones in order and never falls back to a
paid provider or to the mock: if no free provider answers, the caller gets a 503
and decides what to do (for example, escalate to a paid model on purpose).

Keys and models come from the environment at call time, so a missing key simply
means "not configured" and that provider is skipped.
"""

import os
from typing import Any

from fastapi import HTTPException

from .models import ChatRequest


# name -> (key env, base URL, model env, default model)
FREE_PROVIDERS: dict[str, tuple[str, str, str, str]] = {
    "groq": (
        "GROQ_API_KEY",
        "https://api.groq.com/openai/v1",
        "GROQ_FREE_MODEL",
        "llama-3.3-70b-versatile",
    ),
    "gemini": (
        "GEMINI_API_KEY",
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "GEMINI_FREE_MODEL",
        "gemini-3.5-flash-lite",
    ),
    "cerebras": (
        "CEREBRAS_API_KEY",
        "https://api.cerebras.ai/v1",
        "CEREBRAS_FREE_MODEL",
        "llama-3.3-70b",
    ),
    "mistral": (
        "MISTRAL_API_KEY",
        "https://api.mistral.ai/v1",
        "MISTRAL_FREE_MODEL",
        "mistral-small-latest",
    ),
    "openrouter": (
        "OPENROUTER_API_KEY",
        "https://openrouter.ai/api/v1",
        "OPENROUTER_FREE_MODEL",
        "meta-llama/llama-3.3-70b-instruct:free",
    ),
}

DEFAULT_FREE_ORDER = "groq,gemini,cerebras,mistral,openrouter"


def free_order() -> list[str]:
    raw = os.getenv("OMNIROUTE_FREE_ORDER", DEFAULT_FREE_ORDER)
    names = [n.strip().lower() for n in raw.split(",") if n.strip()]
    return [n for n in dict.fromkeys(names) if n in FREE_PROVIDERS]


class FreeTierProvider:
    def __init__(self, name: str) -> None:
        self.name = name
        self.key_env, self.base_url, self.model_env, self.default_model = (
            FREE_PROVIDERS[name]
        )

    @property
    def api_key(self) -> str:
        return os.getenv(self.key_env, "").strip()

    @property
    def model(self) -> str:
        return os.getenv(self.model_env, "").strip() or self.default_model

    @property
    def configured(self) -> bool:
        if not self.api_key:
            return False
        # OpenRouter bills non-free models: only ":free" models are allowed here.
        if self.name == "openrouter" and not self.model.endswith(":free"):
            return False
        return True

    async def complete(self, request: ChatRequest) -> dict[str, Any]:
        # Imported here to share retry and circuit-breaker logic without a cycle.
        from .providers import post_with_retry

        if not self.configured:
            raise HTTPException(
                status_code=503,
                detail=f"{self.name} is not configured",
            )

        payload = request.model_dump(exclude_none=True)
        # The client's model is ignored: the configured free model is the contract.
        payload["model"] = self.model
        payload["stream"] = False

        response = await post_with_retry(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            payload=payload,
            provider_name=self.name,
        )

        if response.is_error:
            raise HTTPException(
                status_code=502,
                detail=f"Upstream provider error: {response.status_code}",
            )

        body = response.json()
        body["omniroute_provider"] = self.name
        return body
