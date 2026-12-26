"""Restart without a clean power-off after a low battery warning or Standby.

End to end, a shuffle whose queue was edited, left paused until Standby, and a restart after it with no power-off
save: the battery ran out asleep, or the Q2 woke, stood ten seconds with its player stopped and was restarted by
force (docs/internals.md, Standby limit; Audio writes and the queue checkpoint). What comes back is the queue, the
song and, at Location, its second; the pause and the edits are saved before Standby, so its own save is not what this
checks. On test_e2e_library's model, with Memory Playback on."""
import ctypes as C

import pytest

from test_e2e_library import (EPISODE, LOCATION, PAUSED, QA, RESUME_FILE, SONG, TRACK, music_card, place,  # noqa: F401
                              q2, restart, title_of, up_next)


@pytest.mark.parametrize('memory_play', [TRACK, LOCATION])
def test_low_battery_keeps_a_podcasts_place_even_if_warned_again_before_play(q2, restart, memory_play):
    def warn(player):
        ctx = C.create_string_buffer(b'\0' * 8 + b'msg_autoshutdown')
        warning = player.fw.fn('ringnav_low_battery', C.c_int, C.c_char_p, C.c_void_p)
        warning(b'dialog/msginfo_dialog', ctx)
        assert player.toasts[-1] == 'msg_autoshutdown'

    files, tags = music_card()
    tags[EPISODE]['seconds'] = 45 * 60
    q = q2(files, tags)
    q.fw.var('g_memory_play', C.c_ubyte).value = memory_play
    q.update()
    folder, name = EPISODE.rsplit('/', 1)
    q.folder(folder)
    q.pick_file(name)
    q.play_for(45)  # past the opening margin, before the first minute save
    assert q.elapsed() == 45 and place(q, EPISODE) is None
    warn(q)
    assert place(q, EPISODE) == 45

    q = restart(q, memory_play)  # no intervening power-off save
    q.boot_resume()
    q.play_for(3)
    assert q.opened == [EPISODE] and q.status == PAUSED and not q.seeks
    assert q.elapsed() == (0 if memory_play == TRACK else 45)
    warn(q)  # Track still has a seek pending. Its paused zero must not erase the place.
    assert place(q, EPISODE) == 45
    q.call('player_play_pause')
    q.play_for(3)
    assert q.seeks == ([45] if memory_play == TRACK else []) and 45 < q.elapsed() <= 48


@pytest.mark.parametrize('recovers, expected', [(True, 60), (False, 40)], ids=['writable', 'still-refused'])
def test_standby_retries_only_the_latest_unsaved_podcast_position(q2, restart, recovers, expected):
    files, tags = music_card()
    tags[EPISODE]['seconds'] = 45 * 60
    q = q2(files, tags)
    q.fw.var('g_memory_play', C.c_ubyte).value = TRACK
    q.update()
    folder, name = EPISODE.rsplit('/', 1)
    q.folder(folder)
    q.pick_file(name)
    q.play_for(40)
    q.call('player_play_pause')
    q.play_for(4)
    assert place(q, EPISODE) == 40

    refused = []

    def rename(src, dst, *_):
        if C.string_at(dst).decode() == RESUME_FILE:
            refused.append(q.elapsed())
            return -1
        return q.disk.rename(src, dst)

    q.fw.mock('fw_rename', rename)
    for at in (50, 60):
        q.call('player_play_pause')
        q.play_for(10)
        q.call('player_play_pause')
        q.play_for(4)
        assert at in refused and place(q, EPISODE) == 40

    # Stock stops playback before suspend. If the final retry also fails, the earlier save must still work.
    attempts = len(refused)
    if recovers:
        q.fw.mock('fw_rename', q.disk.rename)
    suspended = []
    q.fw.mock('stock_standby_trampoline', lambda *_: suspended.append(place(q, EPISODE)) or 0)
    standby(q)
    assert suspended == [expected]
    if not recovers:
        assert len(refused) > attempts

    q = restart(q, TRACK)
    q.boot_resume()
    q.play_for(3)
    assert q.opened == [EPISODE] and q.status == PAUSED and q.elapsed() == 0 and not q.seeks
    q.call('player_play_pause')
    q.play_for(3)
    assert q.seeks == [expected] and expected < q.elapsed() <= expected + 3


def standby(q):
    """Stock's Standby: device_standby stops the player, which zeroes its time, then toolsIntoStandby, hooked
    (ringnav_standby), suspends."""
    q.stop()
    q.fw.fn('ringnav_standby', C.c_int)()


@pytest.mark.parametrize('end', ['asleep', 'woken'])  # the battery ran out asleep; or it woke, and was restarted by force
@pytest.mark.parametrize('memory_play', [TRACK, LOCATION])
def test_a_shuffle_edited_and_left_to_standby_comes_back_with_its_queue_and_its_place(q2, restart, memory_play, end):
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
