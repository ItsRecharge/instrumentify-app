import os
from flask import Blueprint, request, redirect, url_for, session, flash, render_template, current_app
from datetime import timedelta

from app.utils.security import is_valid_email, is_valid_password, rate_limit, validate_name

auth_bp = Blueprint('auth', __name__)



@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    from flask import current_app
    
    if not current_app.config.get('SIGN_IN_ATTEMPTS_ENABLED', True):
        flash('Sign-in has been disabled. Contact your administrator.', 'error')
        return render_template('login.html', config=current_app.config, sign_in_disabled=True)

    if request.method == 'POST' and current_app.config.get('SECURITY_RATE_LIMITING_ENABLED', False):
        tries = int(current_app.config.get('SECURITY_RATE_LIMIT_ATTEMPTS', 5))
        window = int(current_app.config.get('SECURITY_RATE_LIMIT_WINDOW', 300))


        @rate_limit(max_attempts=tries, window_seconds=window, enabled=True)
        def rate_limited_login():  # built per request so config changes apply right away
            return _handle_login()


        return rate_limited_login()

    return _handle_login()


def _handle_login():
    from flask import current_app
    from app.models.user import UserModel
    
    if 'user' in session:
        init_marker = os.path.join(current_app.base_dir, 'data', '.initialized')
        if not os.path.exists(init_marker):
            return redirect(url_for('setup.index'))
        flash('You are already signed in.', 'info')
        return redirect(url_for('admin.dashboard'))

    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')

        if not email and not password:
            flash('Login failed: Both email and password are required. Please enter your credentials.', 'error')
            return render_template('login.html', config=current_app.config)
        elif not email:
            flash('Login failed: Email address is required.', 'error')
            return render_template('login.html', config=current_app.config)
        elif not password:
            flash('Login failed: Password is required.', 'error')
            return render_template('login.html', config=current_app.config)

        remember = 'remember_me' in request.form  # checkbox, only in the form when its ticked

        um = current_app.user_model
        user = um.authenticate(email, password)

        if user:
            session['user'] = user
            session['user_email'] = email

            days = 30 if remember else 0  # days = 30
            life = timedelta(days=days) if remember else timedelta(hours=12)  #12h if they didnt tick remember me
            session.permanent = True
            current_app.permanent_session_lifetime = life  # this is app wide not per user, chekc later

            flash(f'Welcome back, {user}!', 'success')
            init_marker = os.path.join(current_app.base_dir, 'data', '.initialized')
            if not os.path.exists(init_marker):
                return redirect(url_for('setup.index'))
            return redirect(url_for('admin.dashboard'))
        else:
            flash(f'Login failed: Invalid email or password for "{email}". '
                  f'Please check your credentials and try again. '
                  f'Contact an administrator if you forgot your password.', 'error')

    return render_template('login.html', config=current_app.config)



@auth_bp.route('/signup', methods=['GET', 'POST'])
def signup():
    from flask import current_app
    
    if not current_app.config.get('SIGN_IN_ATTEMPTS_ENABLED', True):
        flash('Sign-up has been disabled. Contact your administrator.', 'error')
        return render_template('signup.html', config=current_app.config, sign_in_disabled=True)

    if 'user' in session:
        return redirect(url_for('admin.dashboard'))

    if request.method == 'POST':
        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()
        email = request.form.get('email', '').strip().lower()  # normalize_email lowers it again later anyway
        password = request.form.get('password', '')
        code = request.form.get('signup_code', '').strip()

        if not all([first_name, last_name, email, password, code]):
            missing_lst = []
            if not first_name: missing_lst.append('First Name')
            if not last_name: missing_lst.append('Last Name')
            if not email: missing_lst.append('Email')
            if not password: missing_lst.append('Password')
            if not code: missing_lst.append('Signup Code')
            missing_txt = ', '.join(missing_lst)
            flash(f'Registration incomplete: Missing {missing_txt}. '
                  f'All fields are required to create an account.', 'error')
            return render_template('signup.html', config=current_app.config)

        if not validate_name(first_name):
            flash(f'First name "{first_name}" contains invalid characters or is too long. '
                  f'Names must be 1-100 characters and can contain letters, numbers, spaces, hyphens, apostrophes, and periods.', 'error')
            return render_template('signup.html', config=current_app.config)

        if not validate_name(last_name):
            flash(f'Last name "{last_name}" contains invalid characters or is too long. '
                  f'Names must be 1-100 characters and can contain letters, numbers, spaces, hyphens, apostrophes, and periods.', 'error')
            return render_template('signup.html', config=current_app.config)



        if not is_valid_email(email):
            flash(f'Invalid email format: "{email}". '
                  f'Please enter a valid email address (e.g., user@example.com).', 'error')
            return render_template('signup.html', config=current_app.config)

        ok, msg = is_valid_password(password, current_app.config)
        if not ok:
            reqs = []
            if current_app.config.get('SECURITY_STRONG_PASSWORDS', True):  # keep in sync w is_valid_password
                mlen = current_app.config.get('SECURITY_PASSWORD_MIN_LENGTH', 8)
                reqs.append(f'at least {mlen} characters')
                if current_app.config.get('SECURITY_PASSWORD_REQUIRE_UPPERCASE', False):
                    reqs.append('one uppercase letter (A-Z)')
                if current_app.config.get('SECURITY_PASSWORD_REQUIRE_LOWERCASE', False):
                    reqs.append('one lowercase letter (a-z)')
                if current_app.config.get('SECURITY_PASSWORD_REQUIRE_NUMBER', False):
                    reqs.append('one number (0-9)')
            else:
                reqs.append('at least 6 characters')
            req_txt = ', '.join(reqs)
            flash(f'Password does not meet requirements: {msg}. '
                  f'Your password must contain: {req_txt}.', 'error')
            return render_template('signup.html', config=current_app.config)



        sm = current_app.signup_manager
        code_ok, code_msg = sm.validate(code)
        if not code_ok:
            flash(f'Invalid sign-up code: {code_msg}', 'error')
            return render_template('signup.html', config=current_app.config)

        um = current_app.user_model
        if um.exists(email):
            flash(f'Account already exists: An account with email "{email}" is already registered. '
                  f'Please use the login page if this is your account, or use a different email address.', 'error')
        else:
            um.register(first_name, last_name, email, password)
            sm.mark_used(code)  #burn the code
            flash('Registration successful! Please log in.', 'success')
            return redirect(url_for('auth.login'))

    return render_template('signup.html', config=current_app.config)



@auth_bp.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    from flask import current_app

    exp_min = int(current_app.config.get('PASSWORD_RESET_EXPIRATION_MINUTES', 60))

    if request.method == 'POST' and current_app.config.get('SECURITY_RATE_LIMITING_ENABLED', False):
        tries = int(current_app.config.get('SECURITY_RATE_LIMIT_ATTEMPTS', 5))
        window = int(current_app.config.get('SECURITY_RATE_LIMIT_WINDOW', 300))

        @rate_limit(max_attempts=tries, window_seconds=window, enabled=True)
        def rate_limited():
            return _handle_forgot_password(exp_min)
        return rate_limited()

    return _handle_forgot_password(exp_min)


def _handle_forgot_password(expiration_minutes):
    from flask import current_app, url_for
    from app.utils.security import normalize_email

    if request.method == 'POST':
        raw = request.form.get('email', '').strip()
        norm = current_app.config.get('SECURITY_NORMALIZE_EMAILS', True)
        email = normalize_email(raw, norm)

        if email and is_valid_email(email):
            um = current_app.user_model
            if um.exists(email):  # same page either way so u cant probe for emails
                tm = current_app.password_reset_manager
                token = tm.issue(email)
                url = url_for('auth.reset_password', token=token, _external=True)
                try:
                    current_app.email_service.send_password_reset_email(
                        email, url, expiration_minutes
                    )
                except Exception:
                    current_app.logger.exception("Password reset email send failed")
                try:
                    current_app.audit_logger.log('password_reset_requested', {'email': email})
                except Exception:
                    pass

        return render_template(
            'forgot_password.html',
            config=current_app.config,
            submitted=True,
            expiration_minutes=expiration_minutes,
        )

    return render_template(
        'forgot_password.html',
        config=current_app.config,
        submitted=False,
        expiration_minutes=expiration_minutes,
    )



@auth_bp.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    from flask import current_app

    tm = current_app.password_reset_manager


    tok_email = tm.lookup(token)
    if not tok_email:
        flash('This password reset link is invalid or has expired. Please request a new one.', 'error')
        return redirect(url_for('auth.forgot_password'))

    if request.method == 'POST':
        password = request.form.get('password', '')
        pw2 = request.form.get('password_confirm', '')



        if password != pw2:
            flash('Passwords do not match. Please re-enter both fields.', 'error')
            return render_template('reset_password.html', config=current_app.config, token=token)

        ok, msg = is_valid_password(password, current_app.config)
        if not ok:
            flash(f'Password does not meet requirements: {msg}.', 'error')
            return render_template('reset_password.html', config=current_app.config, token=token)

        used_email = tm.consume(token)  # check again on consume in case it got used in another tab
        if not used_email:
            flash('This password reset link is invalid or has expired. Please request a new one.', 'error')
            return redirect(url_for('auth.forgot_password'))

        um = current_app.user_model
        if not um.update_password(used_email, password):
            current_app.logger.warning(
                f"Reset token consumed for {used_email} but no user row matched"
            )
            flash('Unable to update your password. Please contact an administrator.', 'error')
            return redirect(url_for('auth.login'))

        session.pop('user', None)
        session.pop('user_email', None)

        try:
            current_app.audit_logger.log('password_reset_completed', {'email': used_email})
        except Exception:
            pass


        flash('Your password has been updated. Please sign in with your new password.', 'success')
        return redirect(url_for('auth.login'))

    return render_template('reset_password.html', config=current_app.config, token=token)



@auth_bp.route('/logout')
def logout():
    session.pop('user', None)
    session.pop('user_email', None)
    flash('You have been logged out.', 'info')
    return redirect(url_for('auth.login'))


@auth_bp.route('/generate_signup_code', methods=['POST'])
def generate_signup_code():
    from flask import current_app
    from datetime import datetime
    
    if 'user' not in session:
        return redirect(url_for('auth.login'))



    sm = current_app.signup_manager
    code, exp = sm.create()
    exp_dt = datetime.fromisoformat(exp)
    mins_left = (exp_dt - datetime.now()).total_seconds() / 60  # int() below rounds down

    flash(f'New sign-up code generated: {code} (expires in {int(mins_left)} minutes)', 'success')
    return redirect(url_for('admin.user_menu'))
