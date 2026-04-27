"""Google Sheets integration service."""

import csv
import random
import time
from app.utils.file_ops import locked_file_path


def _sheets_retry(func, max_attempts=3, base_delay=1.0):
    """Call func(), retrying up to max_attempts times on quota / transient errors."""
    last_exc = None
    for attempt in range(max_attempts):
        try:
            return func()
        except Exception as e:
            err_str = str(e)
            retryable = (
                '429' in err_str
                or '500' in err_str
                or '503' in err_str
                or 'quota' in err_str.lower()
                or 'rate' in err_str.lower()
                or 'timeout' in err_str.lower()
                or 'service unavailable' in err_str.lower()
            )
            if retryable and attempt < max_attempts - 1:
                delay = base_delay * (2 ** attempt) + random.uniform(0, 0.5)
                time.sleep(delay)
                last_exc = e
                continue
            raise
    if last_exc:
        raise last_exc


class GoogleSheetsService:
    """Handle Google Sheets backup and Google Forms integration."""
    
    def __init__(self, config, instruments_csv):
        # Keep a live reference to app.config so admin toggles take effect at runtime
        self.config = config
        self.credentials_file = config.get('GOOGLE_SHEETS_CREDENTIALS_FILE', '')
        self.backup_spreadsheet_id = config.get('GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID', '')
        self.backup_worksheet_name = config.get('GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME', '')
        self.forms_spreadsheet_id = config.get('GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID', '')
        self.forms_worksheet_name = config.get('GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME', '')
        self.instruments_csv = instruments_csv
        # Simple in-memory cache for form responses to avoid repeated Sheets reads
        self._requests_cache = {}
        self._renewal_cache = {}
        # Cached gspread client — avoids re-authenticating on every API call
        self._gspread_client = None
    
    def _get_gspread_client(self):
        """Return a cached gspread client, creating one if not yet initialized."""
        if self._gspread_client is not None:
            return self._gspread_client
        import gspread
        from google.oauth2.service_account import Credentials
        scopes = ["https://www.googleapis.com/auth/spreadsheets"]
        creds = Credentials.from_service_account_file(
            self.config.get('GOOGLE_SHEETS_CREDENTIALS_FILE', self.credentials_file),
            scopes=scopes,
        )
        self._gspread_client = gspread.authorize(creds)
        return self._gspread_client

    def push_instruments(self):
        """Push instruments CSV to Google Sheets backup."""
        config = self.config
        if not config.get('GOOGLE_SHEETS_ENABLED', False):
            return False

        try:
            client = self._get_gspread_client()

            def _open():
                sheet = client.open_by_key(config.get('GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID', self.backup_spreadsheet_id))
                return sheet.worksheet(config.get('GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME', self.backup_worksheet_name))

            ws = _sheets_retry(_open)

            rows = []
            with locked_file_path(self.instruments_csv):
                with open(self.instruments_csv, 'r', encoding='utf-8') as f:
                    reader = csv.reader(f)
                    rows = list(reader)

            _sheets_retry(ws.clear)
            if rows:
                _sheets_retry(lambda: ws.update('A1', rows))

            print("✓ Instruments pushed to Google Sheets")
            return True
        except Exception as e:
            # Invalidate cached client on auth errors so it's refreshed next call
            if 'invalid_grant' in str(e).lower() or '401' in str(e):
                self._gspread_client = None
            print(f"✗ Error pushing to Google Sheets: {e}")
            return False
    
    def pull_instruments(self):
        """Pull instruments data from Google Sheets backup."""
        config = self.config
        if not config.get('GOOGLE_SHEETS_ENABLED', False):
            return False

        try:
            client = self._get_gspread_client()

            def _open():
                sheet = client.open_by_key(config.get('GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID', self.backup_spreadsheet_id))
                return sheet.worksheet(config.get('GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME', self.backup_worksheet_name))

            ws = _sheets_retry(_open)
            all_values = _sheets_retry(ws.get_all_values)

            with locked_file_path(self.instruments_csv):
                with open(self.instruments_csv, 'w', newline='', encoding='utf-8') as f:
                    writer = csv.writer(f)
                    writer.writerows(all_values)

            print("✓ Instruments restored from Google Sheets")
            return True
        except Exception as e:
            if 'invalid_grant' in str(e).lower() or '401' in str(e):
                self._gspread_client = None
            print(f"✗ Error pulling from Google Sheets: {e}")
            return False
    
    def _get_cached_requests(self, include_processed, ttl_seconds):
        """Return cached requests if still fresh."""
        cache_key = f"requests_{include_processed}"
        cached = self._requests_cache.get(cache_key)
        if not cached:
            return None
        ts, data = cached
        if time.time() - ts <= ttl_seconds:
            return data
        return None

    def invalidate_requests_cache(self):
        """Clear cached checkout requests (after approve/deny)."""
        self._requests_cache = {}

    def get_checkout_requests(self, instrument_model, include_processed=False, use_cache=True, cache_ttl=60):
        """
        Fetch checkout requests from Google Form responses sheet.
        
        Args:
            instrument_model: InstrumentModel instance for enrichment
            include_processed: Include already-processed requests
        
        Returns:
            List of request dictionaries
        """
        config = self.config
        if not config.get('GOOGLE_SHEETS_ENABLED', False):
            return []

        if use_cache:
            cached = self._get_cached_requests(include_processed, cache_ttl)
            if cached is not None:
                return cached
        
        try:
            client = self._get_gspread_client()

            def _open_forms():
                sheet = client.open_by_key(config.get('GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID', self.forms_spreadsheet_id))
                return sheet.worksheet(config.get('GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME', self.forms_worksheet_name))

            ws = _sheets_retry(_open_forms)
            all_values = _sheets_retry(ws.get_all_values)
            if not all_values:
                return []
            
            header = all_values[0]
            
            # Load instruments for enrichment
            instruments_list = instrument_model.get_all()
            instruments_by_uuid = {i.get('uuid'): i for i in instruments_list}
            
            # Import CheckoutRequestTracker here to avoid circular import
            from app.models.checkout import CheckoutRequestTracker
            import os
            
            # Use config from initialization instead of importing mid-function
            checkout_csv = os.path.join(os.path.dirname(self.instruments_csv), 'checkout_requests.csv')
            tracker = CheckoutRequestTracker(checkout_csv)
            statuses = tracker.get_all_statuses()
            
            requests = []
            for idx, row in enumerate(all_values[1:], start=2):
                mapped = self._map_checkout_fields(header, row)
                status = statuses.get(idx, {}).get('status', 'pending')
                
                if not include_processed and status != 'pending':
                    continue
                
                # Enrich with instrument details
                uuid = mapped.get('uuid', '')
                instrument = instruments_by_uuid.get(uuid, {})
                
                requests.append({
                    'row_number': idx,
                    'status': status,
                    **mapped,
                    'instrument_brand': instrument.get('brand', 'N/A'),
                    'instrument_type': instrument.get('instrument_type', 'N/A'),
                    'instrument_condition': instrument.get('condition', 'N/A'),
                    'instrument_images': instrument.get('images', ''),
                    'instrument_uuid': instrument.get('uuid', ''),
                    'instrument_found': bool(instrument),
                })
            
            if use_cache:
                cache_key = f"requests_{include_processed}"
                self._requests_cache[cache_key] = (time.time(), requests)
            return requests
        except Exception as e:
            if 'invalid_grant' in str(e).lower() or '401' in str(e):
                self._gspread_client = None
            print(f"✗ Error fetching checkout requests: {e}")
            return []
    
    def get_single_request(self, row_number):
        """Fetch a single checkout request by row number."""
        config = self.config
        if not config.get('GOOGLE_SHEETS_ENABLED', False):
            return None
        
        try:
            client = self._get_gspread_client()

            def _open_forms():
                sheet = client.open_by_key(config.get('GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID', self.forms_spreadsheet_id))
                return sheet.worksheet(config.get('GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME', self.forms_worksheet_name))

            ws = _sheets_retry(_open_forms)
            header = _sheets_retry(lambda: ws.row_values(1))
            row_values = _sheets_retry(lambda: ws.row_values(row_number))

            if not row_values:
                return None
            
            mapped = self._map_checkout_fields(header, row_values)
            
            # Import CheckoutRequestTracker here
            from app.models.checkout import CheckoutRequestTracker
            import os
            
            # Use config from initialization instead of importing mid-function
            checkout_csv = os.path.join(os.path.dirname(self.instruments_csv), 'checkout_requests.csv')
            tracker = CheckoutRequestTracker(checkout_csv)
            statuses = tracker.get_all_statuses()
            
            mapped['status'] = statuses.get(row_number, {}).get('status', 'pending')
            mapped['row_number'] = row_number
            return mapped
        except Exception as e:
            if 'invalid_grant' in str(e).lower() or '401' in str(e):
                self._gspread_client = None
            print(f"✗ Error fetching checkout row {row_number}: {e}")
            return None
    
    def _map_checkout_fields(self, header, row_values):
        """Map raw Google Form row to normalized field names."""
        header_map = {header[i].strip().lower(): i for i in range(len(header))}
        
        def pick(*keys):
            """Try multiple header variations."""
            for key in keys:
                idx = header_map.get(key.lower())
                if idx is not None and idx < len(row_values):
                    return row_values[idx].strip()
            return ''
        
        # Extract condition images
        condition_images = pick(
            'condition images',
            'instrument condition images',
            'images',
            'photos',
            'attachments',
            'upload'
        )
        
        # Fallback: scan for Drive URLs
        if not condition_images:
            for i in range(len(row_values) - 1, -1, -1):
                val = row_values[i].strip() if i < len(row_values) else ''
                if 'drive.google.com' in val.lower():
                    condition_images = val
                    break
        
        return {
            'timestamp': pick('timestamp'),
            'uuid': pick('instrument uuid (barcode)', 'instrument uuid', 'barcode', 'uuid'),
            'student_name': pick('full name', 'student name', 'name'),
            'student_email': pick('email address', 'email', 'student email'),
            'student_id': pick('student id number', 'student id', 'id'),
            'grad_year': pick('student year of graduation (full year)', 'graduation year', 'grad year', 'graduation'),
            'checkout_term': pick('checkout term', 'term', 'checkout period'),
            'condition_images': condition_images,
        }

    def invalidate_renewal_cache(self):
        """Clear cached renewal requests (after approve/deny)."""
        self._renewal_cache = {}

    def get_renewal_requests(self, instrument_model, include_processed=False, use_cache=True, cache_ttl=60):
        """
        Fetch renewal requests from Google Form responses sheet (Form Responses 2).

        Args:
            instrument_model: InstrumentModel instance for enrichment
            include_processed: Include already-processed requests

        Returns:
            List of request dictionaries
        """
        from datetime import datetime
        config = self.config
        if not config.get('GOOGLE_SHEETS_ENABLED', False):
            return []

        if use_cache:
            cache_key = f"renewal_requests_{include_processed}"
            cached = self._renewal_cache.get(cache_key)
            if cached:
                ts, data = cached
                if time.time() - ts <= cache_ttl:
                    return data

        try:
            client = self._get_gspread_client()

            def _open_renewal():
                sheet = client.open_by_key(config.get('GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID', self.forms_spreadsheet_id))
                return sheet.worksheet(config.get('GOOGLE_FORMS_RENEWAL_WORKSHEET_NAME', 'Form Responses 2'))

            ws = _sheets_retry(_open_renewal)
            all_values = _sheets_retry(ws.get_all_values)
            if not all_values:
                return []

            header = all_values[0]

            # Load instruments for enrichment
            instruments_list = instrument_model.get_all()
            instruments_by_uuid = {i.get('uuid'): i for i in instruments_list}

            from app.models.checkout import RenewalRequestTracker
            import os

            renewal_csv = os.path.join(
                os.path.dirname(self.instruments_csv),
                os.path.basename(config.get('RENEWAL_REQUESTS_CSV_FILENAME', 'data/renewal_requests.csv'))
            )
            tracker = RenewalRequestTracker(renewal_csv)
            statuses = tracker.get_all_statuses()

            requests = []
            for idx, row in enumerate(all_values[1:], start=2):
                mapped = self._map_renewal_fields(header, row)
                status = statuses.get(idx, {}).get('status', 'pending')

                if not include_processed and status != 'pending':
                    continue

                uuid = mapped.get('uuid', '')
                instrument = instruments_by_uuid.get(uuid, {})

                instrument_email = (instrument.get('student_email') or '').strip().lower()
                instrument_id    = (instrument.get('student_id') or '').strip()
                email_match = mapped.get('student_email', '').strip().lower() == instrument_email and bool(instrument_email)
                id_match    = mapped.get('student_id', '').strip() == instrument_id and bool(instrument_id)
                grad_year   = instrument.get('grad_year', '')
                focus_year  = int(config.get('CHECKIN_GRADUATING_YEAR') or datetime.now().year)
                try:
                    is_senior = bool(grad_year) and int(grad_year) <= focus_year
                except (ValueError, TypeError):
                    is_senior = False

                requests.append({
                    'row_number': idx,
                    'status': status,
                    **mapped,
                    'type': 'renewal',
                    'student_name': instrument.get('student_name', ''),
                    'instrument_brand': instrument.get('brand', 'N/A'),
                    'instrument_type': instrument.get('instrument_type', 'N/A'),
                    'instrument_condition': instrument.get('condition', 'N/A'),
                    'instrument_images': instrument.get('images', ''),
                    'instrument_uuid': instrument.get('uuid', ''),
                    'instrument_found': bool(instrument),
                    'email_match': email_match,
                    'id_match': id_match,
                    'is_senior': is_senior,
                })

            if use_cache:
                cache_key = f"renewal_requests_{include_processed}"
                self._renewal_cache[cache_key] = (time.time(), requests)
            return requests
        except Exception as e:
            if 'invalid_grant' in str(e).lower() or '401' in str(e):
                self._gspread_client = None
            print(f"✗ Error fetching renewal requests: {e}")
            return []

    def get_single_renewal_request(self, row_number):
        """Fetch a single renewal request by row number."""
        config = self.config
        if not config.get('GOOGLE_SHEETS_ENABLED', False):
            return None

        try:
            client = self._get_gspread_client()

            def _open_renewal():
                sheet = client.open_by_key(config.get('GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID', self.forms_spreadsheet_id))
                return sheet.worksheet(config.get('GOOGLE_FORMS_RENEWAL_WORKSHEET_NAME', 'Form Responses 2'))

            ws = _sheets_retry(_open_renewal)
            header = _sheets_retry(lambda: ws.row_values(1))
            row_values = _sheets_retry(lambda: ws.row_values(row_number))

            if not row_values:
                return None

            mapped = self._map_renewal_fields(header, row_values)

            from app.models.checkout import RenewalRequestTracker
            import os

            renewal_csv = os.path.join(
                os.path.dirname(self.instruments_csv),
                os.path.basename(config.get('RENEWAL_REQUESTS_CSV_FILENAME', 'data/renewal_requests.csv'))
            )
            tracker = RenewalRequestTracker(renewal_csv)
            statuses = tracker.get_all_statuses()

            mapped['status'] = statuses.get(row_number, {}).get('status', 'pending')
            mapped['row_number'] = row_number
            mapped['type'] = 'renewal'
            return mapped
        except Exception as e:
            if 'invalid_grant' in str(e).lower() or '401' in str(e):
                self._gspread_client = None
            print(f"✗ Error fetching renewal row {row_number}: {e}")
            return None

    def _map_renewal_fields(self, header, row_values):
        """Map raw Google Form renewal row to normalized field names."""
        header_map = {header[i].strip().lower(): i for i in range(len(header))}

        def pick(*keys):
            """Try multiple header variations."""
            for key in keys:
                idx = header_map.get(key.lower())
                if idx is not None and idx < len(row_values):
                    return row_values[idx].strip()
            return ''

        # Extract condition images
        condition_images = pick(
            'upload a video or 3-5 photos of the instrument condition',
            'photos',
            'upload',
            'video',
            'images',
            'attachments',
        )

        # Fallback: scan for Drive URLs
        if not condition_images:
            for i in range(len(row_values) - 1, -1, -1):
                val = row_values[i].strip() if i < len(row_values) else ''
                if 'drive.google.com' in val.lower():
                    condition_images = val
                    break

        return {
            'timestamp': pick('timestamp'),
            'uuid': pick('instrument uuid (barcode)', 'instrument uuid', 'barcode', 'uuid'),
            'student_email': pick('email address', 'email', 'student email'),
            'student_id': pick('student id number', 'student id', 'id'),
            'checkout_term': pick('new checkout term', 'checkout term', 'term', 'checkout period'),
            'condition_images': condition_images,
        }
