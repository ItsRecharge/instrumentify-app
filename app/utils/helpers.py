"""Helper utilities for file handling, dropdowns, and common operations."""

import os
import csv
import mimetypes
from datetime import datetime, date, timedelta


def allowed_file(filename, allowed_extensions):
    """Check if file has allowed extension and is not hidden."""
    if not filename or filename.startswith('.'):
        return False
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in allowed_extensions


def validate_mime_type(file, validate_enabled=True):
    """Validate file is actually an image."""
    if not validate_enabled or not file:
        return validate_enabled and file is not None
    
    mime_type, _ = mimetypes.guess_type(file.filename)
    return mime_type and mime_type.startswith('image/')


def get_dropdown_values(csv_file, deduplicate=True):
    """
    Get unique dropdown values from instruments CSV.
    
    Args:
        csv_file: Path to instruments CSV file
        deduplicate: If True, perform case-insensitive deduplication
    
    Returns:
        Tuple of (brands, types, conditions) as sorted lists
    """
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
        print(f"Error reading dropdown values: {e}")
        return [], [], []
    
    return (
        sorted(brands_dict.values()),
        sorted(types_dict.values()),
        sorted(conditions_dict.values())
    )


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
        if anchor_date < start:
            start = date(anchor_date.year - 1, start_mmdd[0], start_mmdd[1])

    return start, end


def compute_due_date_for_term(checkout_dt, checkout_term, config):
    """Compute due date based on checkout term and configured school year boundaries.

    Terms supported: school year, summer, both. Falls back to loan period if
    configuration is missing or invalid.
    """
    loan_days = config.get('CHECKOUT_LOAN_PERIOD_DAYS', 90)
    term = (checkout_term or '').strip().lower()
    if not isinstance(checkout_dt, datetime):
        try:
            checkout_dt = datetime.fromisoformat(str(checkout_dt))
        except Exception:
            return (datetime.now().date() + timedelta(days=loan_days))

    start_mmdd = _parse_mmdd(config.get('SCHOOL_YEAR_START_MM_DD'))
    end_mmdd = _parse_mmdd(config.get('SCHOOL_YEAR_END_MM_DD'))

    if not start_mmdd or not end_mmdd:
        return (checkout_dt + timedelta(days=loan_days)).date()

    today_date = checkout_dt.date()
    current_start, current_end = _school_year_bounds(today_date, start_mmdd, end_mmdd)

    # Calculate next cycle start/end for summer/both
    next_start_year = today_date.year
    next_start = date(next_start_year, start_mmdd[0], start_mmdd[1])
    if next_start <= today_date:
        next_start = date(next_start_year + 1, start_mmdd[0], start_mmdd[1])
    next_cycle_start, next_cycle_end = _school_year_bounds(next_start, start_mmdd, end_mmdd)

    if term == 'school year':
        return current_end
    if term == 'summer':
        # Due at start of next school year
        return next_start
    if term == 'both':
        # Keep through the following school year end
        return next_cycle_end

    # Fallback to loan period when term is unknown
    return (checkout_dt + timedelta(days=loan_days)).date()
