from flask_wtf import FlaskForm

# SelectChoice: new in WTForms 3.3 (tuples are deprecated); the typeshed stubs pyright uses lack it yet
from wtforms import Field, Form, SelectChoice, SelectField, StringField  # pyright: ignore[reportAttributeAccessIssue]
from wtforms.validators import DataRequired, ValidationError

from app.models import Role
from app.models.user import is_valid_email, is_valid_name

ROLE_CHOICES = [SelectChoice(Role.USER.value, "Користувач"), SelectChoice(Role.ADMIN.value, "Адміністратор")]


def normalize(value: object) -> object:
    """Logins and emails are kept in lowercase without spaces around (as the model stores them)."""
    return value.strip().lower() if isinstance(value, str) else value


def valid_name(form: Form, field: Field) -> None:
    if not is_valid_name(field.data):
        raise ValidationError("Від 3 до 32 символів: латинські літери, цифри, крапка, _ і -.")


def valid_email(form: Form, field: Field) -> None:
    if not is_valid_email(field.data):
        raise ValidationError("Некоректний email.")


class UserForm(FlaskForm):
    """An account as an administrator sets it: login, email, role (no password: the user sets it from a link)."""

    name = StringField("Логін", filters=[normalize], validators=[DataRequired("Введіть логін."), valid_name])
    email = StringField("Email", filters=[normalize], validators=[DataRequired("Введіть email."), valid_email])
    role = SelectField("Роль", choices=ROLE_CHOICES, default=Role.USER.value)
