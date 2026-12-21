"""The only door from the business logic to the storage service."""
from __future__ import annotations

import base64

from dfot_common.transport import SignedClient


class StoreError(RuntimeError):
    pass


class StoreGateway:
    def __init__(self, client: SignedClient):
        self._c = client

    def _call(self, method, path, payload=None, params=None, ok=(200, 201), missing=False):
        status, data = self._c.json(method, path, payload, params)
        if missing and status == 404:
            return None
        if status not in ok:
            raise StoreError(f"storage answered {status}")
        return data

    # articles
    def put_article(self, slug, *, section, status, published_at, words, xml, head, vector: bytes | None):
        body = {"section": section, "status": status, "published_at": published_at, "words": words, "xml": xml, "head": head}
        if vector is not None:
            body["vector_b64"] = base64.b64encode(vector).decode()
        self._call("PUT", f"/v1/articles/{slug}", body)

    def get_article(self, slug):
        return self._call("GET", f"/v1/articles/{slug}", missing=True)

    def list_articles(self, statuses, section=None, limit=20, offset=0):
        params = {"status": ",".join(statuses), "limit": limit, "offset": offset}
        if section:
            params["section"] = section
        return self._call("GET", "/v1/articles", params=params)

    def similar(self, wire_vector: bytes, k: int, exclude: str | None):
        body = {"vector_b64": base64.b64encode(wire_vector).decode(), "k": k, "exclude": exclude}
        return self._call("POST", "/v1/vectors/search", body)["hits"]

    # users
    def create_user(self, email, name, pw_hash, role):
        return self._call("POST", "/v1/users", {"email": email, "name": name, "pw_hash": pw_hash, "role": role}, ok=(201,))["id"]

    def find_user(self, email):
        return self._call("POST", "/v1/users/lookup", {"email": email}, missing=True)

    def get_user(self, uid):
        return self._call("GET", f"/v1/users/{int(uid)}", missing=True)

    def list_users(self, limit=50, offset=0):
        return self._call("GET", "/v1/users", params={"limit": limit, "offset": offset})

    def update_user(self, uid, **fields):
        return self._call("PATCH", f"/v1/users/{int(uid)}", fields, missing=True) is not None

    def erase_user(self, uid):
        return self._call("DELETE", f"/v1/users/{int(uid)}", missing=True) is not None

    # audit and stats
    def audit(self, actor, action, target=None, ok=True):
        self._call("POST", "/v1/audit", {"actor": actor, "action": action, "target": target, "ok": ok}, ok=(201,))

    def audit_recent(self, limit=50):
        return self._call("GET", "/v1/audit", params={"limit": limit})["items"]

    def stats(self):
        return self._call("GET", "/v1/stats")
