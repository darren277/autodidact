""""""
import logging
import os
from dotenv import load_dotenv

load_dotenv()

PORT = int(os.environ.get('PORT', 5055))

# OpenAI model for the assistant and other LLM features. gpt-4o is deprecated (API shutdown
# 2027-01-14); gpt-6-luna is OpenAI's recommended replacement.
GPT_MODEL_ID = os.environ.get('GPT_MODEL_ID', 'gpt-6-luna')
# Reasoning effort for reasoning models (none/low/medium/high/...). Set empty for
# non-reasoning models such as gpt-4o, which reject the parameter.
ASSISTANT_REASONING_EFFORT = os.environ.get('ASSISTANT_REASONING_EFFORT', 'low') or None
# How many earlier messages of a lesson chat are sent as context.
ASSISTANT_HISTORY_MESSAGES = int(os.environ.get('ASSISTANT_HISTORY_MESSAGES', 20))

# Overrides the assistant's default tutor instructions (lib/assistant/prompts.py) when set.
SYSTEM_PROMPT = os.environ.get('SYSTEM_PROMPT') or None

HOST='0.0.0.0'
DEBUG=os.environ.get('DEBUG', 'False').lower() in ('true', '1', 't')
ENABLE_CORS=True

REDIS_URL = os.environ.get('REDIS_URL', 'redis://localhost')
REDIS_PORT = os.environ.get('REDIS_PORT', 6379)

LOG_LEVEL = os.environ.get('LOG_LEVEL', logging.DEBUG)


POSTGRES_HOST = os.environ.get('POSTGRES_HOST', 'localhost')
POSTGRES_PORT = os.environ.get('POSTGRES_PORT', 5432)
POSTGRES_USER = os.environ.get('POSTGRES_USER', 'myusername')
POSTGRES_PASS = os.environ.get('POSTGRES_PASS', 'mypassword')
POSTGRES_DB = os.environ.get('POSTGRES_DB', 'autodidact')

# psycopg2 (not psycopg 3): much of the code passes IDs as strings (URL params, form fields),
# which psycopg2 leaves for Postgres to coerce and psycopg 3 rejects as varchar.
DATABASE_URI = f'postgresql+psycopg2://{POSTGRES_USER}:{POSTGRES_PASS}@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}'

# FLASK_APP_SECRET locally; the Helm chart sets APP_SECRET_KEY. Both are accepted.
APP_SECRET_KEY = os.environ.get('FLASK_APP_SECRET') or os.environ.get('APP_SECRET_KEY') or 'some super secret key that is changed before deployment'

# Master key for encrypting API keys - should be a strong, random key in production
MASTER_ENCRYPTION_KEY = os.environ.get('MASTER_ENCRYPTION_KEY', 'your-super-secret-master-key-change-this-in-production')


# Sign-in (see routes/auth.py)
# Google: set both to enable "Sign in with Google". Redirect URI: <app URL>/auth/google/callback
GOOGLE_CLIENT_ID = os.environ.get('GOOGLE_CLIENT_ID', '')
GOOGLE_CLIENT_SECRET = os.environ.get('GOOGLE_CLIENT_SECRET', '')
# Set when running behind a TLS-terminating proxy (e.g. the k8s ingress).
TRUST_PROXY_HEADERS = os.environ.get('TRUST_PROXY_HEADERS', 'False').lower() in ('true', '1', 't')
# Dev login: signs in without a provider. Local development only.
ENABLE_DEV_LOGIN = os.environ.get('ENABLE_DEV_LOGIN', 'False').lower() in ('true', '1', 't')
DEV_LOGIN_EMAIL = os.environ.get('DEV_LOGIN_EMAIL', 'devuser@example.com')
DEV_LOGIN_NAME = os.environ.get('DEV_LOGIN_NAME', 'Dev User')

BLOOMS_LLM_ENDPOINT = os.environ.get('BLOOMS_LLM_ENDPOINT', 'http://localhost:5055/blooms_llm')


OPENPROJECT_API_KEY = os.environ.get("OPENPROJECT_API_KEY")
OPENPROJECT_URL = os.environ.get("OPENPROJECT_URL")



REDIS_HOST = os.environ.get("REDIS_HOST", "localhost")
REDIS_PORT = int(os.environ.get("REDIS_PORT", 6379))

# GET /api/mastery for other programs: "token:user@example.com,token2:other@example.com" (routes/mastery.py).
MASTERY_API_TOKENS = os.environ.get('MASTERY_API_TOKENS', '')
