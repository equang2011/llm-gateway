import logging

import httpx
from pydantic import ValidationError

from app.model_catalog import EMBEDDING_MODELS, SUPPORTED_MODELS
from app.models import (
    EmbeddingItem,
    EmbeddingsRequest,
    EmbeddingsResponse,
    InvokeRequest,
    InvokeResponse,
)
from app.settings import Settings

logger = logging.getLogger(__name__)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


class InvalidProviderResponse(Exception):
    """OpenRouter answered 200, but the body is not usable."""


def build_openrouter_payload(request: InvokeRequest) -> dict:

    messages = []

    for message in request.messages:
        item = {
            "role": message.role,
            "content": message.content,
        }
        if message.tool_calls:
            item["tool_calls"] = [call.model_dump() for call in message.tool_calls]
        if message.tool_call_id:
            item["tool_call_id"] = message.tool_call_id
        if message.reasoning_details:
            item["reasoning_details"] = message.reasoning_details
        messages.append(item)

    payload = {
        "model": SUPPORTED_MODELS[request.model],
        "messages": messages,
    }
    if request.tools:
        payload["tools"] = request.tools
    return payload


def _post_openrouter(path: str, payload: dict) -> httpx.Response:

    settings = Settings()

    headers = {
        "Authorization": f"Bearer {settings.openrouter_api_key.get_secret_value()}",
        "Content-Type": "application/json",
    }

    response = httpx.post(
        f"{OPENROUTER_BASE_URL}{path}",
        headers=headers,
        json=payload,
        timeout=30.0,
    )

    if response.status_code >= 400:
        logger.warning(
            "openrouter_request_failed status_code=%s",
            response.status_code,
        )

    response.raise_for_status()
    return response


def invoke_openrouter(request: InvokeRequest) -> dict:
    payload = build_openrouter_payload(request)
    return _post_openrouter("/chat/completions", payload).json()


def normalize_openrouter_response(
    result: dict,
    requested_model: str,
    include_reasoning: bool = False,
) -> InvokeResponse:

    try:
        choices = result["choices"][0]
        message = choices["message"]

        # Set only when present: the route leaves unset fields out of the JSON.
        extra = {}
        if message.get("tool_calls"):
            extra["tool_calls"] = message["tool_calls"]
            content = message.get("content")
        else:
            content = message["content"]
            if content is None:
                raise InvalidProviderResponse("no content and no tool calls")
        if include_reasoning and message.get("reasoning_details"):
            extra["reasoning_details"] = message["reasoning_details"]

        return InvokeResponse(
            model=requested_model,
            content=content,
            finish_reason=choices["finish_reason"],
            # Prefer what OpenRouter says served the call; the catalog value is
            # only what we asked for.
            provider_model=result.get("model") or SUPPORTED_MODELS[requested_model],
            **extra,
        )

    except (KeyError, ValidationError, IndexError, InvalidProviderResponse):
        choice = result.get("choices") or []
        first = choice[0] if choice and isinstance(choice[0], dict) else {}
        message = first.get("message")
        message_keys = list(message.keys()) if isinstance(message, dict) else None

        logger.warning(
            "invalid_provider_response keys=%s choices_count=%s "
            "choice_keys=%s message_keys=%s finish_reason=%s",
            list(result.keys()),
            len(choice),
            list(first.keys()),
            message_keys,
            first.get("finish_reason"),
        )
        raise


def embed_openrouter(request: EmbeddingsRequest) -> dict:
    payload = {
        "model": EMBEDDING_MODELS[request.model],
        "input": request.input,
        "encoding_format": "float",
    }
    response = _post_openrouter("/embeddings", payload)

    try:
        return response.json()
    except ValueError as err:
        logger.warning("invalid_embeddings_response reason=not_json")
        raise InvalidProviderResponse("not JSON") from err


def normalize_embeddings_response(
    result: dict,
    requested_model: str,
    input_count: int,
) -> EmbeddingsResponse:

    try:
        items = [
            EmbeddingItem(index=row["index"], embedding=row["embedding"])
            for row in result["data"]
        ]
        provider_model = result.get("model") or EMBEDDING_MODELS[requested_model]
    except (KeyError, TypeError, AttributeError, ValidationError) as err:
        # Log only the kind of failure: a ValidationError's text can include values
        # from the provider body.
        logger.warning(
            "invalid_embeddings_response reason=bad_shape error_type=%s",
            type(err).__name__,
        )
        raise InvalidProviderResponse("bad shape") from err

    # Callers match vectors to their texts by position. A missing or repeated
    # vector would silently attach the wrong vector to a text, so refuse it here.
    items.sort(key=lambda item: item.index)
    if [item.index for item in items] != list(range(input_count)):
        logger.warning(
            "invalid_embeddings_response reason=index_mismatch "
            "input_count=%s vector_count=%s",
            input_count,
            len(items),
        )
        raise InvalidProviderResponse("vectors do not match inputs")

    return EmbeddingsResponse(
        model=requested_model,
        data=items,
        provider_model=provider_model,
    )
