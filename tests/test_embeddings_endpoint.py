import httpx
import pytest
from fastapi.testclient import TestClient

import app.app as app_module
from app.database import get_db
from app.db.models import GatewayApiKey
from app.providers import openrouter
from app.security.api_keys import generate_api_key, get_key_prefix, hash_api_key
from scripts.create_api_key import validate_allowed_models

client = TestClient(app_module.app)

ALIAS = "openai-text-embedding-3-small"
PROVIDER_ID = "openai/text-embedding-3-small"


@pytest.fixture
def auth_headers(test_db):
    def override_get_db():
        yield test_db

    def make_headers(allowed_models=None):
        raw_key = generate_api_key()
        test_db.add(
            GatewayApiKey(
                app_name="test-app",
                key_hash=hash_api_key(raw_key),
                key_prefix=get_key_prefix(raw_key),
                allowed_models=allowed_models,
            )
        )
        test_db.commit()
        return {"Authorization": f"Bearer {raw_key}"}

    app_module.app.dependency_overrides[get_db] = override_get_db
    try:
        yield make_headers
    finally:
        app_module.app.dependency_overrides.clear()


@pytest.fixture
def provider(monkeypatch):
    """Replace the outbound HTTP call. Set .reply; read .calls."""

    class FakeProvider:
        reply = None
        calls = []

        def post(self, url, **kwargs):
            self.calls.append((url, kwargs["json"]))
            if isinstance(self.reply, Exception):
                raise self.reply
            self.reply.request = httpx.Request("POST", url)
            return self.reply

    fake = FakeProvider()
    fake.calls = []
    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-key")
    monkeypatch.setattr(openrouter.httpx, "post", fake.post)
    return fake


def embed(headers, model=ALIAS, texts=("a", "b")):
    return client.post(
        "/embeddings", headers=headers, json={"model": model, "input": list(texts)}
    )


def test_returns_vectors_in_input_order(auth_headers, provider):
    provider.reply = httpx.Response(
        200,
        json={
            "model": PROVIDER_ID,
            "data": [
                {"index": 1, "embedding": [0.3, 0.4]},
                {"index": 0, "embedding": [0.1, 0.2]},
            ],
        },
    )

    response = embed(auth_headers())

    assert response.status_code == 200
    assert response.json() == {
        "model": ALIAS,
        "data": [
            {"index": 0, "embedding": [0.1, 0.2]},
            {"index": 1, "embedding": [0.3, 0.4]},
        ],
        "provider_model": PROVIDER_ID,
    }
    assert provider.calls == [
        (
            "https://openrouter.ai/api/v1/embeddings",
            {"model": PROVIDER_ID, "input": ["a", "b"], "encoding_format": "float"},
        )
    ]


def test_requires_auth(auth_headers, provider):
    response = embed({})

    assert response.status_code == 401
    assert provider.calls == []


@pytest.mark.parametrize(
    "model, allowed, status, code",
    [
        ("qwen-3.7-flash", None, 400, "unsupported_model"),
        (PROVIDER_ID, None, 400, "unsupported_model"),
        (ALIAS, ["qwen-3.7-flash"], 403, "model_forbidden"),
    ],
)
def test_rejects_model_before_calling_provider(
    auth_headers, provider, model, allowed, status, code
):
    response = embed(auth_headers(allowed), model=model)

    assert response.status_code == status
    assert response.json()["detail"]["error"]["code"] == code
    assert provider.calls == []


def test_invoke_rejects_embedding_model(auth_headers, provider):
    response = client.post(
        "/invoke",
        headers=auth_headers(),
        json={"model": ALIAS, "messages": [{"role": "user", "content": "Hi"}]},
    )

    assert response.status_code == 400
    assert provider.calls == []


@pytest.mark.parametrize("texts", [[], [""], ["a"] * 2049])
def test_rejects_bad_input(auth_headers, provider, texts):
    assert embed(auth_headers(), texts=texts).status_code == 422
    assert provider.calls == []


ROW_0 = {"index": 0, "embedding": [0.1]}


@pytest.mark.parametrize(
    "reply, status, code",
    [
        (httpx.ReadTimeout("slow"), 504, "provider_timeout"),
        (httpx.ConnectError("down"), 502, "provider_error"),
        (httpx.Response(429, json={}), 502, "provider_error"),
        (httpx.Response(200, text="<html>"), 502, "provider_error"),
        (httpx.Response(200, json={"error": {}}), 502, "provider_error"),
        (httpx.Response(200, json=[]), 502, "provider_error"),
        # Two texts were sent, so one vector or a repeated index is unusable.
        (httpx.Response(200, json={"data": [ROW_0]}), 502, "provider_error"),
        (httpx.Response(200, json={"data": [ROW_0, ROW_0]}), 502, "provider_error"),
    ],
)
def test_maps_provider_failures(auth_headers, provider, reply, status, code):
    provider.reply = reply

    response = embed(auth_headers())

    assert response.status_code == status
    assert response.json()["detail"]["error"]["code"] == code


def test_api_key_script_accepts_embedding_alias():
    validate_allowed_models([ALIAS, "qwen-3.7-flash"])
