"""patch/card_theme.c's level 2: a card theme's colour lines (text, muted, select, select-text, bar, bar-text, line) and
its caps lines, read, clamped to 3:1 on what they lie on, and drawn: the flip's ink per channel, the quieter text, the
selection, the status bar, the separators and the bar's capitals. Level 2 has no files of its own: theme.txt carries it."""
import ctypes as C

import pytest

import fuzz
from conftest import O, rgba
from test_card_theme import DST, INDEX, THEMES, TRY, card, ct, ct_fields, luminance, parse, scheme_at, start, theme_file  # noqa: F401 (fixtures)
from test_coverflow import Home  # coverflow_home.c's home struct
from test_nav_paint import Canvas, bitmaps, channels, image_add, msg_paint, named, paint_bg, px, selection, strings, style_color, system_bar, ui_load, world  # noqa: F401 (fixtures)
from test_nav_paint import history_row, search_window
from test_nav_painters import Canvas as RowCanvas
from test_nav_painters import LIST_INTO_WHITE, Confirm, Ui, g, library, mix
from test_nav_painters import paint_bg as paint_rows

SCHEME_SEL = 4  # theme.h's scheme_t.flags bit: a card theme's own selection
ALL_LINES = theme_file(b'name Stated', b'base compact', b'accent #B8471F', b'color bg #E9DFC9', b'color text #2B1D12',
                      b'color muted #5A4431', b'color select #B8471F', b'color select-text #F3EBDA', b'color bar #432F22',
                      b'color bar-text #F3EBDA', b'color line #C9BFA9', b'caps bar', b'caps home')
STATED = [0x2b1d12, 0x5a4431, 0xb8471f, 0xf3ebda, 0x432f22, 0xf3ebda, 0xc9bfa9]  # ALL_LINES's, in ct.col's order
GRID = [r << 16 | g << 8 | b for r in range(0, 256, 51) for g in range(0, 256, 51) for b in range(0, 256, 51)]


def col(ct):
    """ct.col: text, muted, select, select-text, bar, bar-text, line."""
    return ct('col', C.c_uint * 7)[:]


def ratio(a, b):
    """WCAG's contrast of a and b."""
    x, y = sorted((luminance(a), luminance(b)))
    return (y + 0.05) / (x + 0.05)


def row(fw, scheme_at, *names):
    s = fw.fn('scheme', C.c_void_p)()
    return [C.c_uint.from_address(s + scheme_at[n]).value for n in names]


def load(fw, card, data, theme='compact', **config):
    card.files[DST] = data
    strings(fw)
    return start(fw, THEME=INDEX[theme], **config)


@pytest.mark.parametrize('layout, rule', [(0, b''), (1, b''), (2, b''), (1, b'playing lock centred'), (2, b'playing icons keep')])
def test_the_card_volume_track_needs_an_opt_in_on_centred(fw, card, st, world, layout, rule):
    from test_nav_paint import volume, vol_paint
    load(fw, card, theme_file(rule, b'page playing_page', b'move slider_vol 500 500', b'size slider_vol 100 20'),
         'minimal', NPCENTRED=layout)
    dialog, vol, _ = volume(fw, world, st, 50, under='playing_page', np=True)
    st('np_open_layout').value = fw.fn('np_layout', C.c_int)()
    world.box(st('np_win', C.c_void_p).value, 0, 30, 375, 290)
    canvas = vol_paint(fw, dialog)
    if layout == 0 or rule:
        assert (66, 283, 243, 4, rgba(0)) in canvas.fills  # the entire progress track
        assert world.at(vol) == (275, 300, 100, 30)  # the touch: the bar and the number's row, never the page
        assert [r for r, *_ in canvas.rounded] == [(275, 316, 100, 4), (275, 316, 50, 4)]
    else:
        assert canvas.rounded[0][0] == (66, 283, 243, 4)


@pytest.mark.parametrize('time_y, touch', [(243, (28, 258, 319, 40)), (0, (28, 226, 319, 56)), (180, (28, 226, 319, 56)),
                                           (270, (28, 258, 319, 56))])
def test_a_moved_bar_s_volume_leaves_the_page_to_swipes(fw, card, st, world, time_y, touch):
    """After's bar: however far away the times are, a touch off the bar's own strip isn't the volume's."""
    from test_nav_paint import volume, vol_paint
    load(fw, card, theme_file(b'playing lock left', b'page playing_page', b'move slider_play 28 238'), 'modern')
    dialog, vol, _ = volume(fw, world, st, 50, under='playing_page', np=True, beside=True)
    world.box(st('np_win', C.c_void_p).value, 0, 30, 375, 290)
    world.box(st('np_slider', C.c_void_p).value, 28, 238, 319, 4)
    world.box(st('np_elapsed', C.c_void_p).value, 29, time_y, 69, 25)
    vol_paint(fw, dialog)
    assert world.at(vol) == touch


@pytest.mark.parametrize('line, want', [(b'color label_playtime #bdff95', 0xbdff95), (b'', 0x191a16)])
def test_the_volume_s_number_takes_the_times_colour(fw, card, st, world, line, want):
    from test_nav_paint import volume, vol_paint
    load(fw, card, theme_file(b'color bg #f7f5ed', b'color text #191a16', b'playing lock left', b'page playing_page',
                              b'move slider_play 28 238', line), 'modern')
    dialog, _, _ = volume(fw, world, st, 50, under='playing_page', np=True, beside=True, limit=80)
    canvas = vol_paint(fw, dialog)
    assert [(t, c) for t, _, c, _ in canvas.texts] == [('Volume 50', rgba(want))]
    assert canvas.fills[-1][-1] == rgba(want)  # Max Volume's mark, under the same bar


@pytest.mark.parametrize('value', [b'1', b'7', b'29', b'-12', b'12px', b'11 12', b' 11', b'0 ', b'4294967304', b'9' * 120])
def test_bad_volume_font_leaves_the_last_valid_size(fw, card, value):
    load(fw, card, theme_file(b'volume font 8', b'volume font ' + value, nl=b'\r\n'))
    size = fw.fn('card_volume_px', C.c_int)
    assert size() == 8
    assert parse(fw, theme_file(b'name NoSize')) and size() == 0


@pytest.mark.parametrize('centred, moved, value', [(False, False, 'Volume 37'), (True, False, '37%'), (True, True, 'Volume 37')])
def test_volume_font_keeps_the_layout_s_readout_and_fits_the_window(fw, card, st, world, centred, moved, value):
    from test_nav_paint import volume, vol_paint
    load(fw, card, theme_file(b'playing lock centred' if centred else b'playing lock left', b'volume font 28',
                              b'page playing_page', b'hide slide_indicator1', b'move slider_play 66 245' if moved else b''))
    dialog, vol, _ = volume(fw, world, st, under='playing_page', np=True, beside=centred)
    win = st('np_win', C.c_void_p).value
    st('np_open_layout').value = int(centred)
    fw.fn('np_centred_open', None, C.c_void_p)(win)
    dots = world.add(win, 'slide_indicator1', 'slide_indicator', box=(0, 310, 375, 10))
    world[dots].visible = 0
    canvas = vol_paint(fw, dialog)
    (words, rect, _, font), = canvas.texts
    assert words == value and font[1] == 28 and rect[3] >= 28
    assert 0 <= rect[1] <= 320 - rect[3] and not world[dots].visible
    if not centred:
        _, y, _, h = world.at(vol)
        assert y + h >= rect[1] + rect[3]


@pytest.mark.parametrize('layout, lock', [(0, b'playing lock left'), (1, b'playing lock centred'), (2, b'playing icons keep')])
@pytest.mark.parametrize('hide', [False, True])
def test_themes_can_put_speakers_beside_moved_times_without_refitting_the_bar(fw, card, st, world, layout, lock, hide):
    from test_nav_paint import volume, vol_paint
    load(fw, card, theme_file(lock, b'volume beside', b'volume font 12', b'volume font 0' if hide else b'',
                              b'page playing_page', b'move slider_play 66 245', b'move slider_vol 80 242',
                              b'size slider_vol 200 4'), 'minimal', NPCENTRED=layout)
    dialog, _, _ = volume(fw, world, st, 37, under='playing_page', np=True, beside=True)
    win, slider = (st(k, C.c_void_p).value for k in ('np_win', 'np_slider'))
    st('np_open_layout').value = int(bool(layout))
    fw.fn('np_centred_open', None, C.c_void_p)(win)
    dots = world.add(win, 'slide_indicator1', 'slide_indicator', box=(0, 210, 375, 10))
    assert not fw.fn('np_beside', C.c_int)()
    fw.fn('np_fit_due', C.c_int, C.c_void_p)(None)
    assert world.at(slider) == (66, 245, 243, 20)
    first = vol_paint(fw, dialog)
    assert not first.texts and bool(world[dots].visible) == hide
    canvas = vol_paint(fw, dialog)
    assert canvas.art('classic_light_vol_lo') and canvas.art('classic_light_vol_hi')
    assert [r for r, *_ in canvas.rounded] == [(80, 242, 200, 4), (80, 242, 74, 4)]
    assert [(t, f[1]) for t, _, _, f in canvas.texts] == ([] if hide else [('37%', 12)])
    world.window('home_page')
    world.fire(1)
    assert world[dots].visible


@pytest.mark.parametrize('line, time_y, expected', [(b'volume font 0', 270, []), (b'volume beside', 270, ['Volume 37']),
                                                    (b'volume beside', 180, ['Volume 37']), (b'volume beside extra', 247, ['Volume 37'])])
def test_volume_beside_needs_both_times_on_the_bar(fw, card, st, world, line, time_y, expected):
    from test_nav_paint import volume, vol_paint
    load(fw, card, theme_file(line, b'page playing_page', b'move slider_play 66 245'), 'minimal')
    dialog, _, _ = volume(fw, world, st, under='playing_page', np=True, beside=True)
    world.box(st('np_remain', C.c_void_p).value, 313, time_y, 46, 16)
    canvas = vol_paint(fw, dialog)
    assert not canvas.art('classic_light_vol_lo') and not canvas.art('classic_light_vol_hi')
    assert [t for t, *_ in canvas.texts] == expected
    assert canvas.rounded[0][0] == (66, 253, 243, 4)


def test_a_hidden_volume_number_still_shows_away_from_now_playing(fw, card, st, world):
    from test_nav_paint import volume, vol_paint
    load(fw, card, theme_file(b'volume beside', b'volume font 0'), 'minimal')
    dialog, _, _ = volume(fw, world, st)
    assert [t for t, *_ in vol_paint(fw, dialog).texts] == ['37']


# The reader
def test_the_level_2_lines_are_read_as_written(fw, ct):
    assert parse(fw, ALL_LINES) == 1
    assert col(ct) == [1 << 24 | c for c in STATED] and ct('caps', C.c_int).value == 3
    assert parse(fw, ALL_LINES.replace(b'\n', b'\r\n')) == 1 and col(ct) == [1 << 24 | c for c in STATED]


def test_the_last_of_each_counts_and_caps_lines_add_up(fw, ct):
    assert parse(fw, theme_file(b'color text #111111', b'caps home', b'color text #22aaFF', b'caps home')) == 1
    assert col(ct)[0] == 1 << 24 | 0x22aaff and ct('caps', C.c_int).value == 2
    assert parse(fw, theme_file(b'name x')) == 1 and col(ct) == [0] * 7 and ct('caps', C.c_int).value == 0  # each file anew


@pytest.mark.hostile('card_theme.c:card_theme_parse')
@pytest.mark.parametrize('line', [b'color text #12345', b'color text #1234567', b'color text  #123456', b'color Text #123456',
                                  b'color text 123456', b'color text #12345g', b'color text #123456 ', b'color text\t#123456',
                                  b'color textmuted #123456', b'color select-text#123456', b'color  line #123456',
                                  b'color text #123456\r\r', b'caps', b'caps  bar', b'caps bar ', b'caps Bar', b'caps bars',
                                  b'caps bar home', b' caps bar', b'caps\tbar', b'caps np'])
def test_a_level_2_line_out_of_shape_is_skipped(fw, ct, line):
    assert parse(fw, theme_file(line, b'color bg #101010')) == 1
    assert col(ct) == [0] * 7 and ct('caps', C.c_int).value == 0 and ct('bg').value == 1 << 24 | 0x101010


@pytest.mark.hostile('card_theme.c:card_theme_parse')
def test_fuzz_card_theme_level2(fw, ct):
    """Damaged level 2 files: each colour is none or 1 << 24 and a colour, the capitals two bits at most."""
    for data in fuzz.cases('card_theme_level2', [ALL_LINES, ALL_LINES.replace(b'\n', b'\r\n')]):
        assert parse(fw, data) in (0, 1)
        assert all(c == 0 or c >> 24 == 1 for c in col(ct)) and 0 <= ct('caps', C.c_int).value <= 3


# The clamp
@pytest.mark.hostile('card_theme.c:fit')
def test_a_stated_text_is_moved_until_it_reads_3_to_1_and_only_toward_black_or_white(fw):
    """Any text on any colour: 3:1 by WCAG's own curve; one already well clear as it is; else only paler, or deeper.
    The edges: greys either side of 0.179 (black and white read as well there), the 240 grey a mix toward white
    stops at, and colours where lum's curve is furthest from WCAG's."""
    fit = fw.fn('card_theme__fit', C.c_uint, C.c_uint, C.c_uint)
    edge = [0x2e2e2e, 0x767676, 0x777777, 0xf0f0f0, 0x435c39, 0x110c10, 0x222266, 0xffffff, 0]
    for on in GRID + edge:
        for c in GRID + edge:
            got = fit(0xab000000 | c, on)  # the high byte is no colour's
            assert got >> 24 == 0 and ratio(got, on) >= 3, (hex(c), hex(on), hex(got))
            if ratio(c, on) >= 3.6:
                assert got == c, (hex(c), hex(on))
            paler = all((got >> s & 255) >= (c >> s & 255) for s in (0, 8, 16))
            deeper = all((got >> s & 255) <= (c >> s & 255) for s in (0, 8, 16))
            assert paler or deeper, (hex(c), hex(on))


def lum(c):
    """card_theme.c's luminance, in 1/10000 of 255^2: WCAG's weights over a channel's curve taken as 0.8 x^2 + 0.2 x^3."""
    return sum(w * (v * v * (1020 + v) // 1275) for w, v in zip((2126, 7152, 722), (c >> 16 & 255, c >> 8 & 255, c & 255)))


def fitted(c, on):
    """fit's header: toward white on a colour under 0.179, else toward black, until 3.3:1 with WCAG's 0.05 of flare."""
    b = lum(on) // 65025 + 500
    while 10 * max(lum(c) // 65025 + 500, b) < 33 * min(lum(c) // 65025 + 500, b):
        c = mix(c, 0xffffff if b < 2290 else 0, 1, 16)
    return c


def test_luminance_is_wcag_s_weights_over_each_channel_s_curve(fw):
    got = fw.fn('card_theme__lum', C.c_uint, C.c_uint)
    assert [got(c) for c in (0, 0xff0000, 0xff00, 0xff, 0xffffff)] == [w * 65025 for w in (0, 2126, 7152, 722, 10000)]
    assert got(0x808080) == 10000 * 14752 == got(0xab808080)  # 128 * 128 * 1148 / 1275; the high byte is no colour's
    assert all(got(c) == lum(c) for c in GRID)


def test_a_stated_text_is_fitted_a_sixteenth_at_a_time_to_3_3_to_1(fw):
    """The rule itself, colour by colour; and either side of 0.179, where the step turns from white to black."""
    fit = fw.fn('card_theme__fit', C.c_uint, C.c_uint, C.c_uint)
    edge = [0x2e2e2e, 0x767676, 0x777777, 0xf0f0f0, 0x435c39, 0x110c10, 0x222266, 0xffffff, 0]
    for on in GRID + edge:
        for c in edge + GRID[::7]:
            assert fit(c, on) == fitted(c, on), (hex(c), hex(on))
    under, over = 0x197ba5, 0x0075cd  # luminance 1789, which steps toward white, and 1790, toward black: the switch is at 2290
    assert (lum(under) // 65025, lum(over) // 65025) == (1789, 1790)
    assert fit(under, under) == fitted(under, under) > under and fit(over, over) == fitted(over, over) < over


@pytest.mark.parametrize('to, limit', [(0, 2900), (0, 700), (0xffffff, 5830)])  # the accent's and the page's limits
def test_a_colour_is_moved_a_sixteenth_at_a_time_to_its_luminance_limit(fw, to, limit):
    readable = fw.fn('card_theme__readable', C.c_uint, C.c_uint, C.c_uint, C.c_uint)
    for c in GRID:
        want = c
        while lum(want) < limit * 65025 if to else lum(want) > limit * 65025:
            want = mix(want, to, 1, 16)
        assert readable(c, to, limit) == want, hex(c)


def test_a_colour_at_its_luminance_limit_stays_and_one_just_past_it_moves_a_step(fw):
    readable = fw.fn('card_theme__readable', C.c_uint, C.c_uint, C.c_uint, C.c_uint)
    red = 0xff0000  # its luminance is 0.2126
    assert readable(red, 0xffffff, 2126) == red == readable(red, 0, 2126)
    assert readable(red, 0xffffff, 2127) == 0xff0f0f and readable(red, 0, 2125) == 0xef0000


# The start: what load makes of them
def test_every_stated_colour_is_kept_as_stated(fw, card, ct, st, scheme_at):
    load(fw, card, ALL_LINES)
    assert st('card_page').value == 2 and ct('bg').value == 1 << 24 | 0xe9dfc9
    assert col(ct) == [1 << 24 | c for c in STATED]  # all readable already
    paper, ink, muted, sel_text = row(fw, scheme_at, 'paper', 'ink', 'muted', 'sel_text')
    assert (paper, ink, muted, sel_text) == (0xe9dfc9, 0x2b1d12, 0x5a4431, 0xf3ebda)
    s = fw.fn('scheme', C.c_void_p)()
    assert C.c_ubyte.from_address(s + scheme_at['flags']).value == SCHEME_SEL
    tones = (C.c_uint * 5).from_address(C.c_size_t.from_address(s + scheme_at['tones']).value)[:]
    assert tones[0] == tones[1] == tones[4] == 0xb8471f
    assert fw.var('card_home', C.c_int).value & 1  # caps home: card_rules_home runs at Home's layout
    assert fw.fn('card_theme_on', C.c_int)() == 1 and fw.var('card_home', C.c_int).value & 1  # the tick keeps it


def test_raw_keeps_only_explicit_colours_and_resets_on_the_next_load(fw, card, ct, scheme_at):
    lines = (b'color bg #686868', b'color text #696969', b'color muted #676767', b'color bar #777777',
             b'color bar-text #787878', b'accent #ffeecc Gold', b'accent #ffffff White', b'color select-text #ffffee')
    load(fw, card, theme_file(*lines, b'color raw'))
    assert row(fw, scheme_at, 'paper', 'ink', 'muted', 'sel_text') == [0x686868, 0x696969, 0x676767, 0xffffee]
    assert [ink[0] for ink in flat(fw)] == [0x696969, 0x676767]
    assert col(ct)[5] == 1 << 24 | 0x787878
    assert ct('tones', C.c_uint * 5)[0] == 0xffeecc
    assert fw.fn('card_theme_accent_rgb', C.c_uint, C.c_int)(1) == 0xffffff
    fw.fn('card_theme_accent_pick', None, C.c_int)(1)
    assert ct('tones', C.c_uint * 5)[0] == 0xffffff and col(ct)[3] == 1 << 24 | 0xffffee
    assert row(fw, scheme_at, 'sel_text') == [0xffffee]
    card.files[DST] = theme_file(*lines, b'color raw extra')
    fw.fn('card_theme_load', None)()
    assert ct('bg').value != 1 << 24 | 0x686868
    paper, ink = row(fw, scheme_at, 'paper', 'ink')
    assert paper == ct('bg').value & 0xffffff and ratio(paper, ink) >= 3
    assert ratio(ct('tones', C.c_uint * 5)[0], 0xffffff) >= 3


def test_removing_a_raw_theme_restores_the_base_palette(fw, card, st):
    load(fw, card, theme_file(b'color raw', b'color bg #686868', b'accent #ffffff'))
    del card.files[DST]
    fw.fn('card_theme_load', None)()
    assert not fw.fn('card_theme_on', C.c_int)() and not st('card_page').value


def test_raw_keeps_default_text_readable_on_a_pale_accent_and_bar(fw, card, scheme_at, ct):
    load(fw, card, theme_file(b'color raw', b'color bg #101010', b'accent #ffffff', b'color bar #ffffff'))
    assert ratio(row(fw, scheme_at, 'sel_text')[0], 0xffffff) >= 3
    assert ratio(col(ct)[5] & 0xffffff, 0xffffff) >= 3


def test_raw_keeps_a_bright_green_page_and_fits_missing_text_colours(fw, card, scheme_at):
    load(fw, card, theme_file(b'color raw', b'color bg #00d000'))
    paper, ink, muted = row(fw, scheme_at, 'paper', 'ink', 'muted')
    assert paper == 0x00d000 and ratio(paper, ink) >= 3 and ratio(paper, muted) >= 3
    assert all(ratio(FLAT_REST[0], colours[0]) >= 3 for colours in flat(fw))


def test_raw_accents_without_a_background_still_fit_the_default_selection_text(fw, card, scheme_at, ct):
    load(fw, card, theme_file(b'color raw', b'accent #9c9c9c Grey', b'accent #111111 Black'))
    for i, accent in enumerate((0x9c9c9c, 0x111111)):
        if i:
            fw.fn('card_theme_accent_pick', None, C.c_int)(i)
        assert ct('tones', C.c_uint * 5)[0] == accent
        assert ratio(accent, row(fw, scheme_at, 'sel_text')[0]) >= 3


def test_without_a_page_colour_level_2_is_skipped(fw, card, ct, st, scheme_at):
    """The flip carries the text, so a colour line rides a page: with no page they are none, select included."""
    load(fw, card, ALL_LINES.replace(b'color bg #E9DFC9\n', b'').replace(b'accent #B8471F\n', b''))
    assert col(ct) == [0] * 7 and ct('accent').value == 0 and st('card_page').value == 0
    assert ct('caps', C.c_int).value == 3  # the capitals need none


@pytest.mark.parametrize('bg, text', [(0x101010, 0x202020), (0xf3efe6, 0xd0d0c0)])
def test_a_text_that_cant_be_read_on_the_page_is_fitted_and_drawn_so(fw, card, ct, scheme_at, bg, text):
    load(fw, card, theme_file(b'color bg #%06x' % bg, b'color text #%06x' % text))
    got, page = col(ct)[0] & 0xffffff, ct('bg').value & 0xffffff
    assert got != text and ratio(got, page) >= 3
    assert row(fw, scheme_at, 'ink') == [got]


def test_a_select_line_alone_is_the_accent(fw, card, ct):
    load(fw, card, theme_file(b'color bg #101010', b'color select #3060c0'))
    assert ct('accent').value == 1 << 24 | 0x3060c0 and ct('tones', C.c_uint * 5)[0] == 0x3060c0


def test_a_select_text_line_alone_is_none(fw, card, ct, scheme_at):
    """select-text needs a select or an accent line: alone there is no selection of the theme's to read on."""
    load(fw, card, theme_file(b'color bg #101010', b'color select-text #203040'))
    assert col(ct)[3] == 0 and row(fw, scheme_at, 'sel_text') == [0]


@pytest.mark.parametrize('bg, light', [(0x0b0b0b, 0), (0xf3efe6, 1)])
def test_unstated_texts_are_the_studios_and_a_stated_one_is_fitted(fw, card, ct, scheme_at, bg, light):
    """The ink unless stated (#161616 or white); the selection's text near-black on a pale select, else white, and fitted;
    the bar's text the ink on the page's own colour."""
    load(fw, card, theme_file(b'color bg #%06x' % bg, b'accent #ff7a1a', b'color select #ffd45a', b'color bar-text #%06x' % bg,
                              b'color muted #%06x' % bg))
    ink = 0x161616 if light else 0xffffff
    text, muted, _, sel_text, bar, bar_text, line = (c & 0xffffff for c in col(ct))
    assert text == ink and row(fw, scheme_at, 'ink') == [ink] and bar == bg and line == 0
    assert ratio(muted, bg) >= 3 and ratio(bar_text, bg) >= 3  # the page's own colour, fitted off it
    assert sel_text == 0x171717  # near-black on the pale select: already readable


@pytest.mark.parametrize('theme', ['minimal', 'modern', 'compact'])
def test_stated_black_draws_black_not_none(fw, card, ct, scheme_at, theme):
    """0 is a role's none (theme.h): a stated black is a step off it, and the muted text, final, is black itself."""
    load(fw, card, theme_file(b'color bg #ffffff', b'accent #2060c0', b'color muted #000000', b'color select-text #000000',
                              b'color line #000000', b'color text #000000'), theme)
    assert row(fw, scheme_at, 'muted', 'sel_text', 'ink') == [1, 1, 0]
    assert fw.fn('card_theme_muted', C.c_int, C.POINTER(C.c_uint))(C.byref(C.c_uint(rgba(0xaaaaaa, 0x80)))) == 1
    got = C.c_uint(rgba(0xaaaaaa, 0x80))
    fw.fn('card_theme_muted', C.c_int, C.POINTER(C.c_uint))(C.byref(got))
    assert got.value == rgba(0, 0x80)


@pytest.mark.parametrize('theme', ['classic-light', 'classic-modern'])
def test_classic_and_classic_modern_take_no_level_2(fw, library, card, ct, st, ct_fields, scheme_at, theme):
    """Nothing of level 2 under a theme without the flag: ct's colours, capitals, separators and rows zero, Home's
    flags as they were."""
    load(fw, card, ALL_LINES, theme)
    raw = C.string_at(C.addressof(ct('accent', C.c_char)), ct_fields['row'] - ct_fields['accent'])
    assert raw == bytes(len(raw)) and st('card_page').value == 0
    assert fw.var('card_home', C.c_int).value == 0
    assert fw.fn('card_theme_sep', C.c_void_p, C.c_void_p)(0x1234) == 0x1234
    assert TRY not in card.files  # nothing counted


FLAT_INK, FLAT_QUIET, FLAT_REST = [0xffffff, 0x1c1c1e], [0x98989d, 0x6e6e73], [0x2c2c2e, 0xe9e9ec]  # flat.c's, [0] dark, [1] light


def flat(fw):
    return fw.var('flat_ink', C.c_uint * 2)[:], fw.var('flat_quiet', C.c_uint * 2)[:]


@pytest.mark.parametrize('bg, light, text', [(0x050805, 0, 0x3dff6e), (0xf3efe6, 1, 0x3dff6e), (0x000000, 0, 0x404040)])
def test_the_flat_pages_take_the_stated_text_and_muted(fw, card, ct, st, world, bg, light, text):
    """A flat message page's heading is the stated text and its line the stated muted, each as fitted on the page and
    again on the control at rest they also lie on (flat_rest: #404040's fit on black read 2.22:1 on the unlit Cancel),
    further from the page; the other half's stay level 1's."""
    load(fw, card, theme_file(b'color bg #%06x' % bg, b'color text #%06x' % text, b'color muted #1f7b36'))
    on_page = [c & 0xffffff for c in col(ct)[:2]]
    ink, quiet = flat(fw)
    for c, fitted in zip((ink[light], quiet[light]), on_page):
        assert ratio(c, FLAT_REST[light]) >= 3 and ratio(c, bg) >= ratio(fitted, bg)
        assert c == fitted or ratio(fitted, FLAT_REST[light]) < 3.6  # moved only where the page's fit doesn't read on it
    assert (ink[1 - light], quiet[1 - light]) == (FLAT_INK[1 - light], FLAT_QUIET[1 - light])
    win = world.window('usbmode_page')
    world.add(win, 'img_usbmode', 'image')
    world.add(win, 'scrlabel_info', 'hscroll_label', box=(20, 200, 335, 30), text='USB Connected')
    ui_load(fw, st, b'usbmode_page', win)
    msg_paint(fw, win)
    final = lambda n: world[named(world, win, n)].props['_final'] & 0xffffff
    assert (final('msg_heading'), final('msg_line')) == (ink[light], quiet[light])


@pytest.mark.parametrize('lines', [(b'color bg #000000', b'color text #8a8a8a', b'color muted #6e6e6e'),
                                   (b'color bg #f3efe6', b'color text #161513', b'color muted #47443e'),
                                   (b'color bg #000000', b'color text #8a8a8a', b'color muted #707080'),
                                   (b'color bg #e9dfc9', b'color text #2b1d12', b'color muted #5a4431'),
                                   (b'color bg #000000', b'color text #b6b6b6', b'color muted #3b3b47')],
                         ids=['zune', 'paper', 'tinted', 'cassette', 'sentinel'])
def test_a_flat_message_page_draws_its_stated_text(fw, card, st, world, lines):
    """What the style hook draws a message page's heading and line in: the stated text and muted as fitted, exactly,
    since the hook passes text_ink's finals by on a card page, whose flip is no inverse of itself. On a dark page main
    stored the colour as it was and the hook flipped it once (Zune's #8a8a8a heading drew #4a4a4a); Paper's was flipped
    twice (#161513 drew #313235); Cassette's #2b1d12 went through red_map, and a line stored as #aaaaaa was taken for
    stock's quieter grey."""
    from test_nav_painters import style_ink
    load(fw, card, theme_file(*lines))
    light = fw.fn('ipod_light', C.c_int)()
    ink, quiet = flat(fw)
    win = world.window('usbmode_page')
    world.add(win, 'img_usbmode', 'image')
    world.add(win, 'scrlabel_info', 'hscroll_label', box=(20, 200, 335, 30), text='USB Connected')
    ui_load(fw, st, b'usbmode_page', win)
    msg_paint(fw, win)

    def drawn(n):
        w = named(world, win, n)
        st('paint_w', C.c_void_p).value = w
        return style_ink(fw, world[w].props['style:normal:text_color'] & 0xffffffff)

    for name, want in (('msg_heading', ink[light]), ('msg_line', quiet[light])):
        assert drawn(name) == rgba(want), name


def test_text_on_a_lit_control_is_the_stated_select_text(fw, card, scheme_at):
    """A lit control is the stated select (flat_on): the prompt's lit button and Set Time's lit field write on it what
    the lit rows do, the select-text as fitted, where white read 2.46:1 on this green."""
    load(fw, card, theme_file(b'color bg #000000', b'color select #00c000'))
    on, (sel_text,) = fw.fn('flat_on', C.c_uint)(), row(fw, scheme_at, 'sel_text')
    assert on == 0x00c000 and fw.fn('flat_over', C.c_uint, C.c_uint)(on) == sel_text and ratio(sel_text, on) >= 3
    g(fw, 'g_backlight_status', 1)
    confirm = Confirm(fw, Ui(fw))  # the prompt's painter: its held cell's words
    drawn = {t: c for t, _, c in confirm.paint().texts}
    assert confirm.win.props['_ringnav_index'] == 0 and drawn['Cancel'] == rgba(sel_text)


@pytest.mark.parametrize('how', ['unstated', 'set aside'])
def test_a_start_without_a_stated_text_puts_the_flat_pages_level_1s_back(fw, card, how):
    load(fw, card, theme_file(b'color bg #050805', b'color text #3dff6e', b'color muted #1f7b36'))
    assert flat(fw) != (FLAT_INK, FLAT_QUIET)
    if how == 'unstated':
        card.files[DST] = theme_file(b'color bg #050805')
    else:
        card.files[TRY] = b'2'
    fw.fn('card_theme_load', None)()  # the next start
    assert flat(fw) == (FLAT_INK, FLAT_QUIET)


def test_classic_modern_keeps_the_flat_pages_level_1s(fw, card):
    load(fw, card, theme_file(b'color bg #050805', b'color text #3dff6e', b'color muted #1f7b36'), 'classic-modern')
    assert flat(fw) == (FLAT_INK, FLAT_QUIET)


def own(ct, scheme_at, *names):
    """The theme's own row, which a scheme() made the card theme's copy from."""
    base = ct('base', C.c_void_p).value
    return [C.c_uint.from_address(base + scheme_at[n]).value for n in names]


def test_an_unstated_text_on_a_dark_selection_is_white_itself(fw, card, ct, scheme_at):
    load(fw, card, theme_file(b'color bg #101010', b'accent #1e3a5f', b'color select #1e3a5f'))
    assert col(ct)[3] == 1 << 24 | 0xffffff and row(fw, scheme_at, 'sel_text') == [0xffffff]


def test_an_accent_on_a_page_with_no_select_muted_or_line_states_none_of_them(fw, card, ct, scheme_at):
    """No selection text of the card theme's, so no selection of its own; the quiet text and the separators stay the
    theme's."""
    load(fw, card, theme_file(b'color bg #101010', b'accent #1e3a5f'))
    names = 'muted', 'sel_text'
    mine = row(fw, scheme_at, *names)
    assert col(ct)[3] == 0 and mine == own(ct, scheme_at, *names)
    assert C.c_ubyte.from_address(fw.fn('scheme', C.c_void_p)() + scheme_at['flags']).value == 0
    assert fw.fn('card_theme_sep', C.c_void_p, C.c_void_p)(0x1234) == 0x1234


def test_an_accent_alone_leaves_the_row_s_paper_and_ink_the_theme_s(fw, card, ct, scheme_at):
    load(fw, card, theme_file(b'accent #c04a8a'))
    names = 'paper', 'ink', 'muted', 'sel_text'
    mine = row(fw, scheme_at, *names)
    assert mine == own(ct, scheme_at, *names) and ct('bg').value == 0


@pytest.mark.parametrize('page, clamped', [(0x0024e7, 0x0024e7), (0x003fe4, 0x0033ba), (0x00c0f6, 0x6dd8f6), (0x00abf9, 0x7ed2f9)],
                         ids=['dark, within the limit', 'dark, moved to the limit',
                              'light, a step short of the limit, so one more', 'light, paled to just past the limit'])
def test_a_page_is_moved_to_its_half_s_luminance_limit_and_no_further(fw, card, ct, page, clamped):
    load(fw, card, theme_file(b'color bg #%06x' % page))
    assert ct('bg').value == 1 << 24 | clamped


def test_the_bar_s_row_carries_the_stated_bar_and_its_text_to_the_bit(fw, card, ct, scheme_at):
    load(fw, card, theme_file(b'color bg #e9dfc9', b'color bar #432f23', b'color bar-text #f3ebdb'))
    row(fw, scheme_at, 'paper')  # scheme() makes the rows, the bar's among them
    bar = C.addressof(ct('bar', C.c_char))
    assert [C.c_uint.from_address(bar + scheme_at[n]).value for n in ('paper', 'ink')] == [0x432f23, 0xf3ebdb]


@pytest.mark.parametrize('lines, row_of', [((), 'row'), ((b'color bar #432f23',), 'bar')],  # a bar line gives the bar its text too (fit)
                         ids=['no bar line: the page\'s row', 'a bar line: the bar\'s row'])
def test_the_bar_paints_with_the_bar_s_row_only_where_the_theme_gives_the_bar_a_text(fw, card, ct, st, world, lines, row_of):
    load(fw, card, theme_file(b'color bg #e9dfc9', *lines))
    st('paint_w', C.c_void_p).value = bar_label(world, system_bar(fw, world))
    assert fw.fn('scheme', C.c_void_p)() == C.addressof(ct(row_of, C.c_char))


def test_a_colour_a_step_off_stock_s_quiet_grey_is_not_the_quiet_text(fw, card):
    load(fw, card, theme_file(b'color bg #ffffff', b'color muted #5a4431'))
    near = C.c_uint(rgba(0xabaaaa, 0x80))
    assert fw.fn('card_theme_muted', C.c_int, C.POINTER(C.c_uint))(C.byref(near)) == 0
    assert near.value == rgba(0xabaaaa, 0x80)


@pytest.mark.parametrize('room, text, wrote', [(3, 'abcdef', 'AB\0'), (1, 'ab', '\0'), (0, 'ab', ''), (6, 'ab\0xy', 'AB\0')],
                         ids=['more than fits', 'room for the NUL alone', 'no room', 'letters past its end'])
def test_caps_writes_what_fits_its_room_with_the_nul_and_only_the_capitals_stated(fw, card, room, text, wrote):
    load(fw, card, theme_file(b'caps home'))
    caps = fw.fn('card_theme_caps', C.c_int, C.c_void_p, C.c_uint, C.c_void_p, C.c_int)
    out, s = (C.c_uint * 12)(*[0xffffffff] * 12), (C.c_uint * 8)(*map(ord, text))
    assert caps(out, room, s, 1) == 0 and out[:] == [0xffffffff] * 12  # caps bar: not stated
    assert caps(out, room, s, 2) == 1
    assert out[:] == [*map(ord, wrote)] + [0xffffffff] * (12 - len(wrote))


def test_a_stock_switch_s_knob_is_the_row_s_first_tone_and_another_image_keeps_its_mark(fw, scheme_at):
    """A switch by path: its knob the row's first tone, Off's track half way to it; any other image keeps its mark."""
    fw.mock('tk_str_start_with', lambda s, p, *_: C.string_at(s).startswith(C.string_at(p)))
    knob = fw.fn('card_theme_knob', C.c_int, C.c_void_p, C.c_char_p, C.c_void_p)
    tones, s = (C.c_uint * 5)(0x111111, 0x222222, 0x333333, 0x444444, 0x555555), C.create_string_buffer(1024)
    C.c_void_p.from_address(C.addressof(s) + scheme_at['tones']).value = C.addressof(tones)
    folder = LIST_INTO_WHITE[:-len('list_into.png')].encode()

    def tints(name):
        tint = (C.c_uint * 2)(0xabcdef, 0xabcdef)
        return knob(s, name, tint), tint[:]
    assert tints(folder + b'switch_on.png') == (1, [0xabcdef, 0x111111])
    assert tints(folder + b'switch_off.png') == (1, [mix(0xabcdef, 0x111111, 1, 2), 0x111111])
    assert tints(folder + b'list_into.png') == (0, [0xabcdef, 0xabcdef])
    assert tints(b'x' * len(folder) + b'switch_on.png') == (0, [0xabcdef, 0xabcdef])  # not stock's by path


# The guard
@pytest.mark.parametrize('data', [theme_file(b'caps bar'), theme_file(b'color bg #101010', b'color text #20e020')])
def test_level_2_alone_is_counted_and_two_failed_starts_set_it_aside(fw, card, ct, data):
    card.files[TRY] = b'2'
    load(fw, card, data)
    assert col(ct) == [0] * 7 and ct('caps', C.c_int).value == 0 and ct('bg').value == 0
    assert fw.var('card_home', C.c_int).value == 0
    card.files[DST] = data  # set aside: on the card again
    fw.fn('card_theme_load', None)()  # the next start
    assert card.files[TRY] == b'1' and fw.fn('card_theme_on', C.c_int)() == 1


# Drawn: the flip, the quieter text, the selection
def test_the_flip_takes_the_texts_own_channels(fw, card):
    load(fw, card, theme_file(b'color bg #000000', b'color text #20e020'))
    flip, flip_rgb = fw.fn('flip', C.c_uint, C.c_uint), fw.fn('flip_rgb', C.c_uint, C.c_uint)
    assert flip(0xffffffff) == rgba(0x20e020) and flip_rgb(0x808080) == 0x107010
    red_map = fw.fn('red_map', C.c_uint, C.c_uint, C.c_uint, C.c_uint, C.c_int)
    assert red_map(rgba(0x808080), 0x2a6ad8, 0xffffff, 1) == flip(rgba(0x808080))  # its grey share too


def test_unflip_where_the_page_and_the_text_are_as_bright_is_v(fw, card):
    """A coloured text on a page as bright by the mean: no grey between, v itself (no divide by 0)."""
    load(fw, card, theme_file(b'color bg #00ff00', b'color text #0000ff'))
    unflip = fw.fn('unflip', C.c_uint, C.c_uint)
    assert [unflip(v) for v in (0, 85, 200, 255)] == [0, 85, 200, 255]


def test_an_image_flips_onto_the_texts_channels(fw, card, bitmaps):
    load(fw, card, theme_file(b'color bg #000000', b'color text #20e020'), 'modern')
    icon = bitmaps(fw, [[px(0), px(0), px(0), px(0xffffff)]])
    image_add(fw, b'list_disc', icon)
    assert icon.rows() == [[px(0)] * 3 + [px(0x20e020)]]


def test_the_quieter_text_is_the_stated_muted_and_final(fw, card, st, world):
    """A grey muted on a light page: as stated, not flipped; a selected row's keeps the selection's."""
    load(fw, card, theme_file(b'color bg #ffffff', b'color text #000000', b'color muted #6b6b6b'), 'minimal')
    _, row_, _ = selection(world, st)
    assert style_color(fw, rgba(0xaaaaaa, 0x80), b'text_color') == rgba(0x6b6b6b, 0x80)
    assert style_color(fw, rgba(0x123456), b'text_color') != rgba(0x6b6b6b)


@pytest.mark.parametrize('theme', ['compact', 'minimal', 'modern'])
@pytest.mark.parametrize('muted', [b'color muted #6b6b6b', b'color text #202020'])
def test_a_rows_second_line_takes_the_stated_muted(fw, card, theme, muted):
    """Songs' second line is stock's white: under a stated muted it is stock's quieter grey, which the style hook
    gives the muted; else it is left to the style."""
    load(fw, card, theme_file(b'color bg #ffffff', muted), theme)
    ui = Ui(fw)
    text = ui.add('view', ui.window('allmusic_page'), (0, 0, 300, 52), 'view1')
    ui.add('hscroll_label', text, (0, 0, 300, 28), 'hscroll_label')
    second = ui.add('view', text, (0, 28, 300, 22), 'view2')
    ui.add('image', second, (0, 0, 0, 22), 'image3')
    label = ui.add('hscroll_label', second, (0, 0, 300, 22), 'hscroll_label')
    fw.fn('row_meta', None, C.c_void_p)(second.addr)
    stated = muted.startswith(b'color muted')
    assert label.props.get('style:normal:text_color') == (C.c_int(0xffaaaaaa).value if stated else None)


def test_search_history_x_follows_the_selected_rows_text(fw, card, st, world):
    load(fw, card, theme_file(b'base compact', b'color bg #000000', b'color text #ffffff',
                              b'color select #ffffff', b'color select-text #000000'))
    win = search_window(world, results=False)
    ui_load(fw, st, b'search_dialog', win)
    fw.mock('stock_search_init_trampoline', lambda *_: 0)
    fw.fn('ringnav_search_init', C.c_int, C.c_void_p, C.c_void_p)(win, None)
    row_, x = history_row(world, win, 's_btn_cancel_navbar')
    for selected, ink in [(row_, 1), (None, 0xffffff)]:  # 1 is the scheme's black text
        st('sel_accent', C.c_void_p).value = selected
        canvas = Canvas(fw)
        assert paint_bg(fw, x, canvas, stock=5) == 0
        assert {c for *_, c in canvas.fills} == {rgba(ink)}


def test_a_pale_selections_stated_text_wins_over_near_black(fw, card, st, world):
    load(fw, card, theme_file(b'color bg #0b0a1a', b'accent #e8a317', b'color select #ffd45a', b'color select-text #ffd45a'))
    _, row_, _ = selection(world, st)
    st('sel_accent', C.c_void_p).value = row_
    got = style_color(fw, rgba(0xffffff, 0x80), b'text_color')
    assert got >> 24 == 0x80 and got != rgba(0x171717, 0x80)  # its own, not a pale accent's near-black
    text = got & 0xff00 | (got & 0xff) << 16 | got >> 16 & 0xff
    assert ratio(text, 0xffd45a) >= 3


def selected_list(fw, st, card, data, theme='modern'):
    """A lit list of four rows, its second selected, painted on the card's page."""
    load(fw, card, data, theme)
    ui = Ui(fw)
    for flag, value in (('g_backlight_status', 1), ('g_usblink_status', 0), ('g_poweroff_state', 0)):
        g(fw, flag, value)
    view = ui.add('scroll_view', ui.window('localmusic_page'), (0, 26, 375, 294), 'scroll_view_list')
    view.byte_at(O['VIEW_VERTICAL']).value, view.int_at(O['VIEW_CONTENT_H']).value = 1, 4 * 48
    rows = [ui.add('button', ui.add('list_item', view, (0, i * 48, 375, 48)), (20, 0, 335, 48), f'row{i}').clickable()
            for i in range(4)]
    view.props.update({'_ringnav_count': 4, '_ringnav_scope': 1, '_ringnav_index': 1})
    canvas = Canvas(fw)
    fw.fn('navigation__paint_selection', None, C.c_void_p, C.c_void_p)(view.addr, canvas.p)
    return rows, canvas


@pytest.mark.parametrize('select', [0x808080, 0x000000])
def test_a_grey_or_black_selection_is_drawn_as_stated_and_lights_its_text(fw, card, st, select):
    """A grey and a black selection: final, not flipped onto the page, and the row's text the stated select-text
    (sel_accent), though a grey is no accent."""
    rows, canvas = selected_list(fw, st, card, theme_file(b'color bg #f3efe6', b'accent #ff7a1a', b'color select #%06x' % select,
                                                          b'color select-text #ffffff'))
    assert st('sel_accent', C.c_void_p).value == rows[1].addr
    assert rgba(select) in {f[4] for f in canvas.fills}


def test_the_selection_leaves_the_raw_ink_as_it_was(fw, card, st):
    """paint_selection draws a stated selection raw (final) and puts ui_ink_raw back after it."""
    selected_list(fw, st, card, theme_file(b'color bg #f3efe6', b'accent #ff7a1a', b'color select #808080',
                                           b'color select-text #ffffff'))
    assert st('raw_ink', C.c_uint).value == 0


def test_a_stated_selections_white_chevron_clears_no_box(fw, card, st):
    """Light Mode's white `>` on a stated dark selection: no box cleared in the select's tone, which the flip would turn
    to the page's (and which would cover select.png)."""
    load(fw, card, theme_file(b'color bg #f3efe6', b'color select #161513', b'color select-text #ffffff'), 'modern')
    ui = Ui(fw)
    view, rows = library(fw, ui)
    w = ui.add('image', rows[1], (280, 0, 50, 48), '', image='list_into')
    st('sel_w', C.c_void_p).value = view.addr
    st('sel_widget', C.c_void_p).value = st('sel_accent', C.c_void_p).value = rows[1].addr
    canvas = RowCanvas(fw, x=300)
    canvas.art[LIST_INTO_WHITE] = (50, 50)
    st('paint_w', C.c_void_p).value = w.addr
    strings(fw)
    fw.fn('ringnav_paint', C.c_int, C.c_void_p, C.c_void_p)(w.addr, canvas.addr)
    assert not canvas.boxes and canvas.icons == [((50, 50), 25, 24)]


STOCK_XX = LIST_INTO_WHITE[:-len('list_into.png')]  # stock's images by path: LIST_INTO_WHITE's folder


def stated_mark(fw, card, st, image, select, name=''):
    """A stock image on the selected one of four rows, under a dark page's stated select and select-text."""
    load(fw, card, theme_file(b'color bg #0b0a1a', b'accent #e8a317', b'color select #%06x' % select,
                              b'color select-text #ffd45a'))
    ui = Ui(fw)
    view, rows = library(fw, ui)
    w = ui.add('image', rows[1], (280, 0, 50, 48), name, image=image)
    st('sel_w', C.c_void_p).value = view.addr
    st('sel_widget', C.c_void_p).value = st('sel_accent', C.c_void_p).value = rows[1].addr
    st('paint_w', C.c_void_p).value = w.addr
    strings(fw)
    return w, RowCanvas(fw, x=300)


@pytest.mark.parametrize('select', [0x94670d, 0xffd600])  # a dark select; a pale one, which drew boxes in its tone
@pytest.mark.parametrize('image', ['list_into', 'unselect', 'select', 'navbar_delete', 'img_more1:play_more', 'img_more1:unselect',
                                   'switch_off', 'switch_on'])
def test_a_stated_selections_row_marks_go_again_over_nothing_cleared(fw, card, st, image, select):
    """Stock's chevron, radio and delete images take the text's colour on every row: on the selected row, in either
    half, stock's own image by path goes again over its own (in the selected text's colour, as it loads), and no box
    covers the select or its select.png. More's too: the dots under Minimal and Modern, unselect's ring under Compact
    (pl_row); and a switch, whose grey track vanished on a dark select."""
    name, _, image = image.rpartition(':')
    w, canvas = stated_mark(fw, card, st, image, select, name)
    canvas.art[LIST_INTO_WHITE if image == 'list_into' else f'{STOCK_XX}{image}.png'] = (26, 26)
    fw.fn('ringnav_paint', C.c_int, C.c_void_p, C.c_void_p)(w.addr, canvas.addr)
    assert not canvas.boxes and canvas.icons == [((26, 26), 25, 24)]


@pytest.mark.parametrize('image, line, redraw', [('switch_on', b'switch stock', False), ('switch_off', b'switch stock', False),
                                                 ('unselect', b'switch stock', True), ('switch_on', b'switch stock extra', True)])
def test_switch_stock_keeps_the_plain_switch_and_recolours_other_marks(fw, card, st, image, line, redraw):
    w, canvas = stated_mark(fw, card, st, image, 0xdfd2b4)
    canvas.art[f'{STOCK_XX}{image}.png'] = (26, 26)
    card.files[DST] = theme_file(b'color bg #fff9ed', b'color select #DFD2B4', line)
    fw.fn('card_theme_load', None)()
    fw.fn('ringnav_paint', C.c_int, C.c_void_p, C.c_void_p)(w.addr, canvas.addr)
    assert bool(canvas.icons) == redraw


@pytest.mark.parametrize('line, visible', [(b'list mark none', False), (b'list mark none extra', True)])
def test_list_arrows_on_plain_and_selected_rows(fw, card, st, bitmaps, line, visible):
    w, canvas = stated_mark(fw, card, st, 'list_into', 0xdfd2b4)
    canvas.art[LIST_INTO_WHITE] = (26, 26)
    card.files[DST] = theme_file(b'color bg #fff9ed', b'color select #dfd2b4', line)
    fw.fn('card_theme_load', None)()
    glyph = bitmaps(fw, [[px(0xffffff)]])
    image_add(fw, b'list_into', glyph)
    assert bool(glyph.rows()[0][0][3]) == visible
    fw.fn('ringnav_paint', C.c_int, C.c_void_p, C.c_void_p)(w.addr, canvas.addr)
    assert bool(canvas.icons) == visible


def test_stock_images_by_path_load_in_a_stated_selections_text(fw, card, scheme_at, bitmaps):
    load(fw, card, theme_file(b'color bg #f3efe6', b'color text #161513', b'color select #161513',
                              b'color select-text #f3efe6'))
    sel_text, = row(fw, scheme_at, 'sel_text')
    for name in (LIST_INTO_WHITE, f'{STOCK_XX}unselect.png', f'{STOCK_XX}navbar_delete.png'):
        glyph = bitmaps(fw, [[px(0xffffff), px(0x808080, 128)]])
        image_add(fw, name.encode(), glyph)
        assert glyph.rows() == [[px(sel_text), px(sel_text, 128)]]


@pytest.mark.parametrize('flags', [0, 16])  # straight; premultiplied (BITMAP_PREMULTI)
@pytest.mark.parametrize('name, track, edge', [('switch_on', 0xff1448, 0x8a8a8a), ('switch_off', 0x777777, 0xbbbbbb)])
def test_a_stated_selections_switch_has_a_soft_knob_a_quieter_off_and_no_plain_rim(fw, card, scheme_at, bitmaps, flags,
                                                                                    name, track, edge):
    """A switch by path on the selected row: each pixel the select-text and the select mixed by how white it is, from
    its track's least channel (the darkest opaque pixel's) to white, so the knob's edge is soft; Off's track half way
    to the select, On's the select-text itself; and the soft rim opaque over the select, the row's colour, so stock's
    plain image (the accent's track) under it doesn't show. Stock's two pictures: On's track #ff1448, Off's #777777."""
    load(fw, card, theme_file(b'color bg #f3efe6', b'color text #161513', b'color select #161513',
                              b'color select-text #f3efe6'))
    sel, (text,) = 0x161513, row(fw, scheme_at, 'sel_text')
    lo = min(channels(track))
    pre = (lambda c, a: (*(v * a // 255 for v in channels(c)), a)) if flags else px
    switch = bitmaps(fw, [[px(0xffffff), px(track), px(edge), pre(track, 128)]], flags=flags)
    image_add(fw, f'{STOCK_XX}{name}.png'.encode(), switch)
    text = mix(text, sel, 1, 2) if name == 'switch_off' else text
    between = mix(text, sel, (min(channels(edge)) - lo) * 255 // (255 - lo), 255)
    assert switch.rows() == [[px(sel), px(text), px(between), px(mix(sel, text, 128, 255))]]
    assert between not in (text, sel)


@pytest.mark.parametrize('theme', ['minimal', 'modern', 'compact', 'classic-light', 'classic-modern'])
@pytest.mark.parametrize('light', [0, 1])
def test_with_no_card_theme_stock_images_by_path_load_as_they_are(fw, card, bitmaps, theme, light):
    """Light Mode's white chevron (LIST_INTO_WHITE) stays white under a built-in theme (pale_chevron's SCHEME_SEL)."""
    strings(fw)
    start(fw, THEME=INDEX[theme], LIGHT=light)
    for name in (LIST_INTO_WHITE, f'{STOCK_XX}unselect.png', f'{STOCK_XX}switch_off.png', f'{STOCK_XX}switch_on.png'):
        glyph = bitmaps(fw, [[px(0xffffff), px(0xffffff, 128)]])
        image_add(fw, name.encode(), glyph)
        assert glyph.rows() == [[px(0xffffff), px(0xffffff, 128)]]


@pytest.mark.parametrize('theme, line, expected', [
    ('minimal', b'icon color', 0x2040c0), ('modern', b'icon mono', 0x454545),
    ('compact', b'icon #ff8000', 0x452200), ('classic-light', b'icon #000000', 0x2040c0),
    ('classic-modern', b'icon mono', 0x2040c0)])
@pytest.mark.parametrize('name', [b'navbar_back', b'file:///mnt/mmc/.q2apps/example/icon.png'])
def test_card_icon_mode_for_built_in_and_app_icons(fw, card, bitmaps, theme, line, expected, name):
    load(fw, card, theme_file(line), theme)
    bm = bitmaps(fw, [[px(0x2040c0, 180)]], fmt=3)
    image_add(fw, name, bm)
    assert bm.rows() == [[px(expected, 180)]]


@pytest.mark.parametrize('name', [b'navbar_back', b'list_music'])
@pytest.mark.parametrize('tint', [0, 0x777777, 0x406080])
def test_a_stated_tint_is_final_even_on_a_dark_page(fw, card, bitmaps, name, tint):
    load(fw, card, theme_file(b'color bg #112233', b'icon mono', b'icon #%06x' % tint), 'modern')
    bm = bitmaps(fw, [[px(0xffffff)]])
    image_add(fw, name, bm)
    assert bm.rows() == [[px(tint)]]


@pytest.mark.parametrize('name', [b'list_folder', b'player_playlist'])
@pytest.mark.parametrize('fmt', [1, 2, 3, 4])
@pytest.mark.parametrize('paper', [0xefe8db, 0x112233])
def test_a_dark_tint_fills_the_grey_disc_and_keeps_its_white_symbol(fw, card, bitmaps, name, fmt, paper):
    load(fw, card, theme_file(b'color bg #%06x' % paper, b'icon #62574c'), 'minimal')
    bm = bitmaps(fw, [[px(0x737373, 64), px(0x777777), px(0xbbbbbb), px(0xffffff, 180)]], fmt=fmt)
    image_add(fw, name, bm)
    edge = mix(0x62574c, 0xffffff, 1, 2)
    assert bm.rows() == [[px(0x62574c, 64), px(0x62574c), px(edge), px(0xffffff, 180)]]
    assert bm.padding() == {b'\x5a' * 8}


@pytest.mark.parametrize('name, colour', [
    (b'list_tidal', 0), (b'small_sysset', 0x666666), (b'stream_tidal', 0), (b'stream_config', 0x8e8e93),
    (b'stream_airplay', 0x00a0ff), (b'stream_app', 0x6c75e6)])
@pytest.mark.parametrize('paper', [0xefe8db, 0x112233])
def test_dark_discs_keep_white_symbols(fw, card, bitmaps, name, colour, paper):
    load(fw, card, theme_file(b'color bg #%06x' % paper, b'icon #62574c'), 'minimal')
    bm = bitmaps(fw, [[px(colour), px(0xffffff, 180)]])
    image_add(fw, name, bm)
    assert bm.rows() == [[px(0x62574c), px(0xffffff, 180)]]


@pytest.mark.parametrize('name', [b'tidal_confirm_ok', b'tidal_confirm_cancel', b'stream_tidal', b'stream_config'])
@pytest.mark.parametrize('paper, tint, expected', [
    (0x112233, 0xffffff, [0xb2b2b2, 0]), (0xefe8db, 0, [0, 0xffffff]), (0x112233, 0x587722, [0x587722, 0xffffff])])
def test_streaming_controls_and_rows_keep_their_contrast(fw, card, bitmaps, name, paper, tint, expected):
    load(fw, card, theme_file(b'color bg #%06x' % paper, b'icon #%06x' % tint), 'minimal')
    bm = bitmaps(fw, [[px(0x00ffff), px(0)]])
    image_add(fw, name, bm)
    assert bm.rows() == [[px(c) for c in expected]]


def test_a_near_grey_disc_with_a_stronger_rim_still_fills_on_a_dark_page(fw, card, bitmaps):
    load(fw, card, theme_file(b'color bg #112233', b'icon #62574c'), 'minimal')
    bm = bitmaps(fw, [[px(0x86868f), px(0x8e8e93), px(0xffffff)]])  # stream_config's rim, body and symbol
    image_add(fw, b'stream_config', bm)
    assert bm.rows() == [[px(0x62574c), px(0x62574c), px(0xffffff)]]


def test_a_white_symbol_with_no_disc_still_takes_the_dark_tint_on_light_paper(fw, card, bitmaps):
    load(fw, card, theme_file(b'color bg #efe8db', b'icon #000000'), 'modern')
    bm = bitmaps(fw, [[px(0x777777, 0), px(0xffffff)]])
    image_add(fw, b'list_music', bm)
    assert bm.get(1, 0) == px(0)


@pytest.mark.parametrize('paper, tint, peak', [(0xefe8db, 0x62574c, 55), (0x112233, 0x62574c, 55), (0xefe8db, 0xe86a24, 100)])
def test_a_pastel_settings_disc_reaches_full_dark_tint(fw, card, bitmaps, paper, tint, peak):
    load(fw, card, theme_file(b'color bg #%06x' % paper, b'icon #%06x' % tint), 'modern')
    bm = bitmaps(fw, [[px(0x9bffff), px(0xc3ffff), px(0xe4ffff, 128), px(0xffffff)]])
    image_add(fw, b'system_time', bm)
    def colour(sat, a=255):
        return (*(255 - (255 - v) * min(sat, peak) // peak for v in channels(tint)), a)
    assert bm.rows() == [[px(tint), colour(60), colour(27, 128), px(0xffffff)]]


def test_tinted_disc_keeps_its_white_glyph_and_alpha(fw, card, bitmaps):
    load(fw, card, theme_file(b'icon #ff8040'), 'modern')
    bm = bitmaps(fw, [[px(0x20a040, 180), px(0xffffff)]])
    image_add(fw, b'list_music', bm)
    assert bm.rows() == [[px(0xff8040, 180), px(0xffffff)]]


@pytest.mark.parametrize('name, base', [(b'list_album', 0x77), (b'local_album', 0x77), (b'player_playlist', 0x77),
                                       (b'drop_wifi', 0x44)])
@pytest.mark.parametrize('fmt', [1, 2, 3, 4])
def test_tint_colours_the_lines_on_a_grey_disc(fw, card, bitmaps, name, base, fmt):
    load(fw, card, theme_file(b'color bg #dcd9d0', b'icon #E86A24'), 'minimal')
    grey = base * 0x010101
    bm = bitmaps(fw, [[px(0x222222, 64), px(grey), px(0xbbbbbb), px(0xffffff, 180)]], fmt=fmt)
    image_add(fw, name, bm)
    edge = mix(grey, 0xe86a24, 0xbb - base, 255 - base)
    assert bm.rows() == [[px(0x222222, 64), px(grey), px(edge), px(0xe86a24, 180)]]
    assert bm.padding() == {b'\x5a' * 8}


@pytest.mark.parametrize('mark', [b'dot', b'chevron', b'chevron #102030', b'none'])
def test_home_mark_replaces_the_bases_own_mark(fw, card, st, mark):
    load(fw, card, theme_file(b'home mark dot #ff0000', b'home mark ' + mark), 'minimal')
    view, _ = library(fw, Ui(fw), name='home_page')
    view.props.update({'_ringnav_count': 4, '_ringnav_scope': 0, '_ringnav_index': 2})
    canvas = RowCanvas(fw)
    canvas.art['list_into'] = (12, 16)
    paint_rows(fw, view, canvas)
    fw.fn('navigation__paint_chevrons', None, C.c_void_p, C.c_void_p)(view.addr, canvas.addr)
    assert bool(canvas.boxes) == (mark == b'dot')
    assert len(canvas.icons) == (mark == b'chevron')
    assert sum(c == rgba(0x102030) for _, c in canvas.rects) == (11 if b'#' in mark else 0)
    assert canvas.fill == canvas.start[0] and st('raw_ink', C.c_uint).value == 0


def test_home_prompt_stays_off_the_settings_list(fw, card):
    load(fw, card, theme_file(b'home mark prompt'))
    settings, _ = library(fw, Ui(fw), name='home_page')
    fw.var('coverflow_home__home', Home).sets = settings.addr
    mark = fw.fn('card_theme_home_mark', C.c_int)
    assert not mark()
    settings.visible = 0
    assert mark()


@pytest.mark.parametrize('mark, x', [(b'dot', 39), (b'chevron', 18), (b'none', 18), (b'prompt', 35)])
def test_home_labels_leave_room_for_the_mark(fw, card, mark, x):
    from test_coverflow import Homes, Ui as HomeUi
    load(fw, card, theme_file(b'home mark ' + mark), 'modern' if mark in (b'dot', b'prompt') else 'minimal')
    ui = HomeUi(fw)
    h = Homes(ui)
    label = ui.make(h.rows['img_library'], 'hscroll_label', 80, 10, 200, 40)
    h.open(fw)
    assert ui.at(label)[0] == x


def test_a_stated_selections_home_chevron_is_its_texts(fw, card, st):
    """A pale select on a light page drew Home's `>` in the text's colour, over the select."""
    load(fw, card, theme_file(b'color bg #ffe4ef', b'color text #6b2450', b'accent #ff5c9a', b'color select #ffb8d2',
                              b'color select-text #6b2450'))
    view, _ = library(fw, Ui(fw), name='home_page')
    view.props.update({'_ringnav_count': 4, '_ringnav_scope': 0, '_ringnav_index': 2})
    canvas = RowCanvas(fw)
    canvas.art['list_into'], canvas.art[LIST_INTO_WHITE] = (12, 16), (50, 50)
    paint_rows(fw, view, canvas)
    fw.fn('navigation__paint_chevrons', None, C.c_void_p, C.c_void_p)(view.addr, canvas.addr)
    assert [size for size, _, _ in canvas.icons] == [(50, 50)]


def test_compacts_full_home_chevron_on_a_stated_selection_is_stocks_white_at_its_column(fw, card, st):
    """Compact's chevron_x (Full's Home) places stock's image: on the selected row its white one, in the text's colour,
    with its box there, not Classic's own image."""
    load(fw, card, theme_file(b'color bg #ffe4ef', b'color text #6b2450', b'accent #ff5c9a', b'color select #ffb8d2',
                              b'color select-text #6b2450'), HOME=1)
    view, _ = library(fw, Ui(fw), name='home_page')
    view.props.update({'_ringnav_count': 4, '_ringnav_scope': 0, '_ringnav_index': 2})
    canvas = RowCanvas(fw)
    canvas.art['list_into'], canvas.art[LIST_INTO_WHITE] = (12, 16), (50, 50)
    paint_rows(fw, view, canvas)
    fw.fn('navigation__paint_chevrons', None, C.c_void_p, C.c_void_p)(view.addr, canvas.addr)
    # the box's left edge, the helper's rows at x 20
    assert [(size, x - 25 - 20) for size, x, _ in canvas.icons] == [((50, 50), 302)]


@pytest.mark.parametrize('lines, role', [((b'color muted #5a4431', b'color text #2b1d12'), 1),
                                         ((b'color text #2b1d12',), None), ((), None)])
def test_minimal_homes_other_rows_take_the_stated_muted(fw, card, st, ct, lines, role):
    """Minimal's Home draws the rows not selected grey: a stated muted's, final; none, the grey as the page flips it
    (a stated text is the selected row's)."""
    load(fw, card, theme_file(b'color bg #f3efe6', *lines), 'minimal')
    view, rows = library(fw, Ui(fw), name='home_page')
    fw.var('coverflow_home__home', Home).list = view.addr
    st('sel_widget', C.c_void_p).value = rows[2].addr
    canvas, drawn = RowCanvas(fw), []
    fw.mock('canvas_draw_text', lambda *_: drawn.append(canvas.text_color))
    fw.fn('navigation__paint_caps', None, C.c_void_p, C.c_void_p)(rows[0].children[0].addr, canvas.addr)
    own = fw.fn('ui_ink', C.c_uint, C.c_uint)(rgba(O['SUDO_MUTED']))
    assert drawn and set(drawn) == {own if role is None else rgba(col(ct)[role] & 0xffffff)}
    assert st('raw_ink', C.c_uint).value == 0


@pytest.mark.parametrize('theme', ['compact', 'modern'])
def test_a_grey_flipped_while_a_grey_custom_accent_s_row_is_held_leaves_that_row_as_it_was(fw, card, scheme_at, theme):
    """A pop-up holds scheme()'s row across the greys it flips, so the flip must not rewrite that row under it."""
    load(fw, card, theme_file(b'color bg #101820'), theme, ACCENT=O['CUSTOM_ACCENT'], ACCENT_R=0xc0, ACCENT_G=0xc0, ACCENT_B=0xc0)
    s = fw.fn('scheme', C.c_void_p)()
    held = (C.c_ubyte.from_address(s + scheme_at['flags']).value, C.c_uint.from_address(s + scheme_at['sel_text']).value)
    fw.fn('ui_ink', C.c_uint, C.c_uint)(0xff808080)
    assert (C.c_ubyte.from_address(s + scheme_at['flags']).value, C.c_uint.from_address(s + scheme_at['sel_text']).value) == held


@pytest.mark.parametrize('theme', ['modern', 'compact'])
@pytest.mark.parametrize('selection, ink', [(0xffddaa, 0x231104), (0x231104, 0xffddaa)])
def test_home_dot_on_a_band_uses_the_selected_text(fw, card, theme, selection, ink):
    load(fw, card, theme_file(b'color bg #202020', b'color select #%06x' % selection,
                              b'color select-text #%06x' % ink, b'home mark dot'), theme)
    view, _ = library(fw, Ui(fw), name='home_page')
    view.props.update({'_ringnav_count': 4, '_ringnav_scope': 0, '_ringnav_index': 2})
    canvas = RowCanvas(fw)
    paint_rows(fw, view, canvas)
    assert canvas.boxes[-1][1] == rgba(ink)


def test_minimal_homes_dot_is_the_text_on_a_stated_selection(fw, card, st):
    """Minimal's Home marks its row with a dot, white in stock's terms: the text's own colour, as the fill is final."""
    load(fw, card, theme_file(b'color bg #f3efe6', b'color text #2b1d12', b'accent #b8471f', b'color select #b8471f'), 'minimal')
    view, _ = library(fw, Ui(fw), name='home_page')
    view.props.update({'_ringnav_count': 4, '_ringnav_scope': 0, '_ringnav_index': 2})
    canvas = RowCanvas(fw)
    paint_rows(fw, view, canvas)
    assert [b[1] for b in canvas.boxes] == [rgba(0x2b1d12)]


# Drawn: the bar and the separators
def bar_label(world, bar):
    return world.add(bar, 'label_clock', 'label', box=(150, 0, 75, 26))


@pytest.mark.parametrize('theme', ['minimal', 'modern', 'compact'])
def test_the_bar_takes_its_colour_and_its_text_and_glyphs_the_bar_texts(fw, card, st, world, bitmaps, theme):
    load(fw, card, ALL_LINES, theme)
    bar = system_bar(fw, world)
    canvas = Canvas(fw)
    paint_bg(fw, bar, canvas)
    assert canvas.fills[0] == (0, 0, 375, 26, rgba(0x432f22))
    st('paint_w', C.c_void_p).value = bar_label(world, bar)
    assert style_color(fw, rgba(0xffffff), b'text_color') == rgba(0xf3ebda)
    glyph = bitmaps(fw, [[px(0xffffff), px(0xffffff), (0, 0, 0, 0)]])  # a white mark, no plate
    image_add(fw, b'bar_bt', glyph)  # loaded as the bar paints: its colours
    assert glyph.rows() == [[px(0xf3ebda), px(0xf3ebda), (0, 0, 0, 0)]]
    st('paint_w', C.c_void_p).value = world.add(world.window('localmusic_page'), 'title', 'label')
    assert style_color(fw, rgba(0xffffff), b'text_color') == rgba(0x2b1d12)  # off the bar: the page's text


def test_a_bar_line_alone_colours_the_bar(fw, card, world):
    """bar with no bar-text: the bar its colour, its text the ink fitted on it."""
    load(fw, card, theme_file(b'color bg #e9dfc9', b'color bar #432f22'))
    canvas = Canvas(fw)
    paint_bg(fw, system_bar(fw, world), canvas)
    assert canvas.fills[0][4] == rgba(0x432f22)


def test_classics_gloss_bar_keeps_the_pages_text(fw, card, st, world):
    """Status Bar: Classic draws its own gloss, so its text is the page's, not the bar line's."""
    load(fw, card, ALL_LINES, STATUSBAR=3)
    bar = system_bar(fw, world)
    st('paint_w', C.c_void_p).value = bar_label(world, bar)
    assert style_color(fw, rgba(0xffffff), b'text_color') == rgba(0x2b1d12)


def test_a_line_separates_the_rows_on_the_page(fw, card, st):
    """line: the separators under a page's detail rows, the page's colour over a pixel row of the line."""
    load(fw, card, ALL_LINES)
    own = 0x1234
    sep = fw.fn('card_theme_sep', C.c_void_p, C.c_void_p)(own)
    assert sep != own
    n, pos, rgb = C.c_ubyte.from_address(sep).value, (C.c_ubyte * 2).from_address(sep + 1)[:], (C.c_uint * 2).from_address(sep + 16)[:]
    assert (n, pos, rgb) == (2, [0, 100], [0xe9dfc9, 0xc9bfa9])
    h = next(t for t in THEMES if t['id'] == 'compact')['page_detail']
    ui = Ui(fw)
    g(fw, 'g_backlight_status', 1)
    view = ui.add('scroll_view', ui.window('about_page'), (0, 26, 375, 294))
    view.byte_at(O['VIEW_VERTICAL']).value, view.int_at(O['VIEW_CONTENT_H']).value = 1, 3 * h
    for i in range(3):
        ui.add('list_item', view, (0, i * h, 375, h), '_page_tall').clickable()
    view.props.update({'_ringnav_count': 3, '_ringnav_scope': 1, '_ringnav_index': 1})
    st('touch_mode').value = 1
    canvas = Canvas(fw)
    paint_bg(fw, view.addr, canvas)
    rows = canvas.rows(x=0, w=375)
    assert sorted(y for y, c in rows.items() if c == rgba(0xc9bfa9)) == [h - 1, 2 * h - 1, 3 * h - 1]  # touch: each row's
    assert all(rows[y - 2] == rgba(0xe9dfc9) for y in (h, 2 * h, 3 * h))


# The bar's capitals: Compact's own title label
def test_caps_bar_writes_the_bars_title_in_capitals_once(fw, card, st, world):
    load(fw, card, theme_file(b'caps bar'))
    bar = world.window('system_bar', 'system_bar', box=(0, 0, 375, 26), top=False)
    title = world.add(bar, 'label_title', 'hscroll_label', box=(142, 0, 91, 26))
    st('bar_title', C.c_void_p).value = title
    write = fw.fn('status_bar__bar_title_write', None, C.c_char_p)
    write('Álbums ıx'.encode())
    assert world[title].text == 'ÁLBUMS IX' and len(world.timers) == 1
    write('Álbums ıx'.encode())
    assert len(world.timers) == 1 and not fw.calls('widget_set_text_utf8')  # as it shows: not written again


def test_a_new_title_sharing_its_first_letter_is_written(fw, card, st, world):
    load(fw, card, theme_file(b'caps bar'))
    bar = world.window('system_bar', 'system_bar', box=(0, 0, 375, 26), top=False)
    title = world.add(bar, 'label_title', 'hscroll_label', box=(142, 0, 91, 26))
    st('bar_title', C.c_void_p).value = title
    write = fw.fn('status_bar__bar_title_write', None, C.c_char_p)
    write(b'Albums')
    write(b'Artists')
    assert world[title].text == 'ARTISTS'


def test_caps_ends_its_capitals_with_a_nul(fw, card):
    load(fw, card, theme_file(b'caps bar'))
    out = (C.c_uint * 8)(*([0xffffffff] * 8))
    s = (C.c_uint * 3)(ord('a'), ord('b'), 0)
    assert fw.fn('card_theme_caps', C.c_int, C.c_void_p, C.c_uint, C.c_void_p, C.c_int)(out, 8, s, 1) == 1
    assert out[:3] == [ord('A'), ord('B'), 0]


def test_without_caps_the_bars_title_is_as_written(fw, card, st, world):
    load(fw, card, theme_file(b'caps home'))
    bar = world.window('system_bar', 'system_bar', box=(0, 0, 375, 26), top=False)
    title = world.add(bar, 'label_title', 'hscroll_label', box=(142, 0, 91, 26))
    st('bar_title', C.c_void_p).value = title
    fw.fn('status_bar__bar_title_write', None, C.c_char_p)(b'Albums')
    assert world[title].text == 'Albums'
