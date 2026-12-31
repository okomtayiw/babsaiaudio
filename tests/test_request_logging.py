import json
import unittest

from fastapi import FastAPI, Request
from fastapi.responses import Response, StreamingResponse
from fastapi.testclient import TestClient

from app.request_logging import RequestLoggingMiddleware


class RequestLoggingTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.add_middleware(RequestLoggingMiddleware)

        @app.post("/echo")
        async def echo(request: Request):
            return await request.json()

        @app.post("/audio")
        async def audio(request: Request):
            return Response(await request.body(), media_type="audio/wav")

        @app.get("/stream")
        async def stream():
            async def chunks():
                yield b'{"status":'
                yield b'"UP"}'
            return StreamingResponse(chunks(), media_type="application/json")

        @app.get("/error")
        async def error():
            raise RuntimeError("test conversion failure")

        self.client = TestClient(app, raise_server_exceptions=False)

    def events(self, captured):
        return [json.loads(record.getMessage()) for record in captured.records
                if record.getMessage().startswith("{")]

    def test_json_response_unchanged_and_credentials_redacted(self):
        payload = {"url": "https://user:private@example.com/test?token=url-secret&v=abc",
                   "password": "body-secret", "nested": {"api_key": "nested-secret"},
                   "jobId": "test-job"}
        with self.assertLogs("app.http", level="INFO") as captured:
            response = self.client.post("/echo?token=query-secret", json=payload,
                                        headers={"Authorization": "Bearer header-secret",
                                                 "Cookie": "session=cookie-secret"})
        self.assertEqual(response.json(), payload)
        output = "\n".join(captured.output)
        for secret in ("body-secret", "nested-secret", "url-secret", "query-secret",
                       "header-secret", "cookie-secret", "user:private"):
            self.assertNotIn(secret, output)
        events = self.events(captured)
        self.assertEqual(events[0]["event"], "http.request")
        self.assertEqual(events[0]["request_id"], events[1]["request_id"])
        self.assertEqual(events[1]["status"], 200)
        self.assertEqual(events[1]["response_body"]["jobId"], "test-job")

    def test_binary_request_and_response_not_buffered_or_logged(self):
        audio = b"private-audio-data" * 10000
        with self.assertLogs("app.http", level="INFO") as captured:
            response = self.client.post("/audio", content=audio,
                                        headers={"Content-Type": "audio/wav"})
        self.assertEqual(response.content, audio)
        self.assertNotIn("private-audio-data", "\n".join(captured.output))
        event = self.events(captured)[-1]
        self.assertEqual(event["request_body"]["bytes"], len(audio))
        self.assertEqual(event["response_body"]["bytes"], len(audio))

    def test_large_json_body_omitted_without_changing_response(self):
        payload = {"data": "private-large-data" * 1000}
        with self.assertLogs("app.http", level="INFO") as captured:
            response = self.client.post("/echo", json=payload)
        self.assertEqual(response.json(), payload)
        self.assertNotIn("private-large-data", "\n".join(captured.output))
        self.assertIn("exceeds 8192", "\n".join(captured.output))

    def test_streaming_response_preserved(self):
        with self.assertLogs("app.http", level="INFO") as captured:
            response = self.client.get("/stream")
        self.assertEqual(response.content, b'{"status":"UP"}')
        self.assertEqual(self.events(captured)[-1]["response_body"], {"status": "UP"})

    def test_error_logged_and_still_returns_500(self):
        with self.assertLogs("app.http", level="INFO") as captured:
            response = self.client.get("/error")
        self.assertEqual(response.status_code, 500)
        self.assertIn("test conversion failure", "\n".join(captured.output))
        event = self.events(captured)[-1]
        self.assertEqual(event["status"], 500)
        self.assertEqual(event["outcome"], "RuntimeError")
