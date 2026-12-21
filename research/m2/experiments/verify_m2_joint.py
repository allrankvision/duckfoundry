"""Controlled, offline cross-check of M2H1 vs M2C1 with the real DISARM branches.

Not a reconstruction of clocks or a device acceptance test. Command number and
the MCU source time must identify the same packet on both sides.
"""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

import m2_consume_reader as consume
import m2_host_timing as host
import verify_m2_consume as native
import verify_m2_host as linux

ARCHIVE = linux.RUNS / "m2-controller-20261219-p0-rt02/probe01/sketch"
# Virtual input: the host log for 91847 occurs 6000 us after its sample.
OFFSET_US = 6000
HOST_ZERO_NS = 1_000_000_000
DRIVER = r"""
int main(){
  unsigned stamp[4], seq[3], source[3], cb[3], takeFirst;
  assert(scanf("%u",&takeFirst)==1);
  for(auto &v:stamp)assert(scanf("%u",&v)==1);
  for(unsigned i=0;i<3;i++)assert(scanf("%u%u%u",seq+i,source+i,cb+i)==3);
  assert(cb[0]<cb[1] && cb[1]<cb[2]);
  tick(2998,stamp[0]-13600,stamp[0]-13500,false);
  unsigned packet=0;
  m2link::Probe probe;
  for(unsigned j=0;j<64;j++){
    const unsigned sample=j<4?stamp[j]:stamp[3]+(j-3)*10000;
    const unsigned at=sample-3500;
    while(packet<3 && (cb[packet]<at || (!takeFirst && cb[packet]==at))){
      publish(seq[packet],cb[packet],source[packet]);
      packet++;
    }
    const bool got=pending;
    tick(2999+j,sample-3600,at,false);
    // Score only the four modeled ticks. The remainder fills the evidence
    // buffer, and says nothing about ongoing availability of new commands.
    if(j<4)probe.sample({3000+j,sample+50,sample,sample,
        j?sample-stamp[j-1]:10000u,3650,true,true,false,got,
        got?acceptedSeq:0u,got?latest.sourceUs:0u,got?latestCommandRxUs:0u,0,0,0,0});
  }
  assert(packet==3);
  for(unsigned n:probe.m)printf("%u ",n);
  printf("\n");
#ifdef TRACE
  linkFrozen=detailFrozen=1;
  for(unsigned i=2013;i<2013+10+3*8+64*11;i++)printf("%u ",readLocalResult(i));
  printf("\n");
#endif
}
"""


def build(sketch, traced, exe, driver=DRIVER):
    code = native.extract(sketch, traced).split("int main(", 1)[0]
    h = (sketch / "measured_seat_session.h").read_text()
    probe = h[h.index("namespace m2link {") : h.index("} // namespace m2link") + 1]
    if traced:
        # Replace the isolated reader fixture's dummy offset with the real
        # supervisor definition before readLocalResult is compiled.
        code = native.trace.replace(
            code, "namespace m2link {constexpr unsigned Count=100;}", probe
        )
        code = native.trace.replace(code, "unsigned Count=35;", "unsigned Count=86;")
        probe = 'static_assert(m2link::Count + m2drops::Count == 135, "reader offset");'
    flags = ["-DTRACE", "-I", str(sketch / native.trace.window.LIB)] if traced else []
    subprocess.run(
        [
            os.environ.get("CXX", "clang++"),
            "-std=c++17",
            "-I",
            str(sketch),
            *flags,
            "-x",
            "c++",
            "-",
            "-o",
            str(exe),
        ],
        input=code + probe + driver,
        text=True,
        check=True,
    )


def run(exe, payload):
    raw = subprocess.check_output([exe], text=True, input=payload)
    return [list(map(int, s.split())) for s in raw.splitlines()]


def check(output):
    output.mkdir(parents=True, exist_ok=False)
    frames, tx = linux.inputs()
    base = frames[91847][1]
    stamps = [frames[i][1] for i in range(91848, 91852)]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        sketch = root / "sketch"
        native.trace.stage(ARCHIVE, sketch)
        build(ARCHIVE, False, root / "plain")
        build(sketch, True, root / "traced")
        result = {}
        for order in ("tx-first", "rx-first"):
            rx_first = order == "rx-first"
            expected = linux.scenario(frames, tx, rx_first, False, output)
            assert expected == linux.scenario(frames, tx, rx_first, True, output)
            data = (output / (order + ".bin")).read_bytes()
            rows = host.decode(data)
            pulses = [r for r in rows if r.outcome == host.SENT]
            cases = [
                (OFFSET_US, d, False)
                for d in (1000, 5174, 5175, 5176, 5200, 5298, 5299, 5300, 7000)
            ]
            cases.extend((o, 5200, False) for o in (5975, 5976, 6099, 6100))
            cases.extend((OFFSET_US, d, True) for d in (5175, 5299))
            trials = []
            for offset, delay, take_first in cases:
                for r in rows:
                    if r.outcome == host.PUBLISHED:
                        assert (r.rx_ns - HOST_ZERO_NS) + offset * 1000 >= (
                            r.sample_us - base
                        ) * 1000
                ends = [
                    base + offset + (r.end - HOST_ZERO_NS + 999) // 1000 for r in pulses
                ]
                threshold = stamps[2] - 3500 - ends[1] - int(take_first)
                assert threshold == (
                    5175 if rx_first else 5299
                ) + OFFSET_US - offset - int(take_first)
                callbacks = [ends[0] + 1000, ends[1] + delay, ends[2] + 1000]
                assert stamps[0] - 3500 < callbacks[0] < stamps[1] - 3500
                assert (
                    stamps[1] - 3500 < callbacks[1] < callbacks[2] <= stamps[3] - 3500
                )
                payload = (
                    str(int(take_first))
                    + " "
                    + " ".join(map(str, stamps))
                    + "\n"
                    + "".join(
                        f"{r.command} {r.sample_us} {at}\n"
                        for r, at in zip(pulses, callbacks, strict=True)
                    )
                )
                baseline = run(root / "plain", payload)
                observed = run(root / "traced", payload)
                assert len(observed) == 66 and baseline == observed[:-1]
                words = observed[-1]
                link = consume.correlate(data, words)
                assert not link["unclassified"]
                proof = link["matched"]
                assert [r["command"] for r in proof] == [45632, 45633, 45634]
                lost = delay > threshold
                assert [r["tick"] for r in proof] == [
                    3001,
                    None if lost else 3002,
                    3003,
                ]
                probe = baseline[-1]
                assert probe[3] == 4 and probe[4] == 3 - int(lost)
                assert probe[8] == (256 if lost else 0) and probe[16] == int(lost)
                assert baseline[3][1] == 1 + int(lost)
                if delay == 5200 and offset == OFFSET_US:
                    (output / (order + "-board.json")).write_text(
                        json.dumps(words) + "\n"
                    )
                trials.append(
                    {
                        "phase_us": offset,
                        "take_first_on_tie": take_first,
                        "delay_us": delay,
                        "latest_on_time_us": threshold,
                        "callbacks_us": callbacks,
                        "probe_faults": probe[8],
                        "max_prior_age_us": probe[22],
                        "joint": proof,
                    }
                )
            result[order] = trials
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(check(args.output), indent=2))
