import os
import csv
import json
import calendar
import mimetypes
from datetime import datetime, date
from flask import flash, current_app
from app.utils.cache import SimpleCache

_dropdown_cache = SimpleCache()



def push_to_sheets_if_enabled(reason='change'):
    if not current_app.config.get('GOOGLE_SHEETS_ENABLED'):
        return True
    if current_app.config.get('GOOGLE_SHEETS_BACKUP_MODE') != 'on_edit':  # interval mode pushes on its own timer
        return True
    gs = current_app.google_sheets
    if gs.push_instruments():
        return True
    msg = gs.describe_last_error() or 'See logs/errors.log for details.'
    flash(
        f'Saved locally, but Google Sheets backup failed after this {reason}. {msg}',
        'warning',
    )
    return False


def allowed_file(filename, allowed_extensions):
    if not filename or filename.startswith('.'):
        return False
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in allowed_extensions


def validate_mime_type(file, validate_enabled=True):
    if not file:
        return False



    if not validate_enabled:
        return True


    mt, _ = mimetypes.guess_type(getattr(file, 'filename', ''))
    if not mt or not mt.startswith('image/'):
        return False

    try:
        hdr = file.read(16)
    except Exception:
        return False
    finally:
        try:
            file.seek(0)  # put it back or the save writes 0 bytes
        except Exception:
            pass
    if hdr[:3] == b'\xff\xd8\xff':
        return True
    if hdr[:8] == b'\x89PNG\r\n\x1a\n':
        return True
    if hdr[:4] == b'GIF8':
        return True
    if hdr[:4] == b'RIFF' and hdr[8:12] == b'WEBP':  # webp has riff in front
        return True
    if hdr[:2] == b'BM':  #bmp
        return True


    return False


def get_dropdown_values(csv_file, deduplicate=True):
    ck = f'dropdowns:{csv_file}:{deduplicate}'
    hit = _dropdown_cache.get(ck)
    if hit is not None:
        return hit


    if not os.path.exists(csv_file):
        return [], [], []

    brands = {}
    types = {}
    conds = {}

    try:
        with open(csv_file, 'r', encoding='utf-8') as f:
            rdr = csv.DictReader(f)
            for row in rdr:
                if not row:
                    continue

                brand = row.get('brand', '').strip()
                itype = row.get('instrument_type', '').strip()
                cond = row.get('condition', '').strip()

                if deduplicate:
                    if brand:
                        brands[brand.lower()] = brand  # last spelling wins
                    if itype:
                        types[itype.lower()] = itype
                    if cond:
                        conds[cond.lower()] = cond
                else:
                    if brand:
                        brands[brand] = brand
                    if itype:
                        types[itype] = itype
                    if cond:
                        conds[cond] = cond
    
    except Exception as e:
        try:
            current_app.logger.error(f"Error reading dropdown values: {e}", exc_info=True)
        except RuntimeError:
            print(f"Error reading dropdown values: {e}")
        return [], [], []

    res = (
        sorted(brands.values()),
        sorted(types.values()),
        sorted(conds.values())
    )

    _dropdown_cache.set(ck, res, ttl=120)  # _dropdown_cache.set(ck, res, ttl=60)


    return res


def clear_dropdown_cache():
    _dropdown_cache.clear()


def format_datetime(date_string):
    try:
        return datetime.fromisoformat(date_string)
    except (ValueError, TypeError):
        return None


def csv_row_count(csv_file):
    if not os.path.exists(csv_file):
        return 0

    try:
        with open(csv_file, 'r', encoding='utf-8') as f:
            return sum(1 for _ in csv.DictReader(f))
    except Exception:
        return 0


def _parse_mmdd(value):
    if not value:
        return None
    try:
        pts = value.strip().split('-')
        if len(pts) != 2:
            return None
        mm = int(pts[0])
        dd = int(pts[1])
        if 1 <= mm <= 12 and 1 <= dd <= 31:
            return mm, dd
    except (ValueError, TypeError):
        return None
    return None



def _school_year_bounds(anchor_date, start_mmdd, end_mmdd):
    start = date(anchor_date.year, start_mmdd[0], start_mmdd[1])
    end = date(anchor_date.year, end_mmdd[0], end_mmdd[1])


    crosses_yr = end < start  # aug to june crosses new years
    if crosses_yr:
        if anchor_date >= start:
            end = date(anchor_date.year + 1, end_mmdd[0], end_mmdd[1])
        else:
            start = date(anchor_date.year - 1, start_mmdd[0], start_mmdd[1])
    else:
        if anchor_date < start:
            start = date(anchor_date.year - 1, start_mmdd[0], start_mmdd[1])
            end = date(anchor_date.year - 1, end_mmdd[0], end_mmdd[1])

    return start, end


def _cohort_overrides(config):
    raw = config.get('SCHOOL_YEAR_COHORT_OVERRIDES', {})
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
        except Exception:
            return {}
    return {}


def _resolve_school_year_mmdd(config, grad_year=None):
    start_v = config.get('SCHOOL_YEAR_START_MM_DD')

    end_v = config.get('SCHOOL_YEAR_END_MM_DD')

    ck = str(grad_year).strip() if grad_year is not None else ''
    if ck:
        ovr = _cohort_overrides(config)
        o = ovr.get(ck)
        if isinstance(o, dict):
            start_v = o.get('start_mm_dd', o.get('start', start_v))  # old configs used start/end
            end_v = o.get('end_mm_dd', o.get('end', end_v))

    return _parse_mmdd(start_v), _parse_mmdd(end_v)



def get_current_graduating_year(config):
    start_mmdd, end_mmdd = _resolve_school_year_mmdd(config)
    if not start_mmdd or not end_mmdd:
        return datetime.now().year
    today = date.today()
    try:
        _, cur_end = _school_year_bounds(today, start_mmdd, end_mmdd)
        return cur_end.year
    except (ValueError, TypeError):
        return datetime.now().year


def get_term_due_dates(config, from_dt=None):
    if from_dt is None:
        from_dt = datetime.now()
    return {
        'School Year': compute_due_date_for_term(from_dt, 'School Year', config),
        'Summer':      compute_due_date_for_term(from_dt, 'Summer',      config),
        'Both':        compute_due_date_for_term(from_dt, 'Both',        config),
    }


def compute_due_date_for_term(checkout_dt, checkout_term, config, grad_year=None):
    if not isinstance(checkout_dt, datetime):
        try:
            checkout_dt = datetime.fromisoformat(str(checkout_dt))
        except Exception:
            checkout_dt = datetime.now()

    start_mmdd, end_mmdd = _resolve_school_year_mmdd(config, grad_year)
    if not start_mmdd:
        start_mmdd = (8, 15)  #default aug 15 to jun 15
    if not end_mmdd:
        end_mmdd = (6, 15)


    today = checkout_dt.date()
    _, cur_end = _school_year_bounds(today, start_mmdd, end_mmdd)

    yr = today.year
    nxt_start = date(yr, start_mmdd[0], start_mmdd[1])
    if nxt_start <= today:
        nxt_start = date(yr + 1, start_mmdd[0], start_mmdd[1])

    _, nxt_end = _school_year_bounds(nxt_start, start_mmdd, end_mmdd)

    term = (checkout_term or '').strip().lower().replace('-', ' ').replace('_', ' ')

    summer = ['summer', 'summer term', 'summer session']
    both = ['both', 'full', 'extended', 'year plus summer', 'all year']


    if term in summer:  # summer = due when the next year starts
        return nxt_start
    if term in both:
        return nxt_end

    return cur_end


def _coerce_to_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    txt = str(value).strip()
    if not txt:
        return None
    try:
        return datetime.fromisoformat(txt).date()
    except (ValueError, TypeError):
        pass
    for fmt in ('%m/%d/%Y %H:%M:%S', '%m/%d/%Y', '%Y-%m-%d %H:%M:%S'):
        try:
            return datetime.strptime(txt, fmt).date()
        except ValueError:
            continue
    return None


def is_within_renewal_window(submission_dt, due_dt, config):
    months = config.get('RENEWAL_WINDOW_MONTHS_BEFORE_END', 2)
    try:
        months = int(months)
    except (ValueError, TypeError):
        months = 2
    if months < 1:  # if months < 0:
        months = 1

    sub = _coerce_to_date(submission_dt)
    due = _coerce_to_date(due_dt)
    if sub is None or due is None:
        return False, 'too_early'

    oy = due.year
    om = due.month - months
    while om <= 0:  # wrap back into last year
        om += 12
        oy -= 1
    od = min(due.day, calendar.monthrange(oy, om)[1])  # so mar 31 minus a month doesnt blow up on feb
    opens = date(oy, om, od)


    if sub < opens:
        return False, 'too_early'
    if sub > due:
        return False, 'too_late'
    return True, None
