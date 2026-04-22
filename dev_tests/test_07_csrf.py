"""
Test: CSRF protection

Flask-WTF's CSRFProtect must block all state-changing POST/DELETE requests
that lack a valid CSRF token when SECURITY_CSRF_ENABLED=True.

Also tests:
- A request WITH a valid token is not blocked by CSRF (may fail for other reasons)
- GET requests are never CSRF-blocked
- The CSRF token endpoint (if any) is accessible
"""

import os
import sys
import tempfile
from unittest.mock import MagicMock, patch

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, PROJECT_ROOT)

from flask import Flask
from flask_wtf.csrf import CSRFProtect, generate_csrf


# ──────────────────────────────────────────────
# Test app factory
# ──────────────────────────────────────────────

def _make_csrf_app(csrf_enabled: bool = True):
    app = Flask(__name__, template_folder=os.path.join(PROJECT_ROOT, 'templates'))
    app.config.update({
        'TESTING': True,
        'SECRET_KEY': 'csrf-test-secret-key-long-enough',
        'WTF_CSRF_ENABLED': csrf_enabled,
        'WTF_CSRF_TIME_LIMIT': 3600,
        'GOOGLE_SHEETS_ENABLED': False,
        'STORAGE_MANAGEMENT_ENABLED': False,
        'UPLOAD_FOLDER': tempfile.gettempdir(),
        'SIGN_IN_ATTEMPTS_ENABLED': True,
        'SECURITY_RATE_LIMITING_ENABLED': False,
        'EMAIL_ENABLED': False,
    })

    if csrf_enabled:
        CSRFProtect(app)

    app.instrument_model = MagicMock()
    app.instrument_model.get_all.return_value = []
    app.instrument_model.get_by_uuid.return_value = None
    app.instrument_model.csv_file = os.path.join(tempfile.gettempdir(), 'csrf_test.csv')

    app.user_model = MagicMock()
    app.user_model.authenticate.return_value = None  # Always deny login for isolation
    app.google_sheets = MagicMock()
    app.google_sheets.get_checkout_requests.return_value = []
    app.storage_manager = None
    app.checkout_history = MagicMock()
    app.email_service = MagicMock()
    app.email_tracker = MagicMock()
    app.email_tracker.was_emailed.return_value = True
    app.daily_summary_queue = MagicMock()
    app.return_reminder_tracker = MagicMock()
    app.base_dir = tempfile.gettempdir()
    app.feature_settings = {}

    from app.routes.auth import auth_bp
    from app.routes.checkout import checkout_bp
    from app.routes.instruments import instruments_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(checkout_bp)
    app.register_blueprint(instruments_bp)

    return app


def _get_csrf_token(client, app):
    """Extract a valid CSRF token by making a GET request inside the app context."""
    with app.test_request_context('/login'):
        from flask import session as flask_session
        with app.test_client() as c:
            # GET /login sets up a session; generate_csrf() within that context
            c.get('/login')
        token = generate_csrf()
    return token


# ──────────────────────────────────────────────
# Tests
# ──────────────────────────────────────────────

def test_post_without_token_returns_400():
    """POST to login without a CSRF token must be rejected with 400."""
    app = _make_csrf_app(csrf_enabled=True)
    with app.test_client() as client:
        resp = client.post('/login', data={'email': 'admin@test.com', 'password': 'secret'})
    assert resp.status_code == 400, (
        f"CSRF: POST without token must return 400, got {resp.status_code}\n"
        f"Body snippet: {resp.get_data(as_text=True)[:300]}"
    )
    print("  PASS: POST /login without CSRF token → 400")


def test_get_requests_not_csrf_blocked():
    """GET requests must never be blocked by CSRF protection."""
    app = _make_csrf_app(csrf_enabled=True)
    with app.test_client() as client:
        resp = client.get('/login')
    assert resp.status_code != 400, f"GET should not be CSRF-blocked, got {resp.status_code}"
    assert resp.status_code in (200, 301, 302), f"Expected 200/redirect for GET /login, got {resp.status_code}"
    print(f"  PASS: GET /login with CSRF enabled → {resp.status_code} (not blocked)")


def test_post_approve_without_token_returns_400():
    """POST to approve a checkout without a CSRF token must be rejected."""
    app = _make_csrf_app(csrf_enabled=True)
    with app.test_client() as client:
        with client.session_transaction() as sess:
            sess['user'] = 'testadmin'
        resp = client.post('/checkout_requests/1/approve')
    assert resp.status_code == 400, (
        f"CSRF: approve POST without token must return 400, got {resp.status_code}"
    )
    print("  PASS: POST /checkout_requests/1/approve without token → 400")


def test_post_deny_without_token_returns_400():
    """POST to deny a checkout without a CSRF token must be rejected."""
    app = _make_csrf_app(csrf_enabled=True)
    with app.test_client() as client:
        with client.session_transaction() as sess:
            sess['user'] = 'testadmin'
        resp = client.post('/checkout_requests/1/deny', data={'reason': 'test'})
    assert resp.status_code == 400, (
        f"CSRF: deny POST without token must return 400, got {resp.status_code}"
    )
    print("  PASS: POST /checkout_requests/1/deny without token → 400")


def test_post_with_valid_token_passes_csrf():
    """POST with a valid CSRF token must NOT be blocked with 400 by CSRF middleware."""
    app = _make_csrf_app(csrf_enabled=True)
    with app.test_client() as client:
        # Step 1: GET to establish a session (CSRF token stored in session cookie)
        client.get('/login')

        # Step 2: Retrieve the token from the session
        with client.session_transaction() as sess:
            # Flask-WTF stores the CSRF token in the session under 'csrf_token'
            # We generate a valid one within this session
            pass

        # Step 3: Generate token within app context tied to this client's session
        with app.test_request_context():
            token = generate_csrf()

        # Step 4: POST with token in form data
        resp = client.post('/login', data={
            'email': 'admin@test.com',
            'password': 'wrong-password',
            'csrf_token': token,
        })

    # Must not be 400 (CSRF block). May be 200 (login page re-rendered) or 302 (redirect).
    assert resp.status_code != 400, (
        f"Valid CSRF token should not be blocked by CSRF middleware, got {resp.status_code}"
    )
    print(f"  PASS: POST with CSRF token → {resp.status_code} (not CSRF blocked)")


def test_csrf_disabled_allows_post():
    """When CSRF is disabled (dev/testing mode), POST must succeed without a token.

    Tests via a route that redirects rather than rendering a template, to avoid
    the csrf_token() Jinja2 helper being unavailable when CSRF is disabled.
    """
    app = _make_csrf_app(csrf_enabled=False)
    with app.test_client() as client:
        # /checkout_requests/1/deny redirects to login (no CSRF token needed) when unauthenticated
        resp = client.post('/checkout_requests/1/deny', data={'reason': 'test'})
    # Should not be 400 (CSRF block); unauthenticated → redirect to login
    assert resp.status_code != 400, (
        f"With CSRF disabled, POST must not return 400, got {resp.status_code}"
    )
    assert resp.status_code in (302, 301), (
        f"Unauthenticated POST with CSRF disabled should redirect to login, got {resp.status_code}"
    )
    print(f"  PASS: CSRF disabled → POST returns {resp.status_code} (not 400)")


def test_token_in_header_also_accepted():
    """Flask-WTF accepts the CSRF token in the X-CSRFToken header (used by AJAX)."""
    app = _make_csrf_app(csrf_enabled=True)
    with app.test_client() as client:
        client.get('/login')  # Establish session

        with app.test_request_context():
            token = generate_csrf()

        resp = client.post(
            '/login',
            data={'email': 'admin@test.com', 'password': 'secret'},
            headers={'X-CSRFToken': token},
        )
    assert resp.status_code != 400, (
        f"Token in X-CSRFToken header should be accepted, got {resp.status_code}"
    )
    print(f"  PASS: X-CSRFToken header accepted → {resp.status_code}")


def test_wrong_token_rejected():
    """A POST with a garbage CSRF token must still return 400."""
    app = _make_csrf_app(csrf_enabled=True)
    with app.test_client() as client:
        client.get('/login')
        resp = client.post('/login', data={
            'email': 'admin@test.com',
            'password': 'secret',
            'csrf_token': 'this-is-not-a-valid-csrf-token',
        })
    assert resp.status_code == 400, (
        f"Garbage CSRF token must return 400, got {resp.status_code}"
    )
    print("  PASS: garbage CSRF token → 400")


# ──────────────────────────────────────────────
# Runner
# ──────────────────────────────────────────────

if __name__ == '__main__':
    tests = [
        test_post_without_token_returns_400,
        test_get_requests_not_csrf_blocked,
        test_post_approve_without_token_returns_400,
        test_post_deny_without_token_returns_400,
        test_post_with_valid_token_passes_csrf,
        test_csrf_disabled_allows_post,
        test_token_in_header_also_accepted,
        test_wrong_token_rejected,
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
    print(f"test_07_csrf: {passed} passed, {failed} failed")
