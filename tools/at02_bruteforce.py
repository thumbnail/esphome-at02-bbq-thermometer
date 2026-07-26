#!/usr/bin/env python3
"""
AT02 BBQ thermometer — BLE brute-force / protocol explorer.

Goal: empirically decode the `A3` command (set target / clear alarm) — specifically
  (1) which byte is the per-probe index,
  (2) whether/where the target temperature is encoded,
  (3) which notify byte reflects the "alarm fired" state.

STRATEGY
  Connect a probe, note its current temperature, then send a candidate A3 frame with a
  target *below* the current reading. If the frame is valid the device's high-alarm should
  fire immediately -> you hear a beep AND/OR a byte in the notify frame flips. The tool
  auto-highlights any changed bytes, so you get feedback without heating anything.

PREREQS
  - pip install bleak
  - Power OFF / un-flash the ESPHome `barbecue` node first (BLE = one central at a time).
  - macOS will prompt for Bluetooth permission for your terminal the first time.

USAGE
  python3 at02_bruteforce.py                 # scan + connect to the dongle by cee0 service
  python3 at02_bruteforce.py --address XXXX  # skip scan, use a known CoreBluetooth UUID / MAC

Everything is logged with timestamps to at02_capture.log — share that with me to finish decoding.
"""

import argparse
import asyncio
import sys
import time

from bleak import BleakClient, BleakScanner

SVC   = "0000cee0-0000-1000-8000-00805f9b34fb"
CMD   = "0000cee1-0000-1000-8000-00805f9b34fb"   # setup commands (A0/A1/A8)
DATA  = "0000cee2-0000-1000-8000-00805f9b34fb"   # temperature notify + A3 writes

LOGFILE = "at02_capture.log"

# handshake + enable-channel frames, copied verbatim from the working ESPHome config
HANDSHAKE = [
    bytes([0x55, 0xAA, 0x00, 0x02, 0xA0, 0x00, 0x00, 0x5C]),
    bytes([0x55, 0xAA, 0x00, 0x02, 0xA1, 0x00, 0x5C]),
    bytes([0x55, 0xAA, 0x00, 0x03, 0xA8, 0x00, 0x00, 0x54]),
    bytes([0x55, 0xAA, 0x00, 0x03, 0xA8, 0x01, 0x00, 0x55]),
    bytes([0x55, 0xAA, 0x00, 0x03, 0xA8, 0x02, 0x00, 0x56]),
    bytes([0x55, 0xAA, 0x00, 0x03, 0xA8, 0x03, 0x00, 0x57]),
    bytes([0x55, 0xAA, 0x00, 0x03, 0xA8, 0x04, 0x00, 0x50]),
]

# -------------------------------------------------------------------- helpers

def xor_ck(data: bytes) -> int:
    ck = 0
    for b in data:
        ck ^= b
    return ck


def with_ck(data: bytes) -> bytes:
    """Append the XOR-of-all-preceding-bytes (incl. 55 AA header) checksum."""
    return bytes(data) + bytes([xor_ck(data)])


def hexs(data: bytes) -> str:
    return " ".join(f"{b:02X}" for b in data)


def build_a3(probe: int, target_c: float, mode: int = 0x02, layout: str = "be78") -> bytes:
    """Candidate A3 builder. `layout` lets us try where/how the target sits.

      55 AA 00 07 A3 <probe> <mode> <b0 b1 b2 b3> CK

    layouts (b0..b3 payload after the mode byte):
      be78 : [t_hi, t_lo, 00, 00]   target big-endian at pos 0-1   (default / matches readings)
      le78 : [t_lo, t_hi, 00, 00]   target little-endian at pos 0-1
      be89 : [00, t_hi, t_lo, 00]   target big-endian at pos 1-2
    """
    t = max(0, round(target_c * 10))
    hi, lo = (t >> 8) & 0xFF, t & 0xFF
    if layout == "be78":
        payload = [hi, lo, 0x00, 0x00]
    elif layout == "le78":
        payload = [lo, hi, 0x00, 0x00]
    elif layout == "be89":
        payload = [0x00, hi, lo, 0x00]
    else:
        raise ValueError(f"unknown layout {layout}")
    return with_ck(bytes([0x55, 0xAA, 0x00, 0x07, 0xA3, probe & 0xFF, mode] + payload))


def log(line: str, echo: bool = True):
    stamp = time.strftime("%H:%M:%S")
    with open(LOGFILE, "a") as f:
        f.write(f"{stamp} {line}\n")
    if echo:
        print(f"{stamp} {line}")


def parse_temps(x: bytes):
    """Return the 5 temps using the offsets from the ESPHome config, if frame is long enough."""
    if len(x) < 19:
        return None
    def t(hi, lo):
        v = (x[hi] << 8) | x[lo]
        return None if v == 0xFFFF else v / 10.0
    return {
        "p1": t(5, 6), "p2": t(7, 8), "p3": t(9, 10),
        "p4": t(11, 12), "dome": t(17, 18),
    }

# -------------------------------------------------------------------- BLE glue

class Explorer:
    def __init__(self, client: BleakClient):
        self.client = client
        self.prev = None

    def on_notify(self, _sender, data: bytearray):
        data = bytes(data)
        changed = ""
        if self.prev is not None and len(self.prev) == len(data):
            diff = [i for i in range(len(data)) if data[i] != self.prev[i]]
            if diff:
                changed = "  <-- changed idx: " + ",".join(str(i) for i in diff)
        self.prev = data
        temps = parse_temps(data)
        tstr = ""
        if temps:
            tstr = "  " + " ".join(
                f"{k}={'--' if v is None else v}" for k, v in temps.items()
            )
        log(f"NOTIFY [{len(data):2d}] {hexs(data)}{tstr}{changed}")

    async def write(self, char: str, data: bytes, label: str = ""):
        """Write, trying without-response first, then with-response."""
        log(f"WRITE  ->{char[4:8]} {hexs(data)}  {label}")
        for response in (False, True):
            try:
                await self.client.write_gatt_char(char, data, response=response)
                return True
            except Exception as e:  # noqa: BLE001
                last = e
        log(f"  ! write failed: {last}")
        return False

    async def handshake(self):
        for frame in HANDSHAKE:
            await self.write(CMD, frame, "handshake/enable")
            await asyncio.sleep(0.2)
        await self.client.start_notify(DATA, self.on_notify)
        log("subscribed to notifications on cee2")

# -------------------------------------------------------------------- commands

HELP = """
commands:
  set <probe> <temp> [mode] [layout]   send A3 target (default mode 02, layout be78)
                                       layouts: be78 le78 be89
  pscan <temp> [mode] [layout]         send `set` to probe index 0..5 (3s apart) to find
                                       which index maps to your connected probe
  clear [probe]                        clear alarm (all-zero A3); no arg = clear 0..3
  raw <hex...>                         send raw bytes + auto XOR checksum appended
                                       e.g.  raw 55 AA 00 07 A3 01 02 02 BC 00 00
  rawnc <hex...>                       send raw bytes EXACTLY as typed (no checksum added)
  note <text>                          write a marker line into the log
  temps                                print the last parsed temperatures
  help                                 this
  q                                    quit
"""


async def repl(ex: Explorer):
    loop = asyncio.get_event_loop()
    print(HELP)
    print("Tip: set a target a few degrees BELOW the probe's current temp to trigger the alarm now.\n")
    while True:
        try:
            line = await loop.run_in_executor(None, sys.stdin.readline)
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            break
        parts = line.split()
        if not parts:
            continue
        cmd = parts[0].lower()
        try:
            if cmd in ("q", "quit", "exit"):
                break
            elif cmd == "help":
                print(HELP)
            elif cmd == "note":
                log("NOTE  " + " ".join(parts[1:]))
            elif cmd == "temps":
                print(parse_temps(ex.prev) if ex.prev else "no frame yet")
            elif cmd == "set":
                probe = int(parts[1]); temp = float(parts[2])
                mode = int(parts[3], 0) if len(parts) > 3 else 0x02
                layout = parts[4] if len(parts) > 4 else "be78"
                await ex.write(DATA, build_a3(probe, temp, mode, layout),
                               f"set probe={probe} target={temp} mode={mode:#04x} layout={layout}")
            elif cmd == "pscan":
                temp = float(parts[1])
                mode = int(parts[2], 0) if len(parts) > 2 else 0x02
                layout = parts[3] if len(parts) > 3 else "be78"
                for p in range(6):
                    log(f"NOTE  pscan -> probe index {p}")
                    await ex.write(DATA, build_a3(p, temp, mode, layout), f"pscan probe={p}")
                    await asyncio.sleep(3.0)
            elif cmd == "clear":
                probes = [int(parts[1])] if len(parts) > 1 else [0, 1, 2, 3]
                for p in probes:
                    await ex.write(DATA, build_a3(p, 0), f"clear probe={p}")
                    await asyncio.sleep(0.3)
            elif cmd == "raw":
                data = with_ck(bytes(int(b, 16) for b in parts[1:]))
                await ex.write(DATA, data, "raw+ck")
            elif cmd == "rawnc":
                data = bytes(int(b, 16) for b in parts[1:])
                await ex.write(DATA, data, "raw-nochecksum")
            else:
                print("? unknown command; type 'help'")
        except Exception as e:  # noqa: BLE001
            print(f"error: {e}")


async def find_address():
    print(f"scanning for a device advertising service {SVC[:8]}... (5s)")
    devices = await BleakScanner.discover(timeout=5.0, return_adv=True)
    for addr, (dev, adv) in devices.items():
        uuids = [u.lower() for u in (adv.service_uuids or [])]
        if SVC.lower() in uuids or (dev.name and "at02" in dev.name.lower()):
            print(f"  found: {dev.name or '?'}  [{addr}]  rssi={adv.rssi}")
            return addr
    print("  no dongle found. Devices seen:")
    for addr, (dev, adv) in devices.items():
        print(f"    {dev.name or '?':20s} [{addr}] uuids={adv.service_uuids}")
    return None


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--address", help="CoreBluetooth UUID (macOS) or MAC to connect to")
    args = ap.parse_args()

    address = args.address or await find_address()
    if not address:
        print("Nothing to connect to. Is the ESP32 barbecue node powered off?")
        return

    log(f"==== session start, connecting to {address} ====")
    async with BleakClient(address) as client:
        log(f"connected: {client.is_connected}")
        ex = Explorer(client)
        await ex.handshake()
        await repl(ex)
    log("==== session end ====")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
