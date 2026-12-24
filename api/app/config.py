import os
from secrets import token_urlsafe
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "aurum.db"

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DB_PATH}").replace("postgres://", "postgresql+psycopg://", 1).replace("postgresql://", "postgresql+psycopg://", 1)
ACCESS_SECRET = os.getenv("JWT_ACCESS_SECRET", token_urlsafe(48))
REFRESH_SECRET = os.getenv("JWT_REFRESH_SECRET", token_urlsafe(48))

# Comma-separated list of allowed frontend origins (e.g. Vercel prod + preview URLs).
CLIENT_ORIGIN = os.getenv("CLIENT_ORIGIN", "http://localhost:5173")
CLIENT_ORIGINS = [o.strip() for o in CLIENT_ORIGIN.split(",") if o.strip()]

IS_DEV = os.getenv("ENV", "development") != "production" and not os.getenv("RENDER_EXTERNAL_HOSTNAME")

# Cross-site cookies (frontend and API on different domains, e.g. Vercel <-> Render)
# require SameSite=None + Secure. Same-origin dev keeps the cheaper Lax setting.
COOKIE_SAMESITE = "lax" if IS_DEV else "none"
REDIS_URL = os.getenv("REDIS_URL")

# Keep the sample login independent of the storage configuration.
PORTFOLIO = os.getenv("RENDER_EXTERNAL_HOSTNAME") == "ishifi-api.onrender.com"
DEMO_STORAGE = DATABASE_URL.startswith("sqlite") and not IS_DEV
SEED_DEMO_ON_BOOT = os.getenv("SEED_DEMO_ON_BOOT", "1" if PORTFOLIO else "0") == "1"

if not IS_DEV:
    if not all(os.getenv(k) for k in ("JWT_ACCESS_SECRET", "JWT_REFRESH_SECRET")):
        raise RuntimeError("Production requires persistent session secrets")
    if not DATABASE_URL.startswith("postgresql+psycopg://"):
        raise RuntimeError("Production requires a persistent PostgreSQL DATABASE_URL")

ACCESS_TTL_MIN = 15
REFRESH_TTL_DAYS = 30
