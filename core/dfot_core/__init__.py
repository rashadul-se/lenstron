"""Business-logic service. It owns every rule (who may do what, how stories are analysed, how they are published)
and talks to the storage service through a narrow gateway. It never touches the database file."""
from .api import create_app

__all__ = ["create_app"]
