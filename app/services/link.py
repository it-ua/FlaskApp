"""Full links for the command line and messages: Flask url_for with SERVER_NAME and PREFERRED_URL_SCHEME."""

from flask import url_for

from app.models import TokenPurpose

PASSWORD_ENDPOINTS = {
    TokenPurpose.INVITE: "auth.accept_invite",
    TokenPurpose.PASSWORD_RESET: "auth.reset_password",
}


def password_link(raw: str, purpose: TokenPurpose) -> str:
    return url_for(PASSWORD_ENDPOINTS[purpose], token=raw, _external=True)
