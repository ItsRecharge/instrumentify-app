"""
Landing Page Configuration Module - QUICKSTART EXAMPLE

Recommended settings for a professional-looking public landing page.
Customize these to match your school/organization branding.
"""

# ============================================
# ENABLE/DISABLE PUBLIC PAGES
# ============================================
# Set to False to disable the public landing page entirely (redirects to login)
LANDING_PAGE_ENABLED = True

# Set to False to disable the public catalog page entirely (redirects to login)
PUBLIC_CATALOG_ENABLED = True

# ============================================
# LANDING PAGE BRANDING
# ============================================
# Path to logo image (relative to static/ folder or absolute URL)
# Set to None to hide logo
LANDING_PAGE_LOGO_PATH = None

# ============================================
# LANDING PAGE HERO TEXT
# ============================================
# Main title displayed at the top
LANDING_PAGE_TITLE = "Instrument Asset Tracking System"

# Subtitle/description
LANDING_PAGE_SUBTITLE = "Track, manage, and monitor your instrument inventory with ease"

# ============================================
# LANDING PAGE DISPLAY OPTIONS
# ============================================
# Show statistics section (Total, Available, Checked Out)
LANDING_PAGE_SHOW_STATS = True

# Show features section (6 feature cards)
LANDING_PAGE_SHOW_FEATURES = True

# ============================================
# LANDING PAGE FEATURES CONTENT
# ============================================
# Customize the 6 feature cards
# FontAwesome icons: https://fontawesome.com/v5/search?m=free
LANDING_PAGE_FEATURES = [
    {
        'icon': 'fas fa-guitar',
        'title': 'Track Instruments',
        'description': 'Keep a detailed inventory of all instruments including brand, type, condition, and availability.'
    },
    {
        'icon': 'fas fa-clipboard-check',
        'title': 'Manage Checkouts',
        'description': 'Track who has checked out instruments and when they need to be returned.'
    },
    {
        'icon': 'fas fa-history',
        'title': 'View History',
        'description': 'Access complete checkout history for every instrument in your inventory.'
    },
    {
        'icon': 'fas fa-file-upload',
        'title': 'Upload Photos',
        'description': 'Attach photos to each instrument for easy identification and documentation.'
    },
    {
        'icon': 'fas fa-envelope',
        'title': 'Email Notifications',
        'description': 'Receive automatic email notifications for checkout requests and important updates.'
    },
    {
        'icon': 'fas fa-cloud-upload-alt',
        'title': 'Google Sheets Backup',
        'description': 'Automatically backup your data to Google Sheets for redundancy and easy access.'
    }
]

# ============================================
# LANDING PAGE FOOTER
# ============================================
# Footer text (set to None to hide)
LANDING_PAGE_FOOTER_TEXT = "© 2024 Instrument Asset Tracking System. All rights reserved."
