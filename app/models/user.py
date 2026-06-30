"""User model and authentication operations."""

import os
import csv
import bcrypt
from app.utils.security import normalize_email, escape_csv_value
from app.utils.cache import SimpleCache
from app.utils.file_ops import locked_file_path


class UserModel:
    """Handle user operations - authentication, registration, lookup."""
    
    def __init__(self, csv_file, admin_email, admin_password_hash, config):
        self.csv_file = csv_file
        self.admin_email = admin_email
        self.admin_password_hash = (admin_password_hash or '').strip()
        self.config = config
        self._cache = SimpleCache()
        self._ensure_file_exists()
    
    def _ensure_file_exists(self):
        """Create CSV file with headers if it doesn't exist."""
        with locked_file_path(self.csv_file):
            if not os.path.exists(self.csv_file):
                with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
                    writer = csv.DictWriter(f, fieldnames=['first_name', 'last_name', 'email', 'password'])
                    writer.writeheader()

    def _admin_password_matches(self, email, password):
        """Validate admin credentials using a bcrypt hash."""
        admin_email = normalize_email(
            self.admin_email,
            self.config.get('SECURITY_NORMALIZE_EMAILS', True)
        )
        if email != admin_email:
            return False

        # Enforce hashed admin credentials.
        if not self.admin_password_hash.startswith('$2'):
            return False

        try:
            return bcrypt.checkpw(password.encode('utf-8'), self.admin_password_hash.encode('utf-8'))
        except Exception:
            return False
    
    def exists(self, email):
        """Check if user exists by email (cached)."""
        email = normalize_email(email, self.config.get('SECURITY_NORMALIZE_EMAILS', True))
        
        # Check cache first
        cache_key = f'user_exists:{email}'
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        
        result = False
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        if not row:
                            continue
                        row_email = normalize_email(
                            row.get('email', ''),
                            self.config.get('SECURITY_NORMALIZE_EMAILS', True)
                        )
                        if row_email == email:
                            result = True
                            break
        except FileNotFoundError:
            pass
        
        # Cache result for 5 minutes
        self._cache.set(cache_key, result, ttl=300)
        return result
    
    def exists_by_name(self, full_name):
        """Check if user exists by full name."""
        full_name = full_name.strip()
        
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        if not row:
                            continue
                        user_full_name = f"{row.get('first_name', '')} {row.get('last_name', '')}".strip()
                        if user_full_name == full_name:
                            return True
        except FileNotFoundError:
            pass
        
        return False
    
    def register(self, first_name, last_name, email, password):
        """Register a new user."""
        # Normalize and escape
        email = normalize_email(email, self.config.get('SECURITY_NORMALIZE_EMAILS', True))
        first_name = escape_csv_value(first_name.strip(), self.config.get('SECURITY_CSV_ESCAPING', True))
        last_name = escape_csv_value(last_name.strip(), self.config.get('SECURITY_CSV_ESCAPING', True))
        email = escape_csv_value(email, self.config.get('SECURITY_CSV_ESCAPING', True))
        
        # Hash password
        hashed_password = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt())
        
        # Append to CSV
        with locked_file_path(self.csv_file):
            with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=['first_name', 'last_name', 'email', 'password'])
                if f.tell() == 0:
                    writer.writeheader()
                writer.writerow({
                    'first_name': first_name,
                    'last_name': last_name,
                    'email': email,
                    'password': hashed_password.decode('utf-8')
                })
        
        # Invalidate cache after adding user
        self._cache.clear()
    
    def authenticate(self, email, password):
        """
        Authenticate user credentials.
        
        Returns:
            Full name if authenticated, None otherwise
        """
        email = normalize_email(email, self.config.get('SECURITY_NORMALIZE_EMAILS', True))

        if self._admin_password_matches(email, password):
            return "Admin User"
        
        # Check regular users
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        if not row:
                            continue
                        
                        row_email = normalize_email(
                            row.get('email', ''),
                            self.config.get('SECURITY_NORMALIZE_EMAILS', True)
                        )
                        
                        if row_email == email:
                            try:
                                if bcrypt.checkpw(password.encode('utf-8'), row['password'].encode('utf-8')):
                                    return f"{row['first_name']} {row['last_name']}"
                            except Exception:
                                continue
        except FileNotFoundError:
            pass
        
        return None
    
    def verify_password(self, email, password):
        """
        Verify if a password is correct for a given email.
        
        Returns:
            True if password is correct, False otherwise
        """
        email = normalize_email(email, self.config.get('SECURITY_NORMALIZE_EMAILS', True))

        if self._admin_password_matches(email, password):
            return True
        
        # Check regular users
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        if not row:
                            continue
                        
                        row_email = normalize_email(
                            row.get('email', ''),
                            self.config.get('SECURITY_NORMALIZE_EMAILS', True)
                        )
                        
                        if row_email == email:
                            try:
                                if bcrypt.checkpw(password.encode('utf-8'), row['password'].encode('utf-8')):
                                    return True
                            except Exception:
                                return False
        except FileNotFoundError:
            pass
        
        return False
    
    def _read_fieldnames(self):
        """Return the CSV fieldnames, falling back to the base set."""
        try:
            with open(self.csv_file, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                if reader.fieldnames:
                    return list(reader.fieldnames)
        except (FileNotFoundError, Exception):
            pass
        return ['first_name', 'last_name', 'email', 'password']

    def update_password(self, email, new_password):
        """Replace the bcrypt hash for a user identified by email.

        Returns True if the row was found and updated, False otherwise. Admin
        credentials live in config and are intentionally not updatable here.
        """
        from app.utils.file_ops import atomic_write_csv

        target = normalize_email(email, self.config.get('SECURITY_NORMALIZE_EMAILS', True))
        new_hash = bcrypt.hashpw(new_password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

        updated = False
        with locked_file_path(self.csv_file):
            fieldnames = self._read_fieldnames()
            rows = []
            try:
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        if not row:
                            continue
                        row_email = normalize_email(
                            row.get('email', ''),
                            self.config.get('SECURITY_NORMALIZE_EMAILS', True)
                        )
                        if row_email == target:
                            row['password'] = new_hash
                            updated = True
                        rows.append(row)
            except FileNotFoundError:
                return False

            if not updated:
                return False

            atomic_write_csv(self.csv_file, fieldnames, rows)

        self._cache.clear()
        return True

    def get_all_users(self):
        """Return all regular users as a list of dicts (password excluded)."""
        users = []
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        if not row:
                            continue
                        users.append({
                            'first_name': row.get('first_name', ''),
                            'last_name': row.get('last_name', ''),
                            'email': row.get('email', ''),
                            'role': row.get('role', 'user'),
                            'email_notifications': row.get('email_notifications', 'No'),
                        })
        except FileNotFoundError:
            pass
        return users

    def delete_user(self, email):
        """Remove a user by email. Returns True if found and deleted."""
        from app.utils.file_ops import atomic_write_csv
        target = normalize_email(email, self.config.get('SECURITY_NORMALIZE_EMAILS', True))
        deleted = False
        with locked_file_path(self.csv_file):
            fieldnames = self._read_fieldnames()
            rows = []
            try:
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        if not row:
                            continue
                        row_email = normalize_email(
                            row.get('email', ''),
                            self.config.get('SECURITY_NORMALIZE_EMAILS', True)
                        )
                        if row_email == target:
                            deleted = True
                            continue
                        rows.append(row)
            except FileNotFoundError:
                return False
            if not deleted:
                return False
            atomic_write_csv(self.csv_file, fieldnames, rows)
        self._cache.clear()
        return True

    def get_all_emails(self):
        """Get all user emails (for admin notifications), normalized and deduplicated."""
        normalize = self.config.get('SECURITY_NORMALIZE_EMAILS', True)
        admin_email = normalize_email(self.admin_email, normalize)
        emails = [admin_email]
        seen = {admin_email.lower()}  # Track lowercase versions for deduplication
        
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        email = normalize_email(row.get('email', '').strip(), normalize)
                        if email and email.lower() not in seen:
                            emails.append(email)
                            seen.add(email.lower())
        except FileNotFoundError:
            pass
        
        return emails
