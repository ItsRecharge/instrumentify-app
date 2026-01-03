import os
import re
import uuid
import secrets
import json
import io
from flask import Flask, render_template, request, redirect, url_for, session, flash, make_response, jsonify, send_file
import csv
import bcrypt
from werkzeug.utils import secure_filename
from datetime import datetime, timedelta
import threading
import html
import mimetypes
from functools import wraps
import time

# Load configuration
try:
    from config import (
        SECRET_KEY,
        APP_NAME,
        UPLOAD_FOLDER_NAME,
        ALLOWED_EXTENSIONS,
        USERS_CSV_FILENAME,
        INSTRUMENTS_CSV_FILENAME,
        CHECKOUT_HISTORY_FILENAME,
        DEBUG,
        ADMIN_EMAIL,
        ADMIN_PASSWORD,
        SIGNUP_CODE_EXPIRATION_MINUTES,
        EMAIL_ENABLED,
        EMAIL_HOST,
        EMAIL_PORT,
        EMAIL_ADDRESS,
        EMAIL_PASSWORD,
        GOOGLE_SHEETS_ENABLED,
        GOOGLE_SHEETS_CREDENTIALS_FILE,
        GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID,
        GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME,
        GOOGLE_SHEETS_BACKUP_MODE,
        GOOGLE_SHEETS_BACKUP_INTERVAL,
        GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID,
        GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME,
        CHECKOUT_REQUESTS_CSV_FILENAME,
        # Storage management settings
        STORAGE_MANAGEMENT_ENABLED,
        GOOGLE_DRIVE_STORAGE_LIMIT_GB,
        GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT,
        LOCAL_STORAGE_WARNING_THRESHOLD_GB,
        CLOUD_STORAGE_PRIORITY_PERCENT,
        LOCAL_COMPRESSION_QUALITY,
        LOCAL_COMPRESSION_MAX_WIDTH,
        LOCAL_COMPRESSION_MAX_HEIGHT,
        PRIORITY_IMAGE_AGE_DAYS,
        AUTO_CLEANUP_ENABLED,
        AUTO_CLEANUP_THRESHOLD_PERCENT,
        MIN_IMAGE_RETENTION_DAYS,
        AUTO_REBALANCE_ENABLED,
        REBALANCE_CHECK_INTERVAL_HOURS,
        # Security settings
        SECURITY_RATE_LIMITING_ENABLED,
        SECURITY_RATE_LIMIT_ATTEMPTS,
        SECURITY_RATE_LIMIT_WINDOW,
        SECURITY_STRONG_PASSWORDS,
        SECURITY_PASSWORD_MIN_LENGTH,
        SECURITY_PASSWORD_REQUIRE_UPPERCASE,
        SECURITY_PASSWORD_REQUIRE_LOWERCASE,
        SECURITY_PASSWORD_REQUIRE_NUMBER,
        SECURITY_CSV_ESCAPING,
        SECURITY_INPUT_VALIDATION,
        SECURITY_UUID_PATTERN,
        SECURITY_NAME_PATTERN,
        SECURITY_NOTES_MAX_LENGTH,
        SECURITY_VALIDATE_FILE_TYPES,
        SECURITY_MAX_UPLOAD_SIZE_MB,
        SECURITY_SECURE_SESSIONS,
        SECURITY_SESSION_COOKIE_HTTPONLY,
        SECURITY_SESSION_COOKIE_SECURE,
        SECURITY_SESSION_COOKIE_SAMESITE,
        SECURITY_NORMALIZE_EMAILS,
        SECURITY_DEDUPLICATE_DROPDOWNS,
        # Landing page settings
        LANDING_PAGE_ENABLED,
        PUBLIC_CATALOG_ENABLED,
        LANDING_PAGE_TITLE,
        LANDING_PAGE_SUBTITLE,
        LANDING_PAGE_SHOW_STATS,
        LANDING_PAGE_SHOW_FEATURES,
        LANDING_PAGE_FEATURES,
        LANDING_PAGE_LOGO_PATH
    )
except ImportError:
    print("ERROR: config.py not found. Please copy config.example.py to config.py and update with your settings.")
    exit(1)

# Initialize Flask app
app = Flask(__name__)
app.secret_key = SECRET_KEY  # Secret key for session management

# Add all config values to app.config for template access
app.config['APP_NAME'] = APP_NAME
app.config['DEBUG'] = DEBUG
app.config['GOOGLE_SHEETS_ENABLED'] = GOOGLE_SHEETS_ENABLED
app.config['EMAIL_ENABLED'] = EMAIL_ENABLED
app.config['SECURITY_RATE_LIMITING_ENABLED'] = SECURITY_RATE_LIMITING_ENABLED
app.config['SECURITY_INPUT_VALIDATION'] = SECURITY_INPUT_VALIDATION
app.config['SECURITY_STRONG_PASSWORDS'] = SECURITY_STRONG_PASSWORDS
app.config['SECURITY_CSV_ESCAPING'] = SECURITY_CSV_ESCAPING
app.config['SECURITY_VALIDATE_FILE_TYPES'] = SECURITY_VALIDATE_FILE_TYPES
app.config['SECURITY_SECURE_SESSIONS'] = SECURITY_SECURE_SESSIONS
app.config['SECURITY_NORMALIZE_EMAILS'] = SECURITY_NORMALIZE_EMAILS
app.config['SECURITY_DEDUPLICATE_DROPDOWNS'] = SECURITY_DEDUPLICATE_DROPDOWNS
app.config['LANDING_PAGE_ENABLED'] = LANDING_PAGE_ENABLED
app.config['PUBLIC_CATALOG_ENABLED'] = PUBLIC_CATALOG_ENABLED
app.config['LANDING_PAGE_TITLE'] = LANDING_PAGE_TITLE
app.config['LANDING_PAGE_SUBTITLE'] = LANDING_PAGE_SUBTITLE
app.config['LANDING_PAGE_LOGO_PATH'] = LANDING_PAGE_LOGO_PATH
app.config['STORAGE_MANAGEMENT_ENABLED'] = STORAGE_MANAGEMENT_ENABLED
app.config['GOOGLE_SHEETS_CREDENTIALS_FILE'] = GOOGLE_SHEETS_CREDENTIALS_FILE
app.config['GOOGLE_DRIVE_STORAGE_LIMIT_GB'] = GOOGLE_DRIVE_STORAGE_LIMIT_GB
app.config['GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT'] = GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT
app.config['LOCAL_STORAGE_WARNING_THRESHOLD_GB'] = LOCAL_STORAGE_WARNING_THRESHOLD_GB
app.config['CLOUD_STORAGE_PRIORITY_PERCENT'] = CLOUD_STORAGE_PRIORITY_PERCENT
app.config['LOCAL_COMPRESSION_QUALITY'] = LOCAL_COMPRESSION_QUALITY
app.config['LOCAL_COMPRESSION_MAX_WIDTH'] = LOCAL_COMPRESSION_MAX_WIDTH
app.config['LOCAL_COMPRESSION_MAX_HEIGHT'] = LOCAL_COMPRESSION_MAX_HEIGHT
app.config['PRIORITY_IMAGE_AGE_DAYS'] = PRIORITY_IMAGE_AGE_DAYS
app.config['AUTO_CLEANUP_ENABLED'] = AUTO_CLEANUP_ENABLED
app.config['AUTO_CLEANUP_THRESHOLD_PERCENT'] = AUTO_CLEANUP_THRESHOLD_PERCENT
app.config['MIN_IMAGE_RETENTION_DAYS'] = MIN_IMAGE_RETENTION_DAYS

# Session security settings (toggleable via config)
if SECURITY_SECURE_SESSIONS:
    app.config['SESSION_COOKIE_SECURE'] = SECURITY_SESSION_COOKIE_SECURE  # HTTPS only
    app.config['SESSION_COOKIE_HTTPONLY'] = SECURITY_SESSION_COOKIE_HTTPONLY  # No JavaScript access
    app.config['SESSION_COOKIE_SAMESITE'] = SECURITY_SESSION_COOKIE_SAMESITE  # CSRF protection

# Max upload size (toggleable via config)
app.config['MAX_CONTENT_LENGTH'] = SECURITY_MAX_UPLOAD_SIZE_MB * 1024 * 1024  # Convert MB to bytes

# Set up logging configuration
import logging
from logging.handlers import RotatingFileHandler

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOGS_DIR = os.path.join(BASE_DIR, 'logs')
if not os.path.exists(LOGS_DIR):
    os.makedirs(LOGS_DIR)

# Configure super detailed logging format with file and line numbers
detailed_formatter = logging.Formatter(
    '%(asctime)s - %(name)s - [%(levelname)s] - %(filename)s:%(lineno)d - %(funcName)s() - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

# Main application log (everything)
main_log_file = os.path.join(LOGS_DIR, 'app.log')
main_handler = RotatingFileHandler(main_log_file, maxBytes=10*1024*1024, backupCount=10)
main_handler.setFormatter(detailed_formatter)
main_handler.setLevel(logging.DEBUG)

# Email-specific log for debugging SMTP issues
email_log_file = os.path.join(LOGS_DIR, 'email.log')
email_handler = RotatingFileHandler(email_log_file, maxBytes=5*1024*1024, backupCount=5)
email_handler.setFormatter(detailed_formatter)
email_handler.setLevel(logging.DEBUG)

# Error-only log
error_log_file = os.path.join(LOGS_DIR, 'errors.log')
error_handler = RotatingFileHandler(error_log_file, maxBytes=5*1024*1024, backupCount=5)
error_handler.setFormatter(detailed_formatter)
error_handler.setLevel(logging.ERROR)

# Console handler (less verbose for readability)
console_handler = logging.StreamHandler()
console_formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s', datefmt='%H:%M:%S')
console_handler.setFormatter(console_formatter)
console_handler.setLevel(logging.INFO)

# Set up app logger
app.logger.setLevel(logging.DEBUG)
app.logger.addHandler(main_handler)
app.logger.addHandler(error_handler)
app.logger.addHandler(console_handler)

# Configure root logger
root_logger = logging.getLogger()
root_logger.setLevel(logging.DEBUG)
root_logger.addHandler(main_handler)
root_logger.addHandler(error_handler)

# Create email-specific logger
email_logger = logging.getLogger('email')
email_logger.setLevel(logging.DEBUG)
email_logger.addHandler(email_handler)
email_logger.addHandler(main_handler)
email_logger.addHandler(error_handler)

app.logger.info("="*80)
app.logger.info("=== APPLICATION STARTED ===")
app.logger.info(f"=== Python: {os.sys.version} ===")
app.logger.info(f"=== Working Directory: {BASE_DIR} ===")
app.logger.info(f"=== Email Enabled: {EMAIL_ENABLED} ===")
app.logger.info(f"=== Google Sheets Enabled: {GOOGLE_SHEETS_ENABLED} ===")
app.logger.info("="*80)

# Set up file upload configurations
UPLOAD_FOLDER = os.path.join(BASE_DIR, UPLOAD_FOLDER_NAME)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

# Initialize storage manager
from storage_manager import init_storage_manager
storage_manager = init_storage_manager(app, UPLOAD_FOLDER) if STORAGE_MANAGEMENT_ENABLED else None

CSV_FILE = os.path.join(BASE_DIR, USERS_CSV_FILENAME)  # CSV file to store user data
INSTRUMENT_FILE = os.path.join(BASE_DIR, INSTRUMENTS_CSV_FILENAME)  # CSV file to store instrument data
CHECKOUT_REQUESTS_FILE = os.path.join(BASE_DIR, CHECKOUT_REQUESTS_CSV_FILENAME)  # Local log for checkout approvals/denials
SIGNUP_CODES_FILE = os.path.join(BASE_DIR, 'signup_codes.csv')  # File to store active sign-up codes
CHECKOUT_HISTORY_FILE = os.path.join(BASE_DIR, CHECKOUT_HISTORY_FILENAME)  # History of all checkouts

# Ensure the upload folder exists
if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

# Timer for periodic backups
backup_timer = None

def schedule_backup():
    """Schedule the next periodic backup"""
    global backup_timer
    if GOOGLE_SHEETS_ENABLED and GOOGLE_SHEETS_BACKUP_MODE == 'timer':
        try:
            push_instruments_to_sheets()
            print(f"[Backup Timer] Backup completed at {datetime.now()}")
        except Exception as e:
            print(f"[Backup Timer] Error during scheduled backup: {e}")
        finally:
            # Schedule next backup
            backup_timer = threading.Timer(GOOGLE_SHEETS_BACKUP_INTERVAL, schedule_backup)
            backup_timer.daemon = True
            backup_timer.start()

def start_backup_timer():
    """Start the backup timer if in 'timer' mode"""
    global backup_timer
    if GOOGLE_SHEETS_ENABLED and GOOGLE_SHEETS_BACKUP_MODE == 'timer':
        backup_timer = threading.Timer(GOOGLE_SHEETS_BACKUP_INTERVAL, schedule_backup)
        backup_timer.daemon = True
        backup_timer.start()
        print(f"[Backup Timer] Started with interval of {GOOGLE_SHEETS_BACKUP_INTERVAL} seconds")



@app.context_processor
def inject_app_name():
    # Makes APP_NAME available in all templates
    return {'APP_NAME': APP_NAME, 'now': datetime.now()}

@app.template_filter('as_datetime')
def as_datetime(date_string):
    """Convert ISO format string to datetime object"""
    try:
        return datetime.fromisoformat(date_string)
    except (ValueError, TypeError):
        return None

# Helper function to check allowed file extensions
def allowed_file(filename):
    allowed = ALLOWED_EXTENSIONS
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in allowed

def validate_mime_type(file):
    """Validate file is actually an image"""
    if not SECURITY_VALIDATE_FILE_TYPES:
        return True  # Skip validation if disabled
    if not file:
        return False
    mime_type, _ = mimetypes.guess_type(file.filename)
    return mime_type and mime_type.startswith('image/')

# Helper function to validate email format
def is_valid_email(email):
    email_regex = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(email_regex, email) is not None

# Helper function to validate password strength
def is_valid_password(password):
    """Validate password has minimum requirements"""
    if not SECURITY_STRONG_PASSWORDS:
        # Legacy mode: only check minimum length
        if len(password) < 6:
            return False, "Password must be at least 6 characters"
        return True, "Valid"
    
    # Strong password mode
    if len(password) < SECURITY_PASSWORD_MIN_LENGTH:
        return False, f"Password must be at least {SECURITY_PASSWORD_MIN_LENGTH} characters"
    if SECURITY_PASSWORD_REQUIRE_UPPERCASE and not re.search(r'[A-Z]', password):
        return False, "Password must contain at least one uppercase letter"
    if SECURITY_PASSWORD_REQUIRE_LOWERCASE and not re.search(r'[a-z]', password):
        return False, "Password must contain at least one lowercase letter"
    if SECURITY_PASSWORD_REQUIRE_NUMBER and not re.search(r'[0-9]', password):
        return False, "Password must contain at least one number"
    return True, "Valid"

# Rate limiting decorator
def rate_limit(max_attempts=None, window_seconds=None):
    """Rate limit function calls"""
    if not SECURITY_RATE_LIMITING_ENABLED:
        # Rate limiting disabled, return passthrough decorator
        def decorator(f):
            return f
        return decorator
    
    # Use config values if not specified
    max_attempts = max_attempts or SECURITY_RATE_LIMIT_ATTEMPTS
    window_seconds = window_seconds or SECURITY_RATE_LIMIT_WINDOW
    
    attempts = {}
    
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            identifier = request.remote_addr
            now = time.time()
            
            # Clean old attempts
            if identifier in attempts:
                attempts[identifier] = [t for t in attempts[identifier] if now - t < window_seconds]
            else:
                attempts[identifier] = []
            
            # Check if exceeded
            if len(attempts[identifier]) >= max_attempts:
                flash('Too many attempts. Please try again later.', 'error')
                return render_template('login.html'), 429
            
            attempts[identifier].append(now)
            return f(*args, **kwargs)
        return wrapper
    return decorator

# Helper function to escape CSV values and prevent injection
def escape_csv_value(value):
    """Escape values for CSV to prevent injection attacks"""
    settings = load_feature_settings()
    if not settings.get('csv_formula_escaping_enabled', True):
        return str(value) if value is not None else ''  # No escaping if disabled
    
    if value is None:
        return ''
    value = str(value).strip()
    
    # Prevent CSV formula injection by escaping dangerous characters
    if value and value[0] in ['=', '+', '-', '@', '\t', '\r']:
        value = "'" + value  # Prepend single quote to neutralize formula
    
    if '"' in value or ',' in value or '\n' in value:
        return f'"{value.replace(chr(34), chr(34)+chr(34))}"'
    return value

# Feature settings management
FEATURE_SETTINGS_FILE = os.path.join(BASE_DIR, 'feature_settings.json')

def load_feature_settings():
    """Load feature toggle settings from JSON file"""
    try:
        if os.path.exists(FEATURE_SETTINGS_FILE):
            with open(FEATURE_SETTINGS_FILE, 'r') as f:
                return json.load(f)
    except Exception as e:
        app.logger.error(f"Error loading feature settings: {e}")
    # Return defaults if file doesn't exist or error
    return {
        'audit_logging_enabled': True,
        'csv_formula_escaping_enabled': True,
        'export_functionality_enabled': True,
        'activity_metrics_enabled': True,
        'confirmation_dialogs_enabled': True
    }

def save_feature_settings(settings):
    """Save feature toggle settings to JSON file"""
    try:
        with open(FEATURE_SETTINGS_FILE, 'w') as f:
            json.dump(settings, f, indent=2)
        return True
    except Exception as e:
        app.logger.error(f"Error saving feature settings: {e}")
        return False

# Audit logging
AUDIT_LOG_FILE = os.path.join(BASE_DIR, 'logs', 'audit.log')

def audit_log(action, details='', user_email=None):
    """Log admin actions to audit trail"""
    settings = load_feature_settings()
    if not settings.get('audit_logging_enabled', True):
        return
    
    if user_email is None:
        user_email = session.get('user_email', 'Unknown')
    
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    log_entry = f"[{timestamp}] USER: {user_email} | ACTION: {action} | DETAILS: {details}\n"
    
    try:
        os.makedirs(os.path.dirname(AUDIT_LOG_FILE), exist_ok=True)
        with open(AUDIT_LOG_FILE, 'a') as f:
            f.write(log_entry)
    except Exception as e:
        app.logger.error(f"Error writing to audit log: {e}")

# Helper function to check if a user exists by email
def user_exists(email):
    email = email.strip()
    if SECURITY_NORMALIZE_EMAILS:
        email = email.lower()
    try:
        with open(CSV_FILE, mode='r') as file:
            reader = csv.DictReader(file)
            for row in reader:
                if row:
                    row_email = row.get('email', '').strip()
                    if SECURITY_NORMALIZE_EMAILS:
                        row_email = row_email.lower()
                    if row_email == email:
                        return True
        return False
    except FileNotFoundError:
        return False

# Helper function to check if a user exists by full name
def user_exists_by_name(full_name):
    full_name = full_name.strip()
    try:
        with open(CSV_FILE, mode='r') as file:
            reader = csv.DictReader(file)
            for row in reader:
                if row:
                    user_full_name = f"{row.get('first_name', '')} {row.get('last_name', '')}".strip()
                    if user_full_name == full_name:
                        return True
        return False
    except FileNotFoundError:
        return False

# Helper function to register a new user
def register_user(first_name, last_name, email, password):
    first_name = escape_csv_value(first_name.strip())
    last_name = escape_csv_value(last_name.strip())
    email = escape_csv_value(email.strip())
    if SECURITY_NORMALIZE_EMAILS:
        email = email.lower()
    
    hashed_password = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt())
    with open(CSV_FILE, mode='a', newline='') as file:
        fieldnames = ['first_name', 'last_name', 'email', 'password']
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        if file.tell() == 0:
            writer.writeheader()  # Write header if file is empty
        writer.writerow({
            'first_name': first_name,
            'last_name': last_name,
            'email': email,
            'password': hashed_password.decode('utf-8')
        })

# Helper function to authenticate a user (checks hardcoded admin first, then users CSV)
def authenticate_user(email, password):
    email = email.strip()
    if SECURITY_NORMALIZE_EMAILS:
        email = email.lower()
    
    # Check hardcoded admin first
    admin_email = ADMIN_EMAIL
    if SECURITY_NORMALIZE_EMAILS:
        admin_email = admin_email.lower()
    
    if email == admin_email:
        if password == ADMIN_PASSWORD:
            return "Admin User"
    
    # Check regular users in CSV
    try:
        with open(CSV_FILE, mode='r') as file:
            reader = csv.DictReader(file)
            for row in reader:
                if row:
                    row_email = row.get('email', '').strip()
                    if SECURITY_NORMALIZE_EMAILS:
                        row_email = row_email.lower()
                    if row_email == email:
                        try:
                            if bcrypt.checkpw(password.encode('utf-8'), row['password'].encode('utf-8')):
                                return f"{row['first_name']} {row['last_name']}"
                        except Exception as e:
                            app.logger.error(f"Password check error: {e}")
                            continue
        return None
    except FileNotFoundError:
        return None

# Helper functions for sign-up code management
def _generate_signup_code():
    """Generate a random 6-character alphanumeric code"""
    import string
    chars = string.ascii_uppercase + string.digits
    return ''.join(secrets.choice(chars) for _ in range(6))

def create_signup_code():
    """Create a new sign-up code valid for SIGNUP_CODE_EXPIRATION_MINUTES"""
    code = _generate_signup_code()
    expires_at = (datetime.now() + timedelta(minutes=SIGNUP_CODE_EXPIRATION_MINUTES)).isoformat()
    
    fieldnames = ['code', 'expires_at', 'used', 'created_at']
    file_exists = os.path.exists(SIGNUP_CODES_FILE)
    
    with open(SIGNUP_CODES_FILE, mode='a', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not file_exists or os.path.getsize(SIGNUP_CODES_FILE) == 0:
            writer.writeheader()
        writer.writerow({
            'code': code,
            'expires_at': expires_at,
            'used': 'No',
            'created_at': datetime.now().isoformat(),
        })
    
    return code, expires_at

def validate_signup_code(code):
    """Check if a sign-up code is valid and unused"""
    try:
        with open(SIGNUP_CODES_FILE, mode='r', newline='') as f:
            reader = csv.DictReader(f)
            for row in reader:
                if row.get('code') == code:
                    if row.get('used', 'No').lower() == 'yes':
                        return False, "Code already used"
                    expires_at = datetime.fromisoformat(row.get('expires_at', ''))
                    if datetime.now() > expires_at:
                        return False, "Code expired"
                    return True, "Valid"
        return False, "Code not found"
    except FileNotFoundError:
        return False, "No codes generated yet"

def mark_signup_code_used(code):
    """Mark a sign-up code as used"""
    try:
        rows = []
        with open(SIGNUP_CODES_FILE, mode='r', newline='') as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames
            for row in reader:
                if row.get('code') == code:
                    row['used'] = 'Yes'
                rows.append(row)
        
        with open(SIGNUP_CODES_FILE, mode='w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
    except Exception as e:
        print(f"Error marking code as used: {e}")

def get_active_signup_codes():
    """Get all unused, non-expired signup codes"""
    codes = []
    try:
        with open(SIGNUP_CODES_FILE, mode='r', newline='') as f:
            reader = csv.DictReader(f)
            for row in reader:
                if row.get('used', 'No').lower() == 'no':
                    try:
                        expires_at = datetime.fromisoformat(row.get('expires_at', ''))
                        if datetime.now() <= expires_at:
                            codes.append({
                                'code': row.get('code'),
                                'expires_at': row.get('expires_at'),
                                'created_at': row.get('created_at'),
                            })
                    except ValueError:
                        pass
    except FileNotFoundError:
        pass
    return codes


# Email notification helpers
def get_all_admin_emails():
    """Get list of all admin emails (hardcoded admin + all users in CSV)"""
    emails = [ADMIN_EMAIL]
    try:
        with open(CSV_FILE, mode='r', newline='') as f:
            reader = csv.DictReader(f)
            for row in reader:
                email = row.get('email', '').strip()
                if email and email not in emails:
                    emails.append(email)
    except FileNotFoundError:
        pass
    return emails


def send_checkout_notification(request_data):
    """Send email notification to all admins about a new checkout request"""
    email_logger = logging.getLogger('email')
    email_logger.info("="*60)
    email_logger.info("SENDING ADMIN NOTIFICATION EMAIL")
    email_logger.info("="*60)
    
    if not EMAIL_ENABLED:
        email_logger.warning("Email notifications disabled in config")
        return False
    
    try:
        import smtplib
        from email.mime.text import MIMEText
        from email.mime.multipart import MIMEMultipart
        
        email_logger.debug("Getting admin emails...")
        admin_emails = get_all_admin_emails()
        if not admin_emails:
            email_logger.error("No admin emails found")
            return False
        
        email_logger.info(f"Target admin emails: {admin_emails}")
        
        # Build email content
        student_name = request_data.get('student_name', 'Unknown')
        instrument_brand = request_data.get('instrument_brand', 'N/A')
        instrument_type = request_data.get('instrument_type', 'N/A')
        uuid = request_data.get('uuid', 'N/A')
        checkout_term = request_data.get('checkout_term', 'N/A')
        grad_year = request_data.get('grad_year', 'N/A')
        student_id = request_data.get('student_id', 'N/A')
        
        subject = f"New Checkout Request: {student_name} - {instrument_brand} {instrument_type}"
        email_logger.debug(f"Email subject: {subject}")
        
        body = f"""
A new instrument checkout request has been submitted and requires your approval.

STUDENT INFORMATION:
- Name: {student_name}
- Student ID: {student_id}
- Graduation Year: {grad_year}
- Checkout Term: {checkout_term}

INSTRUMENT REQUESTED:
- Make: {instrument_brand}
- Model: {instrument_type}
- UUID/Barcode: {uuid}

Please log in to the Instrument Tracking System to approve or deny this request:
http://127.0.0.1:5000/checkout_requests

This is an automated notification from {APP_NAME}.
"""
        
        # Create message
        msg = MIMEMultipart()
        msg['From'] = EMAIL_ADDRESS
        msg['To'] = ', '.join(admin_emails)
        msg['Subject'] = subject
        msg.attach(MIMEText(body, 'plain'))
        
        # Send email with detailed logging
        email_logger.info(f"Connecting to SMTP server: {EMAIL_HOST}:{EMAIL_PORT}")
        email_logger.debug(f"Using email address: {EMAIL_ADDRESS}")
        email_logger.debug(f"Password length: {len(EMAIL_PASSWORD)} characters")
        
        with smtplib.SMTP(EMAIL_HOST, EMAIL_PORT, timeout=30) as server:
            email_logger.debug("SMTP connection established")
            email_logger.debug("Starting TLS encryption...")
            server.starttls()
            email_logger.debug("TLS encryption enabled")
            
            email_logger.debug(f"Attempting login as: {EMAIL_ADDRESS}")
            email_logger.debug(f"Password: {'*' * len(EMAIL_PASSWORD)}")
            server.login(EMAIL_ADDRESS, EMAIL_PASSWORD)
            email_logger.info("SMTP authentication successful!")
            
            email_logger.debug("Sending message...")
            server.send_message(msg)
            email_logger.info("Message sent successfully!")
        
        email_logger.info(f"✓ Email notification sent to {len(admin_emails)} admin(s): {admin_emails}")
        email_logger.info("="*60)
        return True
    
    except Exception as e:
        email_logger.error("="*60)
        email_logger.error(f"FAILED TO SEND ADMIN NOTIFICATION")
        email_logger.error(f"Error type: {type(e).__name__}")
        email_logger.error(f"Error message: {e}")
        email_logger.error(f"SMTP server: {EMAIL_HOST}:{EMAIL_PORT}")
        email_logger.error(f"From address: {EMAIL_ADDRESS}")
        email_logger.error(f"To addresses: {admin_emails if 'admin_emails' in locals() else 'N/A'}")
        email_logger.error("="*60, exc_info=True)
        return False


def mark_request_emailed(row_number):
    """Track that email notification has been sent for a request"""
    fieldnames = ['row_number', 'emailed_at']
    emailed_file = os.path.join(BASE_DIR, 'emailed_requests.csv')
    file_exists = os.path.exists(emailed_file)
    
    with open(emailed_file, mode='a', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not file_exists or os.path.getsize(emailed_file) == 0:
            writer.writeheader()
        writer.writerow({
            'row_number': row_number,
            'emailed_at': datetime.now().isoformat(),
        })


def was_request_emailed(row_number):
    """Check if email was already sent for a request"""
    emailed_file = os.path.join(BASE_DIR, 'emailed_requests.csv')
    try:
        with open(emailed_file, mode='r', newline='') as f:
            reader = csv.DictReader(f)
            for row in reader:
                if str(row.get('row_number')) == str(row_number):
                    return True
    except FileNotFoundError:
        pass
    return False


# Checkout history tracking
def add_checkout_to_history(instrument_uuid, student_name, student_email, student_id, grad_year, 
                            checkout_term, condition_images, action_type='checkout', admin_notes='',
                            storage_location='unknown', local_image_paths='', cloud_file_ids=''):
    """
    Log a checkout event to history with storage metadata
    
    Args:
        instrument_uuid: Instrument unique identifier
        student_name: Student name
        student_email: Student email
        student_id: Student ID
        grad_year: Graduation year
        checkout_term: Term/semester
        condition_images: Original Drive URLs or image references
        action_type: 'checkout' or 'check_in'
        admin_notes: Admin comments
        storage_location: Where images are stored: 'cloud', 'local', or 'both'
        local_image_paths: Comma-separated local file paths
        cloud_file_ids: Comma-separated Drive file IDs
    """
    fieldnames = ['timestamp', 'instrument_uuid', 'student_name', 'student_email', 'student_id', 
                  'grad_year', 'checkout_term', 'condition_images', 'action_type', 'admin_notes',
                  'storage_location', 'local_image_paths', 'cloud_file_ids']
    file_exists = os.path.exists(CHECKOUT_HISTORY_FILE)
    
    with open(CHECKOUT_HISTORY_FILE, mode='a', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not file_exists or os.path.getsize(CHECKOUT_HISTORY_FILE) == 0:
            writer.writeheader()
        writer.writerow({
            'timestamp': datetime.now().isoformat(),
            'instrument_uuid': instrument_uuid,
            'student_name': student_name,
            'student_email': student_email,
            'student_id': student_id,
            'grad_year': grad_year,
            'checkout_term': checkout_term,
            'condition_images': condition_images,
            'action_type': action_type,
            'admin_notes': admin_notes,
            'storage_location': storage_location,
            'local_image_paths': local_image_paths,
            'cloud_file_ids': cloud_file_ids,
        })


def get_instrument_history(instrument_uuid):
    """Get checkout history for a specific instrument"""
    history = []
    try:
        with open(CHECKOUT_HISTORY_FILE, mode='r', newline='') as f:
            reader = csv.DictReader(f)
            for row in reader:
                if row.get('instrument_uuid') == instrument_uuid:
                    history.append(row)
    except FileNotFoundError:
        pass
    return history


def send_student_notification(student_email, student_name, instrument_info, status, reason=''):
    """Send email to student about their checkout request status"""
    email_logger = logging.getLogger('email')
    email_logger.info("="*60)
    email_logger.info(f"SENDING STUDENT NOTIFICATION EMAIL ({status.upper()})")
    email_logger.info("="*60)
    
    if not EMAIL_ENABLED:
        email_logger.warning("Email notifications disabled in config")
        return False
    
    if not student_email:
        email_logger.warning(f"No email provided for student {student_name}")
        return False
    
    try:
        import smtplib
        from email.mime.text import MIMEText
        from email.mime.multipart import MIMEMultipart
        
        email_logger.info(f"Target student: {student_name} <{student_email}>")
        email_logger.debug(f"Status: {status}")
        if reason:
            email_logger.debug(f"Reason: {reason}")
        
        instrument_brand = instrument_info.get('brand', 'N/A')
        instrument_type = instrument_info.get('type', 'N/A')
        uuid = instrument_info.get('uuid', 'N/A')
        
        if status == 'approved':
            subject = f"✓ Checkout Request Approved - {instrument_brand} {instrument_type}"
            body = f"""
Hello {student_name},

Good news! Your instrument checkout request has been APPROVED.

INSTRUMENT DETAILS:
- Make: {instrument_brand}
- Model: {instrument_type}
- UUID/Barcode: {uuid}

You may pick up your instrument from the music department. Please bring your student ID.

Thank you,
{APP_NAME}
"""
        else:  # denied
            subject = f"✗ Checkout Request Denied - {instrument_brand} {instrument_type}"
            body = f"""
Hello {student_name},

We're sorry, but your instrument checkout request has been DENIED.

INSTRUMENT REQUESTED:
- Make: {instrument_brand}
- Model: {instrument_type}
- UUID/Barcode: {uuid}

REASON: {reason if reason else 'Not specified'}

If you have questions, please contact the music department.

Thank you,
{APP_NAME}
"""
        
        email_logger.debug(f"Email subject: {subject}")
        
        msg = MIMEMultipart()
        msg['From'] = EMAIL_ADDRESS
        msg['To'] = student_email
        msg['Subject'] = subject
        msg.attach(MIMEText(body, 'plain'))
        
        email_logger.info(f"Connecting to SMTP server: {EMAIL_HOST}:{EMAIL_PORT}")
        email_logger.debug(f"Using email address: {EMAIL_ADDRESS}")
        
        with smtplib.SMTP(EMAIL_HOST, EMAIL_PORT, timeout=30) as server:
            email_logger.debug("SMTP connection established")
            email_logger.debug("Starting TLS encryption...")
            server.starttls()
            email_logger.debug("TLS encryption enabled")
            
            email_logger.debug(f"Attempting login as: {EMAIL_ADDRESS}")
            server.login(EMAIL_ADDRESS, EMAIL_PASSWORD)
            email_logger.info("SMTP authentication successful!")
            
            email_logger.debug("Sending message...")
            server.send_message(msg)
            email_logger.info("Message sent successfully!")
        
        email_logger.info(f"✓ Student notification sent to {student_email} ({status})")
        email_logger.info("="*60)
        return True
    
    except Exception as e:
        email_logger.error("="*60)
        email_logger.error(f"FAILED TO SEND STUDENT NOTIFICATION")
        email_logger.error(f"Error type: {type(e).__name__}")
        email_logger.error(f"Error message: {e}")
        email_logger.error(f"SMTP server: {EMAIL_HOST}:{EMAIL_PORT}")
        email_logger.error(f"From address: {EMAIL_ADDRESS}")
        email_logger.error(f"To address: {student_email}")
        email_logger.error(f"Student: {student_name}")
        email_logger.error("="*60, exc_info=True)


# Helper function to get unique values from the instrument CSV for dropdowns
def get_dropdown_values():
    """Get unique dropdown values with optional case-insensitive deduplication"""
    if not SECURITY_DEDUPLICATE_DROPDOWNS:
        # Simple mode: return all unique values case-sensitively
        brands = set()
        types = set()
        conditions = set()
        try:
            with open(INSTRUMENT_FILE, mode='r') as file:
                reader = csv.DictReader(file)
                for row in reader:
                    if row:
                        brand = row.get('brand', '').strip()
                        if brand:
                            brands.add(brand)
                        itype = row.get('instrument_type', '').strip()
                        if itype:
                            types.add(itype)
                        cond = row.get('condition', '').strip()
                        if cond:
                            conditions.add(cond)
        except FileNotFoundError:
            pass
        return sorted(brands), sorted(types), sorted(conditions)
    
    # Case-insensitive deduplication mode
    brands = {}
    types = {}
    conditions = {}
    try:
        with open(INSTRUMENT_FILE, mode='r') as file:
            reader = csv.DictReader(file)
            for row in reader:
                if row:
                    # Store original case but deduplicate on lowercase
                    brand = row.get('brand', '').strip()
                    if brand:
                        brands[brand.lower()] = brand
                    
                    itype = row.get('instrument_type', '').strip()
                    if itype:
                        types[itype.lower()] = itype
                    
                    cond = row.get('condition', '').strip()
                    if cond:
                        conditions[cond.lower()] = cond
    except FileNotFoundError:
        pass  # If file doesn't exist yet, it's fine; dropdowns will be empty
    
    return sorted(brands.values()), sorted(types.values()), sorted(conditions.values())


# Google Sheets helper functions
def push_instruments_to_sheets():
    """Push instruments CSV to Google Sheets backup"""
    if not GOOGLE_SHEETS_ENABLED:
        return False
    
    try:
        import gspread
        from google.oauth2.service_account import Credentials
        
        scopes = ["https://www.googleapis.com/auth/spreadsheets"]
        creds = Credentials.from_service_account_file(
            GOOGLE_SHEETS_CREDENTIALS_FILE,
            scopes=scopes,
        )
        client = gspread.authorize(creds)
        sheet = client.open_by_key(GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID)
        ws = sheet.worksheet(GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME)
        
        # Read CSV and convert to list of lists
        rows = []
        with open(INSTRUMENT_FILE, mode='r', newline='') as f:
            reader = csv.reader(f)
            rows = list(reader)
        
        # Clear and write
        ws.clear()
        if rows:
            ws.update('A1', rows)
        
        print(f"✓ Instruments pushed to Google Sheets")
        return True
    except Exception as e:
        print(f"✗ Error pushing to Google Sheets: {e}")
        return False


def pull_instruments_from_sheets():
    """Pull instruments data from Google Sheets backup"""
    if not GOOGLE_SHEETS_ENABLED:
        return False
    
    try:
        import gspread
        from google.oauth2.service_account import Credentials
        
        scopes = ["https://www.googleapis.com/auth/spreadsheets"]
        creds = Credentials.from_service_account_file(
            GOOGLE_SHEETS_CREDENTIALS_FILE,
            scopes=scopes,
        )
        client = gspread.authorize(creds)
        sheet = client.open_by_key(GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID)
        ws = sheet.worksheet(GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME)
        
        # Get all values
        all_values = ws.get_all_values()
        
        # Write back to CSV
        with open(INSTRUMENT_FILE, mode='w', newline='') as f:
            writer = csv.writer(f)
            writer.writerows(all_values)
        
        print(f"✓ Instruments restored from Google Sheets")
        return True
    except Exception as e:
        print(f"✗ Error pulling from Google Sheets: {e}")
        return False


# Checkout request helpers (Google Form responses)
def _load_checkout_statuses():
    """Load processed checkout statuses keyed by row_number"""
    statuses = {}
    try:
        with open(CHECKOUT_REQUESTS_FILE, mode='r', newline='') as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    row_num = int(row.get('row_number', '').strip())
                except (TypeError, ValueError):
                    continue
                statuses[row_num] = row
    except FileNotFoundError:
        pass
    return statuses


def _save_checkout_status(row_number, status, comment=''):
    """Persist approval/denial to local log so we don't reprocess rows"""
    fieldnames = ['row_number', 'status', 'comment', 'processed_at']
    processed_at = datetime.now().isoformat()
    file_exists = os.path.exists(CHECKOUT_REQUESTS_FILE)

    with open(CHECKOUT_REQUESTS_FILE, mode='a', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not file_exists or os.path.getsize(CHECKOUT_REQUESTS_FILE) == 0:
            writer.writeheader()
        writer.writerow({
            'row_number': row_number,
            'status': status,
            'comment': comment,
            'processed_at': processed_at,
        })


def _map_checkout_fields(header, row_values):
    """Map raw row values to normalized fields using header names (case-insensitive)"""
    header_map = {header[i].strip().lower(): i for i in range(len(header))}

    def pick(*keys):
        for key in keys:
            idx = header_map.get(key.lower())
            if idx is not None and idx < len(row_values):
                return row_values[idx].strip()
        return ''

    # Try to extract images - look at all columns for Drive URLs as fallback
    condition_images = pick('condition images', 'instrument condition images', 'images', 'photos', 'attachments', 'upload')
    
    # If still no images found, scan all columns for Drive URLs (last column often has file uploads)
    if not condition_images:
        for i in range(len(row_values) - 1, -1, -1):  # Start from last column
            val = row_values[i].strip() if i < len(row_values) else ''
            if 'drive.google.com' in val.lower():
                condition_images = val
                break

    return {
        'timestamp': pick('timestamp'),
        'uuid': pick('instrument uuid (barcode)', 'instrument uuid', 'barcode', 'uuid'),
        'student_name': pick('full name', 'student name', 'name'),
        'student_email': pick('email address', 'email', 'student email'),
        'student_id': pick('student id number', 'student id', 'id'),
        'grad_year': pick('student year of graduation (full year)', 'graduation year', 'grad year', 'graduation'),
        'checkout_term': pick('checkout term', 'term', 'checkout period'),
        'condition_images': condition_images,
    }


def get_checkout_requests(include_processed=False):
    """Fetch checkout requests from Google Form responses sheet with instrument details"""
    if not GOOGLE_SHEETS_ENABLED:
        return []

    try:
        import gspread
        from google.oauth2.service_account import Credentials

        scopes = ["https://www.googleapis.com/auth/spreadsheets"]
        creds = Credentials.from_service_account_file(
            GOOGLE_SHEETS_CREDENTIALS_FILE,
            scopes=scopes,
        )
        client = gspread.authorize(creds)
        sheet = client.open_by_key(GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID)
        ws = sheet.worksheet(GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME)

        all_values = ws.get_all_values()
        if not all_values:
            return []

        header = all_values[0]
        statuses = _load_checkout_statuses()
        
        # Load instruments for enrichment - keyed by UUID
        instruments_list = get_instruments()
        instruments_by_uuid = {i.get('uuid'): i for i in instruments_list}
        
        requests = []

        for idx, row in enumerate(all_values[1:], start=2):  # start=2 accounts for header row
            mapped = _map_checkout_fields(header, row)
            status = statuses.get(idx, {}).get('status', 'pending')
            if not include_processed and status != 'pending':
                continue
            
            # Enrich with instrument details
            uuid = mapped.get('uuid', '')
            instrument = instruments_by_uuid.get(uuid, {})
            
            requests.append({
                'row_number': idx,
                'status': status,
                **mapped,
                'instrument_brand': instrument.get('brand', 'N/A'),
                'instrument_type': instrument.get('instrument_type', 'N/A'),
                'instrument_condition': instrument.get('condition', 'N/A'),
                'instrument_images': instrument.get('images', ''),
                'instrument_uuid': instrument.get('uuid', ''),
                'instrument_found': bool(instrument),
            })
        return requests
    except Exception as e:
        print(f"✗ Error fetching checkout requests: {e}")
        return []


def get_checkout_request(row_number):
    """Fetch a single checkout request by sheet row number"""
    if not GOOGLE_SHEETS_ENABLED:
        return None

    try:
        import gspread
        from google.oauth2.service_account import Credentials

        scopes = ["https://www.googleapis.com/auth/spreadsheets"]
        creds = Credentials.from_service_account_file(
            GOOGLE_SHEETS_CREDENTIALS_FILE,
            scopes=scopes,
        )
        client = gspread.authorize(creds)
        sheet = client.open_by_key(GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID)
        ws = sheet.worksheet(GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME)

        header = ws.row_values(1)
        row_values = ws.row_values(row_number)
        if not row_values:
            return None

        mapped = _map_checkout_fields(header, row_values)
        statuses = _load_checkout_statuses()
        mapped['status'] = statuses.get(row_number, {}).get('status', 'pending')
        mapped['row_number'] = row_number
        return mapped
    except Exception as e:
        print(f"✗ Error fetching checkout row {row_number}: {e}")
        return None


# Global check for authentication and redirect logic before every request
@app.before_request
def check_user_authentication():
    # Allow access to these routes without authentication (public routes)
    allowed_routes = ['login', 'signup', 'static', 'index', 'public_catalog', 'catalog']
    # Check if user is already logged in via session or cookie
    if 'user' not in session:
        user = request.cookies.get('user')
        if user:
            # Verify user still exists in the system before setting session
            if not user_exists_by_name(user):
                response = make_response(redirect(url_for('login')))
                response.set_cookie('user', '', expires=0)  # Clear the invalid cookie
                return response
            session['user'] = user  # Automatically log the user in using the cookie
        elif request.endpoint not in allowed_routes:
            # Redirect to login if not authenticated and trying to access a restricted route
            return redirect(url_for('login'))

# ============================================
# IMAGE SERVING ROUTES
# ============================================

@app.route('/api/images/thumbnail/<path:filename>')
def serve_thumbnail(filename):
    """Serve compressed thumbnail image from local storage"""
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    
    try:
        # Prevent directory traversal attacks
        filename = os.path.basename(filename)
        image_path = os.path.join(UPLOAD_FOLDER, 'compressed', filename)
        
        if not os.path.exists(image_path):
            return jsonify({'error': 'Image not found'}), 404
        
        return send_file(image_path, mimetype='image/jpeg')
    except Exception as e:
        app.logger.error(f"Error serving thumbnail: {e}")
        return jsonify({'error': 'Error serving image'}), 500


@app.route('/api/images/fullres/<file_id>')
def serve_fullres(file_id):
    """Download and serve full-resolution image from Google Drive"""
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    
    if not GOOGLE_SHEETS_ENABLED or not storage_manager:
        return jsonify({'error': 'Storage service unavailable'}), 503
    
    try:
        # Download from Drive temporarily
        temp_path = os.path.join(UPLOAD_FOLDER, 'full', f"temp_{file_id}.jpg")
        
        if storage_manager.download_from_drive(file_id, Path(temp_path)):
            response = send_file(temp_path, mimetype='image/jpeg')
            
            # Schedule temp file cleanup after response
            @response.call_on_close
            def cleanup():
                try:
                    if os.path.exists(temp_path):
                        os.remove(temp_path)
                except Exception as e:
                    app.logger.error(f"Error cleaning up temp file: {e}")
            
            return response
        else:
            return jsonify({'error': 'Failed to download from Drive'}), 500
            
    except Exception as e:
        app.logger.error(f"Error serving full-resolution image: {e}")
        return jsonify({'error': 'Error serving image'}), 500


# ============================================
# PUBLIC ROUTES (No Authentication Required)
# ============================================

@app.route('/')
def index():
    """Public landing page"""
    # Redirect to login if landing page is disabled
    if not LANDING_PAGE_ENABLED:
        return redirect(url_for('login'))
    
    instruments = get_instruments()
    total_instruments = len(instruments)
    available_instruments = len([i for i in instruments if i.get('checked_out') != 'Yes'])
    checked_out_instruments = total_instruments - available_instruments
    
    return render_template('public_landing.html', 
                         total_instruments=total_instruments,
                         available_instruments=available_instruments,
                         checked_out_instruments=checked_out_instruments,
                         config=app.config)

@app.route('/catalog')
def public_catalog():
    """Public catalog page - shows limited instrument info (no student data, notes, or images)"""
    # Redirect to login if public catalog is disabled
    if not PUBLIC_CATALOG_ENABLED:
        return redirect(url_for('login'))
    
    instruments = get_instruments()
    
    # Get unique instrument types for filter dropdown
    instrument_types = sorted(list(set(i.get('instrument_type', '') for i in instruments if i.get('instrument_type'))))
    
    return render_template('public_catalog.html', 
                         instruments=instruments,
                         instrument_types=instrument_types,
                         config=app.config)

# ============================================
# AUTHENTICATION ROUTES
# ============================================

@app.route('/login', methods=['GET', 'POST'])
@rate_limit(max_attempts=20, window_seconds=300)  # 20 attempts per 5 minutes
def login():
    if 'user' in session:
        return redirect(url_for('admin_dashboard'))  # Redirect to admin dashboard if already logged in

    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        
        if not email or not password:
            flash('Email and password are required.', 'error')
            return render_template('login.html', config=app.config)
        
        remember_me = 'remember_me' in request.form  # Check if 'Remember Me' checkbox is checked

        # Authenticate the user
        user = authenticate_user(email, password)
        if user:
            session['user'] = user
            session.permanent = remember_me
            if remember_me:
                app.permanent_session_lifetime = timedelta(days=30)
            response = make_response(redirect(url_for('admin_dashboard')))

            if remember_me:
                # Set a cookie to remember the user for 30 days
                response.set_cookie('user', user, max_age=30*24*60*60, secure=True, httponly=True, samesite='Lax')

            return response
        else:
            flash('Invalid credentials. Please try again.', 'error')

    return render_template('login.html', config=app.config)

# Route for the sign-up page
@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if 'user' in session:
        return redirect(url_for('home'))  # Redirect to home if already logged in

    if request.method == 'POST':
        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        signup_code = request.form.get('signup_code', '').strip()

        # Validate required fields
        if not all([first_name, last_name, email, password]):
            flash('All fields are required!', 'error')
            return render_template('signup.html')

        # Validate names
        if not re.match(r'^[a-zA-Z\s\'-]{1,50}$', first_name):
            flash('First name contains invalid characters!', 'error')
            return render_template('signup.html')
        
        if not re.match(r'^[a-zA-Z\s\'-]{1,50}$', last_name):
            flash('Last name contains invalid characters!', 'error')
            return render_template('signup.html')

        # Validate email format
        if not is_valid_email(email):
            flash('Invalid email format!', 'error')
            return render_template('signup.html')

        # Validate password strength
        valid, message = is_valid_password(password)
        if not valid:
            flash(f'Password requirement: {message}', 'error')
            return render_template('signup.html')

        # Validate sign-up code
        is_valid_code, code_message = validate_signup_code(signup_code)
        if not is_valid_code:
            flash(f'Invalid sign-up code: {code_message}', 'error')
            return render_template('signup.html')

        # Check if user already exists
        if user_exists(email):
            flash('User already exists with this email!', 'error')
        else:
            # Register the user
            register_user(first_name, last_name, email, password)
            # Mark the code as used
            mark_signup_code_used(signup_code)
            flash('Registration successful! Please log in.', 'success')
            return redirect(url_for('login'))

    return render_template('signup.html', config=app.config)

# ============================================
# ADMIN ROUTES (Authentication Required)
# ============================================

@app.route('/admin')
def admin_dashboard():
    """Admin dashboard - replaces old home page"""
    if 'user' not in session:
        return redirect(url_for('login'))
    
    # Add storage info to dashboard
    storage_info = None
    if STORAGE_MANAGEMENT_ENABLED and storage_manager:
        try:
            storage_info = storage_manager.get_storage_summary()
        except Exception as e:
            app.logger.error(f"Error getting storage info: {e}")
    
    return render_template('admin_dashboard.html', 
                         user=session['user'], 
                         config=app.config,
                         storage_info=storage_info)

@app.route('/api/storage-info')
def api_storage_info():
    """API endpoint for storage information"""
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    
    if not STORAGE_MANAGEMENT_ENABLED or not storage_manager:
        return jsonify({'error': 'Storage management disabled'}), 503
    
    try:
        summary = storage_manager.get_storage_summary()
        return jsonify(summary)
    except Exception as e:
        app.logger.error(f"Error getting storage info: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/home')
def home():
    """Backward compatibility - redirect to admin dashboard"""
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/check-in')
def admin_checkin():
    """Admin check-in page for returning instruments"""
    if 'user' not in session:
        return redirect(url_for('login'))
    
    instruments = get_instruments()
    
    # Count checked out instruments
    checked_out_count = sum(1 for i in instruments if i.get('checked_out') == 'Yes')
    
    # Count graduating students (2026)
    graduating_count = sum(1 for i in instruments if i.get('checked_out') == 'Yes' and i.get('grad_year') == '2026')
    
    return render_template('admin_checkin.html', 
                         instruments=instruments,
                         checked_out_count=checked_out_count,
                         graduating_count=graduating_count,
                         user=session['user'],
                         config=app.config)

@app.route('/admin/check-in-instrument', methods=['POST'])
def check_in_instrument():
    """Check in a single instrument"""
    if 'user' not in session:
        return jsonify({'success': False, 'error': 'Unauthorized'}), 401
    
    try:
        data = request.get_json()
        uuid = data.get('uuid')
        
        if not uuid:
            return jsonify({'success': False, 'error': 'UUID required'})
        
        # Read instruments
        instruments = []
        with open(INSTRUMENTS_CSV_FILENAME, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            instruments = list(reader)
        
        # Find and update the instrument
        found = False
        for instrument in instruments:
            if instrument['uuid'] == uuid:
                # Add to checkout history
                add_checkout_to_history(
                    instrument_uuid=uuid,
                    student_name=instrument.get('student_name', 'Unknown'),
                    student_email='',
                    student_id=instrument.get('student_id', ''),
                    grad_year=instrument.get('grad_year', ''),
                    checkout_term='',
                    condition_images='',
                    action_type='check_in',
                    admin_notes=f"Checked in by {session['user']}"
                )
                
                # Clear checkout fields
                instrument['checked_out'] = 'No'
                instrument['student_name'] = ''
                instrument['student_id'] = ''
                instrument['grad_year'] = ''
                instrument['location'] = ''
                found = True
                break
        
        if not found:
            return jsonify({'success': False, 'error': 'Instrument not found'})
        
        # Write back to CSV
        with open(INSTRUMENTS_CSV_FILENAME, 'w', newline='', encoding='utf-8') as f:
            fieldnames = ['brand', 'instrument_type', 'serial_number', 'uuid', 'condition', 
                         'checked_out', 'location', 'student_name', 'grad_year', 'student_id', 'notes', 'images']
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(instruments)
        
        app.logger.info(f"Instrument {uuid} checked in by {session['user']}")
        return jsonify({'success': True})
        
    except Exception as e:
        app.logger.error(f"Error checking in instrument: {str(e)}")
        return jsonify({'success': False, 'error': str(e)})

@app.route('/admin/bulk-check-in', methods=['POST'])
def bulk_check_in():
    """Check in multiple instruments at once"""
    if 'user' not in session:
        return jsonify({'success': False, 'error': 'Unauthorized'}), 401
    
    try:
        data = request.get_json()
        uuids = data.get('uuids', [])
        
        if not uuids:
            return jsonify({'success': False, 'error': 'No UUIDs provided'})
        
        # Read instruments
        instruments = []
        with open(INSTRUMENTS_CSV_FILENAME, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            instruments = list(reader)
        
        # Check in each instrument
        checked_in_count = 0
        for instrument in instruments:
            if instrument['uuid'] in uuids:
                # Add to checkout history
                add_checkout_to_history(
                    instrument_uuid=instrument['uuid'],
                    student_name=instrument.get('student_name', 'Unknown'),
                    student_email='',
                    student_id=instrument.get('student_id', ''),
                    grad_year=instrument.get('grad_year', ''),
                    checkout_term='',
                    condition_images='',
                    action_type='check_in',
                    admin_notes=f"Bulk check-in by {session['user']}"
                )
                
                # Clear checkout fields
                instrument['checked_out'] = 'No'
                instrument['student_name'] = ''
                instrument['student_id'] = ''
                instrument['grad_year'] = ''
                instrument['location'] = ''
                checked_in_count += 1
        
        # Write back to CSV
        with open(INSTRUMENTS_CSV_FILENAME, 'w', newline='', encoding='utf-8') as f:
            fieldnames = ['brand', 'instrument_type', 'serial_number', 'uuid', 'condition', 
                         'checked_out', 'location', 'student_name', 'grad_year', 'student_id', 'notes', 'images']
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(instruments)
        
        app.logger.info(f"Bulk checked in {checked_in_count} instruments by {session['user']}")
        return jsonify({'success': True, 'count': checked_in_count})
        
    except Exception as e:
        app.logger.error(f"Error bulk checking in instruments: {str(e)}")
        return jsonify({'success': False, 'error': str(e)})

@app.route('/admin/settings', methods=['GET', 'POST'])
def admin_settings():
    """Admin settings page with toggleable security features"""
    if 'user' not in session:
        return redirect(url_for('login'))
    
    if request.method == 'POST':
        # Handle feature settings (stored in JSON)
        feature_settings_fields = [
            'audit_logging_enabled',
            'csv_formula_escaping_enabled',
            'export_functionality_enabled',
            'activity_metrics_enabled',
            'confirmation_dialogs_enabled'
        ]
        
        # Update feature settings
        new_feature_settings = {}
        for field in feature_settings_fields:
            new_feature_settings[field] = field in request.form
        
        if save_feature_settings(new_feature_settings):
            audit_log('SETTINGS_UPDATE', f'Updated feature settings: {new_feature_settings}')
        
        # Update config.py with new settings
        try:
            config_path = os.path.join(BASE_DIR, 'config.py')
            
            # Read current config file
            with open(config_path, 'r') as f:
                config_content = f.read()
            
            # Update boolean settings based on checkboxes
            settings_to_update = {
                'SECURITY_RATE_LIMITING_ENABLED': 'SECURITY_RATE_LIMITING_ENABLED' in request.form,
                'SECURITY_STRONG_PASSWORDS': 'SECURITY_STRONG_PASSWORDS' in request.form,
                'SECURITY_CSV_ESCAPING': 'SECURITY_CSV_ESCAPING' in request.form,
                'SECURITY_INPUT_VALIDATION': 'SECURITY_INPUT_VALIDATION' in request.form,
                'SECURITY_VALIDATE_FILE_TYPES': 'SECURITY_VALIDATE_FILE_TYPES' in request.form,
                'SECURITY_SECURE_SESSIONS': 'SECURITY_SECURE_SESSIONS' in request.form,
                'SECURITY_NORMALIZE_EMAILS': 'SECURITY_NORMALIZE_EMAILS' in request.form,
                'SECURITY_DEDUPLICATE_DROPDOWNS': 'SECURITY_DEDUPLICATE_DROPDOWNS' in request.form,
                'GOOGLE_SHEETS_ENABLED': 'GOOGLE_SHEETS_ENABLED' in request.form,
                'EMAIL_ENABLED': 'EMAIL_ENABLED' in request.form,
            }
            
            # Update each setting in the config file
            for setting_name, setting_value in settings_to_update.items():
                # Use regex to find and replace the setting
                pattern = rf'^{setting_name}\s*=\s*(True|False)'
                replacement = f'{setting_name} = {setting_value}'
                config_content = re.sub(pattern, replacement, config_content, flags=re.MULTILINE)
            
            # Write updated config back to file
            with open(config_path, 'w') as f:
                f.write(config_content)
            
            flash('Settings saved successfully! Please restart the application for changes to take effect.', 'success')
            return redirect(url_for('admin_settings'))
            
        except Exception as e:
            app.logger.error(f"Error saving settings: {str(e)}")
            flash(f'Error saving settings: {str(e)}', 'error')
            return redirect(url_for('admin_settings'))
    
    # GET request - show current settings
    import config as current_config
    feature_settings = load_feature_settings()
    
    # Load audit log (last 50 entries)
    audit_entries = []
    if os.path.exists(AUDIT_LOG_FILE):
        try:
            with open(AUDIT_LOG_FILE, 'r') as f:
                audit_entries = f.readlines()[-50:]
                audit_entries.reverse()  # Newest first
        except Exception as e:
            app.logger.error(f"Error reading audit log: {e}")
    
    return render_template('admin_settings.html', 
                         current_settings=current_config,
                         feature_settings=feature_settings,
                         audit_entries=audit_entries,
                         config=app.config)

@app.route('/admin/user-management')
def admin_user_management():
    """User management page"""
    if 'user' not in session:
        return redirect(url_for('login'))
    return render_template('user_menu.html', user=session['user'], config=app.config)

@app.route('/admin/instruments')
def admin_instruments():
    """Admin instruments list page"""
    if 'user' not in session:
        return redirect(url_for('login'))
    
    instruments = get_instruments()
    return render_template('instruments.html', instruments=instruments, config=app.config)

# Route to add a new instrument (only accessible if logged in)
@app.route('/admin/add-instrument', methods=['GET', 'POST'])
def admin_add_instrument():
    if 'user' not in session:
        return redirect(url_for('login'))

    if request.method == 'POST':
        brand = request.form.get('brand', '').strip()
        if brand == 'Add new...':
            brand = request.form.get('new_brand', '').strip()
        
        instrument_type = request.form.get('instrument_type', '').strip()
        if instrument_type == 'Add new...':
            instrument_type = request.form.get('new_instrument_type', '').strip()
        
        serial_number = escape_csv_value(request.form.get('serial_number', '').strip())
        uuid_code = request.form.get('uuid', '').strip()  # Manually entered or scanned UUID
        
        condition = request.form.get('condition', '').strip()
        if condition == 'Add new...':
            condition = request.form.get('new_condition', '').strip()
        
        checked_out = 'checked_out' in request.form  # True if checked out
        location = escape_csv_value(request.form.get('location', '').strip()) if not checked_out else ''
        student_name = escape_csv_value(request.form.get('student_name', '').strip()) if checked_out else ''
        grad_year = escape_csv_value(request.form.get('grad_year', '').strip()) if checked_out else ''
        student_id = escape_csv_value(request.form.get('student_id', '').strip()) if checked_out else ''
        
        # Handle notes with optional length limit
        notes_value = request.form.get('notes', '').strip()
        if SECURITY_INPUT_VALIDATION:
            notes_value = notes_value[:SECURITY_NOTES_MAX_LENGTH]
        notes = escape_csv_value(notes_value)

        # Validate required fields
        if not all([brand, instrument_type, serial_number, uuid_code, condition]):
            flash('Brand, instrument type, serial number, UUID, and condition are required!', 'error')
            return redirect(url_for('admin_add_instrument'))

        # Validate UUID format (if input validation enabled)
        if SECURITY_INPUT_VALIDATION:
            if not re.match(SECURITY_UUID_PATTERN, uuid_code):
                flash('UUID must be 3-50 alphanumeric characters (and hyphens).', 'error')
                return redirect(url_for('admin_add_instrument'))

        if uuid_exists(uuid_code):
            flash(f'UUID {uuid_code} is already in use!', 'error')
            return redirect(url_for('admin_add_instrument'))

        # Validate checked out fields
        if checked_out and not all([location, student_name, grad_year, student_id]):
            flash('Location, student name, graduation year, and student ID are required when checking out!', 'error')
            return redirect(url_for('admin_add_instrument'))

        # Handle file uploads (Images)
        uploaded_files = request.files.getlist('images')
        if not uploaded_files:
            flash('You must upload at least one image!', 'error')
            return redirect(url_for('admin_add_instrument'))

        image_filenames = []
        for file in uploaded_files:
            if file and file.filename:
                if not allowed_file(file.filename):
                    flash(f'Invalid file type: {file.filename}. Only PNG, JPG, JPEG, GIF allowed.', 'error')
                    return redirect(url_for('admin_add_instrument'))
                
                if not validate_mime_type(file):
                    flash(f'File {file.filename} is not a valid image.', 'error')
                    return redirect(url_for('admin_add_instrument'))
                
                # Create unique filename to avoid collisions
                file_ext = file.filename.rsplit('.', 1)[1].lower()
                unique_filename = f"{uuid.uuid4()}_{secure_filename(file.filename)}"
                file_path = os.path.join(app.config['UPLOAD_FOLDER'], unique_filename)
                
                try:
                    file.save(file_path)
                    image_filenames.append(unique_filename)
                except Exception as e:
                    flash(f'Failed to save image: {e}', 'error')
                    return redirect(url_for('admin_add_instrument'))

        if not image_filenames:
            flash('No valid images were uploaded.', 'error')
            return redirect(url_for('admin_add_instrument'))

        # Write the instrument data to the CSV file
        with open(INSTRUMENT_FILE, mode='a', newline='') as file:
            fieldnames = ['brand', 'instrument_type', 'serial_number', 'uuid', 'condition', 'checked_out', 'location', 'student_name', 'grad_year', 'student_id', 'notes', 'images']
            writer = csv.DictWriter(file, fieldnames=fieldnames)
            if file.tell() == 0:
                writer.writeheader()  # Write header if file is empty
            writer.writerow({
                'brand': escape_csv_value(brand),
                'instrument_type': escape_csv_value(instrument_type),
                'serial_number': serial_number,
                'uuid': uuid_code,
                'condition': escape_csv_value(condition),
                'checked_out': 'Yes' if checked_out else 'No',
                'location': location,
                'student_name': student_name,
                'grad_year': grad_year,
                'student_id': student_id,
                'notes': notes,
                'images': ';'.join(image_filenames)  # Store image filenames as a semicolon-separated string
            })

        flash('Instrument added successfully!', 'success')
        # Push to Google Sheets if on_edit mode
        if GOOGLE_SHEETS_ENABLED and GOOGLE_SHEETS_BACKUP_MODE == 'on_edit':
            push_instruments_to_sheets()
        return redirect(url_for('admin_add_instrument'))

    # Load dropdown values
    brands, types, conditions = get_dropdown_values()
    return render_template('add_instrument.html', brands=brands, types=types, conditions=conditions, config=app.config)

# Helper function to check if UUID already exists
def uuid_exists(uuid_code):
    try:
        with open(INSTRUMENT_FILE, mode='r') as file:
            reader = csv.DictReader(file)
            for row in reader:
                if row.get('uuid') == uuid_code:
                    return True
        return False
    except FileNotFoundError:
        return False

# Helper function to read the instruments list from the CSV file
def get_instruments():
    instruments = []
    try:
        with open(INSTRUMENT_FILE, mode='r') as file:
            reader = csv.DictReader(file)
            for row in reader:
                instruments.append(row)
    except FileNotFoundError:
        pass  # If file doesn't exist, return an empty list
    return instruments

# Route to display the list of instruments
@app.route('/instruments')
def instruments():
    """Backward compatibility - redirect to admin instruments"""
    return redirect(url_for('admin_instruments'))

@app.route('/add_instrument', methods=['GET', 'POST'])
def add_instrument():
    """Backward compatibility - redirect to admin add instrument"""
    return redirect(url_for('admin_add_instrument'))
    
    instruments_list = get_instruments()  # Get all instruments

    # Get filters from the request args
    selected_brand = request.args.get('brand')
    selected_type = request.args.get('instrument_type')
    selected_condition = request.args.get('condition')
    selected_checked_out = request.args.get('checked_out')
    selected_uuid = request.args.get('uuid')  # New filter for UUID
    sort_by = request.args.get('sort_by', 'brand')  # Default sort by brand

    # Apply filters
    if selected_brand:
        instruments_list = [i for i in instruments_list if i['brand'] == selected_brand]
    if selected_type:
        instruments_list = [i for i in instruments_list if i['instrument_type'] == selected_type]
    if selected_condition:
        instruments_list = [i for i in instruments_list if i['condition'] == selected_condition]
    if selected_checked_out:
        instruments_list = [i for i in instruments_list if i['checked_out'] == selected_checked_out]
    if selected_uuid:
        instruments_list = [i for i in instruments_list if i['uuid'] == selected_uuid]

    # Apply sorting
    instruments_list.sort(key=lambda x: x[sort_by])

    # Get dropdown values for filters
    brands, types, conditions = get_dropdown_values()

    return render_template('instruments.html', 
                           instruments=instruments_list, 
                           brands=brands, 
                           types=types, 
                           conditions=conditions)

@app.route('/admin/edit-instrument/<uuid>', methods=['GET', 'POST'])
@app.route('/edit_instrument/<uuid>', methods=['GET', 'POST'])
def edit_instrument(uuid):
    if 'user' not in session:
        return redirect(url_for('login'))

    uuid = uuid.strip()
    instruments_list = get_instruments()  # Get all instruments
    instrument_to_edit = next((i for i in instruments_list if i.get('uuid') == uuid), None)

    if not instrument_to_edit:
        flash('Instrument not found!', 'error')
        return redirect(url_for('instruments'))

    if request.method == 'POST':
        # Update the instrument details with the form data
        instrument_to_edit['brand'] = escape_csv_value(request.form.get('brand', '').strip())
        instrument_to_edit['instrument_type'] = escape_csv_value(request.form.get('instrument_type', '').strip())
        instrument_to_edit['serial_number'] = escape_csv_value(request.form.get('serial_number', '').strip())
        instrument_to_edit['condition'] = escape_csv_value(request.form.get('condition', '').strip())
        instrument_to_edit['checked_out'] = 'Yes' if 'checked_out' in request.form else 'No'
        instrument_to_edit['location'] = escape_csv_value(request.form.get('location', '').strip())
        instrument_to_edit['student_name'] = escape_csv_value(request.form.get('student_name', '').strip())
        instrument_to_edit['grad_year'] = escape_csv_value(request.form.get('grad_year', '').strip())
        instrument_to_edit['student_id'] = escape_csv_value(request.form.get('student_id', '').strip())
        instrument_to_edit['notes'] = escape_csv_value(request.form.get('notes', '').strip()[:500])

        # Update the CSV file with the new information
        with open(INSTRUMENT_FILE, mode='w', newline='') as file:
            fieldnames = ['brand', 'instrument_type', 'serial_number', 'uuid', 'condition', 'checked_out', 'location', 'student_name', 'grad_year', 'student_id', 'notes', 'images']
            writer = csv.DictWriter(file, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(instruments_list)  # Write updated instrument list

        flash('Instrument updated successfully!', 'success')
        # Push to Google Sheets if on_edit mode
        if GOOGLE_SHEETS_ENABLED and GOOGLE_SHEETS_BACKUP_MODE == 'on_edit':
            push_instruments_to_sheets()
        return redirect(url_for('instruments'))

    # Pre-fill the form with the current instrument data
    return render_template('edit_instrument.html', instrument=instrument_to_edit)



@app.route('/admin/delete-instrument/<uuid>', methods=['POST'])
@app.route('/delete_instrument/<uuid>', methods=['POST'])
def delete_instrument(uuid):
    if 'user' not in session:
        return redirect(url_for('login'))

    instruments_list = get_instruments()  # Get all instruments
    instrument_to_delete = next((i for i in instruments_list if i['uuid'] == uuid), None)
    
    if instrument_to_delete:
        audit_log('DELETE_INSTRUMENT', f"Deleted instrument: {instrument_to_delete.get('brand')} {instrument_to_delete.get('instrument_type')} (UUID: {uuid})")

    # Delete associated image files
    if instrument_to_delete and instrument_to_delete.get('images'):
        image_files = instrument_to_delete['images'].split(';')
        for image_file in image_files:
            if image_file.strip():
                file_path = os.path.join(app.config['UPLOAD_FOLDER'], image_file.strip())
                try:
                    if os.path.exists(file_path):
                        os.remove(file_path)
                except Exception as e:
                    print(f"Warning: Could not delete image file {file_path}: {e}")

    updated_instruments = [i for i in instruments_list if i['uuid'] != uuid]

    # Write the updated instrument list back to the CSV file
    with open(INSTRUMENT_FILE, mode='w', newline='') as file:
        fieldnames = ['brand', 'instrument_type', 'serial_number', 'uuid', 'condition', 'checked_out', 'location', 'student_name', 'grad_year', 'student_id', 'notes', 'images']
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(updated_instruments)

    flash('Instrument deleted successfully!', 'success')
    # Push to Google Sheets if on_edit mode
    if GOOGLE_SHEETS_ENABLED and GOOGLE_SHEETS_BACKUP_MODE == 'on_edit':
        push_instruments_to_sheets()
    return redirect(url_for('instruments'))

@app.route('/admin/save-notes/<uuid>', methods=['POST'])
@app.route('/save_notes/<uuid>', methods=['POST'])
def save_notes(uuid):
    if 'user' not in session:
        return {'error': 'Unauthorized'}, 403

    uuid = uuid.strip()
    instruments_list = get_instruments()  # Get all instruments
    instrument_to_edit = next((i for i in instruments_list if i.get('uuid') == uuid), None)

    if not instrument_to_edit:
        return {'error': 'Instrument not found'}, 404

    # Get the new notes from the JSON request body
    data = request.get_json()
    new_notes = escape_csv_value(data.get('notes', '')[:500])  # Limit to 500 chars

    # Update the instrument's notes
    instrument_to_edit['notes'] = new_notes

    # Save the updated instrument list back to the CSV file
    with open(INSTRUMENT_FILE, mode='w', newline='') as file:
        fieldnames = ['brand', 'instrument_type', 'serial_number', 'uuid', 'condition', 'checked_out', 'location', 'student_name', 'grad_year', 'student_id', 'notes', 'images']
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(instruments_list)

    # Push to Google Sheets if on_edit mode
    if GOOGLE_SHEETS_ENABLED and GOOGLE_SHEETS_BACKUP_MODE == 'on_edit':
        push_instruments_to_sheets()

    return {'success': True}


@app.route('/admin/checkout-requests')
@app.route('/checkout_requests')
def checkout_requests():
    if 'user' not in session:
        return redirect(url_for('login'))

    requests = get_checkout_requests(include_processed=False)
    
    # Send email notifications for new requests that haven't been emailed yet
    if EMAIL_ENABLED:
        for req in requests:
            row_num = req.get('row_number')
            if not was_request_emailed(row_num):
                send_checkout_notification(req)
                mark_request_emailed(row_num)
    
    return render_template('checkout_requests.html', requests=requests)


@app.route('/admin/checkout-requests/<int:row_number>/approve', methods=['POST'])
@app.route('/checkout_requests/<int:row_number>/approve', methods=['POST'])
def approve_checkout(row_number):
    if 'user' not in session:
        return redirect(url_for('login'))

    # Check for override parameter
    override = request.form.get('override') == 'true'

    req = get_checkout_request(row_number)
    if not req:
        flash('Checkout request not found.', 'error')
        return redirect(url_for('checkout_requests'))

    if req.get('status') != 'pending':
        flash('This request was already processed.', 'warning')
        return redirect(url_for('checkout_requests'))

    uuid = req.get('uuid')
    instruments_list = get_instruments()
    instrument = next((i for i in instruments_list if i.get('uuid') == uuid), None)

    if not instrument:
        flash(f'Instrument with UUID {uuid} not found.', 'error')
        _save_checkout_status(row_number, 'denied', 'Instrument not found')
        
        # Send denial email to student
        student_email = req.get('student_email', '')
        if student_email:
            send_student_notification(
                student_email,
                req.get('student_name', ''),
                {'brand': 'N/A', 'type': 'N/A', 'uuid': uuid},
                'denied',
                'Instrument not found in inventory'
            )
        
        return redirect(url_for('checkout_requests'))

    # Check if already checked out
    if instrument.get('checked_out') == 'Yes' and not override:
        current_student = instrument.get('student_name', 'Unknown')
        return jsonify({
            'needs_override': True,
            'message': f'This instrument is already checked out by {current_student}',
            'row_number': row_number
        }), 409

    # Update instrument checkout info
    old_student = instrument.get('student_name', '') if instrument.get('checked_out') == 'Yes' else None
    
    instrument['checked_out'] = 'Yes'
    instrument['location'] = ''
    instrument['student_name'] = req.get('student_name', '')
    instrument['grad_year'] = req.get('grad_year', '')
    instrument['student_id'] = req.get('student_id', '')

    term = req.get('checkout_term') or 'Unknown'
    timestamp_str = req.get('timestamp') or datetime.now().isoformat()
    
    # Parse timestamp from Google Form format (MM/DD/YYYY HH:MM:SS) to ISO format
    try:
        # Try parsing Google Form format first
        if '/' in timestamp_str and ' ' in timestamp_str:
            checkout_date = datetime.strptime(timestamp_str, '%m/%d/%Y %H:%M:%S')
            timestamp = checkout_date.isoformat()
        else:
            # Already in ISO format or another format
            checkout_date = datetime.fromisoformat(timestamp_str)
            timestamp = checkout_date.isoformat()
    except (ValueError, AttributeError):
        # Fallback to current time
        checkout_date = datetime.now()
        timestamp = checkout_date.isoformat()
    prior_notes = instrument.get('notes', '').strip()
    override_note = f" (OVERRIDE: was checked out by {old_student})" if old_student else ""
    extra_note = f"Checkout via Google Form on {timestamp} (Term: {term}){override_note}"
    instrument['notes'] = f"{prior_notes}\n{extra_note}" if prior_notes else extra_note

    # Save updated instruments list
    with open(INSTRUMENT_FILE, mode='w', newline='') as file:
        fieldnames = ['brand', 'instrument_type', 'serial_number', 'uuid', 'condition', 'checked_out', 'location', 'student_name', 'grad_year', 'student_id', 'notes', 'images']
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(instruments_list)

    _save_checkout_status(row_number, 'approved', f"UUID {uuid} - Term {term}")

    # Process condition images through storage manager
    condition_images = req.get('condition_images', '')
    storage_location = 'unknown'
    local_image_paths = ''
    cloud_file_ids = ''
    
    # Log image information
    if condition_images:
        app.logger.info(f"[IMAGE PROCESSING] Found condition images for UUID {uuid}: {condition_images[:100]}...")
    else:
        app.logger.warning(f"[IMAGE PROCESSING] No condition images found for UUID {uuid}")
    
    if STORAGE_MANAGEMENT_ENABLED and storage_manager and condition_images:
        try:
            app.logger.info(f"[IMAGE PROCESSING] Starting image processing for UUID {uuid}")
            checkout_date = datetime.fromisoformat(timestamp) if timestamp else datetime.now()
            image_result = storage_manager.process_checkout_images(
                drive_urls=condition_images,
                instrument_uuid=uuid,
                checkout_date=checkout_date
            )
            
            storage_location = image_result.get('storage_location', 'unknown')
            local_image_paths = ','.join(image_result.get('local_paths', []))
            cloud_file_ids = ','.join(image_result.get('cloud_file_ids', []))
            
            app.logger.info(f"[IMAGE PROCESSING] Complete for UUID {uuid}: location={storage_location}, local={len(local_image_paths)} paths, cloud={len(cloud_file_ids)} IDs")
            
            # Log compression stats
            stats = image_result.get('compression_stats', {})
            if stats.get('compressed_size', 0) > 0:
                original_mb = stats['original_size'] / (1024**2)
                compressed_mb = stats['compressed_size'] / (1024**2)
                app.logger.info(f"Images processed: {original_mb:.2f}MB -> {compressed_mb:.2f}MB ({storage_location})")
            
            # Check for storage warnings
            warnings = storage_manager.get_storage_warnings()
            for warning in warnings:
                app.logger.warning(warning)
                
        except Exception as e:
            app.logger.error(f"Error processing images: {e}")
            # Continue without image processing

    # Add to checkout history
    add_checkout_to_history(
        instrument_uuid=uuid,
        student_name=req.get('student_name', ''),
        student_email=req.get('student_email', ''),
        student_id=req.get('student_id', ''),
        grad_year=req.get('grad_year', ''),
        checkout_term=term,
        condition_images=condition_images,
        action_type='checkout',
        admin_notes=f"Approved by {session['user']}" + (f" - Override previous checkout" if old_student else ""),
        storage_location=storage_location,
        local_image_paths=local_image_paths,
        cloud_file_ids=cloud_file_ids
    )

    # Send approval email to student
    student_email = req.get('student_email', '')
    if student_email:
        send_student_notification(
            student_email,
            req.get('student_name', ''),
            {
                'brand': instrument.get('brand', 'N/A'),
                'type': instrument.get('instrument_type', 'N/A'),
                'uuid': uuid
            },
            'approved'
        )

    # Push to Google Sheets if on_edit mode
    if GOOGLE_SHEETS_ENABLED and GOOGLE_SHEETS_BACKUP_MODE == 'on_edit':
        push_instruments_to_sheets()

    flash('✓ Checkout approved and instrument updated. Student notified by email.', 'success')
    return redirect(url_for('checkout_requests'))


@app.route('/admin/checkout-requests/<int:row_number>/deny', methods=['POST'])
@app.route('/checkout_requests/<int:row_number>/deny', methods=['POST'])
def deny_checkout(row_number):
    if 'user' not in session:
        return redirect(url_for('login'))

    req = get_checkout_request(row_number)
    if not req:
        flash('Checkout request not found.', 'error')
        return redirect(url_for('checkout_requests'))

    if req.get('status') != 'pending':
        flash('This request was already processed.', 'warning')
        return redirect(url_for('checkout_requests'))

    reason = request.form.get('reason', '').strip()
    _save_checkout_status(row_number, 'denied', reason)
    
    # Add to checkout history
    add_checkout_to_history(
        instrument_uuid=req.get('uuid', ''),
        student_name=req.get('student_name', ''),
        student_email=req.get('student_email', ''),
        student_id=req.get('student_id', ''),
        grad_year=req.get('grad_year', ''),
        checkout_term=req.get('checkout_term') or 'Unknown',
        condition_images=req.get('condition_images', ''),
        action_type='denied',
        admin_notes=f"Denied by {session['user']}: {reason}" if reason else f"Denied by {session['user']}"
    )
    
    # Send denial email to student
    student_email = req.get('student_email', '')
    if student_email:
        instruments_list = get_instruments()
        uuid = req.get('uuid', '')
        instrument = next((i for i in instruments_list if i.get('uuid') == uuid), {})
        
        send_student_notification(
            student_email,
            req.get('student_name', ''),
            {
                'brand': instrument.get('brand', 'N/A'),
                'type': instrument.get('instrument_type', 'N/A'),
                'uuid': uuid
            },
            'denied',
            reason if reason else 'Not specified'
        )
    
    flash('✓ Checkout request denied. Student notified by email.', 'info')
    return redirect(url_for('checkout_requests'))


# Route for logging out
@app.route('/logout')
def logout():
    session.pop('user', None)
    response = make_response(redirect(url_for('login')))
    response.set_cookie('user', '', expires=0)  # Clear the cookie by setting its expiration date in the past
    flash('You have been logged out.', 'info')
    return response


@app.route('/generate_signup_code', methods=['POST'])
def generate_signup_code():
    """Generate a new sign-up code for a new admin"""
    if 'user' not in session:
        return redirect(url_for('login'))
    
    code, expires_at = create_signup_code()
    expires_at_obj = datetime.fromisoformat(expires_at)
    expires_in_min = (expires_at_obj - datetime.now()).total_seconds() / 60
    
    flash(f'✓ New sign-up code generated: {code} (expires in {int(expires_in_min)} minutes)', 'success')
    return redirect(url_for('user_menu'))


@app.route('/user_menu')
def user_menu():
    """Show user menu with option to generate sign-up codes"""
    if 'user' not in session:
        return redirect(url_for('login'))
    
    active_codes = get_active_signup_codes()
    return render_template('user_menu.html', user=session['user'], active_codes=active_codes)


@app.route('/admin/instrument-history/<uuid>')
@app.route('/instrument_history/<uuid>')
def instrument_history(uuid):
    """View checkout history for a specific instrument"""
    if 'user' not in session:
        return redirect(url_for('login'))
    
    # Get instrument info
    instruments_list = get_instruments()
    instrument = next((i for i in instruments_list if i.get('uuid') == uuid), None)
    
    if not instrument:
        flash('Instrument not found.', 'error')
        return redirect(url_for('instruments'))
    
    # Get history and reverse it (newest first)
    history = get_instrument_history(uuid)
    history = list(reversed(history)) if history else []
    
    return render_template('instrument_history.html', instrument=instrument, history=history)

@app.route('/backup_instruments', methods=['POST'])
def backup_instruments():
    """Manually push instruments to Google Sheets"""
    if 'user' not in session:
        return {'error': 'Unauthorized'}, 403
    
    if not GOOGLE_SHEETS_ENABLED:
        flash('Google Sheets backup is not enabled.', 'warning')
        return redirect(url_for('instruments'))
    
    success = push_instruments_to_sheets()
    if success:
        flash('✓ Instruments backed up to Google Sheets!', 'success')
    else:
        flash('✗ Failed to backup to Google Sheets. Check logs.', 'error')
    return redirect(url_for('instruments'))


@app.route('/restore_instruments', methods=['POST'])
def restore_instruments():
    """Restore instruments from Google Sheets backup"""
    if 'user' not in session:
        return {'error': 'Unauthorized'}, 403
    
    if not GOOGLE_SHEETS_ENABLED:
        flash('Google Sheets backup is not enabled.', 'warning')
        return redirect(url_for('instruments'))
    
    success = pull_instruments_from_sheets()
    if success:
        flash('✓ Instruments restored from Google Sheets!', 'success')
    else:
        flash('✗ Failed to restore from Google Sheets. Check logs.', 'error')
    return redirect(url_for('instruments'))

# Custom error handler for 404 errors (Page Not Found)
# ============================================
# API ENDPOINTS
# ============================================

@app.route('/api/dashboard-stats')
def api_dashboard_stats():
    """API endpoint for dashboard statistics"""
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    
    try:
        instruments = get_instruments()
        total = len(instruments)
        available = len([i for i in instruments if i.get('checked_out') != 'Yes'])
        checked_out = total - available
        
        # Count pending requests if they exist
        pending_requests = 0
        if os.path.exists(CHECKOUT_REQUESTS_CSV_FILENAME):
            with open(CHECKOUT_REQUESTS_CSV_FILENAME, 'r') as f:
                reader = csv.DictReader(f)
                pending_requests = sum(1 for row in reader if row.get('status') == 'pending')
        
        return jsonify({
            'total': total,
            'available': available,
            'checked_out': checked_out,
            'pending_requests': pending_requests
        })
    except Exception as e:
        app.logger.error(f"Error loading dashboard stats: {str(e)}")
        return jsonify({'error': 'Failed to load stats'}), 500

# ============================================
# EXPORT ROUTES
# ============================================

@app.route('/admin/export/instruments')
def export_instruments():
    """Export instruments list to CSV"""
    if 'user' not in session:
        return redirect(url_for('login'))
    
    settings = load_feature_settings()
    if not settings.get('export_functionality_enabled', True):
        flash('Export functionality is disabled', 'error')
        return redirect(url_for('admin_instruments'))
    
    audit_log('EXPORT', 'Exported instruments list')
    
    try:
        instruments = get_instruments()
        
        # Create CSV in memory
        output = io.StringIO()
        if instruments:
            fieldnames = instruments[0].keys()
            writer = csv.DictWriter(output, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(instruments)
        
        # Create response
        response = make_response(output.getvalue())
        response.headers['Content-Disposition'] = f'attachment; filename=instruments_export_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
        response.headers['Content-Type'] = 'text/csv'
        
        return response
    except Exception as e:
        app.logger.error(f"Error exporting instruments: {e}")
        flash('Error exporting instruments', 'error')
        return redirect(url_for('admin_instruments'))

@app.route('/admin/export/users')
def export_users():
    """Export users list to CSV (excluding passwords)"""
    if 'user' not in session:
        return redirect(url_for('login'))
    
    settings = load_feature_settings()
    if not settings.get('export_functionality_enabled', True):
        flash('Export functionality is disabled', 'error')
        return redirect(url_for('admin_dashboard'))
    
    audit_log('EXPORT', 'Exported users list')
    
    try:
        users = []
        with open(CSV_FILE, 'r') as f:
            reader = csv.DictReader(f)
            for row in reader:
                # Exclude password field
                user_data = {k: v for k, v in row.items() if k != 'password'}
                users.append(user_data)
        
        # Create CSV in memory
        output = io.StringIO()
        if users:
            fieldnames = users[0].keys()
            writer = csv.DictWriter(output, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(users)
        
        # Create response
        response = make_response(output.getvalue())
        response.headers['Content-Disposition'] = f'attachment; filename=users_export_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
        response.headers['Content-Type'] = 'text/csv'
        
        return response
    except Exception as e:
        app.logger.error(f"Error exporting users: {e}")
        flash('Error exporting users', 'error')
        return redirect(url_for('admin_dashboard'))

@app.route('/admin/export/checkout-history')
def export_checkout_history():
    """Export checkout history to CSV"""
    if 'user' not in session:
        return redirect(url_for('login'))
    
    settings = load_feature_settings()
    if not settings.get('export_functionality_enabled', True):
        flash('Export functionality is disabled', 'error')
        return redirect(url_for('admin_dashboard'))
    
    audit_log('EXPORT', 'Exported checkout history')
    
    try:
        history = []
        if os.path.exists(CHECKOUT_HISTORY_FILE):
            with open(CHECKOUT_HISTORY_FILE, 'r') as f:
                reader = csv.DictReader(f)
                history = list(reader)
        
        # Create CSV in memory
        output = io.StringIO()
        if history:
            fieldnames = history[0].keys()
            writer = csv.DictWriter(output, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(history)
        
        # Create response
        response = make_response(output.getvalue())
        response.headers['Content-Disposition'] = f'attachment; filename=checkout_history_export_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
        response.headers['Content-Type'] = 'text/csv'
        
        return response
    except Exception as e:
        app.logger.error(f"Error exporting checkout history: {e}")
        flash('Error exporting checkout history', 'error')
        return redirect(url_for('admin_dashboard'))

# ============================================
# ACTIVITY METRICS API
# ============================================

@app.route('/api/instrument-metrics/<uuid>')
def instrument_metrics(uuid):
    """Get activity metrics for an instrument"""
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    
    settings = load_feature_settings()
    if not settings.get('activity_metrics_enabled', True):
        return jsonify({'enabled': False}), 200
    
    try:
        # Count checkouts from history
        checkout_count = 0
        last_checkout = None
        
        if os.path.exists(CHECKOUT_HISTORY_FILE):
            with open(CHECKOUT_HISTORY_FILE, 'r') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    if row.get('instrument_uuid') == uuid and row.get('action_type') == 'checkout':
                        checkout_count += 1
                        if not last_checkout or row.get('timestamp', '') > last_checkout:
                            last_checkout = row.get('timestamp')
        
        # Calculate time since last checkout
        time_since_checkout = None
        if last_checkout:
            try:
                last_date = datetime.fromisoformat(last_checkout)
                delta = datetime.now() - last_date
                if delta.days > 0:
                    time_since_checkout = f"{delta.days} days ago"
                elif delta.seconds // 3600 > 0:
                    time_since_checkout = f"{delta.seconds // 3600} hours ago"
                else:
                    time_since_checkout = "Today"
            except:
                pass
        
        return jsonify({
            'enabled': True,
            'checkout_count': checkout_count,
            'last_checkout': last_checkout,
            'time_since_checkout': time_since_checkout
        })
    except Exception as e:
        app.logger.error(f"Error getting instrument metrics: {e}")
        return jsonify({'error': str(e)}), 500

@app.errorhandler(404)
def page_not_found(e):
    # Redirect to admin dashboard if logged in, otherwise to public home
    if 'user' in session or request.cookies.get('user'):
        return redirect(url_for('admin_dashboard'))
    else:
        return redirect(url_for('index'))

if __name__ == '__main__':
    # Start the backup timer if configured
    start_backup_timer()
    app.run(debug=DEBUG)
