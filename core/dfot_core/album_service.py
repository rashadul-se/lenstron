"""Photo journalism for a report: an album of at most five photos with labels, colour-psychology captions, provenance and rights, a link board,
milestones and a summary. The album is working material: its photos are never committed to the report's history, and submitting the report deletes it for good.

Uploaded pictures are checked by content, limited in size and pixels, and rewritten without their embedded metadata (camera, GPS) which can identify a source;
only the date taken and a "had location data" note are kept, as verification clues."""
from __future__ import annotations

import base64
import io
import re
import secrets

from PIL import Image

from dfot_common import report_choices as rc

from .domain import album, colour, stages
from .domain.policy import PolicyError
from .mapping import photoboard
from .report_service import MID, ReportService, now, sniff

Image.MAX_IMAGE_PIXELS = 25_000_000                   # refuse decompression bombs
MAX_BYTES, MAX_CLEAN = 600_000, 750_000
FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
PID = MID


class AlbumService:
    def __init__(self, reports: ReportService):
        self._r = reports
        reports.on_album_purge = self.purge_for

    # ---------- reading ----------
    def _photos(self, rid: str) -> list:
        return self._r.gw.call("GET", f"/v1/reports/{rid}/album")["items"]

    def _info(self, rid: str) -> dict:
        return self._r.gw.call("GET", f"/v1/reports/{rid}/album-info")["data"]

    def view(self, actor: dict, rid: str) -> dict:
        r = self._r.load(actor, rid)
        photos = [{"id": p["id"], "pos": p["pos"], "n": i, "mime": p["mime"], "size": p["size"], **p["meta"]} for i, p in enumerate(self._photos(rid), 1)]
        info = self._info(rid) or album.clean_info({})
        info.setdefault("custom_audiences", [])
        board = photoboard.build(photos)
        stage = stages.current(r["work"])
        return {"id": rid, "photos": photos, "info": info, "board": board, "milestones": album.milestones(photos, info, board), "limit": rc.PHOTO_LIMIT, "stage": stage,
                "pass": {"first": 1, "second": 2}.get(stage, 3), "editable": r["state"] in ("draft", "changes") and (r["owner"] == actor["uid"] or self._r.coedit_ok(actor, r)),
                "purged": r["meta"].get("album_purged"), "audiences": [*rc.AUDIENCES, *info["custom_audiences"]], "mine": r["owner"] == actor["uid"]}

    def image(self, actor: dict, rid: str, pid: str) -> dict:
        self._r.load(actor, rid)
        if not PID.match(pid or ""):
            raise PolicyError("no such photo")
        got = self._r.gw.call("GET", f"/v1/reports/{rid}/album/{pid}", missing=True)
        if not got:
            raise PolicyError("no such photo")
        return got

    # ---------- changing ----------
    def add(self, actor: dict, rid: str, name: str, raw: bytes) -> str:
        self._r.load(actor, rid, write=True, coedit=True)
        kind, _ = sniff(raw)
        if kind != "image":
            raise PolicyError("the album takes pictures only: JPEG, PNG or WebP")
        if len(raw) > MAX_BYTES:
            raise PolicyError(f"a photo can be at most {MAX_BYTES // 1000} KB here")
        if len(self._photos(rid)) >= rc.PHOTO_LIMIT:
            raise PolicyError(f"the album holds at most {rc.PHOTO_LIMIT} photos: remove one first")
        try:
            with Image.open(io.BytesIO(raw)) as im:
                fmt = im.format
                if fmt not in FORMATS:
                    raise PolicyError("the album takes JPEG, PNG or WebP pictures")
                im.load()
                taken, gps = self._exif(im)
                clean = io.BytesIO()
                if fmt == "JPEG":
                    im.convert("RGB").save(clean, "JPEG", quality=85, optimize=True)
                elif fmt == "PNG":
                    im.save(clean, "PNG", optimize=True)
                else:
                    im.save(clean, "WEBP", quality=85)
                small = im.convert("RGB")
                small.thumbnail((48, 48))
                data = small.tobytes()
        except PolicyError:
            raise
        except Exception:
            raise PolicyError("that picture could not be read") from None
        out = clean.getvalue()
        if len(out) > MAX_CLEAN:
            raise PolicyError("this photo is too detailed once cleaned: use a smaller picture")
        c = colour.analyse([tuple(data[i:i + 3]) for i in range(0, len(data) - 2, 3)])
        label = re.sub(r"[_-]+", " ", re.sub(r"\.[A-Za-z0-9]{2,5}$", "", name or ""))[:80].strip() or "Untitled photo"
        meta = album.clean_photo({"label": label, "caption": c["caption"][:240]})
        meta.update(palette=c["palette"], tone=c["tone"], lean=c["lean"], harmony=c["harmony"], suggested=c["caption"][:240], taken=taken, had_gps=gps, size=len(out))
        pid = secrets.token_hex(8)
        self._r.gw.call("POST", f"/v1/reports/{rid}/album", {"id": pid, "mime": FORMATS[fmt], "data": base64.b64encode(out).decode(), "meta": meta}, ok=(201,))
        self._r._audit(actor, "album.add", rid)
        return pid

    @staticmethod
    def _exif(im) -> tuple:
        try:
            ex = im.getexif()
            when = (ex.get_ifd(0x8769).get(0x9003) or ex.get(0x0132) or "")[:19]
            return str(when).replace(":", "-", 2), bool(ex.get_ifd(0x8825))
        except Exception:
            return "", False

    def update(self, actor: dict, rid: str, photos: dict | None = None, info: dict | None = None) -> None:
        self._r.load(actor, rid, write=True, coedit=True)
        current = {p["id"]: p for p in self._photos(rid)}
        for pid, raw in (photos or {}).items():
            if pid not in current or not isinstance(raw, dict):
                continue
            self._r.gw.call("PATCH", f"/v1/reports/{rid}/album/{pid}", {"meta": album.clean_photo(raw, current[pid]["meta"])})
        if info is not None:
            old = self._info(rid)
            new = album.clean_info(info, old)
            if new["key_findings"] != old.get("key_findings"):
                new["carried"] = False                              # changed findings must be carried into the report again
            self._r.gw.call("PUT", f"/v1/reports/{rid}/album-info", {"data": new})
        self._r._audit(actor, "album.update", rid)

    def remove(self, actor: dict, rid: str, pid: str) -> None:
        self._r.load(actor, rid, write=True, coedit=True)
        if not PID.match(pid or ""):
            raise PolicyError("no such photo")
        self._r.gw.call("DELETE", f"/v1/reports/{rid}/album/{pid}")
        self._r._audit(actor, "album.remove", rid)

    def carry(self, actor: dict, rid: str) -> str:
        """Adds the album's findings (words only, never the photos) to the report text of the pass the reporter is in."""
        r = self._r.load(actor, rid, write=True, coedit=True)
        v = self.view(actor, rid)
        if not v["photos"] or len(v["info"].get("key_findings", "")) < 40:
            raise PolicyError("add at least one photo and write the key findings (40 characters or more) first")
        text, w = album.summary(v["photos"], v["info"]), r["work"]
        if not w["progress"]["first"]:
            tab, data, where = "first", {"first": {**w["first"], "finding": (w["first"]["finding"] + "\n\n" + text).strip()}}, "the first-pass finding"
        elif not w["progress"]["second"]:
            tab, data, where = "second", {"body": (w["body"] + "\n\n" + text).strip()}, "the report text"
        else:
            tab, data, where = "third", {"third": {**w["third"], "summary": (w["third"]["summary"] + "\n\n" + text).strip()}}, "the third-pass summary"
        self._r.save_stage(actor, rid, tab, data)
        self._r.gw.call("PUT", f"/v1/reports/{rid}/album-info", {"data": {**v["info"], "carried": True}})
        self._r._audit(actor, "album.carry", rid)
        return f"The album's findings were added to {where}. The photos stay in the album and are deleted when you submit."

    # ---------- deleting for good ----------
    def purge_for(self, r: dict) -> int:
        """Called when the report is submitted. Returns how many photos were deleted."""
        try:
            res = self._r.gw.call("DELETE", f"/v1/reports/{r['id']}/album")
            if res.get("photos"):
                self._r._meta(r, album_purged={"at": now(), "photos": res["photos"]})
            return res.get("photos", 0)
        except Exception:
            return 0
