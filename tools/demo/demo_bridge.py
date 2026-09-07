"""In-browser bridge between the service worker and the Flask app.

This file is copied into the demo bundle and executed inside Pyodide after the
bundle is unpacked at /app. It stubs the pieces that need a network or threads,
imports the real app, and exposes ``handle_request`` which turns a browser
request into a WSGI call and back. A cookie jar lives here because a service
worker cannot set cookies on responses it fabricates.

Globals injected by worker.js before this runs: DEMO_MOUNT (e.g. "/demo/app"),
DEMO_ORIGIN (e.g. "https://instrumentify.org").
"""
from __future__ import annotations

import importlib.util
import io
import os
import re
import sys
import threading
import types
from http.cookies import SimpleCookie
from urllib.parse import urlencode, urlsplit

MOUNT = globals().get("DEMO_MOUNT", "/demo/app")
ORIGIN = globals().get("DEMO_ORIGIN", "http://localhost")


# --------------------------------------------------------------------------
# Stubs: Google APIs, HTTP clients and threads are not available in the browser.
# --------------------------------------------------------------------------
def _stub(name: str, **attrs) -> types.ModuleType:
    module = types.ModuleType(name)
    module.__dict__.update(attrs)
    sys.modules[name] = module
    return module


def _unavailable(*_args, **_kwargs):
    raise RuntimeError("Google integrations are disabled in the browser demo")


class _Credentials:
    from_service_account_file = classmethod(lambda cls, *a, **k: _unavailable())
    from_service_account_info = classmethod(lambda cls, *a, **k: _unavailable())


class HttpError(Exception):
    pass


_stub("google")
_stub("google.oauth2")
_stub("google.oauth2.service_account", Credentials=_Credentials)
_stub("google.auth")
_stub("google.auth.transport")
_stub("google.auth.transport.requests", AuthorizedSession=_unavailable)
_stub("googleapiclient")
_stub("googleapiclient.discovery", build=_unavailable)
_stub("googleapiclient.errors", HttpError=HttpError)
_stub("googleapiclient.http", MediaIoBaseDownload=_unavailable, MediaIoBaseUpload=_unavailable,
      MediaFileUpload=_unavailable)
_stub("google_auth_httplib2", AuthorizedHttp=_unavailable)
_stub("httplib2", Http=_unavailable)
_stub("gspread", authorize=_unavailable,
      exceptions=types.SimpleNamespace(APIError=Exception, SpreadsheetNotFound=Exception,
                                       WorksheetNotFound=Exception, GSpreadException=Exception))
_stub("pillow_heif", register_heif_opener=lambda *a, **k: None)


class _SyncThread(threading.Thread):
    """Pyodide has no threads; run the target inline and swallow failures."""

    def start(self):  # noqa: D401
        try:
            self.run()
        except Exception as exc:  # pragma: no cover - demo only
            print(f"[demo] background task skipped: {exc}")


class _NoopTimer:
    daemon = False

    def __init__(self, interval, function, args=None, kwargs=None):
        self.function = function

    def start(self):
        return None

    def cancel(self):
        return None

    def is_alive(self):
        return False


threading.Thread = _SyncThread  # type: ignore[misc]
threading.Timer = _NoopTimer  # type: ignore[misc]

# --------------------------------------------------------------------------
# Import the real app (app.py, not the app/ package; same trick as wsgi.py).
# --------------------------------------------------------------------------
os.chdir("/app")
sys.path.insert(0, "/app")
_spec = importlib.util.spec_from_file_location("app_entry", "/app/app.py")
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
flask_app = _module.app

_demo_cfg = {}
if os.path.exists("/app/demo_accounts.json"):
    import json

    with open("/app/demo_accounts.json") as fh:
        _demo_cfg = json.load(fh)

# --------------------------------------------------------------------------
# Google Sheets stand-in: serves the seeded Google Form requests from memory.
# Approval/denial status is still tracked by the app in data/checkout_requests.csv.
# --------------------------------------------------------------------------
class DemoSheets:
    def __init__(self, rows):
        self._rows = {int(r["row_number"]): r for r in rows}
        self.last_error_kind = None
        self.last_error_message = ""

    def _statuses(self):
        from app.models.checkout import CheckoutRequestTracker

        return CheckoutRequestTracker("/app/data/checkout_requests.csv").get_all_statuses()

    def get_checkout_requests(self, instrument_model, include_processed=False, use_cache=True, cache_ttl=300):
        statuses = self._statuses()
        out = []
        for row_number, mapped in sorted(self._rows.items()):
            status = statuses.get(row_number, {}).get("status", "pending")
            if not include_processed and status != "pending":
                continue
            instrument = instrument_model.get_by_uuid(mapped.get("uuid", "")) or {}
            out.append({
                "row_number": row_number, "status": status, **mapped,
                "instrument_brand": instrument.get("brand", "N/A"),
                "instrument_type": instrument.get("instrument_type", "N/A"),
                "instrument_condition": instrument.get("condition", "N/A"),
                "instrument_images": instrument.get("images", ""),
                "instrument_uuid": instrument.get("uuid", ""),
                "instrument_found": bool(instrument),
            })
        return out

    def get_single_request(self, row_number):
        mapped = self._rows.get(int(row_number))
        if not mapped:
            return None
        record = dict(mapped)
        record["status"] = self._statuses().get(int(row_number), {}).get("status", "pending")
        record["row_number"] = int(row_number)
        return record

    def get_renewal_requests(self, *args, **kwargs):
        return []

    def get_single_renewal_request(self, row_number):
        return None

    def invalidate_requests_cache(self):
        return None

    def invalidate_renewal_cache(self):
        return None

    def push_instruments(self, *args, **kwargs):
        return True

    def pull_instruments(self, *args, **kwargs):
        self.last_error_kind = "demo"
        self.last_error_message = "Restoring from Google Sheets is not available in the browser demo"
        return False

    def describe_last_error(self):
        return self.last_error_message


if os.path.exists("/app/demo_requests.json"):
    import json as _json

    with open("/app/demo_requests.json") as fh:
        flask_app.google_sheets = DemoSheets(_json.load(fh))


# --------------------------------------------------------------------------
# Cookie jar
# --------------------------------------------------------------------------
_jar: dict[str, str] = {}


def _absorb_cookies(headers):
    for key, value in headers:
        if key.lower() != "set-cookie":
            continue
        cookie = SimpleCookie()
        try:
            cookie.load(value)
        except Exception:
            continue
        for name, morsel in cookie.items():
            max_age = morsel["max-age"]
            expires = morsel["expires"]
            if (max_age and max_age.strip() in ("0", "-1")) or (expires and "1970" in expires):
                _jar.pop(name, None)
            else:
                _jar[name] = morsel.value


def _cookie_header() -> str:
    return "; ".join(f"{k}={v}" for k, v in _jar.items())


# --------------------------------------------------------------------------
# WSGI call
# --------------------------------------------------------------------------
def _wsgi(method: str, url: str, headers: dict, body: bytes | None):
    parts = urlsplit(url)
    path = parts.path
    if path == MOUNT or path.startswith(MOUNT + "/"):
        path_info = path[len(MOUNT):] or "/"
    else:
        path_info = path
    body = body or b""
    environ = {
        "REQUEST_METHOD": method,
        "SCRIPT_NAME": MOUNT,
        "PATH_INFO": path_info,
        "QUERY_STRING": parts.query,
        "SERVER_NAME": parts.hostname or "localhost",
        "SERVER_PORT": str(parts.port or (443 if parts.scheme == "https" else 80)),
        "SERVER_PROTOCOL": "HTTP/1.1",
        "REMOTE_ADDR": "127.0.0.1",
        "CONTENT_LENGTH": str(len(body)),
        "wsgi.version": (1, 0),
        "wsgi.url_scheme": parts.scheme or "http",
        "wsgi.input": io.BytesIO(body),
        "wsgi.errors": sys.stderr,
        "wsgi.multithread": False,
        "wsgi.multiprocess": False,
        "wsgi.run_once": False,
    }
    for key, value in headers.items():
        upper = key.upper().replace("-", "_")
        if upper == "CONTENT_TYPE":
            environ["CONTENT_TYPE"] = value
        elif upper == "CONTENT_LENGTH":
            continue
        elif upper == "COOKIE":
            continue  # replaced by the jar below
        else:
            environ["HTTP_" + upper] = value
    environ["HTTP_HOST"] = parts.netloc
    cookie = _cookie_header()
    if cookie:
        environ["HTTP_COOKIE"] = cookie

    captured = {}

    def start_response(status, response_headers, exc_info=None):
        captured["status"] = int(status.split(" ", 1)[0])
        captured["headers"] = [(k, v) for k, v in response_headers]

    chunks = flask_app(environ, start_response)
    try:
        data = b"".join(chunks)
    finally:
        close = getattr(chunks, "close", None)
        if close:
            close()
    _absorb_cookies(captured["headers"])
    return captured["status"], captured["headers"], data


def _redirect(location: str):
    return 302, [("Location", location), ("Content-Type", "text/plain; charset=utf-8")], b""


def _demo_action(action: str, query: str):
    """Helper routes under <mount>/__demo/ used by the demo chrome."""
    if action.startswith("login-as/"):
        role = action.split("/", 1)[1]
        account = (_demo_cfg.get("accounts") or {}).get(role)
        if not account:
            return 404, [("Content-Type", "text/plain")], b"Unknown demo role"
        _jar.clear()
        status, headers, body = _wsgi("GET", ORIGIN + MOUNT + "/login", {}, None)
        match = re.search(rb'name="csrf_token"[^>]*value="([^"]+)"', body) or \
            re.search(rb'value="([^"]+)"[^>]*name="csrf_token"', body)
        form = {"email": account["email"], "password": account["password"]}
        if match:
            form["csrf_token"] = match.group(1).decode()
        status, headers, body = _wsgi(
            "POST", ORIGIN + MOUNT + "/login",
            {"Content-Type": "application/x-www-form-urlencoded", "Referer": ORIGIN + MOUNT + "/login"},
            urlencode(form).encode(),
        )
        location = dict((k.lower(), v) for k, v in headers).get("location")
        print(f"[demo] login-as {role}: status={status} location={location} csrf={'yes' if match else 'no'}")
        if status != 302:
            snippet = re.sub(rb"<[^>]+>", b" ", body)
            print("[demo] login response excerpt:", re.sub(rb"\s+", b" ", snippet)[:600])
        target = location or (MOUNT + account.get("home", "/"))
        return _redirect(target)
    if action == "logout":
        _jar.clear()
        return _redirect(MOUNT + "/")
    return 404, [("Content-Type", "text/plain")], b"Unknown demo action"


def handle_request(method: str, url: str, headers, body=None):
    """Entry point called from worker.js. Returns a dict with status/headers/body."""
    method = method.upper()
    hdrs = dict(headers.items()) if hasattr(headers, "items") else dict(headers or {})
    raw = bytes(body) if body is not None else None
    parts = urlsplit(url)
    demo_prefix = MOUNT + "/__demo/"
    if parts.path.startswith(demo_prefix):
        status, resp_headers, data = _demo_action(parts.path[len(demo_prefix):], parts.query)
    else:
        status, resp_headers, data = _wsgi(method, url, hdrs, raw)
    return {"status": status, "headers": resp_headers, "body": data}
