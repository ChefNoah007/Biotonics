"""Single-user authentication: one app password → signed, expiring bearer token."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import time

TOKEN_DAYS = 90


class Auth:
    def __init__(self, password: str | None, secret: str | None = None) -> None:
        self.password = password
        self.secret = (secret or os.environ.get("APP_SECRET") or (password or "") + "::botanical").encode()
        self._failures: list[float] = []

    @property
    def enabled(self) -> bool:
        return bool(self.password)

    def login(self, password: str) -> str | None:
        now = time.time()
        self._failures = [t for t in self._failures if now - t < 600]
        if len(self._failures) >= 10:
            return None  # simple brute-force brake: 10 failures per 10 minutes
        if not self.password or not hmac.compare_digest(password.encode(), self.password.encode()):
            self._failures.append(now)
            return None
        return self.issue()

    def issue(self) -> str:
        payload = f"{int(time.time()) + TOKEN_DAYS * 86400}.{secrets.token_hex(8)}"
        sig = hmac.new(self.secret, payload.encode(), hashlib.sha256).digest()
        return base64.urlsafe_b64encode(payload.encode()).decode() + "." + base64.urlsafe_b64encode(sig).decode()

    def verify(self, token: str | None) -> bool:
        if not self.enabled:
            return True
        if not token or "." not in token:
            return False
        try:
            p64 = token.rsplit(".", 1)[0]
            payload = base64.urlsafe_b64decode(p64.encode()).decode()
        except (ValueError, UnicodeDecodeError):
            return False
        # Compare the exact encoded strings: base64 decoding is lenient (it ignores data after the padding),
        # so comparing decoded bytes would accept tampered tokens such as `token + "x"`.
        expected = hmac.new(self.secret, payload.encode(), hashlib.sha256).digest()
        expected_token = base64.urlsafe_b64encode(payload.encode()).decode() + "." + base64.urlsafe_b64encode(expected).decode()
        if not hmac.compare_digest(token.encode(), expected_token.encode()):
            return False
        try:
            return int(payload.split(".", 1)[0]) > time.time()
        except ValueError:
            return False
