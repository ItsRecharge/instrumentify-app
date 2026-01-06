"""
Security Configuration Module - QUICKSTART EXAMPLE

Recommended security settings for production use.
All features enabled by default for maximum security.
"""

# ============================================
# LOGIN & SIGN-IN
# ============================================
# Disables login/sign-in functionality entirely
# Set to False to prevent any user from signing in (NOT RECOMMENDED)
SIGN_IN_ATTEMPTS_ENABLED = True

# ============================================
# RATE LIMITING
# ============================================
# Prevents brute force login attacks
SECURITY_RATE_LIMITING_ENABLED = True
SECURITY_RATE_LIMIT_ATTEMPTS = 5  # Max attempts before blocking
SECURITY_RATE_LIMIT_WINDOW = 300  # Time window in seconds (5 minutes)

# ============================================
# CSRF PROTECTION
# ============================================
# Protects against Cross-Site Request Forgery attacks
# STRONGLY RECOMMENDED to keep enabled in production
SECURITY_CSRF_ENABLED = True

# ============================================
# PASSWORD REQUIREMENTS
# ============================================
# Enforces complex passwords
SECURITY_STRONG_PASSWORDS = True
SECURITY_PASSWORD_MIN_LENGTH = 8
SECURITY_PASSWORD_REQUIRE_UPPERCASE = True
SECURITY_PASSWORD_REQUIRE_LOWERCASE = True
SECURITY_PASSWORD_REQUIRE_NUMBER = True

# ============================================
# DATA PROTECTION
# ============================================
# CSV Injection Protection
SECURITY_CSV_ESCAPING = True

# ============================================
# INPUT VALIDATION
# ============================================
# Validates and sanitizes user input
SECURITY_INPUT_VALIDATION = True
SECURITY_UUID_PATTERN = r'^[a-zA-Z0-9\-]{1,50}$'  # Regex for UUID validation (min 1 char, configurable)
SECURITY_NAME_PATTERN = r'^[a-zA-Z\s\'\-]{1,50}$'
SECURITY_NOTES_MAX_LENGTH = 500

# Maximum field lengths (prevents buffer overflow and CSV corruption)
SECURITY_MAX_FIELD_LENGTHS = {
    'brand': 100,
    'instrument_type': 100,
    'serial_number': 100,
    'condition': 50,
    'location': 200,
    'student_name': 100,
    'student_id': 50,
    'grad_year': 4,
    'email': 255,
    'first_name': 50,
    'last_name': 50,
}

# ============================================
# FILE UPLOAD SECURITY
# ============================================
# Validates file types using MIME checking
SECURITY_VALIDATE_FILE_TYPES = True
SECURITY_MAX_UPLOAD_SIZE_MB = 50

# ============================================
# SESSION SECURITY
# ============================================
# Protects session cookies from theft
SECURITY_SECURE_SESSIONS = True
SECURITY_SESSION_COOKIE_HTTPONLY = True
SECURITY_SESSION_COOKIE_SECURE = False  # Set to True if using HTTPS
SECURITY_SESSION_COOKIE_SAMESITE = 'Lax'

# ============================================
# DATA NORMALIZATION
# ============================================
# Case-insensitive emails and deduplicated dropdowns
SECURITY_NORMALIZE_EMAILS = True
SECURITY_DEDUPLICATE_DROPDOWNS = True
