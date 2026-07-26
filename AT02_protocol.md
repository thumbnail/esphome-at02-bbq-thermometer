# AT02 BBQ thermometer — BLE protocol

Decoded from live iOS PacketLogger captures of the vendor app talking to the dongle — the filtered
decodes are under [`captures/`](captures/). Ground-truth actions in the first capture: veal→300 °C on
probe 4, then beef on probe 4, then lamb→54 °C on probe 1.

Builds on the initial discovery/validation of the hex frames in the Home Assistant community thread
[BBQ grill thermometer AT-02](https://community.home-assistant.io/t/bbq-grill-thermometer-at-02/584078).

## BLE layout
- Service: `0000cee0-0000-1000-8000-00805f9b34fb`
- `cee1` (value handle `0x000C`): **write** — the app sends **all** commands here (A3/A5/A6/A7)
- `cee2` (value handle `0x000F`): **notify** — temperature frames + command acks arrive here

> Correction from earlier guesses: the app writes A3 to **cee1**, not cee2. The original config's
> clear-alarm-to-cee2 was the odd one out.

## Frame format (CONFIRMED)
```
55 AA 00 LL CMD <payload...> CK
```
- `55 AA` header, `00` constant, `LL` = length of `CMD+payload`, `CMD` command byte.
- `CK` = **XOR of every preceding byte, including the `55 AA` header.**

## Notify: temperature frame `A1` (CONFIRMED)
Always 20 bytes, e.g. `55 AA 00 0F A1 <ch0..ch6> CK` — **7 temperature channels**, 16-bit
big-endian, ÷10, `FFFF` = disconnected.
```
idx:  5 6 | 7 8 | 9 10 | 11 12 | 13 14 | 15 16 | 17 18 | 19
     ch0  | ch1 | ch2  | ch3   | ch4   | ch5   | ch6   | CK
     probe1 probe2 probe3 probe4 (p5)   (p6)    dome
```
- probe1-4 = ch0-3 (matches the app's 1-based probe index → channel).
- ch4/ch5 (bytes 13-16) = unused probe channels 5/6 → the old "mystery bytes", just `FFFF`.
- dome = ch6 (bytes 17-18). *Dome channel not independently confirmed (dome wasn't connected in the
  capture) but consistent with the original config.*
- Acks (`A3/A5/A6…`, len < 20) also arrive on this characteristic — parsers must check `CMD == A1`.

## Commands (app → dongle, on cee1) — CONFIRMED
### `A3` = set target / metadata. Index: `00`=dome, `01`-`04`=probe1-4 (dome takes target/range but no meat).
Sub-command is the byte after the probe index:

| sub | meaning | frame (payload = 4 bytes) | example from capture |
|---|---|---|---|
| `01` | **peak target** | `A3 <p> 01 <tgt_hi tgt_lo> 00 00` | `A3 04 01 0B B8 00 00 ED` = probe4 → 300.0 °C |
| `00` | **range alarm** | `A3 <p> 00 <min_hi min_lo> <max_hi max_lo>` | `A3 01 00 03 FC 04 4C ED` = probe1 → 102.0–110.0 |
| `03` | **meat + doneness** (cosmetic) | `A3 <p> 03 00 <meat> 00 <done>` | `A3 04 03 00 02 00 04 5A` = probe4 veal |

Setting a target in the app sends **two** writes: the target (sub 00/01) **and** the meta (sub 03).
The target alone is enough to arm the device alarm; meta is just what the app displays.

Meat codes (1-8 through fish are verified; 9-15 follow the app's list order):
`0 none · 1 beef · 2 veal · 3 lamb · 4 pork · 5 turkey · 6 chicken · 7 sausage · 8 fish ·
9 hamburger · 10 bbq smoker · 11 cold smoker · 12 hot smoker · 13 mark A · 14 mark B · 15 mark C`.
Doneness byte (rare / medium-rare / medium / well…) seen 0-6; exact map not pinned down (not needed).

### Other commands (seen once each at connect; not needed for our use)
- `A6 FF 05` — config (unit / display?). Ack `A6 01`.
- `A7 04 00 00 00` — config (probe count?). Ack `A7 01`.
- `A5 05` (app) → `A5 <x> <y>` (dongle) — a status/poll query. Ack `A5 01`.
- Acks: dongle replies `55 AA 00 02 A3 01 5F` after each A3 (status 01 = OK).

### Clear target (CONFIRMED, from AT02.4.log)
`A3 <idx> 02 00 00 00 00` cancels that sensor's target/config. Seen as `A3 01 02 …` when the app reset
probe 1 while changing its timer. The original config's `A3 00 02 …` was the same command for the
**dome** (idx 0). Note: on the device this resets the whole probe (target + meat + timer), so it is
NOT used to silence a ringing alarm — see below.

## Battery — DECODED (from AT02.2.log)
Battery is in the **`A0` handshake reply**:
```
app -> dongle : 55 AA 00 03 A0 00 00 5C          (A0 query; note length 03)
dongle -> app : 55 AA 00 08 A0 47 00 0B 00 C0 05 01 DF
                            ^^ battery = byte[5] = 0x47 = 71%   (rest: fw/model id, TBD)
```
The device only reports battery *in response to* this query, so the config re-sends `A0` every 5 min
and parses `byte[5]` of the reply in the notify handler.

## Alarm-fired / dismiss (from AT02.5 + AT02.6.log)
The dome beeps audibly on alarm, but sends **no distinct/repeating BLE frame** while ringing — over
8 s past target it kept streaming only normal `A1` temp frames. So detection is done client-side by
comparing temp to target (the config's local `target reached` binary_sensor).
Note: `55 AA 00 02 A3 01 <ck>` is byte-identical to the device's *ack* to an A3 command, so a repeating
`A3 01` in a raw log is acks, not an alarm frame.

**Dismiss/silence: `55 AA 00 02 A5 05 5D` (CONFIRMED).** It's the only command the app sends when the
buzzer stops, and it was verified to silence **both** a temperature alarm and a timer alarm. The
per-device "Reset alarm" button sends it (then clears that probe's target). Non-destructive — it mutes
the buzzer without touching targets, meat, or timers.

## Timer — DECODED (from AT02.4.log)
Per-probe device-side countdown: `A7 <probe> <on> <seconds_be16>`.
```
10 min : 55 AA 00 05 A7 01 01 02 58 07   (0x0258 = 600 s)
 1 min : 55 AA 00 05 A7 01 01 00 3C 61   (0x003C =  60 s)
 stop  : 55 AA 00 05 A7 <probe> 00 00 00 CK
```
The device beeps on expiry; **no remaining-time readback** (the app shows only an icon, no countdown).
So HA can start/stop but not display the remaining time.
(Unexplained: the connect-time `A7 04 00 00 00` — byte[5]=04. Treated as init; byte[5]=probe elsewhere.)

## Status in the ESPHome config
- ✅ Temperatures (probe1-4 + dome), connected flags, local "target reached".
- ✅ Peak target per probe → real app frame (`build_a3`, cee1, 1-based). RANGE + META builders also
  in `bbq_helpers.h` (`build_a3_range`, `build_a3_meta`); meat-type select pushes META.
- ✅ Battery (A0 reply, refreshed every 5 min).
- ✅ Alarm-fired: computed locally (confirmed the device has no readback flag).
- ✅ Per-probe clear (A3 sub 02) — target number set to 0 sends it; Clear button clears all.
- ✅ Per-probe timer (A7) — Timer number per probe (minutes; 0 stops) sends A7 so the dome beeps at 0.
  ESPHome owns the countdown (internal per-probe seconds global, 1s tick) and reports m:ss to HA via a
  "Timer remaining" text sensor per probe. "Reset alarm" re-arms a running timer after the sub-02 clear.
- ✅ Dome alarm — dome takes the same peak/range target (A3 index 0); no meat type.
- Everything the app does is now decoded. Remaining bytes in the A0 reply (fw/model) are unused.
