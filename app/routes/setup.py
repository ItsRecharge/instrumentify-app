"""Setup wizard blueprint — handles first-run onboarding at /setup/*."""

import os
import re
import json
import secrets
import bcrypt
from pathlib import Path

from flask import (Blueprint, request, redirect, url_for, session,
                   render_template, jsonify, current_app, flash)
from werkzeug.utils import secure_filename

setup_bp = Blueprint('setup', __name__, url_prefix='/setup')


# ── helpers ───────────────────────────────────────────────────────────────────

def _data_dir():
    return os.path.join(current_app.base_dir, 'data')

def _initialized_path():
    return os.path.join(_data_dir(), '.initialized')

def _progress_path():
    return os.path.join(_data_dir(), '.setup_progress')

def _is_initialized():
    return os.path.exists(_initialized_path())

def _get_progress():
    p = _progress_path()
    if os.path.exists(p):
        with open(p) as f:
            return json.load(f)
    return {'current_step': 1, 'completed': []}

def _save_progress(current_step, completed):
    os.makedirs(_data_dir(), exist_ok=True)
    with open(_progress_path(), 'w') as f:
        json.dump({'current_step': current_step, 'completed': completed}, f)

def _require_setup_session():
    """Return error response tuple if not in a valid setup session, else None."""
    if _is_initialized():
        return jsonify({'ok': False, 'error': 'Already initialized'}), 403
    if 'user' not in session:
        return jsonify({'ok': False, 'error': 'Unauthorized'}), 401
    return None


# ── routes ────────────────────────────────────────────────────────────────────

@setup_bp.route('/')
def index():
    if _is_initialized():
        return redirect(url_for('admin.dashboard'))
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    progress = _get_progress()
    return render_template('setup/shell.html',
                           current_step=progress['current_step'],
                           total_steps=5,
                           config=current_app.config)


@setup_bp.route('/step/<int:n>', methods=['GET'])
def load_step(n):
    err = _require_setup_session()
    if err:
        return err
    if n < 1 or n > 5:
        return jsonify({'error': 'Invalid step'}), 400
    feature_settings = current_app.feature_settings.load() if hasattr(current_app, 'feature_settings') else {}

    # Resolve actual file presence so the upload buttons don't show a green
    # check just because a non-empty placeholder string is sitting in config.
    creds_path = current_app.config.get('GOOGLE_SHEETS_CREDENTIALS_FILE', '') or ''
    creds_present = bool(creds_path) and os.path.exists(creds_path)

    favicon_rel = current_app.config.get('FAVICON_PATH', '') or ''
    favicon_full = os.path.join(current_app.base_dir, 'static', favicon_rel) if favicon_rel else ''
    favicon_present = bool(favicon_full) and os.path.exists(favicon_full)

    return render_template(f'setup/step_{n}.html', config=current_app.config,
                           feature_settings=feature_settings,
                           creds_present=creds_present,
                           favicon_present=favicon_present)


@setup_bp.route('/step/<int:n>', methods=['POST'])
def submit_step(n):
    err = _require_setup_session()
    if err:
        return err
    data = request.get_json() or {}
    handlers = {1: _handle_step_1, 2: _handle_step_2,
                3: _handle_step_3, 4: _handle_step_4}
    if n not in handlers:
        return jsonify({'ok': False, 'errors': {'_': 'Invalid step'}}), 400
    errors = handlers[n](data)
    if errors:
        return jsonify({'ok': False, 'errors': errors})
    progress = _get_progress()
    completed = progress.get('completed', [])
    if n not in completed:
        completed.append(n)
    next_step = min(n + 1, 5)
    _save_progress(next_step, completed)
    return jsonify({'ok': True, 'next': next_step})


@setup_bp.route('/status')
def status():
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    return jsonify(_get_progress())


@setup_bp.route('/finish', methods=['POST'])
def finish():
    err = _require_setup_session()
    if err:
        return err
    progress = _get_progress()
    completed = progress.get('completed', [])
    missing = [s for s in [1, 2, 3] if s not in completed]
    if missing:
        return jsonify({'ok': False, 'error': f'Steps {missing} not completed'})
    os.makedirs(_data_dir(), exist_ok=True)
    Path(_initialized_path()).touch()
    try:
        os.remove(_progress_path())
    except OSError:
        pass
    flash('Setup complete! Sign in with your new admin credentials.', 'success')
    session.clear()
    return jsonify({'ok': True, 'redirect': url_for('auth.login')})


@setup_bp.route('/upload-credentials', methods=['POST'])
def upload_credentials():
    err = _require_setup_session()
    if err:
        return err
    if 'file' not in request.files:
        return jsonify({'ok': False, 'error': 'No file provided'}), 400
    f = request.files['file']
    if not f.filename.lower().endswith('.json'):
        return jsonify({'ok': False, 'error': 'File must be a .json file'}), 400
    try:
        content = f.read()
        json.loads(content)
    except (ValueError, UnicodeDecodeError):
        return jsonify({'ok': False, 'error': 'Not valid JSON — check the file and try again'}), 400
    sa_dir = os.path.join(current_app.base_dir, 'google_ServiceAccount')
    os.makedirs(sa_dir, exist_ok=True)
    filepath = os.path.join(sa_dir, 'service_account.json')
    with open(filepath, 'wb') as out:
        out.write(content)
    return jsonify({'ok': True, 'path': filepath})


@setup_bp.route('/upload-favicon', methods=['POST'])
def upload_favicon():
    err = _require_setup_session()
    if err:
        return err
    if 'file' not in request.files:
        return jsonify({'ok': False, 'error': 'No file provided'}), 400
    f = request.files['file']
    ext = os.path.splitext(f.filename.lower())[1]
    if ext not in ('.ico', '.png', '.svg', '.jpg', '.jpeg', '.gif'):
        return jsonify({'ok': False, 'error': 'Must be .ico, .png, .svg, .jpg, or .gif'}), 400
    content = f.read()
    if len(content) > 512 * 1024:
        return jsonify({'ok': False, 'error': 'Favicon must be under 512 KB'}), 400
    static_dir = os.path.join(current_app.base_dir, 'static')
    filename = secure_filename(f.filename)
    with open(os.path.join(static_dir, filename), 'wb') as out:
        out.write(content)
    return jsonify({'ok': True, 'filename': filename})


@setup_bp.route('/generate-secret', methods=['POST'])
def generate_secret():
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    return jsonify({'key': secrets.token_hex(32)})


# ── validation helpers ────────────────────────────────────────────────────────

def _pw_strength_error(password):
    if len(password) < 12:
        return 'Must be at least 12 characters'
    if not re.search(r'[A-Z]', password):
        return 'Must contain an uppercase letter'
    if not re.search(r'[a-z]', password):
        return 'Must contain a lowercase letter'
    if not re.search(r'[0-9]', password):
        return 'Must contain a number'
    if not re.search(r'[^A-Za-z0-9]', password):
        return 'Must contain a symbol (!@#$%^&*...)'
    return None


def _coerce_bool(val, default=True):
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.lower() in ('true', '1', 'on', 'yes')
    return default


def _coerce_int(val, default):
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


# ── step handlers ─────────────────────────────────────────────────────────────

def _handle_step_1(data):
    from app.services.config_writer import write_config_core, ConfigWriteError
    errors = {}
    app_name   = data.get('app_name', '').strip()
    secret_key = data.get('secret_key', '').strip()
    email      = data.get('admin_email', '').strip()
    password   = data.get('password', '')
    confirm    = data.get('confirm_password', '')

    if not app_name:
        errors['app_name'] = 'App name is required'
    if len(secret_key) < 32:
        errors['secret_key'] = 'Must be at least 32 characters — click Generate'
    if not email:
        errors['admin_email'] = 'Email is required'
    elif email == 'admin@example.com':
        errors['admin_email'] = 'Please change the default admin email'
    elif not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email):
        errors['admin_email'] = 'Invalid email format'

    pw_err = _pw_strength_error(password)
    if pw_err:
        errors['password'] = pw_err
    elif password != confirm:
        errors['confirm_password'] = 'Passwords do not match'

    if errors:
        return errors

    pw_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    try:
        write_config_core(app_name, secret_key, email, pw_hash)
    except ConfigWriteError as e:
        return {'_': str(e)}

    current_app.config['APP_NAME'] = app_name
    current_app.config['ADMIN_EMAIL'] = email
    current_app.config['ADMIN_PASSWORD_HASH'] = pw_hash
    # Rebuild user_model so new credentials work immediately
    from app.models.user import UserModel
    csv_file = os.path.join(current_app.base_dir,
                            current_app.config.get('USERS_CSV_FILENAME', 'data/users.csv'))
    current_app.user_model = UserModel(csv_file, email, pw_hash, current_app.config)
    return {}


def _handle_step_2(data):
    from app.services.config_writer import (write_config_server,
                                             write_config_security, ConfigWriteError)
    errors = {}

    school_start      = data.get('school_year_start', '08-15').strip()
    school_end        = data.get('school_year_end', '06-15').strip()
    reminder_interval = _coerce_int(data.get('reminder_interval'), 3600)
    reminder_hour     = _coerce_int(data.get('reminder_send_hour'), 8)
    signup_exp        = _coerce_int(data.get('signup_code_expiration'), 60)
    reminders_on      = _coerce_bool(data.get('return_reminders_enabled'), True)

    mm_dd = r'^\d{2}-\d{2}$'
    if not re.match(mm_dd, school_start):
        errors['school_year_start'] = 'Use MM-DD format, e.g. 08-15'
    if not re.match(mm_dd, school_end):
        errors['school_year_end'] = 'Use MM-DD format, e.g. 06-15'
    if not 0 <= reminder_hour <= 23:
        errors['reminder_send_hour'] = 'Must be 0–23'

    stages_raw = data.get('reminder_stages', '7,2,0,-3,-7')
    try:
        reminder_stages = [int(s.strip()) for s in str(stages_raw).split(',') if s.strip()]
        if not reminder_stages:
            errors['reminder_stages'] = 'Enter at least one stage'
    except ValueError:
        errors['reminder_stages'] = 'Comma-separated integers only (e.g. 7,2,0,-3,-7)'
        reminder_stages = [7, 2, 0, -3, -7]

    rate_on       = _coerce_bool(data.get('rate_limiting_enabled'), True)
    csrf_on       = _coerce_bool(data.get('csrf_enabled'), True)
    pw_min        = _coerce_int(data.get('password_min_length'), 8)
    req_upper     = _coerce_bool(data.get('password_require_uppercase'), True)
    req_lower     = _coerce_bool(data.get('password_require_lowercase'), True)
    req_num       = _coerce_bool(data.get('password_require_number'), True)
    max_upload    = _coerce_int(data.get('max_upload_size_mb'), 50)
    cookie_secure = _coerce_bool(data.get('session_cookie_secure'), False)

    if errors:
        return errors

    renewal_window_months = current_app.config.get('RENEWAL_WINDOW_MONTHS_BEFORE_END', 2)

    try:
        write_config_server(
            school_year_start=school_start, school_year_end=school_end,
            renewal_window_months=renewal_window_months,
            reminder_stages=reminder_stages, reminder_interval=reminder_interval,
            reminder_send_hour=reminder_hour, signup_code_expiration=signup_exp,
            return_reminders_enabled=reminders_on,
        )
        write_config_security(
            rate_limiting_enabled=rate_on,
            rate_limit_attempts=_coerce_int(data.get('rate_limit_attempts'), 5),
            rate_limit_window=_coerce_int(data.get('rate_limit_window'), 300),
            csrf_enabled=csrf_on, password_min_length=pw_min,
            password_require_uppercase=req_upper, password_require_lowercase=req_lower,
            password_require_number=req_num, max_upload_size_mb=max_upload,
            session_cookie_secure=cookie_secure,
        )
    except ConfigWriteError as e:
        return {'_': str(e)}

    current_app.config.update({
        'SCHOOL_YEAR_START_MM_DD': school_start,
        'SCHOOL_YEAR_END_MM_DD': school_end,
        'CHECKOUT_REMINDER_STAGES': reminder_stages,
    })
    return {}


def _handle_step_3(data):
    from app.services.config_writer import (write_config_integrations,
                                              write_renewal_window, ConfigWriteError)
    errors = {}

    email_on     = _coerce_bool(data.get('email_enabled'), False)
    email_host   = data.get('email_host', 'smtp.gmail.com').strip() or 'smtp.gmail.com'
    email_port   = _coerce_int(data.get('email_port'), 587)
    email_addr   = data.get('email_address', '').strip()
    email_pw     = data.get('email_password', '').strip()
    email_mode   = data.get('email_admin_notification_mode', 'daily_summary')
    if email_mode not in ('daily_summary', 'per_request'):
        email_mode = 'daily_summary'
    summary_hour = _coerce_int(data.get('email_daily_summary_hour'), 18)

    if email_on:
        if not email_host:
            errors['email_host'] = 'SMTP host required when email is enabled'
        if not email_addr:
            errors['email_address'] = 'Sender email required when email is enabled'
        elif not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email_addr):
            errors['email_address'] = 'Invalid email format'
        if not email_pw:
            errors['email_password'] = 'App password required when email is enabled'

    sheets_on       = _coerce_bool(data.get('google_sheets_enabled'), False)
    sheets_creds    = data.get('google_sheets_credentials_file', '/path/to/credentials.json').strip()
    sheets_id       = data.get('google_sheets_backup_spreadsheet_id', '').strip()
    forms_id        = data.get('google_forms_checkout_spreadsheet_id', '').strip()
    sheets_mode     = data.get('google_sheets_backup_mode', 'on_edit')
    if sheets_mode not in ('on_edit', 'timer', 'manual'):
        sheets_mode = 'on_edit'
    sheets_interval = _coerce_int(data.get('google_sheets_backup_interval'), 300)
    storage_on      = _coerce_bool(data.get('storage_management_enabled'), True)

    backup_ws       = data.get('google_sheets_backup_worksheet_name', 'data').strip() or 'data'
    checkout_ws     = data.get('google_forms_checkout_worksheet_name', 'Form Responses 1').strip() or 'Form Responses 1'
    renewal_ws      = data.get('google_forms_renewal_worksheet_name', 'Form Responses 2').strip() or 'Form Responses 2'

    # Student-facing Google Form URLs. Optional — empty string means the
    # corresponding button is suppressed in denial/rejection emails.
    student_checkout_form_url = data.get('student_checkout_form_url', '').strip()
    student_renewal_form_url  = data.get('student_renewal_form_url', '').strip()

    # Renewal policy
    auto_renew_on        = _coerce_bool(data.get('auto_renew_enabled'), False)
    renewal_window_months = _coerce_int(data.get('renewal_window_months'), 2)
    if renewal_window_months < 1:
        renewal_window_months = 1
    if renewal_window_months > 12:
        renewal_window_months = 12

    def _is_valid_url(u):
        # Light validation — full URL parsing is overkill for an optional field.
        return u.startswith('http://') or u.startswith('https://')

    if student_checkout_form_url and not _is_valid_url(student_checkout_form_url):
        errors['student_checkout_form_url'] = 'Must start with http:// or https://'
    if student_renewal_form_url and not _is_valid_url(student_renewal_form_url):
        errors['student_renewal_form_url'] = 'Must start with http:// or https://'

    if sheets_on and not sheets_id:
        errors['google_sheets_backup_spreadsheet_id'] = 'Spreadsheet ID required when Sheets is enabled'

    if errors:
        return errors

    try:
        write_config_integrations(
            email_enabled=email_on, email_host=email_host, email_port=email_port,
            email_address=email_addr, email_password=email_pw,
            email_admin_notification_mode=email_mode,
            email_daily_summary_hour=summary_hour,
            google_sheets_enabled=sheets_on,
            google_sheets_credentials_file=sheets_creds or '/path/to/credentials.json',
            google_sheets_backup_spreadsheet_id=sheets_id,
            google_sheets_backup_mode=sheets_mode,
            google_sheets_backup_interval=sheets_interval,
            google_forms_checkout_spreadsheet_id=forms_id or sheets_id,
            storage_management_enabled=storage_on,
            student_checkout_form_url=student_checkout_form_url,
            student_renewal_form_url=student_renewal_form_url,
            google_sheets_backup_worksheet_name=backup_ws,
            google_forms_checkout_worksheet_name=checkout_ws,
            google_forms_renewal_worksheet_name=renewal_ws,
        )
        write_renewal_window(renewal_window_months)
    except ConfigWriteError as e:
        return {'_': str(e)}

    if hasattr(current_app, 'feature_settings'):
        existing = current_app.feature_settings.load() or {}
        existing['auto_renew_enabled'] = auto_renew_on
        current_app.feature_settings.save(existing)

    current_app.config['EMAIL_ENABLED'] = email_on
    current_app.config['GOOGLE_SHEETS_ENABLED'] = sheets_on
    current_app.config['STUDENT_CHECKOUT_FORM_URL'] = student_checkout_form_url
    current_app.config['STUDENT_RENEWAL_FORM_URL'] = student_renewal_form_url
    current_app.config['RENEWAL_WINDOW_MONTHS_BEFORE_END'] = renewal_window_months
    current_app.config['GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME'] = backup_ws
    current_app.config['GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME'] = checkout_ws
    current_app.config['GOOGLE_FORMS_RENEWAL_WORKSHEET_NAME'] = renewal_ws
    current_app.config['GOOGLE_SHEETS_CREDENTIALS_FILE'] = sheets_creds
    return {}


def _handle_step_4(data):
    if data.get('_skipped'):
        return {}
    from app.services.config_writer import write_config_landing, ConfigWriteError
    try:
        write_config_landing(
            landing_page_enabled=_coerce_bool(data.get('landing_page_enabled'), True),
            public_catalog_enabled=_coerce_bool(data.get('public_catalog_enabled'), True),
            features_page_enabled=_coerce_bool(data.get('features_page_enabled'), True),
            navbar_use_logo=_coerce_bool(data.get('navbar_use_logo'), False),
            navbar_logo_path=data.get('navbar_logo_path', 'logo.png').strip() or 'logo.png',
            navbar_logo_height=_coerce_int(data.get('navbar_logo_height'), 40),
            favicon_path=data.get('favicon_path', 'favicon.ico').strip() or 'favicon.ico',
            landing_page_title=data.get('landing_page_title', 'Instrument Asset Tracking System').strip(),
            landing_page_subtitle=data.get('landing_page_subtitle', '').strip(),
            landing_page_show_stats=_coerce_bool(data.get('landing_page_show_stats'), True),
            landing_page_show_features=_coerce_bool(data.get('landing_page_show_features'), True),
            landing_page_footer_text=data.get('landing_page_footer_text', '').strip(),
            footer_licensed_to=data.get('footer_licensed_to', '').strip(),
        )
    except ConfigWriteError as e:
        return {'_': str(e)}
    current_app.config['LANDING_PAGE_ENABLED'] = _coerce_bool(data.get('landing_page_enabled'), True)
    current_app.config['PUBLIC_CATALOG_ENABLED'] = _coerce_bool(data.get('public_catalog_enabled'), True)
    return {}
