from flask_wtf import FlaskForm
from wtforms import PasswordField, StringField
from wtforms.validators import DataRequired, Length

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
