"""
External Integrations Configuration Module - QUICKSTART EXAMPLE

Settings for Google Sheets and Email notifications.
Both features disabled by default - enable when ready.

Sensitive values (SMTP password, service-account path) can be overridden by
environment variables at startup — see app.py. Keep each assignment on a
single line so the admin settings page can round-trip them via regex.
"""

# ============================================
# GOOGLE SHEETS INTEGRATION
# ============================================
# Set to True after setting up Google Sheets credentials
GOOGLE_SHEETS_ENABLED = False

# Google Sheets backup configuration
# Instructions: https://github.com/your-repo/wiki/Google-Sheets-Setup
GOOGLE_SHEETS_CREDENTIALS_FILE = '/path/to/google_ServiceAccount/credentials.json'
GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID = 'your-spreadsheet-id-here'
GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME = 'data'

# Backup mode: 'on_edit', 'timer', or 'manual'
GOOGLE_SHEETS_BACKUP_MODE = 'on_edit'  # Recommended for real-time backup
GOOGLE_SHEETS_BACKUP_INTERVAL = 300  # 5 minutes (only for 'timer' mode)

# Google Form checkout responses
GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID = GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID
GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME = 'Form Responses'

# Automatic background refresh of checkout requests from Google Forms
CHECKOUT_REQUESTS_AUTO_REFRESH_ENABLED = True
CHECKOUT_REQUESTS_REFRESH_INTERVAL = 30  # seconds

# Google Form renewal requests (same spreadsheet, different worksheet)
GOOGLE_FORMS_RENEWAL_WORKSHEET_NAME = 'Form Responses 2'

# Automatic background refresh and auto-processing of renewal requests
RENEWAL_REQUESTS_AUTO_REFRESH_ENABLED = True
RENEWAL_REQUESTS_REFRESH_INTERVAL = 60  # seconds

# ============================================
# INTELLIGENT STORAGE MANAGEMENT
# ============================================
# Automatically manages image storage between local server and Google Drive
# to optimize limited cloud storage (15GB) while maintaining image quality

STORAGE_MANAGEMENT_ENABLED = True

# Storage thresholds and limits
GOOGLE_DRIVE_STORAGE_LIMIT_GB = 15  # Total storage in GB; set to 0 for Unlimited (e.g. Google Workspace)
GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT = 80  # Warn when 80% full
LOCAL_STORAGE_WARNING_THRESHOLD_GB = 5  # Warn when local has less than 5GB free

# Image storage strategy
# Determines what percentage of images should be kept full-resolution on cloud vs compressed locally
CLOUD_STORAGE_PRIORITY_PERCENT = 30  # Keep 30% of images full-res on cloud (newest/most important)
LOCAL_COMPRESSION_QUALITY = 85  # JPEG quality for local compressed images (1-100)
LOCAL_COMPRESSION_MAX_WIDTH = 1920  # Max width in pixels for local images
LOCAL_COMPRESSION_MAX_HEIGHT = 1080  # Max height in pixels for local images

# Image age priority (days)
# Images newer than this will be prioritized for full-resolution cloud storage
PRIORITY_IMAGE_AGE_DAYS = 365  # Keep images from last year at full resolution

# Automatic cleanup
AUTO_CLEANUP_ENABLED = True  # Automatically remove old cloud images when storage is low
AUTO_CLEANUP_THRESHOLD_PERCENT = 90  # Start cleanup when Drive is 90% full
MIN_IMAGE_RETENTION_DAYS = 180  # Always keep images for at least 6 months

# Storage rebalancing
# Periodically check and rebalance storage between cloud and local
AUTO_REBALANCE_ENABLED = True
REBALANCE_CHECK_INTERVAL_HOURS = 24  # Check daily

# ============================================
# EMAIL NOTIFICATIONS
# ============================================
# Set to True after configuring email settings below
EMAIL_ENABLED = False

# Gmail SMTP settings
# Instructions: https://support.google.com/accounts/answer/185833
EMAIL_HOST = 'smtp.gmail.com'
EMAIL_PORT = 587
EMAIL_ADDRESS = 'your-email@gmail.com'
EMAIL_PASSWORD = 'your-16-char-app-password'

# Admin notification mode: 'daily_summary' (one email per day) or 'per_request' (every request)
EMAIL_ADMIN_NOTIFICATION_MODE = 'daily_summary'
# Local send time for the daily summary (24h clock). Used only when mode = 'daily_summary'.
EMAIL_DAILY_SUMMARY_HOUR = 18

# ============================================
# RENEWAL & EXPIRATION REMINDERS
# ============================================
# Automatic renewal approval for verified non-senior students
RENEWAL_AUTO_APPROVAL_ENABLED = True

# Days before expiration to send renewal reminder email
RENEWAL_REMINDER_DAYS_BEFORE = 7

# Send renewal reminder emails to students before checkout expires
RENEWAL_REMINDERS_ENABLED = True

# Student-facing form URLs shown as buttons in denial/rejection emails
# Leave blank to omit buttons from emails
STUDENT_CHECKOUT_FORM_URL = ''   # Google Form URL for new checkout requests
STUDENT_RENEWAL_FORM_URL  = ''   # Google Form URL for renewal requests
