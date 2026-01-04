"""Helper utilities for file handling, dropdowns, and common operations."""

import os
import csv
import mimetypes
from datetime import datetime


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
