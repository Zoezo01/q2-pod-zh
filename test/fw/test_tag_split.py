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
from faults import library  # noqa: F401 (a fixture, by name)
import pytest

from conftest import O, Config, Rows, high_halves, libc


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


def test_a_feat_word_is_whole_beside_anything_but_an_ascii_letter_or_digit(fw):
    """A to Z, a to z and 0 to 9 beside the word, their ends included, keep it part of a name; the byte just past each
    of those ranges does not."""
    has = fw.fn('tag_split_has', C.c_int, C.c_char_p, C.c_char_p, C.c_int)
    for c in 'azAZ09':
        assert not has(f'A{c}feat. B'.encode(), b'B', 1) and not has(f'A featuring{c}B'.encode(), b'A', 1)
    for c in '@[`{/:':
        assert has(f'A{c}feat. B'.encode(), b'B', 1) and has(f'A featuring{c}B'.encode(), b'A', 1)


def test_only_a_two_byte_letter_beside_featuring_keeps_it_part_of_a_name(fw):
    """Two-byte letters run from U+00C0 to U+07FF, NKo's at the end among them; a no-break space (U+00A0) is no letter,
    nor is a letter of three bytes (Thai's)."""
    has = fw.fn('tag_split_has', C.c_int, C.c_char_p, C.c_char_p, C.c_int)
    assert not has('A featuringߊB'.encode(), b'A', 1)
    assert has('A featuring B'.encode(), b'A', 1) and has('A featuringก'.encode(), b'A', 1)


def test_a_tab_beside_a_name_is_trimmed_as_a_space_is(fw):
    has = fw.fn('tag_split_has', C.c_int, C.c_char_p, C.c_char_p, C.c_int)
    assert has(b'A;\tB', b'B', 1) and has(b'A\t; B', b'A', 1)


def test_spaces_between_a_bracket_and_its_feat_word_keep_the_name_bracketed(fw):
    has = fw.fn('tag_split_has', C.c_int, C.c_char_p, C.c_char_p, C.c_int)
    assert has(b'A ( feat. B)', b'A', 1) and has(b'A ( feat. B)', b'B', 1) and not has(b'A ( feat. B) C', b'C', 1)


def test_a_slash_with_a_space_on_one_side_only_joins(fw):
    has = fw.fn('tag_split_has', C.c_int, C.c_char_p, C.c_char_p, C.c_int)
    assert not has(b'Rock /Pop', b'Rock', 0)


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


@pytest.mark.parametrize('term', ["'B", "''", "'B'collate nocase", "'B''", "'%B%'"])
def test_only_a_complete_nonempty_name_starts_a_tag_lookup(fw, songs, term):
    Config(fw, SPLITARTISTS=1)
    assert widen(fw, "select * from songtable where songer like " + term) is None
    assert not fw.calls('sqlite3_exec')


def test_a_composed_where_keeps_the_other_terms(fw, songs):
    Config(fw, SPLITARTISTS=1)
    rows = titles(songs, widen(fw, "select * from songtable where album like 'X' and songer like 'B'"))
    assert rows == ['four', 'one']  # both of album X's songs that name B, and no other album's


def test_a_like_inside_an_album_name_never_starts_a_tag_lookup(fw, songs):
    Config(fw, SPLITARTISTS=1)
    sql = "select * from songtable where album like 'It''s songer like ' and style like ' Pop'"
    assert widen(fw, sql) is None
    assert not fw.calls('sqlite3_exec')
    assert widen(fw, sql + " and songer like 'B'").startswith(sql + ' and (songer')


def test_a_term_closed_by_a_bracket_is_widened_too(fw, songs):
    Config(fw, SPLITARTISTS=1)
    got = widen(fw, "select * from songtable where (songer like 'B')")
    assert got and titles(songs, got) == ['eight', 'four', 'one', 'two']


def test_a_genre_term_widens_on_the_genre_rule(fw, songs):
    Config(fw, SPLITGENRES=1)
    assert titles(songs, widen(fw, "select * from songtable where style like 'Pop'")) == ['four', 'one', 'two']
    assert titles(songs, widen(fw, "select * from songtable where style like 'Rock'")) == ['five', 'one', 'three']


def test_a_name_with_a_z_or_a_bracket_is_widened_to_its_tags(fw, songs):
    """The name is looked for in the tags with A to Z lowered and the rest as it is: Z is the last letter lowered, and
    [ the byte after it."""
    Config(fw, SPLITARTISTS=1)
    songs.executemany('insert into songtable (title, songer) values (?,?)',
                      [('ten', 'Rihanna feat. Jay-Z'), ('eleven', 'C (feat. B [Live])')])
    for name, want in (('Jay-Z', ['ten']), ('B [Live]', ['eleven'])):
        sql = widen(fw, f"select * from songtable where songer like '{name}'")
        assert sql and titles(songs, sql) == want


def test_a_long_name_is_widened_as_a_short_one_is(fw, songs):
    """An ensemble credited as one name of 83 characters, its commas joining it into one."""
    Config(fw, SPLITARTISTS=1)
    name = 'Orchestra of the Age of Enlightenment, Sir Simon Rattle, Choir of the Enlightenment'
    songs.execute('insert into songtable (title, songer) values (?,?)', ('ten', f'{name}; Cecilia Bartoli'))
    answer = songs_run(songs)

    def sqlite_exec(*args):  # SQL that sqlite cannot run answers SQLITE_ERROR
        try:
            return answer(*args)
        except sqlite3.Error:
            return 1
    fw.mock('sqlite3_exec', sqlite_exec)
    sql = widen(fw, f"select * from songtable where songer like '{name}'")
    assert sql and titles(songs, sql) == ['ten']


def test_an_album_term_is_left_alone_with_split_genres_on(fw, songs):
    """A double album's halves keep their own pages: an album is not a genre."""
    Config(fw, SPLITARTISTS=1, SPLITGENRES=1)
    songs.execute("insert into songtable (title, songer, style, album) values "
                  "('ten', 'OutKast', 'Hip Hop', 'Speakerboxxx / The Love Below')")
    assert widen(fw, "select * from songtable where album like 'Speakerboxxx'") is None


def test_a_term_widens_only_with_its_own_switch_on(fw, songs):
    Config(fw, SPLITGENRES=1)
    assert widen(fw, "select * from songtable where songer like 'B'") is None
    assert titles(songs, widen(fw, "select * from songtable where style like 'Pop'")) == ['four', 'one', 'two']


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


def short_for(fw, answer):
    """answer, the memory short only while the tags are read."""
    def short(*args):
        faults.arm(fw, realloc=2)
        got = answer(*args)
        faults.arm(fw)
        return got
    return short


def test_out_of_memory_for_the_tags_matches_the_name_within_them(fw, songs):
    Config(fw, SPLITARTISTS=1)
    orchestra(songs, 90, more=OTHER)
    sql, answer = "select * from songtable where songer like 'London Symphony Orchestra'", songs_run(songs)
    fw.mock('sqlite3_exec', short_for(fw, answer))
    assert len(titles(songs, widen(fw, sql))) == 91 and faults.failed(fw)
    fw.mock('sqlite3_exec', answer)
    assert len(titles(songs, widen(fw, sql))) == 90  # nothing was kept


def test_out_of_memory_for_the_tags_matches_the_name_anywhere_in_the_tags(fw, songs):
    """Short of memory, the name is matched anywhere in the tag: Ava's songs, and Avalanches' with it inside, not Nirvana's."""
    Config(fw, SPLITARTISTS=1)
    songs.executemany('insert into songtable (title, songer) values (?,?)', [('ten', 'Ava; Bo'), ('eleven', 'Nirvana'), ('twelve', 'Avalanches')])
    answer = songs_run(songs)
    fw.mock('sqlite3_exec', short_for(fw, answer))
    sql = widen(fw, "select * from songtable where songer like 'Ava'")
    assert faults.failed(fw) and sql and titles(songs, sql) == ['ten', 'twelve']


def test_out_of_memory_for_the_kept_term_leaves_the_name_widened(fw, songs):
    """A copy that could not be kept is not taken for a name with no tags: the next ask reads the library again."""
    Config(fw, SPLITARTISTS=1)
    sql = "select * from songtable where songer like 'B'"
    got = widen(fw, sql)
    want, term = titles(songs, got), got[got.index(' or ') + 4:-1]  # songer in ('A; B', ...)
    faults.arm(fw, strdup_of=term.encode())
    again = widen(fw, sql)
    faults.arm(fw)
    assert faults.failed(fw) and again and titles(songs, again) == want
    again = widen(fw, sql)
    assert again and titles(songs, again) == want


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


def test_widening_holds_only_the_last_name_s_term(fw, songs):
    """The text it returns is the caller's to free; of the names asked, only the last one's term is kept, and a text cut
    short by memory is let go."""
    Config(fw, SPLITARTISTS=1)
    sql_of, free = fw.fn('tag_split_sql', C.c_void_p, C.c_char_p), fw.fn('__wrap_free', None, C.c_void_p)

    def ask(sql):
        out = sql_of(sql.encode())
        free(out)
        return out
    assert ask("select * from songtable where songer like 'B'")
    held = faults.held(fw)  # B's term and its key
    assert ask("select * from songtable where songer like 'A'") and ask("select * from songtable where songer like 'A'")
    assert faults.held(fw) == held
    faults.arm(fw, realloc=2)
    assert not ask("select * from songtable where " + ' ' * 600 + "songer like 'A' and album like 'X'" + ' ' * 3000)
    faults.arm(fw)
    assert faults.failed(fw) and faults.held(fw) == held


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
# A genre row's artist slot reads across its genre pointer on the host, so a genre row the push copies reads its
# genre's address there; the genre list's test keeps stock's genre rows on far_string's copies, where it reads none.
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
    fw.var('fw_ctx_tools_pdeq_directory', C.c_ulong).value = rows.rows()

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
    rows, _ = deques
    assert rows.peak == len(spec) + 3 and rows.live() == 6
    assert len(fw.calls('fw__deque_push_back')) == 3
    assert not fw.calls('fw__create_deque') and not fw.calls('fw_deque_assign')


@pytest.mark.parametrize('cls, want', [(0xf004, ['Beta', 'Gamma']), (0xf005, ['Beta; Gamma'])])
def test_the_artists_list_is_split_as_it_loads(fw, deques, cls, want):
    Config(fw, SPLITARTISTS=1)
    rows, keep = deques
    FIELD['name'] = 'REC_ARTIST'
    handle = rows.rows()
    fw.var('fw_ctx_p_deque_showlist', C.c_ulong).value = handle
    fw.mock('getAllArtist' if cls == 0xf004 else 'getAllComposer',
            lambda *_: rows.push(handle, row(keep, 'Beta; Gamma', 1, 'REC_ARTIST')) or 1)
    assert fw.fn('ringnav_localclass', C.c_int, C.c_int)(cls) == len(want)
    assert [text(a, 'REC_ARTIST') for a in rows[handle]] == want


def test_the_genres_list_is_split_as_it_loads(fw, deques):
    """Its split tag's genres are listed already, so no row is made: a new one's copy reads across (FIELD's note)."""
    Config(fw, SPLITGENRES=1)
    rows, keep = deques
    FIELD['name'] = 'REC_GENRE'
    handle = rows.rows()
    fw.var('fw_ctx_p_deque_showlist', C.c_ulong).value = handle

    def genres(*_):
        for name, id_ in (('Pop', 1), ('Rock', 2), ('Rock; Pop', 3)):
            rows.push(handle, row(keep, name, id_, 'REC_GENRE'))
        return 3
    fw.mock('getAllGenre', genres)
    assert fw.fn('ringnav_localclass', C.c_int, C.c_int)(0xf006) == 2
    assert [text(a, 'REC_GENRE') for a in rows[handle]] == ['Pop', 'Rock']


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


def test_what_follows_a_bracketed_name_up_to_the_next_separator_is_not_listed(fw, deques):
    Config(fw, SPLITARTISTS=1)
    assert run(fw, deques, 0xf004, [('A (feat. B) Live; D', 1)])[1] == [('A', 1), ('B', 1), ('D', 1)]


def test_the_unknown_row_stays_last_after_a_new_name_that_sorts_after_every_other(fw, deques):
    Config(fw, SPLITARTISTS=1)
    spec = [('Alpha', 1), ('Beta; Zeta', 2), (None, -1)]
    assert run(fw, deques, 0xf004, spec) == (4, [('Alpha', 1), ('Beta', 2), ('Zeta', 2), (None, -1)])


def test_a_tag_of_one_name_and_a_stray_separator_or_space_is_that_name(fw, deques):
    Config(fw, SPLITARTISTS=1)
    assert run(fw, deques, 0xf004, [('Beta', 1), ('Beta;', 2), ('Gamma ', 3)]) == (2, [('Beta', 1), ('Gamma', 3)])


@pytest.mark.parametrize('spec, want', [
    ([('Bush', 1), ('Rush; Yes', 2)], [('Bush', 1), ('Rush', 2), ('Yes', 2)]),
    ([('Loverboy', 1), ('Love; Yes', 2)], [('Love', 2), ('Loverboy', 1), ('Yes', 2)]),
    ([('Love', 1), ('Loverboy; Yes', 2)], [('Love', 1), ('Loverboy', 2), ('Yes', 2)]),
], ids=['bush-rush', 'loverboy-love', 'love-loverboy'])
def test_names_a_letter_apart_or_one_the_start_of_another_are_each_listed(fw, deques, spec, want):
    """Names that land on one place of the set of names listed: Bush and Rush, a letter apart, and Love and Loverboy,
    one the start of the other, in either order."""
    Config(fw, SPLITARTISTS=1)
    assert run(fw, deques, 0xf004, spec)[1] == want


def test_a_split_row_s_name_fields_take_its_names_only_where_they_hold_its_tag(fw, deques):
    """Its name, which holds the tag too, takes each name; its title, which is something else, stays."""
    Config(fw, SPLITARTISTS=1)
    rows, keep = deques
    fields = 'REC_NAME', 'REC_TITLE', 'REC_ARTIST'

    def push(q, v, *_):  # the copy, and its strings copied as stock's push copies them
        copy = C.create_string_buffer(C.string_at(v, O['REC_SIZE']), O['REC_SIZE'])
        keep.append(copy)
        for field in fields:
            s = text(C.addressof(copy), field)
            if s is not None:
                C.c_void_p.from_buffer(copy, O[field]).value = low_string(s.encode())
        rows.push(q, C.addressof(copy))
    fw.mock('fw__deque_push_back', push)
    FIELD['name'] = 'REC_ARTIST'
    rec = C.create_string_buffer(O['REC_SIZE'])
    keep.append(rec)
    C.c_int.from_buffer(rec, O['REC_ID']).value = 1
    for field, s in zip(fields, (b'Beta; Gamma', b'Song', b'Beta; Gamma')):
        C.c_void_p.from_buffer(rec, O[field]).value = low_string(s)
    handle = rows.rows([C.addressof(rec)])
    assert fw.fn('tag_split_list', C.c_int, C.c_int, C.c_void_p)(0xf004, handle) == 2
    assert [tuple(text(a, f) for f in fields) for a in rows[handle]] == [('Beta', 'Song', 'Beta'),
                                                                         ('Gamma', 'Song', 'Gamma')]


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


@pytest.mark.parametrize('config', [{}, {'SPLITARTISTS': 1}])
def test_genres_stay_as_tagged_unless_their_own_switch_is_on(fw, deques, config):
    """docs/manual/guide.html: Split Genres is off by default."""
    Config(fw, **config)
    tagged = [('Pop', 1), ('Rock', 2), ('Rock; Pop', 3)]
    assert run(fw, deques, 0xf006, tagged) == (3, tagged)


FAR = iter(high_halves(64))  # this file's (conftest)


def far_string(data):
    """A NUL-ended copy at a multiple of 4 GB, above ASan's shadow: the low half of its address is 0, so the 8-byte read
    of a genre row's artist slot, which takes in that half, reads none, as the Q2's 4-byte slot does."""
    want = next(FAR) << 32
    assert libc.mmap(want, 4096, 3, 0x100022, -1, 0) == want  # PRIVATE|ANONYMOUS|FIXED_NOREPLACE
    C.memmove(want, data + b'\0', len(data) + 1)
    return want


def test_the_genres_list_is_split_on_the_genre_rule_with_its_own_switch(fw, deques):
    Config(fw, SPLITGENRES=1)
    rows, keep = deques
    FIELD['name'] = 'REC_GENRE'
    recs = []
    for name, id_ in [('Pop', 1), ('Rock; Pop', 2), ('Soul feat. Jazz', 3)]:
        rec = C.create_string_buffer(O['REC_SIZE'])
        keep.append(rec)
        C.c_int.from_buffer(rec, O['REC_ID']).value = id_
        C.c_void_p.from_buffer(rec, O['REC_GENRE']).value = far_string(name.encode())
        recs.append(C.addressof(rec))
    handle = rows.rows(recs)
    assert fw.fn('tag_split_list', C.c_int, C.c_int, C.c_void_p)(0xf006, handle) == 3
    assert [(text(a, 'REC_GENRE'), C.c_int.from_address(a + O['REC_ID']).value) for a in rows[handle]] == [
        ('Pop', 1), ('Rock', 2), ('Soul feat. Jazz', 3)]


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


def loaded(fw, cls, field, tags, at, name, unknown=0):
    """ringnav_localclass(cls) over rows whose tags at field are tags, classinfo naming the page name at at and its
    Unknown genre flag (0xc) unknown: their tags after."""
    rows, libc = Rows(fw), C.CDLL(None)
    libc.strdup.restype, libc.strdup.argtypes = C.c_void_p, [C.c_char_p]
    info = fw.var('fw_ctx_g_local_classinfo_save', C.c_char * 912)
    C.memmove(C.addressof(info) + at, name + b'\0', len(name) + 1)
    info[0xc] = bytes([unknown])
    recs = [C.create_string_buffer(O['REC_SIZE']) for _ in tags]
    for rec, tag in zip(recs, tags):
        C.c_void_p.from_buffer(rec, O[field]).value = libc.strdup(tag)
    handle = rows.rows() if cls == 0xff03 else rows.rows([C.addressof(r) for r in recs])
    fw.var('fw_ctx_p_deque_showlist', C.c_ulong).value = handle
    if cls == 0xff03:
        staging = fw.var('fw_ctx_tools_pdeq_directory', C.c_ulong)
        staging.value = rows.rows()

        def albums(genre, *_):
            assert (C.string_at(genre) if genre else None) == (None if unknown else name)
            for r in recs:
                rows.push(staging.value, C.addressof(r))
            return len(recs)

        fw.mock('getAlbumByGenre', albums)
    else:
        fw.mock('stock_localclass_trampoline', lambda *_: len(tags))
    assert fw.fn('ringnav_localclass', C.c_int, C.c_int)(cls) == len(tags)
    return [C.c_char_p.from_address(r + O[field]).value for r in rows[handle]]


def test_a_genres_album_rows_take_the_pages_name_but_not_on_the_unknown_genres_page(fw):
    """As an artist's: a genre's albums (0xff03) whose tag names the genre among others take its name. The Unknown
    genre's page (classinfo's flag at 0xc) has no name to give."""
    Config(fw, SPLITGENRES=1)
    tags = [b'Rock; Pop', b'Pop']
    assert loaded(fw, 0xff03, 'REC_GENRE', tags, 0x30d, b'Rock') == [b'Rock', b'Pop']
    assert loaded(fw, 0xff03, 'REC_GENRE', tags, 0x30d, b'Rock', unknown=1) == tags


@pytest.mark.parametrize('field, at, tag, name', [('REC_ARTIST', 0x10d, b'Beta; Gamma', b'Beta'),
                                                  ('REC_GENRE', 0x30d, b'Rock; Pop', b'Rock')])
def test_an_albums_songs_keep_their_own_tags_under_the_pages_name(fw, field, at, tag, name):
    """The page's name goes over its album rows alone: the songs of an album opened from it (0xff10) keep theirs."""
    Config(fw, SPLITARTISTS=1, SPLITGENRES=1)
    assert loaded(fw, 0xff10, field, [tag], at, name) == [tag]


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


def test_a_names_query_reaches_stock_widened(fw, songs):
    Config(fw, SPLITARTISTS=1)
    seen = []
    fw.mock('stock_content_query_trampoline', lambda db, sql, *_: seen.append(C.string_at(sql).decode()) or 0)
    run = fw.fn('ringnav_content_query', C.c_int, C.c_char_p, C.c_char_p, C.c_void_p, C.c_char_p, C.c_int)
    run(b'db', b"select * from songtable where songer like 'B'", None, None, 1)
    assert titles(songs, seen[0]) == ['eight', 'four', 'one', 'two']


def test_a_listed_name_needs_no_copy_for_the_set(fw, deques):
    Config(fw, SPLITARTISTS=1)
    name = 'L' * 700
    faults.arm(fw, strdup_of=name.encode())
    got = run(fw, deques, 0xf004, [(name, 1), ('Beta; Gamma; ' + name, 2), ('Gamma; Z', 3)])
    faults.arm(fw)
    assert not faults.failed(fw) and got == (4, [('Beta', 2), ('Gamma', 2), (name, 1), ('Z', 3)])


def test_out_of_memory_for_the_longest_part_leaves_the_list_as_stock_has_it(fw, deques):
    Config(fw, SPLITARTISTS=1)
    spec = [('Alpha', 1), ('Beta; ' + 'L' * 700, 2)]
    faults.arm(fw, calloc_from=701)
    got = run(fw, deques, 0xf004, spec)
    faults.arm(fw)
    assert faults.failed(fw) and got == (2, spec)


def test_no_room_to_merge_drops_only_the_appended_rows(fw, deques):
    Config(fw, SPLITARTISTS=1)
    rows, _ = deques
    spec = [('Alpha', 1), ('Beta; Alpha', 2), (None, -1)]
    fw.mock('fw__deque_push_back', lambda q, v, *_: rows.push(q, v) or faults.arm(fw, calloc_from=1))
    got = run(fw, deques, 0xf004, spec)
    faults.arm(fw)
    assert faults.failed(fw) and got == (len(spec), spec)
    assert rows.peak == len(spec) + 1 and rows.live() == len(spec)


def test_building_the_list_holds_nothing_after_it(fw, deques):
    """Only the final rows survive the merge. Yes and Pink sit at the two ends of the names' table."""
    Config(fw, SPLITARTISTS=1)
    rows, _ = deques
    held = faults.held(fw)
    assert run(fw, deques, 0xf004, [('Alpha', 1), ('Beta', 2)])[0] == 2 and faults.held(fw) == held  # nothing splits
    live = rows.live()
    assert run(fw, deques, 0xf004, [('Pink', 1), ('Rush; Yes', 2)])[0] == 3
    assert faults.held(fw) == held and rows.live() == live + 3


def test_out_of_memory_from_the_start_leaves_the_list_and_answers_its_size(fw, deques):
    Config(fw, SPLITARTISTS=1)
    run(fw, deques, 0xf004, [('Alpha', 1)])  # the settings, read on the first list
    faults.arm(fw, calloc_from=2)  # not even a mark for each of the two rows
    got = run(fw, deques, 0xf004, [('Beta; Gamma', 1), ('Delta', 2)])
    faults.arm(fw)
    assert faults.failed(fw) and got == (2, [('Beta; Gamma', 1), ('Delta', 2)])


def test_out_of_memory_at_the_querys_end_leaves_stocks_query(fw, songs):
    """Cut short there, the query would lose the terms after the name: other albums' songs."""
    Config(fw, SPLITARTISTS=1)
    sql = "select * from songtable where " + ' ' * 600 + "songer like 'B' and album like 'X'" + ' ' * 3000
    assert widen(fw, sql).rstrip().endswith("album like 'X'")
    faults.arm(fw, realloc=2)
    got = widen(fw, sql)
    faults.arm(fw)
    assert faults.failed(fw) and got is None


def test_out_of_memory_for_a_later_terms_name_leaves_stocks_query(fw, songs):
    """Each term is widened, and with no memory stock's query runs whole, not one with only its first term widened."""
    Config(fw, SPLITARTISTS=1, SPLITGENRES=1)
    sql, answer = "select * from songtable where style like 'Pop' and songer like 'B'", songs_run(songs)
    assert titles(songs, widen(fw, sql)) == ['four', 'one', 'two']  # both terms widened

    def read_then_short(handle, query, callback, ctx, *_):  # the first term's tags read, the memory runs out
        got = answer(handle, query, callback, ctx)
        if callback:
            faults.arm(fw, calloc_from=1)
        return got
    fw.mock('sqlite3_exec', read_then_short)
    got = widen(fw, sql)
    faults.arm(fw)
    assert faults.failed(fw) and got is None
