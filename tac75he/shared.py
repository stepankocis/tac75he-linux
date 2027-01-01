"""The toolkit-free part of the GUI: key legends, layer names, reading the state."""

CAPS = {
    "grave": "`", "minus": "-", "equal": "=", "lbracket": "[", "rbracket": "]",
    "backslash": "\\", "semicolon": ";", "quote": "'", "comma": ",", "dot": ".", "slash": "/",
    "hash": "#", "iso": "\\", "backspace": "Backspace", "lshift": "Shift", "rshift": "Shift",
    "lctrl": "Ctrl", "rctrl": "Ctrl", "lalt": "Alt", "ralt": "AltGr", "lwin": "Win",
    "up": "↑", "down": "↓", "left": "←", "right": "→", "pgup": "PgUp", "pgdn": "PgDn",
}
LAYERS = [("Base layer", None), ("Fn layer 1 (Windows)", ("win", 0)),
          ("Fn layer 2 (Windows)", ("win", 1)), ("Fn layer 1 (Mac)", ("mac", 0)),
          ("Fn layer 2 (Mac)", ("mac", 1))]


def read_state(kb):
    profile = kb.profile()
    return {
        "firmware": kb.firmware, "scale": kb.scale, "profile": profile, "rate": kb.rate(),
        "options": kb.options(), "light": kb.light(), "columns": kb.columns(),
        "keys": [kb.keymap(profile) if fn is None else kb.fn_keymap(*fn) for _, fn in LAYERS],
    }
