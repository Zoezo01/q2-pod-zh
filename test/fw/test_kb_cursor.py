"""kb_cursor.c: the keyboard's space bar, held, slides the text box's cursor."""
import ctypes as C
import struct

import pytest

from conftest import O
from test_nav_painters import Ui

REPEAT, STOP = 8, 11
DOWN, MOVE, UP, ABORT, GONE = (O[n] for n in ('EVT_POINTER_DOWN', 'EVT_POINTER_MOVE_BEFORE', 'EVT_POINTER_UP_BEFORE',
                                             'EVT_POINTER_ABORT', 'EVT_DESTROY'))


class Keyboard:
    """A keyboard of two pages over a text box, and a finger on it. cursor: the box's; selected: what its
    next key would replace; faded: the keys' opacity; aborted: the presses cancelled, which type nothing."""
    def __init__(self, fw, text='Blue Train', cursor=10, kind='edit', *, attach=True):
        self.fw, self.ui, self.now = fw, Ui(fw), 5000
        ui = self.ui
        self.kb = ui.window('kb_default_t9', (0, 60, 375, 260), 'keyboard')
        panel = ui.add('pages', self.kb, (0, 0, 375, 260), 'panel')
        self.spaces = [ui.add('button', ui.add('view', ui.add('view', panel, (0, 0, 375, 260), page)), (203, 166, 120, 50), 'space')
                       for page in ('lower', 'upper')]
        self.box = ui.add(kind, ui.window('search_dialog', top=False), (12, 2, 351, 26), 'search_edit')
        ui.set_text(self.box, text)
        self.cursor, self.selected, self.faded, self.aborted, self.timers = cursor, (0, len(text)), 255, 0, {}
        self.lit = []
        im = self.im = C.create_string_buffer(0x40)
        C.c_void_p.from_address(C.addressof(im) + O['IM_WIDGET']).value = self.box.addr
        fw.mock('input_method', lambda *_: C.addressof(im))
        fw.mock('time_now_ms', lambda *_: self.now)
        fw.mock('timer_add', self.timer_add)
        fw.mock('timer_remove', lambda t, *_: self.timers.pop(t, None) and 0)
        fw.mock('edit_get_cursor', lambda *_: self.cursor)
        fw.mock('edit_set_cursor', lambda w, at, *_: setattr(self, 'cursor', at) or 0)
        fw.mock('edit_set_select', lambda w, a, b, *_: setattr(self, 'selected', (a, b)) or 0)
        fw.mock('text_edit_set_caret_visible', lambda model, on, *_: self.lit.append(on) or 0)
        fw.mock('widget_set_opacity', lambda w, v, *_: setattr(self, 'faded', v) if w == panel.addr else None)
        fw.mock('pointer_event_init', lambda out, what, *_: C.memmove(out, struct.pack('<i', what), 4) and out)
        fw.mock('widget_dispatch_event_to_target_recursive', self.dispatch)
        if attach:
            fw.fn('kb_cursor', None, C.c_void_p)(self.kb.addr)

    def timer_add(self, fn, ctx, ms, *_):
        self.timers[len(self.timers) + 7] = (fn, ms)
        return len(self.timers) + 6

    def dispatch(self, w, event, *_):
        assert w == self.kb.addr
        self.aborted += C.c_int.from_address(event).value == ABORT
        self.ui.fire(self.kb, ABORT, event)  # the window's own handlers hear it too
        return 0

    def event(self, node, kind, x=0):
        event = C.create_string_buffer(64)
        struct.pack_into('<i', event, O['EVENT_TYPE'], kind)
        struct.pack_into('<i', event, O['EVENT_X'], x)
        return self.ui.fire(node, kind, C.addressof(event))

    def wait(self, ms):
        end = self.now + ms
        while self.timers and self.now < end:
            (t, (fn, every)), = self.timers.items()
            self.now += every
            if C.CFUNCTYPE(C.c_int, C.c_void_p)(fn)(None) != REPEAT:
                self.timers.pop(t, None)
        self.now = end

    def down(self, x=260, page=0):
        assert self.event(self.spaces[page], DOWN, x) == [0]  # the key still sees its press

    def move(self, x):
        return self.event(self.kb, MOVE, x)

    def up(self, x=0):
        return self.event(self.kb, UP, x)


def pending(k, timer):
    C.c_int.from_address(k.kb.addr + O['KB_LETTER_TIMER']).value = timer


def test_a_held_space_slides_the_cursor_and_types_nothing(fw):
    k = Keyboard(fw)
    k.down()
    k.wait(500)
    assert k.faded < 128 and k.selected == (10, 10)  # what focus selected is let go, so a key won't replace it
    assert k.move(230) == [STOP] and k.cursor == 7
    assert k.move(250) == [STOP] and k.cursor == 9 and k.selected == (9, 9)
    assert k.lit and all(k.lit)  # the caret shows as it moves
    assert k.up(250) == [STOP] and k.aborted == 1  # no space
    assert k.faded == 255 and not k.timers
    assert k.move(100) == [0] and k.cursor == 9  # the finger's next touch is the keys' again


@pytest.mark.parametrize('page', [0, 1])
def test_a_short_press_is_stock_s_space(fw, page):
    k = Keyboard(fw)
    k.down(page=page)
    k.wait(200)
    assert k.move(258) == [0] and k.up(258) == [0]
    assert k.aborted == 0 and k.faded == 255 and k.cursor == 10 and k.selected == (0, 10)
    k.wait(1000)
    assert k.faded == 255  # nothing left to fire


def test_the_cursor_stops_at_either_end_and_turns_back_at_once(fw):
    k = Keyboard(fw, text='Kind', cursor=2)
    k.down()
    k.wait(500)
    k.move(60)
    assert k.cursor == 0
    k.move(80)
    assert k.cursor == 2
    k.move(370)
    assert k.cursor == 4
    k.move(360)
    assert k.cursor == 3


def test_small_moves_add_up(fw):
    k = Keyboard(fw)
    k.down()
    k.wait(500)
    for x in range(259, 219, -1):
        k.move(x)
    assert k.cursor == 6


def test_a_slide_counts_from_where_the_finger_is_when_the_hold_starts(fw):
    k = Keyboard(fw)
    k.down(260)
    k.move(240)
    k.wait(500)
    assert k.cursor == 10
    k.move(230)
    assert k.cursor == 9


def test_a_letter_still_open_to_its_next_press_is_settled_not_waited_out(fw):
    """Stock's own timer settles it, due at once: the hold is no longer for a letter just typed."""
    k = Keyboard(fw)
    pending(k, 3)
    due = []
    fw.mock('timer_modify', lambda t, ms, *_: due.append((t, ms, k.faded)) or pending(k, 0) or 0)
    k.down()
    k.wait(300)
    assert due == []  # a tap leaves the letter open, as stock
    k.wait(200)
    assert due == [(3, 1, 255)]  # before the slide
    assert k.faded < 128 and k.move(200) == [STOP] and k.cursor == 4


@pytest.mark.parametrize('kind', [ABORT, GONE])
def test_a_cancelled_touch_or_a_closed_keyboard_ends_it(fw, kind):
    k = Keyboard(fw)
    k.down()
    k.wait(500)
    assert k.event(k.kb, kind) == [0] and k.aborted == 0
    if kind == ABORT:
        assert k.faded == 255
    assert k.move(100) == [0] and k.cursor == 10
    k.down()
    assert k.event(k.kb, kind) == [0] and not k.timers  # before the hold too


def test_no_text_box_no_slide(fw):
    k = Keyboard(fw, kind='mledit')
    k.down()
    k.wait(500)
    assert k.faded == 255 and k.move(100) == [0] and k.up() == [0]


def test_another_window_is_left_alone(fw):
    ui = Ui(fw)
    win = ui.window('search_dialog')
    fw.fn('kb_cursor', None, C.c_void_p)(win.addr)
    assert not win.handlers
