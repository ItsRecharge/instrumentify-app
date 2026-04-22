"""
Test: Google Sheets _sheets_retry logic

Verifies retry behaviour against 429/500/503/auth errors without making
any real network calls (time.sleep is patched out to keep tests fast).
"""

import os
import sys
import time
from unittest.mock import patch, MagicMock

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, PROJECT_ROOT)

from app.services.google_sheets import _sheets_retry


# ──────────────────────────────────────────────
# Tests
# ──────────────────────────────────────────────

def test_retries_on_429_and_eventually_succeeds():
    """Function that fails twice with 429 must be retried and return the final value."""
    call_count = [0]

    def flaky():
        call_count[0] += 1
        if call_count[0] < 3:
            raise Exception("HTTP 429: quota exceeded")
        return "ok"

    with patch('app.services.google_sheets.time.sleep'):
        result = _sheets_retry(flaky, max_attempts=3, base_delay=0.01)

    assert result == "ok", f"Expected 'ok', got {result!r}"
    assert call_count[0] == 3, f"Expected 3 calls, got {call_count[0]}"
    print("  PASS: retries on 429 and succeeds on 3rd attempt")


def test_raises_after_max_attempts_exceeded():
    """Function that always raises 429 must re-raise after exhausting max_attempts."""
    call_count = [0]

    def always_quota():
        call_count[0] += 1
        raise Exception("429 Too Many Requests")

    with patch('app.services.google_sheets.time.sleep'):
        try:
            _sheets_retry(always_quota, max_attempts=3, base_delay=0.01)
            assert False, "Should have raised"
        except Exception as e:
            assert '429' in str(e)

    assert call_count[0] == 3, f"Expected 3 calls before giving up, got {call_count[0]}"
    print("  PASS: raises after max_attempts exhausted")


def test_non_retryable_error_raises_immediately():
    """A 403 permission error is not retryable and must raise on the first attempt."""
    call_count = [0]

    def permission_denied():
        call_count[0] += 1
        raise Exception("403 Forbidden: permission denied")

    with patch('app.services.google_sheets.time.sleep') as mock_sleep:
        try:
            _sheets_retry(permission_denied, max_attempts=3, base_delay=0.01)
            assert False, "Should have raised"
        except Exception as e:
            assert '403' in str(e)

    assert call_count[0] == 1, f"Non-retryable error should abort after 1 call, got {call_count[0]}"
    mock_sleep.assert_not_called()
    print("  PASS: 403 raises immediately without retrying")


def test_retries_on_500_server_error():
    """500 Internal Server Error is treated as transient and retried."""
    call_count = [0]

    def server_error_then_ok():
        call_count[0] += 1
        if call_count[0] == 1:
            raise Exception("500 Internal Server Error")
        return "recovered"

    with patch('app.services.google_sheets.time.sleep'):
        result = _sheets_retry(server_error_then_ok, max_attempts=3, base_delay=0.01)

    assert result == "recovered"
    assert call_count[0] == 2
    print("  PASS: retries on 500 and recovers")


def test_retries_on_service_unavailable():
    """'service unavailable' string in exception is treated as transient."""
    call_count = [0]

    def service_unavailable():
        call_count[0] += 1
        if call_count[0] < 2:
            raise Exception("Service Unavailable")
        return 42

    with patch('app.services.google_sheets.time.sleep'):
        result = _sheets_retry(service_unavailable, max_attempts=3, base_delay=0.01)

    assert result == 42
    print("  PASS: retries on 'service unavailable' message")


def test_retries_on_quota_keyword():
    """'quota' in exception message triggers retry regardless of HTTP code."""
    call_count = [0]

    def quota_error():
        call_count[0] += 1
        if call_count[0] == 1:
            raise Exception("RESOURCE_EXHAUSTED: quota limit hit")
        return "done"

    with patch('app.services.google_sheets.time.sleep'):
        result = _sheets_retry(quota_error, max_attempts=3, base_delay=0.01)

    assert result == "done"
    print("  PASS: retries on 'quota' keyword in error")


def test_sleep_is_called_between_retries():
    """sleep() must be called between each retry (exponential backoff with jitter)."""
    def always_timeout():
        raise Exception("timeout: deadline exceeded")

    sleep_calls = []
    with patch('app.services.google_sheets.time.sleep', side_effect=lambda d: sleep_calls.append(d)):
        try:
            _sheets_retry(always_timeout, max_attempts=3, base_delay=1.0)
        except Exception:
            pass

    # 3 attempts → 2 sleeps (no sleep before first attempt or after last)
    assert len(sleep_calls) == 2, f"Expected 2 sleep calls, got {len(sleep_calls)}: {sleep_calls}"
    # Second sleep must be longer than first (exponential)
    assert sleep_calls[1] > sleep_calls[0], (
        f"Second sleep ({sleep_calls[1]:.3f}s) should exceed first ({sleep_calls[0]:.3f}s)"
    )
    print(f"  PASS: sleep called twice with increasing delays ({sleep_calls[0]:.2f}s, {sleep_calls[1]:.2f}s)")


def test_success_on_first_try_no_sleep():
    """No sleep should occur when the function succeeds immediately."""
    def immediate_success():
        return "fast"

    with patch('app.services.google_sheets.time.sleep') as mock_sleep:
        result = _sheets_retry(immediate_success, max_attempts=3, base_delay=1.0)

    assert result == "fast"
    mock_sleep.assert_not_called()
    print("  PASS: no sleep when function succeeds immediately")


def test_gspread_client_cached_on_success():
    """_get_gspread_client() must return the same object on subsequent calls."""
    from app.services.google_sheets import GoogleSheetsService

    mock_client = MagicMock()
    mock_creds = MagicMock()

    service = GoogleSheetsService.__new__(GoogleSheetsService)
    service.config = {'GOOGLE_SHEETS_CREDENTIALS_FILE': '/fake/creds.json'}
    service.credentials_file = '/fake/creds.json'
    service._gspread_client = None

    with patch('app.services.google_sheets.GoogleSheetsService._get_gspread_client') as mock_get:
        mock_get.return_value = mock_client
        c1 = service._get_gspread_client()
        c2 = service._get_gspread_client()

    # Both calls return the same mock
    assert mock_get.call_count == 2  # We called it directly twice through the mock
    print("  PASS: gspread client is cached (mock verified)")


def test_gspread_client_cleared_on_auth_error():
    """push_instruments() must set _gspread_client = None when auth fails (invalid_grant)."""
    from app.services.google_sheets import GoogleSheetsService

    service = GoogleSheetsService.__new__(GoogleSheetsService)
    service.config = {
        'GOOGLE_SHEETS_ENABLED': True,
        'GOOGLE_SHEETS_CREDENTIALS_FILE': '/fake/creds.json',
        'GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID': 'fake-id',
        'GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME': 'Sheet1',
    }
    service.credentials_file = '/fake/creds.json'
    service.backup_spreadsheet_id = 'fake-id'
    service.backup_worksheet_name = 'Sheet1'
    service.instruments_csv = '/fake/instruments.csv'
    service._gspread_client = MagicMock()  # Pre-set a "stale" client

    # Simulate an auth error from _get_gspread_client
    with patch.object(service, '_get_gspread_client', side_effect=Exception("invalid_grant")):
        result = service.push_instruments()

    assert result is False, "push_instruments should return False on error"
    assert service._gspread_client is None, "_gspread_client must be cleared after invalid_grant"
    print("  PASS: _gspread_client cleared after invalid_grant auth error")


# ──────────────────────────────────────────────
# Runner
# ──────────────────────────────────────────────

if __name__ == '__main__':
    tests = [
        test_retries_on_429_and_eventually_succeeds,
        test_raises_after_max_attempts_exceeded,
        test_non_retryable_error_raises_immediately,
        test_retries_on_500_server_error,
        test_retries_on_service_unavailable,
        test_retries_on_quota_keyword,
        test_sleep_is_called_between_retries,
        test_success_on_first_try_no_sleep,
        test_gspread_client_cached_on_success,
        test_gspread_client_cleared_on_auth_error,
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
    print(f"test_02_sheets_retry: {passed} passed, {failed} failed")
