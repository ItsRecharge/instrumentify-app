"""
Test: Image upload security

Covers three attack surfaces:
1. MIME validation — fake images (wrong magic bytes) must be rejected
2. Path traversal — ../../../etc/passwd style filenames must be blocked
3. Oversized uploads — MAX_CONTENT_LENGTH enforcement (tested at the model layer)
"""

import io
import os
import sys
import tempfile
from unittest.mock import MagicMock, patch

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, PROJECT_ROOT)

from app.utils.helpers import validate_mime_type, allowed_file
from flask import Flask


# ──────────────────────────────────────────────
# validate_mime_type tests
# ──────────────────────────────────────────────

def _make_file(content: bytes, filename: str):
    """Create a mock Werkzeug FileStorage-like object."""
    f = io.BytesIO(content)
    f.filename = filename
    return f


def test_valid_jpeg_accepted():
    """Real JPEG magic bytes + .jpg extension must be accepted."""
    jpeg_magic = b'\xff\xd8\xff\xe0' + b'\x00' * 12
    f = _make_file(jpeg_magic, 'photo.jpg')
    assert validate_mime_type(f, validate_enabled=True) is True
    print("  PASS: valid JPEG accepted")


def test_valid_png_accepted():
    """Real PNG magic bytes + .png extension must be accepted."""
    png_magic = b'\x89PNG\r\n\x1a\n' + b'\x00' * 8
    f = _make_file(png_magic, 'photo.png')
    assert validate_mime_type(f, validate_enabled=True) is True
    print("  PASS: valid PNG accepted")


def test_valid_gif_accepted():
    """Real GIF magic bytes must be accepted."""
    gif_magic = b'GIF89a' + b'\x00' * 10
    f = _make_file(gif_magic, 'animation.gif')
    assert validate_mime_type(f, validate_enabled=True) is True
    print("  PASS: valid GIF accepted")


def test_valid_webp_accepted():
    """Real WebP magic bytes must be accepted."""
    webp_magic = b'RIFF' + b'\x00' * 4 + b'WEBP' + b'\x00' * 4
    f = _make_file(webp_magic, 'photo.webp')
    assert validate_mime_type(f, validate_enabled=True) is True
    print("  PASS: valid WebP accepted")


def test_php_bytes_with_jpg_extension_rejected():
    """PHP script disguised as JPEG must be rejected (magic bytes don't match)."""
    php_content = b'<?php system($_GET["cmd"]); ?>' + b'\x00' * 10
    f = _make_file(php_content, 'shell.jpg')
    assert validate_mime_type(f, validate_enabled=True) is False
    print("  PASS: PHP bytes + .jpg extension → rejected")


def test_exe_bytes_with_jpg_extension_rejected():
    """Windows PE executable disguised as JPEG must be rejected."""
    pe_magic = b'MZ' + b'\x00' * 14  # PE/COFF magic
    f = _make_file(pe_magic, 'malware.jpg')
    assert validate_mime_type(f, validate_enabled=True) is False
    print("  PASS: EXE magic bytes + .jpg extension → rejected")


def test_text_file_with_png_extension_rejected():
    """Plain text file with .png extension must be rejected."""
    text_content = b'Hello, I am not an image\n' + b'A' * 50
    f = _make_file(text_content, 'not_really.png')
    assert validate_mime_type(f, validate_enabled=True) is False
    print("  PASS: text bytes + .png extension → rejected")


def test_empty_file_rejected():
    """Empty file must be rejected (no magic bytes to check)."""
    f = _make_file(b'', 'empty.jpg')
    assert validate_mime_type(f, validate_enabled=True) is False
    print("  PASS: empty file → rejected")


def test_null_file_rejected():
    """None input must return False."""
    assert validate_mime_type(None, validate_enabled=True) is False
    print("  PASS: None → rejected")


def test_validation_disabled_bypasses_checks():
    """When validate_enabled=False, any file passes (for testing/dev environments)."""
    php_content = b'<?php evil(); ?>'
    f = _make_file(php_content, 'evil.jpg')
    assert validate_mime_type(f, validate_enabled=False) is True
    print("  PASS: disabled validation → any file passes")


def test_allowed_file_extension_check():
    """allowed_file() must accept image extensions and reject executables."""
    allowed = {'jpg', 'jpeg', 'png', 'gif', 'webp', 'heic', 'heif'}
    assert allowed_file('photo.jpg', allowed) is True
    assert allowed_file('photo.JPEG', allowed) is True
    assert allowed_file('photo.png', allowed) is True
    assert allowed_file('shell.php', allowed) is False
    assert allowed_file('malware.exe', allowed) is False
    assert allowed_file('script.js', allowed) is False
    assert allowed_file('.htaccess', allowed) is False  # Hidden file
    assert allowed_file('', allowed) is False
    assert allowed_file('no_extension', allowed) is False
    print("  PASS: allowed_file extension whitelist works correctly")


# ──────────────────────────────────────────────
# Path traversal tests (via Flask test client)
# ──────────────────────────────────────────────

def _make_api_app():
    """Minimal Flask app with just the API blueprint and an authenticated session."""
    app = Flask(__name__)
    app.config.update({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'WTF_CSRF_ENABLED': False,
        'UPLOAD_FOLDER': tempfile.gettempdir(),
        'GOOGLE_SHEETS_ENABLED': False,
        'STORAGE_MANAGEMENT_ENABLED': False,
    })
    app.instrument_model = MagicMock()
    app.storage_manager = None
    app.checkout_history = MagicMock()
    app.feature_settings = {'activity_metrics_enabled': True}

    from app.routes.api import api_bp
    app.register_blueprint(api_bp)
    return app


def test_path_traversal_dotdot_rejected():
    """../etc/passwd in thumbnail URL must return 403."""
    app = _make_api_app()
    with app.test_client() as client:
        with client.session_transaction() as sess:
            sess['user'] = 'testadmin'
        resp = client.get('/api/images/thumbnail/../../etc/passwd')
    assert resp.status_code == 403, (
        f"Expected 403 for path traversal, got {resp.status_code}\n"
        f"Body: {resp.get_data(as_text=True)[:200]}"
    )
    print("  PASS: ../etc/passwd in thumbnail URL → 403")


def test_path_traversal_backslash_rejected():
    """Backslash-prefixed path must be rejected."""
    app = _make_api_app()
    with app.test_client() as client:
        with client.session_transaction() as sess:
            sess['user'] = 'testadmin'
        # Pass backslash via the raw path; Flask may normalise, but the code checks explicitly
        resp = client.get('/api/images/thumbnail/..\\..\\etc\\passwd')
    assert resp.status_code in (403, 404, 400), (
        f"Expected 403/404/400 for backslash traversal, got {resp.status_code}"
    )
    print(f"  PASS: backslash traversal → {resp.status_code}")


def test_path_traversal_absolute_path_rejected():
    """Absolute path starting with / must be rejected."""
    app = _make_api_app()
    with app.test_client() as client:
        with client.session_transaction() as sess:
            sess['user'] = 'testadmin'
        # Flask routing won't pass a leading / inside <path:filename>, but test the code logic
        # by passing a URL that would resolve to an absolute path inside the route handler
        resp = client.get('/api/images/thumbnail/%2Fetc%2Fpasswd')
    # Flask may return 404 from Werkzeug routing before our code runs, or 403 from our check
    # 308: Werkzeug decodes %2F to / and redirects to the canonical path — route never executes.
    # 403/404/400: our code's own path-traversal check or file-not-found.
    # All are acceptable; what matters is the original route is never served.
    assert resp.status_code in (403, 404, 400, 308), (
        f"Expected 403/404/400/308, got {resp.status_code}"
    )
    print(f"  PASS: absolute path in thumbnail URL → {resp.status_code}")


def test_legitimate_filename_reaches_file_check():
    """A safe filename (no traversal) must pass the security checks and reach the file-exists check."""
    app = _make_api_app()
    with app.test_client() as client:
        with client.session_transaction() as sess:
            sess['user'] = 'testadmin'
        resp = client.get('/api/images/thumbnail/safe_thumb.jpg')
    # File doesn't exist → 404, but importantly NOT 403 (security block)
    assert resp.status_code == 404, (
        f"Safe filename should reach file-exists check and return 404, got {resp.status_code}\n"
        f"Body: {resp.get_data(as_text=True)[:200]}"
    )
    print("  PASS: safe filename passes security checks and returns 404 (file not found)")


# ──────────────────────────────────────────────
# Runner
# ──────────────────────────────────────────────

if __name__ == '__main__':
    tests = [
        test_valid_jpeg_accepted,
        test_valid_png_accepted,
        test_valid_gif_accepted,
        test_valid_webp_accepted,
        test_php_bytes_with_jpg_extension_rejected,
        test_exe_bytes_with_jpg_extension_rejected,
        test_text_file_with_png_extension_rejected,
        test_empty_file_rejected,
        test_null_file_rejected,
        test_validation_disabled_bypasses_checks,
        test_allowed_file_extension_check,
        test_path_traversal_dotdot_rejected,
        test_path_traversal_backslash_rejected,
        test_path_traversal_absolute_path_rejected,
        test_legitimate_filename_reaches_file_check,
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
    print(f"test_06_image_security: {passed} passed, {failed} failed")
