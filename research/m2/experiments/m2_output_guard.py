"""Generate a host-only test variant of the pinned local bus adapter.

The variant does not modify a sketch or an installed controller. In particular,
it cannot guarantee UART delivery or halt motion if the control task stalls.
"""

import argparse
import hashlib
from pathlib import Path

BASE = "590e7f68d61520f748d6eb44af7cef6395f00a6ec93303b5f8c6d55ed7f7a84b"

CHECK = """static bool pendingStop(){
  // A busy command slot might contain an unobserved DISARM.
  if(k_mutex_lock(&commandMu,K_NO_WAIT)!=0)return true;
  const bool stop=pending && latest.mode==DISARM;
  k_mutex_unlock(&commandMu);
  return stop || !bridgeSessionReady();
}
static bool currentForOutput(){
  if(reason || busShort!=initialWrites || pendingStop())return false;
  const uint32_t now=micros();
  const auto& g=runtime.guard();
  return g.seen && now-g.received<75000u && now-g.last.source<75000u &&
         g.session.timely(now) && runtime.watchdog(now);
}
"""

OUTPUT = """static bool output(const uint16_t* raw,uint32_t& writes){
  if(k_mutex_lock(&motorsMu,K_NO_WAIT)!=0)return false;
  // Do not trip, flush or wait on another mutex while holding motorsMu.
  if(!currentForOutput()){
    k_mutex_unlock(&motorsMu);
    return false;
  }
  for(int i=0;i<15;++i){
    motors[i].desPos=raw[i];
    motors[i].desAngleDeg=(2047-int(raw[i]))*tick;
  }
  syncWriteGoalsFromDesPos();
  k_mutex_unlock(&motorsMu);
  Serial1.flush();++writes;
  return true;
}
"""


def variant(source: Path) -> str:
    text = source.read_bytes()
    if hashlib.sha256(text).hexdigest() != BASE:
        raise ValueError("unexpected local bus adapter")
    body = text.decode()
    a, b = body.index("static void output("), body.index("static void serviceGain")
    c, d = body.index("static bool pendingStop()"), body.index("static void step(")
    body = body[:a] + CHECK + OUTPUT + body[b:c] + body[d:]
    for token, replacement in (
        (
            "    output(anchor,writes);",
            "    if(!output(anchor,writes)){trip(68);return;}",
        ),
        (
            "      writeSingleGoalRaw(",
            "      if(!currentForOutput()){trip(68);break;}\n      writeSingleGoalRaw(",
        ),
        ("      output(raw,writes);", "      const bool sent=output(raw,writes);"),
        (
            "      if(busShort!=initialWrites || !session.timely(micros()) || pendingStop())trip(57);",
            "      if(!sent)trip(68);\n      else if(!currentForOutput())trip(57);",
        ),
        (
            "      if(!reason && (!torque(readChannel,true) || busShort!=initialWrites))trip(58);",
            "      if(!reason && (!currentForOutput() || !torque(readChannel,true) || !currentForOutput()))trip(58);",
        ),
    ):
        if body.count(token) != 1:
            raise ValueError(token)
        body = body.replace(token, replacement)
    return '#ifndef M2_OFFLINE_REPLAY\n#error "Host replay only"\n#endif\n' + body


# The host-only Serial surrogate records a distinct veto before the write.
# Never gate torque-off or a rollback. A zero-length return from a driver is
# a different failure from deliberately withholding the entire packet.
WIRE_CHECK = """
  const bool goal = fun==0x83 || (fun==3 && nLen && nDat[0]==ADDR_GOAL_POS);
  const bool enable = fun==3 && nLen==2 && nDat[0]==ADDR_TORQUE && nDat[1]!=0;
  if((goal || enable) && !duckbus::currentForOutput()){
    vetoed=true;
    return;
  }
"""


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(old)
    return text.replace(old, new)


def wire_recheck(header: str, harness: str) -> tuple[str, str]:
    """Instrument the last software boundary of the offline UART experiment."""
    harness = replace_once(
        harness,
        "static uint32_t busShort=0;",
        """static uint32_t busShort=0;
static bool vetoed=false;
namespace duckbus { static bool currentForOutput(); }""",
    )
    point = "  if(Serial1.write("
    harness = replace_once(harness, point, WIRE_CHECK + point)
    header = replace_once(
        header,
        "  Serial1.flush();++writes;\n  return true;",
        "  if(vetoed)return false;\n  Serial1.flush();++writes;\n  return true;",
    )
    header = replace_once(
        header,
        "setTorqueEnable(true);drive=true;readChannel=0;++words[6];",
        """setTorqueEnable(true);
        if(vetoed)trip(69);
        else {drive=true;readChannel=0;++words[6];}""",
    )
    header = replace_once(
        header,
        "writeSingleGoalRaw(MOTOR_IDS[j],q); Serial1.flush(); ++writes;",
        """writeSingleGoalRaw(MOTOR_IDS[j],q);
      if(vetoed){trip(69);break;}
      Serial1.flush(); ++writes;""",
    )
    return header, harness


def continuous(header: str) -> str:
    """Host-only variant. Requires an external non-reused connection generation.

    The time and generation functions are provided by the test harness. The
    generation must change on a disconnect even if ready is true again.
    """
    header = replace_once(
        header,
        "static bool currentForOutput(){",
        """
static uint64_t boundGeneration=0, boundTime=0;
static uint32_t priorSource=0, priorReceived=0;
static bool hadPrior=false;
static bool currentForOutput(){""",
    )
    header = replace_once(
        header,
        "  return g.seen &&",
        """  if(!boundGeneration || outputGeneration()!=boundGeneration ||
     outputClockUs()-boundTime>(holdOnlyBuild?9000000ull:225000000ull))return false;
  if(hadPrior && (now-priorSource>=75000u || now-priorReceived>=75000u))return false;
  return g.seen &&""",
    )
    return replace_once(
        header,
        "  if(!begun && pulse){",
        """  // Keep the previous basis through all output checks in this step.
  const auto& previous=runtime.guard();
  hadPrior=previous.seen;
  priorSource=previous.last.source;
  priorReceived=previous.received;
  if(!begun && pulse){
    boundGeneration=outputGeneration();
    boundTime=outputClockUs();""",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    candidate = variant(args.source)
    args.directory.mkdir(parents=True, exist_ok=False)
    (args.directory / "m2_local_bus.h").write_text(candidate)
