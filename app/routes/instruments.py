"""Instrument management routes (CRUD, check-in/out helpers, backups)."""

import os
import uuid
from pathlib import Path

from flask import Blueprint, current_app, request, redirect, url_for, session, flash, render_template, jsonify
from werkzeug.utils import secure_filename

from app.utils.helpers import allowed_file, validate_mime_type, get_dropdown_values
from app.utils.security import escape_csv_value, sanitize_notes, validate_uuid


instruments_bp = Blueprint('instruments', __name__)


@instruments_bp.route('/admin/instruments')
@instruments_bp.route('/instruments')
def list_instruments():
    """List all instruments (admin view and backward compatible path)."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    instruments = current_app.instrument_model.get_all()
    return render_template('instruments.html', instruments=instruments, config=current_app.config)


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
        flash('Instrument not found!', 'error')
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

        if deleted.get('images'):
            for image_file in deleted['images'].split(';'):
                if image_file.strip():
                    file_path = os.path.join(current_app.config['UPLOAD_FOLDER'], image_file.strip())
                    try:
                        if os.path.exists(file_path):
                            os.remove(file_path)
                    except Exception as e:
                        current_app.logger.warning(f"Could not delete image {file_path}: {e}")

        flash('Instrument deleted successfully!', 'success')

        if current_app.config.get('GOOGLE_SHEETS_ENABLED') and current_app.config.get('GOOGLE_SHEETS_BACKUP_MODE') == 'on_edit':
            current_app.google_sheets.push_instruments()
    else:
        flash('Instrument not found!', 'error')

    return redirect(url_for('instruments.list_instruments'))


@instruments_bp.route('/admin/save-notes/<uuid_code>', methods=['POST'])
@instruments_bp.route('/save_notes/<uuid_code>', methods=['POST'])
def save_notes(uuid_code):
    """Save instrument notes via AJAX."""
    if 'user' not in session:
        return {'error': 'Unauthorized'}, 403

    data = request.get_json()
    new_notes = sanitize_notes(data.get('notes', ''), current_app.config.get('SECURITY_NOTES_MAX_LENGTH', 500))
    new_notes = escape_csv_value(new_notes, current_app.config.get('SECURITY_CSV_ESCAPING', True))

    if current_app.instrument_model.update(uuid_code, {'notes': new_notes}):
        if current_app.config.get('GOOGLE_SHEETS_ENABLED') and current_app.config.get('GOOGLE_SHEETS_BACKUP_MODE') == 'on_edit':
            current_app.google_sheets.push_instruments()
        return {'success': True}
    return {'error': 'Instrument not found'}, 404


@instruments_bp.route('/admin/instrument-history/<uuid_code>')
@instruments_bp.route('/instrument_history/<uuid_code>')
def instrument_history(uuid_code):
    """View checkout history for an instrument."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    instrument = current_app.instrument_model.get_by_uuid(uuid_code)
    if not instrument:
        flash('Instrument not found.', 'error')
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
    checked_out_count = sum(1 for i in instruments if i.get('checked_out') == 'Yes')
    graduating_count = sum(1 for i in instruments if i.get('checked_out') == 'Yes' and i.get('grad_year') == '2026')

    return render_template(
        'admin_checkin.html',
        instruments=instruments,
        checked_out_count=checked_out_count,
        graduating_count=graduating_count,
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

    student_email = (instrument.get('student_email') or '').strip()
    student_name = instrument.get('student_name', '')
    instrument_info = {
        'brand': instrument.get('brand', 'N/A'),
        'type': instrument.get('instrument_type', 'N/A'),
        'uuid': instrument.get('uuid', uuid_code),
    }

    student_name = current_app.instrument_model.check_in(uuid_code)
    admin_user = session.get('user', 'Unknown')
    current_app.checkout_history.add_entry(
        instrument_uuid=uuid_code,
        student_name=student_name or 'Unknown',
        student_email='',
        student_id=instrument.get('student_id', ''),
        grad_year=instrument.get('grad_year', ''),
        checkout_term='',
        condition_images='',
        action_type='check_in',
        admin_notes=f"Checked in by {admin_user}"
    )

    if student_email:
        current_app.email_service.send_return_confirmation(student_email, student_name or 'Student', instrument_info)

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

    instruments = current_app.instrument_model.get_all()
    instruments_dict = {i['uuid']: i for i in instruments}

    count = current_app.instrument_model.bulk_check_in(uuids)

    admin_user = session.get('user', 'Unknown')
    for uuid_code in uuids:
        instrument = instruments_dict.get(uuid_code)
        if instrument:
            student_email = (instrument.get('student_email') or '').strip()
            student_name = instrument.get('student_name', '')
            instrument_info = {
                'brand': instrument.get('brand', 'N/A'),
                'type': instrument.get('instrument_type', 'N/A'),
                'uuid': instrument.get('uuid', uuid_code),
            }
            current_app.checkout_history.add_entry(
                instrument_uuid=uuid_code,
                student_name=instrument.get('student_name', 'Unknown'),
                student_email='',
                student_id=instrument.get('student_id', ''),
                grad_year=instrument.get('grad_year', ''),
                checkout_term='',
                condition_images='',
                action_type='check_in',
                admin_notes=f"Bulk check-in by {admin_user}"
            )

            if student_email:
                current_app.email_service.send_return_confirmation(student_email, student_name or 'Student', instrument_info)

    current_app.logger.info(f"Bulk checked in {count} instruments by {admin_user}")
    return jsonify({'success': True, 'count': count})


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
        flash('✗ Failed to backup to Google Sheets. Check logs.', 'error')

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
        flash('✗ Failed to restore from Google Sheets. Check logs.', 'error')

    return redirect(url_for('instruments.list_instruments'))


def _handle_add_instrument():
    """Handle POST for adding instruments."""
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
    notes = sanitize_notes(form.get('notes', ''), current_app.config.get('SECURITY_NOTES_MAX_LENGTH', 500))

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
        flash('Brand, instrument type, serial number, UUID, and condition are required!', 'error')
        return redirect(url_for('instruments.add_instrument'))

    if current_app.config.get('SECURITY_INPUT_VALIDATION'):
        if not validate_uuid(uuid_code, current_app.config.get('SECURITY_UUID_PATTERN', r'^[a-zA-Z0-9-]{1,50}$')):
            flash('UUID must be 1-50 alphanumeric characters (and hyphens).', 'error')
            return redirect(url_for('instruments.add_instrument'))

    if current_app.instrument_model.uuid_exists(uuid_code):
        flash(f'UUID {uuid_code} is already in use!', 'error')
        return redirect(url_for('instruments.add_instrument'))

    if checked_out:
        if not all([student_name, grad_year, student_id]):
            flash('Student name, graduation year, and student ID are required when checking out!', 'error')
            return redirect(url_for('instruments.add_instrument'))
    else:
        if not location:
            flash('Location is required when the instrument is not checked out.', 'error')
            return redirect(url_for('instruments.add_instrument'))

    uploaded_files = request.files.getlist('images')
    if not uploaded_files or not any(f.filename for f in uploaded_files):
        flash('You must upload at least one image!', 'error')
        return redirect(url_for('instruments.add_instrument'))

    allowed_exts = current_app.config.get('ALLOWED_EXTENSIONS', {'png', 'jpg', 'jpeg', 'gif'})
    image_filenames = []
    for file in uploaded_files:
        if file and file.filename:
            if not allowed_file(file.filename, allowed_exts):
                flash(f'Invalid file type: {file.filename}', 'error')
                return redirect(url_for('instruments.add_instrument'))

            if not validate_mime_type(file, current_app.config.get('SECURITY_VALIDATE_FILE_TYPES', True)):
                flash(f'File {file.filename} is not a valid image.', 'error')
                return redirect(url_for('instruments.add_instrument'))

            unique_filename = f"{uuid.uuid4()}_{secure_filename(file.filename)}"
            file_path = os.path.join(current_app.config['UPLOAD_FOLDER'], unique_filename)
            try:
                file.save(file_path)
                image_filenames.append(unique_filename)
            except Exception as e:
                flash(f'Failed to save image: {e}', 'error')
                return redirect(url_for('instruments.add_instrument'))

    if not image_filenames:
        flash('No valid images were uploaded.', 'error')
        return redirect(url_for('instruments.add_instrument'))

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
    })

    flash('Instrument added successfully!', 'success')

    if current_app.config.get('GOOGLE_SHEETS_ENABLED') and current_app.config.get('GOOGLE_SHEETS_BACKUP_MODE') == 'on_edit':
        current_app.google_sheets.push_instruments()

    return redirect(url_for('instruments.add_instrument'))


def _handle_edit_instrument(uuid_code):
    """Handle POST for editing an instrument."""
    csv_escape = current_app.config.get('SECURITY_CSV_ESCAPING', True)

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
        'notes': escape_csv_value(sanitize_notes(request.form.get('notes', ''), 500), csv_escape),
    }

    current_app.instrument_model.update(uuid_code, updates)
    flash('Instrument updated successfully!', 'success')

    if current_app.config.get('GOOGLE_SHEETS_ENABLED') and current_app.config.get('GOOGLE_SHEETS_BACKUP_MODE') == 'on_edit':
        current_app.google_sheets.push_instruments()

    return redirect(url_for('instruments.list_instruments'))
