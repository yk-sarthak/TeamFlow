import uuid
from datetime import date

import jwt

from app.core.config import settings
from app.core.security import (
    _hash_password_sync,
    _verify_password_sync,
    create_access_token,
    decode_access_token,
    hash_refresh_token,
)
from app.models import ROLE_RANK, Role, TaskStatus
from app.services.activity_service import build_diff
from app.services.org_service import slugify


def test_password_hash_roundtrip():
    hashed = _hash_password_sync("correct horse")
    assert hashed != "correct horse"
    assert _verify_password_sync("correct horse", hashed)
    assert not _verify_password_sync("wrong", hashed)
    assert not _verify_password_sync("x", "not-a-hash")


def test_access_token_roundtrip():
    uid = uuid.uuid4()
    assert decode_access_token(create_access_token(uid)) == uid


def test_access_token_rejects_garbage_and_wrong_type():
    assert decode_access_token("not.a.jwt") is None
    refresh_like = jwt.encode(
        {"sub": str(uuid.uuid4()), "type": "refresh"}, settings.secret_key, algorithm="HS256"
    )
    assert decode_access_token(refresh_like) is None
    bad_sub = jwt.encode({"sub": "nope", "type": "access"}, settings.secret_key, algorithm="HS256")
    assert decode_access_token(bad_sub) is None


def test_expired_access_token_rejected():
    token = jwt.encode(
        {"sub": str(uuid.uuid4()), "type": "access", "exp": 1}, settings.secret_key, "HS256"
    )
    assert decode_access_token(token) is None


def test_refresh_token_hash_is_stable_sha256():
    assert hash_refresh_token("abc") == hash_refresh_token("abc")
    assert len(hash_refresh_token("abc")) == 64


def test_role_ranking_order():
    ranks = [ROLE_RANK[r] for r in (Role.viewer, Role.member, Role.admin, Role.owner)]
    assert ranks == sorted(ranks)


def test_build_diff_only_changed_fields_and_serializes():
    before = {"title": "a", "status": TaskStatus.todo, "due_date": None}
    after = {"title": "a", "status": TaskStatus.done, "due_date": date(2026, 12, 31)}
    assert build_diff(before, after) == {
        "status": {"from": "todo", "to": "done"},
        "due_date": {"from": None, "to": "2026-12-31"},
    }


def test_slugify():
    assert slugify("Acme Corp!") == "acme-corp"
    assert slugify("!!!") == "org"


def test_database_url_normalization():
    s = settings.model_copy(update={"database_url": "postgres://u:p@h/db"})
    assert s.async_database_url == "postgresql+asyncpg://u:p@h/db"


def test_production_requires_real_secret():
    import pytest
    from pydantic import ValidationError

    from app.core.config import Settings

    with pytest.raises(ValidationError):
        Settings(environment="production")
    assert Settings(environment="production", secret_key="x" * 40).secret_key == "x" * 40
