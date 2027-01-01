"""Card mounts, manual installs and Store updates across the two layouts."""
import ctypes as C

import pytest

from conftest import O, Config
from test_addon import App, ap, bar_icon, png, scan
from test_addon_games import CardGame
from test_addon_page import goes
from test_card_theme import DARK, LIGHT, PAIR, PICK
from test_language import MB, statfs_free
from test_nav_library_pages import Up
from test_nav_loop import Clock, jpeg
from test_netupdate import (Disk, FOO, LISTED_THEMES, MOUNTS, NEEDS_LIST, SOURCES, Sh, Store, app_zip, github, one_app, store_net,
                            theme_rows, theme_store, theme_txt)
from test_scrobble import HEADER, LB_ONLY, LOG, Card, Net, Upload, config, line
from test_system import logo_poll

ROOT = b'/mnt/mmc/'
POD = ROOT + b'.q2/'
APP = POD + b'apps/foo/'
OLD = ROOT + b'.foo/'
PORTABLE = b'name=Portable\nrelocatable=1\r\nroot=1\r\n'
RW = b'/dev/mmcblk4p1 /mnt/mmc exfat rw 0 0\n'


class Volume(Disk):
    """A Disk whose implicit directories also answer stat and access, with a switch for a full card."""
    def __init__(self, fw, files=None):
        super().__init__(fw, {MOUNTS: RW, **(files or {})})
        self.blocked = set()
        errno = fw.fn('fw___errno_location', C.POINTER(C.c_int))

        def access(path, *_):
            name = self.lookup(C.string_at(path))
            if name in self.files or self.folder(name):
                return 0
            errno()[0] = 2
            return -1

        def stat(version, path, out, *_):
            if access(path):
                return -1
            C.cast(out, C.POINTER(C.c_uint))[5] = 0o100644 if self.lookup(C.string_at(path)) in self.files else 0o040755
            return 0

        fw.mock('fw_access', access)
        fw.mock('fw___xstat', stat)
        self.mount = fw.fn('card_prepare', None)
        self.away = fw.fn('addon_card_away', None)

    def lookup(self, path):
        return path

    def rename(self, a, b, *_):
        if C.string_at(a) in self.blocked:
            return -1
        return super().rename(a, b)

    def again(self):
        self.away()
        self.log.clear()
        self.mount()


def test_empty_card_and_second_mount_need_no_files(fw):
    card = Volume(fw)
    card.mount()
    card.again()
    assert card.files == {MOUNTS: RW} and not card.of('mkdir') and not card.of('rename')


def test_an_existing_card_moves_only_known_files_once(fw):
    keep = {ROOT + k: b'personal' for k in (b'Books/book', b'Music/song', b'Radio/live', b'EQ/bass', b'.other',
            b'update.tar', b'Q2Pod/images/original.jpg', b'Q2Pod/images/art25.jpg', b'Q2Pod/notes',
            b'Q2Pod/images/pic01.jpg', b'Q2Pod/images/art-1.jpg', b'Q2Pod/images/art31.jpg', b'Q2Pod/images/art1-.jpg',
            b'Q2Pod/images/art1a.jpg', b'Q2Pod/images/art00.jpg', b'Q2Pod/images/art03.png', b'Q2Pod/themes/bare/bar.png',
            b'Q2Pod/themes/sketch/theme.txt', b'.q2/custom-sources.list', b'.q2/apps/extra.txt',
            b'.q2/apps/Mine.tag', b'.q2/apps/q2.files', b'.q2/apps/abcdefghijklmnop.tag', b'.q2/apps/bar.tag/keep',
            b'.rockbox/rockbox', b'.rockbox/q2-rockbox', b'.old/q2-old', b'.scrobbler.log', b'.scrobbler.log.sent')}
    keep.update({ROOT + b'.rockbox/q2app': PORTABLE, ROOT + b'.old/q2app': b'name=Old\n',
                 ROOT + b'Q2Pod/themes/Mine/theme.txt': LIGHT})
    moves = {b'Q2Pod/theme.txt': (b'theme.txt', b'q2theme 1\nend\n'),
             b'Q2Pod/themes/slate/theme.txt': (b'themes/slate/theme.txt', LIGHT),
             b'Q2Pod/themes/slate/bar.png': (b'themes/slate/bar.png', b'bar'),
             b'Q2Pod/images/art02.jpg': (b'images/art02.jpg', jpeg(64, 64)),
             b'Q2Pod/images/art01.gif': (b'images/art01.gif', b'GIF89a'),
             b'Q2Pod/images/art24.jpg': (b'images/art24.jpg', jpeg(64, 64)),
             b'Q2Pod/boot/boot-logo.jpg': (b'boot/boot-logo.jpg', jpeg(320, 375)),
             b'.scrobble.ini': (b'data/scrobble.ini', b'[SCROBBLE]\n'),
             b'.ratings.tsv': (b'data/ratings.tsv', b'rated'), b'.ratings.tsv.1': (b'data/ratings.tsv.1', b'backup'),
             b'.q2/apps/foo.files': (b'store/apps/foo.files', b'.foo/q2-foo\n'),
             b'.q2/apps/foo.tag': (b'store/apps/foo.tag', b'1'), b'.q2/sources.list': (b'store/sources.list', b'me/q2-foo Foo\n'),
             b'.q2/themes.list': (b'store/themes.list', b'slate  1  1  Slate\n'),
             b'.q2/apps/abcdefghijklmno.tag': (b'store/apps/abcdefghijklmno.tag', b'1'),
             b'.q2/staging/foo.part': (b'store/staging/foo.part', b'cut'),
             b'.foo/q2app': (b'apps/foo/q2app', PORTABLE), b'.foo/q2-foo': (b'apps/foo/q2-foo', b'app'),
             b'.foo/userdata/save': (b'apps/foo/userdata/save', b'mine')}
    card = Volume(fw, {**keep, **{ROOT + k: v for k, (_, v) in moves.items()}})
    card.mount()
    want = {**keep, MOUNTS: RW, **{POD + k: v for k, v in moves.values()}}
    assert card.files == want
    # FAT can lose any rename after the last sync on a power cut.
    assert card.commands() == [b'sync'] and card.log[-1] == ('system', b'sync')
    card.again()
    assert card.files == want and not card.of('rename') and not card.commands()
    scan(fw)
    assert APP + b'q2-foo' in [a.bin for a in ap(fw).a[:ap(fw).n]]
    fw.fn('system__logo_sync', C.c_void_p, C.c_void_p)(None)
    assert card.files[b'/mnt/data/boot-logo.jpg'] == want[POD + b'boot/boot-logo.jpg']
    assert card.files[b'/mnt/data/q2pod-theme'] == want[POD + b'theme.txt']


def test_the_ratings_backup_is_synced_under_its_new_name_before_the_live_move(fw):
    old, live = ROOT + b'.ratings.tsv', POD + b'data/ratings.tsv'
    card = Volume(fw, {old: b'current', old + b'.1': b'previous'})
    card.mount()
    assert [entry for entry in card.log if entry[0] in ('rename', 'fsync', 'system')] == [
        ('rename', old + b'.1', live + b'.1'), ('fsync', live + b'.1'), ('rename', old, live), ('system', b'sync')]
    assert card.files[live] == b'current' and card.files[live + b'.1'] == b'previous'
    card.again()
    assert not card.of('fsync') and not card.of('rename') and not card.commands()


@pytest.mark.parametrize('rollback', [True, False], ids=['restored', 'split'])
def test_a_failed_ratings_backup_sync_keeps_the_live_file_until_remount(fw, rollback):
    old, live = ROOT + b'.ratings.tsv', POD + b'data/ratings.tsv'
    card = Volume(fw, {old: b'current', old + b'.1': b'previous'})
    if not rollback:
        card.blocked.add(live + b'.1')
    fw.mock('fw_fsync', lambda fd, *_: -1 if card.names[fd - 100] == live + b'.1' else 0)
    card.mount()
    assert card.files[old] == b'current' and live not in card.files
    assert card.files[(old if rollback else live) + b'.1'] == b'previous'
    assert card.commands() == [b'sync']
    card.blocked.clear()
    if not rollback:
        card.again()  # The backup is already in .q2, but its sync still fails.
        assert card.files[old] == b'current' and card.files[live + b'.1'] == b'previous'
        assert not card.of('rename') and not card.commands()
    fw.mock('fw_fsync', lambda *_: 0)
    card.again()
    assert card.files[live] == b'current' and card.files[live + b'.1'] == b'previous'
    assert old not in card.files and old + b'.1' not in card.files


def test_a_folder_cannot_stand_in_for_the_ratings_backup(fw):
    old, saved = ROOT + b'.ratings.tsv', POD + b'data/ratings.tsv.1'
    card = Volume(fw, {old: b'current', saved + b'/keep': b'personal'})
    card.mount()
    assert card.files[old] == b'current' and not card.of('fsync') and not card.of('rename')


def test_a_ratings_backup_that_cannot_move_keeps_the_live_file_beside_it_until_remount(fw):
    old, live = ROOT + b'.ratings.tsv', POD + b'data/ratings.tsv'
    card = Volume(fw, {old: b'current', old + b'.1': b'previous'})
    card.blocked.add(old + b'.1')
    card.mount()
    assert card.files == {MOUNTS: RW, old: b'current', old + b'.1': b'previous'}
    assert not card.of('rename') and not card.commands()
    card.blocked.clear()
    card.again()
    assert card.files == {MOUNTS: RW, live: b'current', live + b'.1': b'previous'}
    assert card.commands() == [b'sync']


def test_the_old_staging_folder_stays_while_the_store_already_has_one(fw):
    files = {POD + b'staging/foo.part': b'old', POD + b'store/staging/bar.part': b'new'}
    card = Volume(fw, files)
    card.mount()
    assert card.files == {MOUNTS: RW, **files} and not card.of('rename') and not card.commands()


def test_read_only_busy_full_then_swapped_over_usb(fw):
    files = {OLD + b'q2app': PORTABLE, OLD + b'q2-foo': b'first', ROOT + b'.ratings.tsv': b'first',
             ROOT + b'.ratings.tsv.1': b'backup'}
    card = Volume(fw, {**files, MOUNTS: RW.replace(b' rw ', b' ro ')})
    assert scan(fw) == 1 and ap(fw).a[0].bin == OLD + b'q2-foo'
    assert not any(p.startswith(ROOT) for p, _ in card.of('rename')) and not card.of('mkdir')
    card.files[MOUNTS] = RW
    card.blocked = {ROOT + b'.ratings.tsv', OLD[:-1]}
    card.again()
    assert card.files[ROOT + b'.ratings.tsv.1'] == b'backup' and card.files[ROOT + b'.ratings.tsv'] == b'first'
    # A power cut immediately after the first rename leaves the backup at the destination.
    card.files[POD + b'data/ratings.tsv.1'] = card.files.pop(ROOT + b'.ratings.tsv.1')
    assert scan(fw) == 1 and ap(fw).a[0].bin == OLD + b'q2-foo'
    card.blocked.clear()
    card.files[b'/tmp/q2-foo'] = b'123'
    fw.fn('card_away', None)()
    card.mount()
    assert card.files[OLD + b'q2-foo'] == b'first' and card.files[POD + b'data/ratings.tsv'] == b'first'
    del card.files[b'/tmp/q2-foo']
    card.again()
    assert scan(fw) == 1 and ap(fw).a[0].bin == APP + b'q2-foo'
    card.away()
    card.files = {MOUNTS: RW, OLD + b'q2app': b'name=Other\n', OLD + b'q2-foo': b'other'}
    assert scan(fw) == 1 and ap(fw).n == 1 and ap(fw).a[0].bin == OLD + b'q2-foo'


def test_a_mount_during_an_upload_or_a_store_job_moves_their_files_at_the_next(fw):
    """scrobble.ini and the sent list are an upload's, an app's folder the App Store's job's, until each ends."""
    names = {b'.scrobble.ini': b'data/scrobble.ini', b'.scrobbler.log.sent': b'data/scrobbler.log.sent',
             b'.foo/q2app': b'apps/foo/q2app', b'.foo/q2-foo': b'apps/foo/q2-foo'}
    old = {ROOT + k: PORTABLE if k.endswith(b'q2app') else k for k in names}
    card = Volume(fw, dict(old))
    upload, store = fw.var('scrobble__up', Up), fw.var('netupdate__sh', Sh)
    upload.running, store.running = 1, 1
    card.mount()
    assert {p: v for p, v in card.files.items() if p != MOUNTS} == old
    upload.running = 0
    card.again()
    moved = {POD + names[k] if b'scrobble' in k else ROOT + k: old[ROOT + k] for k in names}
    assert {p: v for p, v in card.files.items() if p != MOUNTS} == moved
    store.running = 0
    card.again()
    assert {p: v for p, v in card.files.items() if p != MOUNTS} == {POD + names[k]: old[ROOT + k] for k in names}


def test_an_app_just_started_stays_put_when_the_card_is_back_before_its_pid_file_is_written(fw):
    """A card pulled and put back is laid out again by logo_poll, with no addon_card_away to end the app."""
    clock = Clock(fw)
    card = Volume(fw, {OLD + b'q2app': PORTABLE, OLD + b'q2-foo': b'app', ROOT + b'.ratings.tsv': b'rated',
                       MOUNTS: RW.replace(b' rw ', b' ro ')})
    assert scan(fw) == 1 and fw.fn('addon_wake', C.c_int, C.c_char_p)(b'foo') == 1
    assert ap(fw).a[0].launched and b'/tmp/q2-foo' not in card.files
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    fw.mock('fw_pthread_create', lambda *_: 11)  # the logo's thread can't start: nothing here needs it
    card.files[MOUNTS] = b''
    logo_poll(fw)
    card.files[MOUNTS] = RW
    clock.now += O['CHARGE_POLL_MS']  # the next look, still within ADDON_START_MS of the app's start
    logo_poll(fw)
    assert card.files[POD + b'data/ratings.tsv'] == b'rated'  # the card was laid out
    assert card.files[OLD + b'q2-foo'] == b'app' and APP + b'q2-foo' not in card.files
    card.again()  # this ends the app
    assert card.files[APP + b'q2-foo'] == b'app' and OLD + b'q2-foo' not in card.files


@pytest.mark.parametrize('own', [True, False], ids=['its own game', 'another game'])
def test_a_game_in_front_in_usb_dac_mode_keeps_only_its_own_folder_in_place(fw, own):
    files = {OLD + b'q2app': PORTABLE + (b'game=1\n' if own else b''), OLD + b'q2-foo': b'app', MOUNTS: RW.replace(b' rw ', b' ro ')}
    if not own:
        files.update({ROOT + b'.snake/q2app': b'name=Snake\ngame=1\n', ROOT + b'.snake/q2-snake': b'game'})  # not relocatable
    card = Volume(fw, files)
    g = CardGame(fw, world=card)
    assert g.start() == 1
    fw.var('g_usbmode', C.c_ubyte).value = 1  # the card stays mounted and the game running
    card.files[MOUNTS] = RW
    card.again()
    assert g.on() == g.PID and (OLD if own else APP) + b'q2-foo' in card.files
    g.exited = True
    fw.fn('addon__game_poll', None)()
    assert g.on() == 0
    card.again()
    assert APP + b'q2-foo' in card.files and OLD + b'q2-foo' not in card.files


@pytest.mark.parametrize('source, files', [
    (b'.foo', {b'.foo/q2app': PORTABLE, b'.foo/q2-foo': b'app'}),
    (b'Q2Pod/themes/slate', {b'Q2Pod/themes/slate/theme.txt': LIGHT}),
    (b'.q2/staging', {b'.q2/staging/foo.part': b'part'}),
    (b'.q2/apps/foo.tag', {b'.q2/apps/foo.tag': b'1'}),
    (b'.ratings.tsv', {b'.ratings.tsv': b'rated'}),
])
def test_a_failed_move_syncs_only_on_the_mount_that_retries_it(fw, source, files):
    card = Volume(fw, {ROOT + k: v for k, v in files.items()})
    card.blocked.add(ROOT + source)
    card.mount()
    assert not card.of('rename') and not card.commands()
    card.blocked.clear()
    card.again()
    assert card.of('rename')[0][0] == ROOT + source and card.commands() == [b'sync']


@pytest.mark.parametrize('flag', [b'', b'relocatable=0', b'relocatable=10', b'relocatable=1x', b'otherrelocatable=1'])
def test_only_an_explicit_opt_in_can_move(fw, flag):
    card = Volume(fw, {OLD + b'q2app': b'name=Root\n' + flag, OLD + b'q2-foo': b'app'})
    assert scan(fw) == 1 and ap(fw).a[0].name == b'Root'
    assert not any(p.startswith(ROOT) for p, _ in card.of('rename')) and not card.of('mkdir')


def test_both_installations_one_slot_and_only_the_active_copy_removed(fw):
    keep = {OLD + b'q2app': b'name=Root\n', OLD + b'q2-foo': b'old', OLD + b'userdata/save': b'mine',
            ROOT + b'Music/song': b'music'}
    card = Volume(fw, {**keep, APP + b'q2app': PORTABLE + b'scrobble=0\n', APP + b'q2-foo': b'new',
                       POD + b'apps/foo.files': b'.foo/q2-foo\n.foo/q2app\nMusic/song\n.foo/../Music/song\n',
                       POD + b'apps/foo.tag': b'1.0', POD + b'sources.list': b'me/q2-foo Foo\n'})
    assert scan(fw) == 1 and ap(fw).a[0].name == b'Portable'
    assert not fw.fn('addon_scrobbles', C.c_int, C.c_char_p)(APP + b'play/01.flac')
    assert fw.fn('addon_fav', C.c_int, C.c_char_p, C.c_char_p, C.c_char_p, C.c_int)(b'foo', b'item', b'x', 1)
    assert card.files[APP + b'fav.log'] == b'\nitem\t1\tx\n'
    s = Store(fw, card, wifi=0)
    assert s.labels() == ['Installed']
    s.click()
    s.click()
    assert s.run() == 0 and s.toasts[-1] == 'Foo removed'
    assert {k: v for k, v in card.files.items() if k.startswith(ROOT)} == {**keep, SOURCES: b'me/q2-foo Foo\n'}
    assert scan(fw) == 1 and ap(fw).a[0].name == b'Root'


@pytest.mark.parametrize('root', [False, True])
def test_a_relocated_app_s_helper_folder_goes_with_it_unless_a_root_copy_is_there(fw, root):
    keep = {OLD + b'q2app': b'name=Root\n', OLD + b'q2-foo': b'old'} if root else {}
    card = Volume(fw, {**keep, APP + b'q2app': PORTABLE + b'removes=foo-helper\n', APP + b'q2-foo': b'new',
                       ROOT + b'.foo-helper/x': b'1', POD + b'store/apps/foo.tag': b'1.0', SOURCES: b'me/q2-foo Foo\n'})
    s = Store(fw, card, wifi=0)
    s.click()
    s.click()
    assert s.run() == 0 and s.toasts[-1] == 'Foo removed'
    assert (ROOT + b'.foo-helper/x' in card.files) == root and not card.folder(APP[:-1])
    assert all(card.files.get(k) == v for k, v in keep.items())


@pytest.mark.parametrize('failure', ['folder', 'files', 'tag', 'pending'])
def test_retrying_a_partial_removal_never_switches_to_the_root_copy(fw, failure):
    keep = {OLD + b'q2app': b'name=Root\n', OLD + b'q2-foo': b'old', OLD + b'userdata/save': b'mine'}
    tag, files, pending = POD + b'store/apps/foo.tag', POD + b'store/apps/foo.files', POD + b'apps/foo.removing'
    card = Volume(fw, {**keep, APP + b'q2app': PORTABLE, APP + b'q2-foo': b'new',
                       tag: b'1.0', files: b'.foo/q2-foo\n.foo/q2app\n', SOURCES: b'me/q2-foo Foo\n'})
    s = Store(fw, card, wifi=0)
    refused = {'files': files, 'tag': tag, 'pending': pending}.get(failure)

    def unlink(p, *_):
        path = C.string_at(p)
        if path == refused:
            return -1
        card.files.pop(path, None)
        return 0

    fw.mock('fw_unlink', unlink)
    if failure == 'folder':
        card.system = lambda cmd: 1 if cmd.startswith(b'rm -rf ') else card.shell(cmd)
    s.click()
    s.click()
    s.run()
    assert s.toasts[-1] == 'Removal incomplete. Try again' and card.files[pending] == b'new'
    assert (tag in card.files) == (failure != 'pending')
    refused = None
    card.system = card.shell
    s.close()
    s.wifi = 1
    store_net(fw)  # a newer release exists, but the removal still needs a retry
    s.open()
    assert s.run() == 0 and s.labels() == ['Installed'] and s.all_label() is None
    s.click()
    s.click()
    s.run()
    assert s.toasts[-1] == 'Foo removed'
    assert {k: v for k, v in card.files.items() if k.startswith(ROOT)} == {**keep, SOURCES: b'me/q2-foo Foo\n'}


@pytest.mark.parametrize('upgrade', [False, True])
def test_unchanged_zip_layout_fresh_or_over_existing_then_launch_and_remove(fw, upgrade):
    card = Volume(fw)
    store_net(fw, {**FOO, '.foo/q2app': PORTABLE, '.foo/run': b'run'})
    s = Store(fw, card)
    s.run()
    if upgrade:
        card.files.update({OLD + b'q2app': b'name=Foo\n', OLD + b'q2-foo': b'old', OLD + b'userdata/login': b'keep'})
        assert scan(fw) == 1
    s.click()
    assert s.run() == 0 and s.labels() == ['Installed']
    if upgrade:
        assert card.files[APP + b'userdata/login'] == b'keep'
        assert card.moves(OLD) and card.moves(APP[:-1])[-1] == APP[:-1]
    else:
        assert not card.moves(OLD)
    assert card.files[APP + b'q2app'] == PORTABLE and not card.folder(OLD[:-1])
    card.again()
    assert scan(fw) == 1
    fw.fn('addon_wake', C.c_int, C.c_char_p)(b'foo')
    assert (b'Q2_APP_DIR=' + APP[:-1] + b' /bin/sh ' + APP + b'run',) in card.of('system')
    s.click()
    s.click()
    assert s.run() == 0 and not card.folder(APP[:-1]) and not card.folder(OLD[:-1])


NESTED = {APP + b'q2app': PORTABLE, APP + b'q2-foo': b'old', APP + b'userdata/save': b'keep'}


@pytest.mark.parametrize('tag', [{}, {POD + b'store/apps/foo.tag': b'1.0'}], ids=['put there by hand', 'from the Store'])
def test_the_store_updates_a_nested_app_where_it_is(fw, tag):
    card = Volume(fw, {**NESTED, **tag, SOURCES: b'me/q2-foo Foo\n'})
    store_net(fw, {**FOO, '.foo/q2app': PORTABLE})
    s = Store(fw, card)
    s.run()
    assert s.labels() == ['Update']
    s.click()
    assert s.run() == 0 and s.labels() == ['Installed']
    assert card.files[APP + b'q2-foo'] == FOO['.foo/q2-foo'] and card.files[APP + b'userdata/save'] == b'keep'
    assert not card.folder(OLD[:-1])


def test_a_nested_app_brings_the_app_it_needs(fw):
    card = Volume(fw, {SOURCES: NEEDS_LIST})
    zips = [app_zip(one_app('plex', PORTABLE + b'needs=vault\n')), app_zip(one_app('vault', PORTABLE))]
    store_net(fw, listed=NEEDS_LIST, api=[(0, 200, None, github('2.0', ('app.zip', len(z)))) for z in zips],
              zip=[(0, 200, None, z) for z in zips])
    s = Store(fw, card)
    s.run_click()
    assert s.run() == 0 and s.toasts[-1] == 'Also installing Vault, which Plex needs'
    assert s.run() == 0 and s.sh.job == 0 and s.labels() == ['Installed', 'Installed', 'Install']
    assert POD + b'apps/plex/q2-plex' in card.files and POD + b'apps/vault/q2-vault' in card.files


def test_a_nested_apps_status_bar_icon_is_its_own(fw):
    card = Volume(fw, {**NESTED, APP + b'bar.png': png(16, 16), APP + b'bar-on.png': png(20, 16), b'/tmp/q2-foo': b'1'})
    clock = [5000]
    fw.mock('time_now_ms', lambda *_: clock[0])
    assert scan(fw) == 1
    app = ap(fw).a[0]
    app.launched, app.launch_at = 1, clock[0]
    for state, icon, wide in ((b'bar=1\n', b'bar.png', 16), (b'bar=on\n', b'bar-on.png', 20)):
        card.files[b'/tmp/q2-foo.state'] = state
        clock[0] += 1000
        fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(app))
        assert bar_icon(fw) == b'file://' + APP + icon and app.barw == wide


@pytest.mark.parametrize('flag, there', [(b'goto=1\n', 1), (b'', 0)])
def test_go_to_on_a_nested_apps_song_opens_its_page(fw, flag, there):
    Volume(fw, {**NESTED, APP + b'q2app': PORTABLE + flag})
    assert scan(fw) == 1
    assert goes(fw, APP + b'play/01.flac') == there


def test_a_nested_airplay_has_its_row_in_now_playings_more(fw):
    from test_onlinematch import More
    air = POD + b'apps/airplay/'
    card, more = Volume(fw, {air + b'q2app': PORTABLE}), More(fw)
    more.open()
    assert more.texts == []  # its files only half there
    card.files[air + b'q2-airplay'] = b'ELF'
    more.open()
    assert more.texts == ['AirPlay'] and more.restacked == [(C.addressof(more.item), 0)]


def test_a_rockbox_folder_among_the_nested_apps_is_not_listed(fw):
    rockbox = POD + b'apps/rockbox/'
    Volume(fw, {APP + b'q2app': PORTABLE, APP + b'q2-foo': b'app', rockbox + b'q2app': PORTABLE, rockbox + b'q2-rockbox': b'app'})
    assert scan(fw) == 1 and ap(fw).n == 1 and ap(fw).a[0].bin == APP + b'q2-foo'


@pytest.mark.parametrize('collision', [False, True])
def test_update_that_drops_support_needs_a_free_root_directory(fw, collision):
    card = Volume(fw, {APP + b'q2app': PORTABLE, APP + b'q2-foo': b'old', APP + b'userdata/save': b'keep',
                       SOURCES: b'me/q2-foo Foo\n'})
    if collision:
        card.files[OLD + b'other'] = b'original'
    store_net(fw)
    s = Store(fw, card, wifi=0)
    s.online_click()
    s.run()
    if collision:
        assert card.files[OLD + b'other'] == b'original' and card.files[APP + b'q2-foo'] == b'old'
        assert card.files[APP + b'q2app'] == PORTABLE
    else:
        assert card.files[OLD + b'q2-foo'] == FOO['.foo/q2-foo'] and not card.folder(APP[:-1])
    assert card.files[(APP if collision else OLD) + b'userdata/save'] == b'keep'


@pytest.mark.parametrize('missing', ['manifest', 'binary in file list'])
def test_an_incomplete_update_cannot_move_a_nested_app_back_to_the_root(fw, missing):
    before = {**NESTED, SOURCES: b'me/q2-foo Foo\n', POD + b'store/apps/foo.tag': b'1.0'}
    card = Volume(fw, before)
    files = dict(FOO)
    if missing == 'manifest':
        del files['.foo/q2app']
    else:
        def truncated_list(cmd):
            result = card.shell(cmd)
            if b'&& find ' in cmd:
                card.files[cmd.split()[-1]] = b'.foo/lib/x.so\n'
            return result
        card.system = truncated_list
    store_net(fw, files)
    s = Store(fw, card)
    s.run_click()
    assert s.run() == 0 and s.toasts[-1] == 'The download is not a usable app' and s.labels() == ['Update']
    assert {k: v for k, v in card.files.items() if k.startswith(ROOT)} == before
    assert not card.moves(OLD[:-1])


@pytest.mark.parametrize('failure', ['folder move', 'tag write'])
@pytest.mark.parametrize('installed', [False, True])
def test_a_failed_install_preserves_the_prior_layout_and_saves(fw, installed, failure):
    before = {SOURCES: b'me/q2-foo Foo\n'}
    if installed:
        before.update({APP + b'q2app': PORTABLE, APP + b'q2-foo': b'old', APP + b'userdata/save': b'mine',
                       POD + b'store/apps/foo.tag': b'1.0', POD + b'store/apps/foo.files': b'.foo/q2-foo\n'})
    card = Volume(fw, before)
    store_net(fw, FOO if installed else {**FOO, '.foo/q2app': PORTABLE})
    s = Store(fw, card)
    s.run()
    saved = {k: v for k, v in card.files.items() if k.startswith(ROOT)}
    if failure == 'folder move':
        card.blocked.add(APP[:-1] if installed else POD + b'store/staging/foo/.foo')
    else:
        card.blocked.add(POD + b'store/apps/foo.tag.tmp')
    s.click()
    s.run()
    assert s.toasts[-1] == "Can't write to the card"
    assert {k: v for k, v in card.files.items() if k.startswith(ROOT)} == saved


def test_a_failed_update_leaves_an_app_at_the_root_that_was_about_to_move(fw):
    """docs/internals.md: the replaced files go back and a folder move is reversed. The old q2app has no relocatable=1."""
    card = Volume(fw, {SOURCES: b'me/q2-foo Foo\n', OLD + b'q2app': b'name=Foo\n', OLD + b'q2-foo': b'old',
                       OLD + b'userdata/save': b'mine', POD + b'store/apps/foo.tag': b'1.0', POD + b'store/apps/foo.files': b'.foo/q2-foo\n'})
    store_net(fw, {**FOO, '.foo/q2app': PORTABLE})
    s = Store(fw, card)
    s.run()
    saved = {k: v for k, v in card.files.items() if k.startswith(ROOT)}
    card.blocked.add(POD + b'store/apps/foo.tag.tmp')
    s.click()
    s.run()
    assert s.toasts[-1] == "Can't write to the card"
    assert {k: v for k, v in card.files.items() if k.startswith(ROOT)} == saved
    scan(fw)
    assert ap(fw).n == 1 and ap(fw).a[0].id == b'foo'


def test_a_mixed_case_binary_moves_back_to_the_root_after_its_assets(fw):
    class Fat(Volume):
        # Lookups ignore case. find keeps the stored spelling.
        def lookup(self, path):
            return next((p for p in self.files if p.lower() == path.lower()), path)

        def rename(self, a, b, *_):
            return super().rename(a, self.lookup(C.string_at(b)))

        def fopen(self, path, mode, *_):
            return super().fopen(self.lookup(C.string_at(path)), mode)

    card = Fat(fw, {APP + b'q2app': PORTABLE, APP + b'q2-foo': b'old', APP + b'userdata/save': b'keep',
                    SOURCES: b'me/q2-foo Foo\n', POD + b'store/apps/foo.tag': b'1.0'})
    store_net(fw, {'.foo/Q2-Foo': b'new', '.foo/q2app': b'name=Foo\n', '.foo/run': b'launcher'})
    s = Store(fw, card)
    assert s.run() == 0 and s.labels() == ['Update']
    s.click()
    assert s.run() == 0 and s.labels() == ['Installed']
    assert card.files[OLD + b'q2-foo'] == b'new' and not card.folder(APP[:-1])
    assert card.files[OLD + b'userdata/save'] == b'keep' and card.files[OLD + b'run'] == b'launcher'
    assert card.moves(OLD)[-1] == OLD + b'q2-foo'
    assert card.files[POD + b'store/apps/foo.tag'] == b'2.0'
    assert b'.foo/Q2-Foo' in card.files[POD + b'store/apps/foo.files'].splitlines()


def test_a_picked_pair_survives_migration_and_refreshes_from_both_layouts(fw):
    card = Volume(fw, {ROOT + b'Q2Pod/themes/slate/theme.txt': LIGHT, ROOT + b'Q2Pod/themes/ink/theme.txt': DARK,
                       PICK.encode(): LIGHT, PAIR.encode(): DARK})
    card.blocked.add(ROOT + b'Q2Pod/themes/ink')
    Config(fw, THEME_ID=b'slate')
    statfs_free(fw, 64 * MB)
    card.mount()
    assert card.files[PICK.encode()] == LIGHT and card.files[PAIR.encode()] == DARK
    newer = LIGHT.replace(b'name Slate', b'name Day')
    card.files[POD + b'themes/slate/theme.txt'] = newer
    fw.fn('theme_sync', C.c_char_p, C.c_char_p)(b'slate')
    assert card.files[PICK.encode()] == newer and card.files[PAIR.encode()] == DARK


def test_removing_a_duplicate_theme_leaves_the_legacy_folder(fw):
    old = ROOT + b'Q2Pod/themes/chalk/theme.txt'
    s = theme_store(fw, {old: theme_txt(b'1'), POD + b'themes/chalk/theme.txt': theme_txt()})
    assert s.labels()[0] == 'Installed'
    s.click(1)
    s.click(1)
    assert s.run() == 0 and s.card.files[old] == theme_txt(b'1') and s.labels()[0] == 'Update'


def test_the_desktop_log_stays_the_only_live_queue(fw):
    root = '/mnt/mmc/.scrobbler.log'
    config(fw, LB_ONLY)
    card = Card(fw, {root: HEADER + line(), root + '.sent': b'earlier\n', LOG: HEADER + line('Other')})
    net = Net(fw)
    assert Upload(fw).run() == (1, 1, 1)
    assert Upload(fw).run() == (1, 1, 0)
    assert card.files[root + '.sent'] == b'earlier\n' + line() and card.files[LOG] == HEADER + line('Other')
    assert len(net.to('listenbrainz')) == 1 and LOG + '.sent' not in card.files


def test_an_upload_cannot_retire_a_different_cards_listens(fw):
    config(fw, LB_ONLY)
    card = Card(fw, {LOG: HEADER + line('One')})
    second = {LOG: HEADER + line('Two'), LOG + '.sent': b'history\n'}

    def swap(url, body):
        fw.fn('card_away', None)()
        card.files = second.copy()
        return Net.ok(url, body)

    Net(fw, swap)
    assert Upload(fw).run()[1] != 1
    assert card.files == second


def test_interrupted_companions_rejoin_without_replacing_a_second_set(fw):
    old, new = ROOT + b'.ratings.tsv', POD + b'data/ratings.tsv'
    card = Volume(fw, {old + b'.1': b'longest', new: b'main', ROOT + b'.scrobbler.log.sent': b'history'})
    card.mount()
    assert card.files == {MOUNTS: RW, new: b'main', new + b'.1': b'longest', LOG.encode() + b'.sent': b'history'}
    card.files.update({old: b'other', old + b'.1': b'other backup'})
    before = card.files.copy()
    card.again()
    assert card.files == before and not card.of('rename')


def test_language_and_dependency_follow_the_installation(fw):
    from test_language import COPY, lines
    table = lines(('a', 'a', 'neu'))
    card = Volume(fw, {OLD + b'q2app': PORTABLE + b'lang=1\n', OLD + b'q2-foo': b'app',
                       OLD + b'lang/de.tsv': table, ROOT + b'.main/q2app': b'name=Main\nroot=1\nneeds=foo\n',
                       ROOT + b'.main/q2-main': b'other'})
    card.files[COPY.encode()] = lines(('a', 'a', 'alt'))
    Config(fw, LANG='de')
    statfs_free(fw, 64 * MB)
    assert scan(fw) == 2
    fw.fn('language_sync', None)()
    assert card.files[COPY.encode()] == table
    fw.fn('addon_wake', C.c_int, C.c_char_p)(b'main')
    assert card.of('system')[-2:] == [(b'Q2_APP_DIR=' + APP[:-1] + b' /bin/sh ' + APP + b'run',),
                                      (b'Q2_APP_DIR=/mnt/mmc/.main /bin/sh /mnt/mmc/.main/run',)]


def test_bad_new_files_do_not_hide_the_usable_logo_studio_or_app(fw):
    good = jpeg(320, 375)
    studio = b'q2theme 1\nend\n'
    files = {ROOT + b'Q2Pod/boot/boot-logo.jpg': good, POD + b'boot/boot-logo.jpg': b'bad',
             ROOT + b'Q2Pod/theme.txt': studio, POD + b'theme.txt': b'bad',
             OLD + b'q2app': PORTABLE, OLD + b'q2-foo': b'old', APP + b'q2app': PORTABLE}
    card = Volume(fw, files)
    assert scan(fw) == 1 and ap(fw).a[0].bin == OLD + b'q2-foo'
    fw.fn('system__logo_sync', C.c_void_p, C.c_void_p)(None)
    assert card.files[b'/mnt/data/boot-logo.jpg'] == good and card.files[b'/mnt/data/q2pod-theme'] == studio
    assert all(card.files[k] == v for k, v in files.items())


def test_a_good_new_logo_and_studio_file_win_over_the_old_folder_s(fw):
    """docs/internals.md#card-layout: readers prefer a usable copy under .q2."""
    old, new = jpeg(320, 375), jpeg(320, 375) + b'new'
    studio = b'q2theme 1\naccent 112233\nend\n'
    card = Volume(fw, {ROOT + b'Q2Pod/boot/boot-logo.jpg': old, POD + b'boot/boot-logo.jpg': new,
                       ROOT + b'Q2Pod/theme.txt': b'q2theme 1\naccent 445566\nend\n', POD + b'theme.txt': studio})
    fw.fn('system__logo_sync', C.c_void_p, C.c_void_p)(None)
    assert card.files[b'/mnt/data/boot-logo.jpg'] == new and card.files[b'/mnt/data/q2pod-theme'] == studio


def test_a_theme_damaged_in_both_layouts_resolves_to_the_new_folder(fw):
    Volume(fw, {ROOT + b'Q2Pod/themes/slate/theme.txt': b'personal', POD + b'themes/slate/theme.txt': b'personal'})
    assert fw.fn('card_theme_dir', C.c_char_p, C.c_char_p)(b'slate') == POD + b'themes'


@pytest.mark.parametrize('listed, rows', [(b'cut', ['Chalk', 'Slate Night']), (b'mint  1  1  Mint\n', ['Mint'])])
def test_a_themes_list_that_was_not_moved_shows_only_in_place_of_a_damaged_one(fw, listed, rows):
    assert theme_rows(fw, theme_store(fw, {POD + b'themes.list': LISTED_THEMES}, listed=listed)) == rows


def test_empty_hidden_cache_and_tag_leave_the_offline_store_usable(fw):
    old = POD + b'sources.list'
    legacy_tag = POD + b'apps/foo.tag'
    card = Volume(fw, {old: b'me/q2-foo Foo\n', SOURCES: b'cut', legacy_tag: b'v1', POD + b'store/apps/foo.tag': b''})
    assert Store(fw, card, wifi=0).labels() == ['Installed']
    assert card.files[old] == b'me/q2-foo Foo\n' and card.files[legacy_tag] == b'v1'


@pytest.mark.parametrize('end', [b'\n', b'\r\n'])
def test_the_opt_in_reads_with_either_line_end(fw, end):
    card = Volume(fw, {OLD + b'q2app': b'name=Foo' + end + b'relocatable=1' + end, OLD + b'q2-foo': b'app'})
    card.mount()
    assert card.folder(APP[:-1]) and not card.folder(OLD[:-1])


def test_an_app_stays_at_the_root_while_something_else_is_in_its_new_folder(fw):
    """A folder of its name with no app in it, left by hand or by a cut copy: nothing there is written over."""
    card = Volume(fw, {APP + b'notes': b'mine', SOURCES: b'me/q2-foo Foo\n'})
    store_net(fw, {**FOO, '.foo/q2app': PORTABLE})
    s = Store(fw, card, wifi=0)
    s.online_click()
    assert s.run() == 0 and s.labels() == ['Installed'] and card.files[OLD + b'q2-foo'] == FOO['.foo/q2-foo']
    assert {k: v for k, v in card.files.items() if k.startswith(APP)} == {APP + b'notes': b'mine'}


def test_a_new_app_that_can_t_be_taken_back_has_no_backup_to_check(fw):
    card = Volume(fw, {SOURCES: b'me/q2-foo Foo\n'})
    store_net(fw, {**FOO, '.foo/q2app': PORTABLE})
    card.blocked |= {POD + b'store/staging/foo.files', APP[:-1]}
    s = Store(fw, card, wifi=0)
    s.online_click()
    s.run()
    assert s.toasts[-1] == "Can't write to the card" and not card.folder(POD + b'store/foo.app-old')


@pytest.mark.parametrize('why', ['another copy', 'unreadable'])
def test_a_removal_s_retry_never_takes_an_app_it_isn_t_sure_of(fw, why):
    """An unfinished removal, and since then the app put back whole, or a card that can't say if it is unfinished."""
    pending = POD + b'apps/foo.removing'
    kept = {APP + b'userdata/save': b'mine', **({APP + b'q2app': PORTABLE, APP + b'q2-foo': b'new'} if why == 'another copy' else {})}
    card = Volume(fw, {**kept, pending: b'old', POD + b'store/apps/foo.tag': b'1.0', SOURCES: b'me/q2-foo Foo\n'})
    s = Store(fw, card, wifi=0)
    assert s.labels() == ['Installed']
    s.click()
    s.click()
    if why == 'unreadable':
        errno = fw.fn('fw___errno_location', C.POINTER(C.c_int))

        def access(path, *_):
            name = C.string_at(path)
            if name != pending and (name in card.files or card.folder(name)):
                return 0
            errno()[0] = 5 if name == pending else 2  # EIO, ENOENT
            return -1
        fw.mock('fw_access', access)
    s.run()
    assert s.toasts[-1] == "Can't write to the card" and {k: card.files.get(k) for k in kept} == kept
