"""Instrument model for CRUD operations."""

import os
import csv
from app.utils.security import escape_csv_value
from app.utils.cache import SimpleCache
from app.utils.file_ops import locked_file_path, atomic_write_csv


class InstrumentModel:
    """Handle instrument CRUD operations with in-memory caching."""
    
    FIELDNAMES = [
        'brand', 'instrument_type', 'serial_number', 'uuid', 'condition',
        'checked_out', 'location', 'student_name', 'student_email', 'grad_year', 'student_id',
        'checkout_term', 'checkout_date', 'due_date', 'notes', 'images', 'school_level'
    ]

    @staticmethod
    def school_level_or_default(instrument):
        """Return the instrument's school level, treating blank/missing as 'High School'."""
        value = (instrument.get('school_level') or '').strip()
        return value if value else 'High School'

    def __init__(self, csv_file, config):
        self.csv_file = csv_file
        self.config = config
        self._cache = SimpleCache()
        self._uuid_index = {}  # In-memory index for O(1) UUID lookups
        self._ensure_file_exists()
    
    def _ensure_file_exists(self):
        """Create CSV file with headers if it doesn't exist."""
        with locked_file_path(self.csv_file):
            if not os.path.exists(self.csv_file):
                with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
                    writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                    writer.writeheader()
    
    def get_all(self, use_cache=True):
        """Get all instruments with caching.
        
        Args:
            use_cache: If True, return cached results (60s TTL), otherwise read from disk
        """
        if use_cache:
            cached = self._cache.get('all_instruments')
            if cached is not None:
                return cached
        
        instruments = []
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    instruments = list(reader)
        except FileNotFoundError:
            pass
        
        # Cache for 5 minutes — reduces full CSV reads under concurrent load
        self._cache.set('all_instruments', instruments, ttl=300)
        
        # Build UUID index for O(1) lookups
        self._uuid_index = {i.get('uuid'): i for i in instruments if i.get('uuid')}
        
        return instruments
    
    def get_by_uuid(self, uuid, use_cache=True):
        """Get single instrument by UUID using indexed lookup (O(1))."""
        # Try index first (O(1) lookup)
        if use_cache and uuid in self._uuid_index:
            return self._uuid_index[uuid]
        
        # Fallback to full scan if index not built or cache disabled
        for instrument in self.get_all(use_cache=use_cache):
            if instrument.get('uuid') == uuid:
                return instrument
        return None
    
    def uuid_exists(self, uuid):
        """Check if UUID already exists using O(1) index lookup."""
        # Use index if available
        if self._uuid_index:
            return uuid in self._uuid_index
        # Otherwise do normal lookup
        return self.get_by_uuid(uuid) is not None
    
    def add(self, instrument_data):
        """
        Add new instrument.
        
        Args:
            instrument_data: Dict with instrument fields
        """
        # Ensure all required fields exist
        for field in self.FIELDNAMES:
            if field not in instrument_data:
                instrument_data[field] = ''

        with locked_file_path(self.csv_file):
            with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                if f.tell() == 0:
                    writer.writeheader()
                writer.writerow(instrument_data)
        
        # Invalidate cache after write
        self._invalidate_cache()
    
    def update(self, uuid, updates):
        """
        Update existing instrument.
        
        Args:
            uuid: Instrument UUID
            updates: Dict of fields to update
        
        Returns:
            True if updated, False if not found
        """
        with locked_file_path(self.csv_file):
            instruments = self.get_all(use_cache=False)
            found = False

            for instrument in instruments:
                if instrument.get('uuid') == uuid:
                    instrument.update(updates)
                    found = True
                    break

            if found:
                self._write_all(instruments)
                # Invalidate cache after write
                self._invalidate_cache()

            return found

    def update_instrument(self, uuid, **updates):
        """Backward-compatible helper that filters to known fields before updating."""
        allowed_updates = {k: v for k, v in updates.items() if k in self.FIELDNAMES}
        if not allowed_updates:
            return False
        return self.update(uuid, allowed_updates)

    def change_uuid(self, old_uuid, new_uuid):
        """Rename an instrument's UUID and cascade the change to dependent CSVs.

        Returns (True, None) on success, (False, reason) on validation failure.
        Cascades to checkout_history (instrument_uuid column) and any registered
        UUID-keyed trackers passed via app.return_reminder_tracker.rename_uuid().
        Callers are responsible for invoking those cascades; this method only
        rewrites the instruments.csv row.
        """
        old_uuid = (old_uuid or '').strip()
        new_uuid = (new_uuid or '').strip()
        if not new_uuid:
            return False, 'New UUID cannot be empty.'
        if old_uuid == new_uuid:
            return False, 'New UUID is the same as the current UUID.'
        with locked_file_path(self.csv_file):
            instruments = self.get_all(use_cache=False)
            found = False
            for instrument in instruments:
                if instrument.get('uuid') == new_uuid:
                    return False, f'UUID "{new_uuid}" is already in use by another instrument.'
            for instrument in instruments:
                if instrument.get('uuid') == old_uuid:
                    instrument['uuid'] = new_uuid
                    found = True
                    break
            if not found:
                return False, f'No instrument with UUID "{old_uuid}" found.'
            self._write_all(instruments)
            self._invalidate_cache()
        return True, None
    
    def delete(self, uuid):
        """
        Delete instrument by UUID.
        
        Returns:
            Deleted instrument dict if found, None otherwise
        """
        with locked_file_path(self.csv_file):
            instruments = self.get_all(use_cache=False)
            deleted = None

            for i, instrument in enumerate(instruments):
                if instrument.get('uuid') == uuid:
                    deleted = instruments.pop(i)
                    break

            if deleted:
                self._write_all(instruments)
                # Invalidate cache after write
                self._invalidate_cache()

            return deleted
    
    def check_in(self, uuid):
        """
        Check in an instrument (clear checkout fields).
        
        Returns:
            Previous student name if successful, None if not found
        """
        with locked_file_path(self.csv_file):
            instruments = self.get_all(use_cache=False)
            student_name = None
            found = False

            for instrument in instruments:
                if instrument.get('uuid') == uuid:
                    student_name = instrument.get('student_name', '')
                    instrument['checked_out'] = 'No'
                    instrument['student_name'] = ''
                    instrument['student_email'] = ''
                    instrument['student_id'] = ''
                    instrument['grad_year'] = ''
                    instrument['location'] = ''
                    instrument['checkout_term'] = ''
                    instrument['checkout_date'] = ''
                    instrument['due_date'] = ''
                    found = True
                    break

            if found:
                self._write_all(instruments)
                # Invalidate cache after write
                self._invalidate_cache()
                return student_name

            return None
    
    def bulk_check_in(self, uuids):
        """
        Check in multiple instruments.
        
        Returns:
            Number of instruments checked in
        """
        with locked_file_path(self.csv_file):
            instruments = self.get_all(use_cache=False)
            count = 0

            for instrument in instruments:
                if instrument.get('uuid') in uuids:
                    instrument['checked_out'] = 'No'
                    instrument['student_name'] = ''
                    instrument['student_email'] = ''
                    instrument['student_id'] = ''
                    instrument['grad_year'] = ''
                    instrument['location'] = ''
                    instrument['checkout_term'] = ''
                    instrument['checkout_date'] = ''
                    instrument['due_date'] = ''
                    count += 1

            if count > 0:
                self._write_all(instruments)
                # Invalidate cache after write
                self._invalidate_cache()

            return count

    def set_all_school_level(self, value):
        """Set school_level on every instrument. Returns the number of rows changed."""
        with locked_file_path(self.csv_file):
            instruments = self.get_all(use_cache=False)
            for instrument in instruments:
                instrument['school_level'] = value
            count = len(instruments)
            if count > 0:
                self._write_all(instruments)
                self._invalidate_cache()
            return count

    def _write_all(self, instruments):
        """Write all instruments back to CSV."""
        atomic_write_csv(self.csv_file, self.FIELDNAMES, instruments)
    
    def get_stats(self):
        """Get instrument statistics (uses cached data)."""
        instruments = self.get_all()
        total = len(instruments)
        checked_out = sum(1 for i in instruments if i.get('checked_out') == 'Yes')
        available = total - checked_out
        
        return {
            'total': total,
            'available': available,
            'checked_out': checked_out
        }
    
    def _invalidate_cache(self):
        """Invalidate all caches after data modification."""
        self._cache.clear()
        self._uuid_index.clear()
    
    def get_cache_stats(self):
        """Get cache statistics for monitoring."""
        return {
            'cache_stats': self._cache.get_stats(),
            'index_size': len(self._uuid_index)
        }
