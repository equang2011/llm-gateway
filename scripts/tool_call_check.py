"""Check one real tool call through a running gateway.

Makes two small paid model calls: the model asks for a tool, then answers using
the tool's result. Reads LLM_GATEWAY_API_KEY from .env.

    python scripts/tool_call_check.py
    python scripts/tool_call_check.py --url https://your-gateway.example.com
"""

import argparse
import os

import httpx
from dotenv import load_dotenv

# Made up, so the model can only know it by reading the tool's result.
SECRET = "heron-4417"

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_door_code",
            "description": "Look up today's door code.",
            "parameters": {"type": "object", "properties": {}},
        },
    }
]


def invoke(url: str, api_key: str, model: str, messages: list[dict]) -> dict:
    response = httpx.post(
        f"{url.rstrip('/')}/invoke",
        headers={"Authorization": f"Bearer {api_key}"},
        json={"model": model, "messages": messages, "tools": TOOLS},
        timeout=60.0,
    )
    if response.status_code != 200:
        raise SystemExit(f"FAILED: {response.status_code} {response.text}")
    return response.json()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--model", default="deepseek-v4.1-flash")
    args = parser.parse_args()

    load_dotenv()
    api_key = os.getenv("LLM_GATEWAY_API_KEY")
    if not api_key:
        raise SystemExit("Set LLM_GATEWAY_API_KEY to a gateway key (gw_...) first.")

    messages = [
        {"role": "user", "content": "Use the tool to tell me today's door code."}
    ]
    reply = invoke(args.url, api_key, args.model, messages)
    tool_calls = reply.get("tool_calls")
    if not tool_calls:
        raise SystemExit(f"FAILED: no tool request came back. Reply: {reply}")
    print(f"1. The model asked for: {tool_calls[0]['function']['name']}")

    assistant = {
        "role": "assistant",
        "content": reply["content"],
        "tool_calls": tool_calls,
    }
    if reply.get("reasoning_details"):
        assistant["reasoning_details"] = reply["reasoning_details"]
    messages.append(assistant)
    for call in tool_calls:
        messages.append({"role": "tool", "tool_call_id": call["id"], "content": SECRET})

    answer = invoke(args.url, api_key, args.model, messages)["content"]
    print(f"2. The model answered: {answer}")
    if SECRET not in (answer or ""):
        raise SystemExit("FAILED: the answer does not use the tool's result.")
    print("OK: tool calls work end to end.")


if __name__ == "__main__":
    main()
