"""Command line: `flask users ...`."""

import click
from flask.cli import AppGroup

from app.models import Role, TokenPurpose
from app.models.token import LIFETIMES
from app.services.user import UserError, create_user, find_by_login, reissue_invite

users = AppGroup("users", help="Manage users.")


def echo_invitation(raw: str) -> None:
    hours = int(LIFETIMES[TokenPurpose.INVITE].total_seconds() // 3600)
    click.echo(f"Invitation token: {raw}")
    click.echo(f"Valid for {hours} hours. Pass it to the user over a trusted channel.")


@users.command("create-admin")
@click.argument("name")
@click.argument("email")
def create_admin(name: str, email: str) -> None:
    """Create an administrator without a password and print the invitation token."""
    try:
        user, raw = create_user(name, email, Role.ADMIN)
    except UserError as error:
        raise click.ClickException(str(error)) from error
    click.echo(f"Administrator {user.name} <{user.email}> created.")
    echo_invitation(raw)


@users.command("invite")
@click.argument("login")
def invite(login: str) -> None:
    """Issue a new invitation for a user (by name or email) who has not set a password yet."""
    user = find_by_login(login)
    if user is None:
        raise click.ClickException("user not found")
    try:
        raw = reissue_invite(user)
    except UserError as error:
        raise click.ClickException(str(error)) from error
    echo_invitation(raw)
