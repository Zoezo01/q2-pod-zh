"""End to end, what follows a shuffle (docs/manual/guide.html, Shuffle the library; Folder Skip): Shuffle Songs is for one time, so
the next pick plays as the user had it before, or as chosen since; and Next inside a shuffled folder stays in it, with Folder Skip on
too. The Q2 is test_e2e_library's."""
import ctypes as C

import pytest

from conftest import O
from test_e2e_library import BETA, LIST_PLAY, PLAYING, REPEAT_ALL, SHUFFLE, SONG, STOPPED, album_of, music_card, q2, title_of  # noqa: F401 (q2)


def shuffle(q, row):
    """Library → Shuffle → row, from Home."""
    q.fw.fn('shuffle_menu', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    q.tap(row)
    q.back()


@pytest.mark.parametrize('before', [LIST_PLAY, REPEAT_ALL])
@pytest.mark.parametrize('row', ['Shuffle Albums', 'Shuffle Folders'])
def test_shuffle_songs_then_whole_albums_or_folders_plays_each_whole_once(q2, before, row):  # noqa: F811
    q = q2(*music_card())
    q.update()
    q.call('mclSetPlayMode', before)
    shuffle(q, 'Shuffle Songs')
    q.play_for(2 * SONG)
    assert q.mcl.mode == SHUFFLE and len(q.opened) == 3
    shuffle(q, row)
    q.play_for(8 * SONG)
    played = q.opened[3:]
    assert sorted(title_of(q, p) for p in played) == sorted(q.songs()) and q.status == STOPPED  # one pass, whatever Repeat was before
    whole = [album_of(q, p) for p in played]  # its folder too: the card has one for each album
    runs = [a for i, a in enumerate(whole) if not i or whole[i - 1] != a]
    assert len(runs) == len(set(runs)) == 4
    for album in runs:
        tracks = [q.library.tags[p]['track'] for p in played if album_of(q, p) == album]
        assert tracks == sorted(tracks)
    assert q.mcl.mode == before


def test_a_play_mode_chosen_during_shuffle_songs_stays_for_the_next_album(q2):  # noqa: F811
    q = q2(*music_card())
    q.update()
    shuffle(q, 'Shuffle Songs')
    q.play_for(SONG)
    q.call('mclSetPlayMode', REPEAT_ALL)  # Now Playing's Repeat button; List Play was on before Shuffle Songs
    q.albums()
    q.open_album('Second', 'Beta')
    n = len(q.opened)
    q.pick('Rise')
    q.play_for(3 * SONG)
    assert [title_of(q, p) for p in q.opened[n:]] == ['Rise', 'Fall', 'Rise', 'Fall'] and q.mcl.mode == REPEAT_ALL


def test_next_in_a_shuffled_folder_stays_in_it_and_leaves_folder_skip_on(q2):  # noqa: F811
    q = q2(*music_card())
    q.update()
    skip = C.c_ubyte.from_address(O['MCL_JUMPFOLDER'])
    skip.value = 1
    after = []

    def change(forward, *_):
        """Stock's player_change_music at a folder queue's last row: with Folder Skip on, the next folder's songs."""
        if forward and skip.value and q.mcl.type == 1 and q.mcl.pos == len(q.deques[q.queue]) - 1:
            after.append(True)
            q.folder(BETA + 'Second')
            return q.pick_file('01 Rise.flac')
        return q.change(forward)
    q.fw.mock('stock_change_trampoline', change)

    names = q.folder('/mnt/mmc/Music/Alpha/First')
    q.pick_file(names[0])
    option = q.fw.fn('playback_set', C.c_int, C.c_int, C.c_int)
    assert option(0, 1) and option(1, 5)  # the hold menu's Shuffle: All Songs, and Repeat: All
    for _ in range(5):  # past the queue's last row, wherever the shuffle put it
        q.next_key()
    assert not after and {p.rsplit('/', 1)[1] for p in q.opened} == set(names) and q.status == PLAYING
    q.call('mclSetPlayMode', LIST_PLAY)  # Now Playing's button: the shuffle ends
    q.mcl.pos = len(names) - 1
    q.next_key()
    assert after and title_of(q, q.opened[-1]) == 'Rise'  # the setting still holds
