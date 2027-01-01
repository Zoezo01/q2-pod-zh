"""app_user.c media_user: each ffmpeg the interface starts (a cover, a playlist's 2x2, a book's chapters, the startup
picture, the boot logo, a Tidal copy's tags) reads a file it was given as the card apps' user, not as root."""
import ctypes as C
import json
import os
import re

import pytest

import host
from conftest import Files
from test_language import statfs_free
from test_system import LOGO_SRC, jpeg

UID = host.tools_build.APP_UID
SYS_CHMOD, SYS_SETUID, SYS_SETGID, SYS_SETGROUPS = 4015, 4023, 4046, 4081
CLOSES = [['close', fd] for fd in range(3, 1024)]  # demo's: the watchdog, the database, sockets
DROP = [['syscall', SYS_SETGROUPS, 0], ['syscall', SYS_SETGID, UID], ['syscall', SYS_SETUID, UID]]  # the user last: after it, neither other could
FFMPEG = ['exec', '/usr/bin/ffmpeg']
OPENED = 5
PICK = host.tools_build.BOOT_PICK
O_EXCL_WRITE = 0x501  # MIPS O_WRONLY | O_CREAT | O_EXCL


def child(fw, run, owner=UID, fail=None, modes=()):
    """What the child run() forks does up to its exec or its exit, in order, in a real fork, as neither returns there.
    The card is owner's, and modes has the other files there. Every file opens, as OPENED, but the OOM killer's; the syscall numbered fail, or the open of
    the path fail, fails. 'dup2' and 'exec' fail that call."""
    read, write = os.pipe()
    pid = os.fork()
    if not pid:
        try:
            made: list = []

            def end(what, value):
                made.append([what, value])
                os.write(write, json.dumps(made).encode())
                fw.child_exit(0)

            def stat(_, path, info, *__):
                path = C.string_at(path).decode()
                if path in modes:
                    C.c_uint.from_address(info + 20).value = modes[path]  # st_mode
                    return 0
                if path != '/mnt/mmc':
                    return -1
                C.c_uint.from_address(info + 28).value = owner  # st_uid
                return 0

            def opened(path, flags, *_):
                path = C.string_at(path).decode()
                if path == '/proc/self/oom_score_adj':
                    return -1
                made.append(['open', path, flags])
                return -1 if path == fail else OPENED

            fw.mock('fw_fork', lambda *_: 0)
            fw.mock('fw___xstat', stat)
            fw.mock('fw_open', opened)
            fw.mock('fw_write', lambda fd, data, n, *_: n)
            fw.mock('fw_close', lambda fd, *_: made.append(['close', fd]) or 0)
            fw.mock('fw_dup2', lambda old, new, *_: made.append(['dup2', old, new]) or (-1 if fail == 'dup2' else new))
            fw.mock('fw_fcntl', lambda fd, cmd, flags, *_: made.append(['fcntl', fd, cmd, flags]))
            fw.mock('cf_syscall', lambda nr, a, b, *_: made.append(['chmod', C.string_at(a).decode(), b] if nr == SYS_CHMOD else ['syscall', nr, a]) or -(nr == fail))

            def execute(path, *_):
                name = C.string_at(path).decode()
                if fail == 'exec':
                    made.append(['exec', name])
                    return -1
                end('exec', name)

            for stub in 'fw_execl', 'chapter_execv':
                fw.mock(stub, execute)
            fw.mock('child_exit', lambda code, *_: end('exit', code))
            run()
        finally:
            os._exit(1)  # never back into pytest
    os.close(write)
    with os.fdopen(read, 'rb') as pipe:
        told = pipe.read()
    assert os.waitpid(pid, 0)[1] == 0 and told, 'the child reached neither its exec nor its exit'
    return json.loads(told)


def cover(fw):
    fw.fn('ff_thumb', C.c_int, C.c_char_p, C.c_char_p, C.c_int, C.c_int, C.c_void_p)(b'/s', b'/d', 160, 160, C.byref(C.c_uint(10000)))


def tile(fw):
    covers = (C.c_char * 540 * 4)()
    fw.fn('playlist_art__tile', C.c_int, C.c_void_p, C.c_uint, C.c_char_p, C.c_void_p)(covers, 4, b'/mnt/mmc/a', C.byref(C.c_uint(10000)))


def logo(fw):
    Files(fw, {LOGO_SRC: jpeg(375, 320)})
    fw.fn('system__logo_sync', C.c_void_p, C.c_void_p)(None)


def tags(fw, pic=0):
    fw.fn('tidal__tag', None, C.c_char_p, C.c_void_p, C.c_int)(b'/mnt/mmc/a.flac.tmp', (C.c_char * 200 * 3)(), pic)


def chapters(fw, out=9):
    fw.mock('chapter_pipe2', lambda fds, *_: C.memmove(fds, (C.c_int * 2)(8, out), 8) and 0)
    fw.fn('chapters_start', C.c_void_p, C.c_char_p, C.c_ulonglong)(b'/mnt/mmc/a.m4b', 0)


def startup(fw, data=None):
    disk = Files(fw)
    fw.mock('fw_access', disk.access)
    statfs_free(fw, 64 << 20)
    fw.fn('startup_pick__startup_save', C.c_int, C.c_char_p, C.c_char_p, C.c_char_p, C.c_uint)(b'a.jpg', b'/mnt/mmc/a.jpg', data, len(data or b''))


# What each opens or moves first, while it still can: the chapters' pipe, and the startup picture in /mnt/data
STARTS = [(cover, []), (tile, []), (logo, []), (tags, []),
          (chapters, [['dup2', 9, 1], ['open', '/dev/null', 1], ['dup2', OPENED, 2]]),
          (startup, [['open', f'{PICK}-a.jpg', O_EXCL_WRITE], ['dup2', OPENED, 1]])]


@pytest.mark.parametrize('start, first', STARTS, ids=[s.__name__ for s, _ in STARTS])
def test_ffmpeg_starts_without_demos_files_as_the_card_apps_user_in_no_group(fw, start, first):
    assert child(fw, lambda: start(fw)) == first + CLOSES + DROP + [FFMPEG]


def test_every_ffmpeg_child_in_demo_s_sources_is_one_of_these():
    """A new one must call media_user too: q2video's own (video.c) and the App Store's are not demo's children."""
    calls = {p.stem: len(re.findall(r'\bmedia_user\(\);', p.read_text())) for p in (host.ROOT/'patch').glob('*.c')}
    assert {k: n for k, n in calls.items() if n} == {'coverflow_art': 1, 'playlist_art': 1, 'system': 1, 'tidal': 1, 'chapters': 1, 'startup_pick': 1}


@pytest.mark.parametrize('fails', [SYS_SETGROUPS, SYS_SETGID, SYS_SETUID])
def test_a_drop_that_doesn_t_take_ends_the_child_before_ffmpeg(fw, fails):
    made = child(fw, lambda: cover(fw), fail=fails)
    assert made[len(CLOSES):] == DROP[:[s[1] for s in DROP].index(fails) + 1] + [['exit', 126]]


def test_on_a_card_not_mounted_for_the_apps_ffmpeg_can_still_write_it(fw):
    """q2mount's option refused: everything on the card is root's, so ffmpeg stays root, as the apps do."""
    assert child(fw, lambda: cover(fw), owner=0) == CLOSES + [FFMPEG]


def test_a_login_others_can_read_is_root_s_alone_before_ffmpeg_reads_a_file(fw):
    """Stock writes a new Tidal or Baidu login 644. One already 600 costs the flash no write."""
    modes = {'/mnt/data/tidal.conf': 0o100644, '/mnt/data/baidu_token.conf': 0o100600}
    assert child(fw, lambda: cover(fw), modes=modes) == CLOSES + [['chmod', '/mnt/data/tidal.conf', 0o600]] + DROP + [FFMPEG]
    assert child(fw, lambda: cover(fw), owner=0, modes=modes) == CLOSES + [FFMPEG]  # root's still: they are no more open to it


def test_ffmpeg_goes_before_demo_when_memory_runs_out(fw):
    """Its score is set while it is still root's to set."""
    order: list = []
    fw.mock('fw_open', lambda path, *_: order.append(C.string_at(path)) or 9)
    fw.mock('fw_write', lambda fd, text, n, *_: order.append((fd, C.string_at(text, n))) or n)
    fw.mock('fw_close', lambda fd, *_: 0)
    fw.mock('fw___xstat', lambda v, path, info, *_: C.c_uint.from_address(info + 28).__setattr__('value', UID) or -(C.string_at(path) != b'/mnt/mmc'))
    fw.mock('cf_syscall', lambda nr, *_: order.append(nr) or 0)
    fw.fn('media_user', None)()
    assert order == [b'/proc/self/oom_score_adj', (9, b'1000'), SYS_SETGROUPS, SYS_SETGID, SYS_SETUID]


@pytest.mark.parametrize('data', [b'clip', None], ids=['clip', 'still'])
def test_a_startup_picture_that_can_t_be_made_starts_no_ffmpeg(fw, data):
    made = child(fw, lambda: startup(fw, data), fail=f'{PICK}-a.jpg')
    assert made[-2:] == [['open', f'{PICK}-a.jpg', O_EXCL_WRITE], ['exit', 1]]


def test_chapters_keep_stdout_open_across_exec_when_the_pipe_already_owns_it(fw):
    made = child(fw, lambda: chapters(fw, out=1))
    assert made[:3] == [['fcntl', 1, 2, 0], ['open', '/dev/null', 1], ['dup2', OPENED, 2]]
    assert made[-1] == FFMPEG


@pytest.mark.parametrize('start, code', [(chapters, 127), (startup, 1)])
def test_a_failed_stdout_redirect_starts_no_ffmpeg(fw, start, code):
    made = child(fw, lambda: start(fw), fail='dup2')
    assert made[-2:] == [['dup2', 9 if start is chapters else OPENED, 1], ['exit', code]] and FFMPEG not in made


@pytest.mark.parametrize('start', [lambda fw: tags(fw, pic=1), startup], ids=['tag with cover', 'startup'])
def test_a_failed_ffmpeg_exec_ends_the_child(fw, start):
    assert child(fw, lambda: start(fw), fail='exec')[-2:] == [FFMPEG, ['exit', 127]]
