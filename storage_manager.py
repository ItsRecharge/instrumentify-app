"""
Intelligent Storage Management Module

Manages image storage between local server and Google Drive to optimize
limited cloud storage while maintaining image quality for important files.

Features:
- Monitors Google Drive and local storage usage
- Downloads images from Google Drive file upload links
- Compresses images for local storage
- Prioritizes recent/important images for full-resolution cloud storage
- Automatically rebalances storage when needed
"""

import os
import re
import shutil
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import requests
from PIL import Image
import io

# Import config (will be set by app.py)
GOOGLE_SHEETS_ENABLED = False
GOOGLE_SHEETS_CREDENTIALS_FILE = ''
GOOGLE_DRIVE_STORAGE_LIMIT_GB = 15
GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT = 80
LOCAL_STORAGE_WARNING_THRESHOLD_GB = 5
CLOUD_STORAGE_PRIORITY_PERCENT = 30
LOCAL_COMPRESSION_QUALITY = 85
LOCAL_COMPRESSION_MAX_WIDTH = 1920
LOCAL_COMPRESSION_MAX_HEIGHT = 1080
PRIORITY_IMAGE_AGE_DAYS = 365
AUTO_CLEANUP_ENABLED = True
AUTO_CLEANUP_THRESHOLD_PERCENT = 90
MIN_IMAGE_RETENTION_DAYS = 180

logger = logging.getLogger(__name__)


class StorageManager:
    """Manages intelligent storage distribution between Google Drive and local server"""
    
    def __init__(self, upload_folder: str, config: dict):
        """
        Initialize storage manager
        
        Args:
            upload_folder: Path to local uploads directory
            config: Dictionary of configuration values
        """
        self.upload_folder = Path(upload_folder)
        self.config = config
        
        # Create subdirectories
        self.local_compressed_folder = self.upload_folder / 'compressed'
        self.local_full_folder = self.upload_folder / 'full'
        self.cloud_metadata_folder = self.upload_folder / 'cloud_metadata'
        
        for folder in [self.local_compressed_folder, self.local_full_folder, self.cloud_metadata_folder]:
            folder.mkdir(parents=True, exist_ok=True)
    
    def get_local_storage_info(self) -> Dict[str, float]:
        """
        Get local storage information
        
        Returns:
            Dict with total_gb, used_gb, free_gb, percent_used
        """
        try:
            stat = shutil.disk_usage(self.upload_folder)
            total_gb = stat.total / (1024**3)
            used_gb = stat.used / (1024**3)
            free_gb = stat.free / (1024**3)
            percent_used = (used_gb / total_gb) * 100 if total_gb > 0 else 0
            
            return {
                'total_gb': round(total_gb, 2),
                'used_gb': round(used_gb, 2),
                'free_gb': round(free_gb, 2),
                'percent_used': round(percent_used, 2)
            }
        except Exception as e:
            logger.error(f"Error getting local storage info: {e}")
            return {'total_gb': 0, 'used_gb': 0, 'free_gb': 0, 'percent_used': 0}
    
    def get_drive_storage_info(self) -> Dict[str, float]:
        """
        Get Google Drive storage information using Drive API
        
        Returns:
            Dict with total_gb, used_gb, free_gb, percent_used
        """
        if not self.config.get('GOOGLE_SHEETS_ENABLED', False):
            return {'total_gb': 0, 'used_gb': 0, 'free_gb': 0, 'percent_used': 0}
        
        try:
            from google.oauth2.service_account import Credentials
            import googleapiclient.discovery
            
            creds = Credentials.from_service_account_file(
                self.config.get('GOOGLE_SHEETS_CREDENTIALS_FILE'),
                scopes=['https://www.googleapis.com/auth/drive.readonly']
            )
            
            service = googleapiclient.discovery.build('drive', 'v3', credentials=creds)
            about = service.about().get(fields='storageQuota').execute()
            
            quota = about.get('storageQuota', {})
            total_bytes = int(quota.get('limit', 0))
            used_bytes = int(quota.get('usage', 0))
            
            total_gb = total_bytes / (1024**3)
            used_gb = used_bytes / (1024**3)
            free_gb = total_gb - used_gb
            percent_used = (used_gb / total_gb) * 100 if total_gb > 0 else 0
            
            return {
                'total_gb': round(total_gb, 2),
                'used_gb': round(used_gb, 2),
                'free_gb': round(free_gb, 2),
                'percent_used': round(percent_used, 2)
            }
        except Exception as e:
            logger.error(f"Error getting Drive storage info: {e}")
            # Fallback to config limit
            limit_gb = self.config.get('GOOGLE_DRIVE_STORAGE_LIMIT_GB', 15)
            return {
                'total_gb': limit_gb,
                'used_gb': 0,
                'free_gb': limit_gb,
                'percent_used': 0
            }
    
    def extract_drive_file_ids(self, drive_url: str) -> List[str]:
        """
        Extract Google Drive file IDs from various URL formats
        
        Supports:
        - https://drive.google.com/file/d/FILE_ID/view
        - https://drive.google.com/open?id=FILE_ID
        - https://drive.google.com/uc?id=FILE_ID
        
        Args:
            drive_url: Google Drive URL or comma-separated URLs
            
        Returns:
            List of file IDs
        """
        file_ids = []
        
        if not drive_url:
            return file_ids
        
        # Split by comma for multiple URLs
        urls = [url.strip() for url in drive_url.split(',')]
        
        for url in urls:
            # Try different patterns
            patterns = [
                r'drive\.google\.com/file/d/([a-zA-Z0-9_-]+)',
                r'drive\.google\.com/open\?id=([a-zA-Z0-9_-]+)',
                r'drive\.google\.com/uc\?id=([a-zA-Z0-9_-]+)',
                r'id=([a-zA-Z0-9_-]+)',
            ]
            
            for pattern in patterns:
                match = re.search(pattern, url)
                if match:
                    file_ids.append(match.group(1))
                    break
        
        return file_ids
    
    def download_from_drive(self, file_id: str, destination: Path) -> bool:
        """
        Download a file from Google Drive
        
        Args:
            file_id: Google Drive file ID
            destination: Local path to save file
            
        Returns:
            True if successful, False otherwise
        """
        try:
            # Use the Drive API export/download endpoint
            download_url = f"https://drive.google.com/uc?export=download&id={file_id}"
            
            session = requests.Session()
            response = session.get(download_url, stream=True)
            
            # Handle Google's virus scan warning for large files
            for key, value in response.cookies.items():
                if key.startswith('download_warning'):
                    download_url = f"https://drive.google.com/uc?export=download&confirm={value}&id={file_id}"
                    response = session.get(download_url, stream=True)
                    break
            
            if response.status_code == 200:
                destination.parent.mkdir(parents=True, exist_ok=True)
                with open(destination, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=8192):
                        if chunk:
                            f.write(chunk)
                logger.info(f"Downloaded file from Drive: {file_id} -> {destination}")
                return True
            else:
                logger.error(f"Failed to download file {file_id}: HTTP {response.status_code}")
                return False
                
        except Exception as e:
            logger.error(f"Error downloading from Drive {file_id}: {e}")
            return False
    
    def compress_image(self, source: Path, destination: Path, quality: int = None, 
                      max_width: int = None, max_height: int = None) -> bool:
        """
        Compress and resize an image
        
        Args:
            source: Source image path
            destination: Destination path for compressed image
            quality: JPEG quality (1-100), defaults to config value
            max_width: Maximum width in pixels, defaults to config value
            max_height: Maximum height in pixels, defaults to config value
            
        Returns:
            True if successful, False otherwise
        """
        try:
            quality = quality or self.config.get('LOCAL_COMPRESSION_QUALITY', 85)
            max_width = max_width or self.config.get('LOCAL_COMPRESSION_MAX_WIDTH', 1920)
            max_height = max_height or self.config.get('LOCAL_COMPRESSION_MAX_HEIGHT', 1080)
            
            with Image.open(source) as img:
                # Convert RGBA to RGB for JPEG
                if img.mode in ('RGBA', 'LA', 'P'):
                    background = Image.new('RGB', img.size, (255, 255, 255))
                    if img.mode == 'P':
                        img = img.convert('RGBA')
                    background.paste(img, mask=img.split()[-1] if img.mode == 'RGBA' else None)
                    img = background
                elif img.mode != 'RGB':
                    img = img.convert('RGB')
                
                # Resize if needed
                if img.width > max_width or img.height > max_height:
                    img.thumbnail((max_width, max_height), Image.Resampling.LANCZOS)
                
                # Save compressed
                destination.parent.mkdir(parents=True, exist_ok=True)
                img.save(destination, 'JPEG', quality=quality, optimize=True)
                
                # Log compression stats
                original_size = source.stat().st_size
                compressed_size = destination.stat().st_size
                compression_ratio = (1 - compressed_size / original_size) * 100
                logger.info(f"Compressed {source.name}: {original_size/1024:.1f}KB -> {compressed_size/1024:.1f}KB ({compression_ratio:.1f}% reduction)")
                
                return True
                
        except Exception as e:
            logger.error(f"Error compressing image {source}: {e}")
            return False
    
    def should_keep_on_cloud(self, image_date: datetime) -> bool:
        """
        Determine if an image should be kept at full resolution on cloud
        
        Args:
            image_date: Date the image was uploaded
            
        Returns:
            True if image should stay on cloud, False if it should be compressed locally
        """
        priority_days = self.config.get('PRIORITY_IMAGE_AGE_DAYS', 365)
        age_days = (datetime.now() - image_date).days
        
        # Images within priority age always go to cloud
        if age_days <= priority_days:
            return True
        
        # For older images, use probability based on cloud priority percent
        # This ensures we maintain the desired cloud/local ratio
        priority_percent = self.config.get('CLOUD_STORAGE_PRIORITY_PERCENT', 30)
        
        # Use hash of date to get consistent decision for same date
        import hashlib
        date_hash = int(hashlib.md5(image_date.isoformat().encode()).hexdigest(), 16)
        return (date_hash % 100) < priority_percent
    
    def process_checkout_images(self, drive_urls: str, instrument_uuid: str, 
                               checkout_date: datetime) -> Dict[str, any]:
        """
        Process images from a checkout request
        
        Downloads images from Google Drive and decides whether to keep them
        full-resolution on cloud or compressed locally.
        
        Args:
            drive_urls: Comma-separated Google Drive URLs
            instrument_uuid: Instrument UUID for file naming
            checkout_date: Date of checkout for priority calculation
            
        Returns:
            Dict with:
                - local_paths: List of paths to locally stored images
                - cloud_file_ids: List of Drive file IDs kept on cloud
                - storage_location: 'cloud', 'local', or 'both'
                - compression_stats: Dict with size savings
        """
        result = {
            'local_paths': [],
            'cloud_file_ids': [],
            'storage_location': 'local',
            'compression_stats': {'original_size': 0, 'compressed_size': 0}
        }
        
        # Extract file IDs
        file_ids = self.extract_drive_file_ids(drive_urls)
        if not file_ids:
            logger.warning(f"No valid Drive URLs found: {drive_urls}")
            return result
        
        # Check storage status
        drive_info = self.get_drive_storage_info()
        local_info = self.get_local_storage_info()
        
        keep_on_cloud = self.should_keep_on_cloud(checkout_date)
        
        # Adjust decision based on storage constraints
        if drive_info['percent_used'] > self.config.get('AUTO_CLEANUP_THRESHOLD_PERCENT', 90):
            keep_on_cloud = False
            logger.warning(f"Drive storage critical ({drive_info['percent_used']}%), forcing local storage")
        
        for idx, file_id in enumerate(file_ids):
            # Generate local filename
            timestamp = checkout_date.strftime('%Y%m%d_%H%M%S')
            local_filename = f"{instrument_uuid}_{timestamp}_{idx}.jpg"
            
            if keep_on_cloud:
                # Keep on cloud - just store the file ID
                result['cloud_file_ids'].append(file_id)
                result['storage_location'] = 'cloud' if not result['local_paths'] else 'both'
                
                # Save metadata about cloud location
                metadata_file = self.cloud_metadata_folder / f"{local_filename}.txt"
                with open(metadata_file, 'w') as f:
                    f.write(f"file_id={file_id}\n")
                    f.write(f"upload_date={checkout_date.isoformat()}\n")
                    f.write(f"instrument_uuid={instrument_uuid}\n")
                
            else:
                # Download and compress for local storage
                temp_download = self.local_full_folder / f"temp_{local_filename}"
                compressed_path = self.local_compressed_folder / local_filename
                
                if self.download_from_drive(file_id, temp_download):
                    if self.compress_image(temp_download, compressed_path):
                        result['local_paths'].append(str(compressed_path.relative_to(self.upload_folder)))
                        result['storage_location'] = 'local' if not result['cloud_file_ids'] else 'both'
                        
                        # Update stats
                        result['compression_stats']['original_size'] += temp_download.stat().st_size
                        result['compression_stats']['compressed_size'] += compressed_path.stat().st_size
                    
                    # Clean up temp file
                    if temp_download.exists():
                        temp_download.unlink()
        
        return result
    
    def get_storage_warnings(self) -> List[str]:
        """
        Check storage levels and return warning messages
        
        Returns:
            List of warning messages
        """
        warnings = []
        
        # Check Drive storage
        drive_info = self.get_drive_storage_info()
        warning_threshold = self.config.get('GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT', 80)
        
        if drive_info['percent_used'] >= warning_threshold:
            warnings.append(
                f"⚠️ Google Drive storage at {drive_info['percent_used']}% "
                f"({drive_info['used_gb']:.1f}GB / {drive_info['total_gb']:.1f}GB)"
            )
        
        # Check local storage
        local_info = self.get_local_storage_info()
        local_threshold = self.config.get('LOCAL_STORAGE_WARNING_THRESHOLD_GB', 5)
        
        if local_info['free_gb'] < local_threshold:
            warnings.append(
                f"⚠️ Local storage low: {local_info['free_gb']:.1f}GB free "
                f"(warning threshold: {local_threshold}GB)"
            )
        
        return warnings
    
    def cleanup_old_cloud_files(self, days_to_keep: int = None) -> int:
        """
        Remove old files from cloud metadata (marks them for local-only storage)
        
        Args:
            days_to_keep: Minimum days to keep files, defaults to MIN_IMAGE_RETENTION_DAYS
            
        Returns:
            Number of files marked for cleanup
        """
        days_to_keep = days_to_keep or self.config.get('MIN_IMAGE_RETENTION_DAYS', 180)
        cutoff_date = datetime.now() - timedelta(days=days_to_keep)
        cleaned_count = 0
        
        try:
            for metadata_file in self.cloud_metadata_folder.glob('*.txt'):
                try:
                    with open(metadata_file, 'r') as f:
                        lines = f.readlines()
                        upload_date_str = next((l.split('=')[1].strip() for l in lines if l.startswith('upload_date=')), None)
                        
                        if upload_date_str:
                            upload_date = datetime.fromisoformat(upload_date_str)
                            if upload_date < cutoff_date:
                                # Mark for cleanup
                                metadata_file.unlink()
                                cleaned_count += 1
                                logger.info(f"Marked old cloud file for cleanup: {metadata_file.name}")
                except Exception as e:
                    logger.error(f"Error processing metadata file {metadata_file}: {e}")
            
            return cleaned_count
            
        except Exception as e:
            logger.error(f"Error during cleanup: {e}")
            return 0
    
    def get_storage_summary(self) -> Dict[str, any]:
        """
        Get comprehensive storage summary
        
        Returns:
            Dict with storage info and recommendations
        """
        drive_info = self.get_drive_storage_info()
        local_info = self.get_local_storage_info()
        warnings = self.get_storage_warnings()
        
        # Count local files
        compressed_count = len(list(self.local_compressed_folder.glob('*.jpg')))
        cloud_metadata_count = len(list(self.cloud_metadata_folder.glob('*.txt')))
        
        return {
            'drive': drive_info,
            'local': local_info,
            'warnings': warnings,
            'file_counts': {
                'local_compressed': compressed_count,
                'cloud_references': cloud_metadata_count,
            },
            'recommendations': self._generate_recommendations(drive_info, local_info)
        }
    
    def _generate_recommendations(self, drive_info: Dict, local_info: Dict) -> List[str]:
        """Generate storage recommendations based on current usage"""
        recommendations = []
        
        # Drive recommendations
        if drive_info['percent_used'] > 90:
            recommendations.append("🔴 Critical: Run cleanup to free Drive space immediately")
        elif drive_info['percent_used'] > 80:
            recommendations.append("🟡 Warning: Consider running cleanup soon")
        elif drive_info['percent_used'] < 50:
            recommendations.append("🟢 Good: Plenty of Drive space available")
        
        # Local recommendations
        if local_info['free_gb'] < 5:
            recommendations.append("🔴 Critical: Local storage low, remove old compressed images")
        elif local_info['free_gb'] < 10:
            recommendations.append("🟡 Warning: Monitor local storage space")
        
        return recommendations


def init_storage_manager(app, upload_folder: str) -> StorageManager:
    """
    Initialize storage manager with Flask app config
    
    Args:
        app: Flask app instance
        upload_folder: Path to uploads folder
        
    Returns:
        StorageManager instance
    """
    config = {
        'GOOGLE_SHEETS_ENABLED': app.config.get('GOOGLE_SHEETS_ENABLED', False),
        'GOOGLE_SHEETS_CREDENTIALS_FILE': app.config.get('GOOGLE_SHEETS_CREDENTIALS_FILE', ''),
        'GOOGLE_DRIVE_STORAGE_LIMIT_GB': app.config.get('GOOGLE_DRIVE_STORAGE_LIMIT_GB', 15),
        'GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT': app.config.get('GOOGLE_DRIVE_WARNING_THRESHOLD_PERCENT', 80),
        'LOCAL_STORAGE_WARNING_THRESHOLD_GB': app.config.get('LOCAL_STORAGE_WARNING_THRESHOLD_GB', 5),
        'CLOUD_STORAGE_PRIORITY_PERCENT': app.config.get('CLOUD_STORAGE_PRIORITY_PERCENT', 30),
        'LOCAL_COMPRESSION_QUALITY': app.config.get('LOCAL_COMPRESSION_QUALITY', 85),
        'LOCAL_COMPRESSION_MAX_WIDTH': app.config.get('LOCAL_COMPRESSION_MAX_WIDTH', 1920),
        'LOCAL_COMPRESSION_MAX_HEIGHT': app.config.get('LOCAL_COMPRESSION_MAX_HEIGHT', 1080),
        'PRIORITY_IMAGE_AGE_DAYS': app.config.get('PRIORITY_IMAGE_AGE_DAYS', 365),
        'AUTO_CLEANUP_ENABLED': app.config.get('AUTO_CLEANUP_ENABLED', True),
        'AUTO_CLEANUP_THRESHOLD_PERCENT': app.config.get('AUTO_CLEANUP_THRESHOLD_PERCENT', 90),
        'MIN_IMAGE_RETENTION_DAYS': app.config.get('MIN_IMAGE_RETENTION_DAYS', 180),
    }
    
    return StorageManager(upload_folder, config)
