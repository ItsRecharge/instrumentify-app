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
    from flask import current_app
    
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    stor_info = None
    if current_app.config.get('STORAGE_MANAGEMENT_ENABLED') and current_app.storage_manager:  # might not have a storage_manager
        try:
            stor_info = current_app.storage_manager.get_storage_summary()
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
                         storage_info=stor_info)


@admin_bp.route('/settings', methods=['GET', 'POST'])
def settings():
    from flask import current_app
    
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    if request.method == 'POST':
        def _get_int(nm, dflt):
            try:
                return int(request.form.get(nm, dflt))
            except (TypeError, ValueError):
                return dflt

        def _get_str(nm, dflt=''):
            val = request.form.get(nm, dflt)
            if val is None:
                return dflt or ''

            if isinstance(val, str):
                return val.strip()
            return str(val).strip()

        def _get_secret(nm):
            sub = request.form.get(nm)
            if sub is None:
                return current_app.config.get(nm, '')
            sub = sub.strip()
            if not sub:
                return current_app.config.get(nm, '')
            return sub

        def _redact_sensitive(mp):
            clean = {}
            secret_keys = {'EMAIL_PASSWORD', 'ADMIN_PASSWORD', 'ADMIN_PASSWORD_HASH', 'SECRET_KEY'}
            for k, v in mp.items():
                if k in secret_keys and v:
                    clean[k] = '***REDACTED***'
                else:
                    clean[k] = v

            return clean

        feat_fields = [
            'audit_logging_enabled',
            'csv_formula_escaping_enabled',
            'export_functionality_enabled',
            'activity_metrics_enabled',
            'confirmation_dialogs_enabled',
            'auto_renew_enabled',
        ]


        feats = {fld: fld in request.form for fld in feat_fields}  # unchecked boxes just dont get sent


        if current_app.feature_settings.save(feats):
            current_app.audit_logger.log('SETTINGS_UPDATE', f'Updated feature settings: {feats}')


        to_save = {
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
            'EMAIL_HOST': _get_str('EMAIL_HOST', current_app.config.get('EMAIL_HOST', '')),
            'EMAIL_PORT': _get_int('EMAIL_PORT', current_app.config.get('EMAIL_PORT', 587)),  #587 for starttls
            'EMAIL_ADDRESS': _get_str('EMAIL_ADDRESS', current_app.config.get('EMAIL_ADDRESS', '')),
            'EMAIL_PASSWORD': _get_secret('EMAIL_PASSWORD'),  # blank keeps the old one
            'CHECKOUT_REMINDER_STAGES': _get_str('CHECKOUT_REMINDER_STAGES', current_app.config.get('CHECKOUT_REMINDER_STAGES', '7,2,0,-3,-7')),  # days before due, negative = after
            'LATE_EMAIL_INTERVAL_DAYS': _get_int('LATE_EMAIL_INTERVAL_DAYS', current_app.config.get('LATE_EMAIL_INTERVAL_DAYS', 0)),
            'SCHOOL_YEAR_START_MM_DD': _get_str('SCHOOL_YEAR_START_MM_DD', current_app.config.get('SCHOOL_YEAR_START_MM_DD', '08-15')),
            'SCHOOL_YEAR_END_MM_DD': _get_str('SCHOOL_YEAR_END_MM_DD', current_app.config.get('SCHOOL_YEAR_END_MM_DD', '06-15')),
            'SCHOOL_YEAR_COHORT_OVERRIDES': _get_str('SCHOOL_YEAR_COHORT_OVERRIDES', current_app.config.get('SCHOOL_YEAR_COHORT_OVERRIDES', '{}')),
            'RENEWAL_WINDOW_MONTHS_BEFORE_END': _get_int('RENEWAL_WINDOW_MONTHS_BEFORE_END', current_app.config.get('RENEWAL_WINDOW_MONTHS_BEFORE_END', 2)),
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
            'SIGNUP_CODE_EXPIRATION_MINUTES': _get_int('SIGNUP_CODE_EXPIRATION_MINUTES', current_app.config.get('SIGNUP_CODE_EXPIRATION_MINUTES', 60)),
            'APP_NAME': _get_str('APP_NAME', current_app.config.get('APP_NAME', '')),
        }

        stages_raw = to_save.get('CHECKOUT_REMINDER_STAGES', '')
        offsets = []
        bad_toks = []
        for tok in str(stages_raw).split(','):  #typed like 7,2,0,-3,-7
            tok = tok.strip()
            if not tok:
                continue
            try:
                offsets.append(int(tok))
            except ValueError:
                bad_toks.append(tok)

        if offsets:
            to_save['CHECKOUT_REMINDER_STAGES'] = ', '.join(
                str(x) for x in sorted(set(offsets), reverse=True)  # no dupes, biggest first
            )
        else:
            cur_stages = current_app.config.get('CHECKOUT_REMINDER_STAGES', '7,2,0,-3,-7')
            if isinstance(cur_stages, (list, tuple, set)):
                cur_stages = ', '.join(str(x) for x in cur_stages)
            to_save['CHECKOUT_REMINDER_STAGES'] = str(cur_stages)


        if bad_toks:
            flash(
                f"Ignored invalid reminder stage values: {', '.join(bad_toks)}",
                'warning',
            )



        cohort_raw = to_save.get('SCHOOL_YEAR_COHORT_OVERRIDES', '{}')
        try:
            parsed = json.loads(cohort_raw or '{}')  # json from the textarea
            if not isinstance(parsed, dict):
                raise ValueError('Cohort overrides must be a JSON object.')
            to_save['SCHOOL_YEAR_COHORT_OVERRIDES'] = parsed
        except Exception:
            flash('Cohort overrides JSON is invalid. Keeping the previous value.', 'warning')
            to_save['SCHOOL_YEAR_COHORT_OVERRIDES'] = current_app.config.get('SCHOOL_YEAR_COHORT_OVERRIDES', {})

        for k, v in to_save.items():
            current_app.config[k] = v  # live now, files get written below

        try:
            file_map = {  # where each setting lives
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

            per_file = {}
            for k, v in to_save.items():
                cfg_file = file_map.get(k)
                if cfg_file:
                    if cfg_file not in per_file:
                        per_file[cfg_file] = {}
                    per_file[cfg_file][k] = v

            errs = []
            misses = []


            for cfg_file, vals in per_file.items():
                cpath = os.path.join(current_app.base_dir, cfg_file)



                if not os.path.exists(cpath):  # dont create it, just report it
                    errs.append(f'{cfg_file}: file does not exist at {cpath}')
                    continue


                try:
                    with open(cpath, 'r', encoding='utf-8') as fp:
                        txt = fp.read()

                    for k, v in vals.items():
                        if isinstance(v, bool):
                            pat = rf'^({k}\s*=\s*)(True|False)'  # rest of the line stays

                            new_tok = str(v)
                        elif isinstance(v, int):
                            pat = rf'^({k}\s*=\s*)([0-9]+)'
                            new_tok = str(v)
                        else:
                            pat = rf'^({k}\s*=\s*)(.*)'
                            new_tok = repr(v)  # repr so strings keep their quotes
                        txt = re.sub(
                            pat,
                            lambda m, t=new_tok: m.group(1) + t,  # lambda bc a plain repl string would eat backslashes
                            txt,
                            flags=re.MULTILINE,
                        )

                    with open(cpath, 'w', encoding='utf-8') as fp:
                        fp.write(txt)


                    with open(cpath, 'r', encoding='utf-8') as fp:
                        readback = fp.read()  # read it back to check it stuck
                    for k, v in vals.items():
                        if isinstance(v, bool):
                            rx = rf'^{k}\s*=\s*{v}\b'
                        elif isinstance(v, int):
                            rx = rf'^{k}\s*=\s*{v}\b'
                        else:
                            rx = rf'^{k}\s*=\s*{re.escape(repr(v))}\s*$'
                        if not re.search(rx, readback, flags=re.MULTILINE):
                            misses.append(f'{cfg_file}: {k} did not persist')

                    current_app.logger.info(
                        f"[Settings] persisted to {cfg_file}: {sorted(vals.keys())}"
                    )
                except Exception as e:
                    errs.append(f'{cfg_file}: {type(e).__name__}: {e}')
                    current_app.logger.error(
                        f"[Settings] failed to persist {cfg_file}: {e}", exc_info=True
                    )
        except Exception as e:
            errs = [f'unexpected error: {type(e).__name__}: {e}']
            misses = []
            current_app.logger.error(
                f"[Settings] outer save failure: {e}", exc_info=True
            )

        failed = bool(errs) or bool(misses)
        safe = _redact_sensitive(to_save)  # no passwords in the audit log
        current_app.audit_logger.log(
            'SETTINGS_SAVED',
            f'Settings updated by {session.get("user", "Unknown")}: {safe}'
        )
        if failed:
            msg = '; '.join(errs + misses)
            flash(
                'Settings could not be saved to disk: ' + msg +
                '. The change is live in this worker but will not survive a restart.',
                'error'
            )
        else:
            flash('Settings saved successfully! Changes applied immediately.', 'success')
        return redirect(url_for('admin.settings'))

    audit = current_app.audit_logger.get_recent_entries(50)
    cur = dict(current_app.config)
    stages = cur.get('CHECKOUT_REMINDER_STAGES', '7,2,0,-3,-7')
    if isinstance(stages, (list, tuple, set)):
        cur['CHECKOUT_REMINDER_STAGES'] = ', '.join(str(x) for x in stages)

    cohort = cur.get('SCHOOL_YEAR_COHORT_OVERRIDES', '{}')
    if isinstance(cohort, dict):
        cur['SCHOOL_YEAR_COHORT_OVERRIDES'] = json.dumps(cohort, indent=2)
    elif cohort is None:
        cur['SCHOOL_YEAR_COHORT_OVERRIDES'] = '{}'

    cur['EMAIL_PASSWORD'] = ''  #dont send secrets back to the page
    cur['ADMIN_PASSWORD_HASH'] = ''

    return render_template('admin_settings.html',
                         current_settings=cur,
                         feature_settings=current_app.feature_settings.load(),
                         audit_entries=audit,
                         current_graduating_year=get_current_graduating_year(current_app.config),
                         config=current_app.config)


@admin_bp.route('/settings/test-email', methods=['POST'])
def test_email():
    from flask import current_app
    if 'user' not in session:
        return jsonify({'success': False, 'error': 'Not authenticated'}), 401

    etype = request.json.get('type', '')
    to = request.json.get('recipient', '').strip()

    if not to:
        return jsonify({'success': False, 'error': 'Recipient email is required'})

    if not current_app.config.get('EMAIL_ENABLED', False):
        return jsonify({'success': False, 'error': 'Email notifications are disabled. Enable email in settings first.'})

    svc = current_app.email_service
    fake_inst = {'brand': 'Yamaha', 'type': 'Trumpet', 'uuid': 'TEST-0001'}  # fake data for the test sends
    fake_req = {
        'student_name': 'Test Student',
        'student_id': 'S12345',
        'grad_year': '2026',
        'checkout_term': 'School Year',
        'instrument_brand': 'Yamaha',
        'instrument_type': 'Trumpet',
        'uuid': 'TEST-0001',
    }

    try:
        if etype == 'admin_notification':
            ok = svc.send_admin_notification([to], fake_req)
        elif etype == 'admin_daily_summary':
            from datetime import datetime as _dt
            ok = svc.send_admin_daily_summary(
                [to],
                [fake_req, {**fake_req, 'student_name': 'Second Student', 'instrument_type': 'Clarinet', 'uuid': 'TEST-0002'}],
                _dt.now(),
            )
        elif etype == 'checkout_approved':
            ok = svc.send_student_notification(to, 'Test Student', fake_inst, 'approved')
        elif etype == 'checkout_denied':
            ok = svc.send_student_notification(to, 'Test Student', fake_inst, 'denied', reason='Instrument not available')
        elif etype == 'return_reminder':
            from datetime import datetime as _dt, timedelta
            ok = svc.send_return_reminder(
                to, 'Test Student', fake_inst,
                _dt.now().date() + timedelta(days=3), days_until_due=3,
            )
        elif etype == 'return_reminder_overdue':
            from datetime import datetime as _dt, timedelta
            ok = svc.send_return_reminder(
                to, 'Test Student', fake_inst,
                _dt.now().date() - timedelta(days=2), days_until_due=-2,  # 2 days late
            )
        elif etype == 'return_confirmation':
            ok = svc.send_return_confirmation(to, 'Test Student', fake_inst)
        elif etype == 'renewal_notification':
            from datetime import timedelta
            due = datetime.now().date() + timedelta(days=180)
            ok = svc.send_renewal_notification(to, 'Test Student', fake_inst, 'school year', due)
        elif etype == 'renewal_rejection':
            ok = svc.send_renewal_rejection(
                to, 'Test Student', 'Yamaha Trumpet',
                'Graduating seniors cannot renew — please return the instrument to the music department.'
            )
        else:
            return jsonify({'success': False, 'error': f'Unknown email type: {etype}'})
    except Exception as e:
        current_app.logger.error(f"Test email error ({etype}): {e}", exc_info=True)
        return jsonify({'success': False, 'error': str(e)})

    if ok:
        return jsonify({'success': True})
    return jsonify({'success': False, 'error': 'Failed to send email. Check SMTP configuration and application logs.'})


@admin_bp.route('/user-management')
def user_management():
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    return redirect(url_for('admin.user_menu'))



@admin_bp.route('/user-menu')
def user_menu():
    return redirect(url_for('admin.users'))


@admin_bp.route('/users')
def users():
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    usr_lst = current_app.user_model.get_all_users()
    codes = current_app.signup_manager.get_active_codes()
    base = request.host_url.rstrip('/') + url_for('auth.signup')  # template adds ?code= on the end

    return render_template('admin_users.html',
                           user=session.get('user', 'Unknown'),
                           all_users=usr_lst,
                           active_codes=codes,
                           signup_url_base=base,
                           config=current_app.config)



@admin_bp.route('/users/delete', methods=['POST'])
def users_delete():
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    email = request.form.get('email', '').strip()
    if not email:
        flash('No email provided.', 'danger')
        return redirect(url_for('admin.users'))
    if email.lower() == current_app.config.get('ADMIN_EMAIL', '').lower():  # dont lock the admin out
        flash('Cannot delete the admin account.', 'danger')
        return redirect(url_for('admin.users'))
    if current_app.user_model.delete_user(email):
        flash(f'User {email} removed.', 'success')
    else:
        flash(f'User {email} not found.', 'warning')
    return redirect(url_for('admin.users'))



@admin_bp.route('/users/add', methods=['POST'])
def users_add():
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    fname = request.form.get('first_name', '').strip()
    lname = request.form.get('last_name', '').strip()
    email = request.form.get('email', '').strip()
    pw = request.form.get('password', '').strip()
    if not all([fname, lname, email, pw]):
        flash('All fields are required to add a user.', 'danger')
        return redirect(url_for('admin.users'))
    if current_app.user_model.exists(email):
        flash(f'{email} is already registered.', 'warning')
        return redirect(url_for('admin.users'))
    current_app.user_model.register(fname, lname, email, pw)
    flash(f'User {fname} {lname} ({email}) added.', 'success')
    return redirect(url_for('admin.users'))


@admin_bp.route('/users/invite', methods=['POST'])
def users_invite():
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    to_addr = request.form.get('invite_email', '').strip()
    code, exp = current_app.signup_manager.create()  # new code each invite
    link = request.host_url.rstrip('/') + url_for('auth.signup') + f'?code={code}'

    if to_addr and current_app.config.get('EMAIL_ENABLED'):
        appname = current_app.config.get('APP_NAME', 'Instrumentify')
        subj = f'You\'ve been invited to {appname}'
        body = (
            f'Hi,\n\nYou have been invited to join {appname}.\n\n'
            f'Click the link below (or copy it into your browser) to create your account:\n\n'
            f'{link}\n\n'
            f'This invite link expires at {exp}.\n\n'
            f'— {appname} Admin'
        )

        try:
            current_app.email_service._send_plain(to_addr, subj, body)  # _send_plain is private but whatever
            flash(f'Invite sent to {to_addr}. Code: {code}', 'success')
        except Exception as e:
            current_app.logger.warning(f'Invite email failed: {e}')
            flash(f'Email failed — share this link manually: {link}', 'warning')
    else:
        flash(f'Invite link generated. Share it: {link}', 'success')
    return redirect(url_for('admin.users'))



_SHELL_UNLOCK_SECONDS = 30 * 60  # 30 min


def _shell_is_unlocked():
    ts = session.get('shell_unlocked_at')
    if not ts:
        return False
    try:
        t0 = datetime.fromisoformat(ts)
        return (datetime.utcnow() - t0).total_seconds() < _SHELL_UNLOCK_SECONDS
    except Exception:
        return False


@admin_bp.route('/shell/lock')
def shell_lock():
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    session.pop('shell_unlocked_at', None)
    return redirect(url_for('admin.shell'))


@admin_bp.route('/shell/unlock', methods=['POST'])
def shell_unlock():
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    pw = request.form.get('shell_password', '')
    pw_hash = current_app.config.get('ADMIN_PASSWORD_HASH', '')
    if pw_hash.startswith('$2') and bcrypt.checkpw(pw.encode('utf-8'), pw_hash.encode('utf-8')):  # checkpw throws if its not a bcrypt hash
        session['shell_unlocked_at'] = datetime.utcnow().isoformat()
        return redirect(url_for('admin.shell'))
    flash('Incorrect admin password.', 'danger')
    return redirect(url_for('admin.shell'))


@admin_bp.route('/shell', methods=['GET', 'POST'])
def shell():
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    if request.method == 'GET':
        return render_template('admin_shell.html',
                               user=session.get('user', 'Unknown'),
                               config=current_app.config,
                               shell_unlocked=_shell_is_unlocked(),
                               unlock_minutes=_SHELL_UNLOCK_SECONDS // 60)
    if not _shell_is_unlocked():
        return jsonify({'stdout': '', 'stderr': 'Shell session expired. Re-authenticate.', 'returncode': 403}), 403
    cmd = request.form.get('cmd', '').strip()  # admin only + pw unlock
    if not cmd:
        return jsonify({'stdout': '', 'stderr': '', 'returncode': 0})
    try:
        res = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, timeout=30  # timeout=10
        )
        return jsonify({
            'stdout': res.stdout,
            'stderr': res.stderr,
            'returncode': res.returncode,
        })
    except subprocess.TimeoutExpired:
        return jsonify({'stdout': '', 'stderr': 'Command timed out (30s limit).', 'returncode': -1})
    except Exception as e:
        return jsonify({'stdout': '', 'stderr': str(e), 'returncode': -1})


@admin_bp.route('/manual-checkout', methods=['GET', 'POST'])
def manual_checkout():
    from flask import current_app
    
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    if request.method == 'POST':
        uid = request.form.get('uuid', '').strip()
        stu_name = request.form.get('student_name', '').strip()
        stu_email = request.form.get('student_email', '').strip()
        stu_id = request.form.get('student_id', '').strip()
        gyear = request.form.get('grad_year', '').strip()
        term = request.form.get('checkout_term', '').strip()
        cond = request.form.get('condition_out', 'Good')
        note = request.form.get('notes', '').strip()

        force = request.form.get('override') == 'true'  #only reassign if they asked to

        terms = ('School Year', 'Summer', 'Both')
        if not uid or not stu_name or term not in terms:
            miss = []
            if not uid: miss.append('UUID/Barcode')
            if not stu_name: miss.append('Student Name')
            if term not in terms: miss.append('Checkout Term')
            flash(f'Required fields missing: {", ".join(miss)}. '
                  f'Note: Email, Student ID, and Grad Year are optional but recommended for record-keeping.', 'danger')
            return redirect(url_for('admin.manual_checkout'))

        inst = current_app.instrument_model.get_by_uuid(uid)
        if not inst:
            flash(f'Instrument with UUID {uid} not found.', 'danger')
            return redirect(url_for('admin.manual_checkout'))

        if inst.get('checked_out') == 'Yes' and not force:
            cur_student = inst.get('student_name', 'Unknown')
            flash(f'Instrument {uid} is already checked out to {cur_student}. '
                  f'Use the "Override" option to reassign this instrument to a new student.', 'warning')
            return redirect(url_for('admin.manual_checkout'))



        co_date = datetime.now()  # manual = out as of right now
        due = compute_due_date_for_term(
            co_date,
            term,
            current_app.config,
            grad_year=gyear
        )


        ok = current_app.instrument_model.update_instrument(
            uid,
            checked_out='Yes',
            student_name=stu_name,
            student_email=stu_email,
            student_id=stu_id,
            grad_year=gyear,
            checkout_term=term,
            checkout_date=co_date.isoformat(),
            due_date=due.isoformat()
        )

        if ok:
            current_app.return_reminder_tracker.clear_for_instrument(uid)  #old holders reminders dont carry over
            current_app.checkout_history.log_checkout(
                uuid=uid,
                student_name=stu_name,
                student_email=stu_email,
                student_id=stu_id,
                grad_year=gyear,
                checkout_term=term,
                condition_out=cond,
                admin_user=session.get('user', 'Unknown'),
                admin_notes=note or f'Manual checkout - {term}'  # admin_notes=note
            )


            flash(f'Successfully checked out {inst.get("brand")} {inst.get("instrument_type")} to {stu_name}.', 'success')
            push_to_sheets_if_enabled('manual checkout')  # sheets backup
            return redirect(url_for('admin.manual_checkout'))
        else:
            flash('Failed to checkout instrument.', 'danger')
            return redirect(url_for('admin.manual_checkout'))

    avail = [i for i in current_app.instrument_model.get_all() if i.get('checked_out') != 'Yes']  # only whats not checked out
    return render_template('admin_manual_checkout.html',
                         instruments=avail,
                         term_due_dates=get_term_due_dates(current_app.config),
                         config=current_app.config)


@admin_bp.route('/export/instruments')
def export_instruments():
    from flask import current_app
    
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    if not current_app.feature_settings.get('export_functionality_enabled', True):
        flash('Export disabled: The export functionality is currently disabled by an administrator. '
              'Contact your system administrator to enable exports in the settings.', 'error')
        return redirect(url_for('instruments.list_instruments'))

    current_app.audit_logger.log('EXPORT', 'Exported instruments list')  # logged even if it fails

    try:
        instrs = current_app.instrument_model.get_all()

        buf = io.StringIO()

        if instrs:
            cols = instrs[0].keys()  # every row has the same keys
            w = csv.DictWriter(buf, fieldnames=cols)
            w.writeheader()
            w.writerows(instrs)

        resp = make_response(buf.getvalue())
        resp.headers['Content-Disposition'] = f'attachment; filename=instruments_export_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'  # timestamp so downloads dont overwrite each other
        resp.headers['Content-Type'] = 'text/csv'


        return resp
    except Exception as e:
        current_app.logger.error(f"Error exporting instruments: {e}")
        flash(f'Export failed: Unable to generate instruments CSV file. '
              f'Error: {str(e)}. Check application logs for details.', 'error')
        return redirect(url_for('instruments.list_instruments'))


@admin_bp.route('/export/users')
def export_users():
    from flask import current_app
    
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    if not current_app.feature_settings.get('export_functionality_enabled', True):
        flash('Export functionality is disabled', 'error')
        return redirect(url_for('admin.dashboard'))

    current_app.audit_logger.log('EXPORT', 'Exported users list')

    try:
        usr_lst = []
        with open(current_app.user_model.csv_file, 'r', encoding='utf-8') as fh:
            rdr = csv.DictReader(fh)
            for row in rdr:
                ud = {k: v for k, v in row.items() if k != 'password'}  # never export the hashes
                usr_lst.append(ud)

        buf = io.StringIO()
        if usr_lst:
            cols = usr_lst[0].keys()
            w = csv.DictWriter(buf, fieldnames=cols)
            w.writeheader()
            w.writerows(usr_lst)

        resp = make_response(buf.getvalue())
        resp.headers['Content-Disposition'] = f'attachment; filename=users_export_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
        resp.headers['Content-Type'] = 'text/csv'


        return resp
    except Exception as e:
        current_app.logger.error(f"Error exporting users: {e}")
        flash(f'User export failed: Unable to generate users CSV file. '
              f'Error: {str(e)}. Ensure the users.csv file exists and is readable.', 'error')
        return redirect(url_for('admin.dashboard'))


@admin_bp.route('/export/checkout-history')
def export_checkout_history():
    from flask import current_app
    
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    if not current_app.feature_settings.get('export_functionality_enabled', True):
        flash('Export disabled: Checkout history export is currently disabled. '
              'Enable export functionality in settings to download history.', 'error')
        return redirect(url_for('admin.dashboard'))

    current_app.audit_logger.log('EXPORT', 'Exported checkout history')

    try:
        hist = current_app.checkout_history.get_all()

        buf = io.StringIO()
        if hist:  #empty file if theres no history yet
            cols = hist[0].keys()
            w = csv.DictWriter(buf, fieldnames=cols)
            w.writeheader()
            w.writerows(hist)

        resp = make_response(buf.getvalue())
        resp.headers['Content-Disposition'] = f'attachment; filename=checkout_history_export_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
        resp.headers['Content-Type'] = 'text/csv'


        return resp
    except Exception as e:
        current_app.logger.error(f"Error exporting checkout history: {e}")
        flash(f'History export failed: Unable to generate checkout history CSV. '
              f'Error: {str(e)}. Check that checkout_history.csv exists and is accessible.', 'error')
        return redirect(url_for('admin.dashboard'))
