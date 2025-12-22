#!/usr/bin/env python3
"""
Trading Bot Dashboard - Cloud Edition
======================================
A simplified, cloud-ready trading bot with built-in authentication.

Deploy to: Railway, Render, DigitalOcean, AWS, etc.

Environment Variables Required:
    ROBINHOOD_USERNAME  - Your Robinhood email
    ROBINHOOD_PASSWORD  - Your Robinhood password  
    DASHBOARD_PASSWORD  - Password to access the web dashboard
    
Optional:
    PORT                - Server port (default: 5000)
    FLASK_SECRET_KEY    - Session secret (auto-generated if not set)
"""

import os
import json
import time
import threading
import datetime as dt
import hashlib
import secrets
from functools import wraps

from flask import Flask, render_template_string, jsonify, request, redirect, session
import robin_stocks.robinhood as rh
from dotenv import load_dotenv

# Load .env file if it exists (for local development)
load_dotenv()

# ============================================================================
# CONFIGURATION
# ============================================================================

app = Flask(__name__)
app.secret_key = os.getenv('FLASK_SECRET_KEY', secrets.token_hex(32))
app.config['SESSION_COOKIE_SECURE'] = False  # Set True if using HTTPS
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['PERMANENT_SESSION_LIFETIME'] = 86400  # 24 hours

# Server port (Railway/Render use PORT env variable)
PORT = int(os.getenv('PORT', 5000))

# Settings file path
SETTINGS_FILE = 'bot_settings.json'

# Thread lock for bot state
state_lock = threading.Lock()

# Global bot state
bot_state = {
    'running': False,
    'equity': 0,
    'cash': 0,
    'holdings': [],
    'signals': [],
    'last_update': None,
    'error': None
}

# Price history for SMA calculation
price_history = {}

# ============================================================================
# AUTHENTICATION
# ============================================================================

def get_password():
    """Get dashboard password from environment."""
    return os.getenv('DASHBOARD_PASSWORD', '')

def verify_password(password):
    """Verify password against stored value."""
    correct = get_password()
    if not correct:
        return True  # No password set = allow access
    return password == correct

def is_authenticated():
    """Check if current session is authenticated."""
    if not get_password():
        return True  # No password = always authenticated
    return session.get('authenticated', False)

def require_auth(f):
    """Decorator to require authentication."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not is_authenticated():
            if request.path.startswith('/api/'):
                return jsonify({'error': 'Not authenticated'}), 401
            return redirect('/login')
        return f(*args, **kwargs)
    return decorated

# ============================================================================
# SETTINGS
# ============================================================================

DEFAULT_SETTINGS = {
    'stocks': ['SPY', 'QQQ', 'VTI'],
    'trading_buffer': 0.02,
    'sma_window': 12,
    'max_cash_per_stock': 0.25,
    'min_shares_to_buy': 1,
    'check_interval': 30
}

def load_settings():
    """Load settings from file or return defaults."""
    try:
        with open(SETTINGS_FILE, 'r') as f:
            settings = json.load(f)
            return {**DEFAULT_SETTINGS, **settings}
    except:
        return DEFAULT_SETTINGS.copy()

def save_settings(settings):
    """Save settings to file."""
    with open(SETTINGS_FILE, 'w') as f:
        json.dump(settings, f, indent=2)

# ============================================================================
# ROBINHOOD TRADING LOGIC
# ============================================================================

def login_robinhood():
    """Login to Robinhood."""
    username = os.getenv('ROBINHOOD_USERNAME')
    password = os.getenv('ROBINHOOD_PASSWORD')
    
    if not username or not password:
        raise Exception("ROBINHOOD_USERNAME and ROBINHOOD_PASSWORD required")
    
    rh.authentication.login(username, password, store_session=True)

def get_portfolio_data():
    """Fetch portfolio data from Robinhood."""
    try:
        login_robinhood()
        
        profile = rh.profiles.load_portfolio_profile()
        equity = float(profile.get('equity', 0))
        
        account = rh.profiles.load_account_profile()
        cash = float(account.get('buying_power', 0))
        
        positions = rh.account.get_open_stock_positions()
        holdings = []
        
        for pos in positions:
            if float(pos.get('quantity', 0)) > 0:
                symbol = rh.stocks.get_symbol_by_url(pos.get('instrument'))
                quote = rh.stocks.get_latest_price(symbol)[0]
                holdings.append({
                    'symbol': symbol,
                    'quantity': float(pos.get('quantity', 0)),
                    'avg_cost': float(pos.get('average_buy_price', 0)),
                    'current_price': float(quote) if quote else 0
                })
        
        return {
            'equity': round(equity, 2),
            'cash': round(cash, 2),
            'holdings': holdings
        }
    except Exception as e:
        raise Exception(f"Failed to fetch portfolio: {str(e)}")

def calculate_sma(symbol, window):
    """Calculate Simple Moving Average for a symbol."""
    if symbol not in price_history:
        return None
    
    prices = price_history[symbol]
    if len(prices) < window:
        return None
    
    return sum(prices[-window:]) / window

def check_signals(settings):
    """Check for buy/sell signals based on SMA strategy."""
    signals = []
    
    try:
        login_robinhood()
        
        for symbol in settings['stocks']:
            quote = rh.stocks.get_latest_price(symbol)[0]
            if not quote:
                continue
            
            price = float(quote)
            
            # Update price history
            if symbol not in price_history:
                price_history[symbol] = []
            price_history[symbol].append(price)
            
            # Keep only needed history
            max_history = settings['sma_window'] + 10
            if len(price_history[symbol]) > max_history:
                price_history[symbol] = price_history[symbol][-max_history:]
            
            # Calculate SMA
            sma = calculate_sma(symbol, settings['sma_window'])
            if sma is None:
                signals.append({
                    'symbol': symbol,
                    'price': round(price, 2),
                    'signal': 'WAIT',
                    'reason': f'Building SMA ({len(price_history[symbol])}/{settings["sma_window"]})'
                })
                continue
            
            buffer = settings['trading_buffer']
            
            # Check for signals
            if price < sma * (1 - buffer):
                signal = 'BUY'
                reason = f'Price ${price:.2f} < SMA ${sma:.2f} (buffer: {buffer*100:.1f}%)'
            elif price > sma * (1 + buffer):
                signal = 'SELL'
                reason = f'Price ${price:.2f} > SMA ${sma:.2f} (buffer: {buffer*100:.1f}%)'
            else:
                signal = 'HOLD'
                reason = f'Price ${price:.2f} near SMA ${sma:.2f}'
            
            signals.append({
                'symbol': symbol,
                'price': round(price, 2),
                'sma': round(sma, 2),
                'signal': signal,
                'reason': reason
            })
    
    except Exception as e:
        print(f"Error checking signals: {e}")
    
    return signals

def execute_trade(symbol, signal, settings):
    """Execute a buy or sell trade."""
    try:
        login_robinhood()
        
        if signal == 'BUY':
            account = rh.profiles.load_account_profile()
            cash = float(account.get('buying_power', 0))
            max_spend = cash * settings['max_cash_per_stock']
            
            quote = rh.stocks.get_latest_price(symbol)[0]
            price = float(quote)
            
            shares = int(max_spend / price)
            if shares >= settings['min_shares_to_buy']:
                result = rh.orders.order_buy_market(symbol, shares)
                return {'success': True, 'action': 'BUY', 'shares': shares, 'symbol': symbol}
        
        elif signal == 'SELL':
            positions = rh.account.get_open_stock_positions()
            for pos in positions:
                pos_symbol = rh.stocks.get_symbol_by_url(pos.get('instrument'))
                if pos_symbol == symbol:
                    shares = float(pos.get('quantity', 0))
                    if shares > 0:
                        result = rh.orders.order_sell_market(symbol, int(shares))
                        return {'success': True, 'action': 'SELL', 'shares': int(shares), 'symbol': symbol}
        
        return {'success': False, 'reason': 'No action taken'}
    
    except Exception as e:
        return {'success': False, 'error': str(e)}

def bot_loop():
    """Main trading bot loop."""
    global bot_state
    
    settings = load_settings()
    
    while True:
        with state_lock:
            if not bot_state['running']:
                break
        
        try:
            # Check if market is open (simplified check)
            now = dt.datetime.now()
            if now.weekday() >= 5:  # Weekend
                time.sleep(60)
                continue
            
            hour = now.hour
            if hour < 9 or hour >= 16:  # Outside market hours (EST approximation)
                time.sleep(60)
                continue
            
            # Get portfolio data
            portfolio = get_portfolio_data()
            
            # Check signals
            signals = check_signals(settings)
            
            # Execute trades for BUY/SELL signals
            for sig in signals:
                if sig['signal'] in ['BUY', 'SELL']:
                    result = execute_trade(sig['symbol'], sig['signal'], settings)
                    sig['trade_result'] = result
            
            # Update state
            with state_lock:
                bot_state['equity'] = portfolio['equity']
                bot_state['cash'] = portfolio['cash']
                bot_state['holdings'] = portfolio['holdings']
                bot_state['signals'] = signals
                bot_state['last_update'] = dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                bot_state['error'] = None
        
        except Exception as e:
            with state_lock:
                bot_state['error'] = str(e)
            print(f"Bot error: {e}")
        
        time.sleep(settings.get('check_interval', 30))

# ============================================================================
# HTML TEMPLATES
# ============================================================================

LOGIN_HTML = '''
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Login - Trading Bot</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, system-ui, sans-serif;
            background: linear-gradient(135deg, #1a1a2e, #16213e);
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 20px;
        }
        .card {
            background: rgba(255,255,255,0.05);
            padding: 40px;
            border-radius: 16px;
            width: 100%;
            max-width: 380px;
            border: 1px solid rgba(255,255,255,0.1);
        }
        h1 { color: #00d4ff; text-align: center; margin-bottom: 30px; }
        input {
            width: 100%;
            padding: 14px;
            margin-bottom: 15px;
            border: 1px solid rgba(255,255,255,0.2);
            border-radius: 8px;
            background: rgba(0,0,0,0.3);
            color: #fff;
            font-size: 16px;
        }
        button {
            width: 100%;
            padding: 14px;
            background: linear-gradient(90deg, #00d4ff, #00ff88);
            border: none;
            border-radius: 8px;
            color: #000;
            font-weight: 600;
            cursor: pointer;
            font-size: 16px;
        }
        .error { color: #ff5252; text-align: center; margin-bottom: 15px; }
    </style>
</head>
<body>
    <div class="card">
        <h1>🔐 Trading Bot</h1>
        <div id="error" class="error"></div>
        <form onsubmit="login(event)">
            <input type="password" id="password" placeholder="Enter password" required>
            <button type="submit">Login</button>
        </form>
    </div>
    <script>
        async function login(e) {
            e.preventDefault();
            const res = await fetch('/api/login', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({password: document.getElementById('password').value})
            });
            const data = await res.json();
            if (data.success) {
                window.location.href = '/';
            } else {
                document.getElementById('error').textContent = 'Invalid password';
            }
        }
    </script>
</body>
</html>
'''

DASHBOARD_HTML = '''
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="theme-color" content="#1a1a2e">
    <meta name="apple-mobile-web-app-capable" content="yes">
    <link rel="manifest" href="/manifest.json">
    <title>Trading Bot</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, system-ui, sans-serif;
            background: linear-gradient(135deg, #1a1a2e, #16213e);
            color: #e0e0e0;
            min-height: 100vh;
            padding: 15px;
        }
        .container { max-width: 800px; margin: 0 auto; }
        
        header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 20px;
            flex-wrap: wrap;
            gap: 10px;
        }
        h1 { color: #00d4ff; font-size: 1.5rem; }
        
        .btn {
            padding: 10px 20px;
            border: none;
            border-radius: 8px;
            font-weight: 600;
            cursor: pointer;
            font-size: 14px;
        }
        .btn-start { background: #00c853; color: #000; }
        .btn-stop { background: #ff5252; color: #fff; }
        .btn-settings { background: rgba(255,255,255,0.1); color: #fff; }
        
        .card {
            background: rgba(255,255,255,0.05);
            border-radius: 12px;
            padding: 20px;
            margin-bottom: 15px;
            border: 1px solid rgba(255,255,255,0.1);
        }
        .card h2 { color: #00d4ff; font-size: 1rem; margin-bottom: 15px; }
        
        .stats {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
            gap: 15px;
        }
        .stat { text-align: center; }
        .stat-value { font-size: 1.5rem; font-weight: 700; color: #00ff88; }
        .stat-label { font-size: 0.8rem; color: #888; }
        
        .status-badge {
            display: inline-block;
            padding: 4px 12px;
            border-radius: 20px;
            font-size: 0.8rem;
            font-weight: 600;
        }
        .status-running { background: rgba(0,200,83,0.2); color: #00c853; }
        .status-stopped { background: rgba(255,82,82,0.2); color: #ff5252; }
        
        table { width: 100%; border-collapse: collapse; }
        th, td { padding: 10px; text-align: left; border-bottom: 1px solid rgba(255,255,255,0.1); }
        th { color: #888; font-size: 0.8rem; }
        
        .signal-buy { color: #00c853; }
        .signal-sell { color: #ff5252; }
        .signal-hold { color: #888; }
        
        .error-box {
            background: rgba(255,82,82,0.1);
            border: 1px solid rgba(255,82,82,0.3);
            padding: 15px;
            border-radius: 8px;
            color: #ff5252;
            margin-bottom: 15px;
        }
        
        @media (max-width: 500px) {
            .stats { grid-template-columns: repeat(2, 1fr); }
        }
    </style>
</head>
<body>
    <div class="container">
        <header>
            <h1>🤖 Trading Bot</h1>
            <div>
                <span id="status" class="status-badge status-stopped">Stopped</span>
                <button id="toggleBtn" class="btn btn-start" onclick="toggleBot()">Start Bot</button>
                <button class="btn btn-settings" onclick="location.href='/settings'">⚙️</button>
            </div>
        </header>
        
        <div id="error" class="error-box" style="display:none;"></div>
        
        <div class="card">
            <h2>📊 Portfolio</h2>
            <div class="stats">
                <div class="stat">
                    <div class="stat-value" id="equity">$0</div>
                    <div class="stat-label">Total Equity</div>
                </div>
                <div class="stat">
                    <div class="stat-value" id="cash">$0</div>
                    <div class="stat-label">Buying Power</div>
                </div>
                <div class="stat">
                    <div class="stat-value" id="positions">0</div>
                    <div class="stat-label">Positions</div>
                </div>
                <div class="stat">
                    <div class="stat-value" id="lastUpdate">-</div>
                    <div class="stat-label">Last Update</div>
                </div>
            </div>
        </div>
        
        <div class="card">
            <h2>📈 Signals</h2>
            <table>
                <thead>
                    <tr><th>Symbol</th><th>Price</th><th>SMA</th><th>Signal</th></tr>
                </thead>
                <tbody id="signalsTable">
                    <tr><td colspan="4" style="color:#888;">No signals yet</td></tr>
                </tbody>
            </table>
        </div>
        
        <div class="card">
            <h2>💼 Holdings</h2>
            <table>
                <thead>
                    <tr><th>Symbol</th><th>Shares</th><th>Avg Cost</th><th>Current</th></tr>
                </thead>
                <tbody id="holdingsTable">
                    <tr><td colspan="4" style="color:#888;">No positions</td></tr>
                </tbody>
            </table>
        </div>
    </div>
    
    <script>
        let isRunning = false;
        
        async function fetchStatus() {
            try {
                const res = await fetch('/api/status');
                const data = await res.json();
                
                isRunning = data.running;
                
                // Update status badge
                const status = document.getElementById('status');
                const btn = document.getElementById('toggleBtn');
                if (isRunning) {
                    status.textContent = 'Running';
                    status.className = 'status-badge status-running';
                    btn.textContent = 'Stop Bot';
                    btn.className = 'btn btn-stop';
                } else {
                    status.textContent = 'Stopped';
                    status.className = 'status-badge status-stopped';
                    btn.textContent = 'Start Bot';
                    btn.className = 'btn btn-start';
                }
                
                // Update stats
                document.getElementById('equity').textContent = '$' + (data.equity || 0).toLocaleString();
                document.getElementById('cash').textContent = '$' + (data.cash || 0).toLocaleString();
                document.getElementById('positions').textContent = (data.holdings || []).length;
                document.getElementById('lastUpdate').textContent = data.last_update ? 
                    data.last_update.split(' ')[1] : '-';
                
                // Update signals table
                const signals = data.signals || [];
                const signalsHtml = signals.length ? signals.map(s => `
                    <tr>
                        <td>${s.symbol}</td>
                        <td>$${s.price}</td>
                        <td>${s.sma ? '$'+s.sma : '-'}</td>
                        <td class="signal-${s.signal.toLowerCase()}">${s.signal}</td>
                    </tr>
                `).join('') : '<tr><td colspan="4" style="color:#888;">No signals yet</td></tr>';
                document.getElementById('signalsTable').innerHTML = signalsHtml;
                
                // Update holdings table
                const holdings = data.holdings || [];
                const holdingsHtml = holdings.length ? holdings.map(h => `
                    <tr>
                        <td>${h.symbol}</td>
                        <td>${h.quantity}</td>
                        <td>$${h.avg_cost.toFixed(2)}</td>
                        <td>$${h.current_price.toFixed(2)}</td>
                    </tr>
                `).join('') : '<tr><td colspan="4" style="color:#888;">No positions</td></tr>';
                document.getElementById('holdingsTable').innerHTML = holdingsHtml;
                
                // Show/hide error
                const errorBox = document.getElementById('error');
                if (data.error) {
                    errorBox.textContent = data.error;
                    errorBox.style.display = 'block';
                } else {
                    errorBox.style.display = 'none';
                }
                
            } catch (e) {
                console.error('Failed to fetch status:', e);
            }
        }
        
        async function toggleBot() {
            const action = isRunning ? 'stop' : 'start';
            await fetch('/api/bot/' + action, {method: 'POST'});
            fetchStatus();
        }
        
        // Initial fetch and auto-refresh
        fetchStatus();
        setInterval(fetchStatus, 5000);
        
        // Register service worker for PWA
        if ('serviceWorker' in navigator) {
            navigator.serviceWorker.register('/sw.js');
        }
    </script>
</body>
</html>
'''

SETTINGS_HTML = '''
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Settings - Trading Bot</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, system-ui, sans-serif;
            background: linear-gradient(135deg, #1a1a2e, #16213e);
            color: #e0e0e0;
            min-height: 100vh;
            padding: 15px;
        }
        .container { max-width: 600px; margin: 0 auto; }
        
        header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 20px;
        }
        h1 { color: #00d4ff; font-size: 1.5rem; }
        
        .btn {
            padding: 10px 20px;
            border: none;
            border-radius: 8px;
            font-weight: 600;
            cursor: pointer;
            text-decoration: none;
        }
        .btn-save { background: #00c853; color: #000; }
        .btn-back { background: rgba(255,255,255,0.1); color: #fff; }
        
        .card {
            background: rgba(255,255,255,0.05);
            border-radius: 12px;
            padding: 20px;
            margin-bottom: 15px;
            border: 1px solid rgba(255,255,255,0.1);
        }
        .card h2 { color: #00d4ff; font-size: 1rem; margin-bottom: 15px; }
        
        .form-group { margin-bottom: 15px; }
        label { display: block; margin-bottom: 5px; color: #888; font-size: 0.9rem; }
        input {
            width: 100%;
            padding: 12px;
            border: 1px solid rgba(255,255,255,0.2);
            border-radius: 8px;
            background: rgba(0,0,0,0.3);
            color: #fff;
            font-size: 16px;
        }
        .help { font-size: 0.8rem; color: #666; margin-top: 5px; }
        
        .success { 
            background: rgba(0,200,83,0.1);
            padding: 12px;
            border-radius: 8px;
            color: #00c853;
            margin-bottom: 15px;
            display: none;
        }
    </style>
</head>
<body>
    <div class="container">
        <header>
            <h1>⚙️ Settings</h1>
            <div>
                <button class="btn btn-save" onclick="saveSettings()">Save</button>
                <a href="/" class="btn btn-back">← Back</a>
            </div>
        </header>
        
        <div id="success" class="success">✓ Settings saved!</div>
        
        <div class="card">
            <h2>📊 Stocks to Monitor</h2>
            <div class="form-group">
                <label>Stock Symbols</label>
                <input type="text" id="stocks" placeholder="SPY, QQQ, AAPL">
                <div class="help">Comma-separated list of stock symbols</div>
            </div>
        </div>
        
        <div class="card">
            <h2>📈 Trading Parameters</h2>
            <div class="form-group">
                <label>Trading Buffer (%)</label>
                <input type="number" id="buffer" step="0.1" min="0.5" max="10" value="2">
                <div class="help">Price must deviate this % from SMA to trigger trade</div>
            </div>
            <div class="form-group">
                <label>SMA Window</label>
                <input type="number" id="sma" min="5" max="50" value="12">
                <div class="help">Number of price points for moving average</div>
            </div>
            <div class="form-group">
                <label>Max Position Size (%)</label>
                <input type="number" id="maxPos" step="1" min="5" max="50" value="25">
                <div class="help">Max % of cash to use per trade</div>
            </div>
            <div class="form-group">
                <label>Check Interval (seconds)</label>
                <input type="number" id="interval" min="15" max="300" value="30">
                <div class="help">How often to check prices</div>
            </div>
        </div>
    </div>
    
    <script>
        async function loadSettings() {
            const res = await fetch('/api/settings');
            const s = await res.json();
            document.getElementById('stocks').value = (s.stocks || []).join(', ');
            document.getElementById('buffer').value = (s.trading_buffer || 0.02) * 100;
            document.getElementById('sma').value = s.sma_window || 12;
            document.getElementById('maxPos').value = (s.max_cash_per_stock || 0.25) * 100;
            document.getElementById('interval').value = s.check_interval || 30;
        }
        
        async function saveSettings() {
            const settings = {
                stocks: document.getElementById('stocks').value.split(',').map(s => s.trim().toUpperCase()).filter(s => s),
                trading_buffer: parseFloat(document.getElementById('buffer').value) / 100,
                sma_window: parseInt(document.getElementById('sma').value),
                max_cash_per_stock: parseFloat(document.getElementById('maxPos').value) / 100,
                check_interval: parseInt(document.getElementById('interval').value)
            };
            
            await fetch('/api/settings', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify(settings)
            });
            
            document.getElementById('success').style.display = 'block';
            setTimeout(() => document.getElementById('success').style.display = 'none', 3000);
        }
        
        loadSettings();
    </script>
</body>
</html>
'''

# ============================================================================
# ROUTES
# ============================================================================

@app.route('/login')
def login_page():
    if is_authenticated():
        return redirect('/')
    return render_template_string(LOGIN_HTML)

@app.route('/api/login', methods=['POST'])
def api_login():
    data = request.json
    if verify_password(data.get('password', '')):
        session['authenticated'] = True
        session.permanent = True
        return jsonify({'success': True})
    return jsonify({'success': False})

@app.route('/api/logout', methods=['POST'])
@require_auth
def api_logout():
    session.clear()
    return jsonify({'success': True})

@app.route('/')
@require_auth
def dashboard():
    return render_template_string(DASHBOARD_HTML)

@app.route('/settings')
@require_auth  
def settings():
    return render_template_string(SETTINGS_HTML)

@app.route('/api/status')
@require_auth
def api_status():
    with state_lock:
        return jsonify(bot_state.copy())

@app.route('/api/settings', methods=['GET', 'POST'])
@require_auth
def api_settings():
    if request.method == 'POST':
        settings = request.json
        save_settings(settings)
        return jsonify({'success': True})
    return jsonify(load_settings())

@app.route('/api/bot/start', methods=['POST'])
@require_auth
def start_bot():
    global bot_state
    with state_lock:
        if bot_state['running']:
            return jsonify({'success': False, 'message': 'Already running'})
        bot_state['running'] = True
    
    thread = threading.Thread(target=bot_loop, daemon=True)
    thread.start()
    return jsonify({'success': True})

@app.route('/api/bot/stop', methods=['POST'])
@require_auth
def stop_bot():
    global bot_state
    with state_lock:
        bot_state['running'] = False
    return jsonify({'success': True})

@app.route('/api/refresh', methods=['POST'])
@require_auth
def refresh():
    global bot_state
    try:
        portfolio = get_portfolio_data()
        with state_lock:
            bot_state['equity'] = portfolio['equity']
            bot_state['cash'] = portfolio['cash']
            bot_state['holdings'] = portfolio['holdings']
            bot_state['last_update'] = dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

# PWA Support
@app.route('/manifest.json')
def manifest():
    return jsonify({
        "name": "Trading Bot",
        "short_name": "TradingBot",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#1a1a2e",
        "theme_color": "#00d4ff"
    })

@app.route('/sw.js')
def service_worker():
    return app.response_class(
        response="self.addEventListener('fetch', e => e.respondWith(fetch(e.request)));",
        mimetype='application/javascript'
    )

# ============================================================================
# MAIN
# ============================================================================

if __name__ == '__main__':
    print("\n" + "="*50)
    print("🤖 TRADING BOT - CLOUD EDITION")
    print("="*50)
    
    # Check for required environment variables
    if not os.getenv('ROBINHOOD_USERNAME') or not os.getenv('ROBINHOOD_PASSWORD'):
        print("\n⚠️  WARNING: ROBINHOOD_USERNAME and ROBINHOOD_PASSWORD not set!")
        print("   Set these environment variables to enable trading.\n")
    
    if not os.getenv('DASHBOARD_PASSWORD'):
        print("\n⚠️  WARNING: DASHBOARD_PASSWORD not set!")
        print("   Anyone can access your dashboard without a password.\n")
    else:
        print("\n✓ Dashboard password protection enabled\n")
    
    print(f"🌐 Starting server on port {PORT}...")
    print(f"   Local:   http://127.0.0.1:{PORT}")
    print(f"   Network: http://0.0.0.0:{PORT}")
    print("\n" + "="*50 + "\n")
    
    app.run(host='0.0.0.0', port=PORT, debug=False)
