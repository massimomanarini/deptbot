"""A tiny local webhook receiver for trying lead capture without a real endpoint.

    python examples/webhook_receiver.py            # listens on 127.0.0.1:8787
    export LEAD_WEBHOOK_URL=http://127.0.0.1:8787/lead
    python examples/run_demo.py configs/siti-veloci.yaml

Every request it receives (GET or POST) is printed. Development only.
"""

from __future__ import annotations

import json
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer


class Receiver(BaseHTTPRequestHandler):
    def _handle(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode("utf-8") if length else ""
        url = urllib.parse.urlsplit(self.path)
        data = dict(urllib.parse.parse_qsl(url.query))
        if body:
            try:
                data.update(json.loads(body))
            except ValueError:
                data.update(urllib.parse.parse_qsl(body))
        print(f"\n--- {self.command} {url.path}")
        for key, value in data.items():
            print(f"  {key}: {value}")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok": true}')

    do_GET = do_POST = _handle

    def log_message(self, *args) -> None:
        pass


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8787
    print(f"Webhook receiver on http://127.0.0.1:{port}/lead (Ctrl+C to stop)")
    HTTPServer(("127.0.0.1", port), Receiver).serve_forever()


if __name__ == "__main__":
    main()
