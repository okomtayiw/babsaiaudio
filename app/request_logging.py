"""Bounded HTTP logging without consuming or replacing request/response streams."""
import json
import logging
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

logger = logging.getLogger("app.http")
BODY_LIMIT = 8192


class AccessLogFilter(logging.Filter):
    def filter(self, record):
        # Uvicorn access args: client, method, path-with-query, HTTP version, status.
        if isinstance(record.args, tuple) and len(record.args) == 5:
            args = list(record.args)
            path = str(args[2])
            if "?" in path:
                base, query = path.split("?", 1)
                keys = [k for k, _ in parse_qsl(query[:8192], keep_blank_values=True)][:100]
                args[2] = base + "?" + urlencode([(k, "[omitted]") for k in keys])
                record.args = tuple(args)
        return True


def sensitive(key):
    key = str(key).lower().replace("-", "_")
    return any(part in key for part in ("password", "secret", "token", "authorization",
                                        "cookie", "api_key", "apikey", "credential"))


def redact(value, depth=0):
    if depth > 12:
        return "[depth limit]"
    if isinstance(value, dict):
        return {str(k): "[redacted]" if sensitive(k) else redact(v, depth + 1)
                for k, v in list(value.items())[:100]}
    if isinstance(value, list):
        return [redact(v, depth + 1) for v in value[:100]]
    if isinstance(value, str):
        if value.startswith(("http://", "https://")):
            try:
                parts = urlsplit(value)
                host = parts.netloc.rsplit("@", 1)[-1]
                query = urlencode([(k, "[redacted]" if sensitive(k) else v)
                                   for k, v in parse_qsl(parts.query, keep_blank_values=True)])
                value = urlunsplit((parts.scheme, host, parts.path, query, ""))
            except ValueError:
                return "[invalid URL]"
        return value[:2000]
    return value


def body_summary(content_type, body, size):
    if "json" not in content_type.lower():
        return {"omitted": "non-JSON body", "bytes": size}
    if size > BODY_LIMIT:
        return {"omitted": "JSON body exceeds 8192 bytes", "bytes": size}
    try:
        return redact(json.loads(body)) if body else None
    except (ValueError, UnicodeDecodeError, RecursionError):
        return {"omitted": "invalid JSON", "bytes": size}


class RequestLoggingMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request_id = uuid4().hex
        started = time.monotonic()
        headers = dict(scope.get("headers", []))
        request_type = headers.get(b"content-type", b"").decode("latin-1")[:512]
        request_body, response_body = bytearray(), bytearray()
        request_size = response_size = 0
        status, response_type = 500, ""

        def emit(event, **values):
            logger.info("%s", json.dumps({"event": event, "request_id": request_id,
                        **values}, ensure_ascii=True))

        emit("http.request", method=scope["method"], path=scope.get("path", "")[:2000],
             content_type=request_type,
             query_keys=[k for k, _ in parse_qsl(
                 scope.get("query_string", b"")[:8192].decode("latin-1"))][:100])

        async def logged_receive():
            nonlocal request_size
            message = await receive()
            if message["type"] == "http.request":
                chunk = message.get("body", b"")
                request_size += len(chunk)
                if "json" in request_type.lower():
                    request_body.extend(chunk[:max(0, BODY_LIMIT - len(request_body))])
            return message

        async def logged_send(message):
            nonlocal status, response_type, response_size
            if message["type"] == "http.response.start":
                status = message["status"]
                response_type = dict(message.get("headers", [])).get(
                    b"content-type", b"").decode("latin-1")
            elif message["type"] == "http.response.body":
                chunk = message.get("body", b"")
                response_size += len(chunk)
                if "json" in response_type.lower():
                    response_body.extend(chunk[:max(0, BODY_LIMIT - len(response_body))])
            await send(message)

        outcome = "completed"
        try:
            await self.app(scope, logged_receive, logged_send)
        except BaseException as exc:
            outcome = type(exc).__name__
            logger.exception("HTTP request failed request_id=%s", request_id)
            raise
        finally:
            emit("http.response", method=scope["method"], path=scope.get("path", "")[:2000],
                 status=status, duration_ms=round((time.monotonic() - started) * 1000, 2),
                 outcome=outcome, request_body=body_summary(request_type, request_body, request_size),
                 response_body=body_summary(response_type, response_body, response_size))
