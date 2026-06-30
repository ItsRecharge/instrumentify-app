"""Instrument management routes (CRUD, check-in/out helpers, backups)."""

import os
import uuid
from pathlib import Path
from datetime import datetime

from flask import Blueprint, current_app, request, redirect, url_for, session, flash, render_template, jsonify
from werkzeug.utils import secure_filename

from app.utils.helpers import allowed_file, validate_mime_type, get_dropdown_values, clear_dropdown_cache, compute_due_date_for_term, get_current_graduating_year, push_to_sheets_if_enabled
from app.utils.security import escape_csv_value, sanitize_notes, validate_uuid


instruments_bp = Blueprint('instruments', __name__)


@instruments_bp.route('/admin/instruments')
@instruments_bp.route('/instruments')
def list_instruments():
    """List all instruments with filtering support."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    # Get all instruments
    instruments = current_app.instrument_model.get_all()
    
    # Get dropdown values for filters
    brands, types, conditions = get_dropdown_values(
        current_app.instrument_model.csv_file,
        current_app.config.get('SECURITY_DEDUPLICATE_DROPDOWNS', True)
    )
    
    # Apply filters from query parameters
    brand_filter = request.args.get('brand', '').strip()
    type_filter = request.args.get('instrument_type', '').strip()
    condition_filter = request.args.get('condition', '').strip()
    status_filter = request.args.get('checked_out', '').strip()
    uuid_filter = request.args.get('uuid', '').strip()
    school_level_filter = request.args.get('school_level', '').strip()
    
    # Filter instruments based on query parameters
    if brand_filter:
        instruments = [i for i in instruments if i.get('brand', '').lower() == brand_filter.lower()]
    
    if type_filter:
        instruments = [i for i in instruments if i.get('instrument_type', '').lower() == type_filter.lower()]
    
    if condition_filter:
        instruments = [i for i in instruments if i.get('condition', '').lower() == condition_filter.lower()]
    
    if status_filter:
        instruments = [i for i in instruments if i.get('checked_out', '') == status_filter]
    
    if uuid_filter:
        instruments = [i for i in instruments if uuid_filter.lower() in i.get('uuid', '').lower()]

    if school_level_filter:
        instruments = [
            i for i in instruments
            if current_app.instrument_model.school_level_or_default(i) == school_level_filter
        ]

    return render_template(
        'instruments.html',
        instruments=instruments,
        brands=brands,
        types=types,
        conditions=conditions,
        config=current_app.config
    )


@instruments_bp.route('/admin/add-instrument', methods=['GET', 'POST'])
@instruments_bp.route('/add_instrument', methods=['GET', 'POST'])
def add_instrument():
    """Add a new instrument."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    if request.method == 'POST':
        return _handle_add_instrument()

    brands, types, conditions = get_dropdown_values(
        current_app.instrument_model.csv_file,
        current_app.config.get('SECURITY_DEDUPLICATE_DROPDOWNS', True)
    )
    return render_template(
        'add_instrument.html',
        brands=brands,
        types=types,
        conditions=conditions,
        config=current_app.config,
    )


@instruments_bp.route('/admin/edit-instrument/<uuid_code>', methods=['GET', 'POST'])
@instruments_bp.route('/edit_instrument/<uuid_code>', methods=['GET', 'POST'])
def edit_instrument(uuid_code):
    """Edit an instrument."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    instrument = current_app.instrument_model.get_by_uuid(uuid_code.strip())
    if not instrument:
        flash(f'Instrument not found: No instrument with UUID "{uuid_code}" exists in the database. '
              f'Please check the UUID and try again.', 'error')
        return redirect(url_for('instruments.list_instruments'))

    if request.method == 'POST':
        return _handle_edit_instrument(uuid_code)

    return render_template('edit_instrument.html', instrument=instrument, config=current_app.config)


@instruments_bp.route('/admin/delete-instrument/<uuid_code>', methods=['POST'])
@instruments_bp.route('/delete_instrument/<uuid_code>', methods=['POST'])
def delete_instrument(uuid_code):
    """Delete an instrument and its images."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    deleted = current_app.instrument_model.delete(uuid_code)

    if deleted:
        current_app.audit_logger.log(
            'DELETE_INSTRUMENT',
            f"Deleted: {deleted.get('brand')} {deleted.get('instrument_type')} (UUID: {uuid_code})"
        )

        failed_cleanups = []
        if deleted.get('images'):
            for image_file in deleted['images'].split(';'):
                raw_filename = image_file.strip()
                if raw_filename:
                    # Security: reject path-like values rather than normalizing them.
                    clean_filename = os.path.basename(raw_filename)
                    if (
                        clean_filename != raw_filename
                        or '..' in raw_filename
                        or raw_filename.startswith('/')
                        or raw_filename.startswith('\\')
                    ):
                        current_app.logger.warning(f"Skipping suspicious filename: {image_file}")
                        continue

                    file_path = os.path.join(current_app.config['UPLOAD_FOLDER'], clean_filename)
                    try:
                        if os.path.exists(file_path):
                            os.remove(file_path)
                    except Exception as e:
                        current_app.logger.warning(f"Could not delete image {file_path}: {e}")
                        failed_cleanups.append(clean_filename)

        flash('Instrument deleted successfully!', 'success')
        if failed_cleanups:
            flash(
                f'{len(failed_cleanups)} image file(s) could not be removed from disk. '
                'The instrument record has been deleted, but these files may remain in the uploads folder. '
                'You may need to remove them manually or check folder permissions.',
                'warning'
            )

        push_to_sheets_if_enabled('deletion')
    else:
        flash(f'Instrument deletion failed: No instrument with UUID "{uuid_code}" was found. '
              f'It may have already been deleted.', 'error')

    return redirect(url_for('instruments.list_instruments'))


@instruments_bp.route('/admin/save-notes/<uuid_code>', methods=['POST'])
@instruments_bp.route('/save_notes/<uuid_code>', methods=['POST'])
def save_notes(uuid_code):
    """Save instrument notes via AJAX."""
    if 'user' not in session:
        return {'error': 'Unauthorized'}, 403

    data = request.get_json()
    new_notes = sanitize_notes(data.get('notes', ''), current_app.config.get('SECURITY_NOTES_MAX_LENGTH', 1000))
    new_notes = escape_csv_value(new_notes, current_app.config.get('SECURITY_CSV_ESCAPING', True))

    if current_app.instrument_model.update(uuid_code, {'notes': new_notes}):
        # Notes save is AJAX, so we can't flash; report sheets-backup failure
        # in the JSON payload so the frontend can decide whether to surface it.
        sheets_ok = True
        if current_app.config.get('GOOGLE_SHEETS_ENABLED') and current_app.config.get('GOOGLE_SHEETS_BACKUP_MODE') == 'on_edit':
            sheets_ok = current_app.google_sheets.push_instruments()
        return {'success': True, 'sheets_backup_ok': sheets_ok}
    return {'error': f'Failed to save notes: Instrument with UUID "{uuid_code}" not found'}, 404


@instruments_bp.route('/admin/instrument-history/<uuid_code>')
@instruments_bp.route('/instrument_history/<uuid_code>')
def instrument_history(uuid_code):
    """View checkout history for an instrument."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    instrument = current_app.instrument_model.get_by_uuid(uuid_code)
    if not instrument:
        flash(f'Instrument history unavailable: No instrument with UUID "{uuid_code}" exists. '
              f'Please verify the UUID is correct.', 'error')
        return redirect(url_for('instruments.list_instruments'))

    history = current_app.checkout_history.get_by_instrument(uuid_code)
    history = list(reversed(history))

    # Precompute Drive file IDs for legacy condition image links
    if current_app.storage_manager:
        for entry in history:
            entry['condition_image_ids'] = current_app.storage_manager.extract_file_ids(entry.get('condition_images', ''))

    return render_template('instrument_history.html', instrument=instrument, history=history, config=current_app.config)


@instruments_bp.route('/admin/check-in')
def admin_checkin():
    """Check-in page."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    instruments = current_app.instrument_model.get_all()
    checked_out = [i for i in instruments if i.get('checked_out') == 'Yes']
    checked_out_count = len(checked_out)

    focus_grad_year = str(get_current_graduating_year(current_app.config))
    grad_year_options = sorted({
        str(i.get('grad_year', '')).strip()
        for i in checked_out
        if str(i.get('grad_year', '')).strip()
    })
    if focus_grad_year and focus_grad_year not in grad_year_options:
        grad_year_options.insert(0, focus_grad_year)

    graduating_count = sum(
        1 for i in checked_out
        if str(i.get('grad_year', '')).strip() == focus_grad_year
    )

    return render_template(
        'admin_checkin.html',
        instruments=instruments,
        checked_out_count=checked_out_count,
        graduating_count=graduating_count,
        focus_grad_year=focus_grad_year,
        grad_year_options=grad_year_options,
        user=session.get('user', 'Unknown'),
        config=current_app.config,
    )


@instruments_bp.route('/admin/check-in-instrument', methods=['POST'])
def check_in_instrument():
    """Check in a single instrument via AJAX."""
    if 'user' not in session:
        return jsonify({'success': False, 'error': 'Unauthorized'}), 401

    data = request.get_json()
    uuid_code = data.get('uuid')
    if not uuid_code:
        return jsonify({'success': False, 'error': 'UUID required'})

    instrument = current_app.instrument_model.get_by_uuid(uuid_code)
    if not instrument:
        return jsonify({'success': False, 'error': 'Instrument not found'})

    # IMPORTANT: Save student info BEFORE check_in() clears it
    student_email = (instrument.get('student_email') or '').strip()
    student_name = instrument.get('student_name', '') or 'Unknown'
    student_id = instrument.get('student_id', '')
    grad_year = instrument.get('grad_year', '')
    instrument_info = {
        'brand': instrument.get('brand', 'N/A'),
        'type': instrument.get('instrument_type', 'N/A'),
        'uuid': instrument.get('uuid', uuid_code),
    }

    # Now perform check-in (this clears student fields)
    current_app.instrument_model.check_in(uuid_code)
    current_app.return_reminder_tracker.clear_for_instrument(uuid_code)
    
    admin_user = session.get('user', 'Unknown')
    current_app.checkout_history.add_entry(
        instrument_uuid=uuid_code,
        student_name=student_name,
        student_email=student_email,
        student_id=student_id,
        grad_year=grad_year,
        checkout_term='',
        condition_images='',
        action_type='check_in',
        admin_notes=f"Checked in by {admin_user}"
    )

    if student_email:
        current_app.email_service.send_return_confirmation(student_email, student_name, instrument_info)

    current_app.logger.info(f"Instrument {uuid_code} checked in by {admin_user}")
    return jsonify({'success': True})


@instruments_bp.route('/admin/bulk-check-in', methods=['POST'])
def bulk_check_in():
    """Bulk check in instruments via AJAX."""
    if 'user' not in session:
        return jsonify({'success': False, 'error': 'Unauthorized'}), 401

    data = request.get_json()
    uuids = data.get('uuids', [])
    if not uuids:
        return jsonify({'success': False, 'error': 'No UUIDs provided'})

    # IMPORTANT: Save all instrument data BEFORE bulk_check_in clears it
    instruments = current_app.instrument_model.get_all()
    instruments_dict = {i['uuid']: dict(i) for i in instruments}  # Make copies of the data
    
    # Now perform bulk check-in (this clears student fields)
    count = current_app.instrument_model.bulk_check_in(uuids)
    for uuid_code in uuids:
        current_app.return_reminder_tracker.clear_for_instrument(uuid_code)

    admin_user = session.get('user', 'Unknown')
    for uuid_code in uuids:
        instrument = instruments_dict.get(uuid_code)
        if instrument and instrument.get('checked_out') == 'Yes':  # Only log if it was actually checked out
            student_email = (instrument.get('student_email') or '').strip()
            student_name = instrument.get('student_name', '') or 'Unknown'
            instrument_info = {
                'brand': instrument.get('brand', 'N/A'),
                'type': instrument.get('instrument_type', 'N/A'),
                'uuid': instrument.get('uuid', uuid_code),
            }
            current_app.checkout_history.add_entry(
                instrument_uuid=uuid_code,
                student_name=student_name,
                student_email=student_email,
                student_id=instrument.get('student_id', ''),
                grad_year=instrument.get('grad_year', ''),
                checkout_term='',
                condition_images='',
                action_type='check_in',
                admin_notes=f"Bulk check-in by {admin_user}"
            )

            if student_email:
                current_app.email_service.send_return_confirmation(student_email, student_name, instrument_info)

    current_app.logger.info(f"Bulk checked in {count} instruments by {admin_user}")
    return jsonify({'success': True, 'count': count})


@instruments_bp.route('/admin/compute-renewal-date', methods=['GET'])
def compute_renewal_date():
    """Return the computed due date for a given instrument + term (no side effects)."""
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    uuid_code = request.args.get('uuid', '').strip()
    term = request.args.get('term', '').strip()
    instrument = current_app.instrument_model.get_by_uuid(uuid_code)
    if not instrument or instrument.get('checked_out') != 'Yes':
        return jsonify({'error': 'Instrument not checked out'})
    new_due = compute_due_date_for_term(
        datetime.now(), term, current_app.config,
        grad_year=instrument.get('grad_year')
    )
    return jsonify({'due_date': new_due.isoformat() if new_due else None})


@instruments_bp.route('/backup_instruments', methods=['POST'])
def backup_instruments():
    """Manual backup to Google Sheets."""
    if 'user' not in session:
        return {'error': 'Unauthorized'}, 403

    if not current_app.config.get('GOOGLE_SHEETS_ENABLED'):
        flash('Google Sheets backup is not enabled.', 'warning')
        return redirect(url_for('instruments.list_instruments'))

    if current_app.google_sheets.push_instruments():
        flash('✓ Instruments backed up to Google Sheets!', 'success')
    else:
        detail = current_app.google_sheets.describe_last_error() or 'See logs/errors.log for details.'
        flash(f'✗ Failed to backup to Google Sheets. {detail}', 'error')

    return redirect(url_for('instruments.list_instruments'))


@instruments_bp.route('/admin/instruments/set-school-level', methods=['POST'])
def set_all_high_school():
    """Backfill every instrument's school_level to High School."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    count = current_app.instrument_model.set_all_school_level('High School')
    current_app.audit_logger.log(
        'SET_ALL_SCHOOL_LEVEL',
        f"Set school_level='High School' on {count} instrument(s)"
    )
    flash(f'Set {count} instrument(s) to High School.', 'success')
    push_to_sheets_if_enabled('edit')
    return redirect(url_for('instruments.list_instruments'))


@instruments_bp.route('/restore_instruments', methods=['POST'])
def restore_instruments():
    """Restore instruments from Google Sheets backup."""
    if 'user' not in session:
        return {'error': 'Unauthorized'}, 403

    if not current_app.config.get('GOOGLE_SHEETS_ENABLED'):
        flash('Google Sheets backup is not enabled.', 'warning')
        return redirect(url_for('instruments.list_instruments'))

    if current_app.google_sheets.pull_instruments():
        flash('✓ Instruments restored from Google Sheets!', 'success')
    else:
        detail = current_app.google_sheets.describe_last_error() or 'See logs/errors.log for details.'
        flash(f'✗ Failed to restore from Google Sheets. {detail}', 'error')

    return redirect(url_for('instruments.list_instruments'))


@instruments_bp.route('/admin/renew-instrument', methods=['POST'])
def renew_instrument():
    """Renew a checked-out instrument's checkout term via AJAX (admin-initiated)."""
    if 'user' not in session:
        return jsonify({'success': False, 'error': 'Unauthorized'}), 401

    data = request.get_json()
    if not data:
        return jsonify({'success': False, 'error': 'No JSON body provided'})

    uuid_code = (data.get('uuid') or '').strip()
    new_term = (data.get('checkout_term') or '').strip()

    if not uuid_code or not new_term:
        missing = []
        if not uuid_code:
            missing.append('uuid')
        if not new_term:
            missing.append('checkout_term')
        return jsonify({'success': False, 'error': f"Missing required fields: {', '.join(missing)}"})

    instrument = current_app.instrument_model.get_by_uuid(uuid_code)
    if not instrument:
        return jsonify({'success': False, 'error': f'Instrument not found: {uuid_code}'})

    if instrument.get('checked_out') != 'Yes':
        return jsonify({'success': False, 'error': 'Instrument is not currently checked out'})

    # Senior restriction: block graduating seniors and already-graduated students
    grad_year_str = str(instrument.get('grad_year', '')).strip()
    focus_grad_year_str = str(get_current_graduating_year(current_app.config))
    try:
        grad_year = int(grad_year_str) if grad_year_str else None
        focus_grad_year = int(focus_grad_year_str) if focus_grad_year_str else None
    except (ValueError, TypeError):
        grad_year = focus_grad_year = None
    if grad_year is not None and focus_grad_year is not None and grad_year <= focus_grad_year:
        return jsonify({
            'success': False,
            'error': f'Renewal blocked: student is a graduating senior (grad year {grad_year_str}). '
                     'Please check in the instrument instead.'
        })

    admin_user = session.get('user', 'Unknown')
    success, result = _perform_renewal(instrument, new_term, admin_user)

    if success:
        return jsonify({'success': True, 'new_due_date': result})
    return jsonify({'success': False, 'error': result})


def _perform_renewal(instrument, new_term, admin_user, condition_images=''):
    """Core renewal logic — update due date, log history, send email notification.

    Args:
        instrument: Full instrument dict (already fetched from model).
        new_term: New checkout term string.
        admin_user: Name of the user performing the renewal (for audit log).
        condition_images: Optional raw Drive URL string (empty for admin-manual renewals).

    Returns:
        (True, new_due_date_iso_str) on success, or (False, error_message) on failure.
    """
    try:
        new_due = compute_due_date_for_term(
            datetime.now(),
            new_term,
            current_app.config,
            grad_year=instrument.get('grad_year'),
        )

        if new_due is None:
            return False, 'Could not compute new due date for term.'

        failed_image_ids = []
        if current_app.storage_manager and condition_images:
            result = current_app.storage_manager.process_checkout_images(
                condition_images, instrument['uuid'], datetime.now()
            )
            local_image_paths = ','.join(result.get('local_paths', []))
            cloud_file_ids = ','.join(result.get('cloud_file_ids', []))
            storage_location = result.get('storage_location', 'none')
            failed_image_ids = result.get('failed_file_ids', [])
        else:
            local_image_paths = cloud_file_ids = ''
            storage_location = 'none'

        current_app.instrument_model.update(
            instrument['uuid'],
            {'due_date': new_due.isoformat(), 'checkout_term': new_term},
        )

        renewal_notes = f"Renewed by {admin_user} — new term: {new_term}, new due: {new_due}"
        if failed_image_ids:
            renewal_notes += f" | WARNING: {len(failed_image_ids)} image(s) failed to save: {','.join(failed_image_ids)}"

        current_app.checkout_history.add_entry(
            instrument_uuid=instrument['uuid'],
            student_name=instrument.get('student_name', ''),
            student_email=instrument.get('student_email', ''),
            student_id=instrument.get('student_id', ''),
            grad_year=instrument.get('grad_year', ''),
            checkout_term=new_term,
            condition_images=condition_images,
            action_type='renewal',
            admin_notes=renewal_notes,
            local_image_paths=local_image_paths,
            cloud_file_ids=cloud_file_ids,
            storage_location=storage_location,
        )

        student_email = (instrument.get('student_email') or '').strip()
        if student_email:
            instrument_info = {
                'brand': instrument.get('brand', 'N/A'),
                'type': instrument.get('instrument_type', 'N/A'),
                'uuid': instrument.get('uuid', ''),
            }
            current_app.email_service.send_renewal_notification(
                student_email,
                instrument.get('student_name', 'Student'),
                instrument_info,
                new_term,
                new_due,
            )

        return True, new_due.isoformat()

    except Exception as e:
        current_app.logger.error(f"_perform_renewal error for {instrument.get('uuid')}: {e}", exc_info=True)
        return False, str(e)


def _handle_add_instrument():
    """Handle POST for adding instruments."""
    def _render_with_error(error_msg, error_field=None):
        brands, types, conditions = get_dropdown_values(
            current_app.instrument_model.csv_file,
            current_app.config.get('SECURITY_DEDUPLICATE_DROPDOWNS', True)
        )
        return render_template(
            'add_instrument.html',
            brands=brands, types=types, conditions=conditions,
            config=current_app.config,
            form_data=request.form,
            error_msg=error_msg,
            error_field=error_field,
        ), 400

    form = request.form
    brand = form.get('brand', '').strip()
    if brand == 'Add new...':
        brand = form.get('new_brand', '').strip()

    instrument_type = form.get('instrument_type', '').strip()
    if instrument_type == 'Add new...':
        instrument_type = form.get('new_instrument_type', '').strip()

    serial_number = form.get('serial_number', '').strip()
    uuid_code = form.get('uuid', '').strip()

    condition = form.get('condition', '').strip()
    if condition == 'Add new...':
        condition = form.get('new_condition', '').strip()

    checked_out = 'checked_out' in form
    location = form.get('location', '').strip() if not checked_out else ''
    student_name = form.get('student_name', '').strip() if checked_out else ''
    grad_year = form.get('grad_year', '').strip() if checked_out else ''
    student_id = form.get('student_id', '').strip() if checked_out else ''
    
    # Get notes and check if truncation occurred
    raw_notes = form.get('notes', '')
    max_notes_len = current_app.config.get('SECURITY_NOTES_MAX_LENGTH', 1000)
    notes = sanitize_notes(raw_notes, max_notes_len)
    
    if len(raw_notes) > max_notes_len:
        flash(f'Note: Your notes were truncated from {len(raw_notes)} to {max_notes_len} characters (maximum allowed). '
              f'Please shorten your notes to avoid data loss.', 'warning')

    # Validate field lengths before processing
    field_limits = {
        'brand': 100,
        'instrument_type': 100,
        'serial_number': 100,
        'condition': 50,
        'location': 200,
        'student_name': 100,
        'student_id': 50,
        'grad_year': 10,
    }
    
    fields_to_check = {
        'brand': brand,
        'instrument_type': instrument_type,
        'serial_number': serial_number,
        'condition': condition,
    }
    
    if not checked_out and location:
        fields_to_check['location'] = location
    
    if checked_out:
        if student_name:
            fields_to_check['student_name'] = student_name
        if student_id:
            fields_to_check['student_id'] = student_id
        if grad_year:
            fields_to_check['grad_year'] = grad_year
    
    for field_name, field_value in fields_to_check.items():
        max_len = field_limits.get(field_name, 100)
        if len(field_value) > max_len:
            display_name = field_name.replace("_", " ").title()
            return _render_with_error(
                f'{display_name} exceeds maximum length: '
                f'{len(field_value)} characters entered, but maximum allowed is {max_len}. '
                f'Please shorten your input by {len(field_value) - max_len} character(s).',
                error_field=field_name,
            )

    csv_escape = current_app.config.get('SECURITY_CSV_ESCAPING', True)
    brand = escape_csv_value(brand, csv_escape)
    instrument_type = escape_csv_value(instrument_type, csv_escape)
    serial_number = escape_csv_value(serial_number, csv_escape)
    condition = escape_csv_value(condition, csv_escape)
    location = escape_csv_value(location, csv_escape)
    student_name = escape_csv_value(student_name, csv_escape)
    grad_year = escape_csv_value(grad_year, csv_escape)
    student_id = escape_csv_value(student_id, csv_escape)
    notes = escape_csv_value(notes, csv_escape)

    if not all([brand, instrument_type, serial_number, uuid_code, condition]):
        missing = []
        if not brand: missing.append('Brand')
        if not instrument_type: missing.append('Instrument Type')
        if not serial_number: missing.append('Serial Number')
        if not uuid_code: missing.append('UUID')
        if not condition: missing.append('Condition')
        missing_str = ', '.join(missing)
        first_missing = missing[0].lower().replace(' ', '_') if missing else None
        return _render_with_error(
            f'Required fields missing: {missing_str}. '
            f'Please fill in all required fields before submitting.',
            error_field=first_missing,
        )

    if current_app.config.get('SECURITY_INPUT_VALIDATION'):
        uuid_pattern = current_app.config.get('SECURITY_UUID_PATTERN', r'^[a-zA-Z0-9\-_./:# +&]{1,100}$')
        if not validate_uuid(uuid_code, uuid_pattern):
            import re
            match = re.search(r'\{1,(\d+)\}', uuid_pattern)
            max_len = match.group(1) if match else '100'
            return _render_with_error(
                f'UUID validation failed: "{uuid_code}" is invalid. '
                f'UUIDs must be 1-{max_len} characters and can contain: letters (A-Z, a-z), numbers (0-9), '
                f'hyphens (-), underscores (_), dots (.), slashes (/), colons (:), hash (#), plus (+), '
                f'ampersand (&), and spaces. Your UUID has {len(uuid_code)} characters.',
                error_field='uuid',
            )

    if current_app.instrument_model.uuid_exists(uuid_code):
        existing = current_app.instrument_model.get_by_uuid(uuid_code)
        existing_desc = f"{existing.get('brand', 'Unknown')} {existing.get('instrument_type', 'Unknown')}" if existing else 'another instrument'
        return _render_with_error(
            f'UUID already exists: "{uuid_code}" is already assigned to {existing_desc}. '
            f'Each instrument must have a unique UUID. Please use a different UUID or barcode.',
            error_field='uuid',
        )

    # More flexible validation - only student_name required for checkout
    if checked_out:
        if not student_name:
            return _render_with_error(
                'Student name is required when checking out.',
                error_field='student_name',
            )
    # Location is optional - instruments can be in-transit or temporarily unlisted

    uploaded_files = request.files.getlist('images')
    allowed_exts = current_app.config.get('ALLOWED_EXTENSIONS', {'png', 'jpg', 'jpeg', 'gif'})
    image_filenames = []
    
    # Images are now optional to support bulk entry and edge cases
    has_files = uploaded_files and any(f.filename for f in uploaded_files)
    
    # Images are now optional to support bulk entry and edge cases
    has_files = uploaded_files and any(f.filename for f in uploaded_files)
    
    if has_files:
        for file in uploaded_files:
            if file and file.filename:
                if not allowed_file(file.filename, allowed_exts):
                    allowed_types = ', '.join(sorted(allowed_exts)).upper()
                    file_ext = file.filename.rsplit('.', 1)[-1].upper() if '.' in file.filename else 'none'
                    flash(f'File type not allowed: "{file.filename}" has extension .{file_ext}. '
                          f'Allowed image types: {allowed_types}. '
                          f'Please convert your file to one of these formats.', 'error')
                    return redirect(url_for('instruments.add_instrument'))

                if not validate_mime_type(file, current_app.config.get('SECURITY_VALIDATE_FILE_TYPES', True)):
                    flash(f'File validation failed: "{file.filename}" is not a valid image file. '
                          f'The file content does not match an image format. Please upload a valid image.', 'error')
                    return redirect(url_for('instruments.add_instrument'))

                unique_filename = f"{uuid.uuid4()}_{secure_filename(file.filename)}"
                file_path = os.path.join(current_app.config['UPLOAD_FOLDER'], unique_filename)
                try:
                    file.save(file_path)
                    
                    # Check file size after saving
                    file_size_mb = os.path.getsize(file_path) / (1024 * 1024)
                    max_size = current_app.config.get('SECURITY_MAX_UPLOAD_SIZE_MB', 15)
                    if file_size_mb > max_size:
                        os.remove(file_path)  # Delete oversized file
                        flash(f'File too large: "{file.filename}" is {file_size_mb:.1f}MB. '
                              f'Maximum allowed size: {max_size}MB. Please compress or resize your image.', 'error')
                        return redirect(url_for('instruments.add_instrument'))
                    
                    image_filenames.append(unique_filename)
                except Exception as e:
                    flash(f'Failed to save image "{file.filename}": {str(e)}', 'error')
                    return redirect(url_for('instruments.add_instrument'))

    school_level = 'Middle School' if 'middle_school' in form else 'High School'

    current_app.instrument_model.add({
        'brand': brand,
        'instrument_type': instrument_type,
        'serial_number': serial_number,
        'uuid': uuid_code,
        'condition': condition,
        'checked_out': 'Yes' if checked_out else 'No',
        'location': location,
        'student_name': student_name,
        'grad_year': grad_year,
        'student_id': student_id,
        'notes': notes,
        'images': ';'.join(image_filenames),
        'school_level': school_level,
    })

    # Clear dropdown cache since we added new values
    clear_dropdown_cache()

    flash('Instrument added successfully!', 'success')

    push_to_sheets_if_enabled('add')

    return redirect(url_for('instruments.add_instrument'))


def _handle_edit_instrument(uuid_code):
    """Handle POST for editing an instrument."""
    csv_escape = current_app.config.get('SECURITY_CSV_ESCAPING', True)

    submitted_uuid = (request.form.get('uuid') or '').strip()
    target_uuid = uuid_code

    if submitted_uuid and submitted_uuid != uuid_code:
        ok, reason = current_app.instrument_model.change_uuid(uuid_code, submitted_uuid)
        if not ok:
            instrument = current_app.instrument_model.get_by_uuid(uuid_code)
            return render_template(
                'edit_instrument.html',
                instrument=instrument,
                form_data=request.form,
                uuid_error=reason,
                config=current_app.config,
            ), 400
        # Cascade to UUID-keyed dependent CSVs.
        try:
            current_app.checkout_history.rename_uuid(uuid_code, submitted_uuid)
        except Exception as e:
            current_app.logger.warning(f"checkout_history rename_uuid failed: {e}")
        try:
            current_app.return_reminder_tracker.rename_uuid(uuid_code, submitted_uuid)
        except Exception as e:
            current_app.logger.warning(f"return_reminder rename_uuid failed: {e}")
        current_app.audit_logger.log(
            'RENAME_UUID',
            f"Renamed instrument UUID {uuid_code} -> {submitted_uuid}"
        )
        target_uuid = submitted_uuid

    updates = {
        'brand': escape_csv_value(request.form.get('brand', '').strip(), csv_escape),
        'instrument_type': escape_csv_value(request.form.get('instrument_type', '').strip(), csv_escape),
        'serial_number': escape_csv_value(request.form.get('serial_number', '').strip(), csv_escape),
        'condition': escape_csv_value(request.form.get('condition', '').strip(), csv_escape),
        'checked_out': 'Yes' if 'checked_out' in request.form else 'No',
        'location': escape_csv_value(request.form.get('location', '').strip(), csv_escape),
        'student_name': escape_csv_value(request.form.get('student_name', '').strip(), csv_escape),
        'grad_year': escape_csv_value(request.form.get('grad_year', '').strip(), csv_escape),
        'student_id': escape_csv_value(request.form.get('student_id', '').strip(), csv_escape),
        'notes': escape_csv_value(sanitize_notes(request.form.get('notes', ''), 1000), csv_escape),
        'school_level': 'Middle School' if 'middle_school' in request.form else 'High School',
    }

    current_app.instrument_model.update(target_uuid, updates)

    # Clear dropdown cache since values may have changed
    clear_dropdown_cache()

    flash('Instrument updated successfully!', 'success')

    push_to_sheets_if_enabled('edit')

    return redirect(url_for('instruments.list_instruments'))
