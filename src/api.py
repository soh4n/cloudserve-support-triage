from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from src.pipeline import SupportSystem, default_data_paths
from src.route import DEFAULT_MAX_INTENT_ESCALATION_RATE


DEMO_PAGE = Path(__file__).resolve().parent / "web" / "index.html"


def main() -> None:
    docs_default, training_default = default_data_paths()
    system = SupportSystem(
        documents_path=os.environ.get("DOCUMENTATION_PATH", str(docs_default)),
        training_path=os.environ.get("TRAINING_DATA_PATH", str(training_default)),
        decision_db=os.environ.get("DECISION_DB", "storage/decisions.sqlite3"),
        confidence_threshold=float(os.environ.get("CONFIDENCE_THRESHOLD", "0.80")),
        retrieval_min_score=float(os.environ.get("RETRIEVAL_MIN_SCORE", "0.06")),
        kill_switch_path=os.environ.get("KILL_SWITCH_PATH", "storage/AUTO_RESPONSE_DISABLED"),
        max_intent_escalation_rate=float(
            os.environ.get("MAX_INTENT_ESCALATION_RATE", str(DEFAULT_MAX_INTENT_ESCALATION_RATE))
        ),
        max_doc_age_days=float(os.environ.get("MAX_DOC_AGE_DAYS", "180")),
    )

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _write(self, status: int, payload: Any) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send(status, body, "application/json; charset=utf-8")

        def do_GET(self) -> None:
            url = urlparse(self.path)
            if url.path in {"/", "/index.html"}:
                self._send(200, DEMO_PAGE.read_bytes(), "text/html; charset=utf-8")
            elif url.path == "/health":
                self._write(200, {
                    "status": "ok",
                    "logged_decisions": system.logger.count(),
                    "automatic_responses_disabled": system.kill_switch_path.exists(),
                })
            elif url.path == "/decisions":
                try:
                    limit = int(parse_qs(url.query).get("limit", ["20"])[0])
                except ValueError:
                    limit = 20
                self._write(200, system.logger.recent(limit))
            elif url.path == "/metrics":
                body = system.metrics.render(system.kill_switch_path.exists()).encode("utf-8")
                self._send(200, body, "text/plain; version=0.0.4; charset=utf-8")
            else:
                self._write(404, {"error": "Not found"})

        def do_POST(self) -> None:
            if self.path != "/process":
                self._write(404, {"error": "Not found"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw = json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as error:
                self._write(400, {"error": f"Invalid JSON request: {error}"})
                return
            self._write(200, system.process(raw))

        def log_message(self, fmt: str, *args: object) -> None:
            print(f"{self.address_string()} - {fmt % args}")

    port = int(os.environ.get("PORT", "8000"))
    # Loopback by default so the demo is not exposed to other machines; set HOST=0.0.0.0 to share it.
    host = os.environ.get("HOST", "127.0.0.1")
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"CloudServe support API listening on http://127.0.0.1:{port} (open it in a browser for the demo page)")
    server.serve_forever()


if __name__ == "__main__":
    main()
