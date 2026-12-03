from __future__ import annotations

import json
import os
import threading
import unittest
import urllib.error
import urllib.request

from sentinel.web import MINT_RE, make_server

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(REPO, "fixtures", "demo-long-tail.json")
BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"


@unittest.skipUnless(os.path.exists(DEMO), "demo fixture not recorded")
class TestWebDemo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = make_server("127.0.0.1", 0, DEMO, allow_live=False)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def get(self, path: str, method: str = "GET"):
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method)
        try:
            with urllib.request.urlopen(request, timeout=10) as resp:
                return resp.status, dict(resp.headers), resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read().decode("utf-8")

    def test_landing_lists_the_recorded_scans(self):
        status, headers, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertIn("SENTINEL", body)
        self.assertIn("BONK", body)
        self.assertIn("What do I actually know", body)

    def test_landing_says_which_mints_the_offline_server_can_answer(self):
        """P1-3: the form used to invite any mint while only two had answers."""
        status, _, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("Offline demo", body)
        self.assertIn("the only mints this offline server can answer", body)
        self.assertIn("--allow-live", body)

    def test_scan_renders_the_memo_and_the_ledger(self):
        status, _, body = self.get(f"/scan?mint={BONK}")
        self.assertEqual(status, 200)
        for section in ("Market snapshot", "Flags", "Run log", "Evidence ledger", "The memo, as the CLI prints it"):
            self.assertIn(section, body)
        self.assertIn("[E", body)
        self.assertIn("GRADE", body)

    def test_json_endpoint_exposes_the_audit_trail(self):
        status, headers, body = self.get(f"/scan.json?mint={BONK}")
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers["Content-Type"])
        payload = json.loads(body)
        self.assertEqual(payload["mint"], BONK)
        self.assertTrue(payload["evidence"])
        self.assertTrue(all("source" in entry for entry in payload["evidence"]))

    def test_security_headers_are_set(self):
        _, headers, _ = self.get("/")
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_health_endpoint(self):
        status, _, body = self.get("/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "ok")

    def test_a_bad_mint_is_a_400_not_a_traceback(self):
        status, _, body = self.get("/scan?mint=../../etc/passwd")
        self.assertEqual(status, 400)
        self.assertIn("not look like a Solana mint", body)

    def test_unknown_mint_in_the_recording_is_a_404(self):
        status, _, body = self.get("/scan?mint=" + "A" * 44)
        self.assertEqual(status, 404)
        self.assertIn("No memo could be produced", body)

    def test_unknown_mint_page_offers_the_recorded_examples_and_live_mode(self):
        """P1-3: a judge pasting a random mint must not hit a dead end."""
        status, _, body = self.get("/scan?mint=" + "A" * 44)
        self.assertEqual(status, 404)
        self.assertIn("not in the recording", body)
        self.assertIn("open the memo", body)
        self.assertIn("--allow-live", body)
        self.assertIn("python3 -m sentinel scan", body)

    def test_live_scans_are_refused_unless_enabled(self):
        status, _, body = self.get(f"/scan?mint={BONK}&mode=live")
        self.assertEqual(status, 403)
        self.assertIn("--allow-live", body)

    def test_post_is_refused(self):
        status, _, _ = self.get("/", method="POST")
        self.assertEqual(status, 405)

    def test_unknown_path_is_a_404(self):
        status, _, _ = self.get("/nope")
        self.assertEqual(status, 404)

    def test_mint_pattern(self):
        self.assertTrue(MINT_RE.match(BONK))
        self.assertFalse(MINT_RE.match("0OIl" * 8))
        self.assertFalse(MINT_RE.match("short"))


if __name__ == "__main__":
    unittest.main()
