from __future__ import annotations

import secrets

from fastapi import HTTPException, Request, status

TOKEN_HEADER = "x-internal-token"


def verify_internal_token(request: Request) -> None:
    """Fail closed when the shared internal token is missing or wrong."""

    expected = request.app.state.settings.internal_api_token
    provided = request.headers.get(TOKEN_HEADER)

    if not provided or not secrets.compare_digest(
        provided.encode("utf-8"), expected.encode("utf-8")
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token internal tidak valid.",
        )
