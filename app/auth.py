import secrets

from fastapi import HTTPException, Request, Security
from fastapi.security import APIKeyHeader

from app.config import settings


# Everything else requires the key, including endpoints added later.
PUBLIC_PATHS = {"/", "/health"}

api_key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False
)


def ensure_api_key_configured():
    if not (settings.api_key or "").strip():
        raise RuntimeError(
            "API_KEY is not set. Set it to a long random string."
        )


def require_api_key(
    request: Request,
    provided: str | None = Security(api_key_header)
):
    if request.url.path in PUBLIC_PATHS:
        return

    expected = (settings.api_key or "").strip()

    if (
        not expected
        or provided is None
        or not secrets.compare_digest(
            provided.encode("utf-8"),
            expected.encode("utf-8")
        )
    ):
        raise HTTPException(
            status_code=401,
            detail="Missing or invalid API key."
        )
