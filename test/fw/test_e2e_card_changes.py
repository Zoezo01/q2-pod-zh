"""Memory Playback after the card changes while the player is off, before and after Update Library."""
import ctypes as C

import pytest

from test_e2e_album_restart import album as start_album
from test_e2e_library import (ALPHA, BETA, LOCATION, PAUSED, QA, SONG, STOPPED, TRACK, music_card, q2,  # noqa: F401
                              restart, shuffle_albums, text_of, title_of, up_next)
from test_e2e_shuffle_wake import hold_row

DAWN, NOON, DUSK = (ALPHA + name for name in ('01 Dawn.flac', '02 Noon.flac', '03 Dusk.flac'))
RISE = BETA + 'Second/01 Rise.flac'


@pytest.mark.parametrize('moved, current, offset', [(DAWN, NOON, 11), (NOON, DUSK, 0)], ids=['earlier', 'current'])
def test_a_moved_file_drops_out_of_the_saved_queue_and_reappears_in_its_album(q2, restart, moved, current, offset):
    files, tags = music_card()
    q = q2(files, tags)
    q.fw.var('g_memory_play', C.c_ubyte).value = LOCATION
    q.update()
    q.albums()
    q.open_album('First', 'Alpha')
    q.pick('Dawn')
    q.songs()
    q.hold('Rise', QA['ADD'])
    q.play_for(SONG + 11)
    assert q.opened == [DAWN, NOON] and q.elapsed() == 11
    q.call('save_memoryplay_info')

    # Same name and tags in a different folder. The database still knows only the old path.
    relocated = '/mnt/mmc/Music/Archive/' + moved.rsplit('/', 1)[1]
    files[relocated], tags[relocated] = files.pop(moved), tags.pop(moved)
    kept = [path for path in (DAWN, NOON, DUSK, RISE) if path != moved]

    def resume(player, seconds):
        player = restart(player, LOCATION)
        queue = player.boot_resume()
        assert [text_of(row, 'path') for row in player.deques[queue]] == kept
        assert player.status == PAUSED and player.opened == [current]
        assert player.elapsed() == seconds
        return player

    # Losing an earlier song keeps Noon's place. Losing Noon starts Dusk at the beginning.
    q = resume(q, offset)
    q.update()
    q.albums()
    assert q.open_album('First', 'Alpha') == ['Dawn', 'Noon', 'Dusk']
    album = [relocated if path == moved else path for path in (DAWN, NOON, DUSK)]
    assert [text_of(row, 'path') for row in q.rows()] == album
    q.call('player_play_pause')
    q.play_for(4)
    assert q.elapsed() == offset + 4
    q.call('save_memoryplay_info')

    # Put a copy back at the original path while off. A stale queue could now reopen it
    # instead of dropping the same missing file on both boots.
    files[moved], tags[moved] = files[relocated], tags[relocated]
    q = resume(q, offset + 4)
    q.call('player_play_pause')
    q.play_for(len(kept) * SONG)
    assert q.opened == kept[kept.index(current):] and q.status == STOPPED


@pytest.mark.parametrize('pick, removed, start, kept', [
    ('Noon', (NOON, DUSK), RISE, [DAWN, RISE]),
    ('Dusk', (DUSK, RISE), DAWN, [DAWN, NOON]),
], ids=['gap', 'tail'])
def test_resume_skips_two_missing_songs_and_saves_the_shorter_queue(q2, restart, pick, removed, start, kept):
    q = start_album(q2, LOCATION, pick)
    files = q.disk.files
    q.songs()
    q.hold('Rise', QA['ADD'])
    q.play_for(11)
    assert q.opened[-1] == removed[0] and q.elapsed() == 11
    q.call('save_memoryplay_info')
    missing = {path: files.pop(path) for path in removed}

    # With no later survivor, start at the first one. Neither inherits the lost song's time.
    for offset in (0, 5):
        q = restart(q, LOCATION)
        queue = q.boot_resume()
        assert [text_of(row, 'path') for row in q.deques[queue]] == kept
        assert q.opened == [start] and q.status == PAUSED and q.elapsed() == offset
        q.call('player_play_pause')
        if not offset:
            q.play_for(5)
            q.call('save_memoryplay_info')
            files.update(missing)  # a stale snapshot would put the missing pair back

    q.play_for(len(kept) * SONG)
    assert q.opened == kept[kept.index(start):] and q.status == STOPPED


def three_play_next_picks(q2):
    # One album makes the draw predictable. The three picks must still come before B and C.
    tags = {ALPHA + name + '.flac': dict(title=name, artist='Alpha', album='First', track=i, seconds=SONG)
            for i, name in enumerate('ABCDEF', 1)}
    files = {path: b'\0' * 64 for path in tags}
    q = q2(files, tags)
    q.fw.var('g_memory_play', C.c_ubyte).value = TRACK
    q.update()
    shuffle_albums(q)
    assert [title for title, _ in up_next(q)] == list('BCDEF')
    for order in ('FBCDE', 'EFBCD', 'DEFBC'):
        hold_row(q, 5)  # move the last song to Play Next
        assert [title for title, _ in up_next(q)] == list(order)
    return q, files


@pytest.mark.parametrize('remove_earlier, remaining', [(False, 'DFBC'), (True, 'DFC')])
def test_playing_the_middle_pick_keeps_the_other_two_after_restart(q2, restart, remove_earlier, remaining):
    q, files = three_play_next_picks(q2)
    q.tap('E')  # D and F are still owed, even though E was not the first pick
    q.play_for(3)
    assert [title_of(q, path) for path in q.opened] == list('AE')
    assert [title for title, _ in up_next(q)] == list('DFBC')
    q.back()
    q.call('save_memoryplay_info')
    if remove_earlier:
        del files[ALPHA + 'B.flac']  # shift the indices of the current song and both picks

    q = restart(q, TRACK)
    q.boot_resume()
    assert q.status == PAUSED and q.elapsed() == 0
    assert [title_of(q, path) for path in q.opened] == ['E']
    assert [title for title, _ in up_next(q)] == list(remaining)
    q.call('player_play_pause')
    q.play_for((1 + len(remaining)) * SONG)
    assert [title_of(q, path) for path in q.opened] == list('E' + remaining)
    assert q.status == STOPPED


def test_a_missing_play_next_pick_leaves_the_others_in_order_after_restart(q2, restart):
    q, files = three_play_next_picks(q2)
    q.back()
    q.call('save_memoryplay_info')

    # E disappears while off. F now has a different queue index and is still due right after D.
    del files[ALPHA + 'E.flac']
    q = restart(q, TRACK)
    q.boot_resume()
    assert [title for title, _ in up_next(q)] == list('DFBC')
    q.call('player_play_pause')
    q.play_for(5 * SONG)
    assert [title_of(q, path) for path in q.opened] == list('ADFBC') and q.status == STOPPED
