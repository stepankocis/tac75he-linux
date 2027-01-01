# tac75he-linux

Linux configurator for the **Akko TAC75 HE** keyboard: a command-line tool and a GUI that
replace Akko's web driver and Akko Hub. Typing never needed a driver; this covers everything
the vendor app configures.

- actuation, release, rapid trigger, dead zones and switch type per key
- snap tap, mod-tap, toggle and dynamic keystroke (DKS)
- key remapping on the base and Fn layers, macros
- lighting effects and five per-key colour pictures
- profiles, polling rate (up to 8 kHz), board options
- live key depth, calibration, backup and restore
- analog steering: a third profile that turns key depth into a gamepad's stick and triggers

It does not update firmware.

## Install

```sh
make udev       # once: lets your user open the configuration interface (asks for sudo)
make install    # installs to ~/.local, with a menu entry
make udev-gamepad   # only for analog steering, and only if Steam is not installed
```

Needs Python 3.11+ and, for the GUI, GTK 4 with libadwaita 1.5 or newer (`python-gobject
libadwaita` on Arch, `python3-gi gir1.2-adw-1` on Debian, `python3-gobject libadwaita` on
Fedora). The rule opens only the configuration interface, not the two that carry
keystrokes. To run without installing: `python3 -m tac75he.cli`.

## Use

```sh
tac75he backup before.json                  # do this first
tac75he gui
tac75he info
tac75he show wasd
tac75he tune wasd --press 0.8 --rt --rt-press 0.1 --rt-release 0.1
tac75he tune all --press 1.5 --no-rt
tac75he snap a d
tac75he modtap caps lctrl esc --ms 180      # hold: Ctrl, tap: Esc
tac75he dks w 0.5 w=3200                    # see tac75he dks --help
tac75he plain caps,w                        # back to normal keys
tac75he remap ins=volup del=ctrl+shift+esc
tac75he remap p=play --fn 2
tac75he macro 5 "text:hello wait:100 tap:enter"
tac75he remap f12=macro:5
tac75he light wave --rainbow --option down
tac75he paint 1 wasd=ff0000 esc=00ff00
tac75he monitor
tac75he profile 3                           # analog steering, until Ctrl-C
```

Switch settings, `remap` without `--fn`, and advanced keys apply to the active profile.
`tac75he COMMAND --help` explains each command.

### GUI

`tac75he gui` opens the GTK4 window. Select keys on the picture by clicking, Ctrl-clicking or
dragging, or with the arrow keys, Space and Ctrl+A. The open tab decides what the keys show:
actuation, advanced behaviour, remaps or backlight colours. Only settings you changed are
written, so keys with different values can be edited together.

Calibration and factory reset are command-line only.

### Analog steering: Profile 3 (Analog)

Games see an Xbox 360 gamepad: how far A and D are pressed moves the left stick, W is the right
trigger (throttle) and S the left one (brake). Select **Profile 3 (Analog)** at the top of the
window, or run `tac75he profile 3`. Going back to profile 1 or 2, Ctrl-C, closing the window or
unplugging the keyboard centres the gamepad and removes it.

```sh
tac75he steer --preset racing               # racing, direct, quick or smooth; then starts
tac75he steer --dead-zone 0.3 --full 2.8 --curve 1.8 --smoothing 30
tac75he steer --left left --right right --throttle up --brake down
tac75he steer --mute                        # the four keys stop typing; --no-mute undoes it
tac75he steer --no-start                    # show the settings, or save some without starting
```

The Analog tab has the same settings and shows the gamepad's position. They are stored on the
PC in `~/.config/tac75he/steer.json`, and a running session picks up changes within a second.

- The keyboard itself has only two profiles. This one is a program that reads the key depth
  about 330 times a second, so it works **only while that program or the window is running**.
- **The keys still type**, unless you turn on **Stop the keys typing** in the Analog tab or use
  `--mute`. That is for games that react to both the letter and the stick, and can be switched
  at any time. Without it nothing is written to the keyboard.
- Stopping them empties the four keys in the active profile, in the keyboard's own memory, and
  puts them back when you leave. If the PC crashes or the cable comes out first, they **stay
  off until this program runs again** (any command, or the window). To type before that, switch
  to the other profile on the keyboard; the Fn layer usually has profile 1 on Fn+F9 and
  profile 2 on Fn+F10.
- **Some anti-cheat systems object to virtual gamepads.** Check the rules of an online game
  before using this in it.
- It creates the gamepad through `/dev/uinput`. Steam's udev rule already allows that;
  otherwise `make udev-gamepad` does. Either lets every program you run create input devices.
- Changing keyboard settings or calibrating meanwhile centres the gamepad for that moment.

## Supported hardware

Device ID 2782 with the RongYuan controller (`3151:502d`), developed on firmware 5.02.
Anything else is refused, because other keyboards share the USB ID but not the tables. Some
TAC75 HE boards have a Beiying controller instead; those are not supported here. For them, or
for other Akko and MonsGeek boards, see
[monsgeek-akko-linux](https://github.com/echtzeit-solutions/monsgeek-akko-linux) and
[open-akko](https://github.com/kayzidev/open-akko).

## Development

`make test` runs against a simulated keyboard, no hardware needed. The write packets are
compared with ones recorded from the vendor driver's own code. The protocol is described in
[docs/protocol.md](docs/protocol.md).

Not affiliated with Akko.
