"""Command line for the Akko TAC75 HE."""

import argparse
import contextlib
import dataclasses
import json
import os
import select
import signal
import sys
import time

from . import device, macros, steer
from .device import EFFECT_IDS, EFFECTS, MODE_NAMES, RAPID_TRIGGER, SWITCHES, Keyboard
from .keys import NAMES, SLOTS, format_action, parse_action, parse_keys
from .transport import DeviceError


def color(text):
    text = text.lstrip("#")
    if len(text) != 6:
        raise argparse.ArgumentTypeError("use RRGGBB")
    try:
        return int(text, 16)
    except ValueError:
        raise argparse.ArgumentTypeError("use RRGGBB") from None


def one_key(text):
    slots = parse_keys(text)
    if len(slots) != 1:
        raise ValueError(f"{text!r} is not a single key")
    return slots[0]


def on_off(text):
    if text not in ("on", "off"):
        raise argparse.ArgumentTypeError("use on or off")
    return text == "on"


def cmd_info(kb, args):
    o, light = kb.options(), kb.light()
    print(f"Akko TAC75 HE   firmware {kb.firmware >> 8:x}.{kb.firmware & 255:02x}   {kb.io.path}")
    print(f"profile         {kb.profile() + 1} of {device.PROFILES}{analog_note()}")
    print(f"polling rate    {kb.rate()} Hz")
    print(f"Fn layer        {o['fn_layer'] + 1}   system {o['system']}")
    print(f"options         anti-mistouch {'on' if o['anti_mistouch'] else 'off'}, "
          f"WASD/arrow swap {'on' if o['wasd_swap'] else 'off'}, RT stability {o['rt_stability']}")
    print("light           " + describe_light(light))


def describe_light(light):
    name, options = EFFECTS.get(light.effect, (f"effect {light.effect}", {}))
    text = f"{name}, brightness {light.brightness}, speed {light.speed}, "
    text += "rainbow" if light.rainbow else f"#{light.color:06x}"
    option = next((k for k, v in options.items() if v == light.option), None)
    return text + (f", {option}" if option else "")


def analog_note():
    return f", under {steer.NAME}" if steer.running() else ""


def cmd_profile(kb, args):
    if args.number == 3:
        return drive(kb)
    if args.number:
        steer.leave()
        if kb.profile() != args.number - 1:
            kb.set_profile(args.number - 1)
    print(f"profile {kb.profile() + 1}{analog_note()}")


def cmd_steer(kb, args):
    settings = steer.load()
    changes = dict(steer.PRESETS.get(args.preset, {}))
    changes |= {k: NAMES[one_key(v)] for k in steer.ROLES if (v := getattr(args, k))}
    changes |= {k: v for k in (*steer.LIMITS, "mute") if (v := getattr(args, k)) is not None}
    if changes:
        settings = dataclasses.replace(settings, **changes)
        steer.save(settings)
    if changes and steer.running():
        print(f"saved; {steer.NAME} uses it now")
    elif not args.no_start:
        return drive(kb)
    print(f"keys      left {settings.left}, right {settings.right}, "
          f"throttle {settings.throttle}, brake {settings.brake}; "
          f"{'switched off' if settings.mute else 'still typing'} while it runs\n"
          f"response  {settings.preset() or 'custom'}: dead zone {settings.dead_zone:g} mm, "
          f"full at {settings.full:g} mm, curve {settings.curve:g}, "
          f"smoothing {settings.smoothing:g} ms")


def drive(kb):
    """Run Profile 3 until Ctrl-C, or until another command leaves it."""
    signals = [n for n in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
               if signal.getsignal(n) != signal.SIG_IGN]  # nohup ignores SIGHUP; keep that

    def stop(*_):
        for number in signals:  # a second one must not cut the cleanup short
            signal.signal(number, signal.SIG_IGN)
        sys.exit()

    for number in signals:
        signal.signal(number, stop)
    if terminal := sys.stdout.isatty():
        keys = "are switched off meanwhile" if steer.load().mute else "still type as well"
        print(f"{steer.NAME} runs over profile {kb.profile() + 1}. The keys {keys}.\n"
              "Ctrl-C leaves it.")
    due = 0

    def show(steering, throttle, brake):
        """20 times a second. Never waits for a stopped terminal or a busy reader, because
        the gamepad would freeze with it."""
        nonlocal due
        if time.monotonic() < due or not select.select([], [sys.stdout], [], 0)[1]:
            return
        due = time.monotonic() + .05
        line = f"steering {steering:+.2f}  throttle {throttle:.2f}  brake {brake:.2f}"
        os.write(sys.stdout.fileno(), (f"\r\x1b[K{line}" if terminal else line + "\n").encode())

    try:
        steer.run(kb, show)
    except DeviceError as e:
        if not (terminal and os.path.exists(steer.MUTED)):
            raise  # in the GUI, the window looks after the keys
        print(f"\n{e}\nThe keys are still switched off. Plug the keyboard in to get them back.")
        while os.path.exists(steer.MUTED):
            time.sleep(1)
            with contextlib.suppress(DeviceError), Keyboard() as again:
                steer.repair(again)
        print("The keys work again.")
    finally:
        if terminal:
            print()


def cmd_rate(kb, args):
    if args.hz:
        kb.set_rate(args.hz)
    print(f"{kb.rate()} Hz")


def cmd_options(kb, args):
    changes = {"fn_layer": args.fn_layer and args.fn_layer - 1, "wasd_swap": args.wasd_swap,
               "anti_mistouch": args.anti_mistouch, "rt_stability": args.rt_stability}
    changes = {k: v for k, v in changes.items() if v is not None}
    if changes:
        kb.set_options(**changes)
    cmd_info(kb, args)


def cmd_light(kb, args):
    light = kb.light()
    changed = False
    if args.effect:
        light.effect, light.option, changed = EFFECT_IDS[args.effect], 0, True
    if args.color is not None:
        light.color, light.rainbow, changed = args.color, False, True
    for name in ("speed", "brightness", "rainbow"):
        if getattr(args, name) is not None:
            setattr(light, name, getattr(args, name))
            changed = True
    if args.option:
        options = EFFECTS[light.effect][1]
        if args.option not in options:
            raise ValueError(f"this effect takes: {', '.join(options) or 'no option'}")
        light.option, changed = options[args.option], True
    if changed:
        kb.set_light(light)
    print(describe_light(light))


def cmd_paint(kb, args):
    if not 1 <= args.picture <= device.PICTURES:
        raise ValueError(f"pictures are numbered 1..{device.PICTURES}")
    colors = {} if args.clear else kb.picture(args.picture - 1)
    if set(colors.values()) == {0xFFFFFF}:  # never written
        colors = {}
    for item in args.colors:
        names, _, value = item.rpartition("=")
        try:
            value = color(value)
        except argparse.ArgumentTypeError as e:
            raise ValueError(f"{item!r}: {e}") from None
        colors |= dict.fromkeys(parse_keys(names), value)
    kb.set_picture(args.picture - 1, colors)
    light = kb.light()
    light.effect, light.option = EFFECT_IDS["custom"], args.picture - 1
    kb.set_light(light)


def cmd_keys(kb, args):
    """List the keys whose assignment differs from the factory base layer."""
    if args.fn:
        raw = kb.fn_keymap(args.system, args.fn - 1)
    else:
        raw = kb.keymap(kb.profile())
    for slot, name in NAMES.items():
        action = raw[slot * 4:slot * 4 + 4]
        default = bytes(4) if args.fn else device.default_action(slot)
        if args.all or action != default:
            print(f"{name:10} {format_action(action)}")


def cmd_remap(kb, args):
    actions = {}
    for item in args.assignments:
        name, eq, action = item.partition("=")
        if not eq:
            raise ValueError(f"{item!r}: use key=action")
        slot = one_key(name)
        if action == "default":
            actions[slot] = bytes(4) if args.fn else device.default_action(slot)
        else:
            actions[slot] = parse_action(action)
    if args.fn:
        kb.set_fn_keys(args.system, args.fn - 1, actions)
        return
    if SLOTS["fn"] in actions and parse_action("fn") not in actions.values():
        print("note: no key on this layer is Fn any more; "
              "undo with: tac75he remap fn=default", file=sys.stderr)
    kb.set_keys(kb.profile(), actions)


def cmd_show(kb, args):
    columns = kb.columns()
    print("key        press release    RT  rt-press rt-release bottom   top  mode     switch")
    for slot in parse_keys(args.keys):
        c = {k: v[slot] for k, v in columns.items()}
        mm = {k: c[k] / kb.scale for k in ("press", "release", "rt_press", "rt_release",
                                           "bottom", "top")}
        mode = MODE_NAMES.get(c["mode"] & 0x7F, "?")
        if mode == "snap":
            mode += ":" + NAMES.get(c["partner"], "?")
        print(f"{NAMES[slot]:10} {mm['press']:5.3f}  {mm['release']:5.3f}   "
              f"{'on ' if c['mode'] & RAPID_TRIGGER else 'off'}  {mm['rt_press']:7.3f} "
              f"{mm['rt_release']:9.3f}  {mm['bottom']:5.3f} {mm['top']:5.3f}  {mode:8} "
              f"{SWITCHES.get(c['switch'], c['switch'])}")


def cmd_tune(kb, args):
    release = args.release
    if release is None and args.press is not None:
        release = args.press  # the vendor app keeps the two together as well
    switch = args.switch and next(k for k, v in SWITCHES.items() if slug(v) == args.switch)
    kb.tune(parse_keys(args.keys), rapid_trigger=args.rt, switch=switch, press=args.press,
            release=release, rt_press=args.rt_press, rt_release=args.rt_release,
            bottom=args.bottom, top=args.top)
    cmd_show(kb, args)


def cmd_snap(kb, args):
    kb.set_snap(one_key(args.key1), one_key(args.key2))


def cmd_modtap(kb, args):
    kb.set_mod_tap(one_key(args.key), parse_action(args.hold), parse_action(args.tap), args.ms)


def cmd_toggle(kb, args):
    kb.set_toggle(one_key(args.key), parse_action(args.action), args.repeat)


def cmd_dks(kb, args):
    steps = []
    for item in args.steps:
        action, _, cells = item.rpartition("=")
        if len(cells) != 4 or not set(cells) <= set("0123"):
            raise ValueError(f"{item!r}: use action=CCCC with digits 0-3, for example w=3200")
        steps.append((parse_action(action), tuple(map(int, cells))))
    kb.set_dks(one_key(args.key), args.start, steps)


def cmd_plain(kb, args):
    kb.set_plain(parse_keys(args.keys))


def cmd_macro(kb, args):
    if args.steps:
        kb.set_macro(args.number, macros.parse(" ".join(args.steps)), args.repeat)
    elif args.clear:
        kb.set_macro(args.number, [])
    events, repeat = kb.macro(args.number)
    print(f"x{repeat} {macros.format_events(events)}" if events else "empty")


def cmd_monitor(kb, args):
    print("press keys; Ctrl-C stops")
    while True:
        down = sorted(((mm, s) for s, mm in kb.travel().items() if mm > 0.05), reverse=True)
        line = "  ".join(f"{NAMES[s]} {mm:.2f}" for mm, s in down[:8])
        print(f"\r\x1b[K{line}", end="", flush=True)
        time.sleep(0.02)


def cmd_calibrate(kb, args):
    print("This overwrites the stored calibration of every key.\n"
          "Take your hands off the keyboard for the first seconds, then press each key all\n"
          f"the way down once. Recording stops after {args.seconds} s, or with Ctrl-C from\n"
          "another keyboard.")
    if not args.yes and input("Type yes to start: ").strip() != "yes":
        return
    time.sleep(1)
    deepest = dict.fromkeys(NAMES, 0.0)
    print("hands off...")
    with kb.calibration():
        end = time.monotonic() + args.seconds
        try:
            while (left := end - time.monotonic()) > 0:
                for slot, mm in kb.travel().items():
                    deepest[slot] = max(deepest[slot], mm)
                seen = sum(mm > 2 for mm in deepest.values())
                print(f"\r\x1b[Know press every key: {seen} seen, {left:.0f} s left", end="",
                      flush=True)
                time.sleep(0.02)
        except KeyboardInterrupt:
            pass
    print("\ncalibration mode off")


def cmd_backup(kb, args):
    data = json.dumps(steer.backup(kb))
    with open(args.file, "x") as f:  # never overwrite an earlier backup
        f.write(data)
    print(f"saved to {args.file}")


def cmd_restore(kb, args):
    with open(args.file) as f:
        kb.restore(json.load(f))
    print("restored")


def cmd_reset(kb, args):
    if not args.yes and input("Erase all settings on the keyboard? Type yes: ").strip() != "yes":
        return
    kb.factory_reset()


def slug(text):
    return text.lower().replace(" ", "-")


def parser():
    p = argparse.ArgumentParser(prog="tac75he", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True, metavar="command")

    def add(name, func, text, *arguments):
        c = sub.add_parser(name, help=text, description=text)
        c.set_defaults(func=func)
        for names, options in arguments:
            c.add_argument(*names, **options)

    def arg(*names, **options):
        return names, options

    fn = [arg("--fn", type=int, choices=(1, 2), help="an Fn layer instead of the base layer"),
          arg("--system", choices=list(device.SYSTEMS), default="win", help="OS mode of the Fn layer")]
    yes = arg("--yes", action="store_true", help="do not ask")
    flag = argparse.BooleanOptionalAction

    add("info", cmd_info, "show the keyboard's state")
    add("gui", None, "open the graphical configurator")
    add("profile", cmd_profile, "show or switch the profile; 3 is analog steering, see steer",
        arg("number", type=int, nargs="?", choices=(1, 2, 3)))
    add("steer", cmd_steer, "run Profile 3 (Analog): key depth drives a virtual gamepad. "
        "Options are saved on this PC",
        arg("--preset", choices=list(steer.PRESETS), help="sets the four values below"),
        arg("--dead-zone", type=float, metavar="MM", help="ignored at the top of the travel, 0-1"),
        arg("--full", type=float, metavar="MM", help="depth that counts as fully pressed, 1.2-3.5"),
        arg("--curve", type=float, help="1 is linear, more is finer around the centre, 0.5-3"),
        arg("--smoothing", type=float, metavar="MS", help="evens out jumps but adds delay, 0-200"),
        arg("--left", metavar="KEY"), arg("--right", metavar="KEY"),
        arg("--throttle", metavar="KEY"), arg("--brake", metavar="KEY"),
        arg("--mute", action=flag, default=None,
            help="switch the four keys off on the keyboard while it runs, for games that "
                 "react to both the letters and the gamepad"),
        arg("--no-start", action="store_true", help="only show or save the settings"))
    add("rate", cmd_rate, "show or set the polling rate",
        arg("hz", type=int, nargs="?", choices=list(device.RATES)))
    add("options", cmd_options, "show or set board options",
        arg("--fn-layer", type=int, choices=(1, 2)), arg("--wasd-swap", type=on_off),
        arg("--anti-mistouch", type=on_off),
        arg("--rt-stability", type=int, choices=range(0, 126, 25)))
    add("light", cmd_light, "show or set the lighting effect",
        arg("effect", nargs="?", choices=list(EFFECT_IDS)),
        arg("--color", type=color, metavar="RRGGBB"),
        arg("--rainbow", action=flag, default=None),
        arg("--brightness", type=int, choices=range(5)), arg("--speed", type=int, choices=range(5)),
        arg("--option", help="direction or variant; 1-5 picks the picture for `custom`"))
    add("paint", cmd_paint, "colour single keys in a picture and show it",
        arg("picture", type=int, help="1-5"),
        arg("colors", nargs="+", metavar="KEYS=RRGGBB", help="for example wasd=ff0000"),
        arg("--clear", action="store_true", help="start from an empty picture"))
    add("keys", cmd_keys, "list changed key assignments", *fn,
        arg("--all", action="store_true", help="list every key"))
    add("remap", cmd_remap, "assign actions to keys in the active profile",
        arg("assignments", nargs="+", metavar="KEY=ACTION",
            help="a key, a combo such as ctrl+c, a function such as volup, "
                 "macro:N[:repeat|toggle|hold], raw:HEX or default"), *fn)
    add("show", cmd_show, "show switch settings (mm)",
        arg("keys", nargs="?", default="all", help="such as wasd,space or all"))
    add("tune", cmd_tune, "set actuation and rapid trigger in the active profile (mm)",
        arg("keys", help="such as wasd,space or all"),
        arg("--press", type=float, help="actuation point, 0.1-3.3"),
        arg("--release", type=float, help="release point; follows --press if omitted"),
        arg("--rt", action=flag, default=None, help="rapid trigger"),
        arg("--rt-press", type=float), arg("--rt-release", type=float),
        arg("--bottom", type=float, help="bottom dead zone, 0-1"),
        arg("--top", type=float, help="top dead zone, 0-1"),
        arg("--switch", choices=[slug(v) for v in SWITCHES.values()], help="installed switch type"))
    add("snap", cmd_snap, "snap tap: the later of two keys wins", arg("key1"), arg("key2"))
    add("modtap", cmd_modtap, "one action when held, another when tapped",
        arg("key"), arg("hold"), arg("tap"), arg("--ms", type=int, default=200))
    add("toggle", cmd_toggle, "press once to hold, again to release", arg("key"), arg("action"),
        arg("--repeat", action="store_true", help="press repeatedly while latched"))
    add("dks", cmd_dks, "dynamic keystroke: up to four actions along the travel",
        arg("key"), arg("start", type=float, help="first trigger depth in mm"),
        arg("steps", nargs="+", metavar="ACTION=CCCC",
            help="what to do when passing the start, passing the actuation point, rising past it, "
                 "rising past the start: 0 nothing, 1 tap, 2 hold to next point, 3 keep holding"))
    add("plain", cmd_plain, "turn advanced keys back into normal ones", arg("keys"))
    add("macro", cmd_macro, "show or set a macro (0-49); assign it with remap KEY=macro:N",
        arg("number", type=int),
        arg("steps", nargs="*", help="tap:a down:shift up:shift wait:50 move:5,-5 text:hello"),
        arg("--repeat", type=int, default=1), arg("--clear", action="store_true"))
    add("monitor", cmd_monitor, "show live key depth")
    add("calibrate", cmd_calibrate, "recalibrate the switches",
        arg("--seconds", type=int, default=90), yes)
    add("backup", cmd_backup, "save all settings to a new file", arg("file"))
    add("restore", cmd_restore, "write a backup back", arg("file"))
    add("reset", cmd_reset, "factory reset", yes)
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    if args.command == "gui":
        try:
            from .gtk_gui import main as gui
        except (ImportError, ValueError) as e:  # gi raises ValueError for a missing library
            sys.exit(f"tac75he: the GUI needs PyGObject, GTK 4 and libadwaita 1.5 or newer ({e})")
        return gui()
    try:
        with Keyboard() as kb:
            steer.repair(kb)
            args.func(kb, args)
    except (DeviceError, ValueError, OSError, KeyError) as e:
        sys.exit(f"tac75he: {e}")
    except KeyboardInterrupt:
        print()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


if __name__ == "__main__":
    sys.exit(main())
