"""patch/addon.c: a card app's id, the card's scan, its launch and needs, its rows, status bar icon and stop,
and the takeover row. Its stream, card game, page and library tests are in test_addon_stream.py, test_addon_games.py,
test_addon_page.py and test_addon_library.py."""
import ctypes as C
import os

import pytest

import host
from conftest import O, Dirent, block, card_fread
from fuzz import hostile
from test_coverflow import png  # an icon's header
from test_nav_loop import toasts
from test_netupdate import JOB_INSTALL, Sh, Store, needing  # test_netupdate.py keeps netupdate.c's App Store mirror

APPS_MAX = 64
REPLY_MAX = 64 << 10
ADDON_ROWS, ADDON_PAGES, ADDON_DEPTH = 50, 10, 6
M3U_MAX = 256 << 10
QR_HEX = 640
LIB_MAX = 32 << 10
LIB_DIR = '/mnt/mmc/_explaylist_data/'
SCOPE_MAX = 131072
RULES = b'/mnt/data/q2-library-scope'
TOKEN = b'/*q2-library-scope*/1'
K_LOAD, K_READY, K_ERROR, K_WAIT = range(4)
G_FIND, G_SORT = 4, 5
S_WAIT, S_PLAY, S_DONE = range(3)
L_IDLE, L_WAIT, L_SCAN, L_IMPORT = range(4)
W_W, W_H, CANVAS_LCD = O['W_W'], O['W_H'], O['CANVAS_LCD']
REC_NAME, REC_PATH, REC_TYPE = O['REC_NAME'], O['REC_PATH'], O['REC_TYPE']
LIBRARY = 0xf001  # stock's library class, which a local queue plays under


def playing_source(fw):
    """A source app playing, the owner (source.c src)."""
    from test_source import Src  # it imports this file
    src = fw.var('source__src', Src)
    src.slot, src.id, src.playing = 1, b'x', 1
    return src


class App(C.Structure):
    _fields_ = [('id', C.c_char * 16), ('name', C.c_char * 32), ('tips', C.c_char * 32), ('bin', C.c_char * 56), ('run', C.c_char * 96),
                ('pid', C.c_char * 32), ('state', C.c_char * 40), ('browse', C.c_char * 48), ('icon', C.c_char * 72), ('more', C.c_char * 48),
                *((n, C.c_int) for n in ('qr', 'game', 'audio', 'view', 'hidden', 'present', 'launched', 'hold', 'relaunch', 'restart', 'nostop',
                                         'nowifi', 'row', 'wifi', 'wifi_off')),
                *((n, C.c_uint) for n in ('polled', 'launch_at', 'restart_at', 'play')), ('baricon', C.c_char * 64),
                ('barword', C.c_char * 12), ('barw', C.c_int), ('root', C.c_int), ('takeover', C.c_int), ('player', C.c_int), ('lang', C.c_int),
                ('needs', (C.c_char * 16) * 4), ('nneeds', C.c_int), ('bt', C.c_int), ('secrets', C.c_int), ('wifiplay', C.c_int),
                ('wifi_hold', C.c_int), ('source', C.c_int), ('seek', C.c_int), ('typing', C.c_int)]


class Ap(C.Structure):
    _fields_ = [('a', App * APPS_MAX), ('n', C.c_int), ('cnt', C.c_int * 4), ('rows', (C.c_int * APPS_MAX) * 4), ('boots', C.c_int), ('boot', C.c_int * APPS_MAX)]


class Sm(C.Structure):
    _fields_ = [('app', C.c_void_p), ('dir', C.c_char * 160), ('last', C.c_char * 192), ('playing', C.c_char * 512), ('state', C.c_int),
                ('timer', C.c_uint), ('seen', C.c_long), ('m3u', C.c_int), ('urls', C.c_int), ('stations', C.c_int), ('next', C.c_int), ('more', C.c_int), ('first', C.c_char * 512),
                ('want', C.c_char * 512), ('loads', C.c_uint), ('seq', C.c_char * 24)]


class Sl(C.Structure):
    _fields_ = [('seen', C.c_uint * APPS_MAX), ('at', C.c_long), ('end', C.c_int), ('owner', C.c_int), ('pos', C.c_uint), ('nexts', C.c_uint),
                ('sec', C.c_int), ('total', C.c_int), ('stopped', C.c_uint)]


class Req(C.Structure):
    _fields_ = [('thread', C.c_ulong), ('running', C.c_int), ('fail', C.c_int), ('cancel', C.c_int), ('done', C.c_int), ('id', C.c_uint),
                ('n', C.c_uint), ('len', C.c_uint), ('buf', C.c_void_p), ('path', C.c_void_p), ('field', C.c_int)]


class Lv(C.Structure):
    _fields_ = [*((n, C.c_int) for n in ('state', 'n', 'sel', 'live', 'retry', 'nosock', 'slow', 'art', 'find', 'sort', 'covers')),
                *((n, C.c_uint) for n in ('since', 'base', 'id', 'hash', 'key')),
                ('title', C.c_char * 128), ('note', C.c_char * 128), ('op', C.c_char * 16), ('args', C.c_char * 400)]


class Pg(C.Structure):
    _fields_ = [*((n, C.c_void_p) for n in ('page', 'view', 'edit')), *((n, C.c_uint) for n in ('timer', 'go', 'leave', 'again')),
                *((n, C.c_int) for n in ('depth', 'act', 'next', 'arg', 'a', 'code', 'arow', 'busy')), ('acted', C.c_uint),
                ('term', C.c_char * 64), ('aop', C.c_char * 16), ('lv', C.POINTER(Lv)), ('buf', C.c_void_p * ADDON_PAGES),
                ('f', C.POINTER(C.c_char_p)), ('pages', C.c_int), ('paging', C.c_int), ('moved', C.c_byte),
                ('sec', C.c_void_p), ('nsec', C.c_byte), ('cur', C.c_byte), ('sx', C.c_int), ('sy', C.c_int),
                *((n, C.c_byte) for n in ('sdown', 'sclaim')), ('art_lo', C.c_int), ('art_hi', C.c_int),
                ('sort', C.c_char_p * 6), ('field', C.c_int), ('up', C.c_int), ('tall', C.c_uint * 16), ('art_uri', C.c_uint * 8), ('art_uris', C.c_int)]


class Qp(C.Structure):
    _fields_ = [*((n, C.c_void_p) for n in ('page', 'qr', 'col', 'msg', 'addr', 'pin', 'note', 'say', 'sub')),
                *((n, C.c_uint) for n in ('timer', 'leave', 'seen')), ('state', C.c_void_p), ('size', C.c_int), ('hex', C.c_void_p),
                ('pinl', C.c_void_p)]


class Taken(C.Structure):
    _fields_ = [('id', C.c_char * 16), ('seq', C.c_char * 24)]


class Libup(C.Structure):
    _fields_ = [('only', C.c_void_p), ('busy', C.c_int), ('seq', C.c_char * 24), ('done', C.c_char * 48), ('list', C.c_void_p),
                ('state', C.c_int), ('scan', C.c_int), ('seen', C.c_int), ('polled', C.c_uint), ('taken', Taken * APPS_MAX)]


class Rule(C.Structure):
    pass


Rule._fields_ = [('next', C.POINTER(Rule)), ('length', C.c_uint), ('visible', C.c_int)]


class Scope(C.Structure):
    _fields_ = [('rules', C.POINTER(Rule)), ('sql', C.c_void_p), ('bytes', C.c_uint), ('ready', C.c_int), ('failed', C.c_int)]


class World:
    """The card, /tmp and the clocks: files by path, folders listed as given, every effect logged."""
    def __init__(self, fw, files=None, dirs=None, now=1000):
        self.fw, self.files, self.dirs, self.now, self.ms = fw, dict(files or {}), dict(dirs or {}), now, 1000
        self.log, self.at, self.names, self.written, self.lists, self.mtime = [], {}, {}, {}, {}, {}
        self.owner = {}  # a path's st_uid, root's by default
        self.links, self.names_of = {}, {}  # a symlink's target; a file's st_nlink, 1 by default
        self.fail_write = lambda name: False
        fw.mock('tk_str_start_with', lambda s, p, *_: C.string_at(s).startswith(C.string_at(p)))
        fw.mock('tk_str_end_with', lambda s, e, *_: C.string_at(s).endswith(C.string_at(e)))
        for stub, fn in (('fw_fopen', self.fopen), ('fw_fread', self.fread), ('fw_fseek', self.fseek), ('fw_fwrite', self.fwrite), ('fw_rename', self.rename),
                         ('fw_unlink', self.unlink), ('fw_system', self.system), ('chapter_kill', self.chapter_kill), ('fw_access', self.access), ('fw___xstat', self.stat),
                         ('fw___lxstat', self.lstat), ('fw_opendir', self.opendir), ('fw_readdir', self.readdir)):
            fw.mock(stub, fn)
        fw.mock('fw_time', self.time)
        fw.mock('time_now_ms', lambda *_: self.ms)
        fw.mock('fw_clock_gettime', self.clock)

    def time(self, t, *_):
        if t:  # libc's time() stores its answer through a non-null pointer too
            C.c_long.from_address(t).value = self.now
        return self.now

    def clock(self, which, ts, *_):
        t = C.cast(ts, C.POINTER(C.c_long))  # now_ms's and boot_s's: a struct of two longs
        t[0], t[1] = self.now, 0

    def fopen(self, path, mode, *_):
        name, how = C.string_at(path), C.string_at(mode)
        name = self.links.get(name, name)
        if b'r' in how and name not in self.files:
            return 0
        f = len(self.names) + 1
        self.names[f], self.at[f] = name, 0
        if b'w' in how:
            self.written[name] = b''
        elif b'a' in how:
            self.written.setdefault(name, self.files.get(name, b''))
        return f

    fread = card_fread

    def fseek(self, f, off, *_):
        self.at[f] = off
        return 0

    def fwrite(self, buf, size, n, f, *_):
        if self.fail_write(self.names[f]):
            return 0
        self.written[self.names[f]] += C.string_at(buf, size * n)
        return n

    def rename(self, a, b, *_):
        a, b = C.string_at(a), C.string_at(b)
        self.log.append(('rename', a, b))
        self.files[b] = self.written.get(a, self.files.pop(a, b''))

    def unlink(self, p, *_):
        self.log.append(('unlink', C.string_at(p)))
        self.files.pop(C.string_at(p), None)

    def system(self, cmd, *_):
        self.log.append(('system', C.string_at(cmd)))

    def chapter_kill(self, pid, sig, *_):
        self.log.append(('chapter_kill', pid, sig))

    def mode(self, name):
        """A folder 0755; a card file 0755 too (exFAT and vfat keep no modes, so the mount gives every file the
        execute bits); any other file 0644, as demo and the apps make theirs."""
        if name not in self.files:
            return 0o040755
        return 0o100755 if name.startswith(b'/mnt/mmc/') else 0o100644

    def access(self, p, mode=0, *_):
        name = C.string_at(p)
        if mode & ~7 or name not in self.files and name not in self.dirs:  # a mode past R_OK|W_OK|X_OK is EINVAL
            return -1
        return -1 if mode & 1 and not self.mode(name) & 0o111 else 0  # root: X_OK needs an execute bit, R_OK and W_OK none

    def stat(self, version, path, info, *_):
        name = C.string_at(path)
        if name not in self.files and name not in self.dirs:
            return -1
        st = C.cast(info, C.POINTER(C.c_uint))
        st[5] = self.mode(name)
        st[6] = self.names_of.get(name, 1)
        st[7] = self.owner.get(name, 0)
        st[16] = self.mtime.get(name, 1)

    def lstat(self, version, path, info, *_):
        name = C.string_at(path)
        if name not in self.links:
            return self.stat(version, path, info)
        st = C.cast(info, C.POINTER(C.c_uint))
        st[5], st[6], st[7] = 0o120777, 1, self.owner.get(name, 0)

    def opendir(self, path, *_):
        name = C.string_at(path)
        if name not in self.dirs:
            return 0
        d = len(self.lists) + 1
        self.lists[d] = [e if isinstance(e, Dirent) else Dirent(d_name=e) for e in self.dirs[name]]
        return d

    def readdir(self, d, *_):
        rows = self.lists[d]
        if not rows:
            return 0
        self.keep = rows.pop(0)
        return C.addressof(self.keep)

    def of(self, kind):
        return [e[1:] for e in self.log if e[0] == kind]


def ap(fw):
    return fw.var('addon__ap', Ap)


def execl(fw):
    """The child's execl calls, each up to its NULL (the stub sees six arguments), read while its stack holds them."""
    calls = []

    def run(*args):
        calls.append([])
        for a in args:
            if not a:
                break
            calls[-1].append(C.string_at(a))
        return -1
    fw.mock('fw_execl', run)
    return calls


def valid_id(fw, s):
    return fw.fn('valid_id', C.c_int, C.c_void_p)(block(fw, s))


@pytest.mark.parametrize('s,ok', [
    (b'a', 1), (b'q2-deezer', 1), (b'a' * 15, 1), (b'0-9', 1), (b'-', 1),
    (b'', 0), (b'a' * 16, 0), (b'A', 0), (b'a b', 0), (b'a;b', 0), (b'a/b', 0), (b"a'b", 0), (b'a.b', 0), (b'$(x)', 0), (b'\xc3\xa9', 0),
])
def test_an_id_goes_into_shell_commands(fw, s, ok):
    assert valid_id(fw, s) == ok


@pytest.mark.parametrize('s,ok', [(b'coverflow', 0), (b'downpic', 0), (b'q2', 0), (b'sldp', 0), (b'tidal', 0),
                                  (b'downpics', 1), (b'q2-downpic', 1), (b'q', 1), (b'tida', 1)])
def test_the_firmware_s_own_card_folders_are_no_app_s_id(fw, s, ok):
    assert valid_id(fw, s) == ok


@pytest.mark.parametrize('s,ok', [(b'art-file', 0), (b'bt', 0), (b'log', 0), (b'player', 0), (b'playing', 0), (b'scan-file', 0),
                                  (b'players', 1), (b'play', 1), (b'q2-bt', 1), (b'scan', 1)])
def test_the_firmware_s_own_tmp_files_are_no_app_s_id(fw, s, ok):
    """An app keeps its pid in /tmp/q2-<id>: the firmware's /tmp/q2-player and the rest are not one."""
    assert valid_id(fw, s) == ok


def test_every_byte_an_id_may_hold(fw):
    allowed = set(b'abcdefghijklmnopqrstuvwxyz0123456789-')
    for c in range(1, 256):
        assert valid_id(fw, bytes([c])) == (c in allowed), c


def dotdot(fw, s):
    return fw.fn('addon__dotdot', C.c_int, C.c_void_p)(block(fw, s))


@pytest.mark.parametrize('path,yes', [
    (b'..', 1), (b'../a', 1), (b'/mnt/mmc/../x', 1), (b'/mnt/mmc/a/..', 1), (b'a/../b', 1), (b'/..', 1), (b'../..', 1),
    (b'', 0), (b'.', 0), (b'/', 0), (b'a..', 0), (b'..a', 0), (b'/a/..b/c', 0), (b'/a/b../c', 0), (b'Hello... (Live).flac', 0),
    (b'...', 0), (b'/a/.../b', 0), (b'.../', 0), (b'a. .b', 0), (b'a/./b', 0),
])
def test_a_dotdot_segment(fw, path, yes):
    assert dotdot(fw, path) == yes


def slots(fw, *ids):
    world = World(fw)
    fn = fw.fn('addon__slot', C.POINTER(App), C.c_char_p)
    return [fn(i) for i in ids], world


def test_a_slots_paths(fw):
    (a,), _ = slots(fw, b'foo')
    a = a.contents
    assert (a.id, a.bin, a.run, a.pid, a.state, a.browse) == (b'foo', b'/mnt/mmc/.foo/q2-foo', b'Q2_APP_DIR=/mnt/mmc/.foo /bin/sh /mnt/mmc/.foo/run', b'/tmp/q2-foo',
                                                              b'/tmp/q2-foo.state', b'/tmp/q2-foo.browse.sock')


APP_BIN, APP_PID, RUN = b'/mnt/mmc/.a/q2-a', b'/tmp/q2-a', (b'Q2_APP_DIR=/mnt/mmc/.a /bin/sh /mnt/mmc/.a/run',)


# A URL queue's song on the app's own server (tidal.c app_track): its app, not running, starts as its page starts it,
# and the player waits for it while it started in the last ADDON_START_MS (10 s).
@pytest.mark.parametrize('files, launched, since, waits, started, pending', [
    ({APP_BIN}, 0, 0, 1, True, None),  # ended (idle, or stopped): started
    ({APP_BIN, APP_PID}, 0, 0, 0, False, None),  # running: nothing, no wait
    ({APP_BIN}, 1, 10000, 1, True, None),  # started 10 s ago, ended since: no longer starting, waited for and started again
    ({APP_BIN, APP_PID}, 1, 10000, 0, False, None),  # started 10 s ago and running: not waited for
    ({APP_BIN, APP_PID}, 1, 2000, 1, False, None),  # its page started it 2 s ago: running, maybe not answering yet
    ({APP_BIN}, 1, 2000, 1, False, None),  # starting, its loop's pid file not there yet: not started twice
    ({APP_BIN}, 1, 20000, 1, True, None),  # started long ago, ended since
    ({APP_BIN, APP_PID}, 1, 20000, 0, False, None),  # started long ago and running: no wait
    (set(), 0, 0, 0, False, None),  # its binary gone from the card
    ({APP_BIN}, 0, 0, 1, False, 'restart'),  # Retry's restart pending: poll_one starts it, the song waits
    ({APP_BIN}, 0, 0, 1, False, 'relaunch'),  # back from USB storage, not started again yet: the same
    (set(), 0, 0, 0, False, 'relaunch'),  # still in USB storage, the card away: no wait
])
def test_a_url_queue_s_app_starts_when_it_isn_t_running(fw, files, launched, since, waits, started, pending):
    (a,), world = slots(fw, b'a')
    world.files, world.ms = dict.fromkeys(files, b''), 30000
    a.contents.launched, a.contents.launch_at = launched, 30000 - since
    if pending:
        setattr(a.contents, pending, 1)
    assert fw.fn('addon_wake', C.c_int, C.c_char_p)(b'a') == waits
    assert world.of('system') == ([RUN] if started else [])


# Card apps without root (app_user.c): under a card mounted for APP_UID, an app runs as APP_UID, in groups video and
# audio, after the secrets and the screen are set; root=1, or a card mounted as stock mounts it, keeps root as before.
APP_UID, SYS_CHMOD, SYS_LCHOWN, SYS_SETUID, SYS_SETGID, SYS_SETGROUPS, SYS_CHOWN = 1000, 4015, 4016, 4023, 4046, 4081, 4202
SND = [b'controlC0', b'pcmC0D0p']  # /dev/snd's nodes, given to audio (mdev's rules may miss them)
SECRETS = [b'/mnt/data/wpa_supplicant.conf', b'/mnt/data/tidal.conf', b'/mnt/data/baidu_token.conf', b'/mnt/data/q2remote.key']
DROP = [*((SYS_CHMOD, f, 0o600) for f in SECRETS), (SYS_CHOWN, b'/dev/fb0', 0, 28), (SYS_CHMOD, b'/dev/fb0', 0o660),
        (SYS_CHOWN, b'/dev/shanling_dac', 0, 29), (SYS_CHMOD, b'/dev/shanling_dac', 0o660),
        *((op, b'/dev/snd/' + n, *a) for n in SND for op, *a in ((SYS_CHOWN, 0, 29), (SYS_CHMOD, 0o660))),
        (SYS_SETGROUPS, 2, [28, 29]), (SYS_SETGID, APP_UID), (SYS_SETUID, APP_UID)]


def syscalls(fw, fail=None):
    """cf_syscall's calls from now on as DROP lists them, each read as it is made (a path may be a stack buffer's);
    the one numbered fail fails, and one after it ends the (forked) test's process with 97."""
    out: list[tuple] = []
    def syscall(nr, a, b, c, *_):
        nr = C.c_int(nr).value
        if out and out[-1][0] == fail:
            os._exit(97)
        if nr == SYS_CHMOD:
            out.append((nr, C.string_at(a), b))
        elif nr in (SYS_CHOWN, SYS_LCHOWN):
            out.append((nr, C.string_at(a), b, c))
        elif nr == SYS_SETGROUPS:
            out.append((nr, a, list((C.c_uint * a).from_address(b))))
        else:
            out.append((nr, a))
        return -1 if nr == fail else 0
    fw.mock('cf_syscall', syscall)
    return out


def owned(fw):
    """The paths lchowned to APP_UID from now on (app_own)."""
    made = syscalls(fw)
    return lambda: [c[1] for c in made if c[0] == SYS_LCHOWN and c[2] == APP_UID]


@pytest.mark.parametrize('manifest, root', [
    (b'name=A\n', 0), (b'name=A\nroot=0\n', 0), (b'name=A\nroot=yes\n', 0), (b'name=A\nroot=1\n', 1), (b'name=A\r\nroot=1\r\n', 1),
])
def test_an_app_keeps_root_only_when_its_q2app_says_root_1(fw, manifest, root):
    card(fw, a=manifest)
    scan(fw)
    assert ap(fw).a[0].root == root


def woken(fw, manifest, owner, fork, fail=None):
    """The app a's run started (addon_wake) under a card owned by owner, fork returning fork and the syscall numbered
    fail failing: the world, the calls and cf_syscall's."""
    world = card(fw, a=manifest)
    world.owner[b'/mnt/mmc'] = owner
    world.dirs[b'/dev/snd'] = [b'.', b'..', *SND]
    world.files.update(dict.fromkeys(SECRETS, b'login'))
    scan(fw)
    fw.mock('fw_fork', lambda *_: fork)
    made = syscalls(fw, fail)
    assert fw.fn('addon_wake', C.c_int, C.c_char_p)(b'a') == 1
    return world, fw.calls(), made


def test_a_secret_already_root_s_alone_is_not_written_again_at_a_start(fw):
    """A chmod writes the flash even when nothing changes, so a start sets only those others can read, by any bit."""
    mode = dict(zip(SECRETS, (0o600, 0o644, 0o640, 0o400)))
    was = World.mode
    fw.mock('fw_open', lambda *_: -1)
    world = card(fw, a=b'name=A\n')
    world.mode = lambda name: 0o100000 | mode[name] if name in mode else was(world, name)
    world.files.update(dict.fromkeys(SECRETS, b'login'))
    world.owner[b'/mnt/mmc'] = APP_UID
    scan(fw)
    fw.mock('fw_fork', lambda *_: 0)
    made = syscalls(fw)
    fw.fn('addon_wake', C.c_int, C.c_char_p)(b'a')
    assert [c for c in made if c[1] in SECRETS] == [(SYS_CHMOD, f, 0o600) for f in SECRETS[1:3]]


@pytest.mark.parametrize('manifest, owner, user', [
    (b'name=A\n', APP_UID, True),  # the default
    (b'name=A\nroot=1\n', APP_UID, False),  # system(), as before
    (b'name=A\n', 0, False),  # q2mount's option refused: an app as APP_UID couldn't write the card
])
def test_a_run_starts_as_app_uid_unless_root_1_or_the_card_isn_t_mounted_for_it(fw, manifest, owner, user):
    world, _, _ = woken(fw, manifest, owner, fork=4242)
    assert world.of('system') == ([] if user else [RUN])
    assert [(a[0], a[2]) for _, a in fw.calls('fw_waitpid')] == ([(4242, 0)] if user else [])  # waited for, as system() waits


def test_a_runs_child_goes_before_demo_when_memory_runs_out(fw):
    """Its score is set before it drops root and closes its files, and stays under a one-picture child's 1000."""
    fw.mock('fw_open', lambda path, *_: 9 if C.string_at(path) == b'/proc/self/oom_score_adj' else -1)
    _, calls, _ = woken(fw, b'name=A\n', APP_UID, fork=0)
    order = [n for n, _ in calls]
    at = order.index('fw_write')
    fd, text, n = calls[at][1][:3]
    assert (fd, C.string_at(text, n)) == (9, b'900')
    assert order.index('fw_fork') < at < order.index('fw_close') < order.index('cf_syscall') < order.index('fw_execl')


def test_a_runs_child_starts_without_a_score_it_cant_set(fw):
    fw.mock('fw_open', lambda *_: -1)
    _, calls, made = woken(fw, b'name=A\n', APP_UID, fork=0)
    assert 'fw_write' not in [n for n, _ in calls] and made == DROP and fw.calls('fw_execl')


def test_a_runs_child_closes_demos_files_drops_root_then_runs_the_launcher_in_a_shell(fw):
    _, calls, made = woken(fw, b'name=A\n', APP_UID, fork=0)
    order = [n for n, _ in calls]
    fork, execl = order.index('fw_fork'), order.index('fw_execl')
    closes = [i for i, n in enumerate(order) if fork < i < execl and n == 'fw_close']
    assert [calls[i][1][0] for i in closes] == list(range(3, 1024))
    assert made == DROP and closes[-1] < order.index('cf_syscall') and order[execl - 1] == 'cf_syscall'
    assert [C.string_at(p) if p else p for p in calls[execl][1][:5]] == [b'/bin/sh', b'sh', b'-c', RUN[0], 0]
    assert order[execl + 1] == 'child_exit' and calls[execl + 1][1][0] == 127  # its exec failed


@pytest.mark.parametrize('fails', [SYS_SETGROUPS, SYS_SETGID, SYS_SETUID])
def test_a_drop_that_doesn_t_take_ends_the_child_before_anything_runs(fw, fails):
    """A failed drop must exit the fork before any further setup or exec."""
    child = os.fork()
    if not child:
        try:
            fw.mock('child_exit', fw.child_exit)
            fw.mock('fw_execl', lambda *_: os._exit(99))  # the run, as root
            woken(fw, b'name=A\n', APP_UID, fork=0, fail=fails)
        finally:
            os._exit(98)  # no child_exit
    assert os.waitpid(child, 0)[1] == 126 << 8  # the next drop (97) and the exec (99) never came


# AirPlay's receiver drops root too, on any card: it uses none, and is in group audio alone.
AIRPLAY = b'shairport -a "Q2" -o alsa -M /tmp/dirairplay -d'
AIRPLAY_FOLDER = (SYS_LCHOWN, b'/tmp/dirairplay', APP_UID, APP_UID)
SND_NODES = [s for s in DROP if str(s[1]).startswith("b'/dev/snd/")]


def airplay(fw, fork, fail=None):
    """The receiver's start on a card of root's, fork returning fork and the syscall numbered fail failing: the calls and cf_syscall's."""
    world = card(fw)
    world.dirs[b'/dev/snd'] = [b'.', b'..', *SND]
    world.files.update(dict.fromkeys(SECRETS, b'login'))
    fw.mock('fw_fork', lambda *_: fork)
    made = syscalls(fw, fail)
    fw.fn('ringnav_airplay_start', None, C.c_char_p)(AIRPLAY)
    return fw.calls(), made


def test_airplay_s_receiver_runs_as_the_apps_user_in_group_audio_alone(fw):
    calls, made = airplay(fw, fork=0)
    order = [n for n, _ in calls]
    fork, execl = order.index('fw_fork'), order.index('fw_execl')
    assert made == [AIRPLAY_FOLDER, *DROP[:len(SECRETS)], *SND_NODES, (SYS_SETGROUPS, 1, [29]), *DROP[-2:]]
    assert order.index('cf_syscall') < fork and order[execl - 1] == 'cf_syscall'  # its folder is its own before it starts
    assert [args[0] for n, args in calls[fork:execl] if n == 'fw_close'] == list(range(3, 1024))
    assert [C.string_at(p) if p else p for p in calls[execl][1][:5]] == [b'/bin/sh', b'sh', b'-c', AIRPLAY, 0]
    assert calls[execl + 1][0] == 'child_exit' and calls[execl + 1][1][0] == 127  # its exec failed


@pytest.mark.parametrize('fork', [4242, -1])
def test_airplay_s_start_waits_for_the_receiver_to_leave_for_the_background(fw, fork):
    calls, made = airplay(fw, fork)
    assert made == [AIRPLAY_FOLDER] and 'fw_execl' not in [n for n, _ in calls]
    assert [(a[0], a[2]) for _, a in fw.calls('fw_waitpid')] == [(4242, 0)] * (fork > 0)


@pytest.mark.parametrize('fails', [SYS_SETGROUPS, SYS_SETGID, SYS_SETUID])
def test_airplay_s_receiver_never_runs_as_root(fw, fails):
    child = os.fork()
    if not child:
        try:
            fw.mock('child_exit', fw.child_exit)
            fw.mock('fw_execl', lambda *_: os._exit(99))
            airplay(fw, fork=0, fail=fails)
        finally:
            os._exit(98)
    assert os.waitpid(child, 0)[1] == 126 << 8


@pytest.mark.parametrize('way', [0, 1, 2])
def test_a_usb_dac_is_group_audio_s_before_airplay_s_receiver_is_sent_to_it(fw, way):
    """Plugged in after the receiver started, it has nodes of root's. The DAC (0) and Bluetooth (1) need nothing."""
    world = card(fw)
    world.dirs[b'/dev/snd'] = [b'.', b'..', *SND]
    made = syscalls(fw)
    told: list = []
    fw.mock('stock_airplay_output_trampoline', lambda w, *_: told.append((w, len(made))) or 1)
    assert fw.fn('ringnav_airplay_output', C.c_int, C.c_int)(way) == 1
    assert made == (SND_NODES if way == 2 else []) and told == [(way, len(made))]


def shelf(fw, repo):
    table = C.addressof(C.c_char.in_dll(fw.lib, 'shelf_apps'))
    fw.var('shelf_n', C.c_int).value = fw.fn('shelf_sources', C.c_int, C.c_char_p, C.c_void_p, C.c_int)(repo, table, 1)


def wake_with_needs(fw, apps, wake=b'a', files=(), replacing=None):
    """The runs (their /bin/sh lines) addon_wake(wake) starts on a card of apps (all root=1, so system() records them)."""
    world = card(fw, **apps)
    world.files.update({k: b'1' for k in files})
    scan(fw)
    if replacing:  # the App Store installing it
        shelf(fw, b'me/' + replacing)
        sh = fw.var('netupdate__sh', Sh)
        sh.running, sh.job, sh.app = 1, JOB_INSTALL, 0
    assert fw.fn('addon_wake', C.c_int, C.c_char_p)(wake) == 1
    return [r[0].split(b'/')[-2].lstrip(b'.') for r in world.of('system')]


def test_a_needed_app_starts_first(fw):
    assert wake_with_needs(fw, {'a': b'root=1\nneeds=v\n', 'v': b'root=1\n'}) == [b'v', b'a']


def test_a_running_needed_app_isn_t_started_again(fw):
    assert wake_with_needs(fw, {'a': b'root=1\nneeds=v\n', 'v': b'root=1\n'}, files=[b'/tmp/q2-v']) == [b'a']


def test_a_needed_app_not_on_the_card_is_skipped(fw):
    assert wake_with_needs(fw, {'a': b'root=1\nneeds=v\n'}) == [b'a']


def test_needs_are_followed_one_level(fw):
    apps = {'a': b'root=1\nneeds=v\n', 'v': b'root=1\nneeds=w\n', 'w': b'root=1\n'}
    assert wake_with_needs(fw, apps) == [b'v', b'a']


def test_an_app_needing_itself_starts_once(fw):
    assert wake_with_needs(fw, {'a': b'root=1\nneeds=a\n'}) == [b'a']


def test_a_needed_app_the_user_stopped_still_starts(fw):
    world = card(fw, a=b'root=1\nneeds=v\n', v=b'root=1\nwifi=1\n')
    scan(fw)
    ap(fw).a[1].wifi_off = 1
    assert fw.fn('addon_wake', C.c_int, C.c_char_p)(b'a') == 1
    assert [r[0] for r in world.of('system')] == [b'Q2_APP_DIR=/mnt/mmc/.v /bin/sh /mnt/mmc/.v/run', b'Q2_APP_DIR=/mnt/mmc/.a /bin/sh /mnt/mmc/.a/run']
    assert ap(fw).a[1].launched == 1


def test_a_needed_app_named_twice_starts_once(fw):
    assert wake_with_needs(fw, {'a': b'root=1\nneeds=v,v\n', 'v': b'root=1\n'}) == [b'v', b'a']


def test_a_needed_app_starts_when_its_app_is_relaunched_after_usb_storage(fw):
    world = card(fw, a=b'root=1\nneeds=v\n', v=b'root=1\n')
    scan(fw)
    a = ap(fw).a[0]
    a.relaunch = 1
    fw.mock('navigator_window_is_exist', lambda *_: 0)
    world.ms = 2000
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(a))
    assert [r[0] for r in world.of('system')] == [b'Q2_APP_DIR=/mnt/mmc/.v /bin/sh /mnt/mmc/.v/run', b'Q2_APP_DIR=/mnt/mmc/.a /bin/sh /mnt/mmc/.a/run']


def test_a_needed_app_whose_binary_has_gone_since_the_scan_is_skipped(fw):
    world = card(fw, a=b'root=1\nneeds=v\n', v=b'root=1\n')
    scan(fw)
    del world.files[b'/mnt/mmc/.v/q2-v']
    assert fw.fn('addon_wake', C.c_int, C.c_char_p)(b'a') == 1
    assert [r[0] for r in world.of('system')] == [b'Q2_APP_DIR=/mnt/mmc/.a /bin/sh /mnt/mmc/.a/run']


def test_a_needed_app_being_replaced_isn_t_started_but_the_app_is(fw):
    assert wake_with_needs(fw, {'a': b'root=1\nneeds=v\n', 'v': b'root=1\n'}, replacing=b'v') == [b'a']


def test_after_usb_storage_a_needed_app_starts_once(fw):
    """Both marked to start again with the card (addon_card_away), the app's slot first: launch() leaves the needed
    app to its own poll_one, which starts it once."""
    world = card(fw, a=b'root=1\nneeds=v\n', v=b'root=1\n')
    scan(fw)
    a, v = ap(fw).a[0], ap(fw).a[1]
    a.relaunch = v.relaunch = 1
    fw.mock('navigator_window_is_exist', lambda *_: 0)
    world.ms = 2000
    poll = fw.fn('addon__poll_one', None, C.POINTER(App))
    poll(C.pointer(a))
    poll(C.pointer(v))
    runs = [r[0] for r in world.of('system')]
    assert runs.count(b'Q2_APP_DIR=/mnt/mmc/.v /bin/sh /mnt/mmc/.v/run') == 1 and runs.count(b'Q2_APP_DIR=/mnt/mmc/.a /bin/sh /mnt/mmc/.a/run') == 1


def test_an_app_being_replaced_starts_nothing_it_needs(fw):
    """A wifi=1 app the App Store is updating isn't started, and neither is what it needs, at every Wi-Fi pass."""
    world = card(fw, a=b'root=1\nneeds=v\n', v=b'root=1\n')
    scan(fw)
    shelf(fw, b'me/a')
    sh = fw.var('netupdate__sh', Sh)
    sh.running, sh.job, sh.app = 1, JOB_INSTALL, 0
    fw.fn('addon_wake', C.c_int, C.c_char_p)(b'a')
    assert world.of('system') == []


def running_needer(fw, **needing_args):
    """The App Store over Plex (needs=vault) and Vault, Plex installed and its chained install of Vault under way, Plex
    running (launched, its pid file there) when Vault's install is to end. Returns the Store, the card."""
    s, card = needing(fw, **needing_args)
    s.run()
    s.click(1)
    s.run()
    assert s.sh.app == 1 and s.sh.chained == 1
    scan(fw)
    ap(fw).a[0].launched = 1
    card.files[b'/tmp/q2-plex'] = b'1'
    return s, card


def vault_runs(card):
    return [c[0] for c in card.of('system') if b'/.vault/run' in c[0]]


def test_a_needed_app_installed_after_its_app_started_starts_when_its_install_ends(fw):
    s, card = running_needer(fw)
    assert s.run() == 0 and s.sh.job == 0 and s.toasts[-1] == 'Vault is ready in Streaming'
    assert len(vault_runs(card)) == 1 and [a.id for a in list(ap(fw).a)[:ap(fw).n] if a.launched] == [b'plex', b'vault']


def test_a_chained_install_nothing_running_needs_isn_t_started(fw):
    s, card = running_needer(fw)
    del card.files[b'/tmp/q2-plex']  # Plex ended meanwhile
    assert s.run() == 0 and s.sh.job == 0 and vault_runs(card) == []


def test_a_chained_install_no_running_app_needs_isn_t_started(fw):
    s, card = running_needer(fw)
    ap(fw).a[0].nneeds = 0  # what Plex is running with does not name Vault
    assert s.run() == 0 and s.sh.job == 0 and vault_runs(card) == []


def needed(fw, id_):
    return fw.fn('addon_needed', C.c_int, C.c_char_p)(id_)


def slot(fw, id_):
    return next(a for a in list(ap(fw).a)[:ap(fw).n] if a.id == id_)


def test_needs_hold_an_app_only_for_an_app_this_demo_started_that_still_runs_and_only_what_it_names(fw):
    """addon_needed: a (needs=v,w,a), launched and its pid file there, holds v and w; not x, nor itself; nor once its
    pid file is one this demo didn't start, nor once it has ended."""
    world = card(fw, a=b'needs=v,w,a\n', v=b'name=V\n', w=b'name=W\n', x=b'name=X\n')
    scan(fw)
    a = slot(fw, b'a')
    a.launched, world.files[b'/tmp/q2-a'] = 1, b'1'
    assert [needed(fw, i) for i in (b'v', b'w', b'x', b'a')] == [1, 1, 0, 0]
    a.launched = 0  # its pid file left from before this demo
    assert not needed(fw, b'v')
    a.launched = 1
    del world.files[b'/tmp/q2-a']  # it ended
    assert not needed(fw, b'v')


def test_needs_a_rescan_shortened_hold_only_what_they_name_now(fw):
    world = card(fw, a=b'needs=v,w\n', v=b'name=V\n', w=b'name=W\n')
    scan(fw)
    world.files[b'/mnt/mmc/.a/q2app'] = b'needs=v\n'
    scan(fw)
    a = slot(fw, b'a')
    a.launched, world.files[b'/tmp/q2-a'] = 1, b'1'
    assert (needed(fw, b'v'), needed(fw, b'w')) == (1, 0)


def runs(world, id):
    return sum(1 for c in world.of('system') if b'/.%s/run' % id in c[0])


def test_after_a_rescan_drops_a_need_only_the_needs_left_start(fw):
    """A rescan that drops a need leaves its name past nneeds in the table (needs_ids clears nothing): a start reads
    only the first nneeds."""
    world = card(fw, a=b'name=A\nroot=1\nneeds=v,w\n', v=b'name=V\n', w=b'name=W\n')
    scan(fw)
    world.files[b'/mnt/mmc/.a/q2app'] = b'name=A\nroot=1\nneeds=v\n'
    scan(fw)
    fw.fn('addon_wake', C.c_int, C.c_char_p)(b'a')
    assert (runs(world, b'v'), runs(world, b'w'), runs(world, b'a')) == (1, 0, 1)


def test_a_needed_app_waiting_on_retry_is_started_once_by_its_own_poll(fw):
    """A needed app with a Retry pending is its own poll_one's to start (launch: it would start twice)."""
    world = card(fw, a=b'name=A\nneeds=v\n', v=b'name=V\n')
    scan(fw)
    v = [ap(fw).a[i] for i in range(ap(fw).n) if ap(fw).a[i].id == b'v'][0]
    v.restart = 1  # Retry's restart, its old loop gone
    fw.fn('addon_wake', C.c_int, C.c_char_p)(b'a')
    world.ms += 500
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(v))
    assert runs(world, b'v') == 1


def user_installs_a_needed_app(fw, installed):
    """Plex (needs=vault) installed and running, the user's own install of Vault from its row (an update when
    `installed` has it): Vault's runs after the install ends."""
    from test_netupdate import Disk, NEEDS_LIST, SOURCES, app_zip, github, one_app, store_net
    tags = {b'/mnt/mmc/.q2/store/apps/%s.tag' % n: b'1.0' for n in installed}
    bins = {b'/mnt/mmc/.q2/store/apps/%s.files' % n: b'.%s/q2-%s\n' % (n, n) for n in installed}
    bins.update({b'/mnt/mmc/.%s/q2-%s' % (n, n): b'ELF' for n in installed})
    card = Disk(fw, {SOURCES: NEEDS_LIST, **tags, **bins, b'/mnt/mmc/.plex/q2app': b'name=Plex\nneeds=vault\n'})
    z = app_zip(one_app('vault', b''))  # 2.0: an update over an installed 1.0
    s = Store(fw, card)
    s.net = store_net(fw, listed=NEEDS_LIST, api=[(0, 200, None, github('2.0', ('app.zip', len(z))))] * 3,
                      zip=[(0, 200, None, z)])
    s.run()
    scan(fw)
    ap(fw).a[0].launched = 1
    card.files[b'/tmp/q2-plex'] = b'1'
    s.click(2)  # Vault's row: the user's own install or update
    assert s.sh.chained == 0
    assert s.run() == 0 and s.sh.job == 0
    return vault_runs(card)


def test_a_user_s_install_of_a_needed_app_starts_it_for_the_app_that_runs(fw):
    assert len(user_installs_a_needed_app(fw, [b'plex'])) == 1


def test_an_update_of_a_needed_app_starts_it_again_for_the_app_that_runs(fw):
    """Stage 3 stops the old one (addon_quit); with no wake after, it stayed stopped while Plex ran."""
    assert len(user_installs_a_needed_app(fw, [b'plex', b'vault'])) == 1


def test_with_the_card_away_nothing_needed_starts(fw):
    world = card(fw, a=b'root=1\nneeds=v\n', v=b'root=1\n')
    scan(fw)
    for k in [k for k in world.files if k.startswith(b'/mnt/mmc/')]:
        del world.files[k]
    assert fw.fn('addon_wake', C.c_int, C.c_char_p)(b'a') == 0
    assert world.of('system') == []


def test_an_app_the_card_doesn_t_hold_isn_t_woken(fw):
    slots(fw, b'a')
    assert fw.fn('addon_wake', C.c_int, C.c_char_p)(b'b') == 0


@pytest.mark.parametrize('connect, up', [(0, 1), (-1, 0)])
def test_an_app_answers_when_its_socket_takes_a_connection(fw, connect, up):
    log: list[tuple] = []
    fw.mock('fw_socket', lambda *a: log.append(('socket', a[:3])) or 5)
    fw.mock('fw_fcntl', lambda *a: log.append(('fcntl', a[:3])) or 0)  # O_NONBLOCK: a full queue doesn't block
    fw.mock('fw_connect', lambda fd, to, n, *_: log.append(('connect', C.string_at(to + 2))) or connect)
    fw.mock('fw_select', lambda *a: log.append(('select',)) or 1)
    fw.mock('fw_send', lambda *a: log.append(('send',)) or 0)
    fw.mock('fw_close', lambda fd, *_: log.append(('close', fd)))
    fw.mock('fw_clock_gettime', lambda which, ts, *_: C.memset(ts, 0, 16) and 0)  # now_ms reads 0: no wait
    assert fw.fn('addon_answers', C.c_int, C.c_char_p)(b'a') == up
    assert log == [('socket', (1, 2, 0)), ('fcntl', (5, 4, 0x80)), ('connect', b'/tmp/q2-a.browse.sock'), ('close', 5)]


def test_the_longest_id_fits_every_path(fw):
    i = b'a' * 15
    (a,), _ = slots(fw, i)
    a = a.contents
    assert a.bin == b'/mnt/mmc/.' + i + b'/q2-' + i and a.run.endswith(i + b'/run') and a.state.endswith(i + b'.state')
    assert a.pid == b'/tmp/q2-' + i and a.browse.endswith(i + b'.browse.sock')


def test_a_slot_stays_its_apps_and_slots_run_out(fw):
    table, _ = slots(fw, *[b'a%d' % i for i in range(APPS_MAX)], b'a3', b'extra')
    assert C.addressof(table[3].contents) == C.addressof(table[APPS_MAX].contents)
    assert not table[APPS_MAX + 1] and ap(fw).n == APPS_MAX


MOUNTED = b'/dev/mmcblk4p1 /mnt/mmc exfat rw 0 0\n'


def card(fw, **apps):
    """A card of apps: each a manifest's text, or (manifest, extra files)."""
    files, names = {}, []
    for name, manifest in apps.items():
        extra = ()
        if isinstance(manifest, tuple):
            manifest, extra = manifest
        names.append(b'.' + name.encode())
        files[f'/mnt/mmc/.{name}/q2app'.encode()] = manifest
        files[f'/mnt/mmc/.{name}/q2-{name}'.encode()] = b'ELF'
        files.update({f'/mnt/mmc/.{name}/{e}'.encode(): png(40, 40) if e.endswith('.png') else b'' for e in extra})
    files[b'/proc/mounts'] = MOUNTED  # the card is in (card_mounted)
    return World(fw, files, {b'/mnt/mmc': names})


def scan(fw):
    return fw.fn('addon_scan', C.c_int)()


def names(fw, fn):
    get = fw.fn(fn, C.c_char_p, C.c_int)
    return [get(k) for k in range(-1, ap(fw).cnt[0] + 1)]


def test_a_scan_closes_the_card_s_folder(fw):
    world = card(fw, a=b'name=A\n')
    world.dirs[b'/mnt/mmc/.q2/apps'] = []
    scan(fw)
    assert len(fw.calls('fw_closedir')) == len(fw.calls('fw_opendir')) > 0


def test_only_a_dot_folder_with_a_valid_id_is_an_app(fw):
    """A card holds the user's folders too. One is an app's only when its name is a dot and a valid id: a q2app in any
    other is nobody's, and no slot is made for it."""
    world = card(fw, ok=b'name=Ok\n')
    for folder in (b'Music', b'.bad_id', b'.UPPER', b'.', b'..'):
        world.dirs[b'/mnt/mmc'].append(folder)
        world.files[b'/mnt/mmc/' + folder + b'/q2app'] = b'name=Intruder\n'
    assert scan(fw) == 1 and ap(fw).n == 1 and names(fw, 'addon_name') == [None, b'Ok', None]


def test_a_q2app_in_stock_s_lyrics_folder_makes_no_app(fw):
    """A streamed song's lyrics are saved in .downpic under its title, with no extension: three songs called
    q2app, run and q2-downpic would otherwise be a card app, with a launcher the firmware starts."""
    world = card(fw, ok=b'name=Ok\n')
    world.dirs[b'/mnt/mmc'].append(b'.downpic')
    for name, text in (b'q2app', b'[00:01.00]wifi=1\n'), (b'run', b'[00:01.00]$(reboot)\n'), (b'q2-downpic', b'[00:01.00]la\n'):
        world.files[b'/mnt/mmc/.downpic/' + name] = text
    assert scan(fw) == 1 and ap(fw).n == 1 and names(fw, 'addon_name') == [None, b'Ok', None]


def test_boot_to_lists_the_takeover_apps_by_name_whatever_their_order_on_the_card(fw):
    """Three of them, listed on the card last name first, a hidden one among them; an app without the key is not one."""
    card(fw, zed=b'name=Zed\ntakeover=1\n', mid=b'name=mid\ntakeover=1\nhidden=1\n', alpha=b'name=Alpha\ntakeover=1\n',
         plain=b'name=Beta\n')
    ident, name = fw.fn('addon_takeover_id', C.c_char_p, C.c_int), fw.fn('addon_takeover_name', C.c_char_p, C.c_int)
    assert fw.fn('addon_takeovers', C.c_int)() == 3
    assert [(ident(k), name(k)) for k in range(-1, 4)] == [(None, None), (b'alpha', b'Alpha'), (b'mid', b'mid'),
                                                           (b'zed', b'Zed'), (None, None)]


def test_the_secrets_app_is_one_on_the_card_and_the_card_is_read_for_it_only_when_asked(fw):
    """scrobble.c asks before Home's first scan (an automatic upload): with scan the slots are read then, and
    without it they are not. Once an app is found the slots stand until the next scan (an empty card is read again at
    every scan=1 call). An app whose binary is gone is not the secrets app after a scan."""
    world = card(fw, vault=b'name=Vault\nsecrets=1\nroot=1\n')
    ident, name = C.create_string_buffer(32), C.create_string_buffer(32)
    secrets = fw.fn('addon_secrets', C.c_int, C.c_char_p, C.c_char_p, C.c_int)
    assert secrets(ident, name, 0) == 0 and not world.lists  # no scan yet, and none asked for
    assert secrets(ident, name, 1) == 1 and (ident.value, name.value) == (b'vault', b'Vault')
    listed = len(world.lists)
    assert secrets(ident, name, 1) == 1 and len(world.lists) == listed  # the slots stand: the card is not read again
    del world.files[b'/mnt/mmc/.vault/q2-vault']
    assert scan(fw) == 0 and secrets(ident, name, 1) == 0


def test_the_secrets_app_s_name_is_given_whole(fw):
    """A name as long as a slot keeps fits scrobble.c's buffer, which is as large: none of it is cut."""
    long = b'N' * (App.name.size - 1)
    card(fw, vault=b'name=' + long + b'\nsecrets=1\nroot=1\n')
    ident, name = C.create_string_buffer(32), C.create_string_buffer(32)
    assert fw.fn('addon_secrets', C.c_int, C.c_char_p, C.c_char_p, C.c_int)(ident, name, 1) == 1
    assert (ident.value, name.value) == (b'vault', long)


def test_a_streaming_row_s_slot_stops_at_its_ends_and_a_slot_s_id_is_a_shown_app_s(fw):
    """addon_slot is a Streaming row's slot, by the rows' order, and none past either end; addon_slot_id a slot's
    app while it is on the card with a row, wherever the row is: not a hidden app's, nor one whose binary is gone."""
    world = card(fw, one=b'name=B\n', two=b'name=A\n', lib=b'name=L\nrow=library\n', gone=b'name=G\n', hid=b'name=H\nhidden=1\n')
    del world.files[b'/mnt/mmc/.gone/q2-gone']
    assert scan(fw) == 2
    slot, ident = fw.fn('addon_slot', C.c_int, C.c_int), fw.fn('addon_slot_id', C.c_char_p, C.c_int)
    rows = [slot(k) for k in range(-1, 3)]
    assert rows[0] == rows[3] == -1 and [ident(i) for i in rows[1:3]] == [b'two', b'one']
    assert ap(fw).n == 5 and sorted(i for i in map(ident, range(5)) if i) == [b'lib', b'one', b'two']
    assert ident(-1) is None and ident(5) is None


@pytest.mark.parametrize('name, bar', [
    (b'file:///mnt/mmc/.vpn/bar.png', 1), (b'file:///mnt/mmc/.vpn/bar-on.png', 1),
    (b'file:///mnt/mmc/Music/bar.png', 0),   # not an app's folder
    (b'file:///tmp/.vpn/bar.png', 0),        # not the card
    (b'file:///mnt/mmc/.bar/icon.png', 0),   # an app called bar: its Streaming icon is no bar icon
    (b'file:///mnt/mmc/.vpn/icon.png', 0), (b'file:///mnt/mmc/.vpn/bar.jpg', 0), (b'bar.png', 0), (None, 0)])
def test_a_bar_icon_is_a_bar_png_in_an_app_s_folder_on_the_card(fw, name, bar):
    World(fw)
    assert fw.fn('addon_is_bar_icon', C.c_int, C.c_char_p)(name) == bar


def test_scan_finds_apps_by_name(fw):
    card(fw, one=b'name=zed\n', two=b'name=Alpha\n', three=b'name=beta\n')
    assert scan(fw) == 3
    assert names(fw, 'addon_name') == [None, b'Alpha', b'beta', b'zed', None]
    assert names(fw, 'addon_id') == [None, b'two', b'three', b'one', None]


def test_rows_and_takeovers_are_by_name_whatever_order_the_card_lists_the_folders_in(fw):
    """Apps are kept by name, as the rows are, and so are Boot To's takeover apps: the card's listing order (readdir's,
    here neither sorted nor reversed) is no part of it."""
    card(fw, beta=b'name=Beta\ntakeover=1\n', alpha=b'name=Alpha\ntakeover=1\n', delta=b'name=Delta\ntakeover=1\n',
         charlie=b'name=Charlie\ntakeover=1\n')
    assert scan(fw) == 4 and names(fw, 'addon_name')[1:-1] == [b'Alpha', b'Beta', b'Charlie', b'Delta']
    name = fw.fn('addon_takeover_name', C.c_char_p, C.c_int)
    assert fw.fn('addon_takeovers', C.c_int)() == 4 and [name(k) for k in range(4)] == [b'Alpha', b'Beta', b'Charlie', b'Delta']


def test_boot_to_follows_the_rows_on_two_names_that_differ_only_in_case(fw):
    """Boot To steps through the takeover apps by name as the rows list them: two whose names differ only in case come
    in one order on both."""
    card(fw, up=b'name=Rockbox\ntakeover=1\n', low=b'name=rockbox\ntakeover=1\n')
    assert scan(fw) == 2
    ident = fw.fn('addon_takeover_id', C.c_char_p, C.c_int)
    assert fw.fn('addon_takeovers', C.c_int)() == 2 and [ident(k) for k in range(2)] == names(fw, 'addon_id')[1:-1]


def test_a_manifests_keys_and_defaults(fw):
    card(fw, one=b'name=N\nsearch=Find it\nqr=1\ngame=1\naudio=1\n', two=b'other=1\n', three=b'game=1\naudio=2\n',
         four=b'game=1\naudio=3\n')
    scan(fw)
    one, two = ap(fw).a[0], ap(fw).a[1]
    assert (one.name, one.tips, one.qr, one.game, one.audio) == (b'N', b'Find it', 1, 1, 1)
    assert (two.name, two.tips, two.qr, two.game, two.audio) == (b'two', b'Search', 0, 0, 0)
    assert (one.nostop, one.more, two.nostop, two.more) == (0, b'', 0, b'')
    assert (slot(fw, b'three').audio, slot(fw, b'four').audio) == (2, 0)  # audio=3 is no sound of the game's own


@pytest.mark.parametrize('manifest,nostop,more', [
    (b'name=N\nstop=0\nmore=playlists Playlists\n', 1, b'playlists Playlists'),
    (b'name=N\r\nstop=0\r\nmore=playlists\r\n', 1, b'playlists'),  # a Windows editor's line ends
    (b'name=N\nstop=1\n', 0, b''),
    (b'name=N\nstop=no\n', 0, b''),  # as text: only 0 drops the Stop row
])
def test_a_manifest_can_drop_the_stop_row_and_take_now_playings_more(fw, manifest, nostop, more):
    card(fw, one=manifest)
    scan(fw)
    assert (ap(fw).a[0].nostop, ap(fw).a[0].more) == (nostop, more)


@pytest.mark.parametrize('manifest,asks', [
    (b'name=N\nwifi=1\nwifiplay=1\n', 1), (b'name=N\r\nwifi=1\r\nwifiplay=1\r\n', 1),  # a Windows editor's line ends
    (b'name=N\nwifi=1\n', 0), (b'name=N\nwifi=1\nwifiplay=0\n', 0), (b'name=N\nwifi=1\nwifiplay=yes\n', 0),
    (b'name=N\nwifiplay=1\n', 0), (b'name=N\nwifi=0\nwifiplay=1\n', 0),  # only an app that follows the link
])
def test_a_wifi_app_can_ask_for_the_radio_while_music_plays(fw, manifest, asks):
    """wifiplay=1 on a wifi=1 app: Smart Wi-Fi's addon_wifiplay counts it while music plays, started or not (the
    radio off stopped it, and playing brings both back); not paused or stopped, nor an app the link doesn't start."""
    world = card(fw, one=manifest, two=b'name=Two\n')
    status = [2]
    fw.mock('mclGetPlayStatus', lambda *_: status[0])
    wifiplay = fw.fn('addon_wifiplay', C.c_int)
    assert wifiplay() == 0  # no scan yet: no app known
    scan(fw)
    one = ap(fw).a[0]
    assert one.wifiplay == asks and ap(fw).a[1].wifiplay == 0 and wifiplay() == asks
    for status[0] in (1, 3):  # stopped, paused
        assert wifiplay() == 0
    status[0] = 2
    one.launched = 1  # running, it asks as before
    assert wifiplay() == asks
    for held in ('wifi_off', 'hidden', 'bt'):  # the user's stop; one the link never starts; Bluetooth's
        setattr(one, held, 1)
        assert wifiplay() == 0
        setattr(one, held, 0)
    one.present = 0  # taken off the card
    assert wifiplay() == 0
    one.present = 1
    del world.files[b'/mnt/mmc/.one/q2-one']  # deleted over USB storage, no link to scan the card again
    assert wifiplay() == 0


@pytest.mark.parametrize('manifest, nowifi, counts', [
    (b'name=N\nwifi=0\n', 1, 0), (b'name=N\r\nwifi=0\r\n', 1, 0),  # a Windows editor's line ends
    (b'name=N\n', 0, 1), (b'name=N\nwifi=00\n', 0, 1), (b'name=N\nwifi=off\n', 0, 1),  # as text: only 0
    (b'name=N\nwifi=1\n', 0, 0),  # it uses the network, but follows the link (addon_wifi.c): it doesn't hold it
])
def test_a_manifest_can_say_its_app_never_uses_the_network(fw, manifest, nowifi, counts):
    """wifi=0: Smart Wi-Fi's addon_running never counts the app, started or restarting, and its page open is no
    network page's (addon_offline, which smart_wifi.c's net_page_open asks)."""
    card(fw, one=manifest, two=b'name=Two\n')
    scan(fw)
    one, two = ap(fw).a[0], ap(fw).a[1]
    running, offline = fw.fn('addon_running', C.c_int), fw.fn('addon_offline', C.c_int)
    assert one.nowifi == nowifi and two.nowifi == 0 and running() == 0 and offline() == 0
    one.launched = 1
    assert running() == counts
    one.launched, one.restart = 0, 1  # Retry's restart
    assert running() == counts
    two.launched = 1  # another app still counts
    assert running() == 1
    pg = fw.var('addon__pg', Pg)
    pg.page, pg.a = 1, 0  # its page open
    assert offline() == nowifi
    pg.a = 1
    assert offline() == 0


def test_a_hidden_app_has_no_streaming_row(fw):
    card(fw, one=b'name=One\n', airplay=b'name=AirPlay\nhidden=1\n')  # opened by id instead (addon_open_id)
    assert scan(fw) == 1 and names(fw, 'addon_id') == [None, b'one', None]
    assert (ap(fw).a[1].id, ap(fw).a[1].hidden, ap(fw).a[1].present) == (b'airplay', 1, 1)


ROWS = ROW_STREAMING, ROW_GAMES, ROW_LIBRARY = range(3)  # addon.c's, in the order Ap's cnt counts them: Streaming, games, libs
ROW_NETWORK = 3


@pytest.mark.parametrize('manifest, row', [
    (b'name=N\n', ROW_STREAMING), (b'name=N\ngame=1\n', ROW_GAMES),  # without the key: as firmware before it lists them
    (b'name=N\nrow=library\n', ROW_LIBRARY), (b'name=N\ngame=1\nrow=library\n', ROW_LIBRARY),
    (b'name=N\nrow=games\n', ROW_GAMES), (b'name=N\ngame=1\nrow=streaming\n', ROW_STREAMING),  # the row, not the kind
    (b'name=N\r\nrow=library\r\n', ROW_LIBRARY),  # a Windows editor's line ends
    (b'name=N\nrow=Library\n', ROW_STREAMING), (b'name=N\ngame=1\nrow=librarys\n', ROW_GAMES),  # another word: as without it
])
def test_a_manifest_says_where_its_row_is(fw, manifest, row):
    card(fw, one=manifest)
    scan(fw)
    assert ap(fw).a[0].row == row and (ap(fw).cnt[0], ap(fw).cnt[1], ap(fw).cnt[2]) == tuple(int(row == r) for r in ROWS)


def test_wifi_and_network_keys(fw):
    card(fw, vpn=b'name=Tunnel\nqr=1\nwifi=1\nrow=network\r\n', foo=b'name=Foo\n')
    assert fw.fn('addon_network', C.c_int)() == 1
    name = fw.fn('addon_network_name', C.c_char_p, C.c_int)
    assert [name(k) for k in (-1, 0, 1)] == [None, b'Tunnel', None]
    assert names(fw, 'addon_name') == [None, b'Foo', None]  # not on Streaming
    a = ap(fw).a[[ap(fw).a[i].id for i in range(2)].index(b'vpn')]
    assert (a.row, a.wifi, a.wifi_off) == (ROW_NETWORK, 1, 0)


@pytest.mark.parametrize('manifest', [b'name=N\nrow=setting\n', b'name=N\nrow=Settings\n'])
def test_unknown_row_still_streaming(fw, manifest):
    card(fw, one=manifest)
    assert fw.fn('addon_network', C.c_int)() == 0 and ap(fw).cnt[0] == 1


@pytest.mark.parametrize('manifest, wifi', [(b'wifi=1\n', 1), (b'wifi=1\r\n', 1), (b'wifi=0\n', 0), (b'wifi=yes\n', 0), (b'', 0)])
def test_only_wifi_1_follows_the_link(fw, manifest, wifi):
    card(fw, one=b'name=N\n' + manifest)
    scan(fw)
    assert ap(fw).a[0].wifi == wifi


def test_caps_has_wifi_and_network(fw):
    world = card(fw, one=b'name=N\n')
    scan(fw)
    words = world.files[b'/tmp/q2-addon.caps'].split()
    assert b'wifi' in words and b'network' in words


def test_caps_has_needs(fw):
    world = card(fw, one=b'name=N\n')
    scan(fw)
    words = world.files[b'/tmp/q2-addon.caps'].split()
    assert b'needs' in words


@pytest.mark.parametrize('manifest,ids', [
    (b'needs=vault\n', [b'vault']), (b'needs=vault,b\r\n', [b'vault', b'b']), (b'needs= vault , b \n', [b'vault', b'b']),
    (b'name=A\n', []), (b'needs=\n', []), (b'needs=Bad!,x y,,c-d,,UPPER,\n', [b'c-d']),
    (b'needs=,,,a b,c-d,UPPER,x/../y,aaaaaaaaaaaaaaaaaaaaa\n', [b'c-d']),
    (b'needs=a,b,c,d,e\n', [b'a', b'b', b'c', b'd'])])
def test_needs_lists_the_ids(fw, manifest, ids):
    card(fw, foo=manifest)
    scan(fw)
    a = ap(fw).a[0]
    assert a.id == b'foo'
    assert [a.needs[i].value for i in range(a.nneeds)] == ids


def test_a_wifi_app_does_not_hold_the_radio(fw):
    world = card(fw, vpn=b'name=Tunnel\nwifi=1\n', foo=b'name=Foo\n')
    scan(fw)
    running = fw.fn('addon_running', C.c_int)
    fw.fn('addon_follow_start', None, C.c_int)(0)
    vpn = [ap(fw).a[i] for i in range(2) if ap(fw).a[i].id == b'vpn'][0]
    assert vpn.launched == 1 and world.of('system') == [(b'Q2_APP_DIR=/mnt/mmc/.vpn /bin/sh /mnt/mmc/.vpn/run',)]
    assert running() == 0
    fw.fn('addon_follow_start', None, C.c_int)(0)  # already running: no second start
    assert len(world.of('system')) == 1
    foo = [ap(fw).a[i] for i in range(2) if ap(fw).a[i].id == b'foo'][0]
    foo.launched = 1
    assert running() == 1


def test_a_user_stop_marks_a_wifi_app_off_until_released(fw):
    world = card(fw, vpn=b'name=Tunnel\nwifi=1\n')
    scan(fw)
    fw.fn('addon_follow_start', None, C.c_int)(0)
    fw.fn('addon_stop', None)()  # Stop Streaming Services
    a = ap(fw).a[0]
    assert (a.launched, a.wifi_off) == (0, 1)
    fw.fn('addon_follow_start', None, C.c_int)(0)
    assert len(world.of('system')) == 2  # the start and the stop: no second start
    fw.fn('addon_follow_release', None, C.c_int)(0)
    fw.fn('addon_follow_start', None, C.c_int)(0)
    assert a.wifi_off == 0 and a.launched == 1 and len(world.of('system')) == 3


def test_the_follower_stop_leaves_wifi_off_clear(fw):
    world = card(fw, vpn=b'name=Tunnel\nwifi=1\n', foo=b'name=Foo\n')
    scan(fw)
    fw.fn('addon_follow_start', None, C.c_int)(0)
    for i in range(2):
        if ap(fw).a[i].id == b'foo':
            ap(fw).a[i].launched = 1
    world.files[b'/tmp/q2-vpn'] = b'1234'
    fw.fn('addon_follow_stop', None, C.c_int)(0)
    vpn, foo = sorted((ap(fw).a[i] for i in range(2)), key=lambda a: a.id != b'vpn')
    assert (vpn.launched, vpn.wifi_off, foo.launched) == (0, 0, 1)  # a plain app is not the follower's


def test_the_app_store_says_a_network_app_is_in_network_services(fw):
    # netupdate.c's "<name> is ready in <where>" after an install: ROW_NETWORK had no entry
    card(fw, vpn=b'name=Tunnel\nrow=network\n')
    assert fw.fn('addon_where', C.c_char_p, C.c_char_p)(b'vpn') == b'Network Services'


def test_network_rows_are_by_name_with_the_52_px_icon_first(fw):
    card(fw, zeta=(b'name=Zeta\nrow=network\n', ('icon.png', 'icon-40.png')), alpha=b'name=Alpha\nrow=network\n')
    name, icon = fw.fn('addon_network_name', C.c_char_p, C.c_int), fw.fn('addon_network_icon', C.c_char_p, C.c_int)
    assert fw.fn('addon_network', C.c_int)() == 2
    assert [name(k) for k in range(-1, 3)] == [None, b'Alpha', b'Zeta', None]
    assert [icon(k) for k in range(2)] == [b'stream_app', b'file:///mnt/mmc/.zeta/icon.png']
    out = fw.fn('addon_network_icon', C.c_void_p, C.c_int)  # as an address: a wrong one fails here, not in the read
    assert [out(k) for k in (-1, 2)] == [None, None]  # none past either end, as the names


def bar_app(fw, world, name, size=(16, 16), state=b'bar=1\n', icon='bar.png'):
    """App name on the card with an icon file of size, running, its status file state; polled."""
    if size:
        world.files[f'/mnt/mmc/.{name}/{icon}'.encode()] = png(*size)
    scan(fw)
    a = [ap(fw).a[i] for i in range(ap(fw).n) if ap(fw).a[i].id == name.encode()][0]
    a.launched, a.launch_at = 1, world.ms
    world.files[f'/tmp/q2-{name}'.encode()] = b'1'
    world.files[f'/tmp/q2-{name}.state'.encode()] = state
    world.ms += 1000
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(a))
    return a


def bar_icon(fw):
    return fw.fn('addon_bar_icon', C.c_char_p)()


def test_bar_icon_while_state_says_so(fw):
    world = card(fw, foo=b'name=Foo\n')
    a = bar_app(fw, world, 'foo')
    assert bar_icon(fw) == b'file:///mnt/mmc/.foo/bar.png'
    world.files[b'/tmp/q2-foo.state'] = b'qr=x\nbar=0\n'
    world.ms += 1000
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(a))
    assert bar_icon(fw) is None
    world.files[b'/tmp/q2-foo.state'] = b'bar=1\n'
    world.ms += 1000
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(a))
    assert bar_icon(fw) == b'file:///mnt/mmc/.foo/bar.png'
    a.launched = 0  # stopped
    assert bar_icon(fw) is None


@pytest.mark.parametrize('size', [(16, 21), (41, 16), None, (0, 16), (16, 0)])  # (0, 16), (16, 0): a corrupt file
def test_bar_icon_too_big_or_missing_is_none(fw, size):
    world = card(fw, foo=b'name=Foo\n')
    bar_app(fw, world, 'foo', size)
    assert bar_icon(fw) is None


def test_bar_icon_at_its_limits(fw):
    world = card(fw, foo=b'name=Foo\n')
    bar_app(fw, world, 'foo', (40, 20))
    assert bar_icon(fw) == b'file:///mnt/mmc/.foo/bar.png'


def test_bar_0_is_no_icon_though_a_bar_0_png_is_there(fw):
    world = card(fw, foo=b'name=Foo\n')
    world.files[b'/mnt/mmc/.foo/bar-0.png'] = png(16, 16)
    a = bar_app(fw, world, 'foo')
    assert bar_icon(fw) == b'file:///mnt/mmc/.foo/bar.png'
    world.files[b'/tmp/q2-foo.state'] = b'bar=0\n'
    world.ms += 1000
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(a))
    assert bar_icon(fw) is None and fw.fn('addon_bar_width', C.c_int)() == 0


def test_the_bar_is_repainted_when_its_icon_comes_or_goes(fw):
    # the bar's own paint picks the icon (bar_sync); an app starting, stopping or flipping bar= repaints nothing else
    bar = C.c_void_p(0x5000)
    fw.var('fw_ctx_system_bar', C.c_void_p).value = bar.value
    world = card(fw, foo=b'name=Foo\n')
    a = bar_app(fw, world, 'foo')
    repaints = lambda: [c for c in fw.calls('widget_invalidate_force') if c[1][0] == bar.value]
    fw.fn('addon_poll', None)()
    assert len(repaints()) == 1
    fw.fn('addon_poll', None)()
    assert len(repaints()) == 1  # no change, no repaint
    a.launched = 0  # stopped, as the Wi-Fi follower stops it
    fw.fn('addon_poll', None)()
    assert len(repaints()) == 2
    assert all(c[1][1] == 0 for c in repaints())  # the whole bar: no rect


def test_the_bar_is_repainted_when_its_icon_changes_word(fw):
    # bar=on -> bar=off rewrites the app's icon in place: the same pointer, another picture
    bar = C.c_void_p(0x5000)
    fw.var('fw_ctx_system_bar', C.c_void_p).value = bar.value
    world = card(fw, vpn=b'name=Tunnel\n')
    world.files[b'/mnt/mmc/.vpn/bar-off.png'] = png(16, 16)
    a = bar_app(fw, world, 'vpn', state=b'bar=on\n', icon='bar-on.png')
    repaints = lambda: [c for c in fw.calls('widget_invalidate_force') if c[1][0] == bar.value]
    fw.fn('addon_poll', None)()
    assert len(repaints()) == 1
    world.files[b'/tmp/q2-vpn.state'] = b'bar=off\n'
    world.ms += 1000
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(a))
    fw.fn('addon_poll', None)()
    assert bar_icon(fw) == b'file:///mnt/mmc/.vpn/bar-off.png' and len(repaints()) == 2


def test_a_bar_word_picks_its_icon(fw):
    # bar=<word> shows bar-<word>.png: a VPN's connected and greyed icons, switched as its state changes
    world = card(fw, vpn=b'name=Tunnel\n')
    world.files[b'/mnt/mmc/.vpn/bar-off.png'] = png(16, 16)
    world.files[b'/mnt/mmc/.vpn/bar-.png'] = png(16, 16)  # an empty word must not show this
    a = bar_app(fw, world, 'vpn', state=b'bar=on\n', icon='bar-on.png')
    assert bar_icon(fw) == b'file:///mnt/mmc/.vpn/bar-on.png'
    for state, icon in ((b'qr=x\nbar=off\r\n', b'file:///mnt/mmc/.vpn/bar-off.png'), (b'bar=on\n', b'file:///mnt/mmc/.vpn/bar-on.png'),
                        (b'bar=gone\n', None), (b'bar=0\n', None), (b'', None),
                        (b'bar=on\n', b'file:///mnt/mmc/.vpn/bar-on.png'), (b'bar=\n', None)):
        world.files[b'/tmp/q2-vpn.state'] = state
        world.ms += 1000
        fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(a))
        assert bar_icon(fw) == icon, state


def test_a_bar_icon_is_looked_up_when_its_word_changes_not_at_every_poll(fw):
    world = card(fw, vpn=b'name=Tunnel\n')
    world.files[b'/mnt/mmc/.vpn/bar-off.png'] = png(16, 16)
    a = bar_app(fw, world, 'vpn', state=b'bar=on\n', icon='bar-on.png')
    looks = lambda: [list(world.names.values()).count(b'/mnt/mmc/.vpn/bar-%s.png' % word) for word in (b'on', b'off')]

    def poll():
        world.ms += 1000
        fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(a))
    for _ in range(3):
        poll()
    assert looks() == [1, 0]
    world.files[b'/tmp/q2-vpn.state'] = b'bar=off\n'
    poll()  # the polls do look: a new word's icon is found at the next
    assert looks() == [1, 1] and bar_icon(fw) == b'file:///mnt/mmc/.vpn/bar-off.png'


@pytest.mark.parametrize('word, shown', [
    (b'../x', 0), (b'On', 0), (b'a' * 9, 0), (b'a b', 0), (b'x.y', 0), (b'o-n', 0),
    (b'a`', 0), (b'a{', 0), (b'a/', 0), (b'a:', 0),  # the characters beside a to z and 0 to 9
    (b'abcdefgh', 1), (b'a0z9', 1)])                 # eight of them; the ranges' own ends
def test_a_bar_word_is_one_to_eight_of_a_to_z_and_0_to_9_and_any_other_is_none(fw, word, shown):
    """The word becomes part of a file's name, bar-<word>.png in the app's own folder. A file of that very name is
    on the card in every case: only the word decides."""
    world = card(fw, vpn=b'name=Tunnel\n')
    icon = b'/mnt/mmc/.vpn/bar-' + word + b'.png'
    world.files[icon] = png(16, 16)
    bar_app(fw, world, 'vpn', size=None, state=b'bar=' + word + b'\n')
    assert bar_icon(fw) == (b'file://' + icon if shown else None)


def test_the_bar_icon_s_width_is_its_own(fw):
    world = card(fw, vpn=b'name=Tunnel\n')
    bar_app(fw, world, 'vpn', size=(16, 16))
    width = fw.fn('addon_bar_width', C.c_int)
    assert width() == 16
    world2 = card(fw, wide=b'name=Wide\n')
    a = bar_app(fw, world2, 'wide', size=(40, 20))
    assert a.barw == 40


def test_bar_icon_first_by_name(fw):
    world = card(fw, zz=b'name=Zed\n', aa=b'name=alpha\n')
    bar_app(fw, world, 'zz', (30, 20))
    bar_app(fw, world, 'aa', (16, 16))
    assert bar_icon(fw) == b'file:///mnt/mmc/.aa/bar.png' and fw.fn('addon_bar_width', C.c_int)() == 16


def test_library_s_apps_are_by_name(fw):
    card(fw, tools=(b'name=Utilities\nrow=library\n', ('icon.png', 'icon-40.png')), mixtape=b'name=Mixtape\nrow=library\n',
         small=(b'name=small\nrow=library\n', ('icon-40.png',)), foo=(b'name=Foo\n', ('icon.png', 'icon-40.png')))
    name = fw.fn('addon_lib_name', C.c_char_p, C.c_int)
    assert fw.fn('addon_libs', C.c_int)() == 3 and [name(k) for k in range(-1, 4)] == [None, b'Mixtape', b'small', b'Utilities', None]
    assert names(fw, 'addon_name') == [None, b'Foo', None]  # Streaming keeps the others, its 40 px icon first
    assert names(fw, 'addon_icon') == [None, b'file:///mnt/mmc/.foo/icon-40.png', None]
    where = fw.fn('addon_where', C.c_char_p, C.c_char_p)
    assert (where(b'tools'), where(b'foo')) == (b"Library's Apps", b'Streaming')


def test_names_are_cut_at_a_whole_character(fw):
    card(fw, one='name={}\n'.format('é' * 40).encode())
    scan(fw)
    assert ap(fw).a[0].name == 'é'.encode() * 15


def test_what_is_no_app(fw):
    world = card(fw, good=b'name=G\n')
    world.dirs[b'/mnt/mmc'] += [b'Music', b'.', b'..', b'.Bad', b'.a b', b'.' + b'a' * 16, b'.nomanifest']
    assert scan(fw) == 1 and ap(fw).n == 1


def test_an_empty_manifest_is_no_app(fw):
    card(fw, one=b'')
    assert scan(fw) == 0 and ap(fw).n == 0


def test_an_app_without_its_binary_is_not_shown(fw):
    world = card(fw, one=b'name=N\n')
    del world.files[b'/mnt/mmc/.one/q2-one']
    assert scan(fw) == 0 and ap(fw).a[0].present == 0


def test_icons_prefer_the_rows_size(fw):
    card(fw, a=(b'x=1\n', ['icon-40.png', 'icon.png']), b=(b'x=1\n', ['icon.png']), c=b'x=1\n')
    scan(fw)
    assert [ap(fw).a[i].icon for i in range(3)] == [b'file:///mnt/mmc/.a/icon-40.png', b'file:///mnt/mmc/.b/icon.png', b'stream_app']
    assert names(fw, 'addon_icon')[1] == b'file:///mnt/mmc/.a/icon-40.png'


def test_the_longest_ids_icon_fits(fw):
    i = 'a' * 15
    card(fw, **{i: (b'x=1\n', ['icon-40.png'])})
    scan(fw)
    assert ap(fw).a[0].icon == f'file:///mnt/mmc/.{i}/icon-40.png'.encode()


@pytest.mark.parametrize('w,h,shown', [(40, 40, 1), (128, 128, 1), (129, 40, 0), (40, 129, 0), (4000, 4000, 0), (0, 0, 0),
                                       (0, 40, 0), (40, 0, 0)])  # a side of 0: a corrupt file on the card
def test_an_icon_over_art_max_is_the_shared_one(fw, w, h, shown):
    world = card(fw, a=(b'x=1\n', ['icon-40.png']))
    world.files[b'/mnt/mmc/.a/icon-40.png'] = png(w, h)
    scan(fw)
    assert ap(fw).a[0].icon == (b'file:///mnt/mmc/.a/icon-40.png' if shown else b'stream_app')


def test_a_too_big_row_icon_falls_back_to_the_other_then_the_shared_one(fw):
    world = card(fw, a=(b'x=1\n', ['icon-40.png', 'icon.png']), b=(b'x=1\n', ['icon.png']), c=(b'x=1\n', ['icon-40.png', 'icon.png']))
    world.files[b'/mnt/mmc/.a/icon-40.png'] = png(4000, 4000)
    world.files[b'/mnt/mmc/.b/icon.png'] = b'not a picture'
    world.files[b'/mnt/mmc/.c/icon.png'] = png(4000, 4000)
    scan(fw)
    assert [ap(fw).a[i].icon for i in range(3)] == [b'file:///mnt/mmc/.a/icon.png', b'stream_app', b'file:///mnt/mmc/.c/icon-40.png']


def test_a_slot_keeps_its_app_across_scans_and_an_app_gone_goes_from_the_list(fw):
    world = card(fw, one=b'name=N\n', two=b'name=M\n')
    scan(fw)
    ap(fw).a[0].launched = 1
    world.dirs[b'/mnt/mmc'].remove(b'.two')
    assert scan(fw) == 1 and ap(fw).n == 2 and ap(fw).a[0].launched == 1 and ap(fw).a[1].present == 0


def test_more_apps_than_slots(fw):
    card(fw, **{f'a{i}': b'x=1\n' for i in range(APPS_MAX + 3)})
    assert scan(fw) == APPS_MAX


def test_the_features_are_published_at_every_scan(fw):
    world = card(fw)
    scan(fw)
    assert world.written[b'/tmp/q2-addon.caps.tmp'] == b'playlist progress pages library goto sleep game audio sections art window urls sort field more fav now fieldtext wake audio2 dim gameview eq screen volume wifi network bar switch playkept playing takeover player input needs bt seen secrets places wifiplay wifihold source nowplaying covers cjkcustom coverat options playernow typing dsp\n'
    assert world.of('rename') == [(b'/tmp/q2-addon.caps.tmp', b'/tmp/q2-addon.caps')]


def test_hostile_manifests(fw):
    for raw in hostile(41, [b'name=Foo Bar\nsearch=Find\nqr=1\ngoto=1\n'], 600, b'%\t\n=/. \r', 120, b'\n'):
        world = card(fw, one=raw)
        ap(fw).n = 0
        n = scan(fw)
        assert n in (0, 1)
        if n:
            assert len(ap(fw).a[0].name) < 32 and len(ap(fw).a[0].tips) < 32


@pytest.mark.parametrize('name,yes', [
    (b'file:///mnt/mmc/.foo/icon.png', 1), (b'file:///mnt/mmc/.foo/icon-40.png', 1), (b'file:///mnt/mmc/./icon.png', 1),
    (b'file:///mnt/mmc/.foo/other.png', 0), (b'file:///mnt/mmc/foo/icon.png', 0), (b'/mnt/mmc/.foo/icon.png', 0), (b'stream_app', 0), (b'', 0),
])
def test_a_card_apps_icon_name(fw, name, yes):
    World(fw)
    assert fw.fn('addon_is_icon', C.c_int, C.c_char_p)(name) == yes


def test_no_name_is_no_icon(fw):
    World(fw)
    assert fw.fn('addon_is_icon', C.c_int, C.c_char_p)(None) == 0


def stop(fw, raw, size=96):
    world = World(fw, {} if raw is None else {b'/tmp/q2-foo': raw})
    out = block(fw, size=size)
    fw.fn('addon__stop_cmd', None, C.c_char_p, C.c_void_p, C.c_uint)(b'/tmp/q2-foo', out, size)
    return C.string_at(out)


def test_stopping_an_app_asks_its_loop_or_clears_a_stale_pid(fw):
    assert stop(fw, b'1234\n') == b'kill 1234 2>/dev/null || rm -f /tmp/q2-foo'
    assert stop(fw, b'1234') == b'kill 1234 2>/dev/null || rm -f /tmp/q2-foo'
    for raw in (b' 1234', b'1234 ', b'1234\n\n', b'\t1234 \n'):
        assert stop(fw, raw) == b'kill 1234 2>/dev/null || rm -f /tmp/q2-foo'


@pytest.mark.parametrize('raw', [None, b'', b'\n', b'-9 -1', b'1234 -9 -1\n', b'1234\n-1', b'123 456', b'+5', b'0x10', b'10000000', b'4294967297', b'1', b'0', b'-5', b'x', b'99999999999'])
def test_a_pid_file_that_is_not_one_pid_kills_nothing(fw, raw):
    assert stop(fw, raw) == b'rm -f /tmp/q2-foo'


@pytest.mark.parametrize('file, names, link, process, stops', [
    (APP_UID, 1, False, APP_UID, True), (APP_UID, 1, False, 0, False), (APP_UID, 1, False, None, False), (0, 1, False, 0, True),
    (APP_UID, 1, True, 0, False), (APP_UID, 1, True, APP_UID, True), (0, 1, True, 0, False), (0, 2, False, 0, False),
    (0, 0, False, 0, False), (99, 1, False, 0, False)],
    ids=['its-loop', 'demo', 'gone', 'root-app', 'link-to-roots', 'link-to-its-own', 'root-symlink', 'hard-link-to-roots',
         'unlinked', 'another-users'])
def test_an_apps_pid_file_has_root_stop_only_the_app_users_processes(fw, file, names, link, process, stops):
    """A pid file is its app's to write: whatever pid one of the app user's names, only a process of that user is signalled.
    Root's own file (a root=1 app's loop) is trusted, but not through another name the app user gave it."""
    pid, target = b'/tmp/q2-foo', b'/tmp/other.pid'
    world = World(fw, {target if link else pid: b'1234\n'}, {} if process is None else {b'/proc/1234': []})
    world.links, world.names_of = {pid: target} if link else {}, {pid: names}
    world.owner = {pid: file, b'/proc/1234': process}
    out = block(fw, size=96)
    fw.fn('addon__stop_cmd', None, C.c_char_p, C.c_void_p, C.c_uint)(pid, out, 96)
    assert C.string_at(out) == (b'kill 1234 2>/dev/null || ' if stops else b'') + b'rm -f /tmp/q2-foo'


def stop_with_environment(fw, data):
    pid = b'/tmp/q2-foo'
    world = World(fw, {pid: b'321', b'/proc/321/environ': data}, {b'/proc/321': []})
    world.owner = {pid: APP_UID, b'/proc/321': APP_UID}
    out = block(fw, size=96)
    fw.fn('addon__stop_cmd', None, C.c_char_p, C.c_void_p, C.c_uint)(pid, out, 96)
    return C.string_at(out)


@pytest.mark.parametrize('entry, stops', [
    (b'Q2_APP_DIR=/mnt/mmc/.foo\0', True),
    (b'Q2_APP_DIR=/mnt/mmc/.q2/apps/foo\0', True),
    (b'Q2_APP_DIR=/mnt/mmc/.foobar\0', False),
    (b'Q2_APP_DIR=/mnt/mmc/.q2/apps/bar\0', False),
    (b'OTHER=Q2_APP_DIR=/mnt/mmc/.bar\0', True),
    (b'Q2_APP_DIR=/mnt/mmc/.bar', True),  # incomplete entry
    (b'Q2_APP_DIR=/mnt/mmc/.bar/assets\0', True),  # not a launcher directory
    (b'LANG=C\0', True),
])
def test_only_a_complete_different_launcher_directory_rules_out_an_app_pid(fw, entry, stops):
    cmd = stop_with_environment(fw, b'PATH=/bin\0' + entry)
    assert cmd == (b'kill 321 2>/dev/null || ' if stops else b'') + b'rm -f /tmp/q2-foo'


@pytest.mark.parametrize('extra', [0, 1])
def test_only_a_directory_terminated_inside_the_read_counts(fw, extra):
    marker = b'Q2_APP_DIR=/mnt/mmc/.bar\0'
    data = b'X=' + b'x' * (4096 + extra - len(marker) - 3) + b'\0' + marker
    cmd = stop_with_environment(fw, data)
    assert cmd == (b'kill 321 2>/dev/null || ' if extra else b'') + b'rm -f /tmp/q2-foo'


def test_the_longest_stop_command_fits_its_buffer(fw):
    pid = b'/tmp/q2-' + b'a' * 15
    World(fw, {pid: b'1234567'})
    out = block(fw, size=96)
    fw.fn('addon__stop_cmd', None, C.c_char_p, C.c_void_p, C.c_uint)(pid, out, 96)
    assert C.string_at(out).endswith(b'rm -f ' + pid) and len(C.string_at(out)) < 96


def test_a_stop_command_is_cut_to_its_buffer(fw):
    assert stop(fw, b'1234', 8) == b'kill 12'


def test_the_apps_page_forgets_only_the_app_in_its_folder(fw):
    a = ap(fw)
    a.n, a.a[0].id, a.a[1].id = 2, b'foo', b'bar'
    for i in (0, 1):
        a.a[i].launched = a.a[i].hold = a.a[i].relaunch = a.a[i].restart = 1
    forget = fw.fn('addon_forget', None, C.c_char_p)
    forget(b'.foo')
    assert (a.a[0].launched, a.a[0].hold, a.a[0].relaunch, a.a[0].restart) == (0, 0, 0, 0)
    assert a.a[1].launched == 1
    for other in (b'bar', b'.baz', b'', None):
        forget(other)
    assert a.a[1].launched == 1


def test_quit_asks_and_waits_for_the_loop_to_go(fw):
    world = World(fw, {b'/tmp/q2-foo': b'1234'})
    sleeps = []
    def usleep(us, *_):
        sleeps.append(us)
        if len(sleeps) == 3:
            del world.files[b'/tmp/q2-foo']
    fw.mock('fw_usleep', usleep)
    fw.fn('addon_quit', None, C.c_char_p)(b'.foo')
    assert world.of('system') == [(b'kill 1234 2>/dev/null || rm -f /tmp/q2-foo',)] and sleeps == [50000] * 3


def test_quit_gives_up_after_its_wait(fw):
    world = World(fw, {b'/tmp/q2-foo': b'1234'})
    fw.mock('fw_usleep', lambda *_: setattr(world, 'now', world.now + 1))
    fw.fn('addon_quit', None, C.c_char_p)(b'.foo')
    assert world.now == 1020  # QUIT_MS, 20 s


@pytest.mark.parametrize('folder', [b'foo', b'.', b'..', b'.a;b', b".a'b", b'.' + b'a' * 16, b'', None])
@pytest.mark.hostile('addon.c:addon_quit')
def test_quit_never_builds_a_command_from_a_bad_folder(fw, folder):
    world = World(fw)
    fw.fn('addon_quit', None, C.c_char_p)(folder)
    assert world.of('system') == [] and not fw.calls('fw_access')


def test_quit_with_no_loop_running_stops_nothing(fw):
    world = World(fw)
    fw.fn('addon_quit', None, C.c_char_p)(b'.foo')
    assert world.of('system') == []


def sm(fw):
    return fw.var('addon__sm', Sm)


def changed(fw, path=b'/mnt/mmc/.a'):
    return fw.fn('addon__changed', C.c_int, C.c_char_p)(path)


def test_a_change_is_seen_once_when_it_is_old_enough(fw):
    world = World(fw, dirs={b'/mnt/mmc/.a': []}, now=200)
    world.mtime[b'/mnt/mmc/.a'] = 100
    assert changed(fw) == 1 and sm(fw).seen == 100 and changed(fw) == 0


def test_a_change_in_the_last_second_is_looked_at_again(fw):
    world = World(fw, dirs={b'/mnt/mmc/.a': []}, now=200)
    world.mtime[b'/mnt/mmc/.a'] = 199
    assert changed(fw) == 1 and sm(fw).seen == 0 and changed(fw) == 1
    world.now = 201
    assert changed(fw) == 1 and sm(fw).seen == 199 and changed(fw) == 0


def test_a_missing_path_never_changed(fw):
    World(fw)
    assert changed(fw) == 0


def newer(fw, entries, last=b''):
    world = World(fw, dirs={b'/mnt/mmc/.a': entries}, now=500)
    world.mtime[b'/mnt/mmc/.a'] = 100
    sm(fw).seen = 0
    return fw.fn('addon__stream_newer', C.c_int, C.c_char_p, C.c_char_p)(b'/mnt/mmc/.a', last)


@pytest.mark.parametrize('entries,last,yes', [
    ([b'01.flac'], b'', 1), ([], b'', 0), ([b'.', b'..', b'.hidden'], b'', 0), ([b'a.part', b'b.tmp', b'c.PART', b'd.Tmp'], b'', 0),
    ([b'a.tmp.flac'], b'', 1), ([b'noext'], b'', 1),
    ([b'01.flac', b'02.flac'], b'02.flac', 0), ([b'01.flac', b'03.flac'], b'02.flac', 1), ([b'03.tmp'], b'02.flac', 0),
])
def test_a_song_after_the_last_one(fw, entries, last, yes):
    assert newer(fw, entries, last) == yes


def test_an_unchanged_folder_is_not_listed(fw):
    world = World(fw, dirs={b'/mnt/mmc/.a': [b'01.flac']}, now=500)
    world.mtime[b'/mnt/mmc/.a'] = 100
    sm(fw).seen = 100
    assert fw.fn('addon__stream_newer', C.c_int, C.c_char_p, C.c_char_p)(b'/mnt/mmc/.a', b'') == 0 and not fw.calls('fw_opendir')


def test_launch_waits_for_the_apps_page(fw):
    world = World(fw)
    a = ap(fw).a[0]
    a.id, a.run = b'foo', b'run'
    fw.fn('addon__launch', None, C.POINTER(App))(C.pointer(a))
    assert a.launched == 1 and world.of('system') == [(b'run',)] and a.launch_at == 1000


def test_stop_all_asks_each_running_app(fw):
    world = World(fw, {b'/tmp/q2-b': b'1234'})
    a = ap(fw)
    a.n = 3
    a.a[0].pid, a.a[0].launched, a.a[0].hold = b'/tmp/q2-a', 1, 1
    a.a[1].pid = b'/tmp/q2-b'
    a.a[2].pid, a.a[2].relaunch = b'/tmp/q2-c', 1
    fw.fn('addon_stop', None)()
    assert world.of('system') == [(b'rm -f /tmp/q2-a',), (b'kill 1234 2>/dev/null || rm -f /tmp/q2-b',)]
    assert a.a[0].launched == 0 and a.a[0].hold == 0 and a.a[2].relaunch == 0


def test_the_card_going_away_stops_apps_and_marks_them_to_start_again(fw):
    world = World(fw, {b'/tmp/q2-b': b'1234'})
    a = ap(fw)
    a.n = 3
    a.a[0].pid, a.a[0].launched = b'/tmp/q2-a', 1
    a.a[1].pid = b'/tmp/q2-b'
    a.a[2].pid = b'/tmp/q2-c'
    fw.mock('sleep_ms', lambda *_: world.files.clear())
    fw.fn('addon_card_away', None)()
    assert [(a.a[i].relaunch, a.a[i].launched) for i in range(3)] == [(1, 0), (1, 0), (0, 0)]
    assert len(world.of('system')) == 1 and len(fw.calls('sleep_ms')) == 1


def test_the_card_going_away_waits_three_seconds_at_most(fw):
    world = World(fw, {b'/tmp/q2-a': b'1234'})
    a = ap(fw)
    a.n, a.a[0].pid = 1, b'/tmp/q2-a'
    fw.mock('sleep_ms', lambda ms, *_: setattr(world, 'ms', world.ms + ms))
    fw.fn('addon_card_away', None)()
    assert len(fw.calls('sleep_ms')) == 60


@pytest.mark.parametrize('first', [0, 1], ids=['a goes first', 'b goes first'])
def test_the_card_going_away_waits_for_every_app_s_loop(fw, first):
    """Before USB storage takes the card, every app's loop is waited for: one still there after another has gone keeps
    the wait going, whichever goes first."""
    world = World(fw, {b'/tmp/q2-a': b'1234', b'/tmp/q2-b': b'1235'})
    a = ap(fw)
    a.n = 3
    a.a[0].pid, a.a[0].launched = b'/tmp/q2-a', 1
    a.a[1].pid, a.a[1].launched = b'/tmp/q2-b', 1
    a.a[2].pid = b'/tmp/q2-c'
    sleeps = []

    def sleep(ms, *_):
        sleeps.append(ms)
        world.files.pop((b'/tmp/q2-a', b'/tmp/q2-b')[first ^ (len(sleeps) - 1)], None)  # one loop goes, then the other
    fw.mock('sleep_ms', sleep)
    fw.fn('addon_card_away', None)()
    assert len(sleeps) == 2


def test_the_card_going_away_marks_an_app_waiting_on_retry_to_start_again(fw):
    """An app waiting on Retry is running as far as USB storage goes: it starts again when the card is back."""
    World(fw)
    a = ap(fw)
    a.n = 2
    a.a[0].pid, a.a[0].restart = b'/tmp/q2-a', 1  # Retry pending, its old loop gone
    a.a[1].pid = b'/tmp/q2-b'
    fw.fn('addon_card_away', None)()
    assert [(a.a[i].relaunch, a.a[i].restart) for i in range(2)] == [(1, 0), (0, 0)]


def test_a_second_card_away_keeps_an_app_marked_to_start_again(fw):
    World(fw)
    a = ap(fw)
    a.n = 1
    a.a[0].pid, a.a[0].launched = b'/tmp/q2-a', 1
    fw.fn('addon_card_away', None)()
    assert a.a[0].relaunch == 1
    fw.fn('addon_card_away', None)()
    assert a.a[0].relaunch == 1


def card_id(fw, path):
    out = block(fw, size=16)
    return C.string_at(out) if fw.fn('addon__card_id', C.c_int, C.c_char_p, C.c_void_p)(path, out) else None


@pytest.mark.parametrize('path,found', [
    (b'/mnt/mmc/.foo/a.flac', b'foo'), (b'/mnt/mmc/.' + b'a' * 15 + b'/x', b'a' * 15), (b'/mnt/mmc/.a-b/', b'a-b'),
    (b'/mnt/mmc/.' + b'a' * 16 + b'/x', None), (b'/mnt/mmc/.foo', None), (b'/mnt/mmc/./x', None), (b'/mnt/mmc/foo/x', None),
    (b'/mnt/mmc/.Foo/x', None), (b'/mnt/mmc/.a b/x', None), (b'', None), (b'/mnt/mmc/.', None),
])
def test_the_app_a_path_is_in(fw, path, found):
    World(fw)
    assert card_id(fw, path) == found


# takeover=1 (docs/boot.md#apps-that-take-over-the-device): the row leaves the app's id for S90play and ends demo.
TAKEOVER = b'name=Rockbox\nrow=library\ntakeover=1\nwifi=0\nstop=0\n'


def test_a_takeover_apps_row_leaves_its_id_and_ends_demo(fw):
    world = card(fw, rockbox=TAKEOVER)
    assert fw.fn('addon_libs', C.c_int)() == 1
    fw.fn('addon_lib_open', C.c_int, C.c_void_p, C.c_void_p)(0, None)
    assert world.files[host.tools_build.TAKEOVER_FLAG.encode()] == b'rockbox'
    assert fw.calls('save_memoryplay_info') and not fw.calls('fw_fork')  # the hand-over, not a game's start
    assert b'kill -9 $PPID' in world.of('system')[-1][0]


def test_a_takeover_app_gone_from_the_card_says_so_and_stays(fw):
    world = card(fw, rockbox=TAKEOVER)
    assert fw.fn('addon_libs', C.c_int)() == 1
    del world.files[b'/mnt/mmc/.rockbox/q2-rockbox']
    seen = toasts(fw)
    fw.fn('addon_lib_open', C.c_int, C.c_void_p, C.c_void_p)(0, None)
    assert seen == [b"It isn't on the card"] and host.tools_build.TAKEOVER_FLAG.encode() not in world.files
    assert not fw.calls('save_memoryplay_info')
