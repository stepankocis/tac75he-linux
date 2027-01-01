"""The keyboard picture: a GTK widget drawn after the real board.

Like the real keycaps, legends sit on the front skirt, which leaves the top face
free for the value being configured.
"""

from gi.repository import Adw, Gdk, Graphene, Gsk, Gtk, Pango

from .keys import GROUPS, LAYOUT_ANSI, LAYOUT_ISO, NAMES, SLOTS
from .shared import CAPS

PAD = .36  # case border around the keys, in key units
WIDTH, HEIGHT = 16.55 + 2 * PAD, 6.55 + 2 * PAD
NAV = {"ins", "home", "pgup", "pgdn", "end"}
TRAVEL = 3.5  # mm, full scale of the live depth bar


def rgba(text, alpha=1.0):
    color = Gdk.RGBA()
    color.parse(text)
    color.alpha = alpha
    return color


def rgb_int(value, alpha=1.0):
    return rgba(f"#{value:06x}", alpha)


CASE, CASE_EDGE = rgba("#26262a"), rgba("#4a4a50")
SKIRT, CAP, CAP_EDGE = rgba("#111113"), rgba("#37373c"), rgba("#47474d")
LEGEND, LEGEND_OFF, VALUE = rgba("#d6d6dc"), rgba("#85858c"), rgba("#ffffff")


def geometry(iso=False):
    """{slot: (x, y, width)} in key units, measured from a photo of the board."""
    places = {}
    for y, row in enumerate(LAYOUT_ISO if iso else LAYOUT_ANSI):
        x = 0
        for item in row:
            if isinstance(item, (int, float)):
                x += item
                continue
            name, width = (item, 1) if isinstance(item, str) else item
            dx = .55 if name in NAV else .28 if name in GROUPS["arrows"] else 0
            dy = (.3 if y else 0) + (.25 if name in GROUPS["arrows"] else 0)
            places[SLOTS[name]] = (x + dx, y + dy, width)
            x += width
    return places


def accent():
    """The desktop's accent colour in its variant for dark backgrounds."""
    manager = Adw.StyleManager.get_default()
    if hasattr(manager, "get_accent_color"):  # libadwaita 1.6
        return manager.get_accent_color().to_standalone_rgba(True)
    return rgba("#78aeed")


class Board(Gtk.Widget):
    """Click, Ctrl-click or drag to select; arrows, Space and Ctrl+A work too."""

    def __init__(self, on_select):
        super().__init__(focusable=True, has_tooltip=True, hexpand=True, vexpand=True,
                         accessible_role=Gtk.AccessibleRole.GROUP)
        self.on_select = on_select
        self.selection, self.captions, self.badges = set(), {}, {}
        self.colors, self.depth = None, {}
        self.cursor = SLOTS["esc"]
        self.area = None  # rubber band: (x, y, width, height)
        self.places = geometry()
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._press)
        drag.connect("drag-update", self._drag)
        drag.connect("drag-end", self._release)
        self.add_controller(drag)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.add_controller(keys)
        self.connect("query-tooltip", self._tooltip)
        self.connect("state-flags-changed", lambda *_: self.queue_draw())
        self._describe()

    # -- state -----------------------------------------------------------------

    def set_iso(self, iso):
        self.places = geometry(iso)
        if self.cursor not in self.places:
            self.cursor = SLOTS["esc"]
        self.select(self.selection)

    def select(self, slots):
        self.selection = set(slots) & set(self.places)
        self._describe()
        self.queue_draw()
        self.on_select()

    def annotate(self, captions, badges=None, colors=None):
        """Text on the keys, a small mark, and backlight colours (None: plain)."""
        self.captions, self.badges, self.colors = captions, badges or {}, colors
        self.queue_draw()

    def set_depth(self, depth):
        if depth != self.depth:
            self.depth = depth
            self.queue_draw()

    def _describe(self):
        names = ", ".join(self.legend(s) for s in sorted(self.selection)) or "none"
        self.update_property([Gtk.AccessibleProperty.LABEL], [f"Keyboard, selected keys: {names}"])

    @staticmethod
    def legend(slot):
        return CAPS.get(NAMES[slot], NAMES[slot].capitalize())

    # -- geometry --------------------------------------------------------------

    def do_measure(self, orientation, for_size):
        horizontal = orientation == Gtk.Orientation.HORIZONTAL
        return (620, 1000, -1, -1) if horizontal else (262, 420, -1, -1)

    def frame(self):
        """Left, top and pixels per key unit."""
        w, h = self.get_width(), self.get_height()
        u = min(w / WIDTH, h / HEIGHT)
        return (w - u * WIDTH) / 2, (h - u * HEIGHT) / 2, u

    def rect_of(self, slot):
        left, top, u = self.frame()
        x, y, w = self.places[slot]
        gap = u * .03
        return (left + (x + PAD) * u + gap, top + (y + PAD) * u + gap, w * u - 2 * gap, u - 2 * gap)

    def slot_at(self, x, y):
        for slot in self.places:
            a, b, w, h = self.rect_of(slot)
            if a <= x <= a + w and b <= y <= b + h:
                return slot
        return None

    # -- input -----------------------------------------------------------------

    def _press(self, gesture, x, y):
        self.grab_focus()
        slot = self.slot_at(x, y)
        keep = gesture.get_current_event_state() & (Gdk.ModifierType.CONTROL_MASK
                                                    | Gdk.ModifierType.SHIFT_MASK)
        self.base = set(self.selection) if keep else set()
        if slot is not None:
            self.cursor = slot
        self.select(self.base ^ {slot} if slot is not None else self.base)

    def _drag(self, gesture, dx, dy):
        if abs(dx) + abs(dy) < 8:
            return
        _, x, y = gesture.get_start_point()
        x, y, w, h = min(x, x + dx), min(y, y + dy), abs(dx), abs(dy)
        self.area = (x, y, w, h)
        hit = set()
        for slot in self.places:
            a, b, kw, kh = self.rect_of(slot)
            if a < x + w and x < a + kw and b < y + h and y < b + kh:
                hit.add(slot)
        if self.base | hit != self.selection:
            self.select(self.base | hit)
        self.queue_draw()

    def _release(self, *_):
        self.area = None
        self.queue_draw()

    def _key(self, _controller, key, _code, state):
        control = state & Gdk.ModifierType.CONTROL_MASK
        step = {Gdk.KEY_Left: (-1, 0), Gdk.KEY_Right: (1, 0),
                Gdk.KEY_Up: (0, -1), Gdk.KEY_Down: (0, 1)}.get(key)
        if step:
            self.cursor = self.neighbour(self.cursor, *step)
            if control:  # move only; Space then adds keys one by one
                self.queue_draw()
            else:
                keep = self.selection if state & Gdk.ModifierType.SHIFT_MASK else set()
                self.select(keep | {self.cursor})
        elif key == Gdk.KEY_space:
            self.select(self.selection ^ {self.cursor})
        elif key == Gdk.KEY_a and control:
            self.select(self.places)
        elif key == Gdk.KEY_Escape and self.selection:
            self.select([])
        else:
            return False
        return True

    def neighbour(self, slot, dx, dy):
        """The closest key in a direction, or the same key at the edge."""
        def centre(s):
            x, y, w = self.places[s]
            return x + w / 2, y + .5

        cx, cy = centre(slot)
        best = (None, slot)
        for other in self.places:
            x, y = centre(other)
            ahead = (x - cx) * dx + (y - cy) * dy
            aside = abs((x - cx) * dy) + abs((y - cy) * dx)
            if ahead > .4 and (not dx or aside < .5):
                score = ahead * 2 + aside
                if best[0] is None or score < best[0]:
                    best = (score, other)
        return best[1]

    def _tooltip(self, _widget, x, y, keyboard, tooltip):
        slot = self.cursor if keyboard else self.slot_at(x, y)
        if slot is None:
            return False
        parts = (self.legend(slot), self.captions.get(slot), self.badges.get(slot))
        tooltip.set_text("  ".join(p for p in parts if p))
        return True

    # -- drawing ---------------------------------------------------------------

    def do_snapshot(self, snap):
        left, top, u = self.frame()
        self.tint = accent()
        box(snap, (left, top, WIDTH * u, HEIGHT * u), u * .14, CASE, CASE_EDGE)
        for i in range(3):  # the three status lights beside Backspace
            box(snap, (left + (15.27 + PAD) * u, top + (1.8 + i * .5 + PAD) * u, u * .06, u * .06),
                u * .03, LEGEND_OFF)
        for slot in self.places:
            self._draw_key(snap, slot, u)
        if self.area:
            fill = self.tint.copy()
            fill.alpha = .2
            box(snap, self.area, 3, fill)

    def _draw_key(self, snap, slot, u):
        x, y, w, h = self.rect_of(slot)
        on, depth = slot in self.selection, self.depth.get(slot, 0)
        legend = LEGEND
        if self.colors is not None:
            color = self.colors.get(slot, 0)
            legend = rgb_int(color) if color else LEGEND_OFF
            if color:
                snap.append_outset_shadow(rounded((x, y, w, h), u * .1), rgb_int(color, .9),
                                          0, 0, u * .03, u * .08)
        if on:
            ring = max(2, u * .045)
            box(snap, (x - ring, y - ring, w + 2 * ring, h + 2 * ring), u * .12, self.tint)
        box(snap, (x, y, w, h), u * .09, SKIRT)
        face = (x + u * .1, y + u * .04, w - u * .2, h - u * .29)
        box(snap, face, u * .08, CAP, CAP_EDGE)
        if on or depth:
            fill = self.tint.copy()
            snap.push_rounded_clip(rounded(face, u * .08))
            if on:
                fill.alpha = .22
                snap.append_color(fill, rect(face))
            if depth:
                share = min(1, depth / TRAVEL)
                fill.alpha = .45
                snap.append_color(fill, rect((face[0], face[1] + face[3] * (1 - share),
                                              face[2], face[3] * share)))
            snap.pop()
        self._text(snap, self.legend(slot), (x, y + h - u * .245, w, u * .24), u * .165, legend)
        badge = self.badges.get(slot)
        value = f"{depth:.2f}" if depth else self.captions.get(slot, "")
        if value:
            top, height = face[1], face[3]
            if badge:
                top, height = top + u * .2, height - u * .2
            self._text(snap, value, (face[0], top, face[2], height), u * .24, VALUE)
        if badge:
            self._text(snap, badge, (face[0], face[1] + u * .03, face[2], u * .22), u * .16,
                       VALUE if depth or on else self.tint)
        if slot == self.cursor and self.get_state_flags() & Gtk.StateFlags.FOCUS_VISIBLE:
            frame = (x + u * .06, y, w - u * .12, h - u * .2)
            snap.append_border(rounded(frame, u * .1), [1.5] * 4, [VALUE] * 4)

    def _text(self, snap, text, area, size, color):
        x, y, w, h = area
        layout = self.create_pango_layout(text)
        font = self.get_pango_context().get_font_description().copy()
        font.set_absolute_size(max(7, size) * Pango.SCALE)
        font.set_weight(Pango.Weight.SEMIBOLD)
        layout.set_font_description(font)
        layout.set_width(int(w * Pango.SCALE))
        layout.set_alignment(Pango.Alignment.CENTER)
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_single_paragraph_mode(True)
        snap.save()
        snap.translate(Graphene.Point().init(x, y + (h - layout.get_pixel_size()[1]) / 2))
        snap.append_layout(layout, color)
        snap.restore()


def rect(area):
    return Graphene.Rect().init(*area)


def rounded(area, radius):
    shape = Gsk.RoundedRect()
    shape.init_from_rect(rect(area), radius)
    return shape


def box(snap, area, radius, fill, edge=None):
    """A filled rounded rectangle, with an optional one pixel edge."""
    if edge:
        box(snap, area, radius, edge)
        x, y, w, h = area
        area, radius = (x + 1, y + 1, w - 2, h - 2), max(0, radius - 1)
    snap.push_rounded_clip(rounded(area, radius))
    snap.append_color(fill, rect(area))
    snap.pop()
