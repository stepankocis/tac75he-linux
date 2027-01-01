"""Redraw the README pictures with a simulated keyboard: make screenshots

Never touches a real keyboard or your settings. Needs xvfb-run and ImageMagick.
"""

import json
import os
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).parent
IMAGES = HERE.parent / "docs" / "images"
SIZE = 1180, 840

if "TAC75HE_SHOTS" not in os.environ:  # start again on a private display with private settings
    with tempfile.TemporaryDirectory() as tmp:
        env = {k: v for k, v in os.environ.items()
               if k not in ("WAYLAND_DISPLAY", "GTK_THEME")}
        env |= dict.fromkeys(("TAC75HE_SHOTS", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR"), tmp)
        env |= {"GDK_BACKEND": "x11", "GDK_SCALE": "2", "GSK_RENDERER": "cairo", "LC_ALL": "C.UTF-8",
                "GSETTINGS_BACKEND": "memory", "ADW_DEBUG_COLOR_SCHEME": "prefer-dark",
                "PYTHONPATH": str(HERE.parent), "FAKE_PAD": tmp + "/pad.log",
                "DBUS_SESSION_BUS_ADDRESS": "disabled:"}  # or desktop services move into tmp
        sys.exit(subprocess.run(["xvfb-run", "-a", "-s", "-screen 0 2800x2000x24", sys.executable,
                                 __file__], env=env).returncode)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from fake import FakeTransport  # noqa: E402
from gi.repository import Adw, GLib, Graphene, Gtk  # noqa: E402

from tac75he import device, gtk_gui, steer  # noqa: E402
from tac75he.device import EFFECT_IDS, Keyboard, Light  # noqa: E402
from tac75he.keys import GROUPS, NAMES, SLOTS, parse_action, parse_keys  # noqa: E402

# Everything below has to stay inside the temporary folder and off the real keyboard.
assert steer.CONFIG.startswith(os.environ["TAC75HE_SHOTS"])
held = {SLOTS["w"]: 560, SLOTS["d"]: 380}
os.environ["FAKE_HELD"] = json.dumps(held)
gtk_gui.STEER = [sys.executable, str(HERE / "fake_steer.py"), "steer"]
device.COMMIT_WAIT = 0

fake = FakeTransport()
kb = Keyboard(fake)
kb.tune(list(NAMES), press=1.5, release=1.5)
kb.tune(parse_keys("wasd"), press=.8, release=.8, rapid_trigger=True, rt_press=.1, rt_release=.1)
kb.set_snap(SLOTS["a"], SLOTS["d"])
kb.set_mod_tap(SLOTS["caps"], parse_action("lctrl"), parse_action("esc"), 180)
kb.set_toggle(SLOTS["lshift"], parse_action("lshift"), False)
kb.set_dks(SLOTS["w"], .5, [(parse_action("w"), (3, 2, 0, 0)),
                            (parse_action("lshift"), (0, 2, 0, 0))])
kb.set_keys(0, {SLOTS[k]: parse_action(v) for k, v in {
    "f5": "macro:5", "ins": "volup", "del": "ctrl+shift+esc", "home": "play"}.items()})
colors = dict.fromkeys(NAMES, 0x3B5BFF)
colors |= dict.fromkeys(parse_keys("letters"), 0x9B4DFF)
colors |= dict.fromkeys((SLOTS[k] for k in (*GROUPS["frow"], "space")), 0x17C3E6)
colors |= dict.fromkeys(parse_keys("wasd,arrows"), 0xFF3B6B)
kb.set_picture(0, colors | {SLOTS["esc"]: 0xFFB020})
kb.set_light(Light(EFFECT_IDS["custom"], 2, 4, option=0))

Adw.init()
window = gtk_gui.Window(lambda: kb)
window.set_size_request(*SIZE)  # no window manager here to honour a default size
window.present()
switches, advanced, remap, light, macros, board, analog = window.pages


def settle(ms=700):
    """Let pending reads, animations and drawing finish."""
    loop = GLib.MainLoop()
    GLib.timeout_add(ms, loop.quit)
    loop.run()


def shoot(name, page=None):
    if page:
        window.stack.set_visible_child(page)
    settle()
    width, height = window.get_width(), window.get_height()
    snap = Gtk.Snapshot()
    snap.scale(2, 2)
    Gtk.WidgetPaintable.new(window).snapshot(snap, width, height)
    area = Graphene.Rect().init(0, 0, 2 * width, 2 * height)
    path = IMAGES / f"{name}.png"
    window.get_renderer().render_texture(snap.to_node(), area).save_to_png(str(path))
    subprocess.run(["magick", path, "(", "+clone", "-alpha", "transparent", "-fill", "white",
                    "-draw", f"roundrectangle 0,0 {2 * width - 1},{2 * height - 1} 24,24", ")",
                    "-compose", "DstIn", "-composite", "-strip", "-resize", "1770x",
                    "-colors", "256", f"PNG8:{path}"], check=True)
    print(path, width, height)


settle(1500)
window.board.select(parse_keys("wasd"))
shoot("switches", switches)
window.board.select([SLOTS["w"]])
shoot("advanced", advanced)
window.board.select([SLOTS["del"]])
shoot("remap", remap)
window.board.select([])
shoot("lighting", light)

window.stack.set_visible_child(analog)
fake.travel = [held.get(s, 0) for s in range(128)]
window.profiles[2].set_active(True)
window.live.set_active(True)
settle(4500)  # until the message about the new profile is gone
shoot("analog", analog)
window.profiles[0].set_active(True)
settle()
window.shut_down()
