"""hidraw transport: one 64-byte feature report, SET a request then GET the reply."""

import contextlib
import fcntl
import glob
import os
import time

VID, PID = 0x3151, 0x502D
REPORT = 64

# Every opcode the driver may send. Anything else raises. Left out on purpose:
# 7F (enter bootloader), AC (flash chip erase) and BA (firmware upload).
ALLOWED = frozenset({
    0x01, 0x03, 0x04, 0x07, 0x09, 0x0A, 0x0B, 0x0C, 0x10, 0x1C, 0x1E, 0x65,
    0x83, 0x84, 0x87, 0x89, 0x8A, 0x8B, 0x8C, 0x8F, 0x90, 0xE5,
})
BIT8 = frozenset({0x07})  # checksum over 8 bytes at byte 8, not 7 at byte 7

WRITE_GAP = 0.010  # the vendor driver waits this long before every report


class DeviceError(Exception):
    """The keyboard is missing, inaccessible, or did not do what was asked."""


class Busy(DeviceError):
    """Another tac75he process kept the keyboard for longer than `patience`."""


def _ioc(nr, size):  # _IOC(READ|WRITE, 'H', nr, size)
    return (3 << 30) | (size << 16) | (0x48 << 8) | nr


def build(payload):
    """Pad a request to 64 bytes and add its checksum."""
    payload = bytes(payload)
    if payload[0] not in ALLOWED:
        raise DeviceError(f"opcode {payload[0]:#04x} is not on the allow-list")
    if len(payload) > REPORT:
        raise ValueError("request longer than one report")
    pkt = bytearray(payload.ljust(REPORT, b"\0"))
    pos = 8 if pkt[0] in BIT8 else 7
    pkt[pos] = 0xFF - (sum(pkt[:pos]) & 0xFF)
    return bytes(pkt)


def find_paths(sysfs="/sys/class/hidraw"):
    """hidraw nodes of the RongYuan configuration interface.

    TAC75 HE boards also ship with a Beiying controller on the same USB ID; its
    descriptor differs, so match the collection and not only the ID.
    """
    found = []
    for node in sorted(glob.glob(f"{sysfs}/hidraw*")):
        try:
            with open(f"{node}/device/uevent") as f:
                if f"HID_ID=0003:{VID:08X}:{PID:08X}" not in f.read():
                    continue
            with open(f"{node}/device/report_descriptor", "rb") as f:
                desc = f.read()
        except OSError:
            continue
        # Usage page FFFF, usage 2, and a 64-byte feature report without an ID.
        if desc.startswith(bytes.fromhex("06ffff0902a101")) and bytes.fromhex("95407508b1") in desc:
            found.append("/dev/" + os.path.basename(node))
    return found


class Hidraw:
    def __init__(self, path=None):
        if path is None:
            paths = find_paths()
            if not paths:
                raise DeviceError("no TAC75 HE (RongYuan controller) found; is it plugged in?")
            path = paths[0]
        self.path = path
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_CLOEXEC)
        except PermissionError:
            raise DeviceError(
                f"no permission to open {path}; install udev/70-tac75he.rules (see README)") from None
        except OSError as e:
            raise DeviceError(f"cannot open {path}: {e.strerror}") from None
        self._depth = 0
        self.patience = None  # seconds to wait for other processes; None: as long as it takes

    def close(self):
        os.close(self.fd)

    @contextlib.contextmanager
    def lock(self):
        """Keep other tac75he processes out: interleaved requests swap replies."""
        if self._depth == 0:
            self._take()
        self._depth += 1
        try:
            yield
        finally:
            self._depth -= 1
            if self._depth == 0:
                fcntl.flock(self.fd, fcntl.LOCK_UN)

    def _take(self):
        if self.patience is None:
            return fcntl.flock(self.fd, fcntl.LOCK_EX)
        end = time.monotonic() + self.patience
        while True:
            try:
                return fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if time.monotonic() > end:
                    raise Busy("another tac75he process is using the keyboard") from None
                time.sleep(.0002)

    def _ioctl(self, nr, buf):
        try:
            fcntl.ioctl(self.fd, _ioc(nr, len(buf)), buf)
        except OSError as e:
            raise DeviceError(f"keyboard I/O failed: {e.strerror}") from None

    def send(self, payload, gap=WRITE_GAP):
        pkt = build(payload)
        with self.lock():
            time.sleep(gap)
            self._ioctl(0x06, bytearray(b"\0" + pkt))
        return pkt

    def query(self, payload, gap=0.001):
        """Send a request and read its reply (ready within about 0.6 ms)."""
        with self.lock():
            self.send(payload, gap)
            time.sleep(0.001)
            prev = None
            for _ in range(20):
                buf = bytearray(REPORT + 1)
                self._ioctl(0x07, buf)
                if buf == prev:  # two equal reads: not caught mid-update
                    return bytes(buf[1:])
                prev = buf
        raise DeviceError("keyboard reply did not settle")
