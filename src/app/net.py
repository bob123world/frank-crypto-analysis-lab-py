"""Network utilities for resilient HTTP fetching."""

from collections.abc import Mapping

import httpx  # type: ignore[import-not-found]  # Third-party package lacks type hints.
from tenacity import (  # type: ignore[import-not-found]  # Third-party package lacks type hints.
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)


class FetchError(Exception):
    """Raised when an HTTP request ultimately fails despite retries."""


@retry(
    reraise=True,
    stop=stop_after_attempt(5),
    wait=wait_exponential(multiplier=0.5, min=0.5, max=8),
    retry=retry_if_exception_type(httpx.RequestError),
)
def fetch(url: str, ua: str, timeout: float = 20.0) -> str:
    """Return the textual response body for ``url``.

    Args:
        url: Fully-qualified URL to fetch.
        ua: User agent string used for the request.
        timeout: Request timeout in seconds.

    Returns:
        The response body decoded as text using the encoding detected by ``httpx``.

    Raises:
        FetchError: When the request fails even after the retry policy is exhausted.
    """

    headers: Mapping[str, str] = {"User-Agent": ua}
    try:
        with httpx.Client(headers=headers, timeout=timeout, follow_redirects=True) as client:
            response = client.get(url)
            response.raise_for_status()
            return response.text
    except httpx.HTTPError as exc:  # pragma: no cover - exercised by higher level tests
        raise FetchError(str(exc)) from exc
