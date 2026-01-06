"""Authentication routes - login, signup, logout."""

from flask import Blueprint, request, redirect, url_for, session, flash, render_template, make_response
from datetime import timedelta

from app.utils.security import is_valid_email, is_valid_password, rate_limit, validate_name

auth_bp = Blueprint('auth', __name__)


@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    """User login page."""
    from flask import current_app
    
    # Check if sign-in is enabled
    if not current_app.config.get('SIGN_IN_ATTEMPTS_ENABLED', True):
        flash('Sign-in has been disabled. Contact your administrator.', 'error')
        return render_template('login.html', config=current_app.config, sign_in_disabled=True)
    
    # Apply rate limiting with admin-configurable values
    if current_app.config.get('SECURITY_RATE_LIMITING_ENABLED', False):
        attempts = int(current_app.config.get('SECURITY_RATE_LIMIT_ATTEMPTS', 5))
        window_seconds = int(current_app.config.get('SECURITY_RATE_LIMIT_WINDOW', 300))

        @rate_limit(max_attempts=attempts, window_seconds=window_seconds, enabled=True)
        def rate_limited_login():
            return _handle_login()

        return rate_limited_login()

    return _handle_login()


def _handle_login():
    """Internal login handler."""
    from flask import current_app
    from app.models.user import UserModel
    
    if 'user' in session:
        flash('You are already signed in.', 'info')
        return redirect(url_for('admin.dashboard'))
    
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        
        if not email or not password:
            flash('Email and password are required.', 'error')
            return render_template('login.html', config=current_app.config)
        
        remember_me = 'remember_me' in request.form
        
        # Authenticate
        user_model = current_app.user_model
        user = user_model.authenticate(email, password)
        
        if user:
            session['user'] = user
            session['user_email'] = email

            # Keep users signed in for current session; extend to 30 days if requested
            remember_days = 30 if remember_me else 0
            lifetime = timedelta(days=remember_days) if remember_me else timedelta(hours=12)
            session.permanent = True
            current_app.permanent_session_lifetime = lifetime

            flash(f'Welcome back, {user}!', 'success')
            response = make_response(redirect(url_for('admin.dashboard')))

            # Persist a friendly user cookie for session restore; align with secure settings
            is_secure = current_app.config.get('SECURITY_SESSION_COOKIE_SECURE', False)
            response.set_cookie(
                'user',
                user,
                max_age=int(lifetime.total_seconds()),
                secure=is_secure,
                httponly=True,
                samesite='Lax'
            )

            return response
        else:
            flash('Invalid credentials. Please try again.', 'error')
    
    return render_template('login.html', config=current_app.config)


@auth_bp.route('/signup', methods=['GET', 'POST'])
def signup():
    """User signup page."""
    from flask import current_app
    
    # Check if sign-in is enabled
    if not current_app.config.get('SIGN_IN_ATTEMPTS_ENABLED', True):
        flash('Sign-up has been disabled. Contact your administrator.', 'error')
        return render_template('signup.html', config=current_app.config, sign_in_disabled=True)
    
    if 'user' in session:
        return redirect(url_for('admin.dashboard'))
    
    if request.method == 'POST':
        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        signup_code = request.form.get('signup_code', '').strip()
        
        # Validate required fields
        if not all([first_name, last_name, email, password]):
            flash('All fields are required!', 'error')
            return render_template('signup.html', config=current_app.config)
        
        # Validate names
        if not validate_name(first_name) or not validate_name(last_name):
            flash('Names contain invalid characters!', 'error')
            return render_template('signup.html', config=current_app.config)
        
        # Validate email
        if not is_valid_email(email):
            flash('Invalid email format!', 'error')
            return render_template('signup.html', config=current_app.config)
        
        # Validate password
        valid, message = is_valid_password(password, current_app.config)
        if not valid:
            flash(f'Password requirement: {message}', 'error')
            return render_template('signup.html', config=current_app.config)
        
        # Validate signup code
        signup_manager = current_app.signup_manager
        is_valid_code, code_message = signup_manager.validate(signup_code)
        if not is_valid_code:
            flash(f'Invalid sign-up code: {code_message}', 'error')
            return render_template('signup.html', config=current_app.config)
        
        # Check if user exists
        user_model = current_app.user_model
        if user_model.exists(email):
            flash('User already exists with this email!', 'error')
        else:
            # Register user
            user_model.register(first_name, last_name, email, password)
            # Mark code as used
            signup_manager.mark_used(signup_code)
            flash('Registration successful! Please log in.', 'success')
            return redirect(url_for('auth.login'))
    
    return render_template('signup.html', config=current_app.config)


@auth_bp.route('/logout')
def logout():
    """User logout."""
    session.pop('user', None)
    session.pop('user_email', None)
    response = make_response(redirect(url_for('auth.login')))
    response.set_cookie('user', '', expires=0)
    flash('You have been logged out.', 'info')
    return response


@auth_bp.route('/generate_signup_code', methods=['POST'])
def generate_signup_code():
    """Generate a new sign-up code (admin only)."""
    from flask import current_app
    from datetime import datetime
    
    if 'user' not in session:
        return redirect(url_for('auth.login'))
    
    signup_manager = current_app.signup_manager
    code, expires_at = signup_manager.create()
    expires_at_obj = datetime.fromisoformat(expires_at)
    expires_in_min = (expires_at_obj - datetime.now()).total_seconds() / 60
    
    flash(f'✓ New sign-up code generated: {code} (expires in {int(expires_in_min)} minutes)', 'success')
    return redirect(url_for('admin.user_menu'))
