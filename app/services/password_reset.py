"""Password reset token manager.

Tokens are 256-bit URL-safe random strings. Only the SHA-256 hash of the token
is persisted, so a leaked token store cannot be used to reset accounts. Tokens
are single-use, time-limited, and bound to a normalized email.
"""

import csv
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta

from app.utils.file_ops import locked_file_path, atomic_write_csv


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


class PasswordResetTokenManager:
    """Issue, validate, and consume password-reset tokens."""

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
                reader = csv.DictReader(f)
                for row in reader:
                    if row:
                        rows.append(row)
        except FileNotFoundError:
            pass
        return rows

    def issue(self, email: str) -> str:
        """Create a new reset token for `email`. Returns the raw token."""
        token = secrets.token_urlsafe(32)
        token_hash = _hash_token(token)
        expires_at = datetime.now() + timedelta(minutes=self.expiration_minutes)
        with locked_file_path(self.csv_file):
            with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                if f.tell() == 0:
                    writer.writeheader()
                writer.writerow({
                    'token_hash': token_hash,
                    'email': email,
                    'expires_at': expires_at.isoformat(),
                    'used': 'No',
                    'created_at': datetime.now().isoformat(),
                })
        return token

    def lookup(self, token: str):
        """Return the email for a valid, unused, unexpired token, else None.

        Uses constant-time comparison against each stored hash.
        """
        if not token:
            return None
        candidate_hash = _hash_token(token)
        now = datetime.now()
        with locked_file_path(self.csv_file):
            for row in self._read_rows():
                stored_hash = (row.get('token_hash') or '').strip()
                if not stored_hash:
                    continue
                if not hmac.compare_digest(stored_hash, candidate_hash):
                    continue
                if (row.get('used') or '').strip().lower() == 'yes':
                    return None
                try:
                    expires_at = datetime.fromisoformat(row.get('expires_at', ''))
                except ValueError:
                    return None
                if now > expires_at:
                    return None
                return (row.get('email') or '').strip()
        return None

    def consume(self, token: str):
        """Mark all tokens for the matching email as used. Returns the email or None.

        Invalidating siblings prevents an attacker holding a second outstanding
        token for the same account from using it after a successful reset.
        """
        if not token:
            return None
        candidate_hash = _hash_token(token)
        now = datetime.now()
        with locked_file_path(self.csv_file):
            rows = self._read_rows()
            target_email = None
            for row in rows:
                stored_hash = (row.get('token_hash') or '').strip()
                if stored_hash and hmac.compare_digest(stored_hash, candidate_hash):
                    if (row.get('used') or '').strip().lower() == 'yes':
                        return None
                    try:
                        expires_at = datetime.fromisoformat(row.get('expires_at', ''))
                    except ValueError:
                        return None
                    if now > expires_at:
                        return None
                    target_email = (row.get('email') or '').strip()
                    break
            if not target_email:
                return None
            for row in rows:
                if (row.get('email') or '').strip() == target_email:
                    row['used'] = 'Yes'
            atomic_write_csv(self.csv_file, self.FIELDNAMES, rows)
        return target_email

    def purge_expired(self):
        """Remove rows whose expiry is in the past. Best-effort housekeeping."""
        now = datetime.now()
        with locked_file_path(self.csv_file):
            kept = []
            for row in self._read_rows():
                try:
                    expires_at = datetime.fromisoformat(row.get('expires_at', ''))
                except ValueError:
                    continue
                if expires_at >= now:
                    kept.append(row)
            atomic_write_csv(self.csv_file, self.FIELDNAMES, kept)
