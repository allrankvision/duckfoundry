"""Optional staged v4 instrumentation for the UNO Q state report task only."""
from m2_status_survey import replace

# Codes 1,2,3 certify that no byte was handed to the link. A short write or
# session change must never cause an automatic retransmission.
WRITE = """        if (k_mutex_lock(&mutex, K_MSEC(1)) != 0) {
            if (reason) *reason = 2;
            return false;
        }
        uint8_t result = 0;
        if (!ready() || session() != expectedSession) result = 4;
        else if (link.writable() < len) result = 3;
        else if (link.write(data, len) != len) result = 5;
        k_mutex_unlock(&mutex);
        if (reason) *reason = result;
        return result == 0;"""

REPORT = """    uint8_t reason = 0;
    const uint32_t reportSession = Bridge.getLinkTransport()->session();
    bool accepted = Bridge.tryNotify("duck_state", bytes, &reason);
    if (!accepted && reason >= 1 && reason <= 5) ++delivery.failures[reason - 1];
    if (!accepted && !poweredSnapshot && reason >= 1 && reason <= 3 &&
        !k_sem_count_get(&reportReady) && bridgeSessionReady() &&
        Bridge.getLinkTransport()->session() == reportSession) {
      // One extra attempt only when the first call did not write anything.
      // Pin the expected session across serialization and both lock acquisitions.
      // The serial link polls for acknowledgments every millisecond.
      // Only the unpowered report thread waits. Recheck freshness after yielding.
      if (reason == 3) k_msleep(1);
      if (!k_sem_count_get(&reportReady) && bridgeSessionReady() &&
          Bridge.getLinkTransport()->session() == reportSession) {
        ++delivery.attempted;
        accepted = Bridge.tryNotify("duck_state", bytes, &reason, &reportSession);
        if (accepted) ++delivery.recovered;
      }
    }
    if (!accepted) {"""


def stage(sketch, host=None):
    if host:
        replace(host, [('len(raw) in (184, 200)', 'len(raw) in (184, 200, 228)')])
        return
    src = sketch/'libraries/Arduino_RouterBridge/src'
    replace(src/'seriallink_transport.h', [
        ('bool tryWritePacket(const uint8_t* data, size_t len, uint32_t expectedSession) {',
         'bool tryWritePacket(const uint8_t* data, size_t len, uint32_t expectedSession, uint8_t* reason = nullptr) {'),
        ('''        if (k_mutex_lock(&mutex, K_MSEC(1)) != 0) return false;
        const bool sent = ready() && session() == expectedSession && link.writable() >= len &&
                          link.write(data, len) == len;
        k_mutex_unlock(&mutex);
        return sent;''',WRITE)])
    replace(src/'bridge.h',[
        ('''    bool tryNotify(const MsgPack::str_t& method, const MsgPack::bin_t<uint8_t>& bytes) {
        const uint32_t session = link_transport->session();''',
         '''    bool tryNotify(const MsgPack::str_t& method, const MsgPack::bin_t<uint8_t>& bytes,
                   uint8_t* reason = nullptr, const uint32_t* expected = nullptr) {
        const uint32_t session = expected ? *expected : link_transport->session();'''),
        ('if (k_mutex_lock(&write_mutex, K_MSEC(1)) != 0) return false;',
         'if (k_mutex_lock(&write_mutex, K_MSEC(1)) != 0) { if (reason) *reason = 1; return false; }'),
        ('packer.data()), packer.size(), session);','packer.data()), packer.size(), session, reason);')])
    replace(sketch/'sketch.ino',[
        ('uint32_t skipped, offline, rejected, lastRejected;',
         'uint32_t skipped, offline, rejected, lastRejected, failures[5], attempted, recovered;'),
        ('sizeof(StateDelivery) == 16','sizeof(StateDelivery) == 44'),
        ('    if (!Bridge.tryNotify("duck_state", bytes)) {',REPORT),
        ('[offsetof(StatusSurvey, version)] = 3;', '[offsetof(StatusSurvey, version)] = 4;')])
