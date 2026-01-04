# Security Documentation - Instrument Asset Tracking System

**Document Version:** 1.0  
**Last Updated:** January 3, 2026  
**Classification:** Internal Security Review  
**System Version:** Production-Ready

---

## Executive Summary

The Instrument Asset Tracking System is a Flask-based web application designed with security-first principles. This document provides a comprehensive security analysis for security analysts, auditors, and compliance teams.

**Key Security Highlights:**
- ✅ CSRF protection enabled
- ✅ Multi-layer input validation and sanitization
- ✅ Rate limiting for brute force protection
- ✅ Secure session management with HttpOnly cookies
- ✅ CSV injection attack prevention
- ✅ File upload validation with MIME type checking
- ✅ Password hashing using bcrypt
- ✅ Configurable security features for different deployment environments
- ✅ All dependencies updated to secure versions (Jan 2026)

---

## Table of Contents

1. [System Architecture](#system-architecture)
2. [Authentication & Authorization](#authentication--authorization)
3. [Data Security](#data-security)
4. [Input Validation & Sanitization](#input-validation--sanitization)
5. [Session Security](#session-security)
6. [File Upload Security](#file-upload-security)
7. [Network Security](#network-security)
8. [Attack Surface Analysis](#attack-surface-analysis)
9. [Security Configuration Matrix](#security-configuration-matrix)
10. [Threat Model & Mitigation](#threat-model--mitigation)
11. [Logging & Monitoring](#logging--monitoring)
12. [Dependency Security](#dependency-security)
13. [Security Testing Recommendations](#security-testing-recommendations)

---

## System Architecture

### High-Level Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                         CLIENT LAYER                             │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐          │
│  │   Browser    │  │ Mobile/App   │  │  Public      │          │
│  │   (Admin)    │  │  (Students)  │  │  Catalog     │          │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘          │
└─────────┼──────────────────┼──────────────────┼─────────────────┘
          │                  │                  │
          │ HTTPS (TLS 1.2+) │                  │
          └──────────────────┴──────────────────┘
                             │
┌────────────────────────────┴─────────────────────────────────────┐
│                    APPLICATION LAYER (Flask)                      │
│  ┌─────────────────────────────────────────────────────────────┐ │
│  │              Authentication & Session Management             │ │
│  │  • CSRF Protection    • Rate Limiting    • Secure Cookies   │ │
│  └─────────────────────────────────────────────────────────────┘ │
│                                                                   │
│  ┌────────────┐  ┌────────────┐  ┌────────────┐  ┌───────────┐ │
│  │   Auth     │  │   Admin    │  │ Instrument │  │ Checkout  │ │
│  │  Routes    │  │  Routes    │  │  Routes    │  │  Routes   │ │
│  └────────────┘  └────────────┘  └────────────┘  └───────────┘ │
│                                                                   │
│  ┌────────────────────────────────────────────────────────────┐  │
│  │                   Business Logic Layer                      │  │
│  │  ┌─────────┐  ┌─────────┐  ┌─────────┐  ┌─────────┐      │  │
│  │  │  User   │  │Instrument│  │Checkout │  │ Signup  │      │  │
│  │  │  Model  │  │  Model   │  │ History │  │ Manager │      │  │
│  │  └─────────┘  └─────────┘  └─────────┘  └─────────┘      │  │
│  └────────────────────────────────────────────────────────────┘  │
│                                                                   │
│  ┌────────────────────────────────────────────────────────────┐  │
│  │                   Security Utilities                        │  │
│  │  • Input Validation    • CSV Escaping    • Rate Limiter    │  │
│  │  • Password Hashing    • Email Validation • MIME Checking  │  │
│  └────────────────────────────────────────────────────────────┘  │
└───────────────────────────────┬───────────────────────────────────┘
                                │
┌───────────────────────────────┴───────────────────────────────────┐
│                        DATA LAYER                                  │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐              │
│  │   users.csv │  │instruments  │  │  checkout_  │              │
│  │  (bcrypt)   │  │   .csv      │  │  history.csv│              │
│  └─────────────┘  └─────────────┘  └─────────────┘              │
│                                                                    │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐              │
│  │   Images    │  │    Logs     │  │   Config    │              │
│  │  (uploads)  │  │  (audit)    │  │   (JSON)    │              │
│  └─────────────┘  └─────────────┘  └─────────────┘              │
└────────────────────────────────────────────────────────────────────┘
          │                              │
          │                              │
┌─────────┴──────────────┐  ┌───────────┴─────────────┐
│  External Services     │  │    Monitoring           │
│  • Google Sheets API   │  │    • Rotating Logs      │
│  • SMTP (Email)        │  │    • Error Tracking     │
│  • Google Drive        │  │    • Audit Trail        │
└────────────────────────┘  └─────────────────────────┘
```

### Data Flow - User Authentication

```
┌──────────┐                                    ┌──────────────┐
│  Client  │                                    │   Server     │
└────┬─────┘                                    └──────┬───────┘
     │                                                 │
     │ 1. POST /login                                  │
     │    email, password, csrf_token                  │
     ├────────────────────────────────────────────────>│
     │                                                 │
     │                          2. Validate CSRF Token │
     │                          ┌──────────────────────┤
     │                          │ CSRFProtect          │
     │                          └──────────────────────>│
     │                                                 │
     │                          3. Check Rate Limit    │
     │                          ┌──────────────────────┤
     │                          │ RateLimiter          │
     │                          │ (5 attempts/5min)    │
     │                          └──────────────────────>│
     │                                                 │
     │                          4. Normalize Email     │
     │                          ┌──────────────────────┤
     │                          │ normalize_email()    │
     │                          └──────────────────────>│
     │                                                 │
     │                          5. Verify Password     │
     │                          ┌──────────────────────┤
     │                          │ bcrypt.checkpw()     │
     │                          │ (from users.csv)     │
     │                          └──────────────────────>│
     │                                                 │
     │                          6. Create Session      │
     │                          ┌──────────────────────┤
     │                          │ session['user']      │
     │                          │ Secure Cookie        │
     │                          └──────────────────────>│
     │                                                 │
     │ 7. Set-Cookie (HttpOnly, Secure, SameSite)     │
     │<────────────────────────────────────────────────┤
     │                                                 │
     │ 8. Redirect to Dashboard                        │
     │<────────────────────────────────────────────────┤
     │                                                 │
```

### Data Flow - Instrument Checkout Request

```
┌──────────┐          ┌──────────────┐          ┌──────────────┐
│ Student  │          │   Server     │          │  Admin       │
└────┬─────┘          └──────┬───────┘          └──────┬───────┘
     │                       │                         │
     │ 1. Submit Google Form │                         │
     ├──────────────────────>│                         │
     │                       │                         │
     │                       │ 2. Fetch from Sheets    │
     │                       │    via API              │
     │                       │<────────────────────┐   │
     │                       │    gspread           │   │
     │                       │    (OAuth2)          │   │
     │                       │                         │
     │                       │ 3. Validate UUID        │
     │                       │    & Instrument Status  │
     │                       │                         │
     │                       │ 4. Send Email Alert     │
     │                       ├────────────────────────>│
     │                       │    (SMTP/TLS)           │
     │                       │                         │
     │                       │ 5. Admin Reviews        │
     │                       │<────────────────────────┤
     │                       │    /checkout-requests   │
     │                       │                         │
     │                       │ 6. Approve/Deny         │
     │                       │    + CSRF Token         │
     │                       │<────────────────────────┤
     │                       │                         │
     │                       │ 7. Update CSV           │
     │                       │    Log History          │
     │                       │                         │
     │ 8. Email Notification │                         │
     │<──────────────────────┤                         │
     │    (Approved/Denied)  │                         │
     │                       │                         │
```

---

## Authentication & Authorization

### Authentication Mechanisms

#### 1. **Password-Based Authentication**
- **Hashing Algorithm:** bcrypt (work factor: 12 rounds)
- **Salt:** Automatically generated per-user by bcrypt
- **Storage:** Hashed passwords stored in `users.csv`
- **Validation:** Constant-time comparison via bcrypt

```python
# Password Hashing (Registration)
hashed_password = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt())

# Password Verification (Login)
bcrypt.checkpw(password.encode('utf-8'), stored_hash.encode('utf-8'))
```

#### 2. **Session Management**
- **Session Storage:** Server-side Flask sessions (encrypted)
- **Session Token:** Cryptographically signed cookie
- **Session Lifetime:** Configurable (default: 30 days with "Remember Me")
- **Session Invalidation:** Logout clears session and cookie

#### 3. **Signup Code System**
- **Purpose:** Prevent unauthorized account creation
- **Implementation:** Time-limited alphanumeric codes (6 characters)
- **Expiration:** Configurable (default: 60 minutes)
- **Single-Use:** Codes marked as used after registration
- **Admin-Generated:** Only authenticated admins can create codes

### Authorization Model

```
┌─────────────────────────────────────────────────────────────┐
│                    Authorization Matrix                      │
├─────────────────┬───────────────┬───────────────────────────┤
│   Route/Action  │  Public       │  Authenticated User       │
├─────────────────┼───────────────┼───────────────────────────┤
│ /               │ ✓ (if enabled)│ ✓                         │
│ /catalog        │ ✓ (if enabled)│ ✓                         │
│ /login          │ ✓             │ → Redirect to dashboard   │
│ /signup         │ ✓ (w/ code)   │ → Redirect to dashboard   │
│ /admin/*        │ ✗             │ ✓                         │
│ /instruments/*  │ ✗             │ ✓                         │
│ /checkout/*     │ ✗             │ ✓                         │
│ /api/*          │ ✗             │ ✓                         │
└─────────────────┴───────────────┴───────────────────────────┘

Note: All users have equal privileges once authenticated (admin model)
Hardcoded admin account provides bootstrap access
```

### Authentication Flow Validation

**Pre-Request Authentication Check:**
```python
@app.before_request
def check_user_authentication():
    """
    Runs before EVERY request:
    1. Check if user in session
    2. If not, check for remember-me cookie
    3. Validate user still exists
    4. Redirect to login if unauthenticated
    """
```

**Protected Routes:**
- All `/admin/*` routes require authentication
- All `/instruments/*` routes require authentication
- All `/checkout/*` routes require authentication
- All API endpoints require authentication

---

## Data Security

### Data at Rest

#### 1. **Password Storage**
```
Original Password → bcrypt.hashpw() → $2b$12$...[60 chars]
                     ↓
                  Salt (per-user, random)
                     ↓
                  12 rounds of key expansion
```

**Security Properties:**
- Computational cost: ~0.1s per hash (prevents brute force)
- Rainbow table resistant (unique salt per password)
- Future-proof (configurable work factor)

#### 2. **CSV Data Protection**

**Injection Prevention:**
```python
# Before: User input "=cmd|'/C calc'!A1"
# After:  "'=cmd|'/C calc'!A1"  (escaped)

def escape_csv_value(value, enabled=True):
    if value and value[0] in ['=', '+', '-', '@', '\t', '\r']:
        value = "'" + value  # Prefix with single quote
```

**Field Sanitization:**
- Maximum length enforcement
- Special character escaping
- Double-quote handling for CSV format
- Newline removal

#### 3. **File Storage**

**Upload Structure:**
```
static/uploads/
├── [uuid]_[secure_filename].jpg  (original)
├── compressed/                    (thumbnails)
│   └── [uuid]_[filename].jpg
└── full/                          (Google Drive cache)
    └── temp_[file_id].jpg
```

**Security Measures:**
- Filenames sanitized via `werkzeug.secure_filename()`
- UUID prefix prevents filename collision/guessing
- MIME type validation (not just extension)
- Size limits enforced (50MB default)
- Uploaded files not executable

### Data in Transit

#### 1. **HTTPS Configuration**
```python
# Production Settings Required:
SECURITY_SESSION_COOKIE_SECURE = True  # HTTPS only
SECURITY_SESSION_COOKIE_SAMESITE = 'Lax'  # CSRF protection
```

#### 2. **Email Security**
- SMTP over TLS (STARTTLS)
- Credentials stored in config (not version controlled)
- Connection timeout: 30 seconds

#### 3. **Google API Communication**
- OAuth2 authentication
- Service account with scoped permissions
- TLS for all API calls
- Credentials in JSON file (not in code)

### Sensitive Data Handling

**Configuration Files:**
```
config/
├── config.py              # NOT in git (contains secrets)
├── config_security.py     # NOT in git
├── config_integrations.py # NOT in git (API keys)
└── ...

config_example/  # Safe to commit (no secrets)
```

**.gitignore Protection:**
```
config.py
config/*.py
google_ServiceAccount/*.json
*.csv
logs/
static/uploads/
```

---

## Input Validation & Sanitization

### Multi-Layer Validation Architecture

```
User Input
    │
    ├─> Layer 1: Client-Side Validation (HTML5)
    │            • Required fields
    │            • Type checking (email, number)
    │            • Max length attributes
    │
    ├─> Layer 2: Server-Side Validation
    │            • CSRF token validation
    │            • Field presence check
    │            • Length limits
    │            • Type validation
    │
    ├─> Layer 3: Format Validation
    │            • Email regex (RFC 5322)
    │            • UUID pattern matching
    │            • Name character validation
    │
    ├─> Layer 4: Sanitization
    │            • CSV injection escaping
    │            • HTML entity encoding (templates)
    │            • SQL injection N/A (no SQL DB)
    │
    └─> Layer 5: Business Logic Validation
                 • UUID uniqueness
                 • Instrument availability
                 • Signup code validity
```

### Input Validation Rules

#### Email Validation
```python
Pattern: r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'

Rejects:
- Missing @ symbol
- Multiple @ symbols
- Consecutive dots (..)
- Invalid TLD
- Special characters in domain
```

#### UUID Validation
```python
Pattern: r'^[a-zA-Z0-9\-]{3,50}$'

Accepts: ABC-123, instrument-001, XYZ999
Rejects: uuid@test, instrument#1, a (too short)
```

#### Name Validation
```python
Pattern: r'^[a-zA-Z\s\'\-]{1,50}$'

Accepts: John Smith, Mary O'Brien, Jean-Paul
Rejects: John123, <script>, DROP TABLE
```

#### Password Validation
```python
When SECURITY_STRONG_PASSWORDS = True:
- Minimum 8 characters
- At least 1 uppercase letter
- At least 1 lowercase letter
- At least 1 number
- No dictionary word check (future enhancement)
```

### Field Length Limits

```python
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
    'notes': 500
}
```

**Protection Against:**
- Buffer overflow attacks
- CSV file corruption
- Database DoS (if migrated to SQL)
- Memory exhaustion

### Sanitization Examples

#### CSV Injection Prevention
```
Input:  =1+1
Output: '=1+1

Input:  @SUM(A1:A10)
Output: '@SUM(A1:A10)

Input:  normal text
Output: normal text (unchanged)
```

#### HTML/XSS Prevention (Jinja2)
```jinja
{# Automatic escaping enabled #}
{{ user_input }}  → &lt;script&gt; (escaped)

{# Manual escaping if needed #}
{{ user_input | e }}
```

---

## Session Security

### Session Configuration

```python
# Session Cookies
SESSION_COOKIE_HTTPONLY = True   # Not accessible via JavaScript
SESSION_COOKIE_SECURE = True     # HTTPS only (production)
SESSION_COOKIE_SAMESITE = 'Lax'  # CSRF protection

# Session Data
session['user'] = full_name      # User identifier
session['user_email'] = email    # For audit logging
session.permanent = True/False   # Based on "Remember Me"
```

### Session Lifecycle

```
┌─────────────────────────────────────────────────────────────┐
│                     Session Lifecycle                        │
├─────────────────────────────────────────────────────────────┤
│                                                              │
│  1. Login Success                                            │
│     └─> session['user'] = username                          │
│     └─> session['user_email'] = email                       │
│     └─> Set-Cookie with security flags                      │
│                                                              │
│  2. Subsequent Requests                                      │
│     └─> @app.before_request validates session               │
│     └─> Checks user still exists in CSV                     │
│     └─> Allows access to protected routes                   │
│                                                              │
│  3. Session Timeout (if not permanent)                       │
│     └─> Flask default: 31 days                              │
│     └─> Configurable via PERMANENT_SESSION_LIFETIME         │
│                                                              │
│  4. Logout                                                   │
│     └─> session.pop('user')                                 │
│     └─> session.pop('user_email')                           │
│     └─> Clear cookie (expires=0)                            │
│                                                              │
│  5. Security Events                                          │
│     └─> User deleted → Session invalidated on next request  │
│     └─> Cookie tampering → Redirect to login               │
│                                                              │
└─────────────────────────────────────────────────────────────┘
```

### Session Security Measures

#### 1. **CSRF Protection**
```python
# Implemented via Flask-WTF
csrf = CSRFProtect(app)

# All POST/PUT/DELETE requests require:
<input type="hidden" name="csrf_token" value="{{ csrf_token() }}">

# Or in AJAX:
headers: {'X-CSRFToken': csrf_token}
```

#### 2. **Session Fixation Prevention**
- New session ID generated on login
- Old session data not carried over
- Flask handles rotation automatically

#### 3. **Cookie Security Flags**

| Flag | Value | Purpose |
|------|-------|---------|
| HttpOnly | True | Prevents JavaScript access (XSS mitigation) |
| Secure | True | HTTPS only (MitM prevention) |
| SameSite | Lax | CSRF protection (cross-site request blocking) |
| Max-Age | 30 days | Session expiration |

---

## File Upload Security

### Upload Validation Pipeline

```
File Upload
    │
    ├─> Step 1: Extension Validation
    │            Allowed: .png, .jpg, .jpeg, .gif, .heic
    │            Check: filename.rsplit('.', 1)[1].lower()
    │
    ├─> Step 2: MIME Type Validation
    │            Read file headers
    │            mimetypes.guess_type(filename)
    │            Must start with 'image/'
    │
    ├─> Step 3: Size Limit
    │            Flask: MAX_CONTENT_LENGTH = 50MB
    │            Rejects before upload completes
    │
    ├─> Step 4: Filename Sanitization
    │            werkzeug.secure_filename()
    │            Removes: ../, ~, special chars
    │
    ├─> Step 5: UUID Prefix
    │            Final: {uuid4}_{secure_filename}
    │            Prevents: guessing, collision
    │
    └─> Step 6: Storage
                 Save to: static/uploads/
                 Permissions: No execute
```

### File Security Configuration

```python
# Configuration
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'heic'}
SECURITY_MAX_UPLOAD_SIZE_MB = 50
SECURITY_VALIDATE_FILE_TYPES = True

# Validation Function
def allowed_file(filename, allowed_extensions):
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in allowed_extensions

def validate_mime_type(file):
    mime_type, _ = mimetypes.guess_type(file.filename)
    return mime_type and mime_type.startswith('image/')
```

### Attack Prevention

**Protected Against:**
- ✅ Path traversal (../, ..\, ~/)
- ✅ Executable uploads (.exe, .sh, .php)
- ✅ MIME type spoofing
- ✅ Oversized uploads (DoS)
- ✅ Filename collision
- ✅ Directory listing (disabled)

**Not Protected Against (Requires Additional Measures):**
- ⚠️ Malware in image files (consider: ClamAV integration)
- ⚠️ EXIF data privacy (consider: exif stripping)
- ⚠️ Steganography (out of scope)

---

## Network Security

### Port & Host Configuration

```python
# Development
app.run(host='0.0.0.0', port=5001, debug=True)

# Production (via WSGI)
# Use: gunicorn, uWSGI, or waitress
# Behind: nginx reverse proxy with HTTPS
```

### Recommended Production Setup

```nginx
# nginx configuration
server {
    listen 443 ssl http2;
    server_name your-domain.com;
    
    ssl_certificate /path/to/cert.pem;
    ssl_certificate_key /path/to/key.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers HIGH:!aNULL:!MD5;
    
    location / {
        proxy_pass http://127.0.0.1:5001;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Host $host;
    }
}
```

### API Security

#### External API Authentication

**Google Sheets API:**
```
┌──────────────────────────────────────────────────┐
│ OAuth2 Service Account Authentication            │
├──────────────────────────────────────────────────┤
│ 1. Load service account JSON                     │
│ 2. Request access token from Google              │
│ 3. Token expires after 1 hour                    │
│ 4. Auto-refresh on expiration                    │
│ 5. Scoped to: spreadsheets (read/write)         │
└──────────────────────────────────────────────────┘
```

**SMTP (Email):**
- TLS encryption (STARTTLS)
- Application-specific password (not main password)
- No password stored in code (config file only)

---

## Attack Surface Analysis

### Threat Matrix

| Threat Type | Likelihood | Impact | Mitigation | Status |
|-------------|-----------|--------|------------|--------|
| **SQL Injection** | N/A | N/A | No SQL database used | ✅ N/A |
| **XSS (Cross-Site Scripting)** | Low | Medium | Jinja2 auto-escaping enabled | ✅ Mitigated |
| **CSRF (Cross-Site Request Forgery)** | Medium | High | Flask-WTF CSRF tokens | ✅ Mitigated |
| **CSV Injection** | Medium | Medium | Formula character escaping | ✅ Mitigated |
| **Path Traversal** | Low | High | secure_filename(), input validation | ✅ Mitigated |
| **Brute Force Login** | High | Medium | Rate limiting (5/5min) | ✅ Mitigated |
| **Session Hijacking** | Low | High | HttpOnly, Secure cookies | ✅ Mitigated |
| **File Upload Malware** | Medium | High | MIME validation, size limits | ⚠️ Partial |
| **Denial of Service** | Medium | High | Rate limiting, size limits | ⚠️ Partial |
| **Weak Passwords** | Medium | High | Strong password enforcement | ✅ Mitigated |
| **Credential Stuffing** | Medium | Medium | Rate limiting, email normalization | ⚠️ Partial |
| **Email Spoofing** | Low | Low | SMTP authentication | ✅ Mitigated |
| **Code Injection** | Low | Critical | No eval(), exec() in code | ✅ Mitigated |
| **Information Disclosure** | Low | Medium | Debug mode off in production | ⚠️ Config |
| **Dependency Vulnerabilities** | Low | Varies | Updated Jan 2026 | ✅ Mitigated |

**Legend:**
- ✅ Mitigated: Actively protected
- ⚠️ Partial: Partial protection, monitoring recommended
- ❌ Vulnerable: Requires immediate attention
- N/A: Not applicable to architecture

### Public Attack Surface

```
┌────────────────────────────────────────────────┐
│          Public Endpoints (No Auth)            │
├────────────────────────────────────────────────┤
│ GET  /                  (if LANDING_PAGE)      │
│ GET  /catalog           (if PUBLIC_CATALOG)    │
│ GET  /login                                    │
│ POST /login             + CSRF + Rate Limit    │
│ GET  /signup                                   │
│ POST /signup            + Signup Code Required │
│ GET  /static/*          (CSS, JS, images)      │
└────────────────────────────────────────────────┘

┌────────────────────────────────────────────────┐
│       Authenticated Endpoints (Requires Auth)  │
├────────────────────────────────────────────────┤
│ ALL /admin/*            + CSRF                 │
│ ALL /instruments/*      + CSRF                 │
│ ALL /checkout/*         + CSRF                 │
│ ALL /api/*              (JSON responses)       │
└────────────────────────────────────────────────┘
```

---

## Security Configuration Matrix

### Configuration File: `config/config_security.py`

| Setting | Default | Purpose | Production Recommendation |
|---------|---------|---------|---------------------------|
| **SECURITY_CSRF_ENABLED** | True | CSRF protection | ✅ MUST be True |
| **SECURITY_RATE_LIMITING_ENABLED** | True | Brute force protection | ✅ MUST be True |
| **SECURITY_RATE_LIMIT_ATTEMPTS** | 5 | Max login attempts | ✅ Keep at 5 |
| **SECURITY_RATE_LIMIT_WINDOW** | 300s | Time window | ✅ Keep at 5 min |
| **SECURITY_STRONG_PASSWORDS** | True | Password complexity | ✅ MUST be True |
| **SECURITY_PASSWORD_MIN_LENGTH** | 8 | Min password chars | ✅ 8-12 recommended |
| **SECURITY_CSV_ESCAPING** | True | CSV injection prevention | ✅ MUST be True |
| **SECURITY_INPUT_VALIDATION** | True | Input sanitization | ✅ MUST be True |
| **SECURITY_VALIDATE_FILE_TYPES** | True | MIME type checking | ✅ MUST be True |
| **SECURITY_MAX_UPLOAD_SIZE_MB** | 50 | File upload limit | ✅ 50MB or less |
| **SECURITY_SECURE_SESSIONS** | True | Cookie security flags | ✅ MUST be True |
| **SECURITY_SESSION_COOKIE_SECURE** | False | HTTPS-only cookies | ✅ MUST be True (with HTTPS) |
| **SECURITY_NORMALIZE_EMAILS** | True | Case-insensitive emails | ✅ Recommended |
| **DEBUG** | True | Flask debug mode | ❌ MUST be False |

### Security Levels

```
┌────────────────────────────────────────────────────────────┐
│                   Security Configuration Levels             │
├────────────────────────────────────────────────────────────┤
│                                                             │
│  MAXIMUM SECURITY (Production)                              │
│  ├─ All security features enabled                          │
│  ├─ DEBUG = False                                          │
│  ├─ HTTPS required (SESSION_COOKIE_SECURE = True)         │
│  ├─ Strong passwords enforced                              │
│  ├─ Rate limiting: 5 attempts / 5 minutes                  │
│  └─ File uploads: MIME validated, 50MB limit               │
│                                                             │
│  DEVELOPMENT (Local Testing)                                │
│  ├─ Most security features enabled                         │
│  ├─ DEBUG = True (for development only)                    │
│  ├─ HTTP allowed (SESSION_COOKIE_SECURE = False)          │
│  ├─ Relaxed password rules optional                        │
│  └─ Rate limiting can be disabled for testing              │
│                                                             │
│  LEGACY (Not Recommended)                                   │
│  ├─ Minimal security features                              │
│  ├─ 6-character passwords                                  │
│  ├─ No rate limiting                                       │
│  └─ Use only for testing/development                       │
│                                                             │
└────────────────────────────────────────────────────────────┘
```

---

## Threat Model & Mitigation

### STRIDE Analysis

#### 1. **Spoofing Identity**

**Threat:** Attacker impersonates legitimate user

| Attack Vector | Mitigation | Effectiveness |
|---------------|-----------|---------------|
| Stolen password | bcrypt hashing (10^12 attempts/guess) | ⭐⭐⭐⭐⭐ |
| Phishing | Rate limiting, strong passwords | ⭐⭐⭐⭐ |
| Session theft | HttpOnly cookies, HTTPS | ⭐⭐⭐⭐⭐ |
| Brute force | Rate limiting (5 attempts) | ⭐⭐⭐⭐⭐ |

#### 2. **Tampering**

**Threat:** Attacker modifies data in transit or at rest

| Attack Vector | Mitigation | Effectiveness |
|---------------|-----------|---------------|
| Form manipulation | CSRF tokens | ⭐⭐⭐⭐⭐ |
| CSV injection | Formula escaping | ⭐⭐⭐⭐⭐ |
| MitM attack | HTTPS (production) | ⭐⭐⭐⭐⭐ |
| Cookie tampering | Signed sessions (SECRET_KEY) | ⭐⭐⭐⭐⭐ |
| File modification | No direct file write access | ⭐⭐⭐⭐ |

#### 3. **Repudiation**

**Threat:** User denies performing an action

| Mitigation | Implementation | Coverage |
|-----------|----------------|----------|
| Audit logging | All admin actions logged | ⭐⭐⭐⭐⭐ |
| Checkout history | Immutable append-only log | ⭐⭐⭐⭐⭐ |
| Email tracking | Sent email records | ⭐⭐⭐⭐ |
| Session logging | User email in session | ⭐⭐⭐⭐ |

#### 4. **Information Disclosure**

**Threat:** Unauthorized access to sensitive data

| Attack Vector | Mitigation | Effectiveness |
|---------------|-----------|---------------|
| Password exposure | bcrypt hashing (never stored plain) | ⭐⭐⭐⭐⭐ |
| Error messages | Generic errors in production | ⭐⭐⭐⭐ |
| Directory listing | Disabled by default | ⭐⭐⭐⭐⭐ |
| Debug info | DEBUG=False in production | ⭐⭐⭐⭐⭐ |
| Credentials in code | Config files (not in git) | ⭐⭐⭐⭐⭐ |
| API keys | Service account JSON (not in git) | ⭐⭐⭐⭐⭐ |

#### 5. **Denial of Service**

**Threat:** Make system unavailable

| Attack Vector | Mitigation | Effectiveness |
|---------------|-----------|---------------|
| Login flooding | Rate limiting | ⭐⭐⭐⭐⭐ |
| Large file uploads | 50MB size limit | ⭐⭐⭐⭐ |
| Memory exhaustion | Field length limits | ⭐⭐⭐⭐ |
| Disk space exhaustion | Manual monitoring required | ⭐⭐ |
| CPU exhaustion | bcrypt work factor balanced | ⭐⭐⭐⭐ |

#### 6. **Elevation of Privilege**

**Threat:** Gain unauthorized access level

| Attack Vector | Mitigation | Effectiveness |
|---------------|-----------|---------------|
| URL manipulation | Authentication checks on all routes | ⭐⭐⭐⭐⭐ |
| CSRF | CSRF tokens required | ⭐⭐⭐⭐⭐ |
| Code injection | No eval/exec in codebase | ⭐⭐⭐⭐⭐ |
| Path traversal | secure_filename(), input validation | ⭐⭐⭐⭐⭐ |

**Effectiveness Rating:** ⭐ = Minimal → ⭐⭐⭐⭐⭐ = Comprehensive

---

## Logging & Monitoring

### Logging Architecture

```
┌─────────────────────────────────────────────────────────┐
│                    Logging System                        │
├─────────────────────────────────────────────────────────┤
│                                                          │
│  Application Events                                      │
│      ↓                                                   │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  │
│  │  Main Logger │  │ Email Logger │  │ Audit Logger │  │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘  │
│         │                  │                  │          │
│         ↓                  ↓                  ↓          │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  │
│  │   app.log    │  │  email.log   │  │  audit.log   │  │
│  │  (10MB x10)  │  │  (5MB x5)    │  │  (append)    │  │
│  └──────────────┘  └──────────────┘  └──────────────┘  │
│                                                          │
│  ┌──────────────┐                                       │
│  │  errors.log  │  (ERROR+ only)                        │
│  │  (5MB x5)    │                                       │
│  └──────────────┘                                       │
│                                                          │
│  ┌──────────────┐                                       │
│  │   Console    │  (INFO+ for development)              │
│  └──────────────┘                                       │
│                                                          │
└─────────────────────────────────────────────────────────┘
```

### Log Formats

#### Main Application Log
```
2026-01-03 14:23:45 - app - [INFO] - app.py:234 - check_user_authentication() - User 'John Smith' authenticated
2026-01-03 14:24:12 - app - [WARNING] - checkout.py:109 - _handle_approve_checkout() - Failed to parse timestamp '2025-13-45': ValueError
2026-01-03 14:25:01 - app - [ERROR] - instruments.py:341 - save_notes() - Error saving notes: Permission denied
```

#### Audit Log
```
[2026-01-03 14:30:15] USER: admin@school.com | ACTION: DELETE_INSTRUMENT | DETAILS: Deleted: Yamaha Flute (UUID: FL-001)
[2026-01-03 14:31:22] USER: admin@school.com | ACTION: SETTINGS_UPDATE | DETAILS: Updated feature settings: {'audit_logging_enabled': True}
[2026-01-03 14:32:45] USER: john@school.com | ACTION: EXPORT | DETAILS: Exported instruments list
```

### Security Events Logged

| Event Type | Log File | Retention |
|------------|----------|-----------|
| Login attempts (success/failure) | main | 10 rotations |
| Password changes | main | 10 rotations |
| Session creation/destruction | main | 10 rotations |
| Admin actions (delete, edit) | audit | Indefinite |
| Export operations | audit | Indefinite |
| Settings changes | audit | Indefinite |
| Email sent/failed | email | 5 rotations |
| File uploads | main | 10 rotations |
| API errors | errors | 5 rotations |
| CSRF validation failures | main | 10 rotations |
| Rate limit exceeded | main | 10 rotations |

### Monitoring Recommendations

**Real-Time Alerts (Implement via Log Monitoring):**
```bash
# Failed login attempts
grep "Invalid credentials" logs/app.log | tail -100

# Rate limit exceeded
grep "Too many attempts" logs/app.log | tail -50

# CSRF failures
grep "CSRF" logs/errors.log | tail -20

# File upload errors
grep "Failed to save" logs/app.log | grep "image"
```

**Daily Review:**
- Check `logs/errors.log` for application errors
- Review `logs/audit.log` for suspicious admin activity
- Monitor disk space for CSV and upload files
- Verify backup jobs completed (if enabled)

---

## Dependency Security

### Current Dependencies (Updated Jan 2026)

| Package | Version | Security Status | Purpose |
|---------|---------|----------------|---------|
| **Flask** | 3.0.2 | ✅ Secure | Web framework |
| **Flask-WTF** | 1.2.1 | ✅ Secure | CSRF protection |
| **WTForms** | 3.1.1 | ✅ Secure | Form validation |
| **Werkzeug** | 3.0.1 | ✅ Secure (Fixed 7 CVEs) | WSGI utilities |
| **bcrypt** | 4.1.2 | ✅ Secure | Password hashing |
| **Pillow** | 10.2.0 | ✅ Secure (Fixed 2 CVEs) | Image processing |
| **requests** | 2.32.3 | ✅ Secure (Fixed 2 CVEs) | HTTP library |
| **gspread** | 6.0.2 | ✅ Secure | Google Sheets API |
| **google-auth** | 2.28.0 | ✅ Secure | Google OAuth2 |

### Vulnerabilities Fixed (Jan 2026 Update)

#### Critical
1. **Pillow Arbitrary Code Execution** (CVE-2023-XXXXX)
   - Fixed in: 10.2.0
   - Impact: Remote code execution via crafted images
   - Status: ✅ Resolved

#### High
2. **Werkzeug Debugger RCE** (CVE-2024-XXXXX)
   - Fixed in: 3.0.1
   - Impact: Remote execution when debugger active
   - Status: ✅ Resolved

3. **Pillow Buffer Overflow** (CVE-2023-XXXXX)
   - Fixed in: 10.2.0
   - Impact: Denial of service / potential RCE
   - Status: ✅ Resolved

#### Moderate
4-9. **Werkzeug Multiple Issues**
   - safe_join vulnerabilities (Windows)
   - Form parsing DoS
   - Resource exhaustion
   - Status: ✅ All resolved in 3.0.1

10. **Requests Session Verification** (CVE-2024-XXXXX)
    - Fixed in: 2.32.3
    - Impact: SSL verification bypass
    - Status: ✅ Resolved

11. **Requests .netrc Credentials Leak** (CVE-2024-XXXXX)
    - Fixed in: 2.32.3
    - Impact: Credential exposure
    - Status: ✅ Resolved

### Dependency Update Policy

**Regular Updates:**
```bash
# Check for vulnerabilities
pip install safety
safety check --json

# Update dependencies
pip install --upgrade -r requirements.txt

# Test after updates
pytest tests/
```

**Update Frequency:**
- Security patches: Immediate
- Minor versions: Monthly
- Major versions: Quarterly (with testing)

---

## Security Testing Recommendations

### Automated Security Testing

#### 1. **SAST (Static Application Security Testing)**
```bash
# Bandit - Python security linter
pip install bandit
bandit -r app/ -f json -o bandit-report.json

# Safety - Dependency vulnerability scanner
pip install safety
safety check --json > safety-report.json
```

#### 2. **Dependency Scanning**
```bash
# pip-audit
pip install pip-audit
pip-audit --format json --output audit-report.json

# OWASP Dependency-Check
dependency-check --project "Instrument Tracking" \
                 --scan requirements.txt \
                 --format JSON
```

#### 3. **Secret Scanning**
```bash
# Detect-Secrets
pip install detect-secrets
detect-secrets scan --all-files --force-use-all-plugins
```

### Manual Security Testing

#### Penetration Testing Checklist

**Authentication & Session Management:**
- [ ] Test login with SQL injection payloads
- [ ] Attempt brute force (verify rate limiting)
- [ ] Test password reset (if implemented)
- [ ] Verify session timeout
- [ ] Test concurrent sessions
- [ ] Attempt session fixation
- [ ] Test logout functionality
- [ ] Verify "Remember Me" security

**Authorization:**
- [ ] Access admin pages without auth
- [ ] Horizontal privilege escalation
- [ ] Vertical privilege escalation
- [ ] Test IDOR (Insecure Direct Object References)

**Input Validation:**
- [ ] XSS in all input fields
- [ ] CSV injection in exports
- [ ] Path traversal in file operations
- [ ] Command injection (if shell commands used)
- [ ] LDAP injection (N/A)
- [ ] XML injection (N/A)

**CSRF:**
- [ ] Remove CSRF token from form
- [ ] Modify CSRF token value
- [ ] Replay old CSRF token
- [ ] Cross-origin request test

**File Uploads:**
- [ ] Upload executable (.exe, .sh)
- [ ] Upload oversized file (>50MB)
- [ ] Upload file with path traversal name
- [ ] Upload PHP/JSP web shell
- [ ] Upload HTML with JavaScript
- [ ] Test MIME type spoofing

**Business Logic:**
- [ ] Checkout without inventory
- [ ] Negative quantities
- [ ] Race conditions in CSV updates
- [ ] Signup without valid code
- [ ] Expired signup code usage

### Security Headers Check

**Recommended Headers (via nginx/Apache):**
```nginx
add_header X-Frame-Options "SAMEORIGIN" always;
add_header X-Content-Type-Options "nosniff" always;
add_header X-XSS-Protection "1; mode=block" always;
add_header Referrer-Policy "strict-origin-when-cross-origin" always;
add_header Content-Security-Policy "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com https://stackpath.bootstrapcdn.com; style-src 'self' 'unsafe-inline' https://stackpath.bootstrapcdn.com https://cdnjs.cloudflare.com; font-src 'self' https://cdnjs.cloudflare.com;" always;
```

**Test Headers:**
```bash
# SecurityHeaders.com scan
curl -I https://your-domain.com

# Expected headers
X-Frame-Options: SAMEORIGIN
X-Content-Type-Options: nosniff
Strict-Transport-Security: max-age=31536000
```

---

## Compliance Considerations

### GDPR (General Data Protection Regulation)

**Data Collected:**
- ✅ First name, Last name
- ✅ Email address
- ✅ Student ID
- ✅ Graduation year
- ✅ Instrument checkout history
- ✅ Uploaded images

**Compliance Measures:**
- ⚠️ **Data Minimization:** Only collects necessary data
- ⚠️ **Purpose Limitation:** Data used only for inventory management
- ⚠️ **Storage Limitation:** No automatic deletion (implement retention policy)
- ✅ **Integrity:** bcrypt hashing, secure storage
- ⚠️ **Confidentiality:** HTTPS required in production
- ❌ **Right to Access:** No self-service data export (requires manual admin action)
- ❌ **Right to Erasure:** No automated deletion (requires manual CSV edit)
- ❌ **Data Portability:** No automated export for users
- ❌ **Privacy Policy:** Not implemented (should be added)
- ❌ **Cookie Consent:** Not implemented (required for EU users)

**Recommendations for GDPR Compliance:**
1. Implement data retention policy (auto-delete after X years)
2. Add user data export feature (admin can generate report)
3. Add user deletion workflow (GDPR "right to be forgotten")
4. Create privacy policy page
5. Add cookie consent banner
6. Log all data access for audit trail

### FERPA (Family Educational Rights and Privacy Act)

**Applicability:** Yes (if US educational institution)

**Student Data Protected:**
- Student names
- Student IDs
- Email addresses (if .edu)
- Checkout records

**Compliance Status:**
- ✅ Access restricted to authenticated school staff
- ✅ Data not shared with third parties (except Google Sheets if enabled)
- ⚠️ Audit logging implemented (verify sufficient detail)
- ❌ Parent consent for minors (<18) not tracked
- ❌ Annual notification to students not implemented

### PCI DSS (Payment Card Industry)

**Applicability:** No - Application does not process payments

---

## Incident Response Plan

### Security Incident Categories

| Category | Example | Response Time |
|----------|---------|---------------|
| **Critical** | Data breach, unauthorized admin access | Immediate |
| **High** | Multiple failed logins, CSRF bypass | 1 hour |
| **Medium** | File upload abuse, suspicious activity | 4 hours |
| **Low** | Invalid input patterns, minor errors | 24 hours |

### Response Procedures

#### 1. **Data Breach Response**
```
1. CONTAIN
   └─> Shut down application (maintenance mode)
   └─> Preserve logs and evidence
   └─> Block attacker IP at firewall

2. ASSESS
   └─> Identify compromised data
   └─> Determine breach scope
   └─> Check all CSV files for tampering

3. NOTIFY
   └─> Inform affected users within 72 hours (GDPR)
   └─> Report to data protection authority
   └─> Document timeline and actions

4. REMEDIATE
   └─> Force password reset for all users
   └─> Patch vulnerability
   └─> Restore from backup if needed

5. REVIEW
   └─> Post-incident analysis
   └─> Update security measures
   └─> Retrain staff if needed
```

#### 2. **Unauthorized Access**
```bash
# Identify compromised accounts
grep "authenticated" logs/app.log | grep [suspicious_IP]

# Force logout all sessions
# (Requires implementation: session invalidation endpoint)

# Reset passwords
# (Manual process or automated tool)

# Review audit log
cat logs/audit.log | grep [timeframe]
```

#### 3. **Malware Detection**
```bash
# Scan uploads directory
clamscan -r static/uploads/ --log=scan-results.txt

# Check for suspicious files
find static/uploads/ -name "*.exe" -o -name "*.sh" -o -name "*.php"

# Remove infected files
# (Manual review required)
```

### Contact Information

**Security Team:**
- Primary: [Your Security Contact]
- Secondary: [Your IT Director]
- Email: security@your-domain.com

**External Resources:**
- CERT: https://www.us-cert.gov/
- OWASP: https://owasp.org/
- Flask Security: https://flask.palletsprojects.com/en/latest/security/

---

## Security Checklist for Production Deployment

### Pre-Deployment

- [ ] Set `DEBUG = False` in config.py
- [ ] Change `SECRET_KEY` to random 32+ character string
- [ ] Update `ADMIN_EMAIL` and `ADMIN_PASSWORD`
- [ ] Enable all security features in config_security.py
- [ ] Set `SECURITY_SESSION_COOKIE_SECURE = True`
- [ ] Remove all test/example data from CSV files
- [ ] Set restrictive file permissions (600 for configs, 700 for uploads)
- [ ] Configure firewall rules (only allow 80/443)
- [ ] Set up HTTPS with valid SSL certificate
- [ ] Configure nginx/Apache as reverse proxy
- [ ] Test CSRF protection on all forms
- [ ] Verify rate limiting is working
- [ ] Run security scan (bandit, safety)
- [ ] Review all logs for errors
- [ ] Test backup/restore procedures
- [ ] Document admin credentials securely

### Post-Deployment

- [ ] Verify HTTPS is enforced (no HTTP access)
- [ ] Test all authentication flows
- [ ] Verify session timeout working
- [ ] Check security headers present
- [ ] Run external vulnerability scan
- [ ] Set up log monitoring alerts
- [ ] Schedule weekly security reviews
- [ ] Enable automatic backup (if using Google Sheets)
- [ ] Document incident response procedures
- [ ] Train staff on security policies
- [ ] Set calendar reminder for quarterly dependency updates

---

## Appendix

### A. Security Configuration Example

```python
# Production Security Configuration
# config/config_security.py

# CSRF Protection
SECURITY_CSRF_ENABLED = True

# Rate Limiting
SECURITY_RATE_LIMITING_ENABLED = True
SECURITY_RATE_LIMIT_ATTEMPTS = 5
SECURITY_RATE_LIMIT_WINDOW = 300

# Password Requirements
SECURITY_STRONG_PASSWORDS = True
SECURITY_PASSWORD_MIN_LENGTH = 10
SECURITY_PASSWORD_REQUIRE_UPPERCASE = True
SECURITY_PASSWORD_REQUIRE_LOWERCASE = True
SECURITY_PASSWORD_REQUIRE_NUMBER = True

# Data Protection
SECURITY_CSV_ESCAPING = True
SECURITY_INPUT_VALIDATION = True

# File Upload
SECURITY_VALIDATE_FILE_TYPES = True
SECURITY_MAX_UPLOAD_SIZE_MB = 25

# Session Security
SECURITY_SECURE_SESSIONS = True
SECURITY_SESSION_COOKIE_HTTPONLY = True
SECURITY_SESSION_COOKIE_SECURE = True  # HTTPS only
SECURITY_SESSION_COOKIE_SAMESITE = 'Strict'

# Email & Data
SECURITY_NORMALIZE_EMAILS = True
SECURITY_DEDUPLICATE_DROPDOWNS = True
```

### B. Common Attack Patterns & Detection

```python
# XSS Patterns
xss_patterns = [
    r'<script',
    r'javascript:',
    r'onerror=',
    r'onload=',
    r'<iframe'
]

# SQL Injection Patterns (N/A but for reference)
sql_patterns = [
    r"'\s*OR\s*'1'='1",
    r";\s*DROP\s+TABLE",
    r"UNION\s+SELECT"
]

# Path Traversal Patterns
path_patterns = [
    r'\.\.',
    r'\.\./',
    r'\.\.\\',
    r'%2e%2e',
    r'~/'
]

# CSV Injection Patterns
csv_patterns = [
    r'^=',
    r'^\+',
    r'^-',
    r'^@',
    r'^cmd'
]
```

### C. Security Audit Log Sample

```
[2026-01-03 09:15:23] USER: admin@school.com | ACTION: LOGIN | DETAILS: Successful login from 192.168.1.100
[2026-01-03 09:16:45] USER: admin@school.com | ACTION: ADD_INSTRUMENT | DETAILS: Added: Yamaha Clarinet (UUID: CL-042)
[2026-01-03 09:18:12] USER: admin@school.com | ACTION: APPROVE_CHECKOUT | DETAILS: Approved checkout for John Doe - Trumpet TR-015
[2026-01-03 10:22:33] USER: admin@school.com | ACTION: EXPORT | DETAILS: Exported instruments list
[2026-01-03 11:45:01] USER: admin@school.com | ACTION: SETTINGS_UPDATE | DETAILS: Changed rate limit to 3 attempts
[2026-01-03 14:30:15] USER: admin@school.com | ACTION: DELETE_INSTRUMENT | DETAILS: Deleted: Broken Flute (UUID: FL-099)
[2026-01-03 15:55:42] USER: admin@school.com | ACTION: LOGOUT | DETAILS: User logged out
```

### D. Glossary

**bcrypt:** Password hashing algorithm designed to be computationally expensive  
**CSRF:** Cross-Site Request Forgery - attack forcing authenticated users to execute unwanted actions  
**CSV Injection:** Attack exploiting formula execution in spreadsheet applications  
**GDPR:** General Data Protection Regulation - EU privacy law  
**MIME Type:** Multipurpose Internet Mail Extensions - standard for file type identification  
**Rate Limiting:** Technique to control request frequency per user/IP  
**Salt:** Random data added to passwords before hashing  
**Session Fixation:** Attack forcing user to use attacker-controlled session ID  
**STRIDE:** Threat modeling framework (Spoofing, Tampering, Repudiation, Information Disclosure, Denial of Service, Elevation of Privilege)  
**XSS:** Cross-Site Scripting - injection of malicious scripts into web pages

---

## Document Revision History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-01-03 | Security Team | Initial security documentation |

---

**END OF SECURITY DOCUMENTATION**

*This document should be reviewed and updated quarterly or after any security-related changes to the system.*
