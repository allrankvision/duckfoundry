import random
import unittest

from m2_echo_ceiling import Ceiling, age_us, synthetic


class EchoTest(unittest.TestCase):
    def test_all_anchors(self):
        q = Ceiling()
        rng = random.Random(147)
        prior = []
        for i in range(1000):
            m = 10000 * i + 1
            decoded = 2000000000 + 1000 * m
            if i % 2 == 0:
                sent = decoded - rng.randrange(1000000, 19000000)
            prior.append((m, sent))
            # All causal lower bounds, including repeated commands.
            answer = max(
                t + 950 * (m - n - 1) - 4000 for n, t in prior if m - n <= 500000
            )
            self.assertEqual(q.observe(m, i // 2 + 1, sent, decoded), answer)
            self.assertLessEqual(answer, decoded)

    def test_missing_and_boundary(self):
        self.assertIsNone(age_us(100, None))
        now = 100000000
        lower = now + 4000 - 950 * 75000
        self.assertEqual(age_us(now, lower), 75000)
        self.assertEqual(age_us(now, lower + 950), 74999)
        self.assertEqual(age_us(now, lower + 1), 75000)
        with self.assertRaises(ValueError):
            age_us(now, now + 4001)

    def test_regressions(self):
        for sample in [
            (1, 5, 22, 40),
            (2, 3, 22, 40),
            (2, 4, 22, 40),
            (2, 5, 20, 40),
            (2, 5, 41, 40),
            (2, 5, 21, 30),
        ]:
            model = Ceiling()
            model.observe(1, 4, 20, 30)
            with self.assertRaises(ValueError):
                model.observe(*sample)

    def test_conservative_result(self):
        data = synthetic()
        self.assertFalse(any(v["old_called_fresh"] for v in data.values()))
        self.assertEqual(data["constant"]["old"], 200)
        self.assertEqual(data["return_pause"]["old"], 0)
        self.assertGreater(data["return_pause"]["not_proven"], 0)
        self.assertGreater(data["ramp"]["not_proven"], data["ramp"]["old"])


if __name__ == "__main__":
    unittest.main()
