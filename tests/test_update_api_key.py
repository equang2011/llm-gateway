import pytest

from app.db.models import GatewayApiKey
from app.security.model_permissions import apply_model_change
from scripts.update_api_key import update_key


def make_key(db, allowed=None):
    key = GatewayApiKey(
        app_name="app",
        key_hash="h" * 64,
        key_prefix="gw_abc",
        allowed_models=allowed,
    )
    db.add(key)
    db.commit()
    return key


def test_add_models_dedupes_and_keeps_order():
    result = apply_model_change(
        ["qwen-3.7-flash"], add_models=["mimo-v2.5", "qwen-3.7-flash"]
    )
    assert result == ["qwen-3.7-flash", "mimo-v2.5"]


def test_remove_models():
    result = apply_model_change(
        ["qwen-3.7-flash", "mimo-v2.5"], remove_models=["mimo-v2.5"]
    )
    assert result == ["qwen-3.7-flash"]


def test_remove_last_model_is_rejected():
    with pytest.raises(ValueError, match="no models"):
        apply_model_change(["qwen-3.7-flash"], remove_models=["qwen-3.7-flash"])


def test_add_or_remove_on_unrestricted_key_is_rejected():
    with pytest.raises(ValueError, match="ambiguous"):
        apply_model_change(None, add_models=["qwen-3.7-flash"])
    with pytest.raises(ValueError, match="ambiguous"):
        apply_model_change(None, remove_models=["qwen-3.7-flash"])


def test_unknown_alias_is_rejected():
    with pytest.raises(ValueError, match="Unsupported"):
        apply_model_change(None, set_models=["not-a-model"])


def test_allow_all_clears_allowlist():
    assert apply_model_change(["qwen-3.7-flash"], allow_all=True) is None


def test_update_key_persists_changes(test_db):
    key = make_key(test_db, ["qwen-3.7-flash"])
    update_key(test_db, key.id, add_models=["mimo-v2.5"], deactivate=True)
    test_db.refresh(key)
    assert key.allowed_models == ["qwen-3.7-flash", "mimo-v2.5"]
    assert key.is_active is False


def test_update_key_unknown_id(test_db):
    with pytest.raises(ValueError, match="No API key"):
        update_key(test_db, 999, deactivate=True)


def test_update_key_requires_a_change(test_db):
    key = make_key(test_db)
    with pytest.raises(ValueError, match="Nothing to change"):
        update_key(test_db, key.id)
