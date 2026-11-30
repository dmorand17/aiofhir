"""Access tokens and refresh."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from aiofhir.errors import AuthExpired, TokenPersistError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TokenSet:
    access_token: str
    refresh_token: str | None
    expires_at: datetime
    scope: str
    patient: str | None
    encounter: str | None
    need_patient_banner: bool | None
    id_token: str | None
    fhir_user: str | None

    def __repr__(self) -> str:
        return f"TokenSet(patient={self.patient!r}, expires_at={self.expires_at!r})"

    def to_dict(self) -> dict[str, Any]:
        return {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "expires_at": self.expires_at.isoformat(),
            "scope": self.scope,
            "patient": self.patient,
            "encounter": self.encounter,
            "need_patient_banner": self.need_patient_banner,
            "id_token": self.id_token,
            "fhir_user": self.fhir_user,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TokenSet:
        banner = data.get("need_patient_banner")
        return cls(
            access_token=str(data["access_token"]),
            refresh_token=_optional_str(data.get("refresh_token")),
            expires_at=_aware(datetime.fromisoformat(str(data["expires_at"]))),
            scope=str(data.get("scope") or ""),
            patient=_optional_str(data.get("patient")),
            encounter=_optional_str(data.get("encounter")),
            need_patient_banner=banner if isinstance(banner, bool) else None,
            id_token=_optional_str(data.get("id_token")),
            fhir_user=_optional_str(data.get("fhir_user")),
        )


class RefreshExchanger(Protocol):
    async def exchange_refresh(
        self,
        refresh_token: str,
        scope: str,
        previous: TokenSet | None = None,
    ) -> TokenSet: ...


class RefreshingToken:
    """Hands out an access token, refreshing 60 seconds early under one lock."""

    def __init__(
        self,
        smart: RefreshExchanger,
        tokens: TokenSet,
        on_refresh: Callable[[TokenSet], Awaitable[None]] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._smart = smart
        self._tokens = tokens
        self._on_refresh = on_refresh
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = asyncio.Lock()

    async def get(self) -> str:
        if not self._expiring():
            return self._tokens.access_token
        async with self._lock:
            if not self._expiring():
                return self._tokens.access_token
            await self._refresh_locked()
        return self._tokens.access_token

    async def refresh(self, stale: str | None = None) -> str:
        """Force a refresh. Pass the token that was rejected as `stale`.

        When several requests get a 401 for the same token, only the first one
        refreshes; the rest see the token already changed and reuse it.
        """
        async with self._lock:
            if stale is not None and stale != self._tokens.access_token:
                return self._tokens.access_token
            await self._refresh_locked()
        return self._tokens.access_token

    @property
    def tokens(self) -> TokenSet:
        return self._tokens

    def _expiring(self) -> bool:
        return self._tokens.expires_at <= self._clock() + timedelta(seconds=60)

    async def _refresh_locked(self) -> None:
        if not self._tokens.refresh_token:
            raise AuthExpired()
        logger.info("access token expires within 60s; refreshing")
        refreshed = await self._smart.exchange_refresh(
            self._tokens.refresh_token,
            self._tokens.scope,
            self._tokens,
        )
        if self._on_refresh is not None:
            # Save first, then switch: a set the app could not save must not be the
            # only copy, and the old refresh token may already be retired.
            try:
                await self._on_refresh(refreshed)
            except Exception as exc:
                raise TokenPersistError(refreshed) from exc
        self._tokens = refreshed


class ClientCredentialsRequester(Protocol):
    async def client_credentials(self, scope: str | None = None) -> TokenSet: ...


class ClientCredentialsToken:
    """Hands out a SMART Backend Services token, requesting a new one when it is due.

    A `client_credentials` token has no refresh token, so a new token is
    requested 60 seconds before expiry, and once after a 401. One lock keeps
    concurrent callers to one request.
    """

    def __init__(
        self,
        smart: ClientCredentialsRequester,
        scope: str | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._smart = smart
        self._scope = scope
        self._clock = clock or (lambda: datetime.now(UTC))
        self._tokens: TokenSet | None = None
        self._lock = asyncio.Lock()

    @property
    def tokens(self) -> TokenSet | None:
        """The current token set, or None before the first `get()`."""
        return self._tokens

    async def get(self) -> str:
        if not self._due():
            assert self._tokens is not None
            return self._tokens.access_token
        async with self._lock:
            if self._due():
                await self._request()
            assert self._tokens is not None
            return self._tokens.access_token

    async def refresh(self, stale: str | None = None) -> str:
        """Request a new token. Pass the rejected token as `stale` (see RefreshingToken)."""
        async with self._lock:
            current = self._tokens
            if current is None or stale is None or stale == current.access_token:
                await self._request()
            assert self._tokens is not None
            return self._tokens.access_token

    def _due(self) -> bool:
        tokens = self._tokens
        return tokens is None or tokens.expires_at <= self._clock() + timedelta(seconds=60)

    async def _request(self) -> None:
        logger.info("requesting a client_credentials token")
        self._tokens = await self._smart.client_credentials(self._scope)


def fhir_user_from_id_token(id_token: str | None) -> str | None:
    """Read the fhirUser claim without verifying the signature."""
    if not id_token or id_token.count(".") < 2:
        return None
    payload_b64 = id_token.split(".")[1]
    padding = "=" * (-len(payload_b64) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(payload_b64 + padding))
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    fhir_user = payload.get("fhirUser")
    return fhir_user if isinstance(fhir_user, str) else None


def _aware(value: datetime) -> datetime:
    """Treat a stored timestamp without a zone as UTC."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _optional_str(value: object) -> str | None:
    return value if isinstance(value, str) else None
