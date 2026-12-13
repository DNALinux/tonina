#!/usr/bin/env python3
"""Tiny OpenAI-compatible fake for the Playwright E2E suite."""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    server_version = "FakeHermes/1.0"

    def log_message(self, *args):  # keep Playwright output quiet
        pass

    def _json(self, payload):
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._json(
                {"status": "ok", "platform": "hermes-agent", "version": "1.0.3"}
            )
        elif self.path == "/v1/capabilities":
            self._json(
                {
                    "object": "hermes.api_server.capabilities",
                    "model": "hermes-agent",
                    "features": {
                        "chat_completions": True,
                        "chat_completions_streaming": True,
                        "responses_api": True,
                        "tool_progress_events": True,
                    },
                }
            )
        elif self.path == "/api/model/options":
            self._json(
                {
                    "provider": "fake-ollama",
                    "model": "fake-e2e-model",
                    "providers": [],
                }
            )
        elif self.path == "/v1/skills":
            self._json({"object": "list", "data": []})
        elif self.path == "/v1/models":
            self._json(
                {"object": "list", "data": [{"id": "hermes-agent", "object": "model"}]}
            )
        else:
            self._json({"error": {"message": "not found"}})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {}
        if self.path == "/v1/chat/completions":
            if payload.get("stream"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                for text in ("E2E ", "reply"):
                    chunk = {
                        "choices": [{"index": 0, "delta": {"content": text}}]
                    }
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                    self.wfile.flush()
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
                return
            self._json(
                {
                    "id": "chatcmpl-e2e",
                    "object": "chat.completion",
                    "choices": [
                        {
                            "index": 0,
                            "message": {
                                "role": "assistant",
                                "content": "E2E reply",
                            },
                            "finish_reason": "stop",
                        }
                    ],
                }
            )
        elif self.path == "/v1/responses":
            self._json(
                {
                    "id": "resp-e2e",
                    "status": "completed",
                    "output": [
                        {
                            "type": "message",
                            "role": "assistant",
                            "content": [
                                {"type": "output_text", "text": "E2E reply"}
                            ],
                        }
                    ],
                }
            )
        else:
            self._json({"error": {"message": "not found"}})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8650
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
