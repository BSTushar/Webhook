from __future__ import annotations

from typing import Generator, TYPE_CHECKING

from fastapi import Header, HTTPException, status

from .database import get_db_session

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


def get_db() -> Generator["Session", None, None]:
    yield from get_db_session()


def get_current_user_id(x_user_id: str = Header(..., alias="X-User-Id")) -> int:
    try:
        user_id = int(x_user_id)
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-User-Id header must be an integer",
        )
    if user_id <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-User-Id must be positive",
        )
    return user_id

