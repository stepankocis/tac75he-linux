# TAC75 HE protocol (RongYuan RY5088, device 2782)

Sources, by how far to trust them:

- **board**: observed on a real keyboard, firmware 5.02
- **vendor**: read from the web driver's class for `ry5088_akko_tac75he_8k_dm`
  (`web.akkogear.com`, fetched 2027-01-01; hashes at the end)

All reads and all writes below are confirmed on the board unless marked vendor-only.

## Transport

USB `3151:502d`, interface 2, usage page `FFFF` usage 2: one 64-byte feature report without an
ID. Send a request with SET_FEATURE, fetch the reply with GET_FEATURE. Replies are ready within
about 0.6 ms (board).

- Checksum: `FF - (sum of bytes 0..6)` at byte 7. For `07` (lighting) it covers bytes 0..7 and
  sits at byte 8.
- Paged reads return raw data; other replies echo the opcode in byte 0.
- A write sent about 15 ms after a commit was silently lost in 2 of 3 tries; none of 6 were
  lost at 50 ms and above. A saved key assignment reads back after about 115 ms (board).
- There is no write acknowledgement, so read back.
- Reads need no pause before the request (board: 4668 replies to alternating requests, none
  wrong). One page then takes about 2.5 ms: three transfers of 0.5 ms and the wait for the reply.

## Commands

| set | get | payload after the opcode |
|---|---|---|
| | `8F` | reply: id u32 at 1, firmware u16 at 7, bootloader flag at 9 |
| `04` | `84` | profile 0..1 |
| `03` | `83` | 0, rate: 0=8000 1=4000 2=2000 3=1000 4=500 5=250 6=125 Hz |
| `09` | `89` | system (get only), active Fn layer, anti-mistouch, RT stability / 25, WASD swap |
| `07` | `87` | effect, 4 - speed, brightness 0..4, option << 4 \| colour flag, R, G, B |
| `0C` | `8C` | picture 0..4, `FF`, page, (set) length, last; RGB per slot, 378 bytes written |
| `0A` | `8A` | set: profile, slot, 0, 0, commit, sub-layer; action at 8. get: profile, `FF`, page, sub-layer |
| `10` | `90` | set: system, Fn layer, slot; action at 8. get: system, Fn layer, `FF`, page |
| `0B` | `8B` | macro, page, (set) 56, last; data at 8 |
| `65` | `E5` | set: column, 0, slot, commit; value at 8. get: column, 1, page |
| `1C` | | 1 / 0: record the rest position (vendor-only) |
| `1E` | | 1 / 0: record the bottom position (vendor-only) |
| `01` | | factory reset (vendor-only) |

The driver never sends `7F` (bootloader), `AC` (flash erase) or `BA` (firmware upload).

**Colour flag**: 7 is rainbow and 8 is the RGB bytes on this board; most RongYuan boards have
them the other way round. 0..6 are presets. White is sent as `FA FF FA`.

**Macro read bug**: writes and playback place macro *n* at *n* x 256 bytes, but `8B` reads at
index x 512. Macro *n* is read as index *n* / 2, using pages 4..7 when *n* is odd. Index 32 and
up runs into the pictures (board: all five matched at a 384-byte stride from `0x4000`).

## Keys

128 slots, six per column, left to right; the table is in `tac75he/keys.py`. An action is
four bytes: a key `00 00 key 00`, a combo `00 00 mod key` or `00 mod mod key`, `01` mouse, `02` system, `03` consumer usage, `08` profile, `09 mode n 0`
macro (mode 0 play count, 1 toggle, 2 while held), `0A 01` Fn, `0D` lighting.

An action of four zeros switches a key off. An `0A` write without the commit flag changes nothing
that can be read back, so there is no temporary assignment: everything goes to permanent memory
(board, tried on an unused slot).

## Switch columns

Values belong to the active profile. Travel is u16 in 0.005 mm from firmware 5.00 (0.01 mm from
3.00).

| column | meaning | | column | meaning |
|---|---|---|---|---|
| 0 | actuation | | 7 | mode, u8 |
| 1 | release | | 8 | DKS actions, 4 bytes (set) |
| 2 | rapid trigger press step | | 9 | snap partner slot, u8, `FF` none |
| 3 | rapid trigger release step | | 10 | DKS actions of all keys (get) |
| 4 | DKS start | | 251 | top dead zone, u8 |
| 5 | mod-tap time / 10 ms, u8 | | 252 | switch type, u8 |
| 6 | bottom dead zone | | 254 | live travel (get) |

Every column is read in 64-byte pages. Live travel has 32 keys per page, so the keys of analog
steering need only one or two of its three pages: WASD are on page 0, the arrows on page 2.

Columns hold 126 keys. Slots 126 and 127 read as unrelated memory and must not be written.

Mode: bit 7 is rapid trigger; the rest is 0 normal, 2 DKS, 3 mod-tap, 4 toggle, 5 repeating
toggle, 7 snap. Extra actions sit in sub-layers 0..3 of the key's slot: mod-tap uses 0 for hold
and 1 for tap. A DKS byte has four 2-bit cells, low bits first: passing the start, passing the
actuation point, rising past it, rising past the start; 0 nothing, 1 tap, 2 press until the next
point, 3 keep pressed.

## Vendor files

    85e132a179717f0939c9097302bf949aad14f329ef0a0d85f8ae925fb13a143e  js/db09bebc.js
    e0b022685def80a50fea7f4b48b7db4db44189b3aa259f7c6c1b1f0792923b96  js/8b4d8711.js
    4dbb33e50542c7916d0e5e8935cd52d59c7341e0e4b6604ae2f6bf00a20a334a  js/4127feb6.js
