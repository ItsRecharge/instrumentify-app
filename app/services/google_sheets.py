"""Google Sheets integration service."""

import csv


class GoogleSheetsService:
    """Handle Google Sheets backup and Google Forms integration."""
    
    def __init__(self, config, instruments_csv):
        self.enabled = config.get('GOOGLE_SHEETS_ENABLED', False)
        self.credentials_file = config.get('GOOGLE_SHEETS_CREDENTIALS_FILE', '')
        self.backup_spreadsheet_id = config.get('GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID', '')
        self.backup_worksheet_name = config.get('GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME', '')
        self.forms_spreadsheet_id = config.get('GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID', '')
        self.forms_worksheet_name = config.get('GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME', '')
        self.instruments_csv = instruments_csv
    
    def push_instruments(self):
        """Push instruments CSV to Google Sheets backup."""
        if not self.enabled:
            return False
        
        try:
            import gspread
            from google.oauth2.service_account import Credentials
            
            scopes = ["https://www.googleapis.com/auth/spreadsheets"]
            creds = Credentials.from_service_account_file(self.credentials_file, scopes=scopes)
            client = gspread.authorize(creds)
            sheet = client.open_by_key(self.backup_spreadsheet_id)
            ws = sheet.worksheet(self.backup_worksheet_name)
            
            # Read CSV and convert to list of lists
            rows = []
            with open(self.instruments_csv, 'r', encoding='utf-8') as f:
                reader = csv.reader(f)
                rows = list(reader)
            
            # Clear and write
            ws.clear()
            if rows:
                ws.update('A1', rows)
            
            print("✓ Instruments pushed to Google Sheets")
            return True
        except Exception as e:
            print(f"✗ Error pushing to Google Sheets: {e}")
            return False
    
    def pull_instruments(self):
        """Pull instruments data from Google Sheets backup."""
        if not self.enabled:
            return False
        
        try:
            import gspread
            from google.oauth2.service_account import Credentials
            
            scopes = ["https://www.googleapis.com/auth/spreadsheets"]
            creds = Credentials.from_service_account_file(self.credentials_file, scopes=scopes)
            client = gspread.authorize(creds)
            sheet = client.open_by_key(self.backup_spreadsheet_id)
            ws = sheet.worksheet(self.backup_worksheet_name)
            
            # Get all values
            all_values = ws.get_all_values()
            
            # Write back to CSV
            with open(self.instruments_csv, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerows(all_values)
            
            print("✓ Instruments restored from Google Sheets")
            return True
        except Exception as e:
            print(f"✗ Error pulling from Google Sheets: {e}")
            return False
    
    def get_checkout_requests(self, instrument_model, include_processed=False):
        """
        Fetch checkout requests from Google Form responses sheet.
        
        Args:
            instrument_model: InstrumentModel instance for enrichment
            include_processed: Include already-processed requests
        
        Returns:
            List of request dictionaries
        """
        if not self.enabled:
            return []
        
        try:
            import gspread
            from google.oauth2.service_account import Credentials
            
            scopes = ["https://www.googleapis.com/auth/spreadsheets"]
            creds = Credentials.from_service_account_file(self.credentials_file, scopes=scopes)
            client = gspread.authorize(creds)
            sheet = client.open_by_key(self.forms_spreadsheet_id)
            ws = sheet.worksheet(self.forms_worksheet_name)
            
            all_values = ws.get_all_values()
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
            
            return requests
        except Exception as e:
            print(f"✗ Error fetching checkout requests: {e}")
            return []
    
    def get_single_request(self, row_number):
        """Fetch a single checkout request by row number."""
        if not self.enabled:
            return None
        
        try:
            import gspread
            from google.oauth2.service_account import Credentials
            
            scopes = ["https://www.googleapis.com/auth/spreadsheets"]
            creds = Credentials.from_service_account_file(self.credentials_file, scopes=scopes)
            client = gspread.authorize(creds)
            sheet = client.open_by_key(self.forms_spreadsheet_id)
            ws = sheet.worksheet(self.forms_worksheet_name)
            
            header = ws.row_values(1)
            row_values = ws.row_values(row_number)
            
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
