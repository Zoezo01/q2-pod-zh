"""Library -> Albums keeps its list across its page's returns (library_lists.c albums_again, albums_made): stock's album
page loads the list again each time it comes back on top, and while songtable is unchanged the list on show, or the one
an album's songs set aside, is the list that load would make. On test_e2e_library's model: a real sqlite3 songtable
behind the hooked toolsQueryDbTable, each Albums query counted by kind."""
import ctypes as C
import struct

import pytest

import faults
from faults import library  # noqa: F401 (a fixture, by name)
from conftest import O, claim
from test_coverflow import COVERS, SORT_ADDED, SORT_ARTIST, SORT_PLAYED, SORT_RANDOM, SORT_RATING, SORT_YEAR, Cf
from test_e2e_library import ALBUM, ALBUMS, int_of, music_card, q2, text_of  # noqa: F401 (q2: a fixture)
from test_nav_library_pages import file_key


def card():
    """music_card, and an untagged two-disc album (CD1, CD2), a music album sharing its tags with an audiobook,
    untagged songs (the Unknown row) and a name three albums share."""
    files, tags = music_card()

    def song(path, title, album, artist, track, album_artist=None, disc=0):
        tags[path] = dict(title=title, album=album, artist=artist, track=track, disc=disc, seconds=30,
                          album_artist=artist if album_artist is None else album_artist)
        files[path] = b'\0' * 64
    song('/mnt/mmc/Music/Delta/Live/CD1/01 A.flac', 'A', 'Live', 'Delta', 1, '', 1)
    song('/mnt/mmc/Music/Delta/Live/CD2/01 B.flac', 'B', 'Live', 'Delta', 1, '', 2)
    song('/mnt/mmc/Music/Eps/Live/01 C.flac', 'C', 'Live', 'Eps', 1, '')
    song('/mnt/mmc/Music/Zeta/Live/01 D.flac', 'D', 'Live', 'Zeta', 1)
    song('/mnt/mmc/Music/Story/01 Tale.flac', 'Tale', 'Story', 'Teller', 1)
    song('/mnt/mmc/Audiobooks/Story/01 Tale.mp3', 'Tale', 'Story', 'Teller', 1)
    song('/mnt/mmc/Music/Loose/x1.mp3', 'x1', '', '', 0)
    song('/mnt/mmc/Music/Loose/x2.mp3', 'x2', '', '', 0)
    return files, tags


FIELDS = ('name', 'path', 'title', 'album', 'artist', 'album_artist')  # the host's 8-byte reads: no genre, composer


def rows(q):
    """The list on show, row by row: what the page draws and its presses open."""
    return [(int_of(r, 'id'), int_of(r, 'type'), *(text_of(r, f) for f in FIELDS), int_of(r, 'track'),
             int_of(r, 'disc')) for r in q.rows()]


class Count:
    """The Albums queries q's library runs, by kind. fail names one to answer -1 once: before its rows, or with late
    after them, as a step error stops sqlite3_exec with rows already staged. during sees each query first."""
    KINDS = (('ALBUM_SQL', "ifnull(albumsonger,'') COLLATE NOCASE"), ('getAllAlbum', 'select id,album,songer,fileurl from'),
             ('unknown', "ifnull(album,'')=''"))

    def __init__(self, q):
        self.sql, self.fail, self.late, self.during = [], None, False, None
        run = q.library.query

        def query(sql, row, ctx):
            self.sql.append(sql)
            if self.during:
                self.during(sql)
            if self.fail and self.fail in sql:
                self.fail = None
                if self.late:
                    run(sql, row, ctx)
                return -1
            return run(sql, row, ctx)
        q.library.query = query

    def take(self):
        kinds = dict.fromkeys(('getAllAlbum', 'ALBUM_SQL', 'unknown', 'other'), 0)
        for s in self.sql:
            kinds[next((k for k, mark in self.KINDS if mark in s), 'other')] += 1
        self.sql.clear()
        return kinds


NONE = {'getAllAlbum': 0, 'ALBUM_SQL': 0, 'unknown': 0, 'other': 0}
WHOLE = {'getAllAlbum': 1, 'ALBUM_SQL': 1, 'unknown': 1, 'other': 0}


def load(q):
    """Library -> Albums (load_localclass_list 0xf003), as the album page's init and its foreground handler run it."""
    q.fw.var('fw_ctx_g_class_type', C.c_int).value = ALBUMS
    n = q.fw.fn('ringnav_localclass', C.c_int, C.c_int)(ALBUMS)
    assert n == len(q.rows())
    return rows(q)


def whole(q):
    """What a load reads from the library now: the generation moved, as a writer moves it, so nothing is kept."""
    q.fw.var('library_gen', C.c_uint).value += 2
    return load(q)


def copies(q):
    """The rows the model's deques have copied in so far: each push and assign."""
    return sum(len(q.fw.calls(n)) for n in ('fw__deque_push_back', 'fw_deque_assign', 'fw_deque_init_copy'))


def titled(q):
    """The classes music_nagvation_title has set the page title for, in order."""
    return [a[0] for _, a in q.fw.calls('music_nagvation_title')]


PAGE = 0x7e570000  # the Albums page's window, a stand-in: only its address is used


def page(q, window):
    """album_page as widget_lookup finds it among the window manager's windows: window, or 0 for none open."""
    q.fw.mock('widget_lookup', lambda w, name, deep, *_: window if C.string_at(name) == b'album_page' else 0)


def close_page(q):
    """The Albums page closing (Hold Return's Home closes every page): its EVT_DESTROY handler runs."""
    fn, ctx = q.handlers[(PAGE, O['EVT_DESTROY'])]
    C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, None)


@pytest.fixture
def lib(q2):
    claim(O['SCAN_THREAD'])
    files, tags = card()
    q = q2(files, tags)
    q.update()
    page(q, PAGE)
    return q, Count(q)


def test_the_first_open_reads_the_library(lib):
    q, count = lib
    first = load(q)
    assert count.take() == WHOLE
    assert first[-1][0] == -1  # untagged music: the Unknown row stays


def test_a_return_with_the_list_still_on_show_reads_nothing(lib):
    q, count = lib
    first = load(q)
    count.take()
    made = copies(q)
    assert load(q) == first  # the hold menu, a toast or Now Playing closed over the page
    assert count.take() == NONE and copies(q) == made and titled(q)[-1] == ALBUMS
    assert whole(q) == first


def test_an_albums_return_from_its_songs_reads_nothing_and_copies_no_row(lib):
    q, count = lib
    first = load(q)
    assert q.open_album('First', 'Alpha') == ['Dawn', 'Noon', 'Dusk']
    count.take()
    made, live = copies(q), len(q.deques.lists)
    assert load(q) == first  # its Return: the list set aside, and the page's title back from the album's
    assert count.take() == NONE and copies(q) == made and titled(q)[-1] == ALBUMS
    assert len(q.deques.lists) == live - 1  # the songs' deque is gone, the Albums list's is the showlist again
    assert q.open_album('Live', 'Delta') == ['A', 'B']  # the two discs, one album: a press of the list given back
    count.take()
    assert load(q) == first and count.take() == NONE
    assert [a[1] for _, a in q.fw.calls('widget_on')].count(O['EVT_DESTROY']) == 1  # one handler a page
    assert whole(q) == first


def test_an_albums_songs_loaded_again_keep_its_list_aside(lib):
    """The album's page back from Now Playing loads its songs again (0xff10): the Albums list waits on."""
    q, count = lib
    first = load(q)
    q.open_album('Second', 'Beta')
    assert q.fw.fn('ringnav_localclass', C.c_int, C.c_int)(ALBUM) == 2
    count.take()
    assert load(q) == first and count.take() == NONE


def test_another_list_loaded_lets_the_list_aside_go(lib):
    q, count = lib
    first = load(q)
    q.open_album('First', 'Alpha')
    live = len(q.deques.lists)
    q.songs()  # Library -> Songs: no Albums page waits for it
    assert len(q.deques.lists) == live - 1
    count.take()
    assert load(q) == first and count.take() == WHOLE


def test_the_albums_page_closing_frees_the_list_aside(lib):
    q, count = lib
    load(q)
    q.open_album('First', 'Alpha')
    live = len(q.deques.lists)
    close_page(q)
    assert len(q.deques.lists) == live - 1  # no Return will want it
    count.take()
    load(q)  # Library -> Albums opened again, the album's songs on show: the library is read
    assert count.take() == WHOLE


def test_with_no_albums_page_open_an_albums_songs_free_its_list(lib):
    """Now Playing's Go to Album with the Albums page closed: nothing comes back to the list, so stock's load frees it."""
    q, count = lib
    load(q)
    page(q, 0)
    shown = q.showlist
    q.open_album('First', 'Alpha')
    assert q.showlist == shown  # the songs took the shared list's deque: nothing set aside
    count.take()
    load(q)
    assert count.take() == WHOLE


def test_a_load_a_library_write_ran_across_is_not_kept(lib):
    q, count = lib
    gen = q.fw.var('library_gen', C.c_uint)
    count.during = lambda sql: 'select id,album,songer,fileurl from' in sql and setattr(gen, 'value', gen.value + 2)
    load(q)
    count.during = None
    count.take()
    load(q)
    assert count.take() == WHOLE


@pytest.mark.parametrize('opened', (False, True), ids=('on show', 'aside'))
def test_a_library_change_reads_the_library_again(lib, opened):
    q, count = lib
    first = load(q)
    if opened:
        q.open_album('Second', 'Beta')
    q.library.tags['/mnt/mmc/Music/Zeta/Live/01 D.flac']['album'] = 'Live!'
    q.update()
    if opened:  # its songs read again (their page back on top): the stale list aside goes then
        live = len(q.deques.lists)
        q.fw.fn('ringnav_localclass', C.c_int, C.c_int)(ALBUM)
        assert len(q.deques.lists) == live - 1
    count.take()
    after = load(q)
    assert count.take() == WHOLE and after != first and after == whole(q)


@pytest.mark.parametrize('fails, late', [("ifnull(albumsonger,'') COLLATE NOCASE", False),
                                         ("ifnull(album,'')=''", False), ('select id,album,songer,fileurl from', True)],
                         ids=('split', 'unknown check', 'stock after its rows'))
def test_a_load_a_failed_query_touched_is_not_kept(lib, fails, late):
    q, count = lib
    count.fail, count.late = fails, late
    load(q)
    count.take()
    good = load(q)
    assert count.take() == WHOLE and good == whole(q) and good[-1][0] == -1


def test_another_list_of_the_same_size_is_not_taken_for_it(lib):
    q, count = lib
    first = load(q)
    show = q.deques[q.showlist]
    show[:] = list(reversed(show))  # another list of as many rows (a page that fills the shared list itself)
    count.take()
    assert load(q) == first and count.take() == WHOLE


def test_another_list_of_the_same_size_set_aside_is_not_taken_for_it(lib):
    """An album's songs check the size only: a list of as many rows goes aside, and the Return hashes it."""
    q, count = lib
    load(q)
    show = q.deques[q.showlist]
    show[:] = list(reversed(show))
    shown = q.showlist
    q.open_album('First', 'Alpha')
    assert q.showlist != shown  # it went aside: the songs have a deque of their own
    count.take()
    after = load(q)
    assert count.take() == WHOLE and after == whole(q)


def test_a_playlists_load_keeps_the_list_aside(lib):
    """A song's Add to Playlist from an album: stock's playlist page loads 0xf00b into p_deque_playlist, not the
    showlist, so the Albums list waits on for its Return."""
    q, count = lib
    first = load(q)
    q.open_album('First', 'Alpha')
    live = len(q.deques.lists)
    q.fw.fn('albums_again', C.c_int, C.c_int)(0xf00b)
    assert len(q.deques.lists) == live  # nothing freed
    count.take()
    assert load(q) == first and count.take() == NONE
    assert len(q.deques.lists) == live - 1  # the songs' deque gone, the Albums list's the showlist again


def test_a_load_during_a_scan_is_not_kept(lib):
    q, count = lib
    saved = C.string_at(O['SCAN_DONE'], 8)
    C.c_int.from_address(O['SCAN_THREAD']).value, C.c_int.from_address(O['SCAN_DONE']).value = 1, 0
    try:
        load(q)
    finally:
        C.memmove(O['SCAN_DONE'], saved, 8)
    count.take()
    load(q)
    assert count.take() == WHOLE


def test_a_list_kept_before_a_scan_is_not_used_while_it_runs(lib):
    """A scan reads the card's folder markers again before its writer moves library_gen: while stock's scan thread runs,
    the generation still the kept list's, an Albums load reads the library and an album's songs set nothing aside."""
    q, count = lib
    first = load(q)
    count.take()
    saved = C.string_at(O['SCAN_DONE'], 8)
    C.c_int.from_address(O['SCAN_THREAD']).value, C.c_int.from_address(O['SCAN_DONE']).value = 1, 0
    try:
        shown = q.showlist
        q.open_album('First', 'Alpha')
        assert q.showlist == shown  # the songs took the shared list's deque: nothing set aside
        count.take()
        assert load(q) == first and count.take() == WHOLE
    finally:
        C.memmove(O['SCAN_DONE'], saved, 8)


# Albums' Sort (album_sort.c): the same list, ordered in place as it is read.
def order(q, i):
    """Sort's choice i: Album, Artist, Year, Recently Added, Most Played."""
    q.fw.var('album_sort__at_read', C.c_int).value = i + 1


def test_sort_orders_the_list_in_place_and_keeps_it(lib):
    q, count = lib
    first = load(q)
    order(q, 1)
    count.take()
    by_artist = load(q)  # picked over the list on show: read again, not the kept one
    assert count.take()['getAllAlbum'] == 1
    assert sorted(by_artist) == sorted(first) and by_artist != first
    named_rows = [r for r in by_artist if r[0] != -1]
    assert [r[6] for r in named_rows] == sorted((r[6] for r in first if r[0] != -1), key=str.lower)
    assert by_artist[-1][0] == -1  # Unknown Album last
    assert load(q) == by_artist and count.take() == NONE  # and that list is kept as Album's was
    order(q, 0)
    assert load(q) == first


def test_year_goes_by_year_order_and_undated_albums_last(lib):
    q, count = lib
    for path, year in (('Zeta/Live/01 D', '1999'), ('Delta/Live/CD1/01 A', '2005'), ('Delta/Live/CD2/01 B', '2005')):
        q.library.tags[f'/mnt/mmc/Music/{path}.flac']['year'] = year
    q.update()
    order(q, 2)
    newest = load(q)
    assert [r[6] for r in newest[:2]] == ['Delta', 'Zeta'] and newest[-1][0] == -1
    q.st('pod_read').value, q.config['YEAROLD'] = 0, '1'  # Year Order: Oldest First, set with the list still kept
    oldest = load(q)
    assert [r[6] for r in oldest[:2]] == ['Zeta', 'Delta'] and sorted(oldest[2:]) == sorted(newest[2:])


def test_albums_of_one_name_keep_their_art_apart_in_another_order(lib):
    q, count = lib
    art_name = q.fw.fn('ringnav_art_name', C.c_int, C.c_char_p, C.c_uint, C.c_uint, C.c_char_p)

    def keys():
        out = C.create_string_buffer(256)
        found = {}
        for i, r in enumerate(q.rows()):
            art_name(out, 256, i, (text_of(r, 'album') or '').encode())
            found[int_of(r, 'id')] = out.value
        return found
    load(q)
    want = keys()
    assert sum(b'\x1f' in k for k in want.values()) >= 4
    assert -1 not in [int_of(r, 'cue_end') for r in q.rows()]  # Album's rows need no mark: a name's albums are together
    only = next(r for r in q.rows() if text_of(r, 'album') == 'Second')
    C.c_int.from_address(only + O['REC_CUE_END']).value = 200  # an album found by a CUE sheet's song: no mark
    assert keys() == want
    order(q, 1)
    load(q)
    assert keys() == want


def test_a_category_s_rows_are_not_albums_to_sort(lib):
    q, count = lib
    rows_ = [q.memory.record(kind=4, id_=i + 1, album=a, artist=b) for i, (a, b) in enumerate((('A', 'Zed'), ('B', 'Yan')))]

    def category(*_):
        q.deques[q.directory()][:] = rows_
        return len(rows_)
    for name in ('getAllArtist', 'GetAllAlbumArtist', 'getAllComposer', 'getAllGenre'):
        q.fw.mock(name, category)
    order(q, 1)
    count.take()
    for cls in (0xf004, 0xf005, 0xf006):  # Artists, Genres, Composers
        assert q.fw.fn('ringnav_localclass', C.c_int, C.c_int)(cls) == 2
        assert q.rows() == rows_ and not count.sql


@pytest.mark.parametrize('saved, sort', (('0', 0), ('1', 1), ('2', 6), ('3', 2), ('4', 3), ('5', 0), ('9', 0), ('300', 0), ('-1', 0), ('x', 0), ('', 0)))
def test_the_saved_order_is_one_of_the_five_or_album(lib, saved, sort):
    q, _ = lib
    q.config['ALBUMSORT'] = saved
    assert q.fw.fn('album_order', C.c_int)() == sort


def test_the_order_it_has_picked_changes_nothing(lib):
    q, _ = lib
    load(q)
    q.fw.fn('album_order_pick', None, C.c_int, C.c_void_p)(0, q.rows()[0])
    assert 'ALBUMSORT' not in q.config and not q.fw.var('album_sort__held', C.c_int).value


def test_artists_changed_reads_a_sorted_list_again_but_not_album_order(lib):
    q, count = lib
    artists = q.fw.var('fw_ctx_artist_type', C.c_int)
    load(q)
    count.take()
    artists.value = 1 - artists.value
    load(q)
    assert count.take() == NONE  # Album's order goes by no artist
    order(q, 1)
    load(q)
    count.take()
    artists.value = 1 - artists.value
    load(q)
    assert count.take()['getAllAlbum'] == 1


def test_recently_added_is_by_the_newest_song(lib):
    q, _ = lib
    for at, (album, artist) in enumerate((('Kept', 'Gamma'), ('Second', 'Beta'), ('Live', 'Zeta'))):
        q.library.db.execute('update songtable set time_create=? where album=? and songer=?', (at + 1, album, artist))
    order(q, 3)
    assert [r[5] for r in whole(q)][:3] == ['Live', 'Second', 'Kept']
    assert rows(q)[-1][0] == -1


def test_recently_added_albums_keeps_its_title_and_leaves_normal_albums_alone(lib):
    q, _ = lib
    q.library.db.execute("update songtable set time_create=500 where album='Live'")
    q.config['ALBUMSORT'] = '1'
    current = q.fw.fn('album_order', C.c_int)
    old = current()
    q.fw.fn('added_albums_open', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert not q.fw.fn('album_orders', C.c_void_p, C.c_void_p, C.c_void_p)(None, None)
    for _ in range(2):
        assert load(q)[0][5] == 'Live' and titled(q)[-1] == 0xf009
    close_page(q)
    assert current() == old and q.config['ALBUMSORT'] == '1'
    normal = load(q)
    assert load(q) == normal and titled(q)[-1] == ALBUMS  # cached foreground load


def test_a_recently_added_open_that_is_refused_leaves_albums_in_their_order(lib):
    """Recently Added with no page to open: the order is not its, so Albums after it keeps the saved one."""
    q, _ = lib
    order(q, 1)
    page(q, 0)  # the page's load is refused: no album_page
    q.fw.fn('added_albums_open', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert q.fw.fn('album_order', C.c_int)() == SORT_ARTIST
    page(q, PAGE)
    load(q)
    assert titled(q)[-1] == ALBUMS


def test_most_played_is_by_the_albums_listens(lib):
    q, _ = lib
    plays = {'Beta/Second/01 Rise.flac': 2, 'Beta/Second/02 Fall.flac': 5, 'Junk/Keep/Gem.flac': 6, 'Zeta/Live/01 D.flac': 9}
    q.disk.files['/mnt/data/ringnav-plays'] = b''.join(
        struct.pack('<2I', file_key(b'/mnt/mmc/Music/' + p.encode()), n) for p, n in plays.items()).ljust(8 * O['PLAYS_SLOTS'], b'\0')
    order(q, 4)
    assert [r[5] for r in whole(q)][:3] == ['Live', 'Second', 'Kept']  # 9, 2 + 5, 6
    assert rows(q)[-1][0] == -1


def sort(q, order):
    """coverflow_sort over the list on show, as album_sort.c and the covers call it: 1 as it orders it."""
    return q.fw.fn('coverflow_sort', C.c_int, C.c_void_p, C.c_int)(q.showlist, order)


@pytest.mark.parametrize('by', [SORT_ARTIST, SORT_YEAR, SORT_ADDED])
def test_sort_reads_ranks_without_making_another_albums_list(lib, by):
    q, queries = lib
    before = load(q)
    made, reads = len(q.fw.calls('album_row')), len(queries.sql)
    lookups = len(q.fw.calls('fw_deque_at'))
    assert sort(q, by) == 1
    assert len(queries.sql) == reads + 1 and len(q.fw.calls('album_row')) == made
    assert len(q.fw.calls('fw_deque_at')) - lookups == len(before)  # the index also supplies the moves
    assert sorted(rows(q)) == sorted(before) and rows(q)[-1][0] == -1


def test_rating_is_by_the_albums_hearts_most_first(lib):
    q, _ = lib
    first = load(q)
    album_id, keep = q.fw.fn('album_id', C.c_uint, C.c_void_p), q.fw.fn('rate_keep', C.c_int, C.c_int, C.c_uint, C.c_int)
    for at, hearts in ((1, 2), (2, 5), (3, 1)):
        assert keep(1, album_id(q.rows()[at]), hearts) == 1
    before = copies(q)
    assert sort(q, SORT_RATING) == 1 and copies(q) == before
    rest = first[:1] + first[4:]
    assert rows(q) == [first[2], first[1], first[3]] + rest and rest[-1][0] == -1  # the unrated after, as they were


def test_random_deals_each_album_one_draw_and_keeps_the_unknown_card_last(lib):
    q, _ = lib
    rng = q.fw.var('playback__rng', C.c_uint)
    now = load(q)
    for seed in (1, 0x2545f491, 0xacd979ce):  # the last seed's first draw is the largest there can be
        rng.value, x, dealt = seed, seed, []
        for _ in now:  # rand_below's xorshift32, below ~0u
            x ^= x << 13 & 0xffffffff
            x ^= x >> 17
            x ^= x << 5 & 0xffffffff
            dealt.append(x % 0xffffffff)
        want = [r for _, r in sorted(zip(dealt, now), key=lambda d: (d[1][0] == -1, d[0]))]
        assert sort(q, SORT_RANDOM) == 1 and rows(q) == want and rng.value == x
        assert want != now and want[-1][0] == -1
        now = want


def test_artist_goes_by_the_name_less_its_article(lib):
    q, _ = lib
    q.library.tags['/mnt/mmc/Music/Zeta/Live/01 D.flac'].update(artist='The Aardvark', album_artist='The Aardvark')
    q.library.tags['/mnt/mmc/Music/Eps/Live/01 C.flac'].update(artist='An Yeti')
    q.update()
    named_rows = [r for r in load(q) if r[0] != -1]
    assert sort(q, SORT_ARTIST) == 1
    by_artist = [r[6] for r in rows(q)[:len(named_rows)]]
    assert by_artist == sorted((r[6] for r in named_rows), key=lambda a: a.lower().removeprefix('the ').removeprefix('an '))
    assert by_artist[0] == 'The Aardvark' and by_artist[-1] != 'The Aardvark' and 'An Yeti' in by_artist[-2:]


def test_a_load_with_no_albums_forgets_the_album_held(lib):
    q, _ = lib
    load(q)
    q.fw.fn('album_order_pick', None, C.c_int, C.c_void_p)(1, q.rows()[0])
    held = q.fw.var('album_sort__held', C.c_int)
    assert held.value
    q.library.db.execute('delete from songtable')
    q.fw.var('library_gen', C.c_uint).value += 2
    q.fw.fn('ringnav_localclass', C.c_int, C.c_int)(ALBUMS)
    assert not held.value


# A cover's Sort (coverflow.c): the library's covers laid out again, on the same model.

@pytest.fixture
def covers(lib):
    q, _ = lib
    q.fw.fn('cf_restyle', None)()
    q.fw.fn('coverflow_open', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    c = q.fw.var('cf', Cf)
    assert c.page and len(q.deques[c.albums]) > 4
    return q, c


@pytest.mark.parametrize('fails, late', [("ifnull(albumsonger,'') COLLATE NOCASE", False),
                                         ('select id,album,songer,fileurl from', True)], ids=('split', 'stock after its rows'))
def test_covers_retry_a_failed_album_query_on_the_next_open(lib, fails, late):
    q, count = lib
    c, gen = q.fw.var('cf', Cf), q.fw.var('library_gen', C.c_uint)
    opened, closed = (q.fw.fn(f, C.c_int, C.c_void_p, C.c_void_p) for f in ('coverflow_open', 'coverflow__closed'))
    q.fw.fn('cf_restyle', None)()
    count.fail, count.late = fails, late
    opened(None, None)
    assert q.deques[c.albums] and c.albums_gen != gen.value
    for reads in (1, 0):  # a whole list is kept
        closed(c.page, None)
        count.take()
        opened(None, None)
        assert count.take()['getAllAlbum'] == reads and c.albums_gen == gen.value


def test_homes_album_count_is_the_librarys_while_copies_are_hidden(lib):
    """coverflow_count is Home's quick count, the covers' own list when that is every album, and -1 when Home must ask."""
    q, _ = lib
    q.library.tags['/mnt/mmc/Music/MP3/Zeta Live/01 D.mp3'] = dict(q.library.tags['/mnt/mmc/Music/Zeta/Live/01 D.flac'], album_artist='')
    q.disk.files['/mnt/mmc/Music/MP3/Zeta Live/01 D.mp3'] = b'\0' * 64
    q.update()
    q.fw.fn('cf_restyle', None)()
    opened, closed = (q.fw.fn(f, C.c_int, C.c_void_p, C.c_void_p) for f in ('coverflow_open', 'coverflow__closed'))
    c, gen, counts = q.fw.var('cf', Cf), q.fw.var('library_gen', C.c_uint), []
    for hide in '0', '1', '0':
        q.st('pod_read').value, q.config['CFDUPALBUMS'] = 0, hide
        opened(None, None)
        counts.append((q.fw.fn('coverflow_count', C.c_int, C.c_uint)(gen.value), len(q.deques[c.albums])))
        closed(c.page, None)
        c.page = None
    (every, shown), (hidden, fewer), last = counts
    assert every == shown and fewer == shown - 1 and hidden == -1 and last == (every, shown)


def named(q, c, artist, album='Live'):
    """The artist's album among the covers: its place and its record."""
    return next((i, r) for i, r in enumerate(q.deques[c.albums])
                if (text_of(r, 'album'), text_of(r, 'artist')) == (album, artist))


def pick(q, sort, r):
    q.fw.fn('coverflow_sort_pick', None, C.c_int, C.c_void_p)(sort, r)


def centre(q, c):
    r = q.deques[c.albums][c.album]
    return text_of(r, 'album'), text_of(r, 'artist')


def saved(q, c, r):
    """The covers' last centre, as a page's close saves it."""
    c.saved_album = q.fw.fn('album_key', C.c_uint, C.c_void_p)(r)


def play(q, c, r):
    """r's song is the queue's."""
    q.deques[q.queue][:] = [r]


def test_a_pick_centres_the_held_cover_over_the_playing_album_and_the_last_centre(covers):
    q, c = covers
    held, first, last = named(q, c, 'Eps')[1], named(q, c, 'Alpha', 'First')[1], named(q, c, 'Zeta')[1]
    for playing, centred in ((first, last), (last, first)):  # before the held cover in the order, and after it
        play(q, c, playing)
        saved(q, c, centred)
        pick(q, SORT_ARTIST, held)
        q.run_timers()
        assert centre(q, c) == ('Live', 'Eps') and c.sort == SORT_ARTIST
        assert not c.held_id and not c.timer  # the next load's centre is its own, and the covers take touches
        # not centred on the queue's song, so nothing to follow from: coverflow_tail looks for its album itself
        assert struct.unpack_from('<Qi', q.fw.var('coverflow__tail', C.c_char * 16)) == (0, -1)
        pick(q, 0, held)
        q.run_timers()
        assert centre(q, c) == ('Live', 'Eps') and c.sort == 0


def test_the_order_shown_picked_again_is_left_but_random_is_dealt_again(covers):
    q, c = covers
    r = named(q, c, 'Eps')[1]
    pick(q, 0, r)
    assert not c.timer and not c.held_id
    for sort in (0, SORT_ARTIST, 4, 4):  # Random twice
        if sort < 4:
            q.disk.files['/mnt/data/ringnav-coversort'] = SORT_ARTIST.to_bytes(4, 'little')  # Display's, Album still on show
        pick(q, sort, r)
        assert c.timer
        q.run_timers()
        assert c.sort == sort


def test_centre_before_the_new_order_is_laid_out_opens_nothing(covers):
    q, c = covers
    pick(q, SORT_ARTIST, named(q, c, 'Eps')[1])
    q.fw.fn('coverflow__pick', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    q.run_timers()
    assert c.sort == SORT_ARTIST and centre(q, c) == ('Live', 'Eps') and c.screen == COVERS


def test_a_held_album_that_is_gone_leaves_the_last_centre(covers):
    q, c = covers
    saved(q, c, named(q, c, 'Zeta')[1])
    pick(q, SORT_ARTIST, named(q, c, 'Eps')[1])
    c.held_id = 9999
    q.run_timers()
    assert centre(q, c) == ('Live', 'Zeta')


def test_the_first_covers_after_a_restart_open_on_the_last_centre(covers):
    q, c = covers
    saved(q, c, named(q, c, 'Zeta')[1])
    q.fw.fn('coverflow__closed', C.c_int, C.c_void_p, C.c_void_p)(c.page, None)
    c.saved_album = 0  # only the card's copy is left
    q.fw.fn('coverflow_open', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert centre(q, c) == ('Live', 'Zeta')


def test_the_covers_opened_after_a_build_that_died_leave_its_album_without_art(covers):
    """The build's note names the album it was on; left there, the next build would end on it again."""
    q, c = covers
    note, key = '/mnt/mmc/.coverflow/building', q.fw.fn('album_key', C.c_uint, C.c_void_p)(named(q, c, 'Zeta')[1])
    q.fw.fn('coverflow__closed', C.c_int, C.c_void_p, C.c_void_p)(c.page, None)
    before = set(q.disk.files)
    q.disk.files[note] = struct.pack('<I', key) + b'/mnt/mmc/z.flac'
    q.fw.fn('coverflow_open', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert note not in q.disk.files
    assert [p for p in set(q.disk.files) - before if f'{key:08x}' in p and not q.disk.files[p]]  # its "no art" marker


def test_a_page_closed_before_the_pick_s_load_takes_the_order_at_its_next_open(covers):
    q, c = covers
    saved(q, c, named(q, c, 'Zeta')[1])
    pick(q, SORT_ARTIST, named(q, c, 'Eps')[1])
    page, c_page = c.page, q.fw.fn('coverflow__closed', C.c_int, C.c_void_p, C.c_void_p)
    c_page(page, None)
    assert not c.held_id and not c.timer
    q.run_timers()
    q.fw.fn('coverflow_open', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    names = [text_of(r, 'artist').lower() for r in q.deques[c.albums] if int_of(r, 'id') != -1]
    assert c.sort == SORT_ARTIST and names == sorted(names)
    assert centre(q, c) == ('Live', 'Zeta')


def shut(q, c):
    q.fw.fn('coverflow__closed', C.c_int, C.c_void_p, C.c_void_p)(c.page, None)


def reopen(q):
    q.fw.fn('coverflow_open', C.c_int, C.c_void_p, C.c_void_p)(None, None)


def test_an_artist_s_covers_open_after_sort_was_changed_and_the_library_s_take_it_next(covers):
    """docs/internals.md: Display's Sort is taken by Cover Flow's next open; an artist's covers have their own order."""
    q, c = covers
    shut(q, c)
    q.fw.fn('coverflow_sort_step', None)()
    mine = [r for r in q.deques[c.stock] if text_of(r, 'artist') == 'Beta']
    assert len(mine) == 2
    assert q.fw.fn('coverflow_artist', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_uint)(q.deques.new(mine), None, None, 5) == 1
    assert sorted(text_of(r, 'album') for r in q.deques[c.albums]) == ['First', 'Second']
    shut(q, c)
    reopen(q)
    names = [text_of(r, 'artist').lower() for r in q.deques[c.albums] if int_of(r, 'id') != -1]
    assert c.sort == SORT_ARTIST and names == sorted(names) and len(names) > 4


def test_the_last_sixteen_artists_covers_keep_their_places(covers):
    """docs/ipod.md: for the last 16 artists opened, each keeps a place; a seventeenth takes the oldest's."""
    q, c = covers
    shut(q, c)
    mine = [r for r in q.deques[c.stock] if text_of(r, 'artist') == 'Beta']

    def opened(artist):
        assert q.fw.fn('coverflow_artist', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_uint)(q.deques.new(mine), None, None, artist) == 1
        titles(c.album)  # the first frame's caption
        return c.album

    titles = q.fw.fn('titles', None, C.c_uint)
    for artist in range(1, 17):
        assert opened(artist) == 0
        titles(1)  # its second album in the middle
        shut(q, c)
    for artist, at in [*((a, 1) for a in range(1, 17)), (17, 0), (2, 1), (1, 0)]:
        assert opened(artist) == at, artist
        shut(q, c)


def test_the_rated_covers_keep_a_last_cover_of_their_own(covers):
    """docs/ipod.md: Playlists and Ratings, Albums each keep their own place."""
    q, c = covers
    album_id, keep = q.fw.fn('album_id', C.c_uint, C.c_void_p), q.fw.fn('rate_keep', C.c_int, C.c_int, C.c_uint, C.c_int)
    for artist in ('Delta', 'Eps'):
        assert keep(1, album_id(named(q, c, artist)[1]), 5) == 1
    saved(q, c, named(q, c, 'Zeta')[1])
    shut(q, c)
    assert q.fw.fn('coverflow_rated', C.c_int)() == 1 and centre(q, c)[1] in ('Delta', 'Eps')
    shut(q, c)
    reopen(q)
    assert centre(q, c) == ('Live', 'Zeta')


def rate(q, albums, **hearts):
    """Those artists' albums rated, as Rate rates them, and their covers opened: Library, Ratings, Albums."""
    for artist, n in hearts.items():
        r = next(r for r in albums if text_of(r, 'artist') == artist)
        assert q.fw.fn('rate_keep', C.c_int, C.c_int, C.c_uint, C.c_int)(1, q.fw.fn('album_id', C.c_uint, C.c_void_p)(r), n) == 1


def rated(q):
    assert q.fw.fn('coverflow_rated', C.c_int)() == 1


def artists(q, c):
    return [text_of(r, 'artist') for r in q.deques[c.albums]]


@pytest.mark.parametrize('sort', (0, SORT_ARTIST))
def test_the_library_s_covers_keep_their_sort_after_the_rated_ones(covers, sort):
    """docs/manual/guide.html: the Album and Artist sorts go by first letter, whatever page was open before."""
    q, c = covers
    rate(q, q.deques[c.albums], Delta=5, Eps=3)
    pick(q, sort, named(q, c, 'Eps')[1])
    q.run_timers()
    want = artists(q, c)
    shut(q, c)
    rated(q)
    shut(q, c)
    reopen(q)
    assert c.sort == sort and artists(q, c) == want  # the wheel goes by letters in these two alone
    shut(q, c)
    q.update()  # the next open lays the covers out again
    reopen(q)
    assert c.sort == sort and artists(q, c) == want


def test_the_rated_covers_opened_first_leave_the_library_its_saved_sort(lib):
    q, _ = lib
    q.disk.files['/mnt/data/ringnav-coversort'] = SORT_ARTIST.to_bytes(4, 'little')
    q.fw.fn('cf_restyle', None)()
    load(q)
    rate(q, q.rows(), Delta=3, Eps=5)
    c = q.fw.var('cf', Cf)
    rated(q)
    assert c.sort == SORT_RATING and artists(q, c) == ['Eps', 'Delta']
    shut(q, c)
    reopen(q)
    names = [text_of(r, 'artist').lower() for r in q.deques[c.albums] if int_of(r, 'id') != -1]
    assert c.sort == SORT_ARTIST and names == sorted(names) and len(names) > 4


def test_year_order_changed_before_the_rated_covers_is_taken_by_the_library_s(lib, request):
    q, _ = lib
    for path, year in (('Zeta/Live/01 D', '1999'), ('Delta/Live/CD1/01 A', '2005'), ('Delta/Live/CD2/01 B', '2005')):
        q.library.tags[f'/mnt/mmc/Music/{path}.flac']['year'] = year
    q.update()
    q, c = request.getfixturevalue('covers')
    rate(q, q.deques[c.albums], Eps=5)
    pick(q, SORT_YEAR, named(q, c, 'Eps')[1])
    q.run_timers()
    assert artists(q, c)[:2] == ['Delta', 'Zeta']
    shut(q, c)
    q.st('pod_read').value, q.config['YEAROLD'] = 0, '1'  # Playback settings, Year Order: Oldest First
    rated(q)
    shut(q, c)
    reopen(q)
    assert artists(q, c)[:2] == ['Zeta', 'Delta']


@pytest.mark.parametrize('of', ('an artist', 'the rated albums'))
def test_an_album_opened_from_other_covers_leaves_the_library_s_last_cover(covers, of):
    """docs/manual/guide.html: the last cover browsed stays in the middle, even after a restart; these have their own places."""
    q, c = covers
    rate(q, q.deques[c.albums], Eps=5)
    saved(q, c, named(q, c, 'Zeta')[1])
    shut(q, c)
    if of == 'an artist':
        mine = [r for r in q.deques[c.stock] if text_of(r, 'artist') == 'Beta']
        assert q.fw.fn('coverflow_artist', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_uint)(q.deques.new(mine), None, None, 5) == 1
    else:
        rated(q)
    c.album = 0
    q.fw.fn('coverflow__to_tracks', C.c_int, C.c_int)(0)
    assert c.screen != COVERS
    shut(q, c)
    on_card = q.disk.files['/mnt/mmc/.coverflow/album']
    reopen(q)
    assert centre(q, c) == ('Live', 'Zeta')
    shut(q, c)
    assert q.disk.files['/mnt/mmc/.coverflow/album'] == on_card


def test_hide_duplicate_albums_is_taken_at_the_next_open(lib):
    """docs/internals.md: the kept list is built again when the switch has changed since."""
    q, _ = lib
    q.library.tags['/mnt/mmc/Music/MP3/Zeta Live/01 D.mp3'] = dict(q.library.tags['/mnt/mmc/Music/Zeta/Live/01 D.flac'], album_artist='')
    q.disk.files['/mnt/mmc/Music/MP3/Zeta Live/01 D.mp3'] = b'\0' * 64
    q.update()
    q.fw.fn('cf_restyle', None)()
    c = q.fw.var('cf', Cf)
    cards = []
    for hide in '101':
        q.st('pod_read').value, q.config['CFDUPALBUMS'] = 0, hide
        reopen(q)
        cards.append([text_of(r, 'artist') for r in q.deques[c.albums]].count('Zeta'))
        shut(q, c)
    assert cards == [1, 2, 1]


def test_an_artist_s_hidden_copy_is_no_album_it_also_appears_on(lib):
    """docs/internals.md: Also Appears On has the guests' albums that are none of the artist's own, hidden or not."""
    q, _ = lib
    q.library.tags['/mnt/mmc/Music/MP3/Zeta Live/01 D.mp3'] = dict(q.library.tags['/mnt/mmc/Music/Zeta/Live/01 D.flac'], album_artist='')
    q.disk.files['/mnt/mmc/Music/MP3/Zeta Live/01 D.mp3'] = b'\0' * 64
    q.update()
    q.fw.fn('cf_restyle', None)()
    q.st('pod_read').value, q.config['CFDUPALBUMS'] = 0, '1'
    load(q)
    mine, other = ([r for r in q.rows() if text_of(r, 'artist') == artist] for artist in ('Zeta', 'Delta'))
    c, open_ = q.fw.var('cf', Cf), q.fw.fn('coverflow_artist', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_uint)
    assert len(mine) == 2
    for guests, more in ((mine, 0), (mine + other, 1)):  # songs that credit Zeta, on its two copies and on Delta's album
        assert open_(q.deques.new(mine), q.deques.new(guests), None, 5) == 1 and len(q.deques[c.albums]) == 1
        assert (len(q.deques[c.also]) if c.also else 0) == more
        shut(q, c)


def test_a_rated_copy_shows_among_the_rated_covers_when_the_copy_kept_isnt_rated(lib):
    """docs/internals.md: the rated view drops copies once its hearts are read."""
    q, _ = lib
    q.library.tags['/mnt/mmc/Music/MP3/Zeta Live/01 D.mp3'] = dict(q.library.tags['/mnt/mmc/Music/Zeta/Live/01 D.flac'], album_artist='')
    q.disk.files['/mnt/mmc/Music/MP3/Zeta Live/01 D.mp3'] = b'\0' * 64
    q.update()
    q.fw.fn('cf_restyle', None)()
    c = q.fw.var('cf', Cf)
    shown = {}
    for hide in '01':
        q.st('pod_read').value, q.config['CFDUPALBUMS'] = 0, hide
        reopen(q)
        shown[hide] = {text_of(r, 'path'): q.fw.fn('album_id', C.c_uint, C.c_void_p)(r)
                       for r in q.deques[c.albums] if text_of(r, 'artist') == 'Zeta'}
        shut(q, c)
    (path, rated), = shown['0'].items() - shown['1'].items()
    assert len(shown['0']) == 2 and q.fw.fn('rate_keep', C.c_int, C.c_int, C.c_uint, C.c_int)(1, rated, 5) == 1
    assert q.fw.fn('coverflow_rated', C.c_int)() == 1 and [text_of(r, 'path') for r in q.deques[c.albums]] == [path]


def test_a_song_played_from_an_album_s_cover_is_no_playlist_s(covers):
    """docs/manual/guide.html: a song played from a playlist's cover has no Delete; an album's keeps it."""
    q, c = covers
    c.album, r = named(q, c, 'Alpha', 'First')
    c.tracks = q.fw.fn('coverflow_album_tracks', C.c_void_p, C.c_void_p)(r)
    q.fw.fn('coverflow_play', None, C.c_int)(1)
    assert q.opened[-1].endswith('/02 Noon.flac') and q.fw.fn('coverflow_playlist_queue', C.c_int)() == 0


def test_the_rated_covers_order_leaves_the_library_s_years(covers):
    q, c = covers
    pick(q, SORT_YEAR, named(q, c, 'Eps')[1])
    q.run_timers()
    years = q.fw.var('coverflow_albums__years', C.c_void_p)
    n = len(q.deques[c.albums])
    assert years.value and c.sort == SORT_YEAR
    kept = (C.c_ushort * n).from_address(years.value)
    kept[:] = list(range(1, n + 1))
    c.scoped = 2  # RATED_ALBUMS
    out = q.fw.fn('sorted', C.c_void_p)()
    c.scoped = 0
    assert out != c.stock and (C.c_ushort * n).from_address(years.value)[:] == list(range(1, n + 1))
    group = q.fw.fn('coverflow_group', C.c_uint, C.c_int)  # what the wheel's year letters go by
    assert [group(i) & 0xffff for i in range(n)] == list(range(1, n + 1))


def test_year_s_groups_are_each_cover_s_year_and_none_for_the_undated(lib, request):
    q, _ = lib
    for path, year in (('Zeta/Live/01 D', '1999'), ('Delta/Live/CD1/01 A', '2005'), ('Delta/Live/CD2/01 B', '2005')):
        q.library.tags[f'/mnt/mmc/Music/{path}.flac']['year'] = year
    q.update()
    q, c = request.getfixturevalue('covers')
    pick(q, SORT_YEAR, named(q, c, 'Eps')[1])
    q.run_timers()
    group, n = q.fw.fn('coverflow_group', C.c_uint, C.c_int), len(q.deques[c.albums])
    assert c.sort == SORT_YEAR and [text_of(r, 'artist') for r in q.deques[c.albums][:2]] == ['Delta', 'Zeta']
    assert [group(i) & 0xffff for i in range(n)] == [2005, 1999] + [0] * (n - 2)  # what the wheel's year letters go by


def test_the_rated_albums_sort_card_stays_at_the_centre(covers):
    q, c = covers
    c.scoped = 2  # RATED_ALBUMS
    q.fw.fn('coverflow__resort', C.c_int, C.c_void_p)(None)
    assert c.album == len(q.deques[c.albums])
    c.scoped = 0


def test_albums_with_no_memory_for_an_order_keep_stock_s(lib):
    q, _ = lib
    first = load(q)
    order(q, 1)
    failed = q.fw.var('library_failed', C.c_uint).value
    faults.arm(q.fw, calloc_from=96 * len(first))  # ARTIST_KEY, a row: the names alone
    q.fw.fn('album_sort', None, C.c_void_p, C.c_int)(q.showlist, len(first))
    faults.arm(q.fw)
    assert rows(q) == first and faults.failed(q.fw)
    assert q.fw.var('library_failed', C.c_uint).value == failed + 1  # a load it touched is not kept


def test_the_covers_with_no_memory_for_an_order_keep_stock_s_and_say_album(covers):
    q, c = covers
    faults.arm(q.fw, calloc_from=96 * len(q.deques[c.albums]))
    pick(q, SORT_ARTIST, named(q, c, 'Eps')[1])
    q.run_timers()
    faults.arm(q.fw)
    assert c.sort == 0 and c.albums == c.stock and faults.failed(q.fw)


def test_an_order_made_again_holds_no_more_and_one_out_of_memory_nothing_of_its_own(lib):
    """ordered's rows, listens and stock rows go as each order is made, and its rows as one runs out of memory part
    way: from an order to the same one again, or to one that fails, the firmware holds no block or list more. The orders
    that ask the library nothing are the ones made again: a query's rows are the model's, which frees none."""
    q, _ = lib
    first = load(q)
    lists = len(q.deques.lists)
    again = q.fw.fn('coverflow_sort', C.c_int, C.c_void_p, C.c_int)
    for by in SORT_PLAYED, SORT_RANDOM, SORT_RATING:
        assert again(q.showlist, by) == 1
        held = faults.held(q.fw)
        assert again(q.showlist, by) == 1 and faults.held(q.fw) == held, by
        assert len(q.deques.lists) == lists, by
    failed = faults.failed(q.fw)
    faults.arm(q.fw, calloc_from=96 * len(first))  # ARTIST_KEY, a row: the names alone
    assert again(q.showlist, SORT_RATING) == 1 and faults.failed(q.fw) == failed  # Rating asks for no names
    assert again(q.showlist, SORT_ARTIST) == 0
    assert len(q.deques.lists) == lists
    faults.arm(q.fw)
    assert faults.failed(q.fw) > failed and faults.held(q.fw) == held


def test_an_order_that_is_not_year_s_makes_no_years(covers):
    q, c = covers
    pick(q, SORT_ARTIST, named(q, c, 'Eps')[1])
    q.run_timers()
    assert c.sort == SORT_ARTIST and not q.fw.var('coverflow_albums__years', C.c_void_p).value


def test_most_played_ranks_the_list_s_first_album_by_its_listens_too(lib):
    q, _ = lib
    first = load(q)
    plays = {first[0][3]: 3, first[2][3]: 9, first[3][3]: 1}  # each by its row's song
    q.disk.files['/mnt/data/ringnav-plays'] = b''.join(
        struct.pack('<2I', file_key(path.encode()), n) for path, n in plays.items()).ljust(8 * O['PLAYS_SLOTS'], b'\0')
    order(q, 4)
    assert whole(q)[:4] == [first[2], first[0], first[3], first[1]]  # 9, 3, 1, then the unplayed as they were
