"""patch/theme_pictures.c: a picked theme's pictures (FORMAT.md, level 4) from the pick's copies, each head checked
before stock's decoder sees it, read once at the first draw of a start the failed-start guard counts, kept in a
bitmap of our own and drawn: bar.png over the flat status bar, select.png behind the selected row, playing.png under
Now Playing and backdrop.png under the lists."""
import ctypes as C
import math
import struct
import zlib

import pytest

from conftest import O, block, rgba
from test_card_theme import DST, INDEX, PICK, TRY, card, start, theme_file  # noqa: F401 (card: a fixture)
from test_nav_loop import Clock, stock_bytes  # noqa: F401 (stock_bytes: a fixture)
from test_nav_paint import Canvas, gradient_hook, paint_bg, rect, strings, style_color, system_bar, world  # noqa: F401 (world: a fixture)
from test_nav_painters import Canvas as RowCanvas
from test_nav_painters import Ui, g, library
from test_nav_painters import paint_bg as paint_rows

BAR, SELECT = PICK + '.bar.png', PICK + '.select.png'
CAP = 128 << 10  # CT_FILE_MAX
OPAQUE, RGBA8888, BGRA8888 = 1, 1, 3  # BITMAP_FLAG_OPAQUE; the formats


def chunk(tag, body):
    return struct.pack('>I', len(body)) + tag + body + struct.pack('>I', zlib.crc32(tag + body))


def png(w, h, kind=2, depth=8, interlace=0, alpha=255):
    """A PNG of w x h, each pixel (x, y, 7) to 15 and alpha (RGBA, kind 6), its rows unfiltered."""
    ch = 4 if kind == 6 else 3
    raw = b''.join(b'\0' + bytes(c for x in range(w) for c in (x & 15, y & 15, 7, alpha)[:ch]) for y in range(h))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, depth, kind, 0, 0, interlace)) +
            chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def decode(data):
    """stb's answer for an 8-bit RGB or RGBA PNG of unfiltered rows: (w, h, its RGBA8888 bytes), or None."""
    try:
        w, h, _, kind = struct.unpack('>IIBB', data[16:26])
        at, idat = 8, b''
        while at < len(data) and data[at + 4:at + 8] != b'IEND':  # as stb, nothing after IEND read
            n, tag = struct.unpack('>I4s', data[at:at + 8])
            idat += data[at + 8:at + 8 + n] if tag == b'IDAT' else b''
            at += 12 + n
        raw = zlib.decompress(idat)
    except (struct.error, zlib.error):
        return None
    ch = 4 if kind == 6 else 3
    if len(raw) != h * (1 + w * ch):
        return None
    rows = [raw[y * (1 + w * ch) + 1:(y + 1) * (1 + w * ch)] for y in range(h)]
    return w, h, b''.join(bytes(c for x in range(w) for c in (*r[x * ch:x * ch + 3], r[x * ch + 3] if ch == 4 else 255))
                          for r in rows)


class Pictures:
    """The image manager over the copies (widget_load_image decodes a file:// name's PNG as stb does, to fmt, else
    answers 1), the bitmaps the C makes (bitmap_create_ex: None runs out of memory), and the draws."""
    def __init__(self, fw, card, fmt=RGBA8888, size=None):
        self.fw, self.card, self.fmt, self.size = fw, card, fmt, size
        self.loads, self.unloads, self.draws, self.nine, self.made, self.destroyed, self.pixels = [], [], [], [], {}, [], {}
        self.memory = True
        fw.mock('widget_load_image', self.load)
        fw.mock('widget_unload_image', lambda w, bm, *_: self.unloads.append(bm) or 0)
        fw.mock('bitmap_lock_buffer_for_read', lambda bm, *_: C.addressof(self.pixels[bm][0]))
        fw.mock('bitmap_lock_buffer_for_write', lambda bm, *_: C.addressof(self.pixels[bm][0]))
        fw.mock('bitmap_get_line_length', lambda bm, *_: self.pixels[bm][1])
        fw.mock('bitmap_create_ex', self.create)
        fw.mock('bitmap_destroy', lambda bm, *_: self.destroyed.append(bm) or 0)
        fw.mock('canvas_draw_image', lambda c, bm, src, dst, *_: self.draws.append((self.name(bm), rect(src), rect(dst))) or 0)
        fw.mock('canvas_draw_image_patch9', lambda c, bm, dst, *_: self.nine.append((self.name(bm), rect(dst))) or 0)

    def load(self, w, url, bm, *_):
        url = C.string_at(url).decode()
        self.loads.append(url)
        got = decode(self.card.files.get(url.removeprefix('file://'), b''))
        if not got:
            return 1
        w, h, data = got
        if self.fmt == BGRA8888:
            data = b''.join(data[i:i + 4][2::-1] + data[i + 3:i + 4] for i in range(0, len(data), 4))
        w, h = self.size or (w, h)
        stride = 4 * w + 8  # a line longer than the picture, as a decoder may give
        pixels = C.create_string_buffer(b''.join(data[y * 4 * w:(y + 1) * 4 * w].ljust(stride, b'\xee') for y in range(h)))
        self.pixels[bm] = (pixels, stride)
        C.memmove(bm, struct.pack('<IIIHH', w, h, stride, 0, self.fmt), 16)
        return 0

    def create(self, w, h, line, fmt, *_):
        if not self.memory:
            return 0
        bm = block(self.fw, size=0x48)
        C.memmove(bm, struct.pack('<IIIHH', w, h, line, 0, fmt), 16)
        self.pixels[bm] = (C.create_string_buffer(h * line), line)
        self.made[bm] = len(self.made)
        return bm

    def name(self, bm):
        return self.made.get(bm)

    def picture(self, n):
        """The nth bitmap made: (w, h, flags, format, its pixels)."""
        bm = list(self.made)[n]
        w, h, line, flags, fmt = struct.unpack('<IIIHH', C.string_at(bm, 16))
        return w, h, flags, fmt, self.pixels[bm][0].raw[:h * line]


def picked(fw, card, files, theme='compact', lines=(), base=None, **config):
    """A start of theme picked (on base, else its own), with the copies files (name: bytes) beside its theme.txt."""
    card.files.update({PICK: theme_file(b'name Pictures', b'base ' + (base or theme).encode(), *lines)} |
                      {f'{PICK}.{name}': data for name, data in files.items()})
    strings(fw)
    start(fw, THEME=INDEX[theme], THEME_ID='pictures', **config)


def bar_paint(fw, world, pics):
    canvas = Canvas(fw)
    pics.__init__(fw, pics.card, pics.fmt, pics.size)  # over Canvas's own image mocks
    bar = system_bar(fw, world)
    paint_bg(fw, bar, canvas)
    return canvas, bar


# The bar
def test_a_picks_bar_is_drawn_over_the_flat_bar_at_its_own_size(fw, card, world):
    pics = Pictures(fw, card)
    picked(fw, card, {'bar.png': png(375, 26)})
    canvas, _ = bar_paint(fw, world, pics)
    assert canvas.fills[0][:4] == (0, 0, 375, 26) and pics.draws == [(0, (0, 0, 375, 26), (0, 0, 375, 26))]
    assert pics.loads == ['file://' + BAR] and len(pics.unloads) == 1  # the manager's copy let go at once
    w, h, flags, fmt, data = pics.picture(0)
    assert (w, h, flags & OPAQUE, fmt) == (375, 26, OPAQUE, BGRA8888)  # RGB: the screen's order, copied whole
    assert data[:8] == bytes((7, 0, 0, 255, 7, 0, 1, 255)) and data[4 * 375 * 25 + 4 * 300:][:4] == bytes((7, 9, 12, 255))


def test_a_bar_with_alpha_stays_rgba_and_blends(fw, card, world):
    pics = Pictures(fw, card, fmt=BGRA8888)  # the decoder's order is read, whatever it is
    picked(fw, card, {'bar.png': png(375, 30, kind=6, alpha=128)}, theme='minimal')
    bar_paint(fw, world, pics)
    w, h, flags, fmt, data = pics.picture(0)
    assert (w, h, flags & OPAQUE, fmt) == (375, 30, 0, RGBA8888) and data[4:8] == bytes((1, 0, 7, 128))


@pytest.mark.parametrize('theme, look, drawn', [('modern', 0, 1), ('compact', 3, 0)])
def test_every_flat_bar_has_it_and_classics_gloss_none(fw, card, world, theme, look, drawn):
    """Modern's own bar is flat; Status Bar: Classic's gloss is its own."""
    pics = Pictures(fw, card)
    picked(fw, card, {'bar.png': png(375, 30)}, theme, STATUSBAR=look)
    bar_paint(fw, world, pics)
    assert len(pics.draws) == drawn


@pytest.mark.parametrize('first', [True, False])
def test_pictures_not_read_by_the_counts_end_are_never_read(fw, card, world, first):
    """Each decode falls in the seconds the guard counts: a set read before the count goes off stays drawn (the
    backdrop too, under a window), one not read by then is never read."""
    clock = Clock(fw)
    pics = Pictures(fw, card)
    picked(fw, card, {'bar.png': png(375, 26), 'backdrop.png': png(375, 320)})
    canvas, bar = bar_paint(fw, world, pics) if first else (Canvas(fw), system_bar(fw, world))
    clock.now += 15001
    fw.fn('card_theme_poll', None)()
    pics = Pictures(fw, card)
    paint_bg(fw, bar, canvas)
    paint_bg(fw, world.window('localmusic_page', 'window', box=(0, 26, 375, 294)), canvas)
    assert TRY not in card.files and len(pics.draws) == 2 * first and not pics.loads


def test_the_pictures_are_read_once_and_a_bad_one_not_again(fw, card, world):
    pics = Pictures(fw, card)
    picked(fw, card, {'bar.png': png(375, 26)[:-40]})  # cut short: its head passes, the decoder refuses it
    paint_bg(fw, *reversed(bar_paint(fw, world, pics)))
    assert pics.loads == ['file://' + BAR] and not pics.draws and not pics.made


# The selection
def selection(fw, card, files, theme='compact', base=None, width=375, lines=(), hold=None, **config):
    """A lit list of four rows (width wide: a grid's tiles under half the list's) on a pick's start, its second
    selected and painted: (Pictures, canvas)."""
    picked(fw, card, files, theme, lines, base, **config)
    ui = Ui(fw)
    for flag, value in (('g_backlight_status', 1), ('g_usblink_status', 0), ('g_poweroff_state', 0)):
        g(fw, flag, value)
    view = ui.add('scroll_view', ui.window('localmusic_page'), (0, 26, 375, 294), 'scroll_view_list')
    view.byte_at(O['VIEW_VERTICAL']).value, view.int_at(O['VIEW_CONTENT_H']).value = 1, 4 * 48
    for i in range(4):
        ui.add('button', ui.add('list_item', view, (0, i * 48, width, 48)), (0, 0, width, 48), f'row{i}').clickable()
    view.props.update({'_ringnav_count': 4, '_ringnav_scope': 1, '_ringnav_index': 1})
    if hold:
        hold('qm_dialog', C.c_void_p).value = view.parent.addr
        hold('paint_w', C.c_void_p).value = ui.add('label', view.children[1].children[0]).addr
    canvas = Canvas(fw)
    pics = Pictures(fw, card)
    fw.fn('navigation__paint_selection', None, C.c_void_p, C.c_void_p)(view.addr, canvas.p)
    return pics, canvas


@pytest.mark.parametrize('tile, ink', [(True, 0xffffff), (False, 0x17181c)])
def test_hold_ink_follows_the_selection_that_was_drawn(fw, card, st, tile, ink):
    lines = (b'controls raised', b'color bg #111111', b'color select #121212', b'color select-text #ffffff')
    pics, _ = selection(fw, card, {'select.png': png(12, 32)} if tile else {}, lines=lines, hold=st)
    assert bool(pics.nine) == tile
    assert style_color(fw, rgba(0xaaaaaa), b'text_color') == rgba(ink)


@pytest.mark.parametrize('theme', ['compact', 'modern', 'minimal'])
def test_a_picks_tile_is_the_selected_rows_ground_by_nine_patch(fw, card, theme):
    """In place of Modern's bar and Minimal's card: the row's whole width, the tile copied as it came."""
    pics, canvas = selection(fw, card, {'select.png': png(12, 32, kind=6)}, theme)
    assert pics.nine == [(0, (0, 48, 375, 48))] and not canvas.fills and not canvas.rounded
    assert pics.picture(0)[:4] == (12, 32, 0, RGBA8888)


@pytest.mark.parametrize('theme', ['compact', 'minimal'])
@pytest.mark.parametrize('files, width', [({'bar.png': png(375, 26)}, 375),
                                          ({'select.png': png(12, 32)}, 120)])  # a grid's tile keeps its own
def test_with_no_tile_or_on_a_grid_the_selection_is_the_themes_own(fw, card, theme, files, width):
    pics, canvas = selection(fw, card, files, theme, width=width)
    assert not pics.nine and (canvas.fills or canvas.rounded)


@pytest.mark.parametrize('lines, x, y, radius', [((), 6, 0, 24), ((b'corners 8 10 2',), 10, 2, 8), ((b'corners 30 10 2',), 10, 2, 22)])
def test_under_rounded_corners_a_corners_line_shapes_the_selected_rows_bar(fw, card, lines, x, y, radius):
    """Compact's bar: SEL_INSET in and a pill without the line; with it, in by its X and Y, its corners its radius,
    a pill's at most. Each end's part pixels reach as far in as the corner's arc."""
    _, canvas = selection(fw, card, {}, lines=(b'accent #336699', *lines), ROUNDED=1)
    rows = {}
    for fx, fy, w, h, color in canvas.fills:
        rows.setdefault(fy, []).append((fx, w, color))
    assert sorted(rows) == list(range(48 + y, 96 - y))
    whole = {fy: [(fx, w) for fx, w, _ in row if w > 1] for fy, row in rows.items()}
    assert all(len(v) == 1 for v in whole.values())
    corner = {*range(48 + y, 48 + y + radius), *range(96 - y - radius, 96 - y)}
    for fy, row in rows.items():  # between the corners, and at a pill's middle: the bar's whole width, one fill
        assert fy in corner or row == [(x, 375 - 2 * x, row[0][2])]
    assert whole[72] == [(x, 375 - 2 * x)] and len(rows[72]) == 1
    top = radius - math.sqrt(radius / 4 - 1 / 64)  # how far in the arc is an eighth of a pixel down the corner
    assert whole[48 + y] == whole[95 - y] and abs(whole[48 + y][0][0] - x - top) <= 1


def test_a_corners_lines_bar_keeps_a_leading_cover_inside_it(fw, card):
    """sel_shape: the bar's box, and its radius held to what keeps the cover's corner in, measured in that box."""
    picked(fw, card, {}, lines=(b'accent #336699', b'corners 32 6 2'))
    ui = Ui(fw)
    row = ui.add('list_item', ui.window('localmusic_page'), (0, 0, 300, 40))
    ui.add('image', row, (10, 2, 36, 36))
    box = (C.c_int * 4)(0, 0, 300, 40)
    assert fw.fn('navigation__sel_shape', C.c_int, C.c_void_p, C.c_void_p)(row.addr, box) == 4
    assert list(box) == [6, 2, 288, 36]


@pytest.mark.parametrize('rounded, box', [(0, ((0, 48, 375, 48), 0)), (1, ((10, 50, 355, 44), 8))])
def test_minimals_card_takes_a_corners_line_under_rounded_corners_alone(fw, card, rounded, box):
    _, canvas = selection(fw, card, {}, 'minimal', lines=(b'accent #336699', b'corners 8 10 2'), ROUNDED=rounded)
    assert [(r, radius) for r, _, radius in canvas.rounded] == [box] and not canvas.fills


@pytest.mark.parametrize('theme', ['modern', 'compact'])
@pytest.mark.parametrize('mark', [b'dot #112233', b'chevron', b'none', None])
def test_explicit_home_mark_replaces_the_selection_picture(fw, card, theme, mark):
    lines = (b'home mark ' + mark,) if mark else ()
    picked(fw, card, {'select.png': png(12, 32)}, theme, lines=lines)
    view, _ = library(fw, Ui(fw), name='home_page')
    view.props.update({'_ringnav_count': 4, '_ringnav_scope': 0, '_ringnav_index': 2})
    canvas = RowCanvas(fw)
    pics = Pictures(fw, card)
    paint_rows(fw, view, canvas)
    assert bool(pics.nine) == (mark is None)
    assert not canvas.rects  # no fallback band behind the mark
    assert [b[1] for b in canvas.boxes] == ([rgba(0x112233)] if mark == b'dot #112233' else [])


@pytest.mark.parametrize('pitch', [32, 48])
def test_home_prompt_keeps_its_shape_and_uses_the_selected_text(fw, card, pitch):
    lines = (b'home mark prompt', b'list mark none', b'color bg #111111', b'color select #111111',
             b'color select-text #ffb4d1')
    picked(fw, card, {'select.png': png(60, 30)}, lines=lines)
    view, _ = library(fw, Ui(fw), name='home_page', pitch=pitch)
    view.props.update({'_ringnav_count': 4, '_ringnav_scope': 0, '_ringnav_index': 2})
    canvas = RowCanvas(fw)
    pics = Pictures(fw, card)
    paint_rows(fw, view, canvas)
    assert not pics.nine and not canvas.boxes
    top = 2 * pitch + pitch // 2 - 8
    assert canvas.rects == [((15 + min(y, 15 - y), top + y, 3, 1), rgba(0xffb4d1)) for y in range(16)]


@pytest.mark.parametrize('mark', [b'dot #e86a24', b'prompt'])
def test_home_mark_leaves_other_lists_selection_picture_alone(fw, card, mark):
    pics, _ = selection(fw, card, {'select.png': png(12, 32)}, 'modern', lines=(b'home mark ' + mark,))
    assert pics.nine == [(0, (0, 48, 375, 48))]


def test_minimal_homes_dot_stays(fw, card):
    """Minimal's Home marks its row with a dot in the text's colour: a tile there would lie under that text."""
    picked(fw, card, {'select.png': png(12, 32)}, 'minimal')
    view, _ = library(fw, Ui(fw), name='home_page')
    view.props.update({'_ringnav_count': 4, '_ringnav_scope': 0, '_ringnav_index': 2})
    canvas = RowCanvas(fw)
    pics = Pictures(fw, card)
    paint_rows(fw, view, canvas)
    assert not pics.nine and [b[0] for b in canvas.boxes] == [(25, 117, 6, 6)]


@pytest.mark.hostile('theme_pictures.c:tp_read')
@pytest.mark.parametrize('w, h, theme', [(2, 32, 'compact'), (12, 2, 'compact'), (129, 32, 'compact'), (12, 65, 'modern')])
def test_a_tile_out_of_its_box_is_refused(fw, card, w, h, theme):
    pics, _ = selection(fw, card, {'select.png': png(w, h, kind=6)}, theme)
    assert not pics.loads and not pics.nine


# Now Playing
def window_paint(fw, card, st, world, files, name='playing_page', np=True, theme='compact', kind='window', page=None,
                 box=(0, 26, 375, 294), **config):
    """A pick's start, then a window of name (Now Playing's: st.np_win, its slide_view st.np_slide on page) under the
    bar painted: Pictures."""
    picked(fw, card, files, theme, **config)
    win = world.window(name, kind, box=box)
    if np:
        st('np_win', C.c_void_p).value = win
        st('np_open_layout').value = fw.fn('np_layout', C.c_int)()
    if page is not None:
        st('np_slide', C.c_void_p).value = world.add(win, 'slide_view', 'slide_view', value=page)
    canvas = Canvas(fw)
    pics = Pictures(fw, card)
    paint_bg(fw, win, canvas)
    return pics


def test_now_playing_has_its_picture_centred_under_its_widgets(fw, card, st, world):
    pics = window_paint(fw, card, st, world, {'playing.png': png(300, 200, kind=6, alpha=9)})
    assert pics.draws == [(0, (0, 0, 300, 200), (37, 47, 300, 200))]
    assert pics.picture(0)[2:4] == (0, RGBA8888)  # alpha: blended over the page


@pytest.mark.parametrize('clip, band', [((0, 0, 375, 320), (0, 271, 375, 41)),
                                        ((50, 280, 80, 40), (50, 280, 80, 32)), ((0, 0, 30, 30), None)])
@pytest.mark.parametrize('blur', [False, True])
def test_volume_repaints_only_its_band_of_the_picture(fw, card, st, world, clip, band, blur):
    from test_nav_paint import volume, vol_paint
    picked(fw, card, {'playing.png': png(30, 20), 'backdrop.png': png(40, 30)}, lines=(b'color bg #112233',))
    dialog, *_ = volume(fw, world, st, under='playing_page', np=True)
    win = st('np_win', C.c_void_p).value
    world.box(win, 0, 26, 375, 294)
    canvas = Canvas(fw)
    pics = Pictures(fw, card)
    if blur:
        fw.var('np_centred__blur', C.c_void_p).value = pics.create(375, 320, 375 * 4, BGRA8888)
    paint_bg(fw, win, canvas)
    before = list(pics.draws)
    assert len(before) == 2 + blur
    if blur:
        assert before[0] == (0, (0, 26, 375, 294), (0, 0, 375, 294))
    canvas.clip = clip
    clips = []
    fw.mock('canvas_set_clip_rect', lambda c, r, *_: clips.append(rect(r)))
    vol_paint(fw, dialog, canvas)
    assert clips == ([band, clip] if band else [])
    assert pics.draws == before * (2 if band else 1)
    assert (0, 271, 375, 41, rgba(0x112233)) in canvas.fills
    assert canvas.texts[-1][0] == 'Volume 37'
    assert all(world[st(name, C.c_void_p).value].visible for name in ('np_slider', 'np_elapsed'))


def test_classic_restores_the_blur_under_the_progress_reflection_before_drawing_volume(fw, card, st, world):
    from test_nav_paint import volume, vol_paint
    picked(fw, card, {}, theme='classic-light')
    dialog, *_ = volume(fw, world, st, under='playing_page', np=True, beside=True)
    win = st('np_win', C.c_void_p).value
    world.box(win, 0, 26, 375, 294)
    canvas = Canvas(fw)
    pics = Pictures(fw, card)
    fw.var('np_centred__blur', C.c_void_p).value = pics.create(375, 320, 375 * 4, BGRA8888)
    clips = []
    fw.mock('canvas_set_clip_rect', lambda c, r, *_: clips.append(rect(r)))
    vol_paint(fw, dialog, canvas)
    assert clips[::2] == [(16, 273, 46, 16), (313, 273, 46, 16), (66, 283, 243, O['SCRUB_REFLECT_ROWS'])]
    assert clips[1::2] == [canvas.clip] * 3
    assert pics.draws[:3] == [(0, (0, 26, 375, 294), (0, 0, 375, 294))] * 3


@pytest.mark.parametrize('page', [0, 1])
@pytest.mark.parametrize('glass', [False, True])
def test_centred_volume_restores_the_page_under_the_speakers_and_track(fw, card, st, world, page, glass):
    from test_nav_paint import volume, vol_paint
    lines = (b'playing lock centred',) + ((b'material glass',) if glass else ())
    picked(fw, card, {'playing.png': png(30, 20), 'backdrop.png': png(40, 30)}, lines=lines)
    dialog, *_ = volume(fw, world, st, under='playing_page', np=True, beside=True)
    win = st('np_win', C.c_void_p).value
    st('np_open_layout').value = 1
    st('np_slide', C.c_void_p).value = world.add(win, 'slide_view', 'slide_view', value=page)
    fw.fn('np_centred_open', None, C.c_void_p)(win)
    canvas = Canvas(fw)
    pics = Pictures(fw, card)
    paint_bg(fw, win, canvas)
    before = list(pics.draws)
    assert len(before) == 2 - page
    clips = []
    fw.mock('canvas_set_clip_rect', lambda c, r, *_: clips.append(rect(r)))
    vol_paint(fw, dialog, canvas)
    assert clips[::2] == [(16, 247, 46, 16), (313, 247, 46, 16), (66, 245, 243, 20) if glass else (66, 253, 243, 4)]
    assert pics.draws == before * 4


@pytest.mark.parametrize('layout, drawn', [(0, 1), (1, 0)])
def test_volume_puts_the_centred_picture_back_only_on_a_layout_the_theme_draws(fw, card, st, world, layout, drawn):
    from test_nav_paint import volume, vol_paint
    picked(fw, card, {'playing.png': png(30, 20)})
    dialog, *_ = volume(fw, world, st, under='playing_page', np=True)
    win = st('np_win', C.c_void_p).value
    world.box(win, 0, 26, 375, 294)
    st('np_open_layout').value = layout
    canvas = Canvas(fw)
    pics = Pictures(fw, card)
    paint_bg(fw, win, canvas)
    assert pics.loads and len(pics.draws) == drawn  # read on both layouts
    fw.mock('canvas_set_clip_rect', lambda *_: 0)
    vol_paint(fw, dialog, canvas)
    assert len(pics.draws) == 2 * drawn


def test_a_one_pixel_picture_is_read(fw, card, st, world):
    assert len(window_paint(fw, card, st, world, {'playing.png': png(1, 1)}).draws) == 1


@pytest.mark.parametrize('page, drawn', [(0, ['backdrop', 'playing']), (1, ['backdrop']), (2, ['backdrop'])])
def test_now_playing_has_its_picture_on_its_art_page_only(fw, card, st, world, page, drawn):
    """Not under the lyrics, info or visualizer page: those pages show through to the window, the backdrop stays."""
    pics = window_paint(fw, card, st, world, {'playing.png': png(30, 20), 'backdrop.png': png(40, 30)}, page=page)
    assert [['playing', 'backdrop'][n] for n, _, _ in pics.draws] == drawn


@pytest.mark.parametrize('files, repainted', [({'playing.png': png(30, 20)}, 1), ({'backdrop.png': png(40, 30)}, 0)])
def test_a_page_change_repaints_all_of_now_playing_under_a_picture(fw, card, st, world, files, repainted):
    """The picture reaches past the slide's box: its going or coming is the whole window again, from the slide_view's
    change hook (visualizer.c's); with no picture a page change repaints only what it did."""
    window_paint(fw, card, st, world, files, page=0)
    win, slide = st('np_win', C.c_void_p).value, st('np_slide', C.c_void_p).value
    fw.fn('visualizer_attach', None, C.c_void_p)(win)
    world[slide].props['value'] = 1
    world.invalid.clear()
    for run in world.on(slide, O['EVT_VALUE_CHANGED']):
        run()
    assert world.invalid.count((win, None)) == repainted


@pytest.mark.parametrize('name, np, centred', [('playing_page', True, 1), ('localmusic_page', False, 0)])
def test_a_left_picture_stays_off_other_pages_and_centred(fw, card, st, world, name, np, centred):
    pics = window_paint(fw, card, st, world, {'playing.png': png(300, 200)}, name, np, NPCENTRED=centred)
    assert not pics.draws


@pytest.mark.parametrize('line', [b'playing lock centred', b'playing icons keep'])
def test_a_centred_theme_draws_the_backdrop_then_the_art_page_picture(fw, card, st, world, line):
    pics = window_paint(fw, card, st, world, {'playing.png': png(30, 20), 'backdrop.png': png(40, 30)},
                        lines=(line,), NPCENTRED=2)
    assert [n for n, _, _ in pics.draws] == [1, 0]


@pytest.mark.parametrize('name, lines, square', [
    ('playing.png', (b'playing lock centred',), True),
    ('backdrop.png', (b'playing icons keep',), True),
    ('backdrop.png', (b'playing lock centred', b'backdrop menus'), False),
    ('playing.png', (), False),
])
def test_centred_cover_keeps_its_rounding_only_on_a_plain_ground(fw, card, st, world, name, lines, square):
    window_paint(fw, card, st, world, {name: png(375, 320)}, lines=lines, NPCENTRED=1, theme='minimal')
    win = st('np_win', C.c_void_p).value
    fw.fn('np_centred_open', None, C.c_void_p)(win)
    cover = st('np_cover', C.c_void_p).value = world.add(win, 'img_cover', 'image', (83, 12, 209, 209))
    canvas = Canvas(fw)
    fw.fn('navigation__paint_cover', None, C.c_void_p, C.c_void_p)(cover, canvas.p)
    assert bool(canvas.fills) == (not square)


@pytest.mark.parametrize('glass', [True, False])
@pytest.mark.parametrize('name', ['playing.png', 'backdrop.png', None])
def test_over_a_blur_only_glass_with_no_picture_under_the_cover_fills_corners(fw, card, st, world, name, glass):
    lines = (b'playing lock centred', *(b'material glass',) * glass)
    window_paint(fw, card, st, world, {name: png(375, 320)} if name else {}, lines=lines,
                 NPCENTRED=1, theme='compact', ROUNDED=1)
    win = st('np_win', C.c_void_p).value
    fw.fn('np_centred_open', None, C.c_void_p)(win)
    cover = st('np_cover', C.c_void_p).value = world.add(win, 'img_cover', 'image', (83, 12, 209, 209))
    pics = Pictures(fw, card)
    blur = pics.create(375, 320, 375 * 4, BGRA8888, 0)
    C.memmove(pics.pixels[blur][0], bytes((0x88, 0x44, 0x22, 0xff)) * (375 * 320), 375 * 320 * 4)
    fw.var('np_centred__blur', C.c_void_p).value = blur
    canvas = Canvas(fw)
    fw.fn('navigation__paint_cover', None, C.c_void_p, C.c_void_p)(cover, canvas.p)
    assert bool(canvas.fills) == (name is None and glass)  # a blur without glass is drawn square
    # Only the blur shows around the corners. No rim crosses the art's straight edges.
    for x, y, w, h, c in canvas.fills:
        assert (x + w <= 13 or x >= 209 - 13) and (y + h <= 13 or y >= 209 - 13)
        assert c | 0xff000000 == rgba(0x224488)


def test_fullscreen_centred_picture_and_slide_reach_the_last_row(fw, card, st, world):
    screen = (0, 0, 375, 320)
    pics = window_paint(fw, card, st, world, {'playing.png': png(375, 320)}, box=screen,
                        lines=(b'playing lock centred', b'playing slide 0 0 375 320'))
    assert pics.draws == [(0, screen, screen)]
    assert fw.fn('theme_pictures_slides', C.c_int, C.c_int, C.c_int)(374, 319)


@pytest.mark.hostile('theme_pictures.c:tp_read')
@pytest.mark.parametrize('w, h', [(376, 200), (300, 321)])
def test_a_now_playing_picture_past_375_by_320_is_refused(fw, card, st, world, w, h):
    pics = window_paint(fw, card, st, world, {'playing.png': png(w, h)})
    assert not pics.loads and not pics.draws


# The backdrop
def test_a_window_has_the_backdrop_from_the_screens_top_under_the_bar(fw, card, st, world):
    pics = window_paint(fw, card, st, world, {'backdrop.png': png(375, 320, kind=6, alpha=100)}, 'localmusic_page', False)
    assert pics.draws == [(0, (0, 0, 375, 320), (0, -26, 375, 320))]
    w, h, flags, fmt, data = pics.picture(0)
    assert (flags & OPAQUE, fmt) == (OPAQUE, BGRA8888) and data[:8] == bytes((7, 0, 0, 255, 7, 0, 1, 255))  # alpha dropped


@pytest.mark.parametrize('name, shown', [('home_page', True), ('localmusic_page', True), ('sysset_page', False),
                                          ('playset_page', False), ('localclass_page', False), ('playing_page', False)])
def test_menu_backdrop_stays_on_home_and_library(fw, card, st, world, name, shown):
    pics = window_paint(fw, card, st, world, {'backdrop.png': png(40, 30)}, name, False,
                        lines=(b'backdrop menus', b'color bg #112233'))
    assert bool(pics.draws) == shown
    st('paint_w', C.c_void_p).value = world.add(world.top, 'list_view_set', 'list_view')
    assert gradient_hook(fw, [rgba(0)])[0][0] == (0 if shown else rgba(0x112233))


@pytest.mark.parametrize('lines, behind_settings', [((b'backdrop menus',), False), ((), True)])
def test_homes_backdrop_follows_the_list_through_settings_and_return(fw, card, st, world, lines, behind_settings):
    from test_coverflow import Home
    picked(fw, card, {'backdrop.png': png(40, 30)}, lines=(b'color bg #112233', *lines))
    home = fw.var('coverflow_home__home', Home)
    home.win = world.window('home_page')
    home.list = world.add(home.win, 'list_view_home', 'list_view')
    home.sets = world.add(home.win, 'list_view_homeset', 'list_view')
    world[home.sets].visible = 0
    canvas, pics = Canvas(fw), Pictures(fw, card)

    def check(view, shown):
        assert world[view].visible
        pics.draws.clear()
        paint_bg(fw, home.win, canvas)
        assert bool(pics.draws) == shown
        st('paint_w', C.c_void_p).value = view
        assert gradient_hook(fw, [rgba(0)])[0][0] == (0 if shown else rgba(0x112233))

    check(home.list, True)
    world.invalid.clear()
    fw.fn('coverflow_home__home_settings', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    check(home.sets, behind_settings)
    assert fw.fn('coverflow_home_back', C.c_int, C.c_void_p)(home.win)
    check(home.list, True)
    # The wallpaper extends below the list. Both swaps must repaint the whole window.
    assert world.invalid.count((home.win, None)) == (0 if behind_settings else 2)
    world[home.list].visible = 0
    home.lib = world.add(home.win, 'list_view_homelib', 'list_view')
    check(home.lib, True)


def test_now_playing_has_the_backdrop_then_its_picture(fw, card, st, world):
    pics = window_paint(fw, card, st, world, {'backdrop.png': png(40, 30), 'playing.png': png(30, 20)})
    assert pics.draws == [(1, (0, 0, 40, 30), (0, -26, 40, 30)), (0, (0, 0, 30, 20), (172, 137, 30, 20))]


@pytest.mark.parametrize('name, kind, np, centred', [('coverflow_page', 'window', False, 0),
                                                     ('saverscreen_page', 'window', False, 0), ('playing_page', 'window', True, 1),
                                                     ('sortselect_dialog', 'dialog', False, 0)])
def test_a_page_painting_its_own_frame_or_a_dialog_has_no_backdrop(fw, card, st, world, name, kind, np, centred):
    """Painted first, it still reads the pictures, inside the guard's seconds."""
    pics = window_paint(fw, card, st, world, {'backdrop.png': png(40, 30)}, name, np, kind=kind, NPCENTRED=centred)
    assert not pics.draws and pics.loads == ['file:///mnt/data/q2pod-theme.pick.backdrop.png']


def test_a_paint_of_no_widget_reads_none(fw, card, world):
    picked(fw, card, {'backdrop.png': png(40, 30)})
    canvas = Canvas(fw)
    pics = Pictures(fw, card)
    fw.fn('theme_pictures_paint', None, C.c_void_p, C.c_void_p)(None, canvas.p)
    assert not pics.loads and not pics.draws


@pytest.mark.hostile('theme_pictures.c:tp_read')
@pytest.mark.parametrize('w, h', [(376, 320), (375, 321)])
def test_a_backdrop_past_375_by_320_is_refused(fw, card, st, world, w, h):
    pics = window_paint(fw, card, st, world, {'backdrop.png': png(w, h)}, 'localmusic_page', False)
    assert not pics.loads and not pics.draws


def list_ground(fw, card, st, world, files, name='setting_page', kind='window', widget='list_view'):
    """A list's black ground (ringnav_style_gradient's bg_color stop) once a pick's window painted: the stop."""
    pics = window_paint(fw, card, st, world, files, 'localmusic_page', False)
    st('paint_w', C.c_void_p).value = world.add(world.window(name, kind), 'list_view_set', widget)
    assert pics.loads
    return gradient_hook(fw, [rgba(0)])[0][0]


def test_a_lists_ground_clears_over_the_backdrop(fw, card, st, world):
    assert list_ground(fw, card, st, world, {'backdrop.png': png(40, 30)}) == 0


@pytest.mark.parametrize('files, name, kind, widget', [({'bar.png': png(375, 26)}, 'setting_page', 'window', 'list_view'),
                                                       ({'backdrop.png': png(40, 30)}, 'setting_page', 'window', 'view'),
                                                       ({'backdrop.png': png(40, 30)}, 'sort_dialog', 'dialog', 'list_view'),
                                                       ({'backdrop.png': png(40, 30)}, 'coverflow_page', 'window', 'list_view')])
def test_a_ground_with_no_backdrop_under_it_stays(fw, card, st, world, files, name, kind, widget):
    assert list_ground(fw, card, st, world, files, name, kind, widget) == rgba(0)


@pytest.mark.parametrize('name, blur, clears', [('home_page', True, True), ('home_page', False, False),
                                                ('localmusic_page', True, False)])
def test_through_glass_a_lists_ground_clears_only_over_homes_blur(fw, card, st, world, name, blur, clears):
    from test_coverflow import Home
    window_paint(fw, card, st, world, {}, 'home_page', False, lines=(b'material glass',))
    home = fw.var('coverflow_home__home', Home)
    home.win = world.top
    home.art = world.add(home.win, 'img_homeart', 'image')
    home.blur = 1 if blur else None
    win = home.win if name == 'home_page' else world.window(name)
    st('paint_w', C.c_void_p).value = world.add(win, 'list', 'list_view')
    assert (gradient_hook(fw, [rgba(0)])[0][0] == 0) == clears


# Only the pick's, only past the guard
def test_a_pick_with_pictures_alone_is_counted_and_set_aside_at_two(fw, card, world):
    pics = Pictures(fw, card)
    picked(fw, card, {'bar.png': png(375, 26)})
    assert card.files[TRY] == b'1'
    bar_paint(fw, world, pics)
    assert len(pics.draws) == 1


def test_the_second_failed_start_of_a_pick_with_pictures_reads_none(fw, card, world):
    pics = Pictures(fw, card)
    card.files[TRY] = b'2'
    picked(fw, card, {'bar.png': png(375, 26)})
    bar_paint(fw, world, pics)
    assert PICK not in card.files and BAR not in card.files and not pics.loads and not pics.draws


def test_a_start_that_cant_keep_count_reads_none(fw, card, world):
    pics = Pictures(fw, card)
    card.fail_rename = True
    picked(fw, card, {'bar.png': png(375, 26)})
    bar_paint(fw, world, pics)
    assert not pics.loads and not pics.draws


@pytest.mark.parametrize('count', [None, b'2'])
def test_a_pick_with_all_six_files_runs_both_levels_or_neither(fw, card, world, count):
    from test_theme_fonts import BOLD_TTF, REGULAR_TTF, Faces
    pics, faces = Pictures(fw, card), Faces(fw, card)
    if count:
        card.files[TRY] = count
    picked(fw, card, {'regular.ttf': REGULAR_TTF, 'bold.ttf': BOLD_TTF, 'bar.png': png(375, 26), 'select.png': png(3, 3, 6),
                      'playing.png': png(4, 2), 'backdrop.png': png(375, 320)},
           lines=(b'color bg #e9dfc9', b'color text #2b1d12', b'color select #b8471f', b'color select-text #f3ebda'))
    bar_paint(fw, world, pics)
    if count:
        assert not faces.maps and not pics.loads and not [p for p in card.files if p.startswith(PICK)]
        assert faces.draw('default', 'A') == 'default'
        return
    assert card.files[TRY] == b'1' and [p for _, p in faces.made] == [PICK + '.regular.ttf', PICK + '.bold.ttf']
    assert len(pics.loads) == len(pics.made) == 4 and len(pics.draws) == 1
    assert faces.draw('default', 'A') == 'regular.ttf' and faces.draw('bold', 'C') == 'bold.ttf'


@pytest.mark.parametrize('theme', ['classic-light', 'classic-modern'])
def test_classic_and_classic_modern_draw_no_picture(fw, card, world, theme):
    pics = Pictures(fw, card)
    files = {'bar.png': png(375, 26), 'select.png': png(12, 32)}
    pics, _ = selection(fw, card, files, theme, base='compact')
    bar_paint(fw, world, pics)
    assert not pics.loads and not pics.draws and not pics.nine
    assert not {C.string_at(c[1][0]).decode() for c in fw.calls('fw_fopen')} & {BAR, SELECT}


def test_copies_with_no_pick_are_never_read(fw, card, world):
    """After a power cut among a pick's moves: copies there, no theme.txt of the pick's, the Studio's file running."""
    pics = Pictures(fw, card)
    card.files.update({BAR: png(375, 26), DST: theme_file(b'accent #112233', b'color bg #101010')})
    strings(fw)
    start(fw, THEME=INDEX['compact'])
    assert card.files[TRY] == b'1'
    bar_paint(fw, world, pics)
    assert not pics.loads and not pics.draws and not [c for c in fw.calls('fw_fopen') if C.string_at(c[1][0]) == BAR.encode()]


@pytest.mark.parametrize('theme', ['compact', 'classic-light', 'classic-modern'])
def test_with_no_pick_the_hooks_make_no_stock_call(fw, card, world, theme):
    """So a theme with no pick draws and traces as before."""
    card.files[DST] = theme_file(b'accent #112233', b'color bg #101010')
    strings(fw)
    start(fw, THEME=INDEX[theme])
    win, canvas, r = world.window('localmusic_page'), Canvas(fw), (C.c_int * 4)(0, 48, 375, 48)
    before = len(fw.calls())
    fw.fn('theme_pictures_paint', None, C.c_void_p, C.c_void_p)(win, canvas.p)
    fw.fn('theme_pictures_bar', None, C.c_void_p, C.c_void_p)(win, canvas.p)
    assert fw.fn('theme_pictures_select', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p)(win, canvas.p, r) == 0
    assert fw.fn('theme_pictures_ground', C.c_int)() == 0 and fw.calls()[before:] == []


# Hostile copies: the head is checked before the decoder sees a byte of it
def head_of(data, at, value):
    return data[:at] + value + data[at + len(value):]


BAR_PNG = png(375, 26)


@pytest.mark.hostile('theme_pictures.c:tp_read')
@pytest.mark.parametrize('data', [
    b'', BAR_PNG[:28],  # no whole head
    b'\xff\xd8\xff\xe0' + BAR_PNG[4:],  # a JPEG's start
    head_of(BAR_PNG, 1, b'Q'), head_of(BAR_PNG, 11, b'\x0e'), head_of(BAR_PNG, 12, b'IDAT'),  # no PNG, no IHDR first
    head_of(BAR_PNG, 16, b'\x01'), head_of(BAR_PNG, 17, b'\x01'), head_of(BAR_PNG, 20, b'\x01'),
    head_of(BAR_PNG, 21, b'\x01'),  # 65,536 px and more
    head_of(BAR_PNG, 18, b'\x00\x00'), head_of(BAR_PNG, 22, b'\x00\x00'),  # none
    head_of(BAR_PNG, 18, b'\x01\x78'), head_of(BAR_PNG, 22, b'\x00\x1f'),  # 376 wide, 31 high: past the bar's box
    head_of(BAR_PNG, 24, b'\x10'), head_of(BAR_PNG, 24, b'\x04'),  # 16 or 4 bits a channel
    head_of(BAR_PNG, 25, b'\x03'), head_of(BAR_PNG, 25, b'\x00'), head_of(BAR_PNG, 25, b'\x04'),  # palette, grey
    head_of(BAR_PNG, 26, b'\x01'), head_of(BAR_PNG, 27, b'\x01'),  # unknown compression or filter
    head_of(BAR_PNG, 28, b'\x01'),  # interlaced
    BAR_PNG + b'\0' * (CAP + 1 - len(BAR_PNG))])  # past CT_FILE_MAX
def test_a_copy_out_of_shape_never_reaches_the_decoder(fw, card, world, data):
    pics = Pictures(fw, card)
    picked(fw, card, {'bar.png': data})
    bar_paint(fw, world, pics)
    assert not pics.loads and not pics.draws


BACKDROP_PNG = png(40, 30)


@pytest.mark.hostile('theme_pictures.c:tp_read')
@pytest.mark.parametrize('data', [b'', BACKDROP_PNG[:28], head_of(BACKDROP_PNG, 25, b'\x03'), head_of(BACKDROP_PNG, 28, b'\x01'),
                                  BACKDROP_PNG + b'\0' * (CAP + 1 - len(BACKDROP_PNG))])
def test_a_backdrop_out_of_shape_never_reaches_the_decoder(fw, card, st, world, data):
    pics = window_paint(fw, card, st, world, {'backdrop.png': data}, 'localmusic_page', False)
    assert not pics.loads and not pics.draws


@pytest.mark.hostile('theme_pictures.c:tp_read')
def test_a_picture_at_the_cap_is_read(fw, card, world):
    pics = Pictures(fw, card)
    picked(fw, card, {'bar.png': BAR_PNG + b'\0' * (CAP - len(BAR_PNG))})
    bar_paint(fw, world, pics)
    assert pics.loads and len(pics.draws) == 1


@pytest.mark.hostile('theme_pictures.c:tp_read')
@pytest.mark.parametrize('fmt, size', [(1, (376, 26)), (1, (375, 25)), (0, None), (5, None)])
def test_a_decoder_answer_not_as_the_head_said_is_let_go(fw, card, world, fmt, size):
    pics = Pictures(fw, card, fmt=fmt, size=size)
    picked(fw, card, {'bar.png': BAR_PNG})
    bar_paint(fw, world, pics)
    assert pics.loads and len(pics.unloads) == 1 and not pics.made and not pics.draws


@pytest.mark.parametrize('stride', [375 * 4 - 1, 0xffffffff])
def test_a_short_or_overflowing_row_stride_is_rejected_before_locking(fw, card, world, stride):
    picked(fw, card, {'bar.png': BAR_PNG})
    canvas = Canvas(fw)
    pics = Pictures(fw, card)
    fw.mock('bitmap_get_line_length', lambda *_: stride)
    paint_bg(fw, system_bar(fw, world), canvas)
    assert len(pics.unloads) == 1 and not fw.calls('bitmap_lock_buffer_for_read')


def test_a_copy_that_cant_be_written_is_destroyed(fw, card, world):
    picked(fw, card, {'bar.png': BAR_PNG})
    canvas = Canvas(fw)
    pics = Pictures(fw, card)
    fw.mock('bitmap_lock_buffer_for_write', lambda bm, *_: 0)
    paint_bg(fw, system_bar(fw, world), canvas)
    assert pics.destroyed == list(pics.made) != [] and len(pics.unloads) == 1 and not pics.draws


def test_no_memory_for_the_copy_draws_none(fw, card, world):
    pics = Pictures(fw, card)
    picked(fw, card, {'bar.png': BAR_PNG})
    canvas = Canvas(fw)
    pics = Pictures(fw, card)
    pics.memory = False
    paint_bg(fw, system_bar(fw, world), canvas)
    assert len(pics.unloads) == 1 and not pics.draws


def cover_page(fw, card, st, world, files, lines=()):
    picked(fw, card, files, lines=lines)
    win = world.window('playing_page')
    st('np_win', C.c_void_p).value = win
    st('np_open_layout').value = fw.fn('np_layout', C.c_int)()
    parent = world.add(win, 'art_page')
    cover = world.add(parent, 'img_cover', 'image', (7, 9, 8, 8), image='album')
    st('np_cover', C.c_void_p).value = cover
    canvas = Canvas(fw)
    pics = Pictures(fw, card, fmt=BGRA8888)
    card.files['album'] = png(4, 4, 6, alpha=128)
    opacity = []
    fw.mock('widget_set_opacity', lambda w, value, *_: opacity.append((w, value)))
    return cover, pics, opacity, canvas, lambda: paint_bg(fw, parent, canvas)


@pytest.mark.parametrize('layout', [b'left', b'centred'])
def test_mask_scales_alpha_and_keeps_the_result_until_the_cover_or_palette_changes(fw, card, st, world, layout):
    cover, pics, opacity, canvas, paint = cover_page(fw, card, st, world, {
        'mask.png': png(2, 2, 6, alpha=128), 'overlay.png': png(10, 10, 6)}, (b'playing lock ' + layout,))
    pair = fw.fn('theme_pictures_pair', None, C.c_int)
    pair(0)
    paint()
    assert opacity == [(cover, 0)]
    draws = [(1, (0, 0, 8, 8), (7, 9, 8, 8)), (0, (0, 0, 10, 10), (6, 8, 10, 10))]
    assert pics.draws == draws and len(pics.made) == 2  # overlay and one cover
    assert pics.picture(1)[4][-4:] == bytes((3, 3, 7, 64))
    fw.fn('theme_cover_overlay', None, C.c_void_p, C.c_void_p)(cover, canvas.p)
    assert pics.draws == draws  # the masked cover has its overlay already
    paint()
    assert pics.draws == draws * 2 and len(pics.loads) == len(pics.unloads) == 3
    world[cover].props['image'] = 'changed'
    card.files['changed'] = png(5, 5, 6)
    paint()
    assert pics.picture(2)[4][-4:] == bytes((4, 4, 7, 128))
    pair(1)
    paint()
    assert opacity[-1] == (cover, 255) and pics.destroyed == list(pics.made)[1:]
    assert len(pics.draws) == 6


@pytest.mark.parametrize('w, h, last', [(8, 4, (5, 3)), (4, 8, (3, 5))])
def test_a_masked_cover_not_square_shows_its_middle_unstretched(fw, card, st, world, w, h, last):
    _, pics, _, _, paint = cover_page(fw, card, st, world, {'mask.png': png(2, 2, 6)})
    card.files['album'] = png(w, h, 6)
    paint()
    assert pics.picture(0)[4][-4:] == bytes((*last, 7, 255))  # stretched, it was the corner: (7, 3) or (3, 7)


@pytest.mark.parametrize('spin', [False, True])
def test_mask_alpha_rounds_down_for_every_pair_of_bytes(fw, card, spin):
    pics = Pictures(fw, card)
    cover = pics.create(256, 256, 1024, RGBA8888)
    frame = pics.create(256, 256, 1024, RGBA8888) if spin else cover
    pics.pixels[cover][0].raw = b''.join(bytes((1, 2, 3, a)) * 256 for a in range(256))
    mask = C.create_string_buffer(struct.pack('<II', 256, 256) + bytes(range(256)) * 256)
    apply = fw.fn('theme_pictures__mask_cover', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_int)
    assert apply(frame, cover if spin else None, mask, 0)
    assert pics.picture(-1)[4][3::4] == bytes(a * b // 255 for a in range(256) for b in range(256))


@pytest.mark.parametrize('spin, writes', [(True, [False]), (False, [True, False]), (True, [True, False])])
def test_failed_output_lock_releases_each_cover_once_and_retries(fw, card, st, world, spin, writes):
    cover, pics, opacity, _, paint = cover_page(fw, card, st, world, {'mask.png': png(3, 5, 6)},
                                                lines=(b'cover spin',) if spin else ())
    locks = iter(writes)  # first the crop, then the mask
    fw.mock('bitmap_lock_buffer_for_write', lambda bm, *_: C.addressof(pics.pixels[bm][0]) if next(locks) else 0)
    paint()
    assert not pics.draws and not opacity
    assert sorted(map(pics.name, pics.destroyed)) == ([0, 1] if spin and writes[0] else [0])
    fw.mock('bitmap_lock_buffer_for_write', lambda bm, *_: C.addressof(pics.pixels[bm][0]))
    paint()
    assert opacity == [(cover, 0)] and len(pics.draws) == 1


@pytest.mark.parametrize('w, h, last', [(8, 1, (3, 1)), (1, 8, (1, 3))])
def test_resizing_the_same_cover_replaces_both_spin_buffers(fw, card, st, world, w, h, last):
    cover, pics, opacity, _, paint = cover_page(fw, card, st, world, {'mask.png': png(2, 2, 6)}, (b'cover spin',))
    paint()
    old = list(pics.made)
    world.box(cover, 7, 9, w, h)
    paint()
    assert len(old) == 2 and sorted(pics.destroyed) == sorted(old)
    assert opacity == [(cover, 0), (cover, 255), (cover, 0)]
    assert pics.draws[-1] == (3, (0, 0, w, h), (7, 9, w, h))
    assert pics.picture(3)[4][-4:] == bytes((*last, 7, 128))  # crop to at least one source row or column


def test_a_hidden_cover_is_left_alone(fw, card, st, world):
    cover, pics, opacity, _, paint = cover_page(fw, card, st, world, {'mask.png': png(2, 2, 6)})
    world[cover].visible = 0
    paint()
    assert not pics.draws and not opacity
    world[cover].visible = 1
    paint()
    assert opacity == [(cover, 0)] and len(pics.draws) == 1


@pytest.fixture
def poll(fw, stock_bytes):
    """A real UI pass, including its existing slide check and idle sleep."""
    for at in ('KEY_LOCKOUT', 'BOOT_KEY_GUARD', 'RETURN_RELEASE_LATCH', 'BC_IDLE'):
        stock_bytes(O[at], 1)
    run = fw.fn('ringnav_sleep', C.c_int, C.c_void_p)
    return lambda: run(None)


@pytest.mark.parametrize('line, ms', [(b'cover spin', 33), (b'cover spin 25', 25), (b'cover spin 400', 400),
                                      (b'cover spin 24', 0), (b'cover spin 401', 0), (b'cover spin x', 0),
                                      (b'cover spin 50 60', 0), (b'cover spin 33\ncover spin x', 0),
                                      (b'cover spin\ncover spin 401', 0), (b'cover spin 50\ncover spin 25', 25),
                                      (b'cover spin 50\ncover spins 25', 50), (b'cover spin 50\ncover turn 25', 50)])
def test_cover_spin_turns_the_one_cropped_copy_while_a_song_plays(fw, card, st, world, poll, line, ms):
    clock, playing = Clock(fw), [2]
    fw.mock('mclGetPlayStatus', lambda *_: playing[0])
    g(fw, 'g_backlight_status', 1)
    _, pics, _, _, paint = cover_page(fw, card, st, world, {'mask.png': png(8, 8, 6)}, lines=(line,))
    shown = []
    fw.mock('widget_invalidate_force', lambda w, r, *_: shown.append(rect(r)) or 0)
    paint()
    loads, made = len(pics.loads), len(pics.made)
    assert not pics.destroyed and made == (2 if ms else 1)  # a second cover only for spin
    assert bool(st('np_spin', C.c_void_p).value) == bool(ms)
    for _ in range(45):  # 45 steps: 90 degrees
        clock.now += max(ms, 25)
        poll()
        paint()
    assert shown == ([(7, 9, 8, 8)] * 45 if ms else [])
    assert len(pics.loads) == loads and len(pics.made) == made  # no load, no new bitmap a step
    assert pics.picture(made - 1)[4][4:8] == (bytes((0, 3, 7, 128)) if ms else bytes((0, 0, 7, 128)))
    clock.now += ms - 1
    poll()
    clock.now += 1
    playing[0] = 3
    poll()
    assert len(shown) == (45 if ms else 0)  # not yet due, then paused
    assert fw.calls('sleep_ms')[-1][1][0] == O['IDLE_SLEEP_MS']


def test_a_delayed_spin_takes_one_step_per_poll_and_returns_upright(fw, card, st, world):
    clock, poll = Clock(fw), fw.fn('theme_pictures_poll', None)
    fw.mock('mclGetPlayStatus', lambda *_: 2)
    _, pics, _, _, paint = cover_page(fw, card, st, world, {'mask.png': png(2, 2, 6, alpha=128)}, (b'cover spin',))
    paint()
    upright = pics.picture(1)[4]
    # The top centre samples the 4 x 4 cover every sixth of a turn, keeping the mask's alpha.
    for x, y in [(0, 1), (0, 3), (2, 3), (3, 3), (3, 1), (2, 0)]:
        for _ in range(30):
            clock.now += 1000
            poll()
        paint()
        assert pics.picture(1)[4][16:20] == bytes((x, y, 7, 64))
    assert pics.picture(1)[4] == upright and pics.loads.count('album') == 1 and len(pics.made) == 2


@pytest.mark.parametrize('lock', ['read', 'write'])
def test_a_busy_spin_buffer_keeps_the_last_frame_and_retries_on_repaint(fw, card, st, world, lock):
    clock = Clock(fw)
    fw.mock('mclGetPlayStatus', lambda *_: 2)
    cover, pics, opacity, _, paint = cover_page(fw, card, st, world, {'mask.png': png(8, 8, 6)}, (b'cover spin',))
    paint()
    upright = pics.picture(1)[4]
    clock.now += 33
    fw.fn('theme_pictures_poll', None)()
    locks = iter([False, True])
    fw.mock('bitmap_lock_buffer_for_' + lock, lambda bm, *_: C.addressof(pics.pixels[bm][0]) if next(locks) else 0)
    unlocked = []
    fw.mock('bitmap_unlock_buffer', lambda bm, *_: unlocked.append(pics.name(bm)) or 0)
    paint()
    assert pics.picture(1)[4] == upright and unlocked == ([0] if lock == 'write' else [])
    paint()  # no further tick
    assert pics.picture(1)[4] != upright and pics.draws == [(1, (0, 0, 8, 8), (7, 9, 8, 8))] * 3
    assert opacity == [(cover, 0)] and not pics.destroyed and len(pics.made) == 2


@pytest.mark.parametrize('away', ['hidden', 'dark', 'other page', 'not on top'])
def test_cover_spin_takes_no_step_while_the_cover_is_not_seen(fw, card, st, world, poll, away):
    clock = Clock(fw)
    fw.mock('mclGetPlayStatus', lambda *_: 2)
    g(fw, 'g_backlight_status', 1)
    cover, _, _, _, paint = cover_page(fw, card, st, world, {'mask.png': png(8, 8, 6)}, lines=(b'cover spin',))
    shown = []
    fw.mock('widget_invalidate_force', lambda w, r, *_: shown.append(rect(r)) or 0)
    paint()
    if away == 'hidden':
        world.nodes[cover].visible = 0
    if away == 'dark':
        g(fw, 'g_backlight_status', 0)
    if away == 'other page':
        st('np_slide', C.c_void_p).value = world.add(world.top, 'slide_view', value=1)
    if away == 'not on top':
        world.window('localmusic_page')
    clock.now += 1000
    before = len(fw.calls('widget_get_visible'))
    poll()
    assert not shown
    checks = [args[0] for _, args in fw.calls('widget_get_visible')[before:]]
    assert checks.count(cover) == (away == 'hidden')


@pytest.mark.parametrize('under, steps', [('playing_page', 1), ('localmusic_page', 0)])
def test_cover_spin_under_volume_only_on_now_playing(fw, card, st, world, poll, under, steps):
    clock = Clock(fw)
    fw.mock('mclGetPlayStatus', lambda *_: 2)
    g(fw, 'g_backlight_status', 1)
    *_, paint = cover_page(fw, card, st, world, {'mask.png': png(8, 8, 6)}, lines=(b'cover spin',))
    shown = []
    fw.mock('widget_invalidate_force', lambda w, r, *_: shown.append(rect(r)) or 0)
    paint()
    if under != 'playing_page':
        world.window(under)
    world.window('volume_dialog', 'dialog')
    clock.now += 1000
    poll()
    assert shown == [(7, 9, 8, 8)] * steps


def test_no_memory_for_the_spin_frame_keeps_a_still_cover(fw, card, st, world, poll):
    Clock(fw)
    g(fw, 'g_backlight_status', 1)
    fw.mock('mclGetPlayStatus', lambda *_: 2)
    cover, pics, opacity, _, paint = cover_page(fw, card, st, world, {'mask.png': png(3, 5, 6, alpha=128)},
                                               lines=(b'cover spin',))
    fw.mock('bitmap_create_ex', lambda *args: 0 if pics.made else pics.create(*args))
    paint()
    assert opacity == [(cover, 0)] and pics.picture(0)[4][-4:] == bytes((3, 3, 7, 64))
    assert not st('np_spin', C.c_void_p).value
    poll()
    paint()
    assert len(pics.draws) == 2 and pics.loads.count('album') == 1 and len(fw.calls('bitmap_create_ex')) == 2


@pytest.mark.parametrize('lines', [(), (b'cover spin',)])
@pytest.mark.parametrize('failure', ['no image', 'no memory', 'bad format', 'invalid mask', 'too large', 'no mask',
                                     'no name', 'too tall', 'other layout'])
def test_unusable_mask_leaves_stock_cover_visible_with_its_overlay(fw, card, st, world, failure, lines):
    files = {'overlay.png': png(6, 6, 6)}
    if failure != 'no mask':
        files['mask.png'] = png(4, 4, 2 if failure == 'invalid mask' else 6)
    cover, pics, opacity, canvas, paint = cover_page(fw, card, st, world, files, lines)
    paint_bg(fw, st('np_win', C.c_void_p).value, canvas)
    if failure == 'no image':
        del card.files['album']
    if failure == 'no memory':
        pics.memory = False
    if failure == 'bad format':
        pics.fmt = 9
    if failure == 'too large':
        world.box(cover, 7, 9, 257, 8)
    if failure == 'no name':
        del world[cover].props['image']
    if failure == 'too tall':
        world.box(cover, 7, 9, 8, 257)
    if failure == 'other layout':
        st('np_open_layout').value = 1
    paint()
    assert not opacity and not pics.draws and not st('np_spin', C.c_void_p).value
    fw.fn('theme_cover_overlay', None, C.c_void_p, C.c_void_p)(cover, canvas.p)
    x, y = ((side - 6) // 2 for side in world.at(cover)[2:])
    # a layout the theme doesn't draw gets no overlay either
    assert pics.draws == ([] if failure == 'other layout' else [(0, (0, 0, 6, 6), (x, y, 6, 6))])
    if failure == 'invalid mask':
        assert pics.loads == ['file://' + PICK + '.overlay.png']
