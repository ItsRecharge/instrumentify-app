"""
Test: Load / performance — CSV degrades linearly without O(1) UUID index

Generates 1,000 and 5,000 instrument records then verifies:
  • get_all() completes within a generous wall-clock budget
  • get_by_uuid() after cache warm-up is O(1) — 500 lookups must finish
    in under 50 ms total (regardless of CSV size)
  • The UUID index is rebuilt correctly after a cache invalidation (write)

These are regression tests: if the O(1) UUID index were removed, the last
assertion would take ~N× longer and expose the linear-scan regression.
"""

import csv
import os
import sys
import tempfile
import time
import uuid as uuid_module

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, PROJECT_ROOT)

from app.models.instrument import InstrumentModel


# ──────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────

def _generate_csv(path: str, n: int) -> list[str]:
    """Write n instrument rows to path. Returns the list of UUIDs."""
    fieldnames = InstrumentModel.FIELDNAMES
    uuids = [f'LOAD-{i:06d}' for i in range(n)]
    rows = [
        {
            'brand': 'Yamaha', 'instrument_type': 'Trumpet',
            'serial_number': f'SN{i:06d}', 'uuid': uuids[i],
            'condition': 'Good', 'checked_out': 'No',
            'location': 'Room 1', 'student_name': '',
            'student_email': '', 'grad_year': '', 'student_id': '',
            'checkout_term': '', 'checkout_date': '', 'due_date': '',
            'notes': '', 'images': '',
        }
        for i in range(n)
    ]
    with open(path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return uuids


# ──────────────────────────────────────────────
# Tests
# ──────────────────────────────────────────────

def test_get_all_1000_instruments_under_500ms():
    """get_all() on 1,000 rows must complete in under 500 ms."""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, 'instruments.csv')
        _generate_csv(path, 1000)
        model = InstrumentModel(path, {})

        start = time.perf_counter()
        result = model.get_all(use_cache=False)
        elapsed_ms = (time.perf_counter() - start) * 1000

        assert len(result) == 1000, f"Expected 1000 rows, got {len(result)}"
        assert elapsed_ms < 500, f"get_all(1000) took {elapsed_ms:.1f}ms — too slow (limit: 500ms)"
        print(f"  PASS: get_all(1000 rows) in {elapsed_ms:.1f}ms")


def test_get_all_5000_instruments_under_2000ms():
    """get_all() on 5,000 rows must complete in under 2,000 ms."""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, 'instruments.csv')
        _generate_csv(path, 5000)
        model = InstrumentModel(path, {})

        start = time.perf_counter()
        result = model.get_all(use_cache=False)
        elapsed_ms = (time.perf_counter() - start) * 1000

        assert len(result) == 5000, f"Expected 5000 rows, got {len(result)}"
        assert elapsed_ms < 2000, f"get_all(5000) took {elapsed_ms:.1f}ms — too slow (limit: 2000ms)"
        print(f"  PASS: get_all(5000 rows) in {elapsed_ms:.1f}ms")


def test_uuid_lookup_o1_via_index_1000():
    """500 get_by_uuid() calls on 1,000 instruments must finish in under 50 ms total."""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, 'instruments.csv')
        uuids = _generate_csv(path, 1000)
        model = InstrumentModel(path, {})
        model.get_all()  # Warm cache and build index

        # Pick 500 random UUIDs from the set
        import random
        sample = random.choices(uuids, k=500)

        start = time.perf_counter()
        for uid in sample:
            result = model.get_by_uuid(uid)
            assert result is not None, f"UUID {uid!r} not found after index warm-up"
        elapsed_ms = (time.perf_counter() - start) * 1000

        assert elapsed_ms < 50, (
            f"500 UUID lookups on 1000-row dataset took {elapsed_ms:.2f}ms — "
            f"O(1) index should handle this in < 50ms"
        )
        print(f"  PASS: 500 UUID lookups (1000 rows) in {elapsed_ms:.2f}ms (O(1))")


def test_uuid_lookup_o1_via_index_5000():
    """500 get_by_uuid() calls on 5,000 instruments must finish in under 50 ms total.

    If the index were removed and replaced with a linear scan, this would take
    ~5× longer than the 1000-row test. The identical time budget proves O(1).
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, 'instruments.csv')
        uuids = _generate_csv(path, 5000)
        model = InstrumentModel(path, {})
        model.get_all()  # Warm cache and build index

        import random
        sample = random.choices(uuids, k=500)

        start = time.perf_counter()
        for uid in sample:
            result = model.get_by_uuid(uid)
            assert result is not None, f"UUID {uid!r} not found"
        elapsed_ms = (time.perf_counter() - start) * 1000

        assert elapsed_ms < 50, (
            f"500 UUID lookups on 5000-row dataset took {elapsed_ms:.2f}ms — "
            f"Expected O(1) < 50ms; if this failed the index may have regressed to O(n)"
        )
        print(f"  PASS: 500 UUID lookups (5000 rows) in {elapsed_ms:.2f}ms (O(1))")


def test_uuid_not_found_returns_none_fast():
    """Lookups for non-existent UUIDs must also be fast (no full scan after warm-up)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, 'instruments.csv')
        _generate_csv(path, 2000)
        model = InstrumentModel(path, {})
        model.get_all()  # Warm index

        start = time.perf_counter()
        for i in range(500):
            result = model.get_by_uuid(f'MISSING-{i}')
            assert result is None
        elapsed_ms = (time.perf_counter() - start) * 1000

        assert elapsed_ms < 50, f"500 miss lookups took {elapsed_ms:.2f}ms — expected < 50ms"
        print(f"  PASS: 500 miss lookups (2000 rows) in {elapsed_ms:.2f}ms")


def test_index_rebuilt_after_write():
    """After update() invalidates the cache, get_by_uuid() must still find the updated record."""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, 'instruments.csv')
        uuids = _generate_csv(path, 500)
        model = InstrumentModel(path, {})
        model.get_all()  # Prime index

        target = uuids[250]
        model.update(target, {'notes': 'updated-after-index-prime'})

        # Cache is invalidated; next get_by_uuid must rebuild index and find the record
        result = model.get_by_uuid(target)
        assert result is not None, f"Updated instrument {target} not found after cache invalidation"
        assert result['notes'] == 'updated-after-index-prime', (
            f"Notes not updated. Got: {result['notes']!r}"
        )
        print("  PASS: UUID index rebuilt correctly after write + cache invalidation")


def test_get_stats_accurate_at_scale():
    """get_stats() must return accurate counts for 1,000 instruments."""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, 'instruments.csv')
        fieldnames = InstrumentModel.FIELDNAMES
        rows = []
        for i in range(1000):
            rows.append({f: '' for f in fieldnames})
            rows[-1].update({
                'uuid': f'STAT-{i:04d}',
                'checked_out': 'Yes' if i < 300 else 'No',
            })
        with open(path, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

        model = InstrumentModel(path, {})
        stats = model.get_stats()

        assert stats['total'] == 1000, f"Expected total=1000, got {stats['total']}"
        assert stats['checked_out'] == 300, f"Expected checked_out=300, got {stats['checked_out']}"
        assert stats['available'] == 700, f"Expected available=700, got {stats['available']}"
        print(f"  PASS: get_stats accurate at 1000 instruments: {stats}")


def test_cache_ttl_avoids_repeated_file_reads():
    """Second get_all() call within TTL window must not re-read the CSV file."""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = os.path.join(tmpdir, 'instruments.csv')
        _generate_csv(path, 500)
        model = InstrumentModel(path, {})

        model.get_all(use_cache=True)  # Warm cache

        # Delete the file — cached call must still work
        os.remove(path)

        result = model.get_all(use_cache=True)  # Must return cached data
        assert len(result) == 500, (
            f"Cached get_all() must return data even after file is deleted. Got {len(result)} rows."
        )
        print("  PASS: get_all(use_cache=True) serves from cache without hitting disk")


# ──────────────────────────────────────────────
# Runner
# ──────────────────────────────────────────────

if __name__ == '__main__':
    tests = [
        test_get_all_1000_instruments_under_500ms,
        test_get_all_5000_instruments_under_2000ms,
        test_uuid_lookup_o1_via_index_1000,
        test_uuid_lookup_o1_via_index_5000,
        test_uuid_not_found_returns_none_fast,
        test_index_rebuilt_after_write,
        test_get_stats_accurate_at_scale,
        test_cache_ttl_avoids_repeated_file_reads,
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
    print(f"test_08_load: {passed} passed, {failed} failed")
