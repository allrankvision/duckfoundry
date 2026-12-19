"""Replay the v3 diagnostic path without device access."""
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from m2_live_health import review
from m2_status_survey import HOST, decode, stage_transport
from test_m2_live_health import evidence


def augment(pair, counters):
    payload = bytes.fromhex(pair["packet"])[:182] + struct.pack("<H4I", 3, *counters)
    return dict(pair, packet=payload.hex())


class Transport(unittest.TestCase):
    def test_delivery(self):
        sample = evidence()
        sample["first"] = augment(sample["first"], (1,2,3,95))
        sample["last"] = augment(sample["last"], (2,2,4,156))
        self.assertEqual(review(sample)["blockers"], ["state_rejected", "state_skipped"])
        raw = bytes.fromhex(sample["last"]["packet"])
        self.assertEqual(decode(raw)["delivery"]["last_rejected"],156)
        for bad in (raw[:184],raw[:-1],raw[:182]+bytes([2,0])+raw[184:]):
            with self.assertRaises(ValueError):
                decode(bad)
        env = {}
        exec(HOST,env)
        env["receive_pair"](raw)
        self.assertEqual(env["status_pair"](),sample["last"])
        env["receive_pair"](raw[:-1])
        self.assertEqual(env["status_pair"](),sample["last"])

    def test_mixed_versions(self):
        sample = evidence()
        sample["last"] = augment(sample["last"], (0,0,0,0))
        self.assertIn("survey_version_changed",review(sample)["blockers"])

    def test_charged_voltage(self):
        p = Path(__file__).parent/"fixtures/m2-encoder/charged-voltage.json"
        series = json.loads(p.read_text())
        self.assertEqual(series["seq_offset"], list(range(0,1300,100)))
        self.assertEqual(len(series["decivolts"]),13)
        for row in series["decivolts"]:
            self.assertEqual(len(row),15)
            self.assertTrue(all(80 <= v <= 81 for v in row))
            for motor in (23,33):
                self.assertEqual(row[series["motor_ids"].index(motor)],80)

    def test_report_thread(self):
        # Apply the actual overlay to a fake bridge. The first sequence wraps.
        template = """
#include <cassert>
#include <cstdint>
#include <cstddef>
#include <vector>
#include <cstring>
struct StatusSurvey {uint32_t seq; uint16_t version;};
struct Fake {bool tryNotify(const char*, int n) {return n!=3;}} Bridge;
int notifyDrops = 0;
void atomic_inc(int *p) { ++*p; }
static void reportTask(void*, void*, void*) {
  unsigned sent = 0;
  uint32_t seqs[] = {0xffffffffu, 0, 2, 3, 4};
  for (int bytes=0; bytes<5; ++bytes) {
    const StatusSurvey paired = {seqs[bytes], 2};
    auto bridgeSessionReady = [bytes](){return bytes!=1;};
    if (!bridgeSessionReady()) continue;
    if (!Bridge.tryNotify("duck_state", bytes)) { atomic_inc(&notifyDrops); continue; }
    ++sent;
    std::vector<uint8_t> payload;
      payload.resize(sizeof(paired));
      memcpy(payload.data(), &paired, sizeof(paired));
    if (bytes==4) {
      assert(payload.size()==sizeof(paired)+16);
      assert(payload[offsetof(StatusSurvey,version)]==3);
      uint32_t out[4];
      memcpy(out,payload.data()+sizeof(paired),16);
      assert(out[0]==1 && out[1]==1 && out[2]==1 && out[3]==3);
    }
  }
  assert(sent==3 && notifyDrops==1);
}
int main(){reportTask(nullptr,nullptr,nullptr);}
"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = root/"sketch.ino"
            src.write_text(template)
            stage_transport(root)
            subprocess.run(["c++","-std=c++17","-x","c++",str(src),"-o",str(root/"check")],check=True)
            subprocess.run([str(root/"check")],check=True)
