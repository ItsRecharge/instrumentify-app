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



def _data_dir():
    return os.path.join(current_app.base_dir, 'data')

def _initialized_path():
    return os.path.join(_data_dir(), '.initialized')


def _progress_path():
    return os.path.join(_data_dir(), '.setup_progress')

def _is_initialized():
    return os.path.exists(_initialized_path())

def _get_progress():
    pth = _progress_path()
    if os.path.exists(pth):
        with open(pth) as f:
            return json.load(f)
    return {'current_step': 1, 'completed': []}  # fresh install

def _save_progress(current_step, completed):
    os.makedirs(_data_dir(), exist_ok=True)
    with open(_progress_path(), 'w') as f:
        json.dump({'current_step': current_step, 'completed': completed}, f)

def _require_setup_session():
    if _is_initialized():
        return jsonify({'ok': False, 'error': 'Already initialized'}), 403
    if 'user' not in session:
        return jsonify({'ok': False, 'error': 'Unauthorized'}), 401
    return None



@setup_bp.route('/')
def index():
    if _is_initialized():
        return redirect(url_for('admin.dashboard'))
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    prog = _get_progress()
    return render_template('setup/shell.html',
                           current_step=prog['current_step'],
                           total_steps=5,
                           config=current_app.config)


@setup_bp.route('/step/<int:n>', methods=['GET'])
def load_step(n):
    err = _require_setup_session()
    if err:
        return err
    if n < 1 or n > 5:  # if n < 1 or n > 4:
        return jsonify({'error': 'Invalid step'}), 400
    fs = current_app.feature_settings.load() if hasattr(current_app, 'feature_settings') else {}  # hasattr so it doesnt blow up if its missing

    cpath = current_app.config.get('GOOGLE_SHEETS_CREDENTIALS_FILE', '') or ''
    has_creds = bool(cpath) and os.path.exists(cpath)

    fav_rel = current_app.config.get('FAVICON_PATH', '') or ''
    fav_full = os.path.join(current_app.base_dir, 'static', fav_rel) if fav_rel else ''
    has_fav = bool(fav_full) and os.path.exists(fav_full)

    return render_template(f'setup/step_{n}.html', config=current_app.config,
                           feature_settings=fs,
                           creds_present=has_creds,
                           favicon_present=has_fav)


@setup_bp.route('/step/<int:n>', methods=['POST'])
def submit_step(n):
    err = _require_setup_session()
    if err:
        return err
    payload = request.get_json() or {}
    steps = {1: _handle_step_1, 2: _handle_step_2,
                3: _handle_step_3, 4: _handle_step_4}
    if n not in steps:
        return jsonify({'ok': False, 'errors': {'_': 'Invalid step'}}), 400
    errs = steps[n](payload)
    if errs:
        return jsonify({'ok': False, 'errors': errs})
    prog = _get_progress()
    done = prog.get('completed', [])
    if n not in done:
        done.append(n)
    nxt = min(n + 1, 5)  # 5 = the finish page
    _save_progress(nxt, done)
    return jsonify({'ok': True, 'next': nxt})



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
    prog = _get_progress()
    done = prog.get('completed', [])
    todo = [s for s in [1, 2, 3] if s not in done]  # 4 is optional, it can be skipped
    if todo:
        return jsonify({'ok': False, 'error': f'Steps {todo} not completed'})
    os.makedirs(_data_dir(), exist_ok=True)
    Path(_initialized_path()).touch()  #this file is what marks setup as done
    try:
        os.remove(_progress_path())
    except OSError:
        pass
    flash('Setup complete! Sign in with your new admin credentials.', 'success')
    session.clear()  # make them log in w the new admin creds
    return jsonify({'ok': True, 'redirect': url_for('auth.login')})


@setup_bp.route('/upload-credentials', methods=['POST'])
def upload_credentials():
    err = _require_setup_session()
    if err:
        return err
    if 'file' not in request.files:
        return jsonify({'ok': False, 'error': 'No file provided'}), 400
    upl = request.files['file']
    if not upl.filename.lower().endswith('.json'):
        return jsonify({'ok': False, 'error': 'File must be a .json file'}), 400
    try:
        raw = upl.read()
        json.loads(raw)  # just checking it parses
    except (ValueError, UnicodeDecodeError):
        return jsonify({'ok': False, 'error': 'Not valid JSON — check the file and try again'}), 400
    sadir = os.path.join(current_app.base_dir, 'google_ServiceAccount')
    os.makedirs(sadir, exist_ok=True)
    dest = os.path.join(sadir, 'service_account.json')  # always the same name, overwrites the old one
    with open(dest, 'wb') as fh:
        fh.write(raw)
    return jsonify({'ok': True, 'path': dest})


@setup_bp.route('/upload-favicon', methods=['POST'])
def upload_favicon():
    err = _require_setup_session()
    if err:
        return err
    if 'file' not in request.files:
        return jsonify({'ok': False, 'error': 'No file provided'}), 400
    upl = request.files['file']
    ext = os.path.splitext(upl.filename.lower())[1]
    if ext not in ('.ico', '.png', '.svg', '.jpg', '.jpeg', '.gif'):
        return jsonify({'ok': False, 'error': 'Must be .ico, .png, .svg, .jpg, or .gif'}), 400
    raw = upl.read()
    if len(raw) > 512 * 1024:  # if len(raw) > 1024 * 1024:
        return jsonify({'ok': False, 'error': 'Favicon must be under 512 KB'}), 400
    sdir = os.path.join(current_app.base_dir, 'static')
    fname = secure_filename(upl.filename)  # strips ../ and stuff
    with open(os.path.join(sdir, fname), 'wb') as fh:
        fh.write(raw)
    return jsonify({'ok': True, 'filename': fname})



@setup_bp.route('/generate-secret', methods=['POST'])
def generate_secret():
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    return jsonify({'key': secrets.token_hex(32)})



def _pw_strength_error(password):
    if len(password) < 12:  # stricter than normal users bc its the admin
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



def _handle_step_1(data):
    from app.services.config_writer import write_config_core, ConfigWriteError
    errs = {}
    app_name   = data.get('app_name', '').strip()
    secret_key = data.get('secret_key', '').strip()
    email      = data.get('admin_email', '').strip()
    password   = data.get('password', '')
    pw2    = data.get('confirm_password', '')

    if not app_name:
        errs['app_name'] = 'App name is required'
    if len(secret_key) < 32:
        errs['secret_key'] = 'Must be at least 32 characters — click Generate'
    if not email:
        errs['admin_email'] = 'Email is required'
    elif email == 'admin@example.com':  #default from the example config
        errs['admin_email'] = 'Please change the default admin email'
    elif not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email):
        errs['admin_email'] = 'Invalid email format'

    perr = _pw_strength_error(password)
    if perr:
        errs['password'] = perr
    elif password != pw2:
        errs['confirm_password'] = 'Passwords do not match'

    if errs:
        return errs

    pw_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    try:
        write_config_core(app_name, secret_key, email, pw_hash)
    except ConfigWriteError as e:
        return {'_': str(e)}

    current_app.config['APP_NAME'] = app_name
    current_app.config['ADMIN_EMAIL'] = email
    current_app.config['ADMIN_PASSWORD_HASH'] = pw_hash
    from app.models.user import UserModel
    users_csv = os.path.join(current_app.base_dir,
                            current_app.config.get('USERS_CSV_FILENAME', 'data/users.csv'))
    current_app.user_model = UserModel(users_csv, email, pw_hash, current_app.config)  # swap the model so the new admin works w/o a restart
    return {}


def _handle_step_2(data):
    from app.services.config_writer import (write_config_server,
                                             write_config_security, ConfigWriteError)
    errs = {}

    school_start      = data.get('school_year_start', '08-15').strip()
    school_end        = data.get('school_year_end', '06-15').strip()
    reminder_interval = _coerce_int(data.get('reminder_interval'), 3600)
    reminder_hour     = _coerce_int(data.get('reminder_send_hour'), 8)
    signup_exp        = _coerce_int(data.get('signup_code_expiration'), 60)
    reminders_on      = _coerce_bool(data.get('return_reminders_enabled'), True)


    mmdd_re = r'^\d{2}-\d{2}$'
    if not re.match(mmdd_re, school_start):
        errs['school_year_start'] = 'Use MM-DD format, e.g. 08-15'
    if not re.match(mmdd_re, school_end):
        errs['school_year_end'] = 'Use MM-DD format, e.g. 06-15'
    if not 0 <= reminder_hour <= 23:  # if reminder_hour > 23:
        errs['reminder_send_hour'] = 'Must be 0–23'


    stages_txt = data.get('reminder_stages', '7,2,0,-3,-7')
    try:
        reminder_stages = [int(s.strip()) for s in str(stages_txt).split(',') if s.strip()]
        if not reminder_stages:
            errs['reminder_stages'] = 'Enter at least one stage'
    except ValueError:
        errs['reminder_stages'] = 'Comma-separated integers only (e.g. 7,2,0,-3,-7)'
        reminder_stages = [7, 2, 0, -3, -7]  # days before due, negative = overdue

    rate_on       = _coerce_bool(data.get('rate_limiting_enabled'), True)
    csrf_on       = _coerce_bool(data.get('csrf_enabled'), True)
    pw_min        = _coerce_int(data.get('password_min_length'), 8)
    req_upper     = _coerce_bool(data.get('password_require_uppercase'), True)
    req_lower     = _coerce_bool(data.get('password_require_lowercase'), True)
    req_num       = _coerce_bool(data.get('password_require_number'), True)
    max_upload    = _coerce_int(data.get('max_upload_size_mb'), 50)
    cookie_secure = _coerce_bool(data.get('session_cookie_secure'), False)


    if errs:
        return errs


    rwm = current_app.config.get('RENEWAL_WINDOW_MONTHS_BEFORE_END', 2)


    try:
        write_config_server(
            school_year_start=school_start, school_year_end=school_end,
            renewal_window_months=rwm,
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
    errs = {}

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
            errs['email_host'] = 'SMTP host required when email is enabled'
        if not email_addr:
            errs['email_address'] = 'Sender email required when email is enabled'
        elif not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email_addr):
            errs['email_address'] = 'Invalid email format'
        if not email_pw:
            errs['email_password'] = 'App password required when email is enabled'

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

    student_checkout_form_url = data.get('student_checkout_form_url', '').strip()
    student_renewal_form_url  = data.get('student_renewal_form_url', '').strip()

    auto_renew        = _coerce_bool(data.get('auto_renew_enabled'), False)
    rwm = _coerce_int(data.get('renewal_window_months'), 2)
    if rwm < 1:
        rwm = 1
    if rwm > 12:  # cap at a year
        rwm = 12

    def _is_valid_url(u):
        return u.startswith('http://') or u.startswith('https://')

    if student_checkout_form_url and not _is_valid_url(student_checkout_form_url):
        errs['student_checkout_form_url'] = 'Must start with http:// or https://'
    if student_renewal_form_url and not _is_valid_url(student_renewal_form_url):
        errs['student_renewal_form_url'] = 'Must start with http:// or https://'

    if sheets_on and not sheets_id:
        errs['google_sheets_backup_spreadsheet_id'] = 'Spreadsheet ID required when Sheets is enabled'

    if errs:
        return errs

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
            google_forms_checkout_spreadsheet_id=forms_id or sheets_id,  # forms usually go to the same spreadsheet
            storage_management_enabled=storage_on,
            student_checkout_form_url=student_checkout_form_url,
            student_renewal_form_url=student_renewal_form_url,
            google_sheets_backup_worksheet_name=backup_ws,
            google_forms_checkout_worksheet_name=checkout_ws,
            google_forms_renewal_worksheet_name=renewal_ws,
        )
        write_renewal_window(rwm)
    except ConfigWriteError as e:
        return {'_': str(e)}

    if hasattr(current_app, 'feature_settings'):
        fs = current_app.feature_settings.load() or {}
        fs['auto_renew_enabled'] = auto_renew  # auto renew lives in feature_settings not config
        current_app.feature_settings.save(fs)

    current_app.config['EMAIL_ENABLED'] = email_on
    current_app.config['GOOGLE_SHEETS_ENABLED'] = sheets_on
    current_app.config['STUDENT_CHECKOUT_FORM_URL'] = student_checkout_form_url
    current_app.config['STUDENT_RENEWAL_FORM_URL'] = student_renewal_form_url
    current_app.config['RENEWAL_WINDOW_MONTHS_BEFORE_END'] = rwm
    current_app.config['GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME'] = backup_ws
    current_app.config['GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME'] = checkout_ws
    current_app.config['GOOGLE_FORMS_RENEWAL_WORKSHEET_NAME'] = renewal_ws
    current_app.config['GOOGLE_SHEETS_CREDENTIALS_FILE'] = sheets_creds
    return {}



def _handle_step_4(data):
    if data.get('_skipped'):  #step 4 can be skipped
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
            landing_page_title=data.get('landing_page_title', 'Instrumentify').strip(),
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
