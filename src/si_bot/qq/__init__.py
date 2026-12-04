"""QQ Official Bot API v2 client package."""

from .api import QQRestClient, strip_urls
from .auth import QQTokenManager
from .gateway import QQGatewayClient
from .models import Attachment, MessageEvent

__all__ = [
    "Attachment",
    "MessageEvent",
    "QQGatewayClient",
    "QQRestClient",
    "QQTokenManager",
    "strip_urls",
]
