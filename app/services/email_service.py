"""Email notification service."""

import smtplib
import logging
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart


class EmailService:
    """Handle email notifications for checkout requests."""
    
    def __init__(self, config, app_name):
        self.enabled = config.get('EMAIL_ENABLED', False)
        self.host = config.get('EMAIL_HOST', '')
        self.port = config.get('EMAIL_PORT', 587)
        self.address = config.get('EMAIL_ADDRESS', '')
        self.password = config.get('EMAIL_PASSWORD', '')
        self.app_name = app_name
        self.logger = logging.getLogger('email')
    
    def send_admin_notification(self, admin_emails, request_data):
        """Send notification to admins about new checkout request."""
        if not self.enabled:
            self.logger.warning("Email notifications disabled")
            return False
        
        self.logger.info("="*60)
        self.logger.info("SENDING ADMIN NOTIFICATION EMAIL")
        self.logger.info("="*60)
        
        try:
            if not admin_emails:
                self.logger.error("No admin emails found")
                return False
            
            self.logger.info(f"Target admin emails: {admin_emails}")
            
            # Build email content
            student_name = request_data.get('student_name', 'Unknown')
            instrument_brand = request_data.get('instrument_brand', 'N/A')
            instrument_type = request_data.get('instrument_type', 'N/A')
            uuid = request_data.get('uuid', 'N/A')
            checkout_term = request_data.get('checkout_term', 'N/A')
            grad_year = request_data.get('grad_year', 'N/A')
            student_id = request_data.get('student_id', 'N/A')
            
            subject = f"New Checkout Request: {student_name} - {instrument_brand} {instrument_type}"
            self.logger.debug(f"Email subject: {subject}")
            
            body = f"""
A new instrument checkout request has been submitted and requires your approval.

STUDENT INFORMATION:
- Name: {student_name}
- Student ID: {student_id}
- Graduation Year: {grad_year}
- Checkout Term: {checkout_term}

INSTRUMENT REQUESTED:
- Make: {instrument_brand}
- Model: {instrument_type}
- UUID/Barcode: {uuid}

Please log in to the Instrument Tracking System to approve or deny this request.

This is an automated notification from {self.app_name}.
"""
            
            # Create message
            msg = MIMEMultipart()
            msg['From'] = self.address
            msg['To'] = ', '.join(admin_emails)
            msg['Subject'] = subject
            msg.attach(MIMEText(body, 'plain'))
            
            # Send email
            self.logger.info(f"Connecting to SMTP server: {self.host}:{self.port}")
            
            with smtplib.SMTP(self.host, self.port, timeout=30) as server:
                self.logger.debug("SMTP connection established")
                server.starttls()
                self.logger.debug("TLS encryption enabled")
                
                server.login(self.address, self.password)
                self.logger.info("SMTP authentication successful!")
                
                server.send_message(msg)
                self.logger.info("Message sent successfully!")
            
            self.logger.info(f"✓ Email notification sent to {len(admin_emails)} admin(s)")
            self.logger.info("="*60)
            return True
        
        except Exception as e:
            self.logger.error("="*60)
            self.logger.error("FAILED TO SEND ADMIN NOTIFICATION")
            self.logger.error(f"Error type: {type(e).__name__}")
            self.logger.error(f"Error message: {e}")
            self.logger.error(f"SMTP server: {self.host}:{self.port}")
            self.logger.error(f"From address: {self.address}")
            self.logger.error("="*60, exc_info=True)
            return False
    
    def send_student_notification(self, student_email, student_name, instrument_info, status, reason=''):
        """Send email to student about checkout request status."""
        if not self.enabled:
            self.logger.warning("Email notifications disabled")
            return False
        
        if not student_email:
            self.logger.warning(f"No email provided for student {student_name}")
            return False
        
        self.logger.info("="*60)
        self.logger.info(f"SENDING STUDENT NOTIFICATION EMAIL ({status.upper()})")
        self.logger.info("="*60)
        
        try:
            self.logger.info(f"Target student: {student_name} <{student_email}>")
            
            instrument_brand = instrument_info.get('brand', 'N/A')
            instrument_type = instrument_info.get('type', 'N/A')
            uuid = instrument_info.get('uuid', 'N/A')
            
            if status == 'approved':
                subject = f"✓ Checkout Request Approved - {instrument_brand} {instrument_type}"
                body = f"""
Hello {student_name},

Good news! Your instrument checkout request has been APPROVED.

INSTRUMENT DETAILS:
- Make: {instrument_brand}
- Model: {instrument_type}
- UUID/Barcode: {uuid}

You may pick up your instrument from the music department. Please bring your student ID.

Thank you,
{self.app_name}
"""
            else:  # denied
                subject = f"✗ Checkout Request Denied - {instrument_brand} {instrument_type}"
                body = f"""
Hello {student_name},

We're sorry, but your instrument checkout request has been DENIED.

INSTRUMENT REQUESTED:
- Make: {instrument_brand}
- Model: {instrument_type}
- UUID/Barcode: {uuid}

REASON: {reason if reason else 'Not specified'}

If you have questions, please contact the music department.

Thank you,
{self.app_name}
"""
            
            self.logger.debug(f"Email subject: {subject}")
            
            msg = MIMEMultipart()
            msg['From'] = self.address
            msg['To'] = student_email
            msg['Subject'] = subject
            msg.attach(MIMEText(body, 'plain'))
            
            self.logger.info(f"Connecting to SMTP server: {self.host}:{self.port}")
            
            with smtplib.SMTP(self.host, self.port, timeout=30) as server:
                self.logger.debug("SMTP connection established")
                server.starttls()
                self.logger.debug("TLS encryption enabled")
                
                server.login(self.address, self.password)
                self.logger.info("SMTP authentication successful!")
                
                server.send_message(msg)
                self.logger.info("Message sent successfully!")
            
            self.logger.info(f"✓ Student notification sent to {student_email} ({status})")
            self.logger.info("="*60)
            return True
        
        except Exception as e:
            self.logger.error("="*60)
            self.logger.error("FAILED TO SEND STUDENT NOTIFICATION")
            self.logger.error(f"Error type: {type(e).__name__}")
            self.logger.error(f"Error message: {e}")
            self.logger.error(f"Student: {student_name}")
            self.logger.error("="*60, exc_info=True)
            return False


class EmailedRequestTracker:
    """Track which checkout requests have been emailed to prevent duplicates."""
    
    def __init__(self, csv_file):
        self.csv_file = csv_file
        self._cache = self._load_cache()
    
    def _load_cache(self):
        """Load emailed requests into memory for faster lookups."""
        import os
        import csv
        
        emailed = set()
        if os.path.exists(self.csv_file):
            try:
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        try:
                            emailed.add(int(row.get('row_number')))
                        except (ValueError, TypeError):
                            pass
            except Exception:
                pass
        return emailed
    
    def was_emailed(self, row_number):
        """Check if request was already emailed."""
        return row_number in self._cache
    
    def mark_emailed(self, row_number):
        """Mark request as emailed."""
        import os
        import csv
        from datetime import datetime
        
        if row_number in self._cache:
            return
        
        fieldnames = ['row_number', 'emailed_at']
        file_exists = os.path.exists(self.csv_file)
        
        with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            if not file_exists or os.path.getsize(self.csv_file) == 0:
                writer.writeheader()
            writer.writerow({
                'row_number': row_number,
                'emailed_at': datetime.now().isoformat(),
            })
        
        self._cache.add(row_number)
