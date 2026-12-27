"""patch/output_volume.c: Bluetooth's absolute volume, the output a sound helper plays on, and the DAC readied for a
track."""

import ctypes as C

import pytest

from conftest import O, Config, Files, block

from test_nav_loop import Clock, hand_over, stock_bytes  # noqa: F401 (fixture)


def bt_link(fw, link=b'1', codec=1, way=1):
    Config(fw, BTVOLLINK=link)
    fw.var('g_bluetoothflag', C.c_ubyte).value = 1
    fw.var('bt_linkstatus', C.c_ubyte).value = 1
    fw.var('fw_ctx_bt_showcoding', C.c_int).value = codec
    fw.mock('mclGetOutputWay', lambda *_: way)


@pytest.mark.parametrize('limit, level', [(100, 127), (60, 76), (150, 127), (0, 0)])
def test_the_hand_over_opens_the_headsets_volume_to_the_limit(fw, st, limit, level):
    Files(fw, {})
    bt_link(fw)
    fw.var('g_maxvolume', C.c_ubyte).value = limit
    fw.mock('btctl_transport_get_volume', lambda *_: 40)
    hand_over(fw)
    assert [c[1][0] for c in fw.calls('btctl_transport_set_volume')] == [level]


@pytest.mark.parametrize('link, current', [(b'0', 40), (b'1', 128), (b'1', -1)])
def test_the_hand_over_leaves_a_headset_without_absolute_volume(fw, st, link, current):
    Files(fw, {})
    bt_link(fw, link)
    fw.mock('btctl_transport_get_volume', lambda *_: current)
    hand_over(fw)
    assert not fw.calls('btctl_transport_set_volume')


# Bluetooth's absolute volume (docs/internals.md#headset-controls-and-volume).
class Btvol(C.Structure):
    _fields_ = [('checked', C.c_uint), *((k, C.c_int) for k in 'ready last failed'.split())]


class Headset:
    """AVRCP absolute volume through libbtctl: the headset's level 0-127 (past 127: none yet); a write it
    refuses returns nonzero. Stock's software gain, per channel, is what stock_btvol_trampoline gets."""
    def __init__(self, fw, level=0, refuse=False):
        self.level, self.refuse, self.gains = level, refuse, []
        fw.mock('btctl_transport_get_volume', lambda *_: self.level)
        fw.mock('btctl_transport_set_volume', self.set)
        fw.mock('stock_btvol_trampoline', lambda left, right, *_: self.gains.append((left, right)) and 0)
        self.btvol = fw.fn('ringnav_btvol', C.c_int, C.c_int, C.c_int)

    def set(self, level, *_):
        if self.refuse:
            return 1
        self.level = level
        return 0


def reads_as(level):
    """The Q2 volume (0-100) a headset level (0-127) shows as: the nearest (127 is odd, so no level is
    half way between two)."""
    return round(level * 100 / 127)


@pytest.mark.parametrize('left, right, gains', [(40, 20, (100, 50)), (20, 40, (50, 100)), (70, 70, (100, 100)), (55, 0, (100, 0))])
def test_the_headset_takes_the_volume_and_the_q2_keeps_only_the_balance(fw, left, right, gains):
    bt_link(fw)
    headset = Headset(fw)
    headset.btvol(left, right)
    assert reads_as(headset.level) == max(left, right) and headset.gains == [gains]


def test_every_volume_reads_back_as_itself(fw):
    bt_link(fw)
    headset = Headset(fw)
    for v in range(101):
        headset.btvol(v, v)
        assert reads_as(headset.level) == v
    assert len(fw.calls('btctl_transport_set_volume')) == 100  # one write per new level: 0 it showed already


def test_a_level_the_headset_already_shows_is_kept(fw):
    bt_link(fw)
    for level in range(128):
        headset = Headset(fw, level)
        headset.btvol(reads_as(level), 0)
        assert headset.level == level  # its own steps hold
    assert not fw.calls('btctl_transport_set_volume')


@pytest.mark.parametrize('kind', ['unlinked', 'no codec', 'jack', 'receiver', 'off', 'down'])
def test_without_a_ready_link_the_volume_stays_in_software(fw, kind):
    bt_link(fw, link=b'0' if kind == 'unlinked' else b'1', codec=0 if kind == 'no codec' else 1, way=0 if kind == 'jack' else 1)
    fw.var('bt__recv_pageflag', C.c_ubyte).value = kind == 'receiver'
    fw.var('g_bluetoothflag', C.c_ubyte).value = kind != 'off'
    fw.var('bt_linkstatus', C.c_ubyte).value = kind != 'down'
    headset = Headset(fw, 30)
    headset.btvol(40, 20)
    assert headset.gains == [(40, 20)] and headset.level == 30


@pytest.mark.parametrize('level, refuse', [(128, False), (200, False), (30, True)])
def test_a_headset_that_cant_or_wont_keeps_software_volume(fw, level, refuse):
    bt_link(fw)
    headset = Headset(fw, level, refuse)
    headset.btvol(40, 20)
    assert headset.gains == [(40, 20)]
    assert fw.var('output_volume__btvol', Btvol).failed == 1 and fw.fn('headset_gain', C.c_int)() == fw.var('g_volume', C.c_ubyte).value


def test_zero_still_mutes_in_software(fw):
    bt_link(fw)
    headset = Headset(fw, 90)
    headset.btvol(0, 0)
    assert headset.level == 0 and headset.gains == [(0, 0)]


@pytest.mark.parametrize('volume, gain', [(35, 100), (0, 0)])
def test_headset_gain_is_full_once_the_headset_holds_the_volume(fw, volume, gain):
    bt_link(fw)
    fw.var('g_volume', C.c_ubyte).value = volume
    assert fw.fn('headset_gain', C.c_int)() == volume  # not yet
    Headset(fw).btvol(volume, volume)
    assert fw.fn('headset_gain', C.c_int)() == gain
    fw.fn('headset_volume_reset', None)()
    assert fw.fn('headset_gain', C.c_int)() == volume


@pytest.mark.parametrize('way, usbvol, level, volume, device, vol', [
    (0, 0, 0, 40, None, b'40'),               # the headphone DAC, which keeps the volume set
    (1, 0, 0, 40, b'plug:bluealsa', b'40'),   # hciplayer's soft volume
    (2, 1, -2, 40, b'usb', b'40'),            # a variable USB volume on a DAC with no control: soft
    (2, 1, 0, 40, b'usb', b'h40'),            # the DAC's own control applies it: the helper leaves it alone
    (2, 0, -2, 40, b'usb', b'h40'),           # a fixed USB volume
    (2, 0, 0, 100, b'usb', b'h100'),          # the longest, in its 5 bytes
])
def test_the_output_a_sound_helper_plays_on(fw, mixer, way, usbvol, level, volume, device, vol):
    fw.mock('mclGetOutputWay', lambda *_: way)
    fw.var('g_volume', C.c_ubyte).value = volume
    fw.var('g_usbvol_mode', C.c_ubyte).value = usbvol
    mixer.value = level
    out = block(fw, size=5)
    assert fw.fn('output_device', C.c_char_p, C.c_void_p)(out) == device and C.string_at(out) == vol


@pytest.mark.parametrize('output, dacoff, channel, power', [
    (0, 0, [(0, 2)], []), (1, -1, [(1, 2)], []),  # a jack: headset mode, as player_start
    (2, -1, [], [1]), (2, 0, [], []), (2, 5, [], []),  # Bluetooth's way left alone; the DAC powered when off (-1)
])
def test_the_dac_is_readied_as_stock_readies_it_for_a_track(fw, output, dacoff, channel, power):
    fw.var('g_headset_output', C.c_ubyte).value = output
    fw.var('fw_ctx_g_dacoff_time', C.c_int).value = dacoff
    fw.var('g_volume', C.c_ubyte).value = 33
    fw.fn('dac_take', None)()
    assert [args[:2] for _, args in fw.calls('config_outputchannel')] == channel
    assert [args[0] for _, args in fw.calls('mclSetDacPwr')] == power
    assert fw.calls('mclSetPcmMode') and [args[0] for _, args in fw.calls('mclSetMute')] == [0]
    assert [args[:2] for _, args in fw.calls('device_set_volume')] == [(33, 1)]


class VolPoll:
    """bt_volume_poll against a ready headset at level, the clock moved by the test."""
    def __init__(self, fw, level=64, ready=True, limit=100, volume=50):
        bt_link(fw)
        self.fw, self.clock, self.headset = fw, Clock(fw), Headset(fw, level)
        fw.var('g_maxvolume', C.c_ubyte).value = limit
        fw.var('g_volume', C.c_ubyte).value = volume
        if ready:
            self.headset.btvol(volume, volume)
        self.poll = fw.fn('bt_volume_poll', None)

    def reads(self):
        return len(self.fw.calls('btctl_transport_get_volume'))


@pytest.mark.parametrize('lit, failed, limit, gap', [(1, 0, 100, 400), (1, 1, 100, O['BT_VOLUME_SLOW_MS']),
                                                     (0, 0, 80, O['BT_VOLUME_LIMIT_MS']), (0, 0, 100, O['BT_VOLUME_SLOW_MS'])])
def test_the_headsets_level_is_read_at_its_pace(fw, lit, failed, limit, gap):
    vol = VolPoll(fw, limit=limit)
    fw.var('g_backlight_status', C.c_ubyte).value = lit
    fw.var('output_volume__btvol', Btvol).failed = failed
    vol.poll()
    reads = vol.reads()
    vol.clock.now += gap - 1
    vol.poll()
    assert vol.reads() == reads
    vol.clock.now += 1
    vol.poll()
    assert vol.reads() == reads + 1


def test_a_headset_that_takes_a_level_after_refusing_one_is_read_at_the_usual_pace(fw, stock_bytes):
    stock_bytes(0xa527f5, 1)  # stock responseSetVolume's level
    vol = VolPoll(fw, level=128, ready=False)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    fw.mock('device_set_volume', lambda v, *_: vol.headset.btvol(v, v) and 0)  # as stock's reaches it
    vol.headset.btvol(50, 50)  # refused: no absolute volume yet
    vol.headset.level = 64
    vol.clock.now += O['BT_VOLUME_SLOW_MS']
    vol.poll()
    vol.headset.level = 100
    vol.clock.now += 400
    vol.poll()
    assert fw.var('g_volume', C.c_ubyte).value == round(100 * 100 / 127)


@pytest.mark.parametrize('limit, want', [(100, reads_as(100)), (60, 60)])
def test_the_headsets_own_keys_move_the_q2s_volume_to_the_limit(fw, stock_bytes, limit, want):
    level = stock_bytes(0xa527f5, 1)  # stock responseSetVolume's level
    vol = VolPoll(fw, limit=limit, volume=40)
    vol.headset.level = 100
    vol.poll()
    assert fw.var('g_volume', C.c_ubyte).value == want and C.c_byte.from_address(level).value == want
    assert [c[1][:2] for c in fw.calls('device_set_volume')][-1] == (want, 1)
    assert [(c[1][0], C.string_at(c[1][1]), C.string_at(c[1][2])) for c in fw.calls('write_int_config')] == [(want, b'PLAYSET', b'VOLUME')]


def test_a_headset_turned_down_to_silence_by_its_own_keys_stays_silent(fw, stock_bytes):
    """Level 0 is a level: taken for a lost reading, the Q2 would put its old volume back in the ears."""
    stock_bytes(0xa527f5, 1)
    vol = VolPoll(fw, volume=40)
    vol.headset.level = 0
    for _ in range(3):
        vol.poll()
        vol.clock.now += O['BT_VOLUME_SLOW_MS']
    assert fw.var('g_volume', C.c_ubyte).value == 0 and vol.headset.level == 0
    assert [(c[1][0], C.string_at(c[1][2])) for c in fw.calls('write_int_config')] == [(0, b'VOLUME')]


def test_the_volume_dialogs_slider_follows_the_headset(fw, stock_bytes):
    stock_bytes(0xa527f5, 1)
    vol = VolPoll(fw, volume=40)
    name = C.create_string_buffer(b'volume_dialog')
    fw.mock('window_manager_get_top_window', lambda *_: 0x5100)
    fw.mock('widget_get_prop_str', lambda w, key, default, *_: C.addressof(name) if w == 0x5100 else default)
    fw.mock('widget_lookup', lambda w, key, *_: 0x5200 if C.string_at(key) == b'slider_vol' else 0)
    vol.headset.level = 127
    vol.poll()
    assert [(c[1][0], C.string_at(c[1][1]), c[1][2]) for c in fw.calls('widget_set_prop_int')] == [(0x5200, b'value', 100)]


def test_an_unmoved_headset_changes_nothing(fw):
    vol = VolPoll(fw)
    calls = len(fw.calls())
    vol.poll()
    assert [c[0] for c in fw.calls()[calls:] if c[0] in ('device_set_volume', 'write_int_config')] == []


@pytest.mark.parametrize('level', [128, -1])
def test_a_level_lost_falls_back_to_the_q2s_volume(fw, level):
    vol = VolPoll(fw, volume=33)
    vol.headset.level = level
    vol.poll()
    assert fw.var('output_volume__btvol', Btvol).ready == 0 and fw.calls('device_set_volume')[-1][1][:2] == (33, 0)


def test_a_reconnect_keeps_the_q2s_volume(fw):
    vol = VolPoll(fw, ready=False, volume=27)
    vol.poll()
    assert fw.calls('device_set_volume')[-1][1][:2] == (27, 0) and not fw.calls('btctl_transport_set_volume')


def test_a_dropped_link_clears_the_state(fw):
    vol = VolPoll(fw)
    fw.var('output_volume__btvol', Btvol).failed = 1
    fw.var('bt_linkstatus', C.c_ubyte).value = 0
    vol.clock.now += O['BT_VOLUME_SLOW_MS']
    vol.poll()
    state = fw.var('output_volume__btvol', Btvol)
    assert (state.ready, state.failed) == (0, 0)
