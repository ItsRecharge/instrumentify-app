"""
Test: Concurrent CSV write safety

Two threads issuing simultaneous updates to the same instrument UUID.
A third thread reads concurrently. After all threads finish the CSV must
be valid, contain exactly one record, and the UUID must be intact.
"""

import csv
import os
import sys
import tempfile
import threading
import time

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, PROJECT_ROOT)

from app.models.instrument import InstrumentModel

# ──────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────

def _blank_instrument(uuid='TEST-001'):
    return {
        'brand': 'Yamaha', 'instrument_type': 'Trumpet', 'serial_number': 'SN001',
        'uuid': uuid, 'condition': 'Good', 'checked_out': 'No', 'location': 'Room 1',
        'student_name': '', 'student_email': '', 'grad_year': '', 'student_id': '',
        'checkout_term': '', 'checkout_date': '', 'due_date': '', 'notes': '', 'images': '',
    }


# ──────────────────────────────────────────────
# Tests
# ──────────────────────────────────────────────

def test_two_writers_no_corruption():
    """Two threads writing 100 updates each to the same UUID must leave a valid, single-row CSV."""
    with tempfile.TemporaryDirectory() as tmpdir:
        csv_path = os.path.join(tmpdir, 'instruments.csv')
        model = InstrumentModel(csv_path, {})
        model.add(_blank_instrument('UUID-A'))

        errors = []

        def write_a():
            for i in range(100):
                ok = model.update('UUID-A', {'brand': f'Yamaha-A-{i}', 'notes': f'thread-a iter {i}'})
                if not ok:
                    errors.append(f'write_a iteration {i} returned False')

        def write_b():
            for i in range(100):
                ok = model.update('UUID-A', {'condition': 'Fair', 'notes': f'thread-b iter {i}'})
                if not ok:
                    errors.append(f'write_b iteration {i} returned False')

        t1 = threading.Thread(target=write_a)
        t2 = threading.Thread(target=write_b)
        t1.start(); t2.start()
        t1.join(); t2.join()

        assert not errors, f"Write errors: {errors}"

        with open(csv_path, newline='', encoding='utf-8') as f:
            rows = list(csv.DictReader(f))

        assert len(rows) == 1, f"CSV must have exactly 1 data row, got {len(rows)}"
        assert rows[0]['uuid'] == 'UUID-A', "UUID must be preserved"
        print("  PASS: two writers, one UUID — no corruption")


def test_writer_and_reader_no_crash():
    """A reader running concurrently with a writer must never raise an exception."""
    with tempfile.TemporaryDirectory() as tmpdir:
        csv_path = os.path.join(tmpdir, 'instruments.csv')
        model = InstrumentModel(csv_path, {})
        for i in range(10):
            model.add(_blank_instrument(f'UUID-{i}'))

        read_errors = []
        stop = threading.Event()

        def continuous_reader():
            while not stop.is_set():
                try:
                    model.get_all(use_cache=False)
                except Exception as exc:
                    read_errors.append(str(exc))

        reader = threading.Thread(target=continuous_reader)
        reader.start()

        for i in range(50):
            model.update('UUID-5', {'notes': f'write {i}'})

        stop.set()
        reader.join(timeout=5)

        assert not read_errors, f"Reader raised exceptions during concurrent writes: {read_errors}"
        print("  PASS: concurrent reader + writer — no crash")


def test_bulk_check_in_concurrent_with_add():
    """bulk_check_in and add running simultaneously must not leave a corrupt file."""
    with tempfile.TemporaryDirectory() as tmpdir:
        csv_path = os.path.join(tmpdir, 'instruments.csv')
        model = InstrumentModel(csv_path, {})
        checked_out_uuids = []
        for i in range(20):
            inst = _blank_instrument(f'BULK-{i:03d}')
            inst['checked_out'] = 'Yes'
            inst['student_name'] = f'Student {i}'
            model.add(inst)
            checked_out_uuids.append(f'BULK-{i:03d}')

        add_errors = []

        def add_new():
            for i in range(10):
                try:
                    model.add(_blank_instrument(f'NEW-{i:03d}'))
                except Exception as exc:
                    add_errors.append(str(exc))

        t_bulk = threading.Thread(target=lambda: model.bulk_check_in(checked_out_uuids))
        t_add = threading.Thread(target=add_new)
        t_bulk.start(); t_add.start()
        t_bulk.join(); t_add.join()

        assert not add_errors, f"add() raised during concurrent bulk_check_in: {add_errors}"

        with open(csv_path, newline='', encoding='utf-8') as f:
            rows = list(csv.DictReader(f))

        # All rows must have a uuid field
        uuids = [r['uuid'] for r in rows if r.get('uuid')]
        assert len(uuids) == len(rows), f"Some rows are missing uuid: {rows}"
        print(f"  PASS: bulk_check_in + add concurrent — {len(rows)} rows intact")


# ──────────────────────────────────────────────
# Runner
# ──────────────────────────────────────────────

if __name__ == '__main__':
    tests = [
        test_two_writers_no_corruption,
        test_writer_and_reader_no_crash,
        test_bulk_check_in_concurrent_with_add,
    ]
    passed = failed = 0
    for t in tests:
        try:
            print(f"Running {t.__name__}...")
            t()
            passed += 1
        except Exception as exc:
            print(f"  FAIL: {exc}")
            failed += 1
    print(f"\n{'='*50}")
    print(f"test_01_concurrent_csv: {passed} passed, {failed} failed")
