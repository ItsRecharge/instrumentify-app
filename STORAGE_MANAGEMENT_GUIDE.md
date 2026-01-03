# Intelligent Storage Management System - Complete Guide

## Overview

The new storage management system automatically distributes instrument condition images between Google Drive (full-resolution) and your local server (compressed) to optimize your limited 15GB cloud storage while maintaining image quality for recent/important files.

## Quick Start

### 1. Install New Dependencies

```bash
cd /path/to/Instrument-Asset-Tracking
source venv/bin/activate  # Activate your virtual environment
pip install -r requirements.txt
```

New packages installed:
- `Pillow==10.1.0` - Image compression and processing
- `requests==2.31.0` - Download files from Google Drive
- `google-api-python-client==2.108.0` - Monitor Drive storage usage

### 2. Enable Storage Management

In `config/config_integrations.py`, the system is enabled by default:

```python
STORAGE_MANAGEMENT_ENABLED = True
```

### 3. Update Google Form

Add a **File Upload** question to your checkout form:
- Question text: "Upload 3-5 clear photos of instrument condition"
- File type: Image and/or Video
- Max file size: 10MB recommended
- Max files: 5

**Important:** When students upload files, Google Forms automatically:
- Saves files to form owner's Google Drive
- Creates folder: "Your Form Name (Responses)"
- Stores Drive links in the spreadsheet

### 4. Grant Drive API Access

Your service account needs Drive API permissions:

1. Go to: https://console.cloud.google.com/
2. Select your project
3. Enable "Google Drive API"
4. Your existing service account credentials will work

### 5. Share Upload Folder with Service Account

1. Find the form responses folder in Google Drive
2. Right-click → Share
3. Add your service account email (from credentials JSON)
4. Give "Viewer" access

## How It Works

### Automatic Image Processing Flow

```
Student submits form with images
         ↓
Images upload to Google Drive
         ↓
System processes checkout request
         ↓
   Decision Engine Analyzes:
   - Image age (newer = priority)
   - Available Drive storage
   - Available local storage
   - Current cloud/local ratio
         ↓
   ┌─────────────────────┐
   │  Decision Made      │
   └─────────────────────┘
         ↙        ↘
  KEEP ON CLOUD    DOWNLOAD & COMPRESS
  (Full Resolution)  (Local Storage)
  - Recent images    - Older images
  - <365 days old    - 1920x1080 max
  - 30% of total     - 85% JPEG quality
  - Original Drive   - ~50-70% smaller
    URLs stored        
         ↓                ↓
   Both tracked in checkout_history.csv
         ↓
   Visible in instrument history
```

### Storage Distribution Strategy

| Image Age | Storage Location | Resolution | Notes |
|-----------|------------------|------------|-------|
| 0-365 days | Google Drive (full) | Original | Recent checkouts - full quality |
| >365 days | Local (compressed) | 1920x1080 | Older checkouts - space efficient |
| Critical storage | Local only | 1920x1080 | Emergency mode when Drive >90% full |

### Storage Monitoring

The admin dashboard shows real-time:
- **Google Drive**: Used/Total GB, % full, warning indicators
- **Local Storage**: Used/Total GB, free space, warning indicators
- **File Counts**: Cloud references, local compressed images
- **Recommendations**: Automatic suggestions based on usage

Color coding:
- 🟢 Green: Healthy (<80% Drive, >10GB local free)
- 🟡 Yellow: Warning (80-90% Drive, 5-10GB local free)
- 🔴 Red: Critical (>90% Drive, <5GB local free)

## Configuration Options

### Basic Settings (`config/config_integrations.py`)

```python
# Enable/disable the entire system
STORAGE_MANAGEMENT_ENABLED = True

# Your Google Drive storage limit
GOOGLE_DRIVE_STORAGE_LIMIT_GB = 15

# Warning thresholds
GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT = 80  # Warn at 80% full
LOCAL_STORAGE_WARNING_THRESHOLD_GB = 5       # Warn when <5GB free
```

### Advanced Settings

```python
# Image Distribution
CLOUD_STORAGE_PRIORITY_PERCENT = 30  # Keep 30% on cloud (newest)
                                     # Increase for more cloud storage
                                     # Decrease to save cloud space

# Image Compression (for local storage)
LOCAL_COMPRESSION_QUALITY = 85       # JPEG quality 1-100
                                     # Higher = better quality, larger files
                                     # Lower = worse quality, smaller files

LOCAL_COMPRESSION_MAX_WIDTH = 1920   # Max image width in pixels
LOCAL_COMPRESSION_MAX_HEIGHT = 1080  # Max image height in pixels
                                     # Smaller = less detail, smaller files

# Age-Based Priority
PRIORITY_IMAGE_AGE_DAYS = 365        # Keep images <1 year on cloud
                                     # Increase to keep more on cloud
                                     # Decrease to compress sooner

# Automatic Cleanup
AUTO_CLEANUP_ENABLED = True          # Auto-remove old cloud files
AUTO_CLEANUP_THRESHOLD_PERCENT = 90  # Start cleanup at 90% full
MIN_IMAGE_RETENTION_DAYS = 180       # Always keep ≥6 months
```

### Example Configurations

**Scenario 1: Maximize Cloud Usage (Unlimited Drive)**
```python
CLOUD_STORAGE_PRIORITY_PERCENT = 100  # Keep everything on cloud
PRIORITY_IMAGE_AGE_DAYS = 9999        # Never age out
AUTO_CLEANUP_ENABLED = False          # No cleanup needed
```

**Scenario 2: Minimal Cloud Usage (Very Limited Drive)**
```python
CLOUD_STORAGE_PRIORITY_PERCENT = 10   # Only 10% on cloud
PRIORITY_IMAGE_AGE_DAYS = 90          # Compress after 3 months
LOCAL_COMPRESSION_QUALITY = 75        # More compression
LOCAL_COMPRESSION_MAX_WIDTH = 1280    # Smaller dimensions
AUTO_CLEANUP_ENABLED = True
AUTO_CLEANUP_THRESHOLD_PERCENT = 85   # Cleanup earlier
```

**Scenario 3: Balanced (Default)**
```python
CLOUD_STORAGE_PRIORITY_PERCENT = 30   # 30% on cloud
PRIORITY_IMAGE_AGE_DAYS = 365         # 1 year full quality
LOCAL_COMPRESSION_QUALITY = 85        # Good quality
AUTO_CLEANUP_ENABLED = True
```

## Folder Structure

The system creates these folders in your `uploads/` directory:

```
uploads/
├── compressed/           # Compressed images for local storage
│   ├── UUID1_20260103_120000_0.jpg
│   ├── UUID1_20260103_120000_1.jpg
│   └── ...
├── full/                # Temporary full-res downloads (auto-deleted)
│   └── temp_*.jpg
└── cloud_metadata/      # Metadata about cloud-stored images
    ├── UUID1_20260103_120000_0.jpg.txt
    └── ...
```

**Metadata file format:**
```
file_id=1AbCdEfGhIjKlMnOpQrStUv
upload_date=2026-01-03T12:00:00
instrument_uuid=ABC123
```

## Monitoring and Maintenance

### View Storage Dashboard

1. Login to admin panel
2. Go to Dashboard (home page)
3. Look for "Storage Management" section

You'll see:
- Progress bars for Drive and local storage
- Current usage statistics
- File counts
- Automatic recommendations

### Manual Cleanup (if needed)

If storage is critical, you can manually clean up old files:

1. **Delete old compressed images:**
   ```bash
   find uploads/compressed -type f -mtime +365 -delete
   ```

2. **Remove cloud metadata for old files:**
   ```bash
   find uploads/cloud_metadata -type f -mtime +365 -delete
   ```

3. **Check what's using Drive space:**
   - Go to Google Drive
   - Find form responses folder
   - Sort by date
   - Delete very old submission folders

### Storage Rebalancing

The system automatically rebalances storage every 24 hours:
- Checks current usage
- Identifies old cloud files
- Moves old files to local storage
- Updates metadata

Configure interval:
```python
AUTO_REBALANCE_ENABLED = True
REBALANCE_CHECK_INTERVAL_HOURS = 24  # Check daily
```

## Checkout History with Images

The `checkout_history.csv` now includes storage metadata:

| Field | Description |
|-------|-------------|
| `condition_images` | Original Drive URLs from form |
| `storage_location` | 'cloud', 'local', or 'both' |
| `local_image_paths` | Comma-separated local file paths |
| `cloud_file_ids` | Comma-separated Drive file IDs |

### Viewing Instrument History

1. Go to admin panel
2. Click "Instruments"
3. Click "History" icon for any instrument
4. See timeline with condition images
5. Click images to view full size

**What you'll see:**
- Timestamp of each checkout/check-in
- Student information
- Action type (checkout, check-in, renewal)
- **Condition images** (thumbnails with click-to-expand)
- Storage location indicator (cloud/local)

## Troubleshooting

### Images Not Downloading

**Symptoms:** Logs show "Error downloading from Drive"

**Fixes:**
1. Check service account has Drive API access
2. Verify form upload folder is shared with service account
3. Confirm links in spreadsheet are valid Drive URLs
4. Test manually: Open a Drive URL from spreadsheet in browser

**Verification:**
```bash
# Check if files exist
ls -lh uploads/compressed/

# Check logs
tail -n 50 logs/app.log | grep -i "download\|drive"
```

### Storage Dashboard Shows Wrong Values

**Symptoms:** Drive shows 0 GB used or wrong percentage

**Fixes:**
1. Install Drive API client: `pip install google-api-python-client`
2. Check service account has `drive.readonly` scope
3. Verify credentials file path in config
4. Enable Drive API in Google Cloud Console

**Test API Access:**
```python
python3
>>> from google.oauth2.service_account import Credentials
>>> import googleapiclient.discovery
>>> creds = Credentials.from_service_account_file(
...     'path/to/credentials.json',
...     scopes=['https://www.googleapis.com/auth/drive.readonly']
... )
>>> service = googleapiclient.discovery.build('drive', 'v3', credentials=creds)
>>> about = service.about().get(fields='storageQuota').execute()
>>> print(about)
```

### Compression Not Working

**Symptoms:** Local images not appearing or same size as originals

**Fixes:**
1. Verify Pillow is installed: `pip list | grep -i pillow`
2. Check disk space: `df -h` (need at least 5GB free)
3. Review compression settings in config
4. Check logs for Pillow errors

**Test Compression:**
```python
from PIL import Image
img = Image.open('test.jpg')
img.thumbnail((1920, 1080))
img.save('test_compressed.jpg', 'JPEG', quality=85)
```

### "Permission Denied" Errors

**Symptoms:** Can't read/write to uploads folder

**Fixes:**
```bash
# Check permissions
ls -ld uploads/
ls -l uploads/compressed/

# Fix if needed
chmod 755 uploads/
chmod 755 uploads/compressed/
chmod 755 uploads/cloud_metadata/

# Verify ownership
whoami
ls -l uploads/
# Should match your user
```

### Form URLs Not Extracting

**Symptoms:** No images appear even though form has file uploads

**Common Issues:**
1. **Column name mismatch:** Check spreadsheet column names
   - Look for "Condition Images" or similar
   - Update field mapping in `_map_checkout_fields()` if needed

2. **URL format:** Drive URLs should look like:
   - `https://drive.google.com/file/d/FILE_ID/view`
   - `https://drive.google.com/open?id=FILE_ID`

3. **Multiple files:** If form allows multiple uploads:
   - URLs should be comma-separated in one cell
   - Or each file in separate column

**Debug:**
```python
# In Python console
from storage_manager import StorageManager
sm = StorageManager('uploads', {})

# Test URL extraction
urls = "https://drive.google.com/file/d/ABC123/view"
file_ids = sm.extract_drive_file_ids(urls)
print(file_ids)  # Should print: ['ABC123']
```

## Performance Considerations

### Download Speed

- First-time processing: Downloads all images (slow)
- Subsequent requests: Uses cached local images (fast)
- Large files (>5MB): Take longer to download and compress

**Optimization:**
- Process approvals in batches (fewer requests)
- Consider lower compression quality for faster processing
- Use smaller max dimensions (1280x720 instead of 1920x1080)

### Storage Space Planning

**Cloud (15GB total):**
- Average image: 2-5 MB original
- 3-5 images per checkout
- ~10-25 MB per student
- **Capacity**: ~600-1500 checkouts at full resolution

**Local:**
- Compressed image: 0.5-1.5 MB (70% savings)
- 3-5 images per checkout
- ~2-7 MB per student compressed
- **1GB local** = ~150-500 compressed checkouts

**Recommendation:**
- Keep recent year (365 days) on cloud: ~200-500 students
- Compress older: Saves 10-15GB cloud space
- Archive very old (>3 years) to external drive

## API Reference

### StorageManager Class

```python
from storage_manager import init_storage_manager

# Initialize
storage_manager = init_storage_manager(app, upload_folder)

# Get storage info
summary = storage_manager.get_storage_summary()
# Returns: {
#   'drive': {'total_gb', 'used_gb', 'free_gb', 'percent_used'},
#   'local': {...},
#   'warnings': [...],
#   'file_counts': {...},
#   'recommendations': [...]
# }

# Process images from checkout
result = storage_manager.process_checkout_images(
    drive_urls='https://drive.google.com/...',
    instrument_uuid='ABC123',
    checkout_date=datetime.now()
)
# Returns: {
#   'local_paths': [...],
#   'cloud_file_ids': [...],
#   'storage_location': 'cloud'|'local'|'both',
#   'compression_stats': {...}
# }

# Get warnings
warnings = storage_manager.get_storage_warnings()
# Returns list of warning strings

# Cleanup old files
count = storage_manager.cleanup_old_cloud_files(days_to_keep=180)
# Returns: number of files cleaned up
```

## Best Practices

1. **Monitor regularly:** Check dashboard weekly
2. **Review settings:** Adjust thresholds based on actual usage
3. **Test with sample:** Upload test images before rolling out to students
4. **Backup important images:** Keep originals on Drive longer
5. **Document your setup:** Note your specific configuration choices
6. **Plan for growth:** Estimate annual storage needs
7. **Archive periodically:** Move very old checkouts to external storage

## Future Enhancements

Possible improvements you could add:

- **Renewal system:** Reuse existing images when students renew
- **Bulk download:** Admin can download all images for an instrument
- **Image comparison:** Side-by-side before/after condition views
- **Export reports:** Generate PDFs with condition images
- **Student upload:** Allow students to upload renewal images in-app
- **Video support:** Process and compress video files
- **Image recognition:** Auto-detect instrument damage

## Support

For issues or questions:
1. Check this guide first
2. Review logs in `logs/app.log`
3. Test with debug mode: `DEBUG = True` in config
4. Check GitHub issues or create new one

---

**Version:** 1.0  
**Last Updated:** January 3, 2026  
**System Requirements:** Python 3.11+, 5GB+ free disk space, 15GB Google Drive
