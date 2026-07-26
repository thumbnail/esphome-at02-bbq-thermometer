#pragma once
#include <vector>
#include <cstdint>
#include <cmath>

// ---------------------------------------------------------------------------
// AT02 "A3" command builders (set target / range / meat metadata).
//
// Frame:  55 AA 00 <len> A3 <probe> <sub> <4 data bytes> <checksum>
//   probe    : 1-BASED probe index (1..6).  (confirmed from app capture)
//   checksum : XOR of every preceding byte, INCLUDING the 55 AA header.
//   commands are written to the cee1 command characteristic.
//
// All three builders below reproduce real app frames from the BLE capture
// byte-for-byte (checksum included).
// ---------------------------------------------------------------------------

inline std::vector<uint8_t> _at02_finish(std::vector<uint8_t> f) {
  uint8_t ck = 0;
  for (uint8_t b : f) ck ^= b;
  f.push_back(ck);
  return f;
}

// PEAK target (sub 0x01): alarm when the probe reaches target_c.
//   e.g. build_a3(4, 300.0) -> 55 AA 00 07 A3 04 01 0B B8 00 00 ED
// target is 16-bit big-endian x10. target_c <= 0 sends the CLEAR frame (sub 0x02),
//   e.g. build_a3(1, 0) -> 55 AA 00 07 A3 01 02 00 00 00 00 58  (cancel probe's alarm)
inline std::vector<uint8_t> build_a3(uint8_t probe, float target_c) {
  if (target_c <= 0.0f)
    return _at02_finish({0x55, 0xAA, 0x00, 0x07, 0xA3, probe, 0x02, 0x00, 0x00, 0x00, 0x00});
  int t = (int) lroundf(target_c * 10.0f);
  return _at02_finish({0x55, 0xAA, 0x00, 0x07, 0xA3, probe, 0x01,
                       (uint8_t)((t >> 8) & 0xFF), (uint8_t)(t & 0xFF), 0x00, 0x00});
}

// TIMER (A7): device-side countdown for a probe. seconds 0 stops it.
//   e.g. build_a7(1, 600) -> 55 AA 00 05 A7 01 01 02 58 07   (10 min)
//        build_a7(1, 0)   -> 55 AA 00 05 A7 01 00 00 00 ..   (stop)
// The device beeps on expiry; there is no remaining-time readback.
inline std::vector<uint8_t> build_a7(uint8_t probe, uint32_t seconds) {
  uint8_t on = seconds > 0 ? 0x01 : 0x00;
  return _at02_finish({0x55, 0xAA, 0x00, 0x05, 0xA7, probe, on,
                       (uint8_t)((seconds >> 8) & 0xFF), (uint8_t)(seconds & 0xFF)});
}

// RANGE target (sub 0x00): alarm outside [min_c, max_c].
//   e.g. build_a3_range(1, 102.0, 110.0) -> 55 AA 00 07 A3 01 00 03 FC 04 4C ED
inline std::vector<uint8_t> build_a3_range(uint8_t probe, float min_c, float max_c) {
  int lo = (int) lroundf(min_c * 10.0f);
  int hi = (int) lroundf(max_c * 10.0f);
  return _at02_finish({0x55, 0xAA, 0x00, 0x07, 0xA3, probe, 0x00,
                       (uint8_t)((lo >> 8) & 0xFF), (uint8_t)(lo & 0xFF),
                       (uint8_t)((hi >> 8) & 0xFF), (uint8_t)(hi & 0xFF)});
}

// Combined alarm builder used by the Target (high) + Target-min numbers:
//   high_c <= 0         -> clear the alarm      (sub 02)
//   min_c  <= 0         -> peak alarm at high_c (sub 01)
//   otherwise           -> range [min_c, high_c] (sub 00)
inline std::vector<uint8_t> build_a3_alarm(uint8_t probe, float high_c, float min_c) {
  if (high_c <= 0.0f) return build_a3(probe, 0.0f);       // clear
  if (min_c  <= 0.0f) return build_a3(probe, high_c);     // peak
  return build_a3_range(probe, min_c, high_c);            // range
}

// Local "alarm condition" used for the Target-reached sensor: too hot (>= high)
// or, in range mode, too cold (<= min). Mirrors what the device alarms on.
inline bool alarm_reached(float high_c, float min_c, float c) {
  if (high_c <= 0.0f) return false;
  if (c >= high_c) return true;
  if (min_c > 0.0f && c <= min_c) return true;
  return false;
}

// META (sub 0x03): meat type + doneness. Cosmetic — makes the phone app show
// the same meat/doneness. meat codes = the select's option index:
//   0 none · 1 beef · 2 veal · 3 lamb · 4 pork · 5 turkey · 6 chicken · 7 sausage
//   8 fish · 9-11 bbq/cold/hot smoker · 12-14 marker A/B/C
// (1-3 confirmed; 4-14 inferred from the app's list order — the capture's max was 14.)
//   e.g. build_a3_meta(4, 2, 4) -> 55 AA 00 07 A3 04 03 00 02 00 04 5A
inline std::vector<uint8_t> build_a3_meta(uint8_t probe, uint8_t meat, uint8_t doneness) {
  return _at02_finish({0x55, 0xAA, 0x00, 0x07, 0xA3, probe, 0x03,
                       0x00, meat, 0x00, doneness});
}
