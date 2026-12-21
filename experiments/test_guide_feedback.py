"""Synthetic project inboxes only. No browser, network, device or shared records."""

import hashlib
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
            CLI.with_name("shared.py"),
            CLI.with_name("build.py"),
            CLI.with_name("briefs.json"),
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

    def skip_proposal(self):
        self.call("decide", self.key, "--decision", "不采纳", "--owner", "Codex/合成",
                  "--reviewer", "Codex/复核", "--by", "Codex/合成", "-m", "重复提案，已有等效检查。")

    def test_figure_reference_is_bound_and_preserved(self):
        ref = "验证中 2.1 · 假设晚一拍 · 2026-12-20 · 讨论稿 15"
        for invalid in (ref.replace("2.1", "2.2"), ref.replace("12-20", "02-30"),
                        ref + "\n", ref.replace("晚", "\t"), ref.replace("晚", "🦆"*32), [], None, "", ref.replace("验证中", "已解决")):
            self.receive(success=False, figure=invalid)
        self.receive(success=False, itemId=None, figure=ref)
        self.assertFalse(self.record.exists())
        self.receive(kind="随想", figure=ref)
        self.assertIn(ref, self.call("pending"))
        self.assertEqual(json.loads(self.call("show", self.key))["note"],
                         {**self.note, "kind": "随想", "figure": ref})
        self.receive(success=False, kind="随想", figure=ref.replace("15", "16"))
        self.receive(kind="现场观察", id="F-0123456789abcdef", figure=ref)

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
        self.event("close", "未经决策", success=False)
        self.skip_proposal()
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
            ["read", "reply", "verify", "decide", "close", "reopen"],
        )
        for e in history["events"]:
            self.assertEqual(e["revision"], history["revision"])
            self.assertEqual(e["by"], "Codex/合成")
            self.assertTrue(e["at"].endswith("Z"))

    def test_discussion_stays_visible_without_becoming_work(self):
        self.receive(kind="猜测")
        self.event("read", "理解这是假设。")
        self.event("reply", "现有证据不足，保留为候选解释。")
        self.event("reply", "补充另一种解释。")
        rows = self.call("pending", "--by", "Codex/另一会话")
        self.assertIn("供参考 1", rows)
        self.assertIn("待跟进 0", rows)
        self.assertIn(self.key, rows)
        self.assertNotIn("待决策", rows)
        self.event("claim", "不能自动接手", success=False)
        self.event("verify", "新证据值得对照。")
        self.event("reply", "补充计划条件。")
        rows = self.call("pending")
        self.assertIn("供参考 0", rows)
        self.assertIn("待跟进 1", rows)

    def test_receipt_clock_regression(self):
        self.receive()
        self.event("read", "理解")
        code = """
import sys
from unittest.mock import patch
sys.path.insert(0, "docs/reader/guide")
import feedback as f
from pathlib import Path
p = Path("docs/feedback") / (sys.argv[1] + ".json")
original = p.read_bytes()
earlier = "2000-01-01T00:00:00.000Z"
later = "2100-01-01T00:00:00.000Z"
def reply():
    return f.write("reply", key=sys.argv[1], by="Codex/合成", text="答复")
with patch.object(f.time, "sleep"), patch.object(f, "stamp", return_value=earlier):
    try:
        reply()
    except ValueError as error:
        assert "系统时间早于" in str(error)
    else:
        raise AssertionError("accepted a backdated receipt")
    assert p.read_bytes() == original and not p.with_suffix(".lock").exists()
with patch.object(f.time, "sleep"), patch.object(f, "stamp", side_effect=[earlier, later]):
    record, changed = reply()
    assert changed and len(record["events"]) == 2 and record["events"][-1]["at"] == later
"""
        subprocess.run([sys.executable, "-B", "-c", code, self.key], cwd=self.root, check=True)

    def test_decisions_and_independent_review(self):
        self.receive()
        self.event("read", "理解")
        self.event("reply", "答复")
        owner, reviewer = "Codex/合成", "Codex/复核"

        def action(kind, *fields, by=owner, ok=True):
            return self.call(kind, self.key, *fields, "--by", by, "-m", "本轮事实", success=ok)

        def assign(choice, other=reviewer, ok=True):
            action("decide", "--decision", choice, "--owner", owner, "--reviewer", other, ok=ok)

        def implement(state, ok=True, evidence="runs/implementation@v1"):
            action("implement", "--progress", state, "--evidence", evidence, ok=ok)

        def verify(outcome, ok=True, by=reviewer):
            action("result", "--scope", "仿真", "--outcome", outcome,
                   "--evidence", "runs/review@v1", by=by, ok=ok)

        assign("暂缓")
        action("claim", ok=False)
        assign("采纳", other=owner, ok=False)
        assign("部分采纳")
        self.assertIn("待接手", self.call("pending", "--by", owner))
        self.assertNotIn(self.key, self.call("pending", "--by", "Codex/无关"))
        self.assertIn(self.key, self.call("pending", "--by", reviewer))
        snapshot = self.record.read_bytes()
        action("claim", "--expect", "3", ok=False)
        action("claim", by=reviewer, ok=False)
        implement("实施中", ok=False)
        self.assertEqual(snapshot, self.record.read_bytes())
        action("claim", "--expect", "4")
        action("claim", ok=False)
        verify("通过", ok=False)
        implement("实施中", ok=False, evidence="  ")
        implement("实施中")
        verify("通过", by=owner, ok=False)
        verify("通过")
        action("close", ok=False)
        implement("已实施")
        self.assertIn("待复核", self.call("pending"))
        action("close", ok=False)
        for verdict in ("未通过", "部分通过", "证据不足"):
            verify(verdict)
            action("close", ok=False)
        verify("通过")
        self.assertIn("仿真验证 通过", self.call("pending"))
        assign("采纳")
        self.assertIn("待接手", self.call("pending"))
        action("close", ok=False)
        action("claim")
        implement("已实施")
        verify("通过")
        action("close")
        self.assertNotIn(self.key, self.call("pending"))
        action("reopen")
        self.assertIn("待决策", self.call("pending"))
        self.assertNotIn("已实施", self.call("pending"))
        self.assertEqual(json.loads(self.call("show", self.key))["note"], self.note)

    def test_legacy_close_survives_but_cannot_be_repeated(self):
        self.receive()
        self.event("read", "已看")
        self.event("reply", "已答")
        data = json.loads(self.record.read_text())
        data["events"].append({**data["events"][-1], "action": "close", "text": "旧版关闭"})
        self.record.write_text(json.dumps(data))
        self.assertNotIn(self.key, self.call("pending"))
        self.event("reopen", "重新核对")
        self.event("close", "需要新决定", success=False)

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
        self.skip_proposal()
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

    def test_brief_requires_exact_history(self):
        self.receive()
        self.event("read", "理解问题")
        self.event("reply", "原答复")
        row = json.loads(self.record.read_text())
        digest = hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        view = {"title": "简短标题", "answer": "答复摘要", "next": "本轮计划"}
        (self.root / CLI.with_name("briefs.json")).write_text(
            json.dumps({self.key: {"history": digest, **view}})
        )

        def embedded():
            self.call(tool=CLI.with_name("build.py"))
            html = (self.root / "docs/design-guide.html").read_text(encoding="utf-8")
            text = re.search(r'id="feedback-history">(.*?)</script>', html, re.DOTALL)
            return json.loads(text.group(1))

        self.assertEqual(embedded()["briefs"], {self.key: view})
        self.assertEqual(embedded()["rows"], [row])
        path = self.root / CLI.with_name("briefs.json")
        for study in ["2.4@0000000", "2.2@6997780", "2.4@.*", 1]:
            path.write_text(json.dumps({self.key: {"history": digest, **view, "study": study}}))
            self.call(tool=CLI.with_name("build.py"), success=False)
        path.write_text(json.dumps({self.key: {"history": digest, **view, "study": "2.4@6997780"}}))
        self.assertEqual(embedded()["briefs"][self.key]["study"][0], "core-2-4")
        topics = {"question": "简短标题", "events": {"2": "第一次核对"}}
        (self.root / CLI.with_name("briefs.json")).write_text(
            json.dumps({self.key: {"history": digest, "title": topics}})
        )
        self.assertEqual(embedded()["briefs"][self.key]["title"], topics)
        self.assertEqual(embedded()["rows"], [row])
        topics["events"]["3"] = "不存在的记录"
        (self.root / CLI.with_name("briefs.json")).write_text(
            json.dumps({self.key: {"history": digest, "title": topics}})
        )
        self.call(tool=CLI.with_name("build.py"), success=False)
        # A title alone must leave the actual reply visible. New receipts
        # must invalidate even this short form of the index entry.
        (self.root / CLI.with_name("briefs.json")).write_text(
            json.dumps({self.key: {"history": digest, "title": "仅列问题"}})
        )
        self.assertEqual(embedded()["briefs"], {self.key: {"title": "仅列问题"}})
        self.assertEqual(embedded()["rows"][0]["events"][-1]["text"], "原答复")
        self.event("verify", "新计划")
        self.assertEqual(embedded()["briefs"], {})
        self.assertEqual(embedded()["rows"][0]["events"][-1]["text"], "新计划")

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
