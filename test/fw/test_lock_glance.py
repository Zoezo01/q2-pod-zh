"""lock_glance.c (docs/internals.md#lock-screen): the Lock Screen's At a Glance layout on stock's lock window, in
the theme's own look: what it shows and when, Background's ground behind the song, slide to unlock, its Style row and Wheel Unlocks,
the knob under a finger and the unlock through stock's handler, and the clock's hold that flips the view."""
import ctypes as C

import pytest

from conftest import O, Config, Deques, block, rgba
from test_bidi import bidi, word  # noqa: F401 (word: stock's visual copy)
from test_card_theme import DST, card, theme_file  # noqa: F401 (card: fixture)
from test_lockscreen import WALLS, AURORA, Bitmaps, Window, draws, handlers, readable
from test_upnext import Low
from test_language import COPY, lang, lines  # noqa: F401  (lang: the fixture)
from test_nav_loop import Clock
from test_nav_painters import style_ink

THEMES = ['0', '1', '2', '3']  # THEME's stored values: Minimal, Classic, Modern, Classic Modern
STOCK = ('img_screensaver', 'view_timeinfo', 'clock_time', 'clock_date', 'label_battery', 'img_battery', 'pgbar_battery',
         'view_shade', 'view_playinfo', 'img_playcover', 'scrlabel_title', 'scrlabel_artist', 'img_slide')
HIDDEN = ('view_timeinfo', 'clock_time', 'clock_date', 'label_battery', 'img_battery', 'pgbar_battery', 'view_shade', 'img_slide')
ADDED = ('album', 'place', 'count', 'time', 'ampm', 'day', 'date', 'battery', 'words')  # the labels it adds, in the order it makes them
VIEWS = ('slider', 'veil')  # and its views
EVT_DESTROY = O['EVT_DESTROY']
RET_OK, RET_REPEAT = 0, 8


@pytest.fixture
def now(fw):
    """The local time: minute, hour, day of the month, month (0 January), weekday (0 Sunday); None: unreadable."""
    state = {'tm': (5, 7, 1, 0, 4)}  # Thursday, January 1, 7:05

    def local(_, out, *__):
        for off, v in zip((4, 8, 12, 16, 24), state['tm']):
            C.c_int.from_address(out + off).value = v
        return out
    fw.mock('fw_time', lambda *_: -1 if state['tm'] is None else 1700000000)
    fw.mock('fw_localtime_r', local)
    return state


class Glance:
    """At a Glance's lock window: stock's widgets by name (test_lockscreen's Window), the labels it adds named as
    ADDED, and the queue: `queue` songs, at `pos`, each on `album` (its record's own tag: the player has parsed no
    other file's)."""
    def __init__(self, fw, mcl, picture=b'screensaver_default', theme='0', queue=0, pos=0, album=b'Blue Train',
                 played=(65, 200), lit=1, info=1, **config):
        self.fw, self.mcl, self.low = fw, mcl, Low()
        Config(fw, LOCKLAYOUT='1', THEME=theme, **config)
        fw.var('fw_ctx_g_screensaver_picture', C.c_char * 256).value = picture
        fw.var('g_backlight_status', C.c_ubyte).value = lit
        self.timers = Timers(fw)
        self.deques, self.album = Deques(fw), album
        self.queue(queue, pos)
        self.played = played
        fw.mock('player_playtime_and_length', self.play_time)
        fw.mock('stock_saver_trampoline', lambda *_: 31)
        self.win = Window(fw, STOCK)
        self.shown = {}  # what widget_set_visible set; every widget is shown until then
        fw.mock('widget_set_visible', lambda w, v, *_: self.shown.__setitem__(w, v))
        fw.mock('widget_get_visible', lambda w, *_: self.shown.get(w, 1))
        if not info:  # Time show off: stock's init hid its clocks' view
            self.shown[self.win['view_timeinfo']] = 0
        self.made, self.views = 0, {}
        fw.mock('hscroll_label_create', lambda *_: self.new())
        fw.mock('widget_factory_create_widget', lambda f, kind, parent, x, y, w, *_: self.view(C.string_at(kind), x, y, w))
        self.texts, self.wide = {}, {}
        fw.mock('widget_set_text_utf8', lambda w, s, *_: self.texts.__setitem__(w, C.string_at(s).decode()))
        fw.mock('widget_get_text_utf8', self.get_text)
        fw.mock('widget_get_text', self.get_wide)
        assert fw.fn('lockscreen_init', C.c_int, C.c_void_p, C.c_void_p)(0x7700, 0x7800) == 31

    def queue(self, n, pos=0):
        self.records = [block(self.fw, size=0x60) for _ in range(n)]
        for r in self.records:
            self.tag(r, self.album)
        self.fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = self.deques.new(self.records) if n else 0
        self.mcl.pos = pos

    def tag(self, record, album):
        """record's REC_ALBUM: a 4-byte cell, as on the Q2, the empty REC_ARTIST after it (P() reads 8 here)."""
        C.c_uint.from_address(record + O['REC_ALBUM']).value = self.low.take(album + b'\0')

    def path(self, record, path):
        """record's REC_PATH, its REC_TITLE cell after it empty."""
        C.c_uint.from_address(record + O['REC_PATH']).value = self.low.take(path + b'\0')

    def play_time(self, sec, total, *_):
        C.c_int.from_address(sec).value, C.c_int.from_address(total).value = self.played

    def get_text(self, w, out, n, *_):
        s = self.texts.get(w, '').encode()[:n - 1] + b'\0'
        C.memmove(out, s, len(s))
        return 0

    def get_wide(self, w, *_):
        text = self.texts.get(w, '')
        self.wide[w] = (C.c_uint * (len(text) + 1))(*map(ord, text), 0)
        return C.addressof(self.wide[w])

    def new(self):
        name = ADDED[self.made] if self.made < len(ADDED) else f'label{self.made}'
        self.made += 1
        return self.win.add(name, 10, 10)

    def view(self, kind, x, y, w):
        """widget_factory_create_widget's view, named by VIEWS in turn; its x, y and width (its height is past
        the six registers a mock sees)."""
        assert kind == b'view'
        name = VIEWS[len(self.views)]
        self.views[name] = (x, y, w)
        return self.win.add(name, w, 48)

    def __getitem__(self, name):
        return self.win[name]

    def boxes(self):
        """Each widget's last box, by name."""
        return {name: args[:4] for name, args in self.win.calls('widget_move_resize')}

    def text(self, name):
        return self.texts.get(self.win[name])


class Timers:
    """timer_add's timers, each its own id from 1: (id, fn, ms) as added; timer_remove's ids."""
    def __init__(self, fw):
        self.added, self.removed = [], []
        fw.mock('timer_add', lambda fn, ctx, ms, *_: self.added.append((len(self.added) + 1, fn, ms)) or len(self.added))
        fw.mock('timer_remove', lambda i, *_: self.removed.append(i))

    def of(self, fw, name):
        """The ids added for lock_glance's static `name`, in order."""
        at = C.cast(getattr(fw.lib, f'lock_glance__{name}'), C.c_void_p).value
        return [i for i, fn, _ in self.added if fn == at]


def tick(fw):
    """lock_glance's one-second look, run once: what it answers."""
    return fw.fn('lock_glance__tick', C.c_int, C.c_void_p)(0)


def shine(fw):
    """The shine's step, run once."""
    return fw.fn('lock_glance__shine', C.c_int, C.c_void_p)(0)


def poll(fw):
    fw.fn('info_poll', None)()


class Lcd:
    """A canvas with its LCD, and the boxes fill_box fills: their rects, and their colours as they reach the screen
    (after ui_ink), and radius."""
    def __init__(self, fw):
        self.canvas = block(fw, size=0x100)
        self.lcd = block(fw, size=0x200)
        C.c_void_p.from_address(self.canvas + O['CANVAS_LCD']).value = self.lcd
        self.boxes, self.texts, self.clips, self.inks = [], [], [], []
        fw.mock('canvas_fill_rounded_rect', lambda c, r, g, color, radius, *_: self.boxes.append(
            (tuple((C.c_int * 4).from_address(r)), C.c_uint.from_address(color).value, radius)) and 0)
        fw.mock('canvas_get_clip_rect', lambda c, r, *_: C.memmove(r, (C.c_int * 4)(0, 0, 375, 320), 16) and 0)
        fw.mock('canvas_set_clip_rect', lambda c, r, *_: self.clips.append(tuple((C.c_int * 4).from_address(r))))
        fw.mock('canvas_measure_text', lambda *_: 150.0)
        fw.mock('canvas_set_text_color', lambda c, color, *_: self.inks.append(color & 0xffffffff))
        fw.mock('canvas_draw_text', lambda c, s, n, x, y, *_: self.texts.append(
            (''.join(map(chr, (C.c_uint * n).from_address(s))), x, y, self.inks[-1] if self.inks else None)))

    def paint(self, fw, w):
        fw.fn('lockscreen_paint', None, C.c_void_p, C.c_void_p)(w, self.canvas)


# What it shows.

WANT = {'view_playinfo': (0, 76, 375, 150), 'img_playcover': (36, 8, 124, 124), 'scrlabel_title': (174, 12, 165, 26),
        'scrlabel_artist': (174, 38, 165, 22), 'album': (174, 60, 165, 22), 'place': (174, 104, 90, 22),
        'count': (249, 104, 90, 22), 'day': (169, 25, 170, 20), 'date': (169, 44, 170, 20), 'battery': (169, 6, 170, 20)}


@pytest.mark.parametrize('theme', THEMES)
def test_every_theme_lays_the_window_out_alike(fw, mcl, now, theme):
    g = Glance(fw, mcl, theme=theme, queue=3, pos=1)
    boxes = g.boxes()
    assert {k: boxes[k] for k in WANT} == WANT and boxes['time'][:2] == (36, 16)
    assert g.views['slider'] == (36, 234, 303)


@pytest.mark.parametrize('theme', THEMES)
def test_stock_s_clocks_battery_shade_and_hint_hide(fw, mcl, now, theme):
    g = Glance(fw, mcl, theme=theme)
    hidden = {name for name, args in g.win.calls('widget_set_visible') if args[0] == 0}
    assert set(HIDDEN) <= hidden and 'img_screensaver' not in hidden


def test_the_song_s_lines_and_the_clock(fw, mcl, now):
    g = Glance(fw, mcl, queue=3, pos=1, played=(65, 200))
    assert (g.text('album'), g.text('place'), g.text('count')) == ('Blue Train', '1:05 / 3:20', '2 of 3')
    assert (g.text('time'), g.text('ampm'), g.text('day'), g.text('date')) == ('7:05', 'AM', 'Thursday', 'Jan 1')
    assert g.text('words') == 'slide to unlock'


def test_a_queue_lost_while_updating_the_song_clears_the_album_and_count(fw, mcl, now):
    g = Glance(fw, mcl, queue=1)
    assert g.text('album') and g.text('count')
    g.queue(0)
    g.played = (-1, -1)
    fw.fn('lock_glance__song_lines', None)()
    assert (g.text('album'), g.text('count'), g.text('place')) == ('', '', '0:00 / 0:00')


def test_the_lock_screens_count_under_the_shuffle_button_is_the_songs_heard(fw, mcl, now):
    mcl.mode, mcl.type = 2, 0xf001
    g = Glance(fw, mcl, queue=3, pos=1)
    assert g.text('count') == '1 of 3'
    mcl.pos = 0
    tick(fw)
    assert g.text('count') == '2 of 3'
    mcl.mode = 3  # Shuffle off: its place in the queue
    tick(fw)
    assert g.text('count') == '1 of 3'


@pytest.mark.parametrize('hour, twelve, day', [(0, ('12:05', 'AM'), '0:05'), (11, ('11:05', 'AM'), '11:05'), (12, ('12:05', 'PM'), '12:05'),
                                               (18, ('6:05', 'PM'), '18:05')])
@pytest.mark.parametrize('queue', [0, 1])  # the large clock, and the small one over a song
def test_the_clock_follows_the_24_hour_setting(fw, mcl, now, queue, hour, twelve, day):
    now['tm'] = (5, hour, 1, 0, 4)
    g = Glance(fw, mcl, queue=queue)
    assert (g.text('time'), g.text('ampm')) == twelve
    fw.var('g_time24h_flag', C.c_ubyte).value = 1
    g = Glance(fw, mcl, queue=queue)
    assert (g.text('time'), g.text('ampm')) == (day, '')


def test_a_cue_track_s_time_is_its_own_not_its_file_s(fw, mcl, now):
    """Now Playing's times (player_playtime_and_length): mclGetPlayTime's place in the file, less the CUE track's start."""
    def in_the_file(sec, total, *_):
        C.c_int.from_address(sec).value, C.c_int.from_address(total).value = 1805, 2400
    fw.mock('mclGetPlayTime', in_the_file)
    assert Glance(fw, mcl, queue=1, played=(5, 220)).text('place') == '0:05 / 3:40'


def test_the_album_is_written_again_only_when_it_changes(fw, mcl, now):
    g = Glance(fw, mcl, queue=2)
    writes = lambda: [args for _, args in fw.calls('widget_set_text_utf8') if args[0] == g['album']]
    for _ in range(3):
        assert tick(fw) == RET_REPEAT
    assert len(writes()) == 1
    g.tag(g.records[0], b'Giant Steps')
    tick(fw)
    assert len(writes()) == 2 and g.text('album') == 'Giant Steps'


def test_a_new_song_s_title_and_artist_reach_the_lock_window(fw, mcl, now):
    """Stock writes them only as the window opens: a skip under it kept the last song's (lockscreen.c lock_titles)."""
    g = Glance(fw, mcl, queue=2)
    fw.var('g_lockscreen_pageflag', C.c_ubyte).value = 1
    fw.mock('window_manager_get_top_window', lambda *_: 0x7700)
    name, artist = fw.var('fw_ctx_g_song_name', C.c_char * 512), fw.var('fw_ctx_g_song_artist', C.c_char * 256)
    writes = lambda: [args for _, args in fw.calls('widget_set_text_utf8') if args[0] in (g['scrlabel_title'], g['scrlabel_artist'])]
    name.value, artist.value = b'So What', b'Miles Davis'
    poll(fw)
    assert (g.text('scrlabel_title'), g.text('scrlabel_artist')) == ('So What', 'Miles Davis')
    poll(fw)
    assert len(writes()) == 2  # once a song
    name.value = b'Freddie Freeloader'
    poll(fw)
    assert g.text('scrlabel_title') == 'Freddie Freeloader' and len(writes()) == 3
    fw.var('g_backlight_status', C.c_ubyte).value = 0
    name.value = b'Blue in Green'
    poll(fw)
    assert g.text('scrlabel_title') == 'Freddie Freeloader'  # dark: at the next lit pass


def test_time_show_off_leaves_the_clock_out(fw, mcl, now):
    """Stock's init hid view_timeinfo for Time show off: no time, AM, weekday or date."""
    g = Glance(fw, mcl, queue=1, info=0)
    assert (g.text('time'), g.text('ampm'), g.text('day'), g.text('date')) == ('', '', '', '')


def test_time_show_off_leaves_the_large_clock_out_too(fw, mcl, now):
    g = Glance(fw, mcl, info=0)
    assert [g.text(name) for name in ('time', 'ampm', 'day', 'date')] == [''] * 4


def test_no_queue_and_no_picture_is_the_large_clock(fw, mcl, now):
    g = Glance(fw, mcl)
    assert g.boxes()['time'][1] == 50 and g.text('day') == 'Thursday, Jan 1' and g.text('date') == ''
    assert ('view_playinfo', 1) not in [(n, a[0]) for n, a in g.win.calls('widget_set_visible')]


def test_a_clock_that_can_t_be_read_shows_dashes(fw, mcl, now):
    now['tm'] = None
    g = Glance(fw, mcl, queue=1)
    assert (g.text('time'), g.text('ampm'), g.text('day'), g.text('date')) == ('--:--', '', '', '')


@pytest.mark.parametrize('battery, shown', [('0', 0), ('1', 1)])
def test_the_battery_percent_follows_the_battery_setting(fw, mcl, now, battery, shown):
    """Stock's percent, which it writes in its hidden view_timeinfo, shows over the weekday; Battery: Icon hides it."""
    g = Glance(fw, mcl, queue=1, BATTERY=battery)
    g.texts[g['label_battery']] = '85%'
    tick(fw)
    assert g.text('battery') == '85%'
    assert [a[0] for n, a in g.win.calls('widget_set_visible') if n == 'battery'][-1] == shown


@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('queue, alpha', [(1, 209), (0, 220)])  # beside the small clock, under the large one
@pytest.mark.parametrize('light', ['0', '1'])
def test_the_battery_percent_is_the_bar_s_charging_colour_while_the_bar_shows_charging(fw, mcl, now, st, theme, queue,
                                                                                       alpha, light):
    """As stock's style lookup answers it while the label paints, at its own alpha in either half: the bar's charging
    colour while the bar shows charging, kept past the next minute's layout, and the labels' ink after. A second
    with nothing new writes nothing."""
    g = Glance(fw, mcl, theme=theme, queue=queue, BATTERY='1', LIGHT=light)
    readable(fw, g.win)
    icon, bar_icon, bar_pct = C.create_string_buffer(b'bar_battery', 16), g.win.add('bar_icon'), g.win.add('bar_pct')
    st('bar_icon', C.c_void_p).value, st('bar_pct', C.c_void_p).value = bar_icon, bar_pct
    g.texts[bar_pct] = '88%'
    fw.mock('widget_get_prop_str', lambda w, key, default, *_:
            C.addressof(icon) if w == bar_icon and C.string_at(key) == b'image' else default)

    def inks():
        """The percent's colours written in one second, and as the last reaches the screen."""
        mark = len(g.win.set)
        tick(fw)
        written = [v & 0xffffffff for kind, at, k, v in g.win.set[mark:]
                   if at == g['battery'] and k == 'style:normal:text_color']
        st('paint_w', C.c_void_p).value = g['battery']
        last = g.win.props('widget_set_prop_int', 'battery')['style:normal:text_color'] & 0xffffffff
        return written, style_ink(fw, last)
    white = rgba(fw.fn('flip_if', C.c_uint, C.c_int, C.c_uint)(int(light), 0xffffff), alpha)
    green = rgba(O['BATT_CHARGE_RGB'], alpha)
    assert inks()[1] == white
    icon.value = b'bar_charge'
    assert inks() == ([green], green)
    assert inks() == ([], green)
    now['tm'] = (6, 7, 1, 0, 4)  # 7:06: the clock laid out again, the percent written white first
    written, shown = inks()
    assert len(written) > 1 and written[-1] == green and shown == green
    icon.value = b'bar_battery'
    assert inks() == ([alpha << 24 | 0xffffff], white)


def test_a_paint_of_another_widget_is_not_its(fw, mcl, now):
    g = Glance(fw, mcl, queue=1)
    lcd = Lcd(fw)
    lcd.paint(fw, g['view_playinfo'])
    lcd.paint(fw, 0)
    assert lcd.boxes == []


def test_the_picture_s_end_forgets_the_window(fw, mcl, now):
    g = Glance(fw, mcl, queue=1)
    (_, forget), = [h for h in handlers(fw, EVT_DESTROY) if h[0] == g['img_screensaver']][-1:]
    assert forget() == 0
    lcd = Lcd(fw)
    lcd.paint(fw, g['img_screensaver'])
    assert lcd.boxes == [] and tick(fw) == RET_OK


@pytest.mark.parametrize('layout', [None, '0'])
def test_default_adds_nothing(fw, layout):
    """Layout Default (no LOCKLAYOUT, or 0) is stock's lock window as it was: nothing of At a Glance's, no touch."""
    Config(fw, **({'LOCKLAYOUT': layout} if layout else {}))
    fw.var('fw_ctx_g_screensaver_picture', C.c_char * 256).value = b'screensaver_default'
    fw.mock('stock_saver_trampoline', lambda *_: 31)
    Window(fw, STOCK)
    fw.fn('lockscreen_init', C.c_int, C.c_void_p, C.c_void_p)(0x7700, 0x7800)
    assert fw.calls('hscroll_label_create') == [] and fw.calls('widget_factory_create_widget') == []
    fronted(fw)
    assert touch(fw, DOWN, KNOB_X + 10, 250) == 0 and wheel(fw) == 0


# The ground behind the song: Background.

class Cover:
    """img_playcover's image as stock loaded it: its name, and the picture widget_load_image gives, w x h RGBA8888
    of one colour. Loads and stock's cache's unloads are counted; ok False: the load fails."""
    def __init__(self, fw, w=16, h=16, rgb=(200, 100, 50)):
        self.name, self.ok, self.loads, self.unloads = C.create_string_buffer(b'file:///tmp/cover.jpg'), True, 0, 0
        self.w, self.h = w, h
        self.pixels = (C.c_ubyte * (w * h * 4))(*([*rgb, 255] * (w * h)))
        fw.mock('widget_get_prop_str', lambda w_, key, d, *_: C.addressof(self.name) if C.string_at(key) == b'image' else d)
        fw.mock('widget_load_image', self.load)
        fw.mock('image_manager_unload_bitmap_by_name', lambda m, n, *_: setattr(self, 'unloads', self.unloads + 1))
        fw.mock('bitmap_lock_buffer_for_read', lambda bm, *_: C.addressof(self.pixels))

    def load(self, w, name, bitmap, *_):
        self.loads += 1
        if not self.ok:
            return -1
        C.c_uint.from_address(bitmap).value, C.c_uint.from_address(bitmap + 4).value = self.w, self.h
        C.c_ushort.from_address(bitmap + 14).value = 1  # RGBA8888
        return 0


def cover_window(fw, mcl, cover, **kw):
    bitmaps = Bitmaps(fw)
    made = bitmaps.made
    fw.mock('bitmap_get_line_length', lambda bm, *_: made[bm][2] if bm in made else cover.w * 4)
    fw.mock('fw___xstat', lambda *_: -1)  # the player's cover file: none, not the host's, another test may write it
    return bitmaps, Glance(fw, mcl, **{'queue': 1, **kw})


DARK_TONE = rgba(200 * 3 // 8 << 16 | 100 * 3 // 8 << 8 | 50 * 3 // 8)  # the cover's colour darkened to 3/8


def ground(fw, g):
    lcd = Lcd(fw)
    seen = draws(fw)
    lcd.paint(fw, g['img_screensaver'])
    return seen, lcd.boxes


@pytest.mark.parametrize('theme', THEMES)
def test_cover_colour_is_the_cover_s_average_darkened(fw, mcl, now, theme):
    cover = Cover(fw)
    bitmaps, g = cover_window(fw, mcl, cover, theme=theme)
    assert bitmaps.made == {} and (cover.loads, cover.unloads) == (1, 1)  # no blur bitmap made
    assert ground(fw, g) == ([], [((0, 0, 375, 320), DARK_TONE, 0)])


def test_plain_is_the_theme_s_own_ground(fw, mcl, now):
    cover = Cover(fw)
    _, g = cover_window(fw, mcl, cover, LOCKGROUND='1')
    assert cover.loads == 0 and ground(fw, g) == ([], [((0, 0, 375, 320), rgba(0), 0)])


def tile(pixels):
    """What a 4 x 4 tile of the dithered ground looks like from a distance: its mean, 0xAABBGGRR as the flat colours."""
    px = [pixels[y][x] for y in range(4) for x in range(4)]
    return sum((sum(p >> s & 255 for p in px) + 8) // 16 << s for s in (0, 8, 16, 24))


def near(a, b):
    return max(abs((a >> s & 255) - (b >> s & 255)) for s in (0, 8, 16, 24)) <= 1


def test_blurred_cover_makes_its_bitmap_only_then_and_frees_it_with_the_window(fw, mcl, now):
    cover = Cover(fw)
    bitmaps, g = cover_window(fw, mcl, cover, LOCKGROUND='2')
    blur, = bitmaps.made
    assert bitmaps.made[blur][:2] == (375, 320) and bitmaps.opaque(blur)
    rows = bitmaps.pixels(blur)  # toned as the flat colour
    assert all(near(tile([row[x:x + 4] for row in rows[y:y + 4]]), DARK_TONE) for y in range(0, 320, 40) for x in range(0, 372, 31))
    seen, boxes = ground(fw, g)
    assert seen == [(blur, (0, 0, 375, 320), (0, 0, 375, 320))] and boxes == []
    (_, forget), = [h for h in handlers(fw, EVT_DESTROY) if h[0] == g['img_screensaver']][-1:]
    forget()
    assert bitmaps.destroyed == [blur]


def test_light_mode_tints_the_cover_pale(fw, mcl, now):
    cover = Cover(fw)
    _, g = cover_window(fw, mcl, cover, LIGHT='1')
    paper = fw.fn('flat_page', C.c_uint)()
    want = sum(((v + 3 * (paper >> s & 255)) // 4) << s for v, s in ((200, 16), (100, 8), (50, 0)))
    assert ground(fw, g)[1] == [((0, 0, 375, 320), rgba(want), 0)]


INKS = {'scrlabel_title': 255, 'scrlabel_artist': 255, 'album': 209, 'place': 209, 'count': 209, 'time': 255, 'ampm': 255,
        'day': 255, 'date': 255, 'battery': 209}  # each label's alpha beside the small clock


@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('background, queue', [('0', 1), ('1', 1), ('2', 1), ('1', 0)])
@pytest.mark.parametrize('light', ['0', '1'])
def test_every_label_is_the_slider_s_ink_and_reads_on_its_ground(fw, mcl, now, st, theme, background, queue, light):
    """Each label's stored colour as stock's style lookup answers it while the label paints (ringnav_style_color):
    white on the dark half's ground, the theme's own ink on Light Mode's pale one, on each of Background's grounds
    behind the song and, with no queue, round the large clock."""
    bitmaps, g = cover_window(fw, mcl, Cover(fw), theme=theme, queue=queue, LOCKGROUND=background, LIGHT=light)
    seen, boxes = ground(fw, g)
    under = tile(bitmaps.pixels(seen[0][0])) if seen else boxes[0][1]
    ink = fw.fn('flip_if', C.c_uint, C.c_int, C.c_uint)(int(light), 0xffffff)
    want = {**INKS, **({} if queue else {'day': 220, 'battery': 220})}
    drawn = {}
    for name in want:
        st('paint_w', C.c_void_p).value = g[name]
        drawn[name] = style_ink(fw, g.win.props('widget_set_prop_int', name)['style:normal:text_color'] & 0xffffffff)
    assert drawn == {name: rgba(ink, a) for name, a in want.items()}
    bright = lambda c: sum(c >> s & 255 for s in (0, 8, 16))
    assert abs(bright(ink) - bright(under)) > 3 * 0x60


@pytest.mark.parametrize('background', ['0', '2'])
@pytest.mark.parametrize('light', [0, 1])
def test_the_half_turning_under_the_window_tones_the_ground_again(fw, mcl, now, st, background, light):
    """The half turns (Light Mode's Auto, at 7:00 or 19:00) with the window up, its song and cover the same: the next
    look samples the ground again, toned for the new half, and repaints, so a label's ink, the hook's for that half,
    still reads on it."""
    cover = Cover(fw)
    bitmaps, g = cover_window(fw, mcl, cover, LOCKGROUND=background, LIGHT=str(1 - light))
    tick(fw)
    loads, paints = cover.loads, len(fw.calls('widget_invalidate_force'))
    st('light').value = light
    tick(fw)
    assert cover.loads == loads + 1 and len(fw.calls('widget_invalidate_force')) == paints + 1
    seen, boxes = ground(fw, g)
    under = tile(bitmaps.pixels(seen[0][0])) if seen else boxes[0][1]
    paper = fw.fn('flat_page', C.c_uint)()
    tint = sum(((v + 3 * (paper >> s & 255)) // 4) << s for v, s in ((200, 16), (100, 8), (50, 0)))
    assert near(under, rgba(tint) if light else DARK_TONE)
    st('paint_w', C.c_void_p).value = g['time']
    ink = style_ink(fw, g.win.props('widget_set_prop_int', 'time')['style:normal:text_color'] & 0xffffffff)
    bright = lambda c: sum(c >> s & 255 for s in (0, 8, 16))
    assert abs(bright(ink) - bright(under)) > 3 * 0x60
    tick(fw)
    assert cover.loads == loads + 1  # the same half: kept


def test_a_cover_that_can_t_be_read_is_the_plain_ground_and_not_read_again(fw, mcl, now):
    cover = Cover(fw)
    cover.ok = False
    _, g = cover_window(fw, mcl, cover)
    for _ in range(3):
        tick(fw)
    assert cover.loads == 1 and ground(fw, g)[1] == [((0, 0, 375, 320), rgba(0), 0)]


def test_the_ground_follows_the_playing_song_and_stock_s_new_cover(fw, mcl, now):
    cover = Cover(fw)
    _, g = cover_window(fw, mcl, cover, queue=2)
    g.path(g.records[0], b'/mnt/mmc/a.flac')
    g.path(g.records[1], b'/mnt/mmc/b.flac')
    url = fw.var('fw_ctx_g_lastcover_url', C.c_char * 1024)
    url.value = b'/mnt/mmc/a.flac'
    fw.var('g_playcover_type', C.c_ubyte).value = 1  # an embedded cover
    tick(fw)
    loads = cover.loads
    tick(fw)
    assert cover.loads == loads  # the same song: kept
    mcl.pos, url.value = 1, b'/mnt/mmc/b.flac'
    tick(fw)
    assert cover.loads == loads + 1
    fw.mock('stock_savercover_trampoline', lambda *_: 12)
    assert fw.fn('lockscreen_cover', C.c_int, C.c_void_p)(0x7700) == 12 and cover.loads == loads + 2


def test_a_song_whose_cover_is_still_being_parsed_keeps_the_last_ground(fw, mcl, now):
    cover = Cover(fw)
    _, g = cover_window(fw, mcl, cover, queue=2)
    g.path(g.records[0], b'/mnt/mmc/a.flac')
    g.path(g.records[1], b'/mnt/mmc/b.flac')
    url = fw.var('fw_ctx_g_lastcover_url', C.c_char * 1024)
    url.value = b'/mnt/mmc/a.flac'
    fw.var('g_playcover_type', C.c_ubyte).value = 1
    tick(fw)
    loads, ground_a = cover.loads, ground(fw, g)
    mcl.pos, cover.ok = 1, False
    fw.var('g_playcover_type', C.c_ubyte).value = 0  # stock is parsing B's cover: no key yet
    tick(fw)
    assert cover.loads == loads and ground(fw, g) == ground_a
    cover.ok, url.value = True, b'/mnt/mmc/b.flac'
    fw.var('g_playcover_type', C.c_ubyte).value = 1
    fw.mock('stock_savercover_trampoline', lambda *_: 12)
    assert fw.fn('lockscreen_cover', C.c_int, C.c_void_p)(0x7700) == 12 and cover.loads == loads + 1


def test_no_queue_reads_no_cover(fw, mcl, now):
    cover = Cover(fw)
    bitmaps, _ = cover_window(fw, mcl, cover, queue=0)
    assert cover.loads == 0 and bitmaps.made == {}


@pytest.mark.parametrize('light', ['0', '1'])
def test_a_picture_has_a_flat_band_behind_the_clock(fw, mcl, now, light):
    Bitmaps(fw)
    g = Glance(fw, mcl, picture=WALLS[AURORA], LIGHT=light)
    paper = fw.fn('flat_page', C.c_uint)()
    seen, boxes = ground(fw, g)
    assert len(seen) == 1 and boxes == [((0, 0, 375, 88), rgba(paper, 200 if light == '1' else 88), 0)]


@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('info, battery, band', [(1, '1', 88), (0, '1', 32), (0, '0', 0)])
def test_show_time_off_keeps_the_band_only_as_tall_as_the_battery_line(fw, mcl, now, theme, info, battery, band):
    """Show Time on: the band as before. Off: only the battery percent's line, with as much room under it as above
    it (6 px each), or no band when the percent isn't shown."""
    Bitmaps(fw)
    g = Glance(fw, mcl, picture=WALLS[AURORA], theme=theme, info=info, BATTERY=battery, LIGHT='0')
    paper = fw.fn('flat_page', C.c_uint)()
    seen, boxes = ground(fw, g)
    assert len(seen) == 1 and boxes == ([((0, 0, 375, band), rgba(paper, 88), 0)] if band else [])


# Slide to unlock: flat in every theme; Classic has a grey slider with a shine over the words.

WORDS_X = 72 + (303 - 72 - 4 - 150) // 2  # right of the knob's rest, the words 150 px wide (canvas_measure_text)


@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('light', ['0', '1'])
def test_the_slider_is_flat_in_the_theme_s_ink_and_on_colour(fw, mcl, now, theme, light):
    g = Glance(fw, mcl, theme=theme, queue=1, LIGHT=light)
    ink = fw.fn('flip_if', C.c_uint, C.c_int, C.c_uint)(int(light), 0xffffff)
    on = fw.fn('flat_on', C.c_uint)()
    lcd = Lcd(fw)
    lcd.paint(fw, g['slider'])
    assert lcd.boxes[:2] == [((0, 0, 303, 48), rgba(ink, 0x30), 24), ((4, 4, 66, 40), rgba(on), 20)]
    assert all(radius == 0 for _, _, radius in lcd.boxes[2:])  # the arrow: a shaft and a head
    assert lcd.texts[0] == ('slide to unlock', WORDS_X, 12, rgba(ink, 140))
    assert not fw.fn('ui_ink_raw', C.c_uint, C.c_uint)(0)  # put back after the paint


@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('saved', [None, '0', '1', '2', '3'])
def test_classic_slider_is_off_until_set_and_alike_in_every_theme(fw, mcl, now, theme, saved):
    g = Glance(fw, mcl, theme=theme, queue=1, **({} if saved is None else {'LOCKSLIDER': saved}))
    assert len(g.timers.of(fw, 'shine')) == (saved in ('1', '3'))  # Glass shines too


@pytest.mark.parametrize('theme', THEMES)
@pytest.mark.parametrize('light', ['0', '1'])
def test_classic_slider_is_the_grey_slider_in_every_theme_and_half(fw, mcl, now, theme, light):
    g = Glance(fw, mcl, theme=theme, queue=1, LIGHT=light, LOCKSLIDER='1')
    lcd = Lcd(fw)
    lcd.paint(fw, g['slider'])
    assert lcd.boxes[:6] == [((0, 0, 303, 48), rgba(0xffffff, 51), 11), ((1, 1, 301, 46), rgba(0, 48), 10),
                             ((4, 4, 66, 40), rgba(0x8a8a8a), 8), ((5, 5, 64, 38), rgba(0xf4f4f4), 7),
                             ((6, 24, 62, 18), rgba(0xd6d6d6), 6), ((6, 24, 62, 6), rgba(0xd6d6d6), 0)]
    assert lcd.texts[0][3] == rgba(0xffffff, 140) and lcd.boxes[6][1] == rgba(0x6b6b6b)


def test_the_shine_crosses_the_words_alone_in_three_bands(fw, mcl, now):
    g = Glance(fw, mcl, queue=1, LOCKSLIDER='1')
    ink = 0xffffff
    lcd = Lcd(fw)
    lcd.paint(fw, g['slider'])  # the words measured
    boxes = len(lcd.boxes)
    for _ in range(20):
        assert shine(fw) == RET_REPEAT  # 140 px on
    lcd = Lcd(fw)
    lcd.paint(fw, g['slider'])
    middle = WORDS_X - 60 + 140
    assert lcd.clips[0::2] == [(middle - w // 2, 0, w, 48) for w in (96, 60, 28)]
    assert [t[3] for t in lcd.texts] == [rgba(ink, a) for a in (140, 64, 80, 112)]
    assert len(lcd.boxes) == boxes  # nothing on the knob or the track


def test_the_shine_repaints_only_near_the_words(fw, mcl, now):
    g = Glance(fw, mcl, queue=1, LOCKSLIDER='1')
    Lcd(fw).paint(fw, g['slider'])
    painted = lambda: len([a for n, a in fw.calls() if n == 'widget_invalidate_force' and a[0] == g['slider']])
    for _ in range(40):  # past the words, 280 px on
        shine(fw)
    before = painted()
    shine(fw), shine(fw)
    assert painted() == before


@pytest.mark.parametrize('style, room', [('1', 72), ('3', 78)])
def test_the_shine_repaints_the_words_under_its_bands_alone(fw, mcl, now, style, room):
    """A step repaints from the bands' old left edge to their new right one, clipped to the words, not the slider."""
    parts: list[tuple[int, ...]] = []  # () for the whole slider
    Pills(fw)
    g = Glance(fw, mcl, queue=1, LOCKSLIDER=style)
    Screen(fw).paint(fw, g['slider'])
    fw.mock('widget_invalidate_force', lambda w, r, *_: parts.append(tuple((C.c_int * 4).from_address(r)) if r else ()))
    for _ in range(60):  # one run
        shine(fw)
    assert parts and () not in parts
    start = room + (303 - room - 4 - 150) // 2
    assert all(start <= x and x + w <= start + 150 and 0 < w <= 96 + 7 for x, _, w, _ in parts)
    assert min(x for x, *_ in parts) == start and max(x + w for x, _, w, _ in parts) == start + 150


# Glass (lock_glass.c).

class Screen(Lcd):
    """A canvas on the screen's own pixels, `paint` clipped to the whole of it or to `clip`."""
    def __init__(self, fw, rgb=0x808080, clip=(0, 0, 375, 320)):
        super().__init__(fw)
        self.px = (C.c_uint * (375 * 320))(*[0xff000000 | rgb] * (375 * 320))
        for name, value in (('LCD_W', 375), ('LCD_H', 320), ('LCD_FORMAT', O['LCD_BGRA8888']), ('LCD_LINE_LENGTH', 1500)):
            C.c_int.from_address(self.lcd + O[name]).value = value
        C.c_void_p.from_address(self.lcd + O['LCD_OFFLINE_FB']).value = C.addressof(self.px)
        fw.mock('canvas_get_clip_rect', lambda c, r, *_: C.memmove(r, (C.c_int * 4)(*clip), 16) and 0)


class Pills(Bitmaps):
    """Bitmaps, the glass's own in the screen's format."""
    def create(self, w, h, line, fmt, *_):
        assert fmt == (O['LCD_BGRA8888'] if (w, h) == (303, 48) else 1)
        return super().create(w, h, line, 1)


def channels(px):
    return [px >> s & 255 for s in (16, 8, 0)]


def test_the_glass_is_made_once_for_a_ground_and_freed_with_the_window(fw, mcl, now):
    pills = Pills(fw)
    g = Glance(fw, mcl, LOCKSLIDER='3')
    lcd, seen = Screen(fw, 0x444444), draws(fw)
    lcd.paint(fw, g['slider'])
    lcd.paint(fw, g['slider'])
    pill, = pills.made
    assert [s[0] for s in seen] == [pill, pill] and pills.opaque(pill) and len(pills.unlocked) == 1
    rows = pills.pixels(pill)
    assert channels(rows[24][150]) == [(0x44 * 222 + 255 * 33) // 255] * 3  # a little white in it
    assert channels(rows[0][0]) == [0x44] * 3  # outside its round end: what is behind it
    grey = channels(rows[24][150])[0]
    assert [channels(rows[y][150])[0] for y in (0, 47)] == [(grey * (255 - a) + 255 * a) // 255 for a in (74, 34)]
    (_, forget), = [h for h in handlers(fw, EVT_DESTROY) if h[0] == g['img_screensaver']][-1:]
    forget()
    assert pills.destroyed == [pill]


def test_a_part_of_the_slider_makes_no_glass(fw, mcl, now):
    pills = Pills(fw)
    g = Glance(fw, mcl, LOCKSLIDER='3')
    lcd = Screen(fw, clip=(100, 0, 90, 48))
    lcd.paint(fw, g['slider'])
    assert pills.made == {} and lcd.boxes[0] == ((0, 0, 303, 48), rgba(0, 150), 24)
    whole = []
    fw.mock('widget_invalidate_force', lambda w, r, *_: whole.append(r))
    shine(fw)
    assert whole == [0]  # so the next step paints all of it
    Screen(fw).paint(fw, g['slider'])
    assert len(pills.made) == 1


@pytest.mark.parametrize('light', [0, 1])
def test_the_half_turning_makes_the_glass_and_its_shade_again(fw, mcl, now, st, light):
    """With a picture up and nothing playing, no look at the song sees the turn: the picture's own paint does."""
    pills = Pills(fw)
    g = Glance(fw, mcl, picture=WALLS[AURORA], LIGHT=str(1 - light), LOCKSLIDER='3')
    lcd = Screen(fw)
    for w in ('img_screensaver', 'slider', 'img_screensaver', 'slider'):
        lcd.paint(fw, g[w])
    pill, = [b for b, m in pills.made.items() if m[:2] == (303, 48)]
    assert pills.unlocked.count(pill) == 1
    st('light').value = light
    for w in ('img_screensaver', 'slider', 'img_screensaver', 'slider'):
        lcd.paint(fw, g[w])
    assert pills.unlocked.count(pill) == 2 and (channels(pills.pixels(pill)[24][180])[1] >= 130) == bool(light)


@pytest.mark.parametrize('light', [0, 1])
def test_a_part_painted_after_the_half_turns_shows_the_plain_pill_not_the_old_glass(fw, mcl, now, st, light):
    """As the shine's step paints: the other half's glass is kept, undrawn, until a paint of the whole slider makes it again."""
    pills = Pills(fw)
    g = Glance(fw, mcl, picture=WALLS[AURORA], LIGHT=str(1 - light), LOCKSLIDER='3')
    seen = draws(fw)
    lcd = Screen(fw)
    for w in ('img_screensaver', 'slider'):
        lcd.paint(fw, g[w])
    pill, = [b for b, m in pills.made.items() if m[:2] == (303, 48)]
    st('light').value = light
    part = Screen(fw, clip=(100, 0, 90, 48))
    part.paint(fw, g['img_screensaver'])
    seen.clear()
    part.boxes.clear()
    part.paint(fw, g['slider'])
    assert pill not in [s[0] for s in seen] and part.boxes[0] == ((0, 0, 303, 48), rgba(0xffffff if light else 0, 150), 24)
    assert pills.unlocked.count(pill) == 1 and pills.destroyed == []
    Screen(fw).paint(fw, g['slider'])
    assert pills.unlocked.count(pill) == 2 and seen[-1][0] == pill


@pytest.mark.parametrize('unavailable', ['allocation', 'rotated'])
def test_unavailable_glass_leaves_readable_words_and_only_repaints_the_shine(fw, mcl, now, unavailable):
    Pills(fw)
    g = Glance(fw, mcl, LOCKSLIDER='3', picture=WALLS[AURORA])
    lcd = Screen(fw, 0xffffff)
    if unavailable == 'allocation':
        fw.mock('bitmap_create_ex', lambda *_: 0)
    else:
        C.c_int.from_address(lcd.lcd + O['LCD_W']).value = 320
    lcd.paint(fw, g['slider'])
    assert lcd.boxes[0][1] & 0xffffff == 0 and 255 - (lcd.boxes[0][1] >> 24) <= 118
    whole = []
    fw.mock('widget_invalidate_force', lambda w, r, *_: whole.append(r))
    for _ in range(40):
        shine(fw)
    assert whole and 0 not in whole


def test_a_bright_stripe_between_samples_is_darkened_under_the_words(fw, mcl, now):
    pills = Pills(fw, pad=5)
    g = Glance(fw, mcl, LOCKSLIDER='3', picture=WALLS[AURORA])
    lcd = Screen(fw, 0)
    for key, offset in [('CANVAS_X', 36), ('CANVAS_Y', 234)]:
        C.c_int.from_address(lcd.canvas + O[key]).value = offset
    for y in range(234, 234 + 48):
        for x in range(36 + 181, 36 + 188):
            lcd.px[y * 375 + x] = 0xffffffff
    lcd.paint(fw, g['slider'])
    pill, = [b for b, m in pills.made.items() if m[:2] == (303, 48)]
    assert 110 <= channels(pills.pixels(pill)[24][184])[0] <= 118


@pytest.mark.parametrize('bg, picture, light', [(b'808080', 0, 1), (b'17181c', 0xffffff, 0)])
def test_glass_follows_the_ink_on_a_card_page(fw, mcl, now, card, bg, picture, light):
    card.files[DST] = theme_file(b'color raw', b'color bg #' + bg)
    pills = Pills(fw)
    g = Glance(fw, mcl, LOCKSLIDER='3', picture=WALLS[AURORA])
    assert fw.fn('ipod_light', C.c_int)() == light
    lcd = Screen(fw, picture)
    shade = []
    fw.mock('canvas_set_fill_color', lambda c, v, *_: shade.append(v & 0xffffffff))
    lcd.paint(fw, g['img_screensaver'])
    assert shade[0] >> 24 > 180 and shade[0] & 0xffffff == (0xf5f5f5 if light else 0)
    lcd.paint(fw, g['slider'])
    pill, = [b for b, m in pills.made.items() if m[:2] == (303, 48)]
    grey = channels(pills.pixels(pill)[24][180])[0]
    assert grey >= 130 if light else grey <= 118


@pytest.mark.parametrize('light, reads', [('0', lambda v: v <= 118), ('1', lambda v: v >= 130)])
@pytest.mark.parametrize('picture', [0x000000, 0x808080, 0xffffff])
def test_the_words_read_on_the_glass_over_any_picture(fw, mcl, now, light, reads, picture):
    pills = Pills(fw)
    g = Glance(fw, mcl, picture=WALLS[AURORA], LIGHT=light, LOCKSLIDER='3')
    Screen(fw, picture).paint(fw, g['slider'])
    pill, = [b for b, m in pills.made.items() if m[:2] == (303, 48)]
    assert all(reads(v) for v in channels(pills.pixels(pill)[24][180]))


@pytest.mark.parametrize('light', ['0', '1'])
@pytest.mark.parametrize('picture', [0x000000, 0xffffff])
def test_glass_shades_a_picture_softly_behind_the_clock(fw, mcl, now, light, picture):
    """No band: rows easing from the top to nothing, stronger where the picture would hide the clock's ink."""
    Pills(fw)
    g = Glance(fw, mcl, picture=WALLS[AURORA], LIGHT=light, LOCKSLIDER='3')
    rows = []
    fw.mock('canvas_fill_rect', lambda c, x, y, w, h, *_: rows.append((x, y, w, h)))
    alphas = []
    fw.mock('canvas_set_fill_color', lambda c, v, *_: alphas.append(v >> 24 & 255))
    lcd = Screen(fw, picture)
    lcd.paint(fw, g['img_screensaver'])
    assert lcd.boxes == [] and rows and all(x == 0 and w == 375 and h == 1 for x, _, w, h in rows)
    shade = alphas[:len(rows)]
    assert shade == sorted(shade, reverse=True) and shade[-1] <= 2 and rows[-1][1] < 160
    hides = (picture == 0) == (light == '1')
    assert (shade[0] > 110) == hides and shade[0] >= 95


def test_the_shade_is_strongest_until_the_whole_picture_has_been_painted(fw, mcl, now):
    """A part can't say how bright the picture behind the clock is, so nothing is kept from one."""
    Pills(fw)
    g = Glance(fw, mcl, picture=WALLS[AURORA], LOCKSLIDER='3')
    alphas = []
    fw.mock('canvas_set_fill_color', lambda c, v, *_: alphas.append(v >> 24 & 255))
    Screen(fw, 0x000000, clip=(0, 0, 375, 60)).paint(fw, g['img_screensaver'])
    assert alphas[0] == 215  # the top row at SHADE_MOST
    alphas.clear()
    Screen(fw, 0x000000).paint(fw, g['img_screensaver'])
    assert alphas[0] == 100  # SHADE_LEAST: black needs no more behind white words


def test_glass_s_lines_are_larger_and_the_rest_keep_theirs(fw, mcl, now):
    boxes = Glance(fw, mcl, queue=1, LOCKSLIDER='3').boxes()
    assert boxes['scrlabel_artist'] == (174, 40, 165, 25) and boxes['album'] == (174, 64, 165, 25)
    assert boxes['date'][1::2] == (46, 24) and boxes['img_playcover'] == WANT['img_playcover']
    assert boxes['place'][0] + boxes['place'][2] < boxes['count'][0]


@pytest.mark.parametrize('slider, x', [('0', 36 + 3 * 44 * 56 // 100 + 44 * 28 // 100 + 6), ('3', 36 + 90 + 2 + 6)])
def test_glass_sets_am_by_the_time_s_own_width(fw, mcl, now, slider, x):
    fw.var('g_time24h_flag', C.c_ubyte).value = 0
    fw.mock('widget_get_canvas', lambda *_: 0x1000)
    fw.mock('canvas_measure_text', lambda c, s, n, *_: 22.5 * n)
    g = Glance(fw, mcl, queue=1, LOCKSLIDER=slider)
    assert g.text('time') == '7:05' and g.boxes()['ampm'][0] == x


@pytest.mark.parametrize('queue', [0, 1])
def test_a_wide_glass_clock_leaves_room_for_pm_and_the_date(fw, mcl, now, queue):
    now['tm'] = (58, 12, 1, 0, 3)
    fw.var('g_time24h_flag', C.c_ubyte).value = 0
    fw.mock('widget_get_canvas', lambda *_: 0x1000)
    sizes = []
    fw.mock('canvas_set_font', lambda c, face, px, *_: sizes.append(px))
    fw.mock('canvas_measure_text', lambda c, s, n, *_: 0.56 * sizes[-1] * n)
    g = Glance(fw, mcl, queue=queue, LOCKSLIDER='3')
    assert g.text('time') == '12:58' and g.text('ampm') == 'PM'
    boxes = g.boxes()
    x, _, w, _ = boxes['ampm']
    assert boxes['time'][0] >= 0 and x + w <= (boxes['date'][0] if queue else 375)
    assert sizes[1] < sizes[0] and sizes[1] * 0.56 * 5 <= boxes['time'][2]


@pytest.mark.parametrize('style', ['0', '1', '3'])
def test_the_slider_shapes_the_unlock_prompt_once_for_the_track_and_shine(fw, mcl, now, lang, word, style):
    lang.files[COPY] = lines(('slide to unlock', 'slide to unlock', word))
    g = Glance(fw, mcl, queue=1, LOCKSLIDER=style, LANG='de')
    lcd = Lcd(fw)
    lcd.paint(fw, g['slider'])
    if style != '0':
        for _ in range(20):
            assert shine(fw) == RET_REPEAT
    lcd.paint(fw, g['slider'])
    assert len(lcd.texts) == (2 if style == '0' else 5)
    assert all(text == word[::-1] for text, *_ in lcd.texts)
    assert len(fw.calls('bidi_log2vis')) == 1


def test_glass_keeps_the_original_prompt_when_stock_cannot_shape_it(fw, mcl, now, lang):
    words = 'اسحب لفتح القفل'
    lang.files['/mnt/data/q2-lang-ar.tsv'] = lines(('slide to unlock', 'slide to unlock', words), name='العربية')
    bidi(fw, result=-1)
    g = Glance(fw, mcl, queue=1, LOCKSLIDER='3', LANG='ar')
    lcd = Lcd(fw)
    lcd.paint(fw, g['slider'])
    assert lcd.texts[0][0] == words and len(fw.calls('bidi_deinit')) == 1


def test_a_long_glass_unlock_translation_fits_beside_the_knob(fw, mcl, now, lang):
    words = 'Glisser pour déverrouiller'
    lang.files['/mnt/data/q2-lang-fr.tsv'] = lines(('slide to unlock', 'slide to unlock', words), name='Français')
    g = Glance(fw, mcl, queue=1, LOCKSLIDER='3', LANG='fr')
    lcd = Lcd(fw)
    sizes = []
    fw.mock('canvas_set_font', lambda c, face, px, *_: sizes.append(px))
    fw.mock('canvas_measure_text', lambda c, s, n, *_: 0.5 * sizes[-1] * n)
    lcd.paint(fw, g['slider'])
    text, x, _, _ = lcd.texts[0]
    assert text == words and 78 <= x and x + len(text) * sizes[-1] * 0.5 <= 299


@pytest.mark.parametrize('style', ['1', '3'])
def test_the_shine_stops_dark_and_starts_lit(fw, mcl, now, style):
    g = Glance(fw, mcl, queue=1, lit=0, LOCKSLIDER=style)
    assert len(g.timers.of(fw, 'shine')) == 1 and len(g.timers.of(fw, 'tick')) == 1
    assert shine(fw) == RET_OK and tick(fw) == RET_OK  # the dark timers stop
    poll(fw)
    assert len(g.timers.of(fw, 'shine')) == 1  # still dark
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    poll(fw)
    assert len(g.timers.of(fw, 'shine')) == 2 and len(g.timers.of(fw, 'tick')) == 2


# A finger: the knob, the unlock, the clock's hold and the flip.

DOWN, MOVE, UP, ABORT = O['EVT_POINTER_FIRST'], 0x101, 0x103, O['EVT_POINTER_ABORT']
KNOB_X, KNOB_Y = 40, 238  # the knob's top left on the screen: the track's, 4 px in
TRAVEL = 303 - 66 - 8  # its run along the track


def touch(fw, kind, x, y, wm=0x4400):
    """A pointer event at the screen's (x, y), as the panel gives it (a quarter turn): lockscreen_touch's answer."""
    e = C.create_string_buffer(0x40)
    C.c_int.from_address(C.addressof(e) + O['EVENT_X']).value = 319 - y
    C.c_int.from_address(C.addressof(e) + O['EVENT_Y']).value = x
    return fw.fn('lockscreen_touch', C.c_int, C.c_void_p, C.c_void_p, C.c_uint)(wm, C.addressof(e), kind)


def knob(fw, g):
    lcd = Lcd(fw)
    lcd.paint(fw, g['slider'])
    return 36 + lcd.boxes[1][0][0]


def run(fw, g, name):
    i = g.timers.of(fw, name)[-1]
    fn = next(f for t, f, _ in g.timers.added if t == i)
    return C.CFUNCTYPE(C.c_int, C.c_void_p)(fn)(0)


def fronted(fw, front=0x7700):
    fw.mock('window_manager_get_top_window', lambda *_: front)


def test_the_knob_follows_the_finger_and_springs_back_short_of_the_end(fw, mcl, now):
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    assert touch(fw, DOWN, KNOB_X + 33, 258) == 1
    assert touch(fw, MOVE, KNOB_X + 33 + 100, 250) == 1 and knob(fw, g) == KNOB_X + 100
    assert touch(fw, MOVE, KNOB_X + 33 + 400, 250) == 1 and knob(fw, g) == KNOB_X + TRAVEL
    touch(fw, MOVE, KNOB_X + 33 + 142, 250)
    assert touch(fw, UP, KNOB_X + 33 + 142, 250) == 1 and knob(fw, g) == KNOB_X  # 142 of 229: short
    assert g.timers.of(fw, 'unlock') == [] and fw.calls('saver_unlock') == []


def test_the_knob_dragged_back_past_its_rest_stays_at_rest(fw, mcl, now):
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    touch(fw, DOWN, KNOB_X + 33, 258)
    touch(fw, MOVE, KNOB_X + 33 + 60, 258)
    assert knob(fw, g) == KNOB_X + 60
    assert touch(fw, MOVE, KNOB_X + 33 - 20, 258) == 1 and knob(fw, g) == KNOB_X  # 20 px left of where it was grabbed
    touch(fw, MOVE, KNOB_X + 33 + 100, 258)
    assert knob(fw, g) == KNOB_X + 100  # the finger still has it


@pytest.mark.parametrize('end', [UP, ABORT])
def test_let_go_past_five_eighths_unlocks_through_stock_s_own_handler(fw, mcl, now, end):
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    touch(fw, DOWN, KNOB_X + 10, 250)
    touch(fw, MOVE, KNOB_X + 10 + TRAVEL * 5 // 8, 250)
    touch(fw, end, KNOB_X + 10 + TRAVEL * 5 // 8, 250)
    assert knob(fw, g) == KNOB_X + TRAVEL and fw.calls('saver_unlock') == []
    (_, _, ms), = [t for t in g.timers.added if t[0] in g.timers.of(fw, 'unlock')]
    assert ms == 16 and run(fw, g, 'unlock') == RET_OK
    assert [args[:2] for _, args in fw.calls('saver_unlock')] == [(0x7700, 0)]
    assert touch(fw, DOWN, KNOB_X + TRAVEL + 10, 250) == 1  # unlocking: taken, nothing moves
    assert len(g.timers.of(fw, 'unlock')) == 1


def test_the_larger_glass_knob_unlocks_over_its_shorter_travel(fw, mcl, now):
    g = Glance(fw, mcl, queue=1, LOCKSLIDER='3')
    fronted(fw)
    x, done = KNOB_X + 36, (303 - 72 - 8) * 5 // 8
    for step in (done - 1, done):
        assert touch(fw, DOWN, x, 258) == 1
        assert touch(fw, MOVE, x + step, 258) == 1
        assert touch(fw, UP, x + step, 258) == 1
        assert len(g.timers.of(fw, 'unlock')) == int(step == done)
    assert run(fw, g, 'unlock') == RET_OK and len(fw.calls('saver_unlock')) == 1


def test_every_touch_taken_holds_the_screen_on(fw, mcl, now):
    """Stock's touch-down resets the screen-off timers; a touch taken here never reaches it."""
    Glance(fw, mcl, queue=1)
    fronted(fw)
    touch(fw, DOWN, 300, 150), touch(fw, MOVE, 310, 150), touch(fw, UP, 310, 150)  # off the knob, on the cover
    assert [args[:3] for _, args in fw.calls('reset_poweroptions_timer')] == [(1, 1, 1)] * 3


def test_a_move_that_changes_nothing_repaints_nothing(fw, mcl, now):
    Glance(fw, mcl, queue=1)
    fronted(fw)
    touch(fw, DOWN, 300, 150)
    n = len(fw.calls('widget_invalidate_force'))
    touch(fw, MOVE, 305, 150)
    assert len(fw.calls('widget_invalidate_force')) == n


@pytest.mark.parametrize('x, y, grabbed', [(KNOB_X - 26, 250, True), (KNOB_X - 27, 250, False), (60, KNOB_Y - 26, True),
                                           (60, KNOB_Y - 27, False)])
def test_a_finger_may_land_26_px_round_the_knob(fw, mcl, now, x, y, grabbed):
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    touch(fw, DOWN, x, y)
    touch(fw, MOVE, x + 50, y)
    assert knob(fw, g) == KNOB_X + (50 if grabbed else 0)


@pytest.mark.parametrize('front, taken', [(0x7700, 1), ('volume_dialog', 1), ('confirminfo_dialog', 0), (0, 0)])
def test_its_window_or_the_volume_over_it_takes_the_touch(fw, mcl, now, front, taken):
    Glance(fw, mcl, queue=1)
    if isinstance(front, str):
        name = C.create_string_buffer(front.encode())
        fw.mock('widget_get_prop_str', lambda w, key, d, *_: C.addressof(name) if w == 0x9900 and C.string_at(key) == b'name' else d)
        front = 0x9900
    fronted(fw, front)
    assert touch(fw, DOWN, KNOB_X + 10, 250) == taken


def flip(fw, g, ms, at=200):
    """The clock held: its hold's timer fired and the veil past its turn."""
    touch(fw, DOWN, 100, 40)
    run(fw, g, 'turn')
    ms.now += at
    return run(fw, g, 'fade_step')


@pytest.mark.parametrize('light', ['0', '1'])
def test_the_clock_held_a_second_flips_through_the_plain_ground(fw, mcl, now, light):
    """No picture: the flipped view is the large clock on the plain ground, the veil that colour."""
    ms = Clock(fw, 5000)
    g = Glance(fw, mcl, queue=1, LIGHT=light)
    fronted(fw)
    touch(fw, DOWN, 100, 40)
    (_, _, hold), = [t for t in g.timers.added if t[0] in g.timers.of(fw, 'turn')]
    assert hold == 1000 and run(fw, g, 'turn') == RET_OK
    veil = []
    fw.mock('canvas_set_fill_color', lambda c, color, *_: veil.append(color & 0xffffffff))
    ms.now += 80
    assert run(fw, g, 'fade_step') == RET_REPEAT
    Lcd(fw).paint(fw, g['veil'])
    assert veil[0] == rgba(fw.fn('flat_page', C.c_uint)(), 127)
    ms.now += 120
    run(fw, g, 'fade_step')
    assert g.boxes()['time'][1] == 50  # turned: the large clock
    assert ground(fw, g)[1] == [((0, 0, 375, 320), rgba(fw.fn('flat_page', C.c_uint)()), 0)]


def test_unlocking_during_the_fade_cancels_its_timer_and_a_queued_step(fw, mcl, now):
    ms = Clock(fw, 5000)
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    assert flip(fw, g, ms, 80) == RET_REPEAT
    fw.fn('lock_glance__forget', C.c_int, C.c_void_p, C.c_void_p)(g['img_screensaver'], 0)
    assert g.timers.of(fw, 'fade_step')[-1] in g.timers.removed
    ms.now += 150
    assert run(fw, g, 'fade_step') == RET_OK
    assert g.text('day') == 'Thursday'


def test_a_late_fade_step_still_turns(fw, mcl, now):
    ms = Clock(fw, 5000)
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    assert flip(fw, g, ms, 900) == RET_OK and g.boxes()['time'][1] == 50


def test_the_clock_held_again_turns_back_each_time_once(fw, mcl, now):
    """docs/manual/guide.html: hold the clock to switch, hold again to switch back. The large clock is held where it
    shows, in the middle; each hold's fade is run to its end, a step each 16 ms: one turn, once the veil is whole."""
    ms = Clock(fw, 5000)
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    for at, large in ((100, 40), True), ((187, 100), False), ((100, 40), True):
        touch(fw, DOWN, *at)
        run(fw, g, 'turn')
        seen, more = [], RET_REPEAT
        while more == RET_REPEAT:
            ms.now += 16
            more = run(fw, g, 'fade_step')
            seen.append(g.boxes()['time'][1] == 50)
        turn = seen.index(large)
        assert seen == [not large] * turn + [large] * (len(seen) - turn) and turn == len(seen) // 2 - 1
        touch(fw, UP, *at)


def test_a_tap_on_the_clock_turns_nothing(fw, mcl, now):
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    touch(fw, DOWN, 100, 40)
    hold, = g.timers.of(fw, 'turn')
    touch(fw, UP, 100, 40)
    assert hold in g.timers.removed or (run(fw, g, 'turn') == RET_OK and not g.timers.of(fw, 'fade_step'))


def test_with_a_picture_the_flip_shows_it_and_the_slider_alone(fw, mcl, now):
    ms = Clock(fw, 5000)
    Bitmaps(fw)
    g = Glance(fw, mcl, picture=WALLS[AURORA], queue=1)
    fronted(fw)
    flip(fw, g, ms)
    seen, boxes = ground(fw, g)
    assert len(seen) == 1 and len(boxes) == 1 and g.boxes()['time'][:2] == (36, 16)
    assert [a[0] for n, a in g.win.calls('widget_set_visible') if n == 'view_playinfo'][-1] == 0


@pytest.mark.parametrize('picture', [b'screensaver_default', WALLS[AURORA]])
@pytest.mark.parametrize('style', ['0', '1', '2', '3'])
def test_a_new_song_cannot_show_its_card_over_the_clock_or_picture(fw, mcl, now, picture, style):
    ms = Clock(fw, 5000)
    Pills(fw)
    g = Glance(fw, mcl, queue=1, LOCKSLIDER=style, picture=picture)
    fronted(fw)
    card = g['view_playinfo']
    lcd = Lcd(fw)
    lcd.paint(fw, g['img_screensaver'])
    assert g.shown.get(card, 1) == 1
    flip(fw, g, ms, 400)
    assert g.shown[card] == 0
    g.shown[card] = 1  # stock shows it again when it loads a song, between ticks
    lcd.paint(fw, g['img_screensaver'])
    assert g.shown[card] == 0


@pytest.mark.parametrize('queue, x, y', [(0, 100, 40), (1, 300, 40), (1, 100, 120), (1, KNOB_X + 10, 250)])
def test_the_hold_is_the_clock_s_with_a_queue_alone(fw, mcl, now, queue, x, y):
    g = Glance(fw, mcl, queue=queue)
    fronted(fw)
    touch(fw, DOWN, x, y)
    assert g.timers.of(fw, 'turn') == []


@pytest.mark.parametrize('y, holds', [(43, False), (44, True), (169, True), (170, False)])
def test_the_large_clock_is_held_in_its_own_band_alone(fw, mcl, now, y, holds):
    """After the flip, only y 44 through 169 starts a hold, even in the song view's old clock corner."""
    ms = Clock(fw, 5000)
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    flip(fw, g, ms)
    assert g.boxes()['time'][1] == 50  # the large clock
    held = len(g.timers.of(fw, 'turn'))
    touch(fw, DOWN, 100, y)
    assert len(g.timers.of(fw, 'turn')) == held + holds


@pytest.mark.parametrize('dx, dy, flips', [(14, 0, True), (15, 0, False), (0, -15, False), (-14, 14, True),
                                           (-15, 0, False), (0, 15, False)])
def test_a_finger_moving_off_the_clock_lets_the_hold_go(fw, mcl, now, dx, dy, flips):
    Clock(fw, 5000)
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    touch(fw, DOWN, 100, 40)
    touch(fw, MOVE, 100 + dx, 40 + dy)
    run(fw, g, 'turn')
    assert bool(g.timers.of(fw, 'fade_step')) == flips


def test_the_held_clock_s_view_is_the_next_lock_s(fw, mcl, now):
    """Flipped, unlocked and locked again: the next window opens on the large clock (RAM alone: a restart forgets)."""
    ms = Clock(fw, 5000)
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    flip(fw, g, ms)
    assert g.boxes()['time'][1] == 50
    g2 = Glance(fw, mcl, queue=1)
    tick(fw)
    assert g2.boxes()['time'][1] == 50


def test_the_queue_s_end_turns_back(fw, mcl, now):
    ms = Clock(fw, 5000)
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    flip(fw, g, ms)
    g.queue(0)
    tick(fw)
    g.queue(1)
    tick(fw)
    assert [a[0] for n, a in g.win.calls('widget_set_visible') if n == 'view_playinfo'][-1] == 1


KEY_PREV, KEY_NEXT, KEY_DOWN, KEY_UP = 172, 173, 0x110, 0x114
STEP = TRAVEL * 625 // 1000 // 3 + 1  # Wheel Unlocks: a tick's step, the third forward one past five eighths


def wheel(fw, key=KEY_NEXT, kind=KEY_DOWN, wm=0x4400):
    """A wheel tick's event with Wheel Unlocks on: glance_wheel's answer."""
    return fw.fn('glance_wheel', C.c_int, C.c_void_p, C.c_uint, C.c_uint)(wm, kind, key)


def test_three_ticks_forward_unlock_through_stock_s_own_handler(fw, mcl, now):
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    for i in (1, 2):
        assert wheel(fw) == 1 and wheel(fw, kind=KEY_UP) == 1 and knob(fw, g) == KNOB_X + i * STEP
    assert g.timers.of(fw, 'unlock') == []
    assert wheel(fw) == 1 and knob(fw, g) == KNOB_X + TRAVEL
    assert run(fw, g, 'unlock') == RET_OK and [args[:2] for _, args in fw.calls('saver_unlock')] == [(0x7700, 0)]
    assert wheel(fw) == 1 and len(g.timers.of(fw, 'unlock')) == 1  # unlocking: taken, nothing moves


def test_a_tick_back_moves_the_knob_back_and_never_past_its_rest(fw, mcl, now):
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    wheel(fw), wheel(fw, KEY_PREV)
    assert knob(fw, g) == KNOB_X
    wheel(fw, KEY_PREV)
    assert knob(fw, g) == KNOB_X


def test_a_tick_under_a_finger_on_the_knob_moves_nothing(fw, mcl, now):
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    touch(fw, DOWN, KNOB_X + 33, 258)
    touch(fw, MOVE, KNOB_X + 33 + 50, 258)
    assert [wheel(fw) for _ in range(3)] == [1, 1, 1]  # taken; three forward ticks would unlock a knob left alone
    assert knob(fw, g) == KNOB_X + 50 and g.timers.of(fw, 'unlock') == []


def test_ticks_short_of_the_end_go_back_a_second_after_the_last(fw, mcl, now):
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    ms = Clock(fw, 5000)
    wheel(fw), wheel(fw)
    ms.now += 999
    tick(fw)
    assert knob(fw, g) == KNOB_X + 2 * STEP
    ms.now += 1
    tick(fw)
    assert knob(fw, g) == KNOB_X and fw.calls('saver_unlock') == []


@pytest.mark.parametrize('released', [False, True], ids=['dragging', 'unlocking'])
def test_the_wheel_s_rest_takes_the_knob_from_neither_a_finger_nor_the_unlock(fw, mcl, now, released):
    """The wheel's one-second timer fires during a drag or just after release, before the 16 ms unlock."""
    ms = Clock(fw, 5000)
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    wheel(fw)  # a step on, its rest armed
    touch(fw, DOWN, KNOB_X + STEP + 33, 258)
    touch(fw, MOVE, KNOB_X + 33 + 150, 258)
    ms.now += 999
    if released:
        touch(fw, UP, KNOB_X + 33 + 150, 258)
    ms.now += 1
    tick(fw)
    assert knob(fw, g) == KNOB_X + (TRAVEL if released else 150)
    if not released:
        touch(fw, UP, KNOB_X + 33 + 150, 258)
    assert run(fw, g, 'unlock') == RET_OK and [args[:2] for _, args in fw.calls('saver_unlock')] == [(0x7700, 0)]


def test_ticks_before_the_screen_went_dark_do_not_add_to_the_next_ones(fw, mcl, now):
    """docs/internals.md: a pocket's nudges never add up."""
    g = Glance(fw, mcl, queue=1)
    fronted(fw)
    Clock(fw, 5000)  # no second passes: the dark alone puts the knob back
    wheel(fw), wheel(fw)
    fw.var('g_backlight_status', C.c_ubyte).value = 0
    assert tick(fw) == RET_OK  # dark at once: the timer ends
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    poll(fw)
    assert knob(fw, g) == KNOB_X
    wheel(fw)
    assert knob(fw, g) == KNOB_X + STEP and fw.calls('saver_unlock') == []


def test_every_tick_taken_holds_the_screen_on(fw, mcl, now):
    Glance(fw, mcl, queue=1)
    fronted(fw)
    wheel(fw), wheel(fw, kind=KEY_UP)
    assert [args[:3] for _, args in fw.calls('reset_poweroptions_timer')] == [(1, 1, 1)] * 2


@pytest.mark.parametrize('lit, front', [(0, 0x7700), (1, 0x9900)])
def test_dark_or_under_a_prompt_the_wheel_is_the_volume(fw, mcl, now, lit, front):
    g = Glance(fw, mcl, queue=1, lit=lit)
    fronted(fw, front)
    assert wheel(fw) == 0 and knob(fw, g) == KNOB_X


@pytest.mark.parametrize('key', [KEY_NEXT, KEY_PREV])
@pytest.mark.parametrize('saved, taken', [(None, 0), ('0', 0), ('1', 1)])
def test_wheel_unlocks_is_off_until_set(fw, mcl, now, key, saved, taken):
    """Off (the default, or saved as 0): lockscreen_input leaves a tick either way to stock, the volume as ever. On,
    it takes both."""
    Glance(fw, mcl, queue=1, **({} if saved is None else {'LOCKWHEEL': saved}))
    fronted(fw)
    fw.var('g_lockscreen_pageflag', C.c_ubyte).value = 1
    e = C.create_string_buffer(0x40)
    C.c_int.from_address(C.addressof(e) + O['EVENT_TYPE']).value = KEY_DOWN
    C.c_int.from_address(C.addressof(e) + O['EVENT_KEY']).value = key
    assert fw.fn('lockscreen_input', C.c_int, C.c_void_p, C.c_void_p)(0x4400, C.addressof(e)) == taken


# No Slider (LOCKSLIDER 2): no slider while Return or the wheel unlocks, and the song's card grows into its room.

BARE = {'view_playinfo': (0, 104, 375, 186), 'img_playcover': (36, 8, 160, 160), 'scrlabel_title': (210, 12, 129, 26),
        'scrlabel_artist': (210, 38, 129, 22), 'album': (210, 60, 129, 22), 'place': (210, 140, 90, 22),
        'count': (249, 140, 90, 22)}


@pytest.mark.parametrize('unlocks', [{}, {'LOCKWHEEL': '1'}, {'LOCKRETURN': '0', 'LOCKWHEEL': '1'}])
def test_slider_off_hides_it_and_the_song_takes_its_room(fw, mcl, now, unlocks):
    g = Glance(fw, mcl, queue=1, LOCKSLIDER='2', **unlocks)
    boxes = g.boxes()
    assert {k: boxes[k] for k in BARE} == BARE and g.shown[g['slider']] == 0


def test_slider_off_takes_no_finger_on_the_knob(fw, mcl, now):
    g = Glance(fw, mcl, queue=1, LOCKSLIDER='2')
    fronted(fw)
    assert touch(fw, DOWN, KNOB_X + 10, 250) == 1  # still taken: stock never sees it
    touch(fw, MOVE, KNOB_X + 10 + TRAVEL, 250)
    assert touch(fw, UP, KNOB_X + 10 + TRAVEL, 250) == 1 and knob(fw, g) == KNOB_X
    assert g.timers.of(fw, 'unlock') == [] and fw.calls('saver_unlock') == []


@pytest.mark.parametrize('style', ['2', '3'])
def test_no_slider_and_glass_still_unlock_at_the_third_tick(fw, mcl, now, style):
    g = Glance(fw, mcl, queue=1, LOCKSLIDER=style, LOCKWHEEL='1')
    fronted(fw)
    wheel(fw), wheel(fw)
    assert g.timers.of(fw, 'unlock') == []
    wheel(fw)
    assert run(fw, g, 'unlock') == RET_OK and [args[:2] for _, args in fw.calls('saver_unlock')] == [(0x7700, 0)]


def test_slider_off_with_neither_return_nor_the_wheel_unlocking_keeps_the_flat_one(fw, mcl, now):
    g = Glance(fw, mcl, queue=1, LOCKSLIDER='2', LOCKRETURN='0')
    boxes = g.boxes()
    assert g['slider'] not in g.shown and {k: boxes[k] for k in WANT} == WANT
    fronted(fw)
    touch(fw, DOWN, KNOB_X + 10, 250)
    touch(fw, MOVE, KNOB_X + 110, 250)
    assert knob(fw, g) == KNOB_X + 100


def test_a_language_that_translates_md_as_dm_puts_the_day_first(fw, mcl, now, lang):
    lang.files[COPY] = lines(('MD', 'MD', 'DM'))
    g = Glance(fw, mcl, queue=1, LANG='de')
    assert (g.text('day'), g.text('date')) == ('Thursday', '1 Jan')
    g.queue(0)
    tick(fw)
    assert (g.text('day'), g.text('date')) == ('Thursday, 1 Jan', '')
