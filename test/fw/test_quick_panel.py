"""A card theme's `panel modern` or `panel minimal` (docs/internals.md, card themes): Quick Settings and the volume over it take
the named look whole, whatever the theme under it: the bar, its touch, its swipe and its pressed buttons.

Then the edge cases of Quick Settings' touch itself (quick_settings.c): its hold, its pressed button, its swipe up and its slider's touch."""
import pytest

from conftest import O
from test_card_theme import DST, card, theme_file  # noqa: F401 (fixture)
from test_flat_pages import lit_of
from test_nav_display_library import POINTER_DOWN, POINTER_MOVE, SLIDE_PX, Quick, QuickPage, Stock, Ui, pressdown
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


@pytest.mark.parametrize('covered', [True, False])
def test_a_hold_opens_nothing_once_quick_settings_is_covered_or_the_finger_is_up(fw, st, covered):  # noqa: F811
    fw.mock('stock_quicksettings_trampoline', lambda *_: 0)  # stock's own init, which Quick Settings' runs first
    quick = QuickInit(fw, st)
    quick.press('img_wifiswitch')
    if covered:
        quick.ui.window('confirminfo_dialog', kind='dialog')
    else:
        quick.ui.pressed = 0  # lifted, with no release to end the hold
    assert fw.var('quick_settings__quick', Quick).win == quick.win.addr  # still pending when its timer fires
    quick.hold()
    assert not fw.calls('navigator_to') and not fw.calls('dialog_quit') and not quick.dispatched


def test_a_swipe_begun_on_stock_s_own_line_is_left_to_stock(fw, st):  # noqa: F811
    theme(fw, MODERN)
    ui = Ui(fw)
    qs, stock = QuickPage(fw, ui, st), Stock(fw, ui)
    start = O['QS_SWIPE_STOCK'] + 1
    pressdown(fw).value = start
    stock.send(qs.dialog, POINTER_MOVE, x=100, y=start - SLIDE_PX)
    assert pressdown(fw).value == start
    pressdown(fw).value = start - 2  # just above stock's line: the same swipe counts
    stock.send(qs.dialog, POINTER_MOVE, x=100, y=start - 2 - SLIDE_PX)
    assert pressdown(fw).value == O['QS_SWIPE_STOCK']


def test_no_swipe_counts_while_the_pull_down_still_slides(fw, st):  # noqa: F811
    theme(fw, MODERN)
    ui = Ui(fw)
    qs, stock = QuickPage(fw, ui, st, state=2), Stock(fw, ui)
    start = O['QS_SWIPE_Y']
    pressdown(fw).value = start
    stock.send(qs.dialog, POINTER_MOVE, x=100, y=start - SLIDE_PX)
    assert pressdown(fw).value == start
    qs.state.value = 3  # open: the same move counts
    stock.send(qs.dialog, POINTER_MOVE, x=100, y=start - SLIDE_PX)
    assert pressdown(fw).value == O['QS_SWIPE_STOCK']


@pytest.mark.parametrize('slide', [0, -1])  # the slider's touch still undecided, or already the swipe's
def test_a_swipe_counts_on_a_touch_the_slider_has_not_taken(fw, st, slide):  # noqa: F811
    theme(fw, MODERN)
    ui = Ui(fw)
    qs, stock = QuickPage(fw, ui, st), Stock(fw, ui)
    qs.quick.slider, qs.quick.slide = qs.slider.addr, slide
    pressdown(fw).value = O['QS_SWIPE_Y']
    stock.send(qs.dialog, POINTER_MOVE, x=100, y=O['QS_SWIPE_Y'] - SLIDE_PX)
    assert pressdown(fw).value == O['QS_SWIPE_STOCK']


@pytest.mark.parametrize('kind, dx, dy, cancels', [
    (POINTER_MOVE, 0, 10, 0), (POINTER_MOVE, 0, 11, 1), (POINTER_MOVE, 0, -11, 1), (O['EVT_POINTER_MOVE_BEFORE'], 11, 0, 1),
    (O['EVT_FOCUS'], 100, 100, 0)])
def test_a_hold_ends_with_either_move_past_its_box_and_no_unrelated_event(fw, st, kind, dx, dy, cancels):  # noqa: F811
    ui = Ui(fw)
    qs, stock = QuickPage(fw, ui, st), Stock(fw, ui)
    icon = ui.add('image', qs.dialog)
    qs.quick.timer, qs.quick.x, qs.quick.y, qs.quick.win, qs.quick.icon = 4, 60, 60, qs.dialog.addr, icon.addr
    stock.send(icon, kind, x=60 + dx, y=60 + dy)
    assert (qs.quick.timer, qs.quick.icon) == ((0, None) if cancels else (4, icon.addr))


def test_an_aborted_touch_lets_go_of_the_pressed_quick_button(fw, st):  # noqa: F811
    ui = Ui(fw)
    qs, stock = QuickPage(fw, ui, st), Stock(fw, ui)
    icon = ui.add('image', qs.dialog)
    qs.quick.pressed = icon.addr
    stock.send(icon, O['EVT_POINTER_ABORT'], x=1, y=1)
    assert not qs.quick.pressed and [a[0] for _, a in fw.calls('widget_invalidate_force')] == [icon.addr]


def test_a_press_elsewhere_on_quick_settings_reaches_stock_and_starts_no_slider_touch(fw, st):  # noqa: F811
    ui = Ui(fw)
    qs, stock = QuickPage(fw, ui, st), Stock(fw, ui)
    icon = ui.add('image', qs.dialog, name='img_lock')
    stock.send(icon, POINTER_DOWN, x=100, y=100)
    assert stock.seen == [(icon.addr, POINTER_DOWN, 100, 100)] and not qs.quick.slider


def test_a_move_s_before_children_pass_leaves_the_slider_s_touch_undecided(fw, st):  # noqa: F811
    ui = Ui(fw)
    qs, stock = QuickPage(fw, ui, st), Stock(fw, ui)
    s, before = qs.slider, O['EVT_POINTER_MOVE_BEFORE']
    stock.send(s, POINTER_DOWN, x=100, y=210)
    stock.send(s, before, x=100 + SLIDE_PX, y=210)  # far enough sideways, were it the move itself
    assert stock.seen == [(s.addr, before, 100 + SLIDE_PX, 210)]  # passed on, no press ahead of it
    assert (qs.quick.slider, qs.quick.slide) == (s.addr, 0)


def test_a_drag_as_steep_as_it_is_wide_is_the_swipe_s_not_the_slider_s(fw, st):  # noqa: F811
    ui = Ui(fw)
    qs, stock = QuickPage(fw, ui, st), Stock(fw, ui)
    stock.send(qs.slider, POINTER_DOWN, x=100, y=210)
    stock.send(qs.slider, POINTER_MOVE, x=100 + SLIDE_PX, y=210 - SLIDE_PX)
    assert stock.seen == [] and qs.quick.slide == -1
