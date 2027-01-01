"""Key positions, key names and the 4-byte action encoding.

The matrix comes from the vendor driver's class for `ry5088_akko_tac75he_8k_dm`
and matches the factory keymap read from a real board.
"""

# Matrix slot -> key name. Six slots per column. "iso" and "hash" exist only on
# ISO boards, where "backslash" has no switch.
_MATRIX = """
esc grave tab caps lshift lctrl
f1 1 q a iso -
f2 2 w s z lwin
f3 3 e d x lalt
f4 4 r f c -
f5 5 t g v -
f6 6 y h b space
f7 7 u j n -
f8 8 i k m -
f9 9 o l comma ralt
f10 0 p semicolon dot fn
f11 minus lbracket quote slash rctrl
f12 equal rbracket hash rshift left
del backspace backslash enter up down
ins home pgup pgdn end right
""".split()
SLOTS = {name: i for i, name in enumerate(_MATRIX) if name != "-"}
NAMES = {i: name for name, i in SLOTS.items()}
ISO_ONLY = {"iso", "hash"}

# (key, width) per row, in key units; a bare number is a gap.
LAYOUT_ANSI = [
    ["esc", .25, "f1", "f2", "f3", "f4", .25, "f5", "f6", "f7", "f8", .25,
     "f9", "f10", "f11", "f12", .25, "del", "ins"],
    ["grave", *"1234567890", "minus", "equal", ("backspace", 2), "home"],
    [("tab", 1.5), *"qwertyuiop", "lbracket", "rbracket", ("backslash", 1.5), "pgup"],
    [("caps", 1.75), *"asdfghjkl", "semicolon", "quote", ("enter", 2.25), "pgdn"],
    [("lshift", 2.25), *"zxcvbnm", "comma", "dot", "slash", ("rshift", 1.75), "up", "end"],
    [("lctrl", 1.25), ("lwin", 1.25), ("lalt", 1.25), ("space", 6.25), "ralt", "fn",
     "rctrl", "left", "down", "right"],
]
LAYOUT_ISO = [
    *LAYOUT_ANSI[:2],
    [("tab", 1.5), *"qwertyuiop", "lbracket", "rbracket", 1.5, "pgup"],
    [("caps", 1.75), *"asdfghjkl", "semicolon", "quote", "hash", ("enter", 1.25), "pgdn"],
    [("lshift", 1.25), "iso", *LAYOUT_ANSI[4][1:]],
    LAYOUT_ANSI[5],
]

GROUPS = {
    "all": list(SLOTS),
    "wasd": list("wasd"),
    "arrows": ["left", "down", "up", "right"],
    "letters": list("abcdefghijklmnopqrstuvwxyz"),
    "digits": list("1234567890"),
    "frow": [f"f{i}" for i in range(1, 13)],
}

HID = {c: 4 + i for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")}
HID |= {c: 30 + i for i, c in enumerate("1234567890")}
HID |= {n: 40 + i for i, n in enumerate(
    "enter esc backspace tab space minus equal lbracket rbracket backslash hash semicolon "
    "quote grave comma dot slash caps f1 f2 f3 f4 f5 f6 f7 f8 f9 f10 f11 f12 prtsc scrolllock "
    "pause ins home pgup del end pgdn right left down up numlock kp/ kp* kp- kp+ kpenter kp1 "
    "kp2 kp3 kp4 kp5 kp6 kp7 kp8 kp9 kp0 kp. iso menu".split())}
HID |= {f"f{i}": 104 + i - 13 for i in range(13, 25)}
HID |= {n: 224 + i for i, n in enumerate("lctrl lshift lalt lwin rctrl rshift ralt rwin".split())}
HID_NAMES = {v: k for k, v in HID.items()}
_ALIASES = {
    "ctrl": "lctrl", "shift": "lshift", "alt": "lalt", "win": "lwin", "super": "lwin",
    "altgr": "ralt", "escape": "esc", "delete": "del", "insert": "ins", "pageup": "pgup",
    "pagedown": "pgdn", "capslock": "caps", "printscreen": "prtsc", "return": "enter",
    "`": "grave", "-": "minus", "=": "equal", "[": "lbracket", "]": "rbracket",
    "\\": "backslash", ";": "semicolon", "'": "quote", ",": "comma", ".": "dot", "/": "slash",
}
MODIFIERS = range(224, 232)

# Named functions, from the vendor driver's tables.
FUNCTIONS = {
    "disabled": (0, 0, 0, 0),
    "fn": (10, 1, 0, 0),
    "play": (3, 0, 205, 0), "next": (3, 0, 181, 0), "prev": (3, 0, 182, 0),
    "stop": (3, 0, 183, 0), "mute": (3, 0, 226, 0), "volup": (3, 0, 233, 0),
    "voldown": (3, 0, 234, 0), "brightup": (3, 0, 111, 0), "brightdown": (3, 0, 112, 0),
    "calc": (3, 0, 146, 1), "mail": (3, 0, 138, 1), "files": (3, 0, 148, 1),
    "player": (3, 0, 131, 1), "search": (3, 0, 33, 2), "www": (3, 0, 35, 2),
    "back": (3, 0, 36, 2), "refresh": (3, 0, 39, 2),
    "power": (2, 0, 129, 0), "sleep": (2, 0, 130, 0), "wake": (2, 0, 131, 0),
    "mouse1": (1, 0, 240, 0), "mouse2": (1, 0, 241, 0), "mouse3": (1, 0, 242, 0),
    "mouse4": (1, 0, 243, 0), "mouse5": (1, 0, 244, 0),
    "wheelup": (1, 0, 245, 1), "wheeldown": (1, 0, 245, 255),
    "profile-next": (8, 0, 1, 0), "profile-prev": (8, 0, 2, 0), "profile-cycle": (8, 0, 3, 0),
    "profile-1": (8, 0, 4, 0), "profile-2": (8, 0, 4, 1),
    "light-up": (13, 2, 1, 0), "light-down": (13, 2, 2, 0),
}
_FUNCTION_NAMES = {v: k for k, v in FUNCTIONS.items()}
_MACRO_MODES = {"repeat": 0, "toggle": 1, "hold": 2}


def _normal(name):
    name = name.strip().lower()
    return _ALIASES.get(name, name)


def parse_keys(text):
    """"w,a,arrows" -> matrix slots, in order and without duplicates."""
    slots = []
    for part in [","] if text.strip() == "," else text.split(","):
        part = _normal(part)
        for name in GROUPS.get(part, [part]):
            if name not in SLOTS:
                raise ValueError(f"unknown key {part!r}")
            if SLOTS[name] not in slots:
                slots.append(SLOTS[name])
    return slots


def parse_hid(name):
    try:
        return HID[_normal(name)]
    except KeyError:
        raise ValueError(f"unknown key {name!r}") from None


def parse_action(text):
    """"a", "ctrl+c", "volup", "macro:0:hold" or "raw:03006f00" -> 4 bytes."""
    text = text.strip().lower()
    if text in FUNCTIONS:
        return bytes(FUNCTIONS[text])
    if text.startswith("raw:"):
        raw = bytes.fromhex(text[4:])
        if len(raw) != 4:
            raise ValueError("raw: takes exactly 4 bytes of hex")
        return raw
    if text.startswith("macro:"):
        _, index, *mode = text.split(":")
        mode = mode[0] if mode else "repeat"
        if not index.isdigit() or int(index) >= 50 or mode not in _MACRO_MODES:
            raise ValueError("expected macro:0..49[:repeat|toggle|hold]")
        return bytes((9, _MACRO_MODES[mode], int(index), 0))
    codes = [parse_hid(p) for p in text.split("+")] if text != "+" else []
    if not 1 <= len(codes) <= 3:
        raise ValueError(f"{text!r}: use one to three keys joined by +")
    if any(c not in MODIFIERS for c in codes[:-1]):
        raise ValueError(f"{text!r}: every key but the last must be a modifier")
    if len(codes) == 1:
        return bytes((0, 0, codes[0], 0))
    if len(codes) == 2:
        return bytes((0, 0, *codes))
    return bytes((0, *codes))


def format_action(raw):
    """Inverse of parse_action; anything unrecognised comes back as raw:hex."""
    raw = bytes(raw)
    if tuple(raw) in _FUNCTION_NAMES:
        return _FUNCTION_NAMES[tuple(raw)]
    if raw[0] == 0:
        codes = [c for c in raw[1:] if c]
        if all(c in HID_NAMES for c in codes):
            text = "+".join(HID_NAMES[c] for c in codes)
            try:
                if parse_action(text) == raw:
                    return text
            except ValueError:
                pass
    if raw[0] == 9 and raw[1] < 3 and raw[3] == 0 and raw[2] < 50:
        return f"macro:{raw[2]}:{[k for k, v in _MACRO_MODES.items() if v == raw[1]][0]}"
    return "raw:" + raw.hex()


def default_action(slot):
    """The factory base-layer action of a slot."""
    name = NAMES.get(slot)
    return bytes(4) if name is None else parse_action(name)
