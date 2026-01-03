# Security Architecture Diagram

## System Security Overview

```mermaid
graph TB
    subgraph "External Users"
        Student[Student User]
        Admin[Admin User]
        Malicious[Potential Threat Actor]
    end

    subgraph "Authentication Layer"
        Login[Login Endpoint<br/>/login]
        Signup[Signup Endpoint<br/>/signup]
        Session[Flask Session<br/>Cookie-based]
        Auth[Auth Decorator<br/>@login_required]
        AdminAuth[Admin Check<br/>@admin_required]
    end

    subgraph "Application Layer - Flask"
        Routes[Route Handlers]
        CSRF[CSRF Protection<br/>Flask-WTF]
        InputVal[Input Validation]
        FileUpload[File Upload Handler<br/>Werkzeug secure_filename]
    end

    subgraph "Business Logic"
        CheckoutLogic[Checkout/Check-in Logic]
        StorageMgr[Storage Manager<br/>Image Processing]
        UserMgmt[User Management]
        InstrumentMgmt[Instrument Management]
    end

    subgraph "Data Storage"
        LocalCSV[(Local CSV Files<br/>users.csv<br/>instruments.csv<br/>checkout_history.csv)]
        LocalImages[(Local Compressed Images<br/>uploads/compressed/)]
        ConfigFiles[(Config Files<br/>config.py<br/>Sensitive Keys)]
    end

    subgraph "External Services - Google Cloud"
        GoogleSheets[(Google Sheets API<br/>Checkout Requests<br/>Instrument Data)]
        GoogleDrive[(Google Drive API<br/>Full-Res Images<br/>15GB Limit)]
        Gmail[(Gmail API<br/>Email Notifications)]
        ServiceAccount[Service Account<br/>JSON Key File]
    end

    subgraph "Security Controls"
        Gitignore[.gitignore<br/>Excludes config.py<br/>Service Account Keys]
        PasswordHash[Password Hashing<br/>werkzeug.security]
        PathTraversal[Path Traversal Prevention<br/>secure_filename]
        RateLimit[Session Timeout<br/>Idle User Logout]
    end

    %% User Flows
    Student -->|Login Attempt| Login
    Admin -->|Admin Login| Login
    Malicious -->|Attack Vectors| Login
    Malicious -.->|Unauthorized Access Attempt| Routes
    Malicious -.->|Path Traversal Attempt| FileUpload
    Malicious -.->|CSRF Attack Attempt| CSRF

    %% Authentication Flow
    Login --> Session
    Signup --> PasswordHash
    PasswordHash --> LocalCSV
    Session --> Auth
    Auth --> AdminAuth

    %% Protected Routes
    Auth --> Routes
    AdminAuth --> Routes
    Routes --> CSRF
    CSRF --> InputVal
    InputVal --> FileUpload

    %% Business Logic
    FileUpload --> CheckoutLogic
    Routes --> CheckoutLogic
    Routes --> UserMgmt
    Routes --> InstrumentMgmt
    CheckoutLogic --> StorageMgr

    %% Data Persistence
    CheckoutLogic --> LocalCSV
    UserMgmt --> LocalCSV
    InstrumentMgmt --> LocalCSV
    StorageMgr --> LocalImages

    %% External Integrations
    CheckoutLogic --> GoogleSheets
    CheckoutLogic --> Gmail
    StorageMgr --> GoogleDrive
    GoogleSheets -.->|Uses| ServiceAccount
    GoogleDrive -.->|Uses| ServiceAccount
    Gmail -.->|Uses| ServiceAccount
    ServiceAccount -.->|Protected by| Gitignore
    ConfigFiles -.->|Protected by| Gitignore

    %% Security Controls Applied
    PathTraversal --> FileUpload
    RateLimit --> Session

    style Malicious fill:#ff6b6b,stroke:#c92a2a
    style Auth fill:#51cf66,stroke:#2f9e44
    style AdminAuth fill:#51cf66,stroke:#2f9e44
    style CSRF fill:#51cf66,stroke:#2f9e44
    style PasswordHash fill:#51cf66,stroke:#2f9e44
    style PathTraversal fill:#51cf66,stroke:#2f9e44
    style Gitignore fill:#51cf66,stroke:#2f9e44
    style ServiceAccount fill:#ffd43b,stroke:#fab005
    style ConfigFiles fill:#ffd43b,stroke:#fab005
```

## Security Threat Model

### 🔴 Critical Security Concerns

| Threat | Current Protection | Risk Level | Recommendation |
|--------|-------------------|------------|----------------|
| **Service Account Key Exposure** | .gitignore only | **HIGH** | Rotate keys regularly, use Secret Manager |
| **CSV File Tampering** | File system permissions | **MEDIUM** | Add integrity checks, move to database |
| **Session Hijacking** | Flask session cookies | **MEDIUM** | Implement HTTPS, secure cookie flags |
| **Brute Force Attacks** | None | **HIGH** | Add rate limiting, account lockout |
| **Path Traversal** | secure_filename() | **LOW** | Maintained, add additional validation |
| **CSRF Attacks** | Flask-WTF (if enabled) | **LOW-MEDIUM** | Verify CSRF tokens on all forms |

### 🟡 Authentication Flow Security

```
[User Login Request]
       ↓
[Password Validation] ← Werkzeug password hash (pbkdf2:sha256)
       ↓
[Session Creation] ← Flask secure session (signed cookie)
       ↓
[@login_required decorator] ← Checks session['user_id']
       ↓
[@admin_required decorator] ← Checks user role == 'admin'
       ↓
[Protected Route Access]
```

### 🟢 Data Flow Security

```
[Google Form Submission]
       ↓
[Google Sheets API] ← Service Account Auth (OAuth 2.0)
       ↓
[Flask App Reads Data]
       ↓
[Image URLs Extracted]
       ↓
[Google Drive Download] ← Service Account + File ID validation
       ↓
[Image Compression] ← Pillow (memory-safe processing)
       ↓
[Local Storage] ← secure_filename() + restricted directory
```

## Security Boundaries

### Trust Boundaries

1. **External → Flask App**
   - Users must authenticate
   - CSRF tokens required (if implemented)
   - Input validation on all forms

2. **Flask App → Google Services**
   - Service Account authentication (OAuth 2.0)
   - API quotas and rate limits enforced by Google
   - Scopes limited to specific APIs

3. **Flask App → File System**
   - Restricted upload directory
   - secure_filename() prevents path traversal
   - No arbitrary file execution

## Attack Vectors & Mitigations

### 1. Unauthorized Access
**Attack:** Accessing admin routes without authentication
- ✅ **Mitigation:** `@login_required` and `@admin_required` decorators
- ⚠️ **Gap:** No session timeout mechanism
- 🔧 **Fix:** Implement `PERMANENT_SESSION_LIFETIME` in Flask config

### 2. Password Compromise
**Attack:** Weak password or credential stuffing
- ✅ **Mitigation:** Werkzeug password hashing (pbkdf2:sha256)
- ⚠️ **Gap:** No password complexity requirements
- ⚠️ **Gap:** No brute-force protection
- 🔧 **Fix:** Add Flask-Limiter for rate limiting

### 3. Google Service Account Key Theft
**Attack:** Exposed key in repository or server compromise
- ✅ **Mitigation:** .gitignore excludes service account JSON
- ⚠️ **Gap:** Key stored in plain text on server
- 🔧 **Fix:** Use Google Secret Manager or encrypted vault

### 4. Image Upload Exploits
**Attack:** Upload malicious files disguised as images
- ✅ **Mitigation:** Files uploaded to Google Drive (not local)
- ✅ **Mitigation:** Pillow validates image format during compression
- ✅ **Mitigation:** secure_filename() sanitizes filenames
- ⚠️ **Gap:** No file size limits enforced by app
- 🔧 **Fix:** Add MAX_CONTENT_LENGTH to Flask config

### 5. CSV Injection
**Attack:** Inject formulas into CSV fields
- ⚠️ **Gap:** No sanitization of user input in CSV writes
- 🔧 **Fix:** Escape special characters (=, +, -, @) in CSV data

### 6. Drive File Enumeration
**Attack:** Brute-force file IDs to access unauthorized images
- ✅ **Mitigation:** Drive API requires service account authentication
- ✅ **Mitigation:** File IDs are 33-character random strings (high entropy)
- ⚠️ **Gap:** No additional authorization check on file access
- 🔧 **Fix:** Verify file ownership before serving

### 7. Session Fixation
**Attack:** Force user into attacker's session
- ⚠️ **Gap:** No session regeneration after login
- 🔧 **Fix:** Call `session.regenerate()` after authentication

## Secure Configuration Checklist

### Environment Variables (Currently in config.py - SENSITIVE!)

```python
# 🔴 CRITICAL: These should be environment variables, not hardcoded
SECRET_KEY = "..."  # Flask session signing key
GMAIL_USER = "..."  # Email credentials
GMAIL_APP_PASSWORD = "..."  # Email credentials
SERVICE_ACCOUNT_FILE = "..."  # Path to Google credentials

# ✅ Recommended: Use environment variables
import os
SECRET_KEY = os.environ.get('FLASK_SECRET_KEY')
GMAIL_USER = os.environ.get('GMAIL_USER')
GMAIL_APP_PASSWORD = os.environ.get('GMAIL_APP_PASSWORD')
SERVICE_ACCOUNT_FILE = os.environ.get('GOOGLE_SERVICE_ACCOUNT_FILE')
```

### Flask Security Headers (MISSING)

```python
# Add to app.py
from flask import Flask
from flask_talisman import Talisman  # pip install flask-talisman

app = Flask(__name__)
Talisman(app, 
    force_https=True,  # Redirect HTTP → HTTPS
    strict_transport_security=True,
    content_security_policy={
        'default-src': "'self'",
        'img-src': ['*', 'data:'],  # Allow external images (Google Drive)
        'script-src': "'self'",
    }
)
```

## Security Recommendations Priority

### Immediate (0-1 weeks)
1. ✅ **Add HTTPS** - Use Let's Encrypt for SSL certificate
2. ✅ **Rate Limiting** - Install Flask-Limiter for login attempts
3. ✅ **Session Timeout** - Set `PERMANENT_SESSION_LIFETIME = timedelta(hours=2)`
4. ✅ **CSRF Protection** - Verify Flask-WTF is properly configured

### Short-term (1-4 weeks)
5. ✅ **Move Secrets to Environment Variables** - Remove from config.py
6. ✅ **Add Security Headers** - Install Flask-Talisman
7. ✅ **Password Policy** - Minimum 8 chars, complexity requirements
8. ✅ **Audit Logging** - Log all admin actions to separate audit.log

### Medium-term (1-3 months)
9. ✅ **Database Migration** - Move from CSV to SQLite/PostgreSQL
10. ✅ **Two-Factor Authentication** - Add TOTP for admin accounts
11. ✅ **API Key Rotation** - Automate Google service account key rotation
12. ✅ **Penetration Testing** - Hire security firm or use OWASP ZAP

## Compliance Considerations

### FERPA (Student Data Protection)
- ✅ Student data stored locally (not third-party databases)
- ⚠️ No encryption at rest
- ⚠️ No audit trail for data access
- 🔧 **Required:** Encrypt CSV files, log all data access

### GDPR (If Applicable)
- ⚠️ No data retention policy
- ⚠️ No "right to be forgotten" mechanism
- 🔧 **Required:** Add data deletion functionality, retention limits

## Incident Response Plan

### If Service Account Key is Compromised:
1. **Immediately revoke** the key in Google Cloud Console
2. Generate new service account key
3. Update `SERVICE_ACCOUNT_FILE` path in config.py
4. Restart Flask application
5. Review Drive audit logs for unauthorized access
6. Notify affected users if data breach occurred

### If Admin Account is Compromised:
1. Force password reset for compromised account
2. Review `checkout_history.csv` for unauthorized modifications
3. Check `logs/app.log` for suspicious activity
4. Regenerate all Flask session keys (forces logout)
5. Notify other admins

## Security Monitoring

### Logs to Monitor:
- `logs/app.log` - Application errors and warnings
- `logs/email.log` - Email sending attempts
- Failed login attempts (not currently logged - **ADD THIS**)
- Admin actions (not currently logged - **ADD THIS**)

### Metrics to Track:
- Login failure rate (spike = brute force attack)
- File upload frequency (spike = resource exhaustion)
- Google API quota usage (indicates abuse)
- Storage growth rate (data exfiltration indicator)

---

## Summary

**Current Security Posture: MODERATE RISK**

✅ **Strengths:**
- Authentication and authorization implemented
- Google service account (better than user OAuth)
- Path traversal protection
- Password hashing
- .gitignore protects secrets from git

⚠️ **Critical Gaps:**
- No HTTPS enforcement
- No rate limiting (brute-force vulnerable)
- Secrets hardcoded in config.py
- No session timeout
- No audit logging
- CSV storage (no integrity checks)

**Recommendation:** Prioritize HTTPS, rate limiting, and environment variable migration before production deployment.
