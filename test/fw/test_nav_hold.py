"""The Play/Pause hold (navigation.c's keylong) and what it reaches: queue_menu.c's queue menu (docs/internals.md#queue-menu) and
playlists.c's playlist editor, Playlists' More page and Classic's Playlists rows, then the UI loop's polls that keep
a place, a listen and the state record (resume, library_lists.c's Most Played, scrobbling, and system.c's charge
limit, watchdog and q2-state)."""
import ctypes as C
import re
import sqlite3
import struct

import pytest

import host
import test_nav_loop as NL  # Now Playing's update (NP_UPDATE) and the window manager's paint (Wm)
from conftest import O, Config, Deques, Files, Game, Rows, claim, favdir_card, fnv1a, high_halves, in_fork, libc, ui_name
from test_nav_display_library import Ple  # playlists.c's editor state
from test_navigation import directory
from test_coverflow import PLAYLISTS, Cf  # coverflow.c's state, and its scope for the playlists' covers
from test_e2e_library import QA  # queue_menu.c's actions by name
from test_playlist_art import real_sqlite
from test_nav_loop import stock_bytes  # noqa: F401 (fixture)
from test_nav_playing import rename_row  # noqa: F401
from test_playlist_repair import PLAYLIST, Repair  # playlist_repair.c's state
from test_station import stn  # station.c's state
from test_headset import source, top_window  # a source app as the owner, and a page on top

W_X, W_PARENT, W_EMITTER = O['W_X'], O['W_PARENT'], O['W_EMITTER']
EMIT_TYPE, EMIT_NEXT = O['EMIT_TYPE'], O['EMIT_NEXT']
EVENT_TYPE, EVENT_KEY, EVENT_X, EVENT_Y, EVENT_TARGET = (O[k] for k in ('EVENT_TYPE', 'EVENT_KEY', 'EVENT_X', 'EVENT_Y',
                                                                         'EVENT_TARGET'))
EVT_DESTROY, EVT_CLICK, EVT_KEY_UP, EVT_IM_ACTION = O['EVT_DESTROY'], O['EVT_CLICK'], O['EVT_KEY_UP'], O['EVT_IM_ACTION']
EVT_WINDOW_CLOSE, EVT_POINTER_ABORT, EVT_POINTER_UP_BEFORE = O['EVT_WINDOW_CLOSE'], O['EVT_POINTER_ABORT'], O['EVT_POINTER_UP_BEFORE']
KEY_PLAY, KEY_RETURN, KEY_BACK_BTN, KEY_FWD_BTN = O['KEY_PLAY'], O['KEY_RETURN'], O['KEY_BACK_BTN'], O['KEY_FWD_BTN']
KEY_NEXT = O['KEY_NEXT']
REC_ID, REC_NAME, REC_PATH, REC_TITLE, REC_ALBUM, REC_ARTIST = (O[k] for k in ('REC_ID', 'REC_NAME', 'REC_PATH', 'REC_TITLE',
                                                                              'REC_ALBUM', 'REC_ARTIST'))
REC_TYPE, REC_TRACK, REC_DISC, REC_CUE_START = (O[k] for k in ('REC_TYPE', 'REC_TRACK', 'REC_DISC',
                                                                            'REC_CUE_START'))
TIMER_CTX, INPUT_KEYS, INPUT_KEY_SIZE, INPUT_KEY_TIME = O['TIMER_CTX'], O['INPUT_KEYS'], O['INPUT_KEY_SIZE'], O['INPUT_KEY_TIME']
PLAYLIST_ADD_MODE, G_ALLSELECT_FLAG = O['PLAYLIST_ADD_MODE'], O['G_ALLSELECT_FLAG']
STOP = 11
PLAYLIST_PICK, PLAYLIST_KEYUP = 0x4b49b0, 0x4f2a24  # playlists.c's stock handlers
PL_SELECT_ALL, PL_NEW, PL_EDIT, PL_IMPORT, PL_EXPORT, PL_DELETE, PL_DONE = range(7)
PL_STOCK = [0x4b4814, 0x4b4714, 0x4b4644, 0x4b5f88, 0x4b5de0, 0x4b5c78, 0x4b475c]  # pl_stock[]: stock's own handlers
PL_MARK_X = 333
SETS = host.tools_theme.geometry_sets(host.tools_theme.builtins())
THEMES = host.tools_theme.builtins()


def cstr(address):
    return C.string_at(address).decode('utf-8', 'replace') if address else None


# Records.
class Records:
    """stSongInfo rows as the Q2 lays them out, read by a 64-bit P(): each 4-byte field from REC_NAME (0x08) to the
    cover (0x28) is a pointer the C may read, and P() reads it with the next field as its high half. So each field's
    word is the low half of its own string's address and the high half of the field before's: every field reads as
    a string of its own (empty unless given), each in a page mapped there, past AddressSanitizer's shadow."""
    FIRST, LAST = REC_NAME, 0x2c  # the words: 0x2c is only the cover's high half
    HIGHS = high_halves(0x400)

    def __init__(self):
        self.libc = libc
        self.pages, self.keep = set(), []
        # this file's high halves (conftest.high_halves), each a string's high half once; its low half may sit near
        # its page's end, so page() maps the next page too
        self.words = iter(self.HIGHS)

    def page(self, address):
        page = address & ~0xfff
        if page not in self.pages:
            assert self.libc.mmap(page, 0x2000, 3, 0x100022, -1, 0) == page  # MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE
            self.pages.add(page)

    def __call__(self, kind=8, id_=0, disc=0, cue=0, end=0, track=0, **fields):
        """A record: name, path, title, album, artist (bytes or str) at their fields; the rest empty strings."""
        named = {REC_NAME: 'name', REC_PATH: 'path', REC_TITLE: 'title', REC_ALBUM: 'album', REC_ARTIST: 'artist',
                 0x1c: 'genre', 0x20: 'composer', 0x24: 'album_artist'}
        assert set(fields) <= set(named.values()), fields
        r = C.create_string_buffer(0x60)
        words = [next(self.words) for _ in range(self.FIRST, self.LAST + 4, 4)]
        for i, off in enumerate(range(self.FIRST, self.LAST + 4, 4)):
            struct.pack_into('<I', r, off, words[i])
        strings = {}
        for i, off in enumerate(range(self.FIRST, self.LAST, 4)):
            address = words[i] | words[i + 1] << 32
            self.page(address)
            value = fields.get(named.get(off, ''), b'')
            value = strings[off] = value.encode() if isinstance(value, str) else value
            C.memmove(address, value + b'\0', len(value) + 1)
        struct.pack_into('<ii', r, REC_ID, id_, 0)
        struct.pack_into('<i', r, REC_TYPE, kind)
        struct.pack_into('<i', r, REC_TRACK, track)
        struct.pack_into('<i', r, REC_DISC, disc)
        struct.pack_into('<ii', r, REC_CUE_START, cue, end)
        self.keep.append(r)
        # each field, read as P() reads it, is its own string: the numbers packed after left the words alone
        assert all(field(C.addressof(r), off) == s.decode('utf-8', 'replace') for off, s in strings.items())
        return C.addressof(r)

    def close(self):
        for page in self.pages:
            self.libc.munmap(page, 0x2000)


@pytest.fixture
def recs():
    made = Records()
    yield made
    made.close()


def field(r, off):
    return cstr(C.c_void_p.from_address(r + off).value)


# AWTK, as far as the C reads it.
class Node:
    """A widget: a zeroed block holding its rect, parent and click emitter at stock's offsets; the rest here."""
    def __init__(self, kind, parent):
        self.block, self.emitter = C.create_string_buffer(0x200), C.create_string_buffer(8)
        self.addr = C.addressof(self.block)
        C.c_void_p.from_address(self.addr + W_PARENT).value = parent or None
        C.c_void_p.from_address(self.addr + W_EMITTER).value = C.addressof(self.emitter)
        self.kind, self.parent, self.children = kind, parent, []
        self.name = self.text = self.image = ''
        self.visible, self.props, self.on, self.strings, self.tr = 1, {}, [], [], False

    def rect(self):
        return struct.unpack_from('<4i', self.block, W_X)

    def link(self):
        """emitter_on's items as click_bound walks them: {ctx @0, type @8, handler @12, pending_remove, next}."""
        address = 0
        for item in reversed(self.on):
            C.c_void_p.from_address(C.addressof(item[3])).value = item[2] or None
            C.c_int.from_address(C.addressof(item[3]) + EMIT_TYPE).value = item[0]
            C.c_void_p.from_address(C.addressof(item[3]) + 12).value = item[1] or None
            C.c_void_p.from_address(C.addressof(item[3]) + EMIT_NEXT).value = address or None
            address = C.addressof(item[3])
        C.c_void_p.from_address(C.addressof(self.emitter)).value = address or None


class Ui:
    """Widgets, the window stack, timers, the navigator and toasts, mocked over the stubs: what a page's code builds
    can be read back, its handlers fired and its timers run as the next loop pass would."""
    def __init__(self, fw):
        self.fw, self.nodes, self.errors = fw, {}, []
        self.wm = self.new('window_manager', 0)
        self.stack, self.timers, self.toasts, self.went, self.closed, self.dispatched = [], {}, [], [], [], []
        self.routes, self.answers, self.contexts = {}, {}, []
        self.keys = C.create_string_buffer(INPUT_KEYS + 16 * INPUT_KEY_SIZE)
        self.pressed, self.ids, self.held = 0, 0, []
        mocks = {
            'window_manager': lambda *_: self.wm,
            'window_manager_get_top_window': lambda *_: self.top(),
            'window_manager_get_pointer_pressed': lambda *_: self.pressed,
            'window_manager_get_input_device_status': lambda *_: C.addressof(self.keys),
            'window_manager_close_window_force': lambda wm, w, *_: self.close(w),
            'window_create': lambda *_: self.window(''),
            'window_close': lambda w, *_: self.close(w),
            'widget_factory_create_widget': lambda f, kind, parent, x, y, w, *_: self.child(parent, cstr(kind), x, y, w, 0),
            'widget_get_child': lambda w, i, *_: self.kid(w, C.c_int(i).value),
            'widget_count_children': lambda w, *_: len(self.kids(w)),
            'widget_lookup': lambda w, name, deep, *_: self.lookup(w, cstr(name), C.c_int(deep).value),
            'widget_get_prop_int': lambda w, name, d, *_: self.prop(w, cstr(name), C.c_int(d).value),
            'widget_get_prop_bool': lambda w, name, d, *_: self.prop(w, cstr(name), C.c_int(d).value),
            'widget_get_prop_str': lambda w, name, d, *_: self.prop_str(w, cstr(name), d),
            'widget_set_prop_int': lambda w, name, v, *_: self.set(w, cstr(name), C.c_int(v).value),
            'widget_set_prop_str': lambda w, name, v, *_: self.set(w, cstr(name), cstr(v)),
            'widget_set_name': lambda w, name, *_: self.attr(w, 'name', cstr(name)),
            'widget_get_type': lambda w, *_: self.c(w, self.nodes[w].kind) if w in self.nodes else 0,
            'widget_get_visible': lambda w, *_: self.nodes[w].visible if w in self.nodes else 0,
            'widget_set_visible': lambda w, v, *_: self.attr(w, 'visible', C.c_int(v).value),
            'widget_set_text_utf8': lambda w, s, *_: self.attr(w, 'text', cstr(s)),
            'widget_set_tr_text': lambda w, s, *_: self.attr(w, 'text', cstr(s)) or self.attr(w, 'tr', True),
            'widget_get_text_utf8': self.get_text,
            'widget_get_text': lambda w, *_: self.wide(w),
            'widget_move_resize': lambda w, x, y, ww, h, *_: self.place(w, x, y, ww, h),
            'widget_resize': lambda w, ww, h, *_: self.place(w, self.nodes[w].rect()[0], self.nodes[w].rect()[1], ww, h)
            if w in self.nodes else 0,
            'widget_on': lambda w, kind, fn, ctx, *_: self.bind(w, C.c_int(kind).value, fn, ctx),
            'widget_off_by_func': lambda w, kind, fn, ctx, *_: self.unbind(w, C.c_int(kind).value, fn, ctx),
            'widget_destroy_children': lambda w, *_: self.nodes[w].children.clear() if w in self.nodes else 0,
            'widget_restack': lambda w, at, *_: self.restack(w, C.c_int(at).value),
            'widget_use_style': lambda w, s, *_: self.set(w, 'style', cstr(s)),
            'image_base_set_image': lambda w, s, *_: self.attr(w, 'image', cstr(s)),
            'timer_add': self.add_timer,
            'timer_remove': lambda t, *_: self.timers.pop(C.c_uint(t).value, None) and 0,
            'navigator_to': lambda name, *_: self.go(cstr(name), 0),
            'navigator_to_with_context': lambda name, ctx, *_: self.go(cstr(name), ctx),
            'navigator_window_is_exist': lambda name, *_: any(self.nodes[w].name == cstr(name) for w in self.stack),
            'navigator_back': lambda *_: self.back(),
            'pointer_event_init': self.pointer_event,
            'stock_dispatch_trampoline': lambda w, e, *_: self.dispatched.append((w, C.c_int.from_address(e + EVENT_TYPE).value)),
            'tk_str_start_with': lambda s, prefix, *_: bool(s) and C.string_at(s).startswith(C.string_at(prefix)),
        }
        for kind in ('list_item', 'button', 'image', 'hscroll_label', 'label', 'list_view', 'scroll_view'):
            mocks[f'{kind}_create'] = lambda parent, x, y, w, h, *_, kind=kind: self.child(parent, kind, x, y, w, h)
        for name, fn in mocks.items():
            fw.mock(name, self.guard(fn))
        fw.var('g_backlight_status', C.c_ubyte).value = 1

    def guard(self, fn):
        """A mock's exception is kept: ctypes would print it and answer 0."""
        def run(*args):
            try:
                return fn(*args)
            except Exception as e:  # noqa: BLE001
                self.errors.append(repr(e))
                raise
        return run

    def new(self, kind, parent):
        node = Node(kind, parent)
        self.nodes[node.addr] = node
        return node.addr

    def child(self, parent, kind, x=0, y=0, w=0, h=0):
        address = self.new(kind, parent)
        if parent in self.nodes:
            self.nodes[parent].children.append(address)
        self.place(address, x, y, w, h)
        return address

    def window(self, name, kind='window'):
        address = self.new(kind, self.wm)
        self.nodes[address].name = name
        self.stack.append(address)
        return address

    def top(self):
        return self.stack[-1] if self.stack else 0

    def close(self, w):
        if w in self.stack:
            self.stack.remove(w)
            self.closed.append(w)
            self.fire(w, EVT_DESTROY)
        return 0

    def back(self):
        self.went.append('back')
        if self.stack:
            self.close(self.stack[-1])
        return 0

    def go(self, name, ctx):
        if name == 'dialog/msginfo_dialog':
            self.toasts.append(cstr(ctx + 8))
            return 0
        self.went.append(name)
        self.contexts.append((name, ctx))
        if name in self.routes:
            self.routes[name](ctx)
        return self.answers.get(name, 0)

    def kids(self, w):
        return self.nodes[w].children if w in self.nodes else []

    def kid(self, w, i):
        kids = self.kids(w)
        return kids[i] if 0 <= i < len(kids) else 0

    def lookup(self, w, name, deep):
        for k in self.kids(w):
            if self.nodes[k].name == name:
                return k
            if deep and (found := self.lookup(k, name, deep)):
                return found
        return 0

    def prop(self, w, name, default):
        value = self.nodes[w].props.get(name, default) if w in self.nodes else default
        return value if isinstance(value, int) else default

    def c(self, w, text):
        buf = C.create_string_buffer(text.encode())
        self.nodes[w].strings.append(buf)
        return C.addressof(buf)

    def prop_str(self, w, name, default):
        node = self.nodes.get(w)
        value = None if node is None else node.name if name == 'name' else node.image if name == 'image' else node.props.get(name)
        return self.c(w, value) if isinstance(value, str) and value else default

    def set(self, w, name, value):
        if w in self.nodes:
            self.nodes[w].props[name] = value
        return 0

    def attr(self, w, name, value):
        if w in self.nodes:
            setattr(self.nodes[w], name, value)
        return 0

    def get_text(self, w, out, n, *_):
        data = self.nodes[w].text.encode()[:n - 1] if w in self.nodes else b''
        C.memmove(out, data + b'\0', len(data) + 1)
        return 0

    def wide(self, w):
        if w not in self.nodes:
            return 0
        chars = [ord(ch) for ch in self.nodes[w].text] + [0]
        buf = (C.c_uint * len(chars))(*chars)
        self.nodes[w].strings.append(buf)
        return C.addressof(buf)

    def place(self, w, x, y, ww, h):
        if w in self.nodes:
            struct.pack_into('<4i', self.nodes[w].block, W_X, *(C.c_int(v).value for v in (x, y, ww, h)))
        return 0

    def bind(self, w, kind, fn, ctx):
        if w not in self.nodes or not fn:  # emitter_on refuses no handler (TK_INVALID_ID)
            return 0
        self.ids += 1
        self.nodes[w].on.append([kind, fn, ctx, C.create_string_buffer(0x28)])
        self.nodes[w].link()
        return self.ids

    def unbind(self, w, kind, fn, ctx):
        if w in self.nodes:
            node = self.nodes[w]
            node.on = [i for i in node.on if (i[0], i[1], i[2]) != (kind, fn, ctx)]
            node.link()
        return 0

    def restack(self, w, at):
        parent = self.nodes[self.nodes[w].parent]
        parent.children.remove(w)
        parent.children.insert(at, w)
        return 0

    def add_timer(self, fn, ctx, ms, *_):
        self.ids += 1
        self.timers[self.ids] = (fn, ctx, ms)
        return self.ids

    def pointer_event(self, out, kind, target, x, y, *_):
        C.memset(out, 0, 0x20)
        C.c_int.from_address(out + EVENT_TYPE).value = kind
        C.c_void_p.from_address(out + EVENT_TARGET).value = target or None
        C.c_int.from_address(out + EVENT_X).value, C.c_int.from_address(out + EVENT_Y).value = C.c_int(x).value, C.c_int(y).value
        return out

    # What a test does.
    def fn(self, name):
        """A function's address, in navigation.c or the unit it moved to (ui_name finds it), as the C passes it to
        widget_on and timer_add."""
        return C.cast(getattr(self.fw.lib, name if '__' in name or name.startswith('ringnav') else ui_name(self.fw.lib, name)), C.c_void_p).value

    def due(self, name=None):
        """The next loop pass: every timer pending now (or only name's) runs once, keeping timers that return RET_REPEAT."""
        ran = []
        for t, (fn, ctx, ms) in list(self.timers.items()):
            if name is not None and fn != self.fn(name):
                continue
            if t not in self.timers:
                continue
            info = C.create_string_buffer(0x40)
            C.c_void_p.from_address(C.addressof(info) + TIMER_CTX).value = ctx or None
            ran.append(C.CFUNCTYPE(C.c_int, C.c_void_p)(fn)(C.addressof(info)))
            if ran[-1] != 8:
                self.timers.pop(t, None)
        return ran

    def pending(self):
        return [fn for fn, _, _ in self.timers.values()]

    def fire(self, w, kind, event=None):
        """w's handlers for kind, in order, until one stops it; the last answer."""
        answer = 0
        if event is None:
            event = C.create_string_buffer(0x40)
            C.c_int.from_address(C.addressof(event) + EVENT_TYPE).value = kind
        for k, fn, ctx, _ in list(self.nodes[w].on if w in self.nodes else []):
            if k == kind:
                answer = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, C.addressof(event))
                if answer == STOP:
                    break
        return answer

    def click(self, w, x=0):
        event = C.create_string_buffer(0x40)
        self.pointer_event(C.addressof(event), EVT_CLICK, w, x, 0)
        return self.fire(w, EVT_CLICK, event)

    def key(self, w, key, kind=EVT_KEY_UP):
        event = C.create_string_buffer(0x40)
        C.c_int.from_address(C.addressof(event) + EVENT_TYPE).value = kind
        C.c_int.from_address(C.addressof(event) + EVENT_KEY).value = key
        return self.fire(w, kind, event)

    def handlers(self, w, kind):
        return [fn for k, fn, _, _ in self.nodes[w].on if k == kind]

    def label(self, item):
        """A row's caption: its first labelled descendant's text."""
        for k in self.kids(item):
            if self.nodes[k].text:
                return self.nodes[k].text
            if (found := self.label(k)) is not None:
                return found
        return None

    def rows(self, view):
        return [self.label(item) for item in self.kids(view)]

    def find(self, w, text):
        """The row of view w whose caption is text."""
        rows = self.rows(w)
        assert text in rows, rows
        return self.kids(w)[rows.index(text)]

    def press(self, key=KEY_PLAY, at=0x1234567890):
        """Stock's input device status: key held, pressed at at (the Play hold's latch reads it)."""
        struct.pack_into('<IQ', self.keys, INPUT_KEYS, key, 0)
        struct.pack_into('<Q', self.keys, INPUT_KEYS + INPUT_KEY_TIME, at)


@pytest.fixture
def ui(fw):
    world = Ui(fw)
    yield world
    assert not world.errors


@pytest.fixture(scope='module')
def rates_fields(library):
    """ratings.c's own state, ra: its field offsets as this build lays it out."""
    return host.offsets(library.parent/'ratings.o', 'ra')


@pytest.fixture
def rates(fw, rates_fields):
    base = C.addressof(fw.var('ratings__ra', C.c_char))
    return lambda name, ctype=C.c_int: ctype.from_address(base + rates_fields[name])


@pytest.fixture
def stock_globals():
    """Stock's add mode and Select All flag, at their fixed addresses in conftest's map: zeroed, put back after."""
    saved = [(a, C.string_at(a, 4)) for a in (PLAYLIST_ADD_MODE, G_ALLSELECT_FLAG)]
    for a, _ in saved:
        claim(a)
        C.memset(a, 0, 4)
    yield
    for a, data in saved:
        C.memmove(a, data, 4)


def use_set(st, name):
    """The theme whose geometry set is name, as theme_boot leaves st.geom and st.theme."""
    at = [g.name for g in SETS].index(name)
    st('theme').value = next(i for i, t in enumerate(THEMES) if SETS.index(host.tools_theme.geometry(t)) == at)
    st('geom').value, st('settings_read').value = at, 1  # read: the config's THEME would set it again
    return SETS[at]


CLASSIC, MINIMAL = 'classic-light', 'ipod'


class Table:
    """The library's playlist table: songs (id > 100, cd_num their playlist's), as getMusicByPlayList,
    checkPlayListExist, batch_add_file and sqlite3_exec see it, each query's records fresh as stock's; and the
    library's songs (getAllMusic). A failing statement (fail) rolls back."""
    def __init__(self, fw, recs, deques, titles):
        self.fw, self.recs, self.deques, self.titles = fw, recs, deques, titles
        self.rows, self.log, self.fail, self.saved = {}, [], (), {}
        self.library = [recs(path=p, title=t, id_=i + 1) for i, (p, t) in enumerate(titles.items())]
        fw.mock('getMusicByPlayList', self.playlist)
        fw.mock('sort_playlist_addtime', self.playlist)  # the editor's read
        fw.mock('getAllMusic', lambda *_: self.fill(self.library))
        fw.mock('checkPlayListExist', lambda r, dest, *_: (C.c_int(dest).value, field(r, REC_PATH)) in self.rows.values())
        fw.mock('batch_add_file', self.add)
        fw.mock('_create_vector', lambda *_: 0x7e)  # the editor's own selection
        fw.mock('sqlite3_open', lambda path, db, *_: setattr(C.c_void_p.from_address(db), 'value', 0x5d))
        fw.mock('sqlite3_exec', self.exec)

    def fill(self, records):
        self.deques[directory(self.fw)][:] = records
        return len(records)

    def songs(self, dest):
        return [self.titles[p] for i, (c, p) in sorted(self.rows.items()) if c == dest]

    def put(self, dest, *paths):
        for p in paths:
            self.rows[max(self.rows, default=100) + 1] = (dest, p)

    def playlist(self, dest, *_):
        dest = C.c_int(dest).value
        return self.fill([self.recs(path=p, title=self.titles[p], id_=i) for i, (c, p) in sorted(self.rows.items()) if c == dest])

    def add(self, cls, kind, songs, select, dest, *_):
        for r in self.deques[songs]:
            self.put(C.c_int(dest).value, field(r, REC_PATH))
        return 0

    def exec(self, db, sql, callback, ctx, *_):
        text = cstr(sql)
        self.log.append(text)
        if any(f in text for f in self.fail):
            return 1
        call = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_int, C.POINTER(C.c_char_p), C.c_void_p)(callback) if callback else None
        changes = 0
        for s in text.split(';'):
            rows: list = []
            if s == 'begin immediate':
                self.saved = dict(self.rows)
            elif s == 'rollback':
                self.rows = self.saved
            elif s in ('commit', 'PRAGMA busy_timeout=500'):  # lib_db_open's wait for a reader
                pass
            elif m := re.fullmatch(r'select id,fileurl,time,time_end from playlist where cd_num=(-?\d+) and id in \((-?\d+),(-?\d+)\)', s):
                dest, a, b = map(int, m.groups())
                rows = [[b'%d' % i, p.encode(), b'0', b'0'] for i, (c, p) in sorted(self.rows.items()) if c == dest and i in (a, b)]
            elif s.startswith('select case when ifnull(max(id),100)<2147483647'):
                rows = [[b'%d' % (max(max(self.rows, default=100), 100) + 1)]]
            elif m := re.fullmatch(r'update playlist set id=(\d+) where cd_num=(\d+) and id=(\d+)', s):
                new, dest, old = map(int, m.groups())
                changes = int(self.rows.get(old, (None,))[0] == dest and new not in self.rows)
                if changes:
                    self.rows[new] = self.rows.pop(old)
            elif m := re.fullmatch(r'delete from playlist where cd_num=(\d+) and id=(\d+)', s):
                dest, old = map(int, m.groups())
                changes = int(self.rows.get(old, (None,))[0] == dest)
                if changes:
                    del self.rows[old]
            elif s == 'select changes()':
                rows = [[b'%d' % changes]]
            else:
                raise AssertionError(s)
            for row in rows:
                if call and call(ctx, len(row), (C.c_char_p * len(row))(*row), None):
                    return 4  # SQLITE_ABORT
        return 0


TITLES = {'/mnt/mmc/a.flac': 'One', '/mnt/mmc/b.flac': 'Two', '/mnt/mmc/c.flac': 'Three', '/mnt/mmc/d.flac': 'Twenty',
          '/mnt/mmc/e.flac': 'Five'}


class Editor:
    """Road Trip (playlist 3: One, Two, Three) as Playlists' row 1 opens it in the editor."""
    def __init__(self, fw, ui, recs, songs=('a', 'b', 'c')):
        self.fw, self.ui = fw, ui
        self.deques = Deques(fw)
        self.table = Table(fw, recs, self.deques, TITLES)
        self.table.put(3, *(f'/mnt/mmc/{s}.flac' for s in songs))
        headers = [recs(title='Gym', disc=1, id_=1), recs(title='Road Trip', disc=3, id_=3)]
        fw.var('fw_ctx_p_deque_playlist', C.c_uint).value = self.deques.new(headers)
        self.ple = fw.var('playlists__ple', Ple)
        self.open = fw.fn('playlists__ple_open', C.c_int, C.c_void_p, C.c_void_p)

    def view(self):
        return self.ple.view

    def rows(self):
        return self.ui.rows(self.ple.view)

    def pick(self, caption):
        """A row's click and the pass after it, which runs it."""
        self.ui.click(self.ui.find(self.ple.view, caption))
        self.ui.due('ple_run')

    def title(self):
        """The page's title line (page_title's label)."""
        return self.ui.nodes[self.ui.kids(self.ple.page)[0]].text

    def ticked(self):
        return [self.ui.label(item) for item in self.ui.kids(self.ple.view)
                if any(self.ui.nodes[k].image == 'select' for k in self.ui.kids(item))]


@pytest.fixture
def editor(fw, ui, recs, st):
    e = Editor(fw, ui, recs)
    use_set(st, MINIMAL)
    assert e.open(3, None) == 0
    return e


def test_edit_playlist_lists_its_songs_under_add_and_done(editor, ui):
    assert ui.nodes[ui.top()].name == 'playlistedit_page' and editor.ple.dest == 3
    assert editor.rows() == ['Add Songs', 'Done', 'One', 'Two', 'Three']
    assert editor.title() == 'Editing: Road Trip'
    assert ui.nodes[editor.view()].props['_ringnav_index'] == 2  # the first song, below Add Songs and Done


@pytest.mark.parametrize('at', [2, 5, 0xffffffff])
def test_edit_playlist_of_no_such_playlist_opens_nothing(fw, ui, recs, at):
    e = Editor(fw, ui, recs)
    assert e.open(at, None) == 0 and not ui.stack and not e.ple.page


@pytest.mark.parametrize('disc', [-1, 100])
def test_a_playlist_whose_number_is_no_playlists_opens_nothing(fw, ui, recs, disc):
    e = Editor(fw, ui, recs)
    e.fw.var('fw_ctx_p_deque_playlist', C.c_uint).value = e.deques.new([recs(title='Odd', disc=disc)])
    assert e.open(disc, None) == 0 and not ui.stack


def test_a_second_open_is_the_page_already_open(editor, ui):
    assert editor.open(0, None) == 0 and len(ui.stack) == 1 and editor.ple.dest == 3


def test_move_down_saves_the_new_order_and_follows_the_song(editor, ui):
    editor.pick('Two')
    assert editor.rows() == ['Move Up', 'Move Down', 'Remove from Playlist'] and editor.title() == 'Song Actions: Road Trip'
    editor.pick('Move Down')
    assert editor.table.songs(3) == ['One', 'Three', 'Two'] and editor.rows()[2:] == ['One', 'Three', 'Two']
    assert ui.nodes[editor.view()].props['_ringnav_index'] == 4 and editor.table.log[-1] == 'commit'


def test_move_and_remove_keep_the_highlight_on_the_right_song_past_row_512(fw, ui, recs, st):
    use_set(st, MINIMAL)
    e = Editor(fw, ui, recs, songs=('a',) * 510 + ('b', 'c', 'd'))
    # The repeated lead-in shares one record. Only the three trailing songs are edited.
    first = e.table.library[0]
    e.table.recs = lambda path, title, id_: first if title == 'One' else recs(path=path, title=title, id_=id_)

    def set_prop(w, key, value, *_):
        name = cstr(key)
        if name == 'yslidable':
            C.c_ubyte.from_address(w + O['VIEW_VERTICAL']).value = value
        if name == 'virtual_h':
            C.c_int.from_address(w + O['VIEW_CONTENT_H']).value = value
        return ui.set(w, name, C.c_int(value).value)

    fw.mock('widget_set_prop_int', ui.guard(set_prop))
    fw.mock('scroll_view_set_offset', lambda w, x, y, *_: setattr(C.c_int.from_address(w + O['SCROLL_Y']), 'value', y))
    e.open(3, None)
    e.pick('Two')
    e.pick('Move Down')
    assert e.rows()[-3:] == ['Three', 'Two', 'Twenty']
    m = fw.var('g_menu', Menu)

    def selected():
        assert fw.fn('load', C.c_int, C.POINTER(Menu), C.c_void_p, C.c_int)(m, e.view(), 1)
        cur = fw.fn('reconcile', C.c_int, C.POINTER(Menu), C.c_int)(m, 1)
        assert 0 <= cur < m.n and m.rows == len(e.rows()) and m.id[cur] == 513
        return m.at[cur]

    target = selected()
    assert ui.label(target) == 'Two'
    ui.click(target)
    ui.due('ple_run')
    e.pick('Remove from Playlist')
    e.pick('Remove from Playlist')
    assert e.table.songs(3) == ['One'] * 510 + ['Three', 'Twenty']
    assert ui.label(selected()) == 'Twenty'


def test_move_up_saves_the_new_order(editor):
    editor.pick('Three')
    editor.pick('Move Up')
    assert editor.table.songs(3) == ['One', 'Three', 'Two'] and editor.ple.selected == 1


@pytest.mark.parametrize('song, move', [('One', 'Move Up'), ('Three', 'Move Down')])
def test_a_move_past_either_end_changes_nothing(editor, song, move):
    editor.pick(song)
    editor.pick(move)
    assert editor.table.songs(3) == ['One', 'Two', 'Three'] and not editor.table.log
    assert editor.ple.mode == 0


def test_a_move_that_cant_be_saved_says_so_and_keeps_the_order(editor, ui):
    editor.table.fail = ('update',)
    editor.pick('Two')
    editor.pick('Move Down')
    assert ui.toasts == ['Could not save playlist'] and editor.table.songs(3) == ['One', 'Two', 'Three']
    assert editor.table.log[-1] == 'rollback'


def test_a_song_changed_under_the_editor_is_not_moved(editor, ui):
    editor.table.rows[102] = (3, '/mnt/mmc/e.flac')  # Two's row is another song now
    editor.pick('Two')
    editor.pick('Move Down')
    assert ui.toasts == ['Could not save playlist'] and editor.table.log[-1] == 'rollback'


def test_remove_asks_then_takes_the_song_out(editor, ui):
    editor.pick('Two')
    editor.pick('Remove from Playlist')
    assert editor.rows() == ['Remove from Playlist', 'Cancel'] and editor.title() == 'Remove song?: Road Trip'
    assert ui.nodes[editor.view()].props['_ringnav_index'] == 1  # it opens on Cancel, as every confirm does
    editor.pick('Remove from Playlist')
    assert editor.table.songs(3) == ['One', 'Three'] and editor.rows() == ['Add Songs', 'Done', 'One', 'Three']


def test_cancel_keeps_the_song(editor):
    editor.pick('Two')
    editor.pick('Remove from Playlist')
    editor.pick('Cancel')
    assert editor.table.songs(3) == ['One', 'Two', 'Three'] and editor.rows()[0] == 'Add Songs' and not editor.table.log


def test_the_last_song_removed_leaves_the_selection_on_the_list(fw, ui, recs, st):
    e = Editor(fw, ui, recs, songs=('a',))
    use_set(st, MINIMAL)
    e.open(3, None)
    e.pick('One')
    e.pick('Remove from Playlist')
    e.pick('Remove from Playlist')
    assert e.rows() == ['Add Songs', 'Done'] and e.ple.selected == 0


def test_a_remove_that_cant_be_saved_says_so(editor, ui):
    editor.table.fail = ('delete',)
    editor.pick('One')
    editor.pick('Remove from Playlist')
    editor.pick('Remove from Playlist')
    assert ui.toasts == ['Could not save playlist'] and editor.table.songs(3) == ['One', 'Two', 'Three']


def test_done_leaves_the_editor_and_its_state(editor, ui):
    editor.pick('Done')
    assert ui.went == ['back'] and not ui.stack and editor.ple.page is None and editor.ple.songs is None


def test_add_songs_lists_the_library_with_the_playlists_ticked(editor, ui):
    editor.pick('Add Songs')
    assert editor.rows() == ['Search', 'One', 'Two', 'Three', 'Twenty', 'Five']
    assert editor.title() == 'Add Songs: Road Trip' and editor.ticked() == ['One', 'Two', 'Three']


def test_add_songs_reads_the_library_again_only_after_it_changes(editor, ui, fw):
    """A later Add Songs in this edit reuses the picker, so stock is asked for the library again only when it has changed."""
    reads = lambda: len(fw.calls('getAllMusic'))
    editor.pick('Add Songs')
    assert reads() == 1 and ui.key(editor.ple.page, KEY_RETURN) == STOP and editor.ple.mode == 0
    editor.table.library = editor.table.library[:2]  # a read now would list two
    editor.pick('Add Songs')
    assert reads() == 1 and editor.rows() == ['Search', 'One', 'Two', 'Three', 'Twenty', 'Five']
    assert ui.key(editor.ple.page, KEY_RETURN) == STOP
    fw.var('library_gen', C.c_uint).value += 2  # an update rewrote songtable
    editor.pick('Add Songs')
    assert reads() == 2 and editor.rows() == ['Search', 'One', 'Two'] and editor.ticked() == ['One', 'Two']


def test_a_failed_add_songs_read_is_read_again(editor, ui, fw):
    def failed(*_):  # some rows, then an error
        editor.table.fill(editor.table.library[:1])
        return -1
    fw.mock('getAllMusic', failed)
    editor.pick('Add Songs')
    assert ui.key(editor.ple.page, KEY_RETURN) == STOP
    fw.mock('getAllMusic', lambda *_: editor.table.fill(editor.table.library))
    editor.pick('Add Songs')
    assert editor.rows() == ['Search', 'One', 'Two', 'Three', 'Twenty', 'Five']


def test_a_scan_during_the_add_songs_read_leaves_it_stale(editor, ui, fw):
    gen = fw.var('library_gen', C.c_uint)
    def scanned(*_):  # a scan's first step lands while stock reads
        gen.value += 1
        return editor.table.fill(editor.table.library)
    fw.mock('getAllMusic', scanned)
    editor.pick('Add Songs')
    assert ui.key(editor.ple.page, KEY_RETURN) == STOP
    editor.table.library = editor.table.library[:2]
    fw.mock('getAllMusic', lambda *_: editor.table.fill(editor.table.library))
    editor.pick('Add Songs')
    assert editor.rows() == ['Search', 'One', 'Two']


def test_a_picked_song_is_added_and_ticked(editor, ui):
    editor.pick('Add Songs')
    editor.pick('Five')
    assert editor.table.songs(3) == ['One', 'Two', 'Three', 'Five'] and ui.toasts == ['Added to Playlist']
    assert 'Five' in editor.ticked() and editor.ple.mode == 1  # the picker stays on its song
    calls = [a for _, a in editor.fw.calls('batch_add_file')]
    assert [a[:2] for a in calls] == [(0xf001, 0xf00b)] and calls[0][4] == 3


def test_a_song_already_there_is_not_added_twice(editor, ui):
    editor.pick('Add Songs')
    editor.pick('Two')
    assert ui.toasts == ['Already in playlist'] and editor.table.songs(3) == ['One', 'Two', 'Three']
    assert not editor.fw.calls('batch_add_file')


def test_an_add_that_stock_refused_says_so(editor, ui):
    editor.pick('Add Songs')
    editor.fw.mock('batch_add_file', lambda *_: 0)
    editor.pick('Five')
    assert ui.toasts == ['Could not save playlist'] and 'Five' not in editor.ticked()


def test_the_add_selection_is_made_once(editor, ui):
    editor.pick('Add Songs')
    editor.pick('Five')
    editor.pick('Twenty')
    assert len(editor.fw.calls('_create_vector')) == 1 and len({a[3] for _, a in editor.fw.calls('batch_add_file')}) == 1


def test_an_add_with_no_memory_says_so(editor, ui, fw):
    editor.pick('Add Songs')
    fw.mock('fw__create_deque', lambda *_: 0)
    editor.pick('Five')
    assert ui.toasts == ['Could not save playlist'] and editor.table.songs(3) == ['One', 'Two', 'Three']


def test_search_filters_by_title_case_aside(editor, ui):
    editor.pick('Add Songs')
    editor.pick('Search')
    edit = ui.lookup(editor.ple.page, 'search_edit', 1)
    assert edit and editor.ple.mode == 4 and ui.nodes[edit].props['tips'] == 'Search songs'
    ui.nodes[edit].text = 'tW'
    ui.fire(edit, EVT_IM_ACTION)
    ui.due('ple_run')
    assert editor.rows() == ['Search: tW', 'Two', 'Twenty'] and editor.ticked() == ['Two']


def test_the_add_songs_search_waits_for_done_and_lets_the_keyboard_go_first(editor, ui, fw):
    order = []
    fw.mock('input_method_request', lambda im, w, *_: order.append('keyboard') if not w else 0)
    editor.pick('Add Songs')
    editor.pick('Search')
    box = ui.lookup(editor.ple.page, 'search_edit', 1)
    ui.nodes[box].text = 't'
    ui.fire(box, O['EVT_VALUE_CHANGED'])
    assert not ui.due('ple_run') and ui.lookup(editor.ple.page, 'search_edit', 1) == box  # still typing
    ui.nodes[box].text = 'tw'
    ui.fire(box, EVT_IM_ACTION)
    assert order == ['keyboard'] and ui.lookup(editor.ple.page, 'search_edit', 1) == box  # gone before its box is
    ui.due('ple_run')
    assert editor.rows() == ['Search: tw', 'Two', 'Twenty']


def test_add_songs_asks_for_the_librarys_music_alone(editor, fw):
    """Audiobooks and podcasts are in no music list: the query leaves them out while library_music is set."""
    music, asked = fw.var('library_music', C.c_int), []
    fw.mock('getAllMusic', lambda *_: asked.append(music.value) or editor.table.fill(editor.table.library))
    editor.pick('Add Songs')
    assert asked == [1] and music.value == 0


def test_a_search_that_matches_nothing_says_so(editor, ui):
    editor.pick('Add Songs')
    editor.pick('Search')
    ui.nodes[ui.lookup(editor.ple.page, 'search_edit', 1)].text = 'zz'
    assert ui.key(editor.ple.page, KEY_RETURN) == STOP  # Return applies the box, from the next pass
    ui.due('ple_run')
    assert editor.rows() == ['Search: zz', 'No songs match']
    ui.click(ui.find(editor.ple.view, 'No songs match'))
    assert not ui.timers  # the note is no row to pick


def test_the_search_box_keeps_its_query(editor, ui):
    editor.pick('Add Songs')
    editor.pick('Search')
    ui.nodes[ui.lookup(editor.ple.page, 'search_edit', 1)].text = 'one'
    ui.key(editor.ple.page, KEY_RETURN)
    ui.due('ple_run')
    editor.pick('Search: one')
    assert ui.nodes[ui.lookup(editor.ple.page, 'search_edit', 1)].text == 'one'


def test_an_unreadable_box_clears_the_query(editor, ui):
    editor.pick('Add Songs')
    editor.pick('Search')
    ui.fw.mock('widget_get_text_utf8', lambda *_: 1)
    ui.key(editor.ple.page, KEY_RETURN)
    ui.due('ple_run')
    assert editor.rows()[0] == 'Search' and len(editor.rows()) == 6


def test_add_songs_lists_500_songs_then_a_row_that_searches(fw, ui, recs, st):
    """Every row is built at once, and the wheel walks at most ringnav's MAX_ENTRIES (512): the first 500 songs,
    then a last row the wheel still reaches, which opens the Search box as row 0 does."""
    editor = Editor(fw, ui, recs, songs=('b', 'c'))  # without One, the first song not listed
    use_set(st, MINIMAL)
    assert editor.open(3, None) == 0
    editor.table.library *= 120  # 600 songs
    editor.pick('Add Songs')
    assert editor.rows() == ['Search', *list(TITLES.values()) * 100, 'Search for more songs']
    C.c_ubyte.from_address(editor.view() + O['VIEW_VERTICAL']).value = 1  # rows_view's yslidable
    m = fw.var('g_menu', Menu)
    assert fw.fn('load_rows', C.c_int, C.POINTER(Menu), C.c_void_p)(m, editor.view()) == 1
    assert m.n == 502 and m.at[501] == ui.kids(editor.view())[-1]
    editor.pick('Search for more songs')
    assert editor.ple.mode == 4 and ui.lookup(editor.ple.page, 'search_edit', 1)
    assert editor.table.songs(3) == ['Two', 'Three']  # it added nothing


def test_a_search_with_more_than_500_matches_ends_in_that_row(editor, ui):
    editor.table.library *= 150  # 750 songs, 600 of them with an e
    editor.pick('Add Songs')
    editor.pick('Search')
    ui.nodes[ui.lookup(editor.ple.page, 'search_edit', 1)].text = 'e'
    ui.key(editor.ple.page, KEY_RETURN)
    ui.due('ple_run')
    assert editor.rows() == ['Search: e', *['One', 'Three', 'Twenty', 'Five'] * 125, 'Search for more songs']
    editor.pick('Search for more songs')
    assert ui.nodes[ui.lookup(editor.ple.page, 'search_edit', 1)].text == 'e'  # the query, as row 0 keeps it


@pytest.mark.parametrize('songs, more', [(500, []), (501, ['Search for more songs'])])
def test_only_a_list_past_500_songs_is_cut(editor, songs, more):
    editor.table.library = (editor.table.library * 101)[:songs]
    editor.pick('Add Songs')
    assert editor.rows() == ['Search', *list(TITLES.values()) * 100, *more]


@pytest.mark.parametrize('steps', [('Two',), ('Two', 'Remove from Playlist'), ('Add Songs',)])
def test_return_from_a_step_goes_back_to_the_list(editor, ui, steps):
    for caption in steps:
        editor.pick(caption)
    assert ui.key(editor.ple.page, KEY_RETURN) == STOP
    assert editor.ple.mode == 0 and editor.rows()[:2] == ['Add Songs', 'Done'] and len(ui.stack) == 1


def test_return_on_the_list_leaves(editor, ui):
    assert ui.key(editor.ple.page, KEY_RETURN) == STOP and ui.went == ['back'] and not ui.stack


def test_other_keys_are_not_the_editors(editor, ui):
    assert ui.key(editor.ple.page, KEY_PLAY) == 0 and len(ui.stack) == 1


def test_a_second_click_in_one_pass_is_dropped(editor, ui):
    ui.click(ui.find(editor.view(), 'Two'))
    ui.click(ui.find(editor.view(), 'Three'))
    ui.due('ple_run')
    assert editor.title() == 'Song Actions: Road Trip'
    editor.pick('Move Down')  # Two's actions, the first click's: Three, the last song, could not move down
    assert editor.table.songs(3) == ['One', 'Three', 'Two']


def test_a_click_run_after_the_page_closed_does_nothing(editor, ui):
    ui.click(ui.find(editor.view(), 'Done'))
    ui.close(editor.ple.page)
    ui.due()
    assert ui.went == []


def test_an_out_of_range_pick_does_nothing(editor, ui):
    editor.pick('Add Songs')
    editor.ple.pending = 9
    rows = editor.rows()
    assert editor.fw.fn('playlists__ple_run', C.c_int, C.c_void_p)(None) == 0 and editor.rows() == rows


def test_classic_editor_moves_only_the_selected_rows_title(fw, ui, recs, st):
    e = Editor(fw, ui, recs)
    use_set(st, CLASSIC)
    e.open(3, None)
    focus = [a[0] for _, a in fw.calls('hscroll_label_set_only_focus') if a[1] == 1]
    assert focus == [ui.kids(item)[0] for item in ui.kids(e.view())] and len(focus) == 5


@pytest.mark.parametrize('theme', [MINIMAL, CLASSIC])
def test_add_songs_title_names_the_playlist_unless_the_bar_holds_it(fw, ui, recs, st, theme):
    """A bar that holds the page's caption (Classic's) has room for the task's name alone."""
    e = Editor(fw, ui, recs)
    use_set(st, theme)
    e.open(3, None)
    e.pick('Add Songs')
    assert e.title().startswith('Add Songs') and ('Road Trip' in e.title()) == (theme == MINIMAL)


# The side buttons move the selected song: phase 1 the press, 2 its release, 3 stock's long press.
def ple_key(fw, key, phase):
    return fw.fn('ple_key', C.c_int, C.c_uint, C.c_int)(key, phase)


def test_the_next_button_moves_the_selected_song_down(editor, ui, fw):
    ui.nodes[editor.view()].props['_ringnav_index'] = 3  # Two
    assert ple_key(fw, KEY_FWD_BTN, 1) == 1
    assert editor.table.songs(3) == ['One', 'Three', 'Two']
    assert ple_key(fw, KEY_FWD_BTN, 1) == 1 and editor.table.songs(3) == ['One', 'Three', 'Two']  # a repeat
    assert ple_key(fw, KEY_FWD_BTN, 2) == 1 and editor.ple.key == 0


def test_the_previous_button_moves_it_up(editor, ui, fw):
    ui.nodes[editor.view()].props['_ringnav_index'] = 3
    ple_key(fw, KEY_BACK_BTN, 1)
    assert editor.table.songs(3) == ['Two', 'One', 'Three']


def test_a_button_on_add_and_done_moves_nothing(editor, ui, fw):
    ui.nodes[editor.view()].props['_ringnav_index'] = 1
    assert ple_key(fw, KEY_FWD_BTN, 1) == 1 and not editor.table.log


@pytest.mark.parametrize('var, value', [('g_backlight_status', 0), ('g_lockscreen_pageflag', 1)])
def test_a_side_button_in_a_pocket_reorders_nothing(editor, ui, fw, var, value):
    """Each edit is saved at once and can't be undone: with the screen off or locked a press is no edit."""
    ui.nodes[editor.view()].props['_ringnav_index'] = 3
    fw.var(var, C.c_ubyte).value = value
    ple_key(fw, KEY_FWD_BTN, 1)
    assert editor.table.songs(3) == ['One', 'Two', 'Three'] and not editor.table.log


def test_a_side_button_moves_the_song_a_row_each_press_and_never_the_music(fw, ui, recs, st, stock_bytes):
    """docs/manual/guide.html: push Next to move it down. The press moves it and its key repeats don't; the release is
    the editor's too, or stock's would skip the song playing. The list and its highlight follow the song."""
    for at in ('KEY_LOCKOUT', 'BOOT_KEY_GUARD', 'RETURN_RELEASE_LATCH'):
        stock_bytes(O[at], 1)
    use_set(st, MINIMAL)
    editor = Editor(fw, ui, recs, songs=('a', 'b', 'c', 'e'))
    assert editor.open(3, None) == 0
    ui.nodes[editor.view()].props['_ringnav_index'] = 2  # One
    event = C.create_string_buffer(0x40)
    struct.pack_into('<i', event, EVENT_KEY, KEY_FWD_BTN)
    down, up = (fw.fn(name, C.c_int, C.c_void_p, C.c_void_p) for name in ('ringnav_keydown', 'ringnav'))
    for want in (['Two', 'One', 'Three', 'Five'], ['Two', 'Three', 'One', 'Five']):
        assert down(None, event) == STOP and editor.table.songs(3) == want
        assert editor.rows()[2:] == want and ui.nodes[editor.view()].props['_ringnav_index'] == 2 + want.index('One')
        assert down(None, event) == STOP and up(None, event) == STOP and editor.table.songs(3) == want
    assert not fw.calls('stock_keydown_trampoline') and not fw.calls('stock_keyup_trampoline')


def test_a_button_under_another_window_is_held_but_moves_nothing(editor, ui, fw):
    ui.window('msginfo_dialog')
    assert ple_key(fw, KEY_FWD_BTN, 1) == 1 and not editor.table.log and editor.ple.key == 2


@pytest.mark.parametrize('steps', [('Two',), ('Two', 'Remove from Playlist'), ('Add Songs',)])
def test_the_side_buttons_move_a_song_in_the_list_of_songs_alone(editor, ui, fw, steps):
    for caption in steps:
        editor.pick(caption)
    ui.nodes[editor.view()].props['_ringnav_index'] = 3
    for key in (KEY_FWD_BTN, KEY_BACK_BTN):
        assert ple_key(fw, key, 1) == 1 and ple_key(fw, key, 2) == 1
    assert editor.table.songs(3) == ['One', 'Two', 'Three'] and not editor.table.log


def test_a_side_button_leaves_the_song_just_picked_where_it_is(editor, ui, fw):
    ui.nodes[editor.view()].props['_ringnav_index'] = 3
    ui.click(ui.find(editor.view(), 'Two'))
    assert ple_key(fw, KEY_FWD_BTN, 1) == 1 and editor.table.songs(3) == ['One', 'Two', 'Three']
    ui.due('ple_run')
    assert editor.title() == 'Song Actions: Road Trip'
    editor.pick('Move Down')
    assert editor.table.songs(3) == ['One', 'Three', 'Two']


def test_return_right_after_a_confirmed_removal_takes_it_back(editor, ui):
    editor.pick('Two')
    editor.pick('Remove from Playlist')
    ui.click(next(b for b in ui.kids(editor.view()) if ui.label(b).startswith('Remove')))
    assert ui.key(editor.ple.page, KEY_RETURN) == STOP
    ui.due()
    assert editor.table.songs(3) == ['One', 'Two', 'Three'] and editor.rows() == ['Add Songs', 'Done', 'One', 'Two', 'Three']


def test_a_release_after_the_page_closed_is_still_swallowed(editor, ui, fw):
    ple_key(fw, KEY_BACK_BTN, 1)
    ui.back()
    assert editor.ple.page is None and editor.ple.key == 1
    assert ple_key(fw, KEY_BACK_BTN, 2) == 1 and ple_key(fw, KEY_BACK_BTN, 2) == 0


def test_the_buttons_are_stocks_without_the_editor(fw, ui):
    assert ple_key(fw, KEY_FWD_BTN, 1) == 0 and ple_key(fw, KEY_PLAY, 1) == 0


def test_a_long_press_of_a_side_button_is_the_editors(editor, ui, fw):
    event = C.create_string_buffer(0x40)
    struct.pack_into('<i', event, EVENT_KEY, KEY_FWD_BTN)
    assert fw.fn('ringnav_keylong', C.c_int, C.c_void_p, C.c_void_p)(None, event) == STOP
    assert not fw.calls('stock_keylong_trampoline') and not editor.table.log


@pytest.mark.parametrize('locked, mode, seeks', [(0, 2, True), (1, 0, True), (1, 1, True), (1, 2, False), (1, 3, False)])
def test_a_dark_hold_seeks_only_while_buttons_lock_leaves_the_side_buttons(fw, locked, mode, seeks):
    """Buttons lock's Everything (2) and Buttons only (3) take them; its other two and an open lock don't."""
    fw.var('g_backlight_status', C.c_ubyte).value = 0
    fw.var('g_keylock_flag', C.c_ubyte).value, fw.var('g_keylock_mode', C.c_ubyte).value = locked, mode
    fw.mock('mclGetPlayStatus', lambda *_: 2)
    fw.mock('player_playtime_and_length', lambda sec, total, *_: struct.pack_into('<i', (C.c_char * 4).from_address(sec), 0, 60)
            or struct.pack_into('<i', (C.c_char * 4).from_address(total), 0, 200))
    side_seek = fw.fn('side_seek', C.c_int, C.c_uint, C.c_int)
    assert [side_seek(KEY_BACK_BTN, phase) for phase in (3, 1, 2)] == [int(seeks)] * 3
    assert [args[0] for _, args in fw.calls('player_seek_time')] == ([55] if seeks else [])


def test_a_dark_held_next_seeks_the_song_and_a_press_still_skips(fw):
    """side_seek: with the screen off stock's long press of Next arms it, each repeat moves the target 5 s on, and
    the release seeks there once, through stock's filter but never its skip; a press without the long press stays stock's."""
    fw.var('g_backlight_status', C.c_ubyte).value = 0
    fw.mock('mclGetPlayStatus', lambda *_: 2)  # playing

    def playtime(sec, total, *_):
        C.c_int.from_address(sec).value, C.c_int.from_address(total).value = 60, 200

    fw.mock('player_playtime_and_length', playtime)
    event = C.create_string_buffer(0x40)
    struct.pack_into('<i', event, EVENT_KEY, KEY_FWD_BTN)
    long, down, up = (fw.fn(name, C.c_int, C.c_void_p, C.c_void_p) for name in ('ringnav_keylong', 'ringnav_keydown', 'ringnav'))
    assert long(None, event) == STOP and down(None, event) == STOP and down(None, event) == STOP
    assert up(None, event) == STOP and [args[0] for _, args in fw.calls('player_seek_time')] == [70]
    assert len(fw.calls('stock_keyup_trampoline')) == 1 and not fw.calls('player_next_music')  # the filter's latch
    up(None, event)  # a short press: its release goes on as before
    assert len(fw.calls('stock_keyup_trampoline')) == 2 and len(fw.calls('player_seek_time')) == 1


@pytest.mark.parametrize('ended', [False, True])
def test_a_dark_hold_seeks_the_song_it_began_on_and_never_the_next(fw, mcl, recs, ended):
    """The song ends under the held button: its target says nothing of the next one, which keeps its own start."""
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = Deques(fw).new([recs(path='/m/1.flac'), recs(path='/m/2.flac')])
    fw.var('g_backlight_status', C.c_ubyte).value = 0
    fw.mock('mclGetPlayStatus', lambda *_: 2)
    fw.mock('player_playtime_and_length', lambda sec, total, *_: struct.pack_into('<i', (C.c_char * 4).from_address(sec), 0, 190)
            or struct.pack_into('<i', (C.c_char * 4).from_address(total), 0, 200))
    event = C.create_string_buffer(0x40)
    struct.pack_into('<i', event, EVENT_KEY, KEY_FWD_BTN)
    long, down, up = (fw.fn(name, C.c_int, C.c_void_p, C.c_void_p) for name in ('ringnav_keylong', 'ringnav_keydown', 'ringnav'))
    long(None, event)
    down(None, event)
    mcl.pos = int(ended)
    assert up(None, event) == STOP
    assert [args[0] for _, args in fw.calls('player_seek_time')] == ([] if ended else [195]) and not fw.calls('player_next_music')


def dark(fw, at, total=200, status=2, lit=0):
    fw.var('g_backlight_status', C.c_ubyte).value = lit
    fw.mock('mclGetPlayStatus', lambda *_: status)
    fw.mock('player_playtime_and_length', lambda sec, length, *_: struct.pack_into('<i', (C.c_char * 4).from_address(sec), 0, at)
            or struct.pack_into('<i', (C.c_char * 4).from_address(length), 0, total))
    return fw.fn('side_seek', C.c_int, C.c_uint, C.c_int)


@pytest.mark.parametrize('key, at, total, lands', [(KEY_BACK_BTN, 7, 200, 0), (KEY_FWD_BTN, 192, 200, 200), (KEY_FWD_BTN, 60, 0, 75)])
def test_a_dark_hold_stops_at_the_songs_ends(fw, key, at, total, lands):
    """docs/internals.md: the target moves within [0, length]; a length the player can't tell is no end."""
    side_seek = dark(fw, at, total)
    assert [side_seek(key, phase) for phase in (3, 1, 1, 1, 2)] == [1] * 5
    assert [args[0] for _, args in fw.calls('player_seek_time')] == [lands]


def test_a_song_paused_under_a_dark_hold_stays_where_it_was(fw):
    side_seek = dark(fw, 60)
    side_seek(KEY_FWD_BTN, 3)
    side_seek(KEY_FWD_BTN, 1)
    fw.mock('mclGetPlayStatus', lambda *_: 3)  # a headset or a call paused it
    assert side_seek(KEY_FWD_BTN, 2) == 1 and not fw.calls('player_seek_time')
    fw.mock('mclGetPlayStatus', lambda *_: 2)
    assert side_seek(KEY_FWD_BTN, 1) == 0 and side_seek(KEY_FWD_BTN, 2) == 0  # the next press is stock's


def test_a_lit_hold_of_a_side_button_is_left_to_stock(fw):
    side_seek = dark(fw, 60, lit=1)
    assert [side_seek(KEY_FWD_BTN, phase) for phase in (3, 1, 2)] == [0, 0, 0] and not fw.calls('player_seek_time')


@pytest.mark.parametrize('why', ['paused', 'station', 'source', 'tidal_album', 'sourcenp_page', 'game', 'no_position'])
def test_a_dark_hold_with_no_local_song_to_seek_is_left_to_stock(fw, why):
    """Local music paused, another owner of the keys, a streaming page on top, a card game with the sound, or a player
    that can't tell the position."""
    side_seek = dark(fw, -1 if why == 'no_position' else 60, status=3 if why == 'paused' else 2)
    if why == 'station':
        stn(fw).active = 1
    elif why == 'source':
        source(fw)
    elif why in ('tidal_album', 'sourcenp_page'):
        top_window(fw, why)
    elif why == 'game':
        gm = fw.var('addon__gm', Game)
        gm.pid, gm.audio = 4321, 1
    assert [side_seek(KEY_FWD_BTN, phase) for phase in (3, 1, 2)] == [0, 0, 0] and not fw.calls('player_seek_time')


def test_a_long_press_after_a_lost_release_seeks_to_the_old_target_once(fw):
    side_seek = dark(fw, 60)
    assert [side_seek(KEY_FWD_BTN, phase) for phase in (3, 1)] == [1, 1]  # and the release never comes
    dark(fw, 120)  # the song has played on since
    assert [side_seek(KEY_FWD_BTN, phase) for phase in (3, 2, 1)] == [1, 1, 0]  # then the next press is stock's
    assert [args[0] for _, args in fw.calls('player_seek_time')] == [65]


STAND_IN_LOGS = []  # each stand-in's log: its code writes there at every call, until the child exits


# Stock code at a fixed address, for a handler the C calls there. Only ever in a fork.
def stock_handler(address, result=0):
    """x86-64 at address: its first two arguments and the event's x (rsi + EVENT_X) logged, result returned."""
    log = (C.c_long * 3)()
    claim(address)
    code = (b'\x48\xb8' + struct.pack('<Q', C.addressof(log)) + bytes.fromhex('488938 48897008') +
            b'\x8b\x4e' + bytes([EVENT_X]) + bytes.fromhex('48894810') + b'\xb8' + struct.pack('<I', result) + b'\xc3')
    C.memmove(address, code, len(code))
    STAND_IN_LOGS.append(log)
    return log


# Playlists' More page (ringnav_playlistsmore).
class More:
    """Stock's playlistsmore_page: Rename and Delete Song rows, each a list_item holding its button, icon and label."""
    def __init__(self, fw, ui, pitch):
        self.ui, self.pitch = ui, pitch
        self.win = ui.window('playlistsmore_page')
        self.rows = []
        for i, name in enumerate(('rename', 'del')):
            item = ui.child(self.win, 'list_item', 0, 10 + i * pitch, 375, pitch)
            button = ui.child(item, 'button', 20, 0, 335, pitch)
            icon = ui.child(button, 'image', 10, 0, 52, pitch)
            label = ui.child(button, 'label', 72, 0, 253, 20)
            ui.nodes[icon].name, ui.nodes[label].name = f'img_{name}', f'label_{name}'
            ui.nodes[label].text = 'Rename' if name == 'rename' else 'Delete Song'
            self.rows.append((item, icon, label))
        self.more = fw.fn('ringnav_playlistsmore', C.c_int, C.c_void_p, C.c_void_p)
        fw.mock('stock_playlistsmore_trampoline', lambda *_: 0x55)

    def edit(self):
        """The row this adds: its list_item, button, icon and label."""
        item = self.ui.kids(self.win)[-1]
        button = self.ui.kids(item)[0]
        icon, label = self.ui.kids(button)[:2]
        return item, button, icon, label


def pitch(st):
    return host.tools_theme.immediate_values(SETS[st('geom').value])['pitch']


def test_more_adds_edit_playlist_after_delete_at_the_same_spacing(fw, ui, st, recs):
    use_set(st, MINIMAL)
    Editor(fw, ui, recs)
    more = More(fw, ui, pitch(st))
    assert more.more(more.win, 1) == 0x55 and ui.nodes[more.win].props['_playlist'] == 3
    item, button, icon, label = more.edit()
    rename, delete = (ui.nodes[r[0]].rect()[1] for r in more.rows)
    assert ui.nodes[item].rect()[1] - delete == delete - rename and ui.nodes[item].rect()[3] == more.pitch
    assert ui.nodes[label].text == 'Edit Playlist' and ui.nodes[icon].image == 'rename'
    assert ui.handlers(button, EVT_CLICK) == [ui.fn('ple_open')]


def test_mores_delete_says_playlist_and_keeps_its_translation_key(fw, ui, st):
    use_set(st, MINIMAL)
    more = More(fw, ui, pitch(st))
    more.more(more.win, 1)
    label = ui.nodes[more.rows[1][2]]
    assert label.text == 'Delete Playlist' and label.tr and ui.nodes[more.rows[0][2]].text == 'Rename'


def test_edit_playlist_from_more_opens_the_editor_on_that_playlist(fw, ui, st, recs):
    use_set(st, MINIMAL)
    editor = Editor(fw, ui, recs)
    more = More(fw, ui, pitch(st))
    more.more(more.win, 1)
    ui.click(more.edit()[1])
    assert ui.nodes[ui.top()].name == 'playlistedit_page' and editor.rows()[2:] == ['One', 'Two', 'Three']


@pytest.mark.parametrize('names, row', [(('Gym', 'New', 'Road Trip'), 2), (('Road Trip',), 0), (('Gym', 'New'), 1)])
def test_mores_rows_act_on_its_playlist_after_the_list_is_loaded_again(fw, ui, st, recs, rename_row, names, row):
    """Now Playing's Add to Playlist > New Playlist, opened over the page, loads the list again in name order."""
    use_set(st, MINIMAL)
    editor = Editor(fw, ui, recs)
    more = More(fw, ui, pitch(st))
    more.more(more.win, 1)  # Road Trip, playlist 3
    rename_row.value = 1  # stock's init
    ids = {'Gym': 1, 'New': 0, 'Road Trip': 3}
    fw.var('fw_ctx_p_deque_playlist', C.c_uint).value = editor.deques.new([recs(title=n, disc=ids[n], id_=ids[n]) for n in names])
    ui.fire(more.win, O['EVT_WINDOW_FOREGROUND'])
    assert rename_row.value == row
    ui.click(more.edit()[1])
    assert (editor.ple.dest, editor.title()) == (3, 'Editing: Road Trip') if 'Road Trip' in names else not editor.ple.page
    ran = []
    fw.mock('sqlite3_exec', lambda db, sql, *_: ran.append(C.string_at(sql)) or 0)
    fw.mock('navigator_to_with_context', lambda *_: 10)
    fw.fn('ringnav_playlist_delete', C.c_int, C.c_void_p, C.c_void_p)(more.win, None)
    assert [s for s in ran if s.startswith(b'delete')] == [
        b'delete from playlist where id=3;select changes();delete from playlist where id>100 and cd_num=3']


def test_classic_more_rows_lose_their_icons_and_line_up_at_the_text_column(fw, ui, st):
    geometry = use_set(st, CLASSIC)
    more = More(fw, ui, pitch(st))
    more.more(more.win, 1)
    item, button, icon, label = more.edit()
    rows = [(r[1], r[2]) for r in more.rows] + [(icon, label)]
    assert not any(ui.nodes[i].visible for i, _ in rows)
    assert {ui.nodes[lb].rect()[0] for _, lb in rows} == {geometry.text_x}
    assert all(ui.nodes[ui.nodes[lb].parent].rect()[2] == 375 for _, lb in rows)  # each button the row's width
    chevrons = [[k for k in ui.kids(r) if ui.nodes[k].kind == 'image'] for r in (more.rows[0][0], more.rows[1][0], item)]
    assert [len(c) for c in chevrons] == [1, 0, 1] and not any(ui.nodes[c[0]].visible for c in chevrons if c)
    assert ui.nodes[item].rect()[1] == 2 * more.pitch  # no toolbar above the rows


def test_more_of_no_page_is_stocks(fw, ui):
    fw.mock('stock_playlistsmore_trampoline', lambda *_: 7)
    assert fw.fn('ringnav_playlistsmore', C.c_int, C.c_void_p, C.c_void_p)(None, 1) == 7 and not ui.nodes[ui.wm].children


# Classic's Playlists (pl_*, ringnav_playlist).
class Playlists:
    """Stock's playlist_page as its init and every rebuild (stock_playlist_trampoline) leave it: the toolbar
    (view_navbar), its title and the buttons bound to stock's handlers; the list (scroll_view): Import and Export's
    tile row (none in the picker), then a row a playlist, its button bound to PLAYLIST_PICK holding the art, view_info
    (name and "N songs"), its dots img_more<i> and select mode's mark img_choice. Playlist View is List: the list
    is what these test."""
    def __init__(self, fw, ui, recs, counts=(12, 1, 0), add=0):
        self.fw, self.ui, self.counts = fw, ui, counts
        Config(fw, PLAYLISTCF=0)
        self.deques = Deques(fw)
        self.names = ['Gym', 'Road Trip', 'Sleep'][:len(counts)]
        self.headers = [recs(name=n, title=n, disc=i + 1, id_=i + 1) for i, n in enumerate(self.names)]
        fw.var('fw_ctx_p_deque_playlist', C.c_uint).value = self.deques.new(self.headers)
        self.marked: set = set()
        fw.mock('batch_get_selectitem', lambda i, *_: int(C.c_int(i).value in self.marked))
        C.c_int.from_address(PLAYLIST_ADD_MODE).value = add
        self.win = ui.window('playlist_page')
        nav = ui.child(self.win, 'view', 0, 0, 375, 30)
        ui.nodes[nav].name = 'view_navbar'
        ui.nodes[ui.child(nav, 'label')].text = 'Gym'  # stock writes the last list opened
        for action in (PL_SELECT_ALL, PL_NEW, PL_EDIT, PL_DELETE, PL_DONE):
            ui.bind(ui.child(nav, 'button'), EVT_CLICK, PL_STOCK[action], self.win)
        lv = ui.child(self.win, 'list_view', 0, 30, 375, 290)
        self.view = ui.child(lv, 'scroll_view', 0, 0, 375, 290)
        ui.nodes[self.view].name = 'scroll_view'
        C.c_ubyte.from_address(self.view + O['VIEW_VERTICAL']).value = 1
        self.ring = fw.fn('ringnav_playlist', C.c_int, C.c_void_p)
        fw.mock('stock_playlist_trampoline', lambda win, *_: self.build())

    def build(self):
        ui = self.ui
        ui.nodes[self.view].children.clear()
        if not C.c_int.from_address(PLAYLIST_ADD_MODE).value:
            tiles = ui.child(self.view, 'list_item', 0, 0, 375, 72)
            for action in (PL_IMPORT, PL_EXPORT):
                ui.bind(ui.child(tiles, 'button'), EVT_CLICK, PL_STOCK[action], self.win)
        marking = self.fw.var('g_navbar_status', C.c_ubyte).value == 1
        for i, (name, count) in enumerate(zip(self.names, self.counts)):
            item = ui.child(self.view, 'list_item', 0, 72 * (i + 1), 375, 72)
            button = ui.child(item, 'button', 0, 0, 375, 72)
            ui.bind(button, EVT_CLICK, PLAYLIST_PICK, button)
            ui.child(button, 'image', 10, 0, 52, 52)  # the art
            info = ui.child(button, 'view', 72, 0, 200, 72)
            ui.nodes[info].name = 'view_info'
            ui.nodes[ui.child(info, 'hscroll_label')].text = name
            ui.nodes[ui.child(info, 'hscroll_label')].text = f'{count} songs'
            dots = ui.child(button, 'image', 286, 0, 89, 72)
            ui.nodes[dots].name, ui.nodes[dots].image = f'img_more{i}', 'more'
            mark = ui.child(button, 'image', 330, 0, 40, 72)
            ui.nodes[mark].name, ui.nodes[mark].image, ui.nodes[mark].visible = 'img_choice', 'mulselect', int(marking)
        return 0x31

    def shown(self):
        """The list's rows as they show: (caption, second line) of each visible row."""
        rows = []
        for item in self.ui.kids(self.view):
            if not self.ui.nodes[item].visible:
                continue
            info = self.ui.lookup(item, 'view_info', 1)
            rows.append(tuple(self.ui.nodes[k].text for k in self.ui.kids(info)) if info else (self.ui.label(item),))
        return rows

    def playlist(self, i):
        """Playlist i's row button."""
        return [self.ui.kids(item)[0] for item in self.ui.kids(self.view) if self.ui.lookup(item, 'view_info', 1)][i]

    def action(self, caption):
        return self.ui.kids(self.ui.find(self.view, caption))[0]

    def title(self):
        return self.ui.nodes[self.ui.kids(self.ui.lookup(self.win, 'view_navbar', 1))[0]].text


@pytest.fixture
def classic(fw, ui, recs, st, stock_globals):
    use_set(st, CLASSIC)
    return lambda **kw: Playlists(fw, ui, recs, **kw)


def test_classic_playlists_rows_are_new_edit_the_playlists_with_their_counts_then_import(classic, ui):
    p = classic()
    assert p.ring(p.win) == 0x31
    assert p.shown() == [('New Playlist…',), ('Select Playlists…',), ('Gym', '12 Songs'), ('Road Trip', '1 Song'),
                         ('Sleep', '0 Songs'), ('Import Playlists',)]
    assert p.title() == 'Playlists' and not ui.lookup(p.win, '_pl_none', 0)


def test_classic_playlist_rows_lose_their_art_and_keep_their_dots_column(classic, ui):
    p = classic()
    p.ring(p.win)
    button = p.playlist(0)
    art, info, dots, mark = ui.kids(button)
    assert not ui.nodes[art].visible and ui.nodes[dots].visible and ui.nodes[dots].image == 'unselect'
    assert ui.nodes[ui.nodes[button].parent].props['_pl_row'] == 1
    assert ui.nodes[info].rect()[0] + ui.nodes[info].rect()[2] <= PL_MARK_X <= sum(ui.nodes[dots].rect()[::2])


def test_classic_playlists_hide_stocks_tiles_and_bind_their_own_keys(classic, ui):
    p = classic()
    p.ring(p.win)
    assert not ui.nodes[ui.kids(p.view)[0]].visible  # Import and Export's tiles: the rows click them
    assert ui.handlers(p.win, EVT_KEY_UP) == [ui.fn('pl_keyup')] and ui.fn('pl_gone') in ui.handlers(p.win, EVT_DESTROY)
    assert all(ui.handlers(p.playlist(i), EVT_CLICK) == [ui.fn('pl_pick')] for i in range(3))  # one: AWTK runs the newest first


def test_playlists_open_as_covers_with_no_key_saved(classic, ui, fw):
    """Playlist View starts as Cover Flow: a Q2 that never set the row opens Playlists veiled, the covers next pass."""
    p = classic()
    Config(fw)  # no PLAYLISTCF
    p.ring(p.win)
    assert ui.fn('playlists__pl_cf_open') in ui.pending()


@pytest.mark.parametrize('add', [0, 1])
def test_row_art_refreshes_only_its_playlist_and_skips_the_picker(classic, ui, fw, add):
    from test_playlist_art import Card, own_picture
    p = classic(add=add)
    card = Card(fw)
    fw.mock('fw___xstat', lambda *_: -1)
    fw.mock('fw_pthread_create', lambda *_: 1)  # deliver the ready notice below
    arts = []

    def rebuild(win, *_):
        result = p.build()
        for i in range(len(p.names)):
            button = p.playlist(i)
            ui.nodes[button].name = str(i)
            art = ui.kids(button)[0]
            ui.nodes[art].image = 'playlist_default'
            arts.append(art)
        return result

    fw.mock('stock_playlist_trampoline', rebuild)
    p.ring(p.win)
    assert all(ui.nodes[a].name == '_pl_art' and ui.nodes[a].visible == 1 - add for a in arts)
    ready = fw.var('playlist_art_ready', C.c_void_p).value
    if add:
        assert not ready and not fw.calls('fw_pthread_create')
        return
    assert ready and len(fw.calls('fw_pthread_create')) == 1  # one refresh for the whole page
    x, y, width, height = ui.nodes[arts[1]].rect()
    info = ui.nodes[ui.kids(p.playlist(1))[1]].rect()
    assert width == height == 52 and x + width <= info[0] and 2 * y + height == info[3]
    notify = C.CFUNCTYPE(None, C.c_int)(ready)
    for art in arts:
        ui.nodes[art].image = 'old'
    ui.child(p.view, 'list_item')  # a partially built row
    _, stem = own_picture(fw, card, title='Sleep')
    card.files[stem + '.jpg'] = b'image'  # ready too, but only Sleep's own notice should show it
    notify(2)  # Road Trip, now without a cover
    assert [ui.nodes[a].image for a in arts] == ['old', 'playlist_default', 'old']
    ui.nodes[arts[0]].visible = 0
    notify(1)
    before = len(fw.calls('image_base_set_image'))
    notify(3)
    assert [a[0] for _, a in fw.calls('image_base_set_image')[before:]] == [arts[2]]
    assert [ui.nodes[a].image for a in arts] == ['old', 'playlist_default', f'file://{stem}_s.jpg']
    ui.close(p.win)
    card.files.clear()
    notify(3)
    assert ui.nodes[arts[2]].image == f'file://{stem}_s.jpg'


@pytest.mark.parametrize('look', [CLASSIC, MINIMAL])
@pytest.mark.parametrize('before', ['closed', 'covered', 'out of windows'])
def test_a_delayed_playlist_open_loses_no_list_or_animation(classic, fw, ui, st, look, before):
    p = classic()
    use_set(st, look)
    Config(fw, PLAYLISTCF=1)
    ui.nodes[p.win].props['anim_hint'] = 'slide'
    opacity = []
    fw.mock('widget_set_opacity', lambda w, a, *_: opacity.append((w, a)))
    fw.mock('fw_pthread_create', lambda *_: 1)
    fw.mock('window_create', lambda *_: 0)
    assert p.ring(p.win) == 0x31 and ui.nodes[p.win].props['anim_hint'] == ''
    assert opacity[-1] == (p.win, 0)
    if before == 'closed':
        ui.close(p.win)
        assert not ui.due('pl_cf_open') and not fw.calls('window_create')
        return
    if before == 'covered':
        ui.window('another')
    assert ui.due('pl_cf_open') == [0]
    assert bool(fw.calls('window_create')) == (before == 'out of windows')
    assert ui.nodes[p.win].props['anim_hint'] == 'slide' and opacity[-1] == (p.win, 255)
    assert list(p.deques.lists.values()) == [p.headers]
    assert p.ring(p.win) == 0x31 and not ui.due('pl_cf_open')


def test_the_playlist_cover_opens_without_an_entrance_and_recovers_its_close_hint(classic, ui, fw):
    p = classic()
    Config(fw, PLAYLISTCF=1)
    fw.mock('fw_pthread_create', lambda *_: 1)
    ui.nodes[p.win].props['anim_hint'] = 'slide'
    p.ring(p.win)
    assert ui.due('pl_cf_open') == [0]
    cf = fw.var('cf', Cf)
    assert cf.page == ui.top() and cf.scoped == PLAYLISTS and p.deques[cf.albums] == p.headers
    assert ui.nodes[p.win].props['anim_hint'] == 'slide'
    props = ui.nodes[cf.page].props
    hint = props['anim_hint']
    assert hint and props['open_anim_hint'] == ''
    props['anim_hint'] = ''
    assert ui.fire(cf.page, O['EVT_WINDOW_OPEN']) == 7
    assert props['anim_hint'] == hint
    ui.close(cf.page)
    assert ui.top() == p.win and list(p.deques.lists.values()) == [p.headers]


def test_a_set_with_toolbars_opens_as_covers_over_stocks_rows(fw, ui, recs, st, stock_globals):
    """A set with toolbars keeps stock's rows, none of them told of art made; its page still opens as covers."""
    use_set(st, MINIMAL)
    p = Playlists(fw, ui, recs)
    Config(fw)  # no PLAYLISTCF
    ready = fw.var('playlist_art_ready', C.c_void_p)
    ready.value = ui.fn('pl_art_ready')  # left by a page with row art
    p.ring(p.win)
    assert ui.fn('playlists__pl_cf_open') in ui.pending()
    assert all(ui.handlers(p.playlist(i), EVT_CLICK) == [PLAYLIST_PICK] for i in range(len(p.names)))
    assert not ready.value


def test_a_toolbar_set_s_page_closed_before_its_covers_stops_the_art_builds_too(fw, ui, recs, st, stock_globals):
    use_set(st, MINIMAL)
    p = Playlists(fw, ui, recs)
    Config(fw)  # no PLAYLISTCF
    p.ring(p.win)
    poll = ui.fn('playlist_art__pl_tick')
    assert len(fw.calls('fw_pthread_create')) == 1 and poll in ui.pending()
    ui.close(p.win)
    assert ui.fn('pl_cf_open') not in ui.pending() and poll not in ui.pending()
    assert len(fw.calls('fw_pthread_join')) == 1


def test_an_empty_list_says_so_and_offers_import(classic, ui):
    p = classic(counts=())
    p.ring(p.win)
    assert p.shown() == [('New Playlist…',), ('Import Playlists',)]
    none = ui.lookup(p.win, '_pl_none', 0)
    assert ui.nodes[none].text == 'No Playlists' and ui.nodes[none].visible


def test_the_picker_offers_new_playlist_and_no_dots(classic, ui):
    p = classic(add=1)
    p.ring(p.win)
    assert p.shown() == [('New Playlist…',), ('Gym', '12 Songs'), ('Road Trip', '1 Song'), ('Sleep', '0 Songs')]
    assert ui.nodes[p.win].props['_pl_mode'] == 1
    assert not any(ui.nodes[ui.lookup(p.playlist(i), f'img_more{i}', 0)].visible for i in range(3))
    assert not ui.handlers(p.win, EVT_KEY_UP)


def test_each_page_keeps_the_add_mode_it_opened_with(classic, ui):
    p = classic(add=1)
    p.ring(p.win)
    C.c_int.from_address(PLAYLIST_ADD_MODE).value = 0  # a picker over it closed
    p.ring(p.win)
    assert C.c_int.from_address(PLAYLIST_ADD_MODE).value == 1 and p.shown()[0] == ('New Playlist…',)


@pytest.mark.parametrize('left', [1, 2])
def test_a_covers_centre_opens_its_playlist_whatever_mode_a_picker_left(classic, ui, fw, left):
    """Cover Flow's Centre (playlist_open) runs stock's row click, which reads its one add mode global: an Add to
    Playlist picker over the covers leaves it at 1 (a song's hold) or 2 (Now Playing's), which would add to the
    playlist; the page's own mode, the list's 0, goes back first."""
    p = classic()
    p.ring(p.win)
    for i in range(3):
        ui.nodes[p.playlist(i)].name = str(i)  # stock names a row by its place in the live list
    C.c_int.from_address(PLAYLIST_ADD_MODE).value = left
    clicks = []
    fw.mock('stock_dispatch_trampoline', lambda w, e, *_: clicks.append((w, C.c_int.from_address(PLAYLIST_ADD_MODE).value)) or 0)
    fw.fn('playlist_open', None, C.c_void_p, C.c_int)(p.win, 2)  # Road Trip's cd_num
    assert clicks == [(p.playlist(1), 0)]


@pytest.mark.parametrize('under', ['playlist_page', 'another'])
def test_a_playlist_past_the_last_row_returns_to_its_own_list_only(classic, ui, fw, recs, under):
    p = classic()
    p.ring(p.win)
    for i in range(len(p.names)):
        ui.nodes[p.playlist(i)].name = str(i)
    # A picker added another playlist before Gym. Sleep is now past the rows still on screen.
    lists = fw.var('fw_ctx_p_deque_playlist', C.c_uint).value
    p.deques[lists].insert(0, recs(title='First', disc=4))
    if under != 'playlist_page':
        ui.window(under)
    covers = ui.window('coverflow_page')
    ui.nodes[ui.wm].children = ui.stack
    cf = fw.var('cf', Cf)
    cf.page, cf.scoped = covers, PLAYLISTS
    centre = fw.fn('playlist_open', None, C.c_void_p, C.c_int)
    clicks = []
    if under == 'playlist_page':
        centre(p.win, 2)  # Road Trip moved to the third row, which still exists
        clicks = [(p.playlist(2), EVT_CLICK)]
        assert ui.dispatched == clicks and ui.top() == covers
    centre(p.win, 3)  # Sleep has no row
    assert ui.dispatched == clicks and ui.closed == ([covers] if under == 'playlist_page' else [])


def test_a_covers_centre_opens_that_playlist_wherever_it_is_in_the_list(classic, ui, fw):
    p = classic()
    p.ring(p.win)
    for i in range(3):
        ui.nodes[p.playlist(i)].name = str(i)
    clicks = []
    fw.mock('stock_dispatch_trampoline', lambda w, *_: clicks.append(w) or 0)
    for cd_num in (3, 1):
        fw.fn('playlist_open', None, C.c_void_p, C.c_int)(p.win, cd_num)
    assert clicks == [p.playlist(2), p.playlist(0)]


def test_a_row_click_runs_stocks_handler_next_pass(classic, ui):
    p = classic()
    p.ring(p.win)
    ui.click(p.action('Select Playlists…'))
    assert not ui.dispatched
    ui.due('pl_due')
    target, kind = ui.dispatched[0]
    assert kind == EVT_CLICK and ui.handlers(target, EVT_CLICK) == [PL_STOCK[PL_EDIT]]


def test_the_last_row_clicked_in_a_pass_runs(classic, ui):
    p = classic()
    p.ring(p.win)
    ui.click(p.action('Select Playlists…'))
    ui.click(p.action('New Playlist…'))
    ui.due()
    assert [ui.handlers(t, EVT_CLICK) for t, _ in ui.dispatched] == [[PL_STOCK[PL_NEW]]]


def test_a_row_run_after_the_page_went_does_nothing(classic, ui):
    p = classic()
    p.ring(p.win)
    ui.click(p.action('New Playlist…'))
    ui.window('home_page')
    ui.due()
    assert not ui.dispatched


def menu_over_the_covers(fw, ui, classic, st, qm, action):
    """The menu's state as the hold leaves it, set by hand: the playlists' covers over Classic's Playlists page, and
    the menu over them with a row picked."""
    p = classic()
    p.ring(p.win)
    covers = ui.window('coverflow_page')
    ui.nodes[ui.wm].children = ui.stack  # the window manager's children are its windows, as the covers walk them
    cf = fw.var('cf', Cf)
    cf.page, cf.scoped = covers, PLAYLISTS
    dialog = ui.window('dialog')
    st('qm_dialog', C.c_void_p).value = dialog
    qm('qm_action').value = QA[action]
    return covers, dialog, cf


@pytest.mark.parametrize('action, stock', [('NEW_PLAYLIST', PL_NEW), ('EDIT_PLAYLISTS', PL_EDIT),
                                           ('IMPORT_PLAYLISTS', PL_IMPORT)])
def test_the_covers_menu_runs_the_page_s_own_row_once_the_menu_has_gone(fw, ui, classic, st, qm, action, stock):
    """New Playlist, Select Playlists… and Import Playlists from the hold's menu over the covers: nothing runs inside
    the menu's close; the pass after, the covers close over the Playlists page; the pass after that, the page's own
    row runs stock's handler, as a click on it does, and nothing else opens."""
    covers, dialog, _ = menu_over_the_covers(fw, ui, classic, st, qm, action)
    fw.fn('queue_menu__qm_run', C.c_int, C.c_void_p)(None)
    assert dialog not in ui.stack and covers in ui.stack and not ui.dispatched
    assert ui.fn('queue_menu__qm_edit_run') in ui.pending()
    ui.due('queue_menu__qm_edit_run')
    assert covers not in ui.stack and not ui.dispatched
    ui.due('pl_due')
    assert [ui.handlers(t, EVT_CLICK) for t, _ in ui.dispatched] == [[PL_STOCK[stock]]]
    assert not ui.contexts and not ui.toasts


def test_the_covers_gone_before_the_pass_after_the_menu_runs_nothing(fw, ui, classic, st, qm):
    covers, dialog, cf = menu_over_the_covers(fw, ui, classic, st, qm, 'NEW_PLAYLIST')
    fw.fn('queue_menu__qm_run', C.c_int, C.c_void_p)(None)
    ui.close(covers)
    cf.page, cf.scoped = None, 0  # as the covers' own close leaves them
    assert ui.fn('queue_menu__qm_edit_run') in ui.pending()
    ui.due('queue_menu__qm_edit_run')
    ui.due('pl_due')
    assert not ui.dispatched


def select_mode(p, ui, fw):
    """Select Playlists… as stock's handler takes it: g_navbar_status 1, the rows rebuilt with their marks."""
    def edit(w, e, *_):
        fw.var('g_navbar_status', C.c_ubyte).value = 1
        p.ring(p.win)
    fw.mock('stock_dispatch_trampoline', edit)
    ui.click(p.action('Select Playlists…'))
    ui.due('pl_due')


def test_edit_playlists_shows_select_modes_rows(classic, ui, fw):
    p = classic()
    p.ring(p.win)
    select_mode(p, ui, fw)
    assert p.shown() == [('Select All',), ('Gym', '12 Songs'), ('Road Trip', '1 Song'), ('Sleep', '0 Songs'),
                         ('Import Playlists',), ('Done',)]
    assert p.title() == 'Select Playlists' and ui.nodes[p.win].props['_pl_marks'] == 1
    assert ui.nodes[p.view].props['_ringnav_index'] == 1  # Select All's first playlist


def recount(p, ui):
    """A playlist row's click: stock's pick (a stub: the marks are p.marked), then the rows count them."""
    stock_handler(PLAYLIST_PICK, 0)
    ui.click(p.playlist(0), 0)


@in_fork
def test_marks_offer_export_and_delete_with_their_count(classic, ui, fw):
    p = classic()
    p.ring(p.win)
    select_mode(p, ui, fw)
    p.marked |= {0, 2}
    recount(p, ui)
    assert p.shown()[-3:] == [('Export 2 Playlists',), ('Delete 2 Playlists…',), ('Done',)]
    assert p.title() == '2 Selected'
    p.marked = {1}
    recount(p, ui)
    assert p.shown()[-3:] == [('Export 1 Playlist',), ('Delete 1 Playlist…',), ('Done',)] and p.title() == '1 Selected'


@in_fork
def test_select_all_reads_deselect_all_once_all_are(classic, ui, fw):
    p = classic()
    p.ring(p.win)
    select_mode(p, ui, fw)
    C.c_ubyte.from_address(G_ALLSELECT_FLAG).value = 1
    recount(p, ui)
    assert p.shown()[0] == ('Deselect All',)


def test_done_leaves_select_mode_for_the_list_on_edit(classic, ui, fw):
    p = classic()
    p.ring(p.win)
    select_mode(p, ui, fw)
    fw.var('g_navbar_status', C.c_ubyte).value = 0  # stock's Done
    p.ring(p.win)
    assert p.shown()[:2] == [('New Playlist…',), ('Select Playlists…',)] and ui.nodes[p.win].props['_pl_marks'] == 0
    assert p.title() == 'Playlists'


@pytest.mark.parametrize('lit, then', [('Select All', 'Gym'), ('Gym', 'Gym'), ('Sleep', 'Sleep'),
                                       ('Import Playlists', 'Select Playlists…'), ('Done', 'Select Playlists…')])
def test_leaving_select_mode_keeps_a_playlists_highlight_and_moves_an_actions(classic, ui, fw, lit, then):
    p = classic()
    p.ring(p.win)
    select_mode(p, ui, fw)
    at = ui.nodes[p.view].props
    at['_ringnav_index'] = [row[0] for row in p.shown()].index(lit)
    fw.var('g_navbar_status', C.c_ubyte).value = 0  # stock's Done
    p.ring(p.win)
    assert p.shown()[at['_ringnav_index']][0] == then


@in_fork
def test_a_mark_outside_select_mode_changes_nothing(classic, ui, fw):
    p = classic()
    p.ring(p.win)
    rows = p.shown()
    p.marked = {0}
    recount(p, ui)
    assert p.shown() == rows


@pytest.mark.parametrize('failing', ['select id from playlist', 'select count(*)'])
def test_a_new_playlist_whose_lookup_fails_is_not_made(fw, failing):
    seen = []
    fw.mock('sqlite3_exec', lambda db, sql, cb, ctx, *_: seen.append(cstr(sql)) or int(cstr(sql).startswith(failing)))
    assert fw.fn('ringnav_playlist_create', C.c_int, C.c_void_p, C.c_char_p)(0x10, b'Mine') == -1
    assert seen[-1] == 'rollback' and not any(q.startswith('insert') for q in seen)


def test_return_in_select_mode_is_done(classic, ui, fw):
    p = classic()
    p.ring(p.win)
    select_mode(p, ui, fw)
    seen = []
    fw.mock('stock_dispatch_trampoline', lambda w, e, *_: seen.append(ui.handlers(w, EVT_CLICK)))
    assert ui.key(p.win, KEY_RETURN) == STOP
    ui.due('pl_due')
    assert seen == [[PL_STOCK[PL_DONE]]]


def test_import_in_select_mode_clicks_stocks_tile(classic, ui, fw):
    p = classic()
    p.ring(p.win)
    select_mode(p, ui, fw)
    seen = []
    fw.mock('stock_dispatch_trampoline', lambda w, e, *_: seen.append(ui.handlers(w, EVT_CLICK)))
    ui.click(p.action('Import Playlists'))
    ui.due('pl_due')
    assert seen == [[PL_STOCK[PL_IMPORT]]]


def test_leaving_the_page_in_select_mode_leaves_select_mode(classic, ui, fw):
    p = classic()
    p.ring(p.win)
    select_mode(p, ui, fw)
    ui.close(p.win)
    assert fw.var('g_navbar_status', C.c_ubyte).value == 0


def test_leaving_the_page_otherwise_leaves_stocks_mode_alone(classic, ui, fw):
    p = classic()
    p.ring(p.win)
    fw.var('g_navbar_status', C.c_ubyte).value = 2
    ui.close(p.win)
    assert fw.var('g_navbar_status', C.c_ubyte).value == 2


@in_fork
def test_return_outside_select_mode_is_stocks(classic, ui, fw):
    p = classic()
    p.ring(p.win)
    log = stock_handler(PLAYLIST_KEYUP, 9)
    assert ui.key(p.win, KEY_RETURN) == 9 and log[0] == p.win and not ui.timers


@in_fork
@pytest.mark.parametrize('add, status, x, passed', [
    (0, 0, PL_MARK_X, PL_MARK_X),       # the dots' column: More, as stock's
    (0, 0, PL_MARK_X - 1, 0),           # left of it: the playlist opens
    (0, 1, 100, 100),                   # select mode: stock's mark, where it was
    (1, 0, PL_MARK_X + 10, 0),          # the picker has no More: a pick
])
def test_a_playlist_rows_tap_is_more_only_on_its_dots(classic, ui, fw, add, status, x, passed):
    p = classic(add=add)
    p.ring(p.win)
    fw.var('g_navbar_status', C.c_ubyte).value = status
    log = stock_handler(PLAYLIST_PICK, 0)
    button = p.playlist(0)
    assert ui.handlers(button, EVT_CLICK)[0] == ui.fn('pl_pick')
    ui.click(button, x)
    assert log[0] == button and log[2] == passed


@in_fork
def test_the_lit_rows_tap_opens_even_on_the_dots(classic, ui, st, fw):
    p = classic()
    p.ring(p.win)
    log = stock_handler(PLAYLIST_PICK, 0)
    button = p.playlist(0)
    st('sel_accent', C.c_void_p).value = ui.nodes[button].parent
    ui.click(button, PL_MARK_X + 5)
    assert log[2] == 0


class Menu(C.Structure):
    _fields_ = [('w', C.c_void_p), ('at', C.c_void_p * 512), ('id', C.c_int * 512), *((k, C.c_int) for k in
                'n kind rows row height ctx cols'.split()), ('scope', C.c_uint)]


def menu(fw, rows):
    """The C's own menu (g_menu, which fw.var checks the mirror against), holding rows."""
    m = fw.var('g_menu', Menu)
    m.n = len(rows)
    for i, b in enumerate(rows):
        m.at[i], m.id[i] = b, i
    return m


def test_a_fresh_classic_list_starts_on_its_first_playlist(classic, ui, fw):
    p = classic()
    p.ring(p.win)
    m = menu(fw, [ui.kids(item)[0] for item in ui.kids(p.view) if ui.nodes[item].visible])
    first = fw.fn('pl_first', C.c_int, C.POINTER(Menu), C.c_int)
    assert first(m, 0) == 2 and first(m, 3) == 3  # below New and Edit; a playlist stays


def test_a_list_with_no_actions_first_starts_where_it_is(fw, ui):
    m = menu(fw, [ui.child(ui.child(0, 'list_item'), 'button') for _ in range(2)])
    assert fw.fn('pl_first', C.c_int, C.POINTER(Menu), C.c_int)(m, 0) == 0


# Go to Album and Go to Artist (qm_goto), and the classinfo they borrow.
def classinfo(fw):
    return (C.c_char * 912).from_address(C.addressof(fw.var('fw_ctx_g_local_classinfo_save', C.c_char)))


def test_go_to_album_opens_its_songs_and_puts_the_browsing_back_after(fw, ui, st, recs):
    info = classinfo(fw)
    struct.pack_into('<I', info, 0, 0xf003)
    info[0xd:0xd + 4] = b'Old\0'
    before = bytes(info)
    ui.routes['playerjumpinfo_page'] = lambda ctx: ui.window('playerjumpinfo_page')
    r = recs(album='Abbey Road', path='/mnt/mmc/a.flac', id_=4)
    fw.fn('queue_menu__qm_goto', None, C.c_void_p, C.c_int)(r, 1)
    assert struct.unpack_from('<I', info)[0] == 0xff10 and info[9] == b'\0'
    assert C.string_at(C.addressof(info) + 0xd) == b'Abbey Road' and ui.went == ['playerjumpinfo_page']
    page = ui.top()
    assert ui.handlers(page, EVT_WINDOW_CLOSE) == [ui.fn('qm_restore')]
    ui.fire(page, EVT_WINDOW_CLOSE)
    assert bytes(info) == before


def test_go_to_album_writes_the_artist_too(fw, ui, st, recs):
    r = recs(artist='The Beatles', path='/mnt/mmc/a.flac')
    fw.fn('queue_menu__qm_goto', None, C.c_void_p, C.c_int)(r, 1)
    assert C.string_at(C.addressof(classinfo(fw)) + 0x10d) == b'The Beatles'


def test_go_to_artist_opens_artistinfo_with_the_class_and_record(fw, ui, qm, recs):
    seen = []
    ui.routes['localmusic/artistinfo_page'] = lambda ctx: seen.append((C.c_int.from_address(ctx).value,
                                                                         C.c_void_p.from_address(ctx + 8).value)) or ui.window('artistinfo_page')
    qm('qm_cls', C.c_uint).value = 0xf004
    r = recs(artist='Nina Simone', path='/mnt/mmc/n.flac')
    fw.fn('queue_menu__qm_goto', None, C.c_void_p, C.c_int)(r, 0)
    assert seen == [(0xf004, r)] and ui.handlers(ui.top(), EVT_WINDOW_CLOSE) == [ui.fn('qm_restore')]


def artist_named(ui):
    """The artists Go to Artist opens pages for, read off each page's record as it opens."""
    seen = []
    ui.routes['localmusic/artistinfo_page'] = lambda ctx: seen.append(field(C.c_void_p.from_address(ctx + 8).value, REC_ARTIST)) or ui.window('artistinfo_page')
    return seen


@pytest.mark.parametrize('playing', [False, True])
@pytest.mark.parametrize('artist_type, album_artist, named', [(1, 'The Beatles', 'The Beatles'), (1, '', 'Paul McCartney'),
                                                             (0, 'The Beatles', 'Paul McCartney')])
def test_go_to_artist_names_the_artist_as_artists_groups_them(fw, ui, recs, artist_type, album_artist, named, playing):
    seen = artist_named(ui)
    fw.var('fw_ctx_artist_type', C.c_int).value = artist_type
    r = recs(artist='Paul McCartney', album_artist=album_artist, path='/mnt/mmc/p.flac')
    if playing:  # stock copies a Library song's path and artist but leaves its album artist empty
        fw.var('fw_ctx_g_play_id3_info', C.c_char * 2716).value = b'/mnt/mmc/p.flac'
    fw.fn('queue_menu__qm_goto', None, C.c_void_p, C.c_int)(r, 0)
    assert seen == [named] and field(r, REC_ARTIST) == 'Paul McCartney'  # a copy is named, the row stays


@pytest.mark.parametrize('artist_type, album_artist, named', [(1, 'The Beatles', 'The Beatles'), (1, '', 'Paul McCartney'),
                                                             (0, 'The Beatles', 'Paul McCartney')])
def test_artist_info_names_the_playing_songs_artist_as_go_to_artist_does(fw, recs, artist_type, album_artist, named):
    fw.var('fw_ctx_artist_type', C.c_int).value = artist_type
    r = recs(artist='Paul McCartney', album_artist=album_artist, path='/mnt/mmc/p.flac')
    queue = Deques(fw).new([recs(artist='Other', album_artist='Another', path='/mnt/mmc/o.flac'), r])
    row = fw.fn('ringnav_more_artist', C.c_void_p, C.c_void_p, C.c_uint)(queue, 1)
    assert field(row, REC_ARTIST) == named and field(r, REC_ARTIST) == 'Paul McCartney'  # a copy is named, the queue's row stays


def test_go_to_artist_takes_the_playing_files_album_artist_a_folder_row_lacks(fw, ui, recs):
    seen = artist_named(ui)
    fw.var('fw_ctx_artist_type', C.c_int).value = 1
    info = fw.var('fw_ctx_g_play_id3_info', C.c_char * 2716)
    C.memmove(info, b'/mnt/mmc/p.flac\0', 16)
    C.memmove(C.addressof(info) + O['ID3_ALBUM'] + O['MUSIC_INFO_ALBUM_ARTIST'], b'The Beatles\0', 12)
    fw.fn('queue_menu__qm_goto', None, C.c_void_p, C.c_int)(recs(artist='Paul McCartney', path='/mnt/mmc/p.flac'), 0)
    assert seen == ['The Beatles']


def test_a_go_to_that_opened_nothing_keeps_no_restore(fw, ui, st, recs):
    under = ui.window('playing_page')
    fw.fn('queue_menu__qm_goto', None, C.c_void_p, C.c_int)(recs(album='A'), 1)
    assert ui.top() == under and not ui.handlers(under, EVT_WINDOW_CLOSE)


# The queue menu: a Play/Pause hold (ringnav_keylong, qm_hold), its dialog (qm_open), a row's run (qm_run).
class Card(Files):
    """Files, appends too ("ab" keeps what the file held), with access() and fputs."""
    def __init__(self, fw, files=None):
        super().__init__(fw, files)
        fw.mock('fw_access', self.access)
        fw.mock('fw_fputs', lambda s, f, *_: self.fwrite(s, 1, len(C.string_at(s)), f) and 0)

    def fopen(self, path, mode, *_):
        handle = super().fopen(path, mode)
        if handle and 'a' in cstr(mode):
            self.open[handle][2] = self.files.get(cstr(path), b'')
        return handle

    def fseek(self, f, offset, whence, *_):
        state = self.open[f]
        if whence == 2 and state[2] is not None:  # an append's end is what it holds, a new file's too
            state[1] = C.c_int(offset).value + len(state[2])
            return 0
        return super().fseek(f, offset, whence)


class Hold:
    """A Play/Pause hold from ringnav_keylong to the menu's rows: Play held in stock's input status, the hold's
    timer run as the next pass, the sortselect dialog stock opens for it (its navbar's title and Return, its list
    of stock's sort rows, which the menu replaces)."""
    def __init__(self, fw, ui, st, recs, mcl):
        self.fw, self.ui, self.st, self.recs, self.mcl = fw, ui, st, recs, mcl
        self.deques, self.dialog, self.folders = Deques(fw), 0, set()
        self.card = Card(fw)
        C.c_uint64.from_address(O['MCL_POOL']).value = self.deques.new()
        ui.routes['dialog/sortselect_dialog'] = lambda ctx: self.open_dialog()
        ui.press(KEY_PLAY, 0x51)
        fw.mock('fw___xstat', lambda v, path, info, *_: setattr(C.c_uint.from_address(info + 20), 'value',
                                                               0o040755 if cstr(path) in self.folders else 0o100644))
        self.keylong = fw.fn('ringnav_keylong', C.c_int, C.c_void_p, C.c_void_p)

    def open_dialog(self):
        ui = self.ui
        d = ui.window('sortselect_dialog', 'dialog')
        nav = ui.child(d, 'view', 0, 0, 375, 44)
        ui.nodes[nav].name = 'view_navbar'
        ui.nodes[ui.child(nav, 'image', 0, 0, 44, 44)].name = 'img_return'
        ui.nodes[ui.child(nav, 'hscroll_label', 44, 0, 287, 44)].name = 'scrlabel_title'
        lv = ui.child(d, 'list_view', 0, 44, 375, 210)
        ui.nodes[lv].name = 'list_view'
        view = ui.child(lv, 'scroll_view', 0, 0, 375, 210)
        ui.nodes[view].name = 'scroll_view'
        for caption in ('Title', 'Artist', 'Album'):
            ui.nodes[ui.child(ui.child(view, 'list_item'), 'hscroll_label')].text = caption
        self.dialog = d

    def now_playing(self, songs, at=1, held=False):
        """Now Playing over a queue of songs, playing its at'th. Held, the queue holds its own copies of them as
        libcstl's does (Rows), for Play Next, which turns rows into place by their bytes (playback_queue_insert)."""
        if held:
            rows = Rows(self.fw)
            self.deques = rows
            C.c_uint64.from_address(O['MCL_POOL']).value = rows.new()
            self.queue = rows.rows(songs)
        else:
            self.queue = self.deques.new(songs)
        self.fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = self.queue
        self.mcl.type, self.mcl.pos = 1, at
        self.page = self.ui.window('playing_page')
        return self

    def songs_page(self, name, records, sel=0, cls=0xf001, showlist=True):
        """A page of rows, one a record of the showlist, the selection on sel as ringnav_select left it; g_class_type
        cls."""
        ui = self.ui
        self.page = ui.window(name)
        self.list = ui.child(self.page, 'scroll_view', 0, 30, 375, 290)
        C.c_ubyte.from_address(self.list + O['VIEW_VERTICAL']).value = 1
        for i, r in enumerate(records):
            item = ui.child(self.list, 'list_item', 0, 72 * i, 375, 72)
            button = ui.child(item, 'button', 0, 0, 375, 72)
            ui.bind(button, EVT_CLICK, 0x4b0000, i)  # stock's row click
            ui.nodes[ui.child(button, 'hscroll_label')].text = f'row {i}'
        if showlist:
            self.fw.var('fw_ctx_p_deque_showlist', C.c_uint).value = self.deques.new(records)
        self.fw.var('fw_ctx_g_class_type', C.c_uint).value = cls
        self.fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(self.list, sel, len(records))
        return self

    def hold(self, key=KEY_PLAY):
        event = C.create_string_buffer(0x40)
        struct.pack_into('<i', event, EVENT_KEY, key)
        return self.keylong(None, event)

    def view(self):
        return self.ui.lookup(self.dialog, 'scroll_view', 1)

    def menu(self):
        """The menu, once the hold's pass ran: its rows, None when none opened."""
        self.ui.due('qm_open')
        return self.ui.rows(self.view()) if self.dialog in self.ui.stack else None

    def open_menu(self):
        self.hold()
        self.menu()

    def title(self):
        return self.ui.nodes[self.ui.lookup(self.dialog, 'scrlabel_title', 1)].text

    def pick(self, caption):
        self.ui.click(self.ui.find(self.view(), caption))
        self.ui.due('qm_run')

    def choose(self, caption):
        self.open_menu()
        self.pick(caption)


@pytest.fixture
def hold(fw, ui, st, recs, mcl):
    use_set(st, MINIMAL)
    return Hold(fw, ui, st, recs, mcl)


def song(recs, n, **kw):
    return recs(path=f'/mnt/mmc/Music/{n}.flac', title=f'Song {n}', album=kw.pop('album', 'Abbey Road'),
                artist=kw.pop('artist', 'The Beatles'), **kw)


PLAYING_ROWS = ['Play Next', 'Add to Queue', 'View Queue', 'Save Queue as Playlist', 'Add to Favourites',
                'Add to Playlist', 'Go to Album', 'Go to Artist', 'Shuffle', 'Repeat', 'Group by: Album']


def test_holding_play_on_now_playing_opens_its_menu(hold, recs, ui, st):
    hold.now_playing([song(recs, i) for i in range(3)])
    assert hold.hold() == STOP and ui.pending() == [ui.fn('qm_open')] and not hold.fw.calls('stock_keylong_trampoline')
    assert hold.menu() == PLAYING_ROWS and hold.title() == 'Song 1'
    assert ui.nodes[ui.lookup(hold.dialog, 'scrlabel_title', 1)].props['loop'] == 1  # it loops, as Now Playing's
    assert st('qm_press', C.c_ulonglong).value == 0x51


def test_now_playing_offers_restore_only_after_a_pick_replaces_the_queue(hold, recs, fw):
    hold.now_playing([song(recs, i) for i in range(3)])
    fw.mock('mclGetPlayStatus', lambda *_: 2)
    begin, end = (fw.fn('playback_pick_' + step, None) for step in ('begin', 'end'))
    begin()
    end()  # no load
    assert not fw.fn('playback_has_previous', C.c_int)()
    begin()
    fw.var('playback_loads', C.c_uint).value += 1
    end()
    hold.now_playing([song(recs, i) for i in range(4, 7)])
    assert hold.hold() == STOP
    assert hold.menu() == PLAYING_ROWS[:4] + ['Restore Previous Queue'] + PLAYING_ROWS[4:]


def test_now_playings_menu_offers_its_folder_rating_and_more(hold, recs, ui, st):
    hold.now_playing([song(recs, i) for i in range(3)])
    hold.folders.add('/mnt/mmc/Music')
    st('rate_win', C.c_void_p).value = hold.page
    st('np_win', C.c_void_p).value = hold.page
    ui.nodes[ui.child(hold.page, 'image')].name = 'img_more'
    hold.hold()
    assert hold.menu() == PLAYING_ROWS[:8] + ['Go to Folder'] + PLAYING_ROWS[8:] + ['Rate', 'More…']


def test_a_favourite_reads_remove_and_its_rating_full(hold, recs, ui, st):
    hold.now_playing([song(recs, i) for i in range(3)])
    st('rate_win', C.c_void_p).value = hold.page
    hold.fw.mock('checkFavExist', lambda *_: 1)
    hold.hold()
    rows = hold.menu()
    assert 'Remove from Favourites' in rows and 'Add to Favourites' not in rows
    assert rows[-1] == 'Rate  ' + '♥' * 5


def test_go_to_is_left_out_where_its_page_is_open(hold, recs, ui):
    hold.now_playing([song(recs, i) for i in range(3)])
    ui.window('artistinfo_page')
    ui.window('playerjumpinfo_page')
    hold.page = ui.window('playing_page')
    hold.hold()
    rows = hold.menu()
    assert 'Go to Album' not in rows and 'Go to Artist' not in rows


@pytest.mark.parametrize('artist_type', [0, 1])
def test_a_song_tagged_only_with_an_album_artist_goes_to_it_under_album_artist(hold, recs, fw, artist_type):
    fw.var('fw_ctx_artist_type', C.c_int).value = artist_type
    hold.now_playing([recs(path=f'/mnt/mmc/{i}.flac', album='Abbey Road', album_artist='The Beatles') for i in range(3)])
    hold.hold()
    assert ('Go to Artist' in hold.menu()) == bool(artist_type)


def test_an_untagged_song_has_no_go_to(hold, recs):
    hold.now_playing([recs(path=f'/mnt/mmc/{i}.flac', name=f'{i}.flac') for i in range(3)])
    hold.hold()
    rows = hold.menu()
    assert 'Go to Album' not in rows and 'Go to Artist' not in rows and hold.title() == '1'  # the name less its type


def test_a_card_apps_song_has_no_go_to_where_its_app_takes_none(hold, recs):
    hold.card.files['/mnt/mmc/.foo/q2app'] = b'name=Foo\n'  # no goto=1, and the Library holds no app's song
    hold.now_playing([recs(path='/mnt/mmc/.foo/a.flac', title='A', album='Abbey Road', artist='The Beatles')] * 2)
    hold.hold()
    assert hold.menu() == [row for row in PLAYING_ROWS if not row.startswith('Go to')]


@pytest.mark.parametrize('cls', [0xff10, 0xff11])
def test_an_albums_own_track_list_has_no_go_to_album(hold, recs, cls):
    hold.songs_page('localclass_page', [song(recs, i) for i in range(3)], sel=1, cls=cls)
    hold.hold()
    assert hold.menu() == ['Play Next', 'Add to Queue', 'Add to Favourites', 'Add to Playlist', 'Go to Artist',
                           'Start Selection']


@pytest.mark.parametrize('shown, offered', [('Abbey Road', False), ('Revolver', True)])
def test_go_to_album_is_left_out_where_cover_flow_shows_that_album_alone(hold, recs, ui, fw, shown, offered):
    cf = cover_flow(fw, ui, 2)  # TRACKS
    cf.scoped, cf.albums = 3, hold.deques.new([song(recs, 0, album=shown)])  # ALBUM_TRACKS: that album's page
    hold.now_playing([song(recs, i) for i in range(3)])
    hold.hold()
    rows = hold.menu()
    assert ('Go to Album' in rows) == offered and 'Go to Artist' in rows


def test_now_playing_offers_a_books_chapters(hold, recs, ui):
    hold.now_playing([recs(path=f'/mnt/mmc/Music/{i}.m4b', title=f'Book {i}') for i in range(3)])
    hold.hold()
    assert hold.menu()[:3] == ['Play Next', 'Add to Queue', 'Chapters']


def test_return_closes_the_menu_and_other_keys_dont(hold, recs, ui, st):
    hold.now_playing([song(recs, i) for i in range(3)])
    hold.open_menu()
    assert ui.key(hold.dialog, KEY_PLAY) == 0 and hold.dialog in ui.stack
    assert ui.key(hold.dialog, KEY_RETURN) == STOP and hold.dialog not in ui.stack and not st('qm_dialog', C.c_void_p).value


def test_the_title_bars_return_closes_it(hold, recs, ui):
    hold.now_playing([song(recs, i) for i in range(3)])
    hold.open_menu()
    ui.click(ui.lookup(hold.dialog, 'img_return', 1))
    assert hold.dialog not in ui.stack


def test_add_to_favourites_tags_the_playing_song_alone(hold, recs, ui, st):
    hold.now_playing([song(recs, i) for i in range(3)])
    hold.choose('Add to Favourites')
    assert hold.dialog not in ui.stack
    assert [a[0] for _, a in hold.fw.calls('batch_init_selectrecord')] == [3]
    assert [a[0] for _, a in hold.fw.calls('batch_set_selectitem')] == [1]
    (cls, kind, songs, *_), = [a for _, a in hold.fw.calls('batch_add_file')]
    assert (cls, kind, songs & 0xffffffff) == (0xf001, 0xf00a, hold.queue)


def test_remove_from_favourites_untags_the_song(hold, recs, ui, fw):
    songs = [song(recs, i) for i in range(3)]
    hold.now_playing(songs)
    fw.mock('checkFavExist', lambda *_: 1)
    hold.choose('Remove from Favourites')
    assert [a[0] for _, a in fw.calls('deleteMusicFromFav')] == [songs[1]] and fw.var('g_delete_flag', C.c_ubyte).value == 0


@pytest.mark.parametrize('row, fav', [('Add to Favourites', 0), ('Remove from Favourites', 1)])
def test_now_playings_heart_is_drawn_after_a_favourite_from_its_menu(hold, recs, ui, st, fw, row, fav):
    """The menu closes before its row runs, so Now Playing, in front again, drew its heart from My Fav as it was.
    The next lit frame forces stock's update once more (np_update_poll), which draws the heart from the change."""
    hold.now_playing([song(recs, i) for i in range(3)])
    fw.mock('checkFavExist', lambda *_: fav)
    st('np_win', C.c_void_p).value = hold.page
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    forced = []
    update = NL.NowPlayingFront.UPDATE(lambda win, force: forced.append(force) or 0)
    saved = C.string_at(NL.NP_UPDATE, 12)
    claim(NL.NP_UPDATE)
    C.memmove(NL.NP_UPDATE, b'\x48\xb8' + struct.pack('<Q', C.cast(update, C.c_void_p).value) + b'\xff\xe0', 12)
    try:
        wm = NL.Wm(fw)
        wm.call(wm.p)  # the page as it opened: its song drawn
        assert forced == [1]
        hold.choose(row)
        assert hold.dialog not in ui.stack
        forced.clear()
        wm.call(wm.p)
        assert forced == [1]
    finally:
        C.memmove(NL.NP_UPDATE, saved, 12)
        assert not NL.libc.mprotect(NL.NP_UPDATE & ~0xfff, 0x2000, 3)


@pytest.mark.parametrize('row, state', [('Add to Favourites', b'1'), ('Remove from Favourites', b'0')])
def test_a_favourite_from_the_menu_is_told_to_the_song_s_card_app(hold, recs, fw, row, state):
    """A song in a card app's favdir (q2-jellyfin's synced Jellyfin): the row's My Fav change goes to its fav.log."""
    hold.now_playing([recs(path=f'/mnt/mmc/Jellyfin/{i}.flac', title=f'Song {i}') for i in range(3)])
    fw.mock('checkFavExist', lambda *_: row.startswith('Remove'))
    favdir_card(fw, hold.card.files)
    hold.choose(row)
    assert hold.card.files['/mnt/mmc/.jf/fav.log'] == b'\npath\t' + state + b'\t/mnt/mmc/Jellyfin/1.flac\n'


def test_player_apps_see_the_queue_menus_favourite_change(hold, recs, fw):
    hold.now_playing([song(recs, i) for i in range(3)])
    now, fav = 1000, 0
    fw.mock('time_now_ms', lambda *_: now)
    fw.mock('checkFavExist', lambda *_: fav)
    poll = fw.fn('addon_player_poll', None, C.c_int)
    poll(1)
    assert b'heart=0\n' in hold.card.files['/tmp/q2-player']
    hold.choose('Add to Favourites')
    now, fav = now + 100, 1
    poll(1)
    assert b'heart=1\n' in hold.card.files['/tmp/q2-player']


def test_view_queue_opens_stocks_queue_in_order(hold, recs, ui):
    hold.now_playing([song(recs, i) for i in range(3)])
    hold.choose('View Queue')
    assert ui.went[-1] == 'playerqueue_page'


@pytest.mark.parametrize('failure', ['', 'missing track', 'insert error', 'queue changed', 'busy commit'])
def test_save_queue_as_playlist(hold, recs, fw, ui, tmp_path, failure):
    path = tmp_path / 'database.db'
    first, second = "/mnt/mmc/It's here.flac", '/mnt/mmc/Cue.flac'
    with sqlite3.connect(path) as db:
        db.execute(PLAYLIST)
        db.execute("insert into playlist(id, filename, cd_num) values(3, 'Queue 1', 3)")
        if failure == 'insert error':
            db.execute("create trigger fail before insert on playlist when new.time=120 "
                       "begin select raise(abort, 'write failed'); end;")
    _, sqls = real_sqlite(fw, path)
    hold.card.files[first] = b''
    if failure != 'missing track':
        hold.card.files[second] = b''
    a, b = recs(path=first, title="It's here"), recs(path=second, cue=120, end=155, track=2)
    hold.now_playing([a, b, a])
    hold.open_menu()
    if failure == 'queue changed':
        hold.deques[hold.queue][2] = b
    with db:
        if failure == 'busy commit':  # the covers' worker reading: BEGIN IMMEDIATE works, COMMIT is busy
            db.execute('begin')
            db.execute('select * from playlist').fetchall()
        hold.pick('Save Queue as Playlist')
    assert fw.var('g_delete_flag', C.c_ubyte).value == (0 if failure else 1)

    with sqlite3.connect(path) as db:
        assert db.execute('select filename from playlist where id=3').fetchone() == ('Queue 1',)
        saved = db.execute('select fileurl, name, track, time, time_end from playlist '
                           'where cd_num=0 and id>100 order by id').fetchall()
        if failure:
            assert db.execute('select count(*) from playlist').fetchone() == (1,)
            assert ui.toasts == ['Queue unchanged' if failure == 'queue changed' else 'Could not save playlist']
        else:
            assert sum(q.startswith(b'select id from playlist') for q in sqls) == 1
            assert db.execute('select filename from playlist where id=0').fetchone() == ('Queue 2',)
            assert saved == [(first, "It's here", 0, 0, 0), (second, 'Cue.flac', 2, 120, 155),
                             (first, "It's here", 0, 0, 0)]
            assert ui.toasts == ['Saved as Queue 2']
            assert hold.deques[hold.queue] == [a, b, a]


@pytest.mark.parametrize('case', ['no slots', 'header error', 'metadata', 'numbers', 'not music', 'off card', 'no record'])
def test_an_unsavable_queue_leaves_neither_a_header_nor_a_partial_playlist(hold, recs, fw, ui, tmp_path, case):
    path = tmp_path / 'database.db'
    with sqlite3.connect(path) as db:
        db.execute(PLAYLIST)
        if case == 'no slots':
            db.executemany('insert into playlist(id,filename) values(?,?)', [(i, str(i)) for i in range(100)])
        if case == 'header error':
            db.execute("create trigger fail before insert on playlist when new.id<=100 "
                       "begin select raise(abort, 'write failed'); end;")
        before = db.execute('select * from playlist').fetchall()
    _, sqls = real_sqlite(fw, path)
    track = '/mnt/mmc/a.flac'
    hold.card.files[track] = b''
    if case in ('metadata', 'numbers'):
        # Quoting doubles each apostrophe. In the second case the tags fit but the numeric fields do not.
        tag = "'" * (2000 if case == 'metadata' else 1990)
        bad = recs(path=track, title=tag, artist=tag)
    else:
        bad = 0 if case == 'no record' else recs(kind=7 if case == 'not music' else 8,
                                                 path='/tmp/a.flac' if case == 'off card' else track)
    queue = hold.deques.new([recs(path=track), bad])
    fw.fn('playlist_save_queue', None, C.c_void_p)(queue)
    assert sqls[-1] == b'rollback' and ui.toasts == ['Could not save playlist']
    assert not fw.var('g_delete_flag', C.c_ubyte).value
    with sqlite3.connect(path) as db:
        assert db.execute('select * from playlist').fetchall() == before


@pytest.mark.parametrize('last, saved', [(2147483645, True), (2147483646, False), (2147483648, False)])
def test_save_queue_rolls_back_if_the_song_ids_are_exhausted(hold, recs, fw, ui, tmp_path, last, saved):
    path = tmp_path / 'database.db'
    with sqlite3.connect(path) as db:
        db.execute(PLAYLIST)
        db.execute('insert into playlist(id, cd_num) values(?, 3)', (last,))
    real_sqlite(fw, path)
    track = '/mnt/mmc/a.flac'
    hold.card.files[track] = b''
    hold.now_playing([recs(path=track)] * 2)
    hold.choose('Save Queue as Playlist')
    with sqlite3.connect(path) as db:
        ids = [row[0] for row in db.execute('select id from playlist order by id')]
    assert ids == ([0, last, last + 1, last + 2] if saved else [last])
    assert ui.toasts == ['Saved as Queue 1' if saved else 'Could not save playlist']


@pytest.mark.parametrize('songs, refused', [(500, None), (501, 'too many'), (2, 'scanning'), (2, 'database')])
def test_save_queue_saves_all_of_the_queue_or_none(hold, recs, fw, ui, tmp_path, songs, refused):
    path = tmp_path / 'database.db'
    with sqlite3.connect(path) as db:
        db.execute(PLAYLIST)
    _, sqls = real_sqlite(fw, path)
    if refused == 'database':
        fw.mock('sqlite3_open', lambda *_: 14)  # SQLITE_CANTOPEN
    hold.card.files['/mnt/mmc/a.flac'] = b''
    hold.now_playing([recs(path='/mnt/mmc/a.flac', title='A')] * songs)
    hold.open_menu()
    claim(O['SCAN_THREAD']), claim(O['SCAN_DONE'])
    thread, done = (C.c_int.from_address(O[k]) for k in ('SCAN_THREAD', 'SCAN_DONE'))
    was = thread.value, done.value
    try:
        if refused == 'scanning':
            thread.value, done.value = 1, 0
        hold.pick('Save Queue as Playlist')
    finally:
        thread.value, done.value = was
    with sqlite3.connect(path) as db:
        assert db.execute('select count(*) from playlist').fetchone() == (0 if refused else 1 + songs,)
    said = {None: 'Saved as Queue 1', 'too many': 'Save up to 500 songs. Queue unchanged.'}.get(refused, 'Could not save playlist')
    assert ui.toasts == [said] and bool(sqls) != bool(refused)


def test_add_to_queue_appends_the_song(hold, recs, ui):
    songs = [song(recs, i) for i in range(3)]
    hold.now_playing(songs)
    hold.choose('Add to Queue')
    assert hold.deques[hold.queue] == songs + [songs[1]] and not ui.toasts


def test_play_next_puts_the_song_after_the_playing_one(hold, recs, ui):
    songs = [song(recs, i) for i in range(3)]
    hold.now_playing(songs, at=0, held=True)
    hold.choose('Play Next')
    want = [songs[0], songs[0], songs[1], songs[2]]
    assert [field(r, REC_PATH) for r in hold.deques[hold.queue]] == [field(r, REC_PATH) for r in want]


def test_a_queue_changed_under_the_menu_is_left_alone(hold, recs, ui):
    songs = [song(recs, i) for i in range(3)]
    hold.now_playing(songs)
    hold.open_menu()
    hold.deques[hold.queue].append(song(recs, 9))
    hold.pick('Add to Queue')
    assert ui.toasts == ['Queue unchanged'] and len(hold.deques[hold.queue]) == 4
    assert hold.dialog not in ui.stack and not ui.timers  # no blink: the menu closes at once


def test_a_playing_song_retagged_under_the_menu_leaves_the_queue_alone(hold, recs, ui, fw):
    songs = [song(recs, i) for i in range(3)]
    hold.now_playing(songs)
    hold.open_menu()
    queue_hash = fw.fn('queue_hash', C.c_uint, C.c_void_p)
    before = queue_hash(hold.queue)
    hold.deques[hold.queue][1] = recs(path=field(songs[1], REC_PATH), title='Another', album='Abbey Road', artist='The Beatles')
    assert queue_hash(hold.queue) == before  # the queue's hash reads no tags: only the playing record's own differs
    hold.pick('Add to Queue')
    assert ui.toasts == ['Queue unchanged'] and len(hold.deques[hold.queue]) == 3
    assert hold.dialog not in ui.stack and not ui.timers


# Play Next and Add to Queue that worked: the chosen row blinks, dark then lit, and the menu closes; no toast. The
# queue holds the song from the press.
@pytest.mark.parametrize('touch', [0, 1])  # a Centre pick, a tap's
@pytest.mark.parametrize('row', ('Play Next', 'Add to Queue'))
def test_a_queue_add_blinks_its_row_then_the_menu_closes(hold, recs, ui, st, fw, row, touch):
    hold.now_playing([song(recs, i) for i in range(3)], at=0, held=True)
    hold.open_menu()
    st('touch_mode').value = touch
    at = ui.kids(hold.view()).index(ui.find(hold.view(), row))
    ui.nodes[hold.view()].props['_ringnav_index'] = at  # the wheel's row, or a tap's (keep_selected)
    hold.pick(row)
    assert len(hold.deques[hold.queue]) == 4 and hold.dialog in ui.stack and st('touch_mode').value == 1  # dark
    [(_, _, ms)] = ui.timers.values()
    assert 250 <= 2 * ms <= 300
    assert ui.due('qm_lit') == [0] and hold.dialog in ui.stack and not st('touch_mode').value
    assert ui.nodes[hold.view()].props['_ringnav_index'] == at  # lit, the chosen row
    [(_, _, ms)] = ui.timers.values()
    assert 250 <= 2 * ms <= 300
    ui.due('qm_blinked')
    assert hold.dialog not in ui.stack and not ui.timers and not ui.toasts
    assert st('touch_mode').value == touch and not fw.fn('qm_blinking', C.c_int)()  # as before the press


def test_a_press_during_the_blink_is_dropped_and_return_ends_it(hold, recs, ui):
    hold.now_playing([song(recs, i) for i in range(3)], at=0, held=True)
    hold.open_menu()
    item = ui.find(hold.view(), 'Add to Queue')
    hold.pick('Add to Queue')
    ui.click(item)  # a second Centre or tap
    assert not ui.due('qm_run') and len(hold.deques[hold.queue]) == 4
    assert hold.dialog in ui.stack and ui.pending() == [ui.fn('queue_menu__qm_lit')]  # still blinking
    assert ui.key(hold.dialog, KEY_RETURN) == STOP and hold.dialog not in ui.stack
    assert not ui.timers and len(hold.deques[hold.queue]) == 4  # closed mid-blink: no timer, the song kept


@pytest.mark.parametrize('choice', ['Shuffle', 'Repeat', 'Group by: Album'])
def test_a_choice_left_with_return_is_not_the_next_holds(hold, recs, ui, choice):
    hold.now_playing([song(recs, i) for i in range(3)])
    hold.choose(choice)
    assert hold.menu() != PLAYING_ROWS
    ui.key(hold.dialog, KEY_RETURN)
    hold.hold()
    assert hold.menu() == PLAYING_ROWS and hold.title() == 'Song 1'


def test_an_album_lists_sorts_left_with_return_are_not_the_next_holds(hold, recs, ui):
    hold.songs_page('album_page', [recs(album=a, artist='The Beatles', kind=4, id_=i + 1) for i, a in enumerate(('Help!', 'Revolver'))],
                    sel=1, cls=O['CLASS_ALBUMS'])
    hold.open_menu()
    rows = hold.menu()
    hold.pick('Sort: Album')
    assert hold.title() == 'Sort'
    ui.key(hold.dialog, KEY_RETURN)
    hold.hold()
    assert hold.menu() == rows and hold.title() == 'Revolver'


def test_a_card_apps_options_left_with_return_are_not_now_playings(hold, recs, ui, fw):
    ui.window('addon_page')
    mn = fw.var('addon__mn', Mn)
    mn.n, mn.title, mn.text[0].value = 1, b'Song 2', b'Remove from Queue'
    fw.fn('qm_app', None)()
    assert hold.menu() == ['Remove from Queue']
    ui.key(hold.dialog, KEY_RETURN)
    hold.now_playing([song(recs, i) for i in range(3)])
    hold.hold()
    assert hold.menu() == PLAYING_ROWS and hold.title() == 'Song 1'


def test_hi_res_views_left_with_return_are_not_now_playings(hold, recs, ui):
    hires_button(hold)
    hold.hold()
    assert hold.menu() == ['Artists', 'Albums', 'All Songs']
    ui.key(hold.dialog, KEY_RETURN)
    hold.now_playing([song(recs, i) for i in range(3)])
    ui.press(at=0x2345678901)  # another press
    hold.hold()
    assert hold.menu() == PLAYING_ROWS


def test_a_wheel_tick_during_the_blink_is_dropped(hold, recs, ui, st, fw):
    hold.now_playing([song(recs, i) for i in range(3)], at=0, held=True)
    hold.open_menu()
    at = ui.kids(hold.view()).index(ui.find(hold.view(), 'Add to Queue'))
    ui.nodes[hold.view()].props['_ringnav_index'] = at
    hold.pick('Add to Queue')
    event = C.create_string_buffer(0x40)
    struct.pack_into('<i', event, EVENT_KEY, KEY_NEXT)
    for name in ('ringnav_keydown', 'ringnav'):
        assert fw.fn(name, C.c_int, C.c_void_p, C.c_void_p)(None, event) == STOP
    assert not fw.calls('stock_keydown_trampoline') and not fw.calls('stock_keyup_trampoline')
    assert ui.nodes[hold.view()].props['_ringnav_index'] == at and st('touch_mode').value == 1  # still dark
    ui.nodes[hold.view()].props['_ringnav_index'] = at + 1  # moved anyway: the lit half is the chosen row's
    ui.due('qm_lit')
    assert ui.nodes[hold.view()].props['_ringnav_index'] == at
    ui.due('qm_blinked')
    assert not fw.fn('qm_blinking', C.c_int)()
    fw.fn('ringnav_keydown', C.c_int, C.c_void_p, C.c_void_p)(None, event)
    assert len(fw.calls('stock_keydown_trampoline')) == 1  # the menu gone: the wheel's own again


@pytest.mark.parametrize('key', [KEY_PLAY, KEY_FWD_BTN])
def test_other_keys_go_on_through_the_blink(hold, recs, ui, fw, key):
    """Play/Pause and the side buttons: the blink owns only the wheel and Centre; their press and release reach stock's
    filter, so none is left latched."""
    hold.now_playing([song(recs, i) for i in range(3)], at=0, held=True)
    hold.choose('Add to Queue')
    assert fw.fn('qm_blinking', C.c_int)()
    event = C.create_string_buffer(0x40)
    struct.pack_into('<i', event, EVENT_KEY, key)
    fw.fn('ringnav_keydown', C.c_int, C.c_void_p, C.c_void_p)(None, event)
    fw.fn('ringnav', C.c_int, C.c_void_p, C.c_void_p)(None, event)
    assert len(fw.calls('stock_keydown_trampoline')) == 1 and len(fw.calls('stock_keyup_trampoline')) == 1


@pytest.mark.parametrize('touch', [0, 1])
def test_the_menu_gone_mid_blink_shows_the_selection_as_before(hold, recs, ui, st, touch):
    hold.now_playing([song(recs, i) for i in range(3)], at=0, held=True)
    hold.open_menu()
    st('touch_mode').value = touch  # a tap opened it, or a button
    hold.pick('Add to Queue')
    assert st('touch_mode').value == 1
    ui.close(hold.dialog)  # not Return: Hold Return's way home, or stock's
    assert st('touch_mode').value == touch and not ui.timers and hold.dialog not in ui.stack


def cover_flow(fw, ui, screen):
    """Cover Flow's page, on its covers (its first cover at the centre) or an album's tracks."""
    cf = fw.var('cf', Cf)
    cf.page = ui.window('coverflow_page')
    cf.screen, cf.timer, cf.scoped = screen, 0, 0
    return cf


# The rows read from the page under the menu: it stays on top through the blink (#home review).
@pytest.mark.parametrize('row', ('Play Next', 'Add to Queue'))
@pytest.mark.parametrize('where', ('mostplayed', 'longsongs', 'coverflow'))
def test_a_queue_add_from_a_page_of_its_own_tracks(hold, recs, ui, st, fw, row, where):
    hold.now_playing([song(recs, i) for i in range(4, 7)], at=0, held=True)
    ui.stack.remove(hold.page)
    q = len(hold.deques[hold.queue])
    songs = [song(recs, i) for i in range(3)]
    tracks = hold.deques.new(songs)
    if where == 'coverflow':
        cf = cover_flow(fw, ui, 2)  # TRACKS
        ui.stack.remove(cf.page)
    hold.songs_page(f'{where}_page', songs, sel=1, showlist=False, cls=0xf003)
    if where == 'coverflow':
        cf.page, cf.tracks, cf.albums, cf.album = hold.page, tracks, hold.deques.new([recs(kind=4, album='Abbey Road')]), 0
    else:
        st('mp_page' if where == 'mostplayed' else 'rt_page', C.c_void_p).value = hold.page
        st('mp_list' if where == 'mostplayed' else 'rt_list', C.c_void_p).value = tracks
    hold.choose(row)
    assert not ui.toasts and len(hold.deques[hold.queue]) == q + 1 and hold.dialog in ui.stack


def test_a_cover_s_menu_reads_its_cover_through_the_blink(hold, recs, ui, fw):
    album = recs(path='/mnt/mmc/Music/a', album='Abbey Road', artist='The Beatles', kind=4)
    cf = cover_flow(fw, ui, 1)  # COVERS
    slide = C.create_string_buffer(0x100)
    cf.slide, cf.albums = C.addressof(slide), hold.deques.new([album])
    hold.open_menu()
    assert 'Random Album' not in ui.rows(hold.view())
    assert hold.dialog in ui.stack and fw.fn('qm_record', C.c_void_p)() == album  # the menu on top: the cover still


LIBRARY_SORTS = ['Album', 'Artist', 'Year', 'Recently Added', 'Most Played', 'Random']


def on_a_cover(hold, recs, ui, fw, scoped=0, centre=1):
    """Cover Flow on two covers, its hold menu open. An artist or Ratings has one extra card."""
    albums = [recs(path=f'/mnt/mmc/Music/{a}', album=a, artist='The Beatles', kind=4, id_=i + 7) for i, a in enumerate('ab')]
    cf = cover_flow(fw, ui, 1)  # COVERS
    cf.scoped = scoped
    cf.slide, cf.albums = ui.child(cf.page, 'slide_menu'), hold.deques.new(albums)
    for _ in range(len(albums) + bool(scoped)):
        ui.child(cf.slide, 'image')
    C.c_int.from_address(cf.slide + O['SLIDE_INDEX']).value = centre
    hold.hold()
    return cf, hold.menu()


@pytest.mark.parametrize('scoped, centre', [(0, 0), (0, 1), (1, 1), (2, 0)])
def test_random_album_moves_only_the_cover(hold, recs, ui, fw, scoped, centre):
    hold.now_playing([song(recs, i) for i in range(3)])
    fw.mock('slide_menu_item_width', lambda *_: 110)
    cf, rows = on_a_cover(hold, recs, ui, fw, scoped, centre)
    assert 'Random Album' in rows
    albums, queue, files = list(hold.deques[cf.albums]), list(hold.deques[hold.queue]), hold.card.files.copy()
    hold.pick('Random Album')
    assert ui.top() == cf.page and not ui.toasts
    assert [(a[0], a[1]) for _, a in fw.calls('slide_menu_set_value')] == [(cf.slide, 1 - centre)]
    assert hold.deques[cf.albums] == albums and hold.card.files == files and not cf.resort
    assert hold.deques[hold.queue] == queue and hold.mcl.pos == 1 and not fw.calls('mclLoadPlayList')


def test_random_album_ignores_a_cover_that_changed_under_the_menu(hold, recs, ui, fw):
    cf, _ = on_a_cover(hold, recs, ui, fw)
    C.c_int.from_address(cf.slide + O['SLIDE_INDEX']).value = 0
    hold.pick('Random Album')
    assert ui.top() == cf.page and not fw.calls('slide_menu_set_value')


@pytest.mark.parametrize('saved, word', [(6, 'Year'), (4, 'Random')])  # Random: the last order listed
def test_a_cover_s_sort_lists_the_library_s_orders_and_saves_the_one_picked(hold, recs, ui, fw, saved, word):
    hold.card.files['/mnt/data/ringnav-coversort'] = saved.to_bytes(4, 'little')
    cf, rows = on_a_cover(hold, recs, ui, fw)
    assert rows[-1] == f'Sort: {word}'
    hold.pick(f'Sort: {word}')
    assert hold.title() == 'Sort' and ui.rows(hold.view()) == LIBRARY_SORTS and ticked_rows(ui, hold.view()) == [word]
    hold.pick('Most Played')
    assert hold.dialog not in ui.stack and not ui.toasts
    assert hold.card.files['/mnt/data/ringnav-coversort'] == (3).to_bytes(4, 'little')
    assert (cf.sort, cf.held_id) == (3, 8) and ui.pending() == [ui.fn('coverflow__resorted')]  # the held cover's id


def test_a_cover_s_sort_picked_after_the_cover_changed_saves_nothing(hold, recs, ui, fw):
    cf, _ = on_a_cover(hold, recs, ui, fw)
    hold.pick('Sort: Album')
    C.c_int.from_address(cf.slide + O['SLIDE_INDEX']).value = 0  # the covers moved under the orders
    hold.pick('Artist')
    assert hold.dialog not in ui.stack and not ui.toasts and not ui.pending()
    assert '/mnt/data/ringnav-coversort' not in hold.card.files and not cf.resort and not cf.held_id


def test_the_rated_albums_covers_have_their_own_sorts(hold, recs, ui, fw):
    hold.card.files['/mnt/data/ringnav-coversort'] = (6).to_bytes(4, 'little')
    fw.var('cf', Cf).sort = 5  # Rating
    cf, rows = on_a_cover(hold, recs, ui, fw, scoped=2)
    assert rows[-1] == 'Sort: Rating'
    hold.pick('Sort: Rating')
    assert ui.rows(hold.view()) == ['Rating', 'Album', 'Artist', 'Year', 'Most Played']
    hold.pick('Album')
    assert hold.card.files['/mnt/data/ringnav-ratedsort'] == bytes(4)
    assert hold.card.files['/mnt/data/ringnav-coversort'] == (6).to_bytes(4, 'little')  # the library's stays


def test_an_artist_s_covers_have_no_sort(hold, recs, ui, fw):
    _, rows = on_a_cover(hold, recs, ui, fw, scoped=1)
    assert not [r for r in rows if r.startswith('Sort')]


@pytest.mark.parametrize('text, word', [(b'Sort: Year', b'Year'), (b'Ordre : Album', b'Album'), (b'Par album', b'Par album')])
def test_a_choice_is_its_sort_text_past_the_colon(fw, text, word):
    assert fw.fn('after_colon', C.c_char_p, C.c_char_p)(text) == word


def test_a_playlist_cover_s_hold_under_classic_adds_new_select_and_import_playlists(hold, classic, ui, fw):
    """Classic's Playlists page has no toolbar: its covers' menu offers the list's own three rows."""
    p = classic()
    cf = cover_flow(fw, ui, 1)  # COVERS
    slide = C.create_string_buffer(0x100)
    cf.slide, cf.albums, cf.scoped = C.addressof(slide), p.deques.new([p.headers[1]]), PLAYLISTS  # Road Trip's cover
    hold.hold()
    assert hold.menu() == ['Play Next', 'Add to Queue', 'Shuffle', 'Repair Playlist', 'More…', 'New Playlist',
                           'Select Playlists…', 'Import Playlists']


def test_a_playlist_cover_s_hold_under_a_toolbar_adds_new_playlist_and_import_playlists(hold, ui, fw, st, recs,
                                                                                         stock_globals):
    """Minimal's and Modern's Playlists page imports from its Import tile, which the covers hide: their menu offers it."""
    use_set(st, MINIMAL)
    p = Playlists(fw, ui, recs)
    cf = cover_flow(fw, ui, 1)  # COVERS
    slide = C.create_string_buffer(0x100)
    cf.slide, cf.albums, cf.scoped = C.addressof(slide), p.deques.new([p.headers[1]]), PLAYLISTS  # Road Trip's cover
    hold.hold()
    assert hold.menu() == ['Play Next', 'Add to Queue', 'Shuffle', 'Repair Playlist', 'More…', 'New Playlist',
                           'Import Playlists']


def test_go_to_folder_opens_the_songs_folder(hold, recs, ui, st):
    hold.now_playing([song(recs, i) for i in range(3)])
    hold.folders.add('/mnt/mmc/Music')
    seen = []
    ui.routes['folder_page'] = lambda ctx: seen.append((st('go_layer').value, C.string_at(C.addressof(st('go_folder', C.c_char)))))
    hold.choose('Go to Folder')
    assert seen == [(3, b'/mnt/mmc/Music')] and st('go_layer').value == 0  # never left for a later visit


def test_a_folder_gone_since_says_so(hold, recs, ui):
    hold.now_playing([song(recs, i) for i in range(3)])
    hold.folders.add('/mnt/mmc/Music')
    hold.open_menu()
    hold.folders.clear()
    hold.pick('Go to Folder')
    assert ui.toasts == ['Folder not found'] and 'folder_page' not in ui.went


def test_go_to_album_from_the_menu(hold, recs, ui):
    hold.now_playing([song(recs, i) for i in range(3)])
    hold.choose('Go to Album')
    assert ui.went[-1] == 'playerjumpinfo_page'
    assert C.string_at(C.addressof(classinfo(hold.fw)) + 0xd) == b'Abbey Road'


@pytest.mark.parametrize('row, kind, name', [('Go to Album', b'album', b'Abbey Road'), ('Go to Artist', b'artist', b'The Beatles')])
def test_go_to_on_a_card_apps_song_opens_the_apps_page(hold, recs, ui, fw, row, kind, name):
    from test_addon import Ap, Pg
    hold.now_playing([recs(path='/mnt/mmc/.foo/a.flac', title='A', album='Abbey Road', artist='The Beatles')] * 2)
    ap = fw.var('addon__ap', Ap)
    ap.n, a = 1, ap.a[0]
    a.id, a.name, a.bin, a.pid, a.launched, a.present = b'foo', b'Foo', b'/mnt/mmc/.foo/q2-foo', b'/tmp/q2-foo', 1, 1
    hold.card.files.update({'/mnt/mmc/.foo/q2app': b'name=Foo\ngoto=1\n', '/mnt/mmc/.foo/q2-foo': b'', '/tmp/q2-foo': b'1'})
    hold.choose(row)
    pg = fw.var('addon__pg', Pg)
    assert ui.nodes[ui.top()].name == 'addon_page' and ui.went == ['dialog/sortselect_dialog']  # the menu alone, no page of stock's
    assert pg.lv[0].op == b'goto' and pg.lv[0].args == b'\t' + kind + b'\t/mnt/mmc/.foo/a.flac' and pg.lv[0].title == name


def test_more_clicks_now_playings_own_more(hold, recs, ui, st):
    hold.now_playing([song(recs, i) for i in range(3)])
    st('np_win', C.c_void_p).value = hold.page
    more = ui.child(hold.page, 'image')
    ui.nodes[more].name = 'img_more'
    hold.choose('More…')
    assert ui.dispatched == [(more, EVT_CLICK)]


@pytest.mark.parametrize('change', ['none', 'song', 'page', 'receiver', 'stream'])
def test_song_options_replaces_more_with_the_playing_songs_menu(hold, recs, ui, st, fw, mcl, change):
    hold.now_playing([song(recs, i) for i in range(3)])
    st('np_win', C.c_void_p).value = hold.page
    ui.nodes[ui.child(hold.page, 'image')].name = 'img_more'
    more = ui.window('playermore_page')
    view = ui.child(more, 'scroll_view')
    fw.fn('qm_more_row', None, C.c_void_p, C.c_void_p, C.c_int)(more, view, 0)
    button = ui.kid(ui.find(view, 'Song Options'), 0)
    ui.press(0x99)  # no Play/Pause press to consume
    if change == 'stream':
        mcl.type = 0x2000  # already at the tap: no local queue to have a menu of
    ui.click(button)
    ui.click(button)
    assert ui.top() == more and ui.pending() == [ui.fn('qm_open')] * (change != 'stream')
    if change == 'song':
        mcl.pos = 0
    if change == 'page':
        ui.window('other_page')
    if change == 'receiver':
        fw.mock('airplayGetFlag', lambda *_: 2)
    if change != 'none':
        assert hold.menu() is None and not ui.closed
        return
    assert hold.menu() == PLAYING_ROWS + ['More…'] and hold.title() == 'Song 1'
    assert ui.closed == [more] and not st('qm_press', C.c_ulonglong).value
    ui.key(hold.dialog, KEY_RETURN)
    assert ui.stack == [hold.page]


def test_more_opens_the_apps_page_while_its_queue_plays(hold, recs, ui, st):
    # addon.c addon_more: an app's q2app said more=, and the queue playing is the one its .play started.
    from test_addon import Ap
    from test_addon_page import Qa
    hold.now_playing([song(recs, i) for i in range(3)])
    st('np_win', C.c_void_p).value = hold.page
    ui.nodes[ui.child(hold.page, 'image')].name = 'img_more'
    ap = hold.fw.var('addon__ap', Ap)
    ap.n, a = 1, ap.a[0]
    a.id, a.name, a.more, a.bin, a.pid, a.launched = b'foo', b'Foo', b'playlists', b'/mnt/mmc/.foo/q2-foo', b'/tmp/q2-foo', 1
    hold.card.files.update({'/mnt/mmc/.foo/q2-foo': b'', '/tmp/q2-foo': b'1'})
    qa = hold.fw.var('addon__qa', Qa)
    qa.app, qa.loads = C.addressof(a), hold.fw.var('playback_loads', C.c_uint).value
    hold.choose('More…')
    assert ui.dispatched == [] and ui.nodes[ui.top()].name == 'addon_page'


@pytest.mark.parametrize('shuffle, first', [(0, 'Play Next'), (3, 'Next Album'), (4, 'Next Album')])
def test_rate_is_in_the_playing_songs_menu_once_whatever_the_shuffle(hold, recs, ui, st, fw, shuffle, first):
    hold.now_playing([song(recs, i, album=a) for i, a in enumerate(('A', 'A', 'B'))])
    st('rate_win', C.c_void_p).value = hold.page
    advanced(fw, 0, shuffle)
    hold.hold()
    rows = hold.menu()
    assert rows[0] == first and rows.count('Rate') == 1
    if shuffle:
        assert rows[:3] == ['Next Album', 'Previous Album', 'Rate']


def test_now_playings_rate_opens_the_picker_over_it(hold, recs, ui, st, rates):
    hold.now_playing([song(recs, i) for i in range(3)])
    st('rate_win', C.c_void_p).value = hold.page
    hold.choose('Rate')
    assert st('rate_on', C.c_void_p).value == hold.page and rates('rate_album', C.c_uint).value == 0


def advanced(fw, kind, value):
    """Playback's own Shuffle, Repeat or Group by, as its menu sets them."""
    return fw.fn('playback_set', C.c_int, C.c_int, C.c_int)(kind, value)


def test_shuffle_albums_puts_skipping_the_album_first(hold, recs, ui, fw):
    hold.now_playing([song(recs, i, album=a) for i, a in enumerate(('A', 'A', 'B'))])
    assert advanced(fw, 0, 3)
    hold.hold()
    assert hold.menu()[:2] == ['Next Album', 'Previous Album']


@pytest.mark.parametrize('by_folder, group, first', [(0, 'Album', 1), (1, 'Folder', 2)])
def test_the_first_two_rows_play_the_next_album_or_folder_and_the_one_before(hold, recs, ui, fw, mcl, by_folder, group,
                                                                             first):
    """Group by says what Shuffle: Albums keeps together, so what these rows name and skip. The queue has two of each:
    albums P and Q, both with a song in the folders X and Y."""
    hold.now_playing([recs(path=f'/mnt/mmc/Music/{folder}/{album}.flac', title=album, album=album, artist='A',
                           album_artist='A', track=track) for track, folder in enumerate('XY', 1) for album in 'PQ'], at=0)
    assert advanced(fw, 2, by_folder) and advanced(fw, 0, 3)
    hold.hold()
    rows = hold.menu()
    assert rows[:2] + rows[-1:] == [f'Next {group}', f'Previous {group}', f'Group by: {group}']
    hold.pick(rows[0])
    assert mcl.pos == first
    hold.choose(rows[1])
    assert mcl.pos == 0 and ui.toasts == []


def test_a_skip_with_no_other_album_says_so(hold, recs, ui, fw):
    hold.now_playing([song(recs, i) for i in range(3)])
    advanced(fw, 0, 3)
    hold.choose('Next Album')
    assert ui.toasts == ['No other group']


def test_view_queue_under_advanced_shuffle_is_up_next(hold, recs, ui, fw):
    hold.now_playing([song(recs, i) for i in range(3)])
    advanced(fw, 0, 1)
    hold.choose('View Queue')
    assert ui.nodes[ui.top()].name == 'upnext_page' and 'playerqueue_page' not in ui.went


def up_next_rows(ui):
    """Up Next's rows, its page the top window: each a track's title over its artist."""
    lv, = [k for k in ui.kids(ui.top()) if ui.nodes[k].kind == 'list_view']
    return ui.rows(ui.kids(lv)[0])


@pytest.mark.parametrize('seed', [1, 0x9e3779b9, 0x2545f491])  # whatever order the shuffle draws
def test_a_play_next_stocks_shuffle_holds_goes_first_in_up_next(hold, recs, ui, fw, mcl, seed):
    hold.now_playing([song(recs, i) for i in range(8)], at=0, held=True)
    mcl.mode = 2  # stock's Shuffle
    fw.var('playback__rng', C.c_uint).value = seed
    hold.choose('Play Next')  # Song 0, playing, once more after itself
    ui.due('qm_lit'), ui.due('qm_blinked')  # the row's blink, then the menu closes
    hold.choose('View Queue')
    assert ui.nodes[ui.top()].name == 'upnext_page' and up_next_rows(ui) == ['\u25b6 Song 0', 'Song 0']  # playing, then next
    assert fw.fn('playback_stock_shuffle', C.c_int)() == 1
    assert fw.fn('shuffle_forced', C.c_int)() == 1  # still queued for the actual Next


SHUFFLE = ['Off', 'All Songs', 'Songs in Album', 'Albums', 'Albums and Songs']  # stock's play modes, in its order
REPEAT = ['Play One Song', 'Play One Album', 'Play All', 'Repeat Song', 'Repeat Album', 'Repeat All']


def ticked_rows(ui, view):
    return [ui.label(item) for item in ui.kids(view) if any(ui.nodes[k].image == 'select' for k in ui.kids(item))]


@pytest.mark.parametrize('caption, title, rows, ticked', [
    ('Shuffle', 'Shuffle', SHUFFLE, 'Off'),
    ('Repeat', 'Repeat', REPEAT, 'Play All'),
    ('Group by: Album', 'Group by', ['Album', 'Folder'], 'Album'),
])
def test_a_play_mode_row_opens_its_choices_on_the_current_one(hold, recs, ui, caption, title, rows, ticked):
    hold.now_playing([song(recs, i) for i in range(3)])
    hold.choose(caption)
    assert hold.title() == title and ui.rows(hold.view()) == rows
    assert ticked_rows(ui, hold.view()) == [ticked] and ui.nodes[hold.view()].props['_ringnav_index'] == rows.index(ticked)


def test_a_choice_picked_is_played_and_ticked_next_time(hold, recs, ui, fw):
    hold.now_playing([song(recs, i) for i in range(3)])
    hold.choose('Repeat')
    hold.pick('Repeat All')  # from Play All
    assert hold.dialog not in ui.stack and not ui.toasts
    assert fw.fn('playback_option', C.c_int, C.c_int)(1) == REPEAT.index('Repeat All')
    hold.hold()
    assert hold.menu() == PLAYING_ROWS  # the next hold is the menu again, not the choice
    hold.pick('Repeat')
    assert ticked_rows(ui, hold.view()) == ['Repeat All']


def test_a_choice_playback_refuses_says_the_queue_is_unchanged(hold, recs, ui, fw, qm):
    hold.now_playing([song(recs, 0)] * 65537)  # one past QUEUE_LIMIT: advanced play takes none of it
    hold.choose('Shuffle')
    hold.pick('All Songs')
    assert ui.toasts == ['Queue unchanged'] and fw.fn('playback_option', C.c_int, C.c_int)(0) == 0
    assert not qm('qm_choice').value and hold.dialog not in ui.stack  # it reached playback: a stale record keeps the choice


class Mn(C.Structure):
    """addon.c's options (mn): the rows an action's reply gave, for the hold menu."""
    _fields_ = [('n', C.c_int), ('row', C.c_int), ('title', C.c_char * 128), ('text', (C.c_char * 64) * 6),
                ('op', (C.c_char * 16) * 6), ('ctx', (C.c_char * 160) * 6)]


def test_a_card_app_s_options_are_the_menu_s_rows_under_its_row_s_title_and_a_pick_closes_it(hold, ui, fw):
    """qm_app: the dialog as a choice's, with no record and no row ticked; the pick is addon.c's (addon_menu_pick,
    which sends nothing here: no app's page is open)."""
    ui.window('addon_page')
    mn = fw.var('addon__mn', Mn)
    mn.n, mn.title = 2, b'Song 2'
    mn.text[0].value, mn.text[1].value = b'Play Next', b'Remove from Queue'
    fw.fn('qm_app', None)()
    assert hold.menu() == ['Play Next', 'Remove from Queue'] and hold.title() == 'Song 2'
    assert ticked_rows(ui, hold.view()) == [] and ui.nodes[hold.view()].props['_ringnav_index'] == 0
    hold.pick('Remove from Queue')
    assert hold.dialog not in ui.stack and not ui.toasts


def test_a_card_app_s_options_do_not_take_over_a_hold_menu_opening_or_open(hold, recs, ui):
    hold.now_playing([song(recs, i) for i in range(3)])
    options = hold.fw.fn('qm_app', None)
    hold.hold()
    options()  # the menu's timer pending
    assert ui.pending() == [ui.fn('qm_open')] and hold.menu() == PLAYING_ROWS
    options()  # the menu up
    assert ui.fn('qm_open') not in ui.pending()


def test_classic_draws_the_menu_as_the_flip_panel_centred_under_the_bar(fw, ui, st, recs, mcl):
    geometry = use_set(st, CLASSIC)
    hold = Hold(fw, ui, st, recs, mcl).now_playing([song(recs, i) for i in range(3)])
    hold.hold()
    rows = hold.menu()
    nav, lv = ui.lookup(hold.dialog, 'view_navbar', 1), ui.lookup(hold.dialog, 'list_view', 1)
    nx, ny, nw, nh = ui.nodes[nav].rect()
    lx, ly, lw, lh = ui.nodes[lv].rect()
    row = THEMES[st('theme').value]['page_row']
    assert (lx, ly, lw) == (nx, ny + nh, nw) and lh == min(len(rows), 6) * row  # past six rows it scrolls
    assert abs((ny - geometry.bar) - (320 - ly - lh)) <= 1  # as much clear above as below
    assert not ui.nodes[ui.lookup(nav, 'img_return', 1)].visible
    assert all(ui.nodes[item].rect()[3] == row for item in ui.kids(hold.view()))


def test_classic_draws_a_choice_as_the_panel_too(fw, ui, st, recs, mcl):
    use_set(st, CLASSIC)
    hold = Hold(fw, ui, st, recs, mcl).now_playing([song(recs, i) for i in range(3)])
    hold.choose('Group by: Album')
    lv = ui.lookup(hold.dialog, 'list_view', 1)
    assert ui.nodes[lv].rect()[3] == 2 * THEMES[st('theme').value]['page_row']


def test_add_to_playlist_opens_the_picker_guarded_by_the_menus_record(hold, recs, ui, st, fw):
    hold.now_playing([song(recs, i) for i in range(3)])
    picker = []
    ui.routes['localmusic/playlist_page'] = lambda ctx: picker.append(ctx) or ui.window('playlist_page')
    hold.choose('Add to Playlist')
    assert picker == [0x20000 | 0xf001] and st('qm_playlist', C.c_void_p).value == ui.top()
    assert ui.handlers(ui.top(), EVT_DESTROY) == [ui.fn('qm_playlist_gone')]
    assert hold.hold() == 0 and not ui.timers  # no menu over the picker: stock's hold
    ui.close(ui.top())
    assert not st('qm_playlist', C.c_void_p).value


def test_the_pickers_rows_are_rebound_to_the_guard_after_each_rebuild(fw, ui, st, recs, mcl, stock_globals):
    use_set(st, CLASSIC)
    p = Playlists(fw, ui, recs, add=1)
    st('qm_playlist', C.c_void_p).value = p.win
    p.ring(p.win)
    assert all(ui.handlers(p.playlist(i), EVT_CLICK) == [ui.fn('qm_playlist_pick')] for i in range(3))


@in_fork
def test_a_pick_in_the_guarded_picker_adds_the_menus_song(hold, recs, ui, st, fw):
    hold.now_playing([song(recs, i) for i in range(3)])
    ui.routes['localmusic/playlist_page'] = lambda ctx: ui.window('playlist_page')
    hold.choose('Add to Playlist')
    row = ui.child(ui.top(), 'button')
    ui.bind(row, EVT_CLICK, ui.fn('qm_playlist_pick'), row)
    log = stock_handler(PLAYLIST_PICK, 0)
    ui.click(row, 200)
    assert log[0] == row and log[2] == 200 and [a[0] for _, a in fw.calls('batch_set_selectitem')][-1] == 1


@in_fork
@pytest.mark.parametrize('look, at', [(CLASSIC, 0), (MINIMAL, 340)])
def test_a_tap_where_classics_picker_shows_no_dots_picks_the_playlist(fw, ui, st, recs, mcl, look, at):
    """Stock's pick opens the playlist's More page for a tap on its row's three dots, by the tap's place."""
    use_set(st, look)
    menu = Hold(fw, ui, st, recs, mcl).now_playing([song(recs, i) for i in range(3)])
    ui.routes['localmusic/playlist_page'] = lambda ctx: ui.window('playlist_page')
    menu.choose('Add to Playlist')
    row = ui.child(ui.top(), 'button')
    ui.bind(row, EVT_CLICK, ui.fn('qm_playlist_pick'), row)
    log = stock_handler(PLAYLIST_PICK, 0)
    ui.click(row, 340)
    assert (log[0], log[2]) == (row, at)


@in_fork
def test_a_pick_after_the_queue_changed_adds_nothing(hold, recs, ui, st, fw):
    hold.now_playing([song(recs, i) for i in range(3)])
    ui.routes['localmusic/playlist_page'] = lambda ctx: ui.window('playlist_page')
    hold.choose('Add to Playlist')
    row = ui.child(ui.top(), 'button')
    ui.bind(row, EVT_CLICK, ui.fn('qm_playlist_pick'), row)
    log = stock_handler(PLAYLIST_PICK, 0)
    hold.mcl.pos = 2
    assert ui.click(row) == 0 and ui.toasts == ['Queue unchanged'] and log[0] == 0


@pytest.mark.parametrize('kinds, marked, alone', [((4, 8, 8), {2}, True), ((8, 8), {0, 1}, False), ((4, 8), {0}, False),
                                                  ((8, 8), set(), False)])
def test_one_marked_song_is_added_at_once_and_more_on_stocks_thread(fw, recs, kinds, marked, alone):
    """ringnav_playlist_add stands where stock's row click called tk_thread_create(add, arg) (tools/build.py
    PLAYLIST_ADD_THREAD). One marked song (a record of type 8) is added there and then: stock's add has run, once, with
    its argument, and no thread comes back for tk_thread_start. Two marks, an album or none get stock's thread, made
    with stock's arguments, and the add is left to it."""
    fw.var('fw_ctx_p_deque_showlist', C.c_uint).value = Deques(fw).new([recs(kind=k) for k in kinds])
    fw.mock('batch_get_selectitem', lambda i, *_: int(C.c_int(i).value in marked))
    fw.mock('tk_thread_create', lambda *_: 0x7ead)
    ran = []
    entry = C.CFUNCTYPE(C.c_void_p, C.c_void_p)(lambda arg: ran.append(arg))
    add = C.cast(entry, C.c_void_p).value
    got = fw.fn('ringnav_playlist_add', C.c_void_p, C.c_void_p, C.c_void_p)(add, 0x5678)
    made = [a[:2] for _, a in fw.calls('tk_thread_create')]
    assert (ran, made, got) == (([0x5678], [], None) if alone else ([], [(add, 0x5678)], 0x7ead))


# Add to Playlist's own add (pl_add_songs): a cover, an album, a group or a folder row.
def picker(hold, recs, ui, fw, playlists=2):
    """Add to Playlist's picker as stock builds it in add mode: a button a playlist, bound to stock's pick and named
    by its index in p_deque_playlist. Its rows, there once it opens, and the playlists' records."""
    headers = [recs(name=f'List {i}', id_=i + 1, disc=i + 1) for i in range(playlists)]
    fw.var('fw_ctx_p_deque_playlist', C.c_uint).value = hold.deques.new(headers)
    rows = []

    def open_(ctx):
        win = ui.window('playlist_page')
        nav = ui.child(win, 'view')
        ui.nodes[nav].name = 'view_navbar'
        title = ui.child(nav, 'hscroll_label')
        ui.nodes[title].name, ui.nodes[title].text = 'scrlabel_title', 'local_playlist'  # stock's tr_text (0x4b503c)
        for i in range(playlists):
            rows.append(ui.child(win, 'button'))
            ui.nodes[rows[-1]].name = str(i)
            ui.bind(rows[-1], EVT_CLICK, PLAYLIST_PICK, rows[-1])
    ui.routes['localmusic/playlist_page'] = open_
    return rows, headers


def answers(hold, fw, query, songs):
    """Stock's library query answering songs into the staging deque, as its getMusicBy... do."""
    fw.mock(query, lambda *_: hold.deques[fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value].extend(songs) or 0)


def selections(fw):
    """Stock's batch selection as the calls left it: (size, the indices set) a batch_init_selectrecord."""
    made: list[tuple[int, list[int]]] = []
    for name, args in fw.calls():
        if name == 'batch_init_selectrecord':
            made.append((C.c_int(args[0]).value, []))
        elif name == 'batch_set_selectitem':
            made[-1][1].append(C.c_int(args[0]).value)  # one before any record was sized has no record at all
    return made


class Lists:
    """The playlist table under the menu's own add: batch_add_file writing its list's one song unless the playlist has
    it (stock's copy check), checkPlayListExist, and the count pl_add_songs reads before and after on a connection of
    its own (library_count). full: stock's insert fails, without a word, as it does; unread: the count can't be had;
    gone: the songs' files that aren't there, None every one (the card away). calls: (class, the song, cd_num) an
    add; during runs inside one. The clock moves a millisecond a read and cost more a song added."""
    def __init__(self, hold, fw):
        self.hold, self.fw, self.rows, self.calls = hold, fw, [], []
        self.full = self.unread = False
        self.during, self.gone, self.now, self.cost = None, set(), 0, 0
        fw.mock('fw_access', lambda path, *_: -1 if self.gone is None or cstr(path) in self.gone else 0)
        fw.mock('batch_add_file', self.add)
        fw.mock('_create_vector', lambda *_: 0x7e)  # the one private selection (pl_add_one)
        fw.mock('time_now_ms', self.clock)
        fw.mock('checkPlayListExist', lambda r, dest, *_: (C.c_int(dest).value, field(r, REC_PATH)) in self.rows)
        fw.mock('sqlite3_open', lambda path, db, *_: setattr(C.c_void_p.from_address(db), 'value', 0x5d))
        fw.mock('sqlite3_exec', self.exec)

    def clock(self, *_):
        self.now += 1
        return self.now

    def add(self, cls, into, songs, select, dest, *_):
        records, dest = list(self.hold.deques[songs]), C.c_int(dest).value
        assert into == 0xf00b and select == 0x7e and len(records) == 1
        self.calls += [(cls, r, dest) for r in records]
        self.now += self.cost * len(records)
        if self.during:
            self.during()
        for r in records:
            if not self.full and (dest, field(r, REC_PATH)) not in self.rows:
                self.rows.append((dest, field(r, REC_PATH)))
        return 1

    def exec(self, db, sql, callback, ctx, *_):
        m = re.fullmatch(r'select count\(\*\) from playlist where id>100 and cd_num=(\d+)', cstr(sql))
        if not m:
            return 0  # the connection's pragmas
        if self.unread:
            return 1
        row = (C.c_char_p * 1)(b'%d' % sum(dest == int(m[1]) for dest, _ in self.rows))
        C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_int, C.POINTER(C.c_char_p), C.c_void_p)(callback)(ctx, 1, row, None)
        return 0

    def paths(self, dest):
        return [p for d, p in self.rows if d == dest]


def passes(ui, most=600):
    """The add's timer run to its end, a pass a turn of the UI's loop: how many it took. An add that never ends fails
    here, at once."""
    for n in range(most):
        if not ui.due('pl_add_pass'):
            return n
    raise AssertionError('the add never ends')


def pick(ui, row):
    """A playlist's row picked in the picker, and the add it starts run to its end: the passes it took."""
    assert ui.click(row) == 0
    return passes(ui)


def adding(ui):
    """The add's pass as it waits its turn: the gap it asked for, None with no add under way."""
    waits = [ms for fn, _, ms in ui.timers.values() if fn == ui.fn('pl_add_pass')]
    assert len(waits) < 2
    return waits[0] if waits else None


def title(ui, row):
    """The picker's title, as its navbar's label has it: (the text, whether stock's own, set by its key)."""
    label = ui.nodes[ui.lookup(ui.nodes[row].parent, 'scrlabel_title', 1)]
    return label.text, bool(getattr(label, 'tr', False))


def held_cover(hold, recs, ui, fw, songs):
    """Cover Flow's covers with a cover held, its album's songs getMusicByAlbum's answer; the menu up."""
    album = recs(path='/mnt/mmc/Music/a', album='Abbey Road', artist='The Beatles', kind=4, id_=1)
    cf = cover_flow(fw, ui, 1)  # COVERS
    hold.slide = C.create_string_buffer(0x100)
    cf.slide, cf.albums = C.addressof(hold.slide), hold.deques.new([album])
    answers(hold, fw, 'getMusicByAlbum', songs)
    hold.open_menu()
    return album


@pytest.mark.parametrize('row', ('Play Next', 'Add to Queue'))
def test_a_cover_queued_on_an_empty_queue_loads_its_album_unplayed_and_remembers_it(hold, recs, ui, fw, mcl, row):
    songs = [song(recs, i, track=i + 1) for i in range(3)]
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = hold.deques.new()
    mcl.type = 1
    loaded: list[tuple[list[int], int, int]] = []
    fw.mock('mclLoadPlayList', lambda q, at, cls, *_: loaded.append((list(hold.deques[q]), at, cls)))
    held_cover(hold, recs, ui, fw, songs)
    hold.pick(row)
    assert loaded == [(songs, 0, 0xff10)] and not ui.toasts and not fw.calls('mclStartPlayer')
    memory = C.addressof(fw.var('fw_ctx_g_memory_info', C.c_char))
    assert cstr(memory + 0x611) == 'Abbey Road'  # the playing album (album_memory)


def test_a_covers_add_to_playlist_never_selects_outside_the_record_it_sized(hold, recs, ui, fw):
    """The first hold since boot: no row was ever selected, so the menu's index and row count are both 0, and stock's
    batch_set_selectitem(0) on a record of none writes through its empty vector's NULL."""
    songs = [song(recs, i, track=i + 1) for i in range(3)]
    rows, headers = picker(hold, recs, ui, fw)
    lists = Lists(hold, fw)
    held_cover(hold, recs, ui, fw, songs)
    hold.pick('Add to Playlist')
    assert selections(fw) == []  # a cover is no row of any list: nothing to select as the picker opens
    pick(ui, rows[1])
    assert selections(fw) == [] and lists.calls == [(0xf001, r, 2) for r in songs]  # nor does its add: a selection of its own
    assert ui.toasts == ['Added to Playlist'] and ui.top() != ui.nodes[rows[1]].parent


@pytest.mark.parametrize('idx, rows, chosen', [(5, 3, []), (3, 3, []), (0, 0, []), (2, 3, [2]), (0, 1, [0])])
def test_the_rows_selection_never_names_an_index_outside_its_record(fw, st, idx, rows, chosen):
    """0 of 0 is a cover's first hold since boot: stock's set would write through the empty record's NULL."""
    st('qm_idx', C.c_uint).value, st('qm_rows', C.c_uint).value = idx, rows
    fw.fn('qm_select', None)()
    assert selections(fw) == [(rows, chosen)]


def test_a_song_rows_add_to_playlist_stays_stocks_with_the_row_selected(hold, recs, ui, st, fw):
    rows, headers = picker(hold, recs, ui, fw)
    hold.songs_page('allmusic_page', [song(recs, i) for i in range(3)], sel=1)
    made = len(hold.deques.lists)
    hold.choose('Add to Playlist')
    assert selections(fw) == [(3, [1])] and ui.contexts[-1] == ('localmusic/playlist_page', 0x10000 | 0xf001)
    assert not st('qm_playlist', C.c_void_p).value and len(hold.deques.lists) == made  # its pick is stock's own
    assert ui.handlers(rows[0], EVT_CLICK) == [PLAYLIST_PICK]


@pytest.mark.parametrize('start,end', [(1, 3), (3, 1), (2, 2)])
def test_a_range_adds_both_ends_in_list_order(hold, recs, ui, fw, start, end):
    songs = [song(recs, i) for i in range(5)]
    rows, _ = picker(hold, recs, ui, fw)
    lists = Lists(hold, fw)
    hold.songs_page('allmusic_page', songs, sel=start)
    hold.choose('Start Selection')
    assert ui.toasts == ['On the last song, hold Play/Pause'] and not rows
    fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(hold.list, end, len(songs))
    hold.hold()
    assert hold.menu()[:2] == ['Add Selection to Playlist', 'Cancel Selection']
    hold.pick('Add Selection to Playlist')
    pick(ui, rows[0])
    assert lists.calls == [(0xf001, r, 1) for r in songs[min(start, end):max(start, end) + 1]]
    assert not selections(fw)


def test_a_folder_range_skips_directories_and_uses_folder_tags(hold, recs, ui, fw):
    first, last = song(recs, 0), song(recs, 1)
    rows, _ = picker(hold, recs, ui, fw)
    lists = Lists(hold, fw)
    C.memmove(C.addressof(fw.var('fw_ctx_g_folder_path', C.c_char)), b'/mnt/mmc/Music\0', 15)
    hold.songs_page('folder_page', [first, recs(name='Jazz', kind=4), last], cls=1)
    hold.choose('Start Selection')
    fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(hold.list, 2, 3)
    hold.choose('Add Selection to Playlist')
    pick(ui, rows[0])
    assert lists.calls == [(1, first, 1), (1, last, 1)]


def test_a_range_over_most_played_s_tracks_adds_them_as_songs(hold, recs, ui, st, fw):
    """The Library last listed a folder (g_class_type 1), whose class would read each file's tags."""
    songs = [song(recs, i) for i in range(3)]
    rows, _ = picker(hold, recs, ui, fw)
    lists = Lists(hold, fw)
    hold.songs_page('mostplayed_page', songs, showlist=False, cls=1)
    st('mp_page', C.c_void_p).value = hold.page
    st('mp_list', C.c_void_p).value = hold.deques.new(songs)
    hold.choose('Start Selection')
    fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(hold.list, 2, 3)
    hold.choose('Add Selection to Playlist')
    pick(ui, rows[0])
    assert lists.calls == [(0xf001, r, 1) for r in songs]


def test_an_overlong_range_keeps_its_start_for_a_nearer_end(hold, recs, ui, fw):
    rows, _ = picker(hold, recs, ui, fw)
    hold.songs_page('allmusic_page', [song(recs, 0)] * 501)
    select = fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)
    hold.choose('Start Selection')
    C.c_int.from_address(hold.list + O['VIEW_CONTENT_H']).value = 501 * 72
    fw.mock('scroll_view_set_offset', lambda w, x, y, *_: setattr(C.c_int.from_address(w + O['SCROLL_Y']), 'value', y))
    select(hold.list, 500, 501)
    hold.choose('Add Selection to Playlist')
    assert ui.toasts[-1] == 'Too many songs to add' and not rows
    select(hold.list, 499, 501)
    hold.choose('Add Selection to Playlist')
    assert rows and len(hold.deques[fw.fn('qm_songs', C.c_void_p)()]) == 500


@pytest.mark.parametrize('change', ['replace', 'remove', 'folder'])
def test_a_range_is_checked_again_when_the_open_menu_takes_it(hold, recs, ui, fw, change):
    rows, _ = picker(hold, recs, ui, fw)
    hold.songs_page('allmusic_page', [song(recs, i) for i in range(3)], sel=2)
    hold.choose('Start Selection')
    fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(hold.list, 0, 3)
    hold.hold()
    assert hold.menu()[0] == 'Add Selection to Playlist'
    songs = hold.deques[fw.var('fw_ctx_p_deque_showlist', C.c_uint).value]
    if change == 'remove':
        songs.pop()
    else:
        songs[2] = recs(name='Jazz', kind=4) if change == 'folder' else song(recs, 7)
    hold.pick('Add Selection to Playlist')
    # A changed row count invalidates the whole menu before it can read the selection.
    assert ui.toasts[-1] == ('Queue unchanged' if change == 'remove' else 'List changed') and not rows
    if change != 'remove':
        hold.hold()
        assert hold.menu()[-1] == 'Start Selection'


def test_a_range_can_be_cancelled_and_a_changed_first_song_drops_it(hold, recs, ui, fw):
    songs = [song(recs, i) for i in range(3)]
    hold.songs_page('allmusic_page', songs, sel=1)
    hold.choose('Start Selection')
    hold.choose('Cancel Selection')
    hold.choose('Start Selection')
    show = fw.var('fw_ctx_p_deque_showlist', C.c_uint).value
    hold.deques[show][1] = song(recs, 7)
    hold.hold()
    assert hold.menu()[-1] == 'Start Selection'


def test_a_shorter_folder_ending_before_the_marked_song_drops_the_range(hold, recs, ui, fw):
    """Another folder can reuse the page and its list: one that ends before the marked song starts with no selection."""
    C.memmove(C.addressof(fw.var('fw_ctx_g_folder_path', C.c_char)), b'/mnt/mmc/Music\0', 15)
    hold.songs_page('folder_page', [song(recs, i) for i in range(3)], sel=2, cls=1)
    hold.choose('Start Selection')
    C.memmove(C.addressof(fw.var('fw_ctx_g_folder_path', C.c_char)), b'/mnt/mmc/Jazz\0', 14)
    hold.deques[fw.var('fw_ctx_p_deque_showlist', C.c_uint).value].pop()
    ui.kids(hold.list).pop()
    fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(hold.list, 0, 2)
    hold.hold()
    assert hold.menu()[-1] == 'Start Selection'


@pytest.mark.parametrize('moved', ['row', 'page'])
def test_no_selection_starts_on_a_changed_row_or_under_another_window(hold, recs, ui, fw, moved):
    hold.songs_page('allmusic_page', [song(recs, i) for i in range(3)], sel=1)
    hold.open_menu()
    over = ui.window('msginfo_dialog', 'dialog') if moved == 'page' else 0
    if moved == 'row':
        hold.deques[fw.var('fw_ctx_p_deque_showlist', C.c_uint).value][1] = song(recs, 7)
    hold.pick('Start Selection')
    assert hold.dialog not in ui.stack and not ui.toasts
    ui.close(over)  # the changed row's case has none
    hold.hold()
    assert hold.menu()[-1] == 'Start Selection'


def test_a_selection_is_not_added_under_another_window(hold, recs, ui, fw):
    rows, _ = picker(hold, recs, ui, fw)
    hold.songs_page('allmusic_page', [song(recs, i) for i in range(3)], sel=0)
    hold.choose('Start Selection')
    fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(hold.list, 2, 3)
    hold.open_menu()
    over = ui.window('msginfo_dialog', 'dialog')
    hold.pick('Add Selection to Playlist')
    assert not rows and ui.toasts == ['On the last song, hold Play/Pause']  # no picker came up
    ui.close(over)
    hold.hold()
    assert hold.menu()[:2] == ['Add Selection to Playlist', 'Cancel Selection']  # the first song still marked


# Every row of more than a song adds its own songs, as Play Next queues them.
def held_row(hold, recs, fw, kind, songs):
    """A held row of kind whose songs stock's query for it answers; the menu up. The class stock's add takes them as."""
    if kind == 'folder':
        C.memmove(C.addressof(fw.var('fw_ctx_g_folder_path', C.c_char)), b'/mnt/mmc/Music\0', 15)
        hold.songs_page('folder_page', [recs(name=n, kind=4) for n in ('Jazz', 'Rock')], sel=0)
        fw.mock('toolsLoadDirectory', lambda path, *_: hold.deques[fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value]
                .extend(songs if cstr(path) == '/mnt/mmc/Music/Jazz' else []) or 0)
    elif kind == 'artist albums':
        struct.pack_into('<I', classinfo(fw), 0, 0xff01)
        albums = [recs(album=a, artist='The Beatles', kind=4, id_=i + 1) for i, a in enumerate(('Help!', 'Revolver'))]
        hold.songs_page('artistinfo_page', albums, sel=0, cls=0xf004)
        answers(hold, fw, 'getMusicByAlbumAndSonger', songs)
    elif kind == 'albums':
        albums = [recs(path='/mnt/mmc/Music/a', album=a, artist='The Beatles', kind=4, id_=i + 1)
                  for i, a in enumerate(('Abbey Road', 'Revolver'))]
        hold.songs_page('localclass_page', albums, sel=0, cls=0xf003)
        answers(hold, fw, 'getMusicByAlbum', songs)
    else:
        cls, tag, query = {'artist': (0xf004, 'artist', 'getMusicBySonger'),
                           'composer': (0xf005, 'composer', 'getMusicByComposer'),
                           'genre': (0xf006, 'genre', 'getMusicByGenre')}[kind]
        hold.songs_page('localclass_page', [recs(kind=4, **{tag: f'{tag} {i}'}) for i in range(2)], sel=1, cls=cls)
        answers(hold, fw, query, songs)
    hold.open_menu()
    return 1 if kind == 'folder' else 0xf001


ROWS_OF_SONGS = ('artist', 'composer', 'genre', 'artist albums', 'albums', 'folder')


@pytest.mark.parametrize('kind', ROWS_OF_SONGS)
def test_a_row_of_songs_adds_the_songs_play_next_would_queue(hold, recs, ui, st, fw, kind):
    """Not stock's add of the selected row, which reads the list and the staging deque from a thread of its own while
    the UI thread's queries point that deque elsewhere."""
    songs = [song(recs, i, track=i + 1) for i in range(3)]
    rows, headers = picker(hold, recs, ui, fw)
    lists = Lists(hold, fw)
    cls = held_row(hold, recs, fw, kind, songs)
    hold.pick('Add to Playlist')
    assert selections(fw) == [] and st('qm_playlist', C.c_void_p).value == ui.top()
    assert all(ui.handlers(r, EVT_CLICK) == [ui.fn('qm_playlist_pick')] for r in rows)  # never stock's pick
    pick(ui, rows[0])
    assert lists.calls == [(cls, r, 1) for r in songs] and lists.paths(1) == [field(r, REC_PATH) for r in songs]
    assert not fw.calls('checkPlayListExist')  # the count grew, so no second lookup of the first song
    assert ui.toasts == ['Added to Playlist'] and not st('qm_playlist', C.c_void_p).value


@pytest.mark.parametrize('kind', ROWS_OF_SONGS + ('cover',))
@pytest.mark.parametrize('count, toast', [(0, 'No songs yet'), (500, None), (501, 'Too many songs to add')])
def test_add_to_playlist_is_refused_before_the_picker_for_no_songs_or_too_many(hold, recs, ui, st, fw, kind, count, toast):
    Config(fw, CFDUPSONGS=0)  # one song, count times: Hide Duplicate Songs would keep one
    songs = [song(recs, 0)] * count
    rows, headers = picker(hold, recs, ui, fw)
    lists = Lists(hold, fw)
    made = len(hold.deques.lists)
    if kind == 'cover':
        held_cover(hold, recs, ui, fw, songs)
        made += 1  # its covers' list
    else:
        held_row(hold, recs, fw, kind, songs)
        made += 1  # its page's list
    hold.pick('Add to Playlist')
    assert ui.toasts == ([toast] if toast else [])
    assert ('localmusic/playlist_page' in ui.went) == (not toast)
    assert bool(st('qm_playlist', C.c_void_p).value) == (not toast)
    assert toast is None or (len(hold.deques.lists) == made and not lists.calls)  # its songs let go, nothing written


def added(hold, recs, ui, fw, songs, playlists=2):
    """A cover's Add to Playlist with its picker up: the picker's rows, the playlists' records and the table."""
    rows, headers = picker(hold, recs, ui, fw, playlists)
    lists = Lists(hold, fw)
    held_cover(hold, recs, ui, fw, songs)
    hold.pick('Add to Playlist')
    return rows, headers, lists


def test_a_pick_while_an_add_is_checked_does_nothing(hold, recs, ui, fw):
    songs = [song(recs, i, track=i + 1) for i in range(3)]
    rows, _, lists = added(hold, recs, ui, fw, songs)
    lists.rows = [(1, field(songs[-1], REC_PATH))]  # part of the album is there: each song is looked up after the add

    def check(r, dest, *_):
        lists.now += SLICE_MS
        return (dest, field(r, REC_PATH)) in lists.rows
    fw.mock('checkPlayListExist', check)
    ui.click(rows[0])
    ui.due('pl_add_pass')
    assert len(lists.calls) == 3 and not ui.toasts and adding(ui) is not None  # all added, the check begun
    ui.click(rows[1])
    passes(ui)
    assert not lists.paths(2) and {dest for _, _, dest in lists.calls} == {1} and ui.toasts == ['Added to Playlist']


@pytest.mark.parametrize('hide', [1, 0])
def test_a_covers_menu_takes_a_song_the_album_holds_twice_as_its_tracks_show_it(hold, recs, ui, fw, hide):
    """docs/internals.md: Hide Duplicate Songs runs over a cover's hold menu too."""
    Config(fw, CFDUPSONGS=hide)
    twice = [recs(path=f'/mnt/mmc/Music/1.{kind}', title='Come Together', album='Abbey Road', artist='The Beatles', track=1)
             for kind in ('flac', 'mp3')]
    rows, _, lists = added(hold, recs, ui, fw, [*twice, song(recs, 2, track=2)])
    pick(ui, rows[0])
    assert len(lists.paths(1)) == (2 if hide else 3) and lists.paths(1)[-1] == '/mnt/mmc/Music/2.flac'


@pytest.mark.parametrize('name, cd_num, adds', [('0', 1, True), ('7', 1, False), ('', 1, False), ('0', 100, False),
                                                ('0', -1, False), ('0', 0, True), ('0', 99, True)])
def test_the_picked_row_must_be_a_playlist_of_the_list(hold, recs, ui, fw, name, cd_num, adds):
    """Its index within p_deque_playlist and its cd_num a playlist's (0-99: above them the table's rows are songs)."""
    rows, headers, lists = added(hold, recs, ui, fw, [song(recs, i, track=i + 1) for i in range(2)])
    ui.nodes[rows[0]].name = name
    struct.pack_into('<i', (C.c_char * 0x60).from_address(headers[0]), O['REC_DISC'], cd_num)
    pick(ui, rows[0])
    assert bool(lists.calls) == adds and ui.toasts == ['Added to Playlist' if adds else 'Could not save playlist']
    assert (ui.nodes[rows[0]].parent in ui.stack) == (not adds)  # a refusal leaves the picker for another pick


def test_only_songs_with_a_file_there_are_added(hold, recs, ui, fw):
    good = [song(recs, i, track=i + 1) for i in (0, 3)]
    folder = recs(path='/mnt/mmc/Music/1', album='Abbey Road', artist='The Beatles', kind=4, track=2)
    gone = song(recs, 2, track=3)
    songs = [good[0], folder, gone, good[1]]
    rows, headers, lists = added(hold, recs, ui, fw, songs)
    lists.gone = {field(gone, REC_PATH)}
    pick(ui, rows[0])
    assert lists.calls == [(0xf001, r, 1) for r in good] and ui.toasts == ['2 of 3 songs in playlist']


def test_songs_with_no_file_there_write_nothing(hold, recs, ui, fw):
    """The card taken out under the picker: stock's tag read never meets a file that isn't there."""
    rows, headers, lists = added(hold, recs, ui, fw, [song(recs, i, track=i + 1) for i in range(2)])
    lists.gone = None
    pick(ui, rows[0])
    assert not lists.calls and ui.toasts == ['Could not save playlist'] and ui.nodes[rows[0]].parent in ui.stack


def test_an_add_that_wrote_nothing_says_so_and_leaves_the_picker_for_another(hold, recs, ui, st, fw):
    songs = [song(recs, i, track=i + 1) for i in range(2)]
    rows, headers, lists = added(hold, recs, ui, fw, songs)
    lists.full = True
    pick(ui, rows[0])
    assert ui.toasts == ['Could not save playlist'] and st('qm_playlist', C.c_void_p).value == ui.top()
    assert title(ui, rows[0]) == ('local_playlist', True)  # stock's again
    lists.full = False
    pick(ui, rows[1])
    assert ui.toasts[1:] == ['Added to Playlist'] and lists.paths(2) == [field(r, REC_PATH) for r in songs]
    assert not st('qm_playlist', C.c_void_p).value and [dest for _, _, dest in lists.calls] == [1, 1, 2, 2]


def test_songs_the_playlist_holds_already_say_so(hold, recs, ui, st, fw):
    songs = [song(recs, i, track=i + 1) for i in range(2)]
    rows, headers, lists = added(hold, recs, ui, fw, songs)
    lists.rows = [(1, field(r, REC_PATH)) for r in songs]
    pick(ui, rows[0])
    assert ui.toasts == ['Already in playlist'] and len(lists.rows) == 2 and st('qm_playlist', C.c_void_p).value == ui.top()


@pytest.mark.parametrize('already', [False, True])
def test_a_partial_add_reports_the_songs_present_and_can_retry(hold, recs, ui, fw, already):
    songs = [song(recs, i, track=i + 1) for i in range(5)]
    rows, _, lists = added(hold, recs, ui, fw, songs)
    if already:
        lists.rows = [(1, field(songs[0], REC_PATH))]
    lists.during = lambda: setattr(lists, 'full', len(lists.calls) > 1)
    pick(ui, rows[0])
    assert len(lists.calls) == 5 and lists.paths(1) == [field(songs[0], REC_PATH)]
    assert ui.toasts == ['1 of 5 songs in playlist'] and ui.top() == ui.nodes[rows[0]].parent
    assert title(ui, rows[0]) == ('local_playlist', True)
    lists.during, lists.full = None, False
    pick(ui, rows[0])
    assert lists.paths(1) == [field(r, REC_PATH) for r in songs]
    assert ui.toasts[-1] == 'Added to Playlist' and ui.nodes[rows[0]].parent not in ui.stack


@pytest.mark.parametrize('unconfirmed', [0, -1])
def test_an_unconfirmed_partial_add_can_retry_without_duplicates(hold, recs, ui, fw, unconfirmed):
    """The count grew by one, but the membership lookup cannot confirm even that song."""
    songs = [song(recs, i, track=i + 1) for i in range(2)]
    rows, _, lists = added(hold, recs, ui, fw, songs)
    paths = [field(r, REC_PATH) for r in songs]
    lists.gone = {paths[1]}

    def check(r, dest, *_):
        return unconfirmed if lists.gone else (dest, field(r, REC_PATH)) in lists.rows
    fw.mock('checkPlayListExist', check)
    pick(ui, rows[0])
    assert lists.paths(1) == paths[:1] and ui.toasts == ['Could not verify playlist']
    assert ui.top() == ui.nodes[rows[0]].parent and title(ui, rows[0]) == ('local_playlist', True)

    lists.gone.clear()
    pick(ui, rows[0])
    assert lists.paths(1) == paths and ui.toasts[-1] == 'Added to Playlist'
    assert ui.nodes[rows[0]].parent not in ui.stack and adding(ui) is None


def test_verifying_a_mix_of_new_and_existing_songs_yields_between_slices(hold, recs, ui, fw):
    songs = [song(recs, i, track=i + 1) for i in range(3)]
    rows, _, lists = added(hold, recs, ui, fw, songs)
    lists.rows = [(1, field(songs[-1], REC_PATH))]

    def check(r, dest, *_):
        lists.now += SLICE_MS
        return (dest, field(r, REC_PATH)) in lists.rows
    fw.mock('checkPlayListExist', check)
    assert pick(ui, rows[0]) == 4  # one pass adding, then one per song checking
    assert len(lists.calls) == 3 and len(lists.paths(1)) == 3 and ui.toasts == ['Added to Playlist']


def test_a_playlist_table_that_cant_be_read_is_not_written(hold, recs, ui, fw):
    rows, headers, lists = added(hold, recs, ui, fw, [song(recs, i, track=i + 1) for i in range(2)])
    lists.unread = True
    pick(ui, rows[0])
    assert not lists.calls and ui.toasts == ['Could not save playlist']


def test_a_scan_under_the_picker_refuses_the_add(hold, recs, ui, fw):
    """A scan writes the library on stock's shared connection, from its own thread: an add's inserts would land in its
    transaction, unseen by the count until it commits."""
    rows, headers, lists = added(hold, recs, ui, fw, [song(recs, i, track=i + 1) for i in range(2)])
    claim(O['SCAN_THREAD'])
    saved = C.string_at(O['SCAN_DONE'], 8)
    try:
        C.c_int.from_address(O['SCAN_THREAD']).value, C.c_int.from_address(O['SCAN_DONE']).value = 1, 0
        pick(ui, rows[0])
        assert not lists.calls and ui.toasts == ['Could not save playlist'] and ui.nodes[rows[0]].parent in ui.stack
    finally:
        C.memmove(O['SCAN_DONE'], saved, 8)


def test_the_add_asks_for_no_long_watchdog_span(hold, recs, ui, fw):
    """A pass is a slice's work and the loop feeds the watchdog between them."""
    rows, headers, lists = added(hold, recs, ui, fw, [song(recs, i, track=i + 1) for i in range(2)])
    wdt = Watchdog(fw)
    wdt.poll()
    pick(ui, rows[0])
    assert lists.calls and wdt.calls == [(5, WDT_START, WDT_MS)]


SLICE_MS, GAP_MS, WAIT_MS = 100, 10, 250  # playlists.c PL_ADD_SLICE_MS, PL_ADD_GAP_MS, PL_ADD_WAIT_MS


def test_the_pick_writes_nothing_and_the_add_runs_a_slice_a_pass(hold, recs, ui, st, fw):
    """Each pass adds songs, a list of one each, until its slice is used, then asks for the next after the loop's
    turn: paints, keys, stock's idle tick and the watchdog's feed run between them."""
    songs = [song(recs, i, track=i + 1) for i in range(7)]
    rows, headers, lists = added(hold, recs, ui, fw, songs)
    lists.cost = 40  # ms a song: the third ends a pass's 100
    assert ui.click(rows[0]) == 0
    assert not lists.calls and not ui.toasts and adding(ui) == GAP_MS and title(ui, rows[0]) == ('Working…', False)
    took = []
    while ui.due('pl_add_pass'):
        took.append((len(lists.calls), adding(ui), list(ui.toasts)))
        assert len(took) < 9
    assert took == [(3, GAP_MS, []), (6, GAP_MS, []), (7, None, ['Added to Playlist'])]
    assert lists.calls == [(0xf001, r, 1) for r in songs] and selections(fw) == []
    assert not st('qm_playlist', C.c_void_p).value and ui.nodes[rows[0]].parent not in ui.stack


def test_a_pass_adds_a_song_however_long_one_takes(hold, recs, ui, fw):
    rows, headers, lists = added(hold, recs, ui, fw, [song(recs, i, track=i + 1) for i in range(3)])
    lists.cost = 5 * SLICE_MS
    assert pick(ui, rows[0]) == 3 and len(lists.calls) == 3 and ui.toasts == ['Added to Playlist']


def test_a_pick_while_an_add_is_under_way_does_nothing(hold, recs, ui, fw):
    songs = [song(recs, i, track=i + 1) for i in range(4)]
    rows, headers, lists = added(hold, recs, ui, fw, songs)
    lists.cost = SLICE_MS
    ui.click(rows[0])
    ui.due('pl_add_pass')
    assert ui.click(rows[1]) == 0 and adding(ui) == GAP_MS and not ui.toasts
    passes(ui)
    assert [dest for _, _, dest in lists.calls] == [1] * 4 and not lists.paths(2) and ui.toasts == ['Added to Playlist']


def test_the_picker_going_stops_the_add_and_frees_its_songs(hold, recs, ui, st, fw):
    """Return, Home held, anything: what was written stays, and nothing is said."""
    made = len(hold.deques.lists) + 2  # the playlists', the covers'
    rows, headers, lists = added(hold, recs, ui, fw, [song(recs, i, track=i + 1) for i in range(4)])
    lists.cost = SLICE_MS
    ui.click(rows[0])
    ui.due('pl_add_pass')
    ui.close(ui.top())
    assert adding(ui) is None and len(hold.deques.lists) == made and not st('qm_playlist', C.c_void_p).value
    assert passes(ui) == 0 and len(lists.paths(1)) == 1 and not ui.toasts and not ui.errors


def test_a_scan_starting_under_an_add_holds_it_until_the_scan_ends(hold, recs, ui, fw):
    """The scan writes on stock's shared connection from its own thread."""
    songs = [song(recs, i, track=i + 1) for i in range(3)]
    rows, headers, lists = added(hold, recs, ui, fw, songs)
    lists.cost = SLICE_MS
    ui.click(rows[0])
    ui.due('pl_add_pass')
    claim(O['SCAN_THREAD'])
    saved = C.string_at(O['SCAN_DONE'], 8)
    try:
        C.c_int.from_address(O['SCAN_THREAD']).value, C.c_int.from_address(O['SCAN_DONE']).value = 1, 0
        ui.due('pl_add_pass'), ui.due('pl_add_pass')
        assert len(lists.calls) == 1 and adding(ui) == WAIT_MS and not ui.toasts
    finally:
        C.memmove(O['SCAN_DONE'], saved, 8)
    passes(ui)
    assert lists.calls == [(0xf001, r, 1) for r in songs] and ui.toasts == ['Added to Playlist']


@pytest.mark.parametrize('rearm', [True, False])
def test_a_scan_starting_as_the_last_song_lands_holds_the_adds_end(hold, recs, ui, fw, rearm):
    """The end asks stock whether the playlist has the first song, on that connection."""
    songs = [song(recs, i, track=i + 1) for i in range(2)]
    rows, headers, lists = added(hold, recs, ui, fw, songs)
    claim(O['SCAN_THREAD'])
    saved = C.string_at(O['SCAN_DONE'], 8)

    def scan():
        if len(lists.calls) == len(songs):
            C.c_int.from_address(O['SCAN_THREAD']).value, C.c_int.from_address(O['SCAN_DONE']).value = 1, 0
    lists.during = scan
    try:
        ui.click(rows[0])
        if not rearm:
            fw.mock('timer_add', lambda *_: 0)
        ui.due('pl_add_pass'), ui.due('pl_add_pass')
        assert len(lists.calls) == 2 and adding(ui) == (WAIT_MS if rearm else GAP_MS) and not ui.toasts and not fw.calls('checkPlayListExist')
    finally:
        C.memmove(O['SCAN_DONE'], saved, 8)
    assert passes(ui) == 1 and ui.toasts == ['Added to Playlist']


def test_classics_bar_reads_the_pickers_title_as_it_changes(fw, ui, st, recs, mcl):
    """Classic hides the navbar: its bar is the title on show, written with the label, not at the bar's next paint."""
    use_set(st, CLASSIC)
    hold = Hold(fw, ui, st, recs, mcl)
    rows, headers, lists = added(hold, recs, ui, fw, [song(recs, i, track=i + 1) for i in range(2)])
    st('bar_title', C.c_void_p).value = bar = ui.child(0, 'label')
    lists.full = True
    ui.click(rows[0])
    assert ui.nodes[bar].text == 'Working…'
    passes(ui)
    assert ui.nodes[bar].text == 'local_playlist' and ui.toasts == ['Could not save playlist']


@pytest.mark.parametrize('how', ['covered', 'sliding'])
@pytest.mark.parametrize('rearm', [True, False])
def test_the_adds_end_waits_for_the_picker_on_top_and_still(hold, recs, ui, st, fw, how, rearm):
    """Under the lock screen, another toast or the picker's own close as it slides, the songs go on being added; the
    toast would nest in theirs, and the close meet a window that is going."""
    songs = [song(recs, i, track=i + 1) for i in range(3)]
    rows, headers, lists = added(hold, recs, ui, fw, songs)
    win, over = ui.top(), 0
    ui.click(rows[0])
    if not rearm:
        fw.mock('timer_add', lambda *_: 0)
    if how == 'covered':
        over = ui.window('saverscreen_page')
    else:
        fw.mock('window_manager_is_animating', lambda *_: 1)
    ui.due('pl_add_pass'), ui.due('pl_add_pass')
    assert lists.calls == [(0xf001, r, 1) for r in songs] and not ui.toasts and win in ui.stack
    assert adding(ui) == (WAIT_MS if rearm else GAP_MS)
    if over:
        ui.close(over)
    fw.mock('window_manager_is_animating', lambda *_: 0)
    assert passes(ui) == 1 and ui.toasts == ['Added to Playlist'] and win not in ui.stack and adding(ui) is None


def test_an_add_whose_pass_cant_be_asked_for_says_so(hold, recs, ui, fw):
    rows, headers, lists = added(hold, recs, ui, fw, [song(recs, i, track=i + 1) for i in range(2)])
    fw.mock('timer_add', lambda *_: 0)
    pick(ui, rows[0])
    assert not lists.calls and ui.toasts == ['Could not save playlist'] and title(ui, rows[0]) == ('local_playlist', False)
    assert ui.nodes[rows[0]].parent in ui.stack


def test_an_add_reuses_its_timer_when_the_next_pass_cant_be_asked_for(hold, recs, ui, fw):
    rows, headers, lists = added(hold, recs, ui, fw, [song(recs, i, track=i + 1) for i in range(3)])
    lists.cost = SLICE_MS
    ui.click(rows[0])
    fw.mock('timer_add', lambda *_: 0)
    assert passes(ui) == 3 and len(lists.paths(1)) == 3 and ui.toasts == ['Added to Playlist'] and adding(ui) is None


@pytest.mark.parametrize('full', [False, True])
def test_an_unreadable_final_count_does_not_confirm_the_add(hold, recs, ui, fw, full):
    songs = [song(recs, i, track=i + 1) for i in range(2)]
    rows, _, lists = added(hold, recs, ui, fw, songs)
    lists.rows = [(1, field(songs[0], REC_PATH))]
    lists.full = full
    lists.during = lambda: setattr(lists, 'unread', True)
    pick(ui, rows[0])
    assert ui.toasts == ['Could not verify playlist'] and ui.top() == ui.nodes[rows[0]].parent
    assert len(lists.paths(1)) == (1 if full else 2)


@pytest.mark.parametrize('row, listed', [('Add to Playlist', 3), ('Play Next', 4)])
def test_a_folders_walk_stops_past_the_most_add_to_playlist_adds(hold, recs, ui, fw, mcl, row, listed):
    """Jazz's three folders of 300 songs: the third is never listed for an add of 500 at most. Play Next takes all."""
    C.memmove(C.addressof(fw.var('fw_ctx_g_folder_path', C.c_char)), b'/mnt/mmc/Music\0', 15)
    hold.songs_page('folder_page', [recs(name='Jazz', kind=4)], sel=0)
    tree = {'/mnt/mmc/Music/Jazz': [recs(name=n, kind=4) for n in 'abc']}
    tree.update({f'/mnt/mmc/Music/Jazz/{n}': [song(recs, 0)] * 300 for n in 'abc'})
    read, loaded = [], []

    def directory(path, *_):
        read.append(cstr(path))
        hold.deques[fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value].extend(tree[cstr(path)])
        return 0
    fw.mock('toolsLoadDirectory', directory)
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = hold.deques.new()
    mcl.type = 1
    fw.mock('mclLoadPlayList', lambda q, at, cls, *_: loaded.append(len(hold.deques[q])))
    hold.choose(row)
    assert len(read) == listed and (loaded == [900] if row == 'Play Next' else ui.toasts == ['Too many songs to add'])


def test_a_folders_walk_takes_only_its_songs_and_folders(hold, recs, ui, fw, mcl):
    C.memmove(C.addressof(fw.var('fw_ctx_g_folder_path', C.c_char)), b'/mnt/mmc/Music\0', 15)
    hold.songs_page('folder_page', [recs(name='Jazz', kind=4)], sel=0)
    first, last = song(recs, 0), song(recs, 1)
    listing = [first, recs(name='Jazz.m3u', kind=7), last]  # 7: neither a song nor a folder
    read, loaded = [], []

    def directory(path, *_):
        read.append(cstr(path))
        hold.deques[fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value].extend(listing)
        return 0
    fw.mock('toolsLoadDirectory', directory)
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = hold.deques.new()
    mcl.type = 1
    fw.mock('mclLoadPlayList', lambda q, at, cls, *_: loaded.append(list(hold.deques[q])))
    hold.choose('Add to Queue')
    assert read == ['/mnt/mmc/Music/Jazz'] and loaded == [[first, last]] and not ui.toasts


def during_the_toast(ui, act):
    """The toast's dialog runs the UI's loop until it closes: act, once, as something that loop ran."""
    go = ui.go

    def toasted(name, ctx):
        result = go(name, ctx)
        if name == 'dialog/msginfo_dialog' and len(ui.toasts) == 1:
            act()
        return result
    ui.go = toasted


def test_a_picker_closed_under_the_adds_toast_is_not_closed_again(hold, recs, ui, st, qm, fw):
    """Home held while the toast shows: the picker and its rows are gone when the toast's loop returns."""
    rows, headers, lists = added(hold, recs, ui, fw, [song(recs, i, track=i + 1) for i in range(2)])
    win, songs = ui.top(), qm('qm_songs', C.c_void_p).value & 0xffffffff
    during_the_toast(ui, lambda: ui.close(win))
    pick(ui, rows[0])
    assert ui.toasts == ['Added to Playlist'] and win not in [a[0] for _, a in fw.calls('window_close')]
    assert [a[0] & 0xffffffff for _, a in fw.calls('fw_deque_destroy')].count(songs) == 1 and not ui.errors


def test_a_second_pick_under_the_adds_toast_adds_nothing(hold, recs, ui, st, fw):
    rows, headers, lists = added(hold, recs, ui, fw, [song(recs, i, track=i + 1) for i in range(2)])
    during_the_toast(ui, lambda: pick(ui, rows[1]))
    pick(ui, rows[0])
    assert ui.toasts == ['Added to Playlist'] and [dest for _, _, dest in lists.calls] == [1, 1] and not lists.paths(2)


def test_a_picker_that_did_not_open_keeps_no_songs(hold, recs, ui, st, fw):
    made = len(hold.deques.lists) + 1  # the covers' list
    held_cover(hold, recs, ui, fw, [song(recs, i, track=i + 1) for i in range(2)])
    hold.pick('Add to Playlist')  # no route: the page under stays on top
    assert 'localmusic/playlist_page' in ui.went and not st('qm_playlist', C.c_void_p).value
    assert len(hold.deques.lists) == made


def test_leaving_the_picker_lets_the_songs_go(hold, recs, ui, st, fw):
    made = len(hold.deques.lists) + 2  # the playlists', the covers'
    rows, headers, lists = added(hold, recs, ui, fw, [song(recs, i, track=i + 1) for i in range(2)])
    assert len(hold.deques.lists) == made + 1
    ui.close(ui.top())  # Return, or Home
    assert len(hold.deques.lists) == made and not st('qm_playlist', C.c_void_p).value and not lists.calls


def test_an_albums_rows_add_leaves_the_kept_albums_list_as_it_was(hold, recs, ui, st, fw):
    """library_lists.c keeps Albums' list while the library is unchanged (albums_again): the add reads the row, stages
    its songs in a deque of its own and writes the playlist table, so the page coming back shows the rows kept."""
    songs = [song(recs, i, track=i + 1) for i in range(3)]
    rows, headers = picker(hold, recs, ui, fw)
    lists = Lists(hold, fw)
    held_row(hold, recs, fw, 'albums', songs)
    show = fw.var('fw_ctx_p_deque_showlist', C.c_uint).value
    fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value = hold.deques.new()  # stock's staging deque, empty
    fw.fn('albums_made', None, C.c_int, C.c_int, C.c_uint)(0xf003, 1, fw.var('library_gen', C.c_uint).value)
    was = [C.string_at(r, O['REC_SIZE']) for r in hold.deques[show]]
    load = fw.fn('ringnav_localclass', C.c_int, C.c_int)
    hold.pick('Add to Playlist')
    load(0xf00b)  # the picker's own load, as its init runs it: Playlists', which fills another deque
    pick(ui, rows[0])
    assert lists.calls == [(0xf001, r, 1) for r in songs] and ui.toasts == ['Added to Playlist']
    assert load(0xf003) == 2  # the album page back on top: its load again, served from the rows kept
    assert [a[0] for _, a in fw.calls('stock_localclass_trampoline')] == [0xf00b]
    assert fw.var('fw_ctx_p_deque_showlist', C.c_uint).value == show
    assert [C.string_at(r, O['REC_SIZE']) for r in hold.deques[show]] == was


# The hold on a list's row.
@pytest.mark.parametrize('n', [1, 3])  # one song is no range to select
def test_holding_play_on_a_song_row_opens_the_songs_menu(hold, recs, ui, n):
    songs = [song(recs, i) for i in range(n)]
    hold.songs_page('allmusic_page', songs, sel=n - 1)
    assert hold.hold() == STOP
    assert hold.menu() == ['Play Next', 'Add to Queue', 'Add to Favourites', 'Add to Playlist', 'Go to Album',
                           'Go to Artist'] + ['Start Selection'] * (n > 1)
    assert hold.title() == f'Song {n - 1}'


def test_a_songs_play_next_on_an_empty_queue_loads_it_unplayed(hold, recs, ui, fw, mcl):
    songs = [song(recs, i) for i in range(3)]
    hold.songs_page('allmusic_page', songs, sel=0)
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = hold.deques.new()
    mcl.type = 1
    loaded = []
    fw.mock('mclLoadPlayList', lambda q, at, cls, *_: loaded.append((list(hold.deques[q]), at, cls)))
    hold.choose('Play Next')
    assert loaded == [([songs[0]], 0, 0xf001)] and not fw.calls('mclStartPlayer')


def test_my_favs_remove_reloads_my_fav(hold, recs, ui, fw):
    hold.songs_page('allmusic_page', [song(recs, i) for i in range(2)], sel=1, cls=0xf00a)
    fw.mock('checkFavExist', lambda *_: 1)
    hold.choose('Remove from Favourites')
    assert fw.var('g_delete_flag', C.c_ubyte).value == 1  # My Fav reloads, as Now Playing's heart


def test_a_list_changed_under_the_menu_runs_nothing(hold, recs, ui, fw):
    hold.songs_page('allmusic_page', [song(recs, i) for i in range(3)], sel=1)
    hold.open_menu()
    C.memmove(C.addressof(fw.var('fw_ctx_g_folder_path', C.c_char)), b'/mnt/mmc/x\0', 11)  # browsing moved on
    hold.pick('Add to Favourites')
    assert not fw.calls('batch_add_file') and ui.toasts == ['Queue unchanged']


def test_an_album_rows_menu_shuffles_rates_and_goes_to_its_artist(hold, recs, ui):
    albums = [recs(album=a, artist='The Beatles', kind=4, id_=i + 1) for i, a in enumerate(('Help!', 'Revolver'))]
    hold.songs_page('localclass_page', albums, sel=1, cls=0xf003)
    hold.hold()
    assert hold.menu() == ['Play Next', 'Add to Queue', 'Shuffle', 'Add to Favourites', 'Rate Album', 'Add to Playlist',
                           'Go to Artist', 'Sort: Album']
    assert hold.title() == 'Revolver'


def test_an_album_rows_sort_saves_the_order_before_the_menu_closes(hold, recs, ui, st, fw):
    albums = [recs(album=a, artist='The Beatles', kind=4, id_=i + 1) for i, a in enumerate(('Help!', 'Revolver'))]
    hold.songs_page('album_page', albums, sel=1, cls=0xf003)
    hold.choose('Sort: Album')
    assert hold.title() == 'Sort' and ticked_rows(ui, hold.view()) == ['Album']
    assert ui.rows(hold.view()) == ['Album', 'Artist', 'Year', 'Recently Added', 'Most Played']  # no Random: a list to find in
    hold.pick('Year')
    calls = [n for n, _ in fw.calls() if n in ('write_int_config', 'window_close')]
    assert calls[-2:] == ['write_int_config', 'window_close']  # the page loads its list inside the close
    saved = [(a[0], cstr(a[1]), cstr(a[2])) for _, a in fw.calls('write_int_config')]
    assert saved == [(2, 'Q2POD', 'ALBUMSORT')] and fw.fn('album_order', C.c_int)() == 6  # SORT_YEAR
    # the load: the album held is found again by its id, and its row selected once the page has its rows
    table = ui.child(hold.page, 'table_client', 0, 30, 375, 290)
    ui.nodes[table].name = 'table_client'
    ui.nodes[hold.list].visible = False  # the page's own list is its table
    for field, value in (('ROW_HEIGHT', 72), ('TABLE_ROWS', 2)):
        C.c_int.from_address(table + O[field]).value = value
    fw.mock('toolsQueryDbTable', lambda *_: 0)
    hold.deques[fw.var('fw_ctx_p_deque_showlist', C.c_uint).value].reverse()
    fw.fn('album_sort', None, C.c_void_p, C.c_int)(fw.var('fw_ctx_p_deque_showlist', C.c_uint).value, 2)
    ui.due('album_sort__held_due')
    props = ui.nodes[table].props
    assert (props['_ringnav_index'], props['_ringnav_count']) == (0, 2) and not fw.var('album_sort__held', C.c_int).value
    assert fw.calls('widget_invalidate_force')[-1][1][0] == table
    _, row, scope = st('pos', C.c_int * 3)
    assert (row, scope) == (1, C.c_int(props['_ringnav_scope']).value)  # the next open's row too, + 1


def test_an_album_sort_that_cannot_be_saved_keeps_the_order_and_says_so(hold, recs, ui, fw):
    albums = [recs(album=a, artist='The Beatles', kind=4, id_=i + 1) for i, a in enumerate(('Help!', 'Revolver'))]
    hold.songs_page('album_page', albums, sel=1, cls=0xf003)
    fw.mock('write_int_config', lambda *_: -1)  # the config can't be written
    hold.choose('Sort: Album')
    hold.pick('Year')
    assert fw.fn('album_order', C.c_int)() == 0 and ui.toasts == ['Could not save setting']  # SORT_ALBUM stays
    assert not fw.var('album_sort__held', C.c_int).value


@pytest.mark.parametrize('page, held', [('artistinfo_page', 1), ('album_page', 9)])
def test_another_page_s_rows_or_a_gone_album_s_are_left_alone(hold, recs, ui, fw, page, held):
    hold.songs_page(page, [recs(album='Help!', artist='The Beatles', kind=4, id_=1)], sel=0, cls=0xf003)
    table = ui.child(hold.page, 'table_client', 0, 30, 375, 290)
    ui.nodes[table].name = 'table_client'
    fw.var('album_sort__held', C.c_int).value = held
    fw.fn('album_sort__held_due', C.c_int, C.c_void_p)(None)
    assert '_ringnav_index' not in ui.nodes[table].props


@pytest.mark.parametrize('page, cls', [('album_page', 0xff01), ('localclass_page', 0xf004)])
def test_the_other_lists_rows_have_no_sort(hold, recs, page, cls):
    hold.songs_page(page, [recs(album='Help!', artist='The Beatles', kind=4, id_=1)], sel=0, cls=cls)
    hold.hold()
    assert not [r for r in hold.menu() if r.startswith('Sort')]


def test_an_albums_favourite_is_kept_for_its_next_menu(hold, recs, ui):
    albums = [recs(album=a, artist='The Beatles', kind=4, id_=i + 1) for i, a in enumerate(('Help!', 'Revolver'))]
    hold.songs_page('localclass_page', albums, sel=1, cls=0xf003)
    hold.choose('Add to Favourites')
    assert not ui.toasts and '/mnt/data/ringnav-album-ratings' in hold.card.files
    hold.hold()
    rows = hold.menu()
    assert 'Remove from Favourites' in rows and 'Rate Album  ' + '♥' * 5 in rows


def test_rate_album_opens_the_picker_on_its_hearts_and_rates_that_album(hold, recs, ui, st, fw):
    albums = [recs(album=a, artist='The Beatles', kind=4, id_=i + 1) for i, a in enumerate(('Help!', 'Revolver'))]
    hold.songs_page('localclass_page', albums, sel=0, cls=0xf003)
    hold.choose('Add to Favourites')  # Help!: five hearts
    hold.choose('Rate Album  ' + '♥' * 5)
    assert st('rate_on', C.c_void_p).value == hold.page
    key = fw.fn('rate_key', C.c_int, C.c_void_p, C.c_uint)
    assert key(hold.page, O['KEY_PREV']) and key(hold.page, O['KEY_CENTER'])  # a heart less than it opened on, kept
    hold.hold()
    assert 'Rate Album  ' + '♥' * 4 + '♡' in hold.menu()
    ui.key(hold.dialog, KEY_RETURN)
    fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(hold.list, 1, 2)
    hold.hold()
    assert 'Rate Album' in hold.menu() and hold.title() == 'Revolver'  # its own: none


@pytest.mark.parametrize('sel, opened', ((1, [2]), (0, [])))  # 2: DISPLAY_COVERFLOW
def test_a_hold_on_homes_cover_flow_row_opens_displays_cover_flow_page(hold, recs, ui, fw, sel, opened):
    hold.songs_page('home_page', [recs(), recs()], sel=sel, showlist=False)
    ui.nodes[ui.kids(ui.kids(hold.list)[1])[0]].name = 'img_cover_flow'
    seen = []
    ui.routes['systemset/display_page'] = lambda ctx: seen.append(fw.var('settings__display_sub', C.c_int).value)
    assert hold.hold() == (STOP if opened else 0)  # another row's hold stays stock's
    assert seen == opened and hold.menu() is None


@pytest.mark.parametrize('sel, shown', [(0, (0, 1)), (1, (1, 0))])
def test_a_hold_edits_only_the_selected_home_shortcut_or_pin(hold, ui, fw, st, sel, shown):
    Config(fw, SHORTCUT=6, PINNED_APP=b'@games')  # both rows open Games
    st('settings_read').value = 0
    hold.songs_page('home_page', range(2), sel=sel, showlist=False)
    for item, name in zip(ui.kids(hold.list), ('img_rockbox', 'img_pinned')):
        ui.nodes[ui.kids(item)[0]].name = name

    def display(ctx):
        win = ui.window('display_page')
        ui.nodes[ui.child(win, 'scroll_view')].name = 'scroll_view_display'
        fw.fn('ringnav_display', C.c_int, C.c_void_p, C.c_void_p)(win, ctx)

    ui.routes['systemset/display_page'] = display
    assert hold.hold() == STOP
    release = C.create_string_buffer(0x40)
    struct.pack_into('<i', release, EVENT_KEY, KEY_PLAY)
    assert fw.fn('ringnav', C.c_int, C.c_void_p, C.c_void_p)(None, release) == STOP
    view = ui.lookup(ui.top(), 'scroll_view_display', 1)
    ui.click(ui.kids(ui.find(view, 'None'))[0])
    assert ui.top() == hold.page
    assert (fw.fn('ipod_home_shown', C.c_int)(), fw.fn('pinned_shown', C.c_int)()) == shown


@pytest.mark.parametrize('image', ('img_library', 'img_localmusic'))
def test_a_hold_on_homes_library_row_opens_update_library(hold, recs, ui, image):
    hold.songs_page('home_page', [recs(), recs()], sel=1, showlist=False)
    ui.nodes[ui.kids(ui.kids(hold.list)[1])[0]].name = image
    ui.routes['updatemusic_page'] = lambda ctx: ui.window('updatemusic_page')
    assert hold.hold() == STOP
    assert ui.nodes[ui.top()].name == 'updatemusic_page' and hold.menu() is None


def hires_button(hold, page='localmusic_page', **config):
    """Stock's 11 Library buttons, restacked and hidden by the firmware."""
    fw, ui = hold.fw, hold.ui
    Config(fw, HIDEHIRES=0, **config)
    fw.mock('stock_localmusic_trampoline', lambda *_: 0)
    hold.songs_page(page, range(11), showlist=False)
    ui.nodes[hold.list].name = 'scroll_view_localmusic'
    row = ui.kids(hold.list)[5]
    button = ui.kids(row)[0]
    ui.nodes[button].name = '5'
    fw.mock('stock_locale_tr_trampoline', lambda info, key, *_: ui.c(button, 'Hi-Res') if cstr(key) == 'local_hr' else key)
    fw.fn('ringnav_localmusic', C.c_int, C.c_void_p, C.c_void_p)(hold.page, None)
    shown = [r for r in ui.kids(hold.list) if ui.nodes[r].visible]
    for i, item in enumerate(shown):
        ui.place(item, 0, i * 72, 375, 72)
    fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(hold.list, shown.index(row), len(shown))
    C.c_int.from_address(hold.list + O['SCROLL_Y']).value = (shown.index(row) - 1) * 72
    assert ui.handlers(button, EVT_CLICK) == [ui.fn('hires_open')]
    return button


@pytest.mark.parametrize('page', ['localmusic_page', 'home_page'])
@pytest.mark.parametrize('choice, route, cls', [(0, 'localclass_page', 0xf004), (1, 'album_page', 0xf003),
                                                (2, 'allmusic_page', 0xf002)])
def test_hi_res_hold_marks_the_view_and_only_a_pick_saves_it(hold, fw, ui, st, page, choice, route, cls):
    button = hires_button(hold, page, HIRESVIEW=choice)
    views = ['Artists', 'Albums', 'All Songs']
    assert hold.hold() == STOP and hold.menu() == views and hold.title() == 'Hi-Res'
    assert ticked_rows(ui, hold.view()) == [views[choice]] and ui.nodes[hold.view()].props['_ringnav_index'] == choice
    release = C.create_string_buffer(0x40)
    struct.pack_into('<i', release, EVENT_KEY, KEY_PLAY)
    assert fw.fn('ringnav', C.c_int, C.c_void_p, C.c_void_p)(None, release) == STOP
    assert not st('qm_press', C.c_ulonglong).value
    ui.key(hold.dialog, KEY_RETURN)
    assert ui.top() == hold.page and not fw.calls('write_int_config')

    active = fw.var('hires_active', C.c_int)
    opened = []

    def load(ctx):
        opened.append((active.value, C.c_int.from_address(ctx).value if cls == 0xf003 else ctx))
        ui.window(route)
    ui.routes['localmusic/' + route] = load
    ui.click(button)
    assert opened == [(1, cls)] and active.value == 1
    ui.back()
    assert not active.value and ui.top() == hold.page
    pick = (choice + 1) % 3
    hold.choose(views[pick])
    assert [(a[0], cstr(a[1]), cstr(a[2])) for _, a in fw.calls('write_int_config')] == [(pick, 'Q2POD', 'HIRESVIEW')]
    assert ui.top() == hold.page


def test_a_hi_res_hold_opens_nothing_once_its_page_has_changed(hold, ui):
    hires_button(hold)
    assert hold.hold() == STOP
    ui.window('allmusic_page')  # before the menu's pass
    assert hold.menu() is None


def test_play_held_on_another_library_row_than_hi_res_is_stocks(hold, ui, fw):
    button = hires_button(hold)
    shown = [r for r in ui.kids(hold.list) if ui.nodes[r].visible]
    above = shown.index(ui.nodes[button].parent) - 1  # the row at the top of the view
    fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(hold.list, above, len(shown))
    fw.mock('stock_keylong_trampoline', lambda *_: 0x77)
    assert hold.hold() == 0x77 and hold.menu() is None


@pytest.mark.parametrize('config', [{}, {'HIRESVIEW': b'3'}, {'HIRESVIEW': b'bad'}])
def test_hi_res_defaults_to_artists_and_a_failed_open_leaves_no_filter(hold, fw, ui, config):
    ui.click(hires_button(hold, **config))
    assert ui.contexts == [('localmusic/localclass_page', 0xf004)] and not fw.var('hires_active', C.c_int).value


def test_hi_res_keeps_the_previous_view_when_a_pick_cannot_be_saved(hold, fw, ui):
    button = hires_button(hold, HIRESVIEW=1)
    fw.mock('write_int_config', lambda *_: -1)
    hold.choose('Albums')
    assert not fw.calls('write_int_config') and not ui.toasts
    hold.choose('All Songs')
    assert ui.toasts == ['Save failed; settings unchanged']
    ui.click(button)
    assert ui.contexts[-1][0] == 'localmusic/album_page'


def test_hi_res_closes_a_page_that_cannot_clear_its_filter_on_exit(hold, fw, ui):
    button = hires_button(hold, HIRESVIEW=2)
    ui.routes['localmusic/allmusic_page'] = lambda ctx: ui.window('allmusic_page')
    fw.mock('widget_on', lambda *_: 0)
    ui.click(button)
    assert fw.calls('window_manager_close_window_force') and ui.top() == hold.page
    assert not fw.var('hires_active', C.c_int).value


def pressed_shortcut(fw, ui, target, page):
    """Shortcut Gesture with target on the open windows; the stack's names as the page it opens loads."""
    seen = []
    ui.routes['localmusic/' + page] = lambda ctx: seen.append([ui.nodes[w].name for w in ui.stack]) or ui.window(page)
    fw.mock('widget_lookup', lambda w, name, *_: next((x for x in ui.stack if w == ui.wm and ui.nodes[x].name == cstr(name)), 0))
    fw.fn('centre_return_open', None, C.c_void_p, C.c_int)(ui.top(), target)
    return seen


@pytest.mark.parametrize('over', [(), ('playing_page',)])
@pytest.mark.parametrize('target, page', [(1, 'localclass_page'), (2, 'album_page'), (3, 'allmusic_page')])
def test_shortcut_gesture_replaces_an_open_copy_of_its_page(fw, ui, target, page, over):
    """These pages keep their class in one static word each. With two of one open, the first kept its rows and acted on the
    second's list once it was back on top."""
    ui.window('home_page')
    old = ui.window(page)
    for name in over:
        ui.window(name)
    assert pressed_shortcut(fw, ui, target, page) == [['home_page', *over]]
    assert ui.closed == [old] and [ui.nodes[w].name for w in ui.stack] == ['home_page', *over, page]


@pytest.mark.parametrize('target, page, under', [(3, 'allmusic_page', 'localclass_page'), (7, 'playlist_page', 'allmusic_page')])
def test_shortcut_gesture_leaves_other_open_pages_alone(fw, ui, target, page, under):
    ui.window(under)
    assert pressed_shortcut(fw, ui, target, page) == [[under]] and not ui.closed


@pytest.mark.parametrize('cls, field_', [(0xf004, 'artist'), (0xf005, 'composer'), (0xf006, 'genre')])
def test_an_artist_composer_or_genre_row_is_titled_by_its_own_tag(hold, recs, ui, cls, field_):
    rows = [recs(kind=4, **{field_: f'{field_} {i}'}) for i in range(2)]
    hold.songs_page('localclass_page', rows, sel=1, cls=cls)
    hold.hold()
    rated = ['Add to Favourites', 'Rate Artist'] if field_ == 'artist' else []  # artists alone are rated
    assert hold.menu() == ['Play Next', 'Add to Queue', 'Shuffle', *rated, 'Add to Playlist']
    assert hold.title() == f'{field_} 1'


def test_an_artists_favourite_is_kept_by_its_name_and_leaves_its_songs(hold, recs, ui, fw):
    artists = [recs(artist=a, kind=4, id_=i + 1) for i, a in enumerate(('The Beatles', 'Wings'))]
    hold.songs_page('localclass_page', artists, sel=0, cls=0xf004)
    hold.choose('Add to Favourites')
    assert not ui.toasts and '/mnt/data/ringnav-artist-ratings' in hold.card.files
    assert not fw.calls('batch_add_file')  # five hearts puts no song in My Fav
    kept = fw.fn('rate_kept', C.c_int, C.c_int, C.c_uint)
    artist_id = fw.fn('artist_id', C.c_uint, C.c_char_p)
    assert kept(2, artist_id(b'the beatles')) == 5 and kept(1, artist_id(b'The Beatles')) == 0
    hold.hold()
    rows = hold.menu()
    assert 'Remove from Favourites' in rows and 'Rate Artist  ' + '♥' * 5 in rows
    hold.pick('Remove from Favourites')
    assert kept(2, artist_id(b'The Beatles')) == 0 and not fw.calls('deleteMusicFromFav')


def test_an_artist_made_a_favourite_and_taken_back_leaves_each_songs_own_heart(hold, recs, ui, fw):
    """docs/manual/guide.html, Rate an artist: "Its songs stay as they are." An album's go in and out with it."""
    mine, other = song(recs, 1), song(recs, 2)
    answers(hold, fw, 'getMusicBySonger', [mine, other])
    hearted = {mine}
    fw.mock('checkFavExist', lambda r, *_: r in hearted)
    fw.mock('batch_add_file', lambda *_: hearted.update((mine, other)))
    fw.mock('deleteMusicFromFav', lambda r, *_: hearted.discard(r))
    hold.songs_page('localclass_page', [recs(artist='The Beatles', kind=4, id_=1)], cls=0xf004)
    for choice in ('Add to Favourites', 'Remove from Favourites'):
        hold.choose(choice)
        assert hearted == {mine} and not ui.toasts


def test_rate_artist_opens_the_picker_and_rates_that_artist(hold, recs, ui, st, fw):
    artists = [recs(artist=a, kind=4, id_=i + 1) for i, a in enumerate(('The Beatles', 'Wings'))]
    hold.songs_page('localclass_page', artists, sel=1, cls=0xf004)
    hold.choose('Rate Artist')
    assert st('rate_on', C.c_void_p).value == hold.page
    key = fw.fn('rate_key', C.c_int, C.c_void_p, C.c_uint)
    for k in ('KEY_NEXT', 'KEY_NEXT', 'KEY_NEXT', 'KEY_CENTER'):
        assert key(hold.page, O[k])
    hold.hold()
    assert 'Rate Artist  ♥♥♥♡♡' in hold.menu() and hold.title() == 'Wings'


def test_five_hearts_from_rate_artist_and_fewer_again_leave_my_fav_alone(hold, recs, st, fw):
    """docs/internals.md: five is the artist's favourite and leaves its songs alone."""
    answers(hold, fw, 'getMusicBySonger', [song(recs, 1)])
    hold.songs_page('localclass_page', [recs(artist='The Beatles', kind=4, id_=1)], sel=0, cls=0xf004)
    key = fw.fn('rate_key', C.c_int, C.c_void_p, C.c_uint)
    for keys, hearts in ((['KEY_NEXT'] * 5, 5), (['KEY_PREV'], 4)):
        hold.choose('Rate Artist' + ('  ♥♥♥♥♥' if hearts == 4 else ''))
        for k in (*keys, 'KEY_CENTER'):
            assert key(hold.page, O[k])
        assert fw.fn('rate_kept', C.c_int, C.c_int, C.c_uint)(2, fw.fn('artist_id', C.c_uint, C.c_char_p)(b'The Beatles')) == hearts
        assert not fw.calls('batch_add_file') and not fw.calls('deleteMusicFromFav')


def test_an_artist_changed_under_the_picker_is_not_rated(hold, recs, ui, st, fw):
    artists = [recs(artist=a, kind=4, id_=i + 1) for i, a in enumerate(('The Beatles', 'Wings'))]
    hold.songs_page('localclass_page', artists, sel=0, cls=0xf004)
    hold.choose('Rate Artist')
    C.memmove(C.addressof(fw.var('fw_ctx_g_folder_path', C.c_char)), b'/mnt/mmc/x\0', 11)  # browsing moved on
    key = fw.fn('rate_key', C.c_int, C.c_void_p, C.c_uint)
    assert key(hold.page, O['KEY_NEXT']) and key(hold.page, O['KEY_CENTER'])
    assert ui.toasts == ['Artist changed'] and '/mnt/data/ringnav-artist-ratings' not in hold.card.files


def test_unknown_artists_row_has_no_rating(hold, recs, ui):
    hold.songs_page('localclass_page', [recs(artist='Wings', kind=4, id_=1), recs(kind=4, id_=-1)], sel=1, cls=0xf004)
    hold.hold()
    assert hold.menu() == ['Play Next', 'Add to Queue', 'Shuffle', 'Add to Playlist']


# Search's results: a row of the tab on show, held as its Library list's row, read from Search's own list
# (library_lists.c search_rows).
SEARCH_VIEWS = {0xff15: 'scroll_view_track', 0xff16: 'scroll_view_album', 0xff17: 'scroll_view_artist',
                0xff18: 'scroll_view_genre'}
SEARCH_MENUS = {0xff15: ['Play Next', 'Add to Queue', 'Add to Favourites', 'Add to Playlist', 'Go to Album',
                         'Go to Artist', 'Start Selection'],
                0xff16: ['Play Next', 'Add to Queue', 'Shuffle', 'Add to Playlist', 'Go to Artist'],  # no rating
                0xff17: ['Play Next', 'Add to Queue', 'Shuffle', 'Add to Favourites', 'Rate Artist', 'Add to Playlist'],
                0xff18: ['Play Next', 'Add to Queue', 'Shuffle', 'Add to Playlist']}


def search_results(recs, tab):
    """Two results of the tab's, as its stock query's row callback fills them: songs, else type-4 rows of an album
    (its artist and a song's path), an artist or a genre."""
    if tab == 0xff15:
        return [song(recs, i) for i in range(2)]
    if tab == 0xff16:
        return [recs(path='/mnt/mmc/Music/a', album=a, artist='The Beatles', kind=4, id_=i + 1)
                for i, a in enumerate(('Abbey Road', 'Revolver'))]
    tag = 'artist' if tab == 0xff17 else 'genre'
    return [recs(kind=4, id_=i + 1, **{tag: f'{tag} {i}'}) for i in range(2)]


def search_page(hold, fw, ui, records, tab=0xff15, sel=0, noted=None):
    """Search with the tab's rows on show, a row a record of its list, and a query of noted's (the tab's) noted as
    ringnav_search_query notes it."""
    hold.songs_page('search_dialog', records, sel=sel, showlist=False)
    ui.nodes[hold.list].name = SEARCH_VIEWS[tab]
    hold.results = hold.deques.new(records)
    fw.var('fw_ctx_p_deque_searchshowlist', C.c_uint).value = hold.results
    C.memmove(C.addressof(fw.var('fw_ctx_g_historical_record', C.c_char)), b'be\0', 3)
    fw.mock('stock_search_query_trampoline', lambda *_: len(records))
    fw.fn('ringnav_search_query', C.c_int, C.c_int)(noted or tab)
    return hold


@pytest.mark.parametrize('tab', SEARCH_VIEWS)
def test_a_search_results_menu_is_its_library_rows(hold, recs, ui, fw, tab):
    search_page(hold, fw, ui, search_results(recs, tab), tab, sel=1)
    assert hold.hold() == STOP and hold.menu() == SEARCH_MENUS[tab]
    assert hold.title() == {0xff15: 'Song 1', 0xff16: 'Revolver', 0xff17: 'artist 1', 0xff18: 'genre 1'}[tab]


@pytest.mark.parametrize('tab, query, cls', [(0xff15, None, 0xf001), (0xff16, 'getMusicByAlbum', 0xf003),
                                             (0xff17, 'getMusicBySonger', 0xf004), (0xff18, 'getMusicByGenre', 0xf006)])
def test_a_search_results_add_to_queue_loads_its_songs_as_its_library_row(hold, recs, ui, fw, mcl, tab, query, cls):
    songs = [song(recs, i, track=i + 1) for i in range(3)]
    results = search_results(recs, tab)
    if query:
        answers(hold, fw, query, songs)
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = hold.deques.new()
    mcl.type = 1
    loaded = []
    fw.mock('mclLoadPlayList', lambda q, at, cls, *_: loaded.append((list(hold.deques[q]), at, cls)))
    search_page(hold, fw, ui, results, tab)
    hold.choose('Add to Queue')
    assert not ui.toasts and loaded == [(songs if query else results[:1], 0, cls)] and not fw.calls('mclStartPlayer')


def test_a_search_artist_takes_its_songs_by_the_setting_its_query_read(hold, recs, ui, fw, mcl):
    fw.var('fw_ctx_artist_type', C.c_int).value = 1  # Album Artist
    fw.var('fw_ctx_g_artist_type', C.c_int).value = 0  # no Library list loaded since it changed
    songs = [song(recs, i) for i in range(2)]
    answers(hold, fw, 'getMusicByAlbumArtist', songs)
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = hold.deques.new()
    mcl.type = 1
    loaded = []
    fw.mock('mclLoadPlayList', lambda q, at, cls, *_: loaded.append((list(hold.deques[q]), cls)))
    search_page(hold, fw, ui, search_results(recs, 0xff17), 0xff17)
    hold.choose('Add to Queue')
    assert loaded == [(songs, 0xf004)] and not fw.calls('getMusicBySonger')


def test_a_search_songs_add_to_playlist_adds_that_song_not_the_showlists(hold, recs, ui, st, fw):
    """Stock's pick adds the showlist's row at the index, another page's under Search: the song goes as its own."""
    rows, headers = picker(hold, recs, ui, fw)
    lists = Lists(hold, fw)
    results = [song(recs, i) for i in range(3)]
    search_page(hold, fw, ui, results, sel=1)
    fw.var('fw_ctx_p_deque_showlist', C.c_uint).value = hold.deques.new([song(recs, i) for i in range(7, 10)])
    hold.choose('Add to Playlist')
    assert selections(fw) == [] and all(ui.handlers(r, EVT_CLICK) == [ui.fn('qm_playlist_pick')] for r in rows)
    pick(ui, rows[0])
    assert lists.calls == [(0xf001, results[1], 1)] and ui.toasts == ['Added to Playlist']


def test_a_search_hold_reaches_past_the_rows_the_wheel_lists(hold, recs, ui, st, fw):
    search_page(hold, fw, ui, [song(recs, 0)] * 600)
    fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(hold.list, 3, 512)  # the wheel reads MAX_ENTRIES rows
    assert hold.hold() == STOP and hold.menu()[:2] == ['Play Next', 'Add to Queue']
    assert st('qm_idx', C.c_uint).value == 3 and st('qm_rows', C.c_uint).value == 600


@pytest.mark.parametrize('change', ('another tab', 'another list', 'a library update'))
def test_a_search_hold_opens_nothing_on_rows_not_their_querys(hold, recs, ui, fw, change):
    search_page(hold, fw, ui, [song(recs, i) for i in range(3)], noted=0xff16 if change == 'another tab' else None)
    if change == 'another list':
        hold.deques[hold.results].pop()
    if change == 'a library update':
        fw.var('library_gen', C.c_uint).value += 2
    assert hold.hold() == 0 and hold.menu() is None


def test_a_folder_rows_menu(hold, recs, ui, fw):
    rows = [recs(name=n, kind=4) for n in ('Jazz', 'Rock')]
    C.memmove(C.addressof(fw.var('fw_ctx_g_folder_path', C.c_char)), b'/mnt/mmc/Music\0', 15)
    hold.songs_page('folder_page', rows, sel=0)
    hold.hold()
    assert hold.menu() == ['Play Next', 'Add to Queue', 'Shuffle', 'Add to Playlist'] and hold.title() == 'Jazz'


def test_an_artists_albums_tab_holds_as_albums_from_its_own_class(hold, recs, ui, fw):
    struct.pack_into('<I', classinfo(fw), 0, 0xff01)  # load_localartist_list's: g_class_type stays the Artists list's
    albums = [recs(album=a, kind=4, id_=i + 1) for i, a in enumerate(('Help!', 'Revolver'))]
    hold.songs_page('artistinfo_page', albums, sel=0, cls=0xf004)
    answers(hold, fw, 'getMusicByAlbumAndSonger', [song(recs, 0)])
    hold.hold()
    assert hold.menu() == ['Play Next', 'Add to Queue', 'Shuffle', 'Add to Playlist'] and hold.title() == 'Help!'
    hold.pick('Add to Playlist')
    assert ui.contexts[-1] == ('localmusic/playlist_page', 0x10000 | 0xff01)  # the picker, for the tab's class


def test_a_playlist_rows_more_opens_its_dots_page(hold, recs, ui, st, fw, stock_globals):
    p = Playlists(fw, ui, recs)
    p.ring(p.win)  # stock's rows as they are: a set with toolbars
    fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(p.view, 3, 5)  # Import, Export, Gym, then Road Trip
    hold.hold()
    assert hold.menu() == ['Play Next', 'Add to Queue', 'Shuffle', 'Repair Playlist', 'More…'] and hold.title() == 'Road Trip'
    hold.pick('More…')
    assert ui.contexts[-1] == ('localmusic/playlistsmore_page', 1)


@pytest.mark.parametrize('cd_num, repair', [(-1, False), (0, True), (100, True), (101, False)])
def test_repair_playlist_is_a_user_playlist_s_from_cd_num_0_to_100(hold, recs, ui, fw, stock_globals, cd_num, repair):
    p = Playlists(fw, ui, recs)
    struct.pack_into('<i', (C.c_char * 0x60).from_address(p.headers[1]), REC_DISC, cd_num)  # Road Trip's
    p.ring(p.win)
    fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(p.view, 3, 5)  # Import, Export, Gym, then Road Trip
    hold.hold()
    assert hold.menu() == ['Play Next', 'Add to Queue', 'Shuffle'] + ['Repair Playlist'] * repair + ['More…']


def test_repair_playlist_picked_starts_that_playlist_s_repair(hold, recs, ui, fw, stock_globals):
    p = Playlists(fw, ui, recs)
    hold.card.files['/tmp/mmc_add'] = b''  # the card is in
    p.ring(p.win)
    fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(p.view, 3, 5)  # Road Trip, cd_num 2
    hold.choose('Repair Playlist')
    assert fw.var('playlist_repair__rp', Repair).cd == 2 and len(fw.calls('fw_pthread_create')) == 1


def test_repair_playlist_picked_after_the_playlists_changed_repairs_nothing(hold, recs, ui, fw, stock_globals):
    p = Playlists(fw, ui, recs)
    hold.card.files['/tmp/mmc_add'] = b''  # the card is in
    p.ring(p.win)
    fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(p.view, 3, 5)  # Road Trip
    hold.open_menu()
    p.deques[fw.var('fw_ctx_p_deque_playlist', C.c_uint).value].pop(1)  # Road Trip, deleted meanwhile
    hold.pick('Repair Playlist')
    assert ui.toasts == ['Queue unchanged'] and not fw.calls('fw_pthread_create')


@pytest.mark.parametrize('add, menu', [(0, ['Play Next', 'Add to Queue', 'Shuffle', 'Repair Playlist', 'More…']), (1, None)])
def test_the_add_to_playlist_pickers_hold_is_stocks(hold, recs, ui, fw, stock_globals, add, menu):
    """The picker is playlist_page too, its rows a playlist each with its dots over the same playlists: only its
    add mode tells it from the list."""
    p = Playlists(fw, ui, recs, add=add)
    p.ring(p.win)
    rows = len(ui.kids(p.view)) + (not add)  # the list's Import and Export tiles are a row each
    fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(p.view, rows - 2, rows)  # Road Trip
    assert ui.lookup(p.playlist(1), 'img_more1', 0)
    fw.mock('stock_keylong_trampoline', lambda *_: 0x77)
    assert hold.hold() == (0x77 if add else STOP) and hold.menu() == menu


def test_most_playeds_tracks_hold_as_its_songs(hold, recs, ui, st, fw):
    songs = [song(recs, i) for i in range(3)]
    hold.songs_page('mostplayed_page', songs, sel=1, showlist=False, cls=0xf003)  # the Library last listed albums
    st('mp_page', C.c_void_p).value = hold.page
    st('mp_list', C.c_void_p).value = mp = hold.deques.new(songs)
    hold.hold()
    rows = hold.menu()
    assert hold.title() == 'Song 1' and 'Add to Favourites' in rows and 'Add to Playlist' not in rows
    hold.pick('Add to Favourites')
    (cls, kind, tracks, *_), = [a for _, a in fw.calls('batch_add_file')]
    assert (cls, kind, tracks & 0xffffffff) == (0xf001, 0xf00a, mp)  # its own tracks, as songs whatever the Library


@pytest.mark.parametrize('sel, held', [(-1, 0), (0, 0), (1, 1), (4, 2)])  # -1: no turn yet, the first row
def test_a_ratings_list_s_row_held_shuffles_that_list(hold, recs, ui, fw, rates, sel, held):
    hold.songs_page('ratings_page', [song(recs, i) for i in range(6)], sel=sel, showlist=False, cls=0)
    rates('rt_menu', C.c_void_p).value = hold.page
    assert hold.hold() == STOP and ui.pending() == [ui.fn('ratings__rt_shuffle')]
    assert rates('rt_held').value == held and not fw.calls('stock_keylong_trampoline')


def test_the_ratings_menus_rows_after_albums_and_artists_are_its_last_lists(fw):
    assert [fw.fn('ratings__rt_list_of', C.c_int, C.c_int)(row) for row in (0, 1, 4, 5)] == [0, 1, 2, 3]


@pytest.mark.parametrize('sel', [2, 3])  # Albums, Artists
def test_the_ratings_albums_and_artists_rows_held_are_stocks(hold, recs, ui, fw, rates, sel):
    hold.songs_page('ratings_page', [song(recs, i) for i in range(6)], sel=sel, showlist=False, cls=0)
    rates('rt_menu', C.c_void_p).value = hold.page
    fw.mock('stock_keylong_trampoline', lambda *_: 0x77)
    assert hold.hold() == 0x77 and ui.pending() == []
    rates('rt_menu', C.c_void_p).value = 0  # another page than the menu: the same
    hold.songs_page('ratings_page', [song(recs, i) for i in range(5)], sel=0, showlist=False, cls=0)
    assert hold.hold() == 0x77 and ui.pending() == []


@pytest.mark.parametrize('how', ['dark', 'animating', 'touch'])
def test_a_ratings_row_held_dark_animating_or_touched_is_stocks(hold, recs, ui, fw, rates, how):
    hold.songs_page('ratings_page', [song(recs, i) for i in range(6)], sel=1, showlist=False, cls=0)
    rates('rt_menu', C.c_void_p).value = hold.page
    {'dark': lambda: setattr(fw.var('g_backlight_status', C.c_ubyte), 'value', 0),
     'animating': lambda: fw.mock('window_manager_is_animating', lambda *_: 1),
     'touch': lambda: setattr(ui, 'pressed', 1)}[how]()
    fw.mock('stock_keylong_trampoline', lambda *_: 0x77)
    assert hold.hold() == 0x77 and not ui.timers


# What a hold leaves stock.
@pytest.mark.parametrize('how', ['dialog', 'timer', 'picker', 'dark', 'animating', 'touch', 'airplay', 'select mode',
                                 'not a list', 'stream', 'no key', 'rows changed', 'empty queue'])
def test_a_hold_that_isnt_the_menus_is_stocks(hold, recs, ui, st, qm, fw, mcl, how):
    songs = [song(recs, i) for i in range(3)]
    if how in ('not a list', 'rows changed'):
        hold.songs_page('notes_page' if how == 'not a list' else 'allmusic_page', songs)
        if how == 'rows changed':
            hold.deques[fw.var('fw_ctx_p_deque_showlist', C.c_uint).value].append(songs[0])
    else:
        hold.now_playing([] if how == 'empty queue' else songs)
    {'dialog': lambda: setattr(st('qm_dialog', C.c_void_p), 'value', 1),
     'timer': lambda: setattr(qm('qm_timer', C.c_uint), 'value', 5),
     'picker': lambda: setattr(st('qm_playlist', C.c_void_p), 'value', 1),
     'dark': lambda: setattr(fw.var('g_backlight_status', C.c_ubyte), 'value', 0),
     'animating': lambda: fw.mock('window_manager_is_animating', lambda *_: 1),
     'touch': lambda: setattr(ui, 'pressed', 1),
     'airplay': lambda: fw.mock('airplayGetFlag', lambda *_: 2),
     'select mode': lambda: setattr(fw.var('g_navbar_status', C.c_ubyte), 'value', 1),
     'stream': lambda: setattr(mcl, 'type', 0x2000),
     'no key': lambda: ui.press(0x99)}.get(how, lambda: None)()
    fw.mock('stock_keylong_trampoline', lambda *_: 0x77)
    assert hold.hold() == 0x77 and ui.went == [] and not ui.timers


def test_a_hold_on_a_page_with_no_list_is_stocks(hold, ui, fw):
    ui.window('allmusic_page')
    fw.mock('stock_keylong_trampoline', lambda *_: 0x77)
    assert hold.hold() == 0x77 and not ui.timers


@pytest.mark.parametrize('under', ['notes_page', 'wheel_keyboard'])
def test_classic_swallows_a_hold_with_no_menu(fw, ui, st, recs, mcl, under):
    use_set(st, CLASSIC)
    hold = Hold(fw, ui, st, recs, mcl)
    if under == 'notes_page':
        ui.window('notes_page')
    else:
        fw.var('kb_wheel_win', C.c_void_p).value = ui.window('kb_default_t9', 'keyboard')
    assert hold.hold() == STOP and not fw.calls('stock_keylong_trampoline') and st('qm_press', C.c_ulonglong).value == 0x51


def test_another_key_held_is_stocks(hold, recs, fw):
    hold.now_playing([song(recs, i) for i in range(3)])
    fw.mock('stock_keylong_trampoline', lambda *_: 0x77)
    assert hold.hold(KEY_RETURN) == 0x77 and fw.fn('ringnav_keylong', C.c_int, C.c_void_p, C.c_void_p)(None, None) == 0x77


def test_the_rating_pickers_hold_does_nothing(hold, recs, ui, st, fw):
    hold.now_playing([song(recs, i) for i in range(3)])
    st('rate_on', C.c_void_p).value = hold.page
    assert hold.hold() == STOP and not ui.timers and st('qm_press', C.c_ulonglong).value == 0x51


def test_a_menu_whose_record_went_before_it_opened_opens_nothing(hold, recs, ui, mcl):
    hold.now_playing([song(recs, i) for i in range(3)])
    hold.hold()
    mcl.pos = 0
    assert hold.menu() is None and ui.went == []


def test_a_menu_that_opened_something_else_closes_it(hold, recs, ui):
    hold.now_playing([song(recs, i) for i in range(3)])
    ui.routes['dialog/sortselect_dialog'] = lambda ctx: ui.window('msginfo_dialog')
    hold.hold()
    ui.due('qm_open')
    assert [ui.nodes[w].name for w in ui.closed] == ['msginfo_dialog']


def test_a_run_after_the_menu_closed_does_nothing(hold, recs, ui, fw):
    hold.now_playing([song(recs, i) for i in range(3)])
    hold.open_menu()
    ui.click(ui.find(hold.view(), 'Add to Favourites'))
    ui.key(hold.dialog, KEY_RETURN)
    ui.due('qm_run')
    assert not fw.calls('batch_add_file')


def test_a_second_click_before_the_run_is_dropped(hold, recs, ui, fw):
    hold.now_playing([song(recs, i) for i in range(3)])
    hold.open_menu()
    ui.click(ui.find(hold.view(), 'Add to Favourites'))
    ui.click(ui.find(hold.view(), 'View Queue'))
    ui.due('qm_run')
    assert [a[1] for _, a in fw.calls('batch_add_file')] == [0xf00a] and 'playerqueue_page' not in ui.went


# Quick Settings' wheel: a held Play/Pause switches it between brightness and volume.
def test_a_hold_in_quick_settings_switches_the_wheel(fw, ui, st):
    ui.window('statusbar_dialog')
    keylong = fw.fn('ringnav_keylong', C.c_int, C.c_void_p, C.c_void_p)
    event = C.create_string_buffer(0x40)
    struct.pack_into('<i', event, EVENT_KEY, KEY_PLAY)
    assert keylong(None, event) == STOP and keylong(None, event) == STOP
    assert [(a[0], cstr(a[1]), cstr(a[2])) for _, a in fw.calls('write_int_config')] == [(1, 'Q2POD', 'QSVOLUME'), (0, 'Q2POD', 'QSVOLUME')]
    assert not fw.calls('stock_keylong_trampoline')


def test_a_hold_in_quick_settings_names_the_wheel_in_a_toast(fw, ui):
    ui.window('statusbar_dialog')
    keylong = fw.fn('ringnav_keylong', C.c_int, C.c_void_p, C.c_void_p)
    event = C.create_string_buffer(0x40)
    struct.pack_into('<i', event, EVENT_KEY, KEY_PLAY)
    keylong(None, event)
    keylong(None, event)
    assert ui.toasts == ['Wheel: Volume', 'Wheel: Brightness'] and not fw.calls('label_create')


def test_quick_settings_wheel_starts_from_the_saved_choice(fw, ui):
    fw.mock('toolsReadConfig', lambda path, section, key, out, d, *_: C.memmove(out, b'1\0', 2))
    ui.window('statusbar_dialog')
    event = C.create_string_buffer(0x40)
    struct.pack_into('<i', event, EVENT_KEY, KEY_PLAY)
    fw.fn('ringnav_keylong', C.c_int, C.c_void_p, C.c_void_p)(None, event)
    assert [a[0] for _, a in fw.calls('write_int_config')] == [0]


# A press whose release never reached the window manager (stale_heal) and a pull-down left open (quick_poll).
def test_a_press_stuck_past_the_limit_is_aborted_and_released_where_it_was(fw, ui, st):
    page = ui.window('allmusic_page')
    now = [100000]
    fw.mock('time_now_ms', lambda *_: now[0])
    seen: list = []
    fw.mock('widget_dispatch_event_to_target_recursive', lambda w, e, *_: seen.append((w, C.c_int.from_address(e).value)))
    fw.mock('stock_input_trampoline', lambda wm, e, *_: seen.append((wm, C.c_int.from_address(e).value, C.c_int.from_address(e + EVENT_X).value,
                                                                     C.c_int.from_address(e + EVENT_Y).value)))
    st('touch_at', C.c_uint).value, st('touch_x').value, st('touch_y').value = 100000 - O['STALE_TOUCH_MS'], 120, 200
    heal = fw.fn('stale_heal', None)
    heal()
    assert not seen  # nothing pressed
    ui.pressed = 1
    heal()
    assert seen == [(page, EVT_POINTER_ABORT), (ui.wm, EVT_POINTER_UP_BEFORE - 1, 120, 200)]
    heal()
    assert len(seen) == 2 and st('touch_at', C.c_uint).value == 100000  # one try each STALE_TOUCH_MS


def test_a_press_younger_than_the_limit_is_left(fw, ui, st):
    fw.mock('time_now_ms', lambda *_: 100000)
    st('touch_at', C.c_uint).value = 100001 - O['STALE_TOUCH_MS']
    ui.pressed = 1
    fw.fn('stale_heal', None)()
    assert not fw.calls('stock_input_trampoline')


def test_a_stale_press_is_noted_eight_times_a_boot(fw, ui, st):
    card = Card(fw)
    ui.window('allmusic_page')
    fw.mock('time_now_ms', lambda *_: 61000)
    note = fw.fn('input_gates__stale_note', None, C.c_uint)
    for _ in range(9):
        note(5100)
    lines = card.files['/mnt/data/q2-wheel.log'].decode().splitlines()
    assert len(lines) == 8 and lines[0].startswith('== wheel: stale press at 61 s: top=allmusic_page ')
    assert lines[0].endswith(' 5100 ms ago')


def test_a_note_says_whether_the_touch_thread_holds_a_press(fw, ui):
    card = Card(fw)
    loop = C.create_string_buffer(0x80)
    loop[O['LOOP_PRESSED']] = b'\x01'
    fw.mock('main_loop', lambda *_: C.addressof(loop))
    fw.fn('input_gates__stale_note', None, C.c_uint)(6000)
    assert ' thread=1 ' in card.files['/mnt/data/q2-wheel.log'].decode()


def test_a_note_with_no_log_writes_nothing(fw, ui):
    fw.mock('fw_fopen', lambda *_: 0)
    fw.fn('input_gates__stale_note', None, C.c_uint)(5100)
    assert not fw.calls('fw_fputs')


def quick(fw, ui, state, idex=-1, pressed=0):
    top = ui.window('statusbar_dialog')
    ui.nodes[top].props['timer_idex'] = idex
    fw.var('fw_ctx_g_dropdown_menu_state', C.c_int).value = state
    ui.pressed = pressed
    fw.fn('quick_poll', None)()
    return top


@pytest.mark.parametrize('state', [1, 2])
def test_a_pull_down_left_with_its_release_is_handed_one(fw, ui, state):
    top = quick(fw, ui, state)
    assert ui.dispatched == [(top, EVT_POINTER_UP_BEFORE - 1)]


@pytest.mark.parametrize('state, idex, pressed', [(0, -1, 0), (3, -1, 0), (1, 4, 0), (1, -1, 1)])
def test_a_pull_down_moving_or_held_is_left(fw, ui, state, idex, pressed):
    quick(fw, ui, state, idex, pressed)
    assert not ui.dispatched


# Resume: a long track's place, kept each second by the UI loop (resume_poll), and a spoken book's.
RESUME_FILE, PLAYS_FILE = '/mnt/data/ringnav-resume', '/mnt/data/ringnav-plays'
EDGE, SAVE_S = O['RESUME_EDGE_S'], O['RESUME_SAVE_S']


def key_of(path, cue=0):
    """listen_key: the path's FNV-1a, a CUE start mixed in, never 0."""
    key = fnv1a(path.encode()) * 16777619 & 0xffffffff
    if cue:
        key = fnv1a(struct.pack('<i', cue), key)
    return key or 1


def ring(data):
    """The saved places, (key, seconds) most recent first, as RESUME_FILE holds them."""
    pairs = struct.iter_unpack('<Ii', data)
    return [p for p in pairs if p[0]]


class Player:
    """The queue and the player's clock as resume_poll reads them, each poll a second after the last."""
    def __init__(self, fw, mcl, deques=None, card=None):
        self.fw, self.mcl = fw, mcl
        self.deques, self.card = deques or Deques(fw), card or Card(fw)
        self.now, self.sec, self.total, self.status, self.seeks = 50000, 0, 0, 2, []
        fw.mock('time_now_ms', lambda *_: self.now)
        fw.mock('player_playtime_and_length', self.times)
        fw.mock('mclGetPlayStatus', lambda *_: self.status)
        fw.mock('stock_seek_time_trampoline', lambda s, *_: self.seeks.append(C.c_int(s).value))
        fw.mock('fw_time', lambda *_: 1700000000)
        self.poll_fn = fw.fn('resume_poll', None)
        mcl.type = 1

    def times(self, sec, total, *_):
        if self.total <= 0:
            return -1
        C.c_int.from_address(sec).value, C.c_int.from_address(total).value = self.sec, self.total
        return 0

    def play(self, songs, at=0, total=3600):
        self.queue = self.deques.new(songs)
        self.fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = self.queue
        self.mcl.pos, self.total = at, total

    def poll(self, sec=None, step=1000):
        self.now += step
        if sec is not None:
            self.sec = sec
        self.poll_fn()

    def places(self):
        return ring(self.card.files.get(RESUME_FILE, b''))


LONG = '/mnt/mmc/Music/long.flac'


@pytest.fixture
def player(fw, ui, mcl):
    return Player(fw, mcl)


def test_a_long_tracks_place_is_kept_each_minute_of_play(player, recs):
    player.play([recs(path=LONG, title='Long')])
    player.poll(0), player.poll(1)  # the change, then a poll to settle
    for s in range(2, SAVE_S + 1):
        player.poll(s)
    assert player.places() == []  # under a minute's movement
    player.poll(SAVE_S + 1)
    assert player.places() == [(key_of(LONG), SAVE_S + 1)]


@pytest.mark.parametrize('change', ['playing', 'stopped', 'next', 'pending'])
def test_low_battery_keeps_only_the_settled_long_tracks_place(player, recs, fw, st, ui, change):
    player.play([recs(path=LONG), recs(path='/mnt/mmc/next.flac')])
    player.poll(100), player.poll(101), player.poll(120)
    player.sec = 129
    if change == 'next':
        player.mcl.pos = 1
    if change == 'pending':
        st('rs_pending').value = 220
    if change == 'stopped':
        player.status, player.total = 1, 0
    ctx = C.create_string_buffer(b'\0' * 8 + b'msg_autoshutdown')
    fw.fn('ringnav_low_battery', C.c_int, C.c_char_p, C.c_void_p)(b'dialog/msginfo_dialog', ctx)
    assert ui.toasts == ['msg_autoshutdown']
    want = {'playing': 129, 'stopped': 120}.get(change)
    assert player.places() == ([(key_of(LONG), want)] if want else [])


@pytest.mark.parametrize('end', ['ringnav_clean_end', 'ringnav_standby', 'ringnav_reboot', 'ringnav_hand_over'])
@pytest.mark.parametrize('change', ['playing', 'stopped', 'next', 'pending'])
def test_a_clean_end_and_standby_keep_the_settled_long_track_s_place(player, recs, fw, st, end, change):
    """Power-off without a charger, Restart and a takeover end demo with no poll after the stop, so the place is saved
    as they begin: up to a minute was lost, or all of a first play under one."""
    player.play([recs(path=LONG), recs(path='/mnt/mmc/next.flac')])
    player.poll(100), player.poll(101), player.poll(120)
    player.sec = 129
    if change == 'next':
        player.mcl.pos = 1
    if change == 'pending':
        st('rs_pending').value = 220
    if change == 'stopped':
        player.status, player.total = 1, 0
    assert player.places() == []
    fw.fn(end, C.c_int)()
    want = {'playing': 129, 'stopped': 120}.get(change)
    assert player.places() == ([(key_of(LONG), want)] if want else [])


def test_a_clean_end_leaves_a_newer_place_for_a_paused_track(player, recs, fw):
    """A card app's place for the paused song (ringnav_place) came after the pause was saved: it stays."""
    player.play([recs(path=LONG)])
    for _ in range(5):
        player.poll(140)
    player.poll(150), player.poll(150), player.poll(150)
    assert player.places() == [(key_of(LONG), 150)]
    assert fw.fn('ringnav_place', C.c_int, C.c_char_p, C.c_int)(LONG.encode(), 900) == 1
    fw.fn('ringnav_clean_end', None)()
    assert player.places() == [(key_of(LONG), 900)]


def test_a_second_clean_end_reads_no_queue(player, recs, fw):
    """A firmware update's reboot is a clean end of its own, on the update's thread; its dialog's, on the UI thread,
    has saved the place."""
    player.play([recs(path=LONG)])
    player.poll(100), player.poll(101), player.poll(120)
    fw.fn('ringnav_clean_end', None)()
    player.poll(125)  # on since, with no save due
    player.sec, reads = 300, len(fw.calls('player_playtime_and_length'))
    fw.fn('ringnav_clean_end', None)()
    assert player.places() == [(key_of(LONG), 120)] and len(fw.calls('player_playtime_and_length')) == reads


def test_a_short_track_leaves_no_place_at_a_clean_end(player, recs, fw):
    player.play([recs(path='/mnt/mmc/Music/short.flac')], total=200)
    player.poll(60), player.poll(61), player.poll(90)
    fw.fn('ringnav_clean_end', None)()
    assert player.places() == []


def test_a_pause_keeps_the_place_after_two_still_polls(player, recs):
    player.play([recs(path=LONG)])
    player.poll(100), player.poll(101), player.poll(140)
    player.poll(140)
    assert player.places() == []
    player.poll(140)
    assert player.places() == [(key_of(LONG), 140)]


def test_a_track_change_saves_where_it_was_and_coming_back_jumps_there(player, recs):
    long, short = recs(path=LONG), recs(path='/mnt/mmc/Music/short.flac')
    player.play([long, short])
    player.poll(0), player.poll(1)
    player.poll(500)  # a seek: saved
    player.poll(512)
    player.mcl.pos, player.total = 1, 200
    player.poll(0)
    assert player.places() == [(key_of(LONG), 512)]
    player.mcl.pos, player.total = 0, 3600
    player.poll(0), player.poll(0)
    player.poll(0)
    assert player.seeks == []  # not playing yet: a paused resume waits for Play
    player.poll(1)
    assert player.seeks == [512]


def places_file(*pairs, slots=O['RESUME_SLOTS']):
    return b''.join(struct.pack('<Ii', k, s) for k, s in pairs).ljust(8 * slots, b'\0')


@pytest.mark.parametrize('slots', [O['RESUME_SLOTS'], 32])  # 32: earlier releases' ring
def test_a_place_saved_before_a_restart_is_where_the_track_starts(player, recs, slots):
    player.card.files[RESUME_FILE] = places_file((key_of('/x.flac'), 99), (key_of(LONG), 700), slots=slots)
    player.play([recs(path=LONG)])
    player.poll(0), player.poll(0), player.poll(2)
    assert player.seeks == [700]


def test_a_place_near_either_end_is_forgotten(player, recs):
    player.play([recs(path=LONG)], total=3600)
    player.poll(0), player.poll(1), player.poll(600)
    assert player.places() == [(key_of(LONG), 600)]
    player.poll(3600 - EDGE)
    assert player.places() == []


def test_a_place_already_first_writes_nothing(fw, ui, st):
    card = Card(fw)
    keep = fw.fn('resume__spot_keep', None, C.c_uint, C.c_int, C.c_int)
    keep(7, 100, 3600)
    first = card.files[RESUME_FILE]
    card.files.clear()
    keep(7, 100, 3600)
    keep(8, 10, 3600)  # near the start, and nothing kept for it to forget
    assert card.files == {} and ring(first) == [(7, 100)]


def test_a_full_ring_drops_its_oldest_place(fw, ui, st):
    card = Card(fw)
    keep = fw.fn('resume__spot_keep', None, C.c_uint, C.c_int, C.c_int)
    for k in range(1, O['RESUME_SLOTS'] + 2):
        keep(k, 100 + k, 3600)
    kept = ring(card.files[RESUME_FILE])
    assert len(kept) == O['RESUME_SLOTS'] and kept[0] == (O['RESUME_SLOTS'] + 1, 101 + O['RESUME_SLOTS']) and (1, 101) not in kept


def table_saves(fw):
    """Each table's file, a file holding one entry (key 0x100), and a save of key 0x200: (path, old, save, kept), kept
    the keys the file now holds."""
    def pairs(data):
        return [k for k, _ in struct.iter_unpack('<II', data) if k]
    return {
        'plays': (PLAYS_FILE, struct.pack('<II', 0x100, 9).ljust(8 * O['PLAYS_SLOTS'], b'\0'),
                  lambda: fw.fn('resume__play_count', None, C.c_void_p, C.c_uint)(None, 0x200), pairs),
        'places': (RESUME_FILE, places_file((0x100, 500)),
                   lambda: fw.fn('resume__spot_keep', None, C.c_uint, C.c_int, C.c_int)(0x200, 100, 3600), pairs),
        'ratings': ('/mnt/data/ringnav-ratings', struct.pack('<I', 0x100 | 2).ljust(O['RATE_SLOTS'] * 4, b'\0'),
                    lambda: fw.fn('rate_keep', C.c_int, C.c_int, C.c_uint, C.c_int)(0, 0x200, 3),
                    lambda data: [w & ~7 for w in struct.unpack(f'<{len(data) // 4}I', data) if w]),
    }


@pytest.mark.parametrize('table', ['plays', 'places', 'ratings'])
@pytest.mark.parametrize('errno', [24, 23, 12, 13])  # EMFILE, ENFILE, ENOMEM, EACCES: nothing wrong with the file
def test_a_table_unread_for_a_reason_not_the_files_is_never_set_aside(fw, ui, st, table, errno):
    path, old, save, kept = table_saves(fw)[table]
    card = Card(fw, {path: old})
    card.fail_open = errno
    for _ in range(6):
        save()
    assert card.files == {path: old}
    card.fail_open = 0
    save()
    assert sorted(kept(card.files[path])) == [0x100, 0x200]  # read whole once the open works


@pytest.mark.parametrize('table', ['plays', 'places', 'ratings'])
def test_a_table_unreadable_three_saves_running_is_set_aside(fw, ui, st, table):
    path, old, save, kept = table_saves(fw)[table]
    card = Card(fw, {path: old})
    card.fail_open = 5  # EIO: the file itself
    save(), save()
    assert card.files == {path: old}
    save()
    assert card.files[path + '.bad'] == old and kept(card.files[path]) == [0x200]


@pytest.mark.parametrize('table', ['plays', 'places', 'ratings'])
def test_a_second_set_aside_keeps_the_first_copy(fw, ui, st, table):
    path, old, save, kept = table_saves(fw)[table]
    card = Card(fw, {path: old, path + '.bad': b'first'})
    card.fail_open = 5
    save(), save(), save()
    assert card.files[path + '.bad'] == b'first' and kept(card.files[path]) == [0x200]


@pytest.mark.parametrize('table', ['plays', 'places', 'ratings'])
@pytest.mark.parametrize('fault', ['lookup', 'rename'])
def test_a_table_stays_unread_when_setting_it_aside_fails(fw, ui, st, table, fault):
    path, old, save, kept = table_saves(fw)[table]
    card = Card(fw, {path: old})
    card.fail_open = 5  # EIO on reads of the original
    attempted = []

    def access(name, *_):
        if fault == 'lookup' and cstr(name) == path + '.bad':
            attempted.append('lookup')
            card.errno()[0] = 5
            return -1
        return card.access(name)

    def rename(src, dst, *_):
        if fault == 'rename' and cstr(dst) == path + '.bad':
            attempted.append('rename')
            return -1
        return card.rename(src, dst)

    fw.mock('fw_access', access)
    fw.mock('fw_rename', rename)
    save(), save(), save()
    assert attempted == [fault] and card.files == {path: old}
    card.fail_open = 0
    save()
    assert sorted(kept(card.files[path])) == [0x100, 0x200] and path + '.bad' not in card.files


def test_a_track_whose_place_could_not_be_read_is_not_saved_over(player, recs):
    """A ring unread when the track starts: no jump, and no save that play, which would put the new second over the
    book's real place once the ring reads again."""
    old = places_file((key_of(LONG), 700))
    player.card.files[RESUME_FILE], player.card.fail_open = old, 5
    player.play([recs(path=LONG)])
    player.poll(0), player.poll(1)  # the change, then a poll to settle
    player.card.fail_open = 0
    for s in range(2, 130):
        player.poll(s)
    assert player.seeks == [] and player.card.files[RESUME_FILE] == old


def test_a_place_the_ring_could_not_be_read_for_is_not_kept(fw, ui, st):
    """A ring that could not be read is never written over: the next save reads it again."""
    old = places_file((5, 500))
    card = Card(fw, {RESUME_FILE: old})
    keep = fw.fn('resume__spot_keep', None, C.c_uint, C.c_int, C.c_int)
    card.fail_open = 5  # EIO
    keep(7, 100, 3600)
    assert card.files[RESUME_FILE] == old
    card.fail_open = 0
    keep(7, 100, 3600)
    assert ring(card.files[RESUME_FILE]) == [(7, 100), (5, 500)]


def test_a_short_track_keeps_no_place(player, recs):
    player.play([recs(path=LONG)], total=29 * 60)
    player.poll(0), player.poll(1), player.poll(600), player.poll(600), player.poll(600)
    assert player.places() == [] and RESUME_FILE not in player.card.files


@pytest.mark.parametrize('saved', [3600 - EDGE - 1, 3600 - EDGE, 3600, 4200])
def test_resume_checks_the_current_files_end_before_seeking(player, recs, saved):
    old = places_file((key_of(LONG), saved))
    player.card.files[RESUME_FILE] = old
    player.play([recs(path=LONG)], total=3600)
    player.poll(0), player.poll(1)
    player.poll(saved + 1 if saved < 3600 - EDGE else 2)  # the clock follows a successful seek
    assert player.seeks == ([saved] if saved < 3600 - EDGE else [])
    assert player.card.files[RESUME_FILE] == old


def test_a_paused_resume_rechecks_the_length_when_play_starts(player, recs):
    player.card.files[RESUME_FILE] = places_file((key_of(LONG), 4100))
    player.play([recs(path=LONG)], total=5000)
    player.poll(0), player.poll(0)
    player.total = 3600
    player.poll(1), player.poll(2)
    assert player.seeks == []


def test_a_stopped_long_track_started_again_goes_back_to_where_it_stopped(player, recs):
    player.play([recs(path=LONG)])
    player.poll(0), player.poll(1), player.poll(400)
    total = player.total
    player.total, player.status = 0, 1  # stopped
    player.poll()
    player.total, player.status = total, 2
    player.poll(1)
    assert player.seeks == [400]


def test_a_long_track_that_ends_its_queue_keeps_no_place(player, recs):
    """The queue's end stops the player at the track's last second, where its place is forgotten, as at a track
    change. The last minute's save, up to a minute short of the end, used to stay and start the track there after a
    restart."""
    player.play([recs(path=LONG)], total=3600)
    player.poll(0), player.poll(1), player.poll(3540)  # a seek: saved there, 60 s before the end
    for s in range(3541, 3600):
        player.poll(s)
    assert player.places() == [(key_of(LONG), 3540)]
    player.total, player.status = 0, 1  # stopped
    player.poll()
    assert player.places() == []


def test_a_stop_saves_the_second_it_stopped_at(player, recs, fw):
    player.play([recs(path=LONG)])
    player.poll(0), player.poll(1), player.poll(600)
    for s in range(601, 640):
        player.poll(s)
    player.total, player.status = 0, 1
    player.poll()
    assert player.places() == [(key_of(LONG), 639)]
    writes = len(fw.calls('fw_rename'))
    player.poll(), player.poll()
    assert len(fw.calls('fw_rename')) == writes  # still stopped: nothing more is written


def test_a_stop_before_the_saved_place_plays_keeps_it(player, recs):
    player.card.files[RESUME_FILE] = places_file((key_of(LONG), 700))
    player.play([recs(path=LONG)])
    player.poll(0), player.poll(0)  # settled, its jump waiting for it to play
    player.total, player.status = 0, 1
    player.poll()
    assert player.places() == [(key_of(LONG), 700)] and player.seeks == []


def test_a_confirmed_restart_starts_over(player, recs, fw):
    player.play([recs(path=LONG)])
    player.poll(0), player.poll(1), player.poll(400)
    total = player.total
    player.total, player.status = 0, 1
    player.poll()
    fw.fn('resume_restart', None)()
    player.total, player.status = total, 2
    player.poll(1)
    assert player.seeks == []


def test_two_polls_in_a_second_are_one(player, recs):
    player.play([recs(path=LONG)])
    player.poll(0), player.poll(1), player.poll(600)
    player.poll(900, step=999)
    assert player.places() == [(key_of(LONG), 600)]


def test_resume_held_says_whether_starting_over_loses_a_place(player, recs, fw):
    held = fw.fn('resume_held', C.c_int)
    player.play([recs(path=LONG)])
    player.poll(0), player.poll(1), player.poll(400)
    assert held() == 1
    player.sec = 10
    assert held() == 0
    player.total = 0  # stopped: where it was
    assert held() == 1


def test_resume_return_comes_back_to_this_second(player, recs, fw, st):
    player.play([recs(path=LONG)])
    player.poll(0), player.poll(1), player.poll(400)
    fw.fn('resume_return', None)()
    assert (st('rs_go').value, st('rs_go_key', C.c_uint).value) == (400, key_of(LONG))
    player.total = 0
    fw.fn('resume_return', None)()
    assert st('rs_go').value == 400  # stopped: the place it stopped at


BOOK = '/mnt/mmc/Audiobooks/book.m4b'
CHAPTERS = [(0, 600), (600, 1200), (1200, 0)]


def book(recs):
    return [recs(path=BOOK, title=f'Chapter {i + 1}', cue=c, end=e) for i, (c, e) in enumerate(CHAPTERS)]


@pytest.mark.parametrize('place', [600, 900])
def test_resume_needs_the_chapter_that_contains_the_place(hold, recs, place):
    first, _, last = book(recs)
    hold.card.files[RESUME_FILE] = places_file((key_of(BOOK), place))
    hold.songs_page('allmusic_page', [first, last, recs(path=BOOK)])
    hold.hold()
    assert 'Resume' not in hold.menu()


def test_resume_waits_for_the_first_chapter_even_if_the_whole_file_is_playing(hold, recs, fw, mcl):
    chapters = book(recs)
    p = Player(fw, mcl, hold.deques, hold.card)
    p.play([recs(path=BOOK)])
    p.poll(0), p.poll(1)
    fw.fn('ringnav_place', C.c_int, C.c_char_p, C.c_int)(BOOK.encode(), 400)
    hold.songs_page('allmusic_page', chapters)
    hold.choose('Resume')
    p.poll(2)  # the old queue still playing
    assert p.seeks == []
    p.play(chapters, total=600)
    p.poll(0), p.poll(1)
    assert p.seeks == [400]


def test_a_preview_of_the_first_chapter_keeps_the_whole_books_place(player, recs):
    player.play([recs(path=BOOK), book(recs)[0]])
    player.poll(0), player.poll(1), player.poll(900), player.poll(910)
    player.mcl.pos, player.total = 1, 600
    player.poll(0), player.poll(1), player.poll(15)
    assert player.places() == [(key_of(BOOK), 910)]
    player.mcl.pos, player.total = 0, 3600
    player.poll(0), player.poll(1)
    assert player.seeks == [910]


def test_a_checkpoint_during_the_switch_to_the_first_chapter_leaves_the_place_alone(player, recs, fw):
    player.play([recs(path=BOOK), book(recs)[0]])
    player.poll(0), player.poll(1), player.poll(900)
    player.mcl.pos, player.sec, player.total = 1, 0, 600
    fw.fn('resume_checkpoint', None)()
    assert player.places() == [(key_of(BOOK), 900)]


@pytest.mark.parametrize('at, offset, seeks', [(1, 499, [499]), (1, 500, []), (2, 469, [469]), (2, 470, []), (2, 501, [])])
def test_resume_rechecks_the_chapters_length_when_it_plays(hold, recs, fw, mcl, at, offset, seeks):
    chapters = book(recs)
    hold.card.files[RESUME_FILE] = places_file((key_of(BOOK), CHAPTERS[at][0] + offset))
    hold.songs_page('allmusic_page', chapters)
    p = Player(fw, mcl, hold.deques, hold.card)
    hold.choose('Resume')
    p.play(chapters, at=at, total=500)
    p.poll(90), p.poll(90), p.poll(0)  # the old time, then the new track waiting for Play
    assert p.seeks == []
    p.poll(1)
    assert p.seeks == seeks


@pytest.mark.parametrize('place, at, offset', [(600, 1, 0), (900, 1, 300), (1200, 2, 0)])
def test_resume_on_a_books_chapter_plays_from_the_saved_place(hold, recs, ui, st, fw, mcl, place, at, offset):
    chapters = book(recs)
    hold.card.files[RESUME_FILE] = places_file((key_of(BOOK), place))
    hold.songs_page('allmusic_page', chapters, sel=0)
    hold.hold()
    assert hold.menu()[0] == 'Resume'
    played = []
    ui.routes['playing_page'] = lambda ctx: played.append((list(hold.deques[C.c_void_p.from_address(ctx).value]),
                                                         C.c_int.from_address(ctx + 8).value, C.c_int.from_address(ctx + 12).value))
    p = Player(fw, mcl, hold.deques, hold.card)
    hold.pick('Resume')
    assert played == [(chapters, at, 0xf001)]
    assert (st('rs_go').value, st('rs_go_key', C.c_uint).value) == (offset, key_of(BOOK, CHAPTERS[at][0]))
    p.play(chapters, at=at, total=600)
    p.poll(0), p.poll(0)
    assert p.seeks == []
    p.poll(1)
    assert p.seeks == ([offset] if offset else [])


def test_resume_plays_the_lists_songs_alone_from_the_saved_chapter(hold, recs, ui, st, fw):
    chapters = book(recs)
    hold.card.files[RESUME_FILE] = places_file((key_of(BOOK), 900))
    fw.var('fw_ctx_g_folder_path', C.c_char * 1024).value = BOOK.rsplit('/', 1)[0].encode()
    hold.songs_page('folder_page', [recs(name='Extras', kind=4), *chapters], sel=1, cls=1)
    assert hold.hold() == STOP
    assert hold.menu()[0] == 'Resume'
    played = []
    ui.routes['playing_page'] = lambda ctx: played.append((list(hold.deques[C.c_void_p.from_address(ctx).value]),
                                                         C.c_int.from_address(ctx + 8).value))
    hold.pick('Resume')
    assert played == [(chapters, 1)]  # the folder left out, so the place's index still names its chapter
    assert (st('rs_go').value, st('rs_go_key', C.c_uint).value) == (300, key_of(BOOK, 600))


def test_resume_with_its_place_gone_says_so(hold, recs, ui, st):
    chapters = book(recs)
    hold.card.files[RESUME_FILE] = places_file((key_of(BOOK), 900))
    hold.songs_page('allmusic_page', chapters, sel=0)
    hold.open_menu()
    C.memset(C.addressof(st('spots')), 0, 8 * O['RESUME_SLOTS'])  # the book finished since
    hold.pick('Resume')
    assert ui.toasts == ['Queue unchanged'] and 'playing_page' not in ui.went


def test_a_resume_rows_chapter_that_never_came_is_forgotten(player, recs, st, fw):
    chapters = book(recs)
    fw.fn('resume_when_playing', None, C.c_uint, C.c_int, C.c_int)(key_of(BOOK, 600), 1200, 300)
    player.play(chapters, at=1, total=600)
    player.now += 8001
    player.poll(0), player.poll(0), player.poll(1)
    assert player.seeks == [] and st('rs_go_key', C.c_uint).value == 0


def test_a_books_chapter_keeps_the_books_place_past_its_first_seconds(player, recs):
    player.play(book(recs), at=1, total=600)
    player.poll(0), player.poll(1)
    player.poll(EDGE - 1)
    player.poll(EDGE - 1), player.poll(EDGE - 1)
    assert player.places() == []  # a chapter's start leaves the book's place alone
    player.poll(EDGE + 70)
    assert player.places() == [(key_of(BOOK), 600 + EDGE + 70)]


def test_a_music_cue_image_is_left_alone(player, recs):
    player.play([recs(path='/mnt/mmc/Music/live.flac', cue=600, end=4800)], total=4200)
    player.poll(0), player.poll(1), player.poll(900), player.poll(900), player.poll(900)
    assert player.places() == []


@pytest.mark.parametrize('end, seeks', [(0, []), (600, [700])])
def test_the_chapters_page_suppresses_a_jump_only_on_the_same_track(player, recs, st, end, seeks):
    player.card.files[RESUME_FILE] = places_file((key_of(BOOK), 700))
    player.play([recs(path=BOOK)])
    st('ch_key', C.c_uint).value, st('ch_end').value = key_of(BOOK), end
    player.poll(0), player.poll(0), player.poll(1)
    assert player.seeks == seeks


def test_a_book_stopped_after_a_chapter_pick_comes_back_to_where_it_stopped(player, recs, st):
    player.play([recs(path=LONG)])
    player.poll(0), player.poll(0)
    st('ch_key', C.c_uint).value = key_of(LONG)  # a chapter picked at 20 minutes
    player.poll(1200), player.poll(1300)
    total, player.total, player.status = player.total, 0, 1  # stopped
    player.poll()
    player.total, player.status = total, 2
    player.poll(1)
    assert player.seeks == [1300]


def test_a_book_left_for_a_moment_after_a_chapter_pick_comes_back_to_its_place(player, recs, st):
    """Next, then Previous before the other song has settled."""
    player.play([recs(path=LONG), recs(path='/mnt/mmc/next.flac')])
    player.poll(0), player.poll(0)
    st('ch_key', C.c_uint).value = key_of(LONG)
    player.poll(1200), player.poll(1300)
    player.mcl.pos = 1
    player.poll(0)
    player.mcl.pos = 0
    player.poll(0), player.poll(0), player.poll(1)
    assert player.seeks == [1300]


def test_a_stop_before_a_picked_book_settled_leaves_its_saved_place(player, recs, st):
    player.card.files[RESUME_FILE] = places_file((key_of(LONG), 700))
    player.play([recs(path=LONG)])
    player.poll(0)
    st('ch_key', C.c_uint).value = key_of(LONG)
    total, player.total, player.status = player.total, 0, 1  # stopped within a second of the pick
    player.poll()
    player.total, player.status = total, 2
    player.poll(0), player.poll(1)
    assert player.seeks == [700]


# Listens: a play count (Most Played) and a scrobble once half the track (or LISTEN_MAX_S) is heard.
LISTEN_MAX_S, LISTEN_MIN_S = O['LISTEN_MAX_S'], O['LISTEN_MIN_S']


def plays(data):
    return [p for p in struct.iter_unpack('<II', data) if p[0]]


def test_a_long_track_stopped_in_its_first_seconds_starts_again_from_its_start(player, recs):
    player.play([recs(path=LONG)])
    player.poll(0), player.poll(1), player.poll(20)
    total, player.total, player.status = player.total, 0, 1  # stopped
    player.poll()
    player.total, player.status = total, 2
    player.poll(1), player.poll(2)
    assert player.seeks == []


def test_a_gap_in_the_players_time_is_no_stop_to_come_back_from(player, recs):
    """player_playtime_and_length has none while stock loads or seeks, still playing: a restart from Now Playing stays
    at the start."""
    player.play([recs(path=LONG)])
    player.poll(0), player.poll(1), player.poll(400)
    total, player.total = player.total, 0
    player.poll()
    player.total = total
    player.poll(1), player.poll(2)
    assert player.seeks == []


def test_a_long_track_already_scrubbed_on_is_not_taken_back_to_its_place(player, recs):
    player.card.files[RESUME_FILE] = places_file((key_of(LONG), 900))
    player.play([recs(path=LONG)])
    player.poll(0)
    player.poll(1500), player.poll(1501)  # a scrub before the place was read
    assert player.seeks == []


@pytest.mark.parametrize('row, seconds, kept', [('20', 1199, False), ('20', 1200, True), ('0', 3600, False)])  # 0: Off
def test_resume_songs_keeps_the_place_of_a_song_as_long_as_its_row_says(player, recs, fw, row, seconds, kept):
    Config(fw, RESUMEMIN=row)
    player.play([recs(path=LONG)], total=seconds)
    for s in (0, 1, 2, 100, 101):
        player.poll(s)
    assert player.places() == ([(key_of(LONG), 100)] if kept else [])


def test_half_a_song_heard_counts_a_play_and_scrobbles_it(player, recs):
    r = recs(path='/mnt/mmc/Music/a.flac', title='Help!', artist='The Beatles', album='Help!', track=1)
    player.play([r], total=200)
    for s in range(0, 101):  # heard from the second poll on, a second a poll: 99 s
        player.poll(s)
    assert PLAYS_FILE not in player.card.files
    player.poll(101)
    assert plays(player.card.files[PLAYS_FILE]) == [(key_of('/mnt/mmc/Music/a.flac'), 1)]
    log = player.card.files['/mnt/mmc/.q2/data/scrobbler.log'].decode()
    assert log.startswith('#AUDIOSCROBBLER/1.1\n#TZ/UTC\n') and log.count('#AUDIOSCROBBLER') == 1
    assert log.splitlines()[-1] == f'The Beatles\tHelp!\tHelp!\t1\t200\tL\t{1700000000 - 100}\t'  # started: now less heard


def test_a_folder_row_s_song_scrobbles_the_file_s_own_tags(fw, player, recs):
    """Issue #7: a folder play's record carries no tags, the file's are what the player read."""
    info = fw.var('fw_ctx_g_play_id3_info', C.c_char * 2716)
    for at, value in ((0, b'/mnt/mmc/c.flac'), (O['ID3_TITLE'], b'Dear Boy'), (O['ID3_ARTIST'], b'Paul McCartney'),
                      (O['ID3_ALBUM'], b'Ram'), (O['ID3_ALBUM'] + O['MUSIC_INFO_ALBUM_ARTIST'], b'Various Artists')):
        C.memmove(C.addressof(info) + at, value + b'\0', len(value) + 1)
    player.play([recs(path='/mnt/mmc/c.flac')], total=200)
    for s in range(0, 102):
        player.poll(s)
    assert player.card.files['/mnt/mmc/.q2/data/scrobbler.log'].decode().splitlines()[-1].startswith('Paul McCartney\tRam\tDear Boy\t')


@pytest.mark.parametrize('takes', (True, False))
def test_only_a_listen_the_card_takes_counts_for_an_upload(fw, player, recs, takes):
    log = '/mnt/mmc/.q2/data/scrobbler.log'

    def fclose(f, *_):  # a full card: the log's close fails
        refused = not takes and player.card.open[f][0] == log
        return player.card.fclose(f) or -refused
    fw.mock('fw_fclose', fclose)
    player.play([recs(path='/mnt/mmc/Music/a.flac', artist='A')], total=200)
    for s in range(0, 102):
        player.poll(s)
    assert PLAYS_FILE in player.card.files and (log in player.card.files) == takes
    assert fw.var('scrobble_ui__sa', C.c_uint).value == takes  # pending, the struct's first field


def test_a_seek_is_not_heard(player, recs):
    player.play([recs(path='/mnt/mmc/Music/a.flac', artist='A')], total=200)
    player.poll(0), player.poll(1), player.poll(150), player.poll(151)
    assert PLAYS_FILE not in player.card.files


def test_a_long_song_counts_after_listen_max(player, recs):
    player.play([recs(path=LONG, artist='A')], total=3600)
    for s in range(0, LISTEN_MAX_S + 1):
        player.poll(s)
    assert PLAYS_FILE not in player.card.files
    player.poll(LISTEN_MAX_S + 1)
    assert plays(player.card.files[PLAYS_FILE]) == [(key_of(LONG), 1)]


def test_a_song_too_short_never_counts(player, recs):
    player.play([recs(path='/mnt/mmc/Music/a.flac', artist='A')], total=LISTEN_MIN_S)
    for s in range(LISTEN_MIN_S):
        player.poll(s)
    assert PLAYS_FILE not in player.card.files


def test_a_podcast_is_never_counted(player, recs, ui):
    player.play([recs(path='/mnt/mmc/Podcasts/ep.mp3', artist='A')], total=200)
    for s in range(150):
        player.poll(s)
    assert PLAYS_FILE not in player.card.files and '/mnt/mmc/.q2/data/scrobbler.log' not in player.card.files


def counted(player, path):
    """path played to its counted half."""
    player.play([player.recs(path=path, artist='A')], total=100)
    for s in range(60):
        player.poll(s)


@pytest.mark.parametrize('at_read', [False, True])  # EIO at the open, or at the read (ferror)
def test_counts_that_could_not_be_read_are_never_written_over(fw, player, recs, at_read):
    old = struct.pack('<II', key_of('/mnt/mmc/Music/old.flac'), 9).ljust(8 * O['PLAYS_SLOTS'], b'\0')
    player.card.files[PLAYS_FILE], player.recs, failing = old, recs, [True]
    if at_read:
        fw.mock('fw_ferror', lambda *_: failing[0])
    else:
        player.card.fail_open = 5
    counted(player, '/mnt/mmc/Music/a.flac')
    assert player.card.files[PLAYS_FILE] == old
    failing[0], player.card.fail_open = False, 0  # read again at the next count
    counted(player, '/mnt/mmc/Music/b.flac')
    assert plays(player.card.files[PLAYS_FILE]) == [(key_of('/mnt/mmc/Music/b.flac'), 1), (key_of('/mnt/mmc/Music/old.flac'), 9)]


def test_a_failed_play_count_write_retries_at_a_clean_end(fw, player, recs):
    player.recs = recs
    player.card.fail_rename = True
    counted(player, '/mnt/mmc/Music/a.flac')
    assert PLAYS_FILE not in player.card.files
    player.card.fail_rename = False
    fw.fn('ringnav_clean_end', None)()
    assert plays(player.card.files[PLAYS_FILE]) == [(key_of('/mnt/mmc/Music/a.flac'), 1)]


def test_a_short_counts_file_keeps_what_it_holds(player, recs):
    player.card.files[PLAYS_FILE], player.recs = struct.pack('<II', key_of('/mnt/mmc/Music/old.flac'), 9), recs
    counted(player, '/mnt/mmc/Music/a.flac')
    assert plays(player.card.files[PLAYS_FILE]) == [(key_of('/mnt/mmc/Music/a.flac'), 1), (key_of('/mnt/mmc/Music/old.flac'), 9)]


@pytest.mark.parametrize('start, end', [(0, 60), (0, 10), (35, 45)])
def test_a_private_listen_skips_most_played_and_the_log_but_a_later_repeat_counts(player, recs, fw, st, start, end):
    log = '/mnt/mmc/.q2/data/scrobbler.log'
    player.play([recs(path='/mnt/mmc/Music/a.flac', artist='A')], total=100)
    for sec in range(60):
        st('private_session').value = start <= sec < end
        player.poll(sec)
    assert log not in player.card.files and PLAYS_FILE not in player.card.files
    assert fw.var('scrobble_ui__sa', C.c_uint).value == 0

    st('private_session').value = 0
    for sec in range(60):
        player.poll(sec)
    assert player.card.files[log].count(b'A\t') == 1
    assert plays(player.card.files[PLAYS_FILE]) == [(key_of('/mnt/mmc/Music/a.flac'), 1)]
    assert fw.var('scrobble_ui__sa', C.c_uint).value == 1


@pytest.mark.parametrize('total, last', [(100, 59), (31, 30), (31, 29), (32, 30)])
def test_a_repeat_counts_again(player, recs, total, last):
    player.play([recs(path='/mnt/mmc/Music/a.flac', artist='A')], total=total)
    for _ in range(2):
        for s in range(last + 1):
            player.poll(s)
    assert plays(player.card.files[PLAYS_FILE]) == [(key_of('/mnt/mmc/Music/a.flac'), 2)]
    assert player.card.files['/mnt/mmc/.q2/data/scrobbler.log'].count(b'A\t') == 2


def test_a_podcast_between_short_plays_of_one_song_starts_a_new_listen(player, recs):
    song = '/mnt/mmc/Music/a.flac'
    for name in (song, '/mnt/mmc/Podcasts/ep.mp3', song):
        player.play([recs(path=name, artist='A')], total=100)
        for s in range(28):
            player.poll(s)
    assert PLAYS_FILE not in player.card.files and '/mnt/mmc/.q2/data/scrobbler.log' not in player.card.files


def test_a_seek_to_the_start_at_30_seconds_of_a_longer_song_keeps_the_listen(player, recs):
    player.play([recs(path='/mnt/mmc/Music/a.flac', artist='A')], total=100)
    for s in list(range(31)) + list(range(22)):  # 29 s before the seek, then 21 s
        player.poll(s)
    assert plays(player.card.files[PLAYS_FILE]) == [(key_of('/mnt/mmc/Music/a.flac'), 1)]
    assert player.card.files['/mnt/mmc/.q2/data/scrobbler.log'].count(b'A\t') == 1


def test_scrobble_percent_sends_at_its_share(player, recs, fw):
    fw.mock('toolsReadConfig', lambda path, section, key, out, d, *_: C.memmove(out, b'90\0', 3) if cstr(key) == 'PERCENT' else 0)
    player.play([recs(path='/mnt/mmc/Music/a.flac', artist='A')], total=202)
    for s in range(0, 181):
        player.poll(s)
    assert '/mnt/mmc/.q2/data/scrobbler.log' not in player.card.files and PLAYS_FILE in player.card.files
    player.poll(181)
    assert '/mnt/mmc/.q2/data/scrobbler.log' in player.card.files  # 90% of all but its last 2 s


def test_an_untagged_song_counts_but_isnt_scrobbled(player, recs):
    player.play([recs(path='/mnt/mmc/Music/a.flac')], total=100)
    for s in range(60):
        player.poll(s)
    assert PLAYS_FILE in player.card.files and '/mnt/mmc/.q2/data/scrobbler.log' not in player.card.files


def test_a_clock_never_set_isnt_scrobbled(player, recs, fw):
    fw.mock('fw_time', lambda *_: 1000)
    player.play([recs(path='/mnt/mmc/Music/a.flac', artist='A')], total=100)
    for s in range(60):
        player.poll(s)
    assert '/mnt/mmc/.q2/data/scrobbler.log' not in player.card.files


def test_album_artist_scrobbles_in_the_artists_place_when_asked(player, recs, fw):
    fw.mock('toolsReadConfig', lambda path, section, key, out, d, *_: C.memmove(out, b'1\0', 2) if cstr(key) == 'ALBUM_ARTIST' else 0)
    player.play([recs(path='/mnt/mmc/Music/a.flac', title='T', artist='A feat. B', album_artist='A')], total=100)
    for s in range(60):
        player.poll(s)
    assert player.card.files['/mnt/mmc/.q2/data/scrobbler.log'].decode().splitlines()[-1].startswith('A\t')


def test_a_song_with_no_album_artist_scrobbles_its_artist_though_the_other_was_asked(player, recs, fw):
    fw.mock('toolsReadConfig', lambda path, section, key, out, d, *_: C.memmove(out, b'1\0', 2) if cstr(key) == 'ALBUM_ARTIST' else 0)
    player.play([recs(path='/mnt/mmc/Music/a.flac', title='T', artist='A feat. B')], total=100)
    for s in range(60):
        player.poll(s)
    assert player.card.files['/mnt/mmc/.q2/data/scrobbler.log'].decode().splitlines()[-1].startswith('A feat. B\t')


CREDIT = '、'.join(['高坂穂乃果(CV.新田恵海)'] * 9).encode()  # 312 bytes: stock keeps 255 of a tag, inside 乃


@pytest.mark.parametrize('artist, album, title, logged', [
    (CREDIT[:255], '', 'Song', [CREDIT[:255].decode('utf-8', 'ignore').encode(), b'', b'Song']),
    # three long names: the line's room ends the title, inside a character
    ('a' * 300, 'b' * 300, '音' * 100, [b'a' * 300, b'b' * 300, '音'.encode() * 49]),
], ids=['a tag stock cut', 'the line full'])
def test_a_name_cut_inside_a_character_is_logged_without_it(player, recs, artist, album, title, logged):
    player.play([recs(path='/mnt/mmc/Music/a.flac', title=title, artist=artist, album=album)], total=100)
    for s in range(60):
        player.poll(s)
    line = player.card.files['/mnt/mmc/.q2/data/scrobbler.log'].splitlines()[-1]
    assert line.split(b'\t')[:3] == logged
    line.decode('utf-8')  # the whole line: AudioScrobbler's log is UTF-8, for any uploader


def test_a_tab_in_a_tag_stays_one_field(player, recs):
    player.play([recs(path='/mnt/mmc/Music/a.flac', title='a\tb', artist='x\ny')], total=100)
    for s in range(60):
        player.poll(s)
    assert player.card.files['/mnt/mmc/.q2/data/scrobbler.log'].decode().splitlines()[-1].split('\t')[:3] == ['x y', '', 'a b']


def test_a_counted_song_joins_most_played_kept_tracks_unless_its_page_shows(player, recs, st, fw, lists):
    a, b = recs(path='/mnt/mmc/Music/a.flac'), recs(path='/mnt/mmc/Music/b.flac')
    kept = player.deques.new([a])
    st('mp_list', C.c_void_p).value = kept
    player.play([b], total=100)
    for s in range(60):
        player.poll(s)
    assert player.deques[kept] == [a, b]
    st('mp_page', C.c_void_p).value = 1
    player.play([recs(path='/mnt/mmc/Music/c.flac')], total=100)
    for s in range(60):
        player.poll(s)
    assert len(player.deques[kept]) == 2 and lists('mp_gen', C.c_uint).value == ~fw.var('library_gen', C.c_uint).value & 0xffffffff


def test_a_song_most_played_has_already_joins_it_no_second_time(player, recs, st, lists):
    a, b = recs(path='/mnt/mmc/Music/a.flac'), recs(path='/mnt/mmc/Music/b.flac')
    kept = player.deques.new([a, b])
    st('mp_list', C.c_void_p).value = kept
    for again in (a, b, a):
        player.play([again], total=100)
        for s in range(60):
            player.poll(s)
    assert sorted(player.deques[kept]) == sorted([a, b])
    assert plays(player.card.files[PLAYS_FILE]) == [(key_of('/mnt/mmc/Music/a.flac'), 2), (key_of('/mnt/mmc/Music/b.flac'), 1)]


def test_a_full_table_replaces_the_least_played_least_recent(player, recs, st):
    table = (C.c_uint * (2 * O['PLAYS_SLOTS'])).from_address(C.addressof(st('plays')))
    for i in range(O['PLAYS_SLOTS']):
        table[2 * i], table[2 * i + 1] = 1000 + i, 1 if i == 7 or i == 300 else 2
    st('plays_read', C.c_uint).value = 1
    player.play([recs(path='/mnt/mmc/Music/a.flac')], total=100)
    for s in range(60):
        player.poll(s)
    got = plays(player.card.files[PLAYS_FILE])
    assert got[0] == (key_of('/mnt/mmc/Music/a.flac'), 1) and (1000 + 300, 1) not in got and (1000 + 7, 1) in got


def test_new_songs_count_into_a_table_full_of_songs_played_twice(player, recs, st):
    """Every slot holds a song played twice: an album new to the table, played through three times, keeps
    three plays a song. The newest song was then the least played, so each new song replaced the one before
    it and only the last kept a play."""
    table = (C.c_uint * (2 * O['PLAYS_SLOTS'])).from_address(C.addressof(st('plays')))
    for i in range(O['PLAYS_SLOTS']):
        table[2 * i], table[2 * i + 1] = 1000 + i, 2
    st('plays_read', C.c_uint).value = 1
    album = [f'/mnt/mmc/Music/New/{k:02}.flac' for k in range(1, 11)]
    songs = [recs(path=path) for path in album]
    for _ in range(3):
        for r in songs:
            player.play([r], total=100)
            for s in range(60):
                player.poll(s)
    got = dict(plays(player.card.files[PLAYS_FILE]))
    assert [got.get(key_of(path)) for path in album] == [3] * 10


@pytest.mark.parametrize('at, gone', [(O['PLAYS_FRESH'] - 1, O['PLAYS_SLOTS'] - 2), (O['PLAYS_FRESH'], O['PLAYS_FRESH'])])
def test_a_full_table_never_replaces_one_of_the_last_counted(player, recs, st, at, gone):
    """Songs played twice fill the table, one played once is at `at` and a favourite (9 plays) is last. Just
    inside the PLAYS_FRESH counted last, the single play stays and the furthest back song played twice goes,
    the one before the favourite; at PLAYS_FRESH the single play is outside them, the lowest, and goes."""
    table = (C.c_uint * (2 * O['PLAYS_SLOTS'])).from_address(C.addressof(st('plays')))
    for i in range(O['PLAYS_SLOTS']):
        table[2 * i], table[2 * i + 1] = 1000 + i, 1 if i == at else 2
    table[2 * O['PLAYS_SLOTS'] - 1] = 9  # the favourite, counted longest ago
    st('plays_read', C.c_uint).value = 1
    player.play([recs(path='/mnt/mmc/Music/a.flac')], total=100)
    for s in range(60):
        player.poll(s)
    got = plays(player.card.files[PLAYS_FILE])
    keys = [k for k, _ in got]
    assert got[0] == (key_of('/mnt/mmc/Music/a.flac'), 1) and len(got) == O['PLAYS_SLOTS']
    assert 1000 + gone not in keys and (1000 + O['PLAYS_SLOTS'] - 1, 9) in got


def test_a_played_song_moving_out_of_the_table_marks_most_played_stale(player, recs, st, fw, lists):
    a = recs(path='/mnt/mmc/Music/a.flac')
    table = (C.c_uint * (2 * O['PLAYS_SLOTS'])).from_address(C.addressof(st('plays')))
    for i in range(O['PLAYS_SLOTS']):
        table[2 * i], table[2 * i + 1] = 1000 + i, 2
    last = O['PLAYS_SLOTS'] - 1  # the least played, counted longest ago: shown by Most Played
    table[2 * last], table[2 * last + 1] = key_of('/mnt/mmc/Music/a.flac'), 1
    st('plays_read', C.c_uint).value = 1
    st('mp_list', C.c_void_p).value = player.deques.new([a])
    player.play([recs(path='/mnt/mmc/Music/b.flac')], total=100)
    for s in range(60):
        player.poll(s)
    assert lists('mp_gen', C.c_uint).value == ~fw.var('library_gen', C.c_uint).value & 0xffffffff


# Stock Shuffle's pick and a pending Play next (ringnav_shuffle, shuffle_forced).
def rec_hash(fw, r):
    return fw.fn('rec_hash', C.c_uint, C.c_void_p)(r)


def shuffle_queue(fw, recs, n=4):
    deques = Deques(fw)
    songs = [recs(path=f'/mnt/mmc/{i}.flac') for i in range(n)]
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = deques.new(songs)
    return deques, songs


def test_a_play_next_held_for_stocks_shuffle_plays_next_once(fw, recs, mcl, st):
    deques, songs = shuffle_queue(fw, recs)
    st('qm_forced', C.c_uint).value, st('qm_forced_hash', C.c_uint).value = 3, rec_hash(fw, songs[2])
    fw.mock('mcl_shuffle_pick', lambda forward, *_: setattr(mcl, 'pos', 1) or 0x10)
    shuffle = fw.fn('ringnav_shuffle', C.c_int, C.c_int)
    assert shuffle(1) == 0x10 and mcl.pos == 2 and st('qm_forced', C.c_uint).value == 0
    assert shuffle(1) == 0x10 and mcl.pos == 1  # stock's own pick after it


def test_a_play_next_whose_track_moved_is_dropped(fw, recs, mcl, st):
    deques, songs = shuffle_queue(fw, recs)
    st('qm_forced', C.c_uint).value, st('qm_forced_hash', C.c_uint).value = 3, rec_hash(fw, songs[1])
    assert fw.fn('shuffle_forced', C.c_int)() == -1
    fw.mock('mcl_shuffle_pick', lambda forward, *_: setattr(mcl, 'pos', 3))
    fw.fn('ringnav_shuffle', C.c_int, C.c_int)(1)
    assert mcl.pos == 3


@pytest.mark.parametrize('forced', [0, 5])
def test_no_play_next_is_none(fw, recs, mcl, st, forced):
    shuffle_queue(fw, recs)
    st('qm_forced', C.c_uint).value = forced
    assert fw.fn('shuffle_forced', C.c_int)() == -1


def test_next_after_previous_in_stocks_shuffle_returns_to_the_track_it_left(fw, recs, mcl):
    shuffle_queue(fw, recs)
    mcl.mode, mcl.pos = 2, 2
    fw.mock('stock_prev_trampoline', lambda *_: setattr(mcl, 'pos', 1))
    fw.fn('ringnav_prev', C.c_int)()
    fw.mock('mcl_shuffle_pick', lambda forward, *_: setattr(mcl, 'pos', 3))
    fw.fn('ringnav_shuffle', C.c_int, C.c_int)(1)
    assert mcl.pos == 2


def test_next_in_stocks_shuffle_is_the_track_drawn_ahead_for_crossfade(fw, recs, mcl):
    deques, songs = shuffle_queue(fw, recs)
    mcl.mode, mcl.pos = 2, 0
    drawn = [C.c_int(3), C.c_int(3)]  # stock's unplayed pool: index 3 whatever the draw
    C.c_uint64.from_address(O['MCL_POOL']).value = deques.new([C.addressof(d) for d in drawn])
    fw.fn('playback_poll', None)()
    fw.mock('mcl_shuffle_pick', lambda forward, *_: setattr(mcl, 'pos', 1))
    fw.fn('ringnav_shuffle', C.c_int, C.c_int)(1)
    assert mcl.pos == 3


def test_the_queue_s_first_song_is_next_as_any_other_is(fw, recs, mcl, st):
    """Its index is 0: Play Next's pick, Previous's way back and the song drawn ahead are each it."""
    deques, songs = shuffle_queue(fw, recs)
    shuffle = fw.fn('ringnav_shuffle', C.c_int, C.c_int)
    mcl.mode, mcl.pos = 2, 2
    fw.mock('mcl_shuffle_pick', lambda forward, *_: setattr(mcl, 'pos', 1) or 0x10)
    st('qm_forced', C.c_uint).value, st('qm_forced_hash', C.c_uint).value = 1, rec_hash(fw, songs[0])
    assert shuffle(1) == 0x10 and mcl.pos == 0  # Play Next's
    fw.mock('stock_prev_trampoline', lambda *_: setattr(mcl, 'pos', 3))
    fw.fn('ringnav_prev', C.c_int)()
    assert mcl.pos == 3 and shuffle(1) == 0x10 and mcl.pos == 0  # back to the song Previous left
    mcl.pos, drawn = 2, C.c_int(0)
    C.c_uint64.from_address(O['MCL_POOL']).value = deques.new([C.addressof(drawn)] * 2)
    fw.fn('playback_poll', None)()
    assert shuffle(1) == 0x10 and mcl.pos == 0  # drawn ahead for Up Next and Crossfade


# Sorting names without their article (ringnav_sort_key).
@pytest.mark.parametrize('name, key', [
    (b'The Beatles', b'Beatles'), (b'A Tribe Called Quest', b'Tribe Called Quest'), (b'An Horse', b'Horse'),
    (b'THE WHO', b'WHO'), (b'the the', b'the'), (b'Theory', b'Theory'), (b'The', b'The'), (b'The ', b'The '),
    (b'The  Band', b'The  Band'), (b'Anna', b'Anna'), (b'A', b'A'), (b'', b''),
    (b' \t\r\nThe Cure', b'Cure'), (b' \r\t\n', b''), (b' \vA Band', b'\vA Band'),
    (b'\tA  Band', b'A  Band'), (b' An Apple', b'Apple'),
])
def test_a_names_article_is_left_out_of_its_sort(fw, name, key):
    s = C.create_string_buffer(name, 32)
    fw.fn('ringnav_sort_key', None, C.c_char_p)(s)
    assert s.value == key and not fw.calls('toolsTrimLeft')


# The charge limit (charge_poll): charging stops at CHARGE_STOP and is handed back at CHARGE_RESUME.
STOP_AT, RESUME_AT, CHARGE_POLL = O['CHARGE_STOP'], O['CHARGE_RESUME'], O['CHARGE_POLL_MS']


class Battery:
    def __init__(self, fw, ui, st, limit=1):
        self.fw, self.now = fw, 1000
        st('charge_limit').value = limit
        self.level, self.state = fw.var('fw_ctx_g_power_capacity', C.c_int), fw.var('fw_ctx_g_power_chargestate', C.c_int)
        fw.mock('time_now_ms', lambda *_: self.now)
        self.poll_fn = fw.fn('system__charge_poll', None)

    def poll(self, level, state=1):
        self.level.value, self.state.value = level, state
        self.poll_fn()
        self.now += CHARGE_POLL

    def switches(self):
        return [a[0] for _, a in self.fw.calls('switch_charge_enable')]


def test_charging_stops_at_the_limit_and_comes_back_below_resume(fw, ui, st):
    battery = Battery(fw, ui, st)
    for level in range(STOP_AT - 3, STOP_AT):
        battery.poll(level)
    assert battery.switches() == []
    battery.poll(STOP_AT)
    assert battery.switches() == [0]
    for level in range(STOP_AT - 1, RESUME_AT, -1):
        battery.poll(level, state=0)
    assert battery.switches() == [0]
    battery.poll(RESUME_AT, state=0)
    assert battery.switches() == [0, 1]


def test_charging_turned_back_on_while_held_is_stopped_again(fw, ui, st):
    battery = Battery(fw, ui, st)
    battery.poll(STOP_AT)
    battery.poll(STOP_AT - 2, state=0)
    battery.poll(STOP_AT - 2, state=1)  # USB mode's exit, or AirPlay, charges again
    assert battery.switches() == [0, 0]


def test_a_full_battery_is_held_too(fw, ui, st):
    battery = Battery(fw, ui, st)
    battery.poll(STOP_AT + 5, state=2)
    assert battery.switches() == [0]


@pytest.mark.parametrize('page, flag, back', [
    ('usbmode_page', 0, 0), ('usbmode_page', 1, 1), ('airplay_page', 0, 0), ('home_page', 0, 1),
])
def test_the_limit_turned_off_hands_charging_back_as_usb_mode_or_airplay_chose(fw, ui, st, page, flag, back):
    battery = Battery(fw, ui, st)
    battery.poll(STOP_AT)
    ui.window(page)
    fw.var('g_usbdac_chargeflag', C.c_ubyte).value = flag
    st('charge_limit').value = 0
    battery.poll(STOP_AT, state=0)  # not charging: a charge still held would be left as it is
    assert battery.switches() == [0, back]


def test_the_limit_off_leaves_charging_alone(fw, ui, st):
    battery = Battery(fw, ui, st, limit=0)
    battery.poll(100, state=1)
    assert battery.switches() == []


def test_the_battery_is_read_once_each_poll_period(fw, ui, st):
    battery = Battery(fw, ui, st)
    battery.poll(STOP_AT - 1)
    battery.now -= 1
    battery.poll(STOP_AT)
    assert battery.switches() == []
    battery.poll(STOP_AT)
    assert battery.switches() == [0]


# The hardware watchdog (wdt_*), started by the first loop pass and fed by every one after.
WDT_MS, WDT_LONG_MS = O['WDT_MS'], O['WDT_LONG_MS']
WDT_START, WDT_STOP, WDT_FEED = 0x8004570d, 0x2000570e, 0x2000570f


class Watchdog:
    def __init__(self, fw, fd=5, refuse=False):
        self.fw, self.calls = fw, []
        fw.mock('fw_open', lambda path, flags, *_: fd if cstr(path) == '/dev/jz_watchdog' else -1)
        fw.mock('fw_ioctl', self.ioctl)
        self.refuse = refuse
        self.poll = fw.fn('system__wdt_poll', None)

    def ioctl(self, fd, request, arg, *_):
        """(fd, request, its int): only a write request (MIPS _IOW, 4 in the top 3 bits: START) reads an
        argument; STOP and FEED (_IO, 1 there) take none, so whatever the C passes them isn't theirs."""
        request &= 0xffffffff
        self.calls.append((fd, request, C.c_int.from_address(arg).value if request >> 29 == 4 else None))
        return -1 if self.refuse and request == WDT_START else 0


def test_the_first_pass_starts_the_watchdog_and_every_pass_feeds_it(fw):
    wdt = Watchdog(fw)
    wdt.poll(), wdt.poll(), wdt.poll()
    assert wdt.calls == [(5, WDT_START, WDT_MS), (5, WDT_FEED, None), (5, WDT_FEED, None)]


def test_a_refused_start_is_stocks_for_good(fw):
    wdt = Watchdog(fw, refuse=True)
    wdt.poll(), wdt.poll()
    assert wdt.calls == [(5, WDT_START, WDT_MS)] and [a[0] for _, a in fw.calls('fw_close')] == [5]


def test_no_watchdog_is_never_tried_again(fw):
    wdt = Watchdog(fw, fd=-1)
    wdt.poll(), wdt.poll()
    assert wdt.calls == [] and len(fw.calls('fw_open')) == 1


def test_a_long_pass_gets_its_long_span_then_the_usual_one(fw):
    wdt = Watchdog(fw)
    wdt.poll()
    long_ = fw.fn('ringnav_wdt_long', None)
    long_(), long_()
    wdt.poll(), wdt.poll()
    assert wdt.calls[1:] == [(5, WDT_STOP, None), (5, WDT_START, WDT_LONG_MS), (5, WDT_STOP, None), (5, WDT_START, WDT_MS),
                             (5, WDT_FEED, None)]


def test_a_long_pass_with_no_watchdog_does_nothing(fw):
    wdt = Watchdog(fw, fd=-1)
    fw.fn('ringnav_wdt_long', None)()
    wdt.poll()
    fw.fn('ringnav_wdt_long', None)()
    assert wdt.calls == []


def test_a_clean_end_stops_the_watchdog_and_removes_the_state_record(fw, ui):
    card = Card(fw, {'/mnt/data/q2-state': b'screen:on\n'})
    wdt = Watchdog(fw)
    wdt.poll()
    end = fw.fn('ringnav_clean_end', None)
    end(), end()
    wdt.poll()
    fw.fn('system__state_poll', None)()
    assert wdt.calls == [(5, WDT_START, WDT_MS), (5, WDT_STOP, None)] and card.files == {}


def test_a_clean_end_mid_cover_build_leaves_no_note_against_the_album(fw, ui):
    """The note names the album being built, for the next boot to pass over one that ended demo: a power-off is not its
    fault (coverflow_art.c art_strike)."""
    card = Card(fw, {'/mnt/mmc/.coverflow/building': b'\xbc\x0a\0\0'})
    fw.fn('ringnav_clean_end', None)()
    assert card.files == {}


# The state record (state_poll): /mnt/data/q2-state, one line rewritten whenever it changes.
class State:
    def __init__(self, fw, ui):
        self.fw, self.card = fw, Card(fw)
        self.status, self.out = 2, 0
        fw.mock('mclGetPlayStatus', lambda *_: self.status)
        fw.mock('mclGetOutputWay', lambda *_: self.out)
        self.poll_fn = fw.fn('system__state_poll', None)

    def poll(self):
        self.poll_fn()
        return self.card.files.get('/mnt/data/q2-state', b'').decode()


def test_the_state_record_says_what_the_q2_is_doing(fw, ui):
    state = State(fw, ui)
    fw.var('fw_ctx_g_power_capacity', C.c_int).value = 57
    assert state.poll() == 'screen:on power:running cable:out battery:57 play:playing out:jack\n'
    fw.var('g_backlight_status', C.c_ubyte).value = 0
    fw.var('g_usbdet_value', C.c_ubyte).value = 1
    state.status, state.out = 3, 1
    assert state.poll() == 'screen:off power:running cable:in battery:57 play:paused out:bluetooth\n'


@pytest.mark.parametrize('level, status, out, line', [
    (0, 1, 2, 'battery:0 play:stopped out:usb'), (100, 0, 0, 'battery:100 play:? out:jack'),
    (250, 4, 3, 'battery:100 play:? out:jack'), (-1, -1, -1, 'battery:100 play:? out:jack'),
])
def test_the_state_records_odd_readings(fw, ui, level, status, out, line):
    state = State(fw, ui)
    fw.var('fw_ctx_g_power_capacity', C.c_int).value = level
    state.status, state.out = status, out
    assert line in state.poll()


def test_the_state_record_is_written_only_when_it_changes(fw, ui):
    state = State(fw, ui)
    state.poll(), state.poll()
    assert len(fw.calls('fw_fopen')) == 1 and len(fw.calls('fw_fsync')) == 1
    state.status = 3
    state.poll()
    assert len(fw.calls('fw_fopen')) == 2


def test_a_record_that_cant_be_written_is_tried_again_at_the_next_change(fw, ui):
    """Once a change, not once a pass: a full flash would otherwise have its .tmp truncated and synced each pass."""
    state = State(fw, ui)
    fw.mock('fw_fopen', lambda *_: 0)
    state.poll()
    state.card = Card(fw)
    assert state.poll() == ''
    state.status = 3
    assert state.poll().startswith('screen:on')


def test_standby_records_the_suspend_it_may_never_wake_from(fw, ui, power):
    state = State(fw, ui)
    seen = []
    fw.mock('stock_standby_trampoline', lambda *_: seen.append(state.card.files['/mnt/data/q2-state'].decode()) or 0)
    fw.fn('ringnav_standby', C.c_int)()
    assert 'power:suspending' in seen[0] and power('suspended').value == 0


# The RTC's clock (rtc_now), as Standby's limit reads it.
@pytest.mark.parametrize('data, now', [(b'1700000000\n', 1700000000), (b'42', 42), (b'', 0), (b'x1', 0), (b'12x3', 12)])
def test_the_rtcs_seconds(fw, ui, data, now):
    Card(fw, {'/sys/class/rtc/rtc0/since_epoch': data})
    assert fw.fn('system__rtc_now', C.c_uint)() == now


def test_no_rtc_reads_zero(fw, ui):
    Card(fw)
    assert fw.fn('system__rtc_now', C.c_uint)() == 0
