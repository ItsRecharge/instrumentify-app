"""Email notification service."""

import csv
import logging
import os
import smtplib
from datetime import datetime
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart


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
            
            <div class="button-container">
                <a href="{self.app_url}/admin/dashboard" class="cta-button">Review Request in Dashboard</a>
            </div>
        </div>
        
        <div class="footer">
            <p><strong>{self.app_name}</strong></p>
            <p>This is an automated notification. Please do not reply to this email.</p>
            <p style="margin-top: 8px; font-size: 11px; opacity: 0.7;"><i class="fas fa-code"></i> Developed by Neel Bansal</p>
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
            <a class=\"cta\" href=\"{self.app_url}/admin/dashboard\">Open Dashboard</a>
        </div>
        <div class=\"footer\">
            <p><strong>{self.app_name}</strong> · Automated summary notification</p>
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

            self.logger.info(f"Connecting to SMTP server for daily summary: {self.host}:{self.port}")
            with smtplib.SMTP(self.host, self.port, timeout=30) as server:
                server.starttls()
                server.login(self.address, self.password)
                server.send_message(msg)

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
        </div>
        
        <div class="footer">
            <p><strong>{self.app_name}</strong></p>
            <p>This is an automated notification. Please do not reply to this email.</p>
            <p style="margin-top: 8px; font-size: 11px; opacity: 0.7;"><i class="fas fa-code"></i> Developed by Neel Bansal</p>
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
            
            # Create message with both plain text and HTML alternatives
            msg = MIMEMultipart('alternative')
            msg['From'] = self.address
            msg['To'] = student_email
            msg['Subject'] = subject
            msg.attach(MIMEText(plain_text, 'plain'))
            msg.attach(MIMEText(html_body, 'html'))
            
            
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

    def _get_return_reminder_html(self, student_name, instrument_brand, instrument_type, uuid, due_date):
        """Generate HTML for return reminder emails."""
        due_display = due_date.strftime('%B %d, %Y')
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
            <div class="status-badge">Due by {due_display}</div>
        </div>
        <div class="content">
            <p>Hello {student_name},</p>
            <p>This is a friendly reminder to return your checked-out instrument by <strong>{due_display}</strong>.</p>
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
            <div class="button-container">
                <a href="{self.app_url}/admin/dashboard" class="cta-button">View Details</a>
            </div>
        </div>
        <div class="footer">
            <p><strong>{self.app_name}</strong></p>
            <p>This is an automated reminder. Please do not reply to this email.</p>
        </div>
    </div>
</body>
</html>
"""

    def send_return_reminder(self, student_email, student_name, instrument_info, due_date):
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
            else:
                due_date_obj = getattr(due_date, 'date', lambda: None)()

            if not due_date_obj:
                self.logger.warning("Unable to parse due date for reminder")
                return False

            instrument_brand = instrument_info.get('brand', 'N/A')
            instrument_type = instrument_info.get('type', 'N/A')
            uuid = instrument_info.get('uuid', 'N/A')

            due_display = due_date_obj.strftime('%B %d, %Y')
            subject = f"Reminder: Return {instrument_brand} {instrument_type} by {due_display}"

            html_body = self._get_return_reminder_html(
                student_name,
                instrument_brand,
                instrument_type,
                uuid,
                due_date_obj
            )

            plain_text = f"""
Hello {student_name},

This is a reminder to return your checked-out instrument by {due_display}.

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

            self.logger.info(f"Connecting to SMTP server for return reminder: {self.host}:{self.port}")

            with smtplib.SMTP(self.host, self.port, timeout=30) as server:
                server.starttls()
                server.login(self.address, self.password)
                server.send_message(msg)

            self.logger.info(f"✓ Return reminder sent to {student_email} for UUID {uuid}")
            return True
        except Exception as e:
            self.logger.error("Failed to send return reminder", exc_info=True)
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
            with smtplib.SMTP(self.host, self.port, timeout=30) as server:
                server.starttls()
                server.login(self.address, self.password)
                server.send_message(msg)
            self.logger.info(f"✓ Return confirmation sent to {student_email}")
            return True
        except Exception as e:
            self.logger.error("Failed to send return confirmation", exc_info=True)
            self.logger.error(f"Error message: {e}")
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
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        key = (row.get('instrument_uuid'), row.get('due_date'))
                        cache.add(key)
            except Exception:
                pass
        return cache

    def was_sent(self, instrument_uuid, due_date):
        return (instrument_uuid, due_date) in self._cache

    def mark_sent(self, instrument_uuid, due_date):
        if not instrument_uuid or not due_date:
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
                'due_date': due_date,
                'sent_at': sent_at,
            })

        self._cache.add((instrument_uuid, due_date))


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
                with open(self.sent_log_file, 'r', encoding='utf-8') as f:
                    for line in f:
                        sent.add(line.strip())
            except Exception:
                pass
        return sent

    def add_request(self, row_number, req, summary_date):
        date_str = summary_date.isoformat() if hasattr(summary_date, 'isoformat') else str(summary_date)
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
        self._queue = [row for row in self._queue if row.get('summary_date') != date_str]

        os.makedirs(os.path.dirname(self.csv_file), exist_ok=True)
        with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
            writer.writeheader()
            for row in self._queue:
                writer.writerow(row)

    def was_sent(self, date_value):
        date_str = date_value.isoformat() if hasattr(date_value, 'isoformat') else str(date_value)
        return date_str in self._sent

    def mark_sent(self, date_value):
        date_str = date_value.isoformat() if hasattr(date_value, 'isoformat') else str(date_value)
        if date_str in self._sent:
            return

        os.makedirs(os.path.dirname(self.sent_log_file), exist_ok=True)
        with open(self.sent_log_file, 'a', encoding='utf-8') as f:
            f.write(date_str + '\n')
        self._sent.add(date_str)
