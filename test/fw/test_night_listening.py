"""Night Listening (docs/internals.md#night-listening): its level file, on every output. Its filter is test/peq.py's
night_check and, in the real hciplayer, test/hci_ao.py's."""
import ctypes as C

import pytest

from conftest import Config
from test_crossfade import Shared
from test_headset import BLUETOOTH, USB, Player

FILE = '/tmp/q2nightlisten'


def made(fw):
    """hciplayer's ints, in a /tmp that holds only what demo makes."""
    shared = Shared(fw)
    fw.mock('fw_access', lambda path, *_: 0 if C.string_at(path).decode() in shared.files else -1)
    return shared


def poll(fw, player):
    player.now += 500
    fw.fn('headset_eq_poll', None)()


@pytest.mark.parametrize('way', [BLUETOOTH, USB, 1])
def test_the_level_is_the_same_on_every_output_with_the_eq_off(fw, way):
    player, shared = Player(fw), made(fw)
    Config(fw, EQOUTPUT=b'0', NIGHTLISTEN=b'2')
    fw.mock('mclGetOutputWay', lambda *_: way)
    chained = fw.var('peq_chained', C.c_int)
    chained.value = 0
    poll(fw, player)
    assert shared.files[FILE].value == 2 and chained.value == 1  # it alone puts the filter in the chain
    assert '/tmp/q2crossfeed' not in shared.files


def test_crossfeed_and_night_listening_each_write_their_own_file_once_made(fw):
    """One helper writes both: each keeps its own int and its own last level, whichever changes."""
    player, shared, way = Player(fw), made(fw), [BLUETOOTH]
    Config(fw, EQOUTPUT=b'0', CROSSFEED=b'3', NIGHTLISTEN=b'1')
    fw.mock('mclGetOutputWay', lambda *_: way[0])
    levels, mapped = [], None
    for way[0] in (BLUETOOTH, USB, BLUETOOTH):
        poll(fw, player)
        mapped = mapped or (shared.files['/tmp/q2crossfeed'], shared.files[FILE])
        levels.append(tuple(m.value for m in mapped))
    assert levels == [(3, 1), (0, 1), (3, 1)]
    assert len(shared.made) == 2 and shared.apart(FILE) and shared.apart('/tmp/q2crossfeed')
