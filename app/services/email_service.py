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

_DAILY_SEND_WARN_THRESHOLD = 400  # gmail cuts you off around 500

_SMTP_TIMEOUT_SECONDS = 30  #x2 attempts = worst case wait


class EmailService:
    def __init__(self, config, app_name):
        self.config = config
        self.host = config.get('EMAIL_HOST', '')
        self.port = config.get('EMAIL_PORT', 587)
        self.address = config.get('EMAIL_ADDRESS', '')
        self.password = config.get('EMAIL_PASSWORD', '')
        self.app_name = app_name
        self.app_url = config.get('APP_URL', 'https://your-domain.com')  # only for links in the emails
        self.logger = logging.getLogger('email')
        self._daily_counts: dict = {}
        self._send_lock = threading.Lock()

    def _track_send(self) -> int:
        with self._send_lock:
            tday = date.today().isoformat()
            n = self._daily_counts.get(tday, 0) + 1
            self._daily_counts = {tday: n}  # only keep today
        if n >= _DAILY_SEND_WARN_THRESHOLD:
            self.logger.warning(
                f"Daily SMTP send count is {n} — approaching the ~500/day Gmail limit. "
                "Consider switching to a transactional email provider."
            )
        return n

    def _send_message_with_retry(self, msg, max_attempts: int = 2) -> bool:
        retryable = (
            smtplib.SMTPServerDisconnected,
            smtplib.SMTPConnectError,
            ConnectionError,
            TimeoutError,
            socket.timeout,
            socket.gaierror,
            OSError,  #oserror covers most of these anyway
        )
        last_err = None
        for i in range(max_attempts):
            try:
                with smtplib.SMTP(self.host, self.port, timeout=_SMTP_TIMEOUT_SECONDS) as smtp:
                    smtp.starttls()  # port 587
                    smtp.login(self.address, self.password)
                    smtp.send_message(msg)
                self._track_send()
                return True
            except smtplib.SMTPRecipientsRefused as e:  # bad address, retrying wont help
                self.logger.warning(f"Hard bounce — recipients refused: {list(e.recipients.keys())}")
                raise
            except smtplib.SMTPAuthenticationError:  #wrong app password, dont retry
                raise
            except smtplib.SMTPResponseException as e:
                if e.smtp_code and e.smtp_code < 500 and i < max_attempts - 1:  # 4xx = try again, 5xx = give up
                    last_err = e
                    time.sleep(2 ** i)
                    continue
                raise
            except retryable as e:
                last_err = e
                if i < max_attempts - 1:
                    time.sleep(2 ** i)
                    continue
        if last_err:
            raise last_err
        return False


    def _send_plain(self, recipient_email, subject, body):
        if not self.config.get('EMAIL_ENABLED'):
            raise RuntimeError('Email is not enabled')  # invite route catches this
        msg = MIMEMultipart('alternative')
        msg['Subject'] = subject
        msg['From'] = self.address
        msg['To'] = recipient_email
        msg.attach(MIMEText(body, 'plain'))
        self._send_message_with_retry(msg)


    def _get_admin_email_html(self, student_name, student_id, grad_year, checkout_term, 
                              instrument_brand, instrument_type, uuid):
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
            <h1>New Checkout Request</h1>
            <p style="margin: 10px 0 0 0; opacity: 0.9;">Action Required</p>
        </div>
        
        <div class="content">
            <div class="urgency-badge">Requires Your Attention</div>
            
            <p>A new instrument checkout request has been submitted and requires your approval.</p>
            
            <div class="divider"></div>
            
            <div class="section">
                <div class="section-title">Student Information</div>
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
                <div class="section-title">Instrument Requested</div>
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

            name = request_data.get('student_name', 'Unknown')
            brand = request_data.get('instrument_brand', 'N/A')
            itype = request_data.get('instrument_type', 'N/A')
            uid = request_data.get('uuid', 'N/A')
            term = request_data.get('checkout_term', 'N/A')
            gyear = request_data.get('grad_year', 'N/A')
            sid = request_data.get('student_id', 'N/A')

            subj = f"New Checkout Request: {name} - {brand} {itype}"
            self.logger.debug(f"Email subject: {subj}")

            html = self._get_admin_email_html(  #html version, plain text is below
                name, sid, gyear, term,
                brand, itype, uid
            )

            msg = MIMEMultipart('alternative')
            msg['From'] = self.address
            msg['To'] = ', '.join(admin_emails)
            msg['Subject'] = subj

            txt = f"""
A new instrument checkout request has been submitted and requires your approval.

STUDENT INFORMATION:
- Name: {name}
- Student ID: {sid}
- Graduation Year: {gyear}
- Checkout Term: {term}

INSTRUMENT REQUESTED:
- Make: {brand}
- Model: {itype}
- UUID/Barcode: {uid}

Please log in to Instrumentify to approve or deny this request.
Visit: {self.app_url}/admin/dashboard

This is an automated notification from {self.app_name}.
"""

            msg.attach(MIMEText(txt, 'plain'))
            msg.attach(MIMEText(html, 'html'))


            self.logger.info(f"Sending admin notification via {self.host}:{self.port}")
            self._send_message_with_retry(msg)
            self.logger.info(f"Email notification sent to {len(admin_emails)} admin(s)")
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
        if not self.config.get('EMAIL_ENABLED', False):
            self.logger.warning("Email notifications disabled")
            return False

        if not admin_emails:
            self.logger.error("No admin emails found for daily summary")
            return False

        if not requests:  # nothing new, dont send an empty one
            self.logger.info("No requests to include in daily summary")
            return False

        ds = summary_date.strftime('%B %d, %Y') if hasattr(summary_date, 'strftime') else str(summary_date)  # sometimes its already a string
        subj = f"Daily Checkout Summary - {ds} ({len(requests)} new)"

        rows = "".join([  # one table row per request
            f"""
                <tr>
                    <td style='padding:8px;border-bottom:1px solid #eee;'>{r.get('student_name','')}</td>
                    <td style='padding:8px;border-bottom:1px solid #eee;'>{r.get('student_id','')}</td>
                    <td style='padding:8px;border-bottom:1px solid #eee;'>{r.get('grad_year','')}</td>
                    <td style='padding:8px;border-bottom:1px solid #eee;'>{r.get('checkout_term','')}</td>
                    <td style='padding:8px;border-bottom:1px solid #eee;'>{r.get('instrument_brand','')}</td>
                    <td style='padding:8px;border-bottom:1px solid #eee;'>{r.get('instrument_type','')}</td>
                    <td style='padding:8px;border-bottom:1px solid #eee;font-family:monospace;'>{r.get('uuid','')}</td>
                </tr>
            """ for r in requests
        ])

        html = f"""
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
            <p>{ds} · {len(requests)} new request(s)</p>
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
                    {rows}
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

        lines = [
            f"Daily Checkout Summary - {ds}",
            f"New requests: {len(requests)}",
            "",
        ]
        for r in requests:
            lines.append(
                f"- {r.get('student_name','Unknown')} | ID {r.get('student_id','')} | {r.get('grad_year','')} | {r.get('checkout_term','')} | {r.get('instrument_brand','')} {r.get('instrument_type','')} | UUID {r.get('uuid','')}"
            )
        lines.append("")
        lines.append(f"Review: {self.app_url}/admin/dashboard")
        txt = "\n".join(lines)

        try:
            msg = MIMEMultipart('alternative')
            msg['From'] = self.address
            msg['To'] = ', '.join(admin_emails)
            msg['Subject'] = subj

            msg.attach(MIMEText(txt, 'plain'))
            msg.attach(MIMEText(html, 'html'))

            self._send_message_with_retry(msg)
            self.logger.info(f"Daily summary sent to {len(admin_emails)} admin(s)")
            return True
        except Exception as e:
            self.logger.error("Failed to send daily summary", exc_info=True)
            self.logger.error(f"Error message: {e}")
            return False

    def _get_student_email_html(self, student_name, instrument_brand, instrument_type, uuid, status, reason=''):
        if status == 'approved':
            color = '#28a745'
            st_text = 'APPROVED'  # green header
            blurb = f"""
            <p>Good news! Your instrument checkout request has been <strong>APPROVED</strong>.</p>
            <p>You may pick up your instrument from the music department. Please bring your student ID.</p>
            """
        else:
            color = '#dc3545'
            st_text = 'DENIED'
            blurb = f"""
            <p>We're sorry, but your instrument checkout request has been <strong>DENIED</strong>.</p>
            {'<p><strong>Reason:</strong> ' + reason + '</p>' if reason else '<p>If you have questions, please contact the music department.</p>'}
            """

        co_form = self.config.get('STUDENT_CHECKOUT_FORM_URL', '')
        ren_form = self.config.get('STUDENT_RENEWAL_FORM_URL', '')
        btns_html = ''
        if status == 'denied' and (co_form or ren_form):  # form links only on a denial
            bl = []
            if co_form:
                bl.append(f'<a href="{co_form}" style="display:inline-block;margin:8px 6px;padding:10px 20px;background:#28a745;color:#fff;text-decoration:none;border-radius:4px;font-weight:bold;">Submit a New Checkout Request</a>')
            if ren_form:
                bl.append(f'<a href="{ren_form}" style="display:inline-block;margin:8px 6px;padding:10px 20px;background:#007bff;color:#fff;text-decoration:none;border-radius:4px;font-weight:bold;">Submit a Renewal Request</a>')
            btns_html = '<div style="text-align:center;margin-top:24px;">' + ''.join(bl) + '</div>'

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
            background: linear-gradient(135deg, {color} 0%, {color}dd 100%);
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
            color: {color};
            text-transform: uppercase;
            letter-spacing: 0.5px;
            margin-bottom: 12px;
        }}
        .info-grid {{
            display: grid;
            gap: 12px;
        }}
        .info-row {{
            border-left: 3px solid {color};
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
            <h1>Request {st_text}</h1>
            <div class="status-badge">{st_text}</div>
        </div>
        
        <div class="content">
            <p>Hello {student_name},</p>
            
            {blurb}
            
            <div class="divider"></div>
            
            <div class="section">
                <div class="section-title">Instrument Details</div>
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
            {btns_html}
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



            brand = instrument_info.get('brand', 'N/A')
            itype = instrument_info.get('type', 'N/A')
            uid = instrument_info.get('uuid', 'N/A')

            if status == 'approved':
                subj = f"Checkout Request Approved - {brand} {itype}"
            else:
                subj = f"Checkout Request Denied - {brand} {itype}"

            self.logger.debug(f"Email subject: {subj}")


            html = self._get_student_email_html(
                student_name, brand, itype, uid, status, reason
            )


            if status == 'approved':
                txt = f"""
Hello {student_name},

Good news! Your instrument checkout request has been APPROVED.

INSTRUMENT DETAILS:
- Make: {brand}
- Model: {itype}
- UUID/Barcode: {uid}

You may pick up your instrument from the music department. Please bring your student ID.

Thank you,
{self.app_name}
"""
            else:
                txt = f"""
Hello {student_name},

We're sorry, but your instrument checkout request has been DENIED.

INSTRUMENT REQUESTED:
- Make: {brand}
- Model: {itype}
- UUID/Barcode: {uid}

REASON: {reason if reason else 'Not specified'}

If you have questions, please contact the music department.

Thank you,
{self.app_name}
"""
                co_form = self.config.get('STUDENT_CHECKOUT_FORM_URL', '')
                ren_form = self.config.get('STUDENT_RENEWAL_FORM_URL', '')
                if co_form:
                    txt += f'\nSubmit a new checkout request: {co_form}'

                if ren_form:
                    txt += f'\nAlready have an instrument? Submit a renewal: {ren_form}'



            msg = MIMEMultipart('alternative')
            msg['From'] = self.address
            msg['To'] = student_email
            msg['Subject'] = subj
            msg.attach(MIMEText(txt, 'plain'))
            msg.attach(MIMEText(html, 'html'))


            self.logger.info(f"Sending student notification to {student_email} ({status})")
            self._send_message_with_retry(msg)
            self.logger.info(f"Student notification sent to {student_email} ({status})")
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
        due_str = due_date.strftime('%B %d, %Y')  # due_date is a date here not a string

        if days_until_due is None:
            badge = f"Due by {due_str}"
            intro = f"This is a friendly reminder to return your checked-out instrument by <strong>{due_str}</strong>."
        elif days_until_due > 0:
            badge = f"Due in {days_until_due} day(s)"
            intro = f"Your checked-out instrument is due in <strong>{days_until_due} day(s)</strong> on <strong>{due_str}</strong>."
        elif days_until_due == 0:
            badge = "Due today"
            intro = f"Your checked-out instrument is <strong>due today</strong> ({due_str})."
        else:
            late = abs(days_until_due)
            badge = f"Overdue by {late} day(s)"
            intro = f"Your checked-out instrument is <strong>overdue by {late} day(s)</strong> (due date: <strong>{due_str}</strong>)."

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
            <h1>Return Reminder</h1>
            <div class="status-badge">{badge}</div>
        </div>
        <div class="content">
            <p>Hello {student_name},</p>
            <p>{intro}</p>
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
                    <div class="info-value">{due_str}</div>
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
        if not self.config.get('EMAIL_ENABLED', False):
            self.logger.warning("Email notifications disabled")
            return False

        if not student_email:
            self.logger.warning("No student email provided for return reminder")
            return False

        try:
            if isinstance(due_date, str):  # str, datetime or date depending on who calls it
                try:
                    due_d = datetime.fromisoformat(due_date).date()
                except ValueError:
                    self.logger.warning(f"Invalid due date string for reminder: {due_date}")
                    return False
            elif isinstance(due_date, datetime):
                due_d = due_date.date()
            elif isinstance(due_date, date):
                due_d = due_date
            else:
                due_d = getattr(due_date, 'date', lambda: None)()  # last resort

            if not due_d:
                self.logger.warning("Unable to parse due date for reminder")
                return False

            brand = instrument_info.get('brand', 'N/A')
            itype = instrument_info.get('type', 'N/A')
            uid = instrument_info.get('uuid', 'N/A')

            due_str = due_d.strftime('%B %d, %Y')
            if days_until_due is None:
                days_until_due = (due_d - datetime.now().date()).days  # negative once its late

            if days_until_due > 0:
                subj = f"Reminder: Return {brand} {itype} in {days_until_due} day(s)"
                intro = f"This is a reminder to return your checked-out instrument in {days_until_due} day(s), by {due_str}."
            elif days_until_due == 0:
                subj = f"Due today: Return {brand} {itype}"
                intro = f"This is a reminder that your checked-out instrument is due today ({due_str})."
            else:
                late = abs(days_until_due)
                subj = f"Overdue: Return {brand} {itype}"
                intro = f"Your checked-out instrument is overdue by {late} day(s). It was due on {due_str}."

            html = self._get_return_reminder_html(
                student_name,
                brand,
                itype,
                uid,
                due_d,
                days_until_due=days_until_due,
            )

            txt = f"""
Hello {student_name},

{intro}

INSTRUMENT DETAILS:
- Make: {brand}
- Model: {itype}
- UUID/Barcode: {uid}

Please contact the music department if you need an extension.

Thank you,
{self.app_name}
"""

            msg = MIMEMultipart('alternative')
            msg['From'] = self.address
            msg['To'] = student_email
            msg['Subject'] = subj
            msg.attach(MIMEText(txt, 'plain'))
            msg.attach(MIMEText(html, 'html'))

            self._send_message_with_retry(msg)
            self.logger.info(f"Return reminder sent to {student_email} for UUID {uid}")
            return True
        except Exception as e:
            self.logger.error("Failed to send return reminder", exc_info=True)
            self.logger.error(f"Error message: {e}")
            return False

    def send_renewal_notification(self, student_email, student_name, instrument_info, new_term, new_due_date):
        if not self.config.get('EMAIL_ENABLED', False):
            self.logger.warning("Email notifications disabled")
            return False


        if not student_email:
            self.logger.warning("No student email provided for renewal notification")
            return False

        brand = instrument_info.get('brand', 'N/A')
        itype = instrument_info.get('type', 'N/A')
        uid = instrument_info.get('uuid', 'N/A')

        if hasattr(new_due_date, 'strftime'):  #sometimes its already formatted
            due_str = new_due_date.strftime('%B %d, %Y')
        else:
            due_str = str(new_due_date)

        subj = f"Checkout Renewed: {brand} {itype} — new due {due_str}"


        html = f"""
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
                <div class="info-value">{brand} {itype}</div>
            </div>
            <div class="info-row">
                <div class="info-label">UUID / Barcode</div>
                <div class="info-value" style="font-family: 'Courier New', monospace;">{uid}</div>
            </div>
            <div class="info-row">
                <div class="info-label">New Term</div>
                <div class="info-value">{new_term.title()}</div>
            </div>
            <div class="info-row">
                <div class="info-label">New Due Date</div>
                <div class="info-value">{due_str}</div>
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

        txt = f"""Hello {student_name},

Your instrument checkout has been renewed.

Instrument: {brand} {itype}
UUID/Barcode: {uid}
New Term: {new_term.title()}
New Due Date: {due_str}

Thank you,
{self.app_name}
"""

        try:
            msg = MIMEMultipart('alternative')

            msg['From'] = self.address
            msg['To'] = student_email
            msg['Subject'] = subj
            msg.attach(MIMEText(txt, 'plain'))
            msg.attach(MIMEText(html, 'html'))
            self._send_message_with_retry(msg)
            self.logger.info(f"Renewal notification sent to {student_email}")
            return True
        except Exception as e:
            self.logger.error("Failed to send renewal notification", exc_info=True)
            self.logger.error(f"Error message: {e}")
            return False

    def send_return_confirmation(self, student_email, student_name, instrument_info, returned_at=None):
        if not self.config.get('EMAIL_ENABLED', False):
            self.logger.warning("Email notifications disabled")
            return False


        if not student_email:
            self.logger.warning("No student email provided for return confirmation")
            return False

        ret_dt = returned_at or datetime.now()  # no time given = now
        if isinstance(ret_dt, str):
            try:
                ret_dt = datetime.fromisoformat(ret_dt)
            except Exception:
                ret_dt = datetime.now()


        brand = instrument_info.get('brand', 'N/A')
        itype = instrument_info.get('type', 'N/A')
        uid = instrument_info.get('uuid', 'N/A')

        ret_str = ret_dt.strftime('%B %d, %Y')
        subj = f"Confirmation: {brand} {itype} returned"

        html = f"""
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
                <div class="info-value">{brand} {itype}</div>
            </div>
            <div class="info-row">
                <div class="info-label">UUID / Barcode</div>
                <div class="info-value" style="font-family: 'Courier New', monospace;">{uid}</div>
            </div>
            <div class="info-row">
                <div class="info-label">Returned On</div>
                <div class="info-value">{ret_str}</div>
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



        txt = f"""
Hello {student_name},

Your instrument has been marked as returned on {ret_str}.

Instrument: {brand} {itype}
UUID/Barcode: {uid}

Thank you,
{self.app_name}
"""

        msg = MIMEMultipart('alternative')
        msg['From'] = self.address
        msg['To'] = student_email
        msg['Subject'] = subj
        msg.attach(MIMEText(txt, 'plain'))
        msg.attach(MIMEText(html, 'html'))

        try:
            self._send_message_with_retry(msg)
            self.logger.info(f"Return confirmation sent to {student_email}")
            return True
        except Exception as e:
            self.logger.error("Failed to send return confirmation", exc_info=True)
            self.logger.error(f"Error message: {e}")
            return False


    def send_renewal_rejection(self, student_email, student_name, instrument_info, reason):
        if not self.config.get('EMAIL_ENABLED', False):
            self.logger.warning("Email notifications disabled")
            return False
        if not student_email:
            self.logger.warning(f"No email provided for student {student_name}")
            return False

        subj = f"Renewal Request — Unable to Process | {self.app_name}"
        co_form = self.config.get('STUDENT_CHECKOUT_FORM_URL', '')
        ren_form = self.config.get('STUDENT_RENEWAL_FORM_URL', '')

        btns_html = ''
        if co_form or ren_form:
            bl = []
            if co_form:
                bl.append(f'<a href="{co_form}" style="display:inline-block;margin:8px 6px;padding:10px 20px;background:#28a745;color:#fff;text-decoration:none;border-radius:4px;font-weight:bold;">Submit a New Checkout Request</a>')
            if ren_form:
                bl.append(f'<a href="{ren_form}" style="display:inline-block;margin:8px 6px;padding:10px 20px;background:#007bff;color:#fff;text-decoration:none;border-radius:4px;font-weight:bold;">Submit a Renewal Request</a>')
            btns_html = '<div style="text-align:center;margin-top:24px;">' + ''.join(bl) + '</div>'


        html = f"""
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
    {btns_html}
  </div>
  <div style="background:#f8f9fa;padding:12px;text-align:center;">
    <small style="color:#6c757d;">{self.app_name}</small>
  </div>
</div>
"""

        txt = f"""Hello {student_name},

We were unable to process your instrument renewal request.

Instrument: {instrument_info}
Reason: {reason}

If you have questions, please contact the music department directly.
"""
        if co_form:
            txt += f'\nSubmit a new checkout request: {co_form}'
        if ren_form:
            txt += f'\nSubmit a renewal request: {ren_form}'
        txt += f'\n\n{self.app_name}'

        try:
            msg = MIMEMultipart('alternative')
            msg['From'] = self.address
            msg['To'] = student_email
            msg['Subject'] = subj
            msg.attach(MIMEText(txt, 'plain'))
            msg.attach(MIMEText(html, 'html'))
            self._send_message_with_retry(msg)
            self.logger.info(f"Sent renewal rejection to {student_email}")
            return True
        except Exception as e:
            self.logger.error(f"Failed to send renewal rejection to {student_email}: {e}")
            return False



    def send_password_reset_email(self, recipient_email, reset_url, expiration_minutes):
        if not self.config.get('EMAIL_ENABLED', False):
            self.logger.warning("Password reset requested but email is disabled")
            return False
        if not recipient_email:
            return False

        subj = f"Password reset request — {self.app_name}"

        html = f"""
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

        txt = (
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
            msg['Subject'] = subj
            msg.attach(MIMEText(txt, 'plain'))
            msg.attach(MIMEText(html, 'html'))
            self._send_message_with_retry(msg)
            self.logger.info(f"Sent password reset email to {recipient_email}")
            return True
        except Exception as e:
            self.logger.error(f"Failed to send password reset email: {e}", exc_info=True)
            return False



class EmailedRequestTracker:
    def __init__(self, csv_file):
        self.csv_file = csv_file
        self._cache = self._load_cache()


    def _load_cache(self):
        import os
        import csv
        
        seen = set()
        if os.path.exists(self.csv_file):
            try:
                with locked_file_path(self.csv_file):
                    with open(self.csv_file, 'r', encoding='utf-8') as fh:
                        rdr = csv.DictReader(fh)
                        for r in rdr:
                            try:
                                seen.add(int(r.get('row_number')))  # row numbers from the sheet
                            except (ValueError, TypeError):  #blank or junk row
                                pass
            except Exception:
                pass
        return seen

    def was_emailed(self, row_number):
        return row_number in self._cache


    def mark_emailed(self, row_number):
        import os
        import csv
        from datetime import datetime

        with locked_file_path(self.csv_file):
            if row_number in self._cache:  # another thread mightve added it
                return



            cols = ['row_number', 'emailed_at']
            existed = os.path.exists(self.csv_file)


            with open(self.csv_file, 'a', newline='', encoding='utf-8') as fh:
                w = csv.DictWriter(fh, fieldnames=cols)
                if not existed or os.path.getsize(self.csv_file) == 0:
                    w.writeheader()
                w.writerow({
                    'row_number': row_number,
                    'emailed_at': datetime.now().isoformat(),
                })

            self._cache.add(row_number)


class ReturnReminderTracker:
    FIELDNAMES = ['instrument_uuid', 'due_date', 'sent_at']

    def __init__(self, csv_file):
        self.csv_file = csv_file
        self._cache = self._load_cache()

    def _load_cache(self):
        keys = set()
        if os.path.exists(self.csv_file):
            try:
                with locked_file_path(self.csv_file):
                    with open(self.csv_file, 'r', encoding='utf-8') as fh:
                        rdr = csv.DictReader(fh)
                        for r in rdr:
                            iu = (r.get('instrument_uuid') or '').strip()
                            dd = self._normalize_due_date(r.get('due_date'))
                            if iu and dd:
                                keys.add((iu, dd))
            except Exception:
                pass
        return keys

    @staticmethod
    def _normalize_due_date(due_date):
        if due_date is None:
            return ''
        if hasattr(due_date, 'isoformat'):  # date or datetime
            return due_date.isoformat()
        return str(due_date).strip()

    def was_sent(self, instrument_uuid, due_date):
        nd = self._normalize_due_date(due_date)
        return (instrument_uuid, nd) in self._cache

    def mark_sent(self, instrument_uuid, due_date):
        nd = self._normalize_due_date(due_date)
        if not instrument_uuid or not nd:
            return

        with locked_file_path(self.csv_file):
            key = (instrument_uuid, nd)  # one reminder per uuid + due date
            if key in self._cache:
                return

            existed = os.path.exists(self.csv_file)
            os.makedirs(os.path.dirname(self.csv_file), exist_ok=True)

            with open(self.csv_file, 'a', newline='', encoding='utf-8') as fh:
                w = csv.DictWriter(fh, fieldnames=self.FIELDNAMES)
                if not existed or os.path.getsize(self.csv_file) == 0:
                    w.writeheader()
                now_s = datetime.now().isoformat()
                w.writerow({
                    'instrument_uuid': instrument_uuid,
                    'due_date': nd,
                    'sent_at': now_s,
                })

            self._cache.add(key)

    def clear_for_instrument(self, instrument_uuid):
        instrument_uuid = (instrument_uuid or '').strip()
        if not instrument_uuid:
            return

        with locked_file_path(self.csv_file):
            self._cache = {it for it in self._cache if it[0] != instrument_uuid}  # drop everything for this uuid


            if not os.path.exists(self.csv_file):
                return

            keep = []
            try:
                with open(self.csv_file, 'r', encoding='utf-8') as fh:
                    rdr = csv.DictReader(fh)
                    for r in rdr:
                        if (r.get('instrument_uuid') or '').strip() != instrument_uuid:
                            keep.append(r)
            except FileNotFoundError:
                return

            atomic_write_csv(self.csv_file, self.FIELDNAMES, keep)  # rewrite instead of append

    def rename_uuid(self, old_uuid, new_uuid):
        old_uuid = (old_uuid or '').strip()
        new_uuid = (new_uuid or '').strip()
        if not old_uuid or not new_uuid or old_uuid == new_uuid:
            return 0
        n = 0
        with locked_file_path(self.csv_file):
            self._cache = {
                (new_uuid if k == old_uuid else k, due) for (k, due) in self._cache  # rename in the cache too
            }
            if not os.path.exists(self.csv_file):
                return 0
            out = []
            with open(self.csv_file, 'r', encoding='utf-8') as fh:
                rdr = csv.DictReader(fh)
                for r in rdr:
                    if (r.get('instrument_uuid') or '').strip() == old_uuid:
                        r['instrument_uuid'] = new_uuid
                        n += 1
                    out.append(r)
            if n:  #dont rewrite the file if nothing changed
                atomic_write_csv(self.csv_file, self.FIELDNAMES, out)
        return n



class DailyAdminSummaryQueue:
    FIELDNAMES = [
        'summary_date', 'row_number', 'student_name', 'student_id', 'grad_year',
        'checkout_term', 'instrument_brand', 'instrument_type', 'uuid', 'timestamp'
    ]


    def __init__(self, csv_file, sent_log_file):
        self.csv_file = csv_file
        self.sent_log_file = sent_log_file

        self._queue = self._load_queue()
        self._sent = self._load_sent_dates()  # dates that already went out

    def _load_queue(self):
        q = []
        if os.path.exists(self.csv_file):
            try:
                with locked_file_path(self.csv_file):
                    with open(self.csv_file, 'r', encoding='utf-8') as fh:
                        rdr = csv.DictReader(fh)
                        for r in rdr:
                            q.append(r)
            except Exception:
                pass
        return q


    def _load_sent_dates(self):
        done = set()
        if os.path.exists(self.sent_log_file):
            try:
                with locked_file_path(self.sent_log_file):
                    with open(self.sent_log_file, 'r', encoding='utf-8') as fh:
                        for ln in fh:
                            val = ln.strip()
                            if val:
                                done.add(val)
            except Exception:
                pass
        return done

    def add_request(self, row_number, req, summary_date):
        ds = summary_date.isoformat() if hasattr(summary_date, 'isoformat') else str(summary_date)
        with locked_file_path(self.csv_file):
            for it in self._queue:
                if it.get('row_number') == str(row_number) and it.get('summary_date') == ds:  # already queued
                    return

            rec = {
                'summary_date': ds,
                'row_number': str(row_number),  #str so it matches whats read back from the csv
                'student_name': req.get('student_name', ''),
                'student_id': req.get('student_id', ''),
                'grad_year': req.get('grad_year', ''),
                'checkout_term': req.get('checkout_term', ''),
                'instrument_brand': req.get('instrument_brand', ''),
                'instrument_type': req.get('instrument_type', ''),
                'uuid': req.get('uuid', ''),
                'timestamp': req.get('timestamp', ''),
            }

            existed = os.path.exists(self.csv_file)
            os.makedirs(os.path.dirname(self.csv_file), exist_ok=True)
            with open(self.csv_file, 'a', newline='', encoding='utf-8') as fh:
                w = csv.DictWriter(fh, fieldnames=self.FIELDNAMES)
                if not existed or os.path.getsize(self.csv_file) == 0:
                    w.writeheader()
                w.writerow(rec)

            self._queue.append(rec)

    def get_for_date(self, date_value):
        ds = date_value.isoformat() if hasattr(date_value, 'isoformat') else str(date_value)
        return [r for r in self._queue if r.get('summary_date') == ds]

    def clear_date(self, date_value):
        ds = date_value.isoformat() if hasattr(date_value, 'isoformat') else str(date_value)
        with locked_file_path(self.csv_file):
            self._queue = [r for r in self._queue if r.get('summary_date') != ds]
            atomic_write_csv(self.csv_file, self.FIELDNAMES, self._queue)

    def was_sent(self, date_value):
        ds = date_value.isoformat() if hasattr(date_value, 'isoformat') else str(date_value)
        return ds in self._sent

    def mark_sent(self, date_value):
        ds = date_value.isoformat() if hasattr(date_value, 'isoformat') else str(date_value)
        with locked_file_path(self.sent_log_file):
            if ds in self._sent:
                return

            self._sent.add(ds)
            out = [f"{v}\n" for v in sorted(self._sent)]  # one date per line
            atomic_write_lines(self.sent_log_file, out)
