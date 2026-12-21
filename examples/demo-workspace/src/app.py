from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import json


SERVICE_STATE = {
    "service": "verified-capability-demo",
    "capability_status": "IMPLEMENTED",
    "evidence_policy": "claims require tests",
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - stdlib API name
        if self.path == "/health":
            body = {"status": "ok"}
            status = 200
        elif self.path == "/capabilities":
            body = SERVICE_STATE
            status = 200
        else:
            body = {"error": "not_found"}
            status = 404
        encoded = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, format: str, *args: object) -> None:
        return


def make_server(host: str = "127.0.0.1", port: int = 8765) -> HTTPServer:
    return HTTPServer((host, port), Handler)


if __name__ == "__main__":
    print("Serving on http://127.0.0.1:8765")
    make_server().serve_forever()
