import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for part in ("common", "store", "core", "web"):
    sys.path.insert(0, str(ROOT / part))
os.environ.setdefault("STORE_INDEX_REFRESH", "0")
os.environ.setdefault("SECURE_COOKIES", "1")
