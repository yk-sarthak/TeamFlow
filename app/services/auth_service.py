from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import crud
from app.core.config import settings
from app.core.exceptions import BadRequest, Conflict, Unauthorized
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    refresh_token_expiry,
    verify_password,
)
from app.models import User
from app.schemas.auth import RegisterRequest, TokenPair
from app.schemas.user import UserUpdate

INVALID_LOGIN = "Invalid email or password"


async def register(db: AsyncSession, data: RegisterRequest) -> User:
    if await crud.users.get_by_email(db, data.email):
        raise Conflict("An account with this email already exists")
    user = await crud.users.create(
        db,
        email=data.email,
        hashed_password=await hash_password(data.password),
        full_name=data.full_name,
    )
    try:
        await db.commit()
    except IntegrityError as exc:  # race between the check above and the insert
        await db.rollback()
        raise Conflict("An account with this email already exists") from exc
    await db.refresh(user)
    return user


async def _issue_tokens(db: AsyncSession, user: User) -> TokenPair:
    raw = generate_refresh_token()
    await crud.users.add_refresh_token(
        db, user_id=user.id, token_hash=hash_refresh_token(raw), expires_at=refresh_token_expiry()
    )
    return TokenPair(
        access_token=create_access_token(user.id),
        refresh_token=raw,
        expires_in=settings.access_token_minutes * 60,
    )


async def login(db: AsyncSession, email: str, password: str) -> TokenPair:
    user = await crud.users.get_by_email(db, email)
    # Same generic message whether the email exists or not, to avoid account enumeration.
    if user is None or not await verify_password(password, user.hashed_password):
        raise Unauthorized(INVALID_LOGIN)
    if not user.is_active:
        raise Unauthorized(INVALID_LOGIN)
    pair = await _issue_tokens(db, user)
    await db.commit()
    return pair


async def refresh(db: AsyncSession, raw_token: str) -> TokenPair:
    token = await crud.users.get_refresh_token_for_update(db, hash_refresh_token(raw_token))
    now = datetime.now(UTC)
    if token is None or token.expires_at <= now:
        raise Unauthorized("Invalid or expired refresh token")
    if token.revoked_at is not None:
        # A revoked token being replayed means it was probably stolen: revoke the whole family.
        await crud.users.revoke_all_refresh_tokens(db, token.user_id)
        await db.commit()
        raise Unauthorized("Invalid or expired refresh token")

    user = await crud.users.get(db, token.user_id)
    if user is None or not user.is_active:
        raise Unauthorized("Invalid or expired refresh token")

    token.revoked_at = now  # rotation: each refresh token works exactly once
    pair = await _issue_tokens(db, user)
    await db.commit()
    return pair


async def logout(db: AsyncSession, user: User, raw_token: str) -> None:
    token = await crud.users.get_refresh_token_for_update(db, hash_refresh_token(raw_token))
    if token is not None and token.user_id == user.id and token.revoked_at is None:
        token.revoked_at = datetime.now(UTC)
        await db.commit()


async def update_profile(db: AsyncSession, user: User, data: UserUpdate) -> User:
    if data.full_name is not None:
        user.full_name = data.full_name
    if data.new_password:
        if not await verify_password(data.current_password or "", user.hashed_password):
            raise BadRequest("Current password is incorrect")
        user.hashed_password = await hash_password(data.new_password)
        # Changing the password signs out every other session.
        await crud.users.revoke_all_refresh_tokens(db, user.id)
    await db.commit()
    await db.refresh(user)
    return user
