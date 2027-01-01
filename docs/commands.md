# Commands

`tac75he --help` lists all commands, and `tac75he COMMAND --help` explains one of them. Distances
are in millimetres.

Switch settings, advanced keys, and `remap` without `--fn` apply to the active profile.

## Look and save

```sh
tac75he info                                # firmware, profile, polling rate, lighting
tac75he show wasd                           # switch settings of some keys, or of all
tac75he keys                                # keys that do something else than at the factory
tac75he monitor                             # live key depth, until Ctrl-C
tac75he backup before.json                  # never overwrites an existing file
tac75he restore before.json
```

## Switches

```sh
tac75he tune wasd --press 0.8 --rt --rt-press 0.1 --rt-release 0.1
tac75he tune all --press 1.5 --no-rt
```

Name keys one by one (`w,a,s,d`) or as a group: `all`, `wasd`, `arrows`, `letters`, `digits`,
`frow`.

## Advanced keys

```sh
tac75he snap a d                            # of two keys, the one pressed last wins
tac75he modtap caps lctrl esc --ms 180      # hold: Ctrl, tap: Esc
tac75he toggle lshift lshift                # press once to hold, again to release
tac75he dks w 0.5 w=3200 lshift=0200        # lightly: W, fully: W and Shift
tac75he plain caps,w                        # back to normal keys
```

In `dks`, the number after the key is the start point. Each action has four digits, one for each
moment of a press: going down past the start, down past the actuation point, up past the actuation
point, and up past the start. `0` does nothing, `1` taps, `2` holds until the next point, and `3`
keeps holding.

## Remap and macros

```sh
tac75he remap ins=volup del=ctrl+shift+esc
tac75he remap p=play --fn 2                 # on the second Fn layer
tac75he remap ins=default                   # undo
tac75he macro 5 "text:hello wait:100 tap:enter"
tac75he remap f12=macro:5
```

## Lighting

```sh
tac75he light wave --rainbow --option down
tac75he light static --color ff8800 --brightness 3
tac75he paint 1 wasd=ff0000 esc=00ff00      # colours single keys in picture 1 and shows it
```

## Keyboard

```sh
tac75he profile 2                           # switch the profile; 3 is analog steering
tac75he rate 8000
tac75he options --wasd-swap on --fn-layer 2
tac75he calibrate                           # overwrites the stored calibration
tac75he reset                               # factory reset
```

`calibrate` and `reset` ask before they start, and are not available in the app.

## Analog steering

See [the analog guide](analog.md).
