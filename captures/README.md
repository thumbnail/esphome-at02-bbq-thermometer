# Filtered BLE captures

These are the app ↔ dongle exchanges used to reverse-engineer the AT02 protocol.

They are **filtered decodes**, not raw logs: each file contains only the ATT frames
that start with the AT02 header (`55 AA`), decoded and with repeating temperature
frames collapsed. No device addresses or other HCI traffic is included, so they are
safe to publish. Direction is `RX` = dongle→phone, `TX` = phone→dongle.

Regenerate from your own btsnoop capture with:

```
python3 ../tools/decode_btsnoop.py your_capture.log out.txt
```

| File | What it shows |
|---|---|
| `01-set-target-meat-range.txt` | Setting peak targets, meat types, and a min/max range |
| `02-connect-battery.txt` | Connection handshake — battery is in the `A0` reply (byte 5) |
| `03-alarm-and-timer.txt` | Alarm firing + a short timer |
| `04-timer-set-and-clear.txt` | Timer set to 10 min then 1 min; the `A3 … 02` clear frame |
| `05-dome-target.txt` | Setting a target that crosses while streaming temps |

See [`../AT02_protocol.md`](../AT02_protocol.md) for the full decoded spec.
