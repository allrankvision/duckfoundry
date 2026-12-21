"""Read the actual C++ two-ended writer through the staged M2P1 page code."""

import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

if __package__:
    from . import m2_page_reader as page
    from . import m2_pool_reader as pool
    from . import m2_pool_trace as stage
    from .test_m2_pool_reader import fixture
else:
    import m2_page_reader as page
    import m2_pool_reader as pool
    import m2_pool_trace as stage
    from test_m2_pool_reader import fixture

HERE = Path(__file__).resolve().parent


class Frozen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        path = Path(tmp.name)
        header = path / "pages.h"
        shutil.copyfile(HERE / "m2_page_trace.h", header)
        stage.patch_pages(header)
        cls.driver = path / "check"
        subprocess.run(
            [
                os.environ.get("CXX", "c++"),
                "-std=c++17",
                "-Wall",
                "-Wextra",
                "-Werror",
                f"-I{tmp.name}",
                str(HERE / "test_m2_pool_trace.cpp"),
                "-o",
                str(cls.driver),
            ],
            check=True,
        )

    def check(self, spec, keep):
        expected, rt, marker = fixture(spec, keep)
        t = 1000
        rows = []
        for seq, ch, why in spec:
            for i, reason in enumerate(why, 1):
                rows.append(f"{seq} {ch} {i} {reason} {int(i == len(why))} {t}\n")
                t += 100
        raw = subprocess.check_output([self.driver], input="".join(rows).encode())
        self.assertEqual(len(raw), 88 * page.SIZE)
        chunks = iter(raw[k : k + page.SIZE] for k in range(0, len(raw), page.SIZE))
        tag = uuid.UUID(bytes=struct.pack("<4I", *marker[1:5]))
        read = page.Pages(tag, lambda *_: next(chunks))
        for _ in range(2):
            words = read(pool.OFFSET, pool.WORDS)
            self.assertEqual(words, expected)
            self.assertFalse(pool.decode(words, rt, marker)["eligible_for_acceptance"])

    def test_evict(self):
        spec = []
        for seq in range(3000, 3048):
            spec.extend([(seq, 0, [0]), (seq, 2, [3, 0])])
        spec.extend([(3048, 0, [3, 3, 0]), (3048, 2, [3]), (3049, 0, [3, 0])])
        self.check(spec, (2, 45))

    def test_primary_rollback(self):
        spec = [(seq, 0, [3, 3, 0]) for seq in range(3000, 3031)]
        spec.extend([(3030, 2, [3, 3, 0]), (3031, 0, [3, 3, 3, 0]), (3032, 0, [3])])
        self.check(spec, (31, 0))

    def test_invalid_group(self):
        full = "".join(f"{i} 0 1 3 1 1000\n" for i in range(3000, 3096))
        for text in (
            "3000 0 1 3 0 1000\n",
            "3000 2 1 1 0 1000\n3000 2 2 0 1 1100\n",
            "3000 0 1 5 0 1000\n3000 0 2 0 1 1100\n",
            full + "3096 0 1 3 0 1000\n3097 0 2 0 1 1100\n",
            "".join(f"3000 7 {i} 3 {int(i == 4)} 1000\n" for i in range(1, 5)),
        ):
            result = subprocess.run(
                [self.driver], input=text.encode(), capture_output=True, check=False
            )
            self.assertEqual((result.returncode, result.stdout), (2, b""))
