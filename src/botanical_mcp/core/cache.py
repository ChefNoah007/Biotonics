"""Optional persistent cache backed by SQLite.

Values are stored as JSON text only – no pickle, so reading the cache can never execute code.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any


class Cache:
    def __init__(self, path: Path | None, enabled: bool = True) -> None:
        self.enabled = enabled and path is not None
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None
        if self.enabled and path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(path), check_same_thread=False)
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value TEXT NOT NULL, expires REAL NOT NULL)"
            )
            self._conn.commit()

    def get(self, key: str) -> Any | None:
        if not self._conn:
            return None
        with self._lock:
            row = self._conn.execute("SELECT value, expires FROM cache WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        value, expires = row
        if expires < time.time():
            self.delete(key)
            return None
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            self.delete(key)
            return None

    def set(self, key: str, value: Any, ttl_seconds: float) -> None:
        if not self._conn:
            return
        payload = json.dumps(value, ensure_ascii=False, default=str)
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO cache (key, value, expires) VALUES (?, ?, ?)",
                (key, payload, time.time() + ttl_seconds),
            )
            self._conn.commit()

    def delete(self, key: str) -> None:
        if not self._conn:
            return
        with self._lock:
            self._conn.execute("DELETE FROM cache WHERE key = ?", (key,))
            self._conn.commit()

    def purge_expired(self) -> int:
        if not self._conn:
            return 0
        with self._lock:
            cur = self._conn.execute("DELETE FROM cache WHERE expires < ?", (time.time(),))
            self._conn.commit()
            return cur.rowcount

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None
