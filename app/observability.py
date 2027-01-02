import logging

logger = logging.getLogger(__name__)


def log_invocation(
    model,
    outcome,
    gateway_status,
    elapsed_ms,
    app_name,
    api_key_id,
    event="invoke_completed",
):
    level = logging.INFO if outcome == "success" else logging.WARNING

    logger.log(
        level,
        "%s model=%s outcome=%s gateway_status=%s "
        "elapsed_ms=%.1f app_name=%s api_key_id=%s",
        event,
        model,
        outcome,
        gateway_status,
        elapsed_ms,
        app_name,
        api_key_id,
    )
