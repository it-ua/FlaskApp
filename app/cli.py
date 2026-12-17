"""Command line: `flask users ...`."""

import click
from flask.cli import AppGroup

from app.models import Role, TokenPurpose, User
from app.models.token import LIFETIMES
from app.services.link import password_link
from app.services.user import UserError, create_user, find_by_login, issue_password_reset, reissue_invite

users = AppGroup("users", help="Manage users.")

LABELS = {TokenPurpose.INVITE: "Invitation link", TokenPurpose.PASSWORD_RESET: "Password reset link"}


def echo_link(raw: str, purpose: TokenPurpose) -> None:
    minutes = int(LIFETIMES[purpose].total_seconds() // 60)
    lifetime = f"{minutes // 60} hours" if minutes >= 60 else f"{minutes} minutes"
    click.echo(f"{LABELS[purpose]}: {password_link(raw, purpose)}")
    click.echo(f"Valid for {lifetime}, works once. Pass it to the user over a trusted channel.")


def find_or_fail(login: str) -> User:
    user = find_by_login(login)
    if user is None:
        raise click.ClickException("user not found")
    return user


@users.command("create-admin")
@click.argument("name")
@click.argument("email")
def create_admin(name: str, email: str) -> None:
    """Create an administrator without a password and print the invitation link."""
    try:
        user, raw = create_user(name, email, Role.ADMIN)
    except UserError as error:
        raise click.ClickException(str(error)) from error
    click.echo(f"Administrator {user.name} <{user.email}> created.")
    echo_link(raw, TokenPurpose.INVITE)


@users.command("invite")
@click.argument("login")
def invite(login: str) -> None:
    """New invitation link for a user (by name or email) who has not set a password yet."""
    try:
        raw = reissue_invite(find_or_fail(login))
    except UserError as error:
        raise click.ClickException(str(error)) from error
    echo_link(raw, TokenPurpose.INVITE)


@users.command("reset-link")
@click.argument("login")
def reset_link(login: str) -> None:
    """Password reset link for a user (by name or email); the current password works until the link is used."""
    try:
        raw = issue_password_reset(find_or_fail(login))
    except UserError as error:
        raise click.ClickException(str(error)) from error
    echo_link(raw, TokenPurpose.PASSWORD_RESET)
