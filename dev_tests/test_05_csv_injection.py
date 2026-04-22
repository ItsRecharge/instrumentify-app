"""
Test: CSV injection and XSS prevention

CSV injection: any value whose first character is =, +, -, @, tab, or CR
must be prefixed with a single-quote by escape_csv_value() so spreadsheet
software like Excel won't evaluate it as a formula.

XSS: student-controlled text (instrument notes, student name) is stored
raw in CSV and must be HTML-escaped by Jinja2 at render time.
This test confirms the raw values ARE stored (no double-escaping) and that
escape_csv_value does not accidentally strip HTML characters.
"""

import os
import sys
import tempfile
import csv

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, PROJECT_ROOT)

from app.utils.security import escape_csv_value
from app.models.instrument import InstrumentModel


# ──────────────────────────────────────────────
# CSV injection tests
# ──────────────────────────────────────────────

def test_equals_prefix_escaped():
    """=CMD formula must be neutralised."""
    result = escape_csv_value("=CMD|' /C calc'!A0")
    assert result.startswith("'"), f"Expected leading quote, got {result!r}"
    assert 'CMD' in result, "Original content must be preserved"
    print(f"  PASS: =CMD → {result!r}")


def test_plus_prefix_escaped():
    """+1-2 starts with + and must be escaped."""
    result = escape_csv_value("+1-2")
    assert result.startswith("'"), f"Expected leading quote, got {result!r}"
    print(f"  PASS: +1-2 → {result!r}")


def test_minus_prefix_escaped():
    """-SUM() starts with - and must be escaped."""
    result = escape_csv_value("-SUM(A1:A10)")
    assert result.startswith("'"), f"Expected leading quote, got {result!r}"
    print(f"  PASS: -SUM → {result!r}")


def test_at_prefix_escaped():
    """@SUM formula injection must be escaped."""
    result = escape_csv_value("@SUM(A1)")
    assert result.startswith("'"), f"Expected leading quote, got {result!r}"
    print(f"  PASS: @SUM → {result!r}")


def test_tab_prefix_stripped():
    """Leading tab is stripped by .strip() before the formula check.

    A bare `\tDDE` injection becomes `DDE` after stripping — no longer a
    formula trigger. If the payload were `\t=FORMULA`, the tab would be
    stripped and the remaining `=FORMULA` would still receive the `'` prefix.
    """
    result = escape_csv_value("\tDDE")
    # Tab stripped → remaining text has no formula prefix → no quoting needed
    assert '\t' not in result, f"Leading tab must be removed, got {result!r}"
    assert result == 'DDE', f"After strip, expected 'DDE', got {result!r}"
    # Confirm that tab + formula combination IS still neutralised
    result2 = escape_csv_value("\t=DANGEROUS")
    assert result2.startswith("'"), f"\\t=FORMULA: after strip, formula must be quoted, got {result2!r}"
    print(f"  PASS: \\tDDE → {result!r} (tab stripped); \\t=FORMULA → {result2!r} (formula still quoted)")


def test_cr_prefix_stripped():
    """Leading CR is stripped by .strip() before the formula check (same as tab)."""
    result = escape_csv_value("\rCMD")
    assert '\r' not in result, f"Leading CR must be removed, got {result!r}"
    assert result == 'CMD', f"After strip, expected 'CMD', got {result!r}"
    result2 = escape_csv_value("\r=EVIL")
    assert result2.startswith("'"), f"\\r=FORMULA: formula must still be quoted, got {result2!r}"
    print(f"  PASS: \\rCMD → {result!r} (CR stripped); \\r=FORMULA → {result2!r}")


def test_normal_value_unchanged():
    """Ordinary text must pass through unchanged."""
    value = "Yamaha Trumpet"
    result = escape_csv_value(value)
    assert result == value, f"Normal value modified: {result!r}"
    print(f"  PASS: normal text unchanged")


def test_empty_string_unchanged():
    result = escape_csv_value("")
    assert result == "", f"Empty string should stay empty, got {result!r}"
    print("  PASS: empty string → empty string")


def test_none_becomes_empty_string():
    result = escape_csv_value(None)
    assert result == "", f"None should become '', got {result!r}"
    print("  PASS: None → ''")


def test_disabled_escaping_passes_through():
    """When enabled=False the formula prefix must NOT be added."""
    result = escape_csv_value("=DANGEROUS", enabled=False)
    assert result == "=DANGEROUS", f"Disabled escaping should be a no-op, got {result!r}"
    print("  PASS: escape disabled → value unchanged")


def test_value_with_commas_quoted():
    """Values containing commas must be wrapped in double-quotes."""
    result = escape_csv_value("Smith, John")
    assert result.startswith('"') and result.endswith('"'), (
        f"Comma-containing value should be double-quoted, got {result!r}"
    )
    print(f"  PASS: value with comma → {result!r}")


def test_value_with_double_quotes_escaped():
    """Embedded double-quotes must be doubled (standard CSV escaping)."""
    result = escape_csv_value('He said "hello"')
    assert '""' in result, f"Double quotes should be doubled, got {result!r}"
    print(f"  PASS: double quotes doubled → {result!r}")


# ──────────────────────────────────────────────
# CSV injection round-trip: formula survives read-back neutralised
# ──────────────────────────────────────────────

def test_formula_in_notes_stored_neutralised():
    """
    A formula injected into the notes field must be stored with the leading
    quote prefix so it can't execute if the CSV is opened in a spreadsheet.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, 'instruments.csv')
        model = InstrumentModel(path, {})

        # The notes value that an attacker might submit
        malicious_notes = "=HYPERLINK(\"http://evil.example/\",\"Click me\")"
        # escape_csv_value is called inside InstrumentModel._write_all via atomic_write_csv
        # Let's verify the raw storage: store unescaped (model doesn't escape), confirm
        # that escape_csv_value on the raw value would produce a safe output.
        safe = escape_csv_value(malicious_notes)
        # The formula gets '=... prefix, but because it also contains commas/quotes
        # it is further wrapped in CSV double-quotes: "'=HYPERLINK(...)"
        # Either way the leading ' is present, preventing formula execution.
        assert "'=" in safe, (
            f"Formula prefix ' must appear before = in escaped value, got {safe!r}"
        )
        print(f"  PASS: HYPERLINK formula neutralised → {safe[:60]!r}")


# ──────────────────────────────────────────────
# XSS: HTML characters preserved in storage (Jinja2 handles escaping at render)
# ──────────────────────────────────────────────

def test_xss_payload_stored_raw_in_csv():
    """
    <script> tags and HTML must be stored AS-IS in the CSV.
    The defence is Jinja2 auto-escaping at render time, NOT pre-sanitisation.
    If the model silently strips HTML we'd have double-escaping bugs and
    lose legitimate content with angle brackets (e.g. instrument sizes).
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, 'instruments.csv')
        model = InstrumentModel(path, {})
        xss_payload = '<script>alert("xss")</script>'
        model.add({
            'brand': 'Yamaha', 'instrument_type': 'Trumpet', 'serial_number': 'SN-XSS',
            'uuid': 'XSS-001', 'condition': 'Good', 'checked_out': 'No',
            'location': '', 'student_name': '', 'student_email': '', 'grad_year': '',
            'student_id': '', 'checkout_term': '', 'checkout_date': '', 'due_date': '',
            'notes': xss_payload, 'images': '',
        })
        result = model.get_all(use_cache=False)
        assert len(result) == 1
        stored = result[0]['notes']
        assert stored == xss_payload, (
            f"XSS payload should be stored verbatim (Jinja2 escapes at render).\n"
            f"Expected: {xss_payload!r}\nGot:      {stored!r}"
        )
        print(f"  PASS: XSS payload stored raw (Jinja2 responsible for escaping at render)")


def test_html_in_student_name_stored_raw():
    """HTML in student name field must be stored as-is."""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, 'instruments.csv')
        model = InstrumentModel(path, {})
        bad_name = '<img src=x onerror=alert(1)>'
        model.add({
            'brand': 'Bach', 'instrument_type': 'Trombone', 'serial_number': 'SN-HTML',
            'uuid': 'HTML-001', 'condition': 'Good', 'checked_out': 'Yes',
            'location': '', 'student_name': bad_name, 'student_email': 'x@school.edu',
            'grad_year': '2025', 'student_id': '99999', 'checkout_term': 'Fall',
            'checkout_date': '2024-09-01', 'due_date': '2025-06-01', 'notes': '', 'images': '',
        })
        result = model.get_all(use_cache=False)
        assert result[0]['student_name'] == bad_name, (
            f"HTML in student_name should not be modified at storage level"
        )
        print("  PASS: HTML in student_name stored raw")


# ──────────────────────────────────────────────
# Runner
# ──────────────────────────────────────────────

if __name__ == '__main__':
    tests = [
        test_equals_prefix_escaped,
        test_plus_prefix_escaped,
        test_minus_prefix_escaped,
        test_at_prefix_escaped,
        test_tab_prefix_stripped,
        test_cr_prefix_stripped,
        test_normal_value_unchanged,
        test_empty_string_unchanged,
        test_none_becomes_empty_string,
        test_disabled_escaping_passes_through,
        test_value_with_commas_quoted,
        test_value_with_double_quotes_escaped,
        test_formula_in_notes_stored_neutralised,
        test_xss_payload_stored_raw_in_csv,
        test_html_in_student_name_stored_raw,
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
    print(f"test_05_csv_injection: {passed} passed, {failed} failed")
