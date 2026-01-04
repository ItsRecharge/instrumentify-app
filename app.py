"""
Streamlined Flask application - Refactored for efficiency and maintainability.

All business logic has been extracted into modular components:
- app/models/ : Data models (user, instrument, checkout)
- app/services/ : External integrations (email, Google Sheets, audit)
- app/utils/ : Utilities (security, helpers)
- app/routes/ : Route handlers (organized by function)
"""

import os
import logging
import threading
from pathlib import Path
from datetime import datetime

from flask import Flask, render_template, request, redirect, url_for, session, make_response, send_file, jsonify
from flask_wtf.csrf import CSRFProtect

# Load configuration first
try:
    from config import *
except ImportError:
    print("ERROR: config.py not found. Please copy config.example.py to config.py and update settings.")
    exit(1)

# Import models
from app.models.user import UserModel
from app.models.instrument import InstrumentModel
from app.models.checkout import CheckoutHistory, SignupCodeManager

# Import services
from app.services.email_service import EmailService, EmailedRequestTracker
from app.services.google_sheets import GoogleSheetsService
from app.services.audit import AuditLogger, FeatureSettings

# Import utilities
from app.utils.helpers import get_dropdown_values, allowed_file, validate_mime_type

# ============================================
# APPLICATION INITIALIZATION
# ============================================

app = Flask(__name__)
app.secret_key = SECRET_KEY

# Initialize CSRF Protection (configurable via SECURITY_CSRF_ENABLED)
if globals().get('SECURITY_CSRF_ENABLED', True):
    csrf = CSRFProtect(app)
    app.config['WTF_CSRF_ENABLED'] = True
    app.config['WTF_CSRF_TIME_LIMIT'] = None  # No time limit for CSRF tokens
    app.logger.info("CSRF Protection: ENABLED")
else:
    app.config['WTF_CSRF_ENABLED'] = False
    app.logger.warning("CSRF Protection: DISABLED (NOT RECOMMENDED for production)")

# Set configuration
app.config['APP_NAME'] = APP_NAME
app.config['DEBUG'] = DEBUG
app.config['MAX_CONTENT_LENGTH'] = SECURITY_MAX_UPLOAD_SIZE_MB * 1024 * 1024

# Copy all config values to app.config for template access
config_vars = [k for k in dir() if k.isupper() and not k.startswith('_')]
for var in config_vars:
    try:
        app.config[var] = eval(var)
    except:
        pass

# Session security settings
if SECURITY_SECURE_SESSIONS:
    app.config['SESSION_COOKIE_SECURE'] = SECURITY_SESSION_COOKIE_SECURE
    app.config['SESSION_COOKIE_HTTPONLY'] = SECURITY_SESSION_COOKIE_HTTPONLY
    app.config['SESSION_COOKIE_SAMESITE'] = SECURITY_SESSION_COOKIE_SAMESITE

# ============================================
# LOGGING SETUP
# ============================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOGS_DIR = os.path.join(BASE_DIR, 'logs')
os.makedirs(LOGS_DIR, exist_ok=True)

# Configure logging
from logging.handlers import RotatingFileHandler

detailed_formatter = logging.Formatter(
    '%(asctime)s - %(name)s - [%(levelname)s] - %(filename)s:%(lineno)d - %(funcName)s() - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

# Main log
main_handler = RotatingFileHandler(os.path.join(LOGS_DIR, 'app.log'), maxBytes=10*1024*1024, backupCount=10)
main_handler.setFormatter(detailed_formatter)
main_handler.setLevel(logging.DEBUG)

# Error log
error_handler = RotatingFileHandler(os.path.join(LOGS_DIR, 'errors.log'), maxBytes=5*1024*1024, backupCount=5)
error_handler.setFormatter(detailed_formatter)
error_handler.setLevel(logging.ERROR)

# Email log
email_handler = RotatingFileHandler(os.path.join(LOGS_DIR, 'email.log'), maxBytes=5*1024*1024, backupCount=5)
email_handler.setFormatter(detailed_formatter)
email_handler.setLevel(logging.DEBUG)

# Console handler
console_handler = logging.StreamHandler()
console_formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s', datefmt='%H:%M:%S')
console_handler.setFormatter(console_formatter)
console_handler.setLevel(logging.INFO)

# Configure app logger
app.logger.setLevel(logging.DEBUG)
app.logger.addHandler(main_handler)
app.logger.addHandler(error_handler)
app.logger.addHandler(console_handler)

# Configure email logger
email_logger = logging.getLogger('email')
email_logger.setLevel(logging.DEBUG)
email_logger.addHandler(email_handler)
email_logger.addHandler(main_handler)

app.logger.info("="*80)
app.logger.info("=== APPLICATION STARTED (REFACTORED) ===")
app.logger.info(f"=== Working Directory: {BASE_DIR} ===")
app.logger.info(f"=== Email Enabled: {EMAIL_ENABLED} ===")
app.logger.info(f"=== Google Sheets Enabled: {GOOGLE_SHEETS_ENABLED} ===")
app.logger.info(f"=== Rate Limiting: {SECURITY_RATE_LIMITING_ENABLED} ===")
app.logger.info("="*80)

# ============================================
# FILE PATHS & STORAGE
# ============================================

UPLOAD_FOLDER = os.path.join(BASE_DIR, UPLOAD_FOLDER_NAME)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# Ensure data directory exists
DATA_DIR = os.path.join(BASE_DIR, 'data')
os.makedirs(DATA_DIR, exist_ok=True)

# Ensure google_ServiceAccount directory exists (for Google Sheets integration)
GOOGLE_SERVICE_ACCOUNT_DIR = os.path.join(BASE_DIR, 'google_ServiceAccount')
if not os.path.exists(GOOGLE_SERVICE_ACCOUNT_DIR):
    os.makedirs(GOOGLE_SERVICE_ACCOUNT_DIR, exist_ok=True)
    app.logger.warning("⚠️  google_ServiceAccount/ folder created. Place your Google service account JSON file here to enable Google Sheets integration.")
elif GOOGLE_SHEETS_ENABLED and not any(f.endswith('.json') for f in os.listdir(GOOGLE_SERVICE_ACCOUNT_DIR) if os.path.isfile(os.path.join(GOOGLE_SERVICE_ACCOUNT_DIR, f))):
    app.logger.warning("⚠️  Google Sheets is enabled but no JSON credentials found in google_ServiceAccount/. Add your service account JSON file.")

CSV_FILE = os.path.join(BASE_DIR, USERS_CSV_FILENAME)
INSTRUMENT_FILE = os.path.join(BASE_DIR, INSTRUMENTS_CSV_FILENAME)
CHECKOUT_HISTORY_FILE = os.path.join(BASE_DIR, CHECKOUT_HISTORY_FILENAME)
CHECKOUT_REQUESTS_FILE = os.path.join(BASE_DIR, CHECKOUT_REQUESTS_CSV_FILENAME)
SIGNUP_CODES_FILE = os.path.join(BASE_DIR, SIGNUP_CODES_CSV_FILENAME)
FEATURE_SETTINGS_FILE = os.path.join(BASE_DIR, 'feature_settings.json')
AUDIT_LOG_FILE = os.path.join(LOGS_DIR, 'audit.log')

# ============================================
# INITIALIZE MODELS & SERVICES
# ============================================

# Store BASE_DIR in app for later use
app.base_dir = BASE_DIR

# Initialize models
app.user_model = UserModel(CSV_FILE, ADMIN_EMAIL, ADMIN_PASSWORD, app.config)
app.instrument_model = InstrumentModel(INSTRUMENT_FILE, app.config)
app.checkout_history = CheckoutHistory(CHECKOUT_HISTORY_FILE)
app.signup_manager = SignupCodeManager(SIGNUP_CODES_FILE, SIGNUP_CODE_EXPIRATION_MINUTES)

# Initialize services
app.email_service = EmailService(app.config, APP_NAME)
app.email_tracker = EmailedRequestTracker(os.path.join(BASE_DIR, EMAILED_REQUESTS_CSV_FILENAME))
app.google_sheets = GoogleSheetsService(app.config, INSTRUMENT_FILE)
app.audit_logger = AuditLogger(AUDIT_LOG_FILE)
app.feature_settings = FeatureSettings(FEATURE_SETTINGS_FILE)

# Initialize storage manager
app.storage_manager = None
if STORAGE_MANAGEMENT_ENABLED:
    try:
        from storage_manager import init_storage_manager
        app.storage_manager = init_storage_manager(app, UPLOAD_FOLDER)
        app.logger.info("Storage manager initialized successfully")
    except ImportError:
        app.logger.warning("storage_manager module not found - storage management disabled")
        STORAGE_MANAGEMENT_ENABLED = False
    except Exception as e:
        app.logger.error(f"Failed to initialize storage manager: {e}")
        STORAGE_MANAGEMENT_ENABLED = False

# ============================================
# BACKUP SCHEDULER
# ============================================

backup_timer = None

def schedule_backup():
    """Schedule periodic backup to Google Sheets."""
    global backup_timer
    if GOOGLE_SHEETS_ENABLED and GOOGLE_SHEETS_BACKUP_MODE == 'timer':
        try:
            app.google_sheets.push_instruments()
            print(f"[Backup Timer] Backup completed at {datetime.now()}")
        except Exception as e:
            print(f"[Backup Timer] Error during scheduled backup: {e}")
        finally:
            backup_timer = threading.Timer(GOOGLE_SHEETS_BACKUP_INTERVAL, schedule_backup)
            backup_timer.daemon = True
            backup_timer.start()

def start_backup_timer():
    """Start the backup timer if configured."""
    global backup_timer
    if GOOGLE_SHEETS_ENABLED and GOOGLE_SHEETS_BACKUP_MODE == 'timer':
        backup_timer = threading.Timer(GOOGLE_SHEETS_BACKUP_INTERVAL, schedule_backup)
        backup_timer.daemon = True
        backup_timer.start()
        print(f"[Backup Timer] Started with interval of {GOOGLE_SHEETS_BACKUP_INTERVAL} seconds")

# ============================================
# TEMPLATE FILTERS & CONTEXT PROCESSORS
# ============================================

@app.context_processor
def inject_app_name():
    """Make APP_NAME available in all templates."""
    return {'APP_NAME': APP_NAME, 'now': datetime.now()}

@app.template_filter('as_datetime')
def as_datetime(date_string):
    """Convert ISO format string to datetime object."""
    try:
        return datetime.fromisoformat(date_string)
    except (ValueError, TypeError):
        return None

# ============================================
# AUTHENTICATION CHECK
# ============================================

@app.before_request
def check_user_authentication():
    """Global authentication check before every request."""
    allowed_routes = ['auth.login', 'auth.signup', 'static', 'index', 'public_catalog', 'catalog', 'features']
    
    if 'user' not in session:
        user = request.cookies.get('user')
        if user:
            # Verify user still exists
            if not app.user_model.exists_by_name(user):
                response = make_response(redirect(url_for('auth.login')))
                response.set_cookie('user', '', expires=0)
                return response
            # Restore session from cookie
            session['user'] = user
            session.permanent = True  # Make session permanent when restoring from cookie
            app.permanent_session_lifetime = timedelta(days=30)
        elif request.endpoint not in allowed_routes and not (request.endpoint and request.endpoint.startswith('static')):
            return redirect(url_for('auth.login'))

# ============================================
# REGISTER BLUEPRINTS
# ============================================

from app.routes.auth import auth_bp
from app.routes.admin import admin_bp
from app.routes.instruments import instruments_bp
from app.routes.checkout import checkout_bp
from app.routes.api import api_bp

app.register_blueprint(auth_bp)
app.register_blueprint(admin_bp)
app.register_blueprint(instruments_bp)
app.register_blueprint(checkout_bp)
app.register_blueprint(api_bp)

# ============================================
# PUBLIC ROUTES
# ============================================

@app.route('/')
def index():
    """Public landing page."""
    if not LANDING_PAGE_ENABLED:
        return redirect(url_for('auth.login'))
    
    stats = app.instrument_model.get_stats()
    
    return render_template('public_landing.html',
                         total_instruments=stats['total'],
                         available_instruments=stats['available'],
                         checked_out_instruments=stats['checked_out'],
                         config=app.config)

@app.route('/catalog')
def public_catalog():
    """Public catalog page."""
    if not PUBLIC_CATALOG_ENABLED:
        return redirect(url_for('auth.login'))
    
    instruments = app.instrument_model.get_all()
    instrument_types = sorted(list(set(i.get('instrument_type', '') for i in instruments if i.get('instrument_type'))))
    
    return render_template('public_catalog.html',
                         instruments=instruments,
                         instrument_types=instrument_types,
                         config=app.config)

@app.route('/features')
def features():
    """Features page."""
    if not app.config.get('FEATURES_PAGE_ENABLED', True):
        return redirect(url_for('index'))
    
    return render_template('features.html', config=app.config)

# ============================================
# ERROR HANDLERS
# ============================================

@app.errorhandler(404)
def page_not_found(e):
    """Handle 404 errors."""
    if 'user' in session or request.cookies.get('user'):
        return redirect(url_for('admin.dashboard'))
    else:
        return redirect(url_for('index'))

# ============================================
# APPLICATION ENTRY POINT
# ============================================

if __name__ == '__main__':
    start_backup_timer()
    app.run(host='0.0.0.0', port=5001, debug=DEBUG)
