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

_download_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='drive_dl')  # shared pool for thumbnail downloads

_DRIVE_MAX_CONCURRENT = 6  # more than this and google rate limits us
_drive_concurrency_semaphore = threading.BoundedSemaphore(_DRIVE_MAX_CONCURRENT)
_DRIVE_SEMAPHORE_TIMEOUT = 30

_local = threading.local()  # googleapiclient isnt thread safe, one client per thread

_DRIVE_RETRY_STATUSES = {429, 500, 502, 503, 504}

_DRIVE_CONNECTION_ERRORS = (
    ConnectionError,
    socket.gaierror,
    http.client.RemoteDisconnected,
    http.client.IncompleteRead,
    http.client.BadStatusLine,
    ssl.SSLError,
)

import httplib2
import google_auth_httplib2
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload
from PIL import Image, UnidentifiedImageError

try:
    import pillow_heif  # type: ignore

    pillow_heif.register_heif_opener()
except Exception:
    pillow_heif = None  # iphone photos are heic, still works without it just no heic


class StorageManager:
    def __init__(self, app, upload_folder: str):
        self.app = app
        self.upload_folder = upload_folder

        self.compressed_dir = os.path.join(upload_folder, 'compressed')
        self.full_dir = os.path.join(upload_folder, 'full')
        os.makedirs(self.compressed_dir, exist_ok=True)
        os.makedirs(self.full_dir, exist_ok=True)
        self._drive_quota_cache = None

        cred_path = app.config.get('GOOGLE_SHEETS_CREDENTIALS_FILE', '')
        if not cred_path or not os.path.exists(cred_path):
            raise FileNotFoundError('Google service account JSON not found for storage manager')

        scope_lst = ['https://www.googleapis.com/auth/drive.readonly']  # read only, we never write to drive
        self.creds = Credentials.from_service_account_file(cred_path, scopes=scope_lst)

        self.quality = app.config.get('LOCAL_COMPRESSION_QUALITY', 85)
        self.max_width = app.config.get('LOCAL_COMPRESSION_MAX_WIDTH', 1920)
        self.max_height = app.config.get('LOCAL_COMPRESSION_MAX_HEIGHT', 1080)  # was 1920


    def _get_drive(self):
        if not getattr(_local, 'drive', None):
            authed = google_auth_httplib2.AuthorizedHttp(
                self.creds, http=httplib2.Http(timeout=45)  #default timeout is forever
            )
            _local.drive = build('drive', 'v3', http=authed, cache_discovery=False)
        return _local.drive

    def extract_file_ids(self, raw_links: str) -> List[str]:
        if not raw_links:
            return []

        bits = re.split(r'[;,\s]+', raw_links)
        found: List[str] = []
        for b in bits:
            if not b:
                continue

            if re.fullmatch(r'[A-Za-z0-9_-]{10,}', b):  # bare id
                found.append(b)
                continue

            mt = re.search(r'[?&]id=([A-Za-z0-9_-]+)', b)  # open?id= links from forms
            if mt:
                found.append(mt.group(1))
                continue

            mt = re.search(r'/d/([A-Za-z0-9_-]+)', b)  # /file/d/<id>/view links
            if mt:
                found.append(mt.group(1))
                continue
        seen = set()
        uniq = []
        for fid in found:
            if fid not in seen:
                uniq.append(fid)
                seen.add(fid)
        return uniq

    def process_checkout_images(self, drive_urls: str, instrument_uuid: str, checkout_date: datetime) -> Dict[str, object]:
        fids = self.extract_file_ids(drive_urls)
        local_paths = []
        cloud_file_ids = []
        failed = []

        if not fids:
            return {
                'storage_location': 'none',
                'local_paths': [],
                'cloud_file_ids': [],
                'failed_file_ids': [],
            }

        for idx, file_id in enumerate(fids):
            base = f"{instrument_uuid}_{checkout_date.strftime('%Y%m%d_%H%M%S')}_{idx}"  # idx so multiple photos dont overwrite each other
            ext = '.jpg'
            fullp = os.path.join(self.full_dir, f"{base}{ext}")
            tname = f"{base}_thumb.jpg"
            tpath = os.path.join(self.compressed_dir, tname)

            try:
                if self.download_from_drive(file_id, fullp):
                    try:
                        self._compress_image(fullp, tpath)  # only keep the thumb locally, full res stays in drive
                        local_paths.append(tname)
                        cloud_file_ids.append(file_id)
                    finally:
                        try:
                            if os.path.exists(fullp):
                                os.remove(fullp)
                        except OSError as cerr:
                            self.app.logger.warning(
                                f"Could not remove full-res image {fullp}: {cerr}"
                            )
                else:
                    failed.append(file_id)
                    self.app.logger.warning(f"Drive download returned False for {file_id}")
            except Exception as e:
                failed.append(file_id)
                self.app.logger.error(f"Failed to process Drive image {file_id}: {e}", exc_info=True)
                continue

        if failed:
            self.app.logger.warning(
                f"Partial image storage failure for instrument {instrument_uuid}: "
                f"{len(failed)}/{len(fids)} failed: {failed}"
            )

        return {
            'storage_location': 'drive_and_local' if local_paths else ('drive' if cloud_file_ids else 'none'),
            'local_paths': local_paths,
            'cloud_file_ids': cloud_file_ids,
            'failed_file_ids': failed,
        }


    def get_form_thumbnail(self, file_id: str, timeout: float = 30.0) -> Tuple[str, str]:
        tname = f"form_{file_id}.jpg"
        tpath = os.path.join(self.compressed_dir, tname)

        if os.path.exists(tpath):  #already cached on disk
            return tpath, tname

        tmp_full = os.path.join(self.full_dir, f"form_{file_id}.download")
        os.makedirs(os.path.dirname(tmp_full), exist_ok=True)

        fut = _download_pool.submit(self.download_from_drive, file_id, tmp_full)
        try:
            ok = fut.result(timeout=timeout)  # drive can hang, dont let the request hang w it
        except FuturesTimeoutError:
            self.app.logger.warning(f"Drive download timed out ({timeout}s) for {file_id}")
            fut.cancel()  # doesnt actually stop it if its already running
            try:
                if os.path.exists(tmp_full):
                    os.remove(tmp_full)
            except Exception:
                pass
            return '', ''


        if not ok:
            return '', ''


        try:
            self._compress_image(tmp_full, tpath)
        except Exception as e:
            self.app.logger.error(f"Failed to compress thumbnail for {file_id}: {e}")
            return '', ''
        finally:
            try:
                if os.path.exists(tmp_full):
                    os.remove(tmp_full)
            except Exception:
                pass

        return (tpath, tname) if os.path.exists(tpath) else ('', '')

    def download_from_drive(self, file_id: str, dest_path, max_attempts: int = 4) -> bool:
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        partp = f"{dest_path}.part"  # download to .part then rename so a half file never looks done

        def _cleanup_part():
            try:
                if os.path.exists(partp):
                    os.remove(partp)
            except OSError as cerr:
                self.app.logger.warning(
                    f"Could not remove partial download {partp}: {cerr}"
                )

        if not _drive_concurrency_semaphore.acquire(timeout=_DRIVE_SEMAPHORE_TIMEOUT):  # too many at once gets us rate limited
            self.app.logger.warning(
                f"Drive concurrency limit ({_DRIVE_MAX_CONCURRENT}) saturated for >{_DRIVE_SEMAPHORE_TIMEOUT}s "
                f"while waiting to download {file_id} — declining to overload the API"
            )
            return False


        try:
            for attempt in range(max_attempts):
                retry_s = 0

                try:
                    req = self._get_drive().files().get_media(fileId=file_id)
                    with io.FileIO(partp, 'wb') as fh:
                        dl = MediaIoBaseDownload(fh, req)
                        finished = False
                        while not finished:
                            _, finished = dl.next_chunk()
                    nbytes = os.path.getsize(partp) if os.path.exists(partp) else 0
                    if nbytes == 0:  # drive sometimes gives 0 bytes, just retry
                        self.app.logger.warning(
                            f"Drive download for {file_id} produced 0 bytes (attempt {attempt + 1}/{max_attempts})"
                        )
                        _cleanup_part()
                    else:
                        os.replace(partp, dest_path)
                        return True
                except (socket.timeout, TimeoutError):
                    self.app.logger.warning(
                        f"Drive download timed out for {file_id} (attempt {attempt + 1}/{max_attempts})"
                    )
                    _cleanup_part()
                except HttpError as e:
                    _cleanup_part()
                    code = getattr(e.resp, 'status', None)
                    if code not in _DRIVE_RETRY_STATUSES:
                        self.app.logger.error(
                            f"Drive download non-retryable error {code} for {file_id}: {e}"
                        )
                        return False
                    try:
                        ra = e.resp.get('retry-after') if hasattr(e.resp, 'get') else None
                        if ra:
                            retry_s = max(0, int(ra))
                    except (TypeError, ValueError):
                        retry_s = 0
                    self.app.logger.warning(
                        f"Drive HTTP {code} for {file_id} (attempt {attempt + 1}/{max_attempts}"
                        + (f", retry-after={retry_s}s" if retry_s else "")
                        + ")"
                    )
                except _DRIVE_CONNECTION_ERRORS as e:
                    self.app.logger.warning(
                        f"Drive connection error for {file_id} ({type(e).__name__}: {e}) "
                        f"(attempt {attempt + 1}/{max_attempts})"
                    )
                    _cleanup_part()
                    _local.drive = None
                except Exception as e:
                    self.app.logger.error(
                        f"Drive download failed for {file_id}: {e}", exc_info=True
                    )
                    _cleanup_part()
                    return False



                if attempt < max_attempts - 1:
                    wait = max(retry_s, (2 ** attempt) + random.uniform(0, 0.5))  # wait = 2 ** attempt
                    wait = min(wait, 60)  #cap at a minute
                    time.sleep(wait)


            _cleanup_part()
            self.app.logger.error(f"Drive download exhausted {max_attempts} attempts for {file_id}")
            return False
        finally:
            _drive_concurrency_semaphore.release()


    def _fetch_drive_quota(self):
        if self._drive_quota_cache is not None:
            when, total_gb, used_gb, unlimited = self._drive_quota_cache
            if time.time() - when < 60:  # only hit the api once a min
                return total_gb, used_gb, unlimited

        if not _drive_concurrency_semaphore.acquire(timeout=2):
            self.app.logger.info(
                "Drive concurrency saturated; skipping live quota fetch this tick"
            )
            self._drive_quota_cache = (time.time(), None, None, False)
            return None, None, False


        try:
            drive = self._get_drive()
            abt = drive.about().get(fields='storageQuota').execute(num_retries=2)
            q = abt.get('storageQuota', {}) or {}
            lim_raw = q.get('limit')
            lim = int(lim_raw) if lim_raw is not None else -1  # no limit field = unlimited (workspace accounts)
            unlimited = lim < 0
            used_b = int(q.get('usage', 0))
            total_gb = None if unlimited else round(lim / (1024 ** 3), 2)
            used_gb = round(used_b / (1024 ** 3), 2)
            self._drive_quota_cache = (time.time(), total_gb, used_gb, unlimited)
            return total_gb, used_gb, unlimited
        except _DRIVE_CONNECTION_ERRORS as e:
            self.app.logger.warning(
                f"Drive quota fetch failed with connection error ({type(e).__name__}): {e}"
            )
            _local.drive = None
            self._drive_quota_cache = (time.time(), None, None, False)
            return None, None, False
        except Exception as e:
            self.app.logger.warning(f"Could not fetch Drive storage quota: {e}")
            self._drive_quota_cache = (time.time(), None, None, False)
            return None, None, False
        finally:
            _drive_concurrency_semaphore.release()

    def get_storage_summary(self):
        total, used, free = shutil.disk_usage(self.upload_folder)
        total_gb = round(total / (1024 ** 3), 2)
        free_gb = round(free / (1024 ** 3), 2)
        used_gb = round(used / (1024 ** 3), 2)
        pct = int((used / total) * 100) if total else 0

        d_total, d_used, d_unlim = self._fetch_drive_quota()
        cfg_lim = self.app.config.get('GOOGLE_DRIVE_STORAGE_LIMIT_GB', 15)
        if cfg_lim == 0:  # 0 in config = treat as unlimited
            d_unlim = True
        if d_unlim:
            d_used = d_used if d_used is not None else 0
            d_total = None
            d_free = None
            d_pct = 0
        else:
            if d_total is None:
                d_total = cfg_lim
            if d_used is None:
                d_used = 0
            d_free = max(0.0, d_total - d_used)
            d_pct = int((d_used / d_total) * 100) if d_total else 0

        n_thumbs = len([f for f in os.listdir(self.compressed_dir) if os.path.isfile(os.path.join(self.compressed_dir, f))])

        warns = []
        if free_gb < self.app.config.get('LOCAL_STORAGE_WARNING_THRESHOLD_GB', 5):
            warns.append('Local storage is running low. Consider cleaning up old thumbnails.')
        if not d_unlim and d_pct >= self.app.config.get('GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT', 80):
            warns.append('Google Drive usage is near the configured threshold.')

        return {
            'drive': {
                'percent_used': d_pct,
                'used_gb': d_used,
                'total_gb': d_total,
                'free_gb': d_free,
                'unlimited': d_unlim,
            },
            'local': {
                'percent_used': pct,
                'used_gb': used_gb,
                'total_gb': total_gb,
                'free_gb': free_gb,
            },
            'file_counts': {
                'local_compressed': n_thumbs,
                'cloud_references': n_thumbs,  # same thing for now
            },
            'warnings': warns,
            'recommendations': [],
        }

    def _compress_image(self, source_path: str, dest_path: str) -> None:
        try:
            with Image.open(source_path) as img:
                img = img.convert('RGB')  # png w alpha cant save as jpeg
                img.thumbnail((self.max_width, self.max_height))  # thumbnail keeps aspect ratio, resize doesnt
                img.save(dest_path, format='JPEG', quality=self.quality, optimize=True)
        except UnidentifiedImageError as e:
            self.app.logger.error("Unsupported image format (install pillow-heif for HEIC)")
            raise RuntimeError("Unsupported image format (install pillow-heif for HEIC)") from e


def init_storage_manager(app, upload_folder: str) -> StorageManager:
    return StorageManager(app, upload_folder)
