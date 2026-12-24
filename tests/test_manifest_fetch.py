"""Manifest fetches must survive a transient server or network failure."""

import http.server
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from clang_tool_chain import manifest


class _Handler(http.server.BaseHTTPRequestHandler):
    # Statuses to answer with, in order. 0 drops the connection without a reply.
    statuses: list[int] = []
    requests = 0

    def do_GET(self) -> None:
        status = self.statuses[min(type(self).requests, len(self.statuses) - 1)]
        type(self).requests += 1
        if status == 0:
            self.close_connection = True
            return
        self.send_response(status)
        self.end_headers()
        self.wfile.write(b'{"ok": true}')

    def log_message(self, format: str, *args: object) -> None:
        pass


class TestManifestFetch(unittest.TestCase):
    def setUp(self) -> None:
        _Handler.requests = 0
        server = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}/manifest.json"
        delays = patch.object(manifest, "_RETRY_DELAYS_S", (0.0, 0.0))
        delays.start()
        self.addCleanup(delays.stop)

    def _fetch(self, *statuses: int) -> object:
        _Handler.statuses = list(statuses)
        return manifest._fetch_json_raw(self.url)

    def test_transient_failures_are_retried(self) -> None:
        self.assertEqual(self._fetch(503, 0, 200), {"ok": True})
        self.assertEqual(_Handler.requests, 3)

    def test_retries_are_bounded(self) -> None:
        with self.assertRaisesRegex(manifest.ToolchainInfrastructureError, "503"):
            self._fetch(503)
        self.assertEqual(_Handler.requests, 3)

    def test_missing_manifest_fails_at_once(self) -> None:
        with self.assertRaisesRegex(manifest.ToolchainInfrastructureError, "404"):
            self._fetch(404)
        self.assertEqual(_Handler.requests, 1)


class TestManifestOrigin(unittest.TestCase):
    def test_source_does_not_name_githubusercontent(self) -> None:
        """raw.githubusercontent.com is throttled per client; use GitHub Pages (#54)."""
        source = Path(manifest.__file__).parent
        found = [str(p) for p in source.rglob("*.py") if "githubusercontent" in p.read_text(encoding="utf-8")]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
