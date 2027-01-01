"""airplay.c: AirPlay's part in demo. When q2-airplay's shared file is looked for and what it is told each pass,
the volume's hand-over to a speaker and back (the earphones' level, their Volume Limit, the keys each is saved
under), the song's tags for the speaker, the lyrics' place and Now Playing's ⋯ row. The player's part, the
filter's tap, is test/peq.py's."""
import ctypes as C
import re
import struct

import pytest

import host
from conftest import Files
from test_addon_page import Page as AppPage  # a card app's page on its world
from test_nav_library_pages import Config
from test_nav_loop import hand_over
from test_output_volume import bt_link
from test_navigation import A_KEY, A_MAC, B_MAC, bt_device
from test_onlinematch import More, Queue, records  # noqa: F401  Now Playing's ⋯ page, the play queue and its songs
from test_smart_wifi import WAIT, q2  # noqa: F401  Smart Wi-Fi's radio and its wait for the link

TAP, TRACK = b'/tmp/q2cast', '/tmp/q2cast.track'
PID, BIN = b'/tmp/q2-airplay', b'/mnt/mmc/.airplay/q2-airplay'
MAGIC, STALE = 0x31544351, 1430
CAST_OFF, CAST_CONNECTING, CAST_ON = range(3)
STOPPED, PLAYING, PAUSED = 1, 2, 3  # mclGetPlayStatus
CLOCK_S = 10  # CLOCK_MONOTONIC here
NOW = CLOCK_S * 10 ** 9 >> 20  # its CAST_CLOCK tick


class Cast(C.Structure):
    """peq.h's cast_tap up to its ring, as q2-airplay keeps it."""
    _fields_ = [('magic', C.c_uint), ('size', C.c_uint), ('want', C.c_uint), ('mute', C.c_int), ('state', C.c_int),
                ('pos_ms', C.c_int), ('pos_id', C.c_uint), ('pos_at', C.c_uint), ('pos_run', C.c_int), ('speaker', C.c_char * 64),
                ('seq', C.c_uint), ('id', C.c_uint), ('pts_ms', C.c_int), ('jumps', C.c_uint), ('jump_seq', C.c_uint),
                ('dsd', C.c_int), ('spk', C.c_int), ('stamp', C.c_longlong), ('beat', C.c_uint), ('status', C.c_int),
                ('volume', C.c_int), ('maxvol', C.c_int), ('track', C.c_uint), ('spk_seq', C.c_uint)]


RING = 262144 * 4  # CAST_RING frames of two 16-bit samples


class Tap:
    """The app's shared file as demo finds and maps it, to read and write, shared: the app running when demo
    starts (its pid file) unless told, and reading (want) at the clock's tick. t is the file: the app's fields
    the test's to set, demo's to read back. The earphones' volume and Volume Limit are demo's globals."""
    def __init__(self, fw, running=True):
        self.fw, self.ms, self.opens, self.there, self.way, self.status = fw, 5000, 0, True, 0, PLAYING
        self.mem = C.create_string_buffer(C.sizeof(Cast) + RING)
        self.t = Cast.from_buffer(self.mem)
        self.t.magic, self.t.size, self.t.want = MAGIC, len(self.mem), NOW
        self.files = {PID, b'/mnt/data/config.ini'} if running else {b'/mnt/data/config.ini'}
        fw.mock('fw_access', lambda path, *_: 0 if C.string_at(path) in self.files else -1)
        fw.mock('fw_open', self.open)
        fw.mock('fw_read', lambda fd, out, n, *_: C.memmove(out, self.mem, n) and n)
        fw.mock('fw_mmap', self.mmap)
        fw.mock('time_now_ms', lambda *_: self.ms)
        fw.mock('fw_clock_gettime', lambda which, ts, *_: struct.pack_into('<qq', (C.c_char * 16).from_address(ts), 0, CLOCK_S, 0))
        fw.mock('mclGetPlayStatus', lambda *_: self.status)
        fw.mock('mclGetOutputWay', lambda *_: self.way)
        self.volume, self.limit = fw.var('g_volume', C.c_ubyte), fw.var('g_maxvolume', C.c_ubyte)
        self.volume.value, self.limit.value = 60, 80
        self.save = fw.fn('ringnav_write_config', C.c_int, C.c_int, C.c_void_p, C.c_void_p)  # stock's write_int_config, hooked
        fw.mock('write_int_config', lambda v, s, k, *_: self.save(C.c_int(v).value, s, k))  # as tools/build.py routes it

    def open(self, path, flags, *_):
        self.opens += C.string_at(path) == TAP
        return 9 if self.there and (C.string_at(path), flags & 3) == (TAP, 2) else -1  # O_RDWR

    def mmap(self, at, size, prot, flags, *_):
        return C.addressof(self.mem) if (size, prot, flags) == (len(self.mem), 3, 1) else -1  # read and write, MAP_SHARED

    def app(self, **fields):
        """What the app writes; a speaker's volume (spk) with its count, as the app bumps it."""
        for name, value in fields.items():
            setattr(self.t, name, value)
        self.t.spk_seq += 'spk' in fields

    def poll(self, ms=1000):
        """A UI pass, ms on."""
        self.ms += ms
        self.fw.fn('airplay_poll', None)()

    def shown(self, **fields):
        """What the app writes, then a UI pass."""
        self.app(**fields)
        self.poll()

    def settle(self):
        """The volume left alone until its held save is written (output_volume.c's VOLUME_SAVE_MS)."""
        self.ms += 60000
        self.fw.fn('volume_save_poll', None)()

    def saved(self):
        """What reached config.ini through the hook: (value, section, key)."""
        return [(a[0], C.string_at(a[1]), C.string_at(a[2])) for _, a in self.fw.calls('stock_write_config_trampoline')]

    def set(self):
        """The level device_set_volume gave the output."""
        return [a[:2] for _, a in self.fw.calls('device_set_volume')]


def press(fw):
    """The ⋯ page's AirPlay row."""
    return fw.fn('airplay__air_open', C.c_int, C.c_void_p, C.c_void_p)(None, None)


class Air(C.Structure):
    """airplay.c's own state, as the ⋯ page's press leaves it."""
    _fields_ = [('t', C.c_void_p), ('look', C.c_uint), ('on', C.c_int), ('local', C.c_int), ('limit', C.c_int),
                ('way', C.c_int), ('picked', C.c_int), ('required', C.c_int), ('spk_seq', C.c_uint), ('song', C.c_uint),
                ('asked', C.c_int), ('checked', C.c_int)]


# The app's file.
def test_nothing_looks_for_the_file_until_airplay_is_used_and_then_once_a_second(fw):
    tap = Tap(fw, running=False)
    tap.there = False
    for _ in range(3):
        tap.poll()
    assert tap.opens == 0  # no one else pays for AirPlay
    tap.files.add(BIN)
    assert press(fw) == 0
    tap.poll(), tap.poll(500), tap.poll(500)
    assert tap.opens == 2  # the app not up yet
    tap.there = True
    tap.poll(), tap.poll(), tap.poll()
    assert tap.opens == 3 and tap.t.beat == 3  # mapped: never opened again


@pytest.mark.parametrize('other', ['magic', 'size'])
def test_a_file_of_another_layout_is_left_alone(fw, other):
    tap = Tap(fw)
    setattr(tap.t, other, getattr(tap.t, other) + 4)  # an app built for another firmware's cast_tap
    tap.app(state=CAST_ON, spk=20)
    tap.poll(), tap.poll()
    assert not fw.calls('fw_mmap') and tap.t.beat == 0 and tap.volume.value == 60
    assert len(fw.calls('fw_close')) == tap.opens  # each refused open closed: it is retried every second


def test_each_pass_tells_the_app_the_player_s_state_and_no_volume_without_a_speaker(fw):
    tap = Tap(fw)
    tap.poll()
    tap.status = PAUSED
    tap.poll()
    assert (tap.t.beat, tap.t.status, tap.t.volume, tap.t.maxvol) == (2, PAUSED, -1, 80)


def test_the_app_running_puts_the_filter_in_the_chain_with_the_eq_off_once_something_plays(fw):
    tap, chained = Tap(fw), fw.var('peq_chained', C.c_int)
    tap.poll()  # the app idle: no speaker asked for
    tap.status = STOPPED
    tap.shown(state=CAST_CONNECTING, spk=45)  # nothing plays: an attach might not stick (crossfade.c peq_chain)
    assert chained.value == 0
    assert tap.volume.value == 60 and not tap.saved()  # no speaker plays yet: the earphones' level stays
    tap.status = PLAYING
    tap.poll()
    assert chained.value == 1


def test_the_playing_song_s_tags_go_to_the_app_once_a_song(fw, mcl, records):
    tap, files = Tap(fw), Files(fw)
    Queue(fw, mcl, [records.song(b'/m/a.flac', title=b'One\nTwo', artist=b'Ar', album=b'Al'), records.song(b'/m/b.flac'),
                    records.song(b'/m/b.flac', title=b'Three')])  # a track of the same file (a CUE sheet's)
    fw.mock('player_playtime_and_length', lambda sec, total, *_: C.memmove(total, struct.pack('<i', 200), 4) and 0)
    tap.poll()
    assert TRACK not in files.files  # the app idle
    tap.app(state=CAST_CONNECTING)
    tap.poll(), tap.poll()
    assert files.files[TRACK] == b'path=/m/a.flac\ntitle=One Two\nartist=Ar\nalbum=Al\nlength=200\n'  # a line a tag
    assert tap.t.track == 1
    mcl.pos = 1
    tap.poll()
    assert files.files[TRACK] == b'path=/m/b.flac\ntitle=b.flac\nartist=\nalbum=\nlength=200\n'  # untagged: its file's name
    assert tap.t.track == 2
    mcl.pos = 2
    tap.poll()
    assert files.files[TRACK].startswith(b'path=/m/b.flac\ntitle=Three\n') and tap.t.track == 3


def test_a_track_file_that_could_not_be_written_is_tried_again_on_the_next_pass(fw, mcl, records):
    """A write that fails (its rename here) leaves the song unremembered and the app's count where it was: the next
    pass writes it, and only then does the count go up."""
    tap, files = Tap(fw), Files(fw)
    Queue(fw, mcl, [records.song(b'/m/a.flac', title=b'One\nTwo', artist=b'Ar', album=b'Al')])
    fw.mock('player_playtime_and_length', lambda sec, total, *_: C.memmove(total, struct.pack('<i', 200), 4) and 0)
    files.fail_rename = True
    tap.shown(state=CAST_CONNECTING)
    assert TRACK not in files.files and tap.t.track == 0
    files.fail_rename = False
    tap.poll()
    assert files.files[TRACK] == b'path=/m/a.flac\ntitle=One Two\nartist=Ar\nalbum=Al\nlength=200\n'
    assert tap.t.track == 1


def test_a_queue_position_past_the_end_writes_no_track_file(fw, mcl, records):
    """No song is queued at the position: nothing for the app to be told, and its count stays."""
    tap, files = Tap(fw), Files(fw)
    Queue(fw, mcl, [records.song(b'/m/a.flac')], pos=1)  # one song, so 1 is the first past it
    tap.shown(state=CAST_CONNECTING)
    assert TRACK not in files.files and tap.t.track == 0
    mcl.pos = 0
    tap.poll()
    assert files.files[TRACK].startswith(b'path=/m/a.flac\n') and tap.t.track == 1  # at the song: written


def track_max():
    """AIR_TRACK_MAX as airplay.c defines it (1024), so the tests' lengths follow it."""
    return int(re.findall(r'#define AIR_TRACK_MAX (\d+)', (host.ROOT/'patch/airplay.c').read_text())[0])


@pytest.mark.parametrize('cut', ['in a tag', 'in a key', 'after a key'])
def test_tags_past_the_track_file_s_buffer_are_cut_inside_it_with_a_newline_last(fw, mcl, records, cut):
    """The tags go through a buffer of AIR_TRACK_MAX bytes, a line a tag for as long as there is room. Wherever the
    end falls, in the artist's text, in the word "artist" or right after it, the file is never longer than the
    buffer, ends with a newline, holds nothing but the lines' own start and keeps whole the line that fits. Where
    past that line the cut is made is put's to choose. A carriage return in a tag is a space, as a line feed is."""
    tap, files, size = Tap(fw), Files(fw), track_max()
    head = b'path=/m/a.flac\ntitle='
    title = b'T' * (size - len(head) - {'in a tag': 303, 'in a key': 5, 'after a key': 8}[cut])
    Queue(fw, mcl, [records.song(b'/m/a.flac', title=title, artist=b'One\r\nTwo' + b'A' * 400, album=b'Al')])
    fw.mock('player_playtime_and_length', lambda sec, total, *_: C.memmove(total, struct.pack('<i', 200), 4) and 0)
    tap.shown(state=CAST_CONNECTING)
    lines = head + title + b'\nartist=One  Two' + b'A' * 400 + b'\nalbum=Al\nlength=200\n'
    assert lines[:size - 1].endswith({'in a tag': b'AAAA', 'in a key': b'\nart', 'after a key': b'\nartist'}[cut])  # the fixture
    out = files.files[TRACK]
    assert len(out) <= size and out.endswith(b'\n') and lines.startswith(out[:-1]) and tap.t.track == 1
    assert out.startswith(head + title + b'\n')


def test_a_negative_length_is_written_as_0(fw, mcl, records):
    """A negative length from the player is written as length=0, never a negative number."""
    tap, files = Tap(fw), Files(fw)
    Queue(fw, mcl, [records.song(b'/m/b.flac')])
    fw.mock('player_playtime_and_length', lambda sec, total, *_: C.memmove(total, struct.pack('<i', -1), 4) and 0)
    tap.shown(state=CAST_CONNECTING)
    assert files.files[TRACK] == b'path=/m/b.flac\ntitle=b.flac\nartist=\nalbum=\nlength=0\n'


# The volume: a speaker's is its own, the earphones' and their limit wait in RAM.
@pytest.mark.parametrize('end', ['stopped', 'the app gone'])
def test_a_speaker_takes_its_own_volume_and_the_earphones_level_and_limit_come_back(fw, end):
    tap = Tap(fw)
    tap.shown(state=CAST_ON, spk=20)
    assert (tap.volume.value, tap.limit.value) == (20, 100)  # the limit is the earphones'
    assert tap.saved() == [(60, b'PLAYSET', b'VOLUME')]
    assert not tap.set()  # the output keeps the earphones' level: its last half second plays through it
    tap.poll()
    assert (tap.t.volume, tap.t.maxvol) == (20, 100)
    if end == 'stopped':
        tap.app(state=CAST_OFF)
    else:
        tap.t.want = NOW - STALE  # no read for a second and a half: a crash
    tap.poll()
    assert tap.t.volume == 20  # published before the swap: the filter stays muted this pass
    assert (tap.volume.value, tap.limit.value) == (60, 80) and tap.set() == [(60, 1)]
    tap.settle()
    assert tap.saved()[1:] == [(20, b'Q2POD', b'AIRVOL'), (60, b'PLAYSET', b'VOLUME')]  # the speaker's, for its next time
    tap.poll()
    assert tap.t.volume == -1


def test_a_takeover_app_started_while_a_speaker_plays_leaves_the_next_player_its_sound(fw):
    """Rockbox opened with a speaker on: demo ends before another pass and /tmp is kept, so the file's volume stayed the
    speaker's and the filter of the player started afterwards took it as playing on one: silent until a restart."""
    tap = Tap(fw)
    tap.shown(state=CAST_ON, spk=20)
    tap.poll()
    assert tap.t.volume == 20
    hand_over(fw)
    assert tap.t.volume == -1
    assert (tap.volume.value, tap.limit.value) == (60, 80) and tap.set() == [(60, 1)]
    assert tap.saved()[1:] == [(20, b'Q2POD', b'AIRVOL'), (60, b'PLAYSET', b'VOLUME')]  # saved now: no later pass


def test_a_takeover_app_gets_a_headset_opened_to_the_earphones_limit_not_the_speakers(fw, st):
    tap = Tap(fw)
    tap.limit.value = 60
    bt_link(fw)
    fw.mock('btctl_transport_get_volume', lambda *_: 40)
    tap.shown(state=CAST_ON, spk=20)
    assert tap.limit.value == 100
    hand_over(fw)
    assert fw.calls('btctl_transport_set_volume')[-1][1][0] == 76  # 60 of 100, on Bluetooth's 127 steps


@pytest.mark.parametrize('running', [True, False], ids=['no speaker on', 'no app'])
def test_a_takeover_app_started_with_no_speaker_playing_changes_no_volume(fw, running):
    tap = Tap(fw, running=running)
    tap.poll()
    hand_over(fw)
    assert (tap.volume.value, tap.limit.value) == (60, 80) and not tap.set() and not tap.saved()
    assert tap.t.volume == (-1 if running else 0)  # 0: a file demo never opened


# Require Output (#388) is the earphones' too: a speaker plays with none connected.
def required(fw, on, jack=0):
    """The switch, and a 3.5 mm jack plugged or not, as stock keeps them; the toggles of stock's player the payload
    makes (media_set_playing's, a pause while it plays)."""
    switch = fw.var('g_block_withoutphone_flag', C.c_ubyte)
    switch.value, fw.var('g_po_status', C.c_ubyte).value, fw.var('g_bal_status', C.c_ubyte).value = on, jack, 0
    return switch, lambda: len(fw.calls('player_play_pause'))


@pytest.mark.parametrize('end', ['stopped', 'the app gone'])
def test_a_speaker_plays_with_headphones_required_and_none_connected_then_the_switch_comes_back(fw, end):
    tap = Tap(fw)
    switch, pauses = required(fw, 1)
    tap.status = PAUSED
    tap.shown(state=CAST_CONNECTING)  # a speaker picked: the app starts it once the Q2 plays
    assert switch.value == 0  # so the Play stock's check refuses with none connected goes through
    tap.status = PLAYING
    tap.shown(state=CAST_ON, spk=20)
    assert switch.value == 0
    if end == 'stopped':
        tap.app(state=CAST_OFF)
    else:
        tap.t.want = NOW - STALE
    tap.poll()
    assert switch.value == 1 and pauses() == 1  # none to play to: what plays pauses, as the switch turned on does


@pytest.mark.parametrize('on, jack, way, status', [
    (1, 1, 0, PLAYING),  # earphones on the jack: it plays on
    (1, 0, 1, PLAYING),  # Bluetooth
    (1, 0, 0, PAUSED),  # nothing playing
    (0, 0, 0, PLAYING),  # the switch off, as before
])
def test_a_speaker_stopping_pauses_only_with_the_switch_on_none_connected_and_playing(fw, on, jack, way, status):
    tap = Tap(fw)
    switch, pauses = required(fw, on, jack)
    tap.way = way
    tap.shown(state=CAST_ON, spk=20)
    tap.status = status
    tap.shown(state=CAST_OFF)
    assert switch.value == on and pauses() == 0


def test_a_speaker_stopping_plays_on_in_balanced_headphones(fw):
    tap = Tap(fw)
    switch, pauses = required(fw, 1)
    fw.var('g_bal_status', C.c_ubyte).value = 1
    tap.shown(state=CAST_ON, spk=20)
    tap.status = PLAYING
    tap.shown(state=CAST_OFF)
    assert switch.value == 1 and pauses() == 0


def test_the_switch_turned_on_while_a_speaker_plays_stays_on(fw):
    tap = Tap(fw)
    switch, _ = required(fw, 0, jack=1)
    tap.shown(state=CAST_ON, spk=20)
    switch.value = 1  # Playback's row
    tap.shown(state=CAST_OFF)
    assert switch.value == 1


@pytest.mark.parametrize('way, key', [(0, b'VOLUME'), (1, b'BT_VOLUME')])  # the earphones, Bluetooth's
def test_a_volume_saved_while_a_speaker_plays_is_the_speaker_s_never_the_earphones(fw, way, key):
    tap = Tap(fw)
    tap.way = way
    tap.shown(state=CAST_ON, spk=20)
    tap.save(25, b'PLAYSET', b'VOLUME')  # the wheel
    tap.settle()
    tap.shown(state=CAST_OFF)
    tap.settle()
    tap.save(61, b'PLAYSET', b'VOLUME')
    tap.settle()
    assert tap.saved() == [(60, b'PLAYSET', key), (25, b'Q2POD', b'AIRVOL'),  # the speaker's even on Bluetooth
                           (20, b'Q2POD', b'AIRVOL'), (60, b'PLAYSET', key), (61, b'PLAYSET', key)]


@pytest.mark.parametrize('way, key', [(0, b'VOLUME'), (1, b'BT_VOLUME')])
def test_a_speaker_s_volume_still_to_save_as_it_stops_lands_under_its_own_key(fw, way, key):
    tap = Tap(fw)
    tap.way = way
    tap.shown(state=CAST_ON, spk=20)
    for v in (21, 22, 23):  # the wheel, a tick a pass
        tap.volume.value = v
        tap.save(v, b'PLAYSET', b'VOLUME')
        tap.poll(40)
    tap.app(state=CAST_OFF)
    tap.poll(40)
    tap.settle()
    assert tap.saved() == [(60, b'PLAYSET', key), (23, b'Q2POD', b'AIRVOL'), (60, b'PLAYSET', key)]


@pytest.mark.parametrize('fails', [False, True])
def test_an_app_back_with_no_volume_of_its_own_finds_the_wheel_s_last_level_not_the_one_before(fw, fails):
    tap, config = Tap(fw), Config(fw, AIRVOL=b'40')
    fw.mock('stock_write_config_trampoline',
            lambda v, s, k, *_: -1 if fails else config.values.__setitem__(C.string_at(k), b'%d' % v))
    tap.shown(state=CAST_ON, spk=20)
    tap.volume.value = 25  # the wheel, its save still held
    tap.save(25, b'PLAYSET', b'VOLUME')
    tap.t.spk, tap.t.spk_seq = -1, tap.t.spk_seq + 1  # the app reconnected and names no level
    tap.poll(40)
    assert tap.volume.value == 25


@pytest.mark.parametrize('began, became, key', [(0, 1, 'BTV001122334455'), (1, 0, 'VOLUME')])  # the device's, the wire's
def test_an_output_changed_meanwhile_gets_its_own_saved_level_within_the_limit(fw, began, became, key):
    tap = Tap(fw)
    tap.way = began
    bt_device(fw, A_MAC)
    Config(fw, **{key: b'90'})
    tap.shown(state=CAST_ON, spk=20)
    fw.fn('ringnav_output', C.c_int, C.c_int)(became)  # Bluetooth earphones come or go: stock's mclSetOutputWay, hooked
    tap.way = became
    assert tap.volume.value == 20 and tap.saved() == [(60, b'PLAYSET', b'BT_VOLUME' if began else b'VOLUME')]  # the speaker's level is no earphones'
    tap.shown(state=CAST_OFF)
    assert tap.volume.value == 80 and tap.set()[-1] == (80, 1)  # that output's 90, held to the limit


def test_casting_keeps_a_headsets_level_above_max_volume(fw):
    tap = Tap(fw)
    bt_device(fw, A_MAC)
    Config(fw, BTV001122334455=b'90')
    fw.fn('ringnav_output', C.c_int, C.c_int)(1)
    tap.way = 1
    tap.shown(state=CAST_ON, spk=20)
    tap.shown(state=CAST_OFF)
    tap.settle()
    assert tap.volume.value == 80
    assert all(key != A_KEY for _, _, key in tap.saved())


def test_a_bluetooth_device_changed_while_a_speaker_plays_gets_its_own_level_after(fw):
    tap = Tap(fw)
    bt_device(fw, A_MAC)
    Config(fw, BTVAABBCCDDEEFF=b'30')
    fw.fn('ringnav_output', C.c_int, C.c_int)(1)  # A connects: none of its own, the wired 60
    tap.way = 1
    tap.shown(state=CAST_ON, spk=20)
    bt_device(fw, B_MAC)
    look = fw.fn('bt_device_poll', None)
    look()
    assert tap.volume.value == 20  # the speaker's, still
    tap.shown(state=CAST_OFF)
    assert tap.volume.value == 60  # A's, from RAM
    look()
    assert tap.volume.value == 30 and tap.set()[-1] == (30, 1)  # then B's own
    assert (60, b'Q2POD', A_KEY) in tap.saved()  # A's filed under A


@pytest.mark.parametrize('seq, spk, last, want', [
    (1, 20, b'40', 20), (1, 0, b'40', 0), (1, 100, b'40', 100),  # as the app says
    (0, 20, b'40', 40),  # an app that never says: the level the speaker last had from the Q2
    (0, 20, None, 35),  # and none saved
    (1, 101, b'40', 40), (1, -1, None, 35),  # no volume
])
def test_the_speaker_s_volume_is_the_app_s_word_or_the_one_it_last_had(fw, seq, spk, last, want):
    tap = Tap(fw)
    Config(fw, **({'AIRVOL': last} if last else {}))
    tap.t.spk, tap.t.spk_seq = spk, seq
    tap.shown(state=CAST_ON)
    assert tap.volume.value == want


def test_a_volume_the_app_says_anew_is_taken_while_the_speaker_plays(fw):
    tap = Tap(fw)
    tap.shown(state=CAST_ON, spk=20)
    tap.volume.value = 30  # the wheel, since
    tap.poll()
    assert tap.volume.value == 30
    tap.shown(spk=45)  # set on the speaker itself, or the app reconnected
    assert tap.volume.value == 45 and tap.limit.value == 100


def test_a_beat_one_tick_ahead_of_the_clock_read_is_still_a_live_app(fw):
    """The app's beat can land after demo read the clock: the difference wrapped and the live app read as gone."""
    tap = Tap(fw)
    tap.shown(state=CAST_ON, spk=20)
    tap.poll()
    assert tap.t.volume != -1
    tap.shown(want=NOW + 1)
    tap.poll()
    assert tap.t.volume != -1


# The lyrics.
def place(fw):
    """airplay_lyrics: whether a speaker's place stands in for the Q2's, and the place in ms."""
    ms = C.c_int(-1)
    return fw.fn('airplay_lyrics', C.c_int, C.POINTER(C.c_int))(C.byref(ms)), ms.value


def test_the_lyrics_follow_the_speaker_s_place_in_the_song(fw):
    tap = Tap(fw)
    tap.app(state=CAST_ON, spk=20, id=7, pos_id=7, pos_ms=30000, pos_at=NOW - 1000, pos_run=1)
    assert place(fw) == (0, -1)  # no speaker yet: the Q2's own place
    tap.poll()
    used, ms = place(fw)
    assert used == 1 and 31048 <= ms <= 31049  # 1000 ticks of 1.048576 ms on
    tap.app(pos_run=0)
    assert place(fw) == (1, 30000)  # paused there
    tap.app(id=8)  # the Q2 began the next song: the speaker still finishes the last
    assert place(fw) == (1, 0)


@pytest.mark.parametrize('age, ms', [
    (599999, 659295),  # the last stamp that is run on from: 629295 ms (a tick is taken as 1074/1024 ms)
    (600000, 30000),  # a stamp this old, or older, is no place to run on from: the place as the app left it
])
def test_a_place_is_run_on_from_its_stamp_only_while_the_stamp_is_under_600000_ticks_old(fw, age, ms):
    """The lyrics run the speaker's place on from the app's stamp, but not from one 600000 ticks (about ten and a half
    minutes) old or older: that is shown as the app left it."""
    tap = Tap(fw)
    at = (NOW - age) % 2 ** 32  # the clock is early here: a stamp that old wraps, as its 32 bits do
    tap.shown(state=CAST_ON, spk=20, id=7, pos_id=7, pos_ms=30000, pos_at=at, pos_run=1)
    assert place(fw) == (1, ms)


def test_the_lyrics_clock_is_the_speaker_s_while_one_plays(fw):
    tap, clock = Tap(fw), fw.fn('lyrics_now', C.c_int)

    def playtime(sec, total, *_):
        C.c_int.from_address(sec).value = 32
    fw.mock('player_playtime_and_length', playtime)
    tap.app(state=CAST_ON, spk=20, id=7, pos_id=7, pos_ms=30000, pos_run=0)
    own = range(32000, 33000 + 250)  # the Q2's own second, and at most a poll past it
    assert clock() in own  # no speaker yet
    tap.poll()
    assert clock() == 30000
    tap.app(state=CAST_OFF)
    tap.poll()
    assert clock() in own


def test_the_lyrics_follow_the_q2_again_once_the_speaker_has_stopped(fw):
    tap = Tap(fw)
    tap.shown(state=CAST_ON, spk=20, id=7, pos_id=7, pos_ms=30000, pos_at=NOW, pos_run=0)
    assert place(fw) == (1, 30000)
    tap.shown(state=CAST_OFF)  # its last place stays in the file
    assert place(fw) == (0, -1)


# Now Playing's ⋯ row.
def test_the_row_names_the_speaker_while_one_plays(fw):
    tap, more = Tap(fw), More(fw)
    tap.files.add(BIN)
    more.open()
    tap.shown(state=CAST_ON, spk=20)
    more.open()  # a speaker with no name yet
    tap.app(speaker=b'Kitchen')
    more.open()
    tap.shown(state=CAST_OFF)
    more.open()  # stopped: the name stays in the file
    assert more.texts == ['AirPlay', 'AirPlay', 'AirPlay: Kitchen', 'AirPlay']


@pytest.mark.parametrize('speaker, shown', [
    (('a' * 59 + 'é').encode(), 'a' * 59 + 'é'),  # 61 bytes, a character across the old 60-byte cut
    (b'a' * 62 + b'\xc3', 'a' * 62),  # the app's 63-byte cut, inside a character
])
def test_a_long_speaker_name_keeps_its_row_text_valid(fw, speaker, shown):
    tap, more = Tap(fw), More(fw)
    tap.files.add(BIN)
    tap.app(speaker=speaker)
    tap.shown(state=CAST_ON, spk=20)
    more.open()
    assert more.texts == ['AirPlay: ' + shown]


def test_the_page_has_no_airplay_row_until_the_app_is_on_the_card(fw):
    tap, more = Tap(fw, running=False), More(fw)
    more.open()
    assert more.texts == [] and more.restacked == [] and not fw.calls('list_item_create')
    tap.files.add(BIN)
    more.open()
    assert more.texts == ['AirPlay'] and more.restacked == [(C.addressof(more.item), 0)]  # first, over stock's rows


def test_the_row_opens_the_app_s_page_over_another_app_s(fw):
    page, shut = AppPage(fw), []  # app foo's page, open
    page.world.files.update({b'/mnt/mmc/.airplay/q2app': b'name=AirPlay\nhidden=1\n', BIN: b'ELF'})
    page.world.dirs[b'/mnt/mmc'].append(b'.airplay')
    fw.mock('window_manager_close_window_force', lambda manager, window, *_: shut.append(window))
    assert page.ap.a[page.pg.a].id == b'foo' and press(fw) == 0
    assert shut == [page.page] and page.pg.page and not page.toasts
    assert page.ap.a[page.pg.a].id == b'airplay' and page.top.op == b'menu'


def test_the_row_waits_for_smart_wifi_s_link_before_it_asks_for_the_app(fw, q2):
    """With the radio off for Smart Wi-Fi the press wakes it and says it is connecting; the app is not asked for
    yet, so its file is not looked for."""
    air = fw.var('airplay__air', Air)
    q2.idle()
    assert press(fw) == 0
    assert (q2.toasts, len(q2.timers), q2.switched) == ([WAIT], 1, ['off', 'on']) and not air.asked
