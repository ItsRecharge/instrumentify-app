import os
import json
import logging
from datetime import datetime
from app.utils.file_ops import locked_file_path, atomic_write_text


class AuditLogger:
    def __init__(self, log_file, enabled=True):
        self.log_file = log_file
        self.enabled = enabled
        os.makedirs(os.path.dirname(log_file), exist_ok=True)

    def log(self, action, details='', user_email=None):
        if not self.enabled:
            return

        if user_email is None:
            from flask import session  # lazy import
            user_email = session.get('user_email', 'Unknown')


        ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        entry = f"[{ts}] USER: {user_email} | ACTION: {action} | DETAILS: {details}\n"

        try:
            with locked_file_path(self.log_file):
                with open(self.log_file, 'a', encoding='utf-8') as f:
                    f.write(entry)
        except Exception as e:
            logging.error(f"Error writing to audit log: {e}")

    def get_recent_entries(self, count=50):
        if not os.path.exists(self.log_file):
            return []

        try:
            with locked_file_path(self.log_file):
                with open(self.log_file, 'r', encoding='utf-8') as f:
                    lns = f.readlines()
                    return list(reversed(lns[-count:]))  # return lns[-count:]
        except Exception as e:
            logging.error(f"Error reading audit log: {e}")
            return []



class FeatureSettings:
    DEFAULT_SETTINGS = {
        'audit_logging_enabled': True,
        'csv_formula_escaping_enabled': True,
        'export_functionality_enabled': True,
        'activity_metrics_enabled': True,
        'confirmation_dialogs_enabled': True,
        'auto_renew_enabled': False,  # off unless the director turns it on
    }


    def __init__(self, settings_file):
        self.settings_file = settings_file
        self._cache = None


    def load(self):
        if self._cache is not None:
            return self._cache


        try:
            if os.path.exists(self.settings_file):
                with locked_file_path(self.settings_file):
                    with open(self.settings_file, 'r', encoding='utf-8') as f:
                        self._cache = json.load(f)
                        return self._cache
        except Exception as e:
            logging.error(f"Error loading feature settings: {e}")


        self._cache = self.DEFAULT_SETTINGS.copy()
        return self._cache

    def save(self, settings):
        try:
            with locked_file_path(self.settings_file):
                data = json.dumps(settings, indent=2)
                atomic_write_text(self.settings_file, data)
            self._cache = settings  #keep cache in sync w the file
            return True
        except Exception as e:
            logging.error(f"Error saving feature settings: {e}")
            return False

    def get(self, key, default=None):
        settings = self.load()
        return settings.get(key, default)

    def invalidate_cache(self):
        self._cache = None
