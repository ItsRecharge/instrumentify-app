"""Helper utilities for file handling, dropdowns, and common operations."""

import os
import csv
import json
import calendar
import mimetypes
from datetime import datetime, date
from flask import flash, current_app
from app.utils.cache import SimpleCache

# Global cache for dropdown values
_dropdown_cache = SimpleCache()


def push_to_sheets_if_enabled(reason='change'):
    """Run a Sheets backup if on_edit mode is on, and flash a warning if it fails.

    Centralizes the "save locally, then back up, then surface failure" pattern
    so admins always see a clear message instead of a silent green flash.
    """
    if not current_app.config.get('GOOGLE_SHEETS_ENABLED'):
        return True
    if current_app.config.get('GOOGLE_SHEETS_BACKUP_MODE') != 'on_edit':
        return True
    sheets = current_app.google_sheets
    if sheets.push_instruments():
        return True
    detail = sheets.describe_last_error() or 'See logs/errors.log for details.'
    flash(
        f'Saved locally, but Google Sheets backup failed after this {reason}. {detail}',
        'warning',
    )
    return False


def allowed_file(filename, allowed_extensions):
    """Check if file has allowed extension and is not hidden."""
    if not filename or filename.startswith('.'):
        return False
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in allowed_extensions


def validate_mime_type(file, validate_enabled=True):
    """Validate file is actually an image by checking file header bytes."""
    if not file:
        return False

    if not validate_enabled:
        return True
    
    # First check extension-based MIME type
    mime_type, _ = mimetypes.guess_type(getattr(file, 'filename', ''))
    if not mime_type or not mime_type.startswith('image/'):
        return False
    
    # Read file header to verify actual content (magic bytes)
    try:
        header = file.read(16)
    except Exception:
        return False
    finally:
        try:
            file.seek(0)  # Reset file pointer for later use
        except Exception:
            pass
        
    # Check common image magic bytes
    # JPEG: FF D8 FF
    # PNG: 89 50 4E 47 0D 0A 1A 0A
    # GIF: 47 49 46 38 (GIF8)
    # WebP: 52 49 46 46 ... 57 45 42 50
    # BMP: 42 4D
    if header[:3] == b'\xff\xd8\xff':  # JPEG
        return True
    if header[:8] == b'\x89PNG\r\n\x1a\n':  # PNG
        return True
    if header[:4] == b'GIF8':  # GIF
        return True
    if header[:4] == b'RIFF' and header[8:12] == b'WEBP':  # WebP
        return True
    if header[:2] == b'BM':  # BMP
        return True

    # Unverified content is rejected even if extension is image/*.
    return False


def get_dropdown_values(csv_file, deduplicate=True):
    """Get unique dropdown values from instruments CSV (cached for 2 minutes).
    
    Args:
        csv_file: Path to instruments CSV file
        deduplicate: If True, perform case-insensitive deduplication
    
    Returns:
        Tuple of (brands, types, conditions) as sorted lists
    """
    # Check cache first
    cache_key = f'dropdowns:{csv_file}:{deduplicate}'
    cached = _dropdown_cache.get(cache_key)
    if cached is not None:
        return cached
    
    if not os.path.exists(csv_file):
        return [], [], []
    
    brands_dict = {}
    types_dict = {}
    conditions_dict = {}
    
    try:
        with open(csv_file, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                if not row:
                    continue
                
                brand = row.get('brand', '').strip()
                instrument_type = row.get('instrument_type', '').strip()
                condition = row.get('condition', '').strip()
                
                if deduplicate:
                    # Case-insensitive deduplication (store lowercase key, original value)
                    if brand:
                        brands_dict[brand.lower()] = brand
                    if instrument_type:
                        types_dict[instrument_type.lower()] = instrument_type
                    if condition:
                        conditions_dict[condition.lower()] = condition
                else:
                    # Case-sensitive - use value as both key and value
                    if brand:
                        brands_dict[brand] = brand
                    if instrument_type:
                        types_dict[instrument_type] = instrument_type
                    if condition:
                        conditions_dict[condition] = condition
    
    except Exception as e:
        # Surface to errors.log so silent CSV-read failures (permission denied,
        # encoding issues) don't quietly leave the form's dropdowns empty.
        try:
            current_app.logger.error(f"Error reading dropdown values: {e}", exc_info=True)
        except RuntimeError:
            # No app context (e.g. CLI/tests) — fall back to print.
            print(f"Error reading dropdown values: {e}")
        return [], [], []
    
    result = (
        sorted(brands_dict.values()),
        sorted(types_dict.values()),
        sorted(conditions_dict.values())
    )
    
    # Cache for 2 minutes
    _dropdown_cache.set(cache_key, result, ttl=120)
    
    return result


def clear_dropdown_cache():
    """Clear the dropdown values cache (call after adding/editing instruments)."""
    _dropdown_cache.clear()


def format_datetime(date_string):
    """Convert ISO format string to datetime object."""
    try:
        return datetime.fromisoformat(date_string)
    except (ValueError, TypeError):
        return None


def csv_row_count(csv_file):
    """Count non-header rows in CSV file."""
    if not os.path.exists(csv_file):
        return 0
    
    try:
        with open(csv_file, 'r', encoding='utf-8') as f:
            return sum(1 for _ in csv.DictReader(f))
    except Exception:
        return 0


def _parse_mmdd(value):
    """Parse an MM-DD string into (month, day) ints or None."""
    if not value:
        return None
    try:
        parts = value.strip().split('-')
        if len(parts) != 2:
            return None
        month = int(parts[0])
        day = int(parts[1])
        if 1 <= month <= 12 and 1 <= day <= 31:
            return month, day
    except (ValueError, TypeError):
        return None
    return None


def _school_year_bounds(anchor_date, start_mmdd, end_mmdd):
    """Return (start_date, end_date) for the school year covering anchor_date."""
    start = date(anchor_date.year, start_mmdd[0], start_mmdd[1])
    end = date(anchor_date.year, end_mmdd[0], end_mmdd[1])

    wraps = end < start
    if wraps:
        # Year crosses calendar boundary (e.g., Aug -> Jun)
        if anchor_date >= start:
            end = date(anchor_date.year + 1, end_mmdd[0], end_mmdd[1])
        else:
            start = date(anchor_date.year - 1, start_mmdd[0], start_mmdd[1])
    else:
        # Same calendar year (rare for school years)
        # If anchor is before start, we're in the previous cycle
        if anchor_date < start:
            start = date(anchor_date.year - 1, start_mmdd[0], start_mmdd[1])
            end = date(anchor_date.year - 1, end_mmdd[0], end_mmdd[1])

    return start, end


def _cohort_overrides(config):
    """Return cohort override mapping from config dict or JSON string."""
    raw_value = config.get('SCHOOL_YEAR_COHORT_OVERRIDES', {})
    if isinstance(raw_value, dict):
        return raw_value
    if isinstance(raw_value, str) and raw_value.strip():
        try:
            parsed = json.loads(raw_value)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            return {}
    return {}


def _resolve_school_year_mmdd(config, grad_year=None):
    """Resolve school-year start/end MM-DD values with optional cohort override."""
    start_value = config.get('SCHOOL_YEAR_START_MM_DD')
    end_value = config.get('SCHOOL_YEAR_END_MM_DD')

    cohort_key = str(grad_year).strip() if grad_year is not None else ''
    if cohort_key:
        overrides = _cohort_overrides(config)
        cohort_override = overrides.get(cohort_key)
        if isinstance(cohort_override, dict):
            start_value = cohort_override.get('start_mm_dd', cohort_override.get('start', start_value))
            end_value = cohort_override.get('end_mm_dd', cohort_override.get('end', end_value))

    return _parse_mmdd(start_value), _parse_mmdd(end_value)


def get_current_graduating_year(config):
    """Return the graduating year for the current school term (year the current school year ends)."""
    start_mmdd, end_mmdd = _resolve_school_year_mmdd(config)
    if not start_mmdd or not end_mmdd:
        return datetime.now().year
    today = date.today()
    try:
        _, current_end = _school_year_bounds(today, start_mmdd, end_mmdd)
        return current_end.year
    except (ValueError, TypeError):
        return datetime.now().year


def get_term_due_dates(config, from_dt=None):
    """Return a dict mapping each standard term to its computed due date."""
    if from_dt is None:
        from_dt = datetime.now()
    return {
        'School Year': compute_due_date_for_term(from_dt, 'School Year', config),
        'Summer':      compute_due_date_for_term(from_dt, 'Summer',      config),
        'Both':        compute_due_date_for_term(from_dt, 'Both',        config),
    }


def compute_due_date_for_term(checkout_dt, checkout_term, config, grad_year=None):
    """Compute due date based on checkout term and configured school year boundaries.

    Terms: school year, summer, both (case-insensitive, common variations accepted).
    Missing or unrecognized terms are treated as 'school year'.
    """
    if not isinstance(checkout_dt, datetime):
        try:
            checkout_dt = datetime.fromisoformat(str(checkout_dt))
        except Exception:
            checkout_dt = datetime.now()

    start_mmdd, end_mmdd = _resolve_school_year_mmdd(config, grad_year)
    if not start_mmdd:
        start_mmdd = (8, 15)
    if not end_mmdd:
        end_mmdd = (6, 15)

    today_date = checkout_dt.date()
    _, current_end = _school_year_bounds(today_date, start_mmdd, end_mmdd)

    next_start_year = today_date.year
    next_start = date(next_start_year, start_mmdd[0], start_mmdd[1])
    if next_start <= today_date:
        next_start = date(next_start_year + 1, start_mmdd[0], start_mmdd[1])

    _, next_cycle_end = _school_year_bounds(next_start, start_mmdd, end_mmdd)

    term = (checkout_term or '').strip().lower().replace('-', ' ').replace('_', ' ')

    summer_terms = ['summer', 'summer term', 'summer session']
    both_terms = ['both', 'full', 'extended', 'year plus summer', 'all year']

    if term in summer_terms:
        return next_start
    if term in both_terms:
        return next_cycle_end

    return current_end


def _coerce_to_date(value):
    """Best-effort coercion of date/datetime/string input to a date object.

    Accepts ISO-format strings and the Google Forms timestamp format
    (M/D/YYYY H:MM:SS) so renewal-window checks can compare against either
    stored due dates or raw form submission timestamps.
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw).date()
    except (ValueError, TypeError):
        pass
    for fmt in ('%m/%d/%Y %H:%M:%S', '%m/%d/%Y', '%Y-%m-%d %H:%M:%S'):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def is_within_renewal_window(submission_dt, due_dt, config):
    """Decide whether a renewal request was submitted inside the acceptance window.

    Returns (True, None) when due_dt - RENEWAL_WINDOW_MONTHS_BEFORE_END <=
    submission_dt <= due_dt. Otherwise returns (False, reason) with reason in
    {'too_early', 'too_late'} so callers can pick the right rejection message.
    """
    months = config.get('RENEWAL_WINDOW_MONTHS_BEFORE_END', 2)
    try:
        months = int(months)
    except (ValueError, TypeError):
        months = 2
    if months < 1:
        months = 1

    submission_date = _coerce_to_date(submission_dt)
    due_date = _coerce_to_date(due_dt)
    if submission_date is None or due_date is None:
        return False, 'too_early'

    open_year = due_date.year
    open_month = due_date.month - months
    while open_month <= 0:
        open_month += 12
        open_year -= 1
    open_day = min(due_date.day, calendar.monthrange(open_year, open_month)[1])
    open_date = date(open_year, open_month, open_day)

    if submission_date < open_date:
        return False, 'too_early'
    if submission_date > due_date:
        return False, 'too_late'
    return True, None
