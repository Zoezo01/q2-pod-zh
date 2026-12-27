"""End to end, from a card's files to an album that plays again after a restart: Update Library, Albums, a pick, a
power-off or an end with none, the boot's resume and the rest of the album (docs/internals.md, Queue menu; Audio
writes and the queue checkpoint). On test_e2e_library's model, with Memory Playback on."""
import ctypes as C

import pytest

from test_e2e_library import (ALBUM, LOCATION, PAUSED, PLAYING, QA, SONG, SONGS, STOPPED, TRACK, music_card, q2,  # noqa: F401
                              restart, text_of, title_of)
from test_playback import CHECKPOINT, QUEUE_FILE


def album(q2, memory_play, pick):
    """A card scanned, Alpha's First opened from Albums and its song picked."""
    q = q2(*music_card())
    q.fw.var('g_memory_play', C.c_ubyte).value = memory_play
    q.update()
    q.albums()
    assert q.open_album('First', 'Alpha') == ['Dawn', 'Noon', 'Dusk']
    q.pick(pick)
    return q


def resumed(q, restart, memory_play):
    """The next boot's resume: the Q2 it leaves, and its queue's titles."""
    q = restart(q, memory_play)
    out = q.boot_resume()
    return q, [text_of(r, 'title') for r in q.deques[out]]


@pytest.mark.parametrize('memory_play', [TRACK, LOCATION])
def test_an_album_powered_off_mid_song_comes_back_there_and_plays_on_to_its_end(q2, restart, memory_play):
    q = album(q2, memory_play, 'Dawn')
    q.play_for(SONG + 12)  # Dawn whole, Noon 12 s
    q.call('save_memoryplay_info')  # the power-off page's save

    q, queue = resumed(q, restart, memory_play)
    assert q.mcl.type == ALBUM
    assert queue == ['Dawn', 'Noon', 'Dusk'] and [title_of(q, p) for p in q.opened] == ['Noon']
    assert q.status == PAUSED and q.now_playing() == ('2 of 3', 'First')  # paused on Home until Play
    q.call('player_play_pause')
    q.play_for(3)
    assert q.elapsed() == (12 if memory_play == LOCATION else 0) + 3 and q.seeks == []
    q.play_for(2 * SONG)
    assert [title_of(q, p) for p in q.opened] == ['Noon', 'Dusk'] and q.status == STOPPED  # the album's end, not round


@pytest.mark.parametrize('action, order', [
    ('NEXT', ['Dawn', 'Rise', 'Noon', 'Dusk']),
    ('ADD', ['Dawn', 'Noon', 'Dusk', 'Rise']),
])
def test_a_new_queue_ignores_the_previous_queues_checkpoint_then_accepts_its_own(q2, restart, action, order):
    q = album(q2, LOCATION, 'Dawn')
    q.play_for(12)
    q.call('save_memoryplay_info')
    files = q.disk.files
    previous, elapsed = files[QUEUE_FILE], files[CHECKPOINT]
    refused = []

    def rename(src, dst, *_):
        if C.string_at(dst) == CHECKPOINT.encode():
            refused.append(files[QUEUE_FILE])
            return -1
        return q.disk.rename(src, dst)

    q.fw.mock('fw_rename', rename)
    q.play_for(5)
    q.songs()
    q.hold('Rise', QA[action])
    q.call('save_memoryplay_info')
    assert files[QUEUE_FILE] != previous and files[QUEUE_FILE] in refused
    assert files[CHECKPOINT] == elapsed

    q, queue = resumed(q, restart, LOCATION)
    assert queue == order and q.status == PAUSED and q.elapsed() == 17
    q.call('player_play_pause')
    q.play_for(4)
    q.call('save_memoryplay_info')
    snapshot = files[QUEUE_FILE]
    q.play_for(4)
    q.call('save_memoryplay_info')
    assert files[QUEUE_FILE] == snapshot and files[CHECKPOINT] != elapsed

    q, queue = resumed(q, restart, LOCATION)
    assert queue == order and q.status == PAUSED and q.elapsed() == 25
    q.call('player_play_pause')
    q.play_for(len(order) * SONG)
    assert [title_of(q, p) for p in q.opened] == order and q.status == STOPPED


@pytest.mark.parametrize('end', ['power-off', 'none'])
@pytest.mark.parametrize('memory_play', [TRACK, LOCATION])
def test_an_album_grown_by_the_queue_menu_comes_back_whole_at_the_song_it_had_reached(q2, restart, memory_play, end):
    """The queue is saved by the next write after it changes and each song it reaches after that only as a place in it: an
    end with no power-off (the battery, a forced restart) comes back at that song too, no later in it than it was."""
    q = album(q2, memory_play, 'Noon')
    q.songs()  # Library → Songs, while Noon plays
    q.hold('Rise', QA['NEXT'])
    q.hold('Gem', QA['ADD'])
    q.play_for(2 * SONG + 9)  # Noon and Rise whole, Dusk 9 s
    assert [title_of(q, p) for p in q.opened] == ['Noon', 'Rise', 'Dusk'] and q.elapsed() == 9
    if end == 'power-off':
        q.call('save_memoryplay_info')

    q, queue = resumed(q, restart, memory_play)
    assert q.mcl.type == ALBUM
    assert queue == ['Dawn', 'Noon', 'Rise', 'Dusk', 'Gem'] and [title_of(q, p) for p in q.opened] == ['Dusk']
    assert q.status == PAUSED and q.now_playing() == ('4 of 5', 'First')
    q.call('player_play_pause')
    if memory_play == TRACK:
        assert q.elapsed() == 0
    elif end == 'power-off':
        assert q.elapsed() == 9
    else:
        assert 0 <= q.elapsed() <= 9  # at most what was played: the last second written, never a later one
    q.play_for(2 * SONG)
    assert [title_of(q, p) for p in q.opened] == ['Dusk', 'Gem'] and q.status == STOPPED


@pytest.mark.parametrize('recovers, expected, playing, at', [
    (False, ['Dawn', 'Noon', 'Dusk'], 'Noon', 12),
    (True, ['Dawn', 'Noon', 'Rise', 'Dusk'], 'Rise', 7),
], ids=['still-failing', 'recovered'])
def test_an_album_restarts_after_play_next_fails_to_save(q2, restart, recovers, expected, playing, at):
    q = album(q2, LOCATION, 'Dawn')
    q.play_for(SONG + 12)
    q.call('player_play_pause')
    q.play_for(6)  # the queue was saved on Dawn, its checkpoint now says Noon at 12 s

    # Refuse just the replacement queue. A checkpoint written against the old one could
    # put Rise's place on Dusk, which still occupies that row on flash.
    rename = q.disk.rename
    refused = []

    def refuse_queue(old, new, *_):
        if C.string_at(new) == QUEUE_FILE.encode():
            refused.append(title_of(q, q.opened[-1]))
            return -1
        return rename(old, new)

    q.fw.mock('fw_rename', refuse_queue)
    q.call('player_play_pause')
    q.songs()
    q.hold('Rise', QA['NEXT'])
    q.play_for(SONG - 12 + 7)
    q.call('player_play_pause')
    assert 'Noon' in refused and title_of(q, q.opened[-1]) == 'Rise' and q.elapsed() == 7
    if recovers:
        q.fw.mock('fw_rename', rename)
    q.play_for(35)  # let the normal 30 s retry run while paused
    if not recovers:
        assert 'Rise' in refused

    q, queue = resumed(q, restart, LOCATION)  # forced restart, no power-off save
    assert queue == expected and q.status == PAUSED and q.elapsed() == at
    q.call('player_play_pause')
    q.play_for(2 * SONG)
    assert [title_of(q, p) for p in q.opened] == [playing, 'Dusk'] and q.status == STOPPED


@pytest.mark.parametrize('edited', [True, False], ids=['edited', 'as its list'])
def test_restore_previous_queue_keeps_a_large_queues_edits_for_the_next_restart(q2, restart, edited):
    """Past 999 songs only a queue that was added to is kept for a restart. The queue put back is still the one that was,
    or still the list as it is, which stock resumes from its source."""
    q = q2(*music_card())
    q.fw.var('g_memory_play', C.c_ubyte).value = LOCATION
    q.update()
    names = q.songs()
    q.deques[q.showlist].extend([q.rows()[names.index('Fall')]] * (1000 - len(names)))
    q.pick('Dawn', SONGS)
    q.play_for(5)
    if edited:
        q.songs()
        q.hold('Gem', QA['NEXT'])
    queue = [text_of(r, 'path') for r in q.deques[q.queue]]
    q.albums()
    q.open_album('Second', 'Beta')
    q.pick('Rise')
    q.play_for(3)
    q.hold_playing(QA['RESTORE_QUEUE'])
    assert title_of(q, q.opened[-1]) == 'Dawn' and [text_of(r, 'path') for r in q.deques[q.queue]] == queue
    q.play_for(2)
    q.call('save_memoryplay_info')
    assert (QUEUE_FILE in q.disk.files) == edited
    if not edited:
        return
    q = restart(q, LOCATION)
    q.boot_resume()
    q.call('player_play_pause')
    assert [text_of(r, 'path') for r in q.deques[q.queue]] == queue and q.elapsed() == 7
    q.play_for(SONG - 7)
    assert [title_of(q, p) for p in q.opened] == ['Dawn', 'Gem']


def test_a_song_picked_before_play_after_a_restart_leaves_the_resumed_second_to_restore(q2, restart):
    """The queue a restart brings back waits paused, and the player tells no time until Play."""
    q = q2(*music_card())
    q.fw.var('g_memory_play', C.c_ubyte).value = LOCATION
    q.update()
    q.songs()
    q.pick('Noon', SONGS)
    q.play_for(12)
    q.call('save_memoryplay_info')

    q = restart(q, LOCATION)
    q.fw.mock('mclGetPlayTime', lambda sec, total, *_: 0)
    q.boot_resume()
    assert title_of(q, q.opened[-1]) == 'Noon' and q.status == PAUSED
    q.albums()
    q.open_album('Second', 'Beta')
    q.pick('Rise')
    q.fw.mock('mclGetPlayTime', q.play_time)
    q.play_for(3)
    q.hold_playing(QA['RESTORE_QUEUE'])
    assert title_of(q, q.opened[-1]) == 'Noon' and q.elapsed() == 12 and q.status == PLAYING
