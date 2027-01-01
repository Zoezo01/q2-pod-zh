"""playlist_art.c's pure parts: the songs' hash that names a playlist's art, a playlist name as a FAT
file name and the 2x2's cells; its reads of the table on real SQLite; a playlist row's art."""
import ctypes as C
import ctypes.util
import pathlib
import re
import sqlite3

import pytest

import struct

import host
import messy_playlists
from conftest import O, Card, Deques, Mallinfo2, fnv1a


class Songs(C.Structure):
    _fields_ = [('hash', C.c_uint), ('n', C.c_uint), ('albums', C.c_void_p),
                ('songs', C.c_uint), ('cd_num', C.c_int)]


class Batch(C.Structure):
    _fields_ = [('at', Songs * 4), ('n', C.c_int), ('next', C.c_int), ('left', C.c_uint), ('oom', C.c_int)]


class Job(C.Structure):
    _fields_ = [('name', C.c_char_p), ('cd_num', C.c_int), ('made', C.c_int), ('asked', C.c_uint),
                ('read', C.c_int), ('hash', C.c_uint), ('songs', C.c_uint)]


ROW = C.POINTER(C.c_char_p)


def songs(fw, rows, cd=3):
    """rows (id, fileurl[, album, songer, albumsonger]) of playlist cd through the query's row callback,
    in order, each padded to PL_SONGS' six columns (its cd_num last)."""
    row = fw.fn('playlist_art__song_row', C.c_int, C.c_void_p, C.c_int, ROW, ROW)
    b = Batch(n=1, left=256 << 10)
    b.at[0] = Songs(2166136261, 0, None, 0, cd)
    for r in rows:
        r = (*r, *[''] * (5 - len(r)), str(cd))
        v = (C.c_char_p * len(r))(*(x.encode() if isinstance(x, str) else x for x in r))
        assert row(C.byref(b), len(r), v, None) == 0
    return b.at[0]


def test_hash_follows_the_songs(fw):
    a, b, c = ('101', '/mnt/mmc/a.flac'), ('102', '/mnt/mmc/b.flac'), ('103', '/mnt/mmc/c.flac')
    base = songs(fw, [a, b]).hash
    assert songs(fw, [a, b]).hash == base
    assert songs(fw, [a, b, c]).hash != base and songs(fw, [a, b, c]).songs == 3  # a song added
    assert songs(fw, [a]).hash != base  # removed
    assert songs(fw, [('101', b[1]), ('102', a[1])]).hash != base  # two ids swap their songs
    assert songs(fw, []).hash == 2166136261
    # the same songs imported again (stock's Import, q2-subsonic's sync) take new ids: the same art
    assert songs(fw, [('201', a[1]), ('305', b[1])]).hash == base


def test_albums_told_apart_as_album_cmp(fw):
    rows = [('101', '/mnt/mmc/A/1.flac', 'Hits', 'X', 'Various'),
            ('102', '/mnt/mmc/B/2.flac', 'Hits', 'Y', 'Various'),  # a compilation: one album
            ('103', '/mnt/mmc/C/1.flac', '', 'Z', ''),
            ('104', '/mnt/mmc/D/1.flac', '', 'Z', ''),  # untagged: by folder
            ('105', '/mnt/mmc/D/CD2/2.flac', '', 'Z', '')]  # its second disc
    s = songs(fw, rows)
    assert s.n == 3


def test_fat_name(fw):
    escape = fw.fn('playlist_art__fat_name', None, C.c_char_p, C.c_uint, C.c_char_p)
    out = C.create_string_buffer(64)
    escape(out, 64, b'a/b:c?')
    assert out.value == b'a_b_c_'
    escape(out, 64, b'\\*"<>|\x01 Mix')
    assert out.value == b'_______ Mix'
    escape(out, 4, b'Road Trip')
    assert out.value == b'Roa'


def test_an_exported_playlist_s_file_name_is_one_fat_takes(fw):
    path = fw.fn('ringnav_m3u_name', C.c_int, C.c_char_p, C.c_uint, C.c_char_p, C.c_char_p, C.c_char_p)
    out = C.create_string_buffer(256)
    for name, file in ((b'What? AC/DC', b'What_ AC_DC'), (b'Road Trip', b'Road Trip')):
        path(out, 256, b'%s/%s.m3u', b'/mnt/mmc/_explaylist_data', name)
        assert out.value == b'/mnt/mmc/_explaylist_data/' + file + b'.m3u'


def test_an_export_is_on_the_card_before_it_is_said_to_be(fw):
    log = []
    fw.mock('exportPlayList', lambda *a: log.append(a[:3]) or -2)
    fw.mock('fw_system', lambda cmd, *_: log.append(C.string_at(cmd)) or 0)
    assert fw.fn('ringnav_export', C.c_int, C.c_int, C.c_void_p, C.c_void_p)(1, 0x10, 0x20) == -2  # stock's own result
    assert log == [(1, 0x10, 0x20), b'sync']


def test_quad(fw):
    quad = fw.fn('playlist_art__quad', C.c_uint, C.c_uint, C.c_uint)
    cells = {k: [quad(k, i) for i in range(4)] for k in (1, 2, 3, 4)}
    assert cells == {1: [0, 0, 0, 0], 2: [0, 1, 1, 0], 3: [0, 1, 2, 0], 4: [0, 1, 2, 3]}


class ListHash(C.Structure):
    _fields_ = [('cd_num', C.c_int), ('hash', C.c_uint), ('songs', C.c_uint)]


class Lists(C.Structure):
    _fields_ = [('at', ListHash * 128), ('slot', C.c_ubyte * 101), ('n', C.c_int)]


def test_one_pass_hashes_each_playlist_as_its_own_query(fw):
    """playlist_art_refresh's rows (id, cd_num, fileurl), every playlist's in rowid order, give each
    playlist the hash its own query (song_row) gives, which names its art, and its count, Cover Flow's
    caption."""
    row = fw.fn('playlist_art__list_row', C.c_int, C.c_void_p, C.c_int, ROW, ROW)
    rows = [('101', '3', '/a.flac'), ('102', '5', '/c.flac'), ('103', '9', '/a.flac'), ('104', '3', '/b.flac')]
    t = Lists()
    at = t.at
    for r in rows:
        assert row(C.byref(t), 3, (C.c_char_p * 3)(*(x.encode() for x in r)), None) == 0
    assert t.n == 3
    for i, cd in enumerate(('3', '5', '9')):
        mine = [(r[0], r[2]) for r in rows if r[1] == cd]
        assert t.slot[int(cd)] == i + 1
        assert at[i].cd_num == int(cd) and at[i].hash == songs(fw, mine).hash and at[i].songs == len(mine)
    t.n = 128  # full: a further playlist's rows are left out, not hashed into the last one's
    assert row(C.byref(t), 3, (C.c_char_p * 3)(b'105', b'11', b'/d.flac'), None) == 0
    assert t.n == 128 and at[127].cd_num == 0 and at[127].hash == 0 and at[127].songs == 0


class Pl(C.Structure):  # playlist_art.c's pl
    _fields_ = [('jobs', C.c_void_p), ('total', C.c_int), ('done', C.c_int), ('told', C.c_int), ('idle', C.c_int),
                ('running', C.c_int), ('cancel', C.c_int), ('thread', C.c_ulong), ('timer', C.c_uint),
                ('lists', C.c_void_p), ('want_lists', C.c_int), ('fresh', C.c_void_p)]


@pytest.fixture(scope='module')
def messy(tmp_path_factory):
    """test/fw/messy_playlists.py's table: its path and each playlist's rows in id order."""
    path = tmp_path_factory.mktemp('messy') / 'database.db'
    return path, messy_playlists.build(str(path))


def test_a_playlist_of_20k_albums_keeps_64_and_hashes_every_song(fw, messy):
    """PL_ALBUMS: the 2x2 picks from the first 64 albums by id, so the dedup, the heap and the pick stay
    bounded; the hash and count still cover every song, so the art's name is the same as the UI's."""
    rows = messy[1][1]
    whole = songs(fw, rows)
    assert whole.n == 64 and whole.songs == 20000 and whole.hash == songs(fw, [r[:2] for r in rows]).hash


def test_a_cancel_stops_the_read(fw):
    """A join waiting on Return: the worker's read stops at the next row, nothing named or marked."""
    row = fw.fn('playlist_art__song_row', C.c_int, C.c_void_p, C.c_int, ROW, ROW)
    pl = fw.var('playlist_art__pl', Pl)
    b = Batch(n=1, left=256 << 10)
    b.at[0] = Songs(2166136261, 0, None, 0, 3)
    s = b.at[0]
    v = (C.c_char_p * 6)(b'101', b'/a.flac', b'A', b'X', b'', b'3')
    pl.cancel = 1
    assert row(C.byref(b), 6, v, None) == 1 and s.songs == 0
    pl.cancel = 0
    assert row(C.byref(b), 6, v, None) == 0 and s.songs == 1 and s.n == 1
    other = (C.c_char_p * 6)(b'102', b'/b.flac', b'B', b'Y', b'', b'4')
    assert row(C.byref(b), 6, other, None) == 0 and s.songs == 1  # another playlist's row: dropped


SOURCE = (pathlib.Path(__file__).parents[2] / 'patch/playlist_art.c').read_text()
PL_HASHES = host.tools_build.need(re.search(r'#define PL_HASHES (".*")', SOURCE), 'No PL_HASHES')[1][1:-1]
PL_PAGE = int(host.tools_build.need(re.search(r'#define PL_PAGE (\d+)', SOURCE), 'No PL_PAGE')[1])


def test_the_refresh_reads_a_page_of_rows_in_rowid_order_with_no_sort():
    """PL_HASHES on stock's schema (no index on cd_num): rows past the last id read, no TEMP B-TREE, so no
    sort and no spill of a big table to /tmp (tmpfs, the Q2's RAM), and a page reads PL_PAGE rows, not
    the table."""
    db = sqlite3.connect(':memory:')
    db.execute(messy_playlists.DDL)
    plan = ' '.join(str(r[-1]) for r in db.execute('explain query plan ' + PL_HASHES % 100))
    assert 'TEMP B-TREE' not in plan and 'INTEGER PRIMARY KEY (rowid>?)' in plan and f'order by id limit {PL_PAGE}' in PL_HASHES


def all_rows(by_cd):
    """Every song row as PL_HASHES gives it: (id, cd_num, fileurl) in id order."""
    rows = [(r[0], cd, r[1]) for cd, songs in by_cd.items() for r in songs]
    return sorted(rows, key=lambda r: int(r[0]))


def text(x):
    return x.encode() if isinstance(x, str) else x


def test_one_pass_in_id_order_hashes_each_messy_playlist_as_its_own_query(fw, messy):
    """The refresh's rows interleave the playlists: each still gets its own query's hash and count, and
    junk cd_nums (NULL, -1, 999), no playlist's, take no slot."""
    row = fw.fn('playlist_art__list_row', C.c_int, C.c_void_p, C.c_int, ROW, ROW)
    by_cd = messy[1]
    t = Lists()
    at = t.at
    for id_, cd, url in all_rows(by_cd):
        v = (C.c_char_p * 3)(id_.encode(), None if cd is None else str(cd).encode(), text(url))
        assert row(C.byref(t), 3, v, None) == 0
    assert t.n == 101  # the 101 playlists alone, cd 0 among them
    assert all(slot and at[slot - 1].cd_num == cd for cd, slot in enumerate(t.slot))
    got = {at[i].cd_num: (at[i].hash, at[i].songs) for i in range(t.n)}
    for cd, songs_ in by_cd.items():
        if cd is None or not 0 <= cd <= 100:
            assert cd not in got
            continue
        mine = songs(fw, [r[:2] for r in songs_])
        assert got[cd] == (mine.hash, len(songs_)), cd
    t.n = 128  # full: those it has go on counting
    v = (C.c_char_p * 3)(b'99999', b'4', b'/x.flac')
    before = got[4][1]
    assert row(C.byref(t), 3, v, None) == 0 and next(at[i].songs for i in range(101) if at[i].cd_num == 4) == before + 1
    assert row(C.byref(t), 3, (C.c_char_p * 3)(b'99998', b'777', b'/y.flac'), None) == 0  # no playlist's
    assert all(at[i].cd_num != 777 for i in range(128))


def real_sqlite(fw, path, each=None):
    """playlist_art.c's SQLite calls on the real library at path; each(sql) runs before each statement."""
    lib = C.CDLL(ctypes.util.find_library('sqlite3'))
    lib.sqlite3_open.argtypes = [C.c_char_p, C.c_void_p]
    lib.sqlite3_exec.argtypes = [C.c_void_p] * 5
    lib.sqlite3_close.argtypes = [C.c_void_p]
    lib.sqlite3_status64.argtypes = [C.c_int, C.POINTER(C.c_int64), C.POINTER(C.c_int64), C.c_int]
    sqls = []
    def exec_(db, sql, cb, ctx, err, *_):
        sqls.append(C.string_at(sql))
        if each:
            each(sqls[-1])
        return lib.sqlite3_exec(db, sql, cb, ctx, err)
    fw.mock('sqlite3_open', lambda name, db, *_: lib.sqlite3_open(str(path).encode(), db))
    fw.mock('sqlite3_exec', exec_)
    fw.mock('sqlite3_close', lambda db, *_: lib.sqlite3_close(db))
    return lib, sqls


def refresh(fw):
    """The worker's refresh (query with PL_HASHES through list_row): its result and table."""
    t = Lists()
    at = t.at
    query = fw.fn('playlist_art__query', C.c_int, C.c_char_p, C.c_void_p, C.c_void_p)
    ok = query(PL_HASHES.encode(), C.cast(fw.lib.playlist_art__list_row, C.c_void_p), C.byref(t))
    return ok, t, at


def test_refresh_publishes_only_complete_reads_and_notifies_changed_playlists(fw, tmp_path):
    path = tmp_path / 'database.db'
    db = sqlite3.connect(path, isolation_level=None)
    db.execute(messy_playlists.DDL)
    db.executemany('insert into playlist (id, cd_num, fileurl) values (?, ?, ?)',
                   [(101, 100, '/a'), (102, 0, '/b'), (103, 35, '/c')])
    real_sqlite(fw, path)
    read = fw.fn('playlist_art__pl_lists', None)
    poll = fw.fn('playlist_art__playlist_art_poll', None)
    count = fw.fn('playlist_songs', C.c_uint, C.c_int)
    notices = []
    ready = C.CFUNCTYPE(None, C.c_int)(lambda cd: notices.append((cd, count(cd))))
    fw.var('playlist_art_ready', C.c_void_p).value = C.cast(ready, C.c_void_p).value
    read()
    assert count(0) == count(100) == 0  # the worker has published, the UI has yet to take it
    poll()
    assert notices == [(100, 1), (0, 1), (35, 1)]
    notices.clear()
    db.execute('delete from playlist where cd_num=0')
    db.execute("update playlist set fileurl='/d' where cd_num=100")
    db.execute("insert into playlist (id, cd_num, fileurl) values (104, 9, '/e')")
    read()
    poll()
    assert notices == [(100, 1), (9, 1), (0, 0)]
    assert count(-1) == count(101) == 0
    notices.clear()
    db.execute('drop table playlist')
    read()
    poll()
    assert not notices and count(35) == count(100) == 1
    db.close()


def test_the_refresh_s_sqlite_heap_stays_small(fw, messy):
    """query() sets a 64-page cache before its statements: the whole messy table's refresh, through real
    SQLite, peaks under 1 MB of SQLite heap (no pragma: the default 2 MB cache fills)."""
    path, by_cd = messy
    lib, sqls = real_sqlite(fw, path)
    cur, high = C.c_int64(), C.c_int64()
    lib.sqlite3_status64(0, C.byref(cur), C.byref(high), 1)  # SQLITE_STATUS_MEMORY_USED, its highwater reset
    ok, t, _ = refresh(fw)
    lib.sqlite3_status64(0, C.byref(cur), C.byref(high), 0)
    assert ok == 1 and sqls[0].lower() == b'pragma cache_size=64' and t.n == 101
    assert high.value - cur.value < 1 << 20, high.value
    print(f'refresh of {sum(map(len, by_cd.values()))} rows: SQLite heap peak {(high.value - cur.value) // 1024} KB')


def test_a_writer_commits_between_two_pages_of_a_read(fw, messy, tmp_path):
    """The read holds SQLite's shared lock for one page of PL_PAGE rows, a statement each, and none between:
    a writer that won't wait at all (stock's Import, say) commits before every page, and the read still
    hashes every playlist as a read of the table alone does."""
    path = tmp_path / 'database.db'
    path.write_bytes(messy[0].read_bytes())
    writer = sqlite3.connect(path, timeout=0, isolation_level=None)
    writer.execute('create table w(x)')
    pages = []
    def write(sql):
        if sql.startswith(b'select id,cd_num'):
            m = re.search(rb'id>(\d+) order by id limit (\d+)$', sql)
            assert m and int(m[2]) == PL_PAGE, sql
            lo = int(m[1])
            assert not pages or lo > pages[-1]
            pages.append(lo)
            writer.execute('insert into w values (?)', (lo,))  # sqlite3.OperationalError: locked, if the read held on
    real_sqlite(fw, path, write)
    ok, t, at = refresh(fw)
    rows = sum(map(len, messy[1].values()))
    assert ok == 1 and len(pages) == rows // PL_PAGE + 1 and writer.execute('select count(*) from w').fetchone()[0] == len(pages)
    real_sqlite(fw, messy[0])
    alone, u, at2 = refresh(fw)
    assert alone == 1 and t.n == u.n == 101
    assert [(at[i].cd_num, at[i].hash, at[i].songs) for i in range(101)] == [(at2[i].cd_num, at2[i].hash, at2[i].songs) for i in range(101)]


def test_usb_storage_stops_the_art_worker_before_stock_hands_over_the_card(fw):
    """A first build may hold card files (ffmpeg, an fopen) and write .coverflow while the PC owns the
    card: USB Storage joins the worker before stock's page."""
    pl = fw.var('playlist_art__pl', Pl)
    pl.running, pl.thread = 1, 0x77
    order: list = []
    fw.mock('fw_pthread_join', lambda t, *_: order.append(('join', t, pl.cancel)) and 0)
    fw.mock('stock_usbmode_trampoline', lambda *_: order.append(('stock', pl.running)) or 3)
    assert fw.fn('ringnav_usbmode', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p)(None, None, None, None) == 3
    assert order == [('join', 0x77, 1), ('stock', 0)] and pl.cancel == 0


def test_a_playlist_of_huge_tags_keeps_a_small_heap(fw, messy):
    """cd 2: 500 albums with 4 KB tags and 800-byte non-UTF-8 fileurls; the worker keeps 64 albums' fileurls
    (about 52 KB), not 500 (400 KB), and the tags none."""
    libc = C.CDLL(None)
    libc.mallinfo2.restype = Mallinfo2
    rows = messy[1][2]
    before = libc.mallinfo2().uordblks
    s = songs(fw, rows)
    grown = libc.mallinfo2().uordblks - before
    assert s.n == 64 and s.songs == 5000 and grown < 128 << 10, grown
    print(f'cd 2 (500 albums, 4 KB tags, 800-byte urls): {s.n} albums kept, heap +{grown // 1024} KB')


def read_songs(fw, *cds):
    b = Batch()
    jobs = (Job * len(cds))(*(Job(cd_num=cd) for cd in cds))
    read = fw.fn('playlist_art__songs', C.c_int, C.c_void_p, C.c_void_p, C.c_int)
    assert read(C.byref(b), jobs, len(cds)) == 1
    return b


def test_ids_far_apart_cost_no_empty_pages(fw, tmp_path):
    """Stock's import gives new songs max(id)+1, so ids grow with every sync: rows read from the last id, a
    page of rows a statement, cost one statement however far apart their ids are, and a playlist's own
    read pages the same way."""
    path = tmp_path / 'database.db'
    db = sqlite3.connect(path)
    db.execute(messy_playlists.DDL)
    db.executemany('insert into playlist (id, cd_num, fileurl) values (?, ?, ?)',
                   [(101, 3, '/a.flac'), (2_000_000, 3, '/b.flac'), (9_000_000, 4, '/c.flac')])
    db.commit()
    _, sqls = real_sqlite(fw, path)
    ok, t, at = refresh(fw)
    assert ok == 1 and t.n == 2 and [(at[i].cd_num, at[i].songs) for i in range(2)] == [(3, 2), (4, 1)]
    assert [q for q in sqls if q.startswith(b'select')] == [(PL_HASHES % 100).encode()]
    del sqls[:]
    assert read_songs(fw, 3).at[0].songs == 2
    assert len([q for q in sqls if q.startswith(b'select')]) == 1


def test_a_playlist_s_own_read_pages_every_row(fw, messy):
    """songs(): cd_num is filtered in song_row, not in the SQL, so each statement covers PL_PAGE rows of the
    table (a limit over cd_num's rows alone, with no index, would scan to the table's end under one lock,
    and a cancel would wait it out), and the hash and count are its own rows' still."""
    _, sqls = real_sqlite(fw, messy[0])
    s = read_songs(fw, 3).at[0]
    selects = [q for q in sqls if q.startswith(b'select')]
    rows = sum(map(len, messy[1].values()))
    assert len(selects) == rows // PL_PAGE + 1 and not any(b'cd_num=' in q for q in selects)
    mine = songs(fw, messy[1][3])
    assert (s.hash, s.songs, s.cd_num) == (mine.hash, mine.songs, 3) and s.songs == len(messy[1][3])


ART = '/mnt/mmc/.coverflow'


def test_a_refresh_makes_the_art_folder_before_its_worker_starts(fw):
    """Cover Flow's build makes .coverflow too, but a card that never opened Cover Flow has it from here alone: the
    worker ends at once where the folder is missing."""
    order = []
    fw.mock('fw_mkdir', lambda path, *_: order.append(C.string_at(path).decode()) or 0)
    fw.mock('fw_pthread_create', lambda *_: order.append('worker') or 0)
    fw.fn('playlist_art_refresh', None)()
    assert order == [ART, 'worker']


def waiting(fw, *cds):
    """Queue before the worker starts. Missing tracks leave an empty marker for each finished read."""
    pl = fw.var('playlist_art__pl', Pl)
    pl.running = 1
    queue = fw.fn('playlist_art__pl_queue', None, C.c_int, C.c_char_p, C.c_uint)
    for cd in cds:
        queue(cd, str(cd).encode(), 2166136261)
    card = Card(fw, {ART: b''})
    fw.mock('fw___xstat', lambda *_: -1)
    def room(path, fs, *_):
        words = (C.c_uint * 32).from_address(fs)
        words[1], words[7] = 4096, 65536
    fw.mock('fw_statfs', room)
    return pl, (Job * 128).from_address(pl.jobs), card


def playlist_db(path, rows):
    db = sqlite3.connect(path, timeout=0, isolation_level=None)
    db.execute(messy_playlists.DDL)
    db.execute('begin')
    db.executemany('insert into playlist(id, cd_num, fileurl) values (?, ?, ?)',
                   ((101 + i, cd, url) for i, (cd, url) in enumerate(rows)))
    db.commit()
    return db


def work(fw):
    fw.mock('cf_syscall', lambda *_: -1)  # leave the worker's priority alone
    fw.fn('playlist_art__pl_worker', C.c_void_p, C.c_void_p)(None)


def test_twenty_waiting_jobs_share_five_reads_and_release_the_lock_after_each_page(fw, tmp_path):
    path = tmp_path / 'database.db'
    rows = [(i % 20, f'/{i}/a.flac') for i in range(10000)]
    writer = playlist_db(path, rows)
    writer.execute('create table w(done)')
    pl, jobs, card = waiting(fw, *range(20))
    tried = []
    def access(path, *_):
        name = C.string_at(path).decode()
        if name.endswith('.flac'):
            tried.append(name)
        return name not in card.files
    fw.mock('fw_access', access)
    def write(sql):
        if sql.startswith(b'select'):
            writer.execute('insert into w values (?)', (pl.done,))  # no busy timeout
    _, sqls = real_sqlite(fw, path, write)
    work(fw)
    pages = len(rows) // PL_PAGE + 1
    assert pl.done == 20 and pl.idle and len([q for q in sqls if q.startswith(b'select')]) == 5 * pages
    assert writer.execute('select done, count(*) from w group by done').fetchall() == [(i, pages) for i in range(0, 20, 4)]
    assert tried == [url for cd in range(20) for _, url in rows[cd::20][:64]]
    for cd in range(20):
        h = fnv1a(b''.join(url.encode() + b'\0' for _, url in rows[cd::20]))
        assert (jobs[cd].read, jobs[cd].songs, jobs[cd].hash) == (1, 500, h)
        assert card.files[f'{ART}/pl_{cd}_{h:08x}.jpg'] == b''


def test_one_job_starts_alone_and_the_next_gets_its_own_whole_read(fw, tmp_path):
    path = tmp_path / 'database.db'
    playlist_db(path, [(3, '/first'), (4, '/next')])
    pl, jobs, _ = waiting(fw, 3)
    starts = []
    def append(sql):
        if sql.startswith(b'select'):
            starts.append(pl.done)
            fw.fn('playlist_art__pl_queue', None, C.c_int, C.c_char_p, C.c_uint)(4, b'4', 2166136261)
    real_sqlite(fw, path, append)
    work(fw)
    assert starts == [0, 1] and pl.done == 2 and [j.songs for j in jobs[:2]] == [1, 1]


@pytest.mark.parametrize('change', ['refresh', 'cancel', 'fail'])
def test_a_change_between_pages_of_a_shared_read(fw, tmp_path, change):
    path = tmp_path / 'database.db'
    writer = playlist_db(path, [(3, '/a'), (4, '/b')] + [(5, '/c')] * PL_PAGE)
    pl, jobs, card = waiting(fw, 3, 4)
    pages = []
    def edit(sql):
        if not sql.startswith(b'select id,fileurl'):
            return
        pages.append(pl.done)
        if len(pages) == 2:
            if change == 'cancel':
                pl.cancel = 1
            elif change == 'fail':
                writer.execute('drop table playlist')
            else:
                writer.execute("update playlist set fileurl='/new' where id in (101,102)")
                pl.want_lists = 1
    real_sqlite(fw, path, edit)
    work(fw)
    assert pages[:2] == [0, 0]
    if change == 'refresh':
        h = fnv1a(b'/new\0')
        assert pages == [0, 0, 1, 1] and jobs[1].hash == h and f'{ART}/pl_4_{h:08x}.jpg' in card.files
        fw.fn('playlist_art__playlist_art_poll', None)()
        at = Lists.from_address(pl.lists).at
        assert [(x.cd_num, x.hash) for x in at[:2]] == [(3, h), (4, h)]  # first job cannot undo the refresh
    else:
        assert card.files == {ART: b''} and not any(j.read or j.made for j in jobs[:2])
        assert pl.cancel == (change == 'cancel')


def test_a_repair_commit_drops_the_waiting_jobs_old_paths_before_the_ui_poll(fw, tmp_path):
    path = tmp_path / 'database.db'
    writer = playlist_db(path, [(3, '/a'), (4, '/old')])
    pl, jobs, card = waiting(fw, 3, 4)
    _, sqls = real_sqlite(fw, path)
    changed = fw.fn('playlist_art_changed', None)
    def repair(name, mode, *_):
        if C.string_at(mode) == b'w' and b'/pl_3_' in C.string_at(name):  # first marker, after the shared read
            writer.execute("update playlist set fileurl='/new' where cd_num=4")
            changed()
        return card.fopen(name, mode)
    fw.mock('fw_fopen', repair)
    work(fw)
    h = fnv1a(b'/new\0')
    assert pl.done == 2 and jobs[1].hash == h and f'{ART}/pl_4_{h:08x}.jpg' in card.files
    assert len([q for q in sqls if q.startswith(b'select id,fileurl')]) == 2 and not pl.fresh


def test_a_picture_arriving_during_collection_and_an_existing_collage_win(fw, tmp_path):
    path = tmp_path / 'database.db'
    playlist_db(path, [(cd, f'/{cd}') for cd in range(4)])
    pl, jobs, card = waiting(fw, 0, 1, 2, 3)
    def stat(version, path, st, *_):
        if not C.string_at(path).endswith(b'/1.jpg'):
            return -1
        words = (C.c_uint * 36).from_address(st)
        words[5], words[12], words[16] = 0o100644, 1000, 42
        return 0
    def picture(sql):
        if sql.startswith(b'select'):
            fw.mock('fw___xstat', stat)
            h = fw.fn('playlist_art__picture', C.c_uint, C.c_char_p, C.c_void_p)(b'1', C.create_string_buffer(600))
            card.files[f'{ART}/plc_1_{h:08x}.jpg'] = b'picture'
    hashes = [fnv1a(f'/{cd}\0'.encode()) for cd in range(4)]
    paths = [f'{ART}/pl_{cd}_{h:08x}.jpg' for cd, h in enumerate(hashes)]
    card.files[paths[2]] = b'collage'
    _, sqls = real_sqlite(fw, path, picture)
    work(fw)
    assert pl.done == 4 and len([q for q in sqls if q.startswith(b'select')]) == 1
    assert [j.read for j in jobs[:4]] == [1, 0, 1, 1]
    assert [card.files.get(p) for p in paths] == [b'', None, b'collage', b'']


def ffmpeg(fw, end):
    """Each ffmpeg forked runs to its own exit; end() gives its wait status."""
    fw.mock('fw_fork', lambda *_: 1234)
    def wait(pid, status, *_):
        C.c_int.from_address(status).value = end()
        return pid
    fw.mock('fw_waitpid', wait)


def own_picture(fw, card, w=640, h=480, title='3'):
    """Playlist 3's own picture, a PNG whose header says w x h: its path, and its art files' name without a suffix."""
    path = f'/mnt/mmc/_explaylist_data/{title}.png'
    card.files[path] = b'\x89PNG\r\n\x1a\n' + struct.pack('>I4sII', 13, b'IHDR', w, h)
    def stat(version, name, st, *_):
        if card.name(name) != path:
            return -1
        words = (C.c_uint * 36).from_address(st)
        words[5], words[12], words[16] = 0o100644, 24, 42
        return 0
    fw.mock('fw___xstat', stat)
    key = fw.fn('playlist_art__picture', C.c_uint, C.c_char_p, C.c_void_p)(title.encode(), C.create_string_buffer(600))
    return path, f'{ART}/plc_3_{key:08x}'


@pytest.mark.parametrize('lost', ['worker', 'card'])
def test_losing_a_card_or_stopping_mid_album_leaves_no_marker(fw, lost):
    pl, _, card = waiting(fw, 3)
    paths = ['/a/one.flac', '/b/two.flac', '/c/three.flac']
    for path in paths:
        card.files[path] = b'song'
    batch = songs(fw, [(str(i), path) for i, path in enumerate(paths)])
    made = []

    def extract(track, dst, *_):
        made.append(card.name(track))
        card.files[card.name(dst)] = b'cover'
        if len(made) == 1:
            return 1
        if lost == 'worker':
            pl.cancel = 1
        else:
            del card.files[ART]
        return 0

    fw.mock('toolsGetAlbumCover', extract)
    fw.mock('fw_fork', lambda *_: -1)
    four = fw.fn('playlist_art__four', C.c_int, C.c_void_p, C.c_char_p, C.c_uint)
    assert not four(C.byref(batch), f'{ART}/pl_3'.encode(), 0)
    assert made == paths[:2] and not any(name.startswith(ART + '/') for name in card.files)


@pytest.mark.parametrize('w, h', [(0, 480), (640, 0)])
def test_a_picture_with_no_width_or_height_gives_way_to_the_2x2_without_an_ffmpeg(fw, tmp_path, w, h):
    path = tmp_path / 'database.db'
    playlist_db(path, [(3, '/a')])
    _, _, card = waiting(fw, 3)
    _, at = own_picture(fw, card, w, h)
    real_sqlite(fw, path)
    ffmpeg(fw, lambda: 1 << 8)
    work(fw)
    key = fnv1a(b'/a\0')
    assert not fw.calls('fw_fork')
    assert card.files[at + '.jpg'] == card.files[f'{ART}/pl_3_{key:08x}.jpg'] == b''


@pytest.mark.parametrize('meanwhile', ['nothing', 'gone unread', 'stopped', 'picture gone', 'folder gone'])
def test_only_a_picture_ffmpeg_refuses_is_marked_not_one_gone_or_stopped_meanwhile(fw, tmp_path, meanwhile):
    """An empty file keeps a picture ffmpeg refuses from being tried at every ask. A picture gone before its header
    is read or while ffmpeg runs, the art folder gone, or a stop (here just as ffmpeg finishes the picture) says
    nothing against it: no file of its art is left, so a later ask tries it again."""
    path = tmp_path / 'database.db'
    playlist_db(path, [(3, '/a')])
    pl, _, card = waiting(fw, 3)
    src, at = own_picture(fw, card)
    real_sqlite(fw, path)
    gone = {'picture gone': src, 'folder gone': ART}
    def end():
        if meanwhile == 'stopped':
            pl.cancel = 1
            card.files[at + '.tmp.jpg.ff'] = b'jpg'
            return 0
        if meanwhile in gone:
            del card.files[gone[meanwhile]]
        return 1 << 8
    ffmpeg(fw, end)
    fw.mock('toolsThumbSpecCover', lambda big, small, *_: card.files.__setitem__(card.name(small), b'small') or 1)
    if meanwhile == 'gone unread':
        del card.files[src]
    work(fw)
    assert len(fw.calls('fw_fork')) == (meanwhile != 'gone unread')
    left = {name: data for name, data in card.files.items() if name.startswith(at)}
    assert left == ({at + '.jpg': b''} if meanwhile == 'nothing' else {})


@pytest.mark.parametrize('fails', ['thumbnail', '_s.jpg', '.jpg'])
def test_art_whose_small_copy_or_name_fails_leaves_no_file(fw, fails):
    """The big file's name means both sizes are there. When the small copy can't be made, or either can't take its
    name, neither size stays on the card, nor a temporary file to take its space."""
    at = f'{ART}/pl_3_00000001'
    card = Card(fw, {ART: b'', at + '.tmp.jpg': b'2x2'})
    def thumbnail(big, small, *_):
        card.files[card.name(small)] = b'small'  # stock leaves a part of one it fails
        return fails != 'thumbnail'
    fw.mock('toolsThumbSpecCover', thumbnail)
    ffmpeg(fw, lambda: 1 << 8)
    fw.mock('fw_rename', lambda old, new, *_: -1 if card.name(new) == at + fails else card.rename(old, new))
    publish = fw.fn('playlist_art__publish', C.c_int, C.c_char_p, C.c_void_p)
    assert publish(at.encode(), C.byref(C.c_uint(10000))) == 0 and card.files == {ART: b''}


def test_the_card_fills_after_the_first_job_of_a_shared_read(fw, tmp_path):
    path = tmp_path / 'database.db'
    playlist_db(path, [(0, '/a'), (1, '/b')])
    pl, jobs, card = waiting(fw, 0, 1)
    def room(path, fs, *_):
        words = (C.c_uint * 32).from_address(fs)
        words[1], words[7] = 4096, 65536 if len(card.files) == 1 else 0
    fw.mock('fw_statfs', room)
    real_sqlite(fw, path)
    work(fw)
    assert pl.cancel and pl.done == 1 and jobs[0].read and not jobs[1].read and len(card.files) == 2
    fw.fn('playlist_art__playlist_art_poll', None)()
    assert not fw.calls('fw_pthread_create')  # no worker again and again on a full card
    assert (pl.total, pl.cancel) == (0, 0)  # the second job is dropped, and a later ask starts afresh


@pytest.mark.parametrize('asked', ['playlist', 'refresh'])
def test_an_ask_as_the_worker_ends_starts_another(fw, asked):
    """A worker that found nothing left counts as running until the poll joins it, so an ask in between starts none.
    The poll does, or the playlist would stay without its art, or the list without its songs, until asked again."""
    pl = fw.var('playlist_art__pl', Pl)
    pl.running = pl.idle = 1
    if asked == 'playlist':
        fw.fn('playlist_art__pl_queue', None, C.c_int, C.c_char_p, C.c_uint)(3, b'3', 2166136261)
    else:
        fw.fn('playlist_art_refresh', None)()
    assert not fw.calls('fw_pthread_create')
    fw.fn('playlist_art__playlist_art_poll', None)()
    assert len(fw.calls('fw_pthread_join')) == len(fw.calls('fw_pthread_create')) == 1
    assert (pl.total, pl.want_lists) == ((1, 0) if asked == 'playlist' else (0, 1))  # the ask, kept for it


@pytest.mark.parametrize('cds, length, reads', [((0, 1), 3000, 3), ((0,), 4100, 1), ((0, 1), 4100, 3)])
def test_only_shared_reads_limit_the_total_bytes_of_album_paths(fw, tmp_path, cds, length, reads):
    path = tmp_path / 'database.db'
    playlist_db(path, [(cd, f'/{i}/' + 'a' * length) for i in range(64) for cd in cds])
    pl, jobs, _ = waiting(fw, *cds)
    _, sqls = real_sqlite(fw, path)
    work(fw)
    assert len([q for q in sqls if q.startswith(b'select')]) == reads
    assert pl.done == len(cds) and [(j.read, j.songs) for j in jobs[:pl.done]] == [(1, 64)] * len(cds)


def test_a_row_whose_art_is_gone_shows_the_placeholder(fw):
    """A playlist emptied, or left with albums without art: its row's re-ask finds no art (playlist_art 0)
    and its image goes back to stock's placeholder, never left on the old 2x2."""
    art, name = 0x5a, C.create_string_buffer(b'0')
    title, rec = C.create_string_buffer(b'Mix'), C.create_string_buffer(0x60)
    struct.pack_into('<i', rec, O['REC_DISC'], 3)
    struct.pack_into('<Q', rec, O['REC_TITLE'], C.addressof(title))
    fw.var('fw_ctx_p_deque_playlist', C.c_uint).value = Deques(fw).new([C.addressof(rec)])
    fw.mock('widget_lookup', lambda w, n, *_: art)
    fw.mock('widget_get_visible', lambda w, *_: 1)
    fw.mock('widget_get_prop_str', lambda w, n, *_: C.addressof(name))
    fw.mock('fw___xstat', lambda *_: -1)  # no picture of its own
    shown = []
    fw.mock('image_base_set_image', lambda w, image, *_: shown.append((w, C.string_at(image))))
    asked = C.c_int(1)
    fw.fn('playlists__pl_art_row', None, C.c_void_p, C.c_void_p)(0x77, C.byref(asked))
    assert shown == [(art, b'playlist_default')]
