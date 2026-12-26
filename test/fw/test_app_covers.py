"""A card app's list shown as Cover Flow, from the app's replies through the covers' own Return, clicks and pictures to
the page under them (coverflow.c's app_pressed and coverflow_app over addon.c's rows; docs/internals.md#card-apps)."""
import ctypes as C

import pytest

from conftest import O, Deques, block, key_event
from test_addon import ADDON_ROWS, Page, art_path, item, jpeg, rows_of
from test_coverflow import CLASSIC, Cf, Ui, themed

APP_COVERS, RET_STOP = 5, 11


class Covers:
    """The app's page and the windows over it: its replies open the covers (cf), whose presses run the timer they arm."""
    def __init__(self, fw):
        themed(fw, CLASSIC), Ui(fw), Deques(fw)  # stock's widgets and deques, so the covers' page opens
        self.fw, self.cf, self.closed = fw, fw.var('cf', Cf), []
        fw.mock('window_create', lambda *_: block(fw, size=4096))
        self.p = Page(fw)
        self.stack = [self.p.page]
        fw.mock('window_manager_get_top_window', lambda *_: self.stack[-1])
        fw.mock('window_manager_close_window_force', lambda wm, w, *_: self.closed.append(w))

    def open(self, rows, msg=b'covers'):
        self.p.answer(msg=msg, rows=rows)
        assert self.cf.scoped == APP_COVERS and self.cf.page
        self.stack.append(self.cf.page)
        return self

    def pressed(self):
        """What the last press put off to the next loop pass, run."""
        fn, ctx = self.fw.calls('timer_add')[-1][1][:2]
        C.CFUNCTYPE(C.c_int, C.c_void_p)(fn)(ctx)

    def centre(self, i):
        """Centre on cover i: its card's click."""
        self.fw.fn('coverflow__pick', C.c_int, C.c_void_p, C.c_void_p)(i, None)
        self.pressed()


@pytest.fixture
def covers(fw):
    return Covers(fw)


def test_return_closes_an_apps_covers_and_goes_back_a_level(fw, covers):
    p = covers.p
    p.answer(rows=[item(0, b'list')])
    p.click(0)
    covers.open(rows_of(0, 3))
    assert p.pg.depth == 2
    assert fw.fn('coverflow__keyup', C.c_int, C.c_void_p, C.c_void_p)(None, key_event(O['KEY_RETURN'])) == RET_STOP
    covers.pressed()
    assert covers.closed == [covers.cf.page] and p.pg.leave and not p.backs  # the page under them goes back, not Library
    p.back()
    assert p.pg.depth == 1 and not p.backs


def test_centre_on_an_action_keeps_the_covers_up_and_on_a_list_closes_them(fw, covers):
    p = covers.p
    covers.open([item(0), item(1), item(2, b'list')])
    covers.centre(1)
    assert covers.closed == [] and p.pg.go  # the action's reply will draw them anew
    fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    assert p.request().endswith(b'\top1\n')
    p.answer()
    p.answer(msg=b'covers', rows=[item(0), item(1), item(2, b'list')])
    covers.centre(2)
    assert covers.closed == [covers.cf.page]
    fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    assert p.pg.depth == 2 and p.top.op == b'op2'


def test_a_cover_is_its_rows_picture(fw, covers):
    files = covers.p.world.files
    files[art_path(b'op0', b'')], files[art_path(b'op2', b'')] = jpeg(160, 160), jpeg(161, 100)
    covers.open(rows_of(0, 3))
    url = C.create_string_buffer(600)
    art = fw.fn('art_url', C.c_int, C.c_char_p, C.c_uint)
    assert art(url, 0) == 1 and url.value == b'file://' + art_path(b'op0', b'')
    assert art(url, 1) == art(url, 2) == 0  # no file yet; one too large: the placeholder


def test_covers_of_three_pages_open_with_all_their_rows(fw, covers):
    p = covers.p
    for page in range(2):
        p.answer(msg=b'covers', cursor=b'c%d' % page, rows=rows_of(page * ADDON_ROWS, ADDON_ROWS))
        assert p.pg.paging == 1 and p.request().endswith(b'\tc%d\n' % page) and not covers.cf.page
    covers.open(rows_of(2 * ADDON_ROWS, 5))
    assert p.top.n == 2 * ADDON_ROWS + 5
    covers.centre(2 * ADDON_ROWS + 4)
    fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    assert p.request().endswith(b'\top%d\n' % (2 * ADDON_ROWS + 4))


def test_a_hold_on_a_cover_without_one_is_no_albums_menu(fw, covers):
    covers.open([item(0), item(1, hold=b'more')])
    page = covers.cf.page
    at = C.c_int.from_address(covers.cf.slide + O['SLIDE_INDEX'])
    at.value = 0
    assert fw.fn('addon_hold', C.c_int, C.c_void_p)(page) == 0
    for record in ('coverflow_album', 'coverflow_playlist'):  # what the hold menu would act on
        assert not fw.fn(record, C.c_void_p, C.c_void_p)(page)
    at.value = 1
    assert fw.fn('addon_hold', C.c_int, C.c_void_p)(page) == 1 and covers.p.request().endswith(b'\tmore\n')


def test_covers_held_while_their_next_rows_come_do_nothing(fw, covers):
    """The centre's row may not be the one it was: the covers up are read again after an action."""
    p = covers.p

    def rows(at, n):
        return [(*r[:5], b'hold') for r in rows_of(at, n)]
    p.answer(msg=b'covers', rows=rows(0, ADDON_ROWS), cursor=b'50')
    covers.open(rows(ADDON_ROWS, 20))
    cf, hold = covers.cf, fw.fn('addon_hold', C.c_int, C.c_void_p)
    C.c_int.from_address(cf.slide + O['SLIDE_INDEX']).value = 2
    assert hold(cf.page) == 1 and p.request().endswith(b'\thold\n')
    p.answer(msg=b'refresh')
    assert p.request().endswith(b'\tmenu\n')
    p.answer(msg=b'covers', rows=rows(0, ADDON_ROWS), cursor=b'50')
    asked = p.request()
    assert p.pg.paging == 1 and hold(cf.page) == 0 and p.request() == asked
    p.answer(msg=b'covers', rows=rows(ADDON_ROWS, 20))
    assert p.pg.paging == 0 and hold(cf.page) == 1 and p.request().endswith(b'\thold\n')
