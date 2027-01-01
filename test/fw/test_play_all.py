"""Play All is a stock button above a song list. Only the wheel treats it as a stop."""
import ctypes as C
import struct

import pytest

from conftest import O, key_event
from test_card_theme import INDEX, parse, theme_file
from test_discs import ALBUM, classinfo
from test_nav_lists import (EVT_CLICK, KEY_CENTER, KEY_NEXT, KEY_PREV, ROW_H, SEL, SLOW, Canvas, Clicks, Page,
                            Table, chosen, key, paint, theme, titles, ui)  # noqa: F401 a fixture, by name
from test_nav_painters import CLASSIC, MINIMAL, MODERN, style_ink


def songs(fw, ui, album, n, y=0, h=ROW_H):
    """V1.39 builds the label, Play All and (Songs only) Sort in that order."""
    if album:
        classinfo(fw, ALBUM)
        page = Page(ui, titles(n), name='albuminfo_page')
    else:
        fw.var('fw_ctx_g_class_type', C.c_int).value = 0xf001
        page = Table(fw, ui, n)
    view = ui.widget('view', page.win, (0, y, 375, h), name='view_navbar_allplay')
    label = (70, 0, 130, h) if h == 50 else (30 if y == 94 else 20, 0, 280, h)
    ui.widget('hscroll_label', view, label, text='Play All')
    play = ui.widget('image', view, (16, 0, 50, h) if h == 50 else (0, 0, 300, h), click=True)
    struct.pack_into('<Q', play.item, 12, 0x4a99cc if album else 0x4ac214)
    if not album:
        sort = ui.widget('image', view, (306, 0, 50, h) if h == 50 else (301, 0, 48, h), click=True)
        struct.pack_into('<Q', sort.item, 12, 0x4aa94c)
    return page, view, play


def lit(fw, view):
    canvas = Canvas(fw)
    fw.fn('navigation__paint_selection', None, C.c_void_p, C.c_void_p)(view.at, canvas.at)
    return canvas.fills, canvas.rounds


def turn(fw, ui, direction, gap=SLOW):
    key(fw, ui, direction, ui.now + gap)


@pytest.mark.parametrize('album', [True, False])
def test_centre_starts_on_the_remembered_song_and_play_all_clicks_its_own_image(fw, ui, album):
    page, view, play = songs(fw, ui, album, 20)
    clicks = Clicks(fw)
    paint(fw, page)
    assert page.selected == 0
    turn(fw, ui, KEY_CENTER)
    ui.fire(ui.due('confirm_center')[0])
    first = page.rows[0] if album else page.holder(0)
    assert clicks.seen == [(first.at, EVT_CLICK)]
    ui.invalidated.clear()
    turn(fw, ui, KEY_PREV)
    assert page.selected == 0 and not ui.due('fx_expire')
    assert view.at in ui.invalidated or page.win.at in ui.invalidated
    turn(fw, ui, KEY_CENTER)
    (timer,) = ui.due('confirm_center')
    assert ui.timers[timer][2] == O['DOUBLE_CLICK_MS'] and len(clicks.seen) == 1
    paint(fw, page)
    ui.fire(timer)
    assert clicks.seen == [(first.at, EVT_CLICK), (play.at, EVT_CLICK)]
    assert not ui.due('confirm_center')
    turn(fw, ui, KEY_NEXT)
    assert page.selected == 0
    turn(fw, ui, KEY_NEXT)
    assert page.selected == 1
    again, bar, _ = songs(fw, ui, album, 20)
    paint(fw, again)
    assert again.selected == 1 and not any(lit(fw, bar))
    turn(fw, ui, KEY_CENTER)
    ui.fire(ui.due('confirm_center')[0])
    assert clicks.seen[-1] == ((again.rows[1] if album else again.holder(1)).at, EVT_CLICK)


@pytest.mark.parametrize('cls, all_albums, enabled', [(0xff11, 0, True), (0xff12, 0, True),
                                                     (0xff14, 0, True), (0xff11, 1, False), (0xff13, 0, False)])
def test_only_one_album_gets_the_extra_stop_on_the_album_page(fw, ui, cls, all_albums, enabled):
    page, view, _ = songs(fw, ui, True, 3)
    classinfo(fw, cls, all_albums)
    paint(fw, page)
    turn(fw, ui, KEY_PREV)
    assert any(lit(fw, view)) == enabled


@pytest.mark.parametrize('album, n', [(True, 1), (True, 3), (False, 1), (False, 600)])
def test_both_ends_bump_until_a_pause_and_reversing_disarms_the_wrap(fw, ui, album, n):
    page, view, _ = songs(fw, ui, album, n)
    paint(fw, page)
    turn(fw, ui, KEY_PREV)
    pause = O['EDGE_PAUSE_MS']
    for direction in (KEY_PREV, KEY_NEXT):
        turn(fw, ui, direction)
        (bump,) = ui.due('fx_expire')
        ui.invalidated.clear()
        ui.fire(bump)
        assert (view if direction == KEY_PREV else page.view).at in ui.invalidated or page.win.at in ui.invalidated
        turn(fw, ui, direction, pause - 1)
        assert any(lit(fw, view)) == (direction == KEY_PREV)
        turn(fw, ui, direction, pause)
        assert any(lit(fw, view)) == (direction == KEY_NEXT)
        assert page.selected == (0 if direction == KEY_NEXT else n - 1)
    turn(fw, ui, KEY_PREV)
    turn(fw, ui, KEY_NEXT)
    assert page.selected == 0 and not any(lit(fw, view))
    turn(fw, ui, KEY_PREV)
    turn(fw, ui, KEY_PREV, pause)
    assert any(lit(fw, view))


@pytest.mark.parametrize('hidden', [False, True])
def test_the_first_song_does_not_inherit_the_buttons_bump_or_wrap(fw, ui, hidden):
    page, view, _ = songs(fw, ui, False, 10)
    row = lit(fw, page.view)
    turn(fw, ui, KEY_PREV)
    turn(fw, ui, KEY_PREV)
    if hidden:
        view.visible = False
        turn(fw, ui, KEY_PREV, O['EDGE_PAUSE_MS'])
        assert page.selected == 0 and ui.due('fx_expire')
    else:
        turn(fw, ui, KEY_NEXT, 30)
        assert lit(fw, page.view) == row


def test_a_fast_spin_lands_on_play_all_then_steps_back_to_track_one(fw, ui):
    page, view, _ = songs(fw, ui, False, 700)
    chosen(fw, ui, page, 45)
    assert page.client.int(O['TABLE_TOP']) > 0
    for _ in range(30):
        turn(fw, ui, KEY_PREV, 90)
    assert any(lit(fw, view)) and page.selected == page.client.int(O['TABLE_TOP']) == 0
    turn(fw, ui, KEY_NEXT, 30)
    assert not any(lit(fw, view)) and page.selected == 0
    turn(fw, ui, KEY_NEXT, 30)
    assert page.selected == 1


def test_slowing_down_and_landing_at_the_bottom_keep_the_native_scroll_bar(fw, ui):
    page, view, _ = songs(fw, ui, False, 160)
    holder = ui.widget('table_view', page.win, page.view.box)
    page.win.children.remove(page.view)
    holder.children.append(page.view)
    page.view.parent = holder
    page.view.ptr(O['W_PARENT'], holder.at)
    bar = ui.widget('scroll_bar_m', holder, (370, 0, 5, 240))
    bar.int(O['BAR_VALUE'], 123)
    paint(fw, page)
    turn(fw, ui, KEY_PREV)
    assert [a[:2] for _, a in fw.calls('scroll_bar_scroll_to')] == [(bar.at, 123)]
    turn(fw, ui, KEY_NEXT)
    for _ in range(24):
        turn(fw, ui, KEY_NEXT, 40)
    row = page.selected
    assert row > 24
    turn(fw, ui, KEY_NEXT, 100)
    assert page.selected == row + 1
    for _ in range(40):
        turn(fw, ui, KEY_NEXT, 90)
    assert page.selected == 159 and not any(lit(fw, view))
    turn(fw, ui, KEY_NEXT, O['EDGE_PAUSE_MS'])
    assert any(lit(fw, view)) and page.client.int(O['TABLE_TOP']) == 0
    assert all(a[:2] == (bar.at, 123) for _, a in fw.calls('scroll_bar_scroll_to'))


@pytest.mark.parametrize('change', ['page', 'list', 'control', 'removed', 'hidden', 'disabled', 'handler',
                                    'title', 'count', 'scope', 'finger', 'wheel', 'double', 'held', 'return'])
def test_a_stale_or_interrupted_centre_never_clicks_play_all_or_the_first_song(fw, ui, change):
    page, view, play = songs(fw, ui, False, 30)
    paint(fw, page)
    turn(fw, ui, KEY_PREV)
    clicks = Clicks(fw)
    turn(fw, ui, KEY_CENTER)
    (timer,) = ui.due('confirm_center')
    if change == 'page':
        songs(fw, ui, False, 30)
    elif change == 'list':
        page.win.children.remove(page.view)
        replacement = Table(fw, ui, 30)
        replacement.view.parent = page.win
        replacement.view.ptr(O['W_PARENT'], page.win.at)
        page.win.children.append(replacement.view)
        ui.top = page.win
    elif change == 'control':
        new = ui.widget('image', view, play.box, click=True)
        struct.pack_into('<Q', new.item, 12, 0x4ac214)
        view.children[:] = [view.children[0], new]
    elif change == 'removed':
        view.children.remove(play)  # Sort is now in its place
    elif change == 'hidden':
        view.visible = False
    elif change == 'disabled':
        play.props[b'enable'] = 0
    elif change == 'handler':
        play.item[O['EMIT_PENDING_REMOVE']] = 1
    elif change == 'title':
        page.holder(0).children[0].text = 'Replaced'
    elif change == 'count':
        page.client.int(O['TABLE_ROWS'], 31)
    elif change == 'scope':
        classinfo(fw, 7)
    elif change == 'finger':
        ui.pressed = 1
        fw.fn('ringnav_touch', C.c_int, C.c_void_p, C.c_void_p)(None, key_event(0, O['EVT_POINTER_DOWN']))
        ui.pressed = 0
    elif change == 'wheel':
        turn(fw, ui, KEY_NEXT)
    elif change == 'double':
        turn(fw, ui, KEY_CENTER, O['DOUBLE_CLICK_MS'] - 1)
    elif change == 'return':
        turn(fw, ui, O['KEY_RETURN'])
    else:
        fw.var('g_power_longkey', C.c_ubyte).value = 1
    if timer in ui.timers:
        ui.fire(timer)
    assert not clicks.seen and not ui.due('confirm_center')


@pytest.mark.parametrize('change', ['return', 'page', 'list', 'button', 'count', 'scope', 'touch'])
def test_leaving_or_rebuilding_the_page_drops_focus_before_either_widget_paints(fw, ui, change):
    page, view, play = songs(fw, ui, False, 30)
    paint(fw, page)
    turn(fw, ui, KEY_PREV)
    assert any(lit(fw, view))
    if change == 'return':
        turn(fw, ui, O['KEY_RETURN'])
    elif change == 'page':
        ui.top = ui.widget('window', ui.wm, (0, 30, 375, 290), name='playing_page')
        canvas = Canvas(fw)
        fw.fn('ringnav_paint_bg', C.c_int, C.c_void_p, C.c_void_p)(ui.top.at, canvas.at)
        ui.top = page.win
    elif change == 'list':
        page.view.props.clear()  # fresh list reusing the same address
    elif change == 'button':
        play.props.clear()
    elif change == 'count':
        page.client.int(O['TABLE_ROWS'], 31)
    elif change == 'scope':
        classinfo(fw, 7)
    else:
        fw.fn('ringnav_touch', C.c_int, C.c_void_p, C.c_void_p)(None, key_event(0, O['EVT_POINTER_DOWN']))
        fw.fn('untouch', C.c_int, C.c_void_p)(None)
    assert not any(lit(fw, view)) and any(lit(fw, page.view))
    turn(fw, ui, KEY_PREV)
    assert any(lit(fw, view))


@pytest.mark.parametrize('change', ['bar', 'list', 'selection'])
def test_a_partial_rebuild_drops_play_all_and_its_bump_before_the_list_repaints(fw, ui, change):
    page, view, _ = songs(fw, ui, True, 3)
    paint(fw, page)
    turn(fw, ui, KEY_PREV)
    turn(fw, ui, KEY_PREV)
    assert ui.due('fx_expire') and any(lit(fw, view))
    if change == 'bar':
        page.win.children.remove(view)
        bar = ui.widget('view', page.win, view.box, name='view_navbar_allplay')
        bar.children, view.children = view.children, []
        for child in bar.children:
            child.parent = bar
            child.ptr(O['W_PARENT'], bar.at)
    elif change == 'list':
        page.win.children.remove(page.view)
    else:
        page.view.props[SEL] = 1
    assert not any(lit(fw, view)) and not ui.due('fx_expire')
    if change == 'list':
        page.win.children.append(page.view)
    clicks = Clicks(fw)
    turn(fw, ui, KEY_CENTER)
    ui.fire(ui.due('confirm_center')[0])
    assert clicks.seen == [(page.rows[1 if change == 'selection' else 0].at, EVT_CLICK)]


@pytest.mark.parametrize('change', ['button', 'count'])
def test_centre_after_a_rebuild_cannot_start_track_one_in_place_of_play_all(fw, ui, change):
    page, view, play = songs(fw, ui, True, 2)
    paint(fw, page)
    turn(fw, ui, KEY_PREV)
    if change == 'button':
        view.children.remove(play)
    else:
        page.view.children.pop()
    turn(fw, ui, KEY_CENTER)
    assert not ui.due('confirm_center') and any(lit(fw, page.view))
    if change == 'button':
        turn(fw, ui, KEY_NEXT)
        assert page.selected == 1


@pytest.mark.parametrize('fault', ['absent', 'empty', 'label only', 'no label', 'sort only', 'hidden bar',
                                   'hidden play', 'disabled bar', 'no click', 'other page', 'other class',
                                   'empty box', 'zero width', 'hidden label', 'detached', 'missing child'])
def test_only_a_live_play_all_changes_the_songs_ring(fw, ui, fault):
    page, view, play = songs(fw, ui, False, 5)
    if fault == 'absent':
        page.win.children.remove(view)
    elif fault == 'empty':
        view.children.clear()
    elif fault == 'label only':
        del view.children[1:]
    elif fault == 'no label':
        del view.children[0]
    elif fault == 'sort only':
        view.children.remove(play)
    elif fault == 'hidden bar':
        view.visible = False
    elif fault == 'hidden play':
        play.visible = False
    elif fault == 'disabled bar':
        view.props[b'enable'] = 0
    elif fault == 'no click':
        play.ptr(O['W_EMITTER'], 0)
    elif fault == 'empty box':
        view.int(O['W_H'], 0)
    elif fault == 'zero width':
        play.int(O['W_W'], 0)
    elif fault == 'hidden label':
        view.children[0].visible = False
    elif fault == 'detached':
        play.ptr(O['W_PARENT'], 0)
    elif fault == 'missing child':
        fw.mock('widget_get_child', lambda w, i, *_: 0 if w == view.at and i == 1 else ui.child(w, i))
    elif fault == 'other page':
        page.win.props[b'name'] = b'folder_page'
    else:
        fw.var('fw_ctx_g_class_type', C.c_int).value = 0xf009  # Recently Added
    paint(fw, page)
    turn(fw, ui, KEY_PREV)
    assert page.selected == 0 and ui.due('fx_expire')
    turn(fw, ui, KEY_PREV, O['EDGE_PAUSE_MS'])
    assert page.selected == 4
    clicks = Clicks(fw)
    turn(fw, ui, KEY_CENTER)
    ui.fire(ui.due('confirm_center')[0])
    assert clicks.seen == [(page.holder(4).at, EVT_CLICK)]


@pytest.mark.parametrize('album', [True, False])
def test_an_empty_page_has_no_play_all_stop(fw, ui, album):
    page, view, _ = songs(fw, ui, album, 0)
    paint(fw, page)
    for code in (KEY_PREV, KEY_NEXT, KEY_CENTER):
        turn(fw, ui, code)
    assert page.selected == -1 and not any(lit(fw, view)) and not ui.due('confirm_center')


@pytest.mark.parametrize('index, y, h', [(CLASSIC, 0, ROW_H), (INDEX['compact'], 94, 32),
                                         (MODERN, 0, ROW_H), (MINIMAL, 50, 50)])
@pytest.mark.parametrize('light', [0, 1])
def test_the_action_takes_the_songs_highlight_and_ink_without_moving_any_controls(fw, ui, st, index, y, h, light):
    theme(fw, index, LIGHT=light, ACCENT=4)
    if y == 94:
        fw.fn('theme', C.c_void_p)()
        assert parse(fw, theme_file(b'album header')) and fw.fn('card_theme_album_header', C.c_int)()
    page, view, play = songs(fw, ui, y == 94, 3, y, h)
    boxes = [w.box for w in (view, *view.children)]
    first = page.view.children[0].children[0]
    selected = lit(fw, page.view)
    st('paint_w', C.c_void_p).value = view.children[0].at
    plain = style_ink(fw)
    st('paint_w', C.c_void_p).value = first.at
    ink = style_ink(fw)
    assert any(selected) and not any(lit(fw, view))
    turn(fw, ui, KEY_PREV)
    action = lit(fw, view)
    assert any(action)
    if h == ROW_H:
        assert action == selected
    st('paint_w', C.c_void_p).value = view.children[0].at
    assert style_ink(fw) == ink
    for timer in ui.due('marq_moved'):
        ui.fire(timer)
    assert lit(fw, view) == action and not ui.due('marq_moved')
    assert not any(lit(fw, page.view))
    turn(fw, ui, KEY_CENTER)
    assert lit(fw, view) == action  # 中文版：物理中键按下没有按压反馈，各主题选中条都不变
    assert [w.box for w in (view, *view.children)] == boxes
    turn(fw, ui, KEY_NEXT)
    assert not any(lit(fw, view)) and style_ink(fw) == plain
    assert lit(fw, page.view) == selected
