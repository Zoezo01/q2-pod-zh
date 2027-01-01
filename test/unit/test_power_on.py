"""The two programs S90play runs at power-on (docs/boot.md), compiled for the Q2 and run on a MIPS: q2boot
(patch/boot.c), whether Play/Pause is held, and q2startup (patch/startup_play.c), the startup clip on the framebuffer.
Linux and glibc are stood in for, with MIPS's numbers."""
import gc
import shutil
import struct
import subprocess

import pytest

import build
from test_build import mips

CALLS = ['open', 'close', 'read', 'ioctl', 'strcmp', 'fork', 'execv', 'waitpid', 'dup2', 'pipe2', 'fcntl', 'usleep',
         'clock_gettime', 'mmap', 'malloc', 'memcpy', 'memset', 'getpid', 'getppid', 'prctl', '_exit',
         'setgroups', 'setgid', 'setuid']
ARGS, SCREEN, FRAME = mips['HEAP'], mips['HEAP'] + 0x100000, mips['HEAP'] + 0x800000
CLIP = b'/mnt/data/startup-screen-b.mp4'
PLAY, NEXT = 108, 106  # KEY_DOWN and KEY_RIGHT
W, H, FRAME_MS = 320, 375, 40


@pytest.fixture(scope='module')
def programs(tmp_path_factory):
    if not all(map(shutil.which, ('clang', 'ld.lld', 'readelf'))): pytest.skip('need clang, ld.lld and readelf')
    out = tmp_path_factory.mktemp('power-on')
    for name in ('boot', 'startup_play'):
        subprocess.run(['clang', *build.FLAGS, '-mnan=2008', '-c', build.ROOT/'patch'/f'{name}.c', '-o', out/f'{name}.o'], check=True)
        subprocess.run(['ld.lld', '-m', 'elf32ltsmip', '-e', 'main', out/f'{name}.o', '-o', out/name,
                        *(f'--defsym={call}={mips["STUBS"] + 8 * i:#x}' for i, call in enumerate(CALLS))], check=True)
    return out


class Q2:
    """The program on a MIPS; each call it makes is this class's method of that name, or answers 0. log: those calls."""
    def __init__(self, elf):
        from unicorn.mips_const import UC_MIPS_REG_RA
        gc.collect()  # a hooked Unicorn is in a cycle, and holds 1 GB of address space until it's collected
        self.u, self.main, self.log = mips['player'](elf.read_bytes()), build.symbols(elf)['main'], []

        def answer(address, *args):
            name = CALLS[(address - mips['STUBS']) // 8]
            if name not in ('memcpy', 'memset'): self.log.append((name, *args))
            if name == '_exit':
                self.u.reg_write(UC_MIPS_REG_RA, mips['DONE'])
                return args[0]
            return getattr(self, name, lambda *_: 0)(*args)
        mips['stub_calls'](self.u, (mips['STUBS'] + 8 * i for i in range(len(CALLS))), answer, 6)

    def run(self, *argv):
        at = ARGS + 0x100
        for i, arg in enumerate(argv):
            self.u.mem_write(at, arg + b'\0')
            mips['word'](self.u, ARGS + 4 * i, at)
            at += len(arg) + 1
        return mips['call'](self.u, self.main, len(argv), ARGS)

    def text(self, address): return bytes(self.u.mem_read(address, 256)).split(b'\0')[0]
    def words(self, address, *values): self.u.mem_write(address, struct.pack(f'<{len(values)}I', *values))
    def names(self): return [call[0] for call in self.log]
    def memcpy(self, to, source, n, *_): self.u.mem_write(to, bytes(self.u.mem_read(source, n))); return to
    def memset(self, to, value, n, *_): self.u.mem_write(to, bytes([value & 255]) * n); return to


class Keys(Q2):
    """/dev/input's event devices, each its name and the keys held on it, None if they can't be read; None: no such device."""
    def __init__(self, programs, *devices):
        super().__init__(programs/'boot')
        self.devices = devices
        self.u.mem_write(mips['STACK'] - 0x1000, b'\xff' * 0x1000)  # what an earlier call left there

    def open(self, path, *_):
        n = int(self.text(path).removeprefix(b'/dev/input/event'))
        return 10 + n if n < len(self.devices) and self.devices[n] else -1

    def ioctl(self, fd, request, out, *_):
        name, held = self.devices[fd - 10]
        if request == 0x40204506: self.u.mem_write(out, name.ljust(32, b'\0'))  # EVIOCGNAME(32), _IOC_READ being 2 on MIPS
        else:
            assert request == 0x40204518                                        # EVIOCGKEY(32)
            if held is None: return -1
            self.u.mem_write(out, sum(1 << key for key in held).to_bytes(32, 'little'))
        return 32

    def strcmp(self, a, b, *_): return self.text(a) != self.text(b)


BUTTONS = b'md-gpio-keys'


@pytest.mark.parametrize('devices, held', [
    ([(BUTTONS, [PLAY])], True),
    ([(BUTTONS, [])], False),
    ([(BUTTONS, [NEXT, PLAY - 8, PLAY + 8])], False),                 # another button
    ([(BUTTONS, [NEXT, PLAY])], True),                                # and with one
    ([(b'touch', [PLAY]), (BUTTONS, [])], False),                     # another device's key of that number
    ([None, (b'touch', []), (BUTTONS, [PLAY])], True),                # whichever event the buttons are
    ([*[(b'touch', [])] * 7, (BUTTONS, [PLAY])], True),
    ([(b'touch', [])], False), ([], False), ([(BUTTONS, None)], False),  # no buttons, or no word from them: as not held
])
def test_play_pause_held_at_power_on_is_told_from_the_q2_s_own_buttons(programs, devices, held):
    assert Keys(programs, *devices).run(b'q2boot') == (0 if held else 1)


class Screen(Q2):
    """The framebuffer, ffmpeg's pipe and the clock (ms). Frame n's row y is that clip's n << 16 | y all along. slow: the ms
    a frame takes to come. shown: each picture put on the screen, as (ms, its page's first row, the frame there)."""
    def __init__(self, programs, frames: float = 3, slow=(), pid=77, status=0):
        super().__init__(programs/'startup_play')
        self.var = [W, H, W, 2 * H, 0, 0, 32, 0, 16, *[0] * 31]  # fb_var_screeninfo
        self.fix = [0] * 17                                      # fb_fix_screeninfo: its smem_len and line_length
        self.fix[5], self.fix[11] = 2 * H * W * 4, W * 4
        self.frames, self.slow, self.pid, self.status = frames, dict(slow), pid, status
        self.now, self.sent, self.shown, self.torn = 1000, 0, [], False

    def play(self): return self.run(b'q2startup', CLIP)

    def ioctl(self, fd, request, out, *_):
        if request == 0x4600: self.words(out, *self.var)    # FBIOGET_VSCREENINFO
        elif request == 0x4602: self.words(out, *self.fix)  # FBIOGET_FSCREENINFO
        else:
            assert request == 0x4606                        # FBIOPAN_DISPLAY
            self.var = list(struct.unpack('<40I', self.u.mem_read(out, 160)))
            self.show()
        return 0

    def show(self):
        top = SCREEN + self.var[5] * self.fix[11]
        frame = mips['read'](self.u, top) >> 16
        for y in range(H): assert self.u.mem_read(top + y * self.fix[11], W * 4) == self.row(frame, y)
        self.shown.append((self.now, self.var[5], frame))

    def row(self, frame, y): return struct.pack('<I', frame << 16 | y) * W

    def read(self, fd, out, n, *_):
        """A pipe's: 64 KB at most, and what comes needn't end where a frame does."""
        size = W * 4 * H
        frame, at = divmod(self.sent, size)
        if self.sent >= self.frames * size:
            assert ('close', 6) in [call[:2] for call in self.log], 'it waits for ever: the pipe has a writer left, itself'
            return 0
        if not at: self.now += self.slow.get(frame, 0)
        first = at // (W * 4)
        rows = b''.join(self.row(frame, y) for y in range(first, min(first + 53, H)))
        part = rows[at % (W * 4):][:min(n, 65536, int(self.frames * size) - self.sent)]
        self.u.mem_write(out, part)
        self.sent += len(part)
        return len(part)

    def memcpy(self, to, source, n, *_):
        super().memcpy(to, source, n)
        page = SCREEN + self.var[5] * self.fix[11]
        self.torn |= page <= to < page + H * self.fix[11]
        return to

    def clock_gettime(self, clock, out, *_):
        assert clock == 1  # CLOCK_MONOTONIC: the wall clock may be set meanwhile
        self.words(out, self.now // 1000, self.now % 1000 * 1000000)
        return 0

    def mmap(self, _, *args):
        assert args == (self.fix[5], 3, 1, 4, 0)  # all of /dev/fb0, to read and write, MAP_SHARED
        return SCREEN

    def usleep(self, us, *_): self.now += us // 1000; return 0
    def pipe2(self, out, flags, *_):
        assert flags == 0x80000  # O_CLOEXEC: with a read end of its own, ffmpeg would wait on a full pipe, and q2startup on ffmpeg
        self.words(out, 5, 6)
        return 0

    def open(self, path, *_): return 4 if self.text(path) == b'/dev/fb0' else -1
    def malloc(self, *_): return FRAME
    def fork(self, *_): return self.pid
    def getpid(self, *_): return 70
    def getppid(self, *_): return 70
    def waitpid(self, pid, out, *_): self.words(out, self.status); return pid


@pytest.mark.parametrize('first', [0, H])
def test_a_clip_s_frames_are_shown_in_turn_each_drawn_on_the_page_not_on_the_screen(programs, first):
    q2 = Screen(programs, frames=4, slow={0: 300})
    q2.var[5] = first
    other = H - first
    assert q2.play() == 0 and not q2.torn
    assert q2.shown == [(1300, other, 0), (1340, first, 1), (1380, other, 2), (1420, first, 3)]


def test_a_longer_clip_ends_after_five_seconds(programs):
    q2 = Screen(programs, frames=130)
    assert q2.play() == 0
    assert [frame for _, _, frame in q2.shown] == list(range(125)) and q2.now == 1000 + 124 * FRAME_MS


def test_a_frame_a_whole_interval_late_is_skipped_and_the_clip_catches_up(programs):
    """Frame 2 comes 60 ms after it's due and frame 5 39 ms after, which is still its own time."""
    q2 = Screen(programs, frames=7, slow={2: 100, 5: 79})
    assert q2.play() == 0 and not q2.torn
    assert [(t - 1000, frame) for t, _, frame in q2.shown] == [(0, 0), (40, 1), (140, 3), (160, 4), (239, 5), (240, 6)]
    assert [page for _, page, _ in q2.shown] == [H, 0] * 3


def test_a_frame_cut_short_is_not_shown(programs):
    q2 = Screen(programs, frames=2.5)
    assert q2.play() == 0 and [frame for *_, frame in q2.shown] == [0, 1]


def test_rows_go_by_the_framebuffer_s_own_pitch(programs):
    q2 = Screen(programs)
    q2.fix[5], q2.fix[11] = 2 * H * 1344, 1344
    assert q2.play() == 0 and [frame for *_, frame in q2.shown] == [0, 1, 2]


def test_a_framebuffer_with_one_page_is_drawn_on_without_a_pan(programs):
    q2 = Screen(programs)
    q2.var[3], q2.fix[5] = H, H * W * 4
    assert q2.play() == 0 and q2.shown == []
    q2.show()
    assert q2.shown == [(1000 + 2 * FRAME_MS, 0, 2)]


@pytest.mark.parametrize('field, value', [(0, 376), (1, 320), (3, H - 1), (4, 1), (5, 100), (6, 16), (8, 0)])
def test_any_other_screen_is_left_as_it_is(programs, field, value):
    """Its size, its panning, its depth or its red elsewhere: the first frame S11 shows stays."""
    q2 = Screen(programs)
    q2.var[field] = value
    assert q2.play() == 1 and set(q2.names()) == {'open', 'ioctl'}


@pytest.mark.parametrize('field, value', [(5, 2 * H * W * 4 - 1), (11, W * 4 - 4)])
def test_a_framebuffer_too_small_for_its_pages_is_left_as_it_is(programs, field, value):
    q2 = Screen(programs)
    q2.fix[field] = value
    assert q2.play() == 1 and set(q2.names()) == {'open', 'ioctl'}


@pytest.mark.parametrize('frames, status, code', [(3, 0, 0), (0, 0, 1), (0, 8 << 8, 1), (3, 8 << 8, 8), (3, 9, 137)])
def test_it_says_how_the_clip_ended(programs, frames, status, code):
    """1 when no frame came; else ffmpeg's own code, or 128 and the signal that ended it."""
    q2 = Screen(programs, frames=frames, status=status)
    assert q2.play() == code and len(q2.shown) == frames
    assert ('close', 5) == q2.log[-2][:2] and q2.log[-1][:2] == ('waitpid', 77)  # no more read: ffmpeg can't wait on a full pipe


def test_ffmpeg_ends_with_the_player_and_writes_to_the_pipe(programs):
    q2 = Screen(programs, pid=0)
    assert q2.play() == 127  # execv came back
    child = q2.log[q2.names().index('fork') + 1:]
    # root goes first: the kernel forgets the death signal when a process's user changes
    assert [name for name, *_ in child] == ['setgroups', 'setgid', 'setuid', 'prctl', 'getppid', 'dup2', 'fcntl', 'execv', '_exit']
    assert child[0][1:3] == (0, 0) and child[1][1] == child[2][1] == build.APP_UID  # in no group at all
    child = child[3:]
    assert child[0][1:3] == (1, 9)     # PR_SET_PDEATHSIG, SIGKILL
    assert child[2][1:3] == (6, 3)     # the pipe's end to write
    assert child[3][1:4] == (3, 2, 0)  # F_SETFD: kept open in ffmpeg
    path, argv = child[4][1:3]
    args: list[bytes] = []
    while p := mips['read'](q2.u, argv + 4 * len(args)): args.append(q2.text(p))
    assert q2.text(path) == args[0] == b'/usr/bin/ffmpeg'
    source = args.index(b'-i')
    assert args[source + 1] == CLIP and b'-noautorotate' in args[:source]
    assert args[args.index(b'-t', 0, source) + 1] == b'5'
    assert args[args.index(b'-map') + 1] == b'0:v:0'
    assert args[args.index(b'-vf') + 1] == b'transpose=clock,format=bgra,crop=%d:%d:0:0' % (W, H)
    assert args[args.index(b'-r') + 1] == b'%d' % (1000 // FRAME_MS)
    assert args[args.index(b'-frames:v') + 1] == b'%d' % (5000 // FRAME_MS)
    assert args[-3:] == [b'-f', b'rawvideo', b'pipe:3']


@pytest.mark.parametrize('call', ['setgroups', 'setgid', 'setuid'])
def test_ffmpeg_does_not_start_as_root(programs, monkeypatch, call):
    """A clip whose decoder can't leave root isn't played: the picture stays, as for one ffmpeg can't read."""
    monkeypatch.setattr(Screen, call, lambda *_: -1, raising=False)
    q2 = Screen(programs, pid=0)
    assert q2.play() == 126 and q2.log[-2][0] == call and 'execv' not in q2.names()


def test_ffmpeg_does_not_start_once_the_player_is_gone(programs, monkeypatch):
    """S90play's time limit may end the player before its child has asked to end with it."""
    monkeypatch.setattr(Screen, 'getppid', lambda *_: 1)
    q2 = Screen(programs, pid=0)
    assert q2.play() == 1 and 'execv' not in q2.names()
