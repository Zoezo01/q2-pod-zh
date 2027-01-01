"""patch/system.c: the Standby limit and its alarm, the boot logo and the card's logo, the card's mount and unmount,
and the watchdog and state record a takeover app leaves when it ends."""

import ctypes as C
import random
import struct

import pytest

import host
from conftest import O, Config, Files

from test_nav_loop import Clock, Loop, WDT_START, WDT_STOP, hand_over, jpeg, stock_bytes, toasts  # noqa: F401 (fixture)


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


@pytest.mark.parametrize('owner, run', [(1000, b'thttpd -C /etc/thttpd.conf -u app'), (0, b'thttpd -C /etc/thttpd.conf')])
def test_the_transfer_page_s_server_has_root_s_rights_only_on_a_card_that_needs_them(fw, owner, run):
    """The card apps' user owns the files on a card mounted for it, so the server and its uploads run as that user."""
    log: list[tuple[int, bytes, int] | bytes] = []
    def stat(_, path, info, *__):
        if C.string_at(path) == b'/mnt/mmc':
            C.c_uint.from_address(info + 28).value = owner
            return 0
        C.c_uint.from_address(info + 20).value = 0o100644
        return -(C.string_at(path) != b'/mnt/data/tidal.conf')
    fw.mock('fw___xstat', stat)
    fw.mock('cf_syscall', lambda nr, path, mode, *_: log.append((nr, C.string_at(path), mode)) or 0)
    fw.mock('toolsSystemd', lambda cmd, *_: log.append(C.string_at(cmd)))
    fw.fn('ringnav_transfer_open', None, C.c_char_p)(b'thttpd -C /etc/thttpd.conf')
    assert log == ([(4015, b'/mnt/data/tidal.conf', 0o600)] if owner else []) + [run]


def test_the_transfer_page_s_close_ends_its_server_then_its_uploads(fw):
    """In that order: a server still up would start another upload for the browser's next file."""
    log = []
    fw.mock('fw_system', lambda cmd, *_: log.append(C.string_at(cmd)) or 256 * len(log))
    assert fw.fn('ringnav_transfer_close', C.c_int, C.c_char_p)(b'killall -9 thttpd') == 256  # stock's own result
    assert log == [b'killall -9 thttpd', b'for p in $(pidof head); do case $(readlink /proc/$p/fd/1) in '
                   b'/mnt/mmc/.q2upload/out.*) kill "$p";; esac; done']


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


def test_a_resume_at_the_standby_alarm_powers_off_from_the_next_pass(fw, stock_bytes, st):
    loop = Loop(fw, stock_bytes, lit=False)
    rtc = Rtc(fw)
    rtc.files['/proc/mounts'] = b''
    standby(fw, rtc, 2, LIMITS[2] * 3600)
    shown = []
    fw.mock('navigator_to', lambda name, *_: shown.append(C.string_at(name)) and 0)
    loop()
    assert shown == [b'poweroff_page']
