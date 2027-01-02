"""
Update an existing gateway API key.

Examples:
  python -m scripts.update_api_key --id 3 --add-models typesafe-jev-1.13
  python -m scripts.update_api_key --id 3 --remove-models openai-gpt-6-luna
  python -m scripts.update_api_key --id 3 --set-models qwen-3.7-flash mimo-v2.5
  python -m scripts.update_api_key --id 3 --allow-all
  python -m scripts.update_api_key --id 3 --deactivate
  python -m scripts.update_api_key --id 3 --requests-per-minute 60

Changes take effect on the key's next request. No redeploy, no new key.
"""

import argparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.db.models import GatewayApiKey
from app.security.model_permissions import apply_model_change


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Update a gateway API key.")
    parser.add_argument("--id", type=int, required=True, help="Key id (from creation).")

    models = parser.add_mutually_exclusive_group()
    models.add_argument("--set-models", nargs="+", help="Replace the allowlist.")
    models.add_argument("--add-models", nargs="+", help="Add to the allowlist.")
    models.add_argument("--remove-models", nargs="+", help="Remove from the allowlist.")
    models.add_argument(
        "--allow-all", action="store_true", help="Remove the allowlist entirely."
    )

    active = parser.add_mutually_exclusive_group()
    active.add_argument("--activate", action="store_true")
    active.add_argument("--deactivate", action="store_true")

    parser.add_argument("--requests-per-minute", type=int)
    return parser.parse_args(argv)


def update_key(
    db: Session,
    key_id: int,
    *,
    set_models=None,
    add_models=None,
    remove_models=None,
    allow_all=False,
    activate=False,
    deactivate=False,
    requests_per_minute=None,
) -> list[str]:
    """Apply changes to one key. Returns human-readable change lines."""
    changes_models = (
        set_models is not None
        or add_models is not None
        or remove_models is not None
        or allow_all
    )
    if not (
        changes_models or activate or deactivate or requests_per_minute is not None
    ):
        raise ValueError("Nothing to change. Pass at least one option.")
    if requests_per_minute is not None and requests_per_minute <= 0:
        raise ValueError("requests_per_minute must be positive")

    key = db.scalar(select(GatewayApiKey).where(GatewayApiKey.id == key_id))
    if key is None:
        raise ValueError(f"No API key with id {key_id}")

    changes = []

    if changes_models:
        old = key.allowed_models
        new = apply_model_change(
            old,
            set_models=set_models,
            add_models=add_models,
            remove_models=remove_models,
            allow_all=allow_all,
        )
        # Assign a new list: SQLAlchemy doesn't detect in-place JSON mutation.
        key.allowed_models = new
        changes.append(f"allowed_models: {old} -> {new}")

    if activate or deactivate:
        new_active = activate
        changes.append(f"is_active: {key.is_active} -> {new_active}")
        key.is_active = new_active

    if requests_per_minute is not None:
        changes.append(
            f"requests_per_minute: {key.requests_per_minute} -> {requests_per_minute}"
        )
        key.requests_per_minute = requests_per_minute

    db.commit()
    return [f"key {key.id} ({key.app_name})", *changes]


def main():
    args = parse_args()
    db = SessionLocal()
    try:
        lines = update_key(
            db,
            args.id,
            set_models=args.set_models,
            add_models=args.add_models,
            remove_models=args.remove_models,
            allow_all=args.allow_all,
            activate=args.activate,
            deactivate=args.deactivate,
            requests_per_minute=args.requests_per_minute,
        )
        print("\n".join(lines))
    except ValueError as err:
        db.rollback()
        raise SystemExit(f"error: {err}") from err
    finally:
        db.close()


if __name__ == "__main__":
    main()
