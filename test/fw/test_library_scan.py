"""Update Library's quick scan (library_scan.c), over a real SQLite library and a card of files. Stock's walk and
insert are stand-ins with stock's transactions (0x5de02c); test/patch.py runs stock's own walk."""
import ctypes as C
import sqlite3
import struct

import pytest

import faults
from conftest import O, Files, claim, high_halves
from test_coverflow import OGG_TAGS_MAX, SONGTABLE, ogg
from test_nav_display_library import Config, Ui, button_of, titles
from test_nav_painters import mapped
from test_playlist_art import real_sqlite

NAME, PATH = (h for h in high_halves(2))
NAME_AT, PATH_AT = NAME << 32, PATH << 32 | NAME
ROOT, STAMPS = '/mnt/mmc', '/mnt/data/q2-scan'
MAGIC = b'Q2SCAN2\0'
MOUNTS, MOUNTED = '/proc/mounts', b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'


class Library:
    """card: path -> [size, mtime, title] and nanoseconds, or for a sheet's image a list of [start, end, year, title]
    rows. walk lists it."""
    def __init__(self, fw, db):
        self.fw, self.path, self.card, self.files = fw, db, {}, Files(fw, {MOUNTS: MOUNTED})
        self.disk = sqlite3.connect(db, isolation_level=None)
        self.disk.execute(SONGTABLE)
        for table in ('playlist', 'myfav'):
            self.disk.execute(SONGTABLE.replace('songtable', table))
        self.lib, self.sqls = real_sqlite(fw, db, self.before)
        self.real_exec = self.lib.sqlite3_exec
        self.lib.sqlite3_exec.argtypes = [C.c_void_p, C.c_char_p, C.c_void_p, C.c_void_p, C.c_void_p]
        self.refuse = self.stat_error = lambda *_: 0
        self.read, self.lookups, self.inserts, self.drops, self.unlisted, self.unread = [], 0, 0, 0, set(), set()
        self.stop_at = self.bad_insert = self.free = None
        self.during, self.dead, self.room, self.created, self.reads = lambda: None, False, 1, 777, []
        self.db = C.c_void_p.from_address(O['SHARED_DB'])
        self.db.value = None
        C.memset(O['SCAN_PENDING'], 0, 12)
        self.pending, self.songs = (C.c_int.from_address(O[k]) for k in ('SCAN_PENDING', 'SCAN_SONGS'))
        self.stop = C.c_byte.from_address(O['SCAN_STOP'])
        mock = fw.mock
        mock('sqlite3_exec', self.exec)
        mock('toolsInitDatabase', self.init)
        mock('toolsClearDbCount', lambda *_: C.memset(O['SCAN_PENDING'], 0, 12) and 0)
        mock('toolsLoadAllFile', self.walk)
        mock('toolsDatabaseCommit', self.close)
        mock('toolsGetUserStop', lambda *_: self.stop.value)
        mock('toolsGetFreeSpace', lambda *_: self.room)
        mock('toolsCheckItemExist', self.lookup)
        mock('toolsUpdateDbTable', lambda _, sql, *__: self.disk.executescript(C.string_at(sql).decode()) and 1)
        mock('ringnav_statx', self.statx)
        mock('taglib_file_new', lambda path, *_: C.string_at(path).decode() in self.card and 0x5000)
        mock('taglib_file_tag', lambda *_: 1)
        mock('toolsGetMusicInfo', self.info)
        mock('toolsHanziToPinyin', lambda s, key, *_: C.memmove(key, s, 8) and 0)
        mock('fw_open', self.open_)
        mock('fw_read', lambda fd, buf, n, *_: 0 if self.dead or buf % 4096 or n != 4096 else 4096)  # O_DIRECT's rule
        mock('fw_fflush', lambda *_: 0)
        mock('fw_fsync', lambda *_: 0)
        mock('fw_ferror', lambda *_: 0)
        self.record = C.create_string_buffer(0x60)
        self.refresh = fw.fn('ringnav_scan_refresh', C.c_int, C.c_void_p, C.c_char_p, C.c_int)

    def before(self, sql):
        pass

    def exec(self, db, sql, cb, ctx, err, *_):
        text = C.string_at(sql)
        self.sqls.append(text)
        if not db:
            return 21
        return self.refuse(text) or self.real_exec(db, text, cb, ctx, None)

    def sql(self, text):
        return self.exec(self.db.value, C.c_char_p(text.encode()), None, None, None)

    def init(self, db, table, drop, *_):
        if not self.db.value:
            handle = C.c_void_p()
            self.lib.sqlite3_open(str(self.path).encode(), C.byref(handle))
            self.db.value = handle.value
        if drop:
            self.drops += 1
            self.sql('drop table songtable')
            self.sql(SONGTABLE)
        return 1

    def close(self, *_):
        if self.pending.value > 0:
            self.sql('COMMIT;')
        self.pending.value = 0
        self.lib.sqlite3_close(self.db.value)
        self.db.value = None
        return 0

    def lookup(self, *_):
        self.lookups += 1
        return 0

    def info(self, props, out, path, *_):
        path = C.string_at(path).decode()
        self.read.append(path)
        title = self.card[path][2].encode()
        C.memmove(out + 0x280, title + b'\0', len(title) + 1)
        C.memmove(out + 0x680, struct.pack('<5i', 2000, 1, 2, 24 * bool(props), 96000 * bool(props)), 20)
        return 1

    def statx(self, fd, path, flags, mask, sx, *_):
        path = C.string_at(path).decode()
        if C.c_int(fd).value == 50:
            path = f'{ROOT}/{path}'
        error = self.stat_error(path)
        real = {p.lower(): p for p in self.card}.get(path.lower())  # as FAT
        if error or real is None:
            return error or 2
        size, time, *more = self.card[real] if not isinstance(self.card[real][0], list) else [1, 1]
        C.memset(sx, 0, 256)
        words = (C.c_uint * 64).from_address(sx)
        words[7], words[10], words[28], words[30] = 0o100644, size, time, more[1] if more[1:] else 0
        return 0

    def open_(self, path, flags, *_):
        path = C.string_at(path).decode()
        if path == ROOT:
            return -1 if self.dead == 'root' else 50
        assert path.startswith('/proc/self/fd/50/') and f'{ROOT}/{path[17:]}' in self.card
        self.reads.append(flags)
        return -1 if flags & 0x8000 and self.dead == 'direct' else 51

    def row(self, path, start=0, end=0, year=0, title=''):
        name = title.encode() or path.rsplit('/', 1)[1].encode()  # a CUE track's is its title (stock 0x5d7e34)
        C.memset(self.record, 0, 0x60)
        C.memmove(NAME_AT, name + b'\0', len(name) + 1)
        C.memmove(PATH_AT, path.encode() + b'\0', len(path.encode()) + 1)
        struct.pack_into('<Q', self.record, O['REC_NAME'], NAME_AT)
        # the path's high half, and each of the six tag texts', read as 8 bytes here: the path from its second byte
        struct.pack_into('<7I', self.record, O['REC_PATH'] + 4, *[PATH] * 7)
        struct.pack_into('<i', self.record, 0x30, year)
        struct.pack_into('<iii', self.record, O['REC_CUE_START'], start, end, self.created)
        return C.addressof(self.record)

    def listing(self):
        for path, value in sorted(self.card.items()):
            if path not in self.unlisted and '/.' not in path:
                yield from [(path, *r, 'Track')[:5] for r in value] if isinstance(value[0], list) else [(path, 0, 0, 0)]

    def walk(self, root, table, check, *_):
        assert check
        for n, (path, *cue) in enumerate(self.listing()):
            if self.stop.value > 0:
                return 0
            if not self.refresh(self.row(path, *cue), C.string_at(table), 0):
                self.insert(path, *cue)
            self.during()
            if n + 1 == self.stop_at:
                self.stop.value = 1
        return 1

    def insert(self, path, start, end, year, name=''):
        self.inserts += 1
        title, bits = f'cue {year}', 0
        if not (start or end):
            title, bits = '' if path in self.unread else self.card[path][2].replace("'", "''"), 24
            if not title:
                self.fw.fn('scan_untagged', None)()
            self.read.append(path)
        if not self.pending.value:
            self.sql('BEGIN;')
        bad = path == self.bad_insert
        quoted = path.replace("'", "''")
        name = name or quoted.rsplit('/', 1)[1]
        if bad or self.sql(f"insert into songtable values(NULL,'{name}','{quoted}','','','','{title}','','',"
                           f'{year},0,0,{start},{end},{self.created},0,{bits},0)'):
            self.sql('ROLLBACK;')
            self.pending.value = 0
            return
        self.pending.value += 1
        self.songs.value += 1
        if self.pending.value >= 100:
            self.sql('COMMIT;')
            self.pending.value = 0
            if self.free == 0:
                self.stop.value = 2

    def scan(self):
        self.read, self.sqls[:], self.inserts, self.lookups, self.drops = [], [], 0, 0, 0
        self.stop.value = 0
        assert self.fw.fn('coverflow_scan_all', C.c_int, C.c_char_p, C.c_void_p)(ROOT.encode(), 1) == 1
        assert not self.lookups and not self.db.value
        return self

    def rows(self, what='fileurl'):
        return sorted(r[0] for r in self.disk.execute(f'select {what} from songtable'))

    def stamps(self):
        data = self.files.files[STAMPS]
        assert data[:8] == MAGIC and (len(data) - 8) % 12 == 0
        keys = [k for k, _ in struct.iter_unpack('<QI', data[8:])]
        assert keys == sorted(keys)
        return len(keys)

    def wrote(self):
        return [s for s in self.sqls if s[:6].lower() in (b'insert', b'update', b'delete')]


@pytest.fixture
def lib(fw, tmp_path):
    claim(O['SHARED_DB'])
    saved = C.string_at(O['SHARED_DB'], 8), C.string_at(O['SCAN_PENDING'], 16)
    with mapped((NAME_AT, 0x1000), (PATH_AT & ~0xfff, 0x10000)):
        it = Library(fw, tmp_path/'database.db')
        it.card = {f'{ROOT}/A/{i}.flac': [100 + i, 5, f'Song {i}'] for i in range(5)}
        it.card[f"{ROOT}/It's/o'ne.mp3"] = [9, 9, "Don't"]
        yield it
    C.memmove(O['SHARED_DB'], saved[0], 8)
    C.memmove(O['SCAN_PENDING'], saved[1], 16)


def test_the_first_scan_is_full_and_the_next_reads_and_writes_nothing(lib):
    lib.scan()
    assert lib.drops == 1 and lib.inserts == 6 and lib.rows() == sorted(lib.card) and lib.stamps() == 6
    ids = lib.rows('id')
    lib.scan()
    assert not lib.drops and not lib.read and not lib.wrote() and lib.songs.value == 6
    assert lib.rows() == sorted(lib.card) and lib.rows('id') == ids and lib.stamps() == 6


def test_a_missing_or_old_stamp_header_skips_the_library_read(lib):
    for header in (None, b'Q2SCAN0\0', MAGIC[:-1]):
        if header is not None:
            lib.files.files[STAMPS] = header
        lib.scan()
        assert lib.drops == 1 and not any(sql.startswith(b'select id,fileurl') for sql in lib.sqls)


def test_a_scan_before_the_kana_fix_is_read_again(lib):
    lib.scan()
    lib.files.files[STAMPS] = b'Q2SCAN1\0' + lib.files.files[STAMPS][8:]
    lib.scan()
    assert lib.drops == 1 and sorted(lib.read) == sorted(lib.card) and lib.files.files[STAMPS][:8] == MAGIC


def test_scan_keys_still_match_q2scan2(lib):
    lib.card = {f'{ROOT}/Música/É.flac': [1, 1, 'Song'], f'{ROOT}/Disc.CUE': [[0, 98, 1990], [98, 0, 1990]]}
    lib.scan()
    keys = [k for k, _ in struct.iter_unpack('<QI', lib.files.files[STAMPS][8:])]
    assert keys == [0x18885258b0185317, 0x18885258b0c6d643, 0xde29ff15a0dc05ef]


def test_stamp_batches_keep_the_last_record_and_check_order_across_reads(lib):
    lib.card = {f'{ROOT}/{i:03}.flac': [1, 1, 'Song'] for i in range(129)}
    lib.scan()
    assert lib.stamps() == 129 and len(lib.fw.calls('fw_fwrite')) == 4  # header, 64, 64, 1
    lib.scan()
    assert not lib.read and not lib.wrote() and len(lib.fw.calls('fw_fread')) == 7  # plus EOF, and /proc/mounts once a scan
    data = lib.files.files[STAMPS]
    at = len(MAGIC) + 63 * 12
    lib.files.files[STAMPS] = data[:at] + data[at + 12:at + 24] + data[at:at + 12] + data[at + 24:]
    lib.scan()
    assert lib.drops == 1 and lib.stamps() == 129


@pytest.mark.parametrize('fail_at', [64, 1])
def test_a_short_stamp_write_discards_the_file(lib, fail_at):
    lib.card = {f'{ROOT}/{i:03}.flac': [1, 1, 'Song'] for i in range(65)}

    def write(data, size, count, f, *_):
        if size * count == 12 * fail_at:
            return 0
        return lib.files.fwrite(data, size, count, f)

    lib.fw.mock('fw_fwrite', write)
    lib.scan()
    assert len(lib.rows()) == 65 and not any(p.startswith(STAMPS) for p in lib.files.files)


def test_only_new_and_changed_files_are_read(lib):
    lib.scan()
    ids = dict(lib.disk.execute('select fileurl,id from songtable'))
    changed = f'{ROOT}/A/1.flac'
    lib.card[changed] = [100, 6, "It's new"]
    lib.card[f'{ROOT}/A/new.flac'] = [1, 1, 'New']
    del lib.card[f'{ROOT}/A/2.flac']
    lib.scan()
    assert sorted(lib.read) == [changed, f'{ROOT}/A/new.flac'] and lib.songs.value == 6 and lib.rows() == sorted(lib.card)
    row = lib.disk.execute('select id,name,time_create,bitdepth,samprate from songtable where fileurl=?', (changed,)).fetchone()
    assert row == (ids[changed], "It's new", 777, 24, 96000)
    lib.scan()
    assert not lib.read and not lib.wrote()


@pytest.mark.parametrize('now', [[101, 5, 'New'], [100, 6, 'New'], [100, 5, 'New', 1]], ids=['size', 'time', 'nanoseconds'])
def test_a_files_size_or_time_alone_tells_it_changed(lib, now):
    lib.scan()
    lib.created, lib.card[f'{ROOT}/A/0.flac'] = 778, now
    lib.scan()
    assert lib.read == [f'{ROOT}/A/0.flac'] and lib.disk.execute('select time_create from songtable where name="New"').fetchall() == [(778,)]


def test_changed_files_share_stocks_transactions(lib):
    lib.card = {f'{ROOT}/{i:04}.mp3': [1, 1, 'a'] for i in range(250)}
    lib.scan()
    for value in lib.card.values():
        value[1] = 2
    lib.scan()
    assert len(lib.read) == 250 and lib.sqls.count(b'BEGIN;') == 4 and lib.sqls.count(b'COMMIT;') == 3  # two batches, and the end's
    lib.scan()
    assert not lib.read


def test_a_sheet_added_edited_and_removed(lib):
    image = f'{ROOT}/A/image.flac'
    lib.card[image] = [1, 1, 'Image']
    lib.scan()
    lib.card[image] = [[0, 10, 1990], [10, 0, 1990]]
    lib.scan()
    assert lib.rows().count(image) == 2 and lib.disk.execute('select count(*) from songtable where time=0 and time_end=0 '
                                                             'and fileurl=?', (image,)).fetchone() == (0,)
    lib.scan()
    assert not lib.wrote()
    lib.card[image] = [[0, 10, 1991], [10, 20, 1990], [20, 0, 1990]]  # a tag, an end, one more
    lib.scan()
    assert sorted(lib.disk.execute('select time,time_end,year from songtable where fileurl=?', (image,))) == \
        [(0, 10, 1991), (10, 20, 1990), (20, 0, 1990)]
    assert sum(s.startswith(b'update') for s in lib.sqls) == 1 and not lib.read
    lib.card[image] = [1, 1, 'Image']
    lib.scan()
    assert lib.rows().count(image) == 1 and lib.read == [image]


def test_a_tracks_new_title_keeps_its_row(lib):
    """Stock lists an album's CUE tracks, which have no number, by row."""
    image = f'{ROOT}/A/image.flac'
    lib.card[image] = [[0, 10, 1990, 'One'], [10, 0, 1990, 'Two']]
    lib.scan()
    ids = lib.rows('id')
    lib.card[image][0][3] = "One's"
    lib.scan()
    assert lib.rows('id') == ids and len(lib.wrote()) == 1
    assert lib.disk.execute('select filename from songtable where fileurl=? order by id', (image,)).fetchall() == [("One's",), ('Two',)]
    lib.scan()
    assert not lib.wrote()


TAGS = high_halves(6)  # a sheet's own title, album, artist, genre, composer and album artist, as TAGGED has them


@pytest.mark.parametrize('column, value', [
    ('track', 3), ('track', 0), ('cd_num', 1), ('cd_num', 0), ('name', 'Finale'), ('album', 'Live'),
    ('songer', 'New Host'), ('style', 'Blues'), ('composer', 'Writer'), ('albumsonger', 'Band'),
])
def test_an_edited_sheet_s_tracks_take_all_its_tags_the_open_last_one_too(lib, column, value):
    """docs/internals.md: a CUE entry's tags are its sheet's, freshly read; the image's own stay out of it."""
    image, plain, sheet = f'{ROOT}/A/image.flac', lib.row, {}

    def row(path, start=0, end=0, year=0, title=''):
        r = plain(path, start, end, year, title)
        if path == image:
            words = [PATH, *TAGS]  # each text at the 64-bit address its own word and the next make
            for low, high, s in zip(words, TAGS, sheet[start][2:]):
                C.memmove(high << 32 | low, s.encode() + b'\0', len(s.encode()) + 1)
            struct.pack_into('<7I', lib.record, O['REC_TITLE'], *words)
            struct.pack_into('<i', lib.record, O['REC_TRACK'], sheet[start][0])
            struct.pack_into('<i', lib.record, O['REC_DISC'], sheet[start][1])
        return r
    lib.row = row
    lib.card = {image: [[0, 10, 1990, 'One'], [10, 20, 1990, 'Two'], [20, 0, 1990, 'Three']]}
    for start, name in ((0, 'One'), (10, 'Two'), (20, 'Three')):
        sheet[start] = [start // 10 + 1, 1, name, 'Live', 'Band', 'Rock', 'Writer', 'Band']
    fields = ['track', 'cd_num', 'name', 'album', 'songer', 'style', 'composer', 'albumsonger']
    kept = f"select time,id,{','.join(fields)} from songtable order by id"
    with mapped(*((at << 32, 0x8000) for at in TAGS)):
        lib.scan()
        ids = [r[:2] for r in lib.disk.execute(kept)]
        sheet[10] = [12, 2, 'Second', "Live '90", 'Guest', 'Jazz', 'Other', 'Various']
        sheet[20] = [13, 2, 'Last', 'Encore', 'Host', 'Folk', 'Third', 'Several']
        lib.card[image][1][3], lib.card[image][2][3] = 'Second', 'Last'
        lib.scan()
        assert list(lib.disk.execute(kept))[1:] == [(*ids[1], *sheet[10]), (*ids[2], *sheet[20])]
        # Change just one field on the open last track. A second edit could mask a missed field.
        sheet[20][fields.index(column)] = value
        lib.scan()
        assert len(lib.wrote()) == 1 and not lib.read
        assert list(lib.disk.execute(kept))[2] == (*ids[2], *sheet[20])
        lib.scan()
        assert not lib.wrote() and not lib.read


def test_two_sheets_for_one_image_keep_their_rows(lib):
    iso = f'{ROOT}/disc.iso'
    lib.card[iso] = [[0, 10, 1990], [0, 10, 1990]]
    lib.scan()
    assert lib.rows().count(iso) == 2
    lib.scan()
    assert lib.rows().count(iso) == 2 and not lib.wrote()
    lib.card[iso].append([0, 10, 1990])
    lib.scan()
    assert lib.rows().count(iso) == 3
    del lib.card[iso][1:]
    lib.scan()
    assert lib.rows().count(iso) == 1
    del lib.card[iso]
    lib.scan()
    assert iso not in lib.rows()


def test_a_scan_stopped_midway_removes_nothing_and_keeps_the_last_stamps(lib):
    lib.scan()
    kept = lib.files.files[STAMPS]
    del lib.card[f'{ROOT}/A/4.flac']
    lib.card[f'{ROOT}/A/0.flac'][1] = 6
    lib.stop_at = 2
    lib.scan()
    assert len(lib.rows()) == 6 and lib.files.files[STAMPS] == kept
    lib.stop_at = None
    lib.scan()
    assert lib.rows() == sorted(lib.card) and not lib.drops


def test_back_while_the_library_loads_changes_nothing(lib):
    lib.scan()
    rows, before = lib.rows('id'), lib.exec
    lib.refuse = lambda sql: sql.startswith(b'select') and setattr(lib.stop, 'value', 1) or 0
    lib.fw.mock('toolsClearDbCount', lambda *_: pytest.fail('the stop forgotten'))
    lib.fw.fn('library_update', C.c_int, C.c_char_p, C.c_void_p)(ROOT.encode(), 1)
    assert lib.rows('id') == rows
    lib.close()


def test_back_as_the_gone_rows_are_looked_up_removes_nothing(lib):
    lib.scan()
    del lib.card[f'{ROOT}/A/4.flac']
    lib.stat_error = lambda path: path.endswith('/A/4.flac') and setattr(lib.stop, 'value', 1) or 0
    lib.card[f'{ROOT}/z.flac'] = [1, 1, 'Z']
    del lib.card[f'{ROOT}/A/3.flac']
    lib.scan()
    assert f'{ROOT}/A/4.flac' in lib.rows() and f'{ROOT}/A/3.flac' in lib.rows()


@pytest.mark.parametrize('error', [5, 110, 12, 13])
def test_a_file_that_cant_be_asked_about_keeps_its_row(lib, error):
    lib.scan()
    gone = f'{ROOT}/A/4.flac'
    del lib.card[gone]
    lib.stat_error = lambda path: error if path == gone else 0
    lib.scan()
    assert gone in lib.rows() and lib.stamps() == 6
    lib.card[gone], lib.stat_error = [104, 5, 'Song 4'], lambda *_: 0
    lib.scan()
    assert not lib.read  # its old stamp
    del lib.card[gone]
    lib.stat_error = lambda path: 20 if path == gone else 0  # ENOTDIR: its folder is a file now
    lib.scan()
    assert gone not in lib.rows()


def test_a_folder_that_didnt_list_keeps_its_songs(lib):
    lib.scan()
    lib.unlisted = {f'{ROOT}/A/{i}.flac' for i in range(5)}
    lib.scan()
    assert lib.rows() == sorted(lib.card) and not lib.wrote()


@pytest.mark.parametrize('new', [False, True])
def test_another_path_with_the_same_hash_cannot_remove_an_unlisted_song(lib, new):
    a = f'{ROOT}/Artist 6368/Album 3556/25.flac'
    b = f'{ROOT}/Artist 6757/Album 3620/01.flac'
    lib.card = {a: [100, 5, 'Song A']}
    if not new:
        lib.card[b] = [101, 5, 'Song B']
    lib.scan()
    lib.unlisted = {a}
    lib.card[b] = [101, 5, 'Song B']
    lib.scan()
    assert lib.rows() == [a, b]


@pytest.mark.parametrize('dead', ['root', 'read'])
def test_a_card_pulled_as_the_scan_ends_takes_nothing_away(lib, dead):
    lib.scan()
    lib.card = {f'{ROOT}/A/0.flac': lib.card[f'{ROOT}/A/0.flac']}  # nothing else answers
    lib.dead = dead
    lib.scan()
    assert len(lib.rows()) == 6
    lib.dead = False
    lib.scan()
    assert lib.rows() == sorted(lib.card)


def test_a_filesystem_without_direct_reads_is_asked_the_plain_way(lib):
    lib.scan()
    del lib.card[f'{ROOT}/A/4.flac']
    lib.dead = 'direct'
    lib.fw.mock('fw_read', lambda *_: 10)
    lib.scan()
    assert lib.rows() == sorted(lib.card)


def test_the_card_is_asked_past_the_page_cache_first(lib):
    lib.scan()
    assert lib.reads == [0x88000]


def test_a_row_outside_the_cards_folder_is_left_alone(lib):
    lib.scan()
    for path in '/mnt/mmc2/A/gone.flac', '/mnt/usb/gone.flac':
        lib.disk.execute('insert into songtable(filename,fileurl,time,time_end) values("gone.flac",?,0,0)', (path,))
    lib.scan()
    assert lib.rows() == sorted([*lib.card, '/mnt/mmc2/A/gone.flac', '/mnt/usb/gone.flac'])


def test_repeated_empty_walks_keep_the_library_and_the_next_scan_quick(lib):
    lib.scan()
    rows, ids, stamps = lib.rows(), lib.rows('id'), lib.files.files[STAMPS]
    lib.card, card = {}, lib.card
    for _ in range(2):
        lib.scan()
        assert not lib.drops and not lib.wrote()
        assert lib.rows() == rows and lib.rows('id') == ids
        assert lib.files.files.get(STAMPS) == stamps
    lib.card = card
    changed = f'{ROOT}/A/1.flac'
    lib.card[changed] = [101, 6, 'Changed']
    lib.scan()
    assert not lib.drops and lib.read == [changed] and lib.rows('id') == ids
    assert 'Changed' in lib.rows('name') and lib.stamps() == 6


@pytest.mark.parametrize('full', [False, True])
def test_with_no_card_an_update_keeps_the_library_and_the_folder_markers(lib, full):
    """Stock's dialog starts its scan with no card in. A full one drops the table before it walks the empty folder."""
    lib.scan()
    files, rows, ids, card = lib.files.files, lib.rows(), lib.rows('id'), lib.card
    files['/mnt/data/q2-library-scope'] = b'0/A\n'
    if full:
        del files[STAMPS]
    files[MOUNTS], lib.card = b'', {}
    before = dict(files)
    lib.scan()
    assert files == before and lib.rows() == rows and lib.rows('id') == ids
    files[MOUNTS], lib.card = MOUNTED, card
    lib.scan()
    assert lib.drops == full and lib.rows() == rows and lib.stamps() == 6


def test_a_folder_hidden_renamed_or_in_another_case_leaves_one_row_a_song(lib):
    lib.card |= {f'{ROOT}/{name}/a.mp3': [1, 1, name] for name in 'HR'}
    lib.scan()
    now = {'/A/': '/a/', '/H/': '/.H/', '/R/': '/S/'}
    lib.card = {f'{ROOT}{now.get(p[8:11], p[8:11])}{p[11:]}': v for p, v in lib.card.items()}
    lib.scan()
    assert lib.rows() == sorted(p for p in lib.card if '/.' not in p) and len(lib.rows()) == 7


def test_an_update_that_fails_is_done_again(lib):
    lib.scan()
    for i in (0, 1):
        lib.card[f'{ROOT}/A/{i}.flac'] = [1, 8, 'Changed']
    lib.refuse = lambda sql: 5 if sql.startswith(b'update') and b'id=2' in sql else 0
    lib.scan()
    lib.refuse = lambda sql: 0
    lib.scan()
    assert sorted(lib.read) == [f'{ROOT}/A/0.flac', f'{ROOT}/A/1.flac']  # both: the failure may have undone the other
    assert lib.rows('name').count('Changed') == 2
    lib.scan()
    assert not lib.read


def test_tags_that_cant_be_read_are_tried_again(lib):
    lib.scan()
    lib.card[f'{ROOT}/A/0.flac'][1] = 8
    lib.fw.mock('taglib_file_tag', lambda *_: 0)
    lib.scan()
    assert lib.rows() == sorted(lib.card) and not lib.wrote()
    lib.fw.mock('taglib_file_tag', lambda *_: 1)
    lib.scan()
    assert lib.read == [f'{ROOT}/A/0.flac']


def test_a_tag_read_that_answers_no_is_tried_again(lib):
    lib.scan()
    lib.card[f'{ROOT}/A/0.flac'][1] = 8
    read = lib.info
    lib.fw.mock('toolsGetMusicInfo', lambda props, out, path, *_: read(props, out, path) and 0)
    lib.scan()
    assert lib.rows('name').count('Song 0') == 1 and not lib.wrote()
    lib.fw.mock('toolsGetMusicInfo', read)
    lib.scan()
    assert lib.read == [f'{ROOT}/A/0.flac'] and lib.rows('name').count('Song 0') == 1


@pytest.mark.parametrize('props, at, ret, flag', [(1, None, 1, 1), (0, None, 1, 0), (1, 0, 1, 0), (1, 0x100, 1, 0),
                                                  (1, 0x280, 1, 0), (1, 0x280, 0, 1)])
def test_a_read_with_properties_and_no_tags_or_no_answer_is_the_scans_to_know(fw, props, at, ret, flag):
    def read(a, info, path, *_):
        if at is not None:
            C.memset(info + at, ord('x'), 1)
        return ret
    fw.mock('stock_music_info_trampoline', read)
    info = C.create_string_buffer(0x698)
    assert fw.fn('ringnav_music_info', C.c_int, C.c_int, C.c_void_p, C.c_char_p)(props, info, b'/mnt/mmc/a.mp3') == ret
    assert fw.var('library_scan__untagged', C.c_int).value == flag


def test_a_song_inserted_unread_is_read_by_the_next_scan(lib):
    last, first = f"{ROOT}/It's/o'ne.mp3", f'{ROOT}/A/0.flac'
    lib.unread = {first, last}
    lib.scan()
    assert lib.rows('name').count('') == 2
    lib.unread = set()
    lib.scan()
    assert lib.read == [first, last] and '' not in lib.rows('name')
    lib.scan()
    assert not lib.read


def test_a_song_statx_fails_for_keeps_its_row_and_is_read_later(lib):
    lib.scan()
    path = f'{ROOT}/A/0.flac'
    lib.card[path] = [100, 5, '']  # what a read without the card would store
    lib.stat_error = lambda p: 5 if p == path else 0
    lib.scan()
    assert not lib.read and not lib.wrote() and 'Song 0' in lib.rows('name')
    lib.stat_error = lambda p: 0
    lib.card[path][2] = 'Back'
    lib.scan()
    assert lib.read == [path] and 'Back' in lib.rows('name')


def test_a_song_added_while_its_statx_fails_is_read_by_the_next_scan(lib):
    lib.scan()
    path = f'{ROOT}/A/new.flac'
    lib.card[path] = [1, 1, 'New']
    lib.stat_error = lambda p: 5 if p == path else 0
    lib.scan()
    assert lib.read == [path] and lib.rows() == sorted(lib.card)
    lib.stat_error = lambda p: 0
    lib.scan()
    assert lib.read == [path] and lib.rows() == sorted(lib.card)
    lib.scan()
    assert not lib.read


def test_a_sheets_track_whose_image_statx_fails_for_keeps_its_row(lib):
    image = f'{ROOT}/A/image.flac'
    lib.card[image] = [[0, 10, 1990], [10, 0, 1990]]
    lib.scan()
    lib.card[image][0][2] = 1991
    lib.stat_error = lambda p: 5 if p == image else 0
    lib.scan()
    assert not lib.wrote() and lib.rows('year').count(1990) == 2


def test_a_card_pulled_as_a_changed_song_is_read_keeps_its_row(lib):
    """TagLib opened it before, not after: the read in between was of nothing."""
    lib.scan()
    path = f'{ROOT}/A/0.flac'
    lib.card[path] = [100, 9, '']
    read = lib.info
    lib.fw.mock('toolsGetMusicInfo', lambda props, out, p, *_: (read(props, out, p), lib.fw.mock('taglib_file_new', lambda *_: 0))[0])
    lib.scan()
    assert not lib.wrote() and 'Song 0' in lib.rows('name')


@pytest.mark.parametrize('full', [False, True])
@pytest.mark.parametrize('dead', ['root', 'read'])
def test_a_card_gone_by_the_end_writes_no_stamps(lib, full, dead):
    lib.scan()
    kept = lib.files.files[STAMPS]
    if full:
        lib.fw.var('library_scan__full_scan', C.c_int).value = 1
    lib.card[f'{ROOT}/A/0.flac'] = [100, 9, '']
    lib.card[f'{ROOT}/A/new.flac'] = [1, 1, '']
    lib.dead = dead  # TagLib still opened them, but read nothing
    lib.scan()
    assert lib.files.files.get(STAMPS) == (None if full else kept) and len(lib.rows()) == 7
    lib.dead = False
    lib.card[f'{ROOT}/A/0.flac'][2] = lib.card[f'{ROOT}/A/new.flac'][2] = 'Read'
    lib.scan()
    assert lib.rows('name').count('Read') == 2 and lib.drops == full and lib.stamps() == 7


def test_an_empty_last_file_is_not_what_tells_the_card_answers(lib):
    lib.card[f'{ROOT}/z.mp3'] = [0, 1, 'Empty']
    asked = []
    lib.fw.mock('fw_open', lambda path, *_: 50 if path and C.string_at(path) == ROOT.encode() else asked.append(C.string_at(path)) or 51)
    lib.scan()
    assert asked == [b"/proc/self/fd/50/It's/o'ne.mp3"] and lib.stamps() == 7


def test_the_card_check_keeps_the_last_paths_bytes_after_the_walk_reuses_its_row(lib):
    path = f'{ROOT}/z/' + ('歌' * 80 + '/') * 4 + 'a' * 43 + '.flac'
    assert len(path.encode()) == 1023
    lib.card[path] = [100, 1, 'Last']
    lib.during = lambda: C.memset(PATH_AT, 0, 1024)
    asked = []
    lib.fw.mock('fw_open', lambda p, *_: 50 if C.string_at(p) == ROOT.encode() else asked.append(C.string_at(p)) or 51)
    lib.scan()
    assert asked == [('/proc/self/fd/50' + path[len(ROOT):]).encode()]


def test_a_failed_insert_of_stocks_undoes_updates_which_are_done_again(lib):
    """Its ROLLBACK takes the open transaction's rows; a sheet's new rows may be lost with it, so the image's old one stays."""
    image = f'{ROOT}/A/image.flac'
    lib.card[image] = [1, 1, 'Image']
    lib.scan()
    lib.card[f'{ROOT}/A/0.flac'] = [1, 8, 'Changed']
    lib.card[image] = [[0, 10, 1], [10, 0, 1]]
    lib.card[f'{ROOT}/B/bad.flac'] = [1, 1, 'Bad']
    del lib.card[f'{ROOT}/A/1.flac']
    lib.bad_insert = f'{ROOT}/B/bad.flac'
    lib.scan()
    assert image in lib.rows() and f'{ROOT}/A/1.flac' not in lib.rows() and 'Changed' not in lib.rows('name')
    lib.bad_insert = None
    lib.scan()
    assert lib.rows() == sorted([*lib.card, image]) and 'Changed' in lib.rows('name') and not lib.drops


def test_a_commit_that_fails_keeps_the_last_stamps(lib):
    lib.scan()
    kept = lib.files.files[STAMPS]
    lib.card[f'{ROOT}/A/0.flac'] = [1, 8, 'Changed']
    del lib.card[f'{ROOT}/A/1.flac']
    lib.refuse = lambda sql: 5 if sql == b'COMMIT;' else 0
    lib.scan()
    assert len(lib.rows()) == 6 and lib.files.files[STAMPS] == kept and len(lib.fw.calls('fw_usleep')) == 10
    lib.refuse = lambda sql: 0
    lib.scan()
    assert lib.rows() == sorted(lib.card) and 'Changed' in lib.rows('name')


@pytest.mark.parametrize('at', [1, 2], ids=['a batch', 'the end'])
def test_a_commit_rolled_back_reads_its_changed_songs_again(lib, at):
    lib.card = {f'{ROOT}/{i:03}.mp3': [1, 1, 'Old'] for i in range(150)}
    lib.scan()
    for value in lib.card.values():
        value[1:] = [2, 'New']
    def refuse(sql):  # SQLITE_FULL, which rolls back
        return 13 if sql == b'COMMIT;' and lib.sqls.count(sql) == at and not lib.sql('ROLLBACK;') else 0
    lib.refuse = refuse
    lib.scan()
    lib.refuse = lambda sql: 0
    lib.scan()
    assert len(lib.read) == 150 and lib.rows('name') == ['New'] * 150
    lib.scan()
    assert not lib.read


def test_a_delete_that_fails_makes_the_next_scan_full(lib):
    lib.scan()
    del lib.card[f'{ROOT}/A/1.flac']
    lib.refuse = lambda sql: 13 if sql.startswith(b'delete') else 0
    lib.scan()
    assert STAMPS not in lib.files.files and len(lib.rows()) == 6


def test_a_failed_second_delete_batch_rebuilds_once_then_scans_quickly(lib):
    """One batch is already gone when the flash fills. The remaining rows no longer match the old stamps."""
    lib.card = {f'{ROOT}/{i:04}.mp3': [1, 1, 'Song'] for i in range(515)}
    lib.scan()
    for path in list(lib.card)[:513]:  # two batches of 256 and a final row
        del lib.card[path]
    deletes = []

    def refuse(sql):
        if sql.startswith(b'delete'):
            deletes.append(sql)
            if len(deletes) == 2:
                return 13  # SQLITE_FULL
        return 0

    lib.refuse = refuse
    lib.scan()
    assert len(deletes) == 2 and len(lib.rows()) == 515 - 256
    assert set(lib.card) <= set(lib.rows()) and STAMPS not in lib.files.files

    lib.refuse = lambda sql: 0
    lib.scan()
    assert lib.drops == 1 and lib.rows() == sorted(lib.card) and lib.stamps() == 2
    lib.scan()
    assert not lib.drops and not lib.read and not lib.wrote() and lib.rows() == sorted(lib.card)


def test_no_space_on_the_flash_makes_the_next_scan_full(lib):
    lib.scan()
    lib.card |= {f'{ROOT}/B/{i}.mp3': [1, 1, 'b'] for i in range(150)}
    lib.free = 0  # stock's stop 2, after its hundredth insert
    lib.scan()
    assert lib.stop.value == 2 and STAMPS not in lib.files.files and len(lib.rows()) == 106


def test_no_space_on_the_flash_after_updates_stops_the_scan(lib):
    lib.card = {f'{ROOT}/{i:03}.mp3': [1, 1, 'a'] for i in range(150)}
    lib.scan()
    for value in lib.card.values():
        value[1] = 2
    lib.room = 0
    lib.scan()
    assert lib.stop.value == 2 and len(lib.read) == 100 and STAMPS not in lib.files.files


@pytest.mark.parametrize('rooms', [[0], [1, 0]], ids=['before', 'after'])
def test_the_stamps_never_take_the_flashs_last_megabyte(lib, rooms):
    lib.scan()
    lib.card[f'{ROOT}/A/0.flac'][1] = 6
    lib.fw.mock('toolsGetFreeSpace', lambda *_: rooms.pop(0))
    lib.scan()
    assert not rooms and not [p for p in lib.files.files if p.startswith(STAMPS)]


def test_a_scan_that_meets_nothing_new_writes_no_stamps(lib):
    lib.scan()
    lib.fw.mock('toolsGetFreeSpace', lambda *_: pytest.fail('asked'))
    lib.files.fail_rename = True
    lib.scan()
    assert lib.stamps() == 6


def swap(data):
    return data[:8] + data[20:32] + data[8:20] + data[32:]


@pytest.mark.parametrize('spoil', [lambda d: b'', lambda d: d[:5], lambda d: b'Q2SCAN0\0' + d[8:], lambda d: d[:-1], swap,
                                   lambda d: d + b'x'], ids=['empty', 'short', 'version', 'cut', 'order', 'long'])
def test_bad_stamps_make_a_full_scan(lib, spoil):
    lib.scan()
    lib.files.files[STAMPS] = spoil(lib.files.files[STAMPS])
    lib.scan()
    assert lib.drops == 1 and lib.rows() == sorted(lib.card) and lib.stamps() == 6


def test_stamps_cut_at_a_record_read_those_songs_again(lib):
    lib.scan()
    lib.files.files[STAMPS] = lib.files.files[STAMPS][:8 + 24]
    lib.scan()
    assert not lib.drops and len(lib.read) == 4 and lib.rows() == sorted(lib.card)


@pytest.mark.parametrize('fault', ['open', 'header', 'records', 'close', 'busy', 'io', 'back'])
def test_a_quick_scan_interrupted_while_loading_keeps_the_library_for_a_retry(lib, fault):
    lib.scan()
    before = list(lib.disk.execute('select * from songtable order by id'))
    stamps = lib.files.files[STAMPS]
    changed = f'{ROOT}/A/0.flac'
    lib.card[changed][1:] = [6, 'Changed']
    if fault == 'open':
        lib.files.fail_open = 5  # EIO
    elif fault in ('header', 'records', 'back'):
        def short(out, size, count, f, *_):
            if fault == 'back':
                lib.stop.value = 1
            elif fault == 'header' or count > len(MAGIC):
                count = 3  # short header or partial record
            return lib.files.fread(out, size, count, f)
        lib.fw.mock('fw_fread', short)
        lib.fw.mock('fw_ferror', lambda *_: fault != 'back')
    elif fault == 'close':
        lib.fw.mock('fw_fclose', lambda f, *_: lib.files.fclose(f) or -1)
    else:
        lib.refuse = lambda sql: (5 if fault == 'busy' else 10) if sql.startswith(b'select id,fileurl') else 0
    lib.stop_at = 1  # Back at the first song would leave just one row after a drop
    lib.scan()
    assert not lib.drops and not lib.wrote() and not lib.files.open
    assert list(lib.disk.execute('select * from songtable order by id')) == before
    assert lib.files.files[STAMPS] == stamps

    lib.stop_at = None
    lib.files.fail_open = 0
    lib.fw.mock('fw_fread', lib.files.fread)
    lib.fw.mock('fw_fclose', lib.files.fclose)
    lib.fw.mock('fw_ferror', lambda *_: 0)
    lib.refuse = lambda sql: 0
    lib.scan()
    assert not lib.drops and lib.read == [changed] and 'Changed' in lib.rows('name')
    assert lib.rows('id') == [row[0] for row in before] and lib.stamps() == len(before)
    lib.scan()
    assert not lib.read and not lib.wrote()


def test_a_failed_stamp_rename_discards_the_old_stamps(lib):
    lib.scan()
    lib.files.fail_rename = True
    lib.card[f'{ROOT}/A/0.flac'][1] = 6
    lib.scan()
    assert not lib.drops and not [p for p in lib.files.files if p.startswith(STAMPS)]


@pytest.mark.parametrize('spoil', ['delete from songtable', 'update songtable set fileurl=null where id=2',
                                   'update songtable set id=1073741824 where id=2'])
def test_a_library_that_cant_be_taken_row_by_row_makes_a_full_scan(lib, spoil):
    lib.scan()
    lib.disk.execute(spoil)
    lib.scan()
    assert lib.drops == 1 and lib.rows() == sorted(lib.card)


def test_a_corrupt_library_makes_a_full_scan(lib):
    lib.scan()
    lib.refuse = lambda sql: 11 if sql.startswith(b'select') else 0
    lib.scan()
    assert lib.drops == 1 and len(lib.rows()) == 6


def test_a_database_that_wont_open_is_not_opened_again_to_drop_it(lib):
    lib.scan()
    stamps = lib.files.files[STAMPS]
    lib.fw.mock('toolsInitDatabase', lambda db, table, drop, *_: lib.init(db, table, drop) if drop else -1)
    lib.scan()
    assert not lib.drops and not lib.read and lib.files.files[STAMPS] == stamps


def test_an_older_drop_flag_is_stocks_own_scan(lib):
    lib.fw.mock('stock_scan_all_trampoline', lambda *_: 7)
    update = lib.fw.fn('library_update', C.c_int, C.c_char_p, C.c_void_p)
    assert update(ROOT.encode(), None) == 7 and update(None, 1) == 7


def indexes(lib):
    return lib.disk.execute("select count(*) from sqlite_master where name like 'songtable%'").fetchone()[0] - 1


def dropped(lib):
    return sum(s.startswith(b'drop index') for s in lib.sqls)


def test_a_row_without_a_path_leaves_no_stamps_for_the_next_scan(lib):
    lib.scan()
    unkeyed = C.create_string_buffer(0x60)
    lib.during = lambda: lib.fw.fn('scan_known', C.c_int, C.c_void_p)(unkeyed)
    lib.scan()
    assert lib.rows() == sorted(lib.card) and STAMPS not in lib.files.files
    lib.during = lambda: None
    lib.scan()
    assert lib.drops == 1 and lib.stamps() == len(lib.card)


@pytest.mark.parametrize('missing', [1, 257])
def test_a_failed_lookup_of_missing_files_discards_even_the_rows_already_seen(lib, missing):
    lib.card = {f'{ROOT}/{i:04}.mp3': [1, 1, 'a'] for i in range(260)}
    lib.scan()
    original = lib.rows()
    for path in original[:missing]:
        del lib.card[path]
    # Fail the second read of the song table, after its callback has marked the missing rows.
    execute = lib.exec
    reads = []

    def read(db, sql, callback, ctx, err, *_):
        result = execute(db, sql, callback, ctx, err)
        if C.string_at(sql).startswith(b'select id,fileurl,time,time_end'):
            reads.append(sql)
            if len(reads) == 2:
                return 1
        return result

    lib.fw.mock('sqlite3_exec', read)
    lib.scan()
    assert len(reads) == 2 and lib.rows() == original and not lib.wrote()
    lib.fw.mock('sqlite3_exec', execute)
    lib.scan()
    assert lib.rows() == sorted(lib.card)


@pytest.mark.parametrize('missing', [1, 256, 257])
def test_up_to_a_batch_of_missing_files_reads_only_their_rows(lib, missing):
    lib.card = {f'{ROOT}/{i:04}.mp3': [1, 1, 'a'] for i in range(600)}
    lib.scan()
    lib.disk.execute('update songtable set id=id+1000000000')
    ids = dict(lib.disk.execute('select fileurl,id from songtable'))
    removed = list(lib.card)[::2][:missing]
    for path in removed:
        del lib.card[path]
    lib.scan()
    assert lib.rows() == sorted(lib.card)
    _, lookup = [s.decode() for s in lib.sqls if s.startswith(b'select id,fileurl,time,time_end')]
    if missing <= 256:
        assert ' where id in(' in lookup
        assert {int(i) for i in lookup.split(' in(')[1][:-1].split(',')} == {ids[path] for path in removed}
    else:
        assert lookup.endswith('from songtable')


@pytest.mark.parametrize('gone, drops', [(578, 0), (579, 1)])
def test_a_large_library(lib, gone, drops):
    """Past 500 rows and a 64th of the library, the indexes cost the flash more kept than built again."""
    lib.card = {f'{ROOT}/{i:05}.mp3': [i, 1, 'a'] for i in range(5000)}
    lib.scan()
    assert indexes(lib) == 3 and not dropped(lib)
    for i in range(gone):
        del lib.card[f'{ROOT}/{i * 7:05}.mp3']
    lib.scan()
    assert not lib.read and len(lib.rows()) == 5000 - gone and len([s for s in lib.sqls if s.startswith(b'delete')]) == 3
    assert dropped(lib) == drops and indexes(lib) == 3
    lib.scan()
    assert not lib.drops and not lib.wrote() and lib.songs.value == 5000 - gone


def test_another_card_takes_the_librarys_place(lib):
    lib.scan()
    lib.card = {f'{ROOT}/N/{i}.mp3': [1, 1, 'n'] for i in range(700)}
    at = []
    lib.during = lambda: dropped(lib) and at.append((lib.inserts, indexes(lib)))
    lib.scan()
    assert lib.rows() == sorted(lib.card) and not lib.drops
    assert at[0] == (501, 0) and dropped(lib) == 1 and indexes(lib) == 3


@pytest.mark.parametrize('songs, drops', [(531, 0), (532, 1), (2000, 1)])
def test_a_library_tagged_again(lib, songs, drops):
    """A changed row costs the flash index pages too."""
    lib.card = {f'{ROOT}/{i:04}.mp3': [1, 1, 'Old'] for i in range(2000)}
    lib.scan()
    for i in range(songs):
        lib.card[f'{ROOT}/{i:04}.mp3'] = [1, 2, 'New']
    lib.scan()
    assert not lib.drops and lib.rows('name').count('New') == songs
    assert dropped(lib) == drops and indexes(lib) == 3


def test_a_scan_stopped_with_the_indexes_dropped_builds_them_again(lib):
    lib.scan()
    lib.card = {f'{ROOT}/N/{i}.mp3': [1, 1, 'n'] for i in range(700)}
    lib.stop_at = 600
    lib.scan()
    assert dropped(lib) == 1 and indexes(lib) == 3 and len(lib.rows()) == 606
    lib.stop_at = None
    lib.scan()
    assert not lib.drops and lib.rows() == sorted(lib.card)


def test_indexes_that_wont_go_read_the_changed_songs_again(lib):
    """SQLite may have rolled the open transaction back, the songs updated in it too."""
    lib.card = {f'{ROOT}/N/495x{i}.mp3': [1, 1, 'Old'] for i in range(10)}
    lib.scan()
    lib.card = {p: [1, 2, 'New'] for p in lib.card} | {f'{ROOT}/N/{i:03}.mp3': [1, 1, 'n'] for i in range(700)}
    lib.refuse = lambda sql: 13 if sql.startswith(b'drop index') and not lib.sql('ROLLBACK;') else 0
    lib.scan()
    lib.refuse = lambda sql: 0
    lib.scan()
    assert not lib.drops and lib.rows() == sorted(lib.card) and lib.rows('name').count('New') == 10


def test_a_library_without_the_index_is_anothers_and_makes_a_full_scan(lib):
    """Stock's firmware drops the table and makes no index; so does a scan the power ended here."""
    lib.scan()
    lib.disk.execute('drop index songtable_album')
    lib.scan()
    assert lib.drops == 1 and indexes(lib) == 3
    lib.scan()
    assert not lib.drops and not lib.read


def test_back_ends_the_deletes(lib):
    lib.card = {f'{ROOT}/{i:04}.mp3': [1, 1, 'a'] for i in range(1000)}
    lib.scan()
    lib.card = {p: v for p, v in lib.card.items() if p > f'{ROOT}/0900'}
    lib.refuse = lambda sql: sql.startswith(b'delete') and setattr(lib.stop, 'value', 1) or 0
    lib.scan()
    assert len(lib.rows()) == 1000 - 256 and lib.stamps() == 1000 and indexes(lib) == 3
    lib.refuse = lambda sql: 0
    lib.scan()
    assert not lib.drops and lib.rows() == sorted(lib.card)


def test_the_stamps_go_before_the_rows(lib):
    lib.scan()
    lib.fw.var('library_scan__full_scan', C.c_int).value = 1
    lib.fw.mock('toolsInitDatabase', lambda db, table, drop, *_: -1 if drop else lib.init(db, table, drop))
    lib.fw.fn('library_update', C.c_int, C.c_char_p, C.c_void_p)(ROOT.encode(), 1)
    assert len(lib.rows()) == 6 and STAMPS not in lib.files.files  # it couldn't drop them: the next scan is full


def test_full_scan_is_the_rows_and_one_scans_only(lib):
    ui = Ui(lib.fw)
    Config(lib.fw)
    win = ui.window('updatemusic_page')
    view = ui.add('scroll_view', win, name='scroll_view')

    def stock_page(window, ctx, *_):
        assert window == win.addr and not ctx
        for i in range(3):
            ui.add('list_item', view, name=f'stock_{i}')
        return 7

    lib.fw.mock('stock_updatemusic_trampoline', stock_page)
    assert lib.fw.fn('ringnav_updatemusic', C.c_int, C.c_void_p, C.c_void_p)(win.addr, None) == 7
    assert titles(view) == ['stock_0', 'stock_1', 'stock_2', 'Full scan']
    button = button_of(view, 'Full scan')
    assert button.labels()[0].props['style'] == 's_scrlabel_white24l'  # stock's three rows' (0x545bd0)
    lib.scan()
    opened = []
    lib.fw.mock('navigator_to_with_context', lambda name, ctx, *_: (opened.append((C.string_at(name), C.string_at(ctx, 16))), lib.scan())[0] and 0)
    ui.click(button)
    assert opened == [(b'dialog/updatemusic_dialog', bytes(16))] and lib.drops == 1 and lib.stamps() == 6
    lib.scan()
    assert not lib.drops
    lib.fw.mock('navigator_to_with_context', lambda *_: 0)  # no scan started: the flag goes with the dialog
    ui.click(button)
    lib.scan()
    assert not lib.drops


def test_a_full_scan_stopped_midway_leaves_the_next_one_full(lib):
    lib.scan()
    lib.disk.execute('update songtable set name="stale"')
    lib.fw.var('library_scan__full_scan', C.c_int).value = 1
    lib.stop_at = 2
    lib.scan()
    assert lib.drops == 1 and len(lib.rows()) == 2
    assert STAMPS not in lib.files.files
    lib.stop_at = None
    lib.scan()
    assert lib.drops == 1 and lib.rows() == sorted(lib.card) and 'stale' not in lib.rows('name')


def test_a_folder_scan_asks_stock(lib):
    lib.refresh(lib.row(f'{ROOT}/A/0.flac'), b'songtable', 0)
    assert lib.lookups == 1 and not lib.sqls


def test_a_folder_scan_after_an_update_still_asks_stock(lib):
    """docs/internals.md: a folder scan updates rows in place. Unasked, each song it reads would go in again."""
    lib.scan()
    for path in lib.card:
        lib.refresh(lib.row(path), b'songtable', 0)
    assert lib.lookups == len(lib.card)


def test_a_cue_tag_too_long_to_quote_leaves_the_stored_row_alone(lib):
    path = f'{ROOT}/A/disc.flac'
    lib.card = {path: [[1, 900, 1975, 'Track']]}
    lib.scan()
    updates = len(lib.fw.calls('toolsUpdateDbTable'))
    album = C.create_string_buffer(b"'" * 4096)
    row = lib.row(path, 1, 900, 1975, 'New')
    C.c_void_p.from_address(row + O['REC_ALBUM']).value = C.addressof(album)
    lib.fw.mock('toolsCheckItemExist', lambda *_: 1)
    assert lib.refresh(row, b'songtable', 0) == 1
    assert len(lib.fw.calls('toolsUpdateDbTable')) == updates and lib.rows('name') == ['cue 1975']


def test_a_folder_scan_takes_the_tags_of_a_song_with_an_oversized_ogg_header(lib):
    """docs/internals.md: xiph.c reads such a header, TagLib never does."""
    song = f'{ROOT}/A/cover.ogg'
    lib.card = {song: [1, 1, 'Old']}
    lib.scan()
    lib.files.files[song] = ogg(OGG_TAGS_MAX + 1)
    lib.card[song][2] = 'New'
    before = len(lib.fw.calls('taglib_file_new'))
    lib.fw.mock('toolsCheckItemExist', lambda *_: 1)
    assert lib.refresh(lib.row(song), b'songtable', 0) == 1
    assert len(lib.fw.calls('taglib_file_new')) == before
    update = lib.wrote()[-1]
    assert update.startswith(b'update songtable') and b"name='New'" in update


class TestNoRoom(faults.NoRoom):
    """Memory that runs out makes the scan full, or keeps no stamps; it never shortens it."""
    def test_for_the_first_or_a_larger_list_of_rows(self, lib):
        lib.card = {f'{ROOT}/{i:04}.mp3': [1, 1, 'a'] for i in range(1500)}
        for realloc in (1, 2):
            lib.scan()
            held = faults.held(lib.fw)
            faults.arm(lib.fw, realloc=realloc)
            lib.scan()  # full, its own stamps not kept either
            assert lib.drops == 1 and len(lib.rows()) == 1500 and STAMPS not in lib.files.files
            faults.arm(lib.fw)
            assert faults.held(lib.fw) == held

    def test_for_the_added_songs(self, lib):
        lib.scan()
        image = f'{ROOT}/A/image.flac'
        lib.card[image] = [1, 1, 'New']
        lib.during = lambda: faults.arm(lib.fw, realloc=1)
        del lib.card[f'{ROOT}/A/4.flac']
        lib.scan()
        assert not lib.drops and lib.rows() == sorted(lib.card) and STAMPS not in lib.files.files
        faults.arm(lib.fw)

    def test_for_the_gone_rows(self, lib):
        lib.scan()
        del lib.card[f'{ROOT}/A/4.flac']
        faults.arm(lib.fw, calloc_from=1)
        lib.scan()
        assert len(lib.rows()) == 6
        faults.arm(lib.fw)
        lib.scan()
        assert lib.rows() == sorted(lib.card)
