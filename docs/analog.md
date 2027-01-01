# Analog steering: Profile 3 (Analog)

Games see an Xbox 360 gamepad, moved by how far you press the keys:

| Key | Gamepad | In a racing game |
|---|---|---|
| A and D | left stick | steering |
| W | right trigger | throttle |
| S | left trigger | brake |

## Start and stop

1. If Steam is not installed, run `make udev-gamepad` once in the downloaded folder. It allows
   programs to create a virtual gamepad; Steam's own rule already does. Either lets *every* program
   you run create input devices.
2. Select **Profile 3 (Analog)** at the top of the window, or run `tac75he profile 3`.
3. To stop, go back to profile 1 or 2, close the window, or press Ctrl-C in the terminal. The
   gamepad is centred and removed. The same happens when the keyboard is unplugged.

The keyboard itself has only two profiles. This third one is a program that reads the key depth
about 330 times a second, so it works **only while the window or the command is running**.

## Before you play online

**Some anti-cheat systems object to virtual gamepads.** Check the rules of the game first.

## The keys still type

Games that react to both the letter and the stick can get confused. For those, turn on **Stop the
keys typing** on the Analog tab, or use `tac75he steer --mute`. You can switch it at any time.

This empties the four keys in the active profile, in the keyboard's own memory, and puts them back
when you leave. If the PC crashes or the cable comes out first, they **stay off until this program
runs again**: open the window or run any command. To type before that, switch to the other profile
on the keyboard; the Fn layer usually has profile 1 on Fn+F9 and profile 2 on Fn+F10.

With the switch off, nothing is written to the keyboard.

## Adjust the feel

The Analog tab and `tac75he steer` have the same settings:

```sh
tac75he steer --preset racing               # racing, direct, quick or smooth; then starts
tac75he steer --dead-zone 0.3 --full 2.8 --curve 1.8 --smoothing 30
tac75he steer --left left --right right --throttle up --brake down
tac75he steer --mute                        # the four keys stop typing; --no-mute undoes it
tac75he steer --no-start                    # show the settings, or save some without starting
```

| Setting | What it does |
|---|---|
| Dead zone | Ignores this much at the top of the press |
| Fully pressed at | The depth that counts as all the way |
| Curve | 1 is even; higher is finer around the centre |
| Smoothing | Evens out jumps, but adds some delay |

They are stored on the PC in `~/.config/tac75he/steer.json`, and a running session picks up changes
within a second. Changing keyboard settings or calibrating meanwhile centres the gamepad for that
moment.
