"""Local music, a source app, local music again, and the output changed at each turn (docs/internals.md, Now Playing
sources): what the app's sink is to open, in /tmp/q2-fm.out, and when a running sink is told, on test_source's Trip."""
import ctypes as C

from test_source import PAUSED, PAUSED_TRACK, PLAYING, SINK, Trip

JACK, BLUETOOTH, USB = (0, b'plughw:0,0 h40\n'), (1, b'plug:bluealsa 40\n'), (2, b'usb h40\n')


def test_an_output_changed_at_each_turn_is_the_one_the_source_s_sink_opens(fw, mcl, mixer):
    mixer.value = 0  # a USB DAC with its own volume
    t = Trip(fw, pause_after=100, sink_after=600)
    volume = b'v' + bytes([fw.fn('headset_gain', C.c_int)()])

    def change(output):
        """The output's way changes; the next poll. What the sink is to open, each word its sink was sent."""
        t.src.way = output[0]
        t.src.poll()
        assert t.src.world.files[b'/tmp/q2-fm.out'] == output[1]
        return [data for path, data, _ in t.src.sent if path == SINK]

    t.local()
    assert change(JACK) == [] and t.says() == (1, PLAYING, b'none')  # local music on the jack: no sink to tell
    t.source()
    assert t.says() == (4, PLAYING, b'source') and t.count('player_stop', 'mclSetPcmMode') == [1, 1]
    assert change(BLUETOOTH) == [volume] and t.says() == (4, PLAYING, b'source')  # as it plays: its sink is told
    assert change(BLUETOOTH) == [volume]  # once

    t.local()
    assert t.says() == (1, PLAYING, b'none') and t.src.to(b'fm') == [b's']
    assert change(USB) == [volume]  # as local music plays: the file alone, for the next time
    assert t.says() == (1, PLAYING, b'none') and t.src.to(b'fm') == [b's'] and t.count('player_stop') == [1]

    t.source()  # the app again: the DAC is what its sink opens
    assert t.says() == (4, PLAYING, b'source') and t.count('player_stop', 'mclSetPcmMode') == [2, 2]
    assert change(USB) == [volume]
    t.source(PAUSED_TRACK)  # paused in the app
    assert change(JACK) == [volume] * 2 and t.says() == (4, PAUSED, b'source')  # its sink, paused, is told too

    t.local()
    assert t.says() == (1, PLAYING, b'none') and t.src.to(b'fm') == [b's']  # paused already: not told to stop again
    assert change(BLUETOOTH) == [volume] * 2 and t.says() == (1, PLAYING, b'none')
    t.source()
    assert change(BLUETOOTH) == [volume] * 2 and t.says() == (4, PLAYING, b'source')
    assert t.count('player_stop', 'mclSetPcmMode') == [3, 3]
