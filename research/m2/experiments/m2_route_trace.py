"""Stage an offline-only DISARM build with one registration owner after boot."""

import argparse
from pathlib import Path

if __package__:
    from . import m2_readout_trace as readout
else:
    import m2_readout_trace as readout

replace = readout.replace
LIB = readout.LIB

# Reserve an id only after a complete enqueue. No other post-boot client
# calls are permitted in this pinned copy. Use the decoder's existing table.
DECODER = """
    template<class Send>
    uint8_t tryRegister(const MsgPack::str_t* name, uint32_t& id, Send send) {
        if (pending_id_list_size || response_queued()) return 5;
        MsgPack::Packer packer;
        packer.serialize(MsgPack::arr_size_t(REQUEST_SIZE), CALL_MSG, _msg_id);
        if (name) packer.serialize(MsgPack::str_t("$/register"),MsgPack::arr_size_t(1),*name);
        else packer.serialize(MsgPack::str_t("$/reset"),MsgPack::arr_size_t(0));
        const uint8_t result = send(packer);
        if (!result) {
            id = _msg_id++;
            set_pending_id(id);
        }
        return result;
    }
"""

MONITOR = """
    // This staged sketch installs every local callback before enabling the
    // one decoder owner. The report task still sends notifications as before.
    template<class F>
    bool installLocal(const MsgPack::str_t& name, F handler) {
        if (atomic_get(&installed) || !server->bind(name,handler)) return false;
        provided.push_back(name);
        return true;
    }

    bool startRoutes(m2route::Publish notifyState) {
        if (!notifyState || !link_transport || provided.size()!=m2route::Routes ||
                atomic_get(&installed)) return false;
        publishRoute = notifyState;
        atomic_set(&installed,1);
        return true;
    }

    uint8_t submitRoute(uint32_t sid, bool size, uint32_t index, uint32_t& id) {
        const auto send = [&](const MsgPack::Packer& packer) -> uint8_t {
            if (k_mutex_lock(&write_mutex,K_NO_WAIT) != 0) return 1;
            uint8_t reason=5;
            link_transport->tryWritePacket(reinterpret_cast<const uint8_t*>(packer.data()),
                packer.size(),sid,&reason,nullptr,nullptr,false,true);
            k_mutex_unlock(&write_mutex);
            return reason;
        };
        if (!size) return client->get_decoder()->tryRegister(
            index==m2route::Routes ? nullptr : &provided[index],id,send);
        MsgPack::Packer packer;
        packer.serialize(MsgPack::arr_size_t(NOTIFY_SIZE), NOTIFY_MSG,
                         MsgPack::str_t(SET_BUF_METHOD), MsgPack::arr_size_t(1),
                         BRIDGE_RPC_BUFFER_SIZE);
        return send(packer);
    }

    uint32_t routeClock() const { return k_uptime_get_32(); }
    uint32_t decodedSession() const { return seen_session; }

    void cancelRoute(uint32_t id) {
        // At most one outstanding request. A later response is discarded by
        // RPClite on decode because the old id is no longer pending.
        client->get_decoder()->drop_response();
        client->cancel(id);
    }

    int routeResult(uint32_t id) {
        RpcError err;
        bool ok=false;
        if (!client->get_decoder()->get_response(id,ok,err)) return 0;
        client->cancel(id);
        return ok && err.code==NO_ERR ? 1 : -1;
    }
"""

# Quarantine a late round even when the update thread is not scheduled.
# This is a diagnostic validity check only. The command age limit is unchanged.
PUBLISH = """
static void publishRoutes(uint32_t sid, bool ok, uint32_t now) {
  if (ok && Bridge.getLinkTransport()->session()==sid) {
    atomic_set(&registeredSession,sid);
    atomic_set(&routeCheckedMs,now);
    if (!atomic_get(&bridgeReady)) atomic_set(&bridgeReadyUs,micros());
    atomic_set(&bridgeStage,3);
    atomic_set(&bridgeReady,1);
    return;
  }
  atomic_inc(&bridgeFailures);
  if (atomic_get(&bridgeReady)) atomic_inc(&bridgeReconnects);
  atomic_clear(&bridgeReady);
  atomic_set(&bridgeStage,4);
  // The source hash and receiveCommand restrict this sketch to DISARM.
  // No callback or health probe is allowed to enable a motor.
}

"""


def stage(source, output):
    readout.stage(source, output)
    lib = output / LIB
    cycle = Path(__file__).with_name("m2_route_cycle.h")
    (lib / cycle.name).write_bytes(cycle.read_bytes())
    decoder = output / "libraries/Arduino_RPClite/src/decoder.h"
    mark = "    void drop_response() {"
    decoder.write_text(replace(decoder.read_text(), mark, DECODER + mark))
    transport = lib / "seriallink_transport.h"
    s = transport.read_text()
    # Never hold the decoder lock waiting on serial I/O. The cached bytes
    # already in the decoder may contain an entire independent notification.
    for start in ("size_t read(uint8_t* buffer, size_t size)", "bool available()"):
        mark = start + " override {\n        k_mutex_lock(&mutex, K_FOREVER);"
        s = replace(
            s,
            mark,
            start
            + " override {\n        if (k_mutex_lock(&mutex, K_NO_WAIT) != 0) return 0;",
        )
    s = replace(
        s,
        "    void begin(uint32_t baseBaud, uint32_t maxBaud) {",
        "    bool begin(uint32_t baseBaud, uint32_t maxBaud) {",
    )
    s = replace(
        s,
        "        tid = k_thread_create",
        "        if (!stack) return false;\n        tid = k_thread_create",
    )
    s = replace(
        s,
        '        k_thread_name_set(tid, "seriallink");',
        '        if (!tid) return false;\n        k_thread_name_set(tid, "seriallink");\n        return true;',
    )
    transport.write_text(s)
    bridge = lib / "bridge.h"
    s = replace(
        bridge.read_text(),
        '#include "m2_reply_slot.h"',
        '#include "m2_reply_slot.h"\n#include "m2_route_cycle.h"',
    )
    s = replace(
        s,
        "    m2reply::Slot pendingReply;",
        """    m2reply::Slot pendingReply;
    m2route::Cycle cycle;
    m2route::Publish publishRoute = nullptr;
    atomic_t installed = ATOMIC_INIT(0);""",
    )
    s = replace(
        s,
        "    void update() {",
        MONITOR
        + """
    void update() {
        if (!atomic_get(&installed)) { k_msleep(1); return; }""",
    )
    a = s.index("        // Lock read mutex", s.index("    void update() {"))
    b = s.index("        server->process_request(req);", a)
    s = (
        s[:a]
        + """        if (k_mutex_lock(&read_mutex, K_NO_WAIT) != 0) { k_msleep(1); return; }
        const uint32_t session = current_session();
        if (session != seen_session) { k_mutex_unlock(&read_mutex); return; }
        RPCRequest<BRIDGE_RPC_BUFFER_SIZE> req;
        const bool received = server->get_rpc(req);
        if (current_session() == session)
            cycle.step(*this, session, k_uptime_get_32(), publishRoute);
        k_mutex_unlock(&read_mutex);
        if (!received) { k_msleep(1); return; }
        if (current_session() != session) return;

"""
        + s[b:]
    )
    a = s.index("        if (req.type == CALL_MSG")
    b = s.index("    template<typename... Args>", a)
    s = (
        s[:a]
        + """        // All RPC replies in this DISARM-only copy share the one slot.
        if (req.type == CALL_MSG && pendingReply.offer(
                reinterpret_cast<const uint8_t*>(req.packer.data()),req.packer.size(),
                session,k_uptime_get_32())) service();
    }

"""
        + s[b:]
    )
    a = s.index("    // Handles a session reset")
    b = s.index("    friend class BridgeClassUpdater;", a)
    s = (
        s[:a]
        + """    void check_session() {
        if (current_session() == seen_session) return;
        drop_session_state();
        cycle.reset(seen_session,k_uptime_get_32(),publishRoute);
    }

    // The pinned sketch has no __safe__ routes. Keep exactly one reader.
    void update_safe() {}

"""
        + s[b:]
    )
    # Boot now returns local initialization only. No connected or healthy
    # state is published until the router reset and all nine replies succeed.
    s = replace(
        s,
        "    bool begin(unsigned long baud=0, BridgeProtocol protocol=BRIDGE_DEFAULT_PROTOCOL) {",
        """    // In this DISARM build, true means local initialization only.
    bool begin(unsigned long baud=0, BridgeProtocol protocol=BRIDGE_DEFAULT_PROTOCOL) {
        if (protocol != BridgeProtocol::Reliable) return false;""",
    )
    s = replace(
        s,
        "            link_transport->begin(BRIDGE_BASE_BAUD, baud);",
        """            if (!link_transport->begin(BRIDGE_BASE_BAUD, baud)) {
                k_mutex_unlock(&bridge_mutex);
                return false;
            }""",
    )
    s = replace(
        s,
        "        upd_tid = k_thread_create",
        "        if (!upd_stack_area) { k_mutex_unlock(&bridge_mutex); return false; }\n        upd_tid = k_thread_create",
    )
    a = s.index('        k_thread_name_set(upd_tid, "bridge");')
    b = s.index("    // The seriallink transport", a)
    s = (
        s[:a]
        + """        if (!upd_tid) { k_mutex_unlock(&bridge_mutex); return false; }
        k_thread_name_set(upd_tid, "bridge");
        started = true;
        k_mutex_unlock(&bridge_mutex);
        return true;
    }

"""
        + s[b:]
    )
    bridge.write_text(s)
    ino = output / "sketch.ino"
    s = ino.read_text()
    if (
        s.count('  provideRoute("') != 9
        or "Bridge.provide_safe" in s
        or "cmd.mode == DISARM &&" not in s
    ):
        raise ValueError("expected exactly nine unloaded handlers")
    s = replace(
        s,
        "static bool bridgeSessionReady() {",
        """static atomic_t routeCheckedMs = ATOMIC_INIT(0);
static bool bridgeSessionReady() {
  const uint32_t checked = uint32_t(atomic_get(&routeCheckedMs));""",
    )
    s = replace(
        s,
        "(uint32_t)atomic_get(&registeredSession);",
        """(uint32_t)atomic_get(&registeredSession) &&
      uint32_t(k_uptime_get_32()-checked) <
          m2route::RefreshMs + m2route::BudgetMs;""",
    )
    # An old notification cannot refresh a later session's diagnostic
    # heartbeat. This specific probe writes torque-off every tick regardless.
    s = replace(
        s,
        "  if (valid && cmd.mode != DISARM && !bridgeSessionReady()) valid = false;",
        """  const uint32_t origin = Bridge.decodedSession();
  if (origin != Bridge.getLinkTransport()->session()) {
    k_mutex_unlock(&commandMu);
    return;
  }""",
    )
    s = replace(
        s,
        "    writeRow->session=traceLink ? traceLink->session() : UINT32_MAX;",
        "    writeRow->session=traceLink ? origin : UINT32_MAX;",
    )
    s = replace(
        s,
        "static bool pending = false;",
        "static bool pending = false;\nstatic uint32_t commandSession = UINT32_MAX;",
    )
    s = replace(
        s,
        "++m2rt::pendingCount; latest = cmd;",
        "++m2rt::pendingCount; commandSession = origin; latest = cmd;",
    )
    s = replace(
        s,
        "    bool got = pending;",
        """    bool got = pending && commandSession == Bridge.getLinkTransport()->session();
    if (!got) pending = false;""",
    )
    if s.count("    setTorqueEnable(false);") < 1 or "setTorqueEnable(true)" in s:
        raise ValueError("unloaded path changed")
    s = (
        s[: s.index("// Reassert the MCU routes")]
        + PUBLISH
        + s[s.index("static void bridgeTask(") :]
    )
    s = replace(s, "  auto *link = Bridge.getLinkTransport();\n", "")
    s = replace(
        s,
        "while (!Bridge.provide(name, handler))",
        "while (!Bridge.installLocal(name, handler))",
    )
    s = (
        s[: s.index("  // RouterBridge owns UART")]
        + """  if (!Bridge.startRoutes(publishRoutes)) atomic_inc(&bridgeFailures);
}

"""
        + s[s.index("void setup() {") :]
    )
    if "Bridge.call(" in s or "Bridge.provide(" in s:
        raise ValueError("unexpected concurrent caller")
    s = replace(
        s,
        "  Bridge.begin(BRIDGE_MAX_BAUD, BridgeProtocol::Reliable);",
        """  if (!Bridge.begin(BRIDGE_MAX_BAUD, BridgeProtocol::Reliable)) {
    atomic_inc(&bridgeFailures);
    atomic_set(&bridgeStage,4);
    return;
  }""",
    )
    ino.write_text(s)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    stage(args.source, args.output)
