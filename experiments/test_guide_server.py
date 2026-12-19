"""An isolated guide, synthetic feedback and an ephemeral loopback port."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from http.client import HTTPConnection
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"
GUIDE = "/docs/design-guide.html"


class GuideServerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.docs = Path(tmp.name).resolve() / "docs"
        self.inbox = self.docs / "feedback"
        self.inbox.mkdir(parents=True)
        self.tools = self.docs / "reader/guide"
        shutil.copytree(DOCS / "reader/guide", self.tools)
        shutil.copyfile(DOCS / "design-guide.md", self.docs / "design-guide.md")
        self.note = {
            "format": "duckfoundry.feedback.v1",
            "id": "F-1234567890abcdef",
            "no": "06",
            "itemId": "core-6-3",
            "author": "测试",
            "kind": "疑问",
            "at": "2026-12-19T00:00:00.000Z",
            "idea": "测试 </script> 与刷新",
            "check": "只交接一条",
        }
        entry = (
            "import serve; s=serve.server(0); "
            "print(s.server_port, flush=True); s.serve_forever()"
        )
        proc = subprocess.Popen(
            [sys.executable, "-B", "-c", entry],
            cwd=self.tools,
            stdout=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait, timeout=5)
        self.addCleanup(proc.terminate)
        self.port = int(proc.stdout.readline())
        self.headers = {
            "Content-Type": "application/json",
            "X-Guide-Feedback": "1",
            "Origin": f"http://127.0.0.1:{self.port}",
        }

    def request(self, method, path, status, body=None, headers=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=4)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            data = response.read().decode("utf-8")
            self.assertEqual(response.status, status, data[:100])
            self.assertNotIn("Access-Control-Allow-Origin", response.headers)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(response.headers["X-Frame-Options"], "DENY")
            if status == 302:
                self.assertEqual(response.headers["Location"], GUIDE)
            if status >= 400:
                self.assertTrue(json.loads(data)["error"])
            return data
        finally:
            conn.close()

    def post(self, obj, status=200, headers=None, path="/feedback"):
        body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        return json.loads(
            self.request("POST", path, status, body, headers or self.headers)
        )

    def test_receive_refresh_and_retry_after_cli_receipt(self):
        self.request("GET", "/", 302)
        before = self.request("GET", GUIDE, 200)
        self.assertIn('data-inbox="local"', before)
        self.assertIn("connect-src 'self'", before)
        self.assertNotIn(self.note["id"], before)
        row = self.post(self.note)["record"]
        self.assertEqual((row["note"], row["events"]), (self.note, []))
        path = "/docs/feedback/" + self.note["id"] + ".json"
        self.assertEqual(json.loads(self.request("GET", path, 200)), row)
        fresh = self.request("GET", GUIDE, 200)
        self.assertIn(self.note["id"], fresh)
        self.assertNotIn(self.note["idea"], fresh)
        self.assertEqual(self.post(self.note)["record"], row)
        self.post({**self.note, "idea": "同编号异文"}, 400)
        subprocess.run(
            [
                sys.executable,
                "-B",
                "feedback.py",
                "read",
                self.note["id"],
                "--by",
                "Codex/测试",
                "-m",
                "合成回执",
            ],
            cwd=self.tools,
            check=True,
            capture_output=True,
        )
        retry = self.post(self.note)["record"]
        self.assertEqual(retry["receivedAt"], row["receivedAt"])
        self.assertEqual(retry["events"][0]["action"], "read")
        self.assertIn("合成回执", self.request("GET", GUIDE, 200))
        self.assertEqual(len(list(self.inbox.iterdir())), 1)

    def test_live_receipts_are_read_only_and_same_origin(self):
        path = "/feedback/receipts"
        self.assertEqual(json.loads(self.request("GET", path, 200)), {"rows": []})
        record = self.post(self.note)["record"]
        self.assertEqual(json.loads(self.request("GET", path, 200)), {"rows": [record]})
        self.request("GET", path, 403, headers={"Origin": "https://other.example"})
        self.request("GET", path, 403, headers={"Host": "other.example"})
        self.post(self.note, 404, path=path)
        self.assertEqual(json.loads(self.request("GET", path, 200))["rows"][0]["events"], [])

    def test_reject_foreign_or_malformed_post(self):
        for header in self.headers:
            subset = self.headers.copy()
            subset.pop(header)
            self.post(self.note, 415 if header == "Content-Type" else 403, subset)
        for name, value, status in (
            ("Origin", "null", 403),
            ("Origin", "http://localhost:8765", 403),
            ("Host", "other.example", 403),
            ("X-Guide-Feedback", "0", 403),
            ("Content-Type", "text/plain", 415),
            ("Transfer-Encoding", "chunked", 413),
        ):
            self.post(self.note, status, {**self.headers, name: value})
        self.post(self.note, 404, path="/feedback/read")
        self.post(b" " * 32769, 413)
        for invalid in (
            [self.note],
            {"notes": [self.note]},
            {**self.note, "action": "read"},
            {**self.note, "events": []},
            {**self.note, "id": "../invalid"},
            b'{"id":"x","id":"x"}',
            b"\xff",
            b"[" * 4096,
        ):
            self.post(invalid, 400)
        self.assertFalse(list(self.inbox.iterdir()))

    def test_only_linked_docs_and_known_tickets(self):
        self.request("GET", GUIDE, 403, headers={"Host": "evil.example"})
        self.request("GET", "/docs/design-guide.md", 200)
        (self.inbox / "README.md").symlink_to(self.docs / "design-guide.md")
        (self.docs / "private.md").write_text("private")
        for path in (
            "/",
            "/../AGENTS.md",
            "/reader/guide/serve.py",
            "/private.md",
            "/feedback/README.md",
            "/feedback/private.json",
            "/feedback/F-1111111111111111.json",
            "/%2e%2e/AGENTS.md",
        ):
            self.request("GET", "/docs" + path, 404)
