"""Form macros: WTForms fields rendered with daisyUI, errors, accessibility, CSRF."""

import re

import pytest
from flask import Flask, flash, render_template_string
from flask_wtf import FlaskForm

# WTForms ships no type hints; pyright's bundled stubs predate SelectChoice (WTForms 3.3)
from wtforms import (
    BooleanField,
    EmailField,
    PasswordField,
    SelectChoice,  # pyright: ignore[reportAttributeAccessIssue]
    SelectField,
)
from wtforms.validators import DataRequired

from tests.conftest import assert_tailwind_finds_classes

TEMPLATE = """{% from "macros/form.html" import field, button, form_tag %}{% from "macros/icon.html" import icon %}"""


class SampleForm(FlaskForm):
    email = EmailField("Email", validators=[DataRequired()])
    password = PasswordField("Пароль")
    role = SelectField("Роль", choices=[SelectChoice("user", "Користувач"), SelectChoice("admin", "Адміністратор")])
    remember = BooleanField("Запам'ятати")


@pytest.fixture
def render(app: Flask):
    def render(source: str, **context) -> str:
        with app.test_request_context(method="POST", data=context.pop("data", {})):
            context.setdefault("form", SampleForm())
            return render_template_string(TEMPLATE + source, **context)

    return render


def test_field_has_label_bound_to_input(render):
    html = render("{{ field(form.email) }}")
    assert '<label class="label" for="email">Email</label>' in html
    assert re.search(r'<input[^>]*class="input w-full"[^>]*id="email"', html)
    assert "required" in html


def test_field_errors_are_shown_and_announced(render):
    html = render("{% set _ = form.validate() %}{{ field(form.email) }}")
    assert "input-error" in html
    assert 'aria-invalid="true"' in html
    assert 'aria-describedby="email-errors"' in html
    assert re.search(r'id="email-errors"[^>]*>.*This field is required', html, re.DOTALL)


def test_field_without_errors_is_not_marked_invalid(render):
    html = render("{{ field(form.email) }}")
    assert "input-error" not in html
    assert "aria-invalid" not in html


def test_password_value_is_never_echoed(render):
    html = render("{% set _ = form.validate() %}{{ field(form.password) }}", data={"password": "secret-value"})
    assert "secret-value" not in html


def test_select_and_checkbox_use_their_own_classes(render):
    assert 'class="select w-full"' in render("{{ field(form.role) }}")
    html = render("{{ field(form.remember) }}")
    assert 'class="checkbox"' in html
    assert '<label class="label" for="remember">' in html


def test_extra_attributes_are_passed_to_the_input(render):
    html = render('{{ field(form.email, autocomplete="username", autofocus=true) }}')
    assert 'autocomplete="username"' in html
    assert "autofocus" in html


def test_button_defaults_to_primary_submit(render):
    assert render('{{ button("Увійти") }}').strip() == '<button type="submit" class="btn btn-primary">Увійти</button>'


@pytest.mark.parametrize("kind", ["primary", "neutral", "ghost", "error", "link"])
def test_button_classes_are_written_out_in_full(render, kind: str):
    html = render(f'{{{{ button("Так", kind="{kind}") }}}}')
    assert f"btn-{kind}" in html
    assert_tailwind_finds_classes(html)


def test_field_error_classes_are_written_out_in_full(render):
    html = render("{% set _ = form.validate() %}{{ field(form.email) }}{{ field(form.role) }}")
    assert_tailwind_finds_classes(html)


def test_button_text_is_escaped(render):
    assert "<b>" not in render('{{ button("<b>x</b>") }}')


def test_form_tag_posts_with_csrf_token(render):
    html = render('{% call form_tag(form, "/save") %}{% endcall %}')
    assert re.search(r'<form method="post" action="/save"[^>]*>', html)
    assert 'name="csrf_token"' in html
    assert "novalidate" not in html


# --- icons ---


def test_icon_uses_the_local_sprite(render):
    html = render('{{ icon("home") }}').strip()
    assert html == '<svg class="size-5 shrink-0" aria-hidden="true"><use href="/static/img/icons.svg#home"></use></svg>'


def test_icon_size_can_change(render):
    assert 'class="size-4 shrink-0"' in render('{{ icon("home", "size-4") }}')


# --- flash messages ---


@pytest.mark.parametrize("category", ["info", "success", "warning", "error", "unknown"])
def test_flash_classes_are_written_out_in_full(app: Flask, category: str):
    with app.test_request_context():
        flash("Готово", category)
        html = render_template_string('{% from "macros/flash.html" import flash_messages %}{{ flash_messages() }}')
    assert "Готово" in html
    assert_tailwind_finds_classes(html)
