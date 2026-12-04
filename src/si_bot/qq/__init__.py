"""QQ Official Bot API v2 client package."""

from .api import QQRestClient, strip_urls
from .auth import QQTokenManager
from .gateway import QQGatewayClient
from .menu import sync_menu_and_panels
from .models import Attachment, MessageEvent

__all__ = [
    "Attachment",
    "MessageEvent",
    "QQGatewayClient",
    "QQRestClient",
    "QQTokenManager",
    "strip_urls",
    "sync_menu_and_panels",
]
