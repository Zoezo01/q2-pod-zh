"""Memory Playback after the card changes while the player is off, before and after Update Library."""
import ctypes as C

import pytest

from test_e2e_library import (ALPHA, BETA, LOCATION, PAUSED, QA, SONG, STOPPED, music_card, q2,  # noqa: F401
                              restart, text_of)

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
