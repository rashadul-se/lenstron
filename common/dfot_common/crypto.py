"""Envelope encryption for data at rest.

One master secret is stretched (HKDF) into a separate key per purpose, so a flaw in one use cannot expose another.
Records use AES-256-GCM, and the record's identity (for example "doc:my-slug") is bound in as associated data: a
ciphertext copied onto a different row fails to open. Old master secrets can be listed for key rotation."""
from __future__ import annotations

import hashlib
import hmac
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


class VaultError(Exception):
    pass


class Vault:
    VERSION = b"\x01"
    PURPOSES = ("doc", "head", "vector", "pii", "blind")

    def __init__(self, master: str, previous: tuple = ()):
        for secret in (master, *previous):
            if len(secret.encode()) < 32:
                raise VaultError("secrets must be at least 32 characters long")
        self._rings = [self._derive(s) for s in (master, *previous)]

    @staticmethod
    def _derive(secret: str) -> dict:
        return {p: HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=f"dfot:{p}".encode()).derive(secret.encode())
                for p in Vault.PURPOSES}

    def seal(self, purpose: str, data: bytes, aad: str) -> bytes:
        nonce = os.urandom(12)
        return self.VERSION + nonce + AESGCM(self._rings[0][purpose]).encrypt(nonce, data, aad.encode())

    def open(self, purpose: str, blob: bytes, aad: str) -> bytes:
        if not blob or blob[:1] != self.VERSION or len(blob) < 29:
            raise VaultError("unreadable record")
        nonce, body = blob[1:13], blob[13:]
        for ring in self._rings:
            try:
                return AESGCM(ring[purpose]).decrypt(nonce, body, aad.encode())
            except InvalidTag:
                continue
        raise VaultError("record failed authentication")

    def blind(self, text: str) -> list:
        """Searchable fingerprints of a value (current key first, then old keys) so encrypted emails can still be looked up."""
        norm = text.strip().lower().encode()
        return [hmac.new(r["blind"], norm, hashlib.sha256).hexdigest() for r in self._rings]
