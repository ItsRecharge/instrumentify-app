"""
Example Configuration File - SAFE TO COMMIT

This is a template configuration file showing the structure.
Copy this file to config.py and customize with your actual values.

DO NOT put real credentials in this file.
This file is safe to commit to version control as an example.

Setup Instructions:
1. Copy this file: cp config.example.py config.py
2. Edit config.py with your real values:
   - Set a secure SECRET_KEY (generate with: python -c 'import secrets; print(secrets.token_hex(32))')
   - Update ADMIN_EMAIL and ADMIN_PASSWORD
   - Configure email settings in config_integrations.py
   - Configure Google Sheets in config_integrations.py
3. Customize appearance in config_landing_page.py (logo, titles, features)
4. Never commit config.py to git (it's in .gitignore)
"""

import os
import secrets

# ============================
# CORE FLASK SETTINGS
# ============================
# Flask secret key for sessions
# IMPORTANT: Change this to a unique, random value for production
# Generate with: python -c 'import secrets; print(secrets.token_hex(32))'
SECRET_KEY = 'CHANGE-THIS-TO-A-RANDOM-SECRET-KEY'

# ============================
# ADMIN ACCOUNT
# ============================
# Default admin username and password
# IMPORTANT: Change these for production!
ADMIN_EMAIL = 'admin@example.com'
ADMIN_PASSWORD = 'ChangeMe123!'

# ============================
# APP SETTINGS
# ============================
APP_NAME = 'Instrument Tracking System'
DEBUG = True

# ============================
# IMPORT MODULAR CONFIGURATIONS
# ============================
# Import all settings from modular config files
# These modules contain:
# - config_server.py: File uploads, CSV paths, server settings
# - config_security.py: Security toggles, rate limiting, password rules
# - config_integrations.py: Google Sheets, Email notifications
# - config_landing_page.py: Landing page customization (logo, text, features)

from config_server import *
from config_security import *
from config_integrations import *
from config_landing_page import *
