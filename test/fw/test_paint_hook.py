"""The painters only ringnav_paint calls, driven through it as stock's border paint is: each one's own tests call it by
name, so they pass even when nothing on the Q2 draws it."""
import ctypes as C

import pytest

import test_nav_lists
from conftest import Config, O, mcl, st  # noqa: F401
from test_battery import Canvas as Graph, Page as BatteryPage, Q2
from test_custom_accent import back, editor
from test_games import Canvas as Shapes, words
from test_misc import Lcd, canvas as screen
from test_nav_library_pages import Heart, listen_key, song, ui as library_ui  # noqa: F401
from test_nav_lists import ui  # noqa: F401
from test_nav_loop import KEY_NEXT, STOP, keys, stock_bytes, typing  # noqa: F401
from test_nav_paint import Canvas
from test_netupdate import ST_UPDATE, Strip


def paint(fw, w, canvas):
    fw.fn('ringnav_paint', C.c_int, C.c_void_p, C.c_void_p)(w, canvas)


@pytest.mark.parametrize('setting', (0, 1))
def test_night_shift_on_warms_the_screen_from_the_first_paint_after_a_start(fw, setting):
    Config(fw, NIGHTSHIFT=setting)
    lcd = Lcd()
    lcd.end_frame = stock = 0x123456
    fw.fn('ringnav_bootmode', C.c_int, C.c_int, C.c_int)(0, 0)
    paint(fw, None, screen(lcd))
    assert lcd.end_frame == (C.cast(fw.lib.nightshift__night_end, C.c_void_p).value if setting else stock)


def test_the_app_store_s_rows_say_their_state_and_its_strip_its_tabs(fw):
    s = Strip(fw, '0')
    row, plain = s.widget(64), s.widget(64)
    fw.fn('store_state', None, C.c_void_p, C.c_int)(row, ST_UPDATE)
    fw.fn('store_tabs_set', None, C.c_void_p, C.c_int, C.POINTER(C.c_int))(s.w, 0, (C.c_int * 2)(0, 0))

    def drawn(w):
        canvas = Shapes(fw)
        paint(fw, w, canvas.p)
        return [text.upper() for text, _, _ in words(canvas.ops)]
    assert drawn(row) == ['UPDATE'] and drawn(s.w) == ['APPS', 'GAMES'] and drawn(plain) == []


@pytest.mark.parametrize('theme, light, art, tip', [(0, 0, 'play_fav', 39), (2, 0, 'flat_np_heart_on_d', 42), (2, 1, 'flat_np_heart_on_l', 42)])
def test_a_rating_of_1_to_4_hearts_fills_the_heart_that_far_from_its_tip(fw, library_ui, song, mcl, theme, light, art, tip):  # noqa: F811
    Config(fw, THEME=theme, LIGHT=light)
    fw.mock('stock_paint_trampoline', lambda *_: 0)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    heart = Heart(fw, library_ui, song, mcl)
    fill, = [w for w in library_ui.kids[heart.win] if library_ui.kind[w] == 'image_create' and w != heart.heart]
    keep = fw.fn('rate_keep', C.c_int, C.c_int, C.c_uint, C.c_int)
    drawn = {}
    for hearts in range(5):
        keep(0, listen_key(b'/m/now.flac'), hearts)
        library_ui.fire('rate_tick')
        canvas = Canvas(fw)
        paint(fw, fill, canvas.p)
        drawn[hearts] = canvas.arts
    assert drawn[0] == []  # stock's empty heart alone
    boxes = [box for hearts in (1, 2, 3, 4) for image, box in drawn[hearts] if image == art]
    assert len(boxes) == 4 and {y + h for _, y, _, h in boxes} == {tip}  # each from the heart's tip
    assert 0 < boxes[0][3] < boxes[1][3] < boxes[2][3] < boxes[3][3] < 21  # up to under its whole height


def test_battery_history_s_graph_is_drawn_on_its_own_widget(fw, st):  # noqa: F811
    q2 = Q2(fw)
    q2.poll(90)
    q2.poll(60, minutes=60)
    page = BatteryPage(fw)
    page.open()
    C.c_int.from_address(page.graph + O['W_H']).value = 220
    canvas = Graph(fw)
    paint(fw, page.graph, canvas.p)
    assert {text[0] for text in canvas.texts} == {'100%', '50%', '0%'} and len([r for r in canvas.rects if r[4] == 2]) == 2


def test_wheel_typing_marks_the_key_centre_will_type(fw, keys):  # noqa: F811
    _, kb, _ = typing(fw)

    def marked():
        out = []
        for name in (b'.', b'abc', b'def'):
            canvas = Canvas(fw)
            paint(fw, kb.find(name).p, canvas.p)
            out += [name] * bool(canvas.fills or canvas.rounded)
        return out
    assert marked() == [b'.']
    assert keys(KEY_NEXT) == STOP and marked() == [b'abc']


def test_songs_a_rescan_put_above_the_row_are_counted_on_the_list(fw, ui, song):  # noqa: F811
    records = [song(b'/mnt/mmc/%d.flac' % i) for i in range(30)]
    test_nav_lists.show_songs(fw, records)
    table = test_nav_lists.chosen(fw, ui, test_nav_lists.Table(fw, ui, len(records)), 12)
    test_nav_lists.show_songs(fw, [song(b'/mnt/mmc/new%d.flac' % i) for i in range(3)] + records)
    table.n, table.names = 33, test_nav_lists.titles(33)
    table.client.int(O['TABLE_ROWS'], 33)
    table.bind(0)
    test_nav_lists.paint(fw, table)
    canvas = test_nav_lists.Canvas(fw)
    paint(fw, table.view.at, canvas.at)
    assert '3 new above' in [text for text, _, _ in canvas.boxes]


def test_the_custom_accent_editor_is_drawn_while_it_is_open(fw):
    ui_, page, _ = editor(fw)
    view = page.view().addr

    def drawn():
        canvas = Canvas(fw)
        paint(fw, view, canvas.p)
        return [text for text, *_ in canvas.texts]
    texts = drawn()
    assert texts[:3] == ['Hue', 'Strength', 'Hex'] and 'Apply' in texts
    back(ui_, page)
    assert drawn() == []
