import logging
import time
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from app.db.models import GatewayApiKey
from app.dependencies import require_gateway_key
from app.model_catalog import EMBEDDING_MODELS, SUPPORTED_MODELS
from app.models import (
    EmbeddingsRequest,
    EmbeddingsResponse,
    InvokeRequest,
    InvokeResponse,
    ModelInfo,
    ModelsResponse,
)
from app.observability import log_invocation
from app.providers.openrouter import (
    InvalidProviderResponse,
    embed_openrouter,
    invoke_openrouter,
    normalize_embeddings_response,
    normalize_openrouter_response,
)
from app.security.model_permissions import is_model_allowed

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/models", response_model=ModelsResponse)
def list_models(
    api_key: Annotated[
        GatewayApiKey,
        Depends(require_gateway_key),
    ],
) -> ModelsResponse:
    # Walk the catalog, not the allowlist, so a stale allowlist entry is never
    # advertised as usable. is_model_allowed keeps this in step with /invoke.
    return ModelsResponse(
        models=[
            ModelInfo(alias=alias, provider_model=provider_model)
            for alias, provider_model in SUPPORTED_MODELS.items()
            if is_model_allowed(alias, api_key.allowed_models)
        ]
    )


@app.post(
    "/invoke",
    response_model=InvokeResponse,
    response_model_exclude_unset=True,
)
def invoke(
    request: InvokeRequest,
    api_key: Annotated[
        GatewayApiKey,
        Depends(require_gateway_key),
    ],
) -> InvokeResponse:

    logger.info(
        "invoke_started app_name=%s api_key_id=%s model=%s "
        "message_count=%s input_chars=%s tool_count=%s",
        api_key.app_name,
        api_key.id,
        request.model,
        len(request.messages),
        sum(len(m.content or "") for m in request.messages),
        len(request.tools or []),
    )

    start = time.perf_counter()
    outcome = "unexpected_error"
    gateway_status = 500

    try:
        if request.model not in SUPPORTED_MODELS:
            outcome = "unsupported_model"
            gateway_status = 400

            raise HTTPException(
                status_code=400,
                detail={
                    "error": {
                        "code": "unsupported_model",
                        "message": "The requested model is"
                        " not supported by this gateway.",
                    }
                },
            )

        if not is_model_allowed(request.model, api_key.allowed_models):
            outcome = "model_forbidden"
            gateway_status = 403

            raise HTTPException(
                status_code=403,
                detail={
                    "error": {
                        "code": "model_forbidden",
                        "message": "This API key cannot access the requested model.",
                    }
                },
            )

        provider_result = invoke_openrouter(request)

        response = normalize_openrouter_response(
            provider_result,
            requested_model=request.model,
            # Only tool conversations have to send the reasoning back.
            include_reasoning=bool(request.tools),
        )

        outcome = "success"
        gateway_status = 200

    except httpx.TimeoutException as err:
        outcome = "timeout"
        gateway_status = 504
        raise HTTPException(
            status_code=504,
            detail={
                "error": {
                    "code": "provider_timeout",
                    "message": "The upstream model provider timed out.",
                }
            },
        ) from err
    except httpx.HTTPStatusError as err:
        outcome = "status_error"
        gateway_status = 502
        raise HTTPException(
            status_code=502,
            detail={
                "error": {
                    "code": "provider_error",
                    "message": "The upstream model provider returned an error.",
                }
            },
        ) from err
    except (ValidationError, InvalidProviderResponse) as err:
        outcome = "invalid_provider_response"
        gateway_status = 502
        raise HTTPException(
            status_code=502,
            detail={
                "error": {
                    "code": "provider_error",
                    "message": (
                        "The upstream model provider returned an unexpected response."
                    ),
                }
            },
        ) from err

    finally:
        elapsed_time = (time.perf_counter() - start) * 1000

        log_invocation(
            model=request.model,
            outcome=outcome,
            gateway_status=gateway_status,
            elapsed_ms=elapsed_time,
            app_name=api_key.app_name,
            api_key_id=api_key.id,
        )

    return response


def _gateway_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"error": {"code": code, "message": message}},
    )


@app.post("/embeddings", response_model=EmbeddingsResponse)
def create_embeddings(
    request: EmbeddingsRequest,
    api_key: Annotated[
        GatewayApiKey,
        Depends(require_gateway_key),
    ],
) -> EmbeddingsResponse:

    logger.info(
        "embeddings_started app_name=%s api_key_id=%s model=%s "
        "input_count=%s input_chars=%s",
        api_key.app_name,
        api_key.id,
        request.model,
        len(request.input),
        sum(len(text) for text in request.input),
    )

    start = time.perf_counter()
    outcome = "unexpected_error"
    gateway_status = 500

    try:
        if request.model not in EMBEDDING_MODELS:
            outcome = "unsupported_model"
            gateway_status = 400
            raise _gateway_error(
                400,
                "unsupported_model",
                "The requested model is not a supported embedding model.",
            )

        if not is_model_allowed(request.model, api_key.allowed_models):
            outcome = "model_forbidden"
            gateway_status = 403
            raise _gateway_error(
                403,
                "model_forbidden",
                "This API key cannot access the requested model.",
            )

        response = normalize_embeddings_response(
            embed_openrouter(request),
            requested_model=request.model,
            input_count=len(request.input),
        )

        outcome = "success"
        gateway_status = 200

    except httpx.TimeoutException as err:
        outcome = "timeout"
        gateway_status = 504
        raise _gateway_error(
            504, "provider_timeout", "The upstream model provider timed out."
        ) from err
    except httpx.HTTPStatusError as err:
        outcome = "status_error"
        gateway_status = 502
        raise _gateway_error(
            502, "provider_error", "The upstream model provider returned an error."
        ) from err
    except httpx.RequestError as err:
        outcome = "connection_error"
        gateway_status = 502
        raise _gateway_error(
            502, "provider_error", "The upstream model provider could not be reached."
        ) from err
    except InvalidProviderResponse as err:
        outcome = "invalid_provider_response"
        gateway_status = 502
        raise _gateway_error(
            502,
            "provider_error",
            "The upstream model provider returned an unexpected response.",
        ) from err

    finally:
        log_invocation(
            model=request.model,
            outcome=outcome,
            gateway_status=gateway_status,
            elapsed_ms=(time.perf_counter() - start) * 1000,
            app_name=api_key.app_name,
            api_key_id=api_key.id,
            event="embeddings_completed",
        )

    return response


app.mount("/", StaticFiles(directory="frontend", html=True), name="frontend")
