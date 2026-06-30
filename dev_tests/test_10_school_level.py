"""Test: school_level field defaults, backfill, and blank-as-High-School helper."""

import os
import sys
import tempfile

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, PROJECT_ROOT)

from app.models.instrument import InstrumentModel


def _model(tmpdir):
    return InstrumentModel(os.path.join(tmpdir, 'instruments.csv'), {})


def test_school_level_in_fieldnames():
    assert 'school_level' in InstrumentModel.FIELDNAMES


def test_add_without_school_level_defaults_blank_then_helper_reads_high_school():
    """add() leaves an unspecified school_level blank; the helper reads blank as High School."""
    with tempfile.TemporaryDirectory() as tmpdir:
        model = _model(tmpdir)
        model.add({'brand': 'Yamaha', 'instrument_type': 'Tuba', 'serial_number': 'S1',
                   'uuid': 'U-1', 'condition': 'Good', 'checked_out': 'No'})
        row = model.get_by_uuid('U-1', use_cache=False)
        assert InstrumentModel.school_level_or_default(row) == 'High School'


def test_set_all_school_level_backfills_every_row():
    with tempfile.TemporaryDirectory() as tmpdir:
        model = _model(tmpdir)
        model.add({'brand': 'A', 'instrument_type': 'T', 'serial_number': 'S1',
                   'uuid': 'U-1', 'condition': 'Good', 'checked_out': 'No'})
        model.add({'brand': 'B', 'instrument_type': 'T', 'serial_number': 'S2',
                   'uuid': 'U-2', 'condition': 'Good', 'checked_out': 'No',
                   'school_level': 'Middle School'})
        changed = model.set_all_school_level('High School')
        assert changed == 2
        rows = model.get_all(use_cache=False)
        assert all(r['school_level'] == 'High School' for r in rows)


def test_set_all_school_level_returns_zero_on_empty():
    with tempfile.TemporaryDirectory() as tmpdir:
        model = _model(tmpdir)
        assert model.set_all_school_level('High School') == 0


def test_check_in_preserves_school_level():
    with tempfile.TemporaryDirectory() as tmpdir:
        model = _model(tmpdir)
        model.add({'brand': 'A', 'instrument_type': 'T', 'serial_number': 'S1',
                   'uuid': 'U-1', 'condition': 'Good', 'checked_out': 'Yes',
                   'student_name': 'Sam', 'school_level': 'Middle School'})
        model.check_in('U-1')
        row = model.get_by_uuid('U-1', use_cache=False)
        assert row['school_level'] == 'Middle School'
        assert row['checked_out'] == 'No'


if __name__ == '__main__':
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
            print(f"  PASS: {name}")
