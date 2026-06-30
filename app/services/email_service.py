"""Email notification service."""

import csv
import logging
import os
import smtplib
import socket
import threading
import time
from datetime import datetime, date
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from app.utils.file_ops import locked_file_path, atomic_write_csv, atomic_write_lines

# Warn when this many emails have been sent today (Gmail free limit ~500/day)
_DAILY_SEND_WARN_THRESHOLD = 400

# SMTP socket timeout per connection attempt. Two attempts × this = worst-case
# wait for a request thread, plus retry backoff.
_SMTP_TIMEOUT_SECONDS = 30


class EmailService:
    """Handle email notifications for checkout requests."""

    def __init__(self, config, app_name):
        # Keep a live reference to app.config so runtime toggle changes are respected
        self.config = config
        self.host = config.get('EMAIL_HOST', '')
        self.port = config.get('EMAIL_PORT', 587)
        self.address = config.get('EMAIL_ADDRESS', '')
        self.password = config.get('EMAIL_PASSWORD', '')
        self.app_name = app_name
        self.app_url = config.get('APP_URL', 'https://your-domain.com')
        self.logger = logging.getLogger('email')
        # {date_iso: count} — tracks emails sent today for rate-limit warnings.
        # Mutated under _send_lock so concurrent sends from threaded handlers
        # can't lose increments or read a torn dict.
        self._daily_counts: dict = {}
        self._send_lock = threading.Lock()

    def _track_send(self) -> int:
        """Increment today's send count and warn if approaching the daily limit."""
        with self._send_lock:
            today = date.today().isoformat()
            count = self._daily_counts.get(today, 0) + 1
            self._daily_counts = {today: count}  # Drop stale dates
        if count >= _DAILY_SEND_WARN_THRESHOLD:
            self.logger.warning(
                f"Daily SMTP send count is {count} — approaching the ~500/day Gmail limit. "
                "Consider switching to a transactional email provider."
            )
        return count

    def _send_message_with_retry(self, msg, max_attempts: int = 2) -> bool:
        """Send msg via SMTP, retrying once on transient connection errors.

        Catches socket-level timeouts in addition to smtplib disconnect errors
        so a slow Gmail handshake doesn't propagate uncaught on the first try.
        Total worst-case wallclock is bounded: max_attempts × _SMTP_TIMEOUT_SECONDS
        plus a single backoff sleep between attempts.
        """
        # Includes socket.timeout (== TimeoutError on Py3.10+) so a tripped
        # SMTP socket timeout actually retries instead of raising on attempt 1.
        transient_exceptions = (
            smtplib.SMTPServerDisconnected,
            smtplib.SMTPConnectError,
            ConnectionError,
            TimeoutError,
            socket.timeout,
            socket.gaierror,  # DNS hiccup — usually transient
            OSError,  # broad net for low-level network stack failures
        )
        last_exc = None
        for attempt in range(max_attempts):
            try:
                with smtplib.SMTP(self.host, self.port, timeout=_SMTP_TIMEOUT_SECONDS) as server:
                    server.starttls()
                    server.login(self.address, self.password)
                    server.send_message(msg)
                self._track_send()
                return True
            except smtplib.SMTPRecipientsRefused as e:
                # Hard bounce — don't retry, log the bad addresses
                self.logger.warning(f"Hard bounce — recipients refused: {list(e.recipients.keys())}")
                raise
            except smtplib.SMTPAuthenticationError:
                # Bad credentials — never going to succeed by retrying.
                raise
            except smtplib.SMTPResponseException as e:
                # 4xx = transient, 5xx = permanent
                if e.smtp_code and e.smtp_code < 500 and attempt < max_attempts - 1:
                    last_exc = e
                    time.sleep(2 ** attempt)
                    continue
                raise
            except transient_exceptions as e:
                last_exc = e
                if attempt < max_attempts - 1:
                    time.sleep(2 ** attempt)
                    continue
                # Final attempt failed — fall through to the raise below.
        if last_exc:
            raise last_exc
        return False

    def _send_plain(self, recipient_email, subject, body):
        """Send a plain-text email. Raises on failure."""
        if not self.config.get('EMAIL_ENABLED'):
            raise RuntimeError('Email is not enabled')
        msg = MIMEMultipart('alternative')
        msg['Subject'] = subject
        msg['From'] = self.address
        msg['To'] = recipient_email
        msg.attach(MIMEText(body, 'plain'))
        self._send_message_with_retry(msg)

    def _get_admin_email_html(self, student_name, student_id, grad_year, checkout_term, 
                              instrument_brand, instrument_type, uuid):
        """Generate HTML email content for admin notifications."""
        return f"""
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            line-height: 1.6;
            color: #333;
            margin: 0;
            padding: 0;
            background-color: #f5f5f5;
        }}
        .email-container {{
            max-width: 600px;
            margin: 20px auto;
            background-color: #ffffff;
            border-radius: 8px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.1);
            overflow: hidden;
        }}
        .header {{
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 30px 20px;
            text-align: center;
        }}
        .header h1 {{
            margin: 0;
            font-size: 24px;
            font-weight: 600;
        }}
        .content {{
            padding: 30px 20px;
        }}
        .section {{
            margin-bottom: 25px;
        }}
        .section-title {{
            font-size: 14px;
            font-weight: 700;
            color: #667eea;
            text-transform: uppercase;
            letter-spacing: 0.5px;
            margin-bottom: 12px;
        }}
        .info-grid {{
            display: grid;
            gap: 12px;
        }}
        .info-row {{
            border-left: 3px solid #667eea;
            padding-left: 12px;
            padding-top: 6px;
            padding-bottom: 6px;
        }}
        .info-label {{
            font-size: 12px;
            font-weight: 600;
            color: #666;
            text-transform: uppercase;
            letter-spacing: 0.3px;
        }}
        .info-value {{
            font-size: 14px;
            color: #333;
            font-weight: 500;
            margin-top: 4px;
        }}
        .cta-button {{
            display: inline-block;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 14px 32px;
            text-decoration: none;
            border-radius: 6px;
            font-weight: 600;
            text-align: center;
            transition: transform 0.2s, box-shadow 0.2s;
            margin-top: 20px;
            font-size: 14px;
        }}
        .cta-button:hover {{
            transform: translateY(-2px);
            box-shadow: 0 4px 12px rgba(102, 126, 234, 0.4);
        }}
        .button-container {{
            text-align: center;
        }}
        .divider {{
            height: 1px;
            background-color: #e0e0e0;
            margin: 25px 0;
        }}
        .footer {{
            background-color: #f8f9fa;
            padding: 20px;
            text-align: center;
            font-size: 12px;
            color: #666;
            border-top: 1px solid #e0e0e0;
        }}
        .footer p {{
            margin: 5px 0;
        }}
        .urgency-badge {{
            display: inline-block;
            background-color: #fff3cd;
            color: #856404;
            padding: 6px 12px;
            border-radius: 4px;
            font-size: 12px;
            font-weight: 600;
            margin-bottom: 15px;
        }}
    </style>
</head>
<body>
    <div class="email-container">
        <div class="header">
            <h1>🎵 New Checkout Request</h1>
            <p style="margin: 10px 0 0 0; opacity: 0.9;">Action Required</p>
        </div>
        
        <div class="content">
            <div class="urgency-badge">⚠️ Requires Your Attention</div>
            
            <p>A new instrument checkout request has been submitted and requires your approval.</p>
            
            <div class="divider"></div>
            
            <div class="section">
                <div class="section-title">👤 Student Information</div>
                <div class="info-grid">
                    <div class="info-row">
                        <div class="info-label">Name</div>
                        <div class="info-value">{student_name}</div>
                    </div>
                    <div class="info-row">
                        <div class="info-label">Student ID</div>
                        <div class="info-value">{student_id}</div>
                    </div>
                    <div class="info-row">
                        <div class="info-label">Graduation Year</div>
                        <div class="info-value">{grad_year}</div>
                    </div>
                    <div class="info-row">
                        <div class="info-label">Checkout Term</div>
                        <div class="info-value">{checkout_term}</div>
                    </div>
                </div>
            </div>
            
            <div class="section">
                <div class="section-title">🎸 Instrument Requested</div>
                <div class="info-grid">
                    <div class="info-row">
                        <div class="info-label">Make</div>
                        <div class="info-value">{instrument_brand}</div>
                    </div>
                    <div class="info-row">
                        <div class="info-label">Model</div>
                        <div class="info-value">{instrument_type}</div>
                    </div>
                    <div class="info-row">
                        <div class="info-label">UUID / Barcode</div>
                        <div class="info-value" style="font-family: 'Courier New', monospace;">{uuid}</div>
                    </div>
                </div>
            </div>
            
            <div style="text-align:center;margin-top:20px;">
                <a href="{self.app_url}/admin/dashboard" style="display:inline-block;background-color:#667eea;background:linear-gradient(135deg,#667eea,#764ba2);color:#ffffff;padding:14px 32px;text-decoration:none;border-radius:6px;font-weight:600;font-size:14px;">Review Request in Dashboard</a>
            </div>
        </div>

        <div class="footer">
            <p><strong>{self.app_name}</strong></p>
            <p>This is an automated notification. Please do not reply to this email.</p>
            <p style="margin-top:8px;font-size:11px;color:rgba(0,0,0,0.45);">&lt;/&gt; Developed by Neel Bansal</p>
        </div>
    </div>
</body>
</html>
"""
    
    def send_admin_notification(self, admin_emails, request_data):
        """Send notification to admins about new checkout request."""
        if not self.config.get('EMAIL_ENABLED', False):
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
            
            # Generate HTML content
            html_body = self._get_admin_email_html(
                student_name, student_id, grad_year, checkout_term,
                instrument_brand, instrument_type, uuid
            )
            
            # Create message with both plain text and HTML alternatives
            msg = MIMEMultipart('alternative')
            msg['From'] = self.address
            msg['To'] = ', '.join(admin_emails)
            msg['Subject'] = subject
            
            # Plain text fallback
            plain_text = f"""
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
Visit: {self.app_url}/admin/dashboard

This is an automated notification from {self.app_name}.
"""
            
            msg.attach(MIMEText(plain_text, 'plain'))
            msg.attach(MIMEText(html_body, 'html'))
            
            self.logger.info(f"Sending admin notification via {self.host}:{self.port}")
            self._send_message_with_retry(msg)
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

    def send_admin_daily_summary(self, admin_emails, requests, summary_date):
        """Send a single daily summary email to admins with all new requests."""
        if not self.config.get('EMAIL_ENABLED', False):
            self.logger.warning("Email notifications disabled")
            return False

        if not admin_emails:
            self.logger.error("No admin emails found for daily summary")
            return False

        if not requests:
            self.logger.info("No requests to include in daily summary")
            return False

        date_str = summary_date.strftime('%B %d, %Y') if hasattr(summary_date, 'strftime') else str(summary_date)
        subject = f"Daily Checkout Summary - {date_str} ({len(requests)} new)"

        rows_html = "".join([
            f"""
                <tr>
                    <td style='padding:8px;border-bottom:1px solid #eee;'>{req.get('student_name','')}</td>
                    <td style='padding:8px;border-bottom:1px solid #eee;'>{req.get('student_id','')}</td>
                    <td style='padding:8px;border-bottom:1px solid #eee;'>{req.get('grad_year','')}</td>
                    <td style='padding:8px;border-bottom:1px solid #eee;'>{req.get('checkout_term','')}</td>
                    <td style='padding:8px;border-bottom:1px solid #eee;'>{req.get('instrument_brand','')}</td>
                    <td style='padding:8px;border-bottom:1px solid #eee;'>{req.get('instrument_type','')}</td>
                    <td style='padding:8px;border-bottom:1px solid #eee;font-family:monospace;'>{req.get('uuid','')}</td>
                </tr>
            """ for req in requests
        ])

        html_body = f"""
<!DOCTYPE html>
<html lang=\"en\">
<head>
    <meta charset=\"UTF-8\">
    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\">
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif; background: #f6f7fb; margin: 0; padding: 0; color: #1f2933; }}
        .email-container {{ max-width: 760px; margin: 20px auto; background: white; border-radius: 10px; box-shadow: 0 4px 16px rgba(0,0,0,0.08); overflow: hidden; }}
        .header {{ background: linear-gradient(135deg, #2563eb 0%, #4f46e5 100%); color: white; padding: 28px 24px; }}
        .header h1 {{ margin: 0; font-size: 22px; }}
        .header p {{ margin: 6px 0 0 0; opacity: 0.9; }}
        .content {{ padding: 24px; }}
        table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
        th {{ text-align: left; padding: 10px 8px; background: #f3f4f6; border-bottom: 1px solid #e5e7eb; font-weight: 700; color: #374151; }}
        td {{ color: #111827; }}
        .footer {{ background: #f9fafb; padding: 18px 24px; font-size: 12px; color: #6b7280; text-align: center; border-top: 1px solid #e5e7eb; }}
        .cta {{ display: inline-block; margin-top: 14px; padding: 12px 18px; background: #2563eb; color: white; text-decoration: none; border-radius: 6px; font-weight: 600; }}
    </style>
</head>
<body>
    <div class=\"email-container\">
        <div class=\"header\">
            <h1>Daily Checkout Summary</h1>
            <p>{date_str} · {len(requests)} new request(s)</p>
        </div>
        <div class=\"content\">
            <p>The following checkout requests were submitted today. Review them in the admin dashboard.</p>
            <table>
                <thead>
                    <tr>
                        <th>Student</th>
                        <th>ID</th>
                        <th>Grad</th>
                        <th>Term</th>
                        <th>Make</th>
                        <th>Model</th>
                        <th>UUID</th>
                    </tr>
                </thead>
                <tbody>
                    {rows_html}
                </tbody>
            </table>
            <a href=\"{self.app_url}/admin/dashboard\" style=\"display:inline-block;margin-top:14px;padding:12px 18px;background-color:#2563eb;color:#ffffff;text-decoration:none;border-radius:6px;font-weight:600;\">Open Dashboard</a>
        </div>
        <div class=\"footer\">
            <p><strong>{self.app_name}</strong> · Automated summary notification</p>
            <p style=\"margin-top:8px;font-size:11px;color:rgba(0,0,0,0.45);\">&lt;/&gt; Developed by Neel Bansal</p>
        </div>
    </div>
</body>
</html>
"""

        plain_lines = [
            f"Daily Checkout Summary - {date_str}",
            f"New requests: {len(requests)}",
            "",
        ]
        for req in requests:
            plain_lines.append(
                f"- {req.get('student_name','Unknown')} | ID {req.get('student_id','')} | {req.get('grad_year','')} | {req.get('checkout_term','')} | {req.get('instrument_brand','')} {req.get('instrument_type','')} | UUID {req.get('uuid','')}"
            )
        plain_lines.append("")
        plain_lines.append(f"Review: {self.app_url}/admin/dashboard")
        plain_text = "\n".join(plain_lines)

        try:
            msg = MIMEMultipart('alternative')
            msg['From'] = self.address
            msg['To'] = ', '.join(admin_emails)
            msg['Subject'] = subject
            msg.attach(MIMEText(plain_text, 'plain'))
            msg.attach(MIMEText(html_body, 'html'))

            self._send_message_with_retry(msg)
            self.logger.info(f"✓ Daily summary sent to {len(admin_emails)} admin(s)")
            return True
        except Exception as e:
            self.logger.error("Failed to send daily summary", exc_info=True)
            self.logger.error(f"Error message: {e}")
            return False
    
    def _get_student_email_html(self, student_name, instrument_brand, instrument_type, uuid, status, reason=''):
        """Generate HTML email content for student notifications."""
        if status == 'approved':
            status_color = '#28a745'
            status_icon = '✓'
            status_text = 'APPROVED'
            content = f"""
            <p>Good news! Your instrument checkout request has been <strong>APPROVED</strong>.</p>
            <p>You may pick up your instrument from the music department. Please bring your student ID.</p>
            """
        else:
            status_color = '#dc3545'
            status_icon = '✗'
            status_text = 'DENIED'
            content = f"""
            <p>We're sorry, but your instrument checkout request has been <strong>DENIED</strong>.</p>
            {'<p><strong>Reason:</strong> ' + reason + '</p>' if reason else '<p>If you have questions, please contact the music department.</p>'}
            """

        checkout_form_url = self.config.get('STUDENT_CHECKOUT_FORM_URL', '')
        renewal_form_url = self.config.get('STUDENT_RENEWAL_FORM_URL', '')
        form_buttons_html = ''
        if status == 'denied' and (checkout_form_url or renewal_form_url):
            btns = []
            if checkout_form_url:
                btns.append(f'<a href="{checkout_form_url}" style="display:inline-block;margin:8px 6px;padding:10px 20px;background:#28a745;color:#fff;text-decoration:none;border-radius:4px;font-weight:bold;">Submit a New Checkout Request</a>')
            if renewal_form_url:
                btns.append(f'<a href="{renewal_form_url}" style="display:inline-block;margin:8px 6px;padding:10px 20px;background:#007bff;color:#fff;text-decoration:none;border-radius:4px;font-weight:bold;">Submit a Renewal Request</a>')
            form_buttons_html = '<div style="text-align:center;margin-top:24px;">' + ''.join(btns) + '</div>'
        
        return f"""
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            line-height: 1.6;
            color: #333;
            margin: 0;
            padding: 0;
            background-color: #f5f5f5;
        }}
        .email-container {{
            max-width: 600px;
            margin: 20px auto;
            background-color: #ffffff;
            border-radius: 8px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.1);
            overflow: hidden;
        }}
        .header {{
            background: linear-gradient(135deg, {status_color} 0%, {status_color}dd 100%);
            color: white;
            padding: 30px 20px;
            text-align: center;
        }}
        .header h1 {{
            margin: 0;
            font-size: 24px;
            font-weight: 600;
        }}
        .status-badge {{
            display: inline-block;
            background-color: rgba(255,255,255,0.2);
            color: white;
            padding: 8px 16px;
            border-radius: 4px;
            font-size: 14px;
            font-weight: 600;
            margin-top: 10px;
        }}
        .content {{
            padding: 30px 20px;
        }}
        .section {{
            margin-bottom: 25px;
        }}
        .section-title {{
            font-size: 14px;
            font-weight: 700;
            color: {status_color};
            text-transform: uppercase;
            letter-spacing: 0.5px;
            margin-bottom: 12px;
        }}
        .info-grid {{
            display: grid;
            gap: 12px;
        }}
        .info-row {{
            border-left: 3px solid {status_color};
            padding-left: 12px;
            padding-top: 6px;
            padding-bottom: 6px;
        }}
        .info-label {{
            font-size: 12px;
            font-weight: 600;
            color: #666;
            text-transform: uppercase;
            letter-spacing: 0.3px;
        }}
        .info-value {{
            font-size: 14px;
            color: #333;
            font-weight: 500;
            margin-top: 4px;
        }}
        .divider {{
            height: 1px;
            background-color: #e0e0e0;
            margin: 25px 0;
        }}
        .footer {{
            background-color: #f8f9fa;
            padding: 20px;
            text-align: center;
            font-size: 12px;
            color: #666;
            border-top: 1px solid #e0e0e0;
        }}
        .footer p {{
            margin: 5px 0;
        }}
    </style>
</head>
<body>
    <div class="email-container">
        <div class="header">
            <h1>{status_icon} Request {status_text}</h1>
            <div class="status-badge">{status_text}</div>
        </div>
        
        <div class="content">
            <p>Hello {student_name},</p>
            
            {content}
            
            <div class="divider"></div>
            
            <div class="section">
                <div class="section-title">🎸 Instrument Details</div>
                <div class="info-grid">
                    <div class="info-row">
                        <div class="info-label">Make</div>
                        <div class="info-value">{instrument_brand}</div>
                    </div>
                    <div class="info-row">
                        <div class="info-label">Model</div>
                        <div class="info-value">{instrument_type}</div>
                    </div>
                    <div class="info-row">
                        <div class="info-label">UUID / Barcode</div>
                        <div class="info-value" style="font-family: 'Courier New', monospace;">{uuid}</div>
                    </div>
                </div>
            </div>
            {form_buttons_html}
        </div>

        <div class="footer">
            <p><strong>{self.app_name}</strong></p>
            <p>This is an automated notification. Please do not reply to this email.</p>
            <p style="margin-top:8px;font-size:11px;color:rgba(0,0,0,0.45);">&lt;/&gt; Developed by Neel Bansal</p>
        </div>
    </div>
</body>
</html>
"""

    def send_student_notification(self, student_email, student_name, instrument_info, status, reason=''):
        """Send email to student about checkout request status."""
        if not self.config.get('EMAIL_ENABLED', False):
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
            else:  # denied
                subject = f"✗ Checkout Request Denied - {instrument_brand} {instrument_type}"
            
            self.logger.debug(f"Email subject: {subject}")
            
            # Generate HTML content
            html_body = self._get_student_email_html(
                student_name, instrument_brand, instrument_type, uuid, status, reason
            )
            
            # Plain text fallback
            if status == 'approved':
                plain_text = f"""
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
                plain_text = f"""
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
                checkout_form_url = self.config.get('STUDENT_CHECKOUT_FORM_URL', '')
                renewal_form_url = self.config.get('STUDENT_RENEWAL_FORM_URL', '')
                if checkout_form_url:
                    plain_text += f'\nSubmit a new checkout request: {checkout_form_url}'
                if renewal_form_url:
                    plain_text += f'\nAlready have an instrument? Submit a renewal: {renewal_form_url}'
            
            # Create message with both plain text and HTML alternatives
            msg = MIMEMultipart('alternative')
            msg['From'] = self.address
            msg['To'] = student_email
            msg['Subject'] = subject
            msg.attach(MIMEText(plain_text, 'plain'))
            msg.attach(MIMEText(html_body, 'html'))
            
            
            self.logger.info(f"Sending student notification to {student_email} ({status})")
            self._send_message_with_retry(msg)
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

    def _get_return_reminder_html(self, student_name, instrument_brand, instrument_type, uuid, due_date, days_until_due=None):
        """Generate HTML for return reminder emails."""
        due_display = due_date.strftime('%B %d, %Y')

        if days_until_due is None:
            status_text = f"Due by {due_display}"
            intro_text = f"This is a friendly reminder to return your checked-out instrument by <strong>{due_display}</strong>."
        elif days_until_due > 0:
            status_text = f"Due in {days_until_due} day(s)"
            intro_text = f"Your checked-out instrument is due in <strong>{days_until_due} day(s)</strong> on <strong>{due_display}</strong>."
        elif days_until_due == 0:
            status_text = "Due today"
            intro_text = f"Your checked-out instrument is <strong>due today</strong> ({due_display})."
        else:
            overdue_days = abs(days_until_due)
            status_text = f"Overdue by {overdue_days} day(s)"
            intro_text = f"Your checked-out instrument is <strong>overdue by {overdue_days} day(s)</strong> (due date: <strong>{due_display}</strong>)."

        return f"""
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            line-height: 1.6;
            color: #333;
            margin: 0;
            padding: 0;
            background-color: #f5f5f5;
        }}
        .email-container {{
            max-width: 600px;
            margin: 20px auto;
            background-color: #ffffff;
            border-radius: 8px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.1);
            overflow: hidden;
        }}
        .header {{
            background: linear-gradient(135deg, #f59e0b 0%, #d97706 100%);
            color: white;
            padding: 30px 20px;
            text-align: center;
        }}
        .header h1 {{
            margin: 0;
            font-size: 24px;
            font-weight: 600;
        }}
        .status-badge {{
            display: inline-block;
            background-color: rgba(255,255,255,0.2);
            color: white;
            padding: 8px 16px;
            border-radius: 4px;
            font-size: 14px;
            font-weight: 600;
            margin-top: 10px;
        }}
        .content {{
            padding: 30px 20px;
        }}
        .info-grid {{
            display: grid;
            gap: 12px;
        }}
        .info-row {{
            border-left: 3px solid #f59e0b;
            padding-left: 12px;
            padding-top: 6px;
            padding-bottom: 6px;
        }}
        .info-label {{
            font-size: 12px;
            font-weight: 600;
            color: #666;
            text-transform: uppercase;
            letter-spacing: 0.3px;
        }}
        .info-value {{
            font-size: 14px;
            color: #333;
            font-weight: 500;
            margin-top: 4px;
        }}
        .divider {{
            height: 1px;
            background-color: #e0e0e0;
            margin: 25px 0;
        }}
        .footer {{
            background-color: #f8f9fa;
            padding: 20px;
            text-align: center;
            font-size: 12px;
            color: #666;
            border-top: 1px solid #e0e0e0;
        }}
        .footer p {{
            margin: 5px 0;
        }}
        .cta-button {{
            display: inline-block;
            background: linear-gradient(135deg, #2563eb 0%, #1d4ed8 100%);
            color: white;
            padding: 12px 28px;
            text-decoration: none;
            border-radius: 6px;
            font-weight: 600;
            text-align: center;
            transition: transform 0.2s, box-shadow 0.2s;
            margin-top: 20px;
            font-size: 14px;
        }}
        .cta-button:hover {{
            transform: translateY(-2px);
            box-shadow: 0 4px 12px rgba(37, 99, 235, 0.35);
        }}
        .button-container {{
            text-align: center;
        }}
    </style>
</head>
<body>
    <div class="email-container">
        <div class="header">
            <h1>📅 Return Reminder</h1>
            <div class="status-badge">{status_text}</div>
        </div>
        <div class="content">
            <p>Hello {student_name},</p>
            <p>{intro_text}</p>
            <div class="divider"></div>
            <div class="info-grid">
                <div class="info-row">
                    <div class="info-label">Instrument</div>
                    <div class="info-value">{instrument_brand} {instrument_type}</div>
                </div>
                <div class="info-row">
                    <div class="info-label">UUID / Barcode</div>
                    <div class="info-value" style="font-family: 'Courier New', monospace;">{uuid}</div>
                </div>
                <div class="info-row">
                    <div class="info-label">Due Date</div>
                    <div class="info-value">{due_display}</div>
                </div>
            </div>
        </div>
        <div class="footer">
            <p><strong>{self.app_name}</strong></p>
            <p>This is an automated reminder. Please do not reply to this email.</p>
            <p style="margin-top:8px;font-size:11px;color:rgba(0,0,0,0.45);">&lt;/&gt; Developed by Neel Bansal</p>
        </div>
    </div>
</body>
</html>
"""

    def send_return_reminder(self, student_email, student_name, instrument_info, due_date, days_until_due=None):
        """Send reminder email when a checkout is due."""
        if not self.config.get('EMAIL_ENABLED', False):
            self.logger.warning("Email notifications disabled")
            return False

        if not student_email:
            self.logger.warning("No student email provided for return reminder")
            return False

        try:
            if isinstance(due_date, str):
                try:
                    due_date_obj = datetime.fromisoformat(due_date).date()
                except ValueError:
                    self.logger.warning(f"Invalid due date string for reminder: {due_date}")
                    return False
            elif isinstance(due_date, datetime):
                due_date_obj = due_date.date()
            elif isinstance(due_date, date):
                due_date_obj = due_date
            else:
                due_date_obj = getattr(due_date, 'date', lambda: None)()

            if not due_date_obj:
                self.logger.warning("Unable to parse due date for reminder")
                return False

            instrument_brand = instrument_info.get('brand', 'N/A')
            instrument_type = instrument_info.get('type', 'N/A')
            uuid = instrument_info.get('uuid', 'N/A')

            due_display = due_date_obj.strftime('%B %d, %Y')
            if days_until_due is None:
                days_until_due = (due_date_obj - datetime.now().date()).days

            if days_until_due > 0:
                subject = f"Reminder: Return {instrument_brand} {instrument_type} in {days_until_due} day(s)"
                reminder_intro = f"This is a reminder to return your checked-out instrument in {days_until_due} day(s), by {due_display}."
            elif days_until_due == 0:
                subject = f"Due today: Return {instrument_brand} {instrument_type}"
                reminder_intro = f"This is a reminder that your checked-out instrument is due today ({due_display})."
            else:
                overdue_days = abs(days_until_due)
                subject = f"Overdue: Return {instrument_brand} {instrument_type}"
                reminder_intro = f"Your checked-out instrument is overdue by {overdue_days} day(s). It was due on {due_display}."

            html_body = self._get_return_reminder_html(
                student_name,
                instrument_brand,
                instrument_type,
                uuid,
                due_date_obj,
                days_until_due=days_until_due,
            )

            plain_text = f"""
Hello {student_name},

{reminder_intro}

INSTRUMENT DETAILS:
- Make: {instrument_brand}
- Model: {instrument_type}
- UUID/Barcode: {uuid}

Please contact the music department if you need an extension.

Thank you,
{self.app_name}
"""

            msg = MIMEMultipart('alternative')
            msg['From'] = self.address
            msg['To'] = student_email
            msg['Subject'] = subject
            msg.attach(MIMEText(plain_text, 'plain'))
            msg.attach(MIMEText(html_body, 'html'))

            self._send_message_with_retry(msg)
            self.logger.info(f"✓ Return reminder sent to {student_email} for UUID {uuid}")
            return True
        except Exception as e:
            self.logger.error("Failed to send return reminder", exc_info=True)
            self.logger.error(f"Error message: {e}")
            return False

    def send_renewal_notification(self, student_email, student_name, instrument_info, new_term, new_due_date):
        """Notify a student that their instrument checkout has been renewed."""
        if not self.config.get('EMAIL_ENABLED', False):
            self.logger.warning("Email notifications disabled")
            return False

        if not student_email:
            self.logger.warning("No student email provided for renewal notification")
            return False

        instrument_brand = instrument_info.get('brand', 'N/A')
        instrument_type = instrument_info.get('type', 'N/A')
        uuid = instrument_info.get('uuid', 'N/A')

        if hasattr(new_due_date, 'strftime'):
            due_display = new_due_date.strftime('%B %d, %Y')
        else:
            due_display = str(new_due_date)

        subject = f"Checkout Renewed: {instrument_brand} {instrument_type} — new due {due_display}"

        html_body = f"""
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif; background: #f5f5f5; margin: 0; padding: 0; color: #333; }}
        .email-container {{ max-width: 600px; margin: 20px auto; background: white; border-radius: 8px; box-shadow: 0 2px 8px rgba(0,0,0,0.1); overflow: hidden; }}
        .header {{ background: linear-gradient(135deg, #2563eb 0%, #1d4ed8 100%); color: white; padding: 28px 20px; text-align: center; }}
        .header h1 {{ margin: 0; font-size: 22px; }}
        .content {{ padding: 24px 20px; }}
        .info-row {{ border-left: 3px solid #2563eb; padding-left: 12px; margin-bottom: 12px; }}
        .info-label {{ font-size: 12px; font-weight: 600; color: #666; text-transform: uppercase; }}
        .info-value {{ font-size: 14px; font-weight: 500; margin-top: 2px; }}
        .footer {{ background: #f8f9fa; padding: 16px; text-align: center; font-size: 12px; color: #666; border-top: 1px solid #e0e0e0; }}
        .footer p {{ margin: 5px 0; }}
    </style>
</head>
<body>
    <div class="email-container">
        <div class="header">
            <h1>Checkout Renewed</h1>
        </div>
        <div class="content">
            <p>Hello {student_name},</p>
            <p>Your instrument checkout has been renewed. Here are the updated details:</p>
            <div class="info-row">
                <div class="info-label">Instrument</div>
                <div class="info-value">{instrument_brand} {instrument_type}</div>
            </div>
            <div class="info-row">
                <div class="info-label">UUID / Barcode</div>
                <div class="info-value" style="font-family: 'Courier New', monospace;">{uuid}</div>
            </div>
            <div class="info-row">
                <div class="info-label">New Term</div>
                <div class="info-value">{new_term.title()}</div>
            </div>
            <div class="info-row">
                <div class="info-label">New Due Date</div>
                <div class="info-value">{due_display}</div>
            </div>
        </div>
        <div class="footer">
            <p><strong>{self.app_name}</strong></p>
            <p>This is an automated confirmation. Please do not reply to this email.</p>
            <p style="margin-top:8px;font-size:11px;color:rgba(0,0,0,0.45);">&lt;/&gt; Developed by Neel Bansal</p>
        </div>
    </div>
</body>
</html>
"""

        plain_text = f"""Hello {student_name},

Your instrument checkout has been renewed.

Instrument: {instrument_brand} {instrument_type}
UUID/Barcode: {uuid}
New Term: {new_term.title()}
New Due Date: {due_display}

Thank you,
{self.app_name}
"""

        try:
            msg = MIMEMultipart('alternative')
            msg['From'] = self.address
            msg['To'] = student_email
            msg['Subject'] = subject
            msg.attach(MIMEText(plain_text, 'plain'))
            msg.attach(MIMEText(html_body, 'html'))
            self._send_message_with_retry(msg)
            self.logger.info(f"✓ Renewal notification sent to {student_email}")
            return True
        except Exception as e:
            self.logger.error("Failed to send renewal notification", exc_info=True)
            self.logger.error(f"Error message: {e}")
            return False

    def send_return_confirmation(self, student_email, student_name, instrument_info, returned_at=None):
        """Notify a student that their instrument was marked as returned."""
        if not self.config.get('EMAIL_ENABLED', False):
            self.logger.warning("Email notifications disabled")
            return False

        if not student_email:
            self.logger.warning("No student email provided for return confirmation")
            return False

        returned_dt = returned_at or datetime.now()
        if isinstance(returned_dt, str):
            try:
                returned_dt = datetime.fromisoformat(returned_dt)
            except Exception:
                returned_dt = datetime.now()

        instrument_brand = instrument_info.get('brand', 'N/A')
        instrument_type = instrument_info.get('type', 'N/A')
        uuid = instrument_info.get('uuid', 'N/A')

        returned_display = returned_dt.strftime('%B %d, %Y')
        subject = f"Confirmation: {instrument_brand} {instrument_type} returned"

        html_body = f"""
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif; background: #f5f5f5; margin: 0; padding: 0; color: #333; }}
        .email-container {{ max-width: 600px; margin: 20px auto; background: white; border-radius: 8px; box-shadow: 0 2px 8px rgba(0,0,0,0.1); overflow: hidden; }}
        .header {{ background: linear-gradient(135deg, #16a34a 0%, #15803d 100%); color: white; padding: 28px 20px; text-align: center; }}
        .header h1 {{ margin: 0; font-size: 22px; }}
        .content {{ padding: 24px 20px; }}
        .info-row {{ border-left: 3px solid #16a34a; padding-left: 12px; margin-bottom: 12px; }}
        .info-label {{ font-size: 12px; font-weight: 600; color: #666; text-transform: uppercase; }}
        .info-value {{ font-size: 14px; font-weight: 500; }}
        .footer {{ background: #f8f9fa; padding: 16px; text-align: center; font-size: 12px; color: #666; }}
    </style>
</head>
<body>
    <div class="email-container">
        <div class="header">
            <h1>Return Confirmed</h1>
        </div>
        <div class="content">
            <p>Hello {student_name},</p>
            <p>Your instrument has been marked as returned. Thank you!</p>
            <div class="info-row">
                <div class="info-label">Instrument</div>
                <div class="info-value">{instrument_brand} {instrument_type}</div>
            </div>
            <div class="info-row">
                <div class="info-label">UUID / Barcode</div>
                <div class="info-value" style="font-family: 'Courier New', monospace;">{uuid}</div>
            </div>
            <div class="info-row">
                <div class="info-label">Returned On</div>
                <div class="info-value">{returned_display}</div>
            </div>
        </div>
        <div class="footer">
            <p><strong>{self.app_name}</strong></p>
            <p>This is an automated confirmation. Please do not reply to this email.</p>
            <p style="margin-top:8px;font-size:11px;color:rgba(0,0,0,0.45);">&lt;/&gt; Developed by Neel Bansal</p>
        </div>
    </div>
</body>
</html>
"""

        plain_text = f"""
Hello {student_name},

Your instrument has been marked as returned on {returned_display}.

Instrument: {instrument_brand} {instrument_type}
UUID/Barcode: {uuid}

Thank you,
{self.app_name}
"""

        msg = MIMEMultipart('alternative')
        msg['From'] = self.address
        msg['To'] = student_email
        msg['Subject'] = subject
        msg.attach(MIMEText(plain_text, 'plain'))
        msg.attach(MIMEText(html_body, 'html'))

        try:
            self._send_message_with_retry(msg)
            self.logger.info(f"✓ Return confirmation sent to {student_email}")
            return True
        except Exception as e:
            self.logger.error("Failed to send return confirmation", exc_info=True)
            self.logger.error(f"Error message: {e}")
            return False


    def send_renewal_rejection(self, student_email, student_name, instrument_info, reason):
        """Send rejection email to student for a denied renewal request."""
        if not self.config.get('EMAIL_ENABLED', False):
            self.logger.warning("Email notifications disabled")
            return False
        if not student_email:
            self.logger.warning(f"No email provided for student {student_name}")
            return False

        subject = f"Renewal Request — Unable to Process | {self.app_name}"
        checkout_form_url = self.config.get('STUDENT_CHECKOUT_FORM_URL', '')
        renewal_form_url = self.config.get('STUDENT_RENEWAL_FORM_URL', '')

        # Build form buttons
        form_buttons = ''
        if checkout_form_url or renewal_form_url:
            btns = []
            if checkout_form_url:
                btns.append(f'<a href="{checkout_form_url}" style="display:inline-block;margin:8px 6px;padding:10px 20px;background:#28a745;color:#fff;text-decoration:none;border-radius:4px;font-weight:bold;">Submit a New Checkout Request</a>')
            if renewal_form_url:
                btns.append(f'<a href="{renewal_form_url}" style="display:inline-block;margin:8px 6px;padding:10px 20px;background:#007bff;color:#fff;text-decoration:none;border-radius:4px;font-weight:bold;">Submit a Renewal Request</a>')
            form_buttons = '<div style="text-align:center;margin-top:24px;">' + ''.join(btns) + '</div>'

        html_body = f"""
<div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;">
  <div style="background:#dc3545;padding:20px;text-align:center;">
    <h2 style="color:#fff;margin:0;">Renewal Request — Unable to Process</h2>
  </div>
  <div style="padding:24px;background:#fff;">
    <p>Hello {student_name},</p>
    <p>We were unable to process your instrument renewal request. Please see the details below.</p>
    <table style="width:100%;border-collapse:collapse;margin:16px 0;">
      <tr style="background:#f8f9fa;">
        <td style="padding:8px 12px;font-weight:bold;width:40%;">Instrument</td>
        <td style="padding:8px 12px;">{instrument_info}</td>
      </tr>
      <tr>
        <td style="padding:8px 12px;font-weight:bold;">Reason</td>
        <td style="padding:8px 12px;color:#dc3545;">{reason}</td>
      </tr>
    </table>
    <p>If you have questions, please contact the music department directly.</p>
    {form_buttons}
  </div>
  <div style="background:#f8f9fa;padding:12px;text-align:center;">
    <small style="color:#6c757d;">{self.app_name}</small>
  </div>
</div>
"""

        plain_text = f"""Hello {student_name},

We were unable to process your instrument renewal request.

Instrument: {instrument_info}
Reason: {reason}

If you have questions, please contact the music department directly.
"""
        if checkout_form_url:
            plain_text += f'\nSubmit a new checkout request: {checkout_form_url}'
        if renewal_form_url:
            plain_text += f'\nSubmit a renewal request: {renewal_form_url}'
        plain_text += f'\n\n{self.app_name}'

        try:
            msg = MIMEMultipart('alternative')
            msg['From'] = self.address
            msg['To'] = student_email
            msg['Subject'] = subject
            msg.attach(MIMEText(plain_text, 'plain'))
            msg.attach(MIMEText(html_body, 'html'))
            self._send_message_with_retry(msg)
            self.logger.info(f"Sent renewal rejection to {student_email}")
            return True
        except Exception as e:
            self.logger.error(f"Failed to send renewal rejection to {student_email}: {e}")
            return False


    def send_password_reset_email(self, recipient_email, reset_url, expiration_minutes):
        """Send a password reset link to `recipient_email`.

        The caller is responsible for only invoking this when an account exists
        — but to avoid leaking that fact via differential timing/log noise, we
        treat a missing EMAIL_ENABLED or empty recipient as a silent no-op
        rather than raising.
        """
        if not self.config.get('EMAIL_ENABLED', False):
            self.logger.warning("Password reset requested but email is disabled")
            return False
        if not recipient_email:
            return False

        subject = f"Password reset request — {self.app_name}"

        html_body = f"""
<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"></head>
<body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;background:#f5f5f5;margin:0;padding:0;color:#333;">
  <div style="max-width:600px;margin:20px auto;background:#fff;border-radius:8px;box-shadow:0 2px 8px rgba(0,0,0,0.08);overflow:hidden;">
    <div style="background:linear-gradient(135deg,#2563eb 0%,#4f46e5 100%);color:#fff;padding:28px 24px;">
      <h1 style="margin:0;font-size:22px;">Password Reset</h1>
    </div>
    <div style="padding:24px;">
      <p>Hello,</p>
      <p>We received a request to reset the password for your <strong>{self.app_name}</strong> account.
      Click the button below to choose a new password. This link expires in
      <strong>{expiration_minutes} minute(s)</strong> and can only be used once.</p>
      <div style="text-align:center;margin:24px 0;">
        <a href="{reset_url}" style="display:inline-block;background:#2563eb;color:#fff;padding:14px 28px;text-decoration:none;border-radius:6px;font-weight:600;">Reset Password</a>
      </div>
      <p style="font-size:13px;color:#555;">If the button doesn't work, copy and paste this link into your browser:</p>
      <p style="font-size:12px;word-break:break-all;color:#2563eb;">{reset_url}</p>
      <hr style="border:none;border-top:1px solid #e5e7eb;margin:24px 0;">
      <p style="font-size:13px;color:#666;">If you did not request a password reset, you can safely ignore this
      email — your password will not change unless you click the link above and complete the form.</p>
    </div>
    <div style="background:#f9fafb;padding:16px 24px;font-size:12px;color:#6b7280;text-align:center;border-top:1px solid #e5e7eb;">
      <p style="margin:0;"><strong>{self.app_name}</strong></p>
      <p style="margin:4px 0 0 0;">This is an automated message. Please do not reply.</p>
    </div>
  </div>
</body>
</html>
"""

        plain_text = (
            f"Hello,\n\n"
            f"We received a request to reset the password for your {self.app_name} account.\n"
            f"Open the following link to choose a new password (expires in "
            f"{expiration_minutes} minute(s), one-time use):\n\n"
            f"{reset_url}\n\n"
            f"If you did not request a password reset, you can ignore this email.\n"
        )

        try:
            msg = MIMEMultipart('alternative')
            msg['From'] = self.address
            msg['To'] = recipient_email
            msg['Subject'] = subject
            msg.attach(MIMEText(plain_text, 'plain'))
            msg.attach(MIMEText(html_body, 'html'))
            self._send_message_with_retry(msg)
            self.logger.info(f"Sent password reset email to {recipient_email}")
            return True
        except Exception as e:
            self.logger.error(f"Failed to send password reset email: {e}", exc_info=True)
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
                with locked_file_path(self.csv_file):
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

        with locked_file_path(self.csv_file):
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


class ReturnReminderTracker:
    """Track sent return reminders to avoid duplicate emails for the same due date."""

    FIELDNAMES = ['instrument_uuid', 'due_date', 'sent_at']

    def __init__(self, csv_file):
        self.csv_file = csv_file
        self._cache = self._load_cache()

    def _load_cache(self):
        cache = set()
        if os.path.exists(self.csv_file):
            try:
                with locked_file_path(self.csv_file):
                    with open(self.csv_file, 'r', encoding='utf-8') as f:
                        reader = csv.DictReader(f)
                        for row in reader:
                            instrument_uuid = (row.get('instrument_uuid') or '').strip()
                            due_date = self._normalize_due_date(row.get('due_date'))
                            if instrument_uuid and due_date:
                                cache.add((instrument_uuid, due_date))
            except Exception:
                pass
        return cache

    @staticmethod
    def _normalize_due_date(due_date):
        if due_date is None:
            return ''
        if hasattr(due_date, 'isoformat'):
            return due_date.isoformat()
        return str(due_date).strip()

    def was_sent(self, instrument_uuid, due_date):
        normalized_due_date = self._normalize_due_date(due_date)
        return (instrument_uuid, normalized_due_date) in self._cache

    def mark_sent(self, instrument_uuid, due_date):
        normalized_due_date = self._normalize_due_date(due_date)
        if not instrument_uuid or not normalized_due_date:
            return

        with locked_file_path(self.csv_file):
            reminder_key = (instrument_uuid, normalized_due_date)
            if reminder_key in self._cache:
                return

            file_exists = os.path.exists(self.csv_file)
            os.makedirs(os.path.dirname(self.csv_file), exist_ok=True)

            with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                if not file_exists or os.path.getsize(self.csv_file) == 0:
                    writer.writeheader()
                sent_at = datetime.now().isoformat()
                writer.writerow({
                    'instrument_uuid': instrument_uuid,
                    'due_date': normalized_due_date,
                    'sent_at': sent_at,
                })

            self._cache.add(reminder_key)

    def clear_for_instrument(self, instrument_uuid):
        """Remove all reminder records for an instrument UUID."""
        instrument_uuid = (instrument_uuid or '').strip()
        if not instrument_uuid:
            return

        with locked_file_path(self.csv_file):
            self._cache = {item for item in self._cache if item[0] != instrument_uuid}

            if not os.path.exists(self.csv_file):
                return

            rows = []
            try:
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        if (row.get('instrument_uuid') or '').strip() != instrument_uuid:
                            rows.append(row)
            except FileNotFoundError:
                return

            atomic_write_csv(self.csv_file, self.FIELDNAMES, rows)

    def rename_uuid(self, old_uuid, new_uuid):
        """Rewrite every reminder row's instrument_uuid from old_uuid to new_uuid."""
        old_uuid = (old_uuid or '').strip()
        new_uuid = (new_uuid or '').strip()
        if not old_uuid or not new_uuid or old_uuid == new_uuid:
            return 0
        renamed = 0
        with locked_file_path(self.csv_file):
            self._cache = {
                (new_uuid if k == old_uuid else k, due) for (k, due) in self._cache
            }
            if not os.path.exists(self.csv_file):
                return 0
            rows = []
            with open(self.csv_file, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    if (row.get('instrument_uuid') or '').strip() == old_uuid:
                        row['instrument_uuid'] = new_uuid
                        renamed += 1
                    rows.append(row)
            if renamed:
                atomic_write_csv(self.csv_file, self.FIELDNAMES, rows)
        return renamed


class DailyAdminSummaryQueue:
    """Queue new checkout requests for a single daily admin summary."""

    FIELDNAMES = [
        'summary_date', 'row_number', 'student_name', 'student_id', 'grad_year',
        'checkout_term', 'instrument_brand', 'instrument_type', 'uuid', 'timestamp'
    ]

    def __init__(self, csv_file, sent_log_file):
        self.csv_file = csv_file
        self.sent_log_file = sent_log_file
        self._queue = self._load_queue()
        self._sent = self._load_sent_dates()

    def _load_queue(self):
        queue = []
        if os.path.exists(self.csv_file):
            try:
                with locked_file_path(self.csv_file):
                    with open(self.csv_file, 'r', encoding='utf-8') as f:
                        reader = csv.DictReader(f)
                        for row in reader:
                            queue.append(row)
            except Exception:
                pass
        return queue

    def _load_sent_dates(self):
        sent = set()
        if os.path.exists(self.sent_log_file):
            try:
                with locked_file_path(self.sent_log_file):
                    with open(self.sent_log_file, 'r', encoding='utf-8') as f:
                        for line in f:
                            line_value = line.strip()
                            if line_value:
                                sent.add(line_value)
            except Exception:
                pass
        return sent

    def add_request(self, row_number, req, summary_date):
        date_str = summary_date.isoformat() if hasattr(summary_date, 'isoformat') else str(summary_date)
        with locked_file_path(self.csv_file):
            # Avoid duplicates for the same row/date
            for existing in self._queue:
                if existing.get('row_number') == str(row_number) and existing.get('summary_date') == date_str:
                    return

            record = {
                'summary_date': date_str,
                'row_number': str(row_number),
                'student_name': req.get('student_name', ''),
                'student_id': req.get('student_id', ''),
                'grad_year': req.get('grad_year', ''),
                'checkout_term': req.get('checkout_term', ''),
                'instrument_brand': req.get('instrument_brand', ''),
                'instrument_type': req.get('instrument_type', ''),
                'uuid': req.get('uuid', ''),
                'timestamp': req.get('timestamp', ''),
            }

            file_exists = os.path.exists(self.csv_file)
            os.makedirs(os.path.dirname(self.csv_file), exist_ok=True)
            with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                if not file_exists or os.path.getsize(self.csv_file) == 0:
                    writer.writeheader()
                writer.writerow(record)

            self._queue.append(record)

    def get_for_date(self, date_value):
        date_str = date_value.isoformat() if hasattr(date_value, 'isoformat') else str(date_value)
        return [row for row in self._queue if row.get('summary_date') == date_str]

    def clear_date(self, date_value):
        date_str = date_value.isoformat() if hasattr(date_value, 'isoformat') else str(date_value)
        with locked_file_path(self.csv_file):
            self._queue = [row for row in self._queue if row.get('summary_date') != date_str]
            atomic_write_csv(self.csv_file, self.FIELDNAMES, self._queue)

    def was_sent(self, date_value):
        date_str = date_value.isoformat() if hasattr(date_value, 'isoformat') else str(date_value)
        return date_str in self._sent

    def mark_sent(self, date_value):
        date_str = date_value.isoformat() if hasattr(date_value, 'isoformat') else str(date_value)
        with locked_file_path(self.sent_log_file):
            if date_str in self._sent:
                return

            self._sent.add(date_str)
            lines = [f"{value}\n" for value in sorted(self._sent)]
            atomic_write_lines(self.sent_log_file, lines)
