"""Security utilities for validation, rate limiting, and input sanitization."""

import re
import time
from functools import wraps
from flask import request, flash, render_template, session


class RateLimiter:
    """Efficient rate limiter with automatic cleanup."""
    
    def __init__(self):
        self._attempts = {}
        self._last_cleanup = time.time()
        self._max_identifiers = 10000
    
    def _cleanup_old_entries(self, window_seconds):
        """Remove expired entries to prevent memory growth."""
        now = time.time()
        # Cleanup frequently enough for long-running processes.
        cleanup_interval = min(max(window_seconds, 60), 300)
        if now - self._last_cleanup > cleanup_interval:
            cutoff = now - window_seconds
            for key in list(self._attempts.keys()):
                self._attempts[key] = [t for t in self._attempts[key] if t > cutoff]
                if not self._attempts[key]:
                    del self._attempts[key]

            # Keep a hard upper bound on tracked identifiers.
            if len(self._attempts) > self._max_identifiers:
                sorted_keys = sorted(
                    self._attempts.keys(),
                    key=lambda identifier: min(self._attempts[identifier]) if self._attempts[identifier] else now
                )
                overflow = len(self._attempts) - self._max_identifiers
                for key in sorted_keys[:overflow]:
                    self._attempts.pop(key, None)

            self._last_cleanup = now
    
    def check(self, identifier, max_attempts, window_seconds):
        """Check if request should be allowed. Returns (allowed, remaining_wait_seconds)."""
        now = time.time()
        self._cleanup_old_entries(window_seconds)
        
        if identifier not in self._attempts:
            self._attempts[identifier] = []
        
        # Remove old attempts for this identifier
        cutoff = now - window_seconds
        self._attempts[identifier] = [t for t in self._attempts[identifier] if t > cutoff]
        
        # Check if limit exceeded
        if len(self._attempts[identifier]) >= max_attempts:
            # Calculate how long until oldest attempt expires
            oldest_attempt = min(self._attempts[identifier])
            wait_seconds = int((oldest_attempt + window_seconds) - now)
            return False, max(wait_seconds, 0)
        
        self._attempts[identifier].append(now)
        return True, 0


# Global rate limiter instance
_rate_limiter = RateLimiter()


def rate_limit(max_attempts=None, window_seconds=None, enabled=True):
    """Rate limit decorator with configurable settings."""
    if not enabled:
        # Return passthrough decorator when disabled
        def decorator(f):
            return f
        return decorator
    
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            identifier = request.remote_addr
            
            allowed, wait_seconds = _rate_limiter.check(identifier, max_attempts, window_seconds)
            if not allowed:
                wait_minutes = wait_seconds // 60
                wait_secs = wait_seconds % 60
                if wait_minutes > 0:
                    wait_text = f'{wait_minutes} minute(s) and {wait_secs} second(s)' if wait_secs > 0 else f'{wait_minutes} minute(s)'
                else:
                    wait_text = f'{wait_secs} second(s)'
                    
                flash(f'Too many login attempts! You have exceeded the limit of {max_attempts} attempts. '
                      f'Please wait {wait_text} before trying again.', 'error')
                return render_template('login.html'), 429
            
            return f(*args, **kwargs)
        return wrapper
    return decorator


def is_valid_email(email):
    """Validate email format and prevent common attacks."""
    if not email or '..' in email:  # Reject consecutive dots
        return False
    
    # Improved RFC 5322 simplified pattern - supports newer TLDs and international domains
    # Allows 1+ char TLDs for future compatibility
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{1,}$'
    return re.match(pattern, email) is not None


def is_valid_password(password, config):
    """Validate password against configured requirements. Returns (is_valid, message) with clear constraint info."""
    if not config.get('SECURITY_STRONG_PASSWORDS', False):
        # Legacy mode: minimum 6 characters
        if len(password) < 6:
            return False, "Password must be at least 6 characters"
        return True, "Valid"
    
    # Strong password mode - collect all requirements for helpful messaging
    requirements = []
    failed = []
    
    min_length = config.get('SECURITY_PASSWORD_MIN_LENGTH', 8)
    requirements.append(f"at least {min_length} characters")
    if len(password) < min_length:
        failed.append(f"at least {min_length} characters (currently {len(password)})")
    
    # Note: defaults are False to match config_security.py defaults
    if config.get('SECURITY_PASSWORD_REQUIRE_UPPERCASE', False):
        requirements.append("one uppercase letter (A-Z)")
        if not re.search(r'[A-Z]', password):
            failed.append("one uppercase letter (A-Z)")
    
    if config.get('SECURITY_PASSWORD_REQUIRE_LOWERCASE', False):
        requirements.append("one lowercase letter (a-z)")
        if not re.search(r'[a-z]', password):
            failed.append("one lowercase letter (a-z)")
    
    if config.get('SECURITY_PASSWORD_REQUIRE_NUMBER', False):
        requirements.append("one number (0-9)")
        if not re.search(r'[0-9]', password):
            failed.append("one number (0-9)")
    
    if failed:
        return False, f"Password is missing: {', '.join(failed)}"
    
    return True, "Valid"


def escape_csv_value(value, enabled=True):
    """Escape CSV values to prevent formula injection attacks."""
    if not enabled or value is None:
        return str(value) if value is not None else ''
    
    value = str(value).strip()
    
    # Prevent CSV formula injection
    if value and value[0] in ['=', '+', '-', '@', '\t', '\r']:
        value = "'" + value
    
    # Quote if contains special characters
    if '"' in value or ',' in value or '\n' in value:
        return f'"{value.replace(chr(34), chr(34)+chr(34))}"'
    
    return value


def validate_name(name, max_length=100):
    """Validate name format. Supports international characters, numbers (for suffixes like III), spaces, hyphens, apostrophes, dots, parentheses, and special Unicode characters."""
    if not name:
        return False
    name = name.strip()
    if len(name) > max_length or len(name) < 1:
        return False
    # Allow Unicode letters, numbers, spaces, hyphens, apostrophes, dots, parentheses, 
    # and common special characters (Hawaiian ʻokina, etc.)
    # This supports international names, nicknames in parentheses, Roman numerals, and cultural names
    return bool(re.match(r"^[\w\s\'\-\.\(\)ʻʼ`]+$", name, re.UNICODE))


def validate_uuid(uuid_code, pattern=r'^[a-zA-Z0-9\-_./:# +&]{1,100}$'):
    """Validate UUID format. Allows alphanumeric, hyphens, underscores, dots, slashes, colons, hash, plus, ampersand, and spaces."""
    if not uuid_code:
        return False
    # Strip leading/trailing whitespace but allow internal spaces for some barcode formats
    uuid_code = uuid_code.strip()
    if not uuid_code:
        return False
    return bool(re.match(pattern, uuid_code))


def sanitize_notes(notes, max_length=1000):
    """Sanitize and truncate notes field. Increased to 1000 chars for detailed histories."""
    if not notes:
        return ''
    return notes.strip()[:max_length]


def normalize_email(email, enabled=True):
    """Normalize email to lowercase if enabled."""
    if not email:
        return email
    email = email.strip()
    return email.lower() if enabled else email


def validate_text_length(text, field_name, max_length=200, required=False):
    """Validate text field length and return error message if invalid.
    
    Args:
        text: The text to validate
        field_name: Name of the field for error messages
        max_length: Maximum allowed length
        required: Whether the field is required
    
    Returns:
        Tuple of (is_valid: bool, error_message: str or None)
    """
    if not text or not text.strip():
        if required:
            return False, f"{field_name} is required"
        return True, None
    
    if len(text) > max_length:
        return False, f"{field_name} must be {max_length} characters or less (currently {len(text)} characters)"
    
    return True, None
