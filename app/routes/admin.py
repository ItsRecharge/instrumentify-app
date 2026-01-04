"""Admin dashboard and settings routes."""

import os
import re
import csv
import io
from flask import Blueprint, request, redirect, url_for, session, flash, render_template, jsonify, make_response, current_app
from datetime import datetime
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
        }
        
        # Update app.config immediately (runtime changes)
        for setting_name, setting_value in settings_to_update.items():
            current_app.config[setting_name] = setting_value
        
        # Try to persist to config files (best effort - don't fail if it doesn't work)
        try:
            config_files_map = {
                'SECURITY_RATE_LIMITING_ENABLED': 'config/config_security.py',
                'SECURITY_STRONG_PASSWORDS': 'config/config_security.py',
                'SECURITY_CSV_ESCAPING': 'config/config_security.py',
                'SECURITY_INPUT_VALIDATION': 'config/config_security.py',
                'SECURITY_VALIDATE_FILE_TYPES': 'config/config_security.py',
                'SECURITY_SECURE_SESSIONS': 'config/config_security.py',
                'SECURITY_NORMALIZE_EMAILS': 'config/config_security.py',
                'SECURITY_DEDUPLICATE_DROPDOWNS': 'config/config_security.py',
                'GOOGLE_SHEETS_ENABLED': 'config/config_integrations.py',
                'EMAIL_ENABLED': 'config/config_integrations.py',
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
                        pattern = rf'^({setting_name}\s*=\s*)(True|False)'
                        replacement = rf'\g<1>{setting_value}'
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
        
        if not all([uuid, student_name, student_email, student_id, grad_year, checkout_term]):
            flash('All required fields must be filled out.', 'danger')
            return redirect(url_for('admin.manual_checkout'))
        
        # Find instrument
        instrument = current_app.instrument_model.get_by_uuid(uuid)
        if not instrument:
            flash(f'Instrument with UUID {uuid} not found.', 'danger')
            return redirect(url_for('admin.manual_checkout'))
        
        if instrument.get('checked_out') == 'Yes':
            flash(f'Instrument {uuid} is already checked out.', 'warning')
            return redirect(url_for('admin.manual_checkout'))
        
        # Perform checkout
        success = current_app.instrument_model.update_instrument(
            uuid,
            checked_out='Yes',
            student_name=student_name,
            student_email=student_email,
            student_id=student_id,
            grad_year=grad_year,
            checkout_term=checkout_term,
            condition_out=condition_out,
            checkout_date=datetime.now().isoformat()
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
        flash('Export functionality is disabled', 'error')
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
        flash('Error exporting instruments', 'error')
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
        flash('Error exporting users', 'error')
        return redirect(url_for('admin.dashboard'))


@admin_bp.route('/export/checkout-history')
def export_checkout_history():
    """Export checkout history to CSV."""
    from flask import current_app
    
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    
    if not current_app.feature_settings.get('export_functionality_enabled', True):
        flash('Export functionality is disabled', 'error')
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
        flash('Error exporting checkout history', 'error')
        return redirect(url_for('admin.dashboard'))
