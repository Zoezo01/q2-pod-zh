"""Crossfeed (docs/internals.md#crossfeed): its level file and its filter, on the output headset.c's
headset_headphones names (test_headset.py): Bluetooth, or a headphone jack that is plugged in and not Line Out; never
the USB DAC."""
import ctypes as C

import pytest

from conftest import Config
from test_crossfade import Shared
from test_headset import BLUETOOTH, HEADPHONE, USB, Player


@pytest.mark.parametrize('left, level', [(0, None), (1, 0)])
def test_a_level_an_earlier_demo_left_is_written_over(fw, left, level):
    """demo restarts with hciplayer, /tmp stays: Crossfeed off, its file there is made again as 0, and none is made."""
    Config(fw)
    shared = Shared(fw)
    fw.mock('fw_access', lambda path, *_: 0 if left and C.string_at(path) == b'/tmp/q2crossfeed' else -1)
    fw.fn('crossfeed_sync', None)()
    made = shared.files.get('/tmp/q2crossfeed')
    assert (None if made is None else made.value) == level


def test_crossfeed_follows_the_output_with_eq_per_output_off_too(fw):
    """headset_eq_poll, the half-second output poll: the level is in the file while Bluetooth plays, 0 on USB."""
    player, shared, way = Player(fw), Shared(fw), [BLUETOOTH]
    Config(fw, EQOUTPUT=b'0', CROSSFEED=b'2')
    fw.mock('mclGetOutputWay', lambda *_: way[0])
    chained, levels = fw.var('peq_chained', C.c_int), []
    chained.value = 0
    for way[0] in (BLUETOOTH, USB, BLUETOOTH):
        player.now += 500
        fw.fn('headset_eq_poll', None)()
        levels.append(shared.files['/tmp/q2crossfeed'].value)
        assert chained.value == 1  # the EQ is off: Crossfeed alone puts the filter in the chain
    assert levels == [2, 0, 2]


@pytest.mark.parametrize('level, mode, heard', [(2, 1, 4), (2, 2, 2), (0, 2, 4), (0, 0, 0)])
def test_width_follows_all_outputs_and_only_the_active_headphone_effect_follows_bluetooth(fw, level, mode, heard):
    player, shared, way = Player(fw), Shared(fw), [BLUETOOTH]
    Config(fw, EQOUTPUT=b'0', CROSSFEED=str(level).encode(), SURROUND=str(mode).encode(), STEREOWIDTH=b'7')
    fw.mock('mclGetOutputWay', lambda *_: way[0])
    for way[0] in (BLUETOOTH, USB, BLUETOOTH):
        player.now += 500
        fw.fn('headset_eq_poll', None)()
        assert shared['/tmp/q2crossfeed'] == (8 << 3) | (heard if way[0] == BLUETOOTH else 0)
        assert fw.var('peq_chained', C.c_int).value == 1


def test_smart_width_and_dynamics_stay_on_when_surround_leaves_the_jack(fw):
    player, shared, way = Player(fw), Shared(fw), [HEADPHONE]
    Config(fw, STEREOWIDTH=b'16', WIDTHMODE=b'1', DYNAMICS=b'2', SURROUND=b'1')
    fw.var('g_po_status', C.c_ubyte).value = 1
    fw.mock('mclGetOutputWay', lambda *_: way[0])
    for way[0], line, room in [(HEADPHONE, 0, 4), (HEADPHONE, 1, 0), (USB, 0, 0), (BLUETOOTH, 0, 4)]:
        fw.var('g_output_way', C.c_ubyte).value = line
        player.now += 500
        fw.fn('headset_eq_poll', None)()
        assert shared['/tmp/q2crossfeed'] == (2 << 9) | 256 | (17 << 3) | room


@pytest.mark.parametrize('width, dynamics, word', [(5, 0, 0), (5, 1, 512), (4, 0, 5 << 3), (5, 3, 0)])
def test_smart_at_or_below_100_percent_needs_no_mode_bit(fw, width, dynamics, word):
    shared = Shared(fw)
    Config(fw, STEREOWIDTH=str(width).encode(), WIDTHMODE=b'1', DYNAMICS=str(dynamics).encode())
    fw.fn('crossfeed_sync', None)()
    assert shared['/tmp/q2crossfeed'] == word
    assert bool(fw.var('peq_chained', C.c_int).value) == bool(word)


@pytest.mark.parametrize('setting, way', [(b'0', BLUETOOTH), (b'2', USB)], ids=['off', 'a level on the usb dac'])
def test_no_level_puts_no_filter_in(fw, setting, way):
    """Crossfeed's own call for the filter is made only while a level is on: Off, or a level on an output it doesn't
    follow, puts nothing in with the EQ off, though something plays."""
    player = Player(fw)
    Shared(fw)
    Config(fw, EQOUTPUT=b'0', CROSSFEED=setting)
    fw.mock('mclGetOutputWay', lambda *_: way)
    fw.var('g_equalizer_flag', C.c_ubyte).value = 0
    chained = fw.var('peq_chained', C.c_int)
    chained.value = 0
    player.now += 500
    fw.fn('headset_eq_poll', None)()
    assert chained.value == 0 and not fw.calls('stock_eq_trampoline')


def test_the_level_file_is_made_once_and_each_level_lands_where_hciplayer_mapped_it(fw):
    """hciplayer maps /tmp/q2crossfeed once it appears and reads it each block: the file is made whole under .tmp and
    renamed into place once, and every later level is written into the int it mapped."""
    player, shared, way = Player(fw), Shared(fw), [BLUETOOTH]
    Config(fw, EQOUTPUT=b'0', CROSSFEED=b'2')
    fw.mock('mclGetOutputWay', lambda *_: way[0])
    levels, mapped = [], None
    for way[0] in (BLUETOOTH, USB, BLUETOOTH):
        player.now += 500
        fw.fn('headset_eq_poll', None)()
        if mapped is None:
            mapped = shared.files['/tmp/q2crossfeed']  # as the file first appears
        levels.append(mapped.value)
    assert levels == [2, 0, 2] and [path for path, _ in shared.made.values()].count('/tmp/q2crossfeed.tmp') == 1 and shared.apart('/tmp/q2crossfeed')


def test_a_level_an_earlier_demo_left_is_found_by_the_file_being_there(fw):
    """The file an earlier demo left is shared_int's, made 0644: asked as the kernel answers each mode (root may read
    and write it, not run it), it is found, and with Crossfeed off made again as 0."""
    Config(fw)
    shared = Shared(fw)
    fw.mock('fw_access', lambda path, mode, *_: 0 if C.string_at(path) == b'/tmp/q2crossfeed' and not mode & 1 else -1)
    fw.fn('crossfeed_sync', None)()
    assert '/tmp/q2crossfeed' in shared.files and shared['/tmp/q2crossfeed'] == 0
