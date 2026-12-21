// Native fixture only. Run before pulse() can replace source_ or service()
// can refresh heartbeatUs_. Completed sessions retain the gain rollback path.
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO)
#error Offline only
#endif
unsigned renewalFault(uint32_t now, bool packet, uint32_t seq,
                      uint32_t previous, uint32_t source) const {
  if (!postureMode_ || complete_ || latched_) return 0;
  if (now - heartbeatUs_ >= 75000u) return 3;
  if (now - source_ >= 75000u) return 10;
  if (!packet) return 0;
  if (seq - previous != 1u) return 9;
  if (now - source >= 75000u) return 10;
  if (int32_t(source - source_) <= 0) return 12;
  return 0; // Original incoming freshness and health checks still apply.
}
