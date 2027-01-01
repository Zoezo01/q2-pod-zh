"""Centred Now Playing (np_centred.c): full screen on its cover's colour, with the heart, play mode, Return and More
(view_buttons) shown a moment on the art page, then faded and hidden; a tap off the art and the bar shows them again."""
import ctypes as C
import struct

import pytest

import test_nav_playing as NP
from conftest import POD, O, c_enum, pod_value, ui_name
from test_nav_loop import Land
from test_nav_playing import CLASSIC, MINIMAL, MODERN, RET_REPEAT, Canvas, Now, rgba, tap, theme, ui, st  # noqa: F401 (fixtures)

DOWN, UP, ABORT = O['EVT_POINTER_DOWN'], O['EVT_POINTER_UP_BEFORE'], O['EVT_POINTER_ABORT']


class Page(Now):
    """Now Playing, its icons' view in the window, opened under theme t, Centred or not."""
    def __init__(self, fw, ui, mcl, st, t=MINIMAL, centred=1, light=0, **keys):
        theme(fw, st, t, light, NPCENTRED=centred, CLASSIC_NP=centred, **keys)
        self.opacity, self.sensitive = {}, {}
        fw.mock('widget_set_opacity', lambda w, v, *_: self.opacity.__setitem__(w, v))
        fw.mock('widget_set_sensitive', lambda w, v, *_: self.sensitive.__setitem__(w, int(bool(v))))
        super().__init__(fw, ui, mcl, st, opened=False)
        self.icons = ui.widget(self.win, 'view_buttons', 0, 0, 375, 225)
        assert self.open() == 41

    def fade(self):
        """The icons' one live timer: its ms."""
        due = self.ui.due('icons_fade')
        assert len(due) == 1
        return self.ui.timers[due[0]][2]

    def shown(self):
        """Shown and taking taps, or hidden and not: this AWTK's hit test skips only insensitive widgets."""
        shown = self.ui.shown.get(self.icons, 1)
        assert self.sensitive.get(self.icons, 1) == shown
        return shown

    def run(self):
        """The fade, pass by pass, to its end: the opacities it set."""
        steps = []
        while due := self.ui.due('icons_fade'):
            self.ui.run(due[0])
            steps.append(self.opacity[self.icons])
        return steps

    def page(self, value):
        self.ui.ints[self.slide, b'value'] = value
        return self.ui.emit(self.slide, O['EVT_VALUE_CHANGED'])

    def tap(self, x, y, x1=None, y1=None):
        tap(self.ui, self.win, DOWN, x, y)
        return tap(self.ui, self.win, UP, x if x1 is None else x1, y if y1 is None else y1)

    def after(self):
        """The loop's pass after the lift: the icons_back it left, if any."""
        due = self.ui.due('icons_back')
        for t in due:
            assert self.ui.timers[t][2] == 0 and self.ui.run(t) == 0
        return len(due)


@pytest.fixture
def page(fw, ui, mcl, st):
    return Page(fw, ui, mcl, st)


def test_the_icons_show_as_the_page_opens_then_fade_and_hide(page):
    assert page.shown() == 1 and page.opacity[page.icons] == 255 and page.fade() == 2000
    assert page.run() == [255 * (10 - n) // 10 for n in range(1, 11)]  # ten steps, 50 ms apart
    assert page.shown() == 0  # hidden: no touch


@pytest.mark.parametrize('reason', ['motion', 'backlight', 'covered', 'visible'])
def test_glass_skips_icon_fade_steps_when_they_cannot_be_seen(fw, ui, mcl, st, reason):
    from test_card_theme import parse, theme_file
    page = Page(fw, ui, mcl, st, MODERN)
    assert parse(fw, theme_file(b'material glass'))
    fw.fn('pod_settings', None)()
    fw.var('settings__reduce_motion', C.c_int).value = int(reason == 'motion')
    fw.var('g_backlight_status', C.c_ubyte).value = int(reason != 'backlight')
    ui.top = 0 if reason == 'covered' else page.win
    steps = page.run()
    assert len(steps) == (10 if reason == 'visible' else 1) and steps[-1] == 0
    assert not page.shown() and not ui.due('icons_fade')


def test_the_fade_steps_every_50_ms(page):
    page.ui.run(page.ui.due('icons_fade')[0])  # the hold's end hands over to the steps' timer
    assert page.fade() == 50 and page.ui.run(page.ui.due('icons_fade')[0]) == RET_REPEAT


def test_a_tap_off_the_art_and_bar_shows_them_again(page):
    page.run()
    assert page.tap(30, 250) == [0]  # beside the title: a STOP would keep a child's grab
    assert page.shown() == 0  # still hidden as the lift goes on: a heart or play mode under it takes nothing
    assert page.after() == 1 and page.shown() == 1 and page.opacity[page.icons] == 255 and page.fade() == 2000


@pytest.mark.parametrize('where', ['art', 'bar', 'drag', 'abort', 'other page'])
def test_no_tap_or_the_art_s_or_the_bar_s_leaves_them_hidden(page, where):
    """The art's tap is the full-screen art's, the bar's a seek's; a drag is a swipe."""
    page.run()
    if where == 'art':
        page.tap(16 + 80, 22 + 80)
    elif where == 'bar':
        page.tap(66 + 100, 245 + 10)
    elif where == 'drag':
        page.tap(30, 250, 30 + 40, 250)
    elif where == 'abort':
        tap(page.ui, page.win, DOWN, 30, 250)
        tap(page.ui, page.win, ABORT, 30, 250)
        tap(page.ui, page.win, UP, 30, 250)
    else:
        page.ui.ints[page.slide, b'value'] = 1
        page.tap(30, 250)
    assert page.after() == 0 and page.shown() == 0 and not page.ui.due('icons_fade')


def test_another_page_hides_them_at_once_and_the_art_s_shows_them(page):
    page.page(2)
    assert page.shown() == 0 and not page.ui.due('icons_fade')
    page.page(0)
    assert page.shown() == 1 and page.opacity[page.icons] == 255 and page.fade() == 2000


def test_reduce_motion_leaves_the_icons_and_the_song_name_their_fades(fw, ui, mcl, st):
    fw.fn('pod_settings', None)()
    fw.var('settings__reduce_motion', C.c_int).value = 1
    test_the_icons_show_as_the_page_opens_then_fade_and_hide(Page(fw, ui, mcl, st))
    NP.test_the_song_name_and_its_shade_show_then_fade_out_together(fw, ui, mcl, st)
    assert pod_value(fw, 'POD_REDUCE_MOTION')


def test_a_return_mid_fade_shows_them_whole_again(page):
    for _ in range(4):
        page.ui.run(page.ui.due('icons_fade')[0])
    page.tap(30, 250)
    assert not page.ui.due('icons_fade')  # the steps' timer gone for icons_back
    assert page.after() == 1 and page.opacity[page.icons] == 255 and page.fade() == 2000


@pytest.mark.parametrize('dx, dy, taps', [(10, 0, 1), (-10, 0, 1), (0, 10, 1), (0, -10, 1), (10, -10, 1),
                                          (11, 0, 0), (-11, 0, 0), (0, 11, 0), (0, -11, 0)])
def test_a_lift_within_10_px_of_its_touch_is_a_tap(page, dx, dy, taps):
    """AWTK's drag threshold, each way along each axis."""
    page.run()
    page.tap(30, 285, 30 + dx, 285 + dy)
    assert page.after() == taps and page.shown() == taps


@pytest.mark.parametrize('of', ['cover', 'slider'])
@pytest.mark.parametrize('fx, fy, taps', [(-1, 5, 1), (0, 5, 0), (1, 5, 0), (2, 5, 1), (5, -1, 1), (5, 0, 0), (5, 1, 0),
                                          (5, 2, 1)],
                         ids=['left of it', 'its left edge', 'its right edge', 'right of it', 'above it', 'its top edge',
                              'its bottom edge', 'below it'])
def test_the_art_s_and_the_bar_s_boxes_end_at_their_edges(page, of, fx, fy, taps):
    """A tap a pixel outside either shows the icons; one on its edge is the art's or the bar's own."""
    x, y, w, h = page.ui.box(getattr(page, of))
    at = lambda lo, n, f: {-1: lo - 1, 0: lo, 1: lo + n - 1, 2: lo + n}.get(f, lo + n // 2)
    page.run()
    page.tap(at(x, w, fx), at(y, h, fy))
    assert page.after() == taps and page.shown() == taps


def test_a_touch_is_one_tap_and_an_ended_fade_leaves_no_timer_to_stop(fw, page):
    """The lift uses the touch: a second lift there with no touch of its own is no tap and shows nothing. The fade's
    timer and the lift's are each forgotten as they end, so none is stopped: the id may be another's by then."""
    page.run()
    page.tap(5, 285)
    assert page.after() == 1 and len(page.run()) == 10
    tap(page.ui, page.win, UP, 5, 285)
    assert page.after() == 0 and page.shown() == 0 and fw.calls('timer_remove') == []


def test_an_older_page_s_slide_touch_and_end_leave_the_page_on_show_alone(fw, ui, mcl, st, page):
    """Each handler knows its page by its window: only the one on show has the icons."""
    newer = Page(fw, ui, mcl, st)
    assert newer.fade() == 2000  # the one timer: the older page's hold was stopped as this one opened
    newer.run()
    page.page(0)  # the older page's slide, back on its art
    page.tap(5, 285)
    assert newer.after() == 0 and newer.shown() == 0 and not ui.due('icons_fade')
    ui.emit(page.win, O['EVT_DESTROY'])
    newer.tap(5, 285)
    assert newer.after() == 1 and newer.shown() == 1


def test_a_page_opened_again_has_no_touch_begun_and_the_theme_s_ground_until_its_cover_is_read(fw, ui, page):
    Cover(fw, ui, page, (30, 60, 160))
    assert ground(fw) != 0
    tap(ui, page.win, DOWN, 5, 285)  # a touch whose lift the page it began on never has
    fw.fn('np_centred_open', None, C.c_void_p)(page.win)
    assert ground(fw) == 0
    tap(ui, page.win, UP, 5, 285)
    assert page.after() == 0


def test_a_page_off_centred_opened_over_it_leaves_the_centred_one_s_touch_nothing_to_show(fw, ui, mcl, st, page):
    Page(fw, ui, mcl, st, centred=0)
    page.tap(5, 285)
    assert page.after() == 0 and not ui.due('icons_fade')


@pytest.mark.parametrize('t, centred', [(MINIMAL, 0), (MODERN, 0), (CLASSIC, 0)])
def test_the_ipod_layout_keeps_its_icons(fw, ui, mcl, st, t, centred):
    page = Page(fw, ui, mcl, st, t, centred)
    page.page(2)
    page.tap(30, 250)
    assert page.after() == 0 and page.shown() == 1 and page.icons not in page.opacity and not page.ui.due('icons_fade')


def test_the_page_gone_stops_the_fade(fw, ui, page):
    page.ui.emit(page.win, O['EVT_DESTROY'])
    assert not page.ui.due('icons_fade') and fw.fn('np_centred', C.c_int)() == 0


# The ground: the cover's main colour

def picture(fw, ui, page, rows, pad=0, fmt=1, size=None, refused=0):
    """img_cover's image from rows of (r, g, b, a) pixels in AWTK's 32-bit format fmt, each line pad bytes past its
    pixels, said to be size (the rows' own by default), or refused by the image manager: the locks taken."""
    at = ((0, 1, 2, 3), (3, 2, 1, 0), (2, 1, 0, 3), (1, 2, 3, 0))[(fmt - 1) % 4]  # BITMAP_RGBA_AT: r, g, b, a's bytes
    data = b''.join(b''.join(bytes(px[at.index(k)] for k in range(4)) for px in row) + b'\xff' * pad for row in rows)
    pixels, locks = C.create_string_buffer(data, len(data)), []
    ui.set_str(page.cover, b'image', b'file:///tmp/cover.jpg')
    def load(owner, name, bitmap, *_):
        C.c_uint.from_address(bitmap).value, C.c_uint.from_address(bitmap + 4).value = size or (len(rows[0]), len(rows))
        C.c_ushort.from_address(bitmap + 14).value = fmt
        return refused
    fw.mock('widget_load_image', load)
    fw.mock('bitmap_lock_buffer_for_read', lambda bm, *_: locks.append(bm) or C.addressof(pixels))
    fw.mock('bitmap_get_line_length', lambda bm, *_: len(rows[0]) * 4 + pad)
    fw.fn('np_centred_cover', None)()
    return locks


class Cover:
    """img_cover's image, a 16 x 16 RGBA8888 picture: rgb, and over its first rows another, or others in turn."""
    def __init__(self, fw, ui, page, rgb, strip=None, rows=0):
        w = h = 16
        px = [(*rgb, 255)] * (w * h)
        strips = strip if strip and isinstance(strip[0], tuple) else [strip]
        for i in range(rows * w):
            px[i] = (*strips[i % len(strips)], 255)
        picture(fw, ui, page, [px[i:i + w] for i in range(0, w * h, w)])


def ground(fw):
    return fw.fn('np_ground', C.c_uint)()


def test_the_ground_is_the_cover_s_colour_darkened_its_saturation_held(fw, ui, page):
    Cover(fw, ui, page, (30, 60, 160))
    # 61 its brightest channel; the low ones raised so its saturation is 166 of 255
    assert ground(fw) == rgba(22 << 16 | 30 << 8 | 61)


def test_a_large_dark_field_outvotes_a_small_bright_strip(fw, ui, page):
    """Navy over three quarters, bright orange over a quarter: the navy's saturation's votes win."""
    Cover(fw, ui, page, (20, 40, 110), strip=(250, 140, 20), rows=4)
    r, g, b = (ground(fw) >> s & 255 for s in (0, 8, 16))
    assert b == 61 and r < g < b


@pytest.mark.parametrize('rgb', [(128, 128, 128), (20, 20, 20), (130, 120, 110)], ids=['grey', 'black', 'near grey'])
def test_a_cover_with_too_little_colour_has_its_own_grey(fw, ui, page, rgb):
    """Its average at 61 of 255: its lightness and its tint kept."""
    Cover(fw, ui, page, rgb)
    r, g, b = (v * 61 // 255 for v in rgb)
    assert ground(fw) == rgba(r << 16 | g << 8 | b)


def test_a_small_logo_on_grey_is_a_grey_cover(fw, ui, page):
    """Two bright orange samples of the 64: too little colour."""
    Cover(fw, ui, page, (128, 128, 128), strip=[(128, 128, 128)] * 4 + [(250, 140, 20)], rows=2)
    r, g, b = (ground(fw) >> s & 255 for s in (0, 8, 16))
    assert abs(r - b) < 6


def test_colour_spread_over_several_hues_counts(fw, ui, page):
    """A grey cover with a row of red, yellow, green, cyan and blue squares: no hue has enough on its own, all
    together do; the first of the hues with most wins."""
    Cover(fw, ui, page, (128, 128, 128),
          strip=[(255, 0, 0), (255, 255, 0), (0, 255, 0), (0, 255, 255), (0, 0, 255)], rows=2)
    r, g, b = (ground(fw) >> s & 255 for s in (0, 8, 16))
    assert r == g == 61 and b < 61  # yellow: two samples, as green and blue, the first hue of the three


def test_the_ground_is_painted_under_the_page_and_the_art_s_corners(fw, ui, page):
    Cover(fw, ui, page, (30, 60, 160))
    canvas = Canvas(fw)
    fw.fn('np_centred_paint', None, C.c_void_p, C.c_void_p)(page.win, canvas.p)
    assert canvas.rects == [(0, 0, 375, 320, ground(fw))] and canvas.fill == 0xff123456  # the fill set back
    canvas = Canvas(fw)
    fw.fn('np_centred_paint', None, C.c_void_p, C.c_void_p)(page.slide, canvas.p)
    assert canvas.rects == []  # not another's


def test_the_cover_flow_landing_stands_on_the_page_s_ground(fw, ui, mcl, st):
    """coverflow_land.c's landing on Centred: the art's box in the paper until the cover is read, then in its colour,
    asked at each paint."""
    page = Page(fw, ui, mcl, st, t=CLASSIC)
    land = fw.var('coverflow_land__land', Land)
    land.front, land.flat, land.win, land.art = 1, 1, page.win, page.cover
    paint = fw.fn('land_paint', None, C.c_void_p, C.c_void_p)
    w, h = (C.c_int.from_address(page.cover + O[k]).value for k in ('W_W', 'W_H'))
    def filled():
        canvas = Canvas(fw)
        paint(page.cover, canvas.p)
        assert canvas.fill == 0xff123456  # set back
        return canvas.rects
    assert ground(fw) == 0 and filled() == [(0, 0, w, h, 0xff000000)]
    Cover(fw, ui, page, (30, 60, 160))
    assert ground(fw) and filled() == [(0, 0, w, h, ground(fw))]
    land.front = land.win = land.art = 0


@pytest.mark.parametrize('layout', [0, 2])
def test_left_and_old_1x_have_no_ground_or_fade(fw, ui, mcl, st, layout):
    page = Page(fw, ui, mcl, st, centred=layout)
    Cover(fw, ui, page, (30, 60, 160))
    assert ground(fw) == 0 and page.run() == [] and page.shown()


@pytest.mark.parametrize('value, fade, colour', [(1, True, True), (5, False, True), (9, True, False),
                                                  (13, False, False), (17, True, True)])
def test_independent_fade_and_cover_colour(fw, ui, mcl, st, value, fade, colour):
    page = Page(fw, ui, mcl, st, centred=value)
    assert bool(decoded(fw, ui, page)) == colour
    assert bool(ground(fw)) == colour
    assert bool(page.run()) == fade
    assert page.shown() == (not fade)


def test_status_bar_offsets_the_seek_area(fw, ui, mcl, st):
    page = Page(fw, ui, mcl, st, centred=17)
    ui.place(page.win, 0, 30, 375, 290)
    page.run()
    page.tap(100, 30 + 245 + 19)
    assert not page.after()
    page.tap(100, 246)
    assert page.after()


def decoded(fw, ui, page, fmt=1, size=(8, 8), refused=0, rgb=(30, 60, 160), alpha=255):
    """img_cover's image all one colour, decoded to AWTK's 32-bit format fmt and said to be size (its buffer never
    under 8 x 8), or refused by the image manager: the locks taken on its buffer."""
    w, h = (max(n, 8) for n in size)
    return picture(fw, ui, page, [[(*rgb, alpha)] * w] * h, fmt=fmt, size=size, refused=refused)


@pytest.mark.parametrize('fmt', [1, 2, 3, 4])
def test_the_ground_reads_each_32_bit_format_s_channels(fw, ui, page, fmt):
    assert len(decoded(fw, ui, page, fmt)) == len(fw.calls('bitmap_unlock_buffer')) == 1
    assert ground(fw) == rgba(22 << 16 | 30 << 8 | 61)
    decoded(fw, ui, page, fmt, rgb=(250, 140, 20), alpha=127)  # its alpha too: no sample, so no ground
    assert ground(fw) == 0


@pytest.mark.parametrize('fmt, size, refused', [(5, (8, 8), 0), (0, (8, 8), 0), (1, (0, 8), 0), (1, (8, 0), 0),
                                              (1, (4097, 8), 0), (1, (8, 4097), 0), (1, (8, 8), 1)],
                         ids=['16 bit', 'no format', 'no width', 'no height', 'too wide', 'too tall', 'refused'])
def test_a_cover_that_cant_be_read_leaves_the_theme_s_ground(fw, ui, page, fmt, size, refused):
    """After one that was: the last cover's colour goes with it."""
    decoded(fw, ui, page)
    assert ground(fw) != 0
    assert decoded(fw, ui, page, fmt, size, refused) == [] and ground(fw) == 0  # not even locked


@pytest.mark.parametrize('size', [(4096, 8), (8, 4096)])
def test_a_cover_4096_px_a_side_is_read(fw, ui, page, size):
    decoded(fw, ui, page, size=size)
    assert ground(fw) == rgba(22 << 16 | 30 << 8 | 61)


def test_no_cover_leaves_the_theme_s_ground(fw, ui, page):
    decoded(fw, ui, page)
    ui.set_str(page.cover, b'image', b'')
    fw.fn('np_centred_cover', None)()
    assert ground(fw) == 0 and len(fw.calls('widget_load_image')) == 1  # the first cover's load only


@pytest.mark.parametrize('centred', [0, 1])
def test_playing_blur_tracks_auto_light_and_repaints_the_bar_on_load_and_clear(fw, ui, mcl, st, centred):
    from test_coverflow import Bitmaps, rgba
    page = Page(fw, ui, mcl, st, centred=centred, BLUR_0_=1)
    pixels = rgba(16, 16, lambda x, y: (180, 20, 50, 255))
    images = Bitmaps(fw, {'cover': (16, 16, pixels)})
    ui.set_str(page.cover, b'image', b'cover')
    ui.dirty.clear()
    fw.fn('np_centred_cover', None)()
    assert page.win in ui.invalidated() and ui.due('bar_repaint')
    image = images.made[0][1]
    dark = image[2]
    st.light, st.light_day = 2, 0
    noon = (C.c_int * 11)(0, 0, 12)
    apply = fw.fn('light_apply', None, C.c_void_p)
    apply(noon)
    apply(noon)
    assert image[2] > dark and len(images.made) == 1 and images.loads == ['cover', 'cover']
    ui.run(ui.due('bar_repaint')[0])
    ui.set_str(page.cover, b'image', b'')
    ui.dirty.clear()
    fw.fn('np_centred_cover', None)()
    assert not fw.fn('playing_blur', C.c_void_p)()
    assert page.win in ui.invalidated() and ui.due('bar_repaint')


@pytest.mark.parametrize('centred', [0, 1])
@pytest.mark.parametrize('how', ['no picture', 'unreadable', 'switched off'])
def test_the_last_covers_colours_go_with_it_and_the_next_covers_come(fw, ui, mcl, st, centred, how):
    from test_coverflow import Bitmaps, rgba
    page = Page(fw, ui, mcl, st, centred=centred, BLUR_0_=1)
    pixels = rgba(16, 16, lambda x, y: (180, 20, 50, 255))
    Bitmaps(fw, {'cover': (16, 16, pixels), 'next': (16, 16, pixels), 'play_defaultcover': (16, 16, pixels)})
    cover, blur = fw.fn('np_centred_cover', None), fw.fn('playing_blur', C.c_void_p)
    toggle = fw.fn('pod_click', C.c_int, C.c_void_p, C.c_void_p)
    ui.set_str(page.cover, b'image', b'cover')
    cover()
    assert blur()
    ui.run(ui.due('bar_repaint')[0])
    ui.dirty.clear()
    if how == 'switched off':
        toggle(POD['POD_BLUR'], None)
    else:
        ui.set_str(page.cover, b'image', b'play_defaultcover' if how == 'no picture' else b'gone')
        cover()
    assert not blur() and page.win in ui.invalidated() and ui.due('bar_repaint')
    if how == 'switched off':
        toggle(POD['POD_BLUR'], None)  # on again, over the same song
    else:
        ui.set_str(page.cover, b'image', b'next')
        cover()
    assert blur()


@pytest.mark.parametrize('was, now', [(0, 0), (0, 1), (1, 0), (1, 1)])
def test_a_live_theme_switch_gives_the_open_page_the_new_theme_s_blur_or_none(fw, ui, mcl, st, was, now):
    """Each theme has its own Blur word, Minimal's BLUR_0_ and Modern's BLUR_2_, its bit 0 Now Playing's."""
    from test_coverflow import Bitmaps, rgba
    page = Page(fw, ui, mcl, st, centred=0, BLUR_0_=was, BLUR_2_=now)
    pixels = rgba(16, 16, lambda x, y: (180, 20, 50, 255))
    images = Bitmaps(fw, {'cover': (16, 16, pixels)})
    ui.set_str(page.cover, b'image', b'cover')
    fw.fn('np_centred_cover', None)()
    blur = fw.fn('playing_blur', C.c_void_p)
    assert bool(blur()) == bool(was)
    fw.fn('settings__theme_pick', C.c_int, C.c_void_p, C.c_void_p)(MODERN['index'], None)
    assert st.theme == MODERN['index'] and bool(blur()) == bool(now)
    assert images.loads == ['cover'] * (was + now)  # read once for each theme that blurs it, never for one that doesn't


def test_a_press_on_light_mode_makes_the_open_page_s_blur_again_in_the_new_mode(fw, ui, mcl, st):
    from test_coverflow import Bitmaps, rgba
    page = Page(fw, ui, mcl, st, centred=0, BLUR_0_=1)
    pixels = rgba(16, 16, lambda x, y: (180, 20, 50, 255))
    images = Bitmaps(fw, {'cover': (16, 16, pixels)})
    ui.set_str(page.cover, b'image', b'cover')
    fw.fn('np_centred_cover', None)()
    image = images.made[0][1]
    dark = image[2]
    row = c_enum('SETTING_ACCENT')['SETTING_LIGHT']
    fw.fn('settings__setting_click', C.c_int, C.c_void_p, C.c_void_p)(row, None)  # its first press: Off to On
    assert image[2] > dark and images.loads == ['cover', 'cover'] and len(images.made) == 1  # the same picture, written again


def test_a_grey_cover_after_a_coloured_one_is_its_own_grey(fw, ui, page):
    decoded(fw, ui, page)
    decoded(fw, ui, page, rgb=(128, 128, 128))
    assert ground(fw) == rgba(30 << 16 | 30 << 8 | 30)


def test_the_page_is_painted_again_as_its_cover_is_read_and_off_centred_none_is(fw, ui, mcl, st, page):
    ui.dirty.clear()
    decoded(fw, ui, page)
    assert ui.invalidated() == [page.win]
    other = Page(fw, ui, mcl, st, centred=0)
    assert decoded(fw, ui, other) == [] and len(fw.calls('widget_load_image')) == 1  # Centred's own


def test_with_no_ground_nothing_is_painted(fw, ui, page):
    canvas = Canvas(fw)
    fw.fn('np_centred_paint', None, C.c_void_p, C.c_void_p)(page.win, canvas.p)
    assert canvas.rects == [] and canvas.fill == 0xff123456


def test_the_ground_is_under_full_screen_lyrics_column_too(fw, ui, page):
    """np_full makes the column, the slide_view's parent, black: the ground is painted over that, and over no other
    widget's ground, nor the column's while the lyrics are not full screen."""
    decoded(fw, ui, page)
    def rects(w):
        canvas = Canvas(fw)
        fw.fn('np_centred_paint', None, C.c_void_p, C.c_void_p)(w, canvas.p)
        return canvas.rects
    assert rects(page.col) == []
    page.st.np_full = 1
    assert rects(page.col) == [(0, 0, 225, 220, ground(fw))] and rects(page.slide) == [] and rects(page.title) == []


def test_a_fill_is_the_ground_at_its_alpha_or_black_at_it_with_none(fw):
    canvas = Canvas(fw)
    fill = fw.fn('ground_fill', None, C.c_void_p, C.c_uint, C.c_uint)
    fill(canvas.p, 0xff3d1e17, 0x80)
    assert canvas.fill == 0x803d1e17
    fill(canvas.p, 0, 0x60)
    assert canvas.fill == 0x60000000


@pytest.mark.parametrize('rgb, dark', [((200, 120, 100), (61, 36, 30)), ((255, 255, 255), (61, 61, 61)),
                                       ((90, 200, 40), (33, 61, 22)), ((30, 60, 160), (22, 30, 61))])
def test_light_mode_tints_the_paper_channel_by_channel(fw, ui, mcl, st, rgb, dark):
    page = Page(fw, ui, mcl, st, light=1)
    decoded(fw, ui, page, rgb=rgb)
    paper = fw.fn(ui_name(fw.lib, 'flat_page'), C.c_uint)()
    full = [v * 245 // 61 for v in dark]
    want = [(p * (255 - 46) + f * 46) // 255 for p, f in zip((paper >> 16 & 255, paper >> 8 & 255, paper & 255), full)]
    assert ground(fw) == rgba(want[0] << 16 | want[1] << 8 | want[2])


@pytest.mark.parametrize('t', [MINIMAL, CLASSIC], ids=['Minimal', 'Classic'])
def test_the_volume_over_centred_s_bar_papers_it_and_its_times_in_the_ground(fw, ui, mcl, st, t):
    """The times sit beside the bar, as Classic's: the volume takes their boxes and the bar's rows. The bar's track
    shows what is under it, so the progress is papered over first."""
    page = Page(fw, ui, mcl, st, t)
    Cover(fw, ui, page, (30, 60, 160))
    dialog = ui.widget(ui.wm, 'volume_dialog', 0, 0, 375, 320)
    vol = ui.widget(dialog, 'slider_vol', 0, 100, 375, 40)
    ui.ints[vol, b'max'], ui.ints[vol, b'value'] = 100, 40
    rounded = []
    fw.mock('canvas_fill_rounded_rect', lambda c, r, rr, color, radius, *_: rounded.append(
        (struct.unpack('<4i', C.string_at(r, 16)), C.c_uint.from_address(color).value)) or 0)
    canvas = Canvas(fw)
    fw.fn('vol_paint', None, C.c_void_p, C.c_void_p)(dialog, canvas.p)  # hides the dots: the number is the next paint's
    assert ui.shown[page.dots] == 0
    fw.fn('vol_paint', None, C.c_void_p, C.c_void_p)(dialog, canvas.p)
    assert [(t, font[1]) for t, _, font, *_ in canvas.texts] == [('40%', O['NP_CENT_PCT_PX'])]  # Classic's, a size down
    x, w1, gap = O['NP_CENT_BAR_X'], O['NP_CENT_TIME_W1'], O['NP_IPOD_TIME_GAP']
    lo, hi = ui.box(page.elapsed), ui.box(page.remain)
    assert (lo[0], lo[2], hi[0], hi[2]) == (x - gap - w1, w1, 375 - x + gap, w1)  # fitted as the page opened
    g, bar = ground(fw), (x, 245 + (20 - 4) // 2, 375 - 2 * x, 4)  # its NP_BAR_MINIMAL line
    assert {(*lo, g), (*hi, g), (*bar, g)} <= set(canvas.rects)
    assert rounded[0] == (bar, O['NP_CENT_TRACK'])


# The rule, sample by sample

def lattice(*parts):
    """64 samples: n of each (colour, n) in turn, opaque unless the colour brings its alpha; the rest mid grey."""
    px = [(*c, 255)[:4] for c, n in parts for _ in range(n)]
    return px + [(128, 128, 128, 255)] * (64 - len(px))


def main_colour(samples):
    """np_centred.c's header, sample by sample: the ground, 0xRRGGBB."""
    div = lambda a, b: a // b if a >= 0 else -(-a // b)  # C's
    seen = [px[:3] for px in samples if px[3] >= 128]
    vote, part = [0] * 12, [[0, 0, 0] for _ in range(12)]
    for r, g, b in seen:
        hi, lo = max(r, g, b), min(r, g, b)
        s = (hi - lo) * 255 // hi if hi else 0
        if hi <= 30 or s <= 40:  # too dark or too grey for a hue
            continue
        c = hi - lo
        hue = div((g - b) * 256, c) if hi == r else 512 + div((b - r) * 256, c) if hi == g else 1024 + div((r - g) * 256, c)
        k = hue % 1536 * 12 // 1536
        vote[k] += s
        part[k] = [t + v * s for t, v in zip(part[k], (r, g, b))]
    if sum(vote) < 64 * 13:  # its own grey
        return sum(sum(ch) // len(seen) * 61 // 255 << 16 - 8 * i for i, ch in enumerate(zip(*seen)))
    best = max(range(12), key=lambda k: (2 * vote[k] + vote[k - 1] + vote[(k + 1) % 12], -k))
    near = [(best + d) % 12 for d in (-1, 0, 1)]
    c = [sum(part[k][i] for k in near) // sum(vote[k] for k in near) for i in range(3)]
    c = [v * 61 // max(c) for v in c]
    lo, floor = min(c), 61 - 166 * 61 // 255
    if lo < floor:  # the saturation held
        c = [floor + (v - lo) * (61 - floor) // (61 - lo) for v in c]
    return c[0] << 16 | c[1] << 8 | c[2]


RED, ROSE, AMBER, LIME = (255, 0, 0), (255, 0, 64), (255, 64, 0), (64, 255, 0)
MINT, JADE, AZURE, VIOLET = (0, 255, 64), (0, 255, 128), (0, 64, 255), (64, 0, 255)
RULE = {  # the samples, and the ground worked by hand where the rule is a threshold's
    'a channel of 30 is too dark for a hue': (lattice(((30, 0, 0), 64)), 7 << 16),
    'one of 31 has one': (lattice(((31, 0, 0), 64)), 61 << 16 | 22 << 8 | 22),
    'a saturation of 40 is grey': (lattice(((102, 86, 86), 64)), 24 << 16 | 20 << 8 | 20),
    'one of 41 is a colour': (lattice(((124, 104, 104), 64)), 61 << 16 | 51 << 8 | 51),
    '831 votes in all are too few': (lattice((RED, 3), ((255, 189, 189), 1)), 32 << 16 | 29 << 8 | 29),
    '832 are enough': (lattice((RED, 3), ((255, 188, 188), 1)), 61 << 16 | 22 << 8 | 22),
    'the last row counts': (lattice(((128, 128, 128), 56), (RED, 8)), 61 << 16 | 22 << 8 | 22),
    'the low channels stay where the saturation is under 166': (lattice(((200, 120, 100), 64)), 61 << 16 | 36 << 8 | 30),
    'a sample votes its saturation': (lattice((RED, 20), ((180, 255, 200), 40)), None),  # fewer samples, more saturation
    'the bin after the winner counts toward its score': (lattice((RED, 23), (MINT, 22), (JADE, 9)), None),
    'the mean is taken before it is darkened': (lattice(((180, 90, 60), 16), ((250, 60, 20), 48)), 61 << 16 | 29 << 8 | 22),
    'a pale colour has its own hue': (lattice(((240, 150, 60), 20), ((255, 255, 0), 18), (MINT, 25)), None),
    'a neighbour counts half, red to rose': (lattice((AMBER, 20), (ROSE, 18), (MINT, 25)), None),
    'rose to red, and no more than half': (lattice((ROSE, 19), (AMBER, 18), (MINT, 26)), None),
    'lime to mint': (lattice((LIME, 20), (MINT, 18), (VIOLET, 25)), None),
    'mint to lime': (lattice((MINT, 20), (LIME, 18), (VIOLET, 25)), None),
    'azure to violet': (lattice((AZURE, 20), (VIOLET, 18), (AMBER, 25)), None),
    'violet to azure': (lattice((VIOLET, 20), (AZURE, 18), (AMBER, 25)), None),
    'both neighbours, the next the larger': (lattice((LIME, 10), (MINT, 20), (JADE, 14), (VIOLET, 19)), None),
    'both, the one before the larger': (lattice((LIME, 14), (MINT, 20), (JADE, 10), (VIOLET, 19)), None),
    'a sample under half opaque is none': (lattice(((250, 140, 20, 127), 32), ((20, 40, 110), 32)), 22 << 16 | 30 << 8 | 61),
    'one half opaque is': (lattice(((250, 140, 20, 128), 32), ((20, 40, 110), 32)), None),
    'nor in a grey cover': (lattice(((200, 200, 200, 127), 32), ((100, 100, 100), 32)), 23 << 16 | 23 << 8 | 23),
    'one opaque sample is a cover': (lattice(((0, 0, 0, 0), 63), ((100, 100, 100), 1)), 23 << 16 | 23 << 8 | 23),
}


@pytest.mark.parametrize('samples, colour', RULE.values(), ids=RULE)
def test_the_ground_by_the_rule(fw, ui, page, samples, colour):
    """Each sample of the lattice counted as the header says: an 8 x 8 picture is its lattice. A row with a value is
    hand-worked; a row with None is checked against main_colour, the rule written out again in Python."""
    want = main_colour(samples)
    assert colour in (None, want)
    picture(fw, ui, page, [samples[i:i + 8] for i in range(0, 64, 8)])
    assert ground(fw) == rgba(want)


def test_the_lattice_is_the_middles_of_an_8_by_8_grid_whatever_the_picture_s_size_and_stride(fw, ui, page):
    samples = lattice((AMBER, 20), (ROSE, 18), (MINT, 25))
    rows = [[(0, 0, 255, 255)] * 24 for _ in range(40)]  # blue wherever no sample is read
    for j in range(8):
        for i in range(8):
            rows[40 * (2 * j + 1) // 16][24 * (2 * i + 1) // 16] = samples[8 * j + i]
    picture(fw, ui, page, rows, pad=5)
    assert ground(fw) == rgba(main_colour(samples))


def test_a_hue_is_256_a_sixth_of_the_way_round(fw):
    hue = fw.fn('np_centred__hue', C.c_uint, *[C.c_int] * 5)
    wheel = [(255, 0, 0), (255, 255, 0), (0, 255, 0), (0, 255, 255), (0, 0, 255), (255, 0, 255)]
    assert [hue(r, g, b, 255, 255) for r, g, b in wheel] == [0, 256, 512, 768, 1024, 1280]
    assert (hue(250, 150, 50, 250, 200), hue(50, 250, 150, 250, 200), hue(150, 50, 250, 250, 200)) == (128, 640, 1152)
    assert hue(255, 0, 1, 255, 255) == 1535 and hue(0, 1, 0, 1, 1) == 512  # red wraps; the least range there is
    assert hue(128, 128, 128, 128, 0) == 0  # a grey has none
