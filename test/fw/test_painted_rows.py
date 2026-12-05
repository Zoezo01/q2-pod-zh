"""navigation.c's painted_rows: a list's painters walk its rows once a paint, and no row list lives past the paint
it was walked for."""
import ctypes as C

import pytest

from conftest import Deques, O
from test_nav_painters import CLASSIC, MINIMAL, MODERN, Canvas, Confirm, Ui, classic, library, theme

SIG = (C.c_int, C.c_void_p, C.c_void_p)


def begin(fw, w, canvas):
    """Stock's widget_paint up to a widget's own border: its background, then its children whole."""
    fw.fn('ringnav_paint_bg', *SIG)(w.addr, canvas.addr)
    for c in list(w.children):
        if c.visible:
            begin(fw, c, canvas)
            end(fw, c, canvas)


def end(fw, w, canvas):
    fw.fn('ringnav_paint', *SIG)(w.addr, canvas.addr)


def frame(fw, *lists):
    canvas = Canvas(fw)
    canvas.art['list_into'] = canvas.art['classic_light_chevron'] = (12, 16)
    for w in lists:
        begin(fw, w, canvas)
        end(fw, w, canvas)
    return canvas


def marks(canvas):
    """The heights of the chevrons drawn, one a row of a Minimal drill list."""
    return [y for _, _, y in canvas.icons]


def middles(view, rows):
    top = view.int_at(O['SCROLL_Y']).value
    return [r.parent.box[1] - top + r.box[1] + r.box[3] // 2 for r in rows]


@pytest.fixture
def walks(fw):
    """walks(list, paint): how often a paint walked the list's rows. Each walk asks the first row once whether it is
    enabled, and nothing else in a paint asks a row that."""
    def count(w, paint):
        seen: list = []
        fw.mock('widget_get_prop_bool', lambda at, name, default, *_: (seen.append(at), default)[1])
        paint()
        return seen.count(w.children[0].addr)
    return count


def drill(fw, rows=4):
    theme(fw, MINIMAL)
    ui = Ui(fw)
    fw.mock('timer_add', lambda *_: 1)
    return ui, *library(fw, ui, rows, name='playlist_page')


def table(fw, st, page='allmusic_page', cells=1):
    """A virtual table of four rows taller than the pitch, the first selected; cells tap targets a row."""
    ui = classic(fw, st)
    fw.mock('timer_add', lambda *_: 1)
    client = ui.add('table_client', ui.window(page), (0, 26, 375, 294))
    h = 160 if cells > 1 else 68
    client.int_at(O['ROW_HEIGHT']).value, client.int_at(O['TABLE_ROWS']).value = h, 4
    for i in range(4):
        row = ui.add('table_row', client, (0, i * h, 375, h))
        row.int_at(O['ROW_INDEX']).value = i
        for j in range(cells):
            cell = ui.add('button', row, (j * 115, 0, 110 if cells > 1 else 375, h)).clickable()
            ui.set_text(ui.add('label', cell, (0, 0, 100, 20)), f'Song {i}')
    return client


def spin(st, w):
    st('letter_timer').value, st('wheel_run').value = 1, 100000
    st('wheel_surface', C.c_void_p).value = w.addr


@pytest.mark.parametrize('kind', ['menu', 'plain', 'drill', 'table', 'grid', 'prompt'])
@pytest.mark.parametrize('spun', [0, 1])  # the fast-scroll letter's square shows
def test_a_paint_walks_a_lists_rows_once(fw, st, walks, kind, spun):
    if kind == 'menu':
        classic(fw, st)
        fw.mock('timer_add', lambda *_: 1)
        w, _ = library(fw, Ui(fw))
    elif kind == 'plain':  # no chevrons, no separators
        theme(fw, MINIMAL)
        fw.mock('timer_add', lambda *_: 1)
        w, _ = library(fw, Ui(fw))
    elif kind == 'drill':
        _, w, _ = drill(fw)
    elif kind == 'prompt':
        w = Confirm(fw, classic(fw, st)).win
        fw.mock('timer_add', lambda *_: 1)
    else:
        if kind == 'grid':
            fw.var('fw_ctx_album_modetype', C.c_int).value = 1
            fw.var('fw_ctx_p_deque_showlist', C.c_void_p).value = Deques(fw).new([1] * 12)
        w = table(fw, st, 'album_page' if kind == 'grid' else 'allmusic_page', 3 if kind == 'grid' else 1)
    frame(fw, w)  # a first paint may settle the selection, with a walk of its own
    if spun:
        spin(st, w)
    n = walks(w, lambda: frame(fw, w))
    print(f'{kind}, letter {"on" if spun else "off"}: {n} walk(s) a paint')
    assert n == 1


def test_every_paint_walks_again(fw, walks):
    _, view, _ = drill(fw)
    assert walks(view, lambda: [frame(fw, view) for _ in range(3)]) == 3


@pytest.mark.parametrize('change', ['add', 'remove', 'hide', 'disable', 'scroll', 'move'])
def test_a_row_changed_between_two_paints_is_painted_as_it_is(fw, change):
    ui, view, rows = drill(fw)
    off: set = set()
    fw.mock('widget_get_prop_bool', lambda at, name, default, *_: 0 if at in off else default)
    assert marks(frame(fw, view)) == middles(view, rows)
    if change == 'add':
        item = ui.add('list_item', view, (0, 192, 375, 48))
        rows.append(ui.add('button', item, (20, 0, 335, 48)).clickable())
    elif change == 'remove':
        ui.destroy(rows.pop(1).parent.addr)
    elif change == 'hide':
        rows.pop(1).parent.visible = 0
    elif change == 'disable':
        off.add(rows.pop(1).addr)
    elif change == 'scroll':
        view.int_at(O['SCROLL_Y']).value = 20
    else:
        rows[1].parent.move(0, 250, 375, 48)
    assert marks(frame(fw, view)) == middles(view, rows)


def test_a_paint_cut_short_keeps_nothing_for_the_next(fw):
    """A background whose border never came: the next paint, or the next frame's border alone, walks again."""
    ui, view, rows = drill(fw)
    begin(fw, view, Canvas(fw))
    ui.destroy(rows.pop(0).parent.addr)
    assert marks(frame(fw, view)) == middles(view, rows)
    begin(fw, view, Canvas(fw))
    ui.destroy(rows.pop(0).parent.addr)
    fw.fn('ringnav_wm_paint', C.c_int, C.c_void_p)(None)
    canvas = Canvas(fw)
    canvas.art['list_into'] = (12, 16)
    end(fw, view, canvas)
    assert marks(canvas) == middles(view, rows)


def test_a_load_for_another_list_between_the_two_hooks_drops_the_rows(fw, walks):
    """g_menu is shared: Home's, a picker's or any other load in between, and the border walks its own again."""
    ui, view, rows = drill(fw)
    other, _ = library(fw, ui, 2, name='playlist_page')
    ui.top = view.parent
    g_menu = fw.var('g_menu', C.c_char)
    load = fw.fn('load_rows', C.c_int, C.c_void_p, C.c_void_p)
    for between in (lambda: load(C.addressof(g_menu), other.addr), lambda: begin(fw, other, Canvas(fw))):
        begin(fw, view, Canvas(fw))
        between()
        canvas = Canvas(fw)
        canvas.art['list_into'] = (12, 16)
        end(fw, view, canvas)
        assert marks(canvas) == middles(view, rows)


def test_two_lists_on_one_screen_each_paint_their_own_rows(fw):
    ui, view, rows = drill(fw)
    second, more = library(fw, ui, 2, pitch=60, name='other')
    view.parent.children.append(second)  # beside it, in its window
    C.c_void_p.from_address(second.addr + O['W_PARENT']).value = view.parent.addr
    ui.top = view.parent
    assert marks(frame(fw, view, second, view)) == middles(view, rows) + middles(second, more) + middles(view, rows)


def test_a_list_painted_between_another_s_hooks_paints_its_own_rows(fw):
    """Its border hook alone, while the outer list's rows are kept: they are the outer's, not any list's."""
    ui, view, rows = drill(fw)
    other, more = library(fw, ui, 2, pitch=60, name='playlist_page')
    ui.top = view.parent
    frame(fw, view)
    begin(fw, view, Canvas(fw))
    assert fw.var('navigation__painted_rows', C.c_void_p).value == view.addr
    canvas = Canvas(fw)
    canvas.art['list_into'] = (12, 16)
    end(fw, other, canvas)
    assert marks(canvas) == middles(other, more)
    end(fw, view, canvas)
    assert marks(canvas) == middles(other, more) + middles(view, rows)


def test_a_theme_changed_between_two_paints_is_painted_as_it_is(fw, walks):
    _, view, rows = drill(fw)
    for which in (MINIMAL, MODERN, CLASSIC, MINIMAL):
        theme(fw, which)
        assert walks(view, lambda: frame(fw, view)) == 1
    assert marks(frame(fw, view)) == middles(view, rows)


@pytest.mark.parametrize('whole', [1, 0])  # its last paint ended, or was cut short
def test_a_freed_lists_address_taken_by_another_paints_the_new_ones_rows(fw, whole):
    ui, view, _ = drill(fw)
    frame(fw, view) if whole else begin(fw, view, Canvas(fw))
    for c in list(view.children):  # the same address: another list's rows
        ui.destroy(c.addr)
    rows = []
    for i in range(2):
        item = ui.add('list_item', view, (0, 70 * i, 375, 70))
        rows.append(ui.add('button', item, (20, 0, 335, 70)).clickable())
    assert marks(frame(fw, view)) == middles(view, rows)


def test_the_border_hook_ends_the_rows_life(fw):
    ui, view, rows = drill(fw)
    frame(fw, view)
    ui.destroy(rows.pop(0).parent.addr)
    canvas = Canvas(fw)
    canvas.art['list_into'] = (12, 16)
    end(fw, view, canvas)
    assert marks(canvas) == middles(view, rows)


def test_a_list_that_is_not_the_wheels_starts_its_paint_with_no_rows(fw):
    """Under another page the selection's painter loads nothing, so the chevrons' walk is the paint's first."""
    ui, view, rows = drill(fw)
    begin(fw, view, Canvas(fw))  # cut short
    ui.window('other_page')
    ui.destroy(rows.pop(0).parent.addr)
    assert marks(frame(fw, view)) == middles(view, rows)
