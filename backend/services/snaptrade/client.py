"""Minimal direct SnapTrade HTTP client (no vendor SDK).

Why not the SDK: `snaptrade_client` imports `aiohttp`, which is absent from
`requirements.txt`; the hand-rolled signer is pinned to five vendor golden
vectors in `scripts/poc/snaptrade_mapping_poc.py`. This module reuses the same
algorithm.

Authentication (verified live against api.snaptrade.com):
  * `clientId` and `timestamp` travel in the **query string**;
  * the HMAC-SHA256 signature travels in the **Signature** header;
  * Commercial only: `userId` / `userSecret` are query params too.
Because the signature covers the raw query string, the query is built once and
sent verbatim -- never re-encoded by the transport.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
import urllib.parse
from typing import Any

import httpx

from config import settings

logger = logging.getLogger(__name__)


class SnapTradeError(Exception):
    def __init__(self, message: str, *, status_code: int | None = None, detail: Any = None):
        self.status_code = status_code
        self.detail = detail
        super().__init__(message)


class SnapTradeAuthError(SnapTradeError):
    pass


def compute_signature(
    path: str, query: str, consumer_key: str, body: dict[str, Any] | None = None
) -> str:
    """``base64(HMAC-SHA256(consumer_key, canonical_json({content, path, query})))``.

    An absent or empty body is ``null``, not ``{}`` -- the vendor's signer does
    the same, and the difference changes the digest.
    """
    signed = {
        "content": None if body in (None, {}) else body,
        "path": path,
        "query": query,
    }
    payload = json.dumps(signed, separators=(",", ":"), sort_keys=True)
    digest = hmac.new(consumer_key.encode(), payload.encode(), hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


def _retry_after_seconds(response: httpx.Response) -> float | None:
    header = response.headers.get("Retry-After")
    if header:
        try:
            return float(header)
        except ValueError:
            pass
    try:
        detail = response.json().get("detail", "")
    except Exception:
        return None
    marker = "Expected available in "
    if isinstance(detail, str) and marker in detail:
        tail = detail.split(marker, 1)[1].split(" ", 1)[0]
        try:
            return float(tail)
        except ValueError:
            return None
    return None


class SnapTradeClient:
    def __init__(
        self,
        client_id: str | None = None,
        consumer_key: str | None = None,
        base_url: str | None = None,
        *,
        timeout: float | None = None,
        max_retries: int | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.client_id = client_id or settings.SNAPTRADE_CLIENT_ID
        self.consumer_key = consumer_key or settings.snaptrade_consumer_key
        self.base_url = (base_url or settings.SNAPTRADE_API_BASE).rstrip("/")
        if not self.client_id or not self.consumer_key:
            raise SnapTradeAuthError("SNAPTRADE_CLIENT_ID and consumer key are required")
        self.timeout = timeout or settings.SNAPTRADE_HTTP_TIMEOUT_SECONDS
        self.max_retries = (
            settings.SNAPTRADE_MAX_RETRIES if max_retries is None else max_retries
        )
        self._http = httpx.Client(timeout=self.timeout, transport=transport)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> SnapTradeClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------ core
    def _request(
        self,
        method: str,
        resource: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> Any:
        attempt = 0
        while True:
            timestamp = str(int(time.time()))
            query_params = {
                "clientId": self.client_id,
                "timestamp": timestamp,
                **(params or {}),
            }
            query = urllib.parse.urlencode(
                query_params, quote_via=urllib.parse.quote, safe=""
            )
            signature = compute_signature(resource, query, self.consumer_key, body)
            url = f"{self.base_url}{resource}?{query}"
            response = self._http.request(
                method,
                url,
                headers={"Signature": signature, "Accept": "application/json"},
                json=body if body is not None else None,
            )
            if response.status_code == 429 and attempt < self.max_retries:
                wait = _retry_after_seconds(response)
                wait = 5.0 if wait is None else min(max(wait, 0.0), 65.0)
                attempt += 1
                logger.warning(
                    "SnapTrade rate limited on %s; sleeping %.1fs (attempt %d/%d)",
                    resource,
                    wait,
                    attempt,
                    self.max_retries,
                )
                time.sleep(wait)
                continue
            if response.status_code >= 400:
                try:
                    detail = response.json()
                except Exception:
                    detail = response.text[:300]
                raise SnapTradeError(
                    f"SnapTrade {method} {resource} failed with {response.status_code}",
                    status_code=response.status_code,
                    detail=detail,
                )
            if not response.content:
                return None
            return response.json()

    # ------------------------------------------------------------- endpoints
    def accounts_all(self) -> list[dict[str, Any]]:
        """All accounts for the authenticated user (Personal: implied)."""
        return (self._request("GET", "/accounts/all") or {}).get("results", [])

    def authorizations(self) -> list[dict[str, Any]]:
        return self._request("GET", "/authorizations") or []

    def account_details(self, account_id: str) -> dict[str, Any]:
        # `/accounts/{id}` is 410 Gone for accounts created after 2026-05-11.
        return self._request("GET", f"/accounts/{account_id}/details")

    def positions(self, account_id: str) -> dict[str, Any]:
        # `/accounts/{id}/positions` is 410 Gone; `/positions/all` is live.
        return self._request("GET", f"/accounts/{account_id}/positions/all")

    def balances(self, account_id: str) -> list[dict[str, Any]]:
        return self._request("GET", f"/accounts/{account_id}/balances") or []

    def transactions(
        self,
        account_id: str,
        *,
        offset: int = 0,
        limit: int = 1000,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"offset": offset, "limit": limit}
        if start_date:
            params["startDate"] = start_date
        if end_date:
            params["endDate"] = end_date
        return self._request(
            "GET",
            f"/accounts/{account_id}/transactions",
            params=params,
        )

    def login_link(
        self,
        custom_redirect: str,
        *,
        broker: str | None = None,
        reconnect: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "connectionType": "read",
            "customRedirect": custom_redirect,
        }
        if broker:
            body["broker"] = broker
        if reconnect:
            # The vendor requires a UUID-shaped authorization id for reconnects;
            # a boolean is rejected with 400 ("Invalid reconnect id format").
            body["reconnect"] = reconnect
        return self._request("POST", "/snapTrade/login", body=body)

    def remove_authorization(self, authorization_id: str) -> Any:
        # Live vendor endpoint is ``DELETE /connection/{id}`` where the id is the
        # brokerage authorization id. ``DELETE /authorizations/{id}`` answers 410
        # Gone, the same retirement that took ``/accounts`` and ``/positions``.
        # The call is asynchronous: a 200 means the deletion was *queued*, and
        # the ``CONNECTION_DELETED`` webhook is the completion signal.
        return self._request("DELETE", f"/connection/{authorization_id}")
