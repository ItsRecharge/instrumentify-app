"""Checkout request handling routes."""

import os
from datetime import datetime
from app.utils.helpers import compute_due_date_for_term

from flask import Blueprint, current_app, request, redirect, url_for, session, flash, render_template, jsonify

from app.models.checkout import CheckoutRequestTracker


checkout_bp = Blueprint('checkout', __name__)


@checkout_bp.route('/checkout_requests/<int:row_number>/remind-current', methods=['POST'])
def remind_current_holder(row_number):
    """Email the current student to return the instrument before overriding."""
    if 'user' not in session:
        return jsonify({'success': False, 'error': 'Unauthorized'}), 401

    req = current_app.google_sheets.get_single_request(row_number)
    if not req:
        return jsonify({'success': False, 'error': 'Request not found'}), 404

    uuid_code = req.get('uuid')
    instrument = current_app.instrument_model.get_by_uuid(uuid_code)
    if not instrument or instrument.get('checked_out') != 'Yes':
        return jsonify({'success': False, 'error': 'Instrument not currently checked out'}), 400

    student_email = instrument.get('student_email', '').strip()
    student_name = instrument.get('student_name', 'Student')
    if not student_email:
        # Provide helpful info instead of just failing
        return jsonify({
            'success': False, 
            'error': 'No email on file for current holder',
            'student_name': student_name,
            'student_id': instrument.get('student_id', ''),
            'message': f'Please contact {student_name} directly to request instrument return. '
                       f'Consider adding their email to the instrument record for future reminders.'
        }), 400

    due_date = instrument.get('due_date') or ''
    instrument_info = {
        'brand': instrument.get('brand', 'N/A'),
        'type': instrument.get('instrument_type', 'N/A'),
        'uuid': instrument.get('uuid', 'N/A'),
    }

    sent = current_app.email_service.send_return_reminder(student_email, student_name, instrument_info, due_date or None)
    if sent:
        return jsonify({'success': True})
    return jsonify({'success': False, 'error': 'Failed to send email'}), 500


@checkout_bp.route('/admin/checkout-requests')
@checkout_bp.route('/checkout_requests')
def checkout_requests():
    """List pending checkout requests from Google Forms."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    if not current_app.config.get('GOOGLE_SHEETS_ENABLED'):
        flash('Google Sheets integration is disabled.', 'warning')
        return redirect(url_for('admin.dashboard'))

    requests = current_app.google_sheets.get_checkout_requests(
        current_app.instrument_model,
        include_processed=False,
        use_cache=True,
        cache_ttl=300,
    )

    # Attach parsed Drive file IDs for inline thumbnails
    if current_app.storage_manager:
        for req in requests:
            req['condition_image_ids'] = current_app.storage_manager.extract_file_ids(req.get('condition_images', ''))

    if current_app.config.get('EMAIL_ENABLED'):
        admin_emails = current_app.user_model.get_all_emails()
        notify_mode = current_app.config.get('EMAIL_ADMIN_NOTIFICATION_MODE', 'daily_summary')
        for req in requests:
            row_num = req.get('row_number')
            if current_app.email_tracker.was_emailed(row_num):
                continue

            if notify_mode == 'per_request':
                if current_app.email_service.send_admin_notification(admin_emails, req):
                    current_app.email_tracker.mark_emailed(row_num)
            else:
                current_app.daily_summary_queue.add_request(row_num, req, datetime.now().date())
                current_app.email_tracker.mark_emailed(row_num)

    return render_template('checkout_requests.html', requests=requests, config=current_app.config)


@checkout_bp.route('/admin/checkout-requests/<int:row_number>/approve', methods=['POST'])
@checkout_bp.route('/checkout_requests/<int:row_number>/approve', methods=['POST'])
def approve_checkout(row_number):
    """Approve a checkout request."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    return _handle_approve_checkout(row_number)


@checkout_bp.route('/admin/checkout-requests/<int:row_number>/deny', methods=['POST'])
@checkout_bp.route('/checkout_requests/<int:row_number>/deny', methods=['POST'])
def deny_checkout(row_number):
    """Deny a checkout request."""
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    return _handle_deny_checkout(row_number)


def _tracker():
    """Helper to get a tracker instance with the correct file path."""
    return CheckoutRequestTracker(
        os.path.join(current_app.base_dir, current_app.config.get('CHECKOUT_REQUESTS_CSV_FILENAME', 'checkout_requests.csv'))
    )


def _handle_approve_checkout(row_number):
    req = current_app.google_sheets.get_single_request(row_number)
    if not req:
        flash(f'Checkout request not found: Request #{row_number} does not exist or has been removed. '
              f'The request may have already been processed.', 'error')
        return redirect(url_for('checkout.checkout_requests'))

    if req.get('status') != 'pending':
        flash('This request was already processed.', 'warning')
        return redirect(url_for('checkout.checkout_requests'))

    override = request.form.get('override') == 'true'
    uuid_code = req.get('uuid')
    instrument = current_app.instrument_model.get_by_uuid(uuid_code)

    if not instrument:
        flash(f'Checkout failed: Instrument with UUID "{uuid_code}" not found in inventory. '
              f'The instrument may have been deleted or the UUID in the form is incorrect. '
              f'Request has been denied.', 'error')
        _tracker().save_status(row_number, 'denied', 'Instrument not found')

        if req.get('student_email'):
            current_app.email_service.send_student_notification(
                req.get('student_email'),
                req.get('student_name', ''),
                {'brand': 'N/A', 'type': 'N/A', 'uuid': uuid_code},
                'denied',
                'Instrument not found in inventory'
            )
        return redirect(url_for('checkout.checkout_requests'))

    if instrument.get('checked_out') == 'Yes' and not override:
        current_student = instrument.get('student_name', 'Unknown')
        return jsonify({
            'needs_override': True,
            'message': f'This instrument is already checked out by {current_student}',
            'row_number': row_number,
            'uuid': uuid_code,
            'student_email': instrument.get('student_email', ''),
            'due_date': instrument.get('due_date', ''),
        }), 409

    old_student = instrument.get('student_name') if instrument.get('checked_out') == 'Yes' else None
    timestamp_str = req.get('timestamp') or datetime.now().isoformat()

    try:
        if '/' in timestamp_str and ' ' in timestamp_str:
            checkout_date = datetime.strptime(timestamp_str, '%m/%d/%Y %H:%M:%S')
        else:
            checkout_date = datetime.fromisoformat(timestamp_str)
    except (ValueError, AttributeError) as e:
        current_app.logger.warning(f"Failed to parse timestamp '{timestamp_str}': {e}. Using current time.")
        checkout_date = datetime.now()
        flash(
            f'The request timestamp could not be read correctly. '
            f'Checkout date has been set to now ({checkout_date.strftime("%Y-%m-%d %H:%M")}). '
            'You can edit the instrument record to correct the date if needed.',
            'warning'
        )

    term = req.get('checkout_term') or 'Unknown'
    override_note = f" (OVERRIDE: was checked out by {old_student})" if old_student else ""
    extra_note = f"Checkout via Google Form on {checkout_date.isoformat()} (Term: {term}){override_note}"
    prior_notes = instrument.get('notes', '').strip()
    new_notes = f"{prior_notes}\n{extra_note}" if prior_notes else extra_note

    due_date = compute_due_date_for_term(
        checkout_date,
        term,
        current_app.config,
        grad_year=req.get('grad_year', '')
    )

    current_app.instrument_model.update(uuid_code, {
        'checked_out': 'Yes',
        'location': '',
        'student_name': req.get('student_name', ''),
        'grad_year': req.get('grad_year', ''),
        'student_id': req.get('student_id', ''),
        'checkout_term': term,
        'checkout_date': checkout_date.isoformat(),
        'due_date': due_date.isoformat(),
        'notes': new_notes,
    })

    # Reset reminder history when due date or assignment changes.
    current_app.return_reminder_tracker.clear_for_instrument(uuid_code)

    _tracker().save_status(row_number, 'approved', f"UUID {uuid_code} - Term {term}")
    current_app.google_sheets.invalidate_requests_cache()

    condition_images = req.get('condition_images', '')
    storage_location = 'unknown'
    local_image_paths = ''
    cloud_file_ids = ''

    if current_app.config.get('STORAGE_MANAGEMENT_ENABLED') and current_app.storage_manager and condition_images:
        try:
            current_app.logger.info(f"[IMAGE PROCESSING] Starting for UUID {uuid_code}")
            image_result = current_app.storage_manager.process_checkout_images(
                drive_urls=condition_images,
                instrument_uuid=uuid_code,
                checkout_date=checkout_date,
            )
            storage_location = image_result.get('storage_location', 'unknown')
            local_image_paths = ','.join(image_result.get('local_paths', []))
            cloud_file_ids = ','.join(image_result.get('cloud_file_ids', []))
            current_app.logger.info(f"[IMAGE PROCESSING] Complete: location={storage_location}")
        except Exception as e:
            current_app.logger.error(f"Error processing images: {e}")
            flash(
                'Checkout was approved, but condition images could not be processed or saved. '
                'The checkout record is complete. Check application logs for details.',
                'warning'
            )

    current_app.checkout_history.add_entry(
        instrument_uuid=uuid_code,
        student_name=req.get('student_name', ''),
        student_email=req.get('student_email', ''),
        student_id=req.get('student_id', ''),
        grad_year=req.get('grad_year', ''),
        checkout_term=term,
        condition_images=condition_images,
        action_type='checkout',
        admin_notes=f"Approved by {session.get('user', 'Unknown')}" + (" - Override" if old_student else ""),
        storage_location=storage_location,
        local_image_paths=local_image_paths,
        cloud_file_ids=cloud_file_ids,
    )

    if req.get('student_email'):
        current_app.email_service.send_student_notification(
            req.get('student_email'),
            req.get('student_name', ''),
            {
                'brand': instrument.get('brand', 'N/A'),
                'type': instrument.get('instrument_type', 'N/A'),
                'uuid': uuid_code,
            },
            'approved',
        )

    if current_app.config.get('GOOGLE_SHEETS_ENABLED') and current_app.config.get('GOOGLE_SHEETS_BACKUP_MODE') == 'on_edit':
        current_app.google_sheets.push_instruments()

    flash('✓ Checkout approved and instrument updated. Student notified by email.', 'success')
    return redirect(url_for('checkout.checkout_requests'))


def _handle_deny_checkout(row_number):
    req = current_app.google_sheets.get_single_request(row_number)
    if not req:
        flash(f'Cannot deny request: Checkout request #{row_number} not found. '
              f'It may have already been processed or removed.', 'error')
        return redirect(url_for('checkout.checkout_requests'))

    if req.get('status') != 'pending':
        flash('This request was already processed.', 'warning')
        return redirect(url_for('checkout.checkout_requests'))

    reason = request.form.get('reason', '').strip()
    _tracker().save_status(row_number, 'denied', reason)
    current_app.google_sheets.invalidate_requests_cache()

    current_app.checkout_history.add_entry(
        instrument_uuid=req.get('uuid', ''),
        student_name=req.get('student_name', ''),
        student_email=req.get('student_email', ''),
        student_id=req.get('student_id', ''),
        grad_year=req.get('grad_year', ''),
        checkout_term=req.get('checkout_term') or 'Unknown',
        condition_images=req.get('condition_images', ''),
        action_type='denied',
        admin_notes=f"Denied by {session.get('user', 'Unknown')}: {reason}" if reason else f"Denied by {session.get('user', 'Unknown')}",
    )

    if req.get('student_email'):
        instrument = current_app.instrument_model.get_by_uuid(req.get('uuid', ''))
        current_app.email_service.send_student_notification(
            req.get('student_email'),
            req.get('student_name', ''),
            {
                'brand': instrument.get('brand', 'N/A') if instrument else 'N/A',
                'type': instrument.get('instrument_type', 'N/A') if instrument else 'N/A',
                'uuid': req.get('uuid', ''),
            },
            'denied',
            reason if reason else 'Not specified',
        )

    flash('✓ Checkout request denied. Student notified by email.', 'info')
    return redirect(url_for('checkout.checkout_requests'))
