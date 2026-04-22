"""API routes (stats, storage, metrics, image serving)."""

import os
from datetime import datetime
from pathlib import Path

from flask import Blueprint, current_app, jsonify, session, request, send_file

api_bp = Blueprint('api', __name__, url_prefix='/api')


@api_bp.route('/dashboard-stats')
def dashboard_stats():
    """Return dashboard statistics."""
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    try:
        stats = current_app.instrument_model.get_stats()
        pending_requests = 0
        if current_app.config.get('GOOGLE_SHEETS_ENABLED'):
            requests = current_app.google_sheets.get_checkout_requests(
                current_app.instrument_model,
                include_processed=False,
                use_cache=True,
                cache_ttl=300,
            )
            pending_requests = len(requests)

        return jsonify({**stats, 'pending_requests': pending_requests})
    except Exception as e:
        current_app.logger.error(f"Error loading dashboard stats: {str(e)}")
        return jsonify({'error': 'Failed to load stats'}), 500


@api_bp.route('/storage-info')
def storage_info():
    """Return storage information."""
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    if not current_app.config.get('STORAGE_MANAGEMENT_ENABLED') or not current_app.storage_manager:
        return jsonify({'error': 'Storage management disabled'}), 503

    try:
        summary = current_app.storage_manager.get_storage_summary()
        return jsonify(summary)
    except Exception as e:
        current_app.logger.error(f"Error getting storage info: {e}")
        return jsonify({'error': str(e)}), 500


@api_bp.route('/instrument-metrics/<uuid_code>')
def instrument_metrics(uuid_code):
    """Return activity metrics for an instrument."""
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    if not current_app.feature_settings.get('activity_metrics_enabled', True):
        return jsonify({'enabled': False}), 200

    try:
        history = current_app.checkout_history.get_by_instrument(uuid_code)
        checkout_count = sum(1 for h in history if h.get('action_type') == 'checkout')
        last_checkout = None
        for h in reversed(history):
            if h.get('action_type') == 'checkout':
                last_checkout = h.get('timestamp')
                break

        time_since_checkout = None
        if last_checkout:
            try:
                last_date = datetime.fromisoformat(last_checkout)
                delta = datetime.now() - last_date
                if delta.days > 0:
                    time_since_checkout = f"{delta.days} days ago"
                elif delta.seconds // 3600 > 0:
                    time_since_checkout = f"{delta.seconds // 3600} hours ago"
                else:
                    time_since_checkout = "Today"
            except Exception as e:
                current_app.logger.warning(f"Could not parse checkout date '{last_checkout}': {e}")

        return jsonify({
            'enabled': True,
            'checkout_count': checkout_count,
            'last_checkout': last_checkout,
            'time_since_checkout': time_since_checkout,
        })
    except Exception as e:
        current_app.logger.error(f"Error getting instrument metrics: {e}")
        return jsonify({'error': str(e)}), 500


@api_bp.route('/images/thumbnail/<path:filename>')
def serve_thumbnail(filename):
    """Serve compressed thumbnail image."""
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    if '..' in filename or filename.startswith('/') or filename.startswith('\\'):
        return jsonify({'error': 'Access Denied'}), 403

    try:
        filename = os.path.basename(filename)
        if not filename:
            return jsonify({'error': 'Invalid filename'}), 400

        compressed_dir = os.path.realpath(os.path.join(current_app.config['UPLOAD_FOLDER'], 'compressed'))
        image_path = os.path.realpath(os.path.join(compressed_dir, filename))

        try:
            if os.path.commonpath([compressed_dir, image_path]) != compressed_dir:
                return jsonify({'error': 'Access Denied'}), 403
        except ValueError:
            return jsonify({'error': 'Access Denied'}), 403

        if not os.path.isfile(image_path):
            return jsonify({'error': 'Image not found'}), 404

        return send_file(image_path, mimetype='image/jpeg')
    except Exception as e:
        current_app.logger.error(f"Error serving thumbnail: {e}")
        return jsonify({'error': 'Error serving image'}), 500


@api_bp.route('/images/form-thumbnail/<file_id>')
def serve_form_thumbnail(file_id):
    """Serve a thumbnail for a Google Form-uploaded image via Drive."""
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    if not current_app.storage_manager:
        return jsonify({'error': 'Storage service unavailable'}), 503

    try:
        thumb_path, thumb_name = current_app.storage_manager.get_form_thumbnail(file_id)
        if not thumb_path or not os.path.exists(thumb_path):
            return jsonify({'error': 'Image not found'}), 404
        return send_file(thumb_path, mimetype='image/jpeg')
    except Exception as e:
        current_app.logger.error(f"Error serving form thumbnail {file_id}: {e}")
        return jsonify({'error': 'Error serving image'}), 500


@api_bp.route('/images/fullres/<file_id>')
def serve_fullres(file_id):
    """Download and serve full-resolution image from Google Drive."""
    if 'user' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    if not current_app.config.get('GOOGLE_SHEETS_ENABLED') or not current_app.storage_manager:
        return jsonify({'error': 'Storage service unavailable'}), 503

    try:
        temp_path = os.path.join(current_app.config['UPLOAD_FOLDER'], 'full', f"temp_{file_id}.jpg")

        if current_app.storage_manager.download_from_drive(file_id, Path(temp_path)):
            response = send_file(temp_path, mimetype='image/jpeg')

            @response.call_on_close
            def cleanup():
                try:
                    if os.path.exists(temp_path):
                        os.remove(temp_path)
                except Exception as e:
                    current_app.logger.error(f"Error cleaning up temp file: {e}")

            return response
        else:
            return jsonify({'error': 'Failed to download from Drive'}), 500

    except Exception as e:
        current_app.logger.error(f"Error serving full-resolution image: {e}")
        return jsonify({'error': 'Error serving image'}), 500
