"""Local-only release boundary, preserving all Phase 8 routes and stored results."""
import asyncio
import logging
import re

from starlette.responses import JSONResponse
from src.procurement_ui.app import create_app as ui_app

log = logging.getLogger("prp.release")
HOST = re.compile(rb"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?\Z", re.I)
HEADERS = {
    b"cache-control": b"no-store",
    b"x-content-type-options": b"nosniff",
    b"x-frame-options": b"DENY",
    b"referrer-policy": b"no-referrer",
    b"permissions-policy": b"camera=(), microphone=(), geolocation=()",
}

class ReleaseBoundary:
    """Reject foreign hosts/origins, bound payloads and concurrent requests."""
    def __init__(self, app, concurrency=24):
        self.app = app
        self.capacity = concurrency
        self.active = 0

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False
        async def secured(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = [(k,v) for k,v in message.get("headers", []) if k.lower() not in HEADERS]
                message["headers"] = headers + list(HEADERS.items())
            await send(message)

        async def reject(code, detail, headers=None):
            await JSONResponse({"detail": detail}, status_code=code, headers=headers)(scope, receive, secured)

        def values(key):
            return [v for k,v in scope.get("headers", []) if k.lower() == key]

        hosts, origins, sizes = values(b"host"), values(b"origin"), values(b"content-length")
        if len(hosts) != 1 or not HOST.fullmatch(hosts[0]):
            return await reject(400, "Unsupported host")
        if origins and (len(origins) != 1 or origins[0].lower() != scope["scheme"].encode() + b"://" + hosts[0].lower()):
            return await reject(403, "Cross-origin request not permitted")
        if len(sizes) > 1 or (sizes and not re.fullmatch(rb"[0-9]{1,12}", sizes[0])):
            return await reject(400, "Invalid content length")
        if sizes and values(b"transfer-encoding"):
            return await reject(400, "Ambiguous request framing")
        if values(b"content-encoding") not in ([], [b"identity"]):
            return await reject(415, "Compressed request bodies not supported")

        method = scope["method"]
        limit = 256 * 1024 if scope["path"] == "/api/v1/batches" and method == "POST" else 32 * 1024
        if method in ("POST", "PUT", "PATCH") and sizes and int(sizes[0]) > limit:
            return await reject(413, "Request exceeds endpoint size limit")
        if self.active >= self.capacity:
            return await reject(503, "Service busy; retry shortly", {"Retry-After": "2"})
        self.active += 1
        try:
            if method in ("POST", "PUT", "PATCH"):
                # Read within a deadline before handing the bounded body to Phase 6.
                data = bytearray()
                try:
                    async with asyncio.timeout(15):
                        while True:
                            message = await receive()
                            if message["type"] == "http.disconnect":
                                return
                            data.extend(message.get("body", b""))
                            if len(data) > limit:
                                return await reject(413, "Request exceeds endpoint size limit")
                            if not message.get("more_body", False):
                                break
                except TimeoutError:
                    return await reject(408, "Request body deadline exceeded")
                if sizes and int(sizes[0]) != len(data):
                    return await reject(400, "Invalid content length")
                ctype=values(b"content-type")
                if data and (len(ctype)!=1 or ctype[0].split(b";",1)[0].strip().lower() !=
                             (b"text/csv" if scope["path"]=="/api/v1/batches" and method=="POST" else b"application/json")):
                    return await reject(415, "Unsupported request content type")
                consumed = False
                original = receive
                async def replay():
                    nonlocal consumed
                    if not consumed:
                        consumed = True
                        return {"type":"http.request","body":bytes(data),"more_body":False}
                    return await original()
                receive = replay
            await self.app(scope, receive, secured)
        except Exception:
            # Do not log query strings, credentials, prompts, request bodies or exception messages.
            log.error("Unexpected request failure")
            if not started:
                await reject(500, "Unexpected request failure")
            else:
                # The response started already; do not expose error details.
                raise RuntimeError("Response interrupted") from None
        finally:
            self.active -= 1

def create_app(settings=None, model_factory=None, language=None):
    app=ui_app(settings, model_factory, language)
    app.add_middleware(ReleaseBoundary)
    return app
