from __future__ import annotations

import uuid

from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import decode_access_token
from app.models.user import User
from app.services.exceptions import NotFoundError, ServiceError

bearer_scheme = HTTPBearer(auto_error=False)


class AuthError(ServiceError):
    status_code = 401


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise AuthError("Not authenticated")
    subject = decode_access_token(credentials.credentials)
    if subject is None:
        raise AuthError("Invalid or expired token")
    try:
        user_id = uuid.UUID(subject)
    except ValueError:
        raise AuthError("Invalid token subject")
    user = await db.get(User, user_id)
    if user is None:
        raise AuthError("User no longer exists")
    return user


async def get_user_from_query_token(
    token: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> User:
    """Used by the WebSocket endpoint where headers aren't always available."""
    if not token:
        raise AuthError("Missing token")
    subject = decode_access_token(token)
    if subject is None:
        raise AuthError("Invalid or expired token")
    user = await db.get(User, uuid.UUID(subject))
    if user is None:
        raise AuthError("User no longer exists")
    return user
