"""settings.c, now_playing.c, navigation.c and library_pages.c, from Display to the Library lists: the Display settings and their pages, Now Playing's
info page, touch and click dispatch, the settings and list rows' layouts, Hold Return's Now Playing, the
queue menu's checks and the Library's album and artist lists."""
import ctypes as C
import mmap
import re
import shlex
import shutil
import sqlite3
import struct
import subprocess
import threading

import pytest

import host
from conftest import NAVIGATION_SOURCE, O, Config, Deques, Files, c_enum, claim, dir_readdir, high_halves, in_fork, libc, pod_value
from test_coverflow import SONGTABLE, cf, png  # stock's songtable, as demo's CREATE TABLE text has it
from test_games import run
from test_language import lang, statfs_free  # noqa: F401 (lang: a fixture)
from test_navigation import clock
from test_addon import card
from test_nav_loop import jpeg
from test_system import Card
from test_netupdate import JOB_CHECK, JOB_INSTALL, Sh

W_PARENT, EVT_CLICK, EVENT_TYPE, EVENT_KEY, EVENT_X = O['W_PARENT'], O['EVT_CLICK'], O['EVENT_TYPE'], O['EVENT_KEY'], O['EVENT_X']
STOP = 11
THEMES = host.tools_theme.builtins()
KEYS = list(host.tools_theme.theme_keys(THEMES))  # the themes' own IPOD keys, st.own[] in this order
MINIMAL, CLASSIC, MODERN = (next(t['index'] for t in THEMES if t['id'] == i) for i in ('minimal', 'classic-light', 'modern'))


def theme_of(index):
    return next(t for t in THEMES if t['index'] == index)


def tables(library):
    """themes.h's enums (GEOM_*, G_*, V_*) by name and its two geometry tables, as this build has them."""
    inc = (library.parent/'themes.h').read_text() + (library.parent/'themes.inc').read_text()
    names = {}
    for body in re.findall(r'enum \{ ([^}]*) \};', inc):
        names |= {n.strip(): i for i, n in enumerate(body.split(','))}
    rows = {}
    for table in ('boot_values', 'geom_vals'):
        body = host.tools_build.need(re.search(table + r'\[\w+\]\[\w+\] = \{(.*)\};', inc), f'No {table}')[1]
        rows[table] = [[int(v) for v in row.split(',')] for row in re.findall(r'\{([-\d, ]+)\}', body)]
    return names, rows


@pytest.fixture(scope='module')
def geometry(library):
    return tables(library)


def writes(fw):
    """write_int_config's (key, value) pairs in order."""
    return [(C.string_at(a[2]).decode(), C.c_int(a[0]).value) for _, a in fw.calls('write_int_config')]


class W:
    """A widget: a zeroed block holding its box and parent, as stock's I()/P() read them."""
    def __init__(self, ui, kind, parent, x=0, y=0, w=0, h=0, name=''):
        self.block = C.create_string_buffer(0x200)
        self.addr = C.addressof(self.block)
        self.kind, self.name, self.parent, self.children = kind, name, parent, []
        self.props, self.visible, self.text = {}, 1, ''
        self.box = (x, y, w, h)
        C.c_void_p.from_address(self.addr + W_PARENT).value = parent.addr if parent else None
        if parent:
            parent.children.append(self)
        ui.at[self.addr] = self

    @property
    def box(self):
        return struct.unpack_from('<4i', self.block, 0)

    @box.setter
    def box(self, value):
        struct.pack_into('<4i', self.block, 0, *(C.c_int(v).value for v in value))

    def find(self, name):
        for c in self.children:
            if c.name == name:
                return c
            found = c.find(name)
            if found:
                return found
        return None

    def labels(self):
        """Every hscroll_label under this one, in order."""
        out = []
        for c in self.children:
            out += ([c] if c.kind == 'hscroll_label' else []) + c.labels()
        return out


class Ui:
    """AWTK's widgets as a tree of W: the constructors, lookups, props, visibility, boxes and texts the C
    calls, and the window manager with its windows in stack order (the top last)."""
    def __init__(self, fw):
        self.fw, self.at, self.strings, self.handlers = fw, {}, {}, []
        self.wm = W(self, 'window_manager', None, 0, 0, 375, 320)
        for kind in ('list_item', 'button', 'image', 'hscroll_label', 'label', 'list_view', 'scroll_view', 'view'):
            if f'{kind}_create' in fw.stubs:
                fw.mock(f'{kind}_create', lambda parent, x, y, w, h, *_, k=kind: self.new(k, parent, x, y, w, h))
        fw.mock('window_manager', lambda *_: self.wm.addr)
        fw.mock('window_manager_get_top_window', lambda *_: self.wm.children[-1].addr if self.wm.children else 0)
        fw.mock('widget_get_type', lambda w, *_: self.cstr(self.at[w].kind))
        fw.mock('widget_count_children', lambda w, *_: len(self.at[w].children) if w else 0)
        fw.mock('widget_get_child', lambda w, i, *_: self.at[w].children[i].addr if w and 0 <= i < len(self.at[w].children) else 0)
        fw.mock('widget_lookup', self.lookup)
        fw.mock('widget_get_prop_str', self.prop_str)
        fw.mock('widget_set_prop_str', lambda w, name, v, *_: self.at[w].props.__setitem__(C.string_at(name).decode(), C.string_at(v)))
        fw.mock('widget_get_prop_int', lambda w, name, d, *_: self.at[w].props.get(C.string_at(name).decode(), C.c_int(d).value) if w else C.c_int(d).value)
        fw.mock('widget_set_prop_int', lambda w, name, v, *_: self.at[w].props.__setitem__(C.string_at(name).decode(), C.c_int(v).value) if w else None)
        fw.mock('widget_get_visible', lambda w, *_: self.at[w].visible if w else 0)
        fw.mock('widget_set_visible', lambda w, v, *_: setattr(self.at[w], 'visible', int(bool(v))) if w else None)
        fw.mock('widget_move_resize', lambda w, x, y, ww, h, *_: setattr(self.at[w], 'box', (x, y, ww, h)))
        fw.mock('widget_resize', lambda w, ww, h, *_: setattr(self.at[w], 'box', self.at[w].box[:2] + (ww, h)))
        fw.mock('widget_set_text_utf8', lambda w, s, *_: setattr(self.at[w], 'text', C.string_at(s).decode()) if w else None)
        fw.mock('widget_set_tr_text', lambda w, s, *_: setattr(self.at[w], 'text', C.string_at(s).decode()) if w else None)
        fw.mock('widget_get_text_utf8', self.get_text)
        fw.mock('widget_set_name', lambda w, s, *_: setattr(self.at[w], 'name', C.string_at(s).decode()) if w else None)
        fw.mock('widget_use_style', lambda w, s, *_: self.at[w].props.__setitem__('style', C.string_at(s).decode()) if w else None)
        fw.mock('image_base_set_image', lambda w, s, *_: self.at[w].props.__setitem__('image', C.string_at(s)) if w else None)
        fw.mock('widget_destroy_children', lambda w, *_: self.at[w].children.clear())
        fw.mock('widget_destroy', lambda w, *_: self.at[w].parent.children.remove(self.at[w]) if w else None)
        fw.mock('widget_on', lambda w, evt, fn, ctx, *_: self.handlers.append((w, evt, fn, ctx)) or len(self.handlers))
        fw.mock('widget_restack', self.restack)
        fw.mock('widget_to_local', self.to_local)

    def new(self, kind, parent, x, y, w, h, name=''):
        return W(self, kind, self.at[parent] if parent else None, x, y, w, h, name).addr

    def add(self, kind, parent=None, box=(0, 0, 0, 0), name='', **props):
        x, y, width, h = box
        w = W(self, kind, parent, x, y, width, h, name)
        w.props.update(props)
        return w

    def window(self, name, box=(0, 0, 375, 320)):
        """A window opened over the others."""
        return self.add('window', self.wm, box, name)

    def cstr(self, s):
        s = s.encode() if isinstance(s, str) else s
        if s not in self.strings:
            self.strings[s] = C.create_string_buffer(s)
        return C.addressof(self.strings[s])

    def lookup(self, w, name, recursive, *_):
        if not w:
            return 0
        name = C.string_at(name).decode()
        if recursive:
            found = self.at[w].find(name)
        else:
            found = next((c for c in self.at[w].children if c.name == name), None)
        return found.addr if found else 0

    def prop_str(self, w, name, default, *_):
        name = C.string_at(name).decode()
        widget = self.at.get(w)
        if widget is None:
            return default
        if name == 'name':
            return self.cstr(widget.name) if widget.name else default
        value = widget.props.get(name)
        if name in ('anim_hint', 'open_anim_hint', 'close_anim_hint') and value is None:
            return 0  # a window's hint never set, whatever the default
        return self.cstr(value) if isinstance(value, (bytes, str)) else default

    def get_text(self, w, out, n, *_):
        s = self.at[w].text.encode()[:n - 1]
        C.memmove(out, s + b'\0', len(s) + 1)
        return 0

    def restack(self, w, i, *_):
        widget = self.at[w]
        siblings = widget.parent.children
        siblings.remove(widget)
        siblings.insert(min(i, len(siblings)), widget)

    def to_local(self, w, xy, *_):
        x = y = 0
        widget = self.at[w]
        while widget and widget is not self.wm:
            x, y = x + widget.box[0], y + widget.box[1]
            widget = widget.parent
        point = (C.c_int * 2).from_address(xy)
        point[0] -= x
        point[1] -= y

    def clicks(self, widget):
        """widget's EVT_CLICK handlers, called as stock would: (ctx, event)."""
        return [lambda e=0, f=fn, c=ctx: C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(f)(c, e)
                for w, evt, fn, ctx in self.handlers if w == widget.addr and evt == EVT_CLICK]

    def click(self, widget):
        (call,) = self.clicks(widget)
        return call()


def row_of(label):
    """A Display row's reading: its title and value (the value label's text, the switch's On or Off, None)."""
    button = label.parent
    value = button.find('_setting_value')
    switch = button.find('_setting_switch')
    if value:
        return label.text, value.text
    if switch:
        return label.text, {b'switch_on': 'On', b'switch_off': 'Off'}[switch.props['image']]
    return label.text, None


def rows(view):
    """view's rows (list_item > button > label) as row_of reads them, in order; stock's own rows are None."""
    out = []
    for item in view.children:
        labels = [l for l in item.labels() if l.name != '_setting_value']
        out.append(row_of(labels[0]) if labels else None)
    return out


def button_of(view, title):
    """The button of view's row titled title (its text up to any ': ')."""
    for item in view.children:
        for label in item.labels():
            if label.name != '_setting_value' and label.text.split(': ')[0] == title:
                return label.parent
    raise KeyError(title)


def event(kind, key=0, x=None, y=None):
    e = C.create_string_buffer(0x40)
    struct.pack_into('<i', e, EVENT_TYPE, kind)
    if x is None:
        struct.pack_into('<i', e, EVENT_KEY, key)
    else:
        struct.pack_into('<ii', e, EVENT_X, x, y)
    return e


# The Display settings.

class Display:
    """Settings' Display page as stock opens it: navigator_to builds the window and its four stock rows, Show
    Navigation Bar last (stock_display_trampoline), and runs ringnav_display, as systemset_display_page_init does; display_open's
    sub-pages open the same way, over it."""
    def __init__(self, fw, ui):
        self.fw, self.ui, self.pages = fw, ui, []
        self.display = fw.fn('ringnav_display', C.c_int, C.c_void_p, C.c_void_p)
        fw.mock('stock_display_trampoline', lambda win, *_: self.stock(win))
        fw.mock('navigator_to', lambda name, *_: self.open(C.string_at(name).decode()))

    def stock(self, win):
        view = self.ui.at[win].find('scroll_view_display')
        for i in range(4):
            self.ui.add('list_item', view).name = f'stock_{i}'
        return 0

    def open(self, name):
        if name != 'systemset/display_page':
            return 0
        win = self.ui.window('display_page')
        nav = self.ui.add('view', win, name='view_navbar')
        self.ui.add('label', nav, name='title')
        self.ui.add('scroll_view', win, (0, 30, 375, 290), 'scroll_view_display')
        self.display(win.addr, None)
        self.pages.append(win)
        return 0

    def view(self):
        return self.pages[-1].find('scroll_view_display')

    def title(self):
        return self.pages[-1].find('view_navbar').children[0].text


def display(fw, ui, **config):
    Config(fw, **config)
    page = Display(fw, ui)
    page.open('systemset/display_page')
    return page


def test_display_adds_smart_awake_night_shift_and_cover_flow_among_stocks_rows(fw):
    ui = Ui(fw)
    page = display(fw, ui)
    view = page.view()
    # stock's first two, then Smart Awake and Night Shift, stock's third, then Cover Flow; its fourth, Show
    # Navigation Bar, is not offered
    assert titles(view) == ['stock_0', 'stock_1', 'Smart Awake', 'Night Shift', 'stock_2', 'Cover Flow']
    # Night Shift and Cover Flow open a page, so they carry the chevron; Smart Awake changes in place
    into = [any(c.props.get('image') == b'list_into' for c in item.children[0].children) for item in view.children if not item.name]
    assert into == [False, True, True]


def titles(view):
    """Each row's title (a stock row's name), its text up to any ': '."""
    return [item.name or item.labels()[0].text.split(': ')[0] for item in view.children]


def test_night_shift_s_row_opens_a_page_of_its_slider_s_row_and_its_auto_s_two_hours(fw):
    ui = Ui(fw)
    page = display(fw, ui)
    ui.click(button_of(page.view(), 'Night Shift'))
    assert len(page.pages) == 2 and page.title() == 'Night Shift'
    assert titles(page.view()) == ['Night Shift', 'Auto From', 'Auto Until']


def appearance(fw, ui, group=None, **config):
    """System → Appearance, optionally followed by one of its groups."""
    Config(fw, **config)
    system = Settings(fw, ui)
    page = Display(fw, ui)
    page.pages.append(system.win)
    ui.click(button_of(system.view, 'Appearance'))
    if group:
        ui.click(button_of(page.view(), group))
        assert page.title() == group
    return page


LIBRARY_SWITCHES = ['Genres', 'Era', 'Favourites', 'Ratings', 'Recently Added', 'Recently Played', 'Most Played',
                    'Hi-Res', 'Long Songs', 'Podcasts', 'Audiobooks', 'Apps', 'Games', 'App Store', 'Upload Scrobbles']
HIDDEN_BY_DEFAULT = ('Favourites', 'Hi-Res', 'Long Songs')


def show_library(fw, ui, lang, **config):
    """Open Show in Library from Library & Folders, even with an empty card."""
    Config(fw, **config)
    lang.en.update(local_genre='Genres', local_fav='Favourites', local_recentadd='Recently Added',
                   local_recentplay='Recently Played', local_hr='Hi-Res')
    page = Display(fw, ui)
    win = ui.window('playset_page')
    view = ui.add('scroll_view', win, name='scroll_view_playset')
    fw.var('settings__playset_sub', C.c_int).value = c_enum('PLAY_MAIN')['PLAY_LIBRARY']
    fw.fn('ringnav_audioset', C.c_int, C.c_void_p, C.c_void_p)(win.addr, None)
    ui.click(button_of(view, 'Show in Library'))
    assert page.title() == 'Show in Library'
    return page.view()


PAYLOAD = {'SETTING_LIGHT': 'LIGHT', 'SETTING_ROUNDED': 'ROUNDED', 'SETTING_HOME': 'HOME',
           'SETTING_SHORTCUT': 'SHORTCUT', 'SETTING_BATTERY': 'BATTERY', 'SETTING_TIMETITLE': 'TIMETITLE',
           'SETTING_NPCENTRED': 'NPCENTRED'}
# st's field for each stored key a theme's preset writes
STATE = {'THEME': 'theme', 'LIGHT': 'light', 'ACCENT': 'accent', 'ROUNDED': 'rounded', 'HOME': 'home', 'SHORTCUT': 'shortcut',
         'BATTERY': 'battery', 'TIMETITLE': 'time_title', 'NPCENTRED': 'np_centred'}


def appearance_titles(t):
    shared = ['Theme', 'Light Mode', 'Accent', 'Rounded Corners', 'Home Screen', 'Status Bar', 'Now Playing',
              'Blur', 'Popup Blur', 'Reduce Motion', 'Show Both Ends']
    return shared + (['Row Art'] if t['id'].startswith('classic') else [])


def stored_key(t, o):
    if o['setting'] == 'SETTING_OWN':
        return o['key']
    if o['setting'] == 'SETTING_NPCENTRED' and t['id'] in ('classic-light', 'classic-modern'):
        return 'CLASSIC_NP'
    return t['accent_key'] if o['setting'] == 'SETTING_ACCENT' else PAYLOAD[o['setting']]


def preset(t, setting):
    return next(o['preset'] for o in t['opts'] if o['setting'] == setting)


def accent_name(t, v):
    """Accent value v's name: the theme's own scheme's label, else the ACCENTS row's."""
    return t['schemes'][v].get('label') or host.tools_theme.ACCENT_NAMES[v].capitalize()


def value_name(setting, v):
    """A payload setting's value v as its row reads it: tools/theme.py's name for it (Light Mode's on: On)."""
    return {s: names for s, names in host.tools_theme.SETTINGS.values()}[setting][v].capitalize()


def preset_writes(t, stored, frm=None):
    """What choosing t saves after THEME, over the stored values (key -> value): each option's preset, in t's order,
    where it changes the value and the value isn't the option's keep (Light Mode's Auto). From a theme that shares t's
    settings (frm), only corners and the presets that differ."""
    out = []
    for o in t['opts']:
        key = stored_key(t, o)
        was = next((f['preset'] for f in frm['opts'] if stored_key(frm, f) == key), None) if frm and frm['accent_key'] == t['accent_key'] else None
        if o['preset'] >= 0 and (key == 'ROUNDED' or was != o['preset']) and stored[key] not in (o['preset'], o['keep']):
            out.append((key, o['preset']))
    return out


def readings(view):
    """view's rows as {title: value}: the value label's or the switch's reading, else the text after ': '."""
    out = {}
    for row in rows(view):
        if row:
            title, _, after = row[0].partition(': ')
            out[title] = row[1] if row[1] is not None else after
    return out


@pytest.mark.parametrize('t', THEMES, ids=lambda t: t['id'])
def test_appearance_and_its_groups_follow_the_active_theme(fw, t):
    ui = Ui(fw)
    page = appearance(fw, ui, THEME=b'%d' % t['index'])
    parent = page.view()
    assert page.title() == 'Appearance' and titles(parent) == appearance_titles(t)
    read = readings(parent)
    assert read['Theme'] == t['name'] and read['Accent'] == accent_name(t, host.tools_theme.accent_default(t))
    assert read['Rounded Corners'] == ('On' if t['index'] == MINIMAL else 'Off')
    assert read['Light Mode'] == read['Reduce Motion'] == read['Show Both Ends'] == 'Off'
    ends = button_of(parent, 'Show Both Ends')
    for value in (1, 0):
        ui.click(ends)
        assert readings(parent)['Show Both Ends'] == ('On' if value else 'Off')
        assert writes(fw)[-1] == ('TITLEENDS', value)
    classic = t['id'].startswith('classic')
    ui.click(button_of(parent, 'Home Screen'))
    assert titles(page.view()) == ['Layout', 'Shortcut', 'Pinned App', 'Show Folder', 'Show Streaming'] + (
        ['Library on Home', 'Row Preview'] if classic else []) + ['Full Cover']
    assert not button_of(page.view(), 'Full Cover').parent.visible
    home = readings(page.view())
    assert (home['Layout'], home['Shortcut'], home['Pinned App']) == ('Split', 'Playlists', 'None')
    for title, key in [('Show Folder', 'HIDEFOLDER'), ('Show Streaming', 'HIDESTREAM')]:
        button = button_of(page.view(), title)
        assert bool(button.find('_setting_value')) == classic
        assert bool(button.find('_setting_switch')) != classic
        assert home[title] == 'On'
        assert clicks_of(fw, ui, page, title, 2) == [('Off', [(key, 1)]), ('On', [(key, 0)])]
    ui.click(button_of(parent, 'Status Bar'))
    assert titles(page.view()) == ['Style', 'Battery', 'Time in Title', 'Show Wordmark'] + (
        ['Show EQ'] if t['index'] in (MINIMAL, MODERN) else []) + ['Show Sample Rate']
    bar = readings(page.view())
    assert (bar['Battery'], bar['Time in Title'], bar['Show Wordmark']) == ('Icon', 'Only on Home', 'Off')
    assert bar['Show Sample Rate'] == 'Off'
    assert clicks_of(fw, ui, page, 'Show Sample Rate', 1) == [('On', [('SAMPLERATE', 1)])]
    ui.click(button_of(parent, 'Now Playing'))
    assert titles(page.view()) == ['Layout', 'Show Status Bar', 'Fade Buttons', 'Coloured Background',
                                   'playset_covermode', 'Animate Now Playing']
    assert readings(page.view())['Animate Now Playing'] == 'On'
    assert clicks_of(fw, ui, page, 'Animate Now Playing', 1) == [('Off', [('NPANIM', 0)])]
    # Every theme-specific option appears once, including an ungrouped one such as Row Art.
    by_title = [title for view in (read, home, bar) for title in view]
    for o in t['opts']:
        if o['setting'] == 'SETTING_OWN':
            assert by_title.count(o['label']) == 1
            assert (read | home | bar)[o['label']] == ('Off' if o['label'] == 'Show Wordmark' else o['names'][o['def']])


@pytest.mark.parametrize('theme', [t['index'] for t in THEMES])
def test_show_in_library_uses_system_switches(fw, lang, theme):
    ui = Ui(fw)
    view = show_library(fw, ui, lang, THEME=b'%d' % theme)
    assert titles(view) == LIBRARY_SWITCHES
    for title in LIBRARY_SWITCHES:
        button = button_of(view, title)
        switch = button.find('_setting_switch')
        initial, toggled = (b'switch_off', b'switch_on') if title in HIDDEN_BY_DEFAULT else (b'switch_on', b'switch_off')
        assert switch and switch.props['image'] == initial
        ui.click(button)
        assert switch.props['image'] == toggled and not button.find('_setting_value')
        ui.click(button)
        assert switch.props['image'] == initial


@pytest.mark.parametrize('title, key', [('Apps', 'HIDEAPPS'), ('Games', 'HIDEGAMES'),
                                        ('App Store', 'HIDESTORE'), ('Hi-Res', 'HIDEHIRES'),
                                        ('Genres', 'HIDEGENRES'), ('Era', 'HIDEERA'),
                                        ('Favourites', 'HIDEFAV'),
                                        ('Ratings', 'HIDERATINGS'), ('Recently Added', 'HIDEADDED'),
                                        ('Recently Played', 'HIDERECENT'), ('Most Played', 'HIDEPLAYED'),
                                        ('Long Songs', 'HIDELONG'), ('Podcasts', 'HIDEPODCASTS'),
                                        ('Audiobooks', 'HIDEAUDIOBOOKS'),
                                        ('Upload Scrobbles', 'HIDESCROBBLES')])
def test_a_library_switch_writes_the_inverse_to_its_existing_key(fw, lang, title, key):
    ui = Ui(fw)
    view = show_library(fw, ui, lang)
    value = int(title not in HIDDEN_BY_DEFAULT)
    ui.click(button_of(view, title))
    assert readings(view)[title] == ('Off' if value else 'On') and writes(fw) == [(key, value)]
    ui.click(button_of(view, title))
    assert writes(fw)[-1] == (key, 1 - value)


def clicks_of(fw, ui, page, title, n):
    """title's row clicked n times: its reading after each and what each click wrote."""
    seen = []
    for _ in range(n):
        before = len(writes(fw))
        ui.click(button_of(page.view(), title))
        label = button_of(page.view(), title).labels()[0]
        seen.append((row_of(label)[1] or label.text.partition(': ')[2], writes(fw)[before:]))
    return seen


# Accent's stored values are its ACCENTS rows, in order: tools/theme.py names them from the same rows
ACCENT_VALUE = {name.capitalize(): i for i, name in enumerate(host.tools_theme.ACCENT_NAMES)}


@pytest.mark.parametrize('look, key, extra', [(b'0', 'MINIMAL_ACCENT', ['Ivory']), (b'1', 'CLASSIC_LIGHT_ACCENT', ['Classic Blue']),
                                             (b'2', 'ACCENT', []), (b'3', 'CLASSIC_LIGHT_ACCENT', ['Classic Blue'])])
def test_accent_picker_marks_the_active_colour_and_updates_the_appearance_row(fw, look, key, extra):
    ui = Ui(fw)
    page = appearance(fw, ui, THEME=look, **{key: b'0'})
    parent = page.view()
    ui.click(button_of(parent, 'Accent'))
    assert page.title() == 'Accent'
    order = ['Custom', 'Graphite', 'Crimson', 'Tidal', 'Champagne', 'Cobalt', 'Tangerine', 'Burgundy', 'Mountain Green'] + extra
    assert picks(page.view()) == [(name, 'select' if name == 'Graphite' else 'unselect') for name in order]
    ui.click(button_of(page.view(), 'Tidal'))
    ui.click(button_of(page.view(), 'Tidal'))
    assert writes(fw) == [(key, ACCENT_VALUE['Tidal'])]
    assert readings(parent)['Accent'] == 'Tidal'
    assert picks(page.view()) == [(name, 'select' if name == 'Tidal' else 'unselect') for name in order]


@pytest.mark.parametrize('look, stored, name', [
    ('1', '9', 'Classic Blue'), ('1', '7', 'Classic Blue'), ('1', '15', 'Classic Blue'), ('1', '12', 'Burgundy'),
    ('0', '7', 'Ivory'), ('0', '9', 'Graphite'), ('2', '9', 'Graphite'), ('2', '13', 'Mountain Green'),
    *((look, value, 'Custom') for look in '012' for value in ('6', '8', '10', '11'))])
def test_a_saved_accent_in_appearance(fw, look, stored, name):
    ui = Ui(fw)
    key = {'0': 'MINIMAL_ACCENT', '1': 'CLASSIC_LIGHT_ACCENT', '2': 'ACCENT'}[look]
    page = appearance(fw, ui, THEME=look.encode(), **{key: stored.encode()})
    label = button_of(page.view(), 'Accent').labels()[0]
    assert (row_of(label)[1] or label.text.partition(': ')[2]) == name


def free(ui, w):
    """w destroyed as widget_destroy_sync does it: its EVT_DESTROY handlers, its children's, then its block zeroed."""
    for h, evt, fn, ctx in ui.handlers:
        if h == w.addr and evt == O['EVT_DESTROY']:
            C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, None)
    for c in w.children:
        free(ui, c)
    C.memset(w.addr, 0, 0x78)


@pytest.mark.parametrize('look', [0, 1])  # Minimal, Classic
@pytest.mark.parametrize('path, label', [
    ('Controls', 'SETTING_KEYTONEHP'), ('Appearance', 'SETTING_THEME'),
    ('Appearance/Light Mode', 'settings__light_row'), ('Appearance/Accent/Custom', 'accent_editor'),
    ('Appearance/Home Screen', 'settings__pinned_label'), ('Appearance/Status Bar', 'SETTING_BATTERY'),
    ('Appearance/Now Playing', 'SETTING_NPCENTRED')])
def test_a_settings_page_that_closed_is_forgotten(fw, st, path, label, look):
    Config(fw, THEME=look)
    ui = Ui(fw)
    system, page = Settings(fw, ui), Display(fw, ui)
    view = system.view
    for name in path.split('/'):
        ui.click(button_of(view, name))
        view = page.view()
    settings = c_enum('SETTING_ACCENT')
    slot = st('setting_label', C.c_void_p, settings[label]) if label in settings else fw.var(label, C.c_void_p)
    win = page.pages[-1]
    assert slot.value
    ui.wm.children.remove(win)
    free(ui, win)
    assert slot.value is None


@pytest.mark.parametrize('row, write', [('Accent', ('CLASSIC_LIGHT_ACCENT', ACCENT_VALUE['Tidal'])),
                                        ('Show Sample Rate', ('SAMPLERATE', 1))])
@in_fork  # a freed label's parent is 0: the Q2's crash (1.9.9, Classic) read address 0 here
def test_a_row_under_a_closed_second_appearance_writes_no_freed_label(fw, row, write):
    ui = Ui(fw)
    page = appearance(fw, ui, THEME=b'1', CLASSIC_LIGHT_ACCENT=b'1')
    if row == 'Accent':
        opener = button_of(page.pages[0].find('scroll_view_sysset'), 'Appearance')
    else:
        opener = button_of(page.view(), 'Status Bar')
        ui.click(opener)
    ui.click(opener)  # a second copy over the first
    first, second = page.pages[-2:]
    ui.wm.children.remove(second)
    free(ui, second)
    ui.click(button_of(first.find('scroll_view_display'), row))
    if row == 'Accent':
        ui.click(button_of(page.view(), 'Tidal'))
    assert writes(fw) == [write]


@in_fork  # Key Tone shows Click With Headphones through slot 9's label: freed, its parent read address 0
def test_key_tone_under_a_closed_second_controls_writes_and_shows_nothing_freed(fw):
    ui = Ui(fw)
    Config(fw)
    settings, page = Settings(fw, ui), Display(fw, ui)
    ui.click(button_of(settings.view, 'Controls'))
    ui.click(button_of(settings.view, 'Controls'))  # a second over the first
    first, second = page.pages
    ui.wm.children.remove(second)
    free(ui, second)
    ui.click(button_of(first.find('scroll_view_display'), 'system_keytone'))
    assert writes(fw) == [('KEYTONE', 1)]


# The Shortcut row's picker: the fixed ones, then the card's apps by name, then its games by name.
FIXED = ['Favourites', 'Shuffle', 'Rated Albums', 'Rated Artists', 'Playlists', 'Artists', 'Albums', 'Games', 'Podcasts', 'Audiobooks', 'Sleep Timer', 'None']


@pytest.mark.parametrize('saved, app, picked', [(None, b'', 'None'), (14, b'', 'Quick Settings'),
                                              (15, b'', 'System Settings'),
                                              (22, b'', 'DSP Panel'), (17, b'', 'EQ Presets'), (18, b'', 'Cycle Crossfeed'),
                                              (19, b'', 'Toggle DSE'), (20, b'', 'Toggle Smart Width'), (21, b'', 'Cycle Dynamics'),
                                              (16, b'', 'Playback Settings'), (7, b'', 'Playlists'),
                                              (11, b'', 'None'), (0, b'snake', 'Snake'), (10, b'', 'None'),
                                              (0, b'../alpha', 'None'), (99, b'', 'None')])
def test_centre_return_shares_shortcut_choices_and_keeps_its_own_selection(fw, saved, app, picked):
    ui = Ui(fw)
    card(fw, alpha=b'name=alpha\nrow=library\n', snake=b'name=Snake\ngame=1\n', hidden=b'name=Secret\nhidden=1\n')
    Config(fw, SHORTCUT=2, CENTRERETURN_APP=app, **({} if saved is None else {'CENTRERETURN': saved}))
    settings, page = Settings(fw, ui), Display(fw, ui)
    ui.click(button_of(settings.view, 'Controls'))
    ui.click(button_of(page.view(), 'Shortcut Gesture'))
    names = ['Quick Settings', 'System Settings', 'Playback Settings', 'DSP Panel', 'EQ Presets', 'Cycle Crossfeed',
             'Toggle DSE', 'Toggle Smart Width', 'Cycle Dynamics'] + FIXED + ['alpha', 'Snake']
    assert page.title() == 'Centre+Return'
    assert picks(page.view()) == [(n, 'select' if n == picked else 'unselect') for n in names]
    assert fw.fn('shortcut', C.c_int)() == 2


@pytest.mark.parametrize('pick, value, app', [('Quick Settings', 14, None), ('System Settings', 15, None),
                                               ('DSP Panel', 22, None), ('EQ Presets', 17, None), ('Cycle Crossfeed', 18, None),
                                               ('Toggle DSE', 19, None), ('Toggle Smart Width', 20, None), ('Cycle Dynamics', 21, None),
                                               ('Playback Settings', 16, None), ('Sleep Timer', 13, None),
                                               ('None', 11, None), ('Snake', 0, b'snake')])
def test_centre_return_saves_the_chosen_destination_or_app_id(fw, pick, value, app):
    ui = Ui(fw)
    card(fw, snake=b'name=Snake\ngame=1\n')
    Config(fw, SHORTCUT=5)
    settings, page = Settings(fw, ui), Display(fw, ui)
    ui.click(button_of(settings.view, 'Controls'))
    ui.click(button_of(page.view(), 'Shortcut Gesture'))
    ui.click(button_of(page.view(), pick))
    assert writes(fw) == [('CENTRERETURN', value)] and fw.calls('navigator_back')
    put = [tuple(C.string_at(a[k]) for k in (1, 2, 3)) for _, a in fw.calls('toolsWriteConfig')]
    assert put == ([(b'Q2POD', b'CENTRERETURN_APP', app)] if app else [])
    assert fw.fn('shortcut', C.c_int)() == 5


def test_centre_return_stays_in_the_picker_if_the_card_app_choice_cannot_be_saved(fw):
    ui = Ui(fw)
    card(fw, alpha=b'name=alpha\n')
    Config(fw)
    settings, page = Settings(fw, ui), Display(fw, ui)
    ui.click(button_of(settings.view, 'Controls'))
    ui.click(button_of(page.view(), 'Shortcut Gesture'))
    fw.mock('toolsWriteConfig', lambda *_: -1)
    ui.click(button_of(page.view(), 'alpha'))
    assert not fw.calls('navigator_back') and not writes(fw)
    assert ('None', 'select') in picks(page.view())


def shortcut_page(fw, ui, row='Shortcut', **config):
    """A card of apps and games, then the Home Screen picker over its row."""
    card(fw, zed=b'name=Zed\n', beats=b'name=Beats\ngame=1\n', alpha=b'name=alpha\nrow=library\n',
         snake=b'name=Snake\ngame=1\nrow=library\n', secret=b'name=Secret\nhidden=1\n')
    page = appearance(fw, ui, 'Home Screen', **config)
    ui.click(button_of(page.view(), row))
    return page


@pytest.mark.parametrize('config, chosen', [({}, 'Playlists'), ({'SHORTCUT': b'11'}, 'None'), ({'SHORTCUT': b'0'}, None),
                                            ({'SHORTCUT': b'0', 'SHORTCUT_APP': b'snake'}, 'Snake')])
def test_the_shortcut_picker_lists_fixed_ones_then_apps_then_games(fw, config, chosen):
    ui = Ui(fw)
    page = shortcut_page(fw, ui, **config)
    assert len(page.pages) == 4 and page.title() == 'Shortcut'
    names = FIXED + ['alpha', 'Zed', 'Beats', 'Snake']  # the hidden one left out
    assert picks(page.view()) == [(n, 'select' if n == chosen else 'unselect') for n in names]


@pytest.mark.parametrize('row, saved, app', [('Albums', 2, None), ('None', 11, None), ('Snake', 0, b'snake'), ('Zed', 0, b'zed')])
def test_a_shortcut_pick_saves_it_and_goes_back(fw, row, saved, app):
    ui = Ui(fw)
    page = shortcut_page(fw, ui)
    back = []
    fw.mock('navigator_back', lambda *_: back.append(1) or 0)
    (item,) = [item for item in page.view().children if item.labels()[0].text == row]
    ui.click(item.children[0])
    assert writes(fw) == [('SHORTCUT', saved)] and back == [1]
    put = [tuple(C.string_at(a[k]) for k in (1, 2, 3)) for _, a in fw.calls('toolsWriteConfig')]
    assert put == ([(b'IPOD', b'SHORTCUT_APP', app)] if app else [])
    assert readings(page.pages[-2].find('scroll_view_display'))['Shortcut'] == row


@pytest.mark.parametrize('row', ['Albums', 'Zed'])
def test_a_shortcut_pick_the_flash_refuses_keeps_the_old_shortcut_and_says_so(fw, row):
    ui = Ui(fw)
    page = shortcut_page(fw, ui)
    back, said = [], []
    fw.mock('navigator_back', lambda *_: back.append(1) or 0)
    fw.mock('navigator_to_with_context', lambda name, info, *_: said.append(C.string_at(info + 8)))
    fw.mock('write_int_config', lambda *_: -1)
    fw.mock('toolsWriteConfig', lambda *_: -1)
    before = fw.fn('shortcut', C.c_int)()
    (item,) = [item for item in page.view().children if item.labels()[0].text == row]
    ui.click(item.children[0])
    assert fw.fn('shortcut', C.c_int)() == before and back == [] and said == [b'Could not save setting']


@pytest.mark.parametrize('pin, chosen', [(b'', 'None'), (b'../alpha', 'None'), (b'alpha', 'alpha'), (b'snake', 'Snake'),
                                         (b'@apps', 'All Apps'), (b'@games', 'Games'), (b'@store', 'App Store'), (b'@other', 'None')])
def test_pinned_app_offers_lists_and_store_then_individual_apps_and_games_and_keeps_the_other_pick(fw, pin, chosen):
    ui = Ui(fw)
    page = shortcut_page(fw, ui, 'Pinned App', SHORTCUT=b'0', SHORTCUT_APP=b'zed', PINNED_APP=pin)
    assert page.title() == 'Pinned App'
    names = ['All Apps', 'Games', 'App Store', 'None', 'alpha', 'Zed', 'Beats', 'Snake']
    assert picks(page.view()) == [(n, 'select' if n == chosen else 'unselect') for n in names]
    parent = page.pages[-2].find('scroll_view_display')
    assert readings(parent)['Pinned App'] == chosen
    row, saved = ('None', b'') if pin == b'snake' else ('Zed', b'zed')
    ui.click(button_of(page.view(), row))
    assert readings(parent)['Pinned App'] == row and readings(parent)['Shortcut'] == 'Zed'
    assert not writes(fw) and fw.calls('navigator_back')
    assert [tuple(C.string_at(a[k]) for k in (1, 2, 3)) for _, a in fw.calls('toolsWriteConfig')] == [
        (b'IPOD', b'PINNED_APP', saved)]


def test_a_pin_that_cannot_be_saved_leaves_the_picker_and_the_previous_pin_in_place(fw):
    ui = Ui(fw)
    page = shortcut_page(fw, ui, 'Pinned App', PINNED_APP=b'@apps')
    fw.mock('toolsWriteConfig', lambda *_: -1)
    ui.click(button_of(page.view(), 'App Store'))
    assert not fw.calls('navigator_back') and picks(page.view())[0] == ('All Apps', 'select')
    assert fw.fn('pinned_shown', C.c_int)() and fw.fn('pinned_target', C.c_int)() == 1



# One slot holds a picture, or an MP4 and its first frame. The marker names the active slot.
BOOT_PICK, CLIP_DIR = host.tools_build.BOOT_PICK, '/mnt/mmc/bootanimations'


def atom(kind, *parts, wide=False):
    """An MP4 box, its size in 64 bits when wide."""
    body = b''.join(parts)
    return (struct.pack('>I4sQ', 1, kind, len(body) + 16) if wide else struct.pack('>I4s', len(body) + 8, kind)) + body


def track(kind=b'vide', size=(376, 320), codec=b'avc1', profile=66, scale=25, times=((125, 1),), v1=False, entries=1, edits=()):
    """A track: its media header (version 1's times in 64 bits), handler, sample description and times (frames, units each)."""
    mdhd = struct.pack('>IQQIQI', 1 << 24, 0, 0, scale, 0, 0) if v1 else struct.pack('>IIIIII', 0, 0, 0, scale, 0, 0)
    entry = atom(codec, bytes(24), struct.pack('>HH', *size), bytes(50), atom(b'avcC', bytes([1, profile, 0, 30])))
    stbl = atom(b'stbl', atom(b'stsd', struct.pack('>II', 0, entries), entry),
                atom(b'stts', struct.pack('>II', 0, len(times)), *(struct.pack('>II', *t) for t in times)))
    edit = atom(b'edts', atom(b'elst', struct.pack('>II', v1 << 24, len(edits)),
                              *(struct.pack('>QqI' if v1 else '>IiI', duration, start, 1 << 16) for duration, start in edits))) if edits else b''
    return atom(b'trak', atom(b'tkhd', bytes(84)), edit, atom(b'mdia', atom(b'mdhd', mdhd), atom(b'hdlr', bytes(8), kind, bytes(13)),
                                                     atom(b'minf', atom(b'vmhd', bytes(12)), stbl)))


def clip(*tracks, last=False, wide=False, media=2000, more=b'', **video):
    """An MP4 of the tracks, one video track by default, its moov after the media data when last."""
    moov = atom(b'moov', atom(b'mvhd', bytes(12), struct.pack('>I', 1000), bytes(84)), *(tracks or (track(**video),)), more)
    mdat = atom(b'mdat', bytes(media), wide=wide)
    return atom(b'ftyp', b'isom' + bytes(4)) + (mdat + moov if last else moov + mdat)


def clip_fits(fw, data):
    return fw.fn('startup_pick__clip_error', C.c_char_p, C.c_char_p, C.c_uint)(data, len(data)) is None


@pytest.mark.parametrize('data', [
    clip(), clip(last=True), clip(wide=True), clip(profile=77), clip(profile=100), clip(times=((1, 1),)), clip(v1=True),
    clip(scale=90000, times=((125, 3600),)), clip(scale=30000, times=((119, 1251),)), clip(scale=24000, times=((60, 1001), (59, 1001))),
    clip(scale=1000, times=((60, 40), (60, 41))), clip(scale=10, times=((50, 1),)), clip(track(), track(kind=b'tmcd', codec=b'tmcd')),
    clip()[:-2008] + atom(b'free', b'') + clip()[-2008:], clip() + atom(b'free', bytes(9)), clip(edits=((5000, 0),)), clip(edits=((5000, 0),), v1=True),
    clip(edits=((200, -1), (4800, 0)), times=((120, 1),))],
    ids=['25 fps, 5 s', 'moov last', '64-bit mdat', 'Main', 'High', 'one frame', 'version 1 times', '90 kHz', 'just under 24 fps',
         '23.976 fps', 'uneven frames', '10 fps', 'a timecode track', 'a free box', 'a box after the media', 'one edit', '64-bit edit', 'opening gap'])
def test_a_clip_within_the_limits_fits(fw, data):
    """An MP4 of H.264 at 376x320, up to 25 fps and 5 s in all, with no sound: wherever its header is, in either size of box."""
    assert clip_fits(fw, data) == 1


@pytest.mark.parametrize('data', [
    b'', b'GIF89a' + bytes(900), bytes(900), clip(size=(375, 320)), clip(size=(320, 376)), clip(size=(640, 360)), clip(codec=b'hvc1'),
    clip(profile=110), clip(profile=122), clip(profile=244), clip(times=((126, 1),)), clip(times=((100, 1), (26, 1))), clip(times=((124, 1), (1, 2))),
    clip(scale=30, times=((90, 1),)), clip(scale=50, times=((125, 1),)), clip(scale=1, times=((6, 1),)), clip(times=()), clip(times=((0, 1),)),
    clip(scale=0, times=((5, 0),)), clip(times=((5, 0),)), clip(times=((2, 0xffffffff),)), clip(times=((0xffffffff, 1), (2, 1))),
    clip(track(), track(kind=b'soun', codec=b'mp4a')), clip(track(kind=b'soun', codec=b'mp4a')), clip(track(), track()), clip(entries=2),
    clip()[:-1], clip(last=True)[:-1], clip()[:-2008], clip(last=True)[:2040], clip(more=atom(b'mvex')), atom(b'moov') + atom(b'mdat', b'x'),
    clip(media=0), clip(times=((1, 0), (1, 2))), clip(times=((0, 1), (125, 1))),
    clip(edits=((5000, 0), (5000, 0))), clip(edits=((5001, 0),)), clip(edits=((1 << 32, 0),), v1=True), clip(edits=((0, 0),)),
    clip(scale=1000, times=((100, 10), (1, 4000))), clip(edits=((201, -1), (4800, 0)), times=((120, 1),)),
    clip(edits=((5000, 0),), v1=True).replace(b'elst\1', b'elst\2')],
    ids=['empty', 'a GIF', 'zeros', '375 wide', 'on its side', '640x360', 'HEVC', 'High 10', 'High 4:2:2', 'High 4:4:4', '126 frames',
         '126 in two runs', 'over 5 s', '30 fps', '50 fps', '6 s', 'no times', 'no frame', 'no time scale', 'frames of no time',
         'time past 32 bits', 'a count that wraps', 'sound', 'only sound', 'two videos', 'two descriptions', 'media cut short',
         'header cut short', 'no media', 'no header', 'more in fragments', 'an empty header', 'empty media', 'zero delay', 'empty run',
         'repeated edit', 'long edit', '64-bit long edit', 'edit of no time', '100 fps burst', 'gap takes it past 5 s', 'version 2 edit'])
def test_a_clip_past_the_limits_or_broken_does_not_fit(fw, data):
    assert clip_fits(fw, data) == 0


def clip_ending(data, path, n=None):
    """The MP4 data with the box at path (b'moovtrak': moov's trak) last in the file, its payload cut to n bytes."""
    kind, rest, boxes = path[:4], path[4:], {}
    while data:
        size = int.from_bytes(data[:4], 'big')
        boxes[data[4:8]] = data[8:size]
        data = data[size:]
    body = boxes.pop(kind)
    fields = {b'stsd': 8, b'avc1': 78}.get(kind, 0)  # these two hold fields before their boxes
    body = body[:fields] + clip_ending(body[fields:], rest, n) if rest else body[:n]
    return b''.join(atom(*box) for box in boxes.items()) + atom(kind, body)


def test_no_damage_to_a_clips_header_reads_past_the_file(fw):
    """Each header byte set to 0, 1, 0x7f and 0xff in turn, and the file cut at each length, right before an unreadable page:
    the check answers, and never reads past the end."""
    page = 4096
    room = mmap.mmap(-1, 2 * page)
    at = C.addressof(C.c_char.from_buffer(room))
    libc = C.CDLL(None, use_errno=True)
    assert not libc.mprotect(C.c_void_p(at + page), C.c_size_t(page), 0)
    error = fw.fn('startup_pick__clip_error', C.c_char_p, C.c_void_p, C.c_uint)
    data = clip(last=True, media=8)
    ends = atom(b'mdat', b'x') + atom(b'moov', atom(b'trak', atom(b'mdia', atom(b'hdlr', bytes(8), b'vide'), atom(b'mdhd'))))
    def check(b):
        C.memmove(at + page - len(b), bytes(b), len(b))
        return error(at + page - len(b), len(b))
    check(ends)  # a media header with nothing in it, last in the file
    broken, stbl = b'Choose a complete H.264 MP4', b'moovtrakmdiaminfstbl'
    for path, v1, needs, reason in [  # a clip that fits, until its last box holds less than the check needs of it
            (b'moovmvhd', 0, 16, broken), (b'moovtrakmdiamdhd', 0, 16, broken), (b'moovtrakmdiamdhd', 1, 24, broken),
            (b'moovtrakedtselst', 0, 20, broken), (b'moovtrakmdiahdlr', 0, 12, broken), (stbl + b'stsd', 0, 8, broken),
            (stbl + b'stsdavc1', 0, 78, b'Use H.264 video'), (stbl + b'stsdavc1avcC', 0, 2, b'Use 8-bit H.264 video'),
            (stbl + b'stts', 0, 16, broken)]:
        whole = clip(edits=((5000, 0),), v1=v1)
        assert check(clip_ending(whole, path)) is None, path
        assert {check(clip_ending(whole, path, n)) for n in range(needs)} == {reason}, path
    for n in range(len(data)):
        check(data[:n])
        for v in (0, 1, 0x7f, 0xff):
            check(data[:n] + bytes([v]) + data[n + 1:])
    assert not libc.mprotect(C.c_void_p(at + page), C.c_size_t(page), 3)


class Startup:
    """Appearance's Startup Screen over a card of clips and pictures and /mnt/data, as Files: opendir lists names in CLIP_DIR, fork
    answers pid (-1 by default), waitpid a pid once ended holds its status (below 0, the errno it fails with),
    timer_add keeps the poll (poll() runs it), time_now_ms is now, and the toasts and Returns are kept."""
    def __init__(self, fw, names, files=None, free=64 << 20):
        disk = Files(fw, files)
        self.fw, self.names, self.disk, self.files = fw, names, disk, disk.files
        self.pid, self.ended, self.timer, self.now, self.toasts, self.back = -1, {}, None, 0, [], 0
        self.ents, self.listing = [], []
        fw.mock('fw_access', disk.access)
        fw.mock('fw_opendir', lambda path, *_: (self.listing.__setitem__(slice(None), list(self.names)), 0x55)[1]
                if C.string_at(path).decode() == CLIP_DIR else 0)
        fw.mock('fw_readdir', self.readdir)
        fw.mock('fw_fork', lambda *_: self.pid)
        fw.mock('fw_waitpid', self.wait)
        fw.mock('timer_add', lambda fn, ctx, ms, *_: setattr(self, 'timer', fn) or 7)
        fw.mock('time_now_ms', lambda *_: self.now)
        fw.mock('navigator_to_with_context', lambda path, info, *_: self.toasts.append(C.string_at(info + 8).decode()))
        fw.mock('navigator_back', lambda *_: setattr(self, 'back', self.back + 1))
        fw.mock('chapter_kill', lambda pid, sig, *_: self.ended.setdefault(pid, sig) and 0)
        statfs_free(fw, free)
        fw.var('g_backlight_status', C.c_ubyte).value = 1  # the screen is on: usable() lets the end's toast show

    def readdir(self, d, *_):
        if not self.listing:
            return 0
        ent = C.create_string_buffer(268)  # host.py's struct dirent: d_name at 11
        name = self.listing.pop(0).encode()
        ent[10] = b'\x04' if name.endswith(b'/') else b'\x08'  # DT_DIR or DT_REG
        name = name.rstrip(b'/')
        C.memmove(C.addressof(ent) + 11, name, len(name))
        self.ents.append(ent)
        return C.addressof(ent)

    def wait(self, pid, status, *_):
        if pid not in self.ended:
            return 0
        if self.ended[pid] < 0:
            self.disk.errno()[0] = -self.ended[pid]
            return -1
        C.c_int.from_address(status).value = self.ended[pid]
        return pid

    def page(self, ui):
        page = appearance(self.fw, ui)
        ui.click(button_of(page.view(), 'Startup Screen'))
        return page

    def pick(self, ui, page, row):
        (item,) = [item for item in page.view().children if item.labels()[0].text == row]
        ui.click(item.children[0])

    def poll(self):
        """The poll's answer: 8 to come again, 0 when it is done."""
        assert self.timer is not None, 'no poll armed'
        return C.CFUNCTYPE(C.c_int, C.c_void_p)(self.timer)(None)


FAILED = 'Could not save startup screen'


def picture(slot):
    return {f'{BOOT_PICK}-{slot}.jpg': jpeg(320, 375)}


def copied(slot):
    return {**picture(slot), f'{BOOT_PICK}-{slot}.mp4': clip()}


@pytest.mark.parametrize('mark, ticked', [(None, 'Default'), (b'a\nwave.mp4', 'wave.mp4'), (b'b\nZed.MP4', 'Zed.MP4'),
                                          (b'b\ngone.mp4', None), (b'c\nwave.mp4', 'Default'), (b'a', 'Default'),
                                          (b'a wave.mp4', 'Default')])
def test_the_startup_picker_lists_default_then_the_cards_clips_by_name(fw, mark, ticked):
    """The slot names a file on the card. A missing pick ticks nothing."""
    start = Startup(fw, ['wave.mp4', 'notes.txt', '.hidden.mp4', 'Zed.MP4', 'alpha.mp4', 'mp4', 'old.gif',
                         'pic.JPEG', 'sky.png', 'folder.mp4/', 'moon.jpg', '.hidden.png'], {BOOT_PICK: mark} if mark else {})
    ui = Ui(fw)
    page = start.page(ui)
    assert len(page.pages) == 3 and page.title() == 'Startup Screen'
    names = ['Default', 'alpha.mp4', 'moon.jpg', 'pic.JPEG', 'sky.png', 'wave.mp4', 'Zed.MP4']
    assert picks(page.view()) == [(n, 'select' if n == ticked else 'unselect') for n in names]


@pytest.mark.parametrize('before', [picture('a'), copied('a')], ids=['picture', 'clip'])
def test_a_pick_copies_the_clip_then_names_it(fw, before):
    """The previous animation stays in place until the new clip has been written and synced."""
    start = Startup(fw, ['wave.mp4'], {f'{CLIP_DIR}/wave.mp4': clip(), BOOT_PICK: b'a\nold.jpg', **before})
    ui = Ui(fw)
    page = start.page(ui)
    start.pid = 100
    start.pick(ui, page, 'wave.mp4')
    assert start.back == 1 and not start.toasts
    start.files.update(copied('b'))
    assert start.poll() == 8 and start.files[BOOT_PICK] == b'a\nold.jpg'
    start.ended[100] = -4  # EINTR: a signal cut the wait short, which says nothing about the child
    assert start.poll() == 8 and start.files[BOOT_PICK] == b'a\nold.jpg' and not start.toasts
    assert before.keys() <= start.files.keys()
    assert len(fw.calls('fw_fork')) == 1
    start.ended[100] = 0
    assert start.poll() == 0
    assert start.files[BOOT_PICK] == b'b\nwave.mp4' and BOOT_PICK + '.tmp' not in start.files
    assert not any(p.startswith(f'{BOOT_PICK}-a.') for p in start.files) and f'{BOOT_PICK}-b.mp4' in start.files
    assert start.toasts == ['Startup screen saved']


@pytest.mark.parametrize('fail', [None, 'open', 'short write', 'fsync', 'close'])
@in_fork
def test_the_child_saves_only_the_bytes_that_passed_the_check(fw, fail):
    path, data = f'{CLIP_DIR}/wave.mp4', clip()
    start = Startup(fw, ['wave.mp4'], {path: data})
    ui = Ui(fw)
    page = start.page(ui)
    calls: list = []
    fw.mock('fw_fork', lambda *_: start.files.update({path: b'changed'}) or 0)
    def open_file(p, flags, *_):
        name = C.string_at(p).decode()
        if name == '/proc/self/oom_score_adj':
            return -1
        calls.append((name, flags))
        if name.endswith('.jpg'):  # the picture, ffmpeg's stdout: what follows is ffmpeg's start (test_media_user.py)
            fw.mock('fw_close', lambda *_: 0)
        return -1 if fail == 'open' else 7
    fw.mock('fw_open', open_file)
    fw.mock('fw_write', lambda fd, b, n, *_: calls.append((fd, C.string_at(b, n))) or n - (fail == 'short write'))
    fw.mock('fw_fsync', lambda fd, *_: calls.append(('sync', fd)) or -int(fail == 'fsync'))
    fw.mock('fw_close', lambda fd, *_: calls.append(('close', fd)) or -int(fail == 'close'))
    expected: list = [(f'{BOOT_PICK}-a.mp4', 0x501)]
    if fail != 'open':
        expected.append((7, data))
        if fail != 'short write':
            expected.append(('sync', 7))
        expected.append(('close', 7))
    # child_exit is noreturn. Check the writes in the child and really exit.
    fw.mock('fw_execl', lambda *args: calls.append('first frame') or -1)
    if not fail:
        expected += [(f'{BOOT_PICK}-a.jpg', 0x501), 'first frame']
    fw.mock('child_exit', lambda code, *_: fw.child_exit(0 if calls == expected and code == (1 if fail else 127) else 1))
    start.pick(ui, page, 'wave.mp4')
    pytest.fail('the save child returned')


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='needs ffmpeg')
def test_the_docs_command_makes_a_clip_the_picker_takes(fw, tmp_path):
    """Run the published command on a longer, wider, faster video with sound."""
    (command,) = re.findall(r'^ffmpeg -i input\.mp4 .*clip\.mp4$', (host.ROOT/'docs/boot.md').read_text(), re.M)
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=752x640:rate=30:duration=7', '-f', 'lavfi', '-i',
                    'sine=duration=7', '-vf', 'drawbox=0:0:32:32:red:fill', '-c:v', 'libx264', '-c:a', 'aac', str(tmp_path/'input.mp4')], check=True)
    subprocess.run([*shlex.split(command), '-v', 'error'], cwd=tmp_path, check=True)
    data = (tmp_path/'clip.mp4').read_bytes()
    assert len(data) <= 1 << 20 and clip_fits(fw, data)


@pytest.mark.parametrize('name, data', [('sky.jpg', jpeg(375, 320)), ('night.JPEG', jpeg(720, 540)), ('day.png', png(480, 270))])
def test_a_still_picture_replaces_a_clip_only_after_the_jpeg_is_ready(fw, name, data):
    before = {BOOT_PICK: b'a\nwave.mp4', **copied('a')}
    start = Startup(fw, [name], {f'{CLIP_DIR}/{name}': data, **before, **copied('b')})
    ui = Ui(fw)
    start.pid = 100
    start.pick(ui, start.page(ui), name)
    assert start.back and before.items() <= start.files.items() and f'{BOOT_PICK}-b.mp4' not in start.files
    start.files.update(picture('b'))
    start.ended[100] = 0
    assert start.poll() == 0 and start.toasts == ['Startup screen saved']
    assert start.files == {f'{CLIP_DIR}/{name}': data, BOOT_PICK: b'b\n' + name.encode(), **picture('b')}


@pytest.mark.parametrize('output', [None, b'', jpeg(320, 375)[:-2], jpeg(375, 320), jpeg(320, 375, marker=0xc2),
                                    jpeg(320, 375)[:-1] + b'\0'])
def test_a_missing_or_bad_first_frame_keeps_the_old_selection(fw, output):
    before = {BOOT_PICK: b'a\nold.jpg', **picture('a')}
    start = Startup(fw, ['wave.mp4'], {f'{CLIP_DIR}/wave.mp4': clip(), **before})
    started(Ui(fw), start)
    start.files[f'{BOOT_PICK}-b.mp4'] = clip()
    if output is not None:
        start.files[f'{BOOT_PICK}-b.jpg'] = output
    start.ended[100] = 0
    assert start.poll() == 0 and start.toasts == [FAILED]
    assert start.files == {f'{CLIP_DIR}/wave.mp4': clip(), **before}


@pytest.mark.parametrize('why', ['no child', 'killed', 'not synced'])
def test_a_whole_first_frame_from_a_failed_job_keeps_the_old_selection(fw, why):
    """The picture looks right, but its child is not there to reap (ECHILD), or was killed at 30 s and still ended well,
    or the picture alone could not be synced: naming it could leave the next boot without one."""
    before = {f'{CLIP_DIR}/wave.mp4': clip(), BOOT_PICK: b'a\nold.jpg', **picture('a')}
    start = Startup(fw, ['wave.mp4'], dict(before))
    started(Ui(fw), start)
    start.files.update(copied('b'))
    if why == 'killed':
        start.now = 30_000
        assert start.poll() == 8 and start.ended == {100: 9}
    elif why == 'not synced':
        fw.mock('fw_fileno', lambda f, *_: f)
        fw.mock('fw_fsync', lambda f, *_: -(start.disk.open[f][0] == f'{BOOT_PICK}-b.jpg'))
    start.ended[100] = -10 if why == 'no child' else 0
    assert start.poll() == 0 and start.toasts == [FAILED]
    assert start.files == before


@pytest.mark.parametrize('status', [None, 1 << 8, 9], ids=['fork failed', 'write failed', 'killed'])
def test_a_failed_job_keeps_the_animation_there_was(fw, status):
    before = {BOOT_PICK: b'a\nold.jpg', **picture('a')}
    start = Startup(fw, ['wave.mp4'], {f'{CLIP_DIR}/wave.mp4': clip(), **before})
    ui = Ui(fw)
    start.pid = -1 if status is None else 100
    start.pick(ui, start.page(ui), 'wave.mp4')
    if status is not None:
        start.files[f'{BOOT_PICK}-b.mp4'] = b'partial'
        start.ended[100] = status
        assert start.poll() == 0
    assert before.items() <= start.files.items()
    assert not any(p.startswith(f'{BOOT_PICK}-b.') for p in start.files)
    assert start.toasts == [FAILED]


def test_a_hung_copy_is_killed_and_given_up(fw):
    """Past SP_WAIT_MS (30 s) the child is killed; still not reaped FF_GRACE_MS (1 s) later it is given up: nothing is
    named and a new pick is taken."""
    start = Startup(fw, ['wave.mp4'], {f'{CLIP_DIR}/wave.mp4': clip()})
    ui = Ui(fw)
    page = start.page(ui)
    start.pid = 100
    start.pick(ui, page, 'wave.mp4')
    kills = []
    fw.mock('chapter_kill', lambda pid, sig, *_: kills.append((pid, sig)))
    start.now = 29_999
    assert start.poll() == 8 and not kills
    start.now = 30_000
    assert start.poll() == 8 and kills == [(100, 9)]
    start.now = 30_999
    assert start.poll() == 8
    start.now = 31_000
    assert start.poll() == 0 and BOOT_PICK not in start.files
    assert start.toasts == [FAILED]
    start.pid = 102
    page = start.page(ui)
    start.pick(ui, page, 'wave.mp4')
    assert start.back == 2 and len(fw.calls('fw_fork')) == 2


def test_a_failed_marker_write_is_not_saved(fw):
    """The copy is whole and sync is done, but BOOT_PICK can't be written: the old animation stays, and the toast is
    the failure's."""
    start = Startup(fw, ['wave.mp4'], {f'{CLIP_DIR}/wave.mp4': clip(), BOOT_PICK: b'a\nold.jpg', **copied('a')})
    fw.mock('fw_rename', lambda *_: -1)
    ui = Ui(fw)
    start.pid = 100
    start.pick(ui, start.page(ui), 'wave.mp4')
    start.files.update(copied('b'))
    start.ended[100] = 0
    assert start.poll() == 0
    assert start.toasts == [FAILED] and start.files[BOOT_PICK] == b'a\nold.jpg'
    assert not any(p.startswith(f'{BOOT_PICK}-b.') for p in start.files)


def started(ui, start):
    """A pick of wave.mp4 under way in child 100."""
    start.pid = 100
    start.pick(ui, start.page(ui), 'wave.mp4')


def test_a_failed_timer_ends_the_job_and_kills_its_child(fw):
    """No poll to watch the copy: the child is killed, the job is idle (a next pick is taken, not refused as being
    prepared) and the failure is toasted; the page stays."""
    start = Startup(fw, ['wave.mp4'], {f'{CLIP_DIR}/wave.mp4': clip(), BOOT_PICK: b'a\nold.jpg'})
    fw.mock('timer_add', lambda *_: 0)
    ui = Ui(fw)
    started(ui, start)
    assert start.ended == {100: 9} and start.toasts == ['Could not save startup screen'] and not start.back
    assert start.files[BOOT_PICK] == b'a\nold.jpg'
    start.toasts.clear()
    start.pid = 102
    start.pick(ui, start.page(ui), 'wave.mp4')
    assert start.toasts == ['Could not save startup screen'] and len(fw.calls('fw_fork')) == 2  # not "Preparing"


@pytest.mark.parametrize('why', ['toast', 'touch', 'screen off', 'shut down?', 'updatemusic_dialog', 'usbmode_page'])
def test_the_end_of_the_job_toasts_only_where_a_toast_is_safe(fw, st, why):
    """As durations_poll: not over a toast, a touch, a screen that is off, the power-off prompt, the Update Library dialog or USB mode. The
    job still ends (the animation is named and a next pick is taken); the toast is dropped, not kept for later."""
    start = Startup(fw, ['wave.mp4'], {f'{CLIP_DIR}/wave.mp4': clip()})
    ui = Ui(fw)
    started(ui, start)
    start.files.update(copied('a'))
    if why == 'toast':
        st('toasts').value = 1
    elif why == 'touch':
        fw.mock('window_manager_get_pointer_pressed', lambda *_: 1)
    elif why == 'screen off':
        fw.var('g_backlight_status', C.c_ubyte).value = 0
    elif why == 'shut down?':
        fw.var('g_poweroff_state', C.c_ubyte).value = 1
        name = C.create_string_buffer(b'confirminfo_dialog')
        fw.mock('window_manager_get_top_window', lambda *_: 0x9000)
        fw.mock('widget_get_prop_str', lambda *_: C.addressof(name))
    else:
        fw.mock('navigator_window_is_exist', lambda name, *_: C.string_at(name).decode() == why)
    start.ended[100] = 0
    assert start.poll() == 0
    assert start.files[BOOT_PICK] == b'a\nwave.mp4' and not start.toasts
    assert start.poll() == 0 and not start.toasts  # idle: nothing comes later


def test_usb_mode_ends_the_job_without_a_toast(fw):
    """The card goes to the computer: the child is killed, the half-written slot is emptied, the old animation stays, no
    toast, and the next pick is taken."""
    start = Startup(fw, ['wave.mp4'], {f'{CLIP_DIR}/wave.mp4': clip(), BOOT_PICK: b'a\nold.jpg', **picture('a')})
    ui = Ui(fw)
    started(ui, start)
    start.files[f'{BOOT_PICK}-b.mp4'] = b'partial'
    fw.mock('stock_usbmode_trampoline', lambda *_: 3)
    fw.fn('ringnav_usbmode', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p)(None, None, None, None)
    assert start.ended == {100: 9} and not start.toasts
    assert not any(p.startswith(f'{BOOT_PICK}-b.') for p in start.files)
    assert start.files[BOOT_PICK] == b'a\nold.jpg' and picture('a').items() <= start.files.items()
    assert start.poll() == 0 and not start.toasts
    start.pid = 102
    start.pick(ui, start.page(ui), 'wave.mp4')
    assert not start.toasts and len(fw.calls('fw_fork')) == 2


def test_usb_mode_waits_for_the_killed_child_before_clearing_its_slot(fw):
    """A child that is not yet gone is polled every 20 ms, FF_GRACE_MS / 20 (50) times, then given up; the slot is
    emptied after the waits, not before, and the call returns."""
    start = Startup(fw, ['wave.mp4'], {f'{CLIP_DIR}/wave.mp4': clip()})
    ui = Ui(fw)
    started(ui, start)
    start.files[f'{BOOT_PICK}-a.mp4'] = b'partial'
    seen = []
    fw.mock('fw_waitpid', lambda *_: 0)
    fw.mock('sleep_ms', lambda ms, *_: seen.append((ms, len([p for p in start.files if p.startswith(f'{BOOT_PICK}-a.')]))))
    fw.mock('stock_usbmode_trampoline', lambda *_: 3)
    fw.fn('ringnav_usbmode', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p)(None, None, None, None)
    assert seen == [(20, 1)] * 50 and start.ended == {100: 9}
    assert not any(p.startswith(f'{BOOT_PICK}-a.') for p in start.files)


@pytest.mark.parametrize('errno, asked', [(10, 1), (4, 2)], ids=['ECHILD', 'EINTR'])
def test_usb_mode_waits_on_through_eintr_but_not_for_a_child_that_is_gone(fw, errno, asked):
    """waitpid failing with EINTR says nothing about the killed child, so it is asked again 20 ms on; any other failure
    (ECHILD: none to reap) ends the wait at once. The slot is emptied either way."""
    start = Startup(fw, ['wave.mp4'], {f'{CLIP_DIR}/wave.mp4': clip()})
    started(Ui(fw), start)
    start.files[f'{BOOT_PICK}-a.mp4'] = b'partial'
    waits: list = []
    sleeps: list = []
    def waitpid(pid, *_):
        waits.append(pid)
        if len(waits) > 1:
            return pid  # asked again, it is reaped
        start.disk.errno()[0] = errno
        return -1
    fw.mock('fw_waitpid', waitpid)
    fw.mock('sleep_ms', lambda ms, *_: sleeps.append(ms))
    fw.mock('stock_usbmode_trampoline', lambda *_: 3)
    fw.fn('ringnav_usbmode', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p)(None, None, None, None)
    assert waits == [100] * asked and sleeps == [20] * (asked - 1)
    assert f'{BOOT_PICK}-a.mp4' not in start.files


def test_the_picker_clears_the_slot_no_one_names_when_it_opens(fw):
    start = Startup(fw, ['wave.mp4'], {BOOT_PICK: b'a\nwave.mp4', **copied('a'), **copied('b')})
    start.page(Ui(fw))
    assert start.files == {BOOT_PICK: b'a\nwave.mp4', **copied('a')}
    start = Startup(fw, ['wave.mp4'], {**copied('a'), **picture('b')})
    start.page(Ui(fw))
    assert not start.files


def test_the_picker_leaves_the_slots_alone_while_a_job_runs(fw):
    """The job's own slot is being written: opening the page again does not empty it."""
    start = Startup(fw, ['wave.mp4'], {f'{CLIP_DIR}/wave.mp4': clip()})
    ui = Ui(fw)
    started(ui, start)
    start.files.update(copied('a'))
    start.page(ui)
    assert f'{BOOT_PICK}-a.mp4' in start.files


@pytest.mark.parametrize('name', ['jpg', 'mp4'])
def test_a_failed_cleanup_cannot_leave_an_older_pick_in_front_of_the_new_clip(fw, name):
    before = {BOOT_PICK: b'a\nold.jpg', **picture('a'), f'{BOOT_PICK}-b.{name}': b'left over'}
    start = Startup(fw, ['wave.mp4'], {f'{CLIP_DIR}/wave.mp4': clip(), **before})
    errno = fw.fn('fw___errno_location', C.POINTER(C.c_int))
    def unlink(path, *_):
        errno()[0] = 5 if C.string_at(path).decode() in start.files else 2
        return -1
    fw.mock('fw_unlink', unlink)
    started(Ui(fw), start)
    assert before.items() <= start.files.items()
    assert start.toasts == [FAILED] and not fw.calls('fw_fork')


@pytest.mark.parametrize('lookup_error', [False, True])
def test_an_unreadable_marker_protects_both_slots_on_open_and_pick(fw, lookup_error):
    kept = {**copied('a'), **copied('b')}
    start = Startup(fw, ['wave.mp4'], {f'{CLIP_DIR}/wave.mp4': clip(), BOOT_PICK: b'a\nwave.mp4', **kept})
    files = Files(fw, start.files)
    fw.mock('fw_fread', lambda out, size, count, f, *_: 0 if files.open[f][0] == BOOT_PICK else files.fread(out, size, count, f))
    if lookup_error:
        def access(*_):
            files.errno()[0] = 5  # EIO
            return -1
        fw.mock('fw_access', access)
    ui = Ui(fw)
    page = start.page(ui)
    assert kept.items() <= start.files.items()
    start.pid = 100
    start.pick(ui, page, 'wave.mp4')
    assert start.toasts == [FAILED] and not start.back and not fw.calls('fw_fork')
    assert kept.items() <= start.files.items()


def test_a_33rd_clip_is_not_listed_and_nothing_past_the_name_table_changes(fw):
    """40 clips on the card: Default and 32 rows, and the bytes after the 32-name table (the job's own name) stay 0."""
    start = Startup(fw, [f'g{k:02d}.mp4' for k in range(40)])
    page = start.page(Ui(fw))
    assert len(picks(page.view())) == 33
    assert C.string_at(C.addressof(fw.var('startup_pick__sp', C.c_char * (33 * 96))) + 32 * 96, 96) == bytes(96)


def test_a_name_of_96_bytes_is_not_listed(fw):
    """A name BOOT_PICK's line could not keep (96 bytes with its NUL) is left out; one byte shorter is listed."""
    long, fits = 'x' * 92 + '.mp4', 'y' * 91 + '.mp4'
    start = Startup(fw, [long, fits])
    assert [n for n, _ in picks(start.page(Ui(fw)).view())] == ['Default', fits]


def test_the_target_slot_is_emptied_before_the_room_is_counted(fw):
    """An interrupted save can take up enough space to put the player below 5 MB free."""
    start = Startup(fw, ['wave.mp4'], {f'{CLIP_DIR}/wave.mp4': clip(), **copied('a')})
    left = lambda: sum(len(v) for k, v in start.files.items() if k.startswith(f'{BOOT_PICK}-a.'))
    def statfs(path, out, *_):  # 5 MB free once the frames are gone
        C.c_uint.from_address(out + 4).value, C.c_uint.from_address(out + 28).value = 4096, ((5 << 20) - left()) // 4096
        return 0
    fw.mock('fw_statfs', statfs)
    ui = Ui(fw)
    start.pid = 100
    start.pick(ui, start.page(ui), 'wave.mp4')
    assert not start.toasts and start.back == 1 and left() == 0


@pytest.mark.parametrize('name, data, reason', [
    ('big.mp4', clip(size=(640, 360)), 'Use a 376x320 video'),
    ('big.mp4', clip(times=((126, 1),)), 'This video is over 5 seconds'),
    ('fast.mp4', clip(scale=30), 'This video is over 25 fps'),
    ('sound.mp4', clip(track(), track(kind=b'soun')), 'Remove the audio track'),
    ('other.mp4', clip(codec=b'hvc1'), 'Use H.264 video'),
    ('cut.mp4', clip()[:-1], 'Choose a complete H.264 MP4'),
    ('big.mp4', clip(media=1 << 20), 'This video is over 1 MB'),
    ('big.jpg', jpeg(721, 540), 'This picture is over 720x540'),
    ('bad.jpeg', b'bad', 'Pick a JPEG or PNG'),
    ('big.png', png(720, 541), 'This picture is over 720x540'),
    ('huge.png', bytes((5 << 19) + 1), 'This picture is over 2.5 MB'),
    ('gone.jpg', None, 'Could not read this file'),
    ('gone.mp4', None, 'Could not read this file')], ids=lambda v: 'file' if isinstance(v, bytes) else None)
def test_the_picker_explains_the_problem_before_starting_a_save(fw, name, data, reason):
    start = Startup(fw, [name], {**({f'{CLIP_DIR}/{name}': data} if data else {}), BOOT_PICK: b'a\nold.jpg'})
    ui = Ui(fw)
    start.pick(ui, start.page(ui), name)
    assert start.toasts == [reason] and not start.back
    assert not fw.calls('fw_fork') and start.files[BOOT_PICK] == b'a\nold.jpg'


def test_a_clip_of_exactly_1_mb_is_taken(fw):
    big = clip(media=(1 << 20) - len(clip(media=0)))
    assert len(big) == 1 << 20
    start = Startup(fw, ['big.mp4'], {f'{CLIP_DIR}/big.mp4': big})
    ui = Ui(fw)
    start.pid = 100
    start.pick(ui, start.page(ui), 'big.mp4')
    assert not start.toasts and start.back == 1


@pytest.mark.parametrize('names, shown', [([], False), (['old.gif', 'notes.txt'], False), (['.hidden.jpg'], False),
                                          (['folder.mp4/'], False), (['wave.mp4'], True), (['pic.JPEG'], True),
                                          (['star.jpg'], True), (['sky.PNG'], True)])
def test_startup_screen_without_a_pick_requires_a_visible_picture_or_clip(fw, names, shown):
    Startup(fw, names, {})
    assert ('Startup Screen' in titles(appearance(fw, Ui(fw)).view())) is shown


@pytest.mark.parametrize('folder', [True, False])
@pytest.mark.parametrize('slot', ['a', 'b'])
@pytest.mark.parametrize('name, files', [('sky.jpg', picture), ('wave.mp4', copied)])
def test_default_is_still_available_after_removing_the_startup_file(fw, folder, slot, name, files):
    start = Startup(fw, [], {BOOT_PICK: f'{slot}\n{name}'.encode(), **files(slot)})
    if not folder:
        fw.mock('fw_opendir', lambda *_: 0)
    ui = Ui(fw)
    page = start.page(ui)
    assert picks(page.view()) == [('Default', 'unselect')]
    start.pick(ui, page, 'Default')
    assert start.back and not start.files
    assert 'Startup Screen' not in titles(appearance(fw, Ui(fw)).view())


def test_a_pick_without_room_is_refused(fw):
    start = Startup(fw, ['wave.mp4'], {f'{CLIP_DIR}/wave.mp4': clip()}, free=4 << 20)
    ui = Ui(fw)
    page = start.page(ui)
    start.pick(ui, page, 'wave.mp4')
    assert start.toasts == ['Not enough room for the startup screen'] and not fw.calls('fw_fork') and not start.back


def test_a_pick_while_one_is_prepared_waits_for_it(fw):
    start = Startup(fw, ['wave.mp4'], {f'{CLIP_DIR}/wave.mp4': clip()})
    ui = Ui(fw)
    page = start.page(ui)
    start.pid = 100
    start.pick(ui, page, 'wave.mp4')
    page = start.page(ui)
    start.pick(ui, page, 'Default')
    assert start.toasts == ['Preparing startup screen'] and len(fw.calls('fw_fork')) == 1 and start.back == 1


@pytest.mark.parametrize('stuck', [f'{BOOT_PICK}-a.mp4', f'{BOOT_PICK}-b.jpg'], ids=['slot a', 'slot b'])
def test_default_stays_on_the_picker_if_a_slot_cannot_be_cleared(fw, stuck):
    """After the marker, slot a is cleared, then slot b: a file of either that cannot be removed is told, on the page."""
    before = {BOOT_PICK: b'a\nwave.mp4', **copied('a'), **picture('b')}
    start = Startup(fw, ['wave.mp4'], dict(before))
    def unlink(path, *_):
        name = C.string_at(path).decode()
        if name == stuck:
            start.disk.errno()[0] = 30  # EROFS
            return -1
        start.files.pop(name, None)
        return 0
    fw.mock('fw_unlink', unlink)
    ui = Ui(fw)
    start.pick(ui, start.page(ui), 'Default')
    assert start.toasts == [FAILED] and not start.back
    assert start.files == {stuck: before[stuck]}


def test_default_removes_the_animation_and_goes_back(fw):
    start = Startup(fw, ['wave.mp4'], {BOOT_PICK: b'b\nwave.mp4', **copied('b'), **picture('a')})
    ui = Ui(fw)
    page = start.page(ui)
    start.pick(ui, page, 'Default')
    assert start.files == {} and start.back == 1 and not start.toasts and not fw.calls('fw_fork')


@pytest.mark.parametrize('marker, errno, kept', [(True, 5, True), (True, 30, True), (False, 2, False)],
                         ids=['EIO', 'EROFS', 'none set'])
def test_default_keeps_the_selection_if_the_marker_cannot_be_removed(fw, marker, errno, kept):
    """BOOT_PICK goes before the slot: a failed unlink leaves it and the slot it names as they were, told, on the
    page (the page's opening has already cleared the slot no one names); none set (ENOENT) clears what a cut job
    left."""
    files = {**copied('b'), **picture('a'), **({BOOT_PICK: b'b\nwave.mp4'} if marker else {})}
    start = Startup(fw, ['wave.mp4'], dict(files))
    errno_at = fw.fn('fw___errno_location', C.POINTER(C.c_int))
    def unlink(path, *_):
        name = C.string_at(path).decode()
        if name == BOOT_PICK:
            errno_at().contents.value = errno
            return -1
        start.files.pop(name, None)
        return 0
    fw.mock('fw_unlink', unlink)
    ui = Ui(fw)
    page = start.page(ui)
    start.pick(ui, page, 'Default')
    if kept:
        named = {**copied('b'), BOOT_PICK: b'b\nwave.mp4'}
        assert start.files == named and start.toasts == ['Could not save startup screen'] and start.back == 0
    else:
        assert start.files == {} and not start.toasts and start.back == 1


@pytest.mark.parametrize('t', THEMES, ids=lambda t: t['id'])
def test_home_layout_updates_visible_rows_and_keeps_hidden_choices(fw, t):
    ui = Ui(fw)
    page = appearance(fw, ui, 'Home Screen', THEME=b'%d' % t['index'])
    view = page.view()
    split = [title for title in titles(view) if title != 'Full Cover']
    ui.click(button_of(view, 'Show Folder'))
    for i, (layout, visible) in enumerate([('Full', split[:5]), ('Carousel', split[:2]), ('Split', split)]):
        assert clicks_of(fw, ui, page, 'Layout', 1) == [(layout, [('HOME', (i + 1) % 3)])]
        assert [title for title in titles(view) if button_of(view, title).parent.visible] == visible
    assert readings(view)['Show Folder'] == 'Off' and readings(view)['Show Streaming'] == 'On'
    ui.click(button_of(page.pages[1].find('scroll_view_display'), 'Home Screen'))
    assert readings(page.view()) == readings(view)


def test_classic_battery_takes_only_its_three_styles(fw):
    ui = Ui(fw)
    page = appearance(fw, ui, 'Status Bar', THEME=b'1')
    assert clicks_of(fw, ui, page, 'Battery', 3) == [('Percent', [('BATTERY', 1)]), ('Percent Inside', [('BATTERY', 3)]),
                                                     ('Icon', [('BATTERY', 0)])]


@pytest.mark.parametrize('hour, day', [(12, 1), (22, 0)])
def test_light_modes_auto_applies_from_its_click(fw, st, clock, hour, day):
    ui = Ui(fw)
    page = appearance(fw, ui, LIGHT=b'1')
    clock['hour'] = hour
    st('light_day').value = 1 - day
    ui.click(button_of(page.view(), 'Light Mode'))  # its page
    assert clicks_of(fw, ui, page, 'Light Mode', 1) == [('Auto', [('LIGHT', 2)])]
    assert st('light_day').value == day


def test_light_mode_s_row_opens_a_page_of_its_row_and_its_auto_s_two_times(fw):
    ui = Ui(fw)
    page = appearance(fw, ui, LIGHT=b'1')
    below = page.view()
    ui.click(button_of(below, 'Light Mode'))
    assert len(page.pages) == 3 and page.title() == 'Light Mode' and not writes(fw)
    assert titles(page.view()) == ['Light Mode', 'Auto From', 'Auto Until']
    assert clicks_of(fw, ui, page, 'Light Mode', 2) == [('Auto', [('LIGHT', 2)]), ('Off', [('LIGHT', 0)])]
    label = button_of(below, 'Light Mode').labels()[0]  # Appearance's row follows
    assert (row_of(label)[1] or label.text.partition(': ')[2]) == 'Off'


def repaints(fw):
    """Cached images dropped, and repaints asked."""
    return len(fw.calls('image_manager_unload_all')), len(fw.calls('widget_invalidate_force'))


@pytest.mark.parametrize('theme', [MINIMAL, MODERN, CLASSIC])
def test_corners_drop_the_art_cache_only_where_art_takes_them(fw, theme):
    ui = Ui(fw)
    page = appearance(fw, ui, THEME=b'%d' % theme)
    before = repaints(fw)
    assert clicks_of(fw, ui, page, 'Rounded Corners', 1)[0][1] == [('ROUNDED', int(theme != MINIMAL))]  # Minimal's starts round
    after = repaints(fw)
    # a theme drawing its art square bakes the corners into its thumbnails: those cached images go
    unload = 1 if theme_of(theme)['art_square'] else 0
    assert after[0] - before[0] == unload and after[1] > before[1]  # the screen repaints either way


@pytest.mark.parametrize('theme', [t['index'] for t in THEMES])
def test_now_playing_cycles_without_repainting_the_open_page(fw, theme):
    ui = Ui(fw)
    page = appearance(fw, ui, 'Now Playing', THEME=b'%d' % theme)
    before = repaints(fw)
    key = stored_key(theme_of(theme), {'setting': 'SETTING_NPCENTRED'})
    fade, colour, bar = [button_of(page.view(), name).parent for name in
                         ('Fade Buttons', 'Coloured Background', 'Show Status Bar')]
    assert not fade.visible and not colour.visible and bar.visible
    assert clicks_of(fw, ui, page, 'Layout', 1) == [('Centred', [(key, 1)])]
    assert fade.visible and colour.visible and bar.visible
    assert readings(page.view())['Show Status Bar'] == 'Off'
    assert clicks_of(fw, ui, page, 'Layout', 1) == [('Left', [(key, 0)])]
    assert not fade.visible and not colour.visible and bar.visible
    assert readings(page.view())['Show Status Bar'] == 'On'
    assert repaints(fw) == before


def test_home_clock_and_wordmark_replace_one_another(fw):
    ui = Ui(fw)
    page = appearance(fw, ui, 'Status Bar', TIMETITLE=b'1')
    view = page.view()
    ui.click(button_of(view, 'Time in Title'))
    assert readings(view)['Time in Title'] == 'Only on Home' and readings(view)['Show Wordmark'] == 'Off'
    assert writes(fw) == [('SHOWQ2POD', 0), ('TIMETITLE', 2)]
    ui.click(button_of(view, 'Show Wordmark'))
    assert readings(view)['Time in Title'] == 'Off' and readings(view)['Show Wordmark'] == 'On'
    assert writes(fw)[-2:] == [('TIMETITLE', 0), ('SHOWQ2POD', 1)]
    ui.click(button_of(view, 'Time in Title'))
    assert readings(view)['Time in Title'] == 'On' and writes(fw)[-1] == ('TIMETITLE', 1)


def test_show_wordmark_leaves_a_clock_on_every_page_as_it_is(fw):
    ui = Ui(fw)
    page = appearance(fw, ui, 'Status Bar', TIMETITLE=b'1', SHOWQ2POD=b'0')
    assert clicks_of(fw, ui, page, 'Show Wordmark', 2) == [('On', [('SHOWQ2POD', 1)]), ('Off', [('SHOWQ2POD', 0)])]
    assert readings(page.view())['Time in Title'] == 'On'


def test_accent_repaints_and_drops_the_cached_images(fw):
    ui = Ui(fw)
    page = appearance(fw, ui)
    before = repaints(fw)
    ui.click(button_of(page.view(), 'Accent'))
    ui.click(button_of(page.view(), 'Cobalt'))
    after = repaints(fw)
    assert after[0] == before[0] + 1 and after[1] > before[1]


def test_library_on_home_toggles_without_a_restart(fw, st, geometry):
    names, _ = geometry
    st('geom').value = names['GEOM_CLASSIC_LIGHT']
    ui = Ui(fw)
    page = appearance(fw, ui, 'Home Screen', THEME=b'1')
    assert clicks_of(fw, ui, page, 'Library on Home', 2) == [('Off', [('HOMELIB', 0)]), ('On', [('HOMELIB', 1)])]
    assert not fw.calls('navigator_to_with_context')


@pytest.mark.parametrize('number, stored, style', [(1, {}, 'Theme'), (3, {}, 'Minimal'),
                                                    (3, {'STATUSBAR': 0}, 'Theme'), (1, {'STATUSBAR': 1}, 'Minimal')])
def test_classic_status_bar_defaults_and_saved_styles(fw, number, stored, style):
    page = appearance(fw, Ui(fw), 'Status Bar', THEME=number, **stored)
    assert readings(page.view())['Style'] == style
    assert not writes(fw)


def test_status_bar_steps_its_looks_and_repaints_the_bar_without_a_restart(fw, st, geometry):
    names, _ = geometry
    st('geom').value = names['GEOM_CLASSIC_LIGHT']
    ui = Ui(fw)
    page = appearance(fw, ui, 'Status Bar', THEME=b'1')
    st('pct_digit').value = 9
    before = repaints(fw)
    assert clicks_of(fw, ui, page, 'Style', 4) == [('Minimal', [('STATUSBAR', 1)]), ('Modern', [('STATUSBAR', 2)]),
                                                        ('Classic', [('STATUSBAR', 3)]), ('Theme', [('STATUSBAR', 0)])]
    assert not fw.calls('navigator_to_with_context') and st('pct_digit').value == 0  # the digits, measured again
    after = repaints(fw)
    assert after[0] == before[0] and after[1] == before[1] + 4  # the bar alone, no art dropped


def test_show_sample_rate_shows_as_its_row_is_switched_on(fw):
    from test_bar_rate import Pcm
    ui = Ui(fw)
    page = appearance(fw, ui)
    Pcm(fw)
    bar = ui.add('view').addr
    fw.var('fw_ctx_system_bar', C.c_void_p).value = bar
    ui.click(button_of(page.view(), 'Status Bar'))
    fw.var('fw_log_n', C.c_int).value = 0
    ui.click(button_of(page.view(), 'Show Sample Rate'))
    assert readings(page.view())['Show Sample Rate'] == 'On'
    assert bar in [a[0] for _, a in fw.calls('widget_invalidate_force')]
    assert fw.fn('bar_rate_stale', C.c_int)() == 0  # read then, not a second later


class Prompts:
    """navigator_to_with_context's dialogs: (page, kind, ms, text); answer is what the confirm returns (10 OK). Given
    st, verbs holds each one's second cell's word (confirm_over's), None for OK."""
    def __init__(self, fw, answer=0, st=None):
        self.seen, self.answer, self.st, self.verbs = [], answer, st, []
        fw.mock('navigator_to_with_context', self.show)

    def show(self, name, info, *_):
        kind, ms = struct.unpack('<ii', C.string_at(info, 8))
        self.seen.append((C.string_at(name).decode(), kind, ms, C.string_at(info + 8).decode()))
        if self.st:
            verb = self.st('confirm_verb', C.c_char_p).value
            self.verbs.append(verb and verb.decode())
        return self.answer


@pytest.mark.parametrize('answer', [0, 10])
def test_row_art_needs_a_restart_into_its_other_set(fw, st, geometry, answer):
    names, _ = geometry
    st('geom').value = names['GEOM_CLASSIC_LIGHT']  # Row Art On's set, as booted
    ui = Ui(fw)
    page = appearance(fw, ui, THEME=b'1')
    prompts = Prompts(fw, answer, st)
    label = button_of(page.view(), 'Row Art').labels()[0]
    ui.click(label.parent)
    assert prompts.seen == [('dialog/confirminfo_dialog', 1, 0, 'Restart to apply?')]
    assert prompts.verbs == ['Restart']  # its second cell says what it does
    # the running state keeps the booted set's value either way; confirmed, the config takes Off and the Q2 restarts
    assert row_of(label) == ('Row Art', 'On') and st('own', i=KEYS.index('ROWART')).value == 1
    assert writes(fw) == ([('ROWART', 0)] if answer else [])
    assert len(fw.calls('stock_reboot_trampoline')) == (answer == 10)


def themes_page(ui, page):
    """Appearance's Theme row: the picker over it."""
    ui.click(button_of(page.view(), 'Theme'))
    return page.pages[-1]


def picks(view):
    return [(item.labels()[0].text, item.children[0].children[0].props['image'].decode()) for item in view.children]


def test_the_theme_picker_lists_minimal_modern_classic_classic_modern_marking_the_running_one(fw):
    Card(fw)  # no theme on it
    ui = Ui(fw)
    page = appearance(fw, ui, THEME=b'2')
    themes_page(ui, page)
    assert page.title() == 'Theme'
    assert picks(page.view()) == [('Minimal', 'unselect'), ('Modern', 'select'), ('Classic', 'unselect'), ('Classic Modern', 'unselect')]


def test_compacts_appearance_rows_are_moderns(fw):
    """Compact runs Modern's options: its rows are Modern's, read as Modern's (no set_text), under its own name. But
    Show EQ: its bar holds the title, and that row shows no EQ mark."""
    ui = Ui(fw)
    page = appearance(fw, ui, THEME=b'4')
    assert titles(page.view()) == appearance_titles(theme_of(4)) == appearance_titles(theme_of(MODERN))
    assert readings(page.view())['Theme'] == 'Compact' and not theme_of(4)['set_text']


def test_the_theme_picker_leaves_out_compact_even_running(fw):
    """Compact (THEME 4), a base for card themes, isn't offered (theme_engine.c theme_rows), nor marked when it runs."""
    Card(fw)
    ui = Ui(fw)
    page = appearance(fw, ui, THEME=b'4')
    themes_page(ui, page)
    assert picks(page.view()) == [('Minimal', 'unselect'), ('Modern', 'unselect'), ('Classic', 'unselect'), ('Classic Modern', 'unselect')]


def pick(ui, page, t):
    """The Theme picker's row for theme t, clicked."""
    (item,) = [item for item in page.view().children if item.labels()[0].text == t['name']]
    ui.click(item.children[0])


def test_choosing_a_theme_puts_status_bar_back_on_theme(fw, st):
    ui = Ui(fw)
    page = appearance(fw, ui, STATUSBAR=b'3')
    themes_page(ui, page)
    pick(ui, page, theme_of(MODERN))
    assert ('STATUSBAR', 0) in writes(fw) and st('own', i=KEYS.index('STATUSBAR')).value == 0


def test_picking_modern_applies_its_preset_live(fw, st):
    modern = theme_of(MODERN)
    # Minimal running dark on Full, the clock in the title, its corners already Modern's
    stored = {'LIGHT': 0, 'ACCENT': 0, 'ROUNDED': preset(modern, 'SETTING_ROUNDED'), 'HOME': 1, 'TIMETITLE': 1, 'STATUSBAR': 0,
              'NPCENTRED': 0}
    ui = Ui(fw)
    page = appearance(fw, ui, **{k: b'%d' % v for k, v in stored.items()})
    under = page.view()
    themes_page(ui, page)
    pick(ui, page, modern)
    saved = writes(fw)
    # THEME, then Modern's preset where it changes what is stored: only what differs is saved
    assert saved[0] == ('THEME', MODERN) and saved[1:] == preset_writes(modern, stored) and saved[1:]
    assert 'ROUNDED' not in dict(saved) and ('NPCENTRED', 1) in saved
    # live: the running state is what was saved, and the picker marks Modern
    assert [(k, st(STATE[k]).value) for k, _ in saved] == saved
    assert [name for name, image in picks(page.view()) if image == 'select'] == [modern['name']]
    # Appearance, under the picker, reads the new theme
    read = readings(under)
    assert list(read) == appearance_titles(modern)
    ui.click(button_of(under, 'Status Bar'))
    assert (read['Theme'], read['Light Mode'], read['Accent'], readings(page.view())['Time in Title']) == (
        modern['name'], value_name('SETTING_LIGHT', preset(modern, 'SETTING_LIGHT')),
        accent_name(modern, preset(modern, 'SETTING_ACCENT')), value_name('SETTING_TIMETITLE', preset(modern, 'SETTING_TIMETITLE')))
    assert not fw.calls('navigator_to_with_context')


def remember_looks(fw, **values):
    config = Config(fw, **values)
    fw.mock('toolsWriteConfig', lambda path, section, key, value, *_:
            config.values.__setitem__(C.string_at(key), C.string_at(value)) or 0)
    return config.values


def test_returning_to_a_live_theme_restores_its_layout_and_accent(fw, st):
    ui, page, _ = theme_picker(fw, HOME=1, ROUNDED=0, MINIMAL_ACCENT=3, NPCENTRED=2, LIGHT=2)
    remember_looks(fw)
    pick(ui, page, theme_of(MODERN))
    assert st('home').value == 0
    pick(ui, page, theme_of(MINIMAL))
    assert (st('home').value, st('rounded').value, st('np_centred').value) == (1, 0, 2)
    assert fw.fn('accent', C.c_int)() == 3 and st('light').value == 2


@pytest.mark.parametrize('page_blur, shelf, popup', [(1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 1)])
def test_the_blur_switches_belong_to_the_theme(fw, page_blur, shelf, popup):
    mask = page_blur | shelf << 1 | popup << 2
    ui, page, under = theme_picker(fw, BLUR_0_=mask)
    keys = ('POD_BLUR', 'POD_CF_BLUR', 'POD_POPUP_BLUR')
    saved = remember_looks(fw, BLUR_0_=mask)
    pick(ui, page, theme_of(MODERN))
    assert len(saved[b'LOOK_0_']) == 28  # a rollback still reads the layout
    assert not any(pod_value(fw, key) for key in keys)
    assert readings(under)['Blur'] == 'Off' and not button_of(under, 'Popup Blur').parent.visible
    pick(ui, page, theme_of(MINIMAL))
    assert tuple(pod_value(fw, key) for key in keys) == (page_blur, shelf, popup)
    assert readings(under)['Blur'] == ('Off', 'On')[page_blur]
    if page_blur:
        assert readings(under)['Popup Blur'] == ('Off', 'On')[popup]
    assert not any(k.startswith('BLUR') for k, v in writes(fw))


def test_refused_live_switch_keeps_the_active_themes_blur(fw, st):
    ui, page, under = theme_picker(fw, BLUR_0_=5)
    fw.mock('write_int_config', lambda *_: -1)
    pick(ui, page, theme_of(MODERN))
    assert st('theme').value == MINIMAL and readings(under)['Blur'] == 'On'
    assert pod_value(fw, 'POD_POPUP_BLUR') and writes(fw) == [('THEME', MODERN)]
    assert [name for name, image in picks(page.view()) if image == 'select'] == [theme_of(MINIMAL)['name']]
    assert not fw.fn('theme_setup', C.c_int, C.c_int)(MODERN)


def test_the_saved_row_art_choice_decides_whether_classic_needs_a_restart(fw, st, geometry):
    names, _ = geometry
    theme_picker(fw, THEME=CLASSIC, ROWART=0)
    remember_looks(fw)
    fw.fn('theme_remember', None)()
    st('own', i=KEYS.index('ROWART')).value = 1
    restart = fw.fn('theme_restart', C.c_int, C.c_int)
    st('geom').value = names['GEOM_CLASSIC_LIGHT']
    assert restart(CLASSIC)
    st('geom').value = names['GEOM_CLASSIC_LIGHT_TEXT']
    assert not restart(CLASSIC)


# A look Modern takes: round corners, Full, Now Playing's layout 2, the other fields 0; palette 0, no Custom colour
MODERN_LOOK = b'01010200000000000000' b'00' b'000000'
# an accent Modern doesn't offer, though its schemes have a row for it
NOT_MODERNS_ACCENT = next(v for v in range(len(theme_of(MODERN)['schemes'])) if not theme_of(MODERN)['accents'] >> v & 1)


def test_a_sound_saved_layout_is_recalled_over_the_preset(fw, st):
    ui, page, _ = theme_picker(fw, ROUNDED=1, HOME=1)
    remember_looks(fw, **{f'LOOK_{MODERN}_': MODERN_LOOK})
    pick(ui, page, theme_of(MODERN))
    assert (st('rounded').value, st('home').value, st('np_centred').value) == (1, 1, 2)


@pytest.mark.parametrize('look', [
    b'99' + b'0' * 26,
    MODERN_LOOK[:2] + b'1x' + MODERN_LOOK[4:],                        # Home is no number
    MODERN_LOOK[:6] + b'%02d' % NOT_MODERNS_ACCENT + MODERN_LOOK[8:],  # an accent Modern doesn't offer
    MODERN_LOOK[:20] + b'1x' + MODERN_LOOK[22:],                      # the palette is no number
    MODERN_LOOK[:20] + b'16' + MODERN_LOOK[22:],                      # a palette past the last
    MODERN_LOOK[:27] + b'g',                                          # the colour isn't hex
])
def test_a_bad_saved_layout_falls_back_to_the_preset(fw, st, look):
    ui, page, _ = theme_picker(fw, ROUNDED=1, HOME=1)
    remember_looks(fw, **{f'LOOK_{MODERN}_': look})
    pick(ui, page, theme_of(MODERN))
    assert (st('rounded').value, st('home').value, st('np_centred').value) == (0, 0, 1)


def test_a_look_the_flash_refuses_to_keep_says_so(fw):
    theme_picker(fw)
    toasts = []
    fw.mock('navigator_to_with_context', lambda path, info, *_: toasts.append(C.string_at(info + 8)))
    fw.mock('toolsWriteConfig', lambda *_: -1)
    fw.fn('theme_remember', None)()
    assert toasts == [b'Could not save setting']


def test_picking_the_running_theme_changes_nothing(fw):
    ui = Ui(fw)
    page = appearance(fw, ui)
    themes_page(ui, page)
    pick(ui, page, theme_of(MINIMAL))
    assert writes(fw) == [] and not fw.calls('image_manager_unload_all')


@pytest.mark.parametrize('answer', [0, 10])
def test_picking_classic_asks_to_restart_and_saves_its_preset_alone(fw, st, answer):
    classic = theme_of(CLASSIC)
    # Light Mode on Auto, Home on Carousel, the clock in the title, the themes' own keys at their defaults
    stored = {'LIGHT': 2, 'HOME': 2, 'TIMETITLE': 1, 'ROUNDED': 1, 'CLASSIC_NP': 2} | {k: d for k, (_, d, _) in host.tools_theme.theme_keys(THEMES).items()}
    ui = Ui(fw)
    page = appearance(fw, ui, **{k: b'%d' % v for k, v in stored.items()})
    themes_page(ui, page)
    prompts = Prompts(fw, answer, st)
    pick(ui, page, classic)
    assert [p[3] for p in prompts.seen] == ['Restart to apply?'] and prompts.verbs == ['Restart']
    # confirmed, THEME and what Classic's preset changes are saved; Light Mode's Auto is kept
    saved = writes(fw)
    assert saved == ([('THEME', CLASSIC)] + preset_writes(classic, stored) if answer else [])
    assert 'LIGHT' not in dict(saved) and bool(saved[1:]) == bool(answer)
    # the running state stays Minimal's until the restart
    assert (st('theme').value, st('home').value, st('light').value) == (MINIMAL, 2, 2)
    assert len(fw.calls('stock_reboot_trampoline')) == (answer == 10)


def test_a_theme_left_by_a_restart_keeps_the_same_look_as_one_left_live(fw, st):
    """docs/changelog.md: each theme remembers its accent, rounded corners and layout."""
    ui, page, _ = theme_picker(fw, HOME=1, ROUNDED=0, MINIMAL_ACCENT=3, NPCENTRED=2)
    kept, look = remember_looks(fw), f'LOOK_{MINIMAL}_'.encode()
    pick(ui, page, theme_of(MODERN))
    live = kept[look]
    pick(ui, page, theme_of(MINIMAL))
    del kept[look]
    Prompts(fw, 10, st)
    pick(ui, page, theme_of(CLASSIC))
    assert fw.calls('stock_reboot_trampoline') and kept[look] == live


def test_classic_and_classic_modern_switch_live(fw, st):
    """Classic Modern has Classic's geometry sets, so picking it from Classic asks no restart, and back."""
    cm = next(t for t in THEMES if t['id'] == 'classic-modern')
    restart = fw.fn('theme_restart', C.c_int, C.c_int)
    ui = Ui(fw)
    page = appearance(fw, ui, THEME=b'%d' % CLASSIC, TIMETITLE=b'0')
    for g in range(len(host.tools_theme.geometry_sets(THEMES))):  # Classic's booted set
        st('geom').value = g
        if not restart(CLASSIC):
            break
    assert not restart(cm['index']) and restart(MINIMAL)
    themes_page(ui, page)
    remember_looks(fw)
    prompts = Prompts(fw, 0)
    pick(ui, page, cm)
    assert prompts.seen == [] and writes(fw)[0] == ('THEME', cm['index']) and st('theme').value == cm['index']
    assert st('time_title').value == 2
    st('time_title').value = 1  # the user chooses On in Classic Modern
    pick(ui, page, theme_of(CLASSIC))
    assert prompts.seen == [] and st('time_title').value == 0
    pick(ui, page, cm)
    assert st('time_title').value == 1


@pytest.mark.parametrize('frm, clock', [('Classic', 2), ('Classic Modern', 1)])
def test_classic_and_classic_modern_preset_corners_status_bar_clock_and_layout(fw, st, frm, clock):
    """The first pick sets the status bar, clock, corners and layout, keeping the other shared choices."""
    cm = next(t for t in THEMES if t['id'] == 'classic-modern')
    there, to = (CLASSIC, cm) if frm == 'Classic' else (cm['index'], theme_of(CLASSIC))
    bar = 0 if frm == 'Classic' else 1
    stored = {'THEME': there, 'LIGHT': 0, 'CLASSIC_LIGHT_ACCENT': 2, 'HOMELIB': 0, 'ROWART': 0, 'TIMETITLE': 0, 'STATUSBAR': bar, 'ROUNDED': 1, 'CLASSIC_NP': 1}
    restart = fw.fn('theme_restart', C.c_int, C.c_int)
    ui = Ui(fw)
    page = appearance(fw, ui, **{k: b'%d' % v for k, v in stored.items()})
    for g in range(len(host.tools_theme.geometry_sets(THEMES))):
        st('geom').value = g
        if not restart(there):
            break
    themes_page(ui, page)
    pick(ui, page, to)
    assert writes(fw) == [('THEME', to['index']), ('STATUSBAR', 1 - bar), ('TIMETITLE', clock), ('ROUNDED', 0), ('CLASSIC_NP', 0)]
    assert (st('light').value, st('time_title').value, st('rounded').value) == (0, clock, 0)
    assert st('np_centred').value == 0


def test_a_pair_that_does_not_share_sets_every_preset_that_differs(fw):
    """Modern to Minimal shares nothing: Minimal's presets all apply, Centred Now Playing off among them."""
    minimal = theme_of(MINIMAL)
    stored = {'THEME': theme_of(MODERN)['index'], 'LIGHT': 1, 'MINIMAL_ACCENT': 4, 'ROUNDED': 0, 'HOME': 1, 'TIMETITLE': 0, 'STATUSBAR': 0,
              'NPCENTRED': 1}
    ui = Ui(fw)
    page = appearance(fw, ui, **{k: b'%d' % v for k, v in stored.items()})
    themes_page(ui, page)
    pick(ui, page, minimal)
    saved = writes(fw)
    assert saved == [('THEME', MINIMAL)] + preset_writes(minimal, stored, theme_of(MODERN)) and ('NPCENTRED', 0) in saved


def test_minimal_to_classic_modern_saves_its_bar_and_home_clock_before_restart(fw):
    cm = next(t for t in THEMES if t['id'] == 'classic-modern')
    stored = {'LIGHT': 0, 'HOME': 2, 'TIMETITLE': 0, 'ROUNDED': 1, 'NPCENTRED': 1, 'CLASSIC_NP': 0} | {k: d for k, (_, d, _) in host.tools_theme.theme_keys(THEMES).items()}
    ui = Ui(fw)
    page = appearance(fw, ui, **{k: b'%d' % v for k, v in stored.items()})
    themes_page(ui, page)
    Prompts(fw, 10)
    pick(ui, page, cm)
    saved = writes(fw)
    assert saved == [('THEME', cm['index'])] + preset_writes(cm, stored) and saved[1:]
    assert saved[1:3] == [('STATUSBAR', 1), ('TIMETITLE', 2)]
    assert saved[3:] == [w for w in preset_writes(theme_of(CLASSIC), stored) if w[0] != 'TIMETITLE']


# Installed themes (theme_pick.c): the card's Q2Pod/themes/<id> after the built-ins, by name, then "Theme" while the
# Studio's file applies or is on the card beside a running pick; one row ticked, what this start runs.
THEMES_DIR, STUDIO = '/mnt/mmc/Q2Pod/themes', '/mnt/mmc/Q2Pod/theme.txt'
STUDIO_COPY = '/mnt/data/q2pod-theme'
PICK, TRY = STUDIO_COPY + '.pick', STUDIO_COPY + '.try'
BUILT_INS = ['Minimal', 'Modern', 'Classic', 'Classic Modern']
COMPACT = 4  # a base for installed themes, not offered


def theme_txt(*lines, name=b'Slate', base=b'compact'):
    return b'\n'.join([b'q2theme 1', *([b'name ' + name] if name else []), *([b'base ' + base] if base else []), *lines, b'end']) + b'\n'


STUDIO_THEME = theme_txt(b'accent #c04a8a', name=None, base=None)


class ThemeCard(Card):
    """Card (the card and flash as files) with themes in Q2Pod/themes, and opendir and readdir listing a folder's names as
    its files' paths give them, in the order they were added; room on /mnt/data for a pick; the card mounted."""
    def __init__(self, fw, themes=(), files=None):
        super().__init__(fw, {f'{THEMES_DIR}/{i}/theme.txt': data for i, data in themes} | dict(files or {}) |
                         {'/proc/mounts': b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'})
        self.dirs, self.ents = {}, []
        fw.mock('fw_opendir', self.opendir)
        fw.mock('fw_readdir', self.readdir)
        statfs_free(fw, 64 << 20)

    def opendir(self, path, *_):
        path = C.string_at(path).decode() + '/'
        names = list(dict.fromkeys(p[len(path):].split('/')[0] for p in self.files if p.startswith(path)))
        self.dirs[0x3100 + len(self.dirs)] = names
        return 0x3100 + len(self.dirs) - 1 if names else 0

    readdir = dir_readdir


def theme_picker(fw, **config):
    ui = Ui(fw)
    page = appearance(fw, ui, **{k: v if isinstance(v, bytes) else b'%d' % v for k, v in config.items()})
    under = page.view()
    themes_page(ui, page)
    return ui, page, under


def tap(ui, page, name):
    (item,) = [item for item in page.view().children if item.labels()[0].text == name]
    ui.click(item.children[0])


def ticked(page):
    return [name for name, image in picks(page.view()) if image == 'select']


def config_writes(fw):
    return [(C.string_at(a[2]).decode(), C.string_at(a[3]).decode()) for _, a in fw.calls('toolsWriteConfig')]


@pytest.mark.parametrize('studio', [False, True])
@pytest.mark.parametrize('n', [0, 1, 3])
def test_installed_themes_follow_the_built_ins_in_the_cards_order(fw, n, studio):
    """The Theme row isn't listed for the Studio's file that doesn't apply: there a press would do nothing."""
    names = [b'Slate', b'Ember Glow', b'Birch'][:n]
    ThemeCard(fw, zip(['slate', 'ember', 'birch'], [theme_txt(name=m, base=b) for m, b in zip(names, [b'compact', b'Minimal', b'MODERN'])]),
              {STUDIO: STUDIO_THEME} if studio else {})
    _, page, _ = theme_picker(fw)
    assert picks(page.view()) == ([(t, 'select' if t == 'Minimal' else 'unselect') for t in BUILT_INS] +
                                  [(m.decode(), 'unselect') for m in names])


@pytest.mark.parametrize('new,name', [(theme_txt(name=b'New'), 'New'), (b'broken', 'Slate')])
def test_a_theme_in_both_layouts_gets_one_usable_row(fw, new, name):
    ThemeCard(fw, [('slate', theme_txt())], {'/mnt/mmc/.q2/themes/slate/theme.txt': new})
    _, page, _ = theme_picker(fw)
    assert [label for label, _ in picks(page.view())] == BUILT_INS + [name]


@pytest.mark.parametrize('light', [0, 1, 2])
def test_picking_a_bundle_stages_both_modes_and_leaves_light_mode(fw, st, light):
    card = ThemeCard(fw, [('slate', theme_txt(b'bundle slate'))],
                     {f'{THEMES_DIR}/slate/dark/theme.txt': b'color bg #101010\n',
                      f'{THEMES_DIR}/slate/light/theme.txt': b'color bg #fafafa\n'})
    ui, page, _ = theme_picker(fw, LIGHT=light)
    saved = remember_looks(fw)
    Prompts(fw, 10, st)
    tap(ui, page, 'Slate')
    assert saved[b'THEME_ID'] == b'slate' and PICK + '.pair' in card.files
    assert 'LIGHT' not in dict(writes(fw))


def test_a_folder_without_a_theme_to_pick_is_left_out(fw):
    ThemeCard(fw, [('Slate', theme_txt()), ('.slate', theme_txt()), ('a-sixteen-chars', theme_txt()),
                   ('a-seventeen-chars', theme_txt()), ('big', theme_txt().ljust(16385, b'\n')), ('cut', theme_txt()[:-4]),
                   ('nobase', theme_txt(base=None)), ('classic', theme_txt(base=b'classic')), ('noname', theme_txt(name=None)),
                   ('full', theme_txt().ljust(16384, b'\n'))],
              {f'{THEMES_DIR}/empty/cover.png': b'x'})
    _, page, _ = theme_picker(fw)
    assert [name for name, _ in picks(page.view())] == BUILT_INS + ['Slate', 'Slate']


def test_32_themes_at_most(fw):
    ThemeCard(fw, [(f't{i}', theme_txt(name=b'T%d' % i)) for i in range(33)])
    ui = Ui(fw)
    page = appearance(fw, ui)
    closed = len(fw.calls('fw_closedir'))  # System also looks for language packs
    themes_page(ui, page)
    assert [name for name, _ in picks(page.view())] == BUILT_INS + [f'T{i}' for i in range(32)]
    dirs = [C.string_at(args[0]).decode() for _, args in fw.calls('fw_opendir')]
    assert dirs.count(THEMES_DIR) == len(fw.calls('fw_closedir')) - closed == 1  # left at the cap, closed


def test_the_pick_is_ticked_and_named_on_the_theme_row(fw):
    ember = theme_txt(b'accent #ff00aa', name=b'Ember Glow', base=b'modern')
    ThemeCard(fw, [('slate', theme_txt(base=b'modern')), ('ember', ember)], {PICK: ember, STUDIO: STUDIO_THEME, STUDIO_COPY: STUDIO_THEME})
    _, page, under = theme_picker(fw, THEME=MODERN, THEME_ID=b'ember')
    assert ticked(page) == ['Ember Glow'] and readings(under)['Theme'] == 'Ember Glow'


def test_the_studios_applied_file_is_ticked_and_a_live_switch_keeps_it_so(fw):
    ThemeCard(fw, [('slate', theme_txt(base=b'modern'))], {STUDIO: STUDIO_THEME, STUDIO_COPY: STUDIO_THEME})
    ui, page, under = theme_picker(fw, THEME_ID=b'slate')
    assert ticked(page) == ['Theme'] and readings(under)['Theme'] == 'Minimal'
    pick(ui, page, theme_of(MODERN))  # live, the Studio's file still over it
    assert writes(fw)[0] == ('THEME', MODERN) and ticked(page) == ['Theme'] and readings(under)['Theme'] == 'Modern'


def test_the_studios_applied_copy_is_ticked_with_the_card_out(fw):
    ThemeCard(fw, [], {STUDIO_COPY: STUDIO_THEME})
    _, page, _ = theme_picker(fw)
    assert picks(page.view()) == [(t, 'unselect') for t in BUILT_INS] + [('Theme', 'select')]


@pytest.mark.parametrize('listed', [[], [('slate', theme_txt(base=b'modern'))]])  # the card out; the pick's folder gone
def test_the_running_pick_not_listed_is_ticked_by_name_and_a_press_on_it_changes_nothing(fw, st, listed):
    ember = theme_txt(b'accent #ff00aa', name=b'Ember Glow', base=b'modern')
    card = ThemeCard(fw, listed, {PICK: ember})
    ui, page, under = theme_picker(fw, THEME=MODERN, THEME_ID=b'ember')
    assert picks(page.view()) == ([(t, 'unselect') for t in BUILT_INS] + [('Slate', 'unselect')] * len(listed) +
                                  [('Ember Glow', 'select')])
    prompts = Prompts(fw, 10, st)
    tap(ui, page, 'Ember Glow')
    assert prompts.seen == [] and card.files[PICK] == ember and not fw.calls('stock_reboot_trampoline')


@pytest.mark.parametrize('theme', [CLASSIC, COMPACT])
def test_under_a_theme_that_takes_no_card_colours_the_built_in_is_ticked(fw, theme):
    """Classic takes only the Studio file's battery style: it is ticked. Compact isn't offered: nothing is."""
    ThemeCard(fw, [], {STUDIO: STUDIO_THEME, STUDIO_COPY: STUDIO_THEME})
    _, page, _ = theme_picker(fw, THEME=theme)
    assert ticked(page) == (['Classic'] if theme == CLASSIC else ['Theme'])


def test_a_pick_set_aside_after_two_failed_starts_gives_the_tick_back_to_its_base(fw):
    ember = theme_txt(b'accent #ff00aa', name=b'Ember Glow', base=b'modern')
    card = ThemeCard(fw, [('ember', ember)], {PICK: ember, TRY: b'2'})
    _, page, under = theme_picker(fw, THEME=MODERN, THEME_ID=b'ember')
    assert ticked(page) == ['Modern'] and readings(under)['Theme'] == 'Modern'
    assert PICK not in card.files and card.files[f'{THEMES_DIR}/ember/theme.txt'] == ember


@pytest.mark.parametrize('answer', [0, 10])
@pytest.mark.parametrize('base', [MINIMAL, MODERN])
def test_a_pick_copies_its_file_names_it_writes_its_base_and_restarts(fw, st, answer, base):
    ember = theme_txt(b'accent #ff00aa', name=b'Ember Glow', base=theme_of(base)['name'].encode())
    card = ThemeCard(fw, [('ember', ember)], {TRY: b'1'})
    ui, page, _ = theme_picker(fw)
    saved = remember_looks(fw)
    prompts = Prompts(fw, answer, st)
    tap(ui, page, 'Ember Glow')
    assert [p[3] for p in prompts.seen] == ['Restart to apply?']
    assert (card.files.get(PICK), TRY in card.files) == ((ember, False) if answer else (None, True))
    assert list(saved) == ([f'LOOK_{MINIMAL}_'.encode(), b'THEME_ID'] if answer else [])
    if answer:
        assert saved[b'THEME_ID'] == b'ember'
    # Save the running look before replacing THEME_ID and rebooting.
    assert [n for n, _ in fw.calls() if n in ('toolsWriteConfig', 'stock_reboot_trampoline')] == (
        ['toolsWriteConfig', 'toolsWriteConfig', 'stock_reboot_trampoline'] if answer else [])
    assert writes(fw)[:1] == ([('THEME', base)] if answer and base != MINIMAL else [])
    assert len(fw.calls('stock_reboot_trampoline')) == (answer == 10) and st('theme').value == MINIMAL


@pytest.mark.parametrize('fail', ['unlink', 'id', 'publish', None])
def test_same_base_pick_never_publishes_a_copy_under_another_themes_id(fw, st, fail):
    old, new = theme_txt(b'blur on'), theme_txt(b'popup blur on', name=b'Ember')
    card = ThemeCard(fw, [('slate', old), ('ember', new)], {PICK: old})
    ui, page, _ = theme_picker(fw, THEME=COMPACT, THEME_ID=b'slate', BLUR_4_slate=5)
    saved = Config(fw, THEME_ID=b'slate', BLUR_4_slate=5).values
    during = []

    def save(path, section, key, value, *_):
        if C.string_at(key) == b'THEME_ID':
            during.append(card.files.get(PICK))
            if fail == 'id':
                return -1
        saved[C.string_at(key)] = C.string_at(value)
        return 0

    fw.mock('toolsWriteConfig', save)
    if fail == 'unlink':
        fw.mock('fw_unlink', lambda p, *_: -1 if C.string_at(p).decode() == PICK else card.files.pop(C.string_at(p).decode(), None) and 0)
    if fail == 'publish':
        fw.mock('fw_rename', lambda a, b, *_: -1 if C.string_at(b).decode() == PICK else card.rename(a, b))
    prompts = Prompts(fw, 10, st)
    tap(ui, page, 'Ember')
    assert during == {'unlink': [], 'id': [None], 'publish': [None, None], None: [None]}[fail]
    assert saved[b'THEME_ID'] == (b'slate' if fail else b'ember')
    assert saved[b'BLUR_4_slate'] == b'5' and b'BLUR_4_ember' not in saved
    assert card.files.get(PICK) == (old if fail == 'unlink' else None if fail else new)
    assert bool(fw.calls('stock_reboot_trampoline')) == (fail is None)
    if fail:
        assert prompts.seen[-1][3] == 'Could not save theme'


def test_an_installed_theme_remembers_its_own_choices_over_the_file_defaults(fw, st):
    lines = (b'playing left', b'home split', b'clock off', b'corners 8 2 2', b'accent #ff0022 Red', b'accent #007733 Green')
    theme = theme_txt(*lines)
    ThemeCard(fw, [('slate', theme), ('other', theme_txt(name=b'Other'))], {PICK: theme})
    ui, page, _ = theme_picker(fw, THEME=COMPACT, THEME_ID=b'slate', HOME=1, ROUNDED=0, TIMETITLE=1, NPCENTRED=2, THEME_ACCENT=1)
    saved = remember_looks(fw, THEME_ID=b'slate', THEME_ACCENT=1)
    fw.fn('theme_remember', None)()
    assert f'LOOK_{COMPACT}_slate'.encode() in saved
    assert f'LOOK_{COMPACT}_other'.encode() not in saved
    # Choosing the saved theme again after another theme has changed the live keys.
    st('home').value, st('rounded').value, st('time_title').value = 0, 1, 0
    st('np_centred').value = 0
    saved[b'THEME_ACCENT'] = b'0'
    palette = fw.fn('restart_into', C.c_int, C.c_int, C.c_int, C.c_char_p)(3, COMPACT, b'slate')
    fw.fn('theme_pick__pick_lines', None, C.c_int)(palette)
    written = dict(writes(fw))
    assert written['NPCENTRED'] == 2
    assert [written[k] for k in ('HOME', 'ROUNDED', 'TIMETITLE', 'THEME_ACCENT')] == [1, 0, 1, 1]


THREE = b'accent #ff0022 Red', b'accent #007733 Green', b'accent #0044cc Blue'


@pytest.mark.parametrize('own, at', [((), 0), (THREE, 0), (THREE, 2)])
def test_an_installed_theme_comes_back_with_the_corners_and_accent_it_was_left_with(fw, st, own, at):
    """docs/internals.md: the file's own presets apply on the first pick alone."""
    theme = theme_txt(b'corners 8 2 2', *own)
    ThemeCard(fw, [('slate', theme)], {PICK: theme})
    theme_picker(fw, THEME=COMPACT, THEME_ID=b'slate', ROUNDED=0, THEME_ACCENT=at)
    saved = remember_looks(fw, THEME_ID=b'slate', THEME_ACCENT=at)
    fw.fn('theme_remember', None)()
    st('rounded').value, saved[b'THEME_ACCENT'] = 1, b'1'  # as another theme left them
    palette = fw.fn('restart_into', C.c_int, C.c_int, C.c_int, C.c_char_p)(3, COMPACT, b'slate')
    fw.fn('theme_pick__pick_lines', None, C.c_int)(palette)
    written = [v for k, v in writes(fw) if k == 'ROUNDED']
    assert written == [0] and [v for k, v in writes(fw) if k == 'THEME_ACCENT'][-1:] == [at]


@pytest.mark.parametrize('stored', [{}, {'THEME_ID': b'../slate'}], ids=['no id', 'not an id'])
def test_an_installed_theme_without_a_usable_id_remembers_no_look(fw, stored):
    theme = theme_txt(b'corners 8 2 2')
    ThemeCard(fw, [('slate', theme)], {PICK: theme})
    theme_picker(fw, THEME=COMPACT, THEME_ID=b'slate')
    saved = remember_looks(fw, **stored)
    fw.fn('theme_remember', None)()
    assert not any(k.startswith(b'LOOK_') for k in saved)


def test_picking_an_installed_theme_again_writes_its_own_look_before_the_restart(fw, st):
    """docs/changelog.md: switch back to pick up where you left off, even with two installed themes that share a base."""
    slate, ember = (theme_txt(b'home split', b'corners 8 2 2', *THREE, name=n) for n in (b'Slate', b'Ember'))
    ThemeCard(fw, [('slate', slate), ('ember', ember)], {PICK: ember})
    ui, page, _ = theme_picker(fw, THEME=COMPACT, THEME_ID=b'ember', THEME_ACCENT=1)
    keys = 'home', 'rounded', 'time_title', 'np_centred'
    here = [st(k).value for k in keys]

    def look(values):
        for k, v in zip(keys, values):
            st(k).value = v

    look([1, 0, 1, 2])  # as Slate was left, on its second accent
    saved = remember_looks(fw, THEME_ID=b'slate', THEME_ACCENT=1)
    fw.fn('theme_remember', None)()
    saved.update({b'THEME_ID': b'ember', b'THEME_ACCENT': b'0'})
    look([0, 1, 0, 0])  # and Ember's own since
    assert here != [1, 0, 1, 2]
    at_restart: dict = {}
    fw.mock('stock_reboot_trampoline', lambda *_: at_restart.update(writes(fw)))
    Prompts(fw, 10, st)
    tap(ui, page, 'Slate')
    assert [at_restart.get(k) for k in ('HOME', 'ROUNDED', 'TIMETITLE', 'NPCENTRED', 'THEME_ACCENT')] == [1, 0, 1, 2, 1]


def test_a_theme_without_variants_has_no_variant_row(fw):
    root = theme_txt()
    ThemeCard(fw, [('slate', root)], {PICK: root})
    page = appearance(fw, Ui(fw), THEME=b'4', THEME_ID=b'slate')
    assert titles(page.view())[:2] == ['Theme', 'Light Mode']


@pytest.mark.parametrize('answer', [0, 10])
def test_variant_rows_and_switching_on_the_same_theme(fw, st, answer):
    root = theme_txt(b'variant ../bad Bad', b'variant bad  Space', b'variant rose Rose', b'variant rose Again',
                     b'variant sky Sky Blue', b'variant toolongforthisid Long')
    card = ThemeCard(fw, [('slate', root)], {PICK: root, THEMES_DIR + '/slate/variants/sky/bar.png': b'blue'})
    ui = Ui(fw)
    page = appearance(fw, ui, THEME=b'4', THEME_ID=b'slate', NPCENTRED=b'2')
    assert titles(page.view())[:4] == ['Theme', 'Variant', 'Light Mode', 'Accent']
    assert readings(page.view())['Variant'] == 'Rose'
    ui.click(button_of(page.view(), 'Variant'))
    assert page.title() == 'Variant' and picks(page.view()) == [('Rose', 'select'), ('Sky Blue', 'unselect')]
    saved = remember_looks(fw, THEME_ID=b'slate')
    prompts = Prompts(fw, answer, st)
    tap(ui, page, 'Rose')
    assert not prompts.seen
    tap(ui, page, 'Sky Blue')
    assert [p[3] for p in prompts.seen] == ['Restart to apply?']
    assert bool(fw.calls('stock_reboot_trampoline')) == bool(answer)
    if answer:
        assert card.files[PICK + '.bar.png'] == b'blue' and card.files[PICK].endswith(b'variant-id sky\nend\n')
        assert saved[b'THEME_ID'] == b'slate' and b'LOOK_4_slate' in saved
        assert ('NPCENTRED', 0) not in writes(fw)
    else:
        assert card.files[PICK] == root and not writes(fw)


def test_a_pick_that_cant_be_copied_says_so_and_changes_nothing(fw, st):
    card = ThemeCard(fw, [('ember', theme_txt(base=b'modern'))])
    card.fail_rename = True
    ui, page, _ = theme_picker(fw)
    prompts = Prompts(fw, 10, st)
    tap(ui, page, 'Slate')
    assert [p[3] for p in prompts.seen] == ['Restart to apply?', 'Could not save theme']
    assert not {PICK, PICK + '.tmp'} & set(card.files) and not config_writes(fw) and not writes(fw)
    assert not fw.calls('stock_reboot_trampoline')


# A pick's home and clock lines (theme_pick.c pick_lines): Home and Time in Title, saved after its base's preset
SHOWN = {'LIGHT': 0, 'ACCENT': 0, 'ROUNDED': 1, 'HOME': 0, 'TIMETITLE': 1, 'STATUSBAR': 0, 'NPCENTRED': 0}  # Minimal's


def pick_saves(fw, st, *lines, **config):
    """Ember Glow on Compact with lines, picked and the restart said yes to: write_int_config's writes, every one
    before the reboot, which on a Q2 never returns."""
    ThemeCard(fw, [('ember', theme_txt(*lines, name=b'Ember Glow'))])
    ui, page, _ = theme_picker(fw, **config)
    Prompts(fw, 10, st)
    tap(ui, page, 'Ember Glow')
    assert [n for n, _ in fw.calls() if n in ('write_int_config', 'stock_reboot_trampoline')][-1:] == ['stock_reboot_trampoline']
    return writes(fw)


@pytest.mark.parametrize('line, own', [(None, []), (b'home full', [('HOME', 1)]), (b'home split', [('HOME', 0)]),
                                       (b'clock on', [('TIMETITLE', 1)]), (b'clock off', [('TIMETITLE', 0)]),
                                       (b'playing left', [('NPCENTRED', 0)]), (b'playing centred', [('NPCENTRED', 1)]),
                                       (b'playing centred 1.x', [('NPCENTRED', 2)])])
def test_a_picks_layout_line_is_saved_after_its_bases_preset(fw, st, line, own):
    """From Minimal, which shares no settings with Compact: THEME, Compact's preset (Time in Title off among it), then the
    line, written whatever the preset wrote; without the line the preset stands."""
    saved = pick_saves(fw, st, *[line] if line else [], **SHOWN)
    assert saved == [('THEME', COMPACT)] + preset_writes(theme_of(COMPACT), SHOWN) + own and ('TIMETITLE', 0) in saved


def test_an_installed_themes_layout_picked_from_classic_uses_its_bases_key(fw, st):
    saved = pick_saves(fw, st, b'playing centred 1.x', THEME=CLASSIC, CLASSIC_NP=1)
    assert ('NPCENTRED', 2) in saved and 'CLASSIC_NP' not in dict(saved)


@pytest.mark.parametrize('line, own', [(None, []), (b'home split', [('HOME', 0)])])
def test_from_a_theme_sharing_its_settings_the_line_is_saved_all_the_same(fw, st, line, own):
    """Modern and Compact share their settings (one accent key): a pick from Modern saves only the presets that differ,
    so Home's Full stays without a line, and the line still saves Split."""
    stored = SHOWN | {'HOME': 1, 'TIMETITLE': 0, 'LIGHT': 1, 'ACCENT': 4, 'ROUNDED': 0, 'NPCENTRED': 1}
    saved = pick_saves(fw, st, *[line] if line else [], THEME=MODERN, **stored)
    assert saved == [('THEME', COMPACT)] + preset_writes(theme_of(COMPACT), stored, theme_of(MODERN)) + own
    assert 'HOME' not in dict(preset_writes(theme_of(COMPACT), stored, theme_of(MODERN)))


@pytest.mark.parametrize('lines, own', [((b'home full', b'home split'), [('HOME', 0)]), ((b'home split', b'home full'), [('HOME', 1)]),
                                        ((b'clock on', b'home full'), [('HOME', 1), ('TIMETITLE', 1)]),
                                        ((b'home split', b'home mark dot'), [('HOME', 0)]),
                                        ((b'home full', b'home mark chevron #ff8000'), [('HOME', 1)]),
                                        ((b'home mark none', b'home full'), [('HOME', 1)]), ((b'home mark dot',), []),
                                        ((b'playing left', b'playing centred 1.x'), [('NPCENTRED', 2)]),
                                        ((b'playing centred', b'playing lock left'), [('NPCENTRED', 1)]),
                                        ((b'playing centred', b'playing bar off'), [('NPCENTRED', 1)]),
                                        ((b'playing centred', b'playing state off'), [('NPCENTRED', 1)]),
                                        ((b'playing left', b'playing state on'), [('NPCENTRED', 0)]),
                                        ((b'playing centred 1.x', b'playing state'), [('NPCENTRED', 2)]),
                                        ((b'playing centred', b'playing icons keep', b'playing slide 0 0 375 201'), [('NPCENTRED', 1)]),
                                        ((b'playing lock centred', b'playing left'), [('NPCENTRED', 0)]),
                                        ((b'playing lock centred',), []),
                                        ((b'playing centred', b'playing centred 1.xx'), []),
                                        ((b'home full', b'home Full'), []),  # the last line, out of shape: none
                                        ((b'home carousel',), []), ((b'home  full',), []), ((b'home full ',), []),
                                        ((b'home\tfull',), []), ((b'clock 1',), []), ((b'Clock on',), [])])
def test_the_last_layout_lines_count_as_the_base_line_does(fw, lines, own):
    ThemeCard(fw, [], {PICK: theme_txt(*lines)})
    fw.fn('theme_pick__pick_lines', None, C.c_int)(-1)
    assert writes(fw) == own


@pytest.mark.parametrize('job', [JOB_INSTALL, JOB_CHECK])
@pytest.mark.parametrize('row', ['Slate', 'Modern', 'Theme'])
def test_a_restart_from_the_picker_waits_for_an_app_store_job_but_a_check(fw, st, row, job):
    """An install's or remove's theme_sync copies into the pick's files, and the restart would reboot in its middle: a
    pick, a built-in or the Studio file ending the running pick waits (Setup's shelf_hold_restart). A check writes none: they
    ask, here cancelled."""
    glow = theme_txt(b'accent #ff00aa', name=b'Ember Glow', base=b'modern')
    card = ThemeCard(fw, [('slate', theme_txt(base=b'modern')), ('ember', glow)], {PICK: glow, STUDIO: STUDIO_THEME})
    ui, page, _ = theme_picker(fw, THEME=MODERN, THEME_ID=b'ember')
    prompts = Prompts(fw, 0, st)
    fw.var('netupdate__sh', Sh).job = job
    tap(ui, page, row)
    assert [p[3] for p in prompts.seen] == ['Restart to apply?' if job == JOB_CHECK else 'Wait until the App Store finishes']
    assert card.files[PICK] == glow and not config_writes(fw) and not writes(fw) and not fw.calls('stock_reboot_trampoline')


def picked(fw, **config):
    ember = theme_txt(b'accent #ff00aa', name=b'Ember Glow', base=b'modern')
    card = ThemeCard(fw, [('ember', ember)], {PICK: ember, STUDIO: STUDIO_THEME, STUDIO_COPY: STUDIO_THEME})
    ui, page, _ = theme_picker(fw, THEME=MODERN, THEME_ID=b'ember', **config)
    return card, ui, page


def test_the_ticked_pick_again_changes_nothing(fw, st):
    card, ui, page = picked(fw)
    prompts = Prompts(fw, 10, st)
    tap(ui, page, 'Ember Glow')
    assert prompts.seen == [] and PICK in card.files and not fw.calls('stock_reboot_trampoline')


@pytest.mark.parametrize('answer', [0, 10])
@pytest.mark.parametrize('row', ['Modern', 'Minimal', 'Theme'])
def test_a_built_in_or_card_theme_ends_the_pick_with_a_restart(fw, st, row, answer):
    """Even its own base, and Minimal, a live switch from Modern otherwise: the pick's colours are the start's. Cancelled,
    the pick stays."""
    card, ui, page = picked(fw)
    prompts = Prompts(fw, answer, st)
    tap(ui, page, row)
    assert [p[3] for p in prompts.seen] == ['Restart to apply?'] and (PICK in card.files) == (not answer)
    assert writes(fw)[:1] == ([('THEME', MINIMAL)] if row == 'Minimal' and answer else [])
    assert len(fw.calls('stock_reboot_trampoline')) == (answer == 10) and card.files[STUDIO_COPY] == STUDIO_THEME


@pytest.mark.parametrize('answer', [0, 10])
def test_setups_theme_screen_ends_the_pick_with_a_restart_too(fw, st, answer):
    """Run Setup Again under an installed theme: Minimal, a live switch from Modern otherwise. The theme's base, the row
    Setup opens on, goes on and keeps it."""
    card, _, _ = picked(fw)
    prompts, setup = Prompts(fw, answer, st), fw.fn('theme_setup', C.c_int, C.c_int)
    assert setup(MODERN) and prompts.seen == [] and PICK in card.files
    assert setup(MINIMAL) == (answer == 10)
    assert [p[3] for p in prompts.seen] == ['Restart to apply?'] and (PICK in card.files) == (not answer)
    assert st('theme').value == MODERN and writes(fw)[:1] == ([('THEME', MINIMAL)] if answer else [])
    assert len(fw.calls('stock_reboot_trampoline')) == (answer == 10)


def test_a_refused_builtin_theme_write_keeps_the_installed_theme_and_does_not_restart(fw, st):
    card, ui, page = picked(fw)
    prompts = Prompts(fw, 10, st)
    fw.mock('write_int_config', lambda *_: -1)
    tap(ui, page, 'Minimal')
    assert [p[3] for p in prompts.seen] == ['Restart to apply?', 'Could not save setting']
    assert PICK in card.files and not fw.calls('stock_reboot_trampoline')


def test_a_restart_for_another_setting_keeps_the_pick(fw, st):
    card, _, _ = picked(fw)
    Prompts(fw, 10, st)
    fw.fn('restart_confirm', None, C.c_int, C.c_int)(c_enum('SETTING_ACCENT')['SETTING_OWN'], 1)  # an own option's
    assert card.files[PICK] and len(fw.calls('stock_reboot_trampoline')) == 1


def test_card_theme_ticked_changes_nothing(fw, st):
    card = ThemeCard(fw, [], {STUDIO: STUDIO_THEME, STUDIO_COPY: STUDIO_THEME})
    ui, page, _ = theme_picker(fw)
    prompts = Prompts(fw, 10, st)
    tap(ui, page, 'Theme')
    assert prompts.seen == [] and not fw.calls('stock_reboot_trampoline') and card.files[STUDIO_COPY] == STUDIO_THEME


def test_a_new_theme_moves_a_cached_settings_list_to_its_top(fw, st, geometry):
    names, rows_ = geometry
    ui = Ui(fw)
    page = appearance(fw, ui)
    set_row = rows_['geom_vals'][st('geom').value][names['V_SET_ROW']]
    tops = {t['index']: t['set_top'] for t in THEMES}
    cached = ui.add('list_view', page.pages[0], (0, tops[MINIMAL], 375, 290))
    struct.pack_into('<i', cached.block, O['LIST_DEFAULT_ITEM_HEIGHT'], set_row)
    other = ui.add('list_view', page.pages[0], (0, tops[MINIMAL], 375, 290))
    struct.pack_into('<i', other.block, O['LIST_DEFAULT_ITEM_HEIGHT'], set_row + 4)
    assert tops[MINIMAL] != tops[MODERN]
    themes_page(ui, page)
    pick(ui, page, theme_of(MODERN))
    assert cached.box[1] == tops[MODERN] and other.box[1] == tops[MINIMAL]


def test_cover_flow_page_keeps_navigation_and_artwork_settings(fw):
    ui = Ui(fw)
    page = display(fw, ui)
    ui.click(button_of(page.view(), 'Cover Flow'))
    assert page.title() == 'Cover Flow'
    found = titles(page.view())
    assert found == ['Refresh Cover Flow', 'Sort', 'Fast Navigation', 'Position Bar', 'Scan Song Durations',
                     'Show Action Covers', 'Hide Duplicate Albums', 'Hide Duplicate Songs', 'Log Failed Artwork',
                     'Blurred Background']


@pytest.mark.parametrize('row, bit, pod', [('Blur', 1, 'POD_BLUR'), ('Blurred Background', 2, 'POD_CF_BLUR')])
def test_blur_is_off_by_default_and_each_page_changes_its_own_bit(fw, row, bit, pod):
    ui = Ui(fw)
    if bit == 2:
        page = display(fw, ui)
        ui.click(button_of(page.view(), 'Cover Flow'))
    else:
        page = appearance(fw, ui)
    assert not pod_value(fw, pod)
    ui.click(button_of(page.view(), row))
    assert writes(fw) == [('BLUR_0_', bit)] and pod_value(fw, pod)


def test_blur_hides_the_popup_row_without_forgetting_its_value(fw):
    ui = Ui(fw)
    page = appearance(fw, ui)
    master, popup = [button_of(page.view(), name) for name in ('Blur', 'Popup Blur')]
    assert not popup.parent.visible and not pod_value(fw, 'POD_POPUP_BLUR')
    ui.click(master)
    assert popup.parent.visible
    ui.click(popup)
    ui.click(master)
    assert not popup.parent.visible and pod_value(fw, 'POD_POPUP_BLUR')
    ui.click(master)
    assert popup.parent.visible and readings(page.view())['Popup Blur'] == 'On'
    assert writes(fw) == [('BLUR_0_', mask) for mask in (1, 5, 4, 5)]


@pytest.mark.parametrize('valid, saved, want', [(True, None, 7), (True, 0, 0), (True, 2, 2), (False, None, 0)])
def test_only_accepted_studio_text_supplies_unsaved_blur_defaults(fw, valid, saved, want):
    theme = theme_txt(b'blur on', b'coverflow blur on', b'popup blur on', name=None, base=None)
    ThemeCard(fw, files={STUDIO_COPY: theme if valid else theme[:-4]})
    theme_picker(fw, THEME=MINIMAL, **({} if saved is None else {'BLUR_0_': saved}))
    keys = ('POD_BLUR', 'POD_CF_BLUR', 'POD_POPUP_BLUR')
    assert sum(pod_value(fw, key) << i for i, key in enumerate(keys)) == want


@pytest.mark.parametrize('saved, want', [(None, [1, 1, 1, 1]), (2, [0, 1, 0, 0])])
def test_a_live_pick_keeps_the_studio_copy_s_blur_defaults_unless_the_theme_saved_its_own(fw, saved, want):
    ThemeCard(fw, files={STUDIO_COPY: theme_txt(b'blur on', b'coverflow blur on', b'popup blur on', b'full cover on',
                                                b'material glass', name=None, base=None)})
    ui, page, _ = theme_picker(fw, THEME=MINIMAL)
    remember_looks(fw, **({} if saved is None else {'BLUR_2_': saved}))
    pick(ui, page, theme_of(MODERN))
    assert [pod_value(fw, key) for key in ('POD_BLUR', 'POD_CF_BLUR', 'POD_POPUP_BLUR', 'POD_FULL_COVER')] == want


def test_bad_pick_id_cannot_supply_blur_defaults_for_the_studio(fw):
    pick = theme_txt(b'blur on', b'popup blur on', base=b'minimal')
    studio = theme_txt(b'coverflow blur on', name=None, base=None)
    card = ThemeCard(fw, files={PICK: pick, STUDIO_COPY: studio})
    theme_picker(fw, THEME=MINIMAL, THEME_ID=b'bad id')
    assert PICK not in card.files
    assert [pod_value(fw, key) for key in ('POD_BLUR', 'POD_CF_BLUR', 'POD_POPUP_BLUR')] == [0, 1, 0]


@pytest.mark.parametrize('saved, want', [(None, 15), (0, 0), (2, 2), (7, 7), (8, 8), (16, 15)])
def test_installed_theme_blur_uses_its_own_word_before_file_defaults(fw, saved, want):
    theme = theme_txt(b'blur on', b'coverflow blur on', b'popup blur on', b'full cover on')
    ThemeCard(fw, [('slate', theme)], {PICK: theme})
    options = {} if saved is None else {'BLUR_4_slate': saved}
    ui, page, under = theme_picker(fw, THEME=COMPACT, THEME_ID=b'slate', BLUR_4_other=3, **options)
    keys = ('POD_BLUR', 'POD_CF_BLUR', 'POD_POPUP_BLUR', 'POD_FULL_COVER')
    assert sum(pod_value(fw, key) << i for i, key in enumerate(keys)) == want
    master = button_of(under, 'Blur')
    fw.mock('write_int_config', lambda *_: -1)
    ui.click(master)
    assert pod_value(fw, keys[0]) == (want & 1) and writes(fw) == [('BLUR_4_slate', want ^ 1)]


@pytest.mark.parametrize('saved', [None, 15])
@pytest.mark.parametrize('tid', [b'slate', b''])
def test_full_cover_stays_hidden_and_off_unless_the_theme_names_it(fw, tid, saved):
    theme = theme_txt(b'blur on', b'material glass')
    ThemeCard(fw, [('slate', theme)], {PICK: theme} if tid else {})
    options = {} if saved is None else {'BLUR_4_slate': saved, 'BLUR_4_': saved}
    ui = Ui(fw)
    page = appearance(fw, ui, 'Home Screen', THEME=COMPACT, THEME_ID=tid, **options)
    row = button_of(page.view(), 'Full Cover').parent
    assert not row.visible and not pod_value(fw, 'POD_FULL_COVER')
    ui.click(button_of(page.pages[1].find('scroll_view_display'), 'Blur'))
    assert not row.visible


@pytest.mark.parametrize('gone', ['set aside', 'removed'])
def test_a_theme_that_is_gone_takes_its_blur_with_it(fw, gone):
    """A start without the picked theme's copy shows, and saves, the base's own switches."""
    theme = theme_txt(b'blur on', b'popup blur on')
    card = ThemeCard(fw, files={PICK: theme, TRY: b'2'} if gone == 'set aside' else {})
    ui, _, under = theme_picker(fw, THEME=COMPACT, THEME_ID=b'slate', BLUR_4_slate=7, BLUR_4_=2)
    keys = ('POD_BLUR', 'POD_CF_BLUR', 'POD_POPUP_BLUR', 'POD_FULL_COVER')
    assert PICK not in card.files and [pod_value(fw, key) for key in keys] == [0, 1, 0, 0]
    ui.click(button_of(under, 'Blur'))
    assert writes(fw) == [('BLUR_4_', 3)]


@pytest.mark.parametrize('line, mask', [(b'blur on', 7), (b'material glass', 6)])
def test_full_cover_only_in_split_keeps_the_themes_other_switches(fw, line, mask):
    theme = theme_txt(line, b'coverflow blur on', b'popup blur on', b'full cover off')
    ThemeCard(fw, [('slate', theme)], {PICK: theme})
    ui = Ui(fw)
    page = appearance(fw, ui, 'Home Screen', THEME=COMPACT, THEME_ID=b'slate')
    view = page.view()
    assert readings(view)['Full Cover'] == 'Off'
    assert clicks_of(fw, ui, page, 'Full Cover', 1) == [('On', [('BLUR_4_slate', mask | 8)])]
    for visible in (False, False, True):
        ui.click(button_of(view, 'Layout'))
        assert bool(button_of(view, 'Full Cover').parent.visible) == visible
    assert clicks_of(fw, ui, page, 'Full Cover', 1) == [('Off', [('BLUR_4_slate', mask)])]
    ui.click(button_of(page.pages[1].find('scroll_view_display'), 'Blur'))
    assert bool(button_of(view, 'Full Cover').parent.visible) == (line == b'material glass')


@pytest.mark.parametrize('row, key, pod', [('Log Failed Artwork', 'CFARTLOG', 'POD_CF_ART_LOG'),
                                           ('Position Bar', 'CFPOSITION', 'POD_CF_POSITION')])
@pytest.mark.parametrize('stored, on', [(None, 0), (b'0', 0), (b'1', 1), (b'2', 0)])
def test_the_cover_flow_switches_off_by_default_are_off_unless_1_and_save_their_key(fw, row, key, pod, stored, on):
    ui = Ui(fw)
    page = display(fw, ui, **({key: stored} if stored else {}))
    ui.click(button_of(page.view(), 'Cover Flow'))
    assert pod_value(fw, pod) == on
    ui.click(button_of(page.view(), row))
    assert writes(fw) == [(key, 1 - on)] and pod_value(fw, pod) == 1 - on


@pytest.mark.parametrize('row, key, pod', [('Hide Duplicate Albums', 'CFDUPALBUMS', 'POD_CF_DUP_ALBUMS'),
                                           ('Hide Duplicate Songs', 'CFDUPSONGS', 'POD_CF_DUP_SONGS'),
                                           ('Show Action Covers', 'CFCARDS', 'POD_CF_CARDS')])
@pytest.mark.parametrize('stored, on', [(None, 1), (b'0', 0), (b'1', 1), (b'2', 1)])
def test_the_cover_flow_switches_on_by_default_are_off_at_0_and_save_their_key(fw, row, key, pod, stored, on):
    ui = Ui(fw)
    page = display(fw, ui, **({key: stored} if stored else {}))
    ui.click(button_of(page.view(), 'Cover Flow'))
    assert pod_value(fw, pod) == on
    ui.click(button_of(page.view(), row))
    assert writes(fw) == [(key, 1 - on)] and pod_value(fw, pod) == 1 - on


class Settings:
    """Settings' System page: its stock rows (0-9: Language, Wireless, Network Services, Display, Power, Wheel Function, In-Vehicle,
    General, System, Certification) and what ringnav_systemset adds."""
    def __init__(self, fw, ui, keytone=0):
        self.win = ui.window('systemset_page')
        self.view = ui.add('scroll_view', self.win, name='scroll_view_sysset')
        for i in range(10):
            ui.add('list_item', self.view, name=f'stock_{i}')
        fw.mock('stock_systemset_trampoline', lambda *_: 0)  # Settings supplies the stock rows
        fw.var('g_keytone_flag', C.c_ubyte).value = keytone
        fw.fn('ringnav_systemset', C.c_int, C.c_void_p, C.c_void_p)(self.win.addr, None)


def test_system_settings_keeps_display_and_appearance_together_and_about_last(fw):
    ui = Ui(fw)
    Config(fw)
    page = Settings(fw, ui)
    assert titles(page.view) == ['stock_1', 'stock_2', 'stock_3', 'Appearance', 'Controls', 'stock_4', 'system_time',
                                 'stock_0', 'system_update', 'system_reset', 'system_about', 'stock_5', 'stock_6',
                                 'stock_7', 'stock_8', 'stock_9']
    assert [item.name for item in page.view.children if not item.visible] == [f'stock_{i}' for i in (0, 5, 6, 7, 8, 9)]
    # the rows stock moved to its System page open stock's pages from here
    opened = []
    fw.mock('navigator_to', lambda name, *_: opened.append(C.string_at(name).decode()))
    for key in ('system_time', 'system_update', 'system_reset', 'system_about'):
        ui.click(button_of(page.view, key))
    assert opened == ['systemset/datetime_page', 'systemset/fwupdate_page', 'systemset/reset_page', 'systemset/about_page']


class Network:
    """System settings → Network Services: stock's rows (DLNA, AirPlay, Wi-Fi File Transfer) and what ringnav_netservice adds."""
    def __init__(self, fw, ui):
        self.win = ui.window('netservice_page')
        self.view = ui.add('scroll_view', self.win, name='scroll_view_netservice')
        for i in range(3):
            ui.add('list_item', self.view, name=f'stock_{i}')
        fw.fn('ringnav_netservice', C.c_int, C.c_void_p, C.c_void_p)(self.win.addr, None)


def test_card_apps_with_a_network_row_follow_stocks_network_rows(fw):
    from test_addon import card  # the card's apps: q2app, the binary, icons
    ui = Ui(fw)
    Config(fw)
    card(fw, zeta=b'name=Zeta\nrow=network\n', alpha=b'name=Alpha\nrow=network\n', foo=b'name=Foo\n')
    page = Network(fw, ui)
    assert titles(page.view) == ['stock_0', 'stock_1', 'stock_2', 'Private Session', 'Alpha', 'Zeta']
    # each opens its app's page by its place (test_addon_page.py PRESSES: the press itself)
    open_fn = C.cast(fw.lib.addon_network_open, C.c_void_p).value
    for k, title in enumerate(('Alpha', 'Zeta')):
        button = button_of(page.view, title)
        assert [(fn, ctx) for w, evt, fn, ctx in ui.handlers if w == button.addr] == [(open_fn, k)]
    # and System settings is as without them
    assert 'Alpha' not in titles(Settings(fw, ui).view)


def test_link_last_fm_follows_stocks_network_rows_while_the_api_pair_is_there(fw):
    ui = Ui(fw)
    Config(fw, API_KEY='key', API_SECRET='secret')  # .scrobble.ini's [LASTFM]
    page = Network(fw, ui)
    assert titles(page.view) == ['stock_0', 'stock_1', 'stock_2', 'Link Last.fm', 'Automatic Uploads', 'Private Session']
    link = C.cast(fw.lib.lastfm_link, C.c_void_p).value
    assert [fn for w, evt, fn, ctx in ui.handlers if w == button_of(page.view, 'Link Last.fm').addr] == [link]


def test_link_last_fm_shows_with_only_q2_pods_own_api_pair(fw):
    from test_scrobble import app_pair
    ui = Ui(fw)
    Config(fw)
    app_pair(fw)
    assert titles(Network(fw, ui).view) == ['stock_0', 'stock_1', 'stock_2', 'Link Last.fm', 'Automatic Uploads', 'Private Session']


def test_automatic_uploads_shows_once_linked_and_its_switch_is_what_the_card_saved(fw):
    """Automatic Uploads ([SCROBBLE] AUTO) under Link Last.fm: hidden until the card can upload, shown as Link
    Last.fm comes back to Network linked; Centre writes AUTO, and the switch reads it back, a refused write too."""
    from test_scrobble import app_pair
    ui = Ui(fw)
    config = Config(fw)
    app_pair(fw)
    stored = [0]
    fw.mock('toolsWriteConfig', lambda path, section, key, value, *_:
            -1 if not stored[0] else config.values.__setitem__(C.string_at(key), C.string_at(value)) or 0)
    page = Network(fw, ui)
    button = button_of(page.view, 'Automatic Uploads')
    label = button.labels()[0]

    def front():  # Network on top again
        for w, evt, fn, ctx in ui.handlers:
            if w == page.win.addr and evt == O['EVT_WINDOW_FOREGROUND']:
                C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, None)
    assert not button.parent.visible and row_of(label) == ('Automatic Uploads', 'Off')  # Q2 Pod's pair, no key
    front()
    assert not button.parent.visible
    config.values[b'SESSION_KEY'] = b'sk'  # linked
    front()
    assert button.parent.visible
    ui.click(button)
    assert row_of(label) == ('Automatic Uploads', 'Off')  # the write refused: as the card has it
    stored[0] = 1
    ui.click(button)
    assert row_of(label) == ('Automatic Uploads', 'On') and config.values[b'AUTO'] == b'1'
    config.values[b'AUTO'] = b'0'  # three failed uploads turned it off
    front()
    assert row_of(label) == ('Automatic Uploads', 'Off')


def test_automatic_uploads_shows_with_listenbrainz_alone(fw):
    ui = Ui(fw)
    Config(fw, TOKEN='tok', AUTO=1)  # .scrobble.ini's [LISTENBRAINZ], no Last.fm pair in this build
    page = Network(fw, ui)
    assert titles(page.view) == ['stock_0', 'stock_1', 'stock_2', 'Automatic Uploads', 'Private Session']
    button = button_of(page.view, 'Automatic Uploads')
    assert button.parent.visible and row_of(button.labels()[0]) == ('Automatic Uploads', 'On')


def test_automatic_uploads_is_turned_off_as_it_was_turned_on(fw):
    ui = Ui(fw)
    config = Config(fw, TOKEN='tok')
    fw.mock('toolsWriteConfig', lambda path, section, key, value, *_:
            config.values.__setitem__(C.string_at(key), C.string_at(value)) or 0)
    button = button_of(Network(fw, ui).view, 'Automatic Uploads')
    for shown, saved in ('On', b'1'), ('Off', b'0'), ('On', b'1'):
        ui.click(button)
        assert row_of(button.labels()[0]) == ('Automatic Uploads', shown) and config.values[b'AUTO'] == saved


def test_private_session_works_without_an_account_and_is_never_saved(fw):
    ui = Ui(fw)
    Config(fw)
    page = Network(fw, ui)
    assert titles(page.view) == ['stock_0', 'stock_1', 'stock_2', 'Private Session']
    button = button_of(page.view, 'Private Session')
    assert row_of(button.labels()[0]) == ('Private Session', 'Off')
    ui.click(button)
    assert row_of(button.labels()[0]) == ('Private Session', 'On')
    button = button_of(Network(fw, ui).view, 'Private Session')
    assert row_of(button.labels()[0]) == ('Private Session', 'On')
    ui.click(button)
    assert row_of(button.labels()[0]) == ('Private Session', 'Off')
    assert not writes(fw) and not fw.calls('toolsWriteConfig')


@pytest.mark.parametrize('keytone', [0, 1])
def test_controls_opens_display_as_its_own_page(fw, keytone):
    ui = Ui(fw)
    Config(fw)
    settings = Settings(fw, ui, keytone)
    page = Display(fw, ui)
    ui.click(button_of(settings.view, 'Controls'))
    assert page.title() == 'Controls'
    found = titles(page.view())
    assert found[:5] == ['Wheel Sensitivity', 'Hold Return', 'Shortcut Gesture', 'Single Press Scrub', 'Keyboard']
    assert 'Click With Headphones' in found and 'system_keylock' in found
    # Click With Headphones shows only while Key Tone is on
    assert button_of(page.view(), 'Click With Headphones').parent.visible == keytone
    # Key Lock opens stock's page
    opened = []
    fw.mock('navigator_to', lambda name, *_: opened.append(C.string_at(name).decode()))
    ui.click(button_of(page.view(), 'system_keylock'))
    assert opened == ['systemset/keylock_page']


def test_a_failed_keyboard_pick_keeps_the_previous_layout_and_the_picker_open(fw):
    ui = Ui(fw)
    Config(fw, KBLAYOUT=1)
    settings = Settings(fw, ui, 0)
    page = Display(fw, ui)
    ui.click(button_of(settings.view, 'Controls'))
    ui.click(button_of(page.view(), 'Keyboard'))
    parent = page.view()
    ui.click(button_of(parent, 'Extra Layout'))
    toasts = []
    fw.mock('navigator_to_with_context', lambda path, info, *_: toasts.append(C.string_at(info + 8)))
    fw.mock('write_int_config', lambda *_: -1)
    ui.click(button_of(page.view(), 'Korean (2-set)'))
    assert toasts == [b'Could not save setting'] and not fw.calls('navigator_back')
    assert readings(parent)['Extra Layout'] == 'Russian' and pod_value(fw, 'POD_KB_LAYOUT') == 1
    fw.mock('write_int_config', lambda *_: 0)
    ui.click(button_of(page.view(), 'Korean (2-set)'))
    assert readings(parent)['Extra Layout'] == 'Korean (2-set)' and len(fw.calls('navigator_back')) == 1


@pytest.mark.parametrize('t', THEMES, ids=lambda t: t['id'])
def test_controls_keeps_the_keyboard_options_together_and_off_by_default(fw, t):
    ui = Ui(fw)
    Config(fw, THEME=t['index'])
    settings = Settings(fw, ui, 0)
    page = Display(fw, ui)
    ui.click(button_of(settings.view, 'Controls'))
    ui.click(button_of(page.view(), 'Keyboard'))
    options = {'Full Keyboard': 'KBFULL', 'Wheel Typing': 'KBWHEEL'}
    assert page.title() == 'Keyboard' and titles(page.view()) == ['Extra Layout', *options, 'Keyboard Fonts']
    state = {'Extra Layout': 'Off', **dict.fromkeys(options, 'Off'), 'Keyboard Fonts': ''}
    assert readings(page.view()) == state
    for name, key in options.items():
        for on in (1, 0):
            ui.click(button_of(page.view(), name))
            state[name] = 'On' if on else 'Off'
            assert readings(page.view()) == state and writes(fw)[-1] == (key, on)
    parent = page.view()
    ui.click(button_of(parent, 'Extra Layout'))
    choices = titles(page.view())
    assert page.title() == 'Extra Layout' and choices[0] == 'Off'
    assert len(choices) == 36 and sorted(set(choices[1:])) == choices[1:]
    assert {'Russian', 'Japanese (Kana)', 'Chinese (Pinyin)', 'Korean (2-set)', 'German (QWERTZ)'} <= set(choices)
    ui.click(button_of(page.view(), 'Korean (2-set)'))
    assert writes(fw)[-1] == ('KBLAYOUT', 21)
    assert readings(parent) == {**state, 'Extra Layout': 'Korean (2-set)'}
    assert fw.calls('navigator_back')


# Power's Boot to row: /mnt/data/boot-target, which the boot script reads with $(cat ...): Q2 Pod or a
# takeover app's id.
BOOT = b'/mnt/data/boot-target'
BEAT = b'name=Beat\ntakeover=1\n'


class Power:
    """Settings' Power page: stock's rows, then ringnav_powermanager's, Boot to last; a card of apps (test_addon.card),
    those in bare without their binary."""
    def __init__(self, fw, ui, saved=None, bare=(), **apps):
        self.card = card(fw, **apps)
        if saved is not None:
            self.card.files[BOOT] = saved
        for a in bare:
            self.card.files.pop(f'/mnt/mmc/.{a}/q2-{a}'.encode())
        Config(fw)
        self.prompts = Prompts(fw)
        self.win = ui.window('powermanager_page')
        self.view = ui.add('scroll_view', self.win, name='scroll_view_powermanager')
        fw.fn('ringnav_powermanager', C.c_int, C.c_void_p, C.c_void_p)(self.win.addr, None)

    def boot(self):
        labels = [i.labels()[0] for i in self.view.children if i.labels()[0].text.startswith('Boot to: ')]
        return labels[0] if labels else None


@pytest.mark.parametrize('saved, shown', [
    (None, 'Q2 Pod'),  # no choice saved: the boot script's own default
    (b'beat', 'Beat'), (b'beat\n', 'Beat'), (b'beat' + b'\n' * 40, 'Beat'),  # $(cat) drops trailing newlines
    (b'q2pod', 'Q2 Pod'), (b'bea', 'Q2 Pod'), (b'beatx', 'Q2 Pod'), (b'beat\nx', 'Q2 Pod'), (b'\nbeat', 'Q2 Pod'),
    (b'beat\0', 'Q2 Pod'), (b'Beat', 'Q2 Pod'), (b'a' * 16, 'Q2 Pod'),
    (b'gone', 'Q2 Pod'), (b'plain', 'Q2 Pod'),  # an id, but no app of it on the card, or one that doesn't take over
])
def test_boot_to_reads_what_the_boot_script_would(fw, saved, shown):
    page = Power(fw, Ui(fw), saved, beat=BEAT, plain=b'name=Plain\n')
    assert page.boot().text == f'Boot to: {shown}'


def test_boot_to_a_file_that_fails_to_read_is_q2_pod(fw):
    ui = Ui(fw)
    fw.mock('fw_ferror', lambda *_: 1)
    assert Power(fw, ui, b'beat', beat=BEAT).boot().text == 'Boot to: Q2 Pod'


def test_no_takeover_app_no_boot_row(fw):
    ui = Ui(fw)
    page = Power(fw, ui, b'q2pod', plain=b'name=Plain\n', zero=b'name=Zero\ntakeover=0\n', ten=b'name=Ten\ntakeover=10\n')
    assert page.boot() is None


def test_boot_to_without_its_binary_no_boot_row(fw):
    assert Power(fw, Ui(fw), b'beat', bare=('beat',), beat=BEAT).boot() is None


def test_boot_to_steps_through_the_apps_by_name_and_saves_through_a_temporary_file(fw):
    ui = Ui(fw)
    page = Power(fw, ui, None, zeta=b'name=Zeta\ntakeover=1\n', alpha=b'name=alpha\ntakeover=1\r\n', plain=b'name=Plain\n')
    label = page.boot()
    seen = []
    for _ in range(3):
        ui.click(label.parent)
        seen.append((label.text, page.card.files[BOOT]))
    assert seen == [('Boot to: alpha', b'alpha'), ('Boot to: Zeta', b'zeta'), ('Boot to: Q2 Pod', b'q2pod')]
    assert ('rename', BOOT + b'.tmp', BOOT) in page.card.log


def test_boot_to_not_saved_says_so_and_stays(fw):
    ui = Ui(fw)
    page = Power(fw, ui, b'beat', beat=BEAT)
    rename = page.card.rename
    fw.mock('fw_rename', lambda a, b, *_: -1 if C.string_at(a) == BOOT + b'.tmp' else rename(a, b))
    label = page.boot()
    ui.click(label.parent)
    assert label.text == 'Boot to: Beat' and page.card.files[BOOT] == b'beat'
    assert [p[3] for p in page.prompts.seen] == ['Could not save boot choice']
    assert (BOOT + b'.tmp',) in page.card.of('unlink')


def test_boot_to_after_the_app_left_the_card(fw):
    ui = Ui(fw)
    page = Power(fw, ui, b'beat', beat=BEAT)
    label = page.boot()
    assert label.text == 'Boot to: Beat'
    page.card.files.pop(b'/mnt/mmc/.beat/q2-beat')
    ui.click(label.parent)
    assert label.text == 'Boot to: Q2 Pod' and page.card.files[BOOT] == b'beat'  # nothing saved: back on the card, it's the choice


# Now Playing's info page.
NAV = NAVIGATION_SOURCE
def nav_define(name):
    return int(host.tools_build.need(re.search(rf'#define {name} (\d+)', NAV), f'No {name}')[1])


MARQUEE_PX, MARQUEE_MS = nav_define('MARQUEE_PX'), nav_define('MARQUEE_MS')
HOLD_MS = O['MARQUEE_HOLD_MS']
INFO = ['label_album', 'label_genre', 'label_size', 'label_year', 'label_encode', 'label_bits', 'label_kbps', 'label_sample',
        'label_location']


class Info:
    """Now Playing's info page: a label per stock line, stock's np_info having written them; rows adds
    Classic's <name>_value labels."""
    def __init__(self, fw, ui, texts, rows=False, location=b'Location', unknown=b'Unknown Artist'):
        self.fw, self.ui = fw, ui
        self.win = ui.window('playing_page')
        self.view = ui.add('view', self.win, (0, 30, 375, 290), 'view_info')
        self.labels = {}
        for i, name in enumerate(INFO):
            self.labels[name] = ui.add('label', self.view, (10, 20 * i, 355, 20), name)
            if rows:
                ui.add('hscroll_label', self.view, (180, 20 * i, 185, 20), name + '_value')
        for name, value in texts.items():
            self.labels[name].text = value
        self.timers = []
        fw.mock('np_info', lambda *_: 7)
        def strings(key, out, n, *_):
            s = (unknown if C.string_at(key) == b'player_unknown' else location) + b'\0'
            C.memmove(out, s, len(s))
        fw.mock('getFormatString', strings)
        fw.mock('tk_str_start_with', lambda s, p, *_: C.string_at(s).startswith(C.string_at(p)))
        fw.mock('timer_add', lambda fn, ctx, ms, *_: self.timers.append((fn, ctx, ms)) or len(self.timers))
        self.fill = fw.fn('ringnav_np_info', C.c_int, C.c_void_p)

    def __call__(self):
        assert self.fill(self.win.addr) == 7  # stock's answer, passed on
        return {name: label.text for name, label in self.labels.items()}

    def genre(self):
        return self.win.find('ringnav_genre_scroll')

    def album(self):
        return self.win.find('ringnav_album_scroll')

    def location(self):
        return self.win.find('ringnav_location_scroll')

    def step(self, i=-1):
        fn, ctx, _ = self.timers[i]
        timer = C.create_string_buffer(O['TIMER_CTX'] + C.sizeof(C.c_void_p))
        C.c_void_p.from_buffer(timer, O['TIMER_CTX']).value = ctx
        return C.CFUNCTYPE(C.c_int, C.c_void_p)(fn)(timer)


STOCK_INFO = {'label_album': 'Album:Kind of Blue', 'label_size': 'Size:35.92MB', 'label_year': 'Year:Unknown Artist',
              'label_encode': 'Format:FLAC', 'label_bits': 'Bits:16bit', 'label_kbps': 'Bitrate:950kbps',
              'label_sample': 'Sample rate:44.1kHz', 'label_location': '/mnt/mmc/Music/Miles'}


def test_info_lines_get_a_space_and_their_units(fw):
    ui = Ui(fw)
    info = Info(fw, ui, STOCK_INFO)
    assert info() == {'label_album': 'Album:Kind of Blue', 'label_genre': '', 'label_size': 'Size: 35.92 MB',
                      'label_year': 'Year: Unknown', 'label_encode': 'Format: FLAC', 'label_bits': 'Bits: 16-bit',
                      'label_kbps': 'Bitrate: 950 kbps', 'label_sample': 'Sample rate: 44.1 kHz',
                      'label_location': '/mnt/mmc/Music/Miles'}
    assert info.album().text == 'Album: Kind of Blue'
    assert info.location().text == 'Location: /mnt/mmc/Music/Miles'


def test_a_second_fill_rewrites_nothing(fw):
    ui = Ui(fw)
    info = Info(fw, ui, dict(STOCK_INFO, label_genre='Genre:Jazz'))
    first = info()
    set_before = len(fw.calls('widget_set_text_utf8'))
    assert info() == first and len(fw.calls('widget_set_text_utf8')) == set_before


@pytest.mark.parametrize('stock, shown', [
    ('Bitrate:VBRkbps', 'Bitrate: VBRkbps'),  # a unit after no number stays as it is
    ('Bitrate:kbps', 'Bitrate: kbps'), ('Bitrate:  950kbps', 'Bitrate: 950 kbps'), ('Bitrate', 'Bitrate'),  # no colon: left
])
def test_info_units_only_after_a_number(fw, stock, shown):
    ui = Ui(fw)
    assert Info(fw, ui, {'label_kbps': stock})()['label_kbps'] == shown


@pytest.mark.parametrize('stock, shown', [
    ('Year:20220510', 'Year: 2022-05-10'),  # a full date (tags.c ringnav_tag_year)
    ('Year:2022', 'Year: 2022'), ('Year:99999999', 'Year: 9999-99-99'), ('Year:100000000', 'Year: 100000000'),
])
def test_info_year_shows_a_full_date_with_dashes(fw, stock, shown):
    ui = Ui(fw)
    assert Info(fw, ui, {'label_year': stock})()['label_year'] == shown


@pytest.mark.parametrize('stock, location, shown', [
    ('Location:/mnt/mmc/A', b'Location', 'Location: /mnt/mmc/A'),  # already named
    ('/mnt/mmc/A', b'Ort', 'Ort: /mnt/mmc/A'),  # the language's word
    ('/mnt/mmc/A', b'(player_location)', 'Location: /mnt/mmc/A'),  # a missing string reads "(key)"
    ('/mnt/mmc/A', b'', 'Location: /mnt/mmc/A'),
])
def test_the_folder_gets_its_location_label(fw, stock, location, shown):
    ui = Ui(fw)
    info = Info(fw, ui, {'label_location': stock}, location=location)
    info()
    assert info.location().text == shown


def test_classic_rows_split_name_and_value_in_its_grey(fw, st):
    ui = Ui(fw)
    Config(fw, THEME=b'1')
    info = Info(fw, ui, dict(STOCK_INFO, label_genre='Genre:Jazz'), rows=True)
    texts = info()
    value = {name: info.win.find(name + '_value') for name in INFO}
    assert texts == {'label_album': 'Album', 'label_genre': 'Genre', 'label_size': 'Size', 'label_year': 'Year',
                     'label_encode': 'Format', 'label_bits': 'Bits', 'label_kbps': 'Bitrate', 'label_sample': 'Sample rate',
                     'label_location': 'Location'}
    assert [value[n].text for n in INFO] == ['Kind of Blue', 'Jazz', '35.92 MB', 'Unknown', 'FLAC', '16-bit', '950 kbps',
                                             '44.1 kHz', '/mnt/mmc/Music/Miles']
    assert info.album() is info.genre() is info.location() is None  # the rows have their own value labels
    grey = next(t for t in THEMES if t['index'] == CLASSIC)['np_info_value']  # dark Light Mode: the dark grey as it is
    ink = C.c_int(0xff000000 | (grey & 255) << 16 | grey & 0xff00 | grey >> 16).value
    assert {value[n].props['_ink'] for n in INFO} == {ink} == {value[n].props['style:normal:text_color'] for n in INFO}
    set_before = len(fw.calls('widget_set_prop_int'))
    info()
    assert len([a for _, a in fw.calls('widget_set_prop_int')[set_before:] if C.string_at(a[1]) == b'_ink']) == 0


def test_classic_rows_take_a_value_without_a_value_label(fw):
    ui = Ui(fw)
    Config(fw, THEME=b'1')
    info = Info(fw, ui, {'label_album': 'Album:Kind of Blue'}, rows=True)
    info.win.find('label_size_value').name = 'gone'
    info.labels['label_size'].text = 'Size:35.92MB'
    assert info()['label_size'] == 'Size' and info.win.find('label_album_value').text == 'Kind of Blue'


QUALITY_INFO = {'label_encode': 'Format:FLAC', 'label_bits': 'Bit Depth:16bit', 'label_kbps': 'Bitrate:950kbps',
                'label_sample': 'Sample Rate:44.1kHz'}


def quality_info(fw, ui, st, texts, rules=1, **keys):
    """Info and the art page's label_ipod_quality, a card theme's rules on Now Playing (st.card_rules' CARD_PLAYING
    bit) or not."""
    info = Info(fw, ui, texts, **keys)
    st('card_rules').value = rules
    return info, ui.add('label', ui.add('view', info.win, name='view_album'), name='label_ipod_quality')


def stock_again(info, texts):
    """stock's np_info at a fill: each line written again as it has them."""
    for name, value in texts.items():
        info.labels[name].text = value


@pytest.mark.parametrize('stock, shown', [
    ({}, 'FLAC \xb7 16-bit \xb7 44.1 kHz'),
    ({'label_bits': 'Bit Depth:24bit', 'label_kbps': 'Bitrate:2852kbps', 'label_sample': 'Sample Rate:96kHz'},
     'FLAC \xb7 24-bit \xb7 96 kHz'),  # stock's %dkHz for a whole rate
    ({'label_encode': 'Format:MP3', 'label_kbps': 'Bitrate:320kbps'}, 'MP3 \xb7 320 kbps \xb7 44.1 kHz'),  # lossy: its bitrate
    ({'label_encode': 'Format:AAC', 'label_bits': 'Bit Depth:Unknown Artist', 'label_kbps': 'Bitrate:128kbps',
      'label_sample': 'Sample Rate:48kHz'}, 'AAC \xb7 128 kbps \xb7 48 kHz'),  # a stream: no depth
    ({'label_bits': 'Bit Depth:Unknown Artist'}, 'FLAC \xb7 950 kbps \xb7 44.1 kHz'),  # no depth: the bitrate
    ({'label_encode': 'Format:UNK'}, '950 kbps \xb7 44.1 kHz'),  # hciplayer's unknown: no codec, so no depth
    ({'label_encode': 'Format:Unknown Artist', 'label_kbps': 'Bitrate:Unknown Artist'}, '44.1 kHz'),  # stock's
    (dict.fromkeys(QUALITY_INFO, 'x:Unknown Artist'), ''),
])
def test_a_card_themes_quality_line_takes_the_known_details(fw, st, stock, shown):
    ui = Ui(fw)
    info, line = quality_info(fw, ui, st, dict(QUALITY_INFO, **stock))
    info()
    assert line.text == shown


def test_the_quality_lines_unknown_is_the_languages(fw, st):
    ui = Ui(fw)
    info, line = quality_info(fw, ui, st, dict(QUALITY_INFO, label_encode='Format:Unbekannt'), unknown=b'Unbekannt')
    info()
    assert line.text == '950 kbps \xb7 44.1 kHz'


def test_the_quality_line_follows_the_song_and_writes_only_a_change(fw, st):
    ui = Ui(fw)
    info, line = quality_info(fw, ui, st, QUALITY_INFO)
    info()
    assert line.text == 'FLAC \xb7 16-bit \xb7 44.1 kHz'

    def written():
        return [a for _, a in fw.calls('widget_set_text_utf8') if a[0] == line.addr]
    before = len(written())
    stock_again(info, QUALITY_INFO)
    info()
    assert len(written()) == before
    stock_again(info, dict(QUALITY_INFO, label_encode='Format:MP3', label_kbps='Bitrate:320kbps'))  # the next song
    info()
    assert line.text == 'MP3 \xb7 320 kbps \xb7 44.1 kHz' and len(written()) == before + 1


def test_without_card_rules_the_quality_line_is_never_looked_up(fw, st):
    ui = Ui(fw)
    info, line = quality_info(fw, ui, st, QUALITY_INFO, rules=0b110)  # the lock screen's and Home's rules: not Now Playing's
    info()
    looked = [C.string_at(a[1]) for _, a in fw.calls('widget_lookup')]
    assert b'label_ipod_quality' not in looked and line.text == ''
    assert [C.string_at(a[0]) for _, a in fw.calls('getFormatString')] == [b'player_location']


class Np:
    """Now Playing open on its info page and lit."""
    def __init__(self, fw, ui, st, info):
        st('np_win', C.c_void_p).value = info.win.addr
        self.slide = ui.add('view', info.win, name='slide_view')
        self.slide.props['value'] = 2  # view_info
        st('np_slide', C.c_void_p).value = self.slide.addr
        fw.var('g_backlight_status', C.c_ubyte).value = 1
        self.offsets = []
        def offset(w, x, *_):
            C.c_int.from_address(w + O['HSCROLL_XOFFSET']).value = x
            self.offsets.append(x)
        fw.mock('hscroll_label_set_xoffset', offset)


def measured(label, width):
    """Stock's first paint: the label's text width."""
    struct.pack_into('<i', label.block, O['HSCROLL_TEXT_W'], width)


def test_the_genre_shows_in_its_own_scrolling_label(fw, st):
    ui = Ui(fw)
    info = Info(fw, ui, {'label_genre': 'Genre:Jazz'})
    info()
    genre, stock = info.genre(), info.labels['label_genre']
    assert genre.text == 'Genre: Jazz' and genre.parent is stock.parent and genre.box == stock.box and not stock.visible
    assert fw.calls('hscroll_label_set_only_focus')[0][1][:2] == (genre.addr, 1)  # no stock timer


@pytest.mark.parametrize('rows', [False, True], ids=['column', 'rows'])
@pytest.mark.parametrize('field, value', [('album', 'Marathon, Vol. I: Somewhere in the Heavens (Original Game Soundtrack)'),
                                         ('genre', 'Progressive Electronic Dance'), ('location', 'SD:/Music/Arcade/' + '音楽' * 150)])
def test_a_long_info_line_scrolls_to_its_end_holds_and_starts_over(fw, st, field, value, rows):
    ui = Ui(fw)
    key = 'label_' + field
    texts = {key: value if field == 'location' else field.title() + ':' + value}
    info = Info(fw, ui, texts, rows=rows)
    np = Np(fw, ui, st, info)
    info()
    line = info.win.find(key + '_value' if rows else 'ringnav_' + field + '_scroll')
    assert line.text == (value if rows else field.title() + ': ' + value)
    assert bool(info.labels[key].visible) == rows
    assert info.timers == []  # not measured yet: stock measures on the first paint
    over = 44
    measured(line, line.box[2] - 4 + over)
    stock_again(info, texts)
    info()
    assert [ms for _, _, ms in info.timers] == [HOLD_MS]  # the new text holds at its start
    steps = []
    for _ in range(over // MARQUEE_PX + 2):
        np.offsets.clear()
        info.step()
        stock_again(info, texts)
        info()
        assert len(np.offsets) == 1  # a stock refresh can't restart it
        steps.append((np.offsets[-1], info.timers[-1][2]))
    moving = [(x, MARQUEE_MS) for x in range(MARQUEE_PX, over, MARQUEE_PX)]
    assert steps == moving + [(over, HOLD_MS), (0, HOLD_MS), (MARQUEE_PX, MARQUEE_MS)]


def test_album_and_genre_scroll_independently_across_stock_fills(fw, st):
    ui = Ui(fw)
    texts = {'label_album': 'Album:長いアルバム名', 'label_genre': 'Genre:Progressive Electronic Dance'}
    info = Info(fw, ui, texts)
    np = Np(fw, ui, st, info)
    info()
    album, genre = info.album(), info.genre()
    measured(album, album.box[2] - 4)  # fits exactly
    measured(genre, 600)
    info()
    assert len(info.timers) == 1
    info.step()
    measured(album, album.box[2] - 3)  # one pixel over
    info()
    assert len(info.timers) == 3
    np.offsets.clear()
    stock_again(info, texts)
    info()
    assert not np.offsets and len(info.timers) == 3
    info.step(1)  # genre continues
    info.step(2)  # album reaches its end
    assert np.offsets == [2 * MARQUEE_PX, 1]
    assert [ms for _, _, ms in info.timers[-2:]] == [MARQUEE_MS, HOLD_MS]
    info.labels['label_album'].text = 'Album:Kid A'
    info()
    assert album.text == 'Album: Kid A' and np.offsets[-1] == 0
    info.step(3)
    assert np.offsets[-1] == 3 * MARQUEE_PX


def test_the_genre_stops_once_dark_or_off_its_page(fw, st):
    ui = Ui(fw)
    info = Info(fw, ui, {'label_genre': 'Genre:Progressive Electronic Dance'})
    np = Np(fw, ui, st, info)
    info()
    measured(info.genre(), 600)
    info()
    np.slide.props['value'] = 1  # the lyrics
    n = len(info.timers)
    info.step()
    assert len(info.timers) == n
    np.slide.props['value'] = 2
    fw.var('g_backlight_status', C.c_ubyte).value = 0
    info()  # np_info's next fill restarts it, lit only
    assert len(info.timers) == n


def test_the_genre_stops_under_another_window_and_starts_again_in_front(fw, st):
    ui = Ui(fw)
    info = Info(fw, ui, {'label_genre': 'Genre:Progressive Electronic Dance'})
    Np(fw, ui, st, info)
    info()
    measured(info.genre(), 600)
    info()
    n = len(info.timers)
    over = ui.window('playmore_page')  # More, opened over Now Playing
    info.step()
    assert len(info.timers) == n
    info()  # a fill while still covered starts nothing
    assert len(info.timers) == n
    ui.wm.children.remove(over)
    info()  # in front again: the next fill restarts it, holding at its start
    assert len(info.timers) == n + 1 and info.timers[-1][2] == HOLD_MS


def test_a_new_genre_starts_again_from_its_start(fw, st):
    ui = Ui(fw)
    info = Info(fw, ui, {'label_genre': 'Genre:Progressive Electronic Dance'})
    np = Np(fw, ui, st, info)
    info()
    measured(info.genre(), 600)
    info()
    info.step()
    info.step()
    assert np.offsets[-1] == 2 * MARQUEE_PX
    removed = len(fw.calls('timer_remove'))
    info.labels['label_genre'].text = 'Genre:Ambient Dub Techno Extended'
    np.offsets.clear()
    info()
    assert info.genre().text == 'Genre: Ambient Dub Techno Extended' and np.offsets == [0]
    assert len(fw.calls('timer_remove')) == removed + 1 and info.timers[-1][2] == HOLD_MS


def test_another_windows_genre_takes_no_marquee(fw, st):
    ui = Ui(fw)
    info = Info(fw, ui, {'label_genre': 'Genre:Progressive Electronic Dance'})
    Np(fw, ui, st, info)
    st('np_win', C.c_void_p).value = None
    info()
    measured(info.genre(), 600)
    info()
    assert info.timers == []


def test_no_genre_label_no_marquee(fw, st):
    ui = Ui(fw)
    info = Info(fw, ui, {'label_genre': 'Genre:Jazz'})
    Np(fw, ui, st, info)
    fw.mock('hscroll_label_create', lambda *_: 0)
    assert info()['label_genre'] == 'Genre:Jazz' and info.genre() is None


# Touch and click dispatch.
POINTER_DOWN, POINTER_MOVE, POINTER_UP = O['EVT_POINTER_DOWN'] - 1, O['EVT_POINTER_MOVE_BEFORE'] - 1, O['EVT_POINTER_UP_BEFORE'] - 1
KEY_DOWN, KEY_DOWN_BEFORE = O['EVT_KEY_DOWN'], O['EVT_KEY_DOWN_BEFORE']
SLIDE_PX = nav_define('SLIDE_PX')


class Quick(C.Structure):
    """quick_settings.c's quick: Quick Settings' press, hold, slider and wheel state."""
    _fields_ = [('win', C.c_void_p), ('icon', C.c_void_p), ('slider', C.c_void_p), ('pressed', C.c_void_p), ('timer', C.c_uint),
                ('x', C.c_int), ('y', C.c_int), ('sx', C.c_int), ('sy', C.c_int), ('slide', C.c_int), ('wheel', C.c_int)]


class Ple(C.Structure):
    """navigation.c's ple: the playlist editor's page and keys."""
    _fields_ = [('page', C.c_void_p), ('view', C.c_void_p), ('songs', C.c_void_p), ('picker', C.c_void_p), ('edit', C.c_void_p),
                ('match', C.c_void_p), ('dest', C.c_int), ('mode', C.c_int), ('selected', C.c_int), ('pending', C.c_int),
                ('nmatch', C.c_int), ('key', C.c_uint), ('timer', C.c_uint), ('gen', C.c_uint), ('name', C.c_char * 128), ('query', C.c_char * 128)]


class Stock:
    """Stock's dispatch and touch handlers behind ours: each event they get, as (target, type, x, y), and their answer."""
    def __init__(self, fw, ui, answer=0):
        self.fw, self.ui, self.answer, self.seen, self.touched = fw, ui, answer, [], []
        fw.mock('stock_dispatch_trampoline', lambda target, e, *_: self.got(self.seen, target, e))
        fw.mock('stock_touch_trampoline', lambda ctx, e, *_: self.got(self.touched, ctx, e))
        fw.mock('pointer_event_init', self.init)
        fw.mock('timer_remove', lambda *_: 0)
        self.dispatch = fw.fn('ringnav_dispatch', C.c_int, C.c_void_p, C.c_void_p)
        self.touch = fw.fn('ringnav_touch', C.c_int, C.c_void_p, C.c_void_p)

    def got(self, log, target, e):
        log.append((target, *self.read(e)))
        return self.answer

    @staticmethod
    def read(e):
        return (C.c_int.from_address(e).value, *struct.unpack('<ii', C.string_at(e + EVENT_X, 8))) if e else (None, None, None)

    @staticmethod
    def init(ev, kind, target, x, y, *_):
        C.memset(ev, 0, 0x30)
        struct.pack_into('<i', (C.c_char * 0x30).from_address(ev), 0, kind)
        struct.pack_into('<ii', (C.c_char * 0x30).from_address(ev), EVENT_X, x, y)
        return ev

    def send(self, target, kind, key=0, x=None, y=None):
        e = event(kind, key, x, y)
        return self.dispatch(target.addr if target else None, e)


def test_a_click_reaches_stock_and_ends_whatever_was_pending(fw, st):
    ui = Ui(fw)
    page = ui.window('localmusic_page')
    row = ui.add('button', page)
    stock = Stock(fw, ui, answer=5)
    st('center_timer').value, st('fx_timer').value, st('touch_mode').value = 7, 9, 0
    assert stock.send(row, EVT_CLICK) == 5
    assert stock.seen == [(row.addr, EVT_CLICK, 0, 0)]
    # the outline hides (a tap is touch), and the pending confirmation and bump go
    assert st('touch_mode').value == 1 and st('center_timer').value == 0 and st('fx_timer').value == 0


def test_a_click_a_pull_claimed_never_reaches_stock(fw):
    ui = Ui(fw)
    page = ui.window('localmusic_page')
    view = ui.add('scroll_view', page, _pull_suppress=1)
    row = ui.add('button', ui.add('list_item', view))
    stock = Stock(fw, ui)
    assert stock.send(row, EVT_CLICK) == STOP and stock.seen == []


def test_the_release_of_a_quick_settings_hold_is_no_click(fw):
    ui = Ui(fw)
    icon = ui.add('image', ui.window('statusbar_dialog'), _quick_hold=-2)
    stock = Stock(fw, ui)
    assert stock.send(icon, EVT_CLICK) == STOP and stock.seen == []


@pytest.mark.parametrize('button, clock, back', [('btn_enter', 0, 1), ('btn_enter', 3, 1), ('btn_cancel', 0, 0)])
def test_set_time_ok_goes_back_to_the_time_page(fw, st, button, clock, back):
    ui = Ui(fw)
    page = ui.window('manualtime_page')
    target = ui.add('button', page, name=button)
    stock = Stock(fw, ui)
    st('clock_timer').value = clock
    stock.send(target, EVT_CLICK)
    assert len(stock.seen) == 1 and len(fw.calls('navigator_back')) == back
    # a running bar clock shows the time just set at once: it reads the clock again
    assert bool(fw.calls('fw_time')) == bool(clock)


def test_set_time_ok_that_closed_its_page_goes_nowhere_else(fw):
    ui = Ui(fw)
    page = ui.window('manualtime_page')
    target = ui.add('button', page, name='btn_enter')
    stock = Stock(fw, ui)
    fw.mock('stock_dispatch_trampoline', lambda *_: ui.wm.children.remove(page) or 0)
    stock.send(target, EVT_CLICK)
    assert not fw.calls('navigator_back')


@pytest.mark.parametrize('kind', [KEY_DOWN, KEY_DOWN_BEFORE, O['EVT_KEY_UP'], O['EVT_KEY_LONG']])
def test_the_playlist_editors_buttons_never_reach_stock(fw, kind):
    ui = Ui(fw)
    target = ui.add('button', ui.window('home_page'))
    stock = Stock(fw, ui)
    fw.var('playlists__ple', Ple).page = ui.window('playlist_editor').addr
    assert stock.send(target, kind, O['KEY_BACK_BTN']) == STOP and stock.seen == []
    assert stock.send(target, kind, O['KEY_RETURN']) == 0 and len(stock.seen) == 1
    # the window manager's own still reaches stock: its key hooks there (ringnav_keydown, ringnav) move the editor
    assert stock.send(ui.wm, kind, O['KEY_BACK_BTN']) == 0 and stock.seen[-1][0] == ui.wm.addr


@pytest.mark.parametrize('top, inside, passes', [
    ('coverflow_page', True, True), ('coverflow_page', False, False), ('artistinfo_page', False, False),
    ('localmusic_page', False, True)])
def test_wheel_keys_to_a_covered_windows_widget_are_dropped(fw, top, inside, passes):
    ui = Ui(fw)
    under = ui.window('localmusic_page')
    covered = ui.add('list_view', under)
    page = ui.window(top)
    target = ui.add('view', page) if inside else covered
    stock = Stock(fw, ui)
    for key in (O['KEY_PREV'], O['KEY_NEXT']):
        assert stock.send(target, KEY_DOWN, key) == (0 if passes else STOP)
    assert len(stock.seen) == (2 if passes else 0)
    stock.send(target, KEY_DOWN, O['KEY_CENTER'])
    assert len(stock.seen) == (3 if passes else 1)


def test_a_key_ends_a_pending_pull(fw, st):
    ui = Ui(fw)
    page = ui.window('localmusic_page')
    prompt = ui.add('label', page, name='_pull_prompt')
    stock = Stock(fw, ui)
    st('pull_page', C.c_void_p).value = page.addr
    stock.send(page, KEY_DOWN_BEFORE, O['KEY_CENTER'])
    assert not st('pull_page', C.c_void_p).value and not prompt.visible


class QuickPage:
    """Quick Settings pulled down (state 3): its dialog with the brightness slider."""
    def __init__(self, fw, ui, st, state=3):
        self.dialog = ui.window('statusbar_dialog')
        self.slider = ui.add('slider', ui.add('view', self.dialog), (40, 200, 300, 30), 'slider_backlight')
        self.state = C.c_int.from_address(C.addressof(fw.var('fw_ctx_g_dropdown_menu_state', C.c_char)))
        self.state.value = state
        self.quick = fw.var('quick_settings__quick', Quick)


def test_the_brightness_slider_takes_a_sideways_drag(fw, st):
    ui = Ui(fw)
    qs = QuickPage(fw, ui, st)
    stock = Stock(fw, ui)
    s = qs.slider
    assert stock.send(s, POINTER_DOWN, x=100, y=210) == 0 and stock.seen == []  # held back
    stock.send(s, POINTER_MOVE, x=100 + SLIDE_PX - 1, y=210)
    assert stock.seen == []
    stock.send(s, POINTER_MOVE, x=100 + SLIDE_PX, y=212)
    # the press it never had, where it began, then this move
    assert stock.seen == [(s.addr, POINTER_DOWN, 100, 210), (s.addr, POINTER_MOVE, 100 + SLIDE_PX, 212)]
    stock.send(s, POINTER_UP, x=150, y=212)
    assert stock.seen[-1] == (s.addr, POINTER_UP, 150, 212) and not qs.quick.slider


def test_the_brightness_slider_gives_a_vertical_drag_to_the_swipe(fw, st):
    ui = Ui(fw)
    qs = QuickPage(fw, ui, st)
    stock = Stock(fw, ui)
    s = qs.slider
    stock.send(s, POINTER_DOWN, x=100, y=210)
    stock.send(s, POINTER_MOVE, x=102, y=210 - SLIDE_PX)
    stock.send(s, POINTER_MOVE, x=100 + 3 * SLIDE_PX, y=190)  # sideways once the swipe has it: still the swipe's
    stock.send(s, POINTER_UP, x=130, y=150)
    assert stock.seen == [] and qs.quick.slide == -1 and not qs.quick.slider


def test_a_tap_on_the_brightness_slider_is_its_press_and_release(fw, st):
    ui = Ui(fw)
    qs = QuickPage(fw, ui, st)
    stock = Stock(fw, ui)
    s = qs.slider
    stock.send(s, POINTER_DOWN, x=100, y=210)
    stock.send(s, POINTER_UP, x=101, y=211)
    assert stock.seen == [(s.addr, POINTER_DOWN, 100, 210), (s.addr, POINTER_UP, 101, 211)]


def test_each_touch_on_the_brightness_slider_is_the_sliders_or_the_swipes_afresh(fw, st):
    ui = Ui(fw)
    qs = QuickPage(fw, ui, st)
    stock = Stock(fw, ui)
    s = qs.slider
    up, along = (102, 210 - SLIDE_PX), (100 + SLIDE_PX, 212)
    for x, y in (up, along, up, along):
        stock.seen.clear()
        stock.send(s, POINTER_DOWN, x=100, y=210)
        stock.send(s, POINTER_MOVE, x=x, y=y)
        stock.send(s, POINTER_UP, x=x, y=y)
        assert stock.seen == ([] if (x, y) == up else [
            (s.addr, POINTER_DOWN, 100, 210), (s.addr, POINTER_MOVE, *along), (s.addr, POINTER_UP, *along)])


def test_the_slider_loses_its_drag_while_the_pull_down_slides(fw, st):
    ui = Ui(fw)
    qs = QuickPage(fw, ui, st)
    stock = Stock(fw, ui)
    s = qs.slider
    stock.send(s, POINTER_DOWN, x=100, y=210)
    stock.send(s, POINTER_MOVE, x=130, y=210)
    qs.state.value = 2
    stock.send(s, POINTER_MOVE, x=140, y=210)
    assert [k for _, k, _, _ in stock.seen] == [POINTER_DOWN, POINTER_MOVE, O['EVT_POINTER_ABORT']]
    stock.send(s, POINTER_MOVE, x=150, y=210)
    assert len(stock.seen) == 3


def test_settings_brightness_slider_is_stocks_alone(fw, st):
    ui = Ui(fw)
    slider = ui.add('slider', ui.window('backlight_page'), name='slider_backlight')
    stock = Stock(fw, ui)
    stock.send(slider, POINTER_DOWN, x=100, y=210)
    assert stock.seen == [(slider.addr, POINTER_DOWN, 100, 210)] and not fw.var('quick_settings__quick', Quick).slider


def pressdown(fw):
    return C.c_int.from_address(C.addressof(fw.var('fw_ctx_g_pressdown_y', C.c_char)))


@pytest.mark.parametrize('theme, start, moved, counts', [
    (b'1', O['QS_SWIPE_Y'], SLIDE_PX, 1), (b'1', O['QS_SWIPE_STOCK'] - 1, SLIDE_PX, 1),
    (b'1', O['QS_SWIPE_Y'] - 1, SLIDE_PX, 0), (b'1', O['QS_SWIPE_Y'], SLIDE_PX - 1, 0), (b'0', O['QS_SWIPE_Y'], SLIDE_PX, 0)])
def test_classics_swipe_up_starts_above_stocks_line(fw, st, theme, start, moved, counts):
    ui = Ui(fw)
    Config(fw, THEME=theme)
    qs = QuickPage(fw, ui, st)
    stock = Stock(fw, ui)
    pressdown(fw).value = start
    stock.send(qs.dialog, POINTER_MOVE, x=100, y=start - moved)
    # counted, stock's handler sees the touch as one from its own line
    assert pressdown(fw).value == (O['QS_SWIPE_STOCK'] if counts else start)
    assert len(stock.seen) == 1


def test_a_swipe_the_slider_owns_is_not_counted(fw, st):
    ui = Ui(fw)
    Config(fw, THEME=b'1')
    qs = QuickPage(fw, ui, st)
    stock = Stock(fw, ui)
    qs.quick.slider, qs.quick.slide = qs.slider.addr, 1
    pressdown(fw).value = O['QS_SWIPE_Y']
    stock.send(qs.dialog, POINTER_MOVE, x=100, y=O['QS_SWIPE_Y'] - 2 * SLIDE_PX)
    assert pressdown(fw).value == O['QS_SWIPE_Y']


def test_a_swipe_is_counted_on_the_dialogs_own_move_only(fw, st):
    ui = Ui(fw)
    Config(fw, THEME=b'%d' % CLASSIC)
    qs = QuickPage(fw, ui, st)
    stock = Stock(fw, ui)
    pressdown(fw).value = O['QS_SWIPE_Y']
    inner = qs.slider.parent  # the view the slider sits in, under the dialog
    stock.send(inner, POINTER_MOVE, x=100, y=O['QS_SWIPE_Y'] - SLIDE_PX)
    assert pressdown(fw).value == O['QS_SWIPE_Y']  # a widget inside it: left alone, the dialog's own move counts
    stock.send(qs.dialog, POINTER_MOVE, x=100, y=O['QS_SWIPE_Y'] - SLIDE_PX)
    assert pressdown(fw).value == O['QS_SWIPE_STOCK']


@pytest.mark.parametrize('kind, dx, cancels', [
    (POINTER_MOVE, 10, 0), (POINTER_MOVE, 11, 1), (POINTER_UP, 0, 1), (O['EVT_POINTER_ABORT'], 0, 1), (EVT_CLICK, 0, 1),
    (KEY_DOWN_BEFORE, None, 1)])
def test_a_quick_settings_hold_ends_with_a_move_or_any_end(fw, st, kind, dx, cancels):
    ui = Ui(fw)
    qs = QuickPage(fw, ui, st)
    stock = Stock(fw, ui)
    icon = ui.add('image', qs.dialog)
    qs.quick.timer, qs.quick.x, qs.quick.y, qs.quick.win, qs.quick.icon = 4, 60, 60, qs.dialog.addr, icon.addr
    if dx is None:
        stock.send(icon, kind, O['KEY_CENTER'])
    else:
        stock.send(icon, kind, x=60 + dx, y=60)
    assert (qs.quick.timer, qs.quick.icon) == ((0, None) if cancels else (4, icon.addr))


def test_a_release_lets_go_of_the_pressed_quick_button(fw, st):
    ui = Ui(fw)
    qs = QuickPage(fw, ui, st)
    stock = Stock(fw, ui)
    icon = ui.add('image', qs.dialog)
    qs.quick.pressed = icon.addr
    stock.send(icon, POINTER_MOVE, x=1, y=1)
    assert qs.quick.pressed == icon.addr
    stock.send(icon, POINTER_UP, x=1, y=1)
    assert not qs.quick.pressed and [a[0] for _, a in fw.calls('widget_invalidate_force')] == [icon.addr]


def test_a_touch_reaches_stock_and_hides_the_outline_once(fw, st):
    ui = Ui(fw)
    page = ui.window('localmusic_page')
    stock = Stock(fw, ui, answer=3)
    st('center_timer').value, st('fx_timer').value = 7, 9
    down = event(O['EVT_POINTER_DOWN'], x=100, y=100)
    assert stock.touch(None, down) == 3 and stock.touched == [(0, O['EVT_POINTER_DOWN'], 100, 100)]
    assert st('touch_mode').value == 1 and st('center_timer').value == 0 and st('fx_timer').value == 0
    repainted = [a[0] for _, a in fw.calls('widget_invalidate_force')]
    assert repainted == [page.addr]
    stock.touch(None, event(O['EVT_POINTER_MOVE_BEFORE'], x=100, y=120))
    assert [a[0] for _, a in fw.calls('widget_invalidate_force')] == repainted  # already hidden


@pytest.mark.parametrize('claimed', [0, 1])
def test_a_touch_on_a_list_marks_it_touched_unless_stock_took_it(fw, st, claimed):
    ui = Ui(fw)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    fw.mock('widget_get_prop_bool', lambda w, name, default, *_: default)
    page = ui.window('localmusic_page')
    view = ui.add('scroll_view', page, (0, 30, 375, 290), 'scroll_view_localmusic')
    view.block[O['VIEW_VERTICAL']] = b'\1'  # yslidable: a list the wheel moves
    for _ in range(3):
        ui.add('button', ui.add('list_item', view, (0, 0, 375, 70)))
    stock = Stock(fw, ui, answer=claimed)
    stock.touch(None, event(O['EVT_POINTER_DOWN'], x=100, y=100))
    # the list draws its touch look, the same touch going on to stock's tap and drag
    assert view.props.get('_ringnav_touch', 0) == (0 if claimed else 1)
    assert (view.addr in [a[0] for _, a in fw.calls('widget_invalidate_force')]) == (not claimed)


def test_a_touch_cancels_a_pending_untouch(fw, st):
    ui = Ui(fw)
    page = ui.window('localmusic_page')
    stock = Stock(fw, ui)
    st('touch_mode').value, st('untouch_timer').value = 1, 6
    stock.touch(None, event(O['EVT_POINTER_DOWN'], x=1, y=100))
    assert st('untouch_timer').value == 0 and st('touch_mode').value == 1
    assert [a[0] for _, a in fw.calls('timer_remove')][:1] == [6] and fw.calls('widget_invalidate_force')[0][1][0] == page.addr


def test_untouch_brings_the_outline_back(fw, st):
    ui = Ui(fw)
    page = ui.window('localmusic_page')
    st('touch_mode').value, st('untouch_timer').value = 1, 6
    assert fw.fn('untouch', C.c_int, C.c_void_p)(None) == 0
    assert (st('touch_mode').value, st('untouch_timer').value) == (0, 0)
    assert [a[0] for _, a in fw.calls('widget_invalidate_force')] == [page.addr]


@pytest.mark.parametrize('name, at, blurs', [('search_edit', (40, 10), 1), ('search_edit', (75, 10), 0), ('search_edit', (40, 35), 0),
                                             ('other_edit', (40, 10), 0)])
def test_t9s_chevron_goes_back_before_the_box_blurs(fw, st, name, at, blurs):
    ui = Ui(fw)
    page = ui.window('search_page')
    back = ui.add('image', page, (30, 0, 40, 30))
    edit = ui.add('edit', page, (72, 2, 244, 27), name)
    st('t9_back', C.c_void_p).value = back.addr
    im = C.create_string_buffer(0x20)
    C.c_void_p.from_address(C.addressof(im) + O['IM_WIDGET']).value = edit.addr
    fw.mock('input_method', lambda *_: C.addressof(im))
    stock = Stock(fw, ui)
    stock.touch(None, event(O['EVT_POINTER_DOWN'], x=at[0], y=at[1]))
    assert [a[:2] for _, a in fw.calls('widget_set_focused')] == ([(edit.addr, 0)] if blurs else [])
    assert len(fw.calls('input_method_request')) == blurs and len(stock.touched) == 1


class Scrub:
    """Now Playing after a paused seek: the settle wait running, its slider at (20, 200, 335, 30)."""
    def __init__(self, fw, ui, st, status):
        page = ui.window('playing_page')
        self.slider = ui.add('slider', page, (20, 200, 335, 30))
        st('np_slider', C.c_void_p).value = self.slider.addr
        st('settle_timer').value, st('np_press').value = 8, 5
        fw.mock('mclGetPlayStatus', lambda *_: status)


@pytest.mark.parametrize('status, at, keeps', [(3, (100, 100), 1), (3, (100, 210), 0), (1, (100, 100), 0)])
def test_a_swipe_keeps_a_paused_seeks_preview(fw, st, status, at, keeps):
    ui = Ui(fw)
    Scrub(fw, ui, st, status)
    stock = Stock(fw, ui)
    stock.touch(None, event(O['EVT_POINTER_DOWN'], x=at[0], y=at[1]))
    # off the slider while paused the seek waits on; on it, or playing, the wait ends as any scrub's
    assert st('np_press').value == 0 and st('settle_timer').value == (8 if keeps else 0)


# The rows' layouts: stock's default row layouter with ours in its slot, and the settings lists'.
VTABLE, LIST_LAYOUT = O['DEFAULT_LAYOUT_VTABLE'], O['LIST_VIEW_LAYOUT']
MARGIN, SPACING = 8, 6


@pytest.fixture
def stand_in():
    """place(address, bytes): stock's memory at a fixed address, its page made executable for stand-in code; put
    back after the test, as conftest's map outlives a load."""
    saved = []
    def place(address, data):
        claim(address)
        saved.append((address, C.string_at(address, len(data))))
        C.memmove(address, data, len(data))
    yield place
    for address, data in reversed(saved):
        C.memmove(address, data, len(data))


def logger(log, result=0):
    """x86-64: its first two arguments into log[0] and log[1], then result."""
    return (b'\x48\xb8' + struct.pack('<Q', C.addressof(log)) + bytes.fromhex('488938 48897008') +
            b'\xb8' + struct.pack('<i', result) + b'\xc3')


@pytest.fixture
def default_layout(stand_in):
    """Stock's default row layouter: its vtable's third slot a stand-in logging (layout, row) and returning 4."""
    log = (C.c_uint64 * 2)()
    code = VTABLE + 0x100
    stand_in(code, logger(log, 4))
    stand_in(VTABLE, struct.pack('<8I', *(0x5f0000 + 4 * i for i in range(8))))
    stand_in(VTABLE + 8, struct.pack('<I', code))
    return log


def layout():
    lay = C.create_string_buffer(0x40)
    struct.pack_into('<B', lay, O['DEFAULT_LAYOUT_X_MARGIN'], MARGIN)
    struct.pack_into('<B', lay, O['DEFAULT_LAYOUT_SPACING'], SPACING)
    return lay


class Rows:
    """A list's rows in a window, laid out by compact_row_layout."""
    def __init__(self, fw, ui, st, geometry, window='localmusic_page', geom='GEOM_IPOD', theme=b'0'):
        names, self.rows = geometry
        self.names = names
        Config(fw, THEME=theme)
        st('settings_read').value = 0  # read again: a test may lay out under two themes
        st('geom').value = names[geom]
        fw.mock('tk_str_start_with', lambda s, p, *_: C.string_at(s).startswith(C.string_at(p)))
        self.ui, self.fw = ui, fw
        self.view = ui.add('scroll_view', ui.window(window), (0, 30, 375, 290))
        self.lay = layout()
        self.run = fw.fn('row_layout__compact_row_layout', C.c_int, C.c_void_p, C.c_void_p)
        self.theme = next(t for t in THEMES if t['index'] == int(theme))

    def row(self, h, *children):
        """A row h high holding children: (kind, box, name) each, a 'view' kind with its own (kind, box, name) list."""
        item = self.ui.add('list_item', self.view, (0, 0, 375, h))
        for kind, box, name, *inner in children:
            w = self.ui.add(kind, item, box, name)
            for k, b, n in (inner[0] if inner else ()):
                self.ui.add(k, w, b, n)
        return item

    def __call__(self, item):
        return self.run(C.addressof(self.lay), item.addr)


ICON = ('image', (MARGIN, 10, 52, 52), 'img_icon')


def test_a_rows_title_takes_the_width_its_siblings_leave(fw, st, geometry, default_layout):
    ui = Ui(fw)
    rows = Rows(fw, ui, st, geometry)
    item = rows.row(72, ICON, ('hscroll_label', (66, 0, 200, 72), 'title'))
    title = item.children[1]
    assert rows(item) == 4 and list(default_layout) == [C.addressof(rows.lay), item.addr]  # then stock lays it out
    assert title.box[2] == 375 - 2 * MARGIN - (52 + SPACING)
    assert fw.calls('hscroll_label_set_only_focus')[-1][1][:2] == (title.addr, 1)  # the ellipsis, not stock's scroll
    item.children[0].visible = 0
    rows(item)
    assert title.box[2] == 375 - 2 * MARGIN  # a hidden sibling leaves its width


def test_a_drill_rows_title_ends_clear_of_the_chevron(fw, st, geometry, default_layout):
    ui = Ui(fw)
    after_icon = ('hscroll_label', (MARGIN + 52 + SPACING, 0, 200, 72), 'title')  # where stock's layout puts it
    plain = Rows(fw, ui, st, geometry)
    a = plain.row(72, ICON, after_icon)
    plain(a)
    drill = Rows(fw, ui, st, geometry, window='home_page')  # DRILL: its rows open lists, with no stock list_into
    b = drill.row(72, ICON, after_icon)
    drill(b)
    right = [r.children[1].box[0] + r.children[1].box[2] for r in (a, b)]
    assert right[0] == 375 - MARGIN  # a plain row's title runs to the margin
    # a drill row's ends a spacing short of the drawn chevron, whose left edge is CHEVRON_W from the row's right
    # edge (docs/internals.md), as a title ends before a stock img_into
    assert right[1] + SPACING == 375 - O['CHEVRON_W']


TWO_LINES = [('hscroll_label', (0, 0, 200, 16), 'title'), ('hscroll_label', (0, 16, 200, 16), 'artist')]


# Classic's rows, and Compact's on its own set, Classic's numbers (a base for card themes)
CLASSIC_ROWS = pytest.mark.parametrize('geom, theme', [('GEOM_CLASSIC_LIGHT', b'1'), ('GEOM_COMPACT', b'4')])


@CLASSIC_ROWS
def test_classics_one_line_row_hides_its_art_and_second_line(fw, st, geometry, default_layout, geom, theme):
    ui = Ui(fw)
    rows = Rows(fw, ui, st, geometry, geom=geom, theme=theme)
    pitch = rows.rows['boot_values'][rows.names[geom]][rows.names['G_PITCH']]
    text_x = rows.rows['geom_vals'][rows.names[geom]][rows.names['V_TEXT_X']]
    item = rows.row(pitch, ICON, ('image', (66, 0, 20, 20), 'img_playing'), ('image', (90, 0, 26, 26), 'img_choice0'),
                    ('view', (MARGIN, 0, 200, pitch), 'view_info', TWO_LINES))
    text = item.children[3]
    title, second = text.children
    rows(item)
    assert [c.visible for c in item.children] == [0, 0, 1, 1]  # stock's choice box stays
    assert (title.visible, second.visible) == (1, 0)
    width = 375 - 2 * MARGIN - (26 + SPACING)
    # text leading the row moves to the set's inset, its right edge kept
    assert text.box[0] == text_x and text.box[0] + text.box[2] == MARGIN + width
    assert title.box[2] == width - title.box[0]


@CLASSIC_ROWS
def test_classics_two_line_row_without_art_ends_its_text_at_the_themes_column(fw, st, geometry, default_layout, geom, theme):
    ui = Ui(fw)
    rows = Rows(fw, ui, st, geometry, geom=geom, theme=theme)
    text_x = rows.rows['geom_vals'][rows.names[geom]][rows.names['V_TEXT_X']]
    item = rows.row(52, ('image', (MARGIN, 0, 0, 52), 'img_icon'), ('view', (MARGIN, 0, 300, 52), 'view_info', TWO_LINES))
    with_chevron = rows.row(52, ('image', (MARGIN, 0, 0, 52), 'img_icon'), ('view', (MARGIN, 0, 300, 52), 'view_info', TWO_LINES),
                            ('image', (300, 0, 58, 52), 'img_into'))
    with_chevron.children[2].props['image'] = b'list_into'
    rows(item)
    rows(with_chevron)
    text = item.children[1]
    title, second = text.children
    assert not item.children[0].visible and second.visible  # the two lines stay
    # the text's box on screen, hscroll_label's 2 px margin past the theme's column
    assert (text.box[0], text.box[0] + text.box[2]) == (text_x, rows.theme['row_text_end'] + 2)
    assert title.box[2] == second.box[2] == text.box[2]
    # a chevron's row ends its text where an art row's does
    other = with_chevron.children[1]
    assert other.box[0] + other.box[2] == rows.theme['art_text_end'] + 2


@CLASSIC_ROWS
def test_classics_one_line_row_with_stocks_chevron_ends_its_text_where_an_art_rows_does(fw, st, geometry, default_layout, geom, theme):
    """Library's Artists, Composers and Genres: the name ran out 29 px short, before stock's 50 px img_into."""
    ui = Ui(fw)
    rows = Rows(fw, ui, st, geometry, geom=geom, theme=theme)
    pitch = rows.rows['boot_values'][rows.names[geom]][rows.names['G_PITCH']]
    text_x = rows.rows['geom_vals'][rows.names[geom]][rows.names['V_TEXT_X']]
    item = rows.row(pitch, ('image', (MARGIN, 0, 26, pitch), 'img_choice'), ('image', (MARGIN, 0, 0, pitch), 'img_icon'),
                    ('hscroll_label', (MARGIN, 0, 200, pitch), 'scrlabel_name'), ('image', (300, 0, 50, pitch), 'img_into'))
    item.box = (20, 0, 335, pitch)  # stock's button in the row, at text_x
    choice, icon, title, into = item.children
    choice.visible = icon.visible = 0
    into.props['image'] = b'list_into'
    rows(item)
    assert (20 + title.box[0], 20 + title.box[0] + title.box[2]) == (text_x, rows.theme['art_text_end'] + 2)
    choice.visible = 1  # multi-select: stock's places
    title.box = (MARGIN + 26 + SPACING, 0, 200, pitch)
    rows(item)
    assert title.box[0] + title.box[2] == 335 - MARGIN - 50 - SPACING


@pytest.mark.parametrize('geom, theme, moves', [('GEOM_COMPACT', b'4', True), ('GEOM_CLASSIC_LIGHT', b'1', False),
                                                ('GEOM_CLASSIC_LIGHT', b'3', False), ('GEOM_IPOD', b'2', False),
                                                ('GEOM_IPOD', b'0', False)])
@pytest.mark.parametrize('kind', ['one line', 'art'])
def test_compacts_rows_put_stocks_chevron_where_local_musics_sits(fw, st, geometry, default_layout, geom, theme, moves, kind):
    """Artists, Folder (one line) and Albums (an art row): stock flows img_into after the text's box, which Compact's
    columns end, so their `>` sat at 354, 368 (cut at the screen's edge) and 360. Under Compact it goes where Local
    Music's is, its glyph (x 20 of the image) at 322; the other themes keep stock's place."""
    ui = Ui(fw)
    rows = Rows(fw, ui, st, geometry, geom=geom, theme=theme)
    pitch = rows.rows['boot_values'][rows.names[geom]][rows.names['G_PITCH']]
    h = pitch if kind == 'one line' else 52
    text = ('hscroll_label', (MARGIN, 0, 200, h), 'scrlabel_name') if kind == 'one line' else \
        ('view', (66, 0, 200, h), 'view_info', TWO_LINES)
    item = rows.row(h, ('image', (MARGIN, 0, 52, h), 'img_icon'), text, ('image', (314, 0, 50, h), 'img_into'))
    item.box = (20, 0, 335, h)  # stock's button in each row these layouts serve, in a 375 px list
    into = item.children[-1]
    into.props['image'] = b'list_into'
    rows(item)
    assert into.box == ((302 - 20) if moves else 314, 0, 50, h)


@CLASSIC_ROWS
def test_classics_art_row_puts_cover_and_text_on_the_themes_columns(fw, st, geometry, default_layout, geom, theme):
    ui = Ui(fw)
    rows = Rows(fw, ui, st, geometry, geom=geom, theme=theme)
    item = rows.row(52, ('image', (MARGIN, 0, 52, 52), 'img_icon'), ('view', (66, 0, 300, 52), 'view_info',
                    [('hscroll_label', (0, 0, 200, 26), 'title'), ('view', (0, 26, 151, 26), 'meta')]))
    meta_label = ui.add('hscroll_label', item.children[1].children[1], (0, 0, 151, 26))
    rows(item)
    art, text = item.children
    t = rows.theme
    assert art.box[0] == t['art_x'] and text.box[0] == t['art_text_x'] - 2
    assert text.box[0] + text.box[2] == t['art_text_end'] + 2
    # stock's 151 px second line takes the text's width, as the title does
    title, meta = text.children
    assert title.box[2] == meta.box[2] == meta_label.box[2] == text.box[2]
    # the second line takes the theme's muted colour where it has a meta face (Classic), the title keeps its style's
    meta_face = bool(t['font[ROLE_META]'] or t['font_px[ROLE_META]'])
    assert ('style:normal:text_color' in meta_label.props) == meta_face == (theme == b'1') and 'style:normal:text_color' not in title.props


def test_an_art_row_with_stocks_choice_box_keeps_stocks_places(fw, st, geometry, default_layout):
    ui = Ui(fw)
    rows = Rows(fw, ui, st, geometry, geom='GEOM_CLASSIC_LIGHT', theme=b'1')
    item = rows.row(52, ('image', (MARGIN, 0, 26, 52), 'img_choice0'), ('image', (40, 0, 52, 52), 'img_icon'),
                    ('view', (100, 0, 200, 52), 'view_info', TWO_LINES))
    rows(item)
    assert [c.box[0] for c in item.children] == [MARGIN, 40, 100]


def test_a_rows_second_line_takes_the_meta_grey_once_where_the_theme_has_a_meta_face(fw, st, geometry, default_layout):
    for theme, grey in ((b'1', True), (b'0', False)):
        ui = Ui(fw)
        rows = Rows(fw, ui, st, geometry, theme=theme)
        item = rows.row(72, ('view', (MARGIN, 0, 300, 72), 'view_info', TWO_LINES))
        rows(item)
        second = item.children[0].children[1]
        assert ('style:normal:text_color' in second.props) == grey
        if grey:
            second.props['style:normal:text_color'] = 0
            rows(item)  # already in its face: left as it is
            assert second.props['style:normal:text_color'] == 0


def test_a_playlist_row_keeps_its_own_places(fw, st, geometry, default_layout):
    ui = Ui(fw)
    rows = Rows(fw, ui, st, geometry, geom='GEOM_CLASSIC_LIGHT', theme=b'%d' % CLASSIC)
    h = rows.theme['page_detail']  # pl_row's height: a name over its count
    def playlist(trailing, image):
        item = rows.row(h)
        item.props['_pl_row'] = 1
        button = ui.add('button', item, (0, 0, 375, h))
        mark = ui.add('image', button, (280, 10, 40, 32), trailing)  # stock's own place
        mark.props['image'] = image
        info = ui.add('view', button, (72, 0, 200, h), 'view_info')
        for y in (0, 26):
            ui.add('hscroll_label', info, (0, y, 200, 26))
        return button, mark, info
    dots, tick = playlist('img_more0', b'unselect'), playlist('img_choice0', b'mulselect')  # the list's, a picker's
    for button, _, _ in (dots, tick):
        assert rows(button) == 0
    assert list(default_layout) == [0, 0]  # stock's layout never runs
    for button, mark, info in (dots, tick):
        name, count = info.children
        assert (mark.box[1], mark.box[3]) == (0, h) and mark.box[0] + mark.box[2] <= 375  # the row's height, in it
        assert info.box[0] + info.box[2] <= mark.box[0]  # the text ends clear of it
        assert name.box[1] < count.box[1] and name.box[2] == count.box[2] == info.box[2]
    # the dots and a picker's mark share one column, centred on the tick
    assert dots[1].box[0] + dots[1].box[2] / 2 == tick[1].box[0] + tick[1].box[2] / 2
    assert tick[1].props['image'] == b'select'  # stock's disc drawn as a picker's tick
    # the selected row's chevron shows in the dots' place: the text ends clear of it too
    assert dots[2].box[0] + dots[2].box[2] <= 375 - O['CHEVRON_W']


def test_a_row_of_choice_boxes_alone_is_stocks(fw, st, geometry, default_layout):
    ui = Ui(fw)
    rows = Rows(fw, ui, st, geometry, geom='GEOM_CLASSIC_LIGHT', theme=b'1')
    item = rows.row(52, ('image', (MARGIN, 0, 26, 52), 'img_choice0'), ('image', (40, 0, 26, 52), 'img_choice1'))
    assert rows(item) == 4 and [c.visible for c in item.children] == [1, 1] and [c.box[0] for c in item.children] == [MARGIN, 40]


def test_a_row_with_no_title_is_stocks(fw, st, geometry, default_layout):
    ui = Ui(fw)
    rows = Rows(fw, ui, st, geometry, geom='GEOM_CLASSIC_LIGHT', theme=b'1')
    item = rows.row(32, ICON, ('label', (66, 0, 200, 32), 'label'))
    assert rows(item) == 4 and [c.visible for c in item.children] == [1, 1] and item.children[1].box == (66, 0, 200, 32)


def layout_of(row):
    """A row with stock's children layout object at W_CHILDREN_LAYOUT."""
    lay = C.create_string_buffer(0x40)
    C.c_void_p.from_address(row.addr + O['W_CHILDREN_LAYOUT']).value = C.addressof(lay)
    return lay


def test_a_compact_rows_layout_is_stocks_with_ours_in_its_slot(fw, default_layout):
    ui = Ui(fw)
    rows = [ui.add('list_item', ui.window('localmusic_page')) for _ in range(2)]
    lays = [layout_of(r) for r in rows]
    install = fw.fn('compact_set_row_layout', C.c_int, C.c_void_p, C.c_char_p)
    assert [install(r.addr, b'default(h=72)') for r in rows] == [0, 0]
    vtables = [C.c_void_p.from_buffer(lay, O['CHILDREN_LAYOUT_VTABLE']).value or 0 for lay in lays]
    assert vtables[0] == vtables[1]  # one table, made once
    entries = list((C.c_uint * 8).from_address(vtables[0]))
    ours = C.cast(fw.lib.row_layout__compact_row_layout, C.c_void_p).value or 0
    assert entries == [0x5f0000 + 4 * i if i != 2 else ours & 0xffffffff for i in range(8)]
    assert [C.string_at(a[1]) for _, a in fw.calls('widget_set_children_layout')] == [b'default(h=72)'] * 2


def test_a_row_stock_refused_a_layout_keeps_its_own(fw, default_layout):
    ui = Ui(fw)
    row = ui.add('list_item', ui.window('localmusic_page'))
    lay = layout_of(row)
    fw.mock('widget_set_children_layout', lambda *_: 3)
    assert fw.fn('compact_set_row_layout', C.c_int, C.c_void_p, C.c_char_p)(row.addr, b'x') == 3
    assert not C.c_void_p.from_buffer(lay, O['CHILDREN_LAYOUT_VTABLE']).value


@pytest.mark.parametrize('geom, ours', [('GEOM_IPOD', 0), ('GEOM_CLASSIC_LIGHT', 1)])
def test_stocks_table_rows_take_ours_only_under_a_set_that_repitches_them(fw, st, geometry, default_layout, geom, ours):
    names, _ = geometry
    st('geom').value = names[geom]
    ui = Ui(fw)
    row = ui.add('list_item', ui.window('localmusic_page'))
    lay = layout_of(row)
    assert fw.fn('stock_set_row_layout', C.c_int, C.c_void_p, C.c_char_p)(row.addr, b'x') == 0
    assert bool(C.c_void_p.from_buffer(lay, O['CHILDREN_LAYOUT_VTABLE']).value) == bool(ours)


@pytest.mark.parametrize('geom', ['GEOM_IPOD', 'GEOM_CLASSIC_LIGHT'])
def test_queues_label_goes_to_the_sets_text_inset(fw, st, geometry, geom):
    names, rows_ = geometry
    st('geom').value = names[geom]
    Config(fw, THEME=b'1' if geom != 'GEOM_IPOD' else b'0')
    ui = Ui(fw)
    button = ui.add('button', ui.window('playlist_page'), (O['SET_STOCK_X'], 0, 335, 70))
    label = ui.add('hscroll_label', button, (10, 0, 260, 70))
    other = ui.add('hscroll_label', button, (72, 0, 200, 70))
    text = fw.fn('stock_row_text', C.c_int, C.c_void_p, C.c_char_p)
    assert text(label.addr, b'Queue') == 0 and text(other.addr, b'Song') == 0
    assert (label.text, other.text) == ('Queue', 'Song')
    if geom == 'GEOM_IPOD':
        assert label.box == (10, 0, 260, 70) and 'style:normal:font_name' not in label.props
    else:
        inset = rows_['geom_vals'][names[geom]][names['V_TEXT_X']]
        assert button.box[0] + label.box[0] == inset and label.box[0] + label.box[2] == 10 + 260  # its right edge kept
        assert other.box == (72, 0, 200, 70) and 'style:normal:font_name' in label.props


@pytest.mark.parametrize('geom', ['GEOM_IPOD', 'GEOM_CLASSIC_LIGHT'])
def test_the_playing_rows_red_keeps_its_colour_under_a_repitched_set(fw, st, geometry, geom):
    names, _ = geometry
    st('geom').value = names[geom]
    ui = Ui(fw)
    playing, other = (ui.add('hscroll_label', ui.window('playlist_page')) for _ in range(2))
    style = fw.fn('stock_row_style', C.c_int, C.c_void_p, C.c_char_p)
    playing.text, other.text = 'Song', 'Other'
    style(playing.addr, b's_scrlabel_red24l')
    style(other.addr, b's_scrlabel_white24l')
    assert (playing.props['style'], other.props['style']) == ('s_scrlabel_red24l', 's_scrlabel_white24l')
    assert (playing.text, other.text) == ('▶ Song', 'Other')
    if geom == 'GEOM_IPOD':
        assert 'style:normal:text_color' not in playing.props
        return
    red = O['STOCK_RED']
    colour = 'style:normal:text_color'
    assert playing.props[colour] == C.c_int(0xff000000 | (red & 255) << 16 | red & 0xff00 | red >> 16).value
    # every bind writes its colour: another row's is set too, not the red, and a reused row loses the red
    assert colour in other.props and other.props[colour] != playing.props[colour]
    style(playing.addr, b's_scrlabel_white24l')
    assert playing.props[colour] == other.props[colour]


@pytest.mark.parametrize('geom', ['GEOM_IPOD', 'GEOM_CLASSIC_LIGHT'])
def test_mores_speed_row_keeps_stocks_height_its_labels_before_the_buttons(fw, st, geometry, geom):
    names, rows_ = geometry
    st('geom').value = names[geom]
    Config(fw, THEME=b'1' if geom != 'GEOM_IPOD' else b'0')
    ui = Ui(fw)
    win = ui.window('playmore_page')
    row = ui.add('list_item', ui.add('scroll_view', win), (0, 0, 375, 32))
    button = ui.add('button', row, (O['SET_STOCK_X'], 0, 335, 70))
    icon = ui.add('image', button, (10, 9, O['SET_STOCK_ICON'], 52))
    speed = ui.add('hscroll_label', button, (72, 5, 120, 30))
    value = ui.add('hscroll_label', button, (72, 40, 120, 20))
    first = ui.add('image', button, (160, 5, 42, 61), 'img_forward_0')
    fw.fn('stock_more_speed', None, C.c_void_p)(win.addr)
    if geom == 'GEOM_IPOD':
        assert row.box[3] == 32 and icon.visible and speed.box == (72, 5, 120, 30)
        return
    inset = rows_['geom_vals'][names[geom]][names['V_TEXT_X']]
    assert row.box[3] == O['SET_STOCK_ROW'] and not icon.visible
    assert button.box[0] + speed.box[0] == inset and speed.box[0] + speed.box[2] == first.box[0] - 2
    assert value.box[0] == speed.box[0] and value.box[1] > speed.box[1] + speed.box[3] - 1
    assert all('style:normal:font_name' in w.props for w in (speed, value))


# The settings lists (docs/ipod.md#settings): stock's 78 px rows of a 335 x 70 button at x 20, mapped to the set's.
SET_X, SET_W, STOCK_ROW, STOCK_BODY = O['SET_STOCK_X'], O['SET_STOCK_W'], O['SET_STOCK_ROW'], O['SET_STOCK_BODY']
SET_EDGE, SET_TEXT_X, SET_ICON_X, SET_GAP = O['SET_EDGE'], O['SET_TEXT_X'], O['SET_ICON_X'], O['SET_GAP']


class SettingsList:
    """A settings page's list_view (its asset's default_item_height the set's settings row) and scroll view, laid out
    by ipod_list_layout around a stand-in for stock's list layouter, which notes the list's item_height it saw."""
    def __init__(self, fw, ui, st, geometry, stand_in, geom='GEOM_IPOD', theme=b'0', view='scroll_view_wireless',
                 item_height=None, row_height=0, window='wireless_page'):
        names, rows = geometry
        Config(fw, THEME=theme)
        st('geom').value = names[geom]
        self.g = {n: rows['geom_vals'][names[geom]][names[n]] for n in ('V_SET_ROW', 'V_SET_ICON', 'V_STREAM_ROW', 'V_TEXT_X')}
        self.ui, self.fw = ui, fw
        self.win = ui.window(window)
        self.list = ui.add('list_view', self.win, (0, 30, 375, 290))
        struct.pack_into('<ii', self.list.block, O['ROW_HEIGHT'], row_height,
                         self.g['V_SET_ROW'] if item_height is None else item_height)
        self.view = ui.add('scroll_view', self.list, (0, 0, 375, 290), view)
        self.seen = (C.c_int * 1)(-1)
        code = (b'\xa1' + struct.pack('<Q', self.list.addr + O['ROW_HEIGHT']) + b'\xa3' + struct.pack('<Q', C.addressof(self.seen)) +
                b'\xb8' + struct.pack('<i', 6) + b'\xc3')  # mov eax, [item_height]; mov [seen], eax; mov eax, 6; ret
        stand_in(LIST_LAYOUT, code)
        self.run = fw.fn('ipod_list_layout', C.c_int, C.c_void_p, C.c_void_p)

    def row(self, *children, button=(SET_X, 0, SET_W, STOCK_BODY), h=STOCK_ROW, kind='button'):
        """A stock row: list_item > button > children, each (kind, box, name, image)."""
        item = self.ui.add('list_item', self.view, (0, 0, 375, h))
        b = self.ui.add(kind, item, button)
        for k, box, name, *image in children:
            w = self.ui.add(k, b, box, name)
            if image:
                w.props['image'] = image[0]
        return item

    def __call__(self):
        assert self.run(None, self.view.addr) == 6  # stock's answer
        return self.seen[0]


STOCK_ICON = ('image', (10, 9, O['SET_STOCK_ICON'], 52), 'icon', b'system_wifi')
STOCK_LABEL = ('hscroll_label', (72, 0, 260, STOCK_BODY), 'label')
STOCK_INTO = ('image', (276, 10, 50, 50), 'into', b'list_into')


def centre(box):
    return box[1] + box[3] / 2


def test_a_settings_row_takes_the_sets_height_icon_text_and_trailing_columns(fw, st, geometry, stand_in):
    ui = Ui(fw)
    lst = SettingsList(fw, ui, st, geometry, stand_in)
    item = lst.row(STOCK_ICON, STOCK_LABEL, STOCK_INTO)
    assert lst() == 0
    row_h, icon_px = lst.g['V_SET_ROW'], lst.g['V_SET_ICON']
    button, (icon, label, into) = item.children[0], item.children[0].children
    assert item.box[3] == row_h and button.box == (0, 0, 375, row_h)  # the button spans the row
    assert icon.box == (SET_ICON_X, (row_h - icon_px) // 2, icon_px, icon_px)
    assert [a[1] for _, a in fw.calls('image_set_draw_type')] == [O['IMAGE_DRAW_SCALE_DOWN']]
    assert label.box[0] == icon.box[0] + icon_px + SET_GAP and (label.box[1], label.box[3]) == (0, row_h)  # full height fills
    assert into.box[0] == 302 and centre(into.box) == row_h / 2  # the lists' column (Local Music's); shorter: its centre kept
    assert label.box[0] + label.box[2] <= 375 - SET_TEXT_X


def test_a_settings_row_is_mapped_once(fw, st, geometry, stand_in):
    ui = Ui(fw)
    lst = SettingsList(fw, ui, st, geometry, stand_in)
    item = lst.row(STOCK_ICON, STOCK_LABEL, STOCK_INTO)
    lst()
    boxes = [c.box for c in item.children[0].children]
    lst()
    assert [c.box for c in item.children[0].children] == boxes


def test_a_hidden_row_is_mapped_after_it_shows(fw, st, geometry, stand_in):
    ui = Ui(fw)
    lst = SettingsList(fw, ui, st, geometry, stand_in)
    item = lst.row(STOCK_ICON, STOCK_LABEL, STOCK_INTO)
    item.visible = 0
    lst()
    assert item.box[3] == lst.g['V_SET_ROW'] and item.children[0].box == (SET_X, 0, SET_W, STOCK_BODY)  # stock skips it
    item.visible = 1
    lst()
    assert item.children[0].box == (0, 0, 375, lst.g['V_SET_ROW'])


@pytest.mark.parametrize('geom', ['GEOM_IPOD', 'GEOM_CLASSIC_LIGHT'])
def test_stocks_rows_at_stocks_pitch_centre_their_button_in_the_row(fw, st, geometry, stand_in, geom):
    # More and Update Library under Minimal and Modern: stock's 70 px button in the 78 px row the selection fills
    ui = Ui(fw)
    lst = SettingsList(fw, ui, st, geometry, stand_in, geom=geom, theme=b'1' if geom != 'GEOM_IPOD' else b'0', item_height=STOCK_ROW)
    item = lst.row(STOCK_ICON, STOCK_LABEL)
    speed = lst.row(STOCK_LABEL, ('image', (160, 5, 42, 61), 'img_forward_0'))  # More's speed row: its buttons fill it already
    lst()
    lst()  # once
    y = (STOCK_ROW - STOCK_BODY) // 2 if geom == 'GEOM_IPOD' else 0  # Classic re-pitches its rows
    assert item.children[0].box == (SET_X, y, SET_W, STOCK_BODY) and speed.children[0].box[1] == 0


def test_rows_another_builder_made_keep_their_own(fw, st, geometry, stand_in):
    ui = Ui(fw)
    lst = SettingsList(fw, ui, st, geometry, stand_in)
    wide = lst.row(STOCK_LABEL, button=(0, 0, 375, STOCK_BODY))
    tall = lst.row(STOCK_LABEL, h=90)
    view_row = lst.row(STOCK_LABEL, kind='view')
    speed = lst.row(STOCK_LABEL, ('image', (160, 5, 42, 61), 'img_forward_0'))  # More's speed row: stock_more_speed's
    lst()
    assert [r.box[3] for r in (wide, tall, view_row, speed)] == [STOCK_ROW, 90, STOCK_ROW, STOCK_ROW]
    assert [r.children[0].box[0] for r in (wide, view_row, speed)] == [0, SET_X, SET_X]
    assert tall.children[0].box == (0, 0, 375, 90)  # a stock button in a taller row: mapped at the row's own height


@pytest.mark.parametrize('geom, theme, doubles', [
    ('GEOM_IPOD', MINIMAL, False),  # SET_ROW's 68 px rows hold a title over a detail line
    ('GEOM_CLASSIC_LIGHT', CLASSIC, True)])  # Classic Light's 32 px settings rows (theme.xml) don't
def test_a_detail_line_doubles_a_short_row(fw, st, geometry, stand_in, geom, theme, doubles):
    ui = Ui(fw)
    lst = SettingsList(fw, ui, st, geometry, stand_in, geom=geom, theme=b'%d' % theme)
    detail = lst.row(('hscroll_label', (72, 5, 260, 30), 'name'), ('hscroll_label', (72, STOCK_BODY // 2, 260, 30), 'quality'))
    single = lst.row(('hscroll_label', (72, 5, 260, 30), 'name'))
    lst()
    row = lst.g['V_SET_ROW']
    # a row too short for stock's detail line (Bluetooth's Quality) takes two rows' height, or it would run into
    # the next row; a row with no detail line keeps the set's
    assert (detail.box[3], single.box[3]) == ((2 * row if doubles else row), row)


@CLASSIC_ROWS
def test_classics_rows_drop_their_icons_and_keep_a_pickers_mark(fw, st, geometry, stand_in, geom, theme):
    ui = Ui(fw)
    lst = SettingsList(fw, ui, st, geometry, stand_in, geom=geom, theme=theme)
    assert lst.g['V_SET_ICON'] == 0
    plain = lst.row(STOCK_ICON, STOCK_LABEL, STOCK_INTO)
    device = lst.row(('image', (10, 10, 50, 50), 'device', b'bt_headset'), STOCK_LABEL)
    picker = lst.row(('image', (10, 9, 52, 52), 'mark', b'select'), STOCK_LABEL)
    lst()
    row = lst.g['V_SET_ROW']
    icon, label, into = plain.children[0].children
    assert not icon.visible and label.box[0] == SET_TEXT_X and centre(into.box) == row / 2
    assert not device.children[0].children[0].visible and device.children[0].children[1].box[0] == SET_TEXT_X
    mark = picker.children[0].children[0]
    assert mark.visible and mark.box == (375 - SET_EDGE - 50, 0, 50, row)  # in the column of stock's own marks


@pytest.mark.parametrize('geom, theme, moves', [('GEOM_COMPACT', b'4', True), ('GEOM_CLASSIC_LIGHT', b'1', False),
                                                ('GEOM_IPOD', b'2', True), ('GEOM_IPOD', b'0', True)])
def test_settings_rows_put_stocks_chevron_in_the_lists_column(fw, st, geometry, stand_in, geom, theme, moves):
    """Playback, System and Display: the trailing column ends SET_EDGE from the row's edge, its 50 px box at 301, a
    pixel left of the lists' `>` (Compact's chevron_x 302, the card themes' base, and Local Music's 302 in Minimal and
    Modern). Stock's list_into goes there, stock's row's and list_row_core's alike, and a switch keeps the trailing
    column; Classic (chevron_sel) keeps it too."""
    ui = Ui(fw)
    lst = SettingsList(fw, ui, st, geometry, stand_in, geom=geom, theme=theme)
    rows = [lst.row(STOCK_LABEL, STOCK_INTO), lst.row(STOCK_LABEL, ('image', (282, 0, 50, STOCK_BODY), 'into', b'list_into')),
            lst.row(STOCK_LABEL, ('image', (282, 0, 50, STOCK_BODY), '_setting_switch', b'switch_on'))]
    lst()
    lst()  # once
    trail = 375 - SET_EDGE - 50
    assert [r.children[0].children[1].box[0] for r in rows] == [302 if moves else trail] * 2 + [trail]


def test_an_icon_sized_image_goes_wherever_it_sits_in_a_set_without_icons(fw, st, geometry, stand_in):
    ui = Ui(fw)
    lst = SettingsList(fw, ui, st, geometry, stand_in, geom='GEOM_CLASSIC_LIGHT', theme=b'1')
    item = lst.row(STOCK_LABEL, ('image', (200, 9, O['SET_STOCK_ICON'], 52), 'badge', b'bt_codec'))
    lst()
    label, badge = item.children[0].children
    assert not badge.visible and label.visible


# Stock's More rows' kinds (PLAYMORE_ROWS), out of index order here, so a row's kind is not its place
MORE_KINDS = [6, 0, 3, 7, 2, 5, 1, 4]


@pytest.mark.parametrize('theme, geom, count, marks', [
    (CLASSIC, 'GEOM_CLASSIC_LIGHT', O['PLAYMORE_COUNT'], True),  # its chevron on the selected row alone
    (CLASSIC, 'GEOM_CLASSIC_LIGHT', O['PLAYMORE_COUNT'] - 1, False),  # not More's own rows: none read
    (MINIMAL, 'GEOM_IPOD', O['PLAYMORE_COUNT'], False)])  # a chevron on every drill row: nothing to mark
def test_mores_rows_that_open_a_screen_end_their_text_before_the_selected_chevron(fw, st, geometry, stand_in, theme, geom,
                                                                                  count, marks):
    assert sorted(MORE_KINDS) == list(range(O['PLAYMORE_COUNT']))
    stand_in(O['PLAYMORE_ROWS'], struct.pack(f'<{len(MORE_KINDS)}i', *MORE_KINDS))
    ui = Ui(fw)
    lst = SettingsList(fw, ui, st, geometry, stand_in, geom=geom, theme=b'%d' % theme, view='scroll_view_more',
                       window='playmore_page')
    items = [lst.row(STOCK_LABEL) for _ in range(count)]
    fw.fn('stock_more_into', None, C.c_void_p)(lst.win.addr)  # as More's page is built, then laid out
    lst()
    # a row whose kind opens a screen (PLAYMORE_INTO_FIRST to _LAST), wherever it sits, ends its text before the
    # theme's chevron; the others run to the text margin
    chevron = theme_of(theme)['chevron_x']
    ends = [item.children[0].children[0].box[0] + item.children[0].children[0].box[2] for item in items]
    opens = [O['PLAYMORE_INTO_FIRST'] <= MORE_KINDS[i] <= O['PLAYMORE_INTO_LAST'] for i in range(count)]
    assert ends == [chevron - 1 if marks and opening else 375 - SET_TEXT_X for opening in opens]
    assert not any(c.visible for item in items for c in item.children[1:])  # no mark is drawn


def test_a_wide_trailing_image_sets_the_right_column(fw, st, geometry, stand_in):
    ui = Ui(fw)
    lst = SettingsList(fw, ui, st, geometry, stand_in)
    item = lst.row(STOCK_LABEL, ('image', (230, 10, 50, 50), 'switch', b'switch_on'), ('image', (290, 10, 50, 50), 'mark', b'select'))
    lst()
    _, switch, mark = item.children[0].children
    # the rightmost trailing image ends SET_EDGE from the row's edge; the others move with it (stock's > goes to the
    # lists' column instead)
    assert mark.box[0] + mark.box[2] == 375 - SET_EDGE and mark.box[0] - switch.box[0] == 290 - 230


def test_streamings_rows_take_its_own_height_and_the_themes_art_columns(fw, st, geometry, stand_in):
    ui = Ui(fw)
    lst = SettingsList(fw, ui, st, geometry, stand_in, geom='GEOM_CLASSIC_LIGHT', theme=b'1', view='scroll_view_streamsset',
                       item_height=0)
    item = lst.row(STOCK_ICON, STOCK_LABEL)
    lst()
    t = next(t for t in THEMES if t['index'] == CLASSIC)
    row = lst.g['V_STREAM_ROW']
    icon, label = item.children[0].children
    assert item.box[3] == row and row != lst.g['V_SET_ROW']
    assert icon.visible and (icon.box[0], centre(icon.box)) == (t['art_x'], row / 2) and icon.box[2] == O['SET_ICON']
    assert label.box[0] == t['art_text_x'] - 2


def test_another_list_is_stocks_alone(fw, st, geometry, stand_in):
    ui = Ui(fw)
    lst = SettingsList(fw, ui, st, geometry, stand_in, item_height=55)
    item = lst.row(STOCK_ICON, STOCK_LABEL)
    assert lst() == 0
    assert item.box[3] == STOCK_ROW and item.children[0].box == (SET_X, 0, SET_W, STOCK_BODY)


@pytest.mark.parametrize('tile, grid', [(110, 1), (335, 0)])
def test_a_grid_keeps_its_rows_height_under_a_forced_item_height(fw, st, geometry, stand_in, tile, grid):
    ui = Ui(fw)
    lst = SettingsList(fw, ui, st, geometry, stand_in, item_height=55, row_height=32)
    for _ in range(2):
        lst.row(button=(0, 0, tile, 150), h=160)
    # the artist page's albums: stock forces no item_height on its 160 px rows; a list's rows take it
    assert lst() == (0 if grid else 32)
    assert struct.unpack_from('<i', lst.list.block, O['ROW_HEIGHT'])[0] == 32  # put back after


def test_a_settings_list_takes_the_themes_top(fw, st, geometry, stand_in):
    ui = Ui(fw)
    lst = SettingsList(fw, ui, st, geometry, stand_in)
    lst.list.box = (0, 0, 375, 290)
    lst()
    assert lst.list.box[1] == next(t for t in THEMES if t['index'] == MINIMAL)['set_top']


@pytest.mark.parametrize('glass', [False, True])
def test_compact_glass_fits_eight_settings_rows_under_the_bar(fw, st, geometry, stand_in, glass):
    from test_card_theme import parse, theme_file
    lst = SettingsList(fw, Ui(fw), st, geometry, stand_in, geom='GEOM_COMPACT', theme=b'4')
    fw.fn('accent', C.c_int)()
    assert parse(fw, theme_file(b'material glass' if glass else b'controls raised'))
    lst.list.box = lst.view.box = (0, 0, 375, 294)
    item = lst.row(STOCK_ICON, ('hscroll_label', (72, 0, 220, STOCK_BODY), 'label'), STOCK_INTO)
    for _ in range(2):
        lst()
        assert lst.list.box == (0, 10 if glass else 0, 375, 256 if glass else 294)
        assert lst.view.box == (0, 0, 375, lst.list.box[3])
        button, = item.children
        _, label, into = button.children
        assert button.box == (0, 0, 375, 32)
        assert label.box[0] == (36 if glass else SET_TEXT_X)
        assert label.box[0] + label.box[2] <= into.box[0] + 20


# Hold Return's Now Playing, and the boot resume.
LATCH = O['RETURN_RELEASE_LATCH']


class Hold:
    """Hold Return on top of ui's windows: navigator calls move the window stack as stock's do."""
    def __init__(self, fw, ui, stand_in, hold_home=b'0', theme=b'0', loaded=True):
        self.fw, self.ui = fw, ui
        C.c_uint.from_address(O['MCL_POS']).value = 0
        fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = Deques(fw).new([1]) if loaded else 0  # a song, or none
        Config(fw, HOLDRETURN=hold_home, THEME=theme)
        fw.var('g_backlight_status', C.c_ubyte).value = 1
        stand_in(LATCH, b'\1')  # stock's long Return armed it
        self.opened = []
        fw.mock('navigator_switch_to_with_context', self.switch)
        fw.mock('navigator_back', lambda *_: ui.wm.children.pop() and 0)
        fw.mock('navigator_back_to_home', lambda *_: ui.wm.children.__delitem__(slice(1, None)))
        self.run = fw.fn('compact_now_playing', C.c_int)
        self.lands = True

    def switch(self, name, ctx, *_):
        self.opened.append((C.string_at(name).decode(), struct.unpack('<4i', C.string_at(ctx, 16))))
        if self.lands:
            self.ui.window(C.string_at(name).decode())

    def __call__(self):
        assert self.run() == 0
        return [w.name for w in self.ui.wm.children]

    @staticmethod
    def latch():
        return C.c_ubyte.from_address(LATCH).value


def test_hold_return_opens_now_playing_over_the_page_and_leaves_the_latch_to_swallow_its_release(fw, st, stand_in):
    ui = Ui(fw)
    ui.window('home_page')
    songs = ui.window('localmusic_page')
    hold = Hold(fw, ui, stand_in)
    assert hold() == ['home_page', 'localmusic_page', 'playing_page']
    assert hold.opened == [('playing_page', (0, 0, 0xff, 2))]  # stock's car-mode context: the queue as it is
    assert st('np_origin', C.c_void_p).value == songs.addr
    assert hold.latch() == 1  # stock's filter swallows the hold's release; cleared, it went back from Now Playing


@pytest.mark.parametrize('pages', [('playset_page',), ('playset_page', 'playset_page'), ('sysset_page',)])
@pytest.mark.parametrize('from_library', [False, True])
def test_hold_return_from_settings_over_quick_settings(fw, st, stand_in, pages, from_library):
    """Playback → DSE opens a second playset_page. Both it and System can cover the pull-down."""
    ui = Ui(fw)
    ui.window('home_page')
    playing = ui.window('playing_page')
    if from_library:
        ui.window('localmusic_page')
    quick = ui.add('dialog', ui.wm, name='statusbar_dialog')
    settings = [ui.window(name) for name in pages]
    hold = Hold(fw, ui, stand_in)
    fw.mock('time_now_ms', lambda *_: 1000)

    def switch(name, ctx, *_):
        # window_manager_switch_to refuses to move playing_page past a live dialog.
        if quick in ui.wm.children:
            return 2
        ui.wm.children.remove(playing)
        ui.wm.children.append(playing)
        return 0

    fw.mock('navigator_switch_to_with_context', switch)
    poll = fw.fn('quick_poll', None)
    hold()
    poll()  # the dialog is already below Settings, but its close idle hasn't run
    assert [args[:2] for _, args in fw.calls('dialog_quit')] == [(quick.addr, 0)]
    assert not fw.calls('navigator_switch_to_with_context') and not st('np_origin', C.c_void_p).value
    ui.wm.children.remove(quick)
    poll()
    poll()
    assert ui.wm.children[-2:] == [settings[-1], playing] and hold.latch() == 1
    assert len(fw.calls('navigator_switch_to_with_context')) == 1
    assert st('np_origin', C.c_void_p).value == settings[-1].addr
    hold()
    assert ui.wm.children[-len(settings):] == settings


def test_hold_return_can_pass_a_quick_settings_already_closing_under_system(fw, st, stand_in):
    ui = Ui(fw)
    ui.window('home_page')
    ui.add('dialog', ui.wm, name='statusbar_dialog')
    page = ui.window('sysset_page')
    hold = Hold(fw, ui, stand_in)
    fw.mock('dialog_quit', lambda *_: 16)  # the tap already quit the dialog
    assert hold()[-1] == 'playing_page'
    assert st('np_origin', C.c_void_p).value == page.addr and not st('qs_hold', C.c_uint).value


@pytest.mark.parametrize('hold_home', [b'0', b'1'])
def test_hold_return_with_nothing_loaded_opens_no_now_playing(fw, st, stand_in, hold_home):
    ui = Ui(fw)
    ui.window('home_page')
    hold = Hold(fw, ui, stand_in, hold_home=hold_home, loaded=False)
    assert hold() == ['home_page'] and not hold.opened and not st('np_origin', C.c_void_p).value


def test_hold_return_on_now_playing_goes_back_to_the_page_it_opened_over(fw, st, stand_in):
    ui = Ui(fw)
    ui.window('home_page'), ui.window('localmusic_page')
    hold = Hold(fw, ui, stand_in)
    hold()
    assert hold() == ['home_page', 'localmusic_page'] and not st('np_origin', C.c_void_p).value


def test_hold_return_on_now_playing_opened_elsewhere_goes_home(fw, st, stand_in):
    ui = Ui(fw)
    ui.window('home_page'), ui.window('localmusic_page')
    hold = Hold(fw, ui, stand_in)
    hold()
    ui.wm.children.insert(2, W(ui, 'window', None, name='folder_page'))  # another page came between
    assert hold() == ['home_page']


def test_now_playing_not_opened_by_a_hold_goes_home(fw, st, stand_in):
    ui = Ui(fw)
    ui.window('home_page'), ui.window('localmusic_page'), ui.window('playing_page')
    hold = Hold(fw, ui, stand_in)
    assert hold() == ['home_page'] and not fw.calls('navigator_back')


@pytest.mark.parametrize('theme', [b'0', b'1'])
def test_hold_return_home_goes_home_from_any_page_but_home(fw, st, stand_in, theme):
    ui = Ui(fw)
    ui.window('home_page'), ui.window('localmusic_page'), ui.window('folder_page')
    hold = Hold(fw, ui, stand_in, hold_home=b'1', theme=theme)
    st('np_origin', C.c_void_p).value = 0x1234
    assert hold() == ['home_page'] and not st('np_origin', C.c_void_p).value
    assert hold() == ['home_page', 'playing_page']  # on Home itself it still opens Now Playing


def test_hold_return_does_nothing_dark_or_while_windows_move(fw, st, stand_in):
    ui = Ui(fw)
    ui.window('home_page'), ui.window('localmusic_page')
    hold = Hold(fw, ui, stand_in)
    fw.var('g_backlight_status', C.c_ubyte).value = 0
    assert hold() == ['home_page', 'localmusic_page']
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    fw.mock('window_manager_is_animating', lambda *_: 1)
    assert hold() == ['home_page', 'localmusic_page'] and hold.opened == []


@pytest.mark.parametrize('ctx, forbidden, page, start', [
    ((0x51000, 3, 0xf001, 2), 0, 1, None),  # car mode plays: stock's page
    ((0x51000, 3, 0xf001, 2), 1, 0, (0x51000, 3, 0xf001, 3)),  # Require Output refuses it: paused, as below
    ((0x51000, 3, 0xf001, 3), 1, 0, (0x51000, 3, 0xf001, 3)),  # otherwise the paused start, without the page, unasked
    ((0x51000, 3, 0xff, 3), 0, 0, None)])  # no class: nothing to resume
def test_the_boot_resume_starts_paused_without_opening_now_playing(fw, ctx, forbidden, page, start):
    context = (C.c_int * 4)(*ctx)
    fw.mock('check_forbid_play_no_headset', lambda *_: forbidden)
    fw.fn('ringnav_boot', None, C.c_char_p, C.c_void_p)(b'playing_page', context)
    assert len(fw.calls('navigator_to_with_context')) == page
    assert [a[:4] for _, a in fw.calls('player_start')] == ([start] if start else [])


@pytest.mark.parametrize('geom, asks', [('GEOM_IPOD', 1), ('GEOM_CLASSIC_LIGHT_TEXT', 0)])
def test_an_unknown_artist_reads_stocks_words_only_where_rows_keep_stocks_art(fw, st, geometry, geom, asks):
    names, _ = geometry
    st('geom').value = names[geom]
    fw.mock('getFormatString', lambda key, text, size, *_: C.memmove(text, b'Unknown Artist\0', 15) and 0)
    out = C.create_string_buffer(64)  # the row's second line, empty until written
    fw.fn('ringnav_song_unknown', None, C.c_char_p, C.c_char_p, C.c_int)(b'player_unknown', out, 64)
    # stock's row reads the language's words; a text-only set's second line says only what the record says
    assert out.value == (b'Unknown Artist' if asks else b'')
    assert [(C.string_at(a[0]), a[2]) for _, a in fw.calls('getFormatString')] == ([(b'player_unknown', 64)] if asks else [])


# Records: stSongInfo as stock's library fills them.
FIELDS = {k: O['REC_' + k.upper()] for k in ('name', 'path', 'title', 'album', 'artist', 'album_artist')}


class Records:
    """A pointer field is 4 bytes on the Q2 and 8 here, so each read takes the next field's low half as its high one.
    So a string goes where that does no harm: a low one (under 4 GB, its high half 0) keeps the next field readable,
    an aligned one (on a 4 GB boundary, its low half 0, in a page of its own at a high half of this file's:
    conftest.high_halves) the one before. A field and the next both set: the first low, the second aligned. A lone
    name or path is low, so the title after it stays unset; any other lone field is aligned, so the title or path
    before it stays as it was."""
    LOW = ('name', 'path')
    HIGHS = high_halves(0xc00)  # the long list of names (test_an_artists_long_list_of_names_is_sent_whole) takes 2,500

    def __init__(self):
        self.maps, self.used, self.high = [], 0, iter(self.HIGHS)
        self.low = self.map(0, 1 << 20, 0x40)  # MAP_32BIT

    def map(self, at, size, flags):
        p = libc.mmap(at, size, 3, 0x22 | flags, -1, 0)
        assert p and p != C.c_void_p(-1).value and (not at or p == at), f'{at:#x} is taken'
        self.maps.append((p, size))
        return p

    def put(self, at, data):
        C.memmove(at, data + b'\0', len(data) + 1)
        return at

    def take(self, n):
        at = self.low + self.used
        self.used += n + 15 & ~15
        return at

    def string(self, data, low):
        if low:
            return self.put(self.take(len(data) + 1), data)
        return self.put(self.map(next(self.high) << 32, 0x1000, 0x100000), data)  # MAP_FIXED_NOREPLACE

    def song(self, kind=8, id_=0, cue=0, disc=0, **fields):
        r = self.take(0x60)
        values = {FIELDS[k]: (k, v) for k, v in fields.items() if v is not None}
        for o in sorted(values):
            name, value = values[o]
            assert not (o - 4 in values and o + 4 in values), 'three neighbours: no layout'
            low = o + 4 in values or (o - 4 not in values and name in self.LOW)
            C.c_uint64.from_address(r + o).value = self.string(value, low)
        for offset, value in ((O['REC_TYPE'], kind), (O['REC_ID'], id_), (O['REC_CUE_START'], cue), (O['REC_DISC'], disc)):
            C.c_int.from_address(r + offset).value = value
        return r

    def close(self):
        for p, size in self.maps:
            libc.munmap(p, size)


@pytest.fixture
def records():
    r = Records()
    yield r
    r.close()


def field(r, name):
    p = C.c_void_p.from_address(r + FIELDS[name]).value
    return C.string_at(p) if p else None


# The queue menu's checks: what the hold menu was opened on must still be there when an action runs.
# the hold menu's kinds: an album row (all albums, an artist's, composer's or genre's) is QM_ALBUM, a row of the
# artist, composer and genre lists QM_GROUP
QM_SONG, QM_ALBUM, QM_GROUP, QM_COVERFLOW, QM_COVERALBUM, QM_PLAYING, QM_PLAYLIST = 1, 2, 3, 5, 6, 7, 8


def ctx_ptr(fw, name):
    return C.c_uint.from_address(C.addressof(fw.var('fw_ctx_' + name, C.c_char)))


class Menu:
    """The hold menu as its opener leaves it: on row idx of a list, by its count, record and browsing hashes."""
    def __init__(self, fw, st, qm, kind, rows, idx, cls=0):
        self.fw, self.st = fw, st
        self.record = fw.fn('qm_record', C.c_void_p)
        rec_hash = fw.fn('rec_hash', C.c_uint, C.c_void_p)
        qm('qm_kind').value, st('qm_idx', C.c_uint).value, st('qm_rows', C.c_uint).value = kind, idx, len(rows)
        qm('qm_cls', C.c_uint).value = cls
        qm('qm_hash', C.c_uint).value = rec_hash(rows[idx])
        qm('qm_browse', C.c_uint).value = fw.fn('queue_menu__browse_hash', C.c_uint)()


def song_list(fw, records, n=3):
    deques = Deques(fw)
    rows = [records.song(name=b'%d.flac' % i, cue=i) for i in range(n)]
    handle = deques.new(rows)
    ctx_ptr(fw, 'p_deque_showlist').value = handle
    return deques, handle, rows


def test_the_menus_row_is_found_while_the_list_stands(fw, st, qm, records):
    deques, handle, rows = song_list(fw, records)
    menu = Menu(fw, st, qm, QM_SONG, rows, 1)
    assert menu.record() == rows[1]


@pytest.mark.parametrize('change', ['row', 'count', 'browsing', 'index'])
def test_the_menus_row_is_gone_once_the_list_changes(fw, st, qm, records, change):
    deques, handle, rows = song_list(fw, records)
    menu = Menu(fw, st, qm, QM_SONG, rows, 1)
    if change == 'row':
        deques[handle][1] = records.song(name=b'other.flac')
    elif change == 'count':
        deques[handle].append(records.song(name=b'3.flac'))
    elif change == 'browsing':
        fw.var('fw_ctx_g_folder_path', C.c_char * 8).value = b'/mnt/mmc'
    else:
        st('qm_idx', C.c_uint).value = 3
    assert not menu.record()


def test_the_menus_list_by_its_kind(fw, qm, records):
    deques = Deques(fw)
    lists = {name: deques.new([records.song(name=name.encode())]) for name in ('p_deque_showlist', 'p_deque_playlist',
                                                                              'mcl_pdeqplaylist')}
    for name, handle in lists.items():
        ctx_ptr(fw, name).value = handle
    qm_list = fw.fn('queue_menu__qm_list', C.c_void_p)
    for kind, name in ((QM_SONG, 'p_deque_showlist'), (QM_ALBUM, 'p_deque_showlist'), (QM_PLAYLIST, 'p_deque_playlist'),
                       (QM_PLAYING, 'mcl_pdeqplaylist')):
        qm('qm_kind').value = kind
        assert qm_list() == lists[name]


@pytest.mark.parametrize('page', ['mp', 'rt', 'other'])
def test_a_coverflow_kind_menu_takes_the_pages_own_tracks(fw, st, qm, records, page):
    ui = Ui(fw)
    deques = Deques(fw)
    rows = [records.song(name=b'%d.flac' % i) for i in range(2)]
    top = ui.window('mostplayed_page')
    tracks = deques.new(rows)
    if page != 'other':
        st(f'{page}_page', C.c_void_p).value, st(f'{page}_list', C.c_void_p).value = top.addr, tracks
    ctx_ptr(fw, 'p_deque_showlist').value = deques.new(rows)  # Coverflow's kinds never read the browse list
    menu = Menu(fw, st, qm, QM_COVERFLOW, rows, 1)
    assert menu.record() == (rows[1] if page != 'other' else None)
    ui.wm.children.pop()
    assert not menu.record()  # its page gone


def test_now_playings_menu_holds_while_the_track_and_queue_stand(fw, st, qm, records, mcl):
    deques = Deques(fw)
    rows = [records.song(name=b'%d.flac' % i) for i in range(3)]
    queue = deques.new(rows)
    ctx_ptr(fw, 'mcl_pdeqplaylist').value = queue
    mcl.pos, mcl.type = 1, 0xf001
    menu = Menu(fw, st, qm, QM_PLAYING, rows, 1)
    qm('qm_queue', C.c_void_p).value = queue
    qm('qm_queue_hash', C.c_uint).value = fw.fn('queue_hash', C.c_uint, C.c_void_p)(queue)
    assert menu.record() == rows[1]
    mcl.pos = 2  # the next track
    assert not menu.record()
    mcl.pos, mcl.type = 1, 0x0200  # an online queue
    assert not menu.record()
    mcl.type = 1  # a folder's
    assert menu.record() == rows[1]
    fw.mock('airplayGetFlag', lambda *_: 2)  # AirPlay plays
    assert not menu.record()
    fw.mock('airplayGetFlag', lambda *_: 0)
    deques[queue][0] = records.song(name=b'new.flac')  # the queue changed under it
    assert not menu.record()


def test_play_hold_release_matches_only_its_own_press(fw, st):
    status = C.create_string_buffer(O['INPUT_KEYS'] + O['INPUT_KEY_COUNT'] * O['INPUT_KEY_SIZE'])
    play = O['INPUT_KEYS'] + 3 * O['INPUT_KEY_SIZE']
    struct.pack_into('<i', status, play, O['KEY_PLAY'])
    struct.pack_into('<Q', status, play + O['INPUT_KEY_TIME'], 123456)
    fw.mock('window_manager_get_input_device_status', lambda *_: C.addressof(status))
    released = fw.fn('navigation__hold_released', C.c_int)
    press = st('qm_press', C.c_ulonglong)
    press.value = 123456
    assert released() == 1 and press.value == 0  # the held press's own release: swallowed
    press.value = 123000
    assert released() == 0 and press.value == 0  # a later press's: passes
    press.value = 123456
    struct.pack_into('<i', status, play, O['KEY_RETURN'])
    assert released() == 0 and press.value == 0  # no Play key in the device's state


def test_now_playings_more_while_it_is_open(fw, st):
    ui = Ui(fw)
    win = ui.window('playing_page')
    more = ui.add('image', ui.add('view', win), name='img_more')
    np_more = fw.fn('np_more', C.c_void_p)
    assert not np_more()
    st('np_win', C.c_void_p).value = win.addr
    assert np_more() == more.addr


def test_the_menu_closes_on_return_or_its_arrow_and_forgets_a_closed_dialog(fw, st):
    ui = Ui(fw)
    dialog = ui.window('sortselect_dialog')
    st('qm_dialog', C.c_void_p).value = dialog.addr
    back = fw.fn('queue_menu__qm_back', C.c_int, C.c_void_p, C.c_void_p)
    assert back(dialog.addr, event(O['EVT_KEY_UP'], O['KEY_CENTER'])) == 0 and st('qm_dialog', C.c_void_p).value
    assert back(dialog.addr, event(O['EVT_KEY_UP'], O['KEY_RETURN'])) == STOP
    assert not st('qm_dialog', C.c_void_p).value and [a[0] for _, a in fw.calls('window_close')] == [dialog.addr]
    st('qm_dialog', C.c_void_p).value = dialog.addr
    assert back(dialog.addr, event(EVT_CLICK)) == STOP  # the title bar's arrow
    gone = fw.fn('queue_menu__qm_gone', C.c_int, C.c_void_p, C.c_void_p)
    other = ui.window('msginfo_dialog')
    st('qm_dialog', C.c_void_p).value = dialog.addr
    gone(other.addr, None)
    assert st('qm_dialog', C.c_void_p).value == dialog.addr
    gone(dialog.addr, None)
    assert not st('qm_dialog', C.c_void_p).value
    fw.fn('queue_menu__qm_close', None)()
    assert len(fw.calls('window_close')) == 2  # nothing more to close


def queried(fw):
    """Each library query run: (its name, its string arguments)."""
    names = ('getMusicByAlbum', 'getMusicBySonger', 'getMusicByAlbumArtist', 'getMusicByComposer', 'getMusicByGenre',
             'getMusicByAlbumAndSonger', 'getMusicByAlbumAndAlbumSonger', 'getMusicByAlbumAndComposer',
             'getMusicByAlbumAndGenre', 'getMusicByPlayList')
    return [(n, a[0]) if n == 'getMusicByPlayList' else
            (n, *(C.string_at(v) if v else None for v in a[:2 if 'AlbumAnd' in n else 1])) for n, a in fw.calls() if n in names]


def put(records, r, offset, value):
    """A string at r + offset that no stock field name covers (+0x1c a genre row's genre, +0x20 a composer's)."""
    C.c_uint64.from_address(r + offset).value = records.string(value, low=False)


@pytest.mark.parametrize('cls, artist_type, query', [
    (0xf004, 0, ('getMusicBySonger', b'Miles Davis')), (0xf004, 1, ('getMusicByAlbumArtist', b'Miles Davis')),
    (0xf005, 0, ('getMusicByComposer', b'Gil Evans')), (0xf006, 0, ('getMusicByGenre', b'Jazz'))])
def test_a_group_rows_menu_runs_the_query_its_row_opens(fw, qm, records, cls, artist_type, query):
    fw.var('fw_ctx_g_artist_type', C.c_int).value = artist_type
    r = records.song(artist=b'Miles Davis') if cls == 0xf004 else records.song()
    if cls != 0xf004:
        put(records, r, {0xf005: 0x20, 0xf006: 0x1c}[cls], {0xf005: b'Gil Evans', 0xf006: b'Jazz'}[cls])
    qm('qm_kind').value, qm('qm_cls', C.c_uint).value = QM_GROUP, cls
    fw.fn('queue_menu__qm_query', C.c_int, C.c_void_p)(r)
    assert queried(fw) == [query]


def test_an_unknown_rows_menu_asks_for_the_untagged(fw, qm, records):
    r = records.song(id_=-1, artist=b'ignored')
    qm('qm_kind').value, qm('qm_cls', C.c_uint).value = QM_GROUP, 0xf004
    fw.fn('queue_menu__qm_query', C.c_int, C.c_void_p)(r)
    qm('qm_kind').value, qm('qm_cls', C.c_uint).value = QM_ALBUM, O['CLASS_ALBUMS']
    fw.fn('queue_menu__qm_query', C.c_int, C.c_void_p)(records.song(id_=-1, album=b'ignored'))
    fw.fn('queue_menu__qm_query', C.c_int, C.c_void_p)(records.song(album=b'Blue'))
    assert queried(fw) == [('getMusicBySonger', None), ('getMusicByAlbum', None), ('getMusicByAlbum', b'Blue')]


@pytest.mark.parametrize('cls, artist_type, unknown, query', [
    (0xff01, 0, 0, ('getMusicByAlbumAndSonger', b'Blue', b'Miles Davis')),
    (0xff01, 1, 0, ('getMusicByAlbumAndAlbumSonger', b'Blue', b'Miles Davis')),
    (0xff01, 0, 1, ('getMusicByAlbumAndSonger', b'Blue', None)),  # an Unknown artist's album
    (0xff02, 0, 0, ('getMusicByAlbumAndComposer', b'Blue', b'Gil Evans')),
    (0xff03, 0, 0, ('getMusicByAlbumAndGenre', b'Blue', b'Jazz'))])
def test_an_albums_menu_under_a_group_keeps_the_group(fw, qm, records, cls, artist_type, unknown, query):
    fw.var('fw_ctx_g_artist_type', C.c_int).value = artist_type
    info = fw.var('fw_ctx_g_local_classinfo_save', C.c_char * 912)
    info[0xa + (cls & 0xf) - 1] = bytes([unknown])
    if cls != 0xff01:
        r = records.song(album=b'Blue')
        put(records, r, {0xff02: 0x20, 0xff03: 0x1c}[cls], query[2])
    else:
        r = records.song(album=b'Blue', artist=b'Miles Davis')
    qm('qm_kind').value, qm('qm_cls', C.c_uint).value = QM_ALBUM, cls
    fw.fn('queue_menu__qm_query', C.c_int, C.c_void_p)(r)
    assert queried(fw) == [query]
    assert fw.calls(query[0])[0][1][2] == 0  # not the Unknown Album row (id -2)


@pytest.mark.parametrize('id_, unknown_album', [(-2, 1), (0, 0), (-1, 0)])
def test_an_artists_unknown_album_rows_menu_asks_for_its_untagged_albums_songs(fw, qm, records, id_, unknown_album):
    r = records.song(id_=id_, artist=b'Miles Davis')
    qm('qm_kind').value, qm('qm_cls', C.c_uint).value = QM_ALBUM, O['CLASS_ARTIST_ALBUMS']
    fw.fn('queue_menu__qm_query', C.c_int, C.c_void_p)(r)
    # the artist's songs with no album tag: the query's own flag, as the row opens them (id -2, REC_ID's unknown album)
    ((name, args),) = [(n, a) for n, a in fw.calls() if n.startswith('getMusicByAlbumAnd')]
    assert (name, C.string_at(args[1]), args[2]) == ('getMusicByAlbumAndSonger', b'Miles Davis', unknown_album)


def test_a_playlists_menu_runs_its_playlist(fw, qm, records):
    r = records.song(disc=7)
    qm('qm_kind').value = QM_PLAYLIST
    fw.fn('queue_menu__qm_query', C.c_int, C.c_void_p)(r)
    assert queried(fw) == [('getMusicByPlayList', 7)]


def test_the_menus_album_id(fw, st, qm, records):
    r = records.song(album=b'Blue', album_artist=b'Miles Davis', path=b'/m/Blue/1.flac')
    album_id = fw.fn('album_id', C.c_uint, C.c_void_p)(r)
    qm_album_id = fw.fn('qm_album_id', C.c_uint, C.c_void_p)
    qm('qm_kind').value, qm('qm_cls', C.c_uint).value = QM_ALBUM, O['CLASS_ALBUMS']
    assert qm_album_id(r) == album_id  # a Library Albums row: the album Coverflow rates
    qm('qm_kind').value = QM_COVERALBUM
    assert qm_album_id(r) == album_id
    qm('qm_kind').value, qm('qm_cls', C.c_uint).value = QM_GROUP, 0xf004
    assert qm_album_id(r) == 0  # an artist's row rates no album
    # an artist's albums tab: the id ringnav_artist_list found for the row, while the tab is the one it read
    ids = (C.c_uint * 3)(11, 22, 33)
    qm('qm_kind').value = QM_ALBUM  # its rows are albums
    qm('qm_cls', C.c_uint).value, st('art_ids', C.c_void_p).value, st('art_n', C.c_uint).value = O['CLASS_ARTIST_ALBUMS'], C.addressof(ids), 3
    st('qm_rows', C.c_uint).value, st('qm_idx', C.c_uint).value = 3, 1
    assert qm_album_id(r) == 22
    st('qm_rows', C.c_uint).value = 4
    assert qm_album_id(r) == 0
    st('art_ids', C.c_void_p).value, st('art_n', C.c_uint).value = None, 0


# The Library's lists: Albums' split art keys, an album's own songs, the class lists and an artist's page.
CLASS_ALBUMS = O['CLASS_ALBUMS']


class Library:
    """Stock's list globals as Deques: the showlist, the staging deque its queries fill, and the cover tasks."""
    def __init__(self, fw):
        self.fw = fw
        self.d = Deques(fw)
        self.show, self.dir, self.covers = self.d.new(), self.d.new(), self.d.new()
        for name, handle in (('p_deque_showlist', self.show), ('tools_pdeq_directory', self.dir),
                             ('pdeq_albumcoverlist', self.covers)):
            ctx_ptr(fw, name).value = handle

    def staging(self):
        """The deque a query fills now: staged_into points tools_pdeq_directory at its own."""
        return self.d[ctx_ptr(self.fw, 'tools_pdeq_directory').value]

    def query(self, name, rows):
        """Stock's query name: rows into the staging deque, their count back."""
        self.fw.mock(name, lambda *_: self.staging().extend(rows) or len(rows))

    def by_path(self, rows):
        """songs_by_path's one query: the rows whose path its fileurl in (...) list names. Its SQL is kept in sent."""
        self.sent = []

        def query(db, sql, *_):
            text = C.string_at(sql).decode('latin-1')
            self.sent.append(text)
            found = [r for r in rows if "'%s'" % field(r, 'path').decode('latin-1').replace("'", "''") in text]
            self.staging().extend(found)
            return len(found)
        self.fw.mock('stock_dbquery_trampoline', query)

    def tasks(self, *names):
        """Cover tasks as albumcoverinfo_init leaves them: both art flags set, the name a heap copy at +4."""
        strdup = self.fw.fn('strdup', C.c_void_p, C.c_char_p)
        self.task_blocks = [C.create_string_buffer(0x20) for _ in names]
        for block, name in zip(self.task_blocks, names):
            block[0] = block[1] = b'\1'
            C.c_void_p.from_buffer(block, 4).value = strdup(name)
        self.d[self.covers][:] = [C.addressof(b) for b in self.task_blocks]

    def task(self, i):
        block = self.task_blocks[i]
        return C.string_at(C.c_void_p.from_buffer(block, 4).value or 0), (block[0], block[1])


def albums(records):
    """Albums' rows as split leaves them, by name: a name of one album, then three albums of one name."""
    return [records.song(album=b'Blue', album_artist=b'Joni Mitchell', path=b'/m/Joni/Blue/01.flac', kind=4),
            records.song(album=b'Greatest Hits', album_artist=b'ABBA', path=b'/m/ABBA/GH/01.flac', kind=4),
            records.song(album=b'Greatest Hits', album_artist=b'Queen', path=b'/m/Queen/GH/01.flac', kind=4),
            records.song(album=b'Greatest Hits', path=b'/m/Various/GH/CD1/01.flac', kind=4)]


SPLIT_KEYS = [b'Blue', b'Greatest Hits\x1fABBA', b'Greatest Hits\x1fQueen', b'Greatest Hits\x1f/m/Various/GH']


def test_albums_of_one_name_key_their_art_by_album_artist_else_folder(fw, records):
    lib = Library(fw)
    lib.d[lib.show][:] = albums(records)
    art_name = fw.fn('ringnav_art_name', C.c_int, C.c_char_p, C.c_uint, C.c_uint, C.c_char_p)
    out = C.create_string_buffer(256)
    found = []
    for row in range(4):
        assert art_name(out, 256, row, b'Greatest Hits') == len(out.value)
        found.append(out.value)
    # a lone name keeps stock's key (and cached art); a shared one adds its album artist, else its folder (disc folders as one)
    assert found == SPLIT_KEYS
    art_name(out, 256, 4, b'Elsewhere')  # past the list: stock's own name
    assert out.value == b'Elsewhere'


def test_albums_cover_tasks_take_the_split_keys_and_find_their_art_again(fw, records):
    lib = Library(fw)
    lib.d[lib.show][:] = albums(records)
    lib.tasks(b'Blue', b'Greatest Hits', b'Greatest Hits', b'Greatest Hits')
    covers = fw.fn('ringnav_albumcovers', C.c_int, C.c_void_p)
    fw.mock('albumcoverinfo_init', lambda *_: 9)
    assert covers(lib.show) == 9  # stock's answer
    assert [lib.task(i) for i in range(4)] == [(b'Blue', (b'\1', b'\1'))] + [(k, (b'\0', b'\0')) for k in SPLIT_KEYS[1:]]
    for i in range(1, 4):
        lib.task_blocks[i][0] = b'\1'
    covers(lib.show)  # the same keys again: the art found stays
    assert [lib.task(i)[1][0] for i in range(4)] == [b'\1'] * 4
    assert len(fw.calls('fw_pthread_mutex_lock')) == len(fw.calls('fw_pthread_mutex_unlock')) == 3  # under aclist_mutex


def test_albums_back_on_its_own_cover_tasks_keeps_the_covers_made(fw, records):
    """Albums back on top (ringnav_albumcovers) over the cover tasks its list made, library_gen as it was: they stay, ready
    flags and all, so the covers made show at once. A step of library_gen (a scan, Refresh Cover Flow, which empties
    .sldp) or another list's tasks, differing in any one row, build them again (stock's albumcoverinfo_init, its flags
    clear)."""
    lib = Library(fw)
    lib.d[lib.show][:] = albums(records)
    built = []
    fw.mock('albumcoverinfo_init', lambda *_: built.append(1) or 9)
    covers, gen = fw.fn('ringnav_albumcovers', C.c_int, C.c_void_p), fw.var('library_gen', C.c_uint)
    lib.tasks(*SPLIT_KEYS)  # as this list's last build left them, both covers made
    gen.value += 2
    assert covers(lib.show) == 9 and len(built) == 1
    assert covers(lib.show) == 0 and len(built) == 1
    assert [lib.task(i) for i in range(4)] == [(k, (b'\1', b'\1')) for k in SPLIT_KEYS]
    gen.value += 2
    assert covers(lib.show) == 9 and len(built) == 2
    for row in range(4):
        names = list(SPLIT_KEYS)
        names[row] = b'Court and Spark'
        lib.tasks(*names)
        assert covers(lib.show) == 9
    assert len(built) == 6


@pytest.mark.parametrize('row, big, key, marked', [(2, 0, b'Greatest Hits\x1fQueen', (1, 0)), (2, 1, b'Greatest Hits\x1fQueen', (0, 1)),
                                                   (2, 0, b'Greatest Hits\x1fABBA', (0, 0)), (2, 2, b'Greatest Hits\x1fQueen', (0, 0)),
                                                   (4, 0, b'Greatest Hits\x1fQueen', (0, 0)), (-1, 0, b'x', (0, 0))])
def test_a_finished_cover_marks_only_the_row_still_holding_its_album(fw, row, big, key, marked):
    lib = Library(fw)
    lib.tasks(*SPLIT_KEYS)
    for b in lib.task_blocks:
        b[0] = b[1] = b'\0'
    fw.fn('ringnav_cover_done', None, C.c_int, C.c_int, C.c_char_p)(row, big, key)
    assert lib.task(2)[1] == tuple(bytes([m]) for m in marked)
    assert all(lib.task(i)[1] == (b'\0', b'\0') for i in (0, 1, 3))


@pytest.mark.parametrize('opened, album, shown', [(2, b'Greatest Hits', b'Greatest Hits\x1fQueen'), (2, b'greatest hits', b'Greatest Hits\x1fQueen'),
                                                  (2, b'Greatest', b'Greatest'), (0, b'Blue', b'Blue'), (7, b'Blue', b'Blue')])
def test_the_album_pages_big_cover_is_its_rows_split_key(fw, stand_in, opened, album, shown):
    lib = Library(fw)
    lib.tasks(*SPLIT_KEYS)
    stand_in(O['ALBUMINFO_ROW'], struct.pack('<i', opened))
    out = C.create_string_buffer(256)
    fw.fn('ringnav_art_header', C.c_int, C.c_char_p, C.c_uint, C.c_char_p, C.c_char_p)(out, 256, b'%s', album)
    assert out.value == shown


def classinfo(fw, name=b'', artist=b'', unknown=0):
    info = fw.var('fw_ctx_g_local_classinfo_save', C.c_char * 912)
    info[9] = bytes([unknown])
    C.memmove(C.addressof(info) + 0xd, name + b'\0', len(name) + 1)
    C.memmove(C.addressof(info) + 0x10d, artist + b'\0', len(artist) + 1)


DIRECT_QUERIES = {0xf001: 'getAllMusic', 0xf002: 'getAllHr', 0xf004: 'getAllArtist', 0xf005: 'getAllComposer',
                  0xf006: 'getAllGenre', 0xf007: 'getAllRecentRecord', 0xf008: 'getAllOftenRecord',
                  0xf009: 'getAllRecentAddRecord', 0xf00a: 'getAllFav'}


class Localclass:
    """Stock fills the showlist through a song query or load_localclass_list."""
    def __init__(self, fw, lib, rows=None):
        self.fw, self.lib, self.rows = fw, lib, rows or []
        fw.mock('stock_localclass_trampoline', lambda cls, *_: self.stock())
        for query in (*DIRECT_QUERIES.values(), 'getAllAlbum', 'GetAllAlbumArtist'):
            lib.query(query, self.rows)
        self.load = fw.fn('ringnav_localclass', C.c_int, C.c_int)
        self.timers = []
        fw.mock('timer_add', lambda fn, ctx, ms, *_: self.timers.append((fn, ms)) or len(self.timers))

    def stock(self):
        self.lib.d[self.lib.show][:] = self.rows
        return len(self.rows)

    def __call__(self, cls):
        return self.load(cls)

    def shown(self, name='title'):
        return [field(r, name) for r in self.lib.d[self.lib.show]]


def gh_songs(records):
    """Every song named Greatest Hits, as 0xff10 loads them: Queen's and ABBA's."""
    return [records.song(title=b'%s %d' % (aa, i), album=b'Greatest Hits', album_artist=aa)
            for aa in (b'Queen', b'ABBA') for i in (1, 2)]


@pytest.mark.parametrize('opened, info, want', [
    ('row', (b'Greatest Hits', b'Queen', 0), [b'Queen 1', b'Queen 2']),  # its own album's songs
    ('row', (b'GREATEST HITS', b'Queen', 0), [b'Queen 1', b'Queen 2']),  # the name, case aside
    ('row', (b'Greatest Hits', b'ABBA', 0), None),  # classinfo another album's: every song of the name
    ('row', (b'Greatest Hits', b'Queen', 1), None),
    ('other class', (b'Greatest Hits', b'Queen', 0), None),  # Go to album from elsewhere: stock's list
    ('unknown', (b'Greatest Hits', b'Queen', 0), None)])
def test_an_albums_row_opens_only_its_own_albums_songs(fw, records, opened, info, want):
    lib = Library(fw)
    songs = gh_songs(records)
    row = records.song(album=b'Greatest Hits', artist=b'Queen', id_=-1 if opened == 'unknown' else 3, kind=4)
    C.c_uint64.from_address(row + FIELDS['album_artist']).value = records.string(b'Queen', low=False)
    fw.mock('stock_detail_trampoline', lambda *_: 5)
    detail = fw.fn('ringnav_album_detail', C.c_int, C.c_int, C.c_void_p)
    assert detail(CLASS_ALBUMS if opened != 'other class' else 0xf004, row) == 5
    classinfo(fw, *info)
    load = Localclass(fw, lib, songs)
    n = load(0xff10)
    assert load.shown() == (want or [field(s, 'title') for s in songs]) and n == len(load.shown())


def test_go_to_album_lists_its_own_albums_songs_of_two_with_one_name(fw, records):
    lib = Library(fw)
    songs = gh_songs(records)
    playing = records.song(album=b'Greatest Hits', artist=b'Queen', album_artist=b'Queen',
                           path=b'/m/Queen/GH/01.flac', id_=3)
    load = Localclass(fw, lib, songs)
    fw.fn('queue_menu__qm_goto', None, C.c_void_p, C.c_int)(playing, 1)
    assert [C.string_at(a[0]) for _, a in fw.calls('navigator_to')] == [b'playerjumpinfo_page']
    assert load(0xff10) == 2 and load.shown() == [b'Queen 1', b'Queen 2']


@pytest.mark.parametrize('route', ['open covers', 'artist setting', 'album gone', 'page refused'])
def test_go_to_album_uses_cover_flow_only_when_it_can_open_the_tracks(fw, records, route):
    ui = Ui(fw)
    ui.window('playing_page')
    # gh_songs holds titles and album tags. Use title-only rows, with no path lookup.
    Config(fw, THEME=CLASSIC, ARTISTCF=int(route != 'open covers'), SCANDURATIONS=0)
    fw.mock('navigator_window_is_exist', lambda name, *_: route == 'open covers' and C.string_at(name) == b'coverflow_page')
    fw.mock('window_create', lambda *_: 0 if route == 'page refused' else ui.window('coverflow_page').addr)
    fw.mock('widget_factory_create_widget', lambda f, kind, parent, x, y, w, *_: ui.new(C.string_at(kind).decode(), parent, x, y, w, 0))
    lib = Library(fw)
    songs = gh_songs(records)
    for i, row in enumerate(songs):
        C.c_int.from_address(row + O['REC_TRACK']).value = 1 + i % 2
    lib.query('getMusicByAlbum', songs[2:] if route == 'album gone' else songs[::-1])
    playing = records.song(album=b'Greatest Hits', artist=b'Queen', album_artist=b'Queen', path=b'/m/Queen/GH/01.flac')
    fw.fn('queue_menu__qm_goto', None, C.c_void_p, C.c_int)(playing, 1)
    c = cf(fw)
    if route in ('album gone', 'page refused'):
        assert not c.page and [C.string_at(a[0]) for _, a in fw.calls('navigator_to')] == [b'playerjumpinfo_page']
        assert bool(fw.calls('window_create')) == (route == 'page refused')
    else:
        assert c.page == ui.wm.children[-1].addr and not c.covers and not fw.calls('navigator_to')
        assert [field(r, 'title') for r in lib.d[c.tracks]] == [b'Queen 1', b'Queen 2']


def test_an_album_opened_from_elsewhere_forgets_the_last_albums_row(fw, records):
    lib = Library(fw)
    songs = gh_songs(records)
    row = records.song(album=b'Greatest Hits', artist=b'Queen', id_=3, kind=4)
    C.c_uint64.from_address(row + FIELDS['album_artist']).value = records.string(b'Queen', low=False)
    fw.mock('stock_detail_trampoline', lambda *_: 0)
    detail = fw.fn('ringnav_album_detail', C.c_int, C.c_int, C.c_void_p)
    classinfo(fw, b'Greatest Hits', b'Queen')
    load = Localclass(fw, lib, songs)
    detail(CLASS_ALBUMS, row)
    load(0xff10)
    assert load.shown() == [b'Queen 1', b'Queen 2']  # the Albums row's own album
    destroyed = len(fw.calls('fw_deque_destroy'))
    detail(0xf004, row)  # the same name and artist, opened from another list
    assert len(fw.calls('fw_deque_destroy')) == destroyed + 1  # the last album's copy goes
    load(0xff10)
    assert load.shown() == [field(s, 'title') for s in songs]  # every song of the name, as stock lists it


def album_db(fw, lib, records, albums):
    """The library database's albums, as coverflow_split's ALBUM_SQL reads them (id, album, songer, a track's path,
    album artist): stock's album_row makes each a record in the staging deque, split_row adds its album artist."""
    def album_row(ctx, n, v, names, *_):
        col = C.cast(v, C.POINTER(C.c_char_p))
        lib.staging().append(records.song(id_=int(col[0]), album=col[1], artist=col[2], path=col[3], kind=4))
        return 0
    def query(db, sql, row, ctx, *_):
        call = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_int, C.c_void_p, C.c_void_p)(row)
        names = (C.c_char_p * 5)(b'id', b'album', b'songer', b'fileurl', b'albumsonger')
        for a in albums:
            values = (C.c_char_p * 5)(*a)
            call(ctx, 5, C.addressof(values), C.addressof(names))
        return len(albums)
    fw.mock('album_row', album_row)
    fw.mock('toolsQueryDbTable', query)


def test_albums_from_stocks_names_to_one_albums_songs_and_cover(fw, stand_in, records):
    lib = Library(fw)
    album_db(fw, lib, records, [(b'1', b'Blue', b'Joni Mitchell', b'/m/Joni/Blue/01.flac', b'Joni Mitchell'),
                                (b'2', b'Greatest Hits', b'ABBA', b'/m/ABBA/GH/01.flac', b'ABBA'),
                                (b'3', b'Greatest Hits', b'Queen', b'/m/Queen/GH/01.flac', b'Queen'),
                                (b'4', b'Greatest Hits', b'Various', b'/m/Various/GH/CD1/01.flac', None)])
    # stock's cover tasks, one per row by its name, as albumcoverinfo_init makes them: the art found by name
    fw.mock('albumcoverinfo_init', lambda q, *_: lib.tasks(*(field(r, 'album') for r in lib.d[q])) or 9)
    # Albums: getAllAlbum's rows by name alone, each split into that name's albums in the database's order
    load = Localclass(fw, lib, [records.song(id_=1, album=b'Blue', kind=4), records.song(id_=2, album=b'Greatest Hits', kind=4)])
    assert load(CLASS_ALBUMS) == 4
    shown = list(lib.d[lib.show])
    assert [(field(r, 'album'), field(r, 'album_artist')) for r in shown] == [
        (b'Blue', b'Joni Mitchell'), (b'Greatest Hits', b'ABBA'), (b'Greatest Hits', b'Queen'), (b'Greatest Hits', None)]
    # the renderer's art name for each row: a lone name stock's own, a shared one with its album artist, else folder
    art_name = fw.fn('ringnav_art_name', C.c_int, C.c_char_p, C.c_uint, C.c_uint, C.c_char_p)
    out = C.create_string_buffer(256)
    keys = []
    for i, r in enumerate(shown):
        art_name(out, 256, i, field(r, 'album'))
        keys.append(out.value)
    assert keys == SPLIT_KEYS
    # the list's cover tasks take those keys: Blue's art, found by its name, stays found; the others look again
    assert fw.fn('ringnav_albumcovers', C.c_int, C.c_void_p)(lib.show) == 9
    assert [lib.task(i) for i in range(4)] == [(b'Blue', (b'\1', b'\1'))] + [(k, (b'\0', b'\0')) for k in SPLIT_KEYS[1:]]
    # Queen's cover comes in for its row; the same key finishing for ABBA's row marks nothing there
    done = fw.fn('ringnav_cover_done', None, C.c_int, C.c_int, C.c_char_p)
    done(2, 0, keys[2])
    done(1, 0, keys[2])
    assert [lib.task(i)[1] for i in (1, 2)] == [(b'\0', b'\0'), (b'\1', b'\0')]
    # Queen's row opens its own songs, under the big cover its row's key names
    fw.mock('stock_detail_trampoline', lambda *_: 0)
    fw.fn('ringnav_album_detail', C.c_int, C.c_int, C.c_void_p)(CLASS_ALBUMS, shown[2])
    classinfo(fw, b'Greatest Hits', b'Queen')
    load.rows = gh_songs(records)
    load(0xff10)
    assert load.shown() == [b'Queen 1', b'Queen 2']
    stand_in(O['ALBUMINFO_ROW'], struct.pack('<i', 2))
    fw.fn('ringnav_art_header', C.c_int, C.c_char_p, C.c_uint, C.c_char_p, C.c_char_p)(out, 256, b'%s', b'Greatest Hits')
    assert out.value == keys[2]


def test_many_albums_named_alike_keep_query_order_and_the_first_disc_without_rescanning_output(fw, records):
    lib = Library(fw)
    other = records.song(album=b'Blue', kind=4)
    unknown = records.song(id_=-1, kind=4)
    stock = lib.d.new([other, records.song(album=b'Greatest Hits', kind=4), unknown])
    albums = [records.song(album=b'Greatest Hits', album_artist=b'Artist %03d' % i, kind=4)
              for i in reversed(range(128))]
    albums.insert(5, records.song(album=b'GREATEST HITS', path=b'/m/Box/CD1/01.flac', kind=4))
    copies = [records.song(album=b'Greatest Hits', path=b'/m/Box/Disc 2/01.flac', kind=4),
              records.song(album=b'greatest hits', album_artist=b'ARTIST 127', kind=4)]
    lib.query('toolsQueryDbTable', albums + copies)
    out = lib.d.new()
    fw.fn('coverflow_split', None, C.c_void_p, C.c_void_p, C.c_int)(stock, out, 0)
    assert lib.d[out] == [other, *albums, unknown]
    assert len(fw.calls('fw_deque_at')) < 4 * len(albums)


def test_an_unknown_row_whose_query_finds_nothing_goes(fw, records):
    lib = Library(fw)
    rows = [records.song(artist=b'ABBA', kind=4), records.song(artist=b'Queen', kind=4), records.song(id_=-1, kind=4)]
    load = Localclass(fw, lib, rows)
    lib.query('getMusicBySonger', [])
    assert load(0xf004) == 2 and lib.d[lib.show] == rows[:2]
    assert fw.calls('getMusicBySonger')[0][1][0] == 0  # the Unknown row's query: untagged songs
    assert lib.d[lib.dir] == []


def test_an_unknown_row_with_songs_stays(fw, records):
    lib = Library(fw)
    rows = [records.song(artist=b'ABBA', kind=4), records.song(id_=-1, kind=4)]
    load = Localclass(fw, lib, rows)
    lib.query('getMusicBySonger', [records.song(name=b'untagged.flac')])
    assert load(0xf004) == 2 and lib.d[lib.show] == rows and lib.d[lib.dir] == []
    assert load.timers == []


@pytest.mark.parametrize('artist_type', [0, 1])
def test_artists_follow_the_artist_pages_own_setting(fw, records, artist_type):
    lib = Library(fw)
    fw.var('fw_ctx_artist_type', C.c_int).value = artist_type
    load = Localclass(fw, lib, [records.song(id_=-1, kind=4)])
    load(0xf004)
    assert fw.var('fw_ctx_g_artist_type', C.c_int).value == artist_type
    assert len(fw.calls('getMusicByAlbumArtist' if artist_type else 'getMusicBySonger')) == 1
    assert fw.var('library_music', C.c_int).value == 0  # put back


def songs_in_library(fw, n):
    """The library database as the empty list's song probe sees it: n songs of any kind, asked for as one row."""
    def run(db, sql, callback, ctx, *_):
        cells = (C.c_char_p * 1)(b'1')
        call = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_int, C.POINTER(C.c_char_p), C.c_void_p)(callback)
        return call(ctx, 1, cells, None) if n and callback else 0
    fw.mock('sqlite3_open', lambda path, db, *_: C.c_void_p.from_address(db).__setattr__('value', 0xdb) or 0)
    fw.mock('sqlite3_exec', run)


@pytest.mark.parametrize('cls, words', [(CLASS_ALBUMS, 'No albums'), (0xf004, 'No artists'), (0xf005, 'No composers'),
                                        (0xf006, 'No genres')])
@pytest.mark.parametrize('songs', [0, 1])
def test_an_empty_class_list_closes_its_page_once_open_and_says_so(fw, st, records, cls, words, songs):
    """No song of any kind: Update Library first. Songs but none for this list (a card of audiobooks): its word."""
    songs_in_library(fw, songs)
    ui = Ui(fw)
    lib = Library(fw)
    prompts = Prompts(fw)
    load = Localclass(fw, lib, [records.song(id_=-1, kind=4)])
    assert load(cls) == 0 and [ms for _, ms in load.timers] == [0]
    C.c_int.from_address(C.addressof(fw.var('fw_ctx_g_class_type', C.c_char))).value = cls
    page = ui.window('album_page' if cls == CLASS_ALBUMS else 'localclass_page')
    page.props['stage'] = O['WINDOW_STAGE_OPENED'] - 1
    run(load.timers[-1][0])
    assert [ms for _, ms in load.timers] == [0, O['EMPTY_POLL_MS']] and prompts.seen == []  # still opening: polled
    page.props['stage'] = O['WINDOW_STAGE_OPENED']
    run(load.timers[-1][0])
    assert [a[1] for _, a in fw.calls('window_manager_close_window_force')] == [page.addr]
    assert [p[3] for p in prompts.seen] == [words if songs else 'Update Library first']


def test_an_empty_list_whose_page_never_showed_only_says_so(fw, st, records):
    songs_in_library(fw, 1)
    ui = Ui(fw)
    lib = Library(fw)
    prompts = Prompts(fw)
    load = Localclass(fw, lib, [])
    load(0xf005)
    C.c_int.from_address(C.addressof(fw.var('fw_ctx_g_class_type', C.c_char))).value = 0xf005
    ui.window('localmusic_page')
    run(load.timers[-1][0])
    assert not fw.calls('window_manager_close_window_force') and [p[3] for p in prompts.seen] == ['No composers']


@pytest.mark.parametrize('page, shows', [('album_page', CLASS_ALBUMS), ('localclass_page', 0xf004)])
def test_an_empty_list_leaves_a_list_page_showing_another_class(fw, st, records, page, shows):
    songs_in_library(fw, 1)
    ui = Ui(fw)
    lib = Library(fw)
    prompts = Prompts(fw)
    load = Localclass(fw, lib, [])
    load(0xf005)  # Composers, empty
    C.c_int.from_address(C.addressof(fw.var('fw_ctx_g_class_type', C.c_char))).value = shows
    ui.window(page).props['stage'] = O['WINDOW_STAGE_OPENED']
    run(load.timers[-1][0])
    # the page on top lists another class: it stays, unpolled, and the toast says what was empty
    assert not fw.calls('window_manager_close_window_force') and len(load.timers) == 1
    assert [p[3] for p in prompts.seen] == ['No composers']


def test_an_empty_list_in_an_unscanned_library_says_to_update(fw, st, records):
    """A library whose table can't be read (never scanned) holds no song: the failed probe says Update Library first."""
    fw.mock('sqlite3_open', lambda *_: 14)
    ui = Ui(fw)
    prompts = Prompts(fw)
    load = Localclass(fw, Library(fw), [])
    load(0xf005)
    ui.window('localmusic_page')
    run(load.timers[-1][0])
    assert [p[3] for p in prompts.seen] == ['Update Library first']


@pytest.mark.parametrize('cls, query', [*DIRECT_QUERIES.items(), (0xf004, 'GetAllAlbumArtist')])
@pytest.mark.parametrize('n', [0, 3])
def test_top_level_lists_load_straight_into_the_showlist(fw, records, cls, query, n):
    lib = Library(fw)
    fw.var('fw_ctx_artist_type', C.c_int).value = int(query == 'GetAllAlbumArtist')
    songs = [records.song(title=b'%d' % i, path=b'/m/%d.flac' % i) for i in range(n)]
    lib.d[lib.show][:] = [records.song(title=b'stale')]
    lib.d[lib.dir][:] = [records.song(title=b'staged')]
    C.c_int.from_address(C.addressof(fw.var('fw_ctx_g_sort_flag', C.c_char))).value = 2
    load = Localclass(fw, lib)
    scope = fw.var('library_music', C.c_int)

    def fill(order, *_):
        assert scope.value == 1 and lib.staging() is lib.d[lib.show] and not lib.staging()
        if cls == 0xf001:
            assert order == 2
        lib.staging().extend(songs)
        return -1  # even on a partial read stock returns the number of rows actually staged

    fw.mock(query, fill)
    assert load(cls) == n and lib.d[lib.show] == songs and len(fw.calls(query)) == 1
    assert not scope.value and ctx_ptr(fw, 'tools_pdeq_directory').value == lib.dir and lib.d[lib.dir] == []
    assert not fw.calls('stock_localclass_trampoline') and fw.calls('music_nagvation_title')[0][1][0] == cls
    assert not fw.calls('fw_deque_assign') and not fw.calls('fw__create_deque')


@pytest.mark.parametrize('cls', [0xff20, 0xf00a, 0xf008, 0xf007])
def test_an_all_music_list_needs_no_second_copy(fw, records, cls):
    lib = Library(fw)
    Files(fw)
    rows = [records.song(title=b'A', path=b'/mnt/mmc/a.flac'), records.song(title=b'B', path=b'/mnt/mmc/b.flac')]
    load = Localclass(fw, lib, rows)
    assert load(cls) == 2 and load.shown() == [b'A', b'B']
    assert not fw.calls('fw__create_deque') and not fw.calls('fw_deque_assign')


def test_a_playlist_hides_its_spoken_songs(fw, records):
    lib = Library(fw)
    fw.mock('tk_str_start_with', lambda s, p, *_: C.string_at(s).startswith(C.string_at(p)))
    rows = [records.song(title=b'song', path=b'/mnt/mmc/Music/a.flac'), records.song(title=b'book', path=b'/mnt/mmc/x.m4b'),
            records.song(title=b'episode', path=b'/mnt/mmc/Podcasts/e.mp3'), records.song(title=b'chapter', path=b'/mnt/mmc/Audiobooks/c.mp3'),
            records.song(title=b'folder', path=b'/mnt/mmc/Podcasts', kind=4)]
    load = Localclass(fw, lib, rows)
    assert load(0xff20) == 2 and load.shown() == [b'song', b'folder']
    assert not fw.calls('fw__create_deque') and not fw.calls('fw_deque_assign')
    load.rows = [records.song(path=b'/mnt/mmc/Podcasts/show.mp3'), records.song(path=b'/mnt/mmc/x.m4b')]
    assert load(0xff20) == 0 and not load.shown()


@pytest.mark.parametrize('cls', [0xf00a, 0xf008, 0xf007])
def test_stored_lists_hide_discovery_and_take_the_librarys_titles(fw, records, cls):
    lib = Library(fw)
    Files(fw, {'/mnt/data/q2-library-scope': b'0/mnt/mmc/Discovery\n'})
    played = [records.song(title=b'Kept', path=b'/mnt/mmc/Music/a.flac'),
              records.song(path=b'/mnt/mmc/Music/b.cue', cue=60),  # played from Folder: no title
              records.song(title=b'Hidden', path=b'/mnt/mmc/Discovery/c.flac'),
              records.song(path=b'/mnt/mmc/Music/d.flac')]
    library = [records.song(title=b'Track 1', path=b'/mnt/mmc/Music/b.cue', cue=0),
               records.song(title=b'Track 2', path=b'/mnt/mmc/Music/b.cue', cue=60),
               records.song(title=b'Dee', path=b'/mnt/mmc/Music/d.flac')]
    lib.by_path(library)
    load = Localclass(fw, lib, played)
    assert load(cls) == 3 and load.shown() == [b'Kept', b'Track 2', b'Dee']
    # one query for the untitled rows' paths, never the whole library
    assert not fw.calls('getAllMusic') and len(lib.sent) == 1
    assert lib.sent[0].startswith('select * from songtable not indexed where fileurl in (')
    assert [p in lib.sent[0] for p in ("'/mnt/mmc/Music/b.cue'", "'/mnt/mmc/Music/d.flac'", 'a.flac', 'c.flac')] == [
        True, True, False, False]


def test_a_cue_track_takes_its_own_title_where_its_siblings_slot_comes_first(fw, records):
    lib = Library(fw)
    path = b'/mnt/mmc/Music/b.cue'
    first, second = records.song(title=b'Track 1', path=path), records.song(title=b'Track 2', path=path)
    # setup: a CUE start for the second whose key (the C's own listen_key) lands in the first's slot, the index of
    # two songs having 4 (at most half full)
    listen_key = fw.fn('listen_key', C.c_uint, C.c_void_p)
    start, taken = C.c_int.from_address(second + O['REC_CUE_START']), listen_key(first)
    for cue in range(1, 4096):
        start.value = cue
        if listen_key(second) & 3 == taken & 3 and listen_key(second) != taken:
            break
    assert listen_key(second) & 3 == taken & 3 and listen_key(second) != taken, 'no CUE start shares the first slot'
    lib.by_path([first, second])
    load = Localclass(fw, lib, [records.song(path=path, cue=start.value)])
    assert load(0xf007) == 1 and load.shown() == [b'Track 2']


@pytest.mark.parametrize('row', ['folder', 'pathless song'])
def test_a_stored_list_with_nothing_to_look_up_never_reads_the_library(fw, records, row):
    lib = Library(fw)
    # every song titled, but for a folder row, or a song with no path to find it by
    other = records.song(name=b'b.flac', kind=4 if row == 'folder' else 8)
    load = Localclass(fw, lib, [records.song(title=b'A', path=b'/mnt/mmc/a.flac'), other])
    assert load(0xf00a) == 2 and not fw.calls('getAllMusic') and not fw.calls('stock_dbquery_trampoline')


def test_an_untagged_song_with_no_path_reads_its_name_as_stored(fw, records):
    # track_name drops the extension the path's file name ends in; a record with no path keeps the name whole. The
    # stripping itself is test/patch.py's (iPod song rows): name, path and title sit 4 bytes apart on the Q2, which
    # no string placement here keeps readable together (Records)
    lib = Library(fw)
    load = Localclass(fw, lib, [records.song(name=b'01 Intro.flac'), records.song(title=b'Tagged'), records.song(name=b'dir', kind=4)])
    load(0xff11)
    assert load.shown() == [b'01 Intro.flac', b'Tagged', None]  # a tag stays; a folder row is left as it is


@pytest.mark.parametrize('cls, geom, shown', [(0xf004, 'GEOM_IPOD', 0), (0xf005, 'GEOM_IPOD', 1), (0xf005, 'GEOM_CLASSIC_LIGHT', 0)])
def test_a_class_rows_icon_shows_on_composers_and_genres_two_line_rows_only(fw, st, geometry, cls, geom, shown):
    names, _ = geometry
    st('geom').value = names[geom]
    ui = Ui(fw)
    row = ui.add('list_item', ui.window('localclass_page'))
    icon = ui.add('image', row, name='img_icon')
    C.c_int.from_address(C.addressof(fw.var('fw_ctx_g_class_type', C.c_char))).value = cls
    fw.mock('class_icon', lambda *_: 8)
    assert fw.fn('ringnav_class_icon', C.c_int, C.c_void_p, C.c_int)(row.addr, 2) == (8 if shown else 0)
    assert icon.visible == shown and len(fw.calls('class_icon')) == shown


# An artist's page.
class ArtistPage:
    """artistinfo_page: its navbar (hidden by iPod), tab_control with its pages and the albums grid."""
    def __init__(self, fw, ui, nav_shown=0):
        self.win = ui.window('artistinfo_page')
        self.win.props['anim_hint'] = b'htranslate'
        self.nav = ui.add('view', self.win, (0, 0, 375, 40), 'view_navbar')
        self.nav.visible = nav_shown
        self.tab = ui.add('tab_control', self.win, (0, 0, 375, 290), 'tab_control')
        self.pages = ui.add('pages', self.tab, (0, 50, 375, 240), 'pages_artistinfo')
        self.grid = ui.add('list_view', self.pages, (0, 0, 375, 240), 'list_view_album')


ARTIST_TITLE_SIZE = 0x200  # stock's title buffer, all of which artist_list's getFormatString may write


def artist(fw, stand_in, records, rows, songs, view=b'1', title=b'Queen', **config):
    lib = Library(fw)
    Config(fw, ARTISTCF=view, **config)
    stand_in(O['ARTIST_TITLE'], title.ljust(ARTIST_TITLE_SIZE, b'\0'))  # the whole buffer, put back whole
    classinfo(fw, artist=b'Queen')
    # The tab, the split and the grid each own their records. Reordering one cannot reorder another.
    def copy(r):
        return C.memmove(records.take(O['REC_SIZE']), r, O['REC_SIZE'])
    fw.mock('stock_artist_trampoline', lambda tab, *_: lib.d[lib.show].extend(map(copy, rows)) or len(rows))
    fw.mock('fw__deque_push_back', lambda q, r, *_: lib.d[q].append(copy(r)))
    lib.query('getMusicBySonger', songs)
    return lib


def queen(records):
    """The artist's albums tab as stock lists it, by name, and the artist's songs."""
    rows = [records.song(id_=-1, path=b'/m/x.flac', kind=4),
            records.song(album=b'Greatest Hits', artist=b'Queen', path=b'/m/Queen/GH/01.flac', kind=4),
            records.song(album=b'Covers', artist=b'Queen', path=b'/m/Tribute/Covers/01.flac', kind=4),
            records.song(album=b'A Night at the Opera', artist=b'Queen', path=b'/m/Queen/ANATO/01.flac', kind=4)]
    songs = [records.song(album=b'A Night at the Opera', path=b'/m/Queen/ANATO/0%d.flac' % i) for i in (1, 2)] + \
            [records.song(album=b'Greatest Hits', path=b'/m/Queen/GH/01.flac'), records.song(path=b'/m/x.flac')]
    return rows, songs


def tag(r, field, text):
    """r's tag as the firmware holds it: memory of its own."""
    libc = C.CDLL(None)
    libc.strdup.restype, libc.strdup.argtypes = C.c_void_p, [C.c_char_p]
    C.c_void_p.from_address(r + O[field]).value = libc.strdup(text)


@pytest.mark.parametrize('cls, field, at, key', [(0xff01, 'REC_ARTIST', 0x10d, 'SPLITARTISTS'), (0xff03, 'REC_GENRE', 0x30d, 'SPLITGENRES')])
@pytest.mark.parametrize('on', (0, 1))
def test_an_artists_or_a_genres_album_list_names_its_rows_by_the_page(fw, records, cls, field, at, key, on):
    lib = Library(fw)
    Config(fw, **{key: b'%d' % on})
    info = fw.var('fw_ctx_g_local_classinfo_save', C.c_char * 912)
    C.memmove(C.addressof(info) + at, b'Rock\0', 5)
    r = records.song(album=b'X', path=b'/m/X/1.flac', kind=4)
    tag(r, field, b'Pop; Rock')
    if cls == 0xff03:
        lib.query('getAlbumByGenre', [r])
    else:
        fw.mock('stock_localclass_trampoline', lambda cls, *_: lib.d[lib.show].append(r) or 1)
    fw.fn('ringnav_localclass', C.c_int, C.c_int)(cls)
    assert C.c_char_p.from_address(r + O[field]).value == (b'Rock' if on else b'Pop; Rock')


@pytest.mark.parametrize('on', (0, 1))
def test_an_artists_pages_albums_take_the_pages_name(fw, stand_in, records, on):
    ui = Ui(fw)
    ArtistPage(fw, ui)
    rows, songs = queen(records)
    lib = artist(fw, stand_in, records, rows, songs, view=b'0', SPLITARTISTS=b'%d' % on)
    stock = set(lib.d.lists)

    def destroy(q, *_):
        # Tag after the last temporary list goes. Here an 8-byte pointer overlaps the album name.
        del lib.d.lists[q]
        if lib.d.lists.keys() == stock:
            tag(lib.d[lib.show][1], 'REC_ARTIST', b'Queen; David Bowie')

    fw.mock('fw_deque_destroy', destroy)
    assert fw.fn('ringnav_artist_list', C.c_int, C.c_int)(1) == 4
    assert C.c_char_p.from_address(lib.d[lib.show][1] + O['REC_ARTIST']).value == (b'Queen' if on else b'Queen; David Bowie')


def test_an_artists_albums_tab_orders_its_albums_and_notes_their_ids(fw, st, stand_in, records):
    ui = Ui(fw)
    ArtistPage(fw, ui)
    rows, songs = queen(records)
    lib = artist(fw, stand_in, records, rows, songs, view=b'0')
    assert fw.fn('ringnav_artist_list', C.c_int, C.c_int)(1) == 4
    # the artist's own albums in the albums' order (no year without the database: as listed), the Unknown album
    # after them, then an album the artist has no song on
    assert [field(r, 'album') for r in lib.d[lib.show]] == [field(rows[i], 'album') for i in (1, 3, 0, 2)]
    assert not fw.calls('fw_deque_assign')
    album_id = fw.fn('album_id', C.c_uint, C.c_void_p)
    ids = C.cast(st('art_ids', C.c_void_p).value, C.POINTER(C.c_uint))
    # each row's album_id for the hold menu's album rating; the Unknown row names no album
    assert st('art_n', C.c_uint).value == 4 and [ids[i] for i in range(4)] == [album_id(rows[1]), album_id(rows[3]), 0, album_id(rows[2])]
    assert fw.var('library_music', C.c_int).value == 0
    out = C.create_string_buffer(64)
    fw.fn('ringnav_artist_art_name', C.c_int, C.c_char_p, C.c_uint, C.c_uint, C.c_char_p)(out, 64, 1, b'Stock')
    assert out.value == b'Stock'  # no name shared: stock's own key


@pytest.mark.parametrize('others', [0, 12])
def test_an_artist_album_prefers_its_folder_then_the_first_album_artist(fw, records, others):
    q = Deques(fw)
    rows = [records.song(album=b'LIVE', album_artist=b'Band', path=b'/m/First/1.flac'),
            records.song(album=b'Live', album_artist=b'Band', path=b'/m/Second/1.flac'),
            records.song(album=b'live', album_artist=b'Guests', path=b'/m/Third/CD1/1.flac')]
    rows.extend(records.song(album=b'Studio %d' % i) for i in range(others))
    albums = q.new(rows)
    index = fw.fn('artist_names', C.c_void_p, C.c_void_p)(albums)
    match = fw.fn('artist_album', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p)
    assert bool(index) == bool(others)
    for folder, want in [(b'Third/CD2', 2), (b'Elsewhere', 0)]:
        r = records.song(album=b'Live', artist=b'BAND', path=b'/m/' + folder + b'/2.flac')
        assert match(albums, index, r) == want
    libc.free(index)


@pytest.mark.parametrize('others', [0, 8])
def test_an_artists_albums_in_one_folder_are_each_their_own_and_no_one_else_s_lends(fw, records, others):
    q = Deques(fw)
    rows = [records.song(album=a, album_artist=aa, path=b'/m/All/%d.flac' % i)
            for i, (a, aa) in enumerate([(b'First', b'Band'), (b'Second', b'Band'), (b'Live', b'Guests')])]
    rows.extend(records.song(album=b'Studio %d' % i) for i in range(others))
    albums = q.new(rows)
    index = fw.fn('artist_names', C.c_void_p, C.c_void_p)(albums)
    match = fw.fn('artist_album', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p)
    at = [match(albums, index, records.song(album=a, artist=b'Band', path=p))
          for a, p in [(b'First', b'/m/All/8.flac'), (b'Second', b'/m/All/9.flac'), (b'Second', b'/m/Else/1.flac'), (b'Live', b'/m/Else/2.flac')]]
    libc.free(index)
    assert at == [0, 1, 1, -1]


def test_an_artists_grid_and_art_keys_do_not_scan_the_albums_per_row(fw, st, stand_in, records):
    ArtistPage(fw, Ui(fw))
    rows = [records.song(album=b'Live %03d' % i, path=b'/m/%d/1.flac' % i, kind=4) for i in range(120)]
    songs = [records.song(album=b'LIVE %03d' % i, path=b'/m/%d/2.flac' % i) for i in reversed(range(0, 120, 2))]
    lib = artist(fw, stand_in, records, rows, songs, view=b'0')
    reads = 0

    def at(q, i, *_):
        nonlocal reads
        reads += 1
        return lib.d[q][i]

    fw.mock('fw_deque_at', at)
    assert fw.fn('ringnav_artist_list', C.c_int, C.c_int)(1) == len(rows)
    order = rows[::2] + rows[1::2]  # the matches first, then every unmatched row in its original order
    assert [field(r, 'album') for r in lib.d[lib.show]] == [field(r, 'album') for r in order]
    ids = C.cast(st('art_ids', C.c_void_p).value, C.POINTER(C.c_uint))
    album_id = fw.fn('album_id', C.c_uint, C.c_void_p)
    assert ids[:len(rows)] == [album_id(r) for r in order]
    assert reads < 30 * len(rows)


def test_an_artists_grid_keeps_ready_covers_on_return(fw, stand_in, records):
    ArtistPage(fw, Ui(fw))
    rows, songs = queen(records)
    lib = artist(fw, stand_in, records, rows[1::2], songs, view=b'0')
    assert fw.fn('ringnav_artist_list', C.c_int, C.c_int)(1) == 2
    names = [field(r, 'album') for r in lib.d[lib.show]]
    lib.tasks(*names)
    fw.mock('albumcoverinfo_init', lambda *_: 9)
    covers = fw.fn('ringnav_artist_covers', C.c_int, C.c_void_p)
    assert covers(lib.show) == 0
    assert [lib.task(i) for i in range(2)] == [(name, (b'\1', b'\1')) for name in names]
    fw.var('library_gen', C.c_uint).value += 2
    assert covers(lib.show) == 9
    lib.tasks(*reversed(names))
    assert covers(lib.show) == 9


def test_an_artists_songs_tab_keeps_no_keys(fw, st, stand_in, records):
    ui = Ui(fw)
    ArtistPage(fw, ui)
    rows, songs = queen(records)
    artist(fw, stand_in, records, rows, songs)
    fw.fn('ringnav_artist_list', C.c_int, C.c_int)(1)
    assert st('art_n', C.c_uint).value == 4
    assert fw.fn('ringnav_artist_list', C.c_int, C.c_int)(0) == 4
    assert (st('art_n', C.c_uint).value, st('art_keys', C.c_void_p).value, st('art_ids', C.c_void_p).value) == (0, None, None)
    lib_covers = []
    fw.mock('albumcoverinfo_init', lambda list_, *_: lib_covers.append(list_) or 0)
    fw.fn('ringnav_artist_covers', C.c_int, C.c_void_p)(0x77)
    assert lib_covers == [0x77]


def test_an_artist_with_no_name_reads_unknown_artist(fw, stand_in, records):
    ui = Ui(fw)
    ArtistPage(fw, ui)
    fw.mock('getFormatString', lambda key, out, n, *_: C.memmove(out, b'Unknown Artist\0', 15) and 0)
    artist(fw, stand_in, records, [], [], title=b'(null)')
    fw.fn('ringnav_artist_list', C.c_int, C.c_int)(1)
    assert C.string_at(O['ARTIST_TITLE']) == b'Unknown Artist'
    assert [(C.string_at(a[0]), a[2]) for _, a in fw.calls('getFormatString')] == [(b'player_unknown', ARTIST_TITLE_SIZE)]


def test_grid_gives_the_artist_page_its_toolbar_back(fw, stand_in, records):
    ui = Ui(fw)
    page = ArtistPage(fw, ui)
    artist(fw, stand_in, records, [], [], view=b'0')
    params = []
    fw.mock('widget_set_self_layout_params', lambda w, *a: params.append((w, *(C.string_at(v) for v in a[:4]))))
    fw.fn('ringnav_artist_list', C.c_int, C.c_int)(1)
    assert page.nav.visible and page.tab.box == (0, 40, 375, 250)  # the tabs move down under it
    assert params == [(page.pages.addr, b'0', b'50', b'100%', b'200')]
    assert page.grid.box[3] == 200 and [a[0] for _, a in fw.calls('widget_layout')] == [page.tab.addr]


@pytest.mark.parametrize('view, shown', [(b'1', 0), (b'0', 1)])
def test_the_toolbar_stays_as_it_is_under_cover_flow_or_a_reload(fw, stand_in, records, view, shown):
    ui = Ui(fw)
    page = ArtistPage(fw, ui, nav_shown=shown)
    artist(fw, stand_in, records, [], [], view=view)
    fw.fn('ringnav_artist_list', C.c_int, C.c_int)(1)
    assert page.tab.box == (0, 0, 375, 290) and not fw.calls('widget_layout')


def test_cover_flow_view_opens_unseen_and_shows_the_page_again_if_it_cannot(fw, st, stand_in, records):
    ui = Ui(fw)
    page = ArtistPage(fw, ui)
    rows, songs = queen(records)
    artist(fw, stand_in, records, rows, songs)
    timers = []
    fw.mock('timer_add', lambda fn, ctx, ms, *_: timers.append((fn, ms)) or 3)
    fw.fn('ringnav_artist_list', C.c_int, C.c_int)(1)
    # the page goes unseen and without its slide until the covers are up
    assert page.win.props['anim_hint'] == b'' and [a[1] for _, a in fw.calls('widget_set_opacity')] == [0]
    assert st('art_cf_veil', C.c_void_p).value == page.win.addr and st('art_cf_timer').value == 3
    assert [ms for _, ms in timers] == [0]
    fw.fn('ringnav_artist_list', C.c_int, C.c_int)(1)  # a reload while it waits: once per page
    assert len(timers) == 1
    run(timers[0][0])  # no music albums for Cover Flow here: the page shows again with its slide back
    assert page.win.props['anim_hint'] == b'htranslate' and [a[1] for _, a in fw.calls('widget_set_opacity')] == [0, 0xff]
    assert not st('art_cf_win', C.c_void_p).value and not st('art_cf_veil', C.c_void_p).value
    destroy = [(fn, ctx) for w, evt, fn, ctx in ui.handlers if evt == O['EVT_DESTROY']]
    assert destroy == [(C.cast(fw.lib.library_pages__artist_cf_gone, C.c_void_p).value, page.win.addr)]


def test_a_closed_artist_page_is_forgotten(fw, st):
    gone = fw.fn('library_pages__artist_cf_gone', C.c_int, C.c_void_p, C.c_void_p)
    st('art_cf_win', C.c_void_p).value, st('art_cf_veil', C.c_void_p).value = 0x10, 0x20
    gone(0x30, None)
    assert (st('art_cf_win', C.c_void_p).value, st('art_cf_veil', C.c_void_p).value) == (0x10, 0x20)
    gone(0x10, None)
    gone(0x20, None)
    assert (st('art_cf_win', C.c_void_p).value, st('art_cf_veil', C.c_void_p).value) == (None, None)


def test_cover_flow_for_a_page_no_longer_on_top_drops_its_albums(fw, st, stand_in, records):
    ui = Ui(fw)
    page = ArtistPage(fw, ui)
    rows, songs = queen(records)
    lib = artist(fw, stand_in, records, rows, songs)
    lib.query('getAllFav', [songs[1]])
    timers = []
    fw.mock('timer_add', lambda fn, ctx, ms, *_: timers.append(fn) or 3)
    fw.fn('ringnav_artist_list', C.c_int, C.c_int)(1)
    pending, guests = st('art_cf_list', C.c_void_p).value, st('art_cf_guests', C.c_void_p).value
    favs = st('art_cf_favs', C.c_void_p).value
    assert [field(r, 'path') for r in lib.d[favs]] == [field(songs[1], 'path')]
    ui.window('playing_page')
    destroyed = len(fw.calls('fw_deque_destroy'))
    run(timers[0])
    assert [a[0] & 0xffffffff for _, a in fw.calls('fw_deque_destroy')[destroyed:]] == [pending, favs, guests]
    assert not st('art_cf_favs', C.c_void_p).value
    assert page.win.props['anim_hint'] == b'htranslate'


# An artist page's groupings over stock's songtable in sqlite3, as the Q2 runs them: toolsQueryDbTable is the build's
# hook (ringnav_library_query), whose stock body sqlite3 runs. Queen's albums; ABBA's GREATEST HITS and an audiobook of
# that name; a CUE image's two tracks; Innuendo's CD1 and CD2 folders, the second's name in capitals; Rock 'n' Roll;
# two untagged songs; Queen's Opera again in a folder database.ignore hides; and twenty albums no Queen song is on.
LIBRARY = [  # songtable's (id, fileurl, album, songer, albumsonger, year, track, cd_num)
    (1, '/mnt/mmc/Music/Queen/Opera/01.flac', 'A Night at the Opera', 'Queen', 'Queen', 1975, 1, 1),
    (2, '/mnt/mmc/Music/Queen/Opera/02.flac', 'A Night at the Opera', 'Queen', 'Queen', 1975, 2, 1),
    (3, '/mnt/mmc/Music/Queen/Hits/01.flac', 'Greatest Hits', 'Queen', 'Queen', 1981, 1, 1),
    (4, '/mnt/mmc/Music/Queen/Rock/01.flac', "Rock 'n' Roll", 'Queen', 'Queen', 1990, 1, 1),
    (5, '/mnt/mmc/Music/Queen/Live/live.flac', 'Live', 'Queen', 'Queen', 1986, 2, 1),
    (6, '/mnt/mmc/Music/Queen/Live/live.flac', 'Live', 'Queen', 'Queen', 1986, 1, 1),
    (7, '/mnt/mmc/Music/Queen/Innuendo/CD1/01.flac', 'Innuendo', 'Queen', '', 1991, 1, 1),
    (8, '/mnt/mmc/Music/Queen/Innuendo/CD2/01.flac', 'INNUENDO', 'Queen', '', 1991, 1, 2),
    (9, '/mnt/mmc/Music/Queen/loose.flac', '', 'Queen', '', None, None, None),
    (10, '/mnt/mmc/Hidden/Opera/01.flac', 'A Night at the Opera', 'Queen', 'Queen', 1975, 1, 1),
    (11, '/mnt/mmc/Music/ABBA/Hits/01.flac', 'GREATEST HITS', 'ABBA', 'ABBA', 1992, 1, 1),
    (12, '/mnt/mmc/Audiobooks/Hits/01.mp3', 'Greatest Hits', 'Narrator', 'Narrator', 2001, 1, 1),
    (13, '/mnt/mmc/Music/Misc/x.flac', None, 'Someone', None, None, None, None),
    *((14 + i, f'/mnt/mmc/Music/Other/{i:02}/01.flac', f'Album {i:02}', 'Other', 'Other', 2000 + i, 1, 1) for i in range(20))]
TAB_NAMES = {b'a night at the opera', b'greatest hits', b'innuendo', b'live', b"rock 'n' roll"}
# The page as the whole library's groupings left it (recorded from ed189751): the grid's rows in year order, newest
# first, with their art keys (Greatest Hits, which ABBA shares, by its album artist) and album ids, the Unknown row
# last; and Cover Flow's albums, each the music track's row of its album.
QUEEN_PAGE = [(b'Innuendo', None, 3261162207), (b"Rock 'n' Roll", None, 1791305937), (b'Live', None, 2642090867),
              (b'Greatest Hits', b'Greatest Hits\x1fQueen', 4034071902), (b'A Night at the Opera', None, 471665787),
              (None, None, 0)]
QUEEN_FLOW = [(b'Innuendo', b'', b'/mnt/mmc/Music/Queen/Innuendo/CD1/01.flac', 7),
              (b"Rock 'n' Roll", b'Queen', b'/mnt/mmc/Music/Queen/Rock/01.flac', 4),
              (b'Live', b'Queen', b'/mnt/mmc/Music/Queen/Live/live.flac', 6),
              (b'Greatest Hits', b'Queen', b'/mnt/mmc/Music/Queen/Hits/01.flac', 3),
              (b'A Night at the Opera', b'Queen', b'/mnt/mmc/Music/Queen/Opera/01.flac', 1),
              (None, None, b'/mnt/mmc/Music/Queen/loose.flac', -1)]
# a grouping's names: of_names's where, each name quoted ('' doubled)
NAMED = re.compile(r" and \(album collate nocase in \((?:'(?:[^']|'')*',?)*\)\)")
ROW = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_int, C.POINTER(C.c_char_p), C.POINTER(C.c_char_p))  # sqlite3_exec's


class Songtable:
    """library (LIBRARY's form) answering the library's queries: the SQL stock was asked to run (sent), each row's text
    through the C's own callback as sqlite3_exec hands it, and the names stock's row maker (album_row) made a record of
    (named); it skips a row with no name, as stock's does. refuse: a grouping by names fails (returns -1). index:
    songtable_album, which a library has after any scan."""
    def __init__(self, fw, lib, records, refuse=False, library=LIBRARY, index=False):
        self.lib, self.records, self.refuse, self.sent, self.named = lib, records, refuse, [], []
        self.db = sqlite3.connect(':memory:')
        self.db.execute(SONGTABLE)
        self.db.executemany('insert into songtable(id, fileurl, album, songer, albumsonger, year, track, cd_num) '
                            'values (?, ?, ?, ?, ?, ?, ?, ?)', library)
        if index:
            self.db.execute('create index songtable_album on songtable(album collate nocase)')
        hook = fw.fn('ringnav_library_query', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_int)
        fw.mock('toolsQueryDbTable', lambda db, sql, row, sort, *_: hook(db, sql, row, sort))
        fw.mock('stock_dbquery_trampoline', self.query)
        fw.mock('album_row', self.album_row)
        Files(fw, {'/mnt/data/q2-library-scope': b'0/mnt/mmc/Hidden\n'})  # its database.ignore

    def rows(self, sql):
        return [tuple(None if v is None else str(v).encode() for v in row) for row in self.db.execute(sql)]

    def query(self, db, sql, row, ctx, *_):
        self.sent.append(C.string_at(sql).decode())
        if self.refuse and NAMED.search(self.sent[-1]):
            return -1
        found = self.rows(self.sent[-1])
        for values in found:
            ROW(row)(ctx, len(values), (C.c_char_p * len(values))(*values), None)
        return len(found)

    def album_row(self, ctx, n, v, c, *_):
        col = C.cast(v, C.POINTER(C.c_char_p))
        if col[1]:
            self.named.append(col[1])
            self.lib.staging().append(self.records.song(id_=int(col[0]), album=col[1], artist=col[2], path=col[3], kind=4))
        return 0


def test_a_failed_cover_grouping_still_tries_the_music_query_on_the_stock_rows(fw, records):
    lib = Library(fw)
    db = Songtable(fw, lib, records, library=[(1, '/m/A/1.mp3', 'A', 'Artist', None, 0, 1, 1)])
    queries = []

    def fail_first(*args):
        queries.append(1)
        return -1 if len(queries) == 1 else db.query(*args)

    fw.mock('stock_dbquery_trampoline', fail_first)
    stock = lib.d.new([records.song(kind=4, id_=1, album=b'A', path=b'/m/A/2.mp3')])
    out = fw.fn('cover_albums', C.c_void_p, C.c_void_p)(stock)
    assert len(queries) == 2 and [field(r, 'path') for r in lib.d[out]] == [b'/m/A/1.mp3']
    assert len(lib.d.lists) == 4


def test_covers_keep_stock_rows_when_both_album_queries_fail(fw, records):
    lib = Library(fw)
    Songtable(fw, lib, records)
    fw.mock('stock_dbquery_trampoline', lambda *_: -1)
    stock = lib.d.new([records.song(kind=4, id_=1, album=b'A', path=b'/m/A/2.mp3')])
    assert fw.fn('cover_albums', C.c_void_p, C.c_void_p)(stock) == stock and len(lib.d[stock]) == 1
    assert len(lib.d.lists) == 4


@pytest.mark.parametrize('tag, loose, unknown', [(None, 'loose.mp3', True), ('', 'loose.mp3', True), ('', 'book.m4b', False)])
def test_cover_albums_groups_once_in_stock_order_with_the_first_music_track(fw, records, tag, loose, unknown):
    """CD1 has no music but sets the place of CD2 ahead of CD1Middle. The literal Unknown Album is a separate card."""
    lib = Library(fw)
    library = [
        (1, '/mnt/mmc/Live/CD1/01.m4b', 'Live', 'Reader', None, 0, 1, 1),
        (2, '/mnt/mmc/Live/CD1Middle/01.mp3', 'Live', 'B', '', 0, 1, 1),
        (3, '/mnt/mmc/Live/CD2/02.mp3', 'Live', 'C', '', 0, 2, 2),
        (4, '/mnt/mmc/Live/CD2/01.mp3', 'LIVE', 'D', None, 0, 1, 2),
        (5, '/mnt/mmc/Live/CD3/01.mp3', 'Live', 'E', None, 0, 1, 3),
        (6, '/mnt/mmc/Podcasts/show.mp3', 'Live', 'Host', 'VA', 0, 0, 1),
        (7, '/mnt/mmc/Hidden/01.mp3', 'Live', 'Hidden', 'VA', 0, 1, 1),
        (8, '/mnt/mmc/Show/02.mp3', 'live', 'Band', 'Va', 0, 2, 1),
        (9, '/mnt/mmc/Other/01.mp3', 'Unknown Album', 'Other', None, 0, 1, 1),
        (10, '/mnt/mmc/Audiobooks/01.mp3', 'Book', 'Reader', None, 0, 1, 1),
        (11, '/mnt/mmc/' + loose, tag, 'Solo', None, 0, 0, 0),
        (12, '/mnt/mmc/Box/CD1/01.m4b', 'Box', 'Reader', '', 0, 1, 1),
        (13, '/mnt/mmc/Box/CD2/01.mp3', 'Box', 'A', '', 0, 1, 2),
        (14, '/mnt/mmc/another/02.mp3', 'Live', 'Other', 'VA', 0, 2, 1)]  # Show before another, even with a scope marker
    db = Songtable(fw, lib, records, library=library, index=True)
    names = [records.song(kind=4, id_=i, album=name) for i, name in
             [(9, b'Unknown Album'), (1, b'Live'), (10, b'Book'), (12, b'Box'), (-1, b'Unknown Album')]]
    out = fw.fn('cover_albums', C.c_void_p, C.c_void_p)(lib.d.new(names))
    assert len(db.sent) == 1
    assert [C.c_int.from_address(r).value for r in lib.d[out]] == [9, 4, 2, 8, 13] + ([-1] if unknown else [])
    assert [(field(r, 'album'), field(r, 'artist'), field(r, 'album_artist'), field(r, 'path')) for r in lib.d[out][1:4]] == [
        (b'LIVE', b'D', None, b'/mnt/mmc/Live/CD2/01.mp3'), (b'Live', b'B', b'', b'/mnt/mmc/Live/CD1Middle/01.mp3'),
        (b'live', b'Band', b'Va', b'/mnt/mmc/Show/02.mp3')]
    assert len(lib.d.lists) == 4  # Library's three and the result


@pytest.mark.parametrize('config', [{}, {'CFCARDS': 0}], ids=('action covers', 'albums only'))
@pytest.mark.parametrize('hearted', [(1,), (0, 1, 2), ()])
def test_an_artists_favourites_include_every_hearted_track_on_an_album(fw, stand_in, records, hearted, config):
    """Opera's cover uses track one. Track two alone can give the artist a Favourites card, unless Show Action Covers is off."""
    ui = Ui(fw)
    ArtistPage(fw, ui)
    fw.mock('window_create', lambda *_: ui.window('coverflow_page').addr)
    fw.mock('widget_factory_create_widget', lambda f, kind, parent, x, y, w, *_: ui.new(C.string_at(kind).decode(), parent, x, y, w, 0))
    rows = [records.song(kind=4, path=p.encode(), album=(a or '').encode(), artist=b'Queen') for _, p, a, *_ in (LIBRARY[0], LIBRARY[2])]
    songs = [records.song(path=p.encode(), album=(a or '').encode(), album_artist=b'Queen') for _, p, a, *_ in LIBRARY[:3]]
    lib = artist(fw, stand_in, records, rows, songs, **config)
    Songtable(fw, lib, records)
    lib.query('getAllFav', [records.song(path=b'/m/other.flac'), *(songs[i] for i in reversed(hearted))])
    timers = []
    fw.mock('timer_add', lambda fn, ctx, ms, *_: timers.append(fn) or 3)
    fw.fn('ringnav_artist_list', C.c_int, C.c_int)(1)
    run(timers[0])
    c = cf(fw)
    # the two covers, then Favourites if any and All Albums
    assert len(ui.at[c.slide].children) == (2 if config else 3 + bool(hearted))
    shown = lib.d[c.favs] if c.favs else []
    assert [field(r, 'path') for r in shown] == [LIBRARY[i][1].encode() for i in hearted]
    assert len(fw.calls('getMusicBySonger')) == len(fw.calls('getAllFav')) == 1


def queen_open(fw, st, stand_in, records, refuse=False, index=False, **config):
    """Queen's page opened on its albums tab, under Cover Flow view: stock's tab (a row a name, by name, the Unknown
    row last) and Queen's songs. The grid's rows with their art keys and ids, Cover Flow's albums, and the queries."""
    tab = [(1, 'A Night at the Opera', '/mnt/mmc/Music/Queen/Opera/01.flac'), (3, 'Greatest Hits', '/mnt/mmc/Music/Queen/Hits/01.flac'),
           (7, 'Innuendo', '/mnt/mmc/Music/Queen/Innuendo/CD1/01.flac'), (6, 'Live', '/mnt/mmc/Music/Queen/Live/live.flac'),
           (4, "Rock 'n' Roll", '/mnt/mmc/Music/Queen/Rock/01.flac'), (-1, None, '/mnt/mmc/Music/Queen/loose.flac')]
    return artist_open(fw, st, stand_in, records, 'Queen', tab, LIBRARY, refuse, index, **config)


def artist_open(fw, st, stand_in, records, name, tab, library, refuse=False, index=False, **config):
    """name's page opened on its albums tab, under Cover Flow view, over library: stock's tab, tab's (id, album, path)
    rows, and the artist's songs, library's of that songer outside the hidden folder."""
    ui = Ui(fw)
    ArtistPage(fw, ui)
    tab = [records.song(id_=i, path=p.encode(), kind=4, **({'album': a.encode(), 'artist': name.encode()} if a else {}))
           for i, a, p in tab]
    songs = [records.song(album=(album or '').encode(), album_artist=(aa or '').encode(), path=path.encode())
             for i, path, album, songer, aa, *_ in library if songer == name and '/Hidden/' not in path]
    lib = artist(fw, stand_in, records, tab, songs, **config)
    db = Songtable(fw, lib, records, refuse, library, index)
    timers = []
    fw.mock('timer_add', lambda fn, ctx, ms, *_: timers.append(fn) or 3)
    assert fw.fn('ringnav_artist_list', C.c_int, C.c_int)(1) == len(tab)
    keys = C.cast(st('art_keys', C.c_void_p).value, C.POINTER(C.c_char_p))
    ids = C.cast(st('art_ids', C.c_void_p).value, C.POINTER(C.c_uint))
    page = [(field(r, 'album'), keys[i], ids[i]) for i, r in enumerate(lib.d[lib.show])]
    pending = list(lib.d[st('art_cf_list', C.c_void_p).value])
    run(timers[0])  # Cover Flow's albums: their query (no page opens here)
    flow = fw.fn('music_albums', C.c_void_p, C.c_void_p, C.c_int)(lib.d.new(pending), 1)
    as_shown = lambda r: (field(r, 'album'), field(r, 'album_artist'), field(r, 'path'), C.c_int.from_address(r).value)  # noqa: E731
    return page, [as_shown(r) for r in lib.d[flow]], db


@pytest.mark.parametrize('view', [b'0', b'1', b'2'])
@pytest.mark.parametrize('order, expected', [({}, [3, 2]), ({'YEAROLD': b'1'}, [2, 3]), ({'ARTISTAZ': b'1'}, [2, 3])])
@pytest.mark.parametrize('refuse', [False, True])
def test_hi_res_artist_views_take_only_qualifying_albums_art_and_years(fw, stand_in, records, view, order, expected, refuse):
    """Opera's first track is a CD reissue. The Hi-Res copy has its original date. The other albums are CD only."""
    ui = Ui(fw)
    ArtistPage(fw, ui)
    fw.mock('window_create', lambda *_: ui.window('coverflow_page').addr)
    fw.mock('widget_factory_create_widget', lambda f, kind, parent, x, y, w, *_: ui.new(C.string_at(kind).decode(), parent, x, y, w, 0))
    fw.var('hires_active', C.c_int).value = 1
    songs = [records.song(path=p.encode(), album=(a or '').encode(), album_artist=b'Queen') for _, p, a, *_ in LIBRARY[1:3]]
    lib = artist(fw, stand_in, records, [], songs, view=view, **order)
    db = Songtable(fw, lib, records, refuse)
    db.db.execute('update songtable set samprate=case when id in (2,3) then 96000 else 44100 end')
    db.db.execute('update songtable set year=2020 where id=1')

    def tab(*_):
        sql = b"select id,album,songer,fileurl from songtable where songer like 'Queen' group by album COLLATE NOCASE"
        n = fw.fn('toolsQueryDbTable', C.c_int, C.c_char_p, C.c_char_p, C.c_void_p, C.c_int)(
            b'/mnt/data/database.db', sql, C.cast(fw.lib.album_row, C.c_void_p), 0)
        lib.d[lib.show][:] = lib.staging()
        lib.staging().clear()
        return n
    fw.mock('stock_artist_trampoline', tab)
    timers = []
    fw.mock('timer_add', lambda fn, ctx, ms, *_: timers.append(fn) or 3)
    assert fw.fn('ringnav_artist_list', C.c_int, C.c_int)(1) == 2
    paths = [LIBRARY[i - 1][1].encode() for i in expected]
    assert [field(r, 'path') for r in lib.d[lib.show]] == paths
    if view == b'0':
        assert not timers
    else:
        run(timers[0])
        assert [field(r, 'path') for r in lib.d[cf(fw).albums]] == paths
        assert fw.var('library_music', C.c_int).value == 0  # Search still finds audiobooks and podcasts


def test_an_artists_page_groups_only_its_tabs_names(fw, st, stand_in, records):
    """The tab's split, its year order and Cover Flow's music albums read the albums of the tab's names alone, case
    aside, others' too (their art keys'), each name quoted and the folder markers expanded, and no untagged songs:
    Cover Flow keeps the Unknown row as given. Each grouping's rows are the whole library's of those names, so the
    page comes out as it did when they were the whole library's."""
    page, flow, db = queen_open(fw, st, stand_in, records)
    assert page == QUEEN_PAGE and flow == QUEEN_FLOW
    # their queries: the tab's names alone (none of the twenty)
    assert {n.lower() for n in db.named} == TAB_NAMES
    split, year, cover_flow, again = db.sent
    assert cover_flow == again and '*10000 end) desc,album' in year
    hidden = "case when substr(fileurl,1,16)='/mnt/mmc/Hidden/' collate nocase then 0 else 1 end"
    for sql in (split, year, cover_flow):
        assert " and (album collate nocase in (" in sql and "'Rock ''n'' Roll'" in sql and 'Album 00' not in sql, sql
        assert hidden in sql and '/*q2-library-scope*/' not in sql and 'from (select' not in sql, sql
        assert 'or album is null' not in sql and len(NAMED.findall(sql)) == 1, sql
        assert_of_names(db, sql, TAB_NAMES)


def assert_of_names(db, sql, names):
    """sql's rows are the whole library's rows of names, in its order."""
    whole = db.rows(NAMED.sub('', sql))
    assert db.rows(sql) == [r for r in whole if (r[1] or b'').lower() in names], sql


def test_an_artists_groupings_that_fail_by_name_read_the_whole_library(fw, st, stand_in, records):
    page, flow, db = queen_open(fw, st, stand_in, records, refuse=True)
    assert page == QUEEN_PAGE and flow == QUEEN_FLOW
    assert [bool(NAMED.search(sql)) for sql in db.sent] == [True, False] * 4  # each by names, then as before


def test_an_artists_groupings_by_name_search_songtable_album(fw, st, stand_in, records):
    """With songtable_album, which a library has after any scan, each grouping finds its names' songs through it,
    and its rows are still the whole library's of those names, in its order."""
    page, flow, db = queen_open(fw, st, stand_in, records, index=True)
    assert page == QUEEN_PAGE and flow == QUEEN_FLOW
    for sql in db.sent:
        assert 'songtable_album' in ' '.join(str(r[-1]) for r in db.db.execute('explain query plan ' + sql)), sql
        assert_of_names(db, sql, TAB_NAMES)


@pytest.mark.parametrize('refuse', [False, True])
def test_an_artists_albums_in_a_to_z_order_group_only_its_tabs_names(fw, st, stand_in, records, refuse):
    """Playback's Artist album order A-Z (ARTISTAZ): the order's grouping (SORT_SQL by name) by the tab's names gives
    the page the whole library's grouping gives it (refuse)."""
    page, flow, db = queen_open(fw, st, stand_in, records, refuse, ARTISTAZ=b'1')
    az = lambda rows: sorted(rows[:-1], key=lambda r: r[0].lower()) + rows[-1:]  # noqa: E731
    assert page == az(QUEEN_PAGE) and flow == az(QUEEN_FLOW)
    order = db.sent[2 if refuse else 1]
    assert order.endswith(' order by album COLLATE NOCASE') and NAMED.search(order), order
    assert_of_names(db, order, TAB_NAMES)


# Various Artists' 300 albums, every seventh with a ' in its name and every third also another artist's under its name
# in capitals; a loose song; and twenty albums no song of theirs is on.
VARIOUS = [f"Rock 'n' Mix {i:03}" if i % 7 == 0 else f'Mix {i:03}' for i in range(300)]
VARIOUS_LIBRARY = [
    *((1 + i, f'/mnt/mmc/Music/VA/{i:03}/01.flac', a, 'Various Artists', 'Various Artists', 1950 + i % 70, 1, 1)
      for i, a in enumerate(VARIOUS)),
    *((1001 + i, f'/mnt/mmc/Music/Other/{i:03}/01.flac', a.upper(), 'Other', 'Other', 1990, 1, 1)
      for i, a in enumerate(VARIOUS) if i % 3 == 0),
    (2001, '/mnt/mmc/Music/VA/loose.flac', '', 'Various Artists', '', None, None, None),
    *((3001 + i, f'/mnt/mmc/Music/Else/{i:02}/01.flac', f'Album {i:02}', 'Else', 'Else', 2000 + i, 1, 1) for i in range(20))]


def test_an_artists_long_list_of_names_is_sent_whole(fw, st, stand_in, records):
    """Various Artists' 300 names, far past the 2 KB library_query's wrap holds: each grouping is sent once, by all its
    names, never refused, and its rows are the whole library's of those names, in its order."""
    order = sorted(range(len(VARIOUS)), key=lambda i: VARIOUS[i].lower())  # stock's tab: by name
    tab: list[tuple[int, str | None, str]] = [(1 + i, VARIOUS[i], f'/mnt/mmc/Music/VA/{i:03}/01.flac') for i in order]
    tab.append((-1, None, '/mnt/mmc/Music/VA/loose.flac'))  # the Unknown row
    page, flow, db = artist_open(fw, st, stand_in, records, 'Various Artists', tab, VARIOUS_LIBRARY)
    names = {a.lower().encode() for a in VARIOUS}
    assert {n.lower() for n in db.named} == names
    split, year, cover_flow, again = db.sent  # once each: no whole-library query after
    assert cover_flow == again and len(split) > 2048
    for sql in (split, year, cover_flow):
        assert len(NAMED.findall(sql)) == 1 and "'Rock ''n'' Mix 007'" in sql and 'Album 00' not in sql, sql
        assert_of_names(db, sql, names)
    assert len(page) == len(flow) == len(tab) and page[-1][0] is None and flow[-1][3] == -1


def test_an_artist_with_no_untagged_song_has_no_unknown_album(fw, st, stand_in, records):
    """Stock's Unknown row over the artist's covers: the songs decide, not the row."""
    tab: list[tuple[int, str | None, str]] = [(1 + i, VARIOUS[i], f'/mnt/mmc/Music/VA/{i:03}/01.flac') for i in range(12)]
    tab.append((-1, None, '/mnt/mmc/Music/Else/loose.flac'))
    songs = [s for s in VARIOUS_LIBRARY if s[3] != 'Various Artists' or s[0] <= 12]
    _, flow, _ = artist_open(fw, st, stand_in, records, 'Various Artists', tab, songs)
    assert len(flow) == 12 and all(r[3] != -1 for r in flow)


GUESTS = [  # songs with Queen in their Artist tag beside LIBRARY's, as credits or not
    (40, '/mnt/mmc/Music/OST/Highlander/01.flac', 'Highlander', 'Queen', 'Various Artists', 1986, 1, 1),
    (41, '/mnt/mmc/Music/Bowie/Duets/01.flac', 'Duets', 'David Bowie & Queen', 'David Bowie', 1982, 1, 1),
    (42, '/mnt/mmc/Music/Comp/Hot Space/01.flac', 'Hot Space', 'Queen feat. David Bowie', 'Queen', 1982, 2, 1),
    (43, '/mnt/mmc/Music/Queen/Opera/03.flac', 'A Night at the Opera', 'Queen & Guest', 'Queen', 1975, 3, 1),
    (44, '/mnt/mmc/Music/Latifah/01.flac', 'Black Reign', 'Queen Latifah', 'Queen Latifah', 1993, 1, 1),
    (45, '/mnt/mmc/Music/QR/01.flac', 'Empire', 'Queensryche', 'Queensryche', 1990, 1, 1),
    (46, '/mnt/mmc/Audiobooks/Q/01.mp3', 'Story', 'Queen & Narrator', 'Narrator', 2001, 1, 1),
    (47, '/mnt/mmc/Hidden/Q/01.flac', 'Hidden', 'Queen & Guest', 'Guest', 2001, 1, 1)]


def guest_read(fw, records, artist_type, name=b'Queen', during=lambda db: None):
    """coverflow_artist_songs over LIBRARY and GUESTS with stock's own query of the page's artist (Queen), its SQL
    through library_query as stock sends it and each row through the C's row maker, as sqlite3_exec hands it: the
    artist's songs' ids, the guests' (None for no deque) and the SQL sent. during(db) runs as stock's query starts."""
    lib = Library(fw)
    db = Songtable(fw, lib, records, library=LIBRARY + GUESTS)
    classinfo(fw, artist=b'Queen')
    fw.var('fw_ctx_artist_type', C.c_int).value = artist_type
    hook = fw.fn('ringnav_library_query', C.c_int, C.c_void_p, C.c_char_p, C.c_void_p, C.c_int)
    maker = C.cast(fw.lib.db_song_row_callback, C.c_void_p).value
    where = b'albumsonger' if artist_type else b'songer'
    fw.mock('getMusicByAlbumArtist' if artist_type else 'getMusicBySonger', lambda who, *_: during(db) or hook(
        b'/mnt/data/database.db', b"select * from songtable where %s like '%s'" % (where, C.string_at(who)), maker, 0))

    def song(ctx, n, v, c, *_):
        col = C.cast(v, C.POINTER(C.c_char_p))
        lib.staging().append(records.song(id_=int(col[0]), path=col[2], album=col[3], artist=col[4], album_artist=col[8]))
        return 0
    fw.mock('db_song_row_callback', song)
    guests = C.c_void_p()
    songs = fw.fn('coverflow_artist_songs', C.c_void_p, C.c_void_p, C.c_char_p, C.POINTER(C.c_void_p))(
        C.cast(fw.lib.library_pages__artist_songs, C.c_void_p), name, C.byref(guests))
    assert fw.var('cf_guests_where', C.c_void_p).value is None and fw.var('library_music', C.c_int).value == 0
    return lib, songs, guests.value, db.sent[-1]


def ids(lib, q):
    return {C.c_int.from_address(r + O['REC_ID']).value for r in lib.d[q]}


# An artist's covers' Also Appears On… card reads its songs from the artist's own query (the songs' read already reads
# the whole table, no index has the Artist tag): stock's where, then a LIKE and a whole-word GLOB on the tag, and the
# rows each its own: the artist's as stock's where has them (Album Artist's by the album artist, else the Artist), a
# song that credits it besides a guest (not Queen Latifah, nor Queensryche), the rest none. Music alone, outside the
# hidden folders. The guests' albums with no song of the artist's own covers, one each, are the card's.
@pytest.mark.parametrize('artist_type, own, guests, also', (
    (0, {1, 2, 3, 4, 5, 6, 7, 8, 9, 40}, {41, 42, 43}, [b'Duets', b'Hot Space']),
    (1, {1, 2, 3, 4, 5, 6, 7, 8, 9, 42, 43}, {40, 41}, [b'Duets', b'Highlander'])))
def test_an_artists_covers_read_the_songs_that_credit_it_with_its_own(fw, records, artist_type, own, guests, also):
    lib, mine, theirs, sql = guest_read(fw, records, artist_type)
    assert ids(lib, mine) == own and ids(lib, theirs) == guests
    assert sql.count(" or (songer like '%Queen%' and ' '||lower(songer)||' ' glob '*[^a-z0-9]queen[^a-z0-9]*')") == 1
    covers = lib.d.new(records.song(id_=i, album=a, album_artist=aa, path=p, kind=4) for a, aa, p, i in QUEEN_FLOW)
    appearances = fw.fn('appearances', C.c_void_p, C.c_void_p, C.c_void_p)
    assert sorted(field(r, 'album') for r in lib.d[appearances(theirs, covers)]) == also
    on_own = lib.d.new(r for r in lib.d[theirs] if C.c_int.from_address(r + O['REC_ID']).value == 43)
    assert not appearances(on_own, covers) and not appearances(lib.d.new(), covers)  # its own album alone, none


@pytest.mark.parametrize('artist_type', [0, 1])
def test_hi_res_filters_both_an_artists_songs_and_also_appears_on(fw, records, artist_type):
    fw.var('hires_active', C.c_int).value = 1

    def rates(db):
        db.db.execute('update songtable set samprate=case when id in (2,41) then 96000 else 44100 end')
    lib, mine, theirs, _ = guest_read(fw, records, artist_type, during=rates)
    assert ids(lib, mine) == {2} and ids(lib, theirs) == {41}


# Split Artists: a song whose tag names the artist among others is the artist's own, not a guest's.
def test_a_split_tags_song_is_the_artists_own_with_split_artists(fw, records):
    Config(fw, SPLITARTISTS=b'1')
    lib, mine, theirs, _ = guest_read(fw, records, 0)
    assert 42 in ids(lib, mine) and ids(lib, theirs) == {41, 43}


# Stock's Add to Playlist thread (batch_add_file) queries through library_query while an artist's read runs: its SQL
# has no guests' term and its rows go to the row maker it gave. The music filter is library_music's, as before.
def test_another_threads_query_during_the_read_gets_stocks_sql_and_row_maker(fw, records):
    hook = fw.fn('ringnav_library_query', C.c_int, C.c_void_p, C.c_char_p, C.c_void_p, C.c_int)
    maker, seen = C.cast(fw.lib.db_song_row_callback, C.c_void_p).value, []
    fw.mock('fw_pthread_self', lambda *_: threading.get_ident())  # the calling thread's, as glibc's

    def add_thread(db):
        fw.mock('stock_dbquery_trampoline', lambda _, sql, row, *__: seen.append((C.string_at(sql), row)) or 0)
        t = threading.Thread(target=hook, args=(b'/mnt/data/database.db', b"select * from songtable where album like 'Duets'",
                                                maker, 0))
        t.start(), t.join()
        fw.mock('stock_dbquery_trampoline', db.query)
    lib, mine, theirs, sql = guest_read(fw, records, 0, during=add_thread)
    assert ids(lib, theirs) == {41, 42, 43} and " or (songer like" in sql  # the read's own query kept its term
    [(other, row)] = seen
    assert b" or (songer like" not in other and other.endswith(b") where album like 'Duets'") and row == maker


# No guests, and stock's query alone, for an empty name or one with LIKE's % or _: stock's where matches them as
# wildcards, so the songs it calls the artist's would not be the ones it names.
@pytest.mark.parametrize('name', (b'', b'100%', b'Sun_Ra'))
def test_an_artist_whose_name_like_would_misread_has_no_guests(fw, records, name):
    lib, mine, theirs, sql = guest_read(fw, records, 0, name)
    assert theirs is None and ids(lib, mine) == {1, 2, 3, 4, 5, 6, 7, 8, 9, 40} and 'glob' not in sql


# The name in the term: ' doubled for SQL, and in the GLOB lower case with * ? [ bracketed, so it is matched as written.
@pytest.mark.parametrize('name, like, glob', (
    (b"Guns N' Roses", b"%Guns N'' Roses%", b"*[^a-z0-9]guns n'' roses[^a-z0-9]*"),
    (b'*NSYNC?[1]', b'%*NSYNC?[1]%', b'*[^a-z0-9][*]nsync[?][[]1][^a-z0-9]*')))
def test_an_artists_term_quotes_its_name_as_written(fw, records, name, like, glob):
    *_, sql = guest_read(fw, records, 0, name)  # Songtable runs it: a quoting slip fails there
    assert b" or (songer like '%s' and ' '||lower(songer)||' ' glob '%s')" % (like, glob) in sql.encode()


@pytest.mark.parametrize('tag, name, credited', (
    (b'Queen', b'Queen', 1), (b'QUEEN', b'queen', 1), (b'David Bowie & Queen', b'Queen', 1),
    (b'Queen feat. David Bowie', b'David Bowie', 1), (b'A ft B', b'B', 1), (b'A featuring B', b'B', 1),
    (b'A, B, C', b'B', 1), (b'A / B', b'B', 1), (b'A; B', b'B', 1), (b'A (with B)', b'B', 1), (b'B (feat. A)', b'B', 1),
    ('周杰伦、费玉清'.encode(), '费玉清'.encode(), 1),
    (b'Earth, Wind & Fire feat. The Emotions', b'Earth, Wind & Fire', 1), (b'Queen Latifah', b'Queen', 0),
    (b'Queensryche', b'Queen', 0), (b'Avalanche', b'Ava', 0), (b'The Queen Is Dead', b'Queen', 0),
    (b'The Fresh Prince', b'Prince', 0), (b'U2 feat. Guest', b'U2', 1),
    (b'Daft Punk', b'Punk', 0), (b'feat. Queen', b'Queen', 1), (b'A ft. B', b'B', 1), (b'A feat B', b'B', 1),
    (b'Queen Latifah & Queen', b'Queen', 1),
    (b'A feather B', b'A', 0), (b'Simon and Garfunkel', b'Simon', 0), (None, b'Queen', 0)))
def test_a_tag_credits_a_name_it_holds_whole_or_joins_to_others(fw, tag, name, credited):
    assert fw.fn('coverflow_albums__credits', C.c_int, C.c_char_p, C.c_char_p)(tag, name) == credited


@pytest.mark.parametrize('count', [1, -1])  # A partial stock read still needs the music filter.
def test_the_albums_list_and_rated_albums_still_group_the_whole_library(fw, records, count):
    lib = Library(fw)
    db = Songtable(fw, lib, records)
    Localclass(fw, lib, [records.song(id_=1, album=b'A Night at the Opera', kind=4)])(CLASS_ALBUMS)
    fw.mock('getAllAlbum', lambda *_: lib.staging().append(records.song(id_=3, album=b'Greatest Hits', kind=4)) or count)
    assert fw.fn('coverflow_rated', C.c_int)() == 0  # no album has hearts: no ratings file
    assert len(db.sent) == 2 and not any(NAMED.search(sql) for sql in db.sent)
    assert 'from (select * from songtable where' in db.sent[0]  # the Albums list's, music alone
    assert ('min(case when ' in db.sent[1]) == (count > 0)
    assert {b'album 00', b'album 19', b'greatest hits'} <= {n.lower() for n in db.named}


@pytest.mark.parametrize('column', ['songer', 'albumsonger', 'composer', 'style'])
@pytest.mark.parametrize('group', ['', ' group by album COLLATE NOCASE'])
def test_category_queries_check_the_tag_before_the_path_and_group_only_music(fw, records, column, group):
    db = Songtable(fw, Library(fw), records, index=True)
    query = fw.fn('ringnav_library_query', C.c_int, C.c_void_p, C.c_char_p, C.c_void_p, C.c_int)
    fw.var('library_music', C.c_int).value = 1
    name = "O'Neil albumsonger group by album COLLATE NOCASE"
    db.db.execute("update songtable set songer=?, composer=?, style=?, albumsonger='' where id in (1,2,3,10,12)",
                  (name, name, name))
    term = column + " like '" + name.replace("'", "''") + "'"
    sql = 'select id,album,fileurl from songtable where ' + term + group
    query(None, sql.encode(), C.cast(ROW(lambda *_: 0), C.c_void_p), 0)
    sent = db.sent[-1]
    assert sent.index(" like 'O''Neil") < sent.index('fileurl not like')
    assert [r[0] for r in db.rows(sent)] == ([b'1', b'3'] if group else [b'1', b'2', b'3'])
    if group:
        plan = ' '.join(step[-1] for step in db.db.execute('explain query plan ' + sent))
        assert ('not indexed' in sent) == (column != 'style')
        if column != 'style':
            assert 'songtable_album' not in plan
        db.db.execute('drop index songtable_album')
        assert [r[0] for r in db.rows(sent)] == [b'1', b'3']


@pytest.mark.parametrize('term', ['songer=""', "songer like '%Queen%'", "composer like '_'", "style like 'Rock'"])
def test_broad_album_groups_keep_the_index_order(fw, records, term):
    db = Songtable(fw, Library(fw), records, index=True)
    fw.var('library_music', C.c_int).value = 1
    sql = 'select id,album,songer,fileurl from songtable where ' + term + ' group by album COLLATE NOCASE'
    query = fw.fn('ringnav_library_query', C.c_int, C.c_void_p, C.c_char_p, C.c_void_p, C.c_int)
    query(None, sql.encode(), C.cast(ROW(lambda *_: 0), C.c_void_p), 0)
    assert 'not indexed' not in db.sent[-1]


@pytest.mark.parametrize('column', ['album', 'albumsonger'])
def test_an_oversize_rewrite_marks_the_load_failed_before_stock_runs(fw, column):
    fw.var('library_music', C.c_int).value = 1
    sql = "select * from songtable where %s like '%s'" % (column, "x" * 2048)
    query = fw.fn('ringnav_library_query', C.c_int, C.c_void_p, C.c_char_p, C.c_void_p, C.c_int)
    assert query(None, sql.encode(), None, 0) == -1
    assert not fw.calls('stock_dbquery_trampoline') and fw.var('library_failed', C.c_uint).value == 1


def test_album_artist_substitution_ignores_sql_in_the_album_name(fw, records):
    db = Songtable(fw, Library(fw), records)
    query = fw.fn('ringnav_library_query', C.c_int, C.c_void_p, C.c_char_p, C.c_void_p, C.c_int)
    album = "It's ifnull(albumsonger ORDER BY time_create asc;"
    db.db.execute('update songtable set album=? where id=7', (album,))
    sql = "select id from songtable where album like 'It''s ifnull(albumsonger ORDER BY time_create asc;' and albumsonger like 'Queen'"
    query(None, sql.encode(), C.cast(ROW(lambda *_: 0), C.c_void_p), 0)
    assert db.rows(db.sent[-1]) == [(b'7',)]  # no album artist, so the real column takes the artist fallback


def test_a_quoted_table_name_does_not_scope_an_unrelated_query(fw, records):
    db = Songtable(fw, Library(fw), records)
    fw.var('library_music', C.c_int).value = 1
    query = fw.fn('ringnav_library_query', C.c_int, C.c_void_p, C.c_char_p, C.c_void_p, C.c_int)
    sql = "select 'It''s from songtable' as name"
    query(None, sql.encode(), C.cast(ROW(lambda *_: 0), C.c_void_p), 0)
    assert db.sent == [sql]


def test_the_unknown_check_tests_the_tag_before_the_music_filter(fw, records):
    """The Unknown row's check (library_first) asks stock's bare where first and the music filter after it, which SQLite
    tests in that order, and finds what the wrapped query finds; a where with a space in it is wrapped as before."""
    db = Songtable(fw, Library(fw), records)
    query = fw.fn('ringnav_library_query', C.c_int, C.c_void_p, C.c_char_p, C.c_void_p, C.c_int)
    music, first = fw.var('library_music', C.c_int), fw.var('library_first', C.c_int)
    none = C.cast(ROW(lambda *_: 0), C.c_void_p)
    db.db.executemany("insert into songtable(id, fileurl, album) values (?, ?, '')",  # untagged, not music, ahead of 9
                      [(-2, '/mnt/mmc/Audiobooks/Book/01.mp3'), (-1, '/mnt/mmc/Hidden/loose.flac')])
    music.value = first.value = 1
    query(None, b'select * from songtable where album=""', none, 0)
    query(None, b'select * from songtable where album="" order by id', none, 0)
    query(None, b'select * from songtable where album="" or 1', none, 0)
    tag_first, wrapped, spaced = db.sent[-3:]
    assert tag_first.startswith('select * from songtable where album="" collate nocase and (fileurl not like') and tag_first.endswith(') limit 1')
    assert wrapped.startswith('select * from (select * from songtable where fileurl not like') and wrapped.endswith('order by id limit 1')
    assert spaced.startswith('select * from (select * from songtable where fileurl not like') and spaced.endswith(' or 1 limit 1')
    query(None, b'select * from songtable where albumsonger=""', none, 0)  # Album Artist's, after its rewrite
    assert db.sent[-1].startswith("select * from songtable where ifnull(nullif(albumsonger,''),songer)=\"\" collate nocase and (fileurl not like")
    assert db.sent[-1].endswith(') limit 1')
    query(None, b'select * from songtable where id=9', none, 0)  # one term, but no tag's ="": wrapped, compared as it is
    assert db.sent[-1].startswith('select * from (select * from songtable where fileurl not like') and db.sent[-1].endswith(') where id=9 limit 1')
    first.value = 0
    query(None, b'select * from songtable where album=""', none, 0)  # the row's own songs: the same query without the limit
    songs = db.sent[-1]
    assert songs + ' limit 1' == tag_first
    music_where = tag_first[tag_first.index(' and (') + 6:-len(') limit 1')]
    as_wrapped = 'select * from (select * from songtable where ' + music_where + ') where album=""'  # as it was sent before
    db.db.executemany("insert into songtable(id, fileurl, album) values (?, ?, '')", [
        (1000, '/mnt/mmc/Music/Loose/b.flac'), (1001, '/mnt/mmc/Podcasts/Show/1.mp3'), (1002, '/mnt/mmc/Music/Loose/a.flac')])
    assert [r[0] for r in db.rows(songs)] == [r[0] for r in db.rows(as_wrapped)] == [b'9', b'1000', b'1002']
    db.db.execute('create index songtable_album on songtable(album collate nocase)')
    assert [r[0] for r in db.rows(songs)] == [r[0] for r in db.rows(as_wrapped)] == [b'9', b'1000', b'1002']
    assert [r[0] for r in db.rows(tag_first)] == [b'9']  # the first loose song
    db.db.execute("update songtable set album = 'Loose' where id in (9, 1000, 1002)")
    assert db.rows(tag_first) == db.rows(songs) == []  # no untagged music song: the spoken and the hidden ones aren't found


def test_the_unknown_check_compares_the_tag_nocase_and_albums_searches_its_index(fw, records):
    """An Unknown row's tag test is compared NOCASE, in its check and in its songs. It finds the songs stock's own
    comparison finds, whatever a tag holds, and with songtable_album, which any scanned library has, Albums' two search
    that index, not the table."""
    db = Songtable(fw, Library(fw), records, index=True)
    query = fw.fn('ringnav_library_query', C.c_int, C.c_void_p, C.c_char_p, C.c_void_p, C.c_int)
    music, first = fw.var('library_music', C.c_int), fw.var('library_first', C.c_int)
    none = C.cast(ROW(lambda *_: 0), C.c_void_p)
    music.value = first.value = 1
    query(None, b'select * from songtable where album=""', none, 0)
    query(None, b'select * from songtable where songer=""', none, 0)
    album, artist = db.sent[-2:]
    first.value = 0
    query(None, b'select * from songtable where album=""', none, 0)
    songs = db.sent[-1]
    stock = album.replace(' collate nocase', '')  # the tag compared as stock's own text compares it
    assert stock != album and ' collate nocase and (' in artist and songs + ' limit 1' == album

    def plan(sql):
        return ' '.join(str(step[-1]) for step in db.db.execute('explain query plan ' + sql))
    assert 'USING INDEX songtable_album' in plan(album) and 'USING INDEX songtable_album' in plan(songs)
    assert 'songtable_album' not in plan(stock) and 'songtable_album' not in plan(artist)  # no index answers these
    # one row at a time, each value: only the empty text is "no tag", compared either way, with the index and without it
    values = ['', ' ', 'a', 'A', '0', 0, None, b'', '\0', 'a\0', chr(0xc9), chr(0xe9), chr(0x200b)]
    for index in (True, False):
        if not index:
            db.db.execute('drop index songtable_album')
        for value in values:
            db.db.execute('delete from songtable')
            db.db.execute("insert into songtable(id, fileurl, album) values (1, '/mnt/mmc/Music/x.flac', ?)", (value,))
            assert db.rows(album) == db.rows(songs) == db.rows(stock) and bool(db.rows(album)) == (value == ''), (index, value)
