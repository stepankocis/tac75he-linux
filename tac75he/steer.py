"""Profile 3 (Analog): live key depth drives a virtual gamepad.

The keyboard stores two profiles. This third one runs on the PC, over whichever of the two
is active, and only reads from the keyboard unless its keys are to stop typing. It needs a
process of its own: a GUI drawing in the same one delays the readings by tens of milliseconds.
"""

import contextlib
import fcntl
import json
import math
import os
import signal
import struct
import time
from dataclasses import asdict, dataclass

from .keys import SLOTS
from .transport import Busy, DeviceError

NAME = "Profile 3 (Analog)"
CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                      "tac75he", "steer.json")
MUTED = os.path.join(os.path.dirname(CONFIG), "muted.json")  # exists while keys are off
LOCK = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or os.path.dirname(CONFIG),
                    "tac75he-steer.lock")

ROLES = ("left", "right", "throttle", "brake")
# Depths in mm, the curve as an exponent, smoothing as a time constant in ms.
LIMITS = {"dead_zone": (0, 1), "full": (1.2, 3.5), "curve": (.5, 3), "smoothing": (0, 200)}
PRESETS = {
    "racing": {"dead_zone": .2, "full": 3, "curve": 1.5, "smoothing": 15},
    "direct": {"dead_zone": .1, "full": 3.3, "curve": 1, "smoothing": 0},
    "quick": {"dead_zone": .2, "full": 1.8, "curve": 1, "smoothing": 0},
    "smooth": {"dead_zone": .3, "full": 3.2, "curve": 2, "smoothing": 80},
}
CENTRE = (0.0, 0.0, 0.0)  # steering -1..1, throttle 0..1, brake 0..1
PATIENCE = .15  # without a reading for this long the gamepad is centred
RELOAD = .5  # how often a session looks for newly saved settings


@dataclass(frozen=True)
class Settings:
    left: str = "a"
    right: str = "d"
    throttle: str = "w"
    brake: str = "s"
    dead_zone: float = PRESETS["racing"]["dead_zone"]
    full: float = PRESETS["racing"]["full"]
    curve: float = PRESETS["racing"]["curve"]
    smoothing: float = PRESETS["racing"]["smoothing"]
    mute: bool = False  # switch the four keys off on the keyboard while a session runs

    def __post_init__(self):
        keys = [getattr(self, role) for role in ROLES]
        for key in keys:
            if key not in SLOTS:
                raise ValueError(f"unknown key {key!r}")
        if len(set(keys)) < len(keys):
            raise ValueError("left, right, throttle and brake must be four different keys")
        for name, (low, high) in LIMITS.items():
            value = getattr(self, name)
            if not isinstance(value, (int, float)) or not low <= value <= high:
                raise ValueError(f"{name.replace('_', '-')} must be {low}..{high}")
        if not isinstance(self.mute, bool):
            raise ValueError("mute must be true or false")

    def slots(self):
        return [SLOTS[getattr(self, role)] for role in ROLES]

    def preset(self):
        """The name of the preset these settings match, or None."""
        return next((name for name, values in PRESETS.items()
                     if all(getattr(self, k) == v for k, v in values.items())), None)


def load():
    """The saved settings, or the defaults when none were saved."""
    try:
        with open(CONFIG) as f:
            return Settings(**json.load(f))
    except FileNotFoundError:
        return Settings()
    except (TypeError, ValueError) as e:
        raise ValueError(f"{CONFIG}: {e}") from None


def save(settings):
    write(CONFIG, asdict(settings))


def write(path, data):
    """Replace a file in one step that also survives a power cut."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "w") as f:
        json.dump(data, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".new", path)
    folder = os.open(os.path.dirname(path), os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


# -- from depth to axes --------------------------------------------------------

def mix(settings, depth):
    """{slot: mm} -> (steering, throttle, brake)."""
    left, right, throttle, brake = (
        min(1, max(0, (depth[s] - settings.dead_zone) / (settings.full - settings.dead_zone)))
        for s in settings.slots())
    # The curve goes on the difference, so the fine range is always around the centre.
    return tuple(math.copysign(abs(v) ** settings.curve, v)
                 for v in (right - left, throttle, brake))


def smooth(old, new, ms, seconds):
    """Move from old towards new, covering 63% of the way every `ms`."""
    if not ms:
        return new
    share = 1 - math.exp(-seconds * 1000 / ms)
    return tuple(n if abs(n - o) < .002 else o + (n - o) * share for o, n in zip(old, new))


# -- the virtual gamepad -------------------------------------------------------

EVENT = struct.Struct("@llHHi")  # struct input_event
EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
ABS_X, ABS_Y, ABS_Z, ABS_RX, ABS_RY, ABS_RZ, ABS_HAT0X, ABS_HAT0Y = 0, 1, 2, 3, 4, 5, 16, 17
STICK, TRIGGER, HAT = (-32768, 32767), (0, 255), (-1, 1)
AXES = {ABS_X: STICK, ABS_Y: STICK, ABS_Z: TRIGGER, ABS_RX: STICK, ABS_RY: STICK,
        ABS_RZ: TRIGGER, ABS_HAT0X: HAT, ABS_HAT0Y: HAT}
# A, B, X, Y, both shoulders, back, start, guide, both stick clicks
BUTTONS = (0x130, 0x131, 0x133, 0x134, 0x136, 0x137, 0x13A, 0x13B, 0x13C, 0x13D, 0x13E)
UI_DEV_CREATE, UI_DEV_DESTROY = 0x5501, 0x5502
UI_DEV_SETUP, UI_ABS_SETUP = 0x405C5503, 0x401C5504
UI_SET_EVBIT, UI_SET_KEYBIT = 0x40045564, 0x40045565


class Gamepad:
    """Steering on the left stick, throttle and brake on the right and left triggers.

    It has the USB ID and the controls of an Xbox 360 pad, including those never used here,
    because that is what games recognise without any setup.
    """

    def __init__(self, path="/dev/uinput"):
        try:
            self.fd = os.open(path, os.O_WRONLY | os.O_CLOEXEC)
        except PermissionError:
            raise DeviceError(
                f"no permission to open {path}; run: make udev-gamepad (see README)") from None
        except OSError as e:
            raise DeviceError(
                f"cannot open {path}: {e.strerror}; try: sudo modprobe uinput") from None
        try:
            for kind in (EV_KEY, EV_ABS):
                fcntl.ioctl(self.fd, UI_SET_EVBIT, kind)
            for code in BUTTONS:
                fcntl.ioctl(self.fd, UI_SET_KEYBIT, code)
            for code, (low, high) in AXES.items():
                # No fuzz and no flat zone: the settings already have a dead zone.
                fcntl.ioctl(self.fd, UI_ABS_SETUP,
                            struct.pack("=H2x6i", code, 0, low, high, 0, 0, 0))
            fcntl.ioctl(self.fd, UI_DEV_SETUP, struct.pack(
                "=4H80sI", 3, 0x045E, 0x028E, 0x110, b"TAC75 HE analog steering", 0))
            fcntl.ioctl(self.fd, UI_DEV_CREATE)
        except OSError as e:
            os.close(self.fd)
            raise DeviceError(f"cannot create a gamepad: {e.strerror}") from None
        self.axes = {ABS_X: 0, ABS_Z: 0, ABS_RZ: 0}

    def set(self, steering, throttle, brake):
        axes = {ABS_X: round(steering * 32767), ABS_Z: round(brake * 255),
                ABS_RZ: round(throttle * 255)}
        events = [EVENT.pack(0, 0, EV_ABS, code, value)
                  for code, value in axes.items() if value != self.axes[code]]
        if events:
            os.write(self.fd, b"".join(events) + EVENT.pack(0, 0, EV_SYN, 0, 0))
            self.axes = axes

    def close(self):
        """Centre it first: a game may hold on to the last values of a pad that vanishes."""
        try:
            self.set(*CENTRE)
            time.sleep(.05)  # events nobody has read yet are lost with the device
            fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        finally:
            os.close(self.fd)


# -- keys that stop typing -----------------------------------------------------
#
# The keyboard has no temporary way to switch a key off: its assignment has to be emptied in
# memory that outlives a crash and a reboot. So the original goes to disk first, and the file
# stays until the keyboard has confirmed that everything is back.

def mute(kb, slots):
    """Empty these keys in the active profile, instead of any that are empty now."""
    unmute(kb)  # also keeps the note from being overwritten with empty keys
    if not slots:
        return
    with kb.io.lock():
        profile = kb.profile()
        layers = [kb.keymap(profile, sub) for sub in range(4)]  # 1-3: mod-tap and DKS actions
        keys = [{s: layer[s * 4:s * 4 + 4].hex() for s in slots if any(layer[s * 4:s * 4 + 4])}
                for layer in layers]
        write(MUTED, {"profile": profile, "keys": keys})
        for sub, actions in enumerate(keys):
            if actions:
                kb.set_keys(profile, dict.fromkeys(actions, bytes(4)), sub)


def unmute(kb):
    """Put back what mute() noted, except on keys that were given a new action since."""
    try:
        with open(MUTED) as f:
            noted = json.load(f)
    except FileNotFoundError:
        return
    with kb.io.lock():
        for sub, actions in enumerate(noted["keys"]):
            if actions:
                now = kb.keymap(noted["profile"], sub)
                back = {int(s): bytes.fromhex(raw) for s, raw in actions.items()}
                kb.set_keys(noted["profile"], {
                    s: raw for s, raw in back.items() if not any(now[s * 4:s * 4 + 4])}, sub)
    with contextlib.suppress(FileNotFoundError):
        os.remove(MUTED)


def repair(kb):
    """Switch keys back on that a crashed or unplugged session left off."""
    if os.path.exists(MUTED) and not running():
        unmute(kb)


def backup(kb):
    if os.path.exists(MUTED):
        raise ValueError(f"leave {NAME} first, or its switched-off keys end up in the backup")
    return kb.backup()


@contextlib.contextmanager
def unmuted_after(kb):
    try:
        yield
    finally:
        kb.io.patience = 2  # worth waiting for, but leave() gives us 3 seconds
        unmute(kb)


# -- one session at a time -----------------------------------------------------

FLOCK = struct.Struct("@hhqqi")  # struct flock


@contextlib.contextmanager
def claim():
    """Hold the lock that marks the session, which also ends with a crashed process."""
    os.makedirs(os.path.dirname(LOCK), exist_ok=True)
    with open(LOCK, "w") as f:
        try:
            fcntl.lockf(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise DeviceError(
                f"{NAME} is already running; leave it with: tac75he profile 1") from None
        yield


def running():
    """The process ID of the session in progress, or 0. Not for use inside that process:
    closing the file here would drop its lock."""
    try:
        with open(LOCK, "r+") as f:
            found = fcntl.fcntl(f, fcntl.F_GETLK, FLOCK.pack(fcntl.F_WRLCK, 0, 0, 0, 0))
    except FileNotFoundError:
        return 0
    kind, _, _, _, pid = FLOCK.unpack(found)
    return 0 if kind == fcntl.F_UNLCK else pid


def leave(seconds=3):
    """End the session, whoever started it, and wait until its gamepad is gone."""
    pid = running()
    if not pid:
        return
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGTERM)
    end = time.monotonic() + seconds
    while running() == pid:
        if time.monotonic() > end:
            raise DeviceError(f"{NAME} does not stop (process {pid})")
        time.sleep(.01)


def run(kb, show=lambda *outputs: None):
    """Drive a gamepad until an exception ends it, such as Ctrl-C or a pulled cable."""
    settings = load()
    with claim(), unmuted_after(kb), contextlib.closing(Gamepad()) as pad:
        kb.io.patience = PATIENCE
        outputs, last, loaded, muted = CENTRE, time.monotonic(), time.monotonic(), []
        while True:
            try:
                if muted != (wanted := settings.slots() if settings.mute else []):
                    pad.set(*CENTRE)  # this takes some tenths of a second
                    mute(kb, wanted)
                    muted = wanted
                target = mix(settings, kb.travel(settings.slots()))
            except Busy:
                outputs = CENTRE  # rather nothing than a throttle that is stuck
            else:
                now = time.monotonic()
                outputs, last = smooth(outputs, target, settings.smoothing, now - last), now
            pad.set(*outputs)
            show(*outputs)
            if time.monotonic() - loaded > RELOAD:  # pick up what the GUI or another terminal saved
                loaded = time.monotonic()
                with contextlib.suppress(ValueError, OSError):
                    settings = load()
            time.sleep(.0005)  # let other tac75he processes have a turn
