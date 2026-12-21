// Included only by the host replay. No wire operations or hardware clock.
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO)
#error Offline only
#endif
#include <vector>

struct Step {
  struct Write { uint64_t rx; uint32_t cmd, frame, source; };
  uint64_t sample, check;
  std::vector<Write> writes;
  bool apply(Trial& t, unsigned tick) const {
    for (auto w : writes)
      if (!t.receive(w.rx,w.cmd,w.frame,w.source)) return false;
    Pulse output{};
    t.x.now=sample;
    bool active=t.guard.take(t.x,tick,sample,output);
    t.x.now=check;
    return active;
  }
};

// Repeat a pristine prefix per fault. A changed completion time cannot be
// spliced back into the real suffix without changing its event ordering.
static bool loadSteps(uint64_t& first,std::vector<Step>& steps) {
  uint64_t prior;
  if (!(std::cin>>first)) return false;
  prior=first;
  steps.resize(64);
  for (auto& s: steps) {
    uint64_t start,pick;
    unsigned n;
    if (!(std::cin>>start>>pick>>s.sample>>s.check>>n) || n>64 ||
        prior>start || start>pick || pick>s.sample || s.sample>s.check) return false;
    s.writes.resize(n);
    for (auto& w: s.writes) {
      if (!(std::cin>>w.rx>>w.cmd>>w.frame>>w.source) || prior>w.rx ||
          w.rx>pick || !w.cmd) return false;
      prior=w.rx;
    }
    prior=s.check;
  }
  std::cin>>std::ws;
  if (!std::cin.eof()) return false;
  return true;
}

static int handoffs() {
  uint64_t first;
  std::vector<Step> steps;
  if(!loadSteps(first,steps))return 1;
  Trial baseline;
  if (!baseline.begin(first)) return 1;
  for (unsigned i=0;i<steps.size();++i) {
    uint64_t next=0;
    if (!steps[i].apply(baseline,3000+i)) {
      if (baseline.guard.retired()) break;
      continue;
    }
    Submission standard{};
    if (!baseline.guard.launch(baseline.x,standard) ||
        !baseline.guard.complete(baseline.x,standard,true,&next)) break;
    const uint64_t edge=standard.confirmBefore;
    if (edge<=steps[i].check || edge>next || edge==UINT64_MAX) return 2;
    for (unsigned fault=0;fault<17;++fault) {
      Trial t;
      if (!t.begin(first)) return 2;
      for (unsigned j=0;j<i;++j) {
        if (steps[j].apply(t,3000+j) && !t.guard.finish(t.x)) return 2;
        if (t.guard.retired()) return 2;
      }
      if (!steps[i].apply(t,3000+i)) return 2;
      Submission receipt{};
      if (fault<3) t.x.now=edge-1+fault;
      if (fault==6) t.guard.revoke();
      bool launched=t.guard.launch(t.x,receipt);
      if (launched!=(fault!=1 && fault!=2 && fault!=6)) return 3;
      if (launched && receipt.confirmBefore!=edge) return 3;
      if (fault>=3 && fault<6) t.x.now=edge-1+(fault-3);
      if (fault==7) t.guard.revoke();
      if (fault==8) ++t.x.link.reconnects;
      if (fault==9) ++receipt.command;
      if (fault==10) ++receipt.frame;
      if (fault==11) ++receipt.sample;
      if (fault==12) ++receipt.request.bytes[0];
      if (fault==13) ++receipt.incarnation.bytes[0];
      if (fault==14) ++receipt.confirmBefore;
      if (fault==15) t.x.now+=uint64_t(1)<<32;
      uint64_t due=1;
      bool ok=t.guard.complete(t.x,receipt,fault!=16,&due);
      if (ok!=(fault==0 || fault==3) || due!=(ok ? next : 0)) return 4;
      if (!ok && (!t.guard.retired() || t.guard.pending())) return 5;
      // No duplicate completion, late renewal, or finish shortcut.
      if (t.guard.complete(t.x,standard,true,&due) || due ||
          !t.guard.retired() || t.guard.finish(t.x)) return 6;
    }
    std::cout<<3000+i<<" "<<steps[i].check<<" "<<edge<<" "<<next<<" 17\n";
  }
  return 0;
}
