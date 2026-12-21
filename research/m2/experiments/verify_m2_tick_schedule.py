"""Compare trusted voltage-only, legacy and current staged scheduler tails offline."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

if __package__:
    from . import m2_tick_reader as reader
else:
    import m2_tick_reader as reader


def tail(path):
    text = Path(path, "sketch.ino").read_text()
    i = text.index(
        "    deadline += TICK_US;",
        text.index("    k_sem_give(&reportReady);\n    deadline += TICK_US;"),
    )
    return text[i : text.index("\n  }\n}", i)]


def compare(base_path, old_path, new_path, folder):
    old = tail(old_path)
    new = tail(new_path)
    base = tail(base_path)
    # In the clock model the cost of recording the prior row is paid before
    # the next micros() returns. No assumption about actual UNO Q duration.
    stub = r"""
    #include <cassert>
    #include <cstdio>
    #include <cstdint>
    #include <initializer_list>
    #include "m2_tick_cost.h"
    constexpr uint32_t TICK_US=10000;
    #define K_USEC(x) (x)
    struct Run {
        uint32_t deadline,overruns=0,clock=0,lag=0,post=0,nap=0;
        m2cost::Trace trace{};
        m2cost::Row pendingCost{};
        struct Observer{
            Run& run;
            void record(const m2cost::Row& r){run.trace.record(r);run.clock+=run.lag;}
        } costTrace{*this};
        uint32_t micros(){return clock;}
        void k_sleep(uint32_t delay){nap=delay;}
    """
    for name, code in [("before", old), ("after", new), ("base", base)]:
        stub += (
            "void "
            + name
            + "(m2cost::Row cost){\n (void)cost;\n"
            + code.replace(
                "    const int32_t remaining",
                "    clock+=post;\n    const int32_t remaining",
            )
            + "\n}\n"
        )
    stub += r"""
    };
    int main(){
        unsigned cases=0,under=0;
        for(unsigned start:{0u,0xfffffff0u})for(int slack=-4;slack<=100;slack++)
        for(unsigned lag:{0u,1u,2u,4u,8u,16u,32u,64u,100u,10000u,20001u}){
            Run a{start},b{start},c{start};
            a.clock=b.clock=c.clock=start+10000-slack;
            a.lag=b.lag=lag;
            b.pendingCost={3000,0,100,102,3000,4200,10000,0,0,4100,4201};
            m2cost::Row current{3001,start,start+100,start+102,start+3000};
            a.before(current);
            b.after(current);
            c.clock+=lag;
            c.base(current);
            assert(b.overruns==c.overruns&&b.nap==c.nap&&b.deadline==c.deadline);
            cases++;under+=a.overruns<b.overruns;
        }
        printf("cases=%u old_under=%u new_mismatch=0\n",cases,under);
        Run r{0xfffffff0u};
        for(unsigned seq=3000;seq<=5004;seq++){
            unsigned start=r.deadline;
            r.clock=start+(seq==4001?9999:4200);
            r.lag=seq==4001?1:0;
            r.post=seq==5003?5801:0;
            r.nap=0;
            r.after({seq==5004?0u:seq,start,start+100,start+102,start+4000});
            if(seq==4001)assert(r.overruns==1&&r.nap==10000);
            if(seq==5003)assert(!r.nap);
            if(seq<=5003)assert(!r.trace.read(0));
        }
        assert(r.trace.read(0)==m2cost::Magic);
        for(unsigned i=0;i<m2cost::Words;i++)printf("%u ",r.trace.read(i));
    }
    """
    Path(folder, "compare.cpp").write_text(stub)
    subprocess.run(
        [
            "c++",
            "-std=c++17",
            "-I",
            new_path.resolve(),
            "-fsanitize=undefined,address",
            "compare.cpp",
            "-o",
            "compare",
        ],
        check=True,
        cwd=folder,
    )
    line, words = subprocess.check_output(["./compare"], cwd=folder).splitlines()
    report = reader.decode(map(int, words.split()))
    assert report["no_sleep"] == report["late"] == report["crossed"] == 1
    assert (
        report["rows"]["remaining_us"]["seq"] == 5003
        and report["rows"]["remaining_us"]["remaining_us"] == -1
    )
    assert report["rows"]["first_late"]["seq"] == 4001
    assert line == b"cases=2310 old_under=874 new_mismatch=0"
    print(line.decode())
    print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("base", "previous", "current"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        compare(args.base, args.previous, args.current, folder)
