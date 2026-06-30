"""Atomic config file writer for the onboarding wizard."""

import os
import re
import py_compile
import tempfile

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONFIG_DIR = os.path.join(BASE_DIR, 'config')


class ConfigWriteError(Exception):
    pass


def _replace_value(content, key, value):
    """Replace KEY = <anything> with KEY = repr(value) in Python config content.

    If the key is absent (stale config file), appends it so older deployments
    that pre-date a config_example update are handled transparently.
    """
    pattern = rf'^({re.escape(key)}\s*=\s*)(.+)$'
    # A callable replacement avoids re.sub interpreting backslash sequences
    # (e.g. \n, \g) inside repr(value). Without this, a value containing
    # a newline would be written back as a literal newline and break the
    # file's syntax.
    new_line_value = repr(value)
    new_content, count = re.subn(
        pattern,
        lambda m, v=new_line_value, k=key: f'{k} = {v}',
        content,
        flags=re.MULTILINE,
    )
    if count == 0:
        new_content = content.rstrip('\n') + f'\n{key} = {new_line_value}\n'
    return new_content


def _safe_write(filepath, content):
    """Write content atomically: temp file → py_compile validate → os.replace."""
    dirpath = os.path.dirname(filepath)
    os.makedirs(dirpath, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=dirpath, suffix='.tmp.py')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(content)
        py_compile.compile(tmp_path, doraise=True)
        os.replace(tmp_path, filepath)
    except Exception as e:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise ConfigWriteError(f"Failed to write {filepath}: {e}") from e


def _read(filename):
    with open(os.path.join(CONFIG_DIR, filename), 'r', encoding='utf-8') as f:
        return f.read()


def _write(filename, content):
    _safe_write(os.path.join(CONFIG_DIR, filename), content)


def write_config_core(app_name, secret_key, admin_email, admin_password_hash):
    """Write APP_NAME, SECRET_KEY, ADMIN_EMAIL, ADMIN_PASSWORD to config.py."""
    content = _read('config.py')
    content = _replace_value(content, 'APP_NAME', app_name)
    content = _replace_value(content, 'SECRET_KEY', secret_key)
    content = _replace_value(content, 'ADMIN_EMAIL', admin_email)
    content = _replace_value(content, 'ADMIN_PASSWORD', admin_password_hash)
    _write('config.py', content)


def write_config_server(school_year_start, school_year_end,
                         renewal_window_months, reminder_stages, reminder_interval,
                         reminder_send_hour, signup_code_expiration,
                         return_reminders_enabled):
    """Write checkout/school settings to config_server.py."""
    content = _read('config_server.py')
    content = _replace_value(content, 'SCHOOL_YEAR_START_MM_DD', school_year_start)
    content = _replace_value(content, 'SCHOOL_YEAR_END_MM_DD', school_year_end)
    content = _replace_value(content, 'RENEWAL_WINDOW_MONTHS_BEFORE_END', renewal_window_months)
    content = _replace_value(content, 'CHECKOUT_REMINDER_STAGES', reminder_stages)
    content = _replace_value(content, 'CHECKOUT_REMINDER_INTERVAL_SECONDS', reminder_interval)
    content = _replace_value(content, 'CHECKOUT_REMINDER_SEND_HOUR', reminder_send_hour)
    content = _replace_value(content, 'SIGNUP_CODE_EXPIRATION_MINUTES', signup_code_expiration)
    content = _replace_value(content, 'CHECKOUT_RETURN_REMINDERS_ENABLED', return_reminders_enabled)
    _write('config_server.py', content)


def write_renewal_window(renewal_window_months):
    """Write only the renewal acceptance window to config_server.py."""
    content = _read('config_server.py')
    content = _replace_value(content, 'RENEWAL_WINDOW_MONTHS_BEFORE_END', renewal_window_months)
    _write('config_server.py', content)


def write_config_security(rate_limiting_enabled, rate_limit_attempts, rate_limit_window,
                           csrf_enabled, password_min_length,
                           password_require_uppercase, password_require_lowercase,
                           password_require_number, max_upload_size_mb,
                           session_cookie_secure):
    """Write security settings to config_security.py."""
    content = _read('config_security.py')
    content = _replace_value(content, 'SECURITY_RATE_LIMITING_ENABLED', rate_limiting_enabled)
    content = _replace_value(content, 'SECURITY_RATE_LIMIT_ATTEMPTS', rate_limit_attempts)
    content = _replace_value(content, 'SECURITY_RATE_LIMIT_WINDOW', rate_limit_window)
    content = _replace_value(content, 'SECURITY_CSRF_ENABLED', csrf_enabled)
    content = _replace_value(content, 'SECURITY_PASSWORD_MIN_LENGTH', password_min_length)
    content = _replace_value(content, 'SECURITY_PASSWORD_REQUIRE_UPPERCASE', password_require_uppercase)
    content = _replace_value(content, 'SECURITY_PASSWORD_REQUIRE_LOWERCASE', password_require_lowercase)
    content = _replace_value(content, 'SECURITY_PASSWORD_REQUIRE_NUMBER', password_require_number)
    content = _replace_value(content, 'SECURITY_MAX_UPLOAD_SIZE_MB', max_upload_size_mb)
    content = _replace_value(content, 'SECURITY_SESSION_COOKIE_SECURE', session_cookie_secure)
    _write('config_security.py', content)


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
    """Write email/sheets/storage settings to config_integrations.py.

    `student_*_form_url` are optional — when set, the email service shows a
    button linking to that Google Form in denial/rejection emails. Defaults
    to empty string so older callers without these kwargs keep working.
    """
    content = _read('config_integrations.py')
    content = _replace_value(content, 'EMAIL_ENABLED', email_enabled)
    content = _replace_value(content, 'EMAIL_HOST', email_host)
    content = _replace_value(content, 'EMAIL_PORT', email_port)
    content = _replace_value(content, 'EMAIL_ADDRESS', email_address)
    content = _replace_value(content, 'EMAIL_PASSWORD', email_password)
    content = _replace_value(content, 'EMAIL_ADMIN_NOTIFICATION_MODE', email_admin_notification_mode)
    content = _replace_value(content, 'EMAIL_DAILY_SUMMARY_HOUR', email_daily_summary_hour)
    content = _replace_value(content, 'GOOGLE_SHEETS_ENABLED', google_sheets_enabled)
    content = _replace_value(content, 'GOOGLE_SHEETS_CREDENTIALS_FILE', google_sheets_credentials_file)
    content = _replace_value(content, 'GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID', google_sheets_backup_spreadsheet_id)
    content = _replace_value(content, 'GOOGLE_SHEETS_BACKUP_MODE', google_sheets_backup_mode)
    content = _replace_value(content, 'GOOGLE_SHEETS_BACKUP_INTERVAL', google_sheets_backup_interval)
    content = _replace_value(content, 'GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID', google_forms_checkout_spreadsheet_id)
    content = _replace_value(content, 'GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME', google_sheets_backup_worksheet_name)
    content = _replace_value(content, 'GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME', google_forms_checkout_worksheet_name)
    content = _replace_value(content, 'GOOGLE_FORMS_RENEWAL_WORKSHEET_NAME', google_forms_renewal_worksheet_name)
    content = _replace_value(content, 'STORAGE_MANAGEMENT_ENABLED', storage_management_enabled)
    content = _replace_value(content, 'STUDENT_CHECKOUT_FORM_URL', student_checkout_form_url)
    content = _replace_value(content, 'STUDENT_RENEWAL_FORM_URL', student_renewal_form_url)
    _write('config_integrations.py', content)


def write_config_landing(landing_page_enabled, public_catalog_enabled, features_page_enabled,
                          navbar_use_logo, navbar_logo_path, navbar_logo_height,
                          favicon_path, landing_page_title, landing_page_subtitle,
                          landing_page_show_stats, landing_page_show_features,
                          landing_page_footer_text, footer_licensed_to=''):
    """Write branding/landing settings to config_landing_page.py."""
    content = _read('config_landing_page.py')
    content = _replace_value(content, 'LANDING_PAGE_ENABLED', landing_page_enabled)
    content = _replace_value(content, 'PUBLIC_CATALOG_ENABLED', public_catalog_enabled)
    content = _replace_value(content, 'FEATURES_PAGE_ENABLED', features_page_enabled)
    content = _replace_value(content, 'NAVBAR_USE_LOGO', navbar_use_logo)
    content = _replace_value(content, 'NAVBAR_LOGO_PATH', navbar_logo_path)
    content = _replace_value(content, 'NAVBAR_LOGO_HEIGHT', navbar_logo_height)
    content = _replace_value(content, 'FAVICON_PATH', favicon_path)
    content = _replace_value(content, 'LANDING_PAGE_TITLE', landing_page_title)
    content = _replace_value(content, 'LANDING_PAGE_SUBTITLE', landing_page_subtitle)
    content = _replace_value(content, 'LANDING_PAGE_SHOW_STATS', landing_page_show_stats)
    content = _replace_value(content, 'LANDING_PAGE_SHOW_FEATURES', landing_page_show_features)
    content = _replace_value(content, 'LANDING_PAGE_FOOTER_TEXT', landing_page_footer_text)
    content = _replace_value(content, 'FOOTER_LICENSED_TO', footer_licensed_to)
    _write('config_landing_page.py', content)
