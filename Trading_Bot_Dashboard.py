"""
Robinhood Trading Bot with Web Dashboard
=========================================
A combined trading bot with a real-time web dashboard.
The dashboard opens automatically in your browser when you run this file.

Features:
    - Real-time portfolio monitoring
    - Options positions display
    - Start/Stop bot from web interface
    - Configurable settings
    - Trade logging
    - Automatic .env setup if missing credentials

================================================================================
EXTERNAL FILES AND DEPENDENCIES
================================================================================

REQUIRED EXTERNAL FILES:
------------------------
1. .env (auto-generated via setup page if missing)
   - Location: Same directory as this script
   - Purpose: Stores Robinhood login credentials securely
   - Required contents:
       ROBINHOOD_USERNAME=your_username
       ROBINHOOD_PASSWORD=your_password

2. bot_settings.json (auto-generated)
   - Location: Same directory as this script
   - Purpose: Stores user-configured settings (stocks, trading parameters)
   - Created automatically when you save settings from the web interface
   - Can be manually edited if needed

BUILT-IN CONFIGURATION (no external file needed):
-------------------------------------------------
3. Config class (built into this file)
   - Located in the DEFAULT CONFIGURATION section below
   - Contains default stocks, trading parameters, market hours, etc.
   - Edit the Config class directly to change defaults
   - Or use the web Settings page to override without editing code
   
   Default stocks: QQQ, SPY, VOO, V, HOOD
   Default trading buffer: 2% (0.02)
   Default SMA window: 12 periods
   Default max cash per stock: 25%
   Default check interval: 30 seconds

REQUIRED PYTHON PACKAGES (install via pip):
-------------------------------------------
- flask          : Web framework for the dashboard
- robin-stocks   : Robinhood API wrapper
- python-dotenv  : Loads credentials from .env file
- pandas         : Data manipulation (used by robin-stocks)

Install all with:
    pip install flask robin-stocks python-dotenv pandas

================================================================================
"""

# ============================================================================
# IMPORTS
# ============================================================================

import os                      # For accessing environment variables and file paths
import threading               # For running bot and browser opener in background threads
import datetime as dt          # For timestamps and market hours checking
import json                    # For saving/loading settings to JSON file
import time                    # For sleep delays between checks
import webbrowser              # For auto-opening dashboard in browser
import pickle                  # For serializing Robinhood session tokens
import base64                  # For encoding tokens as strings

from flask import Flask, render_template, render_template_string, jsonify, request, redirect, session, Response  # Web framework
import robin_stocks.robinhood as rh   # Robinhood API wrapper
from dotenv import load_dotenv        # Loads .env file into environment variables
import hmac                           # For constant-time password comparison
from werkzeug.security import generate_password_hash, check_password_hash  # Salted password hashing
import secrets                        # For generating secure tokens
from werkzeug.middleware.proxy_fix import ProxyFix  # Correct client IP/scheme behind a cloud proxy

# Core trading logic lives in the tradingbot/ package (testable without Flask)
from tradingbot.market_clock import MarketClock
from tradingbot.strategy import TradingStrategy
from tradingbot.engine import decide
from tradingbot.risk import PDTGuard, DailyLossGuard
from tradingbot.secret_store import SecretStore, SECRET_KEYS
from tradingbot.web_security import LoginRateLimiter, same_origin
from tradingbot.storage import Store
from tradingbot.paper import PaperPortfolio, InsufficientFunds
from tradingbot.performance import summarize

# Load environment variables from .env file
# This reads ROBINHOOD_USERNAME and ROBINHOOD_PASSWORD from .env
load_dotenv(interpolate=False)  # values are read literally (passwords may contain $)

# Initialize Flask web application
# Flask handles all the web routes and serves the dashboard
# root_path pins templates/ and static/ to this file's folder, however the app is launched
app = Flask(__name__, root_path=os.path.dirname(os.path.abspath(__file__)))

# Cloud mode is on whenever the host sets PORT (Render, Railway, ...)
IS_CLOUD = os.getenv('PORT') is not None

# Behind a cloud proxy, trust one hop of X-Forwarded-For/Proto for client IP and https
if IS_CLOUD:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

# Session configuration (the secret key is set below, once the secret store exists)
app.config['SESSION_COOKIE_SECURE'] = IS_CLOUD  # Cloud hosts serve https
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['PERMANENT_SESSION_LIFETIME'] = 86400  # 24 hours

# Path to the .env file (same directory as this script)
ENV_FILE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')

# Path to Robinhood's pickle token file
RH_TOKEN_PATH = os.path.join(os.path.expanduser("~"), ".tokens", "robinhood.pickle")

# Settings file for persistence. Override with the SETTINGS_FILE env var to keep it
# on a persistent disk in the cloud (e.g. /var/data/bot_settings.json on Render).
SETTINGS_FILE = os.getenv('SETTINGS_FILE', 'bot_settings.json')
_settings_dir = os.path.dirname(SETTINGS_FILE)
if _settings_dir:
    os.makedirs(_settings_dir, exist_ok=True)

# Sensitive values (Robinhood token, password hash, session key) live in a separate,
# owner-only file next to the settings file - never in bot_settings.json
SECRETS = SecretStore.next_to(SETTINGS_FILE)
_moved_secrets = SECRETS.migrate_from_settings(SETTINGS_FILE)
if _moved_secrets:
    print(f"🔒 Moved {len(_moved_secrets)} sensitive value(s) out of {SETTINGS_FILE} into the secret store")


def _load_secret_key():
    """FLASK_SECRET_KEY env var, else a key generated once and kept in the secret store."""
    key = os.getenv('FLASK_SECRET_KEY') or SECRETS.get('flask_secret_key')
    if not key:
        key = secrets.token_hex(32)
        SECRETS.set('flask_secret_key', key)
    return key


# Stable across restarts, so logins survive redeploys
app.secret_key = _load_secret_key()

# Trade journal, equity history, recent prices and the paper portfolio (SQLite, next to settings)
STORE = Store.next_to(SETTINGS_FILE)
PAPER = PaperPortfolio(STORE)
paper_lock = threading.Lock()

# Live order calls are commented out in run_trading_bot, so every trade is simulated
TRADING_MODE = 'PAPER'

# Failed-login limiter for the dashboard password
login_limiter = LoginRateLimiter(max_failures=5, window_seconds=15 * 60)

# Track if we're already logged into Robinhood this session
_rh_logged_in = False
_rh_login_lock = threading.Lock()


# ============================================================================
# ROBINHOOD SESSION PERSISTENCE - Prevents 2FA on every restart
# ============================================================================

def _load_settings_simple():
    """Simple settings loader that doesn't depend on Config class."""
    try:
        with open(SETTINGS_FILE, 'r') as f:
            return json.load(f)
    except:
        return {}


def _save_settings_simple(settings):
    """Simple settings saver."""
    with open(SETTINGS_FILE, 'w') as f:
        json.dump(settings, f, indent=2)


def save_rh_token_to_settings():
    """
    Save Robinhood session token to settings file for persistence.
    This allows the session to survive cloud restarts and redeploys.
    """
    try:
        if os.path.exists(RH_TOKEN_PATH):
            with open(RH_TOKEN_PATH, 'rb') as f:
                token_data = f.read()
            
            # Encode as base64 string for JSON storage
            token_b64 = base64.b64encode(token_data).decode('utf-8')
            
            # Save to the secret store (not bot_settings.json)
            SECRETS.set('rh_token', token_b64)
            SECRETS.set('rh_token_saved_at', dt.datetime.now().isoformat())
            
            print("✅ Robinhood session token saved")
            return True
    except Exception as e:
        print(f"⚠️ Failed to save RH token: {e}")
    return False


def restore_rh_token_from_settings():
    """
    Restore Robinhood session token from environment variable or settings file.
    Priority: ROBINHOOD_TOKEN env var > settings file
    """
    try:
        # First, check for token in environment variable (preferred for cloud)
        token_b64 = os.getenv('ROBINHOOD_TOKEN')
        source = 'environment variable'
        
        # Fall back to the secret store
        if not token_b64:
            token_b64 = SECRETS.get('rh_token')
            source = 'secret store'
        
        if token_b64:
            # Decode from base64
            token_data = base64.b64decode(token_b64)
            
            # Ensure directory exists
            token_dir = os.path.dirname(RH_TOKEN_PATH)
            os.makedirs(token_dir, exist_ok=True)
            
            # Write token file
            with open(RH_TOKEN_PATH, 'wb') as f:
                f.write(token_data)
            
            print(f"✅ Robinhood session token restored from {source}")
            return True
        else:
            print("ℹ️ No saved Robinhood token found")
            
    except Exception as e:
        print(f"⚠️ Failed to restore RH token: {e}")
    return False


def is_rh_logged_in():
    """Check if we're currently logged into Robinhood."""
    global _rh_logged_in
    
    if _rh_logged_in:
        return True
    
    # Try a simple API call to check if session is valid
    try:
        profile = rh.profiles.load_account_profile()
        if profile and profile.get('url'):
            _rh_logged_in = True
            return True
    except:
        pass
    
    return False


def _mfa_input_handler(prompt):
    """
    Custom input handler for 2FA that reads from environment variable.
    This replaces the built-in input() during login to work in cloud environments.
    """
    print(f"📱 MFA Prompt: {prompt}")
    
    # Check if there's a code-based MFA code provided
    mfa_code = os.getenv('ROBINHOOD_MFA_CODE', '').strip()
    
    if mfa_code:
        print(f"   Using MFA code from ROBINHOOD_MFA_CODE environment variable")
        return mfa_code
    
    print("=" * 60)
    print("🔐 ROBINHOOD 2FA REQUIRED")
    print("=" * 60)
    print()
    print("Please go to your dashboard and click 'Connect Robinhood'")
    print("to authenticate with your phone.")
    print("=" * 60)
    
    # Raise error to stop the hanging input()
    raise Exception("2FA required - use /auth-robinhood page to authenticate")


def try_restore_session():
    """
    Try to restore a session from saved token WITHOUT triggering 2FA.
    Returns True if session is valid, False otherwise.
    """
    global _rh_logged_in
    
    # Already logged in?
    if _rh_logged_in:
        return True
    
    # Try to restore token
    restore_rh_token_from_settings()
    
    # Check if the restored token works
    try:
        profile = rh.profiles.load_account_profile()
        if profile and profile.get('url'):
            print("✅ Restored session is valid")
            _rh_logged_in = True
            return True
    except Exception as e:
        print(f"ℹ️ No valid session: {e}")
    
    return False


def login_robinhood_fresh():
    """
    Login to Robinhood with fresh credentials. 
    This WILL trigger 2FA - only call when user explicitly wants to authenticate.
    Includes retry mechanism to give user time to approve on phone.
    """
    global _rh_logged_in
    
    username = os.getenv('ROBINHOOD_USERNAME')
    password = os.getenv('ROBINHOOD_PASSWORD')
    
    if not username or not password:
        raise ValueError("Missing ROBINHOOD_USERNAME or ROBINHOOD_PASSWORD environment variables")
    
    print("🔐 Logging into Robinhood...")
    print("   📱 Check your phone and tap 'Yes' when prompted!")
    
    # Try multiple times to give user time to approve
    max_attempts = 3
    
    for attempt in range(1, max_attempts + 1):
        try:
            print(f"   Attempt {attempt}/{max_attempts}...")
            
            # Attempt login - this will trigger phone approval
            login_result = rh.authentication.login(
                username,
                password,
                store_session=True,
                expiresIn=86400*30  # 30 day token
            )
            
            if login_result:
                _rh_logged_in = True
                
                # Save the token
                time.sleep(0.5)
                save_rh_token_to_settings()
                print("✅ Login successful! Token saved.")
                return True
            else:
                print(f"   Attempt {attempt} returned None, retrying...")
                
        except Exception as e:
            error_str = str(e).lower()
            print(f"   Attempt {attempt} error: {e}")
            
            # If it's a challenge/2FA related error, wait and retry
            if attempt < max_attempts:
                if 'challenge' in error_str or 'mfa' in error_str or 'verification' in error_str:
                    print(f"   Waiting 10 seconds for phone approval... (attempt {attempt + 1} coming)")
                    time.sleep(10)
                    continue
                else:
                    # For other errors, wait briefly and retry
                    time.sleep(2)
                    continue
            else:
                raise
    
    raise Exception("Login failed after multiple attempts. Make sure you approved on your phone.")


def login_robinhood_with_persistence():
    """
    Login to Robinhood - tries saved token first, then fresh login.
    NOTE: Fresh login will trigger 2FA!
    """
    global _rh_logged_in
    
    with _rh_login_lock:
        # Check if already logged in
        if is_rh_logged_in():
            return True
        
        username = os.getenv('ROBINHOOD_USERNAME')
        password = os.getenv('ROBINHOOD_PASSWORD')
        
        if not username or not password:
            raise ValueError("Missing ROBINHOOD_USERNAME or ROBINHOOD_PASSWORD environment variables")
        
        # Try to restore existing token first
        restore_rh_token_from_settings()
        
        # Check if restored token is valid
        try:
            profile = rh.profiles.load_account_profile()
            if profile and profile.get('url'):
                print("✅ Using restored Robinhood session")
                _rh_logged_in = True
                return True
        except Exception as e:
            print(f"⚠️ Restored token check failed: {e}")
        
        # Don't automatically try fresh login - it triggers 2FA
        # User should go to /auth-robinhood to authenticate
        raise Exception("No valid session - please authenticate via /auth-robinhood")


def ensure_logged_in():
    """
    Check if logged in, try to restore session, but DON'T trigger 2FA.
    Returns True if logged in, False otherwise.
    """
    # First check if already logged in
    if is_rh_logged_in():
        return True
    
    # Try to restore session from saved token
    return try_restore_session()


# ============================================================================
# AUTHENTICATION SYSTEM - Protects the dashboard for cloud deployment
# ============================================================================

def get_dashboard_password():
    """
    Get the dashboard access password from environment or settings.
    
    Returns:
        str or None: The hashed password, or None if not set
    """
    # Check environment variable first
    password = os.getenv('DASHBOARD_PASSWORD')
    if password:
        return password
    
    # Check the secret store
    return SECRETS.get('dashboard_password_hash')


def set_dashboard_password(password):
    """
    Set a new dashboard password.
    
    Args:
        password: Plain text password to hash and store
    """
    # Hash the password (salted, slow hash - safe against brute force)
    password_hash = generate_password_hash(password)
    
    # Save to the secret store
    SECRETS.set('dashboard_password_hash', password_hash)
    return password_hash


def verify_password(password):
    """
    Verify a password against the stored hash.
    
    Args:
        password: Plain text password to verify
        
    Returns:
        bool: True if password matches
    """
    stored_hash = get_dashboard_password()
    if not stored_hash:
        return False
    
    # Hashes created by set_dashboard_password() look like "scrypt:..." or "pbkdf2:..."
    if stored_hash.startswith(('scrypt:', 'pbkdf2:')):
        return check_password_hash(stored_hash, password)
    
    # Legacy unsalted SHA-256 hashes (older versions) are no longer accepted
    if len(stored_hash) == 64 and all(c in '0123456789abcdef' for c in stored_hash):
        print("⚠️ Dashboard password uses an outdated hash format and can't be verified.")
        print("   Set the DASHBOARD_PASSWORD env var, or remove 'dashboard_password_hash'")
        print("   from bot_settings.json and set a new password at /setup-password.")
        return False
    
    # Otherwise it's a plain text password from the DASHBOARD_PASSWORD env var
    return hmac.compare_digest(password.encode(), stored_hash.encode())


def is_authenticated():
    """Check if the current session is authenticated."""
    return session.get('authenticated', False)


def require_auth(f):
    """Decorator to require authentication for a route."""
    from functools import wraps
    @wraps(f)
    def decorated_function(*args, **kwargs):
        # Check if auth is enabled
        if not is_auth_enabled():
            # In the cloud, a dashboard without a password is open to the whole internet
            if IS_CLOUD:
                return cloud_locked_response()
            return f(*args, **kwargs)
        
        # Check if authenticated
        if not is_authenticated():
            if request.is_json or request.path.startswith('/api/'):
                return jsonify({'error': 'Authentication required', 'authenticated': False}), 401
            return redirect('/login')
        
        return f(*args, **kwargs)
    return decorated_function


CLOUD_LOCKED_HTML = '''<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Dashboard Locked</title>
<style>
body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #0f0f1a;
       color: #e0e0e0; display: flex; align-items: center; justify-content: center; min-height: 100vh; margin: 0; padding: 16px; }
.box { max-width: 480px; background: #1a1a2e; border: 1px solid #2d2d44; border-radius: 16px; padding: 32px; }
h1 { margin-top: 0; font-size: 1.4rem; }
code { background: #0f0f1a; padding: 2px 6px; border-radius: 4px; color: #00d4ff; }
ol { padding-left: 20px; line-height: 1.7; }
</style></head><body><div class="box">
<h1>🔒 Dashboard locked</h1>
<p>This bot is running in the cloud with no dashboard password, so it is locked to keep
strangers out of your brokerage account.</p>
<ol>
<li>Open your host's settings (Render: your service → <b>Environment</b>).</li>
<li>Add <code>DASHBOARD_PASSWORD</code> with a strong password.</li>
<li>Save and redeploy, then reload this page.</li>
</ol>
</div></body></html>'''


def cloud_locked_response():
    """Response for every protected route when a cloud deploy has no password."""
    if request.is_json or request.path.startswith('/api/'):
        return jsonify({'error': 'Set the DASHBOARD_PASSWORD environment variable to unlock this dashboard',
                        'locked': True}), 503
    return render_template_string(CLOUD_LOCKED_HTML), 503


def is_auth_enabled():
    """Check if authentication is enabled (password is set)."""
    # Check for DASHBOARD_PASSWORD in env or settings
    password = get_dashboard_password()
    return password is not None and password != ''


@app.before_request
def reject_cross_site_writes():
    """CSRF protection: state-changing requests must come from this site's own pages."""
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
        if not same_origin(request.headers.get('Origin'), request.headers.get('Referer'), request.host):
            return jsonify({'success': False, 'error': 'Cross-site request blocked'}), 403


# Login page HTML
LOGIN_HTML = '''
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Login - Trading Bot</title>
    <meta name="theme-color" content="#00d4ff">
    <link rel="manifest" href="/manifest.json">
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
            color: #e0e0e0;
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 20px;
        }
        .login-container {
            max-width: 400px;
            width: 100%;
        }
        .card {
            background: rgba(255, 255, 255, 0.05);
            border-radius: 16px;
            padding: 40px;
            backdrop-filter: blur(10px);
            border: 1px solid rgba(255, 255, 255, 0.1);
        }
        h1 {
            font-size: 1.8rem;
            text-align: center;
            margin-bottom: 10px;
            background: linear-gradient(90deg, #00d4ff, #00ff88);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }
        .subtitle {
            text-align: center;
            color: #888;
            margin-bottom: 30px;
            font-size: 0.9rem;
        }
        .form-group {
            margin-bottom: 20px;
        }
        label {
            display: block;
            margin-bottom: 8px;
            color: #888;
            font-size: 0.9rem;
        }
        input[type="password"] {
            width: 100%;
            padding: 14px 16px;
            border: 1px solid rgba(255, 255, 255, 0.2);
            border-radius: 8px;
            background: rgba(0, 0, 0, 0.3);
            color: #fff;
            font-size: 1rem;
        }
        input:focus {
            outline: none;
            border-color: #00d4ff;
        }
        .btn {
            width: 100%;
            padding: 14px;
            border: none;
            border-radius: 8px;
            font-size: 1rem;
            font-weight: 600;
            cursor: pointer;
            background: linear-gradient(90deg, #00d4ff, #00ff88);
            color: #000;
            transition: all 0.3s;
        }
        .btn:hover {
            transform: translateY(-2px);
            box-shadow: 0 5px 20px rgba(0, 212, 255, 0.3);
        }
        .error-msg {
            background: rgba(255, 82, 82, 0.1);
            border: 1px solid rgba(255, 82, 82, 0.3);
            color: #ff5252;
            padding: 12px;
            border-radius: 8px;
            margin-bottom: 20px;
            display: none;
            text-align: center;
        }
        .error-msg.show { display: block; }
    </style>
</head>
<body>
    <div class="login-container">
        <div class="card">
            <h1>🔐 Trading Bot</h1>
            <p class="subtitle">Enter your dashboard password</p>
            
            <div id="errorMsg" class="error-msg">Invalid password</div>
            
            <form onsubmit="login(event)">
                <div class="form-group">
                    <label>Password</label>
                    <input type="password" id="password" placeholder="Enter password" required autofocus>
                </div>
                <button type="submit" class="btn">🚀 Login</button>
            </form>
        </div>
    </div>
    
    <script>
        async function login(e) {
            e.preventDefault();
            const password = document.getElementById('password').value;
            const errorMsg = document.getElementById('errorMsg');
            
            try {
                const response = await fetch('/api/login', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ password })
                });
                
                const result = await response.json();
                
                if (result.success) {
                    window.location.href = '/';
                } else {
                    errorMsg.textContent = result.message || 'Invalid password';
                    errorMsg.classList.add('show');
                    document.getElementById('password').value = '';
                }
            } catch (err) {
                errorMsg.textContent = 'Connection error';
                errorMsg.classList.add('show');
            }
        }
    </script>
</body>
</html>
'''

# Password setup page HTML (shown when no password is set for cloud deployment)
PASSWORD_SETUP_HTML = '''
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Setup Password - Trading Bot</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
            color: #e0e0e0;
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 20px;
        }
        .container { max-width: 450px; width: 100%; }
        .card {
            background: rgba(255, 255, 255, 0.05);
            border-radius: 16px;
            padding: 40px;
            backdrop-filter: blur(10px);
            border: 1px solid rgba(255, 255, 255, 0.1);
        }
        h1 {
            font-size: 1.8rem;
            text-align: center;
            margin-bottom: 10px;
            background: linear-gradient(90deg, #00d4ff, #00ff88);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }
        .subtitle { text-align: center; color: #888; margin-bottom: 25px; }
        .warning {
            background: rgba(255, 152, 0, 0.1);
            border: 1px solid rgba(255, 152, 0, 0.3);
            border-radius: 8px;
            padding: 15px;
            margin-bottom: 25px;
            color: #ffb74d;
            font-size: 0.9rem;
        }
        .form-group { margin-bottom: 20px; }
        label { display: block; margin-bottom: 8px; color: #888; }
        input {
            width: 100%;
            padding: 14px;
            border: 1px solid rgba(255, 255, 255, 0.2);
            border-radius: 8px;
            background: rgba(0, 0, 0, 0.3);
            color: #fff;
            font-size: 1rem;
        }
        input:focus { outline: none; border-color: #00d4ff; }
        .btn {
            width: 100%;
            padding: 14px;
            border: none;
            border-radius: 8px;
            font-size: 1rem;
            font-weight: 600;
            cursor: pointer;
            background: linear-gradient(90deg, #00d4ff, #00ff88);
            color: #000;
        }
        .btn-skip {
            background: rgba(255,255,255,0.1);
            color: #888;
            margin-top: 10px;
        }
        .error-msg {
            background: rgba(255, 82, 82, 0.1);
            color: #ff5252;
            padding: 12px;
            border-radius: 8px;
            margin-bottom: 15px;
            display: none;
        }
    </style>
</head>
<body>
    <div class="container">
        <div class="card">
            <h1>🔐 Secure Your Dashboard</h1>
            <p class="subtitle">Set a password to protect your trading bot</p>
            
            <div class="warning">
                <strong>⚠️ Cloud Deployment Detected</strong><br>
                Your bot appears to be accessible from the internet. 
                Setting a password is strongly recommended to prevent unauthorized access.
            </div>
            
            <div id="errorMsg" class="error-msg"></div>
            
            <form onsubmit="setupPassword(event)">
                <div class="form-group">
                    <label>Create Password</label>
                    <input type="password" id="password" placeholder="Enter a strong password" required>
                </div>
                <div class="form-group">
                    <label>Confirm Password</label>
                    <input type="password" id="confirmPassword" placeholder="Confirm password" required>
                </div>
                <button type="submit" class="btn">🔒 Set Password & Continue</button>
                <button type="button" class="btn btn-skip" onclick="skipPassword()">
                    Skip (Local Network Only)
                </button>
            </form>
        </div>
    </div>
    
    <script>
        async function setupPassword(e) {
            e.preventDefault();
            const password = document.getElementById('password').value;
            const confirm = document.getElementById('confirmPassword').value;
            const errorMsg = document.getElementById('errorMsg');
            
            if (password.length < 6) {
                errorMsg.textContent = 'Password must be at least 6 characters';
                errorMsg.style.display = 'block';
                return;
            }
            
            if (password !== confirm) {
                errorMsg.textContent = 'Passwords do not match';
                errorMsg.style.display = 'block';
                return;
            }
            
            try {
                const response = await fetch('/api/setup-password', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ password })
                });
                
                const result = await response.json();
                if (result.success) {
                    window.location.href = '/';
                }
            } catch (err) {
                errorMsg.textContent = 'Error setting password';
                errorMsg.style.display = 'block';
            }
        }
        
        function skipPassword() {
            if (confirm('Are you sure? Without a password, anyone on your network can access the trading bot.')) {
                fetch('/api/skip-password', { method: 'POST' })
                    .then(r => r.json())
                    .then(data => {
                        if (data.success) {
                            window.location.href = '/';
                        } else {
                            alert(data.message || 'Password setup cannot be skipped');
                        }
                    });
            }
        }
    </script>
</body>
</html>
'''


# Authentication page HTML - for connecting to Robinhood via phone approval
AUTH_ROBINHOOD_HTML = '''
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Connect Robinhood - Trading Bot</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
            color: #e0e0e0;
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 20px;
        }
        .container { max-width: 500px; width: 100%; }
        .card {
            background: rgba(255, 255, 255, 0.05);
            border-radius: 16px;
            padding: 40px;
            backdrop-filter: blur(10px);
            border: 1px solid rgba(255, 255, 255, 0.1);
            text-align: center;
        }
        h1 {
            font-size: 1.8rem;
            margin-bottom: 10px;
            background: linear-gradient(90deg, #00d4ff, #00ff88);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }
        .subtitle { color: #888; margin-bottom: 30px; }
        .phone-icon { font-size: 4rem; margin-bottom: 20px; }
        .status {
            padding: 20px;
            border-radius: 12px;
            margin-bottom: 20px;
        }
        .status-waiting {
            background: rgba(255, 193, 7, 0.1);
            border: 1px solid rgba(255, 193, 7, 0.3);
            color: #ffc107;
        }
        .status-success {
            background: rgba(0, 200, 83, 0.1);
            border: 1px solid rgba(0, 200, 83, 0.3);
            color: #00c853;
        }
        .status-error {
            background: rgba(255, 82, 82, 0.1);
            border: 1px solid rgba(255, 82, 82, 0.3);
            color: #ff5252;
        }
        .btn {
            padding: 14px 30px;
            border: none;
            border-radius: 8px;
            font-size: 1rem;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.3s;
            margin: 5px;
        }
        .btn-primary {
            background: linear-gradient(90deg, #00d4ff, #00ff88);
            color: #000;
        }
        .btn-primary:hover { transform: translateY(-2px); box-shadow: 0 5px 20px rgba(0, 212, 255, 0.3); }
        .btn-primary:disabled { opacity: 0.5; cursor: not-allowed; transform: none; }
        .btn-secondary {
            background: rgba(255, 255, 255, 0.1);
            color: #fff;
            text-decoration: none;
            display: inline-block;
        }
        .spinner {
            display: inline-block;
            width: 20px;
            height: 20px;
            border: 2px solid rgba(0,0,0,0.3);
            border-radius: 50%;
            border-top-color: #000;
            animation: spin 1s linear infinite;
            margin-right: 10px;
            vertical-align: middle;
        }
        @keyframes spin { to { transform: rotate(360deg); } }
        .steps {
            text-align: left;
            background: rgba(0, 0, 0, 0.2);
            padding: 20px;
            border-radius: 8px;
            margin: 20px 0;
        }
        .steps li { margin: 10px 0; padding-left: 10px; }
        .hidden { display: none; }
    </style>
</head>
<body>
    <div class="container">
        <div class="card">
            <div class="phone-icon">📱</div>
            <h1>Connect Robinhood</h1>
            <p class="subtitle">Authenticate to start trading</p>
            
            <div id="statusBox" class="status hidden"></div>
            
            <div id="instructions">
                <div class="steps">
                    <p><strong>When you click Connect:</strong></p>
                    <ol>
                        <li>Robinhood will send a notification to your phone</li>
                        <li>Open Robinhood app and tap <strong>"Yes, that was me"</strong></li>
                        <li>Return here - you'll be redirected to the dashboard</li>
                    </ol>
                </div>
                
                <p style="color: #888; font-size: 0.9rem; margin-top: 15px;">
                    💡 Tip: Open your Robinhood app BEFORE clicking Connect
                </p>
            </div>
            
            <div id="buttons">
                <button id="connectBtn" class="btn btn-primary" onclick="startAuth()">
                    🔐 Connect to Robinhood
                </button>
                <br><br>
                <button id="smsBtn" class="btn btn-secondary" onclick="startAuthSMS()" style="font-size: 0.85rem;">
                    📱 Use SMS Code Instead
                </button>
                <br><br>
                <a href="/" class="btn btn-secondary">← Back to Dashboard</a>
            </div>
            
            <div id="smsForm" class="hidden" style="margin-top: 20px;">
                <p style="margin-bottom: 15px;">Enter the code sent to your phone:</p>
                <input type="text" id="smsCode" placeholder="6-digit code" maxlength="6" 
                       style="padding: 12px; font-size: 1.2rem; text-align: center; width: 150px; 
                              background: rgba(0,0,0,0.3); border: 1px solid rgba(255,255,255,0.2); 
                              border-radius: 8px; color: #fff;">
                <br><br>
                <button class="btn btn-primary" onclick="submitSMSCode()">Submit Code</button>
            </div>
        </div>
    </div>
    
    <script>
        async function startAuth() {
            const btn = document.getElementById('connectBtn');
            const statusBox = document.getElementById('statusBox');
            const instructions = document.getElementById('instructions');
            
            // Show waiting state
            btn.disabled = true;
            btn.innerHTML = '<span class="spinner"></span> Connecting...';
            
            statusBox.className = 'status status-waiting';
            statusBox.innerHTML = `
                📱 <strong>Check your phone NOW!</strong><br><br>
                <div style="font-size: 1.2em;">Open Robinhood app and tap <strong>"Yes, that was me"</strong></div>
                <br>
                <div style="opacity: 0.8;">Waiting up to 30 seconds for approval...</div>
                <div style="opacity: 0.6; margin-top: 10px;">If you don't see a notification, open the Robinhood app</div>
            `;
            statusBox.classList.remove('hidden');
            
            instructions.classList.add('hidden');
            
            try {
                const response = await fetch('/api/auth-robinhood', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' }
                });
                
                const data = await response.json();
                
                if (data.success) {
                    statusBox.className = 'status status-success';
                    statusBox.innerHTML = '✅ <strong>Connected!</strong><br>' + data.message + '<br><br>Redirecting to dashboard...';
                    
                    btn.innerHTML = '✅ Connected!';
                    
                    // Redirect to dashboard after 2 seconds
                    setTimeout(() => {
                        window.location.href = '/?skip_strategy=1';
                    }, 2000);
                } else {
                    throw new Error(data.error || 'Authentication failed');
                }
                
            } catch (error) {
                statusBox.className = 'status status-error';
                statusBox.innerHTML = `
                    ❌ <strong>Failed:</strong> ${error.message}<br><br>
                    <strong>Tips:</strong><br>
                    • Make sure you tapped "Yes" on your phone<br>
                    • Try opening the Robinhood app first, then click Try Again<br>
                    • Check if you have notifications enabled for Robinhood
                `;
                
                btn.disabled = false;
                btn.innerHTML = '🔄 Try Again';
                instructions.classList.remove('hidden');
            }
        }
        
        // Check if already authenticated
        async function checkStatus() {
            try {
                const response = await fetch('/api/auth-status');
                const data = await response.json();
                
                if (data.logged_in) {
                    document.getElementById('statusBox').className = 'status status-success';
                    document.getElementById('statusBox').innerHTML = '✅ Already connected to Robinhood!';
                    document.getElementById('statusBox').classList.remove('hidden');
                    document.getElementById('connectBtn').innerHTML = '✅ Already Connected';
                    document.getElementById('connectBtn').disabled = true;
                    document.getElementById('instructions').classList.add('hidden');
                }
            } catch (e) {
                console.error('Status check failed:', e);
            }
        }
        
        // Start SMS-based authentication
        async function startAuthSMS() {
            const btn = document.getElementById('smsBtn');
            const statusBox = document.getElementById('statusBox');
            const instructions = document.getElementById('instructions');
            const smsForm = document.getElementById('smsForm');
            
            btn.disabled = true;
            btn.innerHTML = 'Sending SMS...';
            
            statusBox.className = 'status status-waiting';
            statusBox.innerHTML = '📱 Requesting SMS code...';
            statusBox.classList.remove('hidden');
            
            try {
                const response = await fetch('/api/auth-robinhood-sms', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' }
                });
                
                const data = await response.json();
                
                if (data.needs_code) {
                    statusBox.innerHTML = '📱 <strong>SMS sent!</strong><br>Enter the code below:';
                    instructions.classList.add('hidden');
                    document.getElementById('buttons').classList.add('hidden');
                    smsForm.classList.remove('hidden');
                    document.getElementById('smsCode').focus();
                } else if (data.success) {
                    statusBox.className = 'status status-success';
                    statusBox.innerHTML = '✅ <strong>Connected!</strong><br>Redirecting...';
                    setTimeout(() => window.location.href = '/?skip_strategy=1', 2000);
                } else {
                    throw new Error(data.error || 'Failed to send SMS');
                }
            } catch (error) {
                statusBox.className = 'status status-error';
                statusBox.innerHTML = '❌ ' + error.message;
                btn.disabled = false;
                btn.innerHTML = '📱 Use SMS Code Instead';
            }
        }
        
        // Submit SMS code
        async function submitSMSCode() {
            const code = document.getElementById('smsCode').value.trim();
            const statusBox = document.getElementById('statusBox');
            
            if (code.length !== 6) {
                statusBox.className = 'status status-error';
                statusBox.innerHTML = '❌ Please enter a 6-digit code';
                return;
            }
            
            statusBox.className = 'status status-waiting';
            statusBox.innerHTML = '🔐 Verifying code...';
            
            try {
                const response = await fetch('/api/auth-robinhood-sms-verify', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ code: code })
                });
                
                const data = await response.json();
                
                if (data.success) {
                    statusBox.className = 'status status-success';
                    statusBox.innerHTML = '✅ <strong>Connected!</strong><br>Redirecting...';
                    setTimeout(() => window.location.href = '/?skip_strategy=1', 2000);
                } else {
                    throw new Error(data.error || 'Invalid code');
                }
            } catch (error) {
                statusBox.className = 'status status-error';
                statusBox.innerHTML = '❌ ' + error.message + '<br>Try again or request a new code.';
                document.getElementById('smsCode').value = '';
                document.getElementById('smsCode').focus();
            }
        }
        
        checkStatus();
    </script>
</body>
</html>
'''


# ============================================================================
# PWA (Progressive Web App) SUPPORT - Makes the app installable on mobile
# ============================================================================

# Web App Manifest - tells the browser how to install the app
PWA_MANIFEST = '''{
    "name": "Robinhood Trading Bot",
    "short_name": "TradingBot",
    "description": "Real-time portfolio monitoring and automated trading",
    "start_url": "/",
    "display": "standalone",
    "background_color": "#1a1a2e",
    "theme_color": "#00d4ff",
    "orientation": "any",
    "icons": [
        {
            "src": "/icon-192.png",
            "sizes": "192x192",
            "type": "image/png",
            "purpose": "any maskable"
        },
        {
            "src": "/icon-512.png",
            "sizes": "512x512",
            "type": "image/png",
            "purpose": "any maskable"
        }
    ]
}'''

# Service Worker for offline support and caching
SERVICE_WORKER_JS = '''
const CACHE_NAME = 'trading-bot-v1';
const urlsToCache = [
    '/',
    '/settings',
    '/select-strategy'
];

// Install event - cache essential files
self.addEventListener('install', event => {
    event.waitUntil(
        caches.open(CACHE_NAME)
            .then(cache => cache.addAll(urlsToCache))
    );
    self.skipWaiting();
});

// Activate event - clean up old caches
self.addEventListener('activate', event => {
    event.waitUntil(
        caches.keys().then(cacheNames => {
            return Promise.all(
                cacheNames.map(cacheName => {
                    if (cacheName !== CACHE_NAME) {
                        return caches.delete(cacheName);
                    }
                })
            );
        })
    );
    self.clients.claim();
});

// Fetch event - network first, then cache
self.addEventListener('fetch', event => {
    // Skip non-GET requests and API calls
    if (event.request.method !== 'GET' || event.request.url.includes('/api/')) {
        return;
    }
    
    event.respondWith(
        fetch(event.request)
            .then(response => {
                // Clone and cache successful responses
                if (response.status === 200) {
                    const responseClone = response.clone();
                    caches.open(CACHE_NAME).then(cache => {
                        cache.put(event.request, responseClone);
                    });
                }
                return response;
            })
            .catch(() => {
                // If network fails, try cache
                return caches.match(event.request);
            })
    );
});
'''

# Generate a simple SVG icon (robot emoji style)
def generate_icon_svg(size):
    """Generate a simple trading bot icon as SVG."""
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 100 100">
    <defs>
        <linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" style="stop-color:#1a1a2e"/>
            <stop offset="100%" style="stop-color:#16213e"/>
        </linearGradient>
        <linearGradient id="accent" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%" style="stop-color:#00d4ff"/>
            <stop offset="100%" style="stop-color:#00ff88"/>
        </linearGradient>
    </defs>
    <rect width="100" height="100" rx="20" fill="url(#bg)"/>
    <rect x="25" y="20" width="50" height="40" rx="8" fill="url(#accent)"/>
    <rect x="30" y="25" width="15" height="10" rx="2" fill="#1a1a2e"/>
    <rect x="55" y="25" width="15" height="10" rx="2" fill="#1a1a2e"/>
    <rect x="35" y="45" width="30" height="5" rx="2" fill="#1a1a2e"/>
    <rect x="20" y="65" width="60" height="20" rx="5" fill="url(#accent)"/>
    <rect x="30" y="70" width="10" height="10" rx="2" fill="#1a1a2e"/>
    <rect x="45" y="70" width="10" height="10" rx="2" fill="#1a1a2e"/>
    <rect x="60" y="70" width="10" height="10" rx="2" fill="#1a1a2e"/>
</svg>'''


# ============================================================================
# CREDENTIALS MANAGEMENT - Functions for checking and saving .env credentials
# ============================================================================

def check_credentials_exist():
    """
    Check if .env file exists and contains required credentials.
    
    Returns:
        bool: True if credentials are configured, False otherwise
    """
    # Cloud hosts provide credentials as environment variables, with no .env file
    if os.getenv('ROBINHOOD_USERNAME') and os.getenv('ROBINHOOD_PASSWORD'):
        return True
    
    if not os.path.exists(ENV_FILE_PATH):
        return False
    
    # Reload environment variables to get fresh values
    load_dotenv(ENV_FILE_PATH, override=True, interpolate=False)
    
    username = os.getenv('ROBINHOOD_USERNAME')
    password = os.getenv('ROBINHOOD_PASSWORD')
    
    return bool(username and password)


def _dotenv_quote(value):
    """
    Single-quote a value for .env. python-dotenv reads single-quoted values literally
    (no $VAR expansion); only backslash and single quote need escaping.
    """
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def save_credentials(username, password):
    """
    Save Robinhood credentials to .env file.
    
    Args:
        username: Robinhood username/email
        password: Robinhood password
    """
    # Owner-only permissions: this file holds your brokerage password
    fd = os.open(ENV_FILE_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(f"ROBINHOOD_USERNAME={_dotenv_quote(username)}\n")
        f.write(f"ROBINHOOD_PASSWORD={_dotenv_quote(password)}\n")
    
    # Reload environment variables
    load_dotenv(ENV_FILE_PATH, override=True, interpolate=False)


# ============================================================================
# SETUP PAGE HTML - Shown when .env file is missing
# ============================================================================

SETUP_HTML = '''
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Setup - Trading Bot</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
            color: #e0e0e0;
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 20px;
        }
        .setup-container {
            max-width: 500px;
            width: 100%;
        }
        .card {
            background: rgba(255, 255, 255, 0.05);
            border-radius: 16px;
            padding: 40px;
            backdrop-filter: blur(10px);
            border: 1px solid rgba(255, 255, 255, 0.1);
        }
        h1 {
            font-size: 2rem;
            text-align: center;
            margin-bottom: 10px;
            background: linear-gradient(90deg, #00d4ff, #00ff88);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }
        .subtitle {
            text-align: center;
            color: #888;
            margin-bottom: 30px;
            font-size: 0.95rem;
        }
        .warning-box {
            background: rgba(255, 152, 0, 0.1);
            border: 1px solid rgba(255, 152, 0, 0.3);
            border-radius: 8px;
            padding: 15px;
            margin-bottom: 25px;
        }
        .warning-box h3 {
            color: #ffb74d;
            font-size: 0.9rem;
            margin-bottom: 8px;
        }
        .warning-box p {
            color: #888;
            font-size: 0.85rem;
            line-height: 1.5;
        }
        .form-group {
            margin-bottom: 20px;
        }
        label {
            display: block;
            margin-bottom: 8px;
            color: #888;
            font-size: 0.9rem;
        }
        input[type="text"], input[type="password"] {
            width: 100%;
            padding: 14px 16px;
            border: 1px solid rgba(255, 255, 255, 0.2);
            border-radius: 8px;
            background: rgba(0, 0, 0, 0.3);
            color: #fff;
            font-size: 1rem;
            transition: border-color 0.3s;
        }
        input:focus {
            outline: none;
            border-color: #00d4ff;
        }
        input::placeholder {
            color: #555;
        }
        .btn {
            width: 100%;
            padding: 14px 25px;
            border: none;
            border-radius: 8px;
            font-size: 1rem;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.3s ease;
            margin-top: 10px;
        }
        .btn-primary {
            background: linear-gradient(90deg, #00d4ff, #00ff88);
            color: #000;
        }
        .btn-primary:hover {
            transform: translateY(-2px);
            box-shadow: 0 5px 20px rgba(0, 212, 255, 0.3);
        }
        .btn:disabled {
            opacity: 0.5;
            cursor: not-allowed;
            transform: none;
        }
        .error-msg {
            background: rgba(255, 82, 82, 0.1);
            border: 1px solid rgba(255, 82, 82, 0.3);
            color: #ff5252;
            padding: 12px;
            border-radius: 8px;
            margin-bottom: 20px;
            display: none;
            font-size: 0.9rem;
        }
        .success-msg {
            background: rgba(0, 200, 83, 0.1);
            border: 1px solid rgba(0, 200, 83, 0.3);
            color: #00c853;
            padding: 12px;
            border-radius: 8px;
            margin-bottom: 20px;
            display: none;
            font-size: 0.9rem;
        }
        .footer-note {
            text-align: center;
            margin-top: 20px;
            font-size: 0.8rem;
            color: #555;
        }
        .show-password {
            display: flex;
            align-items: center;
            gap: 8px;
            margin-top: 8px;
            font-size: 0.85rem;
            color: #666;
            cursor: pointer;
        }
        .show-password input[type="checkbox"] {
            width: auto;
            cursor: pointer;
        }
    </style>
</head>
<body>
    <div class="setup-container">
        <div class="card">
            <h1>🤖 Trading Bot Setup</h1>
            <p class="subtitle">Enter your Robinhood credentials to get started</p>
            
            <div class="warning-box">
                <h3>🔒 Security Notice</h3>
                <p>Your credentials will be stored locally in a .env file on your computer. 
                   They are never sent to any external servers. This bot runs entirely on your machine.</p>
            </div>
            
            <div id="errorMsg" class="error-msg"></div>
            <div id="successMsg" class="success-msg"></div>
            
            <form id="setupForm" onsubmit="saveCredentials(event)">
                <div class="form-group">
                    <label for="username">Robinhood Email/Username</label>
                    <input type="text" id="username" name="username" 
                           placeholder="your@email.com" required autocomplete="username">
                </div>
                
                <div class="form-group">
                    <label for="password">Robinhood Password</label>
                    <input type="password" id="password" name="password" 
                           placeholder="••••••••••••" required autocomplete="current-password">
                    <label class="show-password">
                        <input type="checkbox" onclick="togglePassword()"> Show password
                    </label>
                </div>
                
                <button type="submit" id="submitBtn" class="btn btn-primary">
                    🚀 Save & Continue to Dashboard
                </button>
            </form>
            
            <p class="footer-note">
                Credentials are stored in: .env (same folder as this script)
            </p>
        </div>
    </div>
    
    <script>
        function togglePassword() {
            const pwd = document.getElementById('password');
            pwd.type = pwd.type === 'password' ? 'text' : 'password';
        }
        
        async function saveCredentials(event) {
            event.preventDefault();
            
            const username = document.getElementById('username').value.trim();
            const password = document.getElementById('password').value;
            const submitBtn = document.getElementById('submitBtn');
            const errorMsg = document.getElementById('errorMsg');
            const successMsg = document.getElementById('successMsg');
            
            // Hide previous messages
            errorMsg.style.display = 'none';
            successMsg.style.display = 'none';
            
            // Validate
            if (!username || !password) {
                errorMsg.textContent = 'Please enter both username and password.';
                errorMsg.style.display = 'block';
                return;
            }
            
            // Disable button while saving
            submitBtn.disabled = true;
            submitBtn.textContent = '⏳ Saving...';
            
            try {
                const response = await fetch('/api/setup/credentials', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ username, password })
                });
                
                const result = await response.json();
                
                if (result.success) {
                    successMsg.textContent = '✓ Credentials saved! Redirecting to dashboard...';
                    successMsg.style.display = 'block';
                    
                    // Redirect to dashboard after short delay
                    setTimeout(() => {
                        window.location.href = '/';
                    }, 1500);
                } else {
                    errorMsg.textContent = result.message || 'Failed to save credentials.';
                    errorMsg.style.display = 'block';
                    submitBtn.disabled = false;
                    submitBtn.textContent = '🚀 Save & Continue to Dashboard';
                }
            } catch (e) {
                console.error('Error saving credentials:', e);
                errorMsg.textContent = 'Error saving credentials. Please try again.';
                errorMsg.style.display = 'block';
                submitBtn.disabled = false;
                submitBtn.textContent = '🚀 Save & Continue to Dashboard';
            }
        }
    </script>
</body>
</html>
'''


# ============================================================================
# MARKET CONDITION PRESETS - Strategies for different market conditions
# ============================================================================

MARKET_PRESETS = {
    'bullish': {
        'name': 'Bullish Growth',
        'description': 'Aggressive growth strategy for rising markets',
        'icon': '🚀',
        'color': '#00c853',
        'stocks': ['QQQ', 'VGT', 'SMH', 'XLK', 'SOXX'],
        'trading_buffer': 0.025,      # 2.5% - Less sensitive, ride the trend
        'sma_window': 15,             # Longer window for trend following
        'max_cash_per_stock': 0.30,   # Larger positions in bull market
        'min_shares_to_buy': 1,
        'check_interval': 45,         # Less frequent checks
        'rationale': 'Focus on high-growth tech ETFs with larger positions to maximize gains in uptrending markets.'
    },
    'bearish': {
        'name': 'Bearish Defense',
        'description': 'Defensive strategy for declining markets',
        'icon': '🛡️',
        'color': '#ff5252',
        'stocks': ['SH', 'GLD', 'TLT', 'XLU', 'VPU'],
        'trading_buffer': 0.015,      # 1.5% - More responsive to catch reversals
        'sma_window': 8,              # Shorter window for quicker signals
        'max_cash_per_stock': 0.15,   # Smaller positions, preserve capital
        'min_shares_to_buy': 1,
        'check_interval': 20,         # More frequent monitoring
        'rationale': 'Inverse and defensive ETFs (gold, bonds, utilities) with smaller positions to preserve capital.'
    },
    'volatile': {
        'name': 'High Volatility',
        'description': 'Cautious strategy for turbulent markets',
        'icon': '⚡',
        'color': '#ff9800',
        'stocks': ['SPLV', 'USMV', 'VYM', 'SCHD', 'XLP'],
        'trading_buffer': 0.035,      # 3.5% - Avoid whipsaws
        'sma_window': 10,
        'max_cash_per_stock': 0.12,   # Very small positions
        'min_shares_to_buy': 1,
        'check_interval': 25,
        'rationale': 'Low-volatility and dividend ETFs with tight position sizing to reduce risk in choppy markets.'
    },
    'stagnant': {
        'name': 'Sideways Income',
        'description': 'Income-focused strategy for flat markets',
        'icon': '📊',
        'color': '#9c27b0',
        'stocks': ['VYM', 'SCHD', 'HDV', 'DVY', 'JEPI'],
        'trading_buffer': 0.02,       # 2% - Standard buffer
        'sma_window': 12,
        'max_cash_per_stock': 0.25,
        'min_shares_to_buy': 1,
        'check_interval': 60,         # Less frequent in sideways market
        'rationale': 'High-dividend ETFs for income generation when capital appreciation is limited.'
    },
    'recovery': {
        'name': 'Market Recovery',
        'description': 'Balanced strategy for recovering markets',
        'icon': '📈',
        'color': '#2196f3',
        'stocks': ['VTI', 'SPY', 'IWM', 'XLF', 'VB'],
        'trading_buffer': 0.02,
        'sma_window': 12,
        'max_cash_per_stock': 0.22,
        'min_shares_to_buy': 1,
        'check_interval': 30,
        'rationale': 'Broad market and small-cap ETFs to capture recovery gains across all sectors.'
    },
    'correction': {
        'name': 'Correction Mode',
        'description': 'Opportunistic buying during pullbacks',
        'icon': '🎯',
        'color': '#00bcd4',
        'stocks': ['VOO', 'QQQ', 'VTI', 'SCHG', 'VUG'],
        'trading_buffer': 0.018,      # Slightly more sensitive for dip buying
        'sma_window': 10,
        'max_cash_per_stock': 0.20,
        'min_shares_to_buy': 1,
        'check_interval': 25,
        'rationale': 'Quality broad-market ETFs positioned for dip-buying opportunities during market corrections.'
    }
}

# Global variable to store the detected/selected market condition
current_market_condition = {
    'condition': 'stagnant',
    'confidence': 0,
    'spy_change': 0,
    'vix_level': 0,
    'detected_at': None
}

# Cache duration for market condition (in seconds)
MARKET_CONDITION_CACHE_DURATION = 300  # 5 minutes


def detect_market_condition(use_cache=True):
    """
    Detect current market condition based on SPY performance and VIX levels.
    
    Args:
        use_cache: If True, return cached result if available and fresh
    
    Returns:
        dict: Market condition info including type, confidence, and metrics
    """
    global current_market_condition
    
    # Check if we have a fresh cached result
    if use_cache and current_market_condition.get('detected_at'):
        try:
            cached_time = dt.datetime.strptime(current_market_condition['detected_at'], '%Y-%m-%d %H:%M:%S')
            age_seconds = (dt.datetime.now() - cached_time).total_seconds()
            if age_seconds < MARKET_CONDITION_CACHE_DURATION:
                print(f"Using cached market condition (age: {int(age_seconds)}s)")
                return current_market_condition
        except:
            pass  # If parsing fails, fetch fresh data
    
    try:
        # Get credentials
        username = os.getenv('ROBINHOOD_USERNAME')
        password = os.getenv('ROBINHOOD_PASSWORD')
        
        if not username or not password:
            return {
                'condition': 'stagnant',
                'confidence': 50,
                'spy_change': 0,
                'weekly_change': 0,
                'vix_level': 20,
                'spy_price': 0,
                'error': 'No credentials',
                'detected_at': dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            }
        
        print("Fetching market data from Robinhood...")
        
        # Check if logged in (don't trigger 2FA)
        if not ensure_logged_in():
            return {
                'condition': 'stagnant',
                'confidence': 50,
                'spy_change': 0,
                'weekly_change': 0,
                'vix_level': 20,
                'spy_price': 0,
                'error': 'Not logged in - please authenticate via /auth-robinhood',
                'needs_auth': True,
                'detected_at': dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            }
        
        # Get SPY data for market direction
        spy_quote = rh.stocks.get_stock_quote_by_symbol('SPY')
        spy_price = float(spy_quote.get('last_trade_price', 0))
        spy_prev_close = float(spy_quote.get('previous_close', spy_price))
        spy_change_pct = ((spy_price - spy_prev_close) / spy_prev_close * 100) if spy_prev_close > 0 else 0
        
        # Get historical data for trend analysis (5-day performance)
        spy_historical = rh.stocks.get_stock_historicals('SPY', interval='day', span='week')
        if spy_historical and len(spy_historical) >= 5:
            week_ago_price = float(spy_historical[0].get('close_price', spy_price))
            weekly_change = ((spy_price - week_ago_price) / week_ago_price * 100) if week_ago_price > 0 else 0
        else:
            weekly_change = spy_change_pct
        
        # Try to get VIX (volatility index) - use VIXY as proxy if direct VIX unavailable
        vix_level = 20  # Default moderate volatility
        try:
            vixy_quote = rh.stocks.get_stock_quote_by_symbol('VIXY')
            if vixy_quote:
                # VIXY price roughly correlates with VIX behavior
                vixy_price = float(vixy_quote.get('last_trade_price', 0))
                vixy_prev = float(vixy_quote.get('previous_close', vixy_price))
                vixy_change = ((vixy_price - vixy_prev) / vixy_prev * 100) if vixy_prev > 0 else 0
                
                # Estimate VIX level based on VIXY behavior
                if vixy_change > 10:
                    vix_level = 35  # High volatility spike
                elif vixy_change > 5:
                    vix_level = 28
                elif vixy_change < -5:
                    vix_level = 15  # Low volatility
                else:
                    vix_level = 20
        except:
            pass
        
        # Determine market condition based on metrics
        condition = 'stagnant'
        confidence = 50
        
        # High volatility check (VIX > 25 or big daily swings)
        if vix_level > 28 or abs(spy_change_pct) > 2.5:
            condition = 'volatile'
            confidence = min(90, 60 + vix_level)
        
        # Bullish: Strong positive momentum
        elif weekly_change > 2 and spy_change_pct > 0:
            condition = 'bullish'
            confidence = min(90, 50 + weekly_change * 10)
        
        # Bearish: Strong negative momentum
        elif weekly_change < -2 and spy_change_pct < 0:
            condition = 'bearish'
            confidence = min(90, 50 + abs(weekly_change) * 10)
        
        # Correction: Market down 5-10% but showing signs of stabilization
        elif weekly_change < -3 and spy_change_pct > 0:
            condition = 'correction'
            confidence = 65
        
        # Recovery: Coming off lows with positive momentum
        elif weekly_change > 0 and weekly_change < 2 and spy_change_pct > 0.5:
            condition = 'recovery'
            confidence = 60
        
        # Stagnant: Low movement
        elif abs(weekly_change) < 1 and abs(spy_change_pct) < 0.5:
            condition = 'stagnant'
            confidence = 70
        
        # Default to stagnant if unclear
        else:
            condition = 'stagnant'
            confidence = 50
        
        result = {
            'condition': condition,
            'confidence': confidence,
            'spy_change': round(spy_change_pct, 2),
            'weekly_change': round(weekly_change, 2),
            'vix_level': vix_level,
            'spy_price': round(spy_price, 2),
            'detected_at': dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
        
        current_market_condition = result
        print(f"Market condition detected: {condition} (confidence: {confidence}%)")
        return result
        
    except Exception as e:
        print(f"Error detecting market condition: {e}")
        return {
            'condition': 'stagnant',
            'confidence': 50,
            'spy_change': 0,
            'weekly_change': 0,
            'vix_level': 20,
            'spy_price': 0,
            'error': str(e),
            'detected_at': dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }


def apply_preset(preset_name):
    """
    Apply a market preset to the current settings.
    
    Args:
        preset_name: Key from MARKET_PRESETS dict
        
    Returns:
        dict: The applied settings
    """
    if preset_name not in MARKET_PRESETS:
        preset_name = 'stagnant'
    
    preset = MARKET_PRESETS[preset_name]
    
    settings = {
        'stocks': preset['stocks'].copy(),
        'trading_buffer': preset['trading_buffer'],
        'sma_window': preset['sma_window'],
        'max_cash_per_stock': preset['max_cash_per_stock'],
        'min_shares_to_buy': preset['min_shares_to_buy'],
        'check_interval': preset['check_interval'],
        'preset_applied': preset_name,
        'preset_applied_at': dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    }
    
    save_settings(settings)
    return settings


# Strategy selection page HTML - shown on startup
STRATEGY_SELECT_HTML = '''
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Select Strategy - Trading Bot</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
            color: #e0e0e0;
            min-height: 100vh;
            padding: 20px;
        }
        .container { max-width: 1200px; margin: 0 auto; }
        
        header {
            text-align: center;
            margin-bottom: 20px;
        }
        h1 {
            font-size: 2.2rem;
            background: linear-gradient(90deg, #00d4ff, #00ff88);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            margin-bottom: 10px;
        }
        .subtitle { color: #888; font-size: 1.1rem; }
        
        /* Quick actions bar */
        .quick-actions {
            display: flex;
            justify-content: center;
            gap: 15px;
            margin-bottom: 20px;
            flex-wrap: wrap;
        }
        .btn-quick {
            padding: 12px 30px;
            border: none;
            border-radius: 10px;
            font-size: 1rem;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.3s ease;
            text-decoration: none;
        }
        .btn-skip {
            background: rgba(255, 255, 255, 0.1);
            color: #fff;
            border: 1px solid rgba(255, 255, 255, 0.2);
        }
        .btn-skip:hover {
            background: rgba(255, 255, 255, 0.2);
        }
        .btn-saved {
            background: linear-gradient(90deg, #9c27b0, #e91e63);
            color: #fff;
        }
        .btn-saved:hover {
            transform: translateY(-2px);
            box-shadow: 0 5px 20px rgba(156, 39, 176, 0.3);
        }
        
        /* Countdown timer */
        .countdown-container {
            text-align: center;
            margin: 15px 0;
            padding: 12px;
            background: rgba(255, 152, 0, 0.1);
            border: 1px solid rgba(255, 152, 0, 0.3);
            border-radius: 12px;
        }
        .countdown-text { color: #ffb74d; font-size: 0.9rem; }
        .countdown-timer {
            font-size: 2rem;
            font-weight: 700;
            color: #ff9800;
            margin: 5px 0;
        }
        .countdown-action { color: #888; font-size: 0.85rem; }
        
        /* Market condition banner */
        .market-banner {
            background: rgba(255, 255, 255, 0.05);
            border-radius: 16px;
            padding: 20px;
            margin-bottom: 20px;
            text-align: center;
            border: 1px solid rgba(255, 255, 255, 0.1);
        }
        .market-condition {
            font-size: 1.6rem;
            font-weight: 700;
            margin-bottom: 10px;
        }
        .market-metrics {
            display: flex;
            justify-content: center;
            gap: 25px;
            flex-wrap: wrap;
            margin-top: 12px;
        }
        .metric {
            text-align: center;
        }
        .metric-value {
            font-size: 1.3rem;
            font-weight: 600;
        }
        .metric-label { color: #888; font-size: 0.8rem; }
        .positive { color: #00c853; }
        .negative { color: #ff5252; }
        
        /* Strategy cards grid */
        .strategy-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
            gap: 15px;
            margin-bottom: 25px;
        }
        
        .strategy-card {
            background: rgba(255, 255, 255, 0.05);
            border-radius: 12px;
            padding: 20px;
            border: 2px solid transparent;
            cursor: pointer;
            transition: all 0.3s ease;
            position: relative;
        }
        .strategy-card:hover {
            transform: translateY(-3px);
            border-color: rgba(255, 255, 255, 0.2);
        }
        .strategy-card.recommended {
            border-color: #00d4ff;
            box-shadow: 0 0 15px rgba(0, 212, 255, 0.2);
        }
        .strategy-card.selected {
            border-color: #00ff88;
            box-shadow: 0 0 15px rgba(0, 255, 136, 0.3);
        }
        
        .recommended-badge {
            position: absolute;
            top: -8px;
            right: 15px;
            background: linear-gradient(90deg, #00d4ff, #00ff88);
            color: #000;
            padding: 4px 12px;
            border-radius: 15px;
            font-size: 0.75rem;
            font-weight: 600;
        }
        
        .strategy-header {
            display: flex;
            align-items: center;
            gap: 12px;
            margin-bottom: 10px;
        }
        .strategy-icon { font-size: 2rem; }
        .strategy-title { font-size: 1.1rem; font-weight: 600; }
        .strategy-desc { color: #888; font-size: 0.85rem; margin-bottom: 12px; }
        
        .strategy-details {
            background: rgba(0, 0, 0, 0.2);
            border-radius: 6px;
            padding: 10px 12px;
            margin-bottom: 10px;
            font-size: 0.85rem;
        }
        .detail-row {
            display: flex;
            justify-content: space-between;
            padding: 3px 0;
        }
        .detail-label { color: #888; }
        .detail-value { color: #00d4ff; font-weight: 500; }
        
        .etf-list {
            display: flex;
            flex-wrap: wrap;
            gap: 5px;
            margin-top: 8px;
        }
        .etf-tag {
            background: rgba(0, 212, 255, 0.2);
            color: #00d4ff;
            padding: 3px 8px;
            border-radius: 4px;
            font-size: 0.8rem;
            font-weight: 500;
        }
        
        /* Saved strategy card */
        .saved-strategy-card {
            background: rgba(156, 39, 176, 0.1);
            border-color: rgba(156, 39, 176, 0.3);
        }
        .saved-strategy-card:hover {
            border-color: #9c27b0;
        }
        
        /* Action buttons */
        .actions {
            display: flex;
            justify-content: center;
            gap: 15px;
            flex-wrap: wrap;
        }
        .btn {
            padding: 14px 35px;
            border: none;
            border-radius: 10px;
            font-size: 1rem;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.3s ease;
        }
        .btn-primary {
            background: linear-gradient(90deg, #00d4ff, #00ff88);
            color: #000;
        }
        .btn-primary:hover {
            transform: translateY(-3px);
            box-shadow: 0 10px 30px rgba(0, 212, 255, 0.3);
        }
        .btn:disabled {
            opacity: 0.5;
            cursor: not-allowed;
            transform: none;
        }
        
        /* Loading state */
        .loading-text {
            color: #888;
            font-size: 0.9rem;
        }
        .spinner-small {
            display: inline-block;
            width: 16px;
            height: 16px;
            border: 2px solid rgba(255, 255, 255, 0.1);
            border-top-color: #00d4ff;
            border-radius: 50%;
            animation: spin 1s linear infinite;
            margin-right: 8px;
            vertical-align: middle;
        }
        @keyframes spin {
            to { transform: rotate(360deg); }
        }
    </style>
</head>
<body>
    <div class="container">
        <header>
            <h1>🤖 Trading Bot Strategy Selection</h1>
            <p class="subtitle">Choose your trading strategy based on current market conditions</p>
        </header>
        
        <!-- Quick action buttons -->
        <div class="quick-actions">
            <button class="btn-quick btn-saved" onclick="useSavedStrategy()" id="savedBtn" style="display: none;">
                💾 Use My Saved Strategy
            </button>
            <a href="/?skip_strategy=1" class="btn-quick btn-skip">
                ⏭️ Skip to Dashboard
            </a>
        </div>
        
        <!-- Countdown timer -->
        <div class="countdown-container" id="countdownContainer">
            <div class="countdown-text">Auto-selecting recommended strategy in:</div>
            <div class="countdown-timer" id="countdownTimer">30</div>
            <div class="countdown-action">
                <span id="loadingStatus"><span class="spinner-small"></span>Analyzing market...</span>
                <span id="recommendedName" style="display: none;">Recommended: <strong></strong></span>
            </div>
        </div>
        
        <!-- Market condition banner -->
        <div class="market-banner" id="marketBanner">
            <div id="marketInfo">
                <div class="market-condition" id="marketCondition">
                    <span class="spinner-small"></span> Detecting Market Condition...
                </div>
                <div class="market-metrics" id="marketMetrics" style="display: none;">
                    <div class="metric">
                        <div class="metric-value" id="spyChange">-</div>
                        <div class="metric-label">SPY Today</div>
                    </div>
                    <div class="metric">
                        <div class="metric-value" id="weeklyChange">-</div>
                        <div class="metric-label">SPY Weekly</div>
                    </div>
                    <div class="metric">
                        <div class="metric-value" id="vixLevel">-</div>
                        <div class="metric-label">Volatility</div>
                    </div>
                    <div class="metric">
                        <div class="metric-value" id="confidence">-</div>
                        <div class="metric-label">Confidence</div>
                    </div>
                </div>
            </div>
        </div>
        
        <!-- Strategy cards -->
        <div class="strategy-grid" id="strategyGrid">
            <!-- Cards are rendered immediately with JavaScript -->
        </div>
        
        <!-- Action buttons -->
        <div class="actions">
            <button class="btn btn-primary" id="applyBtn" onclick="applySelectedStrategy()" disabled>
                🚀 Apply Selected Strategy
            </button>
        </div>
    </div>
    
    <script>
        let countdown = 30;
        let countdownInterval;
        let selectedStrategy = null;
        let recommendedStrategy = 'stagnant';
        let marketData = null;
        let savedSettings = null;
        let marketDataLoaded = false;
        
        const presets = {
            bullish: {
                name: 'Bullish Growth',
                description: 'Aggressive growth strategy for rising markets',
                icon: '🚀',
                color: '#00c853',
                stocks: ['QQQ', 'VGT', 'SMH', 'XLK', 'SOXX'],
                trading_buffer: 0.025,
                sma_window: 15,
                max_cash_per_stock: 0.30,
                check_interval: 45
            },
            bearish: {
                name: 'Bearish Defense',
                description: 'Defensive strategy for declining markets',
                icon: '🛡️',
                color: '#ff5252',
                stocks: ['SH', 'GLD', 'TLT', 'XLU', 'VPU'],
                trading_buffer: 0.015,
                sma_window: 8,
                max_cash_per_stock: 0.15,
                check_interval: 20
            },
            volatile: {
                name: 'High Volatility',
                description: 'Cautious strategy for turbulent markets',
                icon: '⚡',
                color: '#ff9800',
                stocks: ['SPLV', 'USMV', 'VYM', 'SCHD', 'XLP'],
                trading_buffer: 0.035,
                sma_window: 10,
                max_cash_per_stock: 0.12,
                check_interval: 25
            },
            stagnant: {
                name: 'Sideways Income',
                description: 'Income-focused strategy for flat markets',
                icon: '📊',
                color: '#9c27b0',
                stocks: ['VYM', 'SCHD', 'HDV', 'DVY', 'JEPI'],
                trading_buffer: 0.02,
                sma_window: 12,
                max_cash_per_stock: 0.25,
                check_interval: 60
            },
            recovery: {
                name: 'Market Recovery',
                description: 'Balanced strategy for recovering markets',
                icon: '📈',
                color: '#2196f3',
                stocks: ['VTI', 'SPY', 'IWM', 'XLF', 'VB'],
                trading_buffer: 0.02,
                sma_window: 12,
                max_cash_per_stock: 0.22,
                check_interval: 30
            },
            correction: {
                name: 'Correction Mode',
                description: 'Opportunistic buying during pullbacks',
                icon: '🎯',
                color: '#00bcd4',
                stocks: ['VOO', 'QQQ', 'VTI', 'SCHG', 'VUG'],
                trading_buffer: 0.018,
                sma_window: 10,
                max_cash_per_stock: 0.20,
                check_interval: 25
            }
        };
        
        // Render strategy cards IMMEDIATELY (before any API calls)
        function renderStrategyCards() {
            const grid = document.getElementById('strategyGrid');
            let html = '';
            
            // Add saved strategy card if exists
            if (savedSettings && savedSettings.stocks && savedSettings.stocks.length > 0) {
                html += `
                    <div class="strategy-card saved-strategy-card" onclick="selectStrategy('saved')" id="card-saved">
                        <div class="strategy-header">
                            <div class="strategy-icon">💾</div>
                            <div class="strategy-title">Your Saved Strategy</div>
                        </div>
                        <div class="strategy-desc">Continue with your previously configured settings</div>
                        <div class="strategy-details">
                            <div class="detail-row">
                                <span class="detail-label">Buffer</span>
                                <span class="detail-value">${(savedSettings.trading_buffer * 100).toFixed(1)}%</span>
                            </div>
                            <div class="detail-row">
                                <span class="detail-label">SMA Window</span>
                                <span class="detail-value">${savedSettings.sma_window} periods</span>
                            </div>
                        </div>
                        <div class="etf-list">
                            ${savedSettings.stocks.slice(0, 5).map(s => `<span class="etf-tag">${s}</span>`).join('')}
                            ${savedSettings.stocks.length > 5 ? `<span class="etf-tag">+${savedSettings.stocks.length - 5}</span>` : ''}
                        </div>
                    </div>
                `;
            }
            
            // Add preset cards
            for (const [key, preset] of Object.entries(presets)) {
                const isRecommended = marketDataLoaded && key === recommendedStrategy;
                html += `
                    <div class="strategy-card ${isRecommended ? 'recommended' : ''}" 
                         onclick="selectStrategy('${key}')" id="card-${key}">
                        ${isRecommended ? '<div class="recommended-badge">✨ RECOMMENDED</div>' : ''}
                        <div class="strategy-header">
                            <div class="strategy-icon">${preset.icon}</div>
                            <div class="strategy-title" style="color: ${preset.color}">${preset.name}</div>
                        </div>
                        <div class="strategy-desc">${preset.description}</div>
                        <div class="strategy-details">
                            <div class="detail-row">
                                <span class="detail-label">Buffer</span>
                                <span class="detail-value">${(preset.trading_buffer * 100).toFixed(1)}%</span>
                            </div>
                            <div class="detail-row">
                                <span class="detail-label">SMA</span>
                                <span class="detail-value">${preset.sma_window} periods</span>
                            </div>
                            <div class="detail-row">
                                <span class="detail-label">Max Position</span>
                                <span class="detail-value">${(preset.max_cash_per_stock * 100).toFixed(0)}%</span>
                            </div>
                        </div>
                        <div class="etf-list">
                            ${preset.stocks.map(s => `<span class="etf-tag">${s}</span>`).join('')}
                        </div>
                    </div>
                `;
            }
            
            grid.innerHTML = html;
        }
        
        // Start countdown timer
        function startCountdown() {
            countdownInterval = setInterval(() => {
                countdown--;
                document.getElementById('countdownTimer').textContent = countdown;
                
                if (countdown <= 0) {
                    clearInterval(countdownInterval);
                    autoSelectRecommended();
                }
            }, 1000);
        }
        
        // Stop countdown
        function stopCountdown() {
            clearInterval(countdownInterval);
            document.getElementById('countdownContainer').style.display = 'none';
        }
        
        // Auto-select recommended strategy
        function autoSelectRecommended() {
            selectedStrategy = recommendedStrategy;
            applySelectedStrategy();
        }
        
        // Fetch saved settings (fast - just reads JSON)
        async function fetchSavedSettings() {
            try {
                const response = await fetch('/api/settings');
                savedSettings = await response.json();
                
                // Show saved strategy button if exists
                if (savedSettings && savedSettings.stocks && savedSettings.stocks.length > 0) {
                    document.getElementById('savedBtn').style.display = 'inline-block';
                }
                
                // Re-render cards with saved strategy
                renderStrategyCards();
            } catch (e) {
                console.error('Error fetching settings:', e);
            }
        }
        
        // Fetch market condition (slow - makes API calls to Robinhood)
        async function fetchMarketCondition() {
            try {
                const response = await fetch('/api/market-condition');
                marketData = await response.json();
                marketDataLoaded = true;
                
                recommendedStrategy = marketData.condition || 'stagnant';
                
                // Update UI with market data
                const preset = presets[recommendedStrategy];
                document.getElementById('marketCondition').innerHTML = 
                    `${preset.icon} ${preset.name} Market Detected`;
                document.getElementById('marketCondition').style.color = preset.color;
                
                document.getElementById('marketMetrics').style.display = 'flex';
                
                const spyChange = marketData.spy_change || 0;
                const spyEl = document.getElementById('spyChange');
                spyEl.textContent = (spyChange >= 0 ? '+' : '') + spyChange.toFixed(2) + '%';
                spyEl.className = 'metric-value ' + (spyChange >= 0 ? 'positive' : 'negative');
                
                const weeklyChange = marketData.weekly_change || 0;
                const weeklyEl = document.getElementById('weeklyChange');
                weeklyEl.textContent = (weeklyChange >= 0 ? '+' : '') + weeklyChange.toFixed(2) + '%';
                weeklyEl.className = 'metric-value ' + (weeklyChange >= 0 ? 'positive' : 'negative');
                
                document.getElementById('vixLevel').textContent = 
                    marketData.vix_level > 25 ? 'High' : marketData.vix_level < 15 ? 'Low' : 'Normal';
                document.getElementById('confidence').textContent = marketData.confidence + '%';
                
                // Update countdown text
                document.getElementById('loadingStatus').style.display = 'none';
                const recName = document.getElementById('recommendedName');
                recName.style.display = 'inline';
                recName.querySelector('strong').textContent = preset.name;
                
                // Re-render cards with recommended badge
                renderStrategyCards();
                
            } catch (e) {
                console.error('Error fetching market condition:', e);
                document.getElementById('marketCondition').innerHTML = 
                    '📊 Using Default Strategy (Sideways Income)';
                document.getElementById('loadingStatus').textContent = 'Could not detect market conditions';
            }
        }
        
        // Select a strategy
        function selectStrategy(key) {
            stopCountdown();
            
            // Remove selected class from all cards
            document.querySelectorAll('.strategy-card').forEach(card => {
                card.classList.remove('selected');
            });
            
            // Add selected class to clicked card
            const card = document.getElementById('card-' + key);
            if (card) card.classList.add('selected');
            
            selectedStrategy = key;
            document.getElementById('applyBtn').disabled = false;
        }
        
        // Use saved strategy
        function useSavedStrategy() {
            selectStrategy('saved');
            applySelectedStrategy();
        }
        
        // Apply selected strategy
        async function applySelectedStrategy() {
            if (!selectedStrategy) {
                selectedStrategy = recommendedStrategy;
            }
            
            const btn = document.getElementById('applyBtn');
            btn.disabled = true;
            btn.textContent = '⏳ Applying...';
            
            try {
                const response = await fetch('/api/apply-strategy', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ strategy: selectedStrategy })
                });
                
                const result = await response.json();
                
                if (result.success) {
                    window.location.href = '/?skip_strategy=1';
                } else {
                    alert('Error applying strategy: ' + result.message);
                    btn.disabled = false;
                    btn.textContent = '🚀 Apply Selected Strategy';
                }
            } catch (e) {
                console.error('Error:', e);
                alert('Error applying strategy');
                btn.disabled = false;
                btn.textContent = '🚀 Apply Selected Strategy';
            }
        }
        
        // Initialize - render immediately, fetch data in background
        async function init() {
            // 1. Render cards immediately with default state
            renderStrategyCards();
            
            // 2. Start countdown immediately
            startCountdown();
            
            // 3. Fetch saved settings (fast)
            await fetchSavedSettings();
            
            // 4. Fetch market condition (slow - runs in background)
            fetchMarketCondition();
        }
        
        init();
    </script>
</body>
</html>
'''


# ============================================================================
# DEFAULT CONFIGURATION - Built-in settings (replaces external config.py)
# ============================================================================
# These defaults are used if no bot_settings.json exists
# Users can override these via the Settings page in the web interface

class Config:
    """
    Default configuration for the trading bot.
    
    All settings can be overridden via the web interface's Settings page,
    which saves to bot_settings.json.
    """
    
    # ========================================================================
    # STOCKS TO TRADE
    # ========================================================================
    # Add or remove stock tickers you want to trade
    # These are just examples - customize via Settings page or edit here
    STOCKS = [
        "QQQ",   # Invesco QQQ Trust (Nasdaq-100 ETF)
        "SPY",   # SPDR S&P 500 ETF Trust
        "VOO",   # Vanguard S&P 500 ETF
        "V",     # Visa Inc.
        "HOOD",  # Robinhood Markets Inc.
    ]
    
    # ========================================================================
    # TRADING PARAMETERS
    # ========================================================================
    
    # Buffer for buy/sell decisions (0.02 = 2%)
    # Lower = more sensitive (more trades)
    # Higher = less sensitive (fewer trades)
    # Example: 0.02 means buy when price is 2% below SMA, sell when 2% above
    TRADING_BUFFER = 0.02
    
    # SMA window size (number of price points to average)
    # Default: 12 periods
    # With 30-second intervals: 12 * 30s = 6 minutes of price history
    # With 5-minute intervals: 12 * 5min = 1 hour of price history
    SMA_WINDOW = 12
    
    # Maximum percentage of cash to invest in a single stock
    # 0.25 = 25% of available cash per stock
    # Lower = more diversified, Higher = more concentrated
    MAX_CASH_PER_STOCK = 0.25
    
    # Minimum shares to buy (prevents buying too few shares)
    # Skip buy signal if we can't afford at least this many shares
    MIN_SHARES_TO_BUY = 1
    
    # ========================================================================
    # MARKET HOURS (Eastern Time)
    # ========================================================================
    # Regular market hours: 9:30 AM - 4:00 PM ET
    # Bot will only trade during these hours
    MARKET_OPEN_HOUR = 9
    MARKET_OPEN_MINUTE = 30
    MARKET_CLOSE_HOUR = 15      # 3 PM (bot stops before 4 PM close)
    MARKET_CLOSE_MINUTE = 59    # 3:59 PM
    
    # How often to check prices (in seconds)
    # 30 seconds is a good balance between responsiveness and API limits
    # Lower = more responsive but more API calls
    # Higher = fewer API calls but slower reaction
    CHECK_INTERVAL = 30
    
    # ========================================================================
    # DISPLAY SETTINGS
    # ========================================================================
    
    # Save trading graphs (True/False)
    # If True, creates price/trade visualizations
    SAVE_GRAPHS = True
    
    # Show detailed logging in console (True/False)
    # If True, prints extra debug information
    VERBOSE_LOGGING = True


# Create a global config instance for easy access
config = Config()


# ============================================================================
# BOT STATE - Global dictionary storing all current bot/portfolio information
# ============================================================================

# This dictionary is shared between the web dashboard and the trading bot
# It gets updated in real-time and the dashboard reads from it
bot_state = {
    'running': False,          # Whether the trading bot is currently active
    'last_update': None,       # Timestamp of last data refresh
    'holdings': {},            # Simple dict of {stock: quantity}
    'holdings_info': {},       # Detailed holdings info (avg price, equity, P/L, etc.)
    'options': [],             # List of options positions
    'prices': {},              # Current prices for each stock {stock: price}
    'signals': {},             # Trading signals for each stock {stock: 'BUY'/'SELL'/'HOLD'/'WAIT'}
    'sma_values': {},          # Simple Moving Average values {stock: sma}
    'ratios': {},              # Price-to-SMA ratios {stock: ratio}
    'cash': 0,                 # Available cash in account
    'equity': 0,               # Total portfolio equity
    'trade_log': [],           # List of recent trades (for display in dashboard)
    'configured_stocks': [],   # List of stocks user has configured to monitor
    'strategy_shown_this_session': False,  # Track if strategy selection was shown
    'active_preset': None      # Currently active market preset
}

# Thread lock to prevent race conditions when multiple threads access bot_state
# This ensures data integrity when the bot thread and web thread access the same data
state_lock = threading.Lock()

# Thread reference for the trading bot (so we can check if it's running)
bot_thread = None

# Event flag to signal the bot to stop gracefully
# When set, the bot will finish its current iteration and exit
stop_bot_event = threading.Event()


# ============================================================================
# SETTINGS MANAGEMENT - Functions for loading and saving user configuration
# ============================================================================

def load_settings():
    """
    Load bot settings from file or use defaults.
    
    Settings priority:
    1. bot_settings.json (if exists) - User's saved settings from web interface
    2. Built-in Config class defaults - Hard-coded in this file
    
    Returns:
        dict: Settings dictionary with all configuration values
    """
    # Default settings from the built-in Config class
    default_settings = {
        'stocks': Config.STOCKS.copy(),                    # List of stock symbols to monitor
        'trading_buffer': Config.TRADING_BUFFER,           # Deviation from SMA to trigger trade
        'sma_window': Config.SMA_WINDOW,                   # Number of data points for SMA
        'max_cash_per_stock': Config.MAX_CASH_PER_STOCK,   # Max % of cash per single trade
        'min_shares_to_buy': Config.MIN_SHARES_TO_BUY,     # Min shares to make a buy worthwhile
        'check_interval': Config.CHECK_INTERVAL,           # Seconds between price checks
        'auto_refresh': True,                              # Auto-refresh dashboard
        'refresh_interval': 30,                            # Dashboard refresh interval (seconds)
        'market_open_hour': Config.MARKET_OPEN_HOUR,       # Market opens at 9:30 AM
        'market_open_minute': Config.MARKET_OPEN_MINUTE,
        'market_close_hour': Config.MARKET_CLOSE_HOUR,     # Market closes at 4:00 PM
        'market_close_minute': Config.MARKET_CLOSE_MINUTE,
        'save_graphs': Config.SAVE_GRAPHS,                 # Save trading graphs
        'verbose_logging': Config.VERBOSE_LOGGING,         # Show detailed logging
        # Risk management
        'limit_offset_pct': 0.001,     # Limit orders 0.1% through the market (min 1 cent)
        'stop_loss_pct': 0.05,         # Sell if a position falls 5% below its avg cost (0 = off)
        'take_profit_pct': 0.0,        # Sell if a position rises this much above avg cost (0 = off)
        'max_daily_loss_pct': 0.05,    # Halt trading if equity drops 5% in a day (0 = off)
        'pdt_guard': True,             # Block the 4th day trade in 5 days on accounts under $25k
        'extra_market_holidays': [],   # Extra 'YYYY-MM-DD' dates the market is closed
        'paper_starting_cash': None,   # Paper portfolio start (None = your real cash at first run)
    }
    
    # Try to load saved settings from JSON file (overrides defaults)
    try:
        with open(SETTINGS_FILE, 'r') as f:
            saved = json.load(f)
            # Merge saved settings with defaults (saved values override defaults)
            default_settings.update(saved)
    except FileNotFoundError:
        # No saved settings file - use the built-in defaults
        # Settings will be saved when user clicks "Save" on Settings page
        pass
    
    return default_settings


def save_settings(settings):
    """
    Save settings to JSON file.
    
    This is called when user clicks "Save" on the settings page.
    Settings persist across restarts.
    
    Args:
        settings (dict): Settings dictionary to save
    """
    with open(SETTINGS_FILE, 'w') as f:
        json.dump(settings, f, indent=2)  # indent=2 makes file human-readable


def get_configured_stocks():
    """
    Get the list of stocks the user wants to monitor.
    
    Returns:
        list: List of stock symbols (e.g., ['AAPL', 'MSFT', 'GOOGL'])
    """
    settings = load_settings()
    if settings['stocks']:
        return settings['stocks']
    # Fallback to built-in Config defaults if no stocks configured
    return Config.STOCKS.copy()


# ============================================================================
# STATE MANAGEMENT - Functions for updating the global bot_state
# ============================================================================

def update_bot_state(holdings=None, prices=None, signals=None, 
                     sma_values=None, ratios=None, cash=None, equity=None, options=None):
    """
    Update the global bot_state with new data.
    
    Uses a thread lock to prevent race conditions when both the trading bot
    and web dashboard try to access the state simultaneously.
    
    All parameters are optional - only provided values are updated.
    
    Args:
        holdings: Dict of {stock: quantity}
        prices: Dict of {stock: current_price}
        signals: Dict of {stock: 'BUY'/'SELL'/'HOLD'/'WAIT'}
        sma_values: Dict of {stock: sma_value}
        ratios: Dict of {stock: price_to_sma_ratio}
        cash: Available cash amount
        equity: Total portfolio value
        options: List of options positions
    """
    with state_lock:  # Acquire lock before modifying shared state
        if holdings is not None:
            bot_state['holdings'] = holdings
        if prices is not None:
            bot_state['prices'] = prices
        if signals is not None:
            bot_state['signals'] = signals
        if sma_values is not None:
            bot_state['sma_values'] = sma_values
        if ratios is not None:
            bot_state['ratios'] = ratios
        if cash is not None:
            bot_state['cash'] = cash
        if equity is not None:
            bot_state['equity'] = equity
        if options is not None:
            bot_state['options'] = options
        # Always update the timestamp when state changes
        bot_state['last_update'] = dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def add_trade_log(stock, action, shares, price):
    """
    Add a trade entry to the trade log.
    
    The trade log is displayed in the dashboard to show recent trading activity.
    Keeps only the 50 most recent trades to prevent memory bloat.
    
    Args:
        stock: Stock symbol (e.g., 'AAPL')
        action: 'BUY' or 'SELL'
        shares: Number of shares traded
        price: Price per share
    """
    with state_lock:
        # Insert new trade at the beginning of the list (most recent first)
        bot_state['trade_log'].insert(0, {
            'time': dt.datetime.now().strftime('%H:%M:%S'),
            'stock': stock,
            'action': action,
            'shares': shares,
            'price': price
        })
        # Keep only the 50 most recent trades
        bot_state['trade_log'] = bot_state['trade_log'][:50]


# ============================================================================
# TRADING STRATEGY - Simple Moving Average (SMA) based strategy
# ============================================================================

# TradingStrategy now lives in tradingbot/strategy.py (imported at the top of this file)


# ============================================================================
# TRADING BOT LOOP - Main bot logic that runs in a background thread
# ============================================================================

def make_market_clock(settings):
    """Market clock in Eastern time, using the bot's configured trading window."""
    try:
        open_time = dt.time(int(settings.get('market_open_hour', 9)), int(settings.get('market_open_minute', 30)))
        close_time = dt.time(int(settings.get('market_close_hour', 16)), int(settings.get('market_close_minute', 0)))
    except (TypeError, ValueError):
        open_time, close_time = dt.time(9, 30), dt.time(16, 0)
    return MarketClock(open_time, close_time, settings.get('extra_market_holidays') or [])


def _save_pdt_state(guard):
    settings = load_settings()
    settings['pdt_state'] = guard.to_state()
    save_settings(settings)


def run_trading_bot():
    """
    Main trading bot loop - runs in a background thread.
    
    This function:
    1. Checks the Robinhood login
    2. Loads settings and risk rules
    3. Enters main loop:
       a. Check if the market is open (Eastern time, weekends, NYSE holidays)
       b. Get current prices and holdings
       c. Check the daily loss limit (halts trading if hit)
       d. Get a signal per stock and turn it into an order decision
          (stop-loss, take-profit, PDT guard, re-entry cooldown)
       e. Log the trade (live order calls are disabled - paper mode)
       f. Update dashboard state and wait for the next check
    4. Continues until stop_bot_event is set
    """
    print("=" * 60)
    print("TRADING BOT STARTED")
    print("=" * 60)
    
    try:
        # ----------------------------------------------------------------
        # STEP 1: Check Robinhood login
        # ----------------------------------------------------------------
        username = os.getenv('ROBINHOOD_USERNAME')
        password = os.getenv('ROBINHOOD_PASSWORD')
        
        if not username or not password:
            print("ERROR: Missing credentials in .env file")
            print("Required: ROBINHOOD_USERNAME and ROBINHOOD_PASSWORD")
            with state_lock:
                bot_state['running'] = False
                bot_state['error'] = 'Missing credentials'
            return
        
        # Check if logged in (don't trigger 2FA here)
        if not ensure_logged_in():
            print("ERROR: Not logged into Robinhood")
            print("Please authenticate via /auth-robinhood first")
            with state_lock:
                bot_state['running'] = False
                bot_state['error'] = 'Not authenticated - go to /auth-robinhood to connect'
            return
        
        print("✓ Login verified!")
        with state_lock:
            bot_state['error'] = None
        
        # ----------------------------------------------------------------
        # STEP 2: Load settings and risk rules
        # ----------------------------------------------------------------
        settings = load_settings()
        stocks = settings['stocks'] if settings['stocks'] else Config.STOCKS.copy()
        
        trading_buffer = settings.get('trading_buffer', 0.002)
        sma_window = settings.get('sma_window', 12)
        check_interval = int(settings.get('check_interval', 30))
        
        clock = make_market_clock(settings)
        pdt_guard = PDTGuard(clock, settings.get('pdt_state'), enabled=settings.get('pdt_guard', True))
        loss_guard = DailyLossGuard(settings.get('max_daily_loss_pct', 0.0))
        stopped_out = {}   # symbol -> date of its last stop-loss (no re-entry that day)
        
        print(f"Monitoring stocks: {', '.join(stocks)}")
        print(f"Trading buffer: {trading_buffer} | SMA window: {sma_window}")
        print(f"Stop-loss: {settings.get('stop_loss_pct')} | Take-profit: {settings.get('take_profit_pct')} | "
              f"Daily loss limit: {settings.get('max_daily_loss_pct')} | PDT guard: {pdt_guard.enabled}")
        
        # ----------------------------------------------------------------
        # STEP 3: Initialize trading strategy
        # ----------------------------------------------------------------
        strategy = TradingStrategy(stocks, sma_window, trading_buffer)
        iteration = 0

        # Warm up the SMA from prices saved before a restart (only if they're recent,
        # so an old session's prices don't mix into today's average)
        startup = MarketClock.now()
        STORE.prune_prices(startup - dt.timedelta(days=7))
        for stock in stocks:
            recent = STORE.recent_prices(stock, sma_window * 2, max_age_minutes=20, now=startup)
            if recent:
                strategy.seed_history(stock, recent)
                print(f"  {stock}: warmed up with {len(recent)} saved prices")

        # ----------------------------------------------------------------
        # STEP 4: Main trading loop
        # ----------------------------------------------------------------
        while not stop_bot_event.is_set():

            market = clock.status()
            with state_lock:
                bot_state['market'] = market

            if not market['open']:
                print(f"Market closed ({market['reason']}). Next open: {market.get('next_open_label')}")
                # Check for stop signal every 10 seconds, re-check the clock each minute
                for _ in range(6):
                    if stop_bot_event.is_set():
                        break
                    time.sleep(10)
                continue

            iteration += 1
            now_et = MarketClock.now()
            today = now_et.date()
            print(f"\n--- Iteration {iteration} at {now_et.strftime('%H:%M:%S')} ET ---")

            try:
                # --------------------------------------------------------
                # Get account information from Robinhood
                # --------------------------------------------------------
                profile = rh.account.build_user_profile()
                cash = float(profile.get('cash', 0))
                equity = float(profile.get('equity', 0))

                prices_list = rh.stocks.get_latest_price(stocks)
                price_dict = {}
                for i, stock in enumerate(stocks):
                    try:
                        price_dict[stock] = float(prices_list[i]) if prices_list[i] else 0.0
                    except (TypeError, ValueError, IndexError):
                        price_dict[stock] = 0.0

                rh_holdings = rh.account.build_holdings()
                holdings = {}
                for stock in stocks:
                    try:
                        holdings[stock] = float(rh_holdings[stock]['quantity'])
                    except (KeyError, TypeError, ValueError):
                        holdings[stock] = 0

                print(f"Account cash: ${cash:,.2f} | Account equity: ${equity:,.2f}")

                # --------------------------------------------------------
                # Paper portfolio: the bot trades against simulated cash and
                # positions, so a paper BUY really "owns" the shares afterwards
                # --------------------------------------------------------
                with paper_lock:
                    if not PAPER.initialized:
                        starting = float(settings.get('paper_starting_cash') or cash or 10_000)
                        PAPER.start(starting, now_et)
                        print(f"🧪 Paper portfolio started with ${starting:,.2f}")
                    paper_equity = PAPER.equity(price_dict)
                print(f"Paper cash: ${PAPER.cash:,.2f} | Paper equity: ${paper_equity:,.2f}")

                # --------------------------------------------------------
                # Daily loss limit (on the portfolio the bot is trading):
                # halt for good (until resumed) if hit
                # --------------------------------------------------------
                tripped, loss_message = loss_guard.check(paper_equity, today)
                if tripped:
                    halt_trading(loss_message)
                    break

                # --------------------------------------------------------
                # Process each stock
                # --------------------------------------------------------
                signals_dict = {}
                sma_dict = {}
                ratios_dict = {}
                triggers_dict = {}
                decisions_dict = {}

                for stock in stocks:
                    try:
                        price = price_dict[stock]
                        print(f"\n{stock}: ${price:.2f}")
                        if price <= 0:
                            continue
                        STORE.record_price(now_et, stock, price)

                        signal = strategy.get_trade_signal(stock, price)
                        status = strategy.get_status(stock)
                        signals_dict[stock] = signal
                        sma_dict[stock] = status['sma']
                        ratios_dict[stock] = status['price_sma_ratio']
                        triggers_dict[stock] = {'buy_below': status['buy_below'],
                                                'sell_above': status['sell_above'],
                                                'prices_collected': status['prices_collected'],
                                                'needed': sma_window}
                        print(f"  Signal: {signal}")

                        with paper_lock:
                            held = PAPER.shares(stock)
                            avg_cost = PAPER.avg_cost(stock)
                            paper_cash = PAPER.cash
                        decision = decide(signal, price, held, avg_cost, paper_cash, settings,
                                          allow_buy=stopped_out.get(stock) != today)

                        # PDT guard: don't let a same-day sell flag the account
                        # (judged on the real account's equity, as Robinhood would)
                        if decision.action == 'SELL':
                            allowed, pdt_message = pdt_guard.sell_allowed(stock, equity, today)
                            if not allowed:
                                print(f"  ⚠️ {pdt_message}")
                                decision.action, decision.reason = None, pdt_message

                        decisions_dict[stock] = decision.reason

                        if decision.action == 'BUY':
                            try:
                                with paper_lock:
                                    PAPER.buy(stock, decision.shares, decision.limit)
                            except InsufficientFunds as e:
                                print(f"  Skipped buy: {e}")
                                decisions_dict[stock] = 'Not enough paper cash'
                                continue
                            print(f"🟢 BUY: {stock} - {decision.shares} shares @ ${decision.limit} ({decision.reason})")
                            add_trade_log(stock, 'BUY', decision.shares, decision.limit)
                            STORE.record_trade(now_et, stock, 'BUY', decision.shares, decision.limit,
                                               decision.reason, TRADING_MODE)
                            pdt_guard.record_buy(stock, today)
                            _save_pdt_state(pdt_guard)

                            # ============================================
                            # LIVE TRADING IS DISABLED (paper mode).
                            # Before enabling, backtest the strategy
                            # (python -m tradingbot.backtest --help).
                            # ============================================
                            # rh.orders.order_buy_limit(
                            #     symbol=stock,
                            #     quantity=decision.shares,
                            #     limitPrice=decision.limit,
                            #     timeInForce='gfd'
                            # )

                        elif decision.action == 'SELL':
                            with paper_lock:
                                pnl, sold_avg = PAPER.sell(stock, decision.shares, decision.limit)
                            print(f"🔴 SELL: {stock} - {decision.shares} shares @ ${decision.limit} "
                                  f"({decision.reason}) P/L ${pnl:+,.2f}")
                            add_trade_log(stock, 'SELL', decision.shares, decision.limit)
                            STORE.record_trade(now_et, stock, 'SELL', decision.shares, decision.limit,
                                               decision.reason, TRADING_MODE, pnl=pnl, avg_cost=sold_avg)
                            pdt_guard.record_sell(stock, today)
                            _save_pdt_state(pdt_guard)
                            if decision.reason.startswith('Stop-loss'):
                                stopped_out[stock] = today

                            # LIVE TRADING IS DISABLED (paper mode).
                            # rh.orders.order_sell_limit(
                            #     symbol=stock,
                            #     quantity=decision.shares,
                            #     limitPrice=decision.limit,
                            #     timeInForce='gfd'
                            # )

                        elif held > 0:
                            print(f"  Holding {held} paper shares")

                        print(f"  SMA: ${status['sma']:.2f}, Ratio: {status['price_sma_ratio']:.4f}")

                    except Exception as e:
                        print(f"Error processing {stock}: {e}")
                        continue

                # --------------------------------------------------------
                # Save an equity snapshot (at most one a minute) and
                # update the dashboard
                # --------------------------------------------------------
                with paper_lock:
                    paper_summary = PAPER.summary(price_dict)
                STORE.record_equity(now_et, paper_summary['equity'], paper_summary['cash'], TRADING_MODE)

                update_bot_state(
                    holdings=holdings,
                    prices=price_dict,
                    signals=signals_dict,
                    sma_values=sma_dict,
                    ratios=ratios_dict,
                    cash=cash,
                    equity=equity
                )
                with state_lock:
                    bot_state['triggers'] = triggers_dict
                    bot_state['decisions'] = decisions_dict
                    bot_state['paper'] = paper_summary
                    bot_state['pdt'] = {'day_trades_in_window': pdt_guard.day_trades_in_window(today),
                                        'limit': 3, 'applies': pdt_guard.enabled and equity < 25_000}
                    bot_state['last_tick'] = now_et.isoformat(timespec='seconds')

                strategy.increment_runtime()
            
            except Exception as e:
                print(f"Error in iteration: {e}")
                import traceback
                traceback.print_exc()
            
            # --------------------------------------------------------
            # Wait for next check interval
            # --------------------------------------------------------
            print(f"\nWaiting {check_interval} seconds...")
            for _ in range(check_interval):
                if stop_bot_event.is_set():
                    break
                time.sleep(1)
    
    except Exception as e:
        print(f"Bot error: {e}")
        import traceback
        traceback.print_exc()
    
    finally:
        print("\n" + "=" * 60)
        print("TRADING BOT STOPPED")
        print("=" * 60)
        with state_lock:
            bot_state['running'] = False


# ============================================================================
# HTML TEMPLATES - Embedded HTML/CSS/JavaScript for the web dashboard
# ============================================================================

# Main dashboard page HTML
# This is a complete single-page app with:
# - Portfolio summary cards (equity, cash, positions)
# - Holdings table with signals and SMA data
# - Options positions table
# - Trade log
# - Start/Stop/Refresh controls
DASHBOARD_HTML = '''
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, user-scalable=no">
    <title>Trading Bot Dashboard</title>
    
    <!-- PWA Meta Tags -->
    <meta name="theme-color" content="#00d4ff">
    <meta name="apple-mobile-web-app-capable" content="yes">
    <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
    <meta name="apple-mobile-web-app-title" content="TradingBot">
    <link rel="manifest" href="/manifest.json">
    <link rel="apple-touch-icon" href="/icon-192.png">
    
    <style>
        /* ============================================================
           CSS STYLES - Dark theme with gradient background
           ============================================================ */
        
        /* Reset default margins/padding */
        * { margin: 0; padding: 0; box-sizing: border-box; }
        
        /* Body - dark gradient background */
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, sans-serif;
            background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
            color: #e0e0e0;
            min-height: 100vh;
            padding: 20px;
        }
        
        /* Main container - centers content */
        .container { max-width: 1400px; margin: 0 auto; }
        
        /* Header - flexbox layout for title and controls */
        header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 30px;
            flex-wrap: wrap;
            gap: 15px;
        }
        
        /* Title with gradient text effect */
        h1 {
            font-size: 2rem;
            background: linear-gradient(90deg, #00d4ff, #00ff88);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }
        
        /* Status badge (RUNNING/STOPPED) */
        .status-badge {
            padding: 8px 20px;
            border-radius: 20px;
            font-weight: 600;
            font-size: 0.9rem;
        }
        .status-running { background: #00c853; color: #000; }
        .status-stopped { background: #ff5252; color: #fff; }
        .status-halted { background: #ff9100; color: #000; }
        
        /* Trading mode badge (PAPER / LIVE) */
        .mode-badge { padding: 8px 14px; border-radius: 20px; font-weight: 700; font-size: 0.8rem; letter-spacing: 0.05em; }
        .mode-paper { background: #1e3a5f; color: #7cc4ff; border: 1px solid #2f6aa3; }
        .mode-live { background: #5f1e1e; color: #ffb3b3; border: 1px solid #a32f2f; }
        
        /* Market status line and halt banner */
        .market-line { display: flex; flex-wrap: wrap; gap: 8px 18px; align-items: center;
                       margin: -10px 0 20px; color: #9aa0b4; font-size: 0.9rem; }
        .market-dot { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 6px; }
        .market-dot.open { background: #00c853; }
        .market-dot.closed { background: #6b6f80; }
        .halt-banner { display: none; background: #3d2400; border: 1px solid #ff9100; color: #ffd8a8;
                       padding: 14px 18px; border-radius: 12px; margin-bottom: 20px; }
        .halt-banner strong { color: #ffb74d; }
        .halt-banner .btn { margin-left: 12px; padding: 6px 14px; }
        .btn-nav { background: #2d2d44; color: #e0e0e0; text-decoration: none; display: inline-block; }
        .btn-nav:hover { background: #3d3d5c; transform: translateY(-2px); }
        .btn-kill { background: #3a1010; color: #ff8a80; border: 1px solid #ff5252; }
        .btn-kill:hover { background: #ff5252; color: #fff; }
        .btn-resume { background: #ff9100; color: #000; }
        .signal-hint { display: block; font-size: 0.75rem; color: #8a8fa3; font-weight: 400; margin-top: 2px; }
        
        /* Control buttons container */
        .controls { display: flex; gap: 10px; flex-wrap: wrap; }
        
        /* Button base styles */
        .btn {
            padding: 10px 25px;
            border: none;
            border-radius: 8px;
            font-size: 0.95rem;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.3s ease;
        }
        
        /* Button variants */
        .btn-start { background: #00c853; color: #000; }
        .btn-start:hover { background: #00e676; transform: translateY(-2px); }
        .btn-stop { background: #ff5252; color: #fff; }
        .btn-stop:hover { background: #ff1744; transform: translateY(-2px); }
        .btn-refresh { background: #2196f3; color: #fff; }
        .btn-refresh:hover { background: #42a5f5; transform: translateY(-2px); }
        .btn-settings { background: #9c27b0; color: #fff; }
        .btn-settings:hover { background: #ab47bc; transform: translateY(-2px); }
        .btn-logout { background: rgba(255,255,255,0.1); color: #888; padding: 8px 12px; }
        .btn-logout:hover { background: rgba(255,82,82,0.2); color: #ff5252; }
        .btn:disabled { opacity: 0.5; cursor: not-allowed; transform: none; }
        
        /* Grid layout for cards */
        .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 20px; margin-bottom: 20px; }
        
        /* Card component - glass morphism effect */
        .card {
            background: rgba(255, 255, 255, 0.05);
            border-radius: 16px;
            padding: 20px;
            backdrop-filter: blur(10px);
            border: 1px solid rgba(255, 255, 255, 0.1);
        }
        .card h2 {
            font-size: 1.1rem;
            color: #888;
            margin-bottom: 15px;
            text-transform: uppercase;
            letter-spacing: 1px;
        }
        
        /* Big numbers for summary cards */
        .big-number {
            font-size: 2.5rem;
            font-weight: 700;
            color: #00d4ff;
        }
        .sub-text { color: #666; font-size: 0.9rem; margin-top: 5px; }
        
        /* Full width card */
        .full-width { grid-column: 1 / -1; }
        
        /* Table styles */
        table { width: 100%; border-collapse: collapse; }
        th, td {
            padding: 12px 15px;
            text-align: left;
            border-bottom: 1px solid rgba(255, 255, 255, 0.1);
        }
        th { color: #888; font-weight: 600; font-size: 0.85rem; text-transform: uppercase; }
        tr:hover { background: rgba(255, 255, 255, 0.05); }
        
        /* Signal colors */
        .signal-buy { color: #00c853; font-weight: 600; }
        .signal-sell { color: #ff5252; font-weight: 600; }
        .signal-hold { color: #ffd600; font-weight: 600; }
        .signal-wait { color: #888; }
        
        /* Positive/negative colors for P/L */
        .positive { color: #00c853; }
        .negative { color: #ff5252; }
        
        /* Trade log styles */
        .trade-log { max-height: 300px; overflow-y: auto; }
        .log-entry {
            padding: 10px;
            border-bottom: 1px solid rgba(255, 255, 255, 0.05);
            display: flex;
            justify-content: space-between;
            align-items: center;
        }
        .log-buy { border-left: 3px solid #00c853; }
        .log-sell { border-left: 3px solid #ff5252; }
        
        /* Last update timestamp */
        .last-update { color: #666; font-size: 0.85rem; margin-top: 20px; text-align: center; }
        
        /* Loading animation */
        @keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.5; } }
        .loading { animation: pulse 1.5s infinite; }
        
        /* Empty state message */
        .empty-state { text-align: center; padding: 40px; color: #666; }
    </style>
</head>
<body>
    <div class="container">
        <!-- Header with title and controls -->
        <header>
            <h1>🤖 Trading Bot Dashboard</h1>
            <div class="controls">
                <!-- PAPER = orders are simulated and logged only; LIVE = real orders -->
                <span id="modeBadge" class="mode-badge mode-paper" title="Orders are simulated and logged only. No real trades are placed.">PAPER</span>
                <!-- Status badge shows RUNNING, STOPPED or HALTED -->
                <span id="statusBadge" class="status-badge status-stopped">STOPPED</span>
                <!-- Control buttons -->
                <button id="startBtn" class="btn btn-start" onclick="startBot()">▶ Start</button>
                <button id="stopBtn" class="btn btn-stop" onclick="stopBot()" disabled>■ Stop</button>
                <button class="btn btn-refresh" onclick="refreshData()">↻ Refresh</button>
                <button id="killBtn" class="btn btn-kill" onclick="killSwitch()" title="Stop the bot and keep it stopped, even after restarts, until you resume">⛔ Kill switch</button>
                <a href="/journal" class="btn btn-nav" title="Every trade with the reason it was made">📒 Journal</a>
                <a href="/performance" class="btn btn-nav" title="Equity curve, win rate, daily P/L">📈 Performance</a>
                <a href="/settings" class="btn btn-settings">⚙ Settings</a>
                <button class="btn btn-logout" onclick="logout()" title="Logout">🚪</button>
            </div>
        </header>
        
        <!-- Market status, PDT counter and last bot tick -->
        <div class="market-line">
            <span><span id="marketDot" class="market-dot closed"></span><span id="marketText">Market status loading…</span></span>
            <span id="pdtText"></span>
            <span id="tickText"></span>
        </div>
        
        <!-- Shown when trading is halted (kill switch or daily loss limit) -->
        <div id="haltBanner" class="halt-banner">
            <strong>⛔ Trading halted.</strong> <span id="haltReason"></span>
            <button class="btn btn-resume" onclick="resumeTrading()">Resume</button>
        </div>
        
        <!-- Summary cards row -->
        <div class="grid">
            <div class="card">
                <h2>💰 Portfolio Value</h2>
                <div class="big-number" id="equity">$0.00</div>
                <div class="sub-text">Total Equity</div>
            </div>
            <div class="card">
                <h2>💵 Available Cash</h2>
                <div class="big-number" id="cash">$0.00</div>
                <div class="sub-text">Ready to Trade</div>
            </div>
            <div class="card">
                <h2>📊 Positions</h2>
                <div class="big-number" id="positionCount">0</div>
                <div class="sub-text">Active Holdings</div>
            </div>
            <div class="card">
                <h2>🧪 Paper Portfolio</h2>
                <div class="big-number" id="paperEquity">–</div>
                <div class="sub-text" id="paperSub">Starts when the bot first runs</div>
            </div>
        </div>
        
        <!-- Holdings table -->
        <div class="grid">
            <div class="card full-width">
                <h2>📈 Stock Holdings</h2>
                <div id="holdingsTable">
                    <div class="empty-state">Click "Refresh" to load data</div>
                </div>
            </div>
        </div>
        
        <!-- Options table -->
        <div class="grid">
            <div class="card full-width">
                <h2>📋 Options Positions</h2>
                <div id="optionsTable">
                    <div class="empty-state">No options positions</div>
                </div>
            </div>
        </div>
        
        <!-- Trade log -->
        <div class="grid">
            <div class="card">
                <h2>📜 Trade Log</h2>
                <div id="tradeLog" class="trade-log">
                    <div class="empty-state">No trades yet</div>
                </div>
            </div>
        </div>
        
        <!-- Last update timestamp -->
        <div class="last-update">Last updated: <span id="lastUpdate">Never</span></div>
    </div>
    
    <script>
        /* ============================================================
           JAVASCRIPT - Dashboard functionality
           ============================================================ */
        
        // Auto-refresh settings
        let autoRefresh = true;
        let refreshInterval = 30000;  // 30 seconds
        
        /**
         * Format a number as currency (e.g., $1,234.56)
         */
        function formatMoney(value) {
            return '$' + parseFloat(value || 0).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
        }
        
        /**
         * Format a number as percentage with sign (e.g., +5.23%)
         */
        function formatPercent(value) {
            const num = parseFloat(value || 0);
            const sign = num >= 0 ? '+' : '';
            return sign + num.toFixed(2) + '%';
        }
        
        /**
         * Get CSS class for a trading signal
         */
        function getSignalClass(signal) {
            if (!signal) return 'signal-wait';
            switch(signal.toUpperCase()) {
                case 'BUY': return 'signal-buy';
                case 'SELL': return 'signal-sell';
                case 'HOLD': return 'signal-hold';
                default: return 'signal-wait';
            }
        }
        
        /**
         * Fetch current bot status from server
         */
        async function fetchStatus() {
            try {
                const response = await fetch('/api/status');
                const data = await response.json();
                updateDashboard(data);
            } catch (e) {
                console.error('Error fetching status:', e);
            }
        }
        
        /**
         * Update all dashboard elements with new data
         */
        function updateDashboard(data) {
            // Update status badge and button states
            const badge = document.getElementById('statusBadge');
            const startBtn = document.getElementById('startBtn');
            const stopBtn = document.getElementById('stopBtn');
            
            if (data.running) {
                badge.textContent = 'RUNNING';
                badge.className = 'status-badge status-running';
                startBtn.disabled = true;
                stopBtn.disabled = false;
            } else if (data.halted) {
                badge.textContent = 'HALTED';
                badge.className = 'status-badge status-halted';
                startBtn.disabled = true;
                stopBtn.disabled = true;
            } else {
                badge.textContent = 'STOPPED';
                badge.className = 'status-badge status-stopped';
                startBtn.disabled = false;
                stopBtn.disabled = true;
            }
            
            updateMarketLine(data);
            updatePaperCard(data.paper);
            
            // Update summary cards
            document.getElementById('equity').textContent = formatMoney(data.equity);
            document.getElementById('cash').textContent = formatMoney(data.cash);
            
            // Count active positions (stocks + options)
            let posCount = 0;
            if (data.holdings_info) {
                posCount = Object.values(data.holdings_info).filter(h => h.quantity > 0).length;
            }
            posCount += (data.options || []).length;
            document.getElementById('positionCount').textContent = posCount;
            
            // Update tables
            updateHoldingsTable(data);
            updateOptionsTable(data.options || []);
            updateTradeLog(data.trade_log || []);
            
            // Update timestamp
            document.getElementById('lastUpdate').textContent = data.last_update || 'Never';
        }
        
        /**
         * Mode badge, market status, PDT counter, last tick and halt banner
         */
        function updateMarketLine(data) {
            const mode = document.getElementById('modeBadge');
            const live = data.mode === 'LIVE';
            mode.textContent = live ? 'LIVE' : 'PAPER';
            mode.className = 'mode-badge ' + (live ? 'mode-live' : 'mode-paper');
            mode.title = live ? 'Real orders are being placed with Robinhood.'
                              : 'Orders are simulated and logged only. No real trades are placed.';
            
            const m = data.market || {};
            document.getElementById('marketDot').className = 'market-dot ' + (m.open ? 'open' : 'closed');
            let text;
            if (m.open) {
                const closes = m.closes_at ? new Date(m.closes_at).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'}) : '';
                text = 'Market open' + (closes ? ' · bot stops at ' + closes : '') + (m.early_close ? ' (early close)' : '');
            } else {
                text = 'Market closed · ' + (m.reason || '') + (m.next_open_label ? ' · next window ' + m.next_open_label : '');
            }
            document.getElementById('marketText').textContent = text;
            
            const pdt = data.pdt;
            document.getElementById('pdtText').textContent = (pdt && pdt.applies)
                ? `Day trades: ${pdt.day_trades_in_window}/${pdt.limit} in 5 days` : '';
            document.getElementById('tickText').textContent = data.last_tick
                ? 'Last bot check: ' + new Date(data.last_tick).toLocaleTimeString() : '';
            
            const banner = document.getElementById('haltBanner');
            if (data.halted) {
                document.getElementById('haltReason').textContent =
                    `${data.halted.reason} (${new Date(data.halted.at).toLocaleString()})`;
                banner.style.display = 'block';
            } else {
                banner.style.display = 'none';
            }
            document.getElementById('killBtn').disabled = !!data.halted;
        }
        
        /**
         * Simulated portfolio the bot trades in PAPER mode
         */
        function updatePaperCard(paper) {
            const big = document.getElementById('paperEquity');
            const sub = document.getElementById('paperSub');
            if (!paper || !paper.initialized) {
                big.textContent = '–';
                sub.textContent = 'Starts when the bot first runs';
                return;
            }
            big.textContent = formatMoney(paper.equity);
            const held = Object.entries(paper.positions || {}).map(([s, p]) => `${s} ×${p.shares}`).join(', ');
            const ret = (paper.return_pct * 100).toFixed(2) + '%';
            sub.innerHTML = `<span class="${paper.pnl >= 0 ? 'positive' : 'negative'}">${paper.pnl >= 0 ? '+' : ''}${escapeHtml(ret)}</span>`
                + ` · cash ${escapeHtml(formatMoney(paper.cash))}` + (held ? ` · ${escapeHtml(held)}` : '');
        }
        
        /**
         * Plain-language explanation of what would trigger the next trade
         */
        function signalHint(data, stock) {
            const t = (data.triggers || {})[stock];
            const reason = (data.decisions || {})[stock];
            if (!t) return '';
            if (t.prices_collected < t.needed) {
                return `Collecting prices ${t.prices_collected}/${t.needed}`;
            }
            // In paper mode the bot's position is the simulated one, not the real account's
            const held = data.mode === 'PAPER'
                ? !!((data.paper || {}).positions || {})[stock]
                : ((data.holdings_info || {})[stock] || {}).quantity > 0;
            let hint = held ? `Sells above ${formatMoney(t.sell_above)}` : `Buys below ${formatMoney(t.buy_below)}`;
            if (reason && !['Holding', 'No signal'].includes(reason)) hint += ' · ' + reason;
            return hint;
        }
        
        /**
         * Render the holdings table
         */
        function updateHoldingsTable(data) {
            const container = document.getElementById('holdingsTable');
            const holdings = data.holdings_info || {};
            
            // Show stocks that either have holdings or are configured to monitor
            const stocks = Object.keys(holdings).filter(s => holdings[s].quantity > 0 || holdings[s].configured);
            
            if (stocks.length === 0) {
                container.innerHTML = '<div class="empty-state">No holdings</div>';
                return;
            }
            
            // Build table HTML
            let html = `<table>
                <thead>
                    <tr>
                        <th>Symbol</th>
                        <th>Shares</th>
                        <th>Avg Price</th>
                        <th>Current</th>
                        <th>Equity</th>
                        <th>P/L %</th>
                        <th>Signal</th>
                        <th>SMA</th>
                        <th>Ratio</th>
                    </tr>
                </thead>
                <tbody>`;
            
            stocks.forEach(stock => {
                const info = holdings[stock] || {};
                const price = data.prices ? data.prices[stock] : 0;
                const signal = data.signals ? data.signals[stock] : '';
                const sma = data.sma_values ? data.sma_values[stock] : 0;
                const ratio = data.ratios ? data.ratios[stock] : 1;
                const pctClass = info.percent_change >= 0 ? 'positive' : 'negative';
                
                html += `<tr>
                    <td><strong>${stock}</strong></td>
                    <td>${info.quantity || 0}</td>
                    <td>${formatMoney(info.avg_price)}</td>
                    <td>${formatMoney(price)}</td>
                    <td>${formatMoney(info.equity)}</td>
                    <td class="${pctClass}">${formatPercent(info.percent_change)}</td>
                    <td class="${getSignalClass(signal)}">${signal || '-'}<span class="signal-hint">${escapeHtml(signalHint(data, stock))}</span></td>
                    <td>${sma ? formatMoney(sma) : '-'}</td>
                    <td>${ratio ? ratio.toFixed(4) : '-'}</td>
                </tr>`;
            });
            
            html += '</tbody></table>';
            container.innerHTML = html;
        }
        
        /**
         * Render the options table
         */
        function updateOptionsTable(options) {
            const container = document.getElementById('optionsTable');
            
            if (!options || options.length === 0) {
                container.innerHTML = '<div class="empty-state">No options positions</div>';
                return;
            }
            
            let html = `<table>
                <thead>
                    <tr>
                        <th>Symbol</th>
                        <th>Type</th>
                        <th>Strike</th>
                        <th>Expiration</th>
                        <th>Qty</th>
                        <th>Avg Price</th>
                        <th>Current</th>
                        <th>Value</th>
                        <th>P/L %</th>
                    </tr>
                </thead>
                <tbody>`;
            
            options.forEach(opt => {
                const pctClass = opt.percent_change >= 0 ? 'positive' : 'negative';
                const typeClass = opt.type === 'CALL' ? 'signal-buy' : 'signal-sell';
                
                html += `<tr>
                    <td><strong>${opt.symbol}</strong></td>
                    <td class="${typeClass}">${opt.type}</td>
                    <td>${formatMoney(opt.strike)}</td>
                    <td>${opt.expiration}</td>
                    <td>${opt.quantity}</td>
                    <td>${formatMoney(opt.avg_price)}</td>
                    <td>${formatMoney(opt.current_price)}</td>
                    <td>${formatMoney(opt.equity)}</td>
                    <td class="${pctClass}">${formatPercent(opt.percent_change)}</td>
                </tr>`;
            });
            
            html += '</tbody></table>';
            container.innerHTML = html;
        }
        
        /**
         * Render the trade log
         */
        function updateTradeLog(logs) {
            const container = document.getElementById('tradeLog');
            
            if (!logs || logs.length === 0) {
                container.innerHTML = '<div class="empty-state">No trades yet</div>';
                return;
            }
            
            let html = '';
            logs.forEach(log => {
                const logClass = log.action === 'BUY' ? 'log-buy' : 'log-sell';
                html += `<div class="log-entry ${logClass}">
                    <span><strong>${log.stock}</strong> ${log.action} ${log.shares} @ ${formatMoney(log.price)}</span>
                    <span style="color: #666">${log.time}</span>
                </div>`;
            });
            
            container.innerHTML = html;
        }
        
        /**
         * Start the trading bot
         */
        async function startBot() {
            try {
                const response = await fetch('/api/bot/start', { method: 'POST' });
                const data = await response.json();
                if (data.success) {
                    fetchStatus();  // Refresh dashboard
                } else {
                    alert(data.message || 'Failed to start bot');
                }
            } catch (e) {
                console.error('Error starting bot:', e);
                alert('Error starting bot');
            }
        }
        
        /**
         * Stop the trading bot
         */
        async function killSwitch() {
            if (!confirm('Kill switch: stop the bot and keep it stopped, even after restarts, until you press Resume?')) return;
            try {
                const response = await fetch('/api/bot/halt', { method: 'POST' });
                const data = await response.json();
                if (!data.success) alert(data.message || 'Failed to halt trading');
                setTimeout(fetchStatus, 1000);
            } catch (e) {
                alert('Error halting trading');
            }
        }
        
        async function resumeTrading() {
            if (!confirm('Clear the halt? The bot stays stopped until you press Start.')) return;
            try {
                const response = await fetch('/api/bot/resume', { method: 'POST' });
                const data = await response.json();
                if (!data.success) alert(data.message || 'Failed to resume');
                fetchStatus();
            } catch (e) {
                alert('Error resuming');
            }
        }
        
        function escapeHtml(text) {
            return String(text).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
        }
        
        async function stopBot() {
            try {
                const response = await fetch('/api/bot/stop', { method: 'POST' });
                const data = await response.json();
                if (data.success) {
                    setTimeout(fetchStatus, 1000);  // Refresh after 1 second
                } else {
                    alert(data.message || 'Failed to stop bot');
                }
            } catch (e) {
                console.error('Error stopping bot:', e);
                alert('Error stopping bot');
            }
        }
        
        /**
         * Manually refresh data from Robinhood
         */
        async function refreshData() {
            const btn = document.querySelector('.btn-refresh');
            btn.textContent = '↻ Loading...';
            btn.disabled = true;
            
            try {
                const response = await fetch('/api/refresh');
                const data = await response.json();
                
                if (response.status === 401 && data.needs_auth) {
                    // Show auth required message
                    showMfaError(data.error);
                } else if (data.success === false) {
                    console.error('Refresh failed:', data.error);
                } else {
                    // Success - update dashboard
                    await fetchStatus();
                    hideMfaError();
                }
            } catch (e) {
                console.error('Error refreshing:', e);
            } finally {
                btn.textContent = '↻ Refresh';
                btn.disabled = false;
            }
        }
        
        /**
         * Show MFA required error banner
         */
        function showMfaError(message) {
            let banner = document.getElementById('mfaBanner');
            if (!banner) {
                banner = document.createElement('div');
                banner.id = 'mfaBanner';
                banner.style.cssText = 'background: linear-gradient(90deg, #ff6b35, #f7c59f); color: #000; padding: 20px; border-radius: 12px; margin-bottom: 20px; text-align: center;';
                banner.innerHTML = `
                    <h3 style="margin: 0 0 10px 0;">🔐 Robinhood Connection Required</h3>
                    <p style="margin: 0 0 15px 0;">You need to authenticate with Robinhood to view your portfolio.</p>
                    <a href="/auth-robinhood" style="display: inline-block; background: #000; color: #fff; padding: 12px 24px; border-radius: 8px; text-decoration: none; font-weight: 600;">
                        📱 Connect Robinhood
                    </a>
                    <p style="margin: 15px 0 0 0; font-size: 0.85em; opacity: 0.8;">
                        You'll approve the login on your phone - no codes needed!
                    </p>
                `;
                document.querySelector('.container').insertBefore(banner, document.querySelector('.grid'));
            }
        }
        
        /**
         * Hide MFA error banner
         */
        function hideMfaError() {
            const banner = document.getElementById('mfaBanner');
            if (banner) banner.remove();
        }
        
        /**
         * Logout and redirect to login page
         */
        async function logout() {
            if (confirm('Are you sure you want to logout?')) {
                await fetch('/api/logout', { method: 'POST' });
                window.location.href = '/login';
            }
        }
        
        // Initial load: show local status (market, badges, paper portfolio) right away,
        // then refresh account data from Robinhood
        fetchStatus();
        refreshData();
        
        // Auto-refresh every 30 seconds
        setInterval(() => {
            if (autoRefresh) fetchStatus();
        }, refreshInterval);
        
        // Register Service Worker for PWA
        if ('serviceWorker' in navigator) {
            navigator.serviceWorker.register('/sw.js')
                .then(reg => console.log('Service Worker registered'))
                .catch(err => console.log('Service Worker registration failed:', err));
        }
        
        // Track if we're navigating within the app (not closing)
        let isNavigating = false;
        
        // Mark internal links as navigation (not closing)
        document.querySelectorAll('a').forEach(link => {
            link.addEventListener('click', () => { isNavigating = true; });
        });
        
        // Shutdown server when page is closed (but not when navigating)
        window.addEventListener('beforeunload', function() {
            if (!isNavigating) {
                // Use sendBeacon for reliable delivery during page unload
                navigator.sendBeacon('/api/shutdown', '');
            }
        });
    </script>
</body>
</html>
'''

# Settings page HTML
# Allows user to configure:
# - Preset selection and management
# - Which stocks to monitor
# - Trading parameters (buffer, SMA window, etc.)
# - Timing settings (check interval)
SETTINGS_HTML = '''
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Bot Settings</title>
    <style>
        /* Same base styles as dashboard */
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
            color: #e0e0e0;
            min-height: 100vh;
            padding: 20px;
        }
        .container { max-width: 900px; margin: 0 auto; }
        header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 20px;
            flex-wrap: wrap;
            gap: 10px;
        }
        h1 {
            font-size: 2rem;
            background: linear-gradient(90deg, #9c27b0, #e91e63);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }
        .header-buttons {
            display: flex;
            gap: 10px;
        }
        .btn {
            padding: 10px 25px;
            border: none;
            border-radius: 8px;
            font-size: 0.95rem;
            font-weight: 600;
            cursor: pointer;
            text-decoration: none;
            transition: all 0.3s ease;
            display: inline-flex;
            align-items: center;
            gap: 5px;
        }
        .btn-back { background: #455a64; color: #fff; }
        .btn-back:hover { background: #607d8b; }
        .btn-save { background: #00c853; color: #000; }
        .btn-save:hover { background: #00e676; }
        .btn-small {
            padding: 6px 12px;
            font-size: 0.85rem;
        }
        .btn-danger { background: #ff5252; color: #fff; }
        .btn-danger:hover { background: #ff1744; }
        .btn-secondary { background: rgba(255,255,255,0.1); color: #fff; border: 1px solid rgba(255,255,255,0.2); }
        .btn-secondary:hover { background: rgba(255,255,255,0.2); }
        .btn-primary { background: #2196f3; color: #fff; }
        .btn-primary:hover { background: #42a5f5; }
        
        /* Preset bar */
        .preset-bar {
            background: rgba(255, 255, 255, 0.05);
            border-radius: 16px;
            padding: 20px;
            margin-bottom: 20px;
            border: 1px solid rgba(255, 255, 255, 0.1);
        }
        .preset-bar h2 {
            font-size: 1rem;
            color: #00d4ff;
            margin-bottom: 15px;
            display: flex;
            align-items: center;
            gap: 10px;
        }
        .preset-section {
            margin-bottom: 15px;
        }
        .preset-section-title {
            font-size: 0.8rem;
            color: #888;
            text-transform: uppercase;
            letter-spacing: 1px;
            margin-bottom: 10px;
        }
        .preset-grid {
            display: flex;
            flex-wrap: wrap;
            gap: 10px;
        }
        .preset-chip {
            padding: 8px 16px;
            border-radius: 20px;
            font-size: 0.9rem;
            cursor: pointer;
            transition: all 0.2s ease;
            border: 2px solid transparent;
            display: flex;
            align-items: center;
            gap: 8px;
        }
        .preset-chip:hover {
            transform: translateY(-2px);
        }
        .preset-chip.active {
            border-color: #00ff88;
            box-shadow: 0 0 10px rgba(0, 255, 136, 0.3);
        }
        .preset-chip .delete-btn {
            background: rgba(255,255,255,0.2);
            border: none;
            color: #fff;
            width: 18px;
            height: 18px;
            border-radius: 50%;
            cursor: pointer;
            font-size: 12px;
            display: flex;
            align-items: center;
            justify-content: center;
            opacity: 0.7;
        }
        .preset-chip .delete-btn:hover {
            background: #ff5252;
            opacity: 1;
        }
        
        /* Preset colors */
        .preset-bullish { background: rgba(0, 200, 83, 0.2); color: #00c853; }
        .preset-bearish { background: rgba(255, 82, 82, 0.2); color: #ff5252; }
        .preset-volatile { background: rgba(255, 152, 0, 0.2); color: #ff9800; }
        .preset-stagnant { background: rgba(156, 39, 176, 0.2); color: #9c27b0; }
        .preset-recovery { background: rgba(33, 150, 243, 0.2); color: #2196f3; }
        .preset-correction { background: rgba(0, 188, 212, 0.2); color: #00bcd4; }
        .preset-custom { background: rgba(255, 255, 255, 0.1); color: #e0e0e0; }
        
        /* New preset form */
        .new-preset-form {
            display: flex;
            gap: 10px;
            margin-top: 15px;
            padding-top: 15px;
            border-top: 1px solid rgba(255,255,255,0.1);
        }
        .new-preset-form input {
            flex: 1;
            padding: 10px 15px;
            border: 1px solid rgba(255, 255, 255, 0.2);
            border-radius: 8px;
            background: rgba(0, 0, 0, 0.3);
            color: #fff;
            font-size: 0.9rem;
        }
        .new-preset-form input:focus {
            outline: none;
            border-color: #00d4ff;
        }
        
        /* Card styles for form sections */
        .card {
            background: rgba(255, 255, 255, 0.05);
            border-radius: 16px;
            padding: 25px;
            margin-bottom: 20px;
            backdrop-filter: blur(10px);
            border: 1px solid rgba(255, 255, 255, 0.1);
        }
        .card h2 {
            font-size: 1.2rem;
            color: #00d4ff;
            margin-bottom: 20px;
            display: flex;
            align-items: center;
            gap: 10px;
        }
        .card-description {
            color: #888;
            font-size: 0.9rem;
            margin-bottom: 20px;
            line-height: 1.5;
        }
        
        /* Form styles */
        .form-group { margin-bottom: 25px; }
        .form-group:last-child { margin-bottom: 0; }
        label {
            display: block;
            margin-bottom: 8px;
            color: #e0e0e0;
            font-size: 0.95rem;
            font-weight: 500;
        }
        input[type="text"], input[type="number"] {
            width: 100%;
            padding: 12px 15px;
            border: 1px solid rgba(255, 255, 255, 0.2);
            border-radius: 8px;
            background: rgba(0, 0, 0, 0.3);
            color: #fff;
            font-size: 1rem;
        }
        input:focus {
            outline: none;
            border-color: #00d4ff;
        }
        
        /* Enhanced help text */
        .help-text {
            font-size: 0.85rem;
            color: #888;
            margin-top: 8px;
            line-height: 1.5;
        }
        .help-details {
            background: rgba(0, 0, 0, 0.2);
            border-radius: 8px;
            padding: 12px 15px;
            margin-top: 10px;
            border-left: 3px solid #00d4ff;
        }
        .help-details strong {
            color: #00d4ff;
        }
        .help-example {
            background: rgba(0, 212, 255, 0.1);
            padding: 8px 12px;
            border-radius: 4px;
            margin-top: 8px;
            font-family: monospace;
            font-size: 0.85rem;
            color: #00d4ff;
        }
        .help-warning {
            background: rgba(255, 152, 0, 0.1);
            border-left-color: #ff9800;
            color: #ffb74d;
        }
        .help-tip {
            background: rgba(0, 200, 83, 0.1);
            border-left-color: #00c853;
        }
        
        /* Collapsible details */
        .details-toggle {
            color: #00d4ff;
            cursor: pointer;
            font-size: 0.85rem;
            display: inline-flex;
            align-items: center;
            gap: 5px;
            margin-top: 5px;
        }
        .details-toggle:hover {
            text-decoration: underline;
        }
        .details-content {
            display: none;
            margin-top: 10px;
        }
        .details-content.show {
            display: block;
        }
        
        /* Range indicator */
        .range-indicator {
            display: flex;
            justify-content: space-between;
            font-size: 0.75rem;
            color: #666;
            margin-top: 5px;
        }
        
        /* Input with suffix */
        .input-with-suffix {
            position: relative;
        }
        .input-with-suffix input {
            padding-right: 50px;
        }
        .input-suffix {
            position: absolute;
            right: 15px;
            top: 50%;
            transform: translateY(-50%);
            color: #666;
            font-size: 0.9rem;
        }
        
        /* Success/Error messages */
        .message {
            padding: 15px;
            border-radius: 8px;
            margin-bottom: 20px;
            display: none;
        }
        .message.success {
            background: rgba(0, 200, 83, 0.1);
            border: 1px solid rgba(0, 200, 83, 0.3);
            color: #00c853;
        }
        .message.error {
            background: rgba(255, 82, 82, 0.1);
            border: 1px solid rgba(255, 82, 82, 0.3);
            color: #ff5252;
        }
        
        /* Modal */
        .modal-overlay {
            display: none;
            position: fixed;
            top: 0;
            left: 0;
            right: 0;
            bottom: 0;
            background: rgba(0, 0, 0, 0.7);
            z-index: 1000;
            align-items: center;
            justify-content: center;
        }
        .modal-overlay.show {
            display: flex;
        }
        .modal {
            background: #1a1a2e;
            border-radius: 16px;
            padding: 30px;
            max-width: 400px;
            width: 90%;
            border: 1px solid rgba(255, 255, 255, 0.1);
        }
        .modal h3 {
            margin-bottom: 15px;
            color: #ff5252;
        }
        .modal p {
            margin-bottom: 20px;
            color: #888;
        }
        .modal-buttons {
            display: flex;
            gap: 10px;
            justify-content: flex-end;
        }
    </style>
</head>
<body>
    <div class="container">
        <header>
            <h1>⚙ Bot Settings</h1>
            <div class="header-buttons">
                <button type="button" class="btn btn-save" onclick="saveSettings()">💾 Save Settings</button>
                <a href="/" class="btn btn-back">← Dashboard</a>
            </div>
        </header>
        
        <!-- Messages -->
        <div id="successMsg" class="message success"></div>
        <div id="errorMsg" class="message error"></div>
        
        <!-- Preset Selection Bar -->
        <div class="preset-bar">
            <h2>📋 Strategy Presets</h2>
            
            <!-- Built-in Presets -->
            <div class="preset-section">
                <div class="preset-section-title">Market Condition Presets</div>
                <div class="preset-grid" id="builtinPresets">
                    <div class="preset-chip preset-bullish" onclick="loadPreset('bullish')" id="preset-bullish">
                        🚀 Bullish Growth
                    </div>
                    <div class="preset-chip preset-bearish" onclick="loadPreset('bearish')" id="preset-bearish">
                        🛡️ Bearish Defense
                    </div>
                    <div class="preset-chip preset-volatile" onclick="loadPreset('volatile')" id="preset-volatile">
                        ⚡ High Volatility
                    </div>
                    <div class="preset-chip preset-stagnant" onclick="loadPreset('stagnant')" id="preset-stagnant">
                        📊 Sideways Income
                    </div>
                    <div class="preset-chip preset-recovery" onclick="loadPreset('recovery')" id="preset-recovery">
                        📈 Market Recovery
                    </div>
                    <div class="preset-chip preset-correction" onclick="loadPreset('correction')" id="preset-correction">
                        🎯 Correction Mode
                    </div>
                </div>
            </div>
            
            <!-- Custom Presets -->
            <div class="preset-section">
                <div class="preset-section-title">Your Custom Presets</div>
                <div class="preset-grid" id="customPresets">
                    <!-- Custom presets will be loaded here -->
                    <span style="color: #666; font-size: 0.9rem;">No custom presets yet</span>
                </div>
            </div>
            
            <!-- Create New Preset -->
            <div class="new-preset-form">
                <input type="text" id="newPresetName" placeholder="Enter preset name..." maxlength="30">
                <button class="btn btn-primary btn-small" onclick="saveAsPreset()">
                    ➕ Save Current as Preset
                </button>
            </div>
        </div>
        
        <form id="settingsForm">
            <!-- Stocks configuration -->
            <div class="card">
                <h2>📊 Stocks & ETFs to Monitor</h2>
                <p class="card-description">
                    Define which securities the bot will track and trade. The bot monitors these symbols 
                    for buy/sell opportunities based on the SMA strategy.
                </p>
                <div class="form-group">
                    <label>Stock/ETF Symbols</label>
                    <input type="text" id="stocks" placeholder="QQQ, SPY, AAPL, MSFT, NVDA">
                    <div class="help-text">
                        Enter stock or ETF ticker symbols separated by commas.
                        <span class="details-toggle" onclick="toggleDetails('stocks-details')">
                            ℹ️ Learn more
                        </span>
                    </div>
                    <div id="stocks-details" class="details-content">
                        <div class="help-details">
                            <strong>What are good choices?</strong><br>
                            • <strong>ETFs</strong> (SPY, QQQ, VTI) - Lower risk, diversified exposure<br>
                            • <strong>Large-cap stocks</strong> (AAPL, MSFT) - More stable, liquid<br>
                            • <strong>Sector ETFs</strong> (XLK, XLF) - Target specific industries<br><br>
                            
                            <strong>Tips:</strong><br>
                            • Start with 3-5 symbols to keep it manageable<br>
                            • Avoid penny stocks or low-volume securities<br>
                            • Mix ETFs and stocks for diversification
                        </div>
                        <div class="help-example">
                            Example: QQQ, SPY, AAPL, MSFT, NVDA
                        </div>
                    </div>
                </div>
            </div>
            
            <!-- Trading Parameters -->
            <div class="card">
                <h2>📈 Trading Parameters</h2>
                <p class="card-description">
                    These parameters control when and how the bot makes trading decisions. 
                    Adjust these based on your risk tolerance and market conditions.
                </p>
                
                <div class="form-group">
                    <label>Trading Buffer (Price Deviation Threshold)</label>
                    <div class="input-with-suffix">
                        <input type="number" id="tradingBuffer" step="0.001" min="0.005" max="0.1" value="0.02">
                        <span class="input-suffix">ratio</span>
                    </div>
                    <div class="range-indicator">
                        <span>0.005 (0.5%) - More trades</span>
                        <span>0.1 (10%) - Fewer trades</span>
                    </div>
                    <div class="help-text">
                        How far the price must deviate from the SMA before triggering a trade signal.
                        <span class="details-toggle" onclick="toggleDetails('buffer-details')">
                            ℹ️ Detailed explanation
                        </span>
                    </div>
                    <div id="buffer-details" class="details-content">
                        <div class="help-details">
                            <strong>How it works:</strong><br>
                            The bot calculates a Simple Moving Average (SMA) of recent prices. 
                            When the current price deviates from this average by more than the buffer, 
                            it triggers a signal.<br><br>
                            
                            <strong>BUY Signal:</strong> When price &lt; SMA × (1 - buffer)<br>
                            <strong>SELL Signal:</strong> When price &gt; SMA × (1 + buffer)<br><br>
                            
                            <strong>Choosing a value:</strong><br>
                            • <strong>0.01 (1%)</strong> - Very sensitive, many trades, higher fees, good for volatile stocks<br>
                            • <strong>0.02 (2%)</strong> - Balanced, recommended starting point<br>
                            • <strong>0.03-0.05 (3-5%)</strong> - Conservative, fewer but larger moves<br>
                            • <strong>0.05+ (5%+)</strong> - Very conservative, only major swings
                        </div>
                        <div class="help-example">
                            If SMA = $100 and buffer = 0.02:<br>
                            • BUY when price drops below $98<br>
                            • SELL when price rises above $102
                        </div>
                        <div class="help-details help-warning">
                            <strong>⚠️ Warning:</strong> Lower buffers mean more trades, which increases 
                            transaction costs and potential for "whipsaws" (rapid buy/sell cycles).
                        </div>
                    </div>
                </div>
                
                <div class="form-group">
                    <label>SMA Window (Moving Average Period)</label>
                    <div class="input-with-suffix">
                        <input type="number" id="smaWindow" min="3" max="100" value="12">
                        <span class="input-suffix">periods</span>
                    </div>
                    <div class="range-indicator">
                        <span>3 - Very responsive</span>
                        <span>100 - Very smooth</span>
                    </div>
                    <div class="help-text">
                        Number of price data points used to calculate the moving average.
                        <span class="details-toggle" onclick="toggleDetails('sma-details')">
                            ℹ️ Detailed explanation
                        </span>
                    </div>
                    <div id="sma-details" class="details-content">
                        <div class="help-details">
                            <strong>What is SMA?</strong><br>
                            Simple Moving Average is the average of the last N prices. 
                            It smooths out price fluctuations to identify trends.<br><br>
                            
                            <strong>Time calculation:</strong><br>
                            Actual time period = SMA Window × Check Interval<br><br>
                            
                            <strong>Examples with 30-second check interval:</strong><br>
                            • Window of 12 = 6 minutes of price history<br>
                            • Window of 20 = 10 minutes of price history<br>
                            • Window of 60 = 30 minutes of price history<br><br>
                            
                            <strong>Choosing a value:</strong><br>
                            • <strong>5-10</strong> - Very responsive, catches quick moves, more noise<br>
                            • <strong>12-20</strong> - Balanced, good for day trading<br>
                            • <strong>20-50</strong> - Smoother, better for swing trading<br>
                            • <strong>50+</strong> - Very smooth, longer-term trends only
                        </div>
                        <div class="help-details help-tip">
                            <strong>💡 Tip:</strong> The bot needs to collect this many data points 
                            before it can calculate the SMA and generate signals. With a window of 12 
                            and 30-second intervals, this takes about 6 minutes after starting.
                        </div>
                    </div>
                </div>
                
                <div class="form-group">
                    <label>Maximum Cash Per Stock</label>
                    <div class="input-with-suffix">
                        <input type="number" id="maxCash" step="0.01" min="0.05" max="1" value="0.25">
                        <span class="input-suffix">ratio</span>
                    </div>
                    <div class="range-indicator">
                        <span>0.05 (5%) - Very diversified</span>
                        <span>1.0 (100%) - All-in</span>
                    </div>
                    <div class="help-text">
                        Maximum percentage of available cash to invest in a single stock per trade.
                        <span class="details-toggle" onclick="toggleDetails('maxcash-details')">
                            ℹ️ Detailed explanation
                        </span>
                    </div>
                    <div id="maxcash-details" class="details-content">
                        <div class="help-details">
                            <strong>Position sizing explained:</strong><br>
                            When a BUY signal triggers, the bot calculates: 
                            Available Cash × Max Cash Per Stock = Maximum investment<br><br>
                            
                            <strong>Example:</strong><br>
                            If you have $10,000 cash and max is 0.25 (25%), 
                            the bot will invest up to $2,500 in any single stock.<br><br>
                            
                            <strong>Risk management:</strong><br>
                            • <strong>0.10-0.15 (10-15%)</strong> - Conservative, well-diversified<br>
                            • <strong>0.20-0.25 (20-25%)</strong> - Moderate, balanced approach<br>
                            • <strong>0.30-0.40 (30-40%)</strong> - Aggressive, concentrated bets<br>
                            • <strong>0.50+ (50%+)</strong> - Very aggressive, high risk
                        </div>
                        <div class="help-details help-warning">
                            <strong>⚠️ Risk Warning:</strong> Higher values mean more concentrated 
                            positions. A 50% drop in one stock could significantly impact your portfolio. 
                            Most professionals recommend 5-10% per position.
                        </div>
                    </div>
                </div>
                
                <div class="form-group">
                    <label>Minimum Shares to Buy</label>
                    <div class="input-with-suffix">
                        <input type="number" id="minShares" min="1" max="100" value="1">
                        <span class="input-suffix">shares</span>
                    </div>
                    <div class="help-text">
                        Minimum number of shares required to execute a buy order.
                        <span class="details-toggle" onclick="toggleDetails('minshares-details')">
                            ℹ️ Detailed explanation
                        </span>
                    </div>
                    <div id="minshares-details" class="details-content">
                        <div class="help-details">
                            <strong>Why set a minimum?</strong><br>
                            Buying just 1 share of a $500 stock when you have $600 cash 
                            might not be worth the transaction. This setting prevents 
                            trades that are too small to be meaningful.<br><br>
                            
                            <strong>Recommendations:</strong><br>
                            • <strong>1 share</strong> - Allow all trades (good for expensive stocks like AMZN, GOOGL)<br>
                            • <strong>3-5 shares</strong> - Skip very small positions<br>
                            • <strong>10+ shares</strong> - Only meaningful positions (for cheap stocks)
                        </div>
                        <div class="help-details help-tip">
                            <strong>💡 Tip:</strong> For expensive stocks (>$200), keep this at 1. 
                            For cheaper stocks (<$50), you might want 5-10 minimum.
                        </div>
                    </div>
                </div>
            </div>
            
            <!-- Risk Management -->
            <div class="card">
                <h2>🛡 Risk Management</h2>
                <p class="card-description">
                    Safety rules applied to every trade. Set a percentage to 0 to turn that rule off.
                </p>
                
                <div class="form-group">
                    <label>Stop-Loss</label>
                    <div class="input-with-suffix">
                        <input type="number" id="stopLossPct" step="0.5" min="0" max="50" value="5">
                        <span class="input-suffix">% below avg cost</span>
                    </div>
                    <div class="help-text">
                        Sells a position once it falls this far below what you paid. After a stop-loss,
                        the bot won't buy that stock again until the next trading day.
                    </div>
                </div>
                
                <div class="form-group">
                    <label>Take-Profit</label>
                    <div class="input-with-suffix">
                        <input type="number" id="takeProfitPct" step="0.5" min="0" max="500" value="0">
                        <span class="input-suffix">% above avg cost</span>
                    </div>
                    <div class="help-text">Sells a position once it gains this much. 0 = only sell on the SMA signal.</div>
                </div>
                
                <div class="form-group">
                    <label>Daily Loss Limit</label>
                    <div class="input-with-suffix">
                        <input type="number" id="maxDailyLossPct" step="0.5" min="0" max="50" value="5">
                        <span class="input-suffix">% of equity</span>
                    </div>
                    <div class="help-text">
                        If your account drops this much from its value at the first check of the day, the bot
                        halts and stays halted (even after restarts) until you press Resume on the dashboard.
                    </div>
                </div>
                
                <div class="form-group">
                    <label>Limit Order Offset</label>
                    <div class="input-with-suffix">
                        <input type="number" id="limitOffsetPct" step="0.05" min="0" max="5" value="0.1">
                        <span class="input-suffix">%</span>
                    </div>
                    <div class="help-text">
                        How far past the current price limit orders are placed so they fill (minimum 1 cent).
                        A percentage works the same for a $10 stock and a $500 one.
                    </div>
                </div>
                
                <div class="form-group">
                    <label>
                        <input type="checkbox" id="pdtGuard" checked>
                        Pattern Day Trader guard
                    </label>
                    <div class="help-text">
                        Accounts under $25,000 are restricted for 90 days after 4 day trades in 5 trading days.
                        When on, the bot holds a position overnight rather than make that 4th day trade.
                    </div>
                </div>
            </div>
            
            <!-- Timing Settings -->
            <div class="card">
                <h2>⏱ Timing & Frequency</h2>
                <p class="card-description">
                    Control how often the bot checks prices and looks for trading opportunities.
                </p>
                
                <div class="form-group">
                    <label>Check Interval</label>
                    <div class="input-with-suffix">
                        <input type="number" id="checkInterval" min="10" max="300" value="30">
                        <span class="input-suffix">seconds</span>
                    </div>
                    <div class="range-indicator">
                        <span>10s - Very frequent</span>
                        <span>300s (5min) - Infrequent</span>
                    </div>
                    <div class="help-text">
                        How often the bot checks prices and evaluates trading signals.
                        <span class="details-toggle" onclick="toggleDetails('interval-details')">
                            ℹ️ Detailed explanation
                        </span>
                    </div>
                    <div id="interval-details" class="details-content">
                        <div class="help-details">
                            <strong>What happens each interval:</strong><br>
                            1. Fetches current prices for all monitored stocks<br>
                            2. Updates the SMA calculation<br>
                            3. Evaluates buy/sell signals<br>
                            4. Executes trades if conditions are met<br><br>
                            
                            <strong>Choosing an interval:</strong><br>
                            • <strong>10-20 seconds</strong> - Day trading, volatile markets, quick reactions<br>
                            • <strong>30 seconds</strong> - Balanced, recommended default<br>
                            • <strong>60 seconds</strong> - Less active trading, calmer markets<br>
                            • <strong>120-300 seconds</strong> - Swing trading, less monitoring
                        </div>
                        <div class="help-details help-warning">
                            <strong>⚠️ API Limits:</strong> Very low intervals (< 15 seconds) may 
                            hit Robinhood's rate limits and cause errors. 30 seconds is a safe choice.
                        </div>
                        <div class="help-details">
                            <strong>Impact on SMA:</strong><br>
                            Remember that your effective SMA time period depends on both the 
                            SMA Window and Check Interval:<br><br>
                            <code>Effective Period = SMA Window × Check Interval</code><br><br>
                            Example: Window of 12 × 30 seconds = 6 minutes of price history
                        </div>
                    </div>
                </div>
            </div>
            
            <!-- Market Hours (collapsible) -->
            <div class="card">
                <h2>🕐 Market Hours (Advanced)</h2>
                <p class="card-description">
                    The bot only trades during market hours. These are pre-configured for US markets (Eastern Time).
                    <span class="details-toggle" onclick="toggleDetails('market-hours-details')">
                        ⚙️ Show settings
                    </span>
                </p>
                <div id="market-hours-details" class="details-content">
                    <div class="form-group">
                        <label>Market Open Time</label>
                        <div style="display: flex; gap: 10px;">
                            <input type="number" id="marketOpenHour" min="0" max="23" value="9" style="width: 80px;">
                            <span style="color: #888; line-height: 42px;">:</span>
                            <input type="number" id="marketOpenMinute" min="0" max="59" value="30" style="width: 80px;">
                            <span style="color: #888; line-height: 42px;">ET</span>
                        </div>
                        <div class="help-text">Standard US market open: 9:30 AM ET</div>
                    </div>
                    <div class="form-group">
                        <label>Market Close Time</label>
                        <div style="display: flex; gap: 10px;">
                            <input type="number" id="marketCloseHour" min="0" max="23" value="15" style="width: 80px;">
                            <span style="color: #888; line-height: 42px;">:</span>
                            <input type="number" id="marketCloseMinute" min="0" max="59" value="59" style="width: 80px;">
                            <span style="color: #888; line-height: 42px;">ET</span>
                        </div>
                        <div class="help-text">
                            Bot stops before 4:00 PM to avoid end-of-day volatility. 
                            Set to 15:59 (3:59 PM) by default.
                        </div>
                    </div>
                </div>
            </div>
        </form>
    </div>
    
    <!-- Delete Confirmation Modal -->
    <div class="modal-overlay" id="deleteModal">
        <div class="modal">
            <h3>🗑️ Delete Preset</h3>
            <p>Are you sure you want to delete "<span id="deletePresetName"></span>"? This cannot be undone.</p>
            <div class="modal-buttons">
                <button class="btn btn-secondary" onclick="closeDeleteModal()">Cancel</button>
                <button class="btn btn-danger" onclick="confirmDelete()">Delete</button>
            </div>
        </div>
    </div>
    
    <script>
        // Built-in presets (same as server-side MARKET_PRESETS)
        const builtinPresets = {
            bullish: {
                name: 'Bullish Growth',
                stocks: ['QQQ', 'VGT', 'SMH', 'XLK', 'SOXX'],
                trading_buffer: 0.025,
                sma_window: 15,
                max_cash_per_stock: 0.30,
                min_shares_to_buy: 1,
                check_interval: 45
            },
            bearish: {
                name: 'Bearish Defense',
                stocks: ['SH', 'GLD', 'TLT', 'XLU', 'VPU'],
                trading_buffer: 0.015,
                sma_window: 8,
                max_cash_per_stock: 0.15,
                min_shares_to_buy: 1,
                check_interval: 20
            },
            volatile: {
                name: 'High Volatility',
                stocks: ['SPLV', 'USMV', 'VYM', 'SCHD', 'XLP'],
                trading_buffer: 0.035,
                sma_window: 10,
                max_cash_per_stock: 0.12,
                min_shares_to_buy: 1,
                check_interval: 25
            },
            stagnant: {
                name: 'Sideways Income',
                stocks: ['VYM', 'SCHD', 'HDV', 'DVY', 'JEPI'],
                trading_buffer: 0.02,
                sma_window: 12,
                max_cash_per_stock: 0.25,
                min_shares_to_buy: 1,
                check_interval: 60
            },
            recovery: {
                name: 'Market Recovery',
                stocks: ['VTI', 'SPY', 'IWM', 'XLF', 'VB'],
                trading_buffer: 0.02,
                sma_window: 12,
                max_cash_per_stock: 0.22,
                min_shares_to_buy: 1,
                check_interval: 30
            },
            correction: {
                name: 'Correction Mode',
                stocks: ['VOO', 'QQQ', 'VTI', 'SCHG', 'VUG'],
                trading_buffer: 0.018,
                sma_window: 10,
                max_cash_per_stock: 0.20,
                min_shares_to_buy: 1,
                check_interval: 25
            }
        };
        
        let customPresets = {};
        let currentSettings = {};
        let presetToDelete = null;
        
        // Toggle details visibility
        function toggleDetails(id) {
            const el = document.getElementById(id);
            el.classList.toggle('show');
        }
        
        // Show message
        function showMessage(type, text) {
            const el = document.getElementById(type + 'Msg');
            el.textContent = text;
            el.style.display = 'block';
            setTimeout(() => { el.style.display = 'none'; }, 5000);
        }
        
        // Load settings from server
        async function loadSettings() {
            try {
                const response = await fetch('/api/settings');
                currentSettings = await response.json();
                
                // Load custom presets
                customPresets = currentSettings.custom_presets || {};
                
                // Populate form
                populateForm(currentSettings);
                renderCustomPresets();
                
                // Highlight active preset if any
                if (currentSettings.preset_applied) {
                    highlightPreset(currentSettings.preset_applied);
                }
            } catch (e) {
                console.error('Error loading settings:', e);
                showMessage('error', 'Failed to load settings');
            }
        }
        
        // Populate form with settings
        function populateForm(settings) {
            document.getElementById('stocks').value = (settings.stocks || []).join(', ');
            document.getElementById('tradingBuffer').value = settings.trading_buffer || 0.02;
            document.getElementById('smaWindow').value = settings.sma_window || 12;
            document.getElementById('maxCash').value = settings.max_cash_per_stock || 0.25;
            document.getElementById('minShares').value = settings.min_shares_to_buy || 1;
            document.getElementById('checkInterval').value = settings.check_interval || 30;
            document.getElementById('marketOpenHour').value = settings.market_open_hour || 9;
            document.getElementById('marketOpenMinute').value = settings.market_open_minute || 30;
            document.getElementById('marketCloseHour').value = settings.market_close_hour || 15;
            document.getElementById('marketCloseMinute').value = settings.market_close_minute || 59;
            const pct = (v, d) => +(((v ?? d) * 100).toFixed(2));
            document.getElementById('stopLossPct').value = pct(settings.stop_loss_pct, 0.05);
            document.getElementById('takeProfitPct').value = pct(settings.take_profit_pct, 0);
            document.getElementById('maxDailyLossPct').value = pct(settings.max_daily_loss_pct, 0.05);
            document.getElementById('limitOffsetPct').value = pct(settings.limit_offset_pct, 0.001);
            document.getElementById('pdtGuard').checked = settings.pdt_guard !== false;
        }
        
        // Get current form values
        function getFormValues() {
            const stocksRaw = document.getElementById('stocks').value;
            return {
                stocks: stocksRaw.split(',').map(s => s.trim().toUpperCase()).filter(s => s),
                trading_buffer: parseFloat(document.getElementById('tradingBuffer').value),
                sma_window: parseInt(document.getElementById('smaWindow').value),
                max_cash_per_stock: parseFloat(document.getElementById('maxCash').value),
                min_shares_to_buy: parseInt(document.getElementById('minShares').value),
                check_interval: parseInt(document.getElementById('checkInterval').value),
                market_open_hour: parseInt(document.getElementById('marketOpenHour').value),
                market_open_minute: parseInt(document.getElementById('marketOpenMinute').value),
                market_close_hour: parseInt(document.getElementById('marketCloseHour').value),
                market_close_minute: parseInt(document.getElementById('marketCloseMinute').value),
                stop_loss_pct: (parseFloat(document.getElementById('stopLossPct').value) || 0) / 100,
                take_profit_pct: (parseFloat(document.getElementById('takeProfitPct').value) || 0) / 100,
                max_daily_loss_pct: (parseFloat(document.getElementById('maxDailyLossPct').value) || 0) / 100,
                limit_offset_pct: (parseFloat(document.getElementById('limitOffsetPct').value) || 0) / 100,
                pdt_guard: document.getElementById('pdtGuard').checked,
                custom_presets: customPresets
            };
        }
        
        // Save settings
        async function saveSettings() {
            const settings = getFormValues();
            
            try {
                const response = await fetch('/api/settings', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(settings)
                });
                
                const result = await response.json();
                if (result.success) {
                    showMessage('success', '✓ Settings saved successfully!');
                } else {
                    showMessage('error', result.message || 'Failed to save settings');
                }
            } catch (e) {
                console.error('Error saving settings:', e);
                showMessage('error', 'Error saving settings');
            }
        }
        
        // Load a preset
        function loadPreset(presetKey) {
            let preset;
            
            if (builtinPresets[presetKey]) {
                preset = builtinPresets[presetKey];
            } else if (customPresets[presetKey]) {
                preset = customPresets[presetKey];
            } else {
                return;
            }
            
            // Update form
            document.getElementById('stocks').value = preset.stocks.join(', ');
            document.getElementById('tradingBuffer').value = preset.trading_buffer;
            document.getElementById('smaWindow').value = preset.sma_window;
            document.getElementById('maxCash').value = preset.max_cash_per_stock;
            document.getElementById('minShares').value = preset.min_shares_to_buy;
            document.getElementById('checkInterval').value = preset.check_interval;
            
            // Highlight active preset
            highlightPreset(presetKey);
            
            showMessage('success', `✓ Loaded "${preset.name}" preset`);
        }
        
        // Highlight active preset
        function highlightPreset(presetKey) {
            // Remove active class from all presets
            document.querySelectorAll('.preset-chip').forEach(chip => {
                chip.classList.remove('active');
            });
            
            // Add active class to selected preset
            const chip = document.getElementById('preset-' + presetKey);
            if (chip) {
                chip.classList.add('active');
            }
        }
        
        // Render custom presets
        function renderCustomPresets() {
            const container = document.getElementById('customPresets');
            const keys = Object.keys(customPresets);
            
            if (keys.length === 0) {
                container.innerHTML = '<span style="color: #666; font-size: 0.9rem;">No custom presets yet</span>';
                return;
            }
            
            container.innerHTML = keys.map(key => {
                const preset = customPresets[key];
                return `
                    <div class="preset-chip preset-custom" id="preset-${key}" onclick="loadPreset('${key}')">
                        📌 ${preset.name}
                        <button class="delete-btn" onclick="event.stopPropagation(); deletePreset('${key}')" title="Delete">×</button>
                    </div>
                `;
            }).join('');
        }
        
        // Save current settings as preset
        async function saveAsPreset() {
            const nameInput = document.getElementById('newPresetName');
            const name = nameInput.value.trim();
            
            if (!name) {
                showMessage('error', 'Please enter a preset name');
                nameInput.focus();
                return;
            }
            
            // Generate a key from the name
            const key = 'custom_' + name.toLowerCase().replace(/[^a-z0-9]/g, '_');
            
            // Check if name already exists
            if (customPresets[key]) {
                if (!confirm(`Preset "${name}" already exists. Overwrite?`)) {
                    return;
                }
            }
            
            // Get current form values
            const values = getFormValues();
            
            // Create preset
            customPresets[key] = {
                name: name,
                stocks: values.stocks,
                trading_buffer: values.trading_buffer,
                sma_window: values.sma_window,
                max_cash_per_stock: values.max_cash_per_stock,
                min_shares_to_buy: values.min_shares_to_buy,
                check_interval: values.check_interval
            };
            
            // Save to server
            const settings = getFormValues();
            settings.custom_presets = customPresets;
            
            try {
                const response = await fetch('/api/settings', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(settings)
                });
                
                const result = await response.json();
                if (result.success) {
                    nameInput.value = '';
                    renderCustomPresets();
                    highlightPreset(key);
                    showMessage('success', `✓ Preset "${name}" saved!`);
                }
            } catch (e) {
                console.error('Error saving preset:', e);
                showMessage('error', 'Error saving preset');
            }
        }
        
        // Delete preset
        function deletePreset(key) {
            presetToDelete = key;
            document.getElementById('deletePresetName').textContent = customPresets[key].name;
            document.getElementById('deleteModal').classList.add('show');
        }
        
        // Close delete modal
        function closeDeleteModal() {
            document.getElementById('deleteModal').classList.remove('show');
            presetToDelete = null;
        }
        
        // Confirm delete
        async function confirmDelete() {
            if (!presetToDelete) return;
            
            delete customPresets[presetToDelete];
            
            // Save to server
            const settings = getFormValues();
            settings.custom_presets = customPresets;
            
            try {
                await fetch('/api/settings', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(settings)
                });
                
                renderCustomPresets();
                closeDeleteModal();
                showMessage('success', '✓ Preset deleted');
            } catch (e) {
                console.error('Error deleting preset:', e);
                showMessage('error', 'Error deleting preset');
            }
        }
        
        // Track navigation
        let isNavigating = false;
        document.querySelectorAll('a').forEach(link => {
            link.addEventListener('click', () => { isNavigating = true; });
        });
        
        window.addEventListener('beforeunload', function() {
            if (!isNavigating) {
                navigator.sendBeacon('/api/shutdown', '');
            }
        });
        
        // Initialize
        loadSettings();
    </script>
</body>
</html>
'''


# ============================================================================
# FLASK ROUTES - URL endpoints that the web browser can access
# ============================================================================

@app.route('/')
def dashboard():
    """
    Main dashboard page.
    
    URL: http://127.0.0.1:5000/
    
    If credentials are not configured, redirects to the setup page.
    If authentication is enabled and not logged in, redirects to login.
    On first visit (session), redirects to strategy selection.
    Otherwise returns the dashboard HTML.
    """
    # In the cloud, never serve anything without a dashboard password
    if IS_CLOUD and not is_auth_enabled():
        return cloud_locked_response()

    # Check if credentials exist, redirect to setup if not
    if not check_credentials_exist():
        return redirect('/setup')
    
    # Check authentication - if password is set, require login
    if is_auth_enabled() and not is_authenticated():
        return redirect('/login')
    
    # Check if user wants to skip strategy selection
    skip_strategy = request.args.get('skip_strategy', '0')
    
    # Check if this is a fresh session that should show strategy selection
    with state_lock:
        strategy_shown = bot_state.get('strategy_shown_this_session', False)
    
    if not strategy_shown and skip_strategy != '1':
        with state_lock:
            bot_state['strategy_shown_this_session'] = True
        return redirect('/select-strategy')
    
    return render_template_string(DASHBOARD_HTML)


@app.route('/setup')
def setup_page():
    """
    Setup page for entering Robinhood credentials.
    
    URL: http://127.0.0.1:5000/setup
    Shown when .env file is missing or incomplete.
    """
    blocked = credential_setup_blocked()
    if blocked:
        return blocked
    return render_template_string(SETUP_HTML)


def credential_setup_blocked():
    """
    Who may write Robinhood credentials to .env:
    - locally: anyone before credentials exist (first run), afterwards only a logged-in user
    - cloud: nobody - credentials come from the host's environment variables
    Returns an error response, or None if allowed.
    """
    if IS_CLOUD:
        if not is_auth_enabled():
            return cloud_locked_response()
        return jsonify({'success': False,
                        'message': "In cloud mode, set ROBINHOOD_USERNAME and ROBINHOOD_PASSWORD "
                                   "in your host's environment variables"}), 403
    if check_credentials_exist() and is_auth_enabled() and not is_authenticated():
        if request.path.startswith('/api/'):
            return jsonify({'success': False, 'message': 'Log in to change credentials'}), 401
        return redirect('/login')
    return None


@app.route('/api/setup/credentials', methods=['POST'])
def save_credentials_api():
    """
    API endpoint to save Robinhood credentials.
    
    URL: http://127.0.0.1:5000/api/setup/credentials (POST only)
    Receives username and password from the setup form and saves to .env file.
    """
    blocked = credential_setup_blocked()
    if blocked:
        return blocked

    try:
        data = request.json or {}
        username = str(data.get('username', '')).strip()
        password = str(data.get('password', ''))

        # Line breaks or other control characters would let a value add extra lines
        # (e.g. DASHBOARD_PASSWORD=...) to the .env file
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in username + password):
            return jsonify({'success': False, 'message': 'Credentials contain invalid characters'}), 400
        
        if not username or not password:
            return jsonify({'success': False, 'message': 'Username and password are required'})
        
        # Save credentials to .env file
        save_credentials(username, password)
        
        return jsonify({'success': True, 'message': 'Credentials saved successfully'})

    except Exception as e:
        print(f"❌ Failed to save credentials: {e}")
        return jsonify({'success': False, 'message': 'Could not save credentials. See the server log.'}), 500


@app.route('/api/check-credentials')
def check_credentials_api():
    """
    API endpoint to check if credentials are configured.
    
    URL: http://127.0.0.1:5000/api/check-credentials
    Returns JSON indicating whether .env file exists with valid credentials.
    """
    return jsonify({'configured': check_credentials_exist()})


# ============================================================================
# PWA ROUTES - Manifest, Service Worker, and Icons
# ============================================================================

@app.route('/manifest.json')
def pwa_manifest():
    """Serve the PWA manifest file."""
    return app.response_class(
        response=PWA_MANIFEST,
        status=200,
        mimetype='application/manifest+json'
    )


@app.route('/sw.js')
def service_worker():
    """Serve the service worker JavaScript."""
    return app.response_class(
        response=SERVICE_WORKER_JS,
        status=200,
        mimetype='application/javascript'
    )


@app.route('/icon-192.png')
def icon_192():
    """Serve 192x192 app icon."""
    import io
    try:
        # Try to use cairosvg if available for better quality
        import cairosvg
        svg_data = generate_icon_svg(192)
        png_data = cairosvg.svg2png(bytestring=svg_data.encode())
        return app.response_class(response=png_data, status=200, mimetype='image/png')
    except ImportError:
        # Fallback: serve SVG with PNG mimetype (works in most cases)
        svg_data = generate_icon_svg(192)
        return app.response_class(response=svg_data, status=200, mimetype='image/svg+xml')


@app.route('/icon-512.png')
def icon_512():
    """Serve 512x512 app icon."""
    try:
        import cairosvg
        svg_data = generate_icon_svg(512)
        png_data = cairosvg.svg2png(bytestring=svg_data.encode())
        return app.response_class(response=png_data, status=200, mimetype='image/png')
    except ImportError:
        svg_data = generate_icon_svg(512)
        return app.response_class(response=svg_data, status=200, mimetype='image/svg+xml')


# ============================================================================
# AUTHENTICATION ROUTES
# ============================================================================

@app.route('/login')
def login_page():
    """Login page for authenticated access."""
    if is_authenticated():
        return redirect('/')
    return render_template_string(LOGIN_HTML)


@app.route('/api/login', methods=['POST'])
def api_login():
    """API endpoint to authenticate user."""
    client = request.remote_addr or 'unknown'
    wait = login_limiter.retry_after(client)
    if wait:
        return jsonify({'success': False,
                        'message': f'Too many failed attempts. Try again in {wait // 60 + 1} minutes.'}), 429
    
    data = request.json or {}
    password = data.get('password', '')
    
    if verify_password(password):
        login_limiter.reset(client)
        session['authenticated'] = True
        session.permanent = True
        return jsonify({'success': True})
    else:
        login_limiter.record_failure(client)
        return jsonify({'success': False, 'message': 'Invalid password'})


@app.route('/api/logout', methods=['POST'])
def api_logout():
    """API endpoint to log out."""
    session.clear()
    return jsonify({'success': True})


@app.route('/setup-password')
def setup_password_page():
    """Page to set up dashboard password."""
    # Only show if no password is set
    if is_auth_enabled():
        return redirect('/login')
    # In the cloud, the first stranger to find the URL must not get to pick the password
    if IS_CLOUD:
        return cloud_locked_response()
    return render_template_string(PASSWORD_SETUP_HTML)


@app.route('/api/setup-password', methods=['POST'])
def api_setup_password():
    """API endpoint to set dashboard password."""
    # Don't allow overwriting an existing password without being logged in
    if is_auth_enabled() and not is_authenticated():
        return jsonify({'success': False, 'message': 'A password is already set'}), 403
    # In the cloud the password comes from the DASHBOARD_PASSWORD env var
    if IS_CLOUD and not is_auth_enabled():
        return cloud_locked_response()
    
    data = request.json
    password = data.get('password', '')
    
    if len(password) < 6:
        return jsonify({'success': False, 'message': 'Password too short'})
    
    set_dashboard_password(password)
    session['authenticated'] = True
    session.permanent = True
    
    return jsonify({'success': True})


@app.route('/api/skip-password', methods=['POST'])
def api_skip_password():
    """API endpoint to skip password setup (local use only)."""
    # Skipping is only possible when no password exists, and never in cloud mode
    if is_auth_enabled() or os.getenv('PORT') is not None:
        return jsonify({'success': False, 'message': 'Password setup cannot be skipped'}), 403
    settings = load_settings()
    settings['password_skipped'] = True
    save_settings(settings)
    session['authenticated'] = True
    return jsonify({'success': True})


@app.route('/auth-robinhood')
@require_auth
def auth_robinhood_page():
    """Page to authenticate with Robinhood (approve on phone)."""
    return render_template_string(AUTH_ROBINHOOD_HTML)


@app.route('/api/auth-robinhood', methods=['POST'])
@require_auth
def api_auth_robinhood():
    """
    API endpoint to trigger Robinhood authentication.
    User must approve on their phone when prompted.
    """
    global _rh_logged_in
    
    username = os.getenv('ROBINHOOD_USERNAME')
    password = os.getenv('ROBINHOOD_PASSWORD')
    
    if not username or not password:
        return jsonify({
            'success': False,
            'error': 'ROBINHOOD_USERNAME and ROBINHOOD_PASSWORD environment variables are required'
        }), 400
    
    # Check if already logged in
    if is_rh_logged_in():
        return jsonify({
            'success': True,
            'message': 'Already logged in to Robinhood'
        })
    
    try:
        print("=" * 60)
        print("🔐 ROBINHOOD AUTHENTICATION STARTED")
        print("   Waiting for user to approve on phone...")
        print("=" * 60)
        
        # Use the fresh login function that triggers 2FA
        login_robinhood_fresh()
        
        return jsonify({
            'success': True,
            'message': 'Successfully authenticated with Robinhood! Token saved.'
        })
            
    except Exception as e:
        error_msg = str(e)
        print(f"❌ Auth failed: {error_msg}")
        return jsonify({
            'success': False,
            'error': 'Robinhood authentication failed. Check the server logs for details.'
        }), 500


# Store pending SMS challenge info
_sms_challenge = {}

@app.route('/api/auth-robinhood-sms', methods=['POST'])
@require_auth
def api_auth_robinhood_sms():
    """
    API endpoint to trigger SMS-based Robinhood authentication.
    """
    global _sms_challenge
    
    username = os.getenv('ROBINHOOD_USERNAME')
    password = os.getenv('ROBINHOOD_PASSWORD')
    
    if not username or not password:
        return jsonify({
            'success': False,
            'error': 'ROBINHOOD_USERNAME and ROBINHOOD_PASSWORD environment variables are required'
        }), 400
    
    # Check if already logged in
    if is_rh_logged_in():
        return jsonify({
            'success': True,
            'message': 'Already logged in to Robinhood'
        })
    
    try:
        print("=" * 60)
        print("🔐 ROBINHOOD SMS AUTHENTICATION")
        print("   Requesting SMS code...")
        print("=" * 60)
        
        # Try login with SMS challenge
        # robin_stocks will raise an exception with challenge info
        try:
            login_result = rh.authentication.login(
                username,
                password,
                store_session=True,
                expiresIn=86400*30,
                by_sms=True
            )
            
            # If we get here without exception, we're logged in
            if login_result:
                global _rh_logged_in
                _rh_logged_in = True
                save_rh_token_to_settings()
                return jsonify({
                    'success': True,
                    'message': 'Successfully authenticated!'
                })
                
        except Exception as e:
            error_str = str(e)
            print(f"SMS auth response: {error_str}")
            
            # Check if SMS was sent (challenge issued)
            if 'sms' in error_str.lower() or 'challenge' in error_str.lower():
                _sms_challenge = {
                    'username': username,
                    'password': password,
                    'timestamp': time.time()
                }
                return jsonify({
                    'success': False,
                    'needs_code': True,
                    'message': 'SMS code sent to your phone'
                })
            else:
                raise
        
        return jsonify({
            'success': False,
            'error': 'Unexpected response from Robinhood'
        }), 500
            
    except Exception as e:
        error_msg = str(e)
        print(f"❌ SMS auth failed: {error_msg}")
        return jsonify({
            'success': False,
            'error': 'Robinhood authentication failed. Check the server logs for details.'
        }), 500


@app.route('/api/auth-robinhood-sms-verify', methods=['POST'])
@require_auth
def api_auth_robinhood_sms_verify():
    """
    API endpoint to verify SMS code for Robinhood authentication.
    """
    global _rh_logged_in, _sms_challenge
    
    data = request.json
    code = data.get('code', '').strip()
    
    if not code or len(code) != 6:
        return jsonify({
            'success': False,
            'error': 'Please enter a valid 6-digit code'
        }), 400
    
    username = os.getenv('ROBINHOOD_USERNAME')
    password = os.getenv('ROBINHOOD_PASSWORD')
    
    if not username or not password:
        return jsonify({
            'success': False,
            'error': 'Missing credentials'
        }), 400
    
    try:
        print(f"🔐 Verifying SMS code: {code[:2]}****")
        
        # Try login with the SMS code
        login_result = rh.authentication.login(
            username,
            password,
            store_session=True,
            expiresIn=86400*30,
            mfa_code=code
        )
        
        if login_result:
            _rh_logged_in = True
            _sms_challenge = {}
            save_rh_token_to_settings()
            print("✅ SMS verification successful!")
            return jsonify({
                'success': True,
                'message': 'Successfully authenticated with Robinhood!'
            })
        else:
            return jsonify({
                'success': False,
                'error': 'Login failed - invalid code?'
            }), 400
            
    except Exception as e:
        error_msg = str(e)
        print(f"❌ SMS verify failed: {error_msg}")
        return jsonify({
            'success': False,
            'error': 'Verification failed. Check the code and try again, or see the server logs.'
        }), 500


@app.route('/api/auth-status')
@require_auth  
def api_auth_status():
    """Check if we're authenticated with Robinhood."""
    logged_in = is_rh_logged_in()
    
    # Also check if token exists
    has_token = os.getenv('ROBINHOOD_TOKEN') is not None
    settings = _load_settings_simple()
    has_saved_token = settings.get('rh_token') is not None
    
    return jsonify({
        'logged_in': logged_in,
        'has_env_token': has_token,
        'has_saved_token': has_saved_token
    })


@app.route('/select-strategy')
@require_auth
def strategy_select_page():
    """
    Strategy selection page shown on startup.
    
    URL: http://127.0.0.1:5000/select-strategy
    Allows user to choose between saved strategy or market-based presets.
    """
    # Check if credentials exist, redirect to setup if not
    if not check_credentials_exist():
        return redirect('/setup')
    
    return render_template_string(STRATEGY_SELECT_HTML)


@app.route('/api/market-condition')
@require_auth
def get_market_condition():
    """
    API endpoint to detect and return current market condition.
    
    URL: http://127.0.0.1:5000/api/market-condition
    Analyzes SPY performance and volatility to determine market state.
    """
    condition = detect_market_condition()
    return jsonify(condition)


@app.route('/api/apply-strategy', methods=['POST'])
@require_auth
def apply_strategy_api():
    """
    API endpoint to apply a trading strategy preset.
    
    URL: http://127.0.0.1:5000/api/apply-strategy (POST only)
    Accepts strategy name and applies the corresponding preset settings.
    """
    try:
        data = request.json
        strategy = data.get('strategy', 'stagnant')
        
        if strategy == 'saved':
            # Keep existing settings, just mark that user chose saved
            settings = load_settings()
            settings['strategy_source'] = 'saved'
            settings['strategy_applied_at'] = dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            save_settings(settings)
            return jsonify({'success': True, 'message': 'Saved strategy applied'})
        
        elif strategy in MARKET_PRESETS:
            settings = apply_preset(strategy)
            return jsonify({'success': True, 'message': f'{strategy} preset applied', 'settings': settings})
        
        else:
            return jsonify({'success': False, 'message': 'Unknown strategy'})
    
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})


@app.route('/api/presets')
def get_presets():
    """
    API endpoint to get all available market presets.
    
    URL: http://127.0.0.1:5000/api/presets
    Returns all preset configurations for display in UI.
    """
    return jsonify(MARKET_PRESETS)


@app.route('/settings')
@require_auth
def settings_page():
    """
    Settings configuration page.
    
    URL: http://127.0.0.1:5000/settings
    Returns the settings HTML which allows users to configure
    stocks to monitor and trading parameters.
    """
    # Check if credentials exist, redirect to setup if not
    if not check_credentials_exist():
        return redirect('/setup')
    
    return render_template_string(SETTINGS_HTML)


@app.route('/api/status')
@require_auth
def get_status():
    """
    API endpoint to get current bot status.
    
    URL: http://127.0.0.1:5000/api/status
    Returns JSON with all current bot state data.
    Called by dashboard JavaScript to update the display.
    """
    settings = load_settings()
    with state_lock:
        data = dict(bot_state)
    data['mode'] = TRADING_MODE
    data['paper'] = paper_summary_now()
    data['market'] = make_market_clock(settings).status()
    data['halted'] = settings.get('trading_halted')
    data['pdt'] = bot_state.get('pdt')
    data['risk'] = {k: settings.get(k) for k in
                    ('stop_loss_pct', 'take_profit_pct', 'max_daily_loss_pct', 'limit_offset_pct', 'pdt_guard')}
    return jsonify(data)


# Settings the bot manages itself; the settings page can't overwrite them
PROTECTED_SETTINGS = ('trading_halted', 'pdt_state')


def validate_risk_settings(settings):
    """Return an error message if a risk setting is out of range, else None."""
    limits = {
        'limit_offset_pct': (0, 0.05),
        'stop_loss_pct': (0, 0.5),
        'take_profit_pct': (0, 5),
        'max_daily_loss_pct': (0, 0.5),
        'max_cash_per_stock': (0, 1),
    }
    for key, (low, high) in limits.items():
        try:
            value = float(settings.get(key, 0))
        except (TypeError, ValueError):
            return f'{key} must be a number'
        if not low <= value <= high:
            return f'{key} must be between {low} and {high}'
        settings[key] = value
    settings['pdt_guard'] = bool(settings.get('pdt_guard', True))
    return None


@app.route('/api/settings', methods=['GET', 'POST'])
@require_auth
def handle_settings():
    """
    API endpoint to get or save settings.
    
    URL: http://127.0.0.1:5000/api/settings
    GET: Returns current settings as JSON
    POST: Saves new settings from JSON body
    """
    if request.method == 'GET':
        settings = load_settings()
        for key in SECRET_KEYS + PROTECTED_SETTINGS:
            settings.pop(key, None)
        return jsonify(settings)
    else:
        incoming = request.json
        if not isinstance(incoming, dict):
            return jsonify({'success': False, 'message': 'Expected a JSON object'}), 400
        # Merge into existing settings; secrets and bot-managed state can't be set from the browser
        settings = load_settings()
        for key, value in incoming.items():
            if key not in SECRET_KEYS and key not in PROTECTED_SETTINGS:
                settings[key] = value
        error = validate_risk_settings(settings)
        if error:
            return jsonify({'success': False, 'message': error}), 400
        save_settings(settings)
        return jsonify({'success': True})


@app.route('/api/bot/start', methods=['POST'])
@require_auth
def start_bot():
    """
    API endpoint to start the trading bot.
    
    URL: http://127.0.0.1:5000/api/bot/start (POST only)
    Starts the bot in a background thread if not already running.
    """
    started, message = start_bot_thread()
    return jsonify({'success': started, 'message': message})


def start_bot_thread():
    """
    Start the trading bot in a background thread.
    
    Returns:
        (bool, str): whether it started, and a message for the user
    """
    global bot_thread, stop_bot_event
    
    halted = load_settings().get('trading_halted')
    if halted:
        return False, f"Trading is halted: {halted.get('reason')}. Resume it from the dashboard first."
    
    # Check-and-set under one lock so two callers can't both start it
    with state_lock:
        if bot_state['running']:
            return False, 'Bot is already running'
        bot_state['running'] = True
    
    # Clear any previous stop signal
    stop_bot_event.clear()
    
    # Start bot in background thread (daemon=True means it dies when main program exits)
    bot_thread = threading.Thread(target=run_trading_bot, daemon=True)
    bot_thread.start()
    return True, 'Bot started'


def halt_trading(reason):
    """Kill switch: stop the bot and keep it stopped (even across restarts) until resumed."""
    settings = load_settings()
    settings['trading_halted'] = {'at': dt.datetime.now().isoformat(timespec='seconds'), 'reason': reason}
    save_settings(settings)
    stop_bot_event.set()
    print(f"🛑 TRADING HALTED: {reason}")


@app.route('/api/bot/halt', methods=['POST'])
@require_auth
def halt_bot():
    """Kill switch endpoint. Note: open Robinhood orders are not cancelled (live trading is off)."""
    halt_trading('Kill switch pressed on the dashboard')
    return jsonify({'success': True, 'message': 'Trading halted'})


@app.route('/api/bot/resume', methods=['POST'])
@require_auth
def resume_bot():
    """Clear a halt so the bot can be started again."""
    settings = load_settings()
    settings.pop('trading_halted', None)
    save_settings(settings)
    return jsonify({'success': True, 'message': 'Halt cleared. You can start the bot again.'})


# ============================================================================
# TRADE JOURNAL, PERFORMANCE AND PAPER PORTFOLIO
# Pages are real Jinja templates in templates/ (shared styles in static/app.css)
# ============================================================================

def paper_summary_now():
    """
    Paper portfolio valued at live prices while the bot runs; otherwise at the last
    saved price for each position (so a stopped bot still shows a sensible value).
    """
    with paper_lock:
        if not PAPER.initialized:
            return {'initialized': False}
        symbols = list(PAPER.positions)
    with state_lock:
        prices = dict(bot_state.get('prices') or {})
    missing = [s for s in symbols if not prices.get(s)]
    if missing:
        prices.update(STORE.last_prices(missing))
    with paper_lock:
        return PAPER.summary(prices)


@app.route('/journal')
@require_auth
def journal_page():
    """Every trade the bot made, with the reason and realized P/L."""
    return render_template('journal.html', mode=TRADING_MODE)


@app.route('/performance')
@require_auth
def performance_page():
    """Equity curve, daily P/L, win rate, drawdown and per-stock results."""
    return render_template('performance.html', mode=TRADING_MODE)


def _journal_filters():
    try:
        limit = max(1, min(int(request.args.get('limit', 500)), 5000))
    except ValueError:
        limit = 500
    side = (request.args.get('side') or '').upper()
    return {
        'limit': limit,
        'symbol': (request.args.get('symbol') or '').strip().upper() or None,
        'side': side if side in ('BUY', 'SELL') else None,
    }


@app.route('/api/journal')
@require_auth
def api_journal():
    return jsonify({'trades': STORE.trades(**_journal_filters())})


def _csv_cell(value):
    """Neutralize spreadsheet formulas (=, +, -, @) in exported text."""
    text = '' if value is None else str(value)
    if text and text[0] in '=+-@' and not text.replace('.', '', 1).lstrip('-').isdigit():
        return "'" + text
    return text


@app.route('/api/journal.csv')
@require_auth
def api_journal_csv():
    import csv
    import io
    out = io.StringIO()
    writer = csv.writer(out)
    columns = ['ts', 'symbol', 'side', 'shares', 'price', 'pnl', 'avg_cost', 'reason', 'mode']
    writer.writerow(columns)
    for trade in reversed(STORE.trades(**{**_journal_filters(), 'limit': 100_000})):
        writer.writerow([_csv_cell(trade.get(c)) for c in columns])
    return Response(out.getvalue(), mimetype='text/csv',
                    headers={'Content-Disposition': 'attachment; filename=trade_journal.csv'})


@app.route('/api/performance')
@require_auth
def api_performance():
    try:
        days = int(request.args.get('days', 0))
    except ValueError:
        days = 0
    since = MarketClock.now() - dt.timedelta(days=days) if days > 0 else None
    curve = STORE.equity_curve(TRADING_MODE, since=since)
    trades = STORE.trades(limit=100_000, mode=TRADING_MODE, since=since)
    with paper_lock:
        starting = PAPER.starting_cash if (PAPER.initialized and not since) else None
    paper = paper_summary_now()
    stats = summarize(trades, curve, starting_cash=starting)
    # Keep the chart light: at most ~600 points
    step = max(1, len(curve) // 600)
    points = curve[::step]
    if curve and points[-1] is not curve[-1]:
        points.append(curve[-1])
    return jsonify({'mode': TRADING_MODE, 'stats': stats, 'paper': paper,
                    'equity_curve': [{'ts': r['ts'], 'equity': r['equity']} for r in points]})


@app.route('/api/paper/reset', methods=['POST'])
@require_auth
def api_paper_reset():
    """Start the paper portfolio over: clears paper trades and equity history."""
    with state_lock:
        if bot_state['running']:
            return jsonify({'success': False, 'message': 'Stop the bot before resetting the paper portfolio'}), 409
    data = request.json or {}
    try:
        starting = float(data.get('starting_cash') or load_settings().get('paper_starting_cash') or 10_000)
    except (TypeError, ValueError):
        return jsonify({'success': False, 'message': 'starting_cash must be a number'}), 400
    if not 100 <= starting <= 100_000_000:
        return jsonify({'success': False, 'message': 'starting_cash must be between 100 and 100,000,000'}), 400
    with paper_lock:
        PAPER.reset(starting, MarketClock.now())
    with state_lock:
        bot_state['trade_log'] = []
        bot_state.pop('paper', None)
    return jsonify({'success': True, 'message': f'Paper portfolio reset to ${starting:,.2f}'})


@app.route('/healthz')
def healthz():
    """Health check for hosting platforms and uptime monitors. No auth, no account data."""
    with state_lock:
        running = bot_state['running']
    return jsonify({'status': 'ok', 'bot_running': running})


@app.route('/api/bot/stop', methods=['POST'])
@require_auth
def stop_bot():
    """
    API endpoint to stop the trading bot.
    
    URL: http://127.0.0.1:5000/api/bot/stop (POST only)
    Signals the bot to stop gracefully after current iteration.
    """
    global stop_bot_event
    
    # Check if actually running
    with state_lock:
        if not bot_state['running']:
            return jsonify({'success': False, 'message': 'Bot is not running'})
    
    # Set the stop event - bot will check this and exit
    stop_bot_event.set()
    
    return jsonify({'success': True, 'message': 'Stop signal sent'})


@app.route('/api/shutdown', methods=['POST'])
@require_auth
def shutdown_server():
    """
    API endpoint to shut down the entire Flask server.
    
    URL: http://127.0.0.1:5000/api/shutdown (POST only)
    Called when browser tab is closed to terminate the program.
    Disabled in the cloud, where the host manages the process.
    """
    if IS_CLOUD:
        return jsonify({'success': False, 'message': 'Shutdown is disabled in cloud mode'}), 403
    
    # Stop the trading bot first if running
    global stop_bot_event
    stop_bot_event.set()
    
    # Schedule the shutdown
    def shutdown():
        time.sleep(0.5)  # Brief delay to allow response to be sent
        os._exit(0)  # Force exit the entire program
    
    shutdown_thread = threading.Thread(target=shutdown, daemon=True)
    shutdown_thread.start()
    
    return jsonify({'success': True, 'message': 'Server shutting down'})


@app.route('/api/refresh')
@require_auth
def refresh_data():
    """
    API endpoint to manually refresh account data from Robinhood.
    
    URL: http://127.0.0.1:5000/api/refresh
    Fetches current portfolio, holdings, options from Robinhood
    and updates the bot_state. Useful when bot is not running
    but you want to see current positions.
    """
    try:
        # Check credentials
        username = os.getenv('ROBINHOOD_USERNAME')
        password = os.getenv('ROBINHOOD_PASSWORD')
        
        if not username or not password:
            return jsonify({
                'success': False,
                'error': 'Missing ROBINHOOD_USERNAME or ROBINHOOD_PASSWORD environment variables'
            }), 400
        
        # Ensure logged in
        if not ensure_logged_in():
            return jsonify({
                'success': False,
                'error': 'Not logged into Robinhood. Click "Connect Robinhood" to authenticate.',
                'needs_auth': True
            }), 401
        
        # Get account profile (cash, equity)
        print("Fetching account profile...")
        profile = rh.account.build_user_profile()
        
        if not profile:
            return jsonify({
                'success': False,
                'error': 'Failed to fetch account profile'
            }), 500
            
        cash = float(profile.get('cash', 0))
        equity = float(profile.get('equity', 0))
        
        # Get configured stocks
        configured_stocks = get_configured_stocks()
        
        # Get current holdings from Robinhood
        rh_holdings = rh.account.build_holdings()
        
        # Combine configured stocks with any stocks we actually hold
        all_stocks = set(configured_stocks)
        for stock in rh_holdings.keys():
            all_stocks.add(stock)
        all_stocks = list(all_stocks)
        
        # Build holdings info for each stock
        holdings = {}
        holdings_info = {}
        for stock in all_stocks:
            try:
                holdings[stock] = float(rh_holdings[stock]['quantity'])
                holdings_info[stock] = {
                    'quantity': holdings[stock],
                    'avg_price': float(rh_holdings[stock]['average_buy_price']),
                    'equity': float(rh_holdings[stock]['equity']),
                    'percent_change': float(rh_holdings[stock]['percent_change']),
                    'configured': stock in configured_stocks  # Is this stock in our watch list?
                }
            except (KeyError, TypeError):
                # We don't hold this stock (but it might be in our watch list)
                holdings[stock] = 0
                holdings_info[stock] = {
                    'quantity': 0,
                    'avg_price': 0,
                    'equity': 0,
                    'percent_change': 0,
                    'configured': stock in configured_stocks
                }
        
        # Get current prices for all stocks
        prices_list = rh.stocks.get_latest_price(all_stocks)
        prices = {stock: float(prices_list[i]) if prices_list[i] else 0 
                  for i, stock in enumerate(all_stocks)}
        
        # ----------------------------------------------------------------
        # Get options positions (more complex than stocks)
        # ----------------------------------------------------------------
        options_data = []
        try:
            # Get all open options positions
            options_positions = rh.options.get_open_option_positions()
            
            for opt in options_positions:
                try:
                    qty = float(opt.get('quantity', 0))
                    if qty <= 0:
                        continue  # Skip closed positions
                    
                    chain_symbol = opt.get('chain_symbol', 'N/A')  # Underlying stock
                    option_id = opt.get('option_id', '')
                    
                    option_data = {}
                    market_data = {}
                    
                    # Get detailed option info using option_id
                    if option_id:
                        try:
                            option_data = rh.options.get_option_instrument_data_by_id(option_id) or {}
                        except Exception as e:
                            print(f"Error getting option instrument: {e}")
                        
                        try:
                            md = rh.options.get_option_market_data_by_id(option_id)
                            if md and isinstance(md, list) and len(md) > 0:
                                market_data = md[0]
                            elif md and isinstance(md, dict):
                                market_data = md
                        except Exception as e:
                            print(f"Error getting market data: {e}")
                    
                    # Calculate prices (Robinhood stores average_price in cents)
                    avg_price = float(opt.get('average_price', 0)) / 100
                    
                    # Get current price from market data
                    current_price = 0
                    if market_data:
                        current_price = float(
                            market_data.get('adjusted_mark_price') or 
                            market_data.get('mark_price') or 
                            market_data.get('last_trade_price') or 0
                        )
                    
                    # Calculate P/L percentage
                    pct_change = 0
                    if avg_price > 0 and current_price > 0:
                        pct_change = ((current_price - avg_price) / avg_price) * 100
                    
                    # Get option details
                    expiration = opt.get('expiration_date') or option_data.get('expiration_date', 'N/A')
                    option_type = (option_data.get('type', '') or 'N/A').upper()  # CALL or PUT
                    strike = float(option_data.get('strike_price', 0) or 0)
                    
                    options_data.append({
                        'symbol': chain_symbol,
                        'type': option_type,
                        'strike': strike,
                        'expiration': expiration,
                        'quantity': int(qty),
                        'avg_price': avg_price,
                        'current_price': current_price,
                        'equity': qty * current_price * 100,  # Options are 100 shares each
                        'percent_change': pct_change
                    })
                    
                except Exception as e:
                    print(f"Error processing option: {e}")
                    continue
                    
        except Exception as e:
            print(f"Error fetching options: {e}")
        
        # Update global state with all the new data
        update_bot_state(
            holdings=holdings,
            prices=prices,
            cash=cash,
            equity=equity,
            options=options_data
        )
        
        # Also update the detailed holdings info
        with state_lock:
            bot_state['holdings_info'] = holdings_info
            bot_state['configured_stocks'] = configured_stocks
        
        return jsonify({'success': True, 'message': f'Found {len(options_data)} options'})
    
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# ============================================================================
# MAIN ENTRY POINT - What runs when you execute this file
# ============================================================================

# Server port - uses PORT env variable for cloud platforms (Render, Railway, etc.)
PORT = int(os.getenv('PORT', 5000))
# (IS_CLOUD is defined near the top of this file, next to the Flask app setup)


def open_browser():
    """
    Open the dashboard in the default web browser.
    
    Runs in a background thread with a short delay to give
    the Flask server time to start.
    Only runs in local mode, not cloud.
    """
    if IS_CLOUD:
        return  # Don't open browser in cloud
    
    time.sleep(1.5)  # Wait for server to start
    webbrowser.open(f'http://127.0.0.1:{PORT}')


if __name__ == '__main__':
    # This block runs when you execute: python trading_bot_dashboard.py
    
    # Print startup banner
    print("=" * 60)
    print("🤖 ROBINHOOD TRADING BOT WITH DASHBOARD")
    if IS_CLOUD:
        print("   ☁️  CLOUD MODE")
    print("=" * 60)
    print()
    
    # Restore and verify Robinhood session on startup
    print("🔑 Setting up Robinhood session...")
    
    # Try to restore token file from settings (but don't login yet)
    token_restored = restore_rh_token_from_settings()
    
    if token_restored:
        print("   Token restored - will verify on first request")
    else:
        print("   No saved token - you'll need to connect via /auth-robinhood")
    
    print()
    
    # Cloud-specific checks
    if IS_CLOUD:
        print(f"🌐 Starting server on port {PORT}...")
        print()
        
        # Check for required environment variables
        if not os.getenv('ROBINHOOD_USERNAME') or not os.getenv('ROBINHOOD_PASSWORD'):
            print("⚠️  WARNING: ROBINHOOD_USERNAME and ROBINHOOD_PASSWORD not set!")
            print("   Set these environment variables to enable trading.")
            print()
        
        if not os.getenv('DASHBOARD_PASSWORD'):
            print("⚠️  WARNING: DASHBOARD_PASSWORD not set!")
            print("   Anyone can access your dashboard without a password!")
            print("   Set DASHBOARD_PASSWORD environment variable for security.")
            print()
        else:
            print("✅ Dashboard password protection enabled")
            print()
        
        print("Your dashboard URL will be provided by your cloud platform.")
        print()
    else:
        # Local mode
        print("Starting web server...")
        print("Dashboard will open in your browser automatically.")
        print()
        print("URLs:")
        print(f"  Dashboard:         http://127.0.0.1:{PORT}")
        print(f"  Settings:          http://127.0.0.1:{PORT}/settings")
        print(f"  Strategy Select:   http://127.0.0.1:{PORT}/select-strategy")
        print(f"  Setup:             http://127.0.0.1:{PORT}/setup")
        print()
        
        # Check if credentials exist and inform user
        if not check_credentials_exist():
            print("⚠️  No .env file found - you will be prompted to enter credentials")
        else:
            print("✅ Credentials found in .env file")
            print("📊 You will be prompted to select a trading strategy")
            print("   (auto-selects recommended strategy after 30 seconds)")
        
        print()
        print("Press Ctrl+C to stop the server.")
        print("Closing the browser tab will also stop the server.")
    
    print("=" * 60)
    
    # Start browser opener in background thread (local mode only)
    if not IS_CLOUD:
        browser_thread = threading.Thread(target=open_browser, daemon=True)
        browser_thread.start()
    
    # Optionally start the bot on boot, so restarts and redeploys don't leave it stopped
    if os.getenv('AUTO_START_BOT', '').lower() in ('1', 'true', 'yes'):
        print("▶️  AUTO_START_BOT is on - starting trading bot")
        started, message = start_bot_thread()
        if not started:
            print(f"   Not started: {message}")
    
    # Run Flask web server
    # Locally, listen on this computer only; set HOST=0.0.0.0 to allow other devices
    # on your network. Cloud hosts need 0.0.0.0. debug=False because we run our own threads.
    host = os.getenv('HOST', '0.0.0.0' if IS_CLOUD else '127.0.0.1')
    app.run(host=host, port=PORT, debug=False)
