"""Offline, per-comment guide inbox. Only an explicit action creates a receipt."""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

import shared

ROOT = Path(__file__).resolve().parents[3]
FORMAT = "duckfoundry.feedback.v1"
WORK = {
    "decide": ("decision", "owner", "reviewer"),
    "claim": (),
    "implement": ("progress", "evidence"),
    "result": ("scope", "outcome", "evidence"),
}
OPTIONS = {
    "decision": ("采纳", "部分采纳", "暂缓", "不采纳"),
    "progress": ("实施中", "已实施"),
    "outcome": ("通过", "未通过", "部分通过", "证据不足"),
    "scope": ("离线", "回放", "仿真", "实测", "文档"),
}
LABELS = {
    "": "已收录 · 待 Codex 阅读",
    "read": "Codex 已读 · 待答复",
    "reply": "Codex 已答复",
    "verify": "待验证",
    "decide": "已记录采纳决定",
    "claim": "已接手",
    "implement": "已记录实施进度",
    "result": "已记录验证结果",
    "close": "已关闭",
    "reopen": "重新跟进",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def strict_object(items):
    result = dict(items)
    require(len(items) == len(result), "JSON 字段重复")
    return result


def parse(text):
    return json.loads(text, object_pairs_hook=strict_object)


def string(value, limit, optional=False):
    return (
        isinstance(value, str)
        and len(value) <= limit
        and (optional or value.strip())
        and not re.search(r"[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]", value)
    )


def stamp():
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def receipt_stamp(record):
    # Wait briefly under the existing per-note lock. Never synthesize a time.
    events = record["events"]
    previous = events[-1]["at"] if events else record["receivedAt"]
    now = stamp()
    for _ in range(5):
        if now >= previous:
            return now
        time.sleep(0.05)
        now = stamp()
    require(now >= previous, "系统时间早于上一条记录，未写入回执，请核对时钟后重试")
    return now


def timestamp(s):
    require(
        isinstance(s, str)
        and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", s),
        "时间须为 UTC 毫秒 ISO 格式",
    )
    datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ")


def check_id(value):
    require(
        isinstance(value, str) and re.fullmatch(r"F-[0-9a-f]{16}", value),
        "反馈编号无效",
    )
    return value


def catalog(root):
    text = (root / "docs/design-guide.md").read_text(encoding="utf-8")
    groups = set(re.findall(r"^## (\d+) · ", text, re.MULTILINE))
    items = {
        "core-" + i.replace(".", "-"): i.split(".")[0].zfill(2)
        for i in re.findall(r"^### (\d+\.\d+) · ", text, re.MULTILINE)
    }
    return groups, items


def validate_note(n, targets):
    require(
        isinstance(n, dict)
        and set(n) - {"parentId", "figure"}
        == {"format", "id", "no", "itemId", "author", "kind", "at", "idea", "check"}
        and n["format"] == FORMAT,
        "仅接受单条反馈交接文件，不读取个人备份或外部回执",
    )
    check_id(n["id"])
    if "parentId" in n:
        require(check_id(n["parentId"]) != n["id"], "追问必须有独立编号")
    timestamp(n["at"])
    groups, items = targets
    target = n["itemId"]
    require(string(n["no"], 10) and n["no"] in groups, "未知大类")
    if target is not None:
        require(
            string(target, 80)
            and re.fullmatch(r"[a-zA-Z0-9_-]+", target)
            and (not target.startswith("core-") or items.get(target) == n["no"]),
            "条目与大类不匹配",
        )
    if "figure" in n:
        # Old editions and renamed panels must stay readable. Never follow a submitted URL.
        match = string(n["figure"], 120) and re.fullmatch(
            r"(未解决|验证中) ([0-9]+\.[0-9]+) · ([^\x00-\x1f\x7f·]{1,48}) · ([0-9]{4}-[0-9]{2}-[0-9]{2}) · 讨论稿 [0-9]{1,8}",
            n["figure"],
        )
        require(
            match and target == "core-" + match[2].replace(".", "-")
            and len(match[3].encode("utf-16-le")) <= 96,
            "图解与条目不匹配",
        )
        datetime.strptime(match[4], "%Y-%m-%d")
    require(
        n["kind"] in ("猜测", "反例", "建议", "疑问", "随想", "现场观察")
        and string(n["author"], 36, True)
        and string(n["idea"], 1200)
        and string(n["check"], 500, True),
        "反馈内容无效",
    )


def fingerprint(n):
    # Detect changes to the original feedback. Git history supplies the audit trail.
    return hashlib.sha256(
        json.dumps(n, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def stage(record):
    return record["events"][-1]["action"] if record["events"] else ""


def actor(name):
    return string(name, 48) and re.fullmatch(r"Codex(?:/[\w.-]+)?", name)


def tracking(events, *, append=False):
    """Validate the whole sequence. Reopen/new decision starts a fresh round."""
    prior = ""
    decision = claimed = implementation = result = None
    for i, e in enumerate(events):
        action = e["action"]
        if prior in ("", "read", "close"):
            required = {"": "read", "read": "reply", "close": "reopen"}[prior]
            require(action == required, "回执顺序错误，需要 " + required)
        else:
            require(action not in ("read", "reopen"), "不可重复阅读或重新跟进")
        if action == "reopen":
            decision = claimed = implementation = result = None
        elif action == "decide":
            require(
                actor(e["owner"]) and actor(e["reviewer"])
                and "Codex" not in (e["owner"], e["reviewer"])
                and e["owner"] != e["reviewer"],
                "责任与复核会话须分别署名 Codex/会话名，且不能相同",
            )
            decision = e
            claimed = implementation = result = None
        elif action in ("claim", "implement", "result"):
            require(decision and decision["decision"] in ("采纳", "部分采纳"),
                    "先明确采纳范围、责任与复核会话")
            role = "reviewer" if action == "result" else "owner"
            require(e["by"] == decision[role], "须由指定会话本人登记：" + decision[role])
            if action == "claim":
                require(not claimed, "本轮已接手")
                claimed = e
            else:
                require(claimed and string(e["evidence"], 1000), "须先接手并提供证据位置")
                if action == "implement":
                    implementation, result = e, None
                else:
                    require(implementation, "缺少对应实施记录")
                    result = e
        elif action == "close" and (decision or (append and i == len(events) - 1)):
            # Read historical reply→close records, but don't create more.
            require(decision and (decision["decision"] == "不采纳" or
                    (implementation and implementation["progress"] == "已实施"
                     and result and result["outcome"] == "通过")),
                    "须明确不采纳原因，或在已实施且本轮复核通过后结案")
        prior = action
    return decision, claimed, implementation, result


def validate(record, targets, expected, *, append=False):
    require(
        isinstance(record, dict)
        and set(record) == {"note", "receivedAt", "events", "revision"},
        "台账字段不匹配",
    )
    note = record["note"]
    validate_note(note, targets)
    require(
        note["id"] == expected and record["revision"] == fingerprint(note),
        "反馈编号或正文已变更，不能复用旧回执",
    )
    previous = record["receivedAt"]
    timestamp(previous)
    events = record["events"]
    require(isinstance(events, list), "回执格式错误")
    for e in events:
        require(
            isinstance(e, dict)
            and string(e.get("action"), 16) and e["action"] in LABELS
            and set(e) == {"action", "by", "at", "text", "revision", *WORK.get(e["action"], ())}
            and e["revision"] == record["revision"],
            "回执字段或正文版本不匹配",
        )
        timestamp(e["at"])
        require(e["at"] >= previous, "回执时间早于上一条记录")
        require(actor(e["by"]), "回执需要 Codex 署名")
        require(string(e["text"], 3000), "回执内容无效")
        for key in WORK.get(e["action"], ()):
            if key in OPTIONS:
                require(e[key] in OPTIONS[key], "无效的跟进状态 " + key)
        previous = e["at"]
    tracking(events, append=append)


def inbox(root):
    path = root / "docs/feedback"
    require(
        path.is_dir() and path.resolve() == path,
        "缺少 docs/feedback 目录或目录指向外部",
    )
    return path


def load(path, targets):
    require(path.is_file() and not path.is_symlink(), "反馈文件不存在或是链接")
    record = parse(path.read_text(encoding="utf-8"))
    validate(record, targets, path.stem)
    return record


def check_thread(note, lookup):
    seen = {note["id"]}
    while "parentId" in note:
        parent_id = note["parentId"]
        require(parent_id not in seen, "追问编号形成循环")
        seen.add(parent_id)
        parent = lookup(parent_id)
        require(parent is not None, "原反馈未收录，请先同步对应工作树")
        original = parent["note"]
        require(
            (note["no"], note["itemId"]) == (original["no"], original["itemId"]),
            "追问必须与原反馈属于同一个条目或大类",
        )
        note = original


def records(root):
    targets = catalog(root)
    queue = {
        path.stem: load(path, targets) for path in sorted(inbox(root).glob("*.json"))
    }
    for row in queue.values():
        check_thread(row["note"], queue.get)
    return list(queue.values())


def reference_only(r):
    # A further reply must not hide an existing plan, assignment or reopened issue.
    return stage(r) == "reply" and all(e["action"] in ("read", "reply") for e in r["events"])


def summary(r):
    d, claim, impl, outcome = tracking(r["events"])
    if reference_only(r):
        return LABELS["reply"] + " · 供参考"
    if not d:
        return LABELS[stage(r)] + (" · 待决策" if stage(r) in ("verify", "reopen") else "")
    parts = [d["decision"], "负责 " + d["owner"], "复核 " + d["reviewer"]]
    if d["decision"] in ("采纳", "部分采纳"):
        parts.append(impl["progress"] if impl else "已接手" if claim else "待接手")
        if outcome:
            parts.append(outcome["scope"] + "验证 " + outcome["outcome"])
        elif impl:
            parts.append("待复核")
    if stage(r) == "close":
        parts.append("已关闭")
    return " · ".join(parts)


def pending(root, by=None):
    queue = records(root)
    if by:
        require(actor(by), "无效的会话署名")
        def relevant(row):
            d = tracking(row["events"])[0]
            return not d or by in (d["owner"], d["reviewer"])
        queue = [r for r in queue if relevant(r)]
        print("仅列出未分派和本会话相关反馈", by)
    print("反馈待办（只读，反馈内容仅供讨论）", root)
    for label, states in (
        ("未读", ("",)),
        ("未答复", ("read",)),
        ("待跟进", ("reply", "verify", "reopen", *WORK)),
        ("供参考", ("reference",)),
    ):
        rows = [r for r in queue if ("reference" if reference_only(r) else stage(r)) in states]
        print(label, len(rows))
        for r in sorted(rows, key=lambda r: r["receivedAt"]):
            n = r["note"]
            target = n["itemId"] or ""
            ref = (
                target[5:].replace("-", ".")
                if target.startswith("core-")
                else "大类 " + n["no"]
            )
            print(
                " ",
                n["id"],
                ref,
                summary(r),
                "追问 " + n["parentId"] if "parentId" in n else "",
                n.get("figure", ""), json.dumps(n["idea"][:72], ensure_ascii=False),
            )


def write(action, *, raw=None, key=None, by=None, text=None, fields=None, expect=None):
    """Return the validated record and whether this call changed the ledger."""
    root = ROOT
    require(
        shared.writable(ROOT),
        "仅可从本工作树或共用台账的已登记工作树写入",
    )
    targets = catalog(root)
    if action == "receive":
        require(len(raw) <= 32768, "请只提交单条反馈")
        n = parse(raw)
        validate_note(n, targets)
        key = n["id"]
        check_thread(n, lambda i: load(inbox(root) / (i + ".json"), targets))
    else:
        check_id(key)
    path = inbox(root) / (key + ".json")
    # Serialize updates to the same comment. A process cannot overwrite another reply.
    lock = path.with_suffix(".lock")
    lock.mkdir()
    try:
        require(not path.is_symlink(), "不能写入链接")
        if action == "receive":
            if path.exists():
                record = load(path, targets)
                require(record["note"] == n, "同编号内容不同，请用新编号重新交接")
                return record, False
            record = {
                "note": n,
                "receivedAt": stamp(),
                "revision": fingerprint(n),
                "events": [],
            }
        else:
            record = load(path, targets)
            check_thread(
                record["note"], lambda i: load(inbox(root) / (i + ".json"), targets)
            )
            require(expect is None or len(record["events"]) == expect,
                    "台账已更新，请重新查看原文和历史")
            record["events"].append(
                {
                    **(fields or {}),
                    "action": action,
                    "by": by,
                    "at": receipt_stamp(record),
                    "text": text,
                    "revision": record["revision"],
                }
            )
        validate(record, targets, key, append=True)
        with NamedTemporaryFile(
            "w", dir=path.parent, delete=False, encoding="utf-8"
        ) as f:
            json.dump(record, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(f.name, path)
        return record, True
    finally:
        lock.rmdir()


def main():
    if sys.argv[1:] != ["bind"]:
        shared.route(ROOT, sys.argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("bind", help="将当前指导树登记到本仓库的共享 Git 配置")
    sub.add_parser("guide", help="输出共用设计指导 Markdown")
    for action in ("pending", "show"):
        p = sub.add_parser(action)
        p.add_argument("--root", type=Path, default=ROOT, help="只读查询指定工作树")
        if action == "show":
            p.add_argument("id")
        else:
            p.add_argument("--by", help="仅列未分派及本会话相关的意见")
    sub.add_parser("receive").add_argument(
        "file", help="单条交接 JSON 文件，或 - 从标准输入读取"
    )
    for name in list(LABELS)[1:]:
        p = sub.add_parser(name, help=LABELS[name])
        p.add_argument("id")
        p.add_argument("--expect", type=int, help="写入前预期的回执条数，防止并发覆盖决定")
        for field in WORK.get(name, ()):
            p.add_argument("--" + field, required=True, choices=OPTIONS.get(field))
        p.add_argument("--by", required=True, help="本人显式署名 Codex 或 Codex/会话名")
        p.add_argument(
            "-m", "--text", required=True, help="理解摘要、答复、验证计划或结论"
        )
    args = parser.parse_args()
    if args.action == "bind":
        records(ROOT)
        shared.bind(ROOT)
    elif args.action == "guide":
        print((ROOT / "docs/design-guide.md").read_text(encoding="utf-8"), end="")
    elif args.action == "pending":
        pending(args.root.resolve(), args.by)
    elif args.action == "show":
        root = args.root.resolve()
        record = load(inbox(root) / (check_id(args.id) + ".json"), catalog(root))
        check_thread(
            record["note"], lambda i: load(inbox(root) / (i + ".json"), catalog(root))
        )
        print(json.dumps(record, indent=2, ensure_ascii=False))
    else:
        if args.action == "receive":
            if args.file == "-":
                raw = sys.stdin.read(32769)
            else:
                with Path(args.file).open(encoding="utf-8") as f:
                    raw = f.read(32769)
            record, changed = write("receive", raw=raw)
        else:
            record, changed = write(
                args.action, key=args.id, by=args.by, text=args.text, expect=args.expect,
                fields={k: getattr(args, k) for k in WORK.get(args.action, ())},
            )
        key = record["note"]["id"]
        if changed:
            print(
                key,
                summary(record),
                "· 更新页面请运行 python3 docs/reader/guide/build.py",
            )
        else:
            print(key, "已收录，保留原记录", LABELS[stage(record)])


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RecursionError) as error:
        raise SystemExit(str(error)) from error
