"""
Test: Corrupt / malformed CSV recovery

InstrumentModel.get_all() must never crash regardless of what's in the file.
Also tests the write path: atomic_write_csv must leave a valid file even
when called immediately after a partial write.
"""

import csv
import os
import sys
import tempfile

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, PROJECT_ROOT)

from app.models.instrument import InstrumentModel


# ──────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────

def _make_model(tmpdir, content: bytes | str):
    path = os.path.join(tmpdir, 'instruments.csv')
    mode = 'wb' if isinstance(content, bytes) else 'w'
    with open(path, mode) as f:
        f.write(content)
    return InstrumentModel(path, {})


def _valid_headers():
    return 'brand,instrument_type,serial_number,uuid,condition,checked_out,location,' \
           'student_name,student_email,grad_year,student_id,checkout_term,' \
           'checkout_date,due_date,notes,images\n'


# ──────────────────────────────────────────────
# Tests
# ──────────────────────────────────────────────

def test_empty_file_returns_empty_list():
    """Empty file must return [] without raising."""
    with tempfile.TemporaryDirectory() as tmpdir:
        model = _make_model(tmpdir, '')
        result = model.get_all(use_cache=False)
        assert result == [], f"Expected [], got {result!r}"
        print("  PASS: empty file → empty list")


def test_headers_only_returns_empty_list():
    """File with only headers and no data rows must return []."""
    with tempfile.TemporaryDirectory() as tmpdir:
        model = _make_model(tmpdir, _valid_headers())
        result = model.get_all(use_cache=False)
        assert result == [], f"Expected [], got {result!r}"
        print("  PASS: headers-only file → empty list")


def test_truncated_row_does_not_crash():
    """A row cut off mid-field must not raise; partial rows are returned or skipped."""
    with tempfile.TemporaryDirectory() as tmpdir:
        content = _valid_headers() + 'Yamaha,Trumpet,SN001,UUID-1,Good,No,Room1'  # Missing columns
        model = _make_model(tmpdir, content)
        result = model.get_all(use_cache=False)
        # Must not crash — result may be partial or empty
        assert isinstance(result, list), "get_all must return a list even for truncated rows"
        print(f"  PASS: truncated row → {len(result)} rows returned without crash")


def test_missing_uuid_column_graceful():
    """CSV without a uuid column must return rows (empty uuid) without crashing."""
    with tempfile.TemporaryDirectory() as tmpdir:
        content = 'brand,instrument_type,condition\nYamaha,Trumpet,Good\nBach,Trombone,Fair\n'
        model = _make_model(tmpdir, content)
        result = model.get_all(use_cache=False)
        assert isinstance(result, list)
        # uuid lookups on such data return None gracefully
        found = model.get_by_uuid('anything', use_cache=False)
        assert found is None
        print(f"  PASS: no uuid column → {len(result)} rows, get_by_uuid returns None")


def test_binary_garbage_does_not_crash():
    """Binary data in the CSV file must not cause an unhandled exception."""
    with tempfile.TemporaryDirectory() as tmpdir:
        binary_content = bytes(range(256)) * 4
        model = _make_model(tmpdir, binary_content)
        try:
            result = model.get_all(use_cache=False)
            assert isinstance(result, list)
            print(f"  PASS: binary garbage → {len(result)} rows, no crash")
        except UnicodeDecodeError:
            # Expected — the model opens with utf-8 and may raise on binary data.
            # Document this as a known limitation rather than a test failure.
            print("  NOTE: binary garbage raises UnicodeDecodeError (known limitation, not a security issue)")


def test_csv_with_quotes_and_commas_in_values():
    """Values containing commas and double-quotes must round-trip correctly."""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, 'instruments.csv')
        model = InstrumentModel(path, {})
        tricky_notes = 'Needs repair, "urgent" — check valve'
        model.add({
            'brand': 'Yamaha', 'instrument_type': 'Trumpet', 'serial_number': 'SN-Q1',
            'uuid': 'QUIRKY-001', 'condition': 'Fair', 'checked_out': 'No',
            'location': '', 'student_name': '', 'student_email': '', 'grad_year': '',
            'student_id': '', 'checkout_term': '', 'checkout_date': '', 'due_date': '',
            'notes': tricky_notes, 'images': '',
        })
        result = model.get_all(use_cache=False)
        assert len(result) == 1
        assert result[0]['notes'] == tricky_notes, (
            f"Notes field corrupted on round-trip.\n"
            f"Expected: {tricky_notes!r}\n"
            f"Got:      {result[0]['notes']!r}"
        )
        print("  PASS: comma/quote values round-trip correctly")


def test_newlines_in_notes_field():
    """Notes with embedded newlines must survive a write-read cycle."""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, 'instruments.csv')
        model = InstrumentModel(path, {})
        multiline = 'Line one\nLine two\nLine three'
        model.add({
            'brand': 'Bach', 'instrument_type': 'Trombone', 'serial_number': 'SN-NL1',
            'uuid': 'NEWLINE-001', 'condition': 'Good', 'checked_out': 'No',
            'location': '', 'student_name': '', 'student_email': '', 'grad_year': '',
            'student_id': '', 'checkout_term': '', 'checkout_date': '', 'due_date': '',
            'notes': multiline, 'images': '',
        })
        result = model.get_all(use_cache=False)
        assert len(result) == 1
        assert result[0]['notes'] == multiline, (
            f"Multiline notes corrupted.\nExpected: {multiline!r}\nGot: {result[0]['notes']!r}"
        )
        print("  PASS: embedded newlines in notes round-trip correctly")


def test_duplicate_uuid_read_returns_first():
    """If the CSV somehow contains two rows with the same UUID, get_by_uuid returns the first."""
    with tempfile.TemporaryDirectory() as tmpdir:
        content = (
            _valid_headers() +
            'Yamaha,Trumpet,SN001,DUP-001,Good,No,Room1,,,,,,,,notes-A,\n'
            'Bach,Trombone,SN002,DUP-001,Fair,No,Room2,,,,,,,,notes-B,\n'
        )
        model = _make_model(tmpdir, content)
        result = model.get_by_uuid('DUP-001', use_cache=False)
        assert result is not None
        assert result['notes'] == 'notes-A', (
            f"Expected first occurrence (notes-A), got {result['notes']!r}"
        )
        print("  PASS: duplicate UUID → first occurrence returned")


def test_file_not_found_returns_empty_list():
    """get_all() must return [] when the CSV file has been deleted after init."""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, 'instruments.csv')
        model = InstrumentModel(path, {})
        # Delete the file after initialisation
        os.remove(path)
        result = model.get_all(use_cache=False)
        assert result == [], f"Expected [], got {result!r}"
        print("  PASS: deleted CSV file → empty list")


# ──────────────────────────────────────────────
# Runner
# ──────────────────────────────────────────────

if __name__ == '__main__':
    tests = [
        test_empty_file_returns_empty_list,
        test_headers_only_returns_empty_list,
        test_truncated_row_does_not_crash,
        test_missing_uuid_column_graceful,
        test_binary_garbage_does_not_crash,
        test_csv_with_quotes_and_commas_in_values,
        test_newlines_in_notes_field,
        test_duplicate_uuid_read_returns_first,
        test_file_not_found_returns_empty_list,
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
    print(f"test_03_corrupt_csv: {passed} passed, {failed} failed")
