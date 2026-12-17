"""A failure in the middle of App Store's Update All, followed by a retry from the same page."""
import pytest

from test_e2e_network import STAGING, AppStore, GitHub, Reply, app_zip, installed, w, zipped  # noqa: F401 (fixture)


@pytest.mark.parametrize('fault', ['damaged', 'interrupted'])
def test_update_all_keeps_completed_apps_and_retries_only_the_outstanding_ones(w, fault):
    w.ui.wifi = 3
    sources = 'me/q2-foo Foo\nme/q2-bar Bar\nme/q2-baz Baz\n'
    saved = {'.foo/settings.cfg': b'volume=3', '.bar/place': b'120', '.baz/favourites': b'Live'}
    installed(w, sources=sources, extra=saved)
    for app in ('bar', 'baz'):
        path = f'.{app}/q2-{app}'
        w.card.put('/mnt/mmc/' + path, b'binary 1', count=False)
        w.card.put(f'/mnt/mmc/.q2/apps/{app}.files', (path + '\n').encode(), count=False)
        w.card.put(f'/mnt/mmc/.q2/apps/{app}.tag', b'1.0', count=False)

    hub = GitHub(w, sources)
    foo, _ = hub.release('me/q2-foo', '1.1', app_zip('binary 2'))
    bar, data = hub.release('me/q2-bar', '1.1', {'.bar/q2-bar': 'binary 2'})
    baz, _ = hub.release('me/q2-baz', '1.1', {'.baz/q2-baz': 'binary 2'})
    if fault == 'damaged':
        w.net.route(bar, Reply(200, zipped({'.bar/q2-bar': 'binary 3'})))
    else:
        w.net.route(bar, Reply(200, data, cut=len(data) // 2))

    def check(pending):
        card = w.card.tree()
        assert STAGING not in w.card.dirs
        assert {path: card[path] for path in saved} == saved
        for app in ('foo', 'bar', 'baz'):
            assert card[f'.{app}/q2-{app}'] == (b'binary 1' if app in pending else b'binary 2')
            assert card[f'.q2/apps/{app}.tag'] == (b'1.0' if app in pending else b'1.1')
            if app in pending:
                assert card[f'.q2/apps/{app}.files'] == f'.{app}/q2-{app}\n'.encode()
            assert store.detail(app.title()) == ('Update' if app in pending else 'Installed')

    store = AppStore(w)
    w.ui.run(500)
    assert store.update_all() == '3 updates'
    store.press(AppStore.ALL)
    w.ui.run(3000)
    # A bad archive is specific to Bar. A lost connection leaves Baz for the next press too.
    if fault == 'damaged':
        assert 'The download is not a usable app' in w.ui.toasts and store.update_all() == '1 update'
        check({'bar'})
        retry = [bar]
    else:
        assert "Can't reach GitHub" in w.ui.toasts and store.update_all() == '2 updates'
        assert baz not in w.net.asked
        check({'bar', 'baz'})
        retry = [bar, baz]

    w.net.route(bar, Reply(200, data))
    before = len(w.net.asked)
    store.press(AppStore.ALL)
    w.ui.run(2000)
    assert [url for url in w.net.asked[before:] if url in (foo, bar, baz)] == retry
    assert store.update_all() is None
    check(set())
