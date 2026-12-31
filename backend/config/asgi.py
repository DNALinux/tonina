import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

# Import Django's ASGI app before routing modules that touch models.
django_asgi_application = get_asgi_application()

from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import OriginValidator  # noqa: E402
from django.conf import settings  # noqa: E402

from apps.chat import run_replies  # noqa: E402
from apps.chat.routing import websocket_urlpatterns as chat_websocket_urls  # noqa: E402
from apps.events.routing import websocket_urlpatterns as event_websocket_urls  # noqa: E402

websocket_urlpatterns = chat_websocket_urls + event_websocket_urls


def _allowed_ws_origins() -> list[str]:
    """Trust the SPA/dev origins plus every configured host."""
    origins = set(settings.CSRF_TRUSTED_ORIGINS or [])
    for host in settings.ALLOWED_HOSTS:
        if host == "*":
            continue
        origins.add(f"http://{host}")
        origins.add(f"https://{host}")
    return sorted(origins)


_router = ProtocolTypeRouter(
    {
        "http": django_asgi_application,
        "websocket": OriginValidator(
            AuthMiddlewareStack(URLRouter(websocket_urlpatterns)),
            allowed_origins=_allowed_ws_origins(),
        ),
    }
)


async def application(scope, receive, send):
    run_replies.ensure_watching()
    await _router(scope, receive, send)
