"""Installable web app: manifest, service worker and generated icons."""

from flask import Blueprint, current_app

bp = Blueprint('pwa', __name__)


PWA_MANIFEST = """{
    "name": "Robinhood Trading Bot",
    "short_name": "TradingBot",
    "description": "Real-time portfolio monitoring and automated trading",
    "start_url": "/",
    "display": "standalone",
    "background_color": "#1c1b19",
    "theme_color": "#2b6a62",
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
}"""


SERVICE_WORKER_JS = """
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
"""


def generate_icon_svg(size):
    """App icon: the feedback-loop mark (templates/_mark.html) on a flat verdigris tile."""
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24">
    <rect width="24" height="24" rx="5" fill="#2b6a62"/>
    <g transform="translate(3.6 3.6) scale(0.7)" fill="none" stroke="#f5f4ef" stroke-width="2"
       stroke-linecap="round" stroke-linejoin="round">
        <path d="M20.5 12a8.5 8.5 0 1 1-2.5-6"/>
        <path d="M18.6 2.6 18 6l-3.4-.6"/>
        <path d="M7.5 15.5h3v-3h3v-3h3"/>
    </g>
</svg>'''


@bp.route('/manifest.json')
def pwa_manifest():
    """Serve the PWA manifest file."""
    return current_app.response_class(response=PWA_MANIFEST, status=200, mimetype='application/manifest+json')


@bp.route('/sw.js')
def service_worker():
    """Serve the service worker JavaScript."""
    return current_app.response_class(response=SERVICE_WORKER_JS, status=200, mimetype='application/javascript')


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
