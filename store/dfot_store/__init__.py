"""Storage service: the only code that touches the SQLite file. Everything stored is encrypted; callers speak a signed JSON API."""
from .api import create_app

__all__ = ["create_app"]
