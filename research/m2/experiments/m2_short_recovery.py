"""Pinned, host-only adapter variant for a latched fault after a UART short write.

Only fault cleanup may use a new transaction baseline. Never clear the session
counter, change the output guard or infer physical power from software state.
"""
import hashlib
from pathlib import Path

BASE = "590e7f68d61520f748d6eb44af7cef6395f00a6ec93303b5f8c6d55ed7f7a84b"

CHECK = """
// After restoration, collect a new sweep. Any failed reply or later short
// invalidates the entire sweep, including already verified channels.
static unsigned sweep=0;
static uint32_t sweepShort=0,lastScan=0,lastSeq=0;
static bool auditRecovery(uint32_t before,bool cleanBefore,uint32_t seq){
  const uint32_t start=micros();
  if(busShort!=sweepShort || !cleanBefore || seq-lastSeq!=1 ||
     start-lastScan>20000 || start==lastScan){
    sweep=0;
    sweepShort=busShort;
  }
  if(!cleanBefore || before!=busShort || drive || !reason || !runtime.fault())return false;
  lastScan=start;
  lastSeq=seq;
  uint8_t p=0,d=0;
  if(!torque(sweep,false) || !readServoGains(MOTOR_IDS[sweep],p,d,ADDR_TEMP_KP,2)
      || p!=5 || d!=10 || busShort!=before || micros()-start>20000){
    sweep=0;
    return false;
  }
  return ++sweep==15;
}
"""


def variant(source: Path) -> str:
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != BASE:
        raise ValueError("unexpected bus adapter")
    body = raw.decode()

    def change(old, new):
        nonlocal body
        if body.count(old) != 1:
            raise ValueError(old)
        body = body.replace(old, new)

    change("static void serviceGain(Transaction tx,uint32_t& writes){",
           CHECK + "static void serviceGain(Transaction tx,uint32_t& writes,uint32_t before){")
    change("  bool ok=off;", """  const bool recovery=reason==16 && !drive && runtime.fault() &&
                      tx.op==Op::RestoreAndRead && before!=initialWrites;
  const uint32_t baseline=recovery?before:initialWrites;
  bool ok=off && (!recovery || busShort==baseline);
  bool matches=false;
  if(ok && recovery){
    ok=readServoGains(id,kp,kd,ADDR_TEMP_KP,2) && busShort==baseline;
    matches=ok && kp==tx.kp && kd==tx.kd;
  }""")
    change("if(ok && (tx.op==Op::SetLive", "if(ok && !matches && (tx.op==Op::SetLive")
    change("if(ok && tx.op!=Op::SetLive)", "if(ok && !matches && tx.op!=Op::SetLive)")
    change("  ok=ok && busShort==initialWrites;", "  ok=ok && busShort==baseline;")
    change("  const uint32_t begin=micros();", """  const uint32_t begin=micros();
  const uint32_t before=busShort;
  const bool cleanBefore=reason && runtime.clean() && !drive && offChannel==15;""")
    change("    serviceGain(tx,writes);", "    serviceGain(tx,writes,before);")
    change("  words[18]=session.entry.result;", """  if(reason==16 && busShort!=initialWrites){
    const bool verified=auditRecovery(before,cleanBefore && words[14],s.seq);
    words[14]=words[14] && verified;
  }
  words[18]=session.entry.result;""")
    return ('#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO)\n'
            '#error "Host replay only"\n#endif\n' + body)
