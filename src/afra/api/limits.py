"""Bound HTTP bytes before forwarding each chunk to the request parser."""

from starlette.formparsers import MultiPartException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class RequestLimit:
    def __init__(self, app: ASGIApp, maximum: int) -> None:
        if maximum <= 0:
            raise ValueError("Request size limit must be positive")
        self.app = app
        self.maximum = maximum

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        total = 0
        exceeded = False
        rejection = JSONResponse(
            {"code": "UPLOAD_TOO_LARGE", "status": 413, "detail": "Request exceeds size limit"},
            status_code=413,
        )
        for key, length in scope["headers"]:
            if key.lower() == b"content-length" and (
                not length.isdigit() or len(length) > 20 or int(length) > self.maximum
            ):
                await rejection(scope, receive, send)
                return

        async def bounded_receive() -> Message:
            nonlocal total, exceeded
            message = await receive()
            total += len(message.get("body", b""))
            if total > self.maximum:
                exceeded = True
                # Starlette closes partial multipart files on this exception.
                raise MultiPartException("Request exceeds size limit")
            return message

        async def bounded_send(message: Message) -> None:
            if not exceeded:
                await send(message)

        try:
            await self.app(scope, bounded_receive, bounded_send)
        except MultiPartException:
            if not exceeded:
                raise
        if exceeded:
            await rejection(scope, receive, send)
