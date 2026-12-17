"""End to end, a rating the flash refuses to save and what is left after it (docs/internals.md, Ratings): the hearts
given in the rating picker, opened from the playing row's hold, and an album's five from its hold menu, on
test_e2e_library's model. Each journey has the flash failing, a rating refused, the flash taking saves again, and a
restart that reads back what the flash holds."""
import ctypes as C

import pytest

from conftest import O
from test_e2e_library import ALBUMS, QA, QM, music_card, q2, restart, text_of  # noqa: F401 (q2, restart: fixtures)

RATINGS, ALBUM_RATINGS = '/mnt/data/ringnav-ratings', '/mnt/data/ringnav-album-ratings'
KEY_CENTER, KEY_PREV, KEY_NEXT = O['KEY_CENTER'], O['KEY_PREV'], O['KEY_NEXT']
REFUSED = 'Rating not saved'
# blob_io's steps (persistence.c), in its order, and the call each makes
STEPS = {'open': 'fopen', 'write': 'fwrite', 'flush': 'fflush', 'sync': 'fsync', 'close': 'fclose', 'rename': 'rename'}


class Flash:
    """The flash refusing every save at one step of blob_io's: its temporary file can't be opened, takes no bytes
    (full), or fails its flush or its sync, or its close, which leaves half of it; or the rename over the file is
    refused. `refused` counts the times the step was reached and failed."""
    def __init__(self, q, step):
        self.q, self.disk, self.step, self.refused = q, q.disk, step, 0
        q.fw.mock('fw_' + STEPS[step], getattr(self, step))

    def fail(self, result):
        self.refused += 1
        return result

    def open(self, path, mode, *_):
        return self.fail(0) if b'w' in C.string_at(mode) else self.disk.fopen(path, mode)

    def write(self, *_):
        return self.fail(0)

    def flush(self, *_):
        return self.fail(-1)

    def sync(self, *_):
        return self.fail(-1)

    def close(self, f, *_):
        written = self.disk.handles[f][2]
        if written is None:  # a file read
            return self.disk.fclose(f)
        self.disk.handles[f][2] = written[:len(written) // 2]
        self.disk.fclose(f)
        return self.fail(-1)

    def rename(self, *_):
        return self.fail(-1)

    def mend(self):
        """The flash takes saves again: the model's own call (its flush and sync do nothing)."""
        self.q.fw.mock('fw_' + STEPS[self.step], getattr(self.disk, STEPS[self.step], lambda *_: 0))


def kept(q):
    """The files that keep the ratings, as the flash holds them."""
    return {path: data for path, data in q.disk.files.items() if path in (RATINGS, ALBUM_RATINGS)}


def play(q, title):
    """Library → Albums → Alpha's First, and its song picked."""
    q.albums()
    q.open_album('First', 'Alpha')
    q.pick(title)


def hearts(q):
    """The playing song's hearts, as the firmware reads them."""
    key = q.fw.fn('listen_key', C.c_uint, C.c_void_p)(q.now())
    return q.fw.fn('rate_kept', C.c_int, C.c_int, C.c_uint)(0, key)


def rate(q, n):
    """The playing row's hold → Rate on the playing song, on a stand-in for Now Playing's window: the picker opens on
    its hearts, the wheel turns to n, Centre."""
    win = q.st('rate_win', C.c_void_p)
    win.value = win.value or q.widget(0)  # a stand-in for the window rate_bind keeps
    key = q.fw.fn('rate_key', C.c_int, C.c_void_p, C.c_uint)
    was = hearts(q)
    q.hold_playing(QA['RATE'])
    for _ in range(abs(n - was)):
        assert key(win.value, KEY_NEXT if n > was else KEY_PREV)
    assert key(win.value, KEY_CENTER)


@pytest.mark.parametrize('step', STEPS)
def test_a_rating_the_flash_refuses_says_so_and_stays_as_it_was_until_a_save_goes_through(q2, restart, step):
    q = q2(*music_card())
    q.update()
    play(q, 'Dawn')
    rate(q, 3)
    saved = kept(q)
    assert q.toasts == [] and hearts(q) == 3 and list(saved) == [RATINGS]

    flash = Flash(q, step)
    rate(q, 4)  # refused: said, and the three hearts stay, here and on the flash
    assert flash.refused and q.toasts == [REFUSED] and hearts(q) == 3 and kept(q) == saved
    q.next_key()
    refused = flash.refused
    rate(q, 2)  # Noon, never rated: refused too
    assert flash.refused > refused and q.toasts == [REFUSED] * 2 and hearts(q) == 0 and kept(q) == saved

    flash.mend()
    rate(q, 2)  # Noon's two go through, and Dawn's refused four are not saved with them
    assert q.toasts == [REFUSED] * 2 and hearts(q) == 2 and kept(q) != saved
    q = restart(q)
    play(q, 'Dawn')
    assert hearts(q) == 3
    q.next_key()
    assert hearts(q) == 2 and q.toasts == []


@pytest.mark.parametrize('step', STEPS)
def test_a_restart_after_a_refused_rating_reads_the_last_one_saved(q2, restart, step):
    q = q2(*music_card())
    q.update()
    play(q, 'Dawn')
    rate(q, 3)
    saved = kept(q)
    flash = Flash(q, step)
    rate(q, 1)
    assert flash.refused and q.toasts == [REFUSED] and kept(q) == saved

    # the flash as the refused save left it: no temporary file, an empty one, half of one or a whole one
    # beside the table
    q = restart(q)
    play(q, 'Dawn')
    assert hearts(q) == 3
    rate(q, 1)
    assert q.toasts == [] and hearts(q) == 1
    q = restart(q)
    play(q, 'Dawn')
    assert hearts(q) == 1


def album(q, action=0):
    """Library → Albums, a hold on Alpha's First and action picked in its menu; the album's hearts after it."""
    q.albums()
    rows = q.rows()
    (at,) = [i for i, r in enumerate(rows) if (text_of(r, 'album'), text_of(r, 'album_artist')) == ('First', 'Alpha')]
    if action:
        q.menu(QM['ALBUM'], ALBUMS, at, len(rows), rows[at], action)
    return q.fw.fn('rate_kept', C.c_int, C.c_int, C.c_uint)(1, q.fw.fn('album_id', C.c_uint, C.c_void_p)(rows[at]))


@pytest.mark.parametrize('step', STEPS)
def test_an_album_s_favourite_the_flash_refuses_leaves_its_songs_as_they_were(q2, restart, step):
    """Five hearts make an album's songs favourites and taking them away takes the songs out (rate_album_favs): only
    once the album's own rating is saved."""
    q = q2(*music_card())
    q.update()
    flash = Flash(q, step)
    assert album(q, QA['FAV']) == 0 and flash.refused and q.toasts == [REFUSED]
    assert not q.fw.calls('batch_add_file') and kept(q) == {}  # none of its songs went into My Fav

    added = []  # the songs handed to Add, read before the call frees them
    q.fw.mock('batch_add_file', lambda *a: added.append([text_of(r, 'title') for r in q.deques[a[2]]]) or 0)
    flash.mend()
    assert album(q, QA['FAV']) == 5 and q.toasts == [REFUSED]
    assert len(q.fw.calls('batch_add_file')) == 1 and len(q.fw.calls('batch_set_selectitem')) == 3  # its three songs
    assert added == [['Dawn', 'Noon', 'Dusk']]
    flash = Flash(q, step)
    assert album(q, QA['UNFAV']) == 5 and flash.refused and q.toasts == [REFUSED] * 2
    assert not q.fw.calls('deleteMusicFromFav')  # and none was taken out of it
    q = restart(q)
    assert album(q) == 5
