# Instrument Asset Tracking System - Complete Documentation

## Table of Contents
1. [Overview](#overview)
2. [Features](#features)
3. [Security Configuration](#security-configuration)
4. [Setup Guide](#setup-guide)
5. [Configuration Reference](#configuration-reference)
6. [Usage Guide](#usage-guide)
7. [Troubleshooting](#troubleshooting)
8. [API & Integration](#api--integration)
9. [Production Deployment](#production-deployment)

---

## Overview

A comprehensive Flask-based web application for managing instrument inventory, checkouts, and student requests at a music school. Built with security, flexibility, and ease-of-use in mind.

### System Requirements
- Python 3.11+
- Modern web browser (Chrome, Firefox, Safari, Edge)
- Internet connection (for Google Sheets API and email)
- Minimum 100MB disk space

---

## Features

### Core Functionality
- **User Authentication** - Hardcoded first admin with dynamic signup code generation
- **Instrument Inventory Management** - Add, edit, delete, search, and filter instruments
- **Image Upload Support** - Multiple images per instrument
- **Auto-save Notes** - Instrument notes automatically saved
- **Public Pages** - Optional landing page, catalog, and features pages (toggleable)
- **Security Hardening** - Built-in protection against XSS, CSV injection, brute force attacks (see Security Features below)

### Google Integration
- **Google Sheets Backup & Restore** - Real-time or scheduled backups with manual override
- **Google Form Checkout Requests** - Students submit checkout requests via Google Form
- **Field Mapping** - Automatic mapping of form responses to instrument data

### Email Notifications
- **Admin Notifications** - All admins notified when new checkout requests arrive
- **Student Notifications** - Students receive approval/denial emails with reasons
- **SMTP Integration** - Gmail or custom SMTP server support

### Checkout Management
- **Approval Workflow** - Admins can approve or deny checkout requests
- **Override Protection** - Warns admins if instrument already checked out, requires confirmation
- **Checkout History** - Complete audit trail of all checkouts, denials, and actions
- **History Viewer** - View full checkout history for any instrument

### Security Features (Toggleable)
- **Rate Limiting** - Prevents brute force login attempts (5 attempts per 5 minutes)
- **Strong Passwords** - Enforces 8+ characters with uppercase, lowercase, and numbers
- **CSV Injection Protection** - Escapes special characters in data exports
- **XSS Protection** - Sanitizes user input in templates
- **Input Validation** - Validates UUIDs, names, and field lengths
- **File Upload Security** - MIME type checking and size limits (50MB default)
- **Secure Sessions** - HttpOnly, Secure, and SameSite cookie flags
- **Email Normalization** - Case-insensitive email handling
- **Dropdown Deduplication** - Case-insensitive dropdown values

> **Note:** All security features can be individually toggled in `config.py`. See [Security Configuration](#security-configuration) below.

### Image Storage & Compression
- **Storage Manager Service** - Handles Google Drive downloads and local thumbnail caching
- **Hybrid Approach** - Downloads images on-demand from Drive, compresses and caches locally
- **HEIC Support** - Automatically handles iPhone image format (HEIC/HEIF)
- **Smart Caching** - Thumbnails cached locally after first download
- **Form Integration** - Displays Google Form upload thumbnails in checkout requests and history

### Logging & Debugging
- **Comprehensive Logging** - Detailed logs with file names, line numbers, and timestamps
- **Separate Log Files** - `app.log` (everything), `email.log` (email-specific), `errors.log` (errors only)
- **Rotating Logs** - Automatic log rotation to prevent disk space issues

---

## Security Configuration

All security features added during the January 2026 security hardening can be toggled individually in `config.py`. Each feature includes an explanation of its purpose and risks of disabling.

### 🔐 Security Settings Reference

#### 1. Rate Limiting
**Prevents brute force login attacks**

```python
SECURITY_RATE_LIMITING_ENABLED = True  # Set to False to disable (NOT RECOMMENDED)
SECURITY_RATE_LIMIT_ATTEMPTS = 5      # Max login attempts before blocking
SECURITY_RATE_LIMIT_WINDOW = 300      # Time window in seconds (5 minutes)
```

- **When Enabled:** Users are limited to 5 login attempts per 5 minutes
- **When Disabled:** No protection against brute force password attacks
- **Recommended:** Keep ENABLED in production

#### 2. Strong Password Requirements
**Enforces complex passwords to prevent easy guessing**

```python
SECURITY_STRONG_PASSWORDS = True              # Set to False for legacy 6-char minimum
SECURITY_PASSWORD_MIN_LENGTH = 8              # Minimum password length
SECURITY_PASSWORD_REQUIRE_UPPERCASE = True    # Require at least one uppercase letter
SECURITY_PASSWORD_REQUIRE_LOWERCASE = True    # Require at least one lowercase letter
SECURITY_PASSWORD_REQUIRE_NUMBER = True       # Require at least one number
```

- **When Enabled:** Passwords must be 8+ characters with uppercase, lowercase, and numbers (e.g., "MyPassword123")
- **When Disabled:** Only 6-character minimum required (e.g., "abc123")
- **Recommended:** Keep ENABLED for production

#### 3. CSV Injection Protection
**Prevents formula injection attacks in CSV exports**

```python
SECURITY_CSV_ESCAPING = True  # Set to False to disable (NOT RECOMMENDED)
```

- **When Enabled:** Special characters like `=`, `+`, `-`, `@` are escaped in CSV files
- **When Disabled:** Malicious formulas (e.g., `=cmd|'/C calc'!A1`) can execute when CSV opened in Excel
- **Recommended:** Keep ENABLED always

#### 4. Input Validation
**Validates and sanitizes user input**

```python
SECURITY_INPUT_VALIDATION = True                          # Set to False to disable
SECURITY_UUID_PATTERN = r'^[a-zA-Z0-9\-]{3,50}$'         # UUID validation regex
SECURITY_NAME_PATTERN = r'^[a-zA-Z\s\'\-]{1,50}$'        # Name validation regex
SECURITY_NOTES_MAX_LENGTH = 500                           # Max notes field length
```

- **When Enabled:** 
  - UUIDs: 3-50 alphanumeric characters and hyphens only
  - Names: Letters, spaces, apostrophes, hyphens only (1-50 chars)
  - Notes: Limited to 500 characters
- **When Disabled:** Any input accepted (may cause CSV corruption or security issues)
- **Recommended:** Keep ENABLED

#### 5. File Upload Security
**Validates file types and prevents malicious uploads**

```python
SECURITY_VALIDATE_FILE_TYPES = True   # Set to False to disable MIME checking
SECURITY_MAX_UPLOAD_SIZE_MB = 50      # Maximum upload size in megabytes
```

- **When Enabled:** Only actual image files (MIME type checked) up to 50MB accepted
- **When Disabled:** Any file type with valid extension accepted (security risk)
- **Recommended:** Keep ENABLED

#### 6. Session Security
**Protects session cookies from theft and hijacking**

```python
SECURITY_SECURE_SESSIONS = True                   # Master toggle for session security
SECURITY_SESSION_COOKIE_HTTPONLY = True          # Prevent JavaScript access to cookies
SECURITY_SESSION_COOKIE_SECURE = True            # HTTPS only (set False if no HTTPS)
SECURITY_SESSION_COOKIE_SAMESITE = 'Lax'         # CSRF protection: 'Lax', 'Strict', or 'None'
```

- **When Enabled:**
  - HttpOnly: Prevents XSS attacks from stealing session cookies
  - Secure: Cookies only sent over HTTPS (set to False for development/HTTP)
  - SameSite: Prevents CSRF attacks
- **When Disabled:** Session cookies vulnerable to theft and CSRF attacks
- **Recommended:** Keep ENABLED, set SECURE to False only if not using HTTPS

#### 7. Email & Dropdown Normalization
**Prevents duplicates and case sensitivity issues**

```python
SECURITY_NORMALIZE_EMAILS = True           # Convert emails to lowercase
SECURITY_DEDUPLICATE_DROPDOWNS = True      # Case-insensitive dropdown values
```

- **When Enabled:**
  - Emails: `User@Example.COM` and `user@example.com` are treated as same account
  - Dropdowns: "Violin", "violin", and "VIOLIN" appear as single entry
- **When Disabled:** 
  - Same person can create multiple accounts with different case emails
  - Dropdown lists have duplicate-looking entries (Violin vs violin)
- **Recommended:** Keep ENABLED

### ⚙️ Security Configuration Examples

#### Production (Recommended)
```python
# Maximum security for production environment
SECURITY_RATE_LIMITING_ENABLED = True
SECURITY_STRONG_PASSWORDS = True
SECURITY_CSV_ESCAPING = True
SECURITY_INPUT_VALIDATION = True
SECURITY_VALIDATE_FILE_TYPES = True
SECURITY_SECURE_SESSIONS = True
SECURITY_SESSION_COOKIE_SECURE = True  # If using HTTPS
SECURITY_NORMALIZE_EMAILS = True
SECURITY_DEDUPLICATE_DROPDOWNS = True
```

#### Development (Testing)
```python
# Relaxed settings for development/testing
SECURITY_RATE_LIMITING_ENABLED = False  # Easier testing
SECURITY_STRONG_PASSWORDS = False       # Use simple passwords
SECURITY_CSV_ESCAPING = True           # Keep this enabled
SECURITY_INPUT_VALIDATION = True        # Keep this enabled
SECURITY_VALIDATE_FILE_TYPES = True     # Keep this enabled
SECURITY_SECURE_SESSIONS = True
SECURITY_SESSION_COOKIE_SECURE = False  # No HTTPS in dev
SECURITY_NORMALIZE_EMAILS = True
SECURITY_DEDUPLICATE_DROPDOWNS = True
```

#### Legacy Mode (Not Recommended)
```python
# Mimics pre-security-hardening behavior
SECURITY_RATE_LIMITING_ENABLED = False
SECURITY_STRONG_PASSWORDS = False
SECURITY_CSV_ESCAPING = False
SECURITY_INPUT_VALIDATION = False
SECURITY_VALIDATE_FILE_TYPES = False
SECURITY_SECURE_SESSIONS = False
SECURITY_NORMALIZE_EMAILS = False
SECURITY_DEDUPLICATE_DROPDOWNS = False
```

### 🚨 Security Warnings

**Disabling these features exposes your application to:**
- **Brute Force Attacks** - Without rate limiting
- **Weak Passwords** - Without password requirements
- **CSV Injection** - Without CSV escaping
- **XSS Attacks** - Without input validation
- **Malicious Uploads** - Without file validation
- **Session Hijacking** - Without secure sessions
- **Data Inconsistency** - Without normalization

**For production environments, it is STRONGLY RECOMMENDED to keep all security features ENABLED.**

---

## Setup Guide

### 1. Clone/Download the Repository

```bash
cd /path/to/Instrument-Asset-Tracking
```

### 2. Create a Virtual Environment

```bash
python3.11 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure the Application

Copy the example configuration folder:

```bash
cp -r config_example config
```

Edit `config/config.py` and set the following core settings:

**Required Settings:**
- `SECRET_KEY` - Generate a secure random string:
  ```bash
  python -c "import secrets; print(secrets.token_hex(32))"
  ```
- `ADMIN_EMAIL` - First admin email (hardcoded in config)
- `ADMIN_PASSWORD` - First admin password (hardcoded in config)
- `APP_NAME` - Your school/organization name

**Optional Settings:**
- `SIGNUP_CODE_EXPIRATION_MINUTES` - How long signup codes are valid (default: 60)
- `DEBUG` - Set to `False` for production (currently `True` for development)

### 5. Configure Google Sheets Integration (Optional)

If you want automatic backup and Google Form checkout requests:

1. **Service Account Setup:**
   - Place your service account JSON at: `google_ServiceAccount/your-service-account.json`
   - Share your Google Sheet with the service account email (Editor access)

2. **Update `config.py`:**
   ```python
   GOOGLE_SHEETS_ENABLED = True
   GOOGLE_SHEETS_CREDENTIALS_FILE = '/full/path/to/google_ServiceAccount/your-service-account.json'
   GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID = 'your-spreadsheet-id'
   GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME = 'data'  # Tab name for instrument backup
   ```

3. **Choose Backup Mode:**
   ```python
   GOOGLE_SHEETS_BACKUP_MODE = 'on_edit'  # Options: 'on_edit', 'timer', 'manual'
   GOOGLE_SHEETS_BACKUP_INTERVAL = 300    # For 'timer' mode (seconds)
   ```

**Backup Modes:**
- `'on_edit'` - Automatically syncs after every add/edit/delete
- `'timer'` - Automatically syncs every X seconds
- `'manual'` - No automatic syncing, use backup/restore buttons only

**Note:** Manual backup/restore buttons are always available when enabled.

### 6. Configure Google Form Checkout Integration (Optional)

If students submit checkout requests via Google Form:

1. **Create Google Form** with these fields:
   - Timestamp (automatic)
   - Instrument UUID (Barcode) - text field
   - Full Name - text field
   - Email Address - text field
   - Student ID Number - text field
   - Student Year of Graduation (Full Year) - text field
   - Checkout Term - dropdown (School Year, Summer, Both)
   - Condition Images - file upload (optional)

2. **Link Form to Sheet:**
   - Connect form responses to a sheet tab (e.g., "Form Responses")
   - Share sheet with service account email

3. **Update `config.py`:**
   ```python
   GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID = GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID  # Or different sheet
   GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME = 'Form Responses'
   CHECKOUT_REQUESTS_CSV_FILENAME = 'checkout_requests.csv'
   ```

### 6b. Configure Checkout Request Auto-Refresh (NEW!)

To make checkout requests load instantly without waiting for Google Sheets:

```python
# In config/config_integrations.py:

# Enable background refresh of checkout requests
CHECKOUT_REQUESTS_AUTO_REFRESH_ENABLED = True

# How often to pull fresh requests (in seconds)
# Lower = faster updates but more API calls
# 30 = every 30 seconds (recommended)
# 60 = every minute
# 300 = every 5 minutes
CHECKOUT_REQUESTS_REFRESH_INTERVAL = 30
```

**How It Works:**
- When the app starts, a background timer begins pulling fresh checkout requests from Google Forms
- Requests are cached locally, so when admins visit the Checkout Requests page, data is instant
- Cache automatically refreshes on the configured interval
- Admin actions (approve/deny) invalidate the cache to show latest data

**Benefits:**
- No waiting for Google Sheets API calls
- Instant page loads
- Real-time sync in background
- Reduces API quota usage (batched calls instead of per-page-visit)

**Recommended Settings:**
- **Active checkout workflow:** 30 seconds (updates every 30 seconds)
- **Minimal activity:** 60-300 seconds (updates less frequently, saves API quota)
- **Disable:** Set `CHECKOUT_REQUESTS_AUTO_REFRESH_ENABLED = False`

### 7. Configure Email Notifications (Optional)

Enable email notifications for checkout requests:

1. **Gmail Setup (Recommended):**
   - Use a dedicated Gmail account for sending notifications
   - Enable 2-Step Verification
   - Generate App Password:
     1. Go to Google Account → Security → 2-Step Verification
     2. Scroll to "App passwords"
     3. Generate new password for "Mail" / "Other device"
     4. Copy the 16-character password

2. **Alternative: Less Secure Apps**
   - If App Passwords unavailable, enable "Less secure app access"
   - Go to https://myaccount.google.com/lesssecureapps
   - Toggle ON

3. **Update `config.py`:**
   ```python
   EMAIL_ENABLED = True
   EMAIL_HOST = 'smtp.gmail.com'
   EMAIL_PORT = 587
   EMAIL_ADDRESS = 'your-email@gmail.com'
   EMAIL_PASSWORD = 'your-app-password'  # 16-char app password
   ```

**Note:** School/organizational Gmail accounts may have SMTP blocked by IT. Contact your IT department if authentication fails.

### 8. Run the Application

```bash
python app.py
```

Visit: `http://127.0.0.1:5000`

### 9. First Login

1. **Login as Admin:**
   - Use `ADMIN_EMAIL` and `ADMIN_PASSWORD` from config.py
   
2. **Generate Signup Codes:**
   - Click user dropdown (👤) in top-right
   - Click "Generate Sign-Up Code"
   - Share the 6-character code with new users (valid for 60 minutes)

3. **Add Instruments:**
   - Navigate to "Add Instrument"
   - Upload images and fill in details
   
4. **Test Backup (if enabled):**
   - Click "Backup to Sheets" button
   - Verify data appears in Google Sheet

---

## Configuration Reference

The application uses a modular configuration folder system. All configuration files are located in the `config/` folder (ignored by git). A template with recommended settings is provided in `config_example/` (safe to commit).

### Configuration Structure

**config/** (Your actual configuration - DO NOT COMMIT)
- `config.py` - Main config (SECRET_KEY, admin credentials, app name)
- `config_server.py` - Server settings (file paths, upload settings)
- `config_security.py` - Security features (all toggles)
- `config_integrations.py` - Google Sheets & Email settings
- `config_landing_page.py` - Landing page customization

**config_example/** (Template configuration - SAFE TO COMMIT)
- Contains the same structure with example/recommended values
- Copy this folder to get started: `cp -r config_example config`

### Core Settings (config/config.py)

| Setting | Description | Default | Required |
|---------|-------------|---------|----------|
| `SECRET_KEY` | Flask session encryption key | None | Yes |
| `ADMIN_EMAIL` | First admin account email | None | Yes |
| `ADMIN_PASSWORD` | First admin account password | None | Yes |
| `APP_NAME` | Organization name | "Music School" | Yes |
| `DEBUG` | Flask debug mode | True | No |

### Server Settings (config/config_server.py)

| Setting | Description | Default |
|---------|-------------|---------|
| `UPLOAD_FOLDER_NAME` | Image upload directory | `static/uploads` |
| `ALLOWED_EXTENSIONS` | Allowed file extensions | `{'png', 'jpg', 'jpeg', 'gif', 'heic'}` |
| `USERS_CSV_FILENAME` | Users data file | `users.csv` |
| `INSTRUMENTS_CSV_FILENAME` | Instruments data file | `instruments.csv` |
| `CHECKOUT_HISTORY_FILENAME` | History data file | `checkout_history.csv` |
| `CHECKOUT_REQUESTS_CSV_FILENAME` | Requests data file | `checkout_requests.csv` |
| `SIGNUP_CODE_EXPIRATION_MINUTES` | Signup code validity | 60 minutes |

### Security Settings (config/config_security.py)

See [Security Configuration](#security-configuration) section above for detailed explanations of all security settings.

**Quick Reference:**
- `SECURITY_RATE_LIMITING_ENABLED` - Brute force protection (default: True)
- `SECURITY_STRONG_PASSWORDS` - Password complexity rules (default: True)
- `SECURITY_CSV_ESCAPING` - CSV injection protection (default: True)
- `SECURITY_INPUT_VALIDATION` - Input sanitization (default: True)
- `SECURITY_VALIDATE_FILE_TYPES` - File upload security (default: True)
- `SECURITY_SECURE_SESSIONS` - Session cookie protection (default: True)
- `SECURITY_NORMALIZE_EMAILS` - Case-insensitive emails (default: True)
- `SECURITY_MAX_UPLOAD_SIZE_MB` - Max file size (default: 50 MB)

### Integration Settings (config/config_integrations.py)

**Google Sheets:**

| Setting | Description | Required When |
|---------|-------------|---------------|
| `GOOGLE_SHEETS_ENABLED` | Master toggle | - |
| `GOOGLE_SHEETS_CREDENTIALS_FILE` | Service account JSON path | Sheets enabled |
| `GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID` | Spreadsheet ID | Sheets enabled |
| `GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME` | Tab name | Sheets enabled |
| `GOOGLE_SHEETS_BACKUP_MODE` | `'on_edit'`, `'timer'`, `'manual'` | Sheets enabled |
| `GOOGLE_SHEETS_BACKUP_INTERVAL` | Timer seconds | Timer mode |
| `GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID` | Form spreadsheet ID | Form integration |
| `GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME` | Form tab name | Form integration |

**Email:**

| Setting | Description | Required When |
|---------|-------------|---------------|
| `EMAIL_ENABLED` | Master toggle | - |
| `EMAIL_HOST` | SMTP server | Email enabled |
| `EMAIL_PORT` | SMTP port | Email enabled |
| `EMAIL_ADDRESS` | Sender email | Email enabled |
| `EMAIL_PASSWORD` | App password | Email enabled |

### Landing Page Settings (config/config_landing_page.py)

| Setting | Description | Default |
|---------|-------------|---------|
| `LANDING_PAGE_ENABLED` | Enable/disable public landing page | True |
| `PUBLIC_CATALOG_ENABLED` | Enable/disable public catalog page | True |
| `FEATURES_PAGE_ENABLED` | Enable/disable features page | True |
| `LANDING_PAGE_LOGO_PATH` | Logo image path | None |
| `NAVBAR_USE_LOGO` | Use logo instead of text in navbar | False |
| `NAVBAR_LOGO_PATH` | Path to navbar logo (static/ relative) | 'logo.png' |
| `NAVBAR_LOGO_HEIGHT` | Maximum height for navbar logo (px) | 40 |
| `FAVICON_PATH` | Path to favicon for browser tab (static/ relative) | 'favicon.ico' |
| `LANDING_PAGE_TITLE` | Hero title | "Instrument Asset Tracking System" |
| `LANDING_PAGE_SUBTITLE` | Hero subtitle | "Track, manage, and monitor..." |
| `LANDING_PAGE_SHOW_STATS` | Show stats section | True |
| `LANDING_PAGE_SHOW_FEATURES` | Show features section | True |
| `LANDING_PAGE_FEATURES` | Feature cards list | (6 default cards) |
| `LANDING_PAGE_FOOTER_TEXT` | Footer text | "© 2024..." |

**Branding Notes:**
- **Navbar Logo:** Set `NAVBAR_USE_LOGO = True` to display logo instead of app name in top-left navbar. Logo must be placed in `static/` folder.
- **Favicon:** Set `FAVICON_PATH` to a favicon file (ICO or PNG) in `static/` folder to show custom icon in browser tabs and bookmarks.
- **Public Pages:** Set `LANDING_PAGE_ENABLED = False`, `PUBLIC_CATALOG_ENABLED = False`, or `FEATURES_PAGE_ENABLED = False` to disable those public pages entirely. Useful for admin-only deployments.
- **Features Page:** A dedicated page showcasing all system capabilities. Links appear in navbar and landing page "Learn More" button.

---

## Usage Guide

### Managing Instruments

#### Add Instrument
1. Click "Add Instrument" from home page
2. Fill in required fields:
   - Instrument UUID (Barcode)
   - Instrument Brand
   - Instrument Type
3. Optional fields:
   - Serial Number
   - Condition
   - Notes
   - Images (multiple supported)
4. Click "Add Instrument"

#### Edit Instrument
1. From instruments list, click "Edit Instrument Info"
2. Modify fields as needed
3. Notes auto-save every 2 seconds
4. Click "Save Changes"

#### View History
1. From instruments list, click "View History"
2. See complete checkout history:
   - Checkouts (who, when, term)
   - Denials (reason, timestamp)
   - Admin actions

#### Delete Instrument
1. From instruments list, click "Delete Instrument"
2. Confirm deletion in modal
3. All images and history are preserved in CSV

#### Search & Filter
- **Search:** Type in search box (searches UUID, brand, type, serial)
- **Filter by Type:** Select from dropdown
- **Filter by Condition:** Select from dropdown
- **Filter by Status:** Check "Show Only Available" checkbox

### Processing Checkout Requests

#### View Requests
1. Click "Checkout Requests" from home page
2. See list of pending requests from Google Form
3. Expand accordion to view details

#### Approve Checkout
1. Click "✓ Approve Checkout" button
2. If already checked out, confirmation modal appears:
   - Shows current checkout details
   - Requires explicit confirmation to override
3. Student receives approval email automatically
4. Action logged to checkout history
5. Instrument marked as checked out

#### Deny Request
1. Click "✗ Deny Request" button
2. Enter denial reason (optional but recommended)
3. Student receives denial email with reason
4. Action logged to checkout history
5. Instrument remains available

### User Management

#### Generate Signup Code
1. Click user dropdown (👤) in top-right
2. Click "Generate Sign-Up Code"
3. Code displayed with:
   - 6-character code
   - Expiration countdown timer
   - Copy button
4. Share code with new users
5. Code valid for 60 minutes (default)

#### View Active Codes
1. Click user dropdown (👤)
2. See all active codes with countdown timers
3. Expired codes automatically removed

#### Sign Out
1. Click user dropdown (👤)
2. Click "Sign Out"

### Backup & Restore

#### Manual Backup
1. Click "Backup to Sheets" button (visible when Google Sheets enabled)
2. All instruments synced to Google Sheet
3. Success/error message displayed

#### Manual Restore
1. Click "Restore from Sheets" button
2. Confirmation modal with 10-second countdown
3. Click "Confirm Restore" after countdown
4. **Warning:** Replaces all local data with Google Sheet data

#### Auto Backup
Configured via `GOOGLE_SHEETS_BACKUP_MODE`:
- **`on_edit`:** Syncs after every add/edit/delete
- **`timer`:** Syncs every X seconds (set by `GOOGLE_SHEETS_BACKUP_INTERVAL`)
- **`manual`:** No auto-sync, use buttons only

### Viewing Logs

All logs are stored in the `logs/` directory:
- **`app.log`** - Complete application log (all events)
- **`email.log`** - Email-specific operations and SMTP details
- **`errors.log`** - Errors only

View live logs:
```bash
tail -f logs/app.log
tail -f logs/email.log
tail -f logs/errors.log
```

---

## Troubleshooting

### Google Sheets Issues

#### Problem: Sheets not syncing
**Solutions:**
- ✓ Verify `GOOGLE_SHEETS_ENABLED = True` in config.py
- ✓ Check service account has Editor access to sheet
- ✓ Confirm spreadsheet ID and worksheet name are correct
- ✓ Review `logs/app.log` for Google API errors
- ✓ Verify credentials file path is correct

#### Problem: "Service account not found"
**Solutions:**
- ✓ Verify credentials file path in config
- ✓ Ensure JSON file is valid and not corrupted
- ✓ Check file permissions (readable by application)

#### Problem: Restore not working
**Solutions:**
- ✓ Ensure Google Sheet has data in correct format
- ✓ Verify worksheet name matches config
- ✓ Check column headers match expected format

### Email Issues

#### Problem: Emails not sending (535 error)
**Solutions:**
- ✓ Use Gmail App Password, not regular password
- ✓ Enable "Less secure apps" if App Passwords unavailable
- ✓ School accounts may have SMTP blocked - contact IT
- ✓ Check `logs/email.log` for detailed error messages
- ✓ Test with personal Gmail account to isolate issue

#### Problem: Students not receiving emails
**Solutions:**
- ✓ Verify "Email Address" field exists in Google Form
- ✓ Check spam/junk folders
- ✓ Review `logs/email.log` for send confirmations
- ✓ Verify `EMAIL_ENABLED = True` in config

#### Problem: Admin notifications not working
**Solutions:**
- ✓ Check all admin emails in users.csv
- ✓ Verify SMTP credentials are correct
- ✓ Test with `send_test_email()` function

### Checkout Request Issues

#### Problem: Requests not appearing
**Solutions:**
- ✓ Verify form response sheet name matches config
- ✓ Check Google Form field names match expected format
- ✓ Ensure service account can access response sheet
- ✓ Look for errors in `logs/app.log`

#### Problem: Override modal not appearing
**Solutions:**
- ✓ Clear browser cache and reload
- ✓ Check browser console for JavaScript errors
- ✓ Ensure Flask app is running latest version
- ✓ Verify Bootstrap JavaScript is loading

#### Problem: Approval not updating instrument
**Solutions:**
- ✓ Check `checkout_history.csv` for action log
- ✓ Verify instrument UUID matches exactly
- ✓ Review `logs/app.log` for errors

### Authentication Issues

#### Problem: Can't login as admin
**Solutions:**
- ✓ Verify `ADMIN_EMAIL` and `ADMIN_PASSWORD` in config.py
- ✓ Check for typos in email/password
- ✓ Ensure bcrypt is installed correctly
- ✓ Try resetting admin password in config

#### Problem: Signup code expired/invalid
**Solutions:**
- ✓ Generate new code (valid 60 minutes by default)
- ✓ Verify code hasn't been used already
- ✓ Check `signup_codes.csv` for active codes
- ✓ Increase `SIGNUP_CODE_EXPIRATION_MINUTES` if needed

#### Problem: Rate limit blocking legitimate user
**Solutions:**
- ✓ Wait 5 minutes for rate limit to reset
- ✓ Or temporarily disable: `SECURITY_RATE_LIMITING_ENABLED = False`
- ✓ Adjust `SECURITY_RATE_LIMIT_ATTEMPTS` or `SECURITY_RATE_LIMIT_WINDOW`

### General Issues

#### Problem: Port 5000 already in use
**Solution:**
```bash
lsof -ti:5000 | xargs kill -9
```

#### Problem: Images not uploading
**Solutions:**
- ✓ Ensure `static/uploads/` exists and is writable
- ✓ Check file extension is in `ALLOWED_EXTENSIONS`
- ✓ Verify file size under `SECURITY_MAX_UPLOAD_SIZE_MB`
- ✓ Check `SECURITY_VALIDATE_FILE_TYPES` setting

#### Problem: CSV data corrupted
**Solutions:**
- Use "Restore from Sheets" if backup enabled
- Or manually fix CSV with text editor (ensure proper formatting)
- Check for special characters or newlines in data

#### Problem: Search not working
**Solutions:**
- ✓ Clear browser cache
- ✓ Check browser console for JavaScript errors
- ✓ Verify jQuery and Bootstrap are loading

---

## API / Integration

### Google Form Field Mapping

The app expects these exact field names (case-insensitive) in Google Form responses:

| Field Name | Type | Required | Description |
|------------|------|----------|-------------|
| Timestamp | Automatic | Yes | Form submission time |
| Instrument UUID (Barcode) | Text | Yes | Instrument identifier |
| Full Name | Text | Yes | Student name |
| Email Address | Text | Yes | Student email for notifications |
| Student ID Number | Text | Yes | Student ID |
| Student Year of Graduation (Full Year) | Text | Yes | Graduation year (e.g., 2026) |
| Checkout Term | Dropdown | Yes | "School Year", "Summer", or "Both" |
| Condition Images | File Upload | No | Images or links |

**Note:** Field names are matched using case-insensitive search. "Instrument UUID (Barcode)" will match "INSTRUMENT UUID (BARCODE)" or "instrument uuid (barcode)".

### Email Template Customization

Email templates are defined in `app.py`:

#### Admin Notification Email
Located in `send_checkout_notification()` function:
```python
body = f"""
New checkout request:

Student: {student_name}
Email: {student_email}
Instrument: {uuid}
...
"""
```

#### Student Approval Email
Located in `send_student_notification()` function:
```python
body = f"""
Dear {student_name},

Your checkout request for {uuid} has been {status}.
...
"""
```

To customize, modify the `body` variable in these functions.

### CSV File Format

#### instruments.csv
```
uuid,brand,type,serial_number,condition,notes,images,checked_out,last_updated
ABC123,Yamaha,Violin,SN12345,Good,"Clean and working","img1.jpg|img2.jpg",False,2026-01-03
```

#### checkout_history.csv
```
uuid,action,student_name,student_email,student_id,grad_year,checkout_term,admin,timestamp,notes
ABC123,approved,John Doe,john@example.com,12345,2026,School Year,admin@school.edu,2026-01-03 14:30:00,""
```

#### users.csv
```
email,password
admin@school.edu,$2b$12$encrypted_password_hash
```

---

## Production Deployment

### Using a Production Server

Flask's built-in server is for development only. Use a production WSGI server:

#### Gunicorn (Recommended for Linux/Mac)
```bash
pip install gunicorn
gunicorn -w 4 -b 0.0.0.0:5000 wsgi:app
```

Options:
- `-w 4`: 4 worker processes (adjust based on CPU cores)
- `-b 0.0.0.0:5000`: Bind to all interfaces on port 5000
- `--access-logfile logs/access.log`: Log requests
- `--error-logfile logs/error.log`: Log errors

#### Waitress (Recommended for Windows)
```bash
pip install waitress
waitress-serve --host=0.0.0.0 --port=5000 wsgi:app
```

> **Why `wsgi:app`?** The repository includes an `app/` package folder and an
> `app.py` module. `wsgi.py` loads `app.py` explicitly to avoid the name
> collision that breaks `app:app` in production.

### Docker / Container Deployment

Use the published GHCR image (recommended) or build locally.

#### Pull and Run (local Docker)
```bash
docker run --rm -p 5000:5000 \
   -v /path/to/data:/app/data \
   -v /path/to/logs:/app/logs \
   -v /path/to/uploads:/app/static/uploads \
   -v /path/to/config:/app/config \
   -v /path/to/google_ServiceAccount:/app/google_ServiceAccount \
   ghcr.io/itsrecharge/instrument-asset-tracking:v1.0.1
```

#### Required Host Mounts
- `/app/data` — CSV state
- `/app/logs` — app/email/error logs
- `/app/static/uploads` — uploaded images
- `/app/config` — runtime configuration
- `/app/google_ServiceAccount` — Google service account JSON

#### Config Folder Note (IMPORTANT)
If you are running `v1.0.1` or earlier and see `NameError: name 'SECRET_KEY' is not defined`,
add the following file to your mounted config folder and restart:

```bash
cat > /path/to/config/__init__.py <<'PY'
from config.config import *
PY
```

This is fixed in `v1.0.2+` (no `__init__.py` required).

### TrueNAS SCALE (iX Apps / Docker Image)

#### Image Configuration
- Repository: `ghcr.io/itsrecharge/instrument-asset-tracking`
- Tag: `v1.0.1` (or newer)
- Pull Policy: Always (recommended for first deploy)

#### Port Mapping
- Container Port: `5000`
- Host Port: pick a stable NodePort (e.g., `30501`)

#### Host Path Mounts
- `/mnt/<POOL>/instrument-asset-tracking/data` → `/app/data`
- `/mnt/<POOL>/instrument-asset-tracking/logs` → `/app/logs`
- `/mnt/<POOL>/instrument-asset-tracking/uploads` → `/app/static/uploads`
- `/mnt/<POOL>/instrument-asset-tracking/config` → `/app/config`
- `/mnt/<POOL>/instrument-asset-tracking/google_ServiceAccount` → `/app/google_ServiceAccount`

#### Create the folders (TrueNAS Shell)
```bash
mkdir -p /mnt/<POOL>/instrument-asset-tracking/{data,logs,uploads,config,google_ServiceAccount}
```

#### Config init file (only for v1.0.1 and earlier)
```bash
cat > /mnt/<POOL>/instrument-asset-tracking/config/__init__.py <<'PY'
from config.config import *
PY
```

### Production Configuration

Update `config.py`:

```python
# Disable debug mode
DEBUG = False

# Use strong secret key
SECRET_KEY = 'your-production-secret-key-here'

# Enable all security features
SECURITY_RATE_LIMITING_ENABLED = True
SECURITY_STRONG_PASSWORDS = True
SECURITY_CSV_ESCAPING = True
SECURITY_INPUT_VALIDATION = True
SECURITY_VALIDATE_FILE_TYPES = True
SECURITY_SECURE_SESSIONS = True
SECURITY_SESSION_COOKIE_SECURE = True  # If using HTTPS
SECURITY_NORMALIZE_EMAILS = True
SECURITY_DEDUPLICATE_DROPDOWNS = True
```

### Using HTTPS

#### Option 1: Reverse Proxy (Recommended)

Use nginx or Apache as reverse proxy:

**nginx configuration:**
```nginx
server {
    listen 443 ssl;
    server_name your-domain.com;

    ssl_certificate /path/to/cert.pem;
    ssl_certificate_key /path/to/key.pem;

    location / {
        proxy_pass http://127.0.0.1:5000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

#### Option 2: Flask-Talisman

Add HTTPS enforcement to Flask app:
```bash
pip install flask-talisman
```

In `app.py`:
```python
from flask_talisman import Talisman
Talisman(app)
```

### Environment Variables (Recommended for Secrets)

`app.py` looks up these environment variables at startup and overrides the matching
literal in `config/`:

- `EMAIL_PASSWORD` — Gmail app password. The shipped `config/config_integrations.py`
  carries the placeholder `'set-via-EMAIL_PASSWORD-env-var'`; production must
  inject the real value via env var so no cleartext SMTP password sits on disk.
- `EMAIL_ADDRESS` — sender address (optional override, useful for staging).
- `GOOGLE_SHEETS_CREDENTIALS_FILE` — absolute path to the service-account JSON.

No code change is required — the override is unconditional when the env var is set.

**systemd example:**
```ini
[Service]
Environment="EMAIL_PASSWORD=xxxx xxxx xxxx xxxx"
Environment="GOOGLE_SHEETS_CREDENTIALS_FILE=/etc/instrument-tracker/service-account.json"
```

**`.env` + `python-dotenv` (dev only):**
```bash
pip install python-dotenv
```
```python
# add near the top of app.py, before `from config import *`
from dotenv import load_dotenv
load_dotenv()
```
```
# .env (gitignored)
EMAIL_PASSWORD=your-app-password
```

> **Note:** the admin login password (`ADMIN_PASSWORD` in `config/config.py`) is
> stored as a Werkzeug hash, not plain text. SMTP requires the cleartext app
> password at send time, which is why `EMAIL_PASSWORD` cannot be hashed and
> should be supplied via env var instead.

### Database Migration (Future)

For larger deployments, consider migrating from CSV to a database:

#### SQLite (Good for small-medium scale)
- Built into Python
- Single file database
- Easy backup
- Limited concurrency

#### PostgreSQL (Recommended for production)
- Better concurrency
- Advanced features
- Reliable and fast
- Industry standard

**Migration steps:**
1. Install SQLAlchemy: `pip install flask-sqlalchemy`
2. Define models in new `models.py`
3. Migrate CSV data to database
4. Update app.py to use ORM instead of CSV

### Systemd Service (Linux)

Create `/etc/systemd/system/instrument-tracker.service`:

```ini
[Unit]
Description=Instrument Asset Tracking System
After=network.target

[Service]
User=www-data
Group=www-data
WorkingDirectory=/path/to/Instrument-Asset-Tracking
Environment="PATH=/path/to/venv/bin"
ExecStart=/path/to/venv/bin/gunicorn -w 4 -b 127.0.0.1:5000 app:app
Restart=always

[Install]
WantedBy=multi-user.target
```

Enable and start:
```bash
sudo systemctl enable instrument-tracker
sudo systemctl start instrument-tracker
sudo systemctl status instrument-tracker
```

### Backup Strategy

1. **Automated Google Sheets Backup** - Configure `GOOGLE_SHEETS_BACKUP_MODE = 'timer'`
2. **File System Backup** - Regularly backup entire directory:
   ```bash
   tar -czf backup-$(date +%Y%m%d).tar.gz /path/to/Instrument-Asset-Tracking
   ```
3. **Database Backup** (if using database) - Use pg_dump or mysqldump
4. **Off-site Backup** - Store backups in cloud storage (Google Drive, S3, etc.)

### Monitoring & Maintenance

1. **Log Rotation** - Application has built-in log rotation
2. **Disk Space** - Monitor uploads folder and logs
3. **Performance** - Monitor response times and resource usage
4. **Security Updates** - Regularly update dependencies:
   ```bash
   pip install -U -r requirements.txt
   ```
5. **Regular Audits** - Review logs for suspicious activity

---

## Directory Structure

```
.
├── app.py                      # Main Flask application
├── app/
│   ├── __init__.py
│   ├── models/                 # Data models
│   │   ├── __init__.py
│   │   ├── user.py             # User authentication
│   │   ├── instrument.py       # Instrument CRUD
│   │   └── checkout.py         # Checkout history
│   ├── routes/                 # Route handlers (blueprints)
│   │   ├── __init__.py
│   │   ├── auth.py             # Login/signup
│   │   ├── admin.py            # Admin dashboard
│   │   ├── instruments.py      # Instrument management
│   │   ├── checkout.py         # Checkout workflow
│   │   └── api.py              # REST API endpoints
│   ├── services/               # External integrations
│   │   ├── __init__.py
│   │   ├── email_service.py    # SMTP notifications
│   │   ├── google_sheets.py    # Sheets backup/restore
│   │   ├── audit.py            # Audit logging
│   │   └── storage_manager.py  # Google Drive & image compression (NEW!)
│   └── utils/                  # Utilities
│       ├── __init__.py
│       ├── helpers.py          # Common helpers
│       └── security.py         # Security utilities
├── config/                     # Configuration folder (DO NOT COMMIT - in .gitignore)
│   ├── __init__.py
│   ├── config.py               # Main config (SECRET_KEY, admin credentials)
│   ├── config_server.py        # Server settings
│   ├── config_security.py      # Security features
│   ├── config_integrations.py  # Google Sheets, Email & Storage
│   └── config_landing_page.py  # Landing page customization
├── config_example/             # Example configuration (SAFE TO COMMIT)
│   ├── README.md               # Setup instructions
│   ├── __init__.py
│   ├── config.py
│   ├── config_server.py
│   ├── config_security.py
│   ├── config_integrations.py
│   └── config_landing_page.py
├── requirements.txt            # Python dependencies
├── README.md                   # Quick start guide
├── DOCUMENTATION.md            # This file
├── SECURITY_DOCUMENTATION.md   # Security documentation
├── data/                       # CSV data files (auto-generated, DO NOT COMMIT)
│   ├── users.csv
│   ├── instruments.csv
│   ├── checkout_requests.csv
│   ├── checkout_history.csv
│   ├── signup_codes.csv
│   └── emailed_requests.csv
├── logs/                       # Log files (auto-generated, DO NOT COMMIT)
│   ├── app.log
│   ├── email.log
│   └── errors.log
├── google_ServiceAccount/      # Google credentials (DO NOT COMMIT)
│   └── your-service-account.json
├── static/
│   ├── style.css
│   └── uploads/
│       ├── compressed/         # Cached thumbnails (auto-generated)
│       ├── full/               # Full-res temp downloads (auto-generated)
│       └── cloud_metadata/     # Cloud image metadata (auto-generated)
├── uploads/                    # User-uploaded instrument images
└── templates/
    ├── base.html
    ├── login.html
    ├── signup.html
    ├── public_landing.html
    ├── public_catalog.html
    ├── features.html
    ├── admin_base.html
    ├── admin_dashboard.html
    ├── admin_checkin.html
    ├── admin_manual_checkout.html
    ├── admin_settings.html
    ├── add_instrument.html
    ├── edit_instrument.html
    ├── instruments.html
    ├── checkout_requests.html
    ├── instrument_history.html
    └── user_menu.html
```

---

## Security Best Practices

### Files to NEVER Commit

⚠️ Add these to `.gitignore`:

```
config.py
google_ServiceAccount/
*.csv
logs/
static/uploads/
__pycache__/
*.pyc
.env
venv/
```

### Password Security

- Use strong passwords for `ADMIN_PASSWORD` (8+ chars, mixed case, numbers)
- Rotate signup codes regularly
- Use unique passwords for email accounts
- Never share admin credentials

### Session Security

- Use HTTPS in production (`SECURITY_SESSION_COOKIE_SECURE = True`)
- Set strong `SECRET_KEY` (32+ random characters)
- Enable all session security flags

### Input Validation

- Keep `SECURITY_INPUT_VALIDATION = True`
- Validate all user input
- Sanitize data before CSV export
- Limit file upload sizes

### Regular Maintenance

- Review logs for suspicious activity
- Update dependencies regularly
- Backup data frequently
- Monitor failed login attempts
- Audit user accounts periodically

---

## Support & Contributing

### Getting Help

1. **Check Logs** - Review `logs/app.log`, `logs/email.log`, `logs/errors.log`
2. **Review This Documentation** - Check relevant sections above
3. **Verify Configuration** - Ensure `config.py` settings are correct
4. **Test Connections** - Verify Google Sheets and email access
5. **Contact Administrator** - Reach out to your system administrator

### Reporting Issues

When reporting issues, include:
- Error message from logs
- Steps to reproduce
- Configuration (with sensitive data removed)
- Browser/environment details

### Feature Requests

To request new features:
1. Describe the feature and use case
2. Explain how it improves workflow
3. Provide examples if applicable

---

## License

This project is for internal use at the music school. All rights reserved.

---

**Last Updated:** January 3, 2026
**Version:** 2.0.0 (Security Hardened)
