"""Host-only packet boundary comparison. Never open a device or load a sketch."""

import argparse
import csv
import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from m2_output_guard import continuous, replace_once, variant, wire_recheck
from verify_m2_restart import FIXTURE, HEADERS, RUNS, checked, compile_test, result


def harness(text, *, legacy=False):
    text = replace_once(
        text,
        "uint32_t micros(){return t;}",
        """uint32_t micros(){return t;}
uint64_t generation=1,extraUs=0;
uint64_t outputClockUs(){return extraUs+t;}
uint64_t outputGeneration(){return generation;}""",
    )
    text = replace_once(
        text,
        "void serialGap(std::string where){",
        """void serialGap(std::string where){
 if(mode==where+"_edge")t+=5000;
 if(mode==where+"_under")t+=4999;
 if(mode==where+"_over")t+=5001;
 if(mode==where+"_reconnect")++generation;
 if(mode==where+"_wrap")extraUs+=1ull<<32;""",
    )
    if not legacy:
        text = replace_once(text, "    t=10000*i;", "    t=100000+10000*i;")
        # A pulse each 20 ms, sourced exactly five samples earlier. Old = 70 ms,
        # new = 50 ms at replacement. Begin only once the history exists.
        text = replace_once(
            text, "cmd.seq=i;cmd.sourceUs=t;", "cmd.seq=i;cmd.sourceUs=t-50000;"
        )
        text = replace_once(
            text,
            "bool pulse=i%2 && !(injection==4 && i>=118);",
            "bool pulse=i>6 && i%2;",
        )
        # Observe the first replacement pulse after enabling. Let the intervening
        # empty tick complete normally, so both paths have a 20 ms old pulse.
        text = replace_once(
            text, "     if(!on)continue;", "     if(!on || i%2)continue;"
        )
        text = replace_once(
            text,
            "    for(int j=0;j<15;++j)motors[j].id=j;",
            """    if(active)assert(pulse && t-duckbus::runtime.guard().last.source==70000);
        for(int j=0;j<15;++j)motors[j].id=j;""",
        )
        text = replace_once(
            text,
            "    if(active)assert(pulse",
            """    if(!active && duckbus::runtime.prepared() && pulse && !on)
      assert(t-duckbus::runtime.guard().last.source==70000);
    if(active)assert(pulse""",
        )
    return replace_once(
        text,
        "  if(Serial1.write(",
        """  if(active && goal)serialGap("past");
  if(enable && mode.find("pastarm_")==0){
    active=true;start=t;snapshot("arm_window");serialGap("pastarm");
  }
  if(Serial1.write(""",
    )


def run(controller, dest, sanitize):
    fw = controller / "firmware"
    for name, digest in HEADERS.items():
        checked(fw / f"m2_local_{name}.h", digest)
    raw = checked(
        FIXTURE / "test.cpp",
        "3b916d721e4228bfca53f49ee6da8375277cadfb7e042ccc99732f230667870b",
    )
    trace = checked(
        FIXTURE / "trace.csv",
        "54ce6397e6f5d73cddf3931338df2854a523b168ff638e0b3634325a167dbffc",
    )
    inputs = RUNS / "m2-adaptive-20261218/powered"
    f = json.loads(
        checked(
            inputs / "initial.json",
            "805b7c6e81538703fef88541602e8042989c46d4e177f3c1fef5a4f56a1a1e6b",
        )
    )["end"]["setup"]["events"][-1]
    seed = " ".join(
        map(
            str,
            [round(v * 16384 / 9.8) for v in f["imu_acc_ms2"]]
            + [round(v * 32) for v in f["imu_gyro_dps"]]
            + f["angles"],
        )
    )
    baseline, original = wire_recheck(variant(fw / "m2_local_bus.h"), raw)
    dest.mkdir(exist_ok=False)
    with TemporaryDirectory() as td:
        tmp = Path(td)
        cpp = tmp / "test.cpp"
        archived = checked(
            RUNS / "m2-goal-p1restart-20261220/run3/wire.csv",
            "5188cd3ceb31151d7bbc66fac88fbd289ce07423957f899622fcc7a1242cb725",
        )
        cases = list(
            dict.fromkeys(r["case"] for r in csv.DictReader(StringIO(archived)))
        )
        assert len(cases) == 30

        for label, header in [
            ("wire", baseline),
            ("continuous", continuous(baseline)),
            ("regression", continuous(baseline)),
        ]:
            cpp.write_text(harness(original, legacy=label == "regression"))
            (tmp / "m2_local_bus.h").write_text(header)
            deps = compile_test(
                cpp,
                fw,
                tmp / label,
                sanitize=sanitize,
                extra=[
                    "-I",
                    inputs / "series07",
                    "-I",
                    RUNS / "m2-adaptive-20261217/mcu/observe01",
                ],
            )
            assert [Path(k) for k in deps.split() if k.endswith("/m2_local_bus.h")] == [
                tmp / "m2_local_bus.h"
            ]
            output = trace.splitlines()[0] + "\n"
            if label == "regression":
                output += "".join(result(tmp / label, seed, mode) for mode in cases)
                (dest / "regression.csv").write_text(output)
                assert output == archived
                continue
            for where in ("before", "arm", "past", "pastarm"):
                for fault in ("under", "edge", "over", "stop", "reconnect", "wrap"):
                    mode = f"{where}_{fault}"
                    log = result(tmp / label, seed, mode)
                    output += log
                    rows = list(
                        csv.DictReader(StringIO(trace.splitlines()[0] + "\n" + log))
                    )
                    assert rows and all(r["case"] == mode for r in rows)
                    event = "enable_write" if where.endswith("arm") else "goal_write"
                    calls = sum(r["event"] == event for r in rows)
                    expected = (
                        where.startswith("past")
                        or fault == "under"
                        or (label == "wire" and fault != "stop")
                    )
                    assert calls == int(expected), (label, mode, log)
                    if fault == "stop" or (label == "continuous" and fault != "under"):
                        assert (
                            int(rows[-1]["off_calls"]) > 0
                            and rows[-1]["mock_on"] == "0"
                            and int(rows[-1]["reason"])
                        ), (mode, log)
                    else:
                        assert (
                            rows[-1]["reason"] == "0" and rows[-1]["mock_on"] == "1"
                        ), (mode, log)
            (dest / f"{label}.csv").write_text(output)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("controller", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    run(args.controller, args.dest, args.sanitize)
