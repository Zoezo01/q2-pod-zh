"""peq_ui.c's EQ page end to end on the device path (docs/internals.md#3eq): opened through peq_page_init and
driven only through what it registers (rows' clicks, the edit's events, keyup, the tab bar's and sliders'
touches, Return, closing), eq_key and peq_paint, with ringnav's real list_toggle, row_into and center_press
between, and the EQ state on a card of fopen and friends. EQ per Output (eq_output) too. test_misc.py has
the page's rules a function at a time; test/peq.py the same flows through its own shim."""
import ctypes as C
import re
import struct

import pytest

from conftest import Config, Dirent, O, POD
from test_language import COPY, lang, lines  # noqa: F401
from test_nav_paint import rgb_of as rgb
from test_nav_painters import bright, i32

KEY_CENTER, KEY_PREV, KEY_NEXT, KEY_RETURN = O['KEY_CENTER'], O['KEY_PREV'], O['KEY_NEXT'], O['KEY_RETURN']
EVT_DESTROY, EVT_VALUE_CHANGED, EVT_CLICK, EVT_FOCUS, EVT_KEY_UP, EVT_IM_ACTION = (O[k] for k in (
    'EVT_DESTROY', 'EVT_VALUE_CHANGED', 'EVT_CLICK', 'EVT_FOCUS', 'EVT_KEY_UP', 'EVT_IM_ACTION'))
EVT_POINTER_DOWN, EVT_POINTER_MOVE_BEFORE, EVT_POINTER_UP_BEFORE, EVT_POINTER_ABORT = (O[k] for k in (
    'EVT_POINTER_DOWN', 'EVT_POINTER_MOVE_BEFORE', 'EVT_POINTER_UP_BEFORE', 'EVT_POINTER_ABORT'))
EVENT_KEY, EVENT_X, W_PARENT, IM_WIDGET, IM_KEYBOARD = (
    O['EVENT_KEY'], O['EVENT_X'], O['W_PARENT'], O['IM_WIDGET'], 0x0c)
RET_REMOVE, RET_REPEAT = 7, 8
ACTIVE, SAVED, IMPORT, OUTPUTS = '/mnt/data/peq-active', '/mnt/data/peq-presets', '/mnt/mmc/EQ', '/mnt/data/peq-outputs'
EQ_OFF, EQ_3, EQ_PEQ = range(3)
HOME, BAND, PRESETS, IMPORTS, SAVES, CONFIRM, DELETES, PICK, ADJUST, STOCKS, RENAMES, NAMING = range(12)
SIMPLE, ADVANCED = range(2)
E3_TABS, E3_SWITCH, E3_PRESETS, E3_RESET, E3_LOW, E3_MID, E3_HIGH = range(7)
GRAPH_X, GRAPH_W, PLOT_TOP, PLOT_BOTTOM, GRAPH_DB = 16, 343, 6, 78, 15
WHITE = 3 * 255  # bright() of white
BANDS = 30
r = C.byref


class Band(C.Structure):
    _fields_ = [('enabled', C.c_int), ('type', C.c_int), ('frequency', C.c_double), ('gain', C.c_double), ('q', C.c_double)]


class Preset(C.Structure):
    _fields_ = [('count', C.c_int), ('bypass', C.c_int), ('preamp', C.c_double), ('bands', Band * BANDS),
                ('balance', C.c_double), ('automatic', C.c_ubyte), ('room', C.c_ubyte), ('width_mode', C.c_ubyte), ('dynamics', C.c_ubyte),
                ('output_gain', C.c_ubyte), ('width', C.c_ubyte),
                ('crossfeed', C.c_ubyte), ('surround', C.c_ubyte)]


class EqState(C.Structure):
    _fields_ = [('mode', C.c_int), ('hold', C.c_int), ('peq', Preset), ('eq3', Preset)]


class Ui(C.Structure):
    _fields_ = [*((k, C.c_void_p) for k in 'page view edit graph bar'.split()), ('timer', C.c_uint), ('keyboard_timer', C.c_uint),
                *((k, C.c_int) for k in 'screen band step count previous rendered dirty pick adjust tries capacity file_page tab tabs channel from_simple'.split()),
                ('typed', C.c_double), ('draft', Preset), ('candidate', Preset), ('named', Preset), ('names', C.c_void_p),
                ('destination', C.c_char * 600), ('status', C.c_char * 256), ('name', C.c_char * 256), ('applied', C.c_char * 256),
                ('curve', (C.c_float * GRAPH_W) * 2), ('drag', C.c_int),
                ('from_file', C.c_int), ('applied_file', C.c_int), ('recall', C.c_int), ('retry_output', C.c_int),
                ('origin', C.c_void_p), ('origin_tab', C.c_int)]


class E3(C.Structure):
    _fields_ = [('view', C.c_void_p), ('save', C.c_uint), ('press', C.c_uint), ('press_at', C.c_uint),
                *((k, C.c_int) for k in 'focus adjusting dragging dirty on h'.split()), ('gain', C.c_double * 3), ('status', C.c_char_p),
                ('caption', C.c_int)]


class Card:
    """/mnt as a dict: fopen and friends, access, unlink and rename, and a folder's files by opendir."""
    def __init__(self, fw, files=None):
        self.files, self.open, self.dirs, self.fail_writes = dict(files or {}), {}, {}, False
        self.folders = {p.rpartition('/')[0] for p in self.files}
        fw.mock('fw_fopen', self.fopen)
        fw.mock('fw_fread', self.fread)
        fw.mock('fw_fwrite', self.fwrite)
        fw.mock('fw_fclose', self.fclose)
        fw.mock('fw_rename', self.rename)
        fw.mock('fw_unlink', lambda path, *_: 0 if self.files.pop(C.string_at(path).decode(), None) is not None else -1)
        self.errno = fw.fn('fw___errno_location', C.POINTER(C.c_int))
        fw.mock('fw_access', self.access)
        fw.mock('fw_opendir', self.opendir)
        fw.mock('fw_readdir', lambda d, *_: next(self.dirs[d], 0))
        fw.mock('fw_mkdir', lambda path, *_: self.folders.add(C.string_at(path).decode()))

    def rename(self, old, new, *_):
        self.files[C.string_at(new).decode()] = self.files.pop(C.string_at(old).decode())
        return 0

    def access(self, path, *_):
        if C.string_at(path).decode() in self.files:
            return 0
        self.errno()[0] = 2  # ENOENT
        return -1

    def fopen(self, path, mode, *_):
        path, mode = C.string_at(path).decode(), C.string_at(mode).decode()
        if 'w' in mode and self.fail_writes or 'r' in mode and path not in self.files:
            self.errno()[0] = 28 if 'w' in mode else 2  # ENOSPC, ENOENT
            return 0
        self.folders.add(path.rpartition('/')[0])
        handle = 0x2000 + len(self.open) + len(self.files)
        while handle in self.open:
            handle += 1
        self.open[handle] = [path, 0, b'' if 'w' in mode else None]
        return handle

    def fread(self, out, size, count, f, *_):
        path, at, _ = self.open[f]
        data = self.files[path][at:at + size * count]
        C.memmove(out, data, len(data))
        self.open[f][1] += len(data)
        return len(data) // size

    def fwrite(self, data, size, count, f, *_):
        self.open[f][2] += C.string_at(data, size * count)
        return count

    def fclose(self, f, *_):
        path, _, written = self.open.pop(f)
        if written is not None:
            self.files[path] = written
        return 0

    def opendir(self, path, *_):
        folder = C.string_at(path).decode() + '/'
        names = sorted({p[len(folder):] for p in self.files if p.startswith(folder) and '/' not in p[len(folder):]}, reverse=True)
        if folder[:-1] not in self.folders:
            return 0
        entries = [Dirent(0, 0, 0, 8, n.encode()) for n in names]  # newest first, as FAT gives no order
        handle = 0x3000 + len(self.dirs)
        self.dirs[handle] = iter([C.addressof(e) for e in entries])
        self.dirs[handle, 'keep'] = entries
        return handle

    def state(self, path=ACTIVE):
        assert self.files[path][:8] == b'Q2PEQ03\0'
        return EqState.from_buffer_copy(self.files[path], 8)


def default(fw):
    p = Preset()
    fw.fn('peq_default', None, C.c_void_p)(r(p))
    return p


def state(fw, mode=EQ_PEQ, hold=0, gains=(0, 0, 0), peq=None):
    s = EqState(mode, hold)
    s.peq = peq if peq is not None else default(fw)
    s.peq.bypass = mode != EQ_PEQ
    fw.fn('eq3_bands', None, C.c_void_p, C.c_void_p)(r(s.eq3), (C.c_double * 3)(*gains))
    return s


def saved(s):
    return b'Q2PEQ03\0' + bytes(s)


def peak(fw, gain=6.0, frequency=1000.0, enabled=1, count=1):
    p = default(fw)
    p.count, p.bypass, p.automatic = count, 0, 1
    p.bands[0] = Band(enabled, 0, frequency, gain, 1.0)
    return p


class Page:
    """The EQ page in an AWTK of zeroed widgets (x, y, w, h and parent where stock keeps them), their texts, int
    props, names and images; its timers, run as the next loop pass would; the input method and its keyboard."""
    def __init__(self, fw, card, values=None, now=10000):
        self.fw, self.card, self.now = fw, card, now
        self.blocks, self.parent, self.kids, self.alive, self.kind, self.on = {}, {}, {}, {}, {}, {}
        self.text, self.props, self.names, self.images, self.timers, self.removed = {}, {}, {}, {}, [], set()
        self.requests, self.focused, self.selected, self.pages = [], [], [], []
        for name in ('list_item_create', 'label_create', 'list_view_create', 'scroll_view_create', 'image_create', 'hscroll_label_create'):
            fw.mock(name, lambda parent, x, y, w, h, *_: self.new(parent, x, y, w, h))
        fw.mock('widget_factory_create_widget', lambda f, kind, parent, x, y, w, *_: self.new(parent, x, y, w, 0, C.string_at(kind).decode()))
        fw.mock('widget_set_text_utf8', lambda w, s, *_: self.text.__setitem__(w, C.string_at(s).decode()))
        fw.mock('widget_get_text_utf8', self.get_text)
        fw.mock('widget_get_text', self.wide)
        fw.mock('widget_set_prop_int', lambda w, k, v, *_: self.props.__setitem__((w, C.string_at(k).decode()), i32(v)))
        fw.mock('widget_get_prop_int', lambda w, k, d, *_: self.props.get((w, C.string_at(k).decode()), i32(d)))
        fw.mock('widget_set_name', lambda w, s, *_: self.names.__setitem__(w, C.string_at(s).decode()))
        fw.mock('widget_lookup', self.lookup)
        fw.mock('widget_count_children', lambda w, *_: len(self.children(w)))
        fw.mock('widget_get_child', lambda w, i, *_: self.children(w)[i])
        fw.mock('widget_destroy_children', self.destroy_children)
        fw.mock('widget_resize', lambda w, width, h, *_: self.props.__setitem__((w, 'resized'), i32(h)))
        fw.mock('widget_on', lambda w, evt, fn, ctx, *_: self.on.setdefault((w, i32(evt)), []).append((fn, ctx)) or len(self.on))
        fw.mock('scroll_view_set_offset', lambda w, x, y, *_: self.props.__setitem__((w, 'offset'), i32(y)))
        fw.mock('widget_set_focused', lambda w, on, *_: self.focused.append((w, i32(on))))
        fw.mock('edit_set_select', lambda w, a, b, *_: self.selected.append((w, i32(a), i32(b))))
        fw.mock('pages_set_active_by_name', lambda w, name, *_: self.pages.append((w, C.string_at(name).decode())))
        fw.mock('image_base_set_image', lambda w, s, *_: self.images.__setitem__(w, C.string_at(s).decode()))
        fw.mock('timer_add', lambda fn, ctx, ms, *_: self.timers.append((fn, i32(ms))) or len(self.timers))
        fw.mock('timer_remove', lambda timer, *_: self.removed.add(timer))
        fw.mock('time_now_ms', lambda *_: self.now)
        stock = {b'gain_low': C.create_string_buffer(b'Low'), b'gain_high': C.create_string_buffer(b'High')}
        fw.mock('stock_locale_tr_trampoline', lambda info, key, *_: C.addressof(stock[k]) if (k := C.string_at(key)) in stock else key)
        self.im, self.keyboard, self.panel = C.create_string_buffer(0x20), 0, 0
        fw.mock('input_method', lambda *_: C.addressof(self.im))
        fw.mock('input_method_request', self.request)
        self.values, self.config = dict(values or {}), []
        fw.mock('toolsReadConfig', self.read_config)
        fw.mock('write_int_config', lambda v, s, k, *_: self.config.append((C.string_at(s).decode(), C.string_at(k).decode(), i32(v))))
        self.page = self.new(0, 0, 0, 375, 320)
        self.props[(self.page, 'h')] = 290  # under the status bar
        data = card.files.get(ACTIVE, b'')
        on = data[:8] == b'Q2PEQ03\0' and EqState.from_buffer_copy(data, 8).mode != EQ_OFF
        fw.var('g_equalizer_flag', C.c_ubyte).value = on  # as peq_stock_eq left it at boot
        self.ui, self.e3 = fw.var('peq_ui__ui', Ui), fw.var('peq_ui__e3', E3)

    # AWTK
    def new(self, parent, x, y, w, h, kind=''):
        block = C.create_string_buffer(0x200)
        struct.pack_into('<4i', block, 0, i32(x), i32(y), i32(w), i32(h))
        struct.pack_into('<Q', block, W_PARENT, parent)
        p = C.addressof(block)
        self.blocks[p], self.parent[p], self.kind[p], self.alive[p] = block, parent, kind, True
        self.kids.setdefault(parent, []).append(p)
        return p

    def children(self, w):
        return self.kids.get(w, [])

    def destroy_children(self, w, *_):
        for c in self.kids.pop(w, []):
            self.destroy_children(c)
            del self.alive[c]

    def get_text(self, w, out, n, *_):
        s = self.text.get(w, '').encode()
        C.memmove(out, s[:n - 1] + b'\0', min(len(s), n - 1) + 1)
        return 0

    def wide(self, w, *_):
        buffer = (C.c_uint * (len(self.text.get(w, '')) + 1))(*map(ord, self.text.get(w, '')))
        self.blocks[C.addressof(buffer)] = buffer
        return C.addressof(buffer)

    def lookup(self, w, name, *_):
        name = C.string_at(name).decode()
        if w == self.keyboard and name == 'panel':
            return self.panel
        return next((c for c in self.children(w) if self.names.get(c) == name), 0)

    def request(self, im, edit, *_):
        self.requests.append(edit)
        struct.pack_into('<QQ', self.im, IM_WIDGET, edit, self.keyboard if edit else 0)

    def keyboard_opens(self):
        """T9's window, a while after the edit asked for it."""
        self.keyboard, self.panel = self.new(0, 0, 0, 375, 290), self.new(0, 0, 0, 375, 290)
        struct.pack_into('<Q', self.im, IM_KEYBOARD, self.keyboard)

    def read_config(self, path, section, key, out, default, *_):
        v = self.values.get((C.string_at(section).decode(), C.string_at(key).decode()))
        if v is not None:
            C.memmove(out, v.encode() + b'\0', len(v) + 1)
        return 0

    # the page's own
    def fn(self, name):
        return C.cast(getattr(self.fw.lib, 'peq_ui__' + name), C.c_void_p).value

    def pending(self, name):
        return [k for k, (f, _) in enumerate(self.timers, 1) if f == self.fn(name) and k not in self.removed]

    def run(self, name):
        """The newest timer running name, as the loop runs it: kept while it answers RET_REPEAT."""
        timer = self.pending(name)[-1]
        result = C.CFUNCTYPE(C.c_int, C.c_void_p)(self.timers[timer - 1][0])(None)
        if result != RET_REPEAT:
            self.removed.add(timer)
        return result

    def settle(self):
        """The render a click or key asked for, if it did."""
        if self.pending('render'):
            self.run('render')

    def handlers(self, w, event):
        return self.on.get((w, event), [])

    def handler(self, w, event):
        fn, ctx = self.handlers(w, event)[-1]
        return lambda e=None: C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, e)

    def open(self):
        assert self.fw.fn('peq_page_init', C.c_int, C.c_void_p, C.c_void_p)(self.page, 0) == 0
        return self

    def key(self, key):
        return self.fw.fn('eq_key', C.c_int, C.c_void_p, C.c_uint)(self.page, key)

    def centre(self):
        """A Centre press a while after the last: a single press, its action when its timer runs."""
        self.now += 1000
        return self.key(KEY_CENTER)

    def ret(self):
        event = C.create_string_buffer(0x40)
        struct.pack_into('<i', event, EVENT_KEY, KEY_RETURN)
        assert self.handler(self.page, EVT_KEY_UP)(C.addressof(event)) == 11  # RET_STOP: stock's keyup never sees it
        self.settle()

    def touch(self, w, kind, x, y):
        event = C.create_string_buffer(0x40)
        struct.pack_into('<i', event, 0, kind)
        struct.pack_into('<ii', event, EVENT_X, x, y)
        target = w if kind == EVT_POINTER_DOWN else self.page
        return self.handler(target, kind)(C.addressof(event))

    def bar(self):
        """The title label, the newest 48-high label straight on the page."""
        return [w for w in self.children(self.page) if self.kind[w] == '' and struct.unpack_from('<i', self.blocks[w], 12)[0] == 48][-1]

    def title(self):
        return self.text.get(self.bar(), '')

    def tab(self, x):
        """A tap on the tab bar at x, and the render it asks for."""
        self.touch(self.bar(), EVT_POINTER_DOWN, x, 20)
        self.settle()

    def advanced(self):
        self.open().tab(300)
        assert self.ui.tab == ADVANCED and self.ui.screen == HOME
        return self

    # the rows
    def labels(self, item):
        out = []
        for c in self.children(item):
            if self.images.get(c) in ('switch_on', 'switch_off'):
                out.append('On' if self.images[c] == 'switch_on' else 'Off')
            elif self.text.get(c):
                out.append(self.text[c])
        return out

    def rows(self):
        """The list's rows in order: (caption and value joined by a space, the item)."""
        return [(' '.join(self.labels(item)), item) for item in self.alive if self.handlers(item, EVT_CLICK)]

    def captions(self):
        return [text for text, _ in self.rows()]

    def chevron(self, item):
        return any(self.images.get(c) == 'list_into' for c in self.children(item))

    def click(self, *texts):
        for text in texts:
            (item,) = [item for t, item in self.rows() if t.startswith(text)][:1]
            self.handler(item, EVT_CLICK)()
            self.settle()

    def edit(self):
        return [w for w in self.alive if self.kind[w] == 'edit'][-1]

    def row_y(self, text):
        item = [item for t, item in self.rows() if t.startswith(text)][0]
        return struct.unpack_from('<i', self.blocks[item], 4)[0]


class Canvas:
    """A canvas on the screen's LCD: the rectangles filled (colour, x, y, w, h), the texts drawn (text, px, colour, rect),
    and the vgcanvas's calls by fw.calls."""
    def __init__(self, fw, vg=0x7a00, fill=0xff102030):
        self.raw, self.lcd = C.create_string_buffer(0x200), C.create_string_buffer(0x200)
        struct.pack_into('<Q', self.raw, 0x38, C.addressof(self.lcd))
        struct.pack_into('<I', self.lcd, 0xbc, fill)
        self.p, self.fill, self.rects, self.texts, self.color, self.px, self.lcd_fill = C.addressof(self.raw), 0, [], [], 0, 0, fill
        fw.mock('canvas_set_fill_color', lambda c, color, *_: setattr(self, 'fill', color & 0xffffffff))
        fw.mock('canvas_fill_rect', lambda c, x, y, w, h, *_: self.rects.append((self.fill, i32(x), i32(y), i32(w), i32(h))))
        fw.mock('canvas_set_text_color', lambda c, color, *_: setattr(self, 'color', color & 0xffffffff))
        fw.mock('canvas_set_font', lambda c, face, px, *_: setattr(self, 'px', i32(px)))
        fw.mock('canvas_draw_text_in_rect', lambda c, s, n, rect, *_: self.texts.append(
            (''.join(map(chr, (C.c_uint * n).from_address(s))), self.px, self.color, tuple((C.c_int * 4).from_address(rect)))))
        fw.mock('canvas_get_vgcanvas', lambda *_: vg)

    def text(self, s):
        return [t for t in self.texts if t[0] == s]


def paint(fw, w, canvas):
    fw.fn('peq_paint', None, C.c_void_p, C.c_void_p)(w, canvas.p)


def grey(color):
    return len({color >> s & 255 for s in (0, 8, 16)}) == 1


def holds(outer, inner):
    """Whether the rect (x, y, w, h) outer covers inner."""
    x, y, w, h = outer
    return x <= inner[0] and inner[0] + inner[2] <= x + w and y <= inner[1] and inner[1] + inner[3] <= y + h


def tone(fw):
    return fw.fn('accent_tone', C.c_uint, C.c_int)(2) & 0xffffff  # TONE: the accent's light tone


def page(fw, s=None, files=None, values=None):
    card = Card(fw, {ACTIVE: saved(s if s is not None else state(fw)), **(files or {})})
    return Page(fw, card, values)


# Opening, and the tabs.

def test_opening_changes_nothing_and_shows_simple_s_sliders(fw):
    p = page(fw, state(fw, EQ_3, gains=(3, 0, -2)))
    before = dict(p.card.files)
    p.open()
    assert p.card.files == before and not p.config and not fw.calls('stock_eq_trampoline')
    assert p.ui.tab == SIMPLE and p.e3.view and p.kind[p.e3.view] == 'view' and p.e3.on == 1
    assert list(p.e3.gain) == [3, 0, -2] and p.e3.focus == E3_LOW
    assert {evt for w, evt in p.on if w == p.page} == {
        EVT_DESTROY, EVT_KEY_UP, EVT_POINTER_MOVE_BEFORE, EVT_POINTER_UP_BEFORE}


def test_no_page_is_refused(fw):
    assert fw.fn('peq_page_init', C.c_int, C.c_void_p, C.c_void_p)(0, 0) == 16


def test_the_bar_s_halves_are_the_tabs(fw):
    p = page(fw).open()
    p.tab(300)
    assert p.ui.tab == ADVANCED and p.captions()[:2] == ['Nothing to apply', 'Reset to defaults']
    p.tab(100)
    assert p.ui.tab == SIMPLE and p.e3.view and not p.rows()
    p.tab(100)  # the open tab: nothing to do
    assert p.ui.tab == SIMPLE and not p.pending('render')


def test_the_wheel_reaches_advanced_s_tab_bar_past_its_first_row(fw):
    p = page(fw).advanced()
    view = p.ui.view
    assert p.ui.tabs == 1 and p.props[(view, '_ringnav_index')] == -1  # a tab opened from the bar keeps the wheel there
    assert p.key(KEY_NEXT) == 1 and p.ui.tabs == 0 and p.props[(view, '_ringnav_index')] == 0  # down to the first row
    assert p.key(KEY_NEXT) == 0 and p.key(KEY_CENTER) == 0  # the list's own
    p.props[(view, '_ringnav_index')] = 1
    assert p.key(KEY_PREV) == 0  # not past its first row
    p.props[(view, '_ringnav_index')] = 0
    assert p.key(KEY_PREV) == 1 and p.ui.tabs == 1 and p.props[(view, '_ringnav_index')] == -1
    assert p.centre() == 1 and p.ui.tab == ADVANCED  # a single press waits out a double's
    assert p.run('e3_single') == RET_REMOVE and p.ui.tab == SIMPLE
    p.settle()
    assert p.e3.focus == E3_TABS and p.e3.view  # the wheel kept on the bar


def test_the_wheel_on_simple_s_tabs_opens_advanced_by_centre(fw):
    p = page(fw).open()
    for _ in range(4):
        p.key(KEY_PREV)
    assert p.e3.focus == E3_TABS
    p.centre()
    p.run('e3_single')
    p.settle()
    assert p.ui.tab == ADVANCED and p.ui.tabs == 1 and p.props[(p.ui.view, '_ringnav_index')] == -1


def test_a_double_centre_press_is_the_screen_s(fw):
    p = page(fw).open()
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    p.centre()
    assert p.key(KEY_CENTER) == 2 and not p.pending('e3_single')  # the second within DOUBLE_CLICK_MS
    (_, (top, event, *_)), = fw.calls('on_wm_keyup_fun')
    assert top == 0 and C.c_uint.from_address(event + EVENT_KEY).value == KEY_CENTER
    assert p.e3.focus == E3_LOW and not p.e3.adjusting  # nothing taken


def test_keys_on_another_page_or_none_are_not_the_eq_s(fw):
    p = page(fw)
    assert p.key(KEY_NEXT) == 0  # not open
    p.open()
    assert fw.fn('eq_key', C.c_int, C.c_void_p, C.c_uint)(p.page + 1, KEY_NEXT) == 0 and p.key(KEY_RETURN) == 0


# Advanced's main screen.

def test_advanced_s_rows_under_the_curve(fw):
    s = state(fw, EQ_PEQ, peq=peak(fw, 6))
    s.peq.balance = -1.5
    p = page(fw, s).advanced()
    rh, x = fw.fn('page_h', C.c_int, C.c_int)(48), fw.fn('page_x', C.c_int)()
    # a +6 dB peak: Auto cuts 6 dB at either rate; the other nine of the ten default bands are off
    assert p.captions()[:9] == ['Nothing to apply', 'Reset to defaults', 'Enabled On', 'EQ per Output Off', 'Balance L 1.5 dB',
                                'Preamp Auto (44.1: -6.0 / 48: -6.0)', 'Presets', '1  Peaking 1000 Hz +6.0 dB', '2  Peaking 63 Hz Off']
    assert len(p.rows()) == 7 + 10 and p.captions()[-1] == '10  Peaking 16000 Hz Off'
    canvas = Canvas(fw)
    paint(fw, p.ui.graph, canvas)
    drawn = struct.unpack_from('<i', p.blocks[p.ui.graph], 4)[0] + max(t[3][1] + t[3][3] for t in canvas.texts)  # its scale, lowest
    head = p.row_y('Nothing')
    assert head % rh == 0 and drawn <= head < drawn + rh  # the rows under the curve, from the first whole row clear of it
    assert [p.row_y(t) for t in ('Nothing', 'Reset', '1  ')] == [head, head + rh, head + 7 * rh]
    assert p.props[(p.ui.view, 'virtual_h')] == head + 17 * rh
    rows = dict((t.split()[0], item) for t, item in p.rows())
    assert [p.chevron(rows[k]) for k in ('Reset', 'Enabled', 'Balance', 'Preamp', 'Presets', '1')] == [False, False, True, True, True, True]
    caption = lambda k: [c for c in p.children(rows[k]) if p.text.get(c, '').startswith(k + '  ')][0]
    dim = p.props.get((caption('2'), 'style:normal:text_color'))
    assert dim is not None and bright(dim) < WHITE  # an off band is dim; the on one keeps the row's white
    assert p.props.get((caption('1'), 'style:normal:text_color')) is None
    assert all(struct.unpack_from('<i', p.blocks[c], 0)[0] == x for c in p.children(rows['Reset']))
    assert p.title() == '' and p.ui.bar == p.bar()  # the tabs' bar


def test_nothing_to_apply_is_display_only_until_an_edit(fw):
    p = page(fw).advanced()
    before = dict(p.card.files)
    p.click('Nothing to apply')
    assert p.ui.screen == HOME and p.card.files == before
    p.click('1  ', 'Gain', '+6.0 dB')
    p.ret()
    assert p.captions()[0] == 'Apply changes'
    p.click('Apply changes')
    assert p.title() == 'Applied' and p.card.state().peq.bands[0].gain == 6 and p.card.state().mode == EQ_PEQ
    assert p.captions()[0] == 'Nothing to apply'


def test_auto_s_two_cuts_are_drawn_smaller_to_fit(fw):
    s = state(fw, EQ_PEQ, peq=peak(fw, 24))
    s.peq.balance = 12
    p = page(fw, s).advanced()
    assert 'Balance R 12.0 dB' in p.captions()
    preamp = [item for t, item in p.rows() if t.startswith('Preamp')][0]
    value = [c for c in p.children(preamp) if p.text.get(c, '').startswith('Auto')][0]
    assert p.props[(value, 'style:normal:font_size')] < 20  # two double-digit cuts beside the caption


def test_a_preset_s_name_and_a_picked_preamp_show_as_set(fw):
    s = state(fw, EQ_PEQ, peq=peak(fw, 3))
    s.peq.automatic, s.peq.preamp = 2, -4.5
    files = {f'{SAVED}/Rock.peq': b'Q2PEQ02\0' + bytes(s.peq)}
    p = page(fw, s, files).advanced()
    p.click('Presets', 'Rock.peq')
    assert 'Presets Rock' in p.captions() and 'Preamp -4.5 dB' in p.captions()
    assert p.title() == 'Preset loaded; choose Apply to activate'


def test_a_long_preset_name_ellipsises_right_aligned_clear_of_its_caption(fw):
    cut, focus, style = [], [], {}
    fw.mock('hscroll_label_set_ellipses', lambda w, on, *_: cut.append((w, i32(on))))
    fw.mock('hscroll_label_set_only_focus', lambda w, on, *_: focus.append((w, i32(on))))
    fw.mock('widget_use_style', lambda w, name, *_: style.__setitem__(w, C.string_at(name).decode()))
    s = state(fw, EQ_PEQ, peq=peak(fw, 3))
    name = 'LETSHUOER DEFIANT-to-iBASSO Exemplar'
    p = page(fw, s, {f'{SAVED}/{name}.peq': b'Q2PEQ02\0' + bytes(s.peq)}).advanced()
    p.click('Presets')
    p.click(f'{name}.peq')
    row = [item for t, item in p.rows() if t.startswith('Presets')][0]
    value = [c for c in p.children(row) if p.text.get(c) == name][0]
    x, _, w, _ = struct.unpack_from('<4i', p.blocks[value], 0)
    assert style[value] == 's_scrlabel_white20r' and p.props[(value, 'style:normal:margin_right')] == 0
    assert (value, 1) in cut and (value, 1) in focus  # without only_focus stock scrolls it from its first paint
    assert x > 118 and x + w == 316  # past Classic's 27 px caption; ends where the other values do


def test_a_file_s_name_too_long_for_its_row_ellipsises_in_the_box_a_plain_row_s_text_has(fw):
    cut, focus, style = [], [], {}
    fw.mock('hscroll_label_set_ellipses', lambda w, on, *_: cut.append((w, i32(on))))
    fw.mock('hscroll_label_set_only_focus', lambda w, on, *_: focus.append((w, i32(on))))
    fw.mock('widget_use_style', lambda w, name, *_: style.__setitem__(w, C.string_at(name).decode()))
    name = 'LETSHUOER DEFIANT-to-iBASSO Exemplar'
    p = page(fw, files={f'{SAVED}/{name}.peq': b'x', f'{IMPORT}/{name}.txt': b'Preamp: -3 dB\n'}).advanced()
    p.click('Presets', 'Save editor preset')
    plain = p.children(dict(p.rows())['Save as Manual 01'])[0]
    x, _, w, _ = struct.unpack_from('<4i', p.blocks[plain], 0)
    assert style[plain] == 's_label_white20l'
    p.ret()
    for file in f'{name}.peq', f'{name}.txt':  # Presets' list, then Import from SD /EQ's
        if file.endswith('.txt'):
            p.click('Import from SD /EQ')
        (label,) = p.children([item for t, item in p.rows() if t == file][0])
        assert style[label] == 's_scrlabel_white20l'
        assert (label, 1) in cut and (label, 1) in focus  # only_focus: still until the marquee starts it, selected
        # stock's hscroll_label keeps 2 px each side: its text has the plain label's box, so a name that fits stays put
        assert struct.unpack_from('<4i', p.blocks[label], 0)[::2] == (x - 2, w + 4)


# The curve.

def grid(canvas):
    return [(rgb(c), x, y, w, h) for c, x, y, w, h in canvas.rects]


def test_the_graph_s_grid_and_scale(fw):
    p = page(fw).advanced()
    canvas = Canvas(fw)
    paint(fw, p.ui.graph, canvas)
    rows = [g for g in grid(canvas) if g[3] == GRAPH_W and g[4] == 1]
    ys = [y for _, _, y, _, _ in rows]
    zero = (PLOT_TOP + PLOT_BOTTOM) // 2
    assert ys[0] == zero and len(set(ys)) == len(ys) == 5  # 0 dB first
    d = sorted(abs(y - zero) for y in ys[1:])
    assert d[1] - d[0] <= 1 and d[3] - d[2] <= 1 and abs(d[2] - 2 * d[0]) <= 1  # +-6 and +-12 dB, evenly
    assert all(PLOT_TOP < y < PLOT_BOTTOM for y in ys)
    assert sum(rows[0][0].to_bytes(3, 'big')) > sum(rows[1][0].to_bytes(3, 'big'))  # 0 dB the lighter line
    ticks = [x for _, x, y, w, h in grid(canvas) if w == 1 and (y, h) == (PLOT_TOP, PLOT_BOTTOM - PLOT_TOP)]
    assert len(ticks) == 3 and abs((ticks[1] - ticks[0]) - (ticks[2] - ticks[1])) <= 1  # a decade apart each
    assert [(t[0], t[3][0] + t[3][2] // 2) for t in canvas.texts] == [('100', ticks[0]), ('1k', ticks[1]), ('10k', ticks[2])]
    assert all(grey(t[2]) and bright(t[2]) < WHITE and t[3][1] > PLOT_BOTTOM for t in canvas.texts)  # grey, under the plot
    assert canvas.fill == canvas.lcd_fill  # the LCD's own fill back


def test_the_response_fills_toward_0_db_and_strokes_once(fw):
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 6))).advanced()
    canvas = Canvas(fw)
    paint(fw, p.ui.graph, canvas)
    gradients = [a for _, a in fw.calls('vgcanvas_set_fill_linear_gradient')]
    assert len(gradients) == 2 and all(rgb(a[1]) == rgb(a[2]) == tone(fw) and a[1] >> 24 > 0 == a[2] >> 24 for a in gradients)
    assert [a[1] >> 24 for _, a in fw.calls('vgcanvas_set_stroke_color')][:1] == [0xff]
    assert len(fw.calls('vgcanvas_stroke')) == 2  # the line, and the one band's ring
    assert len(fw.calls('vgcanvas_save')) == len(fw.calls('vgcanvas_restore')) == 1


def test_channels_that_differ_draw_the_other_dimmer(fw):
    s = state(fw, EQ_PEQ, peq=peak(fw, 6))
    s.peq.bands[0].enabled = 2  # left only
    p = page(fw, s).advanced()
    paint(fw, p.ui.graph, Canvas(fw))
    right, left = [a[1] for _, a in fw.calls('vgcanvas_set_stroke_color')][:2]
    assert 0 < right >> 24 < left >> 24 and rgb(right) == rgb(left)  # the right under the left, fainter
    assert len(fw.calls('vgcanvas_stroke')) == 3  # two lines, and the band's ring


def test_bypassed_is_the_line_alone_in_grey(fw):
    p = page(fw, state(fw, EQ_OFF, peq=peak(fw, 6))).advanced()
    paint(fw, p.ui.graph, Canvas(fw))
    assert not fw.calls('vgcanvas_set_fill_linear_gradient')
    line = rgb(fw.calls('vgcanvas_set_stroke_color')[0][1][1])
    assert grey(line) and line != tone(fw)


def test_rings_mark_the_bands_in_use_and_the_edited_one(fw):
    s = state(fw, EQ_PEQ, peq=peak(fw, 6, count=3))
    s.peq.bands[1] = Band(0, 0, 200, 0, 1)
    s.peq.bands[2] = Band(1, 1, 100, 3, .7)
    p = page(fw, s).advanced()
    paint(fw, p.ui.graph, Canvas(fw))
    assert len(fw.calls('vgcanvas_arc')) == 2  # the off band has none
    fills = [rgb(a[1]) for _, a in fw.calls('vgcanvas_set_fill_color')]
    assert fills == [0, 0]  # hollow
    p.click('2  ')  # the off band, being edited
    assert p.ui.screen == BAND and p.title() == 'Band 2'
    before = len(fw.calls('vgcanvas_arc'))
    paint(fw, p.ui.graph, Canvas(fw))
    assert len(fw.calls('vgcanvas_arc')) - before == 3
    fills = [rgb(a[1]) for _, a in fw.calls('vgcanvas_set_fill_color')][2:]
    strokes = [rgb(a[1]) for _, a in fw.calls('vgcanvas_set_stroke_color')][-3:]
    assert fills == [0, tone(fw), 0] and strokes == [tone(fw), 0xffffff, tone(fw)]  # filled, white-ringed


def test_another_widget_or_no_screen_paints_nothing(fw):
    p = page(fw).advanced()
    canvas = Canvas(fw)
    paint(fw, p.ui.view, canvas)
    paint(fw, 0, canvas)
    struct.pack_into('<Q', canvas.raw, 0x38, 0)
    paint(fw, p.ui.graph, canvas)
    assert not canvas.rects and not canvas.texts


def test_no_vgcanvas_leaves_the_grid(fw):
    p = page(fw).advanced()
    canvas = Canvas(fw, vg=0)
    paint(fw, p.ui.graph, canvas)
    assert len(canvas.rects) == 8 and not fw.calls('vgcanvas_save')


# A band, its value menu and the pickers.

def test_a_band_s_screen(fw):
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 6))).advanced()
    p.click('1  ')
    assert p.captions() == ['Band On', 'Channels Both', 'Type Peaking', 'Frequency 1000 Hz', 'Gain +6.0 dB', 'Q 1.00']
    assert p.title() == 'Band 1' and p.ui.graph and p.ui.bar is None
    p.click('Channels', 'Type')
    assert 'Channels Left' in p.captions() and 'Type Low shelf' in p.captions()
    p.click('Band')
    assert p.captions()[:2] == ['Band Off', 'Type Low shelf']  # an off band has no channels
    p.ret()
    assert p.ui.screen == HOME and '1  Low shelf 1000 Hz Off' in p.captions()


def test_a_band_turned_off_and_on_keeps_its_channels(fw):
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 6))).advanced()
    p.click('1  ', 'Channels', 'Channels')
    assert 'Channels Right' in p.captions()
    p.click('Band', 'Band')
    assert p.captions()[:2] == ['Band On', 'Channels Right'] and p.ui.draft.bands[0].enabled == 3
    p.click('Band')
    p.ret()
    p.click('2  ')  # an off band, opened next: it takes nothing from the last one's
    p.click('Band')
    assert p.captions()[:2] == ['Band On', 'Channels Both']


def test_a_gain_picked_for_an_off_band_turns_it_on_with_its_channels(fw):
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 6))).advanced()
    p.click('1  ', 'Channels', 'Channels', 'Band', 'Gain', '+3.0 dB')
    assert p.captions()[:2] == ['Band On', 'Channels Right']


def test_a_gain_picked_for_a_band_in_use_keeps_its_side_and_other_picks_turn_none_on(fw):
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 6, enabled=2))).advanced()
    p.click('1  ')
    assert p.captions()[:2] == ['Band On', 'Channels Left']
    p.click('Gain', '+3.0 dB')
    assert p.captions()[:2] == ['Band On', 'Channels Left']
    p.click('Band')  # off
    p.ret()
    p.click('Balance', 'R 1.0 dB', 'Preamp', '-3.0 dB', '1  ')
    assert p.captions()[0] == 'Band Off'


def bands_shown(p):
    return [int(m[1]) for text in p.captions() if (m := re.match(r'(\d+)  ', text))]


def test_every_band_of_a_long_preset_is_on_the_page_with_one_to_spare(fw):
    """docs/internals.md: ten band rows, plus a spare past the last used band, up to 30."""
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 6, count=12))).advanced()
    assert bands_shown(p) == list(range(1, 14))
    p.click('12  ', 'Gain', '+2.0 dB')
    p.ret()
    p.click('13  ', 'Gain', '+1.0 dB')
    p.ret()
    assert bands_shown(p) == list(range(1, 15))
    p.click('Apply changes')
    s = p.card.state()
    assert s.peq.count == 13 and [s.peq.bands[k].gain for k in (0, 11, 12)] == [6, 2, 1]
    full = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 6, count=BANDS))).advanced()
    assert bands_shown(full) == list(range(1, BANDS + 1))


def test_a_card_app_s_preset_under_an_open_band_takes_none_of_its_channels(fw):
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 6))).advanced()
    p.click('1  ', 'Channels', 'Channels', 'Band')
    assert ask(fw, p.card, b'a1\nFilter 1: OFF PK Fc 2000 Hz Gain 6 dB Q 1\n').startswith(b'a1 ok')
    p.settle()
    p.click('Band')
    assert p.captions()[:2] == ['Band On', 'Channels Both']


def test_a_band_past_the_count_joins_the_preset(fw):
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 6))).advanced()
    p.click('2  ')
    assert p.ui.draft.count == 2


def adjust(fw, what='Frequency'):
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 6))).advanced()
    p.click('1  ')
    p.click(what)
    return p


def test_the_frequency_menu_and_its_edit(fw):
    p = adjust(fw)
    assert p.ui.screen == ADJUST and p.captions() == ['Band 1 Frequency (Hz)', 'Raise 1 Hz', 'Lower 1 Hz', 'Step 1 Hz']
    edit = p.edit()
    assert p.parent[edit] == p.page and p.text[edit] == '1000' and p.ui.edit == edit
    assert p.handlers(edit, EVT_FOCUS) and not p.handlers(edit, EVT_IM_ACTION)
    p.click('Step', 'Raise')
    assert p.ui.draft.bands[0].frequency == 1010 and p.text[p.edit()] == '1010' and 'Step 10 Hz' in p.captions()


def test_a_typed_number_is_taken_and_anything_else_shows_the_value_again(fw):
    p = adjust(fw)
    p.text[p.edit()] = '440'
    p.handler(p.edit(), EVT_VALUE_CHANGED)()
    p.settle()
    assert p.ui.draft.bands[0].frequency == 440 and p.ui.dirty and p.text[p.edit()] == '440'
    p.text[p.edit()] = '4x0'
    p.handler(p.edit(), EVT_VALUE_CHANGED)()
    assert p.pending('render') and p.ui.draft.bands[0].frequency == 440
    p.settle()
    assert p.text[p.edit()] == '440'


def test_a_value_change_from_a_replaced_edit_is_ignored(fw):
    p = adjust(fw)
    stale = p.handler(p.edit(), EVT_VALUE_CHANGED)
    p.ui.edit = 0  # render let it go
    p.text[p.edit()] = '440'
    assert stale() == 0 and p.ui.draft.bands[0].frequency == 1000 and not p.pending('render')


def test_q_s_menu_has_no_step(fw):
    p = adjust(fw, 'Q')
    assert p.captions() == ['Band 1 Q', 'Raise 0.05', 'Lower 0.05'] and p.text[p.edit()] == '1.00'


def test_the_value_row_opens_t9_s_numbers_with_the_value_selected(fw):
    p = adjust(fw)
    p.click('Band 1 Frequency')
    assert p.focused[-1] == (p.edit(), 1) and not p.pending('render')  # a render would close it
    assert struct.unpack_from('<Q', p.im, IM_WIDGET)[0] == p.edit()
    assert p.run('numbers') == RET_REPEAT  # the keyboard isn't up yet
    p.keyboard_opens()
    assert p.run('numbers') == RET_REMOVE and p.ui.keyboard_timer == 0
    assert p.pages == [(p.panel, 'symnum')]
    assert p.selected[-1] == (p.edit(), 0, 4)  # "1000": the first key replaces it


def test_a_keyboard_that_never_opens_is_given_up_after_twenty_looks(fw):
    p = adjust(fw)
    p.handler(p.edit(), EVT_FOCUS)()
    results = [p.run('numbers') for _ in range(20)]
    assert results == [RET_REPEAT] * 19 + [RET_REMOVE] and not p.pages


def test_another_edit_s_keyboard_is_not_this_one_s(fw):
    p = adjust(fw)
    p.handler(p.edit(), EVT_FOCUS)()
    p.keyboard_opens()
    struct.pack_into('<Q', p.im, IM_WIDGET, p.edit() + 1)
    assert p.run('numbers') == RET_REPEAT and not p.pages


def test_a_render_lets_t9_go_before_replacing_its_edit(fw):
    p = adjust(fw)
    p.handler(p.edit(), EVT_FOCUS)()
    old = p.edit()
    p.click('Raise')
    requests = p.requests
    assert requests[-1] == 0 and p.edit() != old and p.ui.keyboard_timer == 0


def test_the_keyboards_ok_takes_the_name_typed(fw):
    """Stock's edit acts on it (closes the keyboard, then EVT_VALUE_CHANGED) only when its action text is done or next."""
    p = page(fw, files={f'{SAVED}/Rock.peq': b'x'}).advanced()
    props: dict[tuple[int, bytes], bytes] = {}
    fw.mock('widget_set_prop_str', lambda w, k, v, *_: props.__setitem__((w, C.string_at(k)), C.string_at(v)))
    p.click('Presets', 'Rename a preset', 'Rock.peq')
    edit = p.edit()
    p.text[edit] = 'Jazz'
    if props.get((edit, b'action_text'), b'') in (b'done', b'next'):
        p.handler(edit, EVT_VALUE_CHANGED)()
        p.settle()
    assert f'{SAVED}/Jazz.peq' in p.card.files and p.title() == 'Renamed to Jazz'


@pytest.mark.parametrize('pick, value, title, rows, row', (('Balance', 0, 'Balance', 49, 24), ('Balance', -3, 'Balance', 49, 18),
                                                          ('Preamp', None, 'Preamp', 74, 0), ('Preamp', -3, 'Preamp', 74, 31)))
def test_a_picker_opens_centred_on_its_value(fw, pick, value, title, rows, row):
    s = state(fw, EQ_PEQ, peq=peak(fw, 6))
    if pick == 'Balance':
        s.peq.balance = value
    elif value is not None:
        s.peq.automatic, s.peq.preamp = 2, value
    p = page(fw, s).advanced()
    p.click(pick)
    rh, height = fw.fn('page_h', C.c_int, C.c_int)(48), (290 - 48) // fw.fn('page_h', C.c_int, C.c_int)(48) * fw.fn('page_h', C.c_int, C.c_int)(48)
    assert p.title() == title and len(p.rows()) == rows and p.props[(p.ui.view, '_ringnav_count')] == rows
    assert p.props[(p.ui.view, '_ringnav_index')] == row and not p.ui.graph
    offset = p.props[(p.ui.view, 'offset')]
    assert offset == max(0, min(row * rh - (height - rh) // 2, rows * rh - height))
    if pick == 'Balance':
        assert p.captions()[0] == 'L 12.0 dB' and p.captions()[24] == 'Centre' and p.captions()[-1] == 'R 12.0 dB'
    else:
        assert p.captions()[0].startswith('Auto (') and p.captions()[1] == '+12.0 dB' and p.captions()[-1] == '-24.0 dB'


@pytest.mark.parametrize('visible', [3, 5])
def test_the_width_picked_leaves_the_wheel_on_its_row(fw, visible):
    p = page(fw).advanced()
    rh = fw.fn('page_h', C.c_int, C.c_int)(48)
    p.props[(p.page, 'h')] = 48 + visible * rh
    p.click('Presets', 'Save editor preset', 'Stereo Width', '140%')
    at, count = (p.props[(p.ui.view, k)] for k in ('_ringnav_index', '_ringnav_count'))
    assert p.captions()[at] == 'Stereo Width 140%' and count == len(p.rows())  # another count, and ringnav starts at the top
    assert p.props[(p.ui.view, 'offset')] == max(0, at + 1 - visible) * rh


def test_a_picked_preamp_at_its_top_opens_on_its_row_not_auto(fw):
    s = state(fw, EQ_PEQ, peq=peak(fw, 6))
    s.peq.automatic, s.peq.preamp = 2, 15  # past the picker's +12.0
    p = page(fw, s).advanced()
    p.click('Preamp')
    assert p.props[(p.ui.view, '_ringnav_index')] == 1


def test_the_gain_picker_is_the_band_s(fw):
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 6))).advanced()
    p.click('1  ', 'Gain')
    assert p.title() == 'Band 1 Gain' and len(p.rows()) == 97 and p.props[(p.ui.view, '_ringnav_index')] == 36
    p.ret()
    assert p.ui.screen == BAND


def test_a_kept_screen_keeps_its_selection_and_scroll(fw):
    p = page(fw).advanced()
    view = p.ui.view
    p.props[(view, '_ringnav_index')], p.props[(view, 'yoffset')] = 5, 96
    p.click('Enabled On')
    assert p.props[(p.ui.view, '_ringnav_index')] == 5 and p.props[(p.ui.view, 'offset')] == 96
    p.click('Reset to defaults', 'Reset all bands? Confirm')
    p.props[(p.ui.view, '_ringnav_index')], p.props[(p.ui.view, 'yoffset')] = 5, 96
    p.click('Apply changes')  # a status message in the title, the rows kept
    assert p.title() == 'Applied' and p.props[(p.ui.view, '_ringnav_index')] == 5 and p.props[(p.ui.view, 'offset')] == 96


# The presets' screens.

def test_the_presets_screen_lists_saved_presets_sorted(fw):
    p = page(fw, files={f'{SAVED}/b.peq': b'x', f'{SAVED}/a.peq': b'x', f'{SAVED}/notes.txt': b'x'}).advanced()
    p.click('Presets')
    assert p.captions() == ['Stock presets', 'Import from SD /EQ', 'Export to SD /EQ', 'Save editor preset', 'Rename a preset',
                            'Delete a preset', 'a.peq', 'b.peq']
    assert p.title() == 'Presets' and not p.ui.graph and p.ui.bar is None
    rows = dict(p.rows())
    assert all(p.chevron(rows[t]) for t in p.captions()[:6] if t != 'Export to SD /EQ')  # Export opens no screen
    assert not p.chevron(rows['Export to SD /EQ']) and not p.chevron(rows['a.peq'])


def test_more_than_a_page_of_presets_pages(fw):
    files = {f'{SAVED}/{k:03}.peq': b'x' for k in range(130)}
    p = page(fw, files=files).advanced()
    p.click('Presets')
    assert p.title() == 'Presets 1/2' and p.captions()[6:8] == ['Next page', '000.peq'] and p.captions()[-1] == '127.peq'
    assert len(p.rows()) == 6 + 1 + 128
    p.click('Next page')
    assert p.title() == 'Presets 2/2' and p.captions()[6:] == ['Previous page', '128.peq', '129.peq']
    p.click('Previous page')
    assert p.title() == 'Presets 1/2'


def test_a_page_the_card_no_longer_fills_is_its_last(fw):
    files = {f'{SAVED}/{k:03}.peq': b'x' for k in range(130)}
    p = page(fw, files=files).advanced()
    p.click('Presets', 'Next page')
    del p.card.files[f'{SAVED}/128.peq'], p.card.files[f'{SAVED}/129.peq']  # gone from the card meanwhile
    p.props[(p.ui.view, '_ringnav_index')] = 8  # the wheel's row: 129.peq
    p.click('128.peq')
    assert p.ui.file_page == 0 and p.title() == 'Cannot read preset; settings unchanged' and p.captions()[6] == '000.peq'
    assert p.props[(p.ui.view, 'offset')] == 0 and p.props[(p.ui.view, '_ringnav_index')] == 0


def test_saving_offers_ten_slots_and_asks_before_replacing(fw):
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 6))).advanced()
    p.click('Presets', 'Save editor preset')
    options = ('Output gain', 'Crossfeed', 'DSE', 'Presets', 'Stereo Width', 'Smart Width', 'Dynamics')
    assert p.captions()[:len(options)] == [f'{label} Keep current' for label in options]
    assert p.captions()[len(options):] == [f'Save as Manual {k:02}' for k in range(1, 11)] and p.title() == 'Save editor preset'
    p.click('Save as Manual 03')
    assert f'{SAVED}/Manual 03.peq' in p.card.files and p.title() == 'Preset saved; active EQ unchanged'
    assert 'Save as Manual 03' not in p.captions()
    p.click('Update Manual 03')
    assert p.captions() == ['Replace existing preset? Confirm', 'Cancel replacement'] and p.ui.screen == CONFIRM
    assert p.props[(p.ui.view, '_ringnav_index')] == 1  # it opens on Cancel, as every confirm does
    assert p.props[(p.ui.view, '_ringnav_count')] == 2  # which the list keeps only on a view it knows the rows of
    p.click('Cancel replacement')
    assert p.ui.screen == SAVES


def fail_lookup(fw, card, destination, error):
    def lookup(path, *_):
        if C.string_at(path).decode() != destination:
            return card.access(path)
        card.errno()[0] = error
        return -1
    fw.mock('fw_access', lookup)


def test_a_failed_slot_lookup_never_bypasses_replace_confirmation(fw):
    path = f'{SAVED}/Manual 01.peq'
    p = page(fw, files={path: b'mine'}).advanced()
    p.click('Presets', 'Save editor preset')
    fail_lookup(fw, p.card, path, 5)  # EIO
    p.click('Save as Manual 01')
    assert p.title() == 'Save failed; settings unchanged' and p.ui.screen == SAVES
    assert p.card.files[path] == b'mine' and path + '.tmp' not in p.card.files
    fw.mock('fw_access', p.card.access)
    p.click('Save as Manual 01')
    assert p.ui.screen == CONFIRM and p.card.files[path] == b'mine'
    p.click('Replace existing preset? Confirm')
    assert p.title() == 'Preset saved; active EQ unchanged'
    assert p.card.files[path].startswith(b'Q2PEQ02\0')


def test_a_failed_save_says_so(fw):
    p = page(fw).advanced()
    p.click('Presets', 'Save editor preset')
    p.card.fail_writes = True
    p.click('Save as Manual 01')
    assert p.title() == 'Save failed; settings unchanged' and f'{SAVED}/Manual 01.peq' not in p.card.files


@pytest.mark.parametrize('call', ['fw_fwrite', 'fw_fflush', 'fw_fclose', 'fw_rename'])
def test_a_write_that_fails_part_way_keeps_the_last_good_file_and_is_never_called_saved(fw, call):
    """docs/internals.md: written whole (.tmp, fsync, rename), and a failed save says so. The card or the flash fills up
    after the file was opened: a preset, the EQ that plays and a card app's request each keep what was there."""
    path = f'{SAVED}/Manual 01.peq'
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 6)), {path: b'Q2PEQ02\0' + bytes(peak(fw, 2))}).advanced()
    p.click('1  ', 'Gain', '+3.0 dB')
    p.ret()
    card, kept = p.card, dict(p.card.files)

    def on_the_q2(f):
        return card.open[f][0].startswith('/mnt/')  # not the app's answer, in /tmp

    def close(f, *_):
        failed = on_the_q2(f)
        card.fclose(f)
        return -failed

    fw.mock(call, {
        'fw_fwrite': lambda data, size, n, f, *_: card.fwrite(data, size, n // 2 if n > 8 and on_the_q2(f) else n, f),
        'fw_fflush': lambda f, *_: -on_the_q2(f),
        'fw_fclose': close,
        'fw_rename': lambda old, new, *_: -1 if C.string_at(new).startswith(b'/mnt/') else card.rename(old, new)}[call])
    p.click('Presets', 'Save editor preset', 'Save as Manual 01', 'Replace existing preset? Confirm')
    assert p.title() == 'Save failed; settings unchanged' and card.files == kept
    p.ret()
    p.ret()
    p.click('Apply changes')
    assert p.title() == 'Apply failed; active EQ unchanged' and card.files == kept
    assert ask(fw, card, b'a1\nFilter 1: ON PK Fc 2000 Hz Gain 1 dB Q 1\n') == b"a1 error Couldn't save the EQ\n"
    assert card.files[ACTIVE] == kept[ACTIVE] and not fw.calls('stock_eq_trampoline')


EDITS = {  # each edit that saves the whole EQ state, and whether it says it was saved
    '3EQ slider': lambda fw, p: fw.fn('peq_ui__e3_flush', C.c_int)() == 1,
    '3EQ switch': lambda fw, p: (fw.fn('peq_ui__e3_switch', None, C.c_int)(1), p.e3.status != b'Switch failed; EQ unchanged')[1],
    'Apply': lambda fw, p: not fw.fn('peq_ui__apply', C.c_char_p, C.c_int)(0),
    'PEQ switch': lambda fw, p: (p.click('Enabled'), p.title() != 'Switch failed; EQ unchanged')[1],
    'card app': lambda fw, p: not fw.fn('eq_set', C.c_char_p, C.c_void_p, C.c_int)(None, EQ_OFF),
}


def edited(fw, s):
    """Advanced over the saved state s, a slider's and a band's gain changed and not saved yet."""
    p = page(fw, s).advanced()
    p.e3.gain[0], p.e3.dirty, p.ui.draft.bands[0].gain, p.ui.dirty = 5, 1, 4, 1
    return p


def unreadable(fw, card, error, name=ACTIVE):
    """name fails to open for reading with errno error, or with error None opens and fails its reads."""
    def fopen(path, mode, *_):
        if C.string_at(path) == name.encode() and b'r' in C.string_at(mode) and error:
            card.errno()[0] = error
            return 0
        return card.fopen(path, mode)
    bad = lambda f: f in card.open and card.open[f][0] == name
    fw.mock('fw_fopen', fopen)
    fw.mock('fw_fread', lambda out, size, n, f, *_: 0 if not error and bad(f) else card.fread(out, size, n, f))
    fw.mock('fw_ferror', lambda f, *_: int(not error and bad(f)))


def readable(fw, card):
    fw.mock('fw_fopen', card.fopen)
    fw.mock('fw_fread', card.fread)
    fw.mock('fw_ferror', lambda *_: 0)


@pytest.mark.parametrize('error', [24, 12, 5, None], ids=['EMFILE', 'ENOMEM', 'EIO', 'a failed read'])
@pytest.mark.parametrize('edit', EDITS)
def test_an_edit_isnt_saved_over_an_eq_that_cant_be_read(fw, edit, error):
    """Each edit reads the saved state, changes its part and saves it whole. With the read failed it went on from the
    defaults, so a slider's save lost the PEQ's bands and Apply the 3EQ's gains. It says it wasn't saved, the file stays
    as it was, and the same edit goes through once the file reads again, with the rest of the state kept."""
    p = edited(fw, state(fw, EQ_PEQ, gains=(3, -2, 1), peq=peak(fw, 6)))
    if edit == 'card app':
        p.e3.dirty = 0  # a slider's unsaved gain is saved first, and would stop it there
    before = dict(p.card.files)
    unreadable(fw, p.card, error)
    assert not EDITS[edit](fw, p)
    assert p.card.files == before
    readable(fw, p.card)
    if edit != '3EQ slider':
        p.e3.status = None
    assert EDITS[edit](fw, p)
    after = p.card.state()
    assert after.eq3.bands[1].gain == -2 and after.eq3.bands[2].gain == 1
    assert after.peq.bands[0].gain == (4 if edit == 'Apply' else 6)


@pytest.mark.parametrize('held', [None, b'junk'], ids=['no file', 'no record'])
@pytest.mark.parametrize('edit', EDITS)
def test_an_edit_replaces_a_missing_or_damaged_eq(fw, edit, held):
    p = edited(fw, state(fw, EQ_PEQ, peq=peak(fw, 6)))
    del p.card.files[ACTIVE]
    if held:
        p.card.files[ACTIVE] = held
    assert EDITS[edit](fw, p) and p.card.state()


@pytest.mark.parametrize('error, aside', [(5, True), (None, True), (24, False)], ids=['EIO', 'a failed read', 'EMFILE'])
def test_an_eq_that_stays_unreadable_is_set_aside_at_the_third_edit(fw, error, aside):
    """So the EQ can be changed again (blob_load), with the old file kept; a Q2 short of descriptors sets nothing aside."""
    p = edited(fw, state(fw, EQ_PEQ, peq=peak(fw, 6)))
    before = p.card.files[ACTIVE]
    unreadable(fw, p.card, error)
    slider = EDITS['3EQ slider']
    assert [slider(fw, p) for _ in range(3)] == [False, False, aside]
    if aside:
        assert p.card.files[ACTIVE + '.bad'] == before and p.card.state().eq3.bands[0].gain == 5
    else:
        assert p.card.files[ACTIVE] == before and ACTIVE + '.bad' not in p.card.files


def test_deleting_asks_then_deletes(fw):
    p = page(fw, files={f'{SAVED}/a.peq': b'x'}).advanced()
    p.click('Presets', 'Delete a preset', 'a.peq')
    assert p.captions() == ['Delete a.peq? Confirm', 'Cancel']
    assert p.props[(p.ui.view, '_ringnav_index')] == 1  # it opens on Cancel: a second Centre deletes nothing
    assert p.props[(p.ui.view, '_ringnav_count')] == 2  # which the list keeps only on a view it knows the rows of
    rh = fw.fn('page_h', C.c_int, C.c_int)(48)
    shrunk = [h for (w, k), h in p.props.items() if k == 'resized' and w in p.alive]
    assert shrunk == [2 * rh, 2 * rh]  # the list and its view end at the last row: no white below
    p.click('Delete a.peq? Confirm')
    assert f'{SAVED}/a.peq' not in p.card.files and p.title() == 'Deleted a.peq; active EQ unchanged'
    p.ret()
    assert p.ui.screen == PRESETS


def test_resetting_asks_first_and_opens_on_cancel(fw):
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 6))).advanced()
    p.click('Reset to defaults')
    assert p.captions() == ['Reset all bands? Confirm', 'Cancel'] and p.ui.screen == CONFIRM
    assert p.props[(p.ui.view, '_ringnav_index')] == 1 and p.props[(p.ui.view, '_ringnav_count')] == 2
    assert p.title() == 'Reset to defaults'
    assert p.ui.draft.bands[0].gain != 0 and not p.ui.dirty
    p.click('Cancel')
    assert p.props[(p.ui.view, '_ringnav_index')] == 1 and p.captions()[1] == 'Reset to defaults'  # where the user was
    assert p.ui.screen == HOME and p.ui.draft.bands[0].gain != 0 and not p.ui.dirty
    p.click('Reset to defaults')
    p.ret()
    assert p.ui.screen == HOME and p.ui.draft.bands[0].gain != 0 and not p.ui.dirty
    assert p.props[(p.ui.view, '_ringnav_index')] == 1
    p.click('Reset to defaults', 'Reset all bands? Confirm')
    assert p.props[(p.ui.view, '_ringnav_index')] == 1
    assert p.ui.screen == HOME and p.ui.draft.bands[0].gain == 0 and p.ui.dirty
    assert p.title() == 'Reset; choose Apply to activate'


def test_a_failed_delete_says_so(fw):
    p = page(fw, files={f'{SAVED}/a.peq': b'x'}).advanced()
    p.click('Presets', 'Delete a preset', 'a.peq')
    fw.mock('fw_unlink', lambda *_: -1)
    p.click('Delete a.peq? Confirm')
    assert p.title() == 'Delete failed; preset kept'


def test_the_stock_presets(fw):
    p = page(fw, files={f'{SAVED}/Mix.peq': b'x'}).advanced()
    p.click('Presets', 'Stock presets')
    assert p.captions() == ['Pop', 'Rock', 'Dance', 'Blues', 'Metal', 'Vocal', 'Classical', 'Jazz']
    p.click('Jazz')
    assert p.ui.screen == HOME and 'Presets Jazz' in p.captions() and p.captions()[0] == 'Apply changes'


def test_an_import_with_a_bad_line_says_which(fw):
    p = page(fw, files={f'{IMPORT}/x.txt': b'Preamp: -3 dB\nnonsense\n'}).advanced()
    p.click('Presets', 'Import from SD /EQ')
    assert p.captions() == ['Import all', 'x.txt'] and p.title() == 'Presets'
    p.click('x.txt')
    assert p.title() == 'Line 2: unsupported command' and f'{SAVED}/x.peq' not in p.card.files


def test_an_import_file_with_a_capital_extension_is_listed_and_imported(fw):
    p = importing(fw, {'HD600.TXT': b'Preamp: -3 dB\n'})
    assert 'HD600.TXT' in p.captions()
    p.click('HD600.TXT')
    assert f'{SAVED}/HD600.peq' in p.card.files


def test_an_import_list_leaves_out_macos_sidecar_files(fw):
    p = page(fw, files={f'{IMPORT}/x.txt': b'Preamp: -3 dB\n', f'{IMPORT}/._x.txt': b'\x00\x05\x16\x07'}).advanced()
    p.click('Presets', 'Import from SD /EQ')
    assert p.captions() == ['Import all', 'x.txt']


def room(fw, free=64 << 20):
    fw.mock('fw_statfs', lambda path, out, *_: (C.c_uint.from_address(out + 4).__setattr__('value', 1),
                                                C.c_uint.from_address(out + 28).__setattr__('value', free), 0)[2])


def importing(fw, files):
    room(fw)
    p = page(fw, files={f'{IMPORT}/{n}': b for n, b in files.items()}).advanced()
    p.click('Presets', 'Import from SD /EQ')
    return p


def test_import_all_saves_the_new_names_and_counts_the_rest(fw):
    good = b'Preamp: -3 dB\nFilter 1: ON PK Fc 500 Hz Gain -3 dB Q 2\n'
    p = page(fw, files={f'{IMPORT}/a.txt': good, f'{IMPORT}/b.txt': b'nonsense\n', f'{IMPORT}/c.txt': good,
                        f'{SAVED}/c.peq': b'mine'})
    room(fw)
    p = p.advanced()
    p.click('Presets', 'Import from SD /EQ')
    assert p.captions()[0] == 'Import all'
    p.click('Import all')
    assert f'{SAVED}/a.peq' in p.card.files and f'{SAVED}/b.peq' not in p.card.files
    assert p.card.files[f'{SAVED}/c.peq'] == b'mine' and p.ui.screen == IMPORTS
    assert not [n for n in p.card.files if n.endswith('.tmp')]
    assert p.title() == 'Imported 1; 1 already saved; 1 failed'


@pytest.mark.parametrize('export', (False, True), ids=('import', 'export'))
def test_a_failed_destination_lookup_skips_only_that_preset_and_counts_a_failure(fw, export):
    source, target = f'{IMPORT}/{{}}.txt', f'{SAVED}/{{}}.peq'
    data = b'Preamp: -3 dB\nFilter 1: ON PK Fc 500 Hz Gain -3 dB Q 2\n'
    if export:
        source, target = target, source
        data = b'Q2PEQ02\0' + bytes(default(fw))
    old, new = target.format('a'), target.format('b')
    room(fw)
    p = page(fw, files={**MOUNTED, source.format('a'): data, source.format('b'): data, old: b'mine'}).advanced()
    p.click('Presets')
    if not export:
        p.click('Import from SD /EQ')
    action = 'Export to SD /EQ' if export else 'Import all'
    fail_lookup(fw, p.card, old, 13)  # EACCES
    p.click(action)
    assert p.title() == ('Exported 1; 0 already there; 1 failed' if export else 'Imported 1; 0 already saved; 1 failed')
    assert p.card.files[old] == b'mine' and p.card.files[new]
    assert not any(name.endswith('.tmp') for name in p.card.files)
    fw.mock('fw_access', p.card.access)
    p.click(action)
    assert p.title() == ('Exported 0; 2 already there; 0 failed' if export else 'Imported 0; 2 already saved; 0 failed')
    assert p.card.files[old] == b'mine'


def test_import_all_writes_at_most_the_page_shown(fw):
    good = b'Preamp: -3 dB\n'
    p = importing(fw, {f'{k:03}.txt': good for k in range(130)})
    assert p.captions()[:2] == ['Import this page', 'Next page']
    assert p.props[(p.ui.view, '_ringnav_index')] == 1  # the first file: Import all is a tick up
    syncs = []
    fw.mock('fw_fsync', lambda *_: syncs.append(1) or 0)
    p.click('Import this page')
    assert len(syncs) == 128 and p.title() == 'Imported 128; 0 already saved; 0 failed'
    assert f'{SAVED}/127.peq' in p.card.files and f'{SAVED}/128.peq' not in p.card.files
    p.click('Next page')
    assert p.captions()[:2] == ['Import this page', 'Previous page']
    assert p.props[(p.ui.view, '_ringnav_index')] == 1
    p.click('Import this page')
    assert p.title() == 'Imported 2; 0 already saved; 0 failed' and f'{SAVED}/129.peq' in p.card.files


def test_import_all_stops_when_the_card_is_nearly_full(fw):
    good = b'Preamp: -3 dB\n'
    p = importing(fw, {'a.txt': good, 'b.txt': good})
    room(fw, 1 << 19)
    p.click('Import all')
    assert not [n for n in p.card.files if n.startswith(SAVED)]
    assert p.title() == 'Imported 0; 0 already saved; 0 failed; storage full'


def test_no_imports_says_why(fw):
    p = page(fw).advanced()
    p.click('Presets', 'Import from SD /EQ')
    assert p.captions() == [] and p.title() == 'Folder missing or unavailable'


MOUNTED = {'/proc/mounts': b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'}  # the card in (card_mounted)


def test_export_then_import_all_gives_the_presets_back(fw):
    a = default(fw)
    a.count, a.preamp, a.balance, a.automatic = 6, -4.5, 1.5, 1
    for k, band in enumerate([(1, 0, 1000.0, -3.5, 0.7071067811865476), (2, 1, 105.0, 6.0, 0.7),
                              (3, 2, 9000.0, -2.0, 1.41), (0, 0, 63.0, 0.0, 1.41),
                              (1, 1, 31.0, 4.0, 0.5), (3, 0, 4000.0, 2.5, 3.0)]):
        a.bands[k] = Band(*band)
    b = default(fw)  # the editor's own: ten bands, off, with a balance to the other side
    b.balance = -2.0
    room(fw)
    p = page(fw, files={**MOUNTED, f'{SAVED}/A.peq': b'Q2PEQ02\0' + bytes(a), f'{SAVED}/B.peq': b'Q2PEQ02\0' + bytes(b)}).advanced()
    p.click('Presets', 'Export to SD /EQ')
    assert p.title() == 'Exported 2; 0 already there; 0 failed' and p.ui.screen == PRESETS
    assert not [n for n in p.card.files if n.endswith('.tmp')]
    assert p.card.files[f'{IMPORT}/A.txt'].startswith(b'Preamp: -4.5 dB\nChannel: L\nPreamp: -1.5 dB\nChannel: all\n')
    del p.card.files[f'{SAVED}/A.peq'], p.card.files[f'{SAVED}/B.peq']  # an empty Q2
    p.click('Import from SD /EQ', 'Import all')
    assert p.title() == 'Imported 2; 0 already saved; 0 failed'
    for name, want in ('A', a), ('B', b):
        got = Preset.from_buffer_copy(p.card.files[f'{SAVED}/{name}.peq'], 8)
        assert (got.count, got.preamp, got.balance, got.automatic) == (want.count, want.preamp, want.balance, 1)
        for g, w in zip(got.bands[:got.count], want.bands[:want.count]):
            assert (g.enabled, g.type, g.gain) == (w.enabled, w.type, w.gain)
            assert g.frequency == pytest.approx(w.frequency, rel=1e-14) and g.q == pytest.approx(w.q, rel=1e-14)


@pytest.mark.parametrize('fails', [False, True])
def test_export_counts_a_preset_once_it_is_on_the_card_under_its_name(fw, fails):
    """The page's "Exported" is when the card comes out. FAT writes a renamed file's first cluster and size with its
    inode, up to half a minute later, so each file is synced under its name; one that can't be counts as failed and is
    gone, as the next export keeps any file it finds."""
    x = b'Q2PEQ02\0' + bytes(default(fw))
    names = ['Björk', 'Rock 100%']
    p = page(fw, files={**MOUNTED, **{f'{SAVED}/{n}.peq': x for n in names}}).advanced()
    events, rename = [], p.card.rename
    fw.mock('fw_fileno', lambda f, *_: f)
    def sync(f, *_):
        path = p.card.open[f][0]
        events.append(('sync', path))
        return -(fails and path == f'{IMPORT}/Björk.txt')
    fw.mock('fw_fsync', sync)
    fw.mock('fw_rename', lambda old, new, *_: events.append(('rename', C.string_at(new).decode())) or rename(old, new))
    p.click('Presets', 'Export to SD /EQ')
    for n in names:
        file = f'{IMPORT}/{n}.txt'
        assert [e for e in events if e[1].startswith(file)] == [('sync', file + '.tmp'), ('rename', file), ('sync', file)]
    assert C.string_at(fw.calls('fw_fopen')[-1][1][0]).decode() == IMPORT  # the folder, new to the card as well
    assert p.title() == ('Exported 1; 0 already there; 1 failed' if fails else 'Exported 2; 0 already there; 0 failed')
    assert (f'{IMPORT}/Björk.txt' in p.card.files) == (not fails) and not p.card.open
    fw.mock('fw_fsync', lambda *_: 0)
    p.click('Export to SD /EQ')
    assert p.title() == ('Exported 1; 1 already there; 0 failed' if fails else 'Exported 0; 2 already there; 0 failed')
    assert all(p.card.files[f'{IMPORT}/{n}.txt'].startswith(b'Preamp: ') for n in names)


def test_export_keeps_a_file_already_on_the_card(fw):
    x = b'Q2PEQ02\0' + bytes(default(fw))
    p = page(fw, files={**MOUNTED, f'{IMPORT}/a.txt': b'mine', f'{SAVED}/a.peq': x, f'{SAVED}/b.peq': x}).advanced()
    p.click('Presets', 'Export to SD /EQ')
    assert p.title() == 'Exported 1; 1 already there; 0 failed'
    assert p.card.files[f'{IMPORT}/a.txt'] == b'mine' and f'{IMPORT}/b.txt' in p.card.files


def test_export_counts_a_preset_that_does_not_load_as_failed(fw):
    x = b'Q2PEQ02\0' + bytes(default(fw))
    p = page(fw, files={**MOUNTED, f'{SAVED}/bad.peq': b'x', f'{SAVED}/good.peq': x}).advanced()
    p.click('Presets', 'Export to SD /EQ')
    assert p.title() == 'Exported 1; 0 already there; 1 failed'
    assert f'{IMPORT}/good.txt' in p.card.files and not [n for n in p.card.files if n.startswith(f'{IMPORT}/bad')]


def test_export_without_a_card_or_a_preset_says_why(fw):
    p = page(fw, files={f'{SAVED}/a.peq': b'Q2PEQ02\0' + bytes(default(fw))}).advanced()
    p.click('Presets', 'Export to SD /EQ')
    assert p.title() == 'Folder missing or unavailable' and not [n for n in p.card.files if n.startswith(IMPORT)]
    p = page(fw, files=MOUNTED).advanced()
    p.click('Presets', 'Export to SD /EQ')
    assert p.title() == 'No presets found' and not [n for n in p.card.files if n.startswith(IMPORT)]


def test_renaming_opens_the_name_with_the_keyboard_up(fw):
    p = page(fw, files={f'{SAVED}/Rock.peq': b'x'}).advanced()
    p.click('Presets', 'Rename a preset', 'Rock.peq')
    edit = p.edit()
    assert p.ui.screen == NAMING and p.captions() == ['Rename'] and p.text[edit] == 'Rock' and p.title() == ''
    assert p.props[(edit, 'select_none_when_focused')] == 1 and p.focused[-1] == (edit, 1)
    assert p.handlers(edit, EVT_IM_ACTION) and not p.handlers(edit, EVT_FOCUS)
    p.text[edit] = 'Jazz'
    p.handler(edit, EVT_IM_ACTION)()
    p.handler(edit, EVT_VALUE_CHANGED)()  # Done sends both: renamed once
    p.settle()
    assert f'{SAVED}/Jazz.peq' in p.card.files and p.ui.screen == PRESETS and p.title() == 'Renamed to Jazz'


def test_return_from_the_name_goes_back_to_the_list(fw):
    p = page(fw, files={f'{SAVED}/Rock.peq': b'x'}).advanced()
    p.click('Presets', 'Rename a preset', 'Rock.peq')
    p.ret()
    assert p.ui.screen == RENAMES and p.captions() == ['Rock.peq'] and p.card.files[f'{SAVED}/Rock.peq'] == b'x'


def test_a_tap_on_the_row_renames_through_the_edit_s_blur_once(fw):
    p = page(fw, files={f'{SAVED}/Rock.peq': b'x'}).advanced()
    p.click('Presets', 'Rename a preset', 'Rock.peq')
    p.text[p.edit()] = 'Jazz'
    row = p.rows()[0][1]
    p.handler(p.edit(), EVT_VALUE_CHANGED)()  # the blur, as the touch leaves the edit
    p.handler(row, EVT_CLICK)()  # then the row's own click: renamed already
    p.settle()
    assert sorted(p.card.files) == [ACTIVE, f'{SAVED}/Jazz.peq'] and p.ui.screen == PRESETS and p.title() == 'Renamed to Jazz'


def test_return_steps_back_and_leaves_from_the_main_screen(fw):
    p = page(fw).advanced()
    p.click('Presets', 'Stock presets')
    p.ret()
    assert p.ui.screen == PRESETS
    p.ret()
    assert p.ui.screen == HOME and not fw.calls('navigator_back')
    p.ret()
    assert fw.calls('navigator_back')


def test_return_on_a_confirm_goes_back_to_the_screen_it_came_from(fw):
    """Cancel on a confirm goes back to the screen it came from, and Return must too: from Save editor preset,
    Return on Update used to land on the Presets menu and drop the save choices made."""
    p = page(fw, files={f'{SAVED}/Desk.peq': b'Q2PEQ02\0' + bytes(peak(fw))}).advanced()
    p.click('Presets', 'Desk.peq', 'Apply changes', 'Presets', 'Save editor preset', 'Output gain', 'Output gain')
    p.click('Update Desk')
    assert p.ui.screen == CONFIRM
    p.ret()
    assert p.ui.screen == SAVES and 'Output gain High' in p.captions()
    p.ret()
    p.click('Delete a preset', 'Desk.peq')
    assert p.ui.screen == CONFIRM
    p.ret()
    assert p.ui.screen == DELETES


def test_the_switch_and_per_output_rows(fw):
    p = page(fw, state(fw, EQ_OFF)).advanced()
    p.click('Enabled')
    assert p.card.state().mode == EQ_PEQ and 'Enabled On' in p.captions()
    p.click('EQ per Output')
    assert ('Q2POD', 'EQOUTPUT', 1) in p.config and 'EQ per Output On' in p.captions()


def test_a_per_output_switch_that_can_t_be_saved_changes_nothing(fw):
    """Shown off and its owner forgotten, it would be on again after a restart and give the output its old EQ back."""
    own = f'{OUTPUTS}/owner'
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_3, gains=(5, 0, 0))), own: b'Q2OWNER\0' + b'usb'.ljust(20, b'\0')})
    p = Page(fw, card, {('Q2POD', 'EQOUTPUT'): '1'}).advanced()
    files = dict(card.files)
    fw.mock('write_int_config', lambda *_: -1)
    p.click('EQ per Output')
    assert 'EQ per Output On' in p.captions() and p.ui.status == b'Could not save setting' and card.files == files
    fw.mock('write_int_config', lambda *_: 0)
    p.click('EQ per Output')
    assert 'EQ per Output Off' in p.captions() and own not in card.files
    fw.mock('write_int_config', lambda *_: -1)
    p.click('EQ per Output')
    assert 'EQ per Output Off' in p.captions() and p.ui.status == b'Could not save setting'


# Closing.

def test_closing_saves_simple_s_gains_and_ends_the_held_comparison(fw):
    p = page(fw, state(fw, EQ_OFF, hold=1, gains=(3, 0, 0))).open()
    p.e3.gain[1], p.e3.dirty = 2, 1  # a turn the save timer hasn't taken yet
    p.handler(p.page, EVT_DESTROY)()
    s = p.card.state()
    assert s.hold == 0 and list(s.eq3.bands[k].gain for k in range(3)) == [3, 2, 0] and fw.calls('stock_eq_trampoline')
    assert p.ui.page is None and p.ui.view is None and p.ui.names is None and p.e3.view is None
    assert p.key(KEY_NEXT) == 0  # nothing open


def test_closing_on_the_off_comparison_gives_the_full_level_back_at_once(fw):
    """docs/manual/guide.html: Off keeps the headroom cut while the page is open. With nothing left to save, closing
    still ends it, and the player hears of it after the file says so."""
    p = page(fw, state(fw, EQ_OFF, hold=1, gains=(3, 0, 0))).open()
    told = []
    fw.mock('stock_eq_trampoline', lambda *_: told.append(p.card.state().hold))
    p.handler(p.page, EVT_DESTROY)()
    assert p.card.state().hold == 0 and told == [0]


def reopen(p):
    """The page left, then opened again on the tab it was on."""
    p.handler(p.page, EVT_DESTROY)()
    return p.open()


def test_a_preset_only_looked_at_is_gone_once_the_page_is_left(fw):
    """Unapplied edits are the page's alone, and docs/manual/guide.html: later band edits leave a preset's output
    settings alone. Pair, loaded and edited but not applied, must not come with the next edit of what plays, nor may
    that edit put back the High gain its own preset chose once and the user has turned off since."""
    plays, pair = peak(fw, 5), peak(fw, 2)
    plays.output_gain, plays.crossfeed = 2, 4
    pair.output_gain, pair.crossfeed = 2, 3
    p = page(fw, state(fw, EQ_PEQ, peq=plays), {f'{SAVED}/Pair.peq': b'Q2PEQ02\0' + bytes(pair)}).advanced()
    p.click('Presets', 'Pair.peq')
    assert p.title() == 'Apply will select High gain'
    p.click('1  ', 'Gain', '+1.0 dB')
    reopen(p)
    assert p.ui.draft.bands[0].gain == 5 and 'Nothing to apply' in p.captions()
    p.click('1  ', 'Gain', '+4.0 dB')
    p.ret()
    p.click('Apply changes')
    s = p.card.state()
    assert p.title() == 'Applied' and (s.peq.bands[0].gain, s.peq.output_gain, s.peq.crossfeed) == (4, 2, 4)
    assert not p.config and not fw.calls('mclSetGainMode')


def test_the_file_that_plays_is_still_known_after_a_switch_and_another_file_s_delete(fw):
    preset = b'Q2PEQ02\0' + bytes(peak(fw))
    p = page(fw, files={f'{SAVED}/Desk.peq': preset, f'{SAVED}/Other.peq': preset}).advanced()
    p.click('Presets', 'Desk.peq', 'Apply changes', 'Enabled')
    p.click('Presets', 'Delete a preset', 'Other.peq', 'Delete Other.peq? Confirm')
    reopen(p)
    assert 'Enabled Off' in p.captions() and 'Presets Desk' in p.captions()
    p.click('Presets', 'Save editor preset')
    assert p.captions()[7] == 'Update Desk'


def test_a_page_replaced_lets_go_at_once_and_its_late_destroy_leaves_the_new_one(fw):
    """Quick Settings' hold over a page opened above the EQ page (quick_settings.c quick_long, #397): the old page's state
    goes at once, as a close's, and its window closes; its destroy, coming after the new page's init, changes nothing."""
    p = page(fw, state(fw, EQ_OFF, hold=1, gains=(3, 0, 0))).open()
    old = p.page
    p.e3.gain[1], p.e3.dirty = 2, 1
    late = p.handler(old, EVT_DESTROY)
    fw.fn('peq_page_replace', None, C.c_void_p)(old)
    s = p.card.state()
    assert s.hold == 0 and [s.eq3.bands[k].gain for k in range(3)] == [3, 2, 0] and p.ui.page is None
    assert [a[1] for _, a in fw.calls('window_manager_close_window_force')] == [old]
    p.page = p.new(0, 0, 0, 375, 320)
    p.props[(p.page, 'h')] = 290
    p.open()
    late()
    assert p.ui.page == p.page and p.e3.view  # the new page's, whole


def test_closing_from_simple_s_presets_reopens_on_simple(fw):
    p = page(fw).open()
    p.e3.focus = E3_PRESETS
    p.centre()
    p.run('e3_single')
    p.settle()
    assert p.ui.tab == ADVANCED and p.ui.screen == STOCKS and p.ui.from_simple
    p.handler(p.page, EVT_DESTROY)()
    assert p.ui.tab == SIMPLE and not p.ui.from_simple


def test_closing_with_an_edit_up_lets_t9_go(fw):
    p = adjust(fw)
    p.handler(p.page, EVT_DESTROY)()
    assert p.requests[-1] == 0 and p.ui.edit is None


def test_closing_frees_the_preset_list(fw):
    p = page(fw, files={f'{SAVED}/a.peq': b'x'}).advanced()
    p.click('Presets')
    assert p.ui.capacity and p.ui.names
    p.handler(p.page, EVT_DESTROY)()
    assert p.ui.capacity == 0 and p.ui.names is None and p.ui.file_page == 0


# Simple's tab.

def shortcut_presets(p):
    wm = p.new(0, 0, 0, 375, 320)
    origin = p.new(wm, 0, 0, 375, 290)
    p.fw.mock('window_manager', lambda *_: wm)
    init = p.fw.fn('peq_page_init', C.c_int, C.c_void_p, C.c_void_p)
    p.fw.mock('navigator_to_with_context', lambda path, ctx, *_: init(p.page, ctx))
    p.fw.fn('peq_presets', None, C.c_void_p)(origin)
    return origin


@pytest.mark.parametrize('pick', ['Rock', 'Rock.peq', None])
@pytest.mark.parametrize('tab', [SIMPLE, ADVANCED])
def test_shortcut_opens_directly_on_simple_presets_and_returns_to_the_caller(fw, pick, tab):
    p = page(fw, state(fw, EQ_3), {f'{SAVED}/Rock.peq': b'Q2PEQ02\0' + bytes(peak(fw, 3))})
    p.ui.tab = tab
    before = dict(p.card.files)
    origin = shortcut_presets(p)
    assert p.ui.screen == STOCKS and p.title() == 'Presets' and not p.e3.view
    assert p.captions()[:3] == ['Rock.peq', 'Pop', 'Rock'] and p.card.files == before
    if pick:
        p.handler(dict(p.rows())[pick], EVT_CLICK)()
        assert p.card.state().mode == EQ_PEQ
        assert p.ui.applied_file == (pick == 'Rock.peq')
        assert [p.text[c] for c in p.children(origin)] == [f'EQ: {pick}']
    else:
        p.ret()
        assert p.card.files == before and not p.children(origin)
    assert len(fw.calls('navigator_back')) == 1 and not p.pending('render')
    p.handler(p.page, EVT_DESTROY)()
    p.open()
    assert p.ui.tab == tab and p.ui.screen == HOME and not p.ui.origin


@pytest.mark.parametrize('mode, dynamics, word', [(2, 3, 256 | (2 << 9)), (1, 1, 0), (3, 1, 256 | (31 << 3))])
def test_preset_shortcut_recalls_effects_without_needing_a_saved_percentage(fw, mode, dynamics, word):
    from test_crossfade import Shared
    shared = Shared(fw)
    pair = peak(fw, 3)
    pair.width_mode, pair.dynamics = mode, dynamics
    p = page(fw, files={f'{SAVED}/Pair.peq': b'Q2PEQ02\0' + bytes(pair)},
             values={('Q2POD', 'STEREOWIDTH'): '16', ('Q2POD', 'WIDTHMODE'): str(mode % 2), ('Q2POD', 'DYNAMICS'): '1'})
    fw.mock('fw_rename', lambda src, dst, *_: (shared if C.string_at(dst).startswith(b'/tmp/') else p.card).rename(src, dst))
    origin = shortcut_presets(p)
    p.handler(dict(p.rows())['Pair.peq'], EVT_CLICK)()
    assert shared['/tmp/q2crossfeed'] == word | (17 << 3)
    assert p.config == [('Q2POD', 'WIDTHMODE', mode - 1), ('Q2POD', 'DYNAMICS', dynamics - 1)]
    assert [p.text[c] for c in p.children(origin)] == ['EQ: Pair.peq']


def test_shortcut_failed_apply_stays_on_the_list_without_claiming_success(fw):
    p = page(fw, state(fw, EQ_3))
    origin = shortcut_presets(p)
    p.card.fail_writes = True
    p.click('Rock')
    assert p.title() == 'Apply failed; active EQ unchanged' and p.ui.screen == STOCKS
    assert not p.children(origin) and not fw.calls('navigator_back') and p.card.state().mode == EQ_3
    p.card.fail_writes = False
    p.click('Jazz')
    assert fw.calls('navigator_back') and p.text[p.children(origin)[0]] == 'EQ: Jazz'


@pytest.mark.parametrize('tab', [SIMPLE, ADVANCED])
def test_shortcut_on_the_eq_page_reuses_it_and_preserves_unapplied_edits(fw, tab):
    p = page(fw)
    p.ui.tab = tab
    p.open()
    fw.mock('window_manager', lambda *_: 0)
    presets = fw.fn('peq_presets', None, C.c_void_p)
    presets(p.page)
    p.settle()
    assert p.ui.screen == STOCKS
    presets(p.page)
    p.settle()
    assert p.ui.screen == HOME and p.ui.tab == tab
    presets(p.page)
    p.settle()
    p.click('Blues')
    p.run('preset_return')
    assert p.ui.tab == tab and p.text[p.children(p.page)[-1]] == 'EQ: Blues'
    p.ui.dirty = 1
    presets(p.page)
    assert p.ui.dirty and p.ui.screen == HOME and p.text[p.children(p.page)[-1]] == 'Finish editing EQ first'
    assert not fw.calls('navigator_back') and not fw.calls('navigator_to_with_context')


def test_the_shortcut_s_pick_on_the_eq_page_gives_its_own_rows_back_and_they_still_open(fw):
    p = page(fw).advanced()
    rows = p.captions()
    fw.mock('window_manager', lambda *_: 0)
    fw.fn('peq_presets', None, C.c_void_p)(p.page)
    p.settle()
    p.click('Blues')
    p.run('preset_return')
    assert len(p.captions()) == len(rows) and 'Presets Blues' in p.captions() and 'Jazz' not in p.captions()
    p.click('1  ')
    assert p.captions()[0].startswith('Band ')


def test_the_shortcut_over_a_page_above_the_eq_page_moves_the_eq_page_up(fw):
    """Return held on the EQ page puts Now Playing above it; one page's state has no room for a second (#397), so the one
    below closes and the list opens on top."""
    p = page(fw).advanced()
    under = p.page
    p.page = p.new(0, 0, 0, 375, 320)
    p.props[(p.page, 'h')] = 290
    origin = shortcut_presets(p)
    assert [a[1] for _, a in fw.calls('window_manager_close_window_force')] == [under]
    assert len(fw.calls('navigator_to_with_context')) == 1 and p.ui.page == p.page and p.ui.screen == STOCKS
    p.click('Jazz')
    assert [p.text[c] for c in p.children(origin)] == ['EQ: Jazz'] and len(fw.calls('navigator_back')) == 1


def test_the_shortcut_over_now_playing_leaves_the_preset_being_saved_under_it(fw):
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 3))).advanced()
    p.click('Presets', 'Save editor preset', 'Stereo Width', '140%', 'Output gain', 'Crossfeed', 'Crossfeed Off')
    choices = p.captions()
    assert not p.ui.dirty and 'Stereo Width 140%' in choices
    origin = shortcut_presets(p)
    assert not fw.calls('window_manager_close_window_force') and not fw.calls('navigator_to_with_context')
    assert [p.text[c] for c in p.children(origin)] == ['Finish editing EQ first']
    assert p.ui.screen == SAVES and p.captions() == choices


@pytest.mark.parametrize('clicks', [('Rename a preset', 'Rock.peq'), ('Save editor preset', 'Crossfeed')], ids=['name', 'choices'])
def test_the_panels_eq_switch_waits_for_an_edit_left_under_now_playing(fw, clicks):
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 3)), files={f'{SAVED}/Rock.peq': saved(state(fw))}).advanced()
    p.click('Presets', *clicks)
    before = p.ui.screen, p.captions(), dict(p.card.files)
    origin = p.new(0, 0, 0, 375, 290)
    p.fw.fn('sound_eq_toggle', None, C.c_void_p)(origin)
    assert [p.text[c] for c in p.children(origin)] == ['Finish editing EQ first']
    p.settle()
    assert (p.ui.screen, p.captions(), p.card.files) == before


@pytest.mark.parametrize('tab', [SIMPLE, ADVANCED])
def test_the_shortcuts_presets_closed_by_a_hold_home_leave_the_tab_as_it_was(fw, tab):
    p = page(fw)
    p.ui.tab = tab
    before = p.card.files[ACTIVE]
    shortcut_presets(p)
    p.handler(p.page, EVT_DESTROY)()  # no Return first
    assert not p.ui.origin
    p.open()
    assert p.ui.tab == tab and p.ui.screen == HOME and p.card.files[ACTIVE] == before


def test_simple_s_presets_play_a_stock_preset_at_once_and_come_back(fw):
    p = page(fw, state(fw, EQ_3, gains=(2, 0, 0))).open()
    p.e3.focus = E3_PRESETS
    p.centre()
    p.run('e3_single')
    p.settle()
    stocks = p.captions()
    assert p.ui.screen == STOCKS and p.title() == 'Presets'
    assert stocks == ['Pop', 'Rock', 'Dance', 'Blues', 'Metal', 'Vocal', 'Classical', 'Jazz']
    p.click('Rock')
    s = p.card.state()
    rock = list(fw.var('peq_ui__stock_gains', (C.c_byte * 10) * len(stocks))[stocks.index('Rock')])  # its row in stock's table
    assert s.mode == EQ_PEQ and not s.peq.bypass and [s.peq.bands[k].gain for k in range(10)] == rock
    assert [s.peq.bands[k].enabled for k in range(10)] == [int(g != 0) for g in rock]  # a band at 0 dB is off
    assert p.ui.tab == SIMPLE and p.e3.focus == E3_PRESETS and p.e3.status is None and p.e3.view
    assert p.ui.applied == b'Rock'


def test_simples_presets_with_the_last_saved_file_deleted_are_the_built_in_ones(fw):
    p = page(fw, files={f'{SAVED}/Rock.peq': b'Q2PEQ02\0' + bytes(peak(fw))}).advanced()
    p.click('Presets', 'Delete a preset', 'Rock.peq', 'Delete Rock.peq? Confirm')
    assert SAVED in p.card.folders and not [f for f in p.card.files if f.startswith(SAVED)]
    p.ret(), p.ret()
    p.tab(50)
    simple_presets(p)
    assert p.title() == 'Presets' and len(p.captions()) == 8 and p.captions()[:2] == ['Pop', 'Rock']


def simple_presets(p):
    p.touch(p.e3.view, EVT_POINTER_DOWN, 230, 70)
    p.settle()


def test_two_presets_on_the_same_jack_switch_gain_and_stereo_effects_with_the_eq(fw):
    from test_crossfade import Shared
    shared = Shared(fw)
    fw.var('g_headset_output', C.c_ubyte).value = fw.var('g_bal_status', C.c_ubyte).value = 1  # 4.4 mm
    gain = []
    fw.mock('mclGetGainMode', lambda *_: gain[-1][0] if gain else 0)
    fw.mock('mclSetGainMode', lambda mode, remember, *_: gain.append((mode, remember)) or 1)
    text = b'Preamp: -3.5 dB\nFilter: ON PK Fc 220 Hz Gain -3 dB Q 0.9\n'
    p = page(fw, state(fw, EQ_3), {f'{IMPORT}/Headphones.txt': text}, {('Q2POD', 'CROSSFEED'): '1'}).advanced()
    fw.mock('fw_rename', lambda src, dst, *_: (shared if C.string_at(dst).startswith(b'/tmp/') else p.card).rename(src, dst))
    before = p.card.files[ACTIVE]
    p.click('Presets', 'Import from SD /EQ', 'Headphones.txt')
    p.ret()
    p.click('Headphones.peq', 'Presets', 'Save editor preset')
    assert p.captions()[7] == 'Update Headphones'
    p.click('Stereo Width', '110%', 'Smart Width', 'Smart Width Off', 'Dynamics', 'Dynamics Off', 'Dynamics Auto')
    p.click('Output gain', 'Output gain Low', 'Crossfeed', 'Update Headphones', 'Replace existing preset? Confirm')
    assert p.captions()[:2] == ['Output gain High', 'Crossfeed Off']
    p.ret()
    p.ret()
    p.click('1  ', 'Gain', '+2.0 dB')
    p.ret()
    p.click('Presets', 'Save editor preset', 'Output gain High', 'Output gain Keep current', 'Crossfeed Off')
    p.click('Stereo Width', '100%', 'Smart Width On', 'Smart Width Auto', 'Smart Width Keep current', 'Dynamics Low', 'Dynamics High',
            'Dynamics Keep current', 'Save as Manual 01')
    assert p.captions()[:2] == ['Output gain Low', 'Crossfeed Low']
    assert p.captions()[4:7] == ['Stereo Width 100%', 'Smart Width Off', 'Dynamics Off']
    assert p.card.files[ACTIVE] == before and p.card.files[f'{IMPORT}/Headphones.txt'] == text
    assert not p.config and not gain
    p.ret()
    p.ret()
    p.tab(50)
    simple_presets(p)
    p.click('Headphones.peq')
    assert p.ui.tab == SIMPLE and p.e3.status is None
    assert p.card.state().mode == EQ_PEQ and p.card.state().peq.bands[0].gain == -3
    headphones = (7 << 3) | 256 | 512  # 110%, Smart Width on, Low Dynamics
    assert gain == [(1, 1)] and shared['/tmp/q2crossfeed'] == headphones
    assert ('Q2POD', 'CROSSFEED', 0) in p.config and ('PLAYSET', 'GAIN', 1) in p.config
    simple_presets(p)
    p.click('Manual 01.peq')
    assert p.card.state().peq.bands[0].gain == 2 and shared['/tmp/q2crossfeed'] == 1
    manual = Preset.from_buffer_copy(p.card.files[f'{SAVED}/Manual 01.peq'], 8)
    assert (manual.width_mode, manual.dynamics) == (1, 1)
    assert ('Q2POD', 'CROSSFEED', 1) in p.config and ('PLAYSET', 'GAIN', 0) in p.config
    assert gain == [(1, 1), (0, 1)]
    simple_presets(p)
    p.click('Headphones.peq')
    assert gain[-1] == (1, 1) and shared['/tmp/q2crossfeed'] == headphones


def test_saved_eq_presets_recall_their_own_dse_preset_on_apply_and_from_simple(fw):
    from test_crossfeed import DIRECT, SPATIAL, STUDIO
    p, shared = dsp_page(fw, EQ_PEQ)
    p.advanced().click('Presets', 'Save editor preset', 'DSE', 'DSE Off')
    before = p.card.files[ACTIVE]
    for slot, name, choice in [(1, 'Keep current', 0), (2, 'Off', 6), (3, 'Studio', 5), (4, 'Spatial', 4)]:
        assert p.captions()[2:4] == ['DSE On', f'Presets {name}']
        p.click(f'Save as Manual {slot:02}')
        file = p.card.files[f'{SAVED}/Manual {slot:02}.peq']
        assert Preset.from_buffer_copy(file, 8).room == choice
        p.click('Presets')
    assert p.captions()[3] == 'Presets Keep current'
    p.ret()
    p.ret()
    assert p.card.files[ACTIVE] == before and not p.config
    p.click('Apply changes')  # Spatial was saved, the next turn was discarded.
    assert shared['/tmp/q2crossfeed'] == SPATIAL
    reopen(p).click('Presets', 'Save editor preset')
    assert p.captions()[3] == 'Presets Spatial' and 'Update Manual 04' in p.captions()
    p.ret()
    p.ret()
    p.tab(50)
    for slot, word in [(2, DIRECT), (3, STUDIO), (1, STUDIO), (4, SPATIAL)]:
        simple_presets(p)
        p.click(f'Manual {slot:02}.peq')
        assert shared['/tmp/q2crossfeed'] == word
    assert [v for _, key, v in p.config if key == 'DSEXROOM'] == [3, 7, 4, 3]


def test_auto_bias_follows_the_saved_room_on_apply_update_and_simple_recall(fw):
    from test_crossfeed import SPATIAL, STUDIO
    p, shared = dsp_page(fw, EQ_PEQ, DSESTBIAS=2, DSEFBIAS=4)
    before = p.card.files[ACTIVE]
    p.advanced().click('Presets', 'Save editor preset', 'DSE', 'DSE Off', 'Presets', 'Presets Off')
    assert p.captions()[5:7] == ['Smart Width Keep current', 'Auto Width Bias Keep current']
    p.click('Auto Width Bias')
    assert p.title() == 'Auto Width Bias'
    assert p.captions() == ['Keep current'] + [f'{k:+d}' if k else '0' for k in range(-10, 11)]
    p.click('-10')
    assert p.props[(p.ui.view, '_ringnav_index')] == 6
    p.click('Save as Manual 01', 'Presets Studio', 'Auto Width Bias -10', '+10', 'Save as Manual 02')
    assert p.card.files[ACTIVE] == before and not p.config
    p.ret()
    p.ret()
    p.click('Apply changes')
    assert shared['/tmp/q2crossfeed'] == SPATIAL | (10 << 16)
    assert p.card.state().peq.width_mode == 0
    reopen(p).click('Presets', 'Save editor preset', 'Auto Width Bias +10')
    assert p.props[(p.ui.view, '_ringnav_index')] == 21
    p.click('0', 'Update Manual 02', 'Replace existing preset? Confirm')
    assert shared['/tmp/q2crossfeed'] == SPATIAL | (10 << 16)
    p.ret()
    p.ret()
    p.tab(50)
    for slot, word in [(1, STUDIO | (20 << 16)), (2, SPATIAL), (1, STUDIO | (20 << 16))]:
        simple_presets(p)
        p.click(f'Manual {slot:02}.peq')
        assert shared['/tmp/q2crossfeed'] == word
    assert [(k, v) for _, k, v in p.config if k.endswith('BIAS')] == [
        ('DSEFBIAS', 10), ('DSESTBIAS', 20), ('DSEFBIAS', 0)]


def test_explicit_auto_keeps_manual_width_and_never_saves_a_hidden_bias(fw):
    from test_crossfeed import AUTO_WIDTH
    p, shared = dsp_page(fw, EQ_PEQ, WIDTHBIAS=7)
    p.advanced().click('Presets', 'Save editor preset', 'Stereo Width', '120%', 'Smart Width', 'Smart Width Off')
    assert p.captions()[6] == 'Dynamics Keep current'
    p.click('Smart Width On', 'Auto Width Bias', '-3', 'Save as Manual 01', 'Smart Width Auto')
    assert p.captions()[6] == 'Dynamics Keep current'
    p.click('Smart Width', 'Smart Width Off', 'Smart Width On', 'Save as Manual 02')
    assert p.captions()[6] == 'Auto Width Bias Keep current'
    p.click('Presets', 'Presets Off', 'Auto Width Bias', '+5', 'Smart Width Auto')
    assert p.captions()[5:7] == ['Smart Width Keep current', 'Auto Width Bias +5']
    p.click('Presets Studio', 'Presets Spatial')
    assert p.captions()[6] == 'Dynamics Keep current'
    p.click('Save as Manual 03')
    for slot, mode in [(1, 3 | (14 << 3)), (2, 3), (3, 0)]:
        file = p.card.files[f'{SAVED}/Manual {slot:02}.peq']
        assert len(file) == 1000 and file[:8] == b'Q2PEQ02\0'
        saved = Preset.from_buffer_copy(file, 8)
        assert (saved.width, saved.width_mode) == (8, mode)
    p.ret()
    p.ret()
    p.tab(50)
    for slot, bias in [(2, 7), (1, 13), (2, 13)]:
        simple_presets(p)
        p.click(f'Manual {slot:02}.peq')
        assert shared['/tmp/q2crossfeed'] == AUTO_WIDTH | (bias << 16)
    assert [(k, v) for _, k, v in p.config if k.endswith('BIAS')] == [('WIDTHBIAS', 13)]


@pytest.mark.parametrize('feed', [0, 1])
def test_room_bias_waits_for_dse_while_off_or_paused(fw, feed):
    from test_crossfeed import AUTO_WIDTH, STUDIO
    p, shared = dsp_page(fw, EQ_PEQ, WIDTHBIAS=5)
    p.advanced().click('Presets', 'Save editor preset', 'Presets', 'Presets Off', 'Auto Width Bias', '+3')
    if feed:
        p.click('DSE', 'DSE Off', 'Crossfeed', 'Crossfeed Off')
    p.click('Save as Manual 01')
    p.ret()
    p.ret()
    p.click('Apply changes')
    assert shared['/tmp/q2crossfeed'] == AUTO_WIDTH | feed | (5 << 16)
    assert [(k, v) for _, k, v in p.config if k.endswith('BIAS')] == [('DSESTBIAS', 3)]
    p.click('Presets', 'Save editor preset', 'Auto Width Bias', 'Keep current', 'DSE')
    if not feed:
        p.click('DSE Off')
    p.click('Save as Manual 02')
    p.ret()
    p.ret()
    p.click('Apply changes')
    assert shared['/tmp/q2crossfeed'] == STUDIO | (3 << 16)


@pytest.mark.parametrize('failed', [b'DSEXROOM', b'WIDTHMODE', b'DSECONTRAST', b'DSESTBIAS'])
def test_retry_finishes_the_dse_preset_even_if_the_room_was_already_saved(fw, failed):
    from test_crossfeed import STUDIO
    p, shared = dsp_page(fw, EQ_PEQ, SURROUND=1, DSEXROOM=3, STEREOWIDTH=6, WIDTHMODE=1)
    p.advanced().click('Presets', 'Save editor preset', 'Presets', 'Presets Off', 'Auto Width Bias', '+6', 'Save as Manual 01')
    p.ret()
    p.ret()
    fw.mock('write_int_config', lambda v, s, k, *_: -int(C.string_at(k) == failed))
    p.click('Apply changes')
    assert p.title() == 'EQ applied. Check output settings' and shared['/tmp/q2crossfeed'] >> 16 == 0
    p.card.fail_writes = True  # no second EQ write
    fw.mock('write_int_config', lambda *_: 0)
    p.click('Retry preset settings')
    assert p.title() == 'Applied' and shared['/tmp/q2crossfeed'] == STUDIO | (6 << 16)


def test_a_translated_gain_and_crossfeed_do_not_read_as_the_sliders_bass_and_treble(fw, lang):  # noqa: F811
    Config(fw, LANG='de')
    lang.files[COPY] = lines(('Low', 'Low', 'Tiefen'), ('High', 'High', 'Höhen'), ('gain_low', 'Low', 'Niedrig'), ('gain_high', 'High', 'Hoch'),
                             *((f'Crossfeed: {en}',) * 2 + (f'Crossfeed: {de}',)
                               for en, de in (('Off', 'Aus'), ('Low', 'Niedrig'), ('Medium', 'Mittel'), ('High', 'Hoch'))))
    assert lang.tr('High') == 'Höhen'
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 6))).advanced()
    p.click('Presets', 'Save editor preset')
    seen = [p.captions()[:2]]
    for _ in range(4):
        p.click('Output gain', 'Crossfeed')
        seen.append(p.captions()[:2])
    assert [g.removeprefix('Output gain ') for g, _ in seen] == ['Keep current', 'Niedrig', 'Hoch', 'Keep current', 'Niedrig']
    assert [c.removeprefix('Crossfeed ') for _, c in seen] == ['Keep current', 'Aus', 'Niedrig', 'Mittel', 'Hoch']


def test_advanced_recalls_the_choices_only_on_apply_and_only_once(fw):
    preset = peak(fw)
    preset.output_gain, preset.crossfeed = 2, 3
    p = page(fw, files={f'{SAVED}/Pair.peq': b'Q2PEQ02\0' + bytes(preset)}).advanced()
    p.click('Presets', 'Pair.peq')
    assert p.title() == 'Apply will select High gain'
    p.click('Presets', 'Save editor preset')
    assert p.captions()[:2] == ['Output gain High', 'Crossfeed Medium'] and p.captions()[7] == 'Update Pair'
    p.click('Crossfeed Medium', 'Crossfeed High', 'Output gain High', 'Update Pair', 'Cancel replacement')
    assert p.captions()[:2] == ['Output gain Keep current', 'Crossfeed Keep current']
    p.ret()
    p.ret()
    assert not p.config and not fw.calls('mclSetGainMode')
    p.card.fail_writes = True
    p.click('Apply changes')
    assert not p.config and not fw.calls('mclSetGainMode')
    p.card.fail_writes = False
    p.click('Apply changes')
    assert p.title() == 'Applied' and sorted(p.config) == [('PLAYSET', 'GAIN', 1), ('Q2POD', 'CROSSFEED', 2)]
    p.click('1  ', 'Gain', '+4.0 dB')
    p.ret()
    p.click('Apply changes')
    assert p.card.state().peq.bands[0].gain == 4 and len(fw.calls('mclSetGainMode')) == 1


@pytest.mark.parametrize('extra', [0, 256 | (2 << 9)])
def test_preset_width_and_headphone_priority_wait_for_apply_then_survive_a_round_trip(fw, extra):
    from test_crossfade import Shared
    shared = Shared(fw)
    fw.var('g_headset_output', C.c_ubyte).value = fw.var('g_bal_status', C.c_ubyte).value = 1
    values = {('Q2POD', 'WIDTHMODE'): '1', ('Q2POD', 'DYNAMICS'): '2'} if extra else {}
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 3)), values=values).advanced()
    fw.mock('fw_rename', lambda src, dst, *_: (shared if C.string_at(dst).startswith(b'/tmp/') else p.card).rename(src, dst))
    before = p.card.files[ACTIVE]
    p.click('Presets', 'Save editor preset', 'Stereo Width')
    assert p.title() == 'Stereo Width' and p.captions() == ['Keep current'] + [f'{k}%' for k in range(50, 151, 5)]
    p.click('140%')
    assert p.ui.screen == SAVES and p.props[(p.ui.view, '_ringnav_index')] == 4
    p.click('Stereo Width 140%')
    assert p.props[(p.ui.view, '_ringnav_index')] == 19
    p.ret()
    p.click('Crossfeed', 'Crossfeed Off', 'Crossfeed Low', 'DSE', 'DSE Off')
    assert p.captions()[1:5] == ['Crossfeed Paused', 'DSE On', 'Presets Keep current', 'Stereo Width 140%']
    p.click('Save as Manual 01', 'Crossfeed Paused')
    assert p.captions()[1:3] == ['Crossfeed Medium', 'DSE Paused']
    p.click('Stereo Width', '105%', 'Save as Manual 02')
    assert p.card.files[ACTIVE] == before and not p.config
    p.ret()
    p.click('Manual 01.peq')
    assert not p.config
    p.click('Apply changes')
    # Keep current uses Auto on first activation, or the previously selected Smart Width On.
    assert shared['/tmp/q2crossfeed'] == 256 | (3 << 9) | (1 << 14) | (3 << 11) | 4 | ((10 if extra else 31) << 3)
    assert p.card.state().peq.bands[0].gain == 3
    expected = {('Q2POD', 'DSEFDSP', 156), ('Q2POD', 'SURROUND', 1), ('Q2POD', 'CROSSFEED', 2),
                ('Q2POD', 'DSEXROOM', 3), ('Q2POD', 'STEREOWIDTH', 9)}
    if not extra: expected.add(('Q2POD', 'WIDTHMODE', 2))
    assert set(p.config) == expected
    p.tab(50)
    simple_presets(p)
    p.click('Manual 02.peq')
    assert shared['/tmp/q2crossfeed'] == extra | 256 | 2 | ((17 if extra else 31) << 3) and p.card.state().peq.surround == 3
    assert ('Q2POD', 'STEREOWIDTH', 16) in p.config
    assert p.card.state().peq.width == 17


def test_the_save_screen_s_crossfeed_and_surround_always_make_a_preset_that_holds_what_it_shows(fw):
    """docs/manual/guide.html: of Crossfeed and DSE the last one turned on plays, the preset remembers which one is
    Paused, and Keep current on any row keeps the existing choice."""
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 3))).advanced()

    def shown():
        return [c.removeprefix(k) for c, k in zip(p.captions()[1:5], ('Crossfeed ', 'DSE ', 'Presets ', 'Stereo Width '))]

    def press(row):
        p.click(row)
        return shown()[:2]

    p.click('Presets', 'Save editor preset')
    assert [press('DSE') for _ in range(2)] == [['Keep current', 'Off'], ['Keep current', 'On']]
    assert [press('Crossfeed') for _ in range(5)] == [
        ['Off', 'On'], ['Low', 'Paused'], ['Medium', 'Paused'], ['High', 'Paused'], ['Keep current', 'On']]
    press('Crossfeed')
    assert press('Crossfeed') == ['Low', 'Paused']
    p.click('Save as Manual 01')
    assert p.title() == 'Preset saved; active EQ unchanged'
    assert press('DSE') == ['Paused', 'On'] and press('Crossfeed') == ['Low', 'Paused']  # back, not on
    assert [press('DSE') for _ in range(2)] == [['Paused', 'On'], ['Low', 'Keep current']]
    assert press('DSE') == ['Low', 'Off']
    assert [press('Crossfeed') for _ in range(5)] == [
        ['Medium', 'Off'], ['High', 'Off'], ['Keep current', 'Off'], ['Off', 'Off'], ['Low', 'Off']]
    p.click('Stereo Width', '120%')
    assert shown() == ['Low', 'Off', 'Keep current', '120%']
    p.click('Stereo Width', 'Keep current', 'Save as Manual 02')
    assert shown() == ['Low', 'Off', 'Keep current', 'Keep current']
    held = [Preset.from_buffer_copy(p.card.files[f'{SAVED}/Manual {k}.peq'], 8) for k in ('01', '02')]
    assert [(h.crossfeed, h.surround, h.width) for h in held] == [(2, 3, 0), (2, 1, 0)]


@pytest.mark.parametrize('level, stored', [('High', 2), ('Auto', 3)])
def test_apply_straight_after_a_save_takes_the_stereo_settings_just_saved(fw, level, stored):
    from test_crossfade import Shared
    shared = Shared(fw)
    p = page(fw, state(fw, EQ_PEQ, peq=peak(fw, 3))).advanced()
    fw.mock('fw_rename', lambda src, dst, *_: (shared if C.string_at(dst).startswith(b'/tmp/') else p.card).rename(src, dst))
    p.click('Presets', 'Save editor preset', 'DSE', 'DSE Off', 'Stereo Width', '120%')
    p.click('Smart Width', 'Smart Width Off', 'Dynamics', 'Dynamics Off')
    if level == 'High':
        p.click('Dynamics Auto', 'Dynamics Low')
    p.click('Save as Manual 01')
    p.ret()
    p.click('Save editor preset')
    assert p.captions()[2:8] == ['DSE On', 'Presets Keep current', 'Stereo Width 120%', 'Smart Width On', f'Dynamics {level}', 'Update Manual 01']
    p.ret()
    p.ret()
    assert not p.config
    p.click('Apply changes')
    s = p.card.state()
    assert (s.peq.surround, s.peq.width, s.peq.width_mode, s.peq.dynamics) == (2, 8, 0, 0)
    assert set(p.config) == {('Q2POD', 'SURROUND', 1), ('Q2POD', 'DSEXROOM', 3), ('Q2POD', 'DSEFDSP', 28 + 42 * stored),
                             ('Q2POD', 'STEREOWIDTH', 7), ('Q2POD', 'WIDTHMODE', 1)}
    assert shared['/tmp/q2crossfeed'] == (8 << 3) | 256 | (stored << 9)
    reopen(p).click('Presets', 'Save editor preset')
    assert p.captions()[5:8] == ['Smart Width On', f'Dynamics {level}', 'Update Manual 01']


def test_only_the_named_preset_needs_a_new_reader_for_room_smart_and_dynamics(fw):
    pair = peak(fw, 5)
    pair.room, pair.width_mode, pair.dynamics = 5, 2, 3
    path = f'{SAVED}/Desk.peq'
    p = page(fw, files={path: b'Q2PEQ02\0' + bytes(pair), f'{OUTPUTS}/usb': saved(state(fw))})
    output = fw.fn('eq_output', None, C.c_char_p)
    output(b'3.5mm')
    p.advanced().click('Presets', 'Desk.peq', 'Apply changes')
    active = p.card.files[ACTIVE]
    output(b'usb')
    p.settle()
    assert (p.ui.draft.room, p.ui.draft.width_mode, p.ui.draft.dynamics) == (0, 0, 0)
    assert p.card.files[path] == b'Q2PEQ02\0' + bytes(pair)
    assert p.card.files[f'{OUTPUTS}/3.5mm'] == active
    previous = EqState.from_buffer_copy(active, 8).peq
    assert previous.bands[0].gain == 5
    # Older firmware reads all four bytes as the Auto preamp choice.
    assert C.c_int.from_buffer_copy(previous, Preset.automatic.offset).value == pair.automatic


def test_an_import_is_a_copy_that_leaves_the_draft_being_edited_alone(fw):
    """docs/manual/guide.html: import, then choose the new .peq file to edit it."""
    desk = peak(fw, 2)
    desk.output_gain = 2
    text = b'Preamp: -3.5 dB\nFilter: ON PK Fc 220 Hz Gain -3 dB Q 0.9\n'
    p = page(fw, files={f'{SAVED}/Desk.peq': b'Q2PEQ02\0' + bytes(desk), f'{IMPORT}/HD650.txt': text}).advanced()
    p.click('Presets', 'Desk.peq', '1  ', 'Gain', '+4.0 dB')
    p.ret()
    p.click('Presets', 'Import from SD /EQ', 'HD650.txt')
    assert p.title() == 'Preset saved; active EQ unchanged'
    p.ret()
    p.click('Save editor preset')
    assert p.captions()[0] == 'Output gain High' and p.captions()[7] == 'Update Desk'
    assert (p.ui.draft.bands[0].gain, p.ui.draft.bands[0].frequency) == (4, 1000)
    assert Preset.from_buffer_copy(p.card.files[f'{SAVED}/HD650.peq'], 8).bands[0].gain == -3


def test_advanced_can_retry_low_gain_without_rewriting_the_eq(fw):
    preset = peak(fw)
    preset.output_gain, preset.crossfeed = 1, 2
    p = page(fw, files={f'{SAVED}/IEM.peq': b'Q2PEQ02\0' + bytes(preset)}).advanced()
    fw.mock('mclGetGainMode', lambda *_: 1)
    fw.mock('write_int_config', lambda v, s, k, *_: -int(C.string_at(k) == b'GAIN'))
    p.click('Presets', 'IEM.peq', 'Apply changes')
    assert p.title() == 'EQ applied. Gain still High' and not fw.calls('mclSetGainMode')
    assert p.card.state().peq.bands[0].gain == 6
    p.card.fail_writes = True  # Retry only needs the missing setting
    fw.mock('write_int_config', lambda v, s, k, *_: p.config.append((C.string_at(s).decode(), C.string_at(k).decode(), v)))
    p.click('Retry preset settings')
    assert p.title() == 'Applied' and p.config == [('PLAYSET', 'GAIN', 0)]
    assert fw.calls('mclSetGainMode')[-1][1][:2] == (0, 1) and 'Retry preset settings' not in p.captions()


@pytest.mark.parametrize('surround, failed, value', [
    (2, 'SURROUND', 1), (2, 'DSEFDSP', 112), (2, 'DSEXROOM', 3), (2, 'STEREOWIDTH', 7), (2, 'WIDTHMODE', 1),
    (0, 'STEREOWIDTH', 7), (0, 'WIDTHMODE', 1), (0, 'DYNAMICS', 2),
])
def test_any_stereo_setting_failing_defers_high_gain_until_retry(fw, surround, failed, value):
    preset = peak(fw)
    preset.output_gain, preset.surround, preset.width = 2, surround, 8
    preset.width_mode, preset.dynamics = 2, 3
    p = page(fw, files={f'{SAVED}/Pair.peq': b'Q2PEQ02\0' + bytes(preset)}).advanced()
    fw.mock('write_int_config', lambda v, s, k, *_: -int(C.string_at(k).decode() == failed))
    p.click('Presets', 'Pair.peq', 'Apply changes')
    assert p.title() == 'EQ applied. Check output settings' and not fw.calls('mclSetGainMode')
    p.card.fail_writes = True
    fw.mock('write_int_config', lambda v, s, k, *_: p.config.append((C.string_at(s).decode(), C.string_at(k).decode(), v)))
    p.click('Retry preset settings')
    retry = [('Q2POD', failed, value)]
    if failed == 'DSEXROOM':
        retry.append(('Q2POD', 'SURROUND', 1))
    if failed in ('SURROUND', 'DSEXROOM'):
        retry.extend([('Q2POD', 'STEREOWIDTH', 7), ('Q2POD', 'DSEFDSP', 112), ('Q2POD', 'WIDTHMODE', 1)])
    if surround and failed == 'STEREOWIDTH':
        retry.insert(0, ('Q2POD', 'DSEFDSP', 112))
    assert p.title() == 'Applied' and p.config == retry + [('PLAYSET', 'GAIN', 1)]
    assert fw.calls('mclSetGainMode')[-1][1][:2] == (1, 1)


@pytest.mark.parametrize('line_out, fail_gain', [(False, False), (False, True), (True, False)])
def test_a_failed_width_write_still_allows_lower_gain_unless_locked_or_unsaved(fw, line_out, fail_gain):
    preset = peak(fw)
    preset.output_gain, preset.width = 1, 8  # Low, 120%
    p = page(fw, files={f'{SAVED}/Pair.peq': b'Q2PEQ02\0' + bytes(preset)}).open()
    fw.var('g_output_way', C.c_ubyte).value = line_out
    fw.mock('mclGetGainMode', lambda *_: 1)
    fw.mock('write_int_config', lambda v, s, k, *_: -int(C.string_at(k) == b'STEREOWIDTH' or fail_gain))
    simple_presets(p)
    p.click('Pair.peq')
    assert p.e3.status == (b'EQ applied. Gain still High' if fail_gain else b'EQ applied. Check output settings')
    keys = [C.string_at(a[2]) for _, a in fw.calls('write_int_config')]
    assert keys == ([b'STEREOWIDTH'] if line_out else [b'STEREOWIDTH', b'GAIN'])
    assert [a[0] for _, a in fw.calls('mclSetGainMode')] == ([] if line_out or fail_gain else [0])


def test_a_band_edit_after_a_failed_high_gain_pick_never_retries_it(fw):
    preset = peak(fw)
    preset.output_gain = 2
    p = page(fw, files={f'{SAVED}/Pair.peq': b'Q2PEQ02\0' + bytes(preset)}).advanced()
    fw.mock('write_int_config', lambda *_: -1)
    p.click('Presets', 'Pair.peq', 'Apply changes')
    assert 'Retry preset settings' in p.captions()
    fw.mock('write_int_config', lambda *_: 0)
    p.click('1  ', 'Gain', '+4.0 dB')
    p.ret()
    p.click('Apply changes')
    assert p.card.state().peq.bands[0].gain == 4 and not fw.calls('mclSetGainMode')


def test_deleting_the_loaded_file_frees_its_save_slot_and_keeps_the_active_eq(fw):
    path = f'{SAVED}/Manual 04.peq'
    p = page(fw, files={path: b'Q2PEQ02\0' + bytes(peak(fw))}).advanced()
    p.click('Presets', 'Manual 04.peq', 'Apply changes')
    active = p.card.files[ACTIVE]
    p.click('Presets', 'Delete a preset', 'Manual 04.peq', 'Delete Manual 04.peq? Confirm')
    p.ret()
    p.click('Save editor preset')
    assert 'Update Manual 04' not in p.captions() and 'Save as Manual 04' in p.captions()
    assert path not in p.card.files and p.card.files[ACTIVE] == active


@pytest.mark.parametrize('then, offered', [('rename', 'Update Road'), ('delete', None)])
def test_the_playing_preset_is_known_by_its_file_s_new_name_and_by_none_once_deleted(fw, then, offered):
    p = page(fw, files={f'{SAVED}/Desk.peq': b'Q2PEQ02\0' + bytes(peak(fw)), f'{SAVED}/Other.peq': b'Q2PEQ02\0' + bytes(peak(fw, 3))}).advanced()
    p.click('Presets', 'Desk.peq', 'Apply changes', 'Presets', 'Other.peq')  # Desk plays, Other is the draft
    if then == 'rename':
        p.click('Presets', 'Rename a preset', 'Desk.peq')
        p.text[p.edit()] = 'Road'
        p.handler(p.edit(), EVT_IM_ACTION)()
        p.settle()
    else:
        p.click('Presets', 'Delete a preset', 'Desk.peq', 'Delete Desk.peq? Confirm')
        p.ret()
    p.click('Save editor preset')
    assert 'Update Other' in p.captions()  # the draft's own file is another
    p.ret(), p.ret()
    p.ui.dirty = 0
    reopen(p).click('Presets', 'Save editor preset')
    assert [c for c in p.captions() if c.startswith('Update')] == ([offered] if offered else [])


def test_a_built_in_preset_keeps_its_name_when_a_file_of_that_name_is_renamed(fw):
    p = page(fw, files={f'{SAVED}/Rock.peq': b'Q2PEQ02\0' + bytes(peak(fw))}).advanced()
    p.click('Presets', 'Stock presets', 'Rock', 'Apply changes', 'Presets', 'Rename a preset', 'Rock.peq')
    p.text[p.edit()] = 'Desk'
    p.handler(p.edit(), EVT_IM_ACTION)()
    p.settle()
    assert f'{SAVED}/Desk.peq' in p.card.files and p.title() == 'Renamed to Desk'
    assert (p.ui.applied, p.ui.name) == (b'Rock', b'Rock')  # as Simple's switch says, and the draft


def test_a_reset_draft_belongs_to_no_preset_and_its_apply_changes_only_the_curve(fw):
    preset, path = peak(fw), f'{SAVED}/Desk.peq'
    preset.output_gain = 2
    p = page(fw, files={path: b'Q2PEQ02\0' + bytes(preset)}).advanced()
    p.click('Presets', 'Desk.peq', 'Reset to defaults', 'Reset all bands? Confirm')
    p.click('Presets', 'Save editor preset')
    assert not [c for c in p.captions() if c.startswith('Update')]
    p.ret(), p.ret()
    p.click('Apply changes')
    assert p.title() == 'Applied' and not any(band.gain for band in p.card.state().peq.bands)
    assert not fw.calls('mclSetGainMode') and not p.config


@pytest.mark.parametrize('leave', ['tab', 'page', 'output'])
def test_a_retry_of_a_preset_s_settings_ends_with_its_page_tab_or_output(fw, leave):
    preset = peak(fw)
    preset.output_gain = 2
    p = page(fw, files={f'{SAVED}/Pair.peq': b'Q2PEQ02\0' + bytes(preset)}, values={('Q2POD', 'EQOUTPUT'): '1'})
    output = fw.fn('eq_output', None, C.c_char_p)
    output(b'4.4mm')
    p.advanced()
    fw.mock('write_int_config', lambda *_: -1)
    p.click('Presets', 'Pair.peq', 'Apply changes')
    assert 'Retry preset settings' in p.captions()
    fw.mock('write_int_config', lambda *_: 0)
    if leave == 'tab':
        p.tab(60)
        p.tab(300)
    elif leave == 'page':
        reopen(p)
    else:
        output(b'usb')
        p.settle()
    assert 'Retry preset settings' not in p.captions() and 'Nothing to apply' in p.captions()
    assert not fw.calls('mclSetGainMode')


def test_dragging_a_ring_after_a_failed_setting_is_an_edit_to_apply(fw):
    preset = peak(fw)
    preset.output_gain = 2
    p = page(fw, files={f'{SAVED}/Pair.peq': b'Q2PEQ02\0' + bytes(preset)}).advanced()
    fw.mock('write_int_config', lambda *_: -1)
    p.click('Presets', 'Pair.peq', 'Apply changes')
    assert 'Retry preset settings' in p.captions()
    fw.mock('write_int_config', lambda *_: 0)
    graph, x = p.ui.graph, round(fw.fn('peq_ui__graph_x', C.c_float, C.c_double)(1000))
    y = lambda db: 48 + 42 - round(db * 2.4)  # page y
    p.touch(graph, EVT_POINTER_DOWN, x, y(6))
    p.touch(graph, EVT_POINTER_MOVE_BEFORE, x, y(-5))
    p.touch(graph, EVT_POINTER_UP_BEFORE, x, y(-5))
    p.settle()
    assert 'Apply changes' in p.captions() and 'Retry preset settings' not in p.captions()
    p.click('Apply changes')
    assert p.card.state().peq.bands[0].gain == -5 and not fw.calls('mclSetGainMode')


@pytest.mark.parametrize('busy', ['list', 'name', 'unsaved slider'])
def test_the_shortcut_leaves_a_list_a_name_or_a_slider_not_saved_yet_as_it_is(fw, busy):
    p = page(fw, state(fw, EQ_3, gains=(2, 0, 0)), files={f'{SAVED}/Rock.peq': b'x'})
    if busy == 'unsaved slider':
        p.open()
        p.card.fail_writes = True
        p.e3.gain[0], p.e3.dirty = 4, 1
    else:
        p.advanced().click('Presets', *(['Rename a preset', 'Rock.peq'] if busy == 'name' else []))
    screen = p.ui.screen
    fw.mock('window_manager', lambda *_: 0)
    fw.fn('peq_presets', None, C.c_void_p)(p.page)
    p.settle()
    assert p.ui.screen == screen and not fw.calls('navigator_to_with_context')
    if busy == 'unsaved slider':
        assert (p.e3.gain[0], p.e3.dirty) == (4, 1)


def test_an_output_change_cancels_replacement_of_a_different_draft_without_recalling_gain(fw):
    pair = peak(fw, 2)
    pair.output_gain, pair.crossfeed = 2, 3
    pair.width_mode, pair.dynamics = 2, 3
    path = f'{SAVED}/Desk.peq'
    original = b'Q2PEQ02\0' + bytes(peak(fw))
    p = page(fw, files={path: original, f'{OUTPUTS}/usb': saved(state(fw, peq=pair))}, values={('Q2POD', 'EQOUTPUT'): '1'})
    output = fw.fn('eq_output', None, C.c_char_p)
    output(b'4.4mm')
    p.advanced()
    p.click('Presets', 'Desk.peq', 'Apply changes', 'Presets', 'Save editor preset', 'Output gain', 'Update Desk')
    assert p.ui.screen == CONFIRM
    output(b'usb')
    p.settle()
    assert p.ui.screen == SAVES and p.captions()[:2] == ['Output gain High', 'Crossfeed Medium']
    assert p.captions()[5:7] == ['Smart Width On', 'Dynamics High']
    assert p.captions()[7] == 'Save as Manual 01'
    assert p.card.files[path] == original and p.ui.draft.bands[0].gain == 2
    assert not p.config and not fw.calls('mclSetGainMode')


def test_an_output_change_under_the_width_list_saves_the_new_outputs_eq(fw):
    """EQ per Output: the editor shows the output that plays, and so does a preset saved from it."""
    p = page(fw, files={f'{OUTPUTS}/usb': saved(state(fw, peq=peak(fw, 2)))}, values={('Q2POD', 'EQOUTPUT'): '1'})
    output = fw.fn('eq_output', None, C.c_char_p)
    output(b'4.4mm')
    p.advanced()
    p.click('Presets', 'Save editor preset', 'Stereo Width')
    assert p.title() == 'Stereo Width'
    output(b'usb')
    p.settle()
    assert p.ui.screen == SAVES and p.ui.draft.bands[0].gain == 2
    p.click('Stereo Width', '120%', 'Save as Manual 01')
    data = p.card.files[f'{SAVED}/Manual 01.peq']
    assert data.startswith(b'Q2PEQ02\0') and Preset.from_buffer_copy(data, 8).bands[0].gain == 2


def test_a_stock_preset_cannot_update_a_same_named_file_or_recall_its_gain(fw):
    preset = peak(fw)
    preset.output_gain = 2
    path, original = f'{SAVED}/Rock.peq', b'Q2PEQ02\0' + bytes(preset)
    p = page(fw, files={path: original}).advanced()
    p.click('Presets', 'Rock.peq', 'Presets', 'Stock presets', 'Rock', 'Apply changes', 'Preamp', '-3.0 dB')
    p.click('Presets', 'Save editor preset')
    assert p.captions()[7] == 'Save as Manual 01'
    assert p.card.files[path] == original and not p.config and not fw.calls('mclSetGainMode')


@pytest.mark.parametrize('gain, crossfeed, expected', [
    (0, 0, []),  # the old zeroed spare word
    (1, 2, []),  # both already set
    (0, 4, [('Q2POD', 'CROSSFEED', 3)]),
    (2, 0, [('PLAYSET', 'GAIN', 1)]),
])
def test_a_preset_changes_only_the_settings_it_needs_to(fw, gain, crossfeed, expected):
    preset = peak(fw)
    preset.output_gain, preset.crossfeed = gain, crossfeed
    p = page(fw, files={f'{SAVED}/Pair.peq': b'Q2PEQ02\0' + bytes(preset)}, values={('Q2POD', 'CROSSFEED'): '1'}).open()
    simple_presets(p)
    p.click('Pair.peq')
    assert p.config == expected and bool(fw.calls('mclSetGainMode')) == (gain == 2)


@pytest.mark.parametrize('failed, gain, line_out, message', [
    ('GAIN', 2, False, b'EQ applied. Could not save gain'),
    ('GAIN', 1, False, b'EQ applied. Gain still High'),
    ('both', 1, False, b'Gain still High. Only EQ applied'),
    ('CROSSFEED', 2, False, b'EQ applied. Gain and crossfeed unchanged'),
    ('CROSSFEED', 1, False, b'EQ applied. Could not save crossfeed'),
    (None, 2, True, b'EQ applied. Gain locked on Line Out'),
    ('CROSSFEED', 2, True, b'EQ applied. Gain locked. Crossfeed not saved'),
])
def test_a_failed_setting_or_line_out_never_raises_gain(fw, failed, gain, line_out, message):
    preset = peak(fw)
    preset.output_gain, preset.crossfeed = gain, 2
    p = page(fw, files={f'{SAVED}/Pair.peq': b'Q2PEQ02\0' + bytes(preset)}).open()
    fw.var('g_output_way', C.c_ubyte).value = line_out
    fw.mock('mclGetGainMode', lambda *_: int(gain == 1))
    keys = []
    fw.mock('write_int_config', lambda v, s, k, *_: keys.append(C.string_at(k).decode()) or -int(failed in (keys[-1], 'both')))
    simple_presets(p)
    p.click('Pair.peq')
    assert p.e3.status == message and p.card.state().peq.bands[0].gain == 6
    assert [args[0] for _, args in fw.calls('mclSetGainMode')] == ([0] if gain == 1 and failed == 'CROSSFEED' else [])
    assert 'CROSSFEED' in keys and ('GAIN' in keys) == (failed == 'GAIN' or gain == 1)


def test_simple_lists_saved_presets_first_and_plays_the_file_even_with_a_stock_name(fw):
    vocal = peak(fw, 3, 2000, enabled=2)
    vocal.automatic, vocal.preamp, vocal.balance = 2, -4.5, 1.5
    files = {f'{SAVED}/Vocal.peq': b'Q2PEQ02\0' + bytes(vocal), f'{SAVED}/Mix.peq': b'bad',
             f'{SAVED}/._Mix.peq': b'x', f'{IMPORT}/Stage.txt': b'Preamp: -3 dB\n'}
    p = page(fw, state(fw, EQ_OFF, hold=1, gains=(2, 0, -1)), files).open()
    simple_presets(p)
    assert p.captions() == ['Mix.peq', 'Vocal.peq', 'Pop', 'Rock', 'Dance', 'Blues', 'Metal', 'Vocal', 'Classical', 'Jazz']
    before = dict(p.card.files)
    p.click('Mix.peq')
    assert p.title() == 'Cannot read preset; settings unchanged' and p.card.files == before
    p.click('Vocal.peq')
    s = p.card.state()
    assert (s.mode, s.hold, bytes(s.peq)) == (EQ_PEQ, 0, bytes(vocal))
    assert list(p.e3.gain) == [2, 0, -1] and not p.e3.on
    assert p.ui.tab == SIMPLE and p.e3.focus == E3_PRESETS and p.ui.applied == b'Vocal'
    assert p.config == [('PLAYSET', 'EQFLAG', 1)] and fw.calls('stock_eq_trampoline')
    assert {path: p.card.files[path] for path in files} == files
    simple_presets(p)
    p.handler(dict(p.rows())['Vocal'], EVT_CLICK)()  # the built-in, not Vocal.peq
    p.settle()
    assert p.card.state().peq.bands[0].gain == -4 and p.ui.tab == SIMPLE


def test_simple_pages_saved_presets_and_uses_the_page_of_the_pick(fw):
    files = {f'{SAVED}/{k:03}.peq': b'Q2PEQ02\0' + bytes(peak(fw, k % 5)) for k in range(130)}
    p = page(fw, files=files).open()
    simple_presets(p)
    assert p.title() == 'Presets 1/2' and p.captions()[1:129] == [f'{k:03}.peq' for k in range(128)]
    p.click('Next page')
    assert p.title() == 'Presets 2/2' and p.captions()[:4] == ['Previous page', '128.peq', '129.peq', 'Pop']
    p.click('129.peq')
    assert p.ui.tab == SIMPLE and p.ui.applied == b'129' and p.card.state().peq.bands[0].gain == 4
    simple_presets(p)
    assert p.title() == 'Presets 1/2'
    p.click('127.peq')
    assert p.ui.applied == b'127' and p.card.state().peq.bands[0].gain == 2


def test_simple_plays_an_import_on_the_output_in_use_when_picked(fw):
    headset = '00:11:22:33:44:55'
    files = {f'{IMPORT}/Stage.txt': b'Filter: ON PK Fc 1000 Hz Gain 3 dB Q 1\n',
             f'{OUTPUTS}/{headset}': saved(state(fw, EQ_OFF))}
    p = page(fw, state(fw, EQ_3, gains=(2, 0, 0)), files, {('Q2POD', 'EQOUTPUT'): '1'})
    output = fw.fn('eq_output', None, C.c_char_p)
    output(b'3.5mm')
    p.advanced()
    p.click('Presets', 'Import from SD /EQ', 'Stage.txt')
    p.ret()
    p.ret()
    p.tab(50)
    simple_presets(p)
    output(headset.encode())
    p.settle()
    p.click('Stage.peq')
    assert p.ui.tab == SIMPLE and p.ui.applied == b'Stage' and p.card.state().mode == EQ_PEQ
    output(b'3.5mm')
    assert p.card.state().mode == EQ_3 and p.card.state().eq3.bands[0].gain == 2
    output(headset.encode())
    assert p.card.state().mode == EQ_PEQ and p.card.state().peq.bands[0].gain == 3


def test_back_from_simple_s_presets_changes_nothing(fw):
    p = page(fw, state(fw, EQ_3, gains=(2, 0, 0))).open()
    before = dict(p.card.files)
    p.e3.focus = E3_PRESETS
    p.centre()
    p.run('e3_single')
    p.settle()
    p.ret()
    assert p.ui.tab == SIMPLE and p.card.files == before and p.e3.focus == E3_PRESETS


@pytest.mark.parametrize('choice', ['Rock', 'Mix.peq'])
def test_a_failed_apply_from_simple_s_presets_says_so_on_simple(fw, choice):
    p = page(fw, state(fw, EQ_3), {f'{SAVED}/Mix.peq': b'Q2PEQ02\0' + bytes(peak(fw))}).open()
    before = dict(p.card.files)
    p.e3.focus = E3_PRESETS
    p.centre()
    p.run('e3_single')
    p.settle()
    p.card.fail_writes = True
    p.click(choice)
    assert p.ui.tab == SIMPLE and p.e3.status == b'Apply failed; active EQ unchanged'
    assert p.card.files == before and not fw.calls('stock_eq_trampoline')


def test_unsaved_gains_keep_simple_when_presets_can_t_save_them(fw):
    p = page(fw, state(fw, EQ_3)).open()
    p.e3.gain[0], p.e3.dirty, p.e3.focus = 4, 1, E3_PRESETS
    p.card.fail_writes = True
    p.centre()
    p.run('e3_single')
    assert p.ui.tab == SIMPLE and p.e3.dirty and not p.pending('render')
    p.tab(300)
    assert p.ui.tab == SIMPLE  # nor the tab bar


def test_the_save_timer_saves_a_turn(fw):
    p = page(fw, state(fw, EQ_3)).open()
    p.centre()
    p.run('e3_single')
    assert p.e3.adjusting
    p.key(KEY_NEXT), p.key(KEY_NEXT)
    assert p.card.state().eq3.bands[0].gain == 0 and len(p.pending('e3_tick')) == 1  # one save for the turns
    assert p.run('e3_tick') == RET_REMOVE
    assert p.card.state().eq3.bands[0].gain == 1 and not p.e3.dirty and fw.calls('stock_eq_trampoline')


def test_centre_or_return_ends_an_adjustment(fw):
    p = page(fw, state(fw, EQ_3)).open()
    for end in ('centre', 'return'):
        p.centre()
        p.run('e3_single')
        p.key(KEY_PREV)
        if end == 'centre':
            assert p.key(KEY_CENTER) == 1 and not p.pending('e3_single')
        else:
            p.ret()
        assert not p.e3.adjusting and p.e3.focus == E3_LOW and not fw.calls('navigator_back')
    assert p.card.state().eq3.bands[0].gain == -1
    p.ret()
    assert fw.calls('navigator_back')


def test_a_tap_on_r_resets_the_sliders_and_a_drag_follows_the_finger(fw):
    p = page(fw, state(fw, EQ_3, gains=(3, -2, 4))).open()
    view, y, shown = p.e3.view, fw.fn('peq_ui__e3_y', C.c_int, C.c_double), e3_canvas(fw, p)
    centre = lambda text: (lambda left, top, w, h: (left + w // 2, top + h // 2))(*shown.text(text)[0][3])  # where it's drawn
    assert p.touch(view, EVT_POINTER_DOWN, *centre('R')) == 0 and p.e3.focus == E3_RESET
    assert list(p.e3.gain) == [0, 0, 0] and [p.card.state().eq3.bands[k].gain for k in range(3)] == [0, 0, 0]  # saved at once
    assert fw.calls('stock_eq_trampoline') and not p.e3.dirty  # and heard
    top, bottom, x = y(6), y(-6), centre('Mid')[0]  # the travel's ends: +-6 dB
    p.touch(view, EVT_POINTER_DOWN, x, (top + bottom) // 2)
    assert p.e3.focus == E3_MID and p.e3.dragging and p.e3.adjusting and p.e3.gain[1] == 0
    p.touch(view, EVT_POINTER_MOVE_BEFORE, x, bottom)
    assert p.e3.gain[1] == -6
    p.touch(view, EVT_POINTER_MOVE_BEFORE, x, top - 20)  # past the end
    assert p.e3.gain[1] == 6
    p.touch(view, EVT_POINTER_UP_BEFORE, x, top)
    assert not p.e3.dragging and p.card.state().eq3.bands[1].gain == 6
    assert p.touch(view, EVT_POINTER_MOVE_BEFORE, x, bottom) == 0 and p.e3.gain[1] == 6  # no finger down


def test_a_finger_on_a_band_s_ring_drags_its_gain_and_holds_the_list(fw):
    s = state(fw, EQ_PEQ)
    s.peq.bands[5].enabled = 1  # 1 kHz on at 0 dB; the other nine off on the same line, with no rings
    p = page(fw, s).advanced()
    before, view, graph = dict(p.card.files), p.ui.view, p.ui.graph
    at = lambda f: round(fw.fn('peq_ui__graph_x', C.c_float, C.c_double)(f))
    x, y = at(1000), lambda db: 48 + 42 - round(db * 2.4)  # page y
    press = lambda gx, gy: p.touch(graph, EVT_POINTER_DOWN, gx, gy)
    p.ui.drag = 3  # a lift never seen
    assert press(x, y(15)) == 0 and not p.ui.drag  # off every ring: the list's
    assert press(at(500), y(0)) == 0 and not p.ui.drag and p.props[(view, 'yslidable')] == 1  # an off band takes none
    assert p.touch(graph, EVT_POINTER_MOVE_BEFORE, x, y(5)) == 0 and p.ui.draft.bands[5].gain == 0
    assert press(x, y(0)) == 0 and p.ui.drag == 6 and p.props[(view, 'yslidable')] == 0  # 1 kHz's, the list held
    assert not p.ui.dirty  # the press alone changes nothing
    p.touch(graph, EVT_POINTER_MOVE_BEFORE, x + 30, y(5))  # sideways moves no frequency
    b = p.ui.draft.bands[5]
    assert (b.gain, b.frequency, p.ui.band, p.ui.dirty) == (5, 1000, 5, 1)
    assert p.ui.curve[0][x - GRAPH_X] < 42 and fw.calls('widget_invalidate_force') and not p.pending('render')
    p.touch(graph, EVT_POINTER_MOVE_BEFORE, x, y(-2.5))
    assert b.gain == -2.5
    p.touch(graph, EVT_POINTER_MOVE_BEFORE, x, y(-30))
    assert b.gain == -GRAPH_DB  # the graph's foot
    p.touch(graph, EVT_POINTER_MOVE_BEFORE, x, y(30))
    assert b.gain == GRAPH_DB  # the graph's top
    p.touch(graph, EVT_POINTER_UP_BEFORE, x, y(30))
    assert not p.ui.drag and p.props[(view, 'yslidable')] == 0  # still held: stock's release would fling it
    p.settle()
    assert p.ui.view != view and p.props[(p.ui.view, 'yslidable')] == 1  # the new list scrolls
    assert '6  Peaking 1000 Hz +15.0 dB' in p.captions() and 'Apply changes' in p.captions()
    assert 'Preamp Auto (44.1: -15.0 / 48: -15.0)' in p.captions()  # kept up to date at the lift
    assert p.card.files == before  # the draft only: Apply plays it
    p.props[(p.ui.view, 'yoffset')] = 30  # scrolled: the ring is 30 px higher on the page
    assert press(x, y(15) - 30) == 0 and p.ui.drag == 6
    abort = C.create_string_buffer(0x40)
    struct.pack_into('<i', abort, 0, EVT_POINTER_ABORT)
    p.handler(p.ui.graph, EVT_POINTER_ABORT)(C.addressof(abort))
    assert not p.ui.drag and p.pending('render')  # stale_heal's abort lets go
    p.settle()
    assert p.touch(p.ui.graph, EVT_POINTER_MOVE_BEFORE, x, y(-5)) == 0 and p.ui.draft.bands[5].gain == GRAPH_DB


# Simple's paint.

def e3_canvas(fw, p):
    canvas = Canvas(fw)
    paint(fw, p.e3.view, canvas)
    return canvas


def test_simple_paints_the_switch_the_sliders_and_their_values(fw):
    p = page(fw, state(fw, EQ_3, gains=(1.5, 0, -6))).open()
    c = e3_canvas(fw, p)
    assert [t[0] for t in c.texts] == ['Enabled: On', 'Presets', 'R', 'Low', '+1.5 dB', 'Mid', '0 dB', 'High', '-6.0 dB']
    y = fw.fn('peq_ui__e3_y', C.c_int, C.c_double)
    zero, up, down = y(0), y(1.5), y(-6)
    assert up < zero < down
    rects = grid(c)
    bars = [g for g in rects if g[0] == tone(fw) and g[2] <= zero <= g[2] + g[4]]  # the accent's that meet 0 dB
    assert [(y, h) for _, _, y, _, h in bars] == [(up, zero - up), (zero, 1), (zero, down - zero + 1)]  # each from 0 dB to its gain
    xs = [x for _, x, _, _, _ in bars]
    assert xs[0] < xs[1] < xs[2] and xs[1] - xs[0] == xs[2] - xs[1]  # Low, Mid, High evenly
    assert [g for g in rects if g[2] == zero and g[4] == 1 and g[1] < xs[0] and g[1] + g[3] > xs[2] + bars[2][3]]  # 0 dB, across all
    assert c.fill == c.lcd_fill
    # the wheel's slider on a card: its name, its travel and its value on it, and one slider along as the wheel turns
    assert p.key(KEY_NEXT) == 1 and p.e3.focus == E3_MID
    turned = grid(e3_canvas(fw, p))
    (low,), (mid,) = [g for g in rects if g not in turned], [g for g in turned if g not in rects]
    for card, name, value, bar in ((low, 'Low', '+1.5 dB', bars[0]), (mid, 'Mid', '0 dB', bars[1])):
        travel = (bar[1], y(6), bar[3], y(-6) - y(6))
        assert holds(card[1:], c.text(name)[0][3]) and holds(card[1:], travel) and holds(card[1:], c.text(value)[0][3])
    assert mid[1] - low[1] == xs[1] - xs[0] and mid[2:] == low[2:] and rects.index(low) < rects.index(bars[0])  # under its bar


def slider(c, name, at):
    """Simple's slider called name, its gain at y == at, in a paint: its value's colour and its handle's, each centred under
    the name, the handle on y."""
    (left, _, w, _), = [t[3] for t in c.texts if t[0] == name]
    (value,) = [t[2] for t in c.texts if t[0].endswith('dB') and 2 * t[3][0] + t[3][2] == 2 * left + w]
    (handle,) = [g[0] for g in c.rects if 2 * g[1] + g[3] == 2 * left + w and 2 * g[2] + g[4] == 2 * at]
    return value, handle


def test_simple_off_is_grey_and_an_adjusted_slider_lit(fw):
    gains = (3, -2, 4)  # apart, so no handle shares its centre with the track's or a bar's
    p = page(fw, state(fw, EQ_OFF, gains=gains)).open()
    y = fw.fn('peq_ui__e3_y', C.c_int, C.c_double)
    c = e3_canvas(fw, p)
    assert c.text('Enabled: Off') and not [g for g in grid(c) if g[0] == tone(fw)]  # no accent anywhere
    sliders = lambda c: [slider(c, name, y(gain)) for name, gain in zip(('Low', 'Mid', 'High'), gains)]
    before = sliders(c)
    p.centre()
    p.run('e3_single')
    assert p.e3.adjusting and p.e3.focus == E3_LOW
    c = e3_canvas(fw, p)
    after = sliders(c)
    assert not [g for g in grid(c) if g[0] == tone(fw)]  # adjusting doesn't turn it on
    assert after[1:] == before[1:] and after[0][0] != before[0][0] and after[0][1] != before[0][1]  # Low's value and handle
    assert all(bright(after[0][k]) > bright(other[k]) for other in after[1:] for k in (0, 1))  # the brighter


@pytest.mark.parametrize('name, shown, small', (('', 'Advanced', False), ('Rock', 'Rock', False), ('Headphones', 'Headphones', True),
                                                ('Headphones X', 'Headphones X', True), ('Sennheiser HD 600', 'Sennheiser H', True),
                                                ('Café Del Mar!', 'Café Del Ma', True),  # 12 bytes, the e two of them
                                                ('Bass Boost €€', 'Bass Boost ', True),  # byte 12 inside the euro: all of it goes
                                                ('Party Mix \U0001f389', 'Party Mix ', True),
                                                ('€€€€€', '€€€€', True)))
def test_a_playing_peq_shows_on_under_its_preset_s_name(fw, name, shown, small):
    p = page(fw, state(fw, EQ_PEQ)).open()
    p.ui.applied = name.encode()
    c = e3_canvas(fw, p)
    switch = c.texts[0]
    assert switch[0] == shown and len(shown.encode()) <= 12
    assert (switch[1] < c.text('Presets')[0][1]) == small  # past nine characters, smaller
    names = [t[2] for t in c.texts if t[0] in ('Low', 'Mid', 'High')]
    assert len(names) == 3 and all(bright(n) < bright(switch[2]) for n in names)  # dimmed: one takes over as 3EQ


def test_a_stray_continuation_byte_is_drawn_as_itself(fw):
    p = page(fw, state(fw, EQ_PEQ)).open()
    p.ui.applied = b'a\x80b\xf0\x9f\x8e\xb5'
    assert e3_canvas(fw, p).texts[0][0] == 'a\x80b\U0001f3b5'


def test_the_tabs_paint_the_open_one_and_the_wheel_s(fw):
    p = page(fw).open()
    c = Canvas(fw)
    paint(fw, p.ui.bar, c)
    (simple,), (advanced,) = c.text('Simple'), c.text('Advanced')
    assert bright(simple[2]) > bright(advanced[2])  # the open tab the brighter
    (accent,) = [g for g in grid(c) if g[0] == tone(fw)]
    left, width = simple[3][0], simple[3][2]
    assert left <= accent[1] and accent[1] + accent[3] <= left + width  # under Simple
    for _ in range(E3_LOW - E3_TABS):
        p.key(KEY_PREV)
    assert p.e3.focus == E3_TABS
    wheel = Canvas(fw)
    paint(fw, p.ui.bar, wheel)
    assert [g for g in c.rects if g not in wheel.rects] == [] and wheel.texts == c.texts
    (card,) = [g for g in grid(wheel) if g not in grid(c)]  # Advanced on the card Centre would open
    x, w = advanced[3][0], advanced[3][2]
    assert card[1] <= x and x + w <= card[1] + card[3] and card[1] >= left + width  # under Advanced, clear of Simple
    assert card[0] != tone(fw)
    p.e3.status = b'Save failed; EQ unchanged'
    c = Canvas(fw)
    paint(fw, p.ui.bar, c)
    assert not c.texts  # the message has the bar


# EQ per Output.

def owner(card):
    data = card.files.get(f'{OUTPUTS}/owner')
    return data[8:].rstrip(b'\0').decode() if data and data[:8] == b'Q2OWNER\0' else None


def test_each_output_keeps_its_own_eq(fw):
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_3, gains=(3, 0, 0)))})
    output = fw.fn('eq_output', None, C.c_char_p)
    output(b'3.5mm')
    assert owner(card) == '3.5mm' and card.state().mode == EQ_3  # the first: keeps what plays
    output(b'usb')
    assert owner(card) == 'usb' and card.state(f'{OUTPUTS}/3.5mm').eq3.bands[0].gain == 3
    usb = state(fw, EQ_PEQ, peq=peak(fw, 6))
    card.files[ACTIVE] = saved(usb)
    output(b'3.5mm')
    assert card.state().mode == EQ_3 and card.state().eq3.bands[0].gain == 3 and fw.calls('stock_eq_trampoline')
    assert card.state(f'{OUTPUTS}/usb').mode == EQ_PEQ and owner(card) == '3.5mm'
    calls = len(fw.calls('fw_rename'))
    output(b'3.5mm')  # the same output: nothing
    assert len(fw.calls('fw_rename')) == calls


def test_an_output_left_before_any_eq_was_made_keeps_none(fw):
    """docs/manual/guide.html: outputs keep their own EQ. None at all is the first one's: the EQ then made on the
    headphones must not become the jack's too."""
    card, headphones = Card(fw), b'00:11:22:33:44:55'
    output = fw.fn('eq_output', None, C.c_char_p)
    output(b'3.5mm')
    output(headphones)
    card.files[ACTIVE] = saved(state(fw, EQ_PEQ, peq=peak(fw, 6)))
    output(b'3.5mm')
    assert card.state().mode == EQ_OFF and card.state().peq.bands[0].gain == 0
    output(headphones)
    assert card.state().mode == EQ_PEQ and card.state().peq.bands[0].gain == 6


def test_off_to_off_leaves_the_filter_out(fw):
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_OFF)), f'{OUTPUTS}/usb': saved(state(fw, EQ_OFF, gains=(1, 0, 0)))})
    output = fw.fn('eq_output', None, C.c_char_p)
    output(b'3.5mm')
    output(b'usb')
    assert card.state().eq3.bands[0].gain == 1 and not fw.calls('stock_eq_trampoline')


def test_an_off_comparison_held_on_the_page_ends_when_the_output_changes(fw):
    """Off on the 3.5 mm jack holds its preamp for comparison; the plug moves to USB, whose EQ is Off too. The player
    must hear that the hold is gone, or it keeps the old level until the next track."""
    p = page(fw, state(fw, EQ_3, gains=(6, 0, 0)), {f'{OUTPUTS}/usb': saved(state(fw, EQ_OFF, gains=(1, 0, 0)))},
             {('Q2POD', 'EQOUTPUT'): '1'})
    output = fw.fn('eq_output', None, C.c_char_p)
    output(b'3.5mm')
    p.open()
    fw.fn('peq_ui__e3_switch', None, C.c_int)(0)
    assert p.card.state().hold == 1
    told = len(fw.calls('stock_eq_trampoline'))
    output(b'usb')
    assert p.card.state().hold == 0 and p.card.state().eq3.bands[0].gain == 1
    assert len(fw.calls('stock_eq_trampoline')) > told


def test_a_new_output_s_eq_that_can_t_be_saved_keeps_the_old_owner(fw):
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_3)), f'{OUTPUTS}/usb': saved(state(fw, EQ_PEQ, peq=peak(fw, 6)))})
    output = fw.fn('eq_output', None, C.c_char_p)
    output(b'3.5mm')
    renames = len(fw.calls('fw_rename'))
    real = card.fopen
    fw.mock('fw_fopen', lambda path, mode, *_: 0 if C.string_at(path).startswith(ACTIVE.encode()) and b'w' in C.string_at(mode) else real(path, mode))
    output(b'usb')
    assert owner(card) == '3.5mm' and card.state().mode == EQ_3 and len(fw.calls('fw_rename')) == renames + 1  # only 3.5mm's slot


def two_outputs(fw):
    """3.5 mm's EQ plays, and USB has its own."""
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_3, gains=(3, 0, 0))), f'{OUTPUTS}/usb': saved(state(fw, EQ_3, gains=(-4, 0, 0)))})
    output = fw.fn('eq_output', None, C.c_char_p)
    output(b'3.5mm')
    return card, output


def test_a_failed_owner_save_cannot_give_the_jack_the_usb_eq_after_a_restart(fw):
    card, output = two_outputs(fw)
    fw.mock('fw_rename', lambda old, new, *_: -1 if C.string_at(new) == f'{OUTPUTS}/owner'.encode() else card.rename(old, new))
    output(b'usb')
    fw.mock('fw_rename', card.rename)
    fw.var('peq_ui__eq_owner', C.c_char * 20).value = b''
    fw.fn('peq_boot', None)()
    output(b'3.5mm')
    assert owner(card) == '3.5mm' and card.state().eq3.bands[0].gain == 3
    output(b'usb')
    assert owner(card) == 'usb' and card.state().eq3.bands[0].gain == -4
    output(b'3.5mm')
    assert card.state().eq3.bands[0].gain == 3


@pytest.mark.parametrize('cut', [1, 2, 3, 4, 5])
def test_power_loss_at_each_rename_of_an_output_change(fw, cut):
    card, output = two_outputs(fw)
    images = []

    def rename(old, new, *_):
        card.rename(old, new)
        images.append(dict(card.files))
        return 0

    fw.mock('fw_rename', rename)
    output(b'usb')
    fw.mock('fw_rename', card.rename)
    card.files = images[cut - 1]
    fw.var('peq_ui__eq_owner', C.c_char * 20).value = b''
    fw.fn('peq_boot', None)()
    output(b'3.5mm')
    assert card.state().eq3.bands[0].gain == 3 and owner(card) == '3.5mm'
    output(b'usb')
    assert card.state().eq3.bands[0].gain == -4 and owner(card) == 'usb'
    assert set(card.files) == {ACTIVE, *(f'{OUTPUTS}/{name}' for name in ('owner', '3.5mm', 'usb'))}


@pytest.mark.parametrize('on', [0, 1])
@pytest.mark.parametrize('restart', [False, True])
def test_a_failed_output_switch_setting_is_recovered_with_the_curve(fw, on, restart):
    modes = (EQ_OFF, EQ_3)
    card = Card(fw, {ACTIVE: saved(state(fw, modes[1 - on])), f'{OUTPUTS}/usb': saved(state(fw, modes[on]))})
    output = fw.fn('eq_output', None, C.c_char_p)
    flag = fw.var('g_equalizer_flag', C.c_ubyte)
    flag.value = 1 - on
    Config(fw, EQFLAG=flag.value)
    output(b'3.5mm')
    fw.mock('write_int_config', lambda *_: -1)
    output(b'usb')
    assert card.state().mode == modes[on] and flag.value == on and f'{OUTPUTS}/owner.next' in card.files
    if restart:
        flag.value = 1 - on
        fw.var('peq_ui__eq_owner', C.c_char * 20).value = b''
        fw.fn('peq_boot', None)()
    assert flag.value == on and f'{OUTPUTS}/owner.next' in card.files
    writes = []
    fw.mock('write_int_config', lambda v, s, k, *_: writes.append((C.string_at(s), C.string_at(k), v)))
    output(b'usb')
    assert writes == [(b'PLAYSET', b'EQFLAG', on)] and owner(card) == 'usb' and f'{OUTPUTS}/owner.next' not in card.files
    output(b'3.5mm')
    assert flag.value == 1 - on and card.state().mode == modes[1 - on]


@pytest.mark.parametrize('fail', [ACTIVE, f'{OUTPUTS}/owner.next', ACTIVE + '.next'])
def test_a_failed_output_change_retries_on_the_next_pass(fw, fail):
    card, output = two_outputs(fw)
    fw.mock('fw_rename', lambda old, new, *_: -1 if C.string_at(new) == fail.encode() else card.rename(old, new))
    output(b'usb')
    assert owner(card) == '3.5mm' and card.state().eq3.bands[0].gain == 3
    assert not fw.calls('stock_eq_trampoline')
    fw.mock('fw_rename', card.rename)
    output(b'usb')
    assert card.state().eq3.bands[0].gain == -4 and owner(card) == 'usb'
    output(b'3.5mm')
    assert card.state().eq3.bands[0].gain == 3


@pytest.mark.parametrize('error', [24, 12, 5, None], ids=['EMFILE', 'ENOMEM', 'EIO', 'a failed read'])
def test_an_output_s_eq_that_can_t_be_read_waits_for_the_next_pass(fw, error):
    """Taken for an output with none, USB kept the 3.5 mm EQ, and the next change filed that over its own. Nothing is
    written while it waits: a pass comes every 500 ms."""
    card, output = two_outputs(fw)
    before = dict(card.files)
    for _ in range(2):  # and again after a good read: two in a row set nothing aside
        unreadable(fw, card, error, f'{OUTPUTS}/usb')
        output(b'usb')
        output(b'usb')
        assert card.files == before and owner(card) == '3.5mm'
        readable(fw, card)
        output(b'usb')
        assert owner(card) == 'usb' and card.state().eq3.bands[0].gain == -4
        output(b'3.5mm')
        assert owner(card) == '3.5mm' and card.state().eq3.bands[0].gain == 3
        before = dict(card.files)
    assert card.state(f'{OUTPUTS}/usb').eq3.bands[0].gain == -4


def test_an_output_s_eq_that_reads_at_the_second_try_plays_at_once(fw):
    card, output = two_outputs(fw)
    tries = []

    def fopen(path, mode, *_):
        if C.string_at(path) == f'{OUTPUTS}/usb'.encode() and not tries:
            tries.append(1)
            card.errno()[0] = 24  # EMFILE
            return 0
        return card.fopen(path, mode)
    fw.mock('fw_fopen', fopen)
    output(b'usb')
    assert tries and owner(card) == 'usb' and card.state().eq3.bands[0].gain == -4


@pytest.mark.parametrize('error, aside', [(5, True), (None, True), (24, False)], ids=['EIO', 'a failed read', 'EMFILE'])
def test_an_output_s_eq_that_stays_unreadable_is_set_aside_at_the_third_pass(fw, error, aside):
    card, output = two_outputs(fw)
    slot = f'{OUTPUTS}/usb'
    own = card.files[slot]
    unreadable(fw, card, error, slot)
    for _ in range(3):
        assert owner(card) == '3.5mm'
        output(b'usb')
    assert (owner(card) == 'usb') == aside and card.files[f'{slot}.bad' if aside else slot] == own
    assert card.state().eq3.bands[0].gain == 3  # what played, on it now


@pytest.mark.parametrize('kept', (31, 32))  # EQ_DEVICES (peq.h) less one, and all of them
def test_a_new_bluetooth_device_is_remembered_until_the_slots_are_full(fw, kept):
    macs = [f'00:11:22:33:44:{k:02X}' for k in range(kept)]
    gain = lambda k: k % 6 + 1  # each device's own Low
    files = {f'{OUTPUTS}/{m}': saved(state(fw, EQ_3, gains=(gain(k), 0, 0))) for k, m in enumerate(macs)}
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_PEQ, peq=peak(fw, 6))), **files})
    output = fw.fn('eq_output', None, C.c_char_p)
    output(macs[0].encode())
    output(b'AA:BB:CC:DD:EE:FF')  # a new one: it plays what played, the first's
    assert card.state().mode == EQ_3 and card.state().eq3.bands[0].gain == gain(0)
    output(b'usb')
    slot = f'{OUTPUTS}/AA:BB:CC:DD:EE:FF'
    assert (slot in card.files) == (kept < 32) and owner(card) == 'usb'
    if slot in card.files:  # what it played, filed under it
        assert card.state(slot).mode == EQ_3 and card.state(slot).eq3.bands[0].gain == gain(0)
    assert all(card.state(f'{OUTPUTS}/{m}').eq3.bands[0].gain == gain(k) for k, m in enumerate(macs))  # the others' kept


def test_turning_per_output_off_files_the_eq_and_forgets_the_owner(fw):
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_3, gains=(2, 0, 0)))})
    fw.fn('eq_output', None, C.c_char_p)(b'4.4mm')
    card.files[ACTIVE] = saved(state(fw, EQ_3, gains=(5, 0, 0)))
    fw.fn('eq_output_forget', None)()
    assert card.state(f'{OUTPUTS}/4.4mm').eq3.bands[0].gain == 5 and owner(card) is None
    assert card.state().eq3.bands[0].gain == 5  # what plays stays


def test_an_owner_read_back_after_a_restart_files_the_right_slot(fw):
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_3, gains=(4, 0, 0))), f'{OUTPUTS}/owner': b'Q2OWNER\0' + b'usb'.ljust(20, b'\0')})
    fw.fn('eq_output_forget', None)()
    assert card.state(f'{OUTPUTS}/usb').eq3.bands[0].gain == 4


@pytest.mark.parametrize('data', (b'Q2OWNER\0' + b'u' * 20, b'Q2OWNEX\0' + b'usb'.ljust(20, b'\0'), b'Q2OWNER\0usb'))
def test_a_bad_owner_file_is_no_owner(fw, data):
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_3)), f'{OUTPUTS}/owner': data})
    fw.fn('eq_output_forget', None)()
    assert not [p for p in card.files if p.startswith(OUTPUTS)]


def test_an_unreadable_eq_is_not_filed_over_a_good_slot(fw):
    card = Card(fw, {ACTIVE: b'junk', f'{OUTPUTS}/usb': saved(state(fw, EQ_3, gains=(1, 0, 0)))})
    fw.fn('eq_output', None, C.c_char_p)(b'usb')  # owner usb, its slot loaded over the junk
    card.files[ACTIVE] = b'junk again'
    fw.fn('eq_output', None, C.c_char_p)(b'3.5mm')
    assert card.state(f'{OUTPUTS}/usb').eq3.bands[0].gain == 1


@pytest.mark.parametrize('key, caption', (('3.5mm', 'EQ for 3.5 mm'), ('4.4mm', 'EQ for 4.4 mm'), ('usb', 'EQ for USB'),
                                          ('00:11:22:33:44:55', 'EQ for this Bluetooth device')))
def test_the_page_opens_under_whose_eq_it_is(fw, key, caption):
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_3)), f'{OUTPUTS}/owner': b'Q2OWNER\0' + key.encode().ljust(20, b'\0')})
    p = Page(fw, card, {('Q2POD', 'EQOUTPUT'): '1'}).open()
    assert p.title() == caption and p.e3.caption
    assert p.key(KEY_NEXT) == 1 and p.title() == '' and not p.e3.caption  # the first turn clears it
    p.tab(300)
    assert p.title() == '' and 'EQ per Output On' in p.captions()


def test_without_per_output_the_page_opens_bare(fw):
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_3)), f'{OUTPUTS}/owner': b'Q2OWNER\0' + b'usb'.ljust(20, b'\0')})
    p = Page(fw, card).open()
    assert p.title() == '' and not p.e3.caption


def test_another_output_taking_over_reloads_the_open_page(fw):
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_3, gains=(2, 0, 0))), f'{OUTPUTS}/usb': saved(state(fw, EQ_3, gains=(-4, 0, 0)))})
    p = Page(fw, card, {('Q2POD', 'EQOUTPUT'): '1'})
    fw.fn('eq_output', None, C.c_char_p)(b'3.5mm')
    p.open()
    assert p.e3.gain[0] == 2
    fw.fn('eq_output', None, C.c_char_p)(b'usb')
    assert p.e3.gain[0] == -4 and p.pending('render')
    p.settle()
    assert p.title() == 'EQ for USB'


def test_unapplied_advanced_edits_follow_to_the_new_output(fw):
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_PEQ, peq=peak(fw, 6))), f'{OUTPUTS}/usb': saved(state(fw, EQ_3))})
    p = Page(fw, card)
    fw.fn('eq_output', None, C.c_char_p)(b'3.5mm')
    p.advanced()
    p.click('Reset to defaults', 'Reset all bands? Confirm')
    fw.fn('eq_output', None, C.c_char_p)(b'usb')
    p.settle()
    assert p.ui.draft.bands[0].gain == 0 and p.ui.dirty and p.captions()[0] == 'Apply changes' and p.captions()[2] == 'Enabled Off'


def test_an_output_change_waits_while_a_keyboard_is_up(fw):
    p = adjust(fw)
    card = p.card
    fw.fn('eq_output', None, C.c_char_p)(b'usb')
    assert owner(card) is None and not p.pending('render')


def test_unsaved_gains_wait_for_the_next_pass(fw):
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_3))})
    p = Page(fw, card)
    fw.fn('eq_output', None, C.c_char_p)(b'3.5mm')
    p.open()
    p.e3.gain[0], p.e3.dirty = 3, 1
    card.fail_writes = True
    fw.fn('eq_output', None, C.c_char_p)(b'usb')
    assert owner(card) == '3.5mm' and p.e3.dirty


# A card app's EQ (addon_eq.c): its request in /tmp/q2-<id>.eq, the answer in .eq.done.

EQ_REQ, EQ_DONE = '/tmp/q2-foo.eq', '/tmp/q2-foo.eq.done'


def ask(fw, card, raw):
    """App foo's request, as its poll reads it; its answer, or None."""
    card.files[EQ_REQ] = raw
    fw.fn('addon_eq_poll', None, C.c_int, C.c_char_p)(0, b'foo')
    return card.files.get(EQ_DONE)


def test_a_card_app_s_preset_plays_at_once_and_is_answered_with_what_plays(fw):
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_3, gains=(3, 0, 0)))})
    text = (b'Preamp: -3 dB\nChannel: L\nFilter 1: ON PK Fc 1000 Hz Gain 6 dB Q 1.41\n'
            b'Filter 2: OFF HSC Fc 8000 Hz Gain -2.5 dB Q 0.7\n')
    assert ask(fw, card, b'a1\n' + text) == b'a1 ok\nmode peq\n' + text
    s = card.state()
    assert s.mode == EQ_PEQ and s.peq.count == 2 and s.peq.bands[0].enabled == 2 and s.peq.automatic == 2
    assert s.eq3.bands[0].gain == 3 and fw.calls('stock_eq_trampoline')


def test_a_preset_that_doesn_t_parse_is_answered_with_its_line_and_changes_nothing(fw):
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_3))})
    before = card.files[ACTIVE]
    raw = b'a2\nPreamp: -3 dB\nFilter: ON XX Fc 1000 Hz Gain 6 dB Q 1\n'
    assert ask(fw, card, raw) == b'a2 error line 2: unsupported filter type\n'
    assert card.files[ACTIVE] == before and not fw.calls('stock_eq_trampoline')


def test_off_keeps_the_peq_and_on_plays_it(fw):
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_PEQ, peq=peak(fw, 6)))})
    assert ask(fw, card, b'b1\noff') == b'b1 ok\nmode off\nFilter 1: ON PK Fc 1000 Hz Gain 6 dB Q 1\n'
    assert card.state().mode == EQ_OFF and card.state().peq.bands[0].gain == 6
    assert ask(fw, card, b'b2\non\r\n').startswith(b'b2 ok\nmode peq\n') and card.state().mode == EQ_PEQ


@pytest.mark.parametrize('flag, word', [(1, b'3eq'), (0, b'off')])  # clear: boot left the switch off
def test_get_changes_nothing_and_says_what_plays(fw, flag, word):
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_3, peq=peak(fw, 6)))})
    fw.var('g_equalizer_flag', C.c_ubyte).value = flag
    assert ask(fw, card, b'c1\nget\n') == b'c1 ok\nmode ' + word + b'\nFilter 1: ON PK Fc 1000 Hz Gain 6 dB Q 1\n'
    assert len(fw.calls('fw_rename')) == 1 and not fw.calls('stock_eq_trampoline')  # the answer's alone


def dsp_page(fw, mode=EQ_3, **settings):
    """The EQ files and the word mapped by the player's stereo stage."""
    from test_crossfade import Shared
    from test_headset import BLUETOOTH
    shared = Shared(fw)
    p = page(fw, state(fw, mode, gains=(1, 2, 3)), values={('Q2POD', k): str(v) for k, v in settings.items()})
    fw.mock('fw_rename', lambda src, dst, *_: (shared if C.string_at(dst) == b'/tmp/q2crossfeed' else p.card).rename(src, dst))
    fw.mock('mclGetOutputWay', lambda *_: BLUETOOTH)
    return p, shared


def test_app_dsp_reads_and_sets_the_five_choices_without_touching_eq_or_gain(fw):
    p, shared = dsp_page(fw, STEREOWIDTH=11, CROSSFEED=1)
    before = p.card.files[ACTIVE]
    assert ask(fw, p.card, b'a\ndsp get') == b'a ok\ndsp width=55 smart=off dynamics=off crossfeed=low surround=off\n'
    assert not p.config and not shared.files
    choices = b'width=115 smart=on dynamics=low crossfeed=medium surround=on'
    assert ask(fw, p.card, b'b\ndsp set ' + choices + b'\r\n') == b'b ok\ndsp ' + choices + b'\n'
    assert p.config == [('Q2POD', k, v) for k, v in [('CROSSFEED', 2), ('DSEXROOM', 3), ('SURROUND', 1),
                                                       ('STEREOWIDTH', 17), ('DSEFDSP', 80), ('WIDTHMODE', 1)]]
    assert shared['/tmp/q2crossfeed'] == (1 << 14) | (3 << 11) | (1 << 9) | 256 | (18 << 3) | 4
    assert ask(fw, p.card, b'c\ndsp set ' + choices) == b'c ok\ndsp ' + choices + b'\n'
    assert ask(fw, p.card, b'd\ndsp get\n') == b'd ok\ndsp ' + choices + b'\n'
    assert len(p.config) == 6 and not fw.calls('mclSetGainMode') and not fw.calls('stock_eq_trampoline')
    assert p.card.files[ACTIVE] == before and ask(fw, p.card, b'e\nget').startswith(b'e ok\nmode 3eq\n')


def test_app_dsp_can_request_and_read_both_auto_modes(fw):
    p, shared = dsp_page(fw, SURROUND=1, STEREOWIDTH=10, WIDTHMODE=1)
    assert ask(fw, p.card, b'initial\ndsp get').startswith(b'initial ok\ndsp width=150 smart=on dynamics=low ')
    answer = b'dsp width=150 smart=auto dynamics=auto crossfeed=off surround=on\n'
    assert ask(fw, p.card, b'a\ndsp set smart=auto dynamics=auto surround=on') == b'a ok\n' + answer
    assert shared['/tmp/q2crossfeed'] == (1 << 14) | (4 << 11) | (3 << 9) | 256 | (31 << 3) | 4
    assert ask(fw, p.card, b'b\ndsp get') == b'b ok\n' + answer


def test_app_dsp_auto_keeps_the_manual_percentage(fw):
    p, shared = dsp_page(fw, STEREOWIDTH=0)
    assert ask(fw, p.card, b'a\ndsp set smart=auto').startswith(b'a ok\ndsp width=50 smart=auto ')
    assert shared['/tmp/q2crossfeed'] == 256 | (31 << 3)
    assert ask(fw, p.card, b'b\ndsp set smart=on').startswith(b'b ok\ndsp width=50 smart=on ')
    assert shared['/tmp/q2crossfeed'] == 1 << 3
    assert p.config == [('Q2POD', 'WIDTHMODE', 2), ('Q2POD', 'WIDTHMODE', 1)]


def test_app_dsp_width_uses_percent_for_both_sets_of_saved_ids(fw):
    p, shared = dsp_page(fw, EQ_OFF, WIDTHMODE=1)
    for i, percent in enumerate([*range(50, 151, 10), *range(55, 150, 10)]):
        assert ask(fw, p.card, f'w{i}\ndsp set width={percent}'.encode()) == (
            f'w{i} ok\ndsp width={percent} smart=on dynamics=off crossfeed=off surround=off\n'.encode())
        assert p.config[-1] == ('Q2POD', 'STEREOWIDTH', i)
        assert shared['/tmp/q2crossfeed'] == (0 if i == 5 else (i + 1) << 3) | (256 if percent > 100 else 0)
    assert p.card.state().mode == EQ_OFF and fw.calls('stock_eq_trampoline')


@pytest.mark.parametrize('level, expected', [('off', 0), ('low', 1)])
def test_leaving_a_room_applies_dynamics_to_the_destination(fw, level, expected):
    p, shared = dsp_page(fw, SURROUND=1, DYNAMICS=2)
    reply = ask(fw, p.card, f'a\ndsp set crossfeed=high dynamics={level} smart=auto'.encode())
    assert reply == f'a ok\ndsp width=115 smart=auto dynamics={level} crossfeed=high surround=paused\n'.encode()
    assert shared['/tmp/q2crossfeed'] == (expected << 9) | 256 | (31 << 3) | 3
    assert ('Q2POD', 'DYNAMICS', expected) in p.config


def test_app_dsp_headphone_settings_keep_the_paused_effect_across_an_output_change(fw):
    from test_headset import USB
    p, shared = dsp_page(fw, SURROUND=1, DYNAMICS=2, DSEXROOM=0)
    answer = b'dsp width=115 smart=on dynamics=high crossfeed=high surround=paused\n'
    assert ask(fw, p.card, b'a\ndsp set crossfeed=high') == b'a ok\n' + answer
    assert shared['/tmp/q2crossfeed'] == (2 << 9) | 256 | (18 << 3) | 3
    assert ask(fw, p.card, b'b\ndsp set crossfeed=off').endswith(b'crossfeed=off surround=on\n')
    assert shared['/tmp/q2crossfeed'] == (1 << 14) | (4 << 11) | (1 << 9) | 256 | (18 << 3) | 4
    fw.mock('mclGetOutputWay', lambda *_: USB)
    assert ask(fw, p.card, b'c\ndsp set ' + answer[4:]) == b'c ok\n' + answer
    assert shared['/tmp/q2crossfeed'] == (2 << 9) | 256 | (18 << 3)
    assert ask(fw, p.card, b'd\ndsp set surround=on').endswith(b'crossfeed=high surround=on\n')
    assert ask(fw, p.card, b'e\ndsp set surround=paused').endswith(b'crossfeed=high surround=paused\n')  # the level saved
    assert ask(fw, p.card, b'f\ndsp set surround=off').endswith(b'crossfeed=high surround=off\n')


@pytest.mark.parametrize('body', [
    b'get width=105', b'set', b'set ', b'set smart=on smart=off', b'set width=55 width=55',
    b'set smart=on gain=high', b'set width=105 volume=5', b'set dynamics=medium', b'set crossfeed=1',
    b'set smart=yes', b'set gain=105', b'set smart=on foo=125', b'set surround=paused', b'set surround=paused crossfeed=off', b'set surround=',
    b'set width=45', b'set width=151', b'set width=155', b'set width=101', b'set width=-55', b'set width=+55', b'set width=055', b'set width=105%',
    b'set width=4294967401', b'set width=105\0more', b'set smart=on\noff', b'set smart=on\n\n',
])
def test_invalid_app_dsp_changes_nothing(fw, body):
    p, shared = dsp_page(fw)
    before = p.card.files[ACTIVE]
    assert ask(fw, p.card, b'x\ndsp ' + body) == b'x error Invalid DSP request\n'
    assert not p.config and not shared.files and p.card.files[ACTIVE] == before
    assert not fw.calls('mclSetGainMode') and not fw.calls('stock_eq_trampoline')


def test_app_dsp_reports_a_partial_save_and_reads_back_what_played(fw):
    p, shared = dsp_page(fw)
    fw.mock('write_int_config', lambda v, s, k, *_: -int(C.string_at(k) == b'WIDTHMODE'))
    assert ask(fw, p.card, b'a\ndsp set smart=on dynamics=high width=110') == b'a error Could not save all DSP settings\n'
    assert ask(fw, p.card, b'b\ndsp get') == b'b ok\ndsp width=110 smart=off dynamics=high crossfeed=off surround=off\n'
    assert shared['/tmp/q2crossfeed'] == (2 << 9) | (7 << 3)


def test_failed_first_auto_save_falls_back_to_the_packed_smart_bit(fw):
    p, shared = dsp_page(fw)
    fw.mock('write_int_config', lambda v, s, k, *_: -int(C.string_at(k) == b'WIDTHMODE'))
    assert ask(fw, p.card, b'a\ndsp set surround=on smart=auto width=150').startswith(b'a error ')
    assert ask(fw, p.card, b'b\ndsp get').startswith(b'b ok\ndsp width=150 smart=on ')
    assert shared['/tmp/q2crossfeed'] & 256
    fw.mock('write_int_config', lambda *_: 0)
    assert ask(fw, p.card, b'c\ndsp set smart=auto').startswith(b'c ok\ndsp width=150 smart=auto ')


def test_a_failed_pause_exit_cannot_resume_the_room_or_overwrite_shared_width(fw):
    p, shared = dsp_page(fw, SURROUND=2, CROSSFEED=2, STEREOWIDTH=6, WIDTHMODE=1)
    change = b'dsp set surround=off crossfeed=off width=150 smart=off'
    fw.mock('write_int_config', lambda v, s, k, *_: -int(C.string_at(k) == b'SURROUND'))
    assert ask(fw, p.card, b'a\n' + change) == b'a error Could not save all DSP settings\n'
    assert ask(fw, p.card, b'b\ndsp get') == b'b ok\ndsp width=110 smart=on dynamics=off crossfeed=medium surround=paused\n'
    assert shared['/tmp/q2crossfeed'] == 256 | (7 << 3) | 2
    fw.mock('write_int_config', lambda *_: 0)
    assert ask(fw, p.card, b'c\n' + change) == b'c ok\ndsp width=150 smart=off dynamics=off crossfeed=off surround=off\n'
    assert shared['/tmp/q2crossfeed'] == 11 << 3


def test_partial_dsp_save_uses_the_width_of_the_room_actually_playing(fw):
    p, shared = dsp_page(fw, SURROUND=1, DSEXROOM=3, STEREOWIDTH=21, WIDTHMODE=1)
    assert ask(fw, p.card, b'a\ndsp get').startswith(b'a ok\ndsp width=130 ')
    fw.mock('write_int_config', lambda v, s, k, *_: -int(C.string_at(k) == b'CROSSFEED'))
    assert ask(fw, p.card, b'b\ndsp set surround=off crossfeed=medium').startswith(b'b error ')
    assert ask(fw, p.card, b'c\ndsp get') == b'c ok\ndsp width=115 smart=on dynamics=off crossfeed=off surround=off\n'
    assert shared['/tmp/q2crossfeed'] == 256 | (18 << 3)


def test_app_dsp_does_not_overwrite_the_open_width_slider(fw):
    from test_misc import xf
    p, shared = dsp_page(fw)
    fw.fn('pod_settings', None)()  # the slider loads Playback's width before the first preview
    xf(fw).page, xf(fw).ctx = p.page, 8  # XFADE_WIDTH
    fw.fn('width_preview', None, C.c_int)(6)
    assert ask(fw, p.card, b'a\ndsp set smart=on width=110') == b'a error The Q2 is editing Stereo Width\n'
    assert ask(fw, p.card, b'aa\ndsp set smart=auto') == b'aa error The Q2 is editing Stereo Width\n'
    assert ask(fw, p.card, b'a1\ndsp set surround=on').startswith(b'a1 error ')
    assert not p.config and shared['/tmp/q2crossfeed'] == 7 << 3
    assert ask(fw, p.card, b'b\ndsp set dynamics=low').startswith(b'b ok\ndsp width=110 smart=off dynamics=low ')
    assert p.config == [('Q2POD', 'DYNAMICS', 1)]
    xf(fw).ctx = 0  # Crossfade's slider: another setting's
    assert ask(fw, p.card, b'c\ndsp set width=125').startswith(b'c ok\ndsp width=125 ')


def test_bias_preview_keeps_auto_and_its_room_while_an_app_changes_dynamics(fw):
    from test_misc import xf
    p, shared = dsp_page(fw, SURROUND=1, DSEXROOM=4, WIDTHMODE=2, STEREOWIDTH=6)
    fw.fn('pod_settings', None)()
    xf(fw).page, xf(fw).ctx = p.page, 8
    fw.fn('width_preview', None, C.c_int)(15)
    before = shared['/tmp/q2crossfeed']
    for edit in (b'smart=off', b'smart=on', b'width=105', b'surround=off'):
        assert ask(fw, p.card, b'a\ndsp set ' + edit).startswith(b'a error ')
    assert not p.config and shared['/tmp/q2crossfeed'] == before
    assert ask(fw, p.card, b'b\ndsp set dynamics=high').startswith(b'b ok\ndsp width=110 smart=auto dynamics=high ')
    assert shared['/tmp/q2crossfeed'] >> 16 == 15
    assert fw.fn('width_save', C.c_int)() and p.config[-1] == ('Q2POD', 'DSESTBIAS', 15)


def test_dynamics_during_a_width_preview_preserves_the_room_default(fw):
    from test_misc import xf
    p, _ = dsp_page(fw, SURROUND=1)  # Studio active, first width save missing
    assert ask(fw, p.card, b'a\ndsp get').startswith(b'a ok\ndsp width=115 ')
    xf(fw).page, xf(fw).ctx = p.page, 8
    fw.fn('width_preview', None, C.c_int)(9)
    assert ask(fw, p.card, b'b\ndsp set dynamics=high').startswith(b'b ok\ndsp width=140 smart=on dynamics=high ')
    assert p.config == [('Q2POD', 'STEREOWIDTH', 21), ('Q2POD', 'DSESTDSP', 122)]
    fw.fn('width_preview', None, C.c_int)(17)  # cancel the preview
    xf(fw).ctx = 0
    assert fw.fn('channel_step', C.c_int, C.c_int)(POD['POD_ROOM'])
    assert ask(fw, p.card, b'c\ndsp get').startswith(b'c ok\ndsp width=130 ')


@pytest.mark.parametrize('settings', [dict(SURROUND=0, STEREOWIDTH=6, WIDTHMODE=1), dict(SURROUND=1, DSESTDSP=48)])
def test_app_edits_the_destination_and_never_saves_a_room_width_preview(fw, settings):
    from test_misc import xf
    p, shared = dsp_page(fw, **settings)
    assert ask(fw, p.card, b'a\ndsp set surround=on smart=off').startswith(b'a ok\ndsp width=110 smart=off dynamics=low ')
    xf(fw).page, xf(fw).ctx = p.page, 8
    fw.fn('width_preview', None, C.c_int)(9)
    assert ask(fw, p.card, b'b\ndsp set dynamics=high').startswith(b'b ok\ndsp width=140 smart=off dynamics=high ')
    assert p.config[-1] == ('Q2POD', 'DSESTDSP', 90)  # saved 110%, not the preview
    assert ask(fw, p.card, b'c\ndsp set crossfeed=low').startswith(b'c error ')
    assert shared['/tmp/q2crossfeed'] == (1 << 14) | (4 << 11) | (2 << 9) | (10 << 3) | 4
    fw.fn('width_preview', None, C.c_int)(6)  # cancel the preview
    xf(fw).ctx = 0
    assert ask(fw, p.card, b'd\ndsp set surround=off').startswith(b'd ok\ndsp width=110 smart=off dynamics=off ')
    assert ask(fw, p.card, b'e\ndsp set surround=on').startswith(b'e ok\ndsp width=110 smart=off dynamics=low ')


def test_a_seq_is_acted_on_once_after_demo_restarts_too(fw):
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_3))})
    assert ask(fw, card, b'd1\noff').startswith(b'd1 ok\nmode off\n')
    card.files[ACTIVE] = saved(state(fw, EQ_3))  # 3EQ on again from the Q2
    calls = len(fw.calls('stock_eq_trampoline'))
    ask(fw, card, b'd1\noff')
    C.memset(C.addressof(fw.var('addon_eq__eq_seen', C.c_uint * 64)), 0, 4 * 64)  # demo restarted, /tmp kept
    ask(fw, card, b'd1\noff')
    assert card.state().mode == EQ_3 and len(fw.calls('stock_eq_trampoline')) == calls
    assert ask(fw, card, b'd2\noff').startswith(b'd2 ok\n') and card.state().mode == EQ_OFF


@pytest.mark.parametrize('raw, answered', [(b'get', False), (b'\nget', False), (b'a b\nget', False),
                                           (b'x' * 24 + b'\nget', False), (b'x' * 23 + b'\nget', True)])
def test_a_first_line_that_isn_t_a_seq_is_never_answered(fw, raw, answered):
    card = Card(fw, {ACTIVE: saved(state(fw))})
    assert (ask(fw, card, raw) is not None) == answered


def eq_text(fw, p):
    out = C.create_string_buffer(4096)
    n = fw.fn('addon_eq__eq_text', C.c_int, C.c_void_p, C.c_void_p, C.c_uint)(r(p), C.addressof(out), 4096)
    return out.raw[:n]


def parsed(fw, text):
    p = Preset()
    assert fw.fn('peq_parse', C.c_int, C.c_char_p, C.c_uint, C.c_void_p, C.c_void_p)(text, len(text), r(p), C.create_string_buffer(16)), text
    return p


@pytest.mark.parametrize('automatic, preamp, balance', [(1, -2.7, 0), (0, 0, 0), (2, -4.5, 0), (2, -1, 2.5), (2, 0.25, -3)])
def test_the_answer_s_text_reads_back_as_the_same_preset(fw, automatic, preamp, balance):
    p = default(fw)
    bands = [Band(2, 0, 1234.5678, -0.1, 0.7071067811865476), Band(3, 1, 105, 6, 0.7), Band(0, 0, 20000, 24, 10),
             Band(1, 2, 8000, -2.5, 1.41), Band(2, 2, 20, -24, 0.1)]  # L, R, an OFF under R, both, L
    p.count, p.bypass, p.automatic, p.preamp, p.balance = len(bands), 0, automatic, preamp, balance
    for i, b in enumerate(bands):
        p.bands[i] = b
    text = eq_text(fw, p)
    back = parsed(fw, text)
    assert [bytes(b) for b in back.bands[:back.count]] == [bytes(b) for b in bands] and back.balance == balance
    assert (back.automatic, b'Preamp' in text) == ((2, True) if automatic == 2 else (1, False))
    assert automatic != 2 or back.preamp == preamp


def test_auto_with_a_balance_reads_back_picked_at_its_48_khz_cut(fw):
    p = peak(fw, 6)
    p.balance = 1.5
    back = parsed(fw, eq_text(fw, p))
    cut = fw.fn('peq_auto', C.c_double, C.c_void_p, C.c_int)(r(p), 48000)
    assert back.automatic == 2 and back.preamp == cut < 0 and back.balance == 1.5


def test_a_card_app_s_preset_replaces_the_open_page_s_unapplied_edits_and_its_switch_keeps_them(fw):
    card = Card(fw, {ACTIVE: saved(state(fw, EQ_PEQ, peq=peak(fw, 6)))})
    p = Page(fw, card).advanced()
    p.click('Reset to defaults', 'Reset all bands? Confirm')
    ask(fw, card, b'e1\nFilter 1: ON PK Fc 500 Hz Gain -3 dB Q 2\n')
    p.settle()
    assert not p.ui.dirty and p.ui.draft.bands[0].frequency == 500 and p.captions()[0] == 'Nothing to apply'
    p.click('Reset to defaults', 'Reset all bands? Confirm')
    ask(fw, card, b'e2\noff')
    p.settle()
    assert p.ui.dirty and p.ui.draft.bands[0].gain == 0 and p.captions()[2] == 'Enabled Off'


def test_a_card_app_s_change_waits_out_an_edit_but_get_doesn_t(fw):
    p = adjust(fw)
    before = p.card.files[ACTIVE]
    assert ask(fw, p.card, b'f1\noff') == b'f1 error The EQ page on the Q2 is editing a value\n'
    assert p.card.files[ACTIVE] == before and not p.pending('render')
    assert ask(fw, p.card, b'f2\nget').startswith(b'f2 ok\nmode peq\n')
