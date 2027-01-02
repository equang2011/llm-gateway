import httpx
import pytest
from fastapi.testclient import TestClient

import app.app as app_module
from app.database import get_db
from app.db.models import GatewayApiKey
from app.providers import openrouter
from app.security.api_keys import generate_api_key, get_key_prefix, hash_api_key

client = TestClient(app_module.app)

MODEL = "deepseek-v4.1-flash"
USER = {"role": "user", "content": "How should I retry?"}
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_notes",
            "description": "Search the study notes.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    }
]
TOOL_CALLS = [
    {
        "id": "call_1",
        "type": "function",
        "function": {"name": "search_notes", "arguments": '{"query": "retries"}'},
    }
]
# The null checks that reasoning is carried unchanged, not tidied up.
REASONING = [{"type": "reasoning.text", "text": "Search first.", "signature": None}]
TOOL_RESULT = {"role": "tool", "tool_call_id": "call_1", "content": "Add jitter."}


@pytest.fixture
def invoke(test_db, monkeypatch):
    """Call /invoke with a canned provider message. Returns (response, sent JSON)."""
    raw_key = generate_api_key()
    test_db.add(
        GatewayApiKey(
            app_name="test-app",
            key_hash=hash_api_key(raw_key),
            key_prefix=get_key_prefix(raw_key),
        )
    )
    test_db.commit()

    def override_get_db():
        yield test_db

    monkeypatch.setenv("OPENROUTER_API_KEY", "fake-key")
    app_module.app.dependency_overrides[get_db] = override_get_db

    def call(body, provider_message, finish_reason="stop"):
        sent = []

        def fake_post(url, **kwargs):
            sent.append(kwargs["json"])
            choice = {"message": provider_message, "finish_reason": finish_reason}
            return httpx.Response(
                200, json={"choices": [choice]}, request=httpx.Request("POST", url)
            )

        monkeypatch.setattr(openrouter.httpx, "post", fake_post)
        response = client.post(
            "/invoke",
            json={"model": MODEL, **body},
            headers={"Authorization": f"Bearer {raw_key}"},
        )
        return response, sent[0] if sent else None

    yield call
    app_module.app.dependency_overrides.clear()


def test_tools_reach_the_provider_and_tool_calls_come_back(invoke):
    response, sent = invoke(
        {"messages": [USER], "tools": TOOLS},
        {"content": None, "tool_calls": TOOL_CALLS, "reasoning_details": REASONING},
        finish_reason="tool_calls",
    )

    assert sent["tools"] == TOOLS
    assert response.status_code == 200
    assert response.json() == {
        "model": MODEL,
        "content": None,
        "finish_reason": "tool_calls",
        "provider_model": "deepseek/deepseek-v4.1-flash",
        "tool_calls": TOOL_CALLS,
        "reasoning_details": REASONING,
    }


def test_tool_result_reaches_the_provider_unchanged(invoke):
    messages = [
        USER,
        {
            "role": "assistant",
            "content": None,
            "tool_calls": TOOL_CALLS,
            "reasoning_details": REASONING,
        },
        TOOL_RESULT,
    ]

    response, sent = invoke(
        {"messages": messages, "tools": TOOLS}, {"content": "Add jitter."}
    )

    assert sent["messages"] == messages
    assert response.status_code == 200
    assert response.json()["content"] == "Add jitter."
    assert "tool_calls" not in response.json()


def test_chat_without_tools_is_unchanged(invoke):
    response, sent = invoke(
        {"messages": [USER]}, {"content": "Hi", "reasoning_details": REASONING}
    )

    assert sent == {"model": "deepseek/deepseek-v4.1-flash", "messages": [USER]}
    assert response.json() == {
        "model": MODEL,
        "content": "Hi",
        "finish_reason": "stop",
        "provider_model": "deepseek/deepseek-v4.1-flash",
    }


@pytest.mark.parametrize(
    "provider_message",
    [
        {"content": None},
        {"content": None, "tool_calls": []},
        {"content": None, "tool_calls": [{"id": "call_1"}]},
    ],
)
def test_unusable_provider_message_returns_502(invoke, provider_message):
    response, _ = invoke({"messages": [USER], "tools": TOOLS}, provider_message)

    assert response.status_code == 502
    assert response.json()["detail"]["error"]["code"] == "provider_error"


@pytest.mark.parametrize(
    "message",
    [
        {"role": "user"},
        {"role": "assistant", "content": None},
        {"role": "user", "content": "Hi", "tool_calls": TOOL_CALLS},
        {"role": "user", "content": "Hi", "reasoning_details": REASONING},
        {"role": "user", "content": "Hi", "tool_call_id": "call_1"},
        {"role": "tool", "content": "Add jitter."},
        {"role": "tool", "tool_call_id": "call_1"},
    ],
)
def test_malformed_message_returns_422(invoke, message):
    response, sent = invoke({"messages": [message]}, {"content": "Hi"})

    assert response.status_code == 422
    assert sent is None
