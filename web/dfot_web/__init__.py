"""Web tier: the public newspaper at / and the staff area at /staff. It renders pages and holds no business rules and no data."""
from .app import create_app

__all__ = ["create_app"]
