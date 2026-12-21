#!/usr/bin/env python3
"""Send an XML <submission> payload to the business-logic service from a trusted machine (one that holds SERVICE_SECRET).
    SERVICE_SECRET=... CORE_URL=http://localhost:8002 STAFF_EMAIL=... STAFF_PASSWORD=... python scripts/post_payload.py payloads/submission.sample.xml"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
from dfot_common.signing import ServiceSigner  # noqa: E402
from dfot_common.transport import SignedClient  # noqa: E402

client = SignedClient(os.environ["CORE_URL"], ServiceSigner(os.environ["SERVICE_SECRET"]))
status, data = client.json("POST", "/v1/staff/login", {"email": os.environ["STAFF_EMAIL"], "password": os.environ["STAFF_PASSWORD"]})
if status != 200:
    sys.exit(f"sign-in refused: {data}")
status, body = client.request("POST", "/v1/staff/articles", None, Path(sys.argv[1]).read_bytes(), "application/xml",
                              {"Authorization": "Bearer " + data["token"]})
print(status, body.decode())
