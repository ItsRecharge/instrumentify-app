"""
Main Configuration File - QUICKSTART EXAMPLE

This is a template configuration file with recommended quickstart settings.
Copy this entire folder to create your actual config:
1. cp -r config_example config
2. Edit config/config.py with your actual values
3. Never commit the config/ folder to git

SAFE TO COMMIT - This folder contains no sensitive information.
"""

import os
import secrets

# ============================
# CORE FLASK SETTINGS
# ============================
# Flask secret key for sessions
# IMPORTANT: Generate a new one for production!
# Command: python -c 'import secrets; print(secrets.token_hex(32))'
SECRET_KEY = 'CHANGE-THIS-TO-A-RANDOM-SECRET-KEY-GENERATED-BY-SECRETS-MODULE'

# ============================
# ADMIN ACCOUNT
# ============================
# Default admin username and password
# IMPORTANT: Change these immediately after first login!
ADMIN_EMAIL = 'admin@example.com'
ADMIN_PASSWORD = 'ChangeMe123!'

# ============================
# APP SETTINGS
# ============================
APP_NAME = 'Instrument Tracking System'
DEBUG = True  # Set to False in production

# ============================
# IMPORT MODULAR CONFIGURATIONS
# ============================
# Import all settings from modular config files
from .config_server import *
from .config_security import *
from .config_integrations import *
from .config_landing_page import *
