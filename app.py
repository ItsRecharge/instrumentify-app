import os
import logging
import threading
import bcrypt
from pathlib import Path
from datetime import datetime, timedelta

from flask import Flask, render_template, request, redirect, url_for, session, send_file, jsonify, flash
from flask_wtf.csrf import CSRFProtect

_APP_DIR = os.path.dirname(os.path.abspath(__file__))


def _bootstrap_config():
    import shutil
    cfg_dir = os.path.join(_APP_DIR, 'config')
    ex_dir = os.path.join(_APP_DIR, 'config_example')
    needed = [
        'config.py', 'config_server.py', 'config_security.py',
        'config_integrations.py', 'config_landing_page.py',
    ]
    if not os.path.isdir(cfg_dir):
        shutil.copytree(ex_dir, cfg_dir)
        return
    for fname in needed:
        dest = os.path.join(cfg_dir, fname)
        if not os.path.exists(dest):
            shutil.copy2(os.path.join(ex_dir, fname), dest)

_bootstrap_config()

try:
    import importlib

    _config_module = importlib.import_module("config.config")
    for _name in dir(_config_module):
        if _name.isupper():
            globals()[_name] = getattr(_config_module, _name)  # pulls every all caps setting into this module
except Exception:
    print("ERROR: config/ could not be created. Check that config_example/ exists.")
    exit(1)  # nothing works without config so just die

for _env_key in ('GOOGLE_SHEETS_CREDENTIALS_FILE', 'EMAIL_ADDRESS', 'EMAIL_PASSWORD'):
    _env_val = os.environ.get(_env_key)
    if _env_val:
        globals()[_env_key] = _env_val  # env vars win over the config file (docker)

from app.models.user import UserModel
from app.models.instrument import InstrumentModel
from app.models.checkout import CheckoutHistory, SignupCodeManager

from app.services.email_service import EmailService, EmailedRequestTracker, ReturnReminderTracker, DailyAdminSummaryQueue
from app.services.google_sheets import GoogleSheetsService
from app.services.audit import AuditLogger, FeatureSettings

from app.utils.helpers import get_dropdown_values, allowed_file, validate_mime_type, compute_due_date_for_term


app = Flask(__name__)
app.secret_key = SECRET_KEY

if globals().get('SECURITY_CSRF_ENABLED', True):
    csrf = CSRFProtect(app)
    app.config['WTF_CSRF_ENABLED'] = True
    app.config['WTF_CSRF_TIME_LIMIT'] = 3600  # 1hr, forms left open longer get a csrf error
    app.logger.info("CSRF Protection: ENABLED")
else:
    app.config['WTF_CSRF_ENABLED'] = False
    app.logger.warning("CSRF Protection: DISABLED (NOT RECOMMENDED for production)")

app.config['APP_NAME'] = APP_NAME
app.config['DEBUG'] = DEBUG
app.config['MAX_CONTENT_LENGTH'] = SECURITY_MAX_UPLOAD_SIZE_MB * 1024 * 1024

config_vars = [k for k in dir() if k.isupper() and not k.startswith('_')]  # copy all the config globals into app.config
for var in config_vars:
    if var in globals():
        app.config[var] = globals()[var]

if SECURITY_SECURE_SESSIONS:
    app.config['SESSION_COOKIE_SECURE'] = SECURITY_SESSION_COOKIE_SECURE
    app.config['SESSION_COOKIE_HTTPONLY'] = SECURITY_SESSION_COOKIE_HTTPONLY
    app.config['SESSION_COOKIE_SAMESITE'] = SECURITY_SESSION_COOKIE_SAMESITE


BASE_DIR = os.path.dirname(os.path.abspath(__file__))

def is_first_run():
    return not os.path.exists(os.path.join(BASE_DIR, 'data', '.initialized'))
LOGS_DIR = os.path.join(BASE_DIR, 'logs')
os.makedirs(LOGS_DIR, exist_ok=True)

from logging.handlers import RotatingFileHandler

detailed_formatter = logging.Formatter(
    '%(asctime)s - %(name)s - [%(levelname)s] - %(filename)s:%(lineno)d - %(funcName)s() - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

main_handler = RotatingFileHandler(os.path.join(LOGS_DIR, 'app.log'), maxBytes=10*1024*1024, backupCount=10)  #10mb x 10
main_handler.setFormatter(detailed_formatter)
main_handler.setLevel(logging.DEBUG)

error_handler = RotatingFileHandler(os.path.join(LOGS_DIR, 'errors.log'), maxBytes=5*1024*1024, backupCount=5)
error_handler.setFormatter(detailed_formatter)
error_handler.setLevel(logging.ERROR)



email_handler = RotatingFileHandler(os.path.join(LOGS_DIR, 'email.log'), maxBytes=5*1024*1024, backupCount=5)
email_handler.setFormatter(detailed_formatter)
email_handler.setLevel(logging.DEBUG)



console_handler = logging.StreamHandler()
console_formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s', datefmt='%H:%M:%S')
console_handler.setFormatter(console_formatter)
console_handler.setLevel(logging.INFO)

app.logger.setLevel(logging.DEBUG)
app.logger.addHandler(main_handler)
app.logger.addHandler(error_handler)
app.logger.addHandler(console_handler)


email_logger = logging.getLogger('email')
email_logger.setLevel(logging.DEBUG)

email_logger.addHandler(email_handler)
email_logger.addHandler(error_handler)
email_logger.propagate = False  # or every email line shows up twice

app.logger.info("="*80)
app.logger.info("=== APPLICATION STARTED (REFACTORED) ===")
app.logger.info(f"=== Working Directory: {BASE_DIR} ===")
app.logger.info(f"=== Email Enabled: {EMAIL_ENABLED} ===")
app.logger.info(f"=== Google Sheets Enabled: {GOOGLE_SHEETS_ENABLED} ===")
app.logger.info(f"=== Rate Limiting: {SECURITY_RATE_LIMITING_ENABLED} ===")
app.logger.info("="*80)


UPLOAD_FOLDER = os.path.join(BASE_DIR, UPLOAD_FOLDER_NAME)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
os.makedirs(UPLOAD_FOLDER, exist_ok=True)



DATA_DIR = os.path.join(BASE_DIR, 'data')
os.makedirs(DATA_DIR, exist_ok=True)



GOOGLE_SERVICE_ACCOUNT_DIR = os.path.join(BASE_DIR, 'google_ServiceAccount')
if not os.path.exists(GOOGLE_SERVICE_ACCOUNT_DIR):
    os.makedirs(GOOGLE_SERVICE_ACCOUNT_DIR, exist_ok=True)
    app.logger.warning("google_ServiceAccount/ folder created. Place your Google service account JSON file here to enable Google Sheets integration.")

elif GOOGLE_SHEETS_ENABLED and not any(f.endswith('.json') for f in os.listdir(GOOGLE_SERVICE_ACCOUNT_DIR) if os.path.isfile(os.path.join(GOOGLE_SERVICE_ACCOUNT_DIR, f))):
    app.logger.warning("Google Sheets is enabled but no JSON credentials found in google_ServiceAccount/. Add your service account JSON file.")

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


app.base_dir = BASE_DIR


def _resolve_admin_password_hash(raw_password):
    pw = str(raw_password or '').strip()
    if not pw:
        return ''
    if pw.startswith('$2'):  # already a bcrypt hash
        return pw
    return bcrypt.hashpw(pw.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')


admin_password_hash = _resolve_admin_password_hash(ADMIN_PASSWORD)
app.config['ADMIN_PASSWORD_HASH'] = admin_password_hash
app.config.pop('ADMIN_PASSWORD', None)  # dont keep the plain one around


app.user_model = UserModel(CSV_FILE, ADMIN_EMAIL, admin_password_hash, app.config)
app.instrument_model = InstrumentModel(INSTRUMENT_FILE, app.config)
app.checkout_history = CheckoutHistory(CHECKOUT_HISTORY_FILE)
app.signup_manager = SignupCodeManager(SIGNUP_CODES_FILE, SIGNUP_CODE_EXPIRATION_MINUTES)

from app.services.password_reset import PasswordResetTokenManager
PASSWORD_RESET_TOKENS_FILE = os.path.join(BASE_DIR, 'data', 'password_reset_tokens.csv')
PASSWORD_RESET_EXPIRATION_MINUTES = int(globals().get('PASSWORD_RESET_EXPIRATION_MINUTES', 60))
app.config['PASSWORD_RESET_EXPIRATION_MINUTES'] = PASSWORD_RESET_EXPIRATION_MINUTES
app.password_reset_manager = PasswordResetTokenManager(
    PASSWORD_RESET_TOKENS_FILE, expiration_minutes=PASSWORD_RESET_EXPIRATION_MINUTES,
)

app.email_service = EmailService(app.config, APP_NAME)
app.email_tracker = EmailedRequestTracker(EMAILED_REQUESTS_FILE)
app.renewal_email_tracker = EmailedRequestTracker(RENEWAL_EMAILED_FILE)
app.return_reminder_tracker = ReturnReminderTracker(RETURN_REMINDERS_FILE)
app.daily_summary_queue = DailyAdminSummaryQueue(DAILY_ADMIN_SUMMARY_FILE, DAILY_ADMIN_SUMMARY_SENT_FILE)
app.google_sheets = GoogleSheetsService(app.config, INSTRUMENT_FILE, instrument_model=app.instrument_model)
app.audit_logger = AuditLogger(AUDIT_LOG_FILE)
app.feature_settings = FeatureSettings(FEATURE_SETTINGS_FILE)

def _log_data_inventory():
    import csv as _csv
    to_count = [
        ('instruments.csv',     INSTRUMENT_FILE),
        ('checkout_history.csv', CHECKOUT_HISTORY_FILE),
        ('checkout_requests.csv', CHECKOUT_REQUESTS_FILE),
        ('renewal_requests.csv',  RENEWAL_REQUESTS_FILE),
        ('users.csv',            CSV_FILE),
    ]
    for label, path in to_count:
        if not os.path.exists(path):
            app.logger.info(f"[Data] {label}: file not present at {path}")
            continue
        try:
            with open(path, 'r', encoding='utf-8') as f:
                n = sum(1 for _ in _csv.DictReader(f))  # just for the startup log
            app.logger.info(f"[Data] {label} ({path}): {n} rows")
        except Exception as e:
            app.logger.warning(f"[Data] {label} ({path}): could not count rows ({e})")



_log_data_inventory()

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


_timer_lock = threading.Lock()
backup_timer = None

def schedule_backup():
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
    global backup_timer
    if GOOGLE_SHEETS_ENABLED and GOOGLE_SHEETS_BACKUP_MODE == 'timer':
        with _timer_lock:
            if backup_timer and backup_timer.is_alive():  # dont start a second one
                return
            backup_timer = threading.Timer(GOOGLE_SHEETS_BACKUP_INTERVAL, schedule_backup)
            backup_timer.daemon = True
            backup_timer.start()
        app.logger.info(f"[Backup Timer] Started with interval of {GOOGLE_SHEETS_BACKUP_INTERVAL} seconds")


checkout_refresh_timer = None


def schedule_checkout_refresh():
    global checkout_refresh_timer
    if GOOGLE_SHEETS_ENABLED and CHECKOUT_REQUESTS_AUTO_REFRESH_ENABLED:
        try:
            reqs = app.google_sheets.get_checkout_requests(
                app.instrument_model,
                include_processed=False,
                use_cache=False,
                cache_ttl=CHECKOUT_REQUESTS_REFRESH_INTERVAL
            )
            app.logger.info(f"[Checkout Refresh] Synced {len(reqs)} checkout request(s) at {datetime.now()}")
        except Exception as e:
            app.logger.error(f"[Checkout Refresh] Error during scheduled refresh: {e}", exc_info=True)
        finally:
            with _timer_lock:
                checkout_refresh_timer = threading.Timer(CHECKOUT_REQUESTS_REFRESH_INTERVAL, schedule_checkout_refresh)
                checkout_refresh_timer.daemon = True
                checkout_refresh_timer.start()

def start_checkout_refresh_timer():
    global checkout_refresh_timer
    if GOOGLE_SHEETS_ENABLED and CHECKOUT_REQUESTS_AUTO_REFRESH_ENABLED:
        with _timer_lock:
            if checkout_refresh_timer and checkout_refresh_timer.is_alive():
                return
            checkout_refresh_timer = threading.Timer(CHECKOUT_REQUESTS_REFRESH_INTERVAL, schedule_checkout_refresh)
            checkout_refresh_timer.daemon = True
            checkout_refresh_timer.start()
        app.logger.info(f"[Checkout Refresh] Started with interval of {CHECKOUT_REQUESTS_REFRESH_INTERVAL} seconds")


renewal_refresh_timer = None
_RENEWAL_REFRESH_INTERVAL = globals().get('RENEWAL_REQUESTS_REFRESH_INTERVAL', 60)  # was 300
_RENEWAL_REFRESH_ENABLED = globals().get('RENEWAL_REQUESTS_AUTO_REFRESH_ENABLED', True)


def _auto_process_renewal_requests():
    from app.models.checkout import RenewalRequestTracker
    trk = RenewalRequestTracker(RENEWAL_REQUESTS_FILE)

    reqs = app.google_sheets.get_renewal_requests(
        app.instrument_model, include_processed=False, use_cache=False
    )
    auto = app.feature_settings.get('auto_renew_enabled', False)


    win_months = app.config.get('RENEWAL_WINDOW_MONTHS_BEFORE_END', 2)


    for req in reqs:
        inst = app.instrument_model.get_by_uuid(req.get('uuid', ''))

        if not inst:
            why_not = "The instrument UUID you entered was not found in our system."
        elif inst.get('checked_out') != 'Yes':
            why_not = "This instrument is not currently checked out."
        elif req.get('email_match') is False:  # is false not just falsy, none = nothing to compare
            why_not = "The email address you entered does not match our records for this instrument."
        elif req.get('id_match') is False:
            why_not = "The student ID you entered does not match our records for this instrument."
        elif req.get('email_match') is None and req.get('id_match') is None:
            app.logger.warning(
                f"[Renewal Auto] Row {req['row_number']} UUID {req.get('uuid')}: "
                "instrument record is missing both student_email and student_id - "
                "leaving as pending for admin review instead of auto-rejecting."
            )
            continue
        elif req.get('is_senior'):
            why_not = "Graduating seniors cannot renew — please return the instrument to the music department."
        elif req.get('window_ok') is False:
            due_txt = req.get('instrument_due_date', '') or 'your current due date'
            if req.get('window_reason') == 'too_early':
                why_not = (
                    f"Your renewal request was submitted more than {win_months} month(s) "
                    f"before your due date ({due_txt}). Please resubmit closer to the due date."
                )
            else:
                why_not = (
                    f"Your renewal request was submitted after your due date ({due_txt}). "
                    "Please contact the music department."
                )
        else:
            why_not = None

        if why_not:
            app.logger.warning(
                f"[Renewal Auto] DENY row={req['row_number']} uuid={req.get('uuid')} "
                f"reason={why_not!r} "
                f"submitted_email={req.get('student_email')!r} stored_email={inst.get('student_email') if inst else None!r} "
                f"submitted_id={req.get('student_id')!r} stored_id={inst.get('student_id') if inst else None!r}"
            )
            trk.save_status(req['row_number'], 'denied', why_not)  #deny first so a failed email doesnt leave it pending
            inst_txt = (
                f"{inst.get('brand', '')} {inst.get('instrument_type', '')}".strip()
                if inst else req.get('uuid', 'Unknown')
            )
            try:
                app.email_service.send_renewal_rejection(
                    req.get('student_email', ''),
                    req.get('student_name', 'Student'),
                    inst_txt,
                    why_not,
                )
            except Exception as err:
                app.logger.warning(f"[Renewal Auto] Could not send rejection email: {err}")
        elif auto:  # otherwise it waits for an admin
            from app.routes.instruments import _perform_renewal
            ok, res = _perform_renewal(
                inst,
                req.get('checkout_term', ''),
                'Auto-Renewal',
                req.get('condition_images', ''),
            )
            if ok:
                trk.save_status(req['row_number'], 'approved', f'auto-approved, new due: {res}')
                app.logger.info(f"[Renewal Auto] Auto-approved row {req['row_number']} for {req.get('uuid')}")
            else:
                trk.save_status(req['row_number'], 'denied', res)
                inst_txt = f"{inst.get('brand', '')} {inst.get('instrument_type', '')}".strip()
                try:
                    app.email_service.send_renewal_rejection(
                        req.get('student_email', ''),
                        req.get('student_name', 'Student'),
                        inst_txt,
                        res,
                    )
                except Exception as err:
                    app.logger.warning(f"[Renewal Auto] Could not send rejection email: {err}")

    app.google_sheets.invalidate_renewal_cache()  # so the requests page sees the new statuses


def schedule_renewal_refresh():
    global renewal_refresh_timer
    if GOOGLE_SHEETS_ENABLED and _RENEWAL_REFRESH_ENABLED:
        try:
            with app.app_context():  # timer thread, needs the context for current_app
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
    global renewal_refresh_timer
    if GOOGLE_SHEETS_ENABLED and _RENEWAL_REFRESH_ENABLED:
        with _timer_lock:
            if renewal_refresh_timer and renewal_refresh_timer.is_alive():
                return
            renewal_refresh_timer = threading.Timer(_RENEWAL_REFRESH_INTERVAL, schedule_renewal_refresh)
            renewal_refresh_timer.daemon = True
            renewal_refresh_timer.start()
        app.logger.info(f"[Renewal Refresh] Started with interval of {_RENEWAL_REFRESH_INTERVAL} seconds")



return_reminder_timer = None


def _parse_due_date(instrument):
    due_s = (instrument.get('due_date') or '').strip()
    co_s = (instrument.get('checkout_date') or '').strip()

    def _parse(value):
        try:
            return datetime.fromisoformat(value)
        except (ValueError, TypeError):
            return None

    if due_s:
        due_dt = _parse(due_s)
        if due_dt:
            return due_dt.date()

    if co_s:  # old rows have no due date, work it out from the checkout date
        co_dt = _parse(co_s)
        if co_dt:
            return compute_due_date_for_term(
                co_dt,
                instrument.get('checkout_term'),
                app.config,
                grad_year=instrument.get('grad_year')
            )


    return None



def _send_due_reminders():
    if not app.config.get('CHECKOUT_RETURN_REMINDERS_ENABLED', True):
        return


    def _stage_offsets():
        cfgd = app.config.get('CHECKOUT_REMINDER_STAGES')
        items = []
        if isinstance(cfgd, (list, tuple, set)):
            items = list(cfgd)
        elif isinstance(cfgd, str):
            items = [item.strip() for item in cfgd.split(',') if item.strip()]

        offs = []
        for item in items:
            try:
                offs.append(int(item))
            except (TypeError, ValueError):
                continue


        if not offs:
            try:
                offs = [int(app.config.get('CHECKOUT_REMINDER_DAYS_BEFORE', 0))]
            except (TypeError, ValueError):
                offs = [0]


        return sorted(set(offs), reverse=True)

    now = datetime.now()
    min_hour = app.config.get('CHECKOUT_REMINDER_SEND_HOUR', 8)
    if now.hour < min_hour:  # no emails at 3am
        return

    offsets = _stage_offsets()
    today = now.date()


    for inst in app.instrument_model.get_all():
        if inst.get('checked_out') != 'Yes':
            continue

        due = _parse_due_date(inst)
        if not due:
            continue

        days_left = (due - today).days


        hits = [offset for offset in offsets if days_left == offset]  # exact day match only, this runs every hour
        if hits:
            stage = hits[0]
        else:
            late_every = int(app.config.get('LATE_EMAIL_INTERVAL_DAYS', 0) or 0)
            if (late_every > 0  #overdue reminders every n days after
                    and days_left < 0
                    and abs(days_left) % late_every == 0):
                stage = days_left
            else:
                continue

        rkey = f"{due.isoformat()}|{stage}"  # due date in the key so a renewal resets the reminders
        if app.return_reminder_tracker.was_sent(inst.get('uuid'), rkey):
            continue



        stu_email = (inst.get('student_email') or '').strip()
        if not stu_email:
            continue

        info = {
            'brand': inst.get('brand', 'N/A'),
            'type': inst.get('instrument_type', 'N/A'),
            'uuid': inst.get('uuid', 'N/A'),
        }

        ok = app.email_service.send_return_reminder(
            stu_email,
            inst.get('student_name', 'Student'),
            info,
            due,
            days_until_due=days_left,
        )

        if ok:
            app.return_reminder_tracker.mark_sent(inst.get('uuid'), rkey)


def schedule_return_reminders():
    global return_reminder_timer
    try:
        _send_due_reminders()
    except Exception as e:
        app.logger.error(f"Error while sending return reminders: {e}", exc_info=True)
    finally:
        every = app.config.get('CHECKOUT_REMINDER_INTERVAL_SECONDS', 3600)
        with _timer_lock:
            return_reminder_timer = threading.Timer(every, schedule_return_reminders)
            return_reminder_timer.daemon = True
            return_reminder_timer.start()


def start_return_reminder_timer():
    global return_reminder_timer
    if not app.config.get('CHECKOUT_RETURN_REMINDERS_ENABLED', True):
        return

    every = app.config.get('CHECKOUT_REMINDER_INTERVAL_SECONDS', 3600)
    _send_due_reminders()

    with _timer_lock:
        if return_reminder_timer and return_reminder_timer.is_alive():
            return
        return_reminder_timer = threading.Timer(every, schedule_return_reminders)
        return_reminder_timer.daemon = True
        return_reminder_timer.start()
    app.logger.info(f"[Return Reminders] Started with interval of {every} seconds")



admin_summary_timer = None


def _send_admin_daily_summary_if_due():
    if not app.config.get('EMAIL_ENABLED', False):
        return

    if app.config.get('EMAIL_ADMIN_NOTIFICATION_MODE', 'daily_summary') != 'daily_summary':
        return

    now = datetime.now()
    hr = app.config.get('EMAIL_DAILY_SUMMARY_HOUR', 18)
    if now.hour < hr:  # if now.hour != hr:
        return

    day = now.date()
    if app.daily_summary_queue.was_sent(day):
        return

    queued = app.daily_summary_queue.get_for_date(day)
    if not queued:
        return

    admins = app.user_model.get_all_emails()
    if not admins:
        app.logger.warning("Daily summary skipped: no admin emails configured")
        return

    ok = app.email_service.send_admin_daily_summary(admins, queued, day)
    if ok:
        app.daily_summary_queue.mark_sent(day)
        app.daily_summary_queue.clear_date(day)  # mark sent first then clear



def schedule_admin_daily_summary():
    global admin_summary_timer
    try:
        _send_admin_daily_summary_if_due()
    except Exception as e:
        app.logger.error(f"Error while sending daily summary: {e}", exc_info=True)
    finally:
        every = max(900, app.config.get('CHECKOUT_REMINDER_INTERVAL_SECONDS', 3600))
        admin_summary_timer = threading.Timer(every, schedule_admin_daily_summary)
        admin_summary_timer.daemon = True
        admin_summary_timer.start()



def start_admin_daily_summary_timer():
    global admin_summary_timer
    if app.config.get('EMAIL_ADMIN_NOTIFICATION_MODE', 'daily_summary') != 'daily_summary':
        return

    every = max(900, app.config.get('CHECKOUT_REMINDER_INTERVAL_SECONDS', 3600))
    _send_admin_daily_summary_if_due()
    with _timer_lock:
        if admin_summary_timer and admin_summary_timer.is_alive():
            return
        admin_summary_timer = threading.Timer(every, schedule_admin_daily_summary)
        admin_summary_timer.daemon = True
        admin_summary_timer.start()
    app.logger.info(f"[Admin Daily Summary] Started with interval of {every} seconds")


@app.context_processor
def inject_app_name():
    return {'APP_NAME': APP_NAME, 'now': datetime.now()}

@app.template_filter('as_datetime')
def as_datetime(date_string):
    try:
        return datetime.fromisoformat(date_string)
    except (ValueError, TypeError):
        return None


@app.before_request
def check_user_authentication():
    if is_first_run():  # only the setup pages work until setup is done
        ep = request.endpoint or ''
        ok = (
            ep.startswith('static') or
            ep in ('auth.login', 'setup.index', 'setup.load_step',
                         'setup.submit_step', 'setup.status',
                         'setup.finish', 'setup.generate_secret',
                         'setup.upload_credentials', 'setup.upload_favicon')
        )
        if not ok:
            return redirect(url_for('auth.login'))
        return None

    public_eps = ['auth.login', 'auth.signup', 'static', 'index', 'public_catalog', 'catalog', 'features']
    if request.endpoint and request.endpoint.startswith('api.'):  # api routes check the session themselves
        return None
    if 'user' not in session:
        ep = request.endpoint or ''
        if ep not in public_eps and not ep.startswith('static'):
            flash('Please sign in to access that page.', 'info')
            return redirect(url_for('auth.login'))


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



_BACKGROUND_JOBS_STARTED = False
_BACKGROUND_JOBS_LOCK_FILE = os.path.join(LOGS_DIR, '.background_jobs.lock')



def _acquire_background_jobs_lock():
    import fcntl
    try:
        lockfd = os.open(_BACKGROUND_JOBS_LOCK_FILE, os.O_CREAT | os.O_RDWR, 0o644)
    except OSError as e:
        app.logger.warning(f"Could not open background jobs lock file: {e}")
        return False
    try:
        fcntl.flock(lockfd, fcntl.LOCK_EX | fcntl.LOCK_NB)  # only one gunicorn worker runs the timers
    except BlockingIOError:
        os.close(lockfd)
        return False
    os.write(lockfd, f"{os.getpid()}\n".encode())
    app._background_jobs_lock_fd = lockfd  # keep the fd open or the lock goes away
    return True


def _start_background_jobs():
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


_start_background_jobs()


@app.route('/')
def index():
    if not LANDING_PAGE_ENABLED:
        return redirect(url_for('auth.login'))

    st = app.instrument_model.get_stats()


    return render_template('public_landing.html',
                         total_instruments=st['total'],
                         available_instruments=st['available'],
                         checked_out_instruments=st['checked_out'],
                         config=app.config)

@app.route('/catalog')
def public_catalog():
    if not PUBLIC_CATALOG_ENABLED:
        return redirect(url_for('auth.login'))

    instrs = app.instrument_model.get_all()
    types = sorted(list(set(i.get('instrument_type', '') for i in instrs if i.get('instrument_type'))))  # types = sorted(set(i['instrument_type'] for i in instrs))

    return render_template('public_catalog.html',
                         instruments=instrs,
                         instrument_types=types,
                         config=app.config)


@app.route('/features')
def features():
    if not app.config.get('FEATURES_PAGE_ENABLED', True):
        return redirect(url_for('index'))

    return render_template('features.html', config=app.config)


@app.errorhandler(404)
def page_not_found(e):
    app.logger.warning(f"404 Not Found: {request.method} {request.path} (referrer={request.referrer or '-'})")
    return render_template('404.html', config=app.config), 404

@app.errorhandler(403)
def forbidden(e):
    app.logger.warning(f"403 Forbidden: {e}")
    return render_template('403.html', config=app.config), 403

@app.errorhandler(413)
def payload_too_large(e):
    app.logger.warning(f"413 Payload Too Large: {request.method} {request.path}")
    mb = app.config.get('SECURITY_MAX_UPLOAD_SIZE_MB', 10)
    return render_template('413.html', config=app.config, max_upload_mb=mb), 413


@app.errorhandler(500)
def internal_server_error(e):
    import uuid as _uuid
    rid = _uuid.uuid4().hex[:8]  # short id so ppl can send it to me
    app.logger.error(
        f"Internal server error [request_id={rid}] {request.method} {request.path}: {e}",
        exc_info=True,
    )
    return render_template('500.html', config=app.config, request_id=rid), 500


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5001, debug=DEBUG)  # 5000 is taken by airplay on mac
