from app.model_catalog import SUPPORTED_MODELS


def is_model_allowed(
    model: str,
    allowed_models: list[str] | None,
) -> bool:

    if allowed_models is None:
        return True
    return model in allowed_models


def validate_allowed_models(allowed_models: list[str] | None) -> None:
    if allowed_models is None:
        return

    unknown = set(allowed_models) - set(SUPPORTED_MODELS)

    if unknown:
        raise ValueError(f"Unsupported model aliases: {sorted(unknown)}")


def apply_model_change(
    current: list[str] | None,
    *,
    set_models: list[str] | None = None,
    add_models: list[str] | None = None,
    remove_models: list[str] | None = None,
    allow_all: bool = False,
) -> list[str] | None:
    """Return the new allowlist. None means "all supported models".

    Exactly one change must be requested. Raises ValueError for changes that
    would be ambiguous or would leave the key with no usable models.
    """
    requested = [
        set_models is not None,
        add_models is not None,
        remove_models is not None,
        allow_all,
    ]
    if sum(requested) != 1:
        raise ValueError("Request exactly one model change.")

    if allow_all:
        return None

    if set_models is not None:
        validate_allowed_models(set_models)
        return list(dict.fromkeys(set_models))

    if current is None:
        raise ValueError(
            "This key currently allows all models, so add/remove is ambiguous. "
            "Use --set-models to give it an explicit list."
        )

    if add_models is not None:
        validate_allowed_models(add_models)
        return list(dict.fromkeys([*current, *add_models]))

    assert remove_models is not None
    result = [m for m in current if m not in set(remove_models)]
    if not result:
        raise ValueError(
            "That would leave the key with no models. Use --deactivate to disable it."
        )
    return result
