"""GTK4 configurator. All device access happens on one worker thread."""

import dataclasses
import json
import os
import queue
import signal
import sys
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import device, macros, steer  # noqa: E402
from .device import (  # noqa: E402
    EFFECT_IDS, EFFECTS, LIMITS, MODE_DKS, MODE_MODTAP, MODE_NAMES, MODE_NORMAL, MODE_SNAP,
    MODE_TOGGLE, MODE_TOGGLE_REPEAT, NO_PARTNER, RAPID_TRIGGER, SWITCHES, Keyboard, Light)
from .gtk_board import Board, rgb_int  # noqa: E402
from .keys import (  # noqa: E402
    FUNCTIONS, GROUPS, HID, NAMES, SLOTS, default_action, format_action, parse_action)
from .shared import LAYERS, read_state  # noqa: E402

CONFIG = os.path.join(GLib.get_user_config_dir(), "tac75he", "gtk.json")
ANALOG = device.PROFILES  # index of Profile 3, which runs on the PC; see steer.py
STEER = [sys.executable, "-m", "tac75he.cli", "steer"]
ACTION_HINT = ("A key (a), a combo (ctrl+shift+esc), a function (volup), "
               "macro:0 to macro:49 with optional :toggle or :hold, or raw:HEX")


def read_all(kb):
    """The basic state plus what the advanced keys page shows."""
    steer.repair(kb)  # here, because every reconnect and every end of Profile 3 comes by
    state = read_state(kb)
    state["sub"] = [state["keys"][0], *(kb.keymap(state["profile"], n) for n in (1, 2, 3))]
    state["dks"] = kb.dks_flags()
    return state


class Worker:
    """Runs jobs against the keyboard in order, reconnecting when needed.

    Callbacks run on the GTK thread: done(result), or failed(message, lost).
    """

    def __init__(self, connect=Keyboard):
        self.jobs = queue.Queue()
        self.connect_device = connect
        self.keyboard = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def submit(self, job, done, failed):
        self.jobs.put((job, done, failed))

    def stop(self):
        """Finish what is queued: a write must not be cut off halfway."""
        self.jobs.put(None)
        self.thread.join()

    def _run(self):
        while (item := self.jobs.get()) is not None:
            job, done, failed = item
            try:
                if self.keyboard is None:
                    self.keyboard = self.connect_device()
                result = job(self.keyboard)
            except ValueError as e:  # a rejected setting, the link is fine
                GLib.idle_add(failed, str(e), False)
            except Exception as e:
                if self.keyboard is not None:
                    self.keyboard.close()
                    self.keyboard = None
                GLib.idle_add(failed, str(e) or type(e).__name__, True)
            else:
                GLib.idle_add(done, result)
        if self.keyboard is not None:
            self.keyboard.close()


# -- small widgets -------------------------------------------------------------

class Choice(Adw.ComboRow):
    """A combo row over (text, data) pairs."""

    def __init__(self, title, items, subtitle=""):
        super().__init__(title=title, subtitle=subtitle)
        self.set_items(items)

    def set_items(self, items):
        self.data = [data for _, data in items]
        self.set_model(Gtk.StringList.new([text for text, _ in items]))

    def get(self):
        i = self.get_selected()
        return self.data[i] if i < len(self.data) else None

    def set(self, data):
        self.set_selected(self.data.index(data) if data in self.data
                          else Gtk.INVALID_LIST_POSITION)


def spin(title, low, high, step, digits=0, subtitle=""):
    row = Adw.SpinRow.new_with_range(low, high, step)
    row.set_title(title)
    row.set_subtitle(subtitle)
    row.set_digits(digits)
    return row


def button(label, clicked, *classes, tip=None):
    b = Gtk.Button(label=label, valign=Gtk.Align.CENTER, tooltip_text=tip, css_classes=classes)
    b.connect("clicked", lambda _: clicked())
    return b


def group(title, *rows, description=None):
    g = Adw.PreferencesGroup(title=title, description=description)
    for r in rows:
        g.add(r)
    return g


def columns(*groups):
    """Groups side by side that wrap when the window is narrow."""
    flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, column_spacing=24,
                       row_spacing=18, max_children_per_line=len(groups), valign=Gtk.Align.START)
    for g in groups:
        flow.append(g)
        g.get_parent().set_focusable(False)
    return flow


def labelled(title, *widgets, subtitle=""):
    row = Adw.ActionRow(title=title, subtitle=subtitle)
    for w in widgets:
        row.add_suffix(w)
    return row


def color_button():
    return Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False), valign=Gtk.Align.CENTER)


def color_value(widget):
    c = widget.get_rgba()
    return round(c.red * 255) << 16 | round(c.green * 255) << 8 | round(c.blue * 255)


def valid(check, text):
    try:
        check(text)
    except ValueError:
        return False
    return True


def action_picker(entry):
    """A button with a searchable list of actions that fills in `entry`, which
    is also marked while its text is not an action."""
    def check(_):
        text = entry.get_text()
        (entry.remove_css_class if not text or valid(parse_action, text)
         else entry.add_css_class)("error")

    def fill(menu):
        listing = Gtk.ListBox(css_classes=["navigation-sidebar"])
        for kind, names in (("Functions", FUNCTIONS), ("Keys", HID),
                            ("Macros", [f"macro:{i}" for i in range(50)])):
            for name in names:
                child = Gtk.Label(label=name, xalign=0)
                child.kind = kind
                listing.append(child)
        search = Gtk.SearchEntry(placeholder_text="Search actions")

        def header(row, before):
            kind = row.get_child().kind
            new = before is None or before.get_child().kind != kind
            row.set_header(Gtk.Label(label=kind, xalign=0, margin_start=12, margin_top=8,
                                     css_classes=["heading", "dim-label"]) if new else None)

        def matches(row):
            return search.get_text().lower() in row.get_child().get_label()

        def pick(_, row):
            entry.set_text(row.get_child().get_label())
            menu.popdown()

        def first(_):
            i = 0
            while row := listing.get_row_at_index(i):
                if matches(row):
                    return pick(listing, row)
                i += 1

        listing.set_header_func(header)
        listing.set_filter_func(matches)
        listing.connect("row-activated", pick)
        search.connect("search-changed", lambda _: listing.invalidate_filter())
        search.connect("activate", first)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        content.append(search)
        content.append(Gtk.ScrolledWindow(child=listing, min_content_height=280,
                                          hscrollbar_policy=Gtk.PolicyType.NEVER))
        menu.set_popover(Gtk.Popover(child=content))
        menu.set_create_popup_func(None)

    entry.connect("changed", check)
    menu = Gtk.MenuButton(icon_name="view-more-symbolic", valign=Gtk.Align.CENTER,
                          tooltip_text="Choose an action", css_classes=["flat"])
    menu.set_create_popup_func(fill)
    return menu


def action_row(title):
    row = Adw.EntryRow(title=title, tooltip_text=ACTION_HINT)
    row.add_suffix(action_picker(row))
    return row


# -- pages ---------------------------------------------------------------------

class Page(Gtk.ScrolledWindow):
    """One tab. `dirty` names the controls edited since they were last loaded;
    only those are written."""

    title = ""

    def __init__(self, window):
        super().__init__(propagate_natural_height=True, min_content_height=190,
                         max_content_height=330)
        self.window = window
        self.dirty = set()
        self.loading = False
        body = self.build()
        for side in ("start", "end", "bottom"):
            getattr(body, f"set_margin_{side}")(12)
        body.set_margin_top(6)
        self.set_child(body)

    def watch(self, name, widget, signal):
        def changed(*_):
            if not self.loading:
                self.dirty.add(name)
                self.edited(name)
                self.window.refresh_action()
        widget.connect(signal, changed)

    def load(self, state, slots, keep=False):
        """Show the state; with `keep`, leave controls with pending edits alone."""
        if not keep:
            self.dirty.clear()
        self.loading = True
        try:
            self.fill(state, slots)
        finally:
            self.loading = False

    def edited(self, name):
        pass

    def annotate(self, state):
        return {}, {}, None

    def action(self, slots):
        """Label of the main button, and why it cannot be used ("" if it can)."""
        return "Apply", "" if self.dirty else "Nothing changed yet"


def keys_text(count):
    return f"{count} key" + "s" * (count != 1)


class SwitchPage(Page):
    title = "Switches"

    def build(self):
        names = {"press": "Actuation", "release": "Release", "rt_press": "Press again after",
                 "rt_release": "Release after", "top": "Top dead zone", "bottom": "Bottom dead zone"}
        self.spins = {k: spin(f"{text} (mm)", *LIMITS[k], .05, 3) for k, text in names.items()}
        self.linked = Adw.SwitchRow(title="Release at actuation point")
        self.rt = Adw.SwitchRow(title="Rapid trigger")
        self.switch = Choice("Switch type", [(v, k) for k, v in SWITCHES.items()])
        for name, s in self.spins.items():
            self.watch(name, s, "notify::value")
        self.watch("linked", self.linked, "notify::active")
        self.watch("rt", self.rt, "notify::active")
        self.watch("switch", self.switch, "notify::selected")
        s = self.spins
        return columns(group("Travel", s["press"], self.linked, s["release"]),
                       group("Rapid trigger", self.rt, s["rt_press"], s["rt_release"]),
                       group("Switch", s["top"], s["bottom"], self.switch))

    def fill(self, state, slots):
        c, scale = state["columns"], state["scale"]
        first = slots[0] if slots else SLOTS["esc"]
        slots = slots or [first]
        for name, row in self.spins.items():
            values = [c[name][s] / scale for s in slots]
            mixed = min(values) != max(values)
            row.set_subtitle(f"Mixed, {min(values):.2f} to {max(values):.2f}" if mixed else "")
            if name not in self.dirty:
                # Unset rapid trigger steps become 0.2 mm once it is switched on.
                row.set_value(values[0] or (.2 if name.startswith("rt") else 0))
        rt = {bool(c["mode"][s] & RAPID_TRIGGER) for s in slots}
        self.rt.set_subtitle("Mixed" if len(rt) > 1 else "")
        self.switch.set_subtitle("Mixed" if len({c["switch"][s] for s in slots}) > 1 else "")
        if "rt" not in self.dirty:
            self.rt.set_active(rt == {True})
        if "linked" not in self.dirty:
            self.linked.set_active(all(c["press"][s] == c["release"][s] for s in slots))
        if "switch" not in self.dirty:
            self.switch.set(c["switch"][first])
        self.sync()

    def sync(self):
        self.spins["release"].set_sensitive(not self.linked.get_active())

    def edited(self, name):
        self.sync()
        if name in ("rt_press", "rt_release") and not self.rt.get_active():
            self.rt.set_active(True)

    def annotate(self, state):
        c = state["columns"]
        return ({s: f"{c['press'][s] / state['scale']:.2f}" for s in NAMES},
                {s: "RT" for s in NAMES if c["mode"][s] & RAPID_TRIGGER}, None)

    def action(self, slots):
        return (f"Apply to {keys_text(len(slots))}" if slots else "Apply", "Select some keys first" if not slots
                else "" if self.dirty else "Nothing changed yet")

    def apply(self, slots):
        mm = {k: round(s.get_value(), 3) for k, s in self.spins.items() if k in self.dirty}
        if self.linked.get_active() and self.dirty & {"press", "linked"}:
            mm["press"] = mm["release"] = round(self.spins["press"].get_value(), 3)
        rt = self.rt.get_active() if "rt" in self.dirty else None
        switch = self.switch.get() if "switch" in self.dirty else None
        self.window.write(lambda kb: kb.tune(slots, rapid_trigger=rt, switch=switch, **mm), self)


class AdvancedPage(Page):
    title = "Advanced keys"
    HINTS = {
        "normal": "A plain key. Applying this clears any advanced behaviour.",
        "snap": "Of two opposing keys, such as A and D, the one pressed last wins. "
                "Select both keys.",
        "modtap": "One action while the key is held, another when it is tapped.",
        "toggle": "Press once to hold the action, press again to release it.",
        "dks": "Up to four actions, each triggered at chosen points of one stroke.",
    }
    KINDS = {MODE_NORMAL: "normal", MODE_SNAP: "snap", MODE_MODTAP: "modtap",
             MODE_TOGGLE: "toggle", MODE_TOGGLE_REPEAT: "toggle", MODE_DKS: "dks"}
    POINTS = ("Down, past start", "Down, past actuation", "Up, past actuation", "Up, past start")
    CELLS = ("Nothing", "Tap", "Hold to next point", "Keep holding")

    def build(self):
        self.kind = Choice("Behaviour", [("Normal", "normal"), ("Snap tap", "snap"),
                                         ("Mod-tap", "modtap"), ("Toggle", "toggle"),
                                         ("Dynamic keystroke", "dks")])
        self.hint = Gtk.Label(wrap=True, xalign=0, margin_top=12, css_classes=["dim-label"])
        left = group("Key behaviour", self.kind, self.hint)
        left.set_size_request(290, -1)

        self.hold, self.tap = action_row("When held"), action_row("When tapped")
        self.ms = spin("Hold after (ms)", 10, 1000, 10)
        self.latch = action_row("Action")
        self.repeat = Adw.SwitchRow(title="Press repeatedly while latched")
        self.start = spin("Start point (mm)", *LIMITS["dks_start"], .05, 3)
        grid = Gtk.Grid(column_spacing=6, row_spacing=6, margin_top=12)
        grid.attach(Gtk.Label(label="Action", xalign=0, css_classes=["caption-heading"]), 0, 0, 1, 1)
        for i, text in enumerate(self.POINTS):
            grid.attach(Gtk.Label(label=text, xalign=0, css_classes=["caption-heading"]),
                        i + 1, 0, 1, 1)
        self.steps = []
        for r in range(4):
            entry = Gtk.Entry(width_chars=9, hexpand=True, tooltip_text=ACTION_HINT,
                              placeholder_text="Unused")
            line = Gtk.Box(css_classes=["linked"])
            line.append(entry)
            line.append(action_picker(entry))
            grid.attach(line, 0, r + 1, 1, 1)
            entry.update_property([Gtk.AccessibleProperty.LABEL], [f"Action {r + 1}"])
            self.watch("steps", entry, "changed")
            cells = []
            for i, text in enumerate(self.POINTS):
                cell = Gtk.DropDown.new_from_strings(self.CELLS)
                cell.update_property([Gtk.AccessibleProperty.LABEL], [f"Action {r + 1}: {text}"])
                self.watch("steps", cell, "notify::selected")
                grid.attach(cell, i + 1, r + 1, 1, 1)
                cells.append(cell)
            self.steps.append((entry, cells))

        self.stack = Gtk.Stack(hexpand=True)
        for name, page in (("normal", Gtk.Box()), ("snap", Gtk.Box()),
                           ("modtap", group("Mod-tap", self.hold, self.tap, self.ms)),
                           ("toggle", group("Toggle", self.latch, self.repeat)),
                           ("dks", group("Dynamic keystroke", self.start, grid))):
            self.stack.add_named(page, name)
        for name, w, signal in (("kind", self.kind, "notify::selected"),
                                ("hold", self.hold, "changed"), ("tap", self.tap, "changed"),
                                ("ms", self.ms, "notify::value"), ("latch", self.latch, "changed"),
                                ("repeat", self.repeat, "notify::active"),
                                ("start", self.start, "notify::value")):
            self.watch(name, w, signal)
        body = Gtk.Box(spacing=24)
        body.append(left)
        body.append(self.stack)
        return body

    def fill(self, state, slots):
        if self.dirty:
            return
        slot = slots[0] if slots else SLOTS["esc"]
        c = state["columns"]
        mode = c["mode"][slot] & 0x7F
        kind = self.KINDS.get(mode, "normal")
        raw = [layer[slot * 4:slot * 4 + 4] for layer in state["sub"]]
        actions = [format_action(a) if any(a) else "" for a in raw]
        self.kind.set(kind)
        # Parameters a key does not use yet start from something sensible.
        self.hold.set_text(actions[0] if kind == "modtap" else "lctrl")
        self.tap.set_text(actions[1] if kind == "modtap" else NAMES[slot]
                          if slot != SLOTS["fn"] else "")
        self.ms.set_value(c["tap_time"][slot] * 10 if kind == "modtap" else 200)
        self.latch.set_text(actions[0])
        self.repeat.set_active(mode == MODE_TOGGLE_REPEAT)
        dks = kind == "dks"
        self.start.set_value(c["dks_start"][slot] / state["scale"] if dks else .5)
        for i, (entry, cells) in enumerate(self.steps):
            entry.set_text(actions[i] if dks or i == 0 else "")
            flags = state["dks"][slot][i] if dks else 0
            for n, cell in enumerate(cells):
                cell.set_selected(flags >> 2 * n & 3)
        self.sync()

    def sync(self):
        kind = self.kind.get()
        self.stack.set_visible_child_name(kind)
        self.hint.set_label(self.HINTS[kind])

    def edited(self, name):
        self.sync()

    def annotate(self, state):
        c, captions = state["columns"], {}
        for s in NAMES:
            mode = c["mode"][s] & 0x7F
            if mode == MODE_SNAP and c["partner"][s] != NO_PARTNER:
                captions[s] = "↔ " + Board.legend(c["partner"][s]) if c["partner"][s] in NAMES else "?"
            elif mode:
                captions[s] = {"toggle-repeat": "toggle", "dks": "DKS"}.get(
                    MODE_NAMES.get(mode), MODE_NAMES.get(mode, "?"))
        return captions, {}, None

    def action(self, slots):
        kind, n = self.kind.get(), len(slots)
        if kind == "normal":
            return "Make normal", "" if n else "Select some keys first"
        if kind == "snap":
            return "Pair keys", "" if n == 2 else "Select exactly two keys"
        return "Apply to key", ("Select exactly one key" if n != 1
                                else "" if self.dirty else "Nothing changed yet")

    def apply(self, slots):
        kind, slot = self.kind.get(), slots[0]
        if kind == "normal":
            job = lambda kb: kb.set_plain(slots)  # noqa: E731
        elif kind == "snap":
            job = lambda kb: kb.set_snap(*slots)  # noqa: E731
        elif kind == "modtap":
            hold, tap = parse_action(self.hold.get_text()), parse_action(self.tap.get_text())
            ms = int(self.ms.get_value())
            job = lambda kb: kb.set_mod_tap(slot, hold, tap, ms)  # noqa: E731
        elif kind == "toggle":
            action, repeat = parse_action(self.latch.get_text()), self.repeat.get_active()
            job = lambda kb: kb.set_toggle(slot, action, repeat)  # noqa: E731
        else:
            start = round(self.start.get_value(), 3)
            steps = [(parse_action(e.get_text()), tuple(c.get_selected() for c in cells))
                     for e, cells in self.steps if e.get_text().strip()]
            if not any(any(cells) for _, cells in steps):
                raise ValueError("choose what at least one action does along the stroke")
            job = lambda kb: kb.set_dks(slot, start, steps)  # noqa: E731
        self.window.write(job, self)


class RemapPage(Page):
    title = "Remap"

    def build(self):
        self.layer = Choice("Layer", [(text, i) for i, (text, _) in enumerate(LAYERS)])
        self.layer.connect("notify::selected", lambda *_: self.window.refresh())
        self.act = action_row("Action")
        self.watch("action", self.act, "changed")
        reset = labelled("Factory assignment", button("Reset selected keys", self.reset))
        return columns(group("Assignment", self.layer, self.act, reset),
                       group("What you can assign", labelled("A key", subtitle="a, f13, enter, kp1"),
                             labelled("A combination", subtitle="ctrl+c, ctrl+shift+esc"),
                             labelled("A function", subtitle="volup, play, mouse4, profile-cycle"),
                             labelled("A macro", subtitle="macro:0, macro:5:toggle, macro:5:hold")))

    def fill(self, state, slots):
        if "action" not in self.dirty:
            raw = state["keys"][self.layer.get()]
            s = slots[0] if slots else None
            self.act.set_text("" if s is None else format_action(raw[s * 4:s * 4 + 4]))

    def annotate(self, state):
        fn, raw, captions = LAYERS[self.layer.get()][1], state["keys"][self.layer.get()], {}
        for s in NAMES:
            action = raw[s * 4:s * 4 + 4]
            if action != (bytes(4) if fn else default_action(s)):
                captions[s] = format_action(action)
        return captions, {}, None

    def action(self, slots):
        return (f"Assign to {keys_text(len(slots))}" if slots else "Assign", "Select some keys first" if not slots
                else "" if self.dirty else "Nothing changed yet")

    def apply(self, slots):
        action = parse_action(self.act.get_text())
        self.assign(dict.fromkeys(slots, action))

    def reset(self):
        slots, fn = self.window.slots(), LAYERS[self.layer.get()][1]
        if not slots:
            return self.window.toast("Select some keys first")
        self.assign({s: bytes(4) if fn else default_action(s) for s in slots})

    def assign(self, actions):
        fn, done = LAYERS[self.layer.get()][1], "Saved on the keyboard"
        if not fn and actions.get(SLOTS["fn"], parse_action("fn")) != parse_action("fn"):
            done = "Saved. The Fn key is now something else; reset it to get Fn back"

        def job(kb):
            if fn:
                kb.set_fn_keys(*fn, actions)
            else:
                kb.set_keys(kb.profile(), actions)

        self.window.write(job, self, done)


class LightPage(Page):
    title = "Lighting"

    def build(self):
        self.picture, self.unsaved = {}, False
        self.effect = Choice("Effect", [(n.replace("-", " ").capitalize(), i)
                                        for i, (n, _) in EFFECTS.items()])
        self.variant = Choice("Variant", [])
        self.bright = spin("Brightness", 0, device.MAX_LEVEL, 1)
        self.speed = spin("Speed", 0, device.MAX_LEVEL, 1)
        self.rainbow = Adw.SwitchRow(title="Rainbow")
        self.color = color_button()
        self.color_row = labelled("Colour", self.color)
        for name, w, signal in (("effect", self.effect, "notify::selected"),
                                ("variant", self.variant, "notify::selected"),
                                ("bright", self.bright, "notify::value"),
                                ("speed", self.speed, "notify::value"),
                                ("rainbow", self.rainbow, "notify::active"),
                                ("color", self.color, "notify::rgba")):
            self.watch(name, w, signal)

        self.slot = Choice("Picture", [(f"Picture {i + 1}", i) for i in range(device.PICTURES)])
        self.slot.connect("notify::selected", lambda *_: self.load_picture())
        self.brush = color_button()
        self.brush.set_rgba(rgb_int(0xFF0000))
        self.save = button("Save and show", self.save_picture, tip="Write the picture to the "
                           "keyboard and switch the effect to it")
        return columns(
            group("Effect", self.effect, self.variant, self.rainbow, self.color_row),
            group("Level", self.bright, self.speed),
            group("Per-key colours", self.slot,
                  labelled("Selected keys", button("Erase", lambda: self.paint(0)), self.brush,
                           button("Paint", lambda: self.paint(color_value(self.brush)))),
                  labelled("Store on keyboard", self.save)))

    def fill(self, state, slots):
        light = state["light"]
        if not self.dirty:
            self.effect.set(light.effect)
            self.load_variants()
            self.variant.set(light.option)
            self.bright.set_value(light.brightness)
            self.speed.set_value(light.speed)
            self.rainbow.set_active(light.rainbow)
            self.color.set_rgba(rgb_int(light.color))
        self.sync()

    def load_variants(self):
        options = EFFECTS.get(self.effect.get(), ("", {}))[1]
        picture = self.effect.get() == EFFECT_IDS["custom"]
        self.variant.set_items([(f"Picture {name}" if picture else name.capitalize(), value)
                                for name, value in options.items()])
        self.variant.set_visible(bool(options))

    def sync(self):
        custom = self.effect.get() == EFFECT_IDS["custom"]
        self.rainbow.set_sensitive(not custom)
        self.color_row.set_sensitive(not custom and not self.rainbow.get_active())

    def edited(self, name):
        if name == "effect":
            self.loading = True  # rebuilding the variants is not an edit
            self.load_variants()
            self.loading = False
        self.sync()

    def annotate(self, state):
        return {}, {}, self.picture

    def action(self, slots):
        return "Apply effect", "" if self.dirty else "Nothing changed yet"

    def apply(self, slots):
        effect = self.effect.get()
        if effect is None:
            raise ValueError("choose an effect")
        light = Light(effect, int(self.speed.get_value()), int(self.bright.get_value()),
                      color_value(self.color), self.rainbow.get_active(), self.variant.get() or 0)
        self.window.write(lambda kb: kb.set_light(light), self)

    def load_picture(self):
        index = self.slot.get()

        def show(picture):
            if index != self.slot.get():
                return
            # Flash that was never written reads as all white.
            self.picture = {} if set(picture.values()) == {0xFFFFFF} else picture
            self.set_unsaved(False)
            self.window.refresh()

        self.window.read(lambda kb: kb.picture(index), show)

    def set_unsaved(self, unsaved):
        self.unsaved = unsaved
        (self.save.add_css_class if unsaved else self.save.remove_css_class)("suggested-action")

    def paint(self, color):
        slots = self.window.slots()
        if not slots:
            return self.window.toast("Select some keys first")
        self.picture = self.picture | dict.fromkeys(slots, color)
        self.set_unsaved(True)
        self.window.refresh()

    def save_picture(self):
        index, picture = self.slot.get(), dict(self.picture)
        light = Light(EFFECT_IDS["custom"], int(self.speed.get_value()),
                      int(self.bright.get_value()), option=index)

        def job(kb):
            kb.set_picture(index, picture)
            kb.set_light(light)

        def saved():
            if self.picture == picture:
                self.set_unsaved(False)

        self.window.write(job, self, then=saved)


class MacroPage(Page):
    title = "Macros"

    def build(self):
        self.number = spin("Macro", 0, 49, 1)
        self.number.connect("notify::value", lambda *_: self.load_macro())
        self.repeat = spin("Times to play", 1, 65535, 1)
        self.steps = Adw.EntryRow(title="Steps")
        self.watch("repeat", self.repeat, "notify::value")
        self.watch("steps", self.steps, "changed")
        self.size = Gtk.Label(xalign=0, wrap=True, margin_top=12, css_classes=["dim-label"])
        return columns(
            group("Macro", self.number, self.repeat, self.steps, self.size),
            group("Steps, separated by spaces",
                  labelled("Press and release", subtitle="tap:a  down:shift  up:shift  tap:mouse1"),
                  labelled("Type a word", subtitle="text:hello"),
                  labelled("Wait, in milliseconds", subtitle="wait:50"),
                  labelled("Move the pointer", subtitle="move:10,-5")))

    def problem(self):
        try:
            events = macros.parse(self.steps.get_text())
            self.used = len(macros.encode(events, int(self.repeat.get_value()))) + 4
        except ValueError as e:
            return str(e)
        return ""

    def fill(self, state, slots):
        self.sync()

    def sync(self):
        problem = self.problem()
        (self.steps.add_css_class if problem else self.steps.remove_css_class)("error")
        index = int(self.number.get_value())
        self.size.set_label(problem or f"{self.used} of {macros.SIZE} bytes. Assign it on the "
                            f"Remap tab as macro:{index}.")

    def edited(self, name):
        self.sync()

    def action(self, slots):
        return (f"Save macro {int(self.number.get_value())}",
                self.problem() or ("" if self.dirty else "Nothing changed yet"))

    def load_macro(self):
        index = int(self.number.get_value())

        def show(result):
            if index != int(self.number.get_value()):
                return
            events, times = result
            self.dirty.clear()
            self.loading = True
            self.steps.set_text(macros.format_events(events))
            self.repeat.set_value(times)
            self.sync()
            self.loading = False
            self.window.refresh_action()

        self.window.read(lambda kb: kb.macro(index), show)

    def apply(self, slots):
        index, times = int(self.number.get_value()), int(self.repeat.get_value())
        events = macros.parse(self.steps.get_text())
        self.window.write(lambda kb: kb.set_macro(index, events, times), self)


class BoardPage(Page):
    title = "Keyboard"

    def build(self):
        self.rate = Choice("Polling rate", [(f"{hz} Hz", hz) for hz in device.RATES])
        self.fn_layer = Choice("Active Fn layer", [("Layer 1", 0), ("Layer 2", 1)])
        self.stability = Choice("Rapid trigger stability", [(str(v), v) for v in range(0, 126, 25)])
        self.wasd = Adw.SwitchRow(title="Swap WASD and arrow keys")
        self.mistouch = Adw.SwitchRow(title="Prevent accidental presses")
        for name, w in (("rate", self.rate), ("fn_layer", self.fn_layer),
                        ("rt_stability", self.stability)):
            self.watch(name, w, "notify::selected")
        self.watch("wasd_swap", self.wasd, "notify::active")
        self.watch("anti_mistouch", self.mistouch, "notify::active")
        return columns(group("Performance", self.rate, self.stability),
                       group("Behaviour", self.fn_layer, self.wasd, self.mistouch),
                       group("All settings",
                             labelled("Back up", button("Save…", self.window.backup)),
                             labelled("Restore a backup", button("Open…", self.window.restore))))

    def fill(self, state, slots):
        values = {"rate": state["rate"], **state["options"]}
        for name, w in (("rate", self.rate), ("fn_layer", self.fn_layer),
                        ("rt_stability", self.stability)):
            if name not in self.dirty:
                w.set(values[name])
        for name, w in (("wasd_swap", self.wasd), ("anti_mistouch", self.mistouch)):
            if name not in self.dirty:
                w.set_active(values[name])

    def apply(self, slots):
        new = {"rate": self.rate.get(), "fn_layer": self.fn_layer.get(),
               "rt_stability": self.stability.get(), "wasd_swap": self.wasd.get_active(),
               "anti_mistouch": self.mistouch.get_active()}
        new = {k: v for k, v in new.items() if k in self.dirty}
        rate = new.pop("rate", None)

        def job(kb):
            if new:
                kb.set_options(**new)
            if rate:
                kb.set_rate(rate)

        self.window.write(job, self)


class AnalogPage(Page):
    title = "Analog"
    ROLES = {"left": "Left", "right": "Right", "throttle": "Throttle", "brake": "Brake"}

    def build(self):
        self.keys = {role: Choice(text, [(name, name) for name in SLOTS])
                     for role, text in self.ROLES.items()}
        for role, row in self.keys.items():
            row.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
            row.set_enable_search(True)
            self.watch(role, row, "notify::selected")
        self.preset = Choice("Preset", [(name.capitalize(), name) for name in steer.PRESETS]
                             + [("Custom", None)])
        self.watch("preset", self.preset, "notify::selected")
        limits = steer.LIMITS
        self.spins = {
            "dead_zone": spin("Dead zone (mm)", *limits["dead_zone"], .05, 2),
            "full": spin("Fully pressed at (mm)", *limits["full"], .05, 2),
            "curve": spin("Curve", *limits["curve"], .1, 1, "Higher is finer at the centre"),
            "smoothing": spin("Smoothing (ms)", *limits["smoothing"], 5, 0, "Adds some delay")}
        for name, row in self.spins.items():
            self.watch(name, row, "notify::value")
        self.response = group("Response", self.preset, *self.spins.values())

        self.wheel = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -1, 1, .01)
        self.wheel.set_has_origin(False)
        self.pedals = [Gtk.LevelBar(valign=Gtk.Align.CENTER) for _ in range(2)]
        rows = []
        for text, w in zip(("Left stick", "Right trigger (throttle)", "Left trigger (brake)"),
                           (self.wheel, *self.pedals)):
            w.set_size_request(130, -1)
            w.set_can_target(False)
            w.set_focusable(False)
            w.update_property([Gtk.AccessibleProperty.LABEL], [text])
            rows.append(labelled(text, w))
        self.mute = Adw.SwitchRow(title="Stop the keys typing",
                                  subtitle="For games that react to both")
        self.mute.set_tooltip_text(
            "Switches the four keys off on the keyboard and back on when you leave Profile 3. "
            "After a crash, opening this window switches them back on.")
        self.mute.connect("notify::active", lambda *_: self.mute_toggled())
        hint = Gtk.Label(
            label="On while Profile 3 (Analog) is selected at the top of this window.",
            wrap=True, max_width_chars=36, xalign=0, margin_top=12, css_classes=["dim-label"])
        return columns(group("Keys", *self.keys.values()), self.response,
                       group("Virtual gamepad", self.mute, *rows, hint))

    def saved(self):
        try:
            return steer.load(), None
        except (ValueError, OSError) as e:
            return steer.Settings(), f"Showing the defaults. {e}"

    def fill(self, state, slots):
        settings, problem = self.saved()
        self.mute.set_active(settings.mute)
        if self.dirty:
            return
        self.response.set_description(problem and GLib.markup_escape_text(problem))
        for role, row in self.keys.items():
            row.set(getattr(settings, role))
        for name, row in self.spins.items():
            row.set_value(getattr(settings, name))
        self.preset.set(settings.preset())

    def values(self):
        return {name: round(row.get_value(), 2) for name, row in self.spins.items()}

    def edited(self, name):
        self.loading = True  # the preset and its values follow each other
        if name == "preset" and self.preset.get():
            for key, value in steer.PRESETS[self.preset.get()].items():
                self.spins[key].set_value(value)
        values = self.values()
        self.preset.set(next((k for k, v in steer.PRESETS.items() if v == values), None))
        self.loading = False
        if name in self.keys:
            self.window.refresh_board()

    def annotate(self, state):
        return {}, {SLOTS[row.get()]: self.ROLES[role] for role, row in self.keys.items()}, None

    def action(self, slots):
        return "Save on this PC", "" if self.dirty else "Nothing changed yet"

    def apply(self, slots):
        self.save(steer.Settings(**{k: row.get() for k, row in self.keys.items()},
                                 **self.values(), mute=self.mute.get_active()))
        self.dirty.clear()
        self.window.toast("Saved on this PC")
        self.window.refresh()

    def save(self, settings):
        try:
            steer.save(settings)  # a running session picks this up by itself
        except OSError as e:
            raise ValueError(f"Cannot save: {e.strerror}") from None

    def mute_toggled(self):
        """Applies at once and by itself: this is the one to flip per game."""
        if self.loading:
            return
        mute = self.mute.get_active()
        try:
            self.save(dataclasses.replace(self.saved()[0], mute=mute))
        except ValueError as e:
            self.window.toast(str(e))
            return self.window.refresh()
        self.window.toast("The keys stop typing in Profile 3" if mute
                          else "The keys also type in Profile 3")

    def show_outputs(self, steering=0, throttle=0, brake=0):
        self.wheel.set_value(steering)
        for bar, value in zip(self.pedals, (throttle, brake)):
            bar.set_value(value)


# -- window --------------------------------------------------------------------

class Window(Adw.ApplicationWindow):
    PAGES = (SwitchPage, AdvancedPage, RemapPage, LightPage, MacroPage, BoardPage, AnalogPage)

    def __init__(self, connect=Keyboard, **kwargs):
        super().__init__(title="Akko TAC75 HE", default_width=1120, default_height=860,
                         width_request=640, height_request=560, **kwargs)
        self.state, self.writing, self.live_busy, self.lost = None, 0, False, False
        self.live_timer, self.retry_timer = 0, 0
        self.steering, self.elsewhere = None, False  # Profile 3: our process, or someone else's
        self.last_toast, self.previous = "", set()
        self.pages = []
        css = Gtk.CssProvider()
        # The columns are not clickable, so no hover effect; seven tabs must fit half a screen.
        css.load_from_string("flowboxchild { background: none; }"
                             "stackswitcher > button { min-width: 0; }")
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.worker = Worker(connect)

        # Header: profile, state, menu
        header = Adw.HeaderBar()
        self.heading = Adw.WindowTitle(title="Akko TAC75 HE", subtitle="Connecting…")
        header.set_title_widget(self.heading)
        profiles = Gtk.Box(css_classes=["linked"])
        self.profiles = []
        names = [f"Profile {n + 1}" for n in range(device.PROFILES)]
        for i, text in enumerate([*names, steer.NAME]):
            b = Gtk.ToggleButton(label=text, group=self.profiles[0] if self.profiles else None)
            b.connect("toggled", self.profile_toggled, i)
            self.profiles.append(b)
            profiles.append(b)
        b.set_tooltip_text("Turns key depth into a virtual gamepad while this window is open")
        header.pack_start(profiles)
        menu = Gio.Menu()
        menu.append("Reload from keyboard", "win.reload")
        menu.append("ISO layout", "win.iso")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                       tooltip_text="Menu", primary=True))
        reload = Gio.SimpleAction.new("reload", None)
        reload.connect("activate", lambda *_: self.reload())
        self.add_action(reload)
        self.iso = Gio.SimpleAction.new_stateful("iso", None, GLib.Variant("b", False))
        self.iso.connect("change-state", self.iso_changed)
        self.add_action(self.iso)

        # Keyboard and selection helpers
        self.board = Board(self.selection_changed)
        self.board.set_margin_start(12)
        self.board.set_margin_end(12)
        tools = Gtk.Box(spacing=12, margin_start=12, margin_end=12)
        picks = Gtk.Box(css_classes=["linked"])
        for text, name in (("All", "all"), ("WASD", "wasd"), ("Arrows", "arrows"),
                           ("Letters", "letters"), ("Digits", "digits"), ("F row", "frow"),
                           ("None", None)):
            picks.append(button(text, lambda n=name: self.board.select(
                SLOTS[k] for k in GROUPS.get(n, []))))
        self.count = Gtk.Label(css_classes=["dim-label"], hexpand=True, xalign=0,
                               ellipsize=3)  # Pango.EllipsizeMode.END
        self.live = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.live.connect("notify::active", self.live_toggled)
        live_label = Gtk.Label(label="_Live key depth", use_underline=True,
                               mnemonic_widget=self.live)
        for w in (picks, self.count, live_label, self.live):
            tools.append(w)

        # Pages, with one main button that follows the open page
        self.stack = Gtk.Stack(vhomogeneous=True,
                               transition_type=Gtk.StackTransitionType.CROSSFADE)
        for kind in self.PAGES:
            page = kind(self)
            self.pages.append(page)
            self.stack.add_titled(page, kind.title, kind.title)
        self.analog = self.pages[-1]
        self.stack.connect("notify::visible-child", lambda *_: self.refresh())
        self.apply = Gtk.Button(css_classes=["suggested-action"])
        self.apply.connect("clicked", lambda _: self.apply_page())
        bar = Gtk.CenterBox(margin_start=12, margin_end=12)
        bar.set_start_widget(Gtk.StackSwitcher(stack=self.stack))
        bar.set_end_widget(self.apply)

        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=6)
        for w in (self.board, tools, Gtk.Separator(), bar, self.stack):
            self.content.append(w)
        self.banner = Adw.Banner()
        self.toasts = Adw.ToastOverlay(child=self.content)
        view = Adw.ToolbarView(content=self.toasts)
        view.add_top_bar(header)
        view.add_top_bar(self.banner)
        self.set_content(view)

        self.content.set_sensitive(False)
        profiles.set_sensitive(False)
        self.profile_box = profiles
        try:
            with open(CONFIG) as f:
                self.iso.change_state(GLib.Variant("b", bool(json.load(f).get("iso"))))
        except (OSError, ValueError, AttributeError):
            pass
        self.selection_changed()
        self.reload()
        self.steer_timer = GLib.timeout_add_seconds(1, self.check_steering)

    def shut_down(self):
        GLib.source_remove(self.steer_timer)
        if self.steering:
            self.steering.send_signal(signal.SIGTERM)
        self.worker.stop()

    # -- device jobs -----------------------------------------------------------

    def read(self, job, done):
        """A quiet read: on failure only the connection banner reacts."""
        self.worker.submit(job, done, self.failed)

    def write(self, job, page=None, done="Saved on the keyboard", then=None):
        """Run a change, then reread everything so the window shows the truth."""
        sent = set(page.dirty) if page else set()
        if page:
            page.dirty.clear()
        self.writing += 1
        self.refresh_action()

        def run(kb):
            job(kb)
            return read_all(kb)

        def finished(state):
            self.writing -= 1
            if then:
                then()
            self.load(state, keep=page is not None)
            self.toast(done)

        def failed(message, lost):
            self.writing -= 1
            if page:  # the edits are still on screen, so they are still pending
                page.dirty |= sent
            self.toast(message)
            self.failed(message, lost)
            if self.state:
                self.load(self.state, keep=True, connected=not lost)

        self.worker.submit(run, finished, failed)

    def reload(self):
        self.read(read_all, self.load)
        for page in self.pages:
            if isinstance(page, LightPage):
                page.load_picture()
            elif isinstance(page, MacroPage):
                page.load_macro()

    def failed(self, message, lost):
        self.live_busy = False
        if not lost:
            return
        self.lost = True
        self.live.set_active(False)
        self.banner.set_title(message[:1].upper() + message[1:])
        self.banner.set_revealed(True)
        self.heading.set_subtitle("Not connected")
        self.content.set_sensitive(False)
        self.profile_box.set_sensitive(False)
        if not self.retry_timer:
            self.retry_timer = GLib.timeout_add_seconds(2, self.retry)

    def retry(self):
        self.retry_timer = 0
        if self.lost:
            self.reload()
        return GLib.SOURCE_REMOVE

    def load(self, state, keep=False, connected=True):
        self.state = state
        if connected:
            self.lost = False
            self.banner.set_revealed(False)
            self.content.set_sensitive(True)
            self.profile_box.set_sensitive(True)
        self.show_profile()
        for page in self.pages:
            page.load(state, self.slots(), keep)
        self.refresh_board()
        self.refresh_action()

    # -- interface -------------------------------------------------------------

    def toast(self, text):
        self.last_toast = text
        toast = Adw.Toast(title=text, timeout=3)
        toast.set_use_markup(False)
        if hasattr(self.toasts, "dismiss_all"):  # libadwaita 1.7
            self.toasts.dismiss_all()
        self.toasts.add_toast(toast)

    def slots(self):
        return sorted(self.board.selection)

    def page(self):
        return self.stack.get_visible_child()

    def selection_changed(self):
        now = self.board.selection
        # Adding keys to a selection keeps pending edits; choosing others drops them.
        keep, self.previous = self.previous <= now, set(now)
        names = [Board.legend(s) for s in sorted(now)]
        self.count.set_label("No keys selected" if not names else
                             f"{keys_text(len(names))}: {' '.join(names)}"
                             if len(names) < 9 else keys_text(len(names)))
        if self.state:
            for page in self.pages[:3]:  # the others do not depend on the selection
                page.load(self.state, self.slots(), keep)
        self.refresh_action()

    def refresh(self):
        """The open page, or what it shows on the keys, has changed."""
        if self.state:
            self.page().load(self.state, self.slots(), keep=True)
            self.refresh_board()
        self.refresh_action()

    def refresh_board(self):
        self.board.annotate(*self.page().annotate(self.state))

    def refresh_action(self):
        if not self.pages:
            return
        label, problem = self.page().action(self.slots())
        self.apply.set_label("Writing…" if self.writing else label)
        self.apply.set_sensitive(not problem and not self.writing and self.state is not None)
        self.apply.set_tooltip_text(problem or None)

    def apply_page(self):
        try:
            self.page().apply(self.slots())
        except ValueError as e:
            self.toast(str(e))

    def profile(self):
        return ANALOG if self.steering or self.elsewhere else self.state["profile"]

    def show_profile(self):
        self.profiles[self.profile()].set_active(True)
        if not self.lost:
            fw, text = self.state["firmware"], f"{self.state['rate']} Hz"
            if self.profile() == ANALOG:  # the other tabs still edit the profile below it
                text += f", over Profile {self.state['profile'] + 1}"
            self.heading.set_subtitle(f"Firmware {fw >> 8:x}.{fw & 255:02x}, {text}")

    def profile_toggled(self, b, index):
        if not b.get_active() or not self.state or index == self.profile():
            return
        if index == ANALOG:
            return self.start_steering()
        if self.steering:  # directly, as it may be too young for leave() to find
            self.steering.send_signal(signal.SIGTERM)
        self.steering, self.elsewhere = None, False
        self.analog.show_outputs()

        def job(kb):
            steer.leave()
            if kb.profile() != index:
                kb.set_profile(index)

        self.write(job, done=f"Profile {index + 1} active")

    # -- Profile 3 -------------------------------------------------------------

    def start_steering(self):
        """Run `tac75he steer` and follow the outputs it prints."""
        flags = Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE
        try:
            process = Gio.Subprocess.new(STEER, flags)
        except GLib.Error as e:
            self.toast(e.message)
            return self.show_profile()
        self.steering = process
        self.show_profile()
        lines = Gio.DataInputStream(base_stream=process.get_stdout_pipe())
        started = False

        def read(_stream, result):
            nonlocal started
            line = lines.read_line_finish_utf8(result)[0]
            if line is None:
                return
            if process is self.steering:
                if not started:
                    started = True
                    self.toast(f"{steer.NAME} active")
                self.analog.show_outputs(*map(float, line.split()[1::2]))
            lines.read_line_async(GLib.PRIORITY_DEFAULT, None, read)

        def ended(_process, result):
            process.wait_finish(result)
            if process is not self.steering:
                return  # we stopped it ourselves
            self.steering = None
            self.analog.show_outputs()
            error = process.get_stderr_pipe().read_bytes(4096, None).get_data().decode()
            error = error.strip().removeprefix("tac75he: ")
            self.toast(error[:1].upper() + error[1:] or f"{steer.NAME} stopped")
            # Another profile may be active now, or the keyboard may be gone.
            self.read(read_all, lambda state: self.load(state, keep=True))

        lines.read_line_async(GLib.PRIORITY_DEFAULT, None, read)
        process.wait_async(None, ended)

    def check_steering(self):
        """Follow a session that was started or left in a terminal."""
        if self.state and not self.steering and not self.writing and not self.lost:
            elsewhere = bool(steer.running())
            if elsewhere != self.elsewhere:
                self.elsewhere = elsewhere
                self.read(read_all, lambda state: self.load(state, keep=True))
        return GLib.SOURCE_CONTINUE

    def iso_changed(self, action, value):
        action.set_state(value)
        self.board.set_iso(value.get_boolean())
        try:
            os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
            with open(CONFIG, "w") as f:
                json.dump({"iso": value.get_boolean()}, f)
        except OSError as e:
            self.toast(f"Cannot remember the layout: {e.strerror}")

    def live_toggled(self, *_):
        if self.live.get_active():
            self.live_timer = self.live_timer or GLib.timeout_add(30, self.poll_travel)
        else:
            self.board.set_depth({})

    def poll_travel(self):
        if not self.live.get_active():
            self.live_timer = 0
            return GLib.SOURCE_REMOVE
        if not self.live_busy and not self.writing:
            self.live_busy = True
            self.read(lambda kb: kb.travel(), self.show_travel)
        return GLib.SOURCE_CONTINUE

    def show_travel(self, depth):
        self.live_busy = False
        if self.live.get_active():
            self.board.set_depth({s: mm for s, mm in depth.items() if mm > .05})

    # -- backup ----------------------------------------------------------------

    def backup(self):
        def chosen(dialog, result):
            try:
                path = dialog.save_finish(result).get_path()
            except GLib.Error:  # cancelled
                return

            def save(data):
                try:
                    with open(path, "w") as f:
                        json.dump(data, f)
                except OSError as e:
                    return self.toast(f"Cannot save: {e.strerror}")
                self.toast(f"Saved {os.path.basename(path)}")

            def failed(message, lost):
                self.toast(f"Backup failed: {message}")
                self.failed(message, lost)

            self.toast("Reading everything from the keyboard…")
            self.worker.submit(steer.backup, save, failed)

        Gtk.FileDialog(title="Back up", initial_name="tac75he-backup.json").save(self, None, chosen)

    def restore(self):
        def chosen(dialog, result):
            try:
                path = dialog.open_finish(result).get_path()
            except GLib.Error:
                return
            try:
                with open(path) as f:
                    data = json.load(f)
                if not isinstance(data, dict):
                    raise ValueError("not a TAC75 HE backup")
            except (OSError, ValueError) as e:
                return self.toast(f"Cannot open the backup: {e}")
            ask = Adw.AlertDialog(
                heading="Restore this backup?",
                body="It replaces everything stored on the keyboard: both profiles, key "
                     "assignments, macros and lighting.")
            ask.add_response("cancel", "Cancel")
            ask.add_response("restore", "Restore")
            ask.set_response_appearance("restore", Adw.ResponseAppearance.DESTRUCTIVE)
            ask.connect("response::restore", lambda *_: self.restore_data(data))
            ask.present(self)

        Gtk.FileDialog(title="Restore").open(self, None, chosen)

    def restore_data(self, data):
        self.write(lambda kb: kb.restore(data), done="Restored", then=self.reload)


class App(Adw.Application):
    def __init__(self, connect=Keyboard):
        super().__init__(application_id="tac75he.gui")
        self.connect_device = connect
        self.window = None

    def do_activate(self):
        if not self.window:
            self.window = Window(self.connect_device, application=self)
        self.window.present()

    def do_shutdown(self):
        if self.window:
            self.window.shut_down()
        Adw.Application.do_shutdown(self)


def main():
    return App().run(sys.argv[:1])
