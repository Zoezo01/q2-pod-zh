"""patch/navigation.c's UI loop and key path: the hand-over to a takeover app, the loop's pacing and pass, the input
gates, Key Tone, the widgets, and the key release's list navigation (ringnav)."""

import ctypes as C
import re
import struct

import pytest

import host
from conftest import NAVIGATION_SOURCE, O, Config, Deques, Files, Game, claim, key_event, libc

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


def jpeg(w, h, marker=0xc0, bits=8, parts=3, before=b'', tag=b''):
    """A JPEG's header as far as the frame: SOI, JFIF, any segments before, the frame, an empty scan."""
    app0 = b'\xff\xe0' + struct.pack('>H', 16) + b'JFIF\0\1\1\0\0\1\0\1\0\0'
    com = b'\xff\xfe' + struct.pack('>H', 2 + len(tag)) + tag if tag else b''
    frame = b'\xff' + bytes([marker]) + struct.pack('>HBHHB', 8 + 3 * parts, bits, h, w, parts)
    frame += b''.join(bytes([i + 1, 0x11, 0]) for i in range(parts))
    return b'\xff\xd8' + app0 + com + before + frame + b'\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00' + b'\xff\xd9'


# A takeover app's hand-over (docs/boot.md#apps-that-take-over-the-device); test_addon.py has its flag.
def hand_over(fw):
    fw.fn('ringnav_hand_over', None)()


@pytest.mark.parametrize('held, enabled', [(1, [1]), (0, [])])
def test_the_hand_over_gives_charging_back(fw, st, held, enabled):
    Files(fw, {})
    st('charge_held').value = held
    hand_over(fw)
    assert [c[1][0] for c in fw.calls('switch_charge_enable')] == enabled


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
    assert keys.press(KEY_NEXT, 100) == STOP and keys(KEY_NEXT) == STOP and keys(KEY_CENTER, 100) == STOP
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


@pytest.mark.parametrize('key, button', [(KEY_FWD_BTN, b'btn_artist'), (KEY_BACK_BTN, b'btn_track')])
def test_search_leaves_the_track_keys_to_the_music_in_the_dark(fw, keys, key, button):
    ui, _, pages = library_search(fw, True, 3)
    lit = fw.var('g_backlight_status', C.c_ubyte)
    lit.value = 0
    keys(key)
    assert not ui.clicks and len(fw.calls('stock_keyup_trampoline')) == 1
    lit.value = 1
    pages.ints[b'active'] = 0 if key == KEY_FWD_BTN else 1
    assert keys(key, 100) == STOP and ui.clicks == [(button, EVT_CLICK)] and len(fw.calls('stock_keyup_trampoline')) == 1


@pytest.mark.parametrize('tab', [1, 2, 3])
def test_centre_on_an_empty_result_opens_the_field_from_any_tab(fw, keys, tab):
    ui, _, pages = library_search(fw, True, 0)
    pages.ints[b'active'] = tab
    assert keys(KEY_CENTER) == STOP and ui.clicks == [(b'list_item_search', EVT_CLICK)]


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


@pytest.mark.parametrize('rows', [0, 1, 3])
@pytest.mark.parametrize('tab, key', [(None, KEY_PREV), (0, KEY_NEXT), (1, KEY_NEXT), (3, KEY_PREV)])
def test_key_tone_clicks_once_when_the_wheel_leaves_a_search_list(fw, keys, rows, tab, key):
    ui, sv, pages = library_search(fw, tab is not None, rows)
    pages.ints[b'active'] = tab or 0
    tone = fw.var('g_keytone_flag', C.c_ubyte)
    tone.value = 1
    seen = []
    fw.mock('stock_keydown_trampoline', lambda *_: seen.append(tone.value) and 0)
    if rows:
        select(fw, sv, rows - 1 if key == KEY_NEXT else 0)
        keys.press(key)  # the bump at the end: no click
        keys(key)
    keys.press(key, O['EDGE_PAUSE_MS'])
    keys(key)
    assert seen.count(1) + len(fw.calls('buzzeer_switch')) == 1  # one click, from stock's press or the wheel's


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


def test_centre_right_after_a_tap_types_that_key_and_a_tapped_suggestion_leaves_the_wheel_on_the_keypad(fw, keys):
    """docs/manual/guide.html, Search: tap any key and the wheel continues from there."""
    ui, kb, panel = typing(fw)
    focus = fw.var('kb_focus', C.c_void_p)
    fw.mock('widget_index_of', lambda w, *_: ui.by[w].parent.children.index(ui.by[w]))
    tap = fw.fn('ringnav_dispatch', C.c_int, C.c_void_p, C.c_void_p)
    tap(kb.find(b'jkl').p, key_event(0, EVT_CLICK))
    assert keys(KEY_CENTER) == STOP and ui.clicks == [(b'jkl', EVT_CLICK)] * 2
    strip = kb.add(W(ui, 'candidates', 'candidates', w=100))
    syllable = strip.add(W(ui, 'button', 'ni', text='ni', w=40))
    panel.children[0].name = b'chinese'
    ui.emit(panel, EVT_VALUE_CHANGED)
    before = focus.value
    tap(syllable.p, key_event(0, EVT_CLICK))
    assert focus.value == before


@pytest.mark.parametrize('inactive', ['none', 'hidden', 'empty', 'strip'])
def test_turning_forward_passes_the_live_pinyin_suggestions_and_starts_over(fw, keys, inactive):
    ui, kb, panel = typing(fw)
    focus = fw.var('kb_focus', C.c_void_p)
    strip = kb.add(W(ui, 'candidates', 'candidates', w=100))
    live = [strip.add(W(ui, 'button', name, text=text, w=40)) for name, text in (('ni', 'ni'), ('choice', '你'))]
    if inactive == 'hidden':
        strip.add(W(ui, 'button', 'unused', text='old')).visible = 0
    elif inactive == 'empty':
        strip.add(W(ui, 'button', 'unused', text=''))
    elif inactive == 'strip':
        strip.visible = 0
        live = []
    panel.children[0].name = b'chinese'
    ui.emit(panel, EVT_VALUE_CHANGED)
    round_ = [key.p for line in panel.children[0].children for key in line.children] + [w.p for w in live]
    assert focus.value == round_[0]
    for key in round_[1:] + round_[:1]:
        assert keys(KEY_NEXT, 100) == STOP and focus.value == key


def test_wheel_typing_leaves_a_key_under_the_finger_to_the_tap(fw, keys):
    ui, kb, panel = typing(fw)
    focus = fw.var('kb_focus', C.c_void_p)
    fw.mock('window_manager_get_pointer_pressed', lambda *_: 1)
    keys(KEY_NEXT)
    keys(KEY_CENTER)
    assert focus.value == kb.find(b'.').p and not ui.clicks
    fw.mock('window_manager_get_pointer_pressed', lambda *_: 0)
    assert keys(KEY_NEXT) == STOP and focus.value == kb.find(b'abc').p


@pytest.mark.parametrize('step, target', [(KEY_PREV, b'.'), (KEY_NEXT, b'def')])
def test_wheel_typing_keeps_arrow_presses_out_of_the_edit_after_the_first_letter(fw, keys, step, target):
    ui, kb, _ = typing(fw)
    assert keys(KEY_NEXT) == STOP and keys(KEY_CENTER) == STOP and ui.clicks == [(b'abc', EVT_CLICK)]
    focus = fw.var('kb_focus', C.c_void_p)
    # Stock's edit treats a wheel press as Left or Right. Only the release moves the highlight.
    assert keys.press(step) == STOP and focus.value == kb.find(b'abc').p
    assert keys(step) == STOP and focus.value == kb.find(target).p
    assert keys.press(KEY_CENTER) == 0 and keys(KEY_CENTER) == STOP and ui.clicks[-1] == (target, EVT_CLICK)
    assert len(fw.calls('stock_keydown_trampoline')) == 2
    fw.mock('stock_keydown_trampoline', lambda *_: 5)
    assert keys.press(step) == 5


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
    assert keys.press(KEY_NEXT) == 0
    assert keys(KEY_NEXT) == 0 and keys(KEY_CENTER) == STOP and not ui.clicks
    assert keys(KEY_RETURN) == STOP and fw.calls('input_method_request')


def test_wheel_typing_only_while_frontmost_and_lit(fw, keys):
    ui, kb, panel = typing(fw)
    ui.window('volume_dialog', 'dialog')
    assert keys.press(KEY_PREV) == 0
    assert keys(KEY_CENTER) == 0 and not ui.clicks
    ui.top = kb
    lit = fw.var('g_backlight_status', C.c_ubyte)
    lit.value = 0
    assert keys.press(KEY_NEXT) == 0
    keys(KEY_NEXT)
    keys(KEY_PLAY)
    assert len(fw.calls('stock_keyup_trampoline')) == 3
    lit.value = 1
    assert keys(KEY_CENTER) == STOP and ui.clicks == [(b'.', EVT_CLICK)]
    ui.emit(kb, O['EVT_DESTROY'])
    assert not fw.var('kb_focus', C.c_void_p).value
    assert keys.press(KEY_NEXT) == keys(KEY_NEXT) == 0  # even if a new window reuses the old address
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


def slider_window(ui, name='backlight_page'):
    top = ui.window(name)
    top.add(W(ui, 'button', 'img_dec', click=True))
    top.add(W(ui, 'button', 'img_add', click=True))
    return top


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
def test_a_lost_release_does_not_leave_the_shortcut_holding_the_next_press(fw, stock_bytes, first, second):
    keys = Input(fw, stock_bytes)
    Config(fw, CENTRERETURN=14)
    keys.ui.window('playing_page')
    keys(DOWN, first)
    keys(DOWN, second, 90)
    keys(UP, first, 30)
    assert keys.stock == [(DOWN, first), (UP, first)]
    keys(DOWN, first, 301)
    keys(UP, first, 50)
    assert keys.stock == [(DOWN, first), (UP, first)] * 2
    assert not fw.calls('on_wm_tsmove_fun')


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


@pytest.mark.parametrize('target', [16, 22])
@pytest.mark.parametrize('first, second', [(KEY_RETURN, KEY_CENTER), (KEY_CENTER, KEY_RETURN)])
@pytest.mark.parametrize('reverse', [False, True])
def test_holding_the_shortcut_does_not_swallow_the_next_return_hold(fw, stock_bytes, target, first, second, reverse):
    keys = Input(fw, stock_bytes)
    Config(fw, CENTRERETURN=target)
    keys(DOWN, first), keys(DOWN, second, 70)
    for _ in range(4):
        keys(DOWN, first, 190), keys(DOWN, second, 10)
    a, b = (second, first) if reverse else (first, second)
    keys(UP, a, 10), keys(UP, b, 20)
    assert fw.calls('navigator_to')
    keys.stock.clear()
    keys(DOWN, KEY_RETURN, 50)
    for _ in range(4):
        keys(DOWN, KEY_RETURN, 200)
    keys(UP, KEY_RETURN, 30)
    assert keys.stock == [(DOWN, KEY_RETURN)] * 5 + [(UP, KEY_RETURN)]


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
    assert press() == 'DSE: On\nCrossfeed: Paused'
    assert press() == 'DSE: Off\nCrossfeed: Medium'
    assert press() == 'DSE: On\nCrossfeed: Paused'
    config.values[b'CENTRERETURN'] = b'18'
    assert press() == 'Crossfeed: Medium\nDSE: Paused'
    assert press() == 'Crossfeed: High'
    assert press() == 'Crossfeed: Off\nDSE: On'
    assert press() == 'Crossfeed: Low\nDSE: Paused'
    assert len(ui.top.children) == 1
    fw.mock('write_int_config', lambda *_: -1)
    assert press() == 'Could not save setting'
    fw.mock('write_int_config', lambda *_: 0)
    assert press() == 'Crossfeed: Medium'


def test_centre_return_names_dse_alone_while_crossfeed_is_off(fw, stock_bytes):
    _, _, press = sound_gesture(fw, stock_bytes, 19)
    assert [press(), press()] == ['DSE: On', 'DSE: Off']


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
    for level, name in [(3, 'Auto'), (1, 'Low'), (2, 'High'), (0, 'Off'), (3, 'Auto')]:
        assert press() == 'Dynamics: ' + name
        assert shared['/tmp/q2crossfeed'] == width | (level << 9)
    config.values[b'CENTRERETURN'] = b'20'
    assert press() == 'Smart Width: Off'
    fw.mock('write_int_config', lambda *_: -1)
    assert press() == 'Could not save setting'
    assert shared['/tmp/q2crossfeed'] == (17 << 3) | (3 << 9)
    assert len(ui.top.children) == 1


@pytest.mark.parametrize('case', ['single', 'successive', 'late', 'off', 'wake', 'dark', 'locked', 'game',
                                  'prompt', 'keyboard', 'touch', 'animating', 'changed', 'other edge', 'ghost',
                                  'still dark', 'power held', 'boot key', 'boot guard', 'eaten key'])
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
    if case == 'still dark':  # lit, before the UI loop has seen it
        st('dark').value = 1
    if case == 'power held':
        fw.var('g_power_longkey', C.c_ubyte).value = 1
    if case == 'boot key':
        fw.var('g_ingore_bootkey_flag', C.c_ubyte).value = 1
    if case == 'boot guard':
        C.memset(O['BOOT_KEY_GUARD'], 1, 1)
    if case == 'eaten key':  # a card game ended with Centre held: the key is still the game's
        fw.var('addon__gm', Game).eat = 2  # GAME_CENTER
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
    if case in ('off', 'still dark', 'power held', 'boot key', 'boot guard'):
        assert keys.stock == [(DOWN, KEY_CENTER), (DOWN, KEY_RETURN), (UP, KEY_RETURN), (UP, KEY_CENTER)]
    if case == 'eaten key':
        assert keys.stock == [(DOWN, KEY_RETURN), (UP, KEY_RETURN)]


@pytest.mark.parametrize('woke_ago, presses, seen', [
    (0, [(DOWN, KEY_RETURN, 0), (UP, KEY_RETURN, 700), (DOWN, KEY_RETURN, 100), (DOWN, KEY_CENTER, 50), (UP, KEY_RETURN, 20), (UP, KEY_CENTER, 20)],
     [(DOWN, KEY_RETURN), (UP, KEY_RETURN)]),
    (0, [(DOWN, KEY_RETURN, 0), (DOWN, KEY_CENTER, 600), (UP, KEY_RETURN, 10), (UP, KEY_CENTER, 10)],
     [(DOWN, KEY_RETURN), (DOWN, KEY_CENTER), (UP, KEY_RETURN), (UP, KEY_CENTER)]),
    (300, [(DOWN, KEY_CENTER, 0), (DOWN, KEY_RETURN, 250), (UP, KEY_RETURN, 30), (UP, KEY_CENTER, 50)],
     [(DOWN, KEY_RETURN), (UP, KEY_RETURN)]),
    (0, [(DOWN, KEY_CENTER, 0), (DOWN, KEY_PLAY, 20), (UP, KEY_PLAY, 30), (DOWN, KEY_RETURN, 50), (UP, KEY_RETURN, 30), (UP, KEY_CENTER, 50)],
     [(DOWN, KEY_CENTER), (DOWN, KEY_PLAY), (UP, KEY_PLAY), (DOWN, KEY_RETURN), (UP, KEY_RETURN), (UP, KEY_CENTER)]),
], ids=['Centre on a ghost Return', 'Centre late', 'Centre woke the screen', 'Centre was a rim press'])
def test_centre_return_needs_two_real_presses_close_together(fw, stock_bytes, st, woke_ago, presses, seen):
    keys = Input(fw, stock_bytes)
    Config(fw, CENTRERETURN=14)
    if woke_ago:
        st('woke_at', C.c_uint).value = keys.clock.now - woke_ago
    for kind, key, after in presses:
        keys(kind, key, after)
    assert keys.stock == seen and not fw.calls('on_wm_tsmove_fun')


def test_centre_return_works_again_135_ms_after_a_held_return_is_let_go(fw, stock_bytes):
    keys = Input(fw, stock_bytes)
    Config(fw, CENTRERETURN=15)
    opened = []
    for fn in ('navigator_to', 'navigator_to_with_context'):
        fw.mock(fn, lambda path, *_: opened.append(C.string_at(path)))
    keys(DOWN, KEY_RETURN), keys(UP, KEY_RETURN, 700)
    keys(DOWN, KEY_CENTER, 90), keys(DOWN, KEY_RETURN, 46)  # 135 ms after the release's stamp, which is its time | 1
    keys(UP, KEY_RETURN, 10), keys(UP, KEY_CENTER, 50)
    assert opened == [b'systemset/sysset_page'] and not fw.calls('on_wm_tsmove_fun')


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


def test_a_touch_landing_before_the_selection_is_back_shows_it_as_it_lifts(fw, stock_bytes, st):
    ui, _ = list_ui(fw)
    keys = Input(fw, stock_bytes, ui)
    hide = fw.fn('navigation__hide_outline', None)  # ringnav_touch's
    keys(O['EVT_POINTER_FIRST'], 0), hide(), keys(O['EVT_POINTER_UP_BEFORE'] - 1, 0, 10)
    assert ui.due('untouch') and st('touch_mode').value == 1
    keys(O['EVT_POINTER_FIRST'], 0, 5), hide()
    assert not ui.due('untouch')
    keys(O['EVT_POINTER_UP_BEFORE'] - 1, 0, 10)
    for t in ui.due('untouch'):
        ui.fire(timer=t)
    assert st('touch_mode').value == 0


def warning(fw, stock_bytes):
    """Input on a screen lit at 42; seconds(n) is stock's countdown at n and the UI pass after it,
    panel() the levels set."""
    keys = Input(fw, stock_bytes)
    fw.var('g_lightness', C.c_ubyte).value = 42
    left, poll = fw.var('fw_ctx_g_backlight_time', C.c_int), fw.fn('dim_poll', None)

    def seconds(n):
        left.value = n
        poll()

    return keys, seconds, lambda: [a[0] for _, a in fw.calls('toolSetBackLight')]


def test_a_touch_on_a_screen_just_gone_dark_goes_to_stock(fw, stock_bytes):
    keys, seconds, panel = warning(fw, stock_bytes)
    seconds(2)
    fw.var('g_backlight_status', C.c_ubyte).value = 0  # stock's timeout, before the next UI pass
    keys(O['EVT_POINTER_FIRST'], 0), keys(O['EVT_POINTER_UP_BEFORE'] - 1, 0, 10)
    assert keys.stock == [(O['EVT_POINTER_FIRST'], 0), (O['EVT_POINTER_UP_BEFORE'] - 1, 0)]
    assert panel() == [1] and not fw.calls('reset_poweroptions_timer')


def test_a_finger_down_before_the_warning_lifts_without_waking_the_panel(fw, stock_bytes):
    keys, seconds, panel = warning(fw, stock_bytes)
    seconds(10)
    keys(O['EVT_POINTER_FIRST'], 0)
    seconds(3)
    keys(O['EVT_POINTER_UP_BEFORE'] - 1, 0, 10)
    assert keys.stock == [(O['EVT_POINTER_FIRST'], 0), (O['EVT_POINTER_UP_BEFORE'] - 1, 0)]
    assert panel() == [1] and not fw.calls('reset_poweroptions_timer')
    seconds(15)  # stock's countdown starting over
    assert panel() == [1, 43]


def test_a_button_pressed_while_the_waking_finger_is_down_still_acts(fw, stock_bytes):
    keys, seconds, panel = warning(fw, stock_bytes)
    seconds(2)
    keys(O['EVT_POINTER_FIRST'], 0), keys(DOWN, KEY_PLAY, 10), keys(UP, KEY_PLAY, 10)
    keys(O['EVT_POINTER_UP_BEFORE'] - 1, 0, 10)
    assert keys.stock == [(DOWN, KEY_PLAY), (UP, KEY_PLAY)] and panel() == [1, 43]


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
