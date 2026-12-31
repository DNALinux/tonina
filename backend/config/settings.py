"""Django settings for the DNALinux MVP.

Configuration is environment-driven. See `.env.example` in the repository root.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# The repository root holds `.env`; systemd can also inject the same variables.
load_dotenv(BASE_DIR.parent / ".env")


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [part.strip() for part in os.environ.get(name, default).split(",") if part.strip()]


# --- Core -----------------------------------------------------------------

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-insecure-change-me")
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]")

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "drf_spectacular",
    "apps.accounts",
    "apps.workspaces",
    "apps.files",
    "apps.s3",
    "apps.chat",
    "apps.agent",
    "apps.inference",
    "apps.tool_catalog",
    "apps.catalogs",
    "apps.runs",
    "apps.figures",
    "apps.events",
    "apps.runtime_service",
    "apps.system",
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

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# --- Database -------------------------------------------------------------
# SQLite is the sole database. WAL, IMMEDIATE transactions, and a busy timeout
# are configured here; transactions must stay short and never span an external
# call (see plan §3, §17).

DB_PATH = Path(os.environ.get("DNALINUX_DB_PATH", "db.sqlite3")).expanduser()
if not DB_PATH.is_absolute():
    DB_PATH = (BASE_DIR / DB_PATH).resolve()

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DB_PATH,
        "OPTIONS": {
            "timeout": 20,
            "transaction_mode": "IMMEDIATE",
            "init_command": (
                "PRAGMA journal_mode=WAL;"
                "PRAGMA synchronous=NORMAL;"
                "PRAGMA busy_timeout=20000;"
                "PRAGMA foreign_keys=ON;"
            ),
        },
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# --- DNALinux -------------------------------------------------------------

DNALINUX_APP_VERSION = os.environ.get("DNALINUX_APP_VERSION", "0.2.0")
DNALINUX_WORKSPACE_ROOT = Path(
    os.environ.get("DNALINUX_WORKSPACE_ROOT", str(Path.home() / "DNALinuxWorkspaces"))
).expanduser()
DNALINUX_MAX_UPLOAD_BYTES = int(os.environ.get("DNALINUX_MAX_UPLOAD_BYTES", 2 * 1024**3))
DNALINUX_MAX_TEXT_WRITE_BYTES = int(
    os.environ.get("DNALINUX_MAX_TEXT_WRITE_BYTES", 1024 * 1024)
)
DNALINUX_MAX_DOWNLOAD_BYTES = int(
    os.environ.get("DNALINUX_MAX_DOWNLOAD_BYTES", 4 * 1024**3)
)
DNALINUX_FETCH_MAX_BYTES = int(
    os.environ.get("DNALINUX_FETCH_MAX_BYTES", 512 * 1024)
)
DNALINUX_REMOTE_TIMEOUT_SECONDS = float(
    os.environ.get("DNALINUX_REMOTE_TIMEOUT_SECONDS", "120")
)
DNALINUX_PREVIEW_BYTES = int(os.environ.get("DNALINUX_PREVIEW_BYTES", 64 * 1024))
DNALINUX_SEARCH_LIMIT = int(os.environ.get("DNALINUX_SEARCH_LIMIT", 200))

# --- Hermes / inference (Phase 2) -----------------------------------------
# The API-server bearer key is a host secret. It is never stored in the DB,
# returned to the browser, or written to logs.

HERMES_API_URL = os.environ.get("HERMES_API_URL", "http://127.0.0.1:8642").rstrip("/")
HERMES_API_SERVER_KEY = os.environ.get("HERMES_API_SERVER_KEY", "")
HERMES_CHAT_MODEL = os.environ.get("HERMES_CHAT_MODEL", "hermes-agent")
HERMES_REQUEST_TIMEOUT = float(os.environ.get("HERMES_REQUEST_TIMEOUT", "120"))
OLLAMA_API_URL = os.environ.get("OLLAMA_API_URL", "http://127.0.0.1:11434").rstrip("/")

DNALINUX_CHAT_HISTORY_LIMIT = int(os.environ.get("DNALINUX_CHAT_HISTORY_LIMIT", 40))
DNALINUX_CHAT_MAX_INPUT_CHARS = int(
    os.environ.get("DNALINUX_CHAT_MAX_INPUT_CHARS", 32000)
)
# How often the web process looks for ended runs the assistant should reply to.
DNALINUX_RUN_REPLY_POLL_SECONDS = float(
    os.environ.get("DNALINUX_RUN_REPLY_POLL_SECONDS", "2.0")
)
DNALINUX_TONINA_REVISION = os.environ.get("DNALINUX_TONINA_REVISION", "unknown")
DNALINUX_PROMPT_REVISION = "phase2.v1"

CHANNEL_LAYERS = {
    "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"},
}

# --- Tool execution (Phase 3) ---------------------------------------------

DNALINUX_STARTER_CATALOGS_PATH = Path(
    os.environ.get(
        "DNALINUX_STARTER_CATALOGS_PATH",
        str(BASE_DIR.parent / "tool-catalog" / "catalogs.yaml"),
    )
)
DNALINUX_CATALOG_PATH = Path(
    os.environ.get(
        "DNALINUX_CATALOG_PATH", str(BASE_DIR.parent / "tool-catalog" / "tools.yaml")
    )
).expanduser()
DNALINUX_PODMAN_BINARY = os.environ.get("DNALINUX_PODMAN_BINARY", "podman")
DNALINUX_RUNTIME_POLL_SECONDS = float(
    os.environ.get("DNALINUX_RUNTIME_POLL_SECONDS", "1.0")
)
DNALINUX_LOG_TAIL_BYTES = int(os.environ.get("DNALINUX_LOG_TAIL_BYTES", 64 * 1024))
DNALINUX_CONTAINER_PIDS_LIMIT = int(
    os.environ.get("DNALINUX_CONTAINER_PIDS_LIMIT", "512")
)
DNALINUX_VALIDATE_IN_CONTAINER = env_bool(
    "DNALINUX_VALIDATE_IN_CONTAINER", True
)

# --- S3 workspace storage ------------------------------------------------

DNALINUX_S3_ENABLED = env_bool("DNALINUX_S3_ENABLED", False)
DNALINUX_S3_BUCKET = os.environ.get("DNALINUX_S3_BUCKET", "")
DNALINUX_S3_PREFIX = os.environ.get("DNALINUX_S3_PREFIX", "")
DNALINUX_S3_REGION = os.environ.get("DNALINUX_S3_REGION", "")
DNALINUX_S3_ENDPOINT_URL = os.environ.get("DNALINUX_S3_ENDPOINT_URL", "")
DNALINUX_S3_ACCESS_KEY_ID = os.environ.get("DNALINUX_S3_ACCESS_KEY_ID", "")
DNALINUX_S3_SECRET_ACCESS_KEY = os.environ.get(
    "DNALINUX_S3_SECRET_ACCESS_KEY", ""
)
DNALINUX_S3_FORCE_PATH_STYLE = env_bool("DNALINUX_S3_FORCE_PATH_STYLE", False)
DNALINUX_S3_STATE_DIR = Path(
    os.environ.get(
        "DNALINUX_S3_STATE_DIR",
        str(Path.home() / ".local" / "state" / "dnalinux-s3"),
    )
).expanduser()
DNALINUX_S3_RCLONE_BINARY = os.environ.get("DNALINUX_S3_RCLONE_BINARY", "rclone")
DNALINUX_S3_FUSERMOUNT_BINARY = os.environ.get(
    "DNALINUX_S3_FUSERMOUNT_BINARY", "fusermount3"
)
DNALINUX_S3_VFS_CACHE_MODE = os.environ.get(
    "DNALINUX_S3_VFS_CACHE_MODE", "writes"
)
DNALINUX_S3_VFS_CACHE_MAX_SIZE = os.environ.get(
    "DNALINUX_S3_VFS_CACHE_MAX_SIZE", "10G"
)
DNALINUX_S3_MOUNT_POLL_SECONDS = float(
    os.environ.get("DNALINUX_S3_MOUNT_POLL_SECONDS", "2.0")
)

# --- Authored Figure workflows -------------------------------------------
# These runs execute generated code in an isolated sandbox after trusted
# preparation/Design Spec validation and submission. The feature is opt-in, so
# a deployment must pin the image digest.
DNALINUX_FIGURES_ENABLED = env_bool("DNALINUX_FIGURES_ENABLED", False)
DNALINUX_FIGURES_IMAGE = os.environ.get("DNALINUX_FIGURES_IMAGE", "dnalinux/biofigure")
DNALINUX_FIGURES_TAG = os.environ.get("DNALINUX_FIGURES_TAG", "3.9.4-src")
DNALINUX_FIGURES_DIGEST = os.environ.get("DNALINUX_FIGURES_DIGEST", "")
DNALINUX_FIGURES_STATE_DIR = Path(
    os.environ.get(
        "DNALINUX_FIGURES_STATE_DIR",
        str(Path.home() / ".local" / "state" / "dnalinux-figures"),
    )
).expanduser()
DNALINUX_FIGURES_POLL_SECONDS = float(
    os.environ.get("DNALINUX_FIGURES_POLL_SECONDS", "2.0")
)
DNALINUX_FIGURES_MAX_DRAFT_FILES = int(
    os.environ.get("DNALINUX_FIGURES_MAX_DRAFT_FILES", "40")
)
DNALINUX_FIGURES_MAX_DRAFT_FILE_BYTES = int(
    os.environ.get("DNALINUX_FIGURES_MAX_DRAFT_FILE_BYTES", str(256 * 1024))
)
DNALINUX_FIGURES_MAX_DRAFT_TOTAL_BYTES = int(
    os.environ.get("DNALINUX_FIGURES_MAX_DRAFT_TOTAL_BYTES", str(1024 * 1024))
)
DNALINUX_FIGURES_MAX_INPUT_BYTES = int(
    os.environ.get("DNALINUX_FIGURES_MAX_INPUT_BYTES", str(512 * 1024 * 1024))
)
DNALINUX_FIGURES_MAX_OUTPUT_BYTES = int(
    os.environ.get("DNALINUX_FIGURES_MAX_OUTPUT_BYTES", str(512 * 1024 * 1024))
)
DNALINUX_FIGURES_MAX_OUTPUT_FILES = int(
    os.environ.get("DNALINUX_FIGURES_MAX_OUTPUT_FILES", "100")
)
DNALINUX_FIGURES_WALL_TIME_SECONDS = int(
    os.environ.get("DNALINUX_FIGURES_WALL_TIME_SECONDS", "1800")
)
DNALINUX_FIGURES_MEMORY_GB = float(os.environ.get("DNALINUX_FIGURES_MEMORY_GB", "6"))
DNALINUX_FIGURES_CPUS = float(os.environ.get("DNALINUX_FIGURES_CPUS", "2"))
DNALINUX_FIGURES_PREFLIGHT_TIMEOUT_SECONDS = int(
    os.environ.get("DNALINUX_FIGURES_PREFLIGHT_TIMEOUT_SECONDS", "120")
)

# --- MCP agent tools / skills (Phase 4) -----------------------------------

DNALINUX_SKILLS_DIR = Path(
    os.environ.get(
        "DNALINUX_SKILLS_DIR", str(BASE_DIR.parent / "skills" / "hermes")
    )
).expanduser()
# "*" (the default) enables every skill in DNALINUX_SKILLS_DIR. A comma-separated
# list restricts the chat prompt and the get_skill MCP tool to that subset.
DNALINUX_ENABLED_SKILLS = env_list("DNALINUX_ENABLED_SKILLS", "*")
# The MCP server acts as one DNALinux user (single-user MVP). Deployment
# registers it with these values; tools still authorize every workspace/plan/run
# against that user.
DNALINUX_MCP_USER_ID = os.environ.get("DNALINUX_MCP_USER_ID", "")
DNALINUX_MCP_WORKSPACE_ID = os.environ.get("DNALINUX_MCP_WORKSPACE_ID", "")

# Global assistant model selection. DNALinux edits Hermes's own config and
# restarts the gateway to apply it; Hermes remains the source of truth.
DNALINUX_HERMES_CONFIG_PATH = Path(
    os.environ.get(
        "DNALINUX_HERMES_CONFIG_PATH", str(Path.home() / ".hermes" / "config.yaml")
    )
).expanduser()
DNALINUX_HERMES_GATEWAY_RESTART_COMMAND = os.environ.get(
    "DNALINUX_HERMES_GATEWAY_RESTART_COMMAND",
    "systemctl --user restart hermes-gateway",
)
DNALINUX_HERMES_MODEL_CHANGE_TIMEOUT = float(
    os.environ.get("DNALINUX_HERMES_MODEL_CHANGE_TIMEOUT", "30")
)
DNALINUX_ENV_PATH = Path(
    os.environ.get("DNALINUX_ENV_PATH", str(BASE_DIR.parent / ".env"))
).expanduser()
DNALINUX_ANTHROPIC_API_KEY = os.environ.get("DNALINUX_ANTHROPIC_API_KEY", "")

# Large uploads spool to a temporary file instead of being buffered in memory.
FILE_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 8 * 1024 * 1024

# --- REST framework -------------------------------------------------------

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ]
    + (["rest_framework.renderers.BrowsableAPIRenderer"] if DEBUG else []),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "config.exceptions.api_exception_handler",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "DNALinux API",
    "DESCRIPTION": "AI-powered bioinformatics workspace (MVP).",
    "VERSION": DNALINUX_APP_VERSION,
    "SERVE_INCLUDE_SCHEMA": False,
}

# --- Sessions, CSRF, CORS -------------------------------------------------

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False  # the SPA reads the token and echoes it in X-CSRFToken
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = env_bool("DNALINUX_HTTPS", False)
SESSION_COOKIE_SECURE = env_bool("DNALINUX_HTTPS", False)
SECURE_SSL_REDIRECT = env_bool("DNALINUX_HTTPS", False)
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Production-safe headers (also emitted by nginx).
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SECURE_HSTS_SECONDS = (
    int(os.environ.get("DNALINUX_HSTS_SECONDS", "31536000"))
    if env_bool("DNALINUX_HTTPS", False)
    else 0
)
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("DNALINUX_HTTPS", False)
SECURE_HSTS_PRELOAD = env_bool(
    "DNALINUX_HSTS_PRELOAD", env_bool("DNALINUX_HTTPS", False)
)
FILE_UPLOAD_PERMISSIONS = 0o644

CORS_ALLOW_CREDENTIALS = True
CORS_ALLOWED_ORIGINS = env_list(
    "DNALINUX_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
)
CSRF_TRUSTED_ORIGINS = env_list(
    "DNALINUX_CSRF_TRUSTED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
)

# --- Logging --------------------------------------------------------------

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {"class": "logging.StreamHandler"},
    },
    "root": {"handlers": ["console"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO")},
}
