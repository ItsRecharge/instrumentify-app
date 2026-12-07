import os
import csv
from datetime import datetime, timedelta
import secrets
from app.utils.file_ops import locked_file_path, atomic_write_csv


class CheckoutHistory:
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
        with locked_file_path(self.csv_file):
            if not os.path.exists(self.csv_file):
                with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
                    w = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                    w.writeheader()

    def add_entry(self, instrument_uuid, student_name, student_email='',
                  student_id='', grad_year='', checkout_term='', condition_images='',
                  action_type='checkout', admin_notes='', storage_location='unknown',
                  local_image_paths='', cloud_file_ids=''):
        with locked_file_path(self.csv_file):
            with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
                w = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                if f.tell() == 0:
                    w.writeheader()
                w.writerow({
                    'timestamp': datetime.now().isoformat(),  #local time not utc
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
        hist = []
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    rdr = csv.DictReader(f)
                    for row in rdr:
                        if row.get('instrument_uuid') == instrument_uuid:  # full scan but the history csv is small
                            hist.append(row)
        except FileNotFoundError:
            pass
        return hist

    def get_all(self):
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    return list(csv.DictReader(f))
        except FileNotFoundError:
            return []

    def rename_uuid(self, old_uuid, new_uuid):
        if not old_uuid or not new_uuid or old_uuid == new_uuid:
            return 0
        n = 0
        with locked_file_path(self.csv_file):
            if not os.path.exists(self.csv_file):
                return 0
            rows = []
            with open(self.csv_file, 'r', encoding='utf-8') as f:
                rdr = csv.DictReader(f)
                for row in rdr:
                    if (row.get('instrument_uuid') or '').strip() == old_uuid:  # keeps history attached when a uuid gets edited
                        row['instrument_uuid'] = new_uuid
                        n += 1

                    rows.append(row)
            if n:
                atomic_write_csv(self.csv_file, self.FIELDNAMES, rows)

        return n

    def log_checkout(self, uuid, student_name, student_email='', student_id='', grad_year='', checkout_term='', condition_out='', admin_user='Unknown', admin_notes=''):
        bits = [admin_notes or f'Manual checkout - {checkout_term or "Unknown"}']
        if condition_out:
            bits.append(f'Condition out: {condition_out}')
        bits.append(f'Admin: {admin_user}')
        notes = ' | '.join([p for p in bits if p])  # notes = ' | '.join(bits)
        self.add_entry(
            instrument_uuid=uuid,
            student_name=student_name,
            student_email=student_email,
            student_id=student_id,
            grad_year=grad_year,
            checkout_term=checkout_term,
            condition_images='',
            action_type='checkout',
            admin_notes=notes,
            storage_location='unknown',
            local_image_paths='',
            cloud_file_ids='',
        )


class SignupCodeManager:
    FIELDNAMES = ['code', 'expires_at', 'used', 'created_at']

    def __init__(self, csv_file, expiration_minutes=60):
        self.csv_file = csv_file
        self.expiration_minutes = expiration_minutes
        self._ensure_file_exists()

    def _ensure_file_exists(self):
        with locked_file_path(self.csv_file):
            if not os.path.exists(self.csv_file):
                with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
                    w = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                    w.writeheader()


    def _generate_code(self):
        import string
        alphabet = string.ascii_uppercase + string.digits
        return ''.join(secrets.choice(alphabet) for _ in range(6))  # return ''.join(random.choice(alphabet) for _ in range(6))


    def create(self):
        exp = datetime.now() + timedelta(minutes=self.expiration_minutes)


        with locked_file_path(self.csv_file):
            taken = set()
            if os.path.exists(self.csv_file):
                try:
                    with open(self.csv_file, 'r', encoding='utf-8') as f:
                        rdr = csv.DictReader(f)
                        for row in rdr:
                            c = (row.get('code') or '').strip().upper()
                            if c:
                                taken.add(c)
                except FileNotFoundError:
                    pass

            code = None
            for _ in range(10):  # 10 tries is plenty, 36^6 codes
                cand = self._generate_code().upper()

                if cand not in taken:
                    code = cand
                    break

            if not code:
                raise RuntimeError('Could not generate a unique sign-up code')

            with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
                w = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                if f.tell() == 0:
                    w.writeheader()
                w.writerow({
                    'code': code,
                    'expires_at': exp.isoformat(),
                    'used': 'No',
                    'created_at': datetime.now().isoformat(),
                })

        return code, exp.isoformat()

    def validate(self, code):
        code = code.strip().upper() if code else ''

        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    rdr = csv.DictReader(f)
                    for row in rdr:
                        sc = (row.get('code') or '').strip().upper()
                        if sc == code:
                            if row.get('used', 'No').lower() == 'yes':  # used codes stay in the file, just flagged
                                return False, "Code already used"

                            try:
                                exp = datetime.fromisoformat(row.get('expires_at', ''))
                                if datetime.now() > exp:
                                    return False, "Code expired"
                            except ValueError:
                                return False, "Invalid code format"

                            return True, "Valid"

                    return False, "Code not found (codes are not case-sensitive)"
        except FileNotFoundError:
            return False, "No codes generated yet"


    def mark_used(self, code):
        code = code.strip().upper() if code else ''

        try:
            with locked_file_path(self.csv_file):
                rows = []
                cols = self.FIELDNAMES
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    rdr = csv.DictReader(f)
                    cols = rdr.fieldnames or self.FIELDNAMES  # keep whatever columns the file already has
                    for row in rdr:
                        sc = (row.get('code') or '').strip().upper()
                        if sc == code:
                            row['used'] = 'Yes'
                        rows.append(row)

                atomic_write_csv(self.csv_file, cols, rows)
        except Exception as e:
            print(f"Error marking code as used: {e}")  # should be logging not print


    def get_active_codes(self):
        out = []
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    rdr = csv.DictReader(f)
                    for row in rdr:
                        if row.get('used', 'No').lower() == 'no':
                            try:
                                exp = datetime.fromisoformat(row.get('expires_at', ''))
                                if datetime.now() <= exp:  # if datetime.now() < exp:
                                    out.append({
                                        'code': row.get('code'),
                                        'expires_at': row.get('expires_at'),
                                        'created_at': row.get('created_at'),
                                    })
                            except ValueError:
                                pass
        except FileNotFoundError:
            pass
        return out


class CheckoutRequestTracker:
    FIELDNAMES = ['row_number', 'status', 'comment', 'processed_at']


    def __init__(self, csv_file):
        self.csv_file = csv_file
        self._ensure_file_exists()


    def _ensure_file_exists(self):
        with locked_file_path(self.csv_file):
            if not os.path.exists(self.csv_file):
                with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
                    w = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                    w.writeheader()

    def get_all_statuses(self):
        st = {}
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    rdr = csv.DictReader(f)
                    for row in rdr:
                        try:
                            rn = int(row.get('row_number', '').strip())
                            st[rn] = row
                        except (TypeError, ValueError):
                            continue
        except FileNotFoundError:
            pass
        return st

    def save_status(self, row_number, status, comment=''):
        with locked_file_path(self.csv_file):
            existing_st = self.get_all_statuses()

            if row_number in existing_st:
                rows = []
                try:
                    with open(self.csv_file, 'r', encoding='utf-8') as f:
                        rdr = csv.DictReader(f)
                        for row in rdr:
                            try:
                                rn = int(row.get('row_number', '').strip())
                                if rn == row_number:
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
                    w = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                    if f.tell() == 0:
                        w.writeheader()
                    w.writerow({
                        'row_number': row_number,
                        'status': status,
                        'comment': comment,
                        'processed_at': datetime.now().isoformat(),
                    })

    def try_transition_to(self, row_number, status, comment=''):
        with locked_file_path(self.csv_file):
            existing_st = self.get_all_statuses()
            cur = existing_st.get(row_number)
            prev = (cur or {}).get('status', '')

            if prev in ('approved', 'denied'):
                return False, prev

            self.save_status(row_number, status, comment)
            return True, prev


class RenewalRequestTracker:  # copy of the checkout one, should merge these
    FIELDNAMES = ['row_number', 'status', 'comment', 'processed_at']


    def __init__(self, csv_file):
        self.csv_file = csv_file
        self._ensure_file_exists()

    def _ensure_file_exists(self):
        with locked_file_path(self.csv_file):
            if not os.path.exists(self.csv_file):
                with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
                    w = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                    w.writeheader()

    def get_all_statuses(self):
        st = {}
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    rdr = csv.DictReader(f)
                    for row in rdr:
                        try:
                            rn = int(row.get('row_number', '').strip())
                            st[rn] = row
                        except (TypeError, ValueError):
                            continue
        except FileNotFoundError:
            pass
        return st


    def save_status(self, row_number, status, comment=''):
        with locked_file_path(self.csv_file):
            existing_st = self.get_all_statuses()

            if row_number in existing_st:
                rows = []
                try:
                    with open(self.csv_file, 'r', encoding='utf-8') as f:
                        rdr = csv.DictReader(f)
                        for row in rdr:
                            try:
                                rn = int(row.get('row_number', '').strip())
                                if rn == row_number:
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
                    w = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                    if f.tell() == 0:
                        w.writeheader()
                    w.writerow({
                        'row_number': row_number,
                        'status': status,
                        'comment': comment,
                        'processed_at': datetime.now().isoformat(),
                    })

    def try_transition_to(self, row_number, status, comment=''):
        with locked_file_path(self.csv_file):
            existing_st = self.get_all_statuses()
            cur = existing_st.get(row_number)
            prev = (cur or {}).get('status', '')

            if prev in ('approved', 'denied'):
                return False, prev

            self.save_status(row_number, status, comment)
            return True, prev
