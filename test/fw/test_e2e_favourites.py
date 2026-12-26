"""End to end, favourites and hearts where they are met again (docs/manual/guide.html, Ratings and Playlists): on
another Q2 and back, through the copy the card carries (ratings.c), and once Update Library has found songs that
moved (playlist_repair.c). Each Q2 is test_e2e_library's, with stock's My Fav in its database; the user gives and
takes away the hearts, and the UI loop's own passes (ringnav_sleep) do the rest."""
import ctypes as C
import sqlite3
from types import SimpleNamespace

import pytest

from test_e2e_library import ALPHA, BETA, QA, Library, int_of, music_card, q2, restart, text_of  # noqa: F401 (fixtures)
from test_e2e_refused_saves import album, play, rate
from test_nav_library_pages import file_key
from test_playlist_art import real_sqlite

CARD, COPY = '/mnt/mmc/', '/mnt/mmc/.q2/data/ratings.tsv'
BATCH, OWN = 0x7001, 0x7002  # the vectors that pick an add's songs: batch-select's, and the payload's own of one
FAVOURITES = 0xf00a  # My Fav's class


class Database(Library):
    """Stock's database.db with My Fav (myfav) beside songtable, a file the payload's statements run on, and stock's own
    add, delete and look, which know a favourite by its name, path, start and end."""
    COLUMNS = Library.COLUMNS + ', style, Initial, bitdepth, name as (title)'
    FAV = ('id integer primary key, filename, fileurl, album, songer, style, name, composer, albumsonger, year, track, '
           'cd_num, time, time_end, time_create, Initial, bitdepth, samprate, title as (name)')
    ONE = ' from myfav where filename=? and fileurl=? and time=? and time_end=?'

    def __init__(self, tags, path):
        super().__init__(tags)
        self.path, self.db = path, sqlite3.connect(path, isolation_level=None)
        self.db.execute(f'create table songtable ({self.COLUMNS})')
        self.db.execute(f'create table myfav ({self.FAV})')

    def attach(self, q):
        self.deques, self.picked, self.threads = q.deques, [], []
        q.fw.var('fw_ctx_p_vector_select_record', C.c_uint).value = BATCH
        self.worker = C.cast(q.fw.lib.playlist_repair__rp_worker, C.c_void_p).value
        real_sqlite(q.fw, self.path)
        for name, fn in {
                '_create_vector': lambda *_: OWN,
                'batch_init_selectrecord': lambda *_: self.picked.clear(),
                'batch_set_selectitem': lambda i, *_: self.picked.append(i), 'batch_add_file': self.add,
                'checkFavExist': lambda r, *_: len(self.db.execute('select 1' + self.ONE, self.key(r)).fetchall()),
                'deleteMusicFromFav': lambda r, *_: self.db.execute('delete' + self.ONE, self.key(r)) and 1,
                'fw_pthread_create': self.thread}.items():
            q.fw.mock(name, fn)

    @staticmethod
    def key(r):
        return text_of(r, 'name'), text_of(r, 'path'), int_of(r, 'cue_start'), int_of(r, 'cue_end')

    def add(self, cls, into, songs, select, *_):
        """batch_add_file into My Fav: each picked song not in it yet, its tags the file's."""
        assert into == FAVOURITES
        for i in self.picked if select & 0xffffffff == BATCH else [0]:
            key = self.key(self.deques[songs][i])
            t = self.tags[key[1]]
            if not self.db.execute('select 1' + self.ONE, key).fetchall():
                self.db.execute('insert into myfav (filename, fileurl, time, time_end, name, album, songer, albumsonger, track) '
                                'values (?,?,?,?,?,?,?,?,?)', (*key, t['title'], t['album'], t['artist'], t['album_artist'], t['track']))
        return 0

    def thread(self, _, attr, fn, arg, *__):
        if fn == self.worker:  # My Fav's repair, which takes its time (repair)
            self.threads.append(C.CFUNCTYPE(C.c_void_p, C.c_void_p)(fn))
        return 0

    def repair(self):
        self.threads.pop()(None)

    def favourites(self):
        """Library → Favourites: its songs' paths."""
        return {path for path, in self.db.execute('select fileurl from myfav')}


@pytest.fixture
def new(tmp_path, request):
    """A Q2 never used: nothing on its flash or in its database."""
    def player(tags):
        library = Database(tags, tmp_path/f'database{len(list(tmp_path.iterdir()))}.db')
        request.addfinalizer(library.db.close)
        return SimpleNamespace(disk=SimpleNamespace(files={}), config={}, library=library)
    return player


@pytest.fixture
def boot(restart):  # noqa: F811
    def on(q, card, seconds=40):
        """q, off, takes this card in place of its own and is switched on: its flash and database are as it left them."""
        q.disk.files = {**{p: d for p, d in q.disk.files.items() if not p.startswith(CARD)}, **card, '/tmp/mmc_add': b''}
        q = restart(q)
        q.library.attach(q)
        wait(q, seconds)
        return q
    return on


def wait(q, seconds=40):
    """The Q2 left alone: its UI loop goes round and its timers come due."""
    for _ in range(seconds):
        q.play_for(1)
        q.run_timers()


def card(q):
    return {p: d for p, d in q.disk.files.items() if p.startswith(CARD)}


def heart(q, title, action):
    """Library → Songs, a hold on the song, Add to Favourites or Remove from Favourites; the copy follows by itself."""
    q.songs()
    q.hold(title, QA[action])
    wait(q)


def hearts(q, path):
    """A song's hearts, as every page of the Q2's shows them: five for a favourite, else its rating."""
    return 5 if path in q.library.favourites() else q.fw.fn('rate_kept', C.c_int, C.c_int, C.c_uint)(0, file_key(path.encode()))


DAWN, NOON, DUSK = (ALPHA + name for name in ('01 Dawn.flac', '02 Noon.flac', '03 Dusk.flac'))
RISE, GEM, AWAY = BETA + 'Second/01 Rise.flac', '/mnt/mmc/Music/Junk/Keep/Gem.flac', '/mnt/mmc/Music/Away.flac'


def test_a_card_moved_between_two_q2s_adds_its_hearts_the_first_time_and_then_replaces_them(new, boot):
    files, tags = music_card()
    tags[AWAY] = dict(title='Away', album='Away', artist='Delta', album_artist='Delta', track=1)

    # Mine: a favourite on another card, then on this one a song's heart and an album's five
    mine = boot(new(tags), {AWAY: b''})
    mine.update()
    heart(mine, 'Away', 'FAV')
    mine = boot(mine, files)
    mine.update()
    assert album(mine, QA['FAV']) == 5
    wait(mine)
    heart(mine, 'Rise', 'FAV')
    assert mine.library.favourites() == {AWAY, DAWN, NOON, DUSK, RISE}

    # Yours: Noon rated and Gem a favourite, on a card of its own with the same music
    yours = boot(new(tags), files)
    yours.update()
    play(yours, 'Noon')
    rate(yours, 2)
    heart(yours, 'Gem', 'FAV')

    # My card in your Q2, the first time: it only adds, and Noon keeps the hearts you gave it
    yours = boot(yours, card(mine))
    assert [hearts(yours, path) for path in (DAWN, NOON, DUSK, RISE, GEM)] == [5, 2, 5, 5, 5]
    assert album(yours) == 5 and hearts(yours, AWAY) == 0  # not on this card: no favourite without its file
    heart(yours, 'Rise', 'UNFAV')

    # Back in mine: your hearts replace mine, the one you cleared too; the favourite on my other card stays
    mine = boot(mine, card(yours))
    assert [hearts(mine, path) for path in (DAWN, NOON, DUSK, RISE, GEM)] == [5, 2, 5, 0, 5]
    assert album(mine) == 5 and AWAY in mine.library.favourites()


def test_favourites_find_their_moved_songs_after_update_library_and_so_does_the_next_q2(new, boot):
    files, tags = music_card()
    mine = boot(new(tags), files)
    mine.update()
    heart(mine, 'Dawn', 'FAV')
    heart(mine, 'Rise', 'FAV')

    # On a computer Dawn's file moves to another folder, and Rise's is deleted
    moved, there = '/mnt/mmc/Music/Sorted/Dawn.flac', card(mine)
    there[moved], tags[moved] = there.pop(DAWN), tags.pop(DAWN)
    del there[RISE]
    mine = boot(mine, there)
    assert mine.library.favourites() == {DAWN, RISE}
    mine.update()
    wait(mine)  # a long library: the copy is made again before the favourites are done
    mine.library.repair()
    wait(mine)
    assert mine.library.favourites() == {moved, RISE} and not mine.toasts  # Rise's, with no song to find, stays

    yours = boot(new(tags), card(mine))
    yours.update()
    wait(yours)
    assert yours.library.favourites() == {moved}


def test_a_copy_a_computer_replaces_while_the_q2_reads_it_is_read_from_its_start(new, boot):
    """USB storage opens while a long copy is being read, some lines a pass: the computer leaves another copy, and what
    was read of the first doesn't stand for it."""
    files, tags = music_card()
    mine = boot(new(tags), files)
    mine.update()
    play(mine, 'Dawn')
    rate(mine, 4)
    wait(mine)
    copy, dawn = card(mine)[COPY], f'song\t4\t{DAWN}\t\n'.encode()
    assert dawn in copy
    others = [f'/mnt/mmc/Music/Other/{i}.flac' for i in range(60)]
    long = copy.replace(dawn, b''.join(f'song\t3\t{path}\t\n'.encode() for path in others))

    yours = boot(new(tags), files)
    yours.update()
    yours = boot(yours, {**files, COPY: long}, seconds=0)
    for _ in range(40):
        if hearts(yours, others[0]):
            break
        wait(yours, 1)
    assert hearts(yours, others[0]) == 3 and not hearts(yours, others[-1])
    yours.fw.fn('ringnav_usbmode', C.c_int, *[C.c_void_p] * 4)(None, None, None, None)
    yours.disk.files[COPY] = copy
    wait(yours)
    assert hearts(yours, DAWN) == 4 and dawn in card(yours)[COPY] and not hearts(yours, others[-1])
