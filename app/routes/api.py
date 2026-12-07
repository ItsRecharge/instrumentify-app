import os
from datetime import datetime
from pathlib import Path

from flask import Blueprint, current_app, jsonify, session, request, send_file

api_bp = Blueprint('api', __name__, url_prefix='/api')


@api_bp.route('/dashboard-stats')
def dashboard_stats():
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    try:
        st = current_app.instrument_model.get_stats()
        pending = 0
        if current_app.config.get('GOOGLE_SHEETS_ENABLED'):
            reqs = current_app.google_sheets.get_checkout_requests(
                current_app.instrument_model,
                include_processed=False,
                use_cache=True,
                cache_ttl=300,  # 5 min is fine for a dashboard number
            )
            pending = len(reqs)


        return jsonify({**st, 'pending_requests': pending})
    except Exception as e:
        current_app.logger.error(f"Error loading dashboard stats: {str(e)}")
        return jsonify({'error': 'Failed to load stats'}), 500


@api_bp.route('/storage-info')
def storage_info():
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    if not current_app.config.get('STORAGE_MANAGEMENT_ENABLED') or not current_app.storage_manager:
        return jsonify({'error': 'Storage management disabled'}), 503

    try:
        summ = current_app.storage_manager.get_storage_summary()

        return jsonify(summ)
    except Exception as e:
        current_app.logger.error(f"Error getting storage info: {e}")
        return jsonify({'error': str(e)}), 500


@api_bp.route('/instrument-metrics/<uuid_code>')
def instrument_metrics(uuid_code):
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401


    if not current_app.feature_settings.get('activity_metrics_enabled', True):
        return jsonify({'enabled': False}), 200



    try:
        hist = current_app.checkout_history.get_by_instrument(uuid_code)
        n_out = sum(1 for h in hist if h.get('action_type') == 'checkout')  # only checkouts, not returns
        last_out = None
        for h in reversed(hist):  # newest is last in the csv
            if h.get('action_type') == 'checkout':
                last_out = h.get('timestamp')
                break

        ago = None
        if last_out:
            try:
                last_dt = datetime.fromisoformat(last_out)

                d = datetime.now() - last_dt
                if d.days > 0:
                    ago = f"{d.days} days ago"
                elif d.seconds // 3600 > 0:  # elif d.seconds > 3600:
                    ago = f"{d.seconds // 3600} hours ago"
                else:
                    ago = "Today"
            except Exception as e:
                current_app.logger.warning(f"Could not parse checkout date '{last_out}': {e}")



        return jsonify({
            'enabled': True,
            'checkout_count': n_out,
            'last_checkout': last_out,
            'time_since_checkout': ago,
        })
    except Exception as e:
        current_app.logger.error(f"Error getting instrument metrics: {e}")
        return jsonify({'error': str(e)}), 500


@api_bp.route('/images/thumbnail/<path:filename>')
def serve_thumbnail(filename):
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    if '..' in filename or filename.startswith('/') or filename.startswith('\\'):
        return jsonify({'error': 'Access Denied'}), 403

    try:
        filename = os.path.basename(filename)  # belt and suspenders w the check above
        if not filename:
            return jsonify({'error': 'Invalid filename'}), 400

        cdir = os.path.realpath(os.path.join(current_app.config['UPLOAD_FOLDER'], 'compressed'))
        img_path = os.path.realpath(os.path.join(cdir, filename))

        try:
            if os.path.commonpath([cdir, img_path]) != cdir:  # realpath + commonpath so symlinks cant get out
                return jsonify({'error': 'Access Denied'}), 403
        except ValueError:
            return jsonify({'error': 'Access Denied'}), 403

        if not os.path.isfile(img_path):
            return jsonify({'error': 'Image not found'}), 404



        return send_file(img_path, mimetype='image/jpeg')  # thumbs are always jpeg
    except Exception as e:
        current_app.logger.error(f"Error serving thumbnail: {e}")
        return jsonify({'error': 'Error serving image'}), 500


@api_bp.route('/images/form-thumbnail/<file_id>')
def serve_form_thumbnail(file_id):
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    if not current_app.storage_manager:
        return jsonify({'error': 'Storage service unavailable'}), 503

    try:
        tp, tn = current_app.storage_manager.get_form_thumbnail(file_id)
        if not tp or not os.path.exists(tp):
            return jsonify({'error': 'Image not found'}), 404
        return send_file(tp, mimetype='image/jpeg')
    except Exception as e:
        current_app.logger.error(f"Error serving form thumbnail {file_id}: {e}")
        return jsonify({'error': 'Error serving image'}), 500



@api_bp.route('/images/fullres/<file_id>')
def serve_fullres(file_id):
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    if not current_app.config.get('GOOGLE_SHEETS_ENABLED') or not current_app.storage_manager:
        return jsonify({'error': 'Storage service unavailable'}), 503

    try:
        tmp = os.path.join(current_app.config['UPLOAD_FOLDER'], 'full', f"temp_{file_id}.jpg")  #temp copy, deleted after its sent

        if current_app.storage_manager.download_from_drive(file_id, Path(tmp)):
            resp = send_file(tmp, mimetype='image/jpeg')


            @resp.call_on_close  # runs after the response is done sending
            def cleanup():
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except Exception as e:
                    current_app.logger.error(f"Error cleaning up temp file: {e}")

            return resp
        else:
            return jsonify({'error': 'Failed to download from Drive'}), 500

    except Exception as e:
        current_app.logger.error(f"Error serving full-resolution image: {e}")
        return jsonify({'error': 'Error serving image'}), 500
