"""patch/navigation.c's UI loop and key path, with system.c's Standby limit and boot logo and ratings.c's card copy of
the ratings: Rockbox's hand-over, Bluetooth's absolute volume, the loop's pacing, the input gates, Key Tone, the
setting editors and Classic's Set Time, and the key release's list navigation (ringnav)."""
import calendar
import ctypes as C
import random
import re
import struct

import pytest

import host
from conftest import NAVIGATION_SOURCE, O, Config, Deques, Files, Game, Rows, block, claim, fnv1a, high_halves, key_event, libc

KEY_CENTER, KEY_PREV, KEY_NEXT, KEY_PLAY, KEY_RETURN = (O[k] for k in ('KEY_CENTER', 'KEY_PREV', 'KEY_NEXT', 'KEY_PLAY', 'KEY_RETURN'))
KEY_BACK_BTN, KEY_FWD_BTN = O['KEY_BACK_BTN'], O['KEY_FWD_BTN']
DOWN, UP, LONG = O['EVT_KEY_DOWN'], O['EVT_KEY_UP'], O['EVT_KEY_LONG']
STOP = 11
REC_ID, REC_PATH, REC_ALBUM, REC_ALBUM_ARTIST, REC_CUE_START = (O[k] for k in ('REC_ID', 'REC_PATH', 'REC_ALBUM', 'REC_ALBUM_ARTIST', 'REC_CUE_START'))
REC_NAME, REC_TYPE = O['REC_NAME'], O['REC_TYPE']
NAVIGATION_C = NAVIGATION_SOURCE


def define(name):
    """A number navigation.h or a unit of it #defines for itself (offsets.inc doesn't carry it): the watchdog's are
    system.c's."""
    return int(host.tools_build.need(re.search(r'#define %s (\w+)' % name, NAVIGATION_C), 'no %s in navigation.h or its units' % name)[1], 0)


WDT_START, WDT_STOP, WDT_FEED = (define(k) for k in ('WDT_START', 'WDT_STOP', 'WDT_FEED'))  # the watchdog's ioctls
SHORT_LIST_MAX, LIST_FIRST_MS = define('SHORT_LIST_MAX'), define('LIST_FIRST_MS')


class Clock:
    """time_now_ms, moved by the test."""
    def __init__(self, fw, now=100000):
        self.now = now
        fw.mock('time_now_ms', lambda *_: self.now)


def toasts(fw):
    seen = []
    fw.mock('navigator_to_with_context', lambda name, info, *_: seen.append(C.string_at(info + 8)) and 0)
    return seen


@pytest.fixture
def stock_bytes():
    """Stock's fixed addresses a test writes, put back after: conftest's map outlives a load."""
    saved = []
    def at(address, size=4):
        claim(address)
        saved.append((address, C.string_at(address, size)))
        C.memset(address, 0, size)
        return address
    yield at
    for address, data in reversed(saved):
        C.memmove(address, data, len(data))


# Standby limit (docs/internals.md#standby-limit).
RTC_NOW, RTC_ALARM, STATE = '/sys/class/rtc/rtc0/since_epoch', '/sys/class/rtc/rtc0/wakealarm', '/mnt/data/q2-state'
LIMITS = [0, O['STANDBY_LIMIT_1'], O['STANDBY_LIMIT_2'], O['STANDBY_LIMIT_3'], O['STANDBY_LIMIT_4']]


class Rtc(Files):
    """The RTC in sysfs: since_epoch its seconds, wakealarm an alarm as text, which the kernel refuses
    (EBUSY, at the close's write) while another is set; 0 clears it."""
    def __init__(self, fw, now=1_700_000_000, clock=True):
        super().__init__(fw)
        self.clock, self.alarm, self.writes, self.refuse = clock, 0, [], False
        self.now = now

    @property
    def now(self):
        return self._now

    @now.setter
    def now(self, value):
        self._now = value
        if self.clock:
            self.files[RTC_NOW] = b'%d\n' % value

    def fclose(self, f, *_):
        path, _, written = self.open[f]
        if path != RTC_ALARM:
            return super().fclose(f)
        del self.open[f]
        at = int(written)
        self.writes.append(at)
        if self.refuse or (at and self.alarm):
            return -1
        self.alarm = at
        return 0


def standby(fw, rtc, limit, slept, result=7):
    """ringnav_standby with Standby limit's choice, the suspend lasting slept seconds."""
    Config(fw, STANDBYLIMIT=b'%d' % limit)
    seen = {}
    def suspend(*_):
        seen['state'] = rtc.files.get(STATE)
        rtc.now += slept
        return result
    fw.mock('stock_standby_trampoline', suspend)
    return fw.fn('ringnav_standby', C.c_int)(), seen


@pytest.mark.parametrize('limit', [1, 2, 3, 4])
def test_standby_sets_the_alarm_its_limit_ahead_and_clears_it_after(fw, st, limit):
    rtc = Rtc(fw)
    start = rtc.now
    assert standby(fw, rtc, limit, 60)[0] == 7
    assert rtc.writes == [0, start + LIMITS[limit] * 3600, 0] and rtc.alarm == 0


@pytest.mark.parametrize('slept, off', [(LIMITS[1] * 3600, 1), (LIMITS[1] * 3600 + 1, 1), (LIMITS[1] * 3600 - 1, 0), (10, 0)])
def test_only_a_resume_at_the_alarm_powers_off(fw, power, slept, off):
    standby(fw, Rtc(fw), 1, slept)
    assert power('standby_off').value == off
    shown = []
    fw.mock('navigator_to', lambda name, *_: shown.append(C.string_at(name)) and 0)
    fw.fn('system__standby_poll', None)()
    assert shown == ([b'poweroff_page'] if off else []) and power('standby_off').value == 0


@pytest.mark.parametrize('cable, status', [(1, 1), (0, 2)])
def test_a_cable_or_music_keeps_the_q2_on_after_the_alarm(fw, power, cable, status):
    standby(fw, Rtc(fw), 1, LIMITS[1] * 3600)
    fw.var('g_usbdet_value', C.c_ubyte).value = cable
    fw.mock('mclGetPlayStatus', lambda *_: status)
    fw.fn('system__standby_poll', None)()
    assert not fw.calls('navigator_to') and power('standby_off').value == 0  # the next Standby counts afresh


def test_without_a_limit_standby_is_stocks(fw, power):
    rtc = Rtc(fw)
    assert standby(fw, rtc, 0, 99999, result=-3)[0] == -3
    assert rtc.writes == [] and power('standby_off').value == 0 and len(fw.calls('stock_standby_trampoline')) == 1


def test_an_unreadable_clock_leaves_standby_stocks(fw, power):
    rtc = Rtc(fw, clock=False)
    standby(fw, rtc, 3, 99999)
    assert rtc.writes == [] and power('standby_off').value == 0


def test_an_alarm_the_rtc_refuses_never_powers_off(fw, power):
    rtc = Rtc(fw)
    rtc.refuse = True
    standby(fw, rtc, 1, 99999)
    assert rtc.writes == [0] and power('standby_off').value == 0  # the clear failed: nothing armed


def test_an_alarm_left_set_is_cleared_first(fw, power):
    rtc = Rtc(fw)
    rtc.alarm = 123
    standby(fw, rtc, 1, LIMITS[1] * 3600)
    assert power('standby_off').value == 1


def test_the_suspend_is_recorded_and_the_watchdog_sleeps_through_it(fw, power):
    rtc = Rtc(fw)
    power('wdt').value = 9
    _, seen = standby(fw, rtc, 1, 10)
    assert b'power:suspending' in seen['state']
    ioctls = [(c[1][0], c[1][1] & 0xffffffff) for c in fw.calls('fw_ioctl')]
    assert ioctls == [(9, WDT_STOP), (9, WDT_START)]  # stopped before, started after
    assert power('suspended').value == 0
    fw.fn('system__state_poll', None)()
    assert b'power:running' in rtc.files[STATE]


def test_a_failed_state_record_retries_after_30_s_and_stops_once_written(fw):
    disk, clock = Files(fw), Clock(fw, now=0)
    poll = fw.fn('system__state_poll', None)
    disk.fail_rename = True
    poll()
    disk.fail_rename = False
    clock.now = 29999
    poll()
    assert STATE not in disk.files and len(fw.calls('fw_rename')) == 1
    clock.now += 1
    poll()
    assert b'power:running' in disk.files[STATE]
    clock.now += 30000
    poll()
    assert len(fw.calls('fw_rename')) == 2


def test_standby_records_the_suspend_even_during_a_state_record_retry_wait(fw):
    rtc = Rtc(fw)
    Clock(fw)
    rtc.fail_rename = True
    fw.fn('system__state_poll', None)()
    rtc.fail_rename = False
    _, seen = standby(fw, rtc, 0, 10)
    assert b'power:suspending' in seen['state']
    fw.fn('system__state_poll', None)()
    assert b'power:running' in rtc.files[STATE]


# The boot logo (docs/boot.md).
LOGO_SRC, LOGO_DST, LOGO_ROT = '/mnt/mmc/Q2Pod/boot/boot-logo.jpg', '/mnt/data/boot-logo.jpg', '/tmp/boot-logo.jpg'


def jpeg(w, h, marker=0xc0, bits=8, parts=3, before=b'', tag=b''):
    """A JPEG's header as far as the frame: SOI, JFIF, any segments before, the frame, an empty scan."""
    app0 = b'\xff\xe0' + struct.pack('>H', 16) + b'JFIF\0\1\1\0\0\1\0\1\0\0'
    com = b'\xff\xfe' + struct.pack('>H', 2 + len(tag)) + tag if tag else b''
    frame = b'\xff' + bytes([marker]) + struct.pack('>HBHHB', 8 + 3 * parts, bits, h, w, parts)
    frame += b''.join(bytes([i + 1, 0x11, 0]) for i in range(parts))
    return b'\xff\xd8' + app0 + com + before + frame + b'\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00' + b'\xff\xd9'


def jpeg_size(fw, data):
    block = C.create_string_buffer(data, len(data) or 1)
    return fw.fn('jpeg_size', C.c_uint, C.c_void_p, C.c_uint)(block, len(data))


@pytest.mark.parametrize('w, h', [(320, 375), (375, 320), (1, 1), (0xffff, 0xffff)])
def test_jpeg_size_is_the_frames_width_and_height(fw, w, h):
    assert jpeg_size(fw, jpeg(w, h)) == w << 16 | h


@pytest.mark.parametrize('kind', [dict(marker=0xc2), dict(marker=0xc1), dict(bits=12), dict(parts=1), dict(parts=4)])
def test_jpeg_size_refuses_what_display_logo_cant_draw(fw, kind):
    assert jpeg_size(fw, jpeg(320, 375, **kind)) == 0  # progressive, extended, 12-bit, grey, CMYK


@pytest.mark.parametrize('w, h', [(0, 375), (320, 0)])
def test_jpeg_size_refuses_an_empty_frame(fw, w, h):
    assert jpeg_size(fw, jpeg(w, h)) == 0


def test_jpeg_size_passes_fill_bytes_restarts_and_tables(fw):
    dht = b'\xff\xc4' + struct.pack('>H', 5) + b'\0\0\0'  # a table, in the frame markers' range
    assert jpeg_size(fw, jpeg(320, 375, before=b'\xff\xff\xff\xd0\xff\x01' + dht)) == 320 << 16 | 375


@pytest.mark.parametrize('data', [b'', b'\xff', b'\xff\xd8', b'\x89PNG\r\n', b'\xff\xd8\xff\xda\0\2', b'\xff\xd8\xff\xd9',
                                  b'\xff\xd8\xff\xd8', b'\xff\xd8\xff\x00', b'\xff\xd8\x00\xff\xc0', b'\xff\xd8\xff\xff'])
def test_jpeg_size_of_no_frame_is_zero(fw, data):
    assert jpeg_size(fw, data) == 0


def test_jpeg_size_agrees_with_the_builders_check(fw):
    """tools/build.py's jpeg_size checks a --logo the same way: its answer, any bytes."""
    rng = random.Random(0x10e0)
    seeds = [jpeg(320, 375), jpeg(375, 320, tag=b'x' * 9), jpeg(320, 375, before=b'\xff\xd3'), jpeg(5, 7, parts=1)]
    for _ in range(3000):
        data = bytearray(rng.choice(seeds))
        for _ in range(rng.randrange(4)):
            if not data:
                break
            at = rng.randrange(len(data))
            kind = rng.randrange(3)
            if kind == 0:
                data[at] = rng.choice([0, 0xff, 0xc0, 0xd9, 0xda, 1, 0xd0, rng.randrange(256)])
            elif kind == 1:
                del data[at:]
            else:
                data[at:at] = bytes([0xff] * rng.randrange(1, 3))
        try:
            w, h = host.tools_build.jpeg_size(bytes(data))
            want = w << 16 | h
        except (ValueError, IndexError, struct.error):
            want = 0
        assert jpeg_size(fw, bytes(data)) == want, bytes(data)


class Card(Files):
    """The card and flash as files, access() and stat() too (o32: size word 12, mtime word 16; access fails as a read
    open does); ffmpeg as a child that writes rot (or fails)."""
    def __init__(self, fw, files=None):
        super().__init__(fw, files)
        self.rot, self.status, self.pid, self.mtime = None, 0, 4321, {}
        fw.mock('fw_access', self.access)
        fw.mock('fw___xstat', self.stat)
        fw.mock('fw_fork', lambda *_: self.pid)
        fw.mock('fw_waitpid', self.wait)

    def access(self, path, *_):
        if not self.fail_open and C.string_at(path).decode() in self.files:
            return 0
        self.errno()[0] = self.fail_open or 2
        return -1

    def stat(self, version, path, info, *_):
        path = C.string_at(path).decode()
        if path not in self.files:
            return -1
        words = (C.c_uint * 36).from_address(info)
        words[12], words[16] = len(self.files[path]), self.mtime.get(path, 1)
        return 0

    def wait(self, pid, status, *_):
        if self.rot is not None:
            self.files[LOGO_ROT] = self.rot
        C.c_int.from_address(status).value = self.status
        return pid


def logo_sync(fw, power):
    fw.fn('system__logo_sync', C.c_void_p, C.c_void_p)(None)
    err = power('logo_err', C.c_void_p).value
    return C.string_at(err) if err else None


def test_no_card_logo_brings_the_stock_logo_back(fw, power):
    card = Card(fw, {LOGO_DST: jpeg(320, 375)})
    Mounts(fw, card)
    power('logo_busy').value = 1
    assert logo_sync(fw, power) is None and LOGO_DST not in card.files and power('logo_busy').value == 0


@pytest.mark.parametrize('mounted, eio', [(True, True), (False, False), (False, True)])
def test_a_card_logo_not_seen_keeps_the_copy(fw, power, mounted, eio):
    """Only a mounted card whose file answers ENOENT takes the copy away: not another error, nor a card gone since the
    mount."""
    card = Card(fw, {LOGO_DST: jpeg(320, 375)})
    Mounts(fw, card, mounted)
    card.fail_open = 5 if eio else 0
    assert logo_sync(fw, power) is None and LOGO_DST in card.files


def test_a_portrait_logo_is_kept_on_flash(fw, power):
    logo = jpeg(320, 375, tag=b'mine')
    card = Card(fw, {LOGO_SRC: logo, LOGO_DST: jpeg(320, 375, tag=b'old')})
    assert logo_sync(fw, power) is None and card.files[LOGO_DST] == logo
    assert not fw.calls('fw_fork') and LOGO_DST + '.tmp' not in card.files


def test_the_same_logo_is_not_written_again(fw, power):
    logo = jpeg(320, 375)
    card = Card(fw, {LOGO_SRC: logo, LOGO_DST: logo})
    assert logo_sync(fw, power) is None and card.files[LOGO_DST] == logo
    opens = [C.string_at(c[1][1]) for c in fw.calls('fw_fopen') if C.string_at(c[1][0]) != b'/proc/mounts']
    assert opens == [b'rb', b'rb', b'rb', b'rb']  # read both, wrote nothing (中文版：language_sync 先探 .pod-zh 的 q2app；card theme 再读 mounts)


@pytest.mark.parametrize('size, accepted', [(512 * 1024, True), (512 * 1024 + 1, False)])
def test_a_boot_logo_of_512_kb_is_taken_and_a_larger_one_is_not(fw, power, size, accepted):
    """docs/boot.md: a baseline JPEG, at most 512 KB."""
    old = jpeg(320, 375, tag=b'old')
    logo = jpeg(320, 375).ljust(size, b'\0')
    card = Card(fw, {LOGO_SRC: logo, LOGO_DST: old})
    assert (logo_sync(fw, power) is None) == accepted
    assert card.files[LOGO_DST] == (logo if accepted else old)


def test_a_landscape_logo_is_turned_upright_by_ffmpeg(fw, power):
    card = Card(fw, {LOGO_SRC: jpeg(375, 320)})
    card.rot = jpeg(320, 375, tag=b'turned')
    assert logo_sync(fw, power) is None and card.files[LOGO_DST] == card.rot
    assert LOGO_ROT not in card.files  # the temporary goes
    assert fw.calls('fw_waitpid')[0][1][0] == card.pid


@pytest.mark.parametrize('status, rot', [(1 << 8, jpeg(320, 375)), (0, None), (0, jpeg(375, 320))])
def test_a_failed_turn_keeps_the_old_logo_and_says_so(fw, power, status, rot):
    old = jpeg(320, 375, tag=b'old')
    card = Card(fw, {LOGO_SRC: jpeg(375, 320), LOGO_DST: old})
    card.status, card.rot = status, rot
    assert logo_sync(fw, power) and card.files[LOGO_DST] == old


def test_no_fork_keeps_the_old_logo(fw, power):
    old = jpeg(320, 375, tag=b'old')
    card = Card(fw, {LOGO_SRC: jpeg(375, 320), LOGO_DST: old})
    card.pid = -1
    assert logo_sync(fw, power) and card.files[LOGO_DST] == old and not fw.calls('fw_waitpid')


def test_a_hung_turn_is_killed_at_the_limit_and_the_logo_thread_ends(fw, power):
    """An ffmpeg that never ends is killed at FF_WAIT_MS (10 s): the old logo stays, nothing is said (the file was
    not refused: "must be a 320x375 JPEG" would be untrue) and logo_busy clears, so the next mount copies again."""
    old = jpeg(320, 375, tag=b'old')
    card = Card(fw, {LOGO_SRC: jpeg(375, 320), LOGO_DST: old})
    card.rot, clock, killed = jpeg(320, 375, tag=b'turned'), Clock(fw, now=0), []
    fw.mock('sleep_ms', lambda ms, *_: setattr(clock, 'now', clock.now + ms))
    fw.mock('chapter_kill', lambda pid, sig, *_: killed.append((pid, sig)))

    def wait(pid, status, *_):
        if not killed:
            return 0  # still running (a blocking wait too: answered, so an endless one fails rather than hangs)
        card.status = 9
        return card.wait(pid, status)
    fw.mock('fw_waitpid', wait)
    power('logo_busy').value = 1
    assert logo_sync(fw, power) is None and card.files[LOGO_DST] == old and killed == [(card.pid, 9)]
    assert 10000 <= clock.now <= 10020 and power('logo_busy').value == 0 and LOGO_ROT not in card.files


def test_the_child_runs_ffmpeg_on_the_card_logo(fw, power):
    card = Card(fw, {LOGO_SRC: jpeg(375, 320)})
    card.pid = 0
    logo_sync(fw, power)
    assert [C.string_at(c[1][0]) for c in fw.calls('fw_execl')] == [b'/usr/bin/ffmpeg']  # stock's ffmpeg
    assert [c[1][0] for c in fw.calls('child_exit')] == [127]  # exec failed: the child ends
    assert C.string_at(fw.calls('fw_open')[0][1][0]) == b'/proc/self/oom_score_adj'  # the OOM killer's first


@pytest.mark.parametrize('logo', [jpeg(320, 376), jpeg(640, 750), jpeg(320, 375, marker=0xc2), b'not a jpeg', b'\xff\xd8' + b'\0' * (512 * 1024)])
def test_a_logo_of_another_kind_is_refused_and_the_old_one_kept(fw, power, logo):
    old = jpeg(320, 375, tag=b'old')
    card = Card(fw, {LOGO_SRC: logo, LOGO_DST: old})
    assert logo_sync(fw, power) and card.files[LOGO_DST] == old and not fw.calls('fw_fork')


def test_a_save_that_fails_says_so_differently_and_leaves_no_tmp(fw, power):
    card = Card(fw, {LOGO_SRC: jpeg(320, 376)})
    refused = logo_sync(fw, power)
    card.files[LOGO_SRC], card.fail_rename = jpeg(320, 375), True
    failed = logo_sync(fw, power)
    assert failed and failed != refused and LOGO_DST + '.tmp' not in card.files and LOGO_DST not in card.files


class Mounts:
    """/proc/mounts with the card in or out; pthread_create runs the thread there and then, or fails."""
    def __init__(self, fw, card, mounted=True):
        self.mounted, self.fail, self.started = mounted, False, []
        card.files['/proc/mounts'] = b''
        self.card = card
        self.set(mounted)
        fw.mock('fw_pthread_create', self.create)

    def set(self, mounted):
        self.mounted = mounted
        self.card.files['/proc/mounts'] = (b'/dev/root / squashfs ro 0 0\n' +
                                           (b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n' if mounted else b'') +
                                           b'tmpfs /tmp tmpfs rw 0 0\n')

    def create(self, tid, attr, start, arg, *_):
        self.started.append(start)
        if self.fail:
            return 11
        C.CFUNCTYPE(C.c_void_p, C.c_void_p)(start)(arg)
        return 0


@pytest.mark.parametrize('marker_first', [False, True], ids=['together', 'marker-first'])
def test_a_slow_card_remount_after_standby_refreshes_space_while_the_toasts_are_quiet(fw, marker_first):
    clock, rtc = Clock(fw), Rtc(fw)
    mounts = Mounts(fw, rtc)  # one Files serves the RTC and /proc/mounts
    status = C.c_int.from_address(O['CARD_STATUS'])
    toast = C.c_byte.from_address(O['CARD_TOAST'])
    check = fw.fn('ringnav_cardmount', C.c_int)
    fw.mock('stock_cardmount_trampoline', lambda *_: 0)
    status.value = 1
    check()
    assert len(fw.calls('get_tfcard_memory')) == 1

    standby(fw, rtc, 0, 60)
    # Stock reports the card gone. Its /tmp/mmc_add marker can return a poll before the mount.
    mounts.set(False)
    status.value, toast.value = 0, 1
    check()
    assert toast.value == 0
    status.value, toast.value = 1, 1
    if marker_first:
        check()
        assert toast.value == 0 and len(fw.calls('get_tfcard_memory')) == 1

    # About and the cover worker need the new reading even before the quiet period ends.
    clock.now += O['CARD_QUIET_MS'] // 2
    mounts.set(True)
    check()
    assert toast.value == 0 and len(fw.calls('get_tfcard_memory')) == 2
    clock.now += O['CARD_QUIET_MS']
    check()
    assert len(fw.calls('get_tfcard_memory')) == 2


def test_card_space_is_read_once_per_mount_even_when_the_marker_arrives_first(fw):
    card = Card(fw)
    mounts = Mounts(fw, card, mounted=False)
    usb = fw.var('g_usblink_status', C.c_ubyte)
    status = C.c_int.from_address(O['CARD_STATUS'])
    status.value = 0
    fw.mock('stock_cardmount_trampoline', lambda *_: 7)
    check = fw.fn('ringnav_cardmount', C.c_int)

    def polls(reads):
        assert check() == check() == 7
        assert len(fw.calls('get_tfcard_memory')) == reads

    polls(0)
    status.value = 1
    polls(0)
    mounts.set(True)
    polls(1)
    status.value = 0
    mounts.set(False)
    polls(1)
    status.value = 1
    mounts.set(True)
    polls(2)
    usb.value = 2  # USB storage can keep the marker
    polls(2)
    usb.value = 0
    mounts.set(False)
    polls(2)
    mounts.set(True)
    polls(3)
    assert not fw.calls('fw_access')


def logo_poll(fw):
    fw.fn('system__logo_poll', None)()


@pytest.mark.parametrize('busy', ['confirm', 'power-off', 'game'])
def test_the_offer_to_finish_downloads_comes_once_the_question_power_off_or_game_is_over(fw, power, st, busy):
    card = Card(fw, {'/mnt/mmc/.tidal/.paused': b'11\n'})
    Mounts(fw, card)
    said = []
    fw.mock('navigator_to_with_context', lambda page, ctx, *_: said.append(C.string_at(ctx + 8)))
    fw.var('g_backlight_status', C.c_ubyte).value = fw.var('g_usbdet_value', C.c_ubyte).value = 1
    state = {'confirm': st('confirm_win', C.c_void_p), 'power-off': fw.var('g_poweroff_state', C.c_ubyte),
             'game': fw.var('addon__gm', C.c_int)}[busy]  # its first field, the game's pid
    logo_poll(fw)
    offer = fw.fn('system__offer_downloads', None)
    state.value = 1
    offer()
    assert not said
    state.value = 0
    offer(), offer()
    assert said == [b'Finish paused downloads in Tidal Downloads']


def test_the_offer_to_finish_downloads_waits_for_the_card_and_an_unlocked_screen(fw, power):
    clock = Clock(fw)
    card = Card(fw, {'/mnt/mmc/.tidal/.paused': b'11\n'})
    mounts = Mounts(fw, card, mounted=False)
    offer = fw.fn('system__offer_downloads', None)
    said = []
    fw.mock('navigator_to_with_context', lambda page, ctx, *_: said.append(C.string_at(ctx + 8)))
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    cable = fw.var('g_usbdet_value', C.c_ubyte)
    cable.value = 1
    logo_poll(fw)
    offer()
    mounts.set(True)
    clock.now += O['CHARGE_POLL_MS']
    logo_poll(fw)
    locked = fw.var('g_lockscreen_pageflag', C.c_ubyte)
    locked.value = 1
    offer()
    assert not said
    locked.value = 0
    offer()
    offer()
    assert said == [b'Finish paused downloads in Tidal Downloads']
    cable.value = 0
    offer()
    cable.value = 1
    offer()
    assert len(said) == 2 and not fw.calls('fw_sem_post')


@pytest.mark.parametrize('paused', [True, False])
def test_the_charger_offers_to_finish_downloads_only_when_some_were_paused(fw, stock_bytes, paused):
    """Through the UI loop's own passes, as a Q2 put on the charger runs them."""
    loop = Loop(fw, stock_bytes)
    Mounts(fw, Card(fw, {'/mnt/mmc/.tidal/.paused': b'11\n'} if paused else {}))
    said = []
    fw.mock('navigator_to_with_context', lambda page, ctx, *_: said.append(C.string_at(ctx + 8)) or 0)
    for cable in 0, 1:
        fw.var('g_usbdet_value', C.c_ubyte).value = cable
        for _ in range(4):
            loop(O['CHARGE_POLL_MS'])
        assert said == ([b'Finish paused downloads in Tidal Downloads'] if paused and cable else [])


def test_the_card_mounting_lit_syncs_the_logo(fw, power):
    clock = Clock(fw)
    card = Card(fw, {LOGO_SRC: jpeg(320, 375)})
    mounts = Mounts(fw, card)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    logo_poll(fw)
    assert mounts.started == [C.cast(fw.lib.system__logo_sync, C.c_void_p).value]
    assert card.files[LOGO_DST] == card.files[LOGO_SRC] and power('logo_busy').value == 0
    assert C.c_int.in_dll(fw.lib, 'ratings__rc_due').value == 1  # another card: its ratings copy is due
    clock.now += O['CHARGE_POLL_MS']
    logo_poll(fw)
    assert len(mounts.started) == 1  # still the same mount


def test_dark_the_mount_waits_for_the_screen(fw, st):
    Clock(fw)
    mounts = Mounts(fw, Card(fw, {}))
    logo_poll(fw)
    assert mounts.started == []
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    logo_poll(fw)
    assert len(mounts.started) == 1


def test_the_card_is_looked_at_every_charge_poll(fw, st):
    clock = Clock(fw)
    card = Card(fw, {})
    mounts = Mounts(fw, card, mounted=False)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    logo_poll(fw)
    mounts.set(True)
    clock.now += O['CHARGE_POLL_MS'] - 1
    logo_poll(fw)
    assert mounts.started == []
    clock.now += 1
    logo_poll(fw)
    assert len(mounts.started) == 1
    mounts.set(False)
    clock.now += O['CHARGE_POLL_MS']
    logo_poll(fw)
    mounts.set(True)  # USB storage's end mounts it again
    clock.now += O['CHARGE_POLL_MS']
    logo_poll(fw)
    assert len(mounts.started) == 2


def test_a_thread_that_cant_start_is_tried_again(fw, power):
    clock = Clock(fw)
    mounts = Mounts(fw, Card(fw, {}))
    mounts.fail = True
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    logo_poll(fw)
    assert power('logo_busy').value == 0 and power('logo_mounted').value == 0
    mounts.fail = False
    clock.now += O['CHARGE_POLL_MS']
    logo_poll(fw)
    assert len(mounts.started) == 2 and power('logo_mounted').value == 1


def test_a_running_sync_holds_the_poll(fw, power):
    Clock(fw)
    mounts = Mounts(fw, Card(fw, {}))
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    power('logo_busy').value = 1
    logo_poll(fw)
    assert mounts.started == [] and not fw.calls('fw_fopen')


def test_the_syncs_failure_is_toasted_once(fw, power):
    clock = Clock(fw)
    seen = toasts(fw)
    card = Card(fw, {LOGO_SRC: b'not a jpeg'})
    Mounts(fw, card)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    logo_poll(fw)
    err = power('logo_err', C.c_void_p).value
    assert seen == [] and err  # the thread's; the next pass on the UI thread shows it
    clock.now += 1
    logo_poll(fw)
    clock.now += 1
    logo_poll(fw)
    assert seen == [C.string_at(err)] and not power('logo_err', C.c_void_p).value


LOGO_BAD = 'Boot logo must be a 320x375 JPEG'


def power_on(fw, power, clock):
    """A power-on's polls, lit with the card mounted: what was toasted. A toast's dialog runs the UI loop, which polls
    again inside it, so a message still set would toast inside its own toast: three levels are run, not for ever."""
    for field in ('logo_at', 'logo_mounted'):
        power(field).value = 0  # a fresh boot's state (.scratch starts zeroed)
    seen, depth = [], [0]
    def toast(name, info, *_):
        seen.append(C.string_at(info + 8).decode())
        if depth[0] < 3:
            depth[0] += 1
            clock.now += O['CHARGE_POLL_MS']
            logo_poll(fw)
            depth[0] -= 1
        return 0
    fw.mock('navigator_to_with_context', toast)
    for _ in range(4):
        clock.now += O['CHARGE_POLL_MS']
        logo_poll(fw)
    return seen


# an invalid card logo: its message once, boot goes on (a detached thread), the old logo kept; each later power-on
# with the same file says nothing, and a changed file is reported again
def test_an_invalid_card_logo_says_so_once_and_boot_goes_on(fw, power):
    clock = Clock(fw)
    old = jpeg(320, 375, tag=b'old')
    card = Card(fw, {LOGO_SRC: jpeg(640, 480), LOGO_DST: old})
    mounts = Mounts(fw, card)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    for boot in range(3):
        assert power_on(fw, power, clock) == ([LOGO_BAD] if boot == 0 else []), boot  # once, not each power-on
        assert card.files[LOGO_DST] == old and power('logo_busy').value == 0 and not power('logo_err', C.c_void_p).value
    assert len(mounts.started) == 3 and len(fw.calls('fw_pthread_detach')) == 3  # one sync a power-on, detached
    card.mtime[LOGO_SRC] = 2  # saved again: another file
    assert power_on(fw, power, clock) == [LOGO_BAD] and power_on(fw, power, clock) == []


# a stat that fails (the card pulled) records nothing: the file is reported at each power-on, never filed as {0, 0}
def test_a_failed_stat_records_nothing(fw, power):
    clock = Clock(fw)
    card = Card(fw, {LOGO_SRC: jpeg(640, 480)})
    Mounts(fw, card)
    fw.mock('fw___xstat', lambda *_: -1)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    assert [power_on(fw, power, clock) for _ in range(2)] == [[LOGO_BAD]] * 2
    assert '/mnt/data/boot-logo.bad' not in card.files


# a good logo or none at a power-on between forgets the refused file: the same bad file put back is reported again
@pytest.mark.parametrize('between', [jpeg(320, 375), None], ids=['good', 'none'])
def test_a_good_logo_or_none_between_lets_the_bad_one_be_reported_again(fw, power, between):
    clock = Clock(fw)
    bad = jpeg(640, 480)
    card = Card(fw, {LOGO_SRC: bad})
    Mounts(fw, card)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    assert power_on(fw, power, clock) == [LOGO_BAD]
    if between is None:
        del card.files[LOGO_SRC]
    else:
        card.files[LOGO_SRC] = between
    assert power_on(fw, power, clock) == []
    card.files[LOGO_SRC] = bad
    assert power_on(fw, power, clock) == [LOGO_BAD]


@pytest.mark.parametrize('mounts, mounted', [(b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n', 1), (b'/dev/sda1 /mnt/mmc2 vfat rw 0 0\n', 0),
                                             (b'x /mnt/mmc/a vfat\n', 0), (b'', 0), (None, 0)])
def test_card_mounted_reads_proc_mounts(fw, mounts, mounted):
    Files(fw, {} if mounts is None else {'/proc/mounts': mounts})
    assert fw.fn('card_mounted', C.c_int)() == mounted


PARTS = b'major minor  #blocks  name\n\n  31        0       1024 mtdblock0\n 179        0 2147483648 mmcblk4\n'
@pytest.mark.parametrize('parts, dev', [
    (PARTS + b' 179        1     204800 mmcblk4p1\n 179        2 2147245056 mmcblk4p2\n', b'/dev/mmcblk4p2'),  # a Mac's
    (PARTS + b' 179        1 2147479552 mmcblk4p1\n', b'/dev/mmcblk4p1'),  # one partition, as most cards
    (PARTS, None), (None, None)])  # an unpartitioned card, or no list: stock's search
def test_the_cards_volume_is_its_largest_partition(fw, parts, dev):
    """USB storage exports, and remounts at its end, the partition q2mount mounts: stock's first was a Mac-formatted
    card's EFI partition."""
    Files(fw, {} if parts is None else {'/proc/partitions': parts})
    fw.mock('stock_mountdev_trampoline', lambda out, *_: C.memmove(out, b'/dev/mmcblk4\0', 13) and 1)
    out = C.create_string_buffer(64)
    assert fw.fn('ringnav_mountdev', C.c_int, C.c_char_p)(out) == 1
    assert out.value == (dev or b'/dev/mmcblk4') and len(fw.calls('stock_mountdev_trampoline')) == (dev is None)


@pytest.mark.parametrize('fails, mounted, gone, tries', [(0, 1, 0, 1), (99, 0, 0, 1), (3, 1, 0, 4), (99, 1, 3, 3),
                                                        (99, 1, 0, 20), (0, 2, 0, 2), (3, 2, 0, 5)])
def test_the_cards_unmount_retries_then_remounts_read_only_and_detaches(fw, fails, mounted, gone, tries):
    """A sync, then stock's command each 100 ms while the card is still in /proc/mounts (gone: the try it leaves
    after), up to 20 tries; then the holders' record, the read-only remount, a sync and umount -l, whose result is
    returned. mounted: two are partitions of one size, the second over the first, and a try takes off one."""
    mounts = Mounts(fw, Files(fw), mounted)
    log, left, layers = [], [fails], [mounted]
    def system(cmd, *_):
        cmd = C.string_at(cmd).decode()
        log.append(cmd)
        if cmd == 'umount /mnt/mmc':
            left[0] -= 1
            if fails - left[0] == gone:
                mounts.set(False)
            if left[0] >= 0:
                return 1
            layers[0] -= 1
            mounts.set(layers[0] > 0)
            return 0
        return 7 if cmd == 'umount -l /mnt/mmc' else 0
    fw.mock('fw_system', system)
    fw.mock('fw_usleep', lambda us, *_: log.append(us))
    result = fw.fn('ringnav_card_umount', C.c_int, C.c_char_p)(b'umount /mnt/mmc')
    expect = ['sync'] + [x for i in range(tries) for x in ([100000] if i else []) + ['umount /mnt/mmc']]
    if tries < 20:
        assert log == expect and result == 0
    else:
        assert log[:len(expect)] == expect and result == 7
        busy, remount, sync, detach = log[len(expect):]
        assert 'q2-card-busy' in busy and remount == 'mount -o remount,ro /mnt/mmc 2>>/mnt/data/q2-card-busy'
        assert (sync, detach) == ('sync', 'umount -l /mnt/mmc')


@pytest.mark.parametrize('usb', [2, 0], ids=['usb-storage', 'standby'])
def test_an_upload_that_starts_writing_during_the_unmount_is_ended(fw, usb):
    """One past q2cgi's card check when ringnav_usbmode ended the others: its head starts only now, and would write on
    under the computer. Standby's unmount ends no upload."""
    mounts = Mounts(fw, Files(fw), True)
    log, uploads = [], [1]
    def system(cmd, *_):
        cmd = C.string_at(cmd).decode()
        log.append(cmd)
        if cmd == 'killall -q head':
            uploads.clear()
        if cmd == 'umount /mnt/mmc' and uploads:
            return 256
        if cmd.startswith('umount '):
            mounts.set(False)
        return 0
    fw.mock('fw_system', system)
    fw.mock('fw_usleep', lambda us, *_: log.append(us))
    fw.var('g_usblink_status', C.c_ubyte).value = usb
    assert fw.fn('ringnav_card_umount', C.c_int, C.c_char_p)(b'umount /mnt/mmc') == 0 and not mounts.mounted
    if usb:
        assert log == ['sync', 'umount /mnt/mmc', 'killall -q head', 100000, 'umount /mnt/mmc']  # its page cleans up in the wait
    else:
        assert log.count('umount /mnt/mmc') == 20 and log[-1] == 'umount -l /mnt/mmc' and 'killall -q head' not in log


@pytest.mark.parametrize('end', ['busy', 'mounted', 'removed', 'idle', 'writer', 'standby'])
def test_only_a_reader_outlasting_usb_storage_needs_another_mount(fw, end):
    """A detached read-only volume refuses the usual read-write mount until its last reader closes."""
    clock, usb = Clock(fw), fw.var('g_usblink_status', C.c_ubyte)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    card = Card(fw, {'/proc/partitions': PARTS + b' 179 1 204800 mmcblk4p1\n 179 2 2147245056 mmcblk4p2\n'})
    mounts, tries = Mounts(fw, card), []

    def system(cmd, *_):
        cmd = C.string_at(cmd)
        if cmd == b'umount /mnt/mmc' and end != 'idle':
            return 256
        if cmd.startswith(b'mount -o remount,ro') and end == 'writer':
            return 256
        if cmd.startswith(b'umount '):
            mounts.set(False)
        if cmd.startswith(b'q2mount '):
            tries.append(cmd)
            if len(tries) == 1:
                return 256  # still held on the first poll after disconnect
            mounts.set(True)
        return 0
    fw.mock('fw_system', system)
    usb.value = 0 if end == 'standby' else 2
    assert fw.fn('ringnav_card_umount', C.c_int, C.c_char_p)(b'umount /mnt/mmc') == 0
    card.files['/tmp/mmc_add'] = b''
    logo_poll(fw)
    assert not mounts.mounted and not tries
    if end == 'mounted':
        mounts.set(True)  # stock's mount worked
    if end == 'removed':
        del card.files['/tmp/mmc_add']
    for state in (3, 0, 0):  # USB exit, unplugged, then another poll after the successful retry
        usb.value = state
        clock.now += O['CHARGE_POLL_MS']
        logo_poll(fw)
    assert tries == ([b'q2mount /dev/mmcblk4p2'] * 2 if end == 'busy' else [])
    assert mounts.mounted == (end in ('mounted', 'busy'))


def test_a_card_a_reader_held_through_usb_storage_comes_back_with_the_cable_still_in(fw):
    """USB storage left, not unplugged (g_usblink_status 3, charging on): the music is there without pulling the cable."""
    clock, usb = Clock(fw), fw.var('g_usblink_status', C.c_ubyte)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    card = Card(fw, {'/proc/partitions': PARTS + b' 179 1 204800 mmcblk4p1\n 179 2 2147245056 mmcblk4p2\n'})
    mounts = Mounts(fw, card)

    def system(cmd, *_):
        cmd = C.string_at(cmd)
        if cmd == b'umount /mnt/mmc':
            return 256  # the reader has it: detached read-only instead
        if cmd.startswith((b'umount ', b'q2mount ')):
            mounts.set(cmd.startswith(b'q2mount '))
        return 0
    fw.mock('fw_system', system)
    usb.value = 2
    fw.fn('ringnav_card_umount', C.c_int, C.c_char_p)(b'umount /mnt/mmc')
    card.files['/tmp/mmc_add'] = b''
    logo_poll(fw)
    assert not mounts.mounted
    usb.value = 3
    clock.now += O['CHARGE_POLL_MS']
    logo_poll(fw)
    assert mounts.mounted


# The card's copy of the ratings (docs/internals.md#ratings).
RC_FILE, RC_MINE = '/mnt/mmc/.q2/data/ratings.tsv', '/mnt/data/ringnav-ratings-card'
RC_HEADER = b'#song\thearts\tpath\tcue_start\n#album\thearts\tname\talbum_artist\tfolder\n#artist\thearts\tname\n'


def rc_end(read=None):
    """The last line of a copy that names every rating its Q2 has: the mark, then the hash of the last copy that Q2
    read to its end (read), zeros with none."""
    return b'#end %08x\n' % (0 if read is None else fnv1a(read))


RC_END = rc_end()


def key_line(hearts, k, key):
    """A rating the copy names by its table k and key alone (ratings.c rc_key)."""
    return b'key\t%d\t%d\t%08x\n' % (hearts, k, key & ~7)
MOUNTED = b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'


class RcTable(C.Structure):
    _fields_ = [('words', C.c_void_p), ('bits', C.c_void_p), ('n', C.c_uint)]


class Rc(C.Structure):
    _fields_ = [('db', C.c_void_p), ('rated', RcTable * 3),
                *((k, C.c_uint) for k in 'len cap at'.split()), ('out', C.c_void_p),
                *((k, C.c_int) for k in 'table last rows oom'.split()), ('gen', C.c_uint),
                ('fav', C.c_void_p), ('favs', C.c_uint), ('pos', C.c_uint),
                ('mine', C.c_uint * 4), ('file', C.c_uint * 2), *((k, C.c_int) for k in 'dirty behind skip'.split()),
                ('got', C.c_void_p * 4), ('gots', C.c_uint * 4), *((k, C.c_int) for k in 'mark over apply changed'.split())]


def record(keep, path=None, album=None, artist=None, cue=0, rid=0):
    """A library record as the copy builds one from a row: path, album, album artist, CUE start."""
    r = C.create_string_buffer(0x60)
    for off, s in ((REC_PATH, path), (REC_ALBUM, album), (REC_ALBUM_ARTIST, artist)):
        if s is not None:
            keep.append(C.create_string_buffer(s))
            struct.pack_into('<Q', r, off, C.addressof(keep[-1]))
    struct.pack_into('<i', r, REC_CUE_START, cue)
    struct.pack_into('<i', r, REC_ID, rid)
    keep.append(r)
    return r


class Library:
    """The ratings, kept by the firmware's own rate_keep, and stock's database as the copy queries it:
    myfav and songtable rows (id, fileurl, time, album, albumsonger, songer), sqlite_master knowing songtable;
    a My Fav row also keeps its name and end. on_card holds the card's files as their folders' listings
    (toolsLoadDirectory) have them, which access finds with the card's other files, lists logs each folder listed; stock's batch add puts a song's record into My
    Fav unless a row of its name, path, start and end is there (adds logs each, with the card's copy as it was then),
    and nothing while locked, as checkFavExist then finds. Stock's query of My Fav's rows by id (path_query) gives
    each as a record, and its delete takes out the row of a record's name, path, start and end (deletes logs each,
    with the adds made by then), unless kept; the pass's look for the row by its id finds it, or fails with cant_ask."""
    ROW = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_int, C.POINTER(C.c_char_p), C.POINTER(C.c_char_p))

    def __init__(self, fw, files=None):
        self.fw, self.keep = fw, []
        self.card = Files(fw, files if files is not None else {})
        self.card.files['/proc/mounts'] = MOUNTED
        self.clock = Clock(fw)
        self.myfav, self.songs, self.scanned, self.sql = [], [], True, []
        fw.mock('sqlite3_open', self.open_db)
        fw.mock('sqlite3_exec', self.exec_db)
        self.keep_fn = fw.fn('rate_keep', C.c_int, C.c_int, C.c_uint, C.c_int)
        self.listen_key = fw.fn('listen_key', C.c_uint, C.c_void_p)
        self.album_id = fw.fn('album_id', C.c_uint, C.c_void_p)
        self.poll = fw.fn('ratings_copy_poll', None)
        self.rows, self.adds, self.on_card, self.lists, self.locked = Rows(fw), [], [], [], False
        self.deletes, self.kept_rows, self.cant_ask, self.recs = [], False, False, {}
        fw.mock('stock_dbquery_trampoline', self.fav_page)
        fw.mock('deleteMusicFromFav', self.unfav)
        fw.mock('_create_vector', lambda *_: 0x7e)  # the add's own selection
        fw.mock('batch_add_file', self.add)
        fw.mock('checkFavExist', lambda r, *_: int(self.fav(r) in [f[1:3] + f[6:] for f in self.myfav]))
        fw.mock('toolsLoadDirectory', self.listing)
        fw.mock('fw_access', lambda path, *_: C.string_at(path) not in
                [self.fav(r)[0] for _, r in self.on_card] + [f.encode() for f in self.card.files])
        fw.mock('tk_str_start_with', lambda s, prefix, *_: C.string_at(s).startswith(C.string_at(prefix)))

    @staticmethod
    def fav(r):
        """A record's (path, start, name, end), as checkFavExist matches it."""
        path, name = (C.c_uint64.from_address(r + off).value for off in (REC_PATH, REC_NAME))
        start, end = struct.unpack_from('<ii', C.string_at(r + REC_CUE_START, 8))
        return (path and C.string_at(path), b'%d' % start, name and C.string_at(name), end)

    def add(self, cls, into, songs, select, dest, *_):
        """Stock's add (0x50331c): a song (type 8) alone, and not one already there (checkFavExist)."""
        self.adds.append((cls, into, select & 0xffffffff, dest, self.copy()))
        for r in self.rows[songs]:
            path, cue, name, end = self.fav(r)
            if C.c_int.from_address(r + REC_TYPE).value == 8 and not self.locked and \
                    (path, cue, name, end) not in [f[1:3] + f[6:] for f in self.myfav]:
                self.song(path, cue=int(cue), table=self.myfav, name=name, end=end)
        return 0

    def fav_page(self, db, sql, row, sort, *_):
        q = C.string_at(sql).decode()
        self.sql.append(q)
        last, limit = int(q.split('id>')[1].split()[0]), int(q.split('limit ')[1])
        into = self.fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value
        rows = [f for f in self.myfav if int(f[0]) > last][:limit]
        for f in rows:
            if f not in self.recs:
                self.recs[f] = self.file(f[1], f[6], int(f[2]), f[7], rid=int(f[0]), listed=False)
            self.rows.push(into, self.recs[f])
        return len(rows)

    def unfav(self, r, *_):
        self.deletes.append((self.fav(r), len(self.adds)))
        if not self.kept_rows:
            self.myfav[:] = [f for f in self.myfav if f[1:3] + f[6:] != self.fav(r)]
        return 1

    NAMES, PATHS, paths, used = 0, high_halves(0x40), {}, 0

    def file(self, path, name=None, cue=0, end=0, kind=8, rid=0, listed=True):
        """A file on the card, as its folder's listing has it: a CUE track with its own title, start and end. Stock's
        record holds 4-byte pointers a word apart and P() reads 8 here, so REC_NAME's high half is REC_PATH's low
        half: as test_addon.py's Songs, each name goes below 4 GB and each path on a page of its own at a multiple of
        4 GB (conftest.high_halves), kept for the session."""
        lib = Library
        lib.NAMES = lib.NAMES or libc.mmap(0, 0x10000, 3, 0x62, -1, 0)  # MAP_PRIVATE | MAP_ANONYMOUS | MAP_32BIT
        if path not in lib.paths:
            lib.paths[path] = lib.PATHS[len(lib.paths)] << 32
            assert libc.mmap(lib.paths[path], 0x1000, 3, 0x100022, -1, 0) == lib.paths[path]  # MAP_FIXED_NOREPLACE
            C.memmove(lib.paths[path], path + b'\0', len(path) + 1)
        name, at = (name or path.rsplit(b'/', 1)[1]) + b'\0', lib.NAMES + lib.used
        assert at + len(name) < lib.NAMES + 0x10000
        C.memmove(at, name, len(name))
        lib.used += len(name)
        r = C.create_string_buffer(0x60)
        struct.pack_into('<QI', r, REC_NAME, at, lib.paths[path] >> 32)  # the name; the path's high half
        struct.pack_into('<i', r, REC_TYPE, kind)
        struct.pack_into('<ii', r, REC_CUE_START, cue, end)
        struct.pack_into('<i', r, REC_ID, rid)
        self.keep.append(r)
        if listed:
            self.on_card.append((path.rsplit(b'/', 1)[0], C.addressof(r)))
        return C.addressof(r)

    def listing(self, folder, *_):
        folder, into = C.string_at(folder), self.fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value
        self.lists.append(folder)
        for r in [r for f, r in self.on_card if f == folder]:
            self.rows.push(into, r)
        return len(self.rows[into])

    def open_db(self, path, out, *_):
        C.c_void_p.from_address(out).value = 0x5150
        return 0

    def exec_db(self, db, sql, row, ctx, err, *_):
        q = C.string_at(sql).decode()
        self.sql.append(q)
        if q.startswith('PRAGMA'):
            return 0
        if 'sqlite_master' in q:
            rows = [(b'1',)] if self.scanned else []
        elif ' id=' in q:  # the look after a delete
            if self.cant_ask:
                return 1
            rows = [(b'1',)] * (q.split('id=')[1].encode() in [f[0] for f in self.myfav])
        else:
            last, limit = int(q.split('id>')[1].split()[0]), int(q.split('limit ')[1])
            table = self.myfav if ' from myfav ' in q else self.songs
            rows = [r[:6] for r in table if int(r[0]) > last][:limit]
        call = self.ROW(row)
        for r in rows:
            values = (C.c_char_p * len(r))(*r)
            if call(ctx, len(r), values, None):
                return 4  # SQLITE_ABORT
        return 0

    def song(self, path, album=b'', artist=b'', cue=0, table=None, songer=b'', name=None, end=0):
        table = self.songs if table is None else table
        table.append((b'%d' % (max([int(r[0]) for r in table], default=0) + 1), path, b'%d' % cue, album, artist, songer, name or path.rsplit(b'/', 1)[1], end))

    def rate(self, path, hearts, cue=0):
        assert self.keep_fn(0, self.listen_key(record(self.keep, path, cue=cue)), hearts) == 1

    def kept(self, k, key):
        return self.fw.fn('rate_kept', C.c_int, C.c_int, C.c_uint)(k, key)

    def words(self, k):
        """Table k's kept words, as its file has them."""
        name = ('/mnt/data/ringnav-ratings', '/mnt/data/ringnav-album-ratings', '/mnt/data/ringnav-artist-ratings')[k]
        return {w for w, in struct.iter_unpack('<I', self.card.files.get(name, b''))} - {0}

    def saves(self, since=0):
        """The /mnt/data files written since the call count since, in order."""
        return [C.string_at(a[0]).decode() for _, a in self.fw.calls('fw_fopen')[since:]
                if C.string_at(a[1]) == b'wb' and C.string_at(a[0]).startswith(b'/mnt/data/')]

    def rate_album(self, album, artist, path, hearts):
        assert self.keep_fn(1, self.album_id(record(self.keep, path, album, artist)), hearts) == 1

    def rc(self):
        return self.fw.var('ratings__rc', Rc)

    def run(self, polls=50):
        """The UI loop's passes, a second apart, until a pass has started and ended."""
        started = False
        for _ in range(polls):
            self.clock.now += 1000
            self.poll()
            started |= bool(self.rc().db)
            if started and not self.rc().db:
                return True
        return False

    def copy(self):
        return self.card.files.get(RC_FILE)


def test_the_song_filter_keeps_colliding_ratings_across_favourites_and_pages(fw, st):
    """All three share a filter bit. The favourite takes only its own rating. A miss using
    that bit takes nothing, and the last song is still found after a page of misses."""
    lib = Library(fw)
    fav, miss, last = (b'/mnt/mmc/%d.flac' % i for i in (450, 908, 3000))
    keys = [lib.listen_key(record(lib.keep, path)) >> 3 for path in (fav, miss, last)]
    assert len(set(keys)) == 3 and len({key & 32767 for key in keys}) == 1
    lib.rate(fav, 2)
    lib.rate(last, 4)
    lib.song(fav, table=lib.myfav)
    lib.song(miss)
    for i in range(64):
        lib.song(b'/mnt/mmc/other%d.flac' % i)
    lib.song(last)
    assert lib.run()
    assert lib.copy() == RC_HEADER + b'song\t5\t' + fav + b'\t\nsong\t4\t' + last + b'\t\n' + RC_END
    assert all(not t.bits and not t.words for t in lib.rc().rated)


@pytest.mark.parametrize('k', [0, 1, 2], ids=['song', 'album', 'artist'])
def test_rating_filter_checks_the_bit_and_falls_back_to_the_scan_without_memory(fw, st, k):
    """A clear bit skips the scan. Without the optional bitset the same table still works."""
    lib = Library(fw)
    key = lib.listen_key(record(lib.keep, b'/mnt/mmc/14113.flac'))  # the high bit of the last word
    assert lib.keep_fn(k, key, 3) == 1
    fw.fn('ratings__rc_begin', None)()
    table = lib.rc().rated[k]
    assert all(not t.bits and not t.words for i, t in enumerate(lib.rc().rated) if i != k)
    take = fw.fn('ratings__rc_take', C.c_int, C.c_int, C.c_uint)
    assert table.bits and table.n == 1
    bits = (C.c_uint * 1024).from_address(table.bits)
    bit = key >> 3 & 32767
    assert bit == 32767
    assert sum(w.bit_count() for w in bits) == 1 and bits[bit // 32] == 1 << (bit % 32)
    assert take(k, key ^ (1 << 18)) == 0 and table.n == 1  # different key sharing this bit
    bits[bit // 32] = 0
    assert take(k, key) == 0 and table.n == 1
    saved, table.bits = table.bits, None
    assert take(k, key) == 3 and table.n == 0
    table.bits = saved
    fw.fn('ratings__rc_end', None)()


def test_a_sparse_ratings_copy_keeps_the_last_valid_slot_in_order(fw):
    words = [0] * O['RATE_SLOTS']
    words[1], words[2], words[-1] = 0x101, 0x205, 0x304  # five hearts belong to My Fav
    lib = Library(fw, {'/mnt/data/ringnav-ratings': struct.pack(f'<{len(words)}I', *words)})
    assert lib.run()
    assert lib.copy() == RC_HEADER + key_line(1, 0, 0x100) + key_line(4, 0, 0x300) + RC_END


def test_my_fav_can_finish_the_copy_without_opening_the_library(fw, st):
    lib = Library(fw)
    lib.rate(b'/mnt/mmc/f.flac', 2)
    lib.song(b'/mnt/mmc/f.flac', table=lib.myfav)
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t5\t/mnt/mmc/f.flac\t\n' + RC_END
    assert not any('songtable' in q for q in lib.sql)


def test_the_card_copy_names_each_rated_song_and_album(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/Fav/f.flac', table=lib.myfav)
    lib.song(b'/mnt/mmc/A/1.flac', b'Album', b'Artist')
    lib.song(b'/mnt/mmc/A/2.flac', b'Album', b'Artist')
    lib.song(b'/mnt/mmc/B/3.flac', b'Other', b'Band')
    lib.rate(b'/mnt/mmc/A/2.flac', 3)
    lib.rate_album(b'Album', b'Artist', b'/mnt/mmc/A/1.flac', 4)
    assert lib.run()
    assert lib.copy() == RC_HEADER + (b'song\t5\t/mnt/mmc/Fav/f.flac\t\n'  # My Fav: 5 hearts
                                      b'album\t4\tAlbum\tArtist\t\n'        # the album, at its first song
                                      b'song\t3\t/mnt/mmc/A/2.flac\t\n' + RC_END)


def test_the_card_copy_names_each_rated_artist_once_by_either_tag(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/A/1.flac', b'Album', b'Paul McCartney', songer=b'Wings')
    lib.song(b'/mnt/mmc/A/2.flac', b'Album', b'Paul McCartney', songer=b'WINGS')
    lib.song(b'/mnt/mmc/B/1.flac', b'Other', b'', songer=b'Queen')
    artist_id = fw.fn('artist_id', C.c_uint, C.c_char_p)
    for name, hearts in ((b'wings', 5), (b'Paul McCartney', 2), (b'Nobody', 1)):  # Nobody: not in the library
        assert lib.keep_fn(2, artist_id(name), hearts) == 1
    assert lib.run()
    # Nobody isn't in the library: named by its key, so the copy is still whole
    assert lib.copy() == RC_HEADER + b'artist\t5\tWings\nartist\t2\tPaul McCartney\n' + key_line(1, 2, artist_id(b'Nobody')) + RC_END


@pytest.mark.parametrize('name', [b'Ban\td', b'Ban\nd', b'Ban\rd'])
def test_an_artist_whose_name_would_break_a_line_keeps_its_hearts_over_the_card(fw, st, name):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac', songer=name)
    key = fw.fn('artist_id', C.c_uint, C.c_char_p)(name)
    assert lib.keep_fn(2, key, 4) == 1
    assert lib.run() and lib.copy() == RC_HEADER + key_line(4, 2, key) + RC_END
    lib.keep_fn(2, key, 0)  # a reset, the card left in
    del lib.card.files[RC_MINE]
    fw.fn('ratings_copy_due', None)()
    assert lib.kept(2, key) == 0 and RC_FILE in lib.card.files
    assert lib.run() and lib.kept(2, key) == 4


def test_a_cue_track_keeps_its_start(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/live.flac', cue=0)
    lib.song(b'/mnt/mmc/live.flac', cue=245)
    lib.rate(b'/mnt/mmc/live.flac', 2, cue=245)
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t2\t/mnt/mmc/live.flac\t245\n' + RC_END


def test_an_album_without_its_artist_is_named_by_its_folder(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/Disc Set/CD2/t.flac', b'Set', b'')
    lib.rate_album(b'Set', b'', b'/mnt/mmc/Disc Set/CD2/t.flac', 5)
    assert lib.run() and lib.copy() == RC_HEADER + b'album\t5\tSet\t\t/mnt/mmc/Disc Set\n' + RC_END  # disc folders as one


def test_the_unknown_album_card_is_one_album(fw, st):
    lib = Library(fw)
    assert lib.keep_fn(1, lib.album_id(record(lib.keep, rid=-1)), 2) == 1
    lib.song(b'/mnt/mmc/x.flac')
    assert lib.run() and lib.copy() == RC_HEADER + b'album\t2\tUnknown Album\t\t\n' + RC_END


def test_a_name_with_a_tab_or_a_line_break_is_named_by_its_key(fw, st):
    """Written as spaces, it would read back under another key (scrobble_tag): its table and key say it whole."""
    lib = Library(fw)
    path = b'/mnt/mmc/a\tb\nc.flac'
    lib.song(path, b'X\tY', b'Z\r')
    lib.rate(path, 1)
    lib.rate_album(b'X\tY', b'Z\r', path, 3)
    assert lib.run()
    song, album = lib.listen_key(record(lib.keep, path)), lib.album_id(record(lib.keep, path, b'X\tY', b'Z\r'))
    assert lib.copy() == RC_HEADER + key_line(1, 0, song) + key_line(3, 1, album) + RC_END


def test_a_rating_whose_song_left_the_library_is_named_by_its_key(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/here.flac')
    lib.rate(b'/mnt/mmc/here.flac', 4)
    lib.rate(b'/mnt/mmc/gone.flac', 2)
    gone = lib.listen_key(record(lib.keep, b'/mnt/mmc/gone.flac'))
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t4\t/mnt/mmc/here.flac\t\n' + key_line(2, 0, gone) + RC_END


def test_before_the_first_scan_my_fav_alone(fw, st):
    lib = Library(fw)
    lib.scanned = False
    lib.song(b'/mnt/mmc/f.flac', table=lib.myfav)
    lib.rate(b'/mnt/mmc/r.flac', 3)
    r = lib.listen_key(record(lib.keep, b'/mnt/mmc/r.flac'))
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t5\t/mnt/mmc/f.flac\t\n' + key_line(3, 0, r) + RC_END
    assert not [q for q in lib.sql if 'from songtable where' in q]


def test_pages_of_64_rows_walk_the_whole_library(fw, st):
    lib = Library(fw)
    for i in range(200):
        lib.song(b'/mnt/mmc/%03d.flac' % i)
    lib.rate(b'/mnt/mmc/199.flac', 2)
    assert lib.run()
    pages = [q for q in lib.sql if 'from songtable where' in q]
    assert [int(q.split('id>')[1].split()[0]) for q in pages] == [0, 64, 128, 192]
    assert lib.copy() == RC_HEADER + b'song\t2\t/mnt/mmc/199.flac\t\n' + RC_END


def test_the_pass_stops_paging_once_every_rating_is_found(fw, st):
    lib = Library(fw)
    for i in range(200):
        lib.song(b'/mnt/mmc/%03d.flac' % i)
    lib.rate(b'/mnt/mmc/005.flac', 2)
    assert lib.run()
    assert len([q for q in lib.sql if 'from songtable where' in q]) == 1


def test_an_unchanged_copy_is_not_written_again(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    assert lib.run()
    opened = len(fw.calls('fw_fopen'))
    fw.fn('ratings_copy_due', None)()
    assert lib.run() and not [c for c in fw.calls('fw_fopen')[opened:] if C.string_at(c[1][1]) != b'rb']


def test_a_shorter_copy_keeps_the_longer_one_as_dot_1(fw, st):
    longer = RC_HEADER + b'x\n' * 6  # lines of no kind this firmware knows: passed over
    lib = Library(fw, {RC_FILE: longer})
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    assert lib.run()
    assert lib.card.files[RC_FILE + '.1'] == longer
    assert lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + rc_end(longer)


def test_a_failed_migration_rotates_ratings_at_the_root_only(fw, st):
    path = '/mnt/mmc/.ratings.tsv'
    longer = RC_HEADER + b'x\n' * 6
    lib = Library(fw, {path: longer})
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    assert lib.run() and lib.card.files[path + '.1'] == longer
    assert lib.card.files[path] == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + rc_end(longer)
    assert RC_FILE not in lib.card.files and RC_FILE + '.1' not in lib.card.files


def test_a_dot_1_with_more_lines_still_is_kept(fw, st):
    longest, longer = RC_HEADER + b'x\n' * 9, RC_HEADER + b'x\n' * 3
    lib = Library(fw, {RC_FILE: longer, RC_FILE + '.1': longest})
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    assert lib.run() and lib.card.files[RC_FILE + '.1'] == longest
    assert lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + rc_end(longer)


def test_a_longer_copy_replaces_without_a_dot_1(fw, st):
    lib = Library(fw, {RC_FILE: RC_HEADER})
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    assert lib.run() and RC_FILE + '.1' not in lib.card.files
    assert lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + rc_end(RC_HEADER)


def test_a_copy_that_cant_be_written_leaves_the_old_one(fw, st):
    lib = Library(fw, {RC_FILE: RC_HEADER})
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    lib.card.fail_rename = True
    assert lib.run() and lib.copy() == RC_HEADER and RC_FILE + '.tmp' not in lib.card.files
    lib.card.fail_rename = False
    assert lib.run() and lib.copy() != RC_HEADER


@pytest.mark.parametrize('failed', ['backup', 'install', 'restore'])
def test_a_failed_ratings_replacement_keeps_the_old_copy_and_retries(fw, failed):
    original = RC_HEADER + b'x\n' * 5
    lib = Library(fw, {RC_FILE: original, RC_MINE: fnv_mine(original)})
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)

    def rename(old, new, *_):
        src, dst = C.string_at(old).decode(), C.string_at(new).decode()
        if failed == 'backup' and dst == RC_FILE + '.1':
            return -1
        if dst == RC_FILE and (failed == 'restore' or (failed == 'install' and src == RC_FILE + '.tmp')):
            return -1
        return lib.card.rename(old, new)

    fw.mock('fw_rename', rename)
    assert lib.run() and RC_FILE + '.tmp' not in lib.card.files
    assert lib.card.files[RC_MINE] == fnv_mine(original)
    assert lib.card.files[RC_FILE + '.1' if failed == 'restore' else RC_FILE] == original
    fw.mock('fw_rename', lib.card.rename)
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + RC_END
    assert lib.card.files[RC_FILE + '.1'] == original


@pytest.mark.parametrize('retry', ['timer', 'busy', 'rating', 'card', 'scan'])
def test_a_card_that_takes_no_ratings_copy_is_tried_three_times_then_less_often(fw, st, retry):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    lib.card.fail_rename = True
    start = lib.clock.now
    for attempt in (1, 2, 3):
        assert lib.run(10) and lib.rc().at == start + attempt * 5000
    assert not lib.run(45) and len(fw.calls('sqlite3_open')) == 3
    lib.clock.now = lib.rc().at + 599999
    lib.poll()
    assert not lib.rc().db and len(fw.calls('sqlite3_open')) == 3
    lib.clock.now += 1
    if retry == 'busy':
        st('last_input', C.c_uint).value = lib.clock.now
        lib.poll()
        assert not lib.rc().db
        lib.clock.now += 5000
    lib.poll()
    assert lib.rc().db and len(fw.calls('sqlite3_open')) == 4
    assert lib.run(10) and not lib.copy()  # still full, so the next pass is ten minutes away too
    lib.card.fail_rename = False
    if retry == 'rating':
        lib.rate(b'/mnt/mmc/a.flac', 4)
    elif retry == 'card':
        fw.fn('ratings_card_away', None)()
    elif retry == 'scan':
        C.c_uint.in_dll(fw.lib, 'library_gen').value += 1
    else:
        lib.clock.now = lib.rc().at + 599999
        lib.poll()
        assert not lib.rc().db
        lib.clock.now += 1
        lib.poll()
        assert lib.rc().db
    assert lib.run(10) and len(fw.calls('sqlite3_open')) == 5
    assert b'song\t%d\t/mnt/mmc/a.flac' % (4 if retry == 'rating' else 3) in lib.copy()


@pytest.mark.parametrize('path', [RC_FILE, '/mnt/mmc/.ratings.tsv'])
@pytest.mark.parametrize('restore', [True, False], ids=['restore', 'restore-refused'])
def test_a_failed_sync_of_the_rotated_ratings_copy_preserves_it_for_retry(fw, path, restore):
    original = RC_HEADER + b'x\n' * 5
    backup = path + '.1'
    lib = Library(fw, {path: original, RC_MINE: fnv_mine(original)})
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    card, synced = lib.card, []

    def sync(fd, *_):
        if card.open[fd][0] == backup:
            synced.append((card.files.get(path), card.files.get(backup)))
            if len(synced) == 1:
                card.fail_rename = not restore  # the move back can fail too
                return -1
            if not restore and len(synced) == 2:
                return -1  # renames work again, but the backup still won't sync
        return 0

    fw.mock('fw_fileno', lambda f, *_: f)
    fw.mock('fw_fsync', sync)
    assert lib.run() and synced == [(None, original)]
    assert not card.open and path + '.tmp' not in card.files
    assert card.files[RC_MINE] == fnv_mine(original)
    assert card.files[path if restore else backup] == original
    assert (backup if restore else path) not in card.files

    card.fail_rename = False
    if not restore:
        assert lib.run() and synced == [(None, original)] * 2
        assert not card.open and path not in card.files and path + '.tmp' not in card.files
        assert card.files[backup] == original and card.files[RC_MINE] == fnv_mine(original)

    assert lib.run()
    shorter = RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + RC_END
    assert card.files[path] == shorter and card.files[backup] == original
    assert card.files[RC_MINE] == fnv_mine(shorter)
    assert synced == [(None, original)] * (2 if restore else 3)


def test_the_ratings_copy_is_synced_under_its_final_name(fw):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    card, log = lib.card, []

    def rename(old, new, *_):
        log.append(('rename', C.string_at(new).decode()))
        return card.rename(old, new)

    fw.mock('fw_fileno', lambda f, *_: f)
    fw.mock('fw_fsync', lambda fd, *_: log.append(('fsync', card.open[fd][0])) or 0)
    fw.mock('fw_rename', rename)
    assert lib.run() and lib.copy() != RC_HEADER
    at = log.index(('rename', RC_FILE))
    assert ('fsync', RC_FILE + '.tmp') in log[:at] and log[at + 1] == ('fsync', RC_FILE)


class MineFaults:
    """A read error (EIO) at the open of RC_MINE, while bad; every other file as Files has it."""
    def __init__(self, lib):
        self.lib, self.bad = lib, True
        lib.fw.mock('fw_fopen', self.fopen)
        lib.fw.mock('fw_access', lib.card.access)

    def fopen(self, path, mode, *_):
        if self.bad and C.string_at(path) == RC_MINE.encode() and b'r' in C.string_at(mode):
            self.lib.card.errno()[0] = 5
            return 0
        return self.lib.card.fopen(path, mode)

    def polls(self, n):
        for _ in range(n):
            self.lib.clock.now += 5000
            self.lib.poll()


def rated_and_cleared(fw):
    """A song rated and copied to the card, then its rating cleared, before the next copy."""
    path, lib = b'/mnt/mmc/a.flac', Library(fw)
    lib.song(path)
    lib.rate(path, 3)
    assert lib.run() and b'a.flac' in lib.copy()
    lib.rate(path, 0)
    return lib, lib.listen_key(record(lib.keep, path))


def test_a_cleared_rating_stays_cleared_when_the_copys_record_cant_be_read(fw):
    """Without its record the card's copy passes for another Q2's, whose ratings are taken in."""
    lib, key = rated_and_cleared(fw)
    was, faults = lib.copy(), MineFaults(lib)
    faults.polls(2)
    assert lib.kept(0, key) == 0 and lib.copy() == was and not lib.rc().db and not lib.card.open
    faults.bad = False
    assert lib.run() and lib.kept(0, key) == 0 and b'a.flac' not in lib.copy()


def test_a_copys_record_that_stays_unreadable_is_set_aside_at_the_third_try_in_a_row(fw):
    lib, _ = rated_and_cleared(fw)
    faults = MineFaults(lib)
    faults.polls(2)
    faults.bad = False
    assert lib.run()
    faults.bad = True
    lib.rate(b'/mnt/mmc/a.flac', 4)
    faults.polls(2)
    assert RC_MINE + '.bad' not in lib.card.files  # the read between starts the count again
    faults.polls(1)
    assert RC_MINE + '.bad' in lib.card.files
    faults.bad = False
    assert lib.run() and b'a.flac' in lib.copy()


@pytest.mark.parametrize('error', ['open', 'read', 'close'])
def test_an_unreadable_ratings_copy_waits_for_a_retry(fw, error):
    theirs = b'song\t3\t/mnt/mmc/theirs.flac\t\n'
    original = RC_HEADER + theirs + RC_END
    lib = Library(fw, {RC_FILE: original})
    lib.song(b'/mnt/mmc/theirs.flac')
    lib.song(b'/mnt/mmc/mine.flac')
    lib.rate(b'/mnt/mmc/mine.flac', 4)
    card = lib.card

    def opened(path, mode, *_):
        if C.string_at(path) == RC_FILE.encode():
            card.errno()[0] = 5  # EIO
            return 0
        return card.fopen(path, mode)

    def closed(f, *_):
        failed = card.open[f][0] == RC_FILE
        card.fclose(f)
        return -1 if failed else 0

    if error == 'open':
        fw.mock('fw_fopen', opened)
    elif error == 'read':
        fw.mock('fw_fread', lambda p, size, n, f, *_: 0 if card.open[f][0] == RC_FILE else card.fread(p, size, n, f))
        fw.mock('fw_ferror', lambda f, *_: card.open[f][0] == RC_FILE)
    else:
        fw.mock('fw_fclose', closed)
    lib.clock.now += 5000
    lib.poll()
    assert not lib.rc().db and not card.open and lib.copy() == original and RC_MINE not in card.files
    fw.mock('fw_fopen', card.fopen)
    fw.mock('fw_fread', card.fread)
    fw.mock('fw_ferror', lambda *_: 0)
    fw.mock('fw_fclose', card.fclose)
    assert lib.run() and lib.copy() == RC_HEADER + theirs + b'song\t4\t/mnt/mmc/mine.flac\t\n' + rc_end(original)


@pytest.mark.parametrize('fault', ['seek', 'read', 'close', 'table'])
def test_another_q2_s_copy_not_read_to_its_end_stays_on_the_card(fw, st, fault):
    """docs/internals.md: a read that can't finish ends the pass unwritten with no hash kept, and the next one reads the
    file again. Here a later page of it fails, or the table it changed isn't saved."""
    first, last = b'/mnt/mmc/first.flac', b'/mnt/mmc/last.flac'
    line = b'song\t%d\t%s\t\n'
    theirs = RC_HEADER + line % (3, first) + b'# another line\n' * (2 * RC_LINE // 15) + line % (4, last) + RC_END
    lib = Library(fw, {RC_FILE: theirs})
    lib.song(first), lib.song(last)
    card = lib.card
    later: set[int] = set()  # the open file, while a page after the first is read through it

    def fread(p, size, n, f, *_):
        if n == RC_LINE and lib.rc().pos:
            later.add(f)
        return 0 if fault == 'read' and f in later else card.fread(p, size, n, f)

    def fclose(f, *_):
        failed = fault == 'close' and f in later
        later.discard(f)
        return card.fclose(f) or -failed
    fw.mock('fw_fread', fread), fw.mock('fw_fclose', fclose)
    fw.mock('fw_ferror', lambda f, *_: fault == 'read' and f in later)
    if fault == 'seek':
        fw.mock('fw_fseek', lambda f, at, whence, *_: -1 if lib.rc().pos else card.fseek(f, at, whence))
    elif fault == 'table':
        rename_fails_onto(lib, '/mnt/data/ringnav-ratings')
    assert lib.run(100)
    assert lib.copy() == theirs and RC_MINE not in card.files
    fw.mock('fw_fseek', card.fseek), fw.mock('fw_fread', card.fread), fw.mock('fw_ferror', lambda *_: 0)
    fw.mock('fw_fclose', card.fclose), fw.mock('fw_rename', card.rename)
    if fault == 'table':  # a read that failed is tried again by itself
        fw.fn('ratings_copy_due', None)()
    assert lib.run(100) and lib.words(0) == {lib.listen_key(record(lib.keep, first)) & ~7 | 3, lib.listen_key(record(lib.keep, last)) & ~7 | 4}
    assert lib.copy().startswith(RC_HEADER) and lib.copy().endswith(rc_end(theirs))


@pytest.mark.parametrize('unreadable', [RC_FILE, RC_FILE + '.1'])
def test_a_failed_comparison_preserves_both_ratings_copies(fw, unreadable):
    original, backup = RC_HEADER + b'x\n' * 5, RC_HEADER + b'y\n' * 3
    lib = Library(fw, {RC_FILE: original, RC_FILE + '.1': backup, RC_MINE: fnv_mine(original)})
    lib.rate(b'/mnt/mmc/mine.flac', 4)
    lib.clock.now += 5000
    lib.poll()  # already identified the card's copy
    fw.mock('fw_ferror', lambda f, *_: lib.card.open[f][0] == unreadable)
    assert lib.run() and lib.copy() == original and lib.card.files[RC_FILE + '.1'] == backup
    fw.mock('fw_ferror', lambda *_: 0)
    assert lib.run() and lib.copy() != original and lib.card.files[RC_FILE + '.1'] == original


def test_a_same_size_rating_change_is_written(fw, st):
    """The card's copy is compared byte for byte, not by its size: three hearts made four leave the file as long as it
    was, and it is written again. As many lines as before is no shorter copy: nothing goes to .1."""
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + RC_END
    lib.rate(b'/mnt/mmc/a.flac', 4)
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t4\t/mnt/mmc/a.flac\t\n' + RC_END
    assert RC_FILE + '.1' not in lib.card.files and RC_FILE + '.tmp' not in lib.card.files


def test_a_dot_1_with_as_many_lines_gives_way_to_the_longer_copy(fw, st):
    """.1 is kept only while it has more lines still: with as many, the copy being replaced takes its place."""
    longer, dot1 = RC_HEADER + b'x\n' * 3, RC_HEADER + b'y\n' * 3
    lib = Library(fw, {RC_FILE: longer, RC_FILE + '.1': dot1})
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    assert lib.run() and lib.card.files[RC_FILE + '.1'] == longer
    assert lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + rc_end(longer)


@pytest.mark.parametrize('rated', ['favourites', 'an album', 'an artist'])
def test_the_copy_reads_past_its_first_page_of_rows(fw, st, rated):
    """The rows come a page at a time. My Fav is read to its end, so its last favourite is in the copy; the library is
    read on while an album or an artist rated is still to find, so one found at its 70th song is too."""
    lib = Library(fw)
    for i in range(70 if rated == 'favourites' else 0):
        lib.song(b'/mnt/mmc/F/%02d.flac' % i, table=lib.myfav)
    for i in range(69):
        lib.song(b'/mnt/mmc/L/%02d.flac' % i, b'Other', b'Band', songer=b'Band')
    lib.song(b'/mnt/mmc/L/69.flac', b'Last', b'Band', songer=b'Guest')
    if rated == 'an album':
        lib.rate_album(b'Last', b'Band', b'/mnt/mmc/L/69.flac', 4)
    elif rated == 'an artist':
        assert lib.keep_fn(2, fw.fn('artist_id', C.c_uint, C.c_char_p)(b'Guest'), 2) == 1
    assert lib.run()
    assert lib.copy() == RC_HEADER + {
        'favourites': b''.join(b'song\t5\t/mnt/mmc/F/%02d.flac\t\n' % i for i in range(70)),
        'an album': b'album\t4\tLast\tBand\t\n',
        'an artist': b'artist\t2\tGuest\n'}[rated] + RC_END
    table = ' from myfav ' if rated == 'favourites' else ' from songtable '
    pages = [q for q in lib.sql if table in q]  # the fixture's 70 rows are more than a page, whatever its size
    assert len(pages) >= 2 and int(re.findall(r'limit (\d+)', pages[0])[0]) < 70


def test_a_library_rewritten_after_a_copy_makes_another_and_none_comes_unasked(fw, st):
    """library_gen moving on makes the copy due again, as a rescan can rename what the ratings name; with nothing
    changed, a dozen passes of the UI loop start none."""
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac', b'Album', b'Artist')
    lib.rate_album(b'Album', b'Artist', b'/mnt/mmc/a.flac', 4)
    assert lib.run() and lib.copy() == RC_HEADER + b'album\t4\tAlbum\tArtist\t\n' + RC_END
    passes = len(fw.calls('sqlite3_open'))
    assert not lib.run(12) and len(fw.calls('sqlite3_open')) == passes
    C.c_uint.in_dll(fw.lib, 'library_gen').value += 1
    assert lib.run() and len(fw.calls('sqlite3_open')) == passes + 1
    assert lib.copy() == RC_HEADER + b'album\t4\tAlbum\tArtist\t\n' + RC_END


def test_a_card_gone_by_the_end_makes_the_copy_due_again(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    lib.clock.now += 5000
    lib.poll()  # the pass starts
    assert lib.rc().db
    lib.card.files['/proc/mounts'] = b''  # shared over USB meanwhile
    assert lib.run() and lib.copy() is None and C.c_int.in_dll(fw.lib, 'ratings__rc_due').value == 1
    lib.card.files['/proc/mounts'] = MOUNTED
    assert lib.run(20) and lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + RC_END


def test_no_card_no_pass(fw, st):
    lib = Library(fw)
    lib.card.files['/proc/mounts'] = b''
    lib.rate(b'/mnt/mmc/a.flac', 3)
    assert not lib.run(12) and not fw.calls('sqlite3_open')


def test_input_holds_the_pages_off(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    lib.clock.now += 5000
    lib.poll()
    pages = len(lib.sql)
    for _ in range(5):
        lib.clock.now += 500
        st('last_input', C.c_uint).value = lib.clock.now - 999  # a turn under RC_QUIET_MS ago
        lib.poll()
    assert len(lib.sql) == pages and lib.rc().db


def test_a_change_waits_rc_wait_ms_and_a_run_writes_once(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.song(b'/mnt/mmc/b.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    lib.clock.now += 4999
    lib.poll()
    assert not lib.rc().db
    lib.rate(b'/mnt/mmc/b.flac', 1)  # moves the wait on
    lib.clock.now += 4999
    lib.poll()
    assert not lib.rc().db
    assert lib.run() and lib.copy().count(b'\nsong\t') == 2
    assert len([c for c in fw.calls('fw_fopen') if C.string_at(c[1][0]) == (RC_FILE + '.tmp').encode()]) == 1


def test_the_boot_pass_starts_unasked(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/f.flac', table=lib.myfav)
    lib.poll()  # the first pass marks it due
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t5\t/mnt/mmc/f.flac\t\n' + RC_END


def test_a_scan_ends_the_pass_and_the_new_library_starts_another(fw, st, stock_bytes):
    thread, done = stock_bytes(O['SCAN_THREAD']), stock_bytes(O['SCAN_DONE'])
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    lib.clock.now += 5000
    lib.poll()
    C.c_int.from_address(thread).value = 1  # a scan is rewriting the library
    lib.clock.now += 1000
    lib.poll()
    assert not lib.rc().db and lib.copy() is None
    for _ in range(3):
        lib.clock.now += 5000
        lib.poll()
    assert not lib.rc().db  # no pass while it runs
    C.c_int.from_address(done).value = 1
    C.c_uint.in_dll(fw.lib, 'library_gen').value += 1
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + RC_END


def test_a_failed_query_ends_the_pass_unwritten(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    fw.mock('sqlite3_exec', lambda db, sql, *_: 1 if b'myfav' in C.string_at(sql) else 0)
    assert lib.run() and lib.copy() is None
    assert [c[1][0] for c in fw.calls('sqlite3_close')] == [0x5150]


def test_no_database_no_pass(fw, st):
    lib = Library(fw)
    lib.rate(b'/mnt/mmc/a.flac', 3)
    fw.mock('sqlite3_open', lambda *_: 14)
    assert not lib.run(12) and lib.copy() is None


RC_LINE, RC_READ = define('RC_LINE'), define('RC_READ')


def fnv_mine(copy, read=None, whole=None):
    """RC_MINE's words for copy, this Q2's own: its FNV-1a hash and its length, the hash of the last copy this Q2
    read to its end (read; none is 0), and whether copy ends with the mark (whole says otherwise)."""
    whole = copy.endswith(rc_end(read)) if whole is None else whole
    return struct.pack('<IIII', fnv1a(copy), len(copy), 0 if read is None else fnv1a(read), whole)


def test_another_q2_s_copy_is_read_before_this_one_replaces_it(fw, st):
    """A copy this Q2 didn't leave (another Q2's) is read first: its favourite joins My Fav as Folder view's batch
    Add takes a file (class 1 into 0xf00a, a selection of its own, the copy still on the card), its ratings join the
    tables, each table written once, and no other pass is asked; then the card's copy names both
    Q2s' ratings and is this Q2's, its last line naming the copy it read."""
    ain, pes = b"/mnt/mmc/Their/Ain't It.flac", b'/mnt/mmc/Their/P\xc3\xaas.flac'
    theirs = RC_HEADER + (b'song\t5\t' + ain + b'\t\nsong\t2\t' + pes + b'\t\n'
                          b'album\t4\tGr\xc3\xbcn\tBand\t\nartist\t5\tBand\n')
    lib = Library(fw, {RC_FILE: theirs})
    lib.file(ain), lib.file(pes)
    lib.song(b'/mnt/mmc/Mine/fav.flac', table=lib.myfav)
    lib.song(b'/mnt/mmc/Mine/a.flac', b'Mine', b'Me')
    lib.song(ain, b'Gr\xc3\xbcn', b'Band', songer=b'Band')
    lib.song(pes, b'Gr\xc3\xbcn', b'Band', songer=b'Band')
    lib.rate(b'/mnt/mmc/Mine/a.flac', 3)
    since = len(fw.calls('fw_fopen'))
    assert lib.run()
    assert lib.adds == [(1, 0xf00a, 0x7e, 0, theirs)] and [f[1] for f in lib.myfav] == [b'/mnt/mmc/Mine/fav.flac', ain]
    assert lib.kept(0, lib.listen_key(record(lib.keep, pes))) == 2
    assert lib.kept(1, lib.album_id(record(lib.keep, pes, b'Gr\xc3\xbcn', b'Band'))) == 4
    assert lib.kept(2, fw.fn('artist_id', C.c_uint, C.c_char_p)(b'band')) == 5
    saves = lib.saves(since)
    assert sorted(saves[:3]) == ['/mnt/data/ringnav-album-ratings.tmp', '/mnt/data/ringnav-artist-ratings.tmp',
                                 '/mnt/data/ringnav-ratings.tmp'] and saves[3:] == [RC_MINE + '.tmp']
    assert lib.copy() == RC_HEADER + (b'song\t5\t/mnt/mmc/Mine/fav.flac\t\nsong\t5\t' + ain + b'\t\n'
                                      b'song\t3\t/mnt/mmc/Mine/a.flac\t\nalbum\t4\tGr\xc3\xbcn\tBand\t\nartist\t5\tBand\n'
                                      b'song\t2\t' + pes + b'\t\n' + rc_end(theirs))
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs) and fw.var('ratings__rc_due', C.c_int).value == 0


def test_this_q2_s_own_copy_is_not_read_back(fw, st):
    """The first pass after the update has no RC_MINE, so it reads this Q2's own copy once, which changes no rating:
    the copy gains its last line, naming the one read. From then on the copy is this Q2's, and a heart cleared here
    stays cleared."""
    mine = RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\nsong\t2\t/mnt/mmc/b.flac\t\n'
    lib = Library(fw, {RC_FILE: mine})
    for path, hearts in ((b'/mnt/mmc/a.flac', 3), (b'/mnt/mmc/b.flac', 2)):
        lib.song(path)
        lib.rate(path, hearts)
    since = len(fw.calls('fw_fopen'))
    assert lib.run() and lib.copy() == mine + rc_end(mine) and lib.saves(since) == [RC_MINE + '.tmp']
    lib.rate(b'/mnt/mmc/a.flac', 0)
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t2\t/mnt/mmc/b.flac\t\n' + rc_end(mine)
    assert lib.kept(0, lib.listen_key(record(lib.keep, b'/mnt/mmc/a.flac'))) == 0
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), mine)


def test_a_q2_with_no_library_yet_reads_every_line_before_its_copy_replaces_them(fw, st):
    """No scan yet: the favourites come from their files, one a poll, the card's copy as it was at each; the 1-4
    hearts and the album are kept; the copy then lists My Fav's and names the others by their keys. Nothing is lost."""
    favs = [b'/mnt/mmc/F/%d.flac' % i for i in range(3)]
    theirs = RC_HEADER + b''.join(b'song\t5\t' + f + b'\t\n' for f in favs) + (
        b'song\t3\t/mnt/mmc/r.flac\t\nalbum\t2\tSet\t\t/mnt/mmc/Disc Set\n')
    lib = Library(fw, {RC_FILE: theirs})
    lib.scanned = False
    for f in favs:
        lib.file(f)
    assert lib.run()
    assert [a[4] for a in lib.adds] == [theirs] * 3 and [f[1] for f in lib.myfav] == favs
    assert lib.kept(0, lib.listen_key(record(lib.keep, b'/mnt/mmc/r.flac'))) == 3
    assert lib.kept(1, lib.album_id(record(lib.keep, b'/mnt/mmc/Disc Set/CD1/1.flac', b'Set', b''))) == 2
    r = lib.listen_key(record(lib.keep, b'/mnt/mmc/r.flac'))
    album = lib.album_id(record(lib.keep, b'/mnt/mmc/Disc Set/CD1/1.flac', b'Set', b''))
    assert lib.copy() == (RC_HEADER + b''.join(b'song\t5\t' + f + b'\t\n' for f in favs) + key_line(3, 0, r)
                          + key_line(2, 1, album) + rc_end(theirs))
    assert RC_FILE + '.1' not in lib.card.files  # the new copy is the longer


def test_a_favourite_goes_in_as_its_folder_lists_it(fw, st):
    """No library yet: each favourite is its row in its folder's listing, a listing a poll. A CUE track is the
    sheet's, with its title, start and end, and the image's track 1 is track 1, not the whole file; a file the
    listing has no song for (a cover, a folder) is passed over, and the read still finishes."""
    image = b'/mnt/mmc/Live/P\xc3\xaas Set.flac'
    theirs = RC_HEADER + (b'song\t5\t' + image + b'\t245\nsong\t5\t' + image + b'\t\n'
                          b'song\t5\t/mnt/mmc/Live/cover.jpg\t\nsong\t5\t/mnt/mmc/Live/Extras\t\n')
    lib = Library(fw, {RC_FILE: theirs, '/mnt/mmc/Live/cover.jpg': b''})
    lib.scanned = False
    lib.file(image, b'Intro', 0, 245), lib.file(image, b"Ain't It", 245, 512)
    lib.file(b'/mnt/mmc/Live/Extras', kind=4)  # cover.jpg is on the card, but a listing has only songs and folders
    assert lib.run()
    assert [(f[1],) + f[6:] + (f[2],) for f in lib.myfav] == [(image, b"Ain't It", 512, b'245'), (image, b'Intro', 245, b'0')]
    assert lib.lists == [b'/mnt/mmc/Live'] * 4 and len(lib.adds) == 2
    assert lib.copy() == RC_HEADER + b'song\t5\t' + image + b'\t245\nsong\t5\t' + image + b'\t\n' + rc_end(theirs)
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)


def test_a_favourite_whose_file_is_gone_costs_no_listing(fw, st):
    """Another Q2's favourite whose file, folder and all, is not on this card: passed over without listing its
    folder (stock's listing of a folder it can't open leaks), and the read still finishes and writes."""
    theirs = RC_HEADER + b'song\t5\t/mnt/mmc/Gone/x.flac\t\nartist\t3\tBand\n'
    lib = Library(fw, {RC_FILE: theirs})
    assert lib.run() and not lib.lists and not lib.adds
    assert lib.kept(2, fw.fn('artist_id', C.c_uint, C.c_char_p)(b'band')) == 3
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)


def test_a_favourite_whose_add_left_no_row_keeps_the_card_s_copy(fw, st):
    """My Fav's table locked (a repair's transaction, /mnt/data full): the add leaves no row, so the read isn't
    finished, and the card's copy stays as it was, not this Q2's; the next pass adds it and writes."""
    theirs = RC_HEADER + b'song\t5\t/mnt/mmc/A/x.flac\t\n'
    lib = Library(fw, {RC_FILE: theirs})
    lib.file(b'/mnt/mmc/A/x.flac')
    lib.locked = True
    assert lib.run() and len(lib.adds) == 1 and not lib.myfav
    assert lib.copy() == theirs and RC_MINE not in lib.card.files
    lib.locked = False
    fw.fn('ratings_copy_due', None)()
    assert lib.run() and [f[1] for f in lib.myfav] == [b'/mnt/mmc/A/x.flac'] and lib.copy() == theirs + rc_end(theirs)
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)


def test_a_pass_starts_only_on_a_quiet_poll(fw, st):
    """The start reads the whole card file, so it waits for a second without input, as the pages do; it stays due,
    and the next check starts it."""
    lib = Library(fw, {RC_FILE: RC_HEADER + b'artist\t3\tBand\n'})
    lib.poll()  # the first marks it due
    lib.clock.now += 5000
    st('last_input', C.c_uint).value = lib.clock.now - 500
    opened = lambda: [c for c in fw.calls('fw_fopen') if C.string_at(c[1][0]) == RC_FILE.encode()]
    lib.poll()
    assert not lib.rc().db and not opened()
    lib.clock.now += 1000
    lib.poll()
    assert not lib.rc().db
    lib.clock.now += 4000
    lib.poll()
    assert lib.rc().db and opened()
    assert lib.run() and lib.kept(2, fw.fn('artist_id', C.c_uint, C.c_char_p)(b'Band')) == 3


@pytest.mark.parametrize('bom', [b'', b'\xef\xbb\xbf'])
def test_a_computer_s_crlf_copy_reads_back(fw, st, bom):
    """A copy a computer saved with CRLF line ends, with or without a UTF-8 BOM (its first comment line then an
    unknown kind, passed over): every line's hearts are read."""
    theirs = bom + (RC_HEADER + b'song\t5\t/mnt/mmc/A/x.flac\t\nsong\t3\t/mnt/mmc/A/y.flac\t\n'
                    b'album\t4\tGr\xc3\xbcn\tBand\t\nartist\t2\tBand\n').replace(b'\n', b'\r\n')
    lib = Library(fw, {RC_FILE: theirs})
    lib.file(b'/mnt/mmc/A/x.flac')
    assert lib.run() and [f[1] for f in lib.myfav] == [b'/mnt/mmc/A/x.flac']
    assert lib.kept(0, lib.listen_key(record(lib.keep, b'/mnt/mmc/A/y.flac'))) == 3
    assert lib.kept(1, lib.album_id(record(lib.keep, b'/mnt/mmc/A/y.flac', b'Gr\xc3\xbcn', b'Band'))) == 4
    assert lib.kept(2, fw.fn('artist_id', C.c_uint, C.c_char_p)(b'Band')) == 2


def test_a_copy_read_back_gives_the_same_tables(fw, st):
    """The keys read back are the writer's: a CUE track's, an album by its folder (disc folders as one), the
    Unknown Album card, an album by name and artist, an artist and a favourite, written, the tables and My Fav
    cleared, and read back."""
    lib = Library(fw)
    ain, pes = b"/mnt/mmc/A/Ain't It.flac", b'/mnt/mmc/A/P\xc3\xaas.flac'
    lib.song(b'/mnt/mmc/Live/Set.flac', b'Live', b'Band', cue=245, songer=b'Band')
    lib.song(b'/mnt/mmc/Disc Set/CD2/t.flac', b'Set', b'')
    lib.song(ain, b'Gr\xc3\xbcn', b'Ba\xc3\xb1d')
    lib.song(b'/mnt/mmc/x.flac')
    lib.song(pes, table=lib.myfav)
    lib.file(pes)
    artist_id = fw.fn('artist_id', C.c_uint, C.c_char_p)
    keys = [(0, lib.listen_key(record(lib.keep, b'/mnt/mmc/Live/Set.flac', cue=245)), 2),
            (0, lib.listen_key(record(lib.keep, ain)), 1),
            (1, lib.album_id(record(lib.keep, b'/mnt/mmc/Disc Set/CD2/t.flac', b'Set', b'')), 5),
            (1, lib.album_id(record(lib.keep, ain, b'Gr\xc3\xbcn', b'Ba\xc3\xb1d')), 3),
            (1, lib.album_id(record(lib.keep, rid=-1)), 4), (2, artist_id(b'Band'), 4)]
    for k, key, hearts in keys:
        assert lib.keep_fn(k, key, hearts) == 1
    assert lib.run()
    tables, copy = [lib.words(k) for k in range(3)], lib.copy()
    assert copy.count(b'\n') == 3 + 1 + len(keys) + 1 and copy.endswith(RC_END)
    for k, key, _ in keys:
        assert lib.keep_fn(k, key, 0) == 1
    lib.myfav.clear()
    del lib.card.files[RC_MINE]  # this Q2 lost its tables: the copy is another's to it
    assert not any(lib.words(k) for k in range(3))
    assert lib.run() and [lib.words(k) for k in range(3)] == tables and [f[1] for f in lib.myfav] == [pes]
    assert lib.copy() == copy[:-len(RC_END)] + rc_end(copy)


def test_this_q2_s_own_ratings_stay(fw, st):
    """Reading only adds: a song with 2 hearts here stays 2 though the card says 5 (no My Fav add), a song in My Fav
    here stays 5 though the card says 4, and an album's and an artist's hearts here stay; no table is written."""
    theirs = RC_HEADER + (b'song\t5\t/mnt/mmc/a.flac\t\nsong\t4\t/mnt/mmc/f.flac\t\n'
                          b'album\t5\tAlbum\tArtist\t\nartist\t1\tArtist\n')
    lib = Library(fw, {RC_FILE: theirs})
    lib.file(b'/mnt/mmc/a.flac'), lib.file(b'/mnt/mmc/f.flac')
    lib.song(b'/mnt/mmc/a.flac', b'Album', b'Artist', songer=b'Artist')
    lib.song(b'/mnt/mmc/f.flac', table=lib.myfav)
    lib.rate(b'/mnt/mmc/a.flac', 2)
    lib.rate_album(b'Album', b'Artist', b'/mnt/mmc/a.flac', 1)
    artist = fw.fn('artist_id', C.c_uint, C.c_char_p)(b'Artist')
    assert lib.keep_fn(2, artist, 3) == 1
    since = len(fw.calls('fw_fopen'))
    assert lib.run() and not lib.adds and lib.saves(since) == [RC_MINE + '.tmp']
    assert lib.kept(0, lib.listen_key(record(lib.keep, b'/mnt/mmc/a.flac'))) == 2
    assert lib.kept(0, lib.listen_key(record(lib.keep, b'/mnt/mmc/f.flac'))) == 0
    assert lib.kept(1, lib.album_id(record(lib.keep, b'/mnt/mmc/a.flac', b'Album', b'Artist'))) == 1
    assert lib.kept(2, artist) == 3


M = b'/mnt/mmc/M/'
THEIRS = RC_HEADER + (b'song\t5\t' + M + b'both.flac\t\nsong\t5\t' + M + b'up.flac\t\nsong\t3\t' + M + b'down.flac\t\n'
                      b'song\t2\t' + M + b'new.flac\t\nalbum\t4\tTheirs\tBand\t\nartist\t5\tBand\n')
BEFORE = ({'both': 5, 'up': 3, 'down': 5, 'new': 0, 'gone': 2, 'mine': 5}, [0, 2], [0, 3])
ADDED = ({'both': 5, 'up': 3, 'down': 5, 'new': 2, 'gone': 2, 'mine': 5}, [4, 2], [5, 3])
THEIRS_WON = ({'both': 5, 'up': 5, 'down': 3, 'new': 2, 'gone': 0, 'mine': 0}, [4, 0], [5, 0])


OLDER = b'an older copy'  # the copy this Q2 last left on the card, which named every rating it had


def two_q2s(fw, theirs, mine=fnv_mine(OLDER, whole=True)):
    """Another Q2's copy on the card, theirs, and this Q2's ratings (BEFORE): My Fav both, down and mine; 3 hearts on up
    and 2 on gone; the album Mine by Me 2 hearts, the artist Me 3. mine is RC_MINE: OLDER's, or none kept."""
    lib = Library(fw, {RC_FILE: theirs, **({RC_MINE: mine} if mine else {})})
    for name in (b'both', b'up', b'down', b'new', b'gone'):
        lib.song(M + name + b'.flac', b'Theirs', b'Band', songer=b'Band')
    lib.song(M + b'mine.flac', b'Mine', b'Me', songer=b'Me')
    for name in (b'both', b'down', b'mine'):
        lib.song(M + name + b'.flac', table=lib.myfav)
        lib.file(M + name + b'.flac')
    lib.file(M + b'up.flac')
    lib.rate(M + b'up.flac', 3), lib.rate(M + b'gone.flac', 2)
    lib.rate_album(b'Mine', b'Me', M + b'mine.flac', 2)
    assert lib.keep_fn(2, fw.fn('artist_id', C.c_uint, C.c_char_p)(b'Me'), 3) == 1
    assert hearts(lib) == BEFORE
    return lib


def hearts(lib):
    """Each song's hearts (5 in My Fav), the albums Theirs and Mine's, the artists Band and Me's."""
    artist_id, favs = lib.fw.fn('artist_id', C.c_uint, C.c_char_p), [f[1] for f in lib.myfav]
    songs = {n: 5 if M + n.encode() + b'.flac' in favs else lib.kept(0, lib.listen_key(record(lib.keep, M + n.encode() + b'.flac')))
             for n in ('both', 'up', 'down', 'new', 'gone', 'mine')}
    albums = [lib.kept(1, lib.album_id(record(lib.keep, M + b'x.flac', a, b))) for a, b in ((b'Theirs', b'Band'), (b'Mine', b'Me'))]
    return songs, albums, [lib.kept(2, artist_id(a)) for a in (b'Band', b'Me')]


def test_a_copy_whose_writer_read_this_q2_s_last_one_wins(fw, st):
    """This Q2's last copy named every rating it had (RC_MINE), and the card's ends with the mark and that copy's
    hash: its writer read it. Once the card's is read to its end, this Q2's ratings are its lines. 5 there over 3 here
    joins My Fav and the 3 goes; 3 there over 5 here leaves My Fav and keeps the 3; a song, album or artist rated only
    here loses its hearts, and a favourite only here leaves My Fav, through stock's delete, after every add. The copy
    this Q2 then writes names the same ratings and the copy it read, so the next from the other Q2 wins too."""
    theirs = THEIRS + rc_end(OLDER)
    lib = two_q2s(fw, theirs)
    assert lib.run(100) and hearts(lib) == THEIRS_WON
    assert lib.kept(0, lib.listen_key(record(lib.keep, M + b'up.flac'))) == 0
    assert [d[0][0] for d in lib.deletes] == [M + b'down.flac', M + b'mine.flac']
    assert all(n == len(lib.adds) == 1 for _, n in lib.deletes)
    assert sorted(lib.copy().split(b'\n')) == sorted((THEIRS + rc_end(theirs)).split(b'\n'))
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)
    lib.card.files[RC_FILE] = RC_HEADER + b'song\t5\t' + M + b'both.flac\t\nsong\t3\t' + M + b'down.flac\t\n' + rc_end(lib.copy())
    fw.fn('ratings_copy_due', None)()
    assert lib.run(100) and hearts(lib) == ({'both': 5, 'up': 0, 'down': 3, 'new': 0, 'gone': 0, 'mine': 0}, [0, 0], [0, 0])


@pytest.mark.parametrize('end', [b'', rc_end(OLDER) + b'song\t1\t/mnt/mmc/M/z.flac\t\n', rc_end(OLDER) + b'y' * RC_LINE,
                                 b'#end\n', rc_end(), rc_end(RC_HEADER + b'song\t5\t' + M + b'new.flac\t\n')],
                         ids=['older firmware', 'not last', 'a page-long last line', 'a mark with no hash',
                              'its writer read no copy', 'its writer read another copy'])
def test_a_copy_whose_writer_didnt_read_this_q2_s_last_one_only_adds(fw, st, end):
    """A copy whose last line isn't the mark with the hash of this Q2's last copy only adds: nothing here is lowered
    or removed. An older firmware's, which never reads the card's; one cut short or added to, by a line however long;
    and one whose writer read no copy, or another: a second Q2 just updated, whose first copy names its own old one
    (a few lines against this Q2's many), this Q2's own copy from another card or a backup, a third Q2's."""
    lib = two_q2s(fw, THEIRS + end)
    assert lib.run(100) and hearts(lib) == ADDED and not lib.deletes


@pytest.mark.parametrize('mine', [None, fnv_mine(OLDER, whole=False), struct.pack('<II', fnv1a(OLDER), len(OLDER))],
                         ids=['none kept', 'a rating left out', 'two words'])
def test_a_q2_whose_last_copy_wasnt_whole_only_adds_and_names_the_copy_it_read(fw, st, mine):
    """A Q2 with no RC_MINE yet (the first pass after the update, or tables lost), one whose last copy left a rating
    out, and one with RC_MINE as it was before the mark had a hash: the card's copy only adds, though its mark names
    this Q2's. The copy this Q2 then writes, naming every rating it has, ends with the mark and the hash of the copy
    it read."""
    theirs = THEIRS + rc_end(OLDER)
    lib = two_q2s(fw, theirs, mine=mine)
    assert lib.run(100) and hearts(lib) == ADDED and not lib.deletes
    assert lib.copy().endswith(b'\n' + rc_end(theirs)) and lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)


def test_a_rating_this_q2_cant_name_travels_by_its_key(fw, st):
    """A rating whose song left the library goes in this Q2's copy by its key, so the copy is whole, and another Q2
    carries it: a copy back that kept it and cleared the song it named wins here, and the rating stays."""
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3), lib.rate(b'/mnt/mmc/left.flac', 2)
    left = lib.listen_key(record(lib.keep, b'/mnt/mmc/left.flac'))
    assert lib.run() and lib.copy() == RC_HEADER + b'song\t3\t/mnt/mmc/a.flac\t\n' + key_line(2, 0, left) + RC_END
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), whole=True)
    lib.card.files[RC_FILE] = RC_HEADER + key_line(2, 0, left) + rc_end(lib.copy())
    fw.fn('ratings_copy_due', None)()
    assert lib.run() and not lib.deletes
    assert [lib.kept(0, lib.listen_key(record(lib.keep, b'/mnt/mmc/%s.flac' % n))) for n in (b'a', b'left')] == [0, 2]


def test_a_favourite_whose_file_isnt_on_the_card_stays_after_a_win(fw, st):
    """A My Fav row the copy's writer couldn't have added (its file on another card, or gone) is not the copy's to
    clear: it stays, and this Q2's copy lists it again."""
    theirs = THEIRS + rc_end(OLDER)
    lib = two_q2s(fw, theirs)
    lib.on_card[:] = [(folder, r) for folder, r in lib.on_card if lib.fav(r)[0] != M + b'mine.flac']
    assert lib.run(100) and hearts(lib) == (dict(THEIRS_WON[0], mine=5), *THEIRS_WON[1:])
    assert [d[0][0] for d in lib.deletes] == [M + b'down.flac']
    assert b'song\t5\t' + M + b'mine.flac\t\n' in lib.copy() and lib.copy().endswith(rc_end(theirs))


def rename_fails_onto(lib, path):
    """rename fails onto path alone (None: onto none)."""
    lib.fw.mock('fw_rename', lambda old, new, *_: -1 if C.string_at(new).decode() == path else lib.card.rename(old, new))


def test_a_copy_that_wins_removes_nothing_until_every_step_finishes(fw, st):
    """A read that can't finish (up's add left no My Fav row) removes nothing and writes nothing; nor does a delete
    that leaves its row, which also leaves the tables as they were, nor one whose row can't be looked for after
    (gone or not). The next pass that finishes wins."""
    theirs = THEIRS + rc_end(OLDER)
    lib = two_q2s(fw, theirs)
    lib.locked = True
    assert lib.run(100) and hearts(lib) == ADDED and not lib.deletes
    assert lib.copy() == theirs and lib.card.files[RC_MINE] == fnv_mine(OLDER, whole=True)
    lib.locked, lib.kept_rows = False, True
    fw.fn('ratings_copy_due', None)()
    assert lib.run(100) and len(lib.deletes) == 1 and hearts(lib) == (dict(ADDED[0], up=5), *ADDED[1:])
    assert lib.copy() == theirs and lib.card.files[RC_MINE] == fnv_mine(OLDER, whole=True)
    lib.cant_ask = True
    fw.fn('ratings_copy_due', None)()
    assert lib.run(100) and len(lib.deletes) == 2 and hearts(lib) == (dict(ADDED[0], up=5), *ADDED[1:])
    lib.kept_rows = False
    fw.fn('ratings_copy_due', None)()
    assert lib.run(100) and len(lib.deletes) == 3 and hearts(lib) == (dict(ADDED[0], up=5, down=0), *ADDED[1:])  # down's 3 comes with the tables
    assert lib.copy() == theirs and lib.card.files[RC_MINE] == fnv_mine(OLDER, whole=True)
    lib.cant_ask = False
    fw.fn('ratings_copy_due', None)()
    assert lib.run(100) and hearts(lib) == THEIRS_WON and lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)


def test_a_rating_given_while_a_winning_copy_clears_favourites_stops_it(fw, st):
    lib = two_q2s(fw, THEIRS + rc_end(OLDER))
    for _ in range(100):
        lib.clock.now += 1000
        lib.poll()
        if lib.deletes:
            break
    assert len(lib.deletes) == 1  # one favourite cleared there is out, one to go
    lib.rate(M + b'gone.flac', 4)
    assert lib.run(100) and len(lib.deletes) == 1
    songs, albums, artists = hearts(lib)
    assert (songs['gone'], songs['mine'], songs['both']) == (4, 5, 5) and albums[1] == 2 and artists[1] == 3  # this Q2's stay
    assert b'song\t4\t' + M + b'gone.flac\t\n' in lib.copy() and b'song\t5\t' + M + b'mine.flac\t\n' in lib.copy()


@pytest.mark.parametrize('fault', ['my fav unread', 'table'])
def test_a_copy_that_wins_waits_for_my_fav_s_rows_and_its_own_tables(fw, st, fault):
    theirs = THEIRS + rc_end(OLDER)
    lib = two_q2s(fw, theirs)
    mine, favs = lib.card.files[RC_MINE], list(lib.myfav)
    if fault == 'table':
        rename_fails_onto(lib, '/mnt/data/ringnav-ratings')
    else:
        fw.mock('stock_dbquery_trampoline', lambda *_: -1)
    assert lib.run(100) and lib.copy() == theirs and lib.card.files[RC_MINE] == mine
    assert fault == 'table' or all(f in lib.myfav for f in favs)
    fw.mock('stock_dbquery_trampoline', lib.fav_page)
    rename_fails_onto(lib, None)
    fw.fn('ratings_copy_due', None)()
    assert lib.run(100) and hearts(lib) == THEIRS_WON


def test_a_win_whose_rc_mine_cant_be_kept_writes_no_copy_and_wins_again(fw, st):
    """RC_MINE not kept after the tables are the copy's: this Q2's copy is not written over the card's (it would read
    as another Q2's at the next pass), and the next pass takes the card's in again, to the same ratings."""
    theirs = THEIRS + rc_end(OLDER)
    lib = two_q2s(fw, theirs)
    rename_fails_onto(lib, RC_MINE)
    assert lib.run(100) and hearts(lib) == THEIRS_WON and len(lib.deletes) == 2
    assert lib.copy() == theirs and lib.card.files[RC_MINE] == fnv_mine(OLDER, whole=True)
    rename_fails_onto(lib, None)
    fw.fn('ratings_copy_due', None)()
    assert lib.run(100) and hearts(lib) == THEIRS_WON and len(lib.deletes) == 2
    assert lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)


TAKEN_IN = lambda copy: struct.pack('<IIII', fnv1a(copy), len(copy), fnv1a(copy), 0)  # RC_MINE after a win, before this Q2's copy


def test_a_copy_taken_in_doesnt_win_again_and_nor_does_this_q2_s_own_after_it(fw, st):
    """After a win RC_MINE is the copy's, so a write of this Q2's own that fails leaves a card copy that is not read
    again: a rating given since stays. And this Q2's own copy on the card with RC_MINE still the taken-in one's (the
    write cut before RC_MINE was kept), its mark naming that hash, only adds over ratings given since."""
    theirs = THEIRS + rc_end(OLDER)
    lib = two_q2s(fw, theirs)
    rename_fails_onto(lib, RC_FILE)
    assert lib.run(100) and hearts(lib) == THEIRS_WON and lib.copy() == theirs
    assert lib.card.files[RC_MINE] == TAKEN_IN(theirs)
    rename_fails_onto(lib, None)
    lib.rate(M + b'gone.flac', 4)
    deletes = len(lib.deletes)
    assert lib.run(100) and hearts(lib) == (dict(THEIRS_WON[0], gone=4), *THEIRS_WON[1:]) and len(lib.deletes) == deletes
    assert lib.copy().endswith(rc_end(theirs)) and lib.card.files[RC_MINE] == fnv_mine(lib.copy(), theirs)


def test_this_q2_s_own_copy_after_a_cut_write_only_adds(fw, st):
    """This Q2's own copy reached the card and RC_MINE didn't: RC_MINE is still the taken-in copy's, whose hash this
    copy's mark names. It only adds, so the ratings given since stay."""
    taken = RC_HEADER + b'song\t5\t' + M + b'both.flac\t\n' + rc_end(OLDER)
    lib = two_q2s(fw, THEIRS + rc_end(taken), mine=TAKEN_IN(taken))
    assert lib.run(100) and hearts(lib) == ADDED and not lib.deletes


def test_a_marked_copy_past_its_bound_only_adds(fw, st):
    """A copy listing more than a table holds (RATE_SLOTS lines of artists, the same one over and over here) only adds:
    the lines it would have to keep in memory are bounded."""
    lib = two_q2s(fw, THEIRS + b'artist\t4\tBand\n' * O['RATE_SLOTS'] + rc_end(OLDER))
    assert lib.run(600) and hearts(lib) == ADDED and not lib.deletes


def test_a_copy_over_half_its_bound_still_wins(fw, st):
    """Its lines are read twice, to add and then to clear: they count once towards the most a copy may hold."""
    lib = two_q2s(fw, THEIRS + b'artist\t5\tBand\n' * (O['RATE_SLOTS'] // 2 + 1) + rc_end(OLDER))
    assert lib.run(600) and hearts(lib) == THEIRS_WON and len(lib.deletes) == 2


def test_a_ratings_import_keeps_the_first_hearts_across_index_growth(fw):
    keys = [i * 8 for i in range(1, 258)]
    random.Random(9).shuffle(keys)
    lines = b''.join(key_line(3, 0, key) for key in keys) + b''.join(key_line(1, 0, key) for key in reversed(keys))
    lib = Library(fw, {RC_FILE: RC_HEADER + lines})
    assert lib.run(100) and lib.words(0) == {key | 3 for key in keys}
    assert all(lib.kept(0, key) == 3 for key in keys)


@pytest.mark.parametrize('marked', [False, True], ids=['adds', 'wins'])
def test_a_hostile_copy_is_read_a_bounded_page_a_poll(fw, st, marked):
    """A copy from anyone: a line longer than a page, binary bytes and NULs, hearts out of range, a field too many,
    a CUE start that isn't digits, 100,000 junk lines, paths a favourite can't take (outside the card, a folder,
    a path or a listed name with quotes stock's copies would overrun, a file gone), and a last line with no newline.
    Each poll opens the file for one read of a page at most and closes it, takes RC_READ lines that name something
    or a folder's listing at most, and the lines around the junk are read; each table is written once. Marked with
    the hash of this Q2's last copy, it wins: it is read twice, the lines it keeps stay within their bounds, and My
    Fav's rows it doesn't list go one a poll, those whose file is on the card."""
    artist_id = fw.fn('artist_id', C.c_uint, C.c_char_p)
    named = b''.join(b'artist\t3\tA%d\n' % i for i in range(100))
    quotes, named_quotes = b"/mnt/mmc/" + b"'" * 600 + b'.flac', b"/mnt/mmc/" + b"'" * 300 + b'.flac'
    data = (b'x' * 10000 + b'\nartist\t2\tAfter Long\n\xff\xfe\0\r\nsong\t9\t/mnt/mmc/a\t\nartist\t5\tA\0B\n'
            b'album\t1\tTwo\tFields\nsong\t2\t/mnt/mmc/a.flac\t12x\nartist\t4\tX\tY\n' + b'z\n' * 100000 + named +
            b'song\t5\t/mnt/mmc/../data/x.flac\t\nsong\t5\t/mnt/mmc/dir\t\nsong\t5\t' + quotes + b'\t\n'
            b'song\t5\t' + named_quotes + b'\t\nsong\t5\t/mnt/mmc/gone.flac\t\nartist\t4\tLast') + (b'\n' + rc_end(OLDER)[:-1] if marked else b'')
    lib = Library(fw, {RC_FILE: data, **({RC_MINE: fnv_mine(OLDER, whole=True)} if marked else {})})
    lib.file(b'/mnt/mmc/dir', kind=4), lib.file(quotes), lib.file(named_quotes)
    lib.file(b'/mnt/mmc/../data/x.flac'), lib.file(b'/mnt/mmc/f0.flac'), lib.file(b'/mnt/mmc/f1.flac')
    for f in (b'/mnt/mmc/f0.flac', b'/mnt/mmc/f1.flac', b'/mnt/mmc/gone.flac', b'/mnt/mmc/away.flac'):
        lib.song(f, table=lib.myfav)
    reading, saves, log, started = 0, [], fw.var('fw_log_n', C.c_int), False  # the log of stub calls holds 8192
    for _ in range(5000):
        lib.clock.now += 1000
        log.value, lists, deletes = 0, len(lib.lists), len(lib.deletes)
        lib.poll()
        calls, saves = fw.calls(), saves + lib.saves()
        assert len(lib.lists) - lists <= 1 and len(lib.deletes) - deletes <= 1
        assert max(lib.rc().gots[:3]) <= O['RATE_SLOTS'] and lib.rc().gots[3] <= 65000
        reads = [a for n, a in calls if n == 'fw_fread']
        if [a for n, a in calls if n == 'fw_fseek']:  # a page of the copy
            reading += 1
            assert len(reads) == 1 and reads[0][1] * reads[0][2] <= RC_LINE
        assert not lib.card.open
        started |= bool(lib.rc().db)
        if started and not lib.rc().db:
            break
    assert not lib.rc().db and not lib.adds and lib.lists == [b'/mnt/mmc'] * 2
    assert reading >= len(data) // RC_LINE * (1 + marked) and reading >= 100 // RC_READ
    assert [lib.kept(2, artist_id(b'A%d' % i)) for i in range(100)] == [3] * 100
    assert (lib.kept(2, artist_id(b'After Long')), lib.kept(2, artist_id(b'Last'))) == (2, 4)
    assert lib.kept(2, artist_id(b'A')) == lib.kept(2, artist_id(b'X')) == 0
    assert not lib.words(0) and not lib.words(1)
    assert saves == (['/mnt/data/ringnav-ratings.tmp', '/mnt/data/ringnav-album-ratings.tmp'] if marked else []) + [
        '/mnt/data/ringnav-artist-ratings.tmp', RC_MINE + '.tmp'] + [RC_MINE + '.tmp'] * marked
    favs = ([] if marked else [b'/mnt/mmc/f0.flac', b'/mnt/mmc/f1.flac']) + [b'/mnt/mmc/gone.flac', b'/mnt/mmc/away.flac']
    assert [f[1] for f in lib.myfav] == favs and len(lib.deletes) == 2 * marked
    # the artists kept, in no library here, named by their keys: a whole copy, marked with the copy read
    head, end = RC_HEADER + b''.join(b'song\t5\t' + f + b'\t\n' for f in favs), rc_end(data)
    copy = lib.copy()
    assert copy.startswith(head) and copy.endswith(end)
    want = [key_line(3, 2, artist_id(b'A%d' % i)) for i in range(100)]
    want += [key_line(2, 2, artist_id(b'After Long')), key_line(4, 2, artist_id(b'Last'))]
    assert sorted(copy[len(head):-len(end)].splitlines(keepends=True)) == sorted(want)
    assert lib.card.files[RC_FILE + '.1'] == data


# A takeover app's hand-over (docs/boot.md#apps-that-take-over-the-device); test_addon.py has its flag.
def hand_over(fw):
    fw.fn('ringnav_hand_over', None)()


def test_the_hand_over_ends_demo(fw, power):
    Files(fw, {})
    power('wdt').value = 6
    ran = []
    fw.mock('fw_system', lambda cmd, *_: ran.append(C.string_at(cmd)))  # the command is built on the hand-over's stack
    hand_over(fw)
    cmd = ran[-1]
    assert cmd.endswith(b'kill -9 $PPID') and b'checkappprocess.sh' in cmd and b'hciplayer' in cmd
    assert fw.calls('save_memoryplay_info')  # the queue kept as power-off keeps it
    assert power('ended').value == 1 and (6, WDT_STOP) in [(c[1][0], c[1][1] & 0xffffffff) for c in fw.calls('fw_ioctl')]
    assert STATE.encode() in [C.string_at(c[1][0]) for c in fw.calls('fw_unlink')]  # a clean end, nothing to report


@pytest.mark.parametrize('held, enabled', [(1, [1]), (0, [])])
def test_the_hand_over_gives_charging_back(fw, st, held, enabled):
    Files(fw, {})
    st('charge_held').value = held
    hand_over(fw)
    assert [c[1][0] for c in fw.calls('switch_charge_enable')] == enabled


def bt_link(fw, link=b'1', codec=1, way=1):
    Config(fw, BTVOLLINK=link)
    fw.var('g_bluetoothflag', C.c_ubyte).value = 1
    fw.var('bt_linkstatus', C.c_ubyte).value = 1
    fw.var('fw_ctx_bt_showcoding', C.c_int).value = codec
    fw.mock('mclGetOutputWay', lambda *_: way)


@pytest.mark.parametrize('limit, level', [(100, 127), (60, 76), (150, 127), (0, 0)])
def test_the_hand_over_opens_the_headsets_volume_to_the_limit(fw, st, limit, level):
    Files(fw, {})
    bt_link(fw)
    fw.var('g_maxvolume', C.c_ubyte).value = limit
    fw.mock('btctl_transport_get_volume', lambda *_: 40)
    hand_over(fw)
    assert [c[1][0] for c in fw.calls('btctl_transport_set_volume')] == [level]


@pytest.mark.parametrize('link, current', [(b'0', 40), (b'1', 128), (b'1', -1)])
def test_the_hand_over_leaves_a_headset_without_absolute_volume(fw, st, link, current):
    Files(fw, {})
    bt_link(fw, link)
    fw.mock('btctl_transport_get_volume', lambda *_: current)
    hand_over(fw)
    assert not fw.calls('btctl_transport_set_volume')


# Bluetooth's absolute volume (docs/internals.md#headset-controls-and-volume).
class Btvol(C.Structure):
    _fields_ = [('checked', C.c_uint), *((k, C.c_int) for k in 'ready last failed'.split())]


class Headset:
    """AVRCP absolute volume through libbtctl: the headset's level 0-127 (past 127: none yet); a write it
    refuses returns nonzero. Stock's software gain, per channel, is what stock_btvol_trampoline gets."""
    def __init__(self, fw, level=0, refuse=False):
        self.level, self.refuse, self.gains = level, refuse, []
        fw.mock('btctl_transport_get_volume', lambda *_: self.level)
        fw.mock('btctl_transport_set_volume', self.set)
        fw.mock('stock_btvol_trampoline', lambda left, right, *_: self.gains.append((left, right)) and 0)
        self.btvol = fw.fn('ringnav_btvol', C.c_int, C.c_int, C.c_int)

    def set(self, level, *_):
        if self.refuse:
            return 1
        self.level = level
        return 0


def reads_as(level):
    """The Q2 volume (0-100) a headset level (0-127) shows as: the nearest (127 is odd, so no level is
    half way between two)."""
    return round(level * 100 / 127)


@pytest.mark.parametrize('left, right, gains', [(40, 20, (100, 50)), (20, 40, (50, 100)), (70, 70, (100, 100)), (55, 0, (100, 0))])
def test_the_headset_takes_the_volume_and_the_q2_keeps_only_the_balance(fw, left, right, gains):
    bt_link(fw)
    headset = Headset(fw)
    headset.btvol(left, right)
    assert reads_as(headset.level) == max(left, right) and headset.gains == [gains]


def test_every_volume_reads_back_as_itself(fw):
    bt_link(fw)
    headset = Headset(fw)
    for v in range(101):
        headset.btvol(v, v)
        assert reads_as(headset.level) == v
    assert len(fw.calls('btctl_transport_set_volume')) == 100  # one write per new level: 0 it showed already


def test_a_level_the_headset_already_shows_is_kept(fw):
    bt_link(fw)
    for level in range(128):
        headset = Headset(fw, level)
        headset.btvol(reads_as(level), 0)
        assert headset.level == level  # its own steps hold
    assert not fw.calls('btctl_transport_set_volume')


@pytest.mark.parametrize('kind', ['unlinked', 'no codec', 'jack', 'receiver', 'off', 'down'])
def test_without_a_ready_link_the_volume_stays_in_software(fw, kind):
    bt_link(fw, link=b'0' if kind == 'unlinked' else b'1', codec=0 if kind == 'no codec' else 1, way=0 if kind == 'jack' else 1)
    fw.var('bt__recv_pageflag', C.c_ubyte).value = kind == 'receiver'
    fw.var('g_bluetoothflag', C.c_ubyte).value = kind != 'off'
    fw.var('bt_linkstatus', C.c_ubyte).value = kind != 'down'
    headset = Headset(fw, 30)
    headset.btvol(40, 20)
    assert headset.gains == [(40, 20)] and headset.level == 30


@pytest.mark.parametrize('level, refuse', [(128, False), (200, False), (30, True)])
def test_a_headset_that_cant_or_wont_keeps_software_volume(fw, level, refuse):
    bt_link(fw)
    headset = Headset(fw, level, refuse)
    headset.btvol(40, 20)
    assert headset.gains == [(40, 20)]
    assert fw.var('output_volume__btvol', Btvol).failed == 1 and fw.fn('headset_gain', C.c_int)() == fw.var('g_volume', C.c_ubyte).value


def test_zero_still_mutes_in_software(fw):
    bt_link(fw)
    headset = Headset(fw, 90)
    headset.btvol(0, 0)
    assert headset.level == 0 and headset.gains == [(0, 0)]


@pytest.mark.parametrize('volume, gain', [(35, 100), (0, 0)])
def test_headset_gain_is_full_once_the_headset_holds_the_volume(fw, volume, gain):
    bt_link(fw)
    fw.var('g_volume', C.c_ubyte).value = volume
    assert fw.fn('headset_gain', C.c_int)() == volume  # not yet
    Headset(fw).btvol(volume, volume)
    assert fw.fn('headset_gain', C.c_int)() == gain
    fw.fn('headset_volume_reset', None)()
    assert fw.fn('headset_gain', C.c_int)() == volume


# The output a helper outside hciplayer plays on (a source app's sink, a card game with the sound), and the DAC readied.

@pytest.mark.parametrize('way, usbvol, level, volume, device, vol', [
    (0, 0, 0, 40, None, b'40'),               # the headphone DAC, which keeps the volume set
    (1, 0, 0, 40, b'plug:bluealsa', b'40'),   # hciplayer's soft volume
    (2, 1, -2, 40, b'usb', b'40'),            # a variable USB volume on a DAC with no control: soft
    (2, 1, 0, 40, b'usb', b'h40'),            # the DAC's own control applies it: the helper leaves it alone
    (2, 0, -2, 40, b'usb', b'h40'),           # a fixed USB volume
    (2, 0, 0, 100, b'usb', b'h100'),          # the longest, in its 5 bytes
])
def test_the_output_a_sound_helper_plays_on(fw, mixer, way, usbvol, level, volume, device, vol):
    fw.mock('mclGetOutputWay', lambda *_: way)
    fw.var('g_volume', C.c_ubyte).value = volume
    fw.var('g_usbvol_mode', C.c_ubyte).value = usbvol
    mixer.value = level
    out = block(fw, size=5)
    assert fw.fn('output_device', C.c_char_p, C.c_void_p)(out) == device and C.string_at(out) == vol


@pytest.mark.parametrize('output, dacoff, channel, power', [
    (0, 0, [(0, 2)], []), (1, -1, [(1, 2)], []),  # a jack: headset mode, as player_start
    (2, -1, [], [1]), (2, 0, [], []), (2, 5, [], []),  # Bluetooth's way left alone; the DAC powered when off (-1)
])
def test_the_dac_is_readied_as_stock_readies_it_for_a_track(fw, output, dacoff, channel, power):
    fw.var('g_headset_output', C.c_ubyte).value = output
    fw.var('fw_ctx_g_dacoff_time', C.c_int).value = dacoff
    fw.var('g_volume', C.c_ubyte).value = 33
    fw.fn('dac_take', None)()
    assert [args[:2] for _, args in fw.calls('config_outputchannel')] == channel
    assert [args[0] for _, args in fw.calls('mclSetDacPwr')] == power
    assert fw.calls('mclSetPcmMode') and [args[0] for _, args in fw.calls('mclSetMute')] == [0]
    assert [args[:2] for _, args in fw.calls('device_set_volume')] == [(33, 1)]


class VolPoll:
    """bt_volume_poll against a ready headset at level, the clock moved by the test."""
    def __init__(self, fw, level=64, ready=True, limit=100, volume=50):
        bt_link(fw)
        self.fw, self.clock, self.headset = fw, Clock(fw), Headset(fw, level)
        fw.var('g_maxvolume', C.c_ubyte).value = limit
        fw.var('g_volume', C.c_ubyte).value = volume
        if ready:
            self.headset.btvol(volume, volume)
        self.poll = fw.fn('bt_volume_poll', None)

    def reads(self):
        return len(self.fw.calls('btctl_transport_get_volume'))


@pytest.mark.parametrize('lit, failed, limit, gap', [(1, 0, 100, 400), (1, 1, 100, O['BT_VOLUME_SLOW_MS']),
                                                     (0, 0, 80, O['BT_VOLUME_LIMIT_MS']), (0, 0, 100, O['BT_VOLUME_SLOW_MS'])])
def test_the_headsets_level_is_read_at_its_pace(fw, lit, failed, limit, gap):
    vol = VolPoll(fw, limit=limit)
    fw.var('g_backlight_status', C.c_ubyte).value = lit
    fw.var('output_volume__btvol', Btvol).failed = failed
    vol.poll()
    reads = vol.reads()
    vol.clock.now += gap - 1
    vol.poll()
    assert vol.reads() == reads
    vol.clock.now += 1
    vol.poll()
    assert vol.reads() == reads + 1


def test_a_headset_that_takes_a_level_after_refusing_one_is_read_at_the_usual_pace(fw, stock_bytes):
    stock_bytes(0xa527f5, 1)  # stock responseSetVolume's level
    vol = VolPoll(fw, level=128, ready=False)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    fw.mock('device_set_volume', lambda v, *_: vol.headset.btvol(v, v) and 0)  # as stock's reaches it
    vol.headset.btvol(50, 50)  # refused: no absolute volume yet
    vol.headset.level = 64
    vol.clock.now += O['BT_VOLUME_SLOW_MS']
    vol.poll()
    vol.headset.level = 100
    vol.clock.now += 400
    vol.poll()
    assert fw.var('g_volume', C.c_ubyte).value == round(100 * 100 / 127)


@pytest.mark.parametrize('limit, want', [(100, reads_as(100)), (60, 60)])
def test_the_headsets_own_keys_move_the_q2s_volume_to_the_limit(fw, stock_bytes, limit, want):
    level = stock_bytes(0xa527f5, 1)  # stock responseSetVolume's level
    vol = VolPoll(fw, limit=limit, volume=40)
    vol.headset.level = 100
    vol.poll()
    assert fw.var('g_volume', C.c_ubyte).value == want and C.c_byte.from_address(level).value == want
    assert [c[1][:2] for c in fw.calls('device_set_volume')][-1] == (want, 1)
    assert [(c[1][0], C.string_at(c[1][1]), C.string_at(c[1][2])) for c in fw.calls('write_int_config')] == [(want, b'PLAYSET', b'VOLUME')]


def test_a_headset_turned_down_to_silence_by_its_own_keys_stays_silent(fw, stock_bytes):
    """Level 0 is a level: taken for a lost reading, the Q2 would put its old volume back in the ears."""
    stock_bytes(0xa527f5, 1)
    vol = VolPoll(fw, volume=40)
    vol.headset.level = 0
    for _ in range(3):
        vol.poll()
        vol.clock.now += O['BT_VOLUME_SLOW_MS']
    assert fw.var('g_volume', C.c_ubyte).value == 0 and vol.headset.level == 0
    assert [(c[1][0], C.string_at(c[1][2])) for c in fw.calls('write_int_config')] == [(0, b'VOLUME')]


def test_the_volume_dialogs_slider_follows_the_headset(fw, stock_bytes):
    stock_bytes(0xa527f5, 1)
    vol = VolPoll(fw, volume=40)
    name = C.create_string_buffer(b'volume_dialog')
    fw.mock('window_manager_get_top_window', lambda *_: 0x5100)
    fw.mock('widget_get_prop_str', lambda w, key, default, *_: C.addressof(name) if w == 0x5100 else default)
    fw.mock('widget_lookup', lambda w, key, *_: 0x5200 if C.string_at(key) == b'slider_vol' else 0)
    vol.headset.level = 127
    vol.poll()
    assert [(c[1][0], C.string_at(c[1][1]), c[1][2]) for c in fw.calls('widget_set_prop_int')] == [(0x5200, b'value', 100)]


def test_an_unmoved_headset_changes_nothing(fw):
    vol = VolPoll(fw)
    calls = len(fw.calls())
    vol.poll()
    assert [c[0] for c in fw.calls()[calls:] if c[0] in ('device_set_volume', 'write_int_config')] == []


@pytest.mark.parametrize('level', [128, -1])
def test_a_level_lost_falls_back_to_the_q2s_volume(fw, level):
    vol = VolPoll(fw, volume=33)
    vol.headset.level = level
    vol.poll()
    assert fw.var('output_volume__btvol', Btvol).ready == 0 and fw.calls('device_set_volume')[-1][1][:2] == (33, 0)


def test_a_reconnect_keeps_the_q2s_volume(fw):
    vol = VolPoll(fw, ready=False, volume=27)
    vol.poll()
    assert fw.calls('device_set_volume')[-1][1][:2] == (27, 0) and not fw.calls('btctl_transport_set_volume')


def test_a_dropped_link_clears_the_state(fw):
    vol = VolPoll(fw)
    fw.var('output_volume__btvol', Btvol).failed = 1
    fw.var('bt_linkstatus', C.c_ubyte).value = 0
    vol.clock.now += O['BT_VOLUME_SLOW_MS']
    vol.poll()
    state = fw.var('output_volume__btvol', Btvol)
    assert (state.ready, state.failed) == (0, 0)


# The UI loop's pacing.
def test_a_dark_and_quiet_wait_stretches_to_the_dark_poll(fw):
    sleep = fw.fn('ringnav_dark_usleep', C.c_int, C.c_uint)
    for us in (10000, 999999, 1000000, 3000000):
        sleep(us)
    C.c_int.in_dll(fw.lib, 'ui_loop__dark_quiet').value = 1
    for us in (10000, 999999, 1000000, 3000000):
        sleep(us)
    dark = O['DARK_POLL_US']
    assert [c[1][0] for c in fw.calls('fw_usleep')] == [10000, 999999, 1000000, 3000000, dark, dark, dark, 3000000]


def test_the_cover_pollers_slow_whenever_the_screen_is_off(fw):
    sleep = fw.fn('ringnav_dark_cover_usleep', C.c_int, C.c_uint)
    sleep(50000)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    sleep(50000)
    assert [c[1][0] for c in fw.calls('fw_usleep')] == [O['DARK_POLL_US'], 50000]


class Scheduling:
    """ringnav_mainscheduling: the player's position as stock's cache has it, the clock as the test moves it."""
    def __init__(self, fw, status=2, sec=10, total=200, lit=1):
        self.clock, self.status, self.sec, self.total = Clock(fw), status, sec, total
        fw.var('g_backlight_status', C.c_ubyte).value = lit
        fw.mock('mclGetPlayStatus', lambda *_: self.status)
        fw.mock('player_playtime_and_length', self.position)
        fw.mock('player_mainscheduling', lambda *_: 5)
        self.fw, self.run = fw, fw.fn('ringnav_mainscheduling', C.c_int)

    def position(self, sec, total, *_):
        C.c_int.from_address(sec).value, C.c_int.from_address(total).value = self.sec, self.total
        return 0

    def at(self, *offsets):
        """Which passes, ms after the first, ran stock's scheduling."""
        start, ran = self.clock.now, []
        for t in offsets:
            self.clock.now = start + t
            ran.append(self.run() == 5)
        return ran


def test_mainscheduling_runs_every_100_ms(fw):
    assert Scheduling(fw).at(0, 50, 99, 100, 150, 200) == [True, False, False, True, False, True]


@pytest.mark.parametrize('status,way,preload,fd,close', [
    (1, 0, 0, 9, True), (2, 0, 0, 9, False), (3, 0, 0, 9, False),
    (1, 1, 0, 9, False), (1, 2, 0, 9, False), (1, 0, 1, 9, False), (1, 0, 0, -1, False)])
def test_dac_power_off_releases_only_a_stopped_wired_pcm_once(fw, mcl, status, way, preload, fd, close):
    sched = Scheduling(fw, status=1)
    timer = fw.var('fw_ctx_g_dacoff_time', C.c_int)
    fw.mock('mclGetOutputWay', lambda *_: way)
    mcl.fd, mcl.preload = fd, preload
    timer.value = -1
    sched.at(0)  # already off at startup
    timer.value = 30
    sched.at(1000)
    assert not fw.calls('fw_send')
    timer.value, sched.status = -1, status
    sched.at(1000, 2000)
    assert [(a[0], C.string_at(a[1], a[2]), a[3]) for _, a in fw.calls('fw_send')] == (
        [(9, b'{mcl-orderstop\\null}', 0x4040)] if close else [])
    assert not fw.calls('mclOrderStop')  # would clear a saved seek


def test_dark_and_quiet_it_runs_every_dark_poll(fw):
    sched = Scheduling(fw)
    C.c_int.in_dll(fw.lib, 'ui_loop__dark_quiet').value = 1
    poll = O['DARK_POLL_US'] // 1000
    assert sched.at(0, 100, poll - 1, poll) == [True, False, False, True]


def test_the_tracks_last_second_runs_every_pass_until_2_s_after(fw):
    sched = Scheduling(fw, sec=199, total=200)
    assert sched.at(0, 1, 2, 3) == [True] * 4
    sched.sec, sched.total = 0, 180  # the next track has started
    assert sched.at(0, 1, 1999, 2000, 2098, 2099) == [True, True, True, False, False, True]  # then paced again


def test_paused_at_the_end_it_stays_paced(fw):
    sched = Scheduling(fw, status=3, sec=199, total=200)
    assert sched.at(0, 1, 2) == [True, False, False]


def test_dark_mid_track_it_runs_every_dark_poll(fw):
    poll = O['DARK_POLL_US'] // 1000
    sched = Scheduling(fw, sec=10, total=200, lit=0)
    assert sched.at(0, 100, poll - 1, poll) == [True, False, False, True]


def test_dark_in_the_last_7_s_it_runs_every_100_ms(fw):
    sched = Scheduling(fw, sec=192, total=200, lit=0)  # 8 s left: a second apart
    assert sched.at(0, 100) == [True, False]
    sched.sec = 193  # 7 s left: Gapless's next file goes under 6 s from the end, polled at once
    assert sched.at(0, 99, 100) == [True, False, True]


def test_dark_from_a_tracks_third_second_it_runs_a_second_apart(fw):
    assert Scheduling(fw, sec=2, total=200, lit=0).at(0, 100) == [True, False]


@pytest.mark.parametrize('status, sec, total, lit', [
    (2, 1, 6, 0),    # a track 7 s long or shorter
    (2, 10, 0, 0),   # no length known
    (2, -1, 200, 0), # no position yet
    (2, 1, 200, 0),  # a track's first seconds: what stock does after a change
    (3, 10, 200, 0), # paused
    (2, 10, 200, 1), # lit
])
def test_dark_keeps_100_ms_without_a_known_mid_track(fw, status, sec, total, lit):
    assert Scheduling(fw, status=status, sec=sec, total=total, lit=lit).at(0, 99, 100) == [True, False, True]


def test_mainscheduling_at_a_zero_clock_still_paces(fw):
    sched = Scheduling(fw)
    sched.clock.now = 0
    assert sched.at(0, 50, 101) == [True, False, True]  # its stamp is 1, never 0 (a ms late)


def now_playing_top(fw, name=b'playing_page'):
    page = C.create_string_buffer(name)
    fw.mock('window_manager_get_top_window', lambda *_: 0x5100)
    fw.mock('widget_get_prop_str', lambda w, key, default, *_: C.addressof(page) if w == 0x5100 and C.string_at(key) == b'name' else default)
    return page


@pytest.mark.parametrize('top, glide, marquee, off, over, animating', [
    (b'playing_page', 1, 0, 0, 0, 1), (b'home_page', 1, 0, 0, 0, 0), (b'playing_page', 0, 0, 0, 0, 0),
    (b'playing_page', 0, 1, 5, 40, 1), (b'playing_page', 0, 1, 0, 40, 0), (b'playing_page', 0, 1, 40, 40, 0),
    (b'playing_page', 0, 0, 5, 40, 0),
])
def test_now_playing_animates_while_its_lyrics_glide_or_its_marquee_moves(fw, st, top, glide, marquee, off, over, animating):
    keep = now_playing_top(fw, top)
    st('lyric_glide').value, st('np_marquee', C.c_uint).value, st('np_off').value, st('np_over').value = glide, marquee, off, over
    assert fw.fn('ui_loop__np_animating', C.c_int)() == animating
    if not glide and not (marquee and 0 < off < over):
        assert not fw.calls('window_manager_get_top_window') and not fw.calls('time_now_ms')


class Wm:
    """The window manager: its vtable's paint (+0xc) at +0x94, a Python stand-in that counts."""
    PAINT = C.CFUNCTYPE(C.c_int, C.c_void_p)

    def __init__(self, fw, animating=0):
        self.block, self.vtable, self.painted = C.create_string_buffer(0x200), C.create_string_buffer(0x40), []
        self.paint = self.PAINT(lambda wm: self.painted.append(wm) or 0)
        struct.pack_into('<Q', self.vtable, 0xc, C.cast(self.paint, C.c_void_p).value)
        struct.pack_into('<Q', self.block, 0x94, C.addressof(self.vtable))
        self.p = C.addressof(self.block)
        fw.mock('window_manager_is_animating', lambda *_: animating)
        self.call = fw.fn('ringnav_wm_paint', C.c_int, C.c_void_p)


@pytest.mark.parametrize('lit, animating, painted', [(1, 0, 1), (0, 0, 0), (0, 1, 1), (1, 1, 1)])
def test_dark_the_window_manager_paints_only_an_animation(fw, lit, animating, painted):
    fw.var('g_backlight_status', C.c_ubyte).value = lit
    wm = Wm(fw, animating)
    assert wm.call(wm.p) == 0 and len(wm.painted) == painted


@pytest.mark.parametrize('native', [0, 1])
def test_a_game_on_the_framebuffer_keeps_the_ui_off_it(fw, native):
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    gm = fw.var('addon__gm', Game)
    gm.pid, gm.native = 78, native
    wm = Wm(fw)
    assert wm.call(wm.p) == 0 and wm.painted == ([wm.p] if native else [])  # Now Playing over the game paints


@pytest.mark.parametrize('native', [0, 1])
def test_a_game_in_front_keeps_the_loop_paced_and_one_behind_now_playing_doesnt(fw, native):
    keep = now_playing_top(fw, b'home_page')
    gm = fw.var('addon__gm', Game)
    gm.pid, gm.native = 78, native
    assert fw.fn('ui_loop__np_animating', C.c_int)() == (not native)


NP_UPDATE = 0x540a28  # Now Playing's update: (window, force); the title, artist, heart and lyric rows only forced or flagged


class NowPlayingFront:
    """Now Playing in front, lit, its page 0x5100; stock's update at its address
    is an x86-64 jump to a Python stand-in, and it and the window manager's paint log what ran, in order.
    The song is the title in g_song_name, which the update draws."""
    UPDATE = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_int)

    def __init__(self, fw, st):
        self.st, self.log, self.saved = st, [], C.string_at(NP_UPDATE, 12)
        self.update = self.UPDATE(lambda win, force: self.log.append(('update', win, force)) or 0)
        claim(NP_UPDATE)
        C.memmove(NP_UPDATE, b'\x48\xb8' + struct.pack('<Q', C.cast(self.update, C.c_void_p).value) + b'\xff\xe0', 12)
        self.lit = fw.var('g_backlight_status', C.c_ubyte)
        self.lit.value = 1
        st('np_win', C.c_void_p).value = 0x5100
        self.top = 0x5100
        fw.mock('window_manager_get_top_window', lambda *_: self.top)
        self.name = fw.var('fw_ctx_g_song_name', C.c_char * 512)
        self.wm = Wm(fw)
        self.wm.paint = Wm.PAINT(lambda wm: self.log.append(('paint',)) or 0)
        struct.pack_into('<Q', self.wm.vtable, 0xc, C.cast(self.wm.paint, C.c_void_p).value)

    def song(self, title):
        self.name.value = title  # player_get_id3info wrote the new song's title

    def frame(self):
        self.log.clear()
        self.wm.call(self.wm.p)
        return self.log[:]

    def close(self):
        C.memmove(NP_UPDATE, self.saved, 12)
        assert not libc.mprotect(NP_UPDATE & ~0xfff, 0x2000, 3)


@pytest.fixture
def np_front(fw, st):
    front = NowPlayingFront(fw, st)
    front.song(b'A')
    front.frame()  # the page as it opened: this song drawn
    yield front
    front.close()


DRAWN, PAINTED = ('update', 0x5100, 1), ('paint',)


def test_a_skip_draws_the_new_songs_title_and_heart_in_the_frame_after_its_tags(np_front):
    """Stock's update writes them only forced or on a flag something else may have taken; the frame after the
    skip's tags land forces it, before the paint, once."""
    assert np_front.frame() == [PAINTED]  # nothing changed
    np_front.song(b'B')
    assert [np_front.frame(), np_front.frame()] == [[DRAWN, PAINTED], [PAINTED]]


def test_a_cue_tracks_change_in_the_same_file_is_drawn_by_its_title(np_front):
    """A CUE sheet's tracks share the file: stock writes each track's own title."""
    np_front.song(b'Track 2')
    assert np_front.frame() == [DRAWN, PAINTED]


def test_only_the_displayed_title_and_artist_trigger_a_refresh(fw, np_front):
    artist = fw.var('fw_ctx_g_song_artist', C.c_char * 256)
    np_front.name[511], artist[255] = b'x', b'y'
    assert np_front.frame() == [PAINTED]  # bytes past both terminators
    artist.value = b'BC'
    assert np_front.frame() == [DRAWN, PAINTED]
    np_front.song(b'AB')
    artist.value = b'C'
    assert np_front.frame() == [DRAWN, PAINTED]  # same bytes, different field boundary
    np_front.name.raw, artist.raw = b'A' * 512, b'B' * 256
    assert np_front.frame() == [DRAWN, PAINTED]
    artist[255] = b'C'
    assert np_front.frame() == [DRAWN, PAINTED]


def queue_of(fw, *songs):
    """Stock's play queue of songs, each (path, album)."""
    rows, addrs = [], []
    for path, album in songs:
        rec, p, a = C.create_string_buffer(0x60), C.create_string_buffer(path), C.create_string_buffer(album)
        struct.pack_into('<Q', rec, O['REC_PATH'], C.addressof(p))
        struct.pack_into('<Q', rec, O['REC_ALBUM'], C.addressof(a))
        rows.append((rec, p, a))
        addrs.append(C.addressof(rec))
    fw.keep.append(rows)  # alive as long as the test, beside the mocks fw.mock keeps there
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = Deques(fw).new(addrs)


def test_a_title_written_after_the_queue_moved_is_drawn_by_a_second_update(fw, np_front, mcl):
    """The track moves first and stock writes its title a pass later: the key moves again, and the update runs again,
    after the title changed."""
    queue_of(fw, (b'/a', b'One'), (b'/b', b'Two'))
    mcl.pos = 0
    np_front.frame()
    mcl.pos = 1
    assert np_front.frame() == [DRAWN, PAINTED]
    np_front.song(b'B')
    assert [np_front.frame(), np_front.frame()] == [[DRAWN, PAINTED], [PAINTED]]


def test_a_song_changed_while_dark_is_drawn_in_the_first_lit_frame(np_front):
    np_front.lit.value = 0
    np_front.song(b'B')
    assert np_front.frame() == []  # dark: no paint and no update
    np_front.lit.value = 1
    assert np_front.frame() == [DRAWN, PAINTED]


def test_a_dark_frame_a_window_animation_paints_draws_nothing(fw, np_front):
    fw.mock('window_manager_is_animating', lambda *_: 1)
    np_front.lit.value = 0
    np_front.song(b'B')
    assert np_front.frame() == [PAINTED]


def test_a_closed_page_is_not_updated(np_front, st):
    st('np_win', C.c_void_p).value = 0
    np_front.song(b'B')
    assert np_front.frame() == [PAINTED]


def test_the_album_and_place_are_written_before_the_paint(fw, np_front, st, mcl):
    """np_sync's writes land before the paint, not inside it, where an invalidate can be dropped."""
    queue_of(fw, (b'/a', b'Blue Train'))
    mcl.pos = 0
    st('np_album', C.c_void_p).value, st('np_pos', C.c_void_p).value = 0xa1, 0xa2
    fw.mock('widget_set_text_utf8', lambda w, s, *_: np_front.log.append(('text', w, C.string_at(s))) and 0)
    assert [e for e in np_front.frame() if e[0] != 'update'] == [('text', 0xa2, b'1 of 1'), ('text', 0xa1, b'Blue Train'), PAINTED]


def test_now_playing_waits_while_behind_a_window_or_its_bar_is_held(np_front, st):
    """Another window in front (its return runs stock's forced update); a scrub or a paused seek's wait holds the
    bar, which the update would set to the player's second: drawn once they end."""
    np_front.song(b'B')
    np_front.top = 0x5200
    assert np_front.frame() == [PAINTED]
    np_front.top = 0x5100
    st('scrub').value = 1
    assert np_front.frame() == [PAINTED]
    st('scrub').value = 0
    assert np_front.frame() == [DRAWN, PAINTED]


# The page's 250 ms timer calls its update through ringnav_np_tick (NP_TICK in tools/build.py).
FLAGS = ('g_autochange_flag', 'g_forcerefresh_flag', 'g_playcover_finishflag')  # what the update consumes


def tick(fw, force=0):
    return fw.fn('ringnav_np_tick', C.c_int, C.c_void_p, C.c_int)(0x5100, force)


def test_a_dark_tick_skips_the_update(fw, np_front):
    """A minute dark on the page: 240 ticks, no update."""
    np_front.lit.value = 0
    np_front.log.clear()
    assert [tick(fw) for _ in range(240)] == [0] * 240 and np_front.log == []


@pytest.mark.parametrize('flag', FLAGS)
def test_a_dark_tick_with_a_flag_set_runs_the_update(fw, np_front, flag):
    """A track change, a forced refresh or new art: the update takes its flag on the same tick as before."""
    np_front.lit.value = 0
    fw.var(flag, C.c_ubyte).value = 1
    np_front.log.clear()
    tick(fw)
    assert np_front.log == [('update', 0x5100, 0)]


def test_a_dark_forced_tick_runs_the_update(fw, np_front):
    np_front.lit.value = 0
    np_front.log.clear()
    tick(fw, 1)
    assert np_front.log == [('update', 0x5100, 1)]


@pytest.mark.parametrize('stream', [0xf1, 0xf2])
def test_a_dark_tick_on_a_stream_runs_the_update(fw, np_front, stream):
    """A stream's change shows the buffering spinner, and only a later tick stops its animation."""
    np_front.lit.value = 0
    fw.mock('mclGetPlayType', lambda *_: stream)
    np_front.log.clear()
    tick(fw)
    assert np_front.log == [('update', 0x5100, 0)]


def test_a_lit_tick_runs_the_update_as_stock(fw, np_front):
    np_front.log.clear()
    tick(fw), tick(fw, 1)
    assert np_front.log == [('update', 0x5100, 0), ('update', 0x5100, 1)]


def test_the_first_lit_frame_after_skipped_ticks_updates_once(fw, np_front):
    np_front.lit.value = 0
    for _ in range(3):
        tick(fw)
    np_front.lit.value = 1
    assert [np_front.frame(), np_front.frame()] == [[('update', 0x5100, 0), PAINTED], [PAINTED]]


def test_a_song_changed_while_ticks_were_skipped_is_drawn_by_one_forced_update(fw, np_front):
    np_front.lit.value = 0
    tick(fw)
    np_front.song(b'B')
    tick(fw)
    np_front.lit.value = 1
    assert [np_front.frame(), np_front.frame()] == [[DRAWN, PAINTED], [PAINTED]]


def test_a_lit_tick_after_the_dark_leaves_no_update_owed(fw, np_front):
    """The page behind a window at wake: the timer's next tick draws it, so its return to the front owes none."""
    np_front.lit.value = 0
    tick(fw)
    np_front.lit.value = 1
    np_front.top = 0x5200
    assert np_front.frame() == [PAINTED]
    tick(fw)
    np_front.top = 0x5100
    assert np_front.frame() == [PAINTED]


def test_no_window_manager_is_stocks_bad_params(fw):
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    assert Wm(fw).call(None) == 0x10


# Key Tone (buzzeer_switch).
MCU, MCU_WRITE = 9, 0x80044d76  # /dev/mcu's descriptor here; libhardware2's mcu_write_data_timeout request


class Buzzer:
    """pthread_create runs the click's worker at once, or leaves it running, or fails. The worker's
    /dev/mcu opens and takes the write, unless `mcu` names the call that fails ('open' or 'ioctl')."""
    def __init__(self, fw, mode='run', lit=True, mcu=None):
        self.mode, self.mcu, self.sent, self.closed = mode, mcu, [], []
        fw.var('g_keytone_flag', C.c_ubyte).value = 1
        fw.var('g_backlight_status', C.c_ubyte).value = lit
        fw.mock('fw_pthread_create', self.create)
        fw.mock('fw_open', self.open)
        fw.mock('fw_ioctl', self.ioctl)
        fw.mock('fw_close', lambda fd, *_: self.closed.append(fd) if fd == MCU else 0)
        self.click = fw.fn('ringnav_buzzer', C.c_int, C.c_int)
        self.fw = fw

    def create(self, tid, attr, start, arg, *_):
        if self.mode == 'fail':
            return 11
        if self.mode == 'run':
            C.CFUNCTYPE(C.c_void_p, C.c_void_p)(start)(arg)
        return 0

    def open(self, path, flags, *_):
        if C.string_at(path) != b'/dev/mcu':
            return 0  # as the stub answers any other file
        assert flags == 2  # O_RDWR, as mcu_open
        return -1 if self.mcu == 'open' else MCU

    def ioctl(self, fd, request, arg, *_):
        class Write(C.Structure):  # mcu_write_data_timeout's: the data, its length, the timeout
            _fields_ = [('data', C.c_char_p), ('len', C.c_int), ('timeout', C.c_int)]
        if fd != MCU:
            return 0
        write = Write.from_address(arg)
        self.sent.append((request & 0xffffffff, write.data, write.len, write.timeout))
        if isinstance(self.mcu, int): return self.mcu
        return -1 if self.mcu == 'ioctl' else write.len

    def clicks(self):
        """How many clicks the MCU was handed."""
        return len(self.sent)

    def stocks(self):
        """Stock's own command, each with the argument its click had."""
        return [c[1][0] for c in self.fw.calls('stock_buzzer_trampoline')]


def test_a_click_sounds_on_a_worker(fw):
    buzzer = Buzzer(fw)
    assert buzzer.click(1) == 0 and buzzer.click(0) == 0
    assert buzzer.sent == [(MCU_WRITE, b'buzzer', 7, 300000)] * 2  # cmd_mcu write_str buzzer's write
    assert buzzer.closed == [MCU, MCU] and not buzzer.stocks()


@pytest.mark.parametrize('fails', ['open', 'ioctl', 0])
def test_a_click_the_mcu_wont_take_is_stocks_command(fw, fails):
    buzzer = Buzzer(fw, mcu=fails)
    buzzer.click(1)
    assert buzzer.stocks() == [1] and buzzer.closed == [MCU] * (fails != 'open')


@pytest.mark.parametrize('sent', [1, 3, 6])
def test_a_short_mcu_write_only_retries_the_missing_bytes_once(fw, sent):
    buzzer = Buzzer(fw, mcu=sent)
    buzzer.click(1)
    assert buzzer.sent == [(MCU_WRITE, b'buzzer', 7, 300000), (MCU_WRITE, b'buzzer'[sent:], 7 - sent, 0)]
    assert buzzer.closed == [MCU] and not buzzer.stocks()


def test_a_click_while_one_sounds_is_dropped(fw):
    buzzer = Buzzer(fw, 'hold')
    buzzer.click(1), buzzer.click(1)
    assert len(fw.calls('fw_pthread_create')) == 1


def test_a_worker_that_cant_start_leaves_the_next_click_free(fw):
    buzzer = Buzzer(fw, 'fail')
    buzzer.click(1)
    buzzer.mode = 'run'
    buzzer.click(1)
    assert buzzer.clicks() == 1


def test_key_tone_off_is_silent(fw):
    buzzer = Buzzer(fw)
    fw.var('g_keytone_flag', C.c_ubyte).value = 0
    buzzer.click(1)
    assert not fw.calls('fw_pthread_create')


@pytest.mark.parametrize('listener', ['g_po_status', 'g_bal_status', 'bluetooth'])
@pytest.mark.parametrize('keytone_hp', [b'0', b'1'])
def test_headphones_silence_the_speaker_unless_click_with_headphones(fw, listener, keytone_hp):
    Config(fw, KEYTONEHP=keytone_hp)
    buzzer = Buzzer(fw)
    if listener == 'bluetooth':
        fw.mock('mclGetOutputWay', lambda *_: 1)
    else:
        fw.var(listener, C.c_ubyte).value = 1
    buzzer.click(1)
    assert buzzer.clicks() == (keytone_hp == b'1')


# Widgets: a tree the C walks through stock's accessors, each widget a zeroed block holding the fields
# it reads directly (box, parent, emitter, a scroll view's flags and offsets, a selector's index).
W_X, W_PARENT, W_EMITTER = O['W_X'], O['W_PARENT'], O['W_EMITTER']
EVENT_TYPE, EVENT_KEY, EVENT_TARGET = O['EVENT_TYPE'], O['EVENT_KEY'], O['EVENT_TARGET']
SELECTOR_INDEX, SCROLL_X, SCROLL_Y = O['SELECTOR_INDEX'], O['SCROLL_X'], O['SCROLL_Y']
EVT_CLICK, EVT_DESTROY, EVT_VALUE_CHANGED = O['EVT_CLICK'], O['EVT_DESTROY'], O['EVT_VALUE_CHANGED']
CANVAS_LCD, LCD_FILL_COLOR, LCD_STROKE_COLOR = O['CANVAS_LCD'], O['LCD_FILL_COLOR'], O['LCD_STROKE_COLOR']
HANDLER = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)
TIMER = C.CFUNCTYPE(C.c_int, C.c_void_p)


class W:
    def __init__(self, ui, kind, name=None, x=0, y=0, w=375, h=40, text=None, click=False, options=0, **ints):
        self.ui, self.kind, self.name, self.options = ui, kind.encode(), name and name.encode(), options
        self.block = C.create_string_buffer(0x400)
        self.p = C.addressof(self.block)
        self.ints = {k.encode(): v for k, v in ints.items()}
        self.strs, self.children, self.parent, self.visible, self.text, self.utf8 = {}, [], None, 1, None, None
        self.opacity = 255
        struct.pack_into('<4i', self.block, W_X, x, y, w, h)
        if click:  # an emitter whose one item is an EVT_CLICK handler (clickable)
            self.item, self.emitter = C.create_string_buffer(0x40), C.create_string_buffer(0x10)
            struct.pack_into('<i', self.item, O['EMIT_TYPE'], EVT_CLICK)
            struct.pack_into('<Q', self.emitter, 0, C.addressof(self.item))
            struct.pack_into('<Q', self.block, W_EMITTER, C.addressof(self.emitter))
        if text is not None:
            self.set_text(text)
        ui.by[self.p] = self

    def add(self, child):
        child.parent = self
        self.children.append(child)
        struct.pack_into('<Q', child.block, W_PARENT, self.p)
        return child

    def set_text(self, text):
        self.text = (C.c_uint * (len(text) + 1))(*map(ord, text), 0)

    def int(self, off, value=None):
        if value is None:
            return struct.unpack_from('<i', self.block, off)[0]
        struct.pack_into('<i', self.block, off, value)

    def box(self):
        return struct.unpack_from('<4i', self.block, W_X)

    def find(self, name):
        for c in self.children:
            if c.name == name:
                return c
            got = c.find(name)
            if got:
                return got
        return None


class Ui:
    """Stock's widget and window-manager calls over W trees; timers, clicks and handlers kept to run."""
    def __init__(self, fw, lit=True):
        self.fw, self.by, self.strings, self.top = fw, {}, {}, None
        self.animating, self.timers, self.next_timer, self.clicks, self.handlers = 0, {}, 100, [], []
        self.wm = W(self, 'window_manager')
        self.invalidated = []
        m = fw.mock
        m('window_manager', lambda *_: self.wm.p)
        m('window_manager_get_top_window', lambda *_: self.top.p if self.top else 0)
        m('window_manager_is_animating', lambda *_: self.animating)
        m('window_manager_get_pointer_pressed', lambda *_: 0)
        m('widget_get_type', lambda w, *_: self.cstr(self.by[w].kind) if w in self.by else self.cstr(b''))
        m('widget_get_prop_str', self.get_str)
        m('widget_get_prop_int', lambda w, key, default, *_: self.by[w].ints.get(C.string_at(key), C.c_int(default).value)
          if w in self.by else default)
        m('widget_get_prop_bool', lambda w, key, default, *_: self.by[w].ints.get(C.string_at(key), default) if w in self.by else default)
        m('widget_set_prop_int', self.set_int)
        m('widget_set_prop_str', lambda w, key, value, *_: self.by[w].strs.__setitem__(C.string_at(key), C.string_at(value)) and 0)
        m('widget_get_visible', lambda w, *_: self.by[w].visible if w in self.by else 0)
        m('widget_set_visible', lambda w, v, *_: setattr(self.by[w], 'visible', v) if w in self.by else 0)
        m('widget_count_children', lambda w, *_: len(self.by[w].children) if w in self.by else 0)
        m('widget_get_child', lambda w, i, *_: self.by[w].children[i].p if w in self.by and i < len(self.by[w].children) else 0)
        m('widget_lookup', self.lookup)
        m('widget_get_text', lambda w, *_: C.addressof(self.by[w].text) if w in self.by and self.by[w].text else 0)
        m('widget_set_text_utf8', lambda w, s, *_: setattr(self.by[w], 'utf8', C.string_at(s)) if w in self.by else 0)
        m('widget_set_opacity', lambda w, v, *_: setattr(self.by[w], 'opacity', v) if w in self.by else 0)
        m('widget_move_resize', lambda w, x, y, ww, hh, *_: struct.pack_into('<4i', self.by[w].block, W_X, x, y, ww, hh) if w in self.by else 0)
        m('widget_invalidate_force', lambda w, *_: self.invalidated.append(w))
        m('widget_on', self.on)
        m('image_create', lambda parent, x, y, w, h, *_: self.by[parent].add(W(self, 'image', x=x, y=y, w=w, h=h)).p)
        m('timer_add', self.timer_add)
        m('timer_remove', lambda t, *_: self.timers.pop(t, None) and 0)
        m('stock_dispatch_trampoline', self.dispatch)
        m('pointer_event_init', self.pointer_event)
        m('text_selector_count_options', lambda w, *_: self.by[w].options)
        m('text_selector_set_selected_index', lambda w, i, *_: self.by[w].int(SELECTOR_INDEX, i))
        m('scroll_view_set_offset', lambda w, x, y, *_: (self.by[w].int(SCROLL_X, x), self.by[w].int(SCROLL_Y, y)) and 0)
        m('stock_keyup_trampoline', lambda *_: 0)
        fw.var('g_backlight_status', C.c_ubyte).value = lit

    def cstr(self, s):
        return C.addressof(self.strings.setdefault(s, C.create_string_buffer(s)))

    def get_str(self, w, key, default, *_):
        node, key = self.by.get(w), C.string_at(key)
        if node and key == b'name' and node.name:
            return self.cstr(node.name)
        if node and key in node.strs:
            return self.cstr(node.strs[key])
        return default

    def set_int(self, w, key, value, *_):
        if w in self.by:
            self.by[w].ints[C.string_at(key)] = C.c_int(value).value
        return 0

    def lookup(self, w, name, *_):
        node = self.by.get(w)
        found = node.find(C.string_at(name)) if node else None
        return found.p if found else 0

    def on(self, w, kind, fn, ctx, *_):
        self.handlers.append((w, kind, fn, ctx))
        return len(self.handlers)

    def emit(self, w, kind):
        """Run w's handlers for kind, as stock's emitter would."""
        e = C.create_string_buffer(0x40)
        struct.pack_into('<i', e, EVENT_TYPE, kind)
        for hw, hk, fn, ctx in list(self.handlers):
            if hw == w.p and hk == kind:
                HANDLER(fn)(ctx, C.addressof(e))

    def timer_add(self, fn, ctx, ms, *_):
        self.next_timer += 1
        self.timers[self.next_timer] = (fn, ctx, ms)
        return self.next_timer

    def fire(self, fn_name=None, timer=None):
        """Run a timer, the one whose function is fn_name (a static's navigation__ name) if given; a
        result other than 8 (RET_REPEAT) removes it, as stock does."""
        if timer is None:
            want = C.cast(getattr(self.fw.lib, fn_name), C.c_void_p).value
            timer = [t for t, (fn, _, _) in self.timers.items() if fn == want][-1]
        fn, ctx, _ = self.timers[timer]
        result = TIMER(fn)(ctx)
        if result != 8:
            self.timers.pop(timer, None)
        return result

    def due(self, fn_name):
        want = C.cast(getattr(self.fw.lib, fn_name), C.c_void_p).value
        return [t for t, (fn, _, _) in self.timers.items() if fn == want]

    def dispatch(self, target, event, *_):
        node = self.by.get(target)
        self.clicks.append((node.name if node else target, C.c_int.from_address(event + EVENT_TYPE).value if event else None))
        return 0

    def pointer_event(self, buf, kind, target, x, y, *_):
        C.c_int.from_address(buf + EVENT_TYPE).value = kind
        C.c_void_p.from_address(buf + EVENT_TARGET).value = target
        return buf

    def window(self, name, kind='window'):
        top = W(self, kind, name, h=320)
        struct.pack_into('<Q', top.block, W_PARENT, self.wm.p)
        self.top = top
        return top


def list_page(ui, name='sysset_page', rows=5, row_h=40, height=200):
    """A settings page as stock builds one: a list_view holding a vertical scroll_view of clickable rows
    (and its scroll bar)."""
    top = ui.window(name)
    lv = top.add(W(ui, 'list_view', h=height))
    sv = lv.add(W(ui, 'scroll_view', 'view', h=height))
    sv.block[O['VIEW_VERTICAL']] = 1
    sv.int(O['VIEW_CONTENT_H'], rows * row_h)
    for i in range(rows):
        sv.add(W(ui, 'list_item', 'row%d' % i, y=i * row_h, h=row_h, text='Row %d' % i, click=True))
    lv.add(W(ui, 'scroll_bar_m'))
    return sv


def list_ui(fw, row=None):
    ui = Ui(fw)
    sv = list_page(ui)
    if row is not None:
        select(fw, sv, row)
    return ui, sv


def select(fw, sv, row):
    """The list as its page left it, row selected and in view (ringnav_select, a page's own row)."""
    fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(sv.p, row, len(sv.children))
    assert sv.ints[SEL] == row


SEL = b'_ringnav_index'


class Keys:
    """ringnav, the key release filter, with the clock the test moves."""
    def __init__(self, fw, stock_bytes, now=100000):
        self.clock = Clock(fw, now)
        for at in (O['KEY_LOCKOUT'], O['BOOT_KEY_GUARD'], O['RETURN_RELEASE_LATCH']):
            stock_bytes(at, 1)
        stock_bytes(O['SCAN_DONE'])
        self.ringnav = fw.fn('ringnav', C.c_int, C.c_void_p, C.c_void_p)
        self.keydown = fw.fn('ringnav_keydown', C.c_int, C.c_void_p, C.c_void_p)

    def __call__(self, key, after=0):
        self.clock.now += after
        return self.ringnav(None, key_event(key, UP))

    def press(self, key, after=0):
        self.clock.now += after
        return self.keydown(None, key_event(key, DOWN))


@pytest.fixture
def keys(fw, stock_bytes):
    fw.mock('stock_keyup_trampoline', lambda *_: 0)  # stock lets the release reach the page
    return Keys(fw, stock_bytes)


def test_the_wheel_moves_the_selection_a_row_a_tick(fw, keys):
    ui, sv = list_ui(fw, 0)  # the page as its first paint left it
    assert keys(KEY_NEXT) == STOP and sv.ints[SEL] == 1
    assert keys(KEY_NEXT, 200) == STOP and sv.ints[SEL] == 2
    assert keys(KEY_PREV, 200) == STOP and sv.ints[SEL] == 1


class Land(C.Structure):  # coverflow_land.c's land, the landing's state
    _fields_ = [('from_', C.c_int * 4), ('to', C.c_int * 3), ('len', C.c_int), ('travel', C.c_int), ('out_at', C.c_int),
                ('out_ms', C.c_int), ('np_at', C.c_int), ('np_ms', C.c_int), ('shelf', C.c_void_p), ('l_back', C.c_void_p),
                ('l_front', C.c_void_p), ('paper', C.c_uint), ('l_top', C.c_int), ('flat', C.c_int),
                ('inset', C.c_void_p), ('pixels', C.c_int), ('win', C.c_void_p), ('art', C.c_void_p),
                ('frame', C.c_void_p), ('top', C.c_void_p), ('back', C.c_void_p), ('front', C.c_void_p),
                ('timer', C.c_uint), ('at', C.c_uint), ('t0', C.c_uint), ('path', C.c_uint), ('row', C.c_int),
                ('ms', C.c_int), ('got', C.c_int), ('veil', C.c_int), ('box', C.c_int * 4), ('waiting', C.c_int)]


LIBC = C.CDLL(None)
LIBC.calloc.restype, LIBC.calloc.argtypes = C.c_void_p, [C.c_size_t, C.c_size_t]


class Flip(C.Structure):  # coverflow_render.c's cf_flip_t, fl
    _fields_ = [('frame', C.c_void_p), ('back', C.c_void_p), ('front', C.c_void_p), ('panel', C.c_void_p),
                ('sheet', C.c_void_p), ('title', C.c_void_p), ('artist', C.c_void_p), ('timer', C.c_uint),
                ('t0', C.c_uint), ('dir', C.c_int), ('drawn', C.c_int), ('light', C.c_int), ('card', C.c_int)]


def test_cover_flow_s_landing_takes_centre_and_ends_on_the_wheel_or_return(fw, keys):
    """From the click until its motion ends (coverflow_turning, land_key): Centre does nothing; a turn of the wheel
    or Return ends the landing and goes on as with no landing, once Now Playing takes keys."""
    ui, sv = list_ui(fw, 1)
    assert ui.top
    C.c_void_p.from_address(ui.wm.p + O['W_KEY_TARGET']).value = ui.top.p  # opened: its keys' target
    land = fw.var('coverflow_land__land', Land)
    for key in (KEY_NEXT, KEY_RETURN):
        land.front, land.ms = LIBC.calloc(4, 1), -1  # clicked, not painted yet
        stock = len(fw.calls('stock_keyup_trampoline'))
        assert keys(KEY_CENTER) == STOP and land.front and len(fw.calls('stock_keyup_trampoline')) == stock
        keys(key, 400)
        assert not land.front and len(fw.calls('stock_keyup_trampoline')) == stock + 1  # on, as with no landing
    assert sv.ints[SEL] == 2  # the wheel's tick moved the row
    C.c_void_p.from_address(ui.wm.p + O['W_KEY_TARGET']).value = None  # Now Playing's open event not yet run
    latch = C.c_ubyte.from_address(O['RETURN_RELEASE_LATCH'])
    for held in (0, 1):
        latch.value, stock = held, len(fw.calls('stock_keyup_trampoline'))
        land.front, land.ms = LIBC.calloc(4, 1), -1
        assert (keys(KEY_RETURN, 400) == STOP) == (not held) and not land.front  # ended; dropped, not Cover Flow's
        assert len(fw.calls('stock_keyup_trampoline')) == stock + held  # a held Return's release: stock consumes its latch
    latch.value = 0


def test_cover_flow_s_flip_takes_centre_and_return_but_not_the_wheel(fw, keys):
    ui, sv = list_ui(fw, 1)
    fw.var('fl', Flip).dir = 1
    assert keys(KEY_CENTER) == STOP and keys(KEY_RETURN, 200) == STOP and not fw.calls('stock_keyup_trampoline')
    keys(KEY_NEXT, 200)
    assert sv.ints[SEL] == 2  # the wheel goes on as it did
    latch = C.c_ubyte.from_address(O['RETURN_RELEASE_LATCH'])
    latch.value, stock = 1, len(fw.calls('stock_keyup_trampoline'))
    keys(KEY_RETURN, 200)
    assert len(fw.calls('stock_keyup_trampoline')) == stock + 1  # a held Return's release: stock's filter consumes its latch
    latch.value = 0


def test_a_row_lit_as_its_page_goes_stays_where_it_is(fw):
    """ringnav_light: a tap on the panel's last row, 4 px of it shown, lights it with no scroll, or the landing's
    capture would turn from a row off."""
    ui = Ui(fw)
    sv = list_page(ui, rows=8, height=284)  # row 7 at 280: its top 4 px
    select(fw, sv, 0)
    scrolls = len(fw.calls('scroll_view_set_offset'))
    glide = C.c_void_p.from_address(sv.p + O['VIEW_ANIMATOR'])
    glide.value = 0x1234  # a glide still running: stopped where it is
    fw.fn('ringnav_light', None, C.c_void_p, C.c_int)(sv.p, 7)
    assert sv.ints[SEL] == 7 and len(fw.calls('scroll_view_set_offset')) == scrolls
    assert fw.calls('widget_animator_destroy')[-1][1][0] == 0x1234 and not glide.value
    fw.fn('ringnav_select', None, C.c_void_p, C.c_int, C.c_int)(sv.p, 7, 8)
    assert len(fw.calls('scroll_view_set_offset')) == scrolls + 1  # a page's own row is still shown whole


def test_a_row_lit_as_its_page_goes_ends_touch_mode(fw, st):
    """coverflow_land.c's landing lights the picked row, though a tap's touch mode hid the selection."""
    ui, sv = list_ui(fw)
    st('touch_mode').value, st('untouch_timer', C.c_uint).value = 1, 5
    fw.fn('ringnav_light', None, C.c_void_p, C.c_int)(sv.p, 3)
    assert sv.ints[SEL] == 3 and st('touch_mode').value == 0 and st('untouch_timer', C.c_uint).value == 0
    assert [c[1][0] for c in fw.calls('timer_remove')] == [5]


def test_a_ring_list_bumps_at_its_end_then_carries_over_after_a_pause(fw, keys):
    ui, sv = list_ui(fw, 4)
    keys(KEY_NEXT)
    assert sv.ints[SEL] == 4 and ui.due('navigation__fx_expire')  # the bump repaints
    keys(KEY_NEXT, 100)
    assert sv.ints[SEL] == 4  # a spin hard-stops at the end
    keys(KEY_NEXT, O['EDGE_PAUSE_MS'])
    assert sv.ints[SEL] == 0
    keys(KEY_PREV, 50)
    keys(KEY_PREV, O['EDGE_PAUSE_MS'])
    assert sv.ints[SEL] == 4  # and back round the top


def test_a_list_that_loads_more_at_its_end_stops_there(fw, keys):
    ui = Ui(fw)
    sv = list_page(ui, 'tidal_viewall_page')
    select(fw, sv, 4)
    for _ in range(3):
        keys(KEY_NEXT, 1000)
    assert sv.ints[SEL] == 4


TICK_MS = 40  # a brisk spin's ticks


def test_a_fast_spin_on_a_long_list_speeds_up(fw, keys):
    ui = Ui(fw)
    sv = list_page(ui, rows=SHORT_LIST_MAX + 200)
    select(fw, sv, 0)
    seen = []
    for i in range(30):
        keys(KEY_NEXT, 0 if i == 0 else TICK_MS)
        seen.append(sv.ints[SEL])
    steps = [b - a for a, b in zip([0] + seen, seen)]
    first = len(range(0, LIST_FIRST_MS, TICK_MS))  # the ticks spun inside LIST_FIRST_MS
    assert steps[:first] == [1] * first and steps[first] > 1 and steps == sorted(steps)  # one row a tick, then faster
    assert ui.due('navigation__letter_expire')  # the fast-scroll letter shows


def test_a_short_list_never_speeds_up(fw, keys):
    ui = Ui(fw)
    sv = list_page(ui, rows=SHORT_LIST_MAX)
    select(fw, sv, 0)
    assert (SHORT_LIST_MAX - 2) * TICK_MS > LIST_FIRST_MS  # long enough a spin to speed a long list up
    seen = []
    for _ in range(SHORT_LIST_MAX - 1):
        keys(KEY_NEXT, TICK_MS)
        seen.append(sv.ints[SEL])
    assert seen == list(range(1, SHORT_LIST_MAX))  # a row a tick to the last


def test_the_wheel_scrolls_the_selected_row_into_view(fw, keys):
    ui = Ui(fw)
    sv = list_page(ui, rows=20, height=200)
    select(fw, sv, 0)
    for _ in range(10):
        keys(KEY_NEXT, 200)
    top = sv.int(SCROLL_Y)
    assert sv.ints[SEL] == 10 and top <= 10 * 40 and 11 * 40 <= top + 200  # row 10 shows whole


def test_centre_clicks_the_row_once_its_double_press_window_passes(fw, keys):
    ui, sv = list_ui(fw, 2)
    assert keys(KEY_CENTER) == STOP and ui.clicks == []
    assert [ui.timers[t][2] for t in ui.due('navigation__confirm_center')] == [O['DOUBLE_CLICK_MS']]
    keys.clock.now += O['DOUBLE_CLICK_MS']
    ui.fire('navigation__confirm_center')
    assert ui.clicks == [(b'row2', EVT_CLICK)]


def test_a_double_centre_is_stocks_screen_off_and_clicks_nothing(fw, keys):
    ui, sv = list_ui(fw, 2)
    keys(KEY_CENTER)
    assert keys(KEY_CENTER, 100) == 0  # stock's downstream short press turns the screen off
    assert not ui.due('navigation__confirm_center') and ui.clicks == []


def test_a_row_changed_under_a_pending_centre_clicks_nothing(fw, keys):
    ui, sv = list_ui(fw, 2)
    keys(KEY_CENTER)
    timer = ui.due('navigation__confirm_center')[0]
    sv.children[2].set_text('Another row')  # the list rebound under it
    keys.clock.now += O['DOUBLE_CLICK_MS']
    ui.fire(timer=timer)
    assert ui.clicks == []


def test_a_wheel_tick_ends_a_pending_centre(fw, keys):
    ui, sv = list_ui(fw, 2)
    keys(KEY_CENTER)
    keys(KEY_NEXT, 50)
    assert not ui.due('navigation__confirm_center') and sv.ints[SEL] == 3


def test_a_page_outside_the_allowlist_keeps_stocks_keys(fw, keys):
    ui = Ui(fw)
    sv = list_page(ui, 'unknown_page')
    select(fw, sv, 0)
    assert keys(KEY_NEXT) == 0 and sv.ints[SEL] == 0


def test_a_tick_while_a_page_slides_is_held_and_replayed(fw, keys):
    ui, sv = list_ui(fw, 0)
    ui.animating = 1
    assert keys(KEY_NEXT) == STOP and keys(KEY_NEXT, 10) == STOP and sv.ints[SEL] == 0
    timers = ui.due('navigation__replay_wheel')
    assert len(timers) == 1 and ui.timers[timers[0]][2] == O['HOLD_POLL_MS']
    assert ui.fire(timer=timers[0]) == 8 and sv.ints[SEL] == 0  # still sliding: it waits
    ui.animating = 0
    keys.clock.now += 50
    assert ui.fire(timer=timers[0]) == 8 and sv.ints[SEL] == 1
    assert ui.fire(timer=timers[0]) == 0 and sv.ints[SEL] == 2 and not ui.due('navigation__replay_wheel')


def test_a_landing_drops_the_held_ticks(fw, keys, st):
    """drop_held, from land_start: ticks held before a tap's pick on Cover Flow's panel are not replayed into the
    landing, where land_key would read one as a fresh turn and end it."""
    ui, sv = list_ui(fw, 0)
    ui.animating = 1
    keys(KEY_NEXT, 5)
    keys(KEY_NEXT, 5)
    land = fw.var('coverflow_land__land', Land)
    land.front, land.ms, land.len = LIBC.calloc(4, 1), -1, 400  # the pick: its press under way
    fw.fn('drop_held', None)()
    ui.animating = 0
    keys.clock.now += 50
    assert ui.fire('navigation__replay_wheel') == 0 and not ui.due('navigation__replay_wheel')
    assert land.front and sv.ints[SEL] == 0  # the landing stays; the list didn't move
    fw.fn('coverflow_land__land_end', None)()


def test_a_reversal_drops_the_held_ticks(fw, keys, st):
    ui = Ui(fw)
    sv = list_page(ui, rows=40)
    select(fw, sv, 2)
    ui.animating = 1
    for _ in range(O['HOLD_MAX']):
        keys(KEY_NEXT, 5)
    keys(KEY_PREV, 5)  # one tick back drops them all, not one of them, and is dropped itself
    assert st('held').value == 0
    ui.animating = 0
    keys.clock.now += 50
    while ui.due('navigation__replay_wheel'):
        ui.fire('navigation__replay_wheel')
    assert sv.ints[SEL] == 2


def test_a_reversal_after_the_slide_drops_the_ticks_still_replaying(fw, keys):
    ui = Ui(fw)
    sv = list_page(ui, rows=40)
    select(fw, sv, 5)
    ui.animating = 1
    for _ in range(3):
        keys(KEY_NEXT, 5)
    ui.animating = 0
    keys(KEY_PREV, 5)  # the page is ready, its replay not yet run: the tick back drops the turn
    keys.clock.now += 50
    while ui.due('navigation__replay_wheel'):
        ui.fire('navigation__replay_wheel')
    assert sv.ints[SEL] == 5


def test_hold_max_ticks_all_play_into_a_list_that_loads_late(fw, keys, st):
    ui = Ui(fw)
    ui.window('sysset_page')  # its list not built yet
    for _ in range(O['HOLD_MAX']):
        keys(KEY_NEXT, 5)
    ui.fire('navigation__replay_wheel')  # a poll before the list is built holds its tick again
    assert st('held').value == O['HOLD_MAX']
    sv = list_page(ui, rows=40)
    select(fw, sv, 0)
    while ui.due('navigation__replay_wheel'):
        ui.fire('navigation__replay_wheel')
    assert sv.ints[SEL] == O['HOLD_MAX']


def test_held_ticks_too_old_are_dropped(fw, keys):
    ui, sv = list_ui(fw, 0)
    ui.animating = 1
    keys(KEY_NEXT)
    ui.animating = 0
    keys.clock.now += O['HOLD_MS'] + 1
    assert ui.fire('navigation__replay_wheel') == 0 and sv.ints[SEL] == 0


def test_a_tick_before_the_list_loads_is_held_for_it(fw, keys):
    ui = Ui(fw)
    ui.window('sysset_page')  # its list not built yet
    keys(KEY_NEXT)
    assert ui.due('navigation__replay_wheel')
    sv = list_page(ui)  # the page as it has loaded
    select(fw, sv, 0)
    ui.fire('navigation__replay_wheel')
    assert sv.ints[SEL] == 1


def test_held_ticks_stop_at_hold_max(fw, keys, st):
    ui = Ui(fw)
    list_page(ui, rows=40)
    ui.animating = 1
    for _ in range(20):
        keys(KEY_NEXT, 5)
    assert st('held').value == O['HOLD_MAX']


def test_a_button_ends_a_held_turn(fw, keys, st):
    ui = Ui(fw)
    list_page(ui)
    ui.animating = 1
    keys(KEY_NEXT)
    keys(KEY_RETURN, 5)
    assert st('held').value == 0


def test_key_tone_clicks_once_per_row_change_on_a_list(fw, keys):
    ui = Ui(fw)
    sv = list_page(ui, 'about_page')
    select(fw, sv, 3)
    tone = fw.var('g_keytone_flag', C.c_ubyte)
    tone.value = 1
    seen = []
    fw.mock('stock_keydown_trampoline', lambda *_: seen.append(tone.value) and 0)
    keys.press(KEY_NEXT)
    assert seen == [0] and tone.value == 1  # the press is silenced, stock's own handling still runs
    keys(KEY_NEXT)
    assert sv.ints[SEL] == 4 and len(fw.calls('buzzeer_switch')) == 1
    keys.press(KEY_NEXT, 300)
    keys(KEY_NEXT)
    assert sv.ints[SEL] == 4 and len(fw.calls('buzzeer_switch')) == 1  # no row change, no click


@pytest.mark.parametrize('key', [KEY_PLAY, KEY_CENTER, KEY_FWD_BTN])
def test_other_keys_keep_stocks_press_click(fw, keys, key):
    ui = Ui(fw)
    list_page(ui)
    tone = fw.var('g_keytone_flag', C.c_ubyte)
    tone.value = 1
    seen = []
    fw.mock('stock_keydown_trampoline', lambda *_: seen.append(tone.value) and 0)
    keys.press(key)
    assert seen == [1]


def test_a_press_on_a_page_without_rows_keeps_its_click(fw, keys):
    ui = Ui(fw)
    ui.window('sysset_page')
    tone = fw.var('g_keytone_flag', C.c_ubyte)
    tone.value = 1
    seen = []
    fw.mock('stock_keydown_trampoline', lambda *_: seen.append(tone.value) and 0)
    keys.press(KEY_NEXT)
    assert seen == [1]


@pytest.mark.parametrize('name, stock, result', [(b'coverflow_page', 0, STOP), (b'coverflow_page', 5, 5), (b'home_page', 0, 0)])
def test_coverflows_wheel_press_stops_short_of_the_list_under_it(fw, keys, name, stock, result):
    ui = Ui(fw)
    ui.window(name.decode())
    fw.mock('stock_keydown_trampoline', lambda *_: stock)
    assert keys.press(KEY_NEXT) == result


def test_no_event_drops_the_pending_press(fw, keys, st):
    ui, sv = list_ui(fw, 1)
    keys(KEY_CENTER)
    assert fw.fn('ringnav', C.c_int, C.c_void_p, C.c_void_p)(None, None) == 0
    assert not ui.due('navigation__confirm_center') and st('center_timer', C.c_uint).value == 0


@pytest.mark.parametrize('flip', [0, 1])  # 1: pulled down over Cover Flow's 270 ms flip, which drops Centre and Return
@pytest.mark.parametrize('key', [KEY_CENTER, KEY_RETURN])
def test_centre_or_return_closes_quick_settings(fw, keys, key, flip):
    ui = Ui(fw)
    top = ui.window('statusbar_dialog', 'dialog')
    fw.var('fl', Flip).dir = flip
    assert keys(key) == STOP
    assert [c[1][0] for c in fw.calls('dialog_quit')] == [top.p]


def test_a_held_returns_release_goes_to_stock(fw, keys):
    ui = Ui(fw)
    ui.window('statusbar_dialog', 'dialog')
    C.c_ubyte.from_address(O['RETURN_RELEASE_LATCH']).value = 1
    keys(KEY_RETURN)
    assert not fw.calls('dialog_quit') and fw.calls('stock_keyup_trampoline')


@pytest.mark.parametrize('done, closed', [(1, 1), (0, 0)])
def test_a_finished_scans_dialog_closes_at_once(fw, keys, done, closed):
    ui = Ui(fw)
    ui.window('updatemusic_dialog', 'dialog')
    C.c_int.from_address(O['SCAN_DONE']).value = done
    keys(KEY_RETURN)
    assert len(fw.calls('dialog_quit')) == closed


def test_after_a_scan_centre_and_return_are_the_page_s_again(fw, keys):
    """Stock clears SCAN_DONE only as its next scan's dialog opens."""
    ui, _ = list_ui(fw, 1)
    C.c_int.from_address(O['SCAN_DONE']).value = 3
    assert keys(KEY_CENTER) == STOP
    keys.clock.now += O['DOUBLE_CLICK_MS']
    ui.fire('navigation__confirm_center')
    assert ui.clicks == [(b'row1', EVT_CLICK)]
    assert keys(KEY_RETURN, 1000) == 0 and not fw.calls('dialog_quit')  # stock's, which goes back


def search_edit(fw, ui, name):
    im = C.create_string_buffer(0x40)
    field = ui.top.find(name.encode()) if ui.top else None
    edit = field or W(ui, 'edit', name)
    struct.pack_into('<Q', im, O['IM_WIDGET'], edit.p)
    fw.mock('input_method', lambda *_: C.addressof(im))
    return im, edit


EDIT_NAME = host.tools_build.need(re.search(r'#define EDIT_NAME "([^"]+)"', (host.ROOT/'patch/peq.h').read_text()),
                                  'no EDIT_NAME in peq.h')[1]  # our own T9 edits


@pytest.mark.parametrize('name, emptied', [('search_edit', False), (EDIT_NAME, True)])
def test_return_closes_the_keyboard_before_the_page(fw, keys, name, emptied):
    ui = Ui(fw)
    ui.window('search_dialog', 'dialog')
    im, edit = search_edit(fw, ui, name)
    edit.utf8 = b'abc'
    assert keys(KEY_RETURN) == STOP
    assert [c[1][:2] for c in fw.calls('widget_set_focused')] == [(edit.p, 0)]
    assert [c[1][:2] for c in fw.calls('input_method_request')] == [(C.addressof(im), 0)]
    assert (edit.utf8 == b'') == emptied and not fw.calls('stock_keyup_trampoline')  # ours is a cancel


def test_return_on_another_edit_goes_to_stock(fw, keys):
    ui = Ui(fw)
    ui.window('search_dialog', 'dialog')
    search_edit(fw, ui, 'other_edit')
    keys(KEY_RETURN)
    assert not fw.calls('input_method_request') and fw.calls('stock_keyup_trampoline')


def keyboard_up(fw, ui):
    """Search with T9 up: the keyboard is the top window, the history list under it (#365)."""
    sv = list_page(ui, 'search_dialog')
    search_edit(fw, ui, 'search_edit')
    ui.window('kb_default_t9', 'keyboard')
    return sv


def screen_offs(fw):
    return [C.c_int.from_address(c[1][1] + EVENT_KEY).value for c in fw.calls('on_wm_keyup_fun')]


@pytest.mark.parametrize('gap', [None, O['DOUBLE_CLICK_MS']])
def test_one_centre_over_the_keyboard_does_nothing(fw, keys, gap):
    """Stock's power key would turn the screen off on it; a second after the double press's window is one too."""
    ui = Ui(fw)
    keyboard_up(fw, ui)
    presses = [keys(KEY_CENTER)] + ([keys(KEY_CENTER, gap)] if gap else [])
    assert presses == [STOP] * len(presses)  # stock's on_wm_keyup_fun never sees it
    assert not screen_offs(fw) and not ui.clicks and not ui.timers and not fw.calls('input_method_request')


def test_a_double_centre_over_the_keyboard_turns_the_screen_off_once(fw, keys):
    ui = Ui(fw)
    keyboard_up(fw, ui)
    keys(KEY_CENTER)
    assert keys(KEY_CENTER, O['DOUBLE_CLICK_MS'] - 1) == STOP and screen_offs(fw) == [KEY_CENTER]
    assert keys(KEY_CENTER, 1) == STOP and screen_offs(fw) == [KEY_CENTER]  # a third starts a new pair
    assert not ui.clicks and not ui.timers


def test_the_wheel_over_the_keyboard_and_centre_over_the_volume_stay_stocks(fw, keys):
    ui = Ui(fw)
    keyboard_up(fw, ui)
    assert keys(KEY_NEXT) == 0  # the volume
    ui.window('volume_dialog', 'dialog')
    assert keys(KEY_CENTER, 1000) == 0  # stock's screen off


def typing(fw, on=1, edit='search_edit', name='kb_default_t9', ui=None):
    Config(fw, KBWHEEL=on)
    if ui is None:
        ui = Ui(fw)
        ui.window('search_dialog', 'dialog')
    search_edit(fw, ui, edit)
    kb = ui.window(name, 'keyboard')
    panel = kb.add(W(ui, 'pages', 'panel', active=0))
    for page, rows in [('lower', ['. abc def del', 'ghi jkl mno shift', 'pqrs tuv wxyz action', 'sym 123 space']),
                       ('symnum', ['1 2 3 del', '4 5 6 0', '7 8 9 action', '. abc space'])]:
        group = panel.add(W(ui, 'clip_view', page))
        for row in rows:
            line = group.add(W(ui, 'view'))
            for key in row.split():
                line.add(W(ui, 'button', key, w=68, h=60))
    fw.fn('kb_cursor', None, C.c_void_p)(kb.p)
    return ui, kb, panel


def library_search(fw, results=False, rows=0):
    ui = Ui(fw)
    sv = list_page(ui, 'search_dialog', rows)
    win = ui.top
    assert win is not None
    win.kind = b'dialog'
    field = win.add(W(ui, 'list_item', 'list_item_search', click=True))
    field.add(W(ui, 'edit', 'search_edit'))
    tabs = win.add(W(ui, 'tab_control', 'tab_control'))
    tabs.visible = int(results)
    group = tabs.add(W(ui, 'tab_button_group', 'tab_button_group'))
    pages = tabs.add(W(ui, 'pages', 'pages', active=0))
    for name in ('track', 'artist', 'album', 'genre'):
        group.add(W(ui, 'tab_button', 'btn_' + name, click=True))
        pages.add(W(ui, 'view', name))
    fw.fn('ringnav_search_init', C.c_int, C.c_void_p, C.c_void_p)(win.p, None)
    return ui, sv, pages


@pytest.mark.parametrize('results, rows, key', [
    (False, 0, KEY_CENTER), (False, 2, KEY_BACK_BTN), (False, 2, KEY_FWD_BTN),
    (True, 2, KEY_BACK_BTN), (True, 0, KEY_CENTER)])
def test_open_library_search_with_the_keys_gives_just_that_keyboard_the_wheel(fw, keys, st, results, rows, key):
    ui, _, _ = library_search(fw, results, rows)
    win = ui.top
    st('touch_mode').value = 1
    lockout = C.c_ubyte.from_address(O['KEY_LOCKOUT'])
    lockout.value = 8
    assert keys(key) == STOP and ui.clicks == [(b'list_item_search', EVT_CLICK)]
    assert not lockout.value
    assert not fw.calls('prev_quick_click') and not fw.calls('next_quick_click')
    _, kb, _ = typing(fw, on=0, ui=ui)
    assert keys(KEY_NEXT, 100) == STOP and keys(KEY_CENTER, 100) == STOP
    assert ui.clicks[-1] == (b'abc', EVT_CLICK)
    ui.emit(kb, EVT_DESTROY)
    ui.top = win
    st('touch_mode').value = 1
    typing(fw, on=0, ui=ui)  # the next one opened by touch
    assert keys(KEY_NEXT, 100) == STOP


@pytest.mark.parametrize('touch, other', [(False, False), (True, False), (False, True), (True, True)])
def test_search_can_focus_its_keyboard_as_the_dialog_opens(fw, keys, st, touch, other):
    ui, _, _ = library_search(fw)
    st('touch_mode').value = touch
    if other:
        ui.window('other_dialog', 'dialog')
    typing(fw, on=0, ui=ui)
    assert (keys(KEY_NEXT) == STOP) == (not other)


def test_search_keys_change_category_without_opening_a_pending_row_or_skipping_music(fw, keys):
    ui, sv, pages = library_search(fw, True, 3)
    select(fw, sv, 0)
    assert keys(KEY_NEXT) == STOP and sv.ints[SEL] == 1
    assert keys(KEY_CENTER, 100) == STOP and ui.due('navigation__confirm_center')
    for before, after in [(0, 1), (1, 2), (2, 3), (3, 3), (3, 2), (2, 1), (1, 0)]:
        pages.ints[b'active'] = before
        count = len(ui.clicks)
        assert keys(KEY_BACK_BTN if after < before else KEY_FWD_BTN, 100) == STOP
        assert not ui.due('navigation__confirm_center')
        if after == before:
            assert len(ui.clicks) == count
        else:
            button = ui.top.find((b'btn_track', b'btn_artist', b'btn_album', b'btn_genre')[after])
            assert button.ints[b'value'] == 1 and ui.clicks[count:] == [(button.name, EVT_CLICK)]
    ui.window('other_page')
    assert keys(KEY_FWD_BTN, 100) == 0


@pytest.mark.parametrize('rows', [0, 1, 3])
@pytest.mark.parametrize('tab, key, target', [
    (None, KEY_PREV, b'list_item_search'), (0, KEY_PREV, b'list_item_search'),
    (0, KEY_NEXT, b'btn_artist'), (1, KEY_NEXT, b'btn_album'), (2, KEY_NEXT, b'btn_genre'),
    (3, KEY_PREV, b'btn_album'), (3, KEY_NEXT, b'list_item_search')])
def test_the_wheel_alone_can_leave_a_search_list_for_the_next_tab_or_the_field(fw, keys, rows, tab, key, target):
    ui, sv, pages = library_search(fw, tab is not None, rows)
    pages.ints[b'active'] = tab or 0
    if rows:
        end = rows - 1 if key == KEY_NEXT else 0
        select(fw, sv, end)
        assert keys(key) == STOP and keys(key, O['EDGE_PAUSE_MS'] - 1) == STOP
        assert sv.ints[SEL] == end and not ui.clicks
    assert keys(key, O['EDGE_PAUSE_MS']) == STOP
    assert ui.clicks == [(target, EVT_CLICK)]
    assert not fw.calls('prev_quick_click') and not fw.calls('next_quick_click')


def test_library_search_history_still_opens_by_wheel(fw, keys):
    ui, sv, _ = library_search(fw, rows=3)
    select(fw, sv, 0)
    assert keys(KEY_NEXT) == STOP and keys(KEY_CENTER, 100) == STOP
    keys.clock.now += O['DOUBLE_CLICK_MS']
    ui.fire('navigation__confirm_center')
    assert ui.clicks == [(b'row1', EVT_CLICK)]


def test_search_alternates_taps_and_turns_and_return_keeps_the_query(fw, keys, st):
    ui, _, _ = library_search(fw)
    st('touch_mode').value = 1
    edit = ui.top.find(b'search_edit')
    edit.utf8 = b'abc'
    _, kb, _ = typing(fw, on=0, ui=ui)
    fw.mock('widget_index_of', lambda w, *_: ui.by[w].parent.children.index(ui.by[w]))
    tap = fw.fn('ringnav_dispatch', C.c_int, C.c_void_p, C.c_void_p)
    for name, step, next_key in [(b'shift', KEY_NEXT, b'pqrs'), (b'sym', KEY_PREV, b'action')]:
        tap(kb.find(name).p, key_event(0, EVT_CLICK))
        assert keys(step) == STOP and keys(KEY_CENTER) == STOP
        assert ui.clicks[-2:] == [(name, EVT_CLICK), (next_key, EVT_CLICK)]
    assert keys(KEY_PLAY) == 0  # normal playback
    assert keys(KEY_RETURN) == STOP and len(fw.calls('input_method_request')) == 1
    assert edit.utf8 == b'abc' and not fw.calls('navigator_back')


def test_wheel_typing_scrolls_through_all_rows_and_centre_clicks_the_key(fw, keys):
    ui, kb, panel = typing(fw)
    canvas = Canvas(fw)
    focus = fw.var('kb_focus', C.c_void_p)
    assert focus.value == kb.find(b'.').p
    fw.fn('kb_wheel_paint', None, C.c_void_p, C.c_void_p)(focus.value, canvas.p)
    assert 'canvas_fill_rect' in canvas.drawn and canvas.fill() == 0xff123456
    buttons = [key for line in panel.children[0].children for key in line.children]
    for step in (KEY_NEXT, KEY_PREV):
        for button in (buttons if step == KEY_NEXT else [buttons[0], *buttons[:0:-1]]):
            assert focus.value == button.p and keys(KEY_CENTER, 100) == STOP
            assert ui.clicks[-1] == (button.name, EVT_CLICK)
            assert keys(step, 100) == STOP
        assert focus.value == buttons[0].p
    assert not screen_offs(fw) and not fw.calls('input_method_request')
    # Touch and wheel page changes both go through the panel, including a direct jump to numbers.
    panel.ints[b'active'] = 1
    ui.emit(panel, O['EVT_VALUE_CHANGED'])
    assert keys(KEY_CENTER) == STOP and ui.clicks[-1] == (b'1', EVT_CLICK)
    assert keys(KEY_NEXT) == STOP and keys(KEY_CENTER) == STOP and ui.clicks[-1] == (b'2', EVT_CLICK)


def test_wheel_typing_reaches_only_live_pinyin_candidates_and_returns_to_the_keypad(fw, keys):
    ui, kb, panel = typing(fw)
    focus = fw.var('kb_focus', C.c_void_p)
    strip = kb.add(W(ui, 'candidates', 'candidates', w=100))
    syllable = strip.add(W(ui, 'button', 'ni', text='ni', w=40))
    hanzi = strip.add(W(ui, 'button', 'choice', text='你', x=80, w=40))
    strip.add(W(ui, 'button', 'unused', text='old')).visible = 0
    panel.children[0].name = b'chinese'
    ui.emit(panel, EVT_VALUE_CHANGED)
    assert keys(KEY_PREV) == STOP and focus.value == hanzi.p and strip.ints[b'xoffset'] == 20
    assert keys(KEY_PREV) == STOP and focus.value == syllable.p and strip.ints[b'xoffset'] == 0
    assert keys(KEY_NEXT) == STOP and keys(KEY_CENTER) == STOP
    assert ui.clicks == [(b'choice', EVT_CLICK)] and focus.value == kb.find(b'.').p
    assert keys(KEY_PREV) == STOP and focus.value == hanzi.p
    ui.emit(kb, O['EVT_POINTER_UP_BEFORE'])  # a tap can replace the suggestions
    assert focus.value == kb.find(b'.').p
    assert keys(KEY_PREV) == STOP
    hanzi.visible = 0
    assert keys(KEY_CENTER) == STOP and len(ui.clicks) == 1
    syllable.set_text('')
    assert keys(KEY_PREV) == STOP and focus.value == kb.find(b'space').p


@pytest.mark.parametrize('on, name', [(0, 'kb_default_t9'), (2, 'kb_default_t9'), (1, 'other_keyboard')])
def test_wheel_typing_needs_a_saved_opt_in_and_the_shared_keyboard(fw, keys, on, name):
    ui, kb, panel = typing(fw, on, name=name)
    assert keys(KEY_NEXT) == 0 and keys(KEY_CENTER) == STOP and not ui.clicks
    assert keys(KEY_RETURN) == STOP and fw.calls('input_method_request')


def test_wheel_typing_only_while_frontmost_and_lit(fw, keys):
    ui, kb, panel = typing(fw)
    ui.window('volume_dialog', 'dialog')
    assert keys(KEY_CENTER) == 0 and not ui.clicks
    ui.top = kb
    lit = fw.var('g_backlight_status', C.c_ubyte)
    lit.value = 0
    keys(KEY_NEXT)
    keys(KEY_PLAY)
    assert len(fw.calls('stock_keyup_trampoline')) == 3
    lit.value = 1
    assert keys(KEY_CENTER) == STOP and ui.clicks == [(b'.', EVT_CLICK)]
    ui.emit(kb, O['EVT_DESTROY'])
    assert not fw.var('kb_focus', C.c_void_p).value
    assert keys(KEY_NEXT) == 0  # even if a new window reuses the old address
    assert keys(KEY_CENTER) == STOP and len(ui.clicks) == 1


@pytest.mark.parametrize('edit', ['search_edit', EDIT_NAME, 'playlist_name'])
@pytest.mark.parametrize('hold', [False, True])
def test_wheel_typing_return_closes_the_edit_and_keeps_the_page(fw, keys, edit, hold):
    ui, kb, panel = typing(fw, edit=edit)
    if hold:
        C.c_ubyte.from_address(O['RETURN_RELEASE_LATCH']).value = 1
        assert fw.fn('compact_now_playing', C.c_int)() == 0
    else:
        assert keys(KEY_RETURN) == STOP
    assert len(fw.calls('input_method_request')) == 1
    assert not fw.calls('navigator_back_to_home') and not fw.calls('navigator_to')
    assert bool(fw.calls('widget_set_text_utf8')) == (edit == EDIT_NAME)


def test_a_key_stock_takes_is_stocks_and_ends_the_run(fw, keys, st):
    ui = Ui(fw)
    sv = list_page(ui, rows=SHORT_LIST_MAX + 10)  # long enough to time a run
    select(fw, sv, 1)
    keys(KEY_NEXT)
    assert sv.ints[SEL] == 2 and st('wheel_run', C.c_uint).value  # a spin under way
    fw.mock('stock_keyup_trampoline', lambda *_: 5)
    assert keys(KEY_NEXT, TICK_MS) == 5 and sv.ints[SEL] == 2 and st('wheel_run', C.c_uint).value == 0


def test_a_long_power_press_release_clicks_nothing(fw, keys):
    ui, sv = list_ui(fw, 1)
    fw.var('g_power_longkey', C.c_ubyte).value = 1
    assert keys(KEY_CENTER) == 0 and not ui.due('navigation__confirm_center')


def test_a_centre_with_no_timer_to_spare_clicks_nothing(fw, keys):
    ui, sv = list_ui(fw, 1)
    fw.mock('timer_add', lambda *_: 0)
    assert keys(KEY_CENTER) == STOP and ui.clicks == []


def test_an_overdue_centre_clicks_before_the_next_key(fw, keys):
    ui, sv = list_ui(fw, 1)
    keys(KEY_CENTER)
    keys(KEY_CENTER, O['DOUBLE_CLICK_MS'] + 50)  # its timer never ran (a stalled loop)
    assert ui.clicks[:1] == [(b'row1', EVT_CLICK)]


def test_a_double_centre_off_a_list_turns_the_screen_off(fw, keys):
    ui = Ui(fw)
    ui.window('about_page')  # no rows
    keys(KEY_CENTER)
    assert keys(KEY_CENTER, 100) == STOP
    assert [C.c_int.from_address(c[1][1] + EVENT_KEY).value for c in fw.calls('on_wm_keyup_fun')] == [KEY_CENTER]


def test_a_touch_scroll_under_the_wheel_is_stopped_and_forgotten(fw, keys):
    ui, sv = list_ui(fw, 1)
    sv.ints[b'_ringnav_touch'] = 1
    keys(KEY_NEXT)
    assert sv.ints[b'_ringnav_touch'] == 0 and sv.ints[SEL] == 2


def test_a_page_without_rows_scrolls_by_the_ring_step(fw, keys):
    ui = Ui(fw)
    top = ui.window('about_page')
    sv = top.add(W(ui, 'scroll_view', 'text', h=200))
    sv.block[O['VIEW_VERTICAL']] = 1
    sv.int(O['VIEW_CONTENT_H'], 1000)
    sv.add(W(ui, 'label', h=1000, text='A long text'))
    step = host.tools_build.RING_STEP
    keys(KEY_NEXT)
    keys(KEY_NEXT, 200)
    assert sv.int(SCROLL_Y) == 2 * step
    for _ in range(30):
        keys(KEY_NEXT, 200)
    assert sv.int(SCROLL_Y) == 1000 - 200  # the view's own end
    keys(KEY_PREV, 200)
    assert sv.int(SCROLL_Y) == 800 - step


def test_return_on_now_playing_leaves_full_screen_lyrics_first(fw, keys, st):
    ui = Ui(fw)
    top = ui.window('playing_page')
    column = top.add(W(ui, 'view', 'column'))
    st('np_win', C.c_void_p).value = top.p
    st('np_slide', C.c_void_p).value = column.add(W(ui, 'slide_view', 'slide_view')).p
    st('np_lrc', C.c_void_p).value = column.add(W(ui, 'scroll_view', 'lyrics')).p
    st('np_full').value = 1
    assert keys(KEY_RETURN) == STOP and st('np_full').value == 0  # back to the column, still on the page


def test_return_by_button_ends_touch_mode_after_stocks_slide(fw, keys, st):
    ui = Ui(fw)
    list_page(ui)
    st('touch_mode').value = 1
    keys(KEY_RETURN)
    assert ui.due('untouch') and st('touch_mode').value == 1
    fw.mock('timer_add', lambda *_: 0)
    keys(KEY_RETURN, 10)
    assert st('touch_mode').value == 0  # no timer: at once


# The setting editors (stock's pages with no list).
def slider_window(ui, name='backlight_page'):
    top = ui.window(name)
    top.add(W(ui, 'button', 'img_dec', click=True))
    top.add(W(ui, 'button', 'img_add', click=True))
    return top


@pytest.mark.parametrize('name', ['backlight_page', 'maxvol_page', 'bootvol_page', 'balance_page'])
def test_the_wheel_steps_a_setting_through_its_own_buttons(fw, keys, name):
    ui = Ui(fw)
    slider_window(ui, name)
    assert keys(KEY_NEXT) == STOP and keys(KEY_PREV, 10) == STOP and keys(KEY_NEXT, 10) == STOP
    assert ui.clicks == [(b'img_add', EVT_CLICK), (b'img_dec', EVT_CLICK), (b'img_add', EVT_CLICK)]


def test_a_disabled_button_is_not_pressed(fw, keys):
    ui = Ui(fw)
    top = slider_window(ui)
    top.find(b'img_add').ints[b'enable'] = 0  # at the maximum
    keys(KEY_NEXT)
    assert ui.clicks == []


def test_the_wheel_waits_for_a_sliding_page(fw, keys):
    ui = Ui(fw)
    slider_window(ui)
    ui.animating = 1
    assert keys(KEY_NEXT) == STOP and ui.clicks == []


def test_centre_goes_back_from_a_setting_once_no_second_press_comes(fw, keys, stock_bytes):
    ui = Ui(fw)
    slider_window(ui)
    assert keys(KEY_CENTER) == STOP and not fw.calls('navigator_back')
    C.c_ubyte.from_address(O['KEY_LOCKOUT']).value = 8  # stock's lockout after the centre key
    ui.fire('setting_edit__edit_single')
    assert len(fw.calls('navigator_back')) == 1 and C.c_ubyte.from_address(O['KEY_LOCKOUT']).value == 0


def test_a_double_centre_on_a_setting_turns_the_screen_off(fw, keys):
    ui = Ui(fw)
    slider_window(ui)
    keys(KEY_CENTER)
    keys(KEY_CENTER, 100)
    assert [C.c_int.from_address(c[1][1] + EVENT_KEY).value for c in fw.calls('on_wm_keyup_fun')] == [KEY_CENTER]
    assert not ui.due('setting_edit__edit_single') and not fw.calls('navigator_back')


def test_a_centre_after_an_overdue_one_runs_it_and_waits_again(fw, keys):
    ui = Ui(fw)
    slider_window(ui)
    keys(KEY_CENTER)
    keys(KEY_CENTER, 400)  # the first's timer never ran
    assert len(fw.calls('navigator_back')) == 1 and len(ui.due('setting_edit__edit_single')) == 1


def test_a_pending_centre_does_nothing_while_the_page_slides(fw, keys):
    ui = Ui(fw)
    slider_window(ui)
    keys(KEY_CENTER)
    ui.animating = 1
    ui.fire('setting_edit__edit_single')
    assert not fw.calls('navigator_back')


def quick_window(ui, value=50, lo=10, hi=100, visible=1):
    top = ui.window('statusbar_dialog', 'dialog')
    slider = top.add(W(ui, 'slider', 'slider_backlight', value=value, min=lo, max=hi))
    slider.visible = visible
    return slider


@pytest.mark.parametrize('value, key, want', [(50, KEY_NEXT, 51), (50, KEY_PREV, 49), (100, KEY_NEXT, 100), (10, KEY_PREV, 10)])
def test_quick_settings_wheel_sets_the_brightness_slider(fw, keys, value, key, want):
    ui = Ui(fw)
    I = fw.var('fw_ctx_g_dropdown_menu_state', C.c_int)
    I.value = 3  # open
    slider = quick_window(ui, value)
    assert keys(key) == STOP and slider.ints[b'value'] == want


@pytest.mark.parametrize('state, timer, visible', [(1, -1, 1), (2, -1, 1), (3, 4, 1), (3, -1, 0)])
def test_quick_settings_wheel_waits_while_it_slides(fw, keys, state, timer, visible):
    ui = Ui(fw)
    fw.var('fw_ctx_g_dropdown_menu_state', C.c_int).value = state
    slider = quick_window(ui, visible=visible)
    slider.parent.ints[b'timer_idex'] = timer
    assert keys(KEY_NEXT) == STOP and slider.ints[b'value'] == 50


def test_quick_settings_wheel_as_volume_is_stocks(fw, keys):
    Config(fw, QSVOLUME=b'1')
    ui = Ui(fw)
    fw.var('fw_ctx_g_dropdown_menu_state', C.c_int).value = 3
    slider = quick_window(ui)
    keys(KEY_NEXT)
    assert slider.ints[b'value'] == 50 and fw.calls('stock_keyup_trampoline')


def time_window(ui, name='manualtime_page', at=(4, 2, 4, 9, 5)):
    """Stock's Set Date and Time page: a slide view of a date page (year from 2022, month, day) and a time
    page (hour 0-23, minute), and OK; the sleep timer's has hour and minute only."""
    top = ui.window(name)
    slide = top.add(W(ui, 'slide_view', 'slide_view', value=0))
    pages = [slide.add(W(ui, 'view', 'date')), slide.add(W(ui, 'view', 'time'))]
    for page in pages:
        page.add(W(ui, 'view', 'view_back'))
    fields = [('tselector_year', 30, 0), ('tselector_month', 12, 0), ('tselector_day', 31, 0), ('tselector_hour', 24, 1), ('tselector_min', 60, 1)]
    for (field, options, page), index in zip(fields, at):
        if name == 'manualtime_page' or page:
            pages[page].add(W(ui, 'text_selector', field, options=options)).int(SELECTOR_INDEX, index)
    top.add(W(ui, 'view', 'img_dot'))
    top.add(W(ui, 'view', 'slide_indicator'))
    top.add(W(ui, 'view', 'ok_box')).add(W(ui, 'button', 'btn_enter', click=True, text='OK'))
    return top


def field(top):
    return top.ints.get(b'_edit_field', 0)


def index(top, name):
    return top.find(name.encode()).int(SELECTOR_INDEX)


def centre(ui, keys):
    """A single Centre, its double-press window gone."""
    keys(KEY_CENTER, 300)
    ui.fire('setting_edit__edit_single')


def test_the_wheel_turns_the_edited_field_within_its_options(fw, keys):
    ui = Ui(fw)
    top = time_window(ui)
    top.ints[b'_edit_field'] = 1
    keys(KEY_NEXT)
    assert index(top, 'tselector_month') == 3
    for _ in range(20):
        keys(KEY_NEXT, 10)
    assert index(top, 'tselector_month') == 11 and field(top) == 1
    assert index(top, 'tselector_year') == 4  # the others stay


def test_centre_walks_the_fields_then_presses_ok(fw, keys):
    ui = Ui(fw)
    top = time_window(ui)
    seen = []
    for _ in range(5):
        centre(ui, keys)
        seen.append(field(top))
    assert seen == [1, 2, 3, 4, 5] and ui.clicks == []
    assert top.find(b'slide_view').ints[b'value'] == 1  # the time page shows its fields
    centre(ui, keys)
    assert ui.clicks == [(b'btn_enter', EVT_CLICK)] and len(fw.calls('navigator_back')) == 1  # set, and back


@pytest.mark.parametrize('key, want', [(KEY_NEXT, 0), (KEY_PREV, 4)])
def test_the_wheel_on_ok_goes_back_to_the_fields(fw, keys, key, want):
    ui = Ui(fw)
    top = time_window(ui)
    top.ints[b'_edit_field'] = 5
    top.find(b'slide_view').ints[b'value'] = 1
    keys(key)
    assert field(top) == want and top.find(b'slide_view').ints[b'value'] == (want >= 3)


def test_the_side_buttons_step_between_fields_and_ok(fw, keys):
    ui = Ui(fw)
    top = time_window(ui)
    seen = []
    for key in [KEY_FWD_BTN] * 7 + [KEY_BACK_BTN] * 7:
        assert keys(key, 10) == STOP
        seen.append(field(top))
    assert seen == [1, 2, 3, 4, 5, 5, 5, 4, 3, 2, 1, 0, 0, 0]
    assert not fw.calls('stock_keyup_trampoline')  # not stock's track skip


def test_a_side_button_drops_a_pending_centre(fw, keys):
    ui = Ui(fw)
    top = time_window(ui)
    keys(KEY_CENTER)
    keys(KEY_FWD_BTN, 10)
    assert field(top) == 1
    keys.clock.now += O['DOUBLE_CLICK_MS']
    for timer in ui.due('setting_edit__edit_single'):
        ui.fire(timer=timer)
    assert field(top) == 1


@pytest.mark.parametrize('at, page, want', [(0, 1, 3), (2, 1, 3), (4, 0, 0), (3, 1, 3), (1, 0, 1)])
def test_a_swipe_between_pages_moves_to_that_pages_first_field(fw, keys, at, page, want):
    ui = Ui(fw)
    top = time_window(ui)
    top.ints[b'_edit_field'] = at
    top.find(b'slide_view').ints[b'value'] = page
    assert fw.fn('field_at', C.c_int, C.c_void_p)(top.p) == want


def test_the_sleep_timers_two_fields(fw, keys):
    ui = Ui(fw)
    top = time_window(ui, 'sleepshutdown_page', at=(0, 0, 0, 1, 30))
    top.find(b'time').add(W(ui, 'view', 'view_sleep'))
    keys(KEY_NEXT)
    assert index(top, 'tselector_hour') == 2
    centre(ui, keys)
    keys(KEY_PREV, 10)
    assert index(top, 'tselector_min') == 29
    centre(ui, keys)
    assert ui.clicks == [(b'btn_enter', EVT_CLICK)]


def test_return_cancels_a_pending_centre_on_the_sleep_timers_minutes(fw, keys):
    ui = Ui(fw)
    top = time_window(ui, 'sleepshutdown_page')
    top.find(b'time').add(W(ui, 'view', 'view_sleep'))
    top.ints[b'_edit_field'] = 1
    keys(KEY_CENTER)
    assert ui.due('setting_edit__edit_single')
    keys(KEY_RETURN, 10)
    assert not ui.due('setting_edit__edit_single') and not ui.clicks


def test_a_side_button_onto_the_sleep_timers_minutes_drops_a_pending_centre(fw, keys):
    ui = Ui(fw)
    top = time_window(ui, 'sleepshutdown_page')
    top.find(b'time').add(W(ui, 'view', 'view_sleep'))
    keys(KEY_CENTER)
    keys(KEY_FWD_BTN, 10)
    assert field(top) == 1
    keys.clock.now += O['DOUBLE_CLICK_MS']
    for timer in ui.due('setting_edit__edit_single'):
        ui.fire(timer=timer)
    keys(KEY_FWD_BTN, 10)
    assert field(top) == 1 and ui.clicks == []
    centre(ui, keys)
    assert ui.clicks == [(b'btn_enter', EVT_CLICK)]


class Canvas:
    """A canvas and its lcd: the fill and stroke colours stock's setters write, and what's drawn."""
    def __init__(self, fw, lcd=True):
        self.raw, self.lcd = C.create_string_buffer(0x100), C.create_string_buffer(0x200)
        if lcd:
            struct.pack_into('<Q', self.raw, CANVAS_LCD, C.addressof(self.lcd))
        struct.pack_into('<II', self.lcd, LCD_FILL_COLOR, 0xff123456, 0xff654321)
        self.p, self.texts, self.art, self.drawn, self.placed = C.addressof(self.raw), [], [], [], []
        fw.mock('canvas_set_fill_color', lambda c, color, *_: struct.pack_into('<I', self.lcd, LCD_FILL_COLOR, color & 0xffffffff))
        fw.mock('canvas_set_stroke_color', lambda c, color, *_: struct.pack_into('<I', self.lcd, LCD_STROKE_COLOR, color & 0xffffffff))
        fw.mock('canvas_draw_text_in_rect', self.text)
        fw.mock('widget_load_image', self.image)
        fw.mock('canvas_draw_image', self.place)
        for name in ('canvas_stroke_rounded_rect', 'canvas_fill_rounded_rect', 'canvas_stroke_rect', 'canvas_fill_rect'):
            fw.mock(name, lambda *a, name=name: self.drawn.append(name) and 0)

    def text(self, c, s, n, r, *_):
        self.texts.append((''.join(map(chr, (C.c_uint * n).from_address(s))), struct.unpack_from('<4i', C.string_at(r, 16))))

    def image(self, w, name, bitmap, *_):
        self.art.append(C.string_at(name).decode())
        return 0

    def place(self, c, bitmap, src, dst, *_):
        """The image just loaded (paint_art), drawn with its top left at dst's."""
        x, y = struct.unpack_from('<2i', C.string_at(dst, 8)) if dst else (None, None)
        self.placed.append((self.art[-1] if self.art else None, x, y))

    def fill(self):
        return struct.unpack_from('<I', self.lcd, LCD_FILL_COLOR)[0]

    def stroke(self):
        return struct.unpack_from('<I', self.lcd, LCD_STROKE_COLOR)[0]


def edit_paint(fw, w, canvas):
    fw.fn('navigation__edit_paint', None, C.c_void_p, C.c_void_p)(w.p if w else None, canvas.p)


def test_the_edited_field_is_framed(fw, keys):
    ui = Ui(fw)
    top = time_window(ui)
    top.ints[b'_edit_field'] = 2
    canvas = Canvas(fw)
    edit_paint(fw, top.find(b'tselector_month'), canvas)
    assert canvas.drawn == []
    edit_paint(fw, top.find(b'tselector_day'), canvas)
    assert canvas.drawn and canvas.stroke() == 0xff654321  # framed, the stroke given back


def test_ok_when_next_is_a_selected_row_with_its_label(fw, keys):
    ui = Ui(fw)
    top = time_window(ui)
    top.ints[b'_edit_field'] = 5
    canvas = Canvas(fw)
    edit_paint(fw, top.find(b'btn_enter'), canvas)
    assert [t for t, _ in canvas.texts] == ['OK'] and canvas.fill() == 0xff123456 and 'canvas_fill_rounded_rect' in canvas.drawn


@pytest.mark.parametrize('size', [(4, 40), (40, 4)])
def test_a_field_too_small_to_frame_is_left(fw, keys, size):
    ui = Ui(fw)
    top = time_window(ui)
    w = top.find(b'tselector_year')
    struct.pack_into('<ii', w.block, O['W_W'], *size)
    canvas = Canvas(fw)
    edit_paint(fw, w, canvas)
    assert canvas.drawn == []


def test_no_lcd_no_frame(fw, keys):
    ui = Ui(fw)
    top = time_window(ui)
    canvas = Canvas(fw, lcd=False)
    edit_paint(fw, top.find(b'tselector_year'), canvas)
    assert canvas.drawn == []


# Classic's Set Date and Set Time.
@pytest.fixture
def classic(fw):
    Config(fw, THEME=b'1')  # IPOD THEME 1, Classic (assets/themes/classic-light)


def open_time(fw, ui, twelve=True, at=(4, 2, 4, 21, 5)):
    fw.var('g_time24h_flag', C.c_ubyte).value = not twelve
    top = time_window(ui, at=at)
    nav = top.add(W(ui, 'view', 'view_navbar'))
    title = nav.add(W(ui, 'label', 'title'))
    fw.fn('time_open', None, C.c_void_p)(top.p)
    fw.fn('ringnav_manualtime', C.c_int, C.c_void_p, C.c_void_p)(top.p, None)
    assert fw.fn('time_form', C.c_int, C.c_void_p)(top.p) == 1
    return top, title


def test_after_a_swipe_to_the_time_the_wheel_turns_the_hour_and_no_hidden_month(fw, keys, classic):
    """A 12-hour clock's page has six fields, its AM or PM the last."""
    top, _ = open_time(fw, Ui(fw))
    top.ints[b'_edit_field'] = 1  # the month
    top.find(b'slide_view').ints[b'value'] = 1  # swiped to the time
    keys(KEY_NEXT)
    assert (index(top, 'tselector_hour'), index(top, 'tselector_month')) == (22, 2)


DATE = {b'tselector_year': 2022, b'tselector_month': 1, b'tselector_day': 1}  # what each stock selector's option 0 means


def held(top):
    """The date the selectors hold: its month and its day and year."""
    year, month, day = (top.find(n).int(SELECTOR_INDEX) + first for n, first in DATE.items())
    return month, sorted([day, year])


def named(title):
    """The date a title names: its month, by name, and its numbers."""
    text = title.utf8.decode()
    months = [m for m in range(1, 13) if calendar.month_abbr[m] in text]
    assert len(months) == 1, text
    return months[0], sorted(int(n) for n in re.findall(r'\d+', text))


def test_classic_titles_the_page_with_the_date_its_selectors_hold(fw, keys, classic):
    ui = Ui(fw)
    top, title = open_time(fw, ui)
    month, numbers = named(title)
    assert (month, numbers) == held(top)
    top.ints[b'_edit_field'] = 1
    keys(KEY_NEXT)
    assert named(title) == held(top) == (month + 1, numbers)  # the month turned on, the day and year kept


def test_classic_lays_its_selectors_over_its_painted_cells(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui)
    names = ['tselector_year', 'tselector_month', 'tselector_day', 'tselector_hour', 'tselector_min']
    boxes = [top.find(n.encode()).box() for n in names]
    assert all(top.find(n.encode()).opacity == 0 for n in names)  # still the truth, under the paint
    assert len({b[1] for b in boxes}) == 1 and boxes[0][2] > boxes[1][2] == boxes[2][2]  # one row; the year wider
    assert boxes[0][0] < boxes[1][0] < boxes[2][0] and boxes[3][0] < boxes[4][0]
    assert not top.find(b'img_dot').visible and not top.find(b'slide_indicator').visible
    assert top.find(b'btn_enter').opacity == 0  # painted too: its box is the touch


def test_classic_twelve_hour_has_an_am_pm_cell_that_crosses_noon(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, at=(4, 2, 4, 9, 5))
    ampm = [w for w in top.find(b'time').children if w.kind == b'image']
    assert len(ampm) == 1
    ui.emit(ampm[0], EVT_CLICK)
    assert index(top, 'tselector_hour') == 21 and field(top) == 5
    ui.emit(ampm[0], EVT_CLICK)
    assert index(top, 'tselector_hour') == 9


@pytest.mark.parametrize('hour, other', [(12, 0), (0, 12), (23, 11)])
def test_am_pm_moves_half_a_day_at_noon_and_midnight_too_and_stays_there(fw, keys, classic, hour, other):
    """The selector tells the window of the change AM/PM made (EVT_VALUE_CHANGED), which must not be taken for a drag."""
    ui = Ui(fw)
    top, _ = open_time(fw, ui, at=(4, 2, 4, hour, 5))
    ampm, = [w for w in top.find(b'time').children if w.kind == b'image']
    for want in other, hour:
        ui.emit(ampm, EVT_CLICK)
        ui.emit(top.find(b'tselector_hour'), EVT_VALUE_CHANGED)
        assert index(top, 'tselector_hour') == want


def test_classic_twenty_four_hour_has_no_am_pm(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, twelve=False)
    assert not [w for w in top.find(b'time').children if w.kind == b'image']
    assert fw.fn('fields', C.c_int, C.c_void_p)(top.p) == 5


@pytest.mark.parametrize('start, key, want', [(23, KEY_NEXT, 12), (12, KEY_PREV, 23), (11, KEY_NEXT, 0), (0, KEY_PREV, 11), (15, KEY_NEXT, 16)])
def test_classic_twelve_hour_wheel_keeps_the_hours_half(fw, keys, classic, start, key, want):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, at=(4, 2, 4, start, 5))
    top.ints[b'_edit_field'] = 3
    top.find(b'slide_view').ints[b'value'] = 1
    keys(key)
    assert index(top, 'tselector_hour') == want


def test_classic_twenty_four_hour_wheel_runs_the_whole_day(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, twelve=False, at=(4, 2, 4, 11, 5))
    top.ints[b'_edit_field'] = 3
    top.find(b'slide_view').ints[b'value'] = 1
    keys(KEY_NEXT)
    assert index(top, 'tselector_hour') == 12


def test_classic_wheel_stops_at_a_fields_ends(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, at=(0, 11, 4, 9, 5))
    top.ints[b'_edit_field'] = 1
    keys(KEY_NEXT)
    assert index(top, 'tselector_month') == 11 and not fw.calls('text_selector_set_selected_index')
    top.ints[b'_edit_field'] = 0
    keys(KEY_PREV, 10)
    assert index(top, 'tselector_year') == 0


@pytest.mark.parametrize('twelve, last', [(True, 5), (False, 4)])
def test_classic_centre_saves_after_the_last_field(fw, keys, classic, twelve, last):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, twelve=twelve)
    seen = []
    for _ in range(last):
        centre(ui, keys)
        seen.append(field(top))
    assert seen == list(range(1, last + 1)) and ui.clicks == []
    centre(ui, keys)
    assert ui.clicks == [(b'btn_enter', EVT_CLICK)]  # no OK stop: Save


def test_classic_side_buttons_stop_at_the_last_field(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui)
    for _ in range(8):
        keys(KEY_FWD_BTN, 10)
    assert field(top) == 5


def test_a_drag_takes_the_selection_to_its_field(fw, keys, classic):
    ui = Ui(fw)
    top, title = open_time(fw, ui)
    day = top.find(b'tselector_day')
    day.int(SELECTOR_INDEX, day.int(SELECTOR_INDEX) + 5)
    ui.emit(day, EVT_VALUE_CHANGED)
    assert field(top) == 2 and named(title) == held(top)  # the title follows the drag


def test_a_twelve_hour_drag_keeps_the_hours_half(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, at=(4, 2, 4, 21, 5))  # 9 PM
    hour = top.find(b'tselector_hour')
    hour.int(SELECTOR_INDEX, 8)  # the drag landed on 8, in the AM half
    ui.emit(hour, EVT_VALUE_CHANGED)
    assert index(top, 'tselector_hour') == 20 and field(top) == 3


@pytest.mark.parametrize('name, to', [('tselector_day', 5), ('tselector_min', 40), ('tselector_month', 0)])
def test_a_drag_of_another_field_leaves_the_hour(fw, keys, classic, name, to):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, at=(4, 2, 4, 21, 5))  # 9 PM
    dragged = top.find(name.encode())
    dragged.int(SELECTOR_INDEX, to)
    ui.emit(dragged, EVT_VALUE_CHANGED)
    assert (index(top, name), index(top, 'tselector_hour')) == (to, 21)
    top.ints[b'_edit_field'] = 3
    ui.emit(top.find(b'slide_view'), EVT_VALUE_CHANGED)  # a swipe: the drag is not taken for a new one
    assert field(top) == 3


def test_the_wheel_on_the_minute_leaves_the_hour_in_its_half(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, at=(4, 2, 4, 21, 5))  # 9 PM
    top.ints[b'_edit_field'] = 4
    top.find(b'slide_view').ints[b'value'] = 1
    keys(KEY_NEXT)
    ui.emit(top.find(b'tselector_min'), EVT_VALUE_CHANGED)  # the selector tells the window of the wheel's change too
    assert (index(top, 'tselector_min'), index(top, 'tselector_hour')) == (6, 21)


def test_a_swipe_alone_changes_no_field(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui)
    top.ints[b'_edit_field'] = 1
    ui.emit(top.find(b'slide_view'), EVT_VALUE_CHANGED)
    assert field(top) == 1


def test_the_page_closing_forgets_it(fw, keys, classic, st):
    ui = Ui(fw)
    top, _ = open_time(fw, ui)
    assert st('slider_win', C.c_void_p).value == top.p
    ui.emit(top, EVT_DESTROY)
    assert not st('slider_win', C.c_void_p).value


def time_paint(fw, top, canvas):
    fw.fn('time_paint', None, C.c_void_p, C.c_void_p)(top.p, canvas.p)


def in_box(canvas, w):
    """The text painted in w's box: a selector's cell (time_open put it there), or AM/PM's image."""
    return [t for t, r in canvas.texts if r == w.box()]


@pytest.mark.parametrize('edited', range(len(DATE)))
def test_classic_paints_the_date_page(fw, keys, classic, edited):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, at=(4, 2, 4, 21, 5))
    top.ints[b'_edit_field'] = edited
    canvas = Canvas(fw)
    time_paint(fw, top, canvas)
    cells = [top.find(n) for n in DATE]
    assert [[int(t) for t in in_box(canvas, w)] for w in cells] == [[w.int(SELECTOR_INDEX) + first] for w, first in zip(cells, DATE.values())]
    assert calendar.month_abbr[held(top)[0]] in [t for t, _ in canvas.texts]  # the tile's month
    lit = [(art, x) for art, x, _ in canvas.placed if art and '_lit_' in art]
    assert len(lit) == 1
    art, x = lit[0]
    assert min(cells, key=lambda w: abs(w.box()[0] - x)) is cells[edited]  # over the edited field
    assert art.endswith('_%d' % cells[edited].box()[2])  # its art cut to the field's width
    assert canvas.fill() == 0xff123456


@pytest.mark.parametrize('twelve, hour, shown', [(True, 21, ['9', '05', 'PM']), (True, 0, ['12', '05', 'AM']), (True, 12, ['12', '05', 'PM']),
                                                 (False, 21, ['21', '05'])])
def test_classic_paints_the_time_page(fw, keys, classic, twelve, hour, shown):
    ui = Ui(fw)
    top, _ = open_time(fw, ui, twelve=twelve, at=(4, 2, 4, hour, 5))
    top.find(b'slide_view').ints[b'value'] = 1
    top.ints[b'_edit_field'] = 3
    canvas = Canvas(fw)
    time_paint(fw, top, canvas)
    boxes = [top.find(b'tselector_hour'), top.find(b'tselector_min')] + [w for w in top.find(b'time').children if w.kind == b'image']
    assert [t for w in boxes for t in in_box(canvas, w)] == shown
    ok = top.find(b'btn_enter')
    assert in_box(canvas, ok) == [ok.utf8.decode()]  # the hidden button's label, painted in its box
    assert ':' in [t for t, _ in canvas.texts] and len([a for a in canvas.art if '_lit_' in a]) == 1


def test_classic_paints_nothing_without_an_lcd(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui)
    canvas = Canvas(fw, lcd=False)
    time_paint(fw, top, canvas)
    assert canvas.texts == [] and canvas.art == []


def test_classic_frames_no_field_itself(fw, keys, classic):
    ui = Ui(fw)
    top, _ = open_time(fw, ui)
    canvas = Canvas(fw)
    edit_paint(fw, top.find(b'tselector_year'), canvas)
    assert canvas.drawn == []  # its cells are painted lit instead


# The UI loop's pass (ringnav_sleep) and the input hook (ringnav_input).
class Loop:
    """A UI loop pass over a page, the clock and stock's sleeps watched; stock's own pass returns 42."""
    def __init__(self, fw, stock_bytes, lit=True):
        for at in (O['KEY_LOCKOUT'], O['BOOT_KEY_GUARD'], O['RETURN_RELEASE_LATCH']):
            stock_bytes(at, 1)
        self.idle = stock_bytes(O['BC_IDLE'], 1)
        self.fw, self.clock, self.ui = fw, Clock(fw, 1000000), Ui(fw, lit)
        self.page = self.ui.window('about_page')
        fw.var('fw_ctx_g_dacoff_time', C.c_int).value = -1  # the DAC is off
        fw.mock('stock_sleep_trampoline', lambda *_: 42)
        Files(fw, {})
        self.run = fw.fn('ringnav_sleep', C.c_int, C.c_void_p)

    def __call__(self, after=0):
        self.clock.now += after
        calls = len(self.fw.calls())
        assert self.run(None) == 42
        return [c[1][0] for c in self.fw.calls()[calls:] if c[0] == 'sleep_ms']

    def dark_quiet(self):
        return C.c_int.in_dll(self.fw.lib, 'ui_loop__dark_quiet').value


def test_dark_and_quiet_the_loop_idles_long(fw, stock_bytes, st):
    loop = Loop(fw, stock_bytes, lit=False)
    assert loop() == [O['DARK_IDLE_SLEEP_MS']] and loop.dark_quiet() == 1 and st('dark').value & 1


@pytest.mark.parametrize('why', ['playing', 'dac', 'wake', 'airplay', 'receiver'])
def test_dark_but_busy_the_loop_idles_short(fw, stock_bytes, st, why):
    loop = Loop(fw, stock_bytes, lit=False)
    if why == 'playing':
        fw.mock('mclGetPlayStatus', lambda *_: 2)
    elif why == 'dac':
        fw.var('fw_ctx_g_dacoff_time', C.c_int).value = 30  # counting down to the DAC's power-off
    elif why == 'wake':
        st('wake_at', C.c_uint).value = loop.clock.now - O['WAKE_MS'] + 1  # Wake's second press may come
    elif why == 'airplay':
        fw.mock('airplayGetFlag', lambda *_: 2)
    else:
        fw.var('bt__recv_pageflag', C.c_ubyte).value = 2
    assert loop() == [O['SCREEN_OFF_SLEEP_MS']] and loop.dark_quiet() == 0


def playing(fw, sec, total):
    """Stock's player playing a local track, at this second of this known length as its cache has them."""
    fw.mock('mclGetPlayStatus', lambda *_: 2)

    def times(at, length, *_):
        C.c_int.from_address(at).value, C.c_int.from_address(length).value = sec, total
        return 0
    fw.mock('player_playtime_and_length', times)


@pytest.mark.parametrize('sec, total, idle', [
    (10, 200, 'DARK_PLAY_SLEEP_MS'),
    (1800, 3600, 'DARK_PLAY_SLEEP_MS'),
    (2, 200, 'DARK_PLAY_SLEEP_MS'),    # from the track's second 2, as the scheduling
    (191, 200, 'DARK_PLAY_SLEEP_MS'),  # 9 s left
    (192, 200, 'SCREEN_OFF_SLEEP_MS'),  # 8 s: back to 100 ms a second before the scheduling's last 7 s
    (1, 200, 'SCREEN_OFF_SLEEP_MS'),   # a track's first seconds
    (10, 0, 'SCREEN_OFF_SLEEP_MS'),    # no length known
])
def test_dark_and_playing_the_loop_idles_long_only_mid_track(fw, stock_bytes, sec, total, idle):
    loop = Loop(fw, stock_bytes, lit=False)
    playing(fw, sec, total)
    assert loop() == [O[idle]] and loop.dark_quiet() == 0  # stock's status sync keeps its pace


@pytest.mark.parametrize('why', ['input', 'wake', 'airplay'])
def test_dark_mid_track_the_idle_stays_short(fw, stock_bytes, st, why):
    loop = Loop(fw, stock_bytes, lit=False)
    playing(fw, 10, 200)
    if why == 'input':
        st('last_input', C.c_uint).value = loop.clock.now
    elif why == 'wake':
        st('wake_at', C.c_uint).value = loop.clock.now - O['WAKE_MS'] + 1
    else:
        fw.mock('airplayGetFlag', lambda *_: 2)
    assert loop() == [O['SCREEN_OFF_SLEEP_MS']]


def test_dark_and_quiet_the_idle_is_short_after_an_input(fw, stock_bytes, st):
    loop = Loop(fw, stock_bytes, lit=False)
    st('last_input', C.c_uint).value = loop.clock.now  # ringnav_input's stamp
    assert loop(O['IDLE_MS'] - 1) == [O['SCREEN_OFF_SLEEP_MS']] and loop.dark_quiet() == 1
    assert loop(1) == [O['DARK_IDLE_SLEEP_MS']]


def test_dark_and_quiet_a_touch_leaves_the_long_idle(fw, stock_bytes, st):
    loop = Loop(fw, stock_bytes, lit=False)
    st('last_input', C.c_uint).value = st('touch_at', C.c_uint).value = loop.clock.now  # a touch's two stamps
    assert loop(1) == [O['DARK_IDLE_SLEEP_MS']]


def test_a_dark_wheel_turn_keeps_stocks_pace(fw, stock_bytes, st):
    loop = Loop(fw, stock_bytes, lit=False)
    st('tick_at', C.c_uint).value = loop.clock.now  # tick_gate's stamp, this very millisecond
    assert loop() == [] and loop.dark_quiet() == 1
    assert loop(O['DARK_TURN_MS'] - 1) == []
    assert loop(1) == [O['DARK_IDLE_SLEEP_MS']]


class CoversLoop(Loop):
    """Cover Flow's page open on the library's covers, eight albums, under the UI loop's own pass."""
    SLIDE_INDEX, SLIDE_SPACER = 0x78, 0x84

    def __init__(self, fw, stock_bytes):
        from test_coverflow import CLASSIC, COVERS, Fx, Rec, Th, cf, deque_of, themed
        super().__init__(fw, stock_bytes)
        themed(fw, CLASSIC)
        fw.fn('cf_restyle', None)()
        self.recs = [Rec(n, artist='Band') for n in 'ABCDEFGH']
        deque_of(fw, self.recs)
        fw.mock('slide_menu_item_width', lambda *_: 100)
        self.slide, name, artist = (self.page.add(W(self.ui, k)) for k in ('slide_menu', 'label', 'label'))
        self.slide.int(self.SLIDE_SPACER, 10)
        fw.mock('slide_menu_set_value', lambda w, i, *_: self.slide.int(self.SLIDE_INDEX, i) or 0)
        for _ in self.recs:
            self.slide.add(W(self.ui, 'image'))
        c = cf(fw)
        c.page, c.slide, c.name, c.artist, c.albums, c.screen = self.page.p, self.slide.p, name.p, artist.p, 0x5000, COVERS
        fw.var('fx', Fx).frame = 1
        self.raw, self.travel, self.held = (fw.var(f'wheel_{k}', C.c_int) for k in ('raw', 'travel', 'held'))
        self.th = fw.var('th', Th)

    def turn(self, units, ms=17):
        """A pass ms later, the wheel turned units more since the last: whether it kept the screen lit, and its clicks."""
        self.travel.value += units
        self.fw.var('fw_log_n', C.c_int).value = 0  # the log of stub calls holds 8192
        self(ms)
        asked = self.fw.calls()
        return [('reset_poweroptions_timer', (1, 1, 1)) in [(n, tuple(a[:3])) for n, a in asked], [n for n, _ in asked].count('buzzeer_switch')]

    def touch(self):
        """The page takes the wheel and a finger comes to rest on it."""
        self.fw.var('wheel_frame_at', C.c_uint).value = self.clock.now + 1000  # its frames keep coming
        self.turn(0)
        self.held.value = 1
        self.turn(0, 50), self.turn(0, 50)

    def lift(self):
        self.held.value = 0

    def index(self):
        return self.slide.int(self.SLIDE_INDEX)


@pytest.fixture
def covers(fw, stock_bytes):
    loop = CoversLoop(fw, stock_bytes)
    yield loop
    for v in (loop.raw, loop.travel, loop.held):
        v.value = 0


def test_the_wheel_turns_cover_flow_s_covers(fw, st, covers):
    """docs/internals.md: every UI pass while the covers are open. No key event comes, so the turn itself keeps the
    screen lit and the loop awake, and each album passed clicks."""
    covers.touch()
    assert covers.raw.value == 2 and not covers.th.on
    clicks = 0
    for _ in range(10):  # clockwise: on through the albums
        lit, click = covers.turn(-6)
        clicks += click
        assert lit and st('last_input', C.c_uint).value == covers.clock.now
    covers.lift()
    rest = [covers.turn(0) for _ in range(200)]
    assert not any(lit for lit, _ in rest) and not covers.th.on  # landed
    assert covers.index() == clicks + sum(click for _, click in rest) > 0


@pytest.mark.parametrize('why', ['a key just pressed', 'return', 'no finger', 'rating', 'dark'])
def test_a_turn_that_isn_t_cover_flow_s_moves_no_cover_then_or_later(fw, st, covers, why):
    """docs/internals.md: the gates ticks have, for raw travel; the rating picker over the covers has the wheel itself."""
    covers.touch()
    frame, mute = fw.var('wheel_frame_at', C.c_uint), fw.var('wheel_mute', C.c_int)
    lockout, lit = C.c_byte.from_address(O['KEY_LOCKOUT']), fw.var('g_backlight_status', C.c_ubyte)
    fresh = frame.value

    def gate(on):
        if why == 'a key just pressed':
            lockout.value = 8 * on
        elif why == 'return':
            mute.value = on
        elif why == 'no finger':
            frame.value = covers.clock.now - O['WHEEL_FRESH_MS'] if on else fresh
        elif why == 'rating':
            st('rate_on', C.c_void_p).value = covers.page.p if on else None
        else:
            lit.value = not on
    gate(1)
    for _ in range(10):
        assert covers.turn(-6) == [False, 0]
    assert covers.raw.value == (0 if why in ('rating', 'dark') else 2)
    gate(0)
    for _ in range(20):
        covers.turn(0)
    assert not covers.th.on and covers.index() == 0
    for _ in range(10):
        covers.turn(-6)
    assert covers.th.on and covers.th.goal > 0


def test_the_wheel_is_ticks_again_once_cover_flow_is_left(fw, covers):
    from test_coverflow import cf
    covers.touch()
    c = cf(fw)
    c.slide = c.page = 0
    covers.turn(-6)
    assert covers.raw.value == 0


def test_dark_a_pass_clicks_once(fw, stock_bytes):
    loop, buzzer = Loop(fw, stock_bytes, lit=False), Buzzer(fw, lit=False)
    buzzer.click(1), buzzer.click(1)  # two ticks one idle slept through
    assert buzzer.clicks() == 1
    loop()
    buzzer.click(1)
    assert buzzer.clicks() == 2


def test_a_dark_click_that_cant_start_leaves_the_pass_its_click(fw, stock_bytes):
    Loop(fw, stock_bytes, lit=False)
    buzzer = Buzzer(fw, 'fail', lit=False)
    buzzer.click(1)
    buzzer.mode = 'run'
    buzzer.click(1)
    assert buzzer.clicks() == 1


class QuickHold:
    """Return's hold (compact_now_playing) with Quick Settings pulled down over the loop's page."""
    def __init__(self, fw, loop):
        self.fw, self.loop, self.opened = fw, loop, []
        Config(fw)
        C.c_uint.from_address(O['MCL_POS']).value = 0
        fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = Deques(fw).new([1])  # a song loaded: there is a page to look at
        self.quick = loop.ui.window('statusbar_dialog', 'dialog')
        fw.mock('navigator_switch_to_with_context', lambda name, *_: self.opened.append(C.string_at(name)) and 0)
        assert fw.fn('compact_now_playing', C.c_int)() == 0
        assert [c[1][0] for c in fw.calls('dialog_quit')] == [self.quick.p] and self.opened == []

    def close(self):
        self.loop.ui.top = self.loop.page  # the dialog's own idle closed it


def test_a_held_return_over_quick_settings_closes_it_then_acts_on_the_page_under(fw, stock_bytes, st):
    loop = Loop(fw, stock_bytes)
    hold = QuickHold(fw, loop)
    loop()  # the same millisecond, the dialog still up
    assert hold.opened == []
    hold.close()
    loop.ui.animating = 1
    loop(20)
    assert hold.opened == []  # its close still sliding
    loop.ui.animating = 0
    loop(20)
    assert hold.opened == [b'playing_page'] and st('np_origin', C.c_void_p).value == loop.page.p
    loop(20)
    assert hold.opened == [b'playing_page'] and len(fw.calls('dialog_quit')) == 1


def test_a_quit_that_quick_settings_refuses_is_no_hold_to_wait_for(fw, stock_bytes, st):
    loop = Loop(fw, stock_bytes)
    Config(fw)
    loop.ui.window('statusbar_dialog', 'dialog')
    fw.mock('dialog_quit', lambda *_: 0x10)  # RET_BAD_PARAMS: already quit, or not open yet
    assert fw.fn('compact_now_playing', C.c_int)() == 0 and not st('qs_hold', C.c_uint).value


def test_a_held_return_over_shut_down_cancels_it_and_opens_nothing(fw, stock_bytes):
    loop = Loop(fw, stock_bytes)
    Config(fw)
    fw.var('g_poweroff_state', C.c_ubyte).value = 1
    prompt = loop.ui.window('confirminfo_dialog', 'dialog')
    opened = []
    fw.mock('navigator_switch_to_with_context', lambda name, *_: opened.append(C.string_at(name)) and 0)
    fw.mock('navigator_back_to_home', lambda *_: opened.append(b'home') and 0)
    assert fw.fn('compact_now_playing', C.c_int)() == 0
    assert [c[1][:2] for c in fw.calls('dialog_quit')] == [(prompt.p, 4)] and opened == []


def test_a_hold_whose_quick_settings_stayed_up_is_forgotten(fw, stock_bytes, st):
    loop = Loop(fw, stock_bytes)
    hold = QuickHold(fw, loop)
    loop(O['QS_HOLD_MS'] - 1)
    assert st('qs_hold', C.c_uint).value  # still waited for
    loop(1)
    hold.close()
    loop(1)
    assert hold.opened == [] and not st('qs_hold', C.c_uint).value


def test_the_first_lit_pass_repaints_the_whole_screen_once(fw, stock_bytes, st):
    loop = Loop(fw, stock_bytes, lit=False)
    loop()
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    st('last_input', C.c_uint).value = loop.clock.now
    loop.ui.invalidated.clear()
    assert loop(10) == [] and loop.dark_quiet() == 0 and st('dark').value == 0
    assert loop.ui.invalidated.count(loop.ui.wm.p) == 1
    loop(10)
    assert loop.ui.invalidated.count(loop.ui.wm.p) == 1


def test_a_centre_that_woke_the_screen_restarts_its_wake_window(fw, stock_bytes, st):
    loop = Loop(fw, stock_bytes, lit=False)
    loop()
    st('dark').value |= 2  # a passing dark Centre press
    st('woke_at', C.c_uint).value = 5
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    loop(300)  # turning the screen on took this long
    assert st('woke_at', C.c_uint).value == loop.clock.now


def test_a_dark_pass_woken_by_another_key_leaves_the_wake_window(fw, stock_bytes, st):
    loop = Loop(fw, stock_bytes, lit=False)
    loop()
    st('woke_at', C.c_uint).value = 5
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    loop(300)
    assert st('woke_at', C.c_uint).value == 5


def test_a_lit_idle_pass_sleeps_once_input_has_been_still(fw, stock_bytes, st):
    loop = Loop(fw, stock_bytes)
    st('last_input', C.c_uint).value = loop.clock.now
    assert loop(O['IDLE_MS'] - 1) == []
    assert loop(1) == [O['IDLE_SLEEP_MS']]


@pytest.mark.parametrize('busy', ['animating', 'marquee'])
def test_a_lit_pass_stays_awake_while_something_moves(fw, stock_bytes, st, busy):
    loop = Loop(fw, stock_bytes)
    if busy == 'animating':
        loop.ui.animating = 1
    else:
        loop.ui.window('playing_page')
        st('np_marquee', C.c_uint).value, st('np_off').value, st('np_over').value = 9, 10, 60  # the album scrolling
    assert loop(O['IDLE_MS']) == []


def test_the_big_art_stays_up_off_the_art_page(fw, stock_bytes, st):
    loop = Loop(fw, stock_bytes)
    slide = loop.page.add(W(loop.ui, 'slide_view', 'np_slide', value=1))
    st('np_slide', C.c_void_p).value = slide.p
    loop()
    assert C.c_byte.from_address(loop.idle).value == O['BC_IDLE_FULL']


def test_a_resume_at_the_standby_alarm_powers_off_from_the_next_pass(fw, stock_bytes, st):
    loop = Loop(fw, stock_bytes, lit=False)
    rtc = Rtc(fw)
    rtc.files['/proc/mounts'] = b''
    standby(fw, rtc, 2, LIMITS[2] * 3600)
    shown = []
    fw.mock('navigator_to', lambda name, *_: shown.append(C.string_at(name)) and 0)
    loop()
    assert shown == [b'poweroff_page']


def test_every_pass_feeds_the_watchdog(fw, stock_bytes, power):
    loop = Loop(fw, stock_bytes)
    power('wdt').value = 7
    loop(), loop(10)
    assert [c[1][:2] for c in fw.calls('fw_ioctl')] == [(7, WDT_FEED)] * 2


class Input:
    """ringnav_input, the window manager's input hook, with stock's dispatch watched."""
    def __init__(self, fw, stock_bytes, ui=None):
        for at in (O['KEY_LOCKOUT'], O['BOOT_KEY_GUARD'], O['RETURN_RELEASE_LATCH']):
            stock_bytes(at, 1)
        self.fw, self.clock = fw, Clock(fw, 500000)
        self.ui = ui or Ui(fw)
        if not self.ui.top:
            self.ui.window('about_page')
        self.stock = []
        fw.mock('stock_input_trampoline', lambda wm, e, *_: self.stock.append(
            (C.c_int.from_address(e + EVENT_TYPE).value, C.c_int.from_address(e + EVENT_KEY).value) if e else None) and 0)
        self.send = fw.fn('ringnav_input', C.c_int, C.c_void_p, C.c_void_p)
        self.frame = fw.var('wheel_frame_at', C.c_uint)

    def __call__(self, kind, key, after=0, x=0, y=0):
        self.clock.now += after
        e = key_event(key, kind)
        if kind not in (DOWN, UP, LONG):
            struct.pack_into('<ii', e, O['EVENT_X'], x, y)
        return self.send(self.ui.wm.p, e)


@pytest.mark.parametrize('first, second', [(KEY_CENTER, KEY_RETURN), (KEY_RETURN, KEY_CENTER)])
@pytest.mark.parametrize('reverse', [False, True])
def test_centre_return_cancels_the_hold_and_toggles_quick_settings_after_both_releases(fw, stock_bytes, first, second, reverse):
    keys = Input(fw, stock_bytes)
    Config(fw, CENTRERETURN=14)
    keys.ui.window('playing_page')
    up = (second, first) if reverse else (first, second)
    timer = fw.fn('ringnav_hold_timer', C.c_uint, C.c_void_p, C.c_void_p, C.c_uint, C.c_int)
    start = fw.var('fw_ctx_g_pressdown_y', C.c_int)
    start.value = 210
    pulls, releases = [], []
    fw.mock('on_wm_tsmove_fun', lambda *_: pulls.append(start.value))
    rim = fw.fn('rim_centre', C.c_int, C.c_uint)

    def stock(wm, e, *_):
        kind, key = (C.c_int.from_address(e + at).value for at in (EVENT_TYPE, EVENT_KEY))
        keys.stock.append((kind, key))
        if kind == UP:
            releases.append(rim(key))
        return 0

    fw.mock('stock_input_trampoline', stock)
    keys(DOWN, first)
    hold = timer(None, None, 1000, first)
    assert hold in keys.ui.timers
    keys(DOWN, second, 90)
    assert hold not in keys.ui.timers
    for _ in range(5):
        keys(DOWN, first, 210), keys(DOWN, second, 10)
    keys(LONG, first), keys(LONG, second)
    keys(UP, up[0], 10)
    assert pulls == []
    keys(UP, up[1], 40)
    assert keys.stock == [(DOWN, first), (UP, first)] and releases == [1]
    assert pulls == [0] and start.value == 210
    quick = keys.ui.window('statusbar_dialog', 'dialog')
    keys(DOWN, second, 900), keys(DOWN, first, 60), keys(UP, first, 100), keys(UP, second)
    assert [c[1][0] for c in fw.calls('dialog_quit')] == [quick.p] and pulls == [0]
    keys(DOWN, first, 900), keys(UP, first, 100)
    assert releases == [1, 1, 0] and keys.stock[-2:] == [(DOWN, first), (UP, first)]


@pytest.mark.parametrize('value, page', [(15, b'systemset/sysset_page'), (16, b'playset/playset_page'),
                                         (17, b'playset/equalizer_page'), (22, b'dialog/sortselect_dialog'),
                                         (7, b'localmusic/playlist_page'), (13, b'systemset/sleepshutdown_page')])
def test_centre_return_opens_the_selected_page(fw, stock_bytes, value, page):
    keys = Input(fw, stock_bytes)
    Config(fw, CENTRERETURN=value)
    opened = []
    for fn in ('navigator_to', 'navigator_to_with_context'):
        fw.mock(fn, lambda path, *_: opened.append(C.string_at(path)))
    keys(DOWN, KEY_RETURN), keys(DOWN, KEY_CENTER, 140), keys(UP, KEY_RETURN, 10), keys(UP, KEY_CENTER, 50)
    assert opened == [page] and not fw.calls('on_wm_tsmove_fun')


def sound_gesture(fw, stock_bytes, target, **settings):
    keys = Input(fw, stock_bytes)
    ui = keys.ui
    top: W = ui.wm.add(ui.window('playing_page'))
    config = Config(fw, CENTRERETURN=target, **settings)
    fw.mock('label_create', lambda w, x, y, width, h, *_: ui.by[w].add(W(ui, 'label', x=x, y=y, w=width, h=h)).p)

    def press():
        keys(DOWN, KEY_CENTER, 350), keys(DOWN, KEY_RETURN, 40), keys(UP, KEY_CENTER, 20), keys(UP, KEY_RETURN)
        assert ui.top is top and not fw.calls('navigator_back') and not fw.calls('navigator_to_with_context')
        return top.children[-1].utf8.decode()

    return ui, config, press


def test_centre_return_cycles_crossfeed_in_place_replacing_one_nonmodal_notice(fw, stock_bytes):
    ui, _, press = sound_gesture(fw, stock_bytes, 18)
    assert [press() for _ in range(4)] == ['Crossfeed: Low', 'Crossfeed: Medium', 'Crossfeed: High', 'Crossfeed: Off']
    assert len(ui.top.children) == 1 and len(ui.due('dialogs__notice_end')) == 1
    label = ui.top.children[0]
    assert any(args[:2] == (label.p, 0) for _, args in fw.calls('widget_set_sensitive'))
    ui.fire('dialogs__notice_end')
    assert fw.calls('widget_destroy')[-1][1][0] == label.p
    assert press() == 'Crossfeed: Low'
    ui.emit(label, O['EVT_DESTROY'])  # a late destroy for the previous notice
    assert ui.due('dialogs__notice_end')
    ui.emit(ui.top.children[-1], O['EVT_DESTROY'])  # the page closes before its timer
    assert not ui.due('dialogs__notice_end')


def test_centre_return_explains_when_the_other_headphone_effect_pauses_or_resumes(fw, stock_bytes):
    ui, config, press = sound_gesture(fw, stock_bytes, 19, CROSSFEED=2)
    assert press() == 'Realistic Surround: On\nCrossfeed: Paused'
    assert press() == 'Realistic Surround: Off\nCrossfeed: Medium'
    assert press() == 'Realistic Surround: On\nCrossfeed: Paused'
    config.values[b'CENTRERETURN'] = b'18'
    assert press() == 'Crossfeed: Medium\nRealistic Surround: Paused'
    assert press() == 'Crossfeed: High'
    assert press() == 'Crossfeed: Off\nRealistic Surround: On'
    assert press() == 'Crossfeed: Low\nRealistic Surround: Paused'
    assert len(ui.top.children) == 1
    fw.mock('write_int_config', lambda *_: -1)
    assert press() == 'Could not save setting'
    fw.mock('write_int_config', lambda *_: 0)
    assert press() == 'Crossfeed: Medium'


def test_centre_return_explains_how_to_hear_smart_at_the_default_width(fw, stock_bytes):
    _, _, press = sound_gesture(fw, stock_bytes, 20)
    assert press() == 'Smart Width: On\nSet Stereo Width above 100%'
    assert press() == 'Smart Width: Off'


def test_centre_return_width_and_dynamics_keep_the_percentage_and_each_other(fw, stock_bytes):
    from test_crossfade import Shared
    ui, config, press = sound_gesture(fw, stock_bytes, 20, STEREOWIDTH=16)
    shared = Shared(fw)
    assert press() == 'Smart Width: On'
    width = 256 | (17 << 3)
    assert shared['/tmp/q2crossfeed'] == width
    config.values[b'CENTRERETURN'] = b'21'
    for level, name in [(1, 'Low'), (2, 'High'), (0, 'Off'), (1, 'Low')]:
        assert press() == 'Dynamics: ' + name
        assert shared['/tmp/q2crossfeed'] == width | (level << 9)
    config.values[b'CENTRERETURN'] = b'20'
    assert press() == 'Smart Width: Off'
    fw.mock('write_int_config', lambda *_: -1)
    assert press() == 'Could not save setting'
    assert shared['/tmp/q2crossfeed'] == (17 << 3) | 512
    assert len(ui.top.children) == 1


@pytest.mark.parametrize('case', ['single', 'successive', 'late', 'off', 'wake', 'dark', 'locked', 'game',
                                  'prompt', 'keyboard', 'touch', 'animating', 'changed', 'other edge', 'ghost'])
def test_centre_return_leaves_unrelated_presses_and_protected_screens_alone(fw, stock_bytes, st, case):
    keys = Input(fw, stock_bytes)
    Config(fw, CENTRERETURN=11 if case == 'off' else 14)
    if case == 'prompt':
        keys.ui.window('confirminfo_dialog', 'dialog')
    if case == 'keyboard':
        keys.ui.window('keyboard', 'keyboard')
    if case == 'game':
        fw.var('addon__gm', C.c_int).value = 78
    if case == 'locked':
        fw.var('g_lockscreen_pageflag', C.c_ubyte).value = 1
    if case == 'dark':
        fw.var('g_backlight_status', C.c_ubyte).value = 0
    if case == 'wake':
        st('woke_at', C.c_uint).value = keys.clock.now
    if case == 'ghost':
        st('return_up', C.c_uint).value = keys.clock.now
    if case == 'animating':
        keys.ui.animating = 1
    if case == 'touch':
        fw.mock('window_manager_get_pointer_pressed', lambda *_: 1)
    keys(DOWN, KEY_CENTER)
    if case == 'other edge':
        keys(DOWN, KEY_PLAY, 20)
    if case == 'successive':
        keys(UP, KEY_CENTER, 40)
    if case != 'single':
        keys(DOWN, KEY_RETURN, 600 if case == 'late' else 50)
        keys(UP, KEY_RETURN, 30)
    if case == 'changed':
        keys.ui.window('another_page')
    if case != 'successive':
        keys(UP, KEY_CENTER, 50)
    assert not fw.calls('on_wm_tsmove_fun')
    if case == 'off':
        assert keys.stock == [(DOWN, KEY_CENTER), (DOWN, KEY_RETURN), (UP, KEY_RETURN), (UP, KEY_CENTER)]


@pytest.mark.parametrize('age, passes', [(0, True), (O['WHEEL_FRESH_MS'] - 1, True), (O['WHEEL_FRESH_MS'], False), (-5, True)])
def test_a_wheel_tick_needs_a_finger_on_the_ring(fw, stock_bytes, st, age, passes):
    keys = Input(fw, stock_bytes)
    keys.frame.value = keys.clock.now - age  # -5: a frame stamped after the clock was read
    keys(DOWN, KEY_NEXT), keys(UP, KEY_NEXT, 20)
    assert keys.stock == ([(DOWN, KEY_NEXT), (UP, KEY_NEXT)] if passes else [])
    assert (st('last_input', C.c_uint).value == keys.clock.now) == passes  # a dropped tick doesn't time the idle
    assert (st('tick_at', C.c_uint).value == keys.clock.now - 20) == passes  # nor a dark turn's pace


def test_a_dropped_ticks_release_goes_with_it_even_once_a_finger_is_back(fw, stock_bytes):
    keys = Input(fw, stock_bytes)
    keys.frame.value = keys.clock.now - 5000
    keys(DOWN, KEY_PREV)
    keys.frame.value = keys.clock.now
    keys(UP, KEY_PREV, 10)
    keys(DOWN, KEY_PREV, 10)
    assert keys.stock == [(DOWN, KEY_PREV)]


def test_returns_stop_mutes_the_ticks(fw, stock_bytes):
    keys = Input(fw, stock_bytes)
    keys.frame.value = keys.clock.now
    fw.var('wheel_mute', C.c_int).value = 1
    keys(DOWN, KEY_NEXT), keys(UP, KEY_NEXT)
    assert keys.stock == []


def test_other_keys_pass_without_a_frame(fw, stock_bytes):
    keys = Input(fw, stock_bytes)
    keys(DOWN, KEY_PLAY), keys(UP, KEY_PLAY, 10)
    assert keys.stock == [(DOWN, KEY_PLAY), (UP, KEY_PLAY)]


@pytest.mark.parametrize('kind', [O['EVT_POINTER_FIRST'], O['EVT_POINTER_DOWN'], O['EVT_POINTER_ABORT']])
def test_a_finger_is_noted_for_stale_heal(fw, stock_bytes, st, kind):
    keys = Input(fw, stock_bytes)
    keys(kind, 0, 7, x=120, y=210)
    assert (st('touch_at', C.c_uint).value, st('touch_type').value, st('touch_x').value, st('touch_y').value) == \
        (keys.clock.now, kind, 120, 210)
    assert keys.stock == [(kind, 120)]


# A finger's lift shows the selection it hid (untouch, a loop pass on); a tap's click keeps it hidden.
@pytest.mark.parametrize('lit, tap, relit', [(1, 0, 1), (0, 0, 0), (1, 1, 0)])
def test_a_touch_shows_the_selection_again_as_it_lifts(fw, stock_bytes, st, lit, tap, relit):
    ui, sv = list_ui(fw)
    keys = Input(fw, stock_bytes, ui)
    st('touch_mode').value = not lit
    keys(O['EVT_POINTER_FIRST'], 0)
    st('touch_mode').value = 1  # ringnav_touch's hide_outline
    keys(O['EVT_POINTER_MOVE_BEFORE'] - 1, 0, 10)
    assert not ui.due('untouch')
    if tap:  # stock raises the click inside its handling of the lift
        click = C.create_string_buffer(0x40)
        struct.pack_into('<i', click, EVENT_TYPE, EVT_CLICK)
        fw.mock('stock_input_trampoline', lambda *_: fw.fn('ringnav_dispatch', C.c_int, C.c_void_p, C.c_void_p)(
            sv.children[1].p, click) and 0)
    keys(O['EVT_POINTER_UP_BEFORE'] - 1, 0, 10)
    for t in ui.due('untouch'):
        ui.fire(timer=t)
    assert st('touch_mode').value == (not relit)


def test_a_card_game_takes_its_keys_but_not_the_musics(fw, stock_bytes):
    keys = Input(fw, stock_bytes)
    fw.var('addon__gm', C.c_int).value = 78
    keys(DOWN, KEY_CENTER), keys(DOWN, KEY_PLAY, 10)
    assert keys.stock == [(DOWN, KEY_PLAY)]


def usb_prompt(fw, stock_bytes):
    """USB mode's scan prompt, its cable out: a BUTTONS dialog, its two buttons its rows."""
    ui = Ui(fw)
    top = ui.window('confirminfo_dialog', 'dialog')
    for name in ('btn_yes', 'btn_no'):
        top.add(W(ui, 'button', name, w=150, click=True))
    keys = Input(fw, stock_bytes, ui)
    fw.var('g_usblink_status', C.c_ubyte).value = 2
    keys.frame.value = keys.clock.now
    return ui, top, keys


def test_the_usb_scan_prompt_takes_the_wheel(fw, stock_bytes):
    ui, top, keys = usb_prompt(fw, stock_bytes)
    select(fw, top, 0)
    keys(DOWN, KEY_NEXT), keys(UP, KEY_NEXT, 10)
    assert keys.stock == [] and top.ints[SEL] == 1  # the release moved it, through ringnav
    assert len(fw.calls('reset_poweroptions_timer')) == 2 and not fw.calls('stock_keyup_trampoline')


def test_the_usb_scan_prompt_takes_centre(fw, stock_bytes):
    ui, top, keys = usb_prompt(fw, stock_bytes)
    select(fw, top, 1)
    keys(DOWN, KEY_CENTER), keys(UP, KEY_CENTER, 10)
    assert keys.stock == [] and ui.due('navigation__confirm_center')
    keys.clock.now += O['DOUBLE_CLICK_MS']
    ui.fire('navigation__confirm_center')
    assert ui.clicks == [(b'btn_no', EVT_CLICK)]


def test_with_the_cable_in_the_prompt_keeps_stocks_keys(fw, stock_bytes):
    ui, top, keys = usb_prompt(fw, stock_bytes)
    fw.var('g_usbdet_value', C.c_ubyte).value = 1
    keys(DOWN, KEY_NEXT), keys(UP, KEY_NEXT, 10)
    assert keys.stock == [(DOWN, KEY_NEXT), (UP, KEY_NEXT)]


class Np:
    """Now Playing on top, sliding, the wheel's ticks still queued as list ticks."""
    def __init__(self, fw, stock_bytes, volume, limit):
        self.ui = Ui(fw)
        self.ui.window('playing_page')
        self.ui.animating = 1
        self.keys = Input(fw, stock_bytes, self.ui)
        fw.var('g_volume', C.c_ubyte).value, fw.var('g_maxvolume', C.c_ubyte).value = volume, limit


@pytest.mark.parametrize('volume, limit, key, want', [(30, 100, KEY_NEXT, 31), (30, 100, KEY_PREV, 29), (0, 100, KEY_PREV, 0),
                                                      (80, 80, KEY_NEXT, 80), (100, 120, KEY_NEXT, 100)])
def test_ticks_queued_into_a_sliding_now_playing_are_volume(fw, stock_bytes, st, volume, limit, key, want):
    np = Np(fw, stock_bytes, volume, limit)
    np.keys.frame.value = np.keys.clock.now
    st('held').value = 3
    np.keys(UP, key)
    assert fw.var('g_volume', C.c_ubyte).value == want and np.keys.stock == [] and st('held').value == 0
    assert [c[1][:2] for c in fw.calls('device_set_volume')] == ([] if want == volume else [(want, 1)])
    assert len(fw.calls('write_int_config')) == (want != volume)


@pytest.mark.parametrize('front, y, want', [('confirminfo_dialog', 5, O['QS_PULL_Y']), ('confirminfo_dialog', 200, 200),
                                            ('home_page', 5, 5)])
def test_a_touch_on_a_prompt_starts_below_the_pull_downs_band(fw, stock_bytes, front, y, want):
    """Quick Settings over Shut Down?, then Return, left the prompt up with dead buttons (#303)."""
    ui = Ui(fw)
    ui.window(front)
    keys = Input(fw, stock_bytes, ui)
    start = C.c_int.from_address(C.addressof(fw.var('fw_ctx_g_pressdown_y', C.c_char)))
    fw.mock('stock_input_trampoline', lambda wm, e, *_: setattr(start, 'value', C.c_int.from_address(e + O['EVENT_Y']).value) or 7)
    assert keys(O['EVT_POINTER_FIRST'], 0, y=y) == 7 and start.value == want


def lock_screen(fw, stock_bytes, *fronts, power=0, unlocks=None):
    """The lit lock screen (stock's saverscreen_page), with windows over it; unlocks Return Unlocks' saved value
    (Q2POD LOCKRETURN, None: never set, On)."""
    Config(fw, **({} if unlocks is None else {'LOCKRETURN': unlocks}))
    ui = Ui(fw)
    ui.window('saverscreen_page')
    over = [ui.window(name, 'dialog') for name in fronts]
    keys = Input(fw, stock_bytes, ui)
    fw.var('g_lockscreen_pageflag', C.c_ubyte).value = 1
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    fw.var('g_poweroff_state', C.c_ubyte).value = power
    return ui, over, keys


@pytest.mark.parametrize('unlocks, stock', [(None, 3), (1, 3), (0, 0)])
def test_return_on_the_lit_lock_screen_is_return_unlocks(fw, stock_bytes, unlocks, stock):
    """Return Unlocks On (the default): stock's lock window takes Return as Back and closes. Off: Return does
    nothing there, and only a slide unlocks."""
    _, _, keys = lock_screen(fw, stock_bytes, unlocks=unlocks)
    keys(DOWN, KEY_RETURN), keys(LONG, KEY_RETURN, 10), keys(UP, KEY_RETURN, 10)
    assert keys.stock == [(DOWN, KEY_RETURN), (LONG, KEY_RETURN), (UP, KEY_RETURN)][:stock]


@pytest.mark.parametrize('power', [1, 0])
def test_return_over_a_prompt_on_the_lock_screen_is_the_prompts(fw, stock_bytes, power):
    """Shut Down? (power 1) or the card's scan prompt (power 0) over the lock window keeps Return, Return Unlocks
    off or not."""
    _, _, keys = lock_screen(fw, stock_bytes, 'confirminfo_dialog', power=power, unlocks=0)
    keys(DOWN, KEY_RETURN), keys(UP, KEY_RETURN, 10)
    assert keys.stock == [(DOWN, KEY_RETURN), (UP, KEY_RETURN)]


def test_return_over_the_lock_screen_s_volume_is_dropped_with_return_unlocks_off(fw, stock_bytes):
    """The panel is in front before it is the key target: its Return could still reach the lock window."""
    _, _, keys = lock_screen(fw, stock_bytes, 'volume_dialog', unlocks=0)
    keys(DOWN, KEY_RETURN), keys(UP, KEY_RETURN, 10)
    assert keys.stock == []


def test_return_over_the_volume_away_from_the_lock_screen_is_stock_s(fw, stock_bytes):
    """With no lock window up the wheel's volume panel takes Return as stock has it, Return Unlocks off or not."""
    _, _, keys = lock_screen(fw, stock_bytes, 'volume_dialog', unlocks=0)
    fw.var('g_lockscreen_pageflag', C.c_ubyte).value = 0
    keys(DOWN, KEY_RETURN), keys(UP, KEY_RETURN, 10)
    assert keys.stock == [(DOWN, KEY_RETURN), (UP, KEY_RETURN)]


@pytest.mark.parametrize('power, want', [(1, 1), (0, 0)])
def test_shut_down_over_the_lock_screen_takes_the_wheel_and_centre(fw, stock_bytes, power, want):
    """usable() said no on the lock flag before it looked for the held power key's prompt."""
    lock_screen(fw, stock_bytes, 'confirminfo_dialog', power=power)
    assert fw.fn('usable', C.c_int)() == want


@pytest.mark.parametrize('lock, closes', [(1, True), (0, False)])
def test_a_touch_on_the_lock_screen_puts_the_volume_away_and_goes_on(fw, stock_bytes, lock, closes):
    """The wheel's volume panel sits over the slider; the same touch may then slide."""
    _, (vol,), keys = lock_screen(fw, stock_bytes, 'volume_dialog')
    fw.var('g_lockscreen_pageflag', C.c_ubyte).value = lock
    closed = []
    fw.mock('window_close', lambda w, *_: closed.append(w) or 0)
    keys(O['EVT_POINTER_FIRST'], 0, x=40, y=290)
    assert closed == ([vol.p] if closes else []) and keys.stock == [(O['EVT_POINTER_FIRST'], 40)]


def glance_lock(fw, stock_bytes, *fronts):
    """The lit lock screen in At a Glance's layout (lock_glance.c glance_init on stock's window), windows over it."""
    ui, over, keys = lock_screen(fw, stock_bytes)
    lock = ui.top
    img = lock.add(W(ui, 'image', 'img_screensaver', h=320))
    fw.mock('widget_factory_create_widget', lambda f, kind, parent, x, y, w, *_: ui.by[parent].add(W(ui, 'view', x=x, y=y, w=w)).p)
    fw.mock('hscroll_label_create', lambda parent, *_: ui.by[parent].add(W(ui, 'hscroll_label')).p)
    fw.fn('glance_init', None, C.c_void_p, C.c_void_p, C.c_int, C.c_void_p)(lock.p, img.p, 0, None)
    over = [ui.window(name, 'dialog') for name in fronts]
    return ui, lock, over, keys


KNOB_AT = {'x': 319 - 258, 'y': 60}  # the panel's place of the knob's middle on the screen (60, 258)


def test_at_a_glance_takes_the_lock_screen_s_touches(fw, stock_bytes):
    """Its slider moves with the finger itself: stock's swipe-to-unlock and pull-down never see the touch."""
    _, _, _, keys = glance_lock(fw, stock_bytes)
    keys(O['EVT_POINTER_FIRST'], 0, **KNOB_AT), keys(0x101, 0, 10, x=61, y=200), keys(0x103, 0, 10, x=61, y=200)
    assert keys.stock == []


def test_at_a_glance_the_touch_that_puts_the_volume_away_goes_on_to_slide(fw, stock_bytes):
    ui, lock, (vol,), keys = glance_lock(fw, stock_bytes, 'volume_dialog')
    closed = []
    fw.mock('window_close', lambda w, *_: closed.append(w) or 0)
    fw.mock('time_now_ms', lambda *_: 0)
    keys(O['EVT_POINTER_FIRST'], 0, **KNOB_AT)
    ui.top = lock  # closed
    keys(0x101, 0, 10, x=61, y=300), keys(0x103, 0, 10, x=61, y=300)
    assert closed == [vol.p] and keys.stock == []
    unlock = C.cast(fw.lib.lock_glance__unlock, C.c_void_p).value
    assert [ms for fn, _, ms in ui.timers.values() if fn == unlock] == [16]  # slid past 62.5%: unlocking


def test_at_a_glance_s_shut_down_keeps_its_own_touches(fw, stock_bytes):
    """A prompt over the lock screen (Shut Down?) is stock's to touch."""
    _, _, _, keys = glance_lock(fw, stock_bytes, 'confirminfo_dialog')
    keys(O['EVT_POINTER_FIRST'], 0, **KNOB_AT)
    assert keys.stock == [(O['EVT_POINTER_FIRST'], KNOB_AT['x'])]  # the key's place is the event's x


def test_at_a_glance_s_touches_need_the_lock_screen_up(fw, stock_bytes):
    _, _, _, keys = glance_lock(fw, stock_bytes)
    fw.var('g_lockscreen_pageflag', C.c_ubyte).value = 0
    keys(O['EVT_POINTER_FIRST'], 0, **KNOB_AT)
    assert keys.stock == [(O['EVT_POINTER_FIRST'], KNOB_AT['x'])]


@pytest.mark.parametrize('lit', [0, 1])
def test_a_tick_before_the_volume_dialog_takes_keys_steps_it_and_opens_no_other(fw, keys, lit):
    """The dialog is in front from navigator_to on, the window manager's key target only from its open event (#303)."""
    ui = Ui(fw)
    ui.window('home_page')
    vol = ui.window('volume_dialog')
    slider = vol.add(W(ui, 'slider', 'slider_vol', value=31))
    fw.var('g_volume', C.c_ubyte).value, fw.var('g_maxvolume', C.c_ubyte).value = 31, 100
    fw.var('g_backlight_status', C.c_ubyte).value = lit
    target = C.c_void_p.from_address(ui.wm.p + O['W_KEY_TARGET'])
    assert keys(KEY_PREV) == STOP and keys(KEY_PREV, 20) == STOP and keys(KEY_NEXT, 20) == STOP  # one dark pass's ticks
    assert fw.var('g_volume', C.c_ubyte).value == 30 == slider.ints[b'value']
    assert [c[1][:2] for c in fw.calls('device_set_volume')] == [(30, 1), (29, 1), (30, 1)]
    target.value = vol.p  # opened: the ticks are the dialog's own
    assert keys(KEY_PREV, 20) != STOP and fw.var('g_volume', C.c_ubyte).value == 30


def test_a_locked_wheels_tick_before_the_volume_dialog_takes_keys_stays_stocks(fw, keys):
    ui = Ui(fw)
    ui.window('volume_dialog')
    fw.var('g_volume', C.c_ubyte).value = 31
    fw.mock('stock_keyup_trampoline', lambda *_: STOP)  # stock's dark lock filter stops it
    assert keys(KEY_NEXT) == STOP and fw.var('g_volume', C.c_ubyte).value == 31 and not fw.calls('device_set_volume')


def test_a_settled_now_playing_gets_its_ticks(fw, stock_bytes):
    np = Np(fw, stock_bytes, 30, 100)
    np.ui.animating = 0
    np.keys.frame.value = np.keys.clock.now
    np.keys(UP, KEY_NEXT)
    assert np.keys.stock == [(UP, KEY_NEXT)] and fw.var('g_volume', C.c_ubyte).value == 30


def test_no_event_still_times_the_idle(fw, stock_bytes, st):
    keys = Input(fw, stock_bytes)
    fw.fn('ringnav_input', C.c_int, C.c_void_p, C.c_void_p)(keys.ui.wm.p, None)
    assert st('last_input', C.c_uint).value == keys.clock.now and len(fw.calls('stock_input_trampoline')) == 1


def test_a_failed_songtable_check_ends_the_pass_unwritten(fw, st):
    lib = Library(fw)
    lib.song(b'/mnt/mmc/a.flac')
    lib.rate(b'/mnt/mmc/a.flac', 3)
    real = lib.exec_db
    fw.mock('sqlite3_exec', lambda db, sql, *a: 1 if b'sqlite_master' in C.string_at(sql) else real(db, sql, *a))
    assert lib.run() and lib.copy() is None and fw.calls('sqlite3_close')


# More of the key release: Home's main list, the media keys, the restart toast, a carousel page.
@pytest.mark.parametrize('loaded', (1, 0))
def test_return_on_homes_list_selects_now_playing_then_opens_it(fw, keys, mcl, loaded):
    """With nothing loaded Home has no Now Playing row: the first row is Library's, and Return there opens nothing."""
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_void_p).value = Deques(fw).new([1]) if loaded else 0
    ui = Ui(fw)
    sv = list_page(ui, 'home_page', rows=6)
    select(fw, sv, 3)
    assert keys(KEY_RETURN) == STOP and sv.ints[SEL] == 0 and not fw.calls('navigator_switch_to_with_context')
    assert keys(KEY_RETURN, 300) == STOP and sv.ints[SEL] == 0
    assert [C.string_at(c[1][0]) for c in fw.calls('navigator_switch_to_with_context')] == [b'playing_page'] * loaded


def test_homes_list_bumps_and_wraps_as_a_ring_list(fw, keys):
    """docs/ipod.md#home: as every list does."""
    ui = Ui(fw)
    sv = list_page(ui, 'home_page', rows=6)
    select(fw, sv, 5)
    keys(KEY_NEXT)
    assert sv.ints[SEL] == 5
    keys(KEY_NEXT, O['EDGE_PAUSE_MS'])
    assert sv.ints[SEL] == 0


def test_homes_list_wraps_past_a_hidden_shortcut_row(fw, keys):
    """Shortcut: None leaves Home's row hidden, last: the ring counts the shown rows."""
    ui = Ui(fw)
    sv = list_page(ui, 'home_page', rows=6)
    select(fw, sv, 5)
    sv.add(W(ui, 'list_item', 'row_none', y=240, h=40, text='Shortcut', click=True)).visible = 0
    keys(KEY_NEXT)
    assert sv.ints[SEL] == 5
    keys(KEY_NEXT, O['EDGE_PAUSE_MS'])
    assert sv.ints[SEL] == 0


@pytest.mark.parametrize('age, skipped', [(0, 1), (3000, 1), (3001, 0)])
def test_a_second_next_on_the_restart_toast_skips(fw, keys, age, skipped):
    ui = Ui(fw)
    ui.window('msginfo_dialog', 'dialog')
    fw.var('playback__restart_at', C.c_uint).value = keys.clock.now - age  # the first Next asked
    fw.var('playback__restart_key', C.c_int).value = 1
    assert (keys(KEY_FWD_BTN) == STOP) == bool(skipped) and len(fw.calls('next_quick_click')) == skipped
    assert not fw.calls('prev_quick_click')


@pytest.mark.parametrize('asked, skipped', [(0, 1), (1, 0)])  # the button that asked: Previous, or Next
def test_a_second_previous_on_the_restart_toast_goes_back(fw, keys, asked, skipped):
    """docs/internals.md: a second press of the same key goes ahead."""
    ui = Ui(fw)
    ui.window('msginfo_dialog', 'dialog')
    fw.var('playback__restart_at', C.c_uint).value = keys.clock.now - 1000
    fw.var('playback__restart_key', C.c_int).value = asked
    assert (keys(KEY_BACK_BTN) == STOP) == bool(skipped) and len(fw.calls('prev_quick_click')) == skipped
    assert not fw.calls('next_quick_click')


# The pages with keys of their own: each page's tests call its function; here its presses come from the buttons.
def test_crossfade_s_page_gets_the_wheel_and_centre_from_the_buttons(fw, keys, stock_gapless):
    from test_crossfade import opened
    page, timers = opened(fw, 0, {'XFADE': 1, 'XFADESEC': 5}), []
    fw.mock('timer_add', lambda fn, *_: timers.append(fn) or 5)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    seconds, on = page.label(), page.switch()
    assert keys(KEY_NEXT) == STOP and page.label() != seconds
    assert keys(KEY_PREV, 200) == STOP and page.label() == seconds
    assert keys(KEY_CENTER, 200) == STOP
    C.CFUNCTYPE(C.c_int, C.c_void_p)(timers[-1])(None)  # no second press: the screen stays on
    assert page.switch() != on


def test_the_eq_page_gets_the_wheel_from_the_buttons(fw, keys):
    from test_peq_page import page
    p = page(fw).open()
    fw.mock('window_manager_get_top_window', lambda *_: p.page)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    focus = p.e3.focus
    assert keys(KEY_NEXT) == STOP and p.e3.focus == focus + 1
    assert keys(KEY_PREV) == STOP and p.e3.focus == focus


def test_the_wheel_sets_a_page_s_brightness_though_the_pull_down_s_is_the_volume(fw, keys):
    """docs/internals.md: Quick Settings' switch (QSVOLUME) is its own wheel's."""
    Config(fw, QSVOLUME=b'1')
    ui = Ui(fw)
    slider_window(ui)
    assert keys(KEY_NEXT) == STOP and ui.clicks == [(b'img_add', EVT_CLICK)]


def slides_page(ui):
    top = ui.window('games_page')
    menu = top.add(W(ui, 'slide_menu', 'menu', h=200))
    for i in range(3):
        menu.add(W(ui, 'button', 'slide%d' % i, w=100, h=100, click=True))
    menu.int(O['SLIDE_INDEX'], 1)
    return menu


@pytest.mark.parametrize('key, stub', [(KEY_NEXT, 'slide_menu_scroll_to_next'), (KEY_PREV, 'slide_menu_scroll_to_prev')])
def test_a_slide_menu_page_steps_its_slides(fw, keys, key, stub):
    ui = Ui(fw)
    menu = slides_page(ui)
    assert keys(key) == STOP and [c[1][0] for c in fw.calls(stub)] == [menu.p]


def test_a_seek_app_s_page_gets_its_scrub_from_the_buttons(fw, keys):
    from test_source import on_top, scrubbing
    src, np, _ = scrubbing(fw)
    on_top(fw, b'sourcenp_page')
    kind = C.create_string_buffer(b'window')
    fw.mock('widget_get_type', lambda *_: C.addressof(kind))
    fw.mock('window_manager_get_top_window', lambda *_: np.ui.page)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    assert keys(KEY_CENTER) == keys(KEY_CENTER) == STOP and np.ui.scrub
    start = np.ui.scrub_ms
    assert keys(KEY_NEXT) == STOP and np.ui.scrub_ms == start + 5000


def test_an_overdue_click_that_locks_the_screen_drops_the_next_centre(fw, keys):
    ui, sv = list_ui(fw, 1)
    keys(KEY_CENTER)
    def lock(target, event, *_):
        ui.dispatch(target, event)
        fw.var('g_lockscreen_pageflag', C.c_ubyte).value = 1  # the row's own action locked it
        return 0
    fw.mock('stock_dispatch_trampoline', lock)
    assert keys(KEY_CENTER, O['DOUBLE_CLICK_MS'] + 50) == 0
    assert ui.clicks == [(b'row1', EVT_CLICK)] and not ui.due('navigation__confirm_center')


def test_a_lone_centre_on_now_playing_turns_the_screen_off(fw, keys, st):
    ui = Ui(fw)
    top = ui.window('playing_page')
    st('np_win', C.c_void_p).value = top.p
    assert keys(KEY_CENTER) == STOP and not fw.calls('on_wm_keyup_fun')  # a second press may come: a scrub
    assert [ui.timers[t][2] for t in ui.due('now_playing__np_single')] == [O['DOUBLE_CLICK_MS']]
    ui.fire('now_playing__np_single')
    assert [C.c_int.from_address(c[1][1] + EVENT_KEY).value for c in fw.calls('on_wm_keyup_fun')] == [KEY_CENTER]


def test_a_wheel_tick_after_an_overdue_centre_drops_its_click(fw, keys):
    ui, sv = list_ui(fw, 1)
    keys(KEY_CENTER)
    keys(KEY_NEXT, O['DOUBLE_CLICK_MS'] + 50)
    assert ui.clicks == [] and sv.ints[SEL] == 2


# A skip whose cover stock is still reading: its update shows the placeholder, and outside Classic the last cover stays
# (np_update) until the new one, for NP_HOLD_MS at most.
COVER, DISC, OLD = 0x5200, b'play_defaultcover', b'file:///tmp/coverpic.jpg'


class Skip:
    def __init__(self, fw, np_front, st, classic=0, stream=0):
        self.image, self.now = C.create_string_buffer(OLD, 64), 5000
        self.kind = fw.var('g_playcover_type', C.c_ubyte)
        self.kind.value = 0
        st('np_cover', C.c_void_p).value = COVER
        from test_nav_painters import CLASSIC_SET, MODERN, theme
        st('settings_read').value = 0
        theme(fw, CLASSIC_SET if classic else MODERN)
        fw.mock('mclGetPlayType', lambda *_: stream or 0xf001)
        fw.mock('time_now_ms', lambda *_: self.now)
        fw.mock('widget_get_prop_str', lambda w, prop, d, *_: C.addressof(self.image) if w == COVER else d)
        fw.mock('image_base_set_image', lambda w, name, *_: setattr(self.image, 'value', C.string_at(name)) or 0)
        np_front.update = np_front.UPDATE(self.update)
        C.memmove(NP_UPDATE, b'\x48\xb8' + struct.pack('<Q', C.cast(np_front.update, C.c_void_p).value) + b'\xff\xe0', 12)
        self.fw, self.poll = fw, fw.fn('np_art_poll', None)

    def update(self, win, force):
        if not self.kind.value:
            self.image.value = DISC  # stock's, with no cover yet
        return 0

    def after(self, ms):
        self.now += ms
        self.poll()
        return self.image.value


@pytest.mark.parametrize('kind', [1, 0xf001, 0xff15])  # a folder's, the library's, a playlist's
def test_a_skip_keeps_the_last_cover_until_the_new_one(fw, np_front, st, kind):
    queue_of(fw, (b'/a', b'One'))
    skip = Skip(fw, np_front, st, stream=kind)
    tick(fw)
    assert skip.image.value == OLD and skip.after(400) == OLD
    fw.var('fw_ctx_g_lastcover_url', C.c_char * 1024).value = b'/a'  # the song's own cover is in
    skip.kind.value = 1
    skip.after(100)
    assert st('np_hold').value == 0 and skip.after(5000) == OLD  # the new cover: np_art_load's, never the disc again


def test_another_tracks_cover_does_not_end_the_wait(fw, np_front, st, mcl):
    """A cover for the song before (g_lastcover_url names it) isn't this song's: the wait runs to NP_HOLD_MS, then the placeholder."""
    queue_of(fw, (b'/a', b'One'), (b'/b', b'Two'))
    mcl.pos = 1
    skip = Skip(fw, np_front, st)
    tick(fw)
    assert skip.image.value == OLD
    fw.var('fw_ctx_g_lastcover_url', C.c_char * 1024).value = b'/a'
    skip.kind.value = 1
    assert skip.after(500) == OLD and st('np_hold').value
    assert skip.after(600) == DISC and not st('np_hold').value


def test_a_poll_in_the_skips_own_millisecond_keeps_the_last_cover(fw, np_front, st):
    skip = Skip(fw, np_front, st)
    tick(fw)
    assert skip.after(0) == OLD and skip.after(1001) == DISC


def test_a_cover_the_player_is_done_without_shows_the_placeholder_at_once(fw, np_front, st):
    """DLNA's, whose thread ends with the type still 0 when the cover's download failed: nothing more comes."""
    skip, done = Skip(fw, np_front, st, stream=2), fw.var('g_playcover_finishflag', C.c_ubyte)
    done.value = 1
    tick(fw)
    assert skip.image.value == DISC and not st('np_hold').value
    skip.image.value, done.value = OLD, 0
    tick(fw, 1)
    assert skip.image.value == DISC and not st('np_hold').value  # the next skip, still being read


def test_a_dlna_songs_cover_stays(fw, np_front, st):
    """Stock's cover thread blanks g_lastcover_url for a cover by URL, so nothing says it's this song's: no wait to end on it."""
    queue_of(fw, (b'http://nas/one.flac', b'One'))
    skip = Skip(fw, np_front, st, stream=2)
    tick(fw)
    assert skip.image.value == DISC and not st('np_hold').value  # as stock, at once
    fw.var('fw_ctx_g_lastcover_url', C.c_char * 1024).value = b''
    skip.kind.value = 2
    skip.image.value = b'file:///tmp/externpic.jpg'
    tick(fw, 1)
    assert skip.after(1500) == b'file:///tmp/externpic.jpg'


def test_a_dlna_song_ends_a_local_songs_wait(fw, np_front, st):
    queue_of(fw, (b'http://nas/one.flac', b'One'))
    skip = Skip(fw, np_front, st)
    tick(fw)
    assert st('np_hold').value
    fw.mock('mclGetPlayType', lambda *_: 2)
    skip.kind.value = 2
    skip.image.value = b'file:///tmp/externpic.jpg'
    tick(fw, 1)
    assert skip.after(1500) == b'file:///tmp/externpic.jpg'


def test_a_cover_that_never_comes_ends_on_the_placeholder(fw, np_front, st):
    skip = Skip(fw, np_front, st)
    tick(fw)
    assert skip.after(900) == OLD
    tick(fw, 1)  # another update meanwhile doesn't start the wait again
    assert skip.image.value == OLD and skip.after(200) == DISC
    tick(fw, 1)
    assert skip.image.value == DISC


@pytest.mark.parametrize('classic, stream', [(1, 0), (0, 2), (0, 3), (0, 0xf1), (0, 0xf2)])
def test_classic_and_streams_show_stock_s_placeholder_at_once(fw, np_front, st, classic, stream):
    skip = Skip(fw, np_front, st, classic, stream)
    tick(fw)
    assert skip.image.value == DISC and not st('np_hold').value


def test_the_last_cover_is_read_and_kept_by_its_image_property(fw, np_front, st):
    """AWTK answers a property by its name: the cover's image, before stock's update and after it."""
    queue_of(fw, (b'/a', b'One'))
    skip = Skip(fw, np_front, st)
    fw.mock('widget_get_prop_str',
            lambda w, prop, d, *_: C.addressof(skip.image) if w == COVER and C.string_at(prop) == b'image' else d)
    tick(fw)
    assert skip.image.value == OLD and st('np_hold').value and skip.after(1001) == DISC


def test_a_skip_as_the_clock_reads_zero_still_ends_its_wait(fw, np_front, st):
    skip = Skip(fw, np_front, st)
    skip.now = 0  # time_now_ms's 32 bits come round
    tick(fw)
    assert skip.image.value == OLD and skip.after(500) == OLD and skip.after(600) == DISC


class NoCover(Skip):
    """Stock's update for a song the player found no cover in (g_playcover_type 3, np_art's none): its placeholder."""
    def update(self, win, force):
        self.image.value = DISC
        return 0


def test_a_song_the_player_found_no_cover_in_shows_the_placeholder_at_once(fw, np_front, st):
    skip = NoCover(fw, np_front, st)
    skip.kind.value = 3
    tick(fw)
    assert skip.image.value == DISC and not st('np_hold').value


def test_a_key_line_gives_its_table_the_rating_and_a_bad_one_is_passed_over(fw, st):
    """A rating another Q2 couldn't name (ratings.c rc_key): its table, hearts and 8 hex digits. A table past 2, a 5
    for a song (My Fav goes by its path), hex that isn't 8 digits or a key of 0 is passed over."""
    artist_id = fw.fn('artist_id', C.c_uint, C.c_char_p)
    song, album, artist = 0x12345670, 0xabcdef00, artist_id(b'Someone')
    theirs = RC_HEADER + key_line(3, 0, song) + key_line(4, 1, album) + key_line(5, 2, artist) + (
        b'key\t2\t3\t11111110\nkey\t5\t0\t22222220\nkey\t2\t0\t3333333\nkey\t2\t0\t4444444g\nkey\t2\t0\t00000000\n')
    lib = Library(fw, {RC_FILE: theirs})
    assert lib.run()
    assert (lib.kept(0, song), lib.kept(1, album), lib.kept(2, artist)) == (3, 4, 5)
    assert lib.words(0) == {song | 3}  # none of the bad lines kept


def many_favs(fw, kept):
    """This Q2 with n favourites on the card, and a copy marked to win that keeps the first `kept` of them."""
    favs = [b'/mnt/mmc/F/%02d.flac' % i for i in range(12)]
    theirs = RC_HEADER + b''.join(b'song\t5\t' + f + b'\t\n' for f in favs[:kept]) + rc_end(OLDER)
    lib = Library(fw, {RC_FILE: theirs, RC_MINE: fnv_mine(OLDER, whole=True)})
    for f in favs:
        lib.song(f, table=lib.myfav)
        lib.song(f)
        lib.file(f)
    return lib


@pytest.mark.parametrize('kept, removed', [(5, 0), (6, 6), (12, 0)])
def test_a_copy_keeping_under_half_of_a_long_my_fav_only_adds(fw, st, kept, removed):
    """The brake (RC_BRAKE): a copy that would take most of 10 or more favourites away (a Q2 whose library was lost)
    only adds; one keeping half or more wins as before."""
    lib = many_favs(fw, kept)
    assert lib.run(200) and len(lib.deletes) == removed and len(lib.myfav) == 12 - removed


def test_a_rating_given_while_a_copy_that_wins_is_read_stays_and_the_copy_only_adds(fw, st):
    """A heart or rating given during the pass (ratings_copy_due): nothing is taken out after it, and this Q2's copy,
    the change in it, replaces the card's."""
    lib = two_q2s(fw, THEIRS + rc_end(OLDER))
    for _ in range(20):  # until the pass has begun
        lib.clock.now += 1000
        lib.poll()
        if lib.rc().db:
            break
    assert lib.rc().db
    lib.rate(M + b'gone.flac', 4)
    assert lib.run(100) and not lib.deletes
    want = list(ADDED)
    want[0] = dict(ADDED[0], gone=4)
    assert hearts(lib) == tuple(want)
    assert lib.copy().endswith(rc_end(THEIRS + rc_end(OLDER))) and b'song\t4\t' + M + b'gone.flac\t\n' in lib.copy()
