"""The payload's own Library pages, end to end on a fake AWTK: library_lists.c's Shuffle, Most Played, Long Songs, Era
and Tidal Downloads, ratings.c's Ratings and Now Playing's heart, navigation.c's Chapters, settings.c's Streaming
Configuration, scrobble_ui.c's Upload Scrobbles, the Library and Streaming pages (home.c) and the About page stock
builds and the payload rearranges, Folder view's hooks, the queue menu's tracks and the playlist editor's records
(playlists.c)."""
import ctypes as C
import random
import re
import sqlite3
import struct

import pytest

import faults
import host
import messy_playlists
from conftest import FNV_PRIME, O, Deques, Files, box, dir_readdir, favdir_card, fnv1a, high_halves, in_fork, libc, ui_name, stock_stub
from conftest import Rows as HeldRows  # Rows here is Folder view's list
from test_addon import Pg  # test_addon.py keeps the mirror
from test_coverflow import SONGTABLE
from test_nav_display_library import Ple  # playlists.c's editor state
from test_nav_loop import Keys, stock_bytes  # noqa: F401 (fixture)
from test_nav_painters import i32 as signed
from test_navigation import Sa, listen_key  # test_navigation.py keeps the mirror
from test_tidal import HEARTS, urls_play

KEY_RETURN, KEY_CENTER, KEY_PREV, KEY_NEXT, KEY_PLAY = (O[k] for k in ('KEY_RETURN', 'KEY_CENTER', 'KEY_PREV', 'KEY_NEXT', 'KEY_PLAY'))
EVT_CLICK, EVT_DESTROY, EVT_KEY_UP, EVT_POINTER_DOWN, EVT_POINTER_ABORT = (
    O[k] for k in ('EVT_CLICK', 'EVT_DESTROY', 'EVT_KEY_UP', 'EVT_POINTER_DOWN', 'EVT_POINTER_ABORT'))
W_PARENT, W_EMITTER, EVENT_KEY = O['W_PARENT'], O['W_EMITTER'], O['EVENT_KEY']
REC_ID, REC_TYPE, REC_CUE_START = O['REC_ID'], O['REC_TYPE'], O['REC_CUE_START']
PLAYS_SLOTS, RATE_SLOTS, RESUME_SLOTS = O['PLAYS_SLOTS'], O['RATE_SLOTS'], O['RESUME_SLOTS']
LONG_SONG_S, RATE_HOLD_MS = O['LONG_SONG_S'], O['RATE_HOLD_MS']
LIBRARY, FOLDER = 0xf001, 1
STOP, REPEAT = 11, 8  # a handler's RET_STOP; a timer's RET_REPEAT
PLAYS_FILE, RESUME_FILE = '/mnt/data/ringnav-plays', '/mnt/data/ringnav-resume'
RATINGS, ALBUM_RATINGS, LENGTHS = '/mnt/data/ringnav-ratings', '/mnt/data/ringnav-album-ratings', '/mnt/data/ringnav-durations-v1'
FAV_CLICK = 0x540488  # Now Playing's heart: stock's My Fav toggle
TIDAL_DIR = '/mnt/mmc/.tidal'
DOT = '·'
HEART, NO_HEART = '♥', '♡'
CLICK = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)
EVT_WINDOW_FOREGROUND = O['EVT_WINDOW_FOREGROUND']
ROW = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_int, C.POINTER(C.c_char_p), C.POINTER(C.c_char_p))  # sqlite3_exec's
TICK = C.CFUNCTYPE(C.c_int, C.c_void_p)
TYPES = {'window_create': 'window', 'list_item_create': 'list_item', 'hscroll_label_create': 'hscroll_label',
         'image_create': 'image', 'button_create': 'button', 'scroll_view_create': 'scroll_view',
         'list_view_create': 'list_view', 'label_create': 'label'}


class Ui:
    """AWTK as a tree of zeroed widgets: what the C builds, names, writes, shows and hooks, kept per widget, with
    the timers, the windows (the newest on top) and where navigation went: toasts, plays and backs."""
    def __init__(self, fw):
        self.fw, self.blocks, self.cstrings = fw, {}, {}
        self.kind, self.kids = {}, {0: []}
        self.text, self.name, self.image, self.props = {}, {}, {}, {}
        self.hidden, self.dull = set(), set()
        self.handlers, self.windows, self.timers, self.tick = [], [], {}, 0
        self.toasts, self.played, self.went, self.backs, self.offs = [], [], [], 0, []
        self.deques = Deques(fw)
        for kind in TYPES:
            fw.mock(kind, lambda parent, x, y, w, h, *_, k=kind: self.new(k, parent, x, y, w, h))
        fw.mock('widget_factory_create_widget', lambda f, kind, parent, x, y, w, *_: self.new(C.string_at(kind).decode(), parent, x, y, w, 0))
        fw.mock('widget_set_text_utf8', lambda w, s, *_: self.text.__setitem__(w, C.string_at(s).decode()))
        fw.mock('widget_get_text_utf8', self.get_text)
        fw.mock('widget_set_name', lambda w, s, *_: self.name.__setitem__(w, C.string_at(s).decode()))
        fw.mock('widget_get_prop_str', self.prop_str)
        fw.mock('widget_get_type', lambda w, *_: self.cstr(TYPES.get(self.kind.get(w, ''), self.kind.get(w, ''))))
        fw.mock('widget_set_prop_int', lambda w, k, v, *_: self.props.__setitem__((w, C.string_at(k).decode()), signed(v)))
        fw.mock('widget_get_prop_int', lambda w, k, d, *_: self.props.get((w, C.string_at(k).decode()), signed(d)))
        fw.mock('widget_set_prop_str', lambda w, k, v, *_: self.props.__setitem__((w, C.string_at(k).decode()), C.string_at(v).decode()))
        fw.mock('widget_set_visible', lambda w, v, *_: (self.hidden.discard if v & 0xff else self.hidden.add)(w))
        fw.mock('widget_get_visible', lambda w, *_: w not in self.hidden)
        fw.mock('widget_set_sensitive', lambda w, v, *_: (self.dull.discard if v & 0xff else self.dull.add)(w))
        fw.mock('widget_get_child', lambda w, i, *_: self.child(w, i & 0xffffffff))
        fw.mock('widget_count_children', lambda w, *_: len(self.kids.get(w, ())))
        fw.mock('widget_lookup', lambda w, name, deep, *_: self.lookup(w, C.string_at(name).decode(), deep & 0xff))
        fw.mock('widget_restack', lambda w, i, *_: self.restack(w, i & 0xffffffff))
        fw.mock('widget_destroy', lambda w, *_: self.destroy(w))
        fw.mock('widget_destroy_children', lambda w, *_: [self.destroy(k) for k in list(self.kids.get(w, ()))] and 0)
        fw.mock('image_base_set_image', lambda w, s, *_: self.image.__setitem__(w, C.string_at(s).decode()))
        fw.mock('widget_on', self.on)
        fw.mock('widget_off_by_func', lambda w, evt, fn, ctx, *_: self.offs.append((w, evt, fn, ctx)))
        fw.mock('timer_add', self.add_timer)
        fw.mock('timer_remove', lambda t, *_: self.timers.pop(t & 0xffffffff, None) and 0)
        fw.mock('window_manager_get_top_window', lambda *_: self.windows[-1] if self.windows else 0)
        fw.mock('navigator_to_with_context', self.navigate)
        fw.mock('navigator_to', lambda name, *_: self.went.append(C.string_at(name).decode()))
        fw.mock('navigator_back', lambda *_: setattr(self, 'backs', self.backs + 1))

    def cstr(self, value):
        """A NUL-terminated copy of value the C may keep: one buffer per distinct string."""
        return C.addressof(self.cstrings.setdefault(value, C.create_string_buffer(value.encode())))

    def new(self, kind, parent, x, y, w, h):
        block = C.create_string_buffer(0x200)
        if kind == 'window_create' and not w:
            w, h = 375, 320  # stock's pages fill the screen
        struct.pack_into('<4i', block, 0, *(signed(v) for v in (x, y, w, h)))
        struct.pack_into('<Q', block, W_PARENT, parent)
        at = C.addressof(block)
        self.blocks[at], self.kind[at], self.kids[at] = block, kind, []
        self.kids.setdefault(parent, []).append(at)
        if kind == 'window_create':
            self.windows.append(at)
        return at

    def parent(self, w):
        return C.c_void_p.from_address(w + W_PARENT).value or 0

    def child(self, w, i):
        kids = self.kids.get(w, [])
        return kids[i] if i < len(kids) else 0

    def get_text(self, w, out, n, *_):
        s = self.text.get(w, '').encode()[:n - 1]
        C.memmove(out, s + b'\0', len(s) + 1)
        return 0

    def prop_str(self, w, key, default, *_):
        key = C.string_at(key).decode()
        value = {'name': self.name, 'image': self.image}.get(key, {}).get(w)
        if value is None:
            value = self.props.get((w, key))
        return self.cstr(value) if isinstance(value, str) else default

    def lookup(self, w, name, deep):
        for k in self.kids.get(w, ()):
            if self.name.get(k) == name:
                return k
            found = deep and self.lookup(k, name, deep)
            if found:
                return found
        return 0

    def restack(self, w, i):
        kids = self.kids[self.parent(w)]
        kids.remove(w)
        kids.insert(min(i, len(kids)), w)

    def destroy(self, w):
        """w and what it holds go, each one's EVT_DESTROY handlers run first, as AWTK's."""
        for k in list(self.kids.get(w, ())):
            self.destroy(k)
        for h in [h for h in self.handlers if h[0] == w and h[1] == EVT_DESTROY]:
            CLICK(h[2])(h[3], 0)
        self.handlers = [h for h in self.handlers if h[0] != w]
        if w in self.kids.get(self.parent(w), ()):
            self.kids[self.parent(w)].remove(w)
        if w in self.windows:
            self.windows.remove(w)
        self.kids.pop(w, None)
        return 0

    def on(self, w, evt, fn, ctx, *_):
        self.handlers.append((w, evt & 0xffffffff, fn, ctx))
        return len(self.handlers)

    def add_timer(self, fn, ctx, ms, *_):
        self.tick += 1
        self.timers[self.tick] = (fn, ctx, ms & 0xffffffff)
        return self.tick

    def navigate(self, name, info, *_):
        name = C.string_at(name).decode()
        if name == 'dialog/msginfo_dialog':
            self.toasts.append(C.string_at(info + 8).decode())
        elif name == 'playing_page':
            dq, idx, cls = struct.unpack('<Qii', C.string_at(info, 16))
            self.played.append((list(self.deques[dq]), idx, cls))  # playing_page copies the queue at once
            self.fw.var('playback_loads', C.c_uint).value += 1
        else:
            self.went.append(name)

    # What a test reads and does.
    def fn(self, name):
        return C.cast(getattr(self.fw.lib, ui_name(self.fw.lib, name)), C.c_void_p).value

    def pending(self, name):
        """The live timers running name, of navigation.c or the unit it moved to (ui_name finds it): [(id, ms)]."""
        return [(t, ms) for t, (fn, _, ms) in self.timers.items() if fn == self.fn(name)]

    def fire(self, name):
        """The newest timer running name, as the next loop pass runs it: gone unless it repeats."""
        t, _ = self.pending(name)[-1]
        fn, ctx, _ = self.timers[t]
        result = TICK(fn)(ctx)
        if result != REPEAT and self.timers.get(t, (None,))[0] == fn:
            del self.timers[t]
        return result

    def handler(self, w, evt):
        fns = [(fn, ctx) for ww, e, fn, ctx in self.handlers if ww == w and e == evt]
        fn, ctx = fns[-1]
        return lambda event=0: CLICK(fn)(ctx, event)

    def subtree(self, w):
        for k in self.kids.get(w, ()):
            yield k
            yield from self.subtree(k)

    def view(self, page):
        """The newest list in page: its scroll view."""
        return [w for w in self.subtree(page) if self.kind[w] == 'scroll_view_create'][-1]

    def rows(self, page):
        """The newest list's rows as (caption, detail or None)."""
        out = []
        for item in self.kids[self.view(page)]:
            labels = [self.text.get(k) for k in self.kids[item] if self.kind[k] == 'hscroll_label_create'] + [None, None]
            out.append((labels[0], labels[1]))
        return out

    def captions(self, page):
        return [c for c, _ in self.rows(page)]

    def click(self, page, row):
        """Row row of page's newest list, clicked."""
        return self.handler(self.kids[self.view(page)][row], EVT_CLICK)()

    def shown(self, page):
        """The texts of page's visible labels: its title or message among them."""
        def visible(w):
            while w and w != page:
                if w in self.hidden:
                    return False
                w = self.parent(w)
            return True
        return [self.text[w] for w in self.subtree(page) if w in self.text and visible(w)]

    def key(self, page, key):
        event = C.create_string_buffer(0x40)
        struct.pack_into('<i', event, EVENT_KEY, key)
        return self.handler(page, EVT_KEY_UP)(C.addressof(event))

    def close(self, page):
        self.destroy(page)

    def top(self):
        return self.windows[-1]


@pytest.fixture
def ui(fw):
    return Ui(fw)


class Config:
    """config.ini: a key's value, or the default; a missing key with an empty default leaves out alone. A write
    is read back, and kept in written."""
    def __init__(self, fw, **values):
        self.values, self.written = {k.encode(): v for k, v in values.items()}, []
        fw.mock('toolsReadConfig', self.read)
        fw.mock('toolsWriteConfig', self.write)

    def read(self, path, section, key, out, default, *_):
        value = self.values.get(C.string_at(key), C.string_at(default))
        if value or C.string_at(key) in self.values:
            C.memmove(out, value + b'\0', len(value) + 1)

    def write(self, path, section, key, value, *_):
        self.values[C.string_at(key)] = C.string_at(value)
        self.written.append(C.string_at(value))
        return 0


# Song records. The Q2's hold 4-byte pointers 4 bytes apart (REC_NAME, REC_PATH, REC_TITLE, REC_ALBUM, REC_ARTIST),
# and P() reads 8 here: a field's pointer is its own word with the next field's word as its high half. So each
# record's strings sit where that chain says: string k at (word k+1) << 32 | (word k), a page mapped for it. The
# words are this file's high halves (conftest.high_halves), the multiples of 0x40 among them.
WORDS = [w for w in high_halves(0x1000) if w % 0x40 == 0]  # a string's room: 63 bytes and its NUL
NAME_AT = O['REC_NAME']
FIELDS = ('name', 'path', 'title', 'album', 'artist')
MAPPED = set()


def place(address, data):
    page = address & ~0xfff
    if page not in MAPPED:
        assert libc.mmap(page, 0x1000, 3, 0x100022, -1, 0) == page, f'{page:#x} is taken'  # MAP_FIXED_NOREPLACE
        MAPPED.add(page)
    assert len(data) < 0x40
    C.memmove(address, data + b'\0', len(data) + 1)


class Songs:
    """stSongInfo records: a song's file name, path, title, album and artist, its id, kind and CUE range."""
    def __init__(self):
        self.keep, self.pairs, self.start = [], set(), 0

    def chain(self):
        n = len(WORDS)
        for stride in range(1, n):
            for _ in range(n):
                i, self.start = self.start, (self.start + 1) % n
                words = [WORDS[(i + k * stride) % n] for k in range(len(FIELDS) + 1)]
                pairs = set(zip(words[1:], words))
                if len(pairs) == len(FIELDS) and not pairs & self.pairs:
                    self.pairs |= pairs
                    return words
        raise AssertionError('no room for another record')

    def __call__(self, path=b'', title=b'', artist=b'', album=b'', name=None, id_=0, kind=8, cue=0, end=0, track=0, disc=0):
        name = path.rsplit(b'/', 1)[-1] if name is None else name
        words = self.chain()
        r = C.create_string_buffer(0x60)
        for k, value in enumerate((name, path, title, album, artist)):
            place(words[k + 1] << 32 | words[k], value)
        struct.pack_into('<6I', r, NAME_AT, *words)
        struct.pack_into('<i', r, REC_ID, id_)
        struct.pack_into('<i', r, REC_TYPE, kind)
        struct.pack_into('<ii', r, REC_CUE_START, cue, end)
        struct.pack_into('<i', r, O['REC_TRACK'], track)
        struct.pack_into('<i', r, O['REC_DISC'], disc)
        self.keep.append(r)
        return C.addressof(r)


@pytest.fixture
def song():
    return Songs()


def field(r, name):
    return C.string_at(C.c_void_p.from_address(r + NAME_AT + 4 * FIELDS.index(name)).value or 0)


def records(rows):
    return [C.string_at(r, O['REC_SIZE']) for r in rows]


def test_a_record_reads_back_whole(fw, song):
    """The layout the rest stands on: the C's own track_name reads the title, else the file name less its
    extension, through the same 8-byte reads."""
    tagged, untagged = song(b'/m/A/01 One.flac', b'One', b'Band', b'A'), song(b'/m/A/02 Two.flac')
    assert [field(tagged, f) for f in FIELDS] == [b'01 One.flac', b'/m/A/01 One.flac', b'One', b'A', b'Band']
    name = fw.fn('track_name', C.c_char_p, C.c_char_p, C.c_uint, C.c_void_p)
    out = C.create_string_buffer(64)
    assert name(out, 64, tagged) == b'One' and name(out, 64, untagged) == b'02 Two'


@pytest.mark.parametrize('on', [0, 1])
def test_hide_duplicate_songs_lists_a_title_and_artist_once(fw, song, on):
    """A cover's tracks in album order (disc, number, path); on (CFDUPSONGS), a track with an earlier one's title tag and
    artist, ASCII case aside, goes, whatever its disc and number. Untitled songs are never copies (disc folders'
    01.flac), and the Unknown card, every untagged song in the library, is left as it is."""
    Config(fw, CFDUPSONGS=b'1' if on else b'0')
    q = HeldRows(fw)
    t = [song(b'/m/A/01 One.mp3', b'one', album=b'A', track=1), song(b'/m/A/01 One.flac', b'One', album=b'A', track=1),
         song(b'/m/A/02 Two.flac', b'Two', album=b'A', track=2), song(b'/m/A/CD1/01.flac', album=b'A'),
         song(b'/m/A/CD2/01.flac', album=b'A'), song(b'/m/A/01 One.flac', b'One', album=b'A', track=1, disc=2),
         song(b'/m/A/03 Two.flac', b'Two', album=b'A', track=3),
         song(b'/m/A/04 Two.flac', b'Two', b'Guest', album=b'A', track=4)]
    staging = fw.var('fw_ctx_tools_pdeq_directory', C.c_uint)

    def album(*_):
        for r in t:
            q.push(staging.value, r)
        return len(t)
    fw.mock('getMusicByAlbum', album)
    tracks = fw.fn('coverflow_cover_tracks', C.c_void_p, C.c_void_p)
    order = [3, 4, 1, 0, 2, 6, 7, 5]
    assert records(q[tracks(t[1])]) == records(t[k] for k in order if not (on and k in (0, 5, 6)))
    assert records(q[tracks(song(id_=-1))]) == records(t[k] for k in order)  # Unknown keeps all
    assert len(q.lists) == 2


@pytest.fixture(params=[('0', [b'1.flac', b'1.mp3', b'2.flac']), ('1', [b'1.flac', b'2.flac'])], ids=['show copies', 'hide copies'])
def held_twice(fw, ui, song, request):
    """Two albums by one artist, each with the first track in two formats."""
    from test_coverflow import ARTIST_ALBUMS, MINIMAL, Fx, cf, themed
    hide, songs = request.param
    themed(fw, MINIMAL, CFDUPSONGS=hide)
    Files(fw)
    made = {}
    for album in (b'Blue', b'Red'):
        made[album] = [song(b'/m/%s/%d.%s' % (album, n, kind), b'Song %d' % n, b'Joni', album, track=n)
                       for n, kind in ((1, b'flac'), (1, b'mp3'), (2, b'flac'))]
    staging = fw.var('fw_ctx_tools_pdeq_directory', C.c_uint)

    def load(name, *_):
        rows = made[C.string_at(name)]
        ui.deques[staging.value].extend(rows)
        return len(rows)
    fw.mock('getMusicByAlbum', load)
    c = cf(fw)
    page = ui.new('window_create', 0, 0, 0, 0, 0)
    c.page, c.body, c.covers, c.scoped = page, page, ui.new('view', page, 0, 0, 0, 0), ARTIST_ALBUMS
    c.albums = ui.deques.new([song(b'/m/%s/1.flac' % a, b'Song 1', b'Joni', a, id_=k + 1) for k, a in enumerate(made)])
    fw.var('fx', Fx).frame = 1
    return c, songs


def test_an_opened_cover_lists_a_song_held_twice_once_while_copies_are_hidden(fw, ui, held_twice):
    c, songs = held_twice
    c.album = 0
    fw.fn('coverflow__to_tracks', C.c_int, C.c_void_p)(None)
    assert [field(r, 'path') for r in ui.deques[c.tracks]] == [b'/m/Blue/' + s for s in songs]
    assert len(ui.kids[ui.view(c.page)]) == len(songs)


def test_all_albums_plays_a_song_held_twice_once_while_copies_are_hidden(fw, ui, held_twice):
    _, songs = held_twice
    fw.fn('coverflow__play_all', C.c_int, C.c_void_p)(None)
    (queue, at, _), = ui.played
    assert [field(r, 'path') for r in queue] == [b'/m/%s/%s' % (a, s) for a in (b'Blue', b'Red') for s in songs] and at == 0


def test_all_albums_starts_at_the_first_song_with_a_file(fw, ui, held_twice):
    _, songs = held_twice
    fw.mock('fw_access', lambda p, *_: -1 if C.string_at(p) == b'/m/Blue/1.flac' else 0)
    fw.fn('coverflow__play_all', C.c_int, C.c_void_p)(None)
    (queue, at, _), = ui.played
    assert [field(r, 'path') for r in queue] == [b'/m/%s/%s' % (a, s) for a in (b'Blue', b'Red') for s in songs] and at == 1


@pytest.mark.parametrize('albums', [4, 40])
def test_an_artists_albums_keep_split_order_and_share_one_unknown_card(fw, ui, song, albums):
    rows = [song(b'/m/%d/1.flac' % i, album=b'Same') for i in range(albums)]
    unknown = song(id_=-1)
    songs = [song(b'/m/%d/2.flac' % i, album=b'SAME') for i in reversed(range(0, albums, 2))]
    songs += [song(b'/m/loose.flac'), song(b'/other/loose.flac')]
    songs *= 10
    listed, tracks = ui.deques.new([unknown, *rows, rows[0]]), ui.deques.new(songs)
    match = fw.fn('coverflow_artist_albums', C.c_void_p, C.c_void_p, C.c_void_p)
    assert ui.deques[match(listed, tracks)] == [unknown, *rows[::2], rows[0]]
    if albums == 40:
        assert sum(a[0] == tracks for _, a in fw.calls('fw_deque_at')) == len(songs)


def file_key(path):
    return fnv1a(path) * FNV_PRIME & 0xffffffff


class Library:
    """Stock's library over a list of records. getAllMusic fills staged's deque with every song in getAllMusic(3)'s
    order (time_create descending, a second's songs by id). songtable (SONGTABLE) holds a row a record, ids from 1: a
    toolsQueryDbTable goes through its hook (library_query) to stock's body, which runs the SQL and hands the row
    callback each row's text, as sqlite3_exec does; stock's select * fill (db_song_row_callback) stages the record of
    the row's id. stamps: each song's time_create; by default the list's order, newest first. music: whether each song
    is one the Library's lists show, for getAllMusic's rows (MUSIC_WHERE and the folder markers); by default all."""
    def __init__(self, fw, ui, songs=(), stamps=None, music=None):
        self.fw, self.deques, self.songs, self.stamps, self.asked, self.sql = fw, ui.deques, list(songs), stamps, [], []
        self.music = music
        fw.mock('getAllMusic', self.all)
        hook = fw.fn('ringnav_library_query', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_int)
        fw.mock('toolsQueryDbTable', lambda db, sql, row, sort, *_: hook(db, sql, row, sort))
        fw.mock('stock_dbquery_trampoline', self.query)
        fw.mock('db_song_row_callback', self.fill)

    def stamp(self, i):
        return self.stamps[i] if self.stamps else len(self.songs) - i

    def ordered(self):
        shown = [i for i in range(len(self.songs)) if self.music is None or self.music[i]]
        return [self.songs[i] for i in sorted(shown, key=lambda i: -self.stamp(i))]

    def all(self, sort, *_):
        self.asked.append(sort)
        self.deques[self.directory()].extend(self.ordered())
        return len(self.songs)

    def table(self):
        db = sqlite3.connect(':memory:')
        db.execute(SONGTABLE)
        db.executemany('insert into songtable(id, filename, fileurl, name, album, songer, time, time_end, time_create) '
                       'values (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                       [(i + 1, *(field(r, f).decode() for f in ('name', 'path', 'title', 'album', 'artist')),
                         *(C.c_int.from_address(r + O[k]).value for k in ('REC_CUE_START', 'REC_CUE_END')), self.stamp(i))
                        for i, r in enumerate(self.songs)])
        return db

    def query(self, db, sql, row, ctx, *_):
        self.sql.append(C.string_at(sql).decode())
        rows = self.table().execute(self.sql[-1])
        names = [d[0].encode() for d in rows.description]
        n = 0
        for values in rows.fetchall():
            argv = (C.c_char_p * len(names))(*[None if v is None else str(v).encode() for v in values])
            if ROW(row)(ctx, len(names), argv, (C.c_char_p * len(names))(*names)):
                return -1  # the callback stopped it
            n += 1
        return n

    def fill(self, ctx, n, values, columns, *_):
        self.deques[self.directory()].append(self.songs[int(C.cast(values, C.POINTER(C.c_char_p))[0]) - 1])
        return 0

    def passes(self):
        """The counted songs' passes over songtable (library_lists.c counted_query): every song's id, path and CUE
        start, unscoped, the hook leaving it as it is."""
        return [sql for sql in self.sql if sql == 'select id,fileurl,time from songtable']

    def fetches(self):
        """The counted songs' fetches by id (songs_by_id), scoped to the Library's music there."""
        return [sql for sql in self.sql if sql.startswith('select * from songtable not indexed where id in (')]

    def directory(self):
        return self.fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value


def call(fw, name, ctx=0):
    """A row's click handler, in navigation.c or the unit it moved to (ui_name finds it), as the row's press
    calls it."""
    return fw.fn(ui_name(fw.lib, name), C.c_int, C.c_void_p, C.c_void_p)(ctx, None)


# The Library's Shuffle row.
def test_shuffle_opens_one_page_of_three_picks(fw, ui):
    call(fw, 'shuffle_menu')
    page = ui.top()
    assert ui.name[page] == 'shuffle_page' and ui.captions(page) == ['Shuffle Songs', 'Shuffle Albums', 'Shuffle Folders']
    assert 'Albums and folders take a moment to shuffle' in ui.shown(page)
    call(fw, 'shuffle_menu')  # pressed again while it is open: the same page
    assert ui.windows == [page]


@pytest.mark.parametrize('name', ['shuffle_menu', 'most_played', 'long_songs', 'ratings_menu'])
def test_a_library_page_opens_again_once_closed(fw, ui, name):
    call(fw, name)
    ui.close(ui.top())
    call(fw, name)
    assert len(ui.windows) == 1


def test_shuffle_songs_with_no_library_says_to_update_it(fw, ui, mcl):
    Library(fw, ui)
    call(fw, 'shuffle_menu')
    ui.click(ui.top(), 0)
    assert ui.toasts == ['Update Library first'] and not ui.played


def test_shuffle_songs_plays_the_library_from_a_random_song(fw, ui, mcl, song):
    songs = [song(b'/m/%d.flac' % i) for i in range(4)]
    library = Library(fw, ui, songs)
    call(fw, 'shuffle_menu')
    ui.click(ui.top(), 0)
    (queue, at, cls), = ui.played
    assert queue == songs and 0 <= at < 4 and cls == LIBRARY
    assert library.asked == [3]  # unsorted: Shuffle has no use for the title sort
    assert ui.windows  # the page stays, as Most Played's rows leave it


def test_shuffle_songs_headphones_required_forbids_changes_nothing(fw, ui, mcl, song):
    """Require Output on, nothing connected: Shuffle Songs asks stock's gate (0: it shows its message) before it
    takes the mode to restore, ends advanced play, saves Shuffle or opens Now Playing, and its refusal does none
    of them, with no toast of ours. Here the queue is an earlier Shuffle Songs, holding mode 3 to restore. Now
    Playing refused only after Shuffle was saved, and the old queue then became Shuffle Songs anew."""
    Library(fw, ui, [song(b'/m/%d.flac' % i) for i in range(4)])
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = ui.deques.new([song(b'/q/%d.flac' % i) for i in range(3)])
    mcl.type, mcl.pos = LIBRARY, 0
    assert fw.fn('playback_shuffle', C.c_int, C.c_int)(3) == 1  # advanced Shuffle Songs, mode 3 to restore
    asked = []
    fw.mock('check_forbid_play_no_headset', lambda quiet, *_: asked.append(quiet) or 1)
    call(fw, 'shuffle_menu')
    fw.var('fw_log_n', C.c_int).value = 0
    ui.click(ui.top(), 0)
    assert asked == [0] and not ui.played and not ui.toasts and not fw.calls('config_playmode')
    assert not fw.calls('fw_unlink') and fw.fn('playback_option', C.c_int, C.c_int)(0) == 1  # still advanced
    assert fw.fn('playback_unshuffle', C.c_int)() == 3


@pytest.mark.parametrize('row, folders', [(1, 0), (2, 1)])
def test_shuffle_albums_and_folders_with_no_library(fw, ui, mcl, row, folders):
    Library(fw, ui)
    call(fw, 'shuffle_menu')
    ui.click(ui.top(), row)
    assert ui.toasts == ['Update Library first'] and not ui.played


@pytest.mark.parametrize('row, folders', [(1, 0), (2, 1)])
def test_shuffle_albums_and_folders_play_the_whole_library_grouped(fw, ui, mcl, song, row, folders):
    songs = [song(b'/m/%c/%d.flac' % (65 + i % 2, i), album=b'%c' % (65 + i % 2)) for i in range(4)]
    Library(fw, ui, songs)
    call(fw, 'shuffle_menu')
    ui.click(ui.top(), row)
    (played, at, cls), = ui.played
    assert played == songs and cls == LIBRARY and not ui.toasts and not fw.calls('mclLoadPlayList')
    assert fw.fn('playback_option', C.c_int, C.c_int)(2) == folders  # grouped by album or by folder


def test_shuffle_albums_over_the_queue_s_limit_says_so(fw, ui, mcl):
    library = Library(fw, ui, [0x100] * 65537)  # playback.c's QUEUE_LIMIT is 65536 songs
    call(fw, 'shuffle_menu')
    ui.click(ui.top(), 1)
    assert ui.toasts == ['Too many songs to shuffle'] and not ui.played and library.asked == [3]
    assert not fw.calls('mclLoadPlayList')


@pytest.mark.parametrize('key, back, result', [(KEY_RETURN, 1, STOP), (KEY_CENTER, 0, 0), (KEY_PLAY, 0, 0)])
def test_a_page_s_return_goes_back(fw, ui, key, back, result):
    call(fw, 'shuffle_menu')
    assert ui.key(ui.top(), key) == result and ui.backs == back


# Most Played.
def plays(*counts):
    """ringnav-plays: (path, count) slots, most recently counted first."""
    data = b''.join(struct.pack('<2I', listen_key(p), n) for p, n in counts)
    return data + b'\0' * (PLAYS_SLOTS * 8 - len(data))


def test_most_played_lists_the_counted_songs_most_played_first(fw, ui, song):
    a, b, c, d = (song(b'/m/%c.flac' % x, b'Song %c' % x, artist) for x, artist in zip(b'abcd', (b'X', b'', b'Y', b'Z')))
    expected = records([c, b, a])
    Files(fw, {PLAYS_FILE: plays((b'/m/b.flac', 1), (b'/m/c.flac', 5), (b'/m/a.flac', 1))})
    Library(fw, ui, [a, b, c, d])
    call(fw, 'most_played')
    page = ui.top()
    assert ui.name[page] == 'mostplayed_page'
    # equal counts: the more recently counted first (the table's order)
    assert ui.rows(page) == [('Song c', f'Y {DOT} 5 plays'), ('Song b', '1 play'), ('Song a', f'X {DOT} 1 play')]
    ui.click(page, 1)
    (queue, at, kind), = ui.played
    assert (records(queue), at, kind) == (expected, 1, LIBRARY)


def test_most_played_with_no_plays_says_so(fw, ui, song):
    Files(fw)
    library = Library(fw, ui, [song(b'/m/a.flac')])
    call(fw, 'most_played')
    assert 'No plays yet' in ui.shown(ui.top()) and ui.rows(ui.top()) == [] and not library.sql


def test_most_played_checks_every_key_in_a_full_bucket(fw, ui, song):
    a, b, miss = (b'/m/%d.flac' % i for i in (0, 299, 574))
    keys = [listen_key(p) for p in (a, b, miss)]
    assert len(set(keys)) == 3 and len({k % PLAYS_SLOTS for k in keys}) == 1
    others = [(keys[0] + i * PLAYS_SLOTS, 1) for i in range(1, PLAYS_SLOTS - 1)]
    table = [(keys[0], 2), *others, (keys[1], 5)]
    Files(fw, {PLAYS_FILE: b''.join(struct.pack('<2I', *t) for t in table)})
    library = Library(fw, ui, [song(a, b'A'), song(miss, b'Miss'), song(b, b'B')])
    call(fw, 'most_played')
    assert ui.captions(ui.top()) == ['B', 'A']
    assert 'id in (1,3)' in library.fetches()[0]


def test_most_played_ranks_its_kept_songs_again_without_the_library(fw, ui, song, st):
    a, b = song(b'/m/a.flac', b'A'), song(b'/m/b.flac', b'B')
    Files(fw, {PLAYS_FILE: plays((b'/m/a.flac', 2), (b'/m/b.flac', 1))})
    library = Library(fw, ui, [a, b])
    call(fw, 'most_played')
    kept = st('mp_list', C.c_void_p).value
    ui.close(ui.top())
    st('plays', C.c_uint * 4)[:] = [listen_key(b'/m/b.flac'), 3, listen_key(b'/m/a.flac'), 2]  # b heard twice since
    call(fw, 'most_played')
    assert ui.captions(ui.top()) == ['B', 'A'] and len(library.passes()) == 1 and not library.asked
    assert st('mp_list', C.c_void_p).value == kept and not fw.calls('fw__deque_push_back')


def test_most_played_reads_the_library_again_after_it_changed(fw, ui, song):
    a, b = song(b'/m/a.flac', b'A'), song(b'/m/b.flac', b'B')
    Files(fw, {PLAYS_FILE: plays((b'/m/a.flac', 2), (b'/m/b.flac', 1))})
    library = Library(fw, ui, [a])
    call(fw, 'most_played')
    ui.close(ui.top())
    library.songs.append(b)
    fw.var('library_gen', C.c_uint).value += 1  # a scan or an update since
    call(fw, 'most_played')
    assert ui.captions(ui.top()) == ['A', 'B'] and len(library.passes()) == 2


def test_most_played_after_a_failed_read_reads_the_counts_again(fw, ui, song):
    a, b = song(b'/m/a.flac', b'A'), song(b'/m/b.flac', b'B')
    files = Files(fw, {PLAYS_FILE: plays((b'/m/a.flac', 2), (b'/m/b.flac', 1))})
    Library(fw, ui, [a, b])
    files.fail_open = 5  # EIO
    call(fw, 'most_played')
    assert ui.rows(ui.top()) == []
    ui.close(ui.top())
    files.fail_open = 0
    call(fw, 'most_played')
    assert ui.captions(ui.top()) == ['A', 'B']


@pytest.mark.parametrize('fail_at', [1, 2], ids=['counted ids', 'fetch by id'])
def test_most_played_retries_a_partial_query_on_reopen(fw, ui, song, fail_at):
    a, b = song(b'/m/a.flac', b'A'), song(b'/m/b.flac', b'B')
    Files(fw, {PLAYS_FILE: plays((b'/m/a.flac', 2), (b'/m/b.flac', 1))})
    library = Library(fw, ui, [a, b])

    def query(*args):
        if len(library.sql) + 1 != fail_at:
            return library.query(*args)
        library.songs = [a]
        library.query(*args)  # the first row reached the callback before the failure
        library.songs = [a, b]
        return -1

    fw.mock('stock_dbquery_trampoline', query)
    call(fw, 'most_played')
    assert ui.captions(ui.top()) == ['A']
    ui.close(ui.top())
    call(fw, 'most_played')
    assert ui.captions(ui.top()) == ['A', 'B'] and len(library.passes()) == 2


def test_most_played_opens_once(fw, ui, song):
    Files(fw)
    Library(fw, ui)
    call(fw, 'most_played')
    call(fw, 'most_played')
    assert len(ui.windows) == 1


def test_most_played_finds_a_kept_song(fw, ui, song):
    a, b = song(b'/m/a.flac'), song(b'/m/b.flac')
    Files(fw, {PLAYS_FILE: plays((b'/m/b.flac', 4), (b'/m/a.flac', 1))})
    Library(fw, ui, [a, b])
    find = fw.fn('library_lists__mp_find', C.c_int, C.c_uint)
    assert find(listen_key(b'/m/a.flac')) == -1  # nothing kept before the page opens
    call(fw, 'most_played')
    assert [find(listen_key(p)) for p in (b'/m/b.flac', b'/m/a.flac', b'/m/c.flac')] == [0, 1, -1]


def test_album_plays_sums_each_album_s_listens(fw, ui, song):
    a1, a2, b1, other = (song(b'/m/%s.flac' % n) for n in (b'a1', b'a2', b'b1', b'x'))
    Files(fw, {PLAYS_FILE: plays((b'/m/a1.flac', 3), (b'/m/b1.flac', 2), (b'/m/a2.flac', 4))})
    Library(fw, ui, [a1, a2, b1, other])
    album = {a1: 0, a2: 0, b1: 1, other: -1}
    of = C.CFUNCTYPE(C.c_int, C.c_void_p)(lambda r: album[r])
    sums = (C.c_uint * 2)()
    fw.fn('album_plays', None, C.c_void_p, C.c_void_p)(C.cast(of, C.c_void_p), sums)
    assert list(sums) == [7, 2]


SCOPE_RULES = '/mnt/data/q2-library-scope'  # library_scope.c's marker rules: a database.ignore'd folder


def counted_library(fw, ui, song):
    """A library the first open reads part of: albums of ten, a CUE image's four tracks, a song in songtable twice
    (another scan's stamp), an audiobook, a podcast, an .m4b and a hidden folder's two songs, the stamps shared by a
    few songs each and in no id order; 39 counted, slot by slot: 29 of the music, the image's last three tracks (not its
    first, so only a pass that keys each track by its CUE start finds them), the twice-listed song, each spoken and
    hidden one and a file that has gone, one count 0. Returns the library, the table's (key, count) slots, and each
    row's path, CUE start, album and whether the Library's lists show it (MUSIC_WHERE, scoped)."""
    rng = random.Random(7)
    rows = [(b'/mnt/mmc/M/A%02d/%03d.flac' % (i // 10, i), 0, b'S%03d' % i, b'Al%02d' % (i // 10)) for i in range(180)]
    rows += [(b'/mnt/mmc/M/cue/image.flac', 300 * k, b'C%d' % k, b'Live') for k in range(4)]
    rows += [rows[5], (b'/mnt/mmc/Audiobooks/B/01.mp3', 0, b'Book', b''), (b'/mnt/mmc/Podcasts/P/01.mp3', 0, b'Pod', b''),
             (b'/mnt/mmc/M/Tale.M4B', 0, b'Tale', b''), (b'/mnt/mmc/Hidden/h1.flac', 0, b'H1', b''),
             (b'/mnt/mmc/Hidden/h2.flac', 0, b'H2', b'')]
    songs = [song(path, title, b'Ar', album, cue=cue, end=cue and cue + 300) for path, cue, title, album in rows]
    shown = [not re.search(rb'^/mnt/mmc/(audiobooks|podcasts|hidden)/|\.m4b$', path.lower()) for path, *_ in rows]
    library = Library(fw, ui, songs, stamps=[rng.randrange(40) for _ in songs], music=shown)
    counted = [*rng.sample(range(6, 180), 29), 5, *range(181, 184), *range(185, 190)]
    table = [(listen_key(rows[i][0], rows[i][1]), rng.choice((1, 2, 3, 5, 8))) for i in counted]
    table += [(listen_key(b'/mnt/mmc/M/gone.flac'), 4)]
    table[3] = (table[3][0], 0)
    Files(fw, {PLAYS_FILE: b''.join(struct.pack('<2I', *t) for t in table).ljust(PLAYS_SLOTS * 8, b'\0'),
               SCOPE_RULES: b'0/mnt/mmc/Hidden\n'})
    return library, table, [(*row, ok) for row, ok in zip(rows, shown)]


def test_most_played_reads_only_the_counted_songs_as_the_library_gives_them(fw, ui, song):
    """Most Played's first open: one pass over every song in songtable for the counted keys, then those rows alone by
    id, scoped to the Library's music there, in getAllMusic(3)'s order (newest first, a second's songs by id), ranked
    as the whole library was: a CUE image's tracks apart, a song in songtable twice listed twice, counted spoken and
    hidden songs found by the pass and left out by the fetch."""
    library, table, rows = counted_library(fw, ui, song)
    original = records(library.songs)
    call(fw, 'most_played')
    slot = {key: j for j, (key, _) in reversed(list(enumerate(table)))}  # a key's first slot, as the C's scan
    order = sorted((i for i, row in enumerate(rows) if row[-1]), key=lambda i: -library.stamp(i))
    counted = [i for i in order if listen_key(*rows[i][:2]) in slot]
    score = {i: table[slot[listen_key(*rows[i][:2])]][1] * PLAYS_SLOTS + PLAYS_SLOTS - slot[listen_key(*rows[i][:2])]
             for i in counted}
    ranked = sorted(counted, key=lambda i: -score[i])[:O['PLAYS_TOP']]  # stable: ties in the library's order
    plays = [table[slot[listen_key(*rows[i][:2])]][1] for i in ranked]
    assert ui.rows(ui.top()) == [(rows[i][2].decode(), f'Ar {DOT} {n} play' + 's' * (n != 1)) for i, n in zip(ranked, plays)]
    ui.click(ui.top(), 0)
    assert records(ui.played[0][0]) == [original[i] for i in ranked]
    (fetch,) = library.fetches()
    ids = host.tools_build.need(re.search(r'in \(([\d,]*)\)', fetch), 'no id list')[1]
    assert sorted(map(int, ids.split(','))) == [i + 1 for i in range(len(rows)) if listen_key(*rows[i][:2]) in slot]
    assert "fileurl not like '%.m4b'" in fetch  # MUSIC_WHERE, and the scope's marker expanded:
    assert "when substr(fileurl,1,16)='/mnt/mmc/Hidden/' collate nocase then 0" in fetch
    assert len(library.passes()) == 1 and not fw.calls('getAllMusic')


def test_album_plays_sums_the_counted_songs_as_the_whole_library_did(fw, ui, song):
    """Cover Flow's Most Played order: each album's listens, as main summed them over every record getAllMusic(3)
    gave, now over the counted songs' rows alone: one pass over songtable's ids and paths, then those rows by id,
    scoped to music there (a CUE image's tracks and a song in songtable twice as before, spoken and hidden songs left
    out), and the whole library never read. album_of sees the library's own records, each counted one once."""
    library, table, rows = counted_library(fw, ui, song)
    albums = sorted({row[3] for row in rows if row[3]})
    seen = []

    def album_of(r):
        seen.append(r)
        return albums.index(field(r, 'album')) if field(r, 'album') in albums else -1
    of = C.CFUNCTYPE(C.c_int, C.c_void_p)(album_of)
    sums = (C.c_uint * len(albums))()
    fw.fn('album_plays', None, C.c_void_p, C.c_void_p)(C.cast(of, C.c_void_p), sums)
    count = {key: n for key, n in reversed(table)}  # a key's first slot, as the C's scan
    want, heard = [0] * len(albums), []
    for r in library.ordered():  # main: getAllMusic(3)'s records, every one
        c = count.get(listen_key(field(r, 'path'), C.c_int.from_address(r + REC_CUE_START).value))
        if c:
            want[albums.index(field(r, 'album'))] += c
            heard.append(r)
    assert list(sums) == want and sorted(seen) == sorted(heard) and any(want)
    assert len(library.passes()) == 1 and len(library.fetches()) == 1 and not fw.calls('getAllMusic')


def test_most_played_lists_a_song_twice_in_the_library_s_order_at_its_last_row(fw, ui, song):
    """A song in songtable twice ranks as one: at the 100th row, the row getAllMusic(3) gives first (the newer
    stamp) is listed, not the one with the lower id, as the whole library ranked them."""
    songs = [song(b'/m/%03d.flac' % i, b'S%03d' % i) for i in range(99)]
    songs += [song(b'/m/twice.flac', b'Older'), song(b'/m/twice.flac', b'Newer')]
    Library(fw, ui, songs, stamps=[100] * 99 + [1, 2])
    table = [(listen_key(b'/m/%03d.flac' % i), 5) for i in range(99)] + [(listen_key(b'/m/twice.flac'), 1)]
    Files(fw, {PLAYS_FILE: b''.join(struct.pack('<2I', *t) for t in table).ljust(PLAYS_SLOTS * 8, b'\0')})
    call(fw, 'most_played')
    assert ui.captions(ui.top()) == ['S%03d' % i for i in range(99)] + ['Newer']


# Ratings' lists.
def ratings(*kept):
    """ringnav-ratings: (key, hearts) slots, the rest free."""
    data = b''.join(struct.pack('<I', key & ~7 | n) for key, n in kept)
    return data + b'\0' * (RATE_SLOTS * 4 - len(data))


def test_ratings_menu_lists_its_six_lists(fw, ui):
    call(fw, 'ratings_menu')
    page = ui.top()
    assert ui.name[page] == 'ratings_page'
    assert ui.captions(page) == ['Top Rated', 'Loved', 'Albums', 'Artists', 'All Rated', 'Disliked']
    assert [ui.image[w] for w in ui.subtree(ui.view(page)) if w in ui.image] == ['list_into'] * 6  # each opens a list
    call(fw, 'ratings_menu')
    assert ui.windows == [page]


class Rated:
    """A library of five songs: a My Fav, one each of 4, 3 and 1 kept hearts, one unrated."""
    def __init__(self, fw, ui, song):
        self.fav, self.four, self.three, self.one, self.none = (
            song(b'/m/%s.flac' % n, n.title(), artist) for n, artist in
            ((b'fav', b'F'), (b'four', b''), (b'three', b'T'), (b'one', b'O'), (b'none', b'N')))
        self.library = Library(fw, ui, [self.one, self.fav, self.three, self.none, self.four])
        Files(fw, {RATINGS: ratings((listen_key(b'/m/four.flac'), 4), (listen_key(b'/m/three.flac'), 3),
                                    (listen_key(b'/m/one.flac'), 1))})
        stock_fav = song(b'/m/fav.flac')  # stock's own myfav row of the same file
        fw.mock('getAllFav', lambda *_: self.library.deques[self.library.directory()].append(stock_fav) or 1)


@pytest.mark.parametrize('row, title, want', [
    (0, 'Top Rated', [('Fav', f'{HEART * 5} {DOT} F'), ('Four', HEART * 4 + NO_HEART)]),
    (1, 'Loved', [('Fav', f'{HEART * 5} {DOT} F')]),
    (4, 'All Rated', [('Fav', f'{HEART * 5} {DOT} F'), ('Four', HEART * 4 + NO_HEART),
                      ('Three', f'{HEART * 3 + NO_HEART * 2} {DOT} T'), ('One', f'{HEART + NO_HEART * 4} {DOT} O')]),
    (5, 'Disliked', [('One', f'{HEART + NO_HEART * 4} {DOT} O')]),
])
def test_a_ratings_list_is_its_hearts_most_first(fw, ui, song, row, title, want):
    Rated(fw, ui, song)
    call(fw, 'ratings_menu')
    ui.click(ui.top(), row)
    page = ui.top()
    assert ui.name[page] == 'rated_page' and title in ui.shown(page) and ui.rows(page) == want


def test_a_ratings_list_plays_from_its_row(fw, ui, song):
    rated = Rated(fw, ui, song)
    call(fw, 'rated_open', 4)
    ui.click(ui.top(), 2)
    assert ui.played == [([rated.fav, rated.four, rated.three, rated.one], 2, LIBRARY)]


def test_a_favourite_outranks_its_kept_hearts(fw, ui, song):
    """A song in My Fav has 5 hearts whatever is kept for it: an album's five hearts put its songs in My Fav and
    leave their kept 1-4 (rate_album_favs)."""
    a, b = song(b'/m/a.flac', b'A'), song(b'/m/b.flac', b'B')
    library = Library(fw, ui, [a, b])
    Files(fw, {RATINGS: ratings((listen_key(b'/m/a.flac'), 2), (listen_key(b'/m/b.flac'), 3))})
    stock_fav = song(b'/m/a.flac')
    fw.mock('getAllFav', lambda *_: library.deques[library.directory()].append(stock_fav) or 1)
    call(fw, 'rated_open', 4)
    assert ui.rows(ui.top()) == [('A', HEART * 5), ('B', HEART * 3 + NO_HEART * 2)]


def test_a_ratings_list_in_library_order_among_equal_hearts(fw, ui, song):
    a, b, c = (song(b'/m/%c.flac' % x, b'%c' % x) for x in b'abc')
    Library(fw, ui, [c, a, b])
    Files(fw, {RATINGS: ratings(*((listen_key(b'/m/%c.flac' % x), 2) for x in b'abc'))})
    fw.mock('getAllFav', lambda *_: 0)
    call(fw, 'rated_open', 4)
    assert ui.captions(ui.top()) == ['c', 'a', 'b']


def test_an_empty_ratings_list_says_how_to_rate(fw, ui, song):
    Library(fw, ui, [song(b'/m/a.flac', b'A')])
    Files(fw)
    call(fw, 'rated_open', 0)
    assert ui.rows(ui.top()) == [('No songs yet', 'Hold the heart on Now Playing to rate')]
    item, = ui.kids[ui.view(ui.top())]
    assert [fn for w, e, fn, _ in ui.handlers if w == item and e == EVT_CLICK] == [0]  # nothing to play


def test_a_ratings_list_reads_every_song(fw, ui, song):
    library = Library(fw, ui, [song(b'/m/a.flac')])
    Files(fw)
    call(fw, 'rated_open', 0)
    assert library.asked == [0]  # getAllMusic(0): stock's sort, spoken tracks too


def test_a_ratings_list_closes_with_its_page(fw, ui, song, st):
    Rated(fw, ui, song)
    call(fw, 'rated_open', 0)
    assert st('rt_list', C.c_void_p).value
    ui.close(ui.top())
    assert not st('rt_page', C.c_void_p).value and not st('rt_list', C.c_void_p).value
    call(fw, 'rated_open', 1)  # and opens again
    assert 'Loved' in ui.shown(ui.top())


def test_a_ratings_list_already_open_is_not_opened_again(fw, ui, song):
    Rated(fw, ui, song)
    call(fw, 'rated_open', 4)
    page = ui.top()
    call(fw, 'rated_open', 1)
    assert ui.windows == [page] and 'All Rated' in ui.shown(page)


def shuffle_rated(fw, ui, library, held, close=False):
    """rated_hold's pass for list held (Top Rated, Loved, All Rated, Disliked), the Ratings menu open (or closed
    since the hold): test_nav_hold.py holds the menu's rows."""
    call(fw, 'ratings_menu')
    if close:
        ui.close(ui.top())
    fields = host.offsets(library.parent/'ratings.o', 'ra')
    C.c_int.from_address(C.addressof(fw.var('ratings__ra', C.c_char)) + fields['rt_held']).value = held
    fw.fn('ratings__rt_shuffle', C.c_int, C.c_void_p)(None)


@pytest.mark.parametrize('held, want', [(0, 'fav four'), (1, 'fav'), (2, 'fav four three one'), (3, 'one')])
def test_a_held_ratings_list_plays_its_songs_shuffled(fw, ui, song, mcl, library, held, want):
    rated = Rated(fw, ui, song)
    shuffle_rated(fw, ui, library, held)
    (queue, at, cls), = ui.played
    assert queue == [getattr(rated, n) for n in want.split()] and 0 <= at < len(queue) and cls == LIBRARY
    assert len(ui.windows) == 1 and not ui.toasts  # Now Playing over the menu, which stays


def test_a_held_ratings_list_with_no_songs_says_so(fw, ui, song, mcl, library):
    Library(fw, ui, [song(b'/m/a.flac', b'A')])
    Files(fw)
    fw.mock('getAllFav', lambda *_: 0)
    shuffle_rated(fw, ui, library, 0)
    assert ui.toasts == ['No songs yet'] and not ui.played


def test_a_ratings_menu_closed_before_its_shuffle_plays_nothing(fw, ui, song, mcl, library):
    Rated(fw, ui, song)
    shuffle_rated(fw, ui, library, 0, close=True)
    assert not ui.played and not ui.toasts


def test_long_songs_left_while_it_measures_frees_no_list_a_held_ratings_row_played(fw, ui, song, mcl, st):
    """Its page's close frees the songs its rows play, none yet; the shuffle's list was the hold's own, gone by then."""
    rated = Rated(fw, ui, song)
    call(fw, 'ratings_menu')
    fw.fn('ratings__rt_shuffle', C.c_int, C.c_void_p)(None)  # Top Rated held

    def freed():
        return [a[0] for _, a in fw.calls('fw_deque_destroy')]
    (queue, *_), = ui.played
    held = freed()[-1]
    assert sorted(queue) == sorted([rated.fav, rated.four]) and st('rt_list', C.c_void_p).value != held
    Probe(fw, {b'/m/fav.flac': 700})
    call(fw, 'long_songs')
    ui.close(ui.top())  # Measuring songs
    assert freed().count(held) == 1


def test_no_rated_albums_says_so(fw, ui, song):
    Files(fw)
    fw.mock('getAllAlbum', lambda *_: 0)
    call(fw, 'ratings_menu')
    ui.click(ui.top(), 2)
    assert ui.toasts == ['No rated albums yet']


# Rated artists.
ARTIST_RATINGS = '/mnt/data/ringnav-artist-ratings'


class ArtistDb:
    """The library database behind sqlite3_open and _exec, a real songtable: an artist under another's album artist,
    one spelled in two cases, a spoken track's artist and an untagged song; the statements asked."""
    def __init__(self, fw):
        self.lib, self.asked = sqlite3.connect(':memory:'), []
        self.lib.execute(SONGTABLE)
        self.lib.executemany('insert into songtable(id, fileurl, songer, albumsonger) values (?, ?, ?, ?)', [
            (1, '/m/1.flac', 'Wings', 'Paul McCartney'), (2, '/m/2.flac', 'ABBA', ''), (3, '/m/3.flac', 'abba', ''),
            (4, '/m/4.flac', 'Queen', 'Queen'), (5, '/m/5.flac', '', ''), (6, '/m/book.m4b', 'Reader', '')])
        fw.mock('sqlite3_open', lambda path, db, *_: C.c_void_p.from_address(db).__setattr__('value', 0xdb) or 0)
        fw.mock('sqlite3_exec', self.run)

    def run(self, db, sql, callback, ctx, *_):
        self.asked.append(C.string_at(sql).decode())
        if self.asked[-1].startswith('PRAGMA'):  # the connection's own (lib_db_open)
            return 0
        for values in self.lib.execute(self.asked[-1]).fetchall():
            argv = (C.c_char_p * len(values))(*[None if v is None else str(v).encode() for v in values])
            if ROW(callback)(ctx, len(values), argv, None):
                return 4  # SQLITE_ABORT
        return 0


def rate_artists(fw, *hearts):
    keep = fw.fn('rate_keep', C.c_int, C.c_int, C.c_uint, C.c_int)
    for name, n in hearts:
        assert keep(2, fw.fn('artist_id', C.c_uint, C.c_char_p)(name), n) == 1


def test_no_rated_artists_says_so(fw, ui):
    Files(fw)
    ArtistDb(fw)
    call(fw, 'ratings_menu')
    ui.click(ui.top(), 3)
    assert ui.toasts == ['No rated artists yet'] and len(ui.windows) == 1


@pytest.mark.parametrize('broken', ['table', 'database', 'library'])
def test_rated_artists_that_cannot_be_listed_say_none_are_rated(fw, ui, broken):
    """The table unreadable, the database failing after its rows, or the only rated artist gone from the library."""
    artist = fw.fn('artist_id', C.c_uint, C.c_char_p)(b'Gone' if broken == 'library' else b'Queen')
    files = Files(fw, {'/mnt/data/ringnav-artist-ratings': ratings((artist, 4))})
    db = ArtistDb(fw)
    if broken == 'table':
        files.fail_open = 5  # EIO
    elif broken == 'database':
        def corrupt(*args):  # the rows, then SQLITE_CORRUPT
            db.run(*args)
            return 0 if db.asked[-1].startswith('PRAGMA') else 11
        fw.mock('sqlite3_exec', corrupt)
    call(fw, 'rated_artists')
    assert ui.toasts == ['No rated artists yet'] and not ui.windows


@pytest.mark.parametrize('artist_type, want', [
    (0, [('Wings', HEART * 5), ('abba', HEART * 3 + NO_HEART * 2), ('Queen', HEART * 3 + NO_HEART * 2)]),
    (1, [('abba', HEART * 3 + NO_HEART * 2), ('Queen', HEART * 3 + NO_HEART * 2)]),  # Wings is under Paul McCartney
])
def test_rated_artists_list_most_hearts_first_by_the_artists_lists_name(fw, ui, artist_type, want):
    """An artist is rated by its name, ASCII case aside; a spoken track's artist, untagged, unrated or not in the
    list under this setting is left out."""
    Files(fw)
    db = ArtistDb(fw)
    fw.var('fw_ctx_artist_type', C.c_int).value = artist_type
    rate_artists(fw, (b'Queen', 3), (b'Wings', 5), (b'Abba', 3), (b'Reader', 4), (b'Nobody', 2))
    call(fw, 'rated_artists')
    page = ui.top()
    rows = [(name.lower() if name.lower() == 'abba' else name, hearts) for name, hearts in ui.rows(page)]  # either
    assert ui.name[page] == 'rated_page' and 'Artists' in ui.shown(page) and rows == want
    assert 'm4b' in db.asked[-1]  # music only, as the Artists list


def test_a_rated_artists_row_opens_its_artist_page(fw, ui):
    Files(fw)
    ArtistDb(fw)
    rate_artists(fw, (b'Queen', 4))
    call(fw, 'rated_artists')
    seen = []
    fw.mock('navigator_to_with_context', lambda name, ctx, *_: seen.append(
        (C.string_at(name), C.c_int.from_address(ctx).value, field(C.c_void_p.from_address(ctx + 8).value, 'artist'))))
    ui.click(ui.top(), 0)
    assert seen == [(b'localmusic/artistinfo_page', 0xf004, b'Queen')]


def test_a_rated_artists_row_waits_while_an_artist_page_is_open(fw, ui):
    Files(fw)
    ArtistDb(fw)
    rate_artists(fw, (b'Queen', 4))
    call(fw, 'rated_artists')
    windows = {b'artistinfo_page'}  # the open ones navigator_window_is_exist finds
    fw.mock('navigator_window_is_exist', lambda name, *_: C.string_at(name) in windows)
    ui.click(ui.top(), 0)
    assert not ui.went
    windows.clear()
    ui.click(ui.top(), 0)
    assert ui.went == ['localmusic/artistinfo_page']


def test_rated_artists_give_the_wheel_the_row_pitch_past_512(fw, ui):
    """A page of more than ROWS_MAX rows gives the wheel their pitch, for it to go by; the rows it collects end at 512."""
    Files(fw)
    db = ArtistDb(fw)
    names = [b'Artist %03d' % i for i in range(520)]
    db.lib.executemany('insert into songtable(id, fileurl, songer, albumsonger) values (?, ?, ?, ?)',
                       [(100 + i, f'/m/a{i}.flac', name.decode(), '') for i, name in enumerate(names)])
    rate_artists(fw, *((name, 3) for name in names))
    call(fw, 'rated_artists')
    page = ui.top()
    view, rows = ui.view(page), ui.rows(page)
    assert [name for name, _ in rows] == [name.decode() for name in names]
    assert ui.props[view, '_ringnav_pitch'] * len(names) == ui.props[view, 'virtual_h']


def test_rated_artists_release_the_rows_when_the_window_cannot_open(fw, ui):
    Files(fw)
    ArtistDb(fw)
    rate_artists(fw, (b'Queen', 4))
    fw.mock('window_create', lambda *_: 0)
    call(fw, 'rated_artists')
    assert not ui.windows and not ui.toasts
    fw.mock('window_create', lambda p, x, y, w, h, *_: ui.new('window_create', p, x, y, w, h))
    rate_artists(fw, (b'Queen', 0), (b'Wings', 2))
    call(fw, 'rated_artists')
    assert ui.captions(ui.top()) == ['Wings']


def test_rated_artists_close_with_their_page(fw, ui, library):
    Files(fw)
    ArtistDb(fw)
    rate_artists(fw, (b'Queen', 4))
    call(fw, 'rated_artists')
    call(fw, 'rated_artists')  # pressed again while it is open: the same page
    assert len(ui.windows) == 1
    ui.close(ui.top())
    fields = host.offsets(library.parent/'ratings.o', 'ra')
    base = C.addressof(fw.var('ratings__ra', C.c_char))
    assert not C.c_void_p.from_address(base + fields['ar_names']).value
    call(fw, 'rated_artists')  # and opens again
    assert ui.captions(ui.top()) == ['Queen']


# Long Songs.
class Probe:
    """Stock's TagLib, one file's seconds each (None: TagLib can't open it), and the worker's thread, run when
    the test says. taglib_file_new's second argument asks for the audio properties (TagLib's vendor ABI, as
    test/patch.py has it): a file opened without it has none, and a handle no open gave fails the test, as stock's
    TagLib would crash on it."""
    def __init__(self, fw, seconds):
        self.fw, self.seconds, self.opened, self.threads = fw, dict(seconds), [], []
        self.keep, self.files, self.stamps, self.asked = [], {}, {}, {}
        fw.mock('ringnav_statx', self.stat)
        self.length = C.CFUNCTYPE(C.c_int, C.c_void_p)(lambda p: self.seconds[self.files[p]])
        fw.mock('taglib_file_new', self.open)
        fw.mock('taglib_file_audioproperties', lambda f, *_: f if self.asked[f] else 0)
        fw.mock('fw_pthread_create', lambda t, attr, fn, arg, *_: self.threads.append(fn) or 0)

    def stat(self, dirfd, path, flags, mask, out, *_):
        """statx: a regular file of stamps[path] (size, mtime, nanoseconds), or none for None."""
        if flags & ~0x7900 or (flags & 0x6000) == 0x6000:
            return 22  # EINVAL: statx refuses any flag but AT_SYMLINK_NOFOLLOW, AT_NO_AUTOMOUNT, AT_EMPTY_PATH and one sync type
        path = C.string_at(path)
        stamp = self.stamps.get(path, (1000, 2000, 0))
        if stamp is None:
            return 2  # ENOENT, as the raw syscall returns it
        sx = (C.c_uint * 64).from_address(out)
        sx[7] = 0o100644  # stx_mode, byte 28
        sx[10], sx[28], sx[30] = stamp  # stx_size, stx_mtime's seconds and nanoseconds
        return 0

    def open(self, path, kind, *_):
        path = C.string_at(path)
        self.opened.append(path)
        if self.seconds.get(path) is None:
            return 0
        vtable = (C.c_void_p * 4)(0, 0, 0, C.cast(self.length, C.c_void_p).value)
        props = C.c_void_p(C.addressof(vtable))
        self.keep += [vtable, props]
        self.files[C.addressof(props)], self.asked[C.addressof(props)] = path, kind
        return C.addressof(props)

    def run(self):
        C.CFUNCTYPE(C.c_void_p, C.c_void_p)(self.threads[-1])(None)


def path_key(path):
    """durations.c's key: the path's FNV-1a 64."""
    h = 0xcbf29ce484222325
    for c in path:
        h = (h ^ c) * 0x100000001b3 & (1 << 64) - 1
    return h


def lengths(*pairs, stamp=(1000, 2000, 0)):
    """The duration cache: its magic, then (key, size, mtime, ns, seconds) by key, at the Probe's default stamp."""
    return b'Q2DUR2\0\0' + b''.join(struct.pack('<Q3Ii', k, *stamp, s) for k, s in sorted((path_key(p), s) for p, s in pairs))


@pytest.fixture
def clock_text(fw):
    """toolsTimeItoa's m:ss, whatever stock's exact format."""
    fw.mock('toolsTimeItoa', lambda out, sec, *_: C.memmove(out, b'%d:%02d\0' % (sec // 60, sec % 60), 8) and 0)


@pytest.mark.parametrize('page_name', ['Loved', 'Long Songs'])
def test_a_long_song_list_keeps_the_last_row_and_plays_the_whole_queue(fw, ui, song, clock_text, page_name):
    if page_name == 'Loved':
        rated = Rated(fw, ui, song)
        track = rated.fav
        rated.library.songs = [track] * 600
        call(fw, 'rated_open', 1)
    else:
        track = song(b'/m/a.flac', b'A')
        Library(fw, ui, [track] * 600)
        Files(fw, {LENGTHS: lengths((b'/m/a.flac', 700))})
        call(fw, 'long_songs')
    page = ui.top()
    view = ui.view(page)
    assert ui.props[view, '_ringnav_pitch'] * 600 == ui.props[view, 'virtual_h']
    ui.click(page, 599)
    assert ui.played == [([track] * 600, 599, LIBRARY)]


def test_long_songs_lists_those_over_ten_minutes_longest_first(fw, ui, song, clock_text):
    """The songs longer than ten minutes, longest first, from four in the library's order that is sorted neither way;
    one of exactly ten minutes is left out."""
    a, b, c = song(b'/m/a.flac', b'A', b'X'), song(b'/m/b.flac', b'B'), song(b'/m/c.flac', b'C', b'Z')
    d, e = song(b'/m/d.flac', b'D'), song(b'/m/e.flac', b'E')
    expected = records([e, b, d, a])
    Library(fw, ui, [d, a, e, b, c])
    Files(fw, {LENGTHS: lengths((b'/m/a.flac', 700), (b'/m/b.flac', 1200), (b'/m/c.flac', LONG_SONG_S),
                                (b'/m/d.flac', 900), (b'/m/e.flac', 1500))})
    probe = Probe(fw, {})
    call(fw, 'long_songs')
    page = ui.top()
    assert ui.name[page] == 'longsongs_page'
    assert ui.rows(page) == [('E', '25:00'), ('B', '20:00'), ('D', '15:00'), ('A', f'X {DOT} 11:40')]
    assert not probe.threads  # every length known
    ui.click(page, 1)
    (queue, at, kind), = ui.played
    assert (records(queue), at, kind) == (expected, 1, LIBRARY)


def test_long_songs_keeps_one_copy_through_a_cycle_and_a_cut(fw, ui, song, clock_text):
    """Each slot holds its own row. The longest tracks displace earlier ones, including a short song."""
    ui.deques = held = HeldRows(fw)
    staging = fw.var('fw_ctx_tools_pdeq_directory', C.c_uint)
    paths = [b'/m/%d.flac' % i for i in range(20)]
    tracks = [song(path, id_=i + 1) for i, path in enumerate(paths)]
    order = [*range(1, 16), 0, 19, 17]
    seconds = {i: 900 - pos for pos, i in enumerate(order)}
    Files(fw, {LENGTHS: lengths(*[(path, seconds.get(i, 60)) for i, path in enumerate(paths)])})

    def load(*_):
        for r in tracks: held.push(staging.value, r)
        return len(tracks)
    fw.mock('getAllMusic', load)
    call(fw, 'long_songs')
    assert held.peak == len(tracks) and held.live() == len(order)
    ui.click(ui.top(), 16)
    (queue, at, kind), = ui.played
    assert (records(queue), at, kind) == (records(tracks[i] for i in order), 16, LIBRARY)
    ui.close(ui.top())
    assert not held.live()


@pytest.mark.parametrize('use', ['shuffle songs', 'long songs', 'most played', 'era play all'])
def test_a_row_used_again_keeps_no_more_lists(fw, ui, song, clock_text, use):
    """Shuffle Songs, Long Songs, Most Played and Era's Play All each make lists of their own, up to a copy of the whole
    library, which they destroy: used four times, the lists held are as many as after the first use."""
    a = song(b'/m/a.flac', b'A')
    if use == 'shuffle songs':
        Library(fw, ui, [a, song(b'/m/b.flac', b'B')])
        call(fw, 'shuffle_menu')
        page = ui.top()
        once = lambda: ui.click(page, 0)  # noqa: E731
    elif use == 'long songs':
        Library(fw, ui, [a])
        Files(fw, {LENGTHS: lengths((b'/m/a.flac', 700))})
        Probe(fw, {})
        once = lambda: (call(fw, 'long_songs'), ui.close(ui.top()))  # noqa: E731  closed with its list shown
    elif use == 'most played':
        Files(fw, {PLAYS_FILE: plays((b'/m/a.flac', 1))})
        Library(fw, ui, [a])
        once = lambda: (call(fw, 'most_played'), ui.close(ui.top()))  # noqa: E731
    else:
        Albums(fw, ui, song)
        page = era_decade(fw, ui)[1]
        once = lambda: ui.click(page, 0)  # noqa: E731
    once()
    held = len(ui.deques.lists)
    for _ in range(3):
        once()
    assert len(ui.deques.lists) == held


def test_long_songs_with_none_says_so(fw, ui, song):
    Library(fw, ui, [song(b'/m/a.flac', b'A')])
    Files(fw, {LENGTHS: lengths((b'/m/a.flac', 60))})
    call(fw, 'long_songs')
    assert ui.rows(ui.top()) == [('No songs over 10 minutes', None)]
    call(fw, 'long_songs')  # pressed again while it is open
    assert len(ui.windows) == 1


class TestLongSongs(faults.NoRoom):
    def test_no_memory_to_rank_the_songs_and_a_later_retry(self, fw, ui, song, clock_text):
        Library(fw, ui, [song(b'/m/a.flac', b'A')])
        Files(fw)
        probe = Probe(fw, {b'/m/a.flac': 900})
        call(fw, 'long_songs')
        probe.run()
        failed = faults.failed(fw)
        faults.arm(fw, calloc_from=1)
        ui.fire('ls_poll')
        faults.arm(fw)
        assert faults.failed(fw) == failed + 1
        assert ui.rows(ui.top()) == [('Not enough memory', None)]
        ui.close(ui.top())
        call(fw, 'long_songs')
        assert ui.rows(ui.top()) == [('A', '15:00')]


def test_long_songs_measures_the_unknown_first_then_lists_them(fw, ui, song, clock_text):
    a, b, c = song(b'/m/a.flac', b'A'), song(b'/m/b.flac', b'B'), song(b'/m/c.flac', b'C')
    Library(fw, ui, [a, b, c])
    files = Files(fw, {LENGTHS: lengths((b'/m/a.flac', 900))})
    probe = Probe(fw, {b'/m/b.flac': 3600, b'/m/c.flac': None})
    call(fw, 'long_songs')
    page = ui.top()
    assert ui.rows(page) == [('Cancel', None)] and 'Measuring songs…' in ui.shown(page)
    assert [ms for _, ms in ui.pending('ls_poll')] == [250]
    assert ui.fire('ls_poll') == REPEAT and 'Measuring songs… 0/3' in ui.shown(page)
    probe.run()
    assert sorted(probe.opened) == [b'/m/b.flac', b'/m/c.flac']  # only the two never measured
    assert ui.fire('ls_poll') == 0 and not ui.pending('ls_poll')
    assert ui.rows(page) == [('B', '60:00'), ('A', '15:00')]
    # what was measured is kept, sorted, a file TagLib can't read as 0 so it isn't measured again
    assert files.files[LENGTHS] == lengths((b'/m/a.flac', 900), (b'/m/b.flac', 3600), (b'/m/c.flac', 0))


def test_long_songs_cancel_lists_what_is_known(fw, ui, song, clock_text):
    a, b = song(b'/m/a.flac', b'A'), song(b'/m/b.flac', b'B')
    Library(fw, ui, [a, b])
    files = Files(fw, {LENGTHS: lengths((b'/m/a.flac', 900))})
    probe = Probe(fw, {b'/m/b.flac': 3600})
    call(fw, 'long_songs')
    ui.click(ui.top(), 0)  # Cancel, before the worker measured anything
    probe.run()  # cancellation is cooperative; join only after the worker exits
    assert ui.fire('ls_poll') == 0
    assert len(fw.calls('fw_pthread_join')) == 1  # the worker stopped and joined
    assert ui.rows(ui.top()) == [('A', '15:00')] and files.files[LENGTHS] == lengths((b'/m/a.flac', 900))


def test_long_songs_closed_while_measuring_keeps_what_was_measured(fw, ui, song, clock_text):
    a, b = song(b'/m/a.flac', b'A'), song(b'/m/b.flac', b'B')
    Library(fw, ui, [a, b])
    files = Files(fw)
    probe = Probe(fw, {b'/m/a.flac': 700, b'/m/b.flac': 800})
    call(fw, 'long_songs')
    probe.run()
    ui.close(ui.top())
    assert not ui.pending('ls_poll') and files.files[LENGTHS] == lengths((b'/m/a.flac', 700), (b'/m/b.flac', 800))
    measured = len(probe.opened)
    call(fw, 'long_songs')  # opened again: nothing left to measure
    assert len(probe.opened) == measured and len(probe.threads) == 1 and ui.captions(ui.top()) == ['B', 'A']


def test_long_songs_closed_with_the_switch_off_stops_its_pass(fw, ui, song, clock_text):
    Library(fw, ui, [song(b'/m/a.flac', b'A'), song(b'/m/b.flac', b'B'), song(b'/m/c.flac', b'C')])
    files = Files(fw, {LENGTHS: lengths((b'/m/a.flac', 700))})
    Config(fw, SCANDURATIONS=b'0')
    seconds = {b'/m/b.flac': 800, b'/m/c.flac': 900}
    probe = Probe(fw, seconds)
    call(fw, 'long_songs')
    opened = probe.open
    fw.mock('taglib_file_new', lambda *a: ui.close(ui.top()) or opened(*a))  # closed during the first file
    probe.run()
    first, = probe.opened  # it stops at the next check
    assert fw.fn('durations_busy', C.c_int, C.c_void_p, C.c_void_p)(None, None) == 0
    assert files.files[LENGTHS] == lengths((b'/m/a.flac', 700), (first, seconds[first]))  # what was measured is kept


def test_long_songs_closed_with_the_switch_on_lets_its_pass_finish(fw, ui, song, clock_text):
    Library(fw, ui, [song(b'/m/a.flac', b'A')])
    Files(fw)
    Config(fw, SCANDURATIONS=b'1')
    fw.fn('pod_settings', None)()
    probe = Probe(fw, {b'/m/a.flac': 700})
    call(fw, 'long_songs')
    ui.close(ui.top())
    probe.run()
    assert probe.opened == [b'/m/a.flac']


def test_long_songs_after_a_restart_walks_nothing_when_every_song_has_a_length(fw, ui, song, clock_text):
    """A fresh durations state (RAM, gone at power-off) over a full cache: listed at once."""
    Library(fw, ui, [song(b'/m/a.flac', b'A')])
    Files(fw, {LENGTHS: lengths((b'/m/a.flac', 700))})
    probe = Probe(fw, {})
    call(fw, 'long_songs')
    assert not probe.threads and not fw.calls('ringnav_statx') and ui.rows(ui.top()) == [('A', '11:40')]


def test_a_lengths_file_that_cannot_be_read_is_not_written_over(fw, ui, song, clock_text):
    Library(fw, ui, [song(b'/m/a.flac', b'A')])
    old = lengths((b'/m/x.flac', 700), (b'/m/y.flac', 800))
    files = Files(fw, {LENGTHS: old})
    read = files.fread
    fw.mock('fw_fread', lambda out, size, count, f, *_: 0 if files.open[f][0] == LENGTHS else read(out, size, count, f))
    probe = Probe(fw, {b'/m/a.flac': 900})
    call(fw, 'long_songs')
    probe.run()
    ui.fire('ls_poll')
    assert ui.captions(ui.top()) == ['A'] and files.files[LENGTHS] == old  # this visit's, kept in memory alone


def test_a_cue_track_s_length_is_its_own(fw, ui, song, clock_text):
    whole = song(b'/m/book.flac', b'Whole', cue=100, end=800)  # both ends: no measuring
    last = song(b'/m/book.flac', b'Last', cue=800)  # to the file's end
    tail = song(b'/m/side.flac', b'Tail', cue=1000)
    Library(fw, ui, [whole, last, tail])
    files = Files(fw)
    probe = Probe(fw, {b'/m/book.flac': 1500, b'/m/side.flac': 900})
    call(fw, 'long_songs')
    probe.run()
    ui.fire('ls_poll')
    assert ui.rows(ui.top()) == [('Whole', '11:40'), ('Last', '11:40')] or \
        ui.rows(ui.top()) == [('Last', '11:40'), ('Whole', '11:40')]  # 700 s each; Tail starts past its end
    assert sorted(probe.opened) == [b'/m/book.flac', b'/m/side.flac']  # for Last and Tail: Whole has both ends
    assert files.files[LENGTHS] == lengths((b'/m/book.flac', 1500), (b'/m/side.flac', 900))


def test_a_file_two_cue_tracks_run_to_the_end_of_is_kept_once(fw, ui, song, clock_text):
    """Two CUE tracks to one unmeasured file's end each want it measured; the lengths file keeps it once, and
    both tracks' lengths come from it."""
    early, late = song(b'/m/book.flac', b'Early', cue=300), song(b'/m/book.flac', b'Late', cue=800)
    Library(fw, ui, [late, early])
    files = Files(fw)
    probe = Probe(fw, {b'/m/book.flac': 1500})
    call(fw, 'long_songs')
    assert ui.fire('ls_poll') == REPEAT and 'Measuring songs… 0/2' in ui.shown(ui.top())  # one job per track
    probe.run()
    ui.fire('ls_poll')
    assert ui.rows(ui.top()) == [('Early', '20:00'), ('Late', '11:40')]  # 1200 s and 700 s, longest first
    assert files.files[LENGTHS] == lengths((b'/m/book.flac', 1500))  # one exact-path entry


# Upload Scrobbles.
class Up(C.Structure):
    _fields_ = [('lock', C.c_uint * 16), ('thread', C.c_ulong), ('running', C.c_int), ('done', C.c_int), ('ok', C.c_int),
                ('sent', C.c_int), ('cfg', (C.c_char * 256) * 6), ('app', C.c_char * 16), ('name', C.c_char * 32),
                ('marks', C.c_int), ('own', C.c_int), ('ask', C.c_int), ('missing', C.c_int),
                ('refused', C.c_int)]


class Scrobbler:
    """.scrobble.ini (a ListenBrainz token, or none, and [SCROBBLE] AUTO), Wi-Fi, and the upload's thread, which
    only starts: the test ends it."""
    def __init__(self, fw, token=b'abc', wifi=1, auto=b''):
        self.up, self.sa, self.threads = fw.var('scrobble__up', Up), fw.var('scrobble_ui__sa', Sa), []
        self.values = values = {b'TOKEN': token, b'AUTO': auto}
        def read(path, section, key, out, default, *_):
            value = values.get(C.string_at(key), b'')
            C.memmove(out, value + b'\0', len(value) + 1)
        fw.mock('toolsReadConfig', read)
        fw.var('g_wififlag', C.c_ubyte).value = 1
        fw.mock('get_wifisignal', lambda *_: wifi)
        fw.mock('fw_pthread_create', lambda t, attr, fn, arg, *_: self.threads.append(fn) or 0)

    def ends(self, ok, sent):
        self.up.done, self.up.ok, self.up.sent = 1, ok, sent


def test_upload_needs_wifi(fw, ui):
    scrobbler = Scrobbler(fw, wifi=0)
    call(fw, 'upload_scrobbles')
    assert ui.toasts == ['Connect to Wi-Fi first'] and not scrobbler.threads and not ui.timers


def test_upload_without_an_account_fails(fw, ui):
    Scrobbler(fw, token=b'')
    call(fw, 'upload_scrobbles')
    assert ui.toasts == ['Upload failed'] and not ui.timers


@pytest.mark.parametrize('ok, sent, toast, pending', [(1, 3, 'Scrobbles sent: 3', 0), (1, 0, 'Nothing to upload', 0),
                                                      (0, 2, 'Upload failed, 2 sent', 5)])
def test_upload_reports_how_it_went(fw, ui, ok, sent, toast, pending):
    scrobbler = Scrobbler(fw)
    scrobbler.sa.pending = 5
    call(fw, 'upload_scrobbles')
    assert ui.toasts == ['Uploading scrobbles'] and len(scrobbler.threads) == 1
    assert [ms for _, ms in ui.pending('upload_wait')] == [500]
    assert ui.fire('upload_wait') == REPEAT and ui.toasts == ['Uploading scrobbles']  # still going
    scrobbler.ends(ok, sent)
    assert ui.fire('upload_wait') == 0 and ui.toasts[1:] == [toast]
    assert scrobbler.sa.pending == pending  # listens sent no longer count toward the automatic upload


@pytest.mark.parametrize('token', [b'', b'tok'])
def test_upload_with_a_pair_and_no_login_opens_link_last_fm(fw, ui, token):
    scrobbler = Scrobbler(fw, token=token)
    scrobbler.values.update({b'API_KEY': b'key', b'API_SECRET': b'sec'})
    call(fw, 'upload_scrobbles')
    assert ui.toasts == [] and ui.name[ui.top()] == 'qrcode_page' and not ui.pending('upload_wait')
    assert scrobbler.threads == [ui.fn('authorize')]  # the link's, no upload's


def test_upload_scrobbles_opens_link_last_fm_when_last_fm_refuses_the_password(fw, ui):
    scrobbler = Scrobbler(fw)
    scrobbler.sa.pending = 5
    call(fw, 'upload_scrobbles')
    scrobbler.ends(0, 0)
    scrobbler.up.refused = 1
    assert ui.fire('upload_wait') == 0 and scrobbler.sa.pending == 5
    assert ui.toasts[1:] == ['Check the Last.fm API key and secret']  # Link Last.fm's, with no API pair here


@pytest.mark.parametrize('ok, misses', [(1, 0), (0, 3)])
def test_upload_scrobbles_success_starts_the_automatic_uploads_waits_over(fw, ui, ok, misses):
    """Three automatic tries in a row sent nothing, so the next wake waits two hours; Upload Scrobbles that
    succeeds starts the count over, one that fails leaves it."""
    scrobbler = Scrobbler(fw)
    scrobbler.sa.misses = 3
    call(fw, 'upload_scrobbles')
    scrobbler.ends(ok, 1)
    ui.fire('upload_wait')
    assert scrobbler.sa.misses == misses


def test_upload_scrobbles_success_starts_the_count_of_failed_automatic_uploads_over(fw, ui):
    """Three in a row turn AUTO off: two that failed, Upload Scrobbles that sent, then two more don't."""
    scrobbler = Scrobbler(fw, auto=b'1')
    auto = fw.fn('scrobble_auto', None)

    def fails():
        scrobbler.up.running, scrobbler.sa.running = 1, 1
        scrobbler.ends(0, 0)
        auto()
    fails(), fails()
    call(fw, 'upload_scrobbles')
    scrobbler.ends(1, 2)
    ui.fire('upload_wait')
    said = ui.toasts[:]
    fails(), fails()
    assert not fw.calls('toolsWriteConfig') and ui.toasts == said
    fails()
    assert len(fw.calls('toolsWriteConfig')) == 1 and ui.toasts[len(said):] == ['3 uploads failed: automatic uploads off']


def test_upload_while_one_runs(fw, ui):
    scrobbler = Scrobbler(fw)
    call(fw, 'upload_scrobbles')
    call(fw, 'upload_scrobbles')
    assert ui.toasts == ['Uploading scrobbles', 'Already uploading'] and len(ui.pending('upload_wait')) == 1
    assert len(scrobbler.threads) == 1


def test_upload_takes_over_the_automatic_one(fw, ui):
    scrobbler = Scrobbler(fw)
    scrobbler.up.running, scrobbler.sa.running = 1, 1
    call(fw, 'upload_scrobbles')
    assert ui.toasts == ['Uploading scrobbles'] and ui.pending('upload_wait') and not scrobbler.sa.running
    scrobbler.ends(1, 4)
    ui.fire('upload_wait')
    assert ui.toasts[-1] == 'Scrobbles sent: 4'


@pytest.mark.parametrize('ok, pending', [(1, 0), (0, 3)])
def test_the_automatic_upload_ends(fw, ok, pending):
    scrobbler = Scrobbler(fw)
    now = 10 ** 9
    fw.mock('time_now_ms', lambda *_: now)
    scrobbler.up.running, scrobbler.sa.running, scrobbler.sa.pending = 1, 1, 3
    auto = fw.fn('scrobble_auto', None)
    auto()
    assert scrobbler.sa.running == 1  # still uploading
    scrobbler.ends(ok, 3)
    auto()
    assert scrobbler.sa.running == 0 and scrobbler.sa.pending == pending  # sent listens no longer wait


@pytest.mark.parametrize('usb', [False, True])
def test_three_failed_automatic_uploads_in_a_row_turn_auto_off(fw, ui, usb):
    """SA_FAILS (3) in a row write AUTO=0 and say so; a success between them starts the count over. Not while a
    computer has the card: the next failure tries again."""
    scrobbler = Scrobbler(fw, auto=b'1')
    fw.mock('time_now_ms', lambda *_: 10 ** 9)
    fw.mock('navigator_window_is_exist', lambda name, *_: usb and C.string_at(name) == b'usbmode_page')
    writes = []
    fw.mock('toolsWriteConfig', lambda path, section, key, value, *_: writes.append(
        (C.string_at(path), C.string_at(section), C.string_at(key), C.string_at(value))) or 0)
    auto = fw.fn('scrobble_auto', None)

    def upload(ok):
        scrobbler.up.running, scrobbler.sa.running = 1, 1
        scrobbler.ends(ok, 0)
        auto()
    for ok in (0, 0, 1, 0, 0):
        upload(ok)
    assert not writes and not ui.toasts and scrobbler.sa.failed == 2
    upload(0)
    if usb:
        assert not writes and not ui.toasts and scrobbler.sa.failed == 3
    else:
        assert writes == [(b'/mnt/mmc/.q2/data/scrobble.ini', b'SCROBBLE', b'AUTO', b'0')]
        assert ui.toasts == ['3 uploads failed: automatic uploads off'] and scrobbler.sa.failed == 0


@pytest.mark.parametrize('why', ['failed', 'off'])
def test_the_automatic_upload_tries_again_30_minutes_on(fw, why):
    """A failure tries again SA_RETRY_MIN (30) minutes on (docs/internals.md#scrobbling), and a due upload that
    found AUTO off reads the card again as late (scrobble_auto's comment); not a millisecond sooner."""
    scrobbler = Scrobbler(fw, auto=b'' if why == 'off' else b'1')
    clock = [10 ** 9]
    fw.mock('time_now_ms', lambda *_: clock[0])
    auto = fw.fn('scrobble_auto', None)
    scrobbler.sa.pending, scrobbler.sa.first_at = 3, clock[0] - 180 * 60000  # three listens, long due
    auto()
    if why == 'failed':
        assert len(scrobbler.threads) == 1
        clock[0] += 5 * 60000  # five minutes on, it fails
        scrobbler.ends(0, 0)
        auto()
    else:
        assert not scrobbler.threads
        scrobbler.values[b'AUTO'] = b'1'  # turned on since
    assert scrobbler.sa.running == 0 and scrobbler.sa.pending == 3
    since, tried = clock[0], len(scrobbler.threads)
    clock[0] = since + 30 * 60000 - 1
    auto()
    assert len(scrobbler.threads) == tried
    clock[0] = since + 30 * 60000
    auto()
    assert len(scrobbler.threads) == tried + 1 and scrobbler.sa.running == 1


def test_the_automatic_upload_starts_on_its_own(fw, ui):
    scrobbler = Scrobbler(fw, auto=b'1')
    now = 10 ** 9
    fw.mock('time_now_ms', lambda *_: now)
    scrobbler.sa.pending, scrobbler.sa.first_at = 1, now - 180 * 60000
    fw.fn('scrobble_auto', None)()
    assert scrobbler.sa.running == 1 and len(scrobbler.threads) == 1 and not ui.toasts  # silently


# Now Playing's heart and the rating picker.
class Heart:
    """Now Playing's window with stock's heart (img_fav, its click stock's My Fav toggle) and a playing library
    track, rated or not; rate_bind as playing_page_init runs it."""
    CTX = 0x5eed

    def __init__(self, fw, ui, song, mcl, kept=0, fav=False, bind=True, handler=FAV_CLICK, removing=0, table=None,
                 path=b'/m/now.flac'):
        self.fw, self.ui = fw, ui
        self.track = song(path, b'Now')
        queue = ui.deques.new([self.track])
        fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = queue
        mcl.type, mcl.pos = LIBRARY, 0
        if table is None and kept:
            table = ratings((listen_key(b'/m/now.flac'), kept))
        self.files = Files(fw, {} if table is None else {RATINGS: table})
        self.fav = fav
        fw.mock('checkFavExist', lambda *_: self.fav)
        self.pressed = 1
        fw.mock('window_manager_get_pointer_pressed', lambda *_: self.pressed)
        self.win = ui.new('window_create', 0, 0, 0, 0, 0)
        self.heart = ui.new('image_create', self.win, 300, 200, 50, 40)
        ui.name[self.heart] = 'img_fav'
        ui.image[self.heart] = 'play_fav' if fav else 'play_unfav'
        self.emitter, self.item = C.create_string_buffer(0x40), C.create_string_buffer(0x40)
        struct.pack_into('<Q', self.emitter, 0, C.addressof(self.item))
        struct.pack_into('<Q', self.item, 0, self.CTX)  # emitter_on_with_tag's item: {ctx, id, type, handler...}
        struct.pack_into('<i', self.item, O['EMIT_TYPE'], EVT_CLICK)
        struct.pack_into('<Q', self.item, 12, handler)
        struct.pack_into('<B', self.item, O['EMIT_PENDING_REMOVE'], removing)
        C.c_void_p.from_address(self.heart + W_EMITTER).value = C.addressof(self.emitter)
        if bind:
            fw.fn('rate_bind', None, C.c_void_p)(self.win)

    def badge(self):
        """The fill's hearts as a digit, or None while it's hidden: rate_bind's overlay on the heart, and ra's
        rate_shown (hearts plus 1, after its five pointers)."""
        fill = [w for w in self.ui.kids[self.win] if self.ui.kind[w] == 'image_create' and w != self.heart][0]
        shown = C.c_int.from_address(C.addressof(self.fw.var('ratings__ra', C.c_char)) + 5 * 8).value
        return None if fill in self.ui.hidden else str(shown - 1)

    def panel(self):
        return self.ui.lookup(self.win, 'rate_panel', 0)

    def picker(self):
        """The picker's caption and its five hearts' images, or None while it's down."""
        panel = self.panel()
        if not panel or panel in self.ui.hidden:
            return None
        caption, *hearts = self.ui.kids[panel]
        return self.ui.text[caption], [self.ui.image.get(h) for h in hearts]

    def hold(self):
        self.ui.handler(self.heart, EVT_POINTER_DOWN)()
        return self.ui.fire('rate_long')

    def tap(self, w):
        """A press and its release on a heart of the picker, or outside it."""
        self.ui.handler(w, EVT_POINTER_DOWN)()
        return self.ui.handler(w, EVT_CLICK)()

    def key(self, key, top=None):
        return self.fw.fn('rate_key', C.c_int, C.c_void_p, C.c_uint)(top or self.win, key)

    def kept(self):
        return self.fw.fn('rate_kept', C.c_int, C.c_int, C.c_uint)(0, listen_key(b'/m/now.flac'))

    def copy_due(self):
        return self.fw.var('ratings__rc_due', C.c_int).value


def hearts(n, on='play_fav', off='play_unfav'):
    return [on] * n + [off] * (5 - n)


def test_the_heart_s_click_is_swapped_for_one_that_tells_a_hold(fw, ui, song, mcl):
    heart = Heart(fw, ui, song, mcl)
    assert ui.offs == [(heart.heart, EVT_CLICK, FAV_CLICK, Heart.CTX)]  # stock's own click comes off
    on = {(e, fn, ctx) for w, e, fn, ctx in ui.handlers if w == heart.heart}
    assert on == {(EVT_CLICK, ui.fn('rate_fav_click'), Heart.CTX), (EVT_POINTER_DOWN, ui.fn('rate_down'), 0)}
    assert [ms for _, ms in ui.pending('rate_tick')] == [500]


@pytest.mark.parametrize('handler, removing', [(0x52b000, 0), (FAV_CLICK, 1)])
def test_a_heart_without_stock_s_click_is_left_alone(fw, ui, song, mcl, handler, removing):
    heart = Heart(fw, ui, song, mcl, handler=handler, removing=removing)
    assert not ui.offs and not [h for h in ui.handlers if h[0] == heart.heart] and not ui.timers
    assert ui.kids[heart.win] == [heart.heart]  # no badge


@pytest.mark.parametrize('kept, fav, badge', [(3, False, '3'), (0, False, None), (3, True, None), (1, False, '1')])
def test_the_badge_shows_the_kept_hearts_on_an_empty_heart(fw, ui, song, mcl, kept, fav, badge):
    heart = Heart(fw, ui, song, mcl, kept=kept, fav=fav)
    assert heart.badge() == badge


def test_the_badge_follows_a_rating_while_lit(fw, ui, song, mcl, st):
    heart = Heart(fw, ui, song, mcl, kept=2)
    fw.fn('rate_keep', C.c_int, C.c_int, C.c_uint, C.c_int)(0, listen_key(b'/m/now.flac'), 4)
    assert ui.fire('rate_tick') == REPEAT and heart.badge() == '2'  # the screen is dark: nothing paints
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    assert ui.fire('rate_tick') == REPEAT and heart.badge() == '4'
    writes = len([c for c in fw.calls('widget_set_text_utf8')])
    ui.fire('rate_tick')
    assert len(fw.calls('widget_set_text_utf8')) == writes  # unchanged: not written again


def test_a_streamed_track_has_no_badge(fw, ui, song, mcl):
    heart = Heart(fw, ui, song, mcl, kept=3, bind=False)
    mcl.type = 0x2000  # a stream's queue
    fw.fn('rate_bind', None, C.c_void_p)(heart.win)
    assert heart.badge() is None


def test_a_return_to_the_first_heart_reuses_its_badge_and_hold(fw, ui, song, mcl):
    first = Heart(fw, ui, song, mcl, kept=2)
    struct.pack_into('<Q', first.item, 12, ui.fn('rate_fav_click'))  # the click rate_bind installed
    second = Heart(fw, ui, song, mcl)
    children, handlers = list(ui.kids[first.win]), list(ui.handlers)
    fw.fn('rate_bind', None, C.c_void_p)(first.win)
    assert ui.kids[first.win] == children and ui.handlers == handlers
    ui.destroy(second.win)
    assert len(ui.pending('rate_tick')) == 1 and first.badge() == '2'
    first.hold()
    assert first.picker() == ('2 of 5', hearts(2))


def test_holding_the_heart_opens_the_picker_on_its_rating(fw, ui, song, mcl):
    heart = Heart(fw, ui, song, mcl, kept=3)
    assert heart.picker() is None
    ui.handler(heart.heart, EVT_POINTER_DOWN)()
    assert [ms for _, ms in ui.pending('rate_long')] == [RATE_HOLD_MS]
    ui.fire('rate_long')
    assert heart.picker() == ('3 of 5', hearts(3)) and heart.panel() not in ui.dull
    # the press is aborted, so the slide_view under the heart lets go of it
    (_, (_, kind, target, *_)), = fw.calls('pointer_event_init')
    assert kind == EVT_POINTER_ABORT and target == heart.win
    assert [c[1][0] for c in fw.calls('widget_dispatch_event_to_target_recursive')] == [heart.win]
    ui.handler(heart.heart, EVT_CLICK)()  # the hold's own release: stock's toggle never runs
    assert heart.picker() == ('3 of 5', hearts(3))


def test_a_my_fav_opens_the_picker_on_five(fw, ui, song, mcl):
    heart = Heart(fw, ui, song, mcl, kept=2, fav=True)
    heart.hold()
    assert heart.picker() == ('5 of 5', hearts(5))


def test_a_short_press_opens_nothing(fw, ui, song, mcl):
    heart = Heart(fw, ui, song, mcl, kept=3)
    heart.pressed = 0
    heart.hold()
    assert heart.picker() is None and not fw.calls('pointer_event_init')


def test_a_streamed_track_opens_no_picker(fw, ui, song, mcl):
    """Neither from the queue menu's Rate nor from a held heart, whose press then isn't aborted."""
    heart = Heart(fw, ui, song, mcl, fav=True)
    mcl.type = 0x2000  # a stream's queue
    assert fw.fn('rate_open', C.c_int)() == 0
    heart.hold()
    assert heart.picker() is None and not fw.calls('pointer_event_init')


def test_the_wheel_moves_the_rating_and_return_leaves_it(fw, ui, song, mcl):
    heart = Heart(fw, ui, song, mcl, kept=3)
    heart.hold()
    seen = []
    for key in (KEY_NEXT, KEY_NEXT, KEY_NEXT, *[KEY_PREV] * 6):
        assert heart.key(key) == 1
        seen.append(heart.picker()[0])
    assert seen == ['4 of 5', '5 of 5', '5 of 5', '4 of 5', '3 of 5', '2 of 5', '1 of 5', 'Unrated', 'Unrated']
    assert heart.picker()[1] == hearts(0)
    assert heart.key(KEY_RETURN) == 1 and heart.picker() is None and heart.panel() in ui.dull
    assert heart.kept() == 3 and not heart.copy_due() and heart.badge() == '3'


@pytest.mark.parametrize('moves, kept, badge', [(1, 4, '4'), (-2, 1, '1'), (-3, 0, None)])
def test_centre_keeps_the_picked_rating(fw, ui, song, mcl, moves, kept, badge):
    heart = Heart(fw, ui, song, mcl, kept=3)
    heart.hold()
    for _ in range(abs(moves)):
        heart.key(KEY_NEXT if moves > 0 else KEY_PREV)
    assert heart.key(KEY_CENTER) == 1 and heart.picker() is None
    assert heart.kept() == kept and heart.copy_due() and heart.badge() == badge


def test_the_picker_gets_the_wheel_and_centre_from_the_buttons(fw, ui, song, mcl, stock_bytes):
    """docs/manual/guide.html: turn to a number of hearts and push Centre. The page beneath gets neither."""
    heart = Heart(fw, ui, song, mcl, kept=3)
    heart.hold()
    fw.mock('window_manager_get_top_window', lambda *_: heart.win)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    keys = Keys(fw, stock_bytes)
    assert keys(KEY_NEXT) == STOP and heart.picker() == ('4 of 5', hearts(4))
    assert keys(KEY_CENTER) == STOP and heart.picker() is None and heart.kept() == 4


def test_the_picker_leaves_other_keys_and_windows_alone(fw, ui, song, mcl):
    heart = Heart(fw, ui, song, mcl, kept=3)
    assert heart.key(KEY_NEXT) == 0  # no picker
    heart.hold()
    assert heart.key(KEY_PLAY) == 0 and heart.key(KEY_NEXT, top=0x1234) == 0
    assert heart.picker() == ('3 of 5', hearts(3))


def test_a_tap_on_a_heart_keeps_that_many(fw, ui, song, mcl):
    heart = Heart(fw, ui, song, mcl, kept=1)
    heart.hold()
    hearts_ = ui.kids[heart.panel()][1:]
    assert heart.tap(hearts_[1]) == STOP
    assert heart.kept() == 2 and heart.picker() is None and heart.badge() == '2'


def test_the_release_of_the_hold_that_opened_the_picker_picks_nothing(fw, ui, song, mcl):
    """#303: the picker opens under the held finger, whose release chose the heart there."""
    clock = [5001]  # odd: the stamp is the time | 1
    fw.mock('time_now_ms', lambda *_: clock[0])
    heart = Heart(fw, ui, song, mcl, kept=1)
    heart.hold()
    hearts_ = ui.kids[heart.panel()][1:]
    assert ui.handler(hearts_[4], EVT_CLICK)() == STOP  # no press came down on it
    assert heart.kept() == 1 and heart.picker() == ('1 of 5', hearts(1))
    clock[0] += 399  # the same finger settling
    assert heart.tap(hearts_[4]) == STOP and heart.kept() == 1 and heart.picker() == ('1 of 5', hearts(1))
    clock[0] += 1
    assert heart.tap(hearts_[3]) == STOP and heart.kept() == 4 and heart.picker() is None
    heart.hold()
    clock[0] += 400
    heart.tap(hearts_[2])
    assert ui.handler(hearts_[1], EVT_CLICK)() == STOP and heart.kept() == 3  # one press, one tap


def test_a_picker_opened_without_a_hold_takes_a_tap_at_once(fw, ui, song, mcl):
    """The queue menu's Rate (rate_open): no finger is down on the heart, so there is no release to wait out."""
    fw.mock('time_now_ms', lambda *_: 100)  # within RATE_SETTLE_MS of 0, what rate_at is with no hold
    heart = Heart(fw, ui, song, mcl, kept=1)
    assert fw.fn('rate_open', C.c_int)() == 1
    assert heart.tap(ui.kids[heart.panel()][2]) == STOP
    assert heart.kept() == 2 and heart.picker() is None


def test_a_tap_on_the_rating_it_has_takes_it_away(fw, ui, song, mcl):
    heart = Heart(fw, ui, song, mcl, kept=3)
    heart.hold()
    assert heart.tap(ui.kids[heart.panel()][3]) == STOP
    assert heart.kept() == 0 and heart.picker() is None and heart.badge() is None


def test_the_picker_is_made_once_per_window(fw, ui, song, mcl):
    heart = Heart(fw, ui, song, mcl, kept=1)
    heart.hold()
    heart.key(KEY_RETURN)
    made = len(ui.kids[heart.win])
    heart.hold()
    assert len(ui.kids[heart.win]) == made and heart.picker() == ('1 of 5', hearts(1))


@pytest.mark.parametrize('light, half', [(b'0', 'd'), (b'1', 'l')], ids=['dark', 'light'])
def test_classic_s_picker_counts_hearts_and_a_tap_outside_leaves_it(fw, ui, song, mcl, light, half):
    Config(fw, THEME=b'1', LIGHT=light)
    heart = Heart(fw, ui, song, mcl, kept=1)
    heart.hold()
    caption, images = heart.picker()
    on, off = f'classic_light_heart_on_{half}', f'classic_light_heart_off_{half}'  # Classic's own, not Now Playing's
    assert caption == '1 Heart' and images == hearts(1, on, off)
    heart.key(KEY_NEXT)
    assert heart.picker() == ('2 Hearts', hearts(2, on, off))
    out = ui.lookup(heart.win, 'rate_out', 0)
    assert out not in ui.hidden and out not in ui.dull  # a tap outside the panel reaches it
    assert ui.handler(out, EVT_CLICK)() == STOP and heart.picker() is not None  # the opening hold's release
    assert heart.tap(out) == STOP
    assert heart.picker() is None and heart.kept() == 1 and out in ui.hidden and out in ui.dull


def test_classic_s_hearts_are_set_only_when_they_change(fw, ui, song, mcl):
    Config(fw, THEME=b'1')
    heart = Heart(fw, ui, song, mcl, kept=2)
    heart.hold()
    sets = len(fw.calls('image_base_set_image'))
    heart.key(KEY_NEXT)  # one heart changes
    assert len(fw.calls('image_base_set_image')) == sets + 1


def test_the_picker_goes_with_its_window(fw, ui, song, mcl, st):
    heart = Heart(fw, ui, song, mcl, kept=1)
    heart.hold()
    ui.close(heart.win)
    assert not st('rate_on', C.c_void_p).value and not st('rate_win', C.c_void_p).value
    assert not ui.pending('rate_tick') and not ui.pending('rate_long')


def test_a_window_closed_mid_hold_opens_nothing(fw, ui, song, mcl, st):
    heart = Heart(fw, ui, song, mcl, kept=1)
    ui.handler(heart.heart, EVT_POINTER_DOWN)()
    ui.close(heart.win)
    assert not ui.pending('rate_long') and not st('rate_on', C.c_void_p).value


def test_another_window_s_end_leaves_the_heart(fw, ui, song, mcl, st):
    heart = Heart(fw, ui, song, mcl, kept=1)
    assert fw.fn('ratings__rate_gone', C.c_int, C.c_void_p, C.c_void_p)(0x1234, None) == 0
    assert st('rate_win', C.c_void_p).value == heart.win and ui.pending('rate_tick')


@pytest.mark.parametrize('kept', [4, 0])
@in_fork
def test_five_hearts_are_a_my_fav_through_the_heart_s_own_click(fw, ui, song, mcl, kept):
    heart = Heart(fw, ui, song, mcl, kept=kept)
    log = (C.c_long * 3)()
    stock_stub(FAV_CLICK, 0, log)
    heart.hold()
    for _ in range(5 - kept):
        heart.key(KEY_NEXT)
    heart.key(KEY_CENTER)
    assert list(log[:2]) == [Heart.CTX, 0]  # stock's toggle, with its own context
    assert heart.kept() == 0 and heart.copy_due()  # 5 is My Fav's, not kept here


@in_fork
def test_fewer_hearts_on_a_my_fav_take_it_out(fw, ui, song, mcl):
    heart = Heart(fw, ui, song, mcl, fav=True)
    log = (C.c_long * 3)()
    stock_stub(FAV_CLICK, 0, log)
    heart.hold()
    heart.key(KEY_PREV)
    heart.key(KEY_CENTER)
    assert log[0] == Heart.CTX and heart.kept() == 4


@in_fork
def test_a_tap_on_the_heart_goes_to_the_card_s_copy(fw, ui, song, mcl):
    """docs/internals.md: the copy on the card names My Fav's songs too; a tap changes no rating kept here."""
    heart = Heart(fw, ui, song, mcl)
    log = (C.c_long * 3)()
    stock_stub(FAV_CLICK, 0, log)
    ui.handler(heart.heart, EVT_POINTER_DOWN)()
    ui.handler(heart.heart, EVT_CLICK)()
    assert log[0] == Heart.CTX and heart.kept() == 0 and heart.copy_due()


@in_fork
@pytest.mark.parametrize('fav, kept, key, told', [(False, 4, KEY_NEXT, b'1'), (True, 0, KEY_PREV, b'0')])
def test_five_hearts_or_none_on_an_app_synced_song_are_told_to_the_app(fw, ui, song, mcl, fav, kept, key, told):
    path = b'/mnt/mmc/Jellyfin/A/now.flac'
    heart = Heart(fw, ui, song, mcl, fav=fav, path=path, table=ratings((listen_key(path), kept)) if kept else None)
    log = (C.c_long * 3)()  # kept: the stand-in writes to it at the press
    stock_stub(FAV_CLICK, 0, log)
    favdir_card(fw, heart.files.files)
    heart.hold()
    heart.key(key)
    heart.key(KEY_CENTER)
    assert heart.files.files['/mnt/mmc/.jf/fav.log'] == b'\npath\t' + told + b'\t' + path + b'\n'


@in_fork
def test_a_tap_is_stock_s_toggle_and_forgets_the_kept_hearts(fw, ui, song, mcl):
    heart = Heart(fw, ui, song, mcl, kept=3)
    log = (C.c_long * 3)()
    stock_stub(FAV_CLICK, 0, log)
    event = C.create_string_buffer(0x40)
    ui.handler(heart.heart, EVT_CLICK)(C.addressof(event))
    assert list(log[:2]) == [Heart.CTX, C.addressof(event)]
    assert heart.kept() == 0 and heart.copy_due() and heart.badge() is None


@in_fork
def test_a_tap_on_a_tidal_track_s_heart_is_stock_s_and_leaves_the_kept_rating_alone(fw, ui, song, mcl):
    """Not a card app's song (app_fav -1), so stock's toggle; a stream has no rating here to forget."""
    heart = Heart(fw, ui, song, mcl, kept=3)  # the record's path has hearts kept: they stay
    fw.mock('tk_str_start_with', lambda s, p, *_: C.string_at(s).startswith(C.string_at(p)))
    log = (C.c_long * 3)()
    stock_stub(FAV_CLICK, 0, log)
    tidal_id = C.create_string_buffer(b'12345678')
    C.c_void_p.from_address(heart.track + O['REC_TIDAL_ID']).value = C.addressof(tidal_id)
    mcl.type = 0xf1
    event = C.create_string_buffer(0x40)
    assert ui.handler(heart.heart, EVT_CLICK)(C.addressof(event)) == 0
    assert list(log[:2]) == [Heart.CTX, C.addressof(event)]
    assert heart.kept() == 3 and ui.image[heart.heart] == 'play_unfav' and not ui.toasts


@in_fork
def test_the_heart_on_a_card_app_s_streamed_song_is_the_app_s(fw, ui, song, mcl):
    """A song of an app's URL queue whose line named an item (tidal.c app_fav): the press goes to the app's
    fav.log and the heart flips at once in stock's Tidal images, stock's click (Tidal's API) never run."""
    heart = Heart(fw, ui, song, mcl)
    log = (C.c_long * 3)()
    stock_stub(FAV_CLICK, 0, log)
    assert urls_play(fw, heart.files, HEARTS) == 1
    tidal_id = C.create_string_buffer(b'app:1:0')  # its line said a favourite
    C.c_void_p.from_address(heart.track + O['REC_TIDAL_ID']).value = C.addressof(tidal_id)
    mcl.type = 0xf1
    assert ui.handler(heart.heart, EVT_CLICK)() == 0 and ui.image[heart.heart] == 'tidal_fav_rm'
    assert ui.handler(heart.heart, EVT_CLICK)() == 0 and ui.image[heart.heart] == 'tidal_fav_add'
    assert heart.files.files['/mnt/mmc/.a/fav.log'] == b'\nitem\t0\tid-a\n\nitem\t1\tid-a\n'
    assert not log[0] and not ui.toasts


@in_fork
def test_an_app_s_streamed_song_without_an_item_has_no_heart(fw, ui, song, mcl):
    """Its line named no item: the press says so and never reaches stock's click, which would call Tidal."""
    heart = Heart(fw, ui, song, mcl)
    log = (C.c_long * 3)()
    stock_stub(FAV_CLICK, 0, log)
    urls_play(fw, heart.files, HEARTS)
    tidal_id = C.create_string_buffer(b'app:1:2')
    C.c_void_p.from_address(heart.track + O['REC_TIDAL_ID']).value = C.addressof(tidal_id)
    mcl.type = 0xf1
    assert ui.handler(heart.heart, EVT_CLICK)() == 0
    assert not log[0] and ui.toasts == ['This app has no favourites'] and ui.image[heart.heart] == 'play_unfav'
    assert '/mnt/mmc/.a/fav.log' not in heart.files.files


@in_fork
def test_a_streamed_song_s_press_the_card_wont_take_says_so(fw, ui, song, mcl):
    heart = Heart(fw, ui, song, mcl)
    urls_play(fw, heart.files, HEARTS)
    tidal_id = C.create_string_buffer(b'app:1:1')
    C.c_void_p.from_address(heart.track + O['REC_TIDAL_ID']).value = C.addressof(tidal_id)
    mcl.type = 0xf1
    fw.mock('fw_fopen', lambda *_: 0)
    assert ui.handler(heart.heart, EVT_CLICK)() == 0
    assert ui.image[heart.heart] == 'play_unfav' and ui.toasts == ['Favourite not saved']


@in_fork
@pytest.mark.parametrize('fav, told', [(True, b'1'), (False, b'0')])
def test_the_heart_on_a_song_an_app_synced_is_stock_s_and_told_to_the_app(fw, ui, song, mcl, fav, told):
    """A song in a card app's favdir (q2-jellyfin's Jellyfin): stock's My Fav toggle as ever, then the
    favourite as it now is goes to the app's fav.log."""
    path = b'/mnt/mmc/Jellyfin/A/now.flac'
    heart = Heart(fw, ui, song, mcl, path=path)
    log = (C.c_long * 3)()
    stock_stub(FAV_CLICK, 0, log)
    favdir_card(fw, heart.files.files)
    heart.fav = fav  # stock's toggle has made it so
    assert ui.handler(heart.heart, EVT_CLICK)() == 0 and log[0] == Heart.CTX
    assert heart.files.files['/mnt/mmc/.jf/fav.log'] == b'\npath\t' + told + b'\t' + path + b'\n'


def test_a_full_ratings_table_says_so(fw, ui, song, mcl):
    heart = Heart(fw, ui, song, mcl, table=b''.join(struct.pack('<I', (i + 1) << 3 | 1) for i in range(RATE_SLOTS)))
    heart.hold()
    heart.key(KEY_NEXT)
    heart.key(KEY_CENTER)
    assert ui.toasts == ['Ratings are full'] and heart.kept() == 0


def test_a_rating_that_cannot_be_written_says_so(fw, ui, song, mcl):
    heart = Heart(fw, ui, song, mcl, kept=2)
    heart.files.fail_rename = True
    heart.hold()
    heart.key(KEY_NEXT)
    heart.key(KEY_CENTER)
    assert ui.toasts == ['Rating not saved'] and heart.kept() == 2 and heart.badge() == '2'


@in_fork
def test_a_favourite_lowered_while_the_rating_can_t_be_kept_stays_one(fw, ui, song, mcl):
    heart = Heart(fw, ui, song, mcl, fav=True)
    log = (C.c_long * 3)()
    stock_stub(FAV_CLICK, 0, log)
    heart.files.fail_rename = True
    heart.hold()
    heart.key(KEY_PREV)
    heart.key(KEY_CENTER)
    assert ui.toasts == ['Rating not saved'] and heart.kept() == 0 and not any(log)  # stock's toggle not asked


# An album's rating, from the queue menu of an artist's albums.
QM_ALBUM, CLASS_ARTIST_ALBUMS = 2, O['CLASS_ARTIST_ALBUMS']


def album_menu(fw, ui, song, st, qm, album_id=0xa1b0):
    """The queue menu on row 1 of an artist's albums tab, that row's album_id album_id."""
    rows = [song(b'/m/x.flac', album=b'X'), song(b'/m/y.flac', album=b'Y')]
    fw.var('fw_ctx_p_deque_showlist', C.c_uint).value = ui.deques.new(rows)
    ids = (C.c_uint * 2)(0x77, album_id)
    qm('qm_kind').value, qm('qm_cls', C.c_uint).value = QM_ALBUM, CLASS_ARTIST_ALBUMS
    st('qm_rows', C.c_uint).value, st('qm_idx', C.c_uint).value = 2, 1
    qm('qm_hash', C.c_uint).value = fw.fn('rec_hash', C.c_uint, C.c_void_p)(rows[1])
    qm('qm_browse', C.c_uint).value = fw.fn('queue_menu__browse_hash', C.c_uint)()
    st('art_ids', C.c_void_p).value, st('art_n', C.c_uint).value = C.addressof(ids), 2
    win = ui.new('window_create', 0, 0, 0, 0, 0)
    return win, ids  # the caller holds ids while st.art_ids points into it


def test_an_album_s_rating_is_kept_apart_from_its_songs(fw, ui, song, st, qm):
    files = Files(fw)
    win, ids = album_menu(fw, ui, song, st, qm)
    show = fw.fn('rate_show', C.c_int, C.c_void_p, C.c_int, C.c_int, C.c_uint)
    assert show(win, 4, 1, 0xa1b0) == 1 and show(win, 2, 1, 0xa1b0) == 0  # one picker at a time
    key = fw.fn('rate_key', C.c_int, C.c_void_p, C.c_uint)
    key(win, KEY_NEXT)
    key(win, KEY_CENTER)
    kept = fw.fn('rate_kept', C.c_int, C.c_int, C.c_uint)
    assert kept(1, 0xa1b0) == 5 and kept(0, 0xa1b0) == 0 and RATINGS not in files.files
    assert ALBUM_RATINGS in files.files


class TestRatingSlots(faults.NoRoom):
    def test_an_import_keeps_its_index_and_can_lose_it_while_growing(self, fw):
        Files(fw)
        add = fw.fn('ratings__rc_rate', C.c_int, C.c_int, C.c_uint, C.c_int)
        kept = fw.fn('rate_kept', C.c_int, C.c_int, C.c_uint)
        assert kept(0, 8) == 0  # load the table and build its empty index
        failed = faults.failed(fw)
        faults.arm(fw, calloc_from=1)
        for i in range(1, 65):
            assert add(0, i * 8, 3) and kept(0, i * 8) == 3
        assert faults.failed(fw) == failed  # no rebuild per line
        faults.arm(fw, realloc=2)
        assert add(0, 65 * 8, 4) and faults.failed(fw) == failed + 1
        faults.arm(fw)
        assert kept(0, 65 * 8) == 4 and kept(0, 8) == 3

    @pytest.mark.parametrize('no_index', [False, True])
    def test_a_hole_before_a_match_is_only_taken_for_a_missing_key(self, fw, no_index):
        words = [0x101, 0, 0x203, 0x204] + [0] * (RATE_SLOTS - 4)
        Files(fw, {RATINGS: struct.pack(f'<{RATE_SLOTS}I', *words)})
        assert fw.fn('ratings__rates', C.c_void_p, C.c_int)(0)  # load the table before failing the index
        slot = fw.fn('ratings__rate_slot', C.c_int, C.c_int, C.c_uint, C.c_int)
        failed = faults.failed(fw)
        if no_index:
            faults.arm(fw, calloc_from=1)
        assert slot(0, 0x201, 1) == 2  # first matching slot, ignoring the heart bits
        assert slot(0, 0x300, 0) == -1
        assert slot(0, 0x300, 1) == 1
        assert (faults.failed(fw) > failed) == no_index


def test_a_lookup_answers_as_the_linear_rule_over_duplicate_keys_before_and_after_a_keep(fw):
    """rate_slot's index: over random tables whose keys repeat with hearts that differ, the lookup finds the slot a
    scan would, free or not, and rate_kept the hearts there, before and after rate_keep changes a table."""
    rng = random.Random(9)
    bases = [0] + [rng.getrandbits(32) & ~7 for _ in range(24)]
    paths = [RATINGS, ALBUM_RATINGS, ARTIST_RATINGS]
    tables = [[rng.choice(bases) | rng.randrange(1, 8) if rng.random() < 0.6 else 0 for _ in range(RATE_SLOTS)]
              for _ in paths]
    files = Files(fw, {path: struct.pack(f'<{RATE_SLOTS}I', *words) for path, words in zip(paths, tables)})
    slot = fw.fn('ratings__rate_slot', C.c_int, C.c_int, C.c_uint, C.c_int)
    kept = fw.fn('rate_kept', C.c_int, C.c_int, C.c_uint)
    keep = fw.fn('rate_keep', C.c_int, C.c_int, C.c_uint, C.c_int)
    changes = [(bases[3] | 2, 2), (bases[3] | 5, 0), (bases[7] | 1, 4), (rng.getrandbits(32), 3), (bases[0] | 6, 1)]
    keys = [b | h for b in bases for h in range(8)] + [rng.getrandbits(32) for _ in range(40)] + [k for k, _ in changes]

    def linear(words, key, free):  # the scan's rule: the first matching word, else the first free one
        first = next((i for i, w in enumerate(words) if w and (w ^ key) < 8), -1)
        if first >= 0 or not free:
            return first
        return next((i for i, w in enumerate(words) if not w), -1)

    def check():
        for k, path in enumerate(paths):
            words = list(struct.unpack(f'<{RATE_SLOTS}I', files.files[path]))
            for key in keys:
                assert [slot(k, key, free) for free in (0, 1)] == [linear(words, key, free) for free in (0, 1)]
                i = linear(words, key, 0)
                n = words[i] & 7 if i >= 0 else 0
                assert kept(k, key) == (n if n <= 4 + (k != 0) else 0)

    check()  # the index is built by these lookups
    for k in range(3):
        for key, n in changes:
            assert keep(k, key, n) in (0, 1)
    check()  # after the keeps: the index is rebuilt, with the same answers


@pytest.mark.parametrize('album, table', [(0, RATINGS), (1, ALBUM_RATINGS), (2, '/mnt/data/ringnav-artist-ratings')])
def test_a_rating_is_written_beside_its_table_then_renamed_over_it(fw, album, table):
    """Hearts can't be made again from the music, so their table is never the file opened for writing: a power cut
    in the write leaves the last table whole."""
    Files(fw)
    assert fw.fn('rate_keep', C.c_int, C.c_int, C.c_uint, C.c_int)(album, 0xa1b0, 4) == 1
    writes = [C.string_at(a[0]).decode() for _, a in fw.calls('fw_fopen') if b'w' in C.string_at(a[1])]
    renames = [(C.string_at(a[0]).decode(), C.string_at(a[1]).decode()) for _, a in fw.calls('fw_rename')]
    assert writes == [table + '.tmp'] and renames == [(table + '.tmp', table)]


@pytest.mark.parametrize('was, key_, added, removed', [(4, KEY_NEXT, 1, 0), (3, KEY_NEXT, 0, 0), (5, KEY_PREV, 0, 2)])
def test_an_album_s_fifth_heart_is_its_songs_my_fav(fw, ui, song, st, qm, was, key_, added, removed):
    """Five hearts make an album a favourite, so the picker's close puts its songs in My Fav, and the fifth taken
    off takes them out. Any other change of its hearts leaves My Fav alone."""
    Files(fw)
    win, ids = album_menu(fw, ui, song, st, qm)
    tracks = [song(b'/m/y/1.flac', album=b'Y'), song(b'/m/y/2.flac', album=b'Y')]
    fw.mock('getMusicByAlbumAndSonger', lambda *_: ui.deques[fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value]
            .extend(tracks) or 0)
    assert fw.fn('rate_show', C.c_int, C.c_void_p, C.c_int, C.c_int, C.c_uint)(win, was, 1, 0xa1b0) == 1
    key = fw.fn('rate_key', C.c_int, C.c_void_p, C.c_uint)
    key(win, key_)
    key(win, KEY_CENTER)
    assert [(a[0], a[1]) for _, a in fw.calls('batch_add_file')] == [(0xf001, 0xf00a)] * added
    assert len(fw.calls('deleteMusicFromFav')) == removed


@pytest.mark.parametrize('leave', ['return', 'not saved'])
def test_an_album_s_hearts_turned_to_and_not_kept_change_nothing(fw, ui, song, st, qm, leave):
    """docs/internals.md: Return closes unsaved; a failed write puts the slot back and says so."""
    files = Files(fw)
    win, ids = album_menu(fw, ui, song, st, qm)
    track = song(b'/m/y/1.flac', album=b'Y')
    fw.mock('getMusicByAlbumAndSonger', lambda *_: ui.deques[fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value]
            .append(track) or 0)
    assert fw.fn('rate_show', C.c_int, C.c_void_p, C.c_int, C.c_int, C.c_uint)(win, 4, 1, 0xa1b0) == 1
    files.fail_rename = leave == 'not saved'
    key = fw.fn('rate_key', C.c_int, C.c_void_p, C.c_uint)
    key(win, KEY_NEXT)
    key(win, KEY_RETURN if leave == 'return' else KEY_CENTER)
    assert ui.toasts == ([] if leave == 'return' else ['Rating not saved'])
    assert fw.fn('rate_kept', C.c_int, C.c_int, C.c_uint)(1, 0xa1b0) == 0 and ALBUM_RATINGS not in files.files
    assert not fw.calls('batch_add_file')


def test_an_album_no_longer_under_the_picker_is_not_rated(fw, ui, song, st, qm):
    files = Files(fw)
    win, ids = album_menu(fw, ui, song, st, qm)
    fw.fn('rate_show', C.c_int, C.c_void_p, C.c_int, C.c_int, C.c_uint)(win, 4, 1, 0xa1b0)
    ui.new('window_create', 0, 0, 0, 0, 0)  # another page over it
    fw.fn('rate_key', C.c_int, C.c_void_p, C.c_uint)(win, KEY_CENTER)
    assert ui.toasts == ['Album changed'] and not files.files


def test_an_album_whose_row_changed_is_not_rated(fw, ui, song, st, qm):
    files = Files(fw)
    win, ids = album_menu(fw, ui, song, st, qm, album_id=0xb2c0)  # the row now holds another album
    fw.fn('rate_show', C.c_int, C.c_void_p, C.c_int, C.c_int, C.c_uint)(win, 4, 1, 0xa1b0)
    fw.fn('rate_key', C.c_int, C.c_void_p, C.c_uint)(win, KEY_CENTER)
    assert ui.toasts == ['Album changed'] and not files.files


# Chapters.
def ffmetadata(*chapters):
    """ffmpeg's -f ffmetadata output: (start seconds, title) chapters, an empty title untitled."""
    rows = b''.join(b'[CHAPTER]\nTIMEBASE=1/1000\nSTART=%d\nEND=%d\n%s' % (s * 1000, s * 1000 + 1, b'title=%s\n' % t if t else b'')
                    for s, t in chapters)
    return b';FFMETADATA1\ntitle=The Book\n' + rows


class Book:
    """ffmpeg behind chapters.c's pipe2 and fork: its output in one read, then its exit; the playing track,
    the player's place in it, and its seeks."""
    def __init__(self, fw, ui, song, mcl, path=b'/mnt/mmc/Audiobooks/book.m4b', output=b'', status=0, cue=0, end=0,
                 files=None):
        self.fw, self.ui, self.output, self.status, self.chunks = fw, ui, output, status, [output]
        self.killed, self.waits, self.closed = [], [], []
        self.errno = C.c_int(0)
        def pipe2(p, flags, *_):
            C.cast(p, C.POINTER(C.c_int))[0], C.cast(p, C.POINTER(C.c_int))[1] = 5, 6
        def read(fd, buf, n, *_):
            if not self.chunks:
                return 0
            chunk = self.chunks.pop(0)
            C.memmove(buf, chunk, len(chunk))
            return len(chunk)
        def waitpid(pid, status, options, *_):
            self.waits.append(options)
            C.cast(status, C.POINTER(C.c_int))[0] = self.status
            return 123
        fw.mock('chapter_pipe2', pipe2)
        fw.mock('fw_fork', lambda *_: 123)
        fw.mock('fw_read', read)
        fw.mock('fw_waitpid', waitpid)
        fw.mock('fw_close', lambda fd, *_: self.closed.append(fd))
        fw.mock('chapter_kill', lambda pid, sig, *_: self.killed.append((pid, sig)))
        fw.mock('fw___errno_location', lambda *_: C.addressof(self.errno))
        files = files or {path: b'\0' * 64}  # no moov: no index to fit
        self.files = Files(fw, {k.decode() if isinstance(k, bytes) else k: v for k, v in files.items()})
        self.track = song(path, b'Book', cue=cue, end=end)
        fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = ui.deques.new([self.track])
        mcl.type, mcl.pos = LIBRARY, 0
        self.at, self.state = 0, 2
        fw.mock('player_playtime_and_length', lambda sec, total, *_: C.c_int.from_address(sec).__setattr__('value', self.at))
        fw.mock('mclGetPlayStatus', lambda *_: self.state)

    def open(self):
        self.fw.fn('chapters_open', None, C.c_void_p)(self.track)
        return self.ui.top() if self.ui.windows else None

    def selected(self, page):
        return self.ui.props.get((self.ui.view(page), '_ringnav_index'))


def test_chapters_load_then_list_with_their_times(fw, ui, song, mcl):
    book = Book(fw, ui, song, mcl, output=ffmetadata((0, b'Opening'), (754, b''), (3725, b'Caf\xc3\xa9')))
    book.at = 800
    page = book.open()
    assert ui.name[page] == 'chapters_page' and 'Loading chapters…' in ui.shown(page)
    assert [ms for _, ms in ui.pending('chapter_poll')] == [50]
    assert ui.fire('chapter_poll') == 0 and not ui.pending('chapter_poll')
    assert ui.rows(page) == [('Opening', '0:00:00'), ('Chapter 2', '0:12:34'), ('Café', '1:02:05')]
    assert book.selected(page) == 1  # the chapter playing


@pytest.mark.parametrize('at, playing', [(0, 0), (753, 0), (754, 1), (3724, 1), (3725, 2), (9999, 2)])
def test_chapters_open_on_the_one_playing(fw, ui, song, mcl, at, playing):
    book = Book(fw, ui, song, mcl, output=ffmetadata((0, b'One'), (754, b'Two'), (3725, b'Three')))
    book.at = at
    page = book.open()
    ui.fire('chapter_poll')
    assert book.selected(page) == playing


def test_chapters_poll_until_ffmpeg_ends(fw, ui, song, mcl):
    book = Book(fw, ui, song, mcl, output=ffmetadata((0, b'One')))
    book.chunks = []  # nothing written yet, and the pipe still open
    fw.mock('fw_read', lambda *_: (book.errno.__setattr__('value', 11), -1)[1])  # EAGAIN
    fw.mock('fw_waitpid', lambda *_: 0)  # still running
    page = book.open()
    assert ui.fire('chapter_poll') == REPEAT and 'Loading chapters…' in ui.shown(page)


@pytest.mark.parametrize('output, status, message', [(b';FFMETADATA1\ntitle=x\n', 0, 'No embedded chapters'),
                                                     (b'', 256, 'Could not read chapters')])
def test_chapters_none_or_unreadable_say_so(fw, ui, song, mcl, output, status, message):
    book = Book(fw, ui, song, mcl, output=output, status=status)
    page = book.open()
    ui.fire('chapter_poll')
    assert message in ui.shown(page) and ui.rows(page) == []


def test_a_cue_track_s_chapters_are_on_its_own_clock(fw, ui, song, mcl):
    chapters = [(0, b'Intro'), (300, b'A'), (900, b''), (1500, b'C'), (1800, b'D'), (2400, b'E')]
    book = Book(fw, ui, song, mcl, output=ffmetadata(*chapters), cue=600, end=1800)
    page = book.open()
    ui.fire('chapter_poll')
    # the one playing at its start shows at 0:00, earlier ones go, and so do those from its end on
    assert ui.rows(page) == [('A', '0:00:00'), ('Chapter 3', '0:05:00'), ('C', '0:15:00')]


def test_a_spoken_mp3_opens_chapters(fw, ui, song, mcl):
    fw.mock('tk_str_start_with', lambda s, prefix, *_: C.string_at(s).startswith(C.string_at(prefix)))
    page = Book(fw, ui, song, mcl, path=b'/mnt/mmc/Podcasts/show.mp3', output=ffmetadata((0, b'One'))).open()
    ui.fire('chapter_poll')
    assert ui.rows(page) == [('One', '0:00:00')]


def test_a_song_has_no_chapters(fw, ui, song, mcl):
    fw.mock('tk_str_start_with', lambda s, prefix, *_: C.string_at(s).startswith(C.string_at(prefix)))
    assert Book(fw, ui, song, mcl, path=b'/mnt/mmc/Music/song.mp3').open() is None and not fw.calls('fw_fork')


def test_a_book_too_long_for_ram_says_so(fw, ui, song, mcl):
    samples = 2 ** 20  # 28 MB of index against 20 MB free
    stsz = box(b'stsz', struct.pack('>3I', 0, 0, samples))
    mp4 = box(b'moov', box(b'trak', box(b'mdia', box(b'minf', box(b'stbl', stsz)))))
    path = b'/mnt/mmc/Audiobooks/long.m4b'
    book = Book(fw, ui, song, mcl, path=path, files={path: mp4, '/proc/meminfo': b'MemAvailable:   20000 kB\n'})
    assert book.open() is None and ui.toasts == ['Too long to read chapters on the Q2'] and not fw.calls('fw_fork')


class TestChapters(faults.NoRoom):
    def test_chapters_can_retry_after_running_out_of_memory(self, fw, ui, song, mcl):
        book = Book(fw, ui, song, mcl, output=ffmetadata((0, b'One')))
        faults.arm(fw, calloc_from=1)
        assert book.open() is None and ui.toasts == ['Could not read chapters']
        assert not fw.calls('fw_fork') and not ui.pending('chapter_poll')
        faults.arm(fw)
        page = book.open()
        ui.fire('chapter_poll')
        assert ui.rows(page) == [('One', '0:00:00')]
        ui.close(page)


def test_chapters_open_once(fw, ui, song, mcl):
    book = Book(fw, ui, song, mcl, output=ffmetadata((0, b'One')))
    book.open()
    book.open()
    assert len(ui.windows) == 1 and len(fw.calls('fw_fork')) == 1


def test_chapters_without_a_page_reap_ffmpeg(fw, ui, song, mcl, st):
    book = Book(fw, ui, song, mcl, output=ffmetadata((0, b'One')))
    fw.mock('window_create', lambda *_: 0)
    assert book.open() is None
    assert book.killed == [(123, 9)] and book.waits == [0]  # killed, then waited for: no zombie
    assert not st('ch', C.c_void_p).value and not ui.pending('chapter_poll')


def test_chapters_without_a_poll_close_their_page_and_reap_ffmpeg(fw, ui, song, mcl, st):
    book = Book(fw, ui, song, mcl, output=ffmetadata((0, b'One')))
    fw.mock('timer_add', lambda *_: 0)  # no timer to be had
    book.open()
    assert ui.backs == 1 and book.killed == [(123, 9)] and book.waits == [0] and not st('ch', C.c_void_p).value


def test_chapters_closed_while_loading_end_ffmpeg_and_free_on_the_next_poll(fw, ui, song, mcl, st):
    book = Book(fw, ui, song, mcl, output=ffmetadata((0, b'One')))
    ui.close(book.open())
    assert book.killed == [(123, 9)] and st('ch', C.c_void_p).value  # the poll still owns it
    assert ui.fire('chapter_poll') == 0 and not st('ch', C.c_void_p).value
    book.open()
    assert len(ui.windows) == 1  # and it opens again


def test_chapters_closed_once_loaded_free_at_once(fw, ui, song, mcl, st):
    book = Book(fw, ui, song, mcl, output=ffmetadata((0, b'One')))
    page = book.open()
    ui.fire('chapter_poll')
    ui.close(page)
    assert not book.killed and not st('ch', C.c_void_p).value


@pytest.mark.parametrize('state', [2, 3])
def test_a_chapter_row_seeks_there_and_goes_back(fw, ui, song, mcl, st, state):
    book = Book(fw, ui, song, mcl, output=ffmetadata((0, b'One'), (95, b'Two')))
    book.state = state
    page = book.open()
    ui.fire('chapter_poll')
    ui.click(page, 1)
    assert ui.backs == 1 and st('scrub_to').value == 95
    if state == 2:  # playing: the player's own seek
        assert [c[1][0] for c in fw.calls('player_seek_time')] == [95]
    else:  # paused: the file's second, waiting for Play
        assert [c[1][0] for c in fw.calls('mclSetSeek')] == [95]


def test_a_cue_track_s_chapter_seeks_in_the_file(fw, ui, song, mcl):
    book = Book(fw, ui, song, mcl, output=ffmetadata((0, b'A'), (700, b'B')), cue=600)
    book.state = 3
    page = book.open()
    ui.fire('chapter_poll')
    ui.click(page, 1)  # B, 100 s into the track
    assert [c[1][0] for c in fw.calls('mclSetSeek')] == [700]


def test_a_chapter_pick_before_the_first_poll_keeps_the_previous_tracks_pending_place(fw, ui, song, mcl, st):
    book = Book(fw, ui, song, mcl, output=ffmetadata((0, b'One'), (95, b'Two')), end=600)
    # The whole file was waiting to resume when its first CUE track started.
    st('rs_key', C.c_uint).value = file_key(field(book.track, 'path'))
    st('rs_long').value, st('rs_pending').value = 1, 900
    page = book.open()
    ui.fire('chapter_poll')
    ui.click(page, 1)
    assert [c[1][0] for c in fw.calls('player_seek_time')] == [95]
    assert st('rs_sec').value == 0 and st('rs_pending').value == 900


@pytest.mark.parametrize('change', ['stopped', 'track', 'first chapter', 'later chapter'])
def test_a_chapter_row_only_goes_back_once_the_book_is_not_playing(fw, ui, song, mcl, change):
    book = Book(fw, ui, song, mcl, output=ffmetadata((0, b'One'), (95, b'Two')))
    page = book.open()
    ui.fire('chapter_poll')
    queue = ui.deques[fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value]
    if change == 'stopped':
        book.state = 1
    elif change == 'track':
        mcl.pos = 1  # another track on
        queue.append(song(b'/m/next.flac'))
    else:
        # The queue changed to a CUE track at the same index and path.
        cue, end = (0, 600) if change == 'first chapter' else (600, 0)
        queue[0] = song(field(book.track, 'path'), cue=cue, end=end)
    ui.click(page, 1)
    assert ui.backs == 1 and not fw.calls('player_seek_time') and not fw.calls('mclSetSeek')


# Tidal Downloads, and a card app's local songs.
class Card(Files):
    """The card: files with their mtimes, its listings as stock's toolsLoadDirectory gives them (audio files, and
    a folder in Tidal's), and access. Its records come from the test's own song, so none shares another's room."""
    def __init__(self, fw, ui, song, songs):
        super().__init__(fw, {p.decode(): b'x' for p in songs})
        self.fw, self.ui, self.mtime = fw, ui, dict(songs)
        self.records = {p: song(p) for p in songs if p.endswith((b'.flac', b'.m4a'))}
        self.folder = song(b'/mnt/mmc/.tidal/old', kind=4)
        fw.mock('toolsLoadDirectory', self.listing)
        fw.mock('fw___xstat', self.stat)
        fw.mock('fw_access', lambda p, *_: 0 if C.string_at(p).decode() in self.files else -1)
        self.ents, self.dirs = [], {}
        fw.mock('fw_opendir', self.opendir)
        fw.mock('fw_readdir', self.readdir)
        fw.mock('fw_closedir', lambda d, *_: self.dirs.pop(d) and 0)

    def listing(self, path, *_):
        path = C.string_at(path)
        rows = [r for p, r in self.records.items() if (p.rsplit(b'/', 1)[0] or b'/') == path and p.decode() in self.files]
        rows += [self.folder] if path == TIDAL_DIR.encode() else []
        self.ui.deques[self.fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value].extend(rows)
        return len(rows)

    def stat(self, version, path, info, *_):
        path = C.string_at(path)
        if path not in self.mtime or path.decode() not in self.files:
            return -1
        C.c_uint.from_address(info + 64).value = self.mtime[path]
        return 0

    def opendir(self, path, *_):
        path = C.string_at(path).decode()
        names = [p[len(path) + 1:] for p in self.files if p.startswith(path + '/')]
        self.dirs[0x3100 + len(self.ents)] = names
        return 0x3100 + len(self.ents)

    readdir = dir_readdir

    def paths(self, queue):
        return [field(r, 'path') for r in queue]


DOWNLOAD_ALL = 'Download Playing Songs'  # Tidal Downloads' first row, while Download All isn't running
TIDAL_SONGS = {b'/mnt/mmc/.tidal/111-LOSSLESS Old One.flac': 100, b'/mnt/mmc/.tidal/222-HI_RES New One.flac': 300,
               b'/mnt/mmc/.tidal/333-HIGH Middle.m4a': 200}


def test_tidal_downloads_lists_newest_first_then_clear(fw, ui, song):
    card = Card(fw, ui, song, TIDAL_SONGS)
    call(fw, 'tidal_downloads')
    page = ui.top()
    assert ui.name[page] == 'tidal_downloads'
    assert ui.captions(page) == [DOWNLOAD_ALL, 'New One', 'Middle', 'Old One', 'Clear All Downloads…']  # no folder
    ui.click(page, 2)
    (queue, at, cls), = ui.played
    assert card.paths(queue) == sorted(TIDAL_SONGS, key=lambda p: -TIDAL_SONGS[p]) and at == 1 and cls == LIBRARY


@pytest.mark.parametrize('trim, clear', [(False, False), (True, False), (False, True)])
def test_an_open_downloads_page_follows_the_song_or_clear_when_a_save_finishes(fw, ui, song, trim, clear):
    tracks = {f'/mnt/mmc/.tidal/{i}-HIGH Song {i}.m4a'.encode(): i for i in range(1, 16)}
    newest = max(tracks, key=tracks.__getitem__)
    card = Card(fw, ui, song, tracks)
    del card.files[newest.decode()]
    call(fw, 'tidal_downloads')
    page = ui.top()
    view = ui.view(page)
    pitch = fw.fn('page_h', C.c_int, C.c_int)(48)
    row = 15 if clear else 9
    top = (row - 3) * pitch
    ui.props[view, '_ringnav_index'] = row
    C.c_int.from_address(view + O['SCROLL_Y']).value = top
    offsets = []
    fw.mock('scroll_view_set_offset', lambda w, x, y, *_: offsets.append((w, y)))
    card.files[newest.decode()] = b'new'
    if trim:
        del card.files[min(tracks, key=tracks.__getitem__).decode()]
    fw.var('tidal_revision', C.c_uint).value += 1
    refresh = fw.fn('tidal_refresh', None)
    fw.mock('window_manager_get_pointer_pressed', lambda *_: 1)
    refresh()
    assert ui.view(page) == view and not offsets  # never replace a row under a finger
    fw.mock('window_manager_get_pointer_pressed', lambda *_: 0)
    refresh()
    current = ui.view(page)
    assert current != view and ui.props[current, '_ringnav_index'] == row + 1
    assert ui.captions(page)[1] == 'Song 15'
    height = C.c_int.from_address(current + O['W_H']).value
    assert offsets == [(current, min(top + pitch, (17 - trim) * pitch - height))]
    assert bool(ui.pending('above_expire')) == (not clear)
    refresh()
    assert ui.view(page) == current  # the same completion is consumed only once
    ui.click(page, row + 1)
    if clear:
        assert ui.pending('td_show') and not ui.played
    else:
        (queue, at, cls), = ui.played
        assert card.paths(queue)[at] == b'/mnt/mmc/.tidal/6-HIGH Song 6.m4a'


@pytest.mark.parametrize('wait', ['another window in front', 'the window manager animating', 'the centre timer',
                                  'a gliding list', 'a library scan'])
def test_a_completed_save_waits_for_whatever_holds_the_list_then_replaces_it(fw, ui, song, st, stock_bytes, wait):
    """The rows stay while another window is in front, the window manager animates, the centre timer runs, the list
    glides or the library scans; when that ends, the same save replaces them."""
    card = Card(fw, ui, song, TIDAL_SONGS)
    newest = '/mnt/mmc/.tidal/222-HI_RES New One.flac'
    del card.files[newest]
    call(fw, 'tidal_downloads')
    page = ui.top()
    view = ui.view(page)
    ui.props[view, '_ringnav_index'] = 1
    before = [DOWNLOAD_ALL, 'Middle', 'Old One', 'Clear All Downloads…']
    after = [DOWNLOAD_ALL, 'New One', 'Middle', 'Old One', 'Clear All Downloads…']
    card.files[newest] = b'new'
    fw.var('tidal_revision', C.c_uint).value += 1
    if wait == 'a library scan':
        C.c_int.from_address(stock_bytes(O['SCAN_THREAD'])).value = 1
        done = C.c_int.from_address(stock_bytes(O['SCAN_DONE']))

    def hold(on):
        if wait == 'another window in front':
            if on:
                ui.new('window_create', 0, 0, 0, 0, 0)
            else:
                ui.close(ui.top())
        elif wait == 'the window manager animating':
            fw.mock('window_manager_is_animating', lambda *_: int(on))
        elif wait == 'the centre timer':
            st('center_timer').value = 7 if on else 0
        elif wait == 'a gliding list':
            C.c_void_p.from_address(view + O['VIEW_ANIMATOR']).value = 0x1234 if on else None
        else:
            done.value = int(not on)

    refresh = fw.fn('tidal_refresh', None)
    hold(True)
    refresh()
    assert ui.view(page) == view and ui.captions(page) == before
    hold(False)
    refresh()
    assert ui.view(page) != view and ui.captions(page) == after


class TestDownloadRefresh(faults.NoRoom):
    @pytest.mark.parametrize('failure', ['allocation', 'stat', 'missing folder'])
    def test_a_failed_refresh_keeps_the_rows_until_a_retry_of_the_same_save(self, fw, ui, song, failure):
        card = Card(fw, ui, song, TIDAL_SONGS)
        newest = '/mnt/mmc/.tidal/222-HI_RES New One.flac'
        del card.files[newest]
        call(fw, 'tidal_downloads')
        page = ui.top()
        view = ui.view(page)
        ui.props[view, '_ringnav_index'] = 1
        card.files[newest] = b'new'
        fw.var('tidal_revision', C.c_uint).value += 1
        refresh = fw.fn('tidal_refresh', None)
        failed = faults.failed(fw)
        if failure == 'allocation':
            faults.arm(fw, calloc_from=1)
        elif failure == 'stat':
            fw.mock('fw___xstat', lambda v, p, info, *_: -1 if C.string_at(p).endswith(b'Middle.m4a') else card.stat(v, p, info))
        else:
            fw.mock('toolsLoadDirectory', lambda *_: 0)  # no rows and the folder itself is missing
        refresh()
        assert faults.failed(fw) == failed + (failure == 'allocation')
        faults.arm(fw)
        fw.mock('fw___xstat', card.stat)
        fw.mock('toolsLoadDirectory', card.listing)
        refresh()  # no retry on every loop pass
        assert ui.view(page) == view and ui.captions(page)[1] == 'Middle'
        ui.click(page, 1)
        (queue, at, _), = ui.played
        assert card.paths(queue)[at].endswith(b'Middle.m4a')
        assert ui.pending('td_retry')[0][1] == 1000
        ui.fire('td_retry')
        refresh()
        assert ui.captions(page)[1:3] == ['New One', 'Middle']
        assert ui.props[ui.view(page), '_ringnav_index'] == 2 and ui.pending('above_expire')


def test_trimming_above_the_download_clears_the_count_and_an_empty_cache_replaces_the_list(fw, ui, song):
    card = Card(fw, ui, song, TIDAL_SONGS)
    newest = '/mnt/mmc/.tidal/222-HI_RES New One.flac'
    del card.files[newest]
    call(fw, 'tidal_downloads')
    page = ui.top()
    ui.props[ui.view(page), '_ringnav_index'] = 1
    revision = fw.var('tidal_revision', C.c_uint)
    refresh = fw.fn('tidal_refresh', None)
    card.files[newest] = b'new'
    revision.value += 1
    refresh()
    assert ui.pending('above_expire') and ui.props[ui.view(page), '_ringnav_index'] == 2
    del card.files[newest]
    revision.value += 1
    refresh()
    assert not ui.pending('above_expire') and ui.props[ui.view(page), '_ringnav_index'] == 1
    assert ui.captions(page)[1] == 'Middle'
    card.files.clear()
    fw.mock('toolsLoadDirectory', lambda *_: 0)
    fw.mock('fw_access', lambda p, *_: 0 if C.string_at(p) == TIDAL_DIR.encode() else -1)
    revision.value += 1
    refresh()
    assert ui.captions(page) == [DOWNLOAD_ALL] and not ui.pending('td_retry')


def test_tidal_downloads_by_title_puts_the_queue_in_the_same_order(fw, ui, song):
    Config(fw, TIDALTITLE=b'1')
    files = [b'/mnt/mmc/.tidal/30-HIGH Zed - apple.m4a', b'/mnt/mmc/.tidal/10-HIGH Apple Pie.m4a',
             b'/mnt/mmc/.tidal/20-LOSSLESS Ada - Beta.flac']
    card = Card(fw, ui, song, dict(zip(files, [1, 3, 2])))
    call(fw, 'tidal_downloads')
    page = ui.top()
    assert ui.captions(page) == [DOWNLOAD_ALL, 'Zed - apple', 'Apple Pie', 'Ada - Beta', 'Clear All Downloads…']
    ui.click(page, 3)
    (queue, at, cls), = ui.played
    assert card.paths(queue) == files and at == 2 and cls == LIBRARY


@pytest.mark.parametrize('names, shown', [
    (['10-HIGH Zed - Hold.m4a', '20-HIGH a-ha - Hold.m4a'], ['a-ha - Hold', 'Zed - Hold']),
    (['222-HIGH Echo.m4a', '111-HIGH Echo.m4a'], ['Echo', 'Echo'])], ids=['titles tie', 'displayed names tie'])
def test_tidal_downloads_by_title_breaks_a_tie_by_displayed_name_then_by_file(fw, ui, song, names, shown):
    """Songs of one title go by their displayed names (the file's, less its id and quality); those alike too, by
    their file names. Each pair is listed and dated the other way round: not listing order, not newest first."""
    Config(fw, TIDALTITLE=b'1')
    files = [f'{TIDAL_DIR}/{n}'.encode() for n in names]
    card = Card(fw, ui, song, dict(zip(files, [200, 100])))
    call(fw, 'tidal_downloads')
    page = ui.top()
    assert ui.captions(page) == [DOWNLOAD_ALL, *shown, 'Clear All Downloads…']
    ui.click(page, 1)
    (queue, at, cls), = ui.played
    assert card.paths(queue) == files[::-1] and at == 0 and cls == LIBRARY


def test_a_first_open_leaves_out_a_download_it_cannot_stat_and_lists_the_rest(fw, ui, song):
    old, unreadable, middle = TIDAL_SONGS  # a readable file on each side of the failure in the directory
    card = Card(fw, ui, song, TIDAL_SONGS)
    fw.mock('fw___xstat', lambda v, p, i, *_: -1 if C.string_at(p) == unreadable else card.stat(v, p, i))
    call(fw, 'tidal_downloads')
    page = ui.top()
    assert ui.captions(page) == [DOWNLOAD_ALL, 'Middle', 'Old One', 'Clear All Downloads…']
    ui.click(page, 2)
    (queue, at, cls), = ui.played
    assert card.paths(queue) == [middle, old] and at == 1 and cls == LIBRARY


def test_a_download_gone_from_the_card_does_not_play(fw, ui, song):
    card = Card(fw, ui, song, TIDAL_SONGS)
    call(fw, 'tidal_downloads')
    del card.files['/mnt/mmc/.tidal/333-HIGH Middle.m4a']
    ui.click(ui.top(), 2)
    assert not ui.played


def test_no_downloads_leaves_download_all_s_row(fw, ui, song):
    Card(fw, ui, song, {})
    call(fw, 'tidal_downloads')
    assert ui.captions(ui.top()) == [DOWNLOAD_ALL] and 'Tidal Downloads' in ui.shown(ui.top())


def tidal_queue(fw, ui, song, mcl, ids):
    """The queue playing as a Tidal page loads it (0xf1): a row an id."""
    rows, keep = [], []
    for tidal_id in ids:
        rows.append(song())
        keep.append(C.create_string_buffer(tidal_id))
        C.c_void_p.from_address(rows[-1] + O['REC_TIDAL_ID']).value = C.addressof(keep[-1])
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = ui.deques.new(rows)
    fw.mock('tk_str_start_with', lambda s, p, *_: C.string_at(s).startswith(C.string_at(p)))  # AWTK's
    mcl.type = 0xf1
    return keep


def test_download_all_s_row_starts_on_the_tidal_songs_playing_and_a_second_press_ends_it(fw, ui, song, mcl):
    Card(fw, ui, song, TIDAL_SONGS)
    keep = tidal_queue(fw, ui, song, mcl, [b'11', b'app:1:0', b'22', b''])  # a card app's song and a row with no id aren't Tidal's
    call(fw, 'tidal_downloads')
    page = ui.top()
    ui.click(page, 0)
    assert ui.captions(page)[0] == 'Downloading 1 of 2. Press to stop' and not ui.toasts
    assert fw.fn('tidal_busy', C.c_int)() == 1  # Smart Wi-Fi keeps the radio on between two songs
    ui.click(page, 0)
    assert ui.captions(page)[0] == DOWNLOAD_ALL and fw.fn('tidal_busy', C.c_int)() == 0


@pytest.mark.parametrize('kind, ids', [(0xf1, [b'app:1:0']), (0xf1, []), (LIBRARY, [b'11']), (1, [b'11'])])
def test_download_all_with_no_tidal_song_playing_says_what_to_do(fw, ui, song, mcl, kind, ids):
    Card(fw, ui, song, {})
    keep = tidal_queue(fw, ui, song, mcl, ids)
    mcl.type = kind
    call(fw, 'tidal_downloads')
    ui.click(ui.top(), 0)
    assert ui.toasts == ['Play a Tidal album or playlist first'] and ui.captions(ui.top()) == [DOWNLOAD_ALL]
    assert fw.fn('tidal_busy', C.c_int)() == 0


def test_download_all_s_row_goes_with_the_question_and_the_page(fw, ui, song, mcl, lists):
    Card(fw, ui, song, TIDAL_SONGS)
    call(fw, 'tidal_downloads')
    page = ui.top()
    assert lists('td_all', C.c_void_p).value
    ui.click(page, 4)
    ui.fire('td_show')
    assert not lists('td_all', C.c_void_p).value
    fw.fn('tidal_all_show', None)()  # Download All moving on meanwhile writes no row
    assert ui.rows(page)[0] == ('3 tracks', 'Keeps settings')
    ui.click(page, 1)
    ui.fire('td_show')
    assert ui.captions(page)[0] == DOWNLOAD_ALL and lists('td_all', C.c_void_p).value
    ui.close(page)
    assert not lists('td_all', C.c_void_p).value


def test_clear_all_asks_first_and_cancel_keeps_them(fw, ui, song):
    card = Card(fw, ui, song, TIDAL_SONGS)
    call(fw, 'tidal_downloads')
    page = ui.top()
    ui.click(page, 4)
    ui.fire('td_show')  # from a timer: the click's own list isn't rebuilt under it
    assert ui.rows(page) == [('3 tracks', 'Keeps settings'), ('Cancel', ''), ('Remove', '')]
    assert ui.props[(ui.view(page), '_ringnav_index')] == 1  # on Cancel
    ui.click(page, 1)
    ui.fire('td_show')
    assert ui.captions(page)[-1] == 'Clear All Downloads…' and len(card.files) == 3
    assert ui.props[(ui.view(page), '_ringnav_index')] == 4  # back on Clear


def test_return_on_the_question_is_cancel(fw, ui, song):
    """Return on the question is its Cancel, and only Return: another key is left to the page (Centre clicks the
    row selected, which is Cancel). On the list, Return leaves the page."""
    Card(fw, ui, song, TIDAL_SONGS)
    call(fw, 'tidal_downloads')
    page = ui.top()
    ui.click(page, 4)
    ui.fire('td_show')
    assert ui.key(page, KEY_CENTER) == 0 and not ui.pending('td_show') and len(ui.rows(page)) == 3
    assert ui.key(page, KEY_RETURN) == STOP and ui.backs == 0
    ui.fire('td_show')
    assert len(ui.rows(page)) == 5
    assert ui.key(page, KEY_RETURN) == STOP and ui.backs == 1  # on the list it leaves


def test_remove_clears_every_download(fw, ui, song):
    card = Card(fw, ui, song, {**TIDAL_SONGS, b'/mnt/mmc/.tidal/.cache-size': 1})
    call(fw, 'tidal_downloads')
    page = ui.top()
    ui.click(page, 4)
    ui.fire('td_show')
    ui.click(page, 2)
    ui.fire('td_show')
    assert list(card.files) == ['/mnt/mmc/.tidal/.cache-size']  # Keeps settings
    assert ui.captions(page) == [DOWNLOAD_ALL]


def test_one_download_is_a_track(fw, ui, song):
    """One download: Clear All asks first, its question counting "1 track", and the download stays on the card while
    it asks."""
    card = Card(fw, ui, song, {b'/mnt/mmc/.tidal/1-HIGH A.flac': 5})
    call(fw, 'tidal_downloads')
    ui.click(ui.top(), 2)
    ui.fire('td_show')
    assert ui.rows(ui.top())[0] == ('1 track', 'Keeps settings')
    assert list(card.files) == ['/mnt/mmc/.tidal/1-HIGH A.flac']


def test_leaving_the_page_drops_the_question(fw, ui, lists, song):
    Card(fw, ui, song, TIDAL_SONGS)
    call(fw, 'tidal_downloads')
    page = ui.top()
    ui.click(page, 4)
    ui.close(page)
    assert not ui.pending('td_show') and not lists('td_asking').value and not lists('td_list', C.c_void_p).value
    call(fw, 'tidal_downloads')
    assert ui.captions(ui.top())[-1] == 'Clear All Downloads…'


APP = b'/mnt/mmc/Deezer/Artist/Album'
APP_SONGS = {APP + b'/02 - Second [22].flac': 300, APP + b'/01 - First [11].flac': 100, APP + b'/03 - Third.flac': 200}


def test_a_card_app_s_album_lists_in_track_order(fw, ui, song):
    card = Card(fw, ui, song, APP_SONGS)
    assert fw.fn('songs_open', C.c_int, C.c_char_p, C.c_char_p, C.c_int)(APP + b'/', b'Album', 1) == 0
    page = ui.top()
    assert ui.name[page] == 'app_songs' and ui.captions(page) == ['01 - First', '02 - Second', '03 - Third']
    ui.click(page, 2)
    assert card.paths(ui.played[0][0]) == sorted(APP_SONGS) and ui.played[0][1:] == (2, LIBRARY)


def test_a_card_app_s_folder_lists_newest_first(fw, ui, song):
    Card(fw, ui, song, APP_SONGS)
    fw.fn('songs_open', C.c_int, C.c_char_p, C.c_char_p, C.c_int)(APP + b'/', b'Downloads', 0)
    assert ui.captions(ui.top()) == ['02 - Second', '03 - Third', '01 - First']


@pytest.mark.parametrize('name, row', [(b'/01 - First [11].flac', 0), (b'/03 - Third.flac', 2)])
def test_a_card_app_s_song_plays_its_folder_from_it(fw, ui, song, name, row):
    """A song plays its folder from it: the folder's first song and its last."""
    card = Card(fw, ui, song, APP_SONGS)
    fw.fn('songs_open', C.c_int, C.c_char_p, C.c_char_p, C.c_int)(APP + name, b'', 1)
    (queue, at, cls), = ui.played
    assert card.paths(queue) == sorted(APP_SONGS) and at == row and cls == LIBRARY and not ui.windows


def test_a_card_app_s_song_no_longer_there_says_so(fw, ui, song):
    Card(fw, ui, song, APP_SONGS)
    fw.fn('songs_open', C.c_int, C.c_char_p, C.c_char_p, C.c_int)(APP + b'/04 - Gone.flac', b'', 1)
    assert ui.toasts == ["It isn't on the card any more"] and not ui.played


@pytest.mark.parametrize('path', [b'', b'song.flac', b'/song.flac', b'/m/' + b'x' * 300])
def test_a_card_app_s_odd_path_opens_nothing(fw, ui, song, path):
    Card(fw, ui, song, {})
    assert fw.fn('songs_open', C.c_int, C.c_char_p, C.c_char_p, C.c_int)(path, b'', 1) == 0
    assert not ui.windows and not ui.played and not ui.toasts


def test_the_card_root_lists_as_a_folder(fw, ui, song):
    Card(fw, ui, song, {b'/a.flac': 1})
    fw.fn('songs_open', C.c_int, C.c_char_p, C.c_char_p, C.c_int)(b'/', b'Card', 0)
    assert ui.captions(ui.top()) == ['a']


def test_downloads_open_once(fw, ui, song):
    Card(fw, ui, song, TIDAL_SONGS)
    call(fw, 'tidal_downloads')
    fw.fn('songs_open', C.c_int, C.c_char_p, C.c_char_p, C.c_int)(APP + b'/', b'Album', 1)
    assert len(ui.windows) == 1


# The card as a tree of folders, for the pages that look at it.
class Disk(Files):
    """Files by path (a folder is what holds one, or one of folders); opendir lists a folder's names, a folder's
    with d_type 4, and access finds either."""
    def __init__(self, fw, files=None, folders=()):
        super().__init__(fw, dict(files or {}))
        self.folders, self.ents, self.dirs = set(folders), [], {}
        fw.mock('fw_opendir', self.opendir)
        fw.mock('fw_readdir', self.readdir)
        fw.mock('fw_closedir', lambda d, *_: self.dirs.pop(d) and 0)
        fw.mock('fw_access', lambda p, *_: 0 if self.exists(C.string_at(p).decode()) else -1)

    def folder(self, path):
        return path in self.folders or any(p.startswith(path + '/') for p in [*self.files, *self.folders])

    def exists(self, path):
        return path in self.files or self.folder(path)

    def opendir(self, path, *_):
        path = C.string_at(path).decode()
        if not self.folder(path):
            return 0
        names = sorted({p[len(path) + 1:].split('/')[0] for p in [*self.files, *self.folders] if p.startswith(path + '/')})
        handle = 0x3100 + len(self.ents) + len(self.dirs)
        self.dirs[handle] = [(n, 4 if self.folder(f'{path}/{n}') else 8) for n in names]
        return handle

    def readdir(self, d, *_):
        if not self.dirs[d]:
            return 0
        name, kind = self.dirs[d].pop(0)
        ent = C.create_string_buffer(268)
        struct.pack_into('<B', ent, 10, kind)
        C.memmove(C.addressof(ent) + 11, name.encode(), len(name))
        self.ents.append(ent)
        return C.addressof(ent)


# Streaming's Configuration.
def configuration(fw, ui, files=None, hide=None):
    disk = Disk(fw, files)
    config = Config(fw, **({} if hide is None else {'STREAMHIDE': hide}))
    call(fw, 'stream_config')
    return ui.top(), disk, config, config.written


def switches(ui, page):
    """The service rows' captions and switches."""
    out = []
    for item in ui.kids[ui.view(page)][3:]:
        label, switch = ui.kids[item][0], ui.lookup(item, '_setting_switch', 0)
        out.append((ui.text[label], ui.image[switch] == 'switch_on'))
    return out


SERVICES = ['TIDAL', 'Tidal Downloads', 'AirPlay']


def test_configuration_lists_the_cache_stop_and_each_service(fw, ui):
    page, *_ = configuration(fw, ui, hide=b'AIRPLAY')
    assert ui.name[page] == 'streamconf_page'
    assert ui.captions(page)[:3] == ['Tidal Cache: 2 GB', 'Stop Streaming Services', 'Tidal Downloads: Newest']
    ui.click(page, 2)
    assert ui.captions(page)[2] == 'Tidal Downloads: Title'
    assert switches(ui, page) == [(s, s != 'AirPlay') for s in SERVICES]
    call(fw, 'stream_config')
    assert ui.windows == [page]


@pytest.mark.parametrize('saved, shown', [(b'512M', '512 MB'), (b'8192M', '8 GB'), (b'3000M', '2 GB'), (b'', '2 GB')])
def test_a_cache_size_reads_back(fw, ui, saved, shown):
    page, *_ = configuration(fw, ui, {f'{TIDAL_DIR}/.cache-size': saved})
    assert ui.captions(page)[0] == f'Tidal Cache: {shown}'


@pytest.mark.parametrize('saved, after, shown', [(None, b'4096M', '4 GB'), (b'4096M', b'8192M', '8 GB'), (b'8192M', b'512M', '512 MB')])
def test_the_cache_row_steps_to_the_next_size_and_keeps_it(fw, ui, saved, after, shown):
    page, disk, *_ = configuration(fw, ui, {} if saved is None else {f'{TIDAL_DIR}/.cache-size': saved})
    ui.click(page, 0)
    assert disk.files[f'{TIDAL_DIR}/.cache-size'] == after
    assert ui.captions(page)[0].endswith(shown) and [C.string_at(c[1][0]).decode() for c in fw.calls('fw_mkdir')] == [TIDAL_DIR]


@pytest.mark.parametrize('failed, toasts', [(None, []), ('.cache-size.tmp', ['Could not save setting']),
                                            ('.cache-size', ['Size active. Press to retry save'])])
def test_a_cache_size_is_synced_under_its_own_name(fw, ui, failed, toasts):
    """On FAT the rename alone can leave that name empty on a card pulled soon after. Empty reads as 2 GB, which
    the next saved song trims the downloads to."""
    page, disk, *_ = configuration(fw, ui)
    synced = []
    def fsync(fd, *_):
        synced.append(disk.open[fd][0].split('/')[-1])
        return -(synced[-1] == failed)
    fw.mock('fw_fileno', lambda f, *_: f)
    fw.mock('fw_fsync', fsync)
    ui.click(page, 0)
    assert ui.toasts == toasts
    if failed == '.cache-size.tmp':
        assert synced == ['.cache-size.tmp'] and ui.captions(page)[0] == 'Tidal Cache: 2 GB'
        return
    assert synced == ['.cache-size.tmp', '.cache-size'] and ui.captions(page)[0] == 'Tidal Cache: 4 GB'
    if failed:
        ui.click(page, 0)  # still failing
        assert ui.toasts == toasts * 2
        failed = None
        ui.click(page, 0)
        assert synced[2:] == ['.cache-size', '.cache-size'] and ui.toasts[-1] == 'Saved'
        assert ui.captions(page)[0] == 'Tidal Cache: 4 GB'
        ui.click(page, 0)
        assert ui.captions(page)[0] == 'Tidal Cache: 8 GB'


def test_a_cache_size_that_cannot_be_kept_says_so(fw, ui):
    page, disk, *_ = configuration(fw, ui)
    disk.fail_rename = True
    ui.click(page, 0)
    assert ui.toasts == ['Could not save setting'] and ui.captions(page)[0] == 'Tidal Cache: 2 GB'


@in_fork  # a toggle wrote a gone label: the host crashed
def test_a_service_switch_with_the_page_gone_saves_and_writes_no_label(fw, ui):
    """The page opens once at a time (st.sc_page), so its switch labels are pinned here: a toggle after they went
    saves, and touches none of them (setting_gone let them go)."""
    page, _, _, written = configuration(fw, ui)
    labels = {ui.kids[item][0] for item in ui.kids[ui.view(page)][3:]}
    ui.close(page)
    calls = len(fw.calls())
    fw.fn('settings__svc_toggle', C.c_int, C.c_int)(0)
    assert written == [b'TIDAL']
    assert not [c for c in fw.calls()[calls:] if labels & set(c[1])]


@pytest.mark.parametrize('kind, status, stops', [(0x2000, 2, 1), (0x2000, 1, 0), (LIBRARY, 2, 0), (FOLDER, 2, 0)])
def test_stop_streaming_ends_streams_and_leaves_local_music(fw, ui, mcl, kind, status, stops):
    page, *_ = configuration(fw, ui)
    mcl.type = kind
    fw.mock('mclGetPlayStatus', lambda *_: status)
    ui.click(page, 1)
    assert ui.toasts == ['Streaming stopped'] and len(fw.calls('player_stop')) == stops


def test_a_service_row_hides_it(fw, ui):
    page, _, config, written = configuration(fw, ui, hide=b'TIDAL')
    ui.click(page, 3 + 2)
    assert written == [b'TIDAL,AIRPLAY'] and switches(ui, page)[2] == ('AirPlay', False)
    ui.click(page, 3)
    assert written[-1] == b'AIRPLAY' and switches(ui, page)[0] == ('TIDAL', True)


# Stock's pages the payload rearranges: Streaming, the Library and About.
def stock_row(ui, view, caption, image=None, name=None):
    """A stock list row: a list_item holding a button with its icon and its label."""
    item = ui.new('list_item_create', view, 0, 0, 375, 70)
    button = ui.new('button_create', item, 20, 0, 335, 70)
    if image:
        ui.image[ui.new('image_create', button, 10, 0, 52, 70)] = image
    ui.text[ui.new('hscroll_label_create', button, 72, 0, 260, 70)] = caption
    if name:
        ui.name[button] = name
    return item


def row_text(ui, item):
    return next((ui.text[w] for w in ui.subtree(item) if w in ui.text), None)


def stock_page(ui, view_name, *rows):
    win = ui.new('window_create', 0, 0, 0, 0, 0)
    view = ui.new('scroll_view_create', win, 0, 0, 375, 320)
    ui.name[view] = view_name
    for row in rows:
        stock_row(ui, view, *row)
    return win, view


def page_rows(ui, view):
    """The view's rows in order: (caption, shown)."""
    return [(row_text(ui, item), item not in ui.hidden) for item in ui.kids[view]]


STREAM_STOCK = [('TIDAL', 'list_tidal'), ('Baidu Netdisk', 'list_baidu'), ('Qobuz', 'list_qobuz')]


def streaming(fw, ui, hide=None, files=None):
    Disk(fw, files)
    Config(fw, **({} if hide is None else {'STREAMHIDE': hide}))
    fw.mock('stock_stream_trampoline', lambda *_: 7)
    win, view = stock_page(ui, 'scroll_view_streamsset', *STREAM_STOCK)
    assert fw.fn('ringnav_stream', C.c_int, C.c_void_p, C.c_void_p)(win, None) == 7  # stock's own result
    return win, view


def deezer(name=b'Deezer'):
    return {'/mnt/mmc/.deez/q2app': b'name=%s\n' % name, '/mnt/mmc/.deez/q2-deez': b'ELF'}


def test_streaming_keeps_baidu_and_adds_the_payload_s_services(fw, ui):
    # 中文版：保留原厂的百度网盘行（上游在这里删掉了它）
    win, view = streaming(fw, ui)
    assert page_rows(ui, view) == [(c, True) for c in ('TIDAL', 'Baidu Netdisk', 'Qobuz', 'Tidal Downloads', 'AirPlay', 'Configuration')]
    icons = [next(ui.image[w] for w in ui.subtree(row) if w in ui.image) for row in ui.kids[view]]
    assert icons == ['stream_tidal', 'list_baidu', 'list_qobuz', 'stream_tidal', 'stream_airplay', 'stream_config']


def test_streaming_lists_the_card_s_apps_after_stock_s(fw, ui):
    win, view = streaming(fw, ui, files=deezer())
    assert [c for c, _ in page_rows(ui, view)][2:5] == ['Qobuz', 'Deezer', 'Tidal Downloads']  # 中文版：百度网盘行在前


def test_streaming_hides_what_configuration_hid(fw, ui):
    win, view = streaming(fw, ui, hide=b'TIDAL,deez,AIRPLAY', files=deezer())
    assert [c for c, shown in page_rows(ui, view) if not shown] == ['TIDAL', 'Deezer', 'AirPlay']


def test_streaming_s_airplay_opens_its_switch(fw, ui):
    win, view = streaming(fw, ui)
    item = ui.kids[view][-2]
    button, = ui.kids[item]
    ui.handler(button, EVT_CLICK)()
    assert ui.went == ['systemset/netservice_page']


def test_a_service_hidden_on_configuration_goes_from_streaming_at_once(fw, ui):
    win, view = streaming(fw, ui, hide=b'')
    button, = ui.kids[ui.kids[view][-1]]
    ui.handler(button, EVT_CLICK)()  # Configuration
    config = ui.top()
    assert ui.name[config] == 'streamconf_page'
    ui.click(config, 3 + 2)  # AirPlay's switch
    assert dict(page_rows(ui, view))['AirPlay'] is False
    ui.click(config, 3 + 2)
    assert dict(page_rows(ui, view))['AirPlay'] is True
    ui.click(config, 3 + 0)  # stock's own TIDAL row too
    assert dict(page_rows(ui, view))['TIDAL'] is False


def test_a_service_switch_that_cannot_be_saved_says_so_and_hides_nothing(fw, ui):
    win, view = streaming(fw, ui, hide=b'')
    button, = ui.kids[ui.kids[view][-1]]
    ui.handler(button, EVT_CLICK)()  # Configuration
    config = ui.top()
    fw.mock('toolsWriteConfig', lambda *_: -1)
    ui.click(config, 3 + 2)  # AirPlay's switch
    assert ui.toasts == ['Could not save setting'] and switches(ui, config)[2] == ('AirPlay', True)
    assert dict(page_rows(ui, view))['AirPlay'] is True


def test_streaming_without_its_list_is_stock_s(fw, ui):
    Disk(fw)
    win = ui.new('window_create', 0, 0, 0, 0, 0)
    fw.fn('ringnav_stream', C.c_int, C.c_void_p, C.c_void_p)(win, None)
    assert ui.kids[win] == [] and not fw.calls('fw_opendir')


BLOCKS = {'/mnt/mmc/.blocks/q2app': b'name=Blocks\ngame=1\n', '/mnt/mmc/.blocks/q2-blocks': b'ELF'}  # a card game


def home_pane(fw):
    """home_pane_read's services, games and the card's free tenths of a GB."""
    out = (C.c_int * 3)()
    fw.fn('home_pane_read', None, C.c_void_p, C.c_void_p, C.c_void_p)(C.byref(out, 0), C.byref(out, 4), C.byref(out, 8))
    return list(out)


@pytest.mark.parametrize('hide, services', [(b'', 4), (b'AIRPLAY,deez', 2)])
def test_home_counts_the_shown_services(fw, hide, services):
    Disk(fw, {**deezer(), **BLOCKS})
    Config(fw, STREAMHIDE=hide)
    assert home_pane(fw)[0] == services  # less Configuration; a card game is in Games, not Streaming


def test_home_counts_the_games_page_s_rows(fw, ui):
    """Home's Games caption is what Games lists: the card's games, none once the card has none."""
    disk = Disk(fw, {**deezer(), **BLOCKS})
    Config(fw)
    fw.fn('games_open', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    rows = ui.captions(ui.top())
    assert rows == ['Blocks'] and home_pane(fw)[1] == len(rows)
    ui.close(ui.top())
    for path in BLOCKS:
        del disk.files[path]
    assert home_pane(fw)[1] == 0


def statfs(fw, device=(1, 2), bsize=4096, bavail=0):
    """stat's st_dev (word 0) of /mnt/mmc and /mnt, and statfs's f_bsize (word 1) and f_bavail (word 7), MIPS o32."""
    def stat(version, path, info, *_):
        C.c_uint.from_address(info).value = device[C.string_at(path) == b'/mnt']
        return 0
    def fs(path, out, *_):
        C.c_uint.from_address(out + 4).value, C.c_uint.from_address(out + 28).value = bsize, bavail
        return 0
    fw.mock('fw___xstat', stat)
    fw.mock('fw_statfs', fs)


@pytest.mark.parametrize('device, bsize, bavail, tenths', [
    ((1, 2), 4096, 5 * 2 ** 18, 50),  # 5 GiB free
    ((1, 2), 32768, 54931640, 16763),  # a 2 TB card's 1.8 TB: 1676.3 GiB
    ((1, 2), 512, 209714, 0), ((1, 2), 512, 209715, 1),  # a tenth of a GiB in 512-byte blocks
    ((2, 2), 4096, 5 * 2 ** 18, 0),  # /mnt/mmc on /mnt's own device: no card mounted
])
def test_home_shows_the_card_s_free_space_in_tenths_of_a_gb(fw, device, bsize, bavail, tenths):
    Disk(fw)
    Config(fw)
    statfs(fw, device, bsize, bavail)
    assert home_pane(fw)[2] == tenths


LIBRARY_STOCK = ['Update Library', 'All Songs', 'Album', 'Artist', 'Genre', 'Hi-Res', 'My Fav', 'Frequent', 'Recently Played',
                 'Recently Added', 'Playlist']


def library(fw, ui, folders=(), token=b'', extra=0, files=None, **config):
    Disk(fw, files, folders=folders)
    Config(fw, TOKEN=token, **config)
    fw.mock('stock_localmusic_trampoline', lambda *_: 9)
    win, view = stock_page(ui, 'scroll_view_localmusic', *[(c, None, str(i)) for i, c in enumerate(LIBRARY_STOCK)])
    for i in range(extra):
        stock_row(ui, view, 'more')
    assert fw.fn('ringnav_localmusic', C.c_int, C.c_void_p, C.c_void_p)(win, None) == 9
    return win, view


def boot(fw, st, theme=None):
    """config.ini's THEME (None: never set, Minimal) and the geometry set theme_boot writes for it (st.geom)."""
    Config(fw, **({} if theme is None else {'THEME': theme}))
    st('geom').value = fw.fn('theme_geom', C.c_int, C.c_void_p)(fw.fn('theme', C.c_void_p)())


@pytest.mark.parametrize('theme', [None, b'1'])
def test_the_library_s_rows_in_their_order(fw, ui, st, theme):
    boot(fw, st, theme)
    win, view = library(fw, ui)
    # Hidden stock rows keep their indices. Long Songs is omitted, Apps and Games await a card app or game.
    assert page_rows(ui, view) == [(c, c not in ('My Fav', 'Frequent', 'Hi-Res', 'Apps', 'Games')) for c in [
        'Search', 'Shuffle', 'Artist', 'Album', 'All Songs', 'Genre', 'Era', 'Playlist', 'My Fav', 'Ratings', 'Recently Added', 'Recently Played',
        'Most Played', 'Frequent', 'Hi-Res', 'Apps', 'Games', 'App Store', 'Update Library']]


@pytest.mark.parametrize('hide, count', [(b'0', 1), (b'1', 0)])
def test_recently_added_albums_replaces_the_song_row_and_respects_hide(fw, ui, hide, count):
    _, view = library(fw, ui, ADDEDALBUMS=b'1', HIDEADDED=hide)
    assert page_rows(ui, view).count(('Recently Added', True)) == count


@pytest.mark.parametrize('albums, opens', [(b'0', []), (b'1', ['added_albums_open'])])
def test_recently_added_s_row_opens_the_albums_once_set_to(fw, ui, albums, opens):
    """docs/manual/guide.html, Recently Added: Songs or Albums. Stock's own row, the songs', has the same words."""
    _, view = library(fw, ui, ADDEDALBUMS=albums)
    item, = [i for i in ui.kids[view] if row_text(ui, i) == 'Recently Added' and i not in ui.hidden]
    pressed = [fn for w, e, fn, _ in ui.handlers if w == ui.kids[item][0] and e == EVT_CLICK]
    assert [fn for fn in pressed if fn == ui.fn('added_albums_open')] == [ui.fn(name) for name in opens]


def test_the_library_adds_the_card_s_media_folders_and_upload(fw, ui):
    # Books and Photos have no row: their folders are folders like any other
    win, view = library(fw, ui, folders=['/mnt/mmc/podcasts', '/mnt/mmc/AUDIOBOOKS', '/mnt/mmc/Books', '/mnt/mmc/Photos',
                                         '/mnt/mmc/Music'], token=b'x', HIDELONG=b'0')
    rows = [c for c, _ in page_rows(ui, view)]
    assert rows[rows.index('Long Songs'):] == ['Long Songs', 'Podcasts', 'Audiobooks', 'Apps', 'Games', 'App Store',
                                               'Upload Scrobbles', 'Update Library']


@pytest.mark.parametrize('config, shown', [({}, False), ({'SESSION_KEY': b'sk'}, True),
                                          ({'API_KEY': b'key', 'API_SECRET': b'sec'}, True)])
def test_upload_scrobbles_waits_for_a_login_with_only_q2_pods_api_pair(fw, ui, config, shown):
    """Q2 Pod's own pair alone is Link Last.fm in Network Services, not an Upload Scrobbles row; a session key it saved, or the
    card's own pair (whose press opens Link Last.fm), is."""
    from test_scrobble import app_pair
    app_pair(fw)
    win, view = library(fw, ui, **config)
    assert ('Upload Scrobbles' in [c for c, _ in page_rows(ui, view)]) == shown


TAPE = {'/mnt/mmc/.tape/q2app': b'name=Mixtape\nrow=library\n', '/mnt/mmc/.tape/q2-tape': b'ELF'}
TOOLS = {'/mnt/mmc/.tools/q2app': b'name=Utilities\nrow=library\n', '/mnt/mmc/.tools/q2-tools': b'ELF'}


def row_click(ui, view, caption):
    """The (function, ctx) of the view's row titled caption."""
    item, = [item for item in ui.kids[view] if row_text(ui, item) == caption]
    return [(fn, ctx) for w, e, fn, ctx in ui.handlers if w == ui.kids[item][0] and e == EVT_CLICK]


def test_apps_lists_the_card_apps_whose_row_is_the_library_s_by_name_above_games(fw, ui):
    """row=library puts an app on Library's Apps page, not at the Library's root; each row presses as the app's
    Library row did."""
    win, view = library(fw, ui, folders=['/mnt/mmc/Podcasts'], token=b'x', HIDELONG=b'0', files={**deezer(), **BLOCKS, **TOOLS, **TAPE})
    assert page_rows(ui, view)[-7:] == [(c, True) for c in ('Long Songs', 'Podcasts', 'Apps', 'Games', 'App Store',
                                                             'Upload Scrobbles', 'Update Library')]
    item, = [item for item in ui.kids[view] if row_text(ui, item) == 'Apps']
    assert [ui.image[w] for w in ui.subtree(item) if w in ui.image] == ['local_apps', 'list_into']
    assert row_click(ui, view, 'Apps') == [(ui.fn('addon_apps'), 0)]
    CLICK(ui.fn('addon_apps'))(0, 0)
    page = ui.top()
    assert ui.name[page] == 'cardapps_page' and ui.captions(page) == ['Mixtape', 'Utilities']
    assert fw.fn('allowed_top', C.c_int, C.c_void_p)(page) == 1  # the wheel moves on it (contexts.inc)
    assert [(fn, ctx) for item in ui.kids[ui.view(page)] for w, e, fn, ctx in ui.handlers
            if w == item and e == EVT_CLICK] == [(ui.fn('addon_lib_open'), 0), (ui.fn('addon_lib_open'), 1)]
    assert ui.key(page, KEY_RETURN) == STOP and ui.backs == 1  # back to the Library


def test_games_shows_while_the_card_has_a_game_and_follows_it_as_apps_does(fw, ui):
    """The Games row is shown while the card has a card game, as the Apps row while it has an app: read when the
    Library is built, and again when an App Store job ends on it."""
    disk = Disk(fw, {}).files
    Config(fw)
    fw.mock('stock_localmusic_trampoline', lambda *_: 9)
    win, view = stock_page(ui, 'scroll_view_localmusic', *[(c, None, str(i)) for i, c in enumerate(LIBRARY_STOCK)])
    fw.fn('ringnav_localmusic', C.c_int, C.c_void_p, C.c_void_p)(win, None)
    sync = lambda w: CLICK(ui.fn('addon_apps_sync'))(w, 0)
    assert ('Games', False) in page_rows(ui, view)
    disk.update(BLOCKS)
    sync(0)  # an App Store job's end on the Library
    assert ('Games', True) in page_rows(ui, view)
    for path in BLOCKS:
        del disk[path]
    sync(0)
    assert ('Games', False) in page_rows(ui, view)


def test_apps_shows_once_an_app_is_there_and_its_page_follows_the_card(fw, ui):
    """The Apps row and page follow the card as each comes back on top, or an App Store job ends on them."""
    disk = Disk(fw, deezer()).files
    Config(fw)
    fw.mock('stock_localmusic_trampoline', lambda *_: 9)
    win, view = stock_page(ui, 'scroll_view_localmusic', *[(c, None, str(i)) for i, c in enumerate(LIBRARY_STOCK)])
    fw.fn('ringnav_localmusic', C.c_int, C.c_void_p, C.c_void_p)(win, None)
    sync = lambda w: CLICK(ui.fn('addon_apps_sync'))(w, 0)
    assert ('Apps', False) in page_rows(ui, view)
    assert [ctx for w, e, fn, ctx in ui.handlers if w == win and e == EVT_WINDOW_FOREGROUND and fn == ui.fn('addon_apps_sync')] == [win]
    disk.update(TAPE)
    sync(0)  # an App Store job's end on the Library
    assert ('Apps', True) in page_rows(ui, view)
    CLICK(ui.fn('addon_apps'))(0, 0)
    page = ui.top()
    assert ui.captions(page) == ['Mixtape']
    disk.update(TOOLS)
    sync(0)  # an App Store job's end: the top window, the page
    assert ui.captions(page) == ['Mixtape', 'Utilities']
    for path in [*TAPE, *TOOLS]:
        del disk[path]
    sync(0)
    assert 'No apps' in ui.shown(page)  # its last app removed while it is open
    ui.close(page)
    sync(win)  # back on the Library after it: the card read then
    assert ('Apps', False) in page_rows(ui, view)


def apps_library(fw, ui, files):
    """The Library page over a Disk of files: (disk's files, window, view)."""
    disk = Disk(fw, files).files
    Config(fw)
    fw.mock('stock_localmusic_trampoline', lambda *_: 9)
    win, view = stock_page(ui, 'scroll_view_localmusic', *[(c, None, str(i)) for i, c in enumerate(LIBRARY_STOCK)])
    fw.fn('ringnav_localmusic', C.c_int, C.c_void_p, C.c_void_p)(win, None)
    return disk, win, view


def test_the_apps_page_opens_once_and_again_after_return(fw, ui):
    apps_library(fw, ui, TAPE)
    press = lambda: CLICK(ui.fn('addon_apps'))(0, 0)
    press()
    press()  # a second press while it is open opens nothing more
    pages = [w for w in ui.windows if ui.name.get(w) == 'cardapps_page']
    assert len(pages) == 1
    page, = pages
    assert [ctx for w, e, fn, ctx in ui.handlers if w == page and e == EVT_WINDOW_FOREGROUND and fn == ui.fn('addon_apps_sync')] == [page]
    ui.close(page)  # Return
    press()
    assert ui.name[ui.top()] == 'cardapps_page' and ui.top() != page and ui.captions(ui.top()) == ['Mixtape']


def test_a_return_to_the_library_reads_the_card_only_after_a_store_job_or_usb_storage(fw, ui):
    disk, win, view = apps_library(fw, ui, deezer())
    sync = lambda w: CLICK(ui.fn('addon_apps_sync'))(w, 0)
    opened = lambda: sum(C.string_at(a[0]) == b'/mnt/mmc' for _, a in fw.calls('fw_opendir'))
    disk.update(TAPE)
    before = opened()
    sync(win)  # back from Artists: the last scan's count, no read
    assert opened() == before and ('Apps', False) in page_rows(ui, view)
    store = ui.new('window_create', 0, 0, 0, 0, 0)  # an install's end with the App Store on top: no row there
    sync(0)
    assert opened() == before
    ui.close(store)
    sync(win)  # back on the Library: read again, once
    assert opened() == before + 1 and ('Apps', True) in page_rows(ui, view)
    sync(win)
    assert opened() == before + 1
    for path in TAPE:
        del disk[path]
    fw.fn('addon_card_away', None)()  # USB storage: the card may have changed
    sync(win)
    assert opened() == before + 2 and ('Apps', False) in page_rows(ui, view)


@pytest.mark.parametrize('sel, shown, after', [(13, True, 14), (3, True, 3), (12, True, 13), (14, False, 13), (12, False, 12)])
def test_the_library_s_highlight_stays_on_its_row_as_apps_shows_or_goes(fw, ui, sel, shown, after):
    """navigation.c's load drops a live list's selection when its count changes: the index and count it keeps move
    with Apps. Shown rows before it: Search to Most Played, 12. App Store is 13 or 14,
    and Apps' own highlight goes to Games."""
    disk, win, view = apps_library(fw, ui, {} if shown else TAPE)
    count = len([1 for _, v in page_rows(ui, view) if v])
    ui.props[(view, '_ringnav_index')], ui.props[(view, '_ringnav_count')] = sel, count
    disk.update(TAPE) if shown else [disk.pop(p) for p in TAPE]
    fw.fn('addon_card_away', None)()
    CLICK(ui.fn('addon_apps_sync'))(win, 0)
    assert ('Apps', shown) in page_rows(ui, view)
    assert ui.props[(view, '_ringnav_count')] == count + (1 if shown else -1) == len([1 for _, v in page_rows(ui, view) if v])
    assert ui.props[(view, '_ringnav_index')] == after


def test_the_library_s_apps_handler_is_set_once(fw, ui):
    _, win, _ = apps_library(fw, ui, {})
    assert (win, EVT_WINDOW_FOREGROUND, ui.fn('addon_apps_sync'), win) in ui.offs  # one handler if built twice


@pytest.mark.parametrize('key, gone', [('HIDEAPPS', 'Apps'), ('HIDEGAMES', 'Games'), ('HIDESTORE', 'App Store')])
def test_each_hide_switch_takes_its_row_off_the_library(fw, ui, key, gone):
    win, view = library(fw, ui, files={**TAPE, **BLOCKS}, HIDELONG=b'0', **{key: b'1'})
    rows = [c for c, shown in page_rows(ui, view) if shown]
    assert rows[rows.index('Long Songs'):] == [c for c in ('Long Songs', 'Apps', 'Games', 'App Store', 'Update Library')
                                               if c != gone]


@pytest.mark.parametrize('config, shown', [({}, False), ({'HIDEHIRES': b'0'}, True), ({'HIDEHIRES': b'1'}, False)])
def test_hide_hi_res_hides_stock_s_row_and_leaves_the_others_in_order(fw, ui, config, shown):
    win, view = library(fw, ui, files=TAPE, **config)
    rows = page_rows(ui, view)
    assert [(c, v) for c, v in rows if c == 'Hi-Res'] == [('Hi-Res', shown)]
    assert [c for c, _ in rows][rows.index(('Genre', True)):][:6] == ['Genre', 'Era', 'Playlist', 'My Fav', 'Ratings', 'Recently Added']
    assert rows[[c for c, _ in rows].index('Frequent') + 1] == ('Hi-Res', shown)
    names = {row_text(ui, i): ui.name[ui.kids[i][0]] for i in ui.kids[view] if row_text(ui, i) in LIBRARY_STOCK}
    assert names['Hi-Res'] == '5' and names['Playlist'] == '10'  # stock's click reads the name, not the place


@pytest.mark.parametrize('hide_ratings', [b'0', b'1'])
def test_favourites_opens_from_its_stock_row_after_playlists_even_with_ratings_hidden(fw, ui, hide_ratings):
    _, view = library(fw, ui, HIDEFAV=b'0', HIDERATINGS=hide_ratings, SHORTCUT=b'7')
    rows = [c for c, shown in page_rows(ui, view) if shown]
    assert rows[rows.index('Playlist'):rows.index('Recently Added')] == (
        ['Playlist', 'My Fav', 'Ratings'] if hide_ratings == b'0' else ['Playlist', 'My Fav'])
    item, = [i for i in ui.kids[view] if row_text(ui, i) == 'My Fav']
    assert ui.name[ui.kids[item][0]] == '6'


def test_every_library_hide_leaves_the_rows_that_always_show(fw, ui):
    """Show in Library switches all off: Search, Shuffle, Artists, Albums, Songs, Playlists and Update Library are left; stock's
    rows stay in the page, hidden, named for stock's click."""
    keys = ('HIDEGENRES', 'HIDEERA', 'HIDEFAV', 'HIDERATINGS', 'HIDEADDED', 'HIDERECENT', 'HIDEPLAYED', 'HIDEHIRES', 'HIDELONG',
            'HIDEPODCASTS', 'HIDEAUDIOBOOKS', 'HIDEAPPS', 'HIDEGAMES', 'HIDESTORE', 'HIDESCROBBLES')
    win, view = library(fw, ui, folders=['/mnt/mmc/Podcasts', '/mnt/mmc/Audiobooks'], token=b'x',
                        files={**TAPE, **BLOCKS}, **{k: b'1' for k in keys})
    rows = page_rows(ui, view)
    assert [c for c, shown in rows if shown] == ['Search', 'Shuffle', 'Artist', 'Album', 'All Songs', 'Playlist', 'Update Library']
    assert sorted(c for c, _ in rows if c in LIBRARY_STOCK) == sorted(LIBRARY_STOCK)
    names = {row_text(ui, i): ui.name[ui.kids[i][0]] for i in ui.kids[view] if row_text(ui, i) in LIBRARY_STOCK}
    assert names['Genre'] == '4' and names['Playlist'] == '10'


def test_the_app_store_row_opens_the_store_s_page_and_games_its_chooser(fw, ui):
    win, view = library(fw, ui)
    assert row_click(ui, view, 'App Store') == [(ui.fn('shelf_open'), 0)]
    assert row_click(ui, view, 'Games') == [(ui.fn('games_open'), 0)]
    item, = [item for item in ui.kids[view] if row_text(ui, item) == 'App Store']
    assert [ui.image[w] for w in ui.subtree(item) if w in ui.image] == ['local_store', 'list_into']


def test_the_library_s_added_rows_have_no_name_for_stock_s_click(fw, ui):
    win, view = library(fw, ui, HIDELONG=b'0')
    stock = {ui.kids[item][0] for item in ui.kids[view] if row_text(ui, item) in LIBRARY_STOCK}
    added = [ui.kids[item][0] for item in ui.kids[view] if row_text(ui, item) not in LIBRARY_STOCK]
    assert all(b in ui.name for b in stock) and not any(b in ui.name for b in added)
    clicks = {row_text(ui, item): fn for item in ui.kids[view] for w, e, fn, _ in ui.handlers
              if w == ui.kids[item][0] and e == EVT_CLICK}
    assert clicks['Shuffle'] == ui.fn('shuffle_menu') and clicks['Most Played'] == ui.fn('most_played')
    assert clicks['Ratings'] == ui.fn('ratings_menu') and clicks['Long Songs'] == ui.fn('long_songs')
    assert clicks['Era'] == ui.fn('era_menu')


def test_a_library_that_is_not_stock_s_is_left(fw, ui):
    win, view = library(fw, ui, extra=1)
    assert [c for c, _ in page_rows(ui, view)] == LIBRARY_STOCK + ['more']


def test_classic_s_library_leads_with_search_and_drops_its_icons(fw, ui, st):
    boot(fw, st, b'1')
    win, view = library(fw, ui)
    assert page_rows(ui, view)[:2] == [('Search', True), ('Shuffle', True)]
    images = [w for item in ui.kids[view] for w in ui.subtree(item) if ui.kind[w] == 'image_create']
    icons = [w for w in images if ui.image[w] != 'list_into']
    assert icons and all(w in ui.hidden for w in icons)
    assert not [w for w in images if ui.image[w] == 'list_into' and w in ui.hidden]  # the chevrons stay
    search, = [ui.kids[item][0] for item in ui.kids[view] if row_text(ui, item) == 'Search']
    assert [fn for w, e, fn, _ in ui.handlers if w == search and e == EVT_CLICK] == [C.cast(fw.lib.stock_search, C.c_void_p).value]


@pytest.mark.parametrize('theme', [None, b'1'])
@in_fork
def test_home_s_library_list_is_the_library_s_rows(fw, ui, st, theme):
    log = (C.c_long * 3)()
    stock_stub(O['LOCALMUSIC_BG'], 0, log)
    boot(fw, st, theme)
    _, page = library(fw, ui, files=TAPE, HIDEGAMES=b'1', HIDEFAV=b'0', HIDELONG=b'0')  # the Library page's own rows
    win, view = stock_page(ui, 'scroll_view_localmusic', *[(c, None, str(i)) for i, c in enumerate(LIBRARY_STOCK)])
    fw.fn('library_rows', None, C.c_void_p)(win)
    rows = [c for c, _ in page_rows(ui, view)]
    assert page_rows(ui, view) == page_rows(ui, page) and rows[:3] == ['Search', 'Shuffle', 'Artist']
    assert ('My Fav', True) in page_rows(ui, view)
    assert rows[-4:] == ['Long Songs', 'Apps', 'App Store', 'Update Library'] and ('Apps', True) in page_rows(ui, view)
    assert log[0] == win  # its play gif's timer stopped, as the page's background does
    assert [c[1][:2] for c in fw.calls('widget_off_by_ctx')] == [(win, win)]


@in_fork
def test_home_s_library_list_follows_an_install_and_a_remove_from_the_app_store(fw, ui):
    """Home's window carries addon_apps_sync (coverflow_home.c): back on Home after the App Store, its Library list shows Apps
    once an app is installed for it, and drops it once the last is removed."""
    log = (C.c_long * 3)()  # kept: the stub writes to it
    stock_stub(O['LOCALMUSIC_BG'], 0, log)
    disk = Disk(fw, deezer()).files
    Config(fw)
    fw.mock('stock_localmusic_trampoline', lambda *_: 9)
    home, view = stock_page(ui, 'scroll_view_localmusic', *[(c, None, str(i)) for i, c in enumerate(LIBRARY_STOCK)])
    fw.fn('library_rows', None, C.c_void_p)(home)
    sync = lambda w: CLICK(ui.fn('addon_apps_sync'))(w, 0)
    for change, shown in ((lambda: disk.update(TAPE), True), (lambda: [disk.pop(p) for p in TAPE], False)):
        store = ui.new('window_create', 0, 0, 0, 0, 0)
        change()
        sync(0)  # the job's end, the App Store on top
        assert ('Apps', not shown) in page_rows(ui, view)
        ui.close(store)
        sync(home)  # Return: Home on top again
        assert ('Apps', shown) in page_rows(ui, view)


@in_fork
def test_home_s_streaming_list_is_streaming_s_rows(fw, ui):
    log = (C.c_long * 3)()
    stock_stub(O['STREAM_BG'], 0, log)
    Disk(fw)
    Config(fw)
    win, view = stock_page(ui, 'scroll_view_streamsset', *STREAM_STOCK)
    fw.fn('stream_rows', None, C.c_void_p)(win)
    assert [c for c, _ in page_rows(ui, view)][-1] == 'Configuration' and log[0] == win
    assert [c[1][:2] for c in fw.calls('widget_off_by_ctx')] == [(win, win)]


AMPACHE = {'/mnt/mmc/.amp/q2app': b'name=Ampache\n', '/mnt/mmc/.amp/q2-amp': b'ELF'}  # sorts before Deezer
AIRPLAY = {'/mnt/mmc/.airplay/q2app': b'name=AirPlay\nhidden=1\n', '/mnt/mmc/.airplay/q2-airplay': b'ELF'}  # no row


def home_split(fw, ui):
    """Home in Split with Library on Home: one window holding its Library list, built as on the way to the App
    Store, and its Streaming list, open, each filled by its page's constructor (home.c library_rows, stream_rows).
    The window, and the Streaming list's view."""
    views = {}
    home = ui.new('window_create', 0, 0, 0, 0, 0)
    for name, rows, fill in (('scroll_view_localmusic', [(c, None, str(i)) for i, c in enumerate(LIBRARY_STOCK)],
                              'library_rows'), ('scroll_view_streamsset', STREAM_STOCK, 'stream_rows')):
        listed = ui.new('list_view_create', home, 0, 0, 187, 290)
        views[name] = ui.new('scroll_view_create', listed, 0, 0, 187, 290)
        ui.name[views[name]] = name
        for row in rows:
            stock_row(ui, views[name], *row)
        fw.fn(fill, None, C.c_void_p)(listed)
    return home, views['scroll_view_streamsset']


def press_row(fw, ui, view, caption):
    """view's row reading caption pressed: the title of the app page it opened and the page's note (None: no page),
    the page closed again."""
    item = next(item for item in ui.kids[view] if row_text(ui, item) == caption)
    button, = ui.kids[item]
    ui.handler(button, EVT_CLICK)()
    pg = fw.var('addon__pg', Pg)
    if not pg.page:
        return None
    opened = (pg.lv[0].title, pg.lv[0].note)
    ui.close(pg.page)
    return opened


@pytest.mark.parametrize('pin, page', [(b'@apps', 'cardapps_page'), (b'@games', 'games_page'), (b'@store', 'apps_page')])
@pytest.mark.parametrize('layout', [b'1', b'0'])
def test_pinned_destinations_open_the_library_pages_in_full_or_without_a_side_list(fw, ui, pin, page, layout):
    Disk(fw, {**BLOCKS, **TOOLS, **TAPE, **AMPACHE})
    Config(fw, PINNED_APP=pin, HOME=layout)
    CLICK(ui.fn('home_pinned_open'))(0, 0)
    assert ui.name[ui.top()] == page
    if page == 'cardapps_page':
        assert ui.captions(ui.top()) == ['Mixtape', 'Utilities']


@pytest.mark.parametrize('shortcut, opens', [(4, 'No rated albums yet'), (5, 'shuffle_page'), (6, 'games_page'),
                                             (8, b'/mnt/mmc/Podcasts'), (9, b'/mnt/mmc/Audiobooks'), (12, 'No rated artists yet')])
def test_home_s_shortcut_opens_the_page_it_names(fw, ui, st, shortcut, opens):
    """docs/manual/guide.html, Shortcut: the lists stock's Home hasn't. Here nothing is rated yet."""
    Disk(fw, BLOCKS, folders=['/mnt/mmc/Podcasts', '/mnt/mmc/Audiobooks'])
    Config(fw, SHORTCUT=b'%d' % shortcut)
    CLICK(ui.fn('home_shortcut_open'))(0, 0)
    root = st('media_root', C.c_char * 32).value
    assert ui.toasts + ([ui.name[ui.top()]] if ui.windows else []) + ([root] if ui.went == ['folder_page'] else ui.went) == [opens]


def test_a_pinned_apps_row_stays_on_its_app_after_another_sorts_ahead_of_it(fw, ui):
    disk = Disk(fw, TOOLS.copy()).files
    Config(fw)
    fw.mock('fw_pthread_create', lambda *_: 0)
    win, view = stock_page(ui, 'scroll_view_streamsset')
    rows = fw.fn('home_app_rows', None, C.c_void_p, C.c_int, C.c_int)
    rows(win, 1, 0)
    disk.update(TAPE)
    assert fw.fn('addon_libs', C.c_int)() == 2
    assert press_row(fw, ui, view, 'Utilities')[0] == b'Utilities'
    rows(win, 1, 1)
    assert page_rows(ui, view) == [('Mixtape', True), ('Utilities', True)]
    rows(win, 2, 1)
    assert page_rows(ui, view) == [('No games', True)] and not row_click(ui, view, 'No games')
    disk.clear()
    rows(win, 1, 2)
    assert page_rows(ui, view) == [('No apps', True)] and not row_click(ui, view, 'No apps')


def test_a_pinned_app_removed_over_usb_says_it_isnt_on_the_card(fw, ui):
    disk = Disk(fw, TOOLS.copy()).files
    Config(fw)
    fw.mock('fw_pthread_create', lambda *_: 0)
    win, view = stock_page(ui, 'scroll_view_streamsset')
    fw.fn('home_app_rows', None, C.c_void_p, C.c_int, C.c_int)(win, 1, 0)
    disk.clear()
    assert fw.fn('addon_libs', C.c_int)() == 0
    assert press_row(fw, ui, view, 'Utilities') == (b'Utilities', b"Utilities isn't on the card")


@in_fork
@pytest.mark.parametrize('job', ['install', 'remove'])
@pytest.mark.parametrize('sort', ['the job ends on Home', 'Home is back on top', 'the AirPlay row', 'none'])
def test_streaming_rows_open_their_own_apps_after_an_app_store_job(fw, ui, sort, job):
    """A Streaming row holds its app, not its place by name: Ampache, sorting first, installed or removed while
    the rows are open, then the card's apps sorted again, and each row still opens its own app (the removed one's
    page says it has gone). What sorts: the job's end with Home on top, its Library list built (addon_apps_sync);
    Home back on top after the App Store (that, then Classic's pane, home_pane_read); the AirPlay row opening its
    app by id over Streaming's page (addon_open_id). With none, Streaming's page on top at the job's end sorts
    nothing, so those two cases hold either way."""
    logs = [(C.c_long * 3)(), (C.c_long * 3)()]  # kept: the stubs write to them
    stock_stub(O['LOCALMUSIC_BG'], 0, logs[0])
    stock_stub(O['STREAM_BG'], 0, logs[1])
    disk = Disk(fw, {**deezer(), **AIRPLAY, **(AMPACHE if job == 'remove' else {})}).files
    Config(fw)
    fw.mock('stock_localmusic_trampoline', lambda *_: 9)
    fw.mock('stock_stream_trampoline', lambda *_: 7)
    fw.mock('fw_pthread_create', lambda *_: 0)  # an app page's request: its worker never runs
    if sort in ('the job ends on Home', 'Home is back on top'):
        top, view = home_split(fw, ui)
    else:
        top, view = stock_page(ui, 'scroll_view_streamsset', *STREAM_STOCK)
        fw.fn('ringnav_stream', C.c_int, C.c_void_p, C.c_void_p)(top, None)
    if job == 'install':
        disk.update(AMPACHE)
    else:
        for path in AMPACHE:
            del disk[path]
    sync = lambda w: CLICK(ui.fn('addon_apps_sync'))(w, 0)
    if sort == 'Home is back on top':
        store = ui.new('window_create', 0, 0, 0, 0, 0)
        sync(0)  # the job's end, the App Store on top
        ui.close(store)
        sync(top)  # Return: Home on top again
        home_pane(fw)
    else:
        sync(0)  # the job's end, top on top
    if sort == 'the AirPlay row':
        fw.fn('addon_open_id', None, C.c_char_p)(b'airplay')
        ui.close(fw.var('addon__pg', Pg).page)  # back on Streaming
    assert press_row(fw, ui, view, 'Deezer') == (b'Deezer', b'')
    if job == 'remove':
        assert press_row(fw, ui, view, 'Ampache') == (b'Ampache', b"Ampache isn't on the card")


ABOUT = [('Model', 'Q2'), ('FW. Version', 'V100I'), ('Storage', '-'), ('Remaining', '-'),
         ('Wi-Fi MAC', 'a0:b1:c2:d3:e4:f5'), ('IP Address', '-'), ('Serial', '1')]  # stock's, in its order


def about(ui, rows):
    """Stock's About page: its rows, then its thanks, a 100 px item of text."""
    ui.fw.mock('widget_set_tr_text', lambda w, key, *_: ui.text.__setitem__(w, C.string_at(key).decode()))
    win = ui.new('window_create', 0, 0, 0, 0, 0)
    view = ui.new('scroll_view_create', win, 0, 0, 375, 320)
    ui.name[view] = 'scroll_view_about'
    for title, value in rows:
        button = ui.new('button_create', ui.new('list_item_create', view, 0, 0, 375, 70), 20, 0, 335, 70)
        for x, text in ((10, title), (176, value)):
            ui.text[ui.new('hscroll_label_create', button, x, 0, 149, 70)] = text
    ui.text[ui.new('hscroll_label_create', ui.new('list_item_create', view, 0, 0, 375, 100), 20, 10, 335, 100)] = 'about_more'
    return win, view


def about_rows(ui, view):
    """Each row's (title, value); the thanks, where it still stands, as its key alone."""
    firsts = [ui.kids[item][0] for item in ui.kids[view]]
    return [tuple(ui.text[label] for label in ui.kids.get(first, ()) if label in ui.text) or (ui.text[first],) for first in firsts]


def test_about_shows_stock_s_version_and_the_payload_s_after_it_without_stock_s_thanks(fw, ui):
    win, view = about(ui, ABOUT)
    fw.mock('stock_about_trampoline', lambda *_: 5)
    assert fw.fn('ringnav_about', C.c_int, C.c_void_p, C.c_void_p)(win, None) == 5
    version, beta = host.tools_build.RELEASE_TAG, host.tools_build.BETA  # 中文版：About 显示发布点位（如 2.1.7.2）
    assert about_rows(ui, view) == [ABOUT[0], ('FW. Version', host.tools_build.STOCK_VERSION), ('CFW. Version', version + (f' beta {beta}' if beta else '')),
                                    *ABOUT[2:], ('system_prove',), ('Credits',), ('Tips',)]
    assert ui.handler(ui.kids[ui.kids[view][-3]][0], EVT_CLICK)() == 0
    assert ui.went == ['systemset/prove_page']


CREDITS = ("Thank you to Shanling, Shanling's software team and Frankie, for the Q2 and the firmware & foundation Q2 Pod "
           "is built on.\n\nCode\nDiamond, karanthakakr04, tyleree, js-surya, lampson, hadad95, wansimon91, rafs & jackngzx.\n\n"
           "Apps and games\nlampsonlnguyen, Carbon-66, js-surya & tyleree.")


def test_credits_before_tips_in_about_opens_one_page_of_thanks(fw, ui):
    win, view = about(ui, ABOUT)
    fw.mock('stock_about_trampoline', lambda *_: 5)
    fw.fn('ringnav_about', C.c_int, C.c_void_p, C.c_void_p)(win, None)
    button = ui.kids[ui.kids[view][-2]][0]
    assert ui.handler(button, EVT_CLICK)() == 0
    assert [t for t in ui.text.values() if 'Frankie' in t] == [CREDITS]
    first = ui.top()
    ui.handler(button, EVT_CLICK)()  # again while it is open: no second page
    assert ui.top() == first and [t for t in ui.text.values() if 'Frankie' in t] == [CREDITS]
    ui.close(first)
    assert ui.handler(button, EVT_CLICK)() == 0
    assert ui.top() != first and ui.name[ui.top()] == 'credits_page' and CREDITS in ui.shown(ui.top())


def test_tips_last_in_about_opens_setup_s_tips_alone(fw, ui):
    win, view = about(ui, ABOUT)
    fw.mock('stock_about_trampoline', lambda *_: 5)
    fw.fn('ringnav_about', C.c_int, C.c_void_p, C.c_void_p)(win, None)
    assert about_rows(ui, view)[-1] == ('Tips',)
    assert ui.handler(ui.kids[ui.kids[view][-1]][0], EVT_CLICK)() == 0 and ui.name[ui.top()] == 'setup_page'


@pytest.mark.parametrize('mac, toasts', [('a0:b1:c2:d3:e4:f5', ['a0:b1:c2:d3:e4:f5']), ('', [])])
def test_a_tap_on_wi_fi_mac_toasts_the_whole_address(fw, ui, mac, toasts):
    win, view = about(ui, ABOUT)
    fw.mock('stock_about_trampoline', lambda *_: 5)
    fw.fn('ringnav_about', C.c_int, C.c_void_p, C.c_void_p)(win, None)
    row = next(item for item in ui.kids[view] if ui.text.get(ui.kids[ui.kids[item][0]][0]) == 'Wi-Fi MAC')
    button = ui.kids[row][0]
    ui.text[ui.kids[button][1]] = mac
    assert ui.handler(button, EVT_CLICK)() == 0 and ui.toasts == toasts


def test_an_about_page_that_is_not_stock_s_is_left(fw, ui):
    win, view = about(ui, ABOUT[:6])
    fw.fn('ringnav_about', C.c_int, C.c_void_p, C.c_void_p)(win, None)
    assert about_rows(ui, view) == [*ABOUT[:6], ('about_more',)]


@pytest.mark.parametrize('mode, uploads', [(0, ['uploads']), (1, []), (2, ['uploads'])], ids=['storage', 'usb dac', 'charging'])
def test_usb_mode_ends_the_card_s_apps_and_uploads_before_stock_unmounts_it(fw, mode, uploads):
    """A Wi-Fi transfer's upload is q2cgi's head, which holds its work file open for as long as the browser sends: the
    unmount would be refused and the file written on under the computer. USB DAC leaves the Q2 the card."""
    disk = Disk(fw, {**deezer(), '/tmp/q2-deez': b'1234'})  # its pid file: running
    fw.fn('addon_scan', C.c_int)()
    fw.var('g_usbmode', C.c_byte).value = mode
    order = []
    fw.mock('fw_system', lambda cmd, *_: order.append('uploads' if C.string_at(cmd) == b'killall -q head' else 'stop'))
    fw.mock('sleep_ms', lambda *_: (order.append('wait'), disk.files.pop('/tmp/q2-deez', None)) and 0)
    fw.mock('stock_usbmode_trampoline', lambda *_: order.append('stock') or 3)
    assert fw.fn('ringnav_usbmode', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p)(None, None, None, None) == 3
    assert order == ['stop', 'wait', *uploads, 'stock']


def test_a_track_too_long_for_ram_does_not_start(fw, ui, song, mcl):
    stsz = box(b'stsz', struct.pack('>3I', 0, 0, 2 ** 20))
    mp4 = box(b'moov', box(b'trak', box(b'mdia', box(b'minf', box(b'stbl', stsz)))))
    Files(fw, {'/m/long.m4b': mp4, '/proc/meminfo': b'MemAvailable:   20000 kB\n'})
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = ui.deques.new([song(b'/m/long.m4b')])
    assert fw.fn('ringnav_start_player', C.c_int)() == -1 and not fw.calls('stock_start_player_trampoline')


class EraDb:
    """The library database as sqlite3_open and _exec see it: Era's decade counts and a decade's albums, the
    statements asked, and an open that fails when told."""
    def __init__(self, fw, decades=(), albums=(), opens=True):
        self.decades, self.albums, self.opens, self.asked = decades, albums, opens, []
        self.keep = []
        def open_(path, db, *_):
            if not self.opens:
                return 14  # SQLITE_CANTOPEN
            C.c_void_p.from_address(db).value = 0xdb
            return 0
        fw.mock('sqlite3_open', open_)
        fw.mock('sqlite3_exec', self.run)

    def run(self, db, sql, callback, ctx, *_):
        sql = C.string_at(sql).decode()
        self.asked.append(sql)
        if not callback:
            return 0
        rows = self.decades if 'count(*)' in sql else self.albums
        call = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_int, C.POINTER(C.c_char_p), C.c_void_p)(callback)
        for values in rows:
            cells = (C.c_char_p * len(values))(*values)
            self.keep.append(cells)
            if call(ctx, len(values), cells, None):
                return 4  # SQLITE_ABORT
        return 0


def test_era_lists_each_decade_with_its_albums(fw, ui):
    db = EraDb(fw, decades=[(b'1970', b'1'), (b'1990', b'3'), (b'2000', b'12')])
    call(fw, 'era_menu')
    page = ui.top()
    assert ui.name[page] == 'era_page' and 'Era' not in ui.shown(page)  # the Decades and Years tabs in its place
    assert ui.rows(page) == [('70s', '1 album'), ('90s', '3 albums'), ('2000s', '12 albums')]
    assert db.asked[-1].startswith('select year/10*10,count(*)')
    call(fw, 'era_menu')
    assert ui.windows == [page]


def test_era_reads_on_a_small_connection_of_its_own_and_closes_it(fw, ui):
    """Era groups the whole library on a connection of its own: the library's database, held to a 64-page cache
    with its temporary tables on disk before the query, so the grouping leaves the player its memory, and closed
    after it."""
    db = EraDb(fw, decades=[(b'1990', b'3')])
    opened, closed = [], []
    def open_(path, out, *_):
        opened.append(C.string_at(path))
        C.c_void_p.from_address(out).value = 0xdb
        return 0
    fw.mock('sqlite3_open', open_)
    fw.mock('sqlite3_close', lambda handle, *_: closed.append(handle))
    call(fw, 'era_menu')
    assert opened == [b'/mnt/data/database.db'] and closed == [0xdb]
    assert db.asked[0] == 'PRAGMA cache_size=64;PRAGMA temp_store=FILE' and len(db.asked) == 2


@pytest.mark.parametrize('opens, decades, toast', [(False, [], 'Era unavailable'), (True, [], 'No dated albums yet')])
def test_era_with_nothing_to_list_says_why(fw, ui, opens, decades, toast):
    EraDb(fw, decades=decades, opens=opens)
    call(fw, 'era_menu')
    assert ui.toasts == [toast] and not ui.windows


ERA_ALBUMS = [(b'Blue', b'Band', b'1991', b'/m/blue/1.flac'), (b'Grey', b'', b'1995', b'/m/grey/1.flac'),
              (b'Red', b'Band', b'1999', b'/m/red/1.flac')]


def era_decade(fw, ui, albums=ERA_ALBUMS):
    db = EraDb(fw, decades=[(b'1970', b'1'), (b'1990', b'%d' % len(albums))], albums=albums)
    call(fw, 'era_menu')
    ui.click(ui.top(), 1)
    return db, ui.top()


def test_a_decade_lists_its_albums_by_year(fw, ui):
    db, page = era_decade(fw, ui)
    assert ui.name[page] == 'era_albums_page' and '90s' in ui.shown(page)
    assert ui.rows(page) == [('Play All', '3 albums'), ('Shuffle', 'Every song, shuffled'), ('Blue', 'Band • 1991'),
                             ('Grey', '1995'), ('Red', 'Band • 1999')]
    assert 'having release_year between 1990 and 1999' in db.asked[-1]


def era_library():
    """A real songtable: a name two artists share across decades, one album dated in two (also spelled in two cases), one
    dated in the 1990s and 2000s in two cases (only a NOCASE filter keeps it out of the 1990s), a full date and an undated
    album."""
    lib = sqlite3.connect(':memory:')
    lib.execute(SONGTABLE)
    lib.executemany('insert into songtable(id, fileurl, album, songer, albumsonger, year, track, cd_num) values (?, ?, ?, ?, ?, ?, ?, ?)', [
        (1, '/m/queen/1.flac', 'Hits', 'Queen', 'Queen', 1981, 1, 1), (2, '/m/abba/1.flac', 'HITS', 'ABBA', 'ABBA', 1992, 1, 1),
        (3, '/m/mixed/1.flac', 'Mixed', 'Band', 'Band', 1989, 1, 1), (4, '/m/mixed/2.flac', 'Mixed', 'Band', 'Band', 1991, 2, 1),
        (5, '/m/new/1.flac', 'New', 'Band', '', 20220510, 1, 1), (6, '/m/dated/1.flac', 'Dated', 'Band', '', 19950510, 1, 1),
        (7, '/m/none/1.flac', 'Undated', 'Band', '', None, 1, 1), (8, '/m/old/1.flac', 'Old', 'Band', '', 1975, 1, 1),
        (9, '/m/wall/1.flac', 'The Wall', 'Floyd', 'Floyd', 1989, 1, 1), (10, '/m/wall/2.flac', 'THE WALL', 'Floyd', 'Floyd', 1991, 2, 1),
        (11, '/m/late/1.flac', 'Late', 'Band', 'Band', 1995, 1, 1), (12, '/m/late/2.flac', 'LATE', 'Band', 'Band', 2003, 2, 1)])
    return lib


def every_song(sent):
    """The query with the decade's names filter taken out: it groups every song."""
    return re.sub(r' and album collate nocase in \(select album from songtable where .*? between 1990 and 1999\)', '', sent)


def test_a_decade_query_groups_only_the_names_dated_in_it(fw, ui):
    """The decade's query groups the songs of the names with a song dated in it, and gives the rows that grouping every
    song gives: a name two artists share across decades, one album dated in two (also spelled in two cases), a full date and an
    undated album, with and without songtable_album."""
    db, _ = era_decade(fw, ui)
    sent = db.asked[-1]
    every = every_song(sent)
    assert every != sent
    lib = era_library()
    rows = lib.execute(sent).fetchall()
    assert rows == lib.execute(every).fetchall()
    assert [(album, year) for album, _, year, _ in rows] == [('Mixed', 1991), ('The Wall', 1991), ('HITS', 1992), ('Dated', 1995)]
    lib.execute('create index songtable_album on songtable(album collate nocase)')  # as a library has after any scan
    assert lib.execute(sent).fetchall() == rows


def test_a_years_albums_go_by_their_full_dates_then_their_names(fw, ui):
    """One year's albums in the order of their full dates (tags.c ringnav_tag_year), a year-only album first, then by
    name: the decade's query on a real songtable."""
    db, _ = era_decade(fw, ui)
    lib = era_library()
    lib.executemany('insert into songtable(id, fileurl, album, songer, albumsonger, year, track, cd_num) values (?, ?, ?, ?, ?, ?, ?, ?)', [
        (13, '/m/z/1.flac', 'Zebra', 'Band', '', 19930301, 1, 1), (14, '/m/a/1.flac', 'Apple', 'Band', '', 19931105, 1, 1),
        (15, '/m/m/1.flac', 'Mango', 'Band', '', 1993, 1, 1)])
    assert [(album, year) for album, _, year, _ in lib.execute(db.asked[-1]).fetchall()] == [
        ('Mixed', 1991), ('The Wall', 1991), ('HITS', 1992), ('Mango', 1993), ('Zebra', 1993), ('Apple', 1993), ('Dated', 1995)]


def test_a_dated_song_with_no_album_is_in_no_decade(fw, ui):
    """Era groups named albums (docs/internals.md, Era: `album` not empty): on a real songtable, dated songs whose album
    is NULL or empty change neither the decades' counts nor a decade's albums."""
    db, _ = era_decade(fw, ui)
    decades = next(sql for sql in db.asked if sql.startswith('select year/10*10,count(*)'))
    albums, lib, more = db.asked[-1], era_library(), era_library()
    more.executemany('insert into songtable(id, fileurl, album, songer, albumsonger, year, track, cd_num) '
                     'values (?, ?, ?, ?, ?, ?, ?, ?)', [(13, '/m/loose/1.flac', None, 'Band', '', 1993, 1, 1),
                                                         (14, '/m/loose/2.flac', '', 'Band', '', 1994, 1, 1)])
    for sql in (decades, albums):
        assert more.execute(sql).fetchall() == lib.execute(sql).fetchall()


def test_the_years_tab_lists_each_year_newest_first_and_a_year_opens_its_albums(fw, ui):
    """Next opens Years: its query run on a real songtable counts albums per year as the decades do, newest first; a
    year's row opens that year's albums."""
    db = EraDb(fw, decades=[(b'1990', b'3')], albums=ERA_ALBUMS)
    call(fw, 'era_menu')
    era, lib = ui.top(), era_library()
    db.decades = None
    run = db.run
    def years(d, sql, *a):
        if b'select year,count(*)' in C.string_at(sql):
            db.decades = lib.execute(C.string_at(sql).decode()).fetchall()
            db.decades = [tuple(str(v).encode() for v in r) for r in db.decades]
        return run(d, sql, *a)
    fw.mock('sqlite3_exec', years)
    assert fw.fn('store_tabs_key', C.c_int, C.c_void_p, C.c_uint)(era, O['KEY_FWD_BTN']) == 1
    assert ui.rows(era) == [('2022', '1 album'), ('2003', '1 album'), ('1995', '1 album'), ('1992', '1 album'),
                            ('1991', '2 albums'), ('1981', '1 album'), ('1975', '1 album')]
    ui.click(era, 4)
    assert ui.name[ui.top()] == 'era_albums_page' and '1991' in ui.shown(ui.top())
    assert 'having release_year between 1991 and 1991' in db.asked[-1]
    asked = len(db.asked)
    ui.close(ui.top())
    fw.fn('store_tabs_key', C.c_int, C.c_void_p, C.c_uint)(era, O['KEY_BACK_BTN'])
    assert ui.rows(era) == [('90s', '3 albums')]
    fw.fn('store_tabs_key', C.c_int, C.c_void_p, C.c_uint)(era, O['KEY_FWD_BTN'])
    assert len(ui.rows(era)) == 7 and len(db.asked) == asked  # the years are read once a page
    assert fw.fn('store_tabs_key', C.c_int, C.c_void_p, C.c_uint)(era, O['KEY_FWD_BTN']) == 1  # Next on the last tab
    assert ui.rows(era)[0] == ('2022', '1 album') and len(ui.rows(era)) == 7 and len(db.asked) == asked  # stays


def test_era_opened_again_lists_each_decade_once_and_reads_its_years_again(fw, ui):
    """Decades are read at the page's open, Years at their first open on the page (docs/internals.md, Era): Era closed
    and opened again lists its one decade once, and its Years tab shows the years the library holds now."""
    db = EraDb(fw, decades=[(b'1990', b'3')])
    years, run = [(b'1995', b'2'), (b'1991', b'1')], db.run

    def exec_(d, sql, *a):
        if b'select year,count(*)' in C.string_at(sql):
            decades, db.decades = db.decades, years
            try:
                return run(d, sql, *a)
            finally:
                db.decades = decades
        return run(d, sql, *a)
    fw.mock('sqlite3_exec', exec_)
    tab = fw.fn('store_tabs_key', C.c_int, C.c_void_p, C.c_uint)
    call(fw, 'era_menu')
    assert tab(ui.top(), O['KEY_FWD_BTN']) == 1 and ui.rows(ui.top()) == [('1995', '2 albums'), ('1991', '1 album')]
    ui.close(ui.top())
    years = [(b'1999', b'1')]
    call(fw, 'era_menu')
    era = ui.top()
    assert ui.rows(era) == [('90s', '3 albums')]
    assert tab(era, O['KEY_FWD_BTN']) == 1 and ui.rows(era) == [('1999', '1 album')]


def test_a_tap_on_eras_years_tab_opens_it_after_the_event(fw, ui):
    db = EraDb(fw, decades=[(b'1990', b'3')])
    call(fw, 'era_menu')
    era = ui.top()
    db.decades = [(b'2022', b'1')]  # the next count query is Years
    strip, = {w for w, evt, fn, _ in ui.handlers if evt == EVT_POINTER_DOWN and fn == ui.fn('tab_touch')}
    event = (C.c_int * 16)()
    event[O['EVENT_X'] // 4] = fw.var('app_store__tab_x', C.c_int * 3)[1] + 20
    ui.handler(strip, EVT_POINTER_DOWN)(C.addressof(event))
    assert ui.rows(era) == [('90s', '3 albums')]  # after the tap's own event, not inside it
    ui.fire('tab_go')
    assert ui.rows(era) == [('2022', '1 album')]


def test_a_failing_years_query_says_era_unavailable_and_stays_on_decades(fw, ui):
    """A failing Years query toasts "Era unavailable" and stays on Decades (docs/internals.md, Era)."""
    db = EraDb(fw, decades=[(b'1990', b'3')])
    call(fw, 'era_menu')
    era, run = ui.top(), db.run
    fw.mock('sqlite3_exec', lambda d, sql, *a: 1 if b'select year,count(*)' in C.string_at(sql) else run(d, sql, *a))
    fw.fn('store_tabs_key', C.c_int, C.c_void_p, C.c_uint)(era, O['KEY_FWD_BTN'])
    assert ui.toasts == ['Era unavailable'] and ui.rows(era) == [('90s', '3 albums')]


def test_a_decade_s_albums_stop_at_its_count(fw, ui):
    EraDb(fw, decades=[(b'1990', b'1')], albums=ERA_ALBUMS)  # the albums query found more since
    call(fw, 'era_menu')
    ui.click(ui.top(), 0)
    assert ui.rows(ui.top())[0] == ('Play All', '1 album') and len(ui.rows(ui.top())) == 3


def test_a_decade_closes_and_opens_again(fw, ui):
    db, page = era_decade(fw, ui)
    era = ui.windows[0]
    ui.click(era, 0)  # another decade while one is open: nothing
    assert ui.windows == [era, page]
    ui.close(page)
    ui.click(ui.top(), 1)
    assert len(ui.rows(ui.top())) == 5


class TestEraMemory(faults.NoRoom):
    @pytest.mark.parametrize('fail', [b'Grey', b'Band', b'/m/red/1.flac', b'window'])
    def test_an_incomplete_decade_releases_the_copies_and_can_be_opened_again(self, fw, ui, fail):
        EraDb(fw, decades=[(b'1990', b'3')], albums=ERA_ALBUMS)
        call(fw, 'era_menu')
        page, held = ui.top(), faults.held(fw)
        if fail == b'window':
            fw.mock('window_create', lambda *_: 0)
        else:
            faults.arm(fw, strdup_of=fail)
        ui.click(page, 0)
        assert ui.windows == [page] and faults.held(fw) == held
        if fail == b'window':
            assert not ui.toasts
            fw.mock('window_create', lambda p, x, y, w, h, *_: ui.new('window_create', p, x, y, w, h))
        else:
            assert faults.failed(fw) and ui.toasts == ['Era unavailable']
            faults.arm(fw)
        ui.click(page, 0)
        assert ui.captions(ui.top()) == ['Play All', 'Shuffle', 'Blue', 'Grey', 'Red']


# a decade whose albums query fails says 'Era unavailable', as the decade list does, rather than opening an empty page
def test_a_failing_decade_query_says_era_unavailable(fw, ui):
    db = EraDb(fw, decades=[(b'1990', b'3')], albums=ERA_ALBUMS)
    call(fw, 'era_menu')
    era, run = ui.top(), db.run
    fw.mock('sqlite3_exec', lambda d, sql, *a: 1 if b'having release_year' in C.string_at(sql) else run(d, sql, *a))
    ui.click(era, 0)
    assert ui.toasts == ['Era unavailable'] and ui.windows == [era]
    fw.mock('sqlite3_exec', run)  # the next try opens it
    ui.click(era, 0)
    assert len(ui.rows(ui.top())) == 5


# a failing query behind Play All, Shuffle or an album says 'Era unavailable' too, not that the card or album is gone
@pytest.mark.parametrize('row', [0, 1, 2])
def test_a_failing_song_query_says_era_unavailable(fw, ui, row):
    db, page = era_decade(fw, ui)
    run = db.run
    fw.mock('sqlite3_exec', lambda d, sql, *a: 1 if b'id in (select s.id' in C.string_at(sql) else run(d, sql, *a))
    fw.mock('getMusicByAlbum', lambda *_: -1)  # stock's count when its query fails (toolsQueryDbTable: no database, or sqlite3_exec fails)
    ui.click(page, row)
    assert ui.toasts == ['Era unavailable'] and not ui.played


# Shuffle's query gave a song and then failed: still 'Era unavailable', not that one song shuffled
def test_shuffle_with_its_query_failing_after_a_row_says_era_unavailable(fw, ui, song, mcl):
    Library(fw, ui, [song(b'/m/1.flac', id_=1)])
    db, page = era_decade(fw, ui)
    run = db.run
    fw.mock('sqlite3_exec', lambda d, sql, *a: run(d, sql, *a) or 1 if b'id in (select s.id' in C.string_at(sql) else run(d, sql, *a))
    db.albums = [(b'1',)]
    ui.click(page, 1)
    assert ui.toasts == ['Era unavailable'] and not ui.played


# an album row whose query returned rows and then failed does not open
def test_an_album_row_with_a_partial_failing_query_says_era_unavailable(fw, ui, song):
    albums = Albums(fw, ui, song)
    db, page = era_decade(fw, ui)
    load = albums.load
    fw.mock('getMusicByAlbum', lambda name, *_: [load(name), -1][1])
    ui.click(page, 2)
    assert ui.toasts == ['Era unavailable'] and not ui.played


# Play All skips an album whose query failed and plays the rest; it says so only when every album failed
def test_play_all_skips_a_failed_album(fw, ui, song):
    albums = Albums(fw, ui, song)
    db, page = era_decade(fw, ui)
    load = albums.load
    fw.mock('getMusicByAlbum', lambda name, *_: -1 if C.string_at(name) == b'Grey' else load(name))
    ui.click(page, 0)
    (queue, at, cls), = ui.played
    assert [field(r, 'title') for r in queue] == [b'B1', b'B2', b'R1'] and not ui.toasts


def test_play_all_with_every_album_failing_says_era_unavailable(fw, ui, song):
    Albums(fw, ui, song)
    db, page = era_decade(fw, ui)
    fw.mock('getMusicByAlbum', lambda *_: -1)
    ui.click(page, 0)
    assert ui.toasts == ['Era unavailable'] and not ui.played


class Albums:
    """getMusicByAlbum: every song of that album name, in no order, and the card's access to them."""
    def __init__(self, fw, ui, song, gone=()):
        self.songs = {  # another album of the same name, in another folder
            b'Blue': [song(b'/m/blue/x.flac', b'B2', album=b'Blue', track=2), song(b'/m/blue/1.flac', b'B1', album=b'Blue', track=1)],
            b'Grey': [song(b'/m/grey/1.flac', b'G1', album=b'Grey')],
            b'Red': [song(b'/m/red/1.flac', b'R1', album=b'Red'), song(b'/m/other/red.flac', b'Other Red', album=b'Red')],
        }
        self.load = lambda name: ui.deques[fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value] \
            .extend(self.songs.get(C.string_at(name), [])) or 0
        fw.mock('getMusicByAlbum', lambda name, *_: self.load(name))
        fw.mock('fw_access', lambda p, *_: -1 if C.string_at(p) in gone else 0)


def test_era_counts_both_controls_and_play_all_includes_albums_beyond_row_512(fw, ui, song):
    albums = Albums(fw, ui, song)
    albums.songs.update({b'G%d' % i: [song(b'/m/g%d/1.flac' % i, b'T%d' % i, album=b'G%d' % i)] for i in range(510)})
    _, page = era_decade(fw, ui, [(b'G%d' % i, b'', b'1995', b'/m/g%d/1.flac' % i) for i in range(510)] + [ERA_ALBUMS[2]])
    view = ui.view(page)
    assert ui.props[view, '_ringnav_pitch'] * 513 == ui.props[view, 'virtual_h']
    assert ui.captions(page)[512] == 'Red'
    ui.click(page, 0)
    (queue, at, cls), = ui.played
    assert len(queue) == 511 and field(queue[-1], 'title') == b'R1' and at == 0 and cls == LIBRARY


def test_play_all_plays_the_decade_s_albums_in_order(fw, ui, song):
    Albums(fw, ui, song)
    db, page = era_decade(fw, ui)
    ui.click(page, 0)
    assert len(fw.calls('getMusicByAlbum')) == len(ERA_ALBUMS)
    (queue, at, cls), = ui.played
    assert [field(r, 'title') for r in queue] == [b'B1', b'B2', b'G1', b'R1'] and at == 0 and cls == LIBRARY


def test_play_all_queues_an_album_split_into_disc_folders_once(fw, ui, song):
    """Each disc folder is a row with no album artist, but Live is one album: its songs are queued at its first row only."""
    albums = Albums(fw, ui, song)
    albums.songs[b'Live'] = [song(b'/m/live/CD1/1.flac', b'L1', album=b'Live'), song(b'/m/live/CD2/1.flac', b'L2', album=b'Live')]
    _, page = era_decade(fw, ui, [(b'Live', b'', b'1995', b'/m/live/CD1/1.flac'), (b'Live', b'', b'1995', b'/m/live/CD2/1.flac'),
                                  ERA_ALBUMS[2]])
    ui.click(page, 0)
    (queue, at, cls), = ui.played
    assert [field(r, 'title') for r in queue] == [b'L1', b'L2', b'R1'] and at == 0 and cls == LIBRARY


def long_span(power):
    """The watchdog open, on its usual span; wdt_long is then 1 once a pass has asked for the long one."""
    power('wdt').value, power('wdt_long').value, power('ended').value = 5, 0, 0
    return lambda: power('wdt_long').value


def test_play_all_reads_the_decade_s_albums_under_the_watchdog_s_long_span(fw, ui, song, power):
    """A query an album in one pass: without songtable_album each reads the whole table."""
    albums, seen = Albums(fw, ui, song), []
    db, page = era_decade(fw, ui)
    asked = long_span(power)
    fw.mock('getMusicByAlbum', lambda name, *_: seen.append(asked()) or albums.load(name))
    ui.click(page, 0)
    assert seen == [1] * len(ERA_ALBUMS)


def test_play_all_starts_at_the_first_song_with_a_file(fw, ui, song):
    """Blue's first track is off the card: Play All queues the decade whole, from Blue's other track."""
    Albums(fw, ui, song, gone={b'/m/blue/1.flac'})
    db, page = era_decade(fw, ui)
    ui.click(page, 0)
    (queue, at, cls), = ui.played
    assert [field(r, 'title') for r in queue] == [b'B1', b'B2', b'G1', b'R1'] and at == 1 and cls == LIBRARY


def test_play_all_with_the_card_away_says_so(fw, ui, song):
    Albums(fw, ui, song)
    fw.mock('fw_access', lambda *_: -1)  # no song of the decade has a file
    db, page = era_decade(fw, ui)
    ui.click(page, 0)
    assert ui.toasts == ['Storage unavailable'] and not ui.played


def test_shuffle_plays_the_decade_s_songs_shuffled(fw, ui, song, mcl):
    songs = [song(b'/m/%d.flac' % i, id_=i) for i in (5, 9, 1)]
    library = Library(fw, ui, songs)
    fw.mock('fw_access', lambda *_: 0)
    db, page = era_decade(fw, ui)
    db.albums = [(b'2',), (b'3',)]  # the decade's rows, which stock's select * fill makes records of
    ui.click(page, 1)
    (queue, at, cls), = ui.played
    assert queue == songs[1:] and cls == LIBRARY and library.asked == []  # the library itself is never read
    assert [c[1][:2] for c in fw.calls('config_playmode')] == [(2, 1)]  # Shuffle Songs: stock's Shuffle mode saved


def test_shuffle_plays_a_decade_whose_first_song_is_off_the_card(fw, ui, song, mcl):
    songs = [song(b'/m/%d.flac' % i, id_=i) for i in (5, 9, 1)]
    Library(fw, ui, songs)
    gone = {b'/m/9.flac'}
    fw.mock('fw_access', lambda p, *_: -1 if C.string_at(p) in gone else 0)
    db, page = era_decade(fw, ui)
    db.albums = [(b'2',), (b'3',)]
    ui.click(page, 1)
    (queue, _, cls), = ui.played
    assert queue == songs[1:] and cls == LIBRARY and not ui.toasts
    gone.add(b'/m/1.flac')  # none left
    ui.click(page, 1)
    assert len(ui.played) == 1 and ui.toasts == ['Storage unavailable']


def test_shuffle_s_query_groups_only_the_names_dated_in_the_decade(fw, ui):
    """Shuffle's song query narrows its grouping as the decade's page does, finds the songs grouping every song finds,
    and keeps to the Library's music, its scope token expanded, in both its grouping and its rows: an audiobook and an
    .m4b of a decade's album stay out, and an audiobook dated later leaves its album in the decade."""
    db, page = era_decade(fw, ui)
    ui.click(page, 1)
    sent = db.asked[-1]
    every = every_song(sent)
    assert every != sent and sent.startswith('select * from songtable where ') and '/*q2-library-scope*/' not in sent
    lib = era_library()
    lib.executemany('insert into songtable(id, fileurl, album, songer, albumsonger, year, track, cd_num) values (?, ?, ?, ?, ?, ?, ?, ?)', [
        (13, '/mnt/mmc/audiobooks/wall/3.mp3', 'The Wall', 'Floyd', 'Floyd', 1991, 3, 1), (14, '/m/wall/4.m4b', 'the wall', 'Floyd', 'Floyd', 1990, 4, 1),
        (15, '/m/x/1.flac', 'X', 'Y', 'Y', 1995, 1, 1), (16, '/mnt/mmc/audiobooks/x/2.mp3', 'X', 'Y', 'Y', 2005, 2, 1)])
    ids = lambda sql: sorted(lib.execute(f'select id from ({sql})').fetchall())
    assert ids(sent) == ids(every) == [(2,), (3,), (4,), (6,), (9,), (10,), (15,)]
    lib.execute('create index songtable_album on songtable(album collate nocase)')
    assert ids(sent) == [(2,), (3,), (4,), (6,), (9,), (10,), (15,)]


def test_an_album_row_that_is_gone_says_so(fw, ui, song):
    Albums(fw, ui, song)
    db, page = era_decade(fw, ui, albums=[(b'Blue', b'Band', b'1991', b'/m/blue/9.flac')])  # no such file now
    ui.click(page, 2)
    assert ui.toasts == ['Album not found']


def test_library_count_is_the_query_s_number(fw):
    db = EraDb(fw, decades=[(b'42',)])
    count = fw.fn('library_count', C.c_int, C.c_char_p)
    assert count(b'select count(*) from songtable') == 42
    db.opens = False
    assert count(b'select count(*) from songtable') == -1


# Podcasts and Audiobooks: Folder view at the card's folder.
def test_a_media_row_opens_folder_view_at_its_folder(fw, ui, st):
    Disk(fw, folders=['/mnt/mmc/PODCASTS', '/mnt/mmc/Music'])
    call(fw, 'media_click', 1)
    assert ui.went == ['folder_page'] and st('media_root', C.c_char * 32).value == b'/mnt/mmc/PODCASTS'


@pytest.mark.parametrize('kind, name', [(1, 'Podcasts'), (2, 'Audiobooks')])
def test_a_media_row_whose_folder_went_says_so(fw, ui, kind, name):
    Disk(fw, {'/mnt/mmc/Podcasts': b'a file, not a folder'}, folders=['/mnt/mmc/Music'])
    call(fw, 'media_click', kind)
    assert ui.toasts == [f'No {name} folder on the card'] and not ui.went


class Folder:
    """Folder view: stock's page init, back and click as stubs that move g_folder_layer as stock's do, and the
    folder it shows."""
    def __init__(self, fw, ui):
        self.fw, self.ui = fw, ui
        self.layer, self.otg = fw.var('g_folder_layer', C.c_ubyte), fw.var('g_otg_status', C.c_ubyte)
        self.path = fw.var('fw_ctx_g_folder_path', C.c_char * 1024)
        fw.mock('stock_folder_trampoline', lambda *_: 6)
        fw.mock('stock_folder_back_trampoline', lambda *_: setattr(self.layer, 'value', self.layer.value - 1) or 0)
        self.win = ui.new('window_create', 0, 0, 0, 0, 0)

    def open(self):
        return self.fw.fn('ringnav_folder', C.c_int, C.c_void_p, C.c_void_p)(self.win, None)

    def back(self):
        return self.fw.fn('ringnav_folder_back', C.c_int, C.c_void_p, C.c_void_p)(None, None)

    def at(self):
        """Where stock was sent, or None: the folder and its layer."""
        if not self.fw.calls('folder_reset_variable'):
            return None
        names = [c[0] for c in self.fw.calls() if c[0].startswith('folder_')]
        assert names[-4:] == ['folder_reset_variable', 'folder_reload_data', 'folder_reinit_navbarname', 'folder_refresh']
        return self.path.value.decode(), self.layer.value


def test_a_media_folder_is_folder_view_s_root(fw, ui, st):
    Disk(fw, {'/tmp/mmc_add': b''}, folders=['/mnt/mmc/Audiobooks'])
    folder = Folder(fw, ui)
    call(fw, 'media_click', 2)
    assert folder.open() == 6 and folder.at() == ('/mnt/mmc/Audiobooks', 3)
    assert [c[1][0] for c in fw.calls('folder_refresh')] == [folder.win]
    folder.back()  # Back at it leaves the page, as stock's from its first layer
    assert folder.layer.value == 0 and not st('media_root', C.c_char * 32).value


@pytest.mark.parametrize('card, otg, at', [(True, 0, ('/mnt/mmc', 2)), (True, 1, None), (False, 0, None)])
def test_folder_view_opens_on_the_card_when_it_is_the_only_storage(fw, ui, card, otg, at):
    Disk(fw, {'/tmp/mmc_add': b''} if card else {})
    folder = Folder(fw, ui)
    folder.otg.value = otg
    folder.open()
    assert folder.at() == at


def test_folder_root_opens_folder_view_below_the_card(fw, ui):
    Disk(fw, {'/tmp/mmc_add': b''})
    Config(fw, FOLDERROOT=b'Music')
    fw.mock('fw___xstat', lambda v, path, info, *_: C.c_uint.from_address(info + 20).__setattr__('value', 0o040755) or 0)
    folder = Folder(fw, ui)
    folder.open()
    assert folder.at() == ('/mnt/mmc/Music', 3)


def test_go_to_folder_opens_folder_view_there_once(fw, ui, st):
    Disk(fw, {'/tmp/mmc_add': b''})
    folder = Folder(fw, ui)
    st('go_folder', C.c_char * 1024).value, st('go_layer').value = b'/mnt/mmc/A/B', 4
    folder.open()
    assert folder.at() == ('/mnt/mmc/A/B', 4) and not st('go_layer').value
    folder.open()
    assert folder.at() == ('/mnt/mmc', 2)


def test_back_below_the_root_is_stock_s(fw, ui, st):
    Disk(fw, {'/tmp/mmc_add': b''}, folders=['/mnt/mmc/Podcasts'])
    folder = Folder(fw, ui)
    call(fw, 'media_click', 1)
    folder.open()
    folder.path.value, folder.layer.value = b'/mnt/mmc/Podcasts/Show', 4
    folder.back()
    assert folder.layer.value == 3 and st('media_root', C.c_char * 32).value == b'/mnt/mmc/Podcasts'


def test_classic_s_folder_levels_slide_in(fw, ui):
    Config(fw, THEME=b'1')  # its levels move in place
    folder = Folder(fw, ui)
    table = ui.new('list_view_create', folder.win, 0, 0, 375, 300)
    ui.name[table] = 'tableview_folder'
    ui.new('scroll_view_create', table, 0, 0, 375, 300)
    fw.mock('widget_animator_prop_create', lambda w, *_: w)
    folder.layer.value = 4
    folder.back()
    fw.mock('stock_folder_click_trampoline', lambda *_: setattr(folder.layer, 'value', folder.layer.value + 1) or 2)
    assert fw.fn('ringnav_folder_click', C.c_int, C.c_void_p, C.c_void_p)(None, None) == 2
    folder.layer.value = 1
    folder.back()  # out of Folder view: no level to slide
    # Back's level comes in from the left, a deeper one from the right: each starts a width off, animated to 0
    assert [signed(c[1][1]) for c in fw.calls('widget_move_resize') if c[1][0] == table] == [-375, 375]
    assert len(fw.calls('widget_animator_start')) == 2


@pytest.mark.parametrize('otg, roots', [(0, 1), (1, 2)])
def test_the_storage_list_drops_otg_without_a_drive(fw, ui, otg, roots):
    folder = Folder(fw, ui)
    folder.otg.value = otg
    showlist = ui.deques.new([0x10, 0x20])
    fw.var('fw_ctx_p_deque_showlist', C.c_uint).value = showlist
    fw.mock('fw_deque_pop_back', lambda q, *_: ui.deques[q].pop() and 0)
    fw.fn('ringnav_folder_top', None)()
    assert len(ui.deques[showlist]) == roots


# A spoken CUE track's saved place.
def spots(*places, slots=RESUME_SLOTS):
    data = b''.join(struct.pack('<Ii', key, sec) for key, sec in places)
    return data + b'\0' * (slots * 8 - len(data))


def book_place(fw, song, files, path=b'/mnt/mmc/Audiobooks/b.flac'):
    Files(fw, files)
    fw.mock('tk_str_start_with', lambda s, prefix, *_: C.string_at(s).startswith(C.string_at(prefix)))
    deques = Deques(fw)
    tracks = [song(path, b'A', cue=0, end=600), song(path, b'B', cue=600, end=1200), song(path, b'C', cue=1200)]
    other = song(b'/mnt/mmc/Audiobooks/other.flac', cue=1000, end=2000)
    folder = song(b'/mnt/mmc/Audiobooks/x', kind=4)
    listing = deques.new([folder, tracks[0], other, tracks[1], tracks[2]])
    at, off = C.c_int(-1), C.c_int(-1)
    place = fw.fn('book_place', C.c_void_p, C.c_void_p, C.c_void_p, C.POINTER(C.c_int), C.POINTER(C.c_int))
    best = place(listing, tracks[1], C.byref(at), C.byref(off))
    return (field(best, 'title') if best else None), at.value, off.value


def test_a_book_resumes_in_the_chapter_holding_its_place(fw, song):
    key = file_key(b'/mnt/mmc/Audiobooks/b.flac')
    assert book_place(fw, song, {RESUME_FILE: spots((0x77, 5), (key, 1500))}) == (b'C', 3, 300)  # 3: the folder row isn't a song


def test_a_book_s_place_from_an_earlier_release_s_file(fw, song):
    key = file_key(b'/mnt/mmc/Audiobooks/b.flac')
    assert book_place(fw, song, {RESUME_FILE: spots((key, 700), slots=32)}) == (b'B', 2, 100)


def test_a_book_with_no_place_has_none(fw, song):
    assert book_place(fw, song, {})[0] is None


def test_a_song_s_cue_track_is_not_a_book(fw, song):
    key = file_key(b'/mnt/mmc/Music/b.flac')
    assert book_place(fw, song, {RESUME_FILE: spots((key, 700))}, path=b'/mnt/mmc/Music/b.flac')[0] is None


# Shuffle Songs over the song holding its place.
def holding(fw, ui, mcl, st, playing):
    """playing on, a long track 600 s into its 3600: its place is held (resume_held)."""
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = ui.deques.new([playing])
    mcl.type, mcl.pos = LIBRARY, 0
    fw.mock('mclGetPlayStatus', lambda *_: 2)
    fw.mock('player_playtime_and_length', lambda sec, total, *_: C.c_int.from_address(sec).__setattr__('value', 600))
    st('rs_long').value, st('rs_total').value = 1, 3600


def test_shuffle_songs_of_the_one_song_holding_its_place_is_now_playing(fw, ui, song, mcl, st):
    playing = song(b'/m/book.flac')
    holding(fw, ui, mcl, st, playing)
    Library(fw, ui, [song(b'/m/book.flac')])
    call(fw, 'sp_pick')  # 0: Shuffle Songs
    assert not ui.played and [C.string_at(c[1][0]) for c in fw.calls('navigator_switch_to_with_context')] == [b'playing_page']


def test_shuffle_songs_starts_anywhere_but_the_song_holding_its_place(fw, ui, song, mcl, st):
    holding(fw, ui, mcl, st, song(b'/m/book.flac'))
    for _ in range(8):  # rand_below's picks: never the held one
        Library(fw, ui, [song(b'/m/book.flac'), song(b'/m/other.flac')])
        ui.played.clear()
        call(fw, 'sp_pick')  # 0: Shuffle Songs
        assert ui.played[0][1] == 1


# The queue menu's tracks for a row.
QM_SONG_, QM_FOLDER_, QM_COVERALBUM_, QM_PLAYLIST_ = 1, 4, 6, 8


def collect(fw, ui, qm, kind, r, cls=0):
    qm('qm_kind').value, qm('qm_cls', C.c_uint).value = kind, cls
    return [field(t, 'path') for t in ui.deques[fw.fn('qm_collect', C.c_long, C.c_void_p)(r)]]


def test_a_song_row_s_tracks_are_the_song(fw, ui, song, qm):
    assert collect(fw, ui, qm, QM_SONG_, song(b'/m/a.flac')) == [b'/m/a.flac']


def test_a_folder_row_s_tracks_take_in_its_subfolders(fw, ui, song, qm):
    tree = {b'/mnt/mmc/Music/Album': [song(b'/mnt/mmc/Music/Album/1.flac'), song(name=b'CD2', kind=4),
                                     song(name=b'.hidden', kind=4)],
            b'/mnt/mmc/Music/Album/CD2': [song(b'/mnt/mmc/Music/Album/CD2/2.flac')],
            b'/mnt/mmc/Music/Album/.hidden': [song(b'/mnt/mmc/Music/Album/.hidden/3.flac')]}
    fw.mock('toolsLoadDirectory', lambda path, *_: ui.deques[fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value]
            .extend(tree.get(C.string_at(path), [])) or 0)
    fw.var('fw_ctx_g_folder_path', C.c_char * 1024).value = b'/mnt/mmc/Music'
    assert collect(fw, ui, qm, QM_FOLDER_, song(name=b'Album', kind=4)) == [b'/mnt/mmc/Music/Album/1.flac',
                                                                              b'/mnt/mmc/Music/Album/CD2/2.flac']


def test_a_folder_is_queued_under_the_watchdog_s_long_span(fw, ui, qm, song, power):
    asked, seen = long_span(power), []
    fw.mock('toolsLoadDirectory', lambda *_: seen.append(asked()) or 0)
    collect(fw, ui, qm, QM_FOLDER_, song(name=b'Album', kind=4))
    assert seen == [1]


def test_a_playlist_row_s_tracks_leave_out_spoken_ones(fw, ui, song, qm):
    rows = [song(b'/mnt/mmc/Music/a.flac'), song(b'/mnt/mmc/Podcasts/ep.mp3'), song(b'/mnt/mmc/Music/x', kind=4),
            song(b'/mnt/mmc/Music/b.flac')]
    asked = []
    fw.mock('getMusicByPlayList', lambda n, *_: asked.append(n) or ui.deques[fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value]
            .extend(rows) or 0)
    fw.mock('tk_str_start_with', lambda s, prefix, *_: C.string_at(s).startswith(C.string_at(prefix)))
    playlist = song(kind=4, disc=7)  # a playlist row: its cd_num
    assert collect(fw, ui, qm, QM_PLAYLIST_, playlist) == [b'/mnt/mmc/Music/a.flac', b'/mnt/mmc/Music/b.flac'] and asked == [7]
    assert len(fw.calls('fw__deque_push_back')) == 2 and not fw.calls('fw_deque_assign')


def album_songs(fw, ui, song, qm):
    """A row whose tracks are two songs in a card app's favdir (a playlist row's, the simplest to give): its files."""
    rows = [song(b'/mnt/mmc/Jellyfin/A/1.flac'), song(b'/mnt/mmc/Jellyfin/A/2.flac')]
    fw.mock('getMusicByPlayList', lambda n, *_: ui.deques[fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value]
            .extend(rows) or 0)
    files = Files(fw)
    favdir_card(fw, files.files)
    qm('qm_kind').value = QM_PLAYLIST_
    return files


def test_an_album_s_favourite_is_told_for_each_of_its_songs(fw, ui, song, qm):
    files = album_songs(fw, ui, song, qm)
    fw.fn('rate_album_favs', None, C.c_void_p, C.c_int)(song(kind=4, disc=7), 1)
    assert files.files['/mnt/mmc/.jf/fav.log'] == b''.join(b'\npath\t1\t/mnt/mmc/Jellyfin/A/%d.flac\n' % i
                                                         for i in (1, 2))


def test_an_album_s_unfavourite_is_told_only_for_songs_that_were_favourites(fw, ui, song, qm):
    """A song liked on the app's server and never hearted here isn't the Q2's to unlike."""
    files = album_songs(fw, ui, song, qm)
    fw.mock('checkFavExist', lambda r, *_: field(r, 'path').endswith(b'/2.flac'))
    fw.fn('rate_album_favs', None, C.c_void_p, C.c_int)(song(kind=4, disc=7), 0)
    assert files.files['/mnt/mmc/.jf/fav.log'] == b'\npath\t0\t/mnt/mmc/Jellyfin/A/2.flac\n'
    assert len(fw.calls('deleteMusicFromFav')) == 2  # My Fav is cleared of both as before


@pytest.mark.parametrize('on, write', [(1, 'batch_add_file'), (0, 'deleteMusicFromFav')])
def test_an_album_s_favourite_is_written_under_the_watchdog_s_long_span(fw, ui, song, qm, power, on, write):
    """A write a song in one pass, and the Unknown Album card holds every song without an album."""
    album_songs(fw, ui, song, qm)
    seen, asked = [], long_span(power)
    fw.mock(write, lambda *_: seen.append(asked()) or 0)
    fw.fn('rate_album_favs', None, C.c_void_p, C.c_int)(song(kind=4, disc=7), on)
    assert seen and set(seen) == {1}


def test_an_album_s_favourite_stops_telling_at_the_first_refusal(fw, ui, song, qm):
    files = album_songs(fw, ui, song, qm)
    tried = []
    fw.mock('fw_fopen', lambda path, mode, *_: tried.append(C.string_at(path)) or 0 if C.string_at(path).endswith(b'fav.log')
            else files.fopen(path, mode))
    fw.fn('rate_album_favs', None, C.c_void_p, C.c_int)(song(kind=4, disc=7), 1)
    assert tried == [b'/mnt/mmc/.jf/fav.log'] and ui.toasts == ['Favourite not sent to the app']


def test_a_cover_s_tracks_are_its_album_in_order(fw, ui, song, qm):
    albums = Albums(fw, ui, song)
    assert collect(fw, ui, qm, QM_COVERALBUM_, albums.songs[b'Blue'][0]) == [b'/m/blue/1.flac', b'/m/blue/x.flac']


@pytest.mark.parametrize('mode, forced', [(2, 2), (0, 0)])
def test_play_next_in_stock_shuffle_forces_the_track_next(fw, ui, song, st, qm, mcl, mode, forced):
    a, b, c = song(b'/m/a.flac'), song(b'/m/b.flac'), song(b'/m/c.flac')
    held = HeldRows(fw)  # the queue holds its own copies, as libcstl's: Play Next turns them into place by their bytes
    queue = held.rows([a, b])
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = queue
    C.c_uint64.from_address(O['MCL_POOL']).value = held.new()
    mcl.type, mcl.pos, mcl.mode, mcl.lastpos = LIBRARY, 0, mode, -1
    qm('qm_kind').value = QM_SONG_
    assert fw.fn('queue_menu__qm_apply', C.c_int, C.c_void_p, C.c_int)(held.new([c]), 1) == 1
    assert [field(r, 'path') for r in held[queue]] == [field(r, 'path') for r in (a, c, b)]
    assert st('qm_forced', C.c_uint).value == forced
    assert st('qm_forced_hash', C.c_uint).value == fw.fn('rec_hash', C.c_uint, C.c_void_p)(c)


# Rated albums.
def rated_albums(fw, ui, song, hearts=0):
    """The Library's albums A and B (stock's list, its album split and its music albums all the two), A rated."""
    files = Files(fw)
    rows = [song(b'/m/a/1.flac', album=b'A', id_=1), song(b'/m/b/1.flac', album=b'B', id_=2)]
    put = lambda *_: ui.deques[fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value].extend(rows) or 2  # noqa: E731
    fw.mock('getAllAlbum', put)
    fw.mock('toolsQueryDbTable', put)
    if hearts:
        album_id = fw.fn('album_id', C.c_uint, C.c_void_p)(rows[0])
        assert fw.fn('rate_keep', C.c_int, C.c_int, C.c_uint, C.c_int)(1, album_id, hearts) == 1
    call(fw, 'rated_albums')
    return files


def test_albums_none_of_them_rated_says_so(fw, ui, song):
    rated_albums(fw, ui, song)
    assert ui.toasts == ['No rated albums yet'] and not ui.windows


def test_a_rated_album_opens_cover_flow_on_it_alone(fw, ui, song):
    rated_albums(fw, ui, song, hearts=4)
    assert not ui.toasts and ui.name[ui.top()] == 'coverflow_page'
    cf = fw.var('cf', C.c_void_p * 10)  # page body covers slide name artist title albums tracks stock
    assert [field(r, 'album') for r in ui.deques[cf[7]]] == [b'A']  # the covers shown: B has no hearts


def test_a_card_app_s_album_songs_are_in_track_order(fw, ui, song):
    card = Card(fw, ui, song, APP_SONGS)
    songs = fw.fn('app_album_songs', C.c_long, C.c_char_p)(APP)
    assert card.paths(ui.deques[songs]) == sorted(APP_SONGS)


@pytest.mark.parametrize('query, titles', [(b'moon', [b'Blue Moon']), (b'ELVIS', [b'Blue Moon', b'02 Untitled']),
                                           (b'hits', [b'Blue Moon']), (b'untitled', [b'02 Untitled']), (b'zz', []),
                                           (b'', [b'Blue Moon', b'02 Untitled', b'Other'])])
def test_add_songs_search_matches_title_artist_or_album(fw, ui, song, query, titles):
    rows = [song(b'/m/1.flac', b'Blue Moon', b'Elvis', b'Hits'), song(b'/m/02 Untitled.flac', b'', b'elvis'),
            song(b'/m/3.flac', b'Other', b'Someone', b'Else')]
    ple = fw.var('playlists__ple', Ple)
    ple.picker, ple.query = ui.deques.new(rows), query
    fw.fn('playlists__ple_filter', None)()
    name = fw.fn('track_name', C.c_char_p, C.c_char_p, C.c_uint, C.c_void_p)
    out = C.create_string_buffer(64)
    matches = C.cast(ple.match, C.POINTER(C.c_void_p))
    assert [name(out, 64, matches[i]) for i in range(ple.nmatch)] == titles


def test_add_songs_search_with_no_picker_matches_nothing(fw, ui):
    ple = fw.var('playlists__ple', Ple)
    fw.fn('playlists__ple_filter', None)()
    assert ple.nmatch == 0 and not ple.match


def test_add_songs_stops_at_the_first_hidden_match_and_can_still_find_the_last_song(fw, ui, song):
    other, last = song(b'/m/a.flac', b'Other'), song(b'/m/b.flac', b'Last')
    ple = fw.var('playlists__ple', Ple)
    ple.picker = ui.deques.new([other] * 1000 + [last])
    search = fw.fn('playlists__ple_filter', None)
    search()
    assert ple.nmatch == 501 and len(fw.calls('fw_deque_at')) == 501
    ple.query = b'last'
    search()
    assert ple.nmatch == 1 and C.c_void_p.from_address(ple.match).value == last


@pytest.mark.parametrize('selected, size, kept', [(1, 3, 1), (5, 3, 2), (2, 0, 0)])
def test_a_playlist_read_again_keeps_the_selection_in_it(fw, ui, song, selected, size, kept):
    rows = [song(b'/m/%d.flac' % i) for i in range(size)]
    asked = []
    # the stored order, whatever stock's Sort shows the playlist in
    fw.mock('sort_playlist_addtime', lambda n, *_: asked.append(n) or ui.deques[fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value]
            .extend(rows) or 0)
    ple = fw.var('playlists__ple', Ple)
    old = ui.deques.new([1])
    ple.songs, ple.dest, ple.selected = old, 4, selected
    fw.fn('playlists__ple_reload', None)()
    assert ui.deques[ple.songs] == rows and ple.selected == kept and asked == [4]
    assert old not in ui.deques.lists  # the old list went


def test_a_picker_row_s_check_sits_at_its_end(fw, ui):
    item = ui.new('list_item_create', 0, 0, 0, 375, 48)
    label = ui.new('hscroll_label_create', item, 20, 0, 335, 48)  # the caption across the row
    tick = fw.fn('playlists__ple_tick', C.c_void_p, C.c_void_p)(item)
    assert ui.image[tick] == 'select' and ui.kids[item] == [label, tick]
    tx, ty, tw, th = struct.unpack_from('<4i', ui.blocks[tick])
    assert tx + tw <= 375 and (ty, th) == (0, 48)  # in the row, its height
    (_, (w, x, y, width, h, _)), = fw.calls('widget_move_resize')
    assert w == label and (x, y, h) == (20, 0, 48) and 0 < width and x + width <= tx  # the caption stops short of it
    assert fw.fn('playlists__ple_tick', C.c_void_p, C.c_void_p)(None) is None


def test_the_editor_s_close_frees_all_but_the_held_key(fw, ui):
    ple = fw.var('playlists__ple', Ple)
    songs, picker = ui.deques.new([1]), ui.deques.new([2])
    ple.songs, ple.picker, ple.timer, ple.key, ple.dest = songs, picker, 33, KEY_CENTER, 5
    fw.fn('playlists__ple_closed', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert [c[1][0] for c in fw.calls('timer_remove')] == [33]
    assert not ui.deques.lists and (ple.songs, ple.picker, ple.dest, ple.key) == (None, None, 0, KEY_CENTER)


class Playlists:
    """playlist's rows by id: (cd_num, fileurl, time, time_end), in stock's table on SQLite, which runs what ple_mutate
    sends as sqlite3_exec does: its statements, a failure where asked (which refuses the batch before it runs), and
    the rows as the database has them. It runs the host's SQLite, so a statement only the device's 3.19.3 refuses
    isn't caught."""
    def __init__(self, fw, rows, fail=(), opens=True):
        self.fail, self.opens, self.log, self.keep = fail, opens, [], []
        self.db = sqlite3.connect(':memory:', isolation_level=None)  # the statements' own begin, commit and rollback
        self.db.execute(messy_playlists.DDL)
        self.db.executemany('insert into playlist(id, cd_num, fileurl, time, time_end) values (?, ?, ?, ?, ?)',
                            [(i, cd, url.decode(), cue, end) for i, (cd, url, cue, end) in rows.items()])
        fw.mock('sqlite3_open', lambda path, db, *_: 14 if not self.opens else C.c_void_p.from_address(db).__setattr__('value', 0xdb) or 0)
        fw.mock('sqlite3_exec', self.run)
        fw.mock('sqlite3_close', self.close)

    def close(self, *_):
        """sqlite3_close: a transaction left open goes back, as SQLite's own close does."""
        self.log.append('close')
        if self.db.in_transaction:
            self.db.execute('rollback')

    @property
    def rows(self):
        return {i: (cd, url.encode(), cue, end)
                for i, cd, url, cue, end in self.db.execute('select id, cd_num, fileurl, time, time_end from playlist')}

    def run(self, db, sql, callback, ctx, *_):
        sql = C.string_at(sql).decode()
        self.log.append(sql)
        if any(f in sql for f in self.fail):
            return 1
        for statement in filter(str.strip, sql.split(';')):  # ple_mutate's hold no quoted ';'
            try:
                found = self.db.execute(statement).fetchall()
            except sqlite3.Error as e:
                return e.sqlite_errorcode & 0xFF  # the primary code, as sqlite3_exec returns
            for values in found if callback else ():
                cells = (C.c_char_p * len(values))(*[None if v is None else str(v).encode() for v in values])
                self.keep.append(cells)
                if ROW(callback)(ctx, len(values), cells, None):
                    return 4  # SQLITE_ABORT
        return 0


def entry(song, id_, path, cue=0, end=0):
    return song(path, id_=id_, cue=cue, end=end)


def mutate(fw, dest, a, b=None):
    return fw.fn('playlists__ple_mutate', C.c_int, C.c_int, C.c_void_p, C.c_void_p)(dest, a, b)


def test_moving_a_playlist_song_swaps_two_rows(fw, song):
    db = Playlists(fw, {201: (3, b'/m/a.flac', 0, 0), 202: (3, b'/m/b.flac', 0, 0), 300: (4, b'/m/c.flac', 0, 0)})
    assert mutate(fw, 3, entry(song, 201, b'/m/a.flac'), entry(song, 202, b'/m/b.flac')) == 1
    assert db.rows == {201: (3, b'/m/b.flac', 0, 0), 202: (3, b'/m/a.flac', 0, 0), 300: (4, b'/m/c.flac', 0, 0)}
    assert db.log[:2] == ['PRAGMA busy_timeout=500', 'begin immediate'] and db.log[-2:] == ['commit', 'close']


def test_removing_a_playlist_song_deletes_its_row(fw, song):
    db = Playlists(fw, {201: (3, b'/m/a.flac', 10, 20), 202: (3, b'/m/b.flac', 0, 0)})
    assert mutate(fw, 3, entry(song, 201, b'/m/a.flac', 10, 20)) == 1
    assert db.rows == {202: (3, b'/m/b.flac', 0, 0)} and db.log[-2] == 'commit'


@pytest.mark.parametrize('rows', [
    {201: (3, b'/m/other.flac', 0, 0), 202: (3, b'/m/b.flac', 0, 0)},  # another song there since
    {201: (3, b'/m/a.flac', 5, 0), 202: (3, b'/m/b.flac', 0, 0)},  # another CUE track of the file
    {201: (3, b'/m/a.flac', 0, 5), 202: (3, b'/m/b.flac', 0, 0)},  # another CUE end
    {201: (4, b'/m/a.flac', 0, 0), 202: (3, b'/m/b.flac', 0, 0)},  # in another playlist
    {202: (3, b'/m/b.flac', 0, 0)},  # gone
])
def test_a_playlist_changed_since_it_was_read_is_left_as_it_is(fw, song, rows):
    db = Playlists(fw, rows)
    assert mutate(fw, 3, entry(song, 201, b'/m/a.flac'), entry(song, 202, b'/m/b.flac')) == 0
    assert db.rows == rows and db.log[-2:] == ['rollback', 'close']


def test_no_id_left_above_the_top_one_leaves_the_playlist(fw, song):
    rows = {201: (3, b'/m/a.flac', 0, 0), 202: (3, b'/m/b.flac', 0, 0), 2 ** 31 - 1: (9, b'/m/z.flac', 0, 0)}
    db = Playlists(fw, rows)
    assert mutate(fw, 3, entry(song, 201, b'/m/a.flac'), entry(song, 202, b'/m/b.flac')) == 0
    assert db.rows == rows and 'rollback' in db.log


@pytest.mark.parametrize('fail, rolled', [(('begin',), False), (('update',), True), (('commit',), True)])
def test_a_database_that_refuses_leaves_the_playlist(fw, song, fail, rolled):
    rows = {201: (3, b'/m/a.flac', 0, 0), 202: (3, b'/m/b.flac', 0, 0)}
    db = Playlists(fw, rows, fail=fail)
    assert mutate(fw, 3, entry(song, 201, b'/m/a.flac'), entry(song, 202, b'/m/b.flac')) == 0
    assert db.rows == rows and ('rollback' in db.log) == rolled and db.log[-1] == 'close'


def test_a_database_that_will_not_open_is_left(fw, song):
    db = Playlists(fw, {}, opens=False)
    assert mutate(fw, 3, entry(song, 201, b'/m/a.flac')) == 0 and db.log == []


def test_a_move_takes_the_ids_as_they_are_and_parks_a_song_at_the_top_id_there_is_room_for(fw, song):
    """A playlist's songs keep the ids stock gave them, gaps and all, from 101 (the playlists' own rows are 100 and
    under). The swap parks one above every id in the table, here the last a 32-bit id has (2147483647), and leaves
    no id behind."""
    rows = {101: (3, b'/m/a.flac', 0, 0), 405: (3, b'/m/b.flac', 0, 0), 2 ** 31 - 2: (9, b'/m/z.flac', 0, 0)}
    db = Playlists(fw, rows)
    assert mutate(fw, 3, entry(song, 101, b'/m/a.flac'), entry(song, 405, b'/m/b.flac')) == 1
    assert db.rows == {101: (3, b'/m/b.flac', 0, 0), 405: (3, b'/m/a.flac', 0, 0), 2 ** 31 - 2: (9, b'/m/z.flac', 0, 0)}


# After Upload Scrobbles, with a secrets app keeping the logins (scrobble.c secrets_save sets ask).

PROMPT = 'Logins saved in Vault.'


def asked(fw, ui, answer, ask=3, ok=1, sent=1):
    """Upload Scrobbles ended with ask set; answer: the Remove prompt's (10 Remove). (every dialog's first line, in
    turn; config.ini's writes)"""
    scrobbler = Scrobbler(fw)
    seen, saved = [], []

    def show(name, info, *_):
        seen.append(C.string_at(info + 8).decode())
        if seen[-1] == PROMPT:
            assert C.string_at(info + 8 + 0x200) == b'Remove them from the card?'  # stock's two-line prompt
        return answer if seen[-1] == PROMPT else 0
    fw.mock('navigator_to_with_context', show)
    fw.mock('write_int_config', lambda v, s, k, *_: saved.append((v, C.string_at(s), C.string_at(k))))
    call(fw, 'upload_scrobbles')
    scrobbler.ends(ok, sent)
    scrobbler.up.ask, scrobbler.up.name = ask, b'Vault'
    ui.fire('upload_wait')
    return seen, saved


def test_remove_is_offered_once_the_app_keeps_the_logins(fw, ui):
    seen, saved = asked(fw, ui, 10)
    assert seen.count(PROMPT) == 1 and saved == []
    assert seen[-1] == "Couldn't save scrobble settings"  # no file here: scrobble_strip fails


def test_any_other_answer_does_nothing(fw, ui):
    seen, saved = asked(fw, ui, 0)
    assert seen[-1] == PROMPT and saved == []  # asked again after the next upload that sends


@pytest.mark.parametrize('why', ['failed', 'nothing sent', 'nothing to offer'])
def test_remove_isn_t_offered(fw, ui, why):
    seen, saved = asked(fw, ui, 10, ask=0 if why == 'nothing to offer' else 3, ok=0 if why == 'failed' else 1,
                        sent=0 if why == 'nothing sent' else 1)
    assert PROMPT not in seen and saved == []


@pytest.mark.parametrize('missing, says', [(1, 'Add your logins back to scrobble settings'),
                                           (2, "Vault didn't answer: try again")])
def test_logins_the_app_can_t_fill_say_so(fw, ui, missing, says):
    """1: the app answered without them; 2: it didn't answer (secrets.c), so the copy may well be there."""
    scrobbler = Scrobbler(fw)
    call(fw, 'upload_scrobbles')
    scrobbler.ends(0, 0)
    scrobbler.up.missing, scrobbler.up.name = missing, b'Vault'
    ui.fire('upload_wait')
    assert ui.toasts[1:] == [says]
