"""Deprecated: the dedicated ws proxy service file.

The WebSocket proxy was consolidated into the main FastAPI application at
`src.app`. If you want a separate process, either run
`src.ws_proxy_service` (this file) before fully removing it, or prefer the
single-process deployment and remove this module.
"""

raise ImportError("ws_proxy_service is deprecated; use src.app which hosts the WebSocket route")
