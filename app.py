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
import bcrypt
from pathlib import Path
from datetime import datetime, timedelta

from flask import Flask, render_template, request, redirect, url_for, session, send_file, jsonify, flash
from flask_wtf.csrf import CSRFProtect

# Bootstrap config directory before importing — copies config_example/ if config/ is absent
_APP_DIR = os.path.dirname(os.path.abspath(__file__))

def _bootstrap_config():
    import shutil
    config_dir = os.path.join(_APP_DIR, 'config')
    example_dir = os.path.join(_APP_DIR, 'config_example')
    expected = [
        'config.py', 'config_server.py', 'config_security.py',
        'config_integrations.py', 'config_landing_page.py',
    ]
    if not os.path.isdir(config_dir):
        shutil.copytree(example_dir, config_dir)
        return
    for fname in expected:
        dst = os.path.join(config_dir, fname)
        if not os.path.exists(dst):
            shutil.copy2(os.path.join(example_dir, fname), dst)

_bootstrap_config()

try:
    # Load config/config.py directly to avoid requiring config/__init__.py
    # when /app/config is mounted from a host path.
    import importlib

    _config_module = importlib.import_module("config.config")
    for _name in dir(_config_module):
        if _name.isupper():
            globals()[_name] = getattr(_config_module, _name)
except Exception:
    print("ERROR: config/ could not be created. Check that config_example/ exists.")
    exit(1)

# Allow secrets to be overridden by environment variables without editing
# config files. Keeps the on-disk config single-line (so the admin settings
# page can persist edits via regex) while still letting production deployments
# inject credentials through the environment.
for _env_key in ('GOOGLE_SHEETS_CREDENTIALS_FILE', 'EMAIL_ADDRESS', 'EMAIL_PASSWORD'):
    _env_val = os.environ.get(_env_key)
    if _env_val:
        globals()[_env_key] = _env_val

# Import models
from app.models.user import UserModel
from app.models.instrument import InstrumentModel
from app.models.checkout import CheckoutHistory, SignupCodeManager

# Import services
from app.services.email_service import EmailService, EmailedRequestTracker, ReturnReminderTracker, DailyAdminSummaryQueue
from app.services.google_sheets import GoogleSheetsService
from app.services.audit import AuditLogger, FeatureSettings

# Import utilities
from app.utils.helpers import get_dropdown_values, allowed_file, validate_mime_type, compute_due_date_for_term

# ============================================
# APPLICATION INITIALIZATION
# ============================================

app = Flask(__name__)
app.secret_key = SECRET_KEY

# Initialize CSRF Protection (configurable via SECURITY_CSRF_ENABLED)
if globals().get('SECURITY_CSRF_ENABLED', True):
    csrf = CSRFProtect(app)
    app.config['WTF_CSRF_ENABLED'] = True
    # Keep CSRF tokens short-lived to reduce replay risk from stale pages.
    app.config['WTF_CSRF_TIME_LIMIT'] = 3600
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
    if var in globals():
        app.config[var] = globals()[var]

# Session security settings
if SECURITY_SECURE_SESSIONS:
    app.config['SESSION_COOKIE_SECURE'] = SECURITY_SESSION_COOKIE_SECURE
    app.config['SESSION_COOKIE_HTTPONLY'] = SECURITY_SESSION_COOKIE_HTTPONLY
    app.config['SESSION_COOKIE_SAMESITE'] = SECURITY_SESSION_COOKIE_SAMESITE

# ============================================
# LOGGING SETUP
# ============================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

def is_first_run():
    """Return True if the onboarding wizard has not been completed."""
    return not os.path.exists(os.path.join(BASE_DIR, 'data', '.initialized'))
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
# Don't propagate to root and don't double-attach the main handler — without
# these, every email log line ends up in app.log twice (once from the email
# logger, once via root after propagation).
# Also attach error_handler so SMTP failures show up in errors.log, not just
# email.log (otherwise the dedicated errors log misses email outages).
email_logger = logging.getLogger('email')
email_logger.setLevel(logging.DEBUG)
email_logger.addHandler(email_handler)
email_logger.addHandler(error_handler)
email_logger.propagate = False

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
RENEWAL_REQUESTS_FILE = os.path.join(BASE_DIR, globals().get('RENEWAL_REQUESTS_CSV_FILENAME', 'data/renewal_requests.csv'))
RENEWAL_EMAILED_FILE = os.path.join(BASE_DIR, globals().get('RENEWAL_EMAILED_CSV_FILENAME', 'data/renewal_emailed.csv'))
SIGNUP_CODES_FILE = os.path.join(BASE_DIR, SIGNUP_CODES_CSV_FILENAME)
FEATURE_SETTINGS_FILE = os.path.join(BASE_DIR, 'feature_settings.json')
AUDIT_LOG_FILE = os.path.join(LOGS_DIR, 'audit.log')
EMAILED_REQUESTS_FILE = os.path.join(BASE_DIR, EMAILED_REQUESTS_CSV_FILENAME)
RETURN_REMINDERS_FILE = os.path.join(BASE_DIR, RETURN_REMINDERS_CSV_FILENAME)
DAILY_ADMIN_SUMMARY_FILE = os.path.join(BASE_DIR, DAILY_ADMIN_SUMMARY_CSV_FILENAME)
DAILY_ADMIN_SUMMARY_SENT_FILE = os.path.join(BASE_DIR, DAILY_ADMIN_SUMMARY_SENT_LOG)

# ============================================
# INITIALIZE MODELS & SERVICES
# ============================================

# Store BASE_DIR in app for later use
app.base_dir = BASE_DIR


def _resolve_admin_password_hash(raw_password):
    """Normalize admin credential to a bcrypt hash."""
    password_value = str(raw_password or '').strip()
    if not password_value:
        return ''
    if password_value.startswith('$2'):
        return password_value
    return bcrypt.hashpw(password_value.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')


admin_password_hash = _resolve_admin_password_hash(ADMIN_PASSWORD)
app.config['ADMIN_PASSWORD_HASH'] = admin_password_hash
app.config.pop('ADMIN_PASSWORD', None)

# Initialize models
app.user_model = UserModel(CSV_FILE, ADMIN_EMAIL, admin_password_hash, app.config)
app.instrument_model = InstrumentModel(INSTRUMENT_FILE, app.config)
app.checkout_history = CheckoutHistory(CHECKOUT_HISTORY_FILE)
app.signup_manager = SignupCodeManager(SIGNUP_CODES_FILE, SIGNUP_CODE_EXPIRATION_MINUTES)

# Password-reset tokens. Stored as SHA-256 hashes alongside email + expiry.
from app.services.password_reset import PasswordResetTokenManager
PASSWORD_RESET_TOKENS_FILE = os.path.join(BASE_DIR, 'data', 'password_reset_tokens.csv')
PASSWORD_RESET_EXPIRATION_MINUTES = int(globals().get('PASSWORD_RESET_EXPIRATION_MINUTES', 60))
app.config['PASSWORD_RESET_EXPIRATION_MINUTES'] = PASSWORD_RESET_EXPIRATION_MINUTES
app.password_reset_manager = PasswordResetTokenManager(
    PASSWORD_RESET_TOKENS_FILE, expiration_minutes=PASSWORD_RESET_EXPIRATION_MINUTES,
)

# Initialize services
app.email_service = EmailService(app.config, APP_NAME)
app.email_tracker = EmailedRequestTracker(EMAILED_REQUESTS_FILE)
app.renewal_email_tracker = EmailedRequestTracker(RENEWAL_EMAILED_FILE)
app.return_reminder_tracker = ReturnReminderTracker(RETURN_REMINDERS_FILE)
app.daily_summary_queue = DailyAdminSummaryQueue(DAILY_ADMIN_SUMMARY_FILE, DAILY_ADMIN_SUMMARY_SENT_FILE)
app.google_sheets = GoogleSheetsService(app.config, INSTRUMENT_FILE, instrument_model=app.instrument_model)
app.audit_logger = AuditLogger(AUDIT_LOG_FILE)
app.feature_settings = FeatureSettings(FEATURE_SETTINGS_FILE)

# Surface what data the container is actually reading at boot. If the user
# pulls a fresh image and sees non-zero row counts here, it means the host
# volume (or a previously bind-mounted directory) still has data that may be
# stale from earlier testing — see docs/CLEANING_DEPLOYED_DATA.md.
def _log_data_inventory():
    import csv as _csv
    files_to_count = [
        ('instruments.csv',     INSTRUMENT_FILE),
        ('checkout_history.csv', CHECKOUT_HISTORY_FILE),
        ('checkout_requests.csv', CHECKOUT_REQUESTS_FILE),
        ('renewal_requests.csv',  RENEWAL_REQUESTS_FILE),
        ('users.csv',            CSV_FILE),
    ]
    for label, path in files_to_count:
        if not os.path.exists(path):
            app.logger.info(f"[Data] {label}: file not present at {path}")
            continue
        try:
            with open(path, 'r', encoding='utf-8') as f:
                rows = sum(1 for _ in _csv.DictReader(f))
            app.logger.info(f"[Data] {label} ({path}): {rows} rows")
        except Exception as e:
            app.logger.warning(f"[Data] {label} ({path}): could not count rows ({e})")

_log_data_inventory()

# Initialize storage manager
app.storage_manager = None
if STORAGE_MANAGEMENT_ENABLED:
    try:
        from app.services.storage_manager import init_storage_manager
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

_timer_lock = threading.Lock()
backup_timer = None

def schedule_backup():
    """Schedule periodic backup to Google Sheets."""
    global backup_timer
    if GOOGLE_SHEETS_ENABLED and GOOGLE_SHEETS_BACKUP_MODE == 'timer':
        try:
            app.google_sheets.push_instruments()
            app.logger.info(f"[Backup Timer] Backup completed at {datetime.now()}")
        except Exception as e:
            app.logger.error(f"[Backup Timer] Error during scheduled backup: {e}", exc_info=True)
        finally:
            with _timer_lock:
                backup_timer = threading.Timer(GOOGLE_SHEETS_BACKUP_INTERVAL, schedule_backup)
                backup_timer.daemon = True
                backup_timer.start()

def start_backup_timer():
    """Start the backup timer if configured."""
    global backup_timer
    if GOOGLE_SHEETS_ENABLED and GOOGLE_SHEETS_BACKUP_MODE == 'timer':
        with _timer_lock:
            if backup_timer and backup_timer.is_alive():
                return
            backup_timer = threading.Timer(GOOGLE_SHEETS_BACKUP_INTERVAL, schedule_backup)
            backup_timer.daemon = True
            backup_timer.start()
        app.logger.info(f"[Backup Timer] Started with interval of {GOOGLE_SHEETS_BACKUP_INTERVAL} seconds")

# ============================================
# CHECKOUT REQUESTS AUTO-REFRESH SCHEDULER
# ============================================

checkout_refresh_timer = None

def schedule_checkout_refresh():
    """Schedule periodic refresh of checkout requests from Google Forms."""
    global checkout_refresh_timer
    if GOOGLE_SHEETS_ENABLED and CHECKOUT_REQUESTS_AUTO_REFRESH_ENABLED:
        try:
            # Pull fresh checkout requests and cache them
            requests = app.google_sheets.get_checkout_requests(
                app.instrument_model,
                include_processed=False,
                use_cache=False,  # Force fresh pull from Google Sheets
                cache_ttl=CHECKOUT_REQUESTS_REFRESH_INTERVAL
            )
            app.logger.info(f"[Checkout Refresh] Synced {len(requests)} checkout request(s) at {datetime.now()}")
        except Exception as e:
            app.logger.error(f"[Checkout Refresh] Error during scheduled refresh: {e}", exc_info=True)
        finally:
            with _timer_lock:
                checkout_refresh_timer = threading.Timer(CHECKOUT_REQUESTS_REFRESH_INTERVAL, schedule_checkout_refresh)
                checkout_refresh_timer.daemon = True
                checkout_refresh_timer.start()

def start_checkout_refresh_timer():
    """Start the checkout refresh timer if configured."""
    global checkout_refresh_timer
    if GOOGLE_SHEETS_ENABLED and CHECKOUT_REQUESTS_AUTO_REFRESH_ENABLED:
        with _timer_lock:
            if checkout_refresh_timer and checkout_refresh_timer.is_alive():
                return
            checkout_refresh_timer = threading.Timer(CHECKOUT_REQUESTS_REFRESH_INTERVAL, schedule_checkout_refresh)
            checkout_refresh_timer.daemon = True
            checkout_refresh_timer.start()
        app.logger.info(f"[Checkout Refresh] Started with interval of {CHECKOUT_REQUESTS_REFRESH_INTERVAL} seconds")

# ============================================
# RENEWAL REQUEST SCHEDULER
# ============================================

renewal_refresh_timer = None
_RENEWAL_REFRESH_INTERVAL = globals().get('RENEWAL_REQUESTS_REFRESH_INTERVAL', 60)
_RENEWAL_REFRESH_ENABLED = globals().get('RENEWAL_REQUESTS_AUTO_REFRESH_ENABLED', True)


def _auto_process_renewal_requests():
    """Auto-reject invalid/senior requests. Auto-approve valid ones if auto_renew_enabled."""
    from app.models.checkout import RenewalRequestTracker
    tracker = RenewalRequestTracker(RENEWAL_REQUESTS_FILE)

    reqs = app.google_sheets.get_renewal_requests(
        app.instrument_model, include_processed=False, use_cache=False
    )
    auto_renew = app.feature_settings.get('auto_renew_enabled', False)

    window_months = app.config.get('RENEWAL_WINDOW_MONTHS_BEFORE_END', 2)

    for req in reqs:
        instrument = app.instrument_model.get_by_uuid(req.get('uuid', ''))

        if not instrument:
            rejection = "The instrument UUID you entered was not found in our system."
        elif instrument.get('checked_out') != 'Yes':
            rejection = "This instrument is not currently checked out."
        elif req.get('email_match') is False:
            rejection = "The email address you entered does not match our records for this instrument."
        elif req.get('id_match') is False:
            rejection = "The student ID you entered does not match our records for this instrument."
        elif req.get('email_match') is None and req.get('id_match') is None:
            app.logger.warning(
                f"[Renewal Auto] Row {req['row_number']} UUID {req.get('uuid')}: "
                "instrument record is missing both student_email and student_id - "
                "leaving as pending for admin review instead of auto-rejecting."
            )
            continue
        elif req.get('is_senior'):
            rejection = "Graduating seniors cannot renew — please return the instrument to the music department."
        elif req.get('window_ok') is False:
            due_display = req.get('instrument_due_date', '') or 'your current due date'
            if req.get('window_reason') == 'too_early':
                rejection = (
                    f"Your renewal request was submitted more than {window_months} month(s) "
                    f"before your due date ({due_display}). Please resubmit closer to the due date."
                )
            else:
                rejection = (
                    f"Your renewal request was submitted after your due date ({due_display}). "
                    "Please contact the music department."
                )
        else:
            rejection = None

        if rejection:
            app.logger.warning(
                f"[Renewal Auto] DENY row={req['row_number']} uuid={req.get('uuid')} "
                f"reason={rejection!r} "
                f"submitted_email={req.get('student_email')!r} stored_email={instrument.get('student_email') if instrument else None!r} "
                f"submitted_id={req.get('student_id')!r} stored_id={instrument.get('student_id') if instrument else None!r}"
            )
            tracker.save_status(req['row_number'], 'denied', rejection)
            instrument_display = (
                f"{instrument.get('brand', '')} {instrument.get('instrument_type', '')}".strip()
                if instrument else req.get('uuid', 'Unknown')
            )
            try:
                app.email_service.send_renewal_rejection(
                    req.get('student_email', ''),
                    req.get('student_name', 'Student'),
                    instrument_display,
                    rejection,
                )
            except Exception as email_err:
                app.logger.warning(f"[Renewal Auto] Could not send rejection email: {email_err}")
        elif auto_renew:
            from app.routes.instruments import _perform_renewal
            success, result = _perform_renewal(
                instrument,
                req.get('checkout_term', ''),
                'Auto-Renewal',
                req.get('condition_images', ''),
            )
            if success:
                tracker.save_status(req['row_number'], 'approved', f'auto-approved, new due: {result}')
                app.logger.info(f"[Renewal Auto] Auto-approved row {req['row_number']} for {req.get('uuid')}")
            else:
                tracker.save_status(req['row_number'], 'denied', result)
                instrument_display = f"{instrument.get('brand', '')} {instrument.get('instrument_type', '')}".strip()
                try:
                    app.email_service.send_renewal_rejection(
                        req.get('student_email', ''),
                        req.get('student_name', 'Student'),
                        instrument_display,
                        result,
                    )
                except Exception as email_err:
                    app.logger.warning(f"[Renewal Auto] Could not send rejection email: {email_err}")
        # else: leave as pending for admin review

    app.google_sheets.invalidate_renewal_cache()


def schedule_renewal_refresh():
    """Periodically poll renewal requests and auto-process them."""
    global renewal_refresh_timer
    if GOOGLE_SHEETS_ENABLED and _RENEWAL_REFRESH_ENABLED:
        try:
            # Timer callbacks run outside request context; push app context for any
            # downstream code paths that rely on current_app (for example renewal flows).
            with app.app_context():
                _auto_process_renewal_requests()
                app.logger.info(f"[Renewal Refresh] Processed renewal requests at {datetime.now()}")
        except Exception as e:
            app.logger.error(f"[Renewal Refresh] Error: {e}", exc_info=True)
        finally:
            with _timer_lock:
                renewal_refresh_timer = threading.Timer(_RENEWAL_REFRESH_INTERVAL, schedule_renewal_refresh)
                renewal_refresh_timer.daemon = True
                renewal_refresh_timer.start()


def start_renewal_refresh_timer():
    """Start the renewal refresh timer if configured."""
    global renewal_refresh_timer
    if GOOGLE_SHEETS_ENABLED and _RENEWAL_REFRESH_ENABLED:
        with _timer_lock:
            if renewal_refresh_timer and renewal_refresh_timer.is_alive():
                return
            renewal_refresh_timer = threading.Timer(_RENEWAL_REFRESH_INTERVAL, schedule_renewal_refresh)
            renewal_refresh_timer.daemon = True
            renewal_refresh_timer.start()
        app.logger.info(f"[Renewal Refresh] Started with interval of {_RENEWAL_REFRESH_INTERVAL} seconds")


# ============================================
# RETURN REMINDER SCHEDULER
# ============================================

return_reminder_timer = None


def _parse_due_date(instrument):
    """Resolve a due date from instrument fields with term-aware logic."""
    due_str = (instrument.get('due_date') or '').strip()
    checkout_str = (instrument.get('checkout_date') or '').strip()

    def _parse(value):
        try:
            return datetime.fromisoformat(value)
        except (ValueError, TypeError):
            return None

    if due_str:
        parsed_due = _parse(due_str)
        if parsed_due:
            return parsed_due.date()

    if checkout_str:
        checkout_dt = _parse(checkout_str)
        if checkout_dt:
            return compute_due_date_for_term(
                checkout_dt,
                instrument.get('checkout_term'),
                app.config,
                grad_year=instrument.get('grad_year')
            )

    return None


def _send_due_reminders():
    """Scan checked-out instruments and send reminders when due."""
    if not app.config.get('CHECKOUT_RETURN_REMINDERS_ENABLED', True):
        return

    def _stage_offsets():
        configured = app.config.get('CHECKOUT_REMINDER_STAGES')
        raw_items = []
        if isinstance(configured, (list, tuple, set)):
            raw_items = list(configured)
        elif isinstance(configured, str):
            raw_items = [item.strip() for item in configured.split(',') if item.strip()]

        offsets = []
        for item in raw_items:
            try:
                offsets.append(int(item))
            except (TypeError, ValueError):
                continue

        if not offsets:
            try:
                offsets = [int(app.config.get('CHECKOUT_REMINDER_DAYS_BEFORE', 0))]
            except (TypeError, ValueError):
                offsets = [0]

        return sorted(set(offsets), reverse=True)

    now = datetime.now()
    send_after_hour = app.config.get('CHECKOUT_REMINDER_SEND_HOUR', 8)
    if now.hour < send_after_hour:
        return

    reminder_offsets = _stage_offsets()
    today = now.date()

    for instrument in app.instrument_model.get_all():
        if instrument.get('checked_out') != 'Yes':
            continue

        due_date = _parse_due_date(instrument)
        if not due_date:
            continue

        days_until_due = (due_date - today).days

        # Determine whether this instrument gets an email today and which stage
        # to use for dedup-tracking.
        matching_offsets = [offset for offset in reminder_offsets if days_until_due == offset]
        if matching_offsets:
            stage_offset = matching_offsets[0]
        else:
            # Check recurring late emails: every N days after the due date.
            late_interval = int(app.config.get('LATE_EMAIL_INTERVAL_DAYS', 0) or 0)
            if (late_interval > 0
                    and days_until_due < 0
                    and abs(days_until_due) % late_interval == 0):
                stage_offset = days_until_due  # Each overdue day is its own tracking key
            else:
                continue

        reminder_key = f"{due_date.isoformat()}|{stage_offset}"
        if app.return_reminder_tracker.was_sent(instrument.get('uuid'), reminder_key):
            continue

        student_email = (instrument.get('student_email') or '').strip()
        if not student_email:
            continue

        instrument_info = {
            'brand': instrument.get('brand', 'N/A'),
            'type': instrument.get('instrument_type', 'N/A'),
            'uuid': instrument.get('uuid', 'N/A'),
        }

        sent = app.email_service.send_return_reminder(
            student_email,
            instrument.get('student_name', 'Student'),
            instrument_info,
            due_date,
            days_until_due=days_until_due,
        )

        if sent:
            app.return_reminder_tracker.mark_sent(instrument.get('uuid'), reminder_key)


def schedule_return_reminders():
    """Timer callback to send return reminders periodically."""
    global return_reminder_timer
    try:
        _send_due_reminders()
    except Exception as e:
        app.logger.error(f"Error while sending return reminders: {e}", exc_info=True)
    finally:
        interval = app.config.get('CHECKOUT_REMINDER_INTERVAL_SECONDS', 3600)
        with _timer_lock:
            return_reminder_timer = threading.Timer(interval, schedule_return_reminders)
            return_reminder_timer.daemon = True
            return_reminder_timer.start()


def start_return_reminder_timer():
    """Start the return reminder timer if enabled."""
    global return_reminder_timer
    if not app.config.get('CHECKOUT_RETURN_REMINDERS_ENABLED', True):
        return

    interval = app.config.get('CHECKOUT_REMINDER_INTERVAL_SECONDS', 3600)
    _send_due_reminders()
    with _timer_lock:
        if return_reminder_timer and return_reminder_timer.is_alive():
            return
        return_reminder_timer = threading.Timer(interval, schedule_return_reminders)
        return_reminder_timer.daemon = True
        return_reminder_timer.start()
    app.logger.info(f"[Return Reminders] Started with interval of {interval} seconds")

# ============================================
# DAILY ADMIN SUMMARY SCHEDULER
# ============================================

admin_summary_timer = None


def _send_admin_daily_summary_if_due():
    """Send one summary email per day when enabled and due."""
    if not app.config.get('EMAIL_ENABLED', False):
        return

    if app.config.get('EMAIL_ADMIN_NOTIFICATION_MODE', 'daily_summary') != 'daily_summary':
        return

    now = datetime.now()
    target_hour = app.config.get('EMAIL_DAILY_SUMMARY_HOUR', 18)
    if now.hour < target_hour:
        return

    summary_date = now.date()
    if app.daily_summary_queue.was_sent(summary_date):
        return

    pending = app.daily_summary_queue.get_for_date(summary_date)
    if not pending:
        return

    admin_emails = app.user_model.get_all_emails()
    if not admin_emails:
        app.logger.warning("Daily summary skipped: no admin emails configured")
        return

    sent = app.email_service.send_admin_daily_summary(admin_emails, pending, summary_date)
    if sent:
        app.daily_summary_queue.mark_sent(summary_date)
        app.daily_summary_queue.clear_date(summary_date)


def schedule_admin_daily_summary():
    """Timer callback to check and send the daily summary."""
    global admin_summary_timer
    try:
        _send_admin_daily_summary_if_due()
    except Exception as e:
        app.logger.error(f"Error while sending daily summary: {e}", exc_info=True)
    finally:
        interval = max(900, app.config.get('CHECKOUT_REMINDER_INTERVAL_SECONDS', 3600))
        admin_summary_timer = threading.Timer(interval, schedule_admin_daily_summary)
        admin_summary_timer.daemon = True
        admin_summary_timer.start()


def start_admin_daily_summary_timer():
    """Start the admin daily summary timer if the mode is enabled."""
    global admin_summary_timer
    if app.config.get('EMAIL_ADMIN_NOTIFICATION_MODE', 'daily_summary') != 'daily_summary':
        return

    interval = max(900, app.config.get('CHECKOUT_REMINDER_INTERVAL_SECONDS', 3600))
    _send_admin_daily_summary_if_due()
    with _timer_lock:
        if admin_summary_timer and admin_summary_timer.is_alive():
            return
        admin_summary_timer = threading.Timer(interval, schedule_admin_daily_summary)
        admin_summary_timer.daemon = True
        admin_summary_timer.start()
    app.logger.info(f"[Admin Daily Summary] Started with interval of {interval} seconds")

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
    """Global authentication check. Layer 1 = first-run gate. Layer 2 = normal auth."""
    # Layer 1: First-run gate — only login and setup routes are accessible
    if is_first_run():
        endpoint = request.endpoint or ''
        allowed = (
            endpoint.startswith('static') or
            endpoint in ('auth.login', 'setup.index', 'setup.load_step',
                         'setup.submit_step', 'setup.status',
                         'setup.finish', 'setup.generate_secret',
                         'setup.upload_credentials', 'setup.upload_favicon')
        )
        if not allowed:
            return redirect(url_for('auth.login'))
        return None

    # Layer 2: Normal auth gate (unchanged from original)
    allowed_routes = ['auth.login', 'auth.signup', 'static', 'index', 'public_catalog', 'catalog', 'features']
    if request.endpoint and request.endpoint.startswith('api.'):
        return None
    if 'user' not in session:
        endpoint = request.endpoint or ''
        if endpoint not in allowed_routes and not endpoint.startswith('static'):
            flash('Please sign in to access that page.', 'info')
            return redirect(url_for('auth.login'))

# ============================================
# REGISTER BLUEPRINTS
# ============================================

from app.routes.auth import auth_bp
from app.routes.admin import admin_bp
from app.routes.instruments import instruments_bp
from app.routes.checkout import checkout_bp
from app.routes.api import api_bp
from app.routes.setup import setup_bp

app.register_blueprint(auth_bp)
app.register_blueprint(admin_bp)
app.register_blueprint(instruments_bp)
app.register_blueprint(checkout_bp)
app.register_blueprint(api_bp)
app.register_blueprint(setup_bp)

# ============================================
# BACKGROUND JOBS STARTUP
# ============================================
# Run timers under any WSGI server (Gunicorn/uwsgi/etc), not just `python app.py`.
# A file-based lock + module-level guard ensures only ONE worker owns the timers
# even when multiple workers import this module.

_BACKGROUND_JOBS_STARTED = False
_BACKGROUND_JOBS_LOCK_FILE = os.path.join(LOGS_DIR, '.background_jobs.lock')


def _acquire_background_jobs_lock():
    """Try to acquire a stale-tolerant file lock for owning timers.

    Returns True if this process should run timers. Safe across Gunicorn workers:
    only one process succeeds; the rest skip. Stale locks (process gone) are
    reclaimed automatically.
    """
    import fcntl
    try:
        fd = os.open(_BACKGROUND_JOBS_LOCK_FILE, os.O_CREAT | os.O_RDWR, 0o644)
    except OSError as e:
        app.logger.warning(f"Could not open background jobs lock file: {e}")
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return False
    # Keep fd open for the lifetime of the process so the lock stays held.
    os.write(fd, f"{os.getpid()}\n".encode())
    app._background_jobs_lock_fd = fd
    return True


def _start_background_jobs():
    """Start all scheduled timers. Idempotent within a process."""
    global _BACKGROUND_JOBS_STARTED
    if _BACKGROUND_JOBS_STARTED:
        return
    if not app.config.get('BACKGROUND_JOBS_ENABLED', True):
        app.logger.info("Background jobs disabled via BACKGROUND_JOBS_ENABLED=False")
        _BACKGROUND_JOBS_STARTED = True
        return
    if not _acquire_background_jobs_lock():
        app.logger.info("Background jobs owned by another worker; skipping in this process")
        _BACKGROUND_JOBS_STARTED = True
        return

    app.logger.info(f"[Background Jobs] Starting timers in PID {os.getpid()}")
    start_backup_timer()
    start_checkout_refresh_timer()
    start_renewal_refresh_timer()
    start_return_reminder_timer()
    start_admin_daily_summary_timer()
    _BACKGROUND_JOBS_STARTED = True


# Start jobs at import time so WSGI deployments get them automatically.
# `python app.py` will also hit this path before app.run().
_start_background_jobs()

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
    """Handle 404 errors with a real 404 page so broken links are visible."""
    app.logger.warning(f"404 Not Found: {request.method} {request.path} (referrer={request.referrer or '-'})")
    return render_template('404.html', config=app.config), 404

@app.errorhandler(403)
def forbidden(e):
    """Handle 403 errors."""
    app.logger.warning(f"403 Forbidden: {e}")
    return render_template('403.html', config=app.config), 403

@app.errorhandler(413)
def payload_too_large(e):
    """Handle 413 Payload Too Large with a branded page."""
    app.logger.warning(f"413 Payload Too Large: {request.method} {request.path}")
    max_mb = app.config.get('SECURITY_MAX_UPLOAD_SIZE_MB', 10)
    return render_template('413.html', config=app.config, max_upload_mb=max_mb), 413


@app.errorhandler(500)
def internal_server_error(e):
    """Handle 500 errors with a short request id for support correlation."""
    import uuid as _uuid
    request_id = _uuid.uuid4().hex[:8]
    app.logger.error(
        f"Internal server error [request_id={request_id}] {request.method} {request.path}: {e}",
        exc_info=True,
    )
    return render_template('500.html', config=app.config, request_id=request_id), 500

# ============================================
# APPLICATION ENTRY POINT
# ============================================

if __name__ == '__main__':
    # Timers were already started at import time via _start_background_jobs().
    app.run(host='0.0.0.0', port=5001, debug=DEBUG)
