// Offline harness appended to the extracted rt02 DISARM fixture, the MCU
// supervisor and a pinned copy of the independent exit policy. No actuators.
// Replay timing alone through three hypothetical authorization policies.
// No DISARM data or payload is passed to a motion/session implementation.
namespace offline {
using namespace m2exit;
struct Shadow {
  Policy policy;
  bool alarmEnabled, opened = false, revoked = false;
  unsigned lastCommit = 0, first = 0, decision = 0, further = 0;

  Shadow(bool approved, bool alarm)
      : policy(Bounds{12000000, 16000000, approved}), alarmEnabled(alarm) {}

  void step(unsigned seq, unsigned sample, unsigned at, unsigned cost,
            bool got, unsigned number, unsigned source) {
    // Off -> Stand is a policy-only fixture, no mechanical trajectory.
    Stage stage = !opened ? Stage::Off : revoked ? Stage::Down : Stage::Stand;
    Inputs x{at, sample, sample, stage};
    x.on = opened;
    x.localOk = x.link = x.independentStop = x.pathOk = x.energyOk = true;
    Intent input{1, number, source};
    if (!opened) {
      if (!got) return;
      assert(policy.open(x, input, true));
      opened = true;
    } else {
      // Ideal serialized timer between commits. Never grant extra time to
      // a replacement. An expiry during computation is checked at commit.
      if (alarmEnabled && !revoked) {
        const unsigned remaining = policy.remaining(lastCommit);
        assert(remaining);
        if (at - lastCommit >= remaining) {
          assert(policy.alarm(lastCommit + remaining, stage, true) == Alarm::Revoked);
        }
      }
      policy.tick(x, got ? &input : nullptr);
    }
    x.now += cost;
    const Decision d = policy.commit(x);
    lastCommit = x.now;
    const Evidence &e = policy.evidence();
    if (revoked) {
      assert(d != Decision::External && e.at == first);
      further += got;
    } else if (d != Decision::External) {
      assert(e.revoked != Cause::None);
      revoked = true;
      first = e.at;
      decision = unsigned(d);
    }
    printf(" %u", unsigned(d));
    (void)seq;
  }
  void report() const {
    const Evidence &e = policy.evidence();
    printf("%u %u %u %u %u %u %u %u\n", first, unsigned(e.revoked),
           unsigned(e.hard), e.lastSeq, e.receiptAge, e.sourceAge, decision, further);
  }
};
}  // namespace offline

int main() {
  unsigned offset, cost, missingStart, missing, count;
  assert(scanf("%u%u%u%u%u",&offset,&cost,&missingStart,&missing,&count)==5);
  assert(offset + cost < 6400 && count > 0 && count <= 64);
  struct Pulse { unsigned number, source, at; } list[64];
  for (unsigned i = 0; i < count; ++i) {
    Pulse &p = list[i];
    assert(scanf("%u%u%u",&p.number,&p.source,&p.at)==3);
    assert(p.source <= p.at && (!i || list[i-1].at < p.at));
  }
  tick(2998,986400,986500,false);
  unsigned packet=0;
  m2link::Probe probe;
  offline::Shadow shadow[]={{false,false},{true,false},{true,true}};
  for (unsigned i=0; i<64; ++i) {
    const unsigned seq = 3000+i, sample = 1000000+i*10000, take = sample-3500;
    while (packet<count && list[packet].at<=take) {
      const auto &p=list[packet++];
      publish(p.number,p.at,p.source);
    }
    const bool got=pending;
    tick(seq-1,sample-3600,take,false);
    const unsigned at=sample+offset;
    const unsigned drops=i>missingStart ? (i-missingStart<missing ? i-missingStart : missing) : 0;
    const unsigned command=got?acceptedSeq:0u, source=got?latest.sourceUs:0u;
    probe.sample({seq,at,sample,sample,10000,3600+offset,true,true,false,
                  got,command,source,got?latestCommandRxUs:0u,drops,0,0,0});
    printf("%u %u %u %u %u",seq,at,command,source,probe.m[m2link::Faults]);
    for (auto &p:shadow) p.step(seq,sample,at,cost,got,command,source);
    printf("\n");
  }
  assert(packet==count);
  for (unsigned n:probe.m) printf("%u ",n);
  printf("\n");
  for (auto &p:shadow) p.report();
#ifdef TRACE
  linkFrozen=detailFrozen=1;
  for(unsigned i=2013;i<2013+10+count*8+64*11;i++) printf("%u ",readLocalResult(i));
  printf("\n");
#endif
}
