"""A card app types into the active keyboard. A change of field drops queued keys."""
import ctypes as C

import pytest

from conftest import O
from test_addon import SYS_CHMOD, ap, card, scan, syscalls
from test_kb_cursor import GONE, Keyboard, pending
from test_nav_loop import stock_bytes  # noqa: F401 (fixture)
from test_nav_painters import g

PATH = b'/run/q2-typing'


class Input:
    def __init__(self, fw, **kwargs):
        self.k = Keyboard(fw, **kwargs)
        g(fw, 'g_backlight_status', 1)
        self.queue: list[bytes] = []
        self.bound: list[bytes] = []
        self.typed: list[bytes] = []
        self.modes = syscalls(fw)
        fw.mock('fw_socket', lambda *_: 7)
        fw.mock('fw_bind', lambda fd, addr, length, *_: self.bound.append(C.string_at(addr + 2)) or 0)
        fw.mock('fw_recv', self.recv)
        fw.mock('fw_close', lambda *_: self.queue.clear() or 0)
        fw.mock('input_method_commit_text', lambda im, s, *_: self.typed.append(C.string_at(s)) or 0)
        self.poll = fw.fn('typing_poll', None, C.c_int)

    def recv(self, fd, buf, n, flags, *_):
        assert fd == 7 and flags & 0x40
        if not self.queue:
            return -1
        data = self.queue[0] if flags & 2 else self.queue.pop(0)
        n = min(n, len(data))
        C.memmove(buf, data, n)
        return n

    def send(self, data):
        for key in data:
            self.queue.append(bytes([key]))
            self.poll(1)


@pytest.mark.parametrize('manifest,enabled', [(b'root=1\r\ntyping=1\r\n', True), (b'typing=1\n', False),
                                               (b'root=1\n', False), (b'root=1\ntyping=2\n', False)])
def test_the_socket_follows_a_running_input_app(fw, manifest, enabled):
    card(fw, keys=manifest)
    scan(fw)
    a = ap(fw).a[0]
    assert a.typing == enabled
    inp = Input(fw)
    poll = fw.fn('addon_poll', None)
    poll()
    assert not inp.bound
    a.launched, a.polled = 1, inp.k.now
    poll()
    assert inp.bound == ([PATH] if enabled else [])
    assert inp.modes == ([(SYS_CHMOD, PATH, 0o600)] if enabled else [])
    a.launched = 0
    inp.queue.append(b'x')
    poll()
    assert not inp.typed and bool(inp.queue) != enabled


def test_only_single_keys_go_to_the_field_and_wait_for_t9(fw):
    inp = Input(fw)
    pending(inp.k, 19)
    inp.send(b'A')
    assert not inp.typed and inp.queue == [b'A'] and fw.calls('timer_modify')[-1][1][:2] == (19, 1)
    pending(inp.k, 0)
    inp.poll(1)
    inp.send(b' 9?~')
    assert inp.typed == [b'A', b' ', b'9', b'?', b'~']
    assert len(fw.calls('reset_poweroptions_timer')) == 5 and inp.bound == [PATH]
    for bad in (b'xx', b'', b'\0', b'\x7f', b'\xff', b'\n', b'\x03'):
        inp.queue.append(bad)
        inp.poll(1)
    assert len(inp.typed) == 5 and len(fw.calls('reset_poweroptions_timer')) == 5


def test_moves_use_characters_and_clamp_at_both_ends(fw):
    inp = Input(fw, text='AあB', cursor=2)
    for key, at in [(2, 1), (1, 0), (2, 0), (6, 1), (5, 3), (6, 3)]:
        inp.send(bytes([key]))
        assert inp.k.cursor == at and inp.k.selected == (at, at)


def test_delete_and_submit_click_the_active_pages_buttons_and_escape_closes(fw, stock_bytes):
    stock_bytes(O['KEY_LOCKOUT'], 1)
    inp = Input(fw)
    k = inp.k
    panel = k.kb.children[0]
    panel.props['active'] = 1
    for page in panel.children:
        for name in ('key:backspace', 'action'):
            k.ui.add('button', page, name=name)
    clicks = []
    fw.mock('stock_dispatch_trampoline', lambda w, *_: clicks.append(w) or 0)
    inp.send(b'\b\r\x1b')
    assert clicks == [x.addr for x in panel.children[1].children[-2:]]
    assert fw.calls('input_method_request') and not inp.typed


@pytest.mark.parametrize('change', ['closed', 'covered', 'new edit', 'dark', 'locked', 'stopped'])
def test_queued_keys_never_follow_a_focus_change(fw, change):
    inp = Input(fw)
    k = inp.k
    inp.poll(1)
    k.ui.pressed = 1
    inp.send(b'x')
    assert inp.queue == [b'x']
    k.ui.pressed = 0
    if change == 'closed':
        k.event(k.kb, GONE)
    elif change == 'covered':
        k.ui.window('dialog')
    elif change == 'new edit':
        C.c_void_p.from_address(C.addressof(k.im) + O['IM_WIDGET']).value = k.ui.add('edit', None).addr
    elif change == 'dark':
        g(fw, 'g_backlight_status', 0)
    elif change == 'locked':
        g(fw, 'g_lockscreen_pageflag', 1)
    if change != 'closed':
        inp.poll(change != 'stopped')
    assert not inp.typed and not inp.queue and fw.calls('fw_close')[-1][1][0] == 7


@pytest.mark.parametrize('failed', ['fw_socket', 'fw_bind', 'cf_syscall'])
def test_socket_failures_accept_no_keys(fw, failed):
    inp = Input(fw)
    fw.mock(failed, lambda *_: -1)
    inp.send(b'x')
    assert not inp.typed and not fw.calls('fw_recv')
