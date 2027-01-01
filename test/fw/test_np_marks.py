"""Now Playing's marks in the flat look (np_marks.c, Modern's and Classic Modern's): More, the play mode and the heart stay stock's images,
unseen, and are drawn on their parent in the flat look's plain glyphs, the half's. Classic's and Minimal's stay stock's."""
import ctypes as C
import struct

import pytest

import host
from conftest import O
from test_card_theme import DST, PICK, PAIR, card, theme_file  # noqa: F401 (fixture)
from test_theme_pictures import Pictures, png
from test_nav_playing import CLASSIC, MINIMAL, MODERN, THEMES, Now, theme, ui, st  # noqa: F401 (fixtures)

CLASSIC_MODERN = THEMES[3]

MARKS = ('img_more', 'img_playmode', 'img_fav')
GLYPHS = {'play_more': 'np_more', 'play_moredown': 'np_more_q', 'play_fav': 'np_heart_on', 'play_unfav': 'np_heart_off',
          'play_order': 'np_order', 'play_random': 'np_shuffle', 'play_cycle': 'np_repeat', 'play_cycle1': 'np_repeat1'}


class Page:
    """Now Playing with its three marks, stock's images on the page, opened under theme t."""
    def __init__(self, fw, ui, mcl, st, t, light=0, images=(None, 'play_order', 'play_unfav'), nested=False):
        """More names no image, as on the Q2: stock draws it as its style's background, by its state."""
        theme(fw, st, t, light)
        self.fw, self.ui, self.opacity = fw, ui, {}
        fw.mock('widget_set_opacity', lambda w, v, *_: self.opacity.__setitem__(w, v))
        # stock answers an image that names none with null, not the default
        fw.mock('widget_get_prop_str', lambda w, key, default, *_:
                0 if C.string_at(key) == b'image' and (w, b'image') not in ui.strs else ui.str_ptr(w, C.string_at(key), default))
        self.now = Now(fw, ui, mcl, st, opened=False)
        self.parent = ui.widget(self.now.art_page, 'view_buttons', 0, 0, 375, 225) if nested else self.now.win
        self.marks = [ui.widget(self.parent, name, 300 + 10 * i, 250, 40, 40) for i, name in enumerate(MARKS)]
        for w, image in zip(self.marks, images):
            if image:
                ui.set_str(w, b'image', image.encode())
        assert self.now.open() == 41

    def paint(self, w=None, fill=None):
        """np_marks on w (the page): the images loaded, and where each was drawn."""
        loads, draws, self.sources = [], [], []
        def load(owner, name, bitmap, *_):
            loads.append(C.string_at(name).decode())
            C.memmove(bitmap, struct.pack('<II', 32, 32), 8)
            return 0
        self.fw.mock('widget_load_image', load)
        def draw(c, b, s, d, *_):
            self.sources.append(struct.unpack('<4i', C.string_at(s, 16)))
            draws.append(struct.unpack('<4i', C.string_at(d, 16)))
        self.fw.mock('canvas_draw_image', draw)
        lcd, raw = (C.c_char * 0x200)(), (C.c_char * 0x100)()
        C.c_void_p.from_buffer(raw, O['CANVAS_LCD']).value = C.addressof(lcd)
        self.fw.fn('np_marks', None, C.c_void_p, C.c_void_p)(w or self.now.win, C.addressof(raw))
        if fill:
            self.fw.fn('rate_fill_paint', None, C.c_void_p, C.c_void_p)(fill, C.addressof(raw))
        return loads, draws


@pytest.mark.parametrize('t', [MODERN, CLASSIC_MODERN], ids=['Modern', 'Classic Modern'])
@pytest.mark.parametrize('light, half', [(0, 'd'), (1, 'l')])
def test_the_flat_themes_draw_each_mark_in_its_flat_glyph_the_half_s(fw, ui, mcl, st, t, light, half):
    page = Page(fw, ui, mcl, st, t, light)
    assert [page.opacity.get(w) for w in page.marks] == [0, 0, 0]  # unseen, still there for touch
    loads, draws = page.paint()
    assert sorted(loads) == sorted(f'flat_{g}_{half}' for g in ('np_more', 'np_order', 'np_heart_off'))
    assert sorted(draws) == sorted((300 + 10 * i + 4, 254, 32, 32) for i in range(3))  # centred on each image's box


@pytest.mark.parametrize('image', GLYPHS)
def test_each_state_has_its_own_glyph(fw, ui, mcl, st, image):
    """Heart on and off and each play mode: a name each, so each reads apart."""
    page = Page(fw, ui, mcl, st, MODERN, images=(None, image, 'play_unfav'))
    loads, _ = page.paint()
    assert f'flat_{GLYPHS[image]}_d' in loads


@pytest.mark.parametrize('state, glyph', [(b'normal', 'np_more'), (b'pressed', 'np_more_q'), (None, 'np_more')])
def test_more_names_no_image_and_is_drawn_by_its_state(fw, ui, mcl, st, state, glyph):
    page = Page(fw, ui, mcl, st, MODERN)
    if state:
        ui.set_str(page.marks[0], b'state_for_style', state)
    loads, draws = page.paint()
    assert f'flat_{glyph}_d' in loads and len(draws) == 3


def test_another_image_that_names_none_yet_draws_nothing(fw, ui, mcl, st):
    """A station's heart between the page's opening and its first state."""
    page = Page(fw, ui, mcl, st, MODERN, images=(None, 'play_order', None))
    loads, draws = page.paint()
    assert sorted(loads) == ['flat_np_more_d', 'flat_np_order_d'] and len(draws) == 2


def test_an_image_without_a_glyph_is_drawn_as_it_is_and_a_hidden_one_not_at_all(fw, ui, mcl, st):
    page = Page(fw, ui, mcl, st, MODERN, images=(None, 'cover_other', 'play_fav'))
    ui.shown[page.marks[0]] = 0
    loads, _ = page.paint()
    assert sorted(loads) == ['cover_other', 'flat_np_heart_on_d']


def test_only_the_page_s_own_paint_draws_them(fw, ui, mcl, st):
    page = Page(fw, ui, mcl, st, MODERN)
    assert page.paint(page.now.slider) == ([], [])


@pytest.mark.parametrize('t', [CLASSIC, MINIMAL], ids=['Classic', 'Minimal'])
def test_classic_and_minimal_keep_stock_s_marks(fw, ui, mcl, st, t):
    page = Page(fw, ui, mcl, st, t)
    before = len(fw.calls('widget_lookup'))
    fw.fn('np_marks_page', None, C.c_void_p)(page.now.win)
    assert len(fw.calls('widget_lookup')) == before
    assert not page.opacity.keys() & set(page.marks) and page.paint() == ([], [])


def test_another_theme_picked_with_the_page_open_gives_stock_its_images_back(fw, ui, mcl, st):
    page = Page(fw, ui, mcl, st, MODERN)
    theme(fw, st, CLASSIC)
    assert page.paint() == ([], []) and [page.opacity[w] for w in page.marks] == [255, 255, 255]
    assert page.paint() == ([], [])


def add(fw, *images):
    """np_mark_add on these widgets, as one page's."""
    arr = (C.c_void_p * len(images))(*images)
    fw.fn('np_mark_add', None, C.c_void_p, C.c_uint)(C.addressof(arr), len(images))


def test_a_page_opened_over_one_that_stays_takes_all_its_marks(fw, ui, mcl, st):
    """Two local pages' six and a station's heart fit; a page past that keeps all of stock's, never half flat."""
    first, opacity = Page(fw, ui, mcl, st, MODERN), {}
    fw.mock('widget_set_opacity', lambda w, v, *_: opacity.__setitem__(w, v))
    second = [ui.widget(ui.wm, f'm{i}', 0, 0, 40, 40) for i in range(3)]
    add(fw, *second)
    heart = ui.widget(ui.wm, 'station_heart', 0, 0, 50, 50)
    add(fw, heart)
    assert [opacity.get(w) for w in second + [heart]] == [0, 0, 0, 0] and [first.opacity[w] for w in first.marks] == [0, 0, 0]
    third = [ui.widget(ui.wm, f'n{i}', 0, 0, 40, 40) for i in range(3)]
    add(fw, *third)
    assert not opacity.keys() & set(third)  # no room for all three: none taken
    add(fw, *first.marks)  # held already: nothing more
    assert not opacity.keys() & set(first.marks)


def test_a_page_s_marks_go_with_it_and_free_their_room(fw, ui, mcl, st):
    first, opacity = Page(fw, ui, mcl, st, MODERN), {}
    add(fw, *[ui.widget(ui.wm, f'm{i}', 0, 0, 40, 40) for i in range(4)])
    fw.mock('widget_set_opacity', lambda w, v, *_: opacity.__setitem__(w, v))
    late = [ui.widget(ui.wm, f'n{i}', 0, 0, 40, 40) for i in range(3)]
    add(fw, *late)
    assert not opacity.keys() & set(late)
    for w in first.marks:
        ui.emit(w, O['EVT_DESTROY'], 0)
    add(fw, *late)
    assert [opacity.get(w) for w in late] == [0, 0, 0]


@pytest.mark.parametrize('was, now', [(MINIMAL, MODERN), (CLASSIC, CLASSIC_MODERN)], ids=['Minimal to Modern', 'Classic to Classic Modern'])
def test_a_flat_theme_picked_with_the_page_open_takes_its_marks(fw, ui, mcl, st, was, now):
    """np_theme, which a theme change runs, hands the open page's marks over: no wait for the page to reopen."""
    page = Page(fw, ui, mcl, st, was)
    assert not page.opacity.keys() & set(page.marks)
    theme(fw, st, now)
    fw.fn('np_theme', None)()
    assert [page.opacity.get(w) for w in page.marks] == [0, 0, 0] and len(page.paint()[1]) == 3


@pytest.mark.parametrize('held', [5, 6])
def test_a_page_that_doesn_t_fit_whole_takes_none_with_the_table_part_full(fw, ui, mcl, st, held):
    """Five or six held: a page's three don't all fit in seven, so it takes none and keeps stock's three; one fits."""
    first, opacity = Page(fw, ui, mcl, st, MODERN), {}
    add(fw, *[ui.widget(ui.wm, f'm{i}', 0, 0, 40, 40) for i in range(held - 3)])
    fw.mock('widget_set_opacity', lambda w, v, *_: opacity.__setitem__(w, v))
    late = [ui.widget(ui.wm, f'n{i}', 0, 0, 40, 40) for i in range(3)]
    add(fw, *late)
    assert not opacity.keys() & set(late)
    add(fw, late[0])
    assert opacity == {late[0]: 0}


@pytest.mark.parametrize('image', GLYPHS)
def test_minimal_uses_the_matching_cell_and_follows_a_pair_without_reloading(fw, ui, mcl, st, card, image):
    pics = Pictures(fw, card)
    card.files[PAIR + '.marks.png'] = png(256, 32, 6)
    pair = fw.fn('theme_pictures_pair', None, C.c_int)
    pair(0)
    fw.fn('theme_pictures_on', None, C.c_int)(1)
    page = Page(fw, ui, mcl, st, MINIMAL, images=(None, image, 'play_unfav'))
    stock = ['play_more', image, 'play_unfav']
    assert page.paint()[0] == stock
    pair(1)
    loads, draws = page.paint()
    assert not loads and draws == [(304 + 10*i, 254, 32, 32) for i in range(3)]
    assert page.sources == [(list(GLYPHS).index(name)*32, 0, 32, 32) for name in stock]
    pair(0)
    assert page.paint()[0] == stock and pics.loads == ['file://' + PAIR + '.marks.png']


@pytest.mark.parametrize('width, height', [(255, 32), (392, 49)])
def test_bad_marks_sheet_leaves_minimal_s_controls_alone(fw, ui, mcl, st, card, width, height):
    pics = Pictures(fw, card)
    card.files[PICK + '.marks.png'] = png(width, height, 6)
    fw.fn('theme_pictures_on', None, C.c_int)(1)
    page = Page(fw, ui, mcl, st, MINIMAL)
    assert not pics.loads and not page.opacity.keys() & set(page.marks)


SLIDE = (b'playing lock centred', b'playing icons keep', b'playing icons slide')


@pytest.mark.parametrize('style', ['flat', 'stock', 'sheet', 'off', 'left', 'nested'])
def test_only_pinned_centred_buttons_follow_the_art_once(fw, ui, mcl, st, card, style):
    lines = {'off': SLIDE[:2], 'left': SLIDE[1:], 'nested': SLIDE[::2]}.get(style, SLIDE)
    card.files[DST] = theme_file(*lines)
    page = Page(fw, ui, mcl, st, MINIMAL if style in ('stock', 'sheet') else MODERN, nested=style == 'nested')
    if style == 'sheet':
        pictures = Pictures(fw, card)
        card.files[PICK + '.marks.png'] = png(256, 32, 6)
        fw.fn('theme_pictures_on', None, C.c_int)(1)
        fw.fn('np_marks_page', None, C.c_void_p)(page.now.win)
    slide = page.now.slide
    ui.resize(slide, 375, 225)
    sens = {}
    fw.mock('widget_set_sensitive', lambda w, v, *_: sens.__setitem__(w, v))
    changed = fw.fn('theme_pictures_page', None, C.c_void_p)
    moves = style in ('flat', 'stock', 'sheet')
    loads, draws = page.paint(page.parent)
    if style == 'stock':
        assert loads == ['play_more', 'play_order', 'play_unfav']
    if style == 'sheet':
        assert not loads and pictures.loads and [s[0] for s in page.sources] == [0, 128, 96]
    assert draws == [(304, 254, 32, 32), (314, 254, 32, 32), (324, 254, 32, 32)]
    for value, offset in [(0, 100), (1, -275)]:  # the same point in either direction
        ui.ints[slide, b'value'], ui.ints[slide, b'xoffset'] = value, offset
        dx = -100 if moves else 0
        assert page.paint(page.parent)[1] == [(304, 254, 32, 32), (314 + dx, 254, 32, 32), (324 + dx, 254, 32, 32)]
    ui.ints[slide, b'xoffset'] = 0
    changed(page.now.win)
    assert page.paint(page.parent)[1] == (draws[:1] if moves else draws)
    assert sens == (dict.fromkeys(page.marks[1:], 0) if moves else {})
    ui.ints[slide, b'value'] = 0
    changed(page.now.win)
    assert sens == (dict.fromkeys(page.marks[1:], 1) if moves else {})
    assert page.paint(page.parent)[1] == draws


@pytest.mark.parametrize('end', ['return', 'stock', 'flat', 'paint'])
def test_leaving_slide_restores_only_touch_it_disabled(fw, ui, mcl, st, card, end):
    card.files[DST] = theme_file(*SLIDE, b'page playing_page', b'hide img_playmode')
    sens = {}
    fw.mock('widget_set_sensitive', lambda w, v, *_: sens.__setitem__(w, v))
    page = Page(fw, ui, mcl, st, MODERN)
    _, mode, fav = page.marks
    assert not ui.shown[mode] and sens[mode] == 0
    ui.ints[page.now.slide, b'value'] = 1
    changed = fw.fn('theme_pictures_page', None, C.c_void_p)
    changed(page.now.win)
    assert sens[fav] == 0
    if end == 'return':
        ui.ints[page.now.slide, b'value'] = 0
        changed(page.now.win)
    else:
        card.files[DST] = theme_file(b'playing lock centred')
        theme(fw, st, MODERN if end == 'flat' else MINIMAL)
        if end != 'paint':
            fw.fn('np_marks_page', None, C.c_void_p)(page.now.win)
        page.paint()
    assert sens[mode] == 0 and sens[fav] == 1


@pytest.mark.parametrize('hearts, rows', [(1, 6), (2, 9), (3, 12), (4, 16)])
def test_a_partial_heart_slides_once_on_the_window_outside_its_sibling_clip(fw, ui, mcl, st, card, library, hearts, rows):
    card.files[DST] = theme_file(*SLIDE)
    page = Page(fw, ui, mcl, st, MODERN)
    slide = page.now.slide
    ui.resize(slide, 375, 225)
    fill = ui.widget(page.now.win, 'rate_fill', 320, 250, 40, 40)
    fields = host.offsets(library.parent/'ratings.o', 'ra')
    base = C.addressof(fw.var('ratings__ra', C.c_char))
    C.c_void_p.from_address(base + fields['rate_fav']).value = page.marks[2]
    C.c_void_p.from_address(base + fields['rate_fill']).value = fill
    C.c_int.from_address(base + fields['rate_shown']).value = hearts + 1
    for value, offset in [(0, 100), (1, -275), (0, 0), (1, 0)]:
        ui.ints[slide, b'value'], ui.ints[slide, b'xoffset'] = value, offset
        loads, draws = page.paint(fill=fill)
        if value and not offset:
            assert draws == [(304, 254, 32, 32)]
        else:
            x = 324 - value * 375 - offset
            assert len(draws) == 4 and loads[-1] == 'flat_np_heart_on_d'
            assert draws[-2:] == [(x, 254, 32, 32), (x, 254 + 27 - rows, 32, rows)]
