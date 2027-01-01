"""Macro buffer: u16 repeat count, then events, ended by four zero bytes.

Text form, separated by spaces:
  tap:a  down:lshift  up:lshift  wait:50  move:10,-5  text:hello
`wait` is milliseconds and applies after the event before it.
"""

import struct

from .keys import HID_NAMES, parse_hid

SIZE = 256
TAP_MS = 20
_BUTTONS = {f"mouse{i}": 0xEF + i for i in range(1, 6)}
_BUTTON_NAMES = {v: k for k, v in _BUTTONS.items()}


def _code(name):
    return _BUTTONS.get(name.lower()) or parse_hid(name)


def parse(text):
    """Text -> [(kind, value, delay_ms)], kind "down", "up" or "move"."""
    events = []

    def tap(name):
        events.append(["down", _code(name), TAP_MS])
        events.append(["up", _code(name), TAP_MS])

    for word in text.split():
        kind, _, arg = word.partition(":")
        if kind == "tap":
            tap(arg)
        elif kind in ("down", "up"):
            events.append([kind, _code(arg), 0])
        elif kind == "wait":
            if not events or not arg.isdigit() or int(arg) > 0xFFFF:
                raise ValueError("wait:MS (0-65535) must follow another event")
            events[-1][2] = int(arg)
        elif kind == "move":
            dx, dy = (int(v) for v in arg.split(","))
            if not (-128 <= dx <= 127 and -128 <= dy <= 127):
                raise ValueError("move distances must be -128..127")
            events.append(["move", (dx, dy), 0])
        elif kind == "text":
            for c in arg:
                if c.isupper():
                    events.append(["down", _code("lshift"), 0])
                tap(c)
                if c.isupper():
                    events.append(["up", _code("lshift"), 0])
        else:
            raise ValueError(f"unknown macro step {word!r}")
    return [tuple(e) for e in events]


def encode(events, repeat=1):
    if not 1 <= repeat <= 0xFFFF:
        raise ValueError("repeat must be 1..65535")
    out = bytearray(struct.pack("<H", repeat))
    for kind, value, delay in events:
        # The vendor's encoder and decoder disagree on how 0 ms is stored: never emit it.
        delay = max(1, delay)
        short = delay <= 127
        if kind == "move":
            out += struct.pack("<BBbb", 0xF9, delay if short else 0, *value)
        else:
            out += bytes((value, (0x80 if kind == "down" else 0) | (delay if short else 0)))
        if not short:
            out += struct.pack("<H", delay)
    if len(out) + 4 > SIZE:
        raise ValueError(f"macro too long: {len(out) + 4} of {SIZE} bytes")
    return bytes(out)


def decode(buf):
    """Buffer -> (events, repeat)."""
    repeat = struct.unpack_from("<H", buf)[0]
    events, i = [], 2
    while i + 4 <= len(buf) and buf[i:i + 4] != bytes(4):
        code, flags = buf[i], buf[i + 1]
        if code == 0xF9:
            kind, value, delay = "move", struct.unpack_from("<bb", buf, i + 2), flags
            i += 4
        else:
            kind, value, delay = "down" if flags & 0x80 else "up", code, flags & 0x7F
            i += 2
        if delay == 0:
            if i + 2 > len(buf):
                break
            delay = struct.unpack_from("<H", buf, i)[0]
            i += 2
        events.append((kind, value, delay))
    return events, repeat


def format_events(events):
    words = []
    for kind, value, delay in events:
        if kind == "move":
            words.append(f"move:{value[0]},{value[1]}")
        else:
            words.append(f"{kind}:{_BUTTON_NAMES.get(value) or HID_NAMES.get(value, hex(value))}")
        if delay:
            words.append(f"wait:{delay}")
    return " ".join(words)
