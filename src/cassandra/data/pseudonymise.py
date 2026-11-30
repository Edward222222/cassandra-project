"""Keyed pseudonyms for user and job identifiers (GDPR: data minimisation).

The public dataset already replaces usernames with numbers, but those numbers are
the same in every copy of M100 ExaData, so anyone with the dataset could link a
Cassandra record back to the public table. Cassandra therefore re-keys every
identifier with HMAC-SHA256 under a secret key that never enters the repository:

* the same ID always maps to the same pseudonym (so jobs can still be grouped),
* without the key, a pseudonym cannot be reversed or recomputed,
* rotating the key unlinks every stored record from the old pseudonyms.

The key comes from ``CASSANDRA_PSEUDONYM_KEY`` (hex) or, failing that, a key file
in ``.secrets/`` (git-ignored), created with a random 256-bit key on first use.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from pathlib import Path

import pandas as pd

from cassandra import config

KEY_FILE = config.REPO_ROOT / ".secrets" / "pseudonym.key"
_TOKEN_HEX = 16  # 64 bits: collisions are negligible at this scale


class Pseudonymiser:
    def __init__(self, key: bytes):
        if len(key) < 32:
            raise ValueError("pseudonymisation key must be at least 256 bits")
        self._key = key

    @classmethod
    def from_environment(cls, key_file: Path = KEY_FILE) -> Pseudonymiser:
        env = os.environ.get("CASSANDRA_PSEUDONYM_KEY")
        if env:
            return cls(bytes.fromhex(env))
        if not key_file.exists():
            key_file.parent.mkdir(parents=True, exist_ok=True)
            key_file.write_text(secrets.token_hex(32))
            key_file.chmod(0o600)
        return cls(bytes.fromhex(key_file.read_text().strip()))

    def _token(self, kind: str, value) -> str:
        msg = f"{kind}:{value}".encode()
        return hmac.new(self._key, msg, hashlib.sha256).hexdigest()[:_TOKEN_HEX]

    def _series(self, kind: str, prefix: str, values: pd.Series) -> pd.Series:
        cache: dict = {}
        def one(v):
            if pd.isna(v):
                return None
            if v not in cache:
                cache[v] = prefix + self._token(kind, int(v))
            return cache[v]
        return values.map(one)

    def user(self, values: pd.Series) -> pd.Series:
        return self._series("user", "u_", values)

    def job(self, values: pd.Series) -> pd.Series:
        return self._series("job", "j_", values)
