import re
import time
from functools import wraps
from flask import request, flash, render_template, session


class RateLimiter:
    def __init__(self):
        self._attempts = {}
        self._last_cleanup = time.time()
        self._max_identifiers = 10000  # cap it so a flood of ips cant eat all the memory

    def _cleanup_old_entries(self, window_seconds):
        now = time.time()
        every = min(max(window_seconds, 60), 300)
        if now - self._last_cleanup > every:  # dont sweep on every single request
            cut = now - window_seconds
            for key in list(self._attempts.keys()):
                self._attempts[key] = [t for t in self._attempts[key] if t > cut]
                if not self._attempts[key]:
                    del self._attempts[key]

            if len(self._attempts) > self._max_identifiers:
                by_age = sorted(
                    self._attempts.keys(),
                    key=lambda identifier: min(self._attempts[identifier]) if self._attempts[identifier] else now
                )
                extra = len(self._attempts) - self._max_identifiers
                for key in by_age[:extra]:
                    self._attempts.pop(key, None)

            self._last_cleanup = now


    def check(self, identifier, max_attempts, window_seconds):
        now = time.time()
        self._cleanup_old_entries(window_seconds)


        if identifier not in self._attempts:
            self._attempts[identifier] = []

        cut = now - window_seconds
        self._attempts[identifier] = [t for t in self._attempts[identifier] if t > cut]

        if len(self._attempts[identifier]) >= max_attempts:
            oldest = min(self._attempts[identifier])
            wait = int((oldest + window_seconds) - now)
            return False, max(wait, 0)

        self._attempts[identifier].append(now)
        return True, 0


_rate_limiter = RateLimiter()


def rate_limit(max_attempts=None, window_seconds=None, enabled=True):
    if not enabled:
        def decorator(f):
            return f
        return decorator

    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            ip = request.remote_addr  # behind a proxy this is the proxy ip, chekc later

            ok, wait_s = _rate_limiter.check(ip, max_attempts, window_seconds)
            if not ok:
                mins = wait_s // 60
                secs = wait_s % 60
                if mins > 0:
                    wait_txt = f'{mins} minute(s) and {secs} second(s)' if secs > 0 else f'{mins} minute(s)'
                else:
                    wait_txt = f'{secs} second(s)'
                flash(f'Too many login attempts! You have exceeded the limit of {max_attempts} attempts. '
                      f'Please wait {wait_txt} before trying again.', 'error')
                return render_template('login.html'), 429  # return redirect(url_for('auth.login'))

            return f(*args, **kwargs)
        return wrapper
    return decorator


def is_valid_email(email):
    if not email or '..' in email:  # regex lets a..b thru otherwise
        return False


    pat = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{1,}$'
    return re.match(pat, email) is not None


def is_valid_password(password, config):
    if not config.get('SECURITY_STRONG_PASSWORDS', False):
        if len(password) < 6:  # if len(password) < 8:
            return False, "Password must be at least 6 characters"
        return True, "Valid"

    reqs = []
    missing = []

    min_len = config.get('SECURITY_PASSWORD_MIN_LENGTH', 8)
    reqs.append(f"at least {min_len} characters")
    if len(password) < min_len:
        missing.append(f"at least {min_len} characters (currently {len(password)})")


    if config.get('SECURITY_PASSWORD_REQUIRE_UPPERCASE', False):
        reqs.append("one uppercase letter (A-Z)")
        if not re.search(r'[A-Z]', password):
            missing.append("one uppercase letter (A-Z)")

    if config.get('SECURITY_PASSWORD_REQUIRE_LOWERCASE', False):
        reqs.append("one lowercase letter (a-z)")
        if not re.search(r'[a-z]', password):
            missing.append("one lowercase letter (a-z)")

    if config.get('SECURITY_PASSWORD_REQUIRE_NUMBER', False):
        reqs.append("one number (0-9)")
        if not re.search(r'[0-9]', password):
            missing.append("one number (0-9)")

    if missing:
        return False, f"Password is missing: {', '.join(missing)}"

    return True, "Valid"



def escape_csv_value(value, enabled=True):
    if not enabled or value is None:
        return str(value) if value is not None else ''

    value = str(value).strip()

    if value and value[0] in ['=', '+', '-', '@', '\t', '\r']:
        value = "'" + value  # excel formula thing, a leading quote makes it plain text

    if '"' in value or ',' in value or '\n' in value:
        return f'"{value.replace(chr(34), chr(34)+chr(34))}"'  #chr(34) is a double quote, cant put one in the f string

    return value



def validate_name(name, max_length=100):
    if not name:
        return False
    name = name.strip()
    if len(name) > max_length or len(name) < 1:  # whitespace only names end up empty here
        return False
    return bool(re.match(r"^[\w\s\'\-\.\(\)ʻʼ`]+$", name, re.UNICODE))



def validate_uuid(uuid_code, pattern=r'^[a-zA-Z0-9\-_./:# +&]{1,100}$'):
    if not uuid_code:
        return False
    uuid_code = uuid_code.strip()

    if not uuid_code:
        return False
    return bool(re.match(pattern, uuid_code))


def sanitize_notes(notes, max_length=1000):
    if not notes:
        return ''
    return notes.strip()[:max_length]


def normalize_email(email, enabled=True):
    if not email:
        return email
    email = email.strip()
    return email.lower() if enabled else email


def validate_text_length(text, field_name, max_length=200, required=False):
    if not text or not text.strip():
        if required:
            return False, f"{field_name} is required"
        return True, None

    if len(text) > max_length:
        return False, f"{field_name} must be {max_length} characters or less (currently {len(text)} characters)"

    return True, None
