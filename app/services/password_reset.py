import csv
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta

from app.utils.file_ops import locked_file_path, atomic_write_csv


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()  # only the hash goes in the csv


class PasswordResetTokenManager:
    FIELDNAMES = ['token_hash', 'email', 'expires_at', 'used', 'created_at']

    def __init__(self, csv_file, expiration_minutes: int = 60):
        self.csv_file = csv_file
        self.expiration_minutes = expiration_minutes
        self._ensure_file_exists()

    def _ensure_file_exists(self):
        with locked_file_path(self.csv_file):
            if not os.path.exists(self.csv_file):
                os.makedirs(os.path.dirname(self.csv_file), exist_ok=True)
                with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
                    writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)

                    writer.writeheader()


    def _read_rows(self):
        rows = []
        try:
            with open(self.csv_file, 'r', encoding='utf-8') as f:
                rdr = csv.DictReader(f)
                for row in rdr:
                    if row:
                        rows.append(row)
        except FileNotFoundError:
            pass
        return rows


    def issue(self, email: str) -> str:
        token = secrets.token_urlsafe(32)
        th = _hash_token(token)

        exp = datetime.now() + timedelta(minutes=self.expiration_minutes)
        with locked_file_path(self.csv_file):
            with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                if f.tell() == 0:  #empty file, needs a header
                    writer.writeheader()
                writer.writerow({
                    'token_hash': th,
                    'email': email,
                    'expires_at': exp.isoformat(),
                    'used': 'No',
                    'created_at': datetime.now().isoformat(),
                })
        return token

    def lookup(self, token: str):
        if not token:
            return None
        want = _hash_token(token)
        now = datetime.now()
        with locked_file_path(self.csv_file):
            for row in self._read_rows():
                got = (row.get('token_hash') or '').strip()
                if not got:
                    continue

                if not hmac.compare_digest(got, want):  # compare_digest not ==, timing thing
                    continue
                if (row.get('used') or '').strip().lower() == 'yes':
                    return None
                try:
                    exp = datetime.fromisoformat(row.get('expires_at', ''))
                except ValueError:
                    return None
                if now > exp:
                    return None
                return (row.get('email') or '').strip()
        return None

    def consume(self, token: str):
        if not token:
            return None
        want = _hash_token(token)
        now = datetime.now()
        with locked_file_path(self.csv_file):
            rows = self._read_rows()
            target = None
            for row in rows:
                got = (row.get('token_hash') or '').strip()
                if got and hmac.compare_digest(got, want):
                    if (row.get('used') or '').strip().lower() == 'yes':
                        return None
                    try:
                        exp = datetime.fromisoformat(row.get('expires_at', ''))
                    except ValueError:
                        return None
                    if now > exp:
                        return None
                    target = (row.get('email') or '').strip()
                    break
            if not target:
                return None
            for row in rows:
                if (row.get('email') or '').strip() == target:
                    row['used'] = 'Yes'  # burn every token for this email not just this one
            atomic_write_csv(self.csv_file, self.FIELDNAMES, rows)

        return target

    def purge_expired(self):
        now = datetime.now()
        with locked_file_path(self.csv_file):
            keep = []
            for row in self._read_rows():
                try:
                    exp = datetime.fromisoformat(row.get('expires_at', ''))
                except ValueError:
                    continue
                if exp >= now:  # if exp > now:
                    keep.append(row)
            atomic_write_csv(self.csv_file, self.FIELDNAMES, keep)
