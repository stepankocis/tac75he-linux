"""The tac75he command with a simulated keyboard and gamepad, for tests that need a process.

The environment says which keys are held (FAKE_HELD, {slot: counts}), after how many requests
the cable is pulled (FAKE_UNPLUG) and where to log what the gamepad did (FAKE_PAD).
"""

import json
import os
import sys

from fake import FakeTransport

from tac75he import cli, steer
from tac75he.device import Keyboard
from tac75he.transport import DeviceError


def log(text):
    with open(os.environ["FAKE_PAD"], "a") as f:
        f.write(text + "\n")


class Transport(FakeTransport):
    left = int(os.environ.get("FAKE_UNPLUG", 10**9))

    def send(self, payload, gap=0):
        if payload[0] == 0x0A:
            log(f"key {payload[2]} {bytes(payload[8:12]).hex()}")
        return super().send(payload, gap)

    def query(self, payload, gap=0):
        self.left -= 1
        if self.left < 0:
            raise DeviceError("keyboard I/O failed: No such device")
        return super().query(payload, gap)


class Pad:
    def __init__(self):
        log("created")
        self.last = steer.CENTRE

    def set(self, *outputs):
        if outputs != self.last:
            self.last = outputs
            log(" ".join(f"{v:.2f}" for v in outputs))

    def close(self):
        log("removed")


fake = Transport()
for slot, counts in json.loads(os.environ.get("FAKE_HELD", "{}")).items():
    fake.travel[int(slot)] = counts
cli.Keyboard = lambda: Keyboard(fake)
steer.Gamepad = Pad
cli.main()
