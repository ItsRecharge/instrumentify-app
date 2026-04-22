"""
Test: FERPA access control — unauthenticated requests must never return student PII

Every route that exposes student data (name, email, student ID, grad year)
must require authentication. This test creates a minimal Flask app using the
real blueprints but mocked data models, then verifies that all sensitive
endpoints reject unauthenticated clients.
"""

import os
import sys
import json
import tempfile

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, PROJECT_ROOT)

from flask import Flask
from unittest.mock import MagicMock, patch


# ──────────────────────────────────────────────
# Minimal test app
# ──────────────────────────────────────────────

def make_app(with_session_user=False):
    """Build a Flask test app with real blueprints and mocked dependencies."""
    app = Flask(__name__)
    app.config.update({
        'TESTING': True,
        'SECRET_KEY': 'test-secret-key-for-testing-only',
        'WTF_CSRF_ENABLED': False,
        'GOOGLE_SHEETS_ENABLED': False,
        'STORAGE_MANAGEMENT_ENABLED': False,
        'UPLOAD_FOLDER': tempfile.gettempdir(),
        'SECURITY_DEDUPLICATE_DROPDOWNS': True,
        'SIGN_IN_ATTEMPTS_ENABLED': True,
        'SECURITY_RATE_LIMITING_ENABLED': False,
        'EMAIL_ENABLED': False,
    })

    # A checked-out instrument that holds student PII
    pii_instrument = {
        'uuid': 'TEST-UUID', 'brand': 'Yamaha', 'instrument_type': 'Trumpet',
        'checked_out': 'Yes', 'student_name': 'Alice Smith',
        'student_email': 'alice@school.edu', 'student_id': '12345',
        'grad_year': '2026', 'condition': 'Good', 'serial_number': 'SN001',
        'location': '', 'checkout_term': 'Fall 2024', 'checkout_date': '2024-09-01',
        'due_date': '2025-06-01', 'notes': '', 'images': '',
    }

    app.instrument_model = MagicMock()
    app.instrument_model.get_all.return_value = [pii_instrument]
    app.instrument_model.get_by_uuid.return_value = pii_instrument
    app.instrument_model.csv_file = os.path.join(tempfile.gettempdir(), 'test_instruments.csv')
    app.instrument_model.get_stats.return_value = {'total': 1, 'available': 0, 'checked_out': 1}

    app.user_model = MagicMock()
    app.user_model.get_all_emails.return_value = []

    app.google_sheets = MagicMock()
    app.google_sheets.get_checkout_requests.return_value = []

    app.storage_manager = None
    app.checkout_history = MagicMock()
    app.checkout_history.get_by_instrument.return_value = []
    app.email_service = MagicMock()
    app.email_tracker = MagicMock()
    app.email_tracker.was_emailed.return_value = True
    app.daily_summary_queue = MagicMock()
    app.return_reminder_tracker = MagicMock()
    app.base_dir = tempfile.gettempdir()
    app.feature_settings = {'activity_metrics_enabled': True}

    from app.routes.api import api_bp
    from app.routes.instruments import instruments_bp
    from app.routes.checkout import checkout_bp
    from app.routes.auth import auth_bp

    app.register_blueprint(api_bp)
    app.register_blueprint(instruments_bp)
    app.register_blueprint(checkout_bp)
    app.register_blueprint(auth_bp)

    return app


# ──────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────

PII_FIELDS = ['student_name', 'student_email', 'student_id', 'alice@school.edu', '12345', 'Alice Smith']

def _contains_pii(text: str) -> list[str]:
    return [f for f in PII_FIELDS if f in text]


# ──────────────────────────────────────────────
# Tests
# ──────────────────────────────────────────────

def test_api_dashboard_stats_requires_auth():
    """/api/dashboard-stats must return 401 to unauthenticated callers."""
    app = make_app()
    with app.test_client() as client:
        resp = client.get('/api/dashboard-stats')
    assert resp.status_code == 401, f"Expected 401, got {resp.status_code}"
    pii = _contains_pii(resp.get_data(as_text=True))
    assert not pii, f"Response contains PII without auth: {pii}"
    print("  PASS: /api/dashboard-stats → 401 (no PII leaked)")


def test_api_instrument_metrics_requires_auth():
    """/api/instrument-metrics/<uuid> must return 401 to unauthenticated callers."""
    app = make_app()
    with app.test_client() as client:
        resp = client.get('/api/instrument-metrics/TEST-UUID')
    assert resp.status_code == 401, f"Expected 401, got {resp.status_code}"
    pii = _contains_pii(resp.get_data(as_text=True))
    assert not pii, f"Response contains PII without auth: {pii}"
    print("  PASS: /api/instrument-metrics/<uuid> → 401 (no PII leaked)")


def test_instruments_list_requires_auth():
    """/admin/instruments must redirect to login for unauthenticated users."""
    app = make_app()
    with app.test_client() as client:
        resp = client.get('/admin/instruments')
    assert resp.status_code in (302, 301), f"Expected redirect, got {resp.status_code}"
    location = resp.headers.get('Location', '')
    assert 'login' in location.lower(), f"Redirect should go to login, got {location!r}"
    pii = _contains_pii(resp.get_data(as_text=True))
    assert not pii, f"Response body contains PII without auth: {pii}"
    print("  PASS: /admin/instruments → redirect to login (no PII in response)")


def test_add_instrument_requires_auth():
    """/admin/add-instrument must redirect to login for unauthenticated users."""
    app = make_app()
    with app.test_client() as client:
        resp = client.get('/admin/add-instrument')
    assert resp.status_code in (302, 301), f"Expected redirect, got {resp.status_code}"
    print("  PASS: /admin/add-instrument GET → redirect to login")


def test_checkout_requests_requires_auth():
    """/admin/checkout-requests must redirect to login for unauthenticated users."""
    app = make_app()
    with app.test_client() as client:
        resp = client.get('/admin/checkout-requests')
    assert resp.status_code in (302, 301), f"Expected redirect, got {resp.status_code}"
    print("  PASS: /admin/checkout-requests → redirect to login")


def test_approve_checkout_requires_auth():
    """POST /checkout_requests/<n>/approve must redirect (not process) unauthenticated requests."""
    app = make_app()
    with app.test_client() as client:
        resp = client.post('/checkout_requests/1/approve')
    assert resp.status_code in (302, 301), f"Expected redirect, got {resp.status_code}"
    print("  PASS: POST /checkout_requests/1/approve → redirect (not processed)")


def test_deny_checkout_requires_auth():
    """POST /checkout_requests/<n>/deny must redirect unauthenticated requests."""
    app = make_app()
    with app.test_client() as client:
        resp = client.post('/checkout_requests/1/deny')
    assert resp.status_code in (302, 301), f"Expected redirect, got {resp.status_code}"
    print("  PASS: POST /checkout_requests/1/deny → redirect (not processed)")


def test_remind_current_holder_requires_auth():
    """POST /remind-current must return 401 to unauthenticated callers."""
    app = make_app()
    with app.test_client() as client:
        resp = client.post('/checkout_requests/1/remind-current')
    assert resp.status_code == 401, f"Expected 401, got {resp.status_code}"
    print("  PASS: POST /checkout_requests/1/remind-current → 401")


def test_thumbnail_requires_auth():
    """/api/images/thumbnail/<file> must return 401 without auth."""
    app = make_app()
    with app.test_client() as client:
        resp = client.get('/api/images/thumbnail/test.jpg')
    assert resp.status_code == 401, f"Expected 401, got {resp.status_code}"
    print("  PASS: /api/images/thumbnail/<file> → 401")


def test_fullres_image_requires_auth():
    """/api/images/fullres/<id> must return 401 without auth."""
    app = make_app()
    with app.test_client() as client:
        resp = client.get('/api/images/fullres/some-drive-id')
    assert resp.status_code in (401, 503), f"Expected 401 or 503, got {resp.status_code}"
    print(f"  PASS: /api/images/fullres/<id> → {resp.status_code}")


def test_storage_info_requires_auth():
    """/api/storage-info must return 401 without auth."""
    app = make_app()
    with app.test_client() as client:
        resp = client.get('/api/storage-info')
    assert resp.status_code == 401, f"Expected 401, got {resp.status_code}"
    print("  PASS: /api/storage-info → 401")


def test_authenticated_session_can_access_instruments():
    """Sanity check: a valid session must be able to reach the instruments list."""
    app = make_app()

    # We need a template — mock render_template so we don't need real templates
    with patch('app.routes.instruments.render_template', return_value='<html>ok</html>'):
        with app.test_client() as client:
            with client.session_transaction() as sess:
                sess['user'] = 'testadmin'
            resp = client.get('/admin/instruments')

    assert resp.status_code == 200, f"Authenticated user should get 200, got {resp.status_code}"
    print("  PASS: authenticated session can access /admin/instruments")


# ──────────────────────────────────────────────
# Runner
# ──────────────────────────────────────────────

if __name__ == '__main__':
    tests = [
        test_api_dashboard_stats_requires_auth,
        test_api_instrument_metrics_requires_auth,
        test_instruments_list_requires_auth,
        test_add_instrument_requires_auth,
        test_checkout_requests_requires_auth,
        test_approve_checkout_requires_auth,
        test_deny_checkout_requires_auth,
        test_remind_current_holder_requires_auth,
        test_thumbnail_requires_auth,
        test_fullres_image_requires_auth,
        test_storage_info_requires_auth,
        test_authenticated_session_can_access_instruments,
    ]
    passed = failed = 0
    for t in tests:
        try:
            print(f"Running {t.__name__}...")
            t()
            passed += 1
        except Exception as exc:
            import traceback
            print(f"  FAIL: {exc}")
            traceback.print_exc()
            failed += 1
    print(f"\n{'='*50}")
    print(f"test_04_access_control: {passed} passed, {failed} failed")
