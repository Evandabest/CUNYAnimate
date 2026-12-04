"""In-memory account scope (contract: account-scope activate / invalidate)."""

from __future__ import annotations

import hmac
import threading


class ScopeStore:
    """Active account scopes, keyed by account_id. Never persisted."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tokens: dict[str, str] = {}

    def activate(self, account_id: str, scope_token: str) -> None:
        with self._lock:
            self._tokens[account_id] = scope_token

    def invalidate(self, account_id: str) -> None:
        with self._lock:
            self._tokens.pop(account_id, None)

    def account_for(self, scope_token: str) -> str | None:
        """Return the account that owns an active token, or None."""
        if not scope_token:
            return None
        with self._lock:
            items = list(self._tokens.items())
        found = None
        for account_id, token in items:
            if hmac.compare_digest(token.encode("utf-8"), scope_token.encode("utf-8")):
                found = account_id
        return found

    def is_active(self, account_id: str) -> bool:
        with self._lock:
            return account_id in self._tokens

    def active_accounts(self) -> list[str]:
        with self._lock:
            return sorted(self._tokens)
