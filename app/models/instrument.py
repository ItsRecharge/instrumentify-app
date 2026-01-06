"""Instrument model for CRUD operations."""

import os
import csv
from app.utils.security import escape_csv_value


class InstrumentModel:
    """Handle instrument CRUD operations."""
    
    FIELDNAMES = [
        'brand', 'instrument_type', 'serial_number', 'uuid', 'condition',
        'checked_out', 'location', 'student_name', 'student_email', 'grad_year', 'student_id',
        'checkout_term', 'checkout_date', 'due_date', 'notes', 'images'
    ]
    
    def __init__(self, csv_file, config):
        self.csv_file = csv_file
        self.config = config
        self._ensure_file_exists()
    
    def _ensure_file_exists(self):
        """Create CSV file with headers if it doesn't exist."""
        if not os.path.exists(self.csv_file):
            with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                writer.writeheader()
    
    def get_all(self):
        """Get all instruments."""
        instruments = []
        try:
            with open(self.csv_file, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                instruments = list(reader)
        except FileNotFoundError:
            pass
        return instruments
    
    def get_by_uuid(self, uuid):
        """Get single instrument by UUID."""
        for instrument in self.get_all():
            if instrument.get('uuid') == uuid:
                return instrument
        return None
    
    def uuid_exists(self, uuid):
        """Check if UUID already exists."""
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
        
        with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
            if f.tell() == 0:
                writer.writeheader()
            writer.writerow(instrument_data)
    
    def update(self, uuid, updates):
        """
        Update existing instrument.
        
        Args:
            uuid: Instrument UUID
            updates: Dict of fields to update
        
        Returns:
            True if updated, False if not found
        """
        instruments = self.get_all()
        found = False
        
        for instrument in instruments:
            if instrument.get('uuid') == uuid:
                instrument.update(updates)
                found = True
                break
        
        if found:
            self._write_all(instruments)
        
        return found

    def update_instrument(self, uuid, **updates):
        """Backward-compatible helper that filters to known fields before updating."""
        allowed_updates = {k: v for k, v in updates.items() if k in self.FIELDNAMES}
        if not allowed_updates:
            return False
        return self.update(uuid, allowed_updates)
    
    def delete(self, uuid):
        """
        Delete instrument by UUID.
        
        Returns:
            Deleted instrument dict if found, None otherwise
        """
        instruments = self.get_all()
        deleted = None
        
        for i, instrument in enumerate(instruments):
            if instrument.get('uuid') == uuid:
                deleted = instruments.pop(i)
                break
        
        if deleted:
            self._write_all(instruments)
        
        return deleted
    
    def check_in(self, uuid):
        """
        Check in an instrument (clear checkout fields).
        
        Returns:
            Previous student name if successful, None if not found
        """
        instruments = self.get_all()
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
            return student_name
        
        return None
    
    def bulk_check_in(self, uuids):
        """
        Check in multiple instruments.
        
        Returns:
            Number of instruments checked in
        """
        instruments = self.get_all()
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
        
        return count
    
    def _write_all(self, instruments):
        """Write all instruments back to CSV."""
        with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
            writer.writeheader()
            writer.writerows(instruments)
    
    def get_stats(self):
        """Get instrument statistics."""
        instruments = self.get_all()
        total = len(instruments)
        checked_out = sum(1 for i in instruments if i.get('checked_out') == 'Yes')
        available = total - checked_out
        
        return {
            'total': total,
            'available': available,
            'checked_out': checked_out
        }
