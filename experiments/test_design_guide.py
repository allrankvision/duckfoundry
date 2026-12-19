"""Offline checks for the project handbook and its navigation."""
from html.parser import HTMLParser
from pathlib import Path
import subprocess
import sys
import unittest
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


class LocalLinks(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.paths = set()

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        link = urlsplit(dict(attrs).get("href", ""))
        if not link.scheme and not link.netloc and link.path:
            self.paths.add((self.page.parent / unquote(link.path)).resolve())


class TestGuide(unittest.TestCase):
    def test_generated_guide(self):
        subprocess.run(
            [sys.executable, "-B", "docs/reader/guide/build.py", "--check"],
            cwd=ROOT,
            check=True,
        )

    def test_entry_points(self):
        for name in ("AGENTS.md", "README.md"):
            self.assertIn("(docs/design-guide.md)", (ROOT / name).read_text(encoding="utf-8"))
        guide = ROOT / "docs/design-guide.html"
        for name in ("target-architecture", "project-progress", "design-guide", "m2/design-guide"):
            page = ROOT / "docs" / (name + ".html")
            links = LocalLinks(page)
            links.feed(page.read_text(encoding="utf-8"))
            if page != guide:
                self.assertIn(guide, links.paths)
            for target in links.paths:
                with self.subTest(page=name, link=target):
                    self.assertTrue(target.is_relative_to(ROOT) and target.is_file(), str(target))
