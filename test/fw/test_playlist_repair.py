"""playlist_repair.c: a playlist's song whose file is gone is pointed at its library twin on the card, on real
SQLite. One match, or the one with its file name; never a CUE track of another start, a path the playlist
already has, a file that is gone, or another playlist's row; a stop before the write writes nothing, one
during it keeps what it wrote."""
import ctypes as C
import errno
import sqlite3

import faults
import pytest

from conftest import Card, O, claim
from test_coverflow import SONGTABLE
from test_durations import NR_IOPRIO_SET, NR_SETPRIORITY
from test_playlist_art import real_sqlite

PLAYLIST = ('create table playlist(id integer primary key,filename,fileurl,album,songer,style,name,composer,'
            'albumsonger,year,track,cd_num,time,time_end,time_create,Initial,bitdepth,samprate)')


class Repair(C.Structure):
    """playlist_repair.c's rp, field for field, as this build lays it out."""
    _fields_ = [('rows', C.c_void_p), ('slots', C.c_void_p), ('hits', C.c_void_p), ('mask', C.c_uint),
                ('cap', C.c_int), ('n', C.c_int), ('missing', C.c_int), ('repaired', C.c_int), ('cd', C.c_int),
                ('failed', C.c_int), ('nhits', C.c_int), ('caphits', C.c_int), ('page_rows', C.c_int),
                ('page_last', C.c_int), ('last', C.c_int), ('same', C.c_int), ('cancel', C.c_int), ('done', C.c_int), ('gen', C.c_uint),
                ('running', C.c_int), ('timer', C.c_uint), ('thread', C.c_ulong), ('owner', C.c_void_p), ('page', C.c_void_p),
                ('fav_due', C.c_int)]


# the card's files
CARD = ['/mnt/mmc/New/a.flac', '/mnt/mmc/X/b1.flac', '/mnt/mmc/Y/b.flac', '/mnt/mmc/P/c1.flac',
        '/mnt/mmc/Q/c2.flac', '/mnt/mmc/R/d.flac', '/mnt/mmc/Z/album.flac', '/mnt/mmc/Z/other.flac',
        '/mnt/mmc/S/OLD/f.flac', '/mnt/mmc/W/rest.flac', '/mnt/mmc/V1/e.flac', '/mnt/mmc/V2/e.flac']
# the library's songs: (id, path, title, album, artist, CUE start, CUE end)
SONGS = [(1, '/mnt/mmc/New/a.flac', 'Alpha', 'Album', 'Band', 0, 0),
         (2, '/mnt/mmc/X/b1.flac', 'Beta', 'Album', 'Band', 0, 0),
         (3, '/mnt/mmc/Y/b.flac', 'Beta', 'Album', 'Band', 0, 0),       # the file name of row 102
         (4, '/mnt/mmc/P/c1.flac', 'Gamma', 'Album', 'Band', 0, 0),
         (5, '/mnt/mmc/Q/c2.flac', 'Gamma', 'Album', 'Band', 0, 0),     # two twins, neither named c.flac
         (6, '/mnt/mmc/R/d.flac', 'Delta', 'Album', 'Band', 0, 0),      # already in the playlist as row 105
         (7, '/mnt/mmc/Z/album.flac', 'Track 2', 'Album', 'Band', 120, 180),
         (8, '/mnt/mmc/Z/other.flac', 'Track 2', 'Album', 'Band', 0, 0),  # another start
         (9, '/mnt/mmc/S/OLD/f.flac', 'Foo', 'Album', 'Band', 0, 0),    # row 107's file name and folder name
         (10, '/mnt/mmc/T/h.flac', 'Hotel', 'Album', 'Band', 0, 0),     # not on the card
         (11, '/mnt/mmc/W/rest.flac', 'Track 9', 'Album', 'Band', 0, 0),  # its CUE start is not row 111's
         (12, '/mnt/mmc/V1/e.flac', 'Epsilon', 'Album', 'Band', 0, 0),   # two twins, both named e.flac
         (13, '/mnt/mmc/V2/e.flac', 'Epsilon', 'Album', 'Band', 0, 0)]
# the playlists' rows: (id, cd_num, path, title, album, artist, CUE start, CUE end); 201 is another playlist's
ROWS = [(101, 2, '/mnt/mmc/Old/a.flac', 'ALPHA', 'album', 'band', 0, 0),
        (102, 2, '/mnt/mmc/Old/b.flac', 'Beta', 'Album', 'Band', 0, 0),
        (103, 2, '/mnt/mmc/Old/c.flac', 'Gamma', 'Album', 'Band', 0, 0),
        (104, 2, '/mnt/mmc/Old/d.flac', 'Delta', 'Album', 'Band', 0, 0),
        (105, 2, '/mnt/mmc/R/d.flac', 'Delta', 'Album', 'Band', 0, 0),
        (106, 2, '/mnt/mmc/Old/album.flac', 'Track 2', 'Album', 'Band', 120, 180),
        (107, 2, '/mnt/mmc/Old/f.flac', 'Unknown', '', '', 0, 0),
        (108, 2, '/mnt/mmc/Old/g.flac', 'Gone', 'Album', 'Band', 0, 0),
        (109, 2, '/mnt/mmc/Old/h.flac', 'Hotel', 'Album', 'Band', 0, 0),
        (110, 2, '/usb/x.flac', 'Usb', 'Album', 'Band', 0, 0),
        (111, 2, '/mnt/mmc/Old/rest.flac', 'Track 9', 'Album', 'Band', 300, 360),
        (112, 2, '/mnt/mmc/Old/e.flac', 'Epsilon', 'Album', 'Band', 0, 0),
        (201, 3, '/mnt/mmc/Old/a.flac', 'Alpha', 'Album', 'Band', 0, 0)]


@pytest.fixture
def path(tmp_path):
    return tmp_path / 'database.db'


def build(path, songs=(), rows=()):
    db = sqlite3.connect(path)
    db.execute(PLAYLIST)
    db.execute(SONGTABLE)
    for i, url, title, album, artist, start, end, *track in songs or SONGS:
        db.execute('insert into songtable(id,filename,fileurl,album,songer,name,time,time_end,track,time_create) '
                   'values(?,?,?,?,?,?,?,?,?,?)',
                   (i, url.rsplit('/', 1)[1], url, album, artist, title, start, end, *(track or [0]), 100 + i))
    for i, cd, url, title, album, artist, start, end, *track in rows or ROWS:
        db.execute('insert into playlist(id,filename,fileurl,album,songer,name,cd_num,time,time_end,track,time_create) '
                   'values(?,?,?,?,?,?,?,?,?,?,?)',
                   (i, url.rsplit('/', 1)[1], url, album, artist, title, cd, start, end, *(track or [0]), 7))
    db.commit()
    db.close()


def rows_of(path):
    """id: (fileurl, name, cd_num, time, time_end, time_create)"""
    db = sqlite3.connect(path)
    got = {r[0]: r[1:] for r in db.execute('select id,fileurl,name,cd_num,time,time_end,time_create from playlist')}
    db.close()
    return got


def run_worker(fw, cd, cancel=0):
    r = fw.var('playlist_repair__rp', Repair)
    r.cd, r.cancel = cd, cancel
    fw.fn('playlist_repair__rp_worker', C.c_void_p, C.c_void_p)(None)
    return r


def test_keys_ignore_case_and_name_the_file(fw):
    tag = fw.fn('playlist_repair__rp_tag_key', C.c_ulonglong, C.c_char_p, C.c_char_p, C.c_char_p, C.c_char_p)
    name = fw.fn('playlist_repair__rp_name_key', C.c_ulonglong, C.c_char_p)
    tagged = fw.fn('playlist_repair__rp_tagged', C.c_int, C.c_char_p, C.c_char_p, C.c_char_p, C.c_char_p)
    path = b'/mnt/mmc/A/01.flac'
    assert tag(path, b'Alpha', b'Band', b'Album') == tag(b'/x.mp3', b'ALPHA', b'band', b'album')
    assert tag(path, b'Alpha', b'Band', b'Album') != tag(path, b'Alpha', b'Band', b'Other')
    assert tag(path, b'Alpha', b'Band', None) == tag(path, b'Alpha', b'Band', b'')  # a missing tag is an empty one
    assert tag(path, b'Alpha', b'Band', b'Unknown') == tag(path, b'Alpha', b'Band', b'')
    assert tag(path, b'', b'Band', b'Album') == tag(b'/x.mp3', b'01', b'Band', b'Album')  # as Songs lists it
    assert name(b'/mnt/mmc/A/01.flac') == name(b'/mnt/mmc/B/01.FLAC')
    assert name(b'/mnt/mmc/A/01.flac') != name(b'/mnt/mmc/A/02.flac')
    assert tagged(path, b'Alpha', b'', b'')
    assert not any(tagged(path, t, b'', b'Unknown') for t in (b'Unknown', b'unknown', b'', None, b'01'))
    assert tagged(path, b'01', b'Band', b'') and tagged(path, b'01', b'', b'Album')  # a title of that name
    assert not tagged(path, b'', b'Band', b'Album')
    folder = fw.fn('playlist_repair__rp_dir', C.c_ulonglong, C.c_char_p)
    assert folder(b'/mnt/mmc/A/CD1/01.flac') == folder(b'/mnt/mmc/B/cd1/02.flac') != folder(b'/mnt/mmc/B/CD2/01.flac')
    assert folder(b'01.flac') == folder(b'/01.flac')  # no folder: no name, and nothing before the path read


def test_each_missing_song_with_its_twin_is_repointed_and_the_rest_stay(fw, path):
    build(path)
    Card(fw, files={p: b'' for p in CARD})
    real_sqlite(fw, path)
    r = run_worker(fw, cd=2)
    got = rows_of(path)
    assert (r.done, r.failed, r.missing, r.repaired) == (1, 0, 10, 4)
    # one twin; two with one of them named as the file is; a CUE track of the same start; untagged by name
    assert got[101][:2] == ('/mnt/mmc/New/a.flac', 'Alpha') and got[101][5] == 101  # the twin's title and time_create
    assert got[102][0] == '/mnt/mmc/Y/b.flac'
    assert got[106][0] == '/mnt/mmc/Z/album.flac' and got[106][3:5] == (120, 180)
    assert got[107][:2] == ('/mnt/mmc/S/OLD/f.flac', 'Foo')
    # two twins and none named as the file; a path the playlist holds; no twin on the card
    for i in (103, 104, 108, 109, 111, 112):
        assert got[i][0] == next(row[2] for row in ROWS if row[0] == i)
    # the ids and cd_num stay; the other playlist's row and the USB row are not looked at
    assert sorted(got) == sorted(row[0] for row in ROWS)
    assert all(got[row[0]][2] == row[1] for row in ROWS)
    assert got[201][0] == '/mnt/mmc/Old/a.flac' and got[110][0] == '/usb/x.flac'


GONE = '/mnt/mmc/Old/01.mp3'


@pytest.mark.parametrize('row, songs, want', [
    # the stored title of an untagged song is its file name's, as Songs lists it, or none (a folder's, an import's)
    (('01', '', ''), [('/mnt/mmc/New/01.mp3', '', '', '')], 0),
    (('', '', ''), [('/mnt/mmc/New/01.mp3', '', '', '')], 0),
    (('Unknown', 'Unknown', 'Unknown'), [('/mnt/mmc/New/01.MP3', None, None, None)], 0),
    (('01', 'Album', 'Band'), [('/mnt/mmc/New/01.mp3', '', 'Album', 'Band')], 0),
    (('', '', ''), [('/mnt/mmc/New/01.mp3', '', 'Album', 'Band')], 0),
    (('', '', ''), [('/mnt/mmc/New/01.mp3', '', '', ''), ('/mnt/mmc/Other/01.mp3', '', '', '')], None),  # two
    # a tagged song of that file name is another song, unless its folder has the name too
    (('', '', ''), [('/mnt/mmc/Other Band/01.mp3', 'Other', 'Hits', 'Other Band')], None),
    (('01', '', ''), [('/mnt/mmc/Other Band/01.mp3', 'Other', 'Hits', 'Other Band')], None),
    (('', '', ''), [('/mnt/mmc/Music/old/01.mp3', 'Other', 'Hits', 'Other Band')], 0),
    (('', '', ''), [('/mnt/mmc/Music/Old/02.mp3', 'Other', 'Hits', 'Other Band')], None),
    # by its tags a song of any file name, but an untagged one that its file name makes look alike
    (('01', 'Album', 'Band'), [('/mnt/mmc/New/Renamed.mp3', '01', 'Album', 'Band')], 0),
    (('Song', 'Album', 'Band'), [('/mnt/mmc/New/Song.mp3', '', 'Album', 'Band')], None),
    # a title alone: the only song of it, and its file name
    (('Intro', '', ''), [('/mnt/mmc/New/01.mp3', 'Intro', '', '')], 0),
    (('Intro', 'Unknown', ''), [('/mnt/mmc/New/01.mp3', 'Intro', '', 'Unknown')], 0),
    (('Intro', '', ''), [('/mnt/mmc/New/Intro song.mp3', 'Intro', '', '')], None),
    (('Intro', '', ''), [('/mnt/mmc/New/01.mp3', 'Intro', '', ''), ('/mnt/mmc/Other/07.mp3', 'Intro', '', '')], None),
    (('Intro', '', 'Band'), [('/mnt/mmc/New/07.mp3', 'Intro', '', 'Band')], 0),  # its artist's
    # a track number, where both have one
    (('Intro', 'Album', 'Band', 3), [('/mnt/mmc/New/07.mp3', 'Intro', 'Album', 'Band', 4)], None),
    (('Intro', 'Album', 'Band', 3), [('/mnt/mmc/New/07.mp3', 'Intro', 'Album', 'Band', 3)], 0),
    (('Intro', 'Album', 'Band', 3), [('/mnt/mmc/New/07.mp3', 'Intro', 'Album', 'Band', 0)], 0),
    (('Intro', 'Album', 'Band', 0), [('/mnt/mmc/New/07.mp3', 'Intro', 'Album', 'Band', 4)], 0),
    (('Intro', 'Album', 'Band', 3), [('/mnt/mmc/A/07.mp3', 'Intro', 'Album', 'Band', 4),
                                     ('/mnt/mmc/B/08.mp3', 'Intro', 'Album', 'Band', 3)], 1),
    # a title that is its file name's, with neither artist nor album, is none: a tagged song of that name and folder
    (('01', '', ''), [('/mnt/mmc/Music/old/01.mp3', 'Other', 'Hits', 'Other Band')], 0),
    # with an artist, or an album, it is a title: a tagged song of it anywhere
    (('01', '', 'Band'), [('/mnt/mmc/New/01.mp3', '01', '', 'Band')], 0),
    (('01', 'Album', ''), [('/mnt/mmc/New/01.mp3', '01', 'Album', '')], 0),
    (('Intro', 'Album', ''), [('/mnt/mmc/New/07.mp3', 'Intro', 'Album', '')], 0),  # of any file name
    # the library's song whose title is its file name's, with neither artist nor album, is untagged
    (('', '', ''), [('/mnt/mmc/New/01.mp3', '01', '', '')], 0),
    (('', '', ''), [('/mnt/mmc/New/01.mp3', '01', '', 'Band')], None),
    (('', '', ''), [('/mnt/mmc/New/01.mp3', '01', 'Album', '')], None),
    # 1 and 2 are track numbers too
    (('Intro', 'Album', 'Band', 1), [('/mnt/mmc/New/07.mp3', 'Intro', 'Album', 'Band', 2)], None),
    (('Intro', 'Album', 'Band', 2), [('/mnt/mmc/New/07.mp3', 'Intro', 'Album', 'Band', 1)], None),
])
def test_which_song_takes_a_missing_ones_place(fw, path, row, songs, want):
    tags = lambda t: (*t[:3], 0, 0, *t[3:])
    build(path, [(i + 1, s[0], *tags(s[1:])) for i, s in enumerate(songs)], [(101, 2, GONE, *tags(row))])
    Card(fw, files={s[0]: b'' for s in songs})
    real_sqlite(fw, path)
    assert run_worker(fw, cd=2).repaired == (want is not None)
    assert fw.var('playlist_art__pl_changed', C.c_int).value == (want is not None)
    assert rows_of(path)[101][0] == (GONE if want is None else songs[want][0])


def test_every_ascii_letter_folds_and_no_other_byte(fw):
    """As SQLite's NOCASE: A to Z are a to z, and '@' and '[', beside them, are not '`' and '{'."""
    tag = fw.fn('playlist_repair__rp_tag_key', C.c_ulonglong, C.c_char_p, C.c_char_p, C.c_char_p, C.c_char_p)
    path = b'/mnt/mmc/A/01.flac'
    upper, lower = bytes(range(0x41, 0x5b)), bytes(range(0x61, 0x7b))
    assert tag(path, upper, b'Band', b'Album') == tag(path, lower, b'Band', b'Album')
    assert all(tag(path, bytes([c]), b'Band', b'Album') != tag(path, bytes([c + 32]), b'Band', b'Album') for c in b'@[')


def test_words_split_otherwise_between_title_and_artist_are_another_song(fw, path):
    """The title "Song A" by Band is not "Song" by A Band."""
    build(path, [(1, '/mnt/mmc/New/01.mp3', 'Song', 'Album', 'A Band', 0, 0)],
          [(101, 2, GONE, 'Song A', 'Album', 'Band', 0, 0)])
    Card(fw, files={'/mnt/mmc/New/01.mp3': b''})
    real_sqlite(fw, path)
    assert run_worker(fw, cd=2).repaired == 0


@pytest.mark.parametrize('rows, want', [
    # one title alone twice: the row named as the library's song takes it, the other stays
    ([(101, 2, '/mnt/mmc/Old/x.flac', 'Alpha', '', '', 0, 0), (102, 2, '/mnt/mmc/Old/z.flac', 'Alpha', '', '', 0, 0)],
     {102}),
    # neither named as it is: neither takes it, nor does the row of a song the library hasn't
    ([(101, 2, '/mnt/mmc/Old/x.flac', 'Alpha', '', '', 0, 0), (102, 2, '/mnt/mmc/Old/y.flac', 'Alpha', '', '', 0, 0),
      (103, 2, '/mnt/mmc/Old/b.flac', 'Beta', 'Album', 'Band', 0, 0)], set()),
])
def test_rows_of_one_song_are_each_matched_for_themselves(fw, path, rows, want):
    build(path, [(1, '/mnt/mmc/New/z.flac', 'Alpha', '', '', 0, 0)],
          rows + [(110, 2, '/mnt/mmc/R/d.flac', 'Delta', 'Album', 'Band', 0, 0)])  # and a song that is there
    Card(fw, files={'/mnt/mmc/New/z.flac': b'', '/mnt/mmc/R/d.flac': b''})
    real_sqlite(fw, path)
    r = run_worker(fw, cd=2)
    got = rows_of(path)
    assert {i for i in got if got[i][0] == '/mnt/mmc/New/z.flac'} == want and r.repaired == len(want)


def test_a_row_stored_with_no_cue_times_or_track_is_a_whole_file(fw, path):
    """time, time_end and track NULL, as a row written without them: no CUE track, no number."""
    build(path, [(1, '/mnt/mmc/New/a.flac', 'Alpha', 'Album', 'Band', 0, 0, 5)],
          [(101, 2, '/mnt/mmc/Old/a.flac', 'Alpha', 'Album', 'Band', 0, 0, 5)])
    db = sqlite3.connect(path)
    db.execute('update playlist set time=null,time_end=null,track=null')
    db.commit()
    db.close()
    Card(fw, files={'/mnt/mmc/New/a.flac': b''})
    real_sqlite(fw, path)
    assert run_worker(fw, cd=2).repaired == 1
    assert rows_of(path)[101][0] == '/mnt/mmc/New/a.flac'


def test_a_cue_track_needs_its_start_too(fw, path):
    """A CUE sheet's last track starts and has no end: the whole file, start and end 0, is another song."""
    build(path, [(1, '/mnt/mmc/W/rest.flac', 'Track 9', 'Album', 'Band', 0, 0)],
          [(101, 2, '/mnt/mmc/Old/rest.flac', 'Track 9', 'Album', 'Band', 300, 0)])
    Card(fw, files={'/mnt/mmc/W/rest.flac': b''})
    real_sqlite(fw, path)
    assert run_worker(fw, cd=2).repaired == 0


def test_a_cue_track_needs_its_end_too(fw, path):
    build(path, [(1, '/mnt/mmc/New/album.flac', 'Track 2', 'Album', 'Band', 120, 180)],
          [(101, 2, '/mnt/mmc/Old/album.flac', 'Track 2', 'Album', 'Band', 120, 190)])
    Card(fw, files={'/mnt/mmc/New/album.flac': b''})
    real_sqlite(fw, path)
    assert run_worker(fw, cd=2).repaired == 0


def test_every_page_of_a_long_playlist_and_library_is_read(fw, tmp_path):
    """Both are read 512 rows at a time, from the last id on."""
    path, n = tmp_path / 'database.db', 1300
    songs = [(3 * i + 1, f'/mnt/mmc/New/{i}.mp3', f'Song {i}', 'Album', 'Band', 0, 0) for i in range(n)]
    build(path, songs, [(3 * i + 101, 2, f'/mnt/mmc/Old/{i}.mp3', f'Song {i}', 'Album', 'Band', 0, 0) for i in range(n)])
    Card(fw, files={s[1]: b'' for s in songs})
    _, sqls = real_sqlite(fw, path)
    assert run_worker(fw, cd=2).repaired == n
    assert sum(s.startswith(b'select id,fileurl') for s in sqls) == 6
    assert all(got[0] == f'/mnt/mmc/New/{(i - 101) // 3}.mp3' for i, got in rows_of(path).items())


def test_a_page_of_songs_of_one_name_is_queued_once_a_row(fw, path):
    """Not once a missing row: 999 of them and a page of 512 would be half a million paths held."""
    songs = [(i + 1, f'/mnt/mmc/New{i}/01.flac', '', '', '', 0, 0) for i in range(600)]
    build(path, songs, [(101 + i, 2, f'/mnt/mmc/Old{i}/01.flac', '', '', '', 0, 0) for i in range(999)])
    looks, card = [], Card(fw, files={s[1]: b'' for s in songs})

    def look(p, *_):
        looks.append(card.name(p))
        return card.access(p)
    fw.mock('fw_access', look)
    real_sqlite(fw, path)
    r = run_worker(fw, cd=2)
    assert (r.missing, r.repaired) == (999, 0)  # two songs or more could be each row's
    assert len(looks) == 999 + 600


@pytest.mark.parametrize('at', [b'select id,fileurl', b'begin immediate'])
def test_a_song_added_to_the_playlist_meanwhile_gets_no_second_copy(fw, tmp_path, at):
    """Between the count and the read, so past the rows the count made room for, or once the read is done."""
    path, added = tmp_path / 'database.db', []
    build(path)
    Card(fw, files={p: b'' for p in CARD})

    def add(sql):
        if added or not sql.startswith(at):
            return
        added.append(1)
        db = sqlite3.connect(path)
        db.executemany('insert into playlist(id,fileurl,name,cd_num,time,time_end) values(?,?,?,?,?,?)', [
            (301, '/mnt/mmc/NEW/a.flac', 'Alpha', 2, 0, 0),        # row 101's song, by a card's other case
            (302, '/mnt/mmc/Y/b.flac', 'Beta', 3, 0, 0),           # row 102's, but another playlist's
            (303, '/mnt/mmc/Z/album.flac', 'Track 1', 2, 0, 180),   # row 106's file, other tracks of it
            (304, '/mnt/mmc/Z/album.flac', 'Track 3', 2, 120, 190)])
        db.commit()
        db.close()
    real_sqlite(fw, path, add)
    assert run_worker(fw, cd=2).repaired == 3
    got = rows_of(path)
    assert got[101][0] == '/mnt/mmc/Old/a.flac' and got[102][0] == '/mnt/mmc/Y/b.flac'
    assert got[106][0] == '/mnt/mmc/Z/album.flac'


def test_two_rows_of_one_song_take_it_once(fw, path):
    """The first row takes it; the second would be a copy, and stays."""
    build(path, [(1, '/mnt/mmc/New/a.flac', 'Alpha', 'Album', 'Band', 0, 0)],
          [(101, 2, '/mnt/mmc/Old/a.flac', 'Alpha', 'Album', 'Band', 0, 0),
           (102, 2, '/mnt/mmc/Older/a.flac', 'Alpha', 'Album', 'Band', 0, 0),
           (103, 2, '/mnt/mmc/R/d.flac', 'Delta', 'Album', 'Band', 0, 0)])
    Card(fw, files={'/mnt/mmc/New/a.flac': b'', '/mnt/mmc/R/d.flac': b''})
    real_sqlite(fw, path)
    assert run_worker(fw, cd=2).repaired == 1
    got = rows_of(path)
    assert got[101][0] == '/mnt/mmc/New/a.flac' and got[102][0] == '/mnt/mmc/Older/a.flac'


# a live album's file, moved to New/, and its CUE sheet's first and last tracks
LIVE = [(1, '/mnt/mmc/New/live.flac', 'Intro', 'Live', 'Band', 0, 120),
        (2, '/mnt/mmc/New/live.flac', 'Outro', 'Live', 'Band', 300, 0)]


def test_the_whole_file_in_the_playlist_is_no_copy_of_its_tracks(fw, path):
    """The file whole starts as its first track does and ends as its last: a copy is its path and both times."""
    build(path, LIVE, [(101, 2, '/mnt/mmc/Old/live.flac', 'Intro', 'Live', 'Band', 0, 120),
                       (102, 2, '/mnt/mmc/Old/live.flac', 'Outro', 'Live', 'Band', 300, 0),
                       (103, 2, '/mnt/mmc/New/live.flac', 'Live', 'Live', 'Band', 0, 0)])
    Card(fw, files={'/mnt/mmc/New/live.flac': b''})
    real_sqlite(fw, path)
    assert run_worker(fw, cd=2).repaired == 2


@pytest.mark.parametrize('moved', [101, 102])
def test_a_track_moved_where_its_whole_file_was_is_not_written_over(fw, path, moved):
    """A reorder swaps a track's row with the whole file's, of the same path and start or end: another song."""
    build(path, LIVE, [(101, 2, '/mnt/mmc/Old/live.flac', 'Intro', 'Live', 'Band', 0, 120),
                       (102, 2, '/mnt/mmc/Old/live.flac', 'Outro', 'Live', 'Band', 300, 0),
                       (103, 2, '/mnt/mmc/Old/live.flac', 'Live', 'Live', 'Band', 0, 0)])
    Card(fw, files={'/mnt/mmc/New/live.flac': b''})

    def swap(sql):
        if sql == b'begin immediate':
            db = sqlite3.connect(path)
            for old, new in ((moved, 9), (103, moved), (9, 103)):
                db.execute('update playlist set id=? where id=?', (new, old))
            db.commit()
            db.close()
    real_sqlite(fw, path, swap)
    assert run_worker(fw, cd=2).repaired == 1  # the other track
    assert rows_of(path)[moved][:2] == ('/mnt/mmc/Old/live.flac', 'Live')


def test_a_usb_song_in_the_library_or_a_row_with_no_path_stops_nothing(fw, path):
    build(path, SONGS + [(14, '/usb/z.flac', 'Zulu', 'Album', 'Band', 0, 0)])
    db = sqlite3.connect(path)
    db.executemany('insert into playlist(id,fileurl,cd_num) values(?,?,2)', [(113, ''), (114, None)])
    db.commit()
    db.close()
    Card(fw, files={p: b'' for p in CARD})
    real_sqlite(fw, path)
    r = run_worker(fw, cd=2)
    assert (r.failed, r.missing, r.repaired) == (0, 10, 4)


def test_an_empty_playlist_has_no_missing_songs_and_reads_no_library(fw, path):
    build(path, rows=[(201, 3, '/mnt/mmc/Old/a.flac', 'Alpha', 'Album', 'Band', 0, 0)])
    Card(fw, files={p: b'' for p in CARD})
    _, sqls = real_sqlite(fw, path)
    r = run_worker(fw, cd=2)
    assert (r.done, r.failed, r.missing) == (1, 0, 0) and not any(b'songtable' in s for s in sqls)


def test_only_a_missing_rows_twins_are_looked_for(fw, path):
    """Not a song no missing row has the tags or the file name of, nor one only a row still there has."""
    build(path, SONGS + [(14, '/mnt/mmc/U/z.flac', 'Zulu', 'Album', 'Band', 0, 0),
                         (15, '/mnt/mmc/U/y.flac', 'Yankee', 'Album', 'Band', 0, 0)],
          ROWS + [(113, 2, '/mnt/mmc/U/z.flac', 'Zulu', 'Album', 'Band', 0, 0)])
    card = Card(fw, files={p: b'' for p in (*CARD, '/mnt/mmc/U/z.flac', '/mnt/mmc/U/y.flac')})
    looks = []

    def look(p, *_):
        looks.append(card.name(p))
        return card.access(p)
    fw.mock('fw_access', look)
    real_sqlite(fw, path)
    assert run_worker(fw, cd=2).repaired == 4
    assert looks.count('/mnt/mmc/U/z.flac') == 1 and '/mnt/mmc/U/y.flac' not in looks


def test_an_error_at_a_row_saves_none_and_says_so(fw, path):
    build(path)
    db = sqlite3.connect(path)
    db.execute("create trigger t before update on playlist when old.id=102 begin select raise(abort, 'no'); end")
    db.commit()
    db.close()
    before = rows_of(path)
    Card(fw, files={p: b'' for p in CARD})
    real_sqlite(fw, path)
    r = run_worker(fw, cd=2)
    assert (r.failed, r.repaired) == (1, 0) and rows_of(path) == before  # 101's, done before it, too


@pytest.mark.parametrize('cancel, written, repaired, failed, said', [
    (0, 0, 1, 0, 1), (0, 1, 1, 0, 1),  # what was saved is counted, though the library was written since
    (0, 0, 0, 0, 1), (0, 1, 0, 0, 0),  # nothing saved, and the library's write stopped it
    (0, 0, 0, 1, 1), (0, 1, 0, 1, 1),  # a failed save, whether the library was written or not
    (1, 0, 1, 0, 0), (1, 0, 0, 1, 0)])  # the page closed
def test_what_was_saved_is_said_while_the_page_is_open(fw, cancel, written, repaired, failed, said):
    r, toasts = fw.var('playlist_repair__rp', Repair), []
    fw.mock('navigator_to_with_context', lambda page, info, *_: toasts.append(C.string_at(info + 8)))
    r.done, r.running, r.cancel, r.missing, r.repaired, r.failed = 1, 1, cancel, 2, repaired, failed
    r.gen = fw.var('library_gen', C.c_uint).value + written
    assert fw.fn('playlist_repair__rp_poll', C.c_int, C.c_void_p)(None) == 0
    assert len(toasts) == said and r.running == 0


def test_a_song_off_the_card_is_not_missing(fw, path):
    """USB's and a stream's: their files are not looked for, and no library row off the card takes a place."""
    build(path, [(1, '/usb/x.flac', 'Song', 'Album', 'Band', 0, 0)],
          [(101, 2, '/mnt/mmc/Old/x.flac', 'Song', 'Album', 'Band', 0, 0)])
    Card(fw, files={'/usb/x.flac': b''})
    real_sqlite(fw, path)
    assert run_worker(fw, cd=2).repaired == 0


def test_one_repair_runs_at_a_time_and_none_during_an_update(fw):
    Card(fw, files={'/tmp/mmc_add': b''})
    r, started, said = fw.var('playlist_repair__rp', Repair), [], []
    repair = fw.fn('repair_playlist', None, C.c_void_p, C.c_int)
    fw.mock('timer_add', lambda *_: 7)
    fw.mock('fw_pthread_create', lambda *_: started.append(1) and 0)
    fw.mock('navigator_to_with_context', lambda page, info, *_: said.append(C.string_at(info + 8)))
    repair(None, 2)
    assert started == [1] and r.running == 1
    repair(None, 3)
    assert started == [1] and r.cd == 2
    r.running = 0
    claim(O['SCAN_THREAD'])
    scan, done = C.c_int.from_address(O['SCAN_THREAD']), C.c_int.from_address(O['SCAN_DONE'])
    scan.value, done.value = 1, 0
    repair(None, 3)
    scan.value = 0
    fw.mock('fw_access', lambda *_: -1)
    repair(None, 3)
    assert started == [1] and said == [b'Updating Library', b'Storage unavailable']


def test_return_on_the_page_stops_it(fw):
    r = fw.var('playlist_repair__rp', Repair)
    gone = fw.fn('playlist_repair__rp_gone', C.c_int, C.c_void_p, C.c_void_p)
    r.owner, r.page, r.cancel = 0x50, 0x50, 0
    gone(0x60, None)  # another page
    assert (r.owner, r.page, r.cancel) == (0x50, 0x50, 0)
    gone(0x50, None)
    assert (r.owner, r.page, r.cancel) == (None, None, 1)


@pytest.mark.parametrize('missing, repaired, line', [
    (0, 0, b'No missing songs'), (1, 1, b'1 song repaired'), (2, 2, b'2 songs repaired'),
    (1, 0, b'1 song still missing'), (5, 2, b'2 songs repaired, 3 songs still missing')])
def test_the_toast_counts_what_it_did(fw, missing, repaired, line):
    r, said = fw.var('playlist_repair__rp', Repair), []
    fw.mock('navigator_to_with_context', lambda page, info, *_: said.append(C.string_at(info + 8)))
    r.missing, r.repaired, r.failed = missing, repaired, 0
    fw.fn('playlist_repair__rp_say', None)()
    assert said == [line]


def test_a_stop_before_the_read_writes_nothing(fw, path):
    build(path)
    before = rows_of(path)
    Card(fw, files={p: b'' for p in CARD})
    real_sqlite(fw, path)
    r = run_worker(fw, cd=2, cancel=1)
    assert (r.done, r.failed, r.repaired) == (1, 0, 0)
    assert rows_of(path) == before


def test_a_row_moved_while_it_works_is_not_written_over(fw, path):
    """A reorder swaps two rows' ids (ple_move): the id read for a missing song is then another song's."""
    build(path)
    Card(fw, files={p: b'' for p in CARD})
    moved = []

    def swap(sql):
        if moved or not sql.startswith((b'begin', b'update')):
            return
        moved.append(1)
        db = sqlite3.connect(path)
        for old, new in ((101, 9), (110, 101), (9, 110)):
            db.execute('update playlist set id=? where id=?', (new, old))
        db.commit()
        db.close()
    real_sqlite(fw, path, swap)
    r = run_worker(fw, cd=2)
    got = rows_of(path)
    assert moved and r.repaired == 3  # the other three
    assert got[101][0] == '/usb/x.flac' and got[110][0] == '/mnt/mmc/Old/a.flac'


def test_the_write_lock_is_taken_once_for_all_the_rows(fw, path):
    """Once a row, it was taken back before a reorder that waits for it could come in."""
    build(path)
    Card(fw, files={p: b'' for p in CARD})
    _, sqls = real_sqlite(fw, path)
    assert run_worker(fw, cd=2).repaired == 4
    assert b' '.join(s.split()[0] for s in sqls if s[:5] in (b'begin', b'updat', b'commi')) == \
        b'begin update update update update commit'


def test_a_stop_keeps_the_rows_written(fw, path):
    build(path)
    Card(fw, files={p: b'' for p in CARD})

    def stop(sql):
        if sql.startswith(b'update'):
            fw.var('playlist_repair__rp', Repair).cancel = 1
    real_sqlite(fw, path, stop)
    assert run_worker(fw, cd=2).repaired == 1
    assert rows_of(path)[101][0] == '/mnt/mmc/New/a.flac' and rows_of(path)[102][0] == '/mnt/mmc/Old/b.flac'


def test_a_library_written_since_the_read_stops_it(fw, path):
    """A scan that came and went before the write: its ids are other songs'."""
    build(path)
    before = rows_of(path)
    Card(fw, files={p: b'' for p in CARD})
    gen = fw.var('library_gen', C.c_uint)

    def scan(sql):
        gen.value += sql.startswith(b'begin')
    real_sqlite(fw, path, scan)
    r = run_worker(fw, cd=2)
    assert gen.value == 1 and (r.failed, r.repaired) == (0, 0) and rows_of(path) == before


def test_without_a_poll_or_a_worker_nothing_starts(fw):
    Card(fw, files={'/tmp/mmc_add': b''})
    r, started, removed = fw.var('playlist_repair__rp', Repair), [], []
    repair = fw.fn('repair_playlist', None, C.c_void_p, C.c_int)
    fw.mock('fw_pthread_create', lambda *_: started.append(1) or 11)
    fw.mock('timer_remove', lambda t, *_: removed.append(t) or 0)
    fw.mock('timer_add', lambda *_: 0)
    repair(None, 2)
    assert not started and (r.running, r.timer) == (0, 0)
    fw.mock('timer_add', lambda *_: 7)
    repair(None, 2)
    assert started and removed == [7] and (r.running, r.timer) == (0, 0)


@pytest.mark.parametrize('at', [b'', b'begin immediate', b'commit'])  # the library is written then too
def test_a_commit_that_fails_saves_nothing_and_says_so(fw, tmp_path, at):
    path, gen = tmp_path / 'database.db', fw.var('library_gen', C.c_uint)
    build(path)
    before = rows_of(path)
    Card(fw, files={p: b'' for p in CARD})
    reader = sqlite3.connect(path)
    read = reader.cursor()  # open at its first row, it keeps the commit out past the busy timeout

    def busy(sql):
        if sql == b'commit':
            read.execute('select id from playlist').fetchone()
        gen.value += sql == at
    real_sqlite(fw, path, busy)
    r = run_worker(fw, cd=2)
    reader.close()
    assert (r.failed, r.repaired) == (1, 0) and rows_of(path) == before
    assert not fw.var('playlist_art__pl_changed', C.c_int).value


LIBRARY_PAGE = b'select id,fileurl,name,album,songer,time,time_end,track from songtable'  # a page of the library


class TestNoRoom(faults.NoRoom):
    def repair(self, fw, tmp_path, each=None, **fault):
        """The worker over build's library and CARD with fault armed: rp, whether the rows stayed as they were, and the
        blocks it left held."""
        path = tmp_path / 'database.db'
        build(path)
        before = rows_of(path)
        Card(fw, files={p: b'' for p in CARD})
        real_sqlite(fw, path, each)
        held = faults.held(fw)
        faults.arm(fw, **fault)
        r = run_worker(fw, cd=2)
        faults.arm(fw)
        return r, rows_of(path) == before, faults.held(fw) - held

    @pytest.mark.parametrize('fault', [
        dict(strdup_of=b'/mnt/mmc/Old/d.flac'),  # a playlist row's path, the fourth
        dict(realloc=1),                         # the library's matches
        dict(strdup_of=b'/mnt/mmc/Q/c2.flac'),   # a library song's path: row 103's second twin
    ])
    def test_no_room_saves_nothing_and_says_so(self, fw, tmp_path, fault):
        r, kept, held = self.repair(fw, tmp_path, **fault)
        assert faults.failed(fw) >= 1
        assert (r.done, r.failed, r.repaired) == (1, 1, 0) and kept and held == 0

    def test_a_whole_repair_holds_nothing_and_closes_its_connection(self, fw, tmp_path):
        r, _, held = self.repair(fw, tmp_path)
        assert (r.done, r.failed, r.repaired) == (1, 0, 4) and held == 0
        assert len(fw.calls('sqlite3_open')) == len(fw.calls('sqlite3_close')) == 1

    def test_a_rows_path_is_let_go_once_its_file_is_looked_for(self, fw, tmp_path):
        """As the library is read, the rows and their table are held, and no row's path."""
        start, at = faults.held(fw), []
        self.repair(fw, tmp_path, lambda sql: sql.startswith(LIBRARY_PAGE) and at.append(faults.held(fw) - start))
        assert at == [2]


@pytest.mark.parametrize('at, code', [
    (b'select count(*) from playlist', 10),  # SQLITE_IOERR as the rows are counted
    (b'begin immediate', 5),  # SQLITE_BUSY: a writer kept the lock past the wait
    (b'select fileurl,time,time_end from playlist where id=102', 10),  # SQLITE_IOERR at the second row's look
])
def test_a_statement_that_fails_saves_nothing_and_says_so(fw, path, at, code):
    build(path)
    before = rows_of(path)
    Card(fw, files={p: b'' for p in CARD})
    lib, _ = real_sqlite(fw, path)
    fw.mock('sqlite3_exec', lambda db, sql, cb, ctx, err, *_:
            code if C.string_at(sql).startswith(at) else lib.sqlite3_exec(db, sql, cb, ctx, err))
    r = run_worker(fw, cd=2)
    assert (r.done, r.failed, r.repaired) == (1, 1, 0) and rows_of(path) == before


def test_a_stop_while_the_files_are_looked_for_looks_no_further(fw, path):
    build(path)
    before = rows_of(path)
    card = Card(fw)
    r, looked = fw.var('playlist_repair__rp', Repair), []

    def look(p, *_):
        looked.append(card.name(p))
        r.cancel = 1  # Return, as the first file is looked for
        return card.access(p)
    fw.mock('fw_access', look)
    real_sqlite(fw, path)
    run_worker(fw, cd=2)
    assert looked == ['/mnt/mmc/Old/a.flac'] and rows_of(path) == before and (r.failed, r.repaired) == (0, 0)


def test_a_stop_as_the_library_is_read_looks_for_no_twin_and_begins_no_write(fw, path):
    build(path)
    card = Card(fw)
    r, looked = fw.var('playlist_repair__rp', Repair), []
    fw.mock('fw_access', lambda p, *_: looked.append(card.name(p)) or card.access(p))
    _, sqls = real_sqlite(fw, path, lambda sql: sql.startswith(LIBRARY_PAGE) and setattr(r, 'cancel', 1))
    run_worker(fw, cd=2)
    assert looked == [row[2] for row in ROWS if row[1] == 2 and row[2].startswith('/mnt/mmc/')]  # the rows' own
    assert (r.failed, r.repaired) == (0, 0) and not any(s.startswith(b'begin') for s in sqls)


def test_the_poll_goes_on_until_the_worker_is_done(fw):
    r = fw.var('playlist_repair__rp', Repair)
    r.done, r.running, r.timer = 0, 1, 7
    assert fw.fn('playlist_repair__rp_poll', C.c_int, C.c_void_p)(None) == 8  # RET_REPEAT: no timer to make
    assert r.running == 1 and not fw.calls('timer_add')


PAGE, TITLE = 0x5100, 0x5200  # the Playlists list and its title label
PAGE_NAME = C.create_string_buffer(b'playlist_page')
THREAD = C.CFUNCTYPE(C.c_void_p, C.c_void_p)


class Run:
    """Repair Playlist from the Playlists list's hold, on a card with CARD's files and the library at path: the thread
    it starts runs when the test says, then the poll."""
    def __init__(self, fw, path):
        self.fw, self.threads, self.said = fw, [], []
        Card(fw, files={**{p: b'' for p in CARD}, '/tmp/mmc_add': b''})
        _, self.sql = real_sqlite(fw, path)
        fw.mock('timer_add', lambda *_: 7)
        fw.mock('fw_pthread_create', lambda t, attr, fn, arg, *_: self.threads.append(fn) or 0)
        fw.mock('navigator_to_with_context', lambda w, info, *_: self.said.append(C.string_at(info + 8)))
        fw.mock('widget_get_prop_str', lambda w, name, default, *_:
                C.addressof(PAGE_NAME) if w == PAGE and C.string_at(name) == b'name' else default)
        fw.mock('widget_lookup', lambda w, name, *_:
                TITLE if w == PAGE and C.string_at(name) == b'scrlabel_title' else 0)
        self.rp = fw.var('playlist_repair__rp', Repair)

    def start(self, cd=2):
        self.fw.fn('repair_playlist', None, C.c_void_p, C.c_int)(PAGE, cd)

    def work(self):
        assert self.threads, 'no worker started'
        THREAD(self.threads[0])(None)

    def poll(self):
        return self.fw.fn('playlist_repair__rp_poll', C.c_int, C.c_void_p)(None)

    def titles(self):
        """The title label's texts, in order; stock's own as 'tr:' and its key."""
        return [('tr:' if n == 'widget_set_tr_text' else '') + C.string_at(a[1]).decode() for n, a in self.fw.calls()
                if n in ('widget_set_text_utf8', 'widget_set_tr_text') and a[0] == TITLE]

    def close_page(self):
        """Return: the page's EVT_DESTROY handlers run."""
        heard = [(a[2], a[3]) for _, a in self.fw.calls('widget_on') if a[0] == PAGE and a[1] == O['EVT_DESTROY']]
        assert heard, 'nothing hears the page close'
        for fn, ctx in heard:
            C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, None)


def test_a_repair_after_update_library_repairs(fw, path):
    """Update Library first, as the changelog says: a library written before the repair starts doesn't stop it."""
    build(path)
    fw.var('library_gen', C.c_uint).value += 3
    run = Run(fw, path)
    run.start()
    run.work()
    assert run.poll() == 0 and run.said == [b'4 songs repaired, 6 songs still missing']
    assert rows_of(path)[101][0] == '/mnt/mmc/New/a.flac'


def test_playlist_repair_can_retry_on_the_same_page_after_a_busy_commit(fw, path):
    build(path)
    before = rows_of(path)
    run = Run(fw, path)
    reader = sqlite3.connect(path)
    try:
        # A read transaction allows BEGIN IMMEDIATE and the updates, but blocks COMMIT.
        reader.execute('begin')
        reader.execute('select id from playlist').fetchall()
        run.start()
        run.work()
        assert run.sql[-2:] == [b'commit', b'rollback']
        assert run.poll() == 0 and run.said == [b'Could not save playlist']
        assert rows_of(path) == before and run.rp.repaired == 0
        assert not fw.var('playlist_art__pl_changed', C.c_int).value
        assert len(run.threads) == 1
    finally:
        reader.close()

    run.threads.clear()
    run.start()
    assert run.rp.running
    run.work()
    assert run.sql[-1] == b'commit'
    assert run.poll() == 0 and run.said == [b'Could not save playlist', b'4 songs repaired, 6 songs still missing']
    after = rows_of(path)
    assert after.keys() == before.keys()
    assert {i: row[0] for i, row in after.items() if row != before[i]} == {
        101: '/mnt/mmc/New/a.flac', 102: '/mnt/mmc/Y/b.flac', 106: '/mnt/mmc/Z/album.flac', 107: '/mnt/mmc/S/OLD/f.flac'}
    assert after[106][3:5] == (120, 180)
    assert run.threads[1:] == [C.cast(fw.lib.playlist_art__pl_worker, C.c_void_p).value]


def test_the_playlists_title_reads_working_until_it_is_done(fw, path):
    build(path)
    run = Run(fw, path)
    run.start()
    run.work()
    assert run.titles() == ['Working…']
    run.poll()
    assert run.titles() == ['Working…', 'tr:local_playlist']


def test_the_art_is_asked_again_after_a_repair(fw, path):
    build(path)
    run = Run(fw, path)
    run.start()
    run.work()
    assert fw.var('playlist_art__pl_changed', C.c_int).value  # before the UI poll
    run.poll()
    assert run.threads[1:] == [C.cast(fw.lib.playlist_art__pl_worker, C.c_void_p).value]


def test_return_before_the_first_write_saves_nothing_and_says_nothing(fw, path):
    build(path)
    before = rows_of(path)
    run = Run(fw, path)
    run.start()
    run.close_page()
    run.work()
    run.poll()
    assert rows_of(path) == before and run.said == [] and run.rp.running == 0


@pytest.mark.parametrize('cd', [0, 100])
def test_the_first_and_last_user_playlists_are_repaired(fw, path, cd):
    build(path, rows=[(101, cd, '/mnt/mmc/Old/a.flac', 'Alpha', 'Album', 'Band', 0, 0)])
    run = Run(fw, path)
    run.start(cd)
    run.work()
    run.poll()
    assert run.said == [b'1 song repaired'] and rows_of(path)[101][0] == '/mnt/mmc/New/a.flac'


def test_a_repair_that_cannot_start_says_so(fw):
    Card(fw, files={'/tmp/mmc_add': b''})
    said = []
    fw.mock('navigator_to_with_context', lambda page, info, *_: said.append(C.string_at(info + 8)))
    fw.mock('timer_add', lambda *_: 7)
    fw.mock('fw_pthread_create', lambda *_: 11)  # EAGAIN: no thread to be had
    fw.fn('repair_playlist', None, C.c_void_p, C.c_int)(None, 2)
    assert said == [b'Could not save playlist'] and fw.var('playlist_repair__rp', Repair).running == 0


def test_a_failed_repair_says_so_in_place_of_the_counts(fw):
    r, said = fw.var('playlist_repair__rp', Repair), []
    fw.mock('navigator_to_with_context', lambda page, info, *_: said.append(C.string_at(info + 8)))
    r.missing, r.repaired, r.failed = 2, 0, 1
    fw.fn('playlist_repair__rp_say', None)()
    assert said == [b'Could not save playlist']


def test_the_worker_is_lowered_as_the_art_worker_is(fw, path):
    """Nice 19 and best effort's lowest I/O level, not the idle class: its write lock is one stock's writers wait on."""
    build(path)
    Card(fw, files={p: b'' for p in CARD})
    real_sqlite(fw, path)
    lowered = lambda: [(a[0], a[3]) for _, a in fw.calls('cf_syscall') if a[0] in (NR_SETPRIORITY, NR_IOPRIO_SET)]
    run_worker(fw, cd=2)
    repair = lowered()
    fw.fn('playlist_art__pl_worker', C.c_void_p, C.c_void_p)(None)
    assert repair == lowered()[len(repair):] == [(NR_SETPRIORITY, 19), (NR_IOPRIO_SET, 2 << 13 | 7)]


FAV = -1  # RP_FAV: My Fav's rows, not a playlist's
FAVS = [(1, '/mnt/mmc/Old/a.flac', 'ALPHA', 'album', 'band'),  # moved: New/a.flac
        (2, '/mnt/mmc/R/d.flac', 'Delta', 'Album', 'Band'),  # on the card
        (3, '/mnt/mmc/Old/d.flac', 'Delta', 'Album', 'Band')]  # its twin is row 2's: no second copy


def build_favs(path, favs=FAVS):
    """build's library and playlists, and stock's myfav, which has a playlist's columns."""
    build(path)
    db = sqlite3.connect(path)
    db.execute(PLAYLIST.replace('table playlist', 'table myfav'))
    db.executemany('insert into myfav(id,filename,fileurl,name,album,songer,cd_num,time_create) values(?,?,?,?,?,?,0,7)',
                   [(i, url.rsplit('/', 1)[1], url, title, album, artist) for i, url, title, album, artist in favs])
    db.commit()
    db.close()


def favs_of(path):
    db = sqlite3.connect(path)
    got = {r[0]: r[1:] for r in db.execute('select id,fileurl,name from myfav')}
    db.close()
    return got


def test_favourites_are_repaired_and_the_playlists_left(fw, path):
    build_favs(path)
    playlists = rows_of(path)
    Card(fw, files={p: b'' for p in CARD})
    real_sqlite(fw, path)
    r = run_worker(fw, cd=FAV)
    assert (r.failed, r.missing, r.repaired) == (0, 2, 1)
    assert not fw.var('playlist_art__pl_changed', C.c_int).value
    assert favs_of(path) == {1: ('/mnt/mmc/New/a.flac', 'Alpha'), 2: ('/mnt/mmc/R/d.flac', 'Delta'),
                             3: ('/mnt/mmc/Old/d.flac', 'Delta')}
    assert rows_of(path) == playlists
    favs = favs_of(path)
    r.done = r.missing = r.repaired = 0
    run_worker(fw, cd=2)  # and a playlist's repair leaves My Fav alone
    assert rows_of(path)[101][0] == '/mnt/mmc/New/a.flac' and favs_of(path) == favs


@pytest.mark.parametrize('unreadable', ['/mnt/mmc/Old/a.flac', '/mnt/mmc/Q/c2.flac'])
def test_a_card_error_cannot_turn_a_favourite_into_a_missing_song_or_two_matches_into_one(fw, path, unreadable):
    build_favs(path, [FAVS[0], (2, '/mnt/mmc/Old/c.flac', 'Gamma', 'Album', 'Band')])
    before = favs_of(path)
    card = Card(fw, files={p: b'' for p in CARD})

    def access(p, *_):
        if card.name(p) == unreadable:
            card.errno()[0] = errno.EIO
            return -1
        return card.access(p)
    fw.mock('fw_access', access)
    real_sqlite(fw, path)
    r = run_worker(fw, cd=FAV)
    assert (r.failed, r.repaired) == (1, 0) and favs_of(path) == before


def test_a_scans_end_repairs_favourites_once_it_is_over_and_says_nothing(fw, path):
    build_favs(path)
    run = Run(fw, path)
    poll = fw.fn('favourites_poll', None)
    poll()
    assert not run.threads  # no scan ended
    fw.fn('favourites_scanned', None)()
    claim(O['SCAN_THREAD'])
    scan, done = C.c_int.from_address(O['SCAN_THREAD']), C.c_int.from_address(O['SCAN_DONE'])
    scan.value, done.value = 1, 0
    poll()
    assert not run.threads  # still scanning
    scan.value = 0
    poll()
    poll()
    assert len(run.threads) == 1 and run.rp.cd == FAV and run.rp.fav_due == 0
    run.work()
    assert run.poll() == 0 and run.said == [] and run.titles() == []
    assert favs_of(path)[1][0] == '/mnt/mmc/New/a.flac'
    assert run.threads[1:] == []  # no playlist art asked for


@pytest.mark.parametrize('stop', (0, 1, 2))  # Back; /mnt/data full
def test_only_a_scan_that_was_not_stopped_repairs_favourites(fw, stop):
    """docs/internals.md: a stopped one leaves part of the library, where a favourite's twin may be missing."""
    rp = fw.var('playlist_repair__rp', Repair)
    Card(fw, {'/proc/mounts': b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'})
    fw.mock('toolsGetUserStop', lambda *_: stop)
    for scan, asks in (('coverflow_scan_all', not stop), ('coverflow_scan_folder', not stop), ('coverflow_delete_song', 0)):
        rp.fav_due = 0
        fw.fn(scan, C.c_int, C.c_void_p, C.c_void_p)(None, None)
        assert rp.fav_due == asks, scan


def test_the_silent_repair_of_favourites_stays_silent_when_it_cannot_start(fw, path):
    build_favs(path)
    run = Run(fw, path)
    fw.mock('fw_pthread_create', lambda *_: 11)
    fw.fn('favourites_scanned', None)()
    fw.fn('favourites_poll', None)()
    assert run.said == [] and not run.rp.running


def test_favourites_repaired_as_a_playlists_repair_starts_leave_the_ratings_copy_due(fw, path):
    build_favs(path)
    run = Run(fw, path)
    fw.fn('favourites_scanned', None)()
    fw.fn('favourites_poll', None)()
    run.work()  # to its end, its poll not yet run
    due = fw.var('ratings__rc_due', C.c_int)
    due.value = 0
    run.start(2)
    assert run.rp.cd == 2 and favs_of(path)[1][0] == '/mnt/mmc/New/a.flac' and due.value == 1


def test_a_playlists_repair_stops_the_favourites_and_they_go_again_after(fw, path):
    build_favs(path)
    run = Run(fw, path)
    fw.fn('favourites_scanned', None)()
    fw.fn('favourites_poll', None)()
    assert len(run.threads) == 1
    run.start(2)
    assert fw.calls('fw_pthread_join') and run.rp.cd == 2 and len(run.threads) == 2 and run.rp.fav_due == 1
    THREAD(run.threads[1])(None)
    assert run.poll() == 0 and run.said == [b'4 songs repaired, 6 songs still missing']
    fw.fn('favourites_poll', None)()  # after the playlist's art worker, My Fav's own again
    assert len(run.threads) == 4 and run.threads[3] == run.threads[0] and run.rp.cd == FAV


@pytest.mark.parametrize('scan_first', [False, True])
@pytest.mark.parametrize('write', ['coverflow_delete_song', 'coverflow_refresh_art'])
def test_favourites_go_again_after_a_write_that_leaves_the_library_whole(fw, path, write, scan_first):
    """A deleted song or Refresh Cover Flow stops the repair, which starts over; not after a scan the user stopped, which
    leaves part of the library."""
    build_favs(path)
    run, poll = Run(fw, path), fw.fn('favourites_poll', None)
    fw.fn('favourites_scanned', None)()
    poll()
    if scan_first:
        fw.mock('toolsGetUserStop', lambda *_: 1)
        fw.fn('coverflow_scan_folder', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    fw.fn(write, None, C.c_void_p, C.c_void_p)(None, None)
    THREAD(run.threads[0])(None)
    run.poll()
    assert favs_of(path)[1][0] != '/mnt/mmc/New/a.flac'  # stopped before it saved any
    poll()
    assert len(run.threads) == 1 + (not scan_first)
    for thread in run.threads[1:]:
        THREAD(thread)(None)
    assert (favs_of(path)[1][0] == '/mnt/mmc/New/a.flac') == (not scan_first)


def test_favourites_wait_for_a_playlist_s_repair_the_ui_polls_through(fw, path):
    """docs/internals.md: a repair of My Fav that Repair Playlist interrupted runs again afterwards."""
    build_favs(path)
    run, poll = Run(fw, path), fw.fn('favourites_poll', None)
    fw.fn('favourites_scanned', None)()
    poll()
    run.start(2)
    assert [a[0] for _, a in fw.calls('timer_remove')] == [7]  # the interrupted repair's
    poll(), poll()
    assert run.rp.fav_due == 1 and run.rp.cd == 2
    THREAD(run.threads[1])(None)
    run.poll()
    poll()
    assert run.rp.cd == FAV and run.rp.fav_due == 0
    THREAD(run.threads[0])(None)
    run.poll()
    assert favs_of(path)[1][0] == '/mnt/mmc/New/a.flac'


def test_a_finished_repair_of_the_favourites_is_not_ended_again(fw, path):
    build_favs(path)
    run, poll = Run(fw, path), fw.fn('favourites_poll', None)
    fw.fn('favourites_scanned', None)()
    poll()
    run.work()
    run.poll()
    joins = len(fw.calls('fw_pthread_join'))
    run.start(2)
    assert len(fw.calls('fw_pthread_join')) == joins and run.rp.fav_due == 0 and run.rp.cd == 2
