"""In-memory TAC75 HE that answers the way the real board was observed to."""

import contextlib

from tac75he.keys import NAMES, default_action
from tac75he.transport import DeviceError, build

WIDTH = {5: 1, 7: 1, 9: 1, 251: 1, 252: 1}


class FakeTransport:
    def __init__(self, device_id=2782, firmware=0x0502):
        self.head = bytes((0x8F, *device_id.to_bytes(4, "little"), 0, 0,
                           firmware & 255, firmware >> 8))
        self.log = []
        self.drop = 0  # lose this many writes
        self.lag = 0  # answer this many keymap page reads from before the last write
        self.profile, self.rate = 0, 0
        self.options = bytearray(5)
        self.led = bytes((1, 2, 4, 8, 250, 255, 250))
        base = b"".join(default_action(s) for s in range(128))
        self.keys = {(p, sub): bytearray(base if sub == 0 else 512)
                     for p in range(2) for sub in range(4)}
        self.fn = {(o, n): bytearray(512) for o in range(2) for n in range(2)}
        defaults = {0: 400, 1: 400, 6: 60, 9: 255}
        self.mag = [{op: [defaults.get(op, 0)] * 128
                     for op in (0, 1, 2, 3, 4, 5, 6, 7, 9, 251, 252)} for _ in range(2)]
        self.dks = [[bytes(4)] * 128 for _ in range(2)]
        self.macros = bytearray(b"\xff" * 0x4000)
        self.pictures = [bytearray(b"\xff" * 384) for _ in range(5)]
        self.committed = True
        self.travel = [0] * 128

    def close(self):
        pass

    @contextlib.contextmanager
    def lock(self):
        yield

    def send(self, payload, gap=0):
        p = build(payload)
        self.log.append(p)
        if self.drop:
            self.drop -= 1
            return p
        op = p[0]
        if op == 0x04:
            self.profile = p[1]
        elif op == 0x03:
            self.rate = p[2]
        elif op == 0x07:
            self.led = p[1:8]
        elif op == 0x09:
            self.options[1:5] = p[2:6]
        elif op == 0x0A:
            self.old = bytes(self.keys[p[1], p[6]])
            self.stale = self.lag
            self.keys[p[1], p[6]][p[2] * 4:p[2] * 4 + 4] = p[8:12]
        elif op == 0x10:
            self.fn[p[1], p[2]][p[3] * 4:p[3] * 4 + 4] = p[8:12]
        elif op == 0x0B:
            at = p[1] * 256 + p[2] * 56
            size = min(56, 256 - p[2] * 56)
            self.macros[at:at + size] = p[8:8 + size]
        elif op == 0x0C:
            self.pictures[p[1]][p[3] * 56:p[3] * 56 + p[4]] = p[8:8 + p[4]]
        elif op == 0x65:
            assert p[2] == 0 and p[3] < 126
            if p[1] == 8:
                self.dks[self.profile][p[3]] = p[8:12]
            else:
                self.mag[self.profile][p[1]][p[3]] = int.from_bytes(
                    p[8:8 + WIDTH.get(p[1], 2)], "little")
            self.committed = bool(p[4])
        return p

    def query(self, payload, gap=0):
        p = build(payload)
        op = p[0]
        if op == 0x8F:
            return self.head.ljust(64, b"\0")
        if op == 0x84:
            return bytes((op, self.profile)).ljust(64, b"\0")
        if op == 0x83:
            return bytes((op, 0, self.rate)).ljust(64, b"\0")
        if op == 0x87:
            return bytes((op, *self.led)).ljust(64, b"\0")
        if op == 0x89:
            return bytes((op, *self.options)).ljust(64, b"\0")
        if op == 0x8A and getattr(self, "stale", 0):
            self.stale -= 1
            return self.old[p[3] * 64:p[3] * 64 + 64]
        if op == 0x8A:
            return bytes(self.keys[p[1], p[4]][p[3] * 64:p[3] * 64 + 64])
        if op == 0x90:
            return bytes(self.fn[p[1], p[2]][p[4] * 64:p[4] * 64 + 64])
        if op == 0x8B:  # firmware bug: 512-byte stride on reads
            at = p[1] * 512 + p[2] * 64
            return bytes(self.macros[at:at + 64])
        if op == 0x8C:
            return bytes(self.pictures[p[1]][p[3] * 64:p[3] * 64 + 64])
        if op == 0xE5:
            if p[1] == 10:
                data = bytes(self.dks[self.profile][s][a] for a in range(4) for s in range(128))
            else:
                column = self.travel if p[1] == 254 else self.mag[self.profile][p[1]]
                data = b"".join(v.to_bytes(WIDTH.get(p[1], 2), "little") for v in column)
            return data[p[3] * 64:p[3] * 64 + 64].ljust(64, b"\0")
        raise DeviceError(f"unhandled {op:#x}")


assert len(NAMES) == 85
