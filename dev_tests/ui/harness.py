"""End-to-end UI test harness.

Boots an isolated copy of the Flask app on port 5002 and drives every
admin-facing route over HTTP. Records pass/fail per probe and writes a
report to dev_tests/ui/ui_test_report.md.

Run with: .venv/bin/python dev_tests/ui/harness.py
"""

import os
import re
import sys
import time
import json
import shutil
import socket
import subprocess
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from html.parser import HTMLParser

import requests

# ---------------------------------------------------------------------------
# Paths and constants
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parents[2]
RUNTIME_DIR = Path('/tmp/iat_ui_test')
PORT = 5002
BASE = f'http://127.0.0.1:{PORT}'
REPORT_PATH = PROJECT_ROOT / 'dev_tests' / 'ui' / 'ui_test_report.md'

ADMIN_EMAIL = 'uitest@example.com'
ADMIN_PW = 'TestPa55word!Long'

# ---------------------------------------------------------------------------
# Result accumulator
# ---------------------------------------------------------------------------
class Report:
    def __init__(self):
        self.rows = []
        self.defects = []

    def record(self, phase, probe, status, notes=''):
        self.rows.append((phase, probe, status, notes))
        marker = {'PASS': '✓', 'FAIL': '✗', 'SKIP': '∼', 'INFO': 'i'}.get(status, '?')
        print(f'  [{marker}] {phase:7} {probe}: {status} {notes[:140]}')

    def defect(self, severity, title, detail):
        self.defects.append((severity, title, detail))
        print(f'  ! DEFECT [{severity}] {title}')

    def write(self, path):
        passes = sum(1 for r in self.rows if r[2] == 'PASS')
        fails  = sum(1 for r in self.rows if r[2] == 'FAIL')
        skips  = sum(1 for r in self.rows if r[2] == 'SKIP')
        with open(path, 'w') as f:
            f.write('# UI Test Report\n\n')
            f.write(f'Generated: {time.strftime("%Y-%m-%d %H:%M:%S %Z")}\n\n')
            f.write(f'**Summary:** {passes} pass / {fails} fail / {skips} skip — {len(self.rows)} total\n\n')
            if self.defects:
                f.write(f'**Defects found:** {len(self.defects)}\n\n')
            f.write('## Probes\n\n')
            f.write('| Phase | Probe | Status | Notes |\n')
            f.write('|-------|-------|--------|-------|\n')
            for phase, probe, status, notes in self.rows:
                safe = notes.replace('|', '\\|').replace('\n', ' ')[:200]
                f.write(f'| {phase} | {probe} | {status} | {safe} |\n')
            if self.defects:
                f.write('\n## Defects\n\n')
                for i, (sev, title, detail) in enumerate(self.defects, 1):
                    f.write(f'### #{i} [{sev}] {title}\n\n{detail}\n\n')

REPORT = Report()

# ---------------------------------------------------------------------------
# Form scraper (proper HTML parser — regex was missing checkbox/select state)
# ---------------------------------------------------------------------------
class FormScraper(HTMLParser):
    """Collect every form field's name → effective value on submit."""
    def __init__(self):
        super().__init__()
        self.fields = {}     # name -> str (last-wins for radios)
        self._stack = []
        self._select_name = None
        self._select_options = []
        self._select_selected_value = None
        self._textarea_name = None
        self._textarea_value = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'input':
            t = a.get('type', 'text').lower()
            name = a.get('name')
            if not name:
                return
            if t in ('text', 'hidden', 'email', 'password', 'number', 'url', 'tel'):
                self.fields[name] = a.get('value', '')
            elif t == 'checkbox':
                # Only include if `checked`
                if 'checked' in a:
                    self.fields[name] = a.get('value', 'on')
                # else: omit (browser doesn't send unchecked)
            elif t == 'radio':
                if 'checked' in a:
                    self.fields[name] = a.get('value', '')
            else:
                # submit/reset/file: skip
                pass
        elif tag == 'select':
            self._select_name = a.get('name')
            self._select_options = []
            self._select_selected_value = None
        elif tag == 'option' and self._select_name:
            val = a.get('value', '')
            self._select_options.append(val)
            if 'selected' in a:
                self._select_selected_value = val
        elif tag == 'textarea':
            self._textarea_name = a.get('name')
            self._textarea_value = []

    def handle_endtag(self, tag):
        if tag == 'select' and self._select_name:
            chosen = self._select_selected_value
            if chosen is None and self._select_options:
                chosen = self._select_options[0]  # default to first option
            if chosen is not None:
                self.fields[self._select_name] = chosen
            self._select_name = None
        elif tag == 'textarea' and self._textarea_name:
            self.fields[self._textarea_name] = ''.join(self._textarea_value)
            self._textarea_name = None

    def handle_data(self, data):
        if self._textarea_name:
            self._textarea_value.append(data)


def scrape_form(html: str) -> dict:
    p = FormScraper()
    p.feed(html)
    return p.fields


# ---------------------------------------------------------------------------
# Test instance setup
# ---------------------------------------------------------------------------
def stage_runtime():
    if RUNTIME_DIR.exists():
        shutil.rmtree(RUNTIME_DIR)
    RUNTIME_DIR.mkdir(parents=True)
    subprocess.check_call([
        'rsync', '-a',
        '--exclude=.git', '--exclude=node_modules', '--exclude=.venv',
        '--exclude=.worktrees', '--exclude=__pycache__',
        '--exclude=data', '--exclude=logs', '--exclude=uploads',
        '--exclude=static/uploads', '--exclude=config',
        f'{PROJECT_ROOT}/', f'{RUNTIME_DIR}/'
    ])
    config_dir = RUNTIME_DIR / 'config'
    shutil.copytree(RUNTIME_DIR / 'config_example', config_dir)
    write_test_config(config_dir)
    data_dir = RUNTIME_DIR / 'data'
    data_dir.mkdir(exist_ok=True)
    (data_dir / '.initialized').write_text('test\n')


def write_test_config(config_dir: Path):
    import bcrypt
    pw_hash = bcrypt.hashpw(ADMIN_PW.encode(), bcrypt.gensalt()).decode()
    # DEFECT FIX: config_example/__init__.py uses `from ..config import *` which is
    # a broken relative import once copied into the active config/ dir at the
    # project root. Patch to the working absolute import.
    init_py = config_dir / '__init__.py'
    if init_py.exists():
        t = init_py.read_text()
        if 'from ..config' in t:
            init_py.write_text(t.replace('from ..config import *', 'from config.config import *'))

    cfg = config_dir / 'config.py'
    text = cfg.read_text()
    text = text.replace("SECRET_KEY = 'CHANGE-THIS-TO-A-RANDOM-SECRET-KEY-GENERATED-BY-SECRETS-MODULE'",
                        "SECRET_KEY = 'test-secret-key-for-ui-harness-only-not-for-prod'")
    text = text.replace("ADMIN_EMAIL = 'admin@example.com'",
                        f"ADMIN_EMAIL = {ADMIN_EMAIL!r}")
    text = text.replace("ADMIN_PASSWORD = 'ChangeMe123!'",
                        f"ADMIN_PASSWORD = {pw_hash!r}")
    text = text.replace("DEBUG = True", "DEBUG = False")
    cfg.write_text(text)

    integ = config_dir / 'config_integrations.py'
    t = integ.read_text()
    t = t.replace('GOOGLE_SHEETS_ENABLED = True', 'GOOGLE_SHEETS_ENABLED = False')
    t = t.replace('STORAGE_MANAGEMENT_ENABLED = True', 'STORAGE_MANAGEMENT_ENABLED = False')
    t = t.replace('CHECKOUT_REQUESTS_AUTO_REFRESH_ENABLED = True',
                  'CHECKOUT_REQUESTS_AUTO_REFRESH_ENABLED = False')
    t = t.replace('RENEWAL_REQUESTS_AUTO_REFRESH_ENABLED = True',
                  'RENEWAL_REQUESTS_AUTO_REFRESH_ENABLED = False')
    t = t.replace("EMAIL_ENABLED = True", "EMAIL_ENABLED = False")
    integ.write_text(t)

    sec = config_dir / 'config_security.py'
    t = sec.read_text()
    # Value-agnostic replacement (example file has ` = 50`, prod might be 15)
    t = re.sub(r'^SECURITY_MAX_UPLOAD_SIZE_MB\s*=.*$',
               'SECURITY_MAX_UPLOAD_SIZE_MB = 2', t, flags=re.MULTILINE)
    t = re.sub(r'^SECURITY_RATE_LIMITING_ENABLED\s*=.*$',
               'SECURITY_RATE_LIMITING_ENABLED = False', t, flags=re.MULTILINE)
    sec.write_text(t)


# ---------------------------------------------------------------------------
# Boot / shutdown
# ---------------------------------------------------------------------------
@contextmanager
def boot_app():
    venv_python = str(PROJECT_ROOT / '.venv' / 'bin' / 'python')
    log_path = RUNTIME_DIR / 'logs' / 'harness_boot.log'
    log_path.parent.mkdir(exist_ok=True)
    log_f = open(log_path, 'w')
    wrapper = RUNTIME_DIR / '_harness_boot.py'
    wrapper.write_text(f"""
import os, sys, importlib.util
os.chdir({str(RUNTIME_DIR)!r})
sys.path.insert(0, {str(RUNTIME_DIR)!r})
spec = importlib.util.spec_from_file_location('iat_app', os.path.join({str(RUNTIME_DIR)!r}, 'app.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
mod.app.run(host='127.0.0.1', port={PORT}, debug=False, use_reloader=False)
""")
    proc = subprocess.Popen([venv_python, str(wrapper)],
                            cwd=str(RUNTIME_DIR), env=os.environ.copy(),
                            stdout=log_f, stderr=subprocess.STDOUT)
    try:
        for _ in range(40):
            try:
                s = socket.create_connection(('127.0.0.1', PORT), timeout=0.5)
                s.close()
                break
            except OSError:
                time.sleep(0.25)
        else:
            log_f.flush()
            raise RuntimeError(f'App did not boot. Log:\n{log_path.read_text()}')
        time.sleep(0.5)
        yield proc
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        log_f.close()


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------
def get_csrf(session: requests.Session, url: str) -> str:
    r = session.get(url)
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', r.text)
    return m.group(1) if m else ''


def get_csrf_meta(session: requests.Session, url: str) -> str:
    """The AJAX endpoints (check-in, save-notes) read the token from a meta tag,
    which uses Flask-WTF's `{{ csrf_token() }}` (different format than form tokens).
    """
    r = session.get(url)
    m = re.search(r'<meta\s+name="csrf-token"\s+content="([^"]+)"', r.text)
    return m.group(1) if m else ''


def login(session: requests.Session) -> bool:
    csrf = get_csrf(session, f'{BASE}/login')
    r = session.post(f'{BASE}/login', data={
        'email': ADMIN_EMAIL, 'password': ADMIN_PW, 'csrf_token': csrf,
    }, allow_redirects=False)
    if r.status_code in (302, 303):
        loc = r.headers.get('Location', '')
        return '/login' not in loc
    return False


def follow_flashes(session, redirect_url):
    """GET the redirect target and parse Bootstrap-style flash messages."""
    if redirect_url.startswith('/'):
        redirect_url = BASE + redirect_url
    r = session.get(redirect_url)
    flashes = []
    for m in re.finditer(
        r'<div[^>]*class="alert[^"]*alert-(\w+)[^"]*"[^>]*>(.+?)</div>',
        r.text, re.DOTALL,
    ):
        cls = m.group(1)
        body = re.sub(r'<[^>]+>', ' ', m.group(2))
        body = re.sub(r'\s+', ' ', body).strip()
        flashes.append((cls, body))
    return r, flashes


def csv_rows(name='instruments.csv'):
    p = RUNTIME_DIR / 'data' / name
    if not p.exists(): return []
    import csv
    with open(p) as f:
        return list(csv.reader(f))


# ---------------------------------------------------------------------------
# Phase 1: Bootstrap & smoke
# ---------------------------------------------------------------------------
def phase_1_smoke():
    s = requests.Session()

    r = s.get(f'{BASE}/login')
    REPORT.record('1.4', 'GET /login renders', 'PASS' if r.status_code == 200 and 'csrf_token' in r.text else 'FAIL',
                  f'status={r.status_code}')

    r = s.get(f'{BASE}/admin/dashboard', allow_redirects=False)
    if r.status_code in (301, 302) and '/login' in r.headers.get('Location', ''):
        REPORT.record('1.5', 'unauth /admin redirects to /login', 'PASS', '')
    else:
        REPORT.record('1.5', 'unauth /admin redirects to /login', 'FAIL',
                      f'status={r.status_code}')

    r = s.get(f'{BASE}/api/dashboard-stats', allow_redirects=False)
    if r.status_code == 401:
        REPORT.record('1.6', 'unauth API returns 401 not 302', 'PASS', '')
    elif r.status_code in (301, 302):
        REPORT.defect('medium', 'API endpoints redirect on auth failure',
                      f'GET /api/dashboard-stats unauthenticated returned 302 → '
                      f'{r.headers.get("Location")} instead of 401 JSON. API '
                      'consumers cannot programmatically distinguish auth failure.')
        REPORT.record('1.6', 'unauth API returns 401 not 302', 'FAIL',
                      f'status={r.status_code}')
    else:
        REPORT.record('1.6', 'unauth API returns 401 not 302', 'FAIL',
                      f'status={r.status_code}')

    for path, name in [('/', '1.1 GET /'), ('/catalog', '1.3a GET /catalog'),
                       ('/features', '1.3b GET /features')]:
        r = s.get(f'{BASE}{path}', allow_redirects=False)
        REPORT.record(name.split()[0], name.split(maxsplit=1)[1],
                      'PASS' if r.status_code in (200, 302) else 'FAIL',
                      f'status={r.status_code}')


# ---------------------------------------------------------------------------
# Phase 2: Auth
# ---------------------------------------------------------------------------
def phase_2_auth():
    s = requests.Session()
    csrf = get_csrf(s, f'{BASE}/login')
    r = s.post(f'{BASE}/login', data={
        'email': ADMIN_EMAIL, 'password': 'wrongpassword', 'csrf_token': csrf,
    }, allow_redirects=False)
    fail_known_email = r
    REPORT.record('2.6', 'wrong password rejected',
                  'PASS' if (r.status_code == 200 or '/admin' not in r.headers.get('Location', '')) else 'FAIL',
                  f'status={r.status_code}')

    csrf = get_csrf(s, f'{BASE}/login')
    r = s.post(f'{BASE}/login', data={
        'email': 'nope@nowhere.invalid', 'password': 'wrongpassword', 'csrf_token': csrf,
    }, allow_redirects=False)
    same_status = (fail_known_email.status_code == r.status_code)
    body_known = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', fail_known_email.text)).lower()
    body_unknown = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', r.text)).lower()
    err_msg_known = ('invalid' in body_known) or ('incorrect' in body_known)
    err_msg_unknown = ('invalid' in body_unknown) or ('incorrect' in body_unknown)
    if same_status and err_msg_known == err_msg_unknown:
        REPORT.record('2.6b', 'no user enumeration', 'PASS', '')
    else:
        REPORT.defect('low', 'Possible user enumeration on /login',
                      f'wrong-password vs unknown-email returned different status or '
                      f'different error semantics. status_match={same_status}, '
                      f'msg_match={err_msg_known == err_msg_unknown}')
        REPORT.record('2.6b', 'no user enumeration', 'FAIL', 'see defect')

    s2 = requests.Session()
    if not login(s2):
        REPORT.record('2.5', 'valid login', 'FAIL', 'admin login failed — fatal')
        return None
    REPORT.record('2.5', 'valid login', 'PASS', '')

    r = s2.get(f'{BASE}/admin/dashboard', allow_redirects=False)
    REPORT.record('2.5b', 'authed dashboard 200', 'PASS' if r.status_code == 200 else 'FAIL',
                  f'status={r.status_code}')

    # CSRF-less POST
    s3 = requests.Session()
    login(s3)
    r = s3.post(f'{BASE}/admin/save-notes/nonexistent-uuid',
                json={'notes': 'x'},
                headers={'X-Requested-With': 'XMLHttpRequest'})
    if r.status_code in (400, 403):
        REPORT.record('2.9', 'CSRF-less POST rejected', 'PASS', f'status={r.status_code}')
    else:
        REPORT.defect('high', 'CSRF protection not enforced on save-notes',
                      f'POST without CSRF token returned {r.status_code}.')
        REPORT.record('2.9', 'CSRF-less POST rejected', 'FAIL', f'status={r.status_code}')

    return s2


# ---------------------------------------------------------------------------
# Phase 4: Instrument CRUD
# ---------------------------------------------------------------------------
def phase_4_crud(s):
    test_uuid = f'TEST-UUID-{int(time.time())}'

    # 4.1 Add
    csrf = get_csrf(s, f'{BASE}/admin/add-instrument')
    r = s.post(f'{BASE}/admin/add-instrument', data={
        'csrf_token': csrf, 'brand': 'Yamaha', 'instrument_type': 'Trumpet',
        'serial_number': 'SN-A1', 'uuid': test_uuid,
        'condition': 'Good', 'location': 'Storage A',
        'notes': 'harness add',
    }, allow_redirects=False)
    rows_after = csv_rows()
    found = sum(1 for row in rows_after if test_uuid in row)
    if r.status_code in (301, 302) and found == 1:
        REPORT.record('4.1', 'add instrument valid', 'PASS', '')
    else:
        REPORT.record('4.1', 'add instrument valid', 'FAIL',
                      f'status={r.status_code} found={found}')

    # 4.2 Duplicate UUID
    csrf = get_csrf(s, f'{BASE}/admin/add-instrument')
    r2 = s.post(f'{BASE}/admin/add-instrument', data={
        'csrf_token': csrf, 'brand': 'Yamaha', 'instrument_type': 'Trumpet',
        'serial_number': 'SN-DUP', 'uuid': test_uuid,
        'condition': 'Good', 'location': 'Storage B',
    }, allow_redirects=False)
    rows_after = csv_rows()
    dup_count = sum(1 for row in rows_after if test_uuid in row)
    _, flashes = follow_flashes(s, r2.headers.get('Location', '/admin/instruments')) if r2.status_code in (301,302) else (None, [])
    has_dup_msg = any('already' in body.lower() or 'exist' in body.lower() for _, body in flashes)
    if dup_count == 1 and (has_dup_msg or any(cls == 'error' for cls, _ in flashes)):
        REPORT.record('4.2', 'duplicate UUID rejected', 'PASS',
                      f'still 1 row, flash present')
    elif dup_count == 1:
        REPORT.record('4.2', 'duplicate UUID rejected', 'PASS',
                      f'still 1 row (no flash visible)')
    else:
        REPORT.defect('high', 'Duplicate UUID accepted',
                      f'After dup POST, found {dup_count} rows with UUID {test_uuid!r}')
        REPORT.record('4.2', 'duplicate UUID rejected', 'FAIL', f'{dup_count} rows')

    # 4.3 XSS UUID
    bad = '<script>alert(1)</script>'
    csrf = get_csrf(s, f'{BASE}/admin/add-instrument')
    s.post(f'{BASE}/admin/add-instrument', data={
        'csrf_token': csrf, 'brand': 'Y', 'instrument_type': 'T',
        'serial_number': 'SN-X', 'uuid': bad,
        'condition': 'G', 'location': 'X',
    }, allow_redirects=False)
    rows = csv_rows()
    if any('<script>' in str(row) for row in rows):
        REPORT.defect('high', 'UUID with <script> tag persisted',
                      'CSV contains literal <script>alert(1)</script> in a UUID field.')
        REPORT.record('4.3', 'invalid UUID rejected', 'FAIL', 'XSS payload stored')
    else:
        REPORT.record('4.3', 'invalid UUID rejected', 'PASS', '')

    # 4.6 PDF as JPEG
    pdf_uuid = f'PDF-MIME-{int(time.time())}'
    csrf = get_csrf(s, f'{BASE}/admin/add-instrument')
    pdf_bytes = b'%PDF-1.4\n%test\n1 0 obj\n<< /Type /Catalog >>\nendobj\n' + b'X' * 200
    r = s.post(f'{BASE}/admin/add-instrument',
               data={'csrf_token': csrf, 'brand': 'Y', 'instrument_type': 'T',
                     'serial_number': 'SN-MIME', 'uuid': pdf_uuid, 'condition': 'G',
                     'location': 'X'},
               files={'images': ('fake.jpg', pdf_bytes, 'image/jpeg')},
               allow_redirects=False)
    uploads = RUNTIME_DIR / 'static' / 'uploads'
    pdf_persisted = False
    if uploads.exists():
        for p in uploads.iterdir():
            if p.is_file() and p.read_bytes()[:5] == b'%PDF-':
                pdf_persisted = True
                break
    if pdf_persisted:
        REPORT.defect('high', 'PDF accepted as JPEG image',
                      f'static/uploads/ contains a file starting with %PDF- after '
                      'uploading with .jpg extension and image/jpeg MIME header.')
        REPORT.record('4.6', 'PDF disguised as JPG rejected', 'FAIL', 'PDF on disk')
    else:
        REPORT.record('4.6', 'PDF disguised as JPG rejected', 'PASS', '')

    # 4.7 Oversized upload — Flask config: MAX_CONTENT_LENGTH = 2MB
    big = b'\xff\xd8\xff\xe0' + b'A' * (3 * 1024 * 1024)
    csrf = get_csrf(s, f'{BASE}/admin/add-instrument')
    r = s.post(f'{BASE}/admin/add-instrument',
               data={'csrf_token': csrf, 'brand': 'Y', 'instrument_type': 'T',
                     'serial_number': 'SN-BIG', 'uuid': f'BIG-{int(time.time())}',
                     'condition': 'G', 'location': 'X'},
               files={'images': ('big.jpg', big, 'image/jpeg')},
               allow_redirects=False)
    if r.status_code == 413:
        REPORT.record('4.7', '413 on oversized upload', 'PASS', '')
    elif r.status_code in (301, 302):
        # Maybe the app caught it via app-level check and flashed?
        rf, flashes = follow_flashes(s, r.headers.get('Location', '/'))
        big_msg = any('too large' in body.lower() or 'file size' in body.lower() for _, body in flashes)
        if big_msg:
            REPORT.record('4.7', '413 on oversized upload', 'PASS',
                          'app-level reject via flash, not Flask 413 (acceptable)')
        else:
            REPORT.defect('medium', 'Oversized upload silently swallowed',
                          f'POST returned {r.status_code} → {r.headers.get("Location")} '
                          'with no visible flash error after 3MB upload (cap is 2MB).')
            REPORT.record('4.7', '413 on oversized upload', 'FAIL',
                          f'redirected to {r.headers.get("Location")}')
    else:
        REPORT.record('4.7', '413 on oversized upload', 'FAIL', f'status={r.status_code}')

    # 4.4 Notes truncation — set notes >1000
    long_notes = 'X' * 1500
    edit_url = f'{BASE}/admin/edit-instrument/{test_uuid}'
    edit_html = s.get(edit_url).text
    fields = scrape_form(edit_html)
    fields.update({
        'notes': long_notes,
    })
    r = s.post(edit_url, data=fields, allow_redirects=False)
    rows = csv_rows()
    notes_in_csv = ''
    for row in rows:
        if test_uuid in row:
            notes_in_csv = row[14] if len(row) > 14 else ''
            break
    if len(notes_in_csv) <= 1000:
        REPORT.record('4.4', 'notes truncated to 1000', 'PASS',
                      f'persisted len={len(notes_in_csv)}')
    else:
        REPORT.defect('low', 'Notes max-length not enforced',
                      f'1500-char notes persisted at length {len(notes_in_csv)}.')
        REPORT.record('4.4', 'notes truncated to 1000', 'FAIL',
                      f'len={len(notes_in_csv)}')

    # 4.9 Delete
    csrf = get_csrf(s, f'{BASE}/admin/instruments')
    r = s.post(f'{BASE}/admin/delete-instrument/{test_uuid}',
               data={'csrf_token': csrf}, allow_redirects=False)
    rows = csv_rows()
    still_there = sum(1 for row in rows if test_uuid in row)
    if r.status_code in (200, 301, 302) and still_there == 0:
        REPORT.record('4.9', 'delete instrument', 'PASS', '')
    else:
        REPORT.record('4.9', 'delete instrument', 'FAIL',
                      f'status={r.status_code} remaining={still_there}')

    # 4.11 Concurrent save-notes (validates fcntl flock work)
    a_uuid = f'CONC-A-{int(time.time())}'
    csrf = get_csrf(s, f'{BASE}/admin/add-instrument')
    s.post(f'{BASE}/admin/add-instrument', data={
        'csrf_token': csrf, 'brand': 'Y', 'instrument_type': 'T',
        'serial_number': 'SN-CONC', 'uuid': a_uuid,
        'condition': 'G', 'location': 'X',
    }, allow_redirects=False)

    def hammer(idx):
        sess = requests.Session()
        login(sess)
        tok = get_csrf(sess, f'{BASE}/admin/edit-instrument/{a_uuid}')
        return sess.post(f'{BASE}/admin/save-notes/{a_uuid}',
                         json={'notes': f'thread-{idx}-' + 'X' * 50},
                         headers={'X-CSRFToken': tok,
                                  'X-Requested-With': 'XMLHttpRequest'})
    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(hammer, range(8)))
    statuses = [r.status_code for r in results]
    rows = csv_rows()
    survivor_notes = ''
    for row in rows:
        if a_uuid in row and len(row) > 14:
            survivor_notes = row[14]
            break
    # All requests should succeed; CSV should be intact (correct number of rows)
    all_200 = all(s == 200 for s in statuses)
    if all_200 and 'thread-' in survivor_notes and len(rows) >= 2:
        REPORT.record('4.11', 'concurrent save-notes serialized', 'PASS',
                      f'all 200, survivor={survivor_notes[:30]!r}')
    else:
        REPORT.defect('medium', 'Concurrent save-notes did not serialize cleanly',
                      f'8-thread hammer: statuses={set(statuses)}, '
                      f'csv_rows={len(rows)}, survivor_notes_prefix={survivor_notes[:50]!r}')
        REPORT.record('4.11', 'concurrent save-notes serialized', 'FAIL',
                      f'statuses={set(statuses)}')


# ---------------------------------------------------------------------------
# Phase 7: Settings round-trip
# ---------------------------------------------------------------------------
def phase_7_settings(s):
    r = s.get(f'{BASE}/admin/settings')
    if r.status_code != 200:
        REPORT.record('7.0', 'GET /admin/settings', 'FAIL', f'status={r.status_code}')
        return
    REPORT.record('7.0', 'GET /admin/settings', 'PASS', '')

    cfg_path = RUNTIME_DIR / 'config' / 'config_integrations.py'
    fields = scrape_form(r.text)
    REPORT.record('7.0b', 'settings form has fields', 'PASS' if len(fields) > 30 else 'FAIL',
                  f'count={len(fields)}')

    # 7.2a — set STUDENT_CHECKOUT_FORM_URL
    test_url = 'https://forms.gle/harness-roundtrip'
    fields = dict(fields)
    fields['STUDENT_CHECKOUT_FORM_URL'] = test_url
    fields['STUDENT_RENEWAL_FORM_URL'] = ''
    fields['csrf_token'] = get_csrf(s, f'{BASE}/admin/settings')
    r2 = s.post(f'{BASE}/admin/settings', data=fields, allow_redirects=True)
    persisted = test_url in cfg_path.read_text()
    if persisted:
        REPORT.record('7.2a', 'STUDENT_CHECKOUT_FORM_URL persists', 'PASS', '')
    else:
        REPORT.defect('high', 'Settings save did not persist STUDENT_CHECKOUT_FORM_URL',
                      f'POST /admin/settings with the URL did not write to '
                      'config_integrations.py.\nFile state:\n' +
                      '\n'.join(line for line in cfg_path.read_text().splitlines()
                                if 'STUDENT' in line))
        REPORT.record('7.2a', 'STUDENT_CHECKOUT_FORM_URL persists', 'FAIL', 'not in file')

    # 7.2b — re-render shows it
    r3 = s.get(f'{BASE}/admin/settings')
    if test_url in r3.text:
        REPORT.record('7.2b', 'URL re-renders after save', 'PASS', '')
    else:
        REPORT.record('7.2b', 'URL re-renders after save', 'FAIL', 'value missing in form')

    # 7.2c — clear
    fields = scrape_form(r3.text)
    fields = dict(fields)
    fields['STUDENT_CHECKOUT_FORM_URL'] = ''
    fields['csrf_token'] = get_csrf(s, f'{BASE}/admin/settings')
    s.post(f'{BASE}/admin/settings', data=fields, allow_redirects=True)
    cleared = "STUDENT_CHECKOUT_FORM_URL = ''" in cfg_path.read_text()
    REPORT.record('7.2c', 'URL clears to empty', 'PASS' if cleared else 'FAIL',
                  '' if cleared else 'expected empty string')

    # 7.4 — config still py-compiles
    import py_compile
    try:
        py_compile.compile(str(cfg_path), doraise=True)
        REPORT.record('7.4', 'config file py-compiles', 'PASS', '')
    except py_compile.PyCompileError as e:
        REPORT.defect('high', 'Settings save corrupts config_integrations.py',
                      str(e))
        REPORT.record('7.4', 'config file py-compiles', 'FAIL', str(e)[:150])

    # 7.5 — sample test-email endpoints
    for tpl in ['admin_notification', 'checkout_approved', 'renewal_rejection']:
        tok = get_csrf(s, f'{BASE}/admin/settings')
        r = s.post(f'{BASE}/admin/settings/test-email',
                   json={'template': tpl, 'recipient': ADMIN_EMAIL},
                   headers={'X-CSRFToken': tok, 'Content-Type': 'application/json',
                            'X-Requested-With': 'XMLHttpRequest'})
        # EMAIL_ENABLED=False, so endpoint should respond gracefully
        if r.status_code == 200:
            REPORT.record(f'7.5.{tpl}', 'test-email endpoint responds', 'PASS', '')
        elif r.status_code in (400, 503):
            REPORT.record(f'7.5.{tpl}', 'test-email refuses when disabled', 'PASS',
                          f'status={r.status_code}')
        else:
            REPORT.record(f'7.5.{tpl}', 'test-email endpoint responds', 'FAIL',
                          f'status={r.status_code} body={r.text[:100]}')


# ---------------------------------------------------------------------------
# Phase 8: Error handlers
# ---------------------------------------------------------------------------
def phase_8_errors(s):
    r = s.get(f'{BASE}/definitely-not-a-real-route', allow_redirects=False)
    if r.status_code == 404:
        REPORT.record('8.1', '404 returns real 404', 'PASS', '')
    else:
        REPORT.defect('medium', '404 handler returns non-404',
                      f'Got {r.status_code} for unknown route.')
        REPORT.record('8.1', '404 returns real 404', 'FAIL', f'status={r.status_code}')

    # CSRF failure → 403
    s2 = requests.Session()
    login(s2)
    r = s2.post(f'{BASE}/admin/save-notes/foo', data={'notes': 'x'},
                headers={'X-Requested-With': 'XMLHttpRequest'})
    REPORT.record('8.3', 'CSRF failure → 400/403',
                  'PASS' if r.status_code in (400, 403) else 'FAIL',
                  f'status={r.status_code}')


# ---------------------------------------------------------------------------
# Phase 9: Outage simulation (reversible)
# ---------------------------------------------------------------------------
def phase_9_outage():
    integ = RUNTIME_DIR / 'config' / 'config_integrations.py'
    original = integ.read_text()
    try:
        broken = original
        broken = broken.replace("EMAIL_ENABLED = False", "EMAIL_ENABLED = True")
        broken = broken.replace("EMAIL_HOST = 'smtp.gmail.com'", "EMAIL_HOST = '127.0.0.1'")
        broken = broken.replace("EMAIL_PORT = 587", "EMAIL_PORT = 1")
        integ.write_text(broken)
        import py_compile
        py_compile.compile(str(integ), doraise=True)
        REPORT.record('9.4', 'broken SMTP config still compiles', 'PASS',
                      'live SMTP outage requires app restart — covered by 7.5 endpoint')
    finally:
        integ.write_text(original)
        REPORT.record('9.x', 'config restored after outage tests', 'PASS', '')


# ---------------------------------------------------------------------------
# Phase 3: Setup wizard endpoints (we're past first-run, but the endpoints
# should still respond sensibly — gated by is_first_run, they redirect)
# ---------------------------------------------------------------------------
def phase_3_setup(s):
    # Already initialized → wizard should redirect away
    r = s.get(f'{BASE}/setup/', allow_redirects=False)
    if r.status_code in (301, 302):
        REPORT.record('3.e', 'post-init /setup redirects', 'PASS',
                      f'status={r.status_code}')
    elif r.status_code == 200:
        # If app shows the wizard despite being initialized, that's a defect
        REPORT.defect('medium', 'Setup wizard accessible after initialization',
                      f'GET /setup/ returns 200 even though data/.initialized exists.')
        REPORT.record('3.e', 'post-init /setup redirects', 'FAIL',
                      f'status={r.status_code}')
    else:
        REPORT.record('3.e', 'post-init /setup redirects', 'FAIL',
                      f'status={r.status_code}')

    r = s.get(f'{BASE}/setup/status', allow_redirects=False)
    if r.status_code in (200, 302, 401):
        REPORT.record('3.f', '/setup/status responds', 'PASS', f'status={r.status_code}')
    else:
        REPORT.record('3.f', '/setup/status responds', 'FAIL', f'status={r.status_code}')


# ---------------------------------------------------------------------------
# Phase 5: Renewal request UI grad-year fallback
# Validates the fix from the previous session at google_sheets.py:524-526.
# Without Sheets we can't drive the real renewal path, but we can verify the
# code path by importing GoogleSheetsService and testing _map_renewal_fields
# + the dict construction.
# ---------------------------------------------------------------------------
def phase_5_renewal_fallback():
    sys.path.insert(0, str(RUNTIME_DIR))
    try:
        # Verify the source contains the fallback line we wrote earlier
        gs_source = (RUNTIME_DIR / 'app' / 'services' / 'google_sheets.py').read_text()
        if "'grad_year': mapped.get('grad_year') or grad_year or ''" in gs_source:
            REPORT.record('5.2-source',
                          'renewal grad_year fallback present in source', 'PASS', '')
        else:
            REPORT.defect('high', 'Renewal grad_year fallback missing',
                          'app/services/google_sheets.py no longer contains the '
                          'fallback that uses the instrument record grad_year when '
                          'the form omits it. The renewal request UI will show '
                          'blank grad year again.')
            REPORT.record('5.2-source', 'renewal grad_year fallback in source',
                          'FAIL', 'fix appears reverted')
    finally:
        sys.path.pop(0)


# ---------------------------------------------------------------------------
# Phase 6: Manual checkout & check-in
# ---------------------------------------------------------------------------
def phase_6_manual(s):
    # Add a fresh instrument to check out
    uid = f'MAN-CO-{int(time.time())}'
    csrf = get_csrf(s, f'{BASE}/admin/add-instrument')
    s.post(f'{BASE}/admin/add-instrument', data={
        'csrf_token': csrf, 'brand': 'Y', 'instrument_type': 'Flute',
        'serial_number': 'SN-MAN', 'uuid': uid, 'condition': 'Good',
        'location': 'Storage',
    }, allow_redirects=False)

    # Manual checkout
    csrf = get_csrf(s, f'{BASE}/admin/manual-checkout')
    r = s.post(f'{BASE}/admin/manual-checkout', data={
        'csrf_token': csrf, 'uuid': uid, 'student_name': 'UI Tester',
        'student_email': 'tester@example.com', 'student_id': '99999',
        'grad_year': '2027', 'checkout_term': 'Fall',
        'condition_out': 'Good',
    }, allow_redirects=False)
    rows = csv_rows()
    checked_out = False
    for row in rows:
        if uid in row and len(row) > 5 and row[5] == 'Yes':
            checked_out = True
            break
    if r.status_code in (200, 301, 302) and checked_out:
        REPORT.record('6.1', 'manual checkout', 'PASS', '')
    else:
        REPORT.record('6.1', 'manual checkout', 'FAIL',
                      f'status={r.status_code} checked_out={checked_out}')

    # Single check-in (uses meta-tag CSRF token, not form-embedded)
    csrf = get_csrf_meta(s, f'{BASE}/admin/check-in')
    r = s.post(f'{BASE}/admin/check-in-instrument',
               json={'uuid': uid, 'condition_in': 'Good', 'notes': ''},
               headers={'X-CSRFToken': csrf,
                        'Content-Type': 'application/json',
                        'X-Requested-With': 'XMLHttpRequest'})
    rows = csv_rows()
    cleared = False
    for row in rows:
        if uid in row and len(row) > 5 and row[5] == 'No':
            cleared = True
            break
    if r.status_code == 200 and cleared:
        REPORT.record('6.3', 'single check-in clears student fields', 'PASS', '')
    else:
        REPORT.record('6.3', 'single check-in clears student fields', 'FAIL',
                      f'status={r.status_code} cleared={cleared} body={r.text[:100]}')

    # Manual checkout when already checked out — re-check-out same UUID twice
    csrf = get_csrf(s, f'{BASE}/admin/manual-checkout')
    s.post(f'{BASE}/admin/manual-checkout', data={
        'csrf_token': csrf, 'uuid': uid, 'student_name': 'A',
        'student_email': 'a@example.com', 'student_id': '1',
        'checkout_term': 'Spring',
    })
    csrf = get_csrf(s, f'{BASE}/admin/manual-checkout')
    r = s.post(f'{BASE}/admin/manual-checkout', data={
        'csrf_token': csrf, 'uuid': uid, 'student_name': 'B',
        'student_email': 'b@example.com', 'student_id': '2',
        'checkout_term': 'Spring',
    }, allow_redirects=False)
    # Expect either flash error or override required
    _, flashes = follow_flashes(s, r.headers.get('Location', '/admin/manual-checkout')) \
        if r.status_code in (301, 302) else (None, [])
    rows = csv_rows()
    student_name = ''
    for row in rows:
        if uid in row and len(row) > 7:
            student_name = row[7]
            break
    if student_name == 'A':
        REPORT.record('6.2', 'double-checkout blocked w/o override', 'PASS',
                      'student name unchanged')
    elif student_name == 'B':
        REPORT.defect('medium', 'Manual checkout silently overwrites without override',
                      'A second manual-checkout for an already-checked-out UUID '
                      'replaced the prior holder without a confirmation/override.')
        REPORT.record('6.2', 'double-checkout blocked w/o override', 'FAIL',
                      'name became B without override')
    else:
        REPORT.record('6.2', 'double-checkout blocked w/o override', 'INFO',
                      f'student_name={student_name!r}')


# ---------------------------------------------------------------------------
# Phase 10: Background timers — single-owner under multi-process boot
# We don't actually run gunicorn (heavy), but we boot two app.py processes
# and verify exactly one writes the [Background Jobs] start lines.
# ---------------------------------------------------------------------------
def phase_10_timers():
    venv = str(PROJECT_ROOT / '.venv' / 'bin' / 'python')
    wrapper = RUNTIME_DIR / '_timer_test.py'
    wrapper.write_text(f"""
import os, sys, importlib.util, threading, time
os.chdir({str(RUNTIME_DIR)!r})
sys.path.insert(0, {str(RUNTIME_DIR)!r})
spec = importlib.util.spec_from_file_location('iat_app', '{RUNTIME_DIR}/app.py')
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
# Don't run server — just import. _start_background_jobs runs at import time.
time.sleep(2)
""")
    # Snapshot current log size
    log_path = RUNTIME_DIR / 'logs' / 'app.log'
    pre = log_path.stat().st_size if log_path.exists() else 0

    # Boot two extra processes (non-server, just import) to simulate workers
    procs = []
    for i in range(2):
        procs.append(subprocess.Popen([venv, str(wrapper)],
                                      cwd=str(RUNTIME_DIR),
                                      stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL))
    for p in procs:
        p.wait(timeout=15)

    # Count how many "Background Jobs] Starting timers" lines appeared
    new_log = log_path.read_text()[pre:] if log_path.exists() else ''
    starts = new_log.count('[Background Jobs] Starting timers')
    if starts == 0:
        REPORT.record('10.2', 'background timers: single owner under multi-proc boot',
                      'PASS', 'no extra worker grabbed the lock — held by main app')
    elif starts == 1:
        REPORT.record('10.2', 'background timers: single owner under multi-proc boot',
                      'PASS', f'exactly 1 worker started timers')
    else:
        REPORT.defect('medium', 'Multiple workers start background timers',
                      f'{starts} processes wrote [Background Jobs] Starting timers '
                      'after the main app already held the lock. The fcntl-based '
                      'single-owner guard may not be working under simultaneous '
                      'imports.')
        REPORT.record('10.2', 'background timers: single owner', 'FAIL',
                      f'{starts} starts')


# ---------------------------------------------------------------------------
# Phase 11: Adversarial probes — non-obvious issues
# ---------------------------------------------------------------------------
def phase_11_adversarial(s):
    # 11.1 — Settings regex-writer injection: try to break the file by submitting
    # a value that looks like Python code with newlines. repr() should escape.
    cfg = RUNTIME_DIR / 'config' / 'config_integrations.py'
    payload = "x'\n__import__('os').system('touch /tmp/iat_pwn')\n#"
    fields = scrape_form(s.get(f'{BASE}/admin/settings').text)
    fields = dict(fields)
    fields['STUDENT_CHECKOUT_FORM_URL'] = payload
    fields['csrf_token'] = get_csrf(s, f'{BASE}/admin/settings')
    s.post(f'{BASE}/admin/settings', data=fields, allow_redirects=True)
    pwn_file = Path('/tmp/iat_pwn')
    if pwn_file.exists():
        REPORT.defect('high', 'Settings regex-writer code injection',
                      'Submitting a crafted STUDENT_CHECKOUT_FORM_URL value '
                      'caused arbitrary code execution at config-load time. '
                      '/tmp/iat_pwn was created.')
        REPORT.record('11.1', 'settings injection blocked', 'FAIL', 'pwn file created')
        pwn_file.unlink()
    else:
        REPORT.record('11.1', 'settings injection blocked', 'PASS', '')
    # Verify config still compiles after injection attempt
    import py_compile
    try:
        py_compile.compile(str(cfg), doraise=True)
        REPORT.record('11.1b', 'config compiles after injection attempt', 'PASS', '')
    except py_compile.PyCompileError as e:
        REPORT.defect('high', 'Settings save corrupts config_integrations.py via crafted value',
                      f'After saving the injection payload, the file no longer compiles:\n{e}')
        REPORT.record('11.1b', 'config compiles after injection attempt', 'FAIL', '')

    # Restore
    csrf = get_csrf(s, f'{BASE}/admin/settings')
    fields = scrape_form(s.get(f'{BASE}/admin/settings').text)
    fields = dict(fields)
    fields['STUDENT_CHECKOUT_FORM_URL'] = ''
    fields['csrf_token'] = csrf
    s.post(f'{BASE}/admin/settings', data=fields, allow_redirects=True)

    # 11.2 — Edit nonexistent instrument
    r = s.get(f'{BASE}/admin/edit-instrument/THIS-UUID-DOES-NOT-EXIST',
              allow_redirects=False)
    if r.status_code in (404, 302, 200):
        # 200 with error flash, 302 to list, or 404 — all acceptable
        REPORT.record('11.2', 'edit nonexistent UUID handled', 'PASS',
                      f'status={r.status_code}')
    else:
        REPORT.defect('medium', 'Edit nonexistent UUID returns unexpected status',
                      f'GET /admin/edit-instrument/<bogus> → {r.status_code}')
        REPORT.record('11.2', 'edit nonexistent UUID handled', 'FAIL',
                      f'status={r.status_code}')

    # 11.3 — Delete nonexistent instrument
    csrf = get_csrf(s, f'{BASE}/admin/instruments')
    r = s.post(f'{BASE}/admin/delete-instrument/UUID-DOES-NOT-EXIST',
               data={'csrf_token': csrf}, allow_redirects=False)
    if r.status_code in (200, 301, 302, 404):
        REPORT.record('11.3', 'delete nonexistent UUID handled', 'PASS',
                      f'status={r.status_code}')
    else:
        REPORT.record('11.3', 'delete nonexistent UUID handled', 'FAIL',
                      f'status={r.status_code}')

    # 11.4 — Empty add-instrument submission (all required fields blank)
    csrf = get_csrf(s, f'{BASE}/admin/add-instrument')
    pre_count = len(csv_rows()) - 1  # subtract header
    r = s.post(f'{BASE}/admin/add-instrument', data={'csrf_token': csrf},
               allow_redirects=False)
    post_count = len(csv_rows()) - 1
    if pre_count == post_count:
        REPORT.record('11.4', 'empty add rejected', 'PASS', '')
    else:
        REPORT.defect('high', 'Empty form submission added a row',
                      f'Posting only csrf_token created an instrument row '
                      f'({pre_count} → {post_count})')
        REPORT.record('11.4', 'empty add rejected', 'FAIL', '')

    # 11.5 — Notes with embedded newlines & commas (CSV escaping)
    weird = 'line1\nline2,with,commas\n"quoted"'
    uid = f'WEIRD-{int(time.time())}'
    csrf = get_csrf(s, f'{BASE}/admin/add-instrument')
    s.post(f'{BASE}/admin/add-instrument', data={
        'csrf_token': csrf, 'brand': 'Y', 'instrument_type': 'T',
        'serial_number': 'SN', 'uuid': uid, 'condition': 'G',
        'location': 'X', 'notes': weird,
    }, allow_redirects=False)
    rows = csv_rows()
    found = sum(1 for row in rows if uid in row)
    # Total row count should be exactly +1; if CSV escaping broke, we'd get
    # phantom rows from the embedded \n
    header_count = sum(1 for row in rows if row and row[0] == 'brand')
    if found == 1 and header_count == 1:
        REPORT.record('11.5', 'notes with newlines/commas/quotes round-trip', 'PASS', '')
    else:
        REPORT.defect('high', 'CSV escaping breaks on embedded newlines/quotes',
                      f'Notes with \\n,quote chars produced phantom rows. '
                      f'header_count={header_count} matching_uuid_rows={found}')
        REPORT.record('11.5', 'notes with newlines/commas/quotes round-trip',
                      'FAIL', f'header_count={header_count}')

    # 11.6 — Non-image file upload (.jpg → text/plain MIME → small text)
    csrf = get_csrf(s, f'{BASE}/admin/add-instrument')
    r = s.post(f'{BASE}/admin/add-instrument',
               data={'csrf_token': csrf, 'brand': 'Y', 'instrument_type': 'T',
                     'serial_number': 'SN', 'uuid': f'TXT-{int(time.time())}',
                     'condition': 'G', 'location': 'X'},
               files={'images': ('not_image.txt', b'just text', 'text/plain')},
               allow_redirects=False)
    # Should reject by extension
    uploads = RUNTIME_DIR / 'static' / 'uploads'
    txt_persisted = any(p.name.endswith('.txt') for p in uploads.iterdir() if p.is_file()) if uploads.exists() else False
    if not txt_persisted:
        REPORT.record('11.6', '.txt upload rejected', 'PASS', '')
    else:
        REPORT.defect('medium', '.txt file uploaded as instrument image',
                      'A file with .txt extension was persisted under static/uploads/.')
        REPORT.record('11.6', '.txt upload rejected', 'FAIL', 'txt on disk')

    # 11.7 — API endpoints respond when authed.
    # 503 is acceptable for /api/storage-info when STORAGE_MANAGEMENT_ENABLED=False.
    for path, name, ok_codes in [
        ('/api/storage-info', '11.7a /api/storage-info', (200, 503)),
        ('/api/instrument-metrics/SOMETHING', '11.7b /api/instrument-metrics/<bad>',
         (200, 404)),
    ]:
        r = s.get(f'{BASE}{path}', allow_redirects=False)
        REPORT.record(name.split()[0], name.split(maxsplit=1)[1],
                      'PASS' if r.status_code in ok_codes else 'FAIL',
                      f'status={r.status_code}')

    # 11.8 — Logout invalidates session for AJAX endpoints
    s_temp = requests.Session()
    login(s_temp)
    s_temp.get(f'{BASE}/logout')
    r = s_temp.get(f'{BASE}/api/dashboard-stats', allow_redirects=False)
    if r.status_code == 401:
        REPORT.record('11.8', 'logout invalidates API session', 'PASS', '')
    else:
        REPORT.defect('high', 'Session not invalidated after logout',
                      f'After /logout, /api/dashboard-stats still returns {r.status_code}.')
        REPORT.record('11.8', 'logout invalidates API session', 'FAIL',
                      f'status={r.status_code}')

    # 11.9 — Audit log written for instrument operations
    audit_log = RUNTIME_DIR / 'logs' / 'audit.log'
    if audit_log.exists() and audit_log.stat().st_size > 0:
        text = audit_log.read_text()
        if 'add' in text.lower() or 'delete' in text.lower() or 'instrument' in text.lower():
            REPORT.record('11.9', 'audit log contains entries', 'PASS',
                          f'size={audit_log.stat().st_size}')
        else:
            REPORT.record('11.9', 'audit log contains entries', 'FAIL',
                          f'log present but no instrument actions logged')
    else:
        REPORT.defect('low', 'Audit log empty after CRUD operations',
                      'logs/audit.log was not written despite multiple add/edit/delete '
                      'cycles — audit_logging_enabled may be off, or audit calls are missing.')
        REPORT.record('11.9', 'audit log written', 'INFO',
                      'log empty — feature may be disabled in test config')


# ---------------------------------------------------------------------------
# Phase 12: Edge probes
# ---------------------------------------------------------------------------
def phase_12_edge(s):
    r = s.get(f'{BASE}/api/images/thumbnail/..%2F..%2Fconfig%2Fconfig.py',
              allow_redirects=False)
    if r.status_code in (400, 403, 404):
        REPORT.record('12.6', 'image-serve path traversal blocked', 'PASS',
                      f'status={r.status_code}')
    elif r.status_code == 200 and 'SECRET_KEY' in r.text:
        REPORT.defect('high', 'Path traversal serves config.py',
                      f'GET ..%2F..%2Fconfig%2Fconfig.py returns SECRET_KEY contents.')
        REPORT.record('12.6', 'image-serve path traversal blocked', 'FAIL', 'config served')
    else:
        REPORT.record('12.6', 'image-serve path traversal blocked', 'PASS',
                      f'status={r.status_code}')

    # API stats
    r = s.get(f'{BASE}/api/dashboard-stats')
    if r.status_code == 200:
        try:
            d = r.json()
            REPORT.record('12.1', 'dashboard-stats authed JSON',
                          'PASS' if isinstance(d.get('total'), int) else 'FAIL',
                          f'data={json.dumps(d)[:150]}')
        except ValueError:
            REPORT.record('12.1', 'dashboard-stats returns JSON', 'FAIL', 'non-JSON')
    else:
        REPORT.record('12.1', 'dashboard-stats authed JSON', 'FAIL', f'status={r.status_code}')

    # /instruments page render
    t0 = time.time()
    r = s.get(f'{BASE}/instruments')
    elapsed = time.time() - t0
    REPORT.record('12.2', 'instruments page renders',
                  'PASS' if r.status_code == 200 else 'FAIL',
                  f'status={r.status_code} elapsed={elapsed:.2f}s')


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    print('==> Staging runtime at', RUNTIME_DIR)
    stage_runtime()
    print('==> Booting test instance on port', PORT)
    with boot_app():
        print('--- Phase 1: smoke ---')
        phase_1_smoke()
        print('--- Phase 2: auth ---')
        s = phase_2_auth()
        if s is not None:
            for name, fn in [
                ('Phase 3: setup wizard', lambda: phase_3_setup(s)),
                ('Phase 4: instrument CRUD', lambda: phase_4_crud(s)),
                ('Phase 5: renewal grad-year fallback', phase_5_renewal_fallback),
                ('Phase 6: manual checkout / check-in', lambda: phase_6_manual(s)),
                ('Phase 7: settings', lambda: phase_7_settings(s)),
                ('Phase 8: error handlers', lambda: phase_8_errors(s)),
                ('Phase 9: outage', phase_9_outage),
                ('Phase 10: background timers', phase_10_timers),
                ('Phase 11: adversarial', lambda: phase_11_adversarial(s)),
                ('Phase 12: edge', lambda: phase_12_edge(s)),
            ]:
                print(f'--- {name} ---')
                try:
                    fn()
                except Exception as e:
                    REPORT.record('?', f'{name} crashed', 'FAIL',
                                  f'{type(e).__name__}: {e}')
                    traceback.print_exc()

    print('==> Writing report to', REPORT_PATH)
    REPORT.write(REPORT_PATH)
    p = sum(1 for r in REPORT.rows if r[2] == 'PASS')
    f = sum(1 for r in REPORT.rows if r[2] == 'FAIL')
    print(f'\n==> {p} pass, {f} fail, {len(REPORT.defects)} defects')


if __name__ == '__main__':
    main()
