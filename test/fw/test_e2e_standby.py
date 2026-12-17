"""End to end, a shuffle whose queue was edited, left paused until Standby, and a restart after it with no power-off
save: the battery ran out asleep, or the Q2 woke, stood ten seconds with its player stopped and was restarted by
force (docs/internals.md, Standby limit; Audio writes and the queue checkpoint). What comes back is the queue, the
song and, at Location, its second; the pause and the edits are saved before Standby, so its own save is not what this
checks. On test_e2e_library's model, with Memory Playback on."""
import ctypes as C

import pytest

from test_e2e_library import (LOCATION, PAUSED, QA, SONG, TRACK, music_card, q2, restart, title_of,  # noqa: F401
                              up_next)


def standby(q):
    """Stock's Standby: device_standby stops the player, which zeroes its time, then toolsIntoStandby, hooked
    (ringnav_standby), suspends."""
    q.stop()
    q.fw.fn('ringnav_standby', C.c_int)()


@pytest.mark.parametrize('end', ['asleep', 'woken'])  # the battery ran out asleep; or it woke, and was restarted by force
@pytest.mark.parametrize('memory_play', [TRACK, LOCATION])
def test_a_shuffle_edited_and_left_to_standby_comes_back_with_its_queue_and_its_place(
        q2, restart, memory_play, end):
    q = q2(*music_card())
    q.fw.var('g_memory_play', C.c_ubyte).value = memory_play
    q.update()
    q.fw.fn('shuffle_menu', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    q.tap('Shuffle Songs')
    rows = [title for title, _ in up_next(q)]
    q.play_for(SONG + 5)  # the second song of the pass, 5 s in
    q.songs()  # Library → Songs, while the shuffle plays
    q.hold(rows[4], QA['NEXT'])  # a song the pass has further on, next
    q.hold(rows[2], QA['ADD'])  # and another, once more
    q.play_for(SONG)
    assert title_of(q, q.opened[-1]) == rows[4] and len(q.deques[q.queue]) == 7 + 2 and q.toasts == []
    q.next_key()
    q.play_for(7)
    q.hold(rows[5], QA['NEXT'])  # one more Play Next, still to come when the Q2 goes to sleep
    q.call('player_play_pause')  # paused, 7 s into the song
    q.play_for(60)  # and left
    playing, at, want = title_of(q, q.opened[-1]), q.elapsed(), up_next(q)
    assert at == 7 and want[0][0] == rows[5]
    standby(q)
    if end == 'woken':
        q.play_for(10)  # ten seconds on, past the 5 s between saves, stopped as Standby left the player

    q = restart(q, memory_play)  # no power-off came before it
    q.boot_resume()
    assert [title_of(q, p) for p in q.opened] == [playing] and q.status == PAUSED
    q.call('player_play_pause')
    assert up_next(q) == want and q.elapsed() == (at if memory_play == LOCATION else 0) and q.seeks == []
    q.play_for(len(want) * SONG)
    assert [title_of(q, p) for p in q.opened[1:]] == [title for title, _ in want]  # on in the order it had
