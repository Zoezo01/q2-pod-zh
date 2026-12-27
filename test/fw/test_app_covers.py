"""A card app's list shown as Cover Flow, from the app's replies through the covers' own Return, clicks and pictures to
the page under them (coverflow.c's app_pressed and coverflow_app over addon.c's rows; docs/internals.md#card-apps)."""
import ctypes as C
import struct

import pytest

from conftest import O, Deques, block, key_event
from test_addon import ADDON_ROWS
from test_addon_games import RETURN
from test_addon_page import Page, answered, art_path, item, jpeg, live, rows_of
from test_coverflow import CLASSIC, Cf, Ui, themed

APP_COVERS, RET_STOP = 5, 11  # coverflow.h's cf.scoped for an app's covers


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


# Covers (docs/internals.md#card-apps): a level whose reply says covers opens Cover Flow over the page (coverflow_app,
# its empty records a deque made then) once its pages are in, each row a cover named by its title and subtitle;
# Centre there is the row's press, Return the page's.
def test_a_covers_level_opens_cover_flow_over_its_page_once_its_pages_are_in(fw):
    p = Page(fw)
    fw.mock('window_manager_get_top_window', lambda *_: p.page)
    opened = lambda: len(fw.calls('fw__create_deque'))
    before = opened()
    p.answer(msg=b'covers', cursor=b'c0', rows=rows_of(0, ADDON_ROWS))
    assert p.pg.paging == 1 and opened() == before  # its next page first, as pages'
    p.answer(msg=b'covers', rows=[item(ADDON_ROWS, kind=b'list'), item(ADDON_ROWS + 1)])
    assert opened() == before + 1 and p.top.n == ADDON_ROWS + 2
    text = fw.fn('addon_cover_text', C.c_char_p, C.c_uint, C.c_int)
    assert (text(1, 0), text(1, 1), text(ADDON_ROWS + 2, 0)) == (b'Row 1', b'sub', b'')
    press = fw.fn('addon_cover_press', None, C.c_int)
    press(ADDON_ROWS)
    p.fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    assert p.pg.depth == 2 and p.top.op == b'op%d' % ADDON_ROWS  # the row's list
    press(-1)
    assert p.pg.leave


# covers <row> (caps word coverat) opens them on that row the first time the level shows; plain covers, as before, on
# the first, and a row past the end on the last.
@pytest.mark.parametrize('msg, at', ((b'covers', 0), (b'covers 3', 3), (b'covers 9', 4)))
def test_covers_open_on_the_row_their_reply_names(fw, msg, at):
    from test_coverflow import CLASSIC, Cf, Ui, themed
    themed(fw, CLASSIC), Ui(fw), Deques(fw)  # stock's widgets and deques, so the covers' page opens
    p = Page(fw)
    fw.mock('window_manager_get_top_window', lambda *_: p.page)
    p.answer(msg=msg, rows=rows_of(0, 5))
    cf = fw.var('cf', Cf)
    assert p.top.covers and cf.scoped == APP_COVERS and cf.album == at


def test_covers_after_a_live_wait_open_on_the_row_the_reply_names(fw):
    from test_coverflow import CLASSIC, Cf, Ui, themed
    themed(fw, CLASSIC), Ui(fw), Deques(fw)
    p = live(fw, [item(0, b'info')])
    p.world.ms += 2000
    p.tick()
    p.answer(msg=b'covers 3', rows=rows_of(0, 5))
    assert p.top.sel == fw.var('cf', Cf).album == 3


# An action from the covers (Centre on its row, or the row's Play/Pause hold) keeps them up: the level asked again
# draws them anew in place, on the row they were on, or on the same place when that row is gone; a list row's Centre
# closes them, as before. An error closes them for its page.
def test_an_action_from_the_covers_keeps_them_and_its_reload_draws_them_on_the_same_row(fw):
    from test_coverflow import CLASSIC, Cf, Ui, themed
    themed(fw, CLASSIC), Ui(fw), Deques(fw)
    p = Page(fw)
    on = {'w': p.page}
    fw.mock('window_manager_get_top_window', lambda *_: on['w'])
    rows = [item(k, ctx=b'c%d' % k, hold=b'drop') for k in range(5)]
    p.answer(msg=b'covers 1', rows=rows + [item(5, b'list')])
    cf = fw.var('cf', Cf)
    on['w'], page = cf.page, cf.page  # the covers over the page
    press = fw.fn('addon_cover_press', C.c_int, C.c_int)
    assert press(5) == 0 and press(2) == 1  # a list row's closes them, an action row's keeps them
    struct.pack_into('<i', (C.c_char * 4096).from_address(cf.slide), O['SLIDE_INDEX'], 3)  # turned to row 3
    assert fw.fn('addon_hold', C.c_int, C.c_void_p)(page) == 1 and p.request().endswith(b'\tdrop\tc3\n')
    closes = len(fw.calls('window_manager_close_window_force'))
    on['w'] = block(fw)  # its options' menu still closing over the covers as the replies come
    p.answer()  # the action's reply: the level asked again
    p.answer(msg=b'covers 1', rows=rows[:3] + rows[4:])  # row 3 gone
    on['w'] = page
    assert cf.page == page and cf.album == 3 and p.top.sel == 3 and p.top.n == 4
    assert len(fw.calls('window_manager_close_window_force')) == closes  # drawn in place: nothing closed
    struct.pack_into('<i', (C.c_char * 4096).from_address(cf.slide), O['SLIDE_INDEX'], 1)
    assert press(1) == 1
    fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    assert p.request().endswith(b'\top1\tc1\n')
    p.answer()
    p.answer(msg=b'covers', rows=[rows[4], *rows[:3]])  # the order changed: its row followed
    assert cf.page == page and cf.album == 2 and p.top.sel == 2
    struct.pack_into('<i', (C.c_char * 4096).from_address(cf.slide), O['SLIDE_INDEX'], 0)
    assert press(0) == 1
    fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    p.answer()
    p.answer(status=b'error', msg=b'Gone')
    assert fw.calls('window_manager_close_window_force')[-1][1][1] == page


def test_playernow_opens_the_player_over_the_same_covers_and_takes_the_new_centre(fw, mcl):
    from test_coverflow import CLASSIC, Cf, Ui, themed
    themed(fw, CLASSIC), Ui(fw)
    deques = Deques(fw)
    queue = deques.new()
    deques[queue].append(block(fw))
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = queue
    mcl.pos = 0
    p = Page(fw, b'name=Foo\nplayer=1\n')
    stack = [p.page]
    fw.mock('window_create', lambda *_: block(fw, size=4096))
    fw.mock('window_manager_get_top_window', lambda *_: stack[-1])
    p.answer(msg=b'covers 0', rows=rows_of(0, ADDON_ROWS), cursor=b'50')
    p.answer(msg=b'covers 0', rows=rows_of(50, 20))
    cf = fw.var('cf', Cf)
    stack.append(cf.page)
    struct.pack_into('<i', (C.c_char * 4096).from_address(cf.slide), O['SLIDE_INDEX'], 62)
    press = fw.fn('addon_cover_press', C.c_int, C.c_int)
    assert press(62) == 1
    fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    assert p.request().endswith(b'\top62\n')

    def switch(name, context, *_):
        assert C.string_at(name) == b'playing_page'
        assert list((C.c_int * 4).from_address(context)) == [0, 0, 0xff, 2]
        stack.append(block(fw))
        return 0

    fw.mock('navigator_switch_to_with_context', switch)
    fw.mock('mclGetPlayStatus', lambda *_: 3)  # the reply itself must not toggle playback
    p.answer(msg=b'playernow')
    assert len(stack) == 3 and not p.toasts and not fw.calls('player_play_pause')
    assert p.request().endswith(b'\tmenu\n')
    stack.pop()  # one Return from Now Playing, even before the new pages arrive
    assert stack[-1] == cf.page and press(62) == 1 and not p.pg.go
    # The selected song is now row 50 after the history window moved.
    p.answer(msg=b'covers 50', rows=rows_of(12, ADDON_ROWS), cursor=b'50')
    assert p.top.sel == 50 and press(62) == 1 and not p.pg.go
    p.sel = p.top.sel  # fake_lists' selected row while the second page arrives
    p.answer(msg=b'covers 50', rows=rows_of(62, 20))
    assert stack[-1] == cf.page and cf.album == 50 and p.cell(cf.album, 1) == b'op62'
    assert p.pg.depth == 1 and not p.backs


@pytest.mark.parametrize('manifest,status,toast', [
    (b'name=Foo\n', b'ok', True), (b'name=Foo\nsource=1\n', b'ok', True),
    (b'name=Foo\nplayer=1\n', b'error', True), (b'name=Foo\nplayer=1\n', b'ok', False)])
def test_playernow_requires_a_player_app_a_successful_action_and_a_loaded_song(fw, manifest, status, toast):
    p = Page(fw, manifest)
    fw.mock('window_manager_get_top_window', lambda *_: p.page)
    p.answer(rows=[item(0)])
    p.click(0)
    p.answer(status=status, msg=b'playernow')
    assert not fw.calls('navigator_switch_to_with_context')
    assert p.toasts == ([b'playernow'] if toast else [])


@pytest.mark.parametrize('manifest, msg, front, opens', [
    (b'name=Foo\nplayer=1\n', b'playernow', 'page', 1), (b'name=Foo\nplayer=1\n', b'', 'page', 0),
    (b'name=Foo\n', b'playernow', 'page', 0), (b'name=Foo\nplayer=1\n', b'playernow', 'another', 0),
    (b'name=Foo\nplayer=1\n', b'playernow', 'returning', 0)])
def test_only_a_player_app_in_front_that_asks_opens_now_playing(fw, mcl, manifest, msg, front, opens):
    """docs/internals.md: with the app still in front and a song loaded."""
    deques = Deques(fw)
    queue = deques.new()
    deques[queue].append(block(fw))
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = queue
    mcl.pos = 0
    p = Page(fw, manifest)
    top = [p.page]
    fw.mock('window_manager_get_top_window', lambda *_: top[0])
    p.answer(rows=[item(0)])
    p.click(0)
    if front == 'another':
        top[0] = block(fw, size=4096)
    elif front == 'returning':
        fw.fn('addon__keyup', C.c_int, C.c_void_p, C.c_void_p)(None, key_event(RETURN))
        assert p.pg.leave
    p.answer(msg=msg)
    assert len(fw.calls('navigator_switch_to_with_context')) == opens


def test_an_app_under_another_page_opens_no_covers_and_takes_no_held_key(fw):
    p = answered(fw, rows=[item(1, b'list', b'c', b'dl')])
    over = block(fw, size=4096)
    fw.mock('window_manager_get_top_window', lambda *_: over)
    asked, made = p.req.id, len(fw.calls('fw__create_deque'))
    assert fw.fn('addon_hold', C.c_int, C.c_void_p)(over) == 0 and p.req.id == asked
    p.click(0)
    p.answer(msg=b'covers', rows=rows_of(0, 3))
    assert p.top.n == 3 and len(fw.calls('fw__create_deque')) == made


# An action's ok reply "options" (caps word options) is a menu of its action rows over the page, the hold menu's
# dialog (qm_app), titled as the row: nothing is toasted and the level isn't asked again. A pick sends that row's uri
# and context as an action of the held row; after it the level is asked again, as after any action.
def test_an_action_s_options_reply_is_a_menu_and_a_pick_sends_its_row(fw):
    p = answered(fw, rows=[item(1), item(2, ctx=b'c2', hold=b'more')])
    p.sel = 1
    assert fw.fn('addon_hold', C.c_int, C.c_void_p)(p.page) == 1 and p.request().endswith(b'\tmore\tc2\n')
    asked, timers = p.req.id, len(fw.calls('timer_add'))
    p.answer(msg=b'options', rows=[(b'action', b'next', b'Play Next', b'', b's 2', b''), (b'info', b'', b'Note', b'', b'', b''),
                                   (b'action', b'x' * 16, b'Too long', b'', b'', b''),
                                   (b'action', b'drop', b'Remove from Queue', b'', b's 2', b'')])
    text = fw.fn('addon_menu_text', C.c_char_p, C.c_int)
    assert [text(i) for i in range(-1, 3)] == [b'Row 2', b'Play Next', b'Remove from Queue', None]
    assert p.req.id == asked and not p.toasts and p.pg.act == 0  # nothing asked again, nothing said
    assert fw.calls('timer_add')[timers:][0][1][0] == C.cast(fw.lib.queue_menu__qm_open, C.c_void_p).value
    fw.fn('addon_menu_pick', None, C.c_int)(1)
    assert p.request().endswith(b'\tdrop\ts 2\n') and p.pg.act == 1 and p.pg.arow == 1
    p.answer()
    assert p.request().endswith(b'\tmenu\n')  # the level again


def test_an_options_menu_opened_while_the_next_page_loads_lets_the_list_finish(fw):
    p = answered(fw, msg=b'pages', cursor=b'c1', rows=[item(k, hold=b'more') for k in range(ADDON_ROWS)])
    assert p.pg.paging == 1 and fw.fn('addon_hold', C.c_int, C.c_void_p)(p.page) == 1
    asked = p.req.id
    p.answer(msg=b'options', rows=[(b'action', b'next', b'Play Next', b'', b's', b'')])
    assert p.req.id != asked and p.request().endswith(b'\tmenu\tc1\n')  # the page the action dropped, asked again
    p.answer(rows=rows_of(ADDON_ROWS, 3))
    assert p.top.n == ADDON_ROWS + 3 and p.pg.paging == 0


def test_a_second_options_menu_has_its_own_rows_alone(fw):
    """docs/internals.md: up to MENU_ROWS action rows; one whose context doesn't fit is left out, not cut."""
    rows = [item(1, ctx=b's1', hold=b'more'), item(2, ctx=b's2', hold=b'more')]
    p = answered(fw, rows=rows)
    hold, pick = fw.fn('addon_hold', C.c_int, C.c_void_p), fw.fn('addon_menu_pick', None, C.c_int)
    text = fw.fn('addon_menu_text', C.c_char_p, C.c_int)
    opened = []
    fw.mock('timer_add', lambda fn, *_: opened.append(fn))  # 0: no menu pending from the one before
    menu = lambda s: [(b'action', b'next', b'Play Next', b'', s, b''), (b'action', b'long', b'Long', b'', b'x' * 160, b''),  # noqa: E731
                      (b'action', b'drop', b'Remove', b'', s, b'')]
    for sel, s in enumerate((b's1', b's2')):
        p.sel = sel
        assert hold(p.page) == 1
        p.answer(msg=b'options', rows=menu(s))
        assert [text(i) for i in range(-1, 3)] == [b'Row %d' % (sel + 1), b'Play Next', b'Remove', None]
        asked = p.req.id
        pick(2)  # past its last
        pick(-1)
        assert p.req.id == asked
        pick(1)
        assert p.request().endswith(b'\tdrop\t' + s + b'\n')
        pick(0)  # one action at a time
        assert p.request().endswith(b'\tdrop\t' + s + b'\n')
        p.answer()
        pick(0)  # its level is being asked again: no row to act on
        assert p.request().endswith(b'\tmenu\n')
        p.answer(rows=rows)
    menus = lambda: opened.count(C.cast(fw.lib.queue_menu__qm_open, C.c_void_p).value)  # noqa: E731
    assert menus() == 2 and hold(p.page) == 1
    p.answer(msg=b'options', rows=[(b'info', b'', b'Note', b'', b'', b'')])
    assert menus() == 2  # no row it can use: no empty menu
    hold(p.page)
    p.answer(msg=b'options', rows=[(b'action', b'a%d' % i, b'Row %d' % i, b'', b'', b'') for i in range(8)])
    assert menus() == 3 and text(5) == b'Row 5' and text(6) is None


@pytest.mark.parametrize('msg', (b'', b'pages', b'refresh'))
def test_a_list_without_covers_opens_no_cover_flow(fw, msg):
    p = Page(fw)
    fw.mock('window_manager_get_top_window', lambda *_: p.page)
    before = len(fw.calls('fw__create_deque'))
    p.answer(msg=msg, rows=rows_of(0, 3))
    assert len(fw.calls('fw__create_deque')) == before
