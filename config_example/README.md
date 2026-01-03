# Configuration Example Folder

This folder contains recommended quickstart configuration files for the Instrument Asset Tracking System.

## Quick Setup

1. **Copy this folder to create your actual config:**
   ```bash
   cp -r config_example config
   ```

2. **Edit `config/config.py`:**
   - Generate a new SECRET_KEY: `python -c 'import secrets; print(secrets.token_hex(32))'`
   - Set your ADMIN_EMAIL and ADMIN_PASSWORD
   - Customize APP_NAME

3. **Optional - Enable integrations in `config/config_integrations.py`:**
   - Set `GOOGLE_SHEETS_ENABLED = True` and configure credentials
   - Set `EMAIL_ENABLED = True` and configure Gmail app password

4. **Optional - Customize appearance in `config/config_landing_page.py`:**
   - Add your logo path
   - Update titles and subtitles
   - Customize feature cards

5. **Start the application:**
   ```bash
   python app.py
   ```

## Configuration Files

- **config.py** - Main config (SECRET_KEY, admin credentials, app name)
- **config_server.py** - Server settings (file uploads, CSV paths)
- **config_security.py** - Security features (all enabled by default)
- **config_integrations.py** - Google Sheets & Email (disabled by default)
- **config_landing_page.py** - Landing page customization

## Security Notes

- The `config/` folder is ignored by git (contains sensitive data)
- This `config_example/` folder is safe to commit (no sensitive data)
- Always use a unique SECRET_KEY for production
- Never commit your actual `config/` folder to version control

## Recommended Settings

All security features are **enabled** by default:
- ✅ Rate limiting (5 attempts per 5 minutes)
- ✅ Strong passwords (8+ chars with complexity rules)
- ✅ Input validation and sanitization
- ✅ File upload security with MIME checking
- ✅ Secure session cookies

Google Sheets and Email are **disabled** by default - enable them when you're ready to configure credentials.
