import os
import csv
import bcrypt
from app.utils.security import normalize_email, escape_csv_value
from app.utils.cache import SimpleCache
from app.utils.file_ops import locked_file_path


class UserModel:
    def __init__(self, csv_file, admin_email, admin_password_hash, config):
        self.csv_file = csv_file
        self.admin_email = admin_email
        self.admin_password_hash = (admin_password_hash or '').strip()  # env var can come in w a trailing newline
        self.config = config
        self._cache = SimpleCache()
        self._ensure_file_exists()

    def _ensure_file_exists(self):
        with locked_file_path(self.csv_file):
            if not os.path.exists(self.csv_file):
                with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
                    w = csv.DictWriter(f, fieldnames=['first_name', 'last_name', 'email', 'password'])
                    w.writeheader()


    def _admin_password_matches(self, email, password):
        adm = normalize_email(
            self.admin_email,
            self.config.get('SECURITY_NORMALIZE_EMAILS', True)
        )
        if email != adm:
            return False

        if not self.admin_password_hash.startswith('$2'):  # not a bcrypt hash, dont even try
            return False

        try:
            return bcrypt.checkpw(password.encode('utf-8'), self.admin_password_hash.encode('utf-8'))
        except Exception:
            return False

    def exists(self, email):
        email = normalize_email(email, self.config.get('SECURITY_NORMALIZE_EMAILS', True))

        ck = f'user_exists:{email}'
        hit = self._cache.get(ck)
        if hit is not None:
            return hit

        found = False
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    rdr = csv.DictReader(f)
                    for row in rdr:
                        if not row:
                            continue
                        remail = normalize_email(
                            row.get('email', ''),
                            self.config.get('SECURITY_NORMALIZE_EMAILS', True)
                        )
                        if remail == email:
                            found = True
                            break
        except FileNotFoundError:
            pass

        self._cache.set(ck, found, ttl=300)  # self._cache.set(ck, found)
        return found

    def exists_by_name(self, full_name):
        full_name = full_name.strip()

        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    rdr = csv.DictReader(f)
                    for row in rdr:
                        if not row:
                            continue
                        nm = f"{row.get('first_name', '')} {row.get('last_name', '')}".strip()  # exact match, no lowercasing
                        if nm == full_name:
                            return True
        except FileNotFoundError:
            pass

        return False

    def register(self, first_name, last_name, email, password):
        email = normalize_email(email, self.config.get('SECURITY_NORMALIZE_EMAILS', True))
        first_name = escape_csv_value(first_name.strip(), self.config.get('SECURITY_CSV_ESCAPING', True))
        last_name = escape_csv_value(last_name.strip(), self.config.get('SECURITY_CSV_ESCAPING', True))
        email = escape_csv_value(email, self.config.get('SECURITY_CSV_ESCAPING', True))

        hashed = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt())  # gensalt default is 12 rounds



        with locked_file_path(self.csv_file):
            with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
                w = csv.DictWriter(f, fieldnames=['first_name', 'last_name', 'email', 'password'])
                if f.tell() == 0:
                    w.writeheader()
                w.writerow({
                    'first_name': first_name,
                    'last_name': last_name,
                    'email': email,
                    'password': hashed.decode('utf-8')
                })


        self._cache.clear()

    def authenticate(self, email, password):
        email = normalize_email(email, self.config.get('SECURITY_NORMALIZE_EMAILS', True))

        if self._admin_password_matches(email, password):
            return "Admin User"  # admin lives in config not the csv

        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    rdr = csv.DictReader(f)
                    for row in rdr:
                        if not row:
                            continue

                        remail = normalize_email(
                            row.get('email', ''),
                            self.config.get('SECURITY_NORMALIZE_EMAILS', True)
                        )

                        if remail == email:
                            try:
                                if bcrypt.checkpw(password.encode('utf-8'), row['password'].encode('utf-8')):
                                    return f"{row['first_name']} {row['last_name']}"
                            except Exception:
                                continue
        except FileNotFoundError:
            pass

        return None

    def verify_password(self, email, password):
        email = normalize_email(email, self.config.get('SECURITY_NORMALIZE_EMAILS', True))

        if self._admin_password_matches(email, password):
            return True

        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    rdr = csv.DictReader(f)
                    for row in rdr:
                        if not row:
                            continue

                        remail = normalize_email(
                            row.get('email', ''),
                            self.config.get('SECURITY_NORMALIZE_EMAILS', True)
                        )

                        if remail == email:
                            try:
                                if bcrypt.checkpw(password.encode('utf-8'), row['password'].encode('utf-8')):
                                    return True
                            except Exception:
                                return False
        except FileNotFoundError:
            pass

        return False


    def _read_fieldnames(self):
        try:
            with open(self.csv_file, 'r', encoding='utf-8') as f:
                rdr = csv.DictReader(f)
                if rdr.fieldnames:
                    return list(rdr.fieldnames)
        except (FileNotFoundError, Exception):  # idk why both, exception covers it
            pass
        return ['first_name', 'last_name', 'email', 'password']

    def update_password(self, email, new_password):
        from app.utils.file_ops import atomic_write_csv

        target = normalize_email(email, self.config.get('SECURITY_NORMALIZE_EMAILS', True))
        h = bcrypt.hashpw(new_password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

        changed = False
        with locked_file_path(self.csv_file):
            cols = self._read_fieldnames()
            rows = []
            try:
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    rdr = csv.DictReader(f)
                    for row in rdr:
                        if not row:
                            continue
                        remail = normalize_email(
                            row.get('email', ''),
                            self.config.get('SECURITY_NORMALIZE_EMAILS', True)
                        )
                        if remail == target:
                            row['password'] = h  #keeps any extra columns as is
                            changed = True
                        rows.append(row)
            except FileNotFoundError:
                return False

            if not changed:
                return False

            atomic_write_csv(self.csv_file, cols, rows)

        self._cache.clear()
        return True

    def get_all_users(self):
        out = []
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    rdr = csv.DictReader(f)
                    for row in rdr:
                        if not row:
                            continue
                        out.append({
                            'first_name': row.get('first_name', ''),
                            'last_name': row.get('last_name', ''),
                            'email': row.get('email', ''),
                            'role': row.get('role', 'user'),  # older csvs dont have role
                            'email_notifications': row.get('email_notifications', 'No'),
                        })
        except FileNotFoundError:
            pass
        return out


    def delete_user(self, email):
        from app.utils.file_ops import atomic_write_csv
        target = normalize_email(email, self.config.get('SECURITY_NORMALIZE_EMAILS', True))
        gone = False
        with locked_file_path(self.csv_file):
            cols = self._read_fieldnames()
            rows = []
            try:
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    rdr = csv.DictReader(f)
                    for row in rdr:
                        if not row:
                            continue
                        remail = normalize_email(
                            row.get('email', ''),
                            self.config.get('SECURITY_NORMALIZE_EMAILS', True)
                        )
                        if remail == target:
                            gone = True  # skip it = deleted
                            continue
                        rows.append(row)
            except FileNotFoundError:
                return False
            if not gone:
                return False
            atomic_write_csv(self.csv_file, cols, rows)
        self._cache.clear()
        return True

    def get_all_emails(self):
        norm = self.config.get('SECURITY_NORMALIZE_EMAILS', True)
        adm = normalize_email(self.admin_email, norm)
        lst = [adm]  # admin always first
        seen = {adm.lower()}

        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    rdr = csv.DictReader(f)
                    for row in rdr:
                        email = normalize_email(row.get('email', '').strip(), norm)
                        if email and email.lower() not in seen:
                            lst.append(email)
                            seen.add(email.lower())
        except FileNotFoundError:
            pass

        return lst
