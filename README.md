# Instrumentify

Website and live demo: **https://instrumentify.org** (the demo runs this very app inside the browser via Pyodide, on fictional data).


A Flask-based web application for managing music school instrument inventory, checkouts, and student requests with Google Sheets integration and email notifications.

## Quick Start

### Prerequisites
- Python 3.11+
- pip (Python package manager)

### Installation

1. **Clone and navigate to the directory:**
   ```bash
   cd /path/to/Instrumentify
   ```

2. **Create virtual environment:**
   ```bash
   python3.11 -m venv venv
   source venv/bin/activate  # Windows: venv\Scripts\activate
   ```

3. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
   
   **New Dependencies:**
   - `Pillow` - Image processing and compression
   - `requests` - Download files from Google Drive
   - `google-api-python-client` - Drive API access for storage monitoring

4. **Configure application:**
   ```bash
   cp -r config_example config
   ```
   
   Edit `config/config.py` and set:
   - `SECRET_KEY` - Generate with: `python -c 'import secrets; print(secrets.token_hex(32))'`
   - `ADMIN_EMAIL` - Your admin email
   - `ADMIN_PASSWORD` - Your admin password
   - `APP_NAME` - Your school/organization name
   
   **Modular Configuration Structure:**
   The application uses a modular config folder for better organization:
   - `config/config.py` - Main config (SECRET_KEY, admin credentials)
   - `config/config_server.py` - Server settings, file handling, CSV paths
   - `config/config_security.py` - Security features (rate limiting, passwords, etc.)
   - `config/config_integrations.py` - Google Sheets, Email notifications, Storage Management
   - `config/config_landing_page.py` - Landing page customization (logo, text, features)
   
   See the [Configuration](#configuration) section below for detailed customization options.

5. **Run the application:**
   ```bash
   python app.py
   ```
   
   Visit: http://127.0.0.1:5000

6. **Login and start using:**
   - Login with your `ADMIN_EMAIL` and `ADMIN_PASSWORD`
   - Generate signup codes for other users (👤 dropdown → "Generate Sign-Up Code")
   - Add instruments to your inventory

## Docker / TrueNAS Quick Start

### Pull and Run (local Docker)
```bash
docker run --rm -p 5000:5000 \
   -v /path/to/data:/app/data \
   -v /path/to/logs:/app/logs \
   -v /path/to/uploads:/app/static/uploads \
   -v /path/to/config:/app/config \
   -v /path/to/google_ServiceAccount:/app/google_ServiceAccount \
   ghcr.io/itsrecharge/instrumentify:latest
```

### TrueNAS SCALE (iX Apps)
- Repository: `ghcr.io/itsrecharge/instrumentify`
- Tag: `v1.0.1`
- Container Port: `5000`
- Host Port: choose a stable NodePort (example `30501`)
- Mount `/app/static/uploads` for uploads

#### Create folders (TrueNAS Shell)
```bash
mkdir -p /mnt/<POOL>/instrumentify/{data,logs,uploads,config,google_ServiceAccount}
```

If you are running `v1.0.1` or earlier and see `NameError: name 'SECRET_KEY' is not defined`,
create `/mnt/<POOL>/instrumentify/config/__init__.py` with:

```bash
cat > /mnt/<POOL>/instrumentify/config/__init__.py <<'PY'
from config.config import *
PY
```

This is fixed in `v1.0.2+`.

## Features Overview

### � Public Pages (Toggleable)
- **Landing Page** - Professional public-facing homepage with statistics and features
- **Features Page** - Dedicated page showcasing all system capabilities
- **Public Catalog** - Browse available instruments without login
- All public pages can be individually enabled/disabled in config

### �🎵 Core Features
- **Instrument Management** - Add, edit, delete, and search instruments with multiple images
- **User Authentication** - Secure login with signup code generation system
- **Auto-save** - Instrument notes save automatically every 2 seconds
- **Search & Filter** - Find instruments by UUID, brand, type, serial number, condition, or availability
- **Public Access** - Enable public pages for students to browse catalog (landing page, catalog, features page)
  - All toggleable in `config/config_landing_page.py`
### 🔐 Security (Toggleable)
- **Rate Limiting** - Brute force protection (5 attempts per 5 minutes)
- **Strong Passwords** - Enforced complexity (8+ chars, uppercase, lowercase, numbers)
- **XSS Protection** - Input sanitization in all templates
- **CSV Injection Protection** - Safe data exports
- **File Upload Security** - MIME type validation and size limits
- **Secure Sessions** - HttpOnly, Secure, and SameSite cookies

All security features can be toggled individually in `config.py`.

### 📊 Google Sheets Integration (Optional)
- **Automatic Backup** - Real-time, scheduled, or manual backups
- **Restore from Sheets** - Recover data from Google Sheets
- **Form Integration** - Process checkout requests from Google Forms with file uploads
- **Fast Checkout Requests** - Background auto-refresh keeps checkout requests up-to-date (configurable interval)

### 💾 Intelligent Storage Management (NEW!)
- **Hybrid Storage** - Automatically distributes images between Google Drive (full-res) and local server (compressed)
- **Smart Caching** - Downloads full-resolution from Drive, generates and caches compressed thumbnails locally
- **HEIC Support** - Handles iPhone image format (HEIC/HEIF) via pillow-heif
- **Form Integration** - Displays Google Form upload thumbnails in checkout requests and instrument history
- **Thumbnail Display** - Quick preview images with fallback to full-resolution on click
- **Dashboard Integration** - Storage metrics visible in admin panel

The system automatically processes images from Google Form uploads:
- **Form Uploads**: Images from Google Forms stored in Drive with links in spreadsheet
- **On-Demand Download**: First request downloads from Drive and compresses for thumbnail display
- **Local Caching**: Subsequent requests serve cached thumbnail (no Drive API calls)
- **First Visitor Optimized**: System lazy-loads, scales as needed

### 📧 Email Notifications (Optional)
- **Admin Alerts** - Beautiful HTML emails for new checkout requests with action button
- **Student Notifications** - Automatic approval/denial emails with styling
- **Gmail Support** - Works with Gmail app passwords

### 📋 Checkout Management
- **Request Processing** - Approve or deny student checkout requests with condition images
- **Image History Tracking** - View instrument condition over time with photos
- **Override Protection** - Warns if instrument already checked out
- **Complete History** - Audit trail of all actions with timestamps and images
- **Per-Instrument History** - View checkout history for any instrument with condition photos
- **Form Image Thumbnails** - Automatically download and compress images from Google Form uploads for thumbnail display
- **Auto-Refresh** - Background process continuously syncs checkout requests for instant availability

### 💾 Image Storage Management (NEW!)
- **Storage Manager Service** - Located in `app/services/storage_manager.py`
- **Google Drive Download** - Download full-resolution images from Google Form uploads
- **Local Compression** - Automatically compress and cache thumbnails (1920x1080, 85% quality JPEG)
- **iPhone HEIC Support** - Handles HEIC format images from iPhones via pillow-heif
- **Smart Caching** - First request downloads from Drive, subsequent requests serve cached thumbnail
- **Checkout History** - Images displayed in checkout request approval page and instrument history timeline

## Configuration

The application uses a modular configuration folder system for better organization and security.

### Configuration Structure

The configuration is split into a folder with multiple modules:

**`config/` folder** (ignored by git - contains your actual settings):
- `config.py` - Main configuration (SECRET_KEY, admin credentials, app name)
- `config_server.py` - Server settings (file uploads, CSV paths, signup codes)
- `config_security.py` - Security features (all toggles and rules)
- `config_integrations.py` - External services (Google Sheets, Email)
- `config_landing_page.py` - Public landing page customization

**`config_example/` folder** (safe to commit - template with recommended settings):
- Contains the same structure with example values
- Includes recommended quickstart configuration
- Copy this folder to get started

### Quick Setup

1. **Copy the example configuration folder:**
   ```bash
   cp -r config_example config
   ```

2. **Edit `config/config.py` for core settings:**
   ```python
   SECRET_KEY = secrets.token_hex(32)  # Generate a unique one!
   ADMIN_EMAIL = 'admin@example.com'
   ADMIN_PASSWORD = 'secure-password'
   APP_NAME = 'Your School Name'
   DEBUG = True  # Set to False in production
   ```

3. **Optional - Enable integrations in `config/config_integrations.py`:**
   - Set `EMAIL_ENABLED = True` and configure Gmail credentials
   - Set `GOOGLE_SHEETS_ENABLED = True` and configure spreadsheet ID

4. **Optional - Customize appearance in `config/config_landing_page.py`:**
   - Add your logo path
   - Update hero section titles
   - Customize feature cards
   - Configure navbar logo and favicon (see [Branding](#branding) section)

### Configuration Modules

**1. config/config.py** (Main Configuration)
   - Core Flask settings (SECRET_KEY, DEBUG)
   - Admin account credentials (ADMIN_EMAIL, ADMIN_PASSWORD)
   - App name and branding
   - Imports all other config modules

**2. config/config_server.py** (Server Settings)
   - File upload folder paths and allowed extensions
   - CSV data file paths
   - Signup code expiration settings

**3. config/config_security.py** (Security Features)
   - Rate limiting (brute force protection)
   - Password requirements (minimum length, complexity)
   - CSV injection protection
   - Input validation rules
   - File upload security (MIME checking, size limits)
   - Session security (cookies, HTTPS)
   - Data normalization (case-insensitive emails)

**4. config/config_integrations.py** (External Services)
   - Google Sheets integration (spreadsheet ID, credentials, backup mode)
   - Email notification configuration (SMTP settings, Gmail app password)
   - Checkout request email settings
   - Intelligent Storage Management (cloud/local image distribution)
   - **Checkout Request Auto-Refresh (NEW)**
     - `CHECKOUT_REQUESTS_AUTO_REFRESH_ENABLED` - Enable background sync (default: True)
     - `CHECKOUT_REQUESTS_REFRESH_INTERVAL` - Sync interval in seconds (default: 30)
     - Background process continuously pulls fresh checkout requests to keep them cached and ready
     - Recommended: 30-60 seconds for active checkout workflow

**5. config/config_landing_page.py** (Public Landing Page & Branding)
   - Enable/disable toggles (landing page, public catalog)
   - Logo path customization
   - **Navbar Branding:**
     - `NAVBAR_USE_LOGO` - Toggle between logo and text in navbar (default: False)
     - `NAVBAR_LOGO_PATH` - Path to navbar logo (relative to static/, e.g., 'logo.png')
     - `NAVBAR_LOGO_HEIGHT` - Maximum height in pixels (default: 40)
   - **Browser Favicon:**
     - `FAVICON_PATH` - Path to favicon for browser tab (relative to static/, e.g., 'favicon.ico')
   - Hero section text (title, subtitle)
   - Display toggles (show/hide stats, features)
   - Feature cards customization (icons, titles, descriptions)
   - Footer text

### Storage Management Configuration

**NEW:** Intelligent storage system automatically manages images between Google Drive (15GB limit) and local server.

Configure in `config/config_integrations.py`:

```python
# Enable storage management
STORAGE_MANAGEMENT_ENABLED = True

# Storage limits and thresholds
GOOGLE_DRIVE_STORAGE_LIMIT_GB = 15              # Your total Google Drive storage
GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT = 80    # Warn at 80% full
LOCAL_STORAGE_WARNING_THRESHOLD_GB = 5         # Warn when <5GB free locally

# Image distribution strategy
CLOUD_STORAGE_PRIORITY_PERCENT = 30            # Keep 30% on cloud (newest/most important)
LOCAL_COMPRESSION_QUALITY = 85                 # JPEG quality for local images (1-100)
LOCAL_COMPRESSION_MAX_WIDTH = 1920             # Max width in pixels
LOCAL_COMPRESSION_MAX_HEIGHT = 1080            # Max height in pixels

# Age-based prioritization
PRIORITY_IMAGE_AGE_DAYS = 365                  # Keep images <1 year old on cloud

# Automatic cleanup
AUTO_CLEANUP_ENABLED = True                    # Auto-remove old cloud images when full
AUTO_CLEANUP_THRESHOLD_PERCENT = 90           # Start cleanup at 90% full
MIN_IMAGE_RETENTION_DAYS = 180                # Always keep images ≥6 months

# Rebalancing
AUTO_REBALANCE_ENABLED = True                 # Periodically optimize storage
REBALANCE_CHECK_INTERVAL_HOURS = 24          # Check daily
```

**How It Works:**

1. **Students submit Google Form** with 3-5 images or video
2. **Images upload to Google Drive** automatically
3. **System analyzes:**
   - Available Drive storage (checks actual usage via API)
   - Available local disk space
   - Image age (newer = higher priority)
   - Current cloud/local ratio
4. **Decision engine determines:**
   - **Recent images (<365 days)**: Keep full-resolution on Drive
   - **Older images**: Download, compress to 1920x1080, store locally
   - **Emergency mode**: If Drive >90% full, force all to local
5. **History tracking:** Both cloud URLs and local paths stored in checkout_history.csv

**Storage Dashboard:**
- Admin panel shows real-time Drive and local usage
- Progress bars with color-coded warnings (green/yellow/red)
- Automatic recommendations for cleanup
- File counts for cloud references and local compressed images

**Benefits:**
- ✅ No manual file management needed
- ✅ Older images automatically compressed (50-70% size reduction)
- ✅ Recent images stay full quality
- ✅ Survives Drive storage limits
- ✅ Can restore full-res from Drive if needed
- ✅ Fully configurable thresholds

### Landing Page Customization

Customize your public landing page in `config/config_landing_page.py`:

```python
# Enable/disable public pages entirely
LANDING_PAGE_ENABLED = True      # Set to False to disable landing page (redirects to login)
PUBLIC_CATALOG_ENABLED = True    # Set to False to disable public catalog (redirects to login)

# Add your logo
LANDING_PAGE_LOGO_PATH = 'uploads/school-logo.png'

# Customize hero text
LANDING_PAGE_TITLE = "Your School Instrument Tracking"
LANDING_PAGE_SUBTITLE = "Easy instrument management for students and staff"

# Toggle sections on/off
LANDING_PAGE_SHOW_STATS = True      # Show total/available/checked out counts
LANDING_PAGE_SHOW_FEATURES = True   # Show 6 feature cards

# Customize feature cards (edit the LANDING_PAGE_FEATURES list)
```

**Note:** If you disable both `LANDING_PAGE_ENABLED` and `PUBLIC_CATALOG_ENABLED`, the site becomes admin-only with no public pages.

### Branding - Navbar Logo & Favicon

Customize your app branding in `config/config_landing_page.py`:

```python
# ============================================
# NAVBAR BRANDING
# ============================================
# Use logo instead of text in the navbar (top left)
NAVBAR_USE_LOGO = False

# Path to navbar logo (relative to static/ folder)
# Example: Place logo.png in static/ folder
NAVBAR_LOGO_PATH = 'logo.png'

# Maximum height for navbar logo in pixels
NAVBAR_LOGO_HEIGHT = 40

# ============================================
# BROWSER FAVICON
# ============================================
# Path to favicon (relative to static/ folder)
# Shows in browser tab icon
# Example: favicon.ico or favicon.png
FAVICON_PATH = 'favicon.ico'
```

**Setup Instructions:**

1. **Add navbar logo (optional):**
   - Place your logo file in `static/` folder (e.g., `static/logo.png`)
   - Update config: `NAVBAR_LOGO_PATH = 'logo.png'`
   - Toggle: `NAVBAR_USE_LOGO = True`
   - Adjust height if needed: `NAVBAR_LOGO_HEIGHT = 50`

2. **Add favicon (optional):**
   - Place favicon in `static/` folder (e.g., `static/favicon.ico` or `static/favicon.png`)
   - Update config: `FAVICON_PATH = 'favicon.ico'`
   - Favicon appears in browser tab and bookmarks

**Image Recommendations:**
- **Navbar Logo:** PNG with transparent background, 200px × max height
- **Favicon:** ICO format (16×16, 32×32) or PNG (32×32 or 64×64)

### Optional Integrations

### Google Sheets Backup

Enable automatic backup and restoration in `config/config_integrations.py`:

1. **Get service account credentials:**
   - Create service account in Google Cloud Console
   - Enable Google Sheets API and Google Drive API
   - Download JSON credentials file
   - Place JSON file in `google_ServiceAccount/your-file.json` (folder auto-created on first run)
   - Share your Google Sheet with the service account email (Editor access)

2. **Configure settings:**
   ```python
   GOOGLE_SHEETS_ENABLED = True
   GOOGLE_SHEETS_CREDENTIALS_FILE = '/full/path/to/google_ServiceAccount/your-file.json'
   GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID = 'your-spreadsheet-id'
   GOOGLE_SHEETS_BACKUP_WORKSHEET_NAME = 'data'
   GOOGLE_SHEETS_BACKUP_MODE = 'on_edit'  # 'on_edit', 'timer', or 'manual'
   ```

**Backup Modes:**
- `on_edit` - Syncs after every change (recommended)
- `timer` - Syncs every X seconds
- `manual` - Use backup/restore buttons only

### Email Notifications

Enable email notifications in `config/config_integrations.py`:

### Google Forms Checkout with Image Uploads

**NEW:** Forms now support condition image uploads for checkout requests!

1. **Create Google Form** with these fields:
   - **Instrument UUID** (Short answer) - Barcode/instrument identifier
   - **Full Name** (Short answer)
   - **Email Address** (Short answer)
   - **Student ID Number** (Short answer)
   - **Student Year of Graduation** (Short answer) - e.g., "2026"
   - **Checkout Term** (Multiple choice) - Current School Year / Summer / Both
   - **Condition Images** (File upload) - **NEW!** 3-5 images or 1 video
     - Settings: Allow "Image" and/or "Video" types
     - Max file size: 10MB per file recommended
     - Description: "Upload 3-5 clear photos showing instrument condition, or a short video"

2. **File Upload Requirements:**
   - Files automatically upload to form owner's Google Drive
   - Creates a folder: "Form Name (Responses)"
   - Each submission gets a subfolder
   - Links stored in spreadsheet

3. **Link the form to your spreadsheet:**
   - Form → Responses → Link to Sheets
   - Select your existing backup spreadsheet
   - Worksheet name will be "Form Responses" or "Form Responses 1"

4. **Configure in `config/config_integrations.py`:**
   ```python
   GOOGLE_FORMS_CHECKOUT_SPREADSHEET_ID = GOOGLE_SHEETS_BACKUP_SPREADSHEET_ID
   GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME = 'Form Responses 1'  # Check actual name
   ```

5. **System processes images automatically:**
   - Extracts Drive file IDs from spreadsheet
   - Downloads images (if old or storage low)
   - Compresses for local storage
   - Tracks both cloud and local locations
   - Appears in instrument history with photos

**Important Notes:**
- Form owner's Drive stores original files (counts toward your 15GB)
- Storage system automatically manages old vs new images
- Service account needs Drive API access (read-only is fine)
- Images older than 1 year get compressed locally (saves cloud space)
   ```

### Email Notifications

Enable email alerts for checkout requests:

1. **Gmail App Password (Recommended):**
   - Go to Google Account → Security → 2-Step Verification
   - Generate App Password for "Mail"
   - Copy the 16-character password

2. **Configure in `config.py`:**
   ```python
   EMAIL_ENABLED = True
   EMAIL_HOST = 'smtp.gmail.com'
   EMAIL_PORT = 587
   EMAIL_ADDRESS = 'your-email@gmail.com'
   EMAIL_PASSWORD = 'your-16-char-app-password'
   ```

## Basic Usage

- **Add Instruments** - Click "Add Instrument", fill in details, upload images
- **Search Instruments** - Use search box or filters on instruments page
- **Process Requests** - Click "Checkout Requests" to approve/deny student requests
- **Generate Signup Codes** - Click 👤 dropdown → "Generate Sign-Up Code"
- **View History** - Click "View History" on any instrument
- **Backup Data** - Click "Backup to Sheets" (if Google Sheets enabled)

## Directory Structure

```
.
├── app.py                      # Main Flask application
├── app/
│   ├── models/                 # Data models (user, instrument, checkout)
│   ├── routes/                 # Route handlers (auth, admin, api, etc.)
│   ├── services/               # External integrations
│   │   ├── email_service.py
│   │   ├── google_sheets.py
│   │   ├── audit.py
│   │   └── storage_manager.py  # Google Drive & image compression
│   └── utils/                  # Utilities (security, helpers)
├── config/                     # Configuration folder (DO NOT COMMIT - in .gitignore)
│   ├── __init__.py
│   ├── config.py               # Main config (SECRET_KEY, admin credentials)
│   ├── config_server.py        # Server settings
│   ├── config_security.py      # Security features
│   ├── config_integrations.py  # Google Sheets & Email
│   └── config_landing_page.py  # Landing page customization
├── config_example/             # Example configuration (SAFE TO COMMIT)
│   ├── README.md               # Setup instructions
│   ├── __init__.py
│   ├── config.py               # Example main config
│   ├── config_server.py        # Example server settings
│   ├── config_security.py      # Example security settings
│   ├── config_integrations.py  # Example integration settings
│   └── config_landing_page.py  # Example landing page settings
├── requirements.txt            # Python dependencies
├── README.md                   # This file
├── DOCUMENTATION.md            # Complete documentation
├── SECURITY_DOCUMENTATION.md   # Security documentation
├── data/                       # Auto-generated CSV data files (ignored by git)
│   ├── users.csv
│   ├── instruments.csv
│   ├── checkout_history.csv
│   ├── checkout_requests.csv
│   ├── emailed_requests.csv
│   └── signup_codes.csv
├── logs/                       # Application logs (ignored by git)
├── google_ServiceAccount/      # Google credentials (ignored by git)
├── static/uploads/             # Uploaded images (ignored by git)
└── templates/                  # HTML templates
    ├── public_landing.html     # Public homepage
    ├── public_catalog.html     # Public instrument catalog
    ├── features.html           # Features showcase page
    ├── admin_*.html            # Admin area templates
    └── ...                     # Other templates
```

## Common Issues

**Port 5000 in use?**
```bash
lsof -ti:5000 | xargs kill -9
```

**Can't login as admin?**
- Verify `ADMIN_EMAIL` and `ADMIN_PASSWORD` in config.py
- Check for typos

**Google Sheets not working?**
- Verify service account has Editor access
- Check spreadsheet ID and worksheet name
- Review `logs/app.log` for errors

**Emails not sending?**
- Use Gmail App Password, not regular password
- School accounts may have SMTP blocked - contact IT
- Check `logs/email.log` for details

## Documentation & Support

📖 **For complete documentation, see [DOCUMENTATION.md](DOCUMENTATION.md)**

Topics covered in full documentation:
- Detailed security configuration
- Complete setup guide for all features
- Troubleshooting guide
- API/integration reference
- Production deployment guide

## Troubleshooting

### Storage Management Issues

**Problem:** "Error downloading from Drive" messages in logs  
**Solution:**
- Verify service account has Drive API access enabled
- Check that service account has "Viewer" permission on the Drive folder
- Ensure file URLs in spreadsheet are public or shared with service account

**Problem:** Storage dashboard shows 0% Drive usage  
**Solution:**
- Service account needs `https://www.googleapis.com/auth/drive.readonly` scope
- Install `google-api-python-client`: `pip install google-api-python-client`
- Check credentials file path in config

**Problem:** Images not compressing/downloading  
**Solution:**
- Check `STORAGE_MANAGEMENT_ENABLED = True` in config
- Verify Pillow is installed: `pip install Pillow`
- Check disk space: `df -h` (Linux/Mac) or `dir` (Windows)
- Review logs in `logs/app.log` for specific errors

**Problem:** "Out of storage" warnings appearing too often  
**Solution:**
- Adjust `GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT` higher (default: 80%)
- Lower `CLOUD_STORAGE_PRIORITY_PERCENT` to keep fewer images on cloud (default: 30%)
- Enable automatic cleanup: `AUTO_CLEANUP_ENABLED = True`
- Manually run cleanup for images older than 6 months

**Problem:** Compressed images too large or too small  
**Solution:**
- Adjust `LOCAL_COMPRESSION_QUALITY` (1-100, default: 85)
- Change `LOCAL_COMPRESSION_MAX_WIDTH` and `MAX_HEIGHT` (default: 1920x1080)
- Lower quality = smaller files but less detail
- Smaller dimensions = smaller files but less resolution

### Google Form/Sheets Issues

**Problem:** Images not appearing in checkout requests  
**Solution:**
- Verify form has "File upload" question enabled
- Check worksheet name matches config: `GOOGLE_FORMS_CHECKOUT_WORKSHEET_NAME`
- Confirm spreadsheet column contains Drive URLs (look for "drive.google.com" links)
- Form responses should show links, not just filenames

**Problem:** "Permission denied" when downloading files  
**Solution:**
- File upload folder must be shared with service account email
- Go to Drive → Find form response folder → Share → Add service account email
- Give "Viewer" or "Editor" access

## Security Notes

⚠️ **Never commit these files to git:**
- `config/config.py` (contains passwords)
- `google_ServiceAccount/` (Google service account JSON credentials - folder auto-created, add your JSON file here)
- `data/*.csv` (user data)
- `logs/` (may contain sensitive info)

✅ **Best practices:**
- Keep `DEBUG = False` in production
- Use strong passwords
- Enable all security features in production
- Regular backups to Google Sheets
- Use HTTPS in production

## Production Deployment

For production use, use a proper WSGI server:

```bash
pip install gunicorn
gunicorn -w 4 -b 0.0.0.0:5000 app:app
```

See [DOCUMENTATION.md](DOCUMENTATION.md) for complete production deployment guide including HTTPS setup, environment variables, and systemd service configuration.

---

**Need help?** Check [DOCUMENTATION.md](DOCUMENTATION.md) for detailed troubleshooting and configuration guides.

**Last Updated:** January 3, 2026


## Website and browser demo

The site at instrumentify.org lives in `site/` and is published by `.github/workflows/pages.yml`.
`tools/build_site.py` assembles `_site/`: it copies `site/`, packs the app (`app/`, `templates/`, `static/`,
`app.py`) with demo config and seed data into `site/demo/app-<hash>.zip`, vendors the pure-Python wheels the
browser needs, and writes `CNAME`. In the browser, `site/demo/worker.js` boots CPython (Pyodide), installs Flask,
unpacks the bundle and serves WSGI requests that `site/demo/sw.js` (a service worker) intercepts under
`/demo/app/`. Nothing leaves the visitor's tab.

```bash
pip install bcrypt Pillow            # build-time deps only
python tools/build_site.py           # -> _site/
python -m http.server 8766 -d _site  # open http://127.0.0.1:8766/demo/
```

Demo data comes from `tools/demo/demo_seed.py` (fictional school, people and instruments) and the CC0 photos in
`tools/demo/photos/` (see `ATTRIBUTION.md` there). `tools/demo/shoot_screens.py` captures the marketing
screenshots from the running demo.
