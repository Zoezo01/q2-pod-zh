"""patch/ratings.c's card copy of the ratings: the copy this Q2 writes, another Q2's copy it reads back, and the
pass that writes it."""

import ctypes as C
import random
import re
import struct

import pytest

import faults
from conftest import O, Files, Rows, fnv1a, high_halves, libc

from test_nav_loop import Clock, REC_ALBUM, REC_ALBUM_ARTIST, REC_CUE_START, REC_ID, REC_NAME, REC_PATH, REC_TYPE, define, stock_bytes  # noqa: F401 (fixture)


# The card's copy of the ratings (docs/internals.md#ratings).
RC_FILE, RC_MINE = '/mnt/mmc/.q2/data/ratings.tsv', '/mnt/data/ringnav-ratings-card'
RC_HEADER = b'#song\thearts\tpath\tcue_start\n#album\thearts\tname\talbum_artist\tfolder\n#artist\thearts\tname\n'


def rc_end(read=None):
    """The last line of a copy that names every rating its Q2 has: the mark, then the hash of the last copy that Q2
    read to its end (read), zeros with none."""
    return b'#end %08x\n' % (0 if read is None else fnv1a(read))


RC_END = rc_end()


def key_line(hearts, k, key):
    """A rating the copy names by its table k and key alone (ratings.c rc_key)."""
    return b'key\t%d\t%d\t%08x\n' % (hearts, k, key & ~7)
MOUNTED = b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'


class RcTable(C.Structure):
    _fields_ = [('words', C.c_void_p), ('bits', C.c_void_p), ('n', C.c_uint)]


class Rc(C.Structure):
    _fields_ = [('db', C.c_void_p), ('rated', RcTable * 3),
                *((k, C.c_uint) for k in 'len cap at'.split()), ('out', C.c_void_p),
                *((k, C.c_int) for k in 'table last rows oom'.split()), ('gen', C.c_uint),
                ('fav', C.c_void_p), ('favs', C.c_uint), ('pos', C.c_uint),
                ('mine', C.c_uint * 4), ('file', C.c_uint * 2), *((k, C.c_int) for k in 'dirty behind skip'.split()),
                ('got', C.c_void_p * 4), ('gots', C.c_uint * 4), *((k, C.c_int) for k in 'mark over apply changed pending'.split()),
                ('read_hash', C.c_uint)]


def record(keep, path=None, album=None, artist=None, cue=0, rid=0):
    """A library record as the copy builds one from a row: path, album, album artist, CUE start."""
    r = C.create_string_buffer(0x60)
    for off, s in ((REC_PATH, path), (REC_ALBUM, album), (REC_ALBUM_ARTIST, artist)):
        if s is not None:
            keep.append(C.create_string_buffer(s))
            struct.pack_into('<Q', r, off, C.addressof(keep[-1]))
    struct.pack_into('<i', r, REC_CUE_START, cue)
    struct.pack_into('<i', r, REC_ID, rid)
    keep.append(r)
    return r


class Library:
    """The ratings, kept by the firmware's own rate_keep, and stock's database as the copy queries it:
    myfav and songtable rows (id, fileurl, time, album, albumsonger, songer), sqlite_master knowing songtable;
    a My Fav row also keeps its name and end. on_card holds the card's files as their folders' listings
    (toolsLoadDirectory) have them, which access finds with the card's other files, lists logs each folder listed; stock's batch add puts a song's record into My
    Fav unless a row of its name, path, start and end is there (adds logs each, with the card's copy as it was then),
    and nothing while locked, as checkFavExist then finds. Stock's query of My Fav's rows by id (path_query) gives
    each as a record, and its delete takes out the row of a record's name, path, start and end (deletes logs each,
    with the adds made by then), unless kept; the pass's look for the row by its id finds it, or fails with cant_ask."""
    ROW = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_int, C.POINTER(C.c_char_p), C.POINTER(C.c_char_p))

    def __init__(self, fw, files=None):
        self.fw, self.keep = fw, []
        self.card = Files(fw, files if files is not None else {})
        self.card.files['/proc/mounts'] = MOUNTED
        self.clock = Clock(fw)
        self.myfav, self.songs, self.scanned, self.sql = [], [], True, []
        fw.mock('sqlite3_open', self.open_db)
        fw.mock('sqlite3_exec', self.exec_db)
        self.keep_fn = fw.fn('rate_keep', C.c_int, C.c_int, C.c_uint, C.c_int)
        self.listen_key = fw.fn('listen_key', C.c_uint, C.c_void_p)
        self.album_id = fw.fn('album_id', C.c_uint, C.c_void_p)
        self.poll = fw.fn('ratings_copy_poll', None)
        self.rows, self.adds, self.on_card, self.lists, self.locked = Rows(fw), [], [], [], False
        self.deletes, self.kept_rows, self.cant_ask, self.recs = [], False, False, {}
        fw.mock('stock_dbquery_trampoline', self.fav_page)
        fw.mock('deleteMusicFromFav', self.unfav)
        fw.mock('_create_vector', lambda *_: 0x7e)  # the add's own selection
        fw.mock('batch_add_file', self.add)
        fw.mock('checkFavExist', lambda r, *_: int(self.fav(r) in [f[1:3] + f[6:] for f in self.myfav]))
        fw.mock('toolsLoadDirectory', self.listing)
        fw.mock('fw_access', lambda path, *_: C.string_at(path) not in
                [self.fav(r)[0] for _, r in self.on_card] + [f.encode() for f in self.card.files])
        fw.mock('tk_str_start_with', lambda s, prefix, *_: C.string_at(s).startswith(C.string_at(prefix)))

    @staticmethod
    def fav(r):
        """A record's (path, start, name, end), as checkFavExist matches it."""
        path, name = (C.c_uint64.from_address(r + off).value for off in (REC_PATH, REC_NAME))
        start, end = struct.unpack_from('<ii', C.string_at(r + REC_CUE_START, 8))
        return (path and C.string_at(path), b'%d' % start, name and C.string_at(name), end)

    def add(self, cls, into, songs, select, dest, *_):
        """Stock's add (0x50331c): a song (type 8) alone, and not one already there (checkFavExist)."""
        self.adds.append((cls, into, select & 0xffffffff, dest, self.copy()))
        for r in self.rows[songs]:
            path, cue, name, end = self.fav(r)
            if C.c_int.from_address(r + REC_TYPE).value == 8 and not self.locked and \
                    (path, cue, name, end) not in [f[1:3] + f[6:] for f in self.myfav]:
                self.song(path, cue=int(cue), table=self.myfav, name=name, end=end)
        return 0

    def fav_page(self, db, sql, row, sort, *_):
        q = C.string_at(sql).decode()
        self.sql.append(q)
        last, limit = int(q.split('id>')[1].split()[0]), int(q.split('limit ')[1])
        into = self.fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value
        rows = [f for f in self.myfav if int(f[0]) > last][:limit]
        for f in rows:
            if f not in self.recs:
                self.recs[f] = self.file(f[1], f[6], int(f[2]), f[7], rid=int(f[0]), listed=False)
            self.rows.push(into, self.recs[f])
        return len(rows)

    def unfav(self, r, *_):
        self.deletes.append((self.fav(r), len(self.adds)))
        if not self.kept_rows:
            self.myfav[:] = [f for f in self.myfav if f[1:3] + f[6:] != self.fav(r)]
        return 1

    NAMES, PATHS, paths, used = 0, high_halves(0x40), {}, 0

    def file(self, path, name=None, cue=0, end=0, kind=8, rid=0, listed=True):
        """A file on the card, as its folder's listing has it: a CUE track with its own title, start and end. Stock's
        record holds 4-byte pointers a word apart and P() reads 8 here, so REC_NAME's high half is REC_PATH's low
        half: as test_addon_stream.py's Songs, each name goes below 4 GB and each path on a page of its own at a multiple of
        4 GB (conftest.high_halves), kept for the session."""
        lib = Library
        lib.NAMES = lib.NAMES or libc.mmap(0, 0x10000, 3, 0x62, -1, 0)  # MAP_PRIVATE | MAP_ANONYMOUS | MAP_32BIT
        if path not in lib.paths:
            lib.paths[path] = lib.PATHS[len(lib.paths)] << 32
            assert libc.mmap(lib.paths[path], 0x1000, 3, 0x100022, -1, 0) == lib.paths[path]  # MAP_FIXED_NOREPLACE
            C.memmove(lib.paths[path], path + b'\0', len(path) + 1)
        name, at = (name or path.rsplit(b'/', 1)[1]) + b'\0', lib.NAMES + lib.used
        assert at + len(name) < lib.NAMES + 0x10000
        C.memmove(at, name, len(name))
        lib.used += len(name)
        r = C.create_string_buffer(0x60)
        struct.pack_into('<QI', r, REC_NAME, at, lib.paths[path] >> 32)  # the name; the path's high half
        struct.pack_into('<i', r, REC_TYPE, kind)
        struct.pack_into('<ii', r, REC_CUE_START, cue, end)
        struct.pack_into('<i', r, REC_ID, rid)
        self.keep.append(r)
        if listed:
            self.on_card.append((path.rsplit(b'/', 1)[0], C.addressof(r)))
        return C.addressof(r)

    def listing(self, folder, *_):
        folder, into = C.string_at(folder), self.fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value
        self.lists.append(folder)
        for r in [r for f, r in self.on_card if f == folder]:
            self.rows.push(into, r)
        return len(self.rows[into])

    def open_db(self, path, out, *_):
        C.c_void_p.from_address(out).value = 0x5150
        return 0

    def exec_db(self, db, sql, row, ctx, err, *_):
        q = C.string_at(sql).decode()
        self.sql.append(q)
        if q.startswith('PRAGMA'):
            return 0
        if 'sqlite_master' in q:
            rows = [(b'1',)] if self.scanned else []
        elif ' id=' in q:  # the look after a delete
            if self.cant_ask:
                return 1
            rows = [(b'1',)] * (q.split('id=')[1].encode() in [f[0] for f in self.myfav])
        else:
            last, limit = int(q.split('id>')[1].split()[0]), int(q.split('limit ')[1])
            table = self.myfav if ' from myfav ' in q else self.songs
            rows = [r[:6] for r in table if int(r[0]) > last][:limit]
        call = self.ROW(row)
        for r in rows:
            values = (C.c_char_p * len(r))(*r)
            if call(ctx, len(r), values, None):
                return 4  # SQLITE_ABORT
        return 0

    def song(self, path, album=b'', artist=b'', cue=0, table=None, songer=b'', name=None, end=0):
        table = self.songs if table is None else table
        table.append((b'%d' % (max([int(r[0]) for r in table], default=0) + 1), path, b'%d' % cue, album, artist, songer, name or path.rsplit(b'/', 1)[1], end))

    def rate(self, path, hearts, cue=0):
        assert self.keep_fn(0, self.listen_key(record(self.keep, path, cue=cue)), hearts) == 1

    def kept(self, k, key):
        return self.fw.fn('rate_kept', C.c_int, C.c_int, C.c_uint)(k, key)

    def words(self, k):
        """Table k's kept words, as its file has them."""
        name = ('/mnt/data/ringnav-ratings', '/mnt/data/ringnav-album-ratings', '/mnt/data/ringnav-artist-ratings')[k]
        return {w for w, in struct.iter_unpack('<I', self.card.files.get(name, b''))} - {0}

    def saves(self, since=0):
        """The /mnt/data files written since the call count since, in order."""
        return [C.string_at(a[0]).decode() for _, a in self.fw.calls('fw_fopen')[since:]
                if C.string_at(a[1]) == b'wb' and C.string_at(a[0]).startswith(b'/mnt/data/')]

    def rate_album(self, album, artist, path, hearts):
        assert self.keep_fn(1, self.album_id(record(self.keep, path, album, artist)), hearts) == 1

    def rc(self):
        return self.fw.var('ratings__rc', Rc)

    def run(self, polls=50):
        """The UI loop's passes, a second apart, until a pass has started and ended."""
        started = False
        for _ in range(polls):
            self.clock.now += 1000
            self.poll()
            started |= bool(self.rc().db)
            if started and not self.rc().db:
                return True
        return False

    def copy(self):
        return self.card.files.get(RC_FILE)


def test_the_song_filter_keeps_colliding_ratings_across_favourites_and_pages(fw, st):
    """All three share a filter bit. The favourite takes only its own rating. A miss using
    that bit takes nothing, and the last song is still found after a page of misses."""
    lib = Library(fw)
    fav, miss, last = (b'/mnt/mmc/%d.flac' % i for i in (450, 908, 3000))
    keys = [lib.listen_key(record(lib.keep, path)) >> 3 for path in (fav, miss, last)]
    assert len(set(keys)) == 3 and len({key & 32767 for key in keys}) == 1
    lib.rate(fav, 2)
    lib.rate(last, 4)
    lib.song(fav, table=lib.myfav)
    lib.song(miss)
    for i in range(64):
        lib.song(b'/mnt/mmc/other%d.flac' % i)
    lib.song(last)
    assert lib.run()
    assert lib.copy() == RC_HEADER + b'song\t5\t' + fav + b'\t\nsong\t4\t' + last + b'\t\n' + RC_END
    assert all(not t.bits and not t.words for t in lib.rc().rated)


@pytest.mark.parametrize('k', [0, 1, 2], ids=['song', 'album', 'artist'])
def test_rating_filter_checks_the_bit_and_falls_back_to_the_scan_without_memory(fw, st, k):
    """A clear bit skips the scan. Without the optional bitset the same table still works."""
    lib = Library(fw)
    key = lib.listen_key(record(lib.keep, b'/mnt/mmc/14113.flac'))  # the high bit of the last word
    assert lib.keep_fn(k, key, 3) == 1
    fw.fn('ratings__rc_begin', None)()
    table = lib.rc().rated[k]
    assert all(not t.bits and not t.words for i, t in enumerate(lib.rc().rated) if i != k)
    take = fw.fn('ratings__rc_take', C.c_int, C.c_int, C.c_uint)
    assert table.bits and table.n == 1
    bits = (C.c_uint * 1024).from_address(table.bits)
    bit = key >> 3 & 32767
    assert bit == 32767
    assert sum(w.bit_count() for w in bits) == 1 and bits[bit // 32] == 1 << (bit % 32)
    assert take(k, key ^ (1 << 18)) == 0 and table.n == 1  # different key sharing this bit
    bits[bit // 32] = 0
    assert take(k, key) == 0 and table.n == 1
    saved, table.bits = table.bits, None
    assert take(k, key) == 3 and table.n == 0
    table.bits = saved
    fw.fn('ratings__rc_end', None)()


def test_a_sparse_ratings_copy_keeps_the_last_valid_slot_in_order(fw):
    words = [0] * O['RATE_SLOTS']
    words[1], words[2], words[-1] = 0x101, 0x205, 0x304  # five hearts belong to My Fav
    lib = Library(fw, {'/mnt/data/ringnav-ratings': struct.pack(f'<{len(words)}I', *words)})
    assert lib.run()
    assert lib.copy() == RC_HEADER + key_line(1, 0, 0x100) + key_line(4, 0, 0x300) + RC_END


def test_my_fav_can_finish_the_copy_without_opening_the_library(fw, st):
    lib = Library(fw)
    lib.rate(b'/mnt/mmc/f.flac', 2)
    lib.song(b'/mnt/mmc/f.flac', table=lib.myfav)
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t5\t/mnt/mmc/f.flac\t\n' + RC_END
    assert not any('songtable' in q for q in lib.sql)


def test_the_card_copy_names_each_rated_song_and_album(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/Fav/f.flac', table=lib.myfav)
    lib.song(b'/mnt/mmc/A/1.flac', b'Album', b'Artist')
    lib.song(b'/mnt/mmc/A/2.flac', b'Album', b'Artist')
    lib.song(b'/mnt/mmc/B/3.flac', b'Other', b'Band')
    lib.rate(b'/mnt/mmc/A/2.flac', 3)
    lib.rate_album(b'Album', b'Artist', b'/mnt/mmc/A/1.flac', 4)
    assert lib.run()
    assert lib.copy() == RC_HEADER + (b'song\t5\t/mnt/mmc/Fav/f.flac\t\n'  # My Fav: 5 hearts
                                      b'album\t4\tAlbum\tArtist\t\n'        # the album, at its first song
                                      b'song\t3\t/mnt/mmc/A/2.flac\t\n' + RC_END)


def test_the_card_copy_names_each_rated_artist_once_by_either_tag(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/A/1.flac', b'Album', b'Paul McCartney', songer=b'Wings')
    lib.song(b'/mnt/mmc/A/2.flac', b'Album', b'Paul McCartney', songer=b'WINGS')
    lib.song(b'/mnt/mmc/B/1.flac', b'Other', b'', songer=b'Queen')
    artist_id = fw.fn('artist_id', C.c_uint, C.c_char_p)
    for name, hearts in ((b'wings', 5), (b'Paul McCartney', 2), (b'Nobody', 1)):  # Nobody: not in the library
        assert lib.keep_fn(2, artist_id(name), hearts) == 1
    assert lib.run()
    # Nobody isn't in the library: named by its key, so the copy is still whole
    assert lib.copy() == RC_HEADER + b'artist\t5\tWings\nartist\t2\tPaul McCartney\n' + key_line(1, 2, artist_id(b'Nobody')) + RC_END


@pytest.mark.parametrize('name', [b'Ban\td', b'Ban\nd', b'Ban\rd'])
def test_an_artist_whose_name_would_break_a_line_keeps_its_hearts_over_the_card(fw, st, name):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac', songer=name)
    key = fw.fn('artist_id', C.c_uint, C.c_char_p)(name)
    assert lib.keep_fn(2, key, 4) == 1
    assert lib.run() and lib.copy() == RC_HEADER + key_line(4, 2, key) + RC_END
    lib.keep_fn(2, key, 0)  # a reset, the card left in
    del lib.card.files[RC_MINE]
    fw.fn('ratings_copy_due', None)()
    assert lib.kept(2, key) == 0 and RC_FILE in lib.card.files
    assert lib.run() and lib.kept(2, key) == 4


def test_a_cue_track_keeps_its_start(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/live.flac', cue=0)
    lib.song(b'/mnt/mmc/live.flac', cue=245)
    lib.rate(b'/mnt/mmc/live.flac', 2, cue=245)
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t2\t/mnt/mmc/live.flac\t245\n' + RC_END


def test_an_album_without_its_artist_is_named_by_its_folder(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/Disc Set/CD2/t.flac', b'Set', b'')
    lib.rate_album(b'Set', b'', b'/mnt/mmc/Disc Set/CD2/t.flac', 5)
    assert lib.run() and lib.copy() == RC_HEADER + b'album\t5\tSet\t\t/mnt/mmc/Disc Set\n' + RC_END  # disc folders as one


def test_an_album_with_no_name_is_named_by_its_folder_and_reads_back(fw, st):
    lib = Library(fw)
    path = b'/mnt/mmc/Loose/a.flac'
    lib.song(path, b'', b'Band')
    lib.rate_album(b'', b'Band', path, 5)
    key = lib.album_id(record(lib.keep, path, b'', b'Band'))
    assert lib.run() and lib.copy() == RC_HEADER + b'album\t5\t\tBand\t/mnt/mmc/Loose\n' + RC_END
    lib.keep_fn(1, key, 0)  # a reset, the card left in
    del lib.card.files[RC_MINE]
    fw.fn('ratings_copy_due', None)()
    assert lib.kept(1, key) == 0
    assert lib.run() and lib.kept(1, key) == 5


def test_the_unknown_album_card_is_one_album(fw, st):
    lib = Library(fw)
    assert lib.keep_fn(1, lib.album_id(record(lib.keep, rid=-1)), 2) == 1
    lib.song(b'/mnt/mmc/x.flac')
    assert lib.run() and lib.copy() == RC_HEADER + b'album\t2\tUnknown Album\t\t\n' + RC_END


def test_a_name_with_a_tab_or_a_line_break_is_named_by_its_key(fw, st):
    """Written as spaces, it would read back under another key (scrobble_tag): its table and key say it whole."""
    lib = Library(fw)
    path = b'/mnt/mmc/a\tb\nc.flac'
    lib.song(path, b'X\tY', b'Z\r')
    lib.rate(path, 1)
    lib.rate_album(b'X\tY', b'Z\r', path, 3)
    assert lib.run()
    song, album = lib.listen_key(record(lib.keep, path)), lib.album_id(record(lib.keep, path, b'X\tY', b'Z\r'))
    assert lib.copy() == RC_HEADER + key_line(1, 0, song) + key_line(3, 1, album) + RC_END


@pytest.mark.parametrize('album, artist', [(b'X\tY', b'Z'), (b'X', b'Y\nZ')], ids=['album', 'album artist'])
def test_an_album_with_one_tag_that_would_break_a_line_is_named_by_its_key(fw, st, album, artist):
    lib = Library(fw)
    path = b'/mnt/mmc/a.flac'
    lib.song(path, album, artist)
    lib.rate_album(album, artist, path, 3)
    key = lib.album_id(record(lib.keep, path, album, artist))
    assert lib.run() and lib.copy() == RC_HEADER + key_line(3, 1, key) + RC_END


def test_a_rating_whose_song_left_the_library_is_named_by_its_key(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/here.flac')
    lib.rate(b'/mnt/mmc/here.flac', 4)
    lib.rate(b'/mnt/mmc/gone.flac', 2)
    gone = lib.listen_key(record(lib.keep, b'/mnt/mmc/gone.flac'))
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t4\t/mnt/mmc/here.flac\t\n' + key_line(2, 0, gone) + RC_END


def test_before_the_first_scan_my_fav_alone(fw, st):
    lib = Library(fw)
    lib.scanned = False
    lib.song(b'/mnt/mmc/f.flac', table=lib.myfav)
    lib.rate(b'/mnt/mmc/r.flac', 3)
    r = lib.listen_key(record(lib.keep, b'/mnt/mmc/r.flac'))
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t5\t/mnt/mmc/f.flac\t\n' + key_line(3, 0, r) + RC_END
    assert not [q for q in lib.sql if 'from songtable where' in q]


def test_pages_of_64_rows_walk_the_whole_library(fw, st):
    lib = Library(fw)
    for i in range(200):
        lib.song(b'/mnt/mmc/%03d.flac' % i)
    lib.rate(b'/mnt/mmc/199.flac', 2)
    assert lib.run()
    pages = [q for q in lib.sql if 'from songtable where' in q]
    assert [int(q.split('id>')[1].split()[0]) for q in pages] == [0, 64, 128, 192]
    assert lib.copy() == RC_HEADER + b'song\t2\t/mnt/mmc/199.flac\t\n' + RC_END


def test_the_pass_stops_paging_once_every_rating_is_found(fw, st):
    lib = Library(fw)
    for i in range(200):
        lib.song(b'/mnt/mmc/%03d.flac' % i)
    lib.rate(b'/mnt/mmc/005.flac', 2)
    assert lib.run()
    assert len([q for q in lib.sql if 'from songtable where' in q]) == 1


def test_an_unchanged_copy_is_not_written_again(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    assert lib.run()
    opened = len(fw.calls('fw_fopen'))
    fw.fn('ratings_copy_due', None)()
    assert lib.run() and not [c for c in fw.calls('fw_fopen')[opened:] if C.string_at(c[1][1]) != b'rb']


def test_a_shorter_copy_keeps_the_longer_one_as_dot_1(fw, st):
    longer = RC_HEADER + b'x\n' * 6  # lines of no kind this firmware knows: passed over
    lib = Library(fw, {RC_FILE: longer})
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    assert lib.run()
    assert lib.card.files[RC_FILE + '.1'] == longer
    assert lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + rc_end(longer)


def test_a_failed_migration_rotates_ratings_at_the_root_only(fw, st):
    path = '/mnt/mmc/.ratings.tsv'
    longer = RC_HEADER + b'x\n' * 6
    lib = Library(fw, {path: longer})
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    assert lib.run() and lib.card.files[path + '.1'] == longer
    assert lib.card.files[path] == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + rc_end(longer)
    assert RC_FILE not in lib.card.files and RC_FILE + '.1' not in lib.card.files


@pytest.mark.parametrize('live, backup', [(RC_FILE, '/mnt/mmc/.ratings.tsv.1'), ('/mnt/mmc/.ratings.tsv', RC_FILE + '.1')])
def test_a_backup_stranded_in_the_other_folder_is_not_rotated_over(fw, st, live, backup):
    shorter, longer = RC_HEADER + b'x\n' * 6, RC_HEADER + b'x\n' * 9
    lib = Library(fw, {live: shorter, backup: longer})
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    assert lib.run() and lib.card.files[live] == shorter and lib.card.files[backup] == longer
    assert live + '.1' not in lib.card.files  # no rating history lost to a second .1
    lib.card.files[live + '.1'] = lib.card.files.pop(backup)  # the next mount puts the backup beside the live copy
    assert lib.run() and lib.card.files[live + '.1'] == longer
    assert b'song\t3\t/mnt/mmc/a.flac' in lib.card.files[live]


def test_a_dot_1_with_more_lines_still_is_kept(fw, st):
    longest, longer = RC_HEADER + b'x\n' * 9, RC_HEADER + b'x\n' * 3
    lib = Library(fw, {RC_FILE: longer, RC_FILE + '.1': longest})
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    assert lib.run() and lib.card.files[RC_FILE + '.1'] == longest
    assert lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + rc_end(longer)


def test_a_longer_copy_replaces_without_a_dot_1(fw, st):
    lib = Library(fw, {RC_FILE: RC_HEADER})
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    assert lib.run() and RC_FILE + '.1' not in lib.card.files
    assert lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + rc_end(RC_HEADER)


class TestExportMemory(faults.NoRoom):
    @pytest.mark.parametrize('failed', [None, 'ratings', 'album-ratings', 'artist-ratings'], ids=['buffer', 'songs', 'albums', 'artists'])
    def test_a_partial_snapshot_is_dropped_and_the_whole_copy_retried(self, fw, failed):
        old = RC_HEADER + RC_END
        tables = ['ratings', 'album-ratings', 'artist-ratings']
        files = {RC_FILE: old, RC_MINE: fnv_mine(old)}
        for k, name in enumerate(tables):
            files['/mnt/data/ringnav-' + name] = struct.pack('<I', (k + 1) * 8 + 3).ljust(O['RATE_SLOTS'] * 4, b'\0')
        lib = Library(fw, files)

        def read(path, mode, *_):
            if failed and C.string_at(path) == ('/mnt/data/ringnav-' + failed).encode():
                lib.card.errno()[0] = 5
                return 0
            return lib.card.fopen(path, mode)

        fw.mock('fw_fopen', read)
        if not failed:
            faults.arm(fw, calloc_from=65536)
        lib.poll()
        lib.clock.now += 10000
        lib.poll()
        assert fw.calls('sqlite3_close') and not lib.rc().db and not lib.rc().out
        assert all(not t.bits and not t.words for t in lib.rc().rated)
        assert lib.copy() == old and lib.card.files[RC_MINE] == fnv_mine(old)
        assert failed or faults.failed(fw)
        faults.arm(fw)
        fw.mock('fw_fopen', lib.card.fopen)
        assert lib.run() and all(key_line(3, k, (k + 1) * 8) in lib.copy() for k in range(3))

    @pytest.mark.parametrize('keys', [False, True], ids=['favourites', 'unmatched keys'])
    def test_no_room_to_finish_an_export_leaves_the_previous_copy_and_retries(self, fw, keys):
        old = RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + RC_END
        files = {RC_FILE: old, RC_MINE: fnv_mine(old)}
        if keys:
            files['/mnt/data/ringnav-ratings'] = b''.join(struct.pack('<I', i * 8 + 3) for i in range(1, O['RATE_SLOTS'] + 1))
        lib = Library(fw, files)
        if not keys:
            for i in range(70):
                lib.song(b'/mnt/mmc/' + b'folder/' * 135 + b'%d.flac' % i, table=lib.myfav)
        faults.arm(fw, realloc=1)
        assert lib.run() and faults.failed(fw)
        assert lib.copy() == old and lib.card.files[RC_MINE] == fnv_mine(old)
        assert RC_FILE + '.1' not in lib.card.files and RC_FILE + '.tmp' not in lib.card.files
        faults.arm(fw)
        assert lib.run() and lib.copy().endswith(RC_END)
        assert lib.copy().count(b'key\t' if keys else b'song\t5\t') == (O['RATE_SLOTS'] if keys else 70)


def test_a_copy_that_cant_be_written_leaves_the_old_one(fw, st):
    lib = Library(fw, {RC_FILE: RC_HEADER})
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    lib.card.fail_rename = True
    assert lib.run() and lib.copy() == RC_HEADER and RC_FILE + '.tmp' not in lib.card.files
    lib.card.fail_rename = False
    assert lib.run() and lib.copy() != RC_HEADER


@pytest.mark.parametrize('failed', ['backup', 'install', 'restore'])
def test_a_failed_ratings_replacement_keeps_the_old_copy_and_retries(fw, failed):
    original = RC_HEADER + b'x\n' * 5
    lib = Library(fw, {RC_FILE: original, RC_MINE: fnv_mine(original)})
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)

    def rename(old, new, *_):
        src, dst = C.string_at(old).decode(), C.string_at(new).decode()
        if failed == 'backup' and dst == RC_FILE + '.1':
            return -1
        if dst == RC_FILE and (failed == 'restore' or (failed == 'install' and src == RC_FILE + '.tmp')):
            return -1
        return lib.card.rename(old, new)

    fw.mock('fw_rename', rename)
    assert lib.run() and RC_FILE + '.tmp' not in lib.card.files
    assert lib.card.files[RC_MINE] == fnv_mine(original)
    assert lib.card.files[RC_FILE + '.1' if failed == 'restore' else RC_FILE] == original
    fw.mock('fw_rename', lib.card.rename)
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + RC_END
    assert lib.card.files[RC_FILE + '.1'] == original


@pytest.mark.parametrize('retry', ['timer', 'busy', 'rating', 'card', 'scan'])
def test_a_card_that_takes_no_ratings_copy_is_tried_three_times_then_less_often(fw, st, retry):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    lib.card.fail_rename = True
    start = lib.clock.now
    for attempt in (1, 2, 3):
        assert lib.run(10) and lib.rc().at == start + attempt * 5000
    assert not lib.run(45) and len(fw.calls('sqlite3_open')) == 3
    lib.clock.now = lib.rc().at + 599999
    lib.poll()
    assert not lib.rc().db and len(fw.calls('sqlite3_open')) == 3
    lib.clock.now += 1
    if retry == 'busy':
        st('last_input', C.c_uint).value = lib.clock.now
        lib.poll()
        assert not lib.rc().db
        lib.clock.now += 5000
    lib.poll()
    assert lib.rc().db and len(fw.calls('sqlite3_open')) == 4
    assert lib.run(10) and not lib.copy()  # still full, so the next pass is ten minutes away too
    lib.card.fail_rename = False
    if retry == 'rating':
        lib.rate(b'/mnt/mmc/a.flac', 4)
    elif retry == 'card':
        fw.fn('ratings_card_away', None)()
    elif retry == 'scan':
        C.c_uint.in_dll(fw.lib, 'library_gen').value += 1
    else:
        lib.clock.now = lib.rc().at + 599999
        lib.poll()
        assert not lib.rc().db
        lib.clock.now += 1
        lib.poll()
        assert lib.rc().db
    assert lib.run(10) and len(fw.calls('sqlite3_open')) == 5
    assert b'song\t%d\t/mnt/mmc/a.flac' % (4 if retry == 'rating' else 3) in lib.copy()


@pytest.mark.parametrize('path', [RC_FILE, '/mnt/mmc/.ratings.tsv'])
@pytest.mark.parametrize('restore', [True, False], ids=['restore', 'restore-refused'])
def test_a_failed_sync_of_the_rotated_ratings_copy_preserves_it_for_retry(fw, path, restore):
    original = RC_HEADER + b'x\n' * 5
    backup = path + '.1'
    lib = Library(fw, {path: original, RC_MINE: fnv_mine(original)})
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    card, synced = lib.card, []

    def sync(fd, *_):
        if card.open[fd][0] == backup:
            synced.append((card.files.get(path), card.files.get(backup)))
            if len(synced) == 1:
                card.fail_rename = not restore  # the move back can fail too
                return -1
            if not restore and len(synced) == 2:
                return -1  # renames work again, but the backup still won't sync
        return 0

    fw.mock('fw_fileno', lambda f, *_: f)
    fw.mock('fw_fsync', sync)
    assert lib.run() and synced == [(None, original)]
    assert not card.open and path + '.tmp' not in card.files
    assert card.files[RC_MINE] == fnv_mine(original)
    assert card.files[path if restore else backup] == original
    assert (backup if restore else path) not in card.files

    card.fail_rename = False
    if not restore:
        assert lib.run() and synced == [(None, original)] * 2
        assert not card.open and path not in card.files and path + '.tmp' not in card.files
        assert card.files[backup] == original and card.files[RC_MINE] == fnv_mine(original)

    assert lib.run()
    shorter = RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + RC_END
    assert card.files[path] == shorter and card.files[backup] == original
    assert card.files[RC_MINE] == fnv_mine(shorter)
    assert synced == [(None, original)] * (2 if restore else 3)


def test_the_ratings_copy_is_synced_under_its_final_name(fw):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    card, log = lib.card, []

    def rename(old, new, *_):
        log.append(('rename', C.string_at(new).decode()))
        return card.rename(old, new)

    fw.mock('fw_fileno', lambda f, *_: f)
    fw.mock('fw_fsync', lambda fd, *_: log.append(('fsync', card.open[fd][0])) or 0)
    fw.mock('fw_rename', rename)
    assert lib.run() and lib.copy() != RC_HEADER
    at = log.index(('rename', RC_FILE))
    assert ('fsync', RC_FILE + '.tmp') in log[:at] and log[at + 1] == ('fsync', RC_FILE)


@pytest.mark.parametrize('rollback', ['restore', 'refused', 'no backup'])
def test_a_failed_final_sync_leaves_the_export_due(fw, rollback):
    old = RC_HEADER + (b'' if rollback == 'no backup' else b'x\n' * 5) + RC_END
    lib = Library(fw, {RC_FILE: old, RC_MINE: fnv_mine(old)})
    path = b'/mnt/mmc/a.flac'
    lib.song(path)
    lib.rate(path, 3)
    card, synced = lib.card, []

    def sync(fd, *_):
        if card.open[fd][0] == RC_FILE:
            synced.append(lib.copy())
            if len(synced) == 1:
                card.fail_rename = rollback == 'refused'
                return -1
        return 0

    fw.mock('fw_fileno', lambda f, *_: f)
    fw.mock('fw_fsync', sync)
    new = RC_HEADER + b'song\t3\t' + path + b'\t\n' + RC_END
    assert lib.run() and synced == [new] and card.files[RC_MINE] == fnv_mine(old)
    assert lib.copy() == (old if rollback == 'restore' else new)
    assert not card.open and RC_FILE + '.tmp' not in card.files
    card.fail_rename = False
    assert lib.run() and synced == [new, new]
    assert lib.copy() == new and card.files[RC_MINE] == fnv_mine(new)
    if rollback != 'no backup':
        assert card.files[RC_FILE + '.1'] == old


@pytest.mark.parametrize('failure', ['sync', 'record'])
def test_an_unrecorded_export_is_not_imported_over_a_later_edit(fw, failure):
    lib = Library(fw)
    path = b'/mnt/mmc/a.flac'
    lib.song(path)
    lib.rate(path, 3)
    fw.mock('fw_fileno', lambda f, *_: f)
    if failure == 'sync':
        fw.mock('fw_fsync', lambda fd, *_: -int(lib.card.open[fd][0] == RC_FILE))
    else:
        rename_fails_onto(lib, RC_MINE)
    assert lib.run() and b'a.flac' in lib.copy() and RC_MINE not in lib.card.files
    lib.rate(path, 0)
    lib.clock.now += 10000
    lib.poll()
    assert lib.rc().pending and RC_MINE not in lib.card.files and not lib.words(0)
    fw.mock('fw_fsync', lambda *_: 0)
    rename_fails_onto(lib, None)
    assert lib.run() and lib.copy() == RC_HEADER + RC_END
    assert not lib.words(0)


@pytest.mark.parametrize('failure', ['sync', 'record'])
def test_an_unrecorded_export_edited_on_the_card_since_is_imported(fw, failure):
    """The record still can't be made: it was for the copy before the edit, so it no longer holds the read off."""
    lib = Library(fw)
    a, b = b'/mnt/mmc/a.flac', b'/mnt/mmc/b.flac'
    lib.song(a), lib.song(b)
    lib.rate(a, 3)
    fw.mock('fw_fileno', lambda f, *_: f)
    if failure == 'sync':
        fw.mock('fw_fsync', lambda fd, *_: -int(lib.card.open[fd][0] == RC_FILE))
    else:
        rename_fails_onto(lib, RC_MINE)
    assert lib.run() and lib.rc().pending and RC_MINE not in lib.card.files
    lib.card.files[RC_FILE] = lib.copy().replace(RC_END, b'song\t4\t' + b + b'\t\n' + RC_END)
    assert lib.run() and lib.kept(0, lib.listen_key(record(lib.keep, b))) == 4


class MineFaults:
    """A read error (EIO) at the open of RC_MINE, while bad; every other file as Files has it."""
    def __init__(self, lib):
        self.lib, self.bad = lib, True
        lib.fw.mock('fw_fopen', self.fopen)
        lib.fw.mock('fw_access', lib.card.access)

    def fopen(self, path, mode, *_):
        if self.bad and C.string_at(path) == RC_MINE.encode() and b'r' in C.string_at(mode):
            self.lib.card.errno()[0] = 5
            return 0
        return self.lib.card.fopen(path, mode)

    def polls(self, n):
        for _ in range(n):
            self.lib.clock.now += 5000
            self.lib.poll()


def rated_and_cleared(fw):
    """A song rated and copied to the card, then its rating cleared, before the next copy."""
    path, lib = b'/mnt/mmc/a.flac', Library(fw)
    lib.song(path)
    lib.rate(path, 3)
    assert lib.run() and b'a.flac' in lib.copy()
    lib.rate(path, 0)
    return lib, lib.listen_key(record(lib.keep, path))


def test_a_cleared_rating_stays_cleared_when_the_copys_record_cant_be_read(fw):
    """Without its record the card's copy passes for another Q2's, whose ratings are taken in."""
    lib, key = rated_and_cleared(fw)
    was, faults = lib.copy(), MineFaults(lib)
    faults.polls(2)
    assert lib.kept(0, key) == 0 and lib.copy() == was and not lib.rc().db and not lib.card.open
    faults.bad = False
    assert lib.run() and lib.kept(0, key) == 0 and b'a.flac' not in lib.copy()


def test_a_copys_record_that_stays_unreadable_is_set_aside_at_the_third_try_in_a_row(fw):
    lib, _ = rated_and_cleared(fw)
    faults = MineFaults(lib)
    faults.polls(2)
    faults.bad = False
    assert lib.run()
    faults.bad = True
    lib.rate(b'/mnt/mmc/a.flac', 4)
    faults.polls(2)
    assert RC_MINE + '.bad' not in lib.card.files  # the read between starts the count again
    faults.polls(1)
    assert RC_MINE + '.bad' in lib.card.files
    faults.bad = False
    assert lib.run() and b'a.flac' in lib.copy()


@pytest.mark.parametrize('error', ['open', 'read', 'close'])
def test_an_unreadable_ratings_copy_waits_for_a_retry(fw, error):
    theirs = b'song\t3\t/mnt/mmc/theirs.flac\t\n'
    original = RC_HEADER + theirs + RC_END
    lib = Library(fw, {RC_FILE: original})
    lib.song(b'/mnt/mmc/theirs.flac')
    lib.song(b'/mnt/mmc/mine.flac')
    lib.rate(b'/mnt/mmc/mine.flac', 4)
    card = lib.card

    def opened(path, mode, *_):
        if C.string_at(path) == RC_FILE.encode():
            card.errno()[0] = 5  # EIO
            return 0
        return card.fopen(path, mode)

    def closed(f, *_):
        failed = card.open[f][0] == RC_FILE
        card.fclose(f)
        return -1 if failed else 0

    if error == 'open':
        fw.mock('fw_fopen', opened)
    elif error == 'read':
        fw.mock('fw_fread', lambda p, size, n, f, *_: 0 if card.open[f][0] == RC_FILE else card.fread(p, size, n, f))
        fw.mock('fw_ferror', lambda f, *_: card.open[f][0] == RC_FILE)
    else:
        fw.mock('fw_fclose', closed)
    lib.clock.now += 5000
    lib.poll()
    assert not lib.rc().db and not card.open and lib.copy() == original and RC_MINE not in card.files
    fw.mock('fw_fopen', card.fopen)
    fw.mock('fw_fread', card.fread)
    fw.mock('fw_ferror', lambda *_: 0)
    fw.mock('fw_fclose', card.fclose)
    assert lib.run() and lib.copy() == RC_HEADER + theirs + b'song\t4\t/mnt/mmc/mine.flac\t\n' + rc_end(original)


@pytest.mark.parametrize('fault', ['open', 'seek', 'read', 'close', 'table'])
def test_another_q2_s_copy_not_read_to_its_end_stays_on_the_card(fw, st, fault):
    """docs/internals.md: a read that can't finish ends the pass unwritten with no hash kept, and the next one reads the
    file again. Here a later page of it fails, or the table it changed isn't saved."""
    first, last = b'/mnt/mmc/first.flac', b'/mnt/mmc/last.flac'
    line = b'song\t%d\t%s\t\n'
    theirs = RC_HEADER + line % (3, first) + b'# another line\n' * (2 * RC_LINE // 15) + line % (4, last) + RC_END
    lib = Library(fw, {RC_FILE: theirs})
    lib.song(first), lib.song(last)
    card = lib.card
    later: set[int] = set()  # the open file, while a page after the first is read through it

    def fread(p, size, n, f, *_):
        if n == RC_LINE and lib.rc().pos:
            later.add(f)
        return 0 if fault == 'read' and f in later else card.fread(p, size, n, f)

    def fclose(f, *_):
        failed = fault == 'close' and f in later
        later.discard(f)
        return card.fclose(f) or -failed

    def fopen(path, mode, *_):
        if C.string_at(path) == RC_FILE.encode() and lib.rc().pos:  # a page after the first
            card.errno()[0] = 5  # EIO
            return 0
        return card.fopen(path, mode)
    fw.mock('fw_fread', fread), fw.mock('fw_fclose', fclose)
    fw.mock('fw_ferror', lambda f, *_: fault == 'read' and f in later)
    if fault == 'seek':
        fw.mock('fw_fseek', lambda f, at, whence, *_: -1 if lib.rc().pos else card.fseek(f, at, whence))
    elif fault == 'table':
        rename_fails_onto(lib, '/mnt/data/ringnav-ratings')
    elif fault == 'open':
        fw.mock('fw_fopen', fopen)
    assert lib.run(100)
    assert lib.copy() == theirs and RC_MINE not in card.files
    fw.mock('fw_fseek', card.fseek), fw.mock('fw_fread', card.fread), fw.mock('fw_ferror', lambda *_: 0)
    fw.mock('fw_fclose', card.fclose), fw.mock('fw_rename', card.rename), fw.mock('fw_fopen', card.fopen)
    if fault == 'table':  # a read that failed is tried again by itself
        fw.fn('ratings_copy_due', None)()
    assert lib.run(100) and lib.words(0) == {lib.listen_key(record(lib.keep, first)) & ~7 | 3, lib.listen_key(record(lib.keep, last)) & ~7 | 4}
    assert lib.copy().startswith(RC_HEADER) and lib.copy().endswith(rc_end(theirs))


def test_a_ratings_table_that_cant_be_read_leaves_the_card_s_copy_for_a_later_pass(fw, st):
    """No line is taken in: not the album's or the artist's either, whose tables could be read."""
    theirs = RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\nalbum\t4\tTheirs\tBand\t\nartist\t5\tBand\n'
    lib = Library(fw, {RC_FILE: theirs})
    card = lib.card

    def opened(path, mode, *_):
        if C.string_at(path) == b'/mnt/data/ringnav-ratings':
            card.errno()[0] = 5  # EIO
            return 0
        return card.fopen(path, mode)

    fw.mock('fw_fopen', opened)
    assert lib.run() and lib.copy() == theirs and not lib.saves()
    fw.mock('fw_fopen', card.fopen)
    fw.fn('ratings_copy_due', None)()
    assert lib.run()
    song = lib.listen_key(record(lib.keep, b'/mnt/mmc/a.flac'))
    album = lib.album_id(record(lib.keep, b'/mnt/mmc/a.flac', b'Theirs', b'Band'))
    artist = fw.fn('artist_id', C.c_uint, C.c_char_p)(b'Band')
    assert (lib.kept(0, song), lib.kept(1, album), lib.kept(2, artist)) == (3, 4, 5)
    assert lib.copy().endswith(rc_end(theirs))


def test_a_copy_that_grows_before_its_lines_are_read_is_read_again_by_the_next_pass(fw, st):
    """The lines read must be the file the pass began with: else it ends unwritten, this Q2's own copy not begun."""
    first, later = b'/mnt/mmc/first.flac', b'/mnt/mmc/later.flac'
    theirs = RC_HEADER + b'song\t3\t' + first + b'\t\n'
    grown = theirs + b'song\t4\t' + later + b'\t\n'
    lib = Library(fw, {RC_FILE: theirs})
    lib.song(first), lib.song(later)

    def fread(p, size, n, f, *_):
        if n == RC_LINE and lib.card.open[f][0] == RC_FILE:  # the page of the copy's lines
            lib.card.files[RC_FILE] = grown
        return lib.card.fread(p, size, n, f)
    fw.mock('fw_fread', fread)
    assert lib.run()
    assert lib.copy() == grown and RC_MINE not in lib.card.files
    assert not any('songtable' in q for q in lib.sql)
    fw.mock('fw_fread', lib.card.fread)
    assert lib.run() and lib.copy() == grown + rc_end(grown)


@pytest.mark.parametrize('unreadable', [RC_FILE, RC_FILE + '.1'])
def test_a_failed_comparison_preserves_both_ratings_copies(fw, unreadable):
    original, backup = RC_HEADER + b'x\n' * 5, RC_HEADER + b'y\n' * 3
    lib = Library(fw, {RC_FILE: original, RC_FILE + '.1': backup, RC_MINE: fnv_mine(original)})
    lib.rate(b'/mnt/mmc/mine.flac', 4)
    lib.clock.now += 5000
    lib.poll()  # already identified the card's copy
    fw.mock('fw_ferror', lambda f, *_: lib.card.open[f][0] == unreadable)
    assert lib.run() and lib.copy() == original and lib.card.files[RC_FILE + '.1'] == backup
    fw.mock('fw_ferror', lambda *_: 0)
    assert lib.run() and lib.copy() != original and lib.card.files[RC_FILE + '.1'] == original


@pytest.mark.parametrize('change', ['appears', 'removed', 'longer'])
def test_a_changed_card_copy_stops_the_export_before_backup_rotation(fw, change):
    original, backup = RC_HEADER + RC_END, RC_HEADER + b'old\n'
    files = {RC_FILE + '.1': backup}
    if change != 'appears':
        files.update({RC_FILE: original, RC_MINE: fnv_mine(original)})
    previous = files.get(RC_MINE)
    lib = Library(fw, files)
    lib.rate(b'/mnt/mmc/mine.flac', 3)
    lib.clock.now += 5000
    lib.poll()
    assert lib.rc().db
    if change == 'removed':
        del lib.card.files[RC_FILE]
    else:
        lib.card.files[RC_FILE] = RC_HEADER + b'song\t4\t/mnt/mmc/new.flac\t\n' * 6
    current = lib.copy()
    assert lib.run() and lib.copy() == current
    assert lib.card.files[RC_FILE + '.1'] == backup
    assert lib.card.files.get(RC_MINE) == previous
    assert RC_FILE + '.tmp' not in lib.card.files


def test_a_same_size_card_edit_during_export_joins_the_local_ratings_on_retry(fw):
    original = RC_HEADER + b'song\t2\t/mnt/mmc/theirs.flac\t\n' + RC_END
    edited = original.replace(b'song\t2', b'song\t4')
    lib = Library(fw, {RC_FILE: original, RC_MINE: fnv_mine(original)})
    lib.song(b'/mnt/mmc/mine.flac')
    lib.song(b'/mnt/mmc/theirs.flac')
    lib.rate(b'/mnt/mmc/mine.flac', 3)
    lib.clock.now += 5000
    lib.poll()  # recognised the copy this Q2 left, so no import was planned
    assert lib.rc().db
    lib.card.files[RC_FILE] = edited
    assert lib.run() and lib.copy() == edited
    assert lib.card.files[RC_MINE] == fnv_mine(original)
    assert lib.run()  # no further user action
    assert lib.copy() == RC_HEADER + (b'song\t3\t/mnt/mmc/mine.flac\t\n'
                                     b'song\t4\t/mnt/mmc/theirs.flac\t\n' + rc_end(edited))
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), edited)
    assert RC_FILE + '.1' not in lib.card.files


def test_a_same_size_rating_change_is_written(fw, st):
    """The card's copy is compared byte for byte, not by its size: three hearts made four leave the file as long as it
    was, and it is written again. As many lines as before is no shorter copy: nothing goes to .1."""
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + RC_END
    lib.rate(b'/mnt/mmc/a.flac', 4)
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t4\t/mnt/mmc/a.flac\t\n' + RC_END
    assert RC_FILE + '.1' not in lib.card.files and RC_FILE + '.tmp' not in lib.card.files


def test_a_dot_1_with_as_many_lines_gives_way_to_the_longer_copy(fw, st):
    """.1 is kept only while it has more lines still: with as many, the copy being replaced takes its place."""
    longer, dot1 = RC_HEADER + b'x\n' * 3, RC_HEADER + b'y\n' * 3
    lib = Library(fw, {RC_FILE: longer, RC_FILE + '.1': dot1})
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    assert lib.run() and lib.card.files[RC_FILE + '.1'] == longer
    assert lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + rc_end(longer)


@pytest.mark.parametrize('rated', ['favourites', 'an album', 'an artist'])
def test_the_copy_reads_past_its_first_page_of_rows(fw, st, rated):
    """The rows come a page at a time. My Fav is read to its end, so its last favourite is in the copy; the library is
    read on while an album or an artist rated is still to find, so one found at its 70th song is too."""
    lib = Library(fw)
    for i in range(70 if rated == 'favourites' else 0):
        lib.song(b'/mnt/mmc/F/%02d.flac' % i, table=lib.myfav)
    for i in range(69):
        lib.song(b'/mnt/mmc/L/%02d.flac' % i, b'Other', b'Band', songer=b'Band')
    lib.song(b'/mnt/mmc/L/69.flac', b'Last', b'Band', songer=b'Guest')
    if rated == 'an album':
        lib.rate_album(b'Last', b'Band', b'/mnt/mmc/L/69.flac', 4)
    elif rated == 'an artist':
        assert lib.keep_fn(2, fw.fn('artist_id', C.c_uint, C.c_char_p)(b'Guest'), 2) == 1
    assert lib.run()
    assert lib.copy() == RC_HEADER + {
        'favourites': b''.join(b'song\t5\t/mnt/mmc/F/%02d.flac\t\n' % i for i in range(70)),
        'an album': b'album\t4\tLast\tBand\t\n',
        'an artist': b'artist\t2\tGuest\n'}[rated] + RC_END
    table = ' from myfav ' if rated == 'favourites' else ' from songtable '
    pages = [q for q in lib.sql if table in q]  # the fixture's 70 rows are more than a page, whatever its size
    assert len(pages) >= 2 and int(re.findall(r'limit (\d+)', pages[0])[0]) < 70


def test_a_library_rewritten_after_a_copy_makes_another_and_none_comes_unasked(fw, st):
    """library_gen moving on makes the copy due again, as a rescan can rename what the ratings name; with nothing
    changed, a dozen passes of the UI loop start none."""
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac', b'Album', b'Artist')
    lib.rate_album(b'Album', b'Artist', b'/mnt/mmc/a.flac', 4)
    assert lib.run() and lib.copy() == RC_HEADER + b'album\t4\tAlbum\tArtist\t\n' + RC_END
    passes = len(fw.calls('sqlite3_open'))
    assert not lib.run(12) and len(fw.calls('sqlite3_open')) == passes
    C.c_uint.in_dll(fw.lib, 'library_gen').value += 1
    assert lib.run() and len(fw.calls('sqlite3_open')) == passes + 1
    assert lib.copy() == RC_HEADER + b'album\t4\tAlbum\tArtist\t\n' + RC_END
    assert not lib.run(12) and len(fw.calls('sqlite3_open')) == passes + 1  # nor a second for the same scan


def test_a_card_gone_by_the_end_makes_the_copy_due_again(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    lib.clock.now += 5000
    lib.poll()  # the pass starts
    assert lib.rc().db
    lib.card.files['/proc/mounts'] = b''  # shared over USB meanwhile
    assert lib.run() and lib.copy() is None and C.c_int.in_dll(fw.lib, 'ratings__rc_due').value == 1
    lib.card.files['/proc/mounts'] = MOUNTED
    assert lib.run(20) and lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + RC_END


def test_no_card_no_pass(fw, st):
    lib = Library(fw)
    lib.card.files['/proc/mounts'] = b''
    lib.rate(b'/mnt/mmc/a.flac', 3)
    assert not lib.run(12) and not fw.calls('sqlite3_open')


def test_input_holds_the_pages_off(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    lib.clock.now += 5000
    lib.poll()
    pages = len(lib.sql)
    for _ in range(5):
        lib.clock.now += 500
        st('last_input', C.c_uint).value = lib.clock.now - 999  # a turn under RC_QUIET_MS ago
        lib.poll()
    assert len(lib.sql) == pages and lib.rc().db


def test_a_change_waits_rc_wait_ms_and_a_run_writes_once(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.song(b'/mnt/mmc/b.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    lib.clock.now += 4999
    lib.poll()
    assert not lib.rc().db
    lib.rate(b'/mnt/mmc/b.flac', 1)  # moves the wait on
    lib.clock.now += 4999
    lib.poll()
    assert not lib.rc().db
    assert lib.run() and lib.copy().count(b'\nsong\t') == 2
    assert len([c for c in fw.calls('fw_fopen') if C.string_at(c[1][0]) == (RC_FILE + '.tmp').encode()]) == 1


def test_the_boot_pass_starts_unasked(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/f.flac', table=lib.myfav)
    lib.poll()  # the first pass marks it due
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t5\t/mnt/mmc/f.flac\t\n' + RC_END


def test_a_scan_ends_the_pass_and_the_new_library_starts_another(fw, st, stock_bytes):
    thread, done = stock_bytes(O['SCAN_THREAD']), stock_bytes(O['SCAN_DONE'])
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    lib.clock.now += 5000
    lib.poll()
    C.c_int.from_address(thread).value = 1  # a scan is rewriting the library
    lib.clock.now += 1000
    lib.poll()
    assert not lib.rc().db and lib.copy() is None
    for _ in range(3):
        lib.clock.now += 5000
        lib.poll()
    assert not lib.rc().db  # no pass while it runs
    C.c_int.from_address(done).value = 1
    C.c_uint.in_dll(fw.lib, 'library_gen').value += 1
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + RC_END


def test_a_failed_query_ends_the_pass_unwritten(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    fw.mock('sqlite3_exec', lambda db, sql, *_: 1 if b'myfav' in C.string_at(sql) else 0)
    assert lib.run() and lib.copy() is None
    assert [c[1][0] for c in fw.calls('sqlite3_close')] == [0x5150]


def test_no_database_no_pass(fw, st):
    lib = Library(fw)
    lib.rate(b'/mnt/mmc/a.flac', 3)
    fw.mock('sqlite3_open', lambda *_: 14)
    assert not lib.run(12) and lib.copy() is None


RC_LINE, RC_READ = define('RC_LINE'), define('RC_READ')


def fnv_mine(copy, read=None, whole=None):
    """RC_MINE's words for copy, this Q2's own: its FNV-1a hash and its length, the hash of the last copy this Q2
    read to its end (read; none is 0), and whether copy ends with the mark (whole says otherwise)."""
    whole = copy.endswith(rc_end(read)) if whole is None else whole
    return struct.pack('<IIII', fnv1a(copy), len(copy), 0 if read is None else fnv1a(read), whole)


def test_another_q2_s_copy_is_read_before_this_one_replaces_it(fw, st):
    """A copy this Q2 didn't leave (another Q2's) is read first: its favourite joins My Fav as Folder view's batch
    Add takes a file (class 1 into 0xf00a, a selection of its own, the copy still on the card), its ratings join the
    tables, each table written once, and no other pass is asked; then the card's copy names both
    Q2s' ratings and is this Q2's, its last line naming the copy it read."""
    ain, pes = b"/mnt/mmc/Their/Ain't It.flac", b'/mnt/mmc/Their/P\xc3\xaas.flac'
    theirs = RC_HEADER + (b'song\t5\t' + ain + b'\t\nsong\t2\t' + pes + b'\t\n'
                          b'album\t4\tGr\xc3\xbcn\tBand\t\nartist\t5\tBand\n')
    lib = Library(fw, {RC_FILE: theirs})
    lib.file(ain), lib.file(pes)
    lib.song(b'/mnt/mmc/Mine/fav.flac', table=lib.myfav)
    lib.song(b'/mnt/mmc/Mine/a.flac', b'Mine', b'Me')
    lib.song(ain, b'Gr\xc3\xbcn', b'Band', songer=b'Band')
    lib.song(pes, b'Gr\xc3\xbcn', b'Band', songer=b'Band')
    lib.rate(b'/mnt/mmc/Mine/a.flac', 3)
    since = len(fw.calls('fw_fopen'))
    assert lib.run()
    assert lib.adds == [(1, 0xf00a, 0x7e, 0, theirs)] and [f[1] for f in lib.myfav] == [b'/mnt/mmc/Mine/fav.flac', ain]
    assert lib.kept(0, lib.listen_key(record(lib.keep, pes))) == 2
    assert lib.kept(1, lib.album_id(record(lib.keep, pes, b'Gr\xc3\xbcn', b'Band'))) == 4
    assert lib.kept(2, fw.fn('artist_id', C.c_uint, C.c_char_p)(b'band')) == 5
    saves = lib.saves(since)
    assert sorted(saves[:3]) == ['/mnt/data/ringnav-album-ratings.tmp', '/mnt/data/ringnav-artist-ratings.tmp',
                                 '/mnt/data/ringnav-ratings.tmp'] and saves[3:] == [RC_MINE + '.tmp']
    assert lib.copy() == RC_HEADER + (b'song\t5\t/mnt/mmc/Mine/fav.flac\t\nsong\t5\t' + ain + b'\t\n'
                                      b'song\t3\t/mnt/mmc/Mine/a.flac\t\nalbum\t4\tGr\xc3\xbcn\tBand\t\nartist\t5\tBand\n'
                                      b'song\t2\t' + pes + b'\t\n' + rc_end(theirs))
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs) and fw.var('ratings__rc_due', C.c_int).value == 0


def test_this_q2_s_own_copy_is_not_read_back(fw, st):
    """The first pass after the update has no RC_MINE, so it reads this Q2's own copy once, which changes no rating:
    the copy gains its last line, naming the one read. From then on the copy is this Q2's, and a heart cleared here
    stays cleared."""
    mine = RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\nsong\t2\t/mnt/mmc/b.flac\t\n'
    lib = Library(fw, {RC_FILE: mine})
    for path, hearts in ((b'/mnt/mmc/a.flac', 3), (b'/mnt/mmc/b.flac', 2)):
        lib.song(path)
        lib.rate(path, hearts)
    since = len(fw.calls('fw_fopen'))
    assert lib.run() and lib.copy() == mine + rc_end(mine) and lib.saves(since) == [RC_MINE + '.tmp']
    lib.rate(b'/mnt/mmc/a.flac', 0)
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t2\t/mnt/mmc/b.flac\t\n' + rc_end(mine)
    assert lib.kept(0, lib.listen_key(record(lib.keep, b'/mnt/mmc/a.flac'))) == 0
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), mine)


def test_a_q2_with_no_library_yet_reads_every_line_before_its_copy_replaces_them(fw, st):
    """No scan yet: the favourites come from their files, one a poll, the card's copy as it was at each; the 1-4
    hearts and the album are kept; the copy then lists My Fav's and names the others by their keys. Nothing is lost."""
    favs = [b'/mnt/mmc/F/%d.flac' % i for i in range(3)]
    theirs = RC_HEADER + b''.join(b'song\t5\t' + f + b'\t\n' for f in favs) + (
        b'song\t3\t/mnt/mmc/r.flac\t\nalbum\t2\tSet\t\t/mnt/mmc/Disc Set\n')
    lib = Library(fw, {RC_FILE: theirs})
    lib.scanned = False
    for f in favs:
        lib.file(f)
    assert lib.run()
    assert [a[4] for a in lib.adds] == [theirs] * 3 and [f[1] for f in lib.myfav] == favs
    assert lib.kept(0, lib.listen_key(record(lib.keep, b'/mnt/mmc/r.flac'))) == 3
    assert lib.kept(1, lib.album_id(record(lib.keep, b'/mnt/mmc/Disc Set/CD1/1.flac', b'Set', b''))) == 2
    r = lib.listen_key(record(lib.keep, b'/mnt/mmc/r.flac'))
    album = lib.album_id(record(lib.keep, b'/mnt/mmc/Disc Set/CD1/1.flac', b'Set', b''))
    assert lib.copy() == (RC_HEADER + b''.join(b'song\t5\t' + f + b'\t\n' for f in favs) + key_line(3, 0, r)
                          + key_line(2, 1, album) + rc_end(theirs))
    assert RC_FILE + '.1' not in lib.card.files  # the new copy is the longer


def test_a_favourite_goes_in_as_its_folder_lists_it(fw, st):
    """No library yet: each favourite is its row in its folder's listing, a listing a poll. A CUE track is the
    sheet's, with its title, start and end, and the image's track 1 is track 1, not the whole file; a file the
    listing has no song for (a cover, a folder) is passed over, and the read still finishes."""
    image = b'/mnt/mmc/Live/P\xc3\xaas Set.flac'
    theirs = RC_HEADER + (b'song\t5\t' + image + b'\t245\nsong\t5\t' + image + b'\t\n'
                          b'song\t5\t/mnt/mmc/Live/cover.jpg\t\nsong\t5\t/mnt/mmc/Live/Extras\t\n')
    lib = Library(fw, {RC_FILE: theirs, '/mnt/mmc/Live/cover.jpg': b''})
    lib.scanned = False
    lib.file(image, b'Intro', 0, 245), lib.file(image, b"Ain't It", 245, 512)
    lib.file(b'/mnt/mmc/Live/Extras', kind=4)  # cover.jpg is on the card, but a listing has only songs and folders
    assert lib.run()
    assert [(f[1],) + f[6:] + (f[2],) for f in lib.myfav] == [(image, b"Ain't It", 512, b'245'), (image, b'Intro', 245, b'0')]
    assert lib.lists == [b'/mnt/mmc/Live'] * 4 and len(lib.adds) == 2
    assert lib.copy() == RC_HEADER + b'song\t5\t' + image + b'\t245\nsong\t5\t' + image + b'\t\n' + rc_end(theirs)
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)


def test_a_favourite_whose_file_is_gone_costs_no_listing(fw, st):
    """Another Q2's favourite whose file, folder and all, is not on this card: passed over without listing its
    folder (stock's listing of a folder it can't open leaks), and the read still finishes and writes."""
    theirs = RC_HEADER + b'song\t5\t/mnt/mmc/Gone/x.flac\t\nartist\t3\tBand\n'
    lib = Library(fw, {RC_FILE: theirs})
    assert lib.run() and not lib.lists and not lib.adds
    assert lib.kept(2, fw.fn('artist_id', C.c_uint, C.c_char_p)(b'band')) == 3
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)


def test_a_favourite_whose_add_left_no_row_keeps_the_card_s_copy(fw, st):
    """My Fav's table locked (a repair's transaction, /mnt/data full): the add leaves no row, so the read isn't
    finished, and the card's copy stays as it was, not this Q2's; the next pass adds it and writes."""
    theirs = RC_HEADER + b'song\t5\t/mnt/mmc/A/x.flac\t\n'
    lib = Library(fw, {RC_FILE: theirs})
    lib.file(b'/mnt/mmc/A/x.flac')
    lib.locked = True
    assert lib.run() and len(lib.adds) == 1 and not lib.myfav
    assert lib.copy() == theirs and RC_MINE not in lib.card.files
    lib.locked = False
    fw.fn('ratings_copy_due', None)()
    assert lib.run() and [f[1] for f in lib.myfav] == [b'/mnt/mmc/A/x.flac'] and lib.copy() == theirs + rc_end(theirs)
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)


def test_a_favourite_whose_folder_did_not_open_keeps_the_card_s_copy(fw, st):
    """The song is there but its folder's listing fails (stock's -1: a read error, no memory): that isn't "no such song",
    so the read isn't finished and the card's copy keeps the favourite; the next pass adds it and writes."""
    theirs = RC_HEADER + b'song\t5\t/mnt/mmc/A/x.flac\t\n'
    lib = Library(fw, {RC_FILE: theirs})
    lib.file(b'/mnt/mmc/A/x.flac')
    fw.mock('toolsLoadDirectory', lambda path, *_: -1)
    assert lib.run() and not lib.adds and not lib.myfav
    assert lib.copy() == theirs and RC_MINE not in lib.card.files
    fw.mock('toolsLoadDirectory', lib.listing)
    fw.fn('ratings_copy_due', None)()
    assert lib.run() and [f[1] for f in lib.myfav] == [b'/mnt/mmc/A/x.flac'] and lib.copy() == theirs + rc_end(theirs)
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)


def test_a_favourite_whose_folder_opens_empty_is_dealt_with(fw, st):
    theirs = RC_HEADER + b'song\t5\t/mnt/mmc/A/x.flac\t\n'
    lib = Library(fw, {RC_FILE: theirs})
    lib.file(b'/mnt/mmc/A/x.flac')
    fw.mock('toolsLoadDirectory', lambda path, *_: 0)
    assert lib.run() and not lib.adds and lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)


def test_a_pass_starts_only_on_a_quiet_poll(fw, st):
    """The start reads the whole card file, so it waits for a second without input, as the pages do; it stays due,
    and the next check starts it."""
    lib = Library(fw, {RC_FILE: RC_HEADER + b'artist\t3\tBand\n'})
    lib.poll()  # the first marks it due
    lib.clock.now += 5000
    st('last_input', C.c_uint).value = lib.clock.now - 500
    opened = lambda: [c for c in fw.calls('fw_fopen') if C.string_at(c[1][0]) == RC_FILE.encode()]
    lib.poll()
    assert not lib.rc().db and not opened()
    lib.clock.now += 1000
    lib.poll()
    assert not lib.rc().db
    lib.clock.now += 4000
    lib.poll()
    assert lib.rc().db and opened()
    assert lib.run() and lib.kept(2, fw.fn('artist_id', C.c_uint, C.c_char_p)(b'Band')) == 3


@pytest.mark.parametrize('bom', [b'', b'\xef\xbb\xbf'])
def test_a_computer_s_crlf_copy_reads_back(fw, st, bom):
    """A copy a computer saved with CRLF line ends, with or without a UTF-8 BOM (its first comment line then an
    unknown kind, passed over): every line's hearts are read."""
    theirs = bom + (RC_HEADER + b'song\t5\t/mnt/mmc/A/x.flac\t\nsong\t3\t/mnt/mmc/A/y.flac\t\n'
                    b'album\t4\tGr\xc3\xbcn\tBand\t\nartist\t2\tBand\n').replace(b'\n', b'\r\n')
    lib = Library(fw, {RC_FILE: theirs})
    lib.file(b'/mnt/mmc/A/x.flac')
    assert lib.run() and [f[1] for f in lib.myfav] == [b'/mnt/mmc/A/x.flac']
    assert lib.kept(0, lib.listen_key(record(lib.keep, b'/mnt/mmc/A/y.flac'))) == 3
    assert lib.kept(1, lib.album_id(record(lib.keep, b'/mnt/mmc/A/y.flac', b'Gr\xc3\xbcn', b'Band'))) == 4
    assert lib.kept(2, fw.fn('artist_id', C.c_uint, C.c_char_p)(b'Band')) == 2


def test_a_copy_read_back_gives_the_same_tables(fw, st):
    """The keys read back are the writer's: a CUE track's, an album by its folder (disc folders as one), the
    Unknown Album card, an album by name and artist, an artist and a favourite, written, the tables and My Fav
    cleared, and read back."""
    lib = Library(fw)
    ain, pes = b"/mnt/mmc/A/Ain't It.flac", b'/mnt/mmc/A/P\xc3\xaas.flac'
    lib.song(b'/mnt/mmc/Live/Set.flac', b'Live', b'Band', cue=245, songer=b'Band')
    lib.song(b'/mnt/mmc/Disc Set/CD2/t.flac', b'Set', b'')
    lib.song(ain, b'Gr\xc3\xbcn', b'Ba\xc3\xb1d')
    lib.song(b'/mnt/mmc/x.flac')
    lib.song(pes, table=lib.myfav)
    lib.file(pes)
    artist_id = fw.fn('artist_id', C.c_uint, C.c_char_p)
    keys = [(0, lib.listen_key(record(lib.keep, b'/mnt/mmc/Live/Set.flac', cue=245)), 2),
            (0, lib.listen_key(record(lib.keep, ain)), 1),
            (1, lib.album_id(record(lib.keep, b'/mnt/mmc/Disc Set/CD2/t.flac', b'Set', b'')), 5),
            (1, lib.album_id(record(lib.keep, ain, b'Gr\xc3\xbcn', b'Ba\xc3\xb1d')), 3),
            (1, lib.album_id(record(lib.keep, rid=-1)), 4), (2, artist_id(b'Band'), 4)]
    for k, key, hearts in keys:
        assert lib.keep_fn(k, key, hearts) == 1
    assert lib.run()
    tables, copy = [lib.words(k) for k in range(3)], lib.copy()
    assert copy.count(b'\n') == 3 + 1 + len(keys) + 1 and copy.endswith(RC_END)
    for k, key, _ in keys:
        assert lib.keep_fn(k, key, 0) == 1
    lib.myfav.clear()
    del lib.card.files[RC_MINE]  # this Q2 lost its tables: the copy is another's to it
    assert not any(lib.words(k) for k in range(3))
    assert lib.run() and [lib.words(k) for k in range(3)] == tables and [f[1] for f in lib.myfav] == [pes]
    assert lib.copy() == copy[:-len(RC_END)] + rc_end(copy)


def test_this_q2_s_own_ratings_stay(fw, st):
    """Reading only adds: a song with 2 hearts here stays 2 though the card says 5 (no My Fav add), a song in My Fav
    here stays 5 though the card says 4, and an album's and an artist's hearts here stay; no table is written."""
    theirs = RC_HEADER + (b'song\t5\t/mnt/mmc/a.flac\t\nsong\t4\t/mnt/mmc/f.flac\t\n'
                          b'album\t5\tAlbum\tArtist\t\nartist\t1\tArtist\n')
    lib = Library(fw, {RC_FILE: theirs})
    lib.file(b'/mnt/mmc/a.flac'), lib.file(b'/mnt/mmc/f.flac')
    lib.song(b'/mnt/mmc/a.flac', b'Album', b'Artist', songer=b'Artist')
    lib.song(b'/mnt/mmc/f.flac', table=lib.myfav)
    lib.rate(b'/mnt/mmc/a.flac', 2)
    lib.rate_album(b'Album', b'Artist', b'/mnt/mmc/a.flac', 1)
    artist = fw.fn('artist_id', C.c_uint, C.c_char_p)(b'Artist')
    assert lib.keep_fn(2, artist, 3) == 1
    since = len(fw.calls('fw_fopen'))
    assert lib.run() and not lib.adds and lib.saves(since) == [RC_MINE + '.tmp']
    assert lib.kept(0, lib.listen_key(record(lib.keep, b'/mnt/mmc/a.flac'))) == 2
    assert lib.kept(0, lib.listen_key(record(lib.keep, b'/mnt/mmc/f.flac'))) == 0
    assert lib.kept(1, lib.album_id(record(lib.keep, b'/mnt/mmc/a.flac', b'Album', b'Artist'))) == 1
    assert lib.kept(2, artist) == 3


M = b'/mnt/mmc/M/'
THEIRS = RC_HEADER + (b'song\t5\t' + M + b'both.flac\t\nsong\t5\t' + M + b'up.flac\t\nsong\t3\t' + M + b'down.flac\t\n'
                      b'song\t2\t' + M + b'new.flac\t\nalbum\t4\tTheirs\tBand\t\nartist\t5\tBand\n')
BEFORE = ({'both': 5, 'up': 3, 'down': 5, 'new': 0, 'gone': 2, 'mine': 5}, [0, 2], [0, 3])
ADDED = ({'both': 5, 'up': 3, 'down': 5, 'new': 2, 'gone': 2, 'mine': 5}, [4, 2], [5, 3])
THEIRS_WON = ({'both': 5, 'up': 5, 'down': 3, 'new': 2, 'gone': 0, 'mine': 0}, [4, 0], [5, 0])


OLDER = b'an older copy'  # the copy this Q2 last left on the card, which named every rating it had


def two_q2s(fw, theirs, mine=fnv_mine(OLDER, whole=True)):
    """Another Q2's copy on the card, theirs, and this Q2's ratings (BEFORE): My Fav both, down and mine; 3 hearts on up
    and 2 on gone; the album Mine by Me 2 hearts, the artist Me 3. mine is RC_MINE: OLDER's, or none kept."""
    lib = Library(fw, {RC_FILE: theirs, **({RC_MINE: mine} if mine else {})})
    for name in (b'both', b'up', b'down', b'new', b'gone'):
        lib.song(M + name + b'.flac', b'Theirs', b'Band', songer=b'Band')
    lib.song(M + b'mine.flac', b'Mine', b'Me', songer=b'Me')
    for name in (b'both', b'down', b'mine'):
        lib.song(M + name + b'.flac', table=lib.myfav)
        lib.file(M + name + b'.flac')
    lib.file(M + b'up.flac')
    lib.rate(M + b'up.flac', 3), lib.rate(M + b'gone.flac', 2)
    lib.rate_album(b'Mine', b'Me', M + b'mine.flac', 2)
    assert lib.keep_fn(2, fw.fn('artist_id', C.c_uint, C.c_char_p)(b'Me'), 3) == 1
    assert hearts(lib) == BEFORE
    return lib


def hearts(lib):
    """Each song's hearts (5 in My Fav), the albums Theirs and Mine's, the artists Band and Me's."""
    artist_id, favs = lib.fw.fn('artist_id', C.c_uint, C.c_char_p), [f[1] for f in lib.myfav]
    songs = {n: 5 if M + n.encode() + b'.flac' in favs else lib.kept(0, lib.listen_key(record(lib.keep, M + n.encode() + b'.flac')))
             for n in ('both', 'up', 'down', 'new', 'gone', 'mine')}
    albums = [lib.kept(1, lib.album_id(record(lib.keep, M + b'x.flac', a, b))) for a, b in ((b'Theirs', b'Band'), (b'Mine', b'Me'))]
    return songs, albums, [lib.kept(2, artist_id(a)) for a in (b'Band', b'Me')]


def test_a_copy_whose_writer_read_this_q2_s_last_one_wins(fw, st):
    """This Q2's last copy named every rating it had (RC_MINE), and the card's ends with the mark and that copy's
    hash: its writer read it. Once the card's is read to its end, this Q2's ratings are its lines. 5 there over 3 here
    joins My Fav and the 3 goes; 3 there over 5 here leaves My Fav and keeps the 3; a song, album or artist rated only
    here loses its hearts, and a favourite only here leaves My Fav, through stock's delete, after every add. The copy
    this Q2 then writes names the same ratings and the copy it read, so the next from the other Q2 wins too."""
    theirs = THEIRS + rc_end(OLDER)
    lib = two_q2s(fw, theirs)
    assert lib.run(100) and hearts(lib) == THEIRS_WON
    assert lib.kept(0, lib.listen_key(record(lib.keep, M + b'up.flac'))) == 0
    assert [d[0][0] for d in lib.deletes] == [M + b'down.flac', M + b'mine.flac']
    assert all(n == len(lib.adds) == 1 for _, n in lib.deletes)
    assert sorted(lib.copy().split(b'\n')) == sorted((THEIRS + rc_end(theirs)).split(b'\n'))
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)
    lib.card.files[RC_FILE] = RC_HEADER + b'song\t5\t' + M + b'both.flac\t\nsong\t3\t' + M + b'down.flac\t\n' + rc_end(lib.copy())
    fw.fn('ratings_copy_due', None)()
    assert lib.run(100) and hearts(lib) == ({'both': 5, 'up': 0, 'down': 3, 'new': 0, 'gone': 0, 'mine': 0}, [0, 0], [0, 0])


@pytest.mark.parametrize('end', [b'', rc_end(OLDER) + b'song\t1\t/mnt/mmc/M/z.flac\t\n', rc_end(OLDER) + b'y' * RC_LINE,
                                 b'#end\n', rc_end(), rc_end(RC_HEADER + b'song\t5\t' + M + b'new.flac\t\n')],
                         ids=['older firmware', 'not last', 'a page-long last line', 'a mark with no hash',
                              'its writer read no copy', 'its writer read another copy'])
def test_a_copy_whose_writer_didnt_read_this_q2_s_last_one_only_adds(fw, st, end):
    """A copy whose last line isn't the mark with the hash of this Q2's last copy only adds: nothing here is lowered
    or removed. An older firmware's, which never reads the card's; one cut short or added to, by a line however long;
    and one whose writer read no copy, or another: a second Q2 just updated, whose first copy names its own old one
    (a few lines against this Q2's many), this Q2's own copy from another card or a backup, a third Q2's."""
    lib = two_q2s(fw, THEIRS + end)
    assert lib.run(100) and hearts(lib) == ADDED and not lib.deletes


@pytest.mark.parametrize('mine', [None, fnv_mine(OLDER, whole=False), struct.pack('<II', fnv1a(OLDER), len(OLDER))],
                         ids=['none kept', 'a rating left out', 'two words'])
def test_a_q2_whose_last_copy_wasnt_whole_only_adds_and_names_the_copy_it_read(fw, st, mine):
    """A Q2 with no RC_MINE yet (the first pass after the update, or tables lost), one whose last copy left a rating
    out, and one with RC_MINE as it was before the mark had a hash: the card's copy only adds, though its mark names
    this Q2's. The copy this Q2 then writes, naming every rating it has, ends with the mark and the hash of the copy
    it read."""
    theirs = THEIRS + rc_end(OLDER)
    lib = two_q2s(fw, theirs, mine=mine)
    assert lib.run(100) and hearts(lib) == ADDED and not lib.deletes
    assert lib.copy().endswith(b'\n' + rc_end(theirs)) and lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)


def test_a_rating_this_q2_cant_name_travels_by_its_key(fw, st):
    """A rating whose song left the library goes in this Q2's copy by its key, so the copy is whole, and another Q2
    carries it: a copy back that kept it and cleared the song it named wins here, and the rating stays."""
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3), lib.rate(b'/mnt/mmc/left.flac', 2)
    left = lib.listen_key(record(lib.keep, b'/mnt/mmc/left.flac'))
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + key_line(2, 0, left) + RC_END
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), whole=True)
    lib.card.files[RC_FILE] = RC_HEADER + key_line(2, 0, left) + rc_end(lib.copy())
    fw.fn('ratings_copy_due', None)()
    assert lib.run() and not lib.deletes
    assert [lib.kept(0, lib.listen_key(record(lib.keep, b'/mnt/mmc/%s.flac' % n))) for n in (b'a', b'left')] == [0, 2]


def test_a_favourite_whose_file_isnt_on_the_card_stays_after_a_win(fw, st):
    """A My Fav row the copy's writer couldn't have added (its file on another card, or gone) is not the copy's to
    clear: it stays, and this Q2's copy lists it again."""
    theirs = THEIRS + rc_end(OLDER)
    lib = two_q2s(fw, theirs)
    lib.on_card[:] = [(folder, r) for folder, r in lib.on_card if lib.fav(r)[0] != M + b'mine.flac']
    assert lib.run(100) and hearts(lib) == (dict(THEIRS_WON[0], mine=5), *THEIRS_WON[1:])
    assert [d[0][0] for d in lib.deletes] == [M + b'down.flac']
    assert b'song\t5\t' + M + b'mine.flac\t\n' in lib.copy() and lib.copy().endswith(rc_end(theirs))


def test_a_favourite_stock_s_quoted_copies_would_overrun_stays_after_a_win(fw, st):
    """With each ' doubled, a name of 0x218 bytes or a path of 0x400 stays; one a byte shorter goes."""
    kept, image = b'/mnt/mmc/F/00.flac', b'/mnt/mmc/F/01.flac'
    under = b'/mnt/mmc/' + b"'" * 504 + b'a.flac'  # quoted: 0x3ff bytes
    over = b'/mnt/mmc/' + b"'" * 505 + b'.flac'  # 0x400
    theirs = RC_HEADER + b'song\t5\t' + kept + b'\t\n' + rc_end(OLDER)
    lib = Library(fw, {RC_FILE: theirs, RC_MINE: fnv_mine(OLDER, whole=True)})
    for path, cue, name in ((kept, 0, None), (image, 1, b"'" * 267 + b'a'), (image, 2, b"'" * 268),  # 0x217, 0x218
                            (under, 0, b'under'), (over, 0, b'over')):
        lib.song(path, cue=cue, table=lib.myfav, name=name)
        lib.file(path)
    favs = list(lib.myfav)
    assert lib.run(100) and lib.myfav == [favs[0], favs[2], favs[4]]


def test_a_full_page_of_favourites_with_none_to_remove_goes_on_to_the_next(fw, st):
    path, page = b'/mnt/mmc/F/mix.flac', define('RC_PAGE')  # a CUE sheet's tracks, a row each
    theirs = RC_HEADER + b''.join(b'song\t5\t%s\t%d\n' % (path, i) for i in range(1, page + 1)) + rc_end(OLDER)
    lib = Library(fw, {RC_FILE: theirs, RC_MINE: fnv_mine(OLDER, whole=True)})
    lib.file(path)
    for i in range(1, page + 2):
        lib.song(path, cue=i, table=lib.myfav)
    assert lib.run(100) and [int(f[2]) for f in lib.myfav] == list(range(1, page + 1))


def rename_fails_onto(lib, path):
    """rename fails onto path alone (None: onto none)."""
    lib.fw.mock('fw_rename', lambda old, new, *_: -1 if C.string_at(new).decode() == path else lib.card.rename(old, new))


@pytest.mark.parametrize('passes', [0, 1, 2], ids=['first read', 'second read', 'before removal'])
def test_a_same_size_edit_of_a_winning_copy_stops_removals_until_retry(fw, passes):
    original = THEIRS + rc_end(OLDER)
    edited = original.replace(b'song\t3\t' + M + b'down.flac', b'song\t5\t' + M + b'down.flac')
    lib = two_q2s(fw, original)
    for _ in range(100):
        lib.clock.now += 1000
        lib.poll()
        if lib.rc().db and lib.rc().apply == passes:
            break
    assert lib.rc().db and lib.rc().apply == passes and not lib.deletes
    lib.card.files[RC_FILE] = edited
    # The very next poll can already end this pass. Stop before the scheduled retry.
    for _ in range(100):
        lib.clock.now += 1000
        lib.poll()
        if not lib.rc().db:
            break
    assert not lib.rc().db and not lib.deletes and lib.copy() == edited
    assert hearts(lib)[0]['down'] == 5 and lib.card.files[RC_MINE] == fnv_mine(OLDER, whole=True)
    assert lib.run() and hearts(lib) == (dict(THEIRS_WON[0], down=5), *THEIRS_WON[1:])
    assert [row[0] for row, _ in lib.deletes] == [M + b'mine.flac']
    assert b'song\t5\t' + M + b'down.flac' in lib.copy()


def test_a_copy_that_wins_removes_nothing_until_every_step_finishes(fw, st):
    """A read that can't finish (up's add left no My Fav row) removes nothing and writes nothing; nor does a delete
    that leaves its row, which also leaves the tables as they were, nor one whose row can't be looked for after
    (gone or not). The next pass that finishes wins."""
    theirs = THEIRS + rc_end(OLDER)
    lib = two_q2s(fw, theirs)
    lib.locked = True
    assert lib.run(100) and hearts(lib) == ADDED and not lib.deletes
    assert lib.copy() == theirs and lib.card.files[RC_MINE] == fnv_mine(OLDER, whole=True)
    lib.locked, lib.kept_rows = False, True
    fw.fn('ratings_copy_due', None)()
    assert lib.run(100) and len(lib.deletes) == 1 and hearts(lib) == (dict(ADDED[0], up=5), *ADDED[1:])
    assert lib.copy() == theirs and lib.card.files[RC_MINE] == fnv_mine(OLDER, whole=True)
    lib.cant_ask = True
    fw.fn('ratings_copy_due', None)()
    assert lib.run(100) and len(lib.deletes) == 2 and hearts(lib) == (dict(ADDED[0], up=5), *ADDED[1:])
    lib.kept_rows = False
    fw.fn('ratings_copy_due', None)()
    assert lib.run(100) and len(lib.deletes) == 3 and hearts(lib) == (dict(ADDED[0], up=5, down=0), *ADDED[1:])  # down's 3 comes with the tables
    assert lib.copy() == theirs and lib.card.files[RC_MINE] == fnv_mine(OLDER, whole=True)
    lib.cant_ask = False
    fw.fn('ratings_copy_due', None)()
    assert lib.run(100) and hearts(lib) == THEIRS_WON and lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)


def test_a_rating_given_while_a_winning_copy_clears_favourites_stops_it(fw, st):
    lib = two_q2s(fw, THEIRS + rc_end(OLDER))
    for _ in range(100):
        lib.clock.now += 1000
        lib.poll()
        if lib.deletes:
            break
    assert len(lib.deletes) == 1  # one favourite cleared there is out, one to go
    lib.rate(M + b'gone.flac', 4)
    assert lib.run(100) and len(lib.deletes) == 1
    songs, albums, artists = hearts(lib)
    assert (songs['gone'], songs['mine'], songs['both']) == (4, 5, 5) and albums[1] == 2 and artists[1] == 3  # this Q2's stay
    assert b'song\t4\t' + M + b'gone.flac\t\n' in lib.copy() and b'song\t5\t' + M + b'mine.flac\t\n' in lib.copy()


def test_a_card_edit_during_removals_is_read_before_replacing_the_tables(fw):
    original = THEIRS + rc_end(OLDER)
    lib = two_q2s(fw, original)
    for _ in range(100):
        lib.clock.now += 1000
        lib.poll()
        if lib.deletes:
            break
    assert len(lib.deletes) == 1
    edited = original.replace(b'song\t3\t' + M + b'down.flac', b'song\t5\t' + M + b'down.flac')
    lib.card.files[RC_FILE] = edited
    assert lib.run() and lib.copy() == edited and lib.card.files[RC_MINE] == fnv_mine(OLDER, whole=True)
    assert lib.run() and hearts(lib) == (dict(THEIRS_WON[0], down=5), *THEIRS_WON[1:])


@pytest.mark.parametrize('fault', ['my fav unread', 'table'])
def test_a_copy_that_wins_waits_for_my_fav_s_rows_and_its_own_tables(fw, st, fault):
    theirs = THEIRS + rc_end(OLDER)
    lib = two_q2s(fw, theirs)
    mine, favs = lib.card.files[RC_MINE], list(lib.myfav)
    if fault == 'table':
        rename_fails_onto(lib, '/mnt/data/ringnav-ratings')
    else:
        fw.mock('stock_dbquery_trampoline', lambda *_: -1)
    assert lib.run(100) and lib.copy() == theirs and lib.card.files[RC_MINE] == mine
    assert fault == 'table' or all(f in lib.myfav for f in favs)
    fw.mock('stock_dbquery_trampoline', lib.fav_page)
    rename_fails_onto(lib, None)
    fw.fn('ratings_copy_due', None)()
    assert lib.run(100) and hearts(lib) == THEIRS_WON


def test_a_win_whose_rc_mine_cant_be_kept_writes_no_copy_and_wins_again(fw, st):
    """RC_MINE not kept after the tables are the copy's: this Q2's copy is not written over the card's (it would read
    as another Q2's at the next pass), and the next pass takes the card's in again, to the same ratings."""
    theirs = THEIRS + rc_end(OLDER)
    lib = two_q2s(fw, theirs)
    rename_fails_onto(lib, RC_MINE)
    assert lib.run(100) and hearts(lib) == THEIRS_WON and len(lib.deletes) == 2
    assert lib.copy() == theirs and lib.card.files[RC_MINE] == fnv_mine(OLDER, whole=True)
    rename_fails_onto(lib, None)
    fw.fn('ratings_copy_due', None)()
    assert lib.run(100) and hearts(lib) == THEIRS_WON and len(lib.deletes) == 2
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)


TAKEN_IN = lambda copy: struct.pack('<IIII', fnv1a(copy), len(copy), fnv1a(copy), 0)  # RC_MINE after a win, before this Q2's copy


def test_a_copy_taken_in_doesnt_win_again_and_nor_does_this_q2_s_own_after_it(fw, st):
    """After a win RC_MINE is the copy's, so a write of this Q2's own that fails leaves a card copy that is not read
    again: a rating given since stays. And this Q2's own copy on the card with RC_MINE still the taken-in one's (the
    write cut before RC_MINE was kept), its mark naming that hash, only adds over ratings given since."""
    theirs = THEIRS + rc_end(OLDER)
    lib = two_q2s(fw, theirs)
    rename_fails_onto(lib, RC_FILE)
    assert lib.run(100) and hearts(lib) == THEIRS_WON and lib.copy() == theirs
    assert lib.card.files[RC_MINE] == TAKEN_IN(theirs)
    rename_fails_onto(lib, None)
    lib.rate(M + b'gone.flac', 4)
    deletes = len(lib.deletes)
    assert lib.run(100) and hearts(lib) == (dict(THEIRS_WON[0], gone=4), *THEIRS_WON[1:]) and len(lib.deletes) == deletes
    assert lib.copy().endswith(rc_end(theirs)) and lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)


def test_this_q2_s_own_copy_after_a_cut_write_only_adds(fw, st):
    """This Q2's own copy reached the card and RC_MINE didn't: RC_MINE is still the taken-in copy's, whose hash this
    copy's mark names. It only adds, so the ratings given since stay."""
    taken = RC_HEADER + b'song\t5\t' + M + b'both.flac\t\n' + rc_end(OLDER)
    lib = two_q2s(fw, THEIRS + rc_end(taken), mine=TAKEN_IN(taken))
    assert lib.run(100) and hearts(lib) == ADDED and not lib.deletes


def test_a_marked_copy_past_its_bound_only_adds(fw, st):
    """A copy listing more than a table holds (RATE_SLOTS lines of artists, the same one over and over here) only adds:
    the lines it would have to keep in memory are bounded."""
    lib = two_q2s(fw, THEIRS + b'artist\t4\tBand\n' * O['RATE_SLOTS'] + rc_end(OLDER))
    assert lib.run(600) and hearts(lib) == ADDED and not lib.deletes


def test_a_copy_over_half_its_bound_still_wins(fw, st):
    """Its lines are read twice, to add and then to clear: they count once towards the most a copy may hold."""
    lib = two_q2s(fw, THEIRS + b'artist\t5\tBand\n' * (O['RATE_SLOTS'] // 2 + 1) + rc_end(OLDER))
    assert lib.run(600) and hearts(lib) == THEIRS_WON and len(lib.deletes) == 2


def test_a_ratings_import_keeps_the_first_hearts_across_index_growth(fw):
    keys = [i * 8 for i in range(1, 258)]
    random.Random(9).shuffle(keys)
    lines = b''.join(key_line(3, 0, key) for key in keys) + b''.join(key_line(1, 0, key) for key in reversed(keys))
    lib = Library(fw, {RC_FILE: RC_HEADER + lines})
    assert lib.run(100) and lib.words(0) == {key | 3 for key in keys}
    assert all(lib.kept(0, key) == 3 for key in keys)


def test_a_full_ratings_table_takes_no_new_song_from_a_copy_and_the_read_goes_on(fw, st):
    full = struct.pack(f'<{O["RATE_SLOTS"]}I', *(i * 8 + 1 for i in range(1, O['RATE_SLOTS'] + 1)))
    theirs = RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\nartist\t4\tBand\n'
    lib = Library(fw, {RC_FILE: theirs, '/mnt/data/ringnav-ratings': full})
    assert lib.run()
    assert lib.kept(0, lib.listen_key(record(lib.keep, b'/mnt/mmc/a.flac'))) == 0
    assert lib.kept(2, fw.fn('artist_id', C.c_uint, C.c_char_p)(b'Band')) == 4
    saves = lib.saves()  # the stubs' log fills with the copy's key lines, after these
    assert '/mnt/data/ringnav-artist-ratings.tmp' in saves and '/mnt/data/ringnav-ratings.tmp' not in saves
    assert lib.card.files['/mnt/data/ringnav-ratings'] == full


@pytest.mark.parametrize('marked', [False, True], ids=['adds', 'wins'])
def test_a_hostile_copy_is_read_a_bounded_page_a_poll(fw, st, marked):
    """A copy from anyone: a line longer than a page, binary bytes and NULs, hearts out of range, a field too many,
    a CUE start that isn't digits, 100,000 junk lines, paths a favourite can't take (outside the card, a folder,
    a path or a listed name with quotes stock's copies would overrun, a file gone), and a last line with no newline.
    Each poll opens the file for one read of a page at most and closes it, takes RC_READ lines that name something
    or a folder's listing at most, and the lines around the junk are read; each table is written once. Marked with
    the hash of this Q2's last copy, it wins: it is read twice, the lines it keeps stay within their bounds, and My
    Fav's rows it doesn't list go one a poll, those whose file is on the card."""
    artist_id = fw.fn('artist_id', C.c_uint, C.c_char_p)
    named = b''.join(b'artist\t3\tA%d\n' % i for i in range(100))
    quotes, named_quotes = b"/mnt/mmc/" + b"'" * 600 + b'.flac', b"/mnt/mmc/" + b"'" * 300 + b'.flac'
    data = (b'x' * 10000 + b'\nartist\t2\tAfter Long\n\xff\xfe\0\r\nsong\t9\t/mnt/mmc/a\t\nartist\t5\tA\0B\n'
            b'album\t1\tTwo\tFields\nsong\t2\t/mnt/mmc/a.flac\t12x\nartist\t4\tX\tY\n' + b'z\n' * 100000 + named +
            b'song\t5\t/mnt/mmc/../data/x.flac\t\nsong\t5\t/mnt/mmc/dir\t\nsong\t5\t' + quotes + b'\t\n'
            b'song\t5\t' + named_quotes + b'\t\nsong\t5\t/mnt/mmc/gone.flac\t\nartist\t4\tLast') + (b'\n' + rc_end(OLDER)[:-1] if marked else b'')
    lib = Library(fw, {RC_FILE: data, **({RC_MINE: fnv_mine(OLDER, whole=True)} if marked else {})})
    lib.file(b'/mnt/mmc/dir', kind=4), lib.file(quotes), lib.file(named_quotes)
    lib.file(b'/mnt/mmc/../data/x.flac'), lib.file(b'/mnt/mmc/f0.flac'), lib.file(b'/mnt/mmc/f1.flac')
    for f in (b'/mnt/mmc/f0.flac', b'/mnt/mmc/f1.flac', b'/mnt/mmc/gone.flac', b'/mnt/mmc/away.flac'):
        lib.song(f, table=lib.myfav)
    reading, saves, log, started = 0, [], fw.var('fw_log_n', C.c_int), False  # the log of stub calls holds 8192
    for _ in range(5000):
        lib.clock.now += 1000
        log.value, lists, deletes = 0, len(lib.lists), len(lib.deletes)
        lib.poll()
        calls, saves = fw.calls(), saves + lib.saves()
        assert len(lib.lists) - lists <= 1 and len(lib.deletes) - deletes <= 1
        assert max(lib.rc().gots[:3]) <= O['RATE_SLOTS'] and lib.rc().gots[3] <= 65000
        reads = [a for n, a in calls if n == 'fw_fread']
        if [a for n, a in calls if n == 'fw_fseek']:  # a page of the copy
            reading += 1
            assert len(reads) == 1 and reads[0][1] * reads[0][2] <= RC_LINE
        assert not lib.card.open
        started |= bool(lib.rc().db)
        if started and not lib.rc().db:
            break
    assert not lib.rc().db and not lib.adds and lib.lists == [b'/mnt/mmc'] * 2
    assert reading >= len(data) // RC_LINE * (1 + marked) and reading >= 100 // RC_READ
    assert [lib.kept(2, artist_id(b'A%d' % i)) for i in range(100)] == [3] * 100
    assert (lib.kept(2, artist_id(b'After Long')), lib.kept(2, artist_id(b'Last'))) == (2, 4)
    assert lib.kept(2, artist_id(b'A')) == lib.kept(2, artist_id(b'X')) == 0
    assert not lib.words(0) and not lib.words(1)
    assert saves == (['/mnt/data/ringnav-ratings.tmp', '/mnt/data/ringnav-album-ratings.tmp'] if marked else []) + [
        '/mnt/data/ringnav-artist-ratings.tmp', RC_MINE + '.tmp'] + [RC_MINE + '.tmp'] * marked
    favs = ([] if marked else [b'/mnt/mmc/f0.flac', b'/mnt/mmc/f1.flac']) + [b'/mnt/mmc/gone.flac', b'/mnt/mmc/away.flac']
    assert [f[1] for f in lib.myfav] == favs and len(lib.deletes) == 2 * marked
    # the artists kept, in no library here, named by their keys: a whole copy, marked with the copy read
    head, end = RC_HEADER + b''.join(b'song\t5\t' + f + b'\t\n' for f in favs), rc_end(data)
    copy = lib.copy()
    assert copy.startswith(head) and copy.endswith(end)
    want = [key_line(3, 2, artist_id(b'A%d' % i)) for i in range(100)]
    want += [key_line(2, 2, artist_id(b'After Long')), key_line(4, 2, artist_id(b'Last'))]
    assert sorted(copy[len(head):-len(end)].splitlines(keepends=True)) == sorted(want)
    assert lib.card.files[RC_FILE + '.1'] == data


def test_a_failed_songtable_check_ends_the_pass_unwritten(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    real = lib.exec_db
    fw.mock('sqlite3_exec', lambda db, sql, *a: 1 if b'sqlite_master' in C.string_at(sql) else real(db, sql, *a))
    assert lib.run() and lib.copy() is None and fw.calls('sqlite3_close')


def test_a_key_line_gives_its_table_the_rating_and_a_bad_one_is_passed_over(fw, st):
    """A rating another Q2 couldn't name (ratings.c rc_key): its table, hearts and 8 hex digits. A table that isn't one
    digit 0 to 2, a 5 for a song (My Fav goes by its path), hex that isn't 8 digits or a key of 0 is passed over."""
    artist_id = fw.fn('artist_id', C.c_uint, C.c_char_p)
    song, album, artist = 0x12345670, 0xabcdef00, artist_id(b'Someone')
    theirs = RC_HEADER + key_line(3, 0, song) + key_line(4, 1, album) + key_line(5, 2, artist) + (
        b'key\t2\t3\t11111110\nkey\t5\t0\t22222220\nkey\t2\t0\t3333333\nkey\t2\t0\t4444444g\nkey\t2\t0\t00000000\n'
        b'key\t2\t10\t55555550\nkey\t2\t/\t66666660\nkey\t2\t0\t7777g770\nkey\t2\t0\t888888880\n')
    lib = Library(fw, {RC_FILE: theirs})
    assert lib.run()
    assert (lib.kept(0, song), lib.kept(1, album), lib.kept(2, artist)) == (3, 4, 5)
    assert lib.words(0) == {song | 3} and lib.words(1) == {album | 4}  # none of the bad lines kept


def test_a_song_line_takes_a_cue_start_of_nine_digits_and_no_more(fw, st):
    nine, ten = b'/mnt/mmc/nine.flac', b'/mnt/mmc/ten.flac'
    theirs = RC_HEADER + b'song\t3\t' + nine + b'\t123456789\nsong\t3\t' + ten + b'\t1234567890\n'
    lib = Library(fw, {RC_FILE: theirs})
    assert lib.run()
    assert lib.words(0) == {lib.listen_key(record(lib.keep, nine, cue=123456789)) & ~7 | 3}


def test_an_album_named_unknown_album_with_an_artist_or_a_folder_is_not_the_unknown_card(fw, st):
    """Only a line with both empty is the Unknown Album card; with either, it is an album by that name."""
    theirs = RC_HEADER + b'album\t3\tUnknown Album\tBand\t\nalbum\t4\tUnknown Album\t\t/mnt/mmc/Loose\n'
    lib = Library(fw, {RC_FILE: theirs})
    assert lib.run()
    by_artist = lib.album_id(record(lib.keep, b'/', b'Unknown Album', b'Band'))
    by_folder = lib.album_id(record(lib.keep, b'/mnt/mmc/Loose/', b'Unknown Album', b''))
    assert (lib.kept(1, by_artist), lib.kept(1, by_folder)) == (3, 4)
    assert lib.kept(1, lib.album_id(record(lib.keep, rid=-1))) == 0


def test_an_artist_line_with_no_name_is_passed_over(fw, st):
    lib = Library(fw, {RC_FILE: RC_HEADER + b'artist\t3\t\nartist\t4\tBand\n'})
    assert lib.run()
    assert lib.words(2) == {fw.fn('artist_id', C.c_uint, C.c_char_p)(b'Band') & ~7 | 4}


def many_favs(fw, kept):
    """This Q2 with n favourites on the card, and a copy marked to win that keeps the first `kept` of them."""
    favs = [b'/mnt/mmc/F/%02d.flac' % i for i in range(12)]
    theirs = RC_HEADER + b''.join(b'song\t5\t' + f + b'\t\n' for f in favs[:kept]) + rc_end(OLDER)
    lib = Library(fw, {RC_FILE: theirs, RC_MINE: fnv_mine(OLDER, whole=True)})
    for f in favs:
        lib.song(f, table=lib.myfav)
        lib.song(f)
        lib.file(f)
    return lib


@pytest.mark.parametrize('kept, removed', [(5, 0), (6, 6), (12, 0)])
def test_a_copy_keeping_under_half_of_a_long_my_fav_only_adds(fw, st, kept, removed):
    """The brake (RC_BRAKE): a copy that would take most of 10 or more favourites away (a Q2 whose library was lost)
    only adds; one keeping half or more wins as before."""
    lib = many_favs(fw, kept)
    assert lib.run(200) and len(lib.deletes) == removed and len(lib.myfav) == 12 - removed


def test_a_rating_given_while_a_copy_that_wins_is_read_stays_and_the_copy_only_adds(fw, st):
    """A heart or rating given during the pass (ratings_copy_due): nothing is taken out after it, and this Q2's copy,
    the change in it, replaces the card's."""
    lib = two_q2s(fw, THEIRS + rc_end(OLDER))
    for _ in range(20):  # until the pass has begun
        lib.clock.now += 1000
        lib.poll()
        if lib.rc().db:
            break
    assert lib.rc().db
    lib.rate(M + b'gone.flac', 4)
    assert lib.run(100) and not lib.deletes
    want = list(ADDED)
    want[0] = dict(ADDED[0], gone=4)
    assert hearts(lib) == tuple(want)
    assert lib.copy().endswith(rc_end(THEIRS + rc_end(OLDER))) and b'song\t4\t' + M + b'gone.flac\t\n' in lib.copy()
