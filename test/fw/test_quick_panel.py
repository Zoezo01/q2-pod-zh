"""A card theme's `panel modern` or `panel minimal` (docs/internals.md, card themes): Quick Settings and the volume over it take
the named look whole, whatever the theme under it: the bar, its touch, its swipe and its pressed buttons."""
import pytest

from conftest import O
from test_card_theme import DST, card, theme_file  # noqa: F401 (fixture)
from test_flat_pages import lit_of
from test_nav_display_library import POINTER_MOVE, SLIDE_PX, Quick, QuickPage, Stock, Ui, pressdown
from test_nav_paint import MODERN, Canvas, fill_props, paint_bg, quick_window, scrub, st, theme, vol_paint, volume, world  # noqa: F401 (fixtures)
from test_nav_painters import MINIMAL
from test_nav_painters import Quick as QuickInit

PANELS = [(MINIMAL, b'modern', True), (MODERN, b'minimal', False)]


@pytest.fixture(params=PANELS, ids=['Minimal, panel modern', 'Modern, panel minimal'])
def panel(request, fw, card):  # noqa: F811
    """The base theme's number with the other look's panel, and whether the panel is Modern's flat one."""
    base, style, flat = request.param
    card.files[DST] = theme_file(b'panel ' + style)
    return base, flat


def test_the_brightness_bar_is_the_panel_s_and_never_two_at_once(fw, world, panel):  # noqa: F811
    """Stock's bar goes clear exactly where Q2 Pod draws its own over it."""
    base, flat = panel
    theme(fw, base)
    slider = quick_window(world)[2]
    paint_bg(fw, slider, Canvas(fw))
    canvas = scrub(fw, world, slider, 50)
    assert (fill_props(world, slider)['_ringnav_fill'] == 1, bool(canvas.fills)) == (flat, flat)
    if flat:
        lit, rest = lit_of(fw, canvas)
        assert lit and rest and [n for n, _ in canvas.arts][0].startswith('flat_drop_dim')


def test_the_volume_over_quick_settings_is_on_the_bar_s_card_only_with_the_flat_panel(fw, world, st, panel):  # noqa: F811
    base, flat = panel
    theme(fw, base)
    dialog, vol, _ = volume(fw, world, st, 50, under='statusbar_dialog')
    canvas = vol_paint(fw, dialog)
    assert (world.at(vol) == (18, 226, 339, 62)) == flat
    assert flat == (min(f[1] for f in canvas.fills) == 226)  # the card's top


@pytest.mark.parametrize('start', [225, 226])
def test_the_swipe_up_starts_at_the_panel_s_own_line(fw, st, panel, start):  # noqa: F811
    """The flat panel's swipe counts from its bar's card, 226 down; Minimal's is stock's own, lower."""
    base, flat = panel
    theme(fw, base)
    ui = Ui(fw)
    qs, stock = QuickPage(fw, ui, st), Stock(fw, ui)
    pressdown(fw).value = start
    stock.send(qs.dialog, POINTER_MOVE, x=100, y=start - SLIDE_PX)
    assert pressdown(fw).value == (O['QS_SWIPE_STOCK'] if flat and start == 226 else start)


def test_a_button_shows_its_press_only_where_the_panel_paints_it(fw, st, panel):  # noqa: F811
    base, flat = panel
    quick = QuickInit(fw, st, base)
    quick.press('img_wifiswitch')
    pressed = fw.var('quick_settings__quick', Quick).pressed
    assert (pressed == quick.icons['img_wifiswitch'].addr) == flat
