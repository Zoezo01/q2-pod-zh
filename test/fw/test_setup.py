"""Setup (patch/setup.c, docs/internals.md#setup): the first-run screens over Home, opened once per arrival. A Q2 with a
config.ini and no SETUP key opens it on the first UI pass with Home on top and the screen lit. Its rows write their keys,
Auto-standby is off after it, Auto-shutdown's row agrees with the Standby page, the Wi-Fi row follows the link, a
language restarts into it and Setup goes on, a theme pick goes on to Tips (through a restart too), Tips' Centre ends it,
and Return goes back a screen. About's Tips row shows the tips alone, and Return closes them."""
import ctypes as C
import struct

import pytest

import faults
import host
from conftest import O, dir_readdir, fnv1a, in_fork
from test_e2e_system import EVT_CLICK, KEY_RETURN, Flash, Q2, appearance, boot, controls, dark, lit
from test_netupdate import JOB_LANG, SH_CARD, SH_OK, Sh, Sw, apps

EVT_KEY_UP, EVT_DESTROY, EVENT_KEY = O['EVT_KEY_UP'], O['EVT_DESTROY'], O['EVENT_KEY']
EVT_WINDOW_FOREGROUND = O['EVT_WINDOW_FOREGROUND']
CONFIG, CONFIRM, TOAST = '/mnt/data/config.ini', 'dialog/confirminfo_dialog', 'dialog/msginfo_dialog'
THEMES = [t['name'] for t in host.tools_theme.builtins()]  # by index: IPOD THEME
SCREENS = ['Wi-Fi', 'Language', 'Playback', 'System', 'Power', 'Theme']
ON = {'Language': 'English', 'Theme': 'Minimal'}  # the row that goes on where it isn't Continue: the language and theme in use
NOTE = 'Wi-Fi is needed to download more languages'
NOTE2 = 'Select Wi-Fi, join a network, then push Return'
FROM_STOCK = {'SYSSET_STANDBYMODE': '1'}  # stock's config.ini: Auto-standby on
FROM_1X = {'Q2POD_RESUME': '1', 'Q2POD_CHARGELIMIT': '1', 'PLAYSET_ARTISTTYPE': '1'}
# The Tips screen's rows in order, each caption over its line (setup.c tips)
TIPS = [('Hold Play/Pause', 'Options for a song, album or playlist.'),
        ('Hold Return', 'Opens Now Playing. Hold it again to go back.'),
        ('Controls → Shortcut Gesture', 'Set a shortcut for Centre + Return.'),
        ('Press and release Centre + Return', 'Runs your shortcut. Off by default.'),
        ('Hold the heart', 'On Now Playing: rate the song, 0 to 5 hearts.'),
        ('Highlight Library on Home', 'Hold Play/Pause to open Update Library.'),
        ('Shortcut or Pinned App on Home', 'Highlight it and hold Play/Pause to change it.'),
        ('Library → Search', 'Open with Centre to type with the wheel.'),
        ('Swipe down from the top', 'Quick Settings. Hold Play/Pause there: volume.'),
        ('Push Centre two times', 'Screen off. On Now Playing, push one time.'),
        ('Controls → Volume Guard', 'Turn on: a brush in a pocket keeps the volume.'),
        ('Tap the lock in Quick Settings', 'Screen off: lock the buttons, volume or both.'),
        ('Controls → Wake: Double Press', 'A bump in a pocket leaves the screen off.'),
        ('Hold Next or Previous', 'Screen off: move forward or back in the song.')]
TIPS_ROWS = ['Tips'] + [text for tip in TIPS for text in tip]
# Setup's Tips screen: its line above the rows says where they are kept (none when About's Tips row opens them alone)
SETUP_TIPS = TIPS_ROWS + ['Tips are also in System settings → About']


# Stock's en_US table for the keys Setup shows: its locale_info_tr answers the key itself for any other key, and for
# no locale.
STOCK_WORDS = {'system_powermanager': 'Power', 'standbyoff_saver': 'Auto-shutdown', 'standbyoff_1min': '1min',
               'standbyoff_3min': '3min', 'standbyoff_5min': '5min', 'standbyoff_10min': '10min',
               'wifiset_wifi': 'Wi-Fi', 'system_language': 'Language'}
LOCALE = 0x5a5a0  # stock's locale, as its pages' tr_text hand it to locale_info_tr


def keyless(**ini):
    """A flash with no Setup key: a Q2 that has not run Setup."""
    flash = Flash(**ini)
    flash.ini.pop((b'Q2POD', b'SETUP'))
    return flash


class Page(Q2):
    """test_e2e_system's Q2 with what Setup builds: windows, lists, a window's close and key-up, and its rows."""
    def wire(self, fw):
        super().wire(fw)
        self.setup_reads = 0
        read = self.read_config

        def count(path, section, key, out, default, *_):
            self.setup_reads += C.string_at(key) == b'SETUP'
            return read(path, section, key, out, default)
        fw.mock('toolsReadConfig', count)
        # config.ini exists when the test has put it on the flash; every other path answers as the base harness does
        fw.mock('fw_access', lambda path, *_: -1 if C.string_at(path).decode() == CONFIG and CONFIG not in self.flash.files else 0)
        fw.mock('reset_poweroptions_timer', lambda *_: 0)
        fw.mock('window_create', lambda *_: self.window())
        fw.mock('list_view_create', lambda p, x, y, w, h, *_: self.screen.new(p, 'list_view', x, y, w, h))
        fw.mock('scroll_view_create', lambda p, x, y, w, h, *_: self.screen.new(p, 'scroll_view', x, y, w, h))
        fw.mock('window_close', lambda w, *_: self.shut(w))
        fw.mock('widget_set_name', lambda w, name, *_: self.name(w, C.string_at(name).decode()))
        words = {k.encode(): C.create_string_buffer(v.encode()) for k, v in STOCK_WORDS.items()}
        fw.mock('stock_locale_tr_trampoline', lambda info, key, *_:
                C.addressof(words[C.string_at(key)]) if info and C.string_at(key) in words else key)
        # stock's Home, built before Setup opens, translates its assets' tr_text with its locale
        fw.fn('ringnav_locale_tr', C.c_void_p, C.c_void_p, C.c_char_p)(LOCALE, b'home')

    def timer_add(self, fn, ctx, ms, *_):
        """AWTK's: a new id each time, never one an ended timer had, which Setup's next step and the App Store's wait
        both stop and arm by."""
        self.ids = getattr(self, 'ids', 0) + 1
        self.timers[self.ids] = (fn, ctx)
        return self.ids

    def name(self, w, name):
        self.screen.names[w] = name
        self.screen.props.setdefault(w, {})['name'] = name

    def window(self):
        win = self.screen.new(self.screen.wm, 'window', 0, 0, 375, 320)
        self.screen.top = win
        self.screen.stack.append(win)
        return win

    def shut(self, w):
        """A window closes: its destroy handler runs, and the one under it is on top."""
        for hw, evt, fn, ctx in list(self.screen.handlers):
            if hw == w and evt == EVT_DESTROY:
                C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, 0)
        if w in self.screen.stack:
            self.screen.stack.remove(w)
        self.screen.top = self.screen.stack[-1] if self.screen.stack else 0
        return 0

    def top(self):
        return self.screen.props.get(self.screen.top, {}).get('name')

    def home(self):
        return self.screen.window('home_page')

    def key_up(self, key):
        """A key on the top window: its key-up handler, as AWTK calls it."""
        event = C.create_string_buffer(0x40)
        C.c_int.from_address(C.addressof(event) + EVENT_KEY).value = key
        for w, evt, fn, ctx in list(self.screen.handlers):
            if w == self.screen.top and evt == EVT_KEY_UP:
                return C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, C.addressof(event))
        raise AssertionError('no key-up handler on the top window')

    def tap(self, caption):
        """Centre on the row whose caption is exactly caption."""
        button = self.screen.button(caption, exact=True)
        (fn, ctx), = [(fn, ctx) for w, evt, fn, ctx in self.screen.handlers if w == button and evt == EVT_CLICK]
        return C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, 0)

    def tapped(self, caption):
        """tap, then the timers it set."""
        self.tap(caption)
        self.run_timers()

    def rows(self):
        return self.screen.rows()

    def row(self, starts):
        found = [text for text in self.rows() if text.startswith(starts)]
        assert len(found) == 1, f'{starts!r} in {self.rows()}'
        return found[0]

    def click(self, starts):
        """Centre on the row whose text starts with starts."""
        self.screen.click(starts)

    def selected(self):
        """The row ringnav_select set on the top window's list."""
        for w in self.screen.subtree(self.screen.top):
            if '_ringnav_index' in self.screen.props.get(w, {}):
                return self.screen.props[w]['_ringnav_index']
        raise AssertionError('no selected row on the top window')


def arrive(fw, library, tmp_path, flash):
    """A Q2 with home on top and the screen lit: the first UI pass of a start."""
    q = Page(fw, library, tmp_path, flash)
    q.flash.files[CONFIG] = b''
    q.home()
    lit(q)
    return q


def reach(q, screen):
    """From Setup's Welcome screen to screen's: Get Started, then Continue (Language's English, Theme's Minimal) on each
    screen before it."""
    q.tap('Get Started')
    q.run_timers()
    order = SCREENS + ['Tips']
    for title in order[:order.index(screen)]:
        assert title in q.rows()
        q.tap(ON.get(title, 'Continue'))
        q.run_timers()


@pytest.fixture
def q2(fw, library, tmp_path):
    """A Q2 at home with config.ini and no Setup key, not yet lit: each test brings it to the first pass itself."""
    q = Page(fw, library, tmp_path, keyless())
    q.flash.files[CONFIG] = b''
    q.home()
    yield q
    q.shut(q.screen.top)


@pytest.mark.parametrize('ini', [{}, FROM_STOCK, FROM_1X], ids=['new', 'stock', '1.x'])
def test_each_arrival_opens_setup_once_and_no_later_start_opens_it_again(fw, library, tmp_path, ini):
    q = arrive(fw, library, tmp_path, keyless(**ini))
    assert q.top() == 'setup_page' and q.flash.get('Q2POD', 'SETUP') == '0'
    assert len(q.fw.calls('window_create')) == 1
    q.key_up(KEY_RETURN)  # on the first screen, Return leaves
    q.run_timers()
    assert q.top() == 'home_page'
    q.power_on()
    q.home()
    lit(q)
    q.loop()
    assert q.top() == 'home_page' and q.fw.calls('window_create') == []


def test_a_reset_brings_setup_back(fw, library, tmp_path):
    q = arrive(fw, library, tmp_path, keyless())
    q.key_up(KEY_RETURN)
    q.run_timers()
    q.flash.ini.clear()  # Reset Settings: config.ini is copied back with the defaults, and no key
    q.power_on()
    q.flash.files[CONFIG] = b''
    q.home()
    lit(q)
    assert q.top() == 'setup_page'


def test_no_config_ini_opens_nothing_and_writes_nothing(fw, library, tmp_path):
    q = Page(fw, library, tmp_path, keyless())
    q.home()
    q.var('g_standbyflag').value = 1
    lit(q)
    assert q.top() == 'home_page' and q.flash.get('Q2POD', 'SETUP') is None
    assert q.flash.get('SYSSET', 'STANDBYMODE') is None and q.var('g_standbyflag').value == 1


def test_setup_waits_while_another_page_is_on_top(fw, library, tmp_path):
    q = Page(fw, library, tmp_path, keyless())
    q.flash.files[CONFIG] = b''
    q.home()
    dialog = q.screen.window(CONFIRM)
    lit(q)
    assert q.top() == CONFIRM and q.flash.get('Q2POD', 'SETUP') is None
    q.shut(dialog)
    lit(q)
    assert q.top() == 'setup_page'


def test_setup_waits_for_a_lit_screen(q2):
    dark(q2)
    assert q2.top() == 'home_page' and q2.flash.get('Q2POD', 'SETUP') is None
    lit(q2)
    assert q2.top() == 'setup_page'


def test_the_key_is_read_once_per_start(fw, library, tmp_path):
    q = arrive(fw, library, tmp_path, Flash())  # a Q2 that has run Setup: the key is '0', so nothing opens
    for _ in range(3):
        q.loop()
    assert q.top() == 'home_page' and q.setup_reads == 1


@pytest.mark.parametrize('saved, title', [(None, 'Welcome to Q2 Pod'), (b'3', 'Playback')])
def test_a_failed_setup_window_keeps_the_screen_for_the_next_start(q2, saved, title):
    if saved:
        q2.flash.ini[b'Q2POD', b'SETUP'] = saved
    q2.var('g_standbyflag').value = 1
    q2.fw.mock('window_create', lambda *_: 0)
    lit(q2)
    q2.loop()
    assert q2.top() == 'home_page' and len(q2.fw.calls('window_create')) == 1
    assert q2.flash.ini.get((b'Q2POD', b'SETUP')) == saved
    assert q2.flash.get('SYSSET', 'STANDBYMODE') is None and q2.var('g_standbyflag').value == 1
    q2.power_on()
    q2.home()
    lit(q2)
    assert title in q2.rows() and q2.flash.get('Q2POD', 'SETUP') == '0'


@pytest.mark.parametrize('key', [b'SETUP', b'STANDBYMODE'])
def test_a_refused_first_run_write_leaves_auto_standby_alone(q2, key):
    q2.var('g_standbyflag').value = 1
    q2.flash.ini[b'SYSSET', b'STANDBYMODE'] = b'1'
    said = toasts(q2)

    def write(value, group, name, *_):
        return 1 if C.string_at(name) == key else q2.put(group, name, b'%d' % value)

    q2.fw.mock('stock_write_config_trampoline', write)
    lit(q2)
    assert said == ['Could not save setting']
    assert q2.top() == ('home_page' if key == b'SETUP' else 'setup_page')
    assert q2.flash.get('SYSSET', 'STANDBYMODE') == '1' and q2.var('g_standbyflag').value == 1


def test_auto_standby_is_off_after_setup_whatever_it_was(q2):
    q2.var('g_standbyflag').value = 1
    q2.flash.ini[(b'SYSSET', b'STANDBYMODE')] = b'1'
    lit(q2)
    assert q2.top() == 'setup_page'
    assert q2.var('g_standbyflag').value == 0
    assert q2.flash.get('SYSSET', 'STANDBYMODE') == '0'


@pytest.mark.parametrize('mode,text', [(0, 'Off'), (4, '10min'), (6, '20min')])
def test_first_setup_keeps_the_auto_shutdown_setting(q2, mode, text):
    q2.var('g_savepower_mode').value = mode
    q2.flash.ini[b'SYSSET', b'SAVEPOWERMODE'] = b'%d' % mode
    lit(q2)
    reach(q2, 'Power')
    assert q2.row('Auto-shutdown') == f'Auto-shutdown: {text}'
    assert q2.flash.get('SYSSET', 'SAVEPOWERMODE') == str(mode)


def test_stocks_guide_is_off_when_home_is_built(q2):
    guide = q2.var('g_guideflag')
    seen = []
    q2.fw.mock('stock_home_trampoline', lambda *_: seen.append(guide.value) or 0)
    guide.value = 1
    win = q2.screen.window('home_page')
    q2.fw.fn('coverflow_home', C.c_int, C.c_void_p, C.c_void_p)(win, 0)
    assert seen == [0] and guide.value == 0


def test_welcome_opens_with_get_started_and_return_goes_back_a_screen(q2):
    lit(q2)
    assert q2.top() == 'setup_page' and q2.selected() == 0
    assert 'Get Started' in q2.rows()
    reach(q2, 'Playback')
    assert 'Continue' in q2.rows() and q2.selected() == 3  # Playback's Continue, the last row
    for title in ('Language', 'Wi-Fi', 'Get Started'):
        q2.key_up(KEY_RETURN)
        q2.run_timers()
        assert title in q2.rows()
    q2.key_up(KEY_RETURN)
    q2.run_timers()
    assert q2.top() == 'home_page' and q2.flash.get('Q2POD', 'SETUP') == '0'


def test_skip_ends_setup_for_good(q2):
    lit(q2)
    q2.tapped('Skip')
    assert q2.top() == 'home_page' and q2.flash.get('Q2POD', 'SETUP') == '0'


THEME_LINES = ['Pill-shaped bars and rounded tiles', 'Full-width bars in the accent colour',
               'The iPod look: a glossy bar, smaller rows', 'Classic with flat Quick Settings and prompts']
# Each screen's rows in order (None: a Settings row, its label Settings' own), and the row its wheel is on
LISTS: dict[str, tuple[list[str | None], int]] = {
    'Welcome to Q2 Pod': (['Get Started', 'Skip'], 0), 'Wi-Fi': (['Wi-Fi: Off', 'Continue'], 1),
    'Language': (['English', 'More Languages…'], 0), 'Playback': ([None, None, None, 'Continue'], 3),
    'System': ([None, None, 'Continue'], 2), 'Power': (['Auto-shutdown: Off', None, None, 'Continue'], 3),
    'Theme': ([None, None, None, None], 0), 'Tips': ([tip for tip, _ in TIPS], 0)}


def listed(q):
    """The top window's list as page_list and its rows lay it out: the list's item height, the height its rows scroll
    over, the rows its wheel counts, and each row's labels' texts with its box."""
    s = q.screen
    (rows,) = [w for w in s.subtree(s.top) if s.types[w] == 'list_view']
    (view,) = s.kids[rows]
    items = [([s.texts.get(label) for label in s.kids[item]], s.at(item)) for item in s.kids[view]]
    return s.props[rows]['item_height'], s.props[view]['virtual_h'], s.props[view]['_ringnav_count'], items


@pytest.mark.parametrize('title', LISTS)
def test_each_screen_is_its_rows_one_under_another_with_the_wheel_on_its_row(q2, title):
    on_card(q2)  # More Languages…
    q2.fw.mock('get_wifisignal', lambda *_: -1)
    lit(q2)
    if title != 'Welcome to Q2 Pod':
        reach(q2, title)
    captions, on = LISTS[title]
    item, virtual, count, rows = listed(q2)
    h = rows[0][1][3]
    assert q2.rows()[0] == title and q2.selected() == on and (item, virtual, count) == (h, len(rows) * h, len(rows))
    assert [box for _, box in rows] == [(0, i * h, 375, h) for i in range(len(captions))]
    assert all(want in (None, texts[0]) for want, (texts, _) in zip(captions, rows))
    if title == 'Theme':
        assert [texts[1] for texts, _ in rows] == THEME_LINES and rows[on][0][0] == 'Minimal'
    if title == 'Tips':
        assert [texts[1] for texts, _ in rows] == [line for _, line in TIPS]


def test_the_wifi_screen_s_notes_are_two_grey_16_px_lines_the_rows_full_width_under_them(q2):
    wifi_screen(q2, [-1])
    s = q2.screen
    (rows,) = [w for w in s.subtree(s.top) if s.types[w] == 'list_view']
    notes = [w for text in (NOTE, NOTE2) for w, said in s.labels(s.top) if said == text]
    y = s.at(rows)[1] - 48  # where the rows were: under the title
    assert [s.at(w) for w in notes] == [(20, y, 335, 24), (20, y + 24, 335, 24)] and s.at(rows)[::2] == (0, 375)
    for w in notes:
        assert s.props[w].get('style:normal:text_color') == C.c_int(0xffaaaaaa).value
        assert s.props[w].get('style:normal:font_size') == 16


@pytest.mark.parametrize('starts,section,key', [('Album View', 'PLAYSET', 'ALBUMTYPE'),
                                                ('Artists', 'PLAYSET', 'ARTISTTYPE'),
                                                ('Enlarged Album Art', 'PLAYSET', 'COVERMODE')])
def test_a_playback_row_writes_its_key(q2, starts, section, key):
    lit(q2)
    reach(q2, 'Playback')
    assert q2.flash.get(section, key) is None
    q2.click(starts)
    assert q2.flash.get(section, key) is not None


@pytest.mark.parametrize('starts,section,key', [('24-Hour', 'SYSSET', 'TIME24H'), ('Key Tone', 'SYSSET', 'KEYTONE')])
def test_a_system_row_writes_its_key(q2, starts, section, key):
    lit(q2)
    reach(q2, 'System')
    assert q2.flash.get(section, key) is None
    q2.click(starts)
    assert q2.flash.get(section, key) is not None


@pytest.mark.parametrize('starts,key', [('Charge Limit', 'CHARGELIMIT'), ('Smart Wi-Fi', 'SMARTWIFI')])
def test_a_power_row_writes_its_key(q2, starts, key):
    lit(q2)
    reach(q2, 'Power')
    assert q2.flash.get('Q2POD', key) is None
    q2.click(starts)
    assert q2.flash.get('Q2POD', key) is not None


@pytest.mark.parametrize('screen,starts,section,key', [
    ('System', 'Key Tone', 'SYSSET', 'KEYTONE'), ('Power', 'Charge Limit', 'Q2POD', 'CHARGELIMIT')])
def test_refusing_a_setting_then_retrying_saves_the_original_choice(q2, screen, starts, section, key):
    lit(q2)
    reach(q2, screen)
    said = toasts(q2)
    before = q2.row(starts), q2.screen.switch(starts)
    writes = []

    def write(value, group, name, *_):
        writes.append(value)
        return 1 if len(writes) == 1 else q2.put(group, name, b'%d' % value)

    q2.fw.mock('stock_write_config_trampoline', write)
    q2.click(starts)
    assert said == ['Could not save setting'] and q2.flash.get(section, key) is None
    assert (q2.row(starts), q2.screen.switch(starts)) == before
    q2.click(starts)
    assert len(writes) == 2 and writes[0] == writes[1]
    assert q2.flash.get(section, key) == str(writes[0]) and len(said) == 1
    assert (q2.row(starts), q2.screen.switch(starts)) != before


def closed_to_home(q, page):
    """page (System settings → Controls, or Appearance) opened and closed again before the first lit pass:
    the harness runs no destroy handlers, so its labels stay set, as a Q2's did before a closed page let them go.
    Returns its window."""
    page(q)
    win = q.screen.top
    while q.top() != 'home_page':
        q.screen.back()
    return win


def test_key_tone_on_setup_does_not_touch_controls_row(q2):
    """Controls' Click With Headphones row is shown or hidden by Key Tone only on Controls itself (settings.c pod_click)."""
    closed_to_home(q2, controls)
    lit(q2)
    reach(q2, 'System')
    shown = len(q2.fw.calls('widget_set_visible'))
    q2.click('Key Tone')
    assert q2.flash.get('SYSSET', 'KEYTONE') is not None
    assert len(q2.fw.calls('widget_set_visible')) == shown


def test_a_refused_auto_shutdown_change_keeps_the_row_and_countdown(q2):
    lit(q2)
    reach(q2, 'Power')
    said = toasts(q2)
    q2.fw.mock('stock_write_config_trampoline', lambda *_: 1)
    q2.click('Auto-shutdown')
    assert said == ['Could not save setting'] and q2.row('Auto-shutdown') == 'Auto-shutdown: Off'
    assert q2.var('g_savepower_mode').value == 0 and q2.flash.get('SYSSET', 'SAVEPOWERMODE') is None


def test_auto_shutdown_cycles_off_then_10min_30min_1h_and_the_standby_page_names_each_time(q2):
    keys = [b'standbyoff_deep', b'standbyoff_saver', b'standbyoff_1min', b'standbyoff_3min', b'standbyoff_5min',
            b'standbyoff_10min']
    stock = C.create_string_buffer(b''.join(key.ljust(64, b'\0') for key in keys), 6 * 64)
    standby = q2.fw.fn('ringnav_standby_label', None, C.c_void_p, C.c_int, C.c_void_p)
    lit(q2)
    reach(q2, 'Power')
    assert q2.row('Auto-shutdown') == 'Auto-shutdown: Off'
    # mode, the Standby row, the Standby page's label (stock's key for row 5, the English for the new times), the Setup text
    for mode, row, label, text in [(4, 5, b'standbyoff_10min', '10min'), (8, 9, b'30min', '30min'),
                                   (10, 11, b'1h', '1h'), (0, None, None, 'Off')]:
        before = len(q2.fw.calls('reset_poweroptions_timer'))
        q2.click('Auto-shutdown')
        assert q2.row('Auto-shutdown') == f'Auto-shutdown: {text}'
        assert q2.flash.get('SYSSET', 'SAVEPOWERMODE') == str(mode)
        assert len(q2.fw.calls('reset_poweroptions_timer')) == before + 1
        if row:
            out = C.create_string_buffer(64)
            standby(C.addressof(out), row, C.addressof(stock))
            assert out.value == label


@pytest.mark.parametrize('mode,text', [(2, '3min'), (6, '20min')])  # stock's key, and one of the new times
def test_a_time_not_on_the_list_is_shown_as_it_is_and_the_next_press_goes_to_off(fw, library, tmp_path, mode, text):
    q = Page(fw, library, tmp_path, keyless())
    q.flash.files[CONFIG] = b''
    q.home()
    q.var('g_savepower_mode').value = mode  # set on the Standby page
    lit(q)
    reach(q, 'Power')
    assert q.row('Auto-shutdown') == f'Auto-shutdown: {text}'
    q.click('Auto-shutdown')
    assert q.row('Auto-shutdown') == 'Auto-shutdown: Off' and q.flash.get('SYSSET', 'SAVEPOWERMODE') == '0'


def test_off_to_on_asks_while_charge_limit_is_on(fw, library, tmp_path):
    q = arrive(fw, library, tmp_path, keyless(Q2POD_CHARGELIMIT='1'))
    reach(q, 'Power')
    q.confirm = 0  # Cancel
    q.click('Auto-shutdown')
    assert q.dialogs == [CONFIRM] and q.row('Auto-shutdown') == 'Auto-shutdown: Off'
    assert q.flash.get('SYSSET', 'SAVEPOWERMODE') is None
    q.confirm = 10  # Accept
    q.click('Auto-shutdown')
    assert len(q.dialogs) == 2 and q.row('Auto-shutdown') == 'Auto-shutdown: 10min'
    assert q.flash.get('SYSSET', 'SAVEPOWERMODE') == '4'


def test_a_return_pending_when_the_question_opens_waits_until_it_has_gone(fw, library, tmp_path):
    """Centre's click runs from a timer, so a Return in that pass arms Setup's step after it; the question's loop runs
    that step, which leaves the screen, and the row being clicked, alone until the question has gone."""
    q = arrive(fw, library, tmp_path, keyless(Q2POD_CHARGELIMIT='1'))
    reach(q, 'Power')
    page = q.screen.top
    q.key_up(KEY_RETURN)

    def question(name):
        dialog = q.screen.window(name)
        q.run_timers()  # the question's loop
        assert 'Auto-shutdown: Off' in q.screen.rows(page)
        q.shut(dialog)
        return 10  # Accept
    q.dialog = question
    q.click('Auto-shutdown')
    assert q.row('Auto-shutdown') == 'Auto-shutdown: 10min' and q.flash.get('SYSSET', 'SAVEPOWERMODE') == '4'
    q.run_timers()
    assert 'System' in q.rows()


def test_a_theme_pick_of_the_running_theme_goes_on_to_tips_and_writes_nothing(q2):
    lit(q2)
    reach(q2, 'Theme')
    assert q2.selected() == 0  # Minimal, the running theme
    ini = dict(q2.flash.ini)
    q2.tapped('Minimal')
    assert q2.top() == 'setup_page' and q2.rows() == SETUP_TIPS and q2.flash.ini == ini and q2.dialogs == []


@pytest.mark.parametrize('tip', [0, len(TIPS) - 1])
def test_centre_on_any_tip_ends_setup_on_home_and_writes_nothing(q2, tip):
    lit(q2)
    reach(q2, 'Tips')
    assert q2.rows() == SETUP_TIPS and q2.selected() == 0
    ini = dict(q2.flash.ini)
    q2.tapped(TIPS[tip][0])
    assert q2.top() == 'home_page' and q2.flash.ini == ini and q2.dialogs == []


def test_return_on_tips_goes_back_to_theme(q2):
    lit(q2)
    reach(q2, 'Tips')
    q2.key_up(KEY_RETURN)
    q2.run_timers()
    assert q2.top() == 'setup_page' and 'Theme' in q2.rows() and q2.selected() == 0


def test_about_s_tips_row_opens_the_tips_alone_and_writes_nothing(q2):
    q2.var('g_standbyflag').value = 1
    q2.flash.ini[(b'SYSSET', b'STANDBYMODE')] = b'1'
    ini = dict(q2.flash.ini)
    q2.fw.fn('setup_tips', None)()
    assert q2.top() == 'setup_page' and q2.rows() == TIPS_ROWS and q2.selected() == 0
    assert q2.flash.ini == ini and q2.var('g_standbyflag').value == 1 and q2.dialogs == []
    q2.key_up(KEY_RETURN)  # alone, Return closes it: not Theme, which is the screen before Tips
    q2.run_timers()
    assert q2.top() == 'home_page' and q2.flash.ini == ini
    lit(q2)  # Setup itself after it: its Return goes back a screen again
    q2.tapped('Get Started')
    q2.key_up(KEY_RETURN)
    q2.run_timers()
    assert q2.top() == 'setup_page' and 'Get Started' in q2.rows()


def test_system_settings_tips_row_does_nothing_while_setup_is_open(q2):
    lit(q2)
    before = q2.rows()
    q2.fw.fn('setup_tips', None)()
    assert q2.top() == 'setup_page' and q2.rows() == before and 'Get Started' in before


def test_a_theme_pick_on_the_same_set_applies_live_and_goes_on_to_tips(q2):
    """Live, and Appearance's rows, still set from an earlier visit (no destroy handlers here), are not written:
    Setup's pick has no labels."""
    page = closed_to_home(q2, appearance)
    kept = q2.screen.rows(page)
    assert 'Theme: Minimal' in kept
    lit(q2)
    reach(q2, 'Theme')
    q2.tapped('Modern')
    assert q2.dialogs == [] and q2.flash.get('IPOD', 'THEME') == str(THEMES.index('Modern'))
    assert q2.top() == 'setup_page' and q2.rows() == SETUP_TIPS and not q2.fw.calls('stock_reboot_trampoline')
    assert q2.screen.rows(page) == kept


def test_a_theme_pick_that_restarts_is_refused_and_setup_stays(q2):
    lit(q2)
    reach(q2, 'Theme')
    q2.confirm = 0  # Cancel the Restart to apply? prompt
    q2.tapped('Classic')
    assert q2.dialogs == [CONFIRM] and q2.top() == 'setup_page' and 'Classic' in q2.rows()
    assert q2.flash.get('IPOD', 'THEME') is None and not q2.fw.calls('stock_reboot_trampoline')
    assert q2.flash.get('Q2POD', 'SETUP') == '0'


@pytest.mark.parametrize('choice,key', [('Classic', b'THEME'), ('Classic', b'SETUP'), ('简体中文', b'SETUP')])
def test_a_refused_pick_or_checkpoint_stays_on_its_screen_and_retries(q2, choice, key):
    language = choice == '简体中文'
    if language:
        on_card(q2, zh_CN='简体中文')  # 中文版：只列 zh_CN 表
    lit(q2)
    reach(q2, 'Language' if language else 'Theme')
    q2.confirm = 10
    said, refused = toasts(q2), []

    def write(value, group, name, *_):
        if not refused and C.string_at(name) == key:
            refused.append(value)
            return 1
        return q2.put(group, name, b'%d' % value)

    q2.fw.mock('stock_write_config_trampoline', write)
    q2.tapped(choice)
    assert refused and said == ['Could not save setting'] and choice in q2.rows()
    assert not q2.fw.calls('stock_reboot_trampoline') and q2.flash.get('Q2POD', 'SETUP') == '0'
    assert not q2.flash.get('Q2POD', 'LANG') and '/mnt/data/q2-lang-zh_CN.tsv' not in q2.flash.files
    assert q2.flash.get('IPOD', 'THEME') in (None, str(THEMES.index('Minimal')))
    q2.tap(choice)
    assert len(q2.fw.calls('stock_reboot_trampoline')) == 1
    assert q2.flash.get('Q2POD', 'SETUP') == ('3' if language else '7')
    if language:
        assert q2.flash.get('Q2POD', 'LANG') == 'zh_CN'
    else:
        assert q2.flash.get('IPOD', 'THEME') == str(THEMES.index('Classic'))


def test_a_restart_from_appearance_over_another_setup_screen_leaves_the_key_at_0(q2):
    """Only Theme's screen sends a restart back to Tips: a theme picked in System → Appearance, opened over Playback,
    restarts with the key Setup wrote as it opened."""
    lit(q2)
    reach(q2, 'Playback')
    appearance(q2)
    q2.screen.click('Theme')
    q2.confirm = 10  # Restart
    at_restart = []
    q2.fw.mock('stock_reboot_trampoline', lambda *_: at_restart.append(q2.flash.get('Q2POD', 'SETUP')))
    q2.screen.click('Classic')
    assert q2.flash.get('IPOD', 'THEME') == str(THEMES.index('Classic')) and at_restart == ['0']


def test_a_theme_pick_that_restarts_is_accepted_and_setup_comes_back_at_tips(q2):
    """Tips' number is in the key as the restart begins; the next start opens Setup on Tips and writes 0."""
    lit(q2)
    reach(q2, 'Theme')
    q2.confirm = 10  # Restart
    at_restart = []
    q2.fw.mock('stock_reboot_trampoline', lambda *_: at_restart.append(q2.flash.get('Q2POD', 'SETUP')))
    q2.tap('Classic')
    assert q2.flash.get('IPOD', 'THEME') == str(THEMES.index('Classic')) and at_restart == ['7']
    q2.power_on()
    q2.home()
    lit(q2)
    assert q2.top() == 'setup_page' and q2.rows() == SETUP_TIPS and q2.flash.get('Q2POD', 'SETUP') == '0'
    q2.key_up(KEY_RETURN)
    q2.run_timers()
    assert 'Theme' in q2.rows()


def classic(fw, library, tmp_path, **ini):
    """A Q2 booted into Classic, on its own geometry set, at Home with config.ini and no Setup key, lit: Setup open."""
    q = Page(fw, library, tmp_path, keyless(IPOD_THEME=str(THEMES.index('Classic')), **ini))
    q.flash.files[CONFIG] = b''
    boot(q)
    q.home()
    lit(q)
    return q


@in_fork
def test_a_settings_screen_under_classic_shows_each_rows_value_beside_it(fw, library, tmp_path):
    q = classic(fw, library, tmp_path)
    reach(q, 'Playback')
    assert q.rows() == ['Playback', 'Album View: List', 'Artists: Artist', 'Enlarged Album Art: Off', 'Continue']
    q.click('Enlarged Album Art')
    assert q.row('Enlarged Album Art') == 'Enlarged Album Art: On' and q.flash.get('PLAYSET', 'COVERMODE') == '1'


@in_fork
def test_picking_the_running_classic_with_row_art_off_asks_nothing_and_writes_nothing(fw, library, tmp_path):
    """Row Art Off runs Classic's text set, which a pick of Classic would ask to restart out of (theme_restart)."""
    q = classic(fw, library, tmp_path, IPOD_ROWART='0')
    reach(q, 'Theme')
    assert q.selected() == 2  # Classic, the running theme, in the picker's order
    ini = dict(q.flash.ini)
    q.tap('Classic')
    q.run_timers()
    assert q.dialogs == [] and q.flash.ini == ini and q.top() == 'setup_page' and q.rows() == SETUP_TIPS


def front(q):
    """The top window back in front, as when stock's Wi-Fi page closes over it: its EVT_WINDOW_FOREGROUND handlers."""
    for w, evt, fn, ctx in list(q.screen.handlers):
        if w == q.screen.top and evt == EVT_WINDOW_FOREGROUND:
            C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, 0)


def wifi_screen(q, signal):
    """Lit, Get Started: the Wi-Fi screen, the link as signal[0] says (the status bar's bars, -1 for none)."""
    q.fw.mock('get_wifisignal', lambda *_: signal[0])
    lit(q)
    q.tap('Get Started')
    q.run_timers()


def test_the_wifi_row_opens_stocks_page_and_follows_the_link(q2):
    signal = [-1]
    wifi_screen(q2, signal)
    assert q2.rows() == ['Wi-Fi', 'Wi-Fi: Off', 'Continue', NOTE, NOTE2] and q2.selected() == 1
    (note,) = [w for w, text in q2.screen.labels(q2.screen.top) if text == NOTE]
    (note2,) = [w for w, text in q2.screen.labels(q2.screen.top) if text == NOTE2]
    (rows,) = [w for w in q2.screen.subtree(q2.screen.top) if q2.screen.types[w] == 'list_view']
    assert q2.screen.at(note2)[1] == q2.screen.at(note)[1] + 24  # the second line under the first
    assert q2.screen.at(rows)[1] == q2.screen.at(note)[1] + 48  # the rows under both
    q2.click('Wi-Fi:')
    assert q2.pages[-1] == 'systemset/wifi_page'
    q2.var('g_wififlag').value = q2.var('wifi_connectstatus').value = 1  # switched on there, a network picked
    q2.run_timers()  # a second on
    assert q2.row('Wi-Fi:') == 'Wi-Fi: Connecting…'
    signal[0] = 3
    front(q2)  # Return from stock's page
    assert q2.row('Wi-Fi:') == 'Wi-Fi: Connected'
    signal[0], q2.var('wifi_connectstatus').value = -1, 0  # on, no join under way
    q2.run_timers()
    assert q2.row('Wi-Fi:') == 'Wi-Fi: On'
    q2.var('g_wififlag').value = 0
    q2.fw.var('smart_wifi__sw', Sw).off = 1  # Smart Wi-Fi's radio off is not the user's Off
    q2.run_timers()
    assert q2.row('Wi-Fi:') == 'Wi-Fi: On'


def test_wifi_is_passed_over_either_way_while_connected(q2):
    wifi_screen(q2, [3])
    assert 'Language' in q2.rows() and 'Wi-Fi' not in q2.rows()
    q2.key_up(KEY_RETURN)
    q2.run_timers()
    assert 'Get Started' in q2.rows()


def test_a_label_left_with_its_screen_is_never_written_and_the_second_stops_with_setup(q2):
    wifi_screen(q2, [-1])
    (old,) = [w for w, text in q2.screen.labels(q2.screen.top) if text.startswith('Wi-Fi:')]
    q2.tapped('Continue')
    q2.var('g_wififlag').value = 1
    q2.run_timers()
    assert 'Language' in q2.rows() and q2.screen.texts[old] == 'Wi-Fi: Off'
    tick = C.cast(q2.fw.fn('setup__live_tick', C.c_int, C.c_void_p), C.c_void_p).value
    assert [fn for fn, _ in q2.timers.values()].count(tick) == 1
    q2.shut(q2.screen.top)
    assert tick not in [fn for fn, _ in q2.timers.values()]


def on_card(q, **tables):
    """The card in (/proc/mounts), with a language pack whose tables are code='its name', as language.c reads them:
    its folders' names, which the test can add to."""
    q.flash.files['/proc/mounts'] = b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'
    tree = {'/mnt/mmc': [], '/mnt/mmc/.langs/lang': []}
    q.flash.files['/mnt/mmc/.langs/q2app'] = b'name=Languages\nhidden=1\nlang=1\n'

    def add(**more):
        tree['/mnt/mmc'][:] = ['.langs']
        for code, name in more.items():
            tree['/mnt/mmc/.langs/lang'].append(f'{code}.tsv')
            q.flash.files[f'/mnt/mmc/.langs/lang/{code}.tsv'] = f'# {name}\nSaved\tSaved\tGespeichert\n'.encode()
    if tables:
        add(**tables)

    class Dirs:
        dirs, ents = {}, []

    def opendir(path, *_):
        names = tree.get(C.string_at(path).decode())
        if names is None:
            return 0
        handle = 0x500 + len(Dirs.dirs)
        Dirs.dirs[handle] = list(names)
        return handle
    q.fw.mock('fw_opendir', opendir)
    q.fw.mock('fw_readdir', lambda d, *_: dir_readdir(Dirs, d))
    return add


@pytest.mark.parametrize('card,signal,more', [(1, 3, 1), (0, 3, 0), (1, -1, 1)], ids=['card and link', 'no card', 'no link'])
def test_more_languages_shows_with_a_card_link_or_not(q2, card, signal, more):
    if card:
        on_card(q2)
    wifi_screen(q2, [signal])
    if signal < 0:
        q2.tapped('Continue')
    assert q2.rows() == ['Language', 'English'] + ['More Languages…'] * more and q2.selected() == 0


def test_more_languages_with_no_link_goes_to_the_wi_fi_screen_and_downloads_nothing(q2):
    on_card(q2)
    wifi_screen(q2, [-1])
    q2.tapped('Continue')
    q2.tapped('More Languages…')
    assert q2.top() == 'setup_page' and 'Wi-Fi' in q2.rows() and NOTE in q2.rows()
    assert q2.fw.var('netupdate__sh', Sh).job == 0 and q2.dialogs == []


def test_more_languages_with_the_pack_s_job_running_and_the_link_lost_says_to_wait(q2):
    on_card(q2)
    wifi_screen(q2, [-1])
    q2.tapped('Continue')
    sh = q2.fw.var('netupdate__sh', Sh)
    sh.job, sh.stage, sh.percent = JOB_LANG, 1, 42  # started with a link, which has gone since
    q2.tapped('More Languages…')
    assert q2.rows() == ['Language', 'English', 'Downloading 42%'] and q2.dialogs == [TOAST] and sh.job == JOB_LANG


def test_more_languages_downloads_the_pack_and_its_end_fills_the_list(q2):
    add = on_card(q2)
    wifi_screen(q2, [3])
    q2.tap('More Languages…')
    sh = q2.fw.var('netupdate__sh', Sh)
    assert sh.job == JOB_LANG and q2.rows() == ['Language', 'English', 'Checking…']
    sh.stage, sh.percent = 1, 42
    q2.run_timers()  # a second on
    assert q2.rows() == ['Language', 'English', 'Downloading 42%']
    sh.next[0], sh.n = apps(q2.fw, b'me/q2-langs Languages')[0], 1
    add(zh_CN='简体中文')  # 中文版：只列 zh_CN 表
    sh.app, sh.result, sh.running = 0, SH_OK, 0
    q2.run_timers()  # the job joined, Setup told
    q2.run_timers()
    assert q2.rows() == ['Language', 'English', '简体中文'] and q2.dialogs == [TOAST]


def test_a_partial_pack_install_keeps_more_languages_for_a_retry(q2):
    add = on_card(q2)
    wifi_screen(q2, [3])
    q2.tap('More Languages…')
    add(zh_CN='简体中文')  # 中文版：只列 zh_CN 表
    sh = q2.fw.var('netupdate__sh', Sh)
    sh.result, sh.running = SH_CARD, 0  # card write failed after one table
    q2.run_timers()
    q2.run_timers()
    assert q2.rows() == ['Language', 'English', '简体中文', 'More Languages…']
    q2.tap('More Languages…')
    assert sh.job == JOB_LANG


def test_more_languages_waits_for_an_app_store_job(q2):
    on_card(q2)
    wifi_screen(q2, [3])
    sh = q2.fw.var('netupdate__sh', Sh)
    sh.job = 1  # a check, say
    q2.tap('More Languages…')
    assert q2.dialogs == [TOAST] and sh.job == 1 and q2.row('More') == 'More Languages…'


def toasts(q):
    """The toasts' words from now on, each dialog still recorded as the harness does."""
    said = []

    def to(name, info, *_):
        name = C.string_at(name).decode()
        if name == TOAST:
            said.append(C.string_at(info + 8).decode())
        return q.dialog(name)
    q.fw.mock('navigator_to_with_context', to)
    return said


def test_the_language_pack_s_job_holds_setup_s_restarts_until_it_ends(q2):
    """The pack's job placing its files, Setup's theme pick that restarts and its pick of a table the job has placed
    each say to wait, ask nothing and write nothing, and the job goes on; once it has ended the pick restarts."""
    add, said = on_card(q2), toasts(q2)
    wifi_screen(q2, [3])
    q2.tap('More Languages…')
    sh = q2.fw.var('netupdate__sh', Sh)
    sh.stage = 3  # moving the pack's files into place
    q2.tapped('English')
    for _ in SCREENS[2:-1]:  # Playback, System, Power
        q2.tapped('Continue')
    q2.tapped('Classic')
    assert said == ['Wait until the App Store finishes'] and q2.dialogs == [TOAST] and q2.top() == 'setup_page'
    assert q2.flash.get('IPOD', 'THEME') is None and 'Classic' in q2.rows()
    add(zh_CN='简体中文')  # placed so far
    for _ in SCREENS[2:]:  # back to Language, built again from the card
        q2.key_up(KEY_RETURN)
        q2.run_timers()
    q2.tapped('简体中文')
    assert said == ['Wait until the App Store finishes'] * 2 and q2.rows() == ['Language', 'English', '简体中文']
    assert q2.flash.get('Q2POD', 'LANG') is None and q2.flash.get('Q2POD', 'SETUP') == '0'
    assert not q2.fw.calls('stock_reboot_trampoline') and sh.job == JOB_LANG and sh.running and not sh.cancel
    sh.next[0], sh.n = apps(q2.fw, b'me/q2-langs Languages')[0], 1
    sh.app, sh.result, sh.running = 0, SH_OK, 0
    q2.run_timers()
    q2.run_timers()
    q2.tap('简体中文')
    assert len(q2.fw.calls('stock_reboot_trampoline')) == 1
    assert q2.flash.get('Q2POD', 'LANG') == 'zh_CN' and q2.flash.get('Q2POD', 'SETUP') == '3'


def test_another_language_restarts_into_it_and_setup_comes_back_at_playback(q2):
    on_card(q2, zh_CN='简体中文')
    lit(q2)
    reach(q2, 'Language')
    assert q2.rows() == ['Language', 'English', '简体中文'] and q2.selected() == 0
    q2.tap('简体中文')
    assert q2.dialogs == [] and len(q2.fw.calls('stock_reboot_trampoline')) == 1  # nothing asked
    assert q2.flash.get('Q2POD', 'LANG') == 'zh_CN' and q2.flash.get('Q2POD', 'SETUP') == '3'
    q2.power_on()
    q2.home()
    lit(q2)
    assert q2.top() == 'setup_page' and 'Playback' in q2.rows() and q2.flash.get('Q2POD', 'SETUP') == '0'
    q2.key_up(KEY_RETURN)
    q2.run_timers()
    assert 'Language' in q2.rows()


def test_the_language_in_use_is_selected_and_goes_on(fw, library, tmp_path):
    q = Page(fw, library, tmp_path, keyless(Q2POD_LANG='zh_CN'))
    q.flash.files[CONFIG] = b''
    q.flash.files['/mnt/data/q2-lang-zh_CN.tsv'] = b'# \xe7\xae\x80\xe4\xbd\x93\xe4\xb8\xad\xe6\x96\x87\n'
    q.home()
    on_card(q, zh_CN='简体中文')
    lit(q)
    reach(q, 'Language')
    assert q.selected() == 1
    q.tap('简体中文')
    q.run_timers()
    assert 'Playback' in q.rows() and not q.fw.calls('stock_reboot_trampoline')


@pytest.mark.parametrize('tables,rows', [({}, ['English']), ({'zh_CN': '简体中文'}, ['English', '简体中文'])],
                         ids=['no card', 'another language'])
def test_a_language_in_use_with_no_row_selects_english_and_centre_keeps_it(fw, library, tmp_path, tables, rows):
    q = Page(fw, library, tmp_path, keyless(Q2POD_LANG='de'))
    q.flash.files[CONFIG] = b''
    q.flash.files['/mnt/data/q2-lang-de.tsv'] = b'# Deutsch\n'
    q.home()
    if tables:
        on_card(q, **tables)
    lit(q)
    reach(q, 'Language')
    assert q.rows() == ['Language'] + rows and q.selected() == 0
    q.tap('English')
    q.run_timers()
    assert 'Playback' in q.rows() and not q.fw.calls('stock_reboot_trampoline')
    assert q.flash.get('Q2POD', 'LANG') == 'de' and '/mnt/data/q2-lang-de.tsv' in q.flash.files


def test_english_picked_over_a_language_on_the_card_restarts_into_english(fw, library, tmp_path):
    q = Page(fw, library, tmp_path, keyless(Q2POD_LANG='zh_CN'))
    q.flash.files[CONFIG] = b''
    q.flash.files['/mnt/data/q2-lang-zh_CN.tsv'] = b'# \xe7\xae\x80\xe4\xbd\x93\xe4\xb8\xad\xe6\x96\x87\n'
    q.home()
    on_card(q, zh_CN='简体中文')
    lit(q)
    reach(q, 'Language')
    q.tap('English')
    assert len(q.fw.calls('stock_reboot_trampoline')) == 1 and q.flash.get('Q2POD', 'SETUP') == '3'
    assert q.flash.get('Q2POD', 'LANG') == '' and '/mnt/data/q2-lang-zh_CN.tsv' not in q.flash.files


def test_a_failed_copy_leaves_the_key_alone_and_setup_on_the_language_screen(q2):
    on_card(q2, zh_CN='简体中文')
    lit(q2)
    reach(q2, 'Language')
    del q2.flash.files['/mnt/mmc/.langs/lang/zh_CN.tsv']  # gone since the screen was built
    q2.tapped('简体中文')
    assert q2.dialogs == [TOAST] and not q2.fw.calls('stock_reboot_trampoline')
    assert q2.flash.get('Q2POD', 'SETUP') == '0' and q2.flash.get('Q2POD', 'LANG') is None and '简体中文' in q2.rows()


@pytest.mark.parametrize('bars', [0, 1])
def test_one_bar_of_signal_is_a_link_and_none_is_none(q2, bars):
    """The Wi-Fi row's Connected, the Wi-Fi screen passed over, and More Languages…' download all go by it."""
    on_card(q2)
    signal = [-1]
    wifi_screen(q2, signal)
    signal[0] = bars
    q2.run_timers()  # a second on
    assert q2.row('Wi-Fi:') == ('Wi-Fi: Connected' if bars else 'Wi-Fi: Off')
    q2.tapped('Continue')
    q2.key_up(KEY_RETURN)
    q2.run_timers()
    assert ('Get Started' if bars else NOTE) in q2.rows()  # back from Language: past the Wi-Fi screen with a link
    q2.tapped('Get Started' if bars else 'Continue')
    q2.tapped('More Languages…')
    assert q2.fw.var('netupdate__sh', Sh).job == (JOB_LANG if bars else 0) and (NOTE in q2.rows()) == (not bars)


def test_the_pack_s_download_says_so_before_its_first_percent(q2):
    on_card(q2)
    wifi_screen(q2, [3])
    q2.tap('More Languages…')
    q2.fw.var('netupdate__sh', Sh).stage = 1
    q2.run_timers()  # a second on
    assert q2.rows() == ['Language', 'English', 'Downloading']


def test_a_screen_with_no_live_row_writes_none_as_setup_comes_to_the_front_or_a_second_passes(q2):
    lit(q2)
    front(q2)
    q2.run_timers()
    assert 'Get Started' in q2.rows() and all(a[0] for _, a in q2.fw.calls('widget_set_text_utf8'))


def timer(q, name):
    """setup.c's timer function name, as timer_add is handed it."""
    return C.cast(q.fw.fn(f'setup__{name}', C.c_int, C.c_void_p), C.c_void_p).value


def test_the_live_row_arms_a_one_second_tick_and_a_screen_change_a_zero_delay_step(q2):
    lit(q2)
    q2.tap('Get Started')
    armed = {a[0]: a[2] for _, a in q2.fw.calls('timer_add')}
    assert armed[timer(q2, 'live_tick')] == 1000 and armed[timer(q2, 'step')] == 0


def test_return_goes_back_a_screen_and_another_key_does_not(q2):
    lit(q2)
    q2.tapped('Get Started')
    assert q2.key_up(KEY_RETURN + 1) == 0  # another key: stock's own
    q2.run_timers()
    assert 'Wi-Fi' in q2.rows()
    assert q2.key_up(KEY_RETURN) == 11  # STOP
    q2.run_timers()
    assert 'Get Started' in q2.rows()


def test_setup_shut_with_a_screen_change_pending_leaves_no_step_behind(q2):
    lit(q2)
    q2.tap('Get Started')
    assert [fn for fn, _ in q2.timers.values()].count(timer(q2, 'step')) == 1
    q2.shut(q2.screen.top)
    assert timer(q2, 'step') not in [fn for fn, _ in q2.timers.values()]


def test_the_pack_s_end_on_another_screen_and_a_restart_with_setup_shut_change_nothing(q2):
    lit(q2)
    reach(q2, 'Playback')
    q2.fw.fn('setup_languages', None, C.c_int)(0)
    q2.run_timers()
    assert 'Playback' in q2.rows()  # not the Language screen again
    for _ in range(3):
        q2.tapped('Continue')
    assert 'Theme' in q2.rows()
    q2.shut(q2.screen.top)
    assert q2.fw.fn('setup_restart', C.c_int, C.c_int)(0)  # Appearance's, with no Setup under it
    assert q2.flash.get('Q2POD', 'SETUP') == '0'


def test_the_pack_s_end_with_setup_shut_on_language_arms_nothing(q2):
    lit(q2)
    reach(q2, 'Language')
    q2.shut(q2.screen.top)
    q2.fw.fn('setup_languages', None, C.c_int)(0)
    assert timer(q2, 'step') not in [fn for fn, _ in q2.timers.values()]


@pytest.mark.parametrize('ini, mode, text', [({}, 0, '10min'), ({'Q2POD_CHARGELIMIT': '1'}, 4, '30min')],
                         ids=['charge limit off', 'from one time to the next'])
def test_auto_shutdown_asks_nothing_with_charge_limit_off_or_from_one_time_to_the_next(fw, library, tmp_path, ini, mode, text):
    q = arrive(fw, library, tmp_path, keyless(**ini))
    q.var('g_savepower_mode').value = mode
    reach(q, 'Power')
    q.confirm = 0  # Cancel, were it asked
    q.click('Auto-shutdown')
    assert q.dialogs == [] and q.row('Auto-shutdown') == f'Auto-shutdown: {text}'
    assert q.fw.calls('reset_poweroptions_timer')[-1][1][:3] == (1, 1, 0)


def test_a_time_set_while_the_question_is_up_is_kept(fw, library, tmp_path):
    q = arrive(fw, library, tmp_path, keyless(Q2POD_CHARGELIMIT='1'))
    reach(q, 'Power')

    def question(name):
        q.var('g_savepower_mode').value = 8  # 30min, as the Standby page under it would set
        return 10  # Accept
    q.dialog = question
    q.click('Auto-shutdown')
    assert q.var('g_savepower_mode').value == 8 and q.flash.get('SYSSET', 'SAVEPOWERMODE') is None


@pytest.mark.parametrize('key,title', [('3', 'Playback'), ('6', 'Theme'), ('7', 'Tips')])
def test_a_screen_number_opens_setup_there_and_writes_0(fw, library, tmp_path, key, title):
    q = arrive(fw, library, tmp_path, Flash(Q2POD_SETUP=key))
    assert q.top() == 'setup_page' and title in q.rows() and q.flash.get('Q2POD', 'SETUP') == '0'


@pytest.mark.parametrize('key', ['8', '-1', 'x'])
def test_a_screen_number_setup_has_no_screen_for_opens_nothing(fw, library, tmp_path, key):
    q = arrive(fw, library, tmp_path, Flash(Q2POD_SETUP=key))
    assert q.top() == 'home_page' and q.flash.get('Q2POD', 'SETUP') == key


BACKUP = '/mnt/mmc/Q2 Pod Settings.q2'
PREFS = (b'[PLAYSET]\nMEMORYPLAY=2\nGAPLESS=1\nVOLUME=35\nMAXVOLUME=60\nGAIN=1\n'
         b'[SYSSET]\nTIME24H=1\nSTANDBYMODE=1\nWIFI=0\n[Q2POD]\nSETUP=0\nWHEELSENSITIVITY=90\n'
         b'MONO=3\nPLAYLISTCF=0\nHIDEAPPS=1\nVOLGUARD=1\n[IPOD]\nTHEME=1\nROWART=0\nTIMETITLE=2\n')
PERSONAL = b'[ACCOUNT]\nPASSWORD=private account\n[Q2POD BTV]\n123ABCDEF456=73\n'


@pytest.fixture
def reset(fw, library, tmp_path):
    q = arrive(fw, library, tmp_path, Flash(SYSSET_STANDBYMODE='1'))
    win = q.screen.window('reset_page', 'scroll_view_reset')
    view = q.screen.lookup(win, 'scroll_view_reset')
    stock = [q.screen.new(view, 'list_item', 0, 0, 375, 68) for _ in range(3)]
    fw.fn('ringnav_reset', C.c_int, C.c_void_p, C.c_void_p)(win, 0)
    assert q.rows() == ['Run Setup Again', 'Export Settings', 'Import Settings']
    assert q.screen.kids[view][3:] == stock
    return q


def test_run_setup_again_returns_to_reset_without_changing_preferences(reset):
    q = reset
    q.var('g_standbyflag').value = 1
    before = q.flash.ini.copy()
    q.tap('Run Setup Again')
    assert q.top() == 'setup_page' and q.selected() == 0 and 'Get Started' in q.rows()
    q.tapped('Skip')
    assert q.top() == 'reset_page' and q.flash.ini == before and q.var('g_standbyflag').value == 1
    q.tap('Run Setup Again')
    reach(q, 'Tips')
    q.tapped('Hold Return')
    assert q.top() == 'reset_page' and q.flash.ini == before


@pytest.mark.parametrize('screen', ['3', '7'])
def test_setup_resuming_after_a_restart_preserves_auto_standby(fw, library, tmp_path, screen):
    q = arrive(fw, library, tmp_path, Flash(Q2POD_SETUP=screen, SYSSET_STANDBYMODE='1'))
    assert q.top() == 'setup_page' and q.flash.get('SYSSET', 'STANDBYMODE') == '1'


@pytest.fixture
def saved(reset):
    q = reset
    files = q.flash.files
    files['/proc/mounts'] = b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'
    files[CONFIG] = PREFS + PERSONAL
    def access(path, *_):
        if C.string_at(path).decode() in files:
            return 0
        q.disk.errno()[0] = 2
        return -1
    q.fw.mock('fw_access', access)

    def stat(version, path, info, *_):
        if C.string_at(path).decode() not in files:
            return -1
        C.cast(info, C.POINTER(C.c_uint))[5] = 0o100644
        return 0
    q.fw.mock('fw___xstat', stat)
    said = toasts(q)
    q.tap('Export Settings')
    assert said == ['Settings saved to SD card'] and CONFIRM not in q.dialogs
    data = files[BACKUP]
    assert b'private' not in data and b'123ABCDEF456' not in data
    return q, said


class TestBackupNoRoom(faults.NoRoom):
    @pytest.mark.parametrize('action, after_prompt', [('Export', False), ('Import', False), ('Import', True)])
    def test_a_failed_allocation_keeps_both_files_and_releases_the_backup(self, saved, monkeypatch, action, after_prompt):
        q, said = saved
        files = q.flash.files
        files[CONFIG] = PREFS.replace(b'[IPOD]', b'BLUR_4_slate=15\n[IPOD]')
        before, held, failed = files.copy(), faults.held(q.fw), faults.failed(q.fw)
        if after_prompt:
            dialog = q.dialog

            def confirm(name):
                if name == CONFIRM:
                    faults.arm(q.fw, calloc_from=32768)  # the merged config
                return dialog(name)

            monkeypatch.setattr(q, 'dialog', confirm)
        else:
            faults.arm(q.fw, calloc_from=32768)  # the backup itself
        q.tap(action + ' Settings')
        assert faults.failed(q.fw) == failed + 1 and faults.held(q.fw) == held
        assert said[-1] == f'Could not {action.lower()} settings' and files == before
        assert (CONFIRM in q.dialogs) == after_prompt and not q.fw.calls('stock_reboot_trampoline')


@pytest.mark.parametrize('interruption', ['unmount', 'usb'])
def test_a_card_lost_during_export_confirmation_keeps_the_old_backup_until_retry(saved, monkeypatch, interruption):
    q, said = saved
    files = q.flash.files
    previous = files[BACKUP]
    files[CONFIG] = PREFS.replace(b'[IPOD]', b'TITLEENDS=1\n[IPOD]')
    dialog = q.dialog

    with monkeypatch.context() as fault:
        def interrupt(name):
            if name == CONFIRM:
                if interruption == 'unmount':
                    fault.delitem(files, '/proc/mounts')
                else:
                    fault.setattr(q.var('g_usblink_status'), 'value', 2)
            return dialog(name)

        fault.setattr(q, 'dialog', interrupt)
        q.tap('Export Settings')

    assert said[-1] == 'Could not export settings'
    assert files[BACKUP] == previous and BACKUP + '.tmp' not in files
    assert not q.fw.calls('stock_reboot_trampoline')

    q.tap('Export Settings')
    assert said[-1] == 'Settings saved to SD card' and files[BACKUP] != previous
    files[CONFIG] = PREFS.replace(b'VOLUME=35', b'VOLUME=12')
    q.tap('Import Settings')
    assert len(q.fw.calls('stock_reboot_trampoline')) == 1
    assert b'TITLEENDS=1' in files[CONFIG].splitlines() and b'VOLUME=12' in files[CONFIG].splitlines()


@pytest.mark.parametrize('fault', ['short', 'extra', 'read', 'close'])
def test_an_unverified_export_keeps_the_previous_settings_backup(saved, fault):
    q, said = saved
    files = q.flash.files
    files[CONFIG] = PREFS.replace(b'THEME=1', b'THEME=2')
    before = files.copy()
    tmp = BACKUP + '.tmp'
    checked = []

    def close(f, *_):
        path, _, written = q.disk.open[f]
        result = q.disk.fclose(f)
        if path == tmp:
            if written is None:
                checked.append(path)
                if fault == 'close':
                    return -1
            elif fault == 'short':
                files[tmp] = written[:-1]
            elif fault == 'extra':
                files[tmp] = written + b'\0'
        return result

    q.fw.mock('fw_fclose', close)
    q.fw.mock('fw_ferror', lambda f, *_: int(fault == 'read' and q.disk.open[f][0] == tmp))
    q.tap('Export Settings')
    assert checked == [tmp] and not q.disk.open
    assert said[-1] == 'Could not export settings' and files == before


def test_a_failed_final_sync_does_not_report_a_successful_settings_export(saved):
    q, said = saved
    syncs = []
    q.fw.mock('fw_fileno', lambda f, *_: f)

    def sync(fd, *_):
        syncs.append(q.disk.open[fd][0])
        return -1 if syncs[-1] == BACKUP else 0

    q.fw.mock('fw_fsync', sync)
    q.tap('Export Settings')
    assert syncs == [BACKUP + '.tmp', BACKUP]
    assert said[-1] == 'Could not export settings' and not q.disk.open
    assert BACKUP in q.flash.files and BACKUP + '.tmp' not in q.flash.files


def test_local_preferences_and_accounts_do_not_change_the_backup(saved):
    q, said = saved
    files = q.flash.files
    original = files[BACKUP]
    files[CONFIG] = (PREFS.replace(b'VOLUME=35', b'VOLUME=12').replace(b'GAIN=1', b'GAIN=0')
                     .replace(b'[Q2POD]\n', b'[Q2POD]\nDACBOOST=0\n')
                     .replace(b'STANDBYMODE=1', b'STANDBYMODE=0') + b'SHORTCUT=2\nPINNED_APP=alpha\nSHOWEQ=0\nTHEME_ID=slate\n')
    q.tap('Export Settings')
    assert CONFIRM in q.dialogs and said == ['Settings saved to SD card'] * 2
    assert files[BACKUP] == original


@pytest.mark.parametrize('bad', [b'[Q2POD]\n', b'[ iPod ]\n', b'X=bad\0line\n', b'X=' + b'a' * 256 + b'\n'])
def test_malformed_local_config_cannot_replace_either_file(saved, bad):
    q, said = saved
    files = q.flash.files
    files[CONFIG] += bad
    before = files.copy()
    for action in ('Export', 'Import'):
        q.tap(action + ' Settings')
        assert said[-1] == 'Could not ' + action.lower() + ' settings'
        assert files == before and not q.fw.calls('stock_reboot_trampoline')


def test_import_restores_portable_values_and_preserves_other_keys(saved):
    q, said = saved
    files = q.flash.files
    files[CONFIG] = (b'[PLAYSET]\nVOLUME=12\nMAXVOLUME=42\nGAIN=0\nGAPLESS=0\n'
                     b'[SYSSET]\nWIFI=1\nSTANDBYMODE=0\n[Q2POD]\nSETUP=0\nEQOUTPUT=1\nDACBOOST=0\nSMARTWIFI=1\n' + PERSONAL)
    q.tap('Import Settings')
    assert q.dialogs[-1] == CONFIRM and len(q.fw.calls('stock_reboot_trampoline')) == 1
    text = files[CONFIG]
    assert PERSONAL in text and b'VOLUME=12\nMAXVOLUME=42\nGAIN=0\n' in text and b'WIFI=1\n' in text
    assert b'SETUP=0\nEQOUTPUT=1\nDACBOOST=0\n' in text and b'SMARTWIFI' not in text
    for value in (b'GAPLESS=1', b'MEMORYPLAY=2', b'TIME24H=1', b'STANDBYMODE=0', b'WHEELSENSITIVITY=90',
                  b'MONO=3', b'PLAYLISTCF=0', b'HIDEAPPS=1', b'VOLGUARD=1', b'THEME=1', b'ROWART=0', b'TIMETITLE=2'):
        assert text.count(value + b'\n') == 1
    assert b'GAPLESS=0' not in text and not q.disk.open


@pytest.mark.parametrize('header, key', [(b'[IPOD]', b'ROUNDED'), (b'[ipod]', b'rounded'), (b'[ IPOD ] \t', b'Rounded ')])
@pytest.mark.parametrize('rounded', [0, 1])
def test_import_replaces_the_other_players_classic_modern_corners(saved, header, key, rounded):
    q, said = saved
    files = q.flash.files
    classic = PREFS.replace(b'THEME=1', b'THEME=3')
    files[CONFIG] = classic + b'ROUNDED=%d\n' % rounded
    q.tap('Export Settings')
    assert said == ['Settings saved to SD card'] * 2
    files[CONFIG] = classic.replace(b'[IPOD]', header) + b'%s=%d\nSHORTCUT=2\n' % (key, 1 - rounded)
    q.tap('Import Settings')
    assert len(q.fw.calls('stock_reboot_trampoline')) == 1
    assert files[CONFIG].upper().count(b'ROUNDED') == 1
    assert b'ROUNDED=%d\n' % rounded in files[CONFIG]
    assert files[CONFIG].count(b'THEME=3\n') == 1 and b'SHORTCUT=2\n' in files[CONFIG]


def test_export_uses_the_same_case_and_space_rules_as_the_player(saved):
    q, said = saved
    files = q.flash.files
    files[CONFIG] = PREFS.replace(b'[IPOD]', b'[iPod]') + b'rounded \t= 0 \r\n'
    q.tap('Export Settings')
    assert said == ['Settings saved to SD card'] * 2
    files[CONFIG] = PREFS + b'ROUNDED=1\n'
    q.tap('Import Settings')
    assert b'ROUNDED=0\n' in files[CONFIG] and b'ROUNDED=1\n' not in files[CONFIG]


def test_missing_card_or_damaged_backup_never_prompts_or_restarts(saved):
    q, said = saved
    data = q.flash.files.pop(BACKUP)
    q.tap('Import Settings')
    for bad in (data[:-1], data + b'!', data[1:], data[:10] + bytes([data[10] ^ 1]) + data[11:], PREFS):
        q.flash.files[BACKUP] = bad
        q.tap('Import Settings')
        assert said[-1] == 'No valid settings backup'
    del q.flash.files['/proc/mounts']
    for title in ('Export Settings', 'Import Settings'):
        q.tap(title)
        assert said[-1] == 'SD card unavailable'
    assert CONFIRM not in q.dialogs and q.flash.files[CONFIG] == PREFS + PERSONAL
    assert not q.fw.calls('stock_reboot_trampoline')


class Option(C.Structure):  # settings_backup.c's: a key, its section and how many values it has
    _fields_ = [('key', C.c_char_p), ('section', C.c_int), ('count', C.c_int)]


def backup_options(q):
    layouts = q.fw.var('settings_backup__layouts', C.c_ubyte * q.fw.sizes['settings_backup__layouts'])
    keys, sums = (Option * max(layouts))(), (C.c_uint * len(layouts))()
    q.fw.fn('settings_backup__options', None, C.c_void_p, C.c_void_p)(keys, sums)
    return layouts, keys, sums


def altered(q, key, value):
    """The backup on the card with key's value changed and its checksum made right again, as a sound file has it."""
    layouts, keys, sums = backup_options(q)
    data = bytearray(q.flash.files[BACKUP])
    kept = int.from_bytes(data[4:8], 'little')
    ends = [len(data) if n >= 113 else 8 + 2 * n for n in layouts]
    end, start = next((end, s) for end, s in zip(ends, sums) if fnv1a(data[8:end], s) == kept)
    at = 8 + 2 * [k.key for k in keys].index(key)
    data[at:at + 2] = (value + 1).to_bytes(2, 'little')
    data[4:8] = fnv1a(data[8:end], start).to_bytes(4, 'little')
    return bytes(data)


@pytest.mark.parametrize('key, good, bad', [(b'MONO', 3, 4), (b'LOCKSLIDER', 3, 4), (b'RESUMEMIN', 25, 27), (b'RESUMEMIN', 0, 15), (b'NIGHTFROM', 2359, 2160),
                                            (b'WHEELSENSITIVITY', 90, 95), (b'WHEELSENSITIVITY', 10, 0),
                                            (b'XFADESEC', 1, 0), (b'NIGHTFROM', 0, 2360),
                                            (b'NIGHTK', 2000, 1900), (b'NIGHTK', 2700, 2750), (b'NIGHTK', 5000, 5100)])
def test_a_sound_backup_with_a_value_no_row_offers_is_refused_whole(saved, key, good, bad):
    q, said = saved
    files = q.flash.files
    exported, before = files[BACKUP], files[CONFIG]
    files[BACKUP] = altered(q, key, bad)
    q.tap('Import Settings')
    assert said[-1] == 'No valid settings backup' and files[CONFIG] == before and CONFIRM not in q.dialogs
    assert not q.fw.calls('stock_reboot_trampoline')
    files[BACKUP] = exported
    files[BACKUP] = altered(q, key, good)
    q.tap('Import Settings')
    assert b'%s=%d\n' % (key, good) in files[CONFIG] and len(q.fw.calls('stock_reboot_trampoline')) == 1


@pytest.mark.parametrize('line', [b'LOCKSLIDER=4', b'MONO=4', b'MONO=3\nMONO=3', b'MONO=', b'MONO=3x', b'MONO=-1', b'MONO=3 3', b'MONO=99999999993',
                                  b'BLUR_0_=16', b'BLUR_4_slate=-1', b'BLUR_4_slate=3\nblur_4_SLATE = 0',
                                  b'DYNAMICS=4', b'XFADESMOOTH=2', b'DSEXROOM=8', b'DSEDIRECT=168', b'DSECONTRAST=3',
                                  b'DSESTBIAS=21', b'DSEFBIAS=-1', b'DSEDIRBIAS=22', b'WIDTHBIAS=21',
                                  b'CFCARDS=2', b'DSE1DSP=126', b'DSEXDSP=126', b'DSESPDSP=126', b'DSEFDSP=168', b'DSESTDSP=168'])
def test_a_setting_repeated_or_out_of_range_exports_nothing(saved, line):
    q, said = saved
    files = q.flash.files
    assert files[CONFIG].count(b'MONO=3\n') == 1
    files[CONFIG] = files[CONFIG].replace(b'MONO=3\n', line + b'\n')
    before = files.copy()
    q.tap('Export Settings')
    assert said[-1] == 'Could not export settings' and files == before


@pytest.mark.parametrize('action', ['Import Settings', 'Export Settings'])
@pytest.mark.parametrize('fault', ['cancel', 'write', 'sync', 'rename', 'read'])
def test_cancel_and_failed_saves_keep_both_old_files(saved, action, fault):
    q, said = saved
    files = q.flash.files
    files[CONFIG] = PREFS.replace(b'THEME=1', b'THEME=2')
    before = files.copy()
    if fault == 'cancel':
        q.confirm = 0
    elif fault == 'rename':
        q.disk.fail_rename = True
    elif fault == 'read':
        q.fw.mock('fw_ferror', lambda *_: 1)
    else:
        q.fw.mock('fw_fwrite' if fault == 'write' else 'fw_fsync', lambda *_: 0 if fault == 'write' else -1)
    q.tap(action)
    if fault == 'cancel':
        assert q.dialogs[-1] == CONFIRM
    else:
        assert said[-1] in ('No valid settings backup', 'Could not import settings', 'Could not export settings')
    assert files == before and not q.disk.open and not q.fw.calls('stock_reboot_trampoline')


def test_an_export_the_card_takes_all_but_the_last_step_of_isn_t_called_saved(saved):
    q, said = saved
    files = q.flash.files
    files[CONFIG] = PREFS.replace(b'THEME=1', b'THEME=2')
    before = files.copy()
    q.fw.mock('fw_rename', lambda old, new, *_: -1 if C.string_at(new).decode() == BACKUP
              else q.disk.rename(old, new))
    q.tap('Export Settings')
    assert said[-1] == 'Could not export settings' and files == before
    q.fw.mock('fw_rename', q.disk.rename)
    q.tap('Export Settings')
    assert said[-1] == 'Settings saved to SD card' and files[BACKUP] != before[BACKUP]


def test_default_playback_and_action_cover_choices_keep_the_previous_backup_format(saved):
    q, said = saved
    files = q.flash.files
    previous = files[BACKUP]
    files[CONFIG] = PREFS.replace(b'[IPOD]', b'XFADESMOOTH=0\nDSEXROOM=1\nCFCARDS=1\n[IPOD]')
    q.tap('Export Settings')
    assert said[-1] == 'Settings saved to SD card' and files[BACKUP] == previous
    files[CONFIG] = PREFS.replace(b'[IPOD]', b'XFADESMOOTH=1\nDSEXROOM=0\nCFCARDS=0\nBLUR_0_=6\n[IPOD]')
    q.tap('Import Settings')
    assert len(q.fw.calls('stock_reboot_trampoline')) == 1
    assert all(key not in files[CONFIG] for key in (b'XFADESMOOTH', b'DSEXROOM', b'CFCARDS'))
    assert b'BLUR_0_=6\n' in files[CONFIG]


def test_settings_move_each_themes_switches_including_all_off_and_keep_unrelated_themes(saved):
    q, said = saved
    files = q.flash.files
    choices = b'BLUR_0_=1\nBLUR_1_=0\nblur_4_Slate \t= 15 \r\nBLUR_2_slate=4\nBLUR_3_abcde-123456789=8\n'
    files[CONFIG] = PREFS.replace(b'[IPOD]', choices + b'[IPOD]') + b'BLUR_1_=3\nTHEME_ID=slate\n'
    q.tap('Export Settings')
    assert said[-1] == 'Settings saved to SD card'
    files[CONFIG] = PREFS.replace(b'[IPOD]', b'BLUR_1_=7\nBLUR_4_SLATE=2\nBLUR_4_local=5\n[IPOD]') + b'BLUR_1_=9\n'
    q.tap('Import Settings')
    assert len(q.fw.calls('stock_reboot_trampoline')) == 1
    assert [line for line in files[CONFIG].splitlines() if line.upper().startswith(b'BLUR_')] == [
        b'BLUR_0_=1', b'BLUR_1_=0', b'BLUR_4_slate=15', b'BLUR_2_slate=4', b'BLUR_3_abcde-123456789=8',
        b'BLUR_4_local=5', b'BLUR_1_=9']
    assert b'THEME_ID' not in files[CONFIG]


def test_many_inactive_theme_choices_are_verified_to_the_last_byte_before_replacement(saved):
    q, said = saved
    files = q.flash.files
    old = files[BACKUP]
    choices = b''.join(b'BLUR_4_theme-%d=%d\n' % (n, n % 16) for n in range(40))
    files[CONFIG] = PREFS.replace(b'[IPOD]', choices + b'[IPOD]')
    staged = []

    def close(f, *_):
        path, _, written = q.disk.open[f]
        result = q.disk.fclose(f)
        if path == BACKUP + '.tmp' and written is not None and not staged:
            staged.append(written)
            files[path] = written[:-1] + b'!'
        return result

    q.fw.mock('fw_fclose', close)
    q.tap('Export Settings')
    assert len(staged[0]) > 512 and said[-1] == 'Could not export settings'
    assert BACKUP + '.tmp' not in files and files[BACKUP] == old
    q.tap('Export Settings')
    assert files[BACKUP] == staged[0]
    files[CONFIG] = b'[PLAYSET]\n[SYSSET]\n'
    q.tap('Import Settings')
    assert choices in files[CONFIG] and len(q.fw.calls('stock_reboot_trampoline')) == 1


@pytest.mark.parametrize('key', [b'XFADESMOOTH', b'DSEXROOM', b'CFCARDS'])
def test_an_invalid_new_choice_with_a_correct_checksum_never_prompts(saved, key):
    q, said = saved
    files = q.flash.files
    files[CONFIG] = PREFS.replace(b'[IPOD]', b'XFADESMOOTH=1\n[IPOD]')
    q.tap('Export Settings')
    files[BACKUP] = altered(q, key, 2)
    before, prompts = files.copy(), q.dialogs.count(CONFIRM)
    q.tap('Import Settings')
    assert said[-1] == 'No valid settings backup' and files == before
    assert q.dialogs.count(CONFIRM) == prompts and not q.fw.calls('stock_reboot_trampoline')


@pytest.mark.parametrize('slots, rooms', [(113, b''), (115, b'DSE1DSP=0\nDSEXDSP=80\n'),
                                          (116, b'DSESPDSP=5\n'), (116, b'DSEXROOM=2\n'),
                                          (117, b'DSEFDSP=5\n'), (117, b'DSEXROOM=3\n'),
                                          (118, b'DSESTDSP=5\n'), (118, b'DSEXROOM=4\n')])
def test_damaged_or_invalid_theme_choices_never_prompt_or_change_settings(saved, slots, rooms):
    q, said = saved
    files = q.flash.files
    files[CONFIG] = PREFS.replace(b'[IPOD]', rooms + b'BLUR_0_=0\nBLUR_4_slate=15\n[IPOD]')
    q.tap('Export Settings')
    data = files[BACKUP]
    count_at = 8 + slots * 2
    assert len(data) == count_at + 2 + 2 * 18
    layouts, _, sums = backup_options(q)
    seed = sums[list(layouts).index(slots)]
    assert fnv1a(data[8:], seed) == int.from_bytes(data[4:8], 'little')
    before, prompts = files[CONFIG], q.dialogs.count(CONFIRM)
    damaged = [data[:-1], data + b'!', data[:-18] + bytes(18)]
    if rooms:
        damaged.extend(altered(q, key, 126) for key in (b'DSE1DSP', b'DSEXDSP'))
    if slots >= 116:
        damaged.extend([altered(q, b'DSESPDSP', 126), altered(q, b'DSEXROOM', slots - 113)])
    if slots >= 117:
        damaged.append(altered(q, b'DSEFDSP', 168))
    if slots == 118:
        damaged.append(altered(q, b'DSESTDSP', 168))
    for count in (0, 1, 3, 65535):
        body = data[8:count_at] + struct.pack('<H', count) + data[count_at + 2:]
        damaged.append(data[:4] + struct.pack('<I', fnv1a(body, seed)) + body)
    for base, mask, name in [(5, 0, b''), (0, 16, b''), (0, 0, b''), (4, 1, b'bad\nMONO=3'),
                             (4, 1, b'a' * 16), (4, 1, b'x\0junk'), (4, 1, b'UPPER')]:
        body = data[8:-18] + struct.pack('<BB16s', base, mask, name)
        damaged.append(data[:4] + struct.pack('<I', fnv1a(body, seed)) + body)
    for bad in damaged:
        files[BACKUP] = bad
        q.tap('Import Settings')
        assert said[-1] == 'No valid settings backup' and files[CONFIG] == before
        assert q.dialogs.count(CONFIRM) == prompts and not q.fw.calls('stock_reboot_trampoline')


def test_settings_move_all_three_custom_swatches_including_inactive_ones(saved):
    q, said = saved
    files = q.flash.files
    rgb = (b'ACCENT=14\nACCENT_R=0\nACCENT_G=255\nACCENT_B=128\n'
           b'MINIMAL_ACCENT=3\nMINIMAL_ACCENT_R=1\nMINIMAL_ACCENT_G=2\nMINIMAL_ACCENT_B=3\n'
           b'CLASSIC_LIGHT_ACCENT=14\nCLASSIC_LIGHT_ACCENT_R=119\nCLASSIC_LIGHT_ACCENT_G=119\nCLASSIC_LIGHT_ACCENT_B=119\n')
    files[CONFIG] = PREFS + rgb
    q.tap('Export Settings')
    files[CONFIG] = PREFS + b'ACCENT_G=123\n'
    q.tap('Import Settings')
    assert all(files[CONFIG].splitlines().count(line) == 1 for line in rgb.splitlines())
    assert b'ACCENT_G=123\n' not in files[CONFIG] and len(q.fw.calls('stock_reboot_trampoline')) == 1


def test_settings_restore_classics_own_layout_and_clear_it_on_an_older_import(saved):
    q, _ = saved
    files = q.flash.files
    previous = files[BACKUP]
    files[CONFIG] = PREFS.replace(b'[IPOD]', b'REDUCEMOTION=1\n[IPOD]') + b'NPCENTRED=1\nCLASSIC_NP=2\n'
    q.tap('Export Settings')
    files[CONFIG] = PREFS
    q.tap('Import Settings')
    for line in (b'NPCENTRED=1', b'CLASSIC_NP=2', b'REDUCEMOTION=1'):
        assert line in files[CONFIG].splitlines()
    files[BACKUP] = previous
    q.tap('Import Settings')
    assert b'CLASSIC_NP' not in files[CONFIG]


@pytest.mark.parametrize('classic', [b'', b'CLASSIC_NP=2\n'])
def test_show_both_ends_round_trips_and_older_backups_restore_the_default(saved, classic):
    q, _ = saved
    files = q.flash.files
    files[CONFIG] = PREFS + classic
    q.tap('Export Settings')
    previous = files[BACKUP]
    files[CONFIG] = PREFS.replace(b'[IPOD]', b'TITLEENDS=1\n[IPOD]') + classic
    q.tap('Export Settings')
    files[CONFIG] = PREFS
    q.tap('Import Settings')
    assert b'TITLEENDS=1' in files[CONFIG].splitlines()
    assert classic in files[CONFIG]
    files[BACKUP] = previous
    q.tap('Import Settings')
    assert b'TITLEENDS' not in files[CONFIG] and classic in files[CONFIG]


@pytest.mark.parametrize('key', [b'KBRUSSIAN', b'KBFULL', b'KBWHEEL', b'KBLAYOUT', b'STEREOWIDTH', b'SURROUND',
                                 b'WIDTHMODE', b'DYNAMICS', b'DSE1DSP', b'DSEXDSP', b'DSESPDSP', b'DSEFDSP', b'DSESTDSP'])
def test_keyboard_and_channel_settings_are_portable_and_older_backups_clear_them(saved, key):
    q, _ = saved
    files = q.flash.files
    previous = PREFS.replace(b'[IPOD]', b'TITLEENDS=1\n[IPOD]')
    files[CONFIG] = previous
    q.tap('Export Settings')
    old = files[BACKUP]
    files[CONFIG] = previous.replace(b'[IPOD]', key + b'=1\n[IPOD]')
    q.tap('Export Settings')
    files[CONFIG] = PREFS
    q.tap('Import Settings')
    assert key + b'=1' in files[CONFIG].splitlines()
    files[BACKUP] = old
    q.tap('Import Settings')
    assert key not in files[CONFIG] and b'TITLEENDS=1' in files[CONFIG].splitlines()


@pytest.mark.parametrize('key, plain, new', [(b'WIDTHMODE', b'0', b'1'), (b'DYNAMICS', b'0', b'1'), (b'STEREOWIDTH', b'5', b'16'),
                                             (b'SURROUND', b'0', b'1'), (b'KBFULL', b'0', b'1'), (b'KBWHEEL', b'0', b'1'),
                                             (b'TITLEENDS', b'0', b'1'), (b'KBLAYOUT', None, b'0'),
                                             (b'XFADESMOOTH', b'0', b'1'), (b'DSEXROOM', b'1', b'0'),
                                             (b'DSEFBIAS', b'0', b'1'),
                                             (b'CFCARDS', b'1', b'0'), (b'BLUR_4_slate', None, b'0'),
                                             (b'LOCKSLIDER', b'2', b'3')])
def test_replacing_a_backup_warns_only_when_a_new_effect_needs_newer_firmware(saved, key, plain, new):
    q, _ = saved
    files = q.flash.files
    old = files[BACKUP]
    prompts = []

    def cancel(name, info, *_):
        assert C.string_at(name).decode() == CONFIRM
        prompts.append((C.string_at(info + 8), C.string_at(info + 0x208)))
        return 0

    q.fw.mock('navigator_to_with_context', cancel)
    for value in (plain, new):
        files[CONFIG] = PREFS if value is None else PREFS.replace(b'[IPOD]', key + b'=' + value + b'\n[IPOD]')
        q.tap('Export Settings')
        assert files[BACKUP] == old
    assert prompts == [(b'Replace the settings backup?', b''), (b'Replace backup?', b"Older versions can't import it.")]


@pytest.mark.parametrize('choice', [b'0', b'21', b'35'])
def test_the_extra_layout_including_off_overrides_the_old_russian_switch_in_backups(saved, choice):
    q, _ = saved
    files = q.flash.files
    layout = b'KBLAYOUT=' + choice
    files[CONFIG] = PREFS.replace(b'[IPOD]', b'KBRUSSIAN=1\n' + layout + b'\n[IPOD]')
    q.tap('Export Settings')
    files[CONFIG] = PREFS
    q.tap('Import Settings')
    assert {b'KBRUSSIAN=1', layout} <= set(files[CONFIG].splitlines())


def test_settings_restore_favourites_and_ignore_the_previous_layouts_padding(saved):
    q, said = saved
    files = q.flash.files
    # The HIDEFAV slot was padding in the 97-slot export of PREFS.
    previous = bytes.fromhex('51325331f7f68238') + files[BACKUP][8:202] + b'\x01\x00'
    files[CONFIG] = PREFS.replace(b'HIDEAPPS=1', b'HIDEFAV=0')
    q.tap('Export Settings')
    files[CONFIG] = PREFS
    q.tap('Import Settings')
    assert b'HIDEFAV=0\n' in files[CONFIG]
    files[BACKUP] = previous
    q.tap('Import Settings')
    assert b'HIDEFAV' not in files[CONFIG] and b'HIDEAPPS=1\n' in files[CONFIG]
    assert len(q.fw.calls('stock_reboot_trampoline')) == 2


def test_settings_restore_night_listening_and_the_layout_before_it(saved):
    q, said = saved
    files = q.flash.files
    # The 98-slot export of these preferences, before Night Listening.
    files[CONFIG] = PREFS.replace(b'HIDEAPPS=1', b'HIDEFAV=0')
    q.tap('Export Settings')
    previous = bytes.fromhex('513253311741952a') + files[BACKUP][8:204]
    files[CONFIG] = PREFS.replace(b'HIDEAPPS=1', b'NIGHTLISTEN=2')
    q.tap('Export Settings')
    files[CONFIG] = PREFS
    q.tap('Import Settings')
    assert files[CONFIG].count(b'NIGHTLISTEN=2\n') == 1
    files[BACKUP] = previous
    q.tap('Import Settings')
    assert b'NIGHTLISTEN' not in files[CONFIG] and b'HIDEFAV=0\n' in files[CONFIG]
    assert len(q.fw.calls('stock_reboot_trampoline')) == 2
    for bad in (previous[:-2], previous + bytes(4), previous[:8] + b'\1' + previous[9:]):
        files[BACKUP] = bad
        q.tap('Import Settings')
        assert said[-1] == 'No valid settings backup'


@pytest.mark.parametrize('motion', [b'', b'REDUCEMOTION=0\n', b'REDUCEMOTION=1\n'])
def test_reduce_motion_exports_still_open_on_a_player_with_night_listening(saved, motion):
    q, _ = saved
    files = q.flash.files
    prefs = PREFS.replace(b'HIDEAPPS=1', b'NIGHTLISTEN=2')
    files[CONFIG] = prefs.replace(b'[IPOD]', motion + b'[IPOD]')
    q.tap('Export Settings')
    data = files[BACKUP]
    # The old reader checks the file length and the checksum of its 99 slots, ignoring the tail.
    assert len(data) == 208 and data[:8] == bytes.fromhex('51325331869a044b')
    files[CONFIG] = PREFS.replace(b'HIDEAPPS=1', b'REDUCEMOTION=1')
    q.tap('Import Settings')
    assert b'NIGHTLISTEN=2\n' in files[CONFIG]
    assert [line for line in files[CONFIG].splitlines() if line.startswith(b'REDUCEMOTION=')] == motion.splitlines()


def test_settings_restore_reduce_motion_and_the_layout_before_it(saved):
    q, _ = saved
    files = q.flash.files
    # A 99-slot export with nonzero padding and the full 100-slot layout.
    files[CONFIG] = PREFS.replace(b'HIDEAPPS=1', b'NIGHTLISTEN=2')
    q.tap('Export Settings')
    previous = files[BACKUP][:206] + b'\x02\x00'
    files[BACKUP] = bytes.fromhex('5132533130db2fe9') + previous[8:]
    files[CONFIG] = PREFS
    q.tap('Import Settings')
    assert files[CONFIG].count(b'REDUCEMOTION=1\n') == 1
    files[BACKUP] = previous
    q.tap('Import Settings')
    assert b'REDUCEMOTION' not in files[CONFIG] and b'NIGHTLISTEN=2\n' in files[CONFIG]
    assert len(q.fw.calls('stock_reboot_trampoline')) == 2


@pytest.mark.parametrize('header, tail, expected', [
    ('5132533180c214d6', (2, 3, 0), (b'REDUCEMOTION=1', b'CLASSIC_NP=2')),
    ('51325331cb039d50', (0, 0, 2), (b'TITLEENDS=1',)),
    ('51325331c3254860', (0, 0, 0, 0, 2, 0, 0), (b'KBFULL=1',)),
    ('51325331d00910c4', (0, 0, 0, 0, 0, 0, 22), (b'KBLAYOUT=21',)),
    ('5132533196487c67', (0, 0, 0, 0, 0, 0, 0, 8, 2), (b'STEREOWIDTH=7', b'SURROUND=1')),
    ('51325331449438bb', (0, 0, 0, 0, 0, 0, 0, 0, 0, 2, 3), (b'WIDTHMODE=1', b'DYNAMICS=2'))])  # 2.1.0's
def test_an_export_from_2_0_8_still_opens(saved, header, tail, expected):
    q, _ = saved
    files = q.flash.files
    # 2.0.8 (2.1.0 in the last) exported only the keys above. The 99 slots before Reduce Motion are empty.
    files[BACKUP] = bytes.fromhex(header) + bytes(99 * 2) + struct.pack(f'<{len(tail)}H', *tail)
    files[CONFIG] = PREFS
    q.tap('Import Settings')
    assert set(expected) <= set(files[CONFIG].splitlines())


def test_pre_custom_settings_restore_retired_colours_without_local_channels(saved):
    q, said = saved
    files = q.flash.files
    old = b'CLASSIC_LIGHT_ACCENT=10\nACCENT=6\nMINIMAL_ACCENT=8\n'
    files[CONFIG] = PREFS + old
    q.tap('Export Settings')
    # Header from the previous firmware's export of these preferences, followed by its 88 slots.
    files[BACKUP] = bytes.fromhex('513253312cfa0d0c') + files[BACKUP][8:184]
    files[CONFIG] = PREFS + b'ACCENT=14\nACCENT_R=0\nACCENT_G=0\nACCENT_B=0\n'
    q.tap('Import Settings')
    assert len(q.fw.calls('stock_reboot_trampoline')) == 1
    assert all(line in files[CONFIG].splitlines() for line in old.splitlines())
    assert b'ACCENT_' not in files[CONFIG]


def test_a_colour_the_old_backups_had_no_name_for_is_refused(saved):
    q, said = saved
    files = q.flash.files
    files[CONFIG] = PREFS + b'CLASSIC_LIGHT_ACCENT=10\nACCENT=6\nMINIMAL_ACCENT=8\n'
    q.tap('Export Settings')
    files[BACKUP] = bytes.fromhex('513253312cfa0d0c') + files[BACKUP][8:184]  # as in the test above
    last, custom = altered(q, b'ACCENT', 11), altered(q, b'ACCENT', 12)
    before = files[CONFIG]
    files[BACKUP] = custom
    q.tap('Import Settings')
    assert said[-1] == 'No valid settings backup' and files[CONFIG] == before
    files[BACKUP] = last
    q.tap('Import Settings')
    assert b'ACCENT=11' in files[CONFIG].splitlines() and len(q.fw.calls('stock_reboot_trampoline')) == 1


def test_night_shift_s_warmth_moves_to_another_q2(saved):
    q, said = saved
    files = q.flash.files
    files[CONFIG] = PREFS.replace(b'[IPOD]', b'NIGHTSHIFT=1\nNIGHTK=2700\n[IPOD]')
    q.tap('Export Settings')
    assert said[-1] == 'Settings saved to SD card'
    files[CONFIG] = PREFS.replace(b'[IPOD]', b'NIGHTK=4000\n[IPOD]')
    q.tap('Import Settings')
    assert [line for line in files[CONFIG].splitlines() if line.startswith(b'NIGHT')] == [b'NIGHTSHIFT=1', b'NIGHTK=2700']


# BLUR_<theme>_<id> with no such theme, no second _, an id no app can have, and one too long; a header with no ];
# and a key with no value
@pytest.mark.parametrize('line', [b'BLUR_9_slate=1', b'BLUR_4-slate=1', b'BLUR_4_sl!te=1', b'BLUR_4_' + b'a' * 40 + b'=1',
                                  b'[IPODx', b'ROUNDED'])
def test_a_local_line_that_is_no_setting_neither_blocks_a_backup_nor_changes(saved, line):
    q, said = saved
    files = q.flash.files
    original = files[BACKUP]
    files[CONFIG] = PREFS.replace(b'[IPOD]', line + b'\n[IPOD]')
    q.tap('Export Settings')
    assert said[-1] == 'Settings saved to SD card' and files[BACKUP] == original
    q.tap('Import Settings')
    assert files[CONFIG].splitlines().count(line) == 1 and len(q.fw.calls('stock_reboot_trampoline')) == 1


def test_a_config_with_doubled_returns_and_no_last_newline_exports_and_imports_whole(saved):
    q, said = saved
    files = q.flash.files
    original = files[BACKUP]
    files[CONFIG] = PREFS.replace(b'MONO=3\n', b'MONO=3\r\r\n') + b'[ACCOUNT]\nPASSWORD=private account'
    q.tap('Export Settings')
    assert said[-1] == 'Settings saved to SD card' and files[BACKUP] == original
    q.tap('Import Settings')
    assert files[CONFIG].endswith(b'\n[ACCOUNT]\nPASSWORD=private account\n')
    assert len(q.fw.calls('stock_reboot_trampoline')) == 1


@pytest.mark.parametrize('section', [b'[PLAYSET]', b'[SYSSET]'])
def test_a_config_without_one_of_stock_s_sections_is_left_alone(saved, section):
    q, said = saved
    files = q.flash.files
    files[CONFIG] = PREFS.replace(section, b'[OTHER]')
    before = files.copy()
    for action in ('Export', 'Import'):
        q.tap(action + ' Settings')
        assert said[-1] == 'Could not ' + action.lower() + ' settings'
        assert files == before and not q.fw.calls('stock_reboot_trampoline')


@pytest.mark.parametrize('config', [PREFS + b'%s', PREFS.replace(b'[IPOD]', b'%s[IPOD]'), PREFS[:PREFS.index(b'[Q2POD]')] + b'%s'],
                         ids=['a line of its own', 'a section it has', 'sections it lacks'])
def test_an_import_fills_the_config_to_its_last_byte_and_never_cuts_it(saved, config):
    """32,767 bytes fit. What comes last differs: a line this Q2 keeps, or the backup's keys under [IPOD]. 60 bytes too
    many run out before [IPOD]'s keys, when both sections are added at the end."""
    q, said = saved
    files = q.flash.files

    def grown(n):
        """n bytes of lines of 100 to 199 bytes"""
        return b''.join(b'X=' + b'x' * (w - 3) + b'\n' for w in [100] * (n // 100 - 1) + [100 + n % 100])

    files[CONFIG] = config % grown(1000)
    q.tap('Import Settings')
    room = 32767 - len(files[CONFIG]) + 1000
    for over in (1, 60):
        files[CONFIG] = config % grown(room + over)
        before = files.copy()
        q.tap('Import Settings')
        assert said[-1] == 'Could not import settings' and files == before
    files[CONFIG] = config % grown(room)
    q.tap('Import Settings')
    assert len(files[CONFIG]) == 32767 and grown(room) in files[CONFIG] and b'TIMETITLE=2\n' in files[CONFIG]
    assert len(q.fw.calls('stock_reboot_trampoline')) == 2


def test_the_most_theme_choices_a_backup_holds_and_one_more(saved):
    q, said = saved
    files = q.flash.files
    choices = [b'BLUR_4_t%d=1\n' % n for n in range(3277)]
    files[CONFIG] = PREFS.replace(b'[IPOD]', b'DSEDIRECT=5\n' + b''.join(choices) + b'[IPOD]')
    before = files.copy()
    q.tap('Export Settings')
    assert said[-1] == 'Could not export settings' and files == before
    files[CONFIG] = PREFS.replace(b'[IPOD]', b'DSEDIRECT=5\n' + b''.join(choices[:-1]) + b'[IPOD]')
    q.tap('Export Settings')
    assert said[-1] == 'Settings saved to SD card'
    before, prompts = files.copy(), q.dialogs.count(CONFIRM)
    q.tap('Import Settings')  # a sound backup, but more than config.ini may hold
    assert q.dialogs.count(CONFIRM) == prompts + 1 and said[-1] == 'Could not import settings' and files == before


def test_an_older_backup_claiming_more_theme_choices_than_fit_is_refused(saved):
    q, said = saved
    files = q.flash.files
    layouts, _, sums = backup_options(q)
    # 113 settings and 3,277 choices are as many bytes as the most this version writes: only the count is wrong
    body = bytes(113 * 2) + struct.pack('<H', 3277) + b''.join(struct.pack('<BB16s', 4, 1, b't%d' % n) for n in range(3277))
    files[BACKUP] = b'Q2S1' + struct.pack('<I', fnv1a(body, sums[list(layouts).index(113)])) + body
    before = files.copy()
    q.tap('Import Settings')
    assert said[-1] == 'No valid settings backup' and files == before and CONFIRM not in q.dialogs


@pytest.mark.parametrize('action, path, fault, words', [
    ('Import', BACKUP, 'open', 'No valid settings backup'), ('Import', BACKUP, 'close', 'No valid settings backup'),
    ('Import', CONFIG, 'open', 'Could not import settings'), ('Import', CONFIG, 'close', 'Could not import settings'),
    ('Export', CONFIG, 'open', 'Could not export settings'), ('Export', CONFIG, 'close', 'Could not export settings'),
    ('Export', BACKUP + '.tmp', 'open', 'Could not export settings')])
def test_a_file_that_fails_to_open_or_close_for_reading_changes_nothing(saved, action, path, fault, words):
    q, said = saved
    files = q.flash.files
    files[CONFIG] = PREFS.replace(b'THEME=1', b'THEME=2')
    before, hits = files.copy(), []

    def fopen(name, mode, *_):
        if fault == 'open' and C.string_at(name).decode() == path and C.string_at(mode)[:1] == b'r':
            hits.append(path)
            return 0
        return q.disk.fopen(name, mode)

    def fclose(f, *_):
        name, _, written = q.disk.open[f]
        result = q.disk.fclose(f)
        if fault == 'close' and name == path and written is None:
            hits.append(path)
            return -1
        return result

    q.fw.mock('fw_fopen', fopen)
    q.fw.mock('fw_fclose', fclose)
    q.tap(action + ' Settings')
    assert hits == [path] and said[-1] == words
    assert files == before and not q.disk.open and not q.fw.calls('stock_reboot_trampoline')


def test_a_backup_the_card_cannot_look_up_is_not_replaced_unasked(saved):
    q, said = saved
    files = q.flash.files
    files[CONFIG] = PREFS.replace(b'THEME=1', b'THEME=2')
    before = files.copy()

    def access(path, *_):
        q.disk.errno()[0] = 5  # EIO
        return -1

    q.fw.mock('fw_access', access)
    q.tap('Export Settings')
    assert said[-1] == 'Could not export settings' and files == before and CONFIRM not in q.dialogs


@pytest.mark.parametrize('action', ['Export Settings', 'Import Settings'])
def test_a_card_lent_to_a_computer_is_unavailable_before_any_question(saved, action):
    q, said = saved
    files = q.flash.files
    before = files.copy()
    q.var('g_usblink_status').value = 2
    q.tap(action)
    assert said[-1] == 'SD card unavailable' and files == before and CONFIRM not in q.dialogs
    assert not q.fw.calls('stock_reboot_trampoline')
