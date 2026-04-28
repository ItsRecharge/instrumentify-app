"""
Configuration Package - EXAMPLE

This is the example configuration package showing recommended quickstart settings.

To use:
1. Copy this entire folder: cp -r config_example config
2. Edit config/config.py with your actual SECRET_KEY and credentials
3. Enable integrations in config/config_integrations.py when ready
4. Customize landing page in config/config_landing_page.py

This example folder is safe to commit to version control.
"""

# Import all settings from the main config module.
# IMPORTANT: this file is copied into the active config/ directory at first run
# by app.py:_bootstrap_config. The import must therefore work both as
# `config_example/__init__.py` (its checked-in location) and as
# `config/__init__.py` (its post-bootstrap location). The absolute form below
# resolves correctly in both cases because each package contains a sibling
# `config.py` module.
from .config import *
