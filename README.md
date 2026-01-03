# Instrument Asset Tracking System

A comprehensive Flask-based web application for managing instrument inventory, checkouts, and student requests at a music school.

## Features

### Core Functionality
- **User Authentication** - Hardcoded first admin with dynamic signup code generation
- **Instrument Inventory Management** - Add, edit, delete, search, and filter instruments
- **Image Upload Support** - Multiple images per instrument
- **Auto-save Notes** - Instrument notes automatically saved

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

### Logging & Debugging
- **Comprehensive Logging** - Detailed logs with file names, line numbers, and timestamps
- **Separate Log Files** - `app.log` (everything), `email.log` (email-specific), `errors.log` (errors only)
- **Rotating Logs** - Automatic log rotation to prevent disk space issues

## First-Time Setup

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

```bash
cp config.example.py config.py
```

Edit `config.py`:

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

## Usage Guide

### Managing Instruments
- **Add Instrument** - Click "Add Instrument" from home, fill form with brand, type, serial number, etc.
- **Edit Instrument** - From instruments list, click "Edit Instrument Info"
- **View History** - Click "View History" to see complete checkout history
- **Delete Instrument** - Click "Delete Instrument" (confirmation required)

### Processing Checkout Requests
1. **View Requests** - Click "Checkout Requests" from home
2. **Review Details** - Expand accordion to see student info and instrument details
3. **Approve:**
   - Click "✓ Approve Checkout"
   - If already checked out, warning modal appears - confirm to override
   - Student receives approval email
   - Action logged to history
4. **Deny:**
   - Click "✗ Deny Request"
   - Enter denial reason (optional)
   - Student receives denial email with reason
   - Action logged to history

### User Management
- **Generate Signup Code** - Click 👤 dropdown → "Generate Sign-Up Code"
- **View Active Codes** - Click 👤 dropdown → view codes with countdown timers
- **Sign Out** - Click 👤 dropdown → "Sign Out"

### Backup & Restore
- **Manual Backup** - Click "Backup to Sheets" button (always available when enabled)
- **Manual Restore** - Click "Restore from Sheets" button → confirm after 10-second countdown
- **Auto Backup** - Happens automatically based on `GOOGLE_SHEETS_BACKUP_MODE`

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

## Directory Structure

```
.
├── app.py                           # Main Flask application
├── config.py                        # Configuration (DO NOT COMMIT)
├── config.example.py                # Configuration template
├── requirements.txt                 # Python dependencies
├── README.md                        # This file
├── users.csv                        # User data (auto-generated)
├── instruments.csv                  # Instrument inventory (auto-generated)
├── checkout_requests.csv            # Processed checkout requests (auto-generated)
├── checkout_history.csv             # Complete checkout audit trail (auto-generated)
├── signup_codes.csv                 # Active signup codes (auto-generated)
├── emailed_requests.csv             # Tracks which requests were emailed (auto-generated)
├── logs/                            # Log files (auto-generated)
│   ├── app.log                      # Main application log
│   ├── email.log                    # Email operations log
│   └── errors.log                   # Errors only
├── google_ServiceAccount/           # Google credentials (DO NOT COMMIT)
│   └── your-service-account.json
├── static/
│   └── uploads/                     # Uploaded instrument images
└── templates/
    ├── base.html
    ├── login.html
    ├── signup.html
    ├── home.html
    ├── add_instrument.html
    ├── edit_instrument.html
    ├── instruments.html
    ├── checkout_requests.html
    └── instrument_history.html
```

## Security Notes

⚠️ **NEVER commit these files:**
- `config.py` (contains passwords and secrets)
- `google_ServiceAccount/` (contains service account credentials)
- `*.csv` files (contain user data)
- `logs/` directory (may contain sensitive information)
- `static/uploads/` (uploaded images)

✅ **Best Practices:**
- Use strong passwords for `ADMIN_PASSWORD`
- Rotate signup codes regularly
- Use dedicated email account for notifications
- Set `DEBUG = False` in production
- Use production WSGI server (Gunicorn/uWSGI) instead of Flask dev server
- Enable HTTPS in production
- Regular backups to Google Sheets
- Review logs periodically for suspicious activity

## Troubleshooting

### Google Sheets Issues
**Problem:** Sheets not syncing
- ✓ Verify `GOOGLE_SHEETS_ENABLED = True`
- ✓ Check service account has Editor access to sheet
- ✓ Confirm spreadsheet ID and worksheet name are correct
- ✓ Review `logs/app.log` for Google API errors

**Problem:** "Service account not found"
- ✓ Verify credentials file path in config
- ✓ Ensure JSON file is valid and not corrupted

### Email Issues
**Problem:** Emails not sending (535 error)
- ✓ Use Gmail App Password, not regular password
- ✓ Enable "Less secure apps" if App Passwords unavailable
- ✓ School accounts may have SMTP blocked - contact IT
- ✓ Check `logs/email.log` for detailed error messages
- ✓ Test with personal Gmail account to isolate issue

**Problem:** Students not receiving emails
- ✓ Verify "Email Address" field exists in Google Form
- ✓ Check spam/junk folders
- ✓ Review `logs/email.log` for send confirmations

### Checkout Request Issues
**Problem:** Requests not appearing
- ✓ Verify form response sheet name matches config
- ✓ Check Google Form field names match expected format
- ✓ Ensure service account can access response sheet

**Problem:** Override modal not appearing
- ✓ Clear browser cache and reload
- ✓ Check browser console for JavaScript errors
- ✓ Ensure Flask app is running latest version

### Authentication Issues
**Problem:** Can't login as admin
- ✓ Verify `ADMIN_EMAIL` and `ADMIN_PASSWORD` in config.py
- ✓ Check for typos in email/password

**Problem:** Signup code expired/invalid
- ✓ Generate new code (valid 60 minutes by default)
- ✓ Verify code hasn't been used already

### General Issues
**Problem:** Port 5000 already in use
```bash
lsof -ti:5000 | xargs kill -9
```

**Problem:** Images not uploading
- ✓ Ensure `static/uploads/` exists and is writable
- ✓ Check file extension is in `ALLOWED_EXTENSIONS`

**Problem:** CSV data corrupted
- Use "Restore from Sheets" if backup enabled
- Or manually fix CSV with text editor (ensure proper formatting)

## API / Integration Notes

### Google Form Field Mapping
The app expects these exact field names (case-insensitive):
- **Timestamp** - Automatic from Google Forms
- **Instrument UUID (Barcode)** - Instrument identifier
- **Full Name** - Student name
- **Email Address** - Student email for notifications
- **Student ID Number** - Student ID
- **Student Year of Graduation (Full Year)** - Graduation year (e.g., 2026)
- **Checkout Term** - "School Year", "Summer", or "Both"
- **Condition Images** (optional) - File upload or image links

### Email Template Customization
Email templates are in `send_checkout_notification()` and `send_student_notification()` functions in `app.py`. Modify the `body` variable to customize email content.

## System Requirements

- Python 3.11+
- Modern web browser (Chrome, Firefox, Safari, Edge)
- Internet connection (for Google Sheets API and email)
- Minimum 100MB disk space

## Production Deployment

For production use:

1. **Use Production Server:**
   ```bash
   pip install gunicorn
   gunicorn -w 4 -b 0.0.0.0:5000 app:app
   ```

2. **Set Production Config:**
   ```python
   DEBUG = False
   ```

3. **Use HTTPS:**
   - Set up SSL certificate
   - Use reverse proxy (nginx/Apache)

4. **Environment Variables:**
   - Move sensitive config to environment variables
   - Use `.env` file with python-dotenv

5. **Database Migration (Future):**
   - Consider migrating from CSV to SQLite/PostgreSQL for better performance

## Support & Contributing

For issues, questions, or feature requests:
- Check logs in `logs/` directory first
- Review this README thoroughly
- Contact your system administrator
- Check configuration in `config.py`

## License

This project is for internal use at the music school. All rights reserved.

---

**Last Updated:** January 3, 2026

## First-Time Setup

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

```bash
cp config.example.py config.py
```

Edit `config.py`:
- Update `SECRET_KEY` with a secure random string:
  ```bash
  python -c "import secrets; print(secrets.token_hex(32))"
  ```
- Update `SIGNUP_KEY` to a secure code only admins know
- Update `APP_NAME` to your school name
- Set `DEBUG = False` for production (currently `True` for development)

### 5. (Optional) Enable Google Sheets Backup

If you want automatic backup of instruments to Google Sheets:

1. Ensure the service account JSON is at: `google_ServiceAccount/service-account.json`
2. In `config.py`, set:
   ```python
   GOOGLE_SHEETS_ENABLED = True
   GOOGLE_SHEETS_CREDENTIALS_FILE = 'google_ServiceAccount/service-account.json'
   GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID = 'your-spreadsheet-id'
   GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME = 'data'
   GOOGLE_SHEETS_BACKUP_MODE = 'on_edit'  # Options: 'on_edit', 'timer', 'manual'
   GOOGLE_SHEETS_BACKUP_INTERVAL = 300  # Only for 'timer' mode (in seconds)
   ```
3. The backup sheet should be shared with the service account email.

**Backup Modes:**
- `'on_edit'`: Automatically pushes to Google Sheets after every add/edit/delete
- `'timer'`: Automatically pushes to Google Sheets every X seconds (set by GOOGLE_SHEETS_BACKUP_INTERVAL)
- `'manual'`: No automatic syncing, use the backup/restore buttons only

**Note:** Manual backup/restore buttons are always available when GOOGLE_SHEETS_ENABLED = True, regardless of the mode selected.

If you want to disable Google Sheets features, set `GOOGLE_SHEETS_ENABLED = False`.

## Google Form Checkout Integration

If students submit checkout requests via a Google Form (responses in a Sheet tab named "Form Responses"), set in `config.py`:

```python
GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID = GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID  # same sheet ID
GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME = 'Form Responses'
CHECKOUT_REQUESTS_CSV_FILENAME = 'checkout_requests.csv'  # local log of approvals/denials
```

- Ensure the response sheet is shared with the service account email.
- View and process requests at `/checkout_requests` (linked from Home): Approve updates the instrument as checked out and logs the action; Deny records the decision without changing instruments.

## Email Notifications

Admins receive email notifications when new checkout requests are submitted. Configure in `config.py`:

```python
EMAIL_ENABLED = True  # Set to False to disable
EMAIL_HOST = 'smtp.gmail.com'
EMAIL_PORT = 587
EMAIL_ADDRESS = 'your-email@gmail.com'
EMAIL_PASSWORD = 'your-app-password'  # Gmail app password
```

**To get a Gmail app password:**
1. Go to your Google Account → Security
2. Enable 2-Step Verification if not already enabled
3. Go to Security → 2-Step Verification → App passwords
4. Generate a new app password for "Mail" on "Other (Custom name)"
5. Copy the 16-character password and paste it into `EMAIL_PASSWORD` in config.py

Emails are sent to all admin accounts (hardcoded admin + all users in users.csv) when a new checkout request is detected.

### 6. Run the Application

```bash
python app.py
```

Visit: `http://127.0.0.1:5000`

### 7. First Login

1. Sign up with your `SIGNUP_KEY`
2. Add instruments to the inventory
3. (Optional) Click "Backup to Sheets" to sync to Google Sheets

## Directory Structure

```
.
├── app.py                           # Main Flask app
├── config.py                        # Configuration (do not commit)
├── config.example.py                # Configuration template
├── requirements.txt                 # Python dependencies
├── users.csv                        # User data (auto-generated)
├── instruments.csv                  # Instrument inventory (auto-generated)
├── google_ServiceAccount/           # Google credentials (do not commit)
│   └── whs-instrument-*.json
├── static/
│   └── uploads/                     # Uploaded instrument images
├── templates/
│   ├── base.html
│   ├── login.html
│   ├── signup.html
│   ├── home.html
│   ├── add_instrument.html
│   ├── edit_instrument.html
│   └── instruments.html
└── README.md
```

## Security Notes

- **Never commit** `config.py` or the Google service account JSON.
- Use strong `SECRET_KEY` and `SIGNUP_KEY` values.
- For production, use a production-grade WSGI server (Gunicorn, etc.) instead of Flask's dev server.
- Set `DEBUG = False` in production.

## Troubleshooting

**Google Sheets not syncing?**
- Ensure the service account email has Editor access to the sheet.
- Check that `GOOGLE_SHEETS_ENABLED = True` in config.
- Verify the spreadsheet ID and worksheet name are correct.

**Image uploads not working?**
- Ensure `static/uploads/` directory exists and is writable.
- Check `ALLOWED_EXTENSIONS` in config.

**Login issues?**
- Verify `users.csv` exists or is being created on first signup.
- Ensure passwords meet minimum requirements (6+ characters).

## Future Features

- Google Form integration for checkout requests
- Admin approval/denial workflow
- Email notifications for checkouts
- Checkout history and analytics

## Support

For issues or questions, check the configuration and logs in the application console.
