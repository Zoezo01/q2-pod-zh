"""System journeys through the firmware's real entry points, stock's calls stubbed: a Q2 that boots and loads its
theme, opens Settings and saves a choice, powers off and on again with the same flash, locks, sleeps, wakes and plays.
A restart is a fresh load of the library sharing the flash, so every global starts again as the Q2's do."""
import ctypes as C
import re
import struct

import pytest

import host
from conftest import NAVIGATION_SOURCE, O, Files, in_fork
from test_addon import card
from test_navigation import A_KEY, A_MAC, B_KEY, B_MAC, bt_device

W_PARENT, EVT_CLICK, TIMER_CTX = O['W_PARENT'], O['EVT_CLICK'], O['TIMER_CTX']
EVT_KEY_DOWN, EVT_KEY_UP = O['EVT_KEY_DOWN'], O['EVT_KEY_UP']
KEY_CENTER, KEY_RETURN, KEY_PLAY = O['KEY_CENTER'], O['KEY_RETURN'], O['KEY_PLAY']
WAKE_MS, IDLE_MS = O['WAKE_MS'], O['IDLE_MS']
VOLUME_SAVE_MS = int(host.tools_build.need(re.search(r'#define VOLUME_SAVE_MS (\d+)', NAVIGATION_SOURCE), 'no VOLUME_SAVE_MS')[1])
STOPPED, PLAYING, PAUSED = 1, 2, 3  # mclGetPlayStatus
RTC_NOW, RTC_ALARM, STATE = '/sys/class/rtc/rtc0/since_epoch', '/sys/class/rtc/rtc0/wakealarm', '/mnt/data/q2-state'
NOON, NIGHT = 1699963200, 1699999200  # 2023-11-14, 12:00 and 22:00 UTC
TIMEZONES = host.tools_build.TIMEZONES  # g_time_zone's zones: (label, TZ) by index


class Flash:
    """/mnt/data, which a power-off keeps: config.ini as {(section, key): text}, and the files."""
    def __init__(self, **ini):
        # Setup's key (Q2POD SETUP): a Q2 that has run Setup, so a test that reaches Home opens none; test_setup.py
        # takes it away
        self.ini, self.files = {(b'Q2POD', b'SETUP'): b'0'}, {}
        for name, value in ini.items():
            section, key = name.split('_', 1)
            self.ini[section.encode(), key.encode()] = value.encode()

    def get(self, section, key):
        value = self.ini.get((section.encode(), key.encode()))
        return value.decode() if value is not None else None


class Disk(Files):
    """conftest's files, each write kept in order as (path, bytes) when its file closes."""
    def __init__(self, fw, files):
        super().__init__(fw, files)
        self.written = []

    def fclose(self, f, *_):
        path, _, data = self.open[f]
        if data is not None:
            self.written.append((path, data))
        return super().fclose(f)


class Screen:
    """AWTK's widget tree as the payload reads it: each widget a zeroed block holding its box (W_X..W_H) and its
    parent (W_PARENT), with a name, a type, children, text, visibility, properties and handlers kept here."""
    def __init__(self, fw):
        self.blocks, self.kids, self.names, self.types, self.texts = [], {}, {}, {}, {}
        self.shown, self.props, self.handlers, self.strings = {}, {}, [], {}
        self.wm = self.new(0, 'window_manager', 0, 0, 375, 320)
        self.top, self.stack = 0, []  # stack: the windows opened, the top last
        fw.mock('window_manager', lambda *_: self.wm)
        fw.mock('navigator_back', lambda *_: self.back())
        fw.mock('window_manager_get_top_window', lambda *_: self.top)
        fw.mock('widget_lookup', lambda w, name, *_: self.lookup(w, C.string_at(name).decode()))
        fw.mock('widget_set_name', lambda w, name, *_: self.names.__setitem__(w, C.string_at(name).decode()))
        fw.mock('widget_get_type', lambda w, *_: self.string(self.types.get(w, '')))
        fw.mock('widget_count_children', lambda w, *_: len(self.kids.get(w, ())))
        fw.mock('widget_get_child', lambda w, i, *_: self.child(w, i))
        fw.mock('widget_destroy_children', lambda w, *_: self.kids.__setitem__(w, []))
        for kind in ('list_item', 'button', 'image', 'hscroll_label', 'label'):
            fw.mock(f'{kind}_create', lambda p, x, y, w, h, *_, k=kind: self.new(p, k, x, y, w, h))
        fw.mock('widget_on', lambda w, evt, fn, ctx, *_: self.handlers.append((w, evt, fn, ctx)) or len(self.handlers))
        fw.mock('widget_set_text_utf8', lambda w, s, *_: self.texts.__setitem__(w, C.string_at(s).decode()))
        fw.mock('widget_set_visible', lambda w, on, *_: self.shown.__setitem__(w, C.c_int(on).value))
        fw.mock('widget_get_visible', lambda w, *_: self.shown.get(w, 1))
        fw.mock('widget_move_resize', lambda w, x, y, ww, h, *_: self.box(w, x, y, ww, h))
        fw.mock('widget_resize', lambda w, ww, h, *_: self.resize(w, ww, h))
        fw.mock('widget_get_prop_str', lambda w, key, default, *_: self.prop(w, key, default, str))
        fw.mock('widget_get_prop_int', lambda w, key, default, *_: self.prop(w, key, default, int))
        fw.mock('widget_set_prop_str', lambda w, key, v, *_: self.set_prop(w, C.string_at(key).decode(),
                                                                           C.string_at(v).decode()))
        fw.mock('widget_set_prop_int', lambda w, key, v, *_: self.set_prop(w, C.string_at(key).decode(),
                                                                           C.c_int(v).value))
        fw.mock('widget_restack', lambda w, i, *_: self.restack(w, i))
        fw.mock('image_base_set_image', lambda w, name, *_: self.set_prop(w, 'image', C.string_at(name).decode()))

    def new(self, parent, kind, x, y, w, h, name=None):
        block = C.create_string_buffer(0x400)
        self.blocks.append(block)
        a = C.addressof(block)
        self.box(a, x, y, w, h)
        C.c_void_p.from_address(a + W_PARENT).value = parent or None
        self.kids[a], self.types[a] = [], kind
        if parent:
            self.kids.setdefault(parent, []).append(a)
        if name:
            self.names[a] = name
        return a

    def window(self, name, *children, parent=None):
        """A window named name on top, holding a widget for each child: a name, or (name, type, its parent's name)."""
        win = self.new(parent or self.wm, 'window', 0, 0, 375, 320, name)
        self.props[win] = {'name': name}
        for c in children:
            cname, kind, under = (c, 'view', None) if isinstance(c, str) else c
            self.new(self.lookup(win, under) if under else win, kind, 0, 0, 375, 320, cname)
        if not parent:
            self.top = win
            self.stack.append(win)
        return win

    def back(self):
        """navigator_back: the top window closes, the one under it on top."""
        self.stack.pop()
        self.top = self.stack[-1] if self.stack else 0
        return 0

    def string(self, text):
        if text not in self.strings:
            self.strings[text] = C.create_string_buffer(text.encode())
        return C.addressof(self.strings[text])

    def child(self, w, i):
        kids = self.kids.get(w, ())
        return kids[i] if 0 <= i < len(kids) else 0

    def parent(self, w):
        return C.c_void_p.from_address(w + W_PARENT).value

    def lookup(self, root, name):
        todo = list(self.kids.get(root, ()))
        while todo:
            w = todo.pop(0)
            if self.names.get(w) == name:
                return w
            todo += self.kids.get(w, ())
        return 0

    def at(self, w):
        """w's box: x, y, width, height."""
        return struct.unpack_from('<iiii', (C.c_char * 16).from_address(w))

    def box(self, w, x, y, ww, h):
        struct.pack_into('<iiii', (C.c_char * 16).from_address(w), 0, *(C.c_int(v).value for v in (x, y, ww, h)))

    def resize(self, w, ww, h):
        x, y, _, _ = self.at(w)
        self.box(w, x, y, ww, h)

    def prop(self, w, key, default, kind):
        value = self.props.get(w, {}).get(C.string_at(key).decode())
        if value is None:
            return default
        return self.string(value) if kind is str else value

    def set_prop(self, w, key, value):
        self.props.setdefault(w, {})[key] = value

    def restack(self, w, i):
        kids = self.kids[self.parent(w)]
        kids.remove(w)
        kids.insert(min(i, len(kids)), w)

    def subtree(self, root):
        for w in self.kids.get(root, ()):
            yield w
            yield from self.subtree(w)

    def labels(self, root):
        for w in self.subtree(root):
            if self.types[w] == 'hscroll_label' and w in self.texts and self.names.get(w) != '_setting_value':
                # a page's title sits in the window, which holds no value of its own: only a row's parent has one
                parent = self.parent(w)
                value = self.lookup(parent, '_setting_value') if self.types[parent] != 'window' else 0
                yield w, self.texts[w] + (': ' + self.texts[value] if value and value in self.texts else '')

    def rows(self, root=None):
        """Each row's text under root (the top window), in order: a label's, and the value beside it (Classic's)."""
        return [text for _, text in self.labels(root or self.top)]

    def row(self, starts, root=None):
        found = [text for text in self.rows(root) if text.startswith(starts)]
        assert len(found) == 1, f'{starts!r} in {self.rows(root)}'
        return found[0]

    def button(self, starts, root=None, exact=False):
        for w, text in self.labels(root or self.top):
            if text == starts if exact else text.startswith(starts):
                return self.parent(w)
        raise AssertionError(f'no row {starts!r} in {self.rows(root)}')

    def icon(self, name):
        """The icon of the row named name: its button's image."""
        images = [c for c in self.kids[self.button(name, exact=True)] if self.types[c] == 'image']
        return self.props.get(images[0], {}).get('image')

    def switch(self, starts):
        """The switch image beside the row whose text starts with starts (a list_toggle row)."""
        return self.props.get(self.lookup(self.button(starts), '_setting_switch'), {}).get('image')

    def click(self, starts):
        """Centre on the row whose text starts with starts: its button's click handler, as stock dispatches it."""
        button = self.button(starts)
        (fn, ctx), = [(fn, ctx) for w, evt, fn, ctx in self.handlers if w == button and evt == EVT_CLICK]
        return C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, 0)


class Q2:
    """One Q2: its flash and RTC, its player and output, and the firmware as loaded at its last power-on, stock's
    calls answered by the models here. Its write_int_config is the hook's (ringnav_write_config at its entry, as
    tools/build.py patches it) and its player_play_pause ringnav_play_pause; config.ini and the RTC outlive a load."""
    def __init__(self, fw, library, tmp_path, flash=None):
        self.library, self.tmp, self.flash, self.loads = library, tmp_path, flash or Flash(), [fw]
        self.now, self.wall, self.rtc, self.zone = 100000, 1700000000, 1700000000, ''
        self.daylight: set[str] = set()  # the zones on daylight saving now
        self.status, self.way, self.confirm, self.asleep = STOPPED, 0, 10, 0
        self.pages, self.dialogs = [], []
        self.asleep_state, self.protect = None, []
        self.wire(fw)

    def power_on(self):
        """Power off and on again: the same flash, a fresh load of the firmware."""
        if len(self.loads) > 1:
            self.loads[-1].close()
        boot = self.tmp / f'boot{len(self.loads)}'
        boot.mkdir()
        fw = host.Fw(self.library, boot)
        self.loads.append(fw)
        self.wire(fw)
        return fw

    def close(self):
        for fw in self.loads[1:]:
            fw.close()

    def wire(self, fw):
        self.fw, self.timers = fw, {}
        self.screen = Screen(fw)
        self.disk = Disk(fw, self.flash.files)
        self.flash.files[RTC_NOW] = b'%d\n' % self.rtc
        fw.mock('toolsReadConfig', self.read_config)
        fw.mock('toolsWriteConfig', lambda p, s, k, v, *_: self.put(s, k, C.string_at(v)))
        hook = fw.fn('ringnav_write_config', C.c_int, C.c_int, C.c_void_p, C.c_void_p)
        fw.mock('write_int_config', lambda v, s, k, *_: hook(C.c_int(v).value, s, k))
        fw.mock('stock_write_config_trampoline', lambda v, s, k, *_: self.put(s, k, b'%d' % C.c_int(v).value))
        fw.mock('time_now_ms', lambda *_: self.now)
        fw.mock('fw_time', lambda *_: self.wall)
        fw.mock('fw_localtime_r', self.localtime)
        fw.mock('toolsSetTimeZone', lambda name, *_: setattr(self, 'zone', C.string_at(name).decode()))
        fw.mock('mclGetPlayStatus', lambda *_: self.status)
        pause = fw.fn('ringnav_play_pause', C.c_int)
        fw.mock('player_play_pause', lambda *_: pause())
        fw.mock('stock_pause_trampoline', lambda *_: setattr(self, 'status',
                                                             PAUSED if self.status == PLAYING else PLAYING))
        fw.mock('mclGetOutputWay', lambda *_: self.way)
        fw.mock('stock_output_trampoline', lambda way, *_: setattr(self, 'way', way))
        fw.mock('fw___xstat', lambda *_: -1)  # no Rockbox on the card
        fw.mock('navigator_to', lambda name, *_: self.open(C.string_at(name).decode()) and 0)
        fw.mock('navigator_to_with_context', lambda name, ctx, *_: self.dialog(C.string_at(name).decode()))
        fw.mock('timer_add', self.timer_add)
        fw.mock('timer_remove', lambda t, *_: self.timers.pop(t, None) and 0)
        fw.mock('stock_standby_trampoline', self.suspend)
        self.builders = {
            'systemset/display_page': lambda: self.build('ringnav_display', 'display_page', 'scroll_view_display'),
            'systemset/sysset_page': lambda: self.build('ringnav_systemset', 'sysset_page', 'scroll_view_sysset'),
            'systemset/powermanager_page': lambda: self.build('ringnav_powermanager', 'powermanager_page',
                                                              'scroll_view_powermanager'),
        }

    # config.ini
    def read_config(self, path, section, key, out, default, *_):
        """Stock's: the value, else the default; a missing key with an empty default leaves out alone."""
        name = C.string_at(section), C.string_at(key)
        value = self.flash.ini.get(name, C.string_at(default))
        if value or name in self.flash.ini:
            C.memmove(out, value + b'\0', len(value) + 1)
        return 0

    def put(self, section, key, value):
        self.flash.ini[C.string_at(section), C.string_at(key)] = value
        return 0

    # the clock: UTC wall seconds, local by the zone's standard offset (its TIMEZONES label, "GMT-5 New York"), an
    # hour on for a zone on daylight saving; struct tm as the payload reads it (tm_gmtoff its tenth int)
    def localtime(self, when, out, *_):
        t = C.c_long.from_address(when).value + self.offset()
        tm = (C.c_int * 11).from_address(out)
        tm[0], tm[1], tm[2], tm[9] = t % 60, t // 60 % 60, t // 3600 % 24, self.offset()
        return out

    def offset(self):
        for label, tz in TIMEZONES:
            if tz == self.zone:
                return host.tools_build.timezone_offset(label) * 60 + 3600 * (tz in self.daylight)
        return 0

    # pages, dialogs and timers
    def open(self, name):
        """Stock opening a page: its init, hooked, builds it."""
        self.pages.append(name)
        if name in self.builders:
            self.builders[name]()
        return self.screen.top

    def build(self, init, name, view, *more):
        win = self.screen.window(name, view, *more)
        self.fw.fn(init, C.c_int, C.c_void_p, C.c_void_p)(win, 0)
        return win

    def dialog(self, name):
        self.dialogs.append(name)
        return self.confirm if name == 'dialog/confirminfo_dialog' else 0

    def timer_add(self, fn, ctx, ms, *_):
        t = max(self.timers, default=0) + 1
        self.timers[t] = (fn, ctx)
        return t

    def run_timers(self):
        """Each timer once, as the UI loop dispatches them: one asking again (RET_REPEAT, 8) stays."""
        info = C.create_string_buffer(0x40)
        for t, (fn, ctx) in list(self.timers.items()):
            if t in self.timers:
                C.c_void_p.from_address(C.addressof(info) + TIMER_CTX).value = ctx or None
                if C.CFUNCTYPE(C.c_int, C.c_void_p)(fn)(C.addressof(info)) != 8:
                    self.timers.pop(t, None)

    def suspend(self, *_):
        """Stock's Standby, suspended to RAM until something resumes it, asleep seconds on by the RTC."""
        self.asleep_state = self.flash.files.get(STATE)
        self.rtc += self.asleep
        self.flash.files[RTC_NOW] = b'%d\n' % self.rtc
        return 0

    # the UI loop and input
    def var(self, name, ctype=C.c_ubyte):
        return self.fw.var(name, ctype)

    def loop(self, ms=100):
        """One UI loop pass (main_loop_sleep_default, hooked: ringnav_sleep), ms after the last."""
        self.now += ms
        return self.fw.fn('ringnav_sleep', C.c_int, C.c_void_p)(0x5100)

    def key(self, key, kind, ms=50):
        """A key event reaching window_manager_dispatch_input_event (hooked: ringnav_input) ms after the last thing;
        whether it went on to stock, and so to the UI."""
        self.now += ms
        event = C.create_string_buffer(0x40)
        struct.pack_into('<I', event, O['EVENT_TYPE'], kind)
        struct.pack_into('<I', event, O['EVENT_TIME'], self.now & 0xffffffff)
        struct.pack_into('<I', event, O['EVENT_KEY'], key)
        before = len(self.fw.calls('stock_input_trampoline'))
        self.fw.fn('ringnav_input', C.c_int, C.c_void_p, C.c_void_p)(self.screen.wm, event)
        return len(self.fw.calls('stock_input_trampoline')) > before

    def press(self, key, hold=80):
        """A press and, hold ms later, its release: whether each went on."""
        return self.key(key, EVT_KEY_DOWN), self.key(key, EVT_KEY_UP, hold)

    def sleeps(self):
        """Each pass's own idle (sleep_ms), in ms."""
        return [args[0] for _, args in self.fw.calls('sleep_ms')]


@pytest.fixture
def q2(fw, library, tmp_path):
    q = Q2(fw, library, tmp_path)
    yield q
    q.close()


def appearance(q2, group=None):
    """System settings → Appearance."""
    q2.open('systemset/sysset_page')
    q2.screen.click('Appearance')
    if group:
        q2.screen.click(group)


def controls(q2):
    """System settings → Controls."""
    q2.open('systemset/sysset_page')
    q2.screen.click('Controls')


def dark(q2):
    """Stock turns the screen off; a UI loop pass follows."""
    q2.var('g_backlight_status').value = 0
    q2.loop()


def lit(q2):
    """Stock lights the screen; the next UI loop pass is the first lit one."""
    q2.var('g_backlight_status').value = 1
    q2.loop()


def red(q2):
    """What the payload draws stock's red as: the accent's red tone (accent_tone's TONE_RED column)."""
    return q2.fw.fn('accent_tone', C.c_uint, C.c_int)(3)


def ink(q2, color=0xff000000):
    """What the payload draws color as (every colour it draws passes ui_ink): black by default."""
    return q2.fw.fn('ui_ink', C.c_uint, C.c_uint)(color)


def invalidated(q2):
    return [args[:2] for _, args in q2.fw.calls('widget_invalidate_force')]


# The boot and the theme (docs/internals.md#themes): Classic boots on its own geometry sets, theme_boot writing them
# into stock's text once, from the first window's load.

class Site(C.Structure):
    _fields_ = [('addr', C.c_uint, 24), ('group', C.c_uint, 8)]


def geometry(fw):
    """The sets' names, each set's value per group, and the immediates (boot_sites) theme_boot writes them to."""
    sets = fw.sizes['geom_names'] // C.sizeof(C.c_void_p)
    names = [n.decode() for n in fw.var('geom_names', C.c_char_p * sets)]
    values = fw.var('boot_values', (C.c_ushort * (fw.sizes['boot_values'] // 2 // sets)) * sets)
    sites = fw.var('boot_sites', Site * (fw.sizes['boot_sites'] // C.sizeof(Site)))
    return names, values, sites


HIGH = 0x2405  # an immediate's other half (addiu's opcode and registers), which no set touches


def boot(q2, refuse=0):
    """Power-on up to the first window: stock's text as built, each site holding SET0's value (tools/ipod.py bakes
    SET0 into the rows), then application_init's first window, the status bar, loads (ringnav_ui_load). refuse:
    which RWX mprotect fails, 1 the first."""
    names, values, sites = geometry(q2.fw)
    for s in sites:
        C.c_uint.from_address(s.addr).value = HIGH << 16 | values[0][s.group]
    q2.protect = []
    def mprotect(addr, n, prot, *_):
        q2.protect.append((addr, n, prot))
        return 1 if prot == 7 and [p for _, _, p in q2.protect].count(7) == refuse else 0
    q2.fw.mock('theme_mprotect', mprotect)
    q2.fw.fn('ringnav_ui_load', C.c_void_p, C.c_char_p, C.c_void_p)(b'system_bar', 0)
    return names, values, sites


def written(q2, g):
    """Every immediate holds set g's value, and only the pages that differ from SET0 were opened, written, flushed
    and closed, each once."""
    names, values, sites = geometry(q2.fw)
    assert all(C.c_uint.from_address(s.addr).value == HIGH << 16 | values[g][s.group] for s in sites)
    pages = sorted({s.addr & ~0xfff for s in sites if values[g][s.group] != values[0][s.group]})
    assert [a for a, _, p in q2.protect if p == 7] == pages and [a for a, _, p in q2.protect if p == 5] == pages
    assert all(n == 4096 for _, n, _ in q2.protect)
    assert [args[0] for _, args in q2.fw.calls('theme_cacheflush')] == pages
    return pages


def client(q2):
    """The app window's height under the status bar, which the payload's own pages fill (client_h)."""
    return q2.fw.fn('client_h', C.c_int)()


@in_fork
def test_classic_asks_to_restart_and_boots_into_its_own_geometry(fw, library, tmp_path):
    q2 = Q2(fw, library, tmp_path)
    themes = [t['name'] for t in host.tools_theme.builtins()]  # by index: IPOD THEME
    names, values, sites = boot(q2)
    assert q2.protect == [] and written(q2, 0) == []  # Minimal is SET0, what stock's text holds
    minimal = client(q2)
    appearance(q2)
    q2.fw.mock('fw_access', lambda *_: -1)  # no Studio file on the card: no row for it
    q2.screen.click('Theme')
    assert sorted(q2.screen.rows()) == sorted(themes[:4])  # a row for each theme in assets/themes but Compact, a card theme's base
    q2.confirm = 0  # Cancel
    q2.screen.click('Classic')
    assert q2.dialogs == ['dialog/confirminfo_dialog'] and q2.flash.get('IPOD', 'THEME') is None
    assert not q2.fw.calls('stock_reboot_trampoline')
    q2.confirm = 10
    q2.screen.click('Classic')
    assert q2.flash.get('IPOD', 'THEME') == str(themes.index('Classic'))
    assert len(q2.fw.calls('stock_reboot_trampoline')) == 1
    assert q2.flash.get('IPOD', 'LIGHT') == '1'  # with its presets: Classic is light (its theme.xml)
    appearance(q2)
    assert q2.screen.row('Theme') == 'Theme: Minimal'  # until the restart, the booted theme runs
    q2.power_on()
    boot(q2)
    assert written(q2, names.index('classic-light'))  # Row Art on, Classic's preset
    assert minimal != client(q2) < 320  # Classic's own bar over the window, not Minimal's
    appearance(q2)
    assert q2.screen.row('Theme') == 'Theme: Classic' and q2.screen.row('Light Mode') == 'Light Mode: On'
    q2.close()


@in_fork
def test_row_art_off_restarts_into_classics_text_set(fw, library, tmp_path):
    q2 = Q2(fw, library, tmp_path, Flash(IPOD_THEME='1'))
    names, values, sites = boot(q2)
    written(q2, names.index('classic-light'))
    classic = client(q2)
    appearance(q2)
    assert q2.screen.row('Row Art') == 'Row Art: On'
    q2.screen.click('Row Art')
    assert q2.flash.get('IPOD', 'ROWART') == '0' and len(q2.fw.calls('stock_reboot_trampoline')) == 1
    assert q2.screen.row('Row Art') == 'Row Art: On'  # the running set's, until the restart
    q2.power_on()
    boot(q2)
    written(q2, names.index('classic-light-text'))
    assert client(q2) == classic  # Row Art changes the rows, not Classic's bar
    appearance(q2)
    assert q2.screen.row('Row Art') == 'Row Art: Off'
    q2.close()


@in_fork
def test_a_set_the_boot_cant_write_runs_minimal_until_the_next_boot(fw, library, tmp_path):
    q2 = Q2(fw, library, tmp_path, Flash(IPOD_THEME='1'))
    names, values, sites = geometry(q2.fw)
    g = names.index('classic-light')
    assert len({s.addr & ~0xfff for s in sites if values[g][s.group] != values[0][s.group]}) > 1
    minimal = client(q2)  # before any boot: SET0's, what stock's text holds
    boot(q2, refuse=2)  # the second page refused
    opened = [a for a, _, p in q2.protect if p == 7]
    assert len(opened) == 2 and [a for a, _, p in q2.protect if p == 5] == opened[:1]  # the first put back
    assert all(C.c_uint.from_address(s.addr).value == HIGH << 16 | values[0][s.group] for s in sites)
    assert client(q2) == minimal  # the pages fit stock's windows, which kept SET0
    appearance(q2)
    assert q2.screen.row('Theme') == 'Theme: Minimal' and q2.flash.get('IPOD', 'THEME') == '1'
    q2.power_on()
    boot(q2)
    written(q2, g)
    assert client(q2) != minimal
    appearance(q2)
    assert q2.screen.row('Theme') == 'Theme: Classic'
    q2.close()


@in_fork
def test_a_boot_fallen_back_to_minimal_reads_the_settings_as_minimal_does(fw, library, tmp_path):
    q2 = Q2(fw, library, tmp_path, Flash(IPOD_THEME='1', IPOD_BATTERY='2'))
    boot(q2, refuse=1)
    appearance(q2)
    assert q2.screen.row('Theme') == 'Theme: Minimal'
    q2.screen.click('Status Bar')
    assert q2.screen.row('Battery') == 'Battery: Icon + Percent'  # Minimal takes every style; Classic not this one
    q2.screen.back()
    assert q2.screen.switch('Rounded Corners') == 'switch_on'
    assert q2.flash.get('IPOD', 'BATTERY') == '2' and q2.flash.get('IPOD', 'ROUNDED') is None
    q2.power_on()
    boot(q2)
    appearance(q2)
    assert q2.screen.row('Theme') == 'Theme: Classic'
    q2.screen.click('Status Bar')
    assert q2.screen.row('Battery') == 'Battery: Percent Inside'
    q2.screen.back()
    assert q2.screen.row('Rounded Corners') == 'Rounded Corners: Off'
    q2.close()


@in_fork
def test_a_fallback_keeps_the_card_battery_and_explicit_square_corners(fw, library, tmp_path):
    flash = Flash(IPOD_THEME='3', IPOD_BATTERY='1', IPOD_ROUNDED='0')
    flash.files['/mnt/data/q2pod-theme'] = b'q2theme 1\nbattery both\nend\n'
    q2 = Q2(fw, library, tmp_path, flash)
    boot(q2, refuse=1)
    appearance(q2)
    assert q2.screen.row('Theme') == 'Theme: Minimal'
    q2.screen.click('Status Bar')
    assert q2.screen.row('Battery') == 'Battery: Theme'
    q2.screen.back()
    assert fw.fn('ipod_battery', C.c_int)() == 2
    assert q2.screen.switch('Rounded Corners') == 'switch_off'
    q2.close()


def test_a_theme_on_the_same_set_switches_at_once_and_boots_as_it_was_left(q2):
    appearance(q2)
    q2.screen.click('Theme')
    q2.screen.click('Modern')
    assert q2.dialogs == [] and not q2.fw.calls('stock_reboot_trampoline')
    assert q2.flash.get('IPOD', 'THEME') == '2'
    assert q2.screen.icon('Modern') == 'select' and q2.screen.icon('Minimal') == 'unselect'
    assert q2.fw.calls('image_manager_unload_all') and (q2.screen.wm, 0) in invalidated(q2)  # redrawn in it
    appearance(q2)
    live, tone, paper = q2.screen.rows(), red(q2), ink(q2)
    assert q2.screen.row('Theme') == 'Theme: Modern'
    q2.power_on()
    appearance(q2)
    assert q2.screen.rows() == live and red(q2) == tone and ink(q2) == paper


def now_playing(q2):
    """The asset stock's playing_page load reads: ringnav_ui_load's choice."""
    q2.fw.fn('ringnav_ui_load', C.c_void_p, C.c_char_p, C.c_void_p)(b'playing_page', 0)
    return C.string_at(q2.fw.calls('stock_ui_load_trampoline')[-1][1][0])


def test_now_playing_switches_survive_restart_and_layout_changes(q2):
    appearance(q2, 'Now Playing')
    q2.screen.click('Show Status Bar')
    assert q2.screen.switch('Show Status Bar') == 'switch_off'
    q2.screen.click('Layout:')
    assert q2.screen.switch('Show Status Bar') == 'switch_off'
    q2.screen.click('Coloured Background')
    q2.screen.click('Show Status Bar')
    assert now_playing(q2) == b'playing_page_bar'
    q2.power_on()
    appearance(q2, 'Now Playing')
    assert q2.screen.switch('Fade Buttons') == 'switch_on'
    assert q2.screen.switch('Coloured Background') == 'switch_off'
    assert q2.screen.switch('Show Status Bar') == 'switch_on'
    q2.screen.click('Fade Buttons')
    q2.screen.click('Layout:')
    assert q2.screen.switch('Show Status Bar') == 'switch_off'
    assert now_playing(q2) == b'playing_page'
    q2.screen.click('Layout:')
    assert q2.screen.switch('Fade Buttons') == 'switch_off'
    assert now_playing(q2) == b'playing_page_bar'


def test_centred_now_playing_loads_its_page_from_the_next_open_and_after_a_restart(q2):
    assert now_playing(q2) == b'playing_page'
    for value, page in [('1', b'playing_page_stock'), ('0', b'playing_page')]:
        appearance(q2, 'Now Playing')
        q2.screen.click('Layout:')
        assert q2.flash.get('IPOD', 'NPCENTRED') == value and now_playing(q2) == page
        q2.power_on()
        assert now_playing(q2) == page


@pytest.mark.parametrize('theme, other', [('1', 'Classic Modern'), ('3', 'Classic')])
@pytest.mark.parametrize('old', ['1', '2'])
@in_fork
def test_classic_starts_left_after_an_upgrade_and_remembers_its_own_choice(fw, library, tmp_path, theme, other, old):
    # 2.0.5 left the previous theme's NPCENTRED in flash while both Classics always opened Left.
    q = Q2(fw, library, tmp_path, Flash(IPOD_THEME=theme, IPOD_NPCENTRED=old))
    boot(q)
    appearance(q, 'Now Playing')
    assert q.screen.row('Layout:') == 'Layout: Left'
    assert now_playing(q).endswith(b'playing_page')
    q.screen.click('Layout:')
    q.power_on()
    boot(q)
    assert now_playing(q) == b'playing_page_stock'
    appearance(q)
    q.screen.click('Theme')
    q.screen.click(other)
    assert now_playing(q).endswith(b'playing_page')
    q.screen.click('Classic' if theme == '1' else 'Classic Modern')
    assert now_playing(q) == b'playing_page_stock'
    q.close()


# Home (docs/ipod.md#home): Split, Full or Carousel, and its Shortcut row.

def home(q2):
    """Home (home_page_init, hooked: coverflow_home) with its list, art panel, carousel and Shortcut row."""
    win = q2.screen.window('home_page', 'img_homeart', 'list_view_home', 'slide_menu', 'img_left', 'img_right',
                           ('btn_rockbox', 'button', 'list_view_home'), 'label_rockbox',
                           ('btn_pinned', 'button', 'list_view_home'), ('label_pinned', 'label', 'btn_pinned'))
    q2.fw.fn('coverflow_home', C.c_int, C.c_void_p, C.c_void_p)(win, 0)
    return {name: q2.screen.lookup(win, name)
            for name in ('img_homeart', 'list_view_home', 'slide_menu', 'label_rockbox', 'btn_pinned', 'label_pinned')}


def test_home_takes_a_new_layout_at_once_and_boots_into_it(q2):
    w = home(q2)
    shown, width = q2.screen.shown, lambda: q2.screen.at(w['list_view_home'])[2]
    assert shown[w['img_homeart']] and not shown[w['slide_menu']]  # Split: the list beside the art
    split = width()
    assert split < 375
    appearance(q2, 'Home Screen')
    q2.screen.click('Layout')
    assert q2.screen.row('Layout') == 'Layout: Full' and q2.flash.get('IPOD', 'HOME') == '1'
    assert not shown[w['img_homeart']] and width() == 375 > split  # the same Home, never rebuilt, relaid at once
    q2.power_on()
    w = home(q2)
    shown = q2.screen.shown
    assert not shown[w['img_homeart']] and width() == 375
    appearance(q2, 'Home Screen')
    q2.screen.click('Layout')
    assert q2.screen.row('Layout') == 'Layout: Carousel'
    assert shown[w['slide_menu']] and not shown[w['list_view_home']] and not shown[w['img_homeart']]


@pytest.mark.parametrize('group, choice, row, via_theme', [
    ('Home Screen', 'Carousel', 'Show Folder', False),
    ('Now Playing', 'Left', 'Fade Buttons', False),
    ('Now Playing', 'Left', 'Fade Buttons', True),
])
def test_return_to_layout_after_centre_return(q2, group, choice, row, via_theme):
    from test_nav_lists import Widget

    appearance(q2, group)
    screen = q2.screen
    first = screen.top
    view = screen.lookup(first, 'scroll_view_display')

    def back_to_first():
        while screen.top != first:
            closed = set(screen.subtree(screen.top))
            for w, evt, fn, ctx in screen.handlers:
                if w in closed and evt == O['EVT_DESTROY']:
                    C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, None)
            screen.back()

    if via_theme:
        screen.click('Layout')  # Minimal will remember Centred
        appearance(q2)
        screen.click('Theme')
        screen.click('Modern')
        back_to_first()
        screen.click('Layout')  # Left in Modern
        assert screen.row('Layout') == 'Layout: Left'

    # The first paint after Return replaces an offscreen selection. Centred adds two rows above Animate.
    height = O['SET_ROW']
    q2.var('g_backlight_status').value = 1
    screen.types[view] = 'scroll_view'
    screen.resize(view, 375, height * O['SET_ROWS'])
    C.c_ubyte.from_address(view + O['VIEW_VERTICAL']).value = 1
    offset = C.c_int.from_address(view + O['SCROLL_Y'])
    button = Widget('button', click=True)

    def visible():
        return [item for item in screen.kids[view] if screen.shown.get(item, 1)]

    def stack_rows(w, *_):
        if w != view:
            return
        rows = visible()
        C.c_int.from_address(view + O['VIEW_CONTENT_H']).value = len(rows) * height
        for i, item in enumerate(rows):
            target = screen.kids[item][0]
            screen.box(item, 0, i * height, 375, height)
            screen.box(target, 0, 0, 375, height)
            C.c_void_p.from_address(target + O['W_EMITTER']).value = C.addressof(button.emitter)

    q2.fw.mock('widget_layout', stack_rows)
    q2.fw.mock('widget_get_prop_bool', lambda w, key, default, *_: default)
    q2.fw.mock('scroll_view_set_offset', lambda w, x, y, *_: setattr(offset, 'value', y))
    stack_rows(view)
    # Select the last visible row, Show Streaming or Animate Now Playing.
    count = len(visible())
    q2.fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(view, count - 1, count)
    event = C.create_string_buffer(0x40)
    C.c_void_p.from_buffer(event, O['EVENT_TARGET']).value = first

    def foreground():
        for w, evt, fn, ctx in screen.handlers:
            if w == first and evt == O['EVT_WINDOW_FOREGROUND']:
                C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, event)

    layout = screen.button('Layout')
    foreground()
    assert screen.button('Layout') == layout  # ordinary returns keep the existing rows
    q2.fw.fn('centre_return_open', None, C.c_void_p, C.c_int)(first, 15)  # System Settings
    screen.click('Appearance')
    if via_theme:
        screen.click('Theme')
        screen.click('Minimal')
    else:
        screen.click(group)
        screen.click('Layout')
    back_to_first()
    foreground()
    if via_theme:
        assert screen.button('Layout') == layout and screen.row('Layout') == 'Layout: Centred'
    assert screen.props[view]['_ringnav_count'] == len(visible())
    q2.fw.fn('navigation__paint_selection', None, C.c_void_p, C.c_void_p)(view, C.create_string_buffer(0x100))
    assert screen.props[view]['_ringnav_index'] == len(visible()) - 1
    assert screen.shown.get(screen.parent(screen.button(row)), 1)
    screen.click('Layout')
    assert screen.row('Layout') == 'Layout: ' + choice
    assert screen.shown.get(screen.parent(screen.button(row)), 1) == 0


def test_a_live_theme_switch_updates_a_home_screen_open_under_system(q2):
    appearance(q2, 'Home Screen')
    screen = q2.screen
    first = screen.top
    screen.click('Layout')
    screen.click('Layout')
    folder = screen.parent(screen.button('Show Folder'))
    assert screen.row('Layout') == 'Layout: Carousel' and not screen.shown[folder]
    appearance(q2)
    screen.click('Theme')
    screen.click('Modern')
    assert screen.row('Layout', first) == 'Layout: Split' and screen.shown[folder]


def test_the_shortcut_picked_names_homes_row_now_and_after_a_restart(q2):
    w = home(q2)
    before = q2.screen.texts[w['label_rockbox']]
    appearance(q2, 'Home Screen')
    assert q2.screen.row('Shortcut') == f'Shortcut: {before}'
    q2.screen.click('Shortcut')  # its picker
    q2.screen.click('Shuffle')
    after = q2.screen.row('Shortcut').split(': ', 1)[1]
    assert after == 'Shuffle' != before and q2.screen.texts[w['label_rockbox']] == after
    assert q2.flash.get('IPOD', 'SHORTCUT') == '5'
    q2.power_on()
    w = home(q2)
    assert q2.screen.texts[w['label_rockbox']] == after


@pytest.mark.parametrize('pick, label, key', [('All Apps', 'Apps', '@apps'), ('Games', 'Games', '@games'),
                                              ('App Store', 'App Store', '@store')])
def test_builtin_pins_stay_on_home_across_restarts_without_a_card_app(q2, pick, label, key):
    w = home(q2)
    appearance(q2, 'Home Screen')
    q2.screen.click('Pinned App')
    q2.screen.click(pick)
    assert q2.flash.get('IPOD', 'PINNED_APP') == key
    assert q2.screen.shown[w['btn_pinned']] and q2.screen.texts[w['label_pinned']] == label
    q2.power_on()
    w = home(q2)
    assert q2.screen.shown[w['btn_pinned']] and q2.screen.texts[w['label_pinned']] == label
    assert q2.screen.texts[w['label_rockbox']] == 'Playlists'


def test_pinned_app_keeps_its_own_choice_across_restarts(q2):
    apps = dict(alpha=b'name=Alpha\n', beats=b'name=Beats\ngame=1\n')
    def insert(fw):
        card(fw, **apps)
        fw.mock('fw_fclose', lambda *_: 0)  # card's files have their own handles
    insert(q2.fw)
    w = home(q2)
    assert not q2.screen.shown[w['btn_pinned']]
    appearance(q2, 'Home Screen')
    for pick in ('Alpha', 'Beats'):
        q2.screen.click('Pinned App')
        q2.screen.click(pick)
        assert q2.screen.texts[w['label_pinned']] == pick and q2.screen.shown[w['btn_pinned']]
        assert q2.screen.texts[w['label_rockbox']] == 'Playlists'
    q2.screen.click('Shortcut')
    q2.screen.click('Alpha')
    assert q2.flash.get('IPOD', 'PINNED_APP') == 'beats' and q2.flash.get('IPOD', 'SHORTCUT_APP') == 'alpha'
    insert(q2.power_on())
    w = home(q2)
    assert [q2.screen.texts[w[k]] for k in ('label_rockbox', 'label_pinned')] == ['Alpha', 'Beats']
    appearance(q2, 'Home Screen')
    q2.screen.click('Pinned App')
    q2.screen.click('None')
    assert not q2.screen.shown[w['btn_pinned']] and q2.screen.texts[w['label_rockbox']] == 'Alpha'
    insert(q2.power_on())
    w = home(q2)
    assert not q2.screen.shown[w['btn_pinned']] and q2.screen.texts[w['label_rockbox']] == 'Alpha'


# Appearance settings saved and read back after a restart.

def test_the_accent_picked_is_saved_drawn_and_drawn_again_after_a_restart(q2):
    appearance(q2)
    before = red(q2)
    q2.screen.click('Accent')
    q2.screen.click('Crimson')
    after = red(q2)
    q2.screen.back()
    assert after != before and q2.screen.row('Accent') == 'Accent: Crimson'
    saved = q2.flash.get('IPOD', 'MINIMAL_ACCENT')  # Minimal keeps its own accent (its theme.xml's key)
    assert saved is not None and saved.isdigit()
    q2.power_on()
    appearance(q2)
    assert q2.screen.row('Accent') == 'Accent: Crimson' and red(q2) == after


def grey(color):
    return color & 255 == color >> 8 & 255 == color >> 16 & 255


def test_light_mode_turned_on_redraws_the_screen_light_and_stays_on_after_a_restart(q2):
    appearance(q2)
    assert q2.screen.row('Light Mode') == 'Light Mode: Off' and ink(q2) == 0xff000000
    q2.screen.click('Light Mode')  # its page, whose first row is the mode's
    q2.screen.click('Light Mode')
    assert q2.screen.row('Light Mode') == 'Light Mode: On' and q2.flash.get('IPOD', 'LIGHT') == '1'
    paper = ink(q2)
    assert paper >> 24 == 0xff and grey(paper) and paper & 255 > 0x80  # black is the light half's paper
    assert ink(q2, 0xffffffff) & 255 < 0x80  # and white its ink
    # at once: the cached images, which bake the mode in, dropped and the whole screen repainted
    assert q2.fw.calls('image_manager_unload_all') and (q2.screen.wm, 0) in invalidated(q2)
    q2.power_on()
    assert ink(q2) == paper
    appearance(q2)
    assert q2.screen.row('Light Mode') == 'Light Mode: On'


@pytest.mark.parametrize('wall, light', [(NOON, True), (NIGHT, False)])
def test_light_mode_auto_follows_the_clock_after_a_restart(q2, wall, light):
    q2.wall = NOON
    appearance(q2)
    for _ in range(3):  # its page, then On and Auto
        q2.screen.click('Light Mode')
    assert q2.screen.row('Light Mode') == 'Light Mode: Auto' and q2.flash.get('IPOD', 'LIGHT') == '2'
    assert ink(q2) != 0xff000000  # light from 7:00 to 19:00
    q2.wall = wall
    q2.power_on()
    assert (ink(q2) != 0xff000000) == light


# The lock screen (docs/internals.md#lock-screen): its Large clock and its wallpaper.

def lock_window(q2):
    """The lock window (saverscreen_page), its init hooked: lockscreen_init."""
    win = q2.screen.window('saverscreen_page', 'img_screensaver', 'view_timeinfo', 'clock_time', 'clock_date',
                           'label_battery', 'img_battery')
    q2.fw.fn('lockscreen_init', C.c_int, C.c_void_p, C.c_void_p)(win, 0)
    return win


def lock_settings(q2):
    """System settings → Display → Lock screen: stock's Time show and About, then the payload's rows."""
    win = q2.screen.window('screensaver_page', 'scroll_view', ('time_show', 'list_item', 'scroll_view'),
                           ('about', 'list_item', 'scroll_view'))
    q2.fw.fn('lockscreen_rows', C.c_int, C.c_void_p)(win)


def test_the_battery_style_reaches_the_bar_at_once_and_the_lock_clock_after_a_restart(q2):
    bar = q2.screen.window('system_bar', parent=q2.screen.wm)
    q2.fw.var('fw_ctx_system_bar', C.c_void_p).value = bar
    lock_settings(q2)
    q2.screen.click('Clock')
    assert q2.screen.row('Clock') == 'Clock: Large' and q2.flash.get('Q2POD', 'LOCKCLOCK') == '1'
    win = lock_window(q2)
    assert not q2.screen.shown[q2.screen.lookup(win, 'label_battery')]  # Battery: Icon shows no percent
    appearance(q2, 'Status Bar')
    q2.screen.click('Battery')
    assert q2.screen.row('Battery') == 'Battery: Percent' and q2.flash.get('IPOD', 'BATTERY') == '1'
    assert invalidated(q2)[-1] == (bar, 0)  # the bar repaints
    q2.power_on()
    win = lock_window(q2)
    pct, time = q2.screen.lookup(win, 'label_battery'), q2.screen.lookup(win, 'clock_time')
    assert q2.screen.shown[pct] and not q2.screen.shown[q2.screen.lookup(win, 'img_battery')]
    # Large: the percent at the right end of the date's line, the time under it, across the screen
    px, py, pw, _ = q2.screen.at(pct)
    _, ty, tw, _ = q2.screen.at(time)
    assert 375 // 2 < px and px + pw <= 375 and ty > py and tw == 375


WALLS = [b'q2pod:' + n for n in (b'aurora', b'sunrise', b'graphite', b'tide', b'ember', b'black')]


DEFAULT_WALL = b'screensaver_default'


def picture(q2):
    """g_screensaver_picture: the lock screen's picture, SYSSET SCREENSAVERPATH's value."""
    return q2.fw.var('fw_ctx_g_screensaver_picture', C.c_char * 256)


def no_such_file(q2):
    """access() on the card and flash: no file is there (the built-ins are names, not files)."""
    q2.fw.mock('fw_access', lambda *_: -1)


def startup_picture(q2):
    """Stock's config_init: SYSSET SCREENSAVERPATH into the picture, or the default when it is not a file by its
    access call, which tools/build.py points at lockscreen_access (0x5087d0)."""
    saved = q2.flash.ini.get((b'SYSSET', b'SCREENSAVERPATH'), DEFAULT_WALL)
    access = q2.fw.fn('lockscreen_access', C.c_int, C.c_char_p, C.c_int)
    picture(q2).value = saved if saved == DEFAULT_WALL or access(saved, 4) == 0 else DEFAULT_WALL  # R_OK


class Pictures:
    """Stock's get_screensaver_image (stock_saverlist_trampoline) and p_deque_screensaverlist, which it fills: the
    default and the card's images. It resets a picture that is neither the default nor a file by its access call
    (0x5091d0): hooked, tools/build.py's lockscreen_access; unhooked, stock's own, to which no built-in is a file."""
    def __init__(self, q2, names, hooked=True):
        self.names, self.held = list(names), []
        access = q2.fw.fn('lockscreen_access', C.c_int, C.c_char_p, C.c_int)
        def stock(*_):
            name = picture(q2).value
            if name != DEFAULT_WALL and (access(name, 4) if hooked else -1) != 0:
                picture(q2).value = DEFAULT_WALL
            return 0
        q2.fw.mock('stock_saverlist_trampoline', stock)
        q2.fw.var('fw_ctx_p_deque_screensaverlist', C.c_void_p).value = 0x5150
        q2.fw.mock('fw_deque_size', lambda q, *_: len(self.names))
        q2.fw.mock('fw_deque_at', lambda q, i, *_: self.at(i))
        q2.fw.mock('fw_deque_pop_back', lambda q, *_: self.names.pop() and 0)
        q2.fw.mock('fw__deque_push_back', lambda q, s, *_: self.names.append(C.string_at(s)))

    def at(self, i):
        self.held.append(C.create_string_buffer(self.names[i]))
        return C.addressof(self.held[-1])


class Bitmaps:
    """bitmap_create_ex's bitmaps: a header and pixels of their line length; canvas_draw_image's draws."""
    def __init__(self, q2):
        self.made, self.blocks, self.drawn = {}, [], []
        q2.fw.mock('bitmap_create_ex', self.create)
        q2.fw.mock('bitmap_lock_buffer_for_write', lambda bm, *_: C.addressof(self.made[bm][2]))
        q2.fw.mock('bitmap_get_line_length', lambda bm, *_: self.made[bm][0] * 4)
        q2.fw.mock('canvas_draw_image', lambda canvas, bm, src, dst, *_: self.drawn.append(
            (bm, tuple((C.c_int * 4).from_address(dst)))) and 0)

    def create(self, w, h, line, fmt, *_):
        header, pixels = C.create_string_buffer(0x40), (C.c_uint * (w * h))()
        self.blocks += [header, pixels]
        self.made[C.addressof(header)] = (w, h, pixels)
        return C.addressof(header)


@pytest.mark.parametrize('hooked', [True, False], ids=['access-hooked', 'stock-reset'])
def test_a_built_in_wallpaper_picked_is_kept_across_a_restart_and_drawn_on_the_lock_screen(q2, hooked):
    """hooked: the picker's check goes through lockscreen_access, as built; else stock's own check resets the
    picture, and the picker's hook (lockscreen_images) puts the built-in back."""
    no_such_file(q2)
    startup_picture(q2)
    card = b'/mnt/mmc/lockscreenimage/a.jpg'
    pics = Pictures(q2, [DEFAULT_WALL, card], hooked)
    q2.fw.fn('lockscreen_images', C.c_int)()  # the Lock screen page's picker
    assert pics.names == [DEFAULT_WALL, *WALLS, card] and picture(q2).value == DEFAULT_WALL
    tide = pics.names[1 + WALLS.index(b'q2pod:tide')]
    picture(q2).value = tide  # stock's click on it: the picture, saved as SYSSET SCREENSAVERPATH
    q2.flash.ini[b'SYSSET', b'SCREENSAVERPATH'] = tide
    q2.power_on()
    no_such_file(q2)
    startup_picture(q2)
    assert picture(q2).value == tide  # read back at boot: a built-in passes stock's check
    pics = Pictures(q2, [DEFAULT_WALL], hooked)
    q2.fw.fn('lockscreen_images', C.c_int)()  # the picker opened again
    assert picture(q2).value == tide and pics.names == [DEFAULT_WALL, *WALLS]
    bitmaps = Bitmaps(q2)
    paint = q2.fw.fn('ringnav_paint', C.c_int, C.c_void_p, C.c_void_p)  # the border hook, each widget painted
    canvas = C.create_string_buffer(0x100)
    for _ in range(2):  # two screen-ons, two lock windows
        paint(q2.screen.lookup(lock_window(q2), 'img_screensaver'), canvas)
    (bm, (w, h, pixels)), = bitmaps.made.items()  # rendered once, at the picture's size
    assert bitmaps.drawn == [(bm, (0, 0, 375, 320))] * 2 and (w, h) == (375, 320)
    # Tide: navy into azure, opaque: blue over red in every pixel
    assert all(p >> 24 == 0xff and p >> 16 & 255 > p & 255 for p in pixels)


# The time zone (docs/internals.md#clock).

def status_bar(q2):
    """The status bar and its clock, which the bar's first paint (ringnav_paint_bg) starts: the clock's label."""
    bar = q2.screen.window('system_bar', 'label_clock', parent=q2.screen.wm)
    q2.fw.var('fw_ctx_system_bar', C.c_void_p).value = bar
    q2.fw.fn('ringnav_paint_bg', C.c_int, C.c_void_p, C.c_void_p)(bar, C.create_string_buffer(0x100))
    q2.run_timers()
    return q2.screen.lookup(bar, 'label_clock')


def select_timezone(q2, zone):
    """Stock setting the zone: g_time_zone, then select_timezone, hooked (ringnav_timezone). config_init does it at
    boot with the saved index, the Time Zone page's click with its row's."""
    q2.var('g_time_zone').value = zone
    q2.fw.fn('ringnav_timezone', C.c_int)()


def zone_rows(q2):
    """System settings → Date and Time → Time Zone (autotime_page): stock builds its rows in order, row 0 the
    automatic switch, each through its row builder, hooked (ringnav_timezone_row), which hands stock the index it
    names, ticks and clicks the row by (row k: zone k - 1, as stock's table); stock's row is a button holding a
    label. [(the label's text, stock's index)] top to bottom."""
    given: list[int] = []
    def stock_row(item, index, *_):
        given.append(index)
        q2.screen.new(q2.screen.new(item, 'button', 0, 0, 375, 70), 'hscroll_label', 0, 0, 246, 70)
    q2.fw.mock('stock_timezone_row_trampoline', stock_row)
    view = q2.screen.lookup(q2.screen.window('autotime_page', 'list_view_zone'), 'list_view_zone')
    build = q2.fw.fn('ringnav_timezone_row', None, C.c_void_p, C.c_int)
    rows = []
    for i in range(len(TIMEZONES) + 1):
        item = q2.screen.new(view, 'list_item', 0, 0, 375, 70)
        build(item, i)
        label, = [w for w in q2.screen.subtree(item) if q2.screen.types[w] == 'hscroll_label']
        rows.append((q2.screen.texts.get(label, ''), given[-1]))  # '': stock's text, which the model leaves out
    return rows


@pytest.mark.parametrize('daylight, york, clock', [(set(), 'GMT-5 New York', '07:00'),
                                                   ({'America/New_York'}, 'GMT-4 New York', '08:00')],
                         ids=['standard', 'daylight-saving'])
def test_a_time_zone_picked_from_its_list_moves_the_clock_at_once_and_is_set_again_at_boot(q2, daylight, york,
                                                                                            clock):
    zones = [tz for _, tz in TIMEZONES]
    q2.wall, q2.daylight = NOON, daylight
    q2.var('g_time24h_flag').value = 1
    select_timezone(q2, zones.index('Europe/London'))  # the zone saved, at boot
    bar = status_bar(q2)
    assert q2.screen.texts[bar] == '12:00'
    rows = zone_rows(q2)
    assert rows[0] == ('', 0)  # the switch: stock's own
    # the list read each zone's offset now; the saved zone is set again
    assert q2.zone == 'Europe/London' and q2.screen.texts[bar] == '12:00'
    listed = rows[1:]
    offsets = [host.tools_build.timezone_offset(label) for label, _ in listed]
    assert offsets == sorted(offsets)  # west to east, by the offset each has now
    assert sorted(index for _, index in listed) == list(range(1, len(TIMEZONES) + 1))  # each zone once
    # each row clicks the zone it names: its city is its index's
    assert all(label.split(' ', 1)[1] == TIMEZONES[index - 1][0].split(' ', 1)[1] for label, index in listed)
    picked, = [index for label, index in listed if label == york]
    assert picked - 1 == zones.index('America/New_York')
    tzsets = len(q2.fw.calls('fw_tzset'))
    select_timezone(q2, picked - 1)  # stock's click on that row
    assert q2.zone == 'America/New_York'
    assert len(q2.fw.calls('fw_tzset')) > tzsets  # localtime_r reloads no TZ itself
    assert q2.screen.texts[bar] == clock  # at once
    q2.power_on()
    select_timezone(q2, picked - 1)  # stock saved the index; config_init reads it back
    assert q2.zone == 'America/New_York'
    q2.var('g_time24h_flag').value = 1
    assert q2.screen.texts[status_bar(q2)] == clock


def test_a_time_zone_index_past_the_table_is_stocks_own(q2):
    q2.var('g_time_zone').value = len(TIMEZONES)
    q2.fw.fn('ringnav_timezone', C.c_int)()
    assert q2.fw.calls('stock_timezone_trampoline') and not q2.fw.calls('toolsSetTimeZone')


# Screen off and the UI loop's sleep (docs/internals.md#battery).

def painter(q2):
    """The window manager's own paint (its vtable's +0xc): the frames it painted."""
    frames = []
    paint = C.CFUNCTYPE(C.c_int, C.c_void_p)(lambda wm: frames.append(wm) or 0)
    vt = C.create_string_buffer(0x40)
    C.c_void_p.from_address(C.addressof(vt) + 0xc).value = C.cast(paint, C.c_void_p).value
    C.c_void_p.from_address(q2.screen.wm + 0x94).value = C.addressof(vt)
    q2.screen.blocks += [paint, vt]
    return frames


def frame(q2):
    """window_manager_paint, a leaf hooked: ringnav_wm_paint, each loop pass."""
    return q2.fw.fn('ringnav_wm_paint', C.c_int, C.c_void_p)(q2.screen.wm)


def test_the_screen_off_draws_nothing_and_the_first_lit_pass_redraws_all_of_it(q2):
    frames = painter(q2)
    lit(q2)
    frame(q2)
    assert len(frames) == 1
    dark(q2)  # stock's screen_action(0): the backlight off, the framebuffer blanked
    assert frame(q2) == 0 and len(frames) == 1  # Now Playing's timer drawing into a blank screen: no paint
    q2.loop()
    before = len(invalidated(q2))
    lit(q2)
    assert invalidated(q2)[before:] == [(q2.screen.wm, 0)]
    frame(q2)
    assert len(frames) == 2


def test_a_dark_pass_sleeps_longer_once_nothing_plays_and_the_dac_is_off(q2):
    usleep = q2.fw.fn('ringnav_dark_usleep', C.c_int, C.c_uint)  # stock's 200 ms status poller sleeps here
    polls = lambda: [args[0] for _, args in q2.fw.calls('fw_usleep')]  # noqa: E731
    q2.status = PLAYING
    dark(q2)
    playing = q2.sleeps()[-1]
    usleep(200000)
    q2.status = PAUSED
    q2.loop()
    paused = q2.sleeps()[-1]
    q2.fw.var('fw_ctx_g_dacoff_time', C.c_int).value = -1  # check_dacoff_state powered the DAC down
    q2.loop()
    quiet = q2.sleeps()[-1]
    usleep(200000)
    assert playing == paused < quiet
    assert polls()[0] == 200000 < polls()[1]  # dark and quiet, stock's pollers slow down too
    lit(q2)
    usleep(200000)
    assert polls()[-1] == 200000


def test_a_quiet_dark_pass_keeps_the_quick_pace_while_a_second_wake_press_may_come(q2):
    q2.flash.ini[b'Q2POD', b'WAKEDOUBLE'] = b'1'
    q2.fw.var('fw_ctx_g_dacoff_time', C.c_int).value = -1
    q2.loop()
    dark(q2)
    quiet = q2.sleeps()[-1]
    assert q2.key(KEY_CENTER, EVT_KEY_DOWN) is False  # the first press: a second may follow within WAKE_MS
    pressed = q2.now
    assert q2.key(KEY_CENTER, EVT_KEY_UP, 80) is False
    q2.loop(ms=pressed + WAKE_MS - 1 - q2.now)
    assert q2.sleeps()[-1] < quiet  # the second press is timed as before
    q2.loop(ms=1)
    assert q2.sleeps()[-1] == quiet  # WAKE_MS after it, none can come


def test_a_lit_screen_idles_only_once_input_has_been_still_for_a_while(q2):
    lit(q2)
    q2.press(KEY_PLAY)
    count = len(q2.sleeps())
    q2.loop(ms=50)
    assert len(q2.sleeps()) == count  # input a moment ago: stock's pace
    q2.loop(ms=IDLE_MS - 50)
    assert len(q2.sleeps()) == count + 1  # still for IDLE_MS
    idle = q2.sleeps()[-1]
    dark(q2)
    assert 0 < idle < q2.sleeps()[-1]  # lit, an idle pass is shorter than a dark one
    assert len(q2.fw.calls('stock_sleep_trampoline')) == 4  # stock's own pacing follows each of the four passes


# Screen Off Time. Stock counts down the seconds and restores the panel on wake.

def panel_levels(q2):
    return [a[0] for _, a in q2.fw.calls('toolSetBackLight')]


def test_the_last_three_seconds_dim_once_and_a_timeout_never_relights_the_panel(q2):
    left = q2.var('fw_ctx_g_backlight_time', C.c_int)
    q2.var('g_lightness').value = 42
    left.value = 4
    lit(q2)
    assert panel_levels(q2) == []
    for left.value in (3, 3, 2, 1):
        q2.loop()
    assert panel_levels(q2) == [1] and q2.var('g_lightness').value == 42
    left.value = 0
    dark(q2)
    left.value = 15
    lit(q2)
    assert panel_levels(q2) == [1]


@pytest.mark.parametrize('end', [O['EVT_POINTER_UP_BEFORE'] - 1, O['EVT_POINTER_ABORT'], None])
def test_a_touch_during_the_warning_wakes_without_dispatching_the_gesture(q2, end):
    left = q2.var('fw_ctx_g_backlight_time', C.c_int)
    q2.var('g_lightness').value = 67
    left.value = 2
    lit(q2)
    down = O['EVT_POINTER_FIRST']
    assert not q2.key(0, down)
    assert panel_levels(q2) == [1, 68]
    assert q2.fw.calls('reset_poweroptions_timer')[-1][1][:3] == (1, 1, 1)
    left.value = 30  # the reset above
    q2.loop()
    assert not q2.key(0, O['EVT_POINTER_MOVE_BEFORE'] - 1)
    if end is not None:
        assert not q2.key(0, end)
    assert q2.key(0, down) and q2.key(0, O['EVT_POINTER_UP_BEFORE'] - 1)
    assert panel_levels(q2) == [1, 68]


def test_a_button_still_acts_and_a_keep_awake_reset_cancels_a_later_warning(q2):
    left = q2.var('fw_ctx_g_backlight_time', C.c_int)
    left.value = 1
    q2.var('g_lightness').value = 49
    lit(q2)
    assert q2.press(KEY_PLAY) == (True, True)
    assert panel_levels(q2) == [1, 50]
    left.value = 3
    q2.loop()
    left.value = 60
    q2.loop()
    assert panel_levels(q2) == [1, 50, 1, 50]


@pytest.mark.parametrize('seconds, brightness', [(0, 42), (-1, 42), (3, 0)])
def test_no_warning_means_no_extra_tap(q2, seconds, brightness):
    q2.var('fw_ctx_g_backlight_time', C.c_int).value = seconds
    q2.var('g_lightness').value = brightness
    lit(q2)
    assert q2.key(0, O['EVT_POINTER_FIRST']) and not panel_levels(q2)


# Waking (docs/internals.md#wake).

def test_wake_double_press_chosen_on_controls_wakes_only_on_a_second_press_after_a_restart(q2):
    controls(q2)
    assert q2.screen.row('Wake') == 'Wake: Single Press'
    q2.screen.click('Wake')
    assert q2.screen.row('Wake') == 'Wake: Double Press' and q2.flash.get('Q2POD', 'WAKEDOUBLE') == '1'
    q2.power_on()
    q2.loop()  # the first pass reads the settings
    dark(q2)
    assert q2.press(KEY_CENTER) == (False, False)  # a pocket bump stays dark
    # WAKE_MS after the first: too late for it, a lone press again
    assert (q2.key(KEY_CENTER, EVT_KEY_DOWN, WAKE_MS - 80), q2.key(KEY_CENTER, EVT_KEY_UP, 80)) == (False, False)
    assert q2.press(KEY_CENTER) == (True, True)  # a second within WAKE_MS wakes, press and release


def test_a_single_press_wakes_and_a_blind_second_press_only_wakes(q2):
    q2.loop()
    dark(q2)
    assert q2.press(KEY_CENTER) == (True, True)
    lit(q2)
    assert invalidated(q2).count((q2.screen.wm, 0)) == 1  # the first lit pass repaints everything once
    assert q2.press(KEY_CENTER) == (False, False)  # made during the wake's stall: no click on the row
    # WAKE_MS after that pass, a press is the user's own
    assert (q2.key(KEY_CENTER, EVT_KEY_DOWN, WAKE_MS - 130), q2.key(KEY_CENTER, EVT_KEY_UP, 80)) == (True, True)
    q2.loop()
    assert invalidated(q2).count((q2.screen.wm, 0)) == 1


def test_dark_return_is_dropped_but_play_works(q2):
    q2.loop()
    dark(q2)
    assert q2.press(KEY_RETURN) == (False, False)  # a bump of Back leaves the page alone
    assert q2.press(KEY_PLAY) == (True, True)
    lit(q2)
    assert q2.press(KEY_RETURN) == (True, True)


# Standby limit (docs/internals.md#standby-limit).

def standby(q2, asleep):
    """Stock's Standby timer ran out: toolsIntoStandby, hooked (ringnav_standby), suspends for asleep seconds."""
    q2.asleep = asleep
    return q2.fw.fn('ringnav_standby', C.c_int)()


def alarms(q2):
    return [data for path, data in q2.disk.written if path == RTC_ALARM]


@pytest.mark.parametrize('presses, saved, hours, late', [(1, 1, 1, 5), (2, 2, 8, 0), (3, 4, 12, 0), (4, 3, 24, 5)])
def test_a_standby_limit_chosen_on_power_ends_that_long_a_standby_in_a_power_off(q2, presses, saved, hours, late):
    q2.fw.var('g_standbyflag', C.c_ubyte).value = 1  # Auto-standby on: the limit counts only in a Standby
    q2.open('systemset/powermanager_page')
    assert q2.screen.row('Standby Limit') == 'Standby Limit: Off'
    for _ in range(presses):
        q2.screen.click('Standby Limit')
    assert q2.screen.row('Standby Limit') == f'Standby Limit: {hours} h'
    assert q2.flash.get('Q2POD', 'STANDBYLIMIT') == str(saved)
    q2.power_on()
    q2.loop()
    start = q2.rtc
    standby(q2, hours * 3600 + late)  # on a Q2 the alarm's resume came 5 s after it
    # rtc-sysfs refuses a new alarm while one is set: cleared, set, and cleared on the resume
    assert alarms(q2) == [b'0', b'%d' % (start + hours * 3600), b'0']
    assert b'power:suspending' in q2.asleep_state  # what a resume that never came leaves behind
    assert 'poweroff_page' not in q2.pages
    q2.loop()  # the resume stays dark; the next pass powers off as stock's Auto power-off
    assert q2.pages.count('poweroff_page') == 1
    q2.loop()
    assert q2.pages.count('poweroff_page') == 1


LIMIT_1 = O['STANDBY_LIMIT_1'] * 3600  # STANDBYLIMIT 1, in seconds


@pytest.mark.parametrize('asleep, cable, status', [(LIMIT_1 // 2, 0, STOPPED), (LIMIT_1 - 1, 0, STOPPED),
                                                   (LIMIT_1 + 5, 1, STOPPED), (LIMIT_1 + 5, 0, PLAYING)])
def test_a_standby_ended_sooner_or_with_a_cable_in_or_music_playing_stays_on(q2, asleep, cable, status):
    q2.flash.ini[b'Q2POD', b'STANDBYLIMIT'] = b'1'
    q2.loop()
    standby(q2, asleep)
    q2.var('g_usbdet_value').value, q2.status = cable, status
    q2.loop()
    q2.loop()
    assert 'poweroff_page' not in q2.pages and alarms(q2)[-1] == b'0'
    q2.var('g_usbdet_value').value, q2.status = 0, STOPPED
    start = q2.rtc
    standby(q2, LIMIT_1 // 2)
    assert alarms(q2)[-2] == b'%d' % (start + LIMIT_1)  # the next Standby counts from zero
    q2.loop()
    assert 'poweroff_page' not in q2.pages


@pytest.mark.parametrize('limit, rtc, alarm', [('0', True, True), ('1', False, True), ('1', True, False)])
def test_without_a_limit_a_clock_or_an_alarm_standby_is_stocks(q2, limit, rtc, alarm):
    q2.flash.ini[b'Q2POD', b'STANDBYLIMIT'] = limit.encode()
    if not rtc:
        q2.flash.files.pop(RTC_NOW)
    if not alarm:  # rtc-sysfs refuses it
        fopen = q2.disk.fopen
        q2.fw.mock('fw_fopen', lambda path, mode, *_: 0 if C.string_at(path) == RTC_ALARM.encode()
                   else fopen(path, mode))
    q2.loop()
    standby(q2, 7 * 24 * 3600)
    q2.loop()
    q2.loop()
    assert alarms(q2) == [] and 'poweroff_page' not in q2.pages
    assert q2.fw.calls('stock_standby_trampoline')


# Power: the charge limit, the watchdog and the state record (docs/internals.md#charge-limit, #watchdog).

def test_full_charge_once_can_be_chosen_before_the_limit_and_only_for_this_cable(q2):
    level = q2.var('fw_ctx_g_power_capacity', C.c_int)
    cable = q2.var('g_usbdet_value')
    cable.value, level.value = 1, O['CHARGE_STOP'] - 1
    q2.var('fw_ctx_g_power_chargestate', C.c_int).value = 1
    q2.open('systemset/powermanager_page')
    q2.screen.click('Battery & Charging')
    q2.screen.click('Charge Limit')
    q2.screen.click('Full Charge Once')
    q2.loop()
    level.value += 1
    q2.loop(ms=O['CHARGE_POLL_MS'])
    assert not q2.fw.calls('switch_charge_enable')  # already charging, keep going

    cable.value = 0
    q2.loop(ms=1)
    cable.value = 1
    q2.loop(ms=O['CHARGE_POLL_MS'])
    assert q2.screen.switch('Full Charge Once') == 'switch_off'
    assert q2.fw.calls('switch_charge_enable')[-1][1][0] == 0


@pytest.mark.parametrize('end', ['unplug', 'cancel', 'restart'])
def test_full_charge_once_leaves_the_saved_limit_on(q2, end):
    stop, poll = O['CHARGE_STOP'], O['CHARGE_POLL_MS']
    cable = q2.var('g_usbdet_value')
    level = q2.var('fw_ctx_g_power_capacity', C.c_int)
    state = q2.var('fw_ctx_g_power_chargestate', C.c_int)
    cable.value, level.value, state.value = 1, stop, 1
    q2.open('systemset/powermanager_page')
    q2.screen.click('Battery & Charging')
    q2.screen.click('Charge Limit')
    q2.loop()
    assert q2.fw.calls('switch_charge_enable')[-1][1][0] == 0

    state.value = 0  # the limit has stopped charging
    q2.screen.click('Full Charge Once')
    q2.loop()
    assert q2.fw.calls('switch_charge_enable')[-1][1][0] == 1
    level.value, state.value = 100, 2  # Full, still on the same cable
    q2.loop(ms=poll)
    assert q2.screen.switch('Full Charge Once') == 'switch_on'
    assert [args[0] for _, args in q2.fw.calls('switch_charge_enable')] == [0, 1]
    assert q2.flash.get('Q2POD', 'CHARGELIMIT') == '1'

    if end == 'unplug':
        cable.value = 0
    elif end == 'cancel':
        q2.screen.click('Full Charge Once')
    else:
        q2.power_on()
        q2.var('g_usbdet_value').value = 1
        q2.var('fw_ctx_g_power_capacity', C.c_int).value = stop + 1
        q2.open('systemset/powermanager_page')
        q2.screen.click('Battery & Charging')
    q2.loop(ms=1)  # don't wait another five seconds for the limit
    assert q2.screen.switch('Charge Limit') == 'switch_on'
    assert q2.screen.switch('Full Charge Once') == 'switch_off'
    assert q2.fw.calls('switch_charge_enable')[-1][1][0] == 0


def test_a_charge_limit_chosen_on_power_holds_charging_between_its_resume_and_stop_levels_after_a_restart(q2):
    stop, resume, poll = O['CHARGE_STOP'], O['CHARGE_RESUME'], O['CHARGE_POLL_MS']
    enable = lambda: [args[0] for _, args in q2.fw.calls('switch_charge_enable')]  # noqa: E731
    q2.fw.var('fw_ctx_g_power_capacity', C.c_int).value = stop + 5
    q2.fw.var('fw_ctx_g_power_chargestate', C.c_int).value = 1  # charging
    q2.loop()
    q2.open('systemset/powermanager_page')
    q2.screen.click('Battery & Charging')
    assert q2.screen.switch('Charge Limit') == 'switch_off'
    q2.screen.click('Charge Limit')
    assert q2.screen.switch('Charge Limit') == 'switch_on' and q2.flash.get('Q2POD', 'CHARGELIMIT') == '1'
    q2.loop()
    assert enable() == [0]  # from the next pass, though the last poll was a moment ago
    q2.power_on()
    level = q2.fw.var('fw_ctx_g_power_capacity', C.c_int)
    state = q2.fw.var('fw_ctx_g_power_chargestate', C.c_int)
    level.value, state.value = stop - 1, 1
    q2.loop()
    assert enable() == []  # charging on, short of the stop level
    level.value = stop
    q2.loop(ms=poll - 1)
    assert enable() == []  # polled every CHARGE_POLL_MS
    q2.loop(ms=1)
    assert enable() == [0]  # stopped at the stop level
    state.value = -1
    q2.loop(ms=poll)
    assert enable() == [0]
    level.value, state.value = resume + 3, 1  # USB mode's exit turned it back on
    q2.loop(ms=poll)
    assert enable() == [0, 0]
    level.value, state.value = resume + 1, -1
    q2.loop(ms=poll)
    assert enable() == [0, 0]  # held until the resume level
    level.value = resume
    q2.loop(ms=poll)
    assert enable() == [0, 0, 1]  # handed back


WDT_START, WDT_STOP, WDT_FEED = 0x8004570d, 0x2000570e, 0x2000570f  # docs/internals.md#watchdog


def watchdog(q2):
    """/dev/jz_watchdog: its ioctls in order, Standby's suspend among them."""
    events: list[object] = []
    q2.fw.mock('fw_open', lambda path, flags, *_: 9 if C.string_at(path) == b'/dev/jz_watchdog' else -1)
    q2.fw.mock('fw_ioctl', lambda fd, req, arg, *_: events.append(
        (fd, req & 0xffffffff, C.c_int.from_address(arg).value if req & 0xffffffff == WDT_START else None)) or 0)
    suspend = q2.suspend
    q2.fw.mock('stock_standby_trampoline', lambda *_: events.append('suspend') or suspend())
    return events


def test_the_watchdog_starts_with_the_ui_loop_is_fed_each_pass_and_rests_through_standby(q2):
    events = watchdog(q2)
    q2.loop()
    q2.loop()
    assert events == [(9, WDT_START, O['WDT_MS']), (9, WDT_FEED, None)]
    del events[:]
    standby(q2, 3600)  # it counts on the RTC through a suspend
    q2.loop()
    assert events == [(9, WDT_STOP, None), 'suspend', (9, WDT_START, O['WDT_MS']), (9, WDT_FEED, None)]


@pytest.mark.parametrize('out_of_memory', [False, True])
def test_a_refused_update_gives_the_watchdog_and_the_state_record_back(q2, out_of_memory):
    """Stock leaves the modal loop on refusal, even if no destroy handler could be installed."""
    events = watchdog(q2)
    q2.loop()
    if out_of_memory:
        q2.fw.mock('widget_on', lambda *_: 0)
    win = q2.build('ringnav_checkfw', 'checkfw_dialog', 'view')
    q2.loop()
    assert events[1:] == [(9, WDT_STOP, None)] and STATE not in q2.flash.files  # resting while the flash may be written
    if out_of_memory:
        q2.fw.mock('idle_add', lambda *_: 0)  # the close itself need not be queued for feeding to resume
    close = q2.fw.fn('ringnav_dialog_close', C.c_int, C.c_void_p, C.c_void_p)
    close(0x65618c, win)
    q2.loop()
    assert events[2:] == [(9, WDT_START, O['WDT_MS']), (9, WDT_FEED, None)] and STATE in q2.flash.files
    del events[:]
    close(0x65618c, win)  # the same address later belongs to another dialog
    assert not events
    q2.screen.back()
    standby(q2, 3600)
    q2.loop()
    assert events[-2:] == [(9, WDT_START, O['WDT_MS']), (9, WDT_FEED, None)]


def test_another_dialog_and_standby_leave_the_watchdog_off_during_an_update(q2):
    events = watchdog(q2)
    q2.loop()
    win = q2.build('ringnav_checkfw', 'checkfw_dialog', 'view')
    other = q2.screen.window('confirminfo_dialog')
    close = q2.fw.fn('ringnav_dialog_close', C.c_int, C.c_void_p, C.c_void_p)
    close(0x65618c, other)
    q2.screen.back()
    standby(q2, 3600)
    q2.loop()
    assert events[1:] == [(9, WDT_STOP, None), (9, WDT_STOP, None), 'suspend']
    q2.fw.fn('ringnav_reboot', C.c_int)()  # success commits to reboot even if the window later closes
    close(0x65618c, win)
    q2.loop()
    assert STATE not in q2.flash.files
    assert events[-1] == 'suspend'


def test_the_state_record_says_what_the_q2_does_and_a_power_off_removes_it(q2):
    events = watchdog(q2)
    q2.fw.var('fw_ctx_g_power_capacity', C.c_int).value = 64
    q2.loop()
    assert q2.flash.files[STATE] == b'screen:off power:running cable:out battery:64 play:stopped out:jack\n'
    q2.loop()
    assert [path for path, _ in q2.disk.written].count(STATE + '.tmp') == 1  # rewritten only on a change
    q2.status, q2.way = PLAYING, 1
    lit(q2)
    assert q2.flash.files[STATE] == b'screen:on power:running cable:out battery:64 play:playing out:bluetooth\n'
    del events[:]
    q2.fw.fn('ringnav_savequeue', C.c_int)()  # the power-off page's into_poweroff saves, hooked
    assert STATE not in q2.flash.files and events == [(9, WDT_STOP, None)]  # a clean end: nothing to report
    q2.loop()
    assert STATE not in q2.flash.files and events == [(9, WDT_STOP, None)]  # nothing fed or recorded after


def test_a_state_record_not_written_whole_leaves_the_last_one(q2):
    watchdog(q2)
    q2.fw.var('fw_ctx_g_power_capacity', C.c_int).value = 64
    q2.loop()
    old = q2.flash.files[STATE]
    q2.fw.mock('fw_fwrite', lambda *_: 0)  # the flash full, or the power gone, mid-write
    q2.fw.var('fw_ctx_g_power_capacity', C.c_int).value = 63
    opened = len(q2.fw.calls('fw_fopen'))
    for _ in range(4):
        q2.loop()
    assert q2.flash.files[STATE] == old
    tries = [c for c in q2.fw.calls('fw_fopen')[opened:] if C.string_at(c[1][0]) == (STATE + '.tmp').encode()]
    assert len(tries) == 1  # once a change, not once a pass


# The headset (docs/internals.md#headset-controls-and-volume).

def test_a_fast_reconnect_discards_the_old_headsets_keys_before_the_new_links_first_play(q2):
    from test_headset import PLAYKEY, PLAYPAUSE, hs, queue, threads

    fw = q2.fw
    threads(fw)
    q2.status, q2.way = PLAYING, 1
    q2.var('g_bluetoothflag').value = 1
    link = q2.var('bt_linkstatus')
    link.value = 1
    q2.loop()
    worker = hs(fw)
    assert worker.running and worker.worker_generation == worker.generation
    queue(fw, PLAYKEY, PLAYPAUSE)
    link.value = 0
    q2.loop()
    assert q2.status == PAUSED and len(fw.calls('stock_pause_trampoline')) == 1

    # The old worker hasn't observed the disconnect yet. It must not feed the new link.
    link.value = 1
    q2.loop()
    assert worker.worker_generation != worker.generation and q2.status == PAUSED
    worker.running = 0
    q2.loop()
    assert worker.worker_generation == worker.generation and worker.head == worker.tail
    assert q2.status == PAUSED and len(fw.calls('stock_pause_trampoline')) == 1

    queue(fw, PLAYKEY)  # automatic Play on the new connection
    q2.loop(ms=300)
    assert q2.status == PAUSED
    queue(fw, PLAYKEY)  # the listener's own press
    q2.loop(ms=300)
    assert q2.status == PLAYING and len(fw.calls('stock_pause_trampoline')) == 2


def test_a_car_connects_sends_play_and_takes_a_dashboard_press_on_each_trip(q2):
    from test_headset import PLAYKEY, PLAYPAUSE, hs, queue

    q2.status, q2.way = PAUSED, 1
    q2.var('g_bluetoothflag').value = 1
    link = q2.var('bt_linkstatus')
    for trip in range(2):
        link.value = 1
        q2.loop()
        queue(q2.fw, PLAYKEY)  # the car sends Play automatically
        q2.loop(ms=500)
        assert q2.status == PAUSED and len(q2.fw.calls('stock_pause_trampoline')) == 2 * trip
        queue(q2.fw, PLAYKEY)  # the driver presses Play well before five seconds
        q2.loop(ms=300)
        assert q2.status == PLAYING
        queue(q2.fw, PLAYPAUSE)
        q2.loop(ms=300)
        assert q2.status == PAUSED
        link.value = 0
        q2.loop()
        hs(q2.fw).running = 0  # the old worker exits on seeing its generation change


@pytest.mark.parametrize('status, after', [(PLAYING, PAUSED), (PAUSED, PAUSED), (STOPPED, STOPPED)])
def test_a_bluetooth_headset_going_pauses_what_plays_and_coming_back_resumes_nothing(q2, status, after):
    q2.var('g_bluetoothflag').value = q2.var('bt_linkstatus').value = 1
    q2.status = status
    q2.loop()
    q2.loop()
    assert q2.status == status
    q2.var('bt_linkstatus').value = 0  # the link drops
    q2.loop()
    assert q2.status == after
    q2.var('bt_linkstatus').value = 1
    q2.loop()
    q2.loop()
    assert q2.status == after and len(q2.fw.calls('stock_pause_trampoline')) == (status == PLAYING)


# Bluetooth volume (docs/internals.md#headset-controls-and-volume).

def output(q2, way):
    """Stock's config_outputchannel moving the output: mclSetOutputWay, hooked (ringnav_output)."""
    q2.fw.fn('ringnav_output', C.c_int, C.c_int)(way)


def set_volume(q2, v):
    """Stock's volume dialog: g_volume, then its save, write_int_config's PLAYSET VOLUME."""
    q2.var('g_volume').value = v
    q2.fw.fn('write_int_config', C.c_long, C.c_long, C.c_char_p, C.c_char_p)(v, b'PLAYSET', b'VOLUME')


def test_each_bluetooth_device_and_the_wire_keep_their_own_volumes_across_a_restart(q2):
    volume = lambda: q2.var('g_volume').value  # noqa: E731
    speaker, earbuds = '00:11:22:33:44:55', 'AA:BB:CC:DD:EE:FF'
    q2.var('g_maxvolume').value = 100
    set_volume(q2, 30)
    bt_device(q2.fw, speaker)
    output(q2, 1)  # a speaker connects
    assert q2.way == 1 and volume() == 30  # no Bluetooth level saved yet: the wired one carries over
    set_volume(q2, 100)
    output(q2, 0)  # it goes, the level just set still to save: under its own key
    assert q2.flash.get('PLAYSET', 'VOLUME') == '30' and q2.flash.get('Q2POD', 'BTV001122334455') == '100'
    assert volume() == 30 and q2.fw.calls('device_set_volume')[-1][1][0] == 30
    bt_device(q2.fw, earbuds)
    output(q2, 1)
    assert volume() == 30  # new earbuds: never the speaker's 100
    set_volume(q2, 45)
    output(q2, 0)
    assert q2.flash.get('Q2POD', 'BTVAABBCCDDEEFF') == '45' and q2.flash.get('PLAYSET', 'BT_VOLUME') is None
    q2.power_on()
    q2.var('g_maxvolume').value = 100
    q2.var('g_volume').value = int(q2.flash.get('PLAYSET', 'VOLUME'))  # stock's boot reads the wired key
    bt_device(q2.fw, speaker)
    output(q2, 1)
    assert volume() == 100 and q2.fw.calls('device_set_volume')[-1][1][0] == 100
    output(q2, 0)
    bt_device(q2.fw, earbuds)
    output(q2, 1)
    assert volume() == 45
    q2.var('g_maxvolume').value = 40  # a lower volume limit since
    output(q2, 0)
    bt_device(q2.fw, speaker)
    output(q2, 1)
    assert volume() == 40


@pytest.mark.parametrize('adjusted', [False, True])
def test_max_volume_limits_a_headset_without_replacing_its_level_on_disconnect(q2, adjusted):
    q2.flash.ini[b'Q2POD', b'BTV001122334455'] = b'85'
    q2.var('g_maxvolume').value = 40
    set_volume(q2, 20)
    bt_device(q2.fw, '00:11:22:33:44:55')
    output(q2, 1)
    assert q2.var('g_volume').value == 40
    if adjusted:
        set_volume(q2, 30)
        set_volume(q2, 40)  # back at the cap by choice
    output(q2, 0)
    assert q2.var('g_volume').value == 20
    assert q2.flash.get('Q2POD', 'BTV001122334455') == ('40' if adjusted else '85')
    q2.var('g_maxvolume').value = 100
    output(q2, 1)
    assert q2.var('g_volume').value == (40 if adjusted else 85)


def saves(q2):
    """Each volume save that reached config.ini, a rewrite of the whole file: (level, key)."""
    return [(a[0], C.string_at(a[2])) for _, a in q2.fw.calls('stock_write_config_trampoline')]


@pytest.mark.parametrize('way, lit, gap, key', [
    (0, 1, 40, b'VOLUME'), (0, 0, 40, b'VOLUME'),  # the wheel: a tick every 40 ms, the screen on or off
    (1, 1, 400, b'BT_VOLUME'), (1, 0, O['BT_VOLUME_SLOW_MS'], b'BT_VOLUME'),  # a headset's key held, at bt_volume_poll's pace
])
def test_a_volume_gesture_is_one_save_once_it_settles(q2, way, lit, gap, key):
    q2.way = way
    q2.var('g_backlight_status').value, q2.var('g_maxvolume').value = lit, 100
    for v in range(21, 51):  # thirty steps
        set_volume(q2, v)
        q2.loop(ms=gap)
    assert saves(q2) == []
    q2.loop(ms=VOLUME_SAVE_MS - gap - 1)
    assert saves(q2) == []
    q2.loop(ms=1)
    q2.loop(ms=VOLUME_SAVE_MS)
    assert saves(q2) == [(50, key)]


@pytest.mark.parametrize('flush', [False, True])
def test_a_failed_volume_save_retries_after_settling_or_at_a_clean_end(q2, flush):
    q2.fw.mock('stock_write_config_trampoline', lambda *_: -1)
    set_volume(q2, 15)
    q2.loop(ms=VOLUME_SAVE_MS)
    q2.fw.mock('stock_write_config_trampoline', lambda v, s, k, *_: q2.put(s, k, b'%d' % v))
    q2.loop(ms=VOLUME_SAVE_MS - 1)
    assert saves(q2) == [(15, b'VOLUME')]
    if flush:
        q2.fw.fn('ringnav_clean_end', None)()
    else:
        q2.loop(ms=1)
    assert q2.flash.get('PLAYSET', 'VOLUME') == '15'
    q2.loop(ms=VOLUME_SAVE_MS)
    assert saves(q2) == [(15, b'VOLUME')] * 2


def test_switching_outputs_uses_the_pending_levels_while_saves_fail(q2):
    q2.var('g_maxvolume').value = 100
    set_volume(q2, 70)
    q2.loop(ms=VOLUME_SAVE_MS)
    assert q2.flash.get('PLAYSET', 'VOLUME') == '70'
    q2.fw.mock('stock_write_config_trampoline', lambda *_: -1)
    set_volume(q2, 15)
    bt_device(q2.fw, '00:11:22:33:44:55')
    output(q2, 1)
    assert q2.var('g_volume').value == 15  # a new headset takes the quieter wired level
    set_volume(q2, 9)
    output(q2, 0)
    assert q2.var('g_volume').value == 15 and q2.fw.calls('device_set_volume')[-1][1][0] == 15
    output(q2, 1)
    assert q2.var('g_volume').value == 9
    q2.var('g_maxvolume').value = 12
    output(q2, 0)
    assert q2.var('g_volume').value == 12
    q2.fw.mock('stock_write_config_trampoline', lambda v, s, k, *_: q2.put(s, k, b'%d' % v))
    q2.loop(ms=VOLUME_SAVE_MS)
    assert q2.flash.get('PLAYSET', 'VOLUME') == '15' and q2.flash.get('Q2POD', 'BTV001122334455') == '9'


def test_failed_volume_saves_follow_their_devices_and_keep_only_the_latest_level(q2):
    q2.fw.mock('stock_write_config_trampoline', lambda *_: -1)
    set_volume(q2, 15)
    q2.way = 1
    for device, level in [('00:11:22:33:44:55', 30), ('AA:BB:CC:DD:EE:FF', 40), ('00:11:22:33:44:55', 20)]:
        bt_device(q2.fw, device)
        q2.fw.fn('bt_volume_device', None)()
        set_volume(q2, level)
    writes = []
    q2.fw.mock('stock_write_config_trampoline', lambda v, s, k, *_: writes.append((v, C.string_at(s), C.string_at(k))) or 0)
    q2.loop(ms=VOLUME_SAVE_MS)
    assert sorted(writes) == [(15, b'PLAYSET', b'VOLUME'), (20, b'Q2POD', b'BTV001122334455'),
                              (40, b'Q2POD', b'BTVAABBCCDDEEFF')]


def test_wired_two_headsets_and_airplay_keep_their_levels_until_flash_recovers(q2):
    from test_airplay import CAST_OFF, CAST_ON, Tap  # imports this file through test_language

    fw = q2.fw
    tap = Tap(fw)
    fw.mock('mclGetOutputWay', lambda *_: q2.way)  # the output way follows the switches (q2.way), not Tap's
    wired, first, second, speaker = (b'PLAYSET', b'VOLUME'), (b'Q2POD', A_KEY), (b'Q2POD', B_KEY), (b'Q2POD', b'AIRVOL')
    old = {wired: b'55', first: b'18', second: b'26', speaker: b'33'}
    q2.flash.ini.update(old)
    fw.mock('stock_write_config_trampoline', lambda *_: -1)

    set_volume(q2, 12)
    bt_device(fw, A_MAC)
    output(q2, 1)
    set_volume(q2, 75)
    bt_device(fw, B_MAC)  # the second headset takes over without going back to wired
    fw.fn('bt_device_poll', None)()
    assert tap.volume.value == 26
    set_volume(q2, 28)
    tap.shown(state=CAST_ON, spk=20)
    assert tap.volume.value == 20
    set_volume(q2, 49)
    tap.shown(state=CAST_OFF)
    assert tap.volume.value == 28

    output(q2, 0)
    assert tap.volume.value == 12 and tap.set()[-1] == (12, 1)  # the oldest pending level, still 55 on flash
    tap.limit.value = 40
    bt_device(fw, A_MAC)
    output(q2, 1)
    assert tap.volume.value == 40 and tap.set()[-1] == (40, 1)
    output(q2, 0)  # disconnect without turning the wheel, so the headset should keep its pending 75
    assert {key: q2.flash.ini[key] for key in old} == old

    fw.mock('stock_write_config_trampoline', lambda v, s, k, *_: q2.put(s, k, b'%d' % v))
    tap.settle()
    assert {key: q2.flash.ini[key] for key in old} == {wired: b'12', first: b'75', second: b'28', speaker: b'49'}


def test_a_volume_set_just_before_standby_or_a_power_off_is_saved_first(q2):
    set_volume(q2, 42)
    suspend, seen = q2.suspend, []
    q2.fw.mock('stock_standby_trampoline', lambda *_: seen.append(q2.flash.get('PLAYSET', 'VOLUME')) or suspend())
    standby(q2, 60)
    assert seen == ['42']  # on the flash before the suspend
    set_volume(q2, 43)
    q2.fw.fn('ringnav_savequeue', C.c_int)()  # the power-off page's into_poweroff saves, hooked
    assert q2.flash.get('PLAYSET', 'VOLUME') == '43'
    set_volume(q2, 44)  # under the update's dialog, whose open was a clean end already
    q2.fw.fn('ringnav_clean_end', None)()  # its reboot's
    assert q2.flash.get('PLAYSET', 'VOLUME') == '44'


def test_an_unreadable_config_keeps_the_quieter_level_through_an_output_switch(q2):
    q2.var('g_maxvolume').value = 100
    set_volume(q2, 70)
    q2.loop(ms=VOLUME_SAVE_MS)
    assert q2.flash.get('PLAYSET', 'VOLUME') == '70'

    def unavailable(path, *_):
        if C.string_at(path) != b'/mnt/data/config.ini':
            return 0
        q2.disk.errno()[0] = 5  # EIO, not the missing file after Reset Settings
        return -1

    q2.fw.mock('fw_access', unavailable)
    set_volume(q2, 15)
    q2.loop(ms=VOLUME_SAVE_MS)
    bt_device(q2.fw, A_MAC)
    output(q2, 1)
    set_volume(q2, 9)
    output(q2, 0)
    assert [a[0] for _, a in q2.fw.calls('device_set_volume')] == [15, 15]
    assert q2.flash.get('PLAYSET', 'VOLUME') == '70'

    q2.fw.mock('fw_access', lambda *_: 0)
    q2.loop(ms=VOLUME_SAVE_MS - 1)
    assert saves(q2) == [(70, b'VOLUME')]
    q2.loop(ms=1)
    assert q2.flash.get('PLAYSET', 'VOLUME') == '15'
    assert q2.flash.ini[b'Q2POD', A_KEY] == b'9'
    q2.loop(ms=VOLUME_SAVE_MS)
    assert sorted(saves(q2)) == [(9, A_KEY), (15, b'VOLUME'), (70, b'VOLUME')]


def test_a_volume_still_to_save_after_reset_settings_removed_config_ini_is_dropped(q2):
    set_volume(q2, 42)
    # Reset Settings Only: stock's init_usersetting removed config.ini, then device_reboot
    q2.disk.errno()[0] = 2
    q2.fw.mock('fw_access', lambda path, *_: -(C.string_at(path) == b'/mnt/data/config.ini'))
    q2.fw.fn('ringnav_clean_end', None)()  # the reboot's, hooked
    q2.fw.mock('fw_access', lambda *_: 0)
    q2.fw.fn('volume_save_flush', None)()
    assert saves(q2) == []  # a config.ini of the volume alone would start every other setting at its default


def test_another_setting_is_saved_at_once_and_leaves_a_held_volume_to_settle(q2):
    set_volume(q2, 42)
    q2.fw.fn('write_int_config', C.c_long, C.c_long, C.c_char_p, C.c_char_p)(1, b'SYSSET', b'KEYTONE')
    assert q2.flash.get('SYSSET', 'KEYTONE') == '1' and saves(q2) == [(1, b'KEYTONE')]
    q2.loop(ms=VOLUME_SAVE_MS)
    assert saves(q2) == [(1, b'KEYTONE'), (42, b'VOLUME')]


def test_a_volume_saved_under_another_key_writes_the_held_one_first(q2):
    set_volume(q2, 42)
    q2.way = 1  # Bluetooth, the output's hook not passed
    set_volume(q2, 55)
    assert saves(q2) == [(42, b'VOLUME')]
    q2.loop(ms=VOLUME_SAVE_MS)
    assert saves(q2) == [(42, b'VOLUME'), (55, b'BT_VOLUME')]


class Headset:
    """A Bluetooth headset with its own absolute volume (0-127), and stock's device_set_volume as far as it reaches
    it: both channels at the volume (Balance centred) to mclSetBtVol, hooked (ringnav_btvol)."""
    def __init__(self, q2, level):
        self.level, self.gain = level, []
        btvol = q2.fw.fn('ringnav_btvol', C.c_int, C.c_int, C.c_int)
        q2.fw.mock('btctl_transport_get_volume', lambda *_: self.level)
        q2.fw.mock('btctl_transport_set_volume', lambda v, *_: setattr(self, 'level', v) or 0)
        q2.fw.mock('device_set_volume', lambda v, *_: btvol(v, v) if q2.way == 1 else 0)
        q2.fw.mock('stock_btvol_trampoline', lambda left, right, *_: self.gain.append((left, right)) or 0)


def nearest(x):
    """The nearest whole step to x, a half up: a volume carried between the Q2's 101 steps and the headset's 128."""
    return int(x + 0.5)


@pytest.fixture
def response_level():
    """Stock's responseSetVolume level, a byte at a fixed address the poll writes: put back after."""
    saved = C.c_byte.from_address(0xa527f5).value
    yield
    C.c_byte.from_address(0xa527f5).value = saved


def test_control_device_volume_hands_the_volume_to_the_headset_and_follows_its_keys(q2, response_level):
    q2.var('g_bluetoothflag').value = q2.var('bt_linkstatus').value = q2.var('g_backlight_status').value = 1
    q2.fw.var('fw_ctx_bt_showcoding', C.c_int).value = 1  # A2DP streams: stock shows its codec
    q2.var('g_maxvolume').value = 100
    q2.way = 1
    set_volume(q2, 55)
    headset = Headset(q2, 64)
    q2.loop()
    q2.loop(ms=500)
    assert headset.level == 64 and q2.var('g_volume').value == 55  # Off: each keeps its own
    q2.build('ringnav_btrows', 'bluetooth_page', 'scroll_view_bluetooth',  # System settings → Wireless → Bluetooth
             *((f'stock_{i}', 'list_item', 'scroll_view_bluetooth') for i in range(5)))
    q2.screen.click('Bluetooth Options')
    q2.screen.click('Control Device Volume')
    assert q2.screen.switch('Control Device Volume') == 'switch_on' and q2.flash.get('Q2POD', 'BTVOLLINK') == '1'
    # the Q2's level sent, as the headset's nearest step, and the Q2's own gain full
    assert headset.level == nearest(55 * 127 / 100) and headset.gain[-1] == (100, 100)
    headset.level = 100  # its own keys: 100/127 of its range, 79 of the Q2's 100
    q2.loop(ms=500)
    assert q2.var('g_volume').value == nearest(100 * 100 / 127) == 79
    q2.loop(ms=VOLUME_SAVE_MS)
    assert q2.flash.get('PLAYSET', 'BT_VOLUME') == '79'
    q2.var('g_maxvolume').value = 60
    headset.level = 127
    q2.loop(ms=500)
    # the volume limit holds, the headset pulled back to it
    assert q2.var('g_volume').value == 60 and headset.level == nearest(60 * 127 / 100)
    q2.loop(ms=500)
    assert q2.var('g_volume').value == 60 and headset.level == nearest(60 * 127 / 100)
