"""patch/addon.c's page: the list an app draws over Q2SPOT/1 (its levels, rows, actions, fields, sections and
swipes), the screen rows that run a card app's binary, its QR code page, and Now Playing's more and go-to."""
import ctypes as C
import random
import re
import struct

import pytest

import host
from conftest import O, SPOT_FAIL, SPOT_NOSOCK, SPOT_OK, Config, Deques, Game, block, claim, fake_lists, fnv1a, key_event, text
from fuzz import hostile
from test_addon import ADDON_DEPTH, ADDON_PAGES, ADDON_ROWS, CANVAS_LCD, G_FIND, G_SORT, K_ERROR, K_LOAD, K_READY, K_WAIT, QR_HEX, REPLY_MAX, W_H, W_W, App, Lv, Pg, Qp, Req, World, ap, card, execl, names, scan, shelf
from test_addon_games import CENTRE, KEY_DOWN, KEY_UP, RETURN, CardGame
from test_addon_stream import A, PLAYLIST, Stream, addon_poll, playlist, running, songs, started  # noqa: F401 (songs is a fixture)
from test_netupdate import JOB_INSTALL, JOB_REMOVE, Sh  # test_netupdate.py keeps netupdate.c's App Store mirror


def test_each_opening_of_an_apps_page_is_noted_for_it(fw):
    """page_opened: each opening of an app's page writes /tmp/q2-foo.open anew, the time it opened on a line, so the
    app tells an opening from a later level's request."""
    p = Page(fw)
    assert p.world.files[b'/tmp/q2-foo.open'] == b'1000\n'
    fw.fn('addon__closed', C.c_int, C.c_void_p, C.c_void_p)(p.pg.page, None)
    p.world.ms = 61000
    fw.fn('addon_open', C.c_int, C.c_void_p, C.c_void_p)(0, None)
    assert p.world.files[b'/tmp/q2-foo.open'] == b'61000\n'


class Page:
    """A card app's page driven as the UI drives it. The worker never runs: answer() puts its reply
    where the pthread would and the page's tick takes it."""
    def __init__(self, fw, manifest=b'name=Foo\n', opens=True):
        self.fw, self.sel, self.y, self.timers, self.drawn, self.toasts, self.backs = fw, 0, 0, 0, 0, [], 0
        self.aborts: list = []  # sections()' swipe aborts
        self.tips: list = []  # field()'s box hints
        self.world = card(fw, foo=manifest)
        self.world.files[b'/tmp/q2-foo'] = b'1234'
        self.page, self.view = block(fw, size=4096), block(fw, size=4096)  # widgets' bytes, all zero
        self.ap, self.pg, self.req = ap(fw), fw.var('addon__pg', Pg), fw.var('addon__req', Req)
        fake_lists(self, fw)
        fw.mock('navigator_back', lambda *_: setattr(self, 'backs', self.backs + 1))
        scan(fw)
        if opens:
            fw.fn('addon_open', C.c_int, C.c_void_p, C.c_void_p)(0, None)

    @property
    def top(self):
        return self.pg.lv[self.pg.depth - 1]

    def request(self):
        return C.string_at(self.req.buf)[:self.req.len]

    def tick(self):
        self.fw.fn('addon__tick', C.c_int, C.c_void_p)(None)

    def answer(self, status=b'ok', msg=b'', cursor=b'', rows=(), id=None, fail=SPOT_OK, raw=None):
        data = raw if raw is not None else b'Q2SPOT/1\n%d\t%s\t%s\t%s\n' % (self.req.id if id is None else id, status, msg, cursor) + \
            b''.join(b'\t'.join(r) + b'\n' for r in rows)
        C.memmove(self.req.buf, data + b'\0', len(data) + 1)
        self.req.n, self.req.fail, self.req.done = len(data), fail, 1
        self.tick()

    def press(self, i):
        self.fw.fn('addon__clicked', C.c_int, C.c_void_p, C.c_void_p)(i, None)

    def click(self, i):
        self.press(i)
        self.fw.fn('addon__go', C.c_int, C.c_void_p)(None)

    def back(self):
        self.fw.fn('addon__leave', C.c_int, C.c_void_p)(None)

    def cell(self, i, k):
        return self.fw.fn('addon__cell', C.c_char_p, C.c_int, C.c_int)(i, k)


def item(n, kind=b'action', ctx=b'', hold=b''):
    return (kind, b'op%d' % n, b'Row %d' % n, b'sub', ctx, hold)


def test_a_page_opens_on_the_apps_menu_and_starts_it(fw):
    p = Page(fw)
    assert p.request() == b'Q2SPOT/1\n1\tmenu\n' and C.string_at(p.req.path) == b'/tmp/q2-foo.browse.sock'
    assert p.ap.a[0].launched == 1 and p.top.title == b'Foo'
    assert p.world.of('system') == [(b'Q2_APP_DIR=/mnt/mmc/.foo /bin/sh /mnt/mmc/.foo/run',)]


def test_a_page_opened_on_a_running_app_starts_nothing(fw):
    p = Page(fw)
    fw.fn('addon__closed', C.c_int, C.c_void_p, C.c_void_p)(p.page, None)
    fw.fn('addon_open', C.c_int, C.c_void_p, C.c_void_p)(0, None)
    assert p.pg.page == p.page and p.request().endswith(b'\tmenu\n')
    assert p.world.of('system') == [(b'Q2_APP_DIR=/mnt/mmc/.foo /bin/sh /mnt/mmc/.foo/run',)]  # its one start


def followed(fw):
    """An app that follows Bluetooth (bt=1), on and running, its page open; passes runs the follower some more."""
    p = Page(fw, b'name=Foo\nbt=1\n', opens=False)
    on = fw.var('g_bluetoothflag', C.c_ubyte)
    follow = fw.fn('addon_wifi_poll', None)

    def passes(bluetooth):
        on.value = bluetooth
        for _ in range(4):
            p.world.ms += 500
            follow()
        return p.world.of('system').count(FOO_RUN)
    del p.world.files[b'/tmp/q2-foo']
    assert passes(1) == 1
    p.world.files[b'/tmp/q2-foo'] = b'1234'
    fw.fn('addon_open', C.c_int, C.c_void_p, C.c_void_p)(0, None)
    return p, passes


@pytest.mark.parametrize('how', ['its own stop row', 'Stop on its page', 'ended by itself'])
def test_an_app_that_follows_bluetooth_stays_stopped_until_bluetooth_is_turned_on_again(fw, how):
    p, passes = followed(fw)
    if how == 'its own stop row':
        p.answer(rows=[(b'action', b'stop', b'Stop', b'', b'', b'')])
        p.click(0)
        p.answer()
    elif how == 'Stop on its page':
        p.answer(status=b'error', msg=b'Not now')
        assert p.top.state == K_ERROR
        p.click(1)
        assert p.toasts[-1] == b'Foo stopped'
    del p.world.files[b'/tmp/q2-foo']  # its loop is gone
    addon_poll(fw, p.world, 20000)
    assert ap(fw).a[0].launched == 0 and passes(1) == 1
    passes(0)
    assert passes(1) == 2


def test_rows_show_with_a_trailing_more_when_theres_a_cursor(fw):
    p = answered(fw, rows=[item(1), item(2)])
    assert p.top.state == K_READY and p.top.n == 2 and p.drawn == 2
    p.back()
    p.fw.fn('addon__fetch', None, C.POINTER(Lv))(p.pg.lv)
    p.answer(cursor=b'c', rows=[item(1), item(2)])
    assert p.drawn == 3


def test_a_list_row_opens_its_level_with_its_context(fw):
    p = answered(fw, rows=[item(1, b'list', b'c ctx')])
    p.click(0)
    assert p.pg.depth == 2 and p.top.op == b'op1' and p.top.args == b'\tc ctx' and p.top.title == b'Row 1'
    assert p.request().endswith(b'\top1\tc ctx\n')


def test_a_level_under_another_lets_its_reply_go_and_asks_again_on_back(fw):
    p = answered(fw, rows=[item(1, b'list')])
    p.click(0)
    assert p.pg.lv[0].state == K_LOAD and p.pg.lv[0].n == 0 and p.pg.pages == 0
    p.answer(rows=[item(2)])
    p.back()
    assert p.pg.depth == 1 and p.top.state == K_LOAD and p.request().endswith(b'\tmenu\n')


def test_an_action_sends_its_context_toasts_and_asks_again(fw):
    p = answered(fw, rows=[item(1, b'action', b'a%25b')])
    assert p.cell(0, 4) == b'a%b'
    p.click(0)
    assert p.request().endswith(b'\top1\ta%25b\n') and p.pg.act == 1
    p.answer(msg=b'Done')
    assert p.toasts == [b'Done'] and p.request().endswith(b'\tmenu\n') and p.top.state == K_LOAD


def test_a_switch_row_draws_settings_switch_and_presses_as_an_action(fw):
    # kind switch: the title with the settings rows' switch (settings.c list_toggle), on while its
    # subtitle is "on"; a press sends its op and context as an action's does
    p = answered(fw, rows=[(b'switch', b'power', b'Tunnel', b'on', b'', b''), (b'switch', b'auto', b'Start with Wi-Fi', b'off', b'x', b'')])
    images = [C.string_at(a[1]) for _, a in fw.calls('image_base_set_image')]
    assert images == [b'switch_on', b'switch_off']
    texts = [C.string_at(a[1]) for _, a in fw.calls('widget_set_text_utf8')]
    assert b'Tunnel' in texts and b'Start with Wi-Fi' in texts and b'on' not in texts  # the state isn't shown as text
    p.click(1)
    assert p.request().endswith(b'\tauto\tx\n') and p.pg.act == 1
    p.answer(msg=b'')
    assert p.request().endswith(b'\tmenu\n')


def test_a_switch_moves_when_a_refresh_changes_its_state_and_shows_no_text(fw):
    # a press, then the list again with the switch flipped: the same rows, written in place (relabel),
    # must move the switch, never write "on"/"off" (or Working...) as the row's text.
    p = Page(fw)
    texts = []  # read as written: the next answer frees the reply the rows' texts point into
    fw.mock('widget_set_text_utf8', lambda w, t, *_: texts.append(C.string_at(t)))
    p.answer(msg=b'refresh', rows=[(b'switch', b'power', b'Tunnel', b'on', b'', b''), item(2, b'info')])
    images = lambda: [C.string_at(a[1]) for _, a in fw.calls('image_base_set_image')]
    assert images()[-1] == b'switch_on'
    p.click(0)
    p.answer(msg=b'Tunnel off')
    p.answer(msg=b'refresh', rows=[(b'switch', b'power', b'Tunnel', b'off', b'', b''), item(2, b'info')])
    assert images()[-1] == b'switch_off'
    assert texts and not {b'on', b'off', 'Working…'.encode()} & set(texts)


def test_a_classic_switch_row_reads_on_or_off_and_says_working_on_its_title(fw, settings_read):
    # Classic (set_text): the switch is On or Off as the row's value (settings.c value_row); Working… goes over
    # the title, the state never written as text
    boot(fw, settings_read, b'1')
    rows = [(b'switch', b'power', b'Tunnel', b'on', b'', b''), (b'switch', b'auto', b'Start with Wi-Fi', b'off', b'', b'')]
    p = answered(fw, msg=b'refresh', rows=rows)
    texts = [C.string_at(a[1]) for _, a in fw.calls('widget_set_text_utf8')]
    assert texts[-2:] == [b'Start with Wi-Fi', b'Off'] and b'On' in texts and not {b'on', b'off'} & set(texts)
    assert fw.calls('image_base_set_image') == []  # no switch image
    items, kids, written, _ = row_walk(p, rows)
    p.click(0)
    p.world.ms += 400
    p.tick()
    assert written == [(kids[items[0]][0], 'Working…'.encode())]
    p.answer(msg=b'Tunnel off')
    assert written[1:] == [(kids[items[0]][0], b'Tunnel')] and p.toasts == [b'Tunnel off']


def test_an_action_refused_toasts_why(fw):
    p = answered(fw, rows=[item(1)])
    p.click(0)
    p.answer(status=b'error')
    assert p.toasts == [b"Foo didn't answer"]


def test_a_second_action_press_while_one_is_in_flight_sends_nothing(fw):
    """A toggle pressed twice: the app has usually done the first, so a second would undo it and drop the first's
    reply. Only another action row's press waits for the reply."""
    p = answered(fw, rows=[item(1), item(2)])
    p.click(0)
    sent, req = len(fw.calls('fw_pthread_create')), p.req.id
    p.click(0)
    p.click(1)
    assert len(fw.calls('fw_pthread_create')) == sent and p.req.id == req and p.pg.act == 1
    p.answer(msg=b'Added')
    assert p.toasts == [b'Added'] and p.request().endswith(b'\tmenu\n')  # one reply, one toast, asked again
    p.answer(rows=[item(1), item(2)])
    p.click(1)
    assert p.request().endswith(b'\top2\n')  # answered: the next press is sent


def test_a_list_row_while_an_action_is_in_flight_opens_as_before(fw):
    """Only action rows wait: a list row opens its level at once, its request in the action's place."""
    p = answered(fw, rows=[item(1), item(2, b'list')])
    p.click(0)
    p.click(1)
    assert p.pg.depth == 2 and p.pg.act == 0 and p.request().endswith(b'\top2\n')


def test_a_held_play_pause_while_an_action_is_in_flight_sends_its_op_as_before(fw):
    p = answered(fw, rows=[item(1), item(2, hold=b'h')])
    p.click(0)
    p.sel = 1
    assert fw.fn('addon_hold', C.c_int, C.c_void_p)(p.page) == 1 and p.request().endswith(b'\th\n')


def test_return_while_an_action_is_in_flight_still_leaves(fw):
    p = answered(fw, rows=[item(1, b'list')])
    p.click(0)
    p.answer(rows=[item(2)])
    p.click(0)
    p.back()
    assert p.pg.depth == 1 and p.pg.act == 0 and p.request().endswith(b'\tmenu\n')
    p.back()
    assert p.backs == 1  # and leaves the page from the first level


@pytest.mark.parametrize('detail,label', [(b'sub', 1), (b'', 0)])
def test_an_unanswered_action_says_working_on_its_row_until_the_reply(fw, detail, label):
    """As the App Store's rows say Installing…: after BUSY_MS the pressed row's detail, or its title when it has
    none, says Working…; the reply puts its text back before its toast."""
    rows = [row_of(b'a', b'One', b'one'), row_of(b'b', b'Add to Sync', detail)]
    p = answered(fw, msg=b'refresh', rows=rows)
    items, kids, written, _ = row_walk(p, rows)
    p.click(1)
    p.world.ms += 399
    p.tick()
    assert written == []
    p.world.ms += 1
    p.tick()
    p.tick()
    assert written == [(kids[items[1]][label], 'Working…'.encode())]
    p.answer(msg=b'Added')
    assert written[1:] == [(kids[items[1]][label], rows[1][3 - (not detail)])] and p.toasts == [b'Added']


def test_working_comes_back_on_a_list_drawn_again_while_the_action_waits(fw):
    """The search box opened and closed over it draws the list anew, its own texts: the tick says Working… again."""
    rows = [row_of(b'a', b'One', b'one')]
    p = answered(fw, msg=b'refresh', rows=rows)
    items, kids, written, _ = row_walk(p, rows)
    p.click(0)
    p.world.ms += 400
    p.tick()
    p.pg.next = 1  # G_SHOW: the search box's blur
    fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    del written[:]
    p.tick()
    assert written == [(kids[items[0]][1], 'Working…'.encode())] and p.pg.busy == 1


def test_a_row_held_while_another_works_gives_the_other_its_own_text_back(fw):
    rows = [item(1), item(2, hold=b'held')]
    p = answered(fw, msg=b'refresh', rows=rows)
    items, kids, written, _ = row_walk(p, rows)
    p.click(0)
    p.world.ms += 400
    p.tick()
    assert written == [(kids[items[0]][1], 'Working…'.encode())]
    p.sel = 1
    fw.mock('widget_get_prop_int', lambda w, key, default, *_: 1 if C.string_at(key) == b'_ringnav_index' else default)
    assert fw.fn('addon_hold', C.c_int, C.c_void_p)(p.page) == 1
    assert written[1:] == [(kids[items[0]][1], b'sub')] and p.request().endswith(b'\theld\n')


def test_an_action_that_fails_puts_its_row_back_with_the_toast(fw):
    rows = [row_of(b'a', b'One', b'one')]
    p = answered(fw, msg=b'refresh', rows=rows)
    items, kids, written, _ = row_walk(p, rows)
    p.click(0)
    p.world.ms += 400
    p.tick()
    p.answer(fail=SPOT_FAIL)
    assert written[:2] == [(kids[items[0]][1], 'Working…'.encode()), (kids[items[0]][1], b'one')]  # then Loading…, as before
    assert p.toasts == [b"Foo didn't answer"] and p.pg.busy == 0


def test_an_action_answered_at_once_says_nothing_on_its_row(fw):
    rows = [row_of(b'a', b'One', b'one')]
    p = answered(fw, msg=b'refresh', rows=rows)
    _, _, written, _ = row_walk(p, rows)
    p.click(0)
    p.world.ms += 100
    p.answer()
    assert written == [] and p.pg.busy == 0


def test_the_stop_action_leaves_the_page(fw):
    p = answered(fw, rows=[(b'action', b'stop', b'Stop', b'', b'', b'')])
    p.click(0)
    p.answer()
    assert p.ap.a[0].launched == 0 and p.backs == 1


def test_an_action_reply_with_rows_is_malformed(fw):
    p = answered(fw, rows=[item(1)])
    p.click(0)
    p.answer(rows=[item(2)])
    assert p.toasts == [b"Foo didn't answer"]


def test_info_rows_do_nothing(fw):
    p = answered(fw, rows=[item(1, b'info')])
    calls = len(fw.calls('fw_pthread_create'))
    p.click(0)
    assert len(fw.calls('fw_pthread_create')) == calls and p.pg.depth == 1


def test_an_arg_too_long_for_its_level_opens_nothing(fw):
    p = answered(fw, rows=[item(1, b'list', b'c' * 399), item(2, b'list', b'c' * 398)])
    p.click(0)
    assert p.pg.depth == 1
    p.click(1)
    assert p.pg.depth == 2 and len(p.top.args) == 399


def test_a_request_too_long_is_never_sent(fw):
    p = Page(fw)
    calls = len(fw.calls('fw_pthread_create'))
    fw.fn('addon__req_send', None, C.c_char_p, C.c_char_p, C.c_char_p)(b'/s', b'op', b'\t' + b'x' * (8 << 10))
    assert p.req.len == 0 and p.req.running == 0 and p.req.done == 1 and len(fw.calls('fw_pthread_create')) == calls


def test_an_error_offers_retry_and_a_stop(fw):
    p = answered(fw, status=b'error', msg=b'Nope')
    assert p.top.state == K_ERROR and p.top.note == b'Nope' and p.drawn == 2
    p.click(0)
    assert p.top.state == K_LOAD


def test_a_malformed_reply_is_an_error_naming_the_app(fw):
    p = answered(fw, raw=b'nonsense')
    assert p.top.state == K_ERROR and p.top.note == b"Foo didn't answer"


def test_a_reply_to_another_request_is_dropped(fw):
    p = Page(fw)
    p.answer(id=p.req.id + 1, rows=[item(1)])
    assert p.top.state == K_ERROR


def test_a_page_opened_after_a_sign_in_waits_for_an_app_that_starts_again(fw):
    """A field's text is never sent twice; a list's request is."""
    p = answered(fw, rows=[PASSWORD])
    field(p, 0)
    p.answer(rows=[item(1, b'list')])
    p.ap.a[0].restart = 1
    p.click(0)
    p.answer(**NONE)
    assert p.top.state == K_WAIT and p.pg.again == p.world.ms + 500
    p.ap.a[0].restart = 0
    p.world.ms += 500
    p.tick()
    p.answer(rows=[item(2)])
    assert p.top.state == K_READY and p.cell(0, 2) == b'Row 2'


def test_no_socket_while_it_starts_waits(fw):
    p = Page(fw)
    p.world.ms += 500
    p.answer(fail=SPOT_NOSOCK, raw=b'')
    assert p.top.state == K_WAIT and p.pg.again == p.world.ms + 500


def test_no_socket_long_after_says_so_and_retry_restarts_it(fw):
    p = Page(fw)
    p.world.ms += 20000
    p.answer(fail=SPOT_NOSOCK, raw=b'')
    assert p.top.state == K_ERROR and p.top.nosock == 1 and p.top.note == b"Foo isn't running"
    p.click(0)
    assert p.ap.a[0].restart == 1 and p.top.state == K_LOAD
    assert p.world.of('system')[-1] == (b'kill 1234 2>/dev/null || rm -f /tmp/q2-foo',)


def test_retry_starts_a_stopped_app_once_its_loop_is_gone(fw):
    """docs/internals.md: the page waits as for a start, and the app starts again once the pid file is gone."""
    p = Page(fw)
    p.world.ms += 20000
    p.answer(fail=SPOT_NOSOCK, raw=b'')
    p.click(0)
    start = (b'Q2_APP_DIR=/mnt/mmc/.foo /bin/sh /mnt/mmc/.foo/run',)
    addon_poll(fw, p.world)
    p.answer(fail=SPOT_NOSOCK, raw=b'')
    assert p.top.state == K_WAIT and p.world.of('system').count(start) == 1  # its first start, no second yet
    del p.world.files[b'/tmp/q2-foo']
    addon_poll(fw, p.world)
    addon_poll(fw, p.world)
    assert p.world.of('system').count(start) == 2 and p.ap.a[0].launched == 1


def test_retry_after_an_app_s_own_error_asks_again_and_stops_nothing(fw):
    p = answered(fw, status=b'error', msg=b'No connection')
    ran = p.world.of('system')
    p.click(0)
    assert p.top.state == K_LOAD and p.request().endswith(b'\tmenu\n') and p.world.of('system') == ran and not p.ap.a[0].restart


def test_a_slow_start_offers_to_stop_it(fw):
    p = Page(fw)
    p.world.ms += 2999  # since is now | 1
    p.tick()
    assert p.top.slow == 0
    p.world.ms += 2
    p.tick()
    assert p.top.slow == 1 and p.drawn == 1
    p.click(0)
    assert p.toasts == [b'Foo stopped'] and p.backs == 1


def test_a_stop_on_an_error_page_is_its_second_row(fw):
    p = answered(fw, status=b'error')
    p.click(1)
    assert p.backs == 1 and p.ap.a[0].launched == 0


NOSTOP = b'name=Foo\nstop=0\n'


def test_stop_0_keeps_a_slow_load_to_its_loading_page(fw):
    p = Page(fw, NOSTOP)
    p.world.ms += 3001
    p.tick()
    assert p.top.slow == 0 and p.drawn == 0 and p.top.state == K_LOAD


def test_stop_0_ends_an_error_page_in_cancel_which_leaves_the_page_the_app_running(fw):
    p = Page(fw, NOSTOP)
    texts: list = []
    fw.mock('widget_set_text_utf8', lambda w, t, *_: texts.append(C.string_at(t)))
    p.answer(status=b'error', msg=b'Nope')
    assert p.top.state == K_ERROR and p.drawn == 2
    assert texts[-2:] == [b'Retry', b'Cancel'] and b'Stop Foo' not in texts
    p.click(1)
    assert p.backs == 1 and p.ap.a[0].launched == 1 and p.toasts == []
    assert not [c for c in p.world.of('system') if c[0].startswith(b'kill')]


def test_stop_0_keeps_a_slow_start_to_its_waiting_page(fw):
    p = Page(fw, NOSTOP)
    p.world.ms += 500
    p.answer(fail=SPOT_NOSOCK, raw=b'')
    assert p.top.state == K_WAIT
    p.world.ms += 3001
    p.tick()
    assert p.top.slow == 0 and p.drawn == 0 and p.top.state == K_WAIT


@pytest.mark.parametrize('leave', [lambda p: p.click(1), lambda p: p.back()], ids=['cancel', 'return'])
def test_cancel_gives_the_same_result_as_return(fw, leave):
    p = Page(fw, NOSTOP)
    p.answer(status=b'error')
    leave(p)
    assert (p.backs, p.pg.depth, p.ap.a[0].launched, p.toasts) == (1, 1, 1, [])


def test_cancel_on_a_deeper_levels_error_goes_back_to_the_level_below(fw):
    p = Page(fw, NOSTOP)
    p.answer(rows=[item(1, b'list')])
    p.click(0)
    p.answer(status=b'error')
    p.click(1)
    assert p.pg.depth == 1 and p.backs == 0 and p.request().endswith(b'\tmenu\n')


def test_stop_0_still_offers_cancel_on_an_app_that_isnt_running(fw):
    p = Page(fw, NOSTOP)
    p.ap.a[0].launched = 0
    del p.world.files[b'/tmp/q2-foo']
    p.answer(status=b'error')
    assert p.drawn == 2


def art_path(uri, ctx):
    return b'/tmp/q2-foo.art/%08x.jpg' % fnv1a(uri + b'\t' + ctx)


def jpeg(w=64, h=64):
    """A baseline JPEG's start: the SOI and its frame header, all that picture_size reads."""
    return b'\xff\xd8\xff\xc0\x00\x11\x08' + struct.pack('>HH', h, w) + bytes(16)


@pytest.mark.parametrize('cover,kind,art', [
    (None, b'action', 0), (art_path(b'op0', b'x'), b'action', 0), (art_path(b'op1', b''), b'action', 1),
    (art_path(b'op0', b'c'), b'action', 1), (art_path(b'op0', b'c'), b'progress', 0)])
def test_a_cover_for_any_row_draws_the_list_with_covers(fw, cover, kind, art):
    """addon.c art_rows: a row's cover, keyed by its URI, a tab and its context, draws the list with
    covers; no file, another key, or a progress row in the list keeps the plain rows."""
    p = Page(fw)
    if cover:
        p.world.files[cover] = jpeg()
    p.answer(rows=[item(0, ctx=b'c'), item(1, kind)])
    assert p.top.art == art


@pytest.mark.parametrize('data,art', [
    (jpeg(128, 128), 1), (jpeg(129, 64), 0), (jpeg(64, 129), 0), (jpeg(0, 64), 0), (jpeg(64, 0), 0), (b'', 0), (b'not a picture' * 4, 0)])
def test_a_cover_over_128_px_or_of_no_known_size_is_none(fw, data, art):
    """addon.c art_file: the header's size decides, read before the list is drawn, not decoded."""
    p = Page(fw)
    p.world.files[art_path(b'op0', b'')] = data
    p.answer(rows=[item(0)])
    assert p.top.art == art


def test_a_cover_list_reads_each_header_once_including_appended_rows(fw):
    """The URI table fills before the first page ends. Later rows still need their own image
    or none, even across a bitmap word boundary and on the page replacing Loading."""
    p = Page(fw)
    paths = [art_path(b'op%d' % i, b'') for i in range(ADDON_ROWS + 3)]
    for path in paths:
        p.world.files[path] = jpeg()
    del p.world.files[paths[31]]
    p.world.files[paths[-2]] = jpeg(129, 64)
    opened = []
    fw.mock('fw_fopen', lambda path, mode, *_: opened.append(C.string_at(path)) or p.world.fopen(path, mode))
    names = unloads(fw)
    p.answer(msg=b'pages', cursor=b'next', rows=rows_of(0, ADDON_ROWS))
    p.answer(msg=b'pages', rows=rows_of(ADDON_ROWS, 3))
    assert [path for path in opened if b'.art/' in path] == paths
    assert names == [b'file://' + path for path in paths if path not in (paths[31], paths[-2])]


def test_a_uris_escapes_are_undone_before_the_key(fw):
    """addon.c art_file hashes the field as spot_reply left it: the app's value, not its wire form."""
    p = Page(fw)
    p.world.files[art_path(b'a%b', b'')] = jpeg()
    p.answer(rows=[(b'action', b'a%25b', b'One', b'', b'', b'')])
    assert p.top.art == 1


def unloads(fw):
    """Each image_manager_unload_bitmap_by_name's name, read as it is called (art_row's is on the stack)."""
    names = []
    fw.mock('image_manager_unload_bitmap_by_name', lambda _, name, *__: names.append(C.string_at(name)) or 0)
    return names


def test_a_rows_bitmap_is_let_go_before_its_image_and_at_the_level_end(fw):
    """addon.c art_row and drop: a file changed since decodes again; closing the page keeps none of its bitmaps,
    the file gone by then or not."""
    p = Page(fw)
    names = unloads(fw)
    C.c_int.from_address(p.view + W_H).value = 390
    url = b'file://' + art_path(b'op0', b'')
    p.world.files[url[7:]] = jpeg()
    p.answer(rows=[item(0), item(1, b'list')])
    assert names == [url]
    del p.world.files[url[7:]], names[:]
    fw.fn('addon__closed', C.c_int, C.c_void_p, C.c_void_p)(p.pg.page, None)
    assert names == [url, b'file://' + art_path(b'op1', b'')]


def scrolled(fw, count):
    """A list of count rows with a cover each, 390 px high (five 78 px rows); its unload names; a row's URL."""
    p = Page(fw)
    names = unloads(fw)
    C.c_int.from_address(p.view + W_H).value = 390
    for k in range(count):
        p.world.files[art_path(b'op%d' % k, b'')] = jpeg()
    p.answer(rows=[item(k) for k in range(count)])
    del names[:]
    return p, names, lambda k: b'file://' + art_path(b'op%d' % k, b'')


def test_scrolling_past_the_window_unloads_the_rows_left_behind(fw):
    """addon.c art_window: at most ART_KEEP rows' covers stay decoded around the yoffset; those left behind go,
    those within stay, and a row scrolled back keeps its image's name, to decode again when it paints."""
    p, names, url = scrolled(fw, 50)
    assert (p.pg.art_lo, p.pg.art_hi) == (0, 6)  # the rows in view and the one past, from the draw
    set_images = len(fw.calls('image_base_set_image'))
    p.y = 30 * 78
    p.tick()
    assert (p.pg.art_lo, p.pg.art_hi) == (20, 36) and names == [url(k) for k in range(20)]
    del names[:]
    p.y = 0  # back: rows 24.. of the old range leave, 20 to 23 stay
    p.tick()
    assert (p.pg.art_lo, p.pg.art_hi) == (0, 24) and names == [url(k) for k in range(24, 36)]
    assert len(fw.calls('image_base_set_image')) == set_images  # the rows keep their names, nothing rebuilt


def test_a_fling_past_the_window_leaves_nothing_decoded_behind(fw):
    """addon.c art_window: rows crossed in one tick, further than the window, are in the range and unloaded."""
    p, names, url = scrolled(fw, 50)
    p.y = 44 * 78  # 44 rows on, past the old range (0, 5) and past the window it left
    p.tick()
    assert (p.pg.art_lo, p.pg.art_hi) == (26, 50) and names == [url(k) for k in range(26)]


def test_a_drag_past_the_top_names_no_row_before_the_first(fw):
    """addon.c art_window: stock's rubber band reads a negative yoffset; art_url of row -1 would read before pg.f."""
    p, names, url = scrolled(fw, 50)
    for y in (-100, -390, -1000):
        p.y = y
        p.tick()
        assert (p.pg.art_lo, p.pg.art_hi) == (0, 6) and names == []


def test_leaving_within_a_tick_counts_the_rows_painted_since(fw):
    """addon.c drop: a list left before the next tick lets go of the rows a scroll painted since the last one."""
    p, names, url = scrolled(fw, 50)
    p.y = 30 * 78  # no tick before the close
    fw.fn('addon__closed', C.c_int, C.c_void_p, C.c_void_p)(p.pg.page, None)
    assert sorted(names) == sorted(url(k) for k in range(36)) and (p.pg.art_lo, p.pg.art_hi) == (0, 0)


def test_drop_unloads_only_the_range(fw):
    """addon.c drop: only the rows that may be decoded, with no dependence on art and no file read."""
    p, names, url = scrolled(fw, 50)
    p.y = 30 * 78
    p.tick()
    del names[:]
    p.top.art = 0
    del p.world.files[art_path(b'op0', b'')]
    fw.fn('addon__closed', C.c_int, C.c_void_p, C.c_void_p)(p.pg.page, None)
    assert names == [url(k) for k in range(20, 36)] and (p.pg.art_lo, p.pg.art_hi) == (0, 0)


def test_a_list_under_the_window_never_unloads(fw):
    p, names, url = scrolled(fw, 20)
    for row in (5, 15, 0):
        p.y = row * 78
        p.tick()
    assert not names


def test_a_later_pages_progress_row_draws_its_bar_in_a_cover_list(fw):
    """addon.c row: the art branch is the page's, the progress bar the row's."""
    p = Page(fw)
    p.world.files[art_path(b'op0', b'')] = jpeg()
    p.answer(rows=[item(0)], msg=b'pages', cursor=b'c1')
    created = []
    fw.mock('widget_factory_create_widget', lambda *a: created.append(C.string_at(a[1])) or block(fw, size=64))
    p.answer(rows=[(b'progress', b'u', b't', b's', b'', b'500')], msg=b'ok')
    assert p.top.art == 1 and created == [b'view']


def test_a_more_row_under_a_section_is_named_for_the_section(fw):
    """addon.c go: the level a section's More… pushes shows the section's plain name, not its position."""
    p = sections(fw)
    p.answer(rows=[item(0)], cursor=b'c1')
    assert p.top.title == b'S0 1/3'
    p.click(1)
    assert p.top.title == b'S0' and p.pg.depth == 2


def test_a_section_s_more_keeps_the_section_s_context(fw):
    p = answered(fw, msg=b'sections', rows=[(b'list', b'home', b'Home', b'', b'a b', b''), (b'list', b'b', b'B', b'', b'', b'')])
    assert p.request().endswith(b'\thome\ta b\n')
    p.answer(rows=[item(0)], cursor=b'c1')
    p.click(1)
    assert p.request().endswith(b'\thome\ta b\tc1\n')


@pytest.mark.parametrize('kind,sel', [(b'search', 2), (b'sort', 2), (b'action', 1)])
def test_a_next_window_selects_the_first_content_row(fw, kind, sel):
    """addon.c page_to: past Previous page, and past a Search or Sort row left as a row (here a sole one), as the
    reply has."""
    p = answered(fw, rows=[(kind, b'op', b'Row', b'', b'', b'')])
    fw.fn('addon__page_to', None, C.c_void_p, C.c_char_p, C.c_int)(C.addressof(p.top), b'c', 1)
    assert p.top.sel == sel


def test_a_claimed_swipe_stops_the_lists_fling(fw):
    """addon.c swipe, as pull_event: the claim stops a scroll still animating the rows it took."""
    p = sections(fw)
    p.answer(rows=[item(0)])
    scroll_view = C.create_string_buffer(b'scroll_view')
    fw.mock('widget_get_type', lambda *_: C.addressof(scroll_view))
    C.c_byte.from_address(p.view + O['VIEW_VERTICAL']).value = 1
    C.c_int.from_address(p.view + W_H).value = 390
    C.c_void_p.from_address(p.view + O['VIEW_ANIMATOR']).value = block(fw, size=16)
    touch(p, 'EVT_POINTER_DOWN', 200, 100)
    touch(p, 'EVT_POINTER_MOVE_BEFORE', 150, 100)
    assert len(fw.calls('widget_animator_pause')) == 1 and len(fw.calls('widget_animator_destroy')) == 1


def test_a_swipe_redecides_covers_for_the_section_it_opens(fw):
    """addon.c sec_open: lv_t.art is the drawn list's, so a section (each calloc'd level) starts without one and
    the outgoing section's covers are let go before the level is replaced."""
    p = sections(fw)
    fw.mock('pointer_event_init', lambda *_: 0)
    fw.mock('widget_dispatch_event_to_target_recursive', lambda *_: 0)
    names = unloads(fw)
    C.c_int.from_address(p.view + W_H).value = 390
    url = b'file://' + art_path(b'op0', b'')
    p.world.files[url[7:]] = jpeg()
    p.answer(rows=[item(0)])
    assert p.top.art == 1
    del names[:]
    swipe(p, -100)
    assert p.pg.cur == 1 and p.top.art == 0 and names == [url]
    p.answer(rows=[item(1)])  # no cover in this one
    assert p.top.art == 0
    swipe(p, 100)
    assert p.pg.cur == 0 and p.top.art == 0
    p.answer(rows=[item(0)])  # back to the covered one, decided again
    assert p.top.art == 1


NEXT = (b'page', b'next', b'Next page', b'', b'c200', b'')


def windowed(fw):
    """A level whose list (op1, its own argument ctx) is on show, as a window's page row presses."""
    p = answered(fw, rows=[item(1, b'list', b'ctx')])
    p.click(0)
    return p


def selects(fw):
    """Each _ringnav_index ringnav_select has written."""
    sel = []
    fw.mock('widget_set_prop_int', lambda _, key, v, *__: sel.append(v) if C.string_at(key) == b'_ringnav_index' else 0)
    return sel


@pytest.mark.parametrize('uri', [b'next', b'prev'])
def test_a_failed_window_selects_retry(fw, uri):
    """addon.c show: an error page selects its Retry, not the row the window would have selected (its Stop)."""
    p = windowed(fw)
    p.answer(rows=[item(2), (b'page', uri, b'Page', b'', b'c200', b'')])
    sel = selects(fw)
    p.click(1)
    p.sel = 7  # ringnav's prop only writes a change
    p.answer(status=b'error')
    assert p.top.state == K_ERROR and sel[-1] == 0


def test_an_empty_context_asks_for_the_lists_start(fw):
    """addon.c page_to: a Previous page back to the first window sends no cursor, not an empty last argument."""
    p = windowed(fw)
    p.answer(rows=[item(2), (b'page', b'prev', b'Previous page', b'', b'', b'')])
    p.click(1)
    assert p.request().endswith(b'\top1\tctx\n') and p.top.base == 4


def test_a_reload_asks_for_the_window_on_show(fw):
    """addon.c page_to replaces the level's arguments, so Back from a deeper level returns to this window."""
    p = windowed(fw)
    p.answer(rows=[item(2), NEXT])
    p.click(1)
    p.answer(rows=[item(3, b'list')])
    p.click(0)
    p.answer(rows=[item(4)])
    p.back()
    assert p.top.state == K_LOAD and p.request().endswith(b'\top1\tctx\tc200\n')


def test_a_press_with_a_page_in_flight_asks_for_the_window(fw):
    """addon.c page_to: the next page's request is cancelled and the new window's asked for in its place."""
    p = windowed(fw)
    p.answer(msg=b'pages', cursor=b'c1', rows=[item(2), NEXT])
    assert p.pg.paging == 1 and p.request().endswith(b'\top1\tctx\tc1\n')
    p.click(1)
    assert p.pg.paging == 0 and p.request().endswith(b'\top1\tctx\tc200\n') and p.top.id == p.req.id
    p.answer(rows=[item(3), item(4)])
    assert p.top.state == K_READY and p.top.n == 2 and p.cell(0, 2) == b'Row 3'


def test_a_page_row_in_a_list_with_covers_is_as_high_as_its_rows(fw):
    """addon.c row: a page row takes art_row's path, a plain row's height under the cover's, as the trailing row."""
    p = Page(fw)
    p.world.files[art_path(b'op0', b'')] = jpeg()
    moved, images = [], []
    fw.mock('widget_move_resize', lambda _, x, y, w, h, *__: moved.append((x, y, w, h)) or 0)
    fw.mock('image_create', lambda *_: images.append(1) or 0)
    p.answer(rows=[item(0), NEXT])
    plain = fw.fn('page_h', C.c_int, C.c_int)(64)
    assert p.top.art == 1 and (0, 0, 375, 78) in moved and (0, 78, 375, plain) in moved and len(images) == 1


def test_a_row_without_a_cover_is_plain_unless_a_row_of_its_uri_has_one(fw):
    """addon.c art_tall: a song whose cover is missing keeps the cover's room, as a row of its uri has one; a row
    of another uri (an info line, an action) is a plain row's height, and the rows under it move up."""
    p = Page(fw)
    p.world.files[art_path(b'song', b'1')] = jpeg()
    moved = []
    fw.mock('widget_move_resize', lambda _, x, y, w, h, *__: moved.append((x, y, w, h)) or 0)
    p.answer(rows=[(b'action', b'song', b'One', b'sub', b'1', b''), (b'info', b'', b'Artists', b'sub', b'', b''),
                   (b'action', b'song', b'Two', b'sub', b'2', b''), (b'action', b'save', b'Save', b'sub', b'', b'')])
    plain = fw.fn('page_h', C.c_int, C.c_int)(64)
    rows = [m for m in moved if m[0] == 0 and m[2] == 375]
    assert rows == [(0, 0, 375, 78), (0, 78, 375, plain), (0, 78 + plain, 375, 78), (0, 156 + plain, 375, plain)]


def test_more_is_a_level_of_its_own_at_the_newest_cursor(fw):
    p = answered(fw, rows=[item(1, b'list', b'x')])
    p.click(0)
    p.answer(cursor=b'c1', rows=[item(2)])
    p.click(1)
    assert p.pg.depth == 3 and p.top.op == b'op1' and p.top.args == b'\tx\tc1' and p.top.base == 2
    p.answer(cursor=b'c2', rows=[item(3)])
    p.click(1)
    assert p.top.args == b'\tx\tc2'


def rows_of(start, count):
    return [item(k) for k in range(start, start + count)]


def test_pages_are_followed_and_appended_up_to_their_limit(fw):
    p = answered(fw, msg=b'pages', cursor=b'c0', rows=rows_of(0, ADDON_ROWS))
    for page in range(1, ADDON_PAGES):
        assert p.pg.paging == 1 and p.request().endswith(b'\tmenu\tc%d\n' % (page - 1))
        p.answer(msg=b'pages', cursor=b'c%d' % page, rows=rows_of(page * ADDON_ROWS, ADDON_ROWS))
    assert p.pg.paging == 0 and p.pg.pages == ADDON_PAGES and p.top.n == ADDON_PAGES * ADDON_ROWS
    assert p.cell(0, 1) == b'op0' and p.cell(499, 1) == b'op499'
    assert not (p.req.running or p.req.done)  # the list ends at More…


def test_a_failed_page_keeps_the_rows_and_their_more(fw):
    p = answered(fw, msg=b'pages', cursor=b'c0', rows=rows_of(0, 2))
    p.answer(status=b'error')
    assert p.top.state == K_READY and p.top.n == 2 and p.pg.paging == 0 and p.pg.f[3] == b'c0'


def test_loading_does_nothing_and_a_press_on_it_is_dropped(fw):
    p = answered(fw, msg=b'pages', cursor=b'c0', rows=rows_of(0, 2))
    p.press(2)
    assert p.pg.go == 0


def test_a_list_without_pages_keeps_more(fw):
    p = answered(fw, msg=b'', cursor=b'c0', rows=rows_of(0, 2))
    assert p.pg.paging == 0 and p.drawn == 3


SEARCH = (b'search', b'', b'Search', b'', b'', b'')


def answered(fw, **reply):
    p = Page(fw)
    p.answer(**reply)
    return p


def live(fw, rows, covers=()):
    p = Page(fw)
    fw.mock('window_manager_get_top_window', lambda *_: p.page)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    for cover in covers:
        p.world.files[cover] = jpeg()
    p.answer(msg=b'refresh', rows=rows)
    return p


def test_an_action_on_a_live_level_keeps_it_shown_until_the_new_rows_are_drawn(fw):
    """A choice page (refresh): no Loading… page between the press and the new rows. Selected moving from one row
    to another changes which rows have a detail, so the list is drawn again (same_rows), its row kept selected."""
    rows = [row_of(b'a', b'One', b'Selected', kind=b'action'), row_of(b'b', b'Two', b'', kind=b'action')]
    p = live(fw, rows)
    p.sel = 1  # the cursor on the row pressed, as the wheel or a tap leaves it
    p.click(1)
    p.answer()  # the action's reply: no message, so no toast
    assert p.top.state == K_READY and not p.toasts  # still shown: no Loading… page
    assert p.request().endswith(b'\tmenu\n')  # the level asked again at once, not after ADDON_LIVE_MS
    drawn = len(fw.calls('list_item_create'))
    p.answer(msg=b'refresh', rows=[row_of(b'a', b'One', b'', kind=b'action'), row_of(b'b', b'Two', b'Selected', kind=b'action')])
    assert p.top.state == K_READY and p.cell(1, 3) == b'Selected' and p.cell(0, 3) == b''
    assert len(fw.calls('list_item_create')) == drawn + 2 and p.top.sel == 1  # drawn again from the reply, not Loading…


def test_an_action_on_a_live_level_whose_rows_keep_their_shape_writes_them_in_place(fw):
    """Only texts changed (each row keeps a detail): written in place, no row drawn again."""
    rows = [row_of(b'a', b'One', b'Selected', kind=b'action'), row_of(b'b', b'Two', b'-', kind=b'action')]
    p = live(fw, rows)
    drawn = len(fw.calls('list_item_create'))
    p.click(1)
    p.answer()
    p.answer(msg=b'refresh', rows=[row_of(b'a', b'One', b'-', kind=b'action'), row_of(b'b', b'Two', b'Selected', kind=b'action')])
    assert len(fw.calls('list_item_create')) == drawn and p.cell(1, 3) == b'Selected' and p.cell(0, 3) == b'-'


def test_a_press_while_a_live_level_is_asked_again_takes_its_place(fw):
    """The level stays pressable while it is asked again: a second action cancels that request and is sent; its
    reply is taken as the action's, and the level is asked again after it."""
    rows = [row_of(b'a', b'One', b'', kind=b'action'), row_of(b'b', b'Two', b'', kind=b'action')]
    p = live(fw, rows)
    p.click(0)
    p.answer()
    assert p.request().endswith(b'\tmenu\n') and p.pg.act == 0  # the level asked again, not answered yet
    p.click(1)
    assert p.request().endswith(b'\tb\n') and p.pg.act == 1  # the second action in its place
    p.answer(msg=b'Done')
    assert p.toasts == [b'Done'] and p.request().endswith(b'\tmenu\n') and p.top.state == K_READY


def test_an_action_on_a_live_level_that_fails_reloads_it_as_before(fw):
    p = live(fw, [row_of(b'a', b'One', b'', kind=b'action')])
    p.click(0)
    p.answer(status=b'error')
    assert p.top.state == K_LOAD and p.toasts == [b"Foo didn't answer"]  # as before: asked again from Loading…


def test_a_failed_ask_after_an_action_on_a_live_level_keeps_the_pressed_row(fw):
    """Its Retry comes back on the row pressed, as the reload after an action does."""
    p = live(fw, [row_of(b'a', b'One', b'', kind=b'action'), row_of(b'b', b'Two', b'', kind=b'action')])
    p.sel = 1
    p.click(1)
    p.answer()
    p.answer(status=b'error')
    assert p.top.state == K_ERROR and p.top.sel == 1


def test_a_return_under_an_actions_toast_leaves_the_new_tops_request_alone(fw):
    """The toast runs the UI's loop, so the level can be popped under it: the level below's request stands."""
    p = live(fw, [item(1, b'list')])
    p.click(0)
    p.answer(msg=b'refresh', rows=[row_of(b'a', b'One', b'', kind=b'action')])
    p.click(0)
    fw.mock('navigator_to_with_context', lambda *_: p.back())
    p.answer(msg=b'Done')
    assert p.pg.depth == 1 and p.top.id == p.req.id and p.request().endswith(b'\tmenu\n')


def test_a_live_level_asks_again_on_its_time(fw):
    p = live(fw, rows_of(0, 1))
    assert p.top.live == 1 and p.pg.again == p.world.ms + 2000
    p.world.ms += 1999
    p.tick()
    assert not p.req.done and not p.req.running
    p.world.ms += 1
    p.tick()
    assert p.req.running == 1 and p.request().endswith(b'\tmenu\n')


def test_a_live_level_waits_for_a_slow_answer_and_asks_nothing_while_its_box_is_typed_in(fw):
    p = live(fw, [SEARCH, *rows_of(0, 1)])
    p.world.ms += 2000
    p.tick()
    asked = p.req.id
    for _ in range(3):
        p.world.ms += 2000
        p.tick()
    assert p.req.id == asked  # an app may hold a request up to ADDON_WAIT_MS
    p.answer(msg=b'refresh', rows=[SEARCH, *rows_of(5, 1)])
    assert p.cell(1, 1) == b'op5'
    tap_find(p)
    box = p.pg.edit
    p.world.ms += 5000
    p.tick()
    assert p.pg.edit == box and p.req.id == asked


@pytest.mark.parametrize('how', ['search icon', 'field row'])
def test_a_search_box_opened_while_a_live_refresh_is_out_keeps_its_page(fw, how):
    p = live(fw, [SEARCH, USER, *rows_of(0, 1)])  # the search row is the title bar's icon, so USER is row 0
    p.world.ms += 2000
    p.tick()
    assert p.req.running == 1
    if how == 'search icon':
        tap_find(p)
    else:
        box = edit_box(fw)
        p.click(0)
        assert p.pg.edit == box and p.pg.field == 1
    assert p.pg.edit and p.req.running == 0  # the refresh is cancelled: its reply would take the box down
    fw.fn('addon__search_left', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    assert p.pg.view and not p.pg.edit
    p.world.ms += 2000
    p.tick()
    assert p.request().endswith(b'\tmenu\n')  # the live level asks again once its box has closed


@pytest.mark.parametrize('how', ['search icon', 'field row'])
@pytest.mark.parametrize('out', ['next page', 'action'])
def test_a_search_box_opened_over_a_next_page_or_an_action_lets_it_finish(fw, out, how):
    p = Page(fw)
    p.answer(msg=b'pages' if out == 'next page' else b'', cursor=b'c0' if out == 'next page' else b'',
             rows=[SEARCH, USER, *rows_of(0, 2)])  # the search row is the title bar's icon, so USER is row 0
    if out == 'action':
        p.click(1)
    asked = p.req.id
    assert p.req.running == 1 and (p.pg.paging, p.pg.act) == ((1, 0) if out == 'next page' else (0, 1))
    if how == 'search icon':
        tap_find(p)
    else:
        box = edit_box(fw)
        p.click(0)
        assert p.pg.edit == box and p.pg.field == 1
    assert p.req.running == 1 and p.req.id == asked
    if out == 'action':
        p.answer(msg=b'Added')
        assert p.toasts == [b'Added'] and p.pg.act == 0
        return
    p.answer(rows=rows_of(2, 2))
    assert p.pg.edit and not p.pg.paging  # the rows wait under the box
    fw.fn('addon__search_left', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    assert p.pg.view and [p.cell(i, 1) for i in range(1, p.top.n)] == [b'op0', b'op1', b'op2', b'op3']


@pytest.mark.parametrize('level', ['refresh', ''])
@pytest.mark.parametrize('reply', [dict(msg=b'Added'), {}, dict(status=b'error', msg=b'Refused'), dict(fail=SPOT_NOSOCK)])
def test_an_actions_reply_leaves_the_search_box_open(fw, level, reply):
    """The level's new rows are asked for once the box has closed."""
    p = live(fw, [SEARCH, *rows_of(0, 2)])
    p.top.live = bool(level)
    p.click(0)
    tap_find(p)
    box = p.pg.edit
    p.answer(**reply)
    p.world.ms += 5000
    p.tick()
    assert p.pg.edit == box and not p.req.running and len(p.toasts) == bool(reply)
    fw.fn('addon__search_left', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    assert p.pg.view and p.cell(0, 1) == b'op0'
    p.tick()
    assert p.request().endswith(b'\tmenu\n')
    p.answer(msg=level.encode(), rows=[SEARCH, *rows_of(5, 2)])
    assert p.cell(0, 1) == b'op5' and p.top.live == bool(level)


def test_a_refresh_with_the_same_rows_draws_nothing(fw):
    p = live(fw, rows_of(0, 2))
    drawn = len(fw.calls('list_item_create'))
    p.world.ms += 2000
    p.tick()
    p.answer(msg=b'refresh', rows=rows_of(0, 2))
    assert len(fw.calls('list_item_create')) == drawn and p.cell(1, 1) == b'op1'


def test_a_refresh_with_new_rows_keeps_the_selection(fw):
    p = live(fw, rows_of(0, 2))
    p.sel = 1
    p.world.ms += 2000
    p.tick()
    p.answer(msg=b'refresh', rows=rows_of(5, 3))
    assert p.top.n == 3 and p.top.sel == 1 and p.cell(2, 1) == b'op7'


def test_a_failed_refresh_shows_the_error(fw):
    p = live(fw, rows_of(0, 2))
    p.world.ms += 2000
    p.tick()
    p.answer(status=b'error')
    assert p.top.state == K_ERROR and p.top.live == 1


def fire(p):
    """The page's next timer pass: a queued click's go(), if it is still queued."""
    if p.pg.go:
        p.fw.fn('addon__go', C.c_int, C.c_void_p)(None)


def queued(p, row, **reply):
    """A click on row of a live level's five, then, in the same timer pass and first, its refresh."""
    p.world.ms += 2000
    p.tick()
    p.press(row)
    p.answer(**reply)
    fire(p)


@pytest.mark.parametrize('rows', [rows_of(0, 1), rows_of(5, 5)])
def test_a_refresh_with_new_rows_drops_a_click_on_its_old_ones(fw, rows):
    p = live(fw, rows_of(0, 5))
    queued(p, 4, msg=b'refresh', rows=rows)
    assert p.pg.go == 0 and not p.req.running  # neither op4 nor what row 4 holds now (op9) was asked


def test_an_error_page_drops_a_click_on_the_rows_before_it(fw):
    p = live(fw, rows_of(0, 5))
    queued(p, 1, status=b'error')
    # Row 1 is now [Retry, Stop]'s Stop: the click doesn't end the app
    assert p.top.state == K_ERROR and p.pg.go == 0
    assert b'Foo stopped' not in p.toasts and p.backs == 0 and p.ap.a[0].launched == 1


def test_a_refresh_with_the_same_rows_keeps_the_click(fw):
    p = live(fw, rows_of(0, 5))
    queued(p, 4, msg=b'refresh', rows=rows_of(0, 5))
    assert p.req.running and p.request().endswith(b'\top4\n')  # row 4's action


def test_a_refresh_with_new_texts_in_the_same_rows_is_not_rebuilt_and_keeps_the_click(fw):
    """The same kinds, uris and contexts, only a title moved: written in place (relabel), not rebuilt."""
    p = live(fw, rows_of(0, 5))
    drawn = len(fw.calls('list_item_create'))
    moved = [*rows_of(0, 4), (b'action', b'op4', b'Row 4 moved', b'sub', b'', b'')]
    p.world.ms += 2000
    p.tick()
    p.press(4)
    p.answer(msg=b'refresh', rows=moved)
    assert len(fw.calls('list_item_create')) == drawn and p.cell(4, 2) == b'Row 4 moved'
    fire(p)
    assert p.req.running and p.request().endswith(b'\top4\n')


def row_of(uri, title=b'Row', detail=b'sub', kind=b'action', position=b'', ctx=b''):
    return (kind, uri, title, detail, ctx, position)


def row_walk(p, rows):
    """A live level's rows as a real child walk over mocked widgets: each its title and detail labels and, for
    a progress row, a bar. Returns the rows' items, their children, the texts written and the props set."""
    fw = p.fw
    kind_of = {True: block(fw, b'hscroll_label'), False: block(fw, b'view')}
    items, kids, texts = [], {}, {}
    for r in rows:
        item = block(fw, size=16)
        labels = [block(fw, size=16), block(fw, size=16)]
        texts[labels[0]], texts[labels[1]] = r[2], r[3]
        kids[item] = labels + ([block(fw, size=16)] if r[0] == b'progress' else [])
        items.append(item)
    kids[p.pg.view] = items
    bars = {c for item in items for c in kids[item][2:]}
    written, props = [], []
    def get_text(w, out, n, *_):
        C.memmove(out, texts[w] + b'\0', len(texts[w]) + 1)
    def set_text(w, s, *_):
        written.append((w, C.string_at(s)))
        texts[w] = C.string_at(s)
    def get_int(w, name, default, *_):
        return 1 if w in bars and C.string_at(name) == b'_pml' else p.sel if C.string_at(name) == b'_ringnav_index' else default
    fw.mock('widget_count_children', lambda w, *_: len(kids.get(w, ())))
    fw.mock('widget_get_child', lambda w, i, *_: kids[w][i])
    fw.mock('widget_get_type', lambda w, *_: kind_of[w in texts])
    fw.mock('widget_get_text_utf8', get_text)
    fw.mock('widget_set_text_utf8', set_text)
    fw.mock('widget_get_prop_int', get_int)
    fw.mock('widget_set_prop_int', lambda w, name, value, *_: props.append((w, C.string_at(name), value)))
    return items, kids, written, props


def refresh(p, rows, cursor=b''):
    p.world.ms += 2000
    p.tick()
    p.answer(msg=b'refresh', rows=rows, cursor=cursor)


def test_a_refresh_writes_only_the_labels_and_bars_that_changed(fw):
    """addon.c relabel: a changed title or detail is written and starts from its left, the row's rest untouched;
    a progress row's bar takes the new permille and repaints."""
    rows = [row_of(b'a', b'Same', b'same'), row_of(b'b', b'Old', b'same'), row_of(b'c', b'Same', b'old'), row_of(b'd', kind=b'progress', position=b'100')]
    p = live(fw, rows)
    drawn = len(fw.calls('list_item_create'))
    items, kids, written, props = row_walk(p, rows)
    bar = kids[items[3]][2]
    refresh(p, [rows[0], row_of(b'b', b'New', b'same'), row_of(b'c', b'Same', b'new'), row_of(b'd', kind=b'progress', position=b'420')])
    assert len(fw.calls('list_item_create')) == drawn
    assert written == [(kids[items[1]][0], b'New'), (kids[items[2]][1], b'new')]
    assert [(w, v) for w, name, v in props if name == b'xoffset'] == [(kids[items[1]][0], 0), (kids[items[2]][1], 0)]
    assert (bar, b'_pml', 420) in props and fw.calls('widget_invalidate_force')[-1][1][0] == bar


@pytest.mark.parametrize('selected,moved,cleared', [
    (1, row_of(b'b', b'New', b'sub'), True),   # the selected row's title
    (1, row_of(b'b', b'Old', b'new'), False),  # its detail only
    (0, row_of(b'b', b'New', b'sub'), False),  # another row's title
])
def test_a_refresh_restarts_the_selected_row_s_marquee_only_for_its_title(fw, st, selected, moved, cleared):
    """A new title on the marquee's row: marq_row cleared, so the next paint re-arms it (paint_selection)."""
    rows = [row_of(b'a', b'Same', b'sub'), row_of(b'b', b'Old', b'sub')]
    p = live(fw, rows)
    items, _, _, _ = row_walk(p, rows)
    marq = st('marq_row', C.c_void_p)
    marq.value = items[selected]
    refresh(p, [rows[0], moved])
    assert (marq.value is None) == cleared


@pytest.mark.parametrize('rows,cursor', [
    (rows_of(0, 2), b''),
    ([item(0, b'info'), *rows_of(1, 2)], b''),
    ([(b'action', b'opX', b'Row 0', b'sub', b'', b''), *rows_of(1, 2)], b''),
    ([item(0, ctx=b'c'), *rows_of(1, 2)], b''),
    ([(b'action', b'op0', b'Row 0', b'', b'', b''), *rows_of(1, 2)], b''),
    (rows_of(0, 3), b'c1'),
    ([SEARCH, *rows_of(0, 3)], b''),
])
def test_a_refresh_with_other_rows_is_rebuilt(fw, rows, cursor):
    """addon.c same_rows: a row's kind, uri or context, a detail going, More… appearing, or a first Search row
    now taken (take_find) each draw the list again."""
    p = live(fw, rows_of(0, 3))
    drawn = len(fw.calls('list_item_create'))
    refresh(p, rows, cursor)
    assert len(fw.calls('list_item_create')) > drawn


def test_a_refresh_compares_the_rows_after_a_taken_search(fw):
    """The first Search row is the title bar's icon: the rows compared are the ones under it."""
    p = live(fw, [SEARCH, *rows_of(0, 2)])
    assert p.top.find == 1 and p.top.n == 2
    drawn = len(fw.calls('list_item_create'))
    refresh(p, [SEARCH, item(0), (b'action', b'op1', b'Row 1 moved', b'sub', b'', b'')])
    assert p.top.find == 1 and len(fw.calls('list_item_create')) == drawn and p.cell(1, 2) == b'Row 1 moved'


def test_a_refresh_in_place_keeps_the_covers_and_a_new_cover_rebuilds(fw):
    """Written in place, the shown covers stay in the image manager (drop isn't run); one more cover draws the
    list again."""
    names = unloads(fw)
    p = live(fw, rows_of(0, 2), covers=[art_path(b'op0', b'')])
    drawn = len(fw.calls('list_item_create'))
    del names[:]
    refresh(p, [item(0), (b'action', b'op1', b'Row 1 moved', b'sub', b'', b'')])
    assert p.top.art == 1 and not names and len(fw.calls('list_item_create')) == drawn
    p.world.files[art_path(b'op1', b'')] = jpeg()
    refresh(p, [item(0), (b'action', b'op1', b'Row 1 again', b'sub', b'', b'')])
    assert p.top.art == 2 and len(fw.calls('list_item_create')) > drawn


def test_a_cover_that_comes_under_the_same_refresh_draws_the_list_again(fw):
    """addon.c got: the shown reply again is still counted for covers, a file written after the app answered."""
    p = live(fw, rows_of(0, 3))
    drawn = len(fw.calls('list_item_create'))
    p.world.files[art_path(b'op1', b'')] = jpeg()
    p.sel = 2
    refresh(p, rows_of(0, 3))
    assert p.top.art == 1 and len(fw.calls('list_item_create')) == drawn + 3 and p.top.sel == 2  # its row kept
    drawn += 3
    refresh(p, rows_of(0, 3))
    assert len(fw.calls('list_item_create')) == drawn  # as many covers as drawn: nothing
    del p.world.files[art_path(b'op1', b'')]
    refresh(p, rows_of(0, 3))
    assert p.top.art == 0 and len(fw.calls('list_item_create')) == drawn + 3  # and one that went


@pytest.mark.parametrize('how', ['not live', 'the search box open', 'pages appended'])
def test_the_same_reply_counts_covers_only_for_a_live_list_on_show_in_one_page(fw, how):
    p = live(fw, rows_of(0, 3)) if how != 'not live' else Page(fw)
    if how == 'not live':
        p.answer(rows=rows_of(0, 3))
    drawn = len(fw.calls('list_item_create'))
    p.world.files[art_path(b'op1', b'')] = jpeg()
    if how == 'the search box open':
        p.pg.view = None
    if how == 'pages appended':
        p.pg.pages = 2
    p.fw.fn('addon__fetch', None, C.POINTER(Lv))(p.pg.lv)  # asked again, whatever asks
    p.answer(msg=b'refresh' if how != 'not live' else b'', rows=rows_of(0, 3))
    assert p.top.art == 0 and len(fw.calls('list_item_create')) == drawn and p.top.state == K_READY


def test_a_search_box_s_redraw_stays_queued_over_a_refresh(fw):
    p = live(fw, rows_of(0, 5))
    p.world.ms += 2000
    p.tick()
    p.press(4)
    p.pg.next = 1  # G_SHOW: a search box's blur
    p.answer(msg=b'refresh', rows=rows_of(0, 1))
    assert p.pg.go != 0


def test_a_held_play_sends_a_rows_hold_op(fw):
    p = answered(fw, rows=[item(1, b'list', b'c', b'dl'), item(2), (b'progress', b'u', b't', b's', b'', b'500')])
    hold = fw.fn('addon_hold', C.c_int, C.c_void_p)
    p.sel = 0
    assert hold(p.page) == 1 and p.request().endswith(b'\tdl\tc\n')
    p.answer()
    p.answer(rows=[item(1, b'list', b'c', b'dl'), item(2), (b'progress', b'u', b't', b's', b'', b'500')])
    p.sel = 1
    assert hold(p.page) == 0
    p.sel = 2
    assert hold(p.page) == 0     # a progress row's position is its bar
    p.sel = 3
    assert hold(p.page) == 0
    assert hold(None) == 0


def test_play_pause_held_on_a_row_sends_its_op_from_the_button(fw):
    """docs/internals.md, addon_hold: the button's own hold (ringnav_keylong), which stock's then never gets."""
    p = answered(fw, rows=[item(1, b'list', b'c', b'dl'), item(2)])
    p.sel = 0
    fw.mock('window_manager_get_top_window', lambda *_: p.page)
    held = fw.fn('ringnav_keylong', C.c_int, C.c_void_p, C.c_void_p)
    assert held(None, key_event(O['KEY_PLAY'])) == 11 and p.request().endswith(b'\tdl\tc\n')  # RET_STOP
    assert not fw.calls('stock_keylong_trampoline')


def test_play_pause_held_while_a_level_loads_again_or_has_failed_sends_nothing(fw):
    """addon.c addon_hold: an action's reload keeps the rows of before, hold ops and all, under its Loading… and error
    pages."""
    p = answered(fw, rows=[item(1, hold=b'dl')])
    hold = fw.fn('addon_hold', C.c_int, C.c_void_p)
    p.click(0)
    p.answer()  # the action's reply: the level is asked again
    asked = p.req.id
    assert (p.top.state, p.top.n) == (K_LOAD, 1) and hold(p.page) == 0 and p.req.id == asked
    p.answer(status=b'error')
    assert (p.top.state, p.top.n) == (K_ERROR, 1) and hold(p.page) == 0 and p.req.id == asked


def test_play_pause_held_with_the_search_box_over_a_row_sends_nothing(fw):
    p = answered(fw, rows=[SEARCH, item(1, hold=b'dl')])
    tap_find(p)
    asked = p.req.id
    assert fw.fn('addon_hold', C.c_int, C.c_void_p)(p.page) == 0 and p.req.id == asked


def test_play_pause_held_on_covers_loading_again_sends_nothing_until_their_rows_are_back(fw):
    """addon.c addon_hold: after an action the covers stay up over the Loading… page, their centre a row of before."""
    from test_coverflow import CLASSIC, Cf, Ui, themed
    themed(fw, CLASSIC), Ui(fw), Deques(fw)  # stock's widgets and deques, so the covers' page opens
    p = Page(fw)
    fw.mock('window_create', lambda *_: block(fw, size=4096))  # a window of the covers' own
    fw.mock('window_manager_get_top_window', lambda *_: p.page)
    rows = [item(0, ctx=b'c', hold=b'dl'), item(1)]
    p.answer(msg=b'covers', rows=rows)
    covers, hold = fw.var('cf', Cf).page, fw.fn('addon_hold', C.c_int, C.c_void_p)
    assert covers != p.page and hold(covers) == 1 and p.request().endswith(b'\tdl\tc\n')
    p.answer()  # the action's reply: the level is asked again
    asked = p.req.id
    assert p.top.state == K_LOAD and hold(covers) == 0 and p.req.id == asked
    p.answer(msg=b'covers', rows=rows)
    assert hold(covers) == 1 and p.req.id != asked and p.request().endswith(b'\tdl\tc\n')


# A screen row: the app's binary over the whole screen, as a card game's row runs a game.
FOO_BIN, FOO_SOCK = b'/mnt/mmc/.foo/q2-foo', b'/tmp/q2-foo.input.sock'
SCREEN = (b'screen', b'file%25 1.mkv', b'A film', b'23 min left', b'films%09new', b'mark')
SEEN = (b'screen', b'file%25 1.mkv', b'A film', b'Watched', b'films%09new', b'mark')


@pytest.mark.parametrize('manifest, way, argv, handed', [
    (b'name=Foo\naudio=1\n', 0, [FOO_BIN, FOO_BIN, b'plughw:0,0'], 1),  # the sound, as an audio=1 game's
    (b'name=Foo\naudio=1\n', 1, [FOO_BIN, FOO_BIN, b'plug:bluealsa', b'40'], 1),
    (b'name=Foo\n', 0, [FOO_BIN, FOO_BIN], 0), (b'name=Foo\naudio=2\n', 0, [FOO_BIN, FOO_BIN], 0),
])
def test_a_screen_row_s_child_runs_the_app_s_binary_with_the_row_s_uri_and_context(fw, manifest, way, argv, handed):
    p = Page(fw, manifest)
    p.answer(rows=[item(1), SCREEN])
    fw.mock('mclGetOutputWay', lambda *_: way)
    fw.var('g_volume', C.c_ubyte).value = 40
    fw.mock('fw_fork', lambda *_: 0)  # the child
    env, calls = [], execl(fw)
    fw.mock('fw_setenv', lambda name, value, over, *_: env.append((C.string_at(name), C.string_at(value), over)) or 0)
    p.click(1)
    assert calls == [argv] and len(fw.calls('player_stop')) == handed and len(fw.calls('mclSetMute')) == (handed and not way)
    order = [n for n, _ in fw.calls()]
    assert not handed or order.index('player_stop') < order.index('fw_fork')  # handed over before the fork
    assert env[1][0] == b'Q2_POPUP' and env[2:] == [(b'Q2_URI', b'file% 1.mkv', 1), (b'Q2_CONTEXT', b'films\tnew', 1)]  # as sent, unescaped
    assert order.index('fw_setenv') > order.index('fw_close') and order.index('fw_execl') > len(order) - 1 - order[::-1].index('fw_setenv')


def test_a_screen_row_runs_as_a_game_does_its_page_left_as_it_was(fw):
    p = Page(fw, b'name=Foo\naudio=1\n')
    p.answer(rows=[item(1), SCREEN])
    g = CardGame(fw, world=p.world)
    asked, drawn = p.req.id, len(fw.calls('list_item_create'))
    p.click(1)
    gm = fw.var('addon__gm', Game)
    assert (gm.pid, gm.audio, gm.screen, gm.path) == (g.PID, 1, 1, FOO_SOCK) and fw.var('wheel_raw', C.c_int).value == 1
    assert fw.fn('addon_game_front', C.c_int)() == 1 and fw.fn('addon_game_audio', C.c_int)() == 1
    assert g.key(KEY_DOWN, CENTRE) == 1 and g.key(KEY_DOWN, O['KEY_PLAY']) == 1  # the sound's keys too
    assert g.sent == [(FOO_SOCK, b'k d 218'), (FOO_SOCK, b'k d %d' % O['KEY_PLAY'])]
    g.poll()
    g.poll(500)
    assert (p.top.state, p.top.n, p.pg.depth, p.req.id) == (K_READY, 2, 1, asked) and len(fw.calls('list_item_create')) == drawn
    assert g.key(KEY_DOWN, RETURN) == 1  # Return's hold ends it, as a game
    g.poll(701)
    assert g.kills() == [(g.PID, 15)]


def test_a_screen_row_with_empty_fields_sets_both_empty_and_is_asked_again(fw):
    p = answered(fw, rows=[(b'screen', b'', b'Resume', b'', b'', b'')])
    env = []
    fw.mock('fw_setenv', lambda name, value, over, *_: env.append((C.string_at(name), C.string_at(value), over)) or 0)
    calls = execl(fw)
    fw.mock('fw_fork', lambda *_: 0)  # the child
    p.click(0)
    assert env[2:] == [(b'Q2_URI', b'', 1), (b'Q2_CONTEXT', b'', 1)] and len(calls) == 1
    g = CardGame(fw, world=p.world)  # the parent's side
    p.click(0)
    assert fw.var('addon__gm', Game).screen == 1
    asked = p.req.id
    ended(g)
    assert p.req.id == asked + 1


def test_a_held_play_on_a_screen_row_still_sends_its_op(fw):
    p = answered(fw, rows=[SCREEN])
    assert fw.fn('addon_hold', C.c_int, C.c_void_p)(p.page) == 1
    assert p.request().endswith(b'\tmark\tfilms%09new\n') and p.pg.act == 1 and not fw.calls('fw_fork')


def ended(g, status=0):
    g.status, g.exited = status, True
    g.poll()
    assert g.on() == 0


def test_a_screen_run_s_end_asks_a_live_level_again_in_place(fw):
    p = live(fw, [item(1), SCREEN])
    g = CardGame(fw, world=p.world)
    p.sel = 1
    p.click(1)
    asked, drawn = p.req.id, len(fw.calls('list_item_create'))
    ended(g)
    assert p.top.state == K_READY and p.req.id == asked + 1 and p.request().endswith(b'\tmenu\n')  # at once, no Loading… page
    p.answer(msg=b'refresh', rows=[item(1), SEEN])
    assert p.cell(1, 3) == b'Watched' and len(fw.calls('list_item_create')) == drawn and p.top.sel == 1  # written in place


@pytest.mark.parametrize('row, manifest', [(1, b'name=Foo\n'), (None, b'name=Foo\ngame=1\nrow=games\n')], ids=['a screen run', 'a game'])
def test_a_live_level_is_not_asked_while_a_run_is_in_front(fw, row, manifest):
    """addon.c tick: nobody sees the page, and its app would list for the whole run. A game behind Now Playing is not
    in front: its app's page, opened from there, is asked as any."""
    p = Page(fw, manifest, opens=row is not None)
    fw.mock('window_manager_get_top_window', lambda *_: p.page)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    g = CardGame(fw, world=p.world)
    if row is None:  # the game's own page, as Now Playing's ⋯ opens it
        assert fw.fn('addon__page_at', C.c_int, C.c_int, C.c_char_p, C.c_char_p, C.c_char_p, C.c_int, C.c_int)(0, b'menu', b'', b'Foo', 0, 0) == 1
    p.answer(msg=b'refresh', rows=[item(1), SCREEN])
    assert g.start() == 1 if row is None else p.click(row) is None and g.on() == g.PID
    asked = p.req.id
    for _ in range(3):
        p.world.ms += 2000
        p.tick()
    assert p.req.id == asked and not p.req.running
    fw.var('addon__gm', Game).native = 1  # Now Playing has the screen, then the page over it
    p.tick()
    assert p.req.id == asked + 1 and p.req.running == 1 and p.request().endswith(b'\tmenu\n')


@pytest.mark.parametrize('status', [11, 15, 9, 127 << 8])  # a crash, Return's hold, its kill, a failed exec
def test_a_screen_run_s_end_asks_however_it_ended(fw, status):
    p = answered(fw, rows=[SCREEN])
    g = CardGame(fw, world=p.world)
    p.click(0)
    asked = p.req.id
    ended(g, status)
    assert p.req.id == asked + 1 and p.top.state == K_LOAD


def test_a_live_level_showing_an_error_is_reloaded_not_asked_in_place(fw):
    p = live(fw, [SCREEN])
    g = CardGame(fw, world=p.world)
    p.click(0)
    p.top.state = K_ERROR  # as a reply under the run left it
    ended(g)
    assert p.top.state == K_LOAD and p.request().endswith(b'\tmenu\n')


def test_a_screen_run_s_end_reloads_any_other_level_with_its_row_kept(fw):
    p = answered(fw, rows=[item(1, b'list')])
    p.click(0)  # a level of its own
    p.answer(rows=[item(2), item(3), SCREEN])
    g = CardGame(fw, world=p.world)
    p.sel = 2
    p.click(2)
    asked = p.req.id
    ended(g)
    assert (p.pg.depth, p.top.state, p.top.sel) == (2, K_LOAD, 2) and p.req.id == asked + 1 and p.request().endswith(b'\top1\n')
    sel = selects(fw)
    p.sel = 0  # the Loading… page's
    p.answer(rows=[item(2), item(3), SEEN])
    assert p.top.state == K_READY and p.cell(2, 3) == b'Watched' and sel[-1] == 2


def test_a_screen_run_s_end_asks_for_the_first_page_not_the_one_on_its_way(fw):
    p = answered(fw, msg=b'pages', cursor=b'c1', rows=[SCREEN])
    assert p.pg.paging == 1 and p.request().endswith(b'\tmenu\tc1\n')
    g = CardGame(fw, world=p.world)
    p.click(0)
    ended(g)
    assert p.pg.paging == 0 and p.request().endswith(b'\tmenu\n') and p.top.id == p.req.id
    p.answer(rows=[SEEN])
    assert p.top.state == K_READY and p.top.n == 1 and p.cell(0, 3) == b'Watched'


def test_a_screen_run_s_end_puts_back_the_row_an_unanswered_action_wrote_over(fw):
    p = live(fw, [row_of(b'a', b'One', b'detail'), SCREEN])
    g = CardGame(fw, world=p.world)
    texts = []
    fw.mock('widget_set_text_utf8', lambda w, s, *_: texts.append(C.string_at(s)))
    p.click(0)
    p.world.ms += 400
    p.tick()
    assert texts == ['Working…'.encode()] and p.pg.busy == 1
    p.click(1)
    ended(g)
    assert texts[-1] == b'detail' and (p.pg.busy, p.pg.act) == (0, 0) and p.request().endswith(b'\tmenu\n')


@pytest.mark.parametrize('after', ['closed', 'another app'])
def test_a_screen_run_whose_page_has_gone_asks_nothing_at_its_end(fw, after):
    p = answered(fw, rows=[SCREEN])
    g = CardGame(fw, world=p.world)
    p.click(0)
    assert g.on() == g.PID
    fw.fn('addon__closed', C.c_int, C.c_void_p, C.c_void_p)(p.page, None)
    if after == 'another app':  # its page, the same window's address
        p.world.files.update({b'/mnt/mmc/.bar/q2app': b'name=Bar\n', b'/mnt/mmc/.bar/q2-bar': b'ELF', b'/tmp/q2-bar': b'1'})
        p.world.dirs[b'/mnt/mmc'].append(b'.bar')
        scan(fw)
        fw.fn('addon_open', C.c_int, C.c_void_p, C.c_void_p)(1, None)  # Bar's slot
        p.answer(rows=[item(1)])
        assert p.pg.a == 1 and p.pg.page == p.page and p.top.state == K_READY
    asked = p.req.id
    ended(g)
    assert p.req.id == asked and not (p.req.running or p.req.done)
    assert p.pg.page is None if after == 'closed' else p.top.state == K_READY


def test_a_screen_run_s_end_starts_an_app_that_ended_itself_under_it(fw):
    p = answered(fw, rows=[SCREEN])
    g = CardGame(fw, world=p.world)
    p.click(0)
    gone_idle(p)
    ended(g)
    assert p.top.state == K_LOAD and p.request().endswith(b'\tmenu\n')
    p.answer(**NONE)
    assert p.world.of('system') == [FOO_RUN, FOO_RUN] and p.top.state == K_WAIT
    p.world.ms += 500
    p.tick()
    p.answer(rows=[SEEN])
    assert p.top.state == K_READY and p.cell(0, 3) == b'Watched'


@pytest.mark.parametrize('code', [RETURN, CENTRE])
def test_the_release_of_a_press_that_ended_a_screen_run_is_not_the_page_s(fw, code):
    p = answered(fw, rows=[SCREEN])
    g = CardGame(fw, world=p.world)
    p.click(0)
    assert g.key(KEY_DOWN, code) == 1  # "k d CODE": the run leaves on the press
    ended(g)
    assert g.key(KEY_DOWN, code) == 1 and g.key(KEY_UP, code) == 1  # its repeat and its release: eaten, not the page's
    assert g.key(KEY_DOWN, code) == 0 and g.key(KEY_UP, code) == 0  # the next press is stock's
    assert g.sent == [(FOO_SOCK, b'k d %d' % code)]


@pytest.mark.parametrize('began, after', [(12, 31), (30, 31), (31, 31), (200, 200)])
def test_a_finger_down_at_a_run_s_end_pulls_nothing_down(fw, began, after):
    """Stock's pull-down goes by the last press it saw (g_pressdown_y), which a touch under the run never was."""
    p = answered(fw, rows=[SCREEN])
    g = CardGame(fw, world=p.world)
    p.click(0)
    start = C.c_int.from_address(C.addressof(fw.var('fw_ctx_g_pressdown_y', C.c_char)))
    start.value = began
    assert g.touch(O['EVT_POINTER_FIRST'], 10, 20) == 1  # "t d": the run leaves on it
    ended(g)
    assert start.value == after


@pytest.mark.parametrize('code', [RETURN, CENTRE])
def test_a_key_released_before_the_run_s_end_leaves_nothing_to_eat(fw, code):
    p = answered(fw, rows=[SCREEN])
    g = CardGame(fw, world=p.world)
    p.click(0)
    assert g.key(KEY_DOWN, code) == 1 and g.key(KEY_UP, code) == 1
    ended(g)
    assert g.key(KEY_DOWN, code) == 0  # stock's: the page's


def test_return_s_hold_released_before_the_run_s_end_leaves_nothing_to_eat(fw):
    """The hold's own eaten release clears the key too, so the end finds nothing down."""
    p = answered(fw, rows=[SCREEN])
    g = CardGame(fw, world=p.world)
    p.click(0)
    assert g.key(KEY_DOWN, RETURN) == 1
    g.poll(701)  # its TERM
    assert g.key(KEY_UP, RETURN) == 1  # eaten, the run still there
    ended(g, 15)
    assert g.key(KEY_DOWN, RETURN) == 0


def test_a_game_s_end_asks_nothing_of_the_app_s_page_open(fw):
    """Only a screen row's run: a game started by a row of Games, its app's page open (Now Playing's ⋯), leaves it."""
    p = Page(fw, b'name=Foo\ngame=1\nrow=games\n', opens=False)
    g = CardGame(fw, world=p.world)
    assert g.start() == 1 and fw.var('addon__gm', Game).screen == 0
    assert fw.fn('addon__page_at', C.c_int, C.c_int, C.c_char_p, C.c_char_p, C.c_char_p, C.c_int, C.c_int)(0, b'menu', b'', b'Foo', 0, 0) == 1
    p.answer(rows=[item(1)])
    asked = p.req.id
    ended(g)
    assert p.req.id == asked and p.top.state == K_READY


@pytest.mark.parametrize('rows, was, now', [
    ([item(9), *rows_of(0, 3)], 1, 2),  # a row inserted above
    (rows_of(1, 2), 2, 1),  # one removed above: the last row, past the new list's end
    ([item(0), item(2), item(3)], 1, 1),  # the selected row itself gone: its index, as before
    ([item(9), item(0), row_of(b'op1', b'Renamed', b''), item(2)], 1, 2),  # its texts are not what it is
    ([item(9), item(0), item(1, b'list'), item(2)], 1, 1),  # another kind is another row
    ([item(9), item(0), item(1, ctx=b'x'), item(2)], 1, 1),  # and another context
    ([item(9), item(0), row_of(b'op', ctx=b'1'), item(2)], 1, 1),  # each field ends where it ends
])
def test_a_refresh_with_other_rows_selects_the_row_that_was_selected(fw, rows, was, now):
    """addon.c keep_sel and find_sel: the selection is a row (its kind, uri and context), not an index."""
    p = live(fw, rows_of(0, 3))
    p.sel = was
    sel = selects(fw)
    refresh(p, rows)
    assert p.top.sel == now and (sel[-1:] == [now] or now == was)


def test_of_two_equal_rows_the_selected_one_stays_else_the_first_is_found(fw):
    twice = [item(0), item(1), item(2), item(1)]
    p = live(fw, twice)
    p.sel = 3
    refresh(p, [*twice, item(4)])
    assert p.top.sel == 3  # the row at its index is still it
    refresh(p, [item(9), *twice, item(4)])
    assert p.top.sel == 2  # moved: the first equal to it, the one it was now at 4


def test_the_same_refresh_neither_redraws_nor_selects(fw):
    p = live(fw, rows_of(0, 3))
    p.sel = 2
    drawn, sel = len(fw.calls('list_item_create')), selects(fw)
    refresh(p, rows_of(0, 3))
    assert len(fw.calls('list_item_create')) == drawn and sel == []
    refresh(p, [item(0), row_of(b'op1', b'Renamed'), item(2)])  # written in place
    assert len(fw.calls('list_item_create')) == drawn and sel == []


CONTINUE = (b'list', b'continue', b'Continue Watching', b'', b'', b'')


@pytest.mark.parametrize('lively', [False, True])
@pytest.mark.parametrize('before, after, was, now', [
    ([item(1), SCREEN, item(2)], [CONTINUE, item(1), SEEN, item(2)], 1, 2),  # a row came above it
    ([CONTINUE, item(1), SCREEN, item(2)], [item(1), SEEN, item(2)], 2, 1),  # and went
])
def test_a_screen_run_s_end_selects_the_row_it_ran_from_wherever_it_is_now(fw, lively, before, after, was, now):
    p = live(fw, before) if lively else Page(fw)
    if not lively:
        p.answer(rows=before)
    g = CardGame(fw, world=p.world)
    p.sel = was
    p.click(was)
    ended(g)
    if not lively:
        p.sel = 0  # the Loading… page's
    sel = selects(fw)
    p.answer(msg=b'refresh' if lively else b'', rows=after)
    assert p.top.state == K_READY and p.top.sel == now and sel[-1] == now


@pytest.mark.parametrize('lively', [False, True])
def test_an_action_s_reload_selects_the_row_pressed_wherever_it_is_now(fw, lively):
    p = live(fw, rows_of(0, 3)) if lively else Page(fw)
    if not lively:
        p.answer(rows=rows_of(0, 3))
    p.sel = 2
    p.click(2)
    p.answer()  # the action's reply: the level is asked again
    if not lively:
        p.sel = 0  # the Loading… page's
    sel = selects(fw)
    p.answer(msg=b'refresh' if lively else b'', rows=[item(9), *rows_of(0, 3)])
    assert p.top.sel == 3 and sel[-1] == 3


def test_back_selects_the_row_that_opened_the_level_wherever_it_is_now(fw):
    p = answered(fw, rows=[item(0), item(1, b'list')])
    p.sel = 1
    p.click(1)
    p.answer(rows=[item(5)])
    p.back()
    p.answer(rows=[item(9), item(0), item(1, b'list')])
    assert p.pg.depth == 1 and p.top.sel == 2


def test_the_trailing_row_is_kept_by_its_index_alone(fw):
    p = answered(fw, cursor=b'c', rows=rows_of(0, 2))
    p.sel = 2  # More…
    p.click(2)
    assert p.pg.depth == 2 and (p.pg.lv[0].sel, p.pg.lv[0].key) == (2, 0)
    p.back()
    p.answer(cursor=b'c', rows=[item(9), *rows_of(0, 2)])
    assert p.top.sel == 2


def test_a_row_of_a_later_page_waits_for_its_page_not_an_equal_row_of_the_first(fw):
    """addon.c find_sel: an index past the first page of a list with more to come stays append's to select."""
    p = answered(fw, msg=b'pages', cursor=b'c', rows=[item(0), item(1, b'list')])
    p.answer(msg=b'pages', rows=[item(1, b'list'), item(2)])
    assert p.top.n == 4
    p.sel = 2  # the second page's, equal to the first's
    p.click(2)
    p.answer(rows=[item(5)])
    p.back()
    p.answer(msg=b'pages', cursor=b'c', rows=[item(0), item(1, b'list')])
    assert p.top.sel == 2


def back_from_the_last_row(fw, count):
    """A list of count pages of two rows, its last row (a list) opened and left by Back: its first page is asked for again."""
    p = answered(fw, msg=b'pages', cursor=b'c', rows=rows_of(0, 2))
    for k in range(1, count):
        p.answer(msg=b'pages', cursor=b'c' if k < count - 1 else b'', rows=[item(2 * k), item(2 * k + 1, b'list')])
    p.sel = 2 * count - 1
    p.click(p.sel)
    p.answer(rows=[item(50)])
    p.back()
    return p


def test_back_to_a_paged_list_selects_a_row_of_its_second_page_once_that_page_is_in(fw):
    """addon.c append: the cursor waits on Loading…, then goes to the row."""
    p = back_from_the_last_row(fw, 2)
    sel = selects(fw)
    p.answer(msg=b'pages', cursor=b'c', rows=rows_of(0, 2))
    assert p.top.sel == 3 and sel[-1] == 2
    p.sel = 2  # on Loading…, as ringnav was just told
    p.answer(rows=[item(2), item(3, b'list')])
    assert p.top.sel == 3 and sel[-1] == 3


def test_a_row_of_a_third_page_is_waited_for_on_the_second_page_s_loading_row(fw):
    """addon.c append: the row is still on its way, so the level keeps it, not the Loading… the cursor is on."""
    p = back_from_the_last_row(fw, 3)
    p.answer(msg=b'pages', cursor=b'c', rows=rows_of(0, 2))
    p.sel = 2  # on Loading…
    sel = selects(fw)
    p.answer(msg=b'pages', cursor=b'c', rows=[item(2), item(3, b'list')])
    assert p.pg.paging == 1 and p.top.sel == 5 and sel[-1] == 4  # the new Loading…
    p.sel = 4
    p.answer(rows=[item(4), item(5, b'list')])
    assert p.top.sel == 5 and sel[-1] == 5


def test_an_empty_last_page_moves_the_cursor_from_loading_to_the_last_row(fw):
    p = answered(fw, msg=b'pages', cursor=b'c', rows=rows_of(0, 2))
    p.sel = 2  # on Loading…
    sel = selects(fw)
    p.answer()
    assert p.pg.paging == 0 and p.top.n == 2 and p.top.sel == 1 and sel[-1] == 1


def test_a_list_that_came_back_shorter_than_the_remembered_row_selects_its_last_row(fw):
    p = back_from_the_last_row(fw, 3)  # row 5
    p.answer(msg=b'pages', cursor=b'c', rows=rows_of(0, 2))
    p.sel = 2  # on Loading…
    sel = selects(fw)
    p.answer(rows=rows_of(2, 2))
    assert p.top.n == 4 and p.top.sel == 3 and sel[-1] == 3


def test_an_empty_page_with_a_cursor_leaves_the_cursor_where_the_next_page_s_first_row_comes(fw):
    """addon.c append: once reached, the trailing row's place is the selection."""
    p = answered(fw, msg=b'pages', cursor=b'c', rows=rows_of(0, 2))
    p.sel = 2  # on Loading…
    sel = selects(fw)
    p.answer(msg=b'pages', cursor=b'd')
    assert p.pg.paging == 1 and p.top.n == 2 and p.top.sel == 2
    p.answer(rows=rows_of(2, 2))
    assert p.top.sel == 2 and p.cell(2, 2) == b'Row 2' and sel == []  # the cursor never moved


def test_a_window_selects_its_own_row_not_the_one_kept(fw):
    """addon.c page_to: a page row's press chooses the row itself, whatever an earlier reload kept."""
    p = windowed(fw)
    p.answer(rows=[item(2), item(3), NEXT])
    p.sel = 1
    p.click(1)
    p.answer()  # op3's action: the level reloads, op3 kept
    p.answer(rows=[item(2), item(3), NEXT])
    p.click(2)
    p.answer(rows=[(b'page', b'prev', b'Previous page', b'', b'', b''), item(4), item(3), NEXT])
    assert p.top.sel == 1  # the row after the first, though op3 is in this window too


@pytest.mark.parametrize('why, said', [('store', [b'Wait until the App Store finishes']), ('gone', [b"It isn't on the card"]),
                                       ('fork', [b"It couldn't start"]), ('running', [])])
def test_a_screen_row_that_cannot_start_says_why_as_a_game_s_row_does(fw, why, said):
    p = answered(fw, rows=[SCREEN])
    fw.mock('fw_fork', lambda *_: -1 if why == 'fork' else 77)
    gm = fw.var('addon__gm', Game)
    if why == 'store':
        shelf(fw, b'me/foo')
        sh = fw.var('netupdate__sh', Sh)
        sh.running, sh.job, sh.app = 1, JOB_INSTALL, 0  # installing app 0, foo
    elif why == 'gone':
        del p.world.files[FOO_BIN]
    elif why == 'running':
        gm.pid = 5  # a game behind Now Playing
    p.click(0)
    assert p.toasts == said and gm.pid == (5 if why == 'running' else 0) and len(fw.calls('fw_fork')) == (why == 'fork')
    assert p.top.state == K_READY and fw.var('wheel_raw', C.c_int).value == 0  # the page as it was


def edit_box(fw):
    """edit_create is peq_ui.c's, so its widget is mocked: the address the box gets."""
    box = C.create_string_buffer(256)
    fw.mock('widget_factory_create_widget', lambda *_: C.addressof(box))
    return C.addressof(box)


def tap_find(p):
    """The title bar's icon tapped: the box stands, alone on the page."""
    box = edit_box(p.fw)
    p.fw.fn('addon__bar_tapped', C.c_int, C.c_void_p, C.c_void_p)(G_FIND, None)
    p.fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    assert p.pg.edit == box and p.pg.view is None


def test_the_search_box_opens_a_level_for_its_text(fw):
    p = answered(fw, rows=[SEARCH, item(0, b'list')])
    tap_find(p)
    def typed(w, out, n, *_):
        C.memmove(out, b'a b\0', 4)
    fw.mock('widget_get_text_utf8', typed)
    fw.fn('addon__searched', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    assert p.top.op == b'search' and p.top.args == b'\ta b' and p.top.title == b'a b' and p.top.base == 4


def test_an_empty_search_goes_back_to_the_menu(fw):
    p = answered(fw, rows=[SEARCH, item(0, b'list')])  # a first search row: the title bar's icon
    tap_find(p)
    fw.fn('addon__searched', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    assert p.pg.depth == 1


SECRET = b's3cr%t'
USER = (b'field', b'user', b'Username:', b'alice', b'', b'')
PASSWORD = (b'field', b'login', b'Password:', b'***', b'pw', b'')


def field(p, i, typed=SECRET):
    # A field row pressed, its box's hint its title (read as it is set: edit_create's names are its stack's), and
    # typed's OK.
    box, p.tips = edit_box(p.fw), []
    p.fw.mock('widget_set_prop_str', lambda w, k, v, *_: C.string_at(k) == b'tips' and p.tips.append(C.string_at(v)))
    p.click(i)
    assert p.pg.edit == box and p.pg.field == i + 1
    # stock writes nothing when the text doesn't fit; Done sends EVT_IM_ACTION and EVT_VALUE_CHANGED, so twice
    p.fw.mock('widget_get_text_utf8', lambda w, out, n, *_: 1 if len(typed) >= n else C.memmove(out, typed + b'\0', len(typed) + 1) and 0)
    p.fw.fn('addon__searched', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    p.fw.fn('addon__searched', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    p.fw.fn('addon__go', C.c_int, C.c_void_p)(None)


def test_a_field_row_sends_its_text_and_takes_the_reply_in_the_levels_place(fw):
    p = Page(fw)
    texts: list = []  # read as they are set: a caption points into a reply let go since
    fw.mock('widget_set_text_utf8', lambda w, t, *_: texts.append(C.string_at(t)))
    p.answer(rows=[item(0, b'info'), USER, PASSWORD])
    p.sel = 2
    field(p, 2)
    assert p.tips == [b'Password:']
    assert p.request().endswith(b'\tlogin\tpw\ts3cr%25t\n') and p.pg.act == 0
    assert p.pg.depth == 1 and p.top.op == b'menu' and p.top.args == b'' and p.top.title == b'Foo'
    assert p.top.state == K_LOAD and p.top.id == p.req.id and p.top.sel == 2
    assert p.pg.term == b'' and p.pg.field == 0
    p.answer(rows=[item(0, b'info'), USER, (b'field', b'login', b'Password:', b'*****', b'pw', b'')])
    assert p.top.state == K_READY and p.top.n == 3 and p.cell(2, 3) == b'*****' and p.pg.depth == 1
    assert b'Username:' in texts and not [t for t in texts if SECRET in t]  # nothing on screen holds it


def letters(fw):
    """The boxes marked to keep the letters with a Chinese pack (language.c reads the mark)."""
    return [a[0] for _, a in fw.calls('widget_set_prop_int') if C.string_at(a[1]) == b'_ringnav_letters' and a[2] == 1]


def test_a_field_box_keeps_the_letters(fw):
    """A sign-in's name, password or address: letters with a Chinese pack too (q2app has no password mark)."""
    p = answered(fw, rows=[USER, PASSWORD])
    box = edit_box(fw)
    p.click(1)
    assert p.pg.edit == box and letters(fw) == [box]


def test_a_search_box_takes_a_chinese_packs_pinyin(fw):
    p = answered(fw, rows=[SEARCH, item(0, b'list')])
    tap_find(p)
    assert p.pg.field == 0 and letters(fw) == []

def test_a_field_text_of_63_bytes_is_sent_whole(fw):
    p = answered(fw, rows=[USER])
    field(p, 0, b'a' * 63)
    assert p.request().endswith(b'\tuser\t' + b'a' * 63 + b'\n')


@pytest.mark.parametrize('n', [64, 100, 255])
def test_a_field_text_too_long_to_send_whole_is_dropped_and_says_so(fw, n):
    p = answered(fw, rows=[USER])
    calls = len(fw.calls('fw_pthread_create'))
    field(p, 0, b'a' * n)  # searched runs twice, as stock's Done sends both events
    assert len(fw.calls('fw_pthread_create')) == calls and p.toasts == [b'Too long']
    assert p.pg.term == b'' and p.top.state == K_READY and p.pg.depth == 1 and p.top.title == b'Foo'


def test_a_search_text_too_long_to_send_whole_is_dropped_and_says_so(fw):
    p = answered(fw, rows=[SEARCH, item(0, b'list')])
    tap_find(p)
    calls = len(fw.calls('fw_pthread_create'))
    text = b'a' * 99 + b'\xc3\xa9'
    fw.mock('widget_get_text_utf8', lambda w, out, n, *_: 1 if len(text) >= n else C.memmove(out, text + b'\0', len(text) + 1) and 0)
    for _ in range(2):
        fw.fn('addon__searched', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    assert len(fw.calls('fw_pthread_create')) == calls and p.toasts == [b'Search is too long']
    assert p.pg.depth == 1 and p.top.op != b'search' and text[:63] not in p.top.title


def test_a_field_sent_while_the_app_restarts_is_its_levels_error_and_retry_asks_the_level(fw):
    p = Page(fw, NOSTOP)
    p.answer(rows=[USER, PASSWORD])
    field(p, 1)
    p.ap.a[0].restart = 1
    p.answer(fail=SPOT_NOSOCK, raw=b'')
    assert p.top.state == K_ERROR and p.top.note == b"Foo isn't running" and p.drawn == 2
    p.click(0)
    assert SECRET not in p.request() and p.request().endswith(b'\tmenu\n')


def test_a_level_asked_while_the_app_restarts_still_waits(fw):
    p = Page(fw)
    p.ap.a[0].restart = 1
    p.answer(fail=SPOT_NOSOCK, raw=b'')
    assert p.top.state == K_WAIT


# An app that ended itself under its page (idle) is started again by the page's next request for a level (revive).
FOO_RUN = (b'Q2_APP_DIR=/mnt/mmc/.foo /bin/sh /mnt/mmc/.foo/run',)
NONE = dict(fail=SPOT_NOSOCK, raw=b'')  # a request that found no socket


def gone_idle(p, rows=None):
    """The app answered its page (rows, unless it has), then ended itself: its loop's pid file gone, and its poll
    has let it go (poll_one)."""
    if rows is not None:
        p.answer(rows=rows)
    del p.world.files[b'/tmp/q2-foo']
    addon_poll(p.fw, p.world, 20000)
    assert (p.ap.a[0].launched, p.pg.up) == (0, 1) and p.world.of('system') == [FOO_RUN]


def test_a_level_that_finds_its_app_ended_starts_it_again_and_waits_as_for_a_start(fw):
    p = Page(fw)
    gone_idle(p, [item(1, b'list')])
    p.click(0)  # a level not shown yet
    p.answer(**NONE)
    assert p.world.of('system') == [FOO_RUN, FOO_RUN] and (p.ap.a[0].launched, p.ap.a[0].launch_at, p.pg.up) == (1, p.world.ms, 0)
    assert p.top.state == K_WAIT and p.pg.again == p.world.ms + 500 and p.toasts == []
    assert fw.fn('addon_wake', C.c_int, C.c_char_p)(b'foo') == 1 and len(p.world.of('system')) == 2  # a song's wake waits on this start
    p.world.ms += 500
    p.tick()
    p.answer(**NONE)  # not up yet: asked again, nothing started
    assert p.top.state == K_WAIT and len(p.world.of('system')) == 2
    p.world.ms += 500
    p.tick()
    p.answer(rows=[item(3)])
    assert p.top.state == K_READY and p.cell(0, 2) == b'Row 3' and p.pg.up == 1  # and once more, should it end again


def test_an_app_gone_since_its_last_poll_is_started_again_too(fw):
    """Still launched until poll_one's next look: its loop's pid file gone is what says it ended."""
    p = answered(fw, rows=[item(1, b'list')])
    del p.world.files[b'/tmp/q2-foo']
    p.world.ms += 20000
    p.click(0)
    p.answer(**NONE)
    assert p.ap.a[0].launched == 1 and p.world.of('system') == [FOO_RUN, FOO_RUN] and p.top.state == K_WAIT


def test_a_live_level_stays_shown_while_its_app_starts_again(fw):
    p = live(fw, [item(1)])
    gone_idle(p)
    drawn = len(fw.calls('list_item_create'))
    p.tick()  # its time long past
    p.answer(**NONE)
    assert p.world.of('system') == [FOO_RUN, FOO_RUN] and p.top.state == K_READY and p.pg.again == p.world.ms + 500
    p.world.ms += 500
    p.tick()
    assert p.req.running == 1 and p.request().endswith(b'\tmenu\n')
    p.answer(msg=b'refresh', rows=[item(1)])
    assert p.top.state == K_READY and p.top.live == 1 and len(fw.calls('list_item_create')) == drawn


def test_an_app_that_does_not_come_back_shows_its_error_and_is_started_once(fw):
    p = Page(fw)
    gone_idle(p, [item(1, b'list')])
    p.click(0)
    p.answer(**NONE)
    p.world.ms += 9499
    p.tick()
    assert p.top.slow == 1 and p.drawn == 1  # Stop Foo, as on any slow start
    p.tick()
    p.answer(**NONE)  # ADDON_START_MS is not over
    assert p.top.state == K_WAIT
    p.world.ms += 501
    p.tick()
    p.answer(**NONE)
    assert (p.top.state, p.top.note, p.top.retry, p.top.nosock) == (K_ERROR, b"Foo isn't running", 1, 1)
    assert p.world.of('system') == [FOO_RUN, FOO_RUN]
    p.click(0)  # Retry starts it, as it did
    assert p.world.of('system') == [FOO_RUN] * 3 and p.top.state == K_LOAD
    p.world.ms += 10000
    p.answer(**NONE)
    assert p.top.state == K_ERROR and p.world.of('system') == [FOO_RUN] * 3  # the page itself starts it no more


@pytest.mark.parametrize('why', ['never answered', 'its loop runs', 'USB storage starts it', 'the App Store has it', 'gone from the card'])
def test_only_an_app_that_answered_and_ended_itself_is_started_again(fw, why):
    """addon.c revive: every other missing socket is the error page it was, and Retry's restart of a running app."""
    p = Page(fw)
    a = p.ap.a[0]
    if why != 'never answered':
        p.answer(rows=[item(1, b'list')])
        p.click(0)
    p.world.ms += 20000
    if why == 'its loop runs':  # its socket gone, its pid file there
        assert a.launched == 1
    else:
        del p.world.files[b'/tmp/q2-foo']
        a.launched = 0
    if why == 'USB storage starts it':  # addon_card_away stopped it: poll_one starts it once the card is back
        a.relaunch = 1
    elif why == 'the App Store has it':  # replacing its files: launch refuses
        shelf(fw, b'me/foo')
        sh = fw.var('netupdate__sh', Sh)
        sh.running, sh.job, sh.app = 1, JOB_INSTALL, 0
    elif why == 'gone from the card':
        del p.world.files[FOO_BIN]
    p.answer(**NONE)
    assert (p.top.state, p.top.note, p.top.retry) == (K_ERROR, b"Foo isn't running", 1) and p.world.of('system') == [FOO_RUN]
    assert (a.launched, a.relaunch) == (why == 'its loop runs', why == 'USB storage starts it')
    if why == 'its loop runs':
        p.click(0)  # Retry
        assert a.restart == 1 and p.world.of('system')[-1][0].startswith(b'kill ')


def test_an_action_starts_nothing_but_its_level_asked_again_does(fw):
    p = Page(fw)
    gone_idle(p, [item(1)])
    p.click(0)
    p.answer(**NONE)
    assert p.toasts == [b"Foo isn't running"] and p.world.of('system') == [FOO_RUN] and p.top.state == K_LOAD
    p.answer(**NONE)  # the level as the action left it
    assert p.world.of('system') == [FOO_RUN, FOO_RUN] and p.top.state == K_WAIT


def test_a_stop_op_that_finds_no_socket_starts_nothing(fw):
    """The app was asked to end: its level's reload shows the error page, as it did."""
    p = Page(fw)
    gone_idle(p, [(b'action', b'stop', b'Stop Foo', b'', b'', b'')])
    p.click(0)
    p.answer(**NONE)
    p.answer(**NONE)
    assert p.top.state == K_ERROR and p.world.of('system') == [FOO_RUN] and p.backs == 0


def test_a_field_s_text_that_finds_no_socket_starts_nothing(fw):
    p = Page(fw, NOSTOP)
    gone_idle(p, [USER, PASSWORD])
    field(p, 1)
    p.answer(**NONE)
    assert p.top.state == K_ERROR and p.top.note == b"Foo isn't running" and p.world.of('system') == [FOO_RUN]
    p.click(0)  # Retry: the level, never the text
    assert SECRET not in p.request() and p.request().endswith(b'\tmenu\n') and p.world.of('system') == [FOO_RUN, FOO_RUN]


def test_a_request_with_no_worker_is_wiped_before_it_is_let_go(fw):
    p = Page(fw)
    fw.mock('fw_pthread_create', lambda *_: 11)  # EAGAIN: no worker
    fw.fn('addon__req_send', None, C.c_char_p, C.c_char_p, C.c_char_p)(b'/s', b'login', b'\ts3cret')
    assert p.req.done == 1 and p.req.running == 0 and C.string_at(p.req.buf, 64) == b'\0' * 64


def test_a_field_row_with_no_context_sends_the_text_alone(fw):
    p = answered(fw, rows=[USER])
    field(p, 0, b'alice')
    assert p.request().endswith(b'\tuser\talice\n')


SERVER = (b'field', b'setserver', b'Server Address:', b'https://music.example/jf', b'menu', b'https://music.example/jf')


def test_a_field_rows_position_is_the_text_its_box_opens_with(fw):
    # caps word fieldtext: the box opens holding the value to edit (an address), set before its handlers
    p = Page(fw)
    set_text: list = []
    fw.mock('widget_set_text_utf8', lambda w, t, *_: set_text.append((w, C.string_at(t))))
    p.answer(rows=[SERVER, USER])
    box = edit_box(fw)
    p.click(0)
    assert p.pg.edit == box and (box, b'https://music.example/jf') in set_text
    log = [(n, a) for n, a in fw.calls() if a[0] == box]

    def first(name, ok=lambda a: True):
        return next(i for i, (n, a) in enumerate(log) if n == name and ok(a))
    # stock's setter sends EVT_VALUE_CHANGED at once, so searched is bound after it; and its focus selects it all
    assert first('widget_set_text_utf8') < first('widget_on', lambda a: a[1] == O['EVT_VALUE_CHANGED'])
    assert first('widget_set_prop_int', lambda a: C.string_at(a[1]) == b'select_none_when_focused' and a[2] == 1) < first('widget_set_focused')


def test_a_field_row_with_no_position_opens_an_empty_box(fw):
    p = Page(fw)
    set_text: list = []
    fw.mock('widget_set_text_utf8', lambda w, t, *_: set_text.append((w, C.string_at(t))))
    p.answer(rows=[SERVER, USER])
    box = edit_box(fw)
    p.click(1)
    assert p.pg.edit == box and not [t for w, t in set_text if w == box]


def test_a_held_play_on_a_field_row_sends_nothing(fw):
    # its position is the box's text, not a hold op
    p = answered(fw, rows=[SERVER])
    calls = len(fw.calls('fw_pthread_create'))
    p.sel = 0
    assert fw.fn('addon_hold', C.c_int, C.c_void_p)(p.page) == 0
    assert len(fw.calls('fw_pthread_create')) == calls


def test_a_fields_failure_is_its_levels_error_and_retry_never_sends_the_text_again(fw):
    p = Page(fw, NOSTOP)
    p.answer(rows=[USER, PASSWORD])
    field(p, 1)
    p.answer(status=b'refused', msg=b'Wrong password')
    assert p.top.state == K_ERROR and p.top.note == b'Wrong password' and p.top.title == b'Foo'
    p.click(0)
    assert p.request().endswith(b'\tmenu\n') and SECRET not in p.request()


def test_an_empty_fields_box_sends_nothing(fw):
    p = answered(fw, rows=[USER])
    calls = len(fw.calls('fw_pthread_create'))
    field(p, 0, b'')
    assert len(fw.calls('fw_pthread_create')) == calls and p.top.state == K_READY


def test_a_field_whose_row_changed_under_the_box_sends_nothing(fw):
    p = answered(fw, rows=[USER])
    box = edit_box(fw)
    p.click(0)
    p.fw.fn('addon__fetch', None, C.POINTER(Lv))(p.pg.lv)
    p.answer(rows=[item(0)])  # a reply landed while the box was open
    calls = len(fw.calls('fw_pthread_create'))
    fw.mock('widget_get_text_utf8', lambda w, out, n, *_: C.memmove(out, b'x\0', 2) and 0)
    fw.fn('addon__searched', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    assert len(fw.calls('fw_pthread_create')) == calls and p.pg.term == b''


def test_the_worker_keeps_none_of_a_requests_bytes_past_its_reply(fw):
    req = worker(fw, [b'Q2SPOT/1\n1\tok\n'])
    assert C.string_at(req.buf, 17) == b'Q2SPOT/1\n1\tok\n\0\0\0'


def test_a_sole_search_row_stays_a_row(fw):
    p = answered(fw, rows=[SEARCH])
    assert p.top.n == 1 and not p.top.find
    box = edit_box(fw)
    p.click(0)
    assert p.pg.edit == box and p.pg.view is None


SORT = (b'sort', b'sorts', b'Sort', b'', b'by', b'')


def test_a_sort_row_after_a_taken_search_is_the_title_bar_s_sort_icon(fw):
    p = answered(fw, rows=[SEARCH, SORT, item(0)])
    assert p.top.find == 1 and p.top.sort == 1 and p.top.n == 1 and p.cell(0, 1) == b'op0'
    assert p.pg.sort[0] == b'sort' and p.pg.sort[1] == b'sorts' and p.pg.sort[4] == b'by'


@pytest.mark.parametrize('rows,find,n', [
    ([SORT, item(0)], 0, 2),          # no search before it
    ([SEARCH, SORT], 1, 1),           # the last row left
    ([SEARCH, item(0), SORT], 1, 2),  # not the row after the search
])
def test_a_sort_row_stays_a_row(fw, rows, find, n):
    p = answered(fw, rows=rows)
    assert p.top.find == find and not p.top.sort and p.top.n == n


def test_a_sort_row_stays_a_row_without_a_title_bar(fw, settings_read):
    boot(fw, settings_read, b'1')  # Classic: the name is in the status bar
    p = answered(fw, rows=[SEARCH, SORT, item(0)])
    assert not p.top.find and not p.top.sort and p.top.n == 3 and p.cell(1, 0) == b'sort'


def test_under_classic_a_next_window_selects_past_a_search_and_a_sort_row(fw, settings_read):
    """addon.c page_to: both kept as rows (no title bar), the window's first content row is 3, past them and
    Previous page."""
    boot(fw, settings_read, b'1')
    p = answered(fw, rows=[SEARCH, SORT, item(0)])
    fw.fn('addon__page_to', None, C.c_void_p, C.c_char_p, C.c_int)(C.addressof(p.top), b'c', 1)
    assert p.top.sel == 3


def test_a_sort_row_left_as_a_row_is_a_list_row(fw):
    """addon.c opens and go: its chevron, and a press opens its uri with its context, titled with its title."""
    p = answered(fw, rows=[SORT, item(0)])
    assert fw.fn('addon__opens', C.c_int, C.c_int)(0) == 1
    p.click(0)
    assert p.pg.depth == 2 and p.top.op == b'sorts' and p.top.args == b'\tby' and p.top.title == b'Sort'


def tap_sort(p):
    p.fw.fn('addon__bar_tapped', C.c_int, C.c_void_p, C.c_void_p)(G_SORT, None)
    p.fw.fn('addon__go', C.c_int, C.c_void_p)(None)


def test_the_sort_icon_s_tap_opens_its_row_s_level(fw):
    p = answered(fw, rows=[SEARCH, SORT, item(0)])
    tap_sort(p)
    assert p.pg.depth == 2 and p.top.op == b'sorts' and p.top.args == b'\tby' and p.top.title == b'Sort'
    p.answer(rows=[item(1)])  # a level without one: a tap does nothing
    tap_sort(p)
    assert p.pg.depth == 2


def test_a_sort_tap_on_a_level_that_isn_t_ready_does_nothing(fw):
    p = answered(fw, rows=[SEARCH, SORT, item(0)])
    p.top.state = K_LOAD
    tap_sort(p)
    assert p.pg.depth == 1


def icons(fw, p, rows):
    """The title bar as find_icon leaves it in a 48 px title: the images' boxes and styles, the title's box and the icons' click codes."""
    C.c_int.from_address(p.view + W_H).value = 48
    made: list[list] = []
    moved: dict = {}
    def image(parent, x, y, w, h, *_):
        made.append([C.c_int(v).value for v in (x, y, w, h)])
        return block(fw, size=4096)
    fw.mock('image_create', image)
    fw.mock('widget_use_style', lambda w, s, *_: made[-1].append(C.string_at(s)) if made else 0)
    fw.mock('widget_move_resize', lambda w, x, y, ww, h, *_: moved.__setitem__(w, tuple(C.c_int(v).value for v in (x, y, ww, h))))
    p.answer(rows=rows)
    tapped = C.cast(fw.fn('addon__bar_tapped', C.c_int, C.c_void_p, C.c_void_p), C.c_void_p).value
    clicks = [a[3] for _, a in fw.calls('widget_on') if a[1] == O['EVT_CLICK'] and a[2] == tapped]
    return made, moved[p.view], clicks


def test_the_glass_alone_narrows_the_title_to_end_before_it(fw):
    made, title, clicks = icons(fw, Page(fw), [SEARCH, item(0)])
    # centred on the screen, ending at the glass's box, as before the sort icon
    assert made == [[302, 0, 50, 48, b's_img_search']] and title == (73, 0, 229, 48) and clicks == [G_FIND]


def test_the_sort_icon_is_left_of_the_glass_and_the_title_narrows_before_it(fw):
    made, title, clicks = icons(fw, Page(fw), [SEARCH, SORT, item(0)])
    # the sort style draws from its box's top left: a 50 px box centred on the title's line, as the glass's centring
    # the sort made first: its box overlaps the glass's at 302 to 315, and a tap goes to the last made
    assert made == [[265, -1, 50, 50, b's_img_order_navbar'], [302, 0, 50, 48, b's_img_search']]
    assert clicks == [G_SORT, G_FIND]
    x, _, w, _ = title
    assert title == (95, 0, 185, 48) and x + w / 2 == 375 / 2 and x + w == 280  # centred, to the sort's ink


def test_a_refresh_that_takes_or_leaves_the_sort_row_is_rebuilt(fw):
    p = live(fw, [SEARCH, SORT, *rows_of(0, 2)])
    assert p.top.sort == 1 and p.top.n == 2
    drawn = len(fw.calls('list_item_create'))
    refresh(p, [SEARCH, SORT, item(0), (b'action', b'op1', b'Row 1 moved', b'sub', b'', b'')])
    assert p.top.sort == 1 and len(fw.calls('list_item_create')) == drawn  # in place
    refresh(p, [SEARCH, *rows_of(0, 2)])
    assert not p.top.sort and len(fw.calls('list_item_create')) > drawn


def test_after_a_refresh_written_in_place_the_sort_icon_opens_the_new_reply_s_row(fw):
    """pg.sort points into the shown reply: written in place, that is the new one (the old is freed)."""
    p = live(fw, [SEARCH, SORT, *rows_of(0, 2)])
    drawn = len(fw.calls('list_item_create'))
    refresh(p, [SEARCH, (b'sort', b'sorts', b'Sort', b'Release Date', b'by2', b''), *rows_of(0, 2)])
    assert p.top.sort == 1 and len(fw.calls('list_item_create')) == drawn  # in place
    tap_sort(p)
    assert p.pg.depth == 2 and p.top.op == b'sorts' and p.top.args == b'\tby2'


def test_levels_past_the_depth_forget_the_oldest(fw):
    p = answered(fw, rows=[item(0, b'list')])
    for n in range(1, 12):
        p.click(0)
        assert p.pg.depth <= ADDON_DEPTH
        p.answer(rows=[item(n, b'list')])
        assert p.cell(0, 1) == b'op%d' % n
    assert p.pg.depth == ADDON_DEPTH and p.pg.lv[0].op == b'menu'


def test_closing_frees_it_all(fw):
    p = answered(fw, rows=[item(1)])
    fw.fn('addon__closed', C.c_int, C.c_void_p, C.c_void_p)(p.page, None)
    assert not p.pg.page and p.pg.depth == 0 and p.pg.pages == 0


def test_a_replaced_pages_close_is_ignored(fw):
    p = Page(fw)
    fw.fn('addon__closed', C.c_int, C.c_void_p, C.c_void_p)(p.view, None)
    assert p.pg.page


def test_a_cursor_too_long_for_its_level_opens_nothing(fw):
    p = answered(fw, cursor=b'c' * 395, rows=[item(1)])
    p.click(1)
    assert p.pg.depth == 2                # fits: the base is empty
    p.answer(cursor=b'c' * 399, rows=[item(1)])
    p.click(1)
    assert p.pg.depth == 2                # doesn't


def test_top_app_and_cell(fw):
    p = answered(fw, rows=[item(1)])
    assert fw.fn('addon__top', C.POINTER(Lv))().contents.op == b'menu'
    assert fw.fn('addon__app', C.POINTER(App))().contents.id == b'foo'
    assert p.cell(0, 2) == b'Row 1' and p.cell(0, 3) == b'sub'


@pytest.mark.parametrize('kind,uri,yes', [
    (b'list', b'x', 1), (b'remote', b'', 1), (b'local', b'/mnt/mmc/a/', 1), (b'local', b'/mnt/mmc/a.flac', 0), (b'local', b'', 0),
    (b'action', b'x/', 0), (b'info', b'', 0), (b'', b'', 0), (b'screen', b'/mnt/mmc/a/', 0),
])
def test_a_row_that_opens(fw, kind, uri, yes):
    p = answered(fw, rows=[(kind, uri, b't', b's', b'', b'')])
    assert fw.fn('addon__opens', C.c_int, C.c_int)(0) == yes


@pytest.mark.parametrize('uri, listed', [(b'/mnt/mmc/a/', 1), (b'/tmp/', 0), (b'/mnt/mmc/../etc/', 0), (b'mnt/mmc/a/', 0)])
def test_a_local_row_opens_only_a_card_path(fw, uri, listed):
    """A folder a server named lists nothing off the card: songs_open (library_lists.c) bounds only the length, so
    the row's uri is checked here as a playlist's lines are."""
    p = answered(fw, rows=[(b'local', uri, b't', b's', b'', b'')])
    p.click(0)
    assert len(fw.calls('toolsLoadDirectory')) == listed


def test_sections_are_a_first_replys_list_rows_up_to_eight(fw):
    p = Page(fw)
    rows = [(b'info', b'', b'Note', b'', b'', b''), (b'list', b'', b'No op', b'', b'', b''),
            (b'list', b'long', b'Too long', b'', b'x' * 500, b'')] + \
        [(b'list', b'sec%d' % i, b'Section %d' % i, b'', b'a b' if i == 0 else b'', b'') for i in range(10)]
    p.answer(msg=b'sections', rows=rows)
    assert p.pg.nsec == 8 and p.pg.cur == 0 and p.pg.depth == 1
    assert p.top.title == b'Section 0 1/8' and p.request() == b'Q2SPOT/1\n2\tsec0\ta b\n'


def test_a_reply_without_list_rows_is_no_sections(fw):
    p = answered(fw, msg=b'sections', rows=[item(0)])
    assert p.pg.nsec == 0 and p.top.n == 1 and p.top.title == b'Foo'


def touch(p, kind, x, y):
    e = C.create_string_buffer(0x40)
    for field, v in (('EVENT_TYPE', O[kind]), ('EVENT_X', x), ('EVENT_Y', y)):
        struct.pack_into('<i', e, O[field], v)
    return p.fw.fn('addon__swipe', C.c_int, C.c_void_p, C.c_void_p)(None, e)


def sections(fw, n=3):
    """A page showing the first of n sections, its request in flight; the abort comes back to swipe, as the real
    dispatch's does (the emulator's mock doesn't)."""
    p = answered(fw, msg=b'sections', rows=[(b'list', b'sec%d' % i, b'S%d' % i, b'', b'', b'') for i in range(n)])
    fw.mock('pointer_event_init', lambda *_: 0)
    def dispatch(*_):
        p.aborts.append((p.pg.sdown, p.pg.sclaim))
        touch(p, 'EVT_POINTER_ABORT', 0, 0)
        p.aborts.append((p.pg.sdown, p.pg.sclaim))
    fw.mock('widget_dispatch_event_to_target_recursive', dispatch)
    return p


def swipe(p, dx, dy=0):
    x, y = 200, 100
    touch(p, 'EVT_POINTER_DOWN', x, y)
    moved = touch(p, 'EVT_POINTER_MOVE_BEFORE', x + dx // 2, y + dy // 2)
    lifted = touch(p, 'EVT_POINTER_UP_BEFORE', x + dx, y + dy)
    p.fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    return moved, lifted


def test_a_claim_survives_its_own_abort_coming_back(fw):
    p = sections(fw)
    touch(p, 'EVT_POINTER_DOWN', 200, 100)
    assert touch(p, 'EVT_POINTER_MOVE_BEFORE', 150, 100) == 11
    # cleared by the abort from swipe's own dispatch, taken once that returns
    assert p.aborts == [(1, 0), (0, 0)] and (p.pg.sdown, p.pg.sclaim) == (1, 1)
    assert touch(p, 'EVT_POINTER_MOVE_BEFORE', 140, 100) == 11 and len(p.aborts) == 2  # once
    assert touch(p, 'EVT_POINTER_UP_BEFORE', 100, 100) == 11
    p.fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    assert p.pg.cur == 1


def test_another_touchs_abort_ends_a_claimed_swipe(fw):
    p = sections(fw)
    touch(p, 'EVT_POINTER_DOWN', 200, 100)
    touch(p, 'EVT_POINTER_MOVE_BEFORE', 150, 100)
    touch(p, 'EVT_POINTER_ABORT', 0, 0)
    assert touch(p, 'EVT_POINTER_UP_BEFORE', 100, 100) == 0 and p.pg.cur == 0


def test_a_swipe_while_the_sections_request_is_in_flight(fw):
    p = sections(fw)
    assert p.req.running and p.request() == b'Q2SPOT/1\n2\tsec0\n'
    assert swipe(p, -100) == (11, 11)
    assert p.pg.cur == 1 and p.top.id == p.req.id and p.request() == b'Q2SPOT/1\n3\tsec1\n' and p.top.state == K_LOAD
    p.answer(rows=[item(1)])
    assert p.top.state == K_READY and p.top.title == b'S1 2/3' and p.cell(0, 2) == b'Row 1'


@pytest.mark.parametrize('dx, dy, cur, why', [
    (-100, 0, 1, 'a swipe'),
    (-58, 0, 0, 'too short at the lift'),
    (-120, 60, 0, 'up or down reaches the claim on the way: the list keeps it'),
    (-120, 40, 1, 'claimed halfway, further sideways at the lift'),
    (-60, 20, 1, 'a claim that ends further sideways'),
])
def test_a_lift_changes_section_only_past_the_distance(fw, dx, dy, cur, why):
    p = sections(fw)
    swipe(p, dx, dy)
    assert p.pg.cur == cur, why


def test_a_claimed_swipe_that_ends_further_down_changes_nothing(fw):
    p = sections(fw)
    touch(p, 'EVT_POINTER_DOWN', 200, 100)
    assert touch(p, 'EVT_POINTER_MOVE_BEFORE', 170, 100) == 11
    assert touch(p, 'EVT_POINTER_UP_BEFORE', 130, 190) == 11
    p.fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    assert p.pg.cur == 0


def test_a_diagonal_move_up_or_down_is_the_lists_however_far_sideways(fw):
    p = sections(fw)
    touch(p, 'EVT_POINTER_DOWN', 200, 100)
    assert touch(p, 'EVT_POINTER_MOVE_BEFORE', 80, 124) == 0 and not p.pg.sdown and not p.aborts


@pytest.mark.parametrize('dx, dy', [(0, 0), (8, 0), (-40, 0), (-100, -60), (-80, -44)])
def test_a_tap_and_a_scroll_on_a_section_stay_the_list_s(fw, dx, dy):
    """docs/internals.md: SWIPE_CLAIM_PX up or down first is the list's scroll, however far it went sideways. Less than
    twice as far sideways as up or down is no swipe either."""
    p = sections(fw)
    assert swipe(p, dx, dy) == (0, 0) and p.pg.cur == 0 and not p.aborts


def test_a_swipe_past_the_first_or_last_section_asks_nothing(fw):
    p = sections(fw, 2)
    p.answer(rows=[item(0)])
    asked = p.req.id
    swipe(p, 100)
    assert p.pg.cur == 0 and p.req.id == asked and p.top.state == K_READY
    swipe(p, -100)
    p.answer(rows=[item(1)])
    asked = p.req.id
    swipe(p, -100)
    assert p.pg.cur == 1 and p.req.id == asked and p.top.state == K_READY


def test_the_page_s_own_touches_are_its_swipe_s(fw):
    p = Page(fw)
    swipes = C.cast(fw.lib.addon__swipe, C.c_void_p).value
    bound = {a[1] for _, a in fw.calls('widget_on') if a[0] == p.page and a[2] == swipes}
    assert bound >= {O[k] for k in ('EVT_POINTER_DOWN', 'EVT_POINTER_MOVE_BEFORE', 'EVT_POINTER_UP_BEFORE', 'EVT_POINTER_ABORT')}


def test_a_section_keeps_its_selection_context_and_title(fw):
    long_ctx, long_name = b'c' * 300, b'N' * 100
    p = answered(fw, msg=b'sections', rows=[(b'list', b'a', long_name, b'', long_ctx, b''), (b'list', b'b', b'B', b'', b'', b'')])
    assert p.top.title == long_name + b' 1/2' and p.request().endswith(b'\ta\t' + long_ctx + b'\n')
    fw.mock('pointer_event_init', lambda *_: 0)
    fw.mock('widget_dispatch_event_to_target_recursive', lambda *_: 0)
    p.answer(rows=[item(i) for i in range(3)])
    p.sel = 2
    swipe(p, -100)
    p.answer(rows=[item(i) for i in range(5)])
    assert p.pg.cur == 1 and p.top.sel == 0
    p.sel = 4
    swipe(p, 100)
    assert p.pg.cur == 0 and p.top.sel == 2
    p.answer(rows=[item(i) for i in range(3)])
    assert p.top.sel == 2
    p.sel = 2
    swipe(p, -100)
    assert p.top.sel == 4


def test_one_section_has_no_position(fw):
    p = answered(fw, msg=b'sections', rows=[(b'list', b'a', b'Only', b'', b'', b'')])
    assert p.pg.nsec == 1 and p.top.title == b'Only'


@pytest.mark.parametrize('where, n', [('no sections', 0), ('one section', 1), ('a level from a section', 3), ('the search box', 3)])
def test_a_sideways_swipe_anywhere_but_on_a_section_s_list_is_left_alone(fw, where, n):
    """addon.c swipe: two sections or more to move between, on the first level, with no box over it."""
    p = sections(fw, n)
    if where == 'a level from a section':
        p.answer(rows=[item(0, b'list')])
        p.click(0)
    elif where == 'the search box':
        p.answer(rows=[SEARCH, item(0)])
        tap_find(p)
    before = p.pg.cur, p.req.id
    touched = [touch(p, 'EVT_POINTER_DOWN', 200, 100), touch(p, 'EVT_POINTER_MOVE_BEFORE', 150, 100),
               touch(p, 'EVT_POINTER_UP_BEFORE', 100, 100)]
    assert touched == [0, 0, 0] and p.aborts == [] and p.pg.go == 0 and (p.pg.cur, p.req.id) == before


def test_drop_frees_every_page(fw):
    p = answered(fw, msg=b'pages', cursor=b'c', rows=rows_of(0, 1))
    p.answer(rows=rows_of(1, 1))
    assert p.pg.pages == 2
    p.pg.paging = 1
    fw.fn('addon__drop', None)()
    assert p.pg.pages == 0 and p.pg.paging == 0


@pytest.mark.parametrize('position,permille', [(b'500', 500), (b'0', 0), (b'1000', 1000), (b'1001', 1000), (b'-5', 0), (b'abc', 0), (b'', 0),
                                               (b'99999999999999999999999', 1000), (b'-99999999999999999999999', 0)])
def test_a_progress_rows_bar_is_clamped(fw, position, permille):
    p = Page(fw)
    set_props = []
    fw.mock('widget_set_prop_int', lambda w, name, value, *_: set_props.append((C.string_at(name), value)))
    p.answer(rows=[(b'progress', b'u', b't', b's', b'', position)])
    assert (b'_pml', permille) in set_props


def test_a_progress_row_does_nothing(fw):
    p = answered(fw, rows=[(b'progress', b'u', b't', b's', b'', b'5')])
    calls = len(fw.calls('fw_pthread_create'))
    p.click(0)
    assert fw.fn('addon_hold', C.c_int, C.c_void_p)(p.page) == 0
    assert len(fw.calls('fw_pthread_create')) == calls and p.pg.depth == 1


def test_a_progress_bar_paints_its_share(fw):
    p = Page(fw)
    lcd, canvas, bar = block(fw, size=4096), block(fw, size=4096), block(fw, size=4096)
    C.c_void_p.from_address(canvas + CANVAS_LCD).value = lcd
    C.c_int.from_address(bar + W_W).value, C.c_int.from_address(bar + W_H).value = 300, 8
    fw.mock('widget_get_prop_int', lambda w, name, default, *_: 250 if C.string_at(name) == b'_pml' else default)
    fills = []
    fw.mock('canvas_fill_rect', lambda c, x, y, w, h, *_: fills.append((x, y, w, h)))
    fw.fn('addon_paint', None, C.c_void_p, C.c_void_p)(bar, canvas)
    assert fills == [(0, 0, 300, 8), (0, 0, 75, 8)]


KINDS = [b'list', b'action', b'search', b'remote', b'info', b'progress', b'local', b'junk', b'']
STATUS = [b'ok', b'ok', b'ok', b'ok', b'error', b'']


def noise(r):
    return bytes(r.choice(b'abc,:/. 0123456789') for _ in range(r.choice((0, 1, 8, 30, 500))))


def hostile_row(r):
    kind = r.choice(KINDS)
    uri = noise(r)
    if kind == b'local':
        uri = b'/mnt/mmc/x/'  # a folder's page; songs_open itself is library_lists.c's
    return (kind, uri, noise(r), noise(r), r.choice((b'', noise(r))), r.choice((b'', b'hold', noise(r))))


def test_hostile_replies_through_the_page(fw):
    """The whole page under what a broken app might send, presses and Backs between."""
    r = random.Random(44)
    p = Page(fw, b'name=Foo\nqr=1\n')
    fw.mock('fw_access', lambda *_: r.randrange(2))
    hold = fw.fn('addon_hold', C.c_int, C.c_void_p)
    for _ in range(2500):
        p.world.ms += r.choice((1, 100, 2500))
        if p.req.running or p.req.done:
            kind = r.random()
            if kind < 0.1:
                p.answer(raw=bytes(r.choice(b'Q2SPOT/1\n\t%0a') for _ in range(40)))
            elif kind < 0.15:
                p.answer(fail=r.choice((SPOT_FAIL, SPOT_NOSOCK)), raw=b'')
            elif kind < 0.2:
                p.answer(id=p.req.id + 1, rows=[hostile_row(r)])
            elif p.pg.act:
                p.answer(status=r.choice(STATUS), msg=noise(r))
            else:
                p.answer(status=r.choice(STATUS), msg=r.choice((b'', b'pages', b'refresh', noise(r))), cursor=r.choice((b'', noise(r))),
                         rows=[hostile_row(r) for _ in range(r.choice((0, 1, 3, ADDON_ROWS)))])
        elif p.pg.depth > 1 and r.random() < 0.15:
            p.back()
        elif p.drawn:
            p.sel = r.randrange(p.drawn)
            if r.random() < 0.1:
                hold(p.page)
            else:
                p.click(p.sel)
        else:
            p.tick()
            if not (p.req.running or p.req.done) and p.pg.depth > 1:
                p.back()
    fw.fn('addon__closed', C.c_int, C.c_void_p, C.c_void_p)(p.page, None)


def sized(p):
    """scroll_view_create as stock's: the view as tall as page_list asks (rows_view), each list made counted."""
    lists = []
    def create(parent, x, y, w, h, *_):
        C.c_int.from_address(p.view + W_H).value = h
        lists.append(h)
        p.drawn = 0
        return p.view
    p.fw.mock('scroll_view_create', create)
    return lists


@pytest.mark.parametrize('first,lists', [(2, 2), (ADDON_ROWS, 1)])
def test_a_short_first_page_is_drawn_again_with_the_next(fw, first, lists):
    p = Page(fw)
    made = sized(p)
    p.answer(msg=b'pages', cursor=b'c0', rows=rows_of(0, first))
    assert p.drawn == first + 1  # its rows and Loading…
    p.answer(rows=rows_of(first, 2))
    # a short page's list was shrunk to its rows: made again; a full one's rows are added in place of Loading…
    assert len(made) == lists and p.top.n == first + 2 and p.drawn == (first + 2 if lists == 2 else first + 3)
    assert len(fw.calls('widget_destroy')) == 2 - lists


def search_box(fw):
    """A page whose first row is a search, its box open from the title bar's icon, and the rows its level drew."""
    p = Page(fw)
    edit = block(fw, size=4096)
    fw.mock('widget_factory_create_widget', lambda f, kind, *_: edit if C.string_at(kind) == b'edit' else p.view)
    p.answer(rows=[SEARCH, item(1)])
    shown = p.drawn
    fw.fn('addon__bar_tapped', C.c_int, C.c_void_p, C.c_void_p)(G_FIND, None)
    fw.fn('addon__go', C.c_int, C.c_void_p)(None)
    assert p.pg.edit == edit and p.pg.view is None
    return p, edit, shown


def test_leaving_the_search_box_shows_its_level_again(fw):
    p, _, shown = search_box(fw)
    fw.fn('addon__search_left', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    fire(p)
    assert p.pg.view and not p.pg.edit and p.pg.depth == 1 and p.drawn == shown


def test_the_search_boxs_blur_after_its_ok_keeps_the_search(fw):
    p, _, _ = search_box(fw)
    fw.mock('widget_get_text_utf8', lambda w, out, n, *_: C.memmove(out, b'abc\0', 4) and 0)
    fw.fn('addon__searched', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    fw.fn('addon__search_left', C.c_int, C.c_void_p, C.c_void_p)(None, None)  # the keyboard's close blurs it
    fire(p)
    assert p.pg.depth == 2 and p.top.op == b'search' and p.top.args == b'\tabc'


def test_return_in_the_search_box_empties_it_and_stays(fw):
    p, edit, _ = search_box(fw)
    keyup = fw.fn('addon__keyup', C.c_int, C.c_void_p, C.c_void_p)
    timers = p.timers
    assert keyup(None, key_event(CENTRE)) == 0 and p.timers == timers  # stock's
    assert keyup(None, key_event(RETURN)) == 11 and p.timers == timers + 1  # RET_STOP: its leave, next pass
    p.back()
    texts = [C.string_at(a[1]) for _, a in fw.calls('widget_set_text_utf8') if a[0] == edit]
    assert texts[-1] == b'' and (edit, 0) in [a[:2] for _, a in fw.calls('widget_set_focused')]
    assert p.backs == 0 and p.pg.depth == 1


def test_a_remote_row_opens_the_apps_code_over_its_page(fw):
    p = Page(fw)
    p.world.files[b'/tmp/q2-foo.state'] = qr_state()
    p.answer(rows=[(b'remote', b'', b'Phone', b'', b'', b'')])
    code = block(fw, size=4096)
    fw.mock('window_create', lambda *_: code)
    p.click(0)
    qp = fw.var('addon__qp', Qp)
    assert qp.page == code and C.string_at(qp.state) == b'/tmp/q2-foo.state' and C.string_at(qp.hex) == HEX21
    assert p.pg.page == p.page and p.pg.depth == 1 and p.backs == 0


def test_a_page_that_cant_open_leaves_nothing_behind(fw):
    p = Page(fw, opens=False)
    fw.mock('window_create', lambda *_: 0)
    fw.fn('addon_open', C.c_int, C.c_void_p, C.c_void_p)(0, None)
    assert not p.pg.page and not p.pg.lv and not p.pg.f and p.world.of('system') == []  # nor the app started
    fw.mock('window_create', lambda *_: p.page)
    fw.fn('addon_open', C.c_int, C.c_void_p, C.c_void_p)(0, None)
    assert p.pg.page == p.page and p.top.op == b'menu'


@pytest.mark.parametrize('job,stage,running,opens', [
    (JOB_REMOVE, 4, True, False),   # its folder being deleted
    (JOB_INSTALL, 3, True, False),  # an update's files being moved into place
    (JOB_INSTALL, 1, False, False),  # a download for a stopped app: launch() would be refused, a dead page
    (JOB_INSTALL, 1, True, True),   # a download: the old app still runs, its page works
])
def test_a_page_the_app_store_is_replacing_waits_for_it(fw, job, stage, running, opens):
    p = Page(fw, opens=False)
    ap(fw).a[0].launched = int(running)
    shelf(fw, b'me/foo')
    sh = fw.var('netupdate__sh', Sh)
    sh.running, sh.job, sh.app, sh.stage = 1, job, 0, stage
    fw.fn('addon_open', C.c_int, C.c_void_p, C.c_void_p)(0, None)
    if opens:
        assert p.pg.page == p.page and p.top.op == b'menu' and p.toasts == []
    else:
        assert not p.pg.page and not p.pg.lv and p.toasts == [b'Wait until the App Store finishes']
    assert p.world.of('system') == []  # the app isn't started in its folder either way


@pytest.mark.parametrize('job, stage', [(JOB_INSTALL, 1), (JOB_REMOVE, 4)])
def test_an_app_the_app_store_isn_t_working_on_opens(fw, job, stage):
    p = Page(fw, opens=False)
    shelf(fw, b'me/bar')
    sh = fw.var('netupdate__sh', Sh)
    sh.running, sh.job, sh.app, sh.stage = 1, job, 0, stage
    fw.fn('addon_open', C.c_int, C.c_void_p, C.c_void_p)(0, None)
    assert p.pg.page == p.page and not p.toasts and p.request().endswith(b'\tmenu\n')


def test_a_network_row_the_app_store_is_replacing_waits_for_it(fw):
    # A Network Services row presses as Streaming's does: a remove's files going, no page and the App Store's toast
    p = Page(fw, b'name=Foo\nrow=network\n', opens=False)
    assert fw.fn('addon_network', C.c_int)() == 1
    shelf(fw, b'me/foo')
    sh = fw.var('netupdate__sh', Sh)
    sh.running, sh.job, sh.app, sh.stage = 1, JOB_REMOVE, 0, 4
    fw.fn('addon_network_open', C.c_int, C.c_void_p, C.c_void_p)(0, None)
    assert not p.pg.page and not p.pg.lv and p.toasts == [b'Wait until the App Store finishes']
    assert p.world.of('system') == []


@pytest.mark.parametrize('manifest,path,logs', [
    (b'name=Foo\nscrobble=0\n', b'/mnt/mmc/.foo/a.flac', 0),
    (b'name=Foo\r\nscrobble=0\r\n', b'/mnt/mmc/.foo/a.flac', 0),  # a Windows editor's line ends
    (b'name=Foo\nscrobble=1\n', b'/mnt/mmc/.foo/a.flac', 1),
    (b'name=Foo\n', b'/mnt/mmc/.foo/a.flac', 1),
    (b'name=Foo\nscrobble=no\n', b'/mnt/mmc/.foo/a.flac', 1),  # as text: only 0 keeps them out
    (b'name=Foo\nscrobble=0\n', b'/mnt/mmc/Music/a.flac', 1),  # outside any app's folder
    (b'name=Foo\nscrobble=0\n', b'/mnt/mmc/.bar/a.flac', 1),   # an app folder with no manifest
    (b'name=Foo\nscrobble=0\n', b'/mnt/mmc/.foo', 1),
])
def test_an_app_keeps_its_folders_songs_out_of_the_scrobble_log(fw, manifest, path, logs):
    card(fw, foo=manifest)
    assert fw.fn('addon_scrobbles', C.c_int, C.c_char_p)(path) == logs


def test_a_retired_app_does_not_start_logging_its_songs(fw):
    world = card(fw, downpic=b'name=Old\nscrobble=0\n')
    logs = fw.fn('addon_scrobbles', C.c_int, C.c_char_p)
    assert not logs(b'/mnt/mmc/.downpic/album/song.flac')
    assert b'/mnt/mmc/.downpic/q2app' not in world.names.values()
    del world.files[b'/mnt/mmc/.downpic/q2app']
    assert logs(b'/mnt/mmc/.downpic/album/song.flac')


SYNCED = b'/mnt/mmc/Jellyfin/Broadcast/Tender Buttons/01 - Tears.flac'


@pytest.mark.parametrize('manifest,path,told', [
    (b'name=Foo\nfavdir=Jellyfin\n', SYNCED, True),
    (b'name=Foo\r\nfavdir=Jellyfin\r\n', SYNCED, True),  # a Windows editor's line ends
    (b'name=Foo\n', SYNCED, False),  # no favdir: the app hears of no hearts
    (b'name=Foo\nfavdir=Jellyfin\n', b'/mnt/mmc/Music/a.flac', False),
    (b'name=Foo\nfavdir=Jellyfin\n', b'/mnt/mmc/Jellyfin2/a.flac', False),  # a folder that only starts the same
    (b'name=Foo\nfavdir=Jellyfin\n', b'/mnt/mmc/Jellyfin', False),
    (b'name=Foo\nfavdir=Jellyfin\n', b'/mnt/mmc/Jellyfin/../Music/a.flac', False),
    (b'name=Foo\nfavdir=Jellyfin\n', b'/tmp/Jellyfin/a.flac', False),
    (b'name=Foo\nfavdir=Jelly/fin\n', b'/mnt/mmc/Jelly/fin/a.flac', False),  # one folder name, no deeper
    (b'name=Foo\nfavdir=..\n', b'/mnt/mmc/../a.flac', False),
])
def test_a_heart_on_a_song_in_an_apps_favdir_is_told_to_it(fw, manifest, path, told):
    world = card(fw, foo=manifest)
    for on in (1, 0):
        assert fw.fn('addon_fav_path', C.c_int, C.c_char_p, C.c_int)(path, on) == 1
    want = b'\npath\t1\t%s\n\npath\t0\t%s\n' % (path, path)
    assert world.written.get(b'/mnt/mmc/.foo/fav.log') == (want if told else None)


def test_a_heart_is_appended_to_the_presses_the_app_hasnt_taken(fw):
    world = card(fw, foo=b'favdir=Jellyfin\n')
    world.files[b'/mnt/mmc/.foo/fav.log'] = b'item\t1\tabc\n'
    assert fw.fn('addon_fav', C.c_int, C.c_char_p, C.c_char_p, C.c_char_p, C.c_int)(b'foo', b'item', b'def', 7) == 1
    assert world.written[b'/mnt/mmc/.foo/fav.log'] == b'item\t1\tabc\n\nitem\t1\tdef\n'


def test_a_press_after_a_cut_one_starts_a_line_of_its_own(fw):
    world = card(fw, foo=b'favdir=Jellyfin\n')
    world.files[b'/mnt/mmc/.foo/fav.log'] = b'\nitem\t1\tab'  # a write the card cut short
    fw.fn('addon_fav', C.c_int, C.c_char_p, C.c_char_p, C.c_char_p, C.c_int)(b'foo', b'path', SYNCED, 0)
    assert world.written[b'/mnt/mmc/.foo/fav.log'].split(b'\n') == [b'', b'item\t1\tab', b'path\t0\t' + SYNCED, b'']


def test_a_heart_the_card_wont_take_says_so(fw):
    world = card(fw, foo=b'favdir=Jellyfin\n')
    world.fail_write = lambda name: True
    assert fw.fn('addon_fav_path', C.c_int, C.c_char_p, C.c_int)(SYNCED, 1) == 0


@pytest.mark.parametrize('app,key', [(b'../x', b'k'), (b'', b'k'), (b'foo', b'k' * 600)])
def test_a_heart_for_no_app_or_a_key_too_long_is_never_written(fw, app, key):
    world = card(fw, foo=b'favdir=Jellyfin\n')
    assert fw.fn('addon_fav', C.c_int, C.c_char_p, C.c_char_p, C.c_char_p, C.c_int)(app, b'item', key, 1) == 0
    assert not [n for n in world.written if n.endswith(b'fav.log')]


def goes(fw, path):
    return fw.fn('addon_goes', C.c_int, C.c_char_p)(path)


def test_go_to_outside_an_apps_folder_is_stocks(fw):
    Page(fw, opens=False)
    assert goes(fw, b'/mnt/mmc/Music/a.flac') == 1


def test_go_to_in_an_apps_folder_needs_its_say_so(fw):
    Page(fw, b'name=Foo\ngoto=1\n', opens=False)
    assert goes(fw, b'/mnt/mmc/.foo/a.flac') == 1
    assert goes(fw, b'/mnt/mmc/.nope/a.flac') == 0


def test_no_goto_in_the_manifest_no_go_to(fw):
    Page(fw, b'name=Foo\n', opens=False)
    assert goes(fw, b'/mnt/mmc/.foo/a.flac') == 0


def goto(fw, path, title=b'T', album=1):
    return fw.fn('addon_goto', C.c_int, C.c_char_p, C.c_char_p, C.c_int)(path, title, album)


def test_go_to_opens_the_apps_page_at_the_song(fw):
    p = Page(fw, b'name=Foo\ngoto=1\n', opens=False)
    assert goto(fw, b'/mnt/mmc/.foo/a%b.flac') == 1
    assert p.top.op == b'goto' and p.top.args == b'\talbum\t/mnt/mmc/.foo/a%25b.flac' and p.top.title == b'T' and p.top.base == 31


def test_go_to_during_the_apps_remove_waits_and_stock_s_go_to_doesnt_run(fw):
    # Go to on a song of an app the App Store is removing toasts and returns 1, so stock's own Go to doesn't run
    p = Page(fw, b'name=Foo\ngoto=1\n', opens=False)
    shelf(fw, b'me/foo')
    sh = fw.var('netupdate__sh', Sh)
    sh.running, sh.job, sh.app, sh.stage = 1, JOB_REMOVE, 0, 4
    assert goto(fw, b'/mnt/mmc/.foo/a.flac') == 1
    assert not p.pg.page and p.toasts == [b'Wait until the App Store finishes']


def test_go_to_artist_with_no_title_is_titled_by_the_app(fw):
    p = Page(fw, b'name=Foo\ngoto=1\n', opens=False)
    assert goto(fw, b'/mnt/mmc/.foo/a.flac', b'', 0) == 1
    assert p.top.args.startswith(b'\tartist\t') and p.top.title == b'Foo'


def test_go_to_replaces_the_page_already_open(fw):
    p = Page(fw, b'name=Foo\ngoto=1\n')
    p.answer(rows=[item(1)])
    assert goto(fw, b'/mnt/mmc/.foo/a.flac') == 1
    assert p.pg.depth == 1 and p.top.op == b'goto' and len(fw.calls('window_manager_close_window_force')) == 1


def test_go_to_over_an_apps_covers_closes_them_with_the_page_they_read(fw):
    """Now Playing over an app's covers, and Go to Artist there: the covers stayed up under it with their page gone, and
    Centre on one read the page's level through a null pointer, so the player crashed and the Q2 restarted."""
    from test_coverflow import CLASSIC, Cf, Ui, themed
    themed(fw, CLASSIC), Ui(fw), Deques(fw)
    p = Page(fw, b'name=Foo\ngoto=1\n')
    fw.mock('window_create', lambda *_: block(fw, size=4096))  # a window of its own for the covers and the new page
    fw.mock('window_manager_get_top_window', lambda *_: p.page)
    p.answer(msg=b'covers', rows=rows_of(0, 5))
    covers, old = fw.var('cf', Cf).page, p.pg.page
    assert covers and covers != old
    assert goto(fw, b'/mnt/mmc/.foo/a.flac', album=0) == 1
    assert [a[1] for _, a in fw.calls('window_manager_close_window_force')] == [covers, old]
    assert p.pg.depth == 1 and p.top.op == b'goto'


@pytest.mark.parametrize('row', [0, 4, -1])
def test_a_press_on_covers_with_no_page_under_them_only_closes_them(fw, row):
    p = Page(fw, opens=False)
    assert fw.fn('addon_cover_press', C.c_int, C.c_int)(row) == 0
    assert not p.pg.leave and not p.pg.go and not p.pg.page


class Qa(C.Structure):
    _fields_ = [('app', C.c_void_p), ('loads', C.c_uint)]


def more(fw, manifest, loads=0):
    # An app's queue playing (its .play's start noted, loads queue loads since), and Now Playing's ⋯.
    p = Page(fw, manifest, opens=False)
    qa = fw.var('addon__qa', Qa)
    qa.app, qa.loads = C.addressof(p.ap.a[0]), fw.var('playback_loads', C.c_uint).value
    fw.var('playback_loads', C.c_uint).value += loads
    return p, fw.fn('addon_more', C.c_int)()


def test_now_playings_more_opens_the_apps_page_at_its_op(fw):
    p, opened = more(fw, b'name=Foo\nmore=playlists My Playlists\n')
    assert opened == 1 and p.pg.depth == 1 and p.top.op == b'playlists' and p.top.args == b'' and p.top.title == b'My Playlists'
    assert p.request().endswith(b'\tplaylists\n')


def test_more_with_no_title_is_titled_by_the_app(fw):
    p, opened = more(fw, b'name=Foo\nmore=playlists\n')
    assert opened == 1 and p.top.title == b'Foo'


def test_more_is_stocks_once_the_apps_binary_is_gone(fw):
    p = Page(fw, b'name=Foo\nmore=playlists\n', opens=False)
    qa = fw.var('addon__qa', Qa)
    qa.app, qa.loads = C.addressof(p.ap.a[0]), fw.var('playback_loads', C.c_uint).value
    del p.world.files[b'/mnt/mmc/.foo/q2-foo']
    assert fw.fn('addon_more', C.c_int)() == 0 and not p.pg.page


@pytest.mark.parametrize('manifest,loads', [
    (b'name=Foo\n', 0),                                 # no more=: stock's ⋯
    (b'name=Foo\nmore=playlists\n', 1),                 # another queue loaded since
    (b'name=Foo\nmore= Playlists\n', 0),                # no op
    (b'name=Foo\nmore=' + b'p' * 16 + b' P\n', 0),       # an op too long for a level
])
def test_more_is_stocks_unless_the_app_says_and_its_queue_plays(fw, manifest, loads):
    p, opened = more(fw, manifest, loads)
    assert opened == 0 and not p.pg.page


def test_more_with_no_app_queue_is_stocks(fw):
    Page(fw, b'name=Foo\nmore=playlists\n', opens=False)
    assert fw.fn('addon_more', C.c_int)() == 0


def test_more_replaces_the_apps_page_already_open(fw):
    p, _ = more(fw, b'name=Foo\nmore=playlists\n')
    p.answer(rows=[item(1, b'list')])
    p.click(0)
    assert fw.fn('addon_more', C.c_int)() == 1
    assert p.pg.depth == 1 and p.top.op == b'playlists' and len(fw.calls('window_manager_close_window_force')) == 1


@pytest.mark.parametrize('manifest,stock', [(b'name=Foo\nmore=playlists\n', 0), (b'name=Foo\n', 1)])
def test_now_playings_more_tapped_opens_the_apps_page_instead_of_stocks(fw, scratch, manifest, stock):
    # navigation.c ringnav_dispatch: the click on Now Playing's img_more (Page's lookup finds it at the view).
    p = Page(fw, manifest, opens=False)
    qa = fw.var('addon__qa', Qa)
    qa.app, qa.loads = C.addressof(p.ap.a[0]), fw.var('playback_loads', C.c_uint).value
    C.c_void_p.from_address(C.addressof(fw.var('st', C.c_char)) + scratch['np_win']).value = block(fw, size=4096)
    fw.mock('stock_dispatch_trampoline', lambda *_: 4)
    event = C.create_string_buffer(0x40)
    struct.pack_into('<i', event, O['EVENT_TYPE'], O['EVT_CLICK'])
    fw.fn('ringnav_dispatch', C.c_int, C.c_void_p, C.c_void_p)(p.view, C.addressof(event))
    assert (p.pg.page == p.page) == (not stock) and len(fw.calls('stock_dispatch_trampoline')) == stock


def test_a_tap_elsewhere_while_an_app_s_queue_plays_is_the_control_s(fw, scratch):
    p = Page(fw, b'name=Foo\nmore=playlists\n', opens=False)
    qa = fw.var('addon__qa', Qa)
    qa.app, qa.loads = C.addressof(p.ap.a[0]), fw.var('playback_loads', C.c_uint).value
    C.c_void_p.from_address(C.addressof(fw.var('st', C.c_char)) + scratch['np_win']).value = block(fw, size=4096)
    fw.mock('stock_dispatch_trampoline', lambda *_: 4)
    event = C.create_string_buffer(0x40)
    struct.pack_into('<i', event, O['EVENT_TYPE'], O['EVT_CLICK'])
    fw.fn('ringnav_dispatch', C.c_int, C.c_void_p, C.c_void_p)(block(fw, size=4096), C.addressof(event))
    assert not p.pg.page and len(fw.calls('stock_dispatch_trampoline')) == 1


def test_a_url_queue_marks_its_queue_the_apps(fw, mcl, songs):
    s = Stream(fw, mcl, songs)
    s.world.files[b'/tmp/q2-foo.urls'] = b'#Q2URLS/1\tstart=0\nhttps://x/a.flac\tA\n'
    s.play(b'1 /tmp/q2-foo.urls\n')
    loads = s.loaded.value
    # toolsFreeStSongInfo at its stock address (tidal.c's define): a ret there for the test, put back after
    free_rec = int(re.findall(r'toolsFreeStSongInfo \(\(void \(\*\)\(void \*\)\)(0x[0-9a-f]+)u\)',
                              (host.ROOT/'patch/tidal.c').read_text())[0], 16)
    claim(free_rec)
    saved = C.string_at(free_rec, 1)
    C.memmove(free_rec, b'\xc3', 1)
    try:
        s.step()
        s.step()
    finally:
        C.memmove(free_rec, saved, 1)
    qa = fw.var('addon__qa', Qa)
    assert s.loaded.value == loads + 1 and qa.app == C.addressof(ap(fw).a[0]) and qa.loads == s.loaded.value
    # handed to stock as a start nobody pressed: press_natural up as Now Playing loads the queue, down again after
    assert [natural for _, natural in s.loads] == [1] and fw.var('press_natural', C.c_int).value == 0


def test_a_stream_session_marks_its_queue_the_apps(fw, mcl, songs):
    s = started(fw, mcl, songs)
    qa = fw.var('addon__qa', Qa)
    assert qa.app == C.addressof(ap(fw).a[0]) and qa.loads == s.loaded.value


def test_a_playlist_session_marks_its_queue_the_apps(fw, mcl, songs):
    s = playlist(fw, mcl, songs, A)
    s.land(A)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    qa = fw.var('addon__qa', Qa)
    assert s.loads and qa.app == C.addressof(ap(fw).a[0]) and qa.loads == s.loaded.value


def test_a_url_queue_the_app_cannot_play_marks_nothing(fw, mcl, songs):
    s = Stream(fw, mcl, songs)
    s.world.files[b'/tmp/q2-foo.urls'] = b'#Q2URLS/1\tstart=0\n'  # no songs: app_urls_play plays nothing
    s.play(b'1 /tmp/q2-foo.urls\n')
    s.step()
    s.step()
    assert not fw.var('addon__qa', Qa).app


def test_go_to_a_path_too_long_for_a_level_opens_nothing(fw):
    p = Page(fw, b'name=Foo\ngoto=1\n', opens=False)
    assert goto(fw, b'/mnt/mmc/.foo/' + b'a' * 400) == 0 and not p.pg.page


def test_an_app_gone_from_the_card_says_so(fw):
    p = Page(fw, opens=False)
    del p.world.files[b'/mnt/mmc/.foo/q2-foo']
    fw.fn('addon_open', C.c_int, C.c_void_p, C.c_void_p)(0, None)
    assert p.top.state == K_ERROR and p.top.note == b"Foo isn't on the card" and p.world.of('system') == []


PRESSES = {b'library': lambda fw, k: fw.fn('addon_lib_open', C.c_int, C.c_void_p, C.c_void_p)(k, None),
           b'network': lambda fw, k: fw.fn('addon_network_open', C.c_int, C.c_void_p, C.c_void_p)(k, None),
           b'games': lambda fw, k: fw.fn('addon_game_start', C.c_int, C.c_int)(k)}


@pytest.mark.parametrize('row', PRESSES)
def test_an_app_s_library_or_games_row_opens_its_page(fw, row):
    p = Page(fw, b'name=Foo\nrow=%s\n' % row, opens=False)
    assert ap(fw).cnt[0] == 0  # no Streaming row
    for k in (5, -1, 0):  # a row past the list opens nothing
        PRESSES[row](fw, k)
        assert bool(p.pg.page) == (k == 0)
    assert p.pg.page == p.page and (p.top.op, p.top.title) == (b'menu', b'Foo') and not fw.calls('fw_fork')
    assert p.world.of('system') == [(b'Q2_APP_DIR=/mnt/mmc/.foo /bin/sh /mnt/mmc/.foo/run',)]  # the app started, as from Streaming


@pytest.mark.parametrize('row', [b'streaming', *PRESSES])
def test_an_install_s_toast_leaves_the_open_page_s_rows_on_their_apps(fw, row):
    """The App Store's "... is ready in ..." comes at the install's end, over whatever page is open:
    one whose rows hold their places by name keeps them, though the new app's name comes first."""
    p = Page(fw, b'name=Foo\nrow=%s\n' % row, opens=False)  # the page built, Foo its only app row
    p.world.files.update({b'/mnt/mmc/.bar/q2app': b'name=Bar\nrow=%s\n' % row, b'/mnt/mmc/.bar/q2-bar': b'ELF'})
    p.world.dirs[b'/mnt/mmc'].append(b'.bar')
    where = {b'streaming': b'Streaming', b'library': b"Library's Apps", b'games': b"Library's Games",
             b'network': b'Network Services'}[row]
    assert fw.fn('addon_where', C.c_char_p, C.c_char_p)(b'bar') == where
    PRESSES.get(row, lambda fw, k: fw.fn('addon_open', C.c_int, C.c_void_p, C.c_void_p)(k, None))(fw, 0)
    assert p.top.title == b'Foo'
    assert scan(fw) == (2 if row == b'streaming' else 0)  # the next build lists Bar, first
    assert names(fw, 'addon_name')[1] == (b'Bar' if row == b'streaming' else None)


def test_a_row_past_the_list_opens_nothing(fw):
    p = Page(fw, opens=False)
    fw.fn('addon_open', C.c_int, C.c_void_p, C.c_void_p)(5, None)
    fw.fn('addon_open', C.c_int, C.c_void_p, C.c_void_p)(-1, None)
    assert not p.pg.page


def test_a_qr_app_shows_its_code_at_the_first_answer(fw):
    p = Page(fw, b'name=Foo\nqr=1\n')
    del p.world.files[b'/tmp/q2-foo']  # not running yet, so it starts
    qp = fw.var('addon__qp', Qp)
    p.answer(rows=[item(1)])
    assert qp.page and p.pg.code == 0


class Qr:
    def __init__(self, fw, raw):
        self.fw, self.texts, self.shown, self.widths = fw, [], {}, {}
        self.world = World(fw, {} if raw is None else {b'/tmp/q2-a.state': raw})
        self.ids = [100]
        def widget(*_):
            self.ids[0] += 8
            return self.ids[0]
        def view(factory, kind, parent, x, y, w, *_):  # its height is a seventh argument, past a stub's six
            made = widget()
            self.widths[made] = w
            return made
        fw.mock('window_create', lambda *_: 99)
        fw.mock('widget_factory_create_widget', view)
        fw.mock('hscroll_label_create', widget)
        fw.mock('widget_set_text_utf8', lambda w, s, *_: self.texts.append(C.string_at(s)))
        fw.mock('widget_set_visible', lambda w, on, *_: self.shown.__setitem__(w, on))
        self.qp = fw.var('addon__qp', Qp)
        fw.fn('addon__qr_open', None, C.c_char_p, C.c_char_p)(b'/tmp/q2-a.state', b'Title')

    def again(self, raw):
        self.world.files[b'/tmp/q2-a.state'] = raw
        self.fw.fn('addon__qr_refresh', None)()

    @property
    def code(self):
        return self.shown.get(self.qp.qr)


HEX21 = b'f' * (6 * 21)


def qr_state(size=21, code=HEX21, addr=b'192.168.1.2:8080', pin=b'548001', note=b'Hi'):
    return b'addr=%s\nhold=1\npin=%s\nnote=%s\nqrsize=%d\nqr=%s\n' % (addr, pin, note, size, code)


def test_a_code_shows_with_its_address_and_spaced_pin(fw):
    q = Qr(fw, qr_state())
    assert q.code == 1 and C.string_at(q.qp.hex) == HEX21 and q.qp.size == 21
    assert b'192.168.1.2:8080' in q.texts and b'548 001' in q.texts and b'Hi' in q.texts


def test_no_pin_hides_its_caption(fw):
    # an app whose sign-in needs no PIN (one approved in the account, say) has no "PIN" over nothing
    q = Qr(fw, qr_state(pin=b''))
    assert q.code == 1 and q.shown.get(q.qp.pinl) == 0
    q.again(qr_state())
    assert q.shown.get(q.qp.pinl) == 1 and b'548 001' in q.texts


def test_a_pin_of_another_length_shows_as_it_is(fw):
    assert b'12345' in Qr(fw, qr_state(pin=b'12345')).texts


@pytest.mark.parametrize('raw,say', [
    (None, b'Not running'), (b'', b'Not running'),
    (b'hold=1\n', b'Connect the Q2 to Wi-Fi'),
    (b'addr=x\n', b'No code yet'),
    (qr_state(size=20), b'No code yet'), (qr_state(size=178), b'No code yet'),
    (qr_state(code=HEX21[:-1]), b'No code yet'), (qr_state(code=HEX21 + b'f'), b'No code yet'),
    (qr_state(addr=b''), b'Connect the Q2 to Wi-Fi'),
])
def test_no_code_says_why(fw, raw, say):
    q = Qr(fw, raw)
    assert not q.code and say in q.texts


def test_a_code_longer_than_its_buffer_is_cut_and_never_shown(fw):
    q = Qr(fw, qr_state(size=61, code=b'f' * (16 * 61)))
    assert not q.code and len(C.string_at(q.qp.hex)) < QR_HEX


@pytest.mark.parametrize('state', [
    qr_state(size=49, code=b'f' * (13 * 49)).replace(b'hold=1\n', b'') + b'hold=1\n',  # after the longest qr=
    b'note=' + b'n' * 120 + b'\nhold=1\n',                                              # after a long note=
])
def test_hold_anywhere_in_the_status_file_holds(fw, state):
    world, a = running(fw, state)
    addon_poll(fw, world)
    assert a.hold == 1 and [c[1][:3] for c in fw.calls('reset_poweroptions_timer')] == [(1, 1, 0)]


def test_the_same_file_again_writes_nothing(fw):
    q = Qr(fw, qr_state())
    count = len(q.texts)
    fw.fn('addon__qr_refresh', None)()
    assert len(q.texts) == count


def test_closing_the_code_frees_it(fw):
    q = Qr(fw, qr_state())
    fw.fn('addon__qr_closed', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert not q.qp.page and not q.qp.hex


def qr_rects(fw, q):
    lcd, canvas = block(fw, size=4096), block(fw, size=4096)
    C.c_void_p.from_address(canvas + CANVAS_LCD).value = lcd
    rects = []
    fw.mock('canvas_fill_rect', lambda c, x, y, w, h, *_: rects.append((x, y, w, h)))
    fw.fn('addon_paint', None, C.c_void_p, C.c_void_p)(q.qp.qr, canvas)
    return rects


def test_a_full_row_of_modules_is_one_rectangle(fw):
    q = Qr(fw, qr_state())
    m, o = 186 // 25, (186 - 186 // 25 * 21) // 2
    assert qr_rects(fw, q) == [(o, o + y * m, 21 * m, m) for y in range(21)]


def test_modules_read_from_the_high_bit_and_a_bad_digit_is_blank(fw):
    code = b'800000' + b'000000' * 19 + b'0z8000'
    q = Qr(fw, qr_state(code=code))
    m, o = 7, (186 - 7 * 21) // 2
    assert qr_rects(fw, q) == [(o, o, m, m), (o + 8 * m, o + 20 * m, m, m)]


def test_hostile_status_files(fw):
    q = Qr(fw, b'')
    samples = [qr_state(), qr_state(size=25, code=b'a' * (7 * 25)), qr_state(size=49, code=b'0f' * 318 + b'0')]
    lcd, canvas = block(fw, size=4096), block(fw, size=4096)
    C.c_void_p.from_address(canvas + CANVAS_LCD).value = lcd
    paint = fw.fn('addon_paint', None, C.c_void_p, C.c_void_p)
    for raw in hostile(45, samples, 800, b'0af=z\n ', 120, b'\n'):
        q.again(raw)
        if q.code:
            paint(q.qp.qr, canvas)  # a hidden widget isn't painted


def test_the_code_is_read_again_only_while_the_screen_is_lit(fw):
    q = Qr(fw, qr_state(pin=b'111111'))
    tick = fw.fn('addon__qr_tick', C.c_int, C.c_void_p)
    q.world.files[b'/tmp/q2-a.state'] = qr_state(pin=b'222222')
    lit = fw.var('g_backlight_status', C.c_ubyte)
    lit.value = 0
    assert tick(None) == 8 and b'222 222' not in q.texts  # RET_REPEAT
    lit.value = 1
    assert tick(None) == 8 and b'222 222' in q.texts


def test_return_on_the_code_goes_back(fw):
    q = Qr(fw, qr_state())
    timers = []
    fw.mock('timer_add', lambda fn, *_: timers.append(fn) or len(timers))
    keyup = fw.fn('addon__qr_keyup', C.c_int, C.c_void_p, C.c_void_p)
    assert keyup(None, key_event(CENTRE)) == 0 and timers == []
    assert keyup(None, key_event(RETURN)) == 11 and len(timers) == 1  # RET_STOP: its leave, next pass
    assert not fw.calls('navigator_back')
    C.CFUNCTYPE(C.c_int, C.c_void_p)(timers[0])(None)
    assert len(fw.calls('navigator_back')) == 1 and q.qp.leave == 0


def test_a_code_page_that_cant_open_keeps_nothing(fw):
    World(fw)
    fw.mock('window_create', lambda *_: 0)
    fw.fn('addon__qr_open', None, C.c_char_p, C.c_char_p)(b'/tmp/q2-a.state', b'Title')
    qp = fw.var('addon__qp', Qp)
    assert not qp.page and not qp.hex and not qp.timer


@pytest.fixture(scope='module')
def settings_read(library):
    """navigation.c's st.settings_read in this build (test_navigation.py's scratch): theme() reads config.ini once."""
    return host.offsets(library.parent/'navigation.o', 'scratch_t')['settings_read']


def boot(fw, settings_read, theme):
    """theme() as a boot under theme has it: config.ini read again at its next use."""
    Config(fw, THEME=theme)
    C.c_int.from_address(C.addressof(fw.var('st', C.c_char)) + settings_read).value = 0


def drawn(fw, paint, rounds=True):
    """What paint(canvas) draws: the rounded plates it asks for, (x, y, w, h, colour), and its fills, (x, y, w, h,
    the colour set then). A canvas that can't round (rounds False) leaves it to fill square ones."""
    lcd, canvas = block(fw, size=4096), block(fw, size=4096)
    C.c_void_p.from_address(canvas + CANVAS_LCD).value = lcd
    plates, fills, ink = [], [], [0]
    def rounded(c, r, g, colour, radius, *_):
        if rounds:
            plates.append((*C.cast(r, C.POINTER(C.c_int))[:4], C.c_uint.from_address(colour).value))
        return 0 if rounds else 1
    fw.mock('canvas_fill_rounded_rect', rounded)
    fw.mock('canvas_set_fill_color', lambda c, colour, *_: ink.__setitem__(0, colour & 0xffffffff))
    fw.mock('canvas_fill_rect', lambda c, *box: fills.append((*(C.c_int(v).value for v in box[:4]), ink[0])))  # ints
    paint(canvas)
    return plates, fills


def paint_of(fw, widget):
    return lambda canvas: fw.fn('addon_paint', None, C.c_void_p, C.c_void_p)(widget, canvas)


def code_in(plate, fills, n=21):
    """A code whose every module is dark (HEX21's), each row one rectangle, centred in the plate drawn inside a
    quiet zone of two modules, its modules as big as that leaves room for; their side."""
    x, y, side, high = plate[:4]
    m = fills[0][3]
    left = fills[0][0] - x
    right = side - left - n * m
    assert side == high and [f[:4] for f in fills] == [(x + left, y + left + r * m, n * m, m) for r in range(n)]
    assert abs(left - right) <= 1 and min(left, right) >= 2 * m and (n + 4) * (m + 1) > side
    return m


def test_classics_code_is_smaller_on_a_shadowed_plate_its_name_the_bars(fw, settings_read):
    looks = []
    for theme in (b'0', b'1'):  # Minimal, then Classic
        boot(fw, settings_read, theme)
        named = len(fw.calls('widget_set_name'))
        q = Qr(fw, qr_state())
        plates, fills = drawn(fw, paint_of(fw, q.qp.qr))
        looks.append(dict(titled=b'_page_title' in [C.string_at(a[1]) for _, a in fw.calls('widget_set_name')[named:]],
                          plates=plates, module=code_in(plates[-1], fills), view=q.widths[q.qp.qr]))
        assert b'Title' in q.texts and plates[-1][2] == q.widths[q.qp.qr]  # the plate is the code's whole view
        fw.fn('addon__qr_closed', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    minimal, classic = looks
    assert not minimal['titled'] and len(minimal['plates']) == 1
    assert classic['titled'] and len(classic['plates']) == 2  # its title the bar's; a shadow first, under the plate
    (sx, sy, sw, sh, shade), (px, py, pw, ph, white) = classic['plates']
    assert sx < px and sy < py and sx + sw > px + pw and sy + sh > py + ph and shade >> 24 < white >> 24
    assert classic['view'] < minimal['view'] and classic['module'] < minimal['module']


def test_classics_progress_bar_is_its_scrubbers_rows(fw, settings_read):
    height = fw.fn('addon__progress_h', C.c_int)
    boot(fw, settings_read, b'0')
    strip = height()  # Minimal's flat strip
    boot(fw, settings_read, b'1')  # Classic, whose scrubber is rows
    gloss = height()
    Page(fw)
    fw.mock('widget_get_prop_int', lambda w, name, default, *_: 250 if C.string_at(name) == b'_pml' else default)
    bars = []
    for h in (strip, gloss):
        bar = block(fw, size=4096)
        C.c_int.from_address(bar + W_W).value, C.c_int.from_address(bar + W_H).value = 300, h
        bars.append(drawn(fw, paint_of(fw, bar)))
    rows = fw.fn('paint_rows_bar', None, C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_int, C.c_int)
    scrubber = drawn(fw, lambda canvas: rows(canvas, 0, 0, 300, gloss, 300 * 250 // 1000))
    # Minimal's strip isn't Classic's bar; Classic's is the scrubber's rows, the played quarter of its width over them
    assert strip != gloss and bars == [([], []), scrubber] and scrubber[1]


@pytest.mark.parametrize('theme', [b'0', b'1'])  # Minimal, Classic
def test_a_canvas_that_cant_round_gets_square_plates(fw, theme):
    Config(fw, THEME=theme)
    q = Qr(fw, qr_state())
    plates, code = drawn(fw, paint_of(fw, q.qp.qr))
    # each plate filled square where it would have been rounded, in its colour, under the same code
    assert plates and drawn(fw, paint_of(fw, q.qp.qr), rounds=False) == ([], plates + code)


def worker(fw, script, connect=0):
    """The app's worker over a socket whose recv hands out script; the reply buffer is req_send's size."""
    world = World(fw)
    req = fw.var('addon__req', Req)
    path = text(b'/tmp/q2-foo.browse.sock')
    req.buf, req.path, req.n, req.len, req.cancel = block(fw, b'Q2SPOT/1\n1\tmenu\n', REPLY_MAX + 2), C.addressof(path), 0, 16, 0
    script = list(script)
    def recv(fd, buf, n, flags, *_):
        piece = script.pop(0) if script else b''
        assert len(piece) <= n and n <= REPLY_MAX + 1 - req.n
        C.memmove(buf, piece, len(piece))
        return len(piece)
    def clock(which, ts, *_):
        world.now += 1
        t = C.cast(ts, C.POINTER(C.c_long))
        t[0], t[1] = world.now, 0
    fw.mock('fw_clock_gettime', clock)
    fw.mock('fw_socket', lambda *_: 5)
    fw.mock('fw_connect', lambda *_: connect)
    fw.mock('fw_select', lambda *_: 1)
    fw.mock('fw_send', lambda fd, buf, n, *_: n)
    fw.mock('fw_recv', recv)
    fw.fn('addon__worker', C.c_void_p, C.c_void_p)(None)
    return req


def test_a_reply_read_to_eof(fw):
    req = worker(fw, [b'Q2SPOT/1\n', b'1\tok\t\t\n'])
    assert req.done == 1 and req.fail == SPOT_OK and C.string_at(req.buf) == b'Q2SPOT/1\n1\tok\t\t\n'


def test_no_socket(fw):
    assert worker(fw, [], connect=-1).fail == SPOT_NOSOCK


def test_a_reply_of_exactly_the_limit_is_whole(fw):
    req = worker(fw, [b'x' * 32768, b'x' * 32768])
    assert req.fail == SPOT_OK and req.n == REPLY_MAX


def test_a_reply_past_the_limit_fails_and_stays_in_its_buffer(fw):
    req = worker(fw, [b'x' * 32768, b'x' * 32768, b'y'])
    assert req.fail == SPOT_FAIL and req.n == REPLY_MAX + 1


@pytest.mark.parametrize('theme, want', [(b'0', b'icon-minimal.png'), (b'2', b'icon.png'), (b'1', b'icon.png')])
def test_a_theme_named_icon_is_taken_under_that_theme(fw, settings_read, theme, want):
    # icon-<theme>.png and icon-40-<theme>.png (theme()->name, lower case) before the plain ones: an app
    # drawn for Minimal's grey discs, its own icon elsewhere. Read at each scan, so a theme change shows
    # at the next. Network Services rows take the 52 px first, as with the plain names.
    boot(fw, settings_read, theme)
    card(fw, vpn=(b'name=Tunnel\nrow=network\n', ('icon.png', 'icon-40.png', 'icon-minimal.png', 'icon-40-minimal.png')))
    assert fw.fn('addon_network', C.c_int)() == 1
    assert fw.fn('addon_network_icon', C.c_char_p, C.c_int)(0) == b'file:///mnt/mmc/.vpn/' + want


def test_a_theme_name_s_space_is_a_dash(fw, settings_read):
    # Classic Modern's icon is icon-classic-modern.png: a file name with no space in it
    boot(fw, settings_read, b'3')
    card(fw, vpn=(b'name=Tunnel\nrow=network\n', ('icon.png', 'icon-classic-modern.png')))
    assert fw.fn('addon_network', C.c_int)() == 1
    assert fw.fn('addon_network_icon', C.c_char_p, C.c_int)(0) == b'file:///mnt/mmc/.vpn/icon-classic-modern.png'


def test_a_15_letter_id_s_classic_modern_icon_keeps_its_whole_name(fw, settings_read):
    # file:///mnt/mmc/.<id>/icon-40-classic-modern.png is 59 bytes for the longest id: cut short, the row names no file
    boot(fw, settings_read, b'3')
    card(fw, abcdefghijklmno=(b'name=Long\n', ('icon-40-classic-modern.png',)))
    scan(fw)
    assert ap(fw).a[0].icon == b'file:///mnt/mmc/.abcdefghijklmno/icon-40-classic-modern.png'


def test_a_theme_icon_alone_is_taken_too(fw, settings_read):
    # an app with only its 40 px Minimal icon: that, under Minimal, before the plain 52 px
    boot(fw, settings_read, b'0')
    card(fw, vpn=(b'name=Tunnel\nrow=network\n', ('icon.png', 'icon-40-minimal.png')))
    assert fw.fn('addon_network', C.c_int)() == 1
    assert fw.fn('addon_network_icon', C.c_char_p, C.c_int)(0) == b'file:///mnt/mmc/.vpn/icon-40-minimal.png'
