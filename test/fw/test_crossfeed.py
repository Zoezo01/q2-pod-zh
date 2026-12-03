"""Crossfeed (docs/internals.md#crossfeed): which output it follows, headset.c's headset_headphones: Bluetooth,
or a headphone jack that is plugged in and not Line Out; never the USB DAC."""
import ctypes as C

import pytest

from conftest import Config
from test_crossfade import Shared
from test_headset import Player

HEADPHONE, BLUETOOTH, USB = 0, 1, 2  # mclGetOutputWay


@pytest.mark.parametrize('way, output, bal, po, lineout, want', [
    (BLUETOOTH, 0, 0, 0, 0, 1),                     # Bluetooth: whatever the jacks say
    (USB, 1, 1, 1, 0, 0),                           # the USB DAC: never
    (HEADPHONE, 1, 1, 0, 0, 1), (HEADPHONE, 1, 0, 0, 0, 0),  # 4.4 mm, plugged in or out
    (HEADPHONE, 0, 0, 1, 0, 1), (HEADPHONE, 0, 1, 0, 0, 0),  # 3.5 mm, plugged in or out
    (HEADPHONE, 0, 0, 0, 0, 0),                     # no jack in
    (HEADPHONE, 0, 0, 1, 1, 0), (HEADPHONE, 1, 1, 0, 1, 0),  # Line Out: never
])
def test_crossfeed_follows_headphones_and_bluetooth_only(fw, way, output, bal, po, lineout, want):
    fw.mock('mclGetOutputWay', lambda *_: way)
    fw.var('g_headset_output', C.c_ubyte).value = output
    fw.var('g_bal_status', C.c_ubyte).value = bal
    fw.var('g_po_status', C.c_ubyte).value = po
    fw.var('g_output_way', C.c_ubyte).value = lineout
    assert fw.fn('headset_headphones', C.c_int)() == want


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
