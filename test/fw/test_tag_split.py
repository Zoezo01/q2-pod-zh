"""tag_split.c: the rule Split Artists and Split Genres use to name a tag's names. Artists split on ";", on " / " (the
spaces TagLib puts between values) and on the whole words feat., ft. and featuring, also in brackets; genres on ";"
and " / " only. Nothing else splits, so AC/DC, Simon & Garfunkel, Earth, Wind & Fire, Tyler, the Creator and
Florence + the Machine stay whole, and "Rock/Pop" and "R&B" are single genres. Names are trimmed, an empty part is
no name, and a name matches ASCII case aside. A bracket's feat. part ends at its close, and what follows it up to
the next separator is dropped. The list builder and the SQL widening use this rule too: the list runs on conftest's
Rows deques with the copies a firmware push makes, the SQL on Python's sqlite3."""
import ctypes as C
import sqlite3

import faults
import pytest

from conftest import O, Config, Rows


@pytest.fixture(scope='module')
def library(library, tmp_path_factory):
    return faults.wrapped(library, tmp_path_factory.mktemp('faults'))


@pytest.mark.parametrize('tag, name, artists, want', [
    ('A; B', 'B', 1, True), ('A; B', 'A', 1, True), ('  A  ;  B  ', 'B', 1, True), ('A;;B', 'B', 1, True),
    ('A; ', 'A', 1, True), ('A / B', 'B', 1, True), ('A/B', 'B', 1, False), ('AC/DC', 'AC', 1, False),
    ('Simon & Garfunkel', 'Garfunkel', 1, False), ('Earth, Wind & Fire', 'Wind', 1, False),
    ('Earth, Wind & Fire', 'Earth, Wind & Fire', 1, True), ('Tyler, the Creator', 'the Creator', 1, False),
    ('Florence + the Machine', 'the Machine', 1, False),
    ('A feat. B', 'B', 1, True), ('A FEAT. B', 'b', 1, True), ('A ft. B', 'B', 1, True),
    ('A featuring B', 'B', 1, True), ('A (feat. B)', 'B', 1, True), ('A [ft. B]', 'B', 1, True),
    ('A (feat. B) C', 'C', 1, False), ('A (feat. B; C)', 'C', 1, True), ('A feat. B & C', 'B & C', 1, True),
    ('Refeat. B', 'B', 1, False), ('A feat B', 'B', 1, False), ('A featuring', 'featuring', 1, False),
    ('Queen', 'queen', 1, True), ('', 'x', 1, False), ('Rock; Pop', 'Rock; Pop', 1, False),
    ('Rock; Pop', 'Pop', 0, True), ('Rock / Pop', 'Pop', 0, True), ('Rock/Pop', 'Pop', 0, False),
    ('R&B; Soul', 'R&B', 0, True), ('R&B', 'R', 0, False), ('Drum and Bass', 'Bass', 0, False),
    ('BéFeaturing B', 'B', 1, False), ('Béfeat. B', 'B', 1, False), ('A featuringé B', 'é B', 1, False),
    ('Bé Featuring B', 'B', 1, True), ('初音ミクfeat.B', 'B', 1, True), ('A featuring 初音', '初音', 1, True),
    ('A (feat. B [Live])', 'B [Live]', 1, True), ('A (feat. B (Live))', 'B (Live)', 1, True),
    ('A [feat. B (Live)] C', 'B (Live)', 1, True), ('A (feat. B [Live]) C', 'C', 1, False),
    ('A (feat. B (ft. C)); D', 'C', 1, True), ('A (feat. B (ft. C)); D', 'D', 1, True),
    ('A (feat. B (ft. C); D)', 'D', 1, True), ('A (feat. B (ft. C); D)', 'C', 1, True), ('A (feat. B (ft. C); D)', 'D)', 1, False),
    ('A (feat. B [ft. C]; D)', 'D', 1, True), ('A (feat. B [ft. C (Live)]; D) E; F', 'C (Live)', 1, True),
    ('A (feat. B [ft. C (Live)]; D) E; F', 'D', 1, True), ('A (feat. B [ft. C (Live)]; D) E; F', 'F', 1, True),
    ('A (feat. B (ft. C) E); D', 'D', 1, True), ('A (feat. B (ft. C) E); D', 'E', 1, False),
    ('A (feat. B (ft. C (ft. D); E) F; G)', 'E', 1, True), ('A (feat. B (ft. C (ft. D); E) F; G)', 'G', 1, True),
    ('A' + ' (ft. B' * 40 + ')' * 40, 'B', 1, True),
    ('A [Live] (feat. B)', 'B', 1, True), ('Folk, World, & Country', 'World', 0, False), ('Rock; feat. Pop', 'Pop', 0, False),
])
def test_a_tag_names_the_names_its_rule_splits_it_into(fw, tag, name, artists, want):
    has = fw.fn('tag_split_has', C.c_int, C.c_char_p, C.c_char_p, C.c_int)
    assert bool(has(tag.encode(), name.encode(), artists)) == want


def test_a_null_or_empty_name_is_no_name(fw):
    has = fw.fn('tag_split_has', C.c_int, C.c_char_p, C.c_char_p, C.c_int)
    assert not has(b'A; B', b'', 1) and not has(None, b'A', 1)


# The SQL widening: era_sql's prequery and the query itself run on Python's sqlite3 over a songtable of the same
# columns, through the sqlite3_exec mock (test_navigation.py's pattern). The widened SQL must return what the rule says.
ROW = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_int, C.POINTER(C.c_char_p), C.POINTER(C.c_char_p))
SONGS = [  # (title, songer, albumsonger, style, album)
    ('one', 'A; B', 'A', 'Rock; Pop', 'X'), ('two', 'B', 'B', 'Pop', 'Y'), ('three', 'Bobby', 'Bobby', 'Rock', 'Z'),
    ('four', 'A / B', 'A / B', 'Pop', 'X'), ('five', 'AC/DC', 'AC/DC', 'Rock', 'W'),
    ('six', "O'Neil; Q", "O'Neil; Q", 'Jazz', 'V'), ('seven', '100%; X', '100%; X', 'Jazz', 'U'),
    ('eight', 'C feat. B', 'C', 'Rock/Pop', 'T'), ('nine', 'Simon & Garfunkel', 'Simon & Garfunkel', 'Folk', 'S'),
]


def songs_run(db):
    """sqlite3_exec over db."""
    def run(handle, sql, callback, ctx, *_):
        text = C.string_at(sql).decode()
        if not callback:  # PRAGMAs of the connection: nothing to answer
            return 0
        row = ROW(callback)
        for values in db.execute(text).fetchall():
            cells = [str(v).encode() if v is not None else None for v in values]
            array = (C.c_char_p * len(cells))(*cells)
            if row(ctx, len(cells), array, None):
                return 4  # SQLITE_ABORT
        return 0
    return run


@pytest.fixture
def songs(fw):
    db = sqlite3.connect(':memory:')
    db.execute('create table songtable (id integer primary key, title, songer, albumsonger, style, album)')
    db.executemany('insert into songtable (title, songer, albumsonger, style, album) values (?,?,?,?,?)', SONGS)
    fw.mock('sqlite3_exec', songs_run(db))
    return db


def widen(fw, sql):
    out = fw.fn('tag_split_sql', C.c_void_p, C.c_char_p)(sql.encode())
    return None if not out else C.string_at(out).decode()


def titles(db, sql):  # a select *: id, then title
    return sorted(r[1] for r in db.execute(sql).fetchall())


def test_the_switch_off_leaves_every_query_alone(fw, songs):
    Config(fw)
    assert widen(fw, "select * from songtable where songer like 'B'") is None


def test_a_name_is_widened_to_the_tags_that_name_it_among_others(fw, songs):
    Config(fw, SPLITARTISTS=1)
    sql = "select * from songtable where songer like 'B'"
    assert titles(songs, widen(fw, sql)) == ['eight', 'four', 'one', 'two']  # not Bobby, and not AC/DC's
    assert titles(songs, sql) == ['two']  # stock's alone


def test_a_name_with_a_quote_or_a_percent_is_matched_as_written(fw, songs):
    Config(fw, SPLITARTISTS=1)
    assert titles(songs, widen(fw, "select * from songtable where songer like 'O''Neil'")) == ['six']
    assert titles(songs, widen(fw, "select * from songtable where songer like '100%'")) == ['seven']


def test_the_album_artist_term_and_a_group_by_album_read_the_same_tags(fw, songs):
    Config(fw, SPLITARTISTS=1)
    expr = "ifnull(nullif(albumsonger,''),songer)"
    assert titles(songs, widen(fw, f"select * from songtable where {expr} like 'B'")) == ['four', 'two']
    rows = songs.execute(widen(fw, "select id,album,songer from songtable where songer like 'A' group by album "
                                   "collate nocase")).fetchall()
    assert sorted(r[1] for r in rows) == ['X']  # one row per album, of the songs that name A


def test_a_term_of_another_column_or_no_split_name_is_left_alone(fw, songs):
    Config(fw, SPLITARTISTS=1, SPLITGENRES=1)
    assert widen(fw, "select * from songtable where album like 'B'") is None
    assert widen(fw, "select * from songtable where songer like 'Nobody'") is None
    assert widen(fw, "select * from songtable where songer=''") is None


def test_a_composed_where_keeps_the_other_terms(fw, songs):
    Config(fw, SPLITARTISTS=1)
    rows = titles(songs, widen(fw, "select * from songtable where album like 'X' and songer like 'B'"))
    assert rows == ['four', 'one']  # both of album X's songs that name B, and no other album's


def test_a_genre_term_widens_on_the_genre_rule(fw, songs):
    Config(fw, SPLITGENRES=1)
    assert titles(songs, widen(fw, "select * from songtable where style like 'Pop'")) == ['four', 'one', 'two']
    assert titles(songs, widen(fw, "select * from songtable where style like 'Rock'")) == ['five', 'one', 'three']


def orchestra(db, n, tag='Conductor {}; London Symphony Orchestra', more=()):
    """The library replaced with n songs of one orchestra, each tagged with its conductor too, and more as they are."""
    db.execute('delete from songtable')
    db.executemany('insert into songtable (title, songer, albumsonger, style) values (?,?,?,?)',
                   [(f't{i}', tag.format(i), 'x', f'Alternative {i}; Indie; Rock') for i in range(n)] + list(more))


OTHER = [('other', 'Not the London Symphony Orchestra', 'x', 'Not Rock')]


def test_a_name_in_hundreds_of_tags_has_all_of_its_songs(fw, songs):
    """The tags come to some 25 KB of SQL: a name that is listed is never an empty page, nor another name's songs."""
    Config(fw, SPLITARTISTS=1, SPLITGENRES=1)
    orchestra(songs, 400, more=OTHER)
    assert len(titles(songs, widen(fw, "select * from songtable where songer like 'London Symphony Orchestra'"))) == 400
    assert len(titles(songs, widen(fw, "select * from songtable where style like 'Rock'"))) == 400
    assert titles(songs, widen(fw, "select * from songtable where songer like 'Conductor 7'")) == ['t7']


def test_tags_past_the_limit_are_matched_by_the_name_within_them(fw, songs):
    """64 KB of SQL: then the query asks for the name anywhere in the tag, so another name's songs with it inside come
    too, and what the name asks next is asked again, not answered from the tags it got through."""
    Config(fw, SPLITARTISTS=1)
    orchestra(songs, 1200, 'Conductor {} of the long, long name; London Symphony Orchestra', OTHER)
    for _ in range(2):
        sql = widen(fw, "select * from songtable where songer like 'London Symphony Orchestra' order by id")
        assert len(titles(songs, sql)) == 1201 and len(sql) < 400


def test_out_of_memory_for_the_tags_matches_the_name_within_them(fw, songs):
    Config(fw, SPLITARTISTS=1)
    orchestra(songs, 90, more=OTHER)
    sql, answer = "select * from songtable where songer like 'London Symphony Orchestra'", songs_run(songs)

    def short(*args):  # the memory is short only while the tags are read
        faults.arm(fw, realloc=2)
        got = answer(*args)
        faults.arm(fw)
        return got
    fw.mock('sqlite3_exec', short)
    assert len(titles(songs, widen(fw, sql))) == 91 and faults.failed(fw)
    fw.mock('sqlite3_exec', answer)
    assert len(titles(songs, widen(fw, sql))) == 90  # nothing was kept


def test_a_name_asked_again_reads_the_library_once_until_it_is_written(fw, songs):
    Config(fw, SPLITARTISTS=1)
    reads, answer = [], songs_run(songs)

    def count(handle, sql, callback, ctx, *_):
        if callback:
            reads.append(C.string_at(sql).decode())
        return answer(handle, sql, callback, ctx)
    fw.mock('sqlite3_exec', count)
    asks = "select * from songtable where songer like 'B'", "select * from songtable where album like 'X' and songer like 'b'"
    assert [len(titles(songs, widen(fw, sql))) for sql in asks * 2] == [4, 2, 4, 2] and len(reads) == 1
    for _ in range(2):
        assert widen(fw, "select * from songtable where songer like 'Nobody'") is None
    assert len(reads) == 2  # none is an answer too
    assert widen(fw, asks[0]) and len(reads) == 3  # one name is kept
    fw.var('library_gen', C.c_uint).value += 1
    assert widen(fw, asks[0]) and len(reads) == 4
    expr = "ifnull(nullif(albumsonger,''),songer)"
    assert widen(fw, f"select * from songtable where {expr} like 'B'") and len(reads) == 5  # another column's tags


def test_a_term_for_the_name_within_a_tag_is_left_alone(fw, songs):
    """Search's and Also Appears On…'s: it matches each such tag already, and no library read is spent on it."""
    Config(fw, SPLITARTISTS=1)
    fw.mock('sqlite3_exec', lambda *_: pytest.fail('a read'))
    assert widen(fw, "select id,songer from songtable where songer like '%B%' group by songer COLLATE NOCASE") is None


def test_a_genre_tag_is_not_split_at_an_artists_words(fw, songs):
    Config(fw, SPLITARTISTS=1, SPLITGENRES=1)
    songs.execute("update songtable set style='Pop feat. Jazz; Soul' where title='one'")
    assert widen(fw, "select * from songtable where style like 'Pop'") is None
    assert titles(songs, widen(fw, "select * from songtable where style like 'Soul'")) == ['one']


def test_a_tag_is_split_at_its_first_sixteen_names(fw, songs):
    Config(fw, SPLITARTISTS=1)
    names = [f'N{i:02d}' for i in range(1, 18)]
    has = fw.fn('tag_split_has', C.c_int, C.c_char_p, C.c_char_p, C.c_int)
    assert [bool(has('; '.join(names).encode(), n.encode(), 1)) for n in names] == [True] * 16 + [False]


def test_a_bare_albumsonger_term_is_left_alone(fw):
    """library_query rewrites a bare albumsonger to ifnull(nullif(albumsonger,''),songer) before this widens, so this
    only sees that form; the bare column is not one of the terms it knows."""
    Config(fw, SPLITARTISTS=1)
    assert widen(fw, "select * from songtable where albumsonger like 'B'") is None


# The list builder. The lists are conftest's Rows deques, and the push is wrapped to copy the list's name string as the
# firmware's push copies it. A Q2 record's name fields are 4-byte pointers and P() reads 8 bytes of each here, so the
# name strings are kept below 4 GB (low_string): a neighbouring slot then reads as zero, as it does on the Q2.
FIELD = {}  # the list's name field, set by run()
# The genre list is not run here: a genre row's artist slot reads across its genre pointer on the host.
_arena = []


def low_string(data):
    """A NUL-ended copy in memory below 4 GB."""
    if not _arena:
        libc = C.CDLL(None)
        libc.mmap.restype = C.c_void_p
        libc.mmap.argtypes = [C.c_void_p, C.c_size_t, C.c_int, C.c_int, C.c_int, C.c_long]
        base = libc.mmap(None, 1 << 20, 3, 0x22 | 0x40, -1, 0)  # PROT_READ|WRITE, PRIVATE|ANONYMOUS|32BIT
        assert base not in (None, 0, -1)
        _arena.extend([base, 0])
    base, used = _arena
    buf = data + b'\0'
    assert used + len(buf) <= 1 << 20
    C.memmove(base + used, buf, len(buf))
    _arena[1] = used + len(buf)
    return base + used


def text(addr, field):
    p = C.c_void_p.from_address(addr + O[field]).value
    return C.string_at(p).decode() if p else None


def row(keep, name, id_, field):
    rec = C.create_string_buffer(O['REC_SIZE'])
    keep.append(rec)
    C.c_int.from_buffer(rec, O['REC_ID']).value = id_
    if name is not None:
        C.c_void_p.from_buffer(rec, O[field]).value = low_string(name.encode())
    return C.addressof(rec)


@pytest.fixture
def deques(fw):
    rows, keep = Rows(fw), []

    def push(q, v, *_):  # the copy, and the list's name string copied as the firmware's push copies it
        copy = C.create_string_buffer(C.string_at(v, O['REC_SIZE']), O['REC_SIZE'])
        keep.append(copy)
        s = text(C.addressof(copy), FIELD['name'])
        if s is not None:
            C.c_void_p.from_buffer(copy, O[FIELD['name']]).value = low_string(s.encode())
        rows.push(q, C.addressof(copy))

    def less(a, b, out, *_):  # the stock comparator name_sort.c hands these untitled rows to: ASCII case aside
        key = lambda r: (text(r, FIELD['name']) or '').lower()
        C.cast(out, C.POINTER(C.c_uint))[0] = int(key(a) < key(b))
    fw.mock('fw__deque_push_back', push)
    fw.mock('stock_name_cmp_pinyin_trampoline', less)
    return rows, keep


def run(fw, deques, cls, spec):
    """tag_split_list over the stock rows spec (name, id): the new size, and the list as (name, id)."""
    rows, keep = deques
    FIELD['name'] = 'REC_GENRE' if cls == 0xf006 else 'REC_ARTIST'
    handle = rows.rows([row(keep, name, id_, FIELD['name']) for name, id_ in spec])
    size = fw.fn('tag_split_list', C.c_int, C.c_int, C.c_void_p)(cls, handle)
    return size, [(text(a, FIELD['name']), C.c_int.from_address(a + O['REC_ID']).value) for a in rows[handle]]


def test_split_names_are_listed_once_each_in_stock_order_and_unknown_last(fw, deques):
    Config(fw, SPLITARTISTS=1)
    spec = [('Alpha', 1), ('Beta; Gamma', 2), ('Delta / Alpha', 3), ('Zulu', 4), (None, -1)]
    assert run(fw, deques, 0xf004, spec) == (6, [('Alpha', 1), ('Beta', 2), ('Delta', 3), ('Gamma', 2), ('Zulu', 4),
                                                 (None, -1)])


@pytest.mark.parametrize('cls, want', [(0xf004, ['Beta', 'Gamma']), (0xf005, ['Beta; Gamma'])])
def test_the_artists_list_is_split_as_it_loads(fw, deques, cls, want):
    Config(fw, SPLITARTISTS=1)
    rows, keep = deques
    FIELD['name'] = 'REC_ARTIST'
    handle = rows.rows([row(keep, 'Beta; Gamma', 1, 'REC_ARTIST')])
    fw.var('fw_ctx_p_deque_showlist', C.c_ulong).value = handle
    fw.mock('stock_localclass_trampoline', lambda *_: 1)
    assert fw.fn('ringnav_localclass', C.c_int, C.c_int)(cls) == len(want)
    assert [text(a, 'REC_ARTIST') for a in rows[handle]] == want


def test_a_split_last_row_whose_names_are_listed_already_ends_the_list(fw, deques):
    Config(fw, SPLITARTISTS=1)
    assert run(fw, deques, 0xf004, [('Beta', 1), ('Zulu', 2), ('Zulu; Beta', 3)]) == (2, [('Beta', 1), ('Zulu', 2)])


def test_a_split_last_row_with_a_new_name_is_merged_in_order(fw, deques):
    Config(fw, SPLITARTISTS=1)
    assert run(fw, deques, 0xf004, [('Alpha', 1), ('Zulu', 2), ('Zulu; Beta', 3)])[1] == [
        ('Alpha', 1), ('Beta', 3), ('Zulu', 2)]


def test_case_aside_a_listed_name_wins_and_a_repeat_is_listed_once(fw, deques):
    Config(fw, SPLITARTISTS=1)
    assert run(fw, deques, 0xf004, [('Beta', 1), ('beta; BETA; Gamma', 2), ('Rho; rho', 4)])[1] == [
        ('Beta', 1), ('Gamma', 2), ('Rho', 4)]


def test_a_list_where_no_name_splits_is_left_as_it_is(fw, deques):
    """With a tag of no name at all in it: its row stays, as its songs are in no other."""
    Config(fw, SPLITARTISTS=1)
    spec = [('; ;', 1), ('Beta', 2), ('beta', 3), (None, -1)]
    assert run(fw, deques, 0xf004, spec) == (4, spec)
    assert not fw.calls('fw__create_deque')
    assert run(fw, deques, 0xf004, [('; ;', 1), ('Beta; Gamma', 2)])[1] == [('; ;', 1), ('Beta', 2), ('Gamma', 2)]


def test_the_switch_off_leaves_the_list_as_stock_has_it(fw, deques):
    Config(fw)
    assert run(fw, deques, 0xf004, [('Beta; Gamma', 1), (None, -1)]) == (2, [('Beta; Gamma', 1), (None, -1)])
    assert run(fw, deques, 0xf004, []) == (0, [])


def named(fw, tags, artists=1, name=b'A'):
    """tag_split_rows over rows whose artist tags are tags: their tags after."""
    rows, libc = Rows(fw), C.CDLL(None)
    libc.strdup.restype, libc.strdup.argtypes = C.c_void_p, [C.c_char_p]
    recs = [C.create_string_buffer(O['REC_SIZE']) for _ in tags]
    for rec, tag in zip(recs, tags):
        C.c_void_p.from_buffer(rec, O['REC_ARTIST']).value = libc.strdup(tag) if tag is not None else None
    list_ = rows.rows([C.addressof(r) for r in recs])  # the list holds its own copies of the rows
    fw.fn('tag_split_rows', None, C.c_void_p, C.c_uint, C.c_char_p, C.c_int)(list_, O['REC_ARTIST'], name, artists)
    return [C.c_char_p.from_address(r + O['REC_ARTIST']).value for r in rows[list_]]


TAGS = [b'A', b'a', b'A; B', b'C feat. A', b'AB; C', None]


def test_an_artists_album_rows_take_the_pages_name_where_their_tag_names_it(fw):
    """A row of the artist's albums carries one song's tag; what it opens asks by that tag."""
    Config(fw, SPLITARTISTS=1)
    assert named(fw, TAGS) == [b'A', b'a', b'A', b'A', b'AB; C', None]
    assert named(fw, TAGS, name=b'') == TAGS and named(fw, TAGS, artists=0) == TAGS  # no name; Split Genres is off


def test_the_switch_off_leaves_an_artists_album_rows_alone(fw):
    Config(fw)
    assert named(fw, TAGS) == TAGS


def test_a_widened_albums_query_leaves_stocks_own_test_of_the_tag_out(fw, songs):
    """Stock's row callback of an album artist's albums drops a row whose tag is not its argument, the page's name."""
    Config(fw, SPLITARTISTS=1)
    seen = []
    fw.mock('stock_content_query_trampoline', lambda db, sql, row_, arg, sort, *_: seen.append(arg) or 0)
    run = fw.fn('ringnav_content_query', C.c_int, C.c_char_p, C.c_char_p, C.c_void_p, C.c_char_p, C.c_int)
    for name in (b'B', b'Bobby', b'Nobody'):
        name = C.create_string_buffer(name)
        run(b'db', b"select id,album,songer,fileurl from songtable where songer like '%s' group by album" % name.value,
            None, C.cast(name, C.c_char_p), 1)
    assert not seen[0] and seen[1] and seen[2]  # B is named among others; the other two keep stock's test


def test_out_of_memory_for_a_name_leaves_the_list_as_stock_has_it(fw, deques):
    Config(fw, SPLITARTISTS=1)
    spec = [('L' * 700, 1), ('Beta; Gamma', 2)]
    faults.arm(fw, calloc_from=600)  # the long name's own copy, in the names already listed
    got = run(fw, deques, 0xf004, spec)
    faults.arm(fw)
    assert faults.failed(fw) and got == (2, spec)


def test_out_of_memory_at_the_querys_end_leaves_stocks_query(fw, songs):
    """Cut short there, the query would lose the terms after the name: other albums' songs."""
    Config(fw, SPLITARTISTS=1)
    sql = "select * from songtable where " + ' ' * 600 + "songer like 'B' and album like 'X'" + ' ' * 3000
    assert widen(fw, sql).rstrip().endswith("album like 'X'")
    faults.arm(fw, realloc=2)
    got = widen(fw, sql)
    faults.arm(fw)
    assert faults.failed(fw) and got is None
