"""TAC75 HE commands. Every write is read back and checked."""

import contextlib
import struct
import time
from dataclasses import dataclass

from . import macros
from .keys import NAMES, default_action
from .transport import DeviceError, Hidraw

DEVICE_ID = 2782
SLOT_COUNT = 128
REAL_SLOTS = 126  # the firmware's columns end here; 126 and 127 read as noise
PROFILES = 2
FN_LAYERS = 2
SYSTEMS = {"win": 0, "mac": 1}
RATES = {8000: 0, 4000: 1, 2000: 2, 1000: 3, 500: 4, 250: 5, 125: 6}
# Measured: a saved key assignment reads back after about 115 ms, and a write sent
# within some 15 ms of a commit is silently lost (50 ms was always enough).
COMMIT_WAIT = 0.15

MODE_NORMAL, MODE_DKS, MODE_MODTAP, MODE_TOGGLE, MODE_TOGGLE_REPEAT, MODE_SNAP = 0, 2, 3, 4, 5, 7
MODE_NAMES = {0: "normal", 2: "dks", 3: "mod-tap", 4: "toggle", 5: "toggle-repeat", 7: "snap"}
RAPID_TRIGGER = 0x80
NO_PARTNER = 0xFF

# Per-key columns: name -> (sub-op, bytes per key)
COLUMNS = {
    "press": (0, 2), "release": (1, 2), "rt_press": (2, 2), "rt_release": (3, 2),
    "dks_start": (4, 2), "tap_time": (5, 1), "bottom": (6, 2), "mode": (7, 1),
    "partner": (9, 1), "top": (251, 1), "switch": (252, 1),
}
# Limits in mm, from the vendor driver's sliders.
LIMITS = {"press": (.1, 3.3), "release": (.1, 3.3), "rt_press": (.005, 2.5),
          "rt_release": (.005, 2.5), "dks_start": (.1, 3.3), "bottom": (0, 1), "top": (0, 1)}
SWITCHES = {0: "AstroAim", 2: "Jade Pro", 3: "Jade Gaming", 4: "Heavenly King",
            5: "Magneto", 24: "AstroLink", 31: "Flash"}

# id -> (name, direction/variant names by option value)
EFFECTS = {
    0: ("off", {}), 1: ("static", {}), 2: ("breathing", {}), 3: ("spectrum", {}),
    4: ("wave", {"down": 2, "up": 3}), 5: ("ripple", {}), 6: ("raindrop", {}),
    7: ("snake", {"zigzag": 0, "return": 1}), 8: ("reactive", {}), 9: ("converge", {}),
    10: ("sine", {}), 11: ("kaleidoscope", {"out": 0, "in": 1}), 12: ("line-wave", {}),
    13: ("custom", {str(i + 1): i for i in range(5)}), 14: ("laser", {}),
    15: ("circle-wave", {"ccw": 0, "cw": 1}), 16: ("dazzle", {}), 17: ("rain", {}),
    18: ("meteor", {}), 19: ("reactive-off", {}), 23: ("train", {}),
    24: ("fireworks", {"right": 0, "left": 1}),
}
EFFECT_IDS = {name: i for i, (name, _) in EFFECTS.items()}
PICTURES = 5
MAX_LEVEL = 4
# This board's class swaps the usual flag values: 7 is rainbow, 8 is the RGB bytes.
RAINBOW, SOLID = 7, 8
PRESETS = (0xFF0000, 0x00FF00, 0x0000FF, 0xFF5400, 0x7700FF, 0xFFFF00, 0xFFFFFF)
WHITE_WIRE = 0xFAFFFA


@dataclass
class Light:
    effect: int
    speed: int = 2
    brightness: int = 4
    color: int = 0xFFFFFF
    rainbow: bool = False
    option: int = 0

    def encode(self):
        if self.effect not in EFFECTS:
            raise ValueError(f"unknown effect {self.effect}")
        if not (0 <= self.speed <= MAX_LEVEL and 0 <= self.brightness <= MAX_LEVEL):
            raise ValueError("speed and brightness must be 0..4")
        options = EFFECTS[self.effect][1].values()
        option = self.option if self.option in options else min(options, default=0)
        color = WHITE_WIRE if self.color == 0xFFFFFF else self.color
        flags = option << 4 | (RAINBOW if self.rainbow else SOLID)
        if EFFECTS[self.effect][0] == "custom":
            flags, color = option << 4, 0x00C8C8
        return bytes((7, self.effect, MAX_LEVEL - self.speed, self.brightness, flags,
                      *color.to_bytes(3, "big")))

    @classmethod
    def decode(cls, r):
        color, flag = int.from_bytes(r[5:8], "big"), r[4] & 15
        if flag < len(PRESETS) and EFFECTS.get(r[1], ("",))[0] != "custom":
            color = PRESETS[flag]
        if color == WHITE_WIRE:
            color = 0xFFFFFF
        return cls(r[1], max(0, MAX_LEVEL - r[2]), r[3], color, flag == RAINBOW, r[4] >> 4)


class Keyboard:
    def __init__(self, transport=None):
        self.io = transport or Hidraw()
        try:
            r = self.io.query([0x8F])
            self.id = int.from_bytes(r[1:5], "little")
            self.firmware = r[7] | r[8] << 8
            if r[0] != 0x8F or self.id != DEVICE_ID:
                raise DeviceError(
                    f"device id {self.id} is not a TAC75 HE ({DEVICE_ID}); other keyboards share "
                    "this USB ID and use different tables, so refusing to touch it")
            if r[9] == 1:
                raise DeviceError("the keyboard is in bootloader mode; replug it")
            if self.firmware < 0x0300:
                raise DeviceError(f"firmware {self.firmware:x} is too old for this driver")
        except DeviceError:
            self.io.close()
            raise
        self.scale = 200 if self.firmware >= 0x0500 else 100  # counts per mm

    def close(self):
        self.io.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _verify(self, read, want, what, tries=8):
        """Poll until the keyboard reports the new value; commits take a moment."""
        for _ in range(tries):
            time.sleep(COMMIT_WAIT)
            if read() == want:
                return
        raise DeviceError(f"the keyboard did not keep the new {what}")

    def _push(self, pending, send, what):
        """Send what pending() lists until nothing is left. A commit may take a
        while to read back, so look a few times before sending anything again."""
        with self.io.lock():
            todo = pending()
            for _ in range(3):
                if not todo:
                    return
                for i, item in enumerate(todo):
                    send(item, i == len(todo) - 1)
                for _ in range(4):
                    time.sleep(COMMIT_WAIT)
                    todo = pending()
                    if not todo:
                        return
        raise DeviceError(f"the keyboard did not keep the new {what}")

    # -- board settings --------------------------------------------------------

    def _expect(self, *request):
        r = self.io.query(request)
        if r[0] != request[0]:
            raise DeviceError(f"unexpected reply to {request[0]:#04x}")
        return r

    def profile(self):
        return self._expect(0x84)[1]

    def set_profile(self, index):
        if index not in range(PROFILES):
            raise ValueError("no such profile")
        self.io.send([0x04, index])
        self._verify(self.profile, index, "profile")

    def rate(self):
        code = self._expect(0x83)[2]
        return next((hz for hz, c in RATES.items() if c == code), None)

    def set_rate(self, hz):
        if hz not in RATES:
            raise ValueError(f"rate must be one of {', '.join(map(str, RATES))}")
        self.io.send([0x03, 0, RATES[hz]])
        self._verify(self.rate, hz, "polling rate")

    def options(self):
        r = self._expect(0x89)
        return {"system": next((k for k, v in SYSTEMS.items() if v == r[1]), "win"),
                "fn_layer": r[2], "anti_mistouch": bool(r[3]),
                "rt_stability": r[4] * 25 if r[4] <= 5 else 0, "wasd_swap": r[5] == 1}

    def set_options(self, **changes):
        new = self.options() | changes
        if new["fn_layer"] not in range(FN_LAYERS):
            raise ValueError("no such Fn layer")
        if new["rt_stability"] not in range(0, 126, 25):
            raise ValueError("rt_stability must be 0, 25, 50, 75, 100 or 125")
        # Byte 1 (the OS mode) is not writable here: the vendor driver always sends 0.
        self.io.send([0x09, 0, new["fn_layer"], int(new["anti_mistouch"]),
                      new["rt_stability"] // 25, int(new["wasd_swap"])])
        want = {k: v for k, v in new.items() if k != "system"}
        self._verify(lambda: {k: v for k, v in self.options().items() if k != "system"},
                     want, "options")

    # -- lighting --------------------------------------------------------------

    def light(self):
        return Light.decode(self._expect(0x87))

    def light_raw(self):
        return self._expect(0x87)[1:8]

    def set_light(self, light):
        self.set_light_raw(light.encode()[1:])

    def set_light_raw(self, raw):
        self.io.send(b"\x07" + raw)
        self._verify(self.light_raw, raw, "lighting")

    def picture(self, index):
        """Per-key colours of a custom picture: {slot: 0xRRGGBB}."""
        data = b"".join(self.io.query([0x8C, index, 0xFF, page]) for page in range(6))
        return {s: int.from_bytes(data[s * 3:s * 3 + 3], "big") for s in NAMES}

    def set_picture(self, index, colors):
        if index not in range(PICTURES):
            raise ValueError("no such picture")
        data = bytearray(REAL_SLOTS * 3)
        for slot, color in colors.items():
            data[slot * 3:slot * 3 + 3] = color.to_bytes(3, "big")
        with self.io.lock():
            for page in range(7):
                chunk = data[page * 56:page * 56 + 56]
                self.io.send(bytes((0x0C, index, 0xFF, page, len(chunk), page == 6, 0, 0)) + chunk)
        self._verify(lambda: self.picture(index), {s: colors.get(s, 0) for s in NAMES}, "picture")

    # -- key assignments -------------------------------------------------------

    def _pages(self, request, page_at, pages):
        request = bytearray(request)
        out = b""
        with self.io.lock():
            for page in range(pages):
                request[page_at] = page
                out += self.io.query(request)
        return out

    def keymap(self, profile, sublayer=0):
        """512 bytes, four per slot. Sub-layers 1-3 hold the extra actions of
        mod-tap and DKS keys."""
        return self._pages([0x8A, profile, 0xFF, 0, sublayer], 3, 8)

    def fn_keymap(self, system, layer):
        return self._pages([0x90, SYSTEMS[system], layer, 0xFF, 0], 4, 8)

    def set_keys(self, profile, actions, sublayer=0):
        """actions: {slot: 4 bytes}"""
        self._write_keys(
            lambda: self.keymap(profile, sublayer), actions,
            lambda s, last: [0x0A, profile, s, 0, 0, last, sublayer, 0])

    def set_fn_keys(self, system, layer, actions):
        self._write_keys(
            lambda: self.fn_keymap(system, layer), actions,
            lambda s, last: [0x10, SYSTEMS[system], layer, s, 0, 0, 0, 0])

    def _write_keys(self, read, actions, header):
        def pending():
            now = read()
            return [(s, raw) for s, raw in actions.items() if now[s * 4:s * 4 + 4] != raw]

        self._push(pending, lambda item, last: self.io.send(bytes(header(item[0], last)) + item[1]),
                   "key assignments")

    # -- magnetic switch settings (active profile) -----------------------------

    def column(self, name):
        """One raw value per slot for the active profile."""
        op, size = COLUMNS[name]
        data = self._pages([0xE5, op, 1, 0], 3, 2 * size)
        return list(data) if size == 1 else list(struct.unpack("<128H", data))

    def columns(self):
        with self.io.lock():
            return {name: self.column(name) for name in COLUMNS}

    def dks_flags(self):
        """{slot: four action bytes}; the keyboard stores them action-major."""
        data = self._pages([0xE5, 10, 1, 0], 3, 8)
        return [bytes(data[a * 128 + s] for a in range(4)) for s in range(SLOT_COUNT)]

    def travel(self, slots=NAMES):
        """Live depth in mm of these keys. Only the pages holding them are read, at
        about 2.5 ms each; unlike writes, reads need no pause beforehand."""
        with self.io.lock():
            pages = {n: self.io.query([0xE5, 254, 1, n], 0) for n in {s // 32 for s in slots}}
        return {s: struct.unpack_from("<H", pages[s // 32], s % 32 * 2)[0] / self.scale
                for s in slots}

    def counts(self, name, mm):
        low, high = LIMITS[name]
        if not low <= mm <= high:
            raise ValueError(f"{name.replace('_', '-')} must be {low}..{high} mm")
        return round(mm * self.scale)

    def set_columns(self, changes, dks=None):
        """Write {column: {slot: raw}} and {slot: 4 DKS bytes} as one commit.

        Only values that differ are sent. The firmware applies and saves the
        block when a packet carries the commit flag, so that goes on the last.
        """
        dks = dks or {}
        # Mode last: a key must not enter a mode before its parameters exist.
        names = sorted(changes, key=lambda n: n == "mode")

        def pending():
            todo = []
            if dks:
                now = self.dks_flags()
                todo += [(8, s, v) for s, v in dks.items() if now[s] != v]
            for name in names:
                op, size = COLUMNS[name]
                now = self.column(name)
                todo += [(op, s, v.to_bytes(size, "little"))
                         for s, v in changes[name].items() if now[s] != v]
            return todo

        def send(item, last):
            op, slot, value = item
            self.io.send(bytes((0x65, op, 0, slot, last, 0, 0, 0)) + value)

        self._push(pending, send, "switch settings")

    def tune(self, slots, rapid_trigger=None, switch=None, **mm):
        """Set travel values in mm, rapid trigger and switch type on some keys."""
        changes = {name: dict.fromkeys(slots, self.counts(name, value))
                   for name, value in mm.items() if value is not None}
        if switch is not None:
            if switch not in SWITCHES:
                raise ValueError("unknown switch type")
            changes["switch"] = dict.fromkeys(slots, switch)
        if rapid_trigger is not None:
            now = self.column("mode")
            changes["mode"] = {s: now[s] & 0x7F | (RAPID_TRIGGER if rapid_trigger else 0)
                               for s in slots}
            if rapid_trigger:  # a zero step would make the key chatter
                for name in ("rt_press", "rt_release"):
                    if name not in changes:
                        now = self.column(name)
                        changes[name] = {s: now[s] or self.counts(name, .2) for s in slots}
        self.set_columns(changes)

    # -- advanced keys (active profile) ----------------------------------------

    def _advanced(self, slot, mode, actions, columns=None, dks=None):
        """Store up to four actions in the key's sub-layers, then switch its mode."""
        profile = self.profile()
        now = self.column("mode")[slot]
        for sub in range(4):
            self.set_keys(profile, {slot: actions[sub] if sub < len(actions) else bytes(4)}, sub)
        columns = {k: {slot: v} for k, v in (columns or {}).items()}
        columns["mode"] = {slot: mode | now & RAPID_TRIGGER}
        self.set_columns(columns, dks and {slot: dks})

    def set_mod_tap(self, slot, hold, tap, ms=200):
        if not 10 <= ms <= 1000:
            raise ValueError("hold time must be 10..1000 ms")
        self._leave_snap([slot])
        self._advanced(slot, MODE_MODTAP, [hold, tap], {"tap_time": ms // 10})

    def set_toggle(self, slot, action, repeat=False):
        self._leave_snap([slot])
        self._advanced(slot, MODE_TOGGLE_REPEAT if repeat else MODE_TOGGLE, [action])

    def set_dks(self, slot, start_mm, steps):
        """steps: up to four (action, (c1, c2, c3, c4)).

        The cells are the four points of a stroke: passing the start depth,
        passing the actuation point, rising past it, rising past the start.
        0 nothing, 1 tap, 2 press until the next point, 3 press and keep holding.
        """
        if not 1 <= len(steps) <= 4 or any(
                len(c) != 4 or not all(v in range(4) for v in c) for _, c in steps):
            raise ValueError("DKS takes 1..4 actions with four cells of 0..3 each")
        flags = bytes(c[0] | c[1] << 2 | c[2] << 4 | c[3] << 6 for _, c in steps).ljust(4, b"\0")
        start = self.counts("dks_start", start_mm)
        self._leave_snap([slot])
        self._advanced(slot, MODE_DKS, [a for a, _ in steps], {"dks_start": start}, flags)

    def _leave_snap(self, slots):
        """Free the partners of snap keys that are about to change role."""
        modes, partners = self.column("mode"), self.column("partner")
        freed = {partners[s] for s in slots if modes[s] & 0x7F == MODE_SNAP} - {NO_PARTNER}
        freed = {s for s in freed - set(slots) if s < REAL_SLOTS and modes[s] & 0x7F == MODE_SNAP}
        if freed:
            self.set_columns({"mode": {s: modes[s] & RAPID_TRIGGER for s in freed}})

    def set_snap(self, a, b):
        """Snap tap: of two opposing keys, the one pressed last wins."""
        if a == b:
            raise ValueError("snap needs two different keys")
        self.set_plain([a, b])
        modes = self.column("mode")
        self.set_columns({"partner": {a: b, b: a},
                          "mode": {s: MODE_SNAP | modes[s] & RAPID_TRIGGER for s in (a, b)}})

    def set_plain(self, slots):
        """Return keys to normal. Keys whose sub-layers were in use get their
        factory action back; others keep their remap."""
        self._leave_snap(slots)
        modes, profile = self.column("mode"), self.profile()
        self.set_columns({"mode": {s: modes[s] & RAPID_TRIGGER for s in slots}})
        used = [s for s in slots if modes[s] & 0x7F in
                (MODE_DKS, MODE_MODTAP, MODE_TOGGLE, MODE_TOGGLE_REPEAT)]
        if used:
            self.set_keys(profile, {s: default_action(s) for s in used}, 0)
            for sub in range(1, 4):
                self.set_keys(profile, dict.fromkeys(used, bytes(4)), sub)

    # -- macros ----------------------------------------------------------------

    def macro_raw(self, index):
        if index not in range(50):
            raise ValueError("macros are numbered 0..49")
        # Firmware bug: reads step 512 bytes per index, writes and playback 256.
        # Macro n is therefore read through index n // 2, pages 4-7 when n is odd.
        first = index % 2 * 4
        with self.io.lock():
            return b"".join(self.io.query([0x8B, index // 2, first + p]) for p in range(4))

    def macro(self, index):
        raw = self.macro_raw(index)
        return ([], 1) if raw[:2] == b"\xff\xff" else macros.decode(raw)  # erased flash

    def set_macro(self, index, events, repeat=1):
        self.set_macro_raw(index, macros.encode(events, repeat) if events else b"")

    def set_macro_raw(self, index, data):
        if index not in range(50):
            raise ValueError("macros are numbered 0..49")
        data = bytes(data).rstrip(b"\0")
        # Cover the four-zero terminator, or the tail of a longer macro survives.
        pages = min(5, (len(data) + 4 + 55) // 56)
        padded = data.ljust(macros.SIZE, b"\0")
        with self.io.lock():
            for page in range(pages):
                chunk = padded[page * 56:page * 56 + 56]
                self.io.send(bytes((0x0B, index, page, 56, page == pages - 1, 0, 0, 0)) + chunk)
        size = min(macros.SIZE, pages * 56)
        self._verify(lambda: self.macro_raw(index)[:size], padded[:size], "macro")

    # -- maintenance -----------------------------------------------------------

    @contextlib.contextmanager
    def calibration(self):
        """Vendor sequence: 2 s at rest for the zero points, then bottom-out
        recording for as long as the block runs. Always switched off again."""
        with self.io.lock():
            try:
                self.io.send([0x1C, 1])
                time.sleep(2)
            finally:
                self.io.send([0x1C, 0])
            time.sleep(COMMIT_WAIT)
            try:
                self.io.send([0x1E, 1])
                time.sleep(COMMIT_WAIT)
                yield
            finally:
                self.io.send([0x1E, 0])
                time.sleep(COMMIT_WAIT)

    def factory_reset(self):
        self.io.send([0x01])
        time.sleep(2)

    def backup(self):
        """Everything restore() can write back, as JSON-ready data."""
        active = self.profile()
        data = {"format": 1, "device": self.id, "firmware": self.firmware, "profile": active,
                "rate": self.rate(), "options": self.options(), "light": self.light_raw().hex(),
                "profiles": [], "fn": {}, "pictures": [], "macros": []}
        try:
            for p in range(PROFILES):
                if self.profile() != p:
                    self.set_profile(p)
                data["profiles"].append({
                    "keymap": [self.keymap(p, sub).hex() for sub in range(4)],
                    "columns": {k: v[:REAL_SLOTS] for k, v in self.columns().items()},
                    "dks": [f.hex() for f in self.dks_flags()[:REAL_SLOTS]]})
        finally:
            if self.profile() != active:
                self.set_profile(active)
        for system in SYSTEMS:
            data["fn"][system] = [self.fn_keymap(system, n).hex() for n in range(FN_LAYERS)]
        data["pictures"] = [{str(s): c for s, c in self.picture(i).items()}
                            for i in range(PICTURES)]
        data["macros"] = [self.macro_raw(i).hex() for i in range(50)]
        return data

    def restore(self, data):
        if data.get("format") != 1 or data.get("device") != self.id:
            raise ValueError("not a TAC75 HE backup")
        if (data["firmware"] >= 0x0500) != (self.firmware >= 0x0500):
            raise ValueError("the backup's firmware uses a different travel unit")

        def slots(raw):
            raw = bytes.fromhex(raw)
            return {s: raw[s * 4:s * 4 + 4] for s in range(REAL_SLOTS)}

        for i, raw in enumerate(data["macros"]):
            raw = bytes.fromhex(raw)
            if self.macro_raw(i) != raw:
                self.set_macro_raw(i, raw)
        for i, picture in enumerate(data["pictures"]):
            picture = {int(s): c for s, c in picture.items()}
            if self.picture(i) != picture:
                self.set_picture(i, picture)
        for system, layers in data["fn"].items():
            for n, raw in enumerate(layers):
                self.set_fn_keys(system, n, slots(raw))
        for p, saved in enumerate(data["profiles"]):
            if self.profile() != p:
                self.set_profile(p)
            for sub, raw in enumerate(saved["keymap"]):
                self.set_keys(p, slots(raw), sub)
            self.set_columns({k: dict(enumerate(v)) for k, v in saved["columns"].items()},
                             {s: bytes.fromhex(f) for s, f in enumerate(saved["dks"])})
        if self.profile() != data["profile"]:
            self.set_profile(data["profile"])
        if self.light_raw().hex() != data["light"]:
            self.set_light_raw(bytes.fromhex(data["light"]))
        if self.options() != data["options"]:
            self.set_options(**{k: v for k, v in data["options"].items() if k != "system"})
        if self.rate() != data["rate"]:
            self.set_rate(data["rate"])
