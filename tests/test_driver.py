import json
import pathlib

import pytest
from fake import FakeTransport

from tac75he import device, keys, macros, transport
from tac75he.device import Keyboard, Light
from tac75he.keys import SLOTS, format_action, parse_action, parse_keys
from tac75he.transport import DeviceError

# Recorded by running the vendor driver's own class for this board under Node.
VENDOR = {k: [bytes.fromhex(p) for p in v] for k, v in json.loads(
    (pathlib.Path(__file__).parent / "fixtures/vendor_packets.json").read_text()).items()}
A, D = SLOTS["a"], SLOTS["d"]


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(device.time, "sleep", lambda _: None)


@pytest.fixture
def kb():
    return Keyboard(FakeTransport())


def writes(kb, run):
    kb.io.log.clear()
    run()
    return list(kb.io.log)


def unordered(packets):
    """Ignore order, the commit flag's position and the checksum it changes."""
    return sorted(p[:4] + p[8:] for p in packets)


@pytest.mark.parametrize("name, run", [
    ("profile1", lambda k: k.set_profile(1)),
    ("rate1000", lambda k: k.set_rate(1000)),
    ("rate8000", lambda k: k.set_rate(8000)),
    ("options", lambda k: k.set_options(fn_layer=1, anti_mistouch=True, rt_stability=50,
                                        wasd_swap=True)),
    ("light_wave", lambda k: k.set_light(Light(4, 3, 2, 0x112233, True, 3))),
    ("light_static_white", lambda k: k.set_light(Light(1, 2, 4))),
    ("light_custom", lambda k: k.set_light(Light(13, 0, 4, option=2))),
    ("picture2", lambda k: k.set_picture(2, {SLOTS["esc"]: 0xFF0000, SLOTS["right"]: 0x0102FF})),
    ("key_a_ctrl_c", lambda k: k.set_keys(1, {A: parse_action("ctrl+c")})),
    ("key_a_sub1", lambda k: k.set_keys(0, {A: parse_action("b")}, 1)),
    ("fn_mac_a", lambda k: k.set_fn_keys("mac", 1, {A: parse_action("volup")})),
    ("macro3", lambda k: k.set_macro(
        3, macros.parse("down:a wait:30 up:a wait:500 move:10,-5 wait:12"), 2)),
])
def test_packets_equal_vendor(kb, name, run):
    assert writes(kb, lambda: run(kb)) == VENDOR[name]


def test_switch_packets_equal_vendor(kb):
    sent = writes(kb, lambda: kb.tune([A], rapid_trigger=True, press=1.5, release=1.4,
                                      bottom=.3, rt_press=.2, rt_release=.25, top=.1))
    vendor = [p for p in VENDOR["tune_a"] if p[1] != 6]  # 0.3 mm is already set
    assert unordered(sent) == unordered(vendor)
    assert [p[4] for p in sent] == [0] * (len(sent) - 1) + [1]
    assert sent[-1][1] == 7, "the mode goes last"

    sent = writes(kb, lambda: kb.set_snap(A, D))
    assert unordered(p for p in sent if p[1] == 9 or p[8] & 0x7F) == unordered(
        bytes((*p[:8], p[8] | (0x80 if p[1] == 7 and p[3] == A else 0))) + p[9:]
        for p in VENDOR["snap_a_d"])


def test_advanced_packets_equal_vendor(kb):
    sent = writes(kb, lambda: kb.set_mod_tap(A, parse_action("ctrl"), parse_action("a"), 200))
    assert unordered(p for p in sent if p[0] == 0x65) == unordered(VENDOR["mt_a"])
    kb = Keyboard(FakeTransport())
    sent = writes(kb, lambda: kb.set_dks(A, .5, [
        (parse_action("a"), (3, 2, 0, 0)), (parse_action("b"), (0, 1, 0, 0))]))
    assert unordered(p for p in sent if p[0] == 0x65) == unordered(VENDOR["dks_a"])


def test_calibration_and_reset_equal_vendor(kb):
    def run():
        with pytest.raises(KeyboardInterrupt), kb.calibration():
            raise KeyboardInterrupt  # must still be switched off
    assert writes(kb, run) == VENDOR["calibrate"]
    assert writes(kb, kb.factory_reset) == VENDOR["reset"]


def test_forbidden_opcodes():
    for op in (0x7F, 0xAC, 0xBA, 0xF8, 0x00):
        with pytest.raises(DeviceError):
            transport.build([op])


def test_wrong_boards_are_refused():
    for fake in (FakeTransport(device_id=2648), FakeTransport(firmware=0x0200)):
        with pytest.raises(DeviceError):
            Keyboard(fake)


def test_discovery_wants_the_rongyuan_interface(tmp_path):
    rongyuan = "06ffff0902a10109021580257f95407508b102c0"
    for i, (ids, desc) in enumerate([
            ("00003151:0000502D", "05010906a101"),     # keystrokes
            ("00003151:0000502D", "06ffff0901a1018509"),  # Beiying
            ("00003151:0000502E", rongyuan), ("00003151:0000502D", rongyuan)]):
        node = tmp_path / f"hidraw{i}" / "device"
        node.mkdir(parents=True)
        (node / "uevent").write_text(f"HID_ID=0003:{ids}\n")
        (node / "report_descriptor").write_bytes(bytes.fromhex(desc))
    assert transport.find_paths(tmp_path) == ["/dev/hidraw3"]


def test_lost_writes_are_resent_or_reported(kb):
    kb.io.drop = 2
    kb.tune([A, D], press=1.0)
    assert kb.column("press")[A] == kb.column("press")[D] == 200
    kb.io.drop = 1000
    with pytest.raises(DeviceError):
        kb.tune([A], press=2.0)
    with pytest.raises(DeviceError):
        kb.set_profile(1)


def test_slow_commits_are_not_written_twice(kb):
    kb.io.lag = 16  # two whole reads
    assert len(writes(kb, lambda: kb.set_keys(0, {A: parse_action("b")}))) == 1


def test_limits(kb):
    for bad in ({"press": 0}, {"press": 3.4}, {"rt_press": 0}, {"bottom": 1.5}):
        with pytest.raises(ValueError):
            kb.tune([A], **bad)
    for call in (lambda: kb.set_macro_raw(50, b"x"), lambda: kb.set_picture(5, {}),
                 lambda: kb.set_profile(2), lambda: kb.set_rate(1234),
                 lambda: kb.set_light(Light(20)), lambda: kb.set_light(Light(1, speed=5))):
        with pytest.raises(ValueError):
            call()


def test_rapid_trigger_never_gets_a_zero_step(kb):
    kb.tune([A], rapid_trigger=True)
    assert kb.column("rt_press")[A] == kb.column("rt_release")[A] == 40


def test_mod_tap_and_back(kb):
    kb.tune([A], rapid_trigger=True)
    kb.set_mod_tap(A, parse_action("ctrl"), parse_action("a"), 150)
    assert kb.keymap(0, 0)[A * 4:A * 4 + 4] == parse_action("ctrl")  # sub-layer 0: hold
    assert kb.keymap(0, 1)[A * 4:A * 4 + 4] == parse_action("a")
    assert kb.column("mode")[A] == 0x83 and kb.column("tap_time")[A] == 15
    kb.set_plain([A])
    assert kb.keymap(0, 0)[A * 4:A * 4 + 4] == parse_action("a")
    assert kb.keymap(0, 1)[A * 4:A * 4 + 4] == bytes(4)
    assert kb.column("mode")[A] == 0x80


def test_plain_keeps_a_normal_remap(kb):
    kb.set_keys(0, {A: parse_action("esc")})
    kb.set_plain([A])
    assert kb.keymap(0)[A * 4:A * 4 + 4] == parse_action("esc")


def test_snap_frees_old_partners(kb):
    w = SLOTS["w"]
    kb.set_snap(A, D)
    kb.set_snap(A, w)
    mode = kb.column("mode")
    assert (mode[A], mode[w], mode[D]) == (7, 7, 0)
    kb.set_mod_tap(w, parse_action("ctrl"), parse_action("w"))
    assert kb.column("mode")[A] == 0


def test_macro_readback_and_shrinking(kb):
    long = macros.parse("text:" + "abcdefghij" * 4)
    kb.set_macro(4, macros.parse("tap:x"))
    kb.set_macro(5, long)
    assert kb.macro(5) == (long, 1) and kb.macro(4)[0] == macros.parse("tap:x")
    assert kb.macro(6) == ([], 1)  # erased
    # 54 bytes of data: the terminator falls on the next page.
    events = macros.parse("tap:a " * 13)
    assert len(macros.encode(events)) == 54
    kb.set_macro(5, events)
    assert kb.macro(5) == (events, 1)
    kb.set_macro(5, [])
    assert kb.macro(5)[0] == []


@pytest.mark.parametrize("text", [
    "tap:a", "text:Hi", "down:mouse1 wait:200 up:mouse1 wait:5 move:-10,127 wait:300"])
def test_macro_round_trip(text):
    events = [(k, v, max(1, d)) for k, v, d in macros.parse(text)]
    assert macros.decode(macros.encode(events, 7).ljust(256, b"\0")) == (events, 7)
    assert macros.parse(macros.format_events(events)) == events


@pytest.mark.parametrize("bad", ["hop:a", "wait:5", "tap:nokey", "move:200,0"])
def test_bad_macros(bad):
    with pytest.raises(ValueError):
        macros.parse(bad)


def test_macro_too_long():
    with pytest.raises(ValueError):
        macros.encode(macros.parse("text:" + "a" * 64))


@pytest.mark.parametrize("text, raw", [
    ("a", "00000400"), ("ctrl+c", "0000e006"), ("ctrl+shift+esc", "00e0e129"),
    ("fn", "0a010000"), ("volup", "0300e900"), ("disabled", "00000000"),
    ("macro:3:hold", "09020300"), ("raw:0d030100", "0d030100"), ("shift", "0000e100")])
def test_actions(text, raw):
    assert parse_action(text).hex() == raw
    assert parse_action(format_action(bytes.fromhex(raw))).hex() == raw


@pytest.mark.parametrize("bad", ["", "a+b", "nokey", "ctrl+alt+shift+a", "macro:50", "raw:00"])
def test_bad_actions(bad):
    with pytest.raises(ValueError):
        parse_action(bad)


def test_every_action_survives_formatting():
    for a in range(0, 24):
        for b in (0, 1, 4, 224):
            for c in (0, 4, 225, 255):
                for d in (0, 1, 6):
                    raw = bytes((a, b, c, d))
                    assert parse_action(format_action(raw)) == raw


def test_keys_and_layouts():
    assert parse_keys("wasd,w,arrows")[:4] == [SLOTS[k] for k in "wasd"]
    assert parse_keys(",") == [SLOTS["comma"]]
    with pytest.raises(ValueError):
        parse_keys("wasd,bogus")
    for layout, count in ((keys.LAYOUT_ANSI, 83), (keys.LAYOUT_ISO, 84)):
        names = [k if isinstance(k, str) else k[0] for row in layout for k in row
                 if not isinstance(k, (int, float))]
        assert len(names) == len(set(names)) == count
        assert set(names) <= set(SLOTS)
        for row in layout:
            assert sum(k if isinstance(k, (int, float)) else 1 if isinstance(k, str) else k[1]
                       for k in row) == 16


def test_light_decodes_presets_and_white():
    assert Light.decode(bytes((0x87, 1, 2, 4, 1, 9, 9, 9))).color == 0x00FF00
    assert Light.decode(bytes((0x87, 1, 2, 4, 8, 0xFA, 0xFF, 0xFA))).color == 0xFFFFFF
    assert Light.decode(bytes((0x87, 4, 0, 4, 0x27, 1, 2, 3))) == Light(4, 4, 4, 0x010203, True, 2)


def test_backup_restores_everything(kb):
    saved = json.loads(json.dumps(kb.backup()))
    kb.tune(parse_keys("all"), rapid_trigger=True, press=.5)
    kb.set_snap(A, D)
    kb.set_dks(SLOTS["q"], .5, [(parse_action("q"), (3, 2, 0, 0))])
    kb.set_profile(1)
    kb.set_keys(1, {A: parse_action("esc")})
    kb.set_fn_keys("win", 0, {A: parse_action("mute")})
    kb.set_macro(7, macros.parse("text:hello"))
    kb.set_picture(1, {A: 0x123456})
    kb.set_light(Light(4, rainbow=True))
    kb.set_options(wasd_swap=True)
    kb.set_rate(1000)
    assert kb.backup() != saved
    kb.restore(saved)
    now = kb.backup()
    assert now == saved
    assert kb.io.committed
    with pytest.raises(ValueError):
        kb.restore({**saved, "device": 1})
