"""The web tier's only door to the business logic. It never talks to the storage service."""
from __future__ import annotations

from dfot_common.transport import SignedClient, UpstreamError


class NotFound(Exception):
    pass


class Rejected(Exception):
    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


class CoreDown(Exception):
    pass


class CoreClient:
    def __init__(self, client: SignedClient):
        self._c = client

    def _json(self, method, path, payload=None, params=None, token=None, ok=(200, 201)):
        headers = {"Authorization": f"Bearer {token}"} if token else None
        try:
            status, data = self._c.json(method, path, payload, params, headers)
        except UpstreamError as e:
            raise CoreDown(str(e)) from e
        if status == 404:
            raise NotFound()
        if status not in ok:
            raise Rejected((data or {}).get("error", "request refused"), status)
        return data

    # public
    def meta(self):
        return self._json("GET", "/v1/public/meta")

    def home(self):
        return self._json("GET", "/v1/public/home")

    def section(self, name, page=1):
        return self._json("GET", f"/v1/public/section/{name}", params={"page": page})

    def article(self, slug):
        return self._json("GET", f"/v1/public/article/{slug}")

    def search(self, q):
        return self._json("GET", "/v1/public/search", params={"q": q})["hits"]

    # staff
    def login(self, email, password):
        return self._json("POST", "/v1/staff/login", {"email": email, "password": password})

    def queue(self, token):
        return self._json("GET", "/v1/staff/queue", token=token)["items"]

    def staff_article(self, token, slug):
        return self._json("GET", f"/v1/staff/article/{slug}", token=token)

    def submit(self, token, fields, draft=False):
        return self._json("POST", "/v1/staff/articles", fields, params={"draft": 1} if draft else None, token=token)["slug"]

    def submit_xml(self, token, xml: str, draft=False):
        headers = {"Authorization": f"Bearer {token}"}
        try:
            status, data = self._c.request("POST", "/v1/staff/articles", {"draft": 1} if draft else None, xml.encode(), "application/xml", headers)
        except UpstreamError as e:
            raise CoreDown(str(e)) from e
        import json
        body = json.loads(data or b"{}")
        if status != 201:
            raise Rejected(body.get("error", "request refused"), status)
        return body["slug"]

    def move(self, token, slug, target):
        return self._json("POST", f"/v1/staff/articles/{slug}/{target}", token=token)["status"]

    def stats(self, token):
        return self._json("GET", "/v1/staff/stats", token=token)

    def audit(self, token):
        return self._json("GET", "/v1/staff/audit", token=token)["items"]

    def users(self, token):
        return self._json("GET", "/v1/staff/users", token=token)

    def create_user(self, token, email, name, password, role):
        return self._json("POST", "/v1/staff/users", {"email": email, "name": name, "password": password, "role": role}, token=token)["id"]

    def deactivate(self, token, uid):
        self._json("POST", f"/v1/staff/users/{int(uid)}/deactivate", token=token)

    def erase(self, token, uid):
        self._json("DELETE", f"/v1/staff/users/{int(uid)}", token=token)
