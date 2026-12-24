"""Runtime configuration, read from environment variables.

Every value has a safe development default, so `uvicorn app.main:app --reload`
works on a fresh clone without extra setup.
"""

from __future__ import annotations

import os
from datetime import timedelta

# SQLite by default; point this at Postgres later without touching the code.
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./app.db")

# Managed Postgres (Neon, Render, Supabase) hands out postgresql:// URLs, but
# SQLAlchemy needs the driver name; psycopg 3 is what requirements.txt installs.
if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL[len("postgresql://") :]
elif DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL[len("postgres://") :]

# Opaque token stored in an HttpOnly cookie and hashed in auth_sessions.
SESSION_COOKIE_NAME = "ec_session"
SESSION_TTL = timedelta(days=14)
COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "0") == "1"

# GoatCounter site code (for example "smbuclubs"). Empty disables the beacon,
# so local development and tests never report page views.
GOATCOUNTER_CODE = os.getenv("GOATCOUNTER_CODE", "").strip()

# Public base URL of the deployed site, used for sitemap and OG absolute URLs.
SITE_URL = os.getenv("SITE_URL", "https://campus-extra-classes.onrender.com").rstrip("/")

# First administrator, created once on startup when both values are set.
# Nothing is created when they are empty, so a real deployment never inherits
# credentials that exist in the repository.
BOOTSTRAP_ADMIN_EMAIL = os.getenv("BOOTSTRAP_ADMIN_EMAIL", "").strip().lower()
BOOTSTRAP_ADMIN_PASSWORD = os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "")
BOOTSTRAP_ADMIN_NAME = os.getenv("BOOTSTRAP_ADMIN_NAME", "Administrator").strip()

# Demo clubs, news and demo accounts for local development and screenshots.
# Off by default: production databases must not be filled by a redeploy.
SEED_DEMO = os.getenv("SEED_DEMO", "0") == "1"
SEED_DEMO_PASSWORD = os.getenv("SEED_DEMO_PASSWORD", "demo12345")

# Interactive API docs (/docs, /openapi.json). Off by default so a public
# deployment does not advertise every route; turn on locally with
# EXPOSE_API_DOCS=1 when you need the schema.
EXPOSE_API_DOCS = os.getenv("EXPOSE_API_DOCS", "0") == "1"

# Transactional email through Resend (https://resend.com). Email confirmation
# and self-service password reset only work when the key is set; without it new
# accounts are activated immediately and only an administrator can reset a password.
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "").strip()
RESEND_FROM = os.getenv("RESEND_FROM", "Campus Clubs <onboarding@resend.dev>").strip()
RESEND_BASE_URL = os.getenv("RESEND_BASE_URL", "https://api.resend.com").rstrip("/")
EMAIL_SEND_TIMEOUT = float(os.getenv("EMAIL_SEND_TIMEOUT", "10"))

# How long the one-time codes stay valid, and how many wrong attempts a code
# tolerates before it is thrown away (a six-digit code is guessable otherwise).
EMAIL_CODE_TTL = timedelta(minutes=30)
PASSWORD_RESET_TTL = timedelta(hours=2)
EMAIL_CODE_MAX_ATTEMPTS = 5
# Minimum gap between two messages to the same address, in seconds.
EMAIL_RESEND_COOLDOWN = 60.0

# Automatic translation of news and club text through Doubao (Volcengine Ark).
# Both the key and the model must be set; otherwise saving keeps the original
# language and the site falls back to English, which is the primary language.
ARK_API_KEY = os.getenv("ARK_API_KEY", "").strip()
ARK_BASE_URL = os.getenv("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3").rstrip("/")
# Model name (for example "doubao-1-5-lite-32k-250115") or an endpoint id
# ("ep-...") created in the Ark console.
ARK_MODEL = os.getenv("ARK_MODEL", "").strip()
TRANSLATION_TIMEOUT = float(os.getenv("TRANSLATION_TIMEOUT", "30"))

# Support chat: same provider, bounded answers so a public endpoint cannot run
# up a bill. The assistant stays hidden while the key or model is missing.
SUPPORT_TIMEOUT = float(os.getenv("SUPPORT_TIMEOUT", "20"))
SUPPORT_MAX_TOKENS = int(os.getenv("SUPPORT_MAX_TOKENS", "500"))
SUPPORT_RATE_LIMIT = int(os.getenv("SUPPORT_RATE_LIMIT", "12"))
