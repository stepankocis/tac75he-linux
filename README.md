# tac75he-linux

**Set up your Akko TAC75 HE keyboard on Linux.** A desktop app and a command-line tool that do
the job of Akko's web driver and Akko Hub: actuation, rapid trigger, lighting, remapping, macros
and more.

![The app: every key shows its actuation point, and WASD is set to 0.80 mm with rapid trigger](docs/images/switches.png)

Typing works on Linux without this. You only need it to change the keyboard's settings, and they
stay in the keyboard afterwards.

[Install](#install) · [First steps](#first-steps) · [What it can do](#what-it-can-do) ·
[Terminal](#from-the-terminal) · [Help](#something-is-wrong) · [Supported keyboards](#supported-keyboards)

## Install

**1. Get what it needs**

| Your system | Command |
|---|---|
| Arch, Manjaro, CachyOS | `sudo pacman -S --needed git make python-gobject libadwaita` |
| Debian 13, Ubuntu 24.04 or newer | `sudo apt install git make python3-venv python3-gi gir1.2-adw-1` |
| Fedora | `sudo dnf install git make python3-gobject libadwaita` |

Elsewhere you need Python 3.11 or newer, and for the app PyGObject, GTK 4 and libadwaita 1.5 or
newer.

**2. Download and install**

```sh
git clone https://github.com/stepankocis/tac75he-linux
cd tac75he-linux
make udev       # allows your user to change the keyboard's settings; asks for your password
make install    # installs for your user only, in ~/.local
```

**3. Open "Akko TAC75 HE"** from your application menu, or run `tac75he gui`.

To update, run `git pull` and `make install` again. To remove it, run `make uninstall`; the
permission from `make udev` is the file `/etc/udev/rules.d/70-tac75he.rules`.

## First steps

1. **Make a backup.** On the **Keyboard** tab, press **Save…** next to *Back up*. You can go back
   to it at any time.
2. **Select keys** on the picture. Click one, drag over several, or use the buttons below it, such
   as **WASD**.
3. **Change something** on one of the tabs.
4. **Press the blue button** on the right. Nothing is written to the keyboard before that, and
   only what you changed is written.

Good to know: the keyboard has two profiles, and key settings belong to the one selected at the
top left. Turn on **Live key depth** to watch how far each key is pressed.

## What it can do

### Tune how keys respond

On the **Switches** tab, set how far a key travels before it registers, for each key separately.
**Rapid trigger** lets a key go the moment you start lifting it, instead of at a fixed point. The
picture at the top of this page shows it.

### Give keys extra behaviour

![The Advanced keys tab: W is a dynamic keystroke, A and D are paired, Caps is a mod-tap key](docs/images/advanced.png)

| Behaviour | What it does | Example |
|---|---|---|
| Snap tap | Of two keys, the one pressed last wins | A and D in shooters |
| Mod-tap | One action when held, another when tapped | Caps: hold for Ctrl, tap for Esc |
| Toggle | Press once to hold, again to release | Shift that stays down |
| Dynamic keystroke (DKS) | Different actions along one press | W: lightly to walk, fully to run |

### Light it up

![The Lighting tab with a colour for every key](docs/images/lighting.png)

Choose one of the built-in effects, or paint the keys yourself. The keyboard stores five pictures.

### Remap keys and record macros

![The Remap tab: Ins is volume up, Home is play, F5 runs a macro](docs/images/remap.png)

A key can become another key, a shortcut such as `ctrl+shift+esc`, a media or mouse button, or one
of 50 macros. The Fn layers can be changed too.

### Steer with your keys

![The Analog tab: W and D are partly pressed, and the virtual gamepad follows](docs/images/analog.png)

**Profile 3 (Analog)** turns the keys into an Xbox 360 gamepad: the further you press A or D, the
sharper you steer, and W and S become throttle and brake. It works while the app is open.

Read [the analog guide](docs/analog.md) before you use it. It covers the one extra install step
some systems need, keys that still type, and online games with anti-cheat.

### And also

Polling rate up to 8000 Hz, dead zones, switch type, swapping WASD with the arrows, ISO layout,
backup and restore, and calibration.

## From the terminal

Everything works without the app too:

```sh
tac75he backup before.json                 # do this first
tac75he info                               # the keyboard's state
tac75he tune wasd --press 0.8 --rt --rt-press 0.1 --rt-release 0.1
tac75he remap ins=volup del=ctrl+shift+esc
tac75he light wave --rainbow
```

See [all commands with examples](docs/commands.md), or run `tac75he --help`.

## Something is wrong

| What you see | What to do |
|---|---|
| *No permission to open /dev/hidraw…* | Run `make udev` in the downloaded folder, then plug the keyboard in again |
| *No TAC75 HE (RongYuan controller) found* | Check the cable, then [whether your board is supported](#supported-keyboards) |
| *No permission to open /dev/uinput* | Run `make udev-gamepad` in the downloaded folder; only analog steering needs it |
| *The GUI needs PyGObject, GTK 4 and libadwaita* | Install the packages from [step 1](#install) |
| `tac75he: command not found` | Add `~/.local/bin` to your `PATH`, or run `~/.local/bin/tac75he` |
| A setting made things worse | Restore your backup on the **Keyboard** tab, or run `tac75he restore before.json` |
| W, A, S and D stopped typing after analog steering | Open the app once with the keyboard plugged in |

Anything else: [open an issue](https://github.com/stepankocis/tac75he-linux/issues) and include
what `tac75he info` prints.

## Supported keyboards

Only the **Akko TAC75 HE with the RongYuan controller**. To check, run `lsusb | grep 3151:502d`:
it has to print a line. Other keyboards share that number, so the program also asks the keyboard
for its model (2782) and refuses anything else.

It was developed on firmware 5.02. It never updates the firmware.

Some TAC75 HE boards have a Beiying controller and do not work with this. For those, and for other
Akko and MonsGeek keyboards, look at
[monsgeek-akko-linux](https://github.com/echtzeit-solutions/monsgeek-akko-linux) and
[open-akko](https://github.com/kayzidev/open-akko).

## Development

`make test` runs the tests on a simulated keyboard, so no hardware is needed. What the program
writes is compared with packets recorded from Akko's own driver. The protocol is described in
[docs/protocol.md](docs/protocol.md). `make screenshots` redraws the pictures on this page, also
with the simulated keyboard.

## License

[MIT](LICENSE). This is an independent project, not affiliated with Akko. Use it at your own risk.
