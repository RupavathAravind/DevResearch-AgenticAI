"""
Protection for an API that can run code and push to GitHub.

- Browsers may not send state-changing requests from another site (CSRF).
- If DEVRESEARCH_API_KEY is set, API calls must present it.
"""

import hmac
from urllib.parse import urlparse

PUBLIC_PATHS = {"/", "/health"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def check_request(
    method: str, path: str, headers, api_key: str | None
) -> tuple[int, str] | None:
    """Return (status, message) if the request must be refused."""

    origin = headers.get("origin")

    if method not in SAFE_METHODS and origin:
        if urlparse(origin).netloc != headers.get("host"):
            return 403, "Cross-origin requests are not allowed."

    if api_key and path not in PUBLIC_PATHS:
        supplied = headers.get("x-api-key", "")

        if not hmac.compare_digest(supplied.encode(), api_key.encode()):
            return 401, "Missing or invalid X-API-Key header."

    return None
