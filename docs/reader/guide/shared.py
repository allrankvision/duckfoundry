"""One explicitly selected guide per local Git repository, across linked worktrees."""

from pathlib import Path
import os
import subprocess

SETTING = "duckfoundry.guideRoot"
ALIAS = "alias.duck-guide"
COMMAND = """!f() { root=$(git config --local --get duckfoundry.guideRoot) && test -n "$root" && python3 -B "$root/docs/reader/guide/feedback.py" "$@"; }; f"""


def git(root, *args, optional=False):
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if optional and result.returncode == 1:
        return ""
    if result.returncode:
        raise ValueError("无法核对项目 Git 工作树或共享配置")
    return result.stdout.rstrip("\n")


def worktrees(root):
    rows = git(root, "worktree", "list", "--porcelain", "-z").split("\0")
    return [Path(row[9:]).resolve() for row in rows if row.startswith("worktree ")]


def shared_root(root):
    # Exported snapshots and synthetic test inboxes stay isolated.
    if not (root / ".git").exists():
        return root
    value = git(root, "config", "--local", "--get", SETTING, optional=True)
    if not value:
        return root
    target = Path(value)
    if (not target.is_absolute() or target != target.resolve()
            or target not in worktrees(root)
            or not all((target / f).is_file() for f in
                       ("docs/design-guide.md", "docs/reader/guide/feedback.py",
                        "docs/feedback/README.md"))):
        raise ValueError("共享指导工作树不可用，不能改用分支副本或报告待办为空")
    return target


def bind(root):
    if root not in worktrees(root) or Path.cwd().resolve() != root:
        raise ValueError("请从选定的指导工作树根目录登记")
    if shared_root(root) != root:
        raise ValueError("项目已经绑定另一工作树，不能覆盖")
    command = git(root, "config", "--local", "--get", ALIAS, optional=True)
    if command and command != COMMAND:
        raise ValueError("已存在不同的 git duck-guide 命令")
    git(root, "config", "--local", SETTING, str(root))
    git(root, "config", "--local", ALIAS, COMMAND)
    print("共享指导与台账", shared_root(root))


def route(root, argv):
    """Forward the CLI only. A branch build always verifies its own snapshot."""
    target = shared_root(root)
    if target != root and "--root" not in argv:
        import sys
        os.execv(sys.executable, [sys.executable, "-B",
                 str(target / "docs/reader/guide/feedback.py"), *argv])


def writable(root):
    cwd = Path.cwd().resolve()
    if cwd.is_relative_to(root):
        return True
    if not (root / ".git").exists() or not git(root, "config", "--local", "--get", SETTING, optional=True):
        return False
    source = Path(git(cwd, "rev-parse", "--show-toplevel")).resolve()
    return source in worktrees(root) and shared_root(source) == root
