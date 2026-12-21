// Offline driver appended to pinned receiveCommand, tick, Probe and retry.
// Time is virtual. Link sees bytes, the application reads complete messages.
#include "link.h"
#include <algorithm>
#include <deque>
#include <utility>
using seriallink::Link;
using Bytes = std::vector<uint8_t>;
using std::size_t;

namespace duplex {
constexpr int start = 120, duration = 5000, drain = 180;
constexpr unsigned epoch = 1000000;

struct Wire {
  int byteUs, clockUs = 0, tail = 0;
  std::deque<std::pair<int, uint8_t>> wire;
  explicit Wire(int rate) : byteUs(10 / rate) {}
  static void write(void *arg, const uint8_t *p, size_t n) {
    auto &w = *static_cast<Wire *>(arg);
    w.tail = std::max(w.tail, w.clockUs);
    while (n--) {
      w.tail += w.byteUs;
      w.wire.emplace_back(w.tail, *p++);
    }
  }
  void deliver(Link &dest, int ms, int extra) {
    Bytes b;
    while (!wire.empty() && wire.front().first + extra * 1000 <= ms * 1000) {
      b.push_back(wire.front().second);
      wire.pop_front();
    }
    if (!b.empty()) dest.onRx(b.data(), b.size(), ms);
  }
};

struct Packet {
  int frame, report, ch, bytes, id, first = -1, tries = 0;
  int sent = -1, read = -1, takenUs = -1;
  size_t end = 0;
};

Bytes message(const Packet &p) {
  Bytes b(p.bytes);
  if (p.ch == 13) {
    // [2, "duck_command", [bin80]] with zero target, DISARM only.
    uint8_t head[] = {0x93, 2, 0xac, 'd','u','c','k','_','c','o','m','m','a','n','d', 0x91, 0xc4, 80};
    CommandPacket cmd{};
    memcpy(cmd.magic, "DQC1", 4);
    cmd.mode = DISARM;
    cmd.seq = p.id;
    cmd.sourceUs = epoch + p.frame * TICK_US;
    assert(b.size() == sizeof head + sizeof cmd);
    memcpy(b.data(), head, sizeof head);
    memcpy(b.data() + sizeof head, &cmd, sizeof cmd);
  } else {
    // Same-size substitutes, not a measurement of RPC or of COBS stuffing.
    for (int i = 0; i < p.bytes; ++i) b[i] = (i + p.frame + 113 * p.ch) % 251;
    b[0] = p.frame & 255;
    b[1] = p.frame >> 8;
    b[2] = p.ch;
  }
  return b;
}

struct Stream {
  Bytes expected;
  size_t used = 0;
  std::vector<Packet> log;
  std::deque<int> queued;
  bool enqueue(Link &link, int index, int ms) {
    Packet &p = log[index];
    if (!p.tries++) p.first = ms;
    if (int(link.writable()) < p.bytes) return false;
    auto b = message(p);
    assert(link.write(b.data(), b.size()) == b.size());
    expected.insert(expected.end(), b.begin(), b.end());
    p.sent = ms;
    p.end = expected.size();
    queued.push_back(index);
    return true;
  }
  template <typename Callback> void read(Link &link, int ms, Callback handle) {
    uint8_t buf[1024];
    auto n = link.read(buf, sizeof buf);
    assert(used + n <= expected.size());
    assert(std::equal(buf, buf + n, expected.begin() + used));
    used += n;
    while (!queued.empty() && log[queued.front()].end <= used) {
      int i = queued.front();
      queued.pop_front();
      log[i].read = ms;
      handle(i);
    }
  }
  void finish() const {
    assert(queued.empty() && used == expected.size());
    for (auto &p : log) {
      assert((p.sent < 0 && p.read < 0) || (p.sent >= 0 && p.read >= p.sent));
      printf("%d,%d,%d,%d,%d,%d,%d,%d,%d,%d\n", p.frame, p.report, p.ch,
             p.bytes, p.id, p.first, p.tries, p.sent, p.read, p.takenUs);
    }
  }
};

// Same report counter, eligibility and failure flow as an idle rt02 run
// with survey/settings available, no edge, event replies or per-tick raw.
void offer(Stream &s, int frame, int report) {
  auto add = [&](int ch, int len) { s.log.push_back({frame, report, ch, len, 0}); };
  int phase = report % 500;
  add(0, 262);
  if (phase == 47) add(2, 266);
  if (phase == 73) add(3, 239);
  if (phase == 17 || phase == 29 || phase == 87) add(4, 175);
  if (phase >= 104 && phase <= 384 && phase % 20 == 4) add(5, 240);
  if (report % 100 == 53) add(6, 263);
  if (report % 20 == 6) add(7, 52);
  if (report % 10 == 0) add(10, 130);
  if (report % 100 == 99) add(11, 47);
  if (report % 100 == 95) add(12, 50);
}

void simulate(int rate, int poll, int pause, int extra, int mode) {
  int advance = std::max(0, mode - 1);
  assert(advance < poll);
  Wire up(rate), down(rate);
  Link mcu(Wire::write, &up), host(Wire::write, &down);
  mcu.begin(131, 0);
  host.begin(273, 0);
  Stream states, commands;
  int active = -1, report = 0, feedback = -1, slot = -1, earliest = 0;
  int newest = -1;
  m2link::Probe probe;
  for (int t = 0; t < start + duration + drain; ++t) {
    int ms = t - start;
    up.clockUs = down.clockUs = 1000 * t;
    if (!ms) {
      assert(mcu.writable() == 1024 && host.writable() == 1024);
      assert(mcu.maxPayload() == 256 && mcu.sendWindow() == 4);
      assert(up.wire.empty() && down.wire.empty());
    }
    bool pollMcu = t % poll == 0;
    bool pollHost = (t + advance) % poll == 0;
    if (pollHost) {
      up.deliver(host, t, 0);
      int phase = ms % 1000;
      if (phase < 530 || phase >= 530 + pause)
        states.read(host, ms, [&](int i) {
          if (!states.log[i].ch) feedback = i;
        });
    }
    if (pollMcu) {
      down.deliver(mcu, t, ms >= 0 ? extra : 0);
      commands.read(mcu, ms, [&](int i) {
        auto &p = commands.log[i];
        auto end = commands.expected.begin() + p.end;
        now = epoch + ms * 1000;
        receiveCommand({end - sizeof(CommandPacket), end});
        assert(pending && latest.seq == unsigned(p.id) && !invalidCommands);
        newest = i;
      });
    }
    // Identical slot decisions are independently checked by the Python host.
    if (ms >= 0 && ms < duration && feedback >= 0 && ms >= earliest) {
      auto &f = states.log[feedback];
      if (f.frame / 2 > slot && ms - f.read < 75) {
        slot = f.frame / 2;
        earliest = ms + 14;
        int i = int(commands.log.size());
        commands.log.push_back({f.frame, f.report, 13, 98, 45632 + i});
        if (mode) assert(commands.enqueue(host, i, ms));
        else commands.log.back().first = ms; // shadow only, do not send
      }
    }
    if (ms >= 0 && ms < duration && ms % 10 == 0) {
      assert(active < 0);
      active = int(states.log.size());
      offer(states, ms / 10, report);
    }
    while (active >= 0) {
      Packet &p = states.log[active];
      if (states.enqueue(mcu, active, ms)) {
        if (!p.ch) ++report;
      } else {
        bool bulk = p.ch == 2 || p.ch == 6;
        int elapsed = (ms - (bulk ? 10 * p.frame : p.first)) * 1000;
        int budget = !p.ch ? 3400 : bulk ? 4200 : 2700;
        if (retry(3, !p.ch, p.tries, elapsed, false, true, bulk) && elapsed + 1000 < budget)
          break;
        if (!p.ch) {
          active = -1;
          break;
        }
      }
      if (++active == int(states.log.size())) active = -1;
    }
    if (pollMcu) mcu.poll(t);
    if (pollHost) host.poll(t);

    // Integer-ms events are complete before the control take at ms + 0.5.
    if (mode && ms >= 0 && ms % 10 == 6) {
      unsigned sample = epoch + (ms + 4) * 1000;
      unsigned at = sample - 3500, index = (ms + 4) / 10;
      bool got = pending;
      tick(2999 + index, at - 100, at, false);
      if (got) {
        auto &p = commands.log.at(newest);
        assert(acceptedSeq == unsigned(p.id) && latest.sourceUs == epoch + TICK_US * p.frame);
        p.takenUs = at - epoch;
      }
      if (index < duration / 10)
        probe.sample({3000 + index, sample + 50, sample, sample, TICK_US, 3650,
                      true, true, false, got, got ? acceptedSeq : 0,
                      got ? latest.sourceUs : 0, got ? latestCommandRxUs : 0, 0, 0, 0, 0});
    }
  }
  assert(active == -1 && !pending && mcu.writable() == 1024 && host.writable() == 1024);
  assert(up.wire.empty() && down.wire.empty());
  states.finish();
  commands.finish();
  for (auto value : probe.m) fprintf(stderr, "%u ", value);
  fprintf(stderr, "\n");
}
} // namespace duplex

int main() {
  int rate, poll, pause, extra, mode;
  assert(scanf("%d%d%d%d%d", &rate, &poll, &pause, &extra, &mode) == 5);
  duplex::simulate(rate, poll, pause, extra, mode);
}
