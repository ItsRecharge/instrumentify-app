import os
import re
import uuid
import secrets
from flask import Flask, render_template, request, redirect, url_for, session, flash, make_response, jsonify
import csv
import bcrypt
from werkzeug.utils import secure_filename
from datetime import datetime, timedelta
import threading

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
    )
except ImportError:
    print("ERROR: config.py not found. Please copy config.example.py to config.py and update with your settings.")
    exit(1)

# Initialize Flask app
app = Flask(__name__)
app.secret_key = SECRET_KEY  # Secret key for session management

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
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

# Helper function to validate email format
def is_valid_email(email):
    email_regex = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(email_regex, email) is not None

# Helper function to check if a user exists by email
def user_exists(email):
    try:
        with open(CSV_FILE, mode='r') as file:
            reader = csv.DictReader(file)
            for row in reader:
                if row['email'] == email:
                    return True
        return False
    except FileNotFoundError:
        return False

# Helper function to check if a user exists by full name
def user_exists_by_name(full_name):
    try:
        with open(CSV_FILE, mode='r') as file:
            reader = csv.DictReader(file)
            for row in reader:
                user_full_name = f"{row['first_name']} {row['last_name']}"
                if user_full_name == full_name:
                    return True
        return False
    except FileNotFoundError:
        return False

# Helper function to register a new user
def register_user(first_name, last_name, email, password):
    hashed_password = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt())
    with open(CSV_FILE, mode='a', newline='') as file:
        fieldnames = ['first_name', 'last_name', 'email', 'password']
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        if file.tell() == 0:
            writer.writeheader()  # Write header if file is empty
        writer.writerow({'first_name': first_name, 'last_name': last_name, 'email': email, 'password': hashed_password.decode('utf-8')})

# Helper function to authenticate a user (checks hardcoded admin first, then users CSV)
def authenticate_user(email, password):
    # Check hardcoded admin first
    if email == ADMIN_EMAIL:
        if password == ADMIN_PASSWORD:
            return "Admin User"
    
    # Check regular users in CSV
    try:
        with open(CSV_FILE, mode='r') as file:
            reader = csv.DictReader(file)
            for row in reader:
                if row['email'] == email:
                    if bcrypt.checkpw(password.encode('utf-8'), row['password'].encode('utf-8')):
                        return f"{row['first_name']} {row['last_name']}"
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
                            checkout_term, condition_images, action_type='checkout', admin_notes=''):
    """Log a checkout event to history"""
    fieldnames = ['timestamp', 'instrument_uuid', 'student_name', 'student_email', 'student_id', 
                  'grad_year', 'checkout_term', 'condition_images', 'action_type', 'admin_notes']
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
    brands = set()
    types = set()
    conditions = set()
    try:
        with open(INSTRUMENT_FILE, mode='r') as file:
            reader = csv.DictReader(file)
            for row in reader:
                brands.add(row['brand'])
                types.add(row['instrument_type'])
                conditions.add(row['condition'])
    except FileNotFoundError:
        pass  # If file doesn't exist yet, it's fine; dropdowns will be empty
    return list(brands), list(types), list(conditions)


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

    return {
        'timestamp': pick('timestamp'),
        'uuid': pick('instrument uuid (barcode)', 'instrument uuid', 'barcode', 'uuid'),
        'student_name': pick('full name', 'student name', 'name'),
        'student_email': pick('email address', 'email', 'student email'),
        'student_id': pick('student id number', 'student id', 'id'),
        'grad_year': pick('student year of graduation (full year)', 'graduation year', 'grad year', 'graduation'),
        'checkout_term': pick('checkout term', 'term', 'checkout period'),
        'condition_images': pick('condition images', 'instrument condition images', 'images', 'photos'),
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
    # Allow access to these routes without redirection
    allowed_routes = ['login', 'signup', 'static', 'index']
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

# Route for the login page
@app.route('/')
def index():
    # Redirect root to home if logged in, otherwise to login
    if 'user' in session:
        return redirect(url_for('home'))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user' in session:
        return redirect(url_for('home'))  # Redirect to home if already logged in

    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        remember_me = 'remember_me' in request.form  # Check if 'Remember Me' checkbox is checked

        # Authenticate the user
        user = authenticate_user(email, password)
        if user:
            session['user'] = user
            response = make_response(redirect(url_for('home')))

            if remember_me:
                # Set a cookie to remember the user for 30 days
                response.set_cookie('user', user, max_age=30*24*60*60)  # Cookie valid for 30 days

            return response
        else:
            flash('Invalid credentials. Please try again.', 'error')

    return render_template('login.html')

# Route for the sign-up page
@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if 'user' in session:
        return redirect(url_for('home'))  # Redirect to home if already logged in

    if request.method == 'POST':
        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        signup_code = request.form.get('signup_code', '').strip()

        # Validate required fields
        if not all([first_name, last_name, email, password]):
            flash('All fields are required!', 'error')
            return render_template('signup.html')

        # Validate email format
        if not is_valid_email(email):
            flash('Invalid email format!', 'error')
            return render_template('signup.html')

        # Validate password length
        if len(password) < 6:
            flash('Password must be at least 6 characters!', 'error')
            return render_template('signup.html')

        # Validate sign-up code
        is_valid, message = validate_signup_code(signup_code)
        if not is_valid:
            flash(f'Invalid sign-up code: {message}', 'error')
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

    return render_template('signup.html')

# Route for the home page (after login)
@app.route('/home')
def home():
    if 'user' in session:
        return render_template('home.html', user=session['user'])
    return redirect(url_for('login'))

# Route to add a new instrument (only accessible if logged in)
@app.route('/add_instrument', methods=['GET', 'POST'])
def add_instrument():
    if 'user' not in session:
        return redirect(url_for('login'))

    if request.method == 'POST':
        brand = request.form.get('brand', '').strip() if request.form.get('brand') != 'Add new...' else request.form.get('new_brand', '').strip()
        instrument_type = request.form.get('instrument_type', '').strip() if request.form.get('instrument_type') != 'Add new...' else request.form.get('new_instrument_type', '').strip()
        serial_number = request.form.get('serial_number', '').strip()
        uuid_code = request.form.get('uuid', '').strip()  # Manually entered or scanned UUID
        condition = request.form.get('condition', '').strip() if request.form.get('condition') != 'Add new...' else request.form.get('new_condition', '').strip()
        checked_out = 'checked_out' in request.form  # True if checked out
        location = request.form.get('location', '').strip() if not checked_out else ''
        student_name = request.form.get('student_name', '').strip() if checked_out else ''
        grad_year = request.form.get('grad_year', '').strip() if checked_out else ''
        student_id = request.form.get('student_id', '').strip() if checked_out else ''
        notes = request.form.get('notes', '').strip()

        # Validate required fields
        if not all([brand, instrument_type, serial_number, uuid_code, condition]):
            flash('Brand, instrument type, serial number, UUID, and condition are required!', 'error')
            return redirect(url_for('add_instrument'))

        # Validate UUID is not already in use
        if uuid_exists(uuid_code):
            flash(f'UUID {uuid_code} is already in use!', 'error')
            return redirect(url_for('add_instrument'))

        # Validate checked out fields
        if checked_out and not all([location, student_name, grad_year, student_id]):
            flash('Location, student name, graduation year, and student ID are required when checking out!', 'error')
            return redirect(url_for('add_instrument'))

        # Handle file uploads (Images)
        uploaded_files = request.files.getlist('images')
        image_filenames = []
        for file in uploaded_files:
            if file and allowed_file(file.filename):
                # Create unique filename to avoid collisions
                file_ext = file.filename.rsplit('.', 1)[1].lower()
                unique_filename = f"{uuid.uuid4()}_{secure_filename(file.filename)}"
                file_path = os.path.join(app.config['UPLOAD_FOLDER'], unique_filename)
                file.save(file_path)
                image_filenames.append(unique_filename)

        # Ensure at least one image is uploaded
        if not image_filenames:
            flash('You must upload at least one image!', 'error')
            return redirect(url_for('add_instrument'))

        # Write the instrument data to the CSV file
        with open(INSTRUMENT_FILE, mode='a', newline='') as file:
            fieldnames = ['brand', 'instrument_type', 'serial_number', 'uuid', 'condition', 'checked_out', 'location', 'student_name', 'grad_year', 'student_id', 'notes', 'images']
            writer = csv.DictWriter(file, fieldnames=fieldnames)
            if file.tell() == 0:
                writer.writeheader()  # Write header if file is empty
            writer.writerow({
                'brand': brand,
                'instrument_type': instrument_type,
                'serial_number': serial_number,
                'uuid': uuid_code,
                'condition': condition,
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
        return redirect(url_for('add_instrument'))

    # Load dropdown values
    brands, types, conditions = get_dropdown_values()
    return render_template('add_instrument.html', brands=brands, types=types, conditions=conditions)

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
    if 'user' not in session:
        return redirect(url_for('login'))
    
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

@app.route('/edit_instrument/<uuid>', methods=['GET', 'POST'])
def edit_instrument(uuid):
    if 'user' not in session:
        return redirect(url_for('login'))

    instruments_list = get_instruments()  # Get all instruments
    instrument_to_edit = next((i for i in instruments_list if i['uuid'] == uuid), None)

    if not instrument_to_edit:
        flash('Instrument not found!', 'error')
        return redirect(url_for('instruments'))

    if request.method == 'POST':
        # Update the instrument details with the form data
        instrument_to_edit['brand'] = request.form['brand']
        instrument_to_edit['instrument_type'] = request.form['instrument_type']
        instrument_to_edit['serial_number'] = request.form['serial_number']
        instrument_to_edit['condition'] = request.form['condition']
        instrument_to_edit['checked_out'] = 'Yes' if 'checked_out' in request.form else 'No'
        instrument_to_edit['location'] = request.form['location']
        instrument_to_edit['student_name'] = request.form['student_name']
        instrument_to_edit['grad_year'] = request.form['grad_year']
        instrument_to_edit['student_id'] = request.form['student_id']
        instrument_to_edit['notes'] = request.form['notes']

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



@app.route('/delete_instrument/<uuid>', methods=['POST'])
def delete_instrument(uuid):
    if 'user' not in session:
        return redirect(url_for('login'))

    instruments_list = get_instruments()  # Get all instruments
    instrument_to_delete = next((i for i in instruments_list if i['uuid'] == uuid), None)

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

@app.route('/save_notes/<uuid>', methods=['POST'])
def save_notes(uuid):
    if 'user' not in session:
        return {'error': 'Unauthorized'}, 403

    instruments_list = get_instruments()  # Get all instruments
    instrument_to_edit = next((i for i in instruments_list if i['uuid'] == uuid), None)

    if not instrument_to_edit:
        return {'error': 'Instrument not found'}, 404

    # Get the new notes from the JSON request body
    data = request.get_json()
    new_notes = data.get('notes')

    # Update the instrument's notes
    instrument_to_edit['notes'] = new_notes

    # Save the updated instrument list back to the CSV file
    with open(INSTRUMENT_FILE, mode='w', newline='') as file:
        fieldnames = ['brand', 'instrument_type', 'serial_number', 'uuid', 'condition', 'checked_out', 'location', 'student_name', 'grad_year', 'student_id', 'notes', 'images']
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(instruments_list)

    return {'success': True}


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
    timestamp = req.get('timestamp') or datetime.now().isoformat()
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

    # Add to checkout history
    add_checkout_to_history(
        instrument_uuid=uuid,
        student_name=req.get('student_name', ''),
        student_email=req.get('student_email', ''),
        student_id=req.get('student_id', ''),
        grad_year=req.get('grad_year', ''),
        checkout_term=term,
        condition_images=req.get('condition_images', ''),
        action_type='checkout',
        admin_notes=f"Approved by {session['user']}" + (f" - Override previous checkout" if old_student else "")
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
    
    # Get history
    history = get_instrument_history(uuid)
    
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
@app.errorhandler(404)
def page_not_found(e):
    if 'user' in session or request.cookies.get('user'):
        return redirect(url_for('home'))
    else:
        return redirect(url_for('login'))

if __name__ == '__main__':
    # Start the backup timer if configured
    start_backup_timer()
    app.run(debug=DEBUG)
