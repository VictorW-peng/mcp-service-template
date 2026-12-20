"""HS256 credentials scoped to one configured issuer and service audience."""

import hashlib
import heapq
import json
import time
from threading import Lock

import jwt

from app.core.config import Settings

from .models import AccessContext, Principal, SubjectKind, nonblank


def arguments_digest(arguments) -> str:
    raw = json.dumps(
        {} if arguments is None else arguments,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return "sha256:" + hashlib.sha256(raw.encode()).hexdigest()


class Credentials:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.spent: dict[str, int] = {}
        self.expiry: list[tuple[int, str]] = []
        self.lock = Lock()

    def _decode(self, token, purpose, ttl):
        cfg = self.settings
        if not nonblank(token) or cfg.mcp_delegation_secret is None:
            raise ValueError
        claims = jwt.decode(
            token,
            cfg.mcp_delegation_secret.get_secret_value(),
            algorithms=["HS256"],
            audience=cfg.app_service_name,
            issuer=cfg.mcp_delegation_issuer,
            leeway=cfg.mcp_access_clock_skew_seconds,
            options={
                "strict_aud": True,
                "require": ["iss", "aud", "sub", "iat", "exp"],
                "verify_iat": False,
                "verify_exp": False,
            },
        )
        issued, expires = claims["iat"], claims["exp"]
        skew = cfg.mcp_access_clock_skew_seconds
        now = time.time()
        if (
            claims["typ"] != purpose
            or type(issued) is not int
            or type(expires) is not int
            or not 0 < expires - issued <= ttl
            or issued > now + skew
            or now >= expires + skew
        ):
            raise ValueError
        return claims

    def verify(self, token: str) -> Principal:
        claims = self._decode(token, "delegation", self.settings.mcp_delegation_max_ttl_seconds)
        if not isinstance(claims["scope"], list):
            raise ValueError
        return Principal(
            SubjectKind(claims["sub_type"]),
            claims["sub"],
            claims["app"],
            frozenset(claims["scope"]),
        )

    def consume(self, token: str, context: AccessContext):
        claims = self._decode(token, "confirmation", self.settings.mcp_confirmation_max_ttl_seconds)
        expected = dict(
            sub=context.principal.subject_id,
            app=context.principal.application_id,
            tool=context.tool_name,
            args_digest=context.args_digest,
            operation_id=context.operation_id,
            decision="approved",
        )
        jti = claims["jti"]
        if not nonblank(jti) or any(claims[k] != v for k, v in expected.items()):
            raise ValueError
        until = claims["exp"] + self.settings.mcp_access_clock_skew_seconds
        # One instance per issuer/audience. Check time again after acquiring the lock.
        with self.lock:
            now = time.time()
            if now >= until or self.spent.get(jti, 0) > now:
                raise ValueError
            while self.expiry and self.expiry[0][0] <= now:
                _, expired = heapq.heappop(self.expiry)
                del self.spent[expired]
            heapq.heappush(self.expiry, (until, jti))
            self.spent[jti] = until
