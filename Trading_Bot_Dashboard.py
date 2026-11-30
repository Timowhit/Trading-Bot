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
3. tradingbot/settings.py (default_settings)
   - Contains default stocks, trading parameters, market hours, etc.
   - Edit default_settings() to change defaults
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

from flask import Flask, render_template, jsonify, request, redirect, session, Response  # Web framework
import robin_stocks.robinhood as rh   # Robinhood API wrapper
import robin_stocks.robinhood.authentication as rh_auth_module
import robin_stocks.robinhood.helper as rh_helper   # session/login state (used to load a saved session)
from dotenv import load_dotenv        # Loads .env file into environment variables
import hmac                           # For constant-time password comparison
from werkzeug.security import generate_password_hash, check_password_hash  # Salted password hashing
import secrets                        # For generating secure tokens
from werkzeug.middleware.proxy_fix import ProxyFix  # Correct client IP/scheme behind a cloud proxy

# Core trading logic lives in the tradingbot/ package (testable without Flask)
from tradingbot.market_clock import MarketClock
from tradingbot.secret_store import SecretStore, SECRET_KEYS
from tradingbot.web_security import LoginRateLimiter, same_origin
from tradingbot.storage import Store
from tradingbot.paper import PaperPortfolio
from tradingbot.performance import summarize
from tradingbot.rh_auth import RobinhoodLogin
from tradingbot.settings import (SettingsFile, PROTECTED_SETTINGS, make_market_clock, stocks_from,
                                 validate_risk_settings)
from tradingbot.broker import RobinhoodBroker
from tradingbot.bot import BotRunner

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
            
            # Write robin_stocks' session file, readable by this user only
            fd = os.open(RH_TOKEN_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'wb') as f:
                f.write(token_data)
            os.chmod(RH_TOKEN_PATH, 0o600)   # tighten a file that already existed
            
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


def _on_robinhood_login():
    """Called by the background login once Robinhood approves."""
    global _rh_logged_in
    _rh_logged_in = True
    time.sleep(0.5)   # let robin_stocks finish writing its session file
    save_rh_token_to_settings()
    print("✅ Robinhood login successful! Session saved.")


# Background Robinhood login: phone approval is polled, SMS/email codes come from the
# Connect page instead of the console (see tradingbot/rh_auth.py)
RH_LOGIN = RobinhoodLogin(rh.authentication.login, rh_auth_module, on_success=_on_robinhood_login)


def _activate_saved_session():
    """
    Load the saved session file (~/.tokens/robinhood.pickle) into robin_stocks and check it works.

    Writing the file isn't enough: robin_stocks only reads it inside login(), and calling
    login() with an expired session starts a fresh login (a phone prompt). So the token is
    applied directly here and verified with a harmless read.
    """
    if not os.path.exists(RH_TOKEN_PATH):
        return False
    try:
        with open(RH_TOKEN_PATH, 'rb') as f:
            data = pickle.load(f)
        rh_helper.update_session('Authorization', f"{data['token_type']} {data['access_token']}")
        rh_helper.set_login_state(True)
        profile = rh.profiles.load_account_profile()
        if profile and profile.get('url'):
            return True
        print("ℹ️ Saved Robinhood session was rejected (probably expired)")
    except Exception as e:
        print(f"ℹ️ Saved Robinhood session couldn't be used: {e}")
    rh_helper.set_login_state(False)
    rh_helper.update_session('Authorization', None)
    return False


def try_restore_session():
    """
    Try to restore a session from saved token WITHOUT triggering 2FA.
    Returns True if session is valid, False otherwise.
    
    Order: the session file already on disk (e.g. from Connect Robinhood), then the token
    from ROBINHOOD_TOKEN / the secret store.
    """
    global _rh_logged_in
    
    # Already logged in?
    if _rh_logged_in:
        return True
    
    if _activate_saved_session():
        print("✅ Restored Robinhood session is valid")
        _rh_logged_in = True
        return True
    
    if restore_rh_token_from_settings() and _activate_saved_session():
        print("✅ Robinhood session from saved token is valid")
        _rh_logged_in = True
        return True
    
    print("ℹ️ No valid Robinhood session. Click Connect Robinhood to log in.")
    return False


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
        
        # Try the saved session / token (never triggers 2FA)
        if try_restore_session():
            return True
        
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


def cloud_locked_response():
    """Response for every protected route when a cloud deploy has no password."""
    if request.is_json or request.path.startswith('/api/'):
        return jsonify({'error': 'Set the DASHBOARD_PASSWORD environment variable to unlock this dashboard',
                        'locked': True}), 503
    return render_template('cloud_locked.html'), 503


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
            'error': 'Could not detect market conditions. See the server log for details.',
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




# ============================================================================
# SETTINGS AND THE TRADING BOT
# Defaults and validation live in tradingbot/settings.py, the loop in tradingbot/bot.py,
# Robinhood reads in tradingbot/broker.py
# ============================================================================

SETTINGS = SettingsFile(SETTINGS_FILE)


def load_settings():
    """Settings from bot_settings.json merged over the built-in defaults."""
    return SETTINGS.load()


def save_settings(settings):
    SETTINGS.save(settings)


def get_configured_stocks():
    """Symbols the user monitors (the defaults if none are configured)."""
    return stocks_from(load_settings())


def _bot_login_check():
    """None when the bot can trade, else why not (shown on the dashboard)."""
    if not (os.getenv('ROBINHOOD_USERNAME') and os.getenv('ROBINHOOD_PASSWORD')):
        return 'Missing credentials'
    if not ensure_logged_in():   # never triggers 2FA here
        return 'Not authenticated - go to /auth-robinhood to connect'
    return None


BROKER = RobinhoodBroker(rh)
RUNNER = BotRunner(BROKER, SETTINGS, STORE, PAPER, paper_lock, _bot_login_check, mode=TRADING_MODE)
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
    if not RUNNER.snapshot().get('strategy_shown_this_session') and skip_strategy != '1':
        RUNNER.set(strategy_shown_this_session=True)
        return redirect('/select-strategy')
    
    return render_template('dashboard.html')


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
    return render_template('setup.html')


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
    return render_template('login.html')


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
    return render_template('setup_password.html')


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
    return render_template('auth_robinhood.html')


def _start_robinhood_login():
    """Start (or report on) the background Robinhood login. Shared by both connect buttons."""
    username = os.getenv('ROBINHOOD_USERNAME')
    password = os.getenv('ROBINHOOD_PASSWORD')
    if not username or not password:
        return jsonify({
            'success': False,
            'error': 'ROBINHOOD_USERNAME and ROBINHOOD_PASSWORD environment variables are required'
        }), 400
    if is_rh_logged_in():
        return jsonify({'success': True, 'message': 'Already logged in to Robinhood'})

    print("=" * 60)
    print("🔐 ROBINHOOD LOGIN STARTED")
    print("   Approve the notification in the Robinhood app,")
    print("   or enter the code Robinhood sends on the Connect page.")
    print("=" * 60)
    # Optional authenticator-app (TOTP) code; SMS/email codes are entered on the page instead
    RH_LOGIN.start(username, password, mfa_code=os.getenv('ROBINHOOD_MFA_CODE', '').strip() or None)
    return jsonify({'success': False, 'pending': True, 'login': RH_LOGIN.status()})


@app.route('/api/auth-robinhood', methods=['POST'])
@require_auth
def api_auth_robinhood():
    """
    Start a Robinhood login in the background. The Connect page then polls
    /api/auth-status until it succeeds, fails, or asks for a code.
    """
    return _start_robinhood_login()


@app.route('/api/auth-robinhood-sms', methods=['POST'])
@require_auth
def api_auth_robinhood_sms():
    """
    Kept for older pages. Robinhood decides whether it sends an app prompt, a text or an
    email, so this starts the same login; a code box appears if Robinhood sends a code.
    """
    return _start_robinhood_login()


@app.route('/api/auth-robinhood-sms-verify', methods=['POST'])
@require_auth
def api_auth_robinhood_sms_verify():
    """Hand the SMS/email code the user typed to the waiting login."""
    data = request.json or {}
    code = str(data.get('code', '')).strip()

    if not code.isdigit() or not 4 <= len(code) <= 8:
        return jsonify({'success': False, 'error': 'Please enter the numeric code Robinhood sent you'}), 400

    if not RH_LOGIN.submit_code(code):
        return jsonify({'success': False,
                        'error': 'Robinhood is not waiting for a code right now. Click Connect to start again.'}), 409
    print("🔐 Verification code submitted")
    return jsonify({'success': True, 'pending': True, 'login': RH_LOGIN.status()})


@app.route('/api/auth-status')
@require_auth  
def api_auth_status():
    """Check if we're authenticated with Robinhood."""
    login = RH_LOGIN.status()
    # While a login is in progress, don't hit Robinhood's API on every poll
    if login['status'] in (RobinhoodLogin.PENDING, RobinhoodLogin.NEEDS_CODE):
        logged_in = False
    else:
        logged_in = is_rh_logged_in()
    
    # Also check if token exists
    has_token = os.getenv('ROBINHOOD_TOKEN') is not None
    has_saved_token = SECRETS.get('rh_token') is not None
    
    return jsonify({
        'logged_in': logged_in,
        'has_env_token': has_token,
        'has_saved_token': has_saved_token,
        # Progress of a login started from the Connect page (pending / needs_code / success / failed)
        'login': login,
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
    
    return render_template('select_strategy.html')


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
        print(f"❌ Applying strategy failed: {e}")
        return jsonify({'success': False, 'message': 'Could not apply the strategy. See the server log for details.'})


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
    
    return render_template('settings.html')


@app.route('/api/status')
@require_auth
def get_status():
    """Everything the dashboard shows: bot state, paper portfolio, market clock, risk settings."""
    settings = load_settings()
    data = RUNNER.snapshot()
    data['mode'] = TRADING_MODE
    data['paper'] = paper_summary_now()
    data['market'] = make_market_clock(settings).status()
    data['halted'] = settings.get('trading_halted')
    data['risk'] = {k: settings.get(k) for k in
                    ('stop_loss_pct', 'take_profit_pct', 'max_daily_loss_pct', 'limit_offset_pct', 'pdt_guard')}
    return jsonify(data)


@app.route('/api/settings', methods=['GET', 'POST'])
@require_auth
def handle_settings():
    """GET: current settings (no secrets). POST: merge and save settings from a JSON object."""
    if request.method == 'GET':
        settings = load_settings()
        for key in SECRET_KEYS + PROTECTED_SETTINGS:
            settings.pop(key, None)
        return jsonify(settings)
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
    """Start the trading bot in a background thread if it isn't running."""
    started, message = RUNNER.start()
    return jsonify({'success': started, 'message': message})


@app.route('/api/bot/halt', methods=['POST'])
@require_auth
def halt_bot():
    """Kill switch endpoint. Note: open Robinhood orders are not cancelled (live trading is off)."""
    RUNNER.halt('Kill switch pressed on the dashboard')
    return jsonify({'success': True, 'message': 'Trading halted'})


@app.route('/api/bot/resume', methods=['POST'])
@require_auth
def resume_bot():
    """Clear a halt so the bot can be started again."""
    RUNNER.resume()
    return jsonify({'success': True, 'message': 'Halt cleared. You can start the bot again.'})


# ============================================================================
# TRADE JOURNAL, PERFORMANCE AND PAPER PORTFOLIO
# Pages are real Jinja templates in templates/ (shared styles in static/css/app.css)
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
    prices = dict(RUNNER.snapshot().get('prices') or {})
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
    if RUNNER.running:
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
    RUNNER.clear_paper_view()
    return jsonify({'success': True, 'message': f'Paper portfolio reset to ${starting:,.2f}'})


@app.route('/healthz')
def healthz():
    """Health check for hosting platforms and uptime monitors. No auth, no account data."""
    return jsonify({'status': 'ok', 'bot_running': RUNNER.running})


@app.route('/api/bot/stop', methods=['POST'])
@require_auth
def stop_bot():
    """Signal the bot to stop gracefully after its current step."""
    sent, message = RUNNER.stop()
    return jsonify({'success': sent, 'message': message})


@app.route('/api/shutdown', methods=['POST'])
@require_auth
def shutdown_server():
    """
    Shut down the whole local server (stops the bot first).
    Disabled in the cloud, where the host manages the process.
    """
    if IS_CLOUD:
        return jsonify({'success': False, 'message': 'Shutdown is disabled in cloud mode'}), 403
    RUNNER.stop_event.set()

    def shutdown():
        time.sleep(0.5)  # Brief delay to allow response to be sent
        os._exit(0)      # Force exit the entire program

    threading.Thread(target=shutdown, daemon=True).start()
    return jsonify({'success': True, 'message': 'Server shutting down'})


@app.route('/api/refresh')
@require_auth
def refresh_data():
    """
    Fetch the real account's cash, holdings, prices and options from Robinhood
    into the dashboard state. Works whether or not the bot is running.
    """
    try:
        if not (os.getenv('ROBINHOOD_USERNAME') and os.getenv('ROBINHOOD_PASSWORD')):
            return jsonify({
                'success': False,
                'error': 'Missing ROBINHOOD_USERNAME or ROBINHOOD_PASSWORD environment variables'
            }), 400
        if not ensure_logged_in():
            return jsonify({
                'success': False,
                'error': 'Not logged into Robinhood. Click "Connect Robinhood" to authenticate.',
                'needs_auth': True
            }), 401

        print("Fetching account profile...")
        try:
            account = BROKER.account()
        except RuntimeError:
            return jsonify({'success': False, 'error': 'Failed to fetch account profile'}), 500

        configured_stocks = get_configured_stocks()
        holdings, holdings_info = BROKER.holdings_detail(configured_stocks)
        prices = BROKER.latest_prices(list(holdings))
        options_data = BROKER.options_positions()

        RUNNER.update(holdings=holdings, prices=prices, cash=account['cash'], equity=account['equity'],
                      options=options_data)
        RUNNER.set(holdings_info=holdings_info, configured_stocks=configured_stocks)
        return jsonify({'success': True, 'message': f'Found {len(options_data)} options'})

    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"❌ Refresh failed: {e}")
        return jsonify({'error': 'Could not refresh account data. See the server log for details.'}), 500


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
    
    # robin-stocks before 3.1 crashes on Robinhood's device-approval login with KeyError: 'detail'
    try:
        from importlib.metadata import version as _pkg_version
        _rs_version = _pkg_version('robin-stocks')
        if tuple(int(p) for p in _rs_version.split('.')[:2] if p.isdigit()) < (3, 1):
            print(f"❌ robin-stocks {_rs_version} is too old: Robinhood logins will fail with 'detail'.")
            print("   Run: pip install -r requirements.txt")
            print()
    except Exception:
        pass
    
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
        print("Closing the browser tab does NOT stop the bot; close this window to stop it.")
    
    print("=" * 60)
    
    # Start browser opener in background thread (local mode only)
    if not IS_CLOUD:
        browser_thread = threading.Thread(target=open_browser, daemon=True)
        browser_thread.start()
    
    # Optionally start the bot on boot, so restarts and redeploys don't leave it stopped
    if os.getenv('AUTO_START_BOT', '').lower() in ('1', 'true', 'yes'):
        print("▶️  AUTO_START_BOT is on - starting trading bot")
        started, message = RUNNER.start()
        if not started:
            print(f"   Not started: {message}")
    
    # Run Flask web server
    # Locally, listen on this computer only; set HOST=0.0.0.0 to allow other devices
    # on your network. Cloud hosts need 0.0.0.0. debug=False because we run our own threads.
    host = os.getenv('HOST', '0.0.0.0' if IS_CLOUD else '127.0.0.1')
    app.run(host=host, port=PORT, debug=False)
