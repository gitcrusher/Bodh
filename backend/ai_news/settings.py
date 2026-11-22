"""
Django settings for AI News App.
All secrets come from environment variables; see .env.example.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# Load .env from the backend directory
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.getenv("SECRET_KEY", "dev-insecure-key-change-in-production-ai-news")
DEBUG = os.getenv("DEBUG", "False").lower() == "true"
ALLOWED_HOSTS = os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")

# ---------------------------------------------------------------------------
# Applications
# ---------------------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third-party
    "rest_framework",
    "rest_framework.authtoken",
    "corsheaders",
    # Project apps — modules depend on core; core never depends on a module
    "core",
    "research.apps.ResearchConfig",
    "learning.apps.LearningConfig",
    "news.apps.NewsConfig",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "ai_news.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "ai_news.wsgi.application"

# ---------------------------------------------------------------------------
# Database — Postgres + pgvector in prod; SQLite fallback for local test
# ---------------------------------------------------------------------------
_db_url = os.getenv("DATABASE_URL", "")

if _db_url.startswith("postgres://") or _db_url.startswith("postgresql://"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": _db_url.split("/")[-1],
            "USER": _db_url.split("://")[1].split(":")[0],
            "PASSWORD": _db_url.split(":")[2].split("@")[0],
            "HOST": _db_url.split("@")[1].split(":")[0] if "@" in _db_url else "localhost",
            "PORT": _db_url.split("@")[1].split(":")[1].split("/")[0] if "@" in _db_url else "5432",
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

# ---------------------------------------------------------------------------
# Internationalization / static
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# DRF
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.CursorPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
}

# ---------------------------------------------------------------------------
# CORS (Flutter client on localhost during dev)
# ---------------------------------------------------------------------------
CORS_ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:8080",
]
CORS_ALLOW_ALL_ORIGINS = DEBUG  # permissive in dev only

# ---------------------------------------------------------------------------
# LLM router config (read by core.llm.router)
#
# Provider & Model Assignments by Task (updated Nov 2026)
# ─────────────────────────────────────────────────────────
# TASK                   PROVIDER          MODEL
# ──────────────────────────────────────────────────────────
# Cheap triage / guard   groq_fast         openai/gpt-oss-20b  (~1000 tps on Groq LPU)
#                        zai_fast          glm-4.5-flash       (free fallback)
#                        gemini_lite       gemini-3.5-flash-lite
#
# Medium (summarize,     groq_fast         openai/gpt-oss-20b
#  quiz gen, cluster)    gemini_1/2        gemini-3.6-flash    (improved reasoning)
#                        zai               glm-4.7-flash       (free fallback)
#
# Complex reasoning      groq_heavy        openai/gpt-oss-120b (~500 tps, 120B MoE)
#  (deep-dive, chat)     gemini_pro        gemini-3.8-flash    (high-context)
#                        groq_reason       qwen/qwen3.8-27b    (Qwen reasoning on Groq)
#
# High-token ingest      gemini_hc         gemini-3.8-flash    (1M+ token window)
#  (full paper text)     gemini_1/2        gemini-3.6-flash    (fallback)
#
# Safety / moderation    groq_safety       openai/gpt-oss-safeguard-20b
#
# Vision / multimodal    groq_vision       qwen/qwen3.8-27b    (Groq Vision)
#
# Z.AI Free Text:  GLM-4.7-Flash (quality), GLM-4.5-Flash (speed/cheap)
# OpenAI excluded from default priority (no credits).
# ──────────────────────────────────────────────────────────

LLM_PROVIDER_PRIORITY = os.getenv(
    "LLM_PROVIDER_PRIORITY",
    "groq_fast,groq_heavy,groq_reason,gemini_1,gemini_2,gemini_hc,zai,zai_fast",
).split(",")

LLM_PROVIDER_CONFIG = {
    # ── Groq LPUs ────────────────────────────────────────────────────────────
    # groq_fast: Ultra-fast medium/triage tasks — GPT-OSS 20B @ ~1000 tps
    "groq_fast": {
        "api_key_env": "GROQ_API_KEY_1",
        "model": os.getenv("GROQ_FAST_MODEL", "openai/gpt-oss-20b"),
        "max_tokens": 8192,
    },
    # groq_heavy: Complex reasoning, deep-dive, paper chat — GPT-OSS 120B MoE @ ~500 tps
    "groq_heavy": {
        "api_key_env": "GROQ_API_KEY_1",
        "model": os.getenv("GROQ_HEAVY_MODEL", "openai/gpt-oss-120b"),
        "max_tokens": 8192,
    },
    # groq_reason: Reasoning / function-calling with Qwen 3.8 27B (vision + multilingual)
    "groq_reason": {
        "api_key_env": "GROQ_API_KEY_1",
        "model": os.getenv("GROQ_REASON_MODEL", "qwen/qwen3.8-27b"),
        "max_tokens": 8192,
    },
    # groq_safety: Content moderation — Safety GPT-OSS 20B (dedicated safety model)
    "groq_safety": {
        "api_key_env": "GROQ_API_KEY_1",
        "model": os.getenv("GROQ_SAFETY_MODEL", "openai/gpt-oss-safeguard-20b"),
        "max_tokens": 4096,
    },
    # groq_vision: Vision/multimodal tasks — Qwen 3.8 27B (vision-capable on Groq)
    "groq_vision": {
        "api_key_env": "GROQ_API_KEY_1",
        "model": os.getenv("GROQ_VISION_MODEL", "qwen/qwen3.8-27b"),
        "max_tokens": 8192,
    },
    # Multi-account rotation pool (groq_1, groq_2 for quota balancing)
    "groq_1": {
        "api_key_env": "GROQ_API_KEY_1",
        "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
        "max_tokens": 8192,
    },
    "groq_2": {
        "api_key_env": "GROQ_API_KEY_2",
        "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
        "max_tokens": 8192,
    },
    "groq": {
        "api_key_env": "GROQ_API_KEY",
        "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
        "max_tokens": 8192,
    },
    # ── Google Gemini ─────────────────────────────────────────────────────────
    # gemini_1/2: Rotation pool for medium tasks — Gemini 3.6 Flash (upgraded from 3.5)
    "gemini_1": {
        "api_key_env": "GEMINI_API_KEY_1",
        "model": os.getenv("GEMINI_MODEL", "gemini-3.6-flash"),
        "max_tokens": 8192,
    },
    "gemini_2": {
        "api_key_env": "GEMINI_API_KEY_2",
        "model": os.getenv("GEMINI_MODEL", "gemini-3.6-flash"),
        "max_tokens": 8192,
    },
    "gemini_3": {
        "api_key_env": "GEMINI_API_KEY_3",
        "model": os.getenv("GEMINI_MODEL", "gemini-3.6-flash"),
        "max_tokens": 8192,
    },
    # gemini_hc: High-context / full paper ingest — Gemini 3.8 Flash (1M+ token window)
    "gemini_hc": {
        "api_key_env": "GEMINI_API_KEY_1",
        "model": os.getenv("GEMINI_HC_MODEL", "gemini-3.8-flash"),
        "max_tokens": 32768,
    },
    # gemini_pro: Heavy reasoning, synthesis, agentic tasks — Gemini 3.1 Pro Preview
    "gemini_pro": {
        "api_key_env": "GEMINI_API_KEY_1",
        "model": os.getenv("GEMINI_PRO_MODEL", "gemini-3.1-pro-preview"),
        "max_tokens": 8192,
    },
    # gemini_flash: Explicit fast/medium alias — Gemini 3.6 Flash
    "gemini_flash": {
        "api_key_env": "GEMINI_API_KEY_1",
        "model": os.getenv("GEMINI_FLASH_MODEL", "gemini-3.6-flash"),
        "max_tokens": 8192,
    },
    # gemini_lite: Cheapest Gemini for triage/guardrails — Gemini 3.5 Flash-Lite
    "gemini_lite": {
        "api_key_env": "GEMINI_API_KEY_1",
        "model": os.getenv("GEMINI_LITE_MODEL", "gemini-3.5-flash-lite"),
        "max_tokens": 4096,
    },
    # Legacy alias kept for backwards compatibility
    "gemini_flash_lite": {
        "api_key_env": "GEMINI_API_KEY_1",
        "model": os.getenv("GEMINI_FLASH_LITE_MODEL", "gemini-3.5-flash-lite"),
        "max_tokens": 4096,
    },
    # ── Z.AI / BigModel GLM (100% Free) ──────────────────────────────────────
    # zai: Quality text tasks — GLM-4.7-Flash (extended reasoning, free)
    "zai": {
        "api_key_env": "ZAI_API_KEY",
        "model": os.getenv("ZAI_MODEL", "glm-4.7-flash"),
        "max_tokens": 8192,
    },
    # zai_fast: Ultra-cheap triage fallback — GLM-4.5-Flash (fastest, free)
    "zai_fast": {
        "api_key_env": "ZAI_API_KEY",
        "model": os.getenv("ZAI_FAST_MODEL", "glm-4.5-flash"),
        "max_tokens": 4096,
    },
    # ── OpenAI (excluded from default priority — no credits) ─────────────────
    "openai_1": {
        "api_key_env": "OPENAI_API_KEY_1",
        "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        "max_tokens": 8192,
    },
    "openai_2": {
        "api_key_env": "OPENAI_API_KEY_2",
        "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        "max_tokens": 8192,
    },
    "openai": {
        "api_key_env": "OPENAI_API_KEY",
        "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        "max_tokens": 8192,
    },
    "openai_heavy": {
        "api_key_env": "OPENAI_API_KEY",
        "model": os.getenv("OPENAI_HEAVY_MODEL", "gpt-4o"),
        "max_tokens": 8192,
    },
    # ── Test/fake provider ───────────────────────────────────────────────────
    "fake": {
        "api_key_env": None,
        "model": "fake-model",
        "max_tokens": 4096,
    },
}

LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "2"))
LLM_CIRCUIT_BREAKER_THRESHOLD = int(os.getenv("LLM_CIRCUIT_BREAKER_THRESHOLD", "3"))

# ---------------------------------------------------------------------------
# Embedding service
# ---------------------------------------------------------------------------
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "384"))

# ---------------------------------------------------------------------------
# External APIs
# ---------------------------------------------------------------------------
OPENALEX_API_KEY = os.getenv("OPENALEX_API_KEY", "")
SEMANTIC_SCHOLAR_API_KEY = os.getenv("SEMANTIC_SCHOLAR_API_KEY", "")
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")

# ---------------------------------------------------------------------------
# arXiv fetcher
# ---------------------------------------------------------------------------
ARXIV_CATEGORIES = os.getenv("ARXIV_CATEGORIES", "cs.AI,cs.LG,cs.CL").split(",")
ARXIV_BASE_URL = os.getenv("ARXIV_BASE_URL", "https://export.arxiv.org")
ARXIV_RATE_LIMIT_SECONDS = float(os.getenv("ARXIV_RATE_LIMIT_SECONDS", "3"))

# ---------------------------------------------------------------------------
# Daily ingestion budgets
# ---------------------------------------------------------------------------
DAILY_CARD_BUDGET = int(os.getenv("DAILY_CARD_BUDGET", "50"))
DAILY_TOKEN_BUDGET = int(os.getenv("DAILY_TOKEN_BUDGET", "500000"))

# ---------------------------------------------------------------------------
# Retention windows (days)
# ---------------------------------------------------------------------------
RAW_CONTENT_GRACE_DAYS = int(os.getenv("RAW_CONTENT_GRACE_DAYS", "7"))
RAW_EMBEDDING_RETENTION_DAYS = int(os.getenv("RAW_EMBEDDING_RETENTION_DAYS", "90"))
AGENT_RUNS_FULL_RETENTION_DAYS = int(os.getenv("AGENT_RUNS_FULL_RETENTION_DAYS", "14"))
DB_USAGE_ALERT_PCT = int(os.getenv("DB_USAGE_ALERT_PCT", "80"))

# ---------------------------------------------------------------------------
# Cloudflare Turnstile & Social Auth (100% Free Tier)
# ---------------------------------------------------------------------------
CLOUDFLARE_TURNSTILE_SITE_KEY = os.getenv("CLOUDFLARE_TURNSTILE_SITE_KEY", "0x4AAAAAAF8b4eOd4o0CJunS")
CLOUDFLARE_TURNSTILE_SECRET_KEY = os.getenv("CLOUDFLARE_TURNSTILE_SECRET_KEY", "0x4AAAAAAF8b4X721i8PnjdsorUjsQwPm_4")
CLOUDFLARE_TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"

GOOGLE_OAUTH_CLIENT_ID = os.getenv("GOOGLE_OAUTH_CLIENT_ID", "")
GITHUB_OAUTH_CLIENT_ID = os.getenv("GITHUB_OAUTH_CLIENT_ID", "")
LINKEDIN_OAUTH_CLIENT_ID = os.getenv("LINKEDIN_OAUTH_CLIENT_ID", "")

# ---------------------------------------------------------------------------
# Feature flags (bootstrap defaults; overridden by DB rows at runtime)
# ---------------------------------------------------------------------------
FEATURE_FLAGS_DEFAULT = {
    "research_module": os.getenv("FEATURE_RESEARCH_MODULE", "true").lower() == "true",
    "learning_module": os.getenv("FEATURE_LEARNING_MODULE", "true").lower() == "true",
}
