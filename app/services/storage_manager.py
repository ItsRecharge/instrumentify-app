"""
Storage manager for Google Drive images and local thumbnails.

Provides helpers to download Google Form uploads with a service account,
compress them for thumbnail display, and expose simple storage metrics.
"""
import http.client
import io
import os
import random
import re
import shutil
import socket
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from datetime import datetime
from typing import List, Tuple, Dict

# Shared pool for Drive downloads — keeps web workers free during I/O waits
_download_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='drive_dl')

# Process-wide concurrency cap on Drive operations. Synchronous callers
# (process_checkout_images on the request path, _fetch_drive_quota on the
# dashboard) and async pool callers all acquire this before talking to Drive,
# so a burst of admin actions can't open 20+ connections at once and trigger
# Google's per-IP rate limit. Set just above the pool's max_workers so the
# pool can fully utilize itself without starving sync callers.
_DRIVE_MAX_CONCURRENT = 6
_drive_concurrency_semaphore = threading.BoundedSemaphore(_DRIVE_MAX_CONCURRENT)
# Maximum seconds we'll wait for a slot before giving up. Keeps a flooded
# request thread from hanging indefinitely behind the semaphore.
_DRIVE_SEMAPHORE_TIMEOUT = 30

# Per-thread Drive service storage — httplib2.Http is not thread-safe for concurrent use
_local = threading.local()

_DRIVE_RETRY_STATUSES = {429, 500, 502, 503, 504}

# Connection-level exceptions that look like "Drive refused the connection"
# but are typically transient. Currently we'd return False without retrying;
# now they go through the same backoff-and-retry path as 5xx responses.
_DRIVE_CONNECTION_ERRORS = (
    ConnectionError,             # ConnectionRefused/Reset/Aborted/BrokenPipe
    socket.gaierror,             # DNS resolution failed
    http.client.RemoteDisconnected,
    http.client.IncompleteRead,
    http.client.BadStatusLine,
    ssl.SSLError,                # TLS handshake / mid-stream SSL failure
)

import httplib2
import google_auth_httplib2
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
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
        # Cached Drive quota: (timestamp, total_gb, used_gb). 60s TTL.
        self._drive_quota_cache = None

        creds_file = app.config.get('GOOGLE_SHEETS_CREDENTIALS_FILE', '')
        if not creds_file or not os.path.exists(creds_file):
            raise FileNotFoundError('Google service account JSON not found for storage manager')

        scopes = ['https://www.googleapis.com/auth/drive.readonly']
        self.creds = Credentials.from_service_account_file(creds_file, scopes=scopes)

        # Image settings from config
        self.quality = app.config.get('LOCAL_COMPRESSION_QUALITY', 85)
        self.max_width = app.config.get('LOCAL_COMPRESSION_MAX_WIDTH', 1920)
        self.max_height = app.config.get('LOCAL_COMPRESSION_MAX_HEIGHT', 1080)

    def _get_drive(self):
        """Return a per-thread Drive service. httplib2.Http is not thread-safe."""
        if not getattr(_local, 'drive', None):
            http = google_auth_httplib2.AuthorizedHttp(
                self.creds, http=httplib2.Http(timeout=45)
            )
            _local.drive = build('drive', 'v3', http=http, cache_discovery=False)
        return _local.drive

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

        The return dict includes `failed_file_ids` listing any Drive IDs that
        failed to download or compress, so callers can surface partial failures
        to the admin instead of silently logging them.
        """
        file_ids = self.extract_file_ids(drive_urls)
        local_paths = []
        cloud_file_ids = []
        failed_file_ids = []

        if not file_ids:
            return {
                'storage_location': 'none',
                'local_paths': [],
                'cloud_file_ids': [],
                'failed_file_ids': [],
            }

        for idx, file_id in enumerate(file_ids):
            base_name = f"{instrument_uuid}_{checkout_date.strftime('%Y%m%d_%H%M%S')}_{idx}"
            full_ext = '.jpg'
            full_path = os.path.join(self.full_dir, f"{base_name}{full_ext}")
            thumb_name = f"{base_name}_thumb.jpg"
            thumb_path = os.path.join(self.compressed_dir, thumb_name)

            try:
                if self.download_from_drive(file_id, full_path):
                    try:
                        self._compress_image(full_path, thumb_path)
                        local_paths.append(thumb_name)
                        cloud_file_ids.append(file_id)
                    finally:
                        # Keep only the thumbnail. The full-res file is recoverable
                        # from Drive via cloud_file_ids if it's ever needed again,
                        # so leaving multi-MB JPEGs on local disk would silently
                        # fill the volume over many checkouts.
                        try:
                            if os.path.exists(full_path):
                                os.remove(full_path)
                        except OSError as cleanup_err:
                            self.app.logger.warning(
                                f"Could not remove full-res image {full_path}: {cleanup_err}"
                            )
                else:
                    failed_file_ids.append(file_id)
                    self.app.logger.warning(f"Drive download returned False for {file_id}")
            except Exception as e:
                failed_file_ids.append(file_id)
                self.app.logger.error(f"Failed to process Drive image {file_id}: {e}", exc_info=True)
                continue

        if failed_file_ids:
            # Audit the misses so disputes can be reconstructed later.
            self.app.logger.warning(
                f"Partial image storage failure for instrument {instrument_uuid}: "
                f"{len(failed_file_ids)}/{len(file_ids)} failed: {failed_file_ids}"
            )

        return {
            'storage_location': 'drive_and_local' if local_paths else ('drive' if cloud_file_ids else 'none'),
            'local_paths': local_paths,
            'cloud_file_ids': cloud_file_ids,
            'failed_file_ids': failed_file_ids,
        }

    def get_form_thumbnail(self, file_id: str, timeout: float = 30.0) -> Tuple[str, str]:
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

    def download_from_drive(self, file_id: str, dest_path, max_attempts: int = 4) -> bool:
        """Download a Drive file to dest_path. Returns True on success.

        Streams to a sibling `.part` file and only renames into place once the
        download completes. Retry strategy is tuned to avoid the most common
        causes of Google refusing the connection:
          - Connection-level errors (refused/reset/RemoteDisconnected/SSL)
            are retried — they're almost always transient.
          - 429 / 503 responses honor Google's `Retry-After` header so we don't
            hammer back at 1-second intervals when Google asks for 60s.
          - All Drive ops acquire a process-wide concurrency semaphore so a
            burst of admin actions can't open more sockets than Google's per-IP
            limit allows.

        On any failure the partial file is removed, so callers never see a
        half-written or zero-byte file masquerading as a successful download.
        """
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        part_path = f"{dest_path}.part"

        def _cleanup_part():
            try:
                if os.path.exists(part_path):
                    os.remove(part_path)
            except OSError as cleanup_err:
                self.app.logger.warning(
                    f"Could not remove partial download {part_path}: {cleanup_err}"
                )

        # Acquire the process-wide concurrency slot before we even open a
        # socket. If the pool is saturated we wait up to _DRIVE_SEMAPHORE_TIMEOUT
        # rather than hanging the request thread forever.
        if not _drive_concurrency_semaphore.acquire(timeout=_DRIVE_SEMAPHORE_TIMEOUT):
            self.app.logger.warning(
                f"Drive concurrency limit ({_DRIVE_MAX_CONCURRENT}) saturated for >{_DRIVE_SEMAPHORE_TIMEOUT}s "
                f"while waiting to download {file_id} — declining to overload the API"
            )
            return False

        try:
            for attempt in range(max_attempts):
                # If a previous attempt told us to wait, honor it before retrying.
                retry_after_seconds = 0

                try:
                    request = self._get_drive().files().get_media(fileId=file_id)
                    with io.FileIO(part_path, 'wb') as fh:
                        downloader = MediaIoBaseDownload(fh, request)
                        done = False
                        while not done:
                            _, done = downloader.next_chunk()
                    # Reject empty downloads — Drive shouldn't return 0 bytes
                    # for a real file. Either the file ID is wrong or the
                    # stream broke silently.
                    size = os.path.getsize(part_path) if os.path.exists(part_path) else 0
                    if size == 0:
                        self.app.logger.warning(
                            f"Drive download for {file_id} produced 0 bytes (attempt {attempt + 1}/{max_attempts})"
                        )
                        _cleanup_part()
                    else:
                        os.replace(part_path, dest_path)
                        return True
                except (socket.timeout, TimeoutError):
                    self.app.logger.warning(
                        f"Drive download timed out for {file_id} (attempt {attempt + 1}/{max_attempts})"
                    )
                    _cleanup_part()
                except HttpError as e:
                    _cleanup_part()
                    status = getattr(e.resp, 'status', None)
                    if status not in _DRIVE_RETRY_STATUSES:
                        self.app.logger.error(
                            f"Drive download non-retryable error {status} for {file_id}: {e}"
                        )
                        return False
                    # Honor Retry-After if Google sent one. The header may be
                    # an integer (seconds) or an HTTP-date; we only handle
                    # seconds here since Google Drive uses seconds in practice.
                    try:
                        ra = e.resp.get('retry-after') if hasattr(e.resp, 'get') else None
                        if ra:
                            retry_after_seconds = max(0, int(ra))
                    except (TypeError, ValueError):
                        retry_after_seconds = 0
                    self.app.logger.warning(
                        f"Drive HTTP {status} for {file_id} (attempt {attempt + 1}/{max_attempts}"
                        + (f", retry-after={retry_after_seconds}s" if retry_after_seconds else "")
                        + ")"
                    )
                except _DRIVE_CONNECTION_ERRORS as e:
                    # This is the "Drive refused the connection" case. Almost
                    # always transient; previously we returned False without
                    # retrying, which is exactly the wrong behavior.
                    self.app.logger.warning(
                        f"Drive connection error for {file_id} ({type(e).__name__}: {e}) "
                        f"(attempt {attempt + 1}/{max_attempts})"
                    )
                    _cleanup_part()
                    # If the per-thread Drive service is in a bad state after
                    # a connection failure, drop it so the next attempt rebuilds
                    # the underlying httplib2.Http connection.
                    _local.drive = None
                except Exception as e:
                    # Truly unexpected — don't retry blindly.
                    self.app.logger.error(
                        f"Drive download failed for {file_id}: {e}", exc_info=True
                    )
                    _cleanup_part()
                    return False

                if attempt < max_attempts - 1:
                    # Backoff: max(retry-after, exponential w/ jitter). Cap at
                    # 60s so a misconfigured server can't wedge the worker.
                    backoff = max(retry_after_seconds, (2 ** attempt) + random.uniform(0, 0.5))
                    backoff = min(backoff, 60)
                    time.sleep(backoff)

            # Make sure no .part file is left behind after the final attempt.
            _cleanup_part()
            self.app.logger.error(f"Drive download exhausted {max_attempts} attempts for {file_id}")
            return False
        finally:
            _drive_concurrency_semaphore.release()

    def _fetch_drive_quota(self):
        """Return (total_gb, used_gb, unlimited) from Drive, or (None, None, False) on failure.

        Cached for 60s to avoid hammering the Drive API on every dashboard hit.
        Also acquires the shared Drive concurrency slot so a dashboard refresh
        during heavy checkout traffic can't push us past the per-IP rate limit.
        `unlimited` is True when the Drive API reports no storage cap (Google Workspace unlimited).
        """
        if self._drive_quota_cache is not None:
            ts, total_gb, used_gb, unlimited = self._drive_quota_cache
            if time.time() - ts < 60:
                return total_gb, used_gb, unlimited

        # Don't hold the dashboard hostage if Drive is saturated — fall back
        # to the cached/configured value rather than queuing.
        if not _drive_concurrency_semaphore.acquire(timeout=2):
            self.app.logger.info(
                "Drive concurrency saturated; skipping live quota fetch this tick"
            )
            self._drive_quota_cache = (time.time(), None, None, False)
            return None, None, False

        try:
            drive = self._get_drive()
            # num_retries inside googleapiclient handles 429/503 with its own
            # exponential backoff in addition to ours.
            about = drive.about().get(fields='storageQuota').execute(num_retries=2)
            quota = about.get('storageQuota', {}) or {}
            # Google Workspace unlimited accounts omit the 'limit' key or return -1.
            raw_limit = quota.get('limit')
            limit_bytes = int(raw_limit) if raw_limit is not None else -1
            unlimited = limit_bytes < 0
            usage_bytes = int(quota.get('usage', 0))
            total_gb = None if unlimited else round(limit_bytes / (1024 ** 3), 2)
            used_gb = round(usage_bytes / (1024 ** 3), 2)
            self._drive_quota_cache = (time.time(), total_gb, used_gb, unlimited)
            return total_gb, used_gb, unlimited
        except _DRIVE_CONNECTION_ERRORS as e:
            self.app.logger.warning(
                f"Drive quota fetch failed with connection error ({type(e).__name__}): {e}"
            )
            # Drop the per-thread client so the next attempt rebuilds the
            # underlying TLS connection.
            _local.drive = None
            self._drive_quota_cache = (time.time(), None, None, False)
            return None, None, False
        except Exception as e:
            self.app.logger.warning(f"Could not fetch Drive storage quota: {e}")
            # Cache the failure briefly so we don't retry on every page render
            self._drive_quota_cache = (time.time(), None, None, False)
            return None, None, False
        finally:
            _drive_concurrency_semaphore.release()

    def get_storage_summary(self):
        """Compute a lightweight storage summary for dashboard display."""
        # Local disk usage
        total, used, free = shutil.disk_usage(self.upload_folder)
        total_gb = round(total / (1024 ** 3), 2)
        free_gb = round(free / (1024 ** 3), 2)
        used_gb = round(used / (1024 ** 3), 2)
        percent_used = int((used / total) * 100) if total else 0

        # Drive usage — ask Drive directly so the dashboard reflects reality.
        # Cached on the instance for 60s to avoid hammering the API.
        drive_total_gb, drive_used_gb, drive_unlimited = self._fetch_drive_quota()
        config_limit = self.app.config.get('GOOGLE_DRIVE_STORAGE_LIMIT_GB', 15)
        # Config value of 0 means "unlimited" (e.g. Google Workspace).
        if config_limit == 0:
            drive_unlimited = True
        if drive_unlimited:
            drive_used_gb = drive_used_gb if drive_used_gb is not None else 0
            drive_total_gb = None
            drive_free_gb = None
            drive_percent_used = 0
        else:
            if drive_total_gb is None:
                drive_total_gb = config_limit
            if drive_used_gb is None:
                drive_used_gb = 0
            drive_free_gb = max(0.0, drive_total_gb - drive_used_gb)
            drive_percent_used = int((drive_used_gb / drive_total_gb) * 100) if drive_total_gb else 0

        # File counts
        local_compressed = len([f for f in os.listdir(self.compressed_dir) if os.path.isfile(os.path.join(self.compressed_dir, f))])

        warnings = []
        if free_gb < self.app.config.get('LOCAL_STORAGE_WARNING_THRESHOLD_GB', 5):
            warnings.append('Local storage is running low. Consider cleaning up old thumbnails.')
        if not drive_unlimited and drive_percent_used >= self.app.config.get('GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT', 80):
            warnings.append('Google Drive usage is near the configured threshold.')

        return {
            'drive': {
                'percent_used': drive_percent_used,
                'used_gb': drive_used_gb,
                'total_gb': drive_total_gb,
                'free_gb': drive_free_gb,
                'unlimited': drive_unlimited,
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
