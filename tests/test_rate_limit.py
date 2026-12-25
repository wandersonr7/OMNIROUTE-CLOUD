import pytest
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app import main
from app.rate_limit import InMemoryRateLimiter


LOAD_BALANCER = ("10.20.1.170", 45144)


@pytest.fixture
def proxied_client(monkeypatch):
    monkeypatch.setattr(main, "limiter", InMemoryRateLimiter(1))
    app = ProxyHeadersMiddleware(main.app, trusted_hosts="10.20.0.0/16")
    return TestClient(app, client=LOAD_BALANCER)


def chat(client, forwarded_for):
    return client.post(
        "/v1/chat/completions",
        headers={"X-Forwarded-For": forwarded_for},
        json={"messages": [{"role": "user", "content": "hello"}]},
    ).status_code


def test_clients_behind_load_balancer_have_separate_limits(proxied_client):
    assert chat(proxied_client, "203.0.113.10") == 200
    assert chat(proxied_client, "203.0.113.10") == 429
    assert chat(proxied_client, "203.0.113.20") == 200


def test_spoofed_forwarded_for_does_not_bypass_limit(proxied_client):
    # The load balancer appends the real client address at the end.
    assert chat(proxied_client, "1.1.1.1, 203.0.113.10") == 200
    assert chat(proxied_client, "2.2.2.2, 203.0.113.10") == 429
