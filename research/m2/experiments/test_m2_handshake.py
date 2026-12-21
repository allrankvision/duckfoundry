import unittest

from m2_handshake import compare, pair

SYN = """wire,to_cpp,1,1,2,2,4,0,0,0,9
hello,to_cpp,4,22,0,256,8,126
"""
ACK = """wire,to_go,3,3,4,4,5,0,0,0,13
hello,to_go,5,11,22,256,4,1022
wire,to_cpp,5,5,6,6,5,0,0,0,13
hello,to_cpp,5,22,11,256,8,126
"""
DATA = """wire,to_go,7,7,8,8,1,0,0,4,12
wire,to_cpp,9,9,10,10,2,0,1,8,0
"""
TRACE = SYN + ACK + DATA
ROUTER = "linkids,11,22\n"


class Handshake(unittest.TestCase):
    def test_delivery_and_direction(self):
        self.assertEqual(compare(TRACE, ROUTER, 1000000), (11, 22))
        self.assertEqual(pair(SYN + TRACE, 1000000), (11, 22))
        self.assertEqual(pair(TRACE.replace("126", "1022"), 2000000), (11, 22))
        for other in ("", "linkids,22,11", ROUTER + ROUTER, "linkids,11,23"):
            with self.subTest(other=other), self.assertRaises(ValueError):
                compare(TRACE, other, 1000000)

    def test_reject_restarts_even_with_same_ids(self):
        for tail in (SYN, ACK, TRACE, "wire,to_go,11,11,12,12,6,0,0,0,4"):
            with self.subTest(tail=tail), self.assertRaises(ValueError):
                pair(TRACE + tail, 1000000)

    def test_missing_or_inconsistent(self):
        for i in range(len(TRACE.splitlines())):
            lines = TRACE.splitlines()
            del lines[i]
            with self.subTest(i=i), self.assertRaises(ValueError):
                pair("\n".join(lines), 1000000)
        for old, new in [
            ("11,22,256", "11,23,256"),
            ("22,11,256", "23,11,256"),
            ("22,11,256", "22,12,256"),
            ("hello,to_go", "hello,to_cpp"),
            ("256,4", "256,8"),
            ("256,4", "255,4"),
            ("22,0,256", "4294967296,0,256"),
            ("4,1022", "4,0"),
            ("0,13", "0,11"),
        ]:
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                pair(TRACE.replace(old, new), 1000000)
        with self.assertRaises(ValueError):
            pair(TRACE, 2000000)
