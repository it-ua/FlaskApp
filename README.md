# FlaskApp

Вебзастосунок на Flask: вхід, паролі за посиланнями, керування користувачами адміном. Шаблонний проєкт: стандартні рішення Flask і бібліотек, без власних механізмів. Узгоджені рішення щодо стеку, структури й безпеки описані в [CLAUDE.md](CLAUDE.md).

Стек: Python 3.14, Flask, Flask-SQLAlchemy, Flask-Migrate, Flask-Login, Flask-WTF, PostgreSQL, structlog. Інтерфейс: Jinja2, htmx 4, Alpine.js (CSP-збірка), Tailwind CSS 4 і daisyUI 5. Node не потрібен: Tailwind збирає standalone CLI, усі файли лежать локально, без CDN.

## Розробка

Потрібні [uv](https://docs.astral.sh/uv/) і Docker (лише для PostgreSQL).

```sh
uv sync
cp .env.example .env          # вписати SECRET_KEY (команда для генерації в самому файлі)
docker compose up -d          # PostgreSQL на 127.0.0.1:15432
uv run flask db upgrade
uv run flask users create-admin admin admin@example.com   # друкує посилання для створення пароля
uv run poe css                # або `uv run poe css-watch` під час роботи з шаблонами
uv run flask run --debug
```

Публічної реєстрації нема. Перший адмін створюється з командного рядка, решту користувачів створює адмін на сторінці «Користувачі». Посилання для пароля адмін передає користувачу сам (пошти поки нема). Видати посилання можна і з командного рядка:

```sh
uv run flask users invite LOGIN       # нове запрошення для ще не активованого користувача
uv run flask users reset-link LOGIN   # посилання для нового пароля
```

### Задачі (Poe the Poet)

`uv run poe <задача>`; список: `uv run poe`.

| Задача | Що робить |
|---|---|
| `check` | усе нижче по черзі, як у CI |
| `format-check`, `format` | перевіряє або виправляє форматування (ruff) |
| `lint` | ruff |
| `types` | pyright |
| `test` | pytest |
| `css`, `css-watch` | збирає `app/static/css/app.css` один раз або при кожній зміні |
| `icons` | перебудовує спрайт Heroicons |

Тести працюють на SQLite у пам'яті, без мережі й Docker. Щоб прогнати їх на PostgreSQL, задайте `TEST_DATABASE_URL`, тільки на окрему базу: тести видаляють її таблиці.

## Prod

Застосунок і PostgreSQL працюють у Docker за Nginx ([compose.prod.yaml](compose.prod.yaml)). Назовні відкритий лише Nginx: HTTPS, заголовки безпеки, лише свої імена хостів. Міграції застосовує окремий одноразовий сервіс `migrate`; застосунок стартує лише після нього.

### Перший запуск

1. Сервер з Docker, домен, що вказує на сервер, вільні порти 80 і 443.
2. `.env` поруч із `compose.prod.yaml` (зразок: [.env.example](.env.example)):

   ```sh
   SECRET_KEY=...           # python -c "import secrets; print(secrets.token_hex(32))"
   POSTGRES_USER=app
   POSTGRES_PASSWORD=...    # hex, без @ / :
   SERVER_NAME=example.com  # лише домен, без порту
   WEB_CONCURRENCY=2        # воркери gunicorn
   ```

   `APP_ENV` і `DATABASE_URL` задає сам `compose.prod.yaml`. Зі слабким `SECRET_KEY` чи без `SERVER_NAME` застосунок не стартує.
3. Сертифікат: `certs/fullchain.pem` і `certs/privkey.pem` (інша тека: `CERTS_DIR` у `.env`). Наприклад, від Let's Encrypt (certbot на хості). Після оновлення сертифіката: `docker compose -f compose.prod.yaml exec nginx nginx -s reload`.
4. Запуск і перший адмін:

   ```sh
   docker compose -f compose.prod.yaml up -d --build
   docker compose -f compose.prod.yaml run --rm app flask users create-admin admin admin@example.com
   ```

### Оновлення, логи, резервна копія

```sh
git pull && docker compose -f compose.prod.yaml up -d --build   # міграції застосуються самі
docker compose -f compose.prod.yaml logs -f app                  # події застосунку й gunicorn
docker compose -f compose.prod.yaml logs -f nginx                # лог доступу
docker compose -f compose.prod.yaml exec db pg_dump db > backup.sql
```

### Перевірка заголовків і хостів

Заголовки безпеки й дозволені хости задає Nginx, тому їх перевіряють запитами до сервера (CI робить те саме з самопідписаним сертифікатом):

```sh
curl -sI https://example.com/login
```

У відповіді мають бути:

```
content-security-policy: default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'
strict-transport-security: max-age=31536000
x-content-type-options: nosniff
x-frame-options: DENY
referrer-policy: same-origin
```

Ті самі заголовки й на помилках (`curl -sI https://example.com/nope`, 404), а `server: nginx` без версії. Решта:

```sh
curl -sI http://example.com/login                    # 301 на https://example.com/login
curl -sI -H "Host: other.example" http://example.com/  # з'єднання закрито без відповіді (curl: exit 52)
curl -sI --resolve other.example:443:IP https://other.example/  # TLS-рукостискання відхилено
```

Cookie сесії: `Secure; HttpOnly; SameSite=Lax`.
