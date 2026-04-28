"""Helper utilities for file handling, dropdowns, and common operations."""

import os
import csv
import json
import mimetypes
from datetime import datetime, date, timedelta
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

    Terms supported: school year, summer, both (and common variations, case-insensitive).
    Falls back to loan period if configuration is missing or invalid.
    """
    loan_days = config.get('CHECKOUT_LOAN_PERIOD_DAYS', 90)
    
    if not isinstance(checkout_dt, datetime):
        try:
            checkout_dt = datetime.fromisoformat(str(checkout_dt))
        except Exception:
            return (datetime.now().date() + timedelta(days=loan_days))

    start_mmdd, end_mmdd = _resolve_school_year_mmdd(config, grad_year)

    if not start_mmdd or not end_mmdd:
        return (checkout_dt + timedelta(days=loan_days)).date()

    today_date = checkout_dt.date()
    try:
        current_start, current_end = _school_year_bounds(today_date, start_mmdd, end_mmdd)
    except ValueError:
        return (checkout_dt + timedelta(days=loan_days)).date()

    # Calculate next cycle start/end for summer/both
    next_start_year = today_date.year
    try:
        next_start = date(next_start_year, start_mmdd[0], start_mmdd[1])
    except ValueError:
        return (checkout_dt + timedelta(days=loan_days)).date()
    if next_start <= today_date:
        try:
            next_start = date(next_start_year + 1, start_mmdd[0], start_mmdd[1])
        except ValueError:
            return (checkout_dt + timedelta(days=loan_days)).date()

    try:
        next_cycle_start, next_cycle_end = _school_year_bounds(next_start, start_mmdd, end_mmdd)
    except ValueError:
        return (checkout_dt + timedelta(days=loan_days)).date()

    # Normalize term - case insensitive and handle common variations
    term = (checkout_term or '').strip().lower().replace('-', ' ').replace('_', ' ')
    
    # Handle common term variations
    school_year_terms = ['school year', 'schoolyear', 'academic year', 'year', 'full year']
    summer_terms = ['summer', 'summer term', 'summer session']
    both_terms = ['both', 'full', 'extended', 'year plus summer', 'all year']
    
    if term in school_year_terms:
        return current_end
    if term in summer_terms:
        # Due at start of next school year
        return next_start
    if term in both_terms:
        # Keep through the following school year end
        return next_cycle_end

    # Fallback to loan period when term is unknown
    return (checkout_dt + timedelta(days=loan_days)).date()
