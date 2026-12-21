"""One-way offline replay. Host feedback is synthetic, never a board echo."""

import json
import os
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path

import m2_shadow_load as shadow
import verify_m2_consume as fixture
from m2_host_timing import require
from m2_stock_compact import correlate
from verify_m2_notify_overlap import run

MAIN = r"""
int main(){
  int advance=getchar();
  assert(advance==1 || advance==9);
  unsigned start=30005000;
  tick(2998,start-10000,start-9900,false);
  for(unsigned i=0;i<64;++i,start+=10000){
    int count=getchar();
    assert(count>=0 && count<=32);
    for(int j=0;j<count;++j){
      std::vector<uint8_t> p(sizeof(CommandPacket));
      assert(fread(p.data(),1,p.size(),stdin)==p.size());
      now=start-1000*advance+j;
      receiveCommand(p);
    }
    tick(2999+i,start,start+100,false);
  }
  assert(getchar()==EOF && invalidCommands==0);
#ifdef TRACE
  linkFrozen=detailFrozen=1;
  assert(readLocalResult(2013)==0x4d324331u);
  const unsigned end=2013+10+8*readLocalResult(2018)+11*64;
  for(unsigned i=2013;i<end;++i)printf("%u ",readLocalResult(i));
#endif
}
"""


def build(root, source, traced):
    path = source
    options = []
    if traced:
        path = root / "sketch"
        fixture.trace.stage(source, path)
        options = ["-DTRACE", "-I", str(path / fixture.trace.window.LIB)]
    cpp = fixture.extract(path, traced).split("int main(", 1)[0] + MAIN
    exe = root / ("logged" if traced else "plain")
    subprocess.run(
        [
            os.environ.get("CXX", "clang++"),
            "-std=c++17",
            "-I",
            str(path),
            *options,
            "-x",
            "c++",
            "-",
            "-o",
            str(exe),
        ],
        input=cpp.encode(),
        check=True,
    )
    return exe


def simulate(exes, packets, plan, advance=1):
    stream = bytes([advance]) + b"".join(
        bytes([len(group)]) + b"".join(packets[k] for k in group) for group in plan
    )
    plain, logged = [subprocess.check_output([exe], input=stream) for exe in exes]
    require(
        logged.startswith(plain) and len(plain.splitlines()) == 64,
        "changed control output",
    )
    return list(map(int, logged[len(plain) :].split()))


def verify(source):
    with ExitStack() as stack:
        rows, packets = run(
            shadow.runtime(stack, source), stack, compact=True, capture=True
        )
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        exes = [build(root, source / "sketch", flag) for flag in (False, True)]
        for delay in (0, 1, 2, 7, 8, 15, 31, 62, 63):
            groups = [[] for _ in range(64)]
            for i in range(32):
                groups[max(delay, 2 * i)].append(i)
            words = simulate(exes, packets, groups)
            result = correlate(rows, words, session=17)
            lost = [r["command"] for r in result["matched"] if r["overwritten"]]
            require(
                not result["unclassified"]
                and lost == [r[0] for r in rows[: delay // 2]],
                "wrong overwrite",
            )
            for i, r in enumerate(result["matched"]):
                expected = max(delay, 2 * i)
                require(
                    r["tick"] == (None if i < delay // 2 else 3000 + expected),
                    "wrong tick",
                )
                if r["tick"] is not None:
                    require(
                        r["adopt_age_us"] == 5100 + (expected - 2 * i) * 10000,
                        "wrong age",
                    )
            print(
                json.dumps(
                    {
                        "hold_ticks": delay,
                        "overwritten": len(lost),
                        "taken": 32 - len(lost),
                    }
                )
            )
        for delay, advance in ((6, 1), (7, 1), (7, 9), (8, 1), (15, 1)):
            groups = [[] for _ in range(64)]
            for i in range(32):
                if 2 * i + delay < 64:
                    groups[2 * i + delay].append(i)
            words = simulate(exes, packets, groups, advance)
            result = correlate(rows, words, session=17)
            count = 32 - delay // 2
            require(
                result["unclassified"] == [r[0] for r in rows[count:]]
                and len(result["matched"]) == count,
                "tail",
            )
            require(
                all(
                    not r["overwritten"]
                    and r["adopt_age_us"] == 5100 + delay * 10000
                    and r["slot_us"] == 100 + 1000 * advance
                    and r["expiry"]
                    == (
                        "fresh"
                        if delay == 6
                        else "at_write"
                        if delay >= 8
                        else "by_adoption"
                    )
                    for r in result["matched"]
                ),
                "late delivery",
            )
            print(
                json.dumps(
                    {
                        "delay_ticks": delay,
                        "taken": count,
                        "outside": 32 - count,
                        "rx_age_us": result["matched"][0]["rx_age_us"],
                        "expiry": result["matched"][0]["expiry"],
                        "age_us": result["matched"][0]["adopt_age_us"],
                    }
                )
            )
        groups = [[i // 2] if i % 2 == 0 and i != 14 else [] for i in range(64)]
        words = simulate(exes, packets, groups)
        require(
            correlate(rows, words, session=17)["unclassified"] == [rows[7][0]],
            "missing call",
        )
        print(json.dumps({"unclassified": 1}))


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
