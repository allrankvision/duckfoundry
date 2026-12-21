"""Compile extracted rt02 code twice, compare behavior and export frozen words."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

if not __debug__:
    raise RuntimeError("verification requires assertions, run without -O")

if __package__:
    from . import m2_consume_trace as trace
else:
    import m2_consume_trace as trace


def extract(path, traced):
    s = (path / "sketch.ino").read_text()
    header = (path / "measured_seat_session.h").read_text()

    def section(start, end):
        i = s.index(start)
        return s[i : s.index(end, i)]

    reader = ""
    if traced:
        i = header.index('#include "m2_consume_trace.h"')
        reader = header[i : header.index("\n}", i) + 2]
    return (
        r"""
#include <cassert>
#include <cstdio>
#include <cmath>
#include <cstring>
#include <vector>
#include "protocol.h"
using std::isfinite;
namespace MsgPack {template<class T> using bin_t=std::vector<T>;}
constexpr int NUM_MOTORS=15, K_FOREVER=0;
namespace m2rt {uint32_t pendingCount; constexpr unsigned Words=142; uint32_t m[Words];}
bool commandMu,pending;
void k_mutex_lock(bool* p,int){assert(!*p);*p=true;}
void k_mutex_unlock(bool* p){assert(*p);*p=false;}
bool bridgeSessionReady(){return true;}
using atomic_t=uint32_t;
#define ATOMIC_INIT(x) (x)
void atomic_set(uint32_t* p,uint32_t v){*p=v;}
uint32_t atomic_get(uint32_t* p){return *p;}
void atomic_inc(uint32_t* p){++*p;}
CommandPacket latest;
uint32_t latestCommandRxUs,lastHostRxUs,invalidCommands,now;
uint32_t micros(){return now;}
uint32_t linkFrozen,detailFrozen,bridgeReconnects,sid=17,bridgeReady=1;
bool noLink=false;
struct Mock {
    Mock* getLinkTransport(){assert(bridgeReady);return noLink ? nullptr : this;}
    uint32_t session(){assert(commandMu);return sid;}
} Bridge;
#ifdef TRACE
#include "m2_window_trace.h"
// Only the total old offset is relevant to the extracted extension reader.
namespace m2link {constexpr unsigned Count=100;}
namespace m2drops {constexpr unsigned Count=35;}
struct Old {uint32_t m[100];} dropDetail,linkProbe;
"""
        + reader
        + """
#endif
"""
        + section("static void receiveCommand(", "static void receiveCal(")
        + r"""
void publish(unsigned seq,unsigned t,unsigned source=1,unsigned mode=DISARM){
  CommandPacket c={};
  memcpy(c.magic,"DQC1",4);
  c.seq=seq;c.sourceUs=source;c.ttlUs=10;c.mode=mode;
  auto p=reinterpret_cast<uint8_t*>(&c);
  now=t; receiveCommand({p,p+sizeof c});
}
bool imuNeedsDisarm=true,haveCommand=false;
uint32_t acceptedSeq,lastCommandUs,disarmSeq,disarmSourceToRxUs,disarmRxToReadUs;
void tick(unsigned seq,unsigned start,unsigned at,bool late,bool imuFresh=true){
  now=at;
"""
        + section(
            "    CommandPacket cmd;\n    uint32_t commandRxUs",
            "    // Servo operations above",
        )
        + """
  if(late) publish(42,200101);
"""
        + section(
            "    if (got && cmd.mode == DISARM) {\n      acceptedSeq=",
            "    setTorqueEnable(false);",
        )
        + r"""
  if(seq>=2999 && seq<3063)
    printf("%u %u %u %u %u %u %u %u %u %u %u %u %u\n",seq+1,receivedBatch,
      unsigned(got),acceptedSeq,commandRxUs,lastHostRxUs,unsigned(pending),
      unsigned(imuNeedsDisarm),bad,lastCommandUs,disarmSeq,disarmSourceToRxUs,disarmRxToReadUs);
}
int main(int argc,char** argv){
  assert(argc==2);
  auto test=[&](const char* s){return !strcmp(argv[1],s);};
  if(test("zero"))sid=0;
  unsigned start=test("wrap") ? 0xfffffff0u : 200000u;
  publish(40,start-10100);
  tick(2998,start-10000,start-9900,false,false);
  for(unsigned i=0;i<64;++i,start+=10000){
    unsigned at=start+100;
    if(!i){
      publish(99,start-101,1,ARM); // invalid payload, no control action
      if(test("overflow")){
        for(unsigned j=0;j<66;++j)publish(41+j,start-100+j);
      }else if(!test("empty")){
        if(test("null"))noLink=true;
        if(test("init"))bridgeReady=0;
        publish(41,test("tie")?start+100:start-100,test("wrap")?start-150000:1);
        if(test("early")){publish(42,200101);at=200102;}
        if(test("session")){++sid;++bridgeReconnects;}
        if(test("tie")){publish(42,start+100);at=start+100;}
      }
    }
    if(i==1 && test("session"))publish(42,start-100,start-150001);
    if(i==63 && test("full")){
      for(unsigned j=0;j<63;++j)publish(42+j,start-100+j);
    }
    tick(2999+i,start,at,!i && test("late"));
#ifdef TRACE
    assert(!readLocalResult(2013));
    if(i<63)assert(!consumeLog.read(0));
#endif
  }
#ifdef TRACE
  linkFrozen=1;
  assert(!readLocalResult(2013));
  detailFrozen=1;
  if(consumeLog.completed){
    --consumeLog.completed; // emulate delayed publication, no partial read
    assert(!readLocalResult(2013));
    ++consumeLog.completed;
  }
  assert(readLocalResult(2013)==0x4d324331u);
  assert(!readLocalResult(UINT32_MAX));
  unsigned end=2013+10+8*readLocalResult(2018)+11*64;
  assert(!readLocalResult(end));
  std::vector<unsigned> snapshot;
  for(unsigned i=2013;i<end;++i)snapshot.push_back(readLocalResult(i));
  publish(200,start-100);
  tick(3063,start,start+100,false);
  for(unsigned i=2013;i<end;++i){
    assert(snapshot[i-2013]==readLocalResult(i));
    printf("%u ",snapshot[i-2013]);
  }
#endif
}
"""
    )


def check(name, words):
    count = {
        "zero": 1,
        "null": 1,
        "init": 1,
        "empty": 0,
        "wrap": 1,
        "overflow": 64,
        "full": 64,
    }.get(name, 2)
    lost = 2 if name == "overflow" else 0
    assert words[:10] == [
        0x4D324331,
        64,
        8,
        64,
        11,
        count,
        64,
        lost,
        65 if lost else 0,
        count + lost + 64,
    ]
    start = 10 + 8 * count
    writes = [words[i : i + 8] for i in range(10, start, 8)]
    takes = [words[i : i + 11] for i in range(start, len(words), 11)]
    assert len(takes) == 64
    assert [r[1] for r in takes] == list(range(3000, 3064))
    assert [r[1] for r in writes] == list(range(41, 41 + count))
    if not lost:
        queue = []
        for event, row in enumerate(sorted(writes + takes), 1):
            assert event == row[0]
            if len(row) == 8:
                assert row[3] == row[4] == row[5]
                queue.append(row)
            else:
                assert row[5] == len(queue)
                assert row[6:9] == (
                    [
                        queue[-1][0],
                        queue[-1][1],
                        row[4] + int(name == "late" and row[1] == 3000),
                    ]
                    if queue
                    else [0, 0, 0]
                )
                assert (row[9] & 3) == (3 if queue else 0)
                queue.clear()
        assert not queue
    else:
        assert takes[0][5:8] == [66, 66, 106]
    if name in ("null", "init", "zero"):
        expected = 0 if name == "zero" else 0xFFFFFFFF
        assert writes[0][-2] == expected and all(row[-1] == expected for row in takes)
    elif name == "wrap":
        assert takes[0][9] == 15 and takes[0][4] == 84
    elif name == "session":
        assert writes[0][-2:] == [17, 0] and writes[1][-2:] == [18, 1]
        assert takes[0][-1] == 18 and takes[1][9] == 31


def run(source):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        traced = root / "sketch"
        trace.stage(source, traced)
        cases = (
            "early",
            "late",
            "overflow",
            "wrap",
            "empty",
            "session",
            "tie",
            "full",
            "init",
            "null",
            "zero",
        )
        result = {name: {} for name in cases}
        for path in (source, traced):
            exe = root / "check"
            options = (
                ["-DTRACE", "-I", str(path / trace.window.LIB)]
                if path == traced
                else []
            )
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
                input=extract(path, path == traced),
                text=True,
                check=True,
            )
            for name in cases:
                lines = subprocess.check_output([exe, name], text=True).splitlines()
                ticks = [list(map(int, line.split())) for line in lines[:64]]
                assert len(ticks) == 64
                if path == traced:
                    assert ticks == result[name]["ticks"]
                    words = list(map(int, lines[64].split()))
                    check(name, words)
                    result[name]["words"] = words
                else:
                    result[name]["ticks"] = ticks
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = run(args.source)
    with args.output.open("x") as out:
        json.dump(result, out)
        out.write("\n")
