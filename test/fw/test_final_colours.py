"""Final colours end with the paint that asked for them: ui_ink_raw holds Light Mode's flip off while a painter draws a
card theme's or a prompt's own colours, then goes back to what it was. Left on, every page after it would keep the dark
half's colours on light paper until a restart."""
import ctypes as C

import pytest

import test_lyrics
import test_visualizer as vis
from conftest import O, st  # noqa: F401
from test_card_rules import rules
from test_card_theme import DST, INDEX, card, start  # noqa: F401
from test_flat_dialogs import modern
from test_nav_painters import Confirm, layout  # noqa: F401


def lyrics(fw, card, st):
    card.files[DST] = rules(b'color bg #ffffff', b'color scroll_lrc #000000')
    start(fw, THEME=INDEX['minimal'])
    page = test_lyrics.lit_page(fw, b'[00:01.00]<00:01.00>one <00:02.00>two\n', [(1, 'one two')])
    page.line(1500)
    return lambda: page.paint(0)[0]


def visualizer(fw, card, st):
    card.files[DST] = rules(b'color bg #ffffff', b'color visualizer #213243')
    start(fw, THEME=INDEX['modern'])
    now = vis.Now(fw, style='1', now=100001)
    now.handler(now.v.page, O['EVT_CLICK'])()
    canvas = vis.Canvas(fw)

    def paint():
        vis.paint(fw, now.v.page, canvas)
        vis.paint(fw, now.win, canvas)
        return canvas.drawn
    return paint


def prompt(fw, card, st):
    confirm = Confirm(fw, modern(fw, st, light=1))
    return lambda: confirm.paint().texts


@pytest.mark.parametrize('held', [0, 1])  # 1: painted inside another's final colours, which go on after it
@pytest.mark.parametrize('page', [lyrics, visualizer, prompt])
def test_a_page_in_final_colours_leaves_the_flip_as_it_found_it(fw, card, st, layout, page, held):  # noqa: F811
    paint = page(fw, card, st)
    ink, hold = fw.fn('ui_ink', C.c_uint, C.c_uint), fw.fn('ui_ink_raw', C.c_uint, C.c_uint)
    assert ink(0xffffffff) != 0xffffffff  # a light page: white words are turned
    hold(held)
    before = ink(0xffffffff)
    assert paint()
    assert ink(0xffffffff) == before and hold(0) == held
