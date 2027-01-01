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

It does not update firmware.

## Install

```sh
make udev       # once: lets your user open the configuration interface (asks for sudo)
make install    # installs to ~/.local, with a menu entry
```

Needs Python 3.11+ and, for the GUI, PyQt6 (`python-pyqt6` on Arch, `python3-pyqt6` on
Debian and Fedora). The rule opens only the configuration interface, not the two that carry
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
```

Switch settings, `remap` without `--fn`, and advanced keys apply to the active profile.
`tac75he COMMAND --help` explains each command.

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
