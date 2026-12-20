"""Local-only Agent fixture, independent of the server's verification code."""

import json
import time
from hashlib import sha256
from uuid import uuid4

import jwt


def signed_meta(
    secret,
    audience,
    *,
    subject="u1",
    kind="user",
    app="agent",
    scopes=("read",),
    operation=None,
    tool=None,
    arguments=None,
    delegation=None,
    confirmation=None,
):
    now = int(time.time())
    base = dict(
        iss="agent-service-template", aud=audience, sub=subject, app=app, iat=now, exp=now + 120
    )
    claims = dict(base, typ="delegation", sub_type=kind, scope=list(scopes))
    meta = {"app/delegation": jwt.encode(claims | (delegation or {}), secret, algorithm="HS256")}
    if operation is not None:
        meta["app/operation_id"] = operation
    if tool:
        raw = json.dumps(
            arguments or {},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        proof = dict(
            base,
            typ="confirmation",
            tool=tool,
            decision="approved",
            operation_id=operation,
            args_digest="sha256:" + sha256(raw.encode()).hexdigest(),
            jti=uuid4().hex,
        )
        meta["app/confirmation"] = jwt.encode(
            proof | (confirmation or {}), secret, algorithm="HS256"
        )
    return meta


def equipment_meta(secret, **kwargs):
    scopes = (
        "equipment.status",
        "equipment.alarms",
        "equipment.acknowledge_alarm",
        "equipment.get_operation_receipt",
    )
    return signed_meta(secret, "equipment", scopes=scopes, **kwargs)
