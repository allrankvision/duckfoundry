import json
import unittest
import zlib

import m2_pick_order as order


class PickOrder(unittest.TestCase):
    def test_route_boundaries(self):
        frame = b"\x93\x02\xacduck_command".ljust(98, b"x")
        checksum = zlib.crc32(frame)
        files = {"socket.json": json.dumps([[1, 2, 98, frame.hex()]])}
        read = f"route,read,0,4,98,{checksum}\n"
        write = f"route,write,8,15,98,{checksum}\n"
        files["router.log"] = (read + write).encode()
        self.assertEqual(order.route(files, [7]), {7: [4, 7]})
        for bad in (
            read,
            read + write + write,
            read + write.replace(",8,", ",3,"),
            read + write.replace(str(checksum), "0"),
            read.replace(",98,", ",49,") + write,
        ):
            files["router.log"] = bad.encode()
            with self.assertRaises(ValueError):
                order.route(files, [7])

    def test_dispatch(self):
        rows = [(i * 10 + 5, i * 10 + 6, i * 10 + 7, i * 10 + 8, []) for i in range(64)]
        events = [(3000 + i, i * 10, 0, 0, 0, i * 10, 0) for i in range(64)]
        events[1] = (3001, 10, 98, 0, 1, 14, 1)
        rows[1][-1].append((13, 5, 3000, 7))
        self.assertEqual(order.updates("early", events, rows)[0]["command"], 5)
        with self.assertRaises(ValueError):
            order.updates("original", events, rows)
        for e in (
            (3001, 10, 98, 1, 1, 14, 1),
            (3001, 10, 97, 0, 1, 14, 1),
            (3001, 10, 98, 0, 1, 12, 1),
            (3001, 10, 98, 0, 1, 16, 1),
        ):
            events[1] = e
            with self.assertRaises(ValueError):
                order.updates("early", events, rows)

    def test_defer(self):
        packet = (13, 5, 3000, 7)
        rows = [(15, 16, 17, 18, [packet]), (24, 25, 26, 27, [(20, 6, 3001, 17)])]
        new = order.defer(rows, 0)
        self.assertEqual(new[1][-1], [(19, 5, 3000, 7), (20, 6, 3001, 17)])
        self.assertEqual(new[0][-1], [])
        self.assertEqual(rows[0][-1], [packet])
        rows[1][-1][0] = (19, 6, 3001, 17)
        with self.assertRaises(ValueError):
            order.defer(rows, 0)
