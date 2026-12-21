"""Signed HTTP client for calling another service. The transport can be swapped for tests."""
from __future__ import annotations

import json
import time
from urllib.parse import urlencode

import requests
from requests.adapters import HTTPAdapter

from .signing import ServiceSigner


class UpstreamError(RuntimeError):
    pass


class SignedClient:
    def __init__(self, base_url: str, signer: ServiceSigner, timeout=(2, 10), transport=None, pool: int = 32):
        self._base, self._signer, self._timeout, self._transport = base_url.rstrip("/"), signer, timeout, transport
        self._session = None
        if transport is None:
            self._session = requests.Session()
            self._session.mount("http://", HTTPAdapter(pool_connections=4, pool_maxsize=pool))
            self._session.mount("https://", HTTPAdapter(pool_connections=4, pool_maxsize=pool))

    def _send(self, method, target, body, headers):
        if self._transport:
            return self._transport(method, target, body, headers)
        r = self._session.request(method, self._base + target, data=body, headers=headers, timeout=self._timeout)
        return r.status_code, r.content

    def request(self, method: str, path: str, params: dict | None = None, body: bytes = b"", content_type: str = "application/json",
                headers: dict | None = None) -> tuple:
        target = path + ("?" + urlencode(sorted(params.items())) if params else "")
        last = None
        for attempt in range(2 if method == "GET" else 1):          # one quick retry for reads only
            hdrs = {**(headers or {}), **self._signer.sign(method, target, body), "Content-Type": content_type}
            try:
                status, data = self._send(method, target, body, hdrs)
            except requests.RequestException as e:
                last = e
                time.sleep(0.05)
                continue
            if status >= 500:
                raise UpstreamError(f"upstream answered {status}")
            return status, data
        raise UpstreamError("upstream is unreachable") from last

    def json(self, method: str, path: str, payload=None, params: dict | None = None, headers: dict | None = None) -> tuple:
        body = json.dumps(payload, separators=(",", ":")).encode() if payload is not None else b""
        status, data = self.request(method, path, params, body, "application/json", headers)
        try:
            return status, (json.loads(data) if data else {})
        except ValueError:
            raise UpstreamError("upstream sent an unreadable answer") from None
