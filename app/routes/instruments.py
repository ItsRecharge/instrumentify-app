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
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    instrs = current_app.instrument_model.get_all()

    brands, types, conditions = get_dropdown_values(
        current_app.instrument_model.csv_file,
        current_app.config.get('SECURITY_DEDUPLICATE_DROPDOWNS', True)
    )

    f_brand = request.args.get('brand', '').strip()
    f_type = request.args.get('instrument_type', '').strip()
    f_cond = request.args.get('condition', '').strip()
    f_status = request.args.get('checked_out', '').strip()
    f_uuid = request.args.get('uuid', '').strip()
    f_level = request.args.get('school_level', '').strip()

    if f_brand:
        instrs = [i for i in instrs if i.get('brand', '').lower() == f_brand.lower()]

    if f_type:
        instrs = [i for i in instrs if i.get('instrument_type', '').lower() == f_type.lower()]

    if f_cond:
        instrs = [i for i in instrs if i.get('condition', '').lower() == f_cond.lower()]

    if f_status:
        instrs = [i for i in instrs if i.get('checked_out', '') == f_status]

    if f_uuid:
        instrs = [i for i in instrs if f_uuid.lower() in i.get('uuid', '').lower()]  # partial match for uuid, exact for the rest

    if f_level:
        instrs = [
            i for i in instrs
            if current_app.instrument_model.school_level_or_default(i) == f_level  # blank counts as high school
        ]

    return render_template(
        'instruments.html',
        instruments=instrs,
        brands=brands,
        types=types,
        conditions=conditions,
        config=current_app.config
    )


@instruments_bp.route('/admin/add-instrument', methods=['GET', 'POST'])
@instruments_bp.route('/add_instrument', methods=['GET', 'POST'])
def add_instrument():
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
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    inst = current_app.instrument_model.get_by_uuid(uuid_code.strip())
    if not inst:
        flash(f'Instrument not found: No instrument with UUID "{uuid_code}" exists in the database. '
              f'Please check the UUID and try again.', 'error')
        return redirect(url_for('instruments.list_instruments'))



    if request.method == 'POST':
        return _handle_edit_instrument(uuid_code)



    return render_template('edit_instrument.html', instrument=inst, config=current_app.config)


@instruments_bp.route('/admin/delete-instrument/<uuid_code>', methods=['POST'])
@instruments_bp.route('/delete_instrument/<uuid_code>', methods=['POST'])
def delete_instrument(uuid_code):
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    gone = current_app.instrument_model.delete(uuid_code)

    if gone:
        current_app.audit_logger.log(
            'DELETE_INSTRUMENT',
            f"Deleted: {gone.get('brand')} {gone.get('instrument_type')} (UUID: {uuid_code})"
        )

        couldnt_delete = []
        if gone.get('images'):
            for img in gone['images'].split(';'):  # images are ; separated
                raw_name = img.strip()
                if raw_name:
                    clean_name = os.path.basename(raw_name)  # basename so a bad csv cant delete stuff outside uploads
                    if (
                        clean_name != raw_name
                        or '..' in raw_name
                        or raw_name.startswith('/')
                        or raw_name.startswith('\\')
                    ):
                        current_app.logger.warning(f"Skipping suspicious filename: {img}")
                        continue



                    fpath = os.path.join(current_app.config['UPLOAD_FOLDER'], clean_name)
                    try:
                        if os.path.exists(fpath):
                            os.remove(fpath)
                    except Exception as e:
                        current_app.logger.warning(f"Could not delete image {fpath}: {e}")
                        couldnt_delete.append(clean_name)

        flash('Instrument deleted successfully!', 'success')
        if couldnt_delete:
            flash(
                f'{len(couldnt_delete)} image file(s) could not be removed from disk. '
                'The instrument record has been deleted, but these files may remain in the uploads folder. '
                'You may need to remove them manually or check folder permissions.',
                'warning'
            )

        push_to_sheets_if_enabled('deletion')  #backup
    else:
        flash(f'Instrument deletion failed: No instrument with UUID "{uuid_code}" was found. '
              f'It may have already been deleted.', 'error')



    return redirect(url_for('instruments.list_instruments'))



@instruments_bp.route('/admin/save-notes/<uuid_code>', methods=['POST'])
@instruments_bp.route('/save_notes/<uuid_code>', methods=['POST'])
def save_notes(uuid_code):
    if 'user' not in session:
        return {'error': 'Unauthorized'}, 403


    body = request.get_json()
    notes = sanitize_notes(body.get('notes', ''), current_app.config.get('SECURITY_NOTES_MAX_LENGTH', 1000))
    notes = escape_csv_value(notes, current_app.config.get('SECURITY_CSV_ESCAPING', True))  # escape after truncating or the quote could get cut off

    if current_app.instrument_model.update(uuid_code, {'notes': notes}):
        backed_up = True
        if current_app.config.get('GOOGLE_SHEETS_ENABLED') and current_app.config.get('GOOGLE_SHEETS_BACKUP_MODE') == 'on_edit':  # same as push_to_sheets_if_enabled but no flash, its ajax
            backed_up = current_app.google_sheets.push_instruments()
        return {'success': True, 'sheets_backup_ok': backed_up}
    return {'error': f'Failed to save notes: Instrument with UUID "{uuid_code}" not found'}, 404


@instruments_bp.route('/admin/instrument-history/<uuid_code>')
@instruments_bp.route('/instrument_history/<uuid_code>')
def instrument_history(uuid_code):
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    inst = current_app.instrument_model.get_by_uuid(uuid_code)
    if not inst:
        flash(f'Instrument history unavailable: No instrument with UUID "{uuid_code}" exists. '
              f'Please verify the UUID is correct.', 'error')
        return redirect(url_for('instruments.list_instruments'))

    hist = current_app.checkout_history.get_by_instrument(uuid_code)
    hist = list(reversed(hist))  # newest on top

    if current_app.storage_manager:
        for ent in hist:
            ent['condition_image_ids'] = current_app.storage_manager.extract_file_ids(ent.get('condition_images', ''))

    return render_template('instrument_history.html', instrument=inst, history=hist, config=current_app.config)



@instruments_bp.route('/admin/check-in')
def admin_checkin():
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    instrs = current_app.instrument_model.get_all()
    out = [i for i in instrs if i.get('checked_out') == 'Yes']
    n_out = len(out)

    focus_yr = str(get_current_graduating_year(current_app.config))
    yr_opts = sorted({
        str(i.get('grad_year', '')).strip()
        for i in out
        if str(i.get('grad_year', '')).strip()
    })
    if focus_yr and focus_yr not in yr_opts:
        yr_opts.insert(0, focus_yr)  # always show this years seniors even if theres none

    n_seniors = sum(
        1 for i in out
        if str(i.get('grad_year', '')).strip() == focus_yr
    )



    return render_template(
        'admin_checkin.html',
        instruments=instrs,
        checked_out_count=n_out,
        graduating_count=n_seniors,
        focus_grad_year=focus_yr,
        grad_year_options=yr_opts,
        user=session.get('user', 'Unknown'),
        config=current_app.config,
    )



@instruments_bp.route('/admin/check-in-instrument', methods=['POST'])
def check_in_instrument():
    if 'user' not in session:
        return jsonify({'success': False, 'error': 'Unauthorized'}), 401

    body = request.get_json()
    uid = body.get('uuid')
    if not uid:
        return jsonify({'success': False, 'error': 'UUID required'})

    inst = current_app.instrument_model.get_by_uuid(uid)
    if not inst:
        return jsonify({'success': False, 'error': 'Instrument not found'})

    stu_email = (inst.get('student_email') or '').strip()
    stu_name = inst.get('student_name', '') or 'Unknown'
    stu_id = inst.get('student_id', '')
    grad_year = inst.get('grad_year', '')
    info = {
        'brand': inst.get('brand', 'N/A'),
        'type': inst.get('instrument_type', 'N/A'),
        'uuid': inst.get('uuid', uid),
    }

    current_app.instrument_model.check_in(uid)
    current_app.return_reminder_tracker.clear_for_instrument(uid)

    who = session.get('user', 'Unknown')
    current_app.checkout_history.add_entry(
        instrument_uuid=uid,
        student_name=stu_name,
        student_email=stu_email,
        student_id=stu_id,
        grad_year=grad_year,
        checkout_term='',
        condition_images='',
        action_type='check_in',
        admin_notes=f"Checked in by {who}"
    )

    if stu_email:
        current_app.email_service.send_return_confirmation(stu_email, stu_name, info)



    current_app.logger.info(f"Instrument {uid} checked in by {who}")
    return jsonify({'success': True})


@instruments_bp.route('/admin/bulk-check-in', methods=['POST'])
def bulk_check_in():
    if 'user' not in session:
        return jsonify({'success': False, 'error': 'Unauthorized'}), 401

    body = request.get_json()
    uid_lst = body.get('uuids', [])
    if not uid_lst:
        return jsonify({'success': False, 'error': 'No UUIDs provided'})

    instrs = current_app.instrument_model.get_all()
    by_uuid = {i['uuid']: dict(i) for i in instrs}  # grab them before check in clears the student info

    n = current_app.instrument_model.bulk_check_in(uid_lst)
    for uid in uid_lst:
        current_app.return_reminder_tracker.clear_for_instrument(uid)

    who = session.get('user', 'Unknown')
    for uid in uid_lst:
        inst = by_uuid.get(uid)
        if inst and inst.get('checked_out') == 'Yes':
            stu_email = (inst.get('student_email') or '').strip()
            stu_name = inst.get('student_name', '') or 'Unknown'
            info = {
                'brand': inst.get('brand', 'N/A'),
                'type': inst.get('instrument_type', 'N/A'),
                'uuid': inst.get('uuid', uid),
            }
            current_app.checkout_history.add_entry(
                instrument_uuid=uid,
                student_name=stu_name,
                student_email=stu_email,
                student_id=inst.get('student_id', ''),
                grad_year=inst.get('grad_year', ''),
                checkout_term='',
                condition_images='',
                action_type='check_in',
                admin_notes=f"Bulk check-in by {who}"
            )

            if stu_email:
                current_app.email_service.send_return_confirmation(stu_email, stu_name, info)

    current_app.logger.info(f"Bulk checked in {n} instruments by {who}")
    return jsonify({'success': True, 'count': n})


@instruments_bp.route('/admin/compute-renewal-date', methods=['GET'])
def compute_renewal_date():
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    uid = request.args.get('uuid', '').strip()
    term = request.args.get('term', '').strip()
    inst = current_app.instrument_model.get_by_uuid(uid)
    if not inst or inst.get('checked_out') != 'Yes':
        return jsonify({'error': 'Instrument not checked out'})
    due = compute_due_date_for_term(
        datetime.now(), term, current_app.config,
        grad_year=inst.get('grad_year')
    )
    return jsonify({'due_date': due.isoformat() if due else None})  # for the preview in the renew popup



@instruments_bp.route('/backup_instruments', methods=['POST'])
def backup_instruments():
    if 'user' not in session:
        return {'error': 'Unauthorized'}, 403

    if not current_app.config.get('GOOGLE_SHEETS_ENABLED'):
        flash('Google Sheets backup is not enabled.', 'warning')
        return redirect(url_for('instruments.list_instruments'))

    if current_app.google_sheets.push_instruments():
        flash('Instruments backed up to Google Sheets!', 'success')
    else:
        why = current_app.google_sheets.describe_last_error() or 'See logs/errors.log for details.'
        flash(f'Failed to backup to Google Sheets. {why}', 'error')

    return redirect(url_for('instruments.list_instruments'))


@instruments_bp.route('/admin/instruments/set-school-level', methods=['POST'])
def set_all_high_school():
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    n = current_app.instrument_model.set_all_school_level('High School')  # one time fix for old data
    current_app.audit_logger.log(
        'SET_ALL_SCHOOL_LEVEL',
        f"Set school_level='High School' on {n} instrument(s)"
    )
    flash(f'Set {n} instrument(s) to High School.', 'success')
    push_to_sheets_if_enabled('edit')
    return redirect(url_for('instruments.list_instruments'))



@instruments_bp.route('/restore_instruments', methods=['POST'])
def restore_instruments():
    if 'user' not in session:
        return {'error': 'Unauthorized'}, 403

    if not current_app.config.get('GOOGLE_SHEETS_ENABLED'):
        flash('Google Sheets backup is not enabled.', 'warning')
        return redirect(url_for('instruments.list_instruments'))

    if current_app.google_sheets.pull_instruments():
        flash('Instruments restored from Google Sheets!', 'success')
    else:
        why = current_app.google_sheets.describe_last_error() or 'See logs/errors.log for details.'
        flash(f'Failed to restore from Google Sheets. {why}', 'error')

    return redirect(url_for('instruments.list_instruments'))


@instruments_bp.route('/admin/renew-instrument', methods=['POST'])
def renew_instrument():
    if 'user' not in session:
        return jsonify({'success': False, 'error': 'Unauthorized'}), 401

    body = request.get_json()
    if not body:
        return jsonify({'success': False, 'error': 'No JSON body provided'})

    uid = (body.get('uuid') or '').strip()
    term = (body.get('checkout_term') or '').strip()

    if not uid or not term:
        missing_lst = []
        if not uid:
            missing_lst.append('uuid')
        if not term:
            missing_lst.append('checkout_term')
        return jsonify({'success': False, 'error': f"Missing required fields: {', '.join(missing_lst)}"})

    inst = current_app.instrument_model.get_by_uuid(uid)
    if not inst:
        return jsonify({'success': False, 'error': f'Instrument not found: {uid}'})

    if inst.get('checked_out') != 'Yes':
        return jsonify({'success': False, 'error': 'Instrument is not currently checked out'})


    gy_str = str(inst.get('grad_year', '')).strip()
    focus_str = str(get_current_graduating_year(current_app.config))
    try:
        gy = int(gy_str) if gy_str else None
        focus_yr = int(focus_str) if focus_str else None
    except (ValueError, TypeError):
        gy = focus_yr = None  #cant tell, let it through
    if gy is not None and focus_yr is not None and gy <= focus_yr:  # seniors have to check in, no renewing
        return jsonify({
            'success': False,
            'error': f'Renewal blocked: student is a graduating senior (grad year {gy_str}). '
                     'Please check in the instrument instead.'
        })

    who = session.get('user', 'Unknown')
    ok, res = _perform_renewal(inst, term, who)

    if ok:
        return jsonify({'success': True, 'new_due_date': res})
    return jsonify({'success': False, 'error': res})



def _perform_renewal(instrument, new_term, admin_user, condition_images=''):
    try:
        due = compute_due_date_for_term(
            datetime.now(),
            new_term,
            current_app.config,
            grad_year=instrument.get('grad_year'),
        )

        if due is None:  # if not due:
            return False, 'Could not compute new due date for term.'

        failed_ids = []
        if current_app.storage_manager and condition_images:
            res = current_app.storage_manager.process_checkout_images(  # same photo handling as checkout
                condition_images, instrument['uuid'], datetime.now()
            )
            local_paths = ','.join(res.get('local_paths', []))
            cloud_ids = ','.join(res.get('cloud_file_ids', []))
            where = res.get('storage_location', 'none')

            failed_ids = res.get('failed_file_ids', [])
        else:
            local_paths = cloud_ids = ''
            where = 'none'


        current_app.instrument_model.update(
            instrument['uuid'],
            {'due_date': due.isoformat(), 'checkout_term': new_term},
        )



        note = f"Renewed by {admin_user} — new term: {new_term}, new due: {due}"  # shows up on the history page
        if failed_ids:
            note += f" | WARNING: {len(failed_ids)} image(s) failed to save: {','.join(failed_ids)}"

        current_app.checkout_history.add_entry(
            instrument_uuid=instrument['uuid'],
            student_name=instrument.get('student_name', ''),
            student_email=instrument.get('student_email', ''),
            student_id=instrument.get('student_id', ''),
            grad_year=instrument.get('grad_year', ''),
            checkout_term=new_term,
            condition_images=condition_images,
            action_type='renewal',
            admin_notes=note,
            local_image_paths=local_paths,
            cloud_file_ids=cloud_ids,
            storage_location=where,
        )


        stu_email = (instrument.get('student_email') or '').strip()
        if stu_email:
            info = {
                'brand': instrument.get('brand', 'N/A'),
                'type': instrument.get('instrument_type', 'N/A'),
                'uuid': instrument.get('uuid', ''),
            }
            current_app.email_service.send_renewal_notification(
                stu_email,
                instrument.get('student_name', 'Student'),
                info,
                new_term,
                due,
            )


        return True, due.isoformat()

    except Exception as e:
        current_app.logger.error(f"_perform_renewal error for {instrument.get('uuid')}: {e}", exc_info=True)

        return False, str(e)


def _handle_add_instrument():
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

    frm = request.form
    brand = frm.get('brand', '').strip()
    if brand == 'Add new...':  # dropdown has an add new option w a text box
        brand = frm.get('new_brand', '').strip()

    itype = frm.get('instrument_type', '').strip()
    if itype == 'Add new...':
        itype = frm.get('new_instrument_type', '').strip()

    serial = frm.get('serial_number', '').strip()
    uid = frm.get('uuid', '').strip()

    cond = frm.get('condition', '').strip()
    if cond == 'Add new...':
        cond = frm.get('new_condition', '').strip()

    is_out = 'checked_out' in frm  # checkbox
    location = frm.get('location', '').strip() if not is_out else ''  # location only matters when its not checked out
    student_name = frm.get('student_name', '').strip() if is_out else ''
    grad_year = frm.get('grad_year', '').strip() if is_out else ''
    student_id = frm.get('student_id', '').strip() if is_out else ''

    notes_raw = frm.get('notes', '')
    max_notes = current_app.config.get('SECURITY_NOTES_MAX_LENGTH', 1000)
    notes = sanitize_notes(notes_raw, max_notes)


    if len(notes_raw) > max_notes:
        flash(f'Note: Your notes were truncated from {len(notes_raw)} to {max_notes} characters (maximum allowed). '
              f'Please shorten your notes to avoid data loss.', 'warning')


    limits = {  #should prob be in config
        'brand': 100,
        'instrument_type': 100,
        'serial_number': 100,
        'condition': 50,
        'location': 200,
        'student_name': 100,
        'student_id': 50,
        'grad_year': 10,
    }

    to_check = {
        'brand': brand,
        'instrument_type': itype,
        'serial_number': serial,
        'condition': cond,
    }



    if not is_out and location:
        to_check['location'] = location



    if is_out:
        if student_name:
            to_check['student_name'] = student_name
        if student_id:
            to_check['student_id'] = student_id
        if grad_year:
            to_check['grad_year'] = grad_year



    for fname, fval in to_check.items():
        mlen = limits.get(fname, 100)
        if len(fval) > mlen:
            label = fname.replace("_", " ").title()
            return _render_with_error(
                f'{label} exceeds maximum length: '
                f'{len(fval)} characters entered, but maximum allowed is {mlen}. '
                f'Please shorten your input by {len(fval) - mlen} character(s).',
                error_field=fname,
            )

    esc = current_app.config.get('SECURITY_CSV_ESCAPING', True)
    brand = escape_csv_value(brand, esc)
    itype = escape_csv_value(itype, esc)
    serial = escape_csv_value(serial, esc)
    cond = escape_csv_value(cond, esc)
    location = escape_csv_value(location, esc)
    student_name = escape_csv_value(student_name, esc)
    grad_year = escape_csv_value(grad_year, esc)
    student_id = escape_csv_value(student_id, esc)
    notes = escape_csv_value(notes, esc)  # escape everything that goes in the csv


    if not all([brand, itype, serial, uid, cond]):
        missing_lst = []
        if not brand: missing_lst.append('Brand')
        if not itype: missing_lst.append('Instrument Type')
        if not serial: missing_lst.append('Serial Number')
        if not uid: missing_lst.append('UUID')
        if not cond: missing_lst.append('Condition')
        missing_txt = ', '.join(missing_lst)
        first = missing_lst[0].lower().replace(' ', '_') if missing_lst else None  # serial number -> serial_number for the field highlight
        return _render_with_error(
            f'Required fields missing: {missing_txt}. '
            f'Please fill in all required fields before submitting.',
            error_field=first,
        )

    if current_app.config.get('SECURITY_INPUT_VALIDATION'):
        pat = current_app.config.get('SECURITY_UUID_PATTERN', r'^[a-zA-Z0-9\-_./:# +&]{1,100}$')
        if not validate_uuid(uid, pat):
            import re  # only needed here
            mt = re.search(r'\{1,(\d+)\}', pat)
            mlen = mt.group(1) if mt else '100'
            return _render_with_error(
                f'UUID validation failed: "{uid}" is invalid. '
                f'UUIDs must be 1-{mlen} characters and can contain: letters (A-Z, a-z), numbers (0-9), '
                f'hyphens (-), underscores (_), dots (.), slashes (/), colons (:), hash (#), plus (+), '
                f'ampersand (&), and spaces. Your UUID has {len(uid)} characters.',
                error_field='uuid',
            )

    if current_app.instrument_model.uuid_exists(uid):  # uuid_exists uses the index so its cheap
        dupe = current_app.instrument_model.get_by_uuid(uid)
        dupe_desc = f"{dupe.get('brand', 'Unknown')} {dupe.get('instrument_type', 'Unknown')}" if dupe else 'another instrument'
        return _render_with_error(
            f'UUID already exists: "{uid}" is already assigned to {dupe_desc}. '
            f'Each instrument must have a unique UUID. Please use a different UUID or barcode.',
            error_field='uuid',
        )


    if is_out:
        if not student_name:
            return _render_with_error(
                'Student name is required when checking out.',
                error_field='student_name',
            )


    files = request.files.getlist('images')
    exts = current_app.config.get('ALLOWED_EXTENSIONS', {'png', 'jpg', 'jpeg', 'gif'})
    saved = []


    any_files = files and any(f.filename for f in files)

    any_files = files and any(f.filename for f in files)

    if any_files:
        for upl in files:
            if upl and upl.filename:
                if not allowed_file(upl.filename, exts):  # ext check first, the real content check is below
                    ok_types = ', '.join(sorted(exts)).upper()
                    ext = upl.filename.rsplit('.', 1)[-1].upper() if '.' in upl.filename else 'none'
                    flash(f'File type not allowed: "{upl.filename}" has extension .{ext}. '
                          f'Allowed image types: {ok_types}. '
                          f'Please convert your file to one of these formats.', 'error')
                    return redirect(url_for('instruments.add_instrument'))


                if not validate_mime_type(upl, current_app.config.get('SECURITY_VALIDATE_FILE_TYPES', True)):
                    flash(f'File validation failed: "{upl.filename}" is not a valid image file. '
                          f'The file content does not match an image format. Please upload a valid image.', 'error')

                    return redirect(url_for('instruments.add_instrument'))

                stored_name = f"{uuid.uuid4()}_{secure_filename(upl.filename)}"  # uuid prefix so two img_0001.jpg dont collide
                fpath = os.path.join(current_app.config['UPLOAD_FOLDER'], stored_name)
                try:
                    upl.save(fpath)

                    size_mb = os.path.getsize(fpath) / (1024 * 1024)
                    max_mb = current_app.config.get('SECURITY_MAX_UPLOAD_SIZE_MB', 15)
                    if size_mb > max_mb:  # checked after saving, max_content_length catches the really big ones
                        os.remove(fpath)
                        flash(f'File too large: "{upl.filename}" is {size_mb:.1f}MB. '
                              f'Maximum allowed size: {max_mb}MB. Please compress or resize your image.', 'error')
                        return redirect(url_for('instruments.add_instrument'))

                    saved.append(stored_name)
                except Exception as e:
                    flash(f'Failed to save image "{upl.filename}": {str(e)}', 'error')
                    return redirect(url_for('instruments.add_instrument'))

    level = 'Middle School' if 'middle_school' in frm else 'High School'  # checkbox for ms, default is hs

    current_app.instrument_model.add({
        'brand': brand,
        'instrument_type': itype,
        'serial_number': serial,
        'uuid': uid,
        'condition': cond,
        'checked_out': 'Yes' if is_out else 'No',
        'location': location,
        'student_name': student_name,
        'grad_year': grad_year,
        'student_id': student_id,
        'notes': notes,
        'images': ';'.join(saved),
        'school_level': level,
    })



    clear_dropdown_cache()

    flash('Instrument added successfully!', 'success')

    push_to_sheets_if_enabled('add')

    return redirect(url_for('instruments.add_instrument'))



def _handle_edit_instrument(uuid_code):
    esc = current_app.config.get('SECURITY_CSV_ESCAPING', True)


    new_uid = (request.form.get('uuid') or '').strip()
    target = uuid_code

    if new_uid and new_uid != uuid_code:  # uuid changed in the form
        ok, why = current_app.instrument_model.change_uuid(uuid_code, new_uid)
        if not ok:
            inst = current_app.instrument_model.get_by_uuid(uuid_code)
            return render_template(
                'edit_instrument.html',
                instrument=inst,
                form_data=request.form,
                uuid_error=why,
                config=current_app.config,
            ), 400
        try:
            current_app.checkout_history.rename_uuid(uuid_code, new_uid)  # move the history over to the new uuid
        except Exception as e:
            current_app.logger.warning(f"checkout_history rename_uuid failed: {e}")
        try:
            current_app.return_reminder_tracker.rename_uuid(uuid_code, new_uid)
        except Exception as e:
            current_app.logger.warning(f"return_reminder rename_uuid failed: {e}")
        current_app.audit_logger.log(
            'RENAME_UUID',
            f"Renamed instrument UUID {uuid_code} -> {new_uid}"
        )
        target = new_uid

    upd = {
        'brand': escape_csv_value(request.form.get('brand', '').strip(), esc),
        'instrument_type': escape_csv_value(request.form.get('instrument_type', '').strip(), esc),
        'serial_number': escape_csv_value(request.form.get('serial_number', '').strip(), esc),
        'condition': escape_csv_value(request.form.get('condition', '').strip(), esc),
        'checked_out': 'Yes' if 'checked_out' in request.form else 'No',
        'location': escape_csv_value(request.form.get('location', '').strip(), esc),
        'student_name': escape_csv_value(request.form.get('student_name', '').strip(), esc),
        'grad_year': escape_csv_value(request.form.get('grad_year', '').strip(), esc),
        'student_id': escape_csv_value(request.form.get('student_id', '').strip(), esc),
        'notes': escape_csv_value(sanitize_notes(request.form.get('notes', ''), 1000), esc),  # 1000 hardcoded here but add uses the config, fix
        'school_level': 'Middle School' if 'middle_school' in request.form else 'High School',
    }

    current_app.instrument_model.update(target, upd)

    clear_dropdown_cache()


    flash('Instrument updated successfully!', 'success')

    push_to_sheets_if_enabled('edit')

    return redirect(url_for('instruments.list_instruments'))
