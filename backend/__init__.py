"""DineBot web backend (Flask). Serves the frontend and streams chat turns over SSE."""

from .app import create_app

__all__ = ["create_app"]
