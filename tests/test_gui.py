import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6")
from fake import FakeTransport  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from tac75he import device, gui  # noqa: E402
from tac75he.device import Keyboard  # noqa: E402
from tac75he.keys import SLOTS, parse_action  # noqa: E402

A, D = SLOTS["a"], SLOTS["d"]


@pytest.fixture
def window(monkeypatch, tmp_path):
    monkeypatch.setattr(device, "COMMIT_WAIT", 0)
    gui.QSettings.setPath(gui.QSettings.Format.NativeFormat, gui.QSettings.Scope.UserScope,
                          str(tmp_path))
    app = QApplication.instance() or QApplication([])
    fake = FakeTransport()
    w = gui.Window(lambda: Keyboard(fake))
    w.fake = fake

    def wait(check):
        end = time.monotonic() + 5
        while not check():
            assert time.monotonic() < end, w.statusBar().currentMessage()
            app.processEvents()
    w.wait = wait
    wait(lambda: w.state)
    yield w
    w.worker.jobs.put(None)


def saved(w):
    w.wait(lambda: w.statusBar().currentMessage().startswith("Saved"))


def test_tune_selected_keys(window):
    window.board.select([A, D])
    window.travel_spins["press"].setValue(.8)
    window.rt.setChecked(True)
    window.travel_spins["rt_press"].setValue(.1)
    window.travel_spins["rt_release"].setValue(.1)
    window.apply_switches()
    saved(window)
    mag = window.fake.mag[0]
    assert mag[0][A] == mag[1][D] == 160 and mag[7][A] == 128 and mag[2][D] == 20
    assert mag[0][SLOTS["w"]] == 400
    window.refresh()
    assert window.board.captions[A] == "0.80 RT"


def test_remap_and_reset(window):
    window.tabs.setCurrentIndex(2)
    window.board.select([A])
    window.remap("ctrl+c")
    saved(window)
    assert window.fake.keys[0, 0][A * 4:A * 4 + 4] == parse_action("ctrl+c")
    assert window.board.captions == {A: "lctrl+c"}
    window.remap(None)
    window.wait(lambda: window.board.captions == {})


def test_bad_input_reports_and_keeps_the_link(window):
    window.board.select([A])
    window.remap("nonsense")
    window.wait(lambda: "nonsense" in window.statusBar().currentMessage())
    assert window.worker.keyboard is not None


def test_light_picture_and_live(window):
    window.effect.setCurrentIndex(window.effect.findData(4))
    window.variant.setCurrentIndex(1)
    window.rainbow.setChecked(True)
    window.apply_light()
    window.wait(lambda: window.fake.led[0] == 4)
    assert window.fake.led[3] == 0x37
    window.board.select([A])
    window.paint_keys()
    window.save_picture()
    window.wait(lambda: window.fake.led[0] == 13)
    assert window.fake.pictures[0][A * 3:A * 3 + 3] == b"\xff\0\0"
    window.fake.travel[A] = 300
    window.live.setChecked(True)
    window.wait(lambda: window.board.depth == {A: 1.5})
    window.live.setChecked(False)
    assert window.board.depth == {}
