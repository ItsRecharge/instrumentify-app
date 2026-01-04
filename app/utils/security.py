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
    
    def _cleanup_old_entries(self, window_seconds):
        """Remove expired entries to prevent memory growth."""
        now = time.time()
        # Cleanup every 5 minutes
        if now - self._last_cleanup > 300:
            cutoff = now - window_seconds
            for key in list(self._attempts.keys()):
                self._attempts[key] = [t for t in self._attempts[key] if t > cutoff]
                if not self._attempts[key]:
                    del self._attempts[key]
            self._last_cleanup = now
    
    def check(self, identifier, max_attempts, window_seconds):
        """Check if request should be allowed."""
        now = time.time()
        self._cleanup_old_entries(window_seconds)
        
        if identifier not in self._attempts:
            self._attempts[identifier] = []
        
        # Remove old attempts for this identifier
        cutoff = now - window_seconds
        self._attempts[identifier] = [t for t in self._attempts[identifier] if t > cutoff]
        
        # Check if limit exceeded
        if len(self._attempts[identifier]) >= max_attempts:
            return False
        
        self._attempts[identifier].append(now)
        return True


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
            
            if not _rate_limiter.check(identifier, max_attempts, window_seconds):
                flash('Too many attempts. Please try again later.', 'error')
                return render_template('login.html'), 429
            
            return f(*args, **kwargs)
        return wrapper
    return decorator


def is_valid_email(email):
    """Validate email format and prevent common attacks."""
    if not email or '..' in email:  # Reject consecutive dots
        return False
    
    # RFC 5322 simplified pattern
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, email) is not None


def is_valid_password(password, config):
    """Validate password against configured requirements."""
    if not config.get('SECURITY_STRONG_PASSWORDS', False):
        # Legacy mode: minimum 6 characters
        if len(password) < 6:
            return False, "Password must be at least 6 characters"
        return True, "Valid"
    
    # Strong password mode
    min_length = config.get('SECURITY_PASSWORD_MIN_LENGTH', 8)
    if len(password) < min_length:
        return False, f"Password must be at least {min_length} characters"
    
    if config.get('SECURITY_PASSWORD_REQUIRE_UPPERCASE', True):
        if not re.search(r'[A-Z]', password):
            return False, "Password must contain at least one uppercase letter"
    
    if config.get('SECURITY_PASSWORD_REQUIRE_LOWERCASE', True):
        if not re.search(r'[a-z]', password):
            return False, "Password must contain at least one lowercase letter"
    
    if config.get('SECURITY_PASSWORD_REQUIRE_NUMBER', True):
        if not re.search(r'[0-9]', password):
            return False, "Password must contain at least one number"
    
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


def validate_name(name, max_length=50):
    """Validate name format (letters, spaces, hyphens, apostrophes)."""
    if not name or len(name) > max_length:
        return False
    return bool(re.match(r"^[a-zA-Z\s\'-]{1,}$", name))


def validate_uuid(uuid_code, pattern=r'^[a-zA-Z0-9-]{3,50}$'):
    """Validate UUID format."""
    return bool(re.match(pattern, uuid_code))


def sanitize_notes(notes, max_length=500):
    """Sanitize and truncate notes field."""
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
