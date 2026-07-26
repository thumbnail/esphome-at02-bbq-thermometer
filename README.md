# ESPHome ↔ AT02 BBQ thermometer

Bring a cheap generic **AT02** Bluetooth BBQ thermometer (4 meat probes + a dome/ambient
sensor, sold under many no-name brands) into **Home Assistant** via an ESP32 running
[ESPHome](https://esphome.io) — no cloud, no phone app required.

The AT02's BLE protocol is proprietary and undocumented; it was reverse-engineered from
iOS BLE captures of the vendor app. The full decode is in
[`AT02_protocol.md`](AT02_protocol.md), with the raw evidence under [`captures/`](captures/).

## Features

Each probe and the dome show up in HA as their own device:

- **Temperatures** for 4 probes + dome, with per-probe **connected** status
- **Peak target** and **min/max range** alarms per probe/dome (the range mode the smoker
  presets use)
- **Meat type / preset** select per probe (pushed to the device so the vendor app agrees)
- **Countdown timers** per probe — ESPHome owns the countdown and reports `m:ss` to HA;
  the dome still sounds its own buzzer at zero
- **Battery** of the dome (base unit)
- **"Target reached"** alarm computed locally, plus a **Reset alarm** button per device
  that silences the buzzer and clears just that target (preserving meat type & a running timer)

## Hardware model

- **Dongle** = the ESP32 itself — a always-on BLE↔WiFi bridge.
- **Dome** = the AT02 base unit: screen, battery, ambient sensor, and the 4 probe jacks.
  It is the BLE peer, so "dome connected" = the Bluetooth link is up.
- **Probes** = passive, no battery; present only when plugged into a connected dome.

## Setup

1. **ESPHome 2025.7+** is required (uses sub-devices).
2. Put `barbecue.yaml`, `bbq_helpers.h`, and your `secrets.yaml` **in the same ESPHome
   config directory** — the `includes:` for the header is relative to the YAML.
3. Copy `secrets.yaml.example` → `secrets.yaml` and fill it in (WiFi, API key, OTA/AP
   passwords, and your dongle's `at02_mac`).
4. Flash it (ESPHome dashboard → Install, or `esphome run barbecue.yaml`). The first
   compile pulls the toolchain and takes a few minutes.

Find your dongle's MAC with an ESPHome BLE scan or an app like nRF Connect / LightBlue.

## Repo layout

```
barbecue.yaml         the ESPHome config
bbq_helpers.h         C++ frame/checksum builders (build_a3 / build_a3_range / build_a7 / ...)
secrets.yaml.example  template for your secrets.yaml
AT02_protocol.md      the reverse-engineered protocol spec
tools/
  decode_btsnoop.py   turn a raw btsnoop capture into a filtered, decoded, shareable dump
  at02_bruteforce.py  a bleak-based BLE explorer for poking the dongle directly
captures/             filtered decodes of the app<->dongle traffic used to decode the protocol
```

## Protocol in one paragraph

Frames are `55 AA 00 <len> <cmd> <payload...> <checksum>`, checksum = XOR of every
preceding byte (header included). Commands go to characteristic `cee1`; temperature
notifications (`A1`, 7 big-endian ÷10 channels, `FFFF` = disconnected) arrive on `cee2`.
`A3` sets a probe's alarm (sub `01` peak, `00` range, `02` clear, `03` meat/preset),
index `0` = dome and `1`–`4` = probes. `A7` is a per-probe countdown timer. Battery rides
in the `A0` handshake reply. Full details and confidence levels in
[`AT02_protocol.md`](AT02_protocol.md).

## Status / caveats

- Temperatures, targets (peak + range), meat presets, timers, battery, per-device reset:
  working and verified against captures.
- Meat/preset codes `1`–`3` are confirmed; `4`–`15` follow the vendor app's list order.
- `A5 05` is the best-guess **alarm acknowledge/silence** frame (the only command the app
  sent when the buzzer stopped). Confirmed to silence on your unit? PRs welcome.

## Contributing

Different AT02 firmware/rebrands may vary. If yours behaves differently, capture the app
traffic (iOS: PacketLogger; Android: HCI snoop log), run it through
`tools/decode_btsnoop.py`, and open an issue/PR with the dump.

## License

No license yet — add one (e.g. MIT) before publishing if you want others to reuse it.
