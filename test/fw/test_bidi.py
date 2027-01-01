"""Stock's visual copy of a right-to-left string, as drawn by the album and lyric painters."""
import ctypes as C

import pytest

from conftest import O, high_halves, libc, rgba
from test_lyrics import TEXT, X, lit_page
from test_nav_lists import Canvas, TRACK
from test_nav_painters import mapped
from test_nav_playing import wide


def bidi(fw, at=0, result=0):
    """Stock's bidi_t starts with a pointer then its length. The host reads the two words as one
    pointer, so a visual copy of n characters lives at n << 32, with n also its length."""
    fw.mock('bidi_init', lambda *_: 0)
    fw.mock('bidi_type_from_name', lambda *_: 0)
    fw.mock('bidi_log2vis', lambda buf, *_: setattr(C.c_void_p.from_address(buf), 'value', at) or result)
    fw.mock('bidi_deinit', lambda *_: 0)
    return fw.fn('bidi_visual', C.c_int, C.c_void_p, C.c_uint, C.c_void_p)


@pytest.mark.parametrize('code, rtl', [
    (0x58f, False), (0x590, True), (0x8ff, True), (0x900, False),
    (0xfb1c, False), (0xfb1d, True), (0xfdff, True), (0xfe00, False),
    (0xfe6f, False), (0xfe70, True), (0xfeff, True), (0xff00, False),
])
def test_only_the_right_to_left_ranges_ask_stock_to_reorder(fw, code, rtl):
    visual = bidi(fw, result=-1)
    assert not visual(wide('A' + chr(code)), 2, None)
    assert bool(fw.calls('bidi_init')) == bool(fw.calls('bidi_deinit')) == rtl


@pytest.mark.parametrize('result, at', [(-1, 0), (0, 0), (0, 3 << 32)])
def test_a_missing_or_short_visual_copy_leaves_the_output_alone(fw, result, at):
    out = wide('kept')
    visual = bidi(fw, at, result)
    assert not visual(wide('שלום'), 4, out) and list(out) == list(wide('kept'))
    assert [name for name, _ in fw.calls() if name.startswith('bidi_')] == [
        'bidi_type_from_name', 'bidi_init', 'bidi_log2vis', 'bidi_deinit']


LONG = high_halves(1).start


def test_the_visual_copy_has_exactly_the_input_length(fw):
    at = LONG << 32
    text = 'א' * (LONG - 1) + 'ב'
    with mapped((at, 4 * LONG)):
        C.memmove(at, wide(text[::-1]), 4 * LONG)
        out = wide('?' * LONG + '!')
        assert bidi(fw, at)(wide(text), LONG, out) == 1
        assert list(out) == list(wide(text[::-1] + '!'))
        assert len(fw.calls('bidi_deinit')) == 1


@pytest.fixture
def word(fw):
    if hasattr(libc, '__asan_init'):
        pytest.skip("ASan's shadow reserves the addresses whose high word fits a short bidi_t length")
    text = 'שלום'
    at = len(text) << 32
    with mapped((at, 4096)):
        C.memmove(at, wide(text[::-1]), 4 * len(text))
        bidi(fw, at)
        yield text


def test_a_right_to_left_album_is_clipped_as_one_run_without_letter_spacing(fw, word):
    canvas = Canvas(fw)
    fw.mock('canvas_measure_text', lambda c, s, n, *_: n * 9.6)
    draw = fw.fn('navigation__draw_spaced', C.c_int, C.c_void_p, C.c_void_p, *([C.c_int] * 5))
    for limit in (0, 20, 80):
        canvas.texts.clear()
        canvas.clips.clear()
        assert draw(canvas.at, wide(word), 10, 20, 14, TEXT, limit) == 38 + TRACK
        assert canvas.texts == ([(word[::-1], 10, 20, TEXT)] if limit else [])
        assert canvas.clips == ([(10, 20, limit, 28), canvas.clip] if limit else [])


def test_a_right_to_left_lyric_lights_from_the_right_on_its_shaped_width(fw, word):
    page = lit_page(fw, f'[00:01.00]<00:01.00>{word}\n'.encode(), [(1, word)])
    fw.mock('canvas_measure_text', lambda c, s, n, *_: 32.0)
    dim, lit = rgba(O['LYRIC_DIM']), rgba(O['LYRIC_LIT'])
    edge = 375 - X - 17  # half the 32 px visual copy plus its two bold passes
    for ms, expected in [(1000, [(0, 375, dim)]), (1400, [(0, edge, dim), (edge, 375, lit)]), (1800, [(0, 375, lit)])]:
        assert page.line(ms) == 0
        inks, restore = page.paint(0)
        assert [(c[0], c[0] + c[2], ink) for c, ink, _ in inks] == expected
        for _, _, draws in inks:
            assert [(s, x) for s, x, y in draws] == [(word[::-1], 375 - X - 34 + i) for i in range(3)]
        assert restore == (page.base, TEXT)
