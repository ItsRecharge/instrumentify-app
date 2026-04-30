"""Checkout history and request management."""

import os
import csv
from datetime import datetime, timedelta
import secrets
from app.utils.file_ops import locked_file_path, atomic_write_csv


class CheckoutHistory:
    """Manage checkout/checkin history logging."""
    
    FIELDNAMES = [
        'timestamp', 'instrument_uuid', 'student_name', 'student_email',
        'student_id', 'grad_year', 'checkout_term', 'condition_images',
        'action_type', 'admin_notes', 'storage_location', 'local_image_paths',
        'cloud_file_ids'
    ]
    
    def __init__(self, csv_file):
        self.csv_file = csv_file
        self._ensure_file_exists()
    
    def _ensure_file_exists(self):
        """Create CSV file if it doesn't exist."""
        with locked_file_path(self.csv_file):
            if not os.path.exists(self.csv_file):
                with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
                    writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                    writer.writeheader()
    
    def add_entry(self, instrument_uuid, student_name, student_email='',
                  student_id='', grad_year='', checkout_term='', condition_images='',
                  action_type='checkout', admin_notes='', storage_location='unknown',
                  local_image_paths='', cloud_file_ids=''):
        """Add checkout/checkin event to history."""
        with locked_file_path(self.csv_file):
            with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                if f.tell() == 0:
                    writer.writeheader()
                writer.writerow({
                    'timestamp': datetime.now().isoformat(),
                    'instrument_uuid': instrument_uuid,
                    'student_name': student_name,
                    'student_email': student_email,
                    'student_id': student_id,
                    'grad_year': grad_year,
                    'checkout_term': checkout_term,
                    'condition_images': condition_images,
                    'action_type': action_type,
                    'admin_notes': admin_notes,
                    'storage_location': storage_location,
                    'local_image_paths': local_image_paths,
                    'cloud_file_ids': cloud_file_ids,
                })
    
    def get_by_instrument(self, instrument_uuid):
        """Get checkout history for specific instrument."""
        history = []
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        if row.get('instrument_uuid') == instrument_uuid:
                            history.append(row)
        except FileNotFoundError:
            pass
        return history
    
    def get_all(self):
        """Get all history entries."""
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    return list(csv.DictReader(f))
        except FileNotFoundError:
            return []

    def rename_uuid(self, old_uuid, new_uuid):
        """Rewrite every history row's instrument_uuid from old_uuid to new_uuid."""
        if not old_uuid or not new_uuid or old_uuid == new_uuid:
            return 0
        renamed = 0
        with locked_file_path(self.csv_file):
            if not os.path.exists(self.csv_file):
                return 0
            rows = []
            with open(self.csv_file, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    if (row.get('instrument_uuid') or '').strip() == old_uuid:
                        row['instrument_uuid'] = new_uuid
                        renamed += 1
                    rows.append(row)
            if renamed:
                atomic_write_csv(self.csv_file, self.FIELDNAMES, rows)
        return renamed

    def log_checkout(self, uuid, student_name, student_email='', student_id='', grad_year='', checkout_term='', condition_out='', admin_user='Unknown', admin_notes=''):
        """Compatibility helper for manual checkout logging."""
        note_parts = [admin_notes or f'Manual checkout - {checkout_term or "Unknown"}']
        if condition_out:
            note_parts.append(f'Condition out: {condition_out}')
        note_parts.append(f'Admin: {admin_user}')
        composed_notes = ' | '.join([p for p in note_parts if p])
        self.add_entry(
            instrument_uuid=uuid,
            student_name=student_name,
            student_email=student_email,
            student_id=student_id,
            grad_year=grad_year,
            checkout_term=checkout_term,
            condition_images='',
            action_type='checkout',
            admin_notes=composed_notes,
            storage_location='unknown',
            local_image_paths='',
            cloud_file_ids='',
        )


class SignupCodeManager:
    """Manage time-limited signup codes."""
    
    FIELDNAMES = ['code', 'expires_at', 'used', 'created_at']
    
    def __init__(self, csv_file, expiration_minutes=60):
        self.csv_file = csv_file
        self.expiration_minutes = expiration_minutes
        self._ensure_file_exists()
    
    def _ensure_file_exists(self):
        """Create CSV file if it doesn't exist."""
        with locked_file_path(self.csv_file):
            if not os.path.exists(self.csv_file):
                with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
                    writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                    writer.writeheader()
    
    def _generate_code(self):
        """Generate random 6-character alphanumeric code."""
        import string
        chars = string.ascii_uppercase + string.digits
        return ''.join(secrets.choice(chars) for _ in range(6))
    
    def create(self):
        """
        Create new signup code.
        
        Returns:
            Tuple of (code, expires_at_iso)
        """
        expires_at = datetime.now() + timedelta(minutes=self.expiration_minutes)

        with locked_file_path(self.csv_file):
            existing_codes = set()
            if os.path.exists(self.csv_file):
                try:
                    with open(self.csv_file, 'r', encoding='utf-8') as f:
                        reader = csv.DictReader(f)
                        for row in reader:
                            stored = (row.get('code') or '').strip().upper()
                            if stored:
                                existing_codes.add(stored)
                except FileNotFoundError:
                    pass

            code = None
            for _ in range(10):
                candidate = self._generate_code().upper()
                if candidate not in existing_codes:
                    code = candidate
                    break

            if not code:
                raise RuntimeError('Could not generate a unique sign-up code')

            with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                if f.tell() == 0:
                    writer.writeheader()
                writer.writerow({
                    'code': code,
                    'expires_at': expires_at.isoformat(),
                    'used': 'No',
                    'created_at': datetime.now().isoformat(),
                })

        return code, expires_at.isoformat()
    
    def validate(self, code):
        """
        Validate signup code (case-insensitive).
        
        Returns:
            Tuple of (is_valid: bool, message: str)
        """
        # Normalize code to uppercase for case-insensitive comparison
        code = code.strip().upper() if code else ''
        
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        stored_code = (row.get('code') or '').strip().upper()
                        if stored_code == code:
                            if row.get('used', 'No').lower() == 'yes':
                                return False, "Code already used"

                            try:
                                expires_at = datetime.fromisoformat(row.get('expires_at', ''))
                                if datetime.now() > expires_at:
                                    return False, "Code expired"
                            except ValueError:
                                return False, "Invalid code format"

                            return True, "Valid"

                    return False, "Code not found (codes are not case-sensitive)"
        except FileNotFoundError:
            return False, "No codes generated yet"
    
    def mark_used(self, code):
        """Mark signup code as used (case-insensitive)."""
        code = code.strip().upper() if code else ''
        
        try:
            with locked_file_path(self.csv_file):
                rows = []
                fieldnames = self.FIELDNAMES
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    fieldnames = reader.fieldnames or self.FIELDNAMES
                    for row in reader:
                        stored_code = (row.get('code') or '').strip().upper()
                        if stored_code == code:
                            row['used'] = 'Yes'
                        rows.append(row)

                atomic_write_csv(self.csv_file, fieldnames, rows)
        except Exception as e:
            print(f"Error marking code as used: {e}")
    
    def get_active_codes(self):
        """Get all unused, non-expired signup codes."""
        codes = []
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        if row.get('used', 'No').lower() == 'no':
                            try:
                                expires_at = datetime.fromisoformat(row.get('expires_at', ''))
                                if datetime.now() <= expires_at:
                                    codes.append({
                                        'code': row.get('code'),
                                        'expires_at': row.get('expires_at'),
                                        'created_at': row.get('created_at'),
                                    })
                            except ValueError:
                                pass
        except FileNotFoundError:
            pass
        return codes


class CheckoutRequestTracker:
    """Track processed checkout requests to prevent reprocessing."""

    FIELDNAMES = ['row_number', 'status', 'comment', 'processed_at']

    def __init__(self, csv_file):
        self.csv_file = csv_file
        self._ensure_file_exists()

    def _ensure_file_exists(self):
        """Create CSV file if it doesn't exist."""
        with locked_file_path(self.csv_file):
            if not os.path.exists(self.csv_file):
                with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
                    writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                    writer.writeheader()

    def get_all_statuses(self):
        """Load all processed checkout statuses."""
        statuses = {}
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        try:
                            row_num = int(row.get('row_number', '').strip())
                            statuses[row_num] = row
                        except (TypeError, ValueError):
                            continue
        except FileNotFoundError:
            pass
        return statuses

    def save_status(self, row_number, status, comment=''):
        """Save checkout request status. Updates existing entry or creates new one."""
        with locked_file_path(self.csv_file):
            existing_statuses = self.get_all_statuses()

            if row_number in existing_statuses:
                rows = []
                try:
                    with open(self.csv_file, 'r', encoding='utf-8') as f:
                        reader = csv.DictReader(f)
                        for row in reader:
                            try:
                                row_num = int(row.get('row_number', '').strip())
                                if row_num == row_number:
                                    row['status'] = status
                                    row['comment'] = comment
                                    row['processed_at'] = datetime.now().isoformat()
                                rows.append(row)
                            except (TypeError, ValueError):
                                rows.append(row)

                    atomic_write_csv(self.csv_file, self.FIELDNAMES, rows)
                except Exception as e:
                    print(f"Error updating status: {e}")
            else:
                with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
                    writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                    if f.tell() == 0:
                        writer.writeheader()
                    writer.writerow({
                        'row_number': row_number,
                        'status': status,
                        'comment': comment,
                        'processed_at': datetime.now().isoformat(),
                    })

    def try_transition_to(self, row_number, status, comment=''):
        """
        Atomically transition a request to a new status if it has not been finalized.

        Returns:
            (changed: bool, existing_status: str)
        """
        with locked_file_path(self.csv_file):
            existing_statuses = self.get_all_statuses()
            existing = existing_statuses.get(row_number)
            existing_status = (existing or {}).get('status', '')

            if existing_status in ('approved', 'denied'):
                return False, existing_status

            self.save_status(row_number, status, comment)
            return True, existing_status


class RenewalRequestTracker:
    """Track processed renewal requests to prevent reprocessing."""

    FIELDNAMES = ['row_number', 'status', 'comment', 'processed_at']

    def __init__(self, csv_file):
        self.csv_file = csv_file
        self._ensure_file_exists()

    def _ensure_file_exists(self):
        """Create CSV file if it doesn't exist."""
        with locked_file_path(self.csv_file):
            if not os.path.exists(self.csv_file):
                with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
                    writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                    writer.writeheader()

    def get_all_statuses(self):
        """Load all processed renewal statuses."""
        statuses = {}
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        try:
                            row_num = int(row.get('row_number', '').strip())
                            statuses[row_num] = row
                        except (TypeError, ValueError):
                            continue
        except FileNotFoundError:
            pass
        return statuses

    def save_status(self, row_number, status, comment=''):
        """Save renewal request status. Updates existing entry or creates new one."""
        with locked_file_path(self.csv_file):
            existing_statuses = self.get_all_statuses()

            if row_number in existing_statuses:
                rows = []
                try:
                    with open(self.csv_file, 'r', encoding='utf-8') as f:
                        reader = csv.DictReader(f)
                        for row in reader:
                            try:
                                row_num = int(row.get('row_number', '').strip())
                                if row_num == row_number:
                                    row['status'] = status
                                    row['comment'] = comment
                                    row['processed_at'] = datetime.now().isoformat()
                                rows.append(row)
                            except (TypeError, ValueError):
                                rows.append(row)

                    atomic_write_csv(self.csv_file, self.FIELDNAMES, rows)
                except Exception as e:
                    print(f"Error updating status: {e}")
            else:
                with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
                    writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                    if f.tell() == 0:
                        writer.writeheader()
                    writer.writerow({
                        'row_number': row_number,
                        'status': status,
                        'comment': comment,
                        'processed_at': datetime.now().isoformat(),
                    })

    def try_transition_to(self, row_number, status, comment=''):
        """
        Atomically transition a renewal request to a new status if not finalized.

        Returns:
            (changed: bool, existing_status: str)
        """
        with locked_file_path(self.csv_file):
            existing_statuses = self.get_all_statuses()
            existing = existing_statuses.get(row_number)
            existing_status = (existing or {}).get('status', '')

            if existing_status in ('approved', 'denied'):
                return False, existing_status

            self.save_status(row_number, status, comment)
            return True, existing_status
