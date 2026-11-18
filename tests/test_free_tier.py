import httpx
import pytest
from fastapi.testclient import TestClient

import app.providers as providers
from app.free_tier import FREE_PROVIDERS
from app.main import app
from app.routing import failover_candidates


client = TestClient(app)
BODY = {"messages": [{"role": "user", "content": "hello"}], "model": "gpt-paid"}
FREE = {"X-OmniRoute-Provider": "free"}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key_env, _, model_env, _ in FREE_PROVIDERS.values():
        monkeypatch.delenv(key_env, raising=False)
        monkeypatch.delenv(model_env, raising=False)
    monkeypatch.delenv("OMNIROUTE_FREE_ORDER", raising=False)
    for name in list(FREE_PROVIDERS) + ["mock"]:
        providers.circuit_breaker.record_success(name)


def fake_upstream(monkeypatch, statuses):
    calls = []

    async def fake_post(url, *, headers, payload, provider_name="unknown"):
        calls.append((provider_name, payload["model"]))
        status = statuses.get(provider_name, 200)
        content = {"choices": [{"message": {"role": "assistant", "content": f"hi from {provider_name}"}}]}
        return httpx.Response(status, json=content, request=httpx.Request("POST", url))

    monkeypatch.setattr(providers, "post_with_retry", fake_post)
    return calls


def test_free_route_without_keys_is_503_and_never_mock():
    response = client.post("/v1/chat/completions", headers=FREE, json=BODY)

    assert response.status_code == 503
    assert response.json()["detail"] == "No free providers are configured"


def test_free_route_fails_over_between_free_providers(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k1")
    monkeypatch.setenv("GEMINI_API_KEY", "k2")
    calls = fake_upstream(monkeypatch, {"groq": 429})

    response = client.post("/v1/chat/completions", headers=FREE, json=BODY)

    assert response.status_code == 200
    body = response.json()
    assert body["omniroute_provider"] == "gemini"
    assert body["choices"][0]["message"]["content"] == "hi from gemini"
    # The client's paid model is ignored: each provider uses its free model.
    assert calls == [("groq", "llama-3.3-70b-versatile"), ("gemini", "gemini-3.5-flash-lite")]


def test_free_route_all_failing_is_503(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k1")
    fake_upstream(monkeypatch, {"groq": 500})

    response = client.post("/v1/chat/completions", headers=FREE, json=BODY)

    assert response.status_code == 503


def test_openrouter_only_with_free_model(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    assert failover_candidates("free") == ["openrouter"]

    monkeypatch.setenv("OPENROUTER_FREE_MODEL", "openai/gpt-5")
    assert failover_candidates("free") == []


def test_free_order_and_specific_free_provider(monkeypatch):
    for name in ("GROQ_API_KEY", "MISTRAL_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setenv(name, "k")
    monkeypatch.setenv("OMNIROUTE_FREE_ORDER", "mistral,groq,paid,mock")

    assert failover_candidates("free") == ["mistral", "groq"]
    assert failover_candidates("gemini") == ["gemini", "mistral", "groq"]


def test_health_lists_free_providers(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")

    health = client.get("/health/providers").json()["providers"]

    assert health["groq"]["status"] == "available"
    assert health["openrouter"]["status"] == "not_configured"
