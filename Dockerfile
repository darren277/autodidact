FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PORT=5000 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

RUN pip install --no-cache-dir uv

# Dependencies first (cached unless pyproject/uv.lock change). psycopg2-binary needs no build tools.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --group prod

COPY ./lib ./lib
COPY ./models ./models
COPY ./routes ./routes
COPY ./utils ./utils
COPY ./static ./static
COPY ./templates ./templates
COPY ./migrations ./migrations
COPY ./decks ./decks
COPY ./settings.py ./database.py ./manage.py ./logger.py ./main.py ./wsgi.py ./

EXPOSE 5000

# Model calls (quiz generation, long assistant answers) can outlast gunicorn's default 30 s timeout.
CMD ["gunicorn", "-b", "0.0.0.0:5000", "--timeout", "120", "wsgi:app"]
