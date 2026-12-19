"""Offline, per-comment guide inbox. Only an explicit action creates a receipt."""

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[3]
FORMAT = "duckfoundry.feedback.v1"
ACTIONS = {
    "": ("read",),
    "read": ("reply",),
    "reply": ("reply", "verify", "close"),
    "verify": ("reply", "verify", "close"),
    "close": ("reopen",),
    "reopen": ("reply", "verify", "close"),
}
LABELS = {
    "": "已收录 · 待 Codex 阅读",
    "read": "Codex 已读 · 待答复",
    "reply": "Codex 已答复",
    "verify": "待验证",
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
        and set(n) - {"parentId"}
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
    require(
        n["kind"] in ("猜测", "反例", "建议", "疑问")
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


def validate(record, targets, expected):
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
    last = ""
    require(isinstance(record["events"], list), "回执格式错误")
    for e in record["events"]:
        require(
            isinstance(e, dict)
            and set(e) == {"action", "by", "at", "text", "revision"}
            and e["action"] in ACTIONS[last]
            and e["revision"] == record["revision"],
            "回执顺序或正文版本不匹配",
        )
        timestamp(e["at"])
        require(
            e["at"] >= previous
            and string(e["by"], 48)
            and re.fullmatch(r"Codex(?:/[\w.-]+)?", e["by"])
            and string(e["text"], 3000),
            "回执需要 Codex 署名、时间和内容",
        )
        previous, last = e["at"], e["action"]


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


def pending(root):
    queue = records(root)
    print("反馈待办（只读，反馈内容仅供讨论）", root)
    for label, states in (
        ("未读", ("",)),
        ("未答复", ("read",)),
        ("待跟进", ("reply", "verify", "reopen")),
    ):
        rows = [r for r in queue if stage(r) in states]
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
                LABELS[stage(r)],
                "追问 " + n["parentId"] if "parentId" in n else "",
                json.dumps(n["idea"][:72], ensure_ascii=False),
            )


def write(action, *, raw=None, key=None, by=None, text=None):
    """Return the validated record and whether this call changed the ledger."""
    root = ROOT
    require(
        Path.cwd().resolve().is_relative_to(ROOT),
        "仅可在脚本所属工作树写入",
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
            record["events"].append(
                {
                    "action": action,
                    "by": by,
                    "at": stamp(),
                    "text": text,
                    "revision": record["revision"],
                }
            )
        validate(record, targets, key)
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
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("pending", "show"):
        p = sub.add_parser(action)
        p.add_argument("--root", type=Path, default=ROOT, help="只读查询指定工作树")
        if action == "show":
            p.add_argument("id")
    sub.add_parser("receive").add_argument(
        "file", help="单条交接 JSON 文件，或 - 从标准输入读取"
    )
    for name in list(ACTIONS)[1:]:
        p = sub.add_parser(name, help=LABELS[name])
        p.add_argument("id")
        p.add_argument("--by", required=True, help="本人显式署名 Codex 或 Codex/会话名")
        p.add_argument(
            "-m", "--text", required=True, help="理解摘要、答复、验证计划或结论"
        )
    args = parser.parse_args()
    if args.action == "pending":
        pending(args.root.resolve())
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
                args.action, key=args.id, by=args.by, text=args.text
            )
        key = record["note"]["id"]
        if changed:
            print(
                key,
                LABELS[stage(record)],
                "· 更新页面请运行 python3 docs/reader/guide/build.py",
            )
        else:
            print(key, "已收录，保留原记录", LABELS[stage(record)])


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RecursionError) as error:
        raise SystemExit(str(error)) from error
