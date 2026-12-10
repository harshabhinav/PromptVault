"""Vercel serverless entrypoint for the FastAPI backend.

Vercel's Python runtime discovers a module-level `app` object and wraps it
as a serverless handler. The real backend lives under `backend/`, so we add
that to `sys.path` and re-export its `app`.

Local dev still runs `uvicorn app.main:app` from inside `backend/` and
never touches this file.
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND = os.path.abspath(os.path.join(_HERE, "..", "backend"))
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.main import app  # noqa: E402,F401
