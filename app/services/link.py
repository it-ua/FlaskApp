"""Full links for messages and the command line, built from PUBLIC_URL only.

Not from the request's Host: a wrong proxy setting must never put another site's address into a link.
Works without a request (the command line), where url_for cannot build external URLs.
"""

from urllib.parse import urlsplit

from flask import current_app

from app.models import TokenPurpose

PASSWORD_ENDPOINTS = {
    TokenPurpose.INVITE: "auth.accept_invite",
    TokenPurpose.PASSWORD_RESET: "auth.reset_password",
}


def external_url(endpoint: str, **values: str) -> str:
    public = urlsplit(current_app.config["PUBLIC_URL"])
    adapter = current_app.url_map.bind(public.netloc, script_name=public.path or "/", url_scheme=public.scheme)
    return adapter.build(endpoint, values, force_external=True)


def password_link(raw: str, purpose: TokenPurpose) -> str:
    return external_url(PASSWORD_ENDPOINTS[purpose], token=raw)
