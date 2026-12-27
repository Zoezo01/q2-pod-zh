"""End to end, card apps through USB storage and the Stop on an app's own page (docs/manual/guide.html, USB Storage; docs/internals.md,
wifi=1): what runs again once the card is back is what the card holds then, once each, and an app the user stopped stays
stopped until its link has been gone. The card and its apps are test_addon's, the link test_addon_wifi's."""
import ctypes as C

import pytest

from test_addon import ap, card, scan
from test_addon_page import Page
from test_addon_stream import addon_poll
from test_addon_wifi import DOWN_MS, Link


def starts(world, name):
    """How often the app's run was started."""
    return world.of('system').count((b'Q2_APP_DIR=/mnt/mmc/.%s /bin/sh /mnt/mmc/.%s/run' % (name, name),))


def app(fw, name):
    (a,) = [ap(fw).a[i] for i in range(ap(fw).n) if ap(fw).a[i].id == name]
    return a


def passes(fw, world, link, n):
    """UI loop passes half a second apart, each app's loop up once its run was started."""
    for _ in range(n):
        addon_poll(fw, world)
        for name in (b'foo', b'bar', b'vpn'):
            if any(ap(fw).a[i].id == name and ap(fw).a[i].launched for i in range(ap(fw).n)):
                world.files[b'/tmp/q2-' + name] = b'1234'


def usb(fw, world, up):
    """Stock's USB storage page: opening, before it unmounts the card, and closed."""
    fw.mock('navigator_window_is_exist', lambda name, *_: up and C.string_at(name) == b'usbmode_page')
    fw.var('g_usblink_status', C.c_ubyte).value = 2 if up else 0
    if up:
        def ended(*_):
            for name in (b'foo', b'bar', b'vpn'):
                world.files.pop(b'/tmp/q2-' + name, None)
        fw.mock('sleep_ms', ended)  # each loop, asked to end, ends in the hook's wait
        fw.fn('ringnav_usbmode', C.c_int, *[C.c_void_p] * 4)(None, None, None, None)


@pytest.mark.parametrize('up', [1, 0], ids=['wifi', 'no-wifi'])
def test_after_usb_storage_each_app_still_on_the_card_starts_once_and_a_deleted_one_never(fw, up):
    world = card(fw, foo=b'name=Foo\n', bar=b'name=Bar\n', vpn=b'name=Tunnel\nwifi=1\n')
    link = Link(fw, world, up=up)  # with no link the app that follows it never starts
    scan(fw)
    launch = fw.fn('addon__launch', None, C.c_void_p)
    for name in (b'foo', b'bar'):
        launch(C.addressof(app(fw, name)))
    passes(fw, world, link, 4)
    assert [starts(world, name) for name in (b'foo', b'bar', b'vpn')] == [1, 1, up]

    usb(fw, world, True)
    mounts = world.files.pop(b'/proc/mounts')
    foo = {path: world.files.pop(path) for path in list(world.files) if path.startswith(b'/mnt/mmc/.foo/')}
    world.dirs[b'/mnt/mmc'].remove(b'.foo')
    world.files[b'/mnt/mmc/.bar/q2app'] = b'name=Baz\n'
    passes(fw, world, link, 4)
    usb(fw, world, False)
    passes(fw, world, link, 4)  # the page closed, the card not mounted yet
    assert [starts(world, name) for name in (b'foo', b'bar', b'vpn')] == [1, 1, up]
    world.files[b'/proc/mounts'] = mounts
    passes(fw, world, link, 6)
    assert [starts(world, name) for name in (b'foo', b'bar', b'vpn')] == [1, 2, 2 * up]
    assert app(fw, b'bar').name == b'Baz'  # as the card says now

    world.files.update(foo)  # put back later, over Wi-Fi
    world.dirs[b'/mnt/mmc'].append(b'.foo')
    passes(fw, world, link, 6)
    assert [starts(world, name) for name in (b'foo', b'bar', b'vpn')] == [1, 2, 2 * up]


@pytest.mark.parametrize('how', ['slow', 'error', 'action'])
def test_an_app_that_follows_wifi_stays_stopped_once_its_page_stopped_it(fw, how):
    p = Page(fw, b'name=Foo\nwifi=1\n')
    link = Link(fw, p.world, up=1)
    link.poll(1, 500)
    assert starts(p.world, b'foo') == 1
    if how == 'slow':
        p.world.ms += 3001
        p.tick()
        p.click(0)
    elif how == 'error':
        p.answer(status=b'error')
        p.click(1)
    else:
        p.answer(rows=[(b'action', b'stop', b'Stop', b'', b'', b'')])
        p.click(0)
        p.answer()
    assert p.backs == 1
    p.world.files.pop(b'/tmp/q2-foo', None)  # its loop has ended
    for up, ms in [(1, 500)] * 4 + [(0, 500), (1, 500), (0, 500)]:
        link.poll(up, ms)
    assert starts(p.world, b'foo') == 1  # still up, and a drop too short to count
    link.poll(0, DOWN_MS)
    link.poll(1, 500)
    assert starts(p.world, b'foo') == 2
