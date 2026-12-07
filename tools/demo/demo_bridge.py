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

MOUNT = globals().get("DEMO_MOUNT", "/demo/app")  # worker.js sets these before running this
ORIGIN = globals().get("DEMO_ORIGIN", "http://localhost")


def _stub(name: str, **attrs) -> types.ModuleType:
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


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
_stub("pillow_heif", register_heif_opener=lambda *a, **k: None)  # no heic in the browser, thats fine


class _SyncThread(threading.Thread):
    def start(self):  # noqa: D401
        try:
            self.run()  # no threads in pyodide, just run it inline
        except Exception as exc:  # pragma: no cover - demo only
            print(f"[demo] background task skipped: {exc}")



class _NoopTimer:
    daemon = False  #timers just never fire here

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

os.chdir("/app")  # zip gets unpacked here
sys.path.insert(0, "/app")
_spec = importlib.util.spec_from_file_location("app_entry", "/app/app.py")  # by path bc the app/ package has the same name
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
flask_app = _module.app



_demo_cfg = {}
if os.path.exists("/app/demo_accounts.json"):
    import json

    with open("/app/demo_accounts.json") as fh:
        _demo_cfg = json.load(fh)

class DemoSheets:
    def __init__(self, rows):
        self._rows = {int(r["row_number"]): r for r in rows}  # fake google form rows
        self.last_error_kind = None
        self.last_error_message = ""

    def _statuses(self):
        from app.models.checkout import CheckoutRequestTracker

        return CheckoutRequestTracker("/app/data/checkout_requests.csv").get_all_statuses()

    def get_checkout_requests(self, instrument_model, include_processed=False, use_cache=True, cache_ttl=300):
        sts = self._statuses()
        res = []
        for rn, m in sorted(self._rows.items()):
            st = sts.get(rn, {}).get("status", "pending")
            if not include_processed and st != "pending":
                continue
            inst = instrument_model.get_by_uuid(m.get("uuid", "")) or {}
            res.append({
                "row_number": rn, "status": st, **m,
                "instrument_brand": inst.get("brand", "N/A"),
                "instrument_type": inst.get("instrument_type", "N/A"),
                "instrument_condition": inst.get("condition", "N/A"),
                "instrument_images": inst.get("images", ""),
                "instrument_uuid": inst.get("uuid", ""),
                "instrument_found": bool(inst),
            })
        return res

    def get_single_request(self, row_number):
        m = self._rows.get(int(row_number))
        if not m:
            return None
        rec = dict(m)
        rec["status"] = self._statuses().get(int(row_number), {}).get("status", "pending")
        rec["row_number"] = int(row_number)
        return rec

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


_jar: dict[str, str] = {}  #no real browser cookies in the worker


def _absorb_cookies(headers):
    for k, v in headers:
        if k.lower() != "set-cookie":
            continue
        ck = SimpleCookie()
        try:
            ck.load(v)
        except Exception:
            continue
        for nm, ml in ck.items():
            mage = ml["max-age"]
            exp = ml["expires"]
            if (mage and mage.strip() in ("0", "-1")) or (exp and "1970" in exp):  # how flask deletes a cookie
                _jar.pop(nm, None)
            else:
                _jar[nm] = ml.value


def _cookie_header() -> str:
    return "; ".join(f"{k}={v}" for k, v in _jar.items())



def _wsgi(method: str, url: str, headers: dict, body: bytes | None):
    u = urlsplit(url)

    p = u.path
    if p == MOUNT or p.startswith(MOUNT + "/"):
        pinfo = p[len(MOUNT):] or "/"  # strip the mount off the front
    else:
        pinfo = p
    body = body or b""
    env = {
        "REQUEST_METHOD": method,
        "SCRIPT_NAME": MOUNT,
        "PATH_INFO": pinfo,
        "QUERY_STRING": u.query,
        "SERVER_NAME": u.hostname or "localhost",
        "SERVER_PORT": str(u.port or (443 if u.scheme == "https" else 80)),
        "SERVER_PROTOCOL": "HTTP/1.1",
        "REMOTE_ADDR": "127.0.0.1",
        "CONTENT_LENGTH": str(len(body)),
        "wsgi.version": (1, 0),
        "wsgi.url_scheme": u.scheme or "http",
        "wsgi.input": io.BytesIO(body),
        "wsgi.errors": sys.stderr,
        "wsgi.multithread": False,
        "wsgi.multiprocess": False,
        "wsgi.run_once": False,
    }
    for k, v in headers.items():
        up = k.upper().replace("-", "_")
        if up == "CONTENT_TYPE":
            env["CONTENT_TYPE"] = v
        elif up == "CONTENT_LENGTH":
            continue
        elif up == "COOKIE":  # use the jar instead
            continue
        else:
            env["HTTP_" + up] = v
    env["HTTP_HOST"] = u.netloc

    ck = _cookie_header()
    if ck:
        env["HTTP_COOKIE"] = ck

    got = {}


    def start_response(status, response_headers, exc_info=None):
        got["status"] = int(status.split(" ", 1)[0])
        got["headers"] = [(k, v) for k, v in response_headers]


    it = flask_app(env, start_response)  # plain wsgi call, no server
    try:
        out = b"".join(it)
    finally:
        closer = getattr(it, "close", None)  # wsgi says call close if its there
        if closer:
            closer()
    _absorb_cookies(got["headers"])
    return got["status"], got["headers"], out



def _redirect(location: str):
    return 302, [("Location", location), ("Content-Type", "text/plain; charset=utf-8")], b""


def _demo_action(action: str, query: str):
    if action.startswith("login-as/"):
        role = action.split("/", 1)[1]
        acct = (_demo_cfg.get("accounts") or {}).get(role)
        if not acct:
            return 404, [("Content-Type", "text/plain")], b"Unknown demo role"
        _jar.clear()
        st, hdrs, html = _wsgi("GET", ORIGIN + MOUNT + "/login", {}, None)  # login page first for the csrf token
        m = re.search(rb'name="csrf_token"[^>]*value="([^"]+)"', html) or \
            re.search(rb'value="([^"]+)"[^>]*name="csrf_token"', html)
        frm = {"email": acct["email"], "password": acct["password"]}
        if m:
            frm["csrf_token"] = m.group(1).decode()
        st, hdrs, html = _wsgi(
            "POST", ORIGIN + MOUNT + "/login",
            {"Content-Type": "application/x-www-form-urlencoded", "Referer": ORIGIN + MOUNT + "/login"},
            urlencode(frm).encode(),
        )
        loc = dict((k.lower(), v) for k, v in hdrs).get("location")
        print(f"[demo] login-as {role}: status={st} location={loc} csrf={'yes' if m else 'no'}")
        if st != 302:  # login didnt redirect so it failed
            snip = re.sub(rb"<[^>]+>", b" ", html)
            print("[demo] login response excerpt:", re.sub(rb"\s+", b" ", snip)[:600])
        dest = loc or (MOUNT + acct.get("home", "/"))
        return _redirect(dest)
    if action == "logout":
        _jar.clear()
        return _redirect(MOUNT + "/")
    return 404, [("Content-Type", "text/plain")], b"Unknown demo action"


def handle_request(method: str, url: str, headers, body=None):
    method = method.upper()
    hdrs = dict(headers.items()) if hasattr(headers, "items") else dict(headers or {})
    raw = bytes(body) if body is not None else None  # js uint8array to bytes
    u = urlsplit(url)
    pfx = MOUNT + "/__demo/"  #fake routes like login-as
    if u.path.startswith(pfx):
        st, rh, out = _demo_action(u.path[len(pfx):], u.query)
    else:
        st, rh, out = _wsgi(method, url, hdrs, raw)
    return {"status": st, "headers": rh, "body": out}
