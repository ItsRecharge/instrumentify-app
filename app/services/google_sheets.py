import csv
import logging
import random
import time
from app.utils.file_ops import locked_file_path

logger = logging.getLogger(__name__)


def _classify_sheets_error(exc):
    msg = str(exc).lower()
    if 'invalid_grant' in msg or '401' in msg or 'unauthorized' in msg or 'permission' in msg:  # string matching the error, gspread doesnt give codes
        return 'auth'
    if '429' in msg or 'quota' in msg or 'rate' in msg:
        return 'quota'
    if '404' in msg or 'not found' in msg or 'worksheetnotfound' in msg or 'spreadsheetnotfound' in msg:
        return 'not_found'
    if 'timeout' in msg or 'connection' in msg or 'network' in msg or '503' in msg or '500' in msg:
        return 'network'
    return 'unknown'


SHEETS_HTTP_TIMEOUT_SECONDS = 30
SHEETS_RETRY_TOTAL_BUDGET_SECONDS = 15  # dont retry past this or the page times out


def _sheets_retry(func, max_attempts=3, base_delay=1.0):
    last_err = None
    t0 = time.monotonic()
    for attempt in range(max_attempts):
        try:
            return func()
        except Exception as e:
            es = str(e)
            can_retry = (
                '429' in es
                or '500' in es
                or '503' in es
                or 'quota' in es.lower()
                or 'rate' in es.lower()
                or 'timeout' in es.lower()
                or 'service unavailable' in es.lower()
            )
            spent = time.monotonic() - t0
            if can_retry and attempt < max_attempts - 1 and spent < SHEETS_RETRY_TOTAL_BUDGET_SECONDS:
                wait = base_delay * (2 ** attempt) + random.uniform(0, 0.5)
                left = SHEETS_RETRY_TOTAL_BUDGET_SECONDS - spent
                if wait > left:  #dont sleep past the budget
                    wait = max(0.0, left)
                time.sleep(wait)
                last_err = e
                continue
            raise
    if last_err:
        raise last_err


class GoogleSheetsService:
    def __init__(self, config, instruments_csv, instrument_model=None):
        self.config = config
        self.credentials_file = config.get('GOOGLE_SHEETS_CREDENTIALS_FILE', '')
        self.backup_spreadsheet_id = config.get('GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID', '')
        self.backup_worksheet_name = config.get('GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME', '')
        self.forms_spreadsheet_id = config.get('GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID', '')
        self.forms_worksheet_name = config.get('GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME', '')
        self.instruments_csv = instruments_csv
        self.instrument_model = instrument_model
        self._requests_cache = {}
        self._renewal_cache = {}
        self._gspread_client = None
        self.last_error_kind = None
        self.last_error_message = ''


    def _get_gspread_client(self):
        if self._gspread_client is not None:
            return self._gspread_client
        import gspread
        from google.oauth2.service_account import Credentials
        from google.auth.transport.requests import AuthorizedSession
        scope_lst = ["https://www.googleapis.com/auth/spreadsheets"]
        cr = Credentials.from_service_account_file(
            self.config.get('GOOGLE_SHEETS_CREDENTIALS_FILE', self.credentials_file),
            scopes=scope_lst,
        )
        gc = gspread.authorize(cr)
        try:
            class _TimeoutSession(AuthorizedSession):
                def request(self, method, url, **kwargs):
                    kwargs.setdefault('timeout', SHEETS_HTTP_TIMEOUT_SECONDS)  # gspread has no timeout by default, requests can hang forever
                    return super().request(method, url, **kwargs)
            gc.session = _TimeoutSession(cr)  # hacky but works
        except Exception:
            pass
        self._gspread_client = gc
        return self._gspread_client

    def push_instruments(self):
        cfg = self.config
        if not cfg.get('GOOGLE_SHEETS_ENABLED', False):
            return False

        try:
            gc = self._get_gspread_client()

            def _open():
                sh = gc.open_by_key(cfg.get('GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID', self.backup_spreadsheet_id))
                return sh.worksheet(cfg.get('GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME', self.backup_worksheet_name))


            wks = _sheets_retry(_open)

            data_rows = []
            with locked_file_path(self.instruments_csv):
                with open(self.instruments_csv, 'r', encoding='utf-8') as f:
                    rdr = csv.reader(f)
                    data_rows = list(rdr)

            _sheets_retry(wks.clear)  # clear first or old rows stick around at the bottom
            if data_rows:
                _sheets_retry(lambda: wks.update('A1', data_rows))  # _sheets_retry(lambda: wks.update(data_rows))


            self.last_error_kind = None
            self.last_error_message = ''
            logger.info("Instruments pushed to Google Sheets")
            return True
        except Exception as e:
            k = _classify_sheets_error(e)
            self.last_error_kind = k
            self.last_error_message = str(e)
            if k == 'auth':
                self._gspread_client = None

            logger.error(f"Error pushing to Google Sheets ({k}): {e}", exc_info=True)
            return False

    def pull_instruments(self):
        cfg = self.config
        if not cfg.get('GOOGLE_SHEETS_ENABLED', False):
            return False

        try:
            gc = self._get_gspread_client()


            def _open():
                sh = gc.open_by_key(cfg.get('GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID', self.backup_spreadsheet_id))
                return sh.worksheet(cfg.get('GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME', self.backup_worksheet_name))

            wks = _sheets_retry(_open)
            vals = _sheets_retry(wks.get_all_values)

            if not vals or len(vals) <= 1:  # header only = something went wrong, dont wipe the csv
                self.last_error_kind = 'not_found'

                self.last_error_message = (
                    f'Sheets backup contained {len(vals)} row(s) — '
                    'refused to overwrite local CSV with empty data.'
                )
                logger.error(
                    f"pull_instruments aborted: remote sheet has {len(vals)} rows "
                    "(would have wiped local data)"
                )
                return False

            with locked_file_path(self.instruments_csv):
                with open(self.instruments_csv, 'w', newline='', encoding='utf-8') as f:
                    w = csv.writer(f)
                    w.writerows(vals)

            if self.instrument_model is not None:
                try:
                    self.instrument_model._invalidate_cache()  #private but whatever
                except Exception as ce:
                    logger.warning(f"Failed to invalidate instrument cache after pull: {ce}")

            self.last_error_kind = None
            self.last_error_message = ''
            logger.info(f"Instruments restored from Google Sheets ({len(vals) - 1} row(s))")
            return True
        except Exception as e:
            k = _classify_sheets_error(e)
            self.last_error_kind = k
            self.last_error_message = str(e)
            if k == 'auth':
                self._gspread_client = None
            logger.error(f"Error pulling from Google Sheets ({k}): {e}", exc_info=True)
            return False

    def _get_cached_requests(self, include_processed, ttl_seconds):
        ck = f"requests_{include_processed}"
        hit = self._requests_cache.get(ck)
        if not hit:
            return None
        when, payload = hit
        if time.time() - when <= ttl_seconds:  # if time.time() - when < ttl_seconds:
            return payload
        return None


    def invalidate_requests_cache(self):
        self._requests_cache = {}


    def describe_last_error(self):
        k = self.last_error_kind
        if not k:
            return ''
        if self.last_error_message and 'refused to overwrite' in self.last_error_message:  # already a good message, just show it
            return self.last_error_message
        msgs = {
            'auth': 'Google credentials are invalid or expired — re-upload the service-account JSON.',
            'quota': 'Google API quota exceeded — please retry in a minute.',
            'not_found': 'Spreadsheet or worksheet was not found — check the IDs in config.',
            'network': 'Network error talking to Google — check connectivity and retry.',
            'unknown': 'Unexpected error talking to Google Sheets — see logs/errors.log.',
        }
        return msgs.get(k, msgs['unknown'])

    def get_checkout_requests(self, instrument_model, include_processed=False, use_cache=True, cache_ttl=60):
        cfg = self.config
        if not cfg.get('GOOGLE_SHEETS_ENABLED', False):
            return []

        if use_cache:
            hit = self._get_cached_requests(include_processed, cache_ttl)
            if hit is not None:
                return hit

        try:
            gc = self._get_gspread_client()

            def _open_forms():
                sh = gc.open_by_key(cfg.get('GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID', self.forms_spreadsheet_id))
                return sh.worksheet(cfg.get('GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME', self.forms_worksheet_name))

            wks = _sheets_retry(_open_forms)
            vals = _sheets_retry(wks.get_all_values)
            if not vals:
                return []

            hdr = vals[0]


            instr_lst = instrument_model.get_all()
            by_uuid = {i.get('uuid'): i for i in instr_lst}
            
            from app.models.checkout import CheckoutRequestTracker
            import os
            
            co_csv = os.path.join(os.path.dirname(self.instruments_csv), 'checkout_requests.csv')
            trk = CheckoutRequestTracker(co_csv)
            sts = trk.get_all_statuses()

            reqs = []
            for idx, row in enumerate(vals[1:], start=2):
                m = self._map_checkout_fields(hdr, row)
                st = sts.get(idx, {}).get('status', 'pending')

                if not include_processed and st != 'pending':
                    continue

                uid = m.get('uuid', '')
                inst = by_uuid.get(uid, {})

                reqs.append({
                    'row_number': idx,
                    'status': st,
                    **m,
                    'instrument_brand': inst.get('brand', 'N/A'),
                    'instrument_type': inst.get('instrument_type', 'N/A'),
                    'instrument_condition': inst.get('condition', 'N/A'),
                    'instrument_images': inst.get('images', ''),
                    'instrument_uuid': inst.get('uuid', ''),
                    'instrument_found': bool(inst),
                })


            if use_cache:
                ck = f"requests_{include_processed}"
                self._requests_cache[ck] = (time.time(), reqs)  # cache it, the sheets api is slow
            self.last_error_kind = None
            self.last_error_message = ''
            return reqs
        except Exception as e:
            k = _classify_sheets_error(e)
            self.last_error_kind = k
            self.last_error_message = str(e)
            if k == 'auth':
                self._gspread_client = None
            logger.error(f"Error fetching checkout requests ({k}): {e}", exc_info=True)
            return []

    def get_single_request(self, row_number):
        cfg = self.config
        if not cfg.get('GOOGLE_SHEETS_ENABLED', False):
            return None


        try:
            gc = self._get_gspread_client()


            def _open_forms():
                sh = gc.open_by_key(cfg.get('GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID', self.forms_spreadsheet_id))
                return sh.worksheet(cfg.get('GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME', self.forms_worksheet_name))

            wks = _sheets_retry(_open_forms)
            hdr = _sheets_retry(lambda: wks.row_values(1))
            rvals = _sheets_retry(lambda: wks.row_values(row_number))

            if not rvals:
                return None

            m = self._map_checkout_fields(hdr, rvals)  # row 1 is the header so row_number lines up w the sheet
            
            from app.models.checkout import CheckoutRequestTracker
            import os
            
            co_csv = os.path.join(os.path.dirname(self.instruments_csv), 'checkout_requests.csv')
            trk = CheckoutRequestTracker(co_csv)
            sts = trk.get_all_statuses()

            m['status'] = sts.get(row_number, {}).get('status', 'pending')
            m['row_number'] = row_number

            self.last_error_kind = None
            self.last_error_message = ''
            return m
        except Exception as e:
            k = _classify_sheets_error(e)
            self.last_error_kind = k
            self.last_error_message = str(e)
            if k == 'auth':
                self._gspread_client = None
            logger.error(f"Error fetching checkout row {row_number} ({k}): {e}", exc_info=True)
            return None

    def _map_checkout_fields(self, header, row_values):
        hmap = {header[i].strip().lower(): i for i in range(len(header))}

        def pick(*keys):
            for key in keys:
                j = hmap.get(key.lower())
                if j is not None and j < len(row_values):
                    return row_values[j].strip()
            return ''

        imgs = pick(
            'condition images',
            'instrument condition images',  # older form wording
            'images',
            'photos',
            'attachments',
            'upload'
        )

        if not imgs:
            for i in range(len(row_values) - 1, -1, -1):
                v = row_values[i].strip() if i < len(row_values) else ''
                if 'drive.google.com' in v.lower():
                    imgs = v
                    break

        return {
            'timestamp': pick('timestamp'),
            'uuid': pick('instrument uuid (barcode)', 'instrument uuid', 'barcode', 'uuid'),
            'student_name': pick('full name', 'student name', 'name'),
            'student_email': pick('email address', 'email', 'student email'),
            'student_id': pick('student id number', 'student id', 'id'),
            'grad_year': pick('student year of graduation (full year)', 'graduation year', 'grad year', 'graduation'),  # whatever the form question is called
            'checkout_term': pick('checkout term', 'term', 'checkout period'),
            'condition_images': imgs,
        }

    def invalidate_renewal_cache(self):
        self._renewal_cache = {}

    def get_renewal_requests(self, instrument_model, include_processed=False, use_cache=True, cache_ttl=60):
        from app.utils.helpers import get_current_graduating_year, is_within_renewal_window  #lazy import
        cfg = self.config
        if not cfg.get('GOOGLE_SHEETS_ENABLED', False):
            return []

        if use_cache:
            ck = f"renewal_requests_{include_processed}"
            hit = self._renewal_cache.get(ck)
            if hit:
                when, payload = hit
                if time.time() - when <= cache_ttl:
                    return payload


        try:
            gc = self._get_gspread_client()

            def _open_renewal():
                sh = gc.open_by_key(cfg.get('GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID', self.forms_spreadsheet_id))
                return sh.worksheet(cfg.get('GOOGLE_FORMS_RENEWAL_WORKSHEET_NAME', 'Form Responses 2'))


            wks = _sheets_retry(_open_renewal)
            vals = _sheets_retry(wks.get_all_values)
            if not vals:
                return []

            hdr = vals[0]

            instr_lst = instrument_model.get_all()
            by_uuid = {i.get('uuid'): i for i in instr_lst}

            from app.models.checkout import RenewalRequestTracker
            import os

            ren_csv = os.path.join(
                os.path.dirname(self.instruments_csv),
                os.path.basename(cfg.get('RENEWAL_REQUESTS_CSV_FILENAME', 'data/renewal_requests.csv'))
            )
            trk = RenewalRequestTracker(ren_csv)
            sts = trk.get_all_statuses()

            reqs = []
            for idx, row in enumerate(vals[1:], start=2):
                m = self._map_renewal_fields(hdr, row)
                st = sts.get(idx, {}).get('status', 'pending')

                if not include_processed and st != 'pending':
                    continue


                uid = m.get('uuid', '')
                inst = by_uuid.get(uid, {})



                inst_email = (inst.get('student_email') or '').strip().lower()
                inst_id    = (inst.get('student_id') or '').strip()
                sub_email = m.get('student_email', '').strip().lower()
                sub_id = m.get('student_id', '').strip()

                email_match = None if not inst_email else (sub_email == inst_email)  # none = nothing on file to compare
                id_match = None if not inst_id else (sub_id == inst_id)
                grad_year   = inst.get('grad_year', '')
                senior_yr  = get_current_graduating_year(cfg)
                try:
                    is_senior = bool(grad_year) and int(grad_year) <= senior_yr  # seniors cant renew past graduation
                except (ValueError, TypeError):
                    is_senior = False

                in_window = True
                why = None
                due = inst.get('due_date', '') if inst else ''
                sub_ts = m.get('timestamp', '')
                if due and sub_ts:
                    in_window, why = is_within_renewal_window(  # renewals only open the last couple months
                        sub_ts, due, cfg
                    )

                reqs.append({
                    'row_number': idx,
                    'status': st,
                    **m,
                    'type': 'renewal',
                    'student_name': inst.get('student_name', ''),  # renewal form doesnt ask for the name
                    'grad_year': m.get('grad_year') or grad_year or '',
                    'instrument_brand': inst.get('brand', 'N/A'),
                    'instrument_type': inst.get('instrument_type', 'N/A'),
                    'instrument_condition': inst.get('condition', 'N/A'),
                    'instrument_images': inst.get('images', ''),
                    'instrument_uuid': inst.get('uuid', ''),
                    'instrument_due_date': due,
                    'instrument_found': bool(inst),
                    'email_match': email_match,
                    'id_match': id_match,
                    'is_senior': is_senior,
                    'window_ok': in_window,
                    'window_reason': why,
                })

            if use_cache:
                ck = f"renewal_requests_{include_processed}"
                self._renewal_cache[ck] = (time.time(), reqs)
            self.last_error_kind = None
            self.last_error_message = ''
            return reqs
        except Exception as e:
            k = _classify_sheets_error(e)
            self.last_error_kind = k
            self.last_error_message = str(e)
            if k == 'auth':
                self._gspread_client = None
            logger.error(f"Error fetching renewal requests ({k}): {e}", exc_info=True)
            return []

    def get_single_renewal_request(self, row_number):
        cfg = self.config
        if not cfg.get('GOOGLE_SHEETS_ENABLED', False):
            return None


        try:
            gc = self._get_gspread_client()


            def _open_renewal():
                sh = gc.open_by_key(cfg.get('GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID', self.forms_spreadsheet_id))
                return sh.worksheet(cfg.get('GOOGLE_FORMS_RENEWAL_WORKSHEET_NAME', 'Form Responses 2'))


            wks = _sheets_retry(_open_renewal)
            hdr = _sheets_retry(lambda: wks.row_values(1))
            rvals = _sheets_retry(lambda: wks.row_values(row_number))

            if not rvals:
                return None

            m = self._map_renewal_fields(hdr, rvals)

            from app.models.checkout import RenewalRequestTracker
            import os

            ren_csv = os.path.join(
                os.path.dirname(self.instruments_csv),
                os.path.basename(cfg.get('RENEWAL_REQUESTS_CSV_FILENAME', 'data/renewal_requests.csv'))
            )
            trk = RenewalRequestTracker(ren_csv)
            sts = trk.get_all_statuses()

            m['status'] = sts.get(row_number, {}).get('status', 'pending')
            m['row_number'] = row_number
            m['type'] = 'renewal'  #template needs this
            self.last_error_kind = None
            self.last_error_message = ''
            return m
        except Exception as e:
            k = _classify_sheets_error(e)
            self.last_error_kind = k
            self.last_error_message = str(e)
            if k == 'auth':
                self._gspread_client = None
            logger.error(f"Error fetching renewal row {row_number} ({k}): {e}", exc_info=True)
            return None

    def _map_renewal_fields(self, header, row_values):
        hmap = {header[i].strip().lower(): i for i in range(len(header))}

        def pick(*keys):
            for key in keys:
                j = hmap.get(key.lower())
                if j is not None and j < len(row_values):
                    return row_values[j].strip()
            return ''

        imgs = pick(
            'upload a video or 3-5 photos of the instrument condition',  # exact question text from the form
            'photos',
            'upload',
            'video',
            'images',
            'attachments',
        )


        if not imgs:
            for i in range(len(row_values) - 1, -1, -1):
                v = row_values[i].strip() if i < len(row_values) else ''
                if 'drive.google.com' in v.lower():
                    imgs = v
                    break

        return {
            'timestamp': pick('timestamp'),
            'uuid': pick('instrument uuid (barcode)', 'instrument uuid', 'barcode', 'uuid'),
            'student_email': pick('email address', 'email', 'student email'),
            'student_id': pick('student id number', 'student id', 'id'),
            'checkout_term': pick('new checkout term', 'checkout term', 'term', 'checkout period'),  # renewal form calls it new checkout term
            'condition_images': imgs,
        }
