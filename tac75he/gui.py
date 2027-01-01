"""Graphical configurator. All device access happens on one worker thread."""

import json
import queue
import sys
import threading

from PyQt6.QtCore import QObject, QRectF, QSettings, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog,
    QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton,
    QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from . import device, macros
from .device import EFFECTS, LIMITS, MODE_NAMES, RAPID_TRIGGER, SWITCHES, Keyboard, Light
from .keys import (
    FUNCTIONS, GROUPS, HID, LAYOUT_ANSI, LAYOUT_ISO, NAMES, SLOTS, default_action, format_action,
    parse_action)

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
ACCENT = QColor("#e8743b")


class Worker(QObject):
    """Runs jobs against the keyboard in order, reconnecting when needed."""

    done = pyqtSignal(object, object)
    failed = pyqtSignal(str)

    def __init__(self, connect=Keyboard):
        super().__init__()
        self.jobs = queue.Queue()
        self.connect_device = connect
        self.keyboard = None
        self.done.connect(lambda callback, result: callback(result))
        threading.Thread(target=self._run, daemon=True).start()

    def submit(self, job, callback=lambda result: None):
        self.jobs.put((job, callback))

    def _run(self):
        while (item := self.jobs.get()) is not None:
            job, callback = item
            try:
                if self.keyboard is None:
                    self.keyboard = self.connect_device()
                result = job(self.keyboard)
            except ValueError as e:  # a rejected setting, the link is fine
                self.failed.emit(str(e))
            except Exception as e:
                if self.keyboard is not None:
                    self.keyboard.close()
                    self.keyboard = None
                self.failed.emit(str(e))
            else:
                self.done.emit(callback, result)


class Board(QWidget):
    """The keyboard picture. Click, Ctrl-click or drag to select keys."""

    selected = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(880, 340)
        self.selection, self.captions, self.colors, self.depth = set(), {}, {}, {}
        self.drag = None
        self.set_layout(LAYOUT_ANSI)

    def set_layout(self, rows):
        self.caps = {}
        for y, row in enumerate(rows):
            x = 0
            for item in row:
                if isinstance(item, (int, float)):
                    x += item
                    continue
                name, width = (item, 1) if isinstance(item, str) else item
                self.caps[SLOTS[name]] = QRectF(x, y + (.2 if y else 0), width, 1)
                x += width
        self.selection &= set(self.caps)
        self.update()

    def unit(self):
        return min(self.width() / 16, self.height() / 6.2)

    def rect_of(self, slot):
        u, r = self.unit(), self.caps[slot]
        left = (self.width() - 16 * u) / 2
        return QRectF(left + r.x() * u + 2, r.y() * u + 2, r.width() * u - 4, r.height() * u - 4)

    def slot_at(self, point):
        return next((s for s in self.caps if self.rect_of(s).contains(point)), None)

    def select(self, slots):
        self.selection = set(slots) & set(self.caps)
        self.update()
        self.selected.emit()

    def mousePressEvent(self, event):
        slot = self.slot_at(event.position())
        keep = event.modifiers() & (Qt.KeyboardModifier.ControlModifier
                                    | Qt.KeyboardModifier.ShiftModifier)
        base = set(self.selection) if keep else set()
        self.drag = (event.position(), base)
        self.select(base ^ {slot} if slot is not None else base)

    def mouseMoveEvent(self, event):
        if self.drag:
            start, base = self.drag
            if (event.position() - start).manhattanLength() > 8:
                area = QRectF(start, event.position()).normalized()
                self.select(base | {s for s in self.caps if area.intersects(self.rect_of(s))})

    def mouseReleaseEvent(self, event):
        self.drag = None

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette, small = self.palette(), self.font()
        small.setPixelSize(max(9, int(self.unit() * .2)))
        big = self.font()
        big.setPixelSize(max(11, int(self.unit() * .27)))
        for slot in self.caps:
            r = self.rect_of(slot)
            on = slot in self.selection
            p.setPen(QPen(ACCENT, 2.5) if on else QPen(palette.mid().color(), 1))
            p.setBrush(palette.button())
            p.drawRoundedRect(r, 6, 6)
            if depth := self.depth.get(slot, 0):
                share = min(1, depth / 3.5)
                fill = QColor(ACCENT)
                fill.setAlpha(110)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(fill)
                p.drawRoundedRect(r.adjusted(2, r.height() * (1 - share), -2, -2), 4, 4)
            if slot in self.colors:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor.fromRgb(self.colors[slot]))
                p.drawRoundedRect(QRectF(r.x() + 7, r.bottom() - 10, r.width() - 14, 5), 2, 2)
            name = NAMES[slot]
            p.setPen(palette.buttonText().color())
            p.setFont(big)
            p.drawText(r.adjusted(7, 4, -3, 0), Qt.AlignmentFlag.AlignLeft,
                       CAPS.get(name, name.capitalize()))
            caption = f"{depth:.2f}" if depth else self.captions.get(slot, "")
            p.setFont(small)
            p.setPen(ACCENT if depth else palette.buttonText().color())
            fitted = p.fontMetrics().elidedText(caption, Qt.TextElideMode.ElideRight,
                                                int(r.width() - 10))
            p.drawText(r.adjusted(7, 0, -3, -6),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, fitted)
        if self.drag:
            self.update()


def read_state(kb):
    profile = kb.profile()
    return {
        "firmware": kb.firmware, "scale": kb.scale, "profile": profile, "rate": kb.rate(),
        "options": kb.options(), "light": kb.light(), "columns": kb.columns(),
        "keys": [kb.keymap(profile) if fn is None else kb.fn_keymap(*fn) for _, fn in LAYERS],
    }


def combo(items):
    box = QComboBox()
    for text, data in items:
        box.addItem(text, data)
    return box


def button(text, clicked, tip=""):
    b = QPushButton(text)
    b.clicked.connect(lambda: clicked())
    b.setToolTip(tip)
    return b


def row(*widgets):
    box = QHBoxLayout()
    for w in widgets:
        box.addStretch() if w is None else box.addWidget(w)
    return box


class Window(QMainWindow):
    def __init__(self, connect=Keyboard):
        super().__init__()
        self.setWindowTitle("Akko TAC75 HE")
        self.settings = QSettings("tac75he", "gui")
        self.state, self.picture, self.live_busy = None, {}, False
        self.worker = Worker(connect)
        self.worker.failed.connect(self.show_error)

        self.board = Board()
        self.board.selected.connect(self.selection_changed)
        self.profile = QButtonGroup(self)
        header = QHBoxLayout()
        for i in range(device.PROFILES):
            b = QPushButton(f"Profile {i + 1}")
            b.setCheckable(True)
            self.profile.addButton(b, i)
            header.addWidget(b)
        self.profile.idClicked.connect(lambda i: self.write(lambda kb: kb.set_profile(i)))
        header.addSpacing(16)
        for text, group in (("All", "all"), ("WASD", "wasd"), ("Arrows", "arrows"),
                            ("Letters", "letters")):
            header.addWidget(button(text, lambda g=group: self.board.select(
                SLOTS[k] for k in GROUPS[g]), "Select these keys"))
        header.addWidget(button("None", lambda: self.board.select([])))
        header.addStretch()
        self.live = QCheckBox("Live key depth")
        header.addWidget(self.live)
        iso = QCheckBox("ISO layout")
        iso.toggled.connect(self.set_iso)
        header.addWidget(iso)
        header.addWidget(button("Reload", self.reload))

        self.tabs = QTabWidget()
        for title, build in (("Switches", self.switch_tab), ("Advanced keys", self.advanced_tab),
                             ("Remap", self.remap_tab), ("Lighting", self.light_tab),
                             ("Macros", self.macro_tab), ("Keyboard", self.board_tab)):
            page = QWidget()
            page.setLayout(build())
            self.tabs.addTab(page, title)
        self.tabs.currentChanged.connect(lambda _: self.refresh())

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.addLayout(header)
        layout.addWidget(self.board, 1)
        layout.addWidget(self.tabs)
        self.setCentralWidget(body)
        iso.setChecked(self.settings.value("iso", False, bool))

        self.timer = QTimer(self, interval=30)
        self.timer.timeout.connect(self.poll_travel)
        self.live.toggled.connect(self.toggle_live)
        self.tabs.setEnabled(False)
        self.reload()

    # -- plumbing --------------------------------------------------------------

    def write(self, job, done="Saved on the keyboard"):
        """Run a change, then reread everything so the window shows the truth."""
        self.statusBar().showMessage("Writing...")

        def run(kb):
            job(kb)
            return read_state(kb)

        def finished(state):
            self.load(state)
            self.statusBar().showMessage(done, 4000)

        self.worker.submit(run, finished)

    def reload(self):
        self.worker.submit(read_state, self.load)
        self.load_picture()
        self.load_macro()

    def show_error(self, text):
        self.live_busy = False
        self.live.setChecked(False)
        self.statusBar().showMessage(f"Error: {text}")
        if self.state:  # put the controls back to what the keyboard last reported
            self.load(self.state)

    def load(self, state):
        self.state = state
        self.tabs.setEnabled(True)
        self.profile.button(state["profile"]).setChecked(True)
        o = state["options"]
        self.rate.setCurrentIndex(self.rate.findData(state["rate"]))
        self.fn_layer.setCurrentIndex(o["fn_layer"])
        self.stability.setCurrentIndex(self.stability.findData(o["rt_stability"]))
        self.wasd.setChecked(o["wasd_swap"])
        self.mistouch.setChecked(o["anti_mistouch"])
        self.version.setText(f"Firmware {state['firmware'] >> 8:x}.{state['firmware'] & 255:02x}")
        self.load_light(state["light"])
        self.selection_changed()
        self.refresh()

    def chosen(self, count=None):
        slots = sorted(self.board.selection)
        if not slots or count and len(slots) != count:
            self.statusBar().showMessage(
                f"Select exactly {count} key{'s' * (count > 1)} first" if count
                else "Select some keys first", 4000)
            return None
        return slots

    def set_iso(self, on):
        self.settings.setValue("iso", on)
        self.board.set_layout(LAYOUT_ISO if on else LAYOUT_ANSI)

    def toggle_live(self, on):
        self.timer.start() if on else self.timer.stop()
        if not on:
            self.board.depth = {}
            self.board.update()

    def poll_travel(self):
        if not self.live_busy:
            self.live_busy = True
            self.worker.submit(lambda kb: kb.travel(), self.show_travel)

    def show_travel(self, depth):
        self.live_busy = False
        if self.live.isChecked():
            self.board.depth = {s: mm for s, mm in depth.items() if mm > .05}
            self.board.update()

    def refresh(self):
        """Captions under the key names, depending on the open tab."""
        if not self.state:
            return
        c, tab = self.state["columns"], self.tabs.tabText(self.tabs.currentIndex())
        captions, self.board.colors = {}, {}
        if tab == "Switches":
            captions = {s: f"{c['press'][s] / self.state['scale']:.2f}"
                        + (" RT" if c["mode"][s] & RAPID_TRIGGER else "") for s in NAMES}
        elif tab == "Advanced keys":
            for s in NAMES:
                mode = c["mode"][s] & 0x7F
                captions[s] = "" if mode == 0 else MODE_NAMES.get(mode, "?")
        elif tab == "Remap":
            fn = self.layer.currentData()
            raw = self.state["keys"][self.layer.currentIndex()]
            for s in NAMES:
                action = raw[s * 4:s * 4 + 4]
                if action != (bytes(4) if fn else default_action(s)):
                    captions[s] = format_action(action)
        elif tab == "Lighting":
            self.board.colors = self.picture
        self.board.captions = captions
        self.board.update()

    def selection_changed(self):
        if not (self.state and self.board.selection):
            return
        slot, c = min(self.board.selection), self.state["columns"]
        for name, spin in self.travel_spins.items():
            spin.setValue(c[name][slot] / self.state["scale"])
        self.rt.setChecked(bool(c["mode"][slot] & RAPID_TRIGGER))
        self.linked.setChecked(c["press"][slot] == c["release"][slot])
        self.switch.setCurrentIndex(self.switch.findData(c["switch"][slot]))
        raw = self.state["keys"][self.layer.currentIndex()]
        self.action.setCurrentText(format_action(raw[slot * 4:slot * 4 + 4]))

    # -- tabs ------------------------------------------------------------------

    def switch_tab(self):
        self.travel_spins = {}
        for name in ("press", "release", "rt_press", "rt_release", "bottom", "top"):
            low, high = LIMITS[name]
            self.travel_spins[name] = QDoubleSpinBox(
                minimum=low, maximum=high, decimals=3, singleStep=.05, suffix=" mm")
        s = self.travel_spins
        self.linked = QCheckBox("Same as actuation")
        self.linked.toggled.connect(s["release"].setDisabled)
        self.rt = QCheckBox("Rapid trigger")
        self.switch = combo([(v, k) for k, v in SWITCHES.items()])
        left, middle, right = QFormLayout(), QFormLayout(), QFormLayout()
        left.addRow("Actuation", s["press"])
        left.addRow("Release", s["release"])
        left.addRow("", self.linked)
        middle.addRow("", self.rt)
        middle.addRow("Press again after", s["rt_press"])
        middle.addRow("Release after", s["rt_release"])
        right.addRow("Top dead zone", s["top"])
        right.addRow("Bottom dead zone", s["bottom"])
        right.addRow("Switch type", self.switch)
        columns = QHBoxLayout()
        for form in (left, middle, right):
            columns.addLayout(form)
            columns.addSpacing(24)
        columns.addStretch()
        box = QVBoxLayout()
        box.addLayout(columns)
        box.addLayout(row(None, button("Apply to selected keys", self.apply_switches)))
        return box

    def apply_switches(self):
        slots = self.chosen()
        if not slots:
            return
        mm = {k: v.value() for k, v in self.travel_spins.items()}
        rt = self.rt.isChecked()
        if self.linked.isChecked():
            mm["release"] = mm["press"]
        if not rt:  # leave the stored steps alone while rapid trigger is off
            del mm["rt_press"], mm["rt_release"]
        switch = self.switch.currentData()
        self.write(lambda kb: kb.tune(slots, rapid_trigger=rt, switch=switch, **mm))

    def action_box(self, text=""):
        box = QComboBox(editable=True)
        box.addItems([*FUNCTIONS, *(f"macro:{i}" for i in range(5)), *HID])
        box.setCurrentText(text)
        box.setToolTip("A key (a), a combo (ctrl+c), a function (volup), macro:N or raw:HEX")
        return box

    def advanced_tab(self):
        hold, tap = self.action_box("lctrl"), self.action_box("caps")
        ms = QSpinBox(minimum=10, maximum=1000, singleStep=10, value=200, suffix=" ms")
        latch, repeat = self.action_box("lshift"), QCheckBox("Repeat")

        def one(job):
            if slots := self.chosen(1):
                self.write(lambda kb: job(kb, slots[0]))

        def snap():
            if slots := self.chosen(2):
                self.write(lambda kb: kb.set_snap(*slots))

        def mod_tap():
            a, b, t = hold.currentText(), tap.currentText(), ms.value()
            one(lambda kb, s: kb.set_mod_tap(s, parse_action(a), parse_action(b), t))

        def toggle():
            a, r = latch.currentText(), repeat.isChecked()
            one(lambda kb, s: kb.set_toggle(s, parse_action(a), r))

        def plain():
            if slots := self.chosen():
                self.write(lambda kb: kb.set_plain(slots))

        form = QFormLayout()
        form.addRow("Snap tap", row(QLabel("Of two selected keys, the later press wins"), None,
                                    button("Set pair", snap)))
        form.addRow("Mod-tap", row(QLabel("Hold"), hold, QLabel("Tap"), tap, QLabel("Hold after"),
                                   ms, None, button("Set on key", mod_tap)))
        form.addRow("Toggle", row(latch, repeat, QLabel("Press once to hold, again to release"),
                                  None, button("Set on key", toggle)))
        form.addRow("", row(QLabel("Dynamic keystroke is set with: tac75he dks --help"), None,
                            button("Make selected keys normal", plain)))
        return form

    def remap_tab(self):
        self.layer = combo(LAYERS)
        self.layer.currentIndexChanged.connect(lambda _: (self.selection_changed(), self.refresh()))
        self.action = self.action_box()
        box = QVBoxLayout()
        box.addLayout(row(
            QLabel("Layer"), self.layer, QLabel("Action"), self.action,
            button("Assign to selected keys", lambda: self.remap(self.action.currentText())),
            button("Reset selected keys", lambda: self.remap(None)), None))
        hint = QLabel("Type a key (a), a combo (ctrl+shift+esc), a function (volup), macro:0 to "
                      "macro:49 with optional :toggle or :hold, or raw:HEX. Captions on the keys "
                      "mark assignments that differ from the plain layout.")
        hint.setWordWrap(True)
        box.addWidget(hint)
        box.addStretch()
        return box

    def remap(self, text):
        slots, fn = self.chosen(), self.layer.currentData()
        if not slots:
            return

        def job(kb):
            actions = {s: parse_action(text) if text is not None
                       else bytes(4) if fn else default_action(s) for s in slots}
            if fn:
                kb.set_fn_keys(*fn, actions)
            else:
                kb.set_keys(kb.profile(), actions)

        self.write(job)

    def light_tab(self):
        self.effect = combo([(n.replace("-", " ").capitalize(), i) for i, (n, _) in EFFECTS.items()])
        self.variant = QComboBox()
        self.effect.currentIndexChanged.connect(self.effect_changed)
        self.bright = QSpinBox(maximum=device.MAX_LEVEL)
        self.speed = QSpinBox(maximum=device.MAX_LEVEL)
        self.rainbow = QCheckBox("Rainbow")
        self.color = QPushButton()
        self.color.clicked.connect(lambda: self.pick(self.color))
        self.paint_color = QPushButton()
        self.paint_color.clicked.connect(lambda: self.pick(self.paint_color))
        self.set_color(self.paint_color, 0xFF0000)
        self.slot = combo([(f"Picture {i + 1}", i) for i in range(device.PICTURES)])
        self.slot.currentIndexChanged.connect(lambda _: self.load_picture())
        box = QVBoxLayout()
        box.addLayout(row(QLabel("Effect"), self.effect, self.variant, QLabel("Brightness"),
                          self.bright, QLabel("Speed"), self.speed, self.color, self.rainbow, None,
                          button("Apply", self.apply_light)))
        group = QGroupBox("Per-key colours")
        group.setLayout(row(
            self.slot, self.paint_color, button("Colour selected keys", self.paint_keys), None,
            button("Save and show", self.save_picture, "Write the picture to the keyboard")))
        box.addWidget(group)
        return box

    def set_color(self, widget, value):
        widget.setProperty("rgb", value)
        widget.setText(f"#{value:06x}")
        ink = "#000" if QColor.fromRgb(value).lightness() > 120 else "#fff"
        widget.setStyleSheet(f"background:#{value:06x};color:{ink};padding:4px 10px")

    def pick(self, widget):
        value = QColorDialog.getColor(QColor.fromRgb(widget.property("rgb")), self)
        if value.isValid():
            self.set_color(widget, value.rgb() & 0xFFFFFF)

    def effect_changed(self):
        self.variant.clear()
        for name, value in EFFECTS[self.effect.currentData()][1].items():
            self.variant.addItem(name.capitalize(), value)
        self.variant.setVisible(self.variant.count() > 0)

    def load_light(self, light):
        self.effect.setCurrentIndex(max(0, self.effect.findData(light.effect)))
        self.effect_changed()
        self.variant.setCurrentIndex(max(0, self.variant.findData(light.option)))
        self.bright.setValue(light.brightness)
        self.speed.setValue(light.speed)
        self.rainbow.setChecked(light.rainbow)
        self.set_color(self.color, light.color)

    def apply_light(self):
        light = Light(self.effect.currentData(), self.speed.value(), self.bright.value(),
                      self.color.property("rgb"), self.rainbow.isChecked(),
                      self.variant.currentData() or 0)
        self.write(lambda kb: kb.set_light(light))

    def load_picture(self):
        index = self.slot.currentData()

        def show(picture):
            # Flash that was never written reads as all white.
            self.picture = {} if set(picture.values()) == {0xFFFFFF} else picture
            self.refresh()

        self.worker.submit(lambda kb: kb.picture(index), show)

    def paint_keys(self):
        if slots := self.chosen():
            self.picture = self.picture | dict.fromkeys(slots, self.paint_color.property("rgb"))
            self.refresh()

    def save_picture(self):
        index, picture, bright = self.slot.currentData(), dict(self.picture), self.bright.value()

        def job(kb):
            kb.set_picture(index, picture)
            kb.set_light(Light(device.EFFECT_IDS["custom"], 0, bright, option=index))

        self.write(job)

    def macro_tab(self):
        self.macro = QSpinBox(maximum=49, prefix="Macro ")
        self.macro.valueChanged.connect(lambda _: self.load_macro())
        self.repeat = QSpinBox(minimum=1, maximum=9999, prefix="Play ", suffix=" ×")
        self.steps = QLineEdit(placeholderText="tap:a down:shift tap:b up:shift wait:50 text:hello")

        def save():
            index, text, times = self.macro.value(), self.steps.text(), self.repeat.value()
            self.write(lambda kb: kb.set_macro(index, macros.parse(text), times))

        box = QVBoxLayout()
        box.addLayout(row(self.macro, self.repeat, self.steps, button("Save", save)))
        hint = QLabel("Steps: tap:KEY  down:KEY  up:KEY  wait:MS  move:X,Y  text:WORD; mouse1 to "
                      "mouse5 are buttons. Assign a macro on the Remap tab as macro:N.")
        hint.setWordWrap(True)
        box.addWidget(hint)
        box.addStretch()
        return box

    def load_macro(self):
        index = self.macro.value()

        def show(result):
            events, times = result
            self.steps.setText(macros.format_events(events))
            self.repeat.setValue(times)

        self.worker.submit(lambda kb: kb.macro(index), show)

    def board_tab(self):
        self.rate = combo([(f"{hz} Hz", hz) for hz in device.RATES])
        self.fn_layer = combo([("Fn layer 1", 0), ("Fn layer 2", 1)])
        self.stability = combo([(str(v), v) for v in range(0, 126, 25)])
        self.wasd = QCheckBox("Swap WASD and arrow keys")
        self.mistouch = QCheckBox("Prevent accidental presses")
        self.version = QLabel()

        def apply():
            rate = self.rate.currentData()
            changes = {"fn_layer": self.fn_layer.currentData(), "wasd_swap": self.wasd.isChecked(),
                       "anti_mistouch": self.mistouch.isChecked(),
                       "rt_stability": self.stability.currentData()}

            def job(kb):
                if kb.options() != kb.options() | changes:
                    kb.set_options(**changes)
                if kb.rate() != rate:
                    kb.set_rate(rate)

            self.write(job)

        box = QVBoxLayout()
        box.addLayout(row(QLabel("Polling rate"), self.rate, QLabel("Active"), self.fn_layer,
                          QLabel("Rapid trigger stability"), self.stability, self.wasd,
                          self.mistouch, None, button("Apply", apply)))
        box.addLayout(row(button("Back up to file...", self.backup),
                          button("Restore from file...", self.restore), None, self.version))
        return box

    def backup(self):
        path, _ = QFileDialog.getSaveFileName(self, "Back up", "tac75he-backup.json", "*.json")
        if path:
            def save(data):
                try:
                    with open(path, "w") as f:
                        json.dump(data, f)
                except OSError as e:
                    return self.show_error(str(e))
                self.statusBar().showMessage(f"Saved {path}", 6000)
            self.worker.submit(lambda kb: kb.backup(), save)

    def restore(self):
        path, _ = QFileDialog.getOpenFileName(self, "Restore", "", "*.json")
        if path and QMessageBox.question(
                self, "Restore", "Replace everything stored on the keyboard with this backup?"
        ) == QMessageBox.StandardButton.Yes:
            def job(kb):
                with open(path) as f:
                    kb.restore(json.load(f))
            self.write(job, "Restored")
            self.load_picture()
            self.load_macro()


def main():
    app = QApplication(sys.argv[:1])
    app.setApplicationName("tac75he")
    app.setDesktopFileName("tac75he")
    window = Window()
    window.resize(1040, 620)
    window.show()
    return app.exec()
