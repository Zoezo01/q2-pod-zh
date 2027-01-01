"""patch/setting_edit.c: the setting editors (stock's pages with no list) and Classic's Set Date and Set Time."""

import calendar
import ctypes as C
import re
import struct

import pytest

from conftest import O, Config

from test_nav_loop import Canvas, EVENT_KEY, EVT_CLICK, EVT_DESTROY, EVT_VALUE_CHANGED, KEY_BACK_BTN, KEY_CENTER, KEY_FWD_BTN, KEY_NEXT, KEY_PREV, KEY_RETURN, SELECTOR_INDEX, STOP, Ui, W, keys, slider_window, stock_bytes  # noqa: F401 (fixtures, by name)


# The setting editors (stock's pages with no list).
@pytest.mark.parametrize('name', ['backlight_page', 'maxvol_page', 'bootvol_page', 'balance_page'])
def test_the_wheel_steps_a_setting_through_its_own_buttons(fw, keys, name):
    ui = Ui(fw)
    slider_window(ui, name)
    assert keys(KEY_NEXT) == STOP and keys(KEY_PREV, 10) == STOP and keys(KEY_NEXT, 10) == STOP
    assert ui.clicks == [(b'img_add', EVT_CLICK), (b'img_dec', EVT_CLICK), (b'img_add', EVT_CLICK)]


def test_a_disabled_button_is_not_pressed(fw, keys):
    ui = Ui(fw)
    top = slider_window(ui)
    top.find(b'img_add').ints[b'enable'] = 0  # at the maximum
    keys(KEY_NEXT)
    assert ui.clicks == []


def test_the_wheel_waits_for_a_sliding_page(fw, keys):
    ui = Ui(fw)
    slider_window(ui)
    ui.animating = 1
    assert keys(KEY_NEXT) == STOP and ui.clicks == []


def test_the_wheel_waits_while_a_finger_is_down(fw, keys):
    ui = Ui(fw)
    slider_window(ui)
    fw.mock('window_manager_get_pointer_pressed', lambda *_: 1)
    assert keys(KEY_NEXT) == STOP and ui.clicks == []


def test_centre_goes_back_from_a_setting_once_no_second_press_comes(fw, keys, stock_bytes):
    ui = Ui(fw)
    slider_window(ui)
    assert keys(KEY_CENTER) == STOP and not fw.calls('navigator_back')
    C.c_ubyte.from_address(O['KEY_LOCKOUT']).value = 8  # stock's lockout after the centre key
    ui.fire('setting_edit__edit_single')
    assert len(fw.calls('navigator_back')) == 1 and C.c_ubyte.from_address(O['KEY_LOCKOUT']).value == 0


def test_a_double_centre_on_a_setting_turns_the_screen_off(fw, keys):
    ui = Ui(fw)
    slider_window(ui)
    keys(KEY_CENTER)
    keys(KEY_CENTER, 100)
    assert [C.c_int.from_address(c[1][1] + EVENT_KEY).value for c in fw.calls('on_wm_keyup_fun')] == [KEY_CENTER]
    assert not ui.due('setting_edit__edit_single') and not fw.calls('navigator_back')


def test_a_centre_after_an_overdue_one_runs_it_and_waits_again(fw, keys):
    ui = Ui(fw)
    slider_window(ui)
    keys(KEY_CENTER)
    keys(KEY_CENTER, 400)  # the first's timer never ran
    assert len(fw.calls('navigator_back')) == 1 and len(ui.due('setting_edit__edit_single')) == 1


def test_a_pending_centre_does_nothing_while_the_page_slides(fw, keys):
    ui = Ui(fw)
    slider_window(ui)
    keys(KEY_CENTER)
    ui.animating = 1
    ui.fire('setting_edit__edit_single')
    assert not fw.calls('navigator_back')


@pytest.mark.parametrize('why', ['locked', 'finger'])
def test_a_pending_centre_does_nothing_once_locked_or_under_a_finger(fw, keys, why):
    ui = Ui(fw)
    slider_window(ui)
    keys(KEY_CENTER)
    C.c_ubyte.from_address(O['KEY_LOCKOUT']).value = 8  # stock's lockout after the centre key
    if why == 'locked':
        fw.var('g_lockscreen_pageflag', C.c_ubyte).value = 1
    else:
        fw.mock('window_manager_get_pointer_pressed', lambda *_: 1)
    ui.fire('setting_edit__edit_single')
    assert not fw.calls('navigator_back') and C.c_ubyte.from_address(O['KEY_LOCKOUT']).value == 8


def quick_window(ui, value=50, lo=10, hi=100, visible=1):
    top = ui.window('statusbar_dialog', 'dialog')
    slider = top.add(W(ui, 'slider', 'slider_backlight', value=value, min=lo, max=hi))
    slider.visible = visible
    return slider


@pytest.mark.parametrize('value, key, want', [(50, KEY_NEXT, 51), (50, KEY_PREV, 49), (100, KEY_NEXT, 100), (10, KEY_PREV, 10)])
def test_quick_settings_wheel_sets_the_brightness_slider(fw, keys, value, key, want):
    ui = Ui(fw)
    I = fw.var('fw_ctx_g_dropdown_menu_state', C.c_int)
    I.value = 3  # open
    slider = quick_window(ui, value)
    assert keys(key) == STOP and slider.ints[b'value'] == want


@pytest.mark.parametrize('state, timer, visible', [(1, -1, 1), (2, -1, 1), (3, 4, 1), (3, -1, 0)])
def test_quick_settings_wheel_waits_while_it_slides(fw, keys, state, timer, visible):
    ui = Ui(fw)
    fw.var('fw_ctx_g_dropdown_menu_state', C.c_int).value = state
    slider = quick_window(ui, visible=visible)
    slider.parent.ints[b'timer_idex'] = timer
    assert keys(KEY_NEXT) == STOP and slider.ints[b'value'] == 50


def test_quick_settings_wheel_as_volume_is_stocks(fw, keys):
    Config(fw, QSVOLUME=b'1')
    ui = Ui(fw)
    fw.var('fw_ctx_g_dropdown_menu_state', C.c_int).value = 3
    slider = quick_window(ui)
    keys(KEY_NEXT)
    assert slider.ints[b'value'] == 50 and fw.calls('stock_keyup_trampoline')


def time_window(ui, name='manualtime_page', at=(4, 2, 4, 9, 5)):
    """Stock's Set Date and Time page: a slide view of a date page (year from 2022, month, day) and a time
    page (hour 0-23, minute), and OK; the sleep timer's has hour and minute only."""
    top = ui.window(name)
    slide = top.add(W(ui, 'slide_view', 'slide_view', value=0))
    pages = [slide.add(W(ui, 'view', 'date')), slide.add(W(ui, 'view', 'time'))]
    for page in pages:
        page.add(W(ui, 'view', 'view_back'))
    fields = [('tselector_year', 30, 0), ('tselector_month', 12, 0), ('tselector_day', 31, 0), ('tselector_hour', 24, 1), ('tselector_min', 60, 1)]
    for (field, options, page), index in zip(fields, at):
        if name == 'manualtime_page' or page:
            pages[page].add(W(ui, 'text_selector', field, options=options)).int(SELECTOR_INDEX, index)
    top.add(W(ui, 'view', 'img_dot'))
    top.add(W(ui, 'view', 'slide_indicator'))
    top.add(W(ui, 'view', 'ok_box')).add(W(ui, 'button', 'btn_enter', click=True, text='OK'))
    return top


def field(top):
    return top.ints.get(b'_edit_field', 0)


def index(top, name):
    return top.find(name.encode()).int(SELECTOR_INDEX)


def centre(ui, keys):
    """A single Centre, its double-press window gone."""
    keys(KEY_CENTER, 300)
    ui.fire('setting_edit__edit_single')


def test_the_wheel_turns_the_edited_field_within_its_options(fw, keys):
    ui = Ui(fw)
    top = time_window(ui)
    top.ints[b'_edit_field'] = 1
    keys(KEY_NEXT)
    assert index(top, 'tselector_month') == 3
    for _ in range(20):
        keys(KEY_NEXT, 10)
    assert index(top, 'tselector_month') == 11 and field(top) == 1
    assert index(top, 'tselector_year') == 4  # the others stay


def test_centre_walks_the_fields_then_presses_ok(fw, keys):
    ui = Ui(fw)
    top = time_window(ui)
    seen = []
    for _ in range(5):
        centre(ui, keys)
        seen.append(field(top))
    assert seen == [1, 2, 3, 4, 5] and ui.clicks == []
    assert top.find(b'slide_view').ints[b'value'] == 1  # the time page shows its fields
    centre(ui, keys)
    assert ui.clicks == [(b'btn_enter', EVT_CLICK)] and len(fw.calls('navigator_back')) == 1  # set, and back


@pytest.mark.parametrize('key, want', [(KEY_NEXT, 0), (KEY_PREV, 4)])
def test_the_wheel_on_ok_goes_back_to_the_fields(fw, keys, key, want):
    ui = Ui(fw)
    top = time_window(ui)
    top.ints[b'_edit_field'] = 5
    top.find(b'slide_view').ints[b'value'] = 1
    keys(key)
    assert field(top) == want and top.find(b'slide_view').ints[b'value'] == (want >= 3)


def test_the_side_buttons_step_between_fields_and_ok(fw, keys):
    ui = Ui(fw)
    top = time_window(ui)
    seen = []
    for key in [KEY_FWD_BTN] * 7 + [KEY_BACK_BTN] * 7:
        assert keys(key, 10) == STOP
        seen.append(field(top))
    assert seen == [1, 2, 3, 4, 5, 5, 5, 4, 3, 2, 1, 0, 0, 0]
    assert not fw.calls('stock_keyup_trampoline')  # not stock's track skip


def test_a_side_button_drops_a_pending_centre(fw, keys):
    ui = Ui(fw)
    top = time_window(ui)
    keys(KEY_CENTER)
    keys(KEY_FWD_BTN, 10)
    assert field(top) == 1
    keys.clock.now += O['DOUBLE_CLICK_MS']
    for timer in ui.due('setting_edit__edit_single'):
        ui.fire(timer=timer)
    assert field(top) == 1


def accent_window(ui):
    """A window holding the Custom accent editor, accent_editor pointing at it."""
    top = ui.window('accent_page')
    ui.fw.var('accent_editor', C.c_void_p).value = top.add(W(ui, 'view', 'editor')).p
    return top


def test_a_page_over_the_accent_editor_keeps_its_own_wheel_and_centre(fw, keys):
    ui = Ui(fw)
    accent_window(ui)
    slider_window(ui)  # over it
    assert keys(KEY_NEXT) == STOP and ui.clicks == [(b'img_add', EVT_CLICK)]
    centre(ui, keys)
    assert len(fw.calls('navigator_back')) == 1


def test_a_side_button_on_the_accent_editor_is_stocks_and_leaves_a_pending_centre(fw, keys):
    ui = Ui(fw)
    top = accent_window(ui)
    keys(KEY_CENTER)
    assert keys(KEY_FWD_BTN, 10) == 0 and len(fw.calls('stock_keyup_trampoline')) == 2  # the Centre's release and this one
    assert ui.due('setting_edit__edit_single') and field(top) == 0


@pytest.mark.parametrize('at, page, want', [(0, 1, 3), (2, 1, 3), (4, 0, 0), (3, 1, 3), (1, 0, 1)])
def test_a_swipe_between_pages_moves_to_that_pages_first_field(fw, keys, at, page, want):
    ui = Ui(fw)
    top = time_window(ui)
    top.ints[b'_edit_field'] = at
    top.find(b'slide_view').ints[b'value'] = page
    assert fw.fn('field_at', C.c_int, C.c_void_p)(top.p) == want


def test_the_sleep_timers_two_fields(fw, keys):
    ui = Ui(fw)
    top = time_window(ui, 'sleepshutdown_page', at=(0, 0, 0, 1, 30))
    top.find(b'time').add(W(ui, 'view', 'view_sleep'))
    keys(KEY_NEXT)
    assert index(top, 'tselector_hour') == 2
    centre(ui, keys)
    keys(KEY_PREV, 10)
    assert index(top, 'tselector_min') == 29
    centre(ui, keys)
    assert ui.clicks == [(b'btn_enter', EVT_CLICK)]


def test_return_cancels_a_pending_centre_on_the_sleep_timers_minutes(fw, keys):
    ui = Ui(fw)
    top = time_window(ui, 'sleepshutdown_page')
    top.find(b'time').add(W(ui, 'view', 'view_sleep'))
    top.ints[b'_edit_field'] = 1
    keys(KEY_CENTER)
    assert ui.due('setting_edit__edit_single')
    keys(KEY_RETURN, 10)
    assert not ui.due('setting_edit__edit_single') and not ui.clicks


def test_a_side_button_onto_the_sleep_timers_minutes_drops_a_pending_centre(fw, keys):
    ui = Ui(fw)
    top = time_window(ui, 'sleepshutdown_page')
    top.find(b'time').add(W(ui, 'view', 'view_sleep'))
    keys(KEY_CENTER)
    keys(KEY_FWD_BTN, 10)
    assert field(top) == 1
    keys.clock.now += O['DOUBLE_CLICK_MS']
    for timer in ui.due('setting_edit__edit_single'):
        ui.fire(timer=timer)
    keys(KEY_FWD_BTN, 10)
    assert field(top) == 1 and ui.clicks == []
    centre(ui, keys)
    assert ui.clicks == [(b'btn_enter', EVT_CLICK)]


def edit_paint(fw, w, canvas):
    fw.fn('navigation__edit_paint', None, C.c_void_p, C.c_void_p)(w.p if w else None, canvas.p)


def test_the_edited_field_is_framed(fw, keys):
    ui = Ui(fw)
    top = time_window(ui)
    top.ints[b'_edit_field'] = 2
    canvas = Canvas(fw)
    edit_paint(fw, top.find(b'tselector_month'), canvas)
    assert canvas.drawn == []
    edit_paint(fw, top.find(b'tselector_day'), canvas)
    assert canvas.drawn and canvas.stroke() == 0xff654321  # framed, the stroke given back


def test_ok_when_next_is_a_selected_row_with_its_label(fw, keys):
    ui = Ui(fw)
    top = time_window(ui)
    top.ints[b'_edit_field'] = 5
    canvas = Canvas(fw)
    edit_paint(fw, top.find(b'btn_enter'), canvas)
    assert [t for t, _ in canvas.texts] == ['OK'] and canvas.fill() == 0xff123456 and 'canvas_fill_rounded_rect' in canvas.drawn


@pytest.mark.parametrize('size', [(4, 40), (40, 4)])
def test_a_field_too_small_to_frame_is_left(fw, keys, size):
    ui = Ui(fw)
    top = time_window(ui)
    w = top.find(b'tselector_year')
    struct.pack_into('<ii', w.block, O['W_W'], *size)
    canvas = Canvas(fw)
    edit_paint(fw, w, canvas)
    assert canvas.drawn == []


def test_no_lcd_no_frame(fw, keys):
    ui = Ui(fw)
    top = time_window(ui)
    canvas = Canvas(fw, lcd=False)
    edit_paint(fw, top.find(b'tselector_year'), canvas)
    assert canvas.drawn == []


# Classic's Set Date and Set Time.
@pytest.fixture
def classic(fw):
    Config(fw, THEME=b'1')  # IPOD THEME 1, Classic (assets/themes/classic-light)


def open_time(fw, ui, twelve=True, at=(4, 2, 4, 21, 5)):
    fw.var('g_time24h_flag', C.c_ubyte).value = not twelve
    top = time_window(ui, at=at)
    nav = top.add(W(ui, 'view', 'view_navbar'))
    title = nav.add(W(ui, 'label', 'title'))
    fw.fn('time_open', None, C.c_void_p)(top.p)
    fw.fn('ringnav_manualtime', C.c_int, C.c_void_p, C.c_void_p)(top.p, None)
    assert fw.fn('time_form', C.c_int, C.c_void_p)(top.p) == 1
    return top, title


def test_after_a_swipe_to_the_time_the_wheel_turns_the_hour_and_no_hidden_month(fw, keys, classic):
    """A 12-hour clock's page has six fields, its AM or PM the last."""
    top, _ = open_time(fw, Ui(fw))
    top.ints[b'_edit_field'] = 1  # the month
    top.find(b'slide_view').ints[b'value'] = 1  # swiped to the time
    keys(KEY_NEXT)
    assert (index(top, 'tselector_hour'), index(top, 'tselector_month')) == (22, 2)


DATE = {b'tselector_year': 2022, b'tselector_month': 1, b'tselector_day': 1}  # what each stock selector's option 0 means


def held(top):
    """The date the selectors hold: its month and its day and year."""
    year, month, day = (top.find(n).int(SELECTOR_INDEX) + first for n, first in DATE.items())
    return month, sorted([day, year])


def named(title):
    """The date a title names: its month, by name, and its numbers."""
    text = title.utf8.decode()
    months = [m for m in range(1, 13) if calendar.month_abbr[m] in text]
    assert len(months) == 1, text
    return months[0], sorted(int(n) for n in re.findall(r'\d+', text))


def test_classic_titles_the_page_with_the_date_its_selectors_hold(fw, keys, classic):
    ui = Ui(fw)
    top, title = open_time(fw, ui)
    month, numbers = named(title)
    assert (month, numbers) == held(top)
    top.ints[b'_edit_field'] = 1
    keys(KEY_NEXT)
    assert named(title) == held(top) == (month + 1, numbers)  # the month turned on, the day and year kept


def test_classic_lays_its_selectors_over_its_painted_cells(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui)
    names = ['tselector_year', 'tselector_month', 'tselector_day', 'tselector_hour', 'tselector_min']
    boxes = [top.find(n.encode()).box() for n in names]
    assert all(top.find(n.encode()).opacity == 0 for n in names)  # still the truth, under the paint
    assert len({b[1] for b in boxes}) == 1 and boxes[0][2] > boxes[1][2] == boxes[2][2]  # one row; the year wider
    assert boxes[0][0] < boxes[1][0] < boxes[2][0] and boxes[3][0] < boxes[4][0]
    assert not top.find(b'img_dot').visible and not top.find(b'slide_indicator').visible
    assert top.find(b'btn_enter').opacity == 0  # painted too: its box is the touch


def test_classic_twelve_hour_has_an_am_pm_cell_that_crosses_noon(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, at=(4, 2, 4, 9, 5))
    ampm = [w for w in top.find(b'time').children if w.kind == b'image']
    assert len(ampm) == 1
    ui.emit(ampm[0], EVT_CLICK)
    assert index(top, 'tselector_hour') == 21 and field(top) == 5
    ui.emit(ampm[0], EVT_CLICK)
    assert index(top, 'tselector_hour') == 9


@pytest.mark.parametrize('hour, other', [(12, 0), (0, 12), (23, 11)])
def test_am_pm_moves_half_a_day_at_noon_and_midnight_too_and_stays_there(fw, keys, classic, hour, other):
    """The selector tells the window of the change AM/PM made (EVT_VALUE_CHANGED), which must not be taken for a drag."""
    ui = Ui(fw)
    top, _ = open_time(fw, ui, at=(4, 2, 4, hour, 5))
    ampm, = [w for w in top.find(b'time').children if w.kind == b'image']
    for want in other, hour:
        ui.emit(ampm, EVT_CLICK)
        ui.emit(top.find(b'tselector_hour'), EVT_VALUE_CHANGED)
        assert index(top, 'tselector_hour') == want


def test_classic_twenty_four_hour_has_no_am_pm(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, twelve=False)
    assert not [w for w in top.find(b'time').children if w.kind == b'image']
    assert fw.fn('fields', C.c_int, C.c_void_p)(top.p) == 5


@pytest.mark.parametrize('start, key, want', [(23, KEY_NEXT, 12), (12, KEY_PREV, 23), (11, KEY_NEXT, 0), (0, KEY_PREV, 11), (15, KEY_NEXT, 16)])
def test_classic_twelve_hour_wheel_keeps_the_hours_half(fw, keys, classic, start, key, want):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, at=(4, 2, 4, start, 5))
    top.ints[b'_edit_field'] = 3
    top.find(b'slide_view').ints[b'value'] = 1
    keys(key)
    assert index(top, 'tselector_hour') == want


def test_classic_twenty_four_hour_wheel_runs_the_whole_day(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, twelve=False, at=(4, 2, 4, 11, 5))
    top.ints[b'_edit_field'] = 3
    top.find(b'slide_view').ints[b'value'] = 1
    keys(KEY_NEXT)
    assert index(top, 'tselector_hour') == 12


def test_classic_wheel_stops_at_a_fields_ends(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, at=(0, 11, 4, 9, 5))
    top.ints[b'_edit_field'] = 1
    keys(KEY_NEXT)
    assert index(top, 'tselector_month') == 11 and not fw.calls('text_selector_set_selected_index')
    top.ints[b'_edit_field'] = 0
    keys(KEY_PREV, 10)
    assert index(top, 'tselector_year') == 0


@pytest.mark.parametrize('twelve, last', [(True, 5), (False, 4)])
def test_classic_centre_saves_after_the_last_field(fw, keys, classic, twelve, last):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, twelve=twelve)
    seen = []
    for _ in range(last):
        centre(ui, keys)
        seen.append(field(top))
    assert seen == list(range(1, last + 1)) and ui.clicks == []
    centre(ui, keys)
    assert ui.clicks == [(b'btn_enter', EVT_CLICK)]  # no OK stop: Save


def test_classic_side_buttons_stop_at_the_last_field(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui)
    for _ in range(8):
        keys(KEY_FWD_BTN, 10)
    assert field(top) == 5


def test_a_drag_takes_the_selection_to_its_field(fw, keys, classic):
    ui = Ui(fw)
    top, title = open_time(fw, ui)
    day = top.find(b'tselector_day')
    day.int(SELECTOR_INDEX, day.int(SELECTOR_INDEX) + 5)
    ui.emit(day, EVT_VALUE_CHANGED)
    assert field(top) == 2 and named(title) == held(top)  # the title follows the drag


def test_a_twelve_hour_drag_keeps_the_hours_half(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, at=(4, 2, 4, 21, 5))  # 9 PM
    hour = top.find(b'tselector_hour')
    hour.int(SELECTOR_INDEX, 8)  # the drag landed on 8, in the AM half
    ui.emit(hour, EVT_VALUE_CHANGED)
    assert index(top, 'tselector_hour') == 20 and field(top) == 3


@pytest.mark.parametrize('start, to', [(21, 14), (9, 2)])  # PM, AM
def test_a_twelve_hour_drag_inside_its_half_stays_where_it_landed(fw, keys, classic, start, to):
    ui = Ui(fw)
    fw.mock('stock_manualtime_trampoline', lambda *_: 0)
    top, _ = open_time(fw, ui, at=(4, 2, 4, start, 5))
    hour = top.find(b'tselector_hour')
    hour.int(SELECTOR_INDEX, to)
    ui.emit(hour, EVT_VALUE_CHANGED)
    assert index(top, 'tselector_hour') == to and field(top) == 3
    assert not fw.calls('text_selector_set_selected_index')  # a write during the selector's own drag would fight the finger


@pytest.mark.parametrize('name, to', [('tselector_day', 5), ('tselector_min', 40), ('tselector_month', 0)])
def test_a_drag_of_another_field_leaves_the_hour(fw, keys, classic, name, to):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, at=(4, 2, 4, 21, 5))  # 9 PM
    dragged = top.find(name.encode())
    dragged.int(SELECTOR_INDEX, to)
    ui.emit(dragged, EVT_VALUE_CHANGED)
    assert (index(top, name), index(top, 'tselector_hour')) == (to, 21)
    top.ints[b'_edit_field'] = 3
    ui.emit(top.find(b'slide_view'), EVT_VALUE_CHANGED)  # a swipe: the drag is not taken for a new one
    assert field(top) == 3


def test_the_wheel_on_the_minute_leaves_the_hour_in_its_half(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, at=(4, 2, 4, 21, 5))  # 9 PM
    top.ints[b'_edit_field'] = 4
    top.find(b'slide_view').ints[b'value'] = 1
    keys(KEY_NEXT)
    ui.emit(top.find(b'tselector_min'), EVT_VALUE_CHANGED)  # the selector tells the window of the wheel's change too
    assert (index(top, 'tselector_min'), index(top, 'tselector_hour')) == (6, 21)


def test_a_swipe_alone_changes_no_field(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui)
    top.ints[b'_edit_field'] = 1
    ui.emit(top.find(b'slide_view'), EVT_VALUE_CHANGED)
    assert field(top) == 1


def test_minimal_leaves_stocks_set_date_and_time_page_alone(fw):
    Config(fw, THEME=b'0')
    ui = Ui(fw)
    fw.mock('stock_manualtime_trampoline', lambda *_: 7)
    top = time_window(ui)
    title = top.add(W(ui, 'view', 'view_navbar')).add(W(ui, 'label', 'title'))
    assert fw.fn('ringnav_manualtime', C.c_int, C.c_void_p, C.c_void_p)(top.p, None) == 7  # what stock's init returned
    assert ui.handlers == [] and title.utf8 is None  # no selector followed, no date for a title


def test_the_page_closing_forgets_it(fw, keys, classic, st):
    ui = Ui(fw)
    top, _ = open_time(fw, ui)
    assert st('slider_win', C.c_void_p).value == top.p
    ui.emit(top, EVT_DESTROY)
    assert not st('slider_win', C.c_void_p).value


def time_paint(fw, top, canvas):
    fw.fn('time_paint', None, C.c_void_p, C.c_void_p)(top.p, canvas.p)


def in_box(canvas, w):
    """The text painted in w's box: a selector's cell (time_open put it there), or AM/PM's image."""
    return [t for t, r in canvas.texts if r == w.box()]


@pytest.mark.parametrize('edited', range(len(DATE)))
def test_classic_paints_the_date_page(fw, keys, classic, edited):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, at=(4, 2, 4, 21, 5))
    top.ints[b'_edit_field'] = edited
    canvas = Canvas(fw)
    time_paint(fw, top, canvas)
    cells = [top.find(n) for n in DATE]
    assert [[int(t) for t in in_box(canvas, w)] for w in cells] == [[w.int(SELECTOR_INDEX) + first] for w, first in zip(cells, DATE.values())]
    assert calendar.month_abbr[held(top)[0]] in [t for t, _ in canvas.texts]  # the tile's month
    lit = [(art, x) for art, x, _ in canvas.placed if art and '_lit_' in art]
    assert len(lit) == 1
    art, x = lit[0]
    assert min(cells, key=lambda w: abs(w.box()[0] - x)) is cells[edited]  # over the edited field
    assert art.endswith('_%d' % cells[edited].box()[2])  # its art cut to the field's width
    assert canvas.fill() == 0xff123456


@pytest.mark.parametrize('twelve, hour, shown', [(True, 21, ['9', '05', 'PM']), (True, 0, ['12', '05', 'AM']), (True, 12, ['12', '05', 'PM']),
                                                 (False, 21, ['21', '05'])])
def test_classic_paints_the_time_page(fw, keys, classic, twelve, hour, shown):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, twelve=twelve, at=(4, 2, 4, hour, 5))
    top.find(b'slide_view').ints[b'value'] = 1
    top.ints[b'_edit_field'] = 3
    canvas = Canvas(fw)
    time_paint(fw, top, canvas)
    boxes = [top.find(b'tselector_hour'), top.find(b'tselector_min')] + [w for w in top.find(b'time').children if w.kind == b'image']
    assert [t for w in boxes for t in in_box(canvas, w)] == shown
    ok = top.find(b'btn_enter')
    assert in_box(canvas, ok) == [ok.utf8.decode()]  # the hidden button's label, painted in its box
    assert ':' in [t for t, _ in canvas.texts] and len([a for a in canvas.art if '_lit_' in a]) == 1


def test_classic_paints_nothing_without_an_lcd(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui)
    canvas = Canvas(fw, lcd=False)
    time_paint(fw, top, canvas)
    assert canvas.texts == [] and canvas.art == []


def test_classic_frames_no_field_itself(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui)
    canvas = Canvas(fw)
    edit_paint(fw, top.find(b'tselector_year'), canvas)
    assert canvas.drawn == []  # its cells are painted lit instead
