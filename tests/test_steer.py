import dataclasses
import json
import os
import pathlib
import signal
import struct
import subprocess
import sys
import time

import pytest
from fake import FakeTransport

from tac75he import cli, device, steer, transport
from tac75he.device import Keyboard
from tac75he.keys import SLOTS, default_action, parse_action
from tac75he.steer import PRESETS, Settings, mix, smooth
from tac75he.transport import Busy, DeviceError

A, D, W, S = (SLOTS[k] for k in "adws")
HERE = pathlib.Path(__file__).parent
LINEAR = Settings(dead_zone=.5, full=2.5, curve=1, smoothing=0)


@pytest.fixture(autouse=True)
def own_files(monkeypatch, tmp_path):
    """Keep away from the user's settings and from a session they may have running."""
    monkeypatch.setattr(steer, "CONFIG", str(tmp_path / "tac75he" / "steer.json"))
    monkeypatch.setattr(steer, "MUTED", str(tmp_path / "tac75he" / "muted.json"))
    monkeypatch.setattr(steer, "LOCK", str(tmp_path / "tac75he-steer.lock"))
    monkeypatch.setattr(device, "COMMIT_WAIT", 0)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("PYTHONPATH", str(HERE.parent))
    monkeypatch.setenv("FAKE_PAD", str(tmp_path / "pad.log"))


def depths(a=0, d=0, w=0, s=0):
    return {A: a, D: d, W: w, S: s}


# -- mapping -------------------------------------------------------------------

@pytest.mark.parametrize("held, outputs", [
    ({}, (0, 0, 0)),
    ({"d": .5}, (0, 0, 0)),           # still inside the dead zone
    ({"d": 1.5}, (.5, 0, 0)),
    ({"a": 1.5}, (-.5, 0, 0)),
    ({"d": 2.5}, (1, 0, 0)),
    ({"a": 3.4}, (-1, 0, 0)),         # deeper than "fully pressed"
    ({"a": 2.5, "d": 1.5}, (-.5, 0, 0)),
    ({"a": 3.4, "d": 3.4}, (0, 0, 0)),
    ({"w": 2, "s": 1}, (0, .75, .25)),
])
def test_depth_to_axes(held, outputs):
    assert mix(LINEAR, depths(**held)) == pytest.approx(outputs)


def test_curve_is_fine_around_the_centre_and_keeps_the_ends():
    settings = Settings(dead_zone=.5, full=2.5, curve=2, smoothing=0)
    assert mix(settings, depths(a=1.5, w=1.5)) == pytest.approx((-.25, .25, 0))
    assert mix(settings, depths(a=2.5, d=1.5))[0] == pytest.approx(-.25)
    assert mix(settings, depths(d=2.5, s=2.5)) == (1, 0, 1)


def test_other_keys_can_be_bound():
    settings = Settings("left", "right", "up", "down", dead_zone=0, full=2, curve=1)
    slots = [SLOTS[k] for k in ("left", "right", "up", "down")]
    assert mix(settings, dict(zip(slots, (0, 1, 2, .5)))) == pytest.approx((.5, 1, .25))


def test_smoothing():
    assert smooth((0, 0, 0), (1, 1, 0), 0, .003) == (1, 1, 0)
    after = smooth((0, 0, 0), (1, 0, 0), 50, .05)
    assert after[0] == pytest.approx(.632, abs=.001) and after[1:] == (0, 0)
    now = (1, 1, -1)
    for _ in range(200):
        now = smooth(now, (0, 0, 0), 20, .003)
    assert now == (0, 0, 0)  # really centred, not nearly


# -- settings ------------------------------------------------------------------

def test_presets():
    assert Settings().preset() == "racing"
    for name, values in PRESETS.items():
        assert Settings(**values).preset() == name
    assert Settings(curve=1.1).preset() is None


def test_settings_are_remembered_on_this_pc():
    assert steer.load() == Settings()
    steer.save(Settings("left", "right", "up", "down", **PRESETS["smooth"]))
    assert steer.load() == Settings("left", "right", "up", "down", **PRESETS["smooth"])


@pytest.mark.parametrize("bad", [
    {"left": "nokey"}, {"left": "d"}, {"left": 5}, {"left": []}, {"curve": 0}, {"full": "2"},
    {"dead_zone": float("nan")}, {"colour": 1}, {"mute": 1}])
def test_bad_settings_are_named(bad, tmp_path):
    steer.save(Settings())
    path = pathlib.Path(steer.CONFIG)
    path.write_text(json.dumps(json.loads(path.read_text()) | bad))
    with pytest.raises(ValueError, match="steer.json"):
        steer.load()


# -- a session, in this process ------------------------------------------------

class Pad:
    """Keeps the outputs, and after each one runs the next step of the test's script."""

    def __init__(self, script):
        self.script, self.seen, self.closed = script, [], False

    def set(self, *outputs):
        self.seen.append(outputs)
        next(self.script)

    def close(self):
        self.closed = True


@pytest.fixture
def session(monkeypatch):
    def run(script, error=KeyboardInterrupt, mute=False, fake=None):
        steer.save(dataclasses.replace(LINEAR, mute=mute))
        fake = fake or FakeTransport()
        fake.log.clear()
        kb, pad = Keyboard(fake), Pad(script(fake))
        monkeypatch.setattr(steer, "Gamepad", lambda: pad)
        with pytest.raises(error):
            steer.run(kb)
        assert pad.closed
        assert mute or fake.log == [], "steering must not write unless asked to"
        return pad.seen
    return run


def test_keys_drive_the_gamepad(session):
    def script(fake):
        fake.travel[D], fake.travel[W] = 300, 500  # 1.5 and 2.5 mm
        yield
        fake.travel[D] = 0
        yield
        raise KeyboardInterrupt
    assert session(script) == [(0, 0, 0), (.5, 1, 0), (0, 1, 0)]


def test_only_the_pages_with_bound_keys_are_read(monkeypatch):
    fake, pages = FakeTransport(), []
    query = fake.query
    monkeypatch.setattr(fake, "query", lambda p, gap=0: (pages.append(p[3:]), query(p, gap))[1])
    kb = Keyboard(fake)
    fake.travel[A], fake.travel[SLOTS["right"]] = 200, 600
    for keys, want in (("a", [0]), (("right",), [2]), (("a", "right"), [0, 2])):
        pages.clear()
        depth = kb.travel([SLOTS[k] for k in keys])
        assert sorted(p[0] for p in pages) == want
        assert depth == {SLOTS[k]: {"a": 1, "right": 3}[k] for k in keys}
    assert len(kb.travel()) == 85


def test_unplugging_ends_the_session(session):
    def script(fake):
        fake.travel[W] = 500

        def unplugged(*_):
            raise DeviceError("gone")
        fake.query = unplugged
        yield
    session(script, error=DeviceError)


def test_a_blocked_keyboard_centres_the_gamepad(session):
    def script(fake):
        fake.travel[W] = 500
        yield
        query = fake.query

        def busy(*_):
            raise Busy("calibrating")
        fake.query = busy
        yield
        fake.query = query
        yield
        raise KeyboardInterrupt
    assert session(script) == [(0, 0, 0), (0, 1, 0), (0, 0, 0), (0, 1, 0)]


def test_saved_changes_apply_at_once(session, monkeypatch):
    monkeypatch.setattr(steer, "RELOAD", 0)

    def script(fake):
        fake.travel[D] = 300
        yield
        steer.save(Settings(**PRESETS["direct"] | {"full": 1.5}))
        yield
        pathlib.Path(steer.CONFIG).write_text("{")  # broken: keep the last good ones
        yield
        yield
        raise KeyboardInterrupt
    assert [round(s, 2) for s, _, _ in session(script)] == [0, .5, 1, 1, 1]


def test_waiting_for_the_keyboard_can_be_limited(tmp_path):
    node = tmp_path / "hidraw"
    node.touch()
    one, two = transport.Hidraw(str(node)), transport.Hidraw(str(node))
    two.patience = .02
    with one.lock():
        with pytest.raises(Busy), two.lock():
            pass
    with two.lock(), two.lock():
        pass
    one.close()
    two.close()


# -- keys that stop typing -----------------------------------------------------

def action(fake, slot, profile=0, sub=0):
    return bytes(fake.keys[profile, sub][slot * 4:slot * 4 + 4])


def everything(fake):
    return {k: bytes(v) for k, v in fake.keys.items()}


def test_muted_keys_come_back(session):
    fake = FakeTransport()
    Keyboard(fake).set_mod_tap(A, parse_action("ctrl"), parse_action("a"))  # uses two layers
    Keyboard(fake).set_keys(0, {S: bytes(4)})  # off already, and to stay so
    before = everything(fake)

    def script(fake):
        yield  # centred before the keys go off
        for slot in (A, D, W, S):
            assert not any(any(action(fake, slot, sub=sub)) for sub in range(4))
        assert action(fake, SLOTS["q"]) == default_action(SLOTS["q"])
        assert action(fake, W, profile=1) == default_action(W)
        fake.travel[W] = 500
        yield
        yield
        raise KeyboardInterrupt

    assert session(script, mute=True, fake=fake)[-1] == (0, 1, 0)
    assert everything(fake) == before and not os.path.exists(steer.MUTED)


def test_an_unplugged_keyboard_is_repaired_when_it_is_back():
    fake = FakeTransport()
    kb, before = Keyboard(fake), everything(fake)
    steer.mute(kb, [A, D])
    good = fake.query

    def unplugged(*_):
        raise DeviceError("gone")
    fake.query = unplugged
    with pytest.raises(DeviceError):
        steer.unmute(kb)
    assert os.path.exists(steer.MUTED)
    fake.query = good
    with pytest.raises(ValueError, match="backup"):
        steer.backup(kb)
    steer.repair(kb)
    assert everything(fake) == before
    assert steer.backup(kb)["format"] == 1


def test_every_point_of_failure_can_be_repaired():
    """Cut the connection after each single transfer of switching off and on again."""
    for cut in range(1000):
        fake = FakeTransport()
        kb, before = Keyboard(fake), everything(fake)
        left = [cut]

        def limited(original):
            def call(*args):
                left[0] -= 1
                if left[0] < 0:
                    raise DeviceError("gone")
                return original(*args)
            return call
        query, send = fake.query, fake.send
        fake.query, fake.send = limited(query), limited(send)
        try:
            steer.mute(kb, [A, D, W, S])
            steer.unmute(kb)
        except DeviceError:
            fake.query, fake.send = query, send
            steer.repair(kb)
            assert everything(fake) == before, cut
            assert not os.path.exists(steer.MUTED)
        else:
            break
    assert 50 < cut < 999


def test_a_second_mute_never_forgets_the_originals():
    fake = FakeTransport()
    kb, before = Keyboard(fake), everything(fake)
    steer.mute(kb, [A, D])  # crashed here
    steer.mute(kb, [D, W])
    assert action(fake, A) == default_action(A) and not any(action(fake, D) + action(fake, W))
    steer.mute(kb, [])
    assert everything(fake) == before


def test_keys_changed_meanwhile_keep_the_change():
    fake = FakeTransport()
    kb = Keyboard(fake)
    steer.mute(kb, [A, D])
    kb.set_keys(0, {A: parse_action("esc")})
    kb.set_profile(1)  # the keys belong to the profile that was active before
    steer.unmute(kb)
    assert action(fake, A) == parse_action("esc") and action(fake, D) == default_action(D)
    assert action(fake, A, profile=1) == default_action(A)


# -- the virtual gamepad -------------------------------------------------------

def test_gamepad_events(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(steer.fcntl, "ioctl",
                        lambda fd, request, arg=0: calls.append((request, arg)))
    device = tmp_path / "uinput"
    device.touch()
    pad = steer.Gamepad(str(device))
    assert calls[-1][0] == steer.UI_DEV_CREATE
    setup = {struct.unpack("=H2x6i", a)[0]: struct.unpack("=H2x6i", a)[1:] for r, a in calls
             if r == steer.UI_ABS_SETUP}
    assert setup[steer.ABS_X] == (0, -32768, 32767, 0, 0, 0)
    assert setup[steer.ABS_RZ] == (0, 0, 255, 0, 0, 0)
    pad.set(-1, .5, 0)
    pad.set(-1, .5, 0)  # nothing new, nothing sent
    pad.close()
    raw = device.read_bytes()
    events = [steer.EVENT.unpack_from(raw, i)[2:] for i in range(0, len(raw), steer.EVENT.size)]
    assert events == [(3, steer.ABS_X, -32767), (3, steer.ABS_RZ, 128), (0, 0, 0),
                      (3, steer.ABS_X, 0), (3, steer.ABS_RZ, 0), (0, 0, 0)]
    assert calls[-1][0] == steer.UI_DEV_DESTROY


def test_missing_permission_says_what_to_do(tmp_path):
    with pytest.raises(DeviceError, match="modprobe uinput"):
        steer.Gamepad(str(tmp_path / "none"))
    device = tmp_path / "uinput"
    device.touch(0o000)
    with pytest.raises(DeviceError, match="make udev-gamepad"):
        steer.Gamepad(str(device))


# -- the command, as its own process -------------------------------------------

@pytest.fixture
def start(monkeypatch, tmp_path):
    started = []

    def run(*args, held=None, unplug=None):
        monkeypatch.setenv("FAKE_HELD", json.dumps(held or {}))
        monkeypatch.setenv("FAKE_UNPLUG", str(unplug or 10**9))
        process = subprocess.Popen([sys.executable, HERE / "fake_steer.py", *args], text=True,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   # a test run started with & has Ctrl-C ignored
                                   preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        started.append(process)
        return process
    yield run
    for process in started:
        process.kill()
        process.communicate()


def wait(check):
    end = time.monotonic() + 5
    while not check():
        assert time.monotonic() < end
        time.sleep(.01)


def pad_log(tmp_path):
    path = tmp_path / "pad.log"
    return path.read_text().splitlines() if path.exists() else []


@pytest.mark.parametrize("command", [("steer",), ("profile", "3")])
@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_a_signal_ends_the_command_cleanly(start, tmp_path, command, number):
    steer.save(LINEAR)
    process = start(*command, held={D: 500, W: 300})
    assert process.stdout.readline() == "steering +1.00  throttle 0.50  brake 0.00\n"
    assert steer.running() == process.pid
    process.send_signal(number)
    _, error = process.communicate(timeout=5)
    assert (process.returncode, error) == (0, "")
    assert pad_log(tmp_path) == ["created", "1.00 0.50 0.00", "removed"]
    assert not steer.running()


def test_unplugging_ends_the_command_with_an_error(start, tmp_path):
    process = start("steer", held={D: 500}, unplug=20)
    _, error = process.communicate(timeout=5)
    assert process.returncode == 1 and "No such device" in error
    assert pad_log(tmp_path)[-1] == "removed"


def test_a_killed_session_leaves_no_lock(start):
    process = start("steer")
    wait(steer.running)
    process.kill()
    process.wait()
    assert not steer.running()


def test_one_session_at_a_time_and_leaving_it(start, tmp_path, monkeypatch, capsys):
    process = start("steer")
    wait(steer.running)
    second = start("steer")
    assert "already running" in second.communicate(timeout=5)[1] and second.returncode == 1

    fake = FakeTransport()
    monkeypatch.setattr(cli, "Keyboard", lambda: Keyboard(fake))
    cli.main(["profile"])
    assert capsys.readouterr().out == "profile 1, under Profile 3 (Analog)\n"
    cli.main(["steer", "--preset", "quick", "--left", "left", "--right", "right"])
    assert "uses it now" in capsys.readouterr().out
    assert steer.load() == Settings("left", "right", **PRESETS["quick"])

    cli.main(["profile", "2"])
    assert process.wait(timeout=5) == 0 and pad_log(tmp_path)[-1] == "removed"
    assert fake.profile == 1 and capsys.readouterr().out == "profile 2\n"


OFF = [f"key {s} 00000000" for s in (A, D, W, S)]
ON = [f"key {s} {default_action(s).hex()}" for s in (A, D, W, S)]


def test_a_muted_session_cleans_up_even_when_rushed(start, tmp_path):
    steer.save(dataclasses.replace(LINEAR, mute=True))
    process = start("steer")
    process.stdout.readline()
    assert os.path.exists(steer.MUTED)
    fake = FakeTransport()
    steer.repair(Keyboard(fake))  # another command meanwhile leaves the session's keys alone
    assert fake.log == [] and os.path.exists(steer.MUTED)
    for _ in range(20):
        process.send_signal(signal.SIGTERM)
    assert process.wait(5) == 0
    assert pad_log(tmp_path) == ["created", *OFF, "removed", *ON]
    assert not os.path.exists(steer.MUTED)


def test_muting_can_be_switched_while_it_runs(start, tmp_path, monkeypatch):
    steer.save(LINEAR)
    process = start("steer")
    process.stdout.readline()
    monkeypatch.setattr(cli, "Keyboard", lambda: Keyboard(FakeTransport()))
    cli.main(["steer", "--mute"])
    wait(lambda: pad_log(tmp_path) == ["created", *OFF])
    cli.main(["steer", "--no-mute"])
    wait(lambda: pad_log(tmp_path) == ["created", *OFF, *ON])
    steer.leave()
    assert process.wait(5) == 0


def test_the_next_command_repairs_after_a_crash(start, monkeypatch):
    steer.save(dataclasses.replace(LINEAR, mute=True))
    process = start("steer")
    process.stdout.readline()
    process.kill()
    process.wait()
    fake = FakeTransport()
    for slot in (A, D, W, S):  # as the crash left them
        fake.keys[0, 0][slot * 4:slot * 4 + 4] = bytes(4)
    monkeypatch.setattr(cli, "Keyboard", lambda: Keyboard(fake))
    cli.main(["profile"])
    assert everything(fake) == everything(FakeTransport())


def test_settings_from_the_command_line(monkeypatch, capsys):
    monkeypatch.setattr(cli, "Keyboard", lambda: Keyboard(FakeTransport()))
    cli.main(["steer", "--no-start", "--preset", "smooth", "--curve", "1.2", "--brake", "SPACE"])
    assert steer.load() == Settings(brake="space", **PRESETS["smooth"] | {"curve": 1.2})
    assert "custom: dead zone 0.3 mm" in capsys.readouterr().out
    for bad in (["--curve", "9"], ["--left", "wasd"], ["--left", "d"]):
        with pytest.raises(SystemExit):
            cli.main(["steer", "--no-start", *bad])
    assert steer.load().curve == 1.2
