from flask import current_app
from flask_wtf import FlaskForm
from wtforms import Field, Form, PasswordField, StringField
from wtforms.validators import DataRequired, EqualTo, Length, ValidationError

from app.models.user import EMAIL_MAX_LENGTH, PASSWORD_MAX_LENGTH


class LoginForm(FlaskForm):
    login = StringField(
        "Логін або email",
        validators=[DataRequired("Введіть логін або email."), Length(max=EMAIL_MAX_LENGTH)],
    )
    password = PasswordField(
        "Пароль",
        validators=[DataRequired("Введіть пароль."), Length(max=PASSWORD_MAX_LENGTH)],
    )


def min_password_length(form: Form, field: Field) -> None:
    """PASSWORD_MIN_LENGTH is configurable, so it is read at validation time."""
    minimum = current_app.config["PASSWORD_MIN_LENGTH"]
    if len(field.data or "") < minimum:
        raise ValidationError(f"Пароль має містити щонайменше {minimum} символів.")


class SetPasswordForm(FlaskForm):
    password = PasswordField(
        "Новий пароль",
        validators=[DataRequired("Введіть пароль."), min_password_length, Length(max=PASSWORD_MAX_LENGTH)],
    )
    confirm = PasswordField(
        "Повторіть пароль",
        validators=[DataRequired("Повторіть пароль."), EqualTo("password", "Паролі не збігаються.")],
    )


class ForgotPasswordForm(FlaskForm):
    login = StringField(
        "Логін або email",
        validators=[DataRequired("Введіть логін або email."), Length(max=EMAIL_MAX_LENGTH)],
    )
