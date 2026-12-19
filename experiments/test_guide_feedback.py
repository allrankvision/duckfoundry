"""Synthetic project inboxes only. No browser, network, device or shared records."""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = Path("docs/reader/guide/feedback.py")


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.inbox = self.root / "docs/feedback"
        self.inbox.mkdir(parents=True)
        for rel in (
            "docs/design-guide.md",
            CLI,
            CLI.with_name("build.py"),
            CLI.with_name("layout.html"),
            CLI.with_name("guide.js"),
            CLI.with_name("figures.js"),
            *(file.relative_to(ROOT) for file in (ROOT / CLI.parent).glob("*_figures.js")),
        ):
            (self.root / rel).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(ROOT / rel, self.root / rel)
        self.note = {
            "format": "duckfoundry.feedback.v1",
            "id": "F-1234567890abcdef",
            "no": "02",
            "itemId": "core-2-1",
            "author": "合成测试",
            "kind": "疑问",
            "at": "2026-12-19T00:01:02.000Z",
            "idea": "能否分开统计过期的来源？",
            "check": "比较两组同条件记录。",
        }
        self.key = self.note["id"]
        self.record = self.inbox / (self.key + ".json")

    def call(self, *args, raw="", success=True, cwd=None, tool=CLI):
        proc = subprocess.run(
            [sys.executable, "-B", str(self.root / tool), *args],
            input=raw,
            text=True,
            capture_output=True,
            check=False,
            cwd=cwd or self.root,
        )
        self.assertEqual(proc.returncode == 0, success, proc.stdout + proc.stderr)
        return proc.stdout if success else proc.stderr

    def receive(self, success=True, **changes):
        return self.call(
            "receive", "-", raw=json.dumps({**self.note, **changes}), success=success
        )

    def event(self, kind, text, success=True):
        return self.call(
            kind, self.key, "--by", "Codex/合成", "-m", text, success=success
        )

    def test_read_only_lookup_and_timeline(self):
        self.receive()
        start = self.record.read_bytes()
        self.assertIn("未读 1", self.call("pending"))
        self.assertEqual(json.loads(self.call("show", self.key))["events"], [])
        self.assertIn("保留原记录", self.receive())
        self.assertEqual(self.record.read_bytes(), start)
        self.event("reply", "未读不能抢答", success=False)
        self.event("read", " ", success=False)
        self.assertEqual(self.record.read_bytes(), start)
        self.event("read", "希望核对输入来源。")
        self.assertIn("未答复 1", self.call("pending"))
        self.event("close", "未答不能关闭", success=False)
        self.event("reply", "会按来源分别统计。")
        self.event("verify", "重放同一段时间。")
        self.assertIn("待跟进 1", self.call("pending"))
        self.event("close", "已查验两组记录。")
        self.assertNotIn(self.key, self.call("pending"))
        self.event("reopen", "补充核对最坏时延。")
        self.assertIn(self.key, self.call("pending"))
        before = self.record.read_bytes()
        self.receive()
        self.assertEqual(before, self.record.read_bytes())
        history = json.loads(self.call("show", self.key))
        self.assertEqual(history["note"], self.note)
        self.assertEqual(
            [e["action"] for e in history["events"]],
            ["read", "reply", "verify", "close", "reopen"],
        )
        for e in history["events"]:
            self.assertEqual(e["revision"], history["revision"])
            self.assertEqual(e["by"], "Codex/合成")
            self.assertTrue(e["at"].endswith("Z"))

    def test_reject_backups_receipts_paths_and_reused_ids(self):
        self.call(
            "receive",
            "-",
            raw=json.dumps(
                {"guide": "duckfoundry.design-guide.v1", "notes": [self.note]}
            ),
            success=False,
        )
        for variant in (
            {"id": "../escape"},
            {"itemId": "core-1-1"},
            {"itemId": "core-2-900"},
            {"events": []},
            {"at": "2026-12-32T00:00:00.000Z"},
            {"no": "00"},
            {"check": "x" * 501},
            {"kind": "已读"},
            {"idea": "   "},
        ):
            self.receive(success=False, **variant)
        self.assertEqual(list(self.inbox.iterdir()), [])
        self.receive()
        self.event("read", "已理解问题。")
        before = self.record.read_bytes()
        self.receive(idea="换一个问题", success=False)
        self.receive(itemId="core-2-2", success=False)
        self.assertEqual(before, self.record.read_bytes())
        tampered = json.loads(before)
        tampered["note"]["idea"] = "改变原文"
        self.record.write_text(json.dumps(tampered), encoding="utf-8")
        self.call("show", self.key, success=False)
        self.call(tool=CLI.with_name("build.py"), success=False)

    def test_receipt_cannot_be_moved_to_a_different_record(self):
        self.receive()
        self.event("read", "原意见的理解")
        other_id = "F-1111111111111111"
        self.receive(id=other_id, idea="另一项反馈")
        other = self.inbox / (other_id + ".json")
        copied = json.loads(other.read_text(encoding="utf-8"))
        copied["events"] = json.loads(self.record.read_text(encoding="utf-8"))["events"]
        other.write_text(json.dumps(copied), encoding="utf-8")
        self.call("pending", success=False)
        self.call(tool=CLI.with_name("build.py"), success=False)

    def test_followup_is_new_and_target_bound(self):
        self.receive()
        self.event("read", "理解原意见。")
        self.event("reply", "答复原意见。")
        self.event("close", "已核对。")
        first = self.record.read_bytes()
        child = "F-000000000000000a"
        question = {"id": child, "parentId": self.key, "idea": "能再确认一次吗？"}
        self.receive(success=False, **{**question, "parentId": child})
        self.receive(success=False, **{**question, "parentId": "F-1111111111111111"})
        self.receive(success=False, **question, itemId="core-2-2")
        self.receive(success=False, **question, itemId=None)
        self.receive(success=False, **question, itemId="core-6-3", no="06")
        self.receive(**question)
        self.assertEqual(self.record.read_bytes(), first)
        self.assertIn("保留原记录", self.receive(**question))
        pending = self.call("pending")
        self.assertIn("未读 1", pending)
        self.assertIn("追问 " + self.key, pending)
        follow = json.loads(self.call("show", child))
        self.assertEqual(follow["events"], [])
        self.assertEqual(follow["note"]["parentId"], self.key)
        self.assertNotIn("答复原意见", str(follow))
        self.assertNotIn(self.note["idea"], str(follow))
        self.call(tool=CLI.with_name("build.py"))
        self.record.rename(self.root / "removed.json")
        self.call("show", child, success=False)
        self.call("pending", success=False)
        self.call(tool=CLI.with_name("build.py"), success=False)

    def test_group_or_personal_followup_preserves_target(self):
        for num, target in enumerate((None, "personal-123")):
            key = "F-000000000000000" + str(2 * num)
            child = "F-000000000000000" + str(2 * num + 1)
            self.receive(id=key, itemId=target)
            self.receive(id=child, parentId=key, itemId="core-2-1", success=False)
            self.receive(id=child, parentId=key, itemId=target)
            self.assertEqual(
                json.loads(self.call("show", child))["note"]["itemId"], target
            )
        self.assertIn("未读 4", self.call("pending"))

    def test_explicit_path_only_for_queries(self):
        self.receive()
        self.assertIn(
            self.key, self.call("pending", "--root", str(self.root), cwd=ROOT)
        )
        self.assertEqual(
            json.loads(self.call("show", self.key, "--root", str(self.root), cwd=ROOT))[
                "note"
            ],
            self.note,
        )
        self.call(
            "read", self.key, "--by", "Codex", "-m", "跨工作树", cwd=ROOT, success=False
        )
        self.call(
            "receive",
            "-",
            "--root",
            str(self.root),
            raw=json.dumps(self.note),
            success=False,
        )
        self.assertEqual(json.loads(self.record.read_text())["events"], [])

    def test_safe_embedded_text_and_group_targets(self):
        self.receive(idea='</script><script>alert(1)</script> " &', itemId=None)
        self.event("read", "核对 <html> 标签。")
        self.receive(id="F-0000000000000002", itemId="personal-123")
        self.call(tool=CLI.with_name("build.py"))
        html = (self.root / "docs/design-guide.html").read_text(encoding="utf-8")
        self.assertNotIn("</script><script>alert(1)", html)
        self.assertIn("connect-src 'none'", html)
        blob = re.search(
            r'id="feedback-history">(.*?)</script>', html, re.DOTALL
        ).group(1)
        rows = json.loads(blob)["rows"]
        self.assertEqual([r["note"]["itemId"] for r in rows], ["personal-123", None])
        self.assertEqual(rows[1]["events"][0]["action"], "read")
        self.assertIn("<script>", rows[1]["note"]["idea"])
        self.assertNotIn("feedbackId", rows[1]["note"])
        self.assertEqual(rows[0]["events"], [])
