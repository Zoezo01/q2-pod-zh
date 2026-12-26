"""patch/addon.c, addon_library.c and library_scope.c: card apps' manifests, stream sessions, playlists, sleep
timers, card games, the page they draw over Q2SPOT/1, their QR codes, library requests, and the database.ignore
markers."""
import ctypes as C
import os
import random
import re
import struct

import pytest

import faults
import host
from conftest import O, SPOT_FAIL, SPOT_NOSOCK, SPOT_OK, Config, Deques, Dirent, Game, block, card_fread, claim, fake_lists, fnv1a, high_halves, key_event, libc, text
from fuzz import hostile
from test_coverflow import png  # an icon's header
from test_netupdate import JOB_INSTALL, JOB_REMOVE, SH_CANCELLED, SH_CARD, SH_NET, SH_OK, Sh, Store, needing  # test_netupdate.py keeps netupdate.c's App Store mirror
from test_headset import Hs  # each file keeps its own state's mirror
from test_tidal import Au, Queue, free_stubbed  # test_tidal.py keeps tidal.c's au mirror
from test_nav_loop import Input, stock_bytes, toasts  # noqa: F401 (stock_bytes is a fixture)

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
    scan(fw)
    fw.mock('fw_fork', lambda *_: fork)
    made = syscalls(fw, fail)
    assert fw.fn('addon_wake', C.c_int, C.c_char_p)(b'a') == 1
    return world, fw.calls(), made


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
    """In a real fork, where child_exit (_exit) doesn't return: past a noreturn call there is no path, and gcov would
    count one. The child's counts go with it."""
    child = os.fork()
    if not child:
        try:
            fw.mock('child_exit', lambda status, *_: os._exit(status))
            fw.mock('fw_execl', lambda *_: os._exit(99))  # the run, as root
            woken(fw, b'name=A\n', APP_UID, fork=0, fail=fails)
        finally:
            os._exit(98)  # no child_exit
    assert os.waitpid(child, 0)[1] == 126 << 8  # the next drop (97) and the exec (99) never came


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
    assert world.written[b'/tmp/q2-addon.caps.tmp'] == b'playlist progress pages library goto sleep game audio sections art window urls sort field more fav now fieldtext wake audio2 dim gameview eq screen volume wifi network bar switch playkept playing takeover player input needs bt seen secrets places wifiplay wifihold source nowplaying covers cjkcustom coverat options playernow typing\n'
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


LIST = b'/mnt/mmc/.app/q.m3u'
SONG = b'/mnt/mmc/Music/1.flac'


def m3u(fw, raw, world=None, entries=0):
    """m3u_songs over raw from entry `entries`: (sm.next, sm.want, sm.more)."""
    world = world or World(fw)
    world.files[LIST] = raw
    s = sm(fw)
    s.dir, s.next = LIST, entries
    fw.fn('addon__m3u_songs', C.c_void_p)()
    return s.next, s.want, s.more


def test_the_first_song_not_there_is_waited_for(fw):
    assert m3u(fw, b'#EXTM3U\n' + SONG + b'\n/mnt/mmc/Music/2.flac\n') == (0, SONG, 0)


def test_a_playlist_s_songs_go_in_a_list_made_as_stock_s_song_lists_are(fw):
    """m3u_songs makes its list as stock's own song lists are made (coverflow.c's _create_deque calls): libcstl's
    stSongInfo type, each list initialised (deque_init)."""
    deques, made, handles, inited = Deques(fw), [], [], []

    def create(name, *_):
        made.append(C.string_at(name))
        handles.append(deques.new())
        return handles[-1]
    fw.mock('fw__create_deque', create)
    fw.mock('fw_deque_init', lambda q, *_: inited.append(q & 0xffffffff) or 0)
    m3u(fw, SONG + b'\n')
    assert made == [b'stSongInfo'] and inited == handles


@pytest.mark.parametrize('raw,entry', [
    (b'\xef\xbb\xbf' + SONG, 0), (SONG + b'\r\n', 0), (b'\r\n\n#x\n' + SONG + b'\n', 0),
    (b'/tmp/off-card\n' + SONG, 1), (b'relative.flac\n' + SONG, 1), (b'/mnt/mmcx/a\n' + SONG, 1),
    (b'/mnt/mmc/../etc/passwd\n' + SONG, 1), (b'/mnt/mmc/a/..\n' + SONG, 1),
    (b'/mnt/mmc/' + b'a' * 512 + b'\n' + SONG, 1),     # too long to be a path here
])
def test_entries_passed_over_and_counted(fw, raw, entry):
    assert m3u(fw, raw) == (entry, SONG, 0)


def test_the_longest_path_is_still_waited_for(fw):
    long = b'/mnt/mmc/' + b'a' * 502
    assert m3u(fw, long + b'\n')[1] == long
    assert m3u(fw, long + b'a\n') == (1, b'', 0)


def test_counted_entries_are_not_looked_at_again(fw):
    assert m3u(fw, b'/mnt/mmc/one\n#note\n' + SONG, entries=1) == (1, SONG, 0)


def test_an_empty_list_ends(fw):
    assert m3u(fw, b'') == (0, b'', 0) and m3u(fw, b'#only comments\n') == (0, b'', 0)


def test_no_list_ends(fw):
    World(fw)
    sm(fw).dir = b'/mnt/mmc/none.m3u'
    fw.fn('addon__m3u_songs', C.c_void_p)()
    assert sm(fw).next == 0 and sm(fw).want == b''


class TestNoRoom(faults.NoRoom):
    """A playlist with no room for its text, and what its read leaves held: the firmware's calloc, realloc, strdup and
    free through faults.py's shim, failing the call the firmware makes today. m3u_songs reads the list into a buffer it
    frees; without one it has no lines."""
    def test_a_playlist_with_no_room_for_its_text_is_an_empty_one(self, fw):
        world = World(fw)
        failed = faults.failed(fw)
        faults.arm(fw, calloc_from=M3U_MAX // 2)  # the list's own buffer (M3U_MAX) and no other a read asks for
        assert m3u(fw, SONG + b'\n', world) == (0, b'', 0) and faults.failed(fw) == failed + 1
        faults.arm(fw)
        assert m3u(fw, SONG + b'\n', world) == (0, SONG, 0)

    def test_a_playlist_s_read_leaves_nothing_held(self, fw):
        world = World(fw)
        held = faults.held(fw)
        assert m3u(fw, SONG + b'\n', world) == (0, SONG, 0) and faults.held(fw) == held


def test_a_list_past_its_limit_drops_its_cut_last_line(fw):
    head = b'/tmp/x\n' * 100
    raw = head + b'#' * (M3U_MAX - len(head) - 1) + b'\n' + SONG + b'\n'
    assert m3u(fw, raw) == (100, b'', 0)


def test_a_list_past_its_limit_with_no_line_end_is_empty(fw):
    assert m3u(fw, b'/mnt/mmc/' + b'a' * M3U_MAX) == (0, b'', 0)


def test_a_list_of_exactly_the_limit_keeps_its_last_line(fw):
    tail = SONG
    assert m3u(fw, b'#' * (M3U_MAX - len(tail) - 1) + b'\n' + tail)[1] == SONG


def test_hostile_playlists(fw):
    world = World(fw)
    samples = [b'#EXTM3U\n\xef\xbb\xbf' + SONG + b'\r\n/tmp/x\n/mnt/mmc/../y\n#c\n']
    for raw in hostile(42, samples, 800, b'\n\r#/.\xef\xbb\xbf', 120, b'\n'):
        next_, want, _ = m3u(fw, raw, world)
        assert want == b'' or (want.startswith(b'/mnt/mmc/') and b'\n' not in want)
        world.lists.clear(), world.names.clear()


def test_m3u_wakes_for_a_batch_a_rewrite_or_the_song_it_wants(fw):
    world = World(fw, {LIST: b'x'}, now=500)
    world.mtime[LIST] = 100
    ready = fw.fn('addon__m3u_ready', C.c_int)
    s = sm(fw)
    s.dir, s.seen = LIST, 100
    assert ready() == 0
    s.more = 1
    assert ready() == 1
    s.more = 0
    s.want = SONG
    assert ready() == 0
    world.files[SONG] = b''
    assert ready() == 1
    s.want = b''
    world.mtime[LIST] = 101
    assert ready() == 1


class Songs:
    """Stock's song records (stSongInfo) with a name and a path both, as a folder's listing has them. On the Q2
    each is a 4-byte pointer; here P() reads 8, so REC_NAME's high half is REC_PATH's low half. A name below
    4 GB has a zero high half and a path at a multiple of 4 GB a zero low half: the names share a MAP_32BIT
    block, wherever the kernel finds room under 2 GB, each path has a page of its own in AddressSanitizer's high
    memory, at a high half of this file's (conftest.high_halves)."""
    PATHS = high_halves(0x100)

    def __init__(self):
        self.maps, self.records, self.keep, self.used = [], {}, [], 0
        self.names = libc.mmap(0, 0x10000, 3, 0x62, -1, 0)  # MAP_PRIVATE | MAP_ANONYMOUS | MAP_32BIT
        assert self.names and self.names < 1 << 32
        self.maps.append((self.names, 0x10000))

    def map(self, address, size):
        assert libc.mmap(address, size, 3, 0x100022, -1, 0) == address  # MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE
        self.maps.append((address, size))
        return address

    def free(self):
        munmap = libc.munmap
        munmap.argtypes = [C.c_void_p, C.c_size_t]
        for address, size in self.maps:
            munmap(address, size)

    def __call__(self, path):
        """The record of the song at path: the same one at each listing."""
        if path not in self.records:
            name = path.rsplit(b'/', 1)[-1]
            at, high = self.names + self.used, self.PATHS[len(self.records)]
            C.memmove(at, name + b'\0', len(name) + 1)
            self.used += len(name) + 1
            C.memmove(self.map(high << 32, 0x1000), path + b'\0', len(path) + 1)
            r = C.create_string_buffer(0x60)
            struct.pack_into('<Q', r, REC_NAME, at)
            struct.pack_into('<I', r, REC_PATH + 4, high)  # the path's high half; its low half is the name's, 0
            struct.pack_into('<i', r, REC_TYPE, 8)         # a song
            self.keep.append(r)
            self.records[path] = C.addressof(r)
            assert (string_at(self.records[path], REC_NAME), string_at(self.records[path], REC_PATH)) == (name, path)
        return self.records[path]


def string_at(record, offset):
    return C.string_at(C.c_uint64.from_address(record + offset).value)


@pytest.fixture
def songs():
    made = Songs()
    yield made
    made.free()


SESSION = b'/mnt/mmc/.foo/s1'
PLAYLIST = b'/mnt/mmc/.foo/queue.m3u'
M3U_BATCH = 32


def test_an_empty_queue_is_never_the_stream_session_s(fw):
    """stream_queue: a queue with no song is no session's."""
    deques = Deques(fw)
    s = fw.var('addon__sm', Sm)
    s.dir, s.m3u = b'/mnt/mmc/Stream', 0
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = deques.new()
    assert fw.fn('addon__stream_queue', C.c_void_p)() is None


class Stream:
    """Stream mode end to end: card apps whose .play names a folder (or playlist) they fill; stock's listing of a
    folder (toolsLoadDirectory); Now Playing loading into stock's queue what play_folder hands it, which
    playback_loads counts, as playback_groups does; and the UI loop's passes, addon_poll and then its timers."""
    def __init__(self, fw, mcl, songs, left=b'', **apps):
        self.fw, self.mcl, self.songs = fw, mcl, songs
        self.world = card(fw, **(apps or {'foo': b'name=Foo\n'}))
        if left:  # foo's .play, kept in /tmp from before demo started
            self.play(left)
        scan(fw)
        for i in range(ap(fw).n):  # each started, its loop running
            ap(fw).a[i].launched = 1
            self.world.files[ap(fw).a[i].pid] = b'1'
        self.deques = Deques(fw)
        self.queue, self.pool, self.cells = self.deques.new(), self.deques.new(), []
        fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = self.queue
        C.c_uint.from_address(O['MCL_POOL']).value = self.pool  # stock's shuffle pool, which an add grows
        fw.mock('fw__deque_push_back', self.push)
        self.loaded = fw.var('playback_loads', C.c_uint)
        self.listings, self.timers, self.loads, self.windows, self.ids = {}, {}, [], set(), 0
        fw.mock('toolsLoadDirectory', self.listing)
        fw.mock('timer_add', self.timer_add)
        fw.mock('timer_remove', lambda t, *_: self.timers.pop(t, None))
        fw.mock('navigator_to_with_context', self.navigate)
        fw.mock('navigator_window_is_exist', lambda name, *_: C.string_at(name) in self.windows)

    def push(self, q, value, *_):
        if q & 0xffffffff == self.pool:  # a deque of ints: deque_at gives an element's address
            self.cells.append(C.c_int(value))
            value = C.addressof(self.cells[-1])
        self.deques[q].append(value)

    def listing(self, path, *_):
        rows = [self.songs(p) for p in self.listings.get(C.string_at(path), [])]
        self.deques[self.fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value][:] = rows
        return len(rows)

    def timer_add(self, fn, *_):
        self.ids += 1
        self.timers[self.ids] = fn
        return self.ids

    def navigate(self, name, ctx, *_):
        if C.string_at(name) == b'playing_page':  # Now Playing copies the queue it is handed, at once
            self.deques[self.queue][:] = self.deques[C.c_void_p.from_address(ctx).value]
            self.mcl.pos = C.c_int.from_address(ctx + 8).value
            self.loaded.value += 1
            self.loads.append((C.c_int.from_address(ctx + 12).value, self.fw.var('press_natural', C.c_int).value))

    def land(self, *paths):
        """Songs downloaded: on the card, in their folder's listing, its mtime moved on."""
        for path in paths:
            folder, name = path.rsplit(b'/', 1)
            self.world.files[path] = b''
            self.world.dirs.setdefault(folder, []).append(name)
            self.listings.setdefault(folder, []).append(path)
            self.world.mtime[folder] = self.world.mtime.get(folder, 1) + 1

    def play(self, raw, app=b'foo'):
        self.world.files[b'/tmp/q2-%s.play' % app] = raw

    def poll(self):
        self.world.ms += 500
        self.fw.fn('addon_poll', None)()

    def fire(self):
        due, self.timers = self.timers, {}
        for fn in due.values():
            C.CFUNCTYPE(C.c_int, C.c_void_p)(fn)(None)

    def step(self):
        """A UI loop pass: the poll, then the timers it set."""
        self.poll()
        self.fire()

    def queued(self):
        return [string_at(r, REC_PATH) for r in self.deques[self.queue]]

    def playing(self, app=b'foo'):
        return self.world.files.get(b'/tmp/q2-%s.playing' % app)


def started(fw, mcl, songs, first=SESSION + b'/01 - One [1].flac'):
    """A folder session playing its first song."""
    s = Stream(fw, mcl, songs)
    s.land(first)
    s.play(b'1 ' + SESSION + b'\n')
    s.step()
    s.step()
    assert s.queued() == [first]
    return s


def test_a_stream_session_plays_its_folder_as_it_fills(fw, mcl, songs):
    s = Stream(fw, mcl, songs)
    s.world.dirs[SESSION] = []
    s.play(b'1 ' + SESSION + b'\n')
    s.step()
    assert s.loads == [] and s.queued() == []  # its folder empty: it waits
    first = SESSION + b'/01 - One [1].flac'
    s.land(first)
    s.step()
    # played from its first song, Now Playing opening as for a press, but no press stamped (nobody pressed)
    assert s.loads == [(LIBRARY, 1)] and s.queued() == [first] and fw.var('press_natural', C.c_int).value == 0
    s.step()
    assert s.playing() == first + b'\n' and (b'/tmp/q2-stream.tmp', b'/tmp/q2-foo.playing') in s.world.of('rename')
    later = [SESSION + b'/02 - Two [2].flac', SESSION + b'/03 - Three [3].flac']
    s.land(*reversed(later))  # downloaded in any order: they play in their names'
    s.step()
    assert s.queued() == [first, *later] and len(s.loads) == 1  # joined its end, as Add to Queue adds them
    renames = len(s.world.of('rename'))
    s.step()
    assert len(s.world.of('rename')) == renames  # the same song playing: .playing left as it is
    mcl.pos = 1
    s.step()
    assert s.playing() == later[0] + b'\n'
    last = SESSION + b'/04 - Four [4].flac'
    s.land(last)  # a later download: after the rest, once
    s.step()
    assert s.queued() == [first, *later, last]
    renames = len(s.world.of('rename'))
    mcl.pos = 4  # past the queue's last row: nothing more to tell
    s.step()
    assert len(s.world.of('rename')) == renames and s.playing() == later[0] + b'\n' and s.queued() == [first, *later, last]


def test_downloads_in_progress_and_hidden_files_list_nothing(fw, mcl, songs):
    s = started(fw, mcl, songs)
    listed = len(fw.calls('toolsLoadDirectory'))
    for name in (b'02 - Two [2].flac.part', b'02 - Two [2].tmp', b'.nomedia'):
        s.world.dirs[SESSION].append(name)
        s.world.mtime[SESSION] += 1
        s.step()
    assert len(fw.calls('toolsLoadDirectory')) == listed and len(s.queued()) == 1


def test_a_song_landing_after_the_app_deleted_every_one_queued_still_joins(fw, mcl, songs):
    """The app deletes the songs long played (it fetches only a few ahead of .playing): with every song queued so far
    gone from the folder, the next to land is still named after the last one queued, and joins the queue's end."""
    s = started(fw, mcl, songs)
    first, later = SESSION + b'/01 - One [1].flac', SESSION + b'/02 - Two [2].flac'
    del s.world.files[first]
    s.world.dirs[SESSION].remove(b'01 - One [1].flac')
    s.listings[SESSION].remove(first)
    s.land(later)
    s.step()
    assert s.queued() == [first, later]


PLAY_READ = 192 - 2  # stream_poll's raw[192] less state_read's leading newline and NUL: .play's bytes read


@pytest.mark.parametrize('raw', [
    b'1 /tmp/s1\n', b'1 /mnt/mmc/Music\n', b'1 /mnt/mmc/.foo/../Music\n', b'1 /mnt/mmcx/.foo\n', b'1' + SESSION + b'\n',
    b'1 /tmp/queue.m3u\n', b'1 /mnt/mmcx/queue.m3u\n',  # a playlist off the card, and one beside it
    b'1 /mnt/mmc/.foo/' + b'a' * 160 + b'\n',  # longer than the session's folder can hold
    b'1 /mnt/mmc/.foo/' + b'b' * 180 + b'\n',  # longer than its read of .play, and than the folder
    # the read ends exactly where the session's folder name does: whole in sm.dir, but .play names s12
    b'1' * (PLAY_READ - 1 - len(SESSION)) + b' ' + SESSION + b'2\n',
])
def test_a_play_file_naming_no_hidden_card_folder_plays_nothing(fw, mcl, songs, raw):
    s = Stream(fw, mcl, songs)
    named = raw.partition(b' ')[2].rstrip(b'\n') or SESSION
    read = raw[:PLAY_READ].partition(b' ')[2].rstrip(b'\n')  # what the read of .play holds of it
    if named.endswith(b'.m3u'):
        s.world.files[named] = SESSION + b'/01.flac\n'
        s.land(SESSION + b'/01.flac')
    else:
        s.land(*{p + b'/01.flac' for p in (named[:159], read, named) if p})  # nor what a cut path names
    s.play(raw)
    s.step()
    s.step()
    assert s.loads == [] and s.queued() == [] and not fw.calls('toolsLoadDirectory')


def test_a_play_file_one_byte_short_of_its_read_is_whole_and_plays(fw, mcl, songs):
    s = Stream(fw, mcl, songs)
    raw = b'1' * (PLAY_READ - 3 - len(SESSION)) + b' ' + SESSION + b'\n'
    assert len(raw) == PLAY_READ - 1
    s.land(SESSION + b'/01.flac')
    s.play(raw)
    s.step()
    assert s.loads == [(LIBRARY, 1)] and s.queued() == [SESSION + b'/01.flac']


def test_a_folder_named_by_159_bytes_plays(fw, mcl, songs):
    """The session's folder holds 159 bytes and its NUL: a folder named that long plays."""
    s = Stream(fw, mcl, songs)
    folder = b'/mnt/mmc/.foo/' + b'd' * 145
    assert len(folder) == 159
    s.land(folder + b'/01.flac')
    s.play(b'1 ' + folder + b'\n')
    s.step()
    s.step()
    assert s.loads == [(LIBRARY, 1)]


def test_a_session_is_left_once_something_else_plays(fw, mcl, songs):
    s = started(fw, mcl, songs)
    first = s.queued()[0]
    s.step()
    other = SESSION + b'2/x.flac'  # a folder whose name only starts with the session's
    s.deques[s.queue][:] = [songs(other)]
    s.step()
    s.land(SESSION + b'/02.flac')
    s.step()
    assert s.queued() == [other] and s.playing() == first + b'\n'


def test_a_library_scan_puts_the_first_song_off_until_its_window_closes(fw, mcl, songs):
    s = Stream(fw, mcl, songs)
    s.land(SESSION + b'/01.flac')
    s.play(b'1 ' + SESSION + b'\n')
    s.windows.add(b'updatemusic_dialog')  # a scan, whose thread fills the deque a folder's listing does
    s.step()
    s.step()
    assert s.loads == [] and not fw.calls('toolsLoadDirectory') and not fw.calls('timer_add')
    assert not [a for _, a in fw.calls('fw_opendir') if C.string_at(a[0]) == SESSION]  # not even looked at
    s.windows.clear()
    s.step()
    assert len(s.loads) == 1


@pytest.mark.parametrize('window', [b'updatemusic_page', b'updatemusic_dialog'])
def test_a_scan_starting_before_the_first_song_plays_puts_it_off(fw, mcl, songs, window):
    s = Stream(fw, mcl, songs)
    s.land(SESSION + b'/01.flac')
    s.play(b'1 ' + SESSION + b'\n')
    s.poll()  # its song seen: a timer to play it
    s.windows.add(window)
    s.fire()
    assert s.loads == [] and not fw.calls('toolsLoadDirectory')
    s.step()
    assert s.loads == []
    s.windows.clear()
    s.step()
    assert len(s.loads) == 1


def test_a_scan_s_thread_running_with_no_window_up_puts_the_first_song_off_too(fw, mcl, songs):
    """scanning() is stock's scan thread as well as its windows: a scan with no window up yet puts the session off."""
    s = Stream(fw, mcl, songs)
    s.land(SESSION + b'/01.flac')
    s.play(b'1 ' + SESSION + b'\n')
    claim(O['SCAN_THREAD'])
    claim(O['SCAN_DONE'])
    saved = C.string_at(O['SCAN_THREAD'], 4), C.string_at(O['SCAN_DONE'], 4)
    C.c_int.from_address(O['SCAN_THREAD']).value, C.c_int.from_address(O['SCAN_DONE']).value = 1, 0
    try:
        s.step()
        s.step()
        assert s.loads == [] and not fw.calls('toolsLoadDirectory') and not fw.calls('timer_add')
    finally:
        C.memmove(O['SCAN_THREAD'], saved[0], 4)
        C.memmove(O['SCAN_DONE'], saved[1], 4)
    s.step()
    assert len(s.loads) == 1


@pytest.mark.parametrize('kind', ['folder', 'playlist'])
def test_songs_landing_during_a_scan_join_after_it(fw, mcl, songs, kind):
    """No folder is listed while the scan's window is up, for a folder session or a playlist's."""
    if kind == 'folder':
        s, later = started(fw, mcl, songs), SESSION + b'/02.flac'
    else:
        s, later = playlist(fw, mcl, songs, A, B), B
        s.land(A)
        s.play(b'1 ' + PLAYLIST + b'\n')
        s.step()
        s.step()
    listed = len(fw.calls('toolsLoadDirectory'))
    s.windows.add(b'updatemusic_dialog')
    s.land(later)
    s.step()
    assert len(s.queued()) == 1 and len(fw.calls('toolsLoadDirectory')) == listed
    s.windows.clear()
    s.step()
    assert s.queued()[1:] == [later]


@pytest.mark.parametrize('kind', ['folder', 'playlist'])
def test_every_list_a_session_makes_is_destroyed(fw, mcl, songs, kind):
    """Stock's queue copies what it is handed: a folder's listing and the songs to play or add are destroyed in the
    pass that made them, the start's too."""
    s = playlist(fw, mcl, songs, A, B) if kind == 'playlist' else Stream(fw, mcl, songs)
    first, second = (A, B) if kind == 'playlist' else (SESSION + b'/01.flac', SESSION + b'/02.flac')
    s.land(first)
    s.play(b'1 ' + (PLAYLIST if kind == 'playlist' else SESSION) + b'\n')
    lists = len(s.deques.lists)
    s.step()
    s.step()
    assert s.queued() == [first] and len(s.deques.lists) == lists
    s.land(second)
    s.step()
    s.step()
    assert s.queued() == [first, second] and len(s.deques.lists) == lists


def test_every_folder_a_session_lists_is_closed(fw, mcl, songs):
    s = started(fw, mcl, songs)
    s.land(SESSION + b'/02 - Two [2].flac')
    s.step()
    assert len(fw.calls('fw_closedir')) == len(s.world.lists) > 0


def test_a_session_waiting_on_an_empty_folder_lists_and_arms_nothing(fw, mcl, songs):
    """With nothing new in its folder a waiting session sets no timer and lists nothing: it looks again next pass."""
    s = Stream(fw, mcl, songs)
    s.world.dirs[SESSION] = []
    s.play(b'1 ' + SESSION + b'\n')
    for _ in range(3):
        s.step()
    assert not fw.calls('toolsLoadDirectory') and not fw.calls('timer_add')


def test_another_apps_play_file_left_in_tmp_never_takes_the_queue_back(fw, mcl, songs):
    s = Stream(fw, mcl, songs, foo=b'name=Foo\n', bar=b'name=Bar\n')
    one, two = b'/mnt/mmc/.foo/s/01.flac', b'/mnt/mmc/.bar/s/01.flac'
    s.land(one, two)
    s.play(b'1 /mnt/mmc/.foo/s\n', b'foo')
    s.step()
    s.play(b'1 /mnt/mmc/.bar/s\n', b'bar')
    s.step()
    assert s.queued() == [two] and len(s.loads) == 2
    s.land(b'/mnt/mmc/.foo/s/02.flac', b'/mnt/mmc/.bar/s/02.flac')
    s.step()
    s.step()
    assert s.queued() == [two, b'/mnt/mmc/.bar/s/02.flac'] and len(s.loads) == 2
    assert s.playing(b'bar') == two + b'\n' and s.playing(b'foo') == one + b'\n'  # each told its own session's song alone
    s.play(b'2 /mnt/mmc/.foo/s\n', b'foo')  # a new session of its own does
    s.step()
    assert s.queued() == [one, b'/mnt/mmc/.foo/s/02.flac'] and len(s.loads) == 3


def test_a_play_file_left_from_before_q2_pod_started_is_not_played_again(fw, mcl, songs):
    s = Stream(fw, mcl, songs, left=b'1 ' + SESSION + b'\n')  # a crash, or back from Rockbox, /tmp kept
    s.land(SESSION + b'/01.flac')
    s.step()
    s.step()
    assert s.loads == [] and s.queued() == [] and not fw.calls('toolsLoadDirectory')
    scan(fw)  # a rescan (the card mounted, USB storage, the App Store) doesn't make it new
    s.step()
    assert s.loads == [] and s.playing() is None
    s.play(b'2 ' + SESSION + b'\n')  # the app's next session plays
    s.step()
    assert s.loads == [(LIBRARY, 1)] and s.queued() == [SESSION + b'/01.flac']


def test_a_play_file_an_app_leaves_when_it_stops_keeps_its_queue_followed(fw, mcl, songs):
    s = started(fw, mcl, songs)
    app = ap(fw).a[0]
    app.launched = 0  # it stopped, its .play left in place
    del s.world.files[app.pid]
    s.land(SESSION + b'/02.flac')
    s.step()
    scan(fw)
    app.launched = 1  # started again
    s.world.files[app.pid] = b'1'
    s.step()
    s.step()
    assert len(s.loads) == 1 and s.queued() == [SESSION + b'/01 - One [1].flac', SESSION + b'/02.flac']
    mcl.pos = 1
    s.step()
    assert s.playing() == SESSION + b'/02.flac\n'


def test_a_play_file_gone_and_written_again_is_the_same_session(fw, mcl, songs):
    """A session is its .play's text: the file removed and written back the same starts nothing again, and the
    session's songs go on landing in its queue."""
    s = started(fw, mcl, songs)
    first = SESSION + b'/01 - One [1].flac'
    del s.world.files[b'/tmp/q2-foo.play']
    s.step()
    s.play(b'1 ' + SESSION + b'\n')
    s.step()
    s.step()
    assert len(s.loads) == 1 and s.queued() == [first]
    s.land(SESSION + b'/02.flac')
    s.step()
    assert s.queued() == [first, SESSION + b'/02.flac'] and len(s.loads) == 1


def test_a_play_file_whose_bytes_hash_to_zero_is_a_new_session(fw, mcl, songs):
    """A slot keeps its app's .play hashed and ORed with 1, so that 0 is only "none seen": a .play whose bytes, with
    state_read's leading newline, hash to 0 starts a session as any other does."""
    s = Stream(fw, mcl, songs)
    first = SESSION + b'/01 - One [1].flac'
    s.land(first)
    play = b'304131978487 ' + SESSION + b'\n'
    assert fnv1a(b'\n' + play) == 0
    s.play(play)
    s.step()
    assert s.queued() == [first]


def test_a_new_seq_for_the_same_folder_starts_again_and_tells_its_song(fw, mcl, songs):
    """A new seq is a new session, its .playing told again from nothing, though the folder and song are the same."""
    s = started(fw, mcl, songs)
    first = SESSION + b'/01 - One [1].flac'
    s.step()
    assert s.playing() == first + b'\n'
    del s.world.files[b'/tmp/q2-foo.playing']  # the app took it
    s.play(b'2 ' + SESSION + b'\n')
    s.step()
    s.step()
    assert len(s.loads) == 2 and s.playing() == first + b'\n'


def test_a_folder_session_s_first_song_plays_after_a_load_of_the_user_s(fw, mcl, songs):
    """Only a playlist session ends at a queue the user plays before its first song: a folder session's plays."""
    s = Stream(fw, mcl, songs)
    s.world.dirs[SESSION] = []
    s.play(b'1 ' + SESSION + b'\n')
    s.step()
    s.loaded.value += 1  # the user played an album meanwhile
    s.land(SESSION + b'/01.flac')
    s.step()
    assert s.loads == [(LIBRARY, 1)]


def playlist(fw, mcl, songs, *entries):
    s = Stream(fw, mcl, songs)
    s.world.files[PLAYLIST] = b'#EXTM3U\n' + b''.join(e + b'\n' for e in entries)
    return s


A, B, C3 = b'/mnt/mmc/.foo/A/1.flac', b'/mnt/mmc/.foo/B/2.flac', b'/mnt/mmc/.foo/A/3.flac'


def test_a_playlist_session_queues_its_songs_in_its_order_as_they_land(fw, mcl, songs):
    s = playlist(fw, mcl, songs, A, B, C3)
    s.loaded.value = 5  # queues the user played before the app asked: the session counts from its own asking
    s.land(A)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    assert s.queued() == [A] and s.loads == [(LIBRARY, 1)]  # what is there, up to the first song that isn't
    s.step()
    assert s.queued() == [A] and s.playing() == A + b'\n'
    s.land(C3, B)
    s.step()
    assert s.queued() == [A, B, C3] and len(s.loads) == 1  # its order, not the folders'


def test_a_playlist_anywhere_on_the_card_plays_whatever_its_extensions_case(fw, mcl, songs):
    s = Stream(fw, mcl, songs)
    listed = b'/mnt/mmc/Playlists/Mix.M3U'  # not in an app's hidden folder: a playlist may be any card file
    s.world.files[listed] = A + b'\n'
    s.land(A)
    s.play(b'1 ' + listed + b'\n')
    s.step()
    assert s.loads == [(LIBRARY, 1)] and s.queued() == [A]


def test_a_playlist_rewritten_past_its_entries_so_far_adds_the_new_ones(fw, mcl, songs):
    s = playlist(fw, mcl, songs, A)
    s.land(A, B)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    s.world.files[PLAYLIST] += B + b'\n'
    s.world.mtime[PLAYLIST] = 2
    s.step()
    assert s.queued() == [A, B]


def test_a_second_playlist_session_starts_at_its_own_first_entry(fw, mcl, songs):
    s = playlist(fw, mcl, songs, A, B)
    s.land(A, B, C3)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    assert s.queued() == [A, B]
    other = b'/mnt/mmc/.foo/other.m3u'
    s.world.files[other] = C3 + b'\n' + A + b'\n'
    s.play(b'2 ' + other + b'\n')
    s.step()
    s.step()
    assert s.queued() == [C3, A]  # none of the first one's count of entries passed over
    assert s.playing() == C3 + b'\n'


def test_a_playing_playlist_waiting_for_its_next_song_is_not_read_again(fw, mcl, songs):
    """m3u_ready: a playlist already played from is read again only for a batch, a rewrite or the song it waits for."""
    s = playlist(fw, mcl, songs, A, B, C3)
    s.land(A, B)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    s.step()
    assert s.queued() == [A, B]
    opened = list(s.world.names.values()).count(PLAYLIST)
    for _ in range(3):
        s.step()
    assert list(s.world.names.values()).count(PLAYLIST) == opened


def test_a_session_whose_queue_lost_its_first_song_is_left(fw, mcl, songs):
    """A playlist session follows the queue it made while that queue's first song is its own: with it removed in
    place (no load), the session is left and adds nothing more."""
    s = playlist(fw, mcl, songs, A, B, C3)
    s.land(A, B)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    s.step()
    mcl.pos = 1
    s.step()
    s.deques[s.queue][:] = [songs(B)]  # A removed in place: no load
    mcl.pos = 0
    s.step()
    s.land(C3)
    s.step()
    assert s.queued() == [B]


@pytest.mark.parametrize('size, plays', [(511, 1), (512, 0)])
def test_the_longest_path_a_playlist_can_name_is_told_whole(fw, mcl, songs, size, plays):
    """An entry of 512 bytes or more is passed over as too long to be a path here; one of 511 plays, and is told whole."""
    folder = b'/mnt/mmc/.foo/' + b'd' * 200 + b'/' + b'e' * 200
    first = folder + b'/' + b'a' * (size - len(folder) - 6) + b'.flac'
    s = playlist(fw, mcl, songs, first)
    s.land(first)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    s.step()
    assert len(first) == size and s.queued() == [first] * plays and s.playing() == (first + b'\n' if plays else None)


@pytest.mark.parametrize('size, told', [(Sm.playing.size - 1, True), (Sm.playing.size, False)])  # the longest that fits, and a byte more
def test_a_song_in_a_session_s_queue_is_told_only_when_its_path_fits(fw, mcl, songs, size, told):
    """A song the user added from Library may have a longer path than a session's own: long names of three bytes a
    letter. One that fits sm.playing is told whole; a longer one is no use to the app cut, so it is not told and the
    file keeps the song before."""
    s = started(fw, mcl, songs)
    first = s.queued()[0]
    folder = b'/mnt/mmc/Music/' + 'あ'.encode() * 60 + b'/' + 'い'.encode() * 60
    added = folder + b'/' + 'う'.encode() * 40 + b'a' * (size - len(folder) - 126) + b'.flac'
    s.deques[s.queue].append(songs(added))
    mcl.pos = 1
    s.step()
    assert len(added) == size and s.playing() == (added if told else first) + b'\n'


def test_a_long_playlist_lists_a_batch_of_folders_a_pass(fw, mcl, songs):
    paths = [b'/mnt/mmc/.foo/%02d/x.flac' % i for i in range(M3U_BATCH + 8)]
    s = playlist(fw, mcl, songs, *paths)
    s.land(*paths)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    assert s.queued() == paths[:M3U_BATCH] and len(fw.calls('toolsLoadDirectory')) == M3U_BATCH
    s.step()
    assert s.queued() == paths and len(s.loads) == 1


def test_a_playlist_lists_a_folder_once_for_its_entries_in_a_row_and_lets_each_listing_go(fw, mcl, songs):
    """m3u_songs lists each song's folder unless the song before it was in the same one, and destroys a listing as it
    moves to the next folder's."""
    s = playlist(fw, mcl, songs, A, C3, B)  # A's folder twice in a row, then B's
    s.land(A, C3, B)
    lists = len(s.deques.lists)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    s.step()
    assert s.queued() == [A, C3, B] and len(fw.calls('toolsLoadDirectory')) == 2 and len(s.deques.lists) == lists


def test_a_playlist_entry_stock_lists_no_song_of_is_passed_over(fw, mcl, songs):
    notes = b'/mnt/mmc/.foo/C/notes.txt'
    s = playlist(fw, mcl, songs, A, notes, B)
    s.land(A, B)
    s.world.files[notes] = b''  # on the card, no song in its folder's listing
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    assert s.queued() == [A, B]


def test_a_song_missing_from_the_listing_an_earlier_entry_took_is_listed_again(fw, mcl, songs):
    s = playlist(fw, mcl, songs, A, C3)
    s.land(A)
    s.world.files[C3] = b''  # there by its access(), not yet in the listing taken for A
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    assert s.queued() == [A]
    s.listings[b'/mnt/mmc/.foo/A'].append(C3)
    s.step()
    assert s.queued() == [A, C3]


@pytest.mark.parametrize('timer', [0, 1])
def test_a_queue_the_user_plays_before_a_playlists_first_song_ends_its_session(fw, mcl, songs, timer):
    s = playlist(fw, mcl, songs, A)
    s.play(b'1 ' + PLAYLIST + b'\n')
    if timer:  # its first song there, its timer set, and the user's play before it fires
        s.land(A)
        s.poll()
        s.loaded.value += 1
        s.fire()
    else:
        s.step()
        s.loaded.value += 1
        s.step()
        s.land(A)
    s.step()
    s.step()
    assert s.loads == [] and sm(fw).state == S_DONE


def test_the_users_own_play_of_the_same_song_ends_a_playlist_session(fw, mcl, songs):
    s = playlist(fw, mcl, songs, A, B)
    s.land(A)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    s.loaded.value += 1  # the same album played from Library: its queue starts with the same song
    s.land(B)
    s.step()
    assert s.queued() == [A] and sm(fw).state == S_DONE


def test_the_user_s_play_ends_a_waiting_playlist_session_at_the_next_pass(fw, mcl, songs):
    """Not only at the start its first song would ask for: the session ends on the user's play without waiting for
    its first song, and stops looking for it."""
    s = playlist(fw, mcl, songs, A)
    looked, access = [], s.world.access
    fw.mock('fw_access', lambda p, *a: looked.append(C.string_at(p)) or access(p, *a))
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()  # its first song not there yet: it waits, looking for it
    assert A in looked
    s.loaded.value += 1
    s.poll()
    del looked[:]
    s.poll()
    assert sm(fw).state == S_DONE and A not in looked


def test_a_playlist_pass_with_nothing_new_leaves_the_queue_and_its_gapless_preload_alone(fw, mcl, songs):
    """The app names its next song before it has it: nothing to add is no insert, so the track stock has open for
    a gapless change stays open."""
    s = playlist(fw, mcl, songs, A)
    s.land(A)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    s.step()
    mcl.preload, mcl.fd = 1, 7  # a track stock has open for a gapless change
    s.world.files[PLAYLIST] += C3 + b'\n'
    s.world.mtime[PLAYLIST] = 2
    s.step()
    assert s.queued() == [A] and mcl.preload == 1


def sl(fw):
    return fw.var('addon__sl', Sl)


class Sleep:
    def __init__(self, fw, now=1000000):
        self.world = World(fw, now=now)
        self.fw = fw
        fw.mock('mclGetPlayStatus', lambda *_: 2)
        for i, name in enumerate((b'foo', b'bar')):
            ap(fw).a[i].id = name
        ap(fw).n = 2
        self.boot = 5000

        def clock(which, ts, *_):
            assert which == 7
            t = C.cast(ts, C.POINTER(C.c_long))
            t[0], t[1] = self.boot, 0
        fw.mock('fw_clock_gettime', clock)

    def read(self, raw, slot=0):
        name = b'/tmp/q2-%s.sleep' % ap(self.fw).a[slot].id
        if raw is None:
            self.world.files.pop(name, None)
        else:
            self.world.files[name] = raw
        self.fw.fn('addon__sleep_read', None, C.POINTER(App))(C.pointer(ap(self.fw).a[slot]))

    def paused(self):
        return len(self.fw.calls('player_play_pause'))


@pytest.mark.parametrize('end', [b'\n', b'\r\n'], ids=['LF', 'CRLF'])
def test_a_timer_runs_on_the_boot_clock(fw, end):
    s = Sleep(fw)
    s.read(b'until %d' % (s.world.now + 600) + end)
    assert sl(fw).at == s.boot + 600 and sl(fw).owner == 1 and s.paused() == 0


def test_the_furthest_timer_allowed_and_one_past_it(fw):
    s = Sleep(fw)
    week = 7 * 24 * 3600
    s.read(b'until %d' % (s.world.now + week))
    assert sl(fw).at == s.boot + week
    s.read(b'until %d' % (s.world.now + week + 1))
    assert sl(fw).at == 0 and sl(fw).owner == 0 and (b'/tmp/q2-foo.sleep',) in s.world.of('unlink')


@pytest.mark.parametrize('raw', [b'until ', b'until x', b'until 12x', b'until 1 2', b'until 123456789012', b'whatever', b'untilx 5',
                                 b'xxxxx 1000600', b'until 18446744073710552216'])
@pytest.mark.parametrize('now', [1000000, 30])
def test_a_request_this_app_cant_mean_is_dropped(fw, raw, now):
    """With the clock at 1000000, 1000600 is ten minutes on, a time until would take: behind another word of its
    length it is none. The last is that time and 2^64: twenty digits, past the eleven a time may have, so it is no
    time, not that time wrapped. With the clock unset, thirty seconds past 1970, a time of 0 would be half a minute
    late, which still pauses: "until" with no time is none there too."""
    s = Sleep(fw, now=now)
    s.read(raw)
    assert sl(fw).at == 0 and sl(fw).owner == 0 and s.paused() == 0
    assert s.world.of('unlink') == [(b'/tmp/q2-foo.sleep',)]


@pytest.mark.parametrize('digits, taken', [(11, 1), (12, 0)])
def test_a_time_s_leading_zeros_count_among_its_eleven_digits(fw, digits, taken):
    """Ten minutes on, padded with zeros: eleven digits are still a time, twelve are more than a time may have, though
    their value is the same."""
    s = Sleep(fw)
    s.read(b'until %0*d' % (digits, s.world.now + 600))
    assert sl(fw).at == (s.boot + 600) * taken and sl(fw).owner == taken


@pytest.mark.parametrize('ago, paused', [(59, 1), (60, 0)], ids=['just_past_pauses_at_once', 'stale_is_let_go'])
def test_a_time_a_minute_back_pauses_only_just_past(fw, ago, paused):
    s = Sleep(fw)
    s.read(b'until %d' % (s.world.now - ago))
    assert s.paused() == paused and sl(fw).owner == 0
    check(fw)  # the pass after: done with, not paused again
    assert s.paused() == paused


def test_the_same_file_read_again_changes_nothing(fw):
    s = Sleep(fw)
    s.read(b'until %d' % (s.world.now + 600))
    s.boot += 300
    s.read(b'until %d' % (s.world.now + 600))
    assert sl(fw).at == 5600


def test_a_request_whose_bytes_hash_to_zero_is_new_each_time(fw):
    """A slot keeps its last read as the request's hash ORed with 1, 0 for no file: a request whose bytes, with
    state_read's leading newline, hash to 0 is taken, and again once its timer has ended."""
    when = 986582905
    raw = b'until 0%d\r\n' % when  # ten minutes on, with a leading zero and a CRLF
    assert fnv1a(b'\n' + raw) == 0
    s = Sleep(fw, now=when - 600)
    s.read(raw)
    assert sl(fw).at == s.boot + 600
    s.boot += 600
    s.world.now += 600
    check(fw)
    assert s.paused() == 1 and sl(fw).owner == 0
    s.read(raw)  # written again, its time come: it pauses at once
    assert s.paused() == 2


def test_removing_the_file_cancels_it(fw):
    s = Sleep(fw)
    s.read(b'until %d' % (s.world.now + 600))
    s.read(None)
    assert sl(fw).at == 0 and sl(fw).owner == 0 and s.world.of('unlink') == []


@pytest.mark.parametrize('slot, removed', [(1, [(b'/tmp/q2-foo.sleep',)]), (0, [])], ids=['another app', 'the same app'])
def test_a_new_timer_replaces_the_old_another_apps_file_removed(fw, slot, removed):
    """One timer, the latest asked. The same app asking again moves it and keeps the file it has just written."""
    s = Sleep(fw)
    s.read(b'until %d' % (s.world.now + 600))
    s.read(b'until %d' % (s.world.now + 900), slot=slot)
    assert sl(fw).owner == slot + 1 and sl(fw).at == s.boot + 900 and s.world.of('unlink') == removed


def test_a_timer_changed_to_the_track_s_end_forgets_its_time(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl, total=2000)
    s.read(b'until %d' % (s.world.now + 600))
    s.read(b'end')
    s.boot += 601
    t.at(900)
    assert s.paused() == 0
    t.ends()
    assert s.paused() == 1


def test_a_timer_set_for_the_track_s_end_counts_no_track_that_ended_before(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl)
    t.ends()
    t.ends()
    s.read(b'end')
    t.at(50)
    t.at(5, pos=9)  # another track picked
    assert s.paused() == 0 and sl(fw).end == 1
    t.ends()
    assert s.paused() == 1


@pytest.mark.parametrize('raw, shift', [(b'until %dx', 1), (b'until %d 2', 1), (b'until %d\r', 1), (b'until %d:', 10)])
def test_a_time_still_to_come_with_anything_after_it_is_dropped(fw, raw, shift):
    """The shift-1 rows (x, space) are ten minutes ahead, so only the trailing character can drop them. The shift-10
    ':' row is a time long past that pins the digit bound: ':' read as a digit would land 10 s ahead and be taken."""
    s = Sleep(fw)  # shift: the time asked is (now + 600) // shift; 10 makes the ':' row's number a tenth of that
    s.read(raw % ((s.world.now + 600) // shift))
    assert sl(fw).at == 0 and sl(fw).owner == 0 and s.paused() == 0
    assert s.world.of('unlink') == [(b'/tmp/q2-foo.sleep',)]


def test_an_app_removing_a_file_that_isnt_the_timer_leaves_it(fw):
    s = Sleep(fw)
    s.read(b'until %d' % (s.world.now + 600), slot=1)
    s.read(None, slot=0)
    assert sl(fw).owner == 2


def test_hostile_sleep_files(fw):
    s = Sleep(fw)
    for raw in hostile(43, [b'until 1000600\n', b'until 99999999999'], 800, b' 0159\n', 120, b'\n'):
        if raw.startswith(b'end'):  # reads the stock queue's position, at its address on the Q2
            continue
        s.read(raw)
        assert sl(fw).at == 0 or sl(fw).at <= s.boot + 7 * 24 * 3600


def check(fw):
    fw.fn('addon__sleep_check', None)()


def test_a_timer_due_pauses_and_ends(fw):
    s = Sleep(fw)
    s.read(b'until %d' % (s.world.now + 600))
    s.boot += 599
    check(fw)
    assert s.paused() == 0 and sl(fw).owner == 1
    s.boot += 1
    check(fw)
    assert s.paused() == 1 and sl(fw).at == 0 and s.world.of('unlink') == [(b'/tmp/q2-foo.sleep',)]


def test_a_timer_slept_through_is_let_go(fw):
    s = Sleep(fw)
    s.read(b'until %d' % (s.world.now + 600))
    s.boot += 660
    check(fw)
    assert s.paused() == 0 and sl(fw).at == 0 and sl(fw).owner == 0


class Track:
    """The local player's track, as sleep's "end" sees it: its place in stock's queue (MCL_POS), its elapsed and
    length (player_playtime_and_length), and auto_nexts, the tracks that ended by themselves (playback.c)."""
    def __init__(self, fw, mcl, total=200):
        self.fw, self.mcl, self.sec, self.total = fw, mcl, 0, total
        mcl.pos = 3
        fw.mock('player_playtime_and_length', self.times)

    def times(self, sec, total, *_):
        C.c_int.from_address(sec).value, C.c_int.from_address(total).value = self.sec, self.total

    def at(self, sec, pos=None):
        """A UI pass with the track at sec, at queue place pos (another track) if given."""
        self.sec = sec
        if pos is not None:
            self.mcl.pos = pos
        check(self.fw)

    def ends(self):
        self.fw.var('auto_nexts', C.c_uint).value += 1
        self.at(0, self.mcl.pos + 1)


def test_end_pauses_once_the_track_ends_by_itself(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end\n')
    assert sl(fw).end == 1 and sl(fw).owner == 1
    t.at(150)
    t.at(190)
    assert s.paused() == 0
    t.ends()
    assert s.paused() == 1 and sl(fw).end == 0 and s.world.of('unlink') == [(b'/tmp/q2-foo.sleep',)]


@pytest.mark.parametrize('last,paused', [(198, 1), (197, 0)])
def test_end_takes_the_next_track_from_its_last_two_seconds_as_its_end(fw, mcl, last, paused):
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end')
    t.at(last)
    t.at(last)  # a further pass in the same track, in its last seconds or not: nothing yet
    assert s.paused() == 0
    t.at(0, pos=4)  # not counted as ended by itself: picked, or the next one's start seen first
    assert s.paused() == paused and sl(fw).end == 1 - paused


def test_end_waits_for_the_end_of_a_track_picked_instead(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end')
    t.at(50)
    t.at(5, pos=7)
    t.at(120)
    assert s.paused() == 0 and sl(fw).pos == 7
    t.ends()
    assert s.paused() == 1


def test_end_waits_again_after_a_seek_back(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end')
    t.at(150)
    t.at(10)
    t.at(11)
    assert s.paused() == 0 and sl(fw).end == 1
    t.at(190)
    t.ends()
    assert s.paused() == 1 and sl(fw).end == 0


def test_end_pauses_a_track_starting_over_under_repeat_one(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end')
    t.at(199)
    t.at(0)
    assert s.paused() == 1


def test_end_asked_and_another_track_picked_before_any_pass_waits_for_that_one(fw, mcl):
    """The track playing when "end" was asked was never seen at any place: a pick straight after is no end of it."""
    s, t = Sleep(fw), Track(fw, mcl, total=0)
    s.read(b'end')
    t.at(0, pos=4)
    assert s.paused() == 0 and sl(fw).end == 1 and sl(fw).pos == 4


@pytest.mark.parametrize('seen', [30, 0])  # the track seen well in, or only at its very start
def test_end_with_no_length_known_takes_any_move_on(fw, mcl, seen):
    s, t = Sleep(fw), Track(fw, mcl, total=0)
    s.read(b'end')
    t.at(seen)
    t.at(0, pos=4)
    assert s.paused() == 1


def test_between_tracks_end_decides_nothing(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end')
    t.at(199)
    t.at(-1, pos=4)
    assert s.paused() == 0 and sl(fw).pos == 3
    t.at(0)
    assert s.paused() == 1


def stopped(fw, *passes):
    """A pass at each (time_now_ms, play status)."""
    s = Sleep(fw)
    status = [2]
    s.read(b'end')
    fw.mock('mclGetPlayStatus', lambda *_: status[0])
    for ms, status[0] in passes:
        s.world.ms = ms
        check(fw)
    return s


def test_the_same_request_written_again_after_its_timer_ended_starts_a_new_one(fw, mcl):
    """Done, the timer's file is removed and its read forgotten: the app's next "end", in the same words, is new."""
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end\n')
    t.at(150)
    t.ends()
    assert s.paused() == 1 and sl(fw).end == 0
    s.read(b'end\n')
    assert sl(fw).end == 1 and sl(fw).owner == 1


def test_a_cancelled_timer_leaves_no_end_to_wait_for(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end\n')
    s.read(None)  # the app cancels it
    t.at(150)
    t.ends()
    assert s.paused() == 0 and sl(fw).end == 0


def test_playback_stopped_three_seconds_lets_end_go(fw, mcl):
    Track(fw, mcl)
    s = stopped(fw, (1001, 1), (4000, 1))
    assert sl(fw).end == 1
    s.world.ms = 4001
    check(fw)
    assert sl(fw).end == 0 and s.paused() == 0 and s.world.of('unlink') == [(b'/tmp/q2-foo.sleep',)]


def test_a_moment_stopped_between_tracks_keeps_end(fw, mcl):
    Track(fw, mcl)
    stopped(fw, (1001, 1), (3001, 2), (3501, 1), (6000, 1))
    assert sl(fw).end == 1


def test_a_new_end_does_not_inherit_the_stopped_time_of_one_let_go(fw, mcl):
    """An "end" let go after three seconds stopped leaves the time it was first seen stopped; one asked later, while
    something plays, starts its own count at its first stopped pass. It guards a status flip within one pass."""
    Track(fw, mcl)
    s = stopped(fw, (1001, 1), (4001, 1))
    assert sl(fw).end == 0
    status = [2]
    fw.mock('mclGetPlayStatus', lambda *_: status[0])
    s.read(b'end\n')
    assert sl(fw).end == 1
    status[0], s.world.ms = 1, 9000  # a moment between tracks, long after the first one's stop
    check(fw)
    assert sl(fw).end == 1


def test_another_player_lets_end_go(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end')
    t.at(100)
    playing_source(fw)
    t.at(199)
    t.ends()
    assert sl(fw).end == 0 and s.paused() == 0


def test_another_player_taking_over_as_the_track_ends_is_let_go_unpaused(fw, mcl):
    """The "end" timer waits on the local player's track: with a source app playing by the pass that sees the queue move
    on from the track's last seconds, the timer is let go and the source plays on."""
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end')
    t.at(199)
    src = playing_source(fw)
    t.at(0, pos=4)
    assert sl(fw).end == 0 and s.paused() == 0 and src.playing == 1 and (b'/tmp/q2-foo.sleep',) in s.world.of('unlink')
    assert not fw.calls('fw_sendto')  # nothing told to the source


@pytest.mark.parametrize('status,app,end', [(1, 0, 0), (2, 1, 0), (2, 0, 1), (3, 0, 1)])
def test_end_needs_the_local_player_playing_or_paused(fw, mcl, status, app, end):
    s = Sleep(fw)
    Track(fw, mcl)
    fw.mock('mclGetPlayStatus', lambda *_: status)
    if app:
        playing_source(fw)
    s.read(b'end')
    assert sl(fw).end == end and sl(fw).owner == end and len(s.world.of('unlink')) == 1 - end


def test_a_restart_waits_for_the_loop_to_go(fw):
    world = World(fw, {b'/tmp/q2-foo': b'1234'})
    a = ap(fw).a[0]
    a.pid, a.run, a.id, a.restart, a.restart_at = b'/tmp/q2-foo', b'run', b'foo', 1, 100000
    poll = fw.fn('addon__poll_one', None, C.POINTER(App))
    world.ms = 101000  # restart_at far from 0: the wait is a difference of the two
    poll(C.pointer(a))
    assert a.restart == 1 and a.launched == 0
    del world.files[b'/tmp/q2-foo']
    world.ms = 102000
    poll(C.pointer(a))
    assert a.restart == 0 and a.launched == 1 and world.of('system') == [(b'run',)]


def test_a_restart_gives_up_on_the_old_loop(fw):
    world = World(fw, {b'/tmp/q2-foo': b'1234'})
    a = ap(fw).a[0]
    a.pid, a.run, a.restart, a.restart_at = b'/tmp/q2-foo', b'run', 1, 1000
    world.ms = 21001
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(a))
    assert a.launched == 1


@pytest.mark.parametrize('why', ['restart', 'relaunch'], ids=['restart', 'usb'])
def test_an_app_waiting_to_start_again_has_no_status_file_read(fw, why):
    """Its status file, left in /tmp by the run being stopped, still says hold=1: none of it is read, so it keeps
    neither Standby nor power-off away."""
    world, a = running(fw, b'hold=1\n')
    a.launched = 0
    if why == 'restart':  # Retry's, its old loop still going
        a.restart, a.restart_at = 1, world.ms
    else:  # USB storage, its page still up
        a.relaunch = 1
        del world.files[b'/tmp/q2-foo']
        fw.mock('navigator_window_is_exist', lambda name, *_: C.string_at(name) == b'usbmode_page')
    addon_poll(fw, world)
    assert a.hold == 0 and not fw.calls('reset_poweroptions_timer') and b'/tmp/q2-foo.state' not in world.names.values()
    assert (a.restart, a.relaunch, a.launched) == (why == 'restart', why == 'relaunch', 0) and world.of('system') == []


@pytest.mark.parametrize('usb_page, on_the_card', [(1, 1), (0, 0)], ids=['the USB page still up', 'the card not back yet'])
def test_an_app_stopped_for_usb_starts_when_the_card_is_back(fw, usb_page, on_the_card):
    """Each alone holds it: the USB storage page up with the binary there, or the page gone with the binary not back
    yet. Another page up all the while holds nothing."""
    binary = b'/mnt/mmc/.foo/q2-foo'
    world = World(fw, {binary: b''} if on_the_card else {})
    a = ap(fw).a[0]
    a.bin, a.run, a.relaunch = binary, b'run', 1
    up = {b'updatemusic_page'} | ({b'usbmode_page'} if usb_page else set())
    fw.mock('navigator_window_is_exist', lambda name, *_: C.string_at(name) in up)
    poll = fw.fn('addon__poll_one', None, C.POINTER(App))
    world.ms = 2000
    poll(C.pointer(a))
    assert a.relaunch == 1 and a.launched == 0 and world.of('system') == []
    up.discard(b'usbmode_page')
    world.files[binary], world.ms = b'', 3000
    poll(C.pointer(a))
    assert a.relaunch == 0 and a.launched == 1 and world.of('system') == [(b'run',)]


def test_an_app_with_its_loop_file_runs_however_long_ago_it_started(fw):
    world, a = running(fw, b'hold=1\n')
    world.ms += 60000
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(a))
    assert (a.launched, a.hold) == (1, 1)


def test_a_running_app_s_eq_request_is_answered_in_its_poll(fw):
    world, a = running(fw)
    world.files[b'/tmp/q2-foo.eq'] = b's1\nget\n'
    addon_poll(fw, world)
    assert world.written[b'/tmp/q2-eq.tmp'].startswith(b's1 ok\nmode off\n')  # test_peq_page.py has the rest


def test_polls_are_paced(fw):
    world = World(fw)
    a = ap(fw).a[0]
    a.restart, a.polled, a.run = 1, 1000, b'run'
    world.ms = 1499
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(a))
    assert a.launched == 0 and a.polled == 1000


def test_a_stopped_app_is_left_alone(fw):
    world = World(fw)
    world.ms = 5000
    a = ap(fw).a[0]
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(a))
    assert a.polled == 0


def running(fw, state=None):
    """App foo started by its row and running, its status file state."""
    world = card(fw, foo=b'name=Foo\n')
    scan(fw)
    a = ap(fw).a[0]
    a.launched, a.launch_at = 1, world.ms
    world.files[b'/tmp/q2-foo'] = b'1234'
    if state is not None:
        world.files[b'/tmp/q2-foo.state'] = state
    return world, a


def addon_poll(fw, world, ms=500):
    world.ms += ms
    fw.fn('addon_poll', None)()


def test_an_app_asking_to_hold_keeps_standby_and_power_off_away(fw):
    world, a = running(fw, b'addr=192.168.1.2:8080\nhold=1\n')
    addon_poll(fw, world)
    assert a.hold == 1 and [c[1][:3] for c in fw.calls('reset_poweroptions_timer')] == [(1, 1, 0)]  # not the screen's
    world.files[b'/tmp/q2-foo.state'] = b'hold=0\n'
    addon_poll(fw, world)
    assert a.hold == 0 and len(fw.calls('reset_poweroptions_timer')) == 1


def test_an_app_asking_to_hold_wifi_keeps_smart_wifi_on_until_dropped_or_stopped(fw):
    """A launched app that writes wifi_hold=1 keeps Smart Wi-Fi on until it drops the line, stops,
    or says wifi=0; an app the user stopped earlier and opened again still holds."""
    world, a = running(fw, b'wifi_hold=1\n')
    a.wifi = 1
    wifi_hold = fw.fn('addon_wifi_hold', C.c_int)
    addon_poll(fw, world)
    assert a.wifi_hold == 1 and wifi_hold() == 1
    a.nowifi = 1  # wifi=0 apps never hold Wi-Fi even if .state says wifi_hold=1
    assert wifi_hold() == 0
    a.nowifi = 0
    a.wifi_off = 1  # stopped by the user earlier and opened again: the ask still holds
    assert wifi_hold() == 1
    world.files[b'/tmp/q2-foo.state'] = b'wifi_hold=0\n'
    addon_poll(fw, world)
    assert a.wifi_hold == 0 and wifi_hold() == 0
    world.files[b'/tmp/q2-foo.state'] = b'wifi_hold=1\n'
    addon_poll(fw, world)
    assert a.wifi_hold == 1 and wifi_hold() == 1
    del world.files[b'/tmp/q2-foo']  # loop exits: pid file gone past ADDON_START_MS
    addon_poll(fw, world, ms=11000)
    assert a.launched == 0 and a.wifi_hold == 0 and wifi_hold() == 0


def test_addon_stop_and_forget_clear_wifi_hold(fw):
    """Stopping or forgetting an app ends its ask to hold Smart Wi-Fi."""
    world, a = running(fw, b'wifi_hold=1\n')
    a.wifi = 1
    wifi_hold = fw.fn('addon_wifi_hold', C.c_int)
    addon_poll(fw, world)
    assert a.wifi_hold == 1 and wifi_hold() == 1
    fw.fn('addon_stop', None)()
    assert a.launched == 0 and a.wifi_hold == 0 and wifi_hold() == 0
    a.launched = a.wifi_hold = 1
    fw.fn('addon_forget', None, C.c_char_p)(b'.foo')
    assert a.launched == 0 and a.wifi_hold == 0 and wifi_hold() == 0


@pytest.mark.parametrize('job, result, kept', [(JOB_INSTALL, SH_NET, 1), (JOB_INSTALL, SH_CANCELLED, 1), (JOB_INSTALL, SH_OK, 0), (JOB_REMOVE, SH_OK, 0), (JOB_REMOVE, SH_CARD, 1)])
def test_the_app_store_forgets_a_running_app_only_once_its_job_replaced_it(fw, job, result, kept):
    # an update that fails or is cancelled leaves the app running: still tracked, its hold still honoured
    world, a = running(fw, b'hold=1\n')
    shelf(fw, b'me/foo')
    fw.mock('fw_pthread_create', lambda *_: 0)  # the worker not run: its end set below
    fw.mock('timer_add', lambda *_: 1)
    fw.fn('netupdate__sh_start', None, C.c_int, C.c_int)(job, 0)
    addon_poll(fw, world)
    assert a.launched == 1 and a.hold == 1  # the app runs on until the job stops it
    a.relaunch = 1  # a remove cut off by USB storage: to start again once the card is back
    sh = fw.var('netupdate__sh', Sh)
    sh.running, sh.result = 0, result
    assert fw.fn('netupdate__sh_wait', C.c_int, C.c_void_p)(None) == 0
    assert (a.launched, a.hold, a.relaunch) == (kept, kept, kept)
    a.relaunch = 0
    holds = len(fw.calls('reset_poweroptions_timer'))
    addon_poll(fw, world)
    assert len(fw.calls('reset_poweroptions_timer')) == holds + kept


def test_an_app_that_stopped_by_itself_is_let_go_once_its_start_is_over(fw):
    world, a = running(fw, b'hold=1\n')
    del world.files[b'/tmp/q2-foo']  # its loop gone, or not there yet
    addon_poll(fw, world, 10000)
    assert a.launched == 1
    addon_poll(fw, world)
    assert a.launched == 0 and a.hold == 0
    addon_poll(fw, world)
    assert a.polled == world.ms - 500  # let go: no more polls


def test_an_apps_sleep_timer_pauses_through_the_poll(fw):
    world, a = running(fw)
    fw.mock('mclGetPlayStatus', lambda *_: 2)  # playing
    world.files[b'/tmp/q2-foo.sleep'] = b'until %d\n' % (world.now + 60)
    addon_poll(fw, world)
    world.now += 59
    addon_poll(fw, world)
    assert not fw.calls('player_play_pause')
    world.now += 1
    addon_poll(fw, world)
    assert len(fw.calls('player_play_pause')) == 1 and b'/tmp/q2-foo.sleep' not in world.files


def test_an_apps_places_go_in_the_resume_ring_through_the_poll(fw):
    """Each line of /tmp/q2-foo.places puts its place in the resume ring (resume.c ringnav_place) as if the song had
    played there, newest first; one under RESUME_EDGE_S forgets the song's; then the file goes. A CRLF line is taken.
    Passed over: more than 7 digits, none, anything else before the tab, no tab, a path off the card or with a "..",
    and a last line with no newline after it."""
    world, a = running(fw)
    ring = b'/mnt/data/ringnav-resume'
    key = lambda name: fnv1a(b'/mnt/mmc/Podcasts/' + name) * 16777619 & 0xffffffff  # fnv over FNV_SEED
    world.files[ring] = struct.pack('<Ii', key(b'old.mp3'), 500).ljust(8 * O['RESUME_SLOTS'], b'\0')
    world.files[b'/tmp/q2-foo.places'] = (
        b'600\t/mnt/mmc/Podcasts/a.mp3\n1200\t/mnt/mmc/Podcasts/b.mp3\r\n0\t/mnt/mmc/Podcasts/old.mp3\n'
        b'9999999\t/mnt/mmc/Podcasts/long.mp3\n12345678\t/mnt/mmc/Podcasts/c.mp3\n\t/mnt/mmc/Podcasts/d.mp3\n'
        b'6x0\t/mnt/mmc/Podcasts/e.mp3\n 600\t/mnt/mmc/Podcasts/e.mp3\n600 /mnt/mmc/Podcasts/e.mp3\n'
        b'600\t/tmp/f.mp3\n600\t/mnt/mmc/../etc/g.mp3\n700\t/mnt/mmc/Podcasts/cut.mp3')
    addon_poll(fw, world)
    assert [p for p in struct.iter_unpack('<Ii', world.files[ring]) if p[0]] == \
        [(key(b'long.mp3'), 9999999), (key(b'b.mp3'), 1200), (key(b'a.mp3'), 600)]
    assert world.log.count(('rename', ring + b'.tmp', ring)) == 1
    assert b'/tmp/q2-foo.places' not in world.files


def test_places_apply_in_order_and_a_final_no_op_still_saves_the_earlier_changes(fw):
    world, _ = running(fw)
    ring, places = b'/mnt/data/ringnav-resume', b'/tmp/q2-foo.places'
    world.files[ring] = bytes(8 * O['RESUME_SLOTS'])
    world.files[places] = (b'100\t/mnt/mmc/a.mp3\n200\t/mnt/mmc/b.mp3\n300\t/mnt/mmc/a.mp3\n'
                           b'400\t/mnt/mmc/a.mp3\n0\t/mnt/mmc/b.mp3\n400\t/mnt/mmc/a.mp3\n')
    addon_poll(fw, world)
    key = fnv1a(b'/mnt/mmc/a.mp3') * 16777619 & 0xffffffff
    assert [p for p in struct.iter_unpack('<Ii', world.files[ring]) if p[0]] == [(key, 400)]
    assert world.log.count(('rename', ring + b'.tmp', ring)) == 1
    world.files[places] = b'400\t/mnt/mmc/a.mp3\n0\t/mnt/mmc/b.mp3\n'
    addon_poll(fw, world)
    assert places not in world.files and world.log.count(('rename', ring + b'.tmp', ring)) == 1


def test_places_the_app_writes_during_the_save_wait_for_the_next_poll(fw):
    """The save is a flash write long: a second file the app renames in meanwhile isn't the one that was read."""
    world, _ = running(fw)
    ring, places = b'/mnt/data/ringnav-resume', b'/tmp/q2-foo.places'
    key = lambda name: fnv1a(b'/mnt/mmc/' + name) * 16777619 & 0xffffffff  # fnv over FNV_SEED
    later = [b'200\t/mnt/mmc/b.mp3\n']
    world.files[ring] = bytes(8 * O['RESUME_SLOTS'])

    def saving(name):
        if name == ring + b'.tmp' and later:
            world.files[places] = later.pop()
        return False

    world.fail_write = saving
    world.files[places] = b'100\t/mnt/mmc/a.mp3\n'
    addon_poll(fw, world)
    assert not later and world.files[places] == b'200\t/mnt/mmc/b.mp3\n'
    addon_poll(fw, world)
    kept = lambda: [p for p in struct.iter_unpack('<Ii', world.files[ring]) if p[0]]
    assert kept() == [(key(b'b.mp3'), 200), (key(b'a.mp3'), 100)]
    assert not [f for f in world.files if f.startswith(places)]
    # demo ended in a save, so the file it had taken is still there: read first, the newer one after it
    world.files |= {places + b'.read': b'300\t/mnt/mmc/a.mp3\n', places: b'400\t/mnt/mmc/a.mp3\n'}
    addon_poll(fw, world)
    assert kept()[0] == (key(b'a.mp3'), 300) and world.files[places] == b'400\t/mnt/mmc/a.mp3\n'
    addon_poll(fw, world)
    assert kept()[0] == (key(b'a.mp3'), 400) and not [f for f in world.files if f.startswith(places)]


def test_importing_places_after_two_failed_reads_leaves_the_resume_ring_alone(fw):
    world, _ = running(fw)
    ring = b'/mnt/data/ringnav-resume'
    world.files[ring] = old = struct.pack('<Ii', 123, 456)
    fw.mock('fw_ferror', lambda f, *_: world.names[f] == ring)
    world.files[b'/tmp/q2-foo.places'] = b'100\t/mnt/mmc/a.mp3\n200\t/mnt/mmc/b.mp3\n'
    addon_poll(fw, world)
    assert world.files[ring] == old and ring + b'.tmp' not in world.written


@pytest.mark.parametrize('end', ['ringnav_clean_end', 'ringnav_standby'])
def test_a_failed_places_save_keeps_the_batch_and_retries_before_power_off_or_standby(fw, end):
    world, _ = running(fw)
    ring, places = b'/mnt/data/ringnav-resume', b'/tmp/q2-foo.places'
    world.files[ring] = old = bytes(8 * O['RESUME_SLOTS'])
    world.files[places] = b'100\t/mnt/mmc/a.mp3\n200\t/mnt/mmc/b.mp3\n'
    attempts = []

    def fail(path):
        if path != ring + b'.tmp':
            return False
        attempts.append(path)
        return True

    world.fail_write = fail
    addon_poll(fw, world)
    assert attempts == [ring + b'.tmp'] and world.files[ring] == old and places not in world.files
    spot = fw.fn('spot_at', C.c_int, C.c_uint)
    assert [spot(fnv1a(b'/mnt/mmc/' + name) * 16777619 & 0xffffffff) for name in (b'a.mp3', b'b.mp3')] == [100, 200]
    world.fail_write = lambda name: False
    finish = fw.fn(end, C.c_int if end == 'ringnav_standby' else None)
    finish()
    assert [sec for key, sec in struct.iter_unpack('<Ii', world.files[ring]) if key] == [200, 100]
    finish()
    assert world.log.count(('rename', ring + b'.tmp', ring)) == 1


def test_each_opening_of_an_apps_page_is_noted_for_it(fw):
    """page_opened: each opening of an app's page writes /tmp/q2-foo.open anew, the time it opened on a line, so the
    app tells an opening from a later level's request."""
    p = Page(fw)
    assert p.world.files[b'/tmp/q2-foo.open'] == b'1000\n'
    fw.fn('addon__closed', C.c_int, C.c_void_p, C.c_void_p)(p.pg.page, None)
    p.world.ms = 61000
    fw.fn('addon_open', C.c_int, C.c_void_p, C.c_void_p)(0, None)
    assert p.world.files[b'/tmp/q2-foo.open'] == b'61000\n'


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


KEY_DOWN, KEY_UP, KEY_LONG = O['EVT_KEY_DOWN'], O['EVT_KEY_UP'], O['EVT_KEY_LONG']
RETURN, CENTRE = O['KEY_RETURN'], 218
SNAKE_SOCK = b'/tmp/q2-snake.input.sock'


class CardGame:
    """Card games as Library's Games runs them: fork, exec and waitpid stubbed, what reaches a game's input
    socket caught, toasts read, and the UI loop's addon_poll."""
    PID = 4242

    def __init__(self, fw, world=None, **games):
        self.fw = fw
        self.world = world or card(fw, **(games or {'snake': b'name=Snake\ngame=1\n'}))  # world: a Page's, for its screen rows
        self.sent, self.toasts, self.switched, self.status, self.exited = [], [], [], 0, False  # switched: game_with_view's
        fw.mock('fw_fork', lambda *_: self.PID)
        fw.mock('fw_socket', lambda *_: 9)
        fw.mock('fw_sendto', lambda sock, buf, n, flags, to, *_: self.sent.append((C.string_at(to + 2), C.string_at(buf, n))))
        fw.mock('fw_waitpid', self.waitpid)
        fw.mock('navigator_to_with_context', lambda path, info, *_: self.toasts.append(C.string_at(info + 8)))
        fw.fn('addon_games', C.c_int)()

    def waitpid(self, pid, status, options, *_):
        assert pid == self.PID and options == 1  # WNOHANG: the UI loop never waits for it
        if not self.exited:
            return 0
        C.c_int.from_address(status).value = self.status
        return pid

    def start(self, k=0):
        return self.fw.fn('addon_game_start', C.c_int, C.c_int)(k)

    def on(self):
        return self.fw.var('addon__gm', Game).pid

    def event(self, type, a, b=0):
        e = block(self.fw, size=0x40)
        C.c_int.from_address(e).value = type
        C.c_int.from_address(e + 0x18).value, C.c_int.from_address(e + 0x1c).value = a, b  # EVENT_KEY is EVENT_X
        return self.fw.fn('addon_game_input', C.c_int, C.c_void_p)(e)

    def key(self, type, code):
        return self.event(type, code)

    def touch(self, type, x, y):
        """A touch at the portrait panel's x, y."""
        return self.event(type, x, y)

    def poll(self, ms=16):
        addon_poll(self.fw, self.world, ms)

    def feed(self, path, body, ms=16):
        """path written as the game writes it, then a poll ms on."""
        self.world.files[path] = body
        self.poll(ms)

    def finish(self):
        """The game's process gone, then a poll."""
        self.exited = True
        self.poll()

    def kills(self):
        return self.world.of('chapter_kill')


SWITCH = b'name=Switch\ngame=1\naudio=2\n'
SOUND = b'/tmp/q2-switch.audio'
VIEW = b'/tmp/q2-switch.view'
QUIT = b'/tmp/q2-switch.quit'


def game_with_view(fw):
    g = CardGame(fw, switch=SWITCH + b'gameview=1\n')
    current = [1]
    names = [C.create_string_buffer(n) for n in (b'games_page', b'playing_page', b'home_page', b'playermore_page')]  # 4: a page over Now Playing
    fw.mock('window_manager_get_top_window', lambda *_: current[0])
    fw.mock('widget_get_prop_str', lambda w, key, default, *_: C.addressof(names[w - 1]) if C.string_at(key) == b'name' else default)
    fw.mock('navigator_window_is_exist', lambda name, *_: C.string_at(name) == b'playing_page' and current[0] in (2, 4))
    fw.var('g_backlight_status', C.c_ubyte).value = 1

    def switch(name, context, *_):  # each switch asked for is kept: its page and context
        g.switched.append((C.string_at(name), list((C.c_int * 4).from_address(context)) if context else None))
        current[0] = 2
        return 0
    fw.mock('navigator_switch_to_with_context', switch)
    fw.mock('navigator_back', lambda *_: current.__setitem__(0, 1) or 0)
    return g, current


def ringnav_key(fw, kind, code):
    event = block(fw, size=0x40)
    C.c_int.from_address(event).value = kind
    C.c_int.from_address(event + 0x18).value = code
    fw.fn('ringnav_input', C.c_int, C.c_void_p, C.c_void_p)(0, event)


@pytest.mark.parametrize('how', ['return', 'over', 'home', 'cancel', 'crash'])
def test_game_can_give_now_playing_the_screen_and_keys(fw, how):
    g, current = game_with_view(fw)
    g.world.files[VIEW] = b'open'
    g.world.files[QUIT] = b'off'
    assert g.start() == 1 and VIEW not in g.world.files and QUIT not in g.world.files
    playback = [171, 222, 223]
    for key in playback:
        assert g.key(KEY_DOWN, key) == 1 and g.key(KEY_UP, key) == 1
    assert [m for _, m in g.sent] == [f'k {edge} {key}'.encode() for key in playback for edge in ('d', 'u')]
    game_front = fw.fn('addon_game_front', C.c_int)
    assert game_front() == 1
    g.world.files[VIEW] = b'now\n'  # a line end allowed
    chowned = owned(fw)
    g.poll(500)
    assert g.world.files[VIEW] == b'open' and current[0] == 2
    assert chowned() == [VIEW]  # the game's to remove (sticky /tmp)
    assert g.on() == g.PID and game_front() == 0
    assert fw.var('wheel_raw', C.c_int).value == 0
    travel = fw.var('wheel_travel', C.c_int)
    travel.value = 7
    g.poll()
    assert travel.value == 7  # Now Playing's lyrics and Cover Flow take it
    assert fw.calls('reset_poweroptions_timer')[-1][1][:3] == (1, 0, 0)  # the screen and Auto power-off on their timers
    for key in playback:
        assert g.key(KEY_DOWN, key) == 0 and g.key(KEY_UP, key) == 0
    assert len(g.sent) == 6
    if how == 'return':  # Now Playing's own Return: stock's, and the page closes
        assert g.key(KEY_DOWN, RETURN) == 0 and g.key(KEY_UP, RETURN) == 0 and len(g.sent) == 6
        current[0] = 1
        fw.var('g_backlight_status', C.c_ubyte).value = 0
        g.poll()
        assert game_front() == 0  # dark: the first lit pass hands it back
        fw.var('g_backlight_status', C.c_ubyte).value = 1
        g.poll()
    elif how == 'over':  # a page over Now Playing keeps it, then its Back
        current[0] = 4
        g.poll()
        assert game_front() == 0 and g.world.files[VIEW] == b'open'
        current[0] = 1
        g.poll()
    elif how == 'home':  # Hold Return: Home from a page over Now Playing closes it and the games page
        assert g.key(KEY_DOWN, RETURN) == 0  # held as it closes
        current[0] = 3
        g.poll()
        assert g.key(KEY_DOWN, RETURN) == 0 and g.key(KEY_UP, RETURN) == 0 and len(g.sent) == 6  # stock's to its release
        assert g.key(KEY_DOWN, RETURN) == 1 and g.sent[-1][1] == b'k d 170'
        g.key(KEY_UP, RETURN)
    elif how == 'cancel':
        del g.world.files[VIEW]
        fw.var('g_backlight_status', C.c_ubyte).value = 0
        g.poll(500)
        assert game_front() == 0  # dark: in front, nothing would light it
        fw.var('g_backlight_status', C.c_ubyte).value = 1
        g.poll(500)
    else:
        g.finish()
    assert current[0] == (3 if how == 'home' else 1) and VIEW not in g.world.files
    assert game_front() == (how != 'crash') and fw.var('wheel_raw', C.c_int).value == (how != 'crash')
    if how != 'crash':
        fw.var('wheel_raw', C.c_int).value = 0  # lyric_poll's hand-back as Now Playing went
        g.poll()
        assert fw.var('wheel_raw', C.c_int).value == 1


def test_game_view_waits_for_the_game_to_give_back_the_audio(fw):
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.world.files[SOUND] = b'game'
    g.feed(VIEW, b'now', 500)
    assert current[0] == 1 and g.world.files[VIEW] == b'now'
    g.feed(SOUND, b'music', 500)
    assert current[0] == 2 and g.world.files[VIEW] == b'open' and SOUND not in g.world.files


@pytest.mark.parametrize('code', [CENTRE, RETURN])
def test_a_key_held_into_now_playings_open_is_no_pages(fw, code):
    g, current = game_with_view(fw)
    assert g.start() == 1
    assert g.key(KEY_DOWN, code) == 1
    g.feed(VIEW, b'now', 500)
    assert current[0] == 2
    sent = len(g.sent)
    assert g.key(KEY_DOWN, code) == 1 and g.key(KEY_UP, code) == 1 and len(g.sent) == sent
    assert g.key(KEY_DOWN, code) == 0  # the next press is Now Playing's


def now_playing_opened(g, current):
    """A gameview game's .view asks for Now Playing: it opens over the game."""
    g.feed(VIEW, b'now', 500)
    assert current[0] == 2


def game_given_back(g, current):
    """Now Playing closed: the game in front again, a UI pass on."""
    current[0] = 1
    g.poll()


def test_a_key_held_into_now_playing_stays_eaten_when_the_game_ends_there(fw):
    """A key held into Now Playing's open is eaten to its release, the game's end on the way changing nothing: the
    page under the game never gets half a press."""
    g, current = game_with_view(fw)
    assert g.start() == 1 and g.key(KEY_DOWN, CENTRE) == 1
    now_playing_opened(g, current)
    g.finish()
    assert g.key(KEY_UP, CENTRE) == 1  # the held key's release: eaten
    assert g.key(KEY_DOWN, RETURN) == 0 and g.key(KEY_UP, RETURN) == 0  # Return is stock's again


def test_a_chord_held_into_now_playing_ends_no_game(fw):
    """Return and Centre held end a gameview game in front; held into Now Playing's open they are Now Playing's to
    their release, whatever time passes."""
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.world.ms += 1
    g.key(KEY_DOWN, RETURN)
    g.key(KEY_DOWN, CENTRE)
    now_playing_opened(g, current)
    g.poll(1000)
    assert g.kills() == []


def test_after_an_eaten_release_the_chord_still_ends_the_game(fw):
    """A release eaten under Now Playing frees its button: back in front, the chord held ends the game."""
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.world.ms = 1001  # odd, as held() starts it
    g.key(KEY_DOWN, RETURN)
    now_playing_opened(g, current)
    assert g.key(KEY_UP, RETURN) == 1  # eaten
    game_given_back(g, current)
    g.world.ms += 200
    g.key(KEY_DOWN, RETURN)
    g.key(KEY_DOWN, CENTRE)
    g.poll(1200)
    assert g.kills() == [(4242, 15)]


def test_play_pressed_with_the_chord_that_ended_the_game_still_down_is_only_the_game_s(fw):
    """Play is no part of the chord: pressed with both still down it is only the game's key, and Return let go (eaten)
    and pressed again is the game's."""
    g, _ = game_with_view(fw)
    assert g.start() == 1
    g.world.ms = 1001  # odd, as held() starts it
    g.key(KEY_DOWN, RETURN)
    g.key(KEY_DOWN, CENTRE)
    g.poll(1200)
    assert g.kills() == [(4242, 15)]
    assert g.key(KEY_DOWN, O['KEY_PLAY']) == 1 and g.key(KEY_UP, O['KEY_PLAY']) == 1
    assert (b'/tmp/q2-switch.input.sock', b'k d %d' % O['KEY_PLAY']) in g.sent
    assert g.key(KEY_UP, RETURN) == 1  # eaten, to its release
    g.poll(1200)
    n = len(g.sent)
    assert g.key(KEY_DOWN, RETURN) == 1 and g.sent[n:] == [(b'/tmp/q2-switch.input.sock', b'k d %d' % RETURN)]


def test_a_touch_and_a_key_on_now_playing_are_each_their_own(fw):
    """A touch carries its x where a key's code sits: one on Now Playing (stock's) is no Centre press of stock's, so a
    Centre press once the game is back in front is the game's; and a key pressed on Now Playing is no touch, so a touch
    back in front is the game's too."""
    g, current = game_with_view(fw)
    assert g.start() == 1
    now_playing_opened(g, current)
    sent = list(g.sent)
    assert g.touch(0xff, 218, 100) == 0 and g.touch(0x103, 218, 100) == 0 and g.sent == sent  # 218: Centre's code
    game_given_back(g, current)
    assert g.key(KEY_DOWN, CENTRE) == 1 and g.sent[-1] == (b'/tmp/q2-switch.input.sock', b'k d 218')
    g.key(KEY_UP, CENTRE)
    now_playing_opened(g, current)
    g.key(KEY_DOWN, CENTRE)
    g.key(KEY_UP, CENTRE)
    game_given_back(g, current)
    assert g.touch(0xff, 218, 100) == 1 and g.sent[-1][1].startswith(b't d ')


def test_a_touch_while_a_key_pressed_on_now_playing_is_still_down_is_the_game_s(fw):
    """A key pressed on Now Playing stays stock's to its release, the game in front again or not; a touch meanwhile is
    no key, wherever its x falls (EVENT_KEY is EVENT_X): back in front, it is the game's."""
    g, current = game_with_view(fw)
    assert g.start() == 1
    now_playing_opened(g, current)
    assert g.key(KEY_DOWN, CENTRE) == 0  # Now Playing's, to its release
    game_given_back(g, current)
    n = len(g.sent)
    assert g.touch(0xff, CENTRE, 100) == 1 and g.touch(0x103, CENTRE, 100) == 1
    sock = b'/tmp/q2-switch.input.sock'
    assert g.sent[n:] == [(sock, b't d 100 %d' % (319 - CENTRE)), (sock, b't u 100 %d' % (319 - CENTRE))]
    assert g.key(KEY_UP, CENTRE) == 0


def test_a_key_held_across_two_opens_of_now_playing_stays_eaten(fw):
    g, current = game_with_view(fw)
    assert g.start() == 1 and g.key(KEY_DOWN, CENTRE) == 1
    now_playing_opened(g, current)
    game_given_back(g, current)
    now_playing_opened(g, current)
    assert g.key(KEY_UP, CENTRE) == 1


def test_return_held_s_release_while_the_game_ends_is_eaten_and_the_next_press_is_stock_s(fw):
    """The hold that ended a game is eaten to its release; once the game has gone, the next press is stock's, not
    eaten again at each pass of its end."""
    g = CardGame(fw)
    held(g)
    assert g.key(KEY_UP, RETURN) == 1
    g.poll()  # still ending
    g.finish()
    assert g.key(KEY_DOWN, RETURN) == 0


@pytest.mark.parametrize('off', [False, True])
def test_game_force_close_uses_both_buttons_and_can_be_disabled(fw, off):
    g, _ = game_with_view(fw)
    assert g.start() == 1

    def key(kind, code):
        ringnav_key(fw, kind, code)

    g.world.ms += 1
    key(KEY_DOWN, RETURN)
    g.poll(1800)
    assert not g.kills() and g.sent[-1][1] == b'k d 170'
    key(KEY_UP, RETURN)
    g.world.ms += 200  # past a hold's ghost
    key(KEY_DOWN, RETURN)
    key(KEY_DOWN, CENTRE)
    assert g.sent[-1][1] == b'k d 218'  # the stock Centre chord filter wasn't run
    g.poll(1199)
    assert not g.kills()
    if off:
        g.world.files[QUIT] = b'off'  # made in the hold's last pass, it still counts
    g.poll(1)
    assert g.kills() == ([] if off else [(4242, 15)])
    if not off:
        g.finish()
        assert g.key(KEY_UP, RETURN) == g.key(KEY_UP, CENTRE) == 1


@pytest.mark.parametrize('view', [False, True])
def test_a_hold_let_go_before_its_time_ends_nothing(fw, view):
    """Return held GAME_HOLD_MS ends a game, Return and Centre GAME_CHORD_MS a gameview game: let go sooner, it
    plays on."""
    g = game_with_view(fw)[0] if view else CardGame(fw)
    assert g.start() == 1
    g.world.ms = 1001  # an odd ms: the press is stamped as it is (| 1), as held() does
    g.key(KEY_DOWN, RETURN)
    if view:
        g.key(KEY_DOWN, CENTRE)
    g.poll(600 if view else 300)
    g.key(KEY_UP, CENTRE if view else RETURN)
    g.poll(1000)
    assert not g.kills()


@pytest.mark.parametrize('view', [False, True])
def test_a_hold_runs_through_its_repeats(fw, view):
    """A held key repeats as more presses; none starts its hold again."""
    g = game_with_view(fw)[0] if view else CardGame(fw)
    assert g.start() == 1
    g.world.ms = 1001  # an odd ms: the press is stamped as it is (| 1), as held() does
    keys = (RETURN, CENTRE) if view else (RETURN,)
    for key in keys:
        g.key(KEY_DOWN, key)
    for _ in range(11 if view else 6):
        g.poll(100)
        for key in keys:
            g.key(KEY_DOWN, key)
        assert not g.kills()
    g.poll(100)
    assert g.kills() == [(4242, 15)]


def test_keys_pressed_on_now_playing_are_its_to_their_releases(fw):
    """Every key pressed while Now Playing is over the game is Now Playing's until it is let go, the game in front
    again or not. It pins addon_game_input's own answer: the input gates before it are not run here."""
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.feed(VIEW, b'now', 500)
    sent = len(g.sent)
    assert g.key(KEY_DOWN, RETURN) == g.key(KEY_UP, RETURN) == 0
    assert g.key(KEY_DOWN, CENTRE) == g.key(KEY_DOWN, RETURN) == 0
    current[0] = 1
    g.poll()
    assert fw.fn('addon_game_front', C.c_int)() == 1
    assert g.key(KEY_UP, CENTRE) == g.key(KEY_UP, RETURN) == 0 and len(g.sent) == sent
    assert g.key(KEY_DOWN, CENTRE) == g.key(KEY_UP, CENTRE) == 1 and len(g.sent) == sent + 2


def test_a_gameview_game_keeps_returns_ghost_filter(fw):
    g, _ = game_with_view(fw)
    assert g.start() == 1
    g.world.ms += 1
    ringnav_key(fw, KEY_DOWN, RETURN)
    g.world.ms += 800
    ringnav_key(fw, KEY_UP, RETURN)
    g.world.ms += 100
    sent = len(g.sent)
    ringnav_key(fw, KEY_DOWN, RETURN)
    assert len(g.sent) == sent  # the hold's ghost, dropped as for any game


@pytest.mark.parametrize('view', [True, False])  # the same app with gameview=1, and without
def test_a_view_game_s_view_and_quit_files_go_at_its_end(fw, view):
    """A gameview game's two files are removed as it ends; a game without gameview=1 has none of its own, and files of
    those names are left."""
    g = game_with_view(fw)[0] if view else CardGame(fw, switch=SWITCH)
    assert g.start() == 1
    g.world.files[VIEW], g.world.files[QUIT] = b'later', b''
    g.finish()
    assert g.on() == 0 and (VIEW in g.world.files, QUIT in g.world.files) == (not view, not view)


def test_a_game_without_gameview_leaves_files_named_view_and_quit_at_its_start(fw):
    """As at its end: a game without gameview=1 has no .view or .quit of its own, so its start removes neither."""
    g = CardGame(fw, switch=SWITCH)
    g.world.files[VIEW], g.world.files[QUIT] = b'now', b''
    assert g.start() == 1 and g.world.files[VIEW] == b'now' and g.world.files[QUIT] == b''


def test_a_game_without_gameview_never_has_its_view_file_read(fw):
    """Only a gameview=1 game's .view is read: a file of that name beside another game is left, and Now Playing stays
    shut."""
    g = CardGame(fw)
    assert g.start() == 1
    g.world.files[b'/tmp/q2-snake.view'] = b'now'
    opened = []
    fw.mock('fw_fopen', lambda path, mode, *_: opened.append(C.string_at(path)) or 0)
    g.poll(500)
    g.poll(500)
    assert b'/tmp/q2-snake.view' not in opened and g.world.files[b'/tmp/q2-snake.view'] == b'now'
    assert not fw.calls('navigator_switch_to_with_context')


def test_a_dimmed_game_s_view_is_read_every_half_second_only(fw):
    """Dimmed, game_files runs every pass for the dim file, but the view is still read every ADDON_POLL_MS."""
    g, current = game_with_view(fw)  # its panel is on (g_backlight_status 1), so the dim file dims it
    assert g.start() == 1
    g.feed(b'/tmp/q2-switch.dim', b'', 500)
    g.world.files[VIEW] = b'now'
    for _ in range(3):
        g.poll(16)
    assert current[0] == 1 and not g.switched
    g.poll(500)
    assert current[0] == 2


def test_a_game_s_sound_request_waits_while_now_playing_is_over_it(fw):
    """A sound request made under Now Playing waits: the game takes no sound and stock's player is left alone."""
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.feed(VIEW, b'now', 500)
    assert current[0] == 2
    g.feed(SOUND, b'game', 500)
    assert fw.var('addon__gm', Game).audio == 0 and g.world.files[SOUND] == b'game'
    assert not fw.calls('player_stop') and not fw.calls('player_save_stop')


def test_a_centre_dropped_on_now_playing_stays_dropped_after_the_hand_back(fw):
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.feed(VIEW, b'now', 500)
    sent = len(g.sent)
    g.world.ms += 1
    ringnav_key(fw, KEY_DOWN, RETURN)
    g.world.ms += 100
    ringnav_key(fw, KEY_DOWN, CENTRE)  # with an edge key: chord_gate's
    current[0] = 3  # Hold Return: Home
    g.poll()
    ringnav_key(fw, KEY_DOWN, CENTRE)  # its repeat
    ringnav_key(fw, KEY_UP, CENTRE)
    assert fw.fn('addon_game_front', C.c_int)() == 1 and len(g.sent) == sent


@pytest.mark.parametrize('under', [False, True], ids=['in front', 'under now playing'])
def test_a_gameview_game_s_centre_with_return_held_skips_the_rim_s_drop_only_in_front(fw, under):
    """chord_gate drops a Centre pressed within its window of Return's edge, except for a gameview game in front
    (addon_game_keys): there the game gets it; under Now Playing the drop holds, and stock never sees that Centre."""
    g, current = game_with_view(fw)
    assert g.start() == 1
    if under:
        g.feed(VIEW, b'now', 500)
        assert current[0] == 2
    codes = []
    fw.mock('stock_input_trampoline', lambda ctx, e, *_: codes.append(C.c_int.from_address(e + 0x18).value) or 0)
    sent = len(g.sent)
    g.world.ms += 1
    ringnav_key(fw, KEY_DOWN, RETURN)
    g.world.ms += 100
    ringnav_key(fw, KEY_DOWN, CENTRE)  # with an edge key: chord_gate's window
    centre = (b'/tmp/q2-switch.input.sock', b'k d %d' % CENTRE)
    assert (centre in g.sent[sent:], CENTRE in codes) == ((False, False) if under else (True, False))


def test_a_game_without_gameview_keeps_the_rim_s_drop_of_a_centre_pressed_with_return(fw):
    """Only a gameview game in front skips chord_gate's drop (addon_game_keys), and an eaten Centre: another game in
    front gets no Centre pressed within the window of Return's edge, nor its release, as no page does."""
    g = CardGame(fw)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    assert g.start() == 1
    g.world.ms += 1
    ringnav_key(fw, KEY_DOWN, RETURN)
    g.world.ms += 100
    ringnav_key(fw, KEY_DOWN, CENTRE)  # with an edge key: chord_gate's window
    ringnav_key(fw, KEY_UP, CENTRE)
    assert g.sent == [(SNAKE_SOCK, b'k d %d' % RETURN)]


def test_an_eaten_centre_pressed_with_return_held_is_eaten_once_and_the_next_press_is_stock_s(fw):
    """A Centre down at a game's end whose release was lost is eaten once more, to its release, Return held:
    chord_gate lets that press through to be eaten (addon_game_keys), so its release clears the eat and the press after
    it is stock's."""
    g = CardGame(fw)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    assert g.start() == 1
    g.world.ms += 1
    ringnav_key(fw, KEY_DOWN, CENTRE)  # the game's; its release lost
    g.finish()
    codes = []
    fw.mock('stock_input_trampoline', lambda ctx, e, *_: codes.append(C.c_int.from_address(e + 0x18).value) or 0)
    g.world.ms += 1000
    ringnav_key(fw, KEY_DOWN, RETURN)
    g.world.ms += 100
    ringnav_key(fw, KEY_DOWN, CENTRE)  # with an edge key: chord_gate's window
    ringnav_key(fw, KEY_UP, CENTRE)
    ringnav_key(fw, KEY_UP, RETURN)
    g.world.ms += 1000
    ringnav_key(fw, KEY_DOWN, CENTRE)
    assert codes == [RETURN, RETURN, CENTRE]


def test_now_playing_over_a_game_is_no_idle_and_its_back_restarts_the_count(fw):
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.feed(VIEW, b'now', 500)
    g.poll(130000)
    assert not g.kills()
    current[0] = 1
    g.poll()
    assert not g.kills()


def test_a_return_held_on_now_playing_as_the_game_ends_is_not_the_next_games(fw):
    g, _ = game_with_view(fw)
    assert g.start() == 1
    g.feed(VIEW, b'now', 500)
    assert g.key(KEY_DOWN, RETURN) == 0
    g.finish()
    g.exited = False
    assert g.start() == 1 and g.key(KEY_DOWN, RETURN) == 1


@pytest.mark.parametrize('asked', [b'now', b'now\r\n'])  # a Windows line end allowed too
def test_a_view_is_answered_through_its_tmp_file_and_stays_up_while_its_file_is_there(fw, asked):
    """The answer is written whole to <file>.tmp beside the file and renamed over it, and the window manager repainted
    over what the game drew. Now Playing then stays up while the file is there, and "now" written again under it opens
    nothing more."""
    g, current = game_with_view(fw)
    fw.mock('window_manager', lambda *_: 0x9000)
    assert g.start() == 1
    g.feed(VIEW, asked, 500)
    assert g.world.files[VIEW] == b'open' and current[0] == 2 and [old for old, new in g.world.of('rename') if new == VIEW] == [VIEW + b'.tmp']
    assert [a[0] for _, a in fw.calls('widget_invalidate_force')] == [0x9000]
    g.poll(500)
    g.poll(500)
    assert fw.fn('addon_game_front', C.c_int)() == 0 and len(g.switched) == 1
    g.feed(VIEW, b'now', 500)
    assert len(g.switched) == 1 and g.world.files[VIEW] == b'now'


def test_a_view_answer_that_can_t_be_written_opens_nothing(fw):
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.world.fail_write = lambda name: name == VIEW + b'.tmp'
    g.feed(VIEW, b'now', 500)
    assert fw.fn('addon_game_front', C.c_int)() == 1 and g.switched == [] and current[0] == 1


def switched(fw, playing=2):
    """An audio=2 game running over local music that plays (2), is paused (3) or stopped (1)."""
    g = CardGame(fw, switch=SWITCH)
    fw.mock('mclGetPlayStatus', lambda *_: playing)
    fw.mock('check_forbid_play_no_headset', lambda *_: 0)
    g.world.files[SOUND] = b'game\n'  # an earlier run's
    assert g.start() == 1
    return g, fw.var('addon__gm', Game)


def test_a_game_that_can_switch_the_sound_starts_without_it_the_music_left_playing(fw):
    g, gm = switched(fw)
    assert (gm.audio, gm.swap) == (0, 1) and SOUND not in g.world.files
    assert not fw.calls('player_stop') and not fw.calls('player_save_stop') and not fw.calls('mclSetMute')
    assert g.key(KEY_DOWN, O['KEY_PLAY']) == 0  # the music's key, as under any game without the sound
    g.poll(499)
    assert not fw.calls('player_save_stop')


TAKE_STOPS = ('player_save_stop', 'player_stop', 'mclOrderStop')


@pytest.mark.parametrize('playing, stop, resumed', [(2, 'player_save_stop', [(0,)]), (3, 'player_save_stop', [(1,)]),
                                                    (1, 'mclOrderStop', [])])
def test_a_game_takes_the_sound_and_gives_it_back_the_music_where_it_was(fw, playing, stop, resumed):
    """Stopped, as after a queue's natural end that left hciplayer's PCM open, mcl-orderstop closes it: stock's stop
    sends hciplayer nothing then."""
    g, gm = switched(fw, playing)
    g.feed(SOUND, b'game', 500)
    assert gm.audio == 1 and [n for n in TAKE_STOPS for _ in fw.calls(n)] == [stop]
    kept = stop == 'player_save_stop'
    assert g.world.files[SOUND] == b'plughw:0,0\n' and fw.calls('mclSetMute')  # the jack readied, dac_take
    assert g.key(KEY_DOWN, O['KEY_PLAY']) == 1 and g.sent[-1] == (b'/tmp/q2-switch.input.sock', b'k d %d' % O['KEY_PLAY'])
    g.poll(500)
    assert len(fw.calls('player_save_stop')) == kept and g.world.files[SOUND] == b'plughw:0,0\n'  # its answer, left
    g.feed(SOUND, b'music\n', 500)
    assert gm.audio == 0 and SOUND not in g.world.files
    assert [a[:1] for _, a in fw.calls('player_save_start')] == resumed
    assert g.key(KEY_DOWN, O['KEY_PLAY']) == 0


def test_a_switching_game_that_never_took_the_sound_leaves_paused_music_paused_at_its_end(fw):
    """Only a game that has the sound gives it back (sound_back): music paused under one that never took it stays
    paused, not stopped."""
    g, gm = switched(fw, 3)
    assert gm.audio == 0
    g.status, g.exited = 0, True
    g.poll()
    assert not fw.calls('player_stop') and not fw.calls('player_save_start') and not fw.calls('mclSetSavePlayStatus')


def test_a_game_that_ends_with_the_sound_gives_it_back(fw):
    g, gm = switched(fw, 3)
    g.feed(SOUND, b'game\n', 500)
    g.status, g.exited = 11, True  # SIGSEGV
    g.poll()
    assert (gm.pid, gm.audio) == (0, 0) and [a[:1] for _, a in fw.calls('player_save_start')] == [(1,)]


class Reaped:
    """A game under USB storage's wait (addon_card_away): sleep_ms moves the clock, and the game goes after `goes` sleeps,
    None never. Its end is waitpid's once, as the kernel's: asked again, -1."""
    def __init__(self, fw, g, goes):
        self.sleeps, self.pid = 0, g.PID

        def sleep(ms, *_):
            g.world.ms += ms
            self.sleeps += 1

        def waitpid(pid, status, options, *_):
            assert pid == g.PID and options == 1  # WNOHANG
            if goes is None or self.sleeps < goes:
                return 0
            pid, self.pid = self.pid, -1
            if pid > 0:  # -1, no child left, writes no status
                C.c_int.from_address(status).value = g.status
            return pid
        fw.mock('sleep_ms', sleep)
        fw.mock('fw_waitpid', waitpid)
        fw.fn('addon_card_away', None)()


@pytest.mark.parametrize('app', [0, 1], ids=['alone', 'an app too'])
def test_the_card_going_away_ends_a_game_and_waits_for_it(fw, app):
    """A game runs from the card and saves there: it is gone before stock unmounts for USB storage."""
    g = CardGame(fw)
    assert g.start() == 1
    if app:  # its loop outlasts the wait: the game's end alone doesn't stop it
        g.world.files[b'/tmp/q2-a'] = b'1234'
        a = ap(fw)
        a.a[a.n].pid, a.n = b'/tmp/q2-a', a.n + 1
    r = Reaped(fw, g, 4)
    assert g.kills() == [(g.PID, 15)] and r.sleeps == (60 if app else 4)
    g.poll()
    assert g.on() == 0 and not g.toasts and g.kills() == [(g.PID, 15)]


def test_a_game_that_couldn_t_start_is_told_after_usb_storage_s_wait_saw_it_end(fw):
    g = CardGame(fw)
    assert g.start() == 1
    g.status = 127 << 8  # its exec failed: the wait takes the status, game_poll's own waitpid gets none
    Reaped(fw, g, 1)
    g.poll()
    assert g.on() == 0 and g.toasts == [b"It couldn't start"]
    fw.mock('fw_waitpid', lambda *_: -1)  # the next run ends with no status to read
    assert g.start() == 1
    g.poll()
    assert g.on() == 0 and len(g.toasts) == 1  # and isn't told the last one's


def test_a_game_still_there_when_usb_storage_s_wait_ends_is_killed(fw):
    g = CardGame(fw)
    assert g.start() == 1
    assert Reaped(fw, g, None).sleeps == 60 and g.kills() == [(g.PID, 15), (g.PID, 9)]


def test_usb_dac_mode_leaves_a_game_running(fw):
    g = CardGame(fw)
    assert g.start() == 1
    fw.var('g_usbmode', C.c_ubyte).value = 1  # the card stays mounted
    assert Reaped(fw, g, None).sleeps == 0 and not g.kills() and g.on() == g.PID


@pytest.mark.parametrize('playing', [2, 3])
def test_a_game_ended_for_usb_storage_starts_no_song_from_the_card(fw, playing):
    g, gm = switched(fw, playing)
    g.feed(SOUND, b'game', 500)
    assert (gm.audio, gm.back) == (1, playing)
    Reaped(fw, g, 1)
    g.poll()
    assert (gm.pid, gm.audio) == (0, 0) and not fw.calls('player_save_start')


def played_at(fw, sec):
    def time(at, total, *_):
        C.c_int.from_address(at).value, C.c_int.from_address(total).value = sec, 300
        return 0
    fw.mock('mclGetPlayTime', time)


@pytest.mark.parametrize('how', ['music', 'end', 'crash'])
def test_an_output_change_under_the_game_still_leaves_the_music_to_resume(fw, how):
    """A jack, USB or Bluetooth change under the game runs stock's player_save_stop and player_save_start on the
    stopped player: the start is refused and stock's mclSetSavePlayStatus(1) would leave player_save_start nothing."""
    g, gm = switched(fw, 2)
    played_at(fw, 95)
    g.feed(SOUND, b'game\n', 500)
    fw.mock('mclGetSavePlayStatus', lambda *_: 1)  # what the output change left
    fw.mock('mclGetPlayStatus', lambda *_: 3)  # its refused start, paused on nothing
    if how == 'music':
        g.feed(SOUND, b'music\n', 500)
    else:
        g.status, g.exited = (0 if how == 'end' else 11), True
        g.poll()
    order = [(n, a[:1]) for n, a in fw.calls() if n in ('mclSetSavePlayStatus', 'mclSetStartSeekTime', 'player_save_start', 'player_stop')]
    assert order == [('mclSetSavePlayStatus', (2,)), ('mclSetStartSeekTime', (95,)), ('player_save_start', (0,))]


def test_the_game_has_the_sound_through_the_take(fw):
    """player_save_stop sleeps 0.4 s: an A2DP link coming up meanwhile must find the sound the game's."""
    g, gm = switched(fw)
    seen = []
    fw.mock('player_save_stop', lambda *_: seen.append(fw.fn('addon_game_audio', C.c_int)()) or 0)
    g.feed(SOUND, b'game\n', 500)
    assert seen == [1]


@pytest.mark.parametrize('how', ['a game with the sound starts', 'a running game takes it'])
def test_the_sound_going_to_a_game_pauses_a_source_and_is_a_manual_change(fw, how):
    """A playing source app is told to pause as before any local start (source_yield), and the headset counts a manual
    change (headset_manual)."""
    if how == 'a game with the sound starts':
        g = CardGame(fw, snake=b'name=Snake\ngame=1\naudio=1\n')
    else:
        g, _ = switched(fw)
    src, ears = playing_source(fw), fw.var('headset__hs', Hs)
    fw.mock('sleep_ms', lambda ms, *_: setattr(g.world, 'ms', g.world.ms + ms))  # no state file: the source reads as not playing, so source_yield returns after one 20 ms sleep
    epoch = ears.epoch
    if how == 'a game with the sound starts':
        assert g.start() == 1
    else:
        g.feed(SOUND, b'game', 500)
    assert fw.fn('addon_game_audio', C.c_int)() == 1
    assert src.local == 1 and (b'/tmp/q2-x.sock', b's') in g.sent and ears.epoch > epoch


@pytest.mark.parametrize('status, stop', [(2, 'player_stop'), (3, 'player_stop'), (1, 'mclOrderStop')])
def test_a_game_with_the_sound_starts_with_hciplayer_off_the_pcm_whatever_the_music_did(fw, status, stop):
    """Stopped, as after a queue's natural end that left hciplayer's PCM open, mcl-orderstop closes it before the fork:
    stock's stop sends hciplayer nothing then."""
    g = CardGame(fw, snake=b'name=Snake\ngame=1\naudio=1\n')
    fw.mock('mclGetPlayStatus', lambda *_: status)
    assert g.start() == 1
    order = [n for n, _ in fw.calls()]
    assert [n for n in order if n in TAKE_STOPS] == [stop] and order.index(stop) < order.index('fw_fork')


def test_a_game_taking_the_sound_over_bluetooth_is_told_the_device_and_its_volume_and_the_dac_is_left(fw):
    """The 40 is g_volume as it stands: with no Bluetooth volume sync, headset_gain gives it as is."""
    g, gm = switched(fw)
    fw.mock('mclGetOutputWay', lambda *_: 1)
    fw.var('g_volume', C.c_ubyte).value = 40
    g.feed(SOUND, b'game', 500)
    assert g.world.files[SOUND] == b'plug:bluealsa 40\n' and not fw.calls('mclSetMute')  # no DAC to ready: that is the jack's


def test_a_game_gives_now_playing_the_screen_the_way_stock_s_own_button_opens_it(fw):
    """playback_np opens Now Playing with the context stock's own button gives it (on_backplay_click, 0x4f2514). The
    game's switch and playback_np's, seen through the same stand-in, are the same page with the same context."""
    g, current = game_with_view(fw)
    assert g.start() == 1
    g.feed(VIEW, b'now', 500)
    fw.fn('playback_np', None)()
    assert g.switched == [(b'playing_page', [0, 0, 0xff, 2])] * 2


def test_centre_and_return_together_over_now_playing_leave_the_game_behind_its_keys(fw):
    g, current = game_with_view(fw)
    assert g.start() == 1
    now_playing_opened(g, current)
    Config(fw, CENTRERETURN=14)
    window = C.create_string_buffer(b'window')
    fw.mock('widget_get_type', lambda *_: C.addressof(window))
    for kind, code in (KEY_DOWN, CENTRE), (KEY_DOWN, RETURN), (KEY_UP, CENTRE), (KEY_UP, RETURN):
        g.world.ms += 40
        ringnav_key(fw, kind, code)
    game_given_back(g, current)
    sent = len(g.sent)
    assert g.key(KEY_DOWN, CENTRE) == 1 and g.sent[sent:][0][1] == b'k d 218'


def test_a_dimmed_game_reads_its_sound_request_every_500_ms_still(fw):
    g, gm = switched(fw)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    g.feed(b'/tmp/q2-switch.dim', b'1', 500)
    opened = []
    real = g.world.fopen
    fw.mock('fw_fopen', lambda path, mode, *_: opened.append(C.string_at(path)) or real(path, mode))
    for _ in range(10):
        g.poll(16)
    assert opened.count(SOUND) == 0
    g.poll(340)
    assert opened.count(SOUND) == 1


def test_music_asked_with_no_take_leaves_a_paused_queue_alone(fw):
    g, gm = switched(fw, 3)
    g.feed(SOUND, b'music\n', 500)
    assert not fw.calls('player_stop') and not fw.calls('player_save_start') and SOUND not in g.world.files


def test_nothing_to_resume_clears_a_pause_stuck_on_nothing(fw):
    g, gm = switched(fw, 1)
    g.feed(SOUND, b'game\n', 500)
    fw.mock('mclGetPlayStatus', lambda *_: 3)
    g.feed(SOUND, b'music\n', 500)
    assert len(fw.calls('mclOrderStop')) == len(fw.calls('player_stop')) == 1  # the take's, then the stuck pause's
    assert not fw.calls('player_save_start')


def test_a_second_game_request_answers_without_readying_the_jack_again(fw):
    g, gm = switched(fw)
    g.feed(SOUND, b'game\n', 500)
    mutes = len(fw.calls('mclSetMute'))
    g.feed(SOUND, b'game\n', 500)
    assert len(fw.calls('mclSetMute')) == mutes and len(fw.calls('player_save_stop')) == 1
    assert g.world.files[SOUND] == b'plughw:0,0\n'


@pytest.mark.parametrize('was, jack', [(2, 0), (2, 1), (3, 0), (3, 1)])
def test_a_game_gets_the_jack_back_once_before_its_volume_and_sound_replies(fw, was, jack):
    # Stock switches from Bluetooth to wired with the DAC off. On USB unplug with the player
    # stopped even the way stays at USB until config_outputchannel runs.
    out, way = fw.var('g_headset_output', C.c_ubyte), C.c_int(was - 1)
    out.value = was
    fw.var('g_volume', C.c_ubyte).value = 40
    fw.mock('mclGetOutputWay', lambda *_: way.value)
    fw.mock('config_outputchannel', lambda *_: setattr(way, 'value', 0))
    g, _ = switched(fw)
    g.feed(SOUND, b'game', 500)
    g.poll()  # record the starting volume and output
    assert not fw.calls('config_outputchannel')
    out.value = jack
    if was == 2:
        way.value = 0
    g.feed(SOUND, b'game', 500)
    assert g.sent == [(b'/tmp/q2-switch.input.sock', b'v 40')]
    assert g.world.files[SOUND] == b'plughw:0,0\n'
    assert [a[:2] for _, a in fw.calls('config_outputchannel')] == [(jack, 2)]
    g.feed(SOUND, b'game', 500)
    assert len(fw.calls('config_outputchannel')) == 1


def test_a_game_owning_audio_from_launch_only_readies_the_jack_on_return_from_bluetooth_or_usb(fw):
    out = fw.var('g_headset_output', C.c_ubyte)
    out.value = 2
    fw.mock('mclGetOutputWay', lambda *_: max(0, out.value - 1))
    g = CardGame(fw, snake=b'name=Snake\ngame=1\naudio=1\n')
    assert g.start() == 1
    for output in (0, 1, 0, 2, 3, 1):  # Bluetooth drops before the first poll
        out.value = output
        g.poll()
    assert [a[:2] for _, a in fw.calls('config_outputchannel')] == [(0, 2), (1, 2)]


def test_a_game_leaves_a_return_to_the_jack_to_stock_until_it_takes_the_sound(fw):
    out = fw.var('g_headset_output', C.c_ubyte)
    out.value = 2
    g, _ = switched(fw)
    out.value = 0
    g.poll()
    assert not fw.calls('config_outputchannel')
    g.feed(SOUND, b'game', 500)
    g.poll()
    assert [a[:2] for _, a in fw.calls('config_outputchannel')] == [(0, 2)]


def test_headphones_required_is_left_to_stock_s_resume(fw):
    """player_save_start pauses the queue itself without an output; check_forbid_play_no_headset would open
    stock's no-headset page under the game."""
    g, gm = switched(fw)
    fw.mock('check_forbid_play_no_headset', lambda *_: 1)
    g.feed(SOUND, b'game\n', 500)
    g.feed(SOUND, b'music\n', 500)
    assert not fw.calls('check_forbid_play_no_headset') and [a[:1] for _, a in fw.calls('player_save_start')] == [(0,)]


@pytest.mark.parametrize('text, takes', [(b'game', 1), (b'game\r\n', 1), (b'Game\n', 0), (b'gam', 0), (b'game now\n', 0),
                                         (b'plughw:0,0\n', 0), (b'', 0), (b'music\n', 0)])
def test_the_sound_s_request(fw, text, takes):
    g, gm = switched(fw)
    g.world.files[SOUND] = text
    chowned = owned(fw)
    g.poll(500)
    assert gm.audio == takes and len(fw.calls('player_save_stop')) == takes
    assert (SOUND in g.world.files) == (text != b'music\n')
    assert chowned() == [SOUND] * takes  # the answer: the game's to replace
    assert [old for old, new in g.world.of('rename') if new == SOUND] == [SOUND + b'.tmp'] * takes  # written whole beside it, then put in place


@pytest.mark.parametrize('manifest', [b'name=Snake\ngame=1\n', b'name=Snake\ngame=1\naudio=1\n', b'name=Snake\ngame=1\naudio=3\n'])
def test_a_game_without_audio_2_never_reads_the_sound_s_file(fw, manifest):
    g = CardGame(fw, snake=manifest)
    g.world.files[b'/tmp/q2-snake.audio'] = b'game\n'
    assert g.start() == 1
    opened = []
    fw.mock('fw_fopen', lambda path, mode, *_: opened.append(C.string_at(path)) or 0)
    g.poll(500)
    assert b'/tmp/q2-snake.audio' not in opened and b'/tmp/q2-snake.audio' in g.world.files
    assert fw.var('addon__gm', Game).audio == (manifest.endswith(b'audio=1\n'))


DIM = b'/tmp/q2-snake.dim'


def dimmable(fw, lightness=40, lit=1):
    g = CardGame(fw)
    fw.var('g_backlight_status', C.c_ubyte).value = lit
    fw.var('g_lightness', C.c_ubyte).value = lightness
    g.world.files[DIM] = b''  # an earlier run's
    assert g.start() == 1 and DIM not in g.world.files
    return g


def backlight(fw):
    return [a[0] for _, a in fw.calls('toolSetBackLight')]


def test_the_screen_timeout_leaves_a_games_dim_request_alone_behind_now_playing(fw):
    g = dimmable(fw)
    g.feed(DIM, b'1', 500)
    fw.var('addon__gm', Game).native = 1
    seconds = fw.var('fw_ctx_g_backlight_time', C.c_int)
    poll = fw.fn('dim_poll', None)
    seconds.value = 3
    poll()
    seconds.value = 30
    poll()
    assert backlight(fw) == [1]


def test_a_game_dims_the_panel_and_brings_it_back_the_setting_untouched(fw):
    g = dimmable(fw)
    g.feed(DIM, b'1', 499)
    assert backlight(fw) == []  # looked at every ADDON_POLL_MS
    g.poll(1)
    assert backlight(fw) == [1] and fw.var('addon__gm', Game).dim == 1
    g.poll()
    assert backlight(fw) == [1]
    del g.world.files[DIM]
    g.poll()  # every pass while dimmed
    assert backlight(fw) == [1, 41] and fw.var('g_lightness', C.c_ubyte).value == 40
    assert not fw.calls('write_int_config')


@pytest.mark.parametrize('status', [0, 11])  # its own end, a SIGSEGV
def test_a_game_that_ends_dimmed_gives_the_panel_back(fw, status):
    g = dimmable(fw, 7)
    g.feed(DIM, b'1', 500)
    g.status, g.exited = status, True
    g.poll()
    assert backlight(fw) == [1, 8] and DIM not in g.world.files


def test_a_game_that_ends_dimmed_with_the_screen_off_leaves_the_panel_to_stock(fw):
    g = dimmable(fw)
    g.feed(DIM, b'1', 500)
    fw.var('g_backlight_status', C.c_ubyte).value = 0
    g.status, g.exited = 0, True
    g.poll()
    assert backlight(fw) == [1] and DIM not in g.world.files


def test_the_screen_turned_off_ends_the_dim_and_stock_relights_it(fw):
    g = dimmable(fw)
    g.feed(DIM, b'1', 500)
    fw.var('g_backlight_status', C.c_ubyte).value = 0
    g.poll()
    assert backlight(fw) == [1] and DIM not in g.world.files and fw.var('addon__gm', Game).dim == 0
    g.feed(DIM, b'1', 500)  # asked in the dark: let go
    assert backlight(fw) == [1] and DIM not in g.world.files
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    g.status, g.exited = 0, True
    g.poll()
    assert backlight(fw) == [1]  # nothing of the game's left to undo


def test_a_game_that_never_asks_never_touches_the_panel(fw):
    g = dimmable(fw)
    for _ in range(4):
        g.poll(500)
    g.status, g.exited = 0, True
    g.poll()
    assert backlight(fw) == []


def test_a_game_that_never_dims_costs_one_unlink_at_its_start_lit_or_dark(fw):
    """A game that never writes its .dim costs one unlink, at its start: none at a look with the screen off, nor at its
    end."""
    g = dimmable(fw)
    g.poll(500)
    fw.var('g_backlight_status', C.c_ubyte).value = 0
    for _ in range(3):
        g.poll(500)
    g.finish()
    assert g.world.of('unlink').count((DIM,)) == 1


VOLUME = b'/tmp/q2-snake.volume'


def loud(fw, level=30, most=100, way=0):
    """A game with the sound (audio=1) running at volume level under the Maximum volume most, on output way."""
    g = CardGame(fw, snake=b'name=Snake\ngame=1\naudio=1\n')
    fw.mock('mclGetOutputWay', lambda *_: way)
    fw.var('g_volume', C.c_ubyte).value, fw.var('g_maxvolume', C.c_ubyte).value = level, most
    g.world.files[VOLUME] = b'99'  # an earlier run's
    assert g.start() == 1 and VOLUME not in g.world.files
    g.poll()  # the level it started at: nothing to tell
    assert g.sent == [] and fw.var('g_volume', C.c_ubyte).value == level
    return g


def volumes(fw):
    """Each level set since the game's fork, as its dac_take set the DAC's before: device_set_volume's level and
    notify, then what was saved and where."""
    log = fw.calls()
    start = max(k for k, (name, _) in enumerate(log) if name == 'fw_fork')
    saved = [(a[0], C.string_at(a[1]), C.string_at(a[2])) for _, a in fw.calls('write_int_config')]
    return [a[:2] for name, a in log[start:] if name == 'device_set_volume'], saved


def test_a_game_with_the_sound_asks_for_the_volume(fw):
    g = loud(fw)
    g.feed(VOLUME, b'?\n')  # every pass, not every ADDON_POLL_MS
    assert g.sent == [(SNAKE_SOCK, b'v 30')] and volumes(fw) == ([], [])
    g.poll(500)
    assert len(g.sent) == 1 and g.world.files[VOLUME] == b'?\n'  # answered once, the file left


@pytest.mark.parametrize('text', [b'41', b'41\n', b'41\r\n'])
def test_a_game_with_the_sound_sets_the_volume_as_the_wheel_does(fw, text):
    g = loud(fw)
    g.feed(VOLUME, text)
    assert fw.var('g_volume', C.c_ubyte).value == 41 and g.sent == [(SNAKE_SOCK, b'v 41')]
    assert volumes(fw) == ([(41, 1)], [(41, b'PLAYSET', b'VOLUME')])


@pytest.mark.parametrize('most, asked, level', [(60, b'80', 60), (60, b'60', 60), (60, b'59', 59), (100, b'150', 100), (100, b'100', 100),
                                                (100, b'999999', 100), (100, b'0', 0), (0, b'5', 0), (120, b'110', 100),
                                                (120, b'101', 100)])
def test_a_level_is_never_over_100_nor_the_maximum_volume(fw, most, asked, level):
    g = loud(fw, most=most)
    g.feed(VOLUME, asked)
    assert fw.var('g_volume', C.c_ubyte).value == level and g.sent == [(SNAKE_SOCK, b'v %d' % level)]
    assert volumes(fw) == ([(level, 1)], [(level, b'PLAYSET', b'VOLUME')])


@pytest.mark.parametrize('left, kept', [(1, 0), (-1, -1)])  # -1: the DAC was off at the start; dac_take powered it on and left the flag, as spot_poll does
def test_a_game_with_the_sound_clears_a_dac_off_countdown_and_leaves_a_flag_of_minus_one_alone(fw, left, kept):
    g = loud(fw)
    dac = fw.var('fw_ctx_g_dacoff_time', C.c_int)
    dac.value = left
    g.poll()
    assert dac.value == kept


@pytest.mark.parametrize('text', [b'', b'\n', b'41x', b'x41', b'-1', b'+41', b' 41', b'4 1', b'4\n1', b'??', b'? 41', b'v 41', b'41.5', b'1234567'])
def test_a_volume_request_that_means_nothing_is_ignored(fw, text):
    """Six bytes are read: a longer file is cut there, and what follows a number's digits makes it none."""
    g = loud(fw)
    g.feed(VOLUME, text)
    g.poll(500)
    ignored = text != b'1234567'  # its first six digits: a number over the limit, clamped
    assert (g.sent == []) == ignored and (volumes(fw) == ([], [])) == ignored and g.world.files[VOLUME] == text


@pytest.mark.parametrize('text, level', [(b'41\n\n\nx', 30), (b'41\n\n\n\nx', 41)])  # a sixth byte, a seventh
def test_a_volume_file_is_read_to_its_sixth_byte(fw, text, level):
    """state_read, six bytes at most: a sixth byte after a level's digits makes it no level, and a seventh is never
    read."""
    g = loud(fw)
    g.feed(VOLUME, text)
    assert fw.var('g_volume', C.c_ubyte).value == level and (g.sent == [(SNAKE_SOCK, b'v 41')]) == (level == 41)


@pytest.mark.parametrize('text', [b'', b'\n'])
def test_a_volume_file_emptied_after_a_level_sets_nothing(fw, text):
    """Not the request already acted on, and no number: the level stays where the request put it."""
    g = loud(fw)
    g.feed(VOLUME, b'41')
    g.feed(VOLUME, text)
    g.poll(500)
    assert fw.var('g_volume', C.c_ubyte).value == 41 and volumes(fw) == ([(41, 1)], [(41, b'PLAYSET', b'VOLUME')])
    assert g.sent == [(SNAKE_SOCK, b'v 41')]


def test_the_same_volume_request_is_acted_on_once(fw):
    g = loud(fw)
    g.world.files[VOLUME] = b'41'
    for _ in range(40):  # past ADDON_POLL_MS too
        g.poll()
    g.feed(VOLUME, b'41\n')  # written again, the same level
    assert volumes(fw)[0] == [(41, 1)] and len(g.sent) == 1
    g.feed(VOLUME, b'40')
    g.feed(VOLUME, b'41')  # another since: asked for again
    assert volumes(fw)[0] == [(41, 1), (40, 1), (41, 1)] and [m for _, m in g.sent] == [b'v 41', b'v 40', b'v 41']


def ended_and_started_again(g):
    """The game ended (its child reaped), then started again: its second run."""
    g.finish()
    g.exited = False
    assert g.on() == 0 and g.start() == 1


def test_a_game_ended_dimmed_leaves_the_next_run_s_panel_alone(fw):
    """game_start clears the last run's dim: a run that never dims never touches the panel."""
    g = CardGame(fw)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    assert g.start() == 1
    g.feed(b'/tmp/q2-snake.dim', b'', 500)
    assert fw.calls('toolSetBackLight')
    g.finish()
    g.exited = False
    g.world.files[b'/tmp/q2-snake.dim'] = b''  # left over from the last run
    assert g.on() == 0 and g.start() == 1
    n = len(fw.calls('toolSetBackLight'))
    g.poll(500)
    g.poll(500)
    assert len(fw.calls('toolSetBackLight')) == n


def test_a_second_run_s_request_is_acted_on_though_it_is_the_last_run_s_text(fw):
    """game_start forgets the last run's request (gm.vreq): a second run that asks for the same level as the last one's,
    after the level has moved, is answered."""
    g = loud(fw)
    g.feed(VOLUME, b'41')
    ended_and_started_again(g)
    fw.var('g_volume', C.c_ubyte).value = 20  # the wheel, between the runs
    g.feed(VOLUME, b'41')
    assert fw.var('g_volume', C.c_ubyte).value == 41


def test_a_second_run_is_told_nothing_of_a_level_that_moved_between_the_runs(fw):
    """The first due pass records the level the run starts at (gm.vsent, emptied by game_start), and tells nothing: the
    last run's record is not compared with it."""
    g = loud(fw)
    g.feed(VOLUME, b'41')
    ended_and_started_again(g)
    g.sent.clear()
    fw.var('g_volume', C.c_ubyte).value = 35  # the wheel, between the runs
    g.poll(500)
    assert g.sent == []


def test_after_the_level_moves_by_other_means_the_game_s_next_request_is_acted_on(fw):
    """A level moved by other means is told, the game's request file removed and its request forgotten whole
    (gm.vreq emptied): the next request is acted on, the same level as before."""
    g = loud(fw)
    g.feed(VOLUME, b'41')
    fw.var('g_volume', C.c_ubyte).value = 20  # the wheel moves it
    g.poll(500)
    g.feed(VOLUME, b'41')
    assert fw.var('g_volume', C.c_ubyte).value == 41


@pytest.mark.parametrize('way, usbvol, control, told', [
    (0, 0, 0, b'v 41'),      # the jack: the DAC applies it
    (1, 0, 0, b'v 41 41'),   # Bluetooth: hciplayer's soft volume is the game's to apply
    (2, 1, -2, b'v 41 41'),  # a variable USB volume on a DAC with no control: soft too
    (2, 1, 0, b'v 41 h41'),  # the DAC's own control applies it: to show only
    (2, 0, -2, b'v 41 h41'),  # a fixed USB volume
])
def test_the_volume_s_datagram_says_what_the_second_argument_would_be_now(fw, mixer, way, usbvol, control, told):
    fw.var('g_usbvol_mode', C.c_ubyte).value = usbvol
    mixer.value = control
    g = loud(fw, way=way)
    g.feed(VOLUME, b'41')
    assert g.sent == [(SNAKE_SOCK, told)]
    g.feed(VOLUME, b'?')
    assert g.sent[1:] == [(SNAKE_SOCK, told)]


def test_a_volume_change_by_other_means_is_told_every_half_second(fw):
    g = loud(fw)
    level = fw.var('g_volume', C.c_ubyte)
    level.value = 35  # a headset's key
    g.poll(483)
    assert g.sent == []  # compared every ADDON_POLL_MS
    g.poll(1)
    assert g.sent == [(SNAKE_SOCK, b'v 35')]
    g.poll(500)
    assert len(g.sent) == 1  # told once
    fw.mock('mclGetOutputWay', lambda *_: 1)  # the output too: Bluetooth now
    g.poll(500)
    assert g.sent[1:] == [(SNAKE_SOCK, b'v 35 35')] and volumes(fw) == ([], [])


def test_a_change_by_other_means_removes_the_request_so_its_level_can_be_asked_again(fw):
    g = loud(fw)
    level = fw.var('g_volume', C.c_ubyte)
    g.feed(VOLUME, b'41')
    g.poll(500)
    assert VOLUME in g.world.files  # nothing changed since: it stands
    level.value = 42
    g.poll(500)
    assert g.sent[-1] == (SNAKE_SOCK, b'v 42') and VOLUME not in g.world.files and level.value == 42  # not set back
    g.feed(VOLUME, b'41')
    assert level.value == 41 and g.sent[-1] == (SNAKE_SOCK, b'v 41') and volumes(fw)[0] == [(41, 1), (41, 1)]


@pytest.mark.parametrize('manifest', [b'name=Snake\ngame=1\n', b'name=Snake\ngame=1\naudio=2\n'])
def test_a_game_without_the_sound_never_has_its_volume_file_read(fw, manifest):
    g = CardGame(fw, snake=manifest)
    fw.var('g_volume', C.c_ubyte).value, fw.var('g_maxvolume', C.c_ubyte).value = 30, 100
    assert g.start() == 1
    g.world.files[VOLUME] = b'41'
    opened = []
    real = g.world.fopen
    fw.mock('fw_fopen', lambda path, mode, *_: opened.append(C.string_at(path)) or real(path, mode))
    g.poll()
    g.poll(500)
    assert VOLUME not in opened and g.sent == [] and fw.var('g_volume', C.c_ubyte).value == 30
    if manifest.endswith(b'audio=2\n'):  # once it holds the sound, as an audio=1 game
        g.feed(b'/tmp/q2-snake.audio', b'game', 500)
        g.poll()
        assert fw.var('g_volume', C.c_ubyte).value == 41 and g.sent == [(SNAKE_SOCK, b'v 41')]
        g.feed(b'/tmp/q2-snake.audio', b'music', 500)
        g.feed(VOLUME, b'50', 500)  # the music's again: left unread
        assert fw.var('g_volume', C.c_ubyte).value == 41 and len(g.sent) == 1
    g.status, g.exited = 0, True
    g.poll()
    assert VOLUME not in g.world.files  # removed at its end, read or not


@pytest.mark.parametrize('status', [0, 11])  # its own end, a SIGSEGV
def test_a_game_s_volume_file_goes_at_its_end(fw, status):
    g = loud(fw)
    g.feed(VOLUME, b'41')
    g.status, g.exited = status, True
    g.poll()
    assert VOLUME not in g.world.files and fw.var('g_volume', C.c_ubyte).value == 41  # the level stays


@pytest.mark.parametrize('asks', [True, False])
def test_a_game_s_next_run_starts_with_nothing_asked_or_told(fw, asks):
    g = loud(fw)
    level = fw.var('g_volume', C.c_ubyte)
    g.feed(VOLUME, b'41')
    g.status, g.exited = 0, True
    g.poll()
    level.value, g.exited = 30, False  # turned down on Now Playing meanwhile
    assert g.start() == 1
    if asks:
        g.world.files[VOLUME] = b'41'  # the last run's level, before its first pass
    g.poll()
    g.poll(500)
    assert level.value == (41 if asks else 30) and [m for _, m in g.sent[1:]] == ([b'v 41'] if asks else [])


def test_card_games_are_games_rows_by_name_not_streaming_rows(fw):
    CardGame(fw, snake=b'name=Snake\ngame=1\n', chess=b'name=chess\ngame=1\n', foo=b'name=Foo\n')
    name = fw.fn('addon_game_name', C.c_char_p, C.c_int)
    assert fw.fn('addon_games_last', C.c_int)() == 2 and [name(k) for k in range(-1, 3)] == [None, b'chess', b'Snake', None]
    assert scan(fw) == 1 and names(fw, 'addon_name') == [None, b'Foo', None]
    where = fw.fn('addon_where', C.c_char_p, C.c_char_p)
    assert (where(b'snake'), where(b'chess')) == (b"Library's Games",) * 2 and (where(b'foo'), where(b'none')) == (b'Streaming',) * 2


@pytest.mark.parametrize('row, press', [(b'library', 'addon_lib_open'), (b'streaming', 'addon_open')])
def test_a_game_starts_from_a_library_or_streaming_row_too(fw, row, press):
    g = CardGame(fw, snake=b'name=Snake\ngame=1\nrow=%s\n' % row)
    assert fw.fn('addon_games_last', C.c_int)() == 0  # no Games row
    fw.fn(press, C.c_int, C.c_void_p, C.c_void_p)(0, None)
    assert g.on() == g.PID and fw.var('wheel_raw', C.c_int).value == 1
    g.key(KEY_DOWN, CENTRE)
    assert g.sent == [(SNAKE_SOCK, b'k d 218')]


def test_the_shortcut_finds_a_game_whose_row_is_elsewhere(fw):
    g = CardGame(fw, snake=b'name=Snake\ngame=1\nrow=library\n', tools=b'name=Tools\nrow=games\nhidden=1\n')
    opened = fw.fn('addon_open_app', C.c_int, C.c_char_p)
    assert opened(b'tools') == -1 and opened(b'nothere') == -1 and not g.on()  # hidden, or no such app
    assert opened(b'snake') == 0 and g.on() == g.PID


@pytest.mark.parametrize('manifest, owner, drops', [(b'name=Snake\ngame=1\n', APP_UID, True), (b'name=Snake\ngame=1\nroot=1\n', APP_UID, False),
                                                    (b'name=Snake\ngame=1\n', 0, False)])  # the card not mounted for the apps' uid: root, as an app's run
def test_a_games_child_drops_root_after_closing_demos_files_unless_root_1(fw, manifest, owner, drops):
    g = CardGame(fw, snake=manifest)
    g.world.owner[b'/mnt/mmc'] = owner
    g.world.dirs[b'/dev/snd'] = [b'.', b'..', *SND]
    fw.mock('fw_fork', lambda *_: 0)
    made = syscalls(fw)
    g.start()
    calls = fw.calls()
    order = [n for n, _ in calls]
    fork, execl = order.index('fw_fork'), order.index('fw_execl')
    assert made == (DROP if drops else []) and 'cf_syscall' not in order[:fork] + order[execl:]
    assert not drops or max(i for i in range(fork, execl) if order[i] == 'fw_close') < order.index('cf_syscall', fork)


def test_a_game_runs_over_the_screen_taking_the_wheels_raw_travel(fw):
    g = CardGame(fw)
    travel = fw.var('wheel_travel', C.c_int)
    travel.value = 25  # the menu's spin before it
    assert g.on() == 0 and g.start() == 1 and g.on() == g.PID
    assert fw.var('wheel_raw', C.c_int).value == 1 and travel.value == 0
    assert g.start() == 0 and len(fw.calls('fw_fork')) == 1  # one at a time
    g.key(KEY_DOWN, CENTRE)
    assert g.sent == [(SNAKE_SOCK, b'k d 218')]


def test_the_child_runs_the_game_first_for_the_oom_killer_and_with_none_of_demos_files(fw):
    g = CardGame(fw)
    fw.mock('fw_fork', lambda *_: 0)
    fw.mock('fw_open', lambda *_: 5)
    env = []
    fw.mock('fw_setenv', lambda name, value, over, *_: env.append((C.string_at(name), C.string_at(value), over)) or 0)
    g.start()
    calls = fw.calls()
    order = [n for n, _ in calls]
    opened, wrote = fw.calls('fw_open')[0][1], fw.calls('fw_write')[0][1]
    assert C.string_at(opened[0]) == b'/proc/self/oom_score_adj' and wrote[0] == 5 and C.string_at(wrote[1], wrote[2]) == b'1000'
    execl = order.index('fw_execl')
    closed = [a[0] for n, a in calls[:execl] if n == 'fw_close']
    assert closed == [5, *range(3, 1024)]
    binary = b'/mnt/mmc/.snake/q2-snake'
    assert [C.string_at(p) if p else p for p in calls[execl][1][:3]] == [binary, binary, 0]
    assert order[execl + 1] == 'child_exit' and calls[execl + 1][1][0] == 127  # its exec failed
    assert env[0] == (b'Q2_APP_DIR', b'/mnt/mmc/.snake', 1)
    (name, value, over), = env[1:]  # the child's own, after demo's files: the theme's pop-up (test_games)
    assert order.index('fw_setenv') == execl - 2 and name == b'Q2_POPUP' and over == 1
    assert value.split()[0] in (b'minimal', b'modern', b'classic') and len(value.split()) in (7, 71)


def test_a_game_off_the_card_says_so(fw):
    g = CardGame(fw)
    del g.world.files[b'/mnt/mmc/.snake/q2-snake']
    assert g.start() == 0 and g.toasts == [b"It isn't on the card"] and not fw.calls('fw_fork')


@pytest.mark.parametrize('repo, waits', [(b'me/snake', 1), (b'me/other', 0)])  # the App Store's job is this game, or another app
def test_a_game_the_app_store_is_replacing_waits_for_it(fw, repo, waits):
    g = CardGame(fw)
    shelf(fw, repo)
    sh = fw.var('netupdate__sh', Sh)
    sh.running, sh.job, sh.app = 1, JOB_INSTALL, 0  # installing app 0
    assert g.start() == 1 - waits and g.toasts == [b'Wait until the App Store finishes'] * waits and len(fw.calls('fw_fork')) == 1 - waits
    if waits:
        sh.running = 0
        assert g.start() == 1


def test_a_fork_that_fails_runs_nothing(fw):
    g = CardGame(fw)
    fw.mock('fw_fork', lambda *_: -1)
    assert g.start() == 0 and g.on() == 0 and fw.var('wheel_raw', C.c_int).value == 0


@pytest.mark.parametrize('type,code,sent', [
    (KEY_DOWN, RETURN, b'k d 170'), (KEY_UP, RETURN, b'k u 170'), (KEY_DOWN, CENTRE, b'k d 218'), (KEY_UP, CENTRE, b'k u 218'),
    (KEY_LONG, CENTRE, None), (KEY_LONG, RETURN, None),
])
def test_keys_reach_the_game_by_awtks_codes(fw, type, code, sent):
    g = CardGame(fw)
    g.start()
    assert g.key(type, code) == 1 and g.sent == ([(SNAKE_SOCK, sent)] if sent else [])


@pytest.mark.parametrize('type,what', [(0xff, b'd'), (0x100, b'd'), (0x101, b'm'), (0x102, b'm'), (0x103, b'u'), (0x104, b'u'), (0x107, b'u')])
def test_touches_reach_the_game_in_the_landscape_views_pixels(fw, type, what):
    g = CardGame(fw)
    g.start()
    # the view is the panel turned anticlockwise: the panel's top left (0, 0) is its bottom left (0, 319)
    assert g.touch(type, 0, 0) == 1 and g.touch(type, 319, 374) == 1 and g.touch(type, 10, 200) == 1
    assert g.sent == [(SNAKE_SOCK, b't %s %s' % (what, xy)) for xy in (b'0 319', b'374 0', b'200 309')]


def test_other_events_are_the_games_but_say_nothing(fw):
    g = CardGame(fw)
    g.start()
    assert g.event(0x105, 1, 2) == 1 and g.event(O['EVT_CLICK'], 1, 2) == 1 and g.sent == []


@pytest.mark.parametrize('code', [O['KEY_PLAY'], O['KEY_BACK_BTN'], O['KEY_FWD_BTN']])
@pytest.mark.parametrize('type', [KEY_DOWN, KEY_UP, KEY_LONG])
def test_play_and_the_side_buttons_stay_the_musics(fw, code, type):
    g = CardGame(fw)
    g.start()
    assert g.key(type, code) == 0 and g.sent == []


def test_with_no_game_running_input_is_stocks(fw):
    g = CardGame(fw)
    running_ = fw.fn('addon_game_input', C.c_int, C.c_void_p)
    assert g.key(KEY_DOWN, RETURN) == 0 and g.touch(0xff, 1, 1) == 0 and running_(None) == 0 and g.sent == []
    g.start()
    assert running_(None) == 1


def held(g):
    """Return held on a running game, from an odd ms (| 1 stamps it as it is), until its TERM: that ms."""
    g.start()
    g.world.ms = 1001
    g.key(KEY_DOWN, RETURN)
    g.key(KEY_DOWN, RETURN)  # its repeat: not a new press
    g.poll(699)
    assert g.kills() == []
    g.poll(1)
    assert g.kills() == [(4242, 15)]
    return g.world.ms


@pytest.mark.parametrize('quit_file', [False, True])  # a quit file is a gameview game's say over the hold: no say of this game's
def test_return_held_ends_the_game_and_its_long_press_and_release_are_dropped(fw, quit_file):
    g = CardGame(fw)
    if quit_file:
        g.world.files[b'/tmp/q2-snake.quit'] = b''
    held(g)
    assert g.key(KEY_LONG, RETURN) == 1 and g.key(KEY_UP, RETURN) == 1
    assert g.sent == [(SNAKE_SOCK, b'k d 170')] * 2  # neither sent: the game was told to end
    assert g.key(KEY_DOWN, RETURN) == 1 and g.sent[-1] == (SNAKE_SOCK, b'k d 170')  # still running: the next is its


@pytest.mark.parametrize('x', [RETURN, O['KEY_PLAY'], O['KEY_BACK_BTN'], O['KEY_FWD_BTN']])
def test_a_touch_whose_x_is_a_key_s_code_is_still_a_touch(fw, x):
    """A touch's x sits where a key's code does (EVENT_KEY is EVENT_X). With Return eaten (held to end the game, the
    game still there) a finger at x 170 is the game's all the same, and so is one at Play's or a side button's code."""
    g = CardGame(fw)
    held(g)
    n = len(g.sent)
    assert g.touch(0xff, x, 0) == 1 and g.touch(0x103, x, 0) == 1
    assert g.sent[n:] == [(SNAKE_SOCK, b't d 0 %d' % (319 - x)), (SNAKE_SOCK, b't u 0 %d' % (319 - x))]


def test_an_eaten_return_s_release_frees_return_alone(fw):
    """Centre's press, while Return is eaten and still down, goes to the game; its release, after the game has ended, is
    eaten as any key down at its end is: Return's release between the two has not cleared it. Its own release is no
    page's, and its next press stock's."""
    g = CardGame(fw)
    held(g)
    n = len(g.sent)
    assert g.key(KEY_DOWN, CENTRE) == 1 and g.sent[n:] == [(SNAKE_SOCK, b'k d %d' % CENTRE)]  # the game's: never eaten
    assert g.key(KEY_UP, RETURN) == 1
    g.finish()
    assert g.on() == 0 and g.key(KEY_UP, CENTRE) == 1 and g.key(KEY_DOWN, CENTRE) == 0 and g.key(KEY_DOWN, RETURN) == 0


def test_play_stays_now_playing_s_while_return_is_eaten(fw):
    """Only Return's and Centre's events are a game's buttons: Play's go on to stock while an eaten Return is down."""
    g = CardGame(fw)
    held(g)
    assert g.key(KEY_DOWN, O['KEY_PLAY']) == 0 and g.key(KEY_UP, O['KEY_PLAY']) == 0


def test_the_held_returns_release_after_the_game_has_gone_stays_out_of_stocks_games(fw):
    g = CardGame(fw)
    held(g)
    g.finish()
    assert g.on() == 0 and g.key(KEY_UP, RETURN) == 1 and g.key(KEY_DOWN, RETURN) == 0


def test_a_game_still_there_three_seconds_after_its_term_is_killed(fw):
    g = CardGame(fw)
    term = held(g)
    g.poll(2999)
    assert g.kills() == [(4242, 15)] and g.world.ms == term + 2999
    g.poll(1)
    assert g.kills() == [(4242, 15), (4242, 9)]


GAME_KILL_MS = int(host.tools_build.need(re.search(r'^#define GAME_KILL_MS (\d+)', (host.ROOT/'patch/addon.c').read_text(), re.M), 'No GAME_KILL_MS')[1])


def test_a_game_told_to_end_twice_is_termed_once_and_killed_its_grace_after_the_first(fw):
    """game_end once its TERM is sent changes nothing: the KILL still comes GAME_KILL_MS after that TERM."""
    g = CardGame(fw)
    term = held(g)
    g.poll(1000)
    fw.fn('addon__game_end', None)()  # asked again before the kill
    assert g.kills() == [(4242, 15)]
    g.poll(GAME_KILL_MS - 1001)
    assert g.kills() == [(4242, 15)] and g.world.ms == term + GAME_KILL_MS - 1
    g.poll(1)
    assert g.kills() == [(4242, 15), (4242, 9)]


def test_a_game_that_outlives_its_kill_is_killed_again_its_grace_on(fw):
    """KILLed as often as it takes: a game still there GAME_KILL_MS after its KILL gets another, and none before."""
    g = CardGame(fw)
    held(g)
    g.poll(GAME_KILL_MS + 1)  # a pass a ms after the grace
    assert g.kills() == [(4242, 15), (4242, 9)]
    g.poll(16)
    assert g.kills() == [(4242, 15), (4242, 9)]
    g.poll(GAME_KILL_MS)
    assert g.kills() == [(4242, 15), (4242, 9), (4242, 9)]


def test_a_game_started_after_one_told_to_end_is_not_killed_for_it(fw):
    """A game's start clears the time of the last one's TERM: three seconds on from it, nothing is killed."""
    g = CardGame(fw)
    held(g)
    g.finish()
    assert g.on() == 0
    g.exited = False
    assert g.start() == 1
    g.poll(3000)
    assert g.kills() == [(4242, 15)] and g.on() == g.PID


def test_the_wheels_travel_reaches_the_game_once_a_pass(fw):
    g = CardGame(fw)
    g.start()
    travel = fw.var('wheel_travel', C.c_int)
    travel.value = -37
    g.poll()
    assert g.sent == [(SNAKE_SOCK, b'w -37')] and travel.value == 0
    g.poll()
    assert len(g.sent) == 1


def test_a_game_left_idle_two_minutes_is_ended(fw):
    g = CardGame(fw)
    g.start()
    g.poll(119999)
    g.key(KEY_DOWN, CENTRE)  # input: idle from here
    g.poll(119999)
    assert g.kills() == []
    g.poll(1)
    assert g.kills() == [(4242, 15)]


def test_the_wheel_s_travel_is_input_for_the_idle_count(fw):
    """GAME_IDLE_MS, two minutes, counts from the last travel sent to the game, as from a key."""
    g = CardGame(fw)
    g.start()
    g.poll(119999)
    fw.var('wheel_travel', C.c_int).value = 3
    g.poll(1)
    g.poll(119999)
    assert g.kills() == []
    g.poll(1)
    assert g.kills() == [(4242, 15)]


@pytest.mark.parametrize('manifest, count, ended', [(b'name=Snake\ngame=1\naudio=1\n', 0, []), (b'name=Snake\ngame=1\n', 7, [(4242, 15)])])
def test_a_game_with_the_sound_keeps_the_dac_on_and_its_idle_end_is_its_own(fw, manifest, count, ended):
    """With the sound (audio=1) each pass sets a positive count to 0, so the DAC stays on, and two idle minutes end
    nothing: that quit is the game's own. A game without the sound leaves the count, and is ended then."""
    g = CardGame(fw, snake=manifest)
    g.start()
    dac = fw.var('fw_ctx_g_dacoff_time', C.c_int)
    dac.value = 7  # stock's count, started
    g.poll()
    assert dac.value == count
    g.poll(120000)
    assert g.kills() == ended


SEEN_FILE = b'/tmp/q2-addon.seen'


@pytest.mark.parametrize('ago', [30, 119])  # used half a minute ago; a second under the two minutes
def test_an_apps_seen_file_touched_in_the_last_two_minutes_counts_as_input(fw, ago):
    g = CardGame(fw)
    g.start()
    g.world.files[SEEN_FILE] = b''
    g.world.mtime[SEEN_FILE] = g.world.now - ago  # a controller another app reads
    g.poll(120000)
    assert g.kills() == []
    g.world.now += 120 - ago  # the app stopped touching it: idle from the touch, two minutes after it
    g.poll((120 - ago) * 1000 - 1)
    assert g.kills() == []
    g.poll(1)
    assert g.kills() == [(4242, 15)]


def test_the_seen_file_is_statted_with_the_q2_s_stat_version(fw):
    """Every __xstat in patch/ passes 3; another value counts no touch."""
    STAT_VER = 3
    g = CardGame(fw)
    stat = g.world.stat
    fw.mock('fw___xstat', lambda version, path, info, *_: stat(version, path, info) if version == STAT_VER else -1)
    g.start()
    g.world.files[SEEN_FILE] = b''
    g.world.mtime[SEEN_FILE] = g.world.now - 30
    g.poll(120000)
    assert g.kills() == []


@pytest.mark.parametrize('ago', [120, 200, -5])  # as old as the idle time, older, ahead of the clock
def test_a_seen_file_not_touched_lately_is_no_input(fw, ago):
    g = CardGame(fw)
    g.start()
    g.world.files[SEEN_FILE] = b''
    g.world.mtime[SEEN_FILE] = g.world.now - ago
    g.poll(120000)
    assert g.kills() == [(4242, 15)]


def test_smart_awake_keeps_an_idle_game(fw):
    Config(fw, KEEPLIT=b'1')
    g = CardGame(fw)
    g.start()
    g.poll(120000)
    g.poll(120000)
    assert g.kills() == [] and g.on() == g.PID


def test_a_game_s_input_socket_is_a_unix_datagram_one(fw):
    AF_UNIX, SOCK_DGRAM = 1, 1  # MIPS numbering (asm/socket.h): SOCK_DGRAM is 2 on x86
    g = CardGame(fw)
    made = []
    fw.mock('fw_socket', lambda domain, kind, protocol, *_: made.append((domain, kind, protocol)) or 9)
    g.start()
    assert made == [(AF_UNIX, SOCK_DGRAM, 0)]


def test_the_seen_file_is_statted_once_each_idle_time(fw):
    """One __xstat of the seen file each GAME_IDLE_MS: kept awake, it is statted again a whole idle time on."""
    Config(fw, KEEPLIT=b'1')
    g = CardGame(fw)
    g.start()
    paths = []
    def stat(version, path, info, *_):
        paths.append(C.string_at(path))  # an app lookup can pass a temporary buffer
        return g.world.stat(version, path, info)
    fw.mock('fw___xstat', stat)
    looks = lambda: paths.count(SEEN_FILE)
    g.poll(120000)
    assert looks() == 1
    g.poll(16)
    g.poll(16)
    assert looks() == 1
    g.poll(120000)
    assert looks() == 2 and g.kills() == []


@pytest.mark.parametrize('status,toast', [(0, []), (127 << 8, [b"It couldn't start"]), (9, [])])
def test_a_game_that_has_gone_gives_the_screen_back(fw, status, toast):
    g = CardGame(fw)
    g.start()
    g.exited, g.status = True, status
    g.poll()
    assert g.on() == 0 and fw.var('wheel_raw', C.c_int).value == 0 and fw.calls('fw_close')[-1][1][0] == 9
    assert len(fw.calls('widget_invalidate_force')) == 1 and g.toasts == toast  # its exec failed: the child's 127
    assert g.key(KEY_DOWN, RETURN) == 0  # input is stock's again


def test_the_screen_and_standby_stay_on_while_a_game_runs(fw):
    g = CardGame(fw)
    g.start()
    g.poll()
    assert [c[1][:3] for c in fw.calls('reset_poweroptions_timer')] == [(1, 1, 1)]
    g.finish()
    g.poll()
    assert len(fw.calls('reset_poweroptions_timer')) == 1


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


def line_end(fw, s):
    buf = block(fw, s)
    next_ = fw.fn('line_end', C.c_void_p, C.c_void_p)(buf)
    return C.string_at(buf), next_ - buf


@pytest.mark.parametrize('s,line,at', [
    (b'a\nb', b'a', 2), (b'a\r\nb', b'a', 3), (b'a', b'a', 1), (b'a\r', b'a', 2), (b'', b'', 0), (b'\n', b'', 1), (b'\r', b'', 1), (b'\r\n', b'', 2),
    (b'a\r\r\nb', b'a\r', 4), (b'a\rb\nc', b'a\rb', 4), (b'\n\nb', b'', 1),
])
def test_a_lines_end(fw, s, line, at):
    assert line_end(fw, s) == (line, at)


def libup(fw):
    return fw.var('addon_library__libup', Libup)


class Requests:
    def __init__(self, fw, *playlists):
        self.fw = fw
        self.world = World(fw, {b'/tmp/mmc_add': b''})
        for name in playlists:
            self.world.files[(LIB_DIR + name).encode()] = b''

    def take(self, raw, app=b'foo'):
        if raw is None:
            self.world.files.pop(b'/tmp/q2-%s.library' % app, None)
        else:
            self.world.files[b'/tmp/q2-%s.library' % app] = raw
        self.fw.fn('addon_library__library_take', None, C.c_char_p)(app)

    def answer(self, app=b'foo'):
        return self.world.files.get(b'/tmp/q2-%s.library.done' % app)

    def files(self):
        out, p = [], libup(self.fw).list
        while C.string_at(p):
            s = C.string_at(p)
            out.append(s)
            p += len(s) + 1
        return out


PL = LIB_DIR + 'a.m3u'


def test_a_scan_is_taken(fw):
    q = Requests(fw)
    q.take(b'7\nscan\n')
    up = libup(fw)
    assert up.seq == b'7' and up.state == L_WAIT and up.scan == 1 and up.done == b'/tmp/q2-foo.library.done'
    assert up.taken[0].id == b'foo' and up.taken[0].seq == b'7' and q.answer() is None


def test_files_move_to_the_list_with_their_ops(fw):
    q = Requests(fw, 'a.m3u', 'b.M3U')
    q.take(f'7\r\nimport {PL}\r\nadd {LIB_DIR}b.M3U\r\n'.encode())
    assert libup(fw).state == L_IMPORT and libup(fw).scan == 0 and q.files() == [b'ia.m3u', b'ab.M3U']


def test_a_scan_with_files_scans_first(fw):
    q = Requests(fw, 'a.m3u')
    q.take(f'7\nimport {PL}\nscan\n'.encode())
    assert libup(fw).state == L_WAIT and q.files() == [b'ia.m3u']


def test_a_seq_alone_is_answered_at_once(fw):
    q = Requests(fw)
    q.take(b'7\n')
    assert q.answer() == b'7 ok\n' and libup(fw).state == L_IDLE


def test_a_seq_with_no_newline(fw):
    q = Requests(fw)
    q.take(b'7')
    assert q.answer() == b'7 ok\n'


@pytest.mark.parametrize('line,why', [
    ('fetch', 'Unknown request: fetch'),
    ('import ', f'Not a playlist in /mnt/mmc/_explaylist_data: '),
    ('import /mnt/mmc/a.m3u', 'Not a playlist in /mnt/mmc/_explaylist_data: /mnt/mmc/a.m3u'),
    (f'import {LIB_DIR}sub/a.m3u', f'Not a playlist in /mnt/mmc/_explaylist_data: {LIB_DIR}sub/a.m3u'),
    (f'add {LIB_DIR}.m3u', f'Not a playlist in /mnt/mmc/_explaylist_data: {LIB_DIR}.m3u'),
    (f'add {LIB_DIR}a.txt', f'Not a playlist in /mnt/mmc/_explaylist_data: {LIB_DIR}a.txt'),
    (f'add {LIB_DIR}../a.m3u', f'Not a playlist in /mnt/mmc/_explaylist_data: {LIB_DIR}../a.m3u'),
    (f'import {LIB_DIR}gone.m3u', f'Not found: {LIB_DIR}gone.m3u'),
])
def test_any_bad_line_is_the_answer_and_nothing_runs(fw, line, why):
    q = Requests(fw, 'a.m3u')
    q.take(f'7\nscan\nimport {PL}\n{line}\n'.encode())
    assert q.answer() == f'7 error {why}\n'.encode() and libup(fw).state == L_IDLE


def test_the_longest_playlist_name_and_one_past_it(fw):
    q = Requests(fw, 'n' * 63 + '.m3u')
    q.take(f'7\nimport {LIB_DIR}{"n" * 63}.m3u\n'.encode())
    assert libup(fw).state == L_IMPORT and q.files() == [b'i' + b'n' * 63 + b'.m3u']
    libup(fw).state = L_IDLE
    q.take(f'8\nimport {LIB_DIR}{"n" * 64}.m3u\n'.encode())
    assert q.answer() == b'8 error Name too long: ' + b'n' * 64 + b'\n'


def test_no_card_is_the_answer(fw):
    q = Requests(fw)
    del q.world.files[b'/tmp/mmc_add']
    q.take(b'7\nscan\n')
    assert q.answer() == b'7 error No memory card\n'


def test_a_request_too_long(fw):
    q = Requests(fw)
    q.take(b'7\n' + b'#' * (LIB_MAX - 4))
    assert q.answer() == b'7 error Request too long\n'


def test_the_longest_request_is_read(fw):
    q = Requests(fw)
    q.take(b'7\nscan' + b'\n' * (LIB_MAX - 9))
    assert libup(fw).state == L_WAIT


def test_a_seq_is_taken_once(fw):
    q = Requests(fw)
    q.take(b'7\n')
    q.world.files.pop(b'/tmp/q2-foo.library.done')
    q.take(b'7\n')
    assert q.answer() is None


def test_a_seq_answered_before_a_restart_is_not_run_again(fw):
    q = Requests(fw)
    q.world.files[b'/tmp/q2-foo.library.done'] = b'7 ok\n'
    q.take(b'7\nscan\n')
    assert libup(fw).state == L_IDLE and libup(fw).taken[0].seq == b'7'


def test_a_longer_seq_is_not_the_one_answered(fw):
    q = Requests(fw)
    q.world.files[b'/tmp/q2-foo.library.done'] = b'77 ok\n'
    q.take(b'7\nscan\n')
    assert libup(fw).state == L_WAIT


def test_the_longest_seq_and_one_past_it(fw):
    q = Requests(fw)
    q.take(b'a' * 23 + b'\nscan\n')
    assert libup(fw).seq == b'a' * 23
    libup(fw).state = L_IDLE
    q.take(b'b' * 24 + b'\nscan\n')
    assert q.answer() == b'b' * 24 + b' error Seq too long\n' and libup(fw).state == L_IDLE


def test_a_refusal_is_written_once(fw):
    q = Requests(fw)
    q.take(b'\nscan\n')
    assert q.answer() == b' error Missing seq\n'
    renames = len(q.world.of('rename'))
    q.take(b'\nscan\n')
    assert len(q.world.of('rename')) == renames


def test_a_long_first_line_is_refused_whole(fw):
    q = Requests(fw)
    q.take(b'x' * 500 + b'\n')
    assert q.answer() == b'x' * 62 + b' error Seq too long\n'  # the head read's 64 bytes, less state_read's two


def test_a_file_replaced_between_the_reads_waits_for_the_next_poll(fw):
    q = Requests(fw)
    world = q.world
    world.files[b'/tmp/q2-foo.library'] = b'7\nscan\n'
    original = world.fread
    reads = []
    def fread(buf, size, n, f, *_):
        reads.append(n)
        if n > 100 and world.names[f] == b'/tmp/q2-foo.library':  # the whole file's read: it has moved on
            world.files[b'/tmp/q2-foo.library'] = b'8\nscan\n'
        return original(buf, size, n, f)
    fw.mock('fw_fread', fread)
    fw.fn('addon_library__library_take', None, C.c_char_p)(b'foo')
    assert libup(fw).state == L_IDLE and libup(fw).taken[0].seq == b'' and q.answer() is None


def test_no_request_no_answer(fw):
    q = Requests(fw)
    q.take(None)
    assert q.answer() is None and libup(fw).done == b''


def test_each_app_keeps_its_own_seq(fw):
    q = Requests(fw)
    q.take(b'7\n', b'one')
    q.take(b'7\n', b'two')
    assert q.answer(b'one') == q.answer(b'two') == b'7 ok\n'
    assert [libup(fw).taken[i].id for i in range(2)] == [b'one', b'two']


def test_more_apps_than_slots_are_left_alone(fw):
    q = Requests(fw)
    for i in range(APPS_MAX):
        q.take(b'7\n', b'a%d' % i)
    q.take(b'7\n', b'late')
    assert q.answer(b'late') is None


def done(fw, why=None):
    fw.fn('addon_library__library_done', None, C.c_char_p)(why)


def listing(fw, q, raw):
    """A request's list as library_parse left it, made by hand; the buffer library_take allocates."""
    up = libup(fw)
    up.list = block(fw, size=LIB_MAX + LIB_MAX + LIB_MAX // 8)
    C.memmove(up.list, raw, len(raw))
    up.seq, up.done, up.state = b'7', b'/tmp/q2-foo.library.done', L_IMPORT


def test_the_answer_names_each_add_left_alone(fw):
    q = Requests(fw)
    listing(fw, q, b'ia.m3u\0eb.m3u\0ec.m3u\0\0')
    done(fw)
    assert q.answer() == f'7 ok\nexists {LIB_DIR}b.m3u\nexists {LIB_DIR}c.m3u\n'.encode() and libup(fw).state == L_IDLE


def test_an_error_has_no_exists_lines_of_its_own_but_keeps_them(fw):
    q = Requests(fw)
    listing(fw, q, b'eb.m3u\0\0')
    done(fw, b'Bad')
    assert q.answer() == f'7 error Bad\nexists {LIB_DIR}b.m3u\n'.encode()


def test_the_largest_answer_fits_its_buffer(fw):
    q = Requests(fw)
    count = LIB_MAX // 36  # each add's line is 36 bytes at least
    listing(fw, q, b'ex.m3u\0' * count + b'\0')
    done(fw)
    assert q.answer().count(b'\n') == count + 1


def test_a_write_that_fails_says_so_alone(fw):
    q = Requests(fw)
    listing(fw, q, b'eb.m3u\0\0')
    writes = []
    def fail_first(name):
        writes.append(name)
        return len(writes) == 1
    q.world.fail_write = fail_first
    done(fw)
    assert q.answer() == b"7 error Couldn't write the answer\n"


def test_no_answer_at_all_cleans_up(fw):
    q = Requests(fw)
    listing(fw, q, b'\0')
    q.world.fail_write = lambda name: True
    done(fw)
    assert q.answer() is None and (b'/tmp/q2-library.tmp',) in q.world.of('unlink') and libup(fw).state == L_IDLE


def test_adds_with_no_playlist_of_their_name_are_imported(fw):
    q = Requests(fw)
    listing(fw, q, b'aa.m3u\0ib.m3u\0\0')
    assert fw.fn('addon_library__library_adds', C.c_int)() == 1 and q.files() == [b'ia.m3u', b'ib.m3u']


def test_nothing_to_import(fw):
    q = Requests(fw)
    listing(fw, q, b'eb.m3u\0\0')
    assert fw.fn('addon_library__library_adds', C.c_int)() == 0


def test_an_imported_file_with_no_playlist_is_named_without_its_extension(fw):
    q = Requests(fw)
    listing(fw, q, b'ea.m3u\0ibig one.m3u\0\0')
    why = block(fw, size=300)
    assert fw.fn('addon_library__library_missing', C.c_char_p, C.c_void_p, C.c_uint)(why, 300) == b"Couldn't import big one"


def test_a_list_with_nothing_imported_misses_nothing(fw):
    q = Requests(fw)
    listing(fw, q, b'ea.m3u\0\0')
    assert fw.fn('addon_library__library_missing', C.c_char_p, C.c_void_p, C.c_uint)(block(fw, size=300), 300) is None


def test_the_import_sees_only_the_files_it_named(fw):
    q = Requests(fw)
    listing(fw, q, b'ia.m3u\0eb.m3u\0\0')
    up = libup(fw)
    up.only = up.list
    named = fw.fn('addon_library__listed', C.c_int, C.c_char_p)
    assert named(f'{LIB_DIR}a.m3u'.encode()) == 1
    assert named(f'{LIB_DIR}b.m3u'.encode()) == 0     # left alone
    assert named(f'{LIB_DIR}c.m3u'.encode()) == 0
    assert named(b'/mnt/mmc/a.m3u') == 0


def test_stocks_own_import_gets_the_whole_folder(fw):
    World(fw)
    fw.mock('toolsGetDirectoryM3u8', lambda *_: 5)
    assert fw.fn('addon_m3u_dir', C.c_int, C.c_char_p, C.c_void_p)(b'/x', None) == 5


def test_hostile_requests(fw):
    q = Requests(fw, 'a.m3u')
    samples = [f'7\r\nscan\nimport {PL}\nadd {PL}\n'.encode(), f'8\nadd {LIB_DIR}{"n" * 80}.m3u\nimport {LIB_DIR}x/y\n'.encode()]
    for k, raw in enumerate(hostile(46, samples, 800, b'\n\r /.\xff', 120, b'\n')):
        libup(fw).state = L_IDLE
        q.world.names.clear()
        q.take(raw)
        if libup(fw).state != L_IDLE:
            for f in q.files():
                assert f[:1] in (b'a', b'i') and f[1:].lower().endswith(b'.m3u') and b'/' not in f and len(f) <= 1 + 63 + 4
    assert libup(fw).list


class Library:
    """A card app's library request run by addon_poll's passes: its file in /tmp; the windows open (the window
    manager's children, the status bar among them); stock's scan dialog, whose own loop polls while the scan
    runs; the database's playlists, which Playlists' list (p_deque_playlist) holds only once Library → Playlists
    has loaded it (load_localclass_list 0xf00b), empty before; and stock's Import Playlists, whose listing of
    LIB_DIR is addon_m3u_dir's, which replaces or creates a playlist named after each file it imports, stopping
    at a create that fails, and reloads the list."""
    def __init__(self, fw, *exports, playlists=(), windows=(b'home_page',), **apps):
        self.fw, self.keep = fw, []
        self.world = card(fw, **(apps or {'foo': b'name=Foo\n'}))
        self.world.files[b'/tmp/mmc_add'] = b''  # the card is in
        self.exports = [e.encode() for e in exports]
        for name in self.exports:
            self.world.files[LIB_DIR.encode() + name] = b''
        scan(fw)
        self.deques = Deques(fw)
        self.stored = list(playlists)
        self.playlists, self.shown = self.deques.new(), self.deques.new()
        fw.var('fw_ctx_p_deque_playlist', C.c_uint).value = self.playlists
        fw.var('fw_ctx_p_deque_showlist', C.c_uint).value = self.shown
        fw.mock('stock_localclass_trampoline', self.load)
        self.bar = text(b'status_bar')
        fw.var('fw_ctx_system_bar', C.c_void_p).value = C.addressof(self.bar)
        self.show(*windows)
        fw.mock('widget_count_children', lambda *_: len(self.open))
        fw.mock('widget_get_child', lambda wm, i, *_: C.addressof(self.open[i]))
        fw.mock('widget_get_prop_str', lambda w, key, default, *_: w)  # a window here is its name
        self.scans, self.toasts, self.imports, self.scanning = 0, [], [], False
        self.dialog, self.lingers, self.result, self.refused = True, False, 0, set()
        fw.mock('navigator_to_with_context', self.navigate)
        fw.mock('navigator_window_is_exist', lambda name, *_: self.scanning and C.string_at(name) == b'updatemusic_dialog')
        fw.mock('toolsGetDirectoryM3u8', self.listing)
        fw.mock('importPlayList', self.import_)

    def record(self, offset, value):
        chars, r = C.create_string_buffer(value), C.create_string_buffer(0x60)
        struct.pack_into('<Q', r, offset, C.addressof(chars))
        self.keep += [chars, r]
        return C.addressof(r)

    def reload(self):
        self.deques[self.playlists][:] = [self.record(REC_NAME, name) for name in self.stored]

    def load(self, cls, *_):
        """Stock's load_localclass_list: Playlists' (0xf00b) reads the database's into p_deque_playlist and
        shows them."""
        if cls != 0xf00b:
            return 0
        self.reload()
        self.deques[self.shown][:] = self.deques[self.playlists]
        return len(self.stored)

    def show(self, *windows):
        self.open = [self.bar, *(text(w) for w in windows)]

    def navigate(self, name, ctx, *_):
        name = C.string_at(name)
        if name == b'dialog/updatemusic_dialog':  # its own loop until the scan is over
            self.scans += 1
            self.scanning = self.dialog
            self.poll()
            self.poll()
            self.scanning = self.dialog and self.lingers
        elif name == b'dialog/msginfo_dialog':  # a toast, whose dialog runs a loop of its own too
            self.toasts.append(C.string_at(ctx + 8))
            self.poll()

    def listing(self, folder, dq, *_):
        assert C.string_at(folder) == LIB_DIR.encode()
        self.deques[dq][:] = [self.record(REC_PATH, LIB_DIR.encode() + e) for e in self.exports]
        return len(self.exports)

    def import_(self, *_):
        listed = self.deques.new()
        n = self.fw.fn('addon_m3u_dir', C.c_int, C.c_char_p, C.c_void_p)(LIB_DIR.encode(), listed)
        names = [string_at(r, REC_PATH)[len(LIB_DIR):] for r in self.deques[listed]]
        assert n == len(names)
        self.imports.append(names)
        for name in names:
            if name in self.refused:  # a failed create stops stock, which returns as if done
                break
            self.stored = [s for s in self.stored if s != name[:-4]] + [name[:-4]]  # a same-named one replaced
        self.reload()
        return self.result

    def request(self, raw, app=b'foo'):
        self.world.files[b'/tmp/q2-%s.library' % app] = raw

    def answer(self, app=b'foo'):
        return self.world.files.get(b'/tmp/q2-%s.library.done' % app)

    def poll(self):
        addon_poll(self.fw, self.world)


def test_an_apps_request_scans_then_imports_what_it_names_and_answers(fw):
    lib = Library(fw, 'mine.m3u', 'a.m3u', 'c.m3u', 'b.m3u', playlists=[b'c'])
    lib.request(f'7\nscan\nimport {LIB_DIR}a.m3u\nadd {LIB_DIR}b.m3u\nadd {LIB_DIR}c.m3u\n'.encode())
    lib.poll()
    assert lib.scans == 1 and lib.imports == [] and lib.answer() is None
    lib.poll()
    # what it named, but not an add whose playlist is there already, nor the user's own export beside them
    assert lib.imports == [[b'a.m3u', b'b.m3u']] and not libup(fw).only
    assert not fw.calls('fw__deque_push_back') and not fw.calls('fw_deque_assign')
    assert lib.answer() == f'7 ok\nexists {LIB_DIR}c.m3u\n'.encode() and lib.toasts == [b'Playlists updated']
    lib.poll()
    assert lib.scans == 1 and len(lib.imports) == 1 and libup(fw).state == L_IDLE  # done once


@pytest.mark.parametrize('row', [b'library', b'games'])
def test_an_app_whose_row_is_not_streaming_s_is_asked_for_its_request_too(fw, row):
    lib = Library(fw, 'a.m3u', gone=b'name=Gone\n', foo=b'name=Foo\nrow=%s\n' % row)
    del lib.world.files[b'/mnt/mmc/.gone/q2-gone']  # a slot before it whose app left the card: passed over
    scan(fw)
    assert ap(fw).cnt[0] == 0
    lib.request(f'7\nimport {LIB_DIR}a.m3u\n'.encode())
    lib.poll()
    assert lib.imports == [[b'a.m3u']] and lib.answer() == b'7 ok\n'


def test_playlists_are_loaded_before_the_adds_are_looked_up(fw):
    lib = Library(fw, 'b.m3u', playlists=[b'b'])  # in the database, but Playlists not opened since the boot
    assert lib.deques[lib.playlists] == []
    lib.request(f'7\nadd {LIB_DIR}b.m3u\n'.encode())
    lib.poll()
    assert lib.imports == [] and lib.answer() == f'7 ok\nexists {LIB_DIR}b.m3u\n'.encode()


@pytest.mark.parametrize('window', [b'localmusic_page', b'unknown_page', b''])
def test_a_window_that_may_hold_library_records_holds_the_request(fw, window):
    lib = Library(fw, 'a.m3u', windows=(b'home_page', window, b'playing_page'))
    lib.request(f'7\nscan\nimport {LIB_DIR}a.m3u\n'.encode())
    lib.poll()
    lib.poll()
    assert lib.scans == 0 and lib.answer() is None and libup(fw).state == L_WAIT
    lib.show(b'home_page', b'playing_page', b'addon_page', b'qrcode_page', b'equalizer_page')
    lib.poll()
    lib.poll()
    assert lib.scans == 1 and lib.answer() == b'7 ok\n'


def test_an_import_waits_for_a_window_too(fw):
    lib = Library(fw, 'a.m3u', windows=(b'localmusic_page',))
    lib.request(f'7\nimport {LIB_DIR}a.m3u\n'.encode())
    lib.poll()
    assert libup(fw).state == L_IMPORT and lib.imports == []
    lib.show(b'stream_page')
    lib.poll()
    assert lib.imports == [[b'a.m3u']]


@pytest.mark.parametrize('status,lit,airplay,receiver,holds', [
    (2, 0, 0, 0, 1),  # the player playing
    (3, 1, 0, 0, 1),  # paused under a lit screen: the scan's dialog would stop it, losing its place
    (3, 0, 0, 0, 0),
    (1, 1, 0, 0, 0),  # stopped
    (1, 0, 2, 0, 1),  # AirPlay
    (1, 0, 0, 2, 1),  # the Bluetooth receiver
])
def test_what_plays_holds_the_scan(fw, status, lit, airplay, receiver, holds):
    lib = Library(fw)
    fw.mock('mclGetPlayStatus', lambda *_: status)
    fw.mock('airplayGetFlag', lambda *_: airplay)
    fw.var('g_backlight_status', C.c_ubyte).value = lit
    fw.var('bt__recv_pageflag', C.c_ubyte).value = receiver
    lib.request(b'7\nscan\n')
    lib.poll()
    assert lib.scans == 1 - holds and libup(fw).state == (L_WAIT if holds else L_SCAN)


def test_a_paused_song_under_a_lit_screen_lets_an_import_run(fw):
    lib = Library(fw, 'a.m3u')
    fw.mock('mclGetPlayStatus', lambda *_: 3)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    lib.request(f'7\nimport {LIB_DIR}a.m3u\n'.encode())
    lib.poll()
    assert lib.imports == [[b'a.m3u']]


def test_the_import_waits_for_the_scan_to_be_over(fw):
    lib = Library(fw, 'a.m3u')
    lib.lingers = True  # its thread still running once the dialog is gone
    lib.request(f'7\nscan\nimport {LIB_DIR}a.m3u\n'.encode())
    lib.poll()
    lib.poll()
    assert lib.imports == [] and libup(fw).state == L_SCAN
    lib.scanning = False
    lib.poll()
    assert lib.imports == [[b'a.m3u']] and lib.answer() == b'7 ok\n'


def test_an_import_reads_its_songs_under_the_watchdog_s_long_span(fw, power):
    from test_nav_library_pages import long_span
    lib, seen = Library(fw, 'a.m3u'), []
    asked, listing = long_span(power), lib.listing
    fw.mock('toolsGetDirectoryM3u8', lambda *a: seen.append(asked()) or listing(*a))
    lib.request(f'7\nimport {LIB_DIR}a.m3u\n'.encode())
    lib.poll()
    assert lib.imports == [[b'a.m3u']] and seen == [1]


def test_a_scan_alone_is_answered_once_it_is_over(fw):
    lib = Library(fw)
    lib.request(b'7\nscan\n')
    lib.poll()
    lib.poll()
    assert lib.answer() == b'7 ok\n' and lib.imports == [] and lib.toasts == []


def test_a_scan_never_seen_is_an_error_not_an_ok(fw):
    lib = Library(fw)
    lib.dialog = False  # its dialog never opened
    lib.request(b'7\nscan\n')
    lib.poll()
    lib.poll()
    assert lib.scans == 1 and lib.answer() == b"7 error Couldn't start the scan\n"


def test_a_scan_over_before_the_next_look_is_ok_and_one_that_never_started_is_not(fw, monkeypatch):
    lib = Library(fw)
    monkeypatch.setattr(lib, 'poll', lambda: None)  # stock's dialog is over before a pass comes
    lib.lingers = True  # the scan still shows as the dialog's call returns
    lib.request(b'7\nscan\n')
    addon_poll(fw, lib.world)
    lib.scanning = False
    addon_poll(fw, lib.world)
    assert lib.scans == 1 and lib.answer() == b'7 ok\n'
    lib.dialog = False
    lib.request(b'8\nscan\n')
    addon_poll(fw, lib.world)
    addon_poll(fw, lib.world)
    assert lib.scans == 2 and lib.answer() == b"8 error Couldn't start the scan\n"


def test_a_playlist_stock_didnt_create_is_the_answer(fw):
    lib = Library(fw, 'a.m3u', 'big one.m3u')
    lib.refused.add(b'big one.m3u')  # the 100 playlists' cap, say
    lib.request(f'7\nimport {LIB_DIR}a.m3u\nimport {LIB_DIR}big one.m3u\n'.encode())
    lib.poll()
    assert lib.answer() == b"7 error Couldn't import big one\n" and lib.toasts == [b"Couldn't import big one"]


def test_the_card_gone_during_the_import_is_the_answer(fw):
    lib = Library(fw, 'a.m3u')
    lib.result = -2
    lib.request(f'7\nimport {LIB_DIR}a.m3u\n'.encode())
    lib.poll()
    assert lib.answer() == b'7 error No memory card\n' and lib.toasts == [b'No memory card']


def test_adds_whose_playlists_are_there_import_nothing(fw):
    lib = Library(fw, 'c.m3u', 'd.m3u', playlists=[b'c', b'd'])
    lib.request(f'7\nadd {LIB_DIR}c.m3u\nadd {LIB_DIR}d.m3u\n'.encode())
    lib.poll()
    assert lib.imports == [] and lib.toasts == []
    assert lib.answer() == f'7 ok\nexists {LIB_DIR}c.m3u\nexists {LIB_DIR}d.m3u\n'.encode()


@pytest.mark.parametrize('there', [b'c.m3u', b'c.m', b'cc', b'', b'd'])
def test_an_add_is_left_alone_only_for_a_playlist_of_its_whole_name(fw, there):
    lib = Library(fw, 'c.m3u', playlists=[there])
    lib.request(f'7\nadd {LIB_DIR}c.m3u\n'.encode())
    lib.poll()
    assert lib.imports == [[b'c.m3u']]


def test_requests_are_looked_at_every_half_second(fw):
    lib = Library(fw)
    poll = fw.fn('addon_poll', None)
    lib.request(b'7\n')
    poll()
    assert lib.answer() == b'7 ok\n'
    lib.request(b'8\n')
    lib.world.ms += 499
    poll()
    assert lib.answer() == b'7 ok\n'
    lib.world.ms += 1
    poll()
    assert lib.answer() == b'8 ok\n'


def player_app(fw):
    """A player=1 app on the card, scanned, its loop running (its pid file there), the player stopped."""
    world = card(fw, foo=b'name=Foo\nplayer=1\n')
    scan(fw)
    fw.mock('mclGetPlayStatus', lambda *_: 1)
    foo = ap(fw).a[0]
    world.files[foo.pid] = b'1'
    return world, foo


def test_addon_poll_asks_a_launched_player_app_and_keeps_the_state_for_it(fw):
    """Each pass asks a launched player=1 app's request (addon_player_ask) and keeps /tmp/q2-player for it."""
    world, foo = player_app(fw)
    foo.launched = 1
    world.files[b'/tmp/q2-foo.player'] = b's1\n'
    live = fw.fn('addon_player_live', C.c_int)
    fw.fn('addon_poll', None)()
    assert world.files.get(b'/tmp/q2-foo.player.done') == b's1 ok\n' and b'/tmp/q2-player' in world.files
    assert live() == 1  # a dark pass mid-track keeps its short idle for the requests (ui_loop.c)
    foo.launched = 0
    world.files.pop(foo.pid)  # stopped: its loop gone
    fw.fn('addon_poll', None)()
    assert live() == 0


def test_addon_poll_keeps_the_state_for_a_restarting_player_app_and_asks_it_nothing(fw):
    """Waiting on Retry (its old loop still there) the app keeps its state, but its request waits until it runs."""
    world, foo = player_app(fw)
    foo.restart = 1
    world.files[b'/tmp/q2-foo.player'] = b's1\n'
    fw.fn('addon_poll', None)()
    assert b'/tmp/q2-foo.player.done' not in world.files and b'/tmp/q2-player' in world.files
    assert fw.fn('addon_player_live', C.c_int)() == 1


def test_addon_poll_runs_the_wifi_follower(fw):
    """addon_wifi_poll is polled once per addon_poll pass (addon_wifi.c): the link up starts a wifi=1 app."""
    world = card(fw, vpn=b'name=Tunnel\nwifi=1\n')
    fw.mock('networkGetConnectStatus', lambda *_: 1)
    fw.mock('get_wifisignal', lambda *_: 0)
    poll = fw.fn('addon_poll', None)
    poll()
    world.ms += 500
    poll()
    assert world.of('system').count((b'Q2_APP_DIR=/mnt/mmc/.vpn /bin/sh /mnt/mmc/.vpn/run',)) == 1


def test_addon_poll_takes_a_crashed_run_s_playing_file_away(fw):
    """addon_playing_poll is looked at from addon_poll: at its first look a crashed run's /tmp/q2-playing goes."""
    world = card(fw)
    fw.mock('mclGetPlayStatus', lambda *_: 1)
    world.files[b'/tmp/q2-playing'] = b'/mnt/mmc/old.flac'
    fw.fn('addon_poll', None)()
    assert b'/tmp/q2-playing' not in world.files


def test_one_request_at_a_time_and_none_from_a_dialogs_own_loop(fw):
    lib = Library(fw, 'a.m3u', foo=b'name=Alpha\n', bar=b'name=Beta\n')
    lib.request(f'7\nscan\nimport {LIB_DIR}a.m3u\n'.encode(), b'foo')
    lib.request(b'5\n', b'bar')
    lib.poll()
    assert lib.scans == 1 and lib.answer(b'bar') is None  # its scan dialog's polls took nothing
    lib.poll()
    # foo's answered before its toast, whose own loop polled with no request running: that took none either
    assert lib.answer(b'foo') == b'7 ok\n' and lib.toasts == [b'Playlists updated'] and lib.answer(b'bar') is None
    lib.poll()
    assert lib.answer(b'bar') == b'5 ok\n' and lib.imports == [[b'a.m3u']]


def test_stocks_own_import_row_still_gets_the_whole_folder(fw):
    lib = Library(fw, 'a.m3u', 'mine.m3u')
    listed = lib.deques.new()
    assert fw.fn('addon_m3u_dir', C.c_int, C.c_char_p, C.c_void_p)(LIB_DIR.encode(), listed) == 2
    assert [string_at(r, REC_PATH) for r in lib.deques[listed]] == [f'{LIB_DIR}a.m3u'.encode(), f'{LIB_DIR}mine.m3u'.encode()]


def scope(fw):
    return fw.var('library_scope__scope', Scope)


def add(fw, path, visible=0):
    fw.fn('library_scope__scope_add', None, C.c_char_p, C.c_int)(path, visible)


def rules(fw):
    out, r = [], scope(fw).rules
    while r:
        out.append((C.string_at(C.addressof(r.contents) + C.sizeof(Rule)), r.contents.length, r.contents.visible))
        r = r.contents.next
    return out


def test_a_rule_is_its_folder_with_a_slash(fw):
    scope(fw).bytes = 32
    add(fw, b'/mnt/mmc/A', 1)
    assert rules(fw) == [(b'/mnt/mmc/A/', 11, 1)] and scope(fw).bytes == 32 + 10 * 2 + 96


def test_descendants_come_before_ancestors(fw):
    scope(fw).bytes = 32
    for path in (b'/a', b'/a/b/c', b'/a/b', b'/z'):
        add(fw, path)
    assert [r[0] for r in rules(fw)] == [b'/a/b/c/', b'/a/b/', b'/z/', b'/a/']


def test_the_budget_is_held_to_the_byte(fw):
    s = scope(fw)
    s.bytes = SCOPE_MAX - (5 * 2 + 96)
    add(fw, b'/abcd')
    assert s.failed == 0 and s.bytes == SCOPE_MAX and len(rules(fw)) == 1
    add(fw, b'')
    assert s.failed == 1 and len(rules(fw)) == 1


def query(fw, sql):
    p = fw.fn('library_scope_query', C.c_void_p, C.c_char_p)(sql)
    return C.string_at(p) if p else None


def predicate(fw):
    return query(fw, TOKEN)


def hidden(fw, path):
    return fw.fn('library_scope_hidden', C.c_int, C.c_char_p)(path)


def test_a_rule_as_sql(fw):
    World(fw, {RULES: b'0/mnt/mmc/A\n'})
    assert predicate(fw) == b"case when substr(fileurl,1,11)='/mnt/mmc/A/' collate nocase then 0 else 1 end"


def test_the_closest_marker_is_asked_first(fw):
    World(fw, {RULES: b'0/mnt/mmc/A\n1/mnt/mmc/A/B\n'})
    assert predicate(fw) == (b"case when substr(fileurl,1,13)='/mnt/mmc/A/B/' collate nocase then 1 "
                             b"when substr(fileurl,1,11)='/mnt/mmc/A/' collate nocase then 0 else 1 end")


def test_a_quote_in_a_folders_name_is_doubled(fw):
    World(fw, {RULES: b"0/mnt/mmc/It's\n"})
    assert predicate(fw) == b"case when substr(fileurl,1,14)='/mnt/mmc/It''s/' collate nocase then 0 else 1 end"


def test_substr_counts_characters_not_bytes(fw):
    World(fw, {RULES: '0/mnt/mmc/é好\n'.encode()})
    assert b'substr(fileurl,1,12)' in predicate(fw)


def test_no_rules_show_everything(fw):
    World(fw)
    assert predicate(fw) == b'1'
    assert query(fw, b'select 1') == b'select 1'


def test_a_query_is_expanded_where_its_token_is(fw):
    World(fw)
    assert query(fw, b'select * from t where ' + TOKEN + b' and x') == b'select * from t where 1 and x'


def test_every_token_in_a_query_is_expanded(fw):
    World(fw, {RULES: b'0/mnt/mmc/A\n'})
    rule = predicate(fw)
    assert query(fw, TOKEN + b' and (' + TOKEN + b')') == rule + b' and (' + rule + b')'


def test_a_scope_token_in_a_quoted_name_stays_in_the_name(fw):
    World(fw, {RULES: b'0/mnt/mmc/A\n'})
    name = b"album='It''s " + TOKEN + b"'"
    assert query(fw, name) == name
    assert query(fw, TOKEN + b' and ' + name + b' and ' + TOKEN) == predicate(fw) + b' and ' + name + b' and ' + predicate(fw)


def test_no_query_no_copy(fw):
    assert fw.fn('library_scope_query', C.c_void_p, C.c_char_p)(None) is None


@pytest.mark.parametrize('raw', [b'x/mnt\n', b'2/mnt\n', b'0mnt\n', b'0\n', b'\n', b'0/mnt/mmc/A', b'0/a\n1', b'0/mnt/mmc/A\0/B\n'])
def test_a_bad_rules_file_ignores_the_markers(fw, raw):
    World(fw, {RULES: raw})
    assert predicate(fw) == b'1' and hidden(fw, b'/mnt/mmc/A/x') == 0


def test_a_read_error_on_a_line_boundary_drops_the_partial_rules(fw):
    World(fw, {RULES: b'0/mnt/mmc/A\n'})
    fw.mock('fw_ferror', lambda *_: 1)
    assert predicate(fw) == b'1' and not hidden(fw, b'/mnt/mmc/A/x')


def test_rules_too_big_for_their_budget_ignore_the_markers(fw):
    line = b'0/mnt/mmc/' + b'a' * 200 + b'\n'  # 514 bytes of budget each, after the first 32
    world = World(fw, {RULES: line * 254})
    assert predicate(fw).count(b'when') == 254
    world.files[RULES] = line * 255
    scope(fw).ready = 0
    assert predicate(fw) == b'1'


def test_the_worst_rules_fit_their_sql(fw):
    line = b"0/mnt/mmc/" + b"'" * 1000 + b'\n'
    World(fw, {RULES: line * 40})
    sql = predicate(fw)
    assert sql.startswith(b'case when') and sql.endswith(b'else 1 end') and sql.count(b'when') == 40


def test_a_file_as_big_as_its_buffer_is_refused(fw):
    World(fw, {RULES: (b'0/a\n' * SCOPE_MAX)[:SCOPE_MAX]})
    assert predicate(fw) == b'1'


@pytest.mark.parametrize('path,yes', [
    (b'/mnt/mmc/A/x.flac', 1), (b'/MNT/MMC/a/x.flac', 1), (b'/mnt/mmc/A/B/x.flac', 0), (b'/mnt/mmc/A/B/C/x', 0), (b'/mnt/mmc/Ab/x', 0),
    (b'/mnt/mmc/A', 0), (b'/mnt/mmc/x.flac', 0), (b'/other/A/x', 0), (b'', 0),
])
def test_a_path_under_the_closest_marker(fw, path, yes):
    World(fw, {RULES: b'0/mnt/mmc/A\n1/mnt/mmc/A/B\n'})
    assert hidden(fw, path) == yes


def test_no_path_is_not_hidden(fw):
    assert hidden(fw, None) == 0


def test_rules_are_read_once_until_a_scan(fw):
    world = World(fw, {RULES: b'0/mnt/mmc/A\n'})
    assert hidden(fw, b'/mnt/mmc/A/x') == 1
    world.files[RULES] = b''
    assert hidden(fw, b'/mnt/mmc/A/x') == 1
    fw.fn('library_scope_scan', None)()
    assert hidden(fw, b'/mnt/mmc/A/x') == 0


def walked(fw, dirs, files=()):
    for path in files:
        folder, name = path.rsplit(b'/', 1)
        if not any(e.d_name == name for e in dirs[folder]):
            dirs[folder].append(d(name, 8))
    world = World(fw, {f: b'' for f in files}, dirs)
    fw.fn('library_scope_scan', None)()
    return world


def d(name, kind=4):
    return Dirent(d_name=name, d_type=kind)


def test_a_scan_saves_each_marker_folder(fw):
    world = walked(fw, {b'/mnt/mmc': [d(b'A'), d(b'B'), d(b'.hidden'), d(b'file', 8)], b'/mnt/mmc/A': [], b'/mnt/mmc/B': [d(b'C')], b'/mnt/mmc/B/C': []},
                   [b'/mnt/mmc/A/database.ignore', b'/mnt/mmc/B/C/.database.unignore'])
    assert world.written[RULES + b'.tmp'] == b'0/mnt/mmc/A\n1/mnt/mmc/B/C\n'
    assert world.of('rename') == [(RULES + b'.tmp', RULES)]
    assert not fw.calls('fw___xstat')


def test_unignore_wins_in_one_folder(fw):
    world = walked(fw, {b'/mnt/mmc': []}, [b'/mnt/mmc/database.ignore', b'/mnt/mmc/database.unignore'])
    assert world.written[RULES + b'.tmp'] == b'1/mnt/mmc\n'


def test_a_folder_of_that_name_is_no_marker(fw):
    world = walked(fw, {b'/mnt/mmc': [d(b'database.ignore')], b'/mnt/mmc/database.ignore': []})
    assert world.written[RULES + b'.tmp'] == b''


def test_only_regular_marker_files_count_even_without_a_directory_entry_type(fw):
    names = [d(b'.DATABASE.IGNORE', 0), d(b'database.unignore', 10), d(b'..database.unignore', 8)]
    world = walked(fw, {b'/mnt/mmc': names}, [b'/mnt/mmc/.DATABASE.IGNORE'])
    assert world.written[RULES + b'.tmp'] == b'0/mnt/mmc\n'
    assert len(fw.calls('fw___xstat')) == 1


def test_an_unknown_entry_is_looked_at(fw):
    world = walked(fw, {b'/mnt/mmc': [d(b'A', 0), d(b'f', 0)], b'/mnt/mmc/A': []}, [b'/mnt/mmc/f', b'/mnt/mmc/A/database.ignore'])
    assert world.written[RULES + b'.tmp'] == b'0/mnt/mmc/A\n'


def failed(world):
    return (RULES + b'.tmp',) in world.of('unlink') and (RULES,) in world.of('unlink') and not world.of('rename')


def test_a_card_too_deep_leaves_no_rules(fw):
    path, dirs = b'/mnt/mmc', {}
    for _ in range(70):
        dirs[path] = [d(b'x')]
        path += b'/x'
    assert failed(walked(fw, dirs))


def test_a_path_too_long_leaves_no_rules(fw):
    name = b'n' * 255
    path, dirs = b'/mnt/mmc', {}
    for _ in range(6):
        dirs[path] = [d(name)]
        path += b'/' + name
    assert failed(walked(fw, dirs))


def test_a_rules_file_that_cant_open_leaves_none(fw):
    world = World(fw, dirs={b'/mnt/mmc': []})
    fw.mock('fw_fopen', lambda *_: 0)
    fw.fn('library_scope_scan', None)()
    assert failed(world)


def test_a_failed_write_leaves_no_rules(fw):
    world = World(fw, {b'/mnt/mmc/database.ignore': b''}, {b'/mnt/mmc': [d(b'database.ignore', 8)]})
    world.fail_write = lambda name: True
    fw.fn('library_scope_scan', None)()
    assert failed(world)


def test_hostile_rules_files(fw):
    world = World(fw)
    samples = [b"0/mnt/mmc/A\n1/mnt/mmc/A/It's\n0/mnt/mmc/\xc3\xa9\n"]
    set_ = scope(fw)
    for raw in hostile(47, samples, 800, b"'\n01/", 120, b'\n'):
        world.files[RULES] = raw
        world.names.clear()
        set_.ready = 0
        sql = predicate(fw)
        assert sql == b'1' or (sql.startswith(b'case ') and sql.endswith(b'else 1 end'))
        hidden(fw, b'/mnt/mmc/A/x')


def shortcut(fw, app, pinned=False):
    """Home's shortcut row or pinned app with id app, clicked."""
    if pinned:
        Config(fw, SHORTCUT=b'0', SHORTCUT_APP=b'other', PINNED_APP=app)
        return fw.fn('home_pinned_open', C.c_int, C.c_void_p, C.c_void_p)
    Config(fw, SHORTCUT=b'0', SHORTCUT_APP=app)
    return fw.fn('home_shortcut_open', C.c_int, C.c_void_p, C.c_void_p)


@pytest.mark.parametrize('pinned', [False, True])
def test_a_card_game_shortcut_starts_it_with_the_sound(fw, pinned):
    card(fw, beats=b'name=Beats\ngame=1\naudio=1\n')
    fw.mock('fw_fork', lambda *_: 77)
    fw.mock('fw_socket', lambda *_: 9)
    seen = toasts(fw)
    assert shortcut(fw, b'beats', pinned)(None, None) == 0 and seen == []
    gm = fw.var('addon__gm', Game)
    assert (gm.pid, gm.audio, gm.sock, gm.path) == (77, 1, 9, b'/tmp/q2-beats.input.sock')
    assert fw.calls('player_stop') and fw.calls('mclSetMute') and fw.calls('device_set_volume')  # the jack readied, dac_take


@pytest.mark.parametrize('folder, said', [({}, b'beats is not on the card'),
                                          ({'beats': b'name=Beats\nhidden=1\n'}, b'Beats is not on the card')])
def test_a_card_app_shortcut_says_when_the_card_has_no_such_app(fw, folder, said):
    """No .beats, or a hidden one: named by its id until a scan has read its name."""
    card(fw, other=b'name=Other\ngame=1\n', **folder)
    fw.mock('fw_fork', lambda *_: 77)
    seen = toasts(fw)
    assert shortcut(fw, b'beats')(None, None) == 0
    assert seen == [said] and not fw.calls('fw_fork')


@pytest.mark.parametrize('pinned', [False, True])
def test_a_card_app_shortcut_opens_its_page(fw, pinned):
    opened = shortcut(fw, b'foo', pinned)  # the settings read before the page's theme() reads them
    fw.fn('accent', C.c_int)()
    p = Page(fw, b'name=Foo\nrow=library\n', opens=False)
    assert opened(None, None) == 0
    assert p.pg.page == p.page and (p.top.op, p.top.title) == (b'menu', b'Foo')


@pytest.mark.parametrize('present', [False, True])
def test_centre_return_launches_its_game_after_both_releases_or_names_the_missing_app(fw, stock_bytes, present):
    keys = Input(fw, stock_bytes)
    card(fw, **({'beats': b'name=Beats\ngame=1\n'} if present else {}))
    Config(fw, SHORTCUT=2, CENTRERETURN=0, CENTRERETURN_APP=b'beats')
    fw.mock('fw_fork', lambda *_: 77)
    fw.mock('fw_socket', lambda *_: 9)
    seen = toasts(fw)
    keys(O['EVT_KEY_DOWN'], O['KEY_CENTER'])
    keys(O['EVT_KEY_DOWN'], O['KEY_RETURN'], 70)
    keys(O['EVT_KEY_UP'], O['KEY_CENTER'], 80)
    assert not seen and not fw.calls('fw_fork')
    keys(O['EVT_KEY_UP'], O['KEY_RETURN'], 30)
    assert fw.var('addon__gm', Game).pid == (77 if present else 0)
    assert seen == ([] if present else [b'beats is not on the card'])


def test_a_card_game_that_can_t_fork_says_so(fw):
    card(fw, beats=b'name=Beats\ngame=1\naudio=1\n')
    fw.mock('fw_fork', lambda *_: -1)
    seen = toasts(fw)
    assert shortcut(fw, b'beats')(None, None) == 0
    assert seen == [b"It couldn't start"] and fw.var('addon__gm', Game).pid == 0 and fw.calls('player_stop')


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


@pytest.mark.parametrize('status, stops', [(3, 1), (1, 0)])
def test_the_game_with_the_sound_ending_clears_a_pause_stuck_on_nothing(fw, status, stops):
    """A jack or USB change under the game ran stock's player_save_start(1): the start failed, the pause stuck."""
    card(fw)
    gm = fw.var('addon__gm', Game)
    gm.pid, gm.audio = 77, 1
    fw.mock('fw_waitpid', lambda *_: 77)
    fw.mock('mclGetPlayStatus', lambda *_: status)
    fw.fn('addon_poll', None)()
    assert gm.pid == 0 and gm.audio == 0 and len(fw.calls('player_stop')) == stops


@pytest.mark.parametrize('how', ['poll', 'timer'])
def test_a_url_queue_waiting_leaves_a_queue_loaded_since(fw, how):
    world = World(fw, {b'/tmp/q2-a.play': b'1 /tmp/q2-a.urls\n', b'/tmp/q2-a.urls': b'#Q2URLS/1\n'}, now=500)
    fw.mock('timer_add', lambda *_: 5)
    app = block(fw, size=C.sizeof(App))  # an app_t, its id first
    C.memmove(app, b'a\0', 2)
    poll = fw.fn('addon__stream_poll', None, C.c_void_p)
    poll(app)
    s = sm(fw)
    assert s.state == S_WAIT and s.urls and s.timer == 5
    fw.var('playback_loads', C.c_uint).value += 1
    if how == 'poll':
        poll(app)
    else:
        fw.fn('addon__urls_start', C.c_int, C.c_void_p)(None)
    assert s.state == S_DONE and b'/tmp/q2-a.urls' not in world.names.values()


def test_a_folder_asked_for_while_a_url_queue_s_start_is_pending_plays_the_folder(fw, mcl, songs):
    """A new request ends the start asked of the UI loop for the one before: its timer is removed, and the new
    session asks for its own."""
    s = Stream(fw, mcl, songs)
    first = SESSION + b'/01 - One [1].flac'
    s.world.files[b'/tmp/q2-foo.urls'] = b'#Q2URLS/1\nhttps://x/a.flac\tA\n'
    s.play(b'1 /tmp/q2-foo.urls\n')
    s.poll()
    assert list(s.timers) == [1]  # the URL queue's start, asked for and not run yet
    s.land(first)
    s.play(b'2 ' + SESSION + b'\n')  # the app asks for its folder instead
    s.poll()
    assert list(s.timers) == [2]  # that start taken back, the folder's own asked for
    s.fire()
    s.step()
    assert s.queued() == [first] and s.playing() == first + b'\n'


class Urls:
    """App a's URL queue asked for in its .play (an empty queue: nothing plays), stream_poll's passes and the starts
    it asks the UI loop for; a library scan's window up, or a card game holding the sound, when the test says."""
    def __init__(self, fw, end=b'\n'):
        self.fw = fw
        self.world = World(fw, {b'/tmp/q2-a.play': b'1 /tmp/q2-a.urls' + end, b'/tmp/q2-a.urls': b'#Q2URLS/1\n'}, now=500)
        self.timers, self.windows = [], set()
        fw.mock('timer_add', lambda fn, *_: self.timers.append(fn) or len(self.timers))
        fw.mock('navigator_window_is_exist', lambda name, *_: C.string_at(name) in self.windows)
        self.app = ap(fw).a[0]
        self.app.id = b'a'

    def poll(self, passes=2):
        for _ in range(passes):
            self.fw.fn('addon__stream_poll', None, C.POINTER(App))(C.pointer(self.app))
        return sm(self.fw)

    def start(self):
        """The UI loop running the start it was asked for."""
        return self.fw.fn('addon__urls_start', C.c_int, C.c_void_p)(None)

    def read(self):
        return b'/tmp/q2-a.urls' in self.world.names.values()


@pytest.mark.parametrize('window, game, end', [(b'updatemusic_page', 0, b'\n'), (b'updatemusic_dialog', 0, b'\r\n'), (None, 1, b'\n')],
                         ids=['the page', 'the dialog, the request ending CRLF', 'a card game with the sound'])
def test_a_url_queue_waits_out_a_scan_s_window_and_a_card_game_s_sound_then_asks_for_one_start(fw, window, game, end):
    """Its start would open Now Playing over the scan's dialog, and play under the game's sound: while either is
    there none is asked for, and once it is gone one is, not one a pass."""
    u = Urls(fw, end)
    gm = fw.var('addon__gm', Game)
    if window:
        u.windows.add(window)
    gm.pid, gm.audio = 77 * game, game
    s = u.poll()
    assert (s.state, s.urls, s.dir) == (S_WAIT, 1, b'/tmp/q2-a.urls') and u.timers == []
    u.windows.clear()
    gm.pid = gm.audio = 0
    assert u.poll().state == S_WAIT and len(u.timers) == 1 and not u.read()


def test_a_scan_opened_before_a_url_queue_s_start_runs_puts_it_off_to_be_asked_for_again(fw):
    u = Urls(fw)
    u.poll()
    assert len(u.timers) == 1
    u.windows.add(b'updatemusic_page')  # the user opened Update Library meanwhile
    assert u.start() == 0 and sm(fw).state == S_WAIT and not u.read()
    u.poll()
    assert len(u.timers) == 1  # nothing asked under the window
    u.windows.clear()
    u.poll()
    assert len(u.timers) == 2 and u.start() == 0 and u.read() and sm(fw).state == S_DONE
    assert u.poll().state == S_DONE and len(u.timers) == 2  # the start run, the session is done: no pass asks for another start


# Now playing (.now) for a URL queue that asks.

class Nw(C.Structure):
    _fields_ = [('owner', C.c_int), ('seq', C.c_char * 24), *((n, C.c_int) for n in ('live', 'n', 'state', 'sec', 'total')),
                ('stopped', C.c_uint), ('polled', C.c_uint), ('swept', C.c_int)]


PLAYING, PAUSED, STOPPED = 2, 3, 1  # mclGetPlayStatus


class Now:
    """A card app's URL queue playing: tidal.c's au (its generation and now=1) and stock's queue of its app:<gen>:<n>
    rows (MCL_TYPE 0xf1, MCL_POS), the player's state and position, and addon_poll's passes, the apps not running."""
    def __init__(self, fw, mcl, rows=('app:7:0', 'app:7:1', 'app:7:2')):
        self.fw, self.mcl, self.world = fw, mcl, World(fw)
        for i, name in enumerate((b'foo', b'bar')):
            ap(fw).a[i].id = name
        ap(fw).n = 2
        self.queue = Queue(fw)
        for r in rows:
            self.queue.row(r)
        self.au = fw.var('tidal__au', Au)
        self.au.gen, self.au.n, self.au.now = 7, len(rows), 1
        mcl.type, mcl.pos = 0xf1, 0
        self.status, self.sec, self.total = PLAYING, 0, 200
        fw.mock('mclGetPlayStatus', lambda *_: self.status)
        fw.mock('player_playtime_and_length', self.times)

    def times(self, sec, total, *_):
        C.c_int.from_address(sec).value, C.c_int.from_address(total).value = self.sec, self.total

    def start(self, slot=0, seq=b'4'):
        """urls_start's: the app's queue started, its .play's seq."""
        sm(self.fw).seq = seq
        self.fw.fn('addon__now_start', None, C.POINTER(App))(C.pointer(ap(self.fw).a[slot]))

    def step(self, sec=None, status=None, pos=None, ms=500):
        """A UI pass ms on: ADDON_POLL_MS unless said."""
        self.sec = self.sec if sec is None else sec
        self.status = self.status if status is None else status
        self.mcl.pos = self.mcl.pos if pos is None else pos
        self.world.ms += ms
        self.fw.fn('addon_poll', None)()

    def now(self, app=b'foo'):
        return self.world.files.get(b'/tmp/q2-%s.now' % app)

    def writes(self):
        return [b for a, b in self.world.of('rename') if b.endswith(b'.now')]


def test_a_url_queue_tells_its_app_which_song_plays_and_how_far_in(fw, mcl):
    n = Now(fw, mcl)
    n.start()
    n.step(sec=10, pos=1)
    assert n.now() == b'4\t1\tplaying\t10\t200\n' and (b'/tmp/q2-now.tmp', b'/tmp/q2-foo.now') in n.world.of('rename')
    n.step(sec=14)
    assert n.now() == b'4\t1\tplaying\t10\t200\n' and len(n.writes()) == 1  # under NOW_STEP_S on: not written
    n.step(sec=15)
    assert n.now() == b'4\t1\tplaying\t15\t200\n'
    n.step(status=PAUSED)
    assert n.now() == b'4\t1\tpaused\t15\t200\n'  # at once
    n.step()
    assert len(n.writes()) == 3  # nothing changed: nothing written
    n.step(sec=40)
    assert n.now() == b'4\t1\tpaused\t40\t200\n'  # a seek while paused, at once
    n.step(sec=42)
    assert n.now() == b'4\t1\tpaused\t42\t200\n'  # under NOW_STEP_S on too, while paused
    n.step(status=PLAYING, sec=41)
    n.step(sec=20)
    assert n.now() == b'4\t1\tplaying\t20\t200\n'  # a seek back, at once
    n.step(sec=0, pos=2)
    assert n.now() == b'4\t2\tplaying\t0\t200\n'  # the next song, at once
    n.total = 230
    n.step()
    assert n.now() == b'4\t2\tplaying\t0\t230\n'  # its length changed, at once
    assert n.now(b'bar') is None


def test_a_stop_between_songs_isnt_told_and_a_real_stop_is_told_once(fw, mcl):
    n = Now(fw, mcl)
    n.start()
    n.step(sec=180)
    for _ in range(5):  # 2.5 s stopped: the next song still starting
        n.step(status=STOPPED, pos=1)
    assert n.now() == b'4\t0\tplaying\t180\t200\n'
    n.step(status=PLAYING, sec=0)
    assert n.now() == b'4\t1\tplaying\t0\t200\n'
    for _ in range(7):  # 3 s on from the first pass that saw it, less the stamp's | 1
        n.step(status=STOPPED)
    assert n.now() == b'4\t1\tplaying\t0\t200\n'
    n.step()  # NOW_STOP_MS stopped
    assert n.now() == b'4\t1\tstopped\t0\t200\n'
    writes = len(n.writes())
    for _ in range(20):
        n.step()
    assert len(n.writes()) == writes
    n.step(status=PLAYING, sec=0)  # played again
    assert n.now() == b'4\t1\tplaying\t0\t200\n'


# A load or a seek: the player has no place yet (-1); and a state outside 1-3, which stock never sets, must not index `names[]`.
@pytest.mark.parametrize('status, sec', [(PLAYING, -1), (PAUSED, -1), (0, 30)])
def test_a_pass_with_no_place_or_state_to_tell_writes_nothing_and_a_later_one_tells(fw, mcl, status, sec):
    n = Now(fw, mcl)
    n.start()
    n.step()
    n.step(status=status, sec=sec, pos=1)
    assert n.now() == b'4\t0\tplaying\t0\t200\n' and len(n.writes()) == 1
    n.step(status=PLAYING, sec=0)
    assert n.now() == b'4\t1\tplaying\t0\t200\n'


@pytest.mark.parametrize('other', ['local', 'tidal', 'older', 'source'])
def test_another_queue_playing_is_told_as_a_stop_at_once(fw, mcl, other):
    n = Now(fw, mcl, rows=('app:7:0', '12345', 'app:6:0'))
    n.start()
    n.step(sec=30)
    if other == 'local':
        mcl.type = 0xf001
    elif other == 'source':
        playing_source(fw)
    else:
        mcl.pos = 1 if other == 'tidal' else 2
    n.step()
    assert n.now() == b'4\t0\tstopped\t30\t200\n'
    writes = len(n.writes())
    n.step(sec=60)
    n.step()
    assert len(n.writes()) == writes


def test_a_queue_that_didnt_ask_tells_nothing(fw, mcl):
    n = Now(fw, mcl)
    n.au.now = 0
    n.start()
    for sec in (0, 10, 20):
        n.step(sec=sec)
    n.step(status=STOPPED)
    assert n.writes() == []


def test_no_song_is_told_before_its_queue_starts(fw, mcl):
    n = Now(fw, mcl)
    for sec in (0, 10, 20):
        n.step(sec=sec, pos=1)
    assert n.writes() == []


def test_a_change_between_two_looks_is_told_at_the_next(fw, mcl):
    """now_poll looks every ADDON_POLL_MS, not every UI pass."""
    n = Now(fw, mcl)
    n.start()
    n.step(sec=10, pos=1)
    n.step(status=PAUSED, ms=100)
    n.step(ms=399)
    assert n.now() == b'4\t1\tplaying\t10\t200\n'
    n.step(ms=1)
    assert n.now() == b'4\t1\tpaused\t10\t200\n'


def test_another_apps_url_queue_stops_the_one_before(fw, mcl):
    n = Now(fw, mcl, rows=('app:7:0', 'app:8:0'))
    n.start()
    n.step(sec=30)
    n.au.gen = 8
    n.start(slot=1, seq=b'9')
    assert n.now() == b'4\t0\tstopped\t30\t200\n'
    n.step(sec=0, pos=1)
    assert n.now(b'bar') == b'9\t0\tplaying\t0\t200\n' and n.now() == b'4\t0\tstopped\t30\t200\n'


def test_the_same_apps_next_queue_stops_the_one_before(fw, mcl):
    n = Now(fw, mcl, rows=('app:7:0', 'app:8:0'))
    n.start()
    n.step(sec=30)
    n.au.gen = 8
    n.start(seq=b'9')
    assert n.now() == b'4\t0\tstopped\t30\t200\n'
    n.step(sec=0, pos=1)
    assert n.now() == b'9\t0\tplaying\t0\t200\n'


def test_stopping_the_apps_tells_a_stop_at_once(fw, mcl):
    """addon_stop: Stop Streaming Services, which stops a URL queue too, and Home's Rockbox row, after which demo is
    killed with /tmp left as it is: the file says stopped before then."""
    n = Now(fw, mcl)
    n.start()
    n.step(sec=30)
    fw.fn('addon_stop', None)()
    assert n.now() == b'4\t0\tstopped\t30\t200\n'
    writes = len(n.writes())
    n.step(status=STOPPED)
    fw.fn('addon_stop', None)()
    assert len(n.writes()) == writes


def full_tmp(n, full=True):
    """/tmp with no room for the .now file, or room again."""
    n.world.fail_write = (lambda name: name == b'/tmp/q2-now.tmp') if full else (lambda name: False)


@pytest.mark.parametrize('change, told', [
    (dict(status=STOPPED), b'4\t0\tstopped\t30\t200\n'), (dict(status=PAUSED), b'4\t0\tpaused\t30\t200\n'),
    (dict(pos=1, sec=0), b'4\t1\tplaying\t0\t200\n'), (dict(pos=1), b'4\t1\tplaying\t30\t200\n'),
    (dict(sec=90), b'4\t0\tplaying\t90\t200\n')])
def test_a_change_tmp_had_no_room_for_is_told_once_it_has(fw, mcl, change, told):
    """The file is all the app sees: a stop, a pause or a song it never got would leave it reporting the old one for
    good."""
    n = Now(fw, mcl)
    n.start()
    n.step(sec=30)
    was = n.now()
    full_tmp(n)
    n.step(**change), n.step(ms=3000), n.step()
    assert n.now() == was == b'4\t0\tplaying\t30\t200\n'
    full_tmp(n, False)
    n.step()
    assert n.now() == told
    writes = len(n.writes())
    n.step()
    assert len(n.writes()) == writes


def test_a_new_queue_says_nothing_of_the_old_one_s_unwritten_stop(fw, mcl):
    """The old queue's stop found no room as the next one started: the new queue's file is not written before it
    plays."""
    n = Now(fw, mcl)
    n.start()
    n.step(sec=30)
    full_tmp(n)
    n.start(seq=b'5')
    full_tmp(n, False)
    n.step(status=STOPPED), n.step(ms=3000), n.step()
    assert n.now() == b'4\t0\tplaying\t30\t200\n'
    n.step(status=PLAYING, sec=2)
    assert n.now() == b'5\t0\tplaying\t2\t200\n'


def test_a_restart_tells_a_stop_for_every_song_left_playing(fw):
    """demo restarted (a crash, the watchdog) with /tmp kept: at its first poll, every /tmp/q2-<id>.now that says
    playing or paused says stopped at its last place, its seq and n kept; anything else is left alone, and so is
    every file after that first poll."""
    files = {b'/tmp/q2-foo.now': b'4\t2\tplaying\t77\t200\n', b'/tmp/q2-bar.now': b'x9\t0\tpaused\t5\t0\n',
             b'/tmp/q2-baz.now': b'3\t1\tstopped\t8\t90\n', b'/tmp/q2-foo.playing': b'4\t2\tplaying\t77\t200\n',
             b'/tmp/q2-Bad!.now': b'4\t2\tplaying\t77\t200\n', b'/tmp/q2-odd.now': b'playing\t1\tplaying\t1\t1\n',
             b'/tmp/q2-.now': b'1\t1\tplaying\t1\t1\n'}
    playing = b'4\t2\tplaying\t77\t200\n'
    edges = [b'/tmp/q2-a.now', b'/tmp/q2-' + b'i' * 15 + b'.now']  # an id's one byte, and its fifteen
    # left: another prefix or ending, an id with a bad last byte or a sixteenth, and a file with no tab or one
    files.update({**dict.fromkeys(edges, playing), b'/tmp/xx-foo.now': playing, b'/tmp/q2-abc.nox': playing, b'/tmp/q2-ok!.now': playing,
                  b'/tmp/q2-' + b'i' * 16 + b'.now': playing, b'/tmp/q2-nt.now': b'playing', b'/tmp/q2-ot.now': b'4\tplaying'})
    told = (b'/tmp/q2-foo.now', b'/tmp/q2-bar.now', b'/tmp/q2-odd.now', *edges)
    world = World(fw, dict(files), {b'/tmp': [p[5:] for p in files]})
    fw.fn('addon_poll', None)()
    assert world.files[b'/tmp/q2-foo.now'] == b'4\t2\tstopped\t77\t200\n'
    assert world.files[b'/tmp/q2-bar.now'] == b'x9\t0\tstopped\t5\t0\n'
    assert world.files[b'/tmp/q2-odd.now'] == b'playing\t1\tstopped\t1\t1\n'  # the third field is the state
    assert [world.files[p] for p in edges] == [b'4\t2\tstopped\t77\t200\n'] * 2
    assert {p: world.files[p] for p in files if p not in told} == {p: files[p] for p in files if p not in told}
    # each written whole through the one temporary file in /tmp, and the folder closed
    assert [a for a, _ in world.of('rename')] == [b'/tmp/q2-now.tmp'] * len(told) and len(fw.calls('fw_closedir')) == 1
    renames = len(world.of('rename'))
    world.files[b'/tmp/q2-foo.now'] = b'5\t0\tplaying\t1\t200\n'  # this demo's own, from now on
    world.ms += 500
    fw.fn('addon_poll', None)()
    assert len(world.of('rename')) == renames and world.files[b'/tmp/q2-foo.now'] == b'5\t0\tplaying\t1\t200\n'


@pytest.mark.parametrize('play,seq', [(b'42 ', b'42'), (b'1' * 30 + b' ', b'1' * 23), (b'4\t2 ', b'4')])
def test_a_url_queue_started_is_told_under_its_play_seq(fw, play, seq):
    """urls_start hands the session's app and its .play's seq (up to a space or a control, at most 23 bytes) to
    now_start once app_urls_play has played the queue; a queue that didn't play starts nothing."""
    world = World(fw, {b'/tmp/q2-a.play': play + b'/tmp/q2-a.urls\n',
                       b'/tmp/q2-a.urls': b'#Q2URLS/1\tnow=1\nhttps://x/a.flac\tA\n'}, now=500)
    fw.mock('timer_add', lambda *_: 5)
    Deques(fw)
    ap(fw).a[0].id, ap(fw).n = b'a', 1
    fw.fn('addon__stream_poll', None, C.POINTER(App))(C.pointer(ap(fw).a[0]))
    assert sm(fw).seq == seq and sm(fw).state == S_WAIT
    free_stubbed(lambda: fw.fn('addon__urls_start', C.c_int, C.c_void_p)(None))
    nw = fw.var('addon__nw', Nw)
    assert nw.owner == 1 and nw.seq == seq and nw.live == 0 and fw.var('tidal__au', Au).now == 1
    nw.owner = 0
    world.files[b'/tmp/q2-a.urls'] = b'#Q2URLS/1\tnow=1\n'  # no song: nothing plays
    world.files[b'/tmp/q2-a.play'] = b'43 /tmp/q2-a.urls\n'
    fw.fn('addon__stream_poll', None, C.POINTER(App))(C.pointer(ap(fw).a[0]))
    free_stubbed(lambda: fw.fn('addon__urls_start', C.c_int, C.c_void_p)(None))
    assert nw.owner == 0


def test_a_shorter_seq_replaces_a_longer_one_whole(fw):
    world = World(fw, {b'/tmp/q2-a.play': b'4242 /tmp/q2-a.urls\n', b'/tmp/q2-a.urls': b'#Q2URLS/1\tnow=1\nhttps://x/a.flac\tA\n'}, now=500)
    fw.mock('timer_add', lambda *_: 5)
    Deques(fw)
    ap(fw).a[0].id, ap(fw).n = b'a', 1
    poll = fw.fn('addon__stream_poll', None, C.POINTER(App))
    poll(C.pointer(ap(fw).a[0]))
    assert sm(fw).seq == b'4242'
    world.files[b'/tmp/q2-a.play'] = b'7 /tmp/q2-a.urls\n'
    poll(C.pointer(ap(fw).a[0]))
    assert sm(fw).seq == b'7'  # none of the last one's bytes after it


@pytest.mark.parametrize('audio, timers', [(1, 0), (0, 1)])
def test_a_card_apps_first_song_waits_while_a_game_has_the_sound(fw, audio, timers):
    world = World(fw, {b'/tmp/q2-a.play': b'1 /mnt/mmc/.a\n'}, dirs={b'/mnt/mmc/.a': [b'01.flac']}, now=500)
    world.mtime[b'/mnt/mmc/.a'] = 100
    gm = fw.var('addon__gm', Game)
    gm.pid, gm.audio = 77, audio
    fw.mock('timer_add', lambda *_: 5)
    app = block(fw, size=C.sizeof(App))  # an app_t, its id first
    C.memmove(app, b'a\0', 2)
    fw.fn('addon__stream_poll', None, C.c_void_p)(app)
    s = sm(fw)
    assert s.state == S_WAIT and len(fw.calls('timer_add')) == timers and s.timer == (5 if timers else 0)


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


APP_COVERS = 5  # coverflow.h's cf.scoped for an app's covers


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
