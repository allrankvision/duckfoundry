"""Offline transformation of the DISARM-only staggered diagnostic build."""

import hashlib
from pathlib import Path

from m2_probe_report import CHANNELS

LIB = "sketch/libraries/Arduino_RouterBridge/src/"
H = Path(__file__).with_name("m2_rt.h")


def sub(src, a, b):
    if src.count(a) != 1:
        raise ValueError("unexpected input: " + a[:85])
    return src.replace(a, b)


SEND = """
    // The existing report thread is the only caller. No wait in the control task.
    auto rtSend=[&](unsigned channel, const char *method, const MsgPack::bin_t<uint8_t>& payload) {
      uint32_t startUs=micros(), packet[3]={65535,0,0}, firstRoom=65535;
      unsigned attempts=0;
      uint8_t first=0;
      bool ok=false;
      do {
        ++attempts;
        packet[0]=65535;
        ok=Bridge.tryNotify(method,payload,&reason,&reportSession,packet);
        if(attempts==1) {first=reason;firstRoom=packet[0];}
        if(ok || poweredSnapshot) break;
        if(!m2rt::retry(reason,channel==0,attempts,micros()-startUs,
            k_sem_count_get(&reportReady),bridgeSessionReady() &&
            Bridge.getLinkTransport()->session()==reportSession)) break;
        // Only retry a packet for which zero bytes were written, with the
        // original session pinned. Yield to link polling before checking again.
        if(reason==3) k_msleep(1);
        if(k_sem_count_get(&reportReady) || !bridgeSessionReady() ||
           Bridge.getLinkTransport()->session()!=reportSession ||
           micros()-startUs>=(channel==0 ? 3400u:2700u)) break;
      } while(true);
      m2rt::report(bootReportSeq,channel,attempts,ok,first,reason,firstRoom,packet[0],
                   packet[1],packet[2],micros()-startUs);
      if(channel==0) {
        if(first>=1 && first<=5) ++delivery.failures[first-1];
        if(attempts>1) {++delivery.attempted;if(ok) ++delivery.recovered;}
      }
      return ok;
    };
    bool accepted=rtSend(0,"duck_state",bytes);
"""

# These hashes identify the four specific, archived DISARM-only inputs.
# Never apply a sketch patch to a live tree, an active controller, or a near match.
INPUTS = {
    "sketch/sketch.ino": "54970bf5bde2a92f53b6b0a9c75361a6724b61eaee644ea9588c654b3d4c67e1",
    "sketch/measured_seat_session.h": "b24c01dc3a199eead456ca53d788047efbd29e00671240e254a1feb47d3faa78",
    "sketch/libraries/Arduino_RouterBridge/src/bridge.h": "ba428a99a5bcedb22f887a94f813968a2b613498b6c3f625fd56ee4fd5a6e25b",
    "sketch/libraries/Arduino_RouterBridge/src/seriallink_transport.h": "3884e3104ca14c1787dc145b99facd910b602f5936e150f0711fe330e8d90fb2",
}


def transform(root, *, extended=False):
    """Transform a disposable, offline copy of the verified bench sketch in place."""
    root = Path(root)
    for path, sha256 in INPUTS.items():
        f = root / path
        if (
            f.is_symlink()
            or f.resolve().relative_to(root.resolve()).as_posix() != path
            or f.stat().st_nlink != 1
            or hashlib.sha256(f.read_bytes()).hexdigest() != sha256
        ):
            raise ValueError("different or shared diagnostic input " + path)

    st = root / (LIB + "seriallink_transport.h")
    bridge = root / (LIB + "bridge.h")
    header = root / "sketch/measured_seat_session.h"
    sketch = root / "sketch/sketch.ino"
    t = sub(
        st.read_text(),
        "uint32_t expectedSession, uint8_t* reason = nullptr) {",
        "uint32_t expectedSession, uint8_t* reason = nullptr, uint32_t* packet = nullptr) {",
    )
    t = sub(
        t,
        "        uint8_t result = 0;\n        if (!ready()",
        """        uint8_t result = 0;
        if(packet) {
            packet[0]=link.writable();packet[1]=len;
            packet[2]=uint32_t(link.maxPayload()) | (uint32_t(link.sendWindow())<<16);
        }
        if (!ready()""",
    )
    b = sub(
        bridge.read_text(),
        "uint8_t* reason = nullptr, const uint32_t* expected = nullptr) {",
        "uint8_t* reason = nullptr, const uint32_t* expected = nullptr, uint32_t* packet = nullptr) {",
    )
    b = sub(
        b,
        "packer.size(), session, reason);",
        "packer.size(), session, reason, packet);",
    )
    h = sub(
        header.read_text(),
        "static uint32_t readLocalResult(uint32_t i) {",
        H.read_text() + "\nstatic uint32_t readLocalResult(uint32_t i) {",
    )
    h = sub(
        h,
        "    if (!atomic_get(&detailFrozen) || k>=m2drops::Count) return 0;",
        """    if (!atomic_get(&detailFrozen)) return 0;
    if(k>=m2drops::Count) {
      const uint32_t j=k-m2drops::Count;
      return j<m2rt::Words ? m2rt::m[j] : 0;
    }""",
    )
    s = sketch.read_text()
    if (
        "cmd.mode == DISARM &&" not in s
        or "cmd.mode <= POSTURE_CYCLE" in s
        or "setTorqueEnable(true)" in s
    ):
        raise ValueError("not an idle probe")
    s = sub(
        s,
        "if (valid) { latest = cmd;",
        "if (valid) { ++m2rt::pendingCount; latest = cmd;",
    )
    s = sub(
        s,
        "    bool got = pending;",
        """    const uint32_t receivedBatch=m2rt::pendingCount;
    m2rt::pendingCount=0;
    bool got = pending;""",
    )
    s = sub(
        s,
        "      linkProbe.sample({s.seq,",
        "      m2rt::sample(receivedBatch,s.seq,got ? cmd.seq:0,got);\n      linkProbe.sample({s.seq,",
    )
    s = sub(
        s,
        "      if (closing) atomic_set(&detailFrozen,1);",
        "      m2rt::recording=bootReportSeq>=3000 && !closing;\n      if (closing) atomic_set(&detailFrozen,1);",
    )
    a = s.index('    bool accepted = Bridge.tryNotify("duck_state"')
    z = s.index("    if (!accepted) {", a)
    if s[a:z].count("Bridge.tryNotify") != 2:
        raise ValueError("unexpected main send path")
    send = SEND
    if extended:
        send, h = extend_reporting(send, h)
    s = s[:a] + send + s[z:]
    import re

    for i, chan in enumerate(CHANNELS[1:], 1):
        key = 'Bridge.tryNotify("duck_' + chan + '",'
        expr = re.escape(key) + r"([a-zA-Z]+),&reason(?:,&reportSession)?\)"
        s, n = re.subn(
            expr, lambda m, i=i, chan=chan: f'rtSend({i},"duck_{chan}",{m[1]})', s
        )
        if n != 1:
            raise ValueError(chan)
    if s.count("Bridge.tryNotify(") != 1 or s.count("rtSend(") != 13:
        raise ValueError("unaccounted channel")
    for f, body in ((sketch, s), (st, t), (bridge, b), (header, h)):
        f.write_text(body)
        f.chmod(0o644)


def adapt_controller(controller, *, extended=False):
    """Return a patched source string for the offline bench only."""
    if (
        hashlib.sha256(controller.encode()).hexdigest()
        != "d412940009de981a543f94773f2d39b338ea5a78224ee0a1179361ed0e7fc6a2"
    ):
        raise ValueError("unexpected controller input")
    controller = sub(
        controller,
        "            self._send_motion_locked(fb, command_mode, target)",
        """            timer=getattr(self,'_m2_idle_clock',None)
            if timer is not None and mode=='shadow' and command_mode==DISARM:
                timer.observe_step(fb,step_started,(finish-begin) if inferring else 0.0)
            else:
                self._send_motion_locked(fb, command_mode, target)""",
    )
    controller = sub(
        controller,
        "            self.feedback, self.rx_time = fb, now",
        """            self.feedback, self.rx_time = fb, now
            timer=getattr(self,'_m2_idle_clock',None)
            if timer is not None:timer.event.set()""",
    )
    if extended:
        controller = sub(
            controller,
            "posture_cpu = self.mode == 'posture_v1'",
            "posture_cpu = self.mode in ('posture_v1','shadow')",
        )
        controller = sub(
            controller,
            "        deadline = time.monotonic()\n        while not self.stop_event.is_set():",
            """        warm_ns = 0
        deadline = time.monotonic()
        while not self.stop_event.is_set():
            loop_ns = time.monotonic_ns()
            cpu_ns = time.thread_time_ns()
            timer = getattr(self, '_m2_idle_clock', None)
            if timer is not None:timer.last_compute = None""",
        )
        controller = sub(
            controller,
            "                        self._on_posture_cpu = posture_cpu",
            """                        self._on_posture_cpu = posture_cpu
                        if timer is not None:timer.affinity=sorted(os.sched_getaffinity(0))""",
        )
        controller = sub(
            controller,
            "                self.loop_missed += missed; deadline += missed*CONTROL_PERIOD",
            """                self.loop_missed += missed
                if timer is not None:
                    timer.late(self.feedback,missed,loop_ns-round((deadline-CONTROL_PERIOD)*1e9),
                               round(now*1e9)-loop_ns,time.thread_time_ns()-cpu_ns,
                               warm_ns,timer.last_compute)
                deadline += missed*CONTROL_PERIOD
                warm_ns=0""",
        )
        controller = sub(
            controller,
            "                if need_warm:",
            """                warm_ns=0
                if need_warm:
                    before_warm=time.monotonic_ns()""",
        )
        controller = sub(
            controller,
            "            self.stop_event.wait(max(0.0,deadline-time.monotonic()))",
            """                    warm_ns=time.monotonic_ns()-before_warm
            self.stop_event.wait(max(0.0,deadline-time.monotonic()))""",
        )
    return controller


def adapt_reader(adapter, *, extended=False):
    """Return a patched source string for the offline bench only."""
    if (
        hashlib.sha256(adapter.encode()).hexdigest()
        != "dc8a212e29ae630bebc4272272265e1a4022fe6040571f3376604f16f0d6a4dc"
    ):
        raise ValueError("unexpected reader input")
    adapter = sub(
        adapter,
        "    tape.attach(controller)",
        """    tape.attach(controller)
    clock=IdleClock(controller)
    clock.start()""",
    )
    adapter = sub(
        adapter,
        "            return _idle_watch(controller)",
        """            if clock.error or not clock.thread.is_alive():
                raise HTTPException(409,'idle clock stopped')
            return _idle_watch(controller)""",
    )
    adapter = sub(
        adapter,
        "            return read_snapshot(controller, drop_detail=True)",
        """            return read_snapshot(controller, drop_detail=True, retain_invalid_detail=True)
        if part == 'clock':
            return dict(timing=clock.stats(),words=rt_words(controller))""",
    )
    if extended:
        adapter = sub(
            adapter,
            "    clock=IdleClock(controller)\n    clock.start()",
            """    clock=IdleClock(controller, extended=True)
    if controller.feedback is not None or not gc.isenabled():
        raise RuntimeError("expected initial setup before bridge callbacks")
    collected_at=time.monotonic_ns()
    n=gc.collect(2)
    clock.boot_collect=[n,time.monotonic_ns()-collected_at,gc.get_threshold()]
    clock.start()""",
        )
    return adapter


def extend_reporting(s, h):
    """Only pair and boot_survey get a fourth attempt, timed from state start."""
    h = sub(h, "bool newer, bool same) {", "bool newer, bool same, bool bulk=false) {")
    h = sub(
        h,
        "reason==3 && attempts<3 && elapsed<2700;",
        "reason==3 && attempts<(bulk?4u:3u) && elapsed<(bulk?4200u:2700u);",
    )
    s = sub(
        s,
        "    auto rtSend=",
        """    const uint32_t rtFrameUs=micros();
    auto rtSend=""",
    )
    s = sub(
        s,
        "      unsigned attempts=0;",
        """      const bool bulk=channel==2 || channel==6;
      const uint32_t since=bulk?rtFrameUs:startUs;
      unsigned attempts=0;""",
    )
    s = sub(s, "attempts,micros()-startUs,", "attempts,micros()-since,")
    s = sub(
        s,
        "Bridge.getLinkTransport()->session()==reportSession)) break;",
        "Bridge.getLinkTransport()->session()==reportSession,bulk)) break;",
    )
    s = sub(
        s,
        "micros()-startUs>=(channel==0 ? 3400u:2700u)",
        "micros()-since>=(channel==0 ? 3400u:(bulk?4200u:2700u))",
    )
    return s, h
