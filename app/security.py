"""Work behind the reverse proxy in front of production.

Security headers (CSP, HSTS, nosniff, framing, Referrer-Policy) and the allowed Host are set on the proxy.
"""

from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix


def init_app(app: Flask) -> None:
    if app.config["BEHIND_PROXY"]:
        # Exactly one proxy (Nginx or Traefik): trust only the values it appended
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
