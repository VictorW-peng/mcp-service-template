"""Domain-separated pseudonyms, constructed only at the verified access boundary."""

import hmac
import json
import logging
import secrets

from app.observability.correlation import IDENTIFIER

_LOCAL_KEY = secrets.token_bytes(32)
_LOCAL_ID = "temporary-" + secrets.token_hex(8)


class AuditKey:
    def __init__(self, settings):
        secret = settings.observability_audit_hmac_secret
        if secret is None:
            from app.core.config import is_loopback

            if settings.app_env != "local" or not is_loopback(settings.server_host):
                raise ValueError("OBSERVABILITY_AUDIT_HMAC_SECRET required")
            logging.getLogger("app.security").warning("temporary_audit_key_changes_on_restart")
            self._key, self.key_id = _LOCAL_KEY, _LOCAL_ID
        else:
            self._key = secret.get_secret_value().encode()
            self.key_id = settings.observability_audit_hmac_key_id

    def references(self, application: str, kind: str, subject: str, operation: str | None):
        def digest(domain, *suffix):
            data = json.dumps([domain, application, kind, subject, *suffix], separators=(",", ":"))
            return "hmac-sha256:" + hmac.digest(self._key, data.encode(), "sha256").hex()

        return (
            application if IDENTIFIER.fullmatch(application) else None,
            digest("subject"),
            digest("operation", operation) if operation else None,
            self.key_id,
        )
