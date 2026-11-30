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
from tradingbot.strategy import TradingStrategy
from tradingbot.engine import decide
from tradingbot.risk import PDTGuard, DailyLossGuard
from tradingbot.secret_store import SecretStore, SECRET_KEYS
from tradingbot.web_security import LoginRateLimiter, same_origin
from tradingbot.storage import Store
from tradingbot.paper import PaperPortfolio, InsufficientFunds
from tradingbot.performance import summarize
from tradingbot.rh_auth import RobinhoodLogin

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
    
    return render_template('settings.html')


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
        started, message = start_bot_thread()
        if not started:
            print(f"   Not started: {message}")
    
    # Run Flask web server
    # Locally, listen on this computer only; set HOST=0.0.0.0 to allow other devices
    # on your network. Cloud hosts need 0.0.0.0. debug=False because we run our own threads.
    host = os.getenv('HOST', '0.0.0.0' if IS_CLOUD else '127.0.0.1')
    app.run(host=host, port=PORT, debug=False)
