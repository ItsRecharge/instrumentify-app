"""WSGI entrypoint for gunicorn.

This explicitly loads app.py to avoid the name collision with the app/ package.
"""

from __future__ import annotations

import importlib.util
import os


_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_APP_PATH = os.path.join(_BASE_DIR, "app.py")

_spec = importlib.util.spec_from_file_location("app_entry", _APP_PATH)
if _spec is None or _spec.loader is None:
    raise RuntimeError("Unable to load app.py for WSGI entrypoint")

_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)

app = _module.app
