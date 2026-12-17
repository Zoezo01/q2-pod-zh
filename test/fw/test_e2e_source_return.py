"""Local music, a source app, and the headset keys when the app acknowledges Stop late."""
import ctypes as C

from test_source import PAUSED, PAUSED_TRACK, PLAYING, PLAYPAUSE, SINK, STOPPED, TRACK, Trip


def test_a_late_pause_after_switching_outputs_leaves_the_headset_keys_with_local_music(fw, mcl):
    # The sink releases the jack in time, but the app reports its pause after the 1.5 s wait.
    t = Trip(fw, pause_after=3000, sink_after=1000)
    src = t.src
    headset = fw.fn('headset_command', None, C.c_int)
    t.local()
    assert t.says() == (1, PLAYING, b'none')
    t.source()
    assert t.says() == (4, PLAYING, b'source') and src.status == STOPPED

    t.local()
    assert src.to(b'fm') == [b's'] and not src.alive[SINK] and src.status == PLAYING
    src.way = 1  # switch to Bluetooth while the app still says playing
    src.poll()
    assert src.world.files[b'/tmp/q2-fm.state'] == TRACK
    assert src.world.files[b'/tmp/q2-fm.out'] == b'plug:bluealsa 40\n'
    assert t.says() == (1, PLAYING, b'none')
    headset(PLAYPAUSE)
    assert src.status == PAUSED and t.says() == (1, PAUSED, b'none')

    # Both now say paused. The headset must still resume the local track.
    src.sleep(1000)
    src.poll()
    assert src.world.files[b'/tmp/q2-fm.state'] == PAUSED_TRACK
    assert t.says() == (1, PAUSED, b'none')
    headset(PLAYPAUSE)
    assert src.status == PLAYING and t.says() == (1, PLAYING, b'none')
    assert src.to(b'fm') == [b's']

    src.way = 0  # back to the jack
    src.poll()
    assert src.world.files[b'/tmp/q2-fm.out'] == b'plughw:0,0 h40\n'
    assert t.says() == (1, PLAYING, b'none') and t.count('player_stop') == [1]
    assert not any(path == SINK for path, _, _ in src.sent)
    t.source()  # a fresh start takes the keys back
    assert t.says() == (4, PLAYING, b'source') and src.status == STOPPED
    headset(PLAYPAUSE)
    assert src.to(b'fm') == [b's', b'p'] and t.count('player_stop') == [2]
