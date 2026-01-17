"""Admin dashboard and settings routes."""

import os
import re
import csv
import io
from flask import Blueprint, request, redirect, url_for, session, flash, render_template, jsonify, make_response, current_app
from datetime import datetime
from app.utils.helpers import compute_due_date_for_term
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
            return value.strip() if value is not None else (default or '')

        # Update feature settings
        feature_fields = [
            'audit_logging_enabled',
            'csv_formula_escaping_enabled',
            'export_functionality_enabled',
            'activity_metrics_enabled',
            'confirmation_dialogs_enabled'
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
            'EMAIL_PASSWORD': _get_str('EMAIL_PASSWORD', current_app.config.get('EMAIL_PASSWORD', '')),
            'SCHOOL_YEAR_START_MM_DD': _get_str('SCHOOL_YEAR_START_MM_DD', current_app.config.get('SCHOOL_YEAR_START_MM_DD', '08-15')),
            'SCHOOL_YEAR_END_MM_DD': _get_str('SCHOOL_YEAR_END_MM_DD', current_app.config.get('SCHOOL_YEAR_END_MM_DD', '06-15')),
            # Landing/public
            'LANDING_PAGE_ENABLED': 'LANDING_PAGE_ENABLED' in request.form,
            'PUBLIC_CATALOG_ENABLED': 'PUBLIC_CATALOG_ENABLED' in request.form,
            'FEATURES_PAGE_ENABLED': 'FEATURES_PAGE_ENABLED' in request.form,
            'LANDING_PAGE_TITLE': _get_str('LANDING_PAGE_TITLE', current_app.config.get('LANDING_PAGE_TITLE', '')),
            'LANDING_PAGE_SUBTITLE': _get_str('LANDING_PAGE_SUBTITLE', current_app.config.get('LANDING_PAGE_SUBTITLE', '')),
            'LANDING_PAGE_SHOW_STATS': 'LANDING_PAGE_SHOW_STATS' in request.form,
            'LANDING_PAGE_SHOW_FEATURES': 'LANDING_PAGE_SHOW_FEATURES' in request.form,
            'LANDING_PAGE_LOGO_PATH': _get_str('LANDING_PAGE_LOGO_PATH', current_app.config.get('LANDING_PAGE_LOGO_PATH', '')),
            'NAVBAR_USE_LOGO': 'NAVBAR_USE_LOGO' in request.form,
            'NAVBAR_LOGO_PATH': _get_str('NAVBAR_LOGO_PATH', current_app.config.get('NAVBAR_LOGO_PATH', '')),
            'NAVBAR_LOGO_HEIGHT': _get_int('NAVBAR_LOGO_HEIGHT', current_app.config.get('NAVBAR_LOGO_HEIGHT', 40)),
            'FAVICON_PATH': _get_str('FAVICON_PATH', current_app.config.get('FAVICON_PATH', 'favicon.ico')),
            'LANDING_PAGE_FOOTER_TEXT': _get_str('LANDING_PAGE_FOOTER_TEXT', current_app.config.get('LANDING_PAGE_FOOTER_TEXT', '')),
            # Server misc
            'SIGNUP_CODE_EXPIRATION_MINUTES': _get_int('SIGNUP_CODE_EXPIRATION_MINUTES', current_app.config.get('SIGNUP_CODE_EXPIRATION_MINUTES', 60)),
        }
        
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
                'GOOGLE_SHEETS_CREDENTIALS_FILE': 'config/config_integrations.py',
                'EMAIL_ENABLED': 'config/config_integrations.py',
                'EMAIL_HOST': 'config/config_integrations.py',
                'EMAIL_PORT': 'config/config_integrations.py',
                'EMAIL_ADDRESS': 'config/config_integrations.py',
                'EMAIL_PASSWORD': 'config/config_integrations.py',
                'SCHOOL_YEAR_START_MM_DD': 'config/config_server.py',
                'SCHOOL_YEAR_END_MM_DD': 'config/config_server.py',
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
                'LANDING_PAGE_LOGO_PATH': 'config/config_landing_page.py',
                'NAVBAR_USE_LOGO': 'config/config_landing_page.py',
                'NAVBAR_LOGO_PATH': 'config/config_landing_page.py',
                'NAVBAR_LOGO_HEIGHT': 'config/config_landing_page.py',
                'FAVICON_PATH': 'config/config_landing_page.py',
                'LANDING_PAGE_FOOTER_TEXT': 'config/config_landing_page.py',
                'SIGNUP_CODE_EXPIRATION_MINUTES': 'config/config_server.py',
            }
            
            # Group settings by config file
            files_to_update = {}
            for setting_name, setting_value in settings_to_update.items():
                config_file = config_files_map.get(setting_name)
                if config_file:
                    if config_file not in files_to_update:
                        files_to_update[config_file] = {}
                    files_to_update[config_file][setting_name] = setting_value
            
            # Update each config file
            for config_file, settings in files_to_update.items():
                config_path = os.path.join(current_app.base_dir, config_file)
                
                if os.path.exists(config_path):
                    with open(config_path, 'r', encoding='utf-8') as f:
                        config_content = f.read()
                    
                    for setting_name, setting_value in settings.items():
                        if isinstance(setting_value, bool):
                            pattern = rf'^({setting_name}\s*=\s*)(True|False)'
                            replacement = rf'\g<1>{setting_value}'
                        elif isinstance(setting_value, int):
                            pattern = rf'^({setting_name}\s*=\s*)([0-9]+)'
                            replacement = rf'\g<1>{setting_value}'
                        else:
                            pattern = rf'^({setting_name}\s*=\s*)(.*)'
                            replacement = rf"\g<1>{repr(setting_value)}"
                        config_content = re.sub(pattern, replacement, config_content, flags=re.MULTILINE)
                    
                    with open(config_path, 'w', encoding='utf-8') as f:
                        f.write(config_content)
                    
                    current_app.logger.info(f"Updated config file: {config_file}")
        except Exception as e:
            current_app.logger.warning(f"Could not persist settings to file (changes still applied to runtime): {str(e)}")
        
        current_app.audit_logger.log('SETTINGS_SAVED', f'Settings updated by {session.get("user", "Unknown")}: {settings_to_update}')
        flash('✓ Settings saved successfully! Changes applied immediately.', 'success')
        return redirect(url_for('admin.settings'))
    
    # GET request - just read current values from app.config
    audit_entries = current_app.audit_logger.get_recent_entries(50)
    
    return render_template('admin_settings.html',
                         current_settings=current_app.config,
                         feature_settings=current_app.feature_settings.load(),
                         audit_entries=audit_entries,
                         config=current_app.config)


@admin_bp.route('/user-management')
def user_management():
    """User management page."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    return redirect(url_for('admin.user_menu'))


@admin_bp.route('/user-menu')
def user_menu():
    """User menu with signup codes."""
    from flask import current_app
    
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    
    active_codes = current_app.signup_manager.get_active_codes()
    return render_template('user_menu.html',
                         user=session.get('user', 'Unknown'),
                         active_codes=active_codes,
                         config=current_app.config)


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
        
        # Only UUID and student name are truly required for checkout
        if not uuid or not student_name:
            missing = []
            if not uuid: missing.append('UUID/Barcode')
            if not student_name: missing.append('Student Name')
            flash(f'Required fields missing: {", ".join(missing)}. '
                  f'Note: Email, Student ID, Grad Year, and Checkout Term are optional but recommended for record-keeping.', 'danger')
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
        due_date = compute_due_date_for_term(checkout_date, checkout_term, current_app.config)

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
            
            # Backup to Google Sheets if enabled
            if current_app.config.get('GOOGLE_SHEETS_ENABLED') and \
               current_app.config.get('GOOGLE_SHEETS_BACKUP_MODE') == 'on_edit':
                try:
                    current_app.google_sheets.push_instruments()
                except Exception as e:
                    current_app.logger.error(f"Failed to backup after manual checkout: {e}")
            
            flash(f'Successfully checked out {instrument.get("brand")} {instrument.get("instrument_type")} to {student_name}.', 'success')
            return redirect(url_for('admin.manual_checkout'))
        else:
            flash('Failed to checkout instrument.', 'danger')
            return redirect(url_for('admin.manual_checkout'))
    
    # GET request - show form
    available_instruments = [i for i in current_app.instrument_model.get_all() if i.get('checked_out') != 'Yes']
    return render_template('admin_manual_checkout.html',
                         instruments=available_instruments,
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
