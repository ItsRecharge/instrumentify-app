import os
import threading
from datetime import datetime
from app.utils.helpers import compute_due_date_for_term, push_to_sheets_if_enabled

from flask import Blueprint, current_app, request, redirect, url_for, session, flash, render_template, jsonify

from app.models.checkout import CheckoutRequestTracker, RenewalRequestTracker


checkout_bp = Blueprint('checkout', __name__)



def _is_async_request():
    return (
        request.headers.get('X-Requested-With') == 'XMLHttpRequest'  # fetch() from the requests page sends this
        or 'application/json' in (request.headers.get('Accept') or '')
    )


def _respond_checkout_requests(message, category='info', status_code=200, payload=None):
    if _is_async_request():
        body = {
            'success': status_code < 400,
            'message': message,
            'category': category,
        }
        if payload:
            body.update(payload)
        return jsonify(body), status_code


    flash(message, category)
    return redirect(url_for('checkout.checkout_requests'))


@checkout_bp.route('/checkout_requests/<int:row_number>/remind-current', methods=['POST'])
def remind_current_holder(row_number):
    if 'user' not in session:
        return jsonify({'success': False, 'error': 'Unauthorized'}), 401

    rq = current_app.google_sheets.get_single_request(row_number)
    if not rq:
        return jsonify({'success': False, 'error': 'Request not found'}), 404

    uid = rq.get('uuid')
    inst = current_app.instrument_model.get_by_uuid(uid)
    if not inst or inst.get('checked_out') != 'Yes':
        return jsonify({'success': False, 'error': 'Instrument not currently checked out'}), 400

    stu_email = inst.get('student_email', '').strip()
    stu_name = inst.get('student_name', 'Student')
    if not stu_email:  #old records dont have emails
        return jsonify({
            'success': False, 
            'error': 'No email on file for current holder',
            'student_name': stu_name,
            'student_id': inst.get('student_id', ''),
            'message': f'Please contact {stu_name} directly to request instrument return. '
                       f'Consider adding their email to the instrument record for future reminders.'
        }), 400

    due = inst.get('due_date') or ''
    info = {
        'brand': inst.get('brand', 'N/A'),
        'type': inst.get('instrument_type', 'N/A'),
        'uuid': inst.get('uuid', 'N/A'),
    }

    ok = current_app.email_service.send_return_reminder(stu_email, stu_name, info, due or None)  # none not empty string or the date format breaks
    if ok:
        return jsonify({'success': True})
    return jsonify({'success': False, 'error': 'Failed to send email'}), 500


@checkout_bp.route('/admin/requests')
@checkout_bp.route('/admin/checkout-requests')
@checkout_bp.route('/checkout_requests')
def checkout_requests():
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    if not current_app.config.get('GOOGLE_SHEETS_ENABLED'):
        flash('Google Sheets integration is disabled.', 'warning')
        return redirect(url_for('admin.dashboard'))

    co_reqs = current_app.google_sheets.get_checkout_requests(
        current_app.instrument_model,
        include_processed=False,
        use_cache=True,
        cache_ttl=300,
    )

    for r in co_reqs:
        r['type'] = 'checkout'  # template uses this to pick the buttons

    if current_app.storage_manager:
        for req in co_reqs:
            req['condition_image_ids'] = current_app.storage_manager.extract_file_ids(req.get('condition_images', ''))

    if current_app.config.get('EMAIL_ENABLED'):
        admins = current_app.user_model.get_all_emails()
        mode = current_app.config.get('EMAIL_ADMIN_NOTIFICATION_MODE', 'daily_summary')
        for req in co_reqs:
            rnum = req.get('row_number')
            if current_app.email_tracker.was_emailed(rnum):  # dont email the same request twice
                continue

            if mode == 'per_request':
                if current_app.email_service.send_admin_notification(admins, req):
                    current_app.email_tracker.mark_emailed(rnum)
            else:
                current_app.daily_summary_queue.add_request(rnum, req, datetime.now().date())  # goes out w the daily summary instead
                current_app.email_tracker.mark_emailed(rnum)

    ren_reqs = []
    if current_app.config.get('GOOGLE_SHEETS_ENABLED'):
        try:
            ren_reqs = current_app.google_sheets.get_renewal_requests(
                current_app.instrument_model,
                include_processed=False,
                use_cache=True,
                cache_ttl=300,
            )
            if current_app.storage_manager:
                for r in ren_reqs:
                    r['condition_image_ids'] = current_app.storage_manager.extract_file_ids(
                        r.get('condition_images', '')
                    )
            if current_app.config.get('EMAIL_ENABLED') and hasattr(current_app, 'renewal_email_tracker'):
                admins = current_app.user_model.get_all_emails()
                mode = current_app.config.get('EMAIL_ADMIN_NOTIFICATION_MODE', 'daily_summary')
                for r in ren_reqs:
                    rn = r.get('row_number')
                    if not current_app.renewal_email_tracker.was_emailed(rn):
                        if mode == 'per_request':
                            current_app.email_service.send_admin_notification(admins, r)
                        else:
                            current_app.daily_summary_queue.add_request(rn, r, datetime.now().date())
                        current_app.renewal_email_tracker.mark_emailed(rn)
        except Exception as e:
            current_app.logger.warning(f'Could not fetch renewal requests: {e}')

    everything = co_reqs + ren_reqs
    everything.sort(key=lambda r: r.get('timestamp', ''), reverse=True)  # sorts the strings, good enough for now

    return render_template(
        'checkout_requests.html',
        requests=everything,
        config=current_app.config,
        auto_renew=current_app.feature_settings.get('auto_renew_enabled', False) if hasattr(current_app, 'feature_settings') else False,
    )


@checkout_bp.route('/admin/checkout-requests/<int:row_number>/approve', methods=['POST'])
@checkout_bp.route('/checkout_requests/<int:row_number>/approve', methods=['POST'])
def approve_checkout(row_number):
    if 'user' not in session:
        return redirect(url_for('auth.login'))

    return _handle_approve_checkout(row_number)



@checkout_bp.route('/admin/checkout-requests/<int:row_number>/deny', methods=['POST'])
@checkout_bp.route('/checkout_requests/<int:row_number>/deny', methods=['POST'])
def deny_checkout(row_number):
    if 'user' not in session:
        return redirect(url_for('auth.login'))


    return _handle_deny_checkout(row_number)



def _tracker():
    return CheckoutRequestTracker(
        os.path.join(current_app.base_dir, current_app.config.get('CHECKOUT_REQUESTS_CSV_FILENAME', 'checkout_requests.csv'))
    )


def _renewal_tracker():
    p = os.path.join(
        os.path.dirname(current_app.config.get('INSTRUMENTS_CSV', 'data/instruments.csv')),
        os.path.basename(current_app.config.get('RENEWAL_REQUESTS_CSV_FILENAME', 'data/renewal_requests.csv'))
    )
    return RenewalRequestTracker(p)


def _handle_approve_checkout(row_number):
    rq = current_app.google_sheets.get_single_request(row_number)
    if not rq:
        flash(f'Checkout request not found: Request #{row_number} does not exist or has been removed. '
              f'The request may have already been processed.', 'error')
        return redirect(url_for('checkout.checkout_requests'))

    if rq.get('status') != 'pending':
        flash('This request was already processed.', 'warning')
        return redirect(url_for('checkout.checkout_requests'))



    force = request.form.get('override') == 'true'  # set by the confirm popup
    uid = rq.get('uuid')

    inst = current_app.instrument_model.get_by_uuid(uid)



    if not inst:
        flash(f'Checkout failed: Instrument with UUID "{uid}" not found in inventory. '
              f'The instrument may have been deleted or the UUID in the form is incorrect. '
              f'Request has been denied.', 'error')
        _tracker().save_status(row_number, 'denied', 'Instrument not found')

        if rq.get('student_email'):
            current_app.email_service.send_student_notification(
                rq.get('student_email'),
                rq.get('student_name', ''),
                {'brand': 'N/A', 'type': 'N/A', 'uuid': uid},
                'denied',
                'Instrument not found in inventory'
            )
        return redirect(url_for('checkout.checkout_requests'))

    if inst.get('checked_out') == 'Yes' and not force:  # 409 so the js can ask to override
        cur_student = inst.get('student_name', 'Unknown')
        return jsonify({
            'needs_override': True,
            'message': f'This instrument is already checked out by {cur_student}',
            'row_number': row_number,
            'uuid': uid,
            'student_email': inst.get('student_email', ''),
            'due_date': inst.get('due_date', ''),
        }), 409



    prev_student = inst.get('student_name') if inst.get('checked_out') == 'Yes' else None
    ts = rq.get('timestamp') or datetime.now().isoformat()

    try:
        if '/' in ts and ' ' in ts:  # google forms format is m/d/y h:m:s
            co_date = datetime.strptime(ts, '%m/%d/%Y %H:%M:%S')
        else:
            co_date = datetime.fromisoformat(ts)
    except (ValueError, AttributeError) as e:
        current_app.logger.warning(f"Failed to parse timestamp '{ts}': {e}. Using current time.")
        co_date = datetime.now()
        flash(
            f'The request timestamp could not be read correctly. '
            f'Checkout date has been set to now ({co_date.strftime("%Y-%m-%d %H:%M")}). '
            'You can edit the instrument record to correct the date if needed.',
            'warning'
        )

    term = rq.get('checkout_term') or 'Unknown'
    ovr_note = f" (OVERRIDE: was checked out by {prev_student})" if prev_student else ""
    note = f"Checkout via Google Form on {co_date.isoformat()} (Term: {term}){ovr_note}"
    old_notes = inst.get('notes', '').strip()
    notes = f"{old_notes}\n{note}" if old_notes else note

    due = compute_due_date_for_term(  # depends on the term they picked
        co_date,
        term,
        current_app.config,
        grad_year=rq.get('grad_year', '')
    )

    current_app.instrument_model.update(uid, {
        'checked_out': 'Yes',
        'location': '',
        'student_name': rq.get('student_name', ''),
        'student_email': rq.get('student_email', ''),
        'grad_year': rq.get('grad_year', ''),
        'student_id': rq.get('student_id', ''),
        'checkout_term': term,
        'checkout_date': co_date.isoformat(),
        'due_date': due.isoformat(),
        'notes': notes,
    })

    current_app.return_reminder_tracker.clear_for_instrument(uid)  # new holder starts w a clean reminder slate

    _tracker().save_status(row_number, 'approved', f"UUID {uid} - Term {term}")
    current_app.google_sheets.invalidate_requests_cache()

    cond_imgs = rq.get('condition_images', '')
    where = 'unknown'  # where = 'local'
    local_paths = ''
    cloud_ids = ''

    if current_app.config.get('STORAGE_MANAGEMENT_ENABLED') and current_app.storage_manager and cond_imgs:
        try:
            current_app.logger.info(f"[IMAGE PROCESSING] Starting for UUID {uid}")
            img_res = current_app.storage_manager.process_checkout_images(
                drive_urls=cond_imgs,
                instrument_uuid=uid,
                checkout_date=co_date,
            )
            where = img_res.get('storage_location', 'unknown')
            local_paths = ','.join(img_res.get('local_paths', []))
            cloud_ids = ','.join(img_res.get('cloud_file_ids', []))

            failed = img_res.get('failed_file_ids', [])  # partial failures still count as approved
            current_app.logger.info(f"[IMAGE PROCESSING] Complete: location={where} failed={len(failed)}")
            if failed:
                flash(
                    f'Checkout approved, but {len(failed)} of the submitted condition '
                    f'image(s) could not be saved. The checkout record is complete. '
                    f'Failed Drive IDs: {", ".join(failed)}. See logs for details.',
                    'warning'
                )
        except Exception as e:
            current_app.logger.error(f"Error processing images: {e}", exc_info=True)
            flash(
                'Checkout was approved, but condition images could not be processed or saved. '
                'The checkout record is complete. Check application logs for details.',
                'warning'
            )

    current_app.checkout_history.add_entry(
        instrument_uuid=uid,
        student_name=rq.get('student_name', ''),
        student_email=rq.get('student_email', ''),
        student_id=rq.get('student_id', ''),
        grad_year=rq.get('grad_year', ''),
        checkout_term=term,
        condition_images=cond_imgs,
        action_type='checkout',
        admin_notes=f"Approved by {session.get('user', 'Unknown')}" + (" - Override" if prev_student else ""),
        storage_location=where,
        local_image_paths=local_paths,
        cloud_file_ids=cloud_ids,
    )

    stu_email = rq.get('student_email')
    if stu_email:
        svc = current_app.email_service
        stu_name = rq.get('student_name', '')

        info = {
            'brand': inst.get('brand', 'N/A'),
            'type': inst.get('instrument_type', 'N/A'),
            'uuid': uid,
        }
        log = current_app.logger

        def _send():
            try:
                svc.send_student_notification(
                    stu_email, stu_name, info, 'approved'
                )
            except Exception as err:
                log.error(
                    f"Failed to send approval email to {stu_email}: {err}",
                    exc_info=True,
                )

        threading.Thread(target=_send, daemon=True).start()  # smtp is slow, dont block the redirect

    flash('Checkout approved and instrument updated. Student notification queued.', 'success')
    push_to_sheets_if_enabled('checkout approval')  #backup after every change

    return redirect(url_for('checkout.checkout_requests'))


def _handle_deny_checkout(row_number):
    rq = current_app.google_sheets.get_single_request(row_number)
    if not rq:
        return _respond_checkout_requests(
            f'Cannot deny request: Checkout request #{row_number} not found. '
            f'It may have already been processed or removed.',
            'error',
            404,
        )

    if rq.get('status') != 'pending':
        return _respond_checkout_requests('This request was already processed.', 'warning', 409)

    reason = request.form.get('reason', '').strip()
    moved, prev = _tracker().try_transition_to(row_number, 'denied', reason)  # check + set in one go so two admins cant both deny
    if not moved:
        return _respond_checkout_requests(
            f'This request was already processed ({prev}).',
            'warning',
            409,
        )

    current_app.google_sheets.invalidate_requests_cache()

    app = current_app._get_current_object()
    rp = dict(rq)
    who = session.get('user', 'Unknown')

    def _post_deny_tasks():
        with app.app_context():
            try:
                app.checkout_history.add_entry(
                    instrument_uuid=rp.get('uuid', ''),
                    student_name=rp.get('student_name', ''),
                    student_email=rp.get('student_email', ''),
                    student_id=rp.get('student_id', ''),
                    grad_year=rp.get('grad_year', ''),
                    checkout_term=rp.get('checkout_term') or 'Unknown',
                    condition_images=rp.get('condition_images', ''),
                    action_type='denied',
                    admin_notes=f"Denied by {who}: {reason}" if reason else f"Denied by {who}",
                )
            except Exception as ex:
                app.logger.exception(f'Failed to write denied checkout history for row {row_number}: {ex}')

            if rp.get('student_email'):
                try:
                    inst = app.instrument_model.get_by_uuid(rp.get('uuid', ''))
                    app.email_service.send_student_notification(
                        rp.get('student_email'),
                        rp.get('student_name', ''),
                        {
                            'brand': inst.get('brand', 'N/A') if inst else 'N/A',
                            'type': inst.get('instrument_type', 'N/A') if inst else 'N/A',
                            'uuid': rp.get('uuid', ''),
                        },
                        'denied',
                        reason if reason else 'Not specified',
                    )
                except Exception as ex:
                    app.logger.exception(f'Failed to send denied checkout email for row {row_number}: {ex}')

    threading.Thread(target=_post_deny_tasks, daemon=True).start()

    return _respond_checkout_requests(
        'Checkout request denied. Student will be notified shortly.',
        'info',
        202,
        {'row_number': row_number, 'status': 'denied'},
    )


@checkout_bp.route('/admin/renewal-requests/<int:row>/approve', methods=['POST'])
def approve_renewal(row):
    if 'user' not in session:
        flash('Please log in.', 'error')
        return redirect(url_for('auth.login'))

    rq = current_app.google_sheets.get_single_renewal_request(row)
    if not rq:
        flash(f'Renewal request #{row} not found.', 'error')
        return redirect(url_for('checkout.checkout_requests'))

    if rq.get('status') != 'pending':
        flash('This request was already processed.', 'warning')
        return redirect(url_for('checkout.checkout_requests'))

    inst = current_app.instrument_model.get_by_uuid(rq.get('uuid', ''))
    if not inst or inst.get('checked_out') != 'Yes':
        flash('Instrument not found or not checked out.', 'error')
        _renewal_tracker().save_status(row, 'denied', 'Instrument not found or not checked out.')
        return redirect(url_for('checkout.checkout_requests'))

    from app.routes.instruments import _perform_renewal  # import here or its circular
    ok, res = _perform_renewal(
        inst,
        rq.get('checkout_term', ''),
        session.get('user', 'Admin'),
        rq.get('condition_images', ''),
    )
    if ok:
        _renewal_tracker().save_status(row, 'approved', f'Approved by {session.get("user")}. New due: {res}')
        current_app.google_sheets.invalidate_renewal_cache()
        flash('Renewal approved. Student notified.', 'success')
    else:
        flash(f'Renewal failed: {res}', 'error')
    return redirect(url_for('checkout.checkout_requests'))


@checkout_bp.route('/admin/renewal-requests/<int:row>/deny', methods=['POST'])
def deny_renewal(row):
    if 'user' not in session:
        flash('Please log in.', 'error')
        return redirect(url_for('auth.login'))

    reason = (request.form.get('reason') or '').strip() or 'Denied by administrator.'
    rq = current_app.google_sheets.get_single_renewal_request(row)

    if rq and rq.get('status') != 'pending':  # rq can be none if the sheet row got deleted
        return _respond_checkout_requests('This request was already processed.', 'warning', 409)

    moved, prev = _renewal_tracker().try_transition_to(row, 'denied', reason)
    if not moved:
        return _respond_checkout_requests(
            f'This request was already processed ({prev}).',
            'warning',
            409,
        )

    current_app.google_sheets.invalidate_renewal_cache()

    app = current_app._get_current_object()
    rp = dict(rq) if rq else {}  # copy it for the thread

    def _send_renewal_email():
        with app.app_context():
            if rp and rp.get('student_email'):
                try:
                    inst = app.instrument_model.get_by_uuid(rp.get('uuid', ''))
                    info = (
                        f"{inst.get('brand', '')} {inst.get('instrument_type', '')}".strip()
                        if inst else rp.get('uuid', 'Unknown Instrument')
                    )
                    if hasattr(app.email_service, 'send_renewal_rejection'):  # older email_service doesnt have it
                        app.email_service.send_renewal_rejection(
                            rp['student_email'],
                            rp.get('student_name', 'Student'),
                            info,
                            reason,
                        )
                except Exception as ex:
                    app.logger.exception(f'Failed to send renewal denied email for row {row}: {ex}')



    threading.Thread(target=_send_renewal_email, daemon=True).start()

    return _respond_checkout_requests(
        'Renewal request denied. Student will be notified shortly.',
        'info',
        202,
        {'row_number': row, 'status': 'denied'},
    )
