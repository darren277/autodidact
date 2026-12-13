# Setup Guide

Local development: Postgres and Redis run in Docker, the app runs from a uv-managed
virtual environment.

## Prerequisites

- [uv](https://docs.astral.sh/uv/) (installs Python 3.12+ for you if needed)
- Docker (Docker Desktop on Windows/macOS)

## 1. Services

```bash
docker compose up -d
```

This starts Postgres 16 on `localhost:5436` and Redis 7 on `localhost:6380`. The ports
are offset from the defaults so they don't collide with other local Postgres/Redis
instances; change them in `docker-compose.yml` and `.env` together if needed.

## 2. Environment

```bash
cp env.example .env
```

Then set at least:

- `FLASK_APP_SECRET` and `MASTER_ENCRYPTION_KEY`: `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
  `MASTER_ENCRYPTION_KEY` encrypts users' stored OpenAI keys, so keep it stable once
  users have saved keys.
- `ENABLE_DEV_LOGIN=True` to sign in locally without any provider (see below).

## 3. Dependencies and database

```bash
uv sync
uv run python manage.py upgrade_db        # create or migrate the schema
uv run python manage.py import_decks      # optional: sample quiz decks (docs/QUIZZES.md)
uv run python manage.py import_curriculum curricula/anthropology_intro.json   # optional: sample curriculum (docs/CURRICULA.md)
uv run python manage.py seed_data      # optional sample course/modules/lessons
```

## 4. Run

```bash
make dev            # or: uv run python wsgi.py
```

Open http://localhost:5055 (the port comes from `PORT`).

## Database schema and migrations

The schema is managed with Alembic (via Flask-Migrate); migrations live in `migrations/`.

- **Apply migrations:** `uv run python manage.py upgrade_db` (or `make db-upgrade`).
  `create_tables` still works and does the same thing. The Docker image and the Helm
  chart's init container run it before the app starts; concurrent runs are serialised
  with a Postgres advisory lock.
- **After changing a model:** generate a migration, read it, then apply it:
  ```bash
  uv run flask --app main db migrate -m "add quiz tables"   # or: make db-migrate MSG="..."
  # review migrations/versions/<new file>.py
  uv run python manage.py upgrade_db
  ```
  `tests/test_migrations.py` fails if a model changed without a migration.
- **Databases created before migrations** (with the old `create_tables`, i.e. `create_all`)
  are adopted automatically by `upgrade_db`: missing tables are added, the database is
  compared with the models, and it is stamped at the baseline revision (`0001`). If it
  differs in any other way, `upgrade_db` stops and lists the differences instead.
- Constraint names follow Postgres's defaults (`database.py`), so they match tables created
  before migrations and can be referenced by name in later migrations.

## Signing in

Sign-in is handled by the app itself (Flask-Login); there is no external identity
service. Each way of signing in is stored as a row in `user_identity`
(provider + that provider's user id), linked to a `user`.

| Method | Enable with | Notes |
|--------|-------------|-------|
| Dev login | `ENABLE_DEV_LOGIN=True` | "Continue as dev user" button. Signs in as `DEV_LOGIN_EMAIL`. Local only: never enable on a server others can reach. |
| Google | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | "Sign in with Google" button (OpenID Connect via Authlib). |

### Setting up Google sign-in

1. In [Google Cloud Console](https://console.cloud.google.com/apis/credentials), create an
   OAuth client ID of type **Web application** (configure the OAuth consent screen first
   if prompted; scopes needed: `openid`, `email`, `profile`).
2. Add the authorized redirect URI: `http://localhost:5055/auth/google/callback`
   (and `https://<your domain>/auth/google/callback` for a deployment).
3. Put the client ID and secret in `.env` as `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`
   and restart.

On first Google sign-in, if a user already exists with the same email and Google reports
it as verified, the Google identity is linked to that user (this is how accounts created
under the old Cognito setup carry over). Otherwise a new user is created.

All pages except the landing page and the sign-in routes require a signed-in user;
API routes answer `401` JSON instead of redirecting.

## Tests

```bash
uv run pytest
```

Tests use a separate database (`autodidact_test`, override with `TEST_POSTGRES_DB`),
created automatically on the same Postgres server, so they never touch your dev data.

## Google Calendar

Each user connects their own Google account from **Settings → Connect Google Calendar**.
This is separate from signing in (sign-in only asks Google for name and email), so it
works for dev-login users too. The grant is stored per user in `google_credential`,
encrypted with `MASTER_ENCRYPTION_KEY`, and refreshed automatically.

On connect, Autodidact creates (or reuses) a calendar called **Autodidact Events** and
syncs with it; any other calendar the user owns can be chosen in Settings. The sync
buttons on the Calendar page push, pull, or do both.

Permissions requested (the narrowest set covering what the app does):

| Scope | Used for |
|-------|----------|
| `calendar.calendarlist.readonly` | Listing calendars in Settings |
| `calendar.app.created` | Creating "Autodidact Events" and managing its events |
| `calendar.events.owned` | Syncing events on other calendars the user owns |

### Google Cloud setup

Uses the same OAuth client as Google sign-in (see above) and the same redirect URI
(`/auth/google/callback`). In the same Google Cloud project:

1. **APIs & Services → Library**: enable the **Google Calendar API**.
2. **OAuth consent screen → Data access**: add the three scopes above.
3. While the app's publishing status is **Testing**, add each Google account that will
   connect under **Audience → Test users** (up to 100).

> **Testing mode expiry:** for an External app in Testing, Google expires a test user's
> authorization, including the refresh token, 7 days after consent. Autodidact then shows
> "Google Calendar access has expired or was revoked" and the user reconnects from Settings.
> Publishing the app ("In production") removes that limit. Check the consent screen's
> verification requirements first: Google may require verification before users outside
> your own account can grant calendar access.

The old single-account setup (`lib/apis/google-credentials.json` + `token.json`) is no
longer used; those files can be deleted.

## AI assistant

The lesson tutor (the Learning Assistant panel on lesson pages) and the general chat
(`/chat`) use OpenAI's Responses API with each user's own API key (Settings page).

- Requests are stateless (`store=false`): the lesson conversation is kept in the app's
  database and the last `ASSISTANT_HISTORY_MESSAGES` messages are sent as context.
- The model is `GPT_MODEL_ID` (default `gpt-6-luna`) at `ASSISTANT_REASONING_EFFORT`.
  For a non-reasoning model (e.g. `gpt-4o`), set `ASSISTANT_REASONING_EFFORT=` (empty).
- Default instructions live in `lib/assistant/prompts.py`; tools in `lib/assistant/main.py`
  (currently exact addition/multiplication; the learning tools in `lib/tools/` are
  placeholders and aren't offered to the model yet).
- Answers stream as server-sent events from `/stream` (`message` deltas as JSON,
  then `complete` or `failure`).

## Current limitations

- **OpenProject import** (`manage.py migrate <course>`) needs `pyopenproject`, which pins
  `requests` 2.25 and PyYAML 5.3 and can't be installed alongside the current
  dependencies. It needs a rewrite against OpenProject's REST API.
- Text-to-speech and the Bloom's objectives generator use the server's `OPENAI_API_KEY`
  environment variable rather than the signed-in user's key.

## Troubleshooting

- **`password authentication failed` / connection refused**: check `docker compose ps`,
  and that `POSTGRES_PORT` in `.env` matches the compose port. On Windows, another
  Postgres listening on the same host port can answer instead of the container.
- **Redis errors**: check `REDIS_HOST`/`REDIS_PORT` and `docker compose ps`.
- **Google `redirect_uri_mismatch`**: the redirect URI registered in Google Cloud must
  match exactly, including port and scheme. Behind a TLS-terminating proxy, set
  `TRUST_PROXY_HEADERS=True` so the app generates `https://` URLs.
