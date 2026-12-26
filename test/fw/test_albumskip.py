"""Album Skip (patch/albumskip.c): a queue that is one album plays the next album of the page it was opened from when it
ends by itself in List Play. On test_e2e_library's model: a real sqlite3 songtable, the hooked queue load and
mclNextSong, and a clock that ends each song."""
import ctypes as C

import faults
from faults import library  # noqa: F401 (a fixture, by name)
import host
import pytest

from conftest import Config, O, claim, pod_value
from test_albums_kept import card
from test_e2e_library import (ALBUM, BETA, QA, REPEAT_ALL, REPEAT_ONE, SHUFFLE, SONG, SONGS, STOPPED, int_of,  # noqa: F401
                              music_card, q2, text_of, title_of)

GRID, GRID_SONGS = 0xff01, 0xff11  # an artist's albums, and the queue of one
PLAY_ALL = 2  # Repeat's reading as it starts: the list once


def opened(q):
    return [title_of(q, p) for p in q.opened]


def start(q2, where=music_card, on='1', mode=0, config={}):
    q = q2(*where(), config={'ALBUMSKIP': on, **config})
    q.update()
    q.albums()
    if mode:
        q.call('mclSetPlayMode', mode)
    return q


def first_album(q2, pick='Dawn', **kw):
    """First by Alpha opened from Albums and a song of it picked. The page's order: Alpha's First (Dawn, Noon, Dusk),
    Beta's First (Other), Kept (Gem), Second (Rise, Fall)."""
    q = start(q2, **kw)
    assert q.open_album('First', 'Alpha') == ['Dawn', 'Noon', 'Dusk']
    q.pick(pick)
    return q


def test_album_skip_is_off_by_default(fw):
    Config(fw)
    assert pod_value(fw, 'POD_ALBUM_SKIP') == 0


def test_album_skip_reads_its_key(fw):
    Config(fw, ALBUMSKIP=b'1')
    assert pod_value(fw, 'POD_ALBUM_SKIP') == 1


def test_each_album_goes_on_to_the_pages_next_as_its_row_would_open_it(q2):
    """Albums of one name, two discs with no album artist, an album an audiobook shares its tags with; the Unknown Album
    card, the audiobook, the podcast and the marked folder are never next."""
    q = start(q2, card)

    def by_album(name, *_):  # stock's order: equal numbers stay as its name sort left them, not by path
        name = C.string_at(name).decode() if name else ''
        return q.query(f"select * from songtable where ifnull(album,'')='{name}' collate nocase "
                       'order by cd_num, track, fileurl desc', q.song_row)
    q.by_album = by_album
    q.fw.mock('getMusicByAlbum', by_album)
    q.library.db.execute("update songtable set track=0 where album='Second'")
    shown = [a for a in q.albums() if a]
    assert len(shown) > 5 and q.albums()[-1] is None
    want = {}
    for album in reversed(shown):  # the last opened is the first album, which plays
        q.albums()
        want[album] = q.open_album(*album)
    q.pick(want[shown[0]][0])
    q.fw.fn('album_memory', None, C.c_void_p)(q.deques[q.queue][0])  # the first's, by its page
    q.songs()  # another list takes the showlist meanwhile
    live = len(q.deques.lists)
    for album in shown:
        queue = [text_of(r, 'title') for r in q.deques[q.queue]]
        memory = bytes((C.c_char * 0x800).in_dll(q.fw.lib, 'fw_ctx_g_memory_info'))
        assert queue == want[album] and q.mcl.type == ALBUM and q.mcl.pos == 0
        assert q.now_playing() == (f'1 of {len(queue)}', album[0]) and len(q.deques.lists) == live
        assert memory[0x611:].split(b'\0')[0].decode() == album[0]  # as play_folder leaves it (album_memory)
        q.play_for(SONG * len(queue))
    assert opened(q) == [t for album in shown for t in want[album]] and q.status == STOPPED


def test_albums_by_artist_go_on_in_that_order(q2):
    q = first_album(q2, config={'ALBUMSORT': '1'})
    q.play_for(SONG * 8)
    assert opened(q) == ['Dawn', 'Noon', 'Dusk', 'Other', 'Rise', 'Fall', 'Gem'] and q.status == STOPPED


def test_off_stops_at_the_end_and_so_does_a_switch_turned_off_meanwhile(q2):
    q = first_album(q2, 'Dusk', on='0')
    q.play_for(SONG)
    assert opened(q) == ['Dusk'] and q.status == STOPPED
    q.st('album_skip').value = 1  # on now: no order was kept for what plays
    q.pick('Dusk')
    q.play_for(SONG)
    assert opened(q) == ['Dusk', 'Dusk'] and q.status == STOPPED
    q.albums(), q.open_album('First', 'Alpha'), q.pick('Dusk')
    q.st('album_skip').value = 0
    q.play_for(SONG)
    assert opened(q)[2:] == ['Dusk'] and q.status == STOPPED


def test_songs_of_the_open_album_keep_the_order_however_often_they_are_picked(q2):
    q = first_album(q2)
    q.pick('Noon')  # the page still open: no new browse
    q.pick('Dusk')
    q.play_for(SONG)
    assert opened(q) == ['Dawn', 'Noon', 'Dusk', 'Other']
    q.pick('Dusk')  # Alpha's page still, while Beta's plays
    q.play_for(2 * SONG)
    assert opened(q)[4:] == ['Dusk', 'Other', 'Gem']


def test_the_playing_album_loaded_again_from_elsewhere_keeps_its_place(q2):
    q = first_album(q2, 'Noon')
    q.albums(), q.open_album('Second', 'Beta')  # another album opened, not played
    again = q.deques.new()
    q.deques[again][:] = q.deques[q.queue]
    q.call('player_start', again, 2, ALBUM, 2)  # Go to Album's page of the playing one
    q.play_for(SONG)
    assert opened(q) == ['Noon', 'Dusk', 'Other']
    q.deques[again][:] = q.deques[q.queue]
    q.call('player_start', again, 0, ALBUM, 2)  # and of the album it went on to
    q.play_for(SONG)
    assert opened(q)[3:] == ['Other', 'Gem']
    q.pick('Fall')  # the page opened: its own place
    q.play_for(SONG)
    assert opened(q)[5:] == ['Fall'] and q.status == STOPPED  # the order's last album


def test_the_join_is_not_a_play_of_the_album_opened_last(q2):
    """The join's own load is the next album's: an order it was opened from since, not played, is not taken."""
    q = first_album(q2, 'Dusk')
    q.albums()
    rows = [r for r in q.rows() if text_of(r, 'album') in ('First', 'Second') and text_of(r, 'album_artist') == 'Beta']
    other = q.deques.new()  # Cover Flow's order, say: Beta's First, then Second
    q.deques[other][:] = rows
    q.fw.fn('albumskip_browsed', None, C.c_int, C.c_void_p, C.c_void_p)(ALBUM, other, rows[0])
    q.play_for(2 * SONG)
    assert opened(q) == ['Dusk', 'Other', 'Gem']  # not Second


@pytest.mark.parametrize('change', ['songs', 'next', 'add', 'class', 'grid', 'mixed', 'part'])
def test_another_queue_or_an_edited_one_stops_at_its_end(q2, change):
    q = first_album(q2, 'Dusk')
    want = ['Dusk']
    if change == 'songs':  # Songs' list
        q.songs(), q.pick('Rise', SONGS)
        want += [t for t in q.songs()[q.songs().index('Rise'):]]
    elif change in ('next', 'add'):
        q.songs(), q.hold('Gem', QA['NEXT' if change == 'next' else 'ADD'])
        want += ['Gem']
    elif change in ('class', 'grid'):  # the same songs as a plain song list, as an artist's
        q.call('player_start', q.queue, 2, SONGS if change == 'class' else GRID_SONGS, 2)
        want += ['Dusk']
    else:
        rows = list(q.deques[q.queue])
        mixed = q.deques.new()
        q.songs()
        q.deques[mixed][:] = rows + [r for r in q.rows() if text_of(r, 'title') == 'Other'] if change == 'mixed' else rows
        if change == 'part':  # edited by stock (View Queue's delete): the album less a song
            del q.deques[q.queue][0]
            q.mcl.pos = 1
        else:  # an album's songs and another's of its name, loaded as an album's queue
            q.call('player_start', mixed, 3, ALBUM, 2)
            want += ['Other']
    q.play_for(SONG * 10)
    assert opened(q) == want and q.status == STOPPED


def test_only_list_play_goes_on_and_never_a_press(q2):
    q = first_album(q2, 'Dusk', mode=REPEAT_ALL)
    q.play_for(SONG)
    assert opened(q) == ['Dusk', 'Dawn']
    q.call('mclSetPlayMode', REPEAT_ONE)
    q.play_for(SONG)
    assert opened(q)[2:] == ['Dawn']
    q.call('mclSetPlayMode', SHUFFLE)
    q.play_for(4 * SONG)
    assert set(opened(q)) == {'Dusk', 'Dawn', 'Noon'}
    q.call('mclSetPlayMode', 0)
    q.pick('Dusk')
    n = len(q.opened)
    q.next_key()  # Next on the last song stops, as before
    assert len(q.opened) == n and q.status == STOPPED
    q.pick('Dusk')
    q.play_for(SONG)
    assert opened(q)[n + 1:] == ['Other']


def test_shuffle_and_repeat_set_back_to_off_is_list_play(q2):
    """Shuffle and Repeat (playback_set) keep the order their own once chosen, though both are Off again."""
    q = first_album(q2, 'Dusk')
    choose = q.fw.fn('playback_set', C.c_int, C.c_int, C.c_int)
    option = q.fw.fn('playback_option', C.c_int, C.c_int)
    choose(0, 1)
    q.play_for(3 * SONG)
    assert sorted(opened(q)) == ['Dawn', 'Dusk', 'Noon'] and q.status == STOPPED  # Shuffle Songs: the album once
    q.pick('Dusk')
    choose(0, 0)
    assert option(0) == 0 and option(1) == PLAY_ALL
    n = len(q.opened)
    q.play_for(4 * SONG)
    assert opened(q)[n:] == ['Other', 'Gem', 'Rise', 'Fall']
    q.albums(), q.open_album('First', 'Alpha'), q.pick('Dusk')
    n = len(q.opened)
    q.call('mclNextSong', 0)  # a Next that came another way than the keys
    assert len(q.opened) == n and q.status == STOPPED
    for kind, value in ((0, 1), (1, 0), (1, 1), (1, 5)):  # Shuffle Songs; Play One Song, One Album; Repeat All
        q.call('mclSetPlayMode', 0)
        q.albums(), q.open_album('First', 'Beta'), q.pick('Other')
        choose(kind, value)
        n = len(q.opened)
        q.play_for(2 * SONG)
        assert set(opened(q)[n:]) <= {'Other'}
    q.call('mclSetPlayMode', REPEAT_ALL)  # and over stock's Repeat All
    q.pick('Other'), choose(0, 1), choose(0, 0)
    n = len(q.opened)
    q.play_for(2 * SONG)
    assert len(q.opened) == n and q.status == STOPPED


def test_with_album_skip_off_shuffle_and_repeat_set_back_to_off_stop_at_the_end(q2):
    q = first_album(q2, 'Dusk', on='0')
    choose = q.fw.fn('playback_set', C.c_int, C.c_int, C.c_int)
    choose(0, 1), choose(0, 0)
    q.play_for(3 * SONG)
    assert opened(q) == ['Dusk'] and q.status == STOPPED


def test_songs_and_albums_gone_from_the_card_are_passed_over(q2):
    q = first_album(q2, 'Dusk')
    del q.disk.files[BETA + 'First/01 Other.flac'], q.disk.files['/mnt/mmc/Music/Junk/Keep/Gem.flac']
    del q.disk.files[BETA + 'Second/01 Rise.flac']
    q.play_for(SONG)  # Beta's First and Kept have no file, Second starts at its first that is there
    assert opened(q) == ['Dusk', 'Fall'] and q.now_playing() == ('2 of 2', 'Second')


def test_a_row_the_library_no_longer_has_is_passed_over_and_a_card_taken_out_stops(q2):
    q = first_album(q2, 'Dusk')
    q.library.db.execute("delete from songtable where title in ('Other')")
    q.play_for(SONG)
    assert opened(q) == ['Dusk', 'Gem']
    q.disk.files.clear()
    q.play_for(SONG)
    assert opened(q) == ['Dusk', 'Gem'] and q.status == STOPPED


@pytest.mark.parametrize('gone, want', [(7, ['t8']), (8, [])])  # the eighth is there; it is not
def test_eight_albums_are_tried(q2, gone, want):
    def many():
        tags = {f'/mnt/mmc/Music/{k:02}/1.flac': dict(title=f't{k}', album=f'A{k:02}', artist='X', album_artist='X',
                                                      track=1, seconds=SONG) for k in range(10)}
        return {path: b'' for path in tags}, tags
    q = start(q2, many)
    q.open_album('A00', 'X'), q.pick('t0')
    for k in range(1, gone + 1):
        del q.disk.files[f'/mnt/mmc/Music/{k:02}/1.flac']
    q.play_for(SONG)
    assert opened(q) == ['t0'] + want


@pytest.mark.parametrize('what', ['scanned', 'scanning'])
def test_a_scan_ends_the_order_as_ids_move(q2, what):
    claim(O['SCAN_THREAD'])
    saved = C.string_at(O['SCAN_DONE'], 8)
    q = first_album(q2, 'Dusk')
    if what == 'scanned':
        q.update()
    else:
        C.c_int.from_address(O['SCAN_THREAD']).value, C.c_int.from_address(O['SCAN_DONE']).value = 1, 0
    q.play_for(SONG)
    C.memmove(O['SCAN_DONE'], saved, 8)
    assert opened(q) == ['Dusk'] and q.status == STOPPED


def grid(q, artist, album, aa=0, unknown=0, where=None):
    """An artist's grid, as its page leaves it: stock's rows, a name each, the artist's order, All Songs last; then the
    album's row picked and its songs on show (class 0xff11). where: the rows' match, when it isn't their own tag."""
    fw, field = q.fw, 'albumsonger' if aa else 'songer'
    who = lambda p: "''" if not p else "'" + C.string_at(p).decode() + "'"

    def songs(want):
        def run(name, by, every, *_):
            assert want == aa and not every and (not by) == unknown
            return q.query(f"select * from songtable where album='{C.string_at(name).decode()}' and "
                           f"{field} = {who(by)} order by fileurl desc", q.song_row)  # an order no album page has
        return run
    fw.mock('getMusicByAlbumAndSonger', songs(0))
    fw.mock('getMusicByAlbumAndAlbumSonger', songs(1))
    fw.var('fw_ctx_g_artist_type', C.c_int).value = aa
    info = q.classinfo()
    info[0xa] = unknown
    rows = q.library.db.execute(f"select id, album, {field}, fileurl from songtable where {where or field}=? and "
                                "album<>'' group by album collate nocase order by album", (artist,)).fetchall()
    q.deques[q.showlist][:] = [q.memory.record(kind=4, id_=i, album=a, artist=s, path=p) for i, a, s, p in rows] + \
        [q.memory.record(kind=4, id_=-2, album='All Songs', artist=artist)]
    (r,) = [r for r in q.rows() if text_of(r, 'album') == album]
    fw.mock('stock_detail_trampoline', lambda *_: 0)
    fw.fn('ringnav_album_detail', C.c_int, C.c_int, C.c_void_p)(GRID, r)
    staged = fw.fn('staged_music', C.c_void_p, C.c_void_p, C.c_void_p, C.POINTER(C.c_int))
    names = C.create_string_buffer(album.encode()), None if unknown else C.create_string_buffer(artist.encode())
    run = C.CFUNCTYPE(C.c_int, C.c_void_p)(lambda _: songs(aa)(*[C.addressof(b) if b else 0 for b in names], 0))
    q.deques[q.showlist][:] = q.deques[staged(C.cast(run, C.c_void_p).value, 0, C.byref(C.c_int()))]


@pytest.mark.parametrize('aa', [0, 1])
def test_an_artists_grid_goes_through_that_artists_albums_alone(q2, aa):
    q = start(q2)
    path = BETA + 'Second/02 Fall.flac'  # a song of another artist (or album artist) on Second
    q.library.db.execute(f"update songtable set {'songer' if not aa else 'albumsonger'}='Guest' where fileurl=?", (path,))
    if aa:
        q.library.db.execute("update songtable set songer='Duo'")
    grid(q, 'Beta', 'First', aa)
    assert [text_of(r, 'title') for r in q.rows()] == ['Other']
    q.pick('Other', GRID_SONGS)
    q.play_for(SONG)
    assert opened(q) == ['Other', 'Rise'] and q.mcl.type == GRID_SONGS  # Beta's Second, his songs alone: not Kept
    q.play_for(SONG)
    assert opened(q) == ['Other', 'Rise'] and q.status == STOPPED  # All Songs is no album


def test_a_grids_album_with_no_album_artist_is_asked_by_the_pages_artist(q2):
    """Its songs go by their artist there (ALBUM_ARTIST_OR_ARTIST), so an empty tag must not be what is asked."""
    q = start(q2)
    grid(q, 'Beta', 'First', 1)
    q.pick('Other', GRID_SONGS)
    q.library.db.execute("update songtable set albumsonger='' where album='Second'")
    asked = []
    songs = lambda name, by, every, *_: asked.append(C.string_at(by) if by else None) or q.query(
        f"select * from songtable where album='{C.string_at(name).decode()}' and songer='Beta'", q.song_row)
    q.fw.mock('getMusicByAlbumAndAlbumSonger', songs)
    q.play_for(SONG)
    assert asked == [b'Beta']


@pytest.mark.parametrize('split, tag, want', [('1', 'Beta; Guest', b'Beta'), ('0', 'Beta; Guest', b'Beta; Guest'),
                                              ('1', 'Beta feat. Guest', b'Beta')])
def test_a_grids_album_tagged_with_several_artists_is_asked_by_the_pages_only_split(q2, split, tag, want):
    """On, a tag naming several artists (with a separator or a feat. word) is asked by the page's name; off, as when
    the switch was turned off since, the tag is one name, and the page's finds no song of it."""
    q = q2(*music_card(), config={'ALBUMSKIP': '1', 'SPLITARTISTS': split})
    q.update()
    grid(q, 'Beta', 'First')
    q.pick('Other', GRID_SONGS)
    q.library.db.execute("update songtable set songer=? where album='Second'", (tag,))
    asked = []
    songs = lambda name, by, every, *_: asked.append(C.string_at(by)) or 0
    q.fw.mock('getMusicByAlbumAndSonger', songs)
    q.play_for(SONG)
    assert asked == [want]


def test_a_grids_album_with_no_album_artist_tag_goes_on_by_the_pages_artist(q2):
    """Album Artist's grid lists an album with none under its artist, its row's tag empty: the artist page's own name,
    from its classinfo, is who the next album is asked by."""
    q = start(q2)
    q.library.db.execute("update songtable set albumsonger='' where songer='Beta'")
    C.memmove(C.addressof(q.classinfo()) + 0x10d, b'Beta\0', 5)  # the artist page's name, as stock keeps it
    grid(q, 'Beta', 'First', 1, where="ifnull(nullif(albumsonger,''),songer)")
    q.pick('Other', GRID_SONGS)
    q.play_for(SONG)
    assert opened(q) == ['Other', 'Fall']


def test_the_unknown_artists_grid_asks_for_no_artist(q2):
    q = start(q2)
    q.library.db.execute("update songtable set songer='' where songer='Beta'")
    q.library.db.execute("update songtable set albumsonger='Else' where title='Rise'")  # a name is one row there
    grid(q, '', 'First', unknown=1)
    q.pick('Other', GRID_SONGS)
    q.play_for(2 * SONG)
    assert opened(q) == ['Other', 'Fall', 'Rise']  # in the grid's own order


def test_a_composers_album_and_searchs_are_no_order(q2):
    q = start(q2)
    q.fw.fn('ringnav_album_detail', C.c_int, C.c_int, C.c_void_p)(0xff02, q.rows()[0])
    q.pick('Dusk')
    q.play_for(SONG)
    assert opened(q) == ['Dusk'] and q.status == STOPPED
    q.albums()
    q.fw.mock('widget_lookup', lambda w, name, *_: 8 if C.string_at(name) == b'search_dialog' else 0)
    q.open_album('First', 'Alpha'), q.pick('Dusk')  # Search's rows, in the showlist
    q.play_for(SONG)
    assert opened(q)[1:] == ['Dusk'] and q.status == STOPPED


@pytest.fixture(scope='module')
def cf_fields(library):
    return host.offsets(library.parent/'coverflow.o', 'cf_page_t')


def cover_flow(q, cf_fields, scope=0):
    """Second's cover opened and its second song pressed, over Second, Alpha's First and Beta's First."""
    q.albums()
    rows = [r for r in q.rows() if int_of(r, 'id') >= 0]
    shown = [rows[3], rows[0], rows[1]]  # its own order
    q.albums(), q.open_album('Second', 'Beta')
    albums, tracks = q.deques.new(), q.deques.new()
    q.deques[albums][:], q.deques[tracks][:] = shown, q.rows()
    q.albums(), q.open_album('First', 'Alpha')
    base = C.addressof(q.fw.var('cf', C.c_char))
    for name, value, kind in (('albums', albums, C.c_void_p), ('tracks', tracks, C.c_void_p), ('album', 0, C.c_int),
                              ('scoped', scope, C.c_int)):
        kind.from_address(base + cf_fields[name]).value = value
    q.fw.fn('coverflow_play', None, C.c_int)(1)


@pytest.mark.parametrize('scope', range(5))  # the library, then coverflow.c's scopes
def test_cover_flow_goes_on_through_the_covers_shown(q2, cf_fields, scope):
    q = start(q2)
    cover_flow(q, cf_fields, scope)
    if scope in (3, 4):  # one album's songs alone, a playlist's: no covers' order, and the open page keeps its own
        q.play_for(SONG)
        assert opened(q) == ['Fall'] and q.status == STOPPED
        q.pick('Dusk')
        q.play_for(SONG)
        assert opened(q)[1:] == ['Dusk', 'Other']
    else:
        q.play_for(4 * SONG)
        assert opened(q) == ['Fall', 'Dawn', 'Noon', 'Dusk', 'Other']


@pytest.mark.parametrize('hide, want', [('1', ['Dawn', 'Dusk', 'Other']), ('0', ['Dawn', 'Noon', 'Dusk'])])
def test_cover_flows_next_album_hides_duplicate_songs_as_its_cover_does(q2, cf_fields, hide, want):
    q = start(q2, config={'CFDUPSONGS': hide})
    q.library.db.execute("update songtable set title='Dawn' where title='Noon'")  # a copy; opened() names its file
    cover_flow(q, cf_fields)
    q.play_for(4 * SONG)
    assert opened(q)[1:4] == want


def test_view_queue_open_takes_the_new_albums_row_count(q2):
    q = first_album(q2, 'Dusk')
    page, table, rows = q.widget(0, 'window'), q.widget(0, 'table_client'), []
    q.fw.mock('widget_lookup', lambda w, name, *_: {b'playerqueue_page': page, b'table_client': table}.get(
        C.string_at(name), 0))
    q.fw.mock('table_client_set_rows', lambda w, n, *_: rows.append((w, n)) or 0)
    q.play_for(SONG)
    assert opened(q) == ['Dusk', 'Other'] and rows == [(table, 1)]


def test_view_queue_closed_is_given_no_row_count(q2):
    q = first_album(q2, 'Dusk')
    q.play_for(SONG)
    assert opened(q) == ['Dusk', 'Other'] and not q.fw.calls('table_client_set_rows')


def test_view_queue_s_rows_are_found_by_a_deep_lookup(q2):
    """The page's table_client is found by a deep (recursive) lookup, not a direct child of the page; no table_view is modelled."""
    q = first_album(q2, 'Dusk')
    page, table, rows = q.widget(0, 'window'), q.widget(0, 'table_client'), []
    q.fw.mock('widget_lookup', lambda w, name, deep, *_: page if C.string_at(name) == b'playerqueue_page' else
              table if w == page and deep and C.string_at(name) == b'table_client' else 0)
    q.fw.mock('table_client_set_rows', lambda w, n, *_: rows.append((w, n)) or 0)
    q.play_for(SONG)
    assert opened(q) == ['Dusk', 'Other'] and rows == [(table, 1)]


def test_cover_flow_s_album_songs_go_on_through_its_covers_with_search_up(q2, cf_fields):
    """With the Search dialog up, Cover Flow's ALBUM_SONGS page still goes on through Cover Flow's covers (albumskip.c)."""
    q = start(q2)
    q.fw.mock('widget_lookup', lambda w, name, *_: 8 if C.string_at(name) == b'search_dialog' else 0)
    cover_flow(q, cf_fields, 1)
    q.play_for(4 * SONG)
    assert opened(q) == ['Fall', 'Dawn', 'Noon', 'Dusk', 'Other']


def test_no_memory_for_the_order_stops_at_the_end_and_none_is_lost(q2):
    q = start(q2)
    faults.arm(q.fw, calloc_from=1)
    q.open_album('First', 'Alpha')
    faults.arm(q.fw)
    assert faults.failed(q.fw) >= 1
    q.pick('Dusk')
    q.play_for(SONG)
    assert opened(q) == ['Dusk'] and q.status == STOPPED


def test_an_order_is_freed_as_its_last_holder_goes(q2):
    q = start(q2)
    browsed = q.fw.fn('albumskip_browsed', None, C.c_int, C.c_void_p, C.c_void_p)
    loaded = q.fw.fn('albumskip_loaded', None, C.c_void_p, C.c_int)
    q.albums()
    rows, songs = q.rows(), {}
    for title, artist in (('First', 'Alpha'), ('Second', 'Beta')):
        q.albums(), q.open_album(title, artist)
        songs[title] = q.deques.new()
        q.deques[songs[title]][:] = q.rows()
    shown = q.deques.new()
    q.deques[shown][:] = rows
    first, second = rows[0], rows[3]
    q.st('album_skip').value = 0
    browsed(ALBUM, shown, first)
    none = faults.held(q.fw)
    q.st('album_skip').value = 1
    held = lambda: faults.held(q.fw) - none
    browsed(ALBUM, shown, first)
    assert held() == 1
    browsed(ALBUM, shown, first)  # opened again
    assert held() == 1
    loaded(songs['First'], ALBUM)
    assert held() == 1  # one order, opened and playing
    browsed(ALBUM, shown, second)
    assert held() == 2  # First's plays, Second's is opened
    loaded(songs['Second'], ALBUM)
    assert held() == 1
    browsed(0xff02, shown, second)  # no order: the playing one stays
    assert held() == 1
    q.st('album_skip').value = 0
    browsed(ALBUM, shown, first)
    assert held() == 0
