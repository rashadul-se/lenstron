#!/usr/bin/env python3
"""Send an XML <submission> payload to the business-logic service from a trusted machine (one that holds SERVICE_SECRET).
    SERVICE_SECRET=... CORE_URL=http://localhost:8002 STAFF_EMAIL=... STAFF_PASSWORD=... python scripts/post_payload.py payloads/submission.sample.xml"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
from _term import paint
from dfot_common.signing import ServiceSigner  # noqa: E402
from dfot_common.transport import SignedClient  # noqa: E402

if len(sys.argv) != 2 or not Path(sys.argv[1]).is_file():
    sys.exit("usage: post_payload.py payloads/submission.sample.xml")
missing = [k for k in ("CORE_URL", "SERVICE_SECRET", "STAFF_EMAIL", "STAFF_PASSWORD") if k not in os.environ]
if missing:
    sys.exit("set these in the environment first: " + ", ".join(missing))
client = SignedClient(os.environ["CORE_URL"], ServiceSigner(os.environ["SERVICE_SECRET"]))
status, data = client.json("POST", "/v1/staff/login", {"email": os.environ["STAFF_EMAIL"], "password": os.environ["STAFF_PASSWORD"]})
if status != 200:
    sys.exit(f"sign-in refused: {data}")
status, body = client.request("POST", "/v1/staff/articles", None, Path(sys.argv[1]).read_bytes(), "application/xml",
                              {"Authorization": "Bearer " + data["token"]})
print((paint("\u2714 accepted", "ok") if status < 300 else paint("\u2716 refused", "bad")) + f" ({status}) " + body.decode())
sys.exit(0 if status < 300 else 1)             # a refused payload is a failure for scripts and CI
