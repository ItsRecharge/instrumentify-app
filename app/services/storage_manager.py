"""
Storage manager for Google Drive images and local thumbnails.

Provides helpers to download Google Form uploads with a service account,
compress them for thumbnail display, and expose simple storage metrics.
"""
import io
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from datetime import datetime
from typing import List, Tuple, Dict

# Shared pool for Drive downloads — keeps web workers free during I/O waits
_download_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='drive_dl')

from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from PIL import Image, UnidentifiedImageError

# Optional HEIC/HEIF support for iPhone uploads
try:
    import pillow_heif  # type: ignore

    pillow_heif.register_heif_opener()
except Exception:
    pillow_heif = None


class StorageManager:
    """Handle Drive downloads, thumbnail generation, and simple stats."""

    def __init__(self, app, upload_folder: str):
        self.app = app
        self.upload_folder = upload_folder
        self.compressed_dir = os.path.join(upload_folder, 'compressed')
        self.full_dir = os.path.join(upload_folder, 'full')
        os.makedirs(self.compressed_dir, exist_ok=True)
        os.makedirs(self.full_dir, exist_ok=True)

        creds_file = app.config.get('GOOGLE_SHEETS_CREDENTIALS_FILE', '')
        if not creds_file or not os.path.exists(creds_file):
            raise FileNotFoundError('Google service account JSON not found for storage manager')

        scopes = ['https://www.googleapis.com/auth/drive.readonly']
        self.creds = Credentials.from_service_account_file(creds_file, scopes=scopes)
        # cache_discovery=False suppresses a warning and avoids disk writes
        self.drive = build('drive', 'v3', credentials=self.creds, cache_discovery=False)

        # Image settings from config
        self.quality = app.config.get('LOCAL_COMPRESSION_QUALITY', 85)
        self.max_width = app.config.get('LOCAL_COMPRESSION_MAX_WIDTH', 1920)
        self.max_height = app.config.get('LOCAL_COMPRESSION_MAX_HEIGHT', 1080)

    # ---------------------------
    # Public helpers
    # ---------------------------
    def extract_file_ids(self, raw_links: str) -> List[str]:
        """Parse Google Drive file IDs from a raw link string."""
        if not raw_links:
            return []

        pieces = re.split(r'[;,\s]+', raw_links)
        ids: List[str] = []
        for piece in pieces:
            if not piece:
                continue

            # Direct ID
            if re.fullmatch(r'[A-Za-z0-9_-]{10,}', piece):
                ids.append(piece)
                continue

            # URLs with id= or /d/<id>/ patterns
            m = re.search(r'[?&]id=([A-Za-z0-9_-]+)', piece)
            if m:
                ids.append(m.group(1))
                continue

            m = re.search(r'/d/([A-Za-z0-9_-]+)', piece)
            if m:
                ids.append(m.group(1))
                continue
        # Remove duplicates while preserving order
        seen = set()
        unique_ids = []
        for fid in ids:
            if fid not in seen:
                unique_ids.append(fid)
                seen.add(fid)
        return unique_ids

    def process_checkout_images(self, drive_urls: str, instrument_uuid: str, checkout_date: datetime) -> Dict[str, object]:
        """
        Download Drive images, generate compressed thumbnails, and return references
        for storage in checkout history.
        """
        file_ids = self.extract_file_ids(drive_urls)
        local_paths = []
        cloud_file_ids = []

        if not file_ids:
            return {
                'storage_location': 'none',
                'local_paths': [],
                'cloud_file_ids': [],
            }

        for idx, file_id in enumerate(file_ids):
            base_name = f"{instrument_uuid}_{checkout_date.strftime('%Y%m%d_%H%M%S')}_{idx}"
            full_ext = '.jpg'
            full_path = os.path.join(self.full_dir, f"{base_name}{full_ext}")
            thumb_name = f"{base_name}_thumb.jpg"
            thumb_path = os.path.join(self.compressed_dir, thumb_name)

            try:
                if self.download_from_drive(file_id, full_path):
                    self._compress_image(full_path, thumb_path)
                    local_paths.append(thumb_name)
                    cloud_file_ids.append(file_id)
            except Exception as e:
                self.app.logger.error(f"Failed to process Drive image {file_id}: {e}")
                continue

        return {
            'storage_location': 'drive_and_local' if local_paths else 'drive',
            'local_paths': local_paths,
            'cloud_file_ids': cloud_file_ids,
        }

    def get_form_thumbnail(self, file_id: str, timeout: float = 10.0) -> Tuple[str, str]:
        """Return (path, filename) for a Drive thumbnail, downloading if needed.

        Downloads are dispatched to a shared thread pool so this method blocks
        the caller for at most `timeout` seconds instead of an unbounded wait.
        """
        thumb_name = f"form_{file_id}.jpg"
        thumb_path = os.path.join(self.compressed_dir, thumb_name)

        if os.path.exists(thumb_path):
            return thumb_path, thumb_name

        temp_full = os.path.join(self.full_dir, f"form_{file_id}.download")
        os.makedirs(os.path.dirname(temp_full), exist_ok=True)

        future = _download_pool.submit(self.download_from_drive, file_id, temp_full)
        try:
            success = future.result(timeout=timeout)
        except FuturesTimeoutError:
            self.app.logger.warning(f"Drive download timed out ({timeout}s) for {file_id}")
            future.cancel()
            try:
                if os.path.exists(temp_full):
                    os.remove(temp_full)
            except Exception:
                pass
            return '', ''

        if not success:
            return '', ''

        try:
            self._compress_image(temp_full, thumb_path)
        except Exception as e:
            self.app.logger.error(f"Failed to compress thumbnail for {file_id}: {e}")
            return '', ''
        finally:
            try:
                if os.path.exists(temp_full):
                    os.remove(temp_full)
            except Exception:
                pass

        return (thumb_path, thumb_name) if os.path.exists(thumb_path) else ('', '')

    def download_from_drive(self, file_id: str, dest_path) -> bool:
        """Download a Drive file to dest_path. Returns True on success."""
        try:
            request = self.drive.files().get_media(fileId=file_id)
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
            with io.FileIO(dest_path, 'wb') as fh:
                downloader = MediaIoBaseDownload(fh, request)
                done = False
                while not done:
                    _, done = downloader.next_chunk()
            return os.path.exists(dest_path)
        except Exception as e:
            self.app.logger.error(f"Drive download failed for {file_id}: {e}")
            return False

    def get_storage_summary(self):
        """Compute a lightweight storage summary for dashboard display."""
        # Local disk usage
        total, used, free = shutil.disk_usage(self.upload_folder)
        total_gb = round(total / (1024 ** 3), 2)
        free_gb = round(free / (1024 ** 3), 2)
        used_gb = round(used / (1024 ** 3), 2)
        percent_used = int((used / total) * 100) if total else 0

        # Simple Drive estimate based on configured quota
        drive_total_gb = self.app.config.get('GOOGLE_DRIVE_STORAGE_LIMIT_GB', 15)
        drive_used_gb = 0
        drive_free_gb = drive_total_gb - drive_used_gb
        drive_percent_used = int((drive_used_gb / drive_total_gb) * 100) if drive_total_gb else 0

        # File counts
        local_compressed = len([f for f in os.listdir(self.compressed_dir) if os.path.isfile(os.path.join(self.compressed_dir, f))])

        warnings = []
        if free_gb < self.app.config.get('LOCAL_STORAGE_WARNING_THRESHOLD_GB', 5):
            warnings.append('Local storage is running low. Consider cleaning up old thumbnails.')
        if drive_percent_used >= self.app.config.get('GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT', 80):
            warnings.append('Google Drive usage is near the configured threshold.')

        return {
            'drive': {
                'percent_used': drive_percent_used,
                'used_gb': drive_used_gb,
                'total_gb': drive_total_gb,
                'free_gb': drive_free_gb,
            },
            'local': {
                'percent_used': percent_used,
                'used_gb': used_gb,
                'total_gb': total_gb,
                'free_gb': free_gb,
            },
            'file_counts': {
                'local_compressed': local_compressed,
                'cloud_references': local_compressed,
            },
            'warnings': warnings,
            'recommendations': [],
        }

    # ---------------------------
    # Internals
    # ---------------------------
    def _compress_image(self, source_path: str, dest_path: str) -> None:
        """Compress and resize an image for thumbnails, handling HEIC if available."""
        try:
            with Image.open(source_path) as img:
                img = img.convert('RGB')
                img.thumbnail((self.max_width, self.max_height))
                img.save(dest_path, format='JPEG', quality=self.quality, optimize=True)
        except UnidentifiedImageError as e:
            # If HEIC support is missing, log a clear hint
            self.app.logger.error("Unsupported image format (install pillow-heif for HEIC)")
            raise RuntimeError("Unsupported image format (install pillow-heif for HEIC)") from e


def init_storage_manager(app, upload_folder: str) -> StorageManager:
    """Factory used by app.py to initialize the storage manager."""
    return StorageManager(app, upload_folder)
