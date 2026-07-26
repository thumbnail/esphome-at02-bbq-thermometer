#!/usr/bin/env python3
"""
Decode an iOS/Android btsnoop BLE capture down to just the AT02 protocol traffic.

It extracts only the ATT payloads that start with the AT02 header (55 AA) on the
cee1/cee2 characteristics, in time order, with the app's commands decoded and the
repeating temperature frames collapsed. Nothing else from the HCI log (device
addresses, other peripherals, pairing, etc.) is emitted — so the output is safe
to publish.

Usage:
  python3 decode_btsnoop.py capture.log            # print to stdout
  python3 decode_btsnoop.py capture.log out.txt    # write to a file
"""

import struct
import sys


def load_att_pdus(path):
    data = open(path, "rb").read()
    assert data[:8] == b"btsnoop\x00", "not a btsnoop file"
    off = 16  # skip magic(8) + version(4) + datalink(4)
    frag = {}
    pdus = []  # (ts, direction, att_bytes)

    def handle_att(ts, direction, att):
        pdus.append((ts, direction, att))

    def handle_acl(ts, direction, pkt):
        if len(pkt) < 4:
            return
        handle, = struct.unpack("<H", pkt[0:2])
        conn = handle & 0x0FFF
        pb = (handle >> 12) & 0x3
        dlen, = struct.unpack("<H", pkt[2:4])
        payload = pkt[4:4 + dlen]
        key = (direction, conn)
        if pb == 0x01:  # continuation fragment
            if key in frag:
                frag[key][1] += payload
        else:
            if len(payload) < 4:
                return
            l2len, cid = struct.unpack("<HH", payload[0:4])
            frag[key] = [cid, bytearray(payload[4:]), l2len]
        if key in frag:
            cid, buf, l2len = frag[key]
            if len(buf) >= l2len:
                if cid == 0x0004:  # ATT
                    handle_att(ts, direction, bytes(buf[:l2len]))
                del frag[key]

    while off + 24 <= len(data):
        _olen, ilen, flags, _drops, ts = struct.unpack(">IIIIq", data[off:off + 24])
        off += 24
        pkt = data[off:off + ilen]
        off += ilen
        direction = "RX" if (flags & 0x01) else "TX"   # RX = dongle->phone, TX = phone->dongle
        is_cmd_or_evt = flags & 0x02
        if not is_cmd_or_evt:  # ACL data only
            handle_acl(ts, direction, pkt)
    return pdus


def att_value(att):
    """Return the value bytes of an ATT write/notify/read-response PDU, else None."""
    if not att:
        return None
    op = att[0]
    if op in (0x12, 0x52, 0x1b, 0x1d) and len(att) >= 3:  # write req/cmd, notify, indicate
        return att[3:]
    if op == 0x0b:  # read response
        return att[1:]
    return None


def hexs(b):
    return " ".join(f"{x:02X}" for x in b)


def be16(v, i):
    return (v[i] << 8) | v[i + 1]


def decode(v, direction):
    """Human note for an AT02 55 AA frame."""
    cmd = v[4]
    if cmd == 0xA1 and len(v) >= 19:  # temperature frame (7 channels)
        chans = [be16(v, 5 + 2 * i) for i in range(7)]
        temps = " ".join("--" if c == 0xFFFF else f"{c / 10:.1f}" for c in chans)
        return f"temps[dome? p1..p6]= {temps}"
    if cmd == 0xA0:
        return f"handshake/battery reply (battery={v[5]}%)" if direction == "RX" else "A0 query"
    if cmd == 0xA3 and direction == "TX" and len(v) >= 11:
        p, sub, pl = v[5], v[6], v[7:11]
        if sub == 0x01:
            return f"probe{p}: set PEAK target {be16(pl, 0) / 10:.1f}C"
        if sub == 0x00:
            return f"probe{p}: set RANGE {be16(pl, 0) / 10:.1f}..{be16(pl, 2) / 10:.1f}C"
        if sub == 0x02:
            return f"probe{p}: CLEAR target"
        if sub == 0x03:
            return f"probe{p}: META meat={pl[1]} doneness={pl[3]}"
    if cmd == 0xA3:
        return "A3 ack"
    if cmd == 0xA7 and direction == "TX" and len(v) >= 9:
        return f"probe{v[5]}: TIMER {'on' if v[6] else 'off'} {be16(v, 7)}s"
    if cmd == 0xA5:
        return "A5 status/poll"
    return ""


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    pdus = load_att_pdus(sys.argv[1])
    out = open(sys.argv[2], "w") if len(sys.argv) > 2 else sys.stdout

    frames = [(ts, d, att_value(a)) for ts, d, a in pdus]
    frames = [(ts, d, v) for ts, d, v in frames
              if v and len(v) >= 5 and v[0] == 0x55 and v[1] == 0xAA]
    if not frames:
        print("no AT02 (55 AA) frames found", file=out)
        return
    t0 = frames[0][0]

    print(f"# AT02 traffic from {sys.argv[1].split('/')[-1]}  "
          f"({len(frames)} frames)  RX=dongle->phone  TX=phone->dongle", file=out)
    prev_a1 = None
    run = 0

    def flush():
        nonlocal run
        if run:
            print(f"            ... (temperature frame repeated x{run})", file=out)
            run = 0

    for ts, d, v in frames:
        rel = (ts - t0) / 1e6
        if v[4] == 0xA1 and d == "RX":
            if v == prev_a1:
                run += 1
                continue
            flush()
            prev_a1 = v
        else:
            flush()
            prev_a1 = None
        note = decode(v, d)
        print(f"[{rel:8.2f}s] {d}  {hexs(v):<52}  {note}", file=out)
    flush()
    if out is not sys.stdout:
        out.close()


if __name__ == "__main__":
    main()
