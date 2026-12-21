"""Rules for images, polls and importing a story from a web address."""
import base64, hashlib, hmac, http.client, ipaddress, socket, ssl
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from flask import g, jsonify, request
from .domain.policy import PolicyError

MAGIC = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"RIFF": "image/webp"}

def fetch(url, hops=3):
    """HTTPS only, public addresses only, connected to the very address that was checked."""
    u = urlsplit(url)
    if u.scheme != "https" or not u.hostname or u.port not in (None, 443):
        raise PolicyError("use an https:// address")
    try:
        ips = [a[4][0] for a in socket.getaddrinfo(u.hostname, 443, type=socket.SOCK_STREAM)]
        if not ips or not all(ipaddress.ip_address(i).is_global for i in ips):
            raise PolicyError("that address is not allowed")
        conn = http.client.HTTPSConnection(u.hostname, timeout=8)
        conn.sock = ssl.create_default_context().wrap_socket(socket.create_connection((ips[0], 443), 8), server_hostname=u.hostname)
        conn.request("GET", (u.path or "/") + (f"?{u.query}" if u.query else ""), headers={"User-Agent": "dfot-import", "Accept": "text/html"})
        r = conn.getresponse()
        if r.status in (301, 302, 303, 307, 308) and hops:
            return fetch(urljoin(url, r.headers.get("Location", "")), hops - 1)
        if r.status != 200 or "html" not in r.headers.get("Content-Type", ""):
            raise PolicyError(f"the page could not be read (status {r.status})")
        return r.read(2_000_000).decode(r.headers.get_content_charset() or "utf-8", "replace")
    except (OSError, http.client.HTTPException, ValueError, LookupError) as e:
        raise PolicyError("the page could not be reached") from e

class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta, self.paras, self.cur, self.skip = {}, [], None, 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            self.meta[a.get("property") or a.get("name")] = a.get("content") or ""
        elif tag in ("script", "style", "nav", "footer", "aside"):
            self.skip += 1
        elif tag in ("p", "title", "h1"):
            self.cur = [tag, ""]

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "footer", "aside"):
            self.skip = max(0, self.skip - 1)
        elif self.cur and tag == self.cur[0]:
            text = " ".join(self.cur[1].split())
            if tag == "p" and len(text) > 40:
                self.paras.append(text)
            elif tag != "p":
                self.meta.setdefault(tag, text)
            self.cur = None

    def handle_data(self, data):
        if self.cur and not self.skip:
            self.cur[1] += data

def register(app, client, store, news, staff, secret):
    def call(method, path, payload=None):
        status, data = client.json(method, path, payload, None)
        if status == 404:
            return None
        if status >= 300:
            raise PolicyError("could not save or read that")
        return data

    def published(slug):
        rec = store.get_article(slug)
        return bool(rec) and rec["status"] == "published"

    @app.post("/v1/staff/import")
    @staff
    def import_url():
        news._require(g.actor, "submit")
        url = str(request.get_json(force=True).get("url", "")).strip()
        p = Page()
        p.feed(fetch(url))
        m = p.meta
        return jsonify(headline=(m.get("og:title") or m.get("h1") or m.get("title", ""))[:160],
                       abstract=(m.get("og:description") or m.get("description", ""))[:600],
                       body="\n\n".join(p.paras)[:50_000], source=url)

    @app.route("/v1/staff/extras/<slug>", methods=["GET", "POST"])
    @staff
    def staff_extras(slug):
        news._require(g.actor, "submit")
        x = call("GET", f"/v1/extras/{slug}")
        if not store.get_article(slug):
            raise PolicyError("no such story")
        if x["owner"] not in (None, g.actor["uid"]) and g.actor["role"] not in ("editor", "admin"):
            raise PermissionError("only the author or an editor can change this")
        if request.method == "GET":
            return jsonify(x)
        d, out = request.get_json(force=True), {"owner": g.actor["uid"]}
        if d.get("question"):
            opts = [o.strip()[:80] for o in d.get("options", []) if o.strip()]
            if not 2 <= len(opts) <= 6:
                raise PolicyError("a poll needs 2 to 6 options")
            out["poll"] = {"question": str(d["question"])[:200], "options": opts}
        if d.get("data"):
            raw = base64.b64decode(d["data"])
            mime = next((t for k, t in MAGIC.items() if raw.startswith(k)), None)
            if not mime or len(raw) > 600_000 or len(x["images"]) >= 6:
                raise PolicyError("up to 6 JPEG, PNG or WebP images, 600 KB each")
            out["image"] = {"mime": mime, "data": d["data"], "caption": str(d.get("caption", ""))[:200]}
        if d.get("remove"):
            out["remove"] = str(d["remove"])
        call("POST", f"/v1/extras/{slug}", out)
        return jsonify(ok=True)

    @app.get("/v1/public/extras/<slug>")
    def public_extras(slug):
        x = call("GET", f"/v1/extras/{slug}") if published(slug) else None
        return jsonify(images=x["images"], poll=x["poll"]) if x else (jsonify(error="not found"), 404)

    @app.get("/v1/public/media/<slug>/<mid>")
    def public_media(slug, mid):
        x = call("GET", f"/v1/media/{slug}/{mid}") if published(slug) else None
        return jsonify(x) if x else (jsonify(error="not found"), 404)

    @app.post("/v1/public/vote/<slug>")
    def vote(slug):
        d = request.get_json(force=True)
        x = call("GET", f"/v1/extras/{slug}") if published(slug) else None
        if not x or not x["poll"] or not 0 <= int(d.get("choice", -1)) < len(x["poll"]["options"]):
            raise PolicyError("choose one of the options")
        voter = hmac.new(secret.encode(), f"{slug}|{d.get('ip')}".encode(), hashlib.sha256).hexdigest()
        call("POST", f"/v1/extras/{slug}", {"owner": x["owner"], "voter": voter, "choice": int(d["choice"])})
        return jsonify(ok=True)
