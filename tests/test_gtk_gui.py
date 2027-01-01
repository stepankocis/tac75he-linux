import json
import pathlib
import sys
import time

import pytest

gi = pytest.importorskip("gi")
try:
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
except ValueError as e:
    pytest.skip(str(e), allow_module_level=True)
from gi.repository import Adw, GLib, Gtk  # noqa: E402

if not Gtk.init_check():
    pytest.skip("GTK needs a display", allow_module_level=True)
Adw.init()
from fake import FakeTransport  # noqa: E402

from tac75he import device, gtk_board, gtk_gui, steer  # noqa: E402
from tac75he.device import Keyboard  # noqa: E402
from tac75he.keys import NAMES, SLOTS, default_action, parse_action  # noqa: E402
from tac75he.transport import DeviceError  # noqa: E402

A, D, W, F, S = (SLOTS[k] for k in "adwfs")
SWITCHES, ADVANCED, REMAP, LIGHT, MACROS, BOARD, ANALOG = range(7)
HERE = pathlib.Path(__file__).parent


@pytest.fixture
def window(monkeypatch, tmp_path):
    monkeypatch.setattr(device, "COMMIT_WAIT", 0)
    monkeypatch.setattr(gtk_gui, "CONFIG", str(tmp_path / "gtk.json"))
    monkeypatch.setattr(gtk_gui, "STEER", [sys.executable, str(HERE / "fake_steer.py"), "steer"])
    monkeypatch.setattr(steer, "CONFIG", str(tmp_path / "tac75he" / "steer.json"))
    monkeypatch.setattr(steer, "MUTED", str(tmp_path / "tac75he" / "muted.json"))
    monkeypatch.setattr(steer, "LOCK", str(tmp_path / "tac75he-steer.lock"))
    for name, value in (("XDG_CONFIG_HOME", tmp_path), ("XDG_RUNTIME_DIR", tmp_path),
                        ("PYTHONPATH", HERE.parent), ("FAKE_PAD", tmp_path / "pad.log"),
                        ("FAKE_HELD", json.dumps({D: 700, S: 320}))):
        monkeypatch.setenv(name, str(value))
    fake = FakeTransport()
    w = gtk_gui.Window(lambda: Keyboard(fake))
    w.fake = fake

    def wait(check):
        end = time.monotonic() + 5
        while not check():
            assert time.monotonic() < end, w.last_toast
            GLib.MainContext.default().iteration(False)
    w.wait = wait

    def apply(tab):
        w.last_toast = ""
        w.stack.set_visible_child(w.pages[tab])
        assert w.apply.get_sensitive(), w.apply.get_tooltip_text()
        w.apply.emit("clicked")
        wait(lambda: w.last_toast)
    w.press_apply = apply
    wait(lambda: w.state)
    yield w
    w.shut_down()
    w.destroy()


def test_every_key_is_drawn_without_overlap():
    for iso in (False, True):
        places = gtk_board.geometry(iso)
        assert {NAMES[s] for s in places} >= set(SLOTS) - {"iso", "hash", "backslash"}
        boxes = list(places.values())
        for i, (x, y, w) in enumerate(boxes):
            assert x + w <= 16.56 and y + 1 <= 6.56
            for x2, y2, w2 in boxes[:i]:
                assert (x + w <= x2 + 1e-6 or x2 + w2 <= x + 1e-6
                        or y + 1 <= y2 + 1e-6 or y2 + 1 <= y + 1e-6)


def test_arrow_keys_walk_the_board(window):
    board = window.board
    assert board.neighbour(SLOTS["s"], 1, 0) == D
    assert board.neighbour(SLOTS["s"], 0, -1) in (W, SLOTS["e"])
    assert board.neighbour(SLOTS["esc"], -1, 0) == SLOTS["esc"]
    assert board.neighbour(SLOTS["down"], 0, -1) == SLOTS["up"]


def test_only_edited_values_are_written(window):
    mag = window.fake.mag[0]
    mag[6][D] = 100  # D has its own bottom dead zone and must keep it
    page = window.pages[SWITCHES]
    window.board.select([A, D])
    assert not window.apply.get_sensitive()
    page.spins["press"].set_value(.8)
    page.rt.set_active(True)
    window.press_apply(SWITCHES)
    assert mag[0][A] == mag[1][D] == 160 and mag[7][A] == 128 and mag[2][D] == 40
    assert mag[6][A] == 60 and mag[6][D] == 100 and mag[0][W] == 400
    assert window.board.captions[A] == "0.80" and window.board.badges[A] == "RT"
    assert not window.apply.get_sensitive()


def test_edits_survive_growing_the_selection_only(window):
    page = window.pages[SWITCHES]
    window.board.select([A])
    page.spins["press"].set_value(1)
    window.board.select([A, D])
    assert page.spins["press"].get_value() == 1 and page.dirty
    window.board.select([W])
    assert page.spins["press"].get_value() == 2 and not page.dirty


def test_advanced_keys(window):
    page, mode = window.pages[ADVANCED], window.fake.mag[0][7]
    page.kind.set("snap")
    window.board.select([A, D])
    window.press_apply(ADVANCED)
    assert mode[A] == mode[D] == device.MODE_SNAP
    assert window.board.captions[A] == "↔ D"

    window.board.select([F])
    page.kind.set("dks")
    entry, cells = page.steps[0]
    entry.set_text("w")
    cells[0].set_selected(3)
    cells[1].set_selected(2)
    window.press_apply(ADVANCED)
    assert mode[F] == device.MODE_DKS and window.fake.dks[0][F] == bytes((3 | 2 << 2, 0, 0, 0))

    window.board.select([W])
    page.kind.set("modtap")
    page.hold.set_text("lctrl")
    page.tap.set_text("esc")
    window.press_apply(ADVANCED)
    window.board.select([A])
    window.board.select([W])  # what is shown now was read back
    assert (page.kind.get(), page.hold.get_text(), page.tap.get_text()) == ("modtap", "lctrl", "esc")

    page.kind.set("normal")
    window.press_apply(ADVANCED)
    assert mode[W] == 0 and window.fake.keys[0, 0][W * 4:W * 4 + 4] == default_action(W)


def test_remap_reset_and_bad_input(window):
    page = window.pages[REMAP]
    window.stack.set_visible_child(page)
    window.board.select([A])
    page.act.set_text("nonsense")
    window.press_apply(REMAP)
    assert "nonsense" in window.last_toast and window.worker.keyboard and page.dirty
    page.act.set_text("ctrl+c")
    window.press_apply(REMAP)
    assert window.fake.keys[0, 0][A * 4:A * 4 + 4] == parse_action("ctrl+c")
    assert window.board.captions == {A: "lctrl+c"}
    page.reset()
    window.wait(lambda: window.board.captions == {})
    page.layer.set(1)
    page.act.set_text("volup")
    window.press_apply(REMAP)
    assert window.fake.fn[0, 0][A * 4:A * 4 + 4] == parse_action("volup")


def test_light_and_picture(window):
    page = window.pages[LIGHT]
    page.effect.set(4)
    page.variant.set(3)
    page.rainbow.set_active(True)
    window.press_apply(LIGHT)
    assert window.fake.led[0] == 4 and window.fake.led[3] == 0x37
    window.board.select([A])
    page.paint(0xFF0000)
    assert window.board.colors[A] == 0xFF0000 and page.unsaved
    page.save_picture()
    window.wait(lambda: not page.unsaved)
    assert window.fake.led[0] == 13
    assert window.fake.pictures[0][A * 3:A * 3 + 3] == b"\xff\0\0"


def test_macro_and_board_options(window):
    page = window.pages[MACROS]
    page.number.set_value(3)
    page.steps.set_text("tap:a bogus")
    window.stack.set_visible_child(page)
    assert not window.apply.get_sensitive()
    window.wait(lambda: not page.dirty)  # macro 3 has been read
    page.steps.set_text("tap:a")
    window.press_apply(MACROS)
    assert window.worker.keyboard.macro(3)[0][0][:2] == ("down", 4)
    page = window.pages[BOARD]
    page.rate.set(1000)
    page.wasd.set_active(True)
    window.press_apply(BOARD)
    assert window.fake.rate == 3 and window.fake.options[4] == 1


def test_live_depth(window):
    window.fake.travel[A] = 300
    window.live.set_active(True)
    window.wait(lambda: window.board.depth == {A: 1.5})
    window.live.set_active(False)
    assert window.board.depth == {}


def test_profile_switch(window):
    window.profiles[1].set_active(True)
    window.wait(lambda: window.state["profile"] == 1)
    assert window.fake.profile == 1


def test_unplug_and_replug(window, monkeypatch):
    page = window.pages[SWITCHES]
    window.board.select([A])
    page.spins["press"].set_value(.5)
    good = window.fake.query

    def unplugged(*_args, **_kw):
        raise DeviceError("gone")
    monkeypatch.setattr(window.fake, "query", unplugged)
    window.press_apply(SWITCHES)
    window.wait(lambda: window.lost)
    assert window.banner.get_revealed() and not window.content.get_sensitive()
    assert page.dirty == {"press"}  # the edit can be applied again
    monkeypatch.setattr(window.fake, "query", good)
    window.wait(lambda: not window.lost)
    assert window.content.get_sensitive() and not window.banner.get_revealed()


def active_profile(window):
    return [b.get_active() for b in window.profiles].index(True)


def test_profile_3_starts_and_stops_the_gamepad(window, tmp_path):
    steer.save(steer.Settings(**steer.PRESETS["direct"] | {"dead_zone": 0, "full": 3.2}))
    log = tmp_path / "pad.log"
    window.last_toast = ""
    window.profiles[2].set_active(True)
    window.wait(lambda: window.last_toast)
    assert window.last_toast == "Profile 3 (Analog) active" and active_profile(window) == 2
    assert steer.running() and window.fake.profile == 0
    assert window.heading.get_subtitle() == "Firmware 5.02, 8000 Hz, over Profile 1"
    window.wait(lambda: window.analog.wheel.get_value() == 1)
    assert [round(b.get_value(), 2) for b in window.analog.pedals] == [0, .5]

    window.fake.log.clear()
    window.profiles[0].set_active(True)
    window.wait(lambda: window.last_toast == "Profile 1 active")
    assert log.read_text().splitlines() == ["created", "1.00 0.00 0.50", "removed"]
    assert not steer.running() and active_profile(window) == 0
    assert window.fake.log == [], "the keyboard was on profile 1 all along"
    assert window.analog.wheel.get_value() == 0


def test_profile_3_is_dropped_when_it_ends_by_itself(window, monkeypatch):
    monkeypatch.setenv("FAKE_UNPLUG", "30")
    window.profiles[2].set_active(True)
    window.wait(lambda: "No such device" in window.last_toast)
    window.wait(lambda: active_profile(window) == 0)
    monkeypatch.setattr(gtk_gui, "STEER", ["/nowhere/tac75he"])
    window.profiles[2].set_active(True)
    assert active_profile(window) == 0 and "nowhere" in window.last_toast


def test_closing_the_window_ends_profile_3(monkeypatch, window, tmp_path):
    window.profiles[2].set_active(True)
    window.wait(steer.running)
    shut_down = window.shut_down
    monkeypatch.setattr(window, "shut_down", lambda: None)  # the fixture would do it again
    shut_down()
    window.wait(lambda: not steer.running())
    assert (tmp_path / "pad.log").read_text().endswith("removed\n")


def test_changing_ones_mind_leaves_nothing_running(window):
    window.profiles[2].set_active(True)
    process = window.steering
    window.profiles[1].set_active(True)  # before the new process can have started
    window.wait(lambda: window.last_toast == "Profile 2 active")
    window.wait(lambda: process.get_identifier() is None)
    assert not steer.running() and active_profile(window) == 1


def test_a_session_from_a_terminal_is_shown_and_can_be_left(window):
    import subprocess
    process = subprocess.Popen(gtk_gui.STEER, stdout=subprocess.DEVNULL)
    window.wait(lambda: active_profile(window) == 2)
    window.profiles[1].set_active(True)
    window.wait(lambda: window.last_toast == "Profile 2 active")
    assert process.wait(5) == 0 and window.fake.profile == 1


def test_analog_settings(window):
    page = window.pages[ANALOG]
    window.stack.set_visible_child(page)
    assert window.board.badges == {A: "Left", D: "Right", W: "Throttle", S: "Brake"}
    assert page.preset.get() == "racing" and not window.apply.get_sensitive()
    page.preset.set("quick")
    assert page.spins["full"].get_value() == 1.8 and page.preset.get() == "quick"
    page.spins["curve"].set_value(1.3)
    assert page.preset.get() is None
    page.keys["left"].set("d")
    window.press_apply(ANALOG)
    assert "different keys" in window.last_toast and page.dirty
    page.keys["left"].set("left")
    assert window.board.badges[SLOTS["left"]] == "Left"
    window.press_apply(ANALOG)
    assert window.last_toast == "Saved on this PC" and not page.dirty
    assert steer.load() == steer.Settings("left", **steer.PRESETS["quick"] | {"curve": 1.3})
    pathlib.Path(steer.CONFIG).write_text("{")
    window.refresh()
    assert page.preset.get() == "racing" and "steer.json" in page.response.get_description()


def test_the_typing_switch_applies_at_once_and_alone(window):
    page = window.pages[ANALOG]
    window.stack.set_visible_child(page)
    page.spins["curve"].set_value(2.5)
    page.mute.set_active(True)
    assert "stop typing" in window.last_toast
    assert steer.load() == steer.Settings(mute=True), "the unsaved curve is not part of it"
    assert page.spins["curve"].get_value() == 2.5 and page.dirty
    window.press_apply(ANALOG)
    assert steer.load() == steer.Settings(mute=True, curve=2.5)
    page.mute.set_active(False)
    assert steer.load() == steer.Settings(curve=2.5)


def test_reconnecting_repairs_switched_off_keys(window):
    steer.mute(Keyboard(window.fake), [A, D])
    assert not any(window.fake.keys[0, 0][A * 4:A * 4 + 4])
    window.reload()
    window.wait(lambda: not pathlib.Path(steer.MUTED).exists())
    assert window.fake.keys[0, 0][A * 4:A * 4 + 4] == default_action(A)
