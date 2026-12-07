import os
import re
import py_compile
import tempfile

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONFIG_DIR = os.path.join(BASE_DIR, 'config')


class ConfigWriteError(Exception):
    pass


def _replace_value(content, key, value):
    pattern = rf'^({re.escape(key)}\s*=\s*)(.+)$'
    nv = repr(value)

    out, n = re.subn(
        pattern,
        lambda m, v=nv, k=key: f'{k} = {v}',  # lambda so backslashes in v dont get read as regex escapes
        content,
        flags=re.MULTILINE,
    )
    if n == 0:  # key not in the file yet, tack it on the end
        out = content.rstrip('\n') + f'\n{key} = {nv}\n'
    return out


def _safe_write(filepath, content):
    d = os.path.dirname(filepath)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, suffix='.tmp.py')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(content)
        py_compile.compile(tmp, doraise=True)  # make sure it still compiles before swapping it in
        os.replace(tmp, filepath)
    except Exception as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise ConfigWriteError(f"Failed to write {filepath}: {e}") from e


def _read(filename):
    with open(os.path.join(CONFIG_DIR, filename), 'r', encoding='utf-8') as f:
        return f.read()



def _write(filename, content):
    _safe_write(os.path.join(CONFIG_DIR, filename), content)


def write_config_core(app_name, secret_key, admin_email, admin_password_hash):
    txt = _read('config.py')
    txt = _replace_value(txt, 'APP_NAME', app_name)
    txt = _replace_value(txt, 'SECRET_KEY', secret_key)
    txt = _replace_value(txt, 'ADMIN_EMAIL', admin_email)
    txt = _replace_value(txt, 'ADMIN_PASSWORD', admin_password_hash)  # its the hash not the real password
    _write('config.py', txt)


def write_config_server(school_year_start, school_year_end,
                         renewal_window_months, reminder_stages, reminder_interval,
                         reminder_send_hour, signup_code_expiration,
                         return_reminders_enabled):
    txt = _read('config_server.py')
    txt = _replace_value(txt, 'SCHOOL_YEAR_START_MM_DD', school_year_start)
    txt = _replace_value(txt, 'SCHOOL_YEAR_END_MM_DD', school_year_end)
    txt = _replace_value(txt, 'RENEWAL_WINDOW_MONTHS_BEFORE_END', renewal_window_months)
    txt = _replace_value(txt, 'CHECKOUT_REMINDER_STAGES', reminder_stages)
    txt = _replace_value(txt, 'CHECKOUT_REMINDER_INTERVAL_SECONDS', reminder_interval)
    txt = _replace_value(txt, 'CHECKOUT_REMINDER_SEND_HOUR', reminder_send_hour)
    txt = _replace_value(txt, 'SIGNUP_CODE_EXPIRATION_MINUTES', signup_code_expiration)
    txt = _replace_value(txt, 'CHECKOUT_RETURN_REMINDERS_ENABLED', return_reminders_enabled)
    _write('config_server.py', txt)


def write_renewal_window(renewal_window_months):
    txt = _read('config_server.py')
    txt = _replace_value(txt, 'RENEWAL_WINDOW_MONTHS_BEFORE_END', renewal_window_months)
    _write('config_server.py', txt)


def write_config_security(rate_limiting_enabled, rate_limit_attempts, rate_limit_window,
                           csrf_enabled, password_min_length,
                           password_require_uppercase, password_require_lowercase,
                           password_require_number, max_upload_size_mb,
                           session_cookie_secure):
    txt = _read('config_security.py')
    txt = _replace_value(txt, 'SECURITY_RATE_LIMITING_ENABLED', rate_limiting_enabled)

    txt = _replace_value(txt, 'SECURITY_RATE_LIMIT_ATTEMPTS', rate_limit_attempts)
    txt = _replace_value(txt, 'SECURITY_RATE_LIMIT_WINDOW', rate_limit_window)
    txt = _replace_value(txt, 'SECURITY_CSRF_ENABLED', csrf_enabled)
    txt = _replace_value(txt, 'SECURITY_PASSWORD_MIN_LENGTH', password_min_length)
    txt = _replace_value(txt, 'SECURITY_PASSWORD_REQUIRE_UPPERCASE', password_require_uppercase)
    txt = _replace_value(txt, 'SECURITY_PASSWORD_REQUIRE_LOWERCASE', password_require_lowercase)
    txt = _replace_value(txt, 'SECURITY_PASSWORD_REQUIRE_NUMBER', password_require_number)
    txt = _replace_value(txt, 'SECURITY_MAX_UPLOAD_SIZE_MB', max_upload_size_mb)
    txt = _replace_value(txt, 'SECURITY_SESSION_COOKIE_SECURE', session_cookie_secure)
    _write('config_security.py', txt)


def write_config_integrations(email_enabled, email_host, email_port, email_address,
                               email_password, email_admin_notification_mode,
                               email_daily_summary_hour, google_sheets_enabled,
                               google_sheets_credentials_file,
                               google_sheets_backup_spreadsheet_id,
                               google_sheets_backup_mode, google_sheets_backup_interval,
                               google_forms_checkout_spreadsheet_id,
                               storage_management_enabled,
                               student_checkout_form_url='',
                               student_renewal_form_url='',
                               google_sheets_backup_worksheet_name='data',
                               google_forms_checkout_worksheet_name='Form Responses',
                               google_forms_renewal_worksheet_name='Form Responses 2'):
    txt = _read('config_integrations.py')
    txt = _replace_value(txt, 'EMAIL_ENABLED', email_enabled)
    txt = _replace_value(txt, 'EMAIL_HOST', email_host)
    txt = _replace_value(txt, 'EMAIL_PORT', email_port)
    txt = _replace_value(txt, 'EMAIL_ADDRESS', email_address)
    txt = _replace_value(txt, 'EMAIL_PASSWORD', email_password)  #plain text, gmail app passwords cant be hashed
    txt = _replace_value(txt, 'EMAIL_ADMIN_NOTIFICATION_MODE', email_admin_notification_mode)
    txt = _replace_value(txt, 'EMAIL_DAILY_SUMMARY_HOUR', email_daily_summary_hour)
    txt = _replace_value(txt, 'GOOGLE_SHEETS_ENABLED', google_sheets_enabled)
    txt = _replace_value(txt, 'GOOGLE_SHEETS_CREDENTIALS_FILE', google_sheets_credentials_file)
    txt = _replace_value(txt, 'GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID', google_sheets_backup_spreadsheet_id)
    txt = _replace_value(txt, 'GOOGLE_SHEETS_BACKUP_MODE', google_sheets_backup_mode)
    txt = _replace_value(txt, 'GOOGLE_SHEETS_BACKUP_INTERVAL', google_sheets_backup_interval)
    txt = _replace_value(txt, 'GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID', google_forms_checkout_spreadsheet_id)
    txt = _replace_value(txt, 'GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME', google_sheets_backup_worksheet_name)
    txt = _replace_value(txt, 'GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME', google_forms_checkout_worksheet_name)
    txt = _replace_value(txt, 'GOOGLE_FORMS_RENEWAL_WORKSHEET_NAME', google_forms_renewal_worksheet_name)
    txt = _replace_value(txt, 'STORAGE_MANAGEMENT_ENABLED', storage_management_enabled)
    txt = _replace_value(txt, 'STUDENT_CHECKOUT_FORM_URL', student_checkout_form_url)
    txt = _replace_value(txt, 'STUDENT_RENEWAL_FORM_URL', student_renewal_form_url)
    _write('config_integrations.py', txt)


def write_config_landing(landing_page_enabled, public_catalog_enabled, features_page_enabled,
                          navbar_use_logo, navbar_logo_path, navbar_logo_height,
                          favicon_path, landing_page_title, landing_page_subtitle,
                          landing_page_show_stats, landing_page_show_features,
                          landing_page_footer_text, footer_licensed_to=''):
    txt = _read('config_landing_page.py')
    txt = _replace_value(txt, 'LANDING_PAGE_ENABLED', landing_page_enabled)
    txt = _replace_value(txt, 'PUBLIC_CATALOG_ENABLED', public_catalog_enabled)
    txt = _replace_value(txt, 'FEATURES_PAGE_ENABLED', features_page_enabled)
    txt = _replace_value(txt, 'NAVBAR_USE_LOGO', navbar_use_logo)
    txt = _replace_value(txt, 'NAVBAR_LOGO_PATH', navbar_logo_path)
    txt = _replace_value(txt, 'NAVBAR_LOGO_HEIGHT', navbar_logo_height)
    txt = _replace_value(txt, 'FAVICON_PATH', favicon_path)
    txt = _replace_value(txt, 'LANDING_PAGE_TITLE', landing_page_title)
    txt = _replace_value(txt, 'LANDING_PAGE_SUBTITLE', landing_page_subtitle)
    txt = _replace_value(txt, 'LANDING_PAGE_SHOW_STATS', landing_page_show_stats)
    txt = _replace_value(txt, 'LANDING_PAGE_SHOW_FEATURES', landing_page_show_features)
    txt = _replace_value(txt, 'LANDING_PAGE_FOOTER_TEXT', landing_page_footer_text)
    txt = _replace_value(txt, 'FOOTER_LICENSED_TO', footer_licensed_to)
    _write('config_landing_page.py', txt)
