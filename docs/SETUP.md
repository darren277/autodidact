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
uv run python manage.py create_tables
uv run python manage.py seed_data      # optional sample course/modules/lessons
```

## 4. Run

```bash
make dev            # or: uv run python wsgi.py
```

Open http://localhost:5055 (the port comes from `PORT`).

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

- **Google Calendar sync** still uses a single desktop OAuth token
  (`lib/apis/google-credentials.json` + `token.json`), i.e. one Google account for every
  user. Moving it to per-user tokens (requested at Google sign-in) is planned.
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
