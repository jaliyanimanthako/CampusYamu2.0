"""CampusYamu admin HTTP API (FastAPI): the yearly handbook update, its review, editions and usage.
Separate from the student API (campusyamu.api); see campusyamu.admin_api.app for the endpoints."""

from .app import create_app

__all__ = ["create_app"]
