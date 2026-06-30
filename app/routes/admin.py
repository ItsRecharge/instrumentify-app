"""Admin dashboard and settings routes."""

import os
import re
import csv
import io
import json
import subprocess
import bcrypt
from flask import Blueprint, request, redirect, url_for, session, flash, render_template, jsonify, make_response, current_app
from datetime import datetime
from app.utils.helpers import compute_due_date_for_term, get_term_due_dates, push_to_sheets_if_enabled, get_current_graduating_year
from config import ADMIN_EMAIL

admin_bp = Blueprint('admin', __name__, url_prefix='/admin')


@admin_bp.route('/')
@admin_bp.route('/dashboard')
def dashboard():
    """Admin dashboard."""
    from flask import current_app
    
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    
    # Get storage info if enabled
    storage_info = None
    if current_app.config.get('STORAGE_MANAGEMENT_ENABLED') and current_app.storage_manager:
        try:
            storage_info = current_app.storage_manager.get_storage_summary()
        except Exception as e:
            current_app.logger.error(f"Error getting storage info: {e}")
            flash(
                'Storage information could not be loaded. '
                'Storage usage stats may be unavailable. Check application logs for details.',
                'warning'
            )
    
    return render_template('admin_dashboard.html',
                         user=session.get('user', 'Unknown'),
                         config=current_app.config,
                         storage_info=storage_info)


@admin_bp.route('/settings', methods=['GET', 'POST'])
def settings():
    """Admin settings page."""
    from flask import current_app
    
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    
    if request.method == 'POST':
        def _get_int(name, default):
            try:
                return int(request.form.get(name, default))
            except (TypeError, ValueError):
                return default
        
        def _get_str(name, default=''):
            value = request.form.get(name, default)
            if value is None:
                return default or ''
            if isinstance(value, str):
                return value.strip()
            return str(value).strip()

        def _get_secret(name):
            """Preserve existing secret when a masked field is submitted empty."""
            submitted = request.form.get(name)
            if submitted is None:
                return current_app.config.get(name, '')
            submitted = submitted.strip()
            if not submitted:
                return current_app.config.get(name, '')
            return submitted

        def _redact_sensitive(settings_map):
            redacted = {}
            sensitive_keys = {'EMAIL_PASSWORD', 'ADMIN_PASSWORD', 'ADMIN_PASSWORD_HASH', 'SECRET_KEY'}
            for key, value in settings_map.items():
                if key in sensitive_keys and value:
                    redacted[key] = '***REDACTED***'
                else:
                    redacted[key] = value
            return redacted

        # Update feature settings
        feature_fields = [
            'audit_logging_enabled',
            'csv_formula_escaping_enabled',
            'export_functionality_enabled',
            'activity_metrics_enabled',
            'confirmation_dialogs_enabled',
            'auto_renew_enabled',
        ]
        
        new_settings = {field: field in request.form for field in feature_fields}
        
        if current_app.feature_settings.save(new_settings):
            current_app.audit_logger.log('SETTINGS_UPDATE', f'Updated feature settings: {new_settings}')
        
        # Update security and integration settings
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
            'SECURITY_RATE_LIMIT_ATTEMPTS': _get_int('SECURITY_RATE_LIMIT_ATTEMPTS', current_app.config.get('SECURITY_RATE_LIMIT_ATTEMPTS', 5)),
            'SECURITY_RATE_LIMIT_WINDOW': _get_int('SECURITY_RATE_LIMIT_WINDOW', current_app.config.get('SECURITY_RATE_LIMIT_WINDOW', 300)),
            'SECURITY_PASSWORD_MIN_LENGTH': _get_int('SECURITY_PASSWORD_MIN_LENGTH', current_app.config.get('SECURITY_PASSWORD_MIN_LENGTH', 8)),
            'SECURITY_PASSWORD_REQUIRE_UPPERCASE': 'SECURITY_PASSWORD_REQUIRE_UPPERCASE' in request.form,
            'SECURITY_PASSWORD_REQUIRE_LOWERCASE': 'SECURITY_PASSWORD_REQUIRE_LOWERCASE' in request.form,
            'SECURITY_PASSWORD_REQUIRE_NUMBER': 'SECURITY_PASSWORD_REQUIRE_NUMBER' in request.form,
            'SECURITY_MAX_UPLOAD_SIZE_MB': _get_int('SECURITY_MAX_UPLOAD_SIZE_MB', current_app.config.get('SECURITY_MAX_UPLOAD_SIZE_MB', 50)),
            'SECURITY_SESSION_COOKIE_HTTPONLY': 'SECURITY_SESSION_COOKIE_HTTPONLY' in request.form,
            'SECURITY_SESSION_COOKIE_SECURE': 'SECURITY_SESSION_COOKIE_SECURE' in request.form,
            'SECURITY_SESSION_COOKIE_SAMESITE': _get_str('SECURITY_SESSION_COOKIE_SAMESITE', current_app.config.get('SECURITY_SESSION_COOKIE_SAMESITE', 'Lax')),
            'SIGN_IN_ATTEMPTS_ENABLED': 'SIGN_IN_ATTEMPTS_ENABLED' in request.form,
            # Integrations - Google Sheets
            'GOOGLE_SHEETS_BACKUP_MODE': _get_str('GOOGLE_SHEETS_BACKUP_MODE', current_app.config.get('GOOGLE_SHEETS_BACKUP_MODE', 'on_edit')),
            'GOOGLE_SHEETS_BACKUP_INTERVAL': _get_int('GOOGLE_SHEETS_BACKUP_INTERVAL', current_app.config.get('GOOGLE_SHEETS_BACKUP_INTERVAL', 300)),
            'GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID': _get_str('GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID', current_app.config.get('GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID', '')),
            'GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME': _get_str('GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME', current_app.config.get('GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME', '')),
            'GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID': _get_str('GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID', current_app.config.get('GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID', '')),
            'GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME': _get_str('GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME', current_app.config.get('GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME', '')),
            'GOOGLE_FORMS_RENEWAL_WORKSHEET_NAME': _get_str('GOOGLE_FORMS_RENEWAL_WORKSHEET_NAME', current_app.config.get('GOOGLE_FORMS_RENEWAL_WORKSHEET_NAME', 'Form Responses 2')),
            'STUDENT_CHECKOUT_FORM_URL': _get_str('STUDENT_CHECKOUT_FORM_URL', current_app.config.get('STUDENT_CHECKOUT_FORM_URL', '')),
            'STUDENT_RENEWAL_FORM_URL': _get_str('STUDENT_RENEWAL_FORM_URL', current_app.config.get('STUDENT_RENEWAL_FORM_URL', '')),
            'GOOGLE_SHEETS_CREDENTIALS_FILE': _get_str('GOOGLE_SHEETS_CREDENTIALS_FILE', current_app.config.get('GOOGLE_SHEETS_CREDENTIALS_FILE', '')),
            # Storage management
            'STORAGE_MANAGEMENT_ENABLED': 'STORAGE_MANAGEMENT_ENABLED' in request.form,
            'GOOGLE_DRIVE_STORAGE_LIMIT_GB': _get_int('GOOGLE_DRIVE_STORAGE_LIMIT_GB', current_app.config.get('GOOGLE_DRIVE_STORAGE_LIMIT_GB', 15)),
            'GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT': _get_int('GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT', current_app.config.get('GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT', 80)),
            'LOCAL_STORAGE_WARNING_THRESHOLD_GB': _get_int('LOCAL_STORAGE_WARNING_THRESHOLD_GB', current_app.config.get('LOCAL_STORAGE_WARNING_THRESHOLD_GB', 5)),
            'CLOUD_STORAGE_PRIORITY_PERCENT': _get_int('CLOUD_STORAGE_PRIORITY_PERCENT', current_app.config.get('CLOUD_STORAGE_PRIORITY_PERCENT', 30)),
            'LOCAL_COMPRESSION_QUALITY': _get_int('LOCAL_COMPRESSION_QUALITY', current_app.config.get('LOCAL_COMPRESSION_QUALITY', 85)),
            'LOCAL_COMPRESSION_MAX_WIDTH': _get_int('LOCAL_COMPRESSION_MAX_WIDTH', current_app.config.get('LOCAL_COMPRESSION_MAX_WIDTH', 1920)),
            'LOCAL_COMPRESSION_MAX_HEIGHT': _get_int('LOCAL_COMPRESSION_MAX_HEIGHT', current_app.config.get('LOCAL_COMPRESSION_MAX_HEIGHT', 1080)),
            'PRIORITY_IMAGE_AGE_DAYS': _get_int('PRIORITY_IMAGE_AGE_DAYS', current_app.config.get('PRIORITY_IMAGE_AGE_DAYS', 365)),
            'AUTO_CLEANUP_ENABLED': 'AUTO_CLEANUP_ENABLED' in request.form,
            'AUTO_CLEANUP_THRESHOLD_PERCENT': _get_int('AUTO_CLEANUP_THRESHOLD_PERCENT', current_app.config.get('AUTO_CLEANUP_THRESHOLD_PERCENT', 90)),
            'MIN_IMAGE_RETENTION_DAYS': _get_int('MIN_IMAGE_RETENTION_DAYS', current_app.config.get('MIN_IMAGE_RETENTION_DAYS', 180)),
            'AUTO_REBALANCE_ENABLED': 'AUTO_REBALANCE_ENABLED' in request.form,
            'REBALANCE_CHECK_INTERVAL_HOURS': _get_int('REBALANCE_CHECK_INTERVAL_HOURS', current_app.config.get('REBALANCE_CHECK_INTERVAL_HOURS', 24)),
            # Email
            'EMAIL_HOST': _get_str('EMAIL_HOST', current_app.config.get('EMAIL_HOST', '')),
            'EMAIL_PORT': _get_int('EMAIL_PORT', current_app.config.get('EMAIL_PORT', 587)),
            'EMAIL_ADDRESS': _get_str('EMAIL_ADDRESS', current_app.config.get('EMAIL_ADDRESS', '')),
            'EMAIL_PASSWORD': _get_secret('EMAIL_PASSWORD'),
            'CHECKOUT_REMINDER_STAGES': _get_str('CHECKOUT_REMINDER_STAGES', current_app.config.get('CHECKOUT_REMINDER_STAGES', '7,2,0,-3,-7')),
            'LATE_EMAIL_INTERVAL_DAYS': _get_int('LATE_EMAIL_INTERVAL_DAYS', current_app.config.get('LATE_EMAIL_INTERVAL_DAYS', 0)),
            'SCHOOL_YEAR_START_MM_DD': _get_str('SCHOOL_YEAR_START_MM_DD', current_app.config.get('SCHOOL_YEAR_START_MM_DD', '08-15')),
            'SCHOOL_YEAR_END_MM_DD': _get_str('SCHOOL_YEAR_END_MM_DD', current_app.config.get('SCHOOL_YEAR_END_MM_DD', '06-15')),
            'SCHOOL_YEAR_COHORT_OVERRIDES': _get_str('SCHOOL_YEAR_COHORT_OVERRIDES', current_app.config.get('SCHOOL_YEAR_COHORT_OVERRIDES', '{}')),
            'RENEWAL_WINDOW_MONTHS_BEFORE_END': _get_int('RENEWAL_WINDOW_MONTHS_BEFORE_END', current_app.config.get('RENEWAL_WINDOW_MONTHS_BEFORE_END', 2)),
            # Landing/public
            'LANDING_PAGE_ENABLED': 'LANDING_PAGE_ENABLED' in request.form,
            'PUBLIC_CATALOG_ENABLED': 'PUBLIC_CATALOG_ENABLED' in request.form,
            'FEATURES_PAGE_ENABLED': 'FEATURES_PAGE_ENABLED' in request.form,
            'LANDING_PAGE_TITLE': _get_str('LANDING_PAGE_TITLE', current_app.config.get('LANDING_PAGE_TITLE', '')),
            'LANDING_PAGE_SUBTITLE': _get_str('LANDING_PAGE_SUBTITLE', current_app.config.get('LANDING_PAGE_SUBTITLE', '')),
            'LANDING_PAGE_SHOW_STATS': 'LANDING_PAGE_SHOW_STATS' in request.form,
            'LANDING_PAGE_SHOW_FEATURES': 'LANDING_PAGE_SHOW_FEATURES' in request.form,
            'LANDING_PAGE_SHOW_HERO_ICON': 'LANDING_PAGE_SHOW_HERO_ICON' in request.form,
            'LANDING_PAGE_SHOW_NAVBAR_ICON': 'LANDING_PAGE_SHOW_NAVBAR_ICON' in request.form,
            'LANDING_PAGE_SHOW_CHECKOUT_BUTTON': 'LANDING_PAGE_SHOW_CHECKOUT_BUTTON' in request.form,
            'LANDING_PAGE_SHOW_RENEWAL_BUTTON': 'LANDING_PAGE_SHOW_RENEWAL_BUTTON' in request.form,
            'LANDING_PAGE_LOGO_PATH': _get_str('LANDING_PAGE_LOGO_PATH', current_app.config.get('LANDING_PAGE_LOGO_PATH', '')),
            'NAVBAR_USE_LOGO': 'NAVBAR_USE_LOGO' in request.form,
            'NAVBAR_LOGO_PATH': _get_str('NAVBAR_LOGO_PATH', current_app.config.get('NAVBAR_LOGO_PATH', '')),
            'NAVBAR_LOGO_HEIGHT': _get_int('NAVBAR_LOGO_HEIGHT', current_app.config.get('NAVBAR_LOGO_HEIGHT', 40)),
            'FAVICON_PATH': _get_str('FAVICON_PATH', current_app.config.get('FAVICON_PATH', 'favicon.ico')),
            'LANDING_PAGE_FOOTER_TEXT': _get_str('LANDING_PAGE_FOOTER_TEXT', current_app.config.get('LANDING_PAGE_FOOTER_TEXT', '')),
            'FOOTER_LICENSED_TO': _get_str('FOOTER_LICENSED_TO', current_app.config.get('FOOTER_LICENSED_TO', '')),
            # Server misc
            'SIGNUP_CODE_EXPIRATION_MINUTES': _get_int('SIGNUP_CODE_EXPIRATION_MINUTES', current_app.config.get('SIGNUP_CODE_EXPIRATION_MINUTES', 60)),
            'APP_NAME': _get_str('APP_NAME', current_app.config.get('APP_NAME', '')),
        }

        # Normalize reminder stages into a comma-separated integer list.
        reminder_stage_raw = settings_to_update.get('CHECKOUT_REMINDER_STAGES', '')
        reminder_stage_offsets = []
        invalid_stage_tokens = []
        for token in str(reminder_stage_raw).split(','):
            token = token.strip()
            if not token:
                continue
            try:
                reminder_stage_offsets.append(int(token))
            except ValueError:
                invalid_stage_tokens.append(token)

        if reminder_stage_offsets:
            settings_to_update['CHECKOUT_REMINDER_STAGES'] = ', '.join(
                str(item) for item in sorted(set(reminder_stage_offsets), reverse=True)
            )
        else:
            current_stages = current_app.config.get('CHECKOUT_REMINDER_STAGES', '7,2,0,-3,-7')
            if isinstance(current_stages, (list, tuple, set)):
                current_stages = ', '.join(str(item) for item in current_stages)
            settings_to_update['CHECKOUT_REMINDER_STAGES'] = str(current_stages)

        if invalid_stage_tokens:
            flash(
                f"Ignored invalid reminder stage values: {', '.join(invalid_stage_tokens)}",
                'warning',
            )

        # Validate cohort override JSON while preserving current config on invalid input.
        cohort_overrides_raw = settings_to_update.get('SCHOOL_YEAR_COHORT_OVERRIDES', '{}')
        try:
            parsed_overrides = json.loads(cohort_overrides_raw or '{}')
            if not isinstance(parsed_overrides, dict):
                raise ValueError('Cohort overrides must be a JSON object.')
            settings_to_update['SCHOOL_YEAR_COHORT_OVERRIDES'] = parsed_overrides
        except Exception:
            flash('Cohort overrides JSON is invalid. Keeping the previous value.', 'warning')
            settings_to_update['SCHOOL_YEAR_COHORT_OVERRIDES'] = current_app.config.get('SCHOOL_YEAR_COHORT_OVERRIDES', {})
        
        # Update app.config immediately (runtime changes)
        for setting_name, setting_value in settings_to_update.items():
            current_app.config[setting_name] = setting_value
        
        # Try to persist to config files (best effort - don't fail if it doesn't work)
        try:
            config_files_map = {
                'SECURITY_RATE_LIMITING_ENABLED': 'config/config_security.py',
                'SECURITY_RATE_LIMIT_ATTEMPTS': 'config/config_security.py',
                'SECURITY_RATE_LIMIT_WINDOW': 'config/config_security.py',
                'SECURITY_STRONG_PASSWORDS': 'config/config_security.py',
                'SECURITY_PASSWORD_MIN_LENGTH': 'config/config_security.py',
                'SECURITY_PASSWORD_REQUIRE_UPPERCASE': 'config/config_security.py',
                'SECURITY_PASSWORD_REQUIRE_LOWERCASE': 'config/config_security.py',
                'SECURITY_PASSWORD_REQUIRE_NUMBER': 'config/config_security.py',
                'SECURITY_CSV_ESCAPING': 'config/config_security.py',
                'SECURITY_INPUT_VALIDATION': 'config/config_security.py',
                'SECURITY_VALIDATE_FILE_TYPES': 'config/config_security.py',
                'SECURITY_SECURE_SESSIONS': 'config/config_security.py',
                'SECURITY_SESSION_COOKIE_HTTPONLY': 'config/config_security.py',
                'SECURITY_SESSION_COOKIE_SECURE': 'config/config_security.py',
                'SECURITY_SESSION_COOKIE_SAMESITE': 'config/config_security.py',
                'SECURITY_NORMALIZE_EMAILS': 'config/config_security.py',
                'SECURITY_DEDUPLICATE_DROPDOWNS': 'config/config_security.py',
                'SIGN_IN_ATTEMPTS_ENABLED': 'config/config_security.py',
                'GOOGLE_SHEETS_ENABLED': 'config/config_integrations.py',
                'GOOGLE_SHEETS_BACKUP_MODE': 'config/config_integrations.py',
                'GOOGLE_SHEETS_BACKUP_INTERVAL': 'config/config_integrations.py',
                'GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID': 'config/config_integrations.py',
                'GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME': 'config/config_integrations.py',
                'GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID': 'config/config_integrations.py',
                'GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME': 'config/config_integrations.py',
                'GOOGLE_FORMS_RENEWAL_WORKSHEET_NAME': 'config/config_integrations.py',
                'STUDENT_CHECKOUT_FORM_URL': 'config/config_integrations.py',
                'STUDENT_RENEWAL_FORM_URL': 'config/config_integrations.py',
                'GOOGLE_SHEETS_CREDENTIALS_FILE': 'config/config_integrations.py',
                'EMAIL_ENABLED': 'config/config_integrations.py',
                'EMAIL_HOST': 'config/config_integrations.py',
                'EMAIL_PORT': 'config/config_integrations.py',
                'EMAIL_ADDRESS': 'config/config_integrations.py',
                'EMAIL_PASSWORD': 'config/config_integrations.py',
                'CHECKOUT_REMINDER_STAGES': 'config/config_server.py',
                'LATE_EMAIL_INTERVAL_DAYS': 'config/config_server.py',
                'SCHOOL_YEAR_START_MM_DD': 'config/config_server.py',
                'SCHOOL_YEAR_END_MM_DD': 'config/config_server.py',
                'SCHOOL_YEAR_COHORT_OVERRIDES': 'config/config_server.py',
                'RENEWAL_WINDOW_MONTHS_BEFORE_END': 'config/config_server.py',
                'STORAGE_MANAGEMENT_ENABLED': 'config/config_integrations.py',
                'GOOGLE_DRIVE_STORAGE_LIMIT_GB': 'config/config_integrations.py',
                'GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT': 'config/config_integrations.py',
                'LOCAL_STORAGE_WARNING_THRESHOLD_GB': 'config/config_integrations.py',
                'CLOUD_STORAGE_PRIORITY_PERCENT': 'config/config_integrations.py',
                'LOCAL_COMPRESSION_QUALITY': 'config/config_integrations.py',
                'LOCAL_COMPRESSION_MAX_WIDTH': 'config/config_integrations.py',
                'LOCAL_COMPRESSION_MAX_HEIGHT': 'config/config_integrations.py',
                'PRIORITY_IMAGE_AGE_DAYS': 'config/config_integrations.py',
                'AUTO_CLEANUP_ENABLED': 'config/config_integrations.py',
                'AUTO_CLEANUP_THRESHOLD_PERCENT': 'config/config_integrations.py',
                'MIN_IMAGE_RETENTION_DAYS': 'config/config_integrations.py',
                'AUTO_REBALANCE_ENABLED': 'config/config_integrations.py',
                'REBALANCE_CHECK_INTERVAL_HOURS': 'config/config_integrations.py',
                'LANDING_PAGE_ENABLED': 'config/config_landing_page.py',
                'PUBLIC_CATALOG_ENABLED': 'config/config_landing_page.py',
                'FEATURES_PAGE_ENABLED': 'config/config_landing_page.py',
                'LANDING_PAGE_TITLE': 'config/config_landing_page.py',
                'LANDING_PAGE_SUBTITLE': 'config/config_landing_page.py',
                'LANDING_PAGE_SHOW_STATS': 'config/config_landing_page.py',
                'LANDING_PAGE_SHOW_FEATURES': 'config/config_landing_page.py',
                'LANDING_PAGE_SHOW_HERO_ICON': 'config/config_landing_page.py',
                'LANDING_PAGE_SHOW_NAVBAR_ICON': 'config/config_landing_page.py',
                'LANDING_PAGE_SHOW_CHECKOUT_BUTTON': 'config/config_landing_page.py',
                'LANDING_PAGE_SHOW_RENEWAL_BUTTON': 'config/config_landing_page.py',
                'LANDING_PAGE_LOGO_PATH': 'config/config_landing_page.py',
                'NAVBAR_USE_LOGO': 'config/config_landing_page.py',
                'NAVBAR_LOGO_PATH': 'config/config_landing_page.py',
                'NAVBAR_LOGO_HEIGHT': 'config/config_landing_page.py',
                'FAVICON_PATH': 'config/config_landing_page.py',
                'LANDING_PAGE_FOOTER_TEXT': 'config/config_landing_page.py',
                'FOOTER_LICENSED_TO': 'config/config_landing_page.py',
                'SIGNUP_CODE_EXPIRATION_MINUTES': 'config/config_server.py',
                'APP_NAME': 'config/config.py',
            }
            
            # Group settings by config file
            files_to_update = {}
            for setting_name, setting_value in settings_to_update.items():
                config_file = config_files_map.get(setting_name)
                if config_file:
                    if config_file not in files_to_update:
                        files_to_update[config_file] = {}
                    files_to_update[config_file][setting_name] = setting_value
            
            # Update each config file. Track per-file failures so a partial
            # write doesn't masquerade as success.
            persistence_errors = []
            verification_misses = []

            for config_file, settings in files_to_update.items():
                config_path = os.path.join(current_app.base_dir, config_file)

                if not os.path.exists(config_path):
                    persistence_errors.append(f'{config_file}: file does not exist at {config_path}')
                    continue

                try:
                    with open(config_path, 'r', encoding='utf-8') as f:
                        config_content = f.read()

                    for setting_name, setting_value in settings.items():
                        # Use a callable replacement so re.sub does not re-interpret
                        # backslash sequences (e.g. \n, \g) inside repr(value).
                        if isinstance(setting_value, bool):
                            pattern = rf'^({setting_name}\s*=\s*)(True|False)'
                            new_token = str(setting_value)
                        elif isinstance(setting_value, int):
                            pattern = rf'^({setting_name}\s*=\s*)([0-9]+)'
                            new_token = str(setting_value)
                        else:
                            pattern = rf'^({setting_name}\s*=\s*)(.*)'
                            new_token = repr(setting_value)
                        config_content = re.sub(
                            pattern,
                            lambda m, t=new_token: m.group(1) + t,
                            config_content,
                            flags=re.MULTILINE,
                        )

                    with open(config_path, 'w', encoding='utf-8') as f:
                        f.write(config_content)

                    # Read back and verify each setting actually shows the new value.
                    # Catches silent regex misses (e.g. a key not present in the file
                    # at all) and any post-write corruption.
                    with open(config_path, 'r', encoding='utf-8') as f:
                        verify_content = f.read()
                    for setting_name, setting_value in settings.items():
                        if isinstance(setting_value, bool):
                            check = rf'^{setting_name}\s*=\s*{setting_value}\b'
                        elif isinstance(setting_value, int):
                            check = rf'^{setting_name}\s*=\s*{setting_value}\b'
                        else:
                            check = rf'^{setting_name}\s*=\s*{re.escape(repr(setting_value))}\s*$'
                        if not re.search(check, verify_content, flags=re.MULTILINE):
                            verification_misses.append(f'{config_file}: {setting_name} did not persist')

                    current_app.logger.info(
                        f"[Settings] persisted to {config_file}: {sorted(settings.keys())}"
                    )
                except Exception as e:
                    persistence_errors.append(f'{config_file}: {type(e).__name__}: {e}')
                    current_app.logger.error(
                        f"[Settings] failed to persist {config_file}: {e}", exc_info=True
                    )
        except Exception as e:
            persistence_errors = [f'unexpected error: {type(e).__name__}: {e}']
            verification_misses = []
            current_app.logger.error(
                f"[Settings] outer save failure: {e}", exc_info=True
            )

        persistence_failed = bool(persistence_errors) or bool(verification_misses)
        safe_settings_to_log = _redact_sensitive(settings_to_update)
        current_app.audit_logger.log(
            'SETTINGS_SAVED',
            f'Settings updated by {session.get("user", "Unknown")}: {safe_settings_to_log}'
        )
        if persistence_failed:
            details = '; '.join(persistence_errors + verification_misses)
            flash(
                'Settings could not be saved to disk: ' + details +
                '. The change is live in this worker but will not survive a restart.',
                'error'
            )
        else:
            flash('✓ Settings saved successfully! Changes applied immediately.', 'success')
        return redirect(url_for('admin.settings'))
    
    # GET request - just read current values from app.config
    audit_entries = current_app.audit_logger.get_recent_entries(50)
    current_settings = dict(current_app.config)
    reminder_stages = current_settings.get('CHECKOUT_REMINDER_STAGES', '7,2,0,-3,-7')
    if isinstance(reminder_stages, (list, tuple, set)):
        current_settings['CHECKOUT_REMINDER_STAGES'] = ', '.join(str(item) for item in reminder_stages)

    cohort_overrides = current_settings.get('SCHOOL_YEAR_COHORT_OVERRIDES', '{}')
    if isinstance(cohort_overrides, dict):
        current_settings['SCHOOL_YEAR_COHORT_OVERRIDES'] = json.dumps(cohort_overrides, indent=2)
    elif cohort_overrides is None:
        current_settings['SCHOOL_YEAR_COHORT_OVERRIDES'] = '{}'

    current_settings['EMAIL_PASSWORD'] = ''
    current_settings['ADMIN_PASSWORD_HASH'] = ''
    
    return render_template('admin_settings.html',
                         current_settings=current_settings,
                         feature_settings=current_app.feature_settings.load(),
                         audit_entries=audit_entries,
                         current_graduating_year=get_current_graduating_year(current_app.config),
                         config=current_app.config)


@admin_bp.route('/settings/test-email', methods=['POST'])
def test_email():
    """Send a test email of the specified type to the given address."""
    from flask import current_app
    if 'user' not in session:
        return jsonify({'success': False, 'error': 'Not authenticated'}), 401

    email_type = request.json.get('type', '')
    recipient = request.json.get('recipient', '').strip()

    if not recipient:
        return jsonify({'success': False, 'error': 'Recipient email is required'})

    if not current_app.config.get('EMAIL_ENABLED', False):
        return jsonify({'success': False, 'error': 'Email notifications are disabled. Enable email in settings first.'})

    email_service = current_app.email_service
    sample_instrument = {'brand': 'Yamaha', 'type': 'Trumpet', 'uuid': 'TEST-0001'}
    sample_request = {
        'student_name': 'Test Student',
        'student_id': 'S12345',
        'grad_year': '2026',
        'checkout_term': 'School Year',
        'instrument_brand': 'Yamaha',
        'instrument_type': 'Trumpet',
        'uuid': 'TEST-0001',
    }

    try:
        if email_type == 'admin_notification':
            ok = email_service.send_admin_notification([recipient], sample_request)
        elif email_type == 'admin_daily_summary':
            from datetime import datetime as _dt
            ok = email_service.send_admin_daily_summary(
                [recipient],
                [sample_request, {**sample_request, 'student_name': 'Second Student', 'instrument_type': 'Clarinet', 'uuid': 'TEST-0002'}],
                _dt.now(),
            )
        elif email_type == 'checkout_approved':
            ok = email_service.send_student_notification(recipient, 'Test Student', sample_instrument, 'approved')
        elif email_type == 'checkout_denied':
            ok = email_service.send_student_notification(recipient, 'Test Student', sample_instrument, 'denied', reason='Instrument not available')
        elif email_type == 'return_reminder':
            from datetime import datetime as _dt, timedelta
            ok = email_service.send_return_reminder(
                recipient, 'Test Student', sample_instrument,
                _dt.now().date() + timedelta(days=3), days_until_due=3,
            )
        elif email_type == 'return_reminder_overdue':
            from datetime import datetime as _dt, timedelta
            ok = email_service.send_return_reminder(
                recipient, 'Test Student', sample_instrument,
                _dt.now().date() - timedelta(days=2), days_until_due=-2,
            )
        elif email_type == 'return_confirmation':
            ok = email_service.send_return_confirmation(recipient, 'Test Student', sample_instrument)
        elif email_type == 'renewal_notification':
            from datetime import timedelta
            new_due = datetime.now().date() + timedelta(days=180)
            ok = email_service.send_renewal_notification(recipient, 'Test Student', sample_instrument, 'school year', new_due)
        elif email_type == 'renewal_rejection':
            ok = email_service.send_renewal_rejection(
                recipient, 'Test Student', 'Yamaha Trumpet',
                'Graduating seniors cannot renew — please return the instrument to the music department.'
            )
        else:
            return jsonify({'success': False, 'error': f'Unknown email type: {email_type}'})
    except Exception as e:
        current_app.logger.error(f"Test email error ({email_type}): {e}", exc_info=True)
        return jsonify({'success': False, 'error': str(e)})

    if ok:
        return jsonify({'success': True})
    return jsonify({'success': False, 'error': 'Failed to send email. Check SMTP configuration and application logs.'})


@admin_bp.route('/user-management')
def user_management():
    """User management page."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    return redirect(url_for('admin.user_menu'))


@admin_bp.route('/user-menu')
def user_menu():
    """User menu with signup codes."""
    return redirect(url_for('admin.users'))


@admin_bp.route('/users')
def users():
    """User management page — list all users, manage access."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    all_users = current_app.user_model.get_all_users()
    active_codes = current_app.signup_manager.get_active_codes()
    signup_url_base = request.host_url.rstrip('/') + url_for('auth.signup')
    return render_template('admin_users.html',
                           user=session.get('user', 'Unknown'),
                           all_users=all_users,
                           active_codes=active_codes,
                           signup_url_base=signup_url_base,
                           config=current_app.config)


@admin_bp.route('/users/delete', methods=['POST'])
def users_delete():
    """Remove a regular user by email."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    email = request.form.get('email', '').strip()
    if not email:
        flash('No email provided.', 'danger')
        return redirect(url_for('admin.users'))
    if email.lower() == current_app.config.get('ADMIN_EMAIL', '').lower():
        flash('Cannot delete the admin account.', 'danger')
        return redirect(url_for('admin.users'))
    if current_app.user_model.delete_user(email):
        flash(f'User {email} removed.', 'success')
    else:
        flash(f'User {email} not found.', 'warning')
    return redirect(url_for('admin.users'))


@admin_bp.route('/users/add', methods=['POST'])
def users_add():
    """Manually add a new user."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    first_name = request.form.get('first_name', '').strip()
    last_name = request.form.get('last_name', '').strip()
    email = request.form.get('email', '').strip()
    password = request.form.get('password', '').strip()
    if not all([first_name, last_name, email, password]):
        flash('All fields are required to add a user.', 'danger')
        return redirect(url_for('admin.users'))
    if current_app.user_model.exists(email):
        flash(f'{email} is already registered.', 'warning')
        return redirect(url_for('admin.users'))
    current_app.user_model.register(first_name, last_name, email, password)
    flash(f'User {first_name} {last_name} ({email}) added.', 'success')
    return redirect(url_for('admin.users'))


@admin_bp.route('/users/invite', methods=['POST'])
def users_invite():
    """Generate a signup code and optionally email the invite link."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    recipient_email = request.form.get('invite_email', '').strip()
    code, expires_at = current_app.signup_manager.create()
    signup_link = request.host_url.rstrip('/') + url_for('auth.signup') + f'?code={code}'

    if recipient_email and current_app.config.get('EMAIL_ENABLED'):
        app_name = current_app.config.get('APP_NAME', 'Instrument Tracking')
        subject = f'You\'ve been invited to {app_name}'
        body = (
            f'Hi,\n\nYou have been invited to join {app_name}.\n\n'
            f'Click the link below (or copy it into your browser) to create your account:\n\n'
            f'{signup_link}\n\n'
            f'This invite link expires at {expires_at}.\n\n'
            f'— {app_name} Admin'
        )
        try:
            current_app.email_service._send_plain(recipient_email, subject, body)
            flash(f'Invite sent to {recipient_email}. Code: {code}', 'success')
        except Exception as e:
            current_app.logger.warning(f'Invite email failed: {e}')
            flash(f'Email failed — share this link manually: {signup_link}', 'warning')
    else:
        flash(f'Invite link generated. Share it: {signup_link}', 'success')
    return redirect(url_for('admin.users'))


_SHELL_UNLOCK_SECONDS = 30 * 60  # 30-minute session


def _shell_is_unlocked():
    ts = session.get('shell_unlocked_at')
    if not ts:
        return False
    try:
        unlocked = datetime.fromisoformat(ts)
        return (datetime.utcnow() - unlocked).total_seconds() < _SHELL_UNLOCK_SECONDS
    except Exception:
        return False


@admin_bp.route('/shell/lock')
def shell_lock():
    """Manually lock the shell session."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    session.pop('shell_unlocked_at', None)
    return redirect(url_for('admin.shell'))


@admin_bp.route('/shell/unlock', methods=['POST'])
def shell_unlock():
    """Verify admin password and grant shell access for this session."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    password = request.form.get('shell_password', '')
    pw_hash = current_app.config.get('ADMIN_PASSWORD_HASH', '')
    if pw_hash.startswith('$2') and bcrypt.checkpw(password.encode('utf-8'), pw_hash.encode('utf-8')):
        session['shell_unlocked_at'] = datetime.utcnow().isoformat()
        return redirect(url_for('admin.shell'))
    flash('Incorrect admin password.', 'danger')
    return redirect(url_for('admin.shell'))


@admin_bp.route('/shell', methods=['GET', 'POST'])
def shell():
    """Server shell — execute commands on the host machine."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    if request.method == 'GET':
        return render_template('admin_shell.html',
                               user=session.get('user', 'Unknown'),
                               config=current_app.config,
                               shell_unlocked=_shell_is_unlocked(),
                               unlock_minutes=_SHELL_UNLOCK_SECONDS // 60)
    # POST — execute command; require active shell unlock
    if not _shell_is_unlocked():
        return jsonify({'stdout': '', 'stderr': 'Shell session expired. Re-authenticate.', 'returncode': 403}), 403
    cmd = request.form.get('cmd', '').strip()
    if not cmd:
        return jsonify({'stdout': '', 'stderr': '', 'returncode': 0})
    try:
        result = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, timeout=30
        )
        return jsonify({
            'stdout': result.stdout,
            'stderr': result.stderr,
            'returncode': result.returncode,
        })
    except subprocess.TimeoutExpired:
        return jsonify({'stdout': '', 'stderr': 'Command timed out (30s limit).', 'returncode': -1})
    except Exception as e:
        return jsonify({'stdout': '', 'stderr': str(e), 'returncode': -1})


@admin_bp.route('/manual-checkout', methods=['GET', 'POST'])
def manual_checkout():
    """Manual checkout page for admin-initiated checkouts."""
    from flask import current_app
    
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    
    if request.method == 'POST':
        uuid = request.form.get('uuid', '').strip()
        student_name = request.form.get('student_name', '').strip()
        student_email = request.form.get('student_email', '').strip()
        student_id = request.form.get('student_id', '').strip()
        grad_year = request.form.get('grad_year', '').strip()
        checkout_term = request.form.get('checkout_term', '').strip()
        condition_out = request.form.get('condition_out', 'Good')
        notes = request.form.get('notes', '').strip()
        override = request.form.get('override') == 'true'
        
        # UUID, student name, and checkout term are required. Without a term,
        # the due date can't be computed correctly against the school year.
        valid_terms = ('School Year', 'Summer', 'Both')
        if not uuid or not student_name or checkout_term not in valid_terms:
            missing = []
            if not uuid: missing.append('UUID/Barcode')
            if not student_name: missing.append('Student Name')
            if checkout_term not in valid_terms: missing.append('Checkout Term')
            flash(f'Required fields missing: {", ".join(missing)}. '
                  f'Note: Email, Student ID, and Grad Year are optional but recommended for record-keeping.', 'danger')
            return redirect(url_for('admin.manual_checkout'))
        
        # Find instrument
        instrument = current_app.instrument_model.get_by_uuid(uuid)
        if not instrument:
            flash(f'Instrument with UUID {uuid} not found.', 'danger')
            return redirect(url_for('admin.manual_checkout'))
        
        if instrument.get('checked_out') == 'Yes' and not override:
            current_student = instrument.get('student_name', 'Unknown')
            flash(f'Instrument {uuid} is already checked out to {current_student}. '
                  f'Use the "Override" option to reassign this instrument to a new student.', 'warning')
            return redirect(url_for('admin.manual_checkout'))
        
        checkout_date = datetime.now()
        due_date = compute_due_date_for_term(
            checkout_date,
            checkout_term,
            current_app.config,
            grad_year=grad_year
        )

        # Perform checkout
        success = current_app.instrument_model.update_instrument(
            uuid,
            checked_out='Yes',
            student_name=student_name,
            student_email=student_email,
            student_id=student_id,
            grad_year=grad_year,
            checkout_term=checkout_term,
            checkout_date=checkout_date.isoformat(),
            due_date=due_date.isoformat()
        )
        
        if success:
            current_app.return_reminder_tracker.clear_for_instrument(uuid)
            # Log checkout history
            current_app.checkout_history.log_checkout(
                uuid=uuid,
                student_name=student_name,
                student_email=student_email,
                student_id=student_id,
                grad_year=grad_year,
                checkout_term=checkout_term,
                condition_out=condition_out,
                admin_user=session.get('user', 'Unknown'),
                admin_notes=notes or f'Manual checkout - {checkout_term}'
            )
            
            flash(f'Successfully checked out {instrument.get("brand")} {instrument.get("instrument_type")} to {student_name}.', 'success')
            push_to_sheets_if_enabled('manual checkout')
            return redirect(url_for('admin.manual_checkout'))
        else:
            flash('Failed to checkout instrument.', 'danger')
            return redirect(url_for('admin.manual_checkout'))
    
    # GET request - show form
    available_instruments = [i for i in current_app.instrument_model.get_all() if i.get('checked_out') != 'Yes']
    return render_template('admin_manual_checkout.html',
                         instruments=available_instruments,
                         term_due_dates=get_term_due_dates(current_app.config),
                         config=current_app.config)


# Export routes
@admin_bp.route('/export/instruments')
def export_instruments():
    """Export instruments to CSV."""
    from flask import current_app
    
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    
    if not current_app.feature_settings.get('export_functionality_enabled', True):
        flash('Export disabled: The export functionality is currently disabled by an administrator. '
              'Contact your system administrator to enable exports in the settings.', 'error')
        return redirect(url_for('instruments.list_instruments'))
    
    current_app.audit_logger.log('EXPORT', 'Exported instruments list')
    
    try:
        instruments = current_app.instrument_model.get_all()
        
        output = io.StringIO()
        if instruments:
            fieldnames = instruments[0].keys()
            writer = csv.DictWriter(output, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(instruments)
        
        response = make_response(output.getvalue())
        response.headers['Content-Disposition'] = f'attachment; filename=instruments_export_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
        response.headers['Content-Type'] = 'text/csv'
        
        return response
    except Exception as e:
        current_app.logger.error(f"Error exporting instruments: {e}")
        flash(f'Export failed: Unable to generate instruments CSV file. '
              f'Error: {str(e)}. Check application logs for details.', 'error')
        return redirect(url_for('instruments.list_instruments'))


@admin_bp.route('/export/users')
def export_users():
    """Export users to CSV (excluding passwords)."""
    from flask import current_app
    
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    
    if not current_app.feature_settings.get('export_functionality_enabled', True):
        flash('Export functionality is disabled', 'error')
        return redirect(url_for('admin.dashboard'))
    
    current_app.audit_logger.log('EXPORT', 'Exported users list')
    
    try:
        users = []
        with open(current_app.user_model.csv_file, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                user_data = {k: v for k, v in row.items() if k != 'password'}
                users.append(user_data)
        
        output = io.StringIO()
        if users:
            fieldnames = users[0].keys()
            writer = csv.DictWriter(output, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(users)
        
        response = make_response(output.getvalue())
        response.headers['Content-Disposition'] = f'attachment; filename=users_export_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
        response.headers['Content-Type'] = 'text/csv'
        
        return response
    except Exception as e:
        current_app.logger.error(f"Error exporting users: {e}")
        flash(f'User export failed: Unable to generate users CSV file. '
              f'Error: {str(e)}. Ensure the users.csv file exists and is readable.', 'error')
        return redirect(url_for('admin.dashboard'))


@admin_bp.route('/export/checkout-history')
def export_checkout_history():
    """Export checkout history to CSV."""
    from flask import current_app
    
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    
    if not current_app.feature_settings.get('export_functionality_enabled', True):
        flash('Export disabled: Checkout history export is currently disabled. '
              'Enable export functionality in settings to download history.', 'error')
        return redirect(url_for('admin.dashboard'))
    
    current_app.audit_logger.log('EXPORT', 'Exported checkout history')
    
    try:
        history = current_app.checkout_history.get_all()
        
        output = io.StringIO()
        if history:
            fieldnames = history[0].keys()
            writer = csv.DictWriter(output, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(history)
        
        response = make_response(output.getvalue())
        response.headers['Content-Disposition'] = f'attachment; filename=checkout_history_export_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
        response.headers['Content-Type'] = 'text/csv'
        
        return response
    except Exception as e:
        current_app.logger.error(f"Error exporting checkout history: {e}")
        flash(f'History export failed: Unable to generate checkout history CSV. '
              f'Error: {str(e)}. Check that checkout_history.csv exists and is accessible.', 'error')
        return redirect(url_for('admin.dashboard'))
