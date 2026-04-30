"""Google Sheets integration service."""

import csv
import logging
import random
import time
from app.utils.file_ops import locked_file_path

logger = logging.getLogger(__name__)


def _classify_sheets_error(exc):
    """Categorize a Sheets/Drive exception into a human-actionable kind.

    Returns one of: 'auth', 'quota', 'not_found', 'network', 'unknown'.
    Used by callers to flash a useful error message instead of a stack trace.
    """
    msg = str(exc).lower()
    if 'invalid_grant' in msg or '401' in msg or 'unauthorized' in msg or 'permission' in msg:
        return 'auth'
    if '429' in msg or 'quota' in msg or 'rate' in msg:
        return 'quota'
    if '404' in msg or 'not found' in msg or 'worksheetnotfound' in msg or 'spreadsheetnotfound' in msg:
        return 'not_found'
    if 'timeout' in msg or 'connection' in msg or 'network' in msg or '503' in msg or '500' in msg:
        return 'network'
    return 'unknown'

# Per-call HTTP timeout for Sheets/Drive operations. Without this, a hung
# Google API can block a Gunicorn worker indefinitely and starve the pool.
SHEETS_HTTP_TIMEOUT_SECONDS = 30
# Cap total time spent in retry+backoff so a single request can't block forever
# on persistent quota errors.
SHEETS_RETRY_TOTAL_BUDGET_SECONDS = 15


def _sheets_retry(func, max_attempts=3, base_delay=1.0):
    """Call func(), retrying up to max_attempts times on quota / transient errors.

    Retries respect SHEETS_RETRY_TOTAL_BUDGET_SECONDS — once the budget is spent,
    the original exception is re-raised even if attempts remain.
    """
    last_exc = None
    started = time.monotonic()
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
            elapsed = time.monotonic() - started
            if retryable and attempt < max_attempts - 1 and elapsed < SHEETS_RETRY_TOTAL_BUDGET_SECONDS:
                delay = base_delay * (2 ** attempt) + random.uniform(0, 0.5)
                # Don't sleep past the total budget.
                remaining = SHEETS_RETRY_TOTAL_BUDGET_SECONDS - elapsed
                if delay > remaining:
                    delay = max(0.0, remaining)
                time.sleep(delay)
                last_exc = e
                continue
            raise
    if last_exc:
        raise last_exc


class GoogleSheetsService:
    """Handle Google Sheets backup and Google Forms integration."""
    
    def __init__(self, config, instruments_csv, instrument_model=None):
        # Keep a live reference to app.config so admin toggles take effect at runtime
        self.config = config
        self.credentials_file = config.get('GOOGLE_SHEETS_CREDENTIALS_FILE', '')
        self.backup_spreadsheet_id = config.get('GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID', '')
        self.backup_worksheet_name = config.get('GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME', '')
        self.forms_spreadsheet_id = config.get('GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID', '')
        self.forms_worksheet_name = config.get('GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME', '')
        self.instruments_csv = instruments_csv
        # Reference to InstrumentModel so we can invalidate its cache after a pull
        # rewrites the underlying CSV. Without this, restored data is invisible
        # for up to the cache TTL (~5 min).
        self.instrument_model = instrument_model
        # Simple in-memory cache for form responses to avoid repeated Sheets reads
        self._requests_cache = {}
        self._renewal_cache = {}
        # Cached gspread client — avoids re-authenticating on every API call
        self._gspread_client = None
        # Kind of the most recent failure (one of the strings returned by
        # _classify_sheets_error), or None if the last call succeeded. Callers
        # use this to render a specific flash message after a False/[]/None.
        self.last_error_kind = None
        self.last_error_message = ''
    
    def _get_gspread_client(self):
        """Return a cached gspread client, creating one if not yet initialized.

        The underlying HTTP session has an explicit socket timeout so a hung
        Google API call cannot block a request thread indefinitely.
        """
        if self._gspread_client is not None:
            return self._gspread_client
        import gspread
        from google.oauth2.service_account import Credentials
        from google.auth.transport.requests import AuthorizedSession
        scopes = ["https://www.googleapis.com/auth/spreadsheets"]
        creds = Credentials.from_service_account_file(
            self.config.get('GOOGLE_SHEETS_CREDENTIALS_FILE', self.credentials_file),
            scopes=scopes,
        )
        client = gspread.authorize(creds)
        # gspread uses self.session for HTTP. Subclass AuthorizedSession to apply
        # a default per-request timeout so every Sheets call has a bounded wait.
        try:
            class _TimeoutSession(AuthorizedSession):
                def request(self, method, url, **kwargs):
                    kwargs.setdefault('timeout', SHEETS_HTTP_TIMEOUT_SECONDS)
                    return super().request(method, url, **kwargs)
            client.session = _TimeoutSession(creds)
        except Exception:
            # Best-effort: if gspread internals change, fall back to retry budget.
            pass
        self._gspread_client = client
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

            self.last_error_kind = None
            self.last_error_message = ''
            logger.info("Instruments pushed to Google Sheets")
            return True
        except Exception as e:
            kind = _classify_sheets_error(e)
            self.last_error_kind = kind
            self.last_error_message = str(e)
            if kind == 'auth':
                self._gspread_client = None
            logger.error(f"Error pushing to Google Sheets ({kind}): {e}", exc_info=True)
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

            # Refuse to clobber a populated local CSV with an empty/header-only
            # remote sheet — that would silently destroy the entire inventory.
            # If someone genuinely wants to wipe local data, they can clear the
            # local file directly.
            if not all_values or len(all_values) <= 1:
                self.last_error_kind = 'not_found'
                self.last_error_message = (
                    f'Sheets backup contained {len(all_values)} row(s) — '
                    'refused to overwrite local CSV with empty data.'
                )
                logger.error(
                    f"pull_instruments aborted: remote sheet has {len(all_values)} rows "
                    "(would have wiped local data)"
                )
                return False

            with locked_file_path(self.instruments_csv):
                with open(self.instruments_csv, 'w', newline='', encoding='utf-8') as f:
                    writer = csv.writer(f)
                    writer.writerows(all_values)

            # The CSV was just rewritten under the model's feet; drop the cache
            # so the next read returns the restored rows instead of stale ones.
            if self.instrument_model is not None:
                try:
                    self.instrument_model._invalidate_cache()
                except Exception as cache_err:
                    logger.warning(f"Failed to invalidate instrument cache after pull: {cache_err}")

            self.last_error_kind = None
            self.last_error_message = ''
            logger.info(f"Instruments restored from Google Sheets ({len(all_values) - 1} row(s))")
            return True
        except Exception as e:
            kind = _classify_sheets_error(e)
            self.last_error_kind = kind
            self.last_error_message = str(e)
            if kind == 'auth':
                self._gspread_client = None
            logger.error(f"Error pulling from Google Sheets ({kind}): {e}", exc_info=True)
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

    def describe_last_error(self):
        """Return an admin-friendly description of the last failure, or '' if none."""
        kind = self.last_error_kind
        if not kind:
            return ''
        # If we have a precise inline message (e.g. the empty-sheet guard),
        # surface it directly so the admin sees what actually happened.
        if self.last_error_message and 'refused to overwrite' in self.last_error_message:
            return self.last_error_message
        suffixes = {
            'auth': 'Google credentials are invalid or expired — re-upload the service-account JSON.',
            'quota': 'Google API quota exceeded — please retry in a minute.',
            'not_found': 'Spreadsheet or worksheet was not found — check the IDs in config.',
            'network': 'Network error talking to Google — check connectivity and retry.',
            'unknown': 'Unexpected error talking to Google Sheets — see logs/errors.log.',
        }
        return suffixes.get(kind, suffixes['unknown'])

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
            self.last_error_kind = None
            self.last_error_message = ''
            return requests
        except Exception as e:
            kind = _classify_sheets_error(e)
            self.last_error_kind = kind
            self.last_error_message = str(e)
            if kind == 'auth':
                self._gspread_client = None
            logger.error(f"Error fetching checkout requests ({kind}): {e}", exc_info=True)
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
            self.last_error_kind = None
            self.last_error_message = ''
            return mapped
        except Exception as e:
            kind = _classify_sheets_error(e)
            self.last_error_kind = kind
            self.last_error_message = str(e)
            if kind == 'auth':
                self._gspread_client = None
            logger.error(f"Error fetching checkout row {row_number} ({kind}): {e}", exc_info=True)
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
        from app.utils.helpers import get_current_graduating_year, is_within_renewal_window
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
                submitted_email = mapped.get('student_email', '').strip().lower()
                submitted_id = mapped.get('student_id', '').strip()

                # Tri-state comparisons:
                # True  -> definite match
                # False -> definite mismatch
                # None  -> cannot compare because stored record is missing data
                email_match = None if not instrument_email else (submitted_email == instrument_email)
                id_match = None if not instrument_id else (submitted_id == instrument_id)
                grad_year   = instrument.get('grad_year', '')
                focus_year  = get_current_graduating_year(config)
                try:
                    is_senior = bool(grad_year) and int(grad_year) <= focus_year
                except (ValueError, TypeError):
                    is_senior = False

                # Renewal acceptance window: reject submissions outside the
                # configured month-window before the instrument's due date.
                # Skipped when the instrument is missing or has no due_date —
                # those cases are handled by the existing not-checked-out logic.
                window_ok = True
                window_reason = None
                instrument_due_date = instrument.get('due_date', '') if instrument else ''
                submission_timestamp = mapped.get('timestamp', '')
                if instrument_due_date and submission_timestamp:
                    window_ok, window_reason = is_within_renewal_window(
                        submission_timestamp, instrument_due_date, config
                    )

                requests.append({
                    'row_number': idx,
                    'status': status,
                    **mapped,
                    'type': 'renewal',
                    'student_name': instrument.get('student_name', ''),
                    # Renewal forms typically don't re-ask grad year; fall back to
                    # the instrument record so the UI can still show it.
                    'grad_year': mapped.get('grad_year') or grad_year or '',
                    'instrument_brand': instrument.get('brand', 'N/A'),
                    'instrument_type': instrument.get('instrument_type', 'N/A'),
                    'instrument_condition': instrument.get('condition', 'N/A'),
                    'instrument_images': instrument.get('images', ''),
                    'instrument_uuid': instrument.get('uuid', ''),
                    'instrument_due_date': instrument_due_date,
                    'instrument_found': bool(instrument),
                    'email_match': email_match,
                    'id_match': id_match,
                    'is_senior': is_senior,
                    'window_ok': window_ok,
                    'window_reason': window_reason,
                })

            if use_cache:
                cache_key = f"renewal_requests_{include_processed}"
                self._renewal_cache[cache_key] = (time.time(), requests)
            self.last_error_kind = None
            self.last_error_message = ''
            return requests
        except Exception as e:
            kind = _classify_sheets_error(e)
            self.last_error_kind = kind
            self.last_error_message = str(e)
            if kind == 'auth':
                self._gspread_client = None
            logger.error(f"Error fetching renewal requests ({kind}): {e}", exc_info=True)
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
            self.last_error_kind = None
            self.last_error_message = ''
            return mapped
        except Exception as e:
            kind = _classify_sheets_error(e)
            self.last_error_kind = kind
            self.last_error_message = str(e)
            if kind == 'auth':
                self._gspread_client = None
            logger.error(f"Error fetching renewal row {row_number} ({kind}): {e}", exc_info=True)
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
