"""End to end, the App Store beside an app or a card that does not wait for it (docs/internals.md, App Store): an app still running
after its 20 s keeps every file, and the rest of Update All goes on; a removal during which the card goes is not called
done; after USB storage the list is the card's that is in then. The Store is test_e2e_network's."""
from test_e2e_network import AppStore, GitHub, app_zip, installed, streaming, w  # noqa: F401 (w)

REFUSED = "Can't write to the card"
SOURCES = 'me/q2-foo Foo\nme/q2-bar Bar\n'


def two(w):  # noqa: F811
    """Foo, running and with a login of its own, and Bar, both installed at 1.0 with 1.1 out."""
    w.ui.wifi = 3
    installed(w, sources=SOURCES, extra={'.foo/login': b'token 1', '.bar/q2-bar': b'binary 1', '.q2/store/apps/bar.files': b'.bar/q2-bar\n',
                                         '.q2/store/apps/bar.tag': b'1.0'})
    hub = GitHub(w, SOURCES)
    hub.release('me/q2-foo', '1.1', app_zip('binary 2'))
    hub.release('me/q2-bar', '1.1', {'.bar/q2-bar': 'binary 2'})
    streaming(w)
    w.card.put('/tmp/q2-foo', b'321')


def of(w, name):  # noqa: F811
    """What the card holds of one app: its folder and the Store's records of it."""
    return {p: data for p, data in w.card.tree().items() if p.startswith((f'.{name}/', f'.q2/store/apps/{name}.'))}


def test_an_app_still_saving_after_twenty_seconds_keeps_its_files_and_update_all_goes_on(w):  # noqa: F811
    two(w)
    stop = w.shell.hooks[0]
    w.shell.hook(r'kill 321 2>/dev/null \|\| rm -f /tmp/q2-foo', lambda m: 0)  # asked, and stays
    store = AppStore(w)
    w.ui.run(500)
    before, since = of(w, 'foo'), w.clock.ms
    store.press(store.ALL)
    w.ui.run(1000)
    assert w.clock.ms - since >= 20_000
    assert of(w, 'foo') == before and of(w, 'bar')['.bar/q2-bar'] == b'binary 2'
    assert store.rows() == [('Bar', 'Installed'), ('Foo', 'Update')] and REFUSED in ' '.join(w.ui.toasts)

    store.press('Foo')
    w.ui.run(1000)
    assert w.ui.toasts[-1] == REFUSED and of(w, 'foo') == before

    w.shell.hooks[0] = stop  # it ends when asked now
    store.press('Foo')
    w.ui.run(1000)
    after = of(w, 'foo')
    assert store.detail('Foo') == 'Installed' and after['.foo/q2-foo'] == b'binary 2' and after['.foo/login'] == b'token 1'


def test_removing_an_app_that_will_not_stop_deletes_nothing(w):  # noqa: F811
    two(w)
    w.card.put('/mnt/mmc/.q2/store/apps/foo.tag', b'1.1', count=False)
    w.shell.hook(r'kill 321 2>/dev/null \|\| rm -f /tmp/q2-foo', lambda m: 0)
    store = AppStore(w)
    w.ui.run(500)
    before = of(w, 'foo')
    for _ in range(2):  # the second press confirms
        store.press('Foo')
    w.ui.run(1000)
    assert w.ui.toasts[-1] == REFUSED and of(w, 'foo') == before and store.detail('Foo') == 'Installed'


def test_a_card_that_goes_as_a_removal_ends_is_no_removal_done(w):  # noqa: F811
    two(w)
    w.card.drop('/tmp/q2-foo')
    w.card.put('/mnt/mmc/.q2/store/apps/foo.tag', b'1.1', count=False)
    store = AppStore(w)
    w.ui.run(500)
    mounts = w.card.files['/proc/mounts']
    w.shell.hook('sync', lambda m: w.card.files.update({'/proc/mounts': b''}))  # after the last deletion, before it is on the card
    for _ in range(2):
        store.press('Foo')
    w.ui.run(1000)
    assert 'Foo removed' not in w.ui.toasts and w.ui.toasts[-1] == REFUSED
    w.card.files['/proc/mounts'] = mounts


def test_after_usb_storage_the_store_lists_and_checks_the_card_that_is_in(w):  # noqa: F811
    two(w)
    store = AppStore(w)
    w.ui.run(500)
    assert store.rows() == [('Bar', 'Update'), ('Foo', 'Update')]
    w.ui.back()
    w.usb()
    for path in [p for p in w.card.files if p.startswith('/mnt/mmc/')]:  # another card
        w.card.drop(path)
    installed(w, tag='1.1', sources='me/q2-foo Foo\n')
    GitHub(w, 'me/q2-foo Foo\n').release('me/q2-foo', '1.2', app_zip('binary 3'))
    store = AppStore(w)
    assert store.rows() == [('Foo', 'Installed')]  # before any answer
    w.ui.run(500)
    assert store.rows() == [('Foo', 'Update')]  # asked again, within the ten minutes a check counts for
