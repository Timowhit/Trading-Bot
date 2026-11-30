"""Installable web app: manifest, service worker and generated icons."""

from flask import Blueprint, current_app

bp = Blueprint('pwa', __name__)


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


@bp.route('/manifest.json')
def pwa_manifest():
    """Serve the PWA manifest file."""
    return current_app.response_class(
        response=PWA_MANIFEST,
        status=200,
        mimetype='application/manifest+json'
    )


@bp.route('/sw.js')
def service_worker():
    """Serve the service worker JavaScript."""
    return current_app.response_class(
        response=SERVICE_WORKER_JS,
        status=200,
        mimetype='application/javascript'
    )


@bp.route('/icon-192.png')
def icon_192():
    """Serve 192x192 app icon."""
    try:
        # Try to use cairosvg if available for better quality
        import cairosvg
        svg_data = generate_icon_svg(192)
        png_data = cairosvg.svg2png(bytestring=svg_data.encode())
        return current_app.response_class(response=png_data, status=200, mimetype='image/png')
    except ImportError:
        # Fallback: serve SVG with PNG mimetype (works in most cases)
        svg_data = generate_icon_svg(192)
        return current_app.response_class(response=svg_data, status=200, mimetype='image/svg+xml')


@bp.route('/icon-512.png')
def icon_512():
    """Serve 512x512 app icon."""
    try:
        import cairosvg
        svg_data = generate_icon_svg(512)
        png_data = cairosvg.svg2png(bytestring=svg_data.encode())
        return current_app.response_class(response=png_data, status=200, mimetype='image/png')
    except ImportError:
        svg_data = generate_icon_svg(512)
        return current_app.response_class(response=svg_data, status=200, mimetype='image/svg+xml')
