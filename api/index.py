"""Vercel entry point: exposes the Flask app as `app`."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]  # dinebot (core) and backend packages

from backend.app import create_app  # noqa: E402

app = create_app()
