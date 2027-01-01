"""headset.c (docs/internals.md#headset-controls-and-volume): AirPods' ear reports and the AVRCP keys, routed to whichever
player plays; the worker's I/O over simulated sockets and input devices; the Bluetooth link filters; EQ per Output's
key."""
import ctypes as C
import re
import struct

import pytest

import host
from conftest import O, ROOT, Config, Files, Game, claim

KEY_PLAY, KEY_BACK_BTN, KEY_FWD_BTN = O['KEY_PLAY'], O['KEY_BACK_BTN'], O['KEY_FWD_BTN']
NEXT, PLAYPAUSE, PREV, STOP, PAUSE, PLAYCD, PAUSECD, PLAYKEY = 163, 164, 165, 166, 119, 200, 201, 207
PLAYING, PAUSED, STOPPED = 2, 3, 1
HEADPHONE, BLUETOOTH, USB = 0, 1, 2  # mclGetOutputWay
PAIRS, LINK_MAC, STOCK_STATUS = 0xa51cc0, 0xa51d18, 0x4ffb80  # pdeq_btpairlist, BTLINKMAC, stock's status callback


class Hs(C.Structure):
    """headset.c's state: epoch moves with each manual command (headset_manual)."""
    _fields_ = [*((n, C.c_uint) for n in 'generation running head tail report'.split()), ('keys', C.c_int * 16),
                *((n, C.c_uint) for n in ('worker_generation checked epoch paused_epoch paused_at recent_at recent_owner '
                                          'recent_session last_at session linked_at eq_checked').split()),
                *((n, C.c_int) for n in 'linked known ears want paused owner automatic last_key'.split()),
                ('address', C.c_ubyte * 14), ('airpods', C.c_int), ('pods', C.c_ubyte * 4), ('request', C.c_uint),
                ('ignore_play', C.c_int), ('heard', C.c_int)]


def hs(fw):
    return fw.var('headset__hs', Hs)


class Player:
    """Stock's player: its status, which player_play_pause toggles, and the time (time_now_ms)."""
    def __init__(self, fw, status=PLAYING, now=100000):
        self.status, self.now, self.fw = status, now, fw
        fw.mock('mclGetPlayStatus', lambda *_: self.status)
        fw.mock('player_play_pause', lambda *_: self.toggle())
        fw.mock('time_now_ms', lambda *_: self.now)

    def toggle(self):
        self.status = PAUSED if self.status == PLAYING else PLAYING

    def toggles(self):
        return len(self.fw.calls('player_play_pause'))


def ears(fw, player, *reports, step=200):
    """Each ear report in turn (bit 0 one bud in, bit 1 the other), a step apart; the toggles after each."""
    out = []
    for report in reports:
        player.now += step
        fw.fn('headset_ears', None, C.c_uint)(4 | report)
        out.append(player.toggles())
    return out


# AACP ear packets.

def parse(fw, data):
    buf = (C.c_ubyte * max(len(data), 1))(*data)
    return fw.fn('ringnav_aap_parse', C.c_int, C.c_void_p, C.c_int)(buf if data else None, len(data))


@pytest.mark.parametrize('primary, secondary', [(a, b) for a in range(3) for b in range(3)])
def test_an_ear_packet_reports_which_buds_are_in(fw, primary, secondary):
    """Each bud's byte: 0 in an ear, 1 out, 2 in the case."""
    assert parse(fw, [4, 0, 4, 0, 6, 0, primary, secondary]) == 2
    assert hs(fw).report == 4 | (primary == 0) | (secondary == 0) << 1


@pytest.mark.parametrize('data', [
    [4, 0, 4, 0, 6, 0, 0], [4, 0, 4, 0, 6, 0, 0, 0, 0], [],  # not 8 bytes
    [5, 0, 4, 0, 6, 0, 0, 0], [4, 1, 4, 0, 6, 0, 0, 0], [4, 0, 3, 0, 6, 0, 0, 0], [4, 0, 4, 1, 6, 0, 0, 0],
    [4, 0, 4, 0, 4, 0, 0, 0], [4, 0, 4, 0, 6, 1, 0, 0],  # another report's header
    [4, 0, 4, 0, 6, 0, 3, 0], [4, 0, 4, 0, 6, 0, 0, 3], [4, 0, 4, 0, 6, 0, 0, 255],  # no such state
])
def test_anything_else_publishes_nothing(fw, data):
    hs(fw).report = 0x55
    assert parse(fw, data) == 0 and hs(fw).report == 0x55


def test_no_packet_publishes_nothing(fw):
    hs(fw).report = 0x55
    assert fw.fn('ringnav_aap_parse', C.c_int, C.c_void_p, C.c_int)(None, 8) == 0 and hs(fw).report == 0x55


def mode_packet(mode):
    return bytes([4, 0, 4, 0, 9, 0, 13, mode, 0, 0, 0])


BATTERY = bytes.fromhex('04 00 04 00 04 00 03 02 01 64 02 01 04 01 63 01 01 08 01 11 02 01')


def test_bad_battery_and_mode_packets_leave_the_whole_report_alone(fw):
    state = hs(fw)
    parse(fw, mode_packet(3))
    parse(fw, bytes.fromhex('04 00 04 00 04 00 01 04 01 00 02 01'))
    for packet in (BATTERY[:-1], BATTERY + b'\0', BATTERY[:-1] + b'\0', BATTERY[:-3] + b'\x65\x02\x01',
                   mode_packet(0), mode_packet(5), mode_packet(1)[:-1], mode_packet(2)[:-1] + b'\x01'):
        assert parse(fw, packet) == 0
        assert list(state.pods) == [3, 1, 0, 0]


def test_bluetooth_shows_only_reported_airpods_features_and_tracks_the_stem(fw):
    from test_nav_painters import MINIMAL, bluetooth_options, click, label_of, settings_page
    ui, win, view, settings, build = settings_page(fw, MINIMAL, 'bluetooth_page', 'scroll_view_bluetooth', 7)
    fw.mock('stock_btrows_trampoline', build)
    flags(fw)
    player, state = Player(fw), hs(fw)
    state.running = state.linked = state.airpods = 1
    view = bluetooth_options(fw, ui, win, view)
    assert len(view.children) == 7
    parse(fw, BATTERY)
    poll(fw, player)
    assert len(view.children) == 8
    battery = view.children[0]
    assert ui.text(label_of(battery)) == 'L 99%  R 100%  Case 17%'
    parse(fw, bytes.fromhex('04 00 04 00 04 00 01 08 01 ff 04 01'))  # case disconnected
    parse(fw, mode_packet(2))
    poll(fw, player)
    mode = view.children[0]
    assert view.children[1] == battery and ui.text(label_of(battery)) == 'L 99%  R 100%  Case -'
    assert ui.text(label_of(mode)) == 'AirPods · Noise Cancellation'
    page = ui.window('display_page')
    choices = ui.add('scroll_view', page, name='scroll_view_display')
    fw.mock('navigator_to', lambda *_: fw.fn('ringnav_display', C.c_int, C.c_void_p, C.c_void_p)(page.addr, None))
    click(ui, mode)
    assert [ui.text(label_of(r)) for r in choices.children] == ['Off', 'Noise Cancellation', 'Transparency', 'Adaptive']
    assert choices.children[1].children[0].children[0].props['image'] == 'select'
    parse(fw, mode_packet(3))
    poll(fw, player)
    assert choices.children[2].children[0].children[0].props['image'] == 'select'
    click(ui, choices.children[3])
    assert state.request == 4 and ui.text(label_of(mode)) == 'AirPods · Transparency'
    flags(fw, link=0)
    poll(fw, player)
    assert not mode.visible and not battery.visible and not settings.written


# Ear detection, on stock's player.

def test_a_bud_out_pauses_and_back_in_resumes(fw):
    player = Player(fw)
    assert ears(fw, player, 3, 1, 3) == [0, 1, 2]
    assert player.status == PLAYING


def test_one_bud_worn_out_and_back(fw):
    player = Player(fw)
    assert ears(fw, player, 2, 0, 2) == [0, 1, 2]


def test_the_buds_swapping_slots_is_no_change(fw):
    """The report's bytes are the primary and the secondary: a swap with both in is still two."""
    player = Player(fw)
    assert ears(fw, player, 3, 1, 2, 1) == [0, 1, 1, 1]  # one out, then the other slot: still one in
    assert ears(fw, player, 3) == [2]


def test_only_as_many_buds_back_as_were_worn_resume(fw):
    player = Player(fw)
    assert ears(fw, player, 3, 0, 1) == [0, 1, 1]  # both out, one back: not yet
    assert ears(fw, player, 3) == [2]


def test_a_second_bud_out_while_the_player_is_slow_to_pause_still_waits_for_both(fw):
    player = Player(fw)
    ears(fw, player, 3, 1)
    player.status = PLAYING  # the player still says so 200 ms on
    toggles, = ears(fw, player, 0)
    player.status = PAUSED
    assert ears(fw, player, 1, 3) == [toggles, toggles + 1]


def test_both_out_at_once_pauses_once(fw):
    player = Player(fw)
    assert ears(fw, player, 3, 0, 0) == [0, 1, 1]


def test_the_first_report_never_resumes(fw):
    """Out of the ears at the first report: playing pauses, and buds going in later don't start it."""
    player = Player(fw)
    assert ears(fw, player, 0, 3, 1, 3) == [1, 1, 1, 1]


def test_a_bud_out_while_nothing_plays_does_nothing(fw):
    player = Player(fw, status=PAUSED)
    assert ears(fw, player, 3, 1, 3) == [0, 0, 0]


def test_a_manual_command_cancels_the_resume(fw):
    player = Player(fw)
    ears(fw, player, 3, 1)
    fw.fn('headset_manual', None)()
    assert ears(fw, player, 3) == [1]


@pytest.mark.parametrize('field', ['pos', 'type'])
def test_a_new_track_or_queue_cancels_the_resume(fw, mcl, field):
    player = Player(fw)
    setattr(mcl, field, 4)
    ears(fw, player, 3, 1)
    setattr(mcl, field, 5)  # the queue moved on, or another queue took its place: another session
    assert ears(fw, player, 3) == [1]


def test_playing_again_since_cancels_the_resume(fw):
    player = Player(fw)
    ears(fw, player, 3, 1)
    player.status = PLAYING  # started some other way
    assert ears(fw, player, 1, step=1600) == [1]  # past 1.5 s: the pause is over
    player.status = PAUSED
    assert ears(fw, player, 3) == [1]


@pytest.mark.parametrize('after, resumes', [(1500, True), (1501, False)])
def test_playing_up_to_1_5_s_after_an_ear_pause_is_the_player_slow_to_report_it(fw, after, resumes):
    player = Player(fw)
    ears(fw, player, 3, 1)
    player.status = PLAYING
    ears(fw, player, 1, step=after)
    player.status = PAUSED
    assert ears(fw, player, 3) == [1 + resumes]


def test_a_bud_back_long_after_still_resumes(fw):
    player = Player(fw)
    assert ears(fw, player, 3, 1) == [0, 1]
    assert ears(fw, player, 3, step=60000) == [2]  # a minute later


def test_the_same_session_number_under_another_player_is_another_session(fw):
    player = Player(fw)
    ears(fw, player, 3, 1)  # stock's player paused by the ears
    source(fw, playing=0)  # a source app, paused, took the output since
    hs(fw).session = fw.fn('source_session', C.c_uint)()  # its session by chance the same number
    assert ears(fw, player, 3) == [1] and sent(fw) == []


def test_a_headset_pause_just_before_a_bud_comes_out_still_resumes(fw):
    player = Player(fw)
    ears(fw, player, 3)
    fw.fn('headset_command', None, C.c_int)(PAUSE)
    assert player.toggles() == 1 and player.status == PAUSED
    assert ears(fw, player, 1, step=1000) == [1]  # the pause was the bud's
    assert ears(fw, player, 3, step=1000) == [2]


@pytest.mark.parametrize('pos, toggles', [(4, 2), (5, 1)])
def test_a_headset_pause_is_the_bud_s_only_on_its_track(fw, mcl, pos, toggles):
    player = Player(fw)
    mcl.pos = 4
    ears(fw, player, 3)
    fw.fn('headset_command', None, C.c_int)(PAUSE)
    mcl.pos = pos  # 5: the queue moved on since, another session
    ears(fw, player, 1, step=500)
    assert ears(fw, player, 3) == [toggles]


def test_a_headset_pause_under_another_player_isn_t_the_bud_s(fw):
    player = Player(fw)
    ears(fw, player, 3)
    fw.fn('headset_command', None, C.c_int)(PAUSE)
    source(fw, playing=0)  # a source app, paused, took the output since
    hs(fw).recent_session = fw.fn('source_session', C.c_uint)()  # its session by chance the same number
    ears(fw, player, 1, step=500)
    assert ears(fw, player, 3) == [1] and sent(fw) == []


def test_a_pause_key_while_nothing_plays_is_no_pause_for_the_ears_to_resume(fw):
    player = Player(fw, status=PAUSED)
    ears(fw, player, 3)
    fw.fn('headset_command', None, C.c_int)(PAUSE)
    assert ears(fw, player, 1, 3) == [0, 0]


def test_a_headset_pause_long_before_a_bud_comes_out_is_the_user_s(fw):
    player = Player(fw)
    ears(fw, player, 3)
    fw.fn('headset_command', None, C.c_int)(PAUSE)
    assert ears(fw, player, 1, step=2000) == [1]
    assert ears(fw, player, 3) == [1]


@pytest.mark.parametrize('after, resumes', [(1499, True), (1500, False)])
def test_a_headset_pause_is_the_bud_s_under_1_5_s_before_it_comes_out(fw, after, resumes):
    player = Player(fw)
    ears(fw, player, 3)
    fw.fn('headset_command', None, C.c_int)(PAUSE)
    ears(fw, player, 1, step=after)
    assert ears(fw, player, 3) == [1 + resumes]


def test_a_command_between_a_headset_pause_and_a_bud_coming_out_makes_the_pause_the_user_s(fw):
    player = Player(fw)
    ears(fw, player, 3)
    fw.fn('headset_command', None, C.c_int)(PAUSE)
    fw.fn('media_key', None, C.c_uint)(KEY_FWD_BTN)  # the next track, by hand, still paused
    assert ears(fw, player, 1, step=500) == [1]
    assert ears(fw, player, 3, step=500) == [1]


def test_a_report_without_ear_bits_changes_nothing(fw):
    player = Player(fw)
    ears(fw, player, 3)
    fw.fn('headset_ears', None, C.c_uint)(0)
    assert player.toggles() == 0 and hs(fw).ears == 3


def source(fw, track=b'1', playing=1):
    """A source app the owner (source.c src), playing or paused."""
    from test_source import Src  # it imports test_addon, which imports this file
    src = fw.var('source__src', Src)
    src.slot, src.id, src.track, src.playing, src.paused = 1, b'x', track, playing, not playing
    fw.mock('fw_socket', lambda *_: 7)
    return src


def command(fw, player, code, step=200):
    player.now += step
    fw.fn('headset_command', None, C.c_int)(code)


@pytest.mark.parametrize('code, stub', [(NEXT, 'player_next_music'), (PREV, 'player_prev_music'),
                                        (PLAYPAUSE, 'player_play_pause')])
def test_keys_reach_stock_s_player(fw, code, stub):
    player = Player(fw)
    command(fw, player, code)
    assert len(fw.calls(stub)) == 1


def test_a_repeated_key_within_150_ms_is_one(fw):
    player = Player(fw)
    command(fw, player, NEXT)
    command(fw, player, NEXT, step=149)
    command(fw, player, PREV, step=1)
    command(fw, player, PREV, step=150)
    assert len(fw.calls('player_next_music')) == 1 and len(fw.calls('player_prev_music')) == 2


@pytest.mark.parametrize('code', [PAUSE, PAUSECD, STOP])
@pytest.mark.parametrize('status, toggles', [(PLAYING, 1), (PAUSED, 0), (STOPPED, 0)])
def test_pause_keys_only_pause(fw, code, status, toggles):
    player = Player(fw, status=status)
    command(fw, player, code)
    assert player.toggles() == toggles


@pytest.mark.parametrize('code', [PLAYCD, PLAYKEY])
@pytest.mark.parametrize('status, toggles', [(PLAYING, 0), (PAUSED, 1)])
def test_play_keys_only_play(fw, code, status, toggles):
    player = Player(fw, status=status)
    command(fw, player, code)
    assert player.toggles() == toggles


def test_a_play_key_with_the_buds_out_doesn_t_play(fw):
    player = Player(fw, status=PAUSED)
    ears(fw, player, 0)
    command(fw, player, PLAYKEY)
    assert player.toggles() == 0
    ears(fw, player, 1)
    command(fw, player, PLAYKEY)
    assert player.toggles() == 1


@pytest.mark.parametrize('code', [113, 114, 115, 168, 208])  # mute, volume down and up, rewind, fast forward
def test_other_keys_do_nothing(fw, code):
    player = Player(fw, status=PAUSED)
    command(fw, player, code)
    assert player.toggles() == 0 and not [n for n, _ in fw.calls() if n.startswith('player_')]


@pytest.mark.parametrize('code', [PLAYPAUSE, PAUSE, PLAYKEY])
def test_keys_just_after_an_ear_pause_are_its_echo(fw, code):
    player = Player(fw)
    ears(fw, player, 3, 1)
    command(fw, player, code, step=1000)
    assert player.toggles() == 1
    assert ears(fw, player, 3) == [2]  # nor did it cancel the resume


@pytest.mark.parametrize('code', [PLAYPAUSE, PAUSE])
def test_a_key_after_the_ears_resume_is_a_press_again(fw, code):
    player = Player(fw)
    assert ears(fw, player, 3, 1, 3) == [0, 1, 2]
    command(fw, player, code)
    assert player.toggles() == 3


def test_a_play_press_well_after_an_ear_pause_plays(fw):
    player = Player(fw)
    ears(fw, player, 3, 1)
    command(fw, player, PLAYPAUSE, step=2000)
    assert player.toggles() == 2 and player.status == PLAYING


def test_a_pause_press_well_after_an_ear_pause_cancels_its_resume(fw):
    player = Player(fw)
    ears(fw, player, 3, 1)
    command(fw, player, PAUSE, step=2000)
    assert ears(fw, player, 3) == [1]


@pytest.mark.parametrize('code, after, toggles', [
    (PLAYPAUSE, 1499, [1, 2]), (PLAYPAUSE, 1500, [2, 2]),  # the echo, then the buds resume; a press plays
    (PAUSE, 1499, [1, 2]), (PAUSE, 1500, [1, 1]),  # a press cancels the resume
])
def test_a_key_is_an_ear_pause_s_echo_under_1_5_s_after_it(fw, code, after, toggles):
    player = Player(fw)
    ears(fw, player, 3, 1)
    command(fw, player, code, step=after)
    assert [player.toggles(), *ears(fw, player, 3)] == toggles


def link(fw, resume='0'):
    """The link comes up now (headset_poll), Resume on Connect as given."""
    Config(fw, RESUME=resume)
    fw.var('g_bluetoothflag', C.c_ubyte).value = 1
    fw.var('bt_linkstatus', C.c_ubyte).value = 1
    fw.mock('fw_pthread_create', lambda *_: 0)
    fw.fn('headset_poll', None)()


def test_airpods_keep_the_full_hold_even_for_a_second_start(fw):
    player = Player(fw, status=PAUSED)
    link(fw)
    hs(fw).airpods = 1
    command(fw, player, PLAYPAUSE, step=1500)  # AirPods send PLAY with A2DP's setup
    command(fw, player, PLAYKEY, step=1500)
    assert player.toggles() == 0
    command(fw, player, PLAYPAUSE, step=2100)  # past 5 s: a press
    assert player.toggles() == 1


@pytest.mark.parametrize('first, second', [(PLAYCD, PLAYKEY), (PLAYKEY, PLAYPAUSE), (PLAYPAUSE, PLAYCD)])
def test_the_first_start_is_shared_by_all_play_keys_on_a_link(fw, first, second):
    player = Player(fw, status=PAUSED)
    link(fw)
    command(fw, player, first)
    assert player.toggles() == 0
    command(fw, player, second)
    assert player.toggles() == 1


@pytest.mark.parametrize('delay, toggles', [(4999, 0), (5000, 1)])
def test_the_first_play_is_only_ignored_in_the_first_five_seconds(fw, delay, toggles):
    player = Player(fw, status=PAUSED)
    link(fw)
    command(fw, player, PLAYKEY, step=delay)
    assert player.toggles() == toggles


def test_a_repeat_of_the_ignored_play_is_still_debounced(fw):
    player = Player(fw, status=PAUSED)
    link(fw)
    command(fw, player, PLAYKEY)
    command(fw, player, PLAYKEY, step=149)
    assert player.toggles() == 0
    command(fw, player, PLAYKEY, step=1)
    assert player.toggles() == 1


def test_the_last_key_on_the_old_link_does_not_debounce_the_new_links_play(fw):
    player = Player(fw, status=PAUSED)
    link(fw)
    command(fw, player, PLAYKEY)
    flags(fw, link=0)
    poll(fw, player, step=1)
    hs(fw).running = 0
    flags(fw)
    poll(fw, player)
    command(fw, player, PLAYKEY, step=1)  # only 102 ms after the old link's key
    assert player.status == PAUSED
    command(fw, player, PLAYKEY)
    assert player.status == PLAYING


def test_only_the_drivers_play_reaches_a_paused_source_app(fw):
    player = Player(fw, status=STOPPED)
    source(fw, playing=0)
    link(fw)
    command(fw, player, PLAYCD)
    assert sent(fw) == [] and player.toggles() == 0
    command(fw, player, PLAYKEY)
    assert sent(fw) == [b'P'] and player.toggles() == 0


def test_pause_as_the_link_comes_up_still_pauses(fw):
    player = Player(fw)
    link(fw)
    command(fw, player, PLAYPAUSE, step=1000)
    assert player.toggles() == 1
    command(fw, player, PLAYKEY)
    assert player.status == PAUSED  # the toggle paused, so this is the first Play
    command(fw, player, PLAYKEY)
    assert player.status == PLAYING


def test_with_resume_on_connect_play_on_the_link_plays(fw):
    player = Player(fw, status=PAUSED)
    link(fw, resume='1')
    command(fw, player, PLAYPAUSE, step=1000)
    assert player.toggles() == 1


# Routing: a source app, then stock's player.

def top_window(fw, name):
    page = C.create_string_buffer(name.encode())
    fw.mock('window_manager_get_top_window', lambda *_: 0x5100)
    fw.mock('widget_get_prop_str', lambda w, key, default, *_:
            C.addressof(page) if w == 0x5100 and C.string_at(key) == b'name' else default)
    fw.mock('tk_str_start_with', lambda s, prefix, *_: C.string_at(s).startswith(C.string_at(prefix)))
    return page


@pytest.mark.parametrize('how', ['media_key', PLAYPAUSE, PLAYCD, PLAYKEY])
@pytest.mark.parametrize('audio, toggles', [(1, 0), (0, 1)])
def test_a_card_game_with_the_sound_keeps_the_headsets_keys_from_stock(fw, how, audio, toggles):
    """Through media_key, and the headset's AVRCP PLAY, which headset_command sends to media_set_playing."""
    player = Player(fw, status=PAUSED)
    gm = fw.var('addon__gm', Game)
    gm.pid, gm.audio = 4321, audio
    def press():
        player.status = PAUSED
        if how == 'media_key':
            fw.fn('media_key', None, C.c_uint)(KEY_PLAY)
        else:
            command(fw, player, how)
    press()
    assert player.toggles() == toggles
    gm.pid = 0
    press()
    assert player.toggles() == toggles + 1


@pytest.mark.parametrize('how', ['media_key', PLAYPAUSE, PAUSECD, PAUSE, STOP])
def test_a_card_game_with_the_sound_lets_a_headset_pause_what_plays(fw, how):
    """Something else playing (stock's player stands in for the source a phone resumed, the real case): a pause still
    passes, Play/Pause's too; only a start is kept."""
    player = Player(fw, status=PLAYING)
    gm = fw.var('addon__gm', Game)
    gm.pid, gm.audio = 4321, 1
    if how == 'media_key':
        fw.fn('media_key', None, C.c_uint)(KEY_PLAY)
    else:
        command(fw, player, how)
    assert player.toggles() == 1 and player.status == PAUSED


@pytest.mark.parametrize('key, skip', [(KEY_FWD_BTN, 'player_next_music'), (KEY_BACK_BTN, 'player_prev_music')])
@pytest.mark.parametrize('audio', [1, 0])
def test_a_card_game_with_the_sound_takes_the_skip_keys_and_pauses_nothing(fw, key, skip, audio):
    """Only Play/Pause pauses what plays beside the game: Next and Previous neither pause it nor skip stock's player.
    A game without the sound leaves them stock's: one skip."""
    player = Player(fw, status=PLAYING)
    fw.mock('check_forbid_play_no_headset', lambda *_: 0)
    gm = fw.var('addon__gm', Game)
    gm.pid, gm.audio = 4321, audio
    fw.fn('media_key', None, C.c_uint)(key)
    assert player.toggles() == 0 and player.status == PLAYING and len(fw.calls(skip)) == (not audio)


@pytest.mark.parametrize('track, want', [(b'1', [b's', b'P']), (b'2', [b's'])])
def test_a_source_resumes_by_the_ears_only_on_its_track(fw, track, want):
    player = Player(fw)
    src = source(fw)
    ears(fw, player, 3, 1)
    src.playing, src.paused, src.track = 0, 1, track  # 2: another track since, another session
    ears(fw, player, 3)
    assert sent(fw) == want and player.toggles() == 0


@pytest.mark.parametrize('page', ['tidal_album', 'tidal_'])
def test_tidal_on_top_keeps_the_keys_with_stock_s_player(fw, page):
    player = Player(fw)
    source(fw)
    top_window(fw, page)
    fw.fn('media_key', None, C.c_uint)(KEY_FWD_BTN)
    assert len(fw.calls('player_next_music')) == 1 and sent(fw) == []


@pytest.mark.parametrize('page, focused', [('sourcenp_page', 1),
                                           ('tidal_page', 1), ('playing_page', 0), ('', 0)])
def test_a_streaming_page_on_top_is_focused(fw, page, focused):
    top_window(fw, page)
    assert fw.fn('media_focused', C.c_int)() == focused


@pytest.mark.parametrize('flag, receiving', [(2, 1), (0, 0)])
def test_the_bluetooth_receive_page_open_keeps_the_keys_for_the_phone(fw, flag, receiving):
    """Stock's receive flag: its page's init sets 2, its close 0."""
    fw.var('bt__recv_pageflag', C.c_ubyte).value = flag
    assert fw.fn('media_receiving', C.c_int)() == receiving


def test_a_focused_page_whose_player_isn_t_running_leaves_the_key_to_stock(fw):
    player = Player(fw)
    top_window(fw, 'sourcenp_page')
    fw.fn('media_key', None, C.c_uint)(KEY_PLAY)
    assert player.toggles() == 1


def sent(fw):
    """What went to the players' sockets (dgram_send)."""
    return [C.string_at(a[1], a[2]) for _, a in fw.calls('fw_sendto')]


@pytest.mark.parametrize('app, owner', [(0, 1), (1, 4)])
def test_the_owner_is_a_source_then_stock(fw, app, owner):
    if app:
        source(fw)
    assert fw.fn('media_owner', C.c_int)() == owner


@pytest.mark.parametrize('key, command', [(KEY_PLAY, b'p'), (KEY_FWD_BTN, b'n'), (KEY_BACK_BTN, b'b')])
def test_a_playing_source_takes_the_keys(fw, key, command):
    player = Player(fw)
    source(fw)
    fw.fn('media_key', None, C.c_uint)(key)
    assert sent(fw) == [command] and player.toggles() == 0 and not fw.calls('player_next_music')


@pytest.mark.parametrize('status, forbidden, runs', [(STOPPED, 1, 0), (PAUSED, 1, 0), (PLAYING, 1, 1), (STOPPED, 0, 1), (PAUSED, 0, 1)])
def test_headphones_required_with_none_lets_play_pause_only_pause(fw, status, forbidden, runs):
    """player_play_pause's hook: stock's check (it toasts) forbids a start, as stock's own Play key; a pause goes through."""
    asked = []
    fw.mock('mclGetPlayStatus', lambda *_: status)
    fw.mock('check_forbid_play_no_headset', lambda quiet, *_: asked.append(quiet) or forbidden)
    fw.mock('stock_pause_trampoline', lambda *_: 7)
    assert fw.fn('ringnav_play_pause', C.c_int)() == (7 if runs else 0)
    assert len(fw.calls('stock_pause_trampoline')) == runs and asked == ([] if status == PLAYING else [0])


@pytest.mark.parametrize('key, skip', [(KEY_FWD_BTN, 'player_next_music'), (KEY_BACK_BTN, 'player_prev_music')])
@pytest.mark.parametrize('forbidden', [0, 1])
def test_headphones_required_with_none_skips_no_track(fw, key, skip, forbidden):
    Player(fw)
    asked = []
    fw.mock('check_forbid_play_no_headset', lambda quiet, *_: asked.append(quiet) or forbidden)
    fw.fn('media_key', None, C.c_uint)(key)
    assert len(fw.calls(skip)) == (not forbidden) and asked == [0]  # stock's message, as for Play/Pause


@pytest.mark.parametrize('playing, command', [(0, b's'), (1, b'P')])
def test_a_source_is_paused_and_resumed_by_its_own_commands(fw, playing, command):
    Player(fw)
    source(fw, playing=not playing)
    fw.fn('media_set_playing', None, C.c_int)(playing)
    assert sent(fw) == [command]


def test_no_window_is_no_focus(fw):
    fw.mock('window_manager_get_top_window', lambda *_: 0)
    assert fw.fn('media_focused', C.c_int)() == 0


@pytest.mark.parametrize('change', [False, True])
def test_ear_detection_restarts_only_the_station_session_it_stopped(fw, change):
    from test_station import stn, url
    radio = url(fw)
    local = Player(fw, STOPPED)
    station = stn(fw)
    assert fw.fn('media_owner', C.c_int)() == 3
    ears(fw, local, 3, 1)
    assert station.active and not station.pid and radio.player.keys() == [b'q']
    if change:
        # A heart tap advances the station session without starting another stream.
        assert fw.fn('station_fav', C.c_int)() == 1
    ears(fw, local, 3, 3)
    assert bool(station.pid) == (not change) and station.at == 1
    assert len(radio.player.started) == (1 if change else 2)
    assert local.toggles() == 0


def test_headset_skips_follow_the_station_until_tidal_takes_focus(fw):
    from test_station import stn, url
    radio = url(fw)
    local = Player(fw, STOPPED)
    station = stn(fw)
    top_window(fw, 'sourcenp_page')
    command(fw, local, NEXT)
    assert station.at == 2 and not fw.calls('player_next_music')
    top_window(fw, 'home_page')
    command(fw, local, PREV)
    assert station.at == 1 and not fw.calls('player_prev_music')
    top_window(fw, 'tidal_page')
    command(fw, local, NEXT)
    assert len(fw.calls('player_next_music')) == 1 and station.at == 1
    assert len(radio.player.started) == 3 and local.toggles() == 0


def test_other_keys_go_nowhere(fw):
    Player(fw)
    fw.fn('media_key', None, C.c_uint)(218)
    assert not [n for n, _ in fw.calls() if n.startswith('player_')]


@pytest.mark.parametrize('status, playing', [(PLAYING, 0), (PAUSED, 1), (STOPPED, 1)])
def test_set_playing_toggles_only_to_change(fw, status, playing):
    player = Player(fw, status=status)
    fw.fn('media_set_playing', None, C.c_int)(playing)
    fw.fn('media_set_playing', None, C.c_int)(playing)
    assert player.toggles() == 1 and hs(fw).automatic == 0


def test_an_automatic_change_is_no_manual_command(fw):
    """A play the ears started doesn't cancel the next resume, as a press does."""
    player = Player(fw)
    epoch = hs(fw).epoch
    fw.mock('player_play_pause', lambda *_: fw.fn('headset_manual', None)() or player.toggle())
    fw.fn('media_set_playing', None, C.c_int)(0)
    assert hs(fw).epoch == epoch
    fw.fn('media_key', None, C.c_uint)(KEY_PLAY)
    assert hs(fw).epoch == epoch + 2  # the key's, and stock's play inside it


@pytest.mark.parametrize('status', [STOPPED, PLAYING, PAUSED])
def test_play_pause_is_a_manual_command_then_stock_s(fw, status):
    Player(fw, status=status)
    fw.mock('stock_pause_trampoline', lambda *_: 61)
    epoch = hs(fw).epoch
    assert fw.fn('ringnav_play_pause', C.c_int)() == 61 and hs(fw).epoch == epoch + 1


def peq_path(name):
    """A file demo shares with hciplayer, as peq.h names it (PEQ_ROOT is empty in this build)."""
    found = re.search(rf'#define {name} PEQ_ROOT "([^"]+)"', (ROOT/'patch/peq.h').read_text())
    assert found, name
    return found[1]


class Shared:
    """/tmp as demo's shared words reach it: a file opened, written whole, mapped, then renamed into place. `words` is
    the word at each final path, as hciplayer would map it."""
    def __init__(self, fw):
        self.paths, self.maps, self.words = {}, {}, {}
        fw.mock('fw_open', self.open)
        fw.mock('fw_write', lambda fd, data, n, *_: n)
        fw.mock('fw_mmap', self.mmap)
        fw.mock('fw_rename', self.rename)
        fw.mock('fw_close', lambda *_: 0)

    def open(self, path, *_):
        fd = 20 + len(self.paths)
        self.paths[fd] = C.string_at(path).decode()
        return fd

    def mmap(self, addr, n, prot, flags, fd, *_):
        word = self.maps[self.paths[fd]] = C.c_int(0)
        return C.addressof(word)

    def rename(self, old, new, *_):
        self.words[C.string_at(new).decode()] = self.maps.pop(C.string_at(old).decode())
        return 0


@pytest.mark.parametrize('status, mark', [(STOPPED, 'PRESS_FILE'), (PLAYING, 'MUTE_FILE'), (PAUSED, None)])
def test_play_pause_marks_a_start_or_a_pause_for_the_audio_path(fw, mcl, status, mark):
    """peq.h: demo writes now_ms, never 0, at a press that starts a track (PRESS_FILE, where hciplayer takes an odd word
    for a press's) and just before a pause's mute (MUTE_FILE). From a stop stock starts a track; from playing it mutes,
    then pauses; from a pause it plays on, and nothing is marked."""
    Player(fw, status=status)
    mcl.type = 1  # a folder's queue, whose starts press_stamp marks
    shared = Shared(fw)
    fw.mock('fw_clock_gettime', lambda which, t, *_: struct.pack_into('<qq', (C.c_char * 16).from_address(t), 0,
                                                                        1234, 568000000))  # now_ms 1234568, even
    fw.fn('ringnav_play_pause', C.c_int)()
    words = {path: word.value for path, word in shared.words.items()}
    assert words == ({peq_path(mark): 1234568 | 1} if mark else {})


# The link (headset_poll).

def flags(fw, on=1, link=1, receiving=0):
    fw.var('g_bluetoothflag', C.c_ubyte).value = on
    fw.var('bt_linkstatus', C.c_ubyte).value = link
    fw.var('bt__recv_pageflag', C.c_ubyte).value = receiving


def poll(fw, player, step=100):
    player.now += step
    fw.fn('headset_poll', None)()


def speaker_on(fw, library):
    """airplay_on's flag: an AirPlay speaker plays, whatever the output way."""
    return C.c_int.from_address(C.addressof(fw.var('airplay__air', C.c_char)) + host.offsets(library.parent/'airplay.o', 'air')['on'])


def threads(fw, ok=True):
    started = []
    def create(t, attr, fn, arg, *_):
        started.append((fn, arg))
        C.c_ulong.from_address(t).value = 0x1d
        return 0 if ok else 11
    fw.mock('fw_pthread_create', create)
    return started


def test_a_link_starts_one_worker_of_its_generation(fw):
    player, started = Player(fw), threads(fw)
    flags(fw)
    poll(fw, player)
    state = hs(fw)
    assert state.linked == 1 and state.linked_at == player.now and state.running == 1
    assert [arg for _, arg in started] == [state.generation] and state.worker_generation == state.generation
    assert [a[0] for _, a in fw.calls('fw_pthread_detach')] == [0x1d]
    poll(fw, player)
    assert len(started) == 1  # running


def test_a_worker_that_can_t_start_is_tried_again(fw):
    player, started = Player(fw), threads(fw, ok=False)
    flags(fw)
    poll(fw, player)
    assert hs(fw).running == 0
    poll(fw, player)
    assert len(started) == 2


@pytest.mark.parametrize('on, link, receiving', [(0, 1, 0), (1, 0, 0), (1, 1, 1)])
def test_no_link_no_worker(fw, on, link, receiving):
    player, started = Player(fw), threads(fw)
    flags(fw, on, link, receiving)  # receiving: a phone plays to the Q2
    poll(fw, player)
    assert started == [] and hs(fw).linked == 0


def test_a_poll_within_100_ms_does_nothing(fw):
    player, started = Player(fw), threads(fw)
    poll(fw, player)
    flags(fw)
    poll(fw, player, step=99)
    assert started == []
    poll(fw, player, step=1)
    assert len(started) == 1


def test_the_link_dropping_pauses_and_ends_the_worker_s_generation(fw):
    player = Player(fw)
    threads(fw)
    fw.mock('mclGetOutputWay', lambda *_: BLUETOOTH)
    flags(fw)
    poll(fw, player)
    generation = hs(fw).generation
    ears(fw, player, 3)
    flags(fw, link=0)
    poll(fw, player)
    state = hs(fw)
    assert player.toggles() == 1 and state.generation == generation + 1 and state.known == 0 and state.linked == 0


def test_a_link_drop_while_the_jack_plays_pauses_nothing(fw):
    player = Player(fw)
    threads(fw)
    fw.mock('mclGetOutputWay', lambda *_: HEADPHONE)
    flags(fw)
    poll(fw, player)
    poll(fw, player)
    flags(fw, link=0)
    poll(fw, player)
    assert player.toggles() == 0 and hs(fw).linked == 0


def test_buds_coming_out_while_the_jack_plays_leave_it_playing(fw):
    """Stock moved the music to the jack and the headset stays linked with both buds out: each Play holds."""
    player = Player(fw)
    threads(fw)
    fw.mock('mclGetOutputWay', lambda *_: HEADPHONE)
    flags(fw)
    poll(fw, player)
    hs(fw).report = 4  # both buds out
    for _ in range(4):
        player.status = PLAYING
        poll(fw, player)
        assert player.status == PLAYING


def test_buds_back_in_on_bluetooth_resume_nothing_paused_before_the_jack_played(fw):
    """Buds out pause Bluetooth's music; the jack plays; Bluetooth again with the buds in: its first report, no resume."""
    player, way = Player(fw), [BLUETOOTH]
    threads(fw)
    fw.mock('mclGetOutputWay', lambda *_: way[0])
    flags(fw)
    poll(fw, player)
    hs(fw).report = 4 | 3
    poll(fw, player)
    hs(fw).report = 4  # both buds out: paused
    poll(fw, player)
    assert player.toggles() == 1
    way[0] = HEADPHONE
    hs(fw).report = 4 | 3
    poll(fw, player)
    way[0] = BLUETOOTH
    poll(fw, player)
    assert player.toggles() == 1 and player.status == PAUSED


def test_a_link_drop_seen_once_the_jack_has_the_music_pauses_it_once(fw):
    """The output may have moved by the poll that sees the drop: the headset was what played at the one before."""
    player, way = Player(fw), [BLUETOOTH]
    threads(fw)
    fw.mock('mclGetOutputWay', lambda *_: way[0])
    flags(fw)
    poll(fw, player)
    way[0] = HEADPHONE
    flags(fw, link=0)
    for _ in range(3):
        poll(fw, player)
        assert player.toggles() == 1 and player.status == PAUSED


@pytest.mark.parametrize('gone', ['link', 'buds'])
def test_a_linked_headset_going_leaves_an_airplay_speaker_playing(fw, library, gone):
    player, speaker = Player(fw), speaker_on(fw, library)
    threads(fw)
    fw.mock('mclGetOutputWay', lambda *_: BLUETOOTH)  # the way stays the headset's under a speaker
    flags(fw)
    hs(fw).report = 4 | 3
    poll(fw, player)
    speaker.value = 1
    poll(fw, player)
    if gone == 'link':
        flags(fw, link=0)
    else:
        hs(fw).report = 4  # both buds out
    poll(fw, player)
    poll(fw, player)
    assert player.toggles() == 0
    speaker.value = 0
    flags(fw)
    hs(fw).report = 4 | 3
    poll(fw, player)
    poll(fw, player)
    assert player.toggles() == 0 and player.status == PLAYING


def queue(fw, *codes):
    state = hs(fw)
    for code in codes:
        state.keys[state.head % 16] = code
        state.head += 1


@pytest.mark.parametrize('end', ['click', 'close', 'another window', 'round trip', 'reconnect during touch'])
def test_headset_button_test_counts_commands_without_acting_on_them(fw, end):
    from test_nav_painters import MINIMAL, bluetooth_options, click, free, label_of, row, settings_page
    ui, win, view, settings, build = settings_page(fw, MINIMAL, 'bluetooth_page', 'scroll_view_bluetooth', 7)
    fw.mock('stock_btrows_trampoline', build)
    fw.mock('stock_display_trampoline', lambda *_: 0)
    flags(fw)
    player = Player(fw)
    hs(fw).running = hs(fw).linked = 1
    view = bluetooth_options(fw, ui, win, view)
    win = ui.top
    item = row(ui, view, 'Headset Button Test')
    click(ui, item)
    assert ui.text(label_of(item)) == 'Press a headset button'
    for n, (key, name) in enumerate([(NEXT, 'Next'), (NEXT, 'Next'), (PREV, 'Previous'), (PAUSE, 'Pause'),
                                     (PLAYPAUSE, 'Play/Pause'), (PLAYKEY, 'Play'), (STOP, 'Stop'), (PLAYCD, 'Play'),
                                     (PAUSECD, 'Pause'), (115, 'Volume up'), (114, 'Volume down'), (99, 'Key')], 1):
        queue(fw, key)
        poll(fw, player)
        assert ui.text(label_of(item)) == f'{n} · {name} ({key})'
    assert not player.toggles() and not fw.calls('player_next_music') and not fw.calls('player_prev_music')
    assert not settings.written and not hs(fw).last_key
    if end == 'click':
        click(ui, item)
        assert ui.text(label_of(item)) == 'Headset Button Test'
    elif end == 'close':
        free(ui, win)
    elif end == 'round trip':
        ui.window('display_page')  # Listening Mode, no headset command until after Return
        poll(fw, player)
        ui.top = win
        assert ui.text(label_of(item)) == 'Headset Button Test'
    elif end == 'reconnect during touch':
        ui.pressed = 1
        flags(fw, link=0)
        poll(fw, player)
        assert item in view.children and ui.text(label_of(item)) == 'Headset Button Test'
        flags(fw)
        poll(fw, player)
        ui.pressed = 0
        hs(fw).worker_generation = hs(fw).generation
    else:
        ui.window('home_page')
        assert not fw.fn('headset_button_test', C.c_int, C.c_int)(NEXT)
        assert ui.text(label_of(item)) == 'Headset Button Test'
    queue(fw, NEXT)
    poll(fw, player)
    assert len(fw.calls('player_next_music')) == 1


def test_queued_keys_are_dispatched_in_order(fw):
    player = Player(fw)
    threads(fw)
    flags(fw)
    poll(fw, player)
    queue(fw, NEXT, PREV, NEXT)
    poll(fw, player)
    assert [n for n, _ in fw.calls() if n in ('player_next_music', 'player_prev_music')] == \
        ['player_next_music', 'player_prev_music', 'player_next_music'] and hs(fw).tail == hs(fw).head


def test_a_key_the_worker_woke_the_loop_for_is_taken_inside_the_polls_100_ms(fw):
    player = Player(fw)
    threads(fw)
    flags(fw)
    poll(fw, player)
    queue(fw, NEXT)
    poll(fw, player, step=10)
    assert fw.calls('player_next_music') == []  # paced: a pass 10 ms after the last check leaves it
    woke = C.c_int.in_dll(fw.lib, 'headset__hs_woke')
    woke.value = 1  # headset_wake's, with the key
    poll(fw, player, step=10)
    assert len(fw.calls('player_next_music')) == 1 and woke.value == 0


def test_a_stale_worker_s_keys_wait(fw):
    player = Player(fw)
    threads(fw)
    flags(fw)
    poll(fw, player)
    hs(fw).worker_generation -= 1  # the old link's worker is still winding down
    queue(fw, NEXT)
    poll(fw, player)
    assert fw.calls('player_next_music') == [] and hs(fw).tail == 0


def test_the_poll_reads_the_ears(fw):
    player = Player(fw)
    threads(fw)
    fw.mock('mclGetOutputWay', lambda *_: BLUETOOTH)
    flags(fw)
    poll(fw, player)
    hs(fw).report = 4 | 3
    poll(fw, player)
    hs(fw).report = 4 | 1
    poll(fw, player)
    assert player.toggles() == 1


def test_a_link_without_ear_reports_pauses_nothing(fw):
    """A headset that never sends an ear report (anything but AirPods) leaves what plays alone."""
    player = Player(fw)
    threads(fw)
    flags(fw)
    for _ in range(3):
        poll(fw, player)
    assert player.toggles() == 0 and hs(fw).linked == 1


class BtVol(C.Structure):  # output_volume.c btvol: the headset's volume sync
    _fields_ = [('checked', C.c_uint), ('ready', C.c_int), ('last', C.c_int), ('failed', C.c_int)]


@pytest.mark.parametrize('before, after', [(0, 1), (1, 0)])
def test_each_link_change_syncs_the_headset_s_volume_afresh(fw, before, after):
    player = Player(fw, status=PAUSED)
    threads(fw)
    flags(fw, link=before)
    poll(fw, player)
    btvol = fw.var('output_volume__btvol', BtVol)
    btvol.ready = 1
    poll(fw, player)
    assert btvol.ready == 1  # no change, no reset
    flags(fw, link=after)
    poll(fw, player)
    assert btvol.ready == 0


def test_a_new_link_s_first_report_isn_t_measured_against_the_last_link_s(fw):
    player = Player(fw)
    threads(fw)
    fw.mock('mclGetOutputWay', lambda *_: BLUETOOTH)
    flags(fw)
    poll(fw, player)
    hs(fw).report = 4 | 3
    poll(fw, player)  # both buds in
    flags(fw, link=0)
    poll(fw, player)  # the link drops: playing pauses
    hs(fw).running = 0  # its worker ends
    player.status = PLAYING  # played on the Q2 since
    flags(fw)
    poll(fw, player)  # linked again: a new worker, no report yet
    hs(fw).report = 4 | 1
    poll(fw, player)  # its first report: one bud in
    assert player.toggles() == 1


# Which headset (headset_start): AirPods by the paired name of the linked MAC.

@pytest.fixture
def pairs():
    """stock's pdeq_btpairlist at its fixed address, put back after (conftest's map outlives a load)."""
    claim(PAIRS)
    saved = C.c_void_p.from_address(PAIRS).value
    C.c_void_p.from_address(PAIRS).value = 0
    yield
    C.c_void_p.from_address(PAIRS).value = saved


def start(fw, mac, paired, linked=1):
    """headset_start with `linked` links, the last mac's (stock's getBtLinkItem fills nothing for an index out of
    range), and the pair list's entries (MAC at 4, name at 0x24; None a missing one) in stock's deque."""
    entries, at = [], []
    for entry in paired:
        e = C.create_string_buffer(0x80)
        if entry:
            pmac, name = entry
            C.memmove(C.addressof(e) + 4, pmac.encode(), len(pmac))
            C.memmove(C.addressof(e) + 0x24, name.encode(), len(name))
        entries.append(e)
        at.append(C.addressof(e) if entry else 0)
    deque = 0x6100
    C.c_void_p.from_address(PAIRS).value = deque if paired else 0
    fw.mock('fw_deque_size', lambda q, *_: len(at) if q == deque else 0)
    fw.mock('fw_deque_at', lambda q, i, *_: at[i] if q == deque else 0)
    macs = ['11:22:33:44:55:66'] * (linked - 1) + [mac] * (linked > 0)

    def item(i, status, out, *_):
        if not 0 <= i < len(macs):
            return -1
        C.memmove(out, macs[i].encode() + b'\0', len(macs[i]) + 1)
        return 0
    fw.mock('getBtLinkSize', lambda *_: linked)
    fw.mock('getBtLinkItem', item)
    threads(fw)
    fw.fn('headset__headset_start', None)()
    return hs(fw)


def test_airpods_are_found_by_name_and_their_address_is_l2cap_s(fw, pairs):
    hs(fw).address[:] = [0x5a] * 14  # the last link's
    state = start(fw, 'AA:BB:CC:DD:EE:FF', [('11:22:33:44:55:66', 'Speaker'), ('AA:BB:CC:DD:EE:FF', 'AirPods Pro')])
    assert state.airpods == 1
    # sockaddr_l2: AF_BLUETOOTH (31), PSM 0x1001 little-endian, the address reversed, then CID and address type 0
    assert bytes(state.address) == bytes([31, 0, 1, 16, 0xff, 0xee, 0xdd, 0xcc, 0xbb, 0xaa, 0, 0, 0, 0])


@pytest.mark.parametrize('mac, paired', [
    ('AA:BB:CC:DD:EE:FF', [('AA:BB:CC:DD:EE:FF', 'Bose QC')]),  # not AirPods
    ('AA:BB:CC:DD:EE:FF', [('AA:BB:CC:DD:EE:00', 'AirPods')]),  # another device's
    ('AA:BB:CC:DD:EE', [('AA:BB:CC:DD:EE', 'AirPods')]),  # not a MAC
    ('AA:BB:CC:DD:EE:FG', [('AA:BB:CC:DD:EE:FG', 'AirPods')]), ('AA:BB:CC:DD:EE:GF', [('AA:BB:CC:DD:EE:GF', 'AirPods')]),
    ('AA-BB:CC:DD:EE:FF', [('AA-BB:CC:DD:EE:FF', 'AirPods')]), ('AA:BB:CC:DD:EE-FF', [('AA:BB:CC:DD:EE-FF', 'AirPods')]),
    ('AA:BB:CC:DD:EE:FF:', [('AA:BB:CC:DD:EE:FF:', 'AirPods')]),
    ('AA:BB:CC:DD:EE:FF', []),
])
def test_anything_else_is_no_airpods(fw, pairs, mac, paired):
    hs(fw).airpods = 1  # the last link's were
    assert start(fw, mac, paired).airpods == 0


@pytest.mark.parametrize('mac, address', [('aa:bb:cc:dd:ee:0f', [0x0f, 0xee, 0xdd, 0xcc, 0xbb, 0xaa]),
                                          ('10:20:30:40:50:60', [0x60, 0x50, 0x40, 0x30, 0x20, 0x10])])
def test_a_mac_reads_as_hex_in_either_case(fw, pairs, mac, address):
    state = start(fw, mac, [(mac, 'AirPods Max')])
    assert state.airpods == 1 and bytes(state.address[4:10]) == bytes(address)


@pytest.mark.parametrize('linked, paired, airpods', [
    (2, 'AA:BB:CC:DD:EE:FF', 1),
    (2, '11:22:33:44:55:66', 0),  # an earlier link's AirPods
    (0, 'AA:BB:CC:DD:EE:FF', 0),  # no link
])
def test_the_headset_is_the_last_link_s(fw, pairs, linked, paired, airpods):
    assert start(fw, 'AA:BB:CC:DD:EE:FF', [(paired, 'AirPods')], linked=linked).airpods == airpods


def test_a_missing_pair_entry_is_passed_over(fw, pairs):
    assert start(fw, 'AA:BB:CC:DD:EE:FF', [None, ('AA:BB:CC:DD:EE:FF', 'AirPods')]).airpods == 1


def test_no_pair_list_is_asked_nothing(fw, pairs):
    assert start(fw, 'AA:BB:CC:DD:EE:FF', []).airpods == 0 and fw.calls('fw_deque_size') == []


def test_a_start_clears_the_last_link_s_state(fw, pairs):
    state = hs(fw)
    state.report, state.head, state.tail, state.known, state.paused = 7, 3, 2, 1, 1
    state = start(fw, 'AA:BB:CC:DD:EE:FF', [])
    assert (state.report, state.head, state.tail, state.known, state.paused) == (0, 0, 0, 0, 0)


# The worker, over a simulated kernel numbered as the Q2's MIPS headers number it (asm/fcntl.h, asm/socket.h,
# asm/ioctl.h).

AAP, INPUT = 10, 11
AF_BLUETOOTH, SOCK_SEQPACKET, BTPROTO_L2CAP = 31, 5, 0
F_SETFL, O_NONBLOCK, O_CLOEXEC = 4, 0x80, 0x80000
SOL_SOCKET, SO_ERROR, MSG_DONTWAIT = 0xffff, 0x1007, 0x40
IOC_SIZE = 0x1fff << 16  # an ioctl request's size field: 13 bits on MIPS


def EVIOCGNAME(size):
    """_IOC(_IOC_READ, 'E', 0x06, size): _IOC_READ is 2 on MIPS."""
    return 2 << 29 | size << 16 | ord('E') << 8 | 0x06


FD_SETSIZE = 1024
EAR = bytes([4, 0, 4, 0, 6, 0, 0, 0])  # an ear report: both buds in
OTHER = bytes([4, 0, 4, 0, 0x17, 0, 1, 2, 3])  # another report


class Kernel:
    """The worker's kernel, as select(2), sockets and evdev behave. AACP packets and input event batches wait to be
    read (None: the socket closes, the device goes) once there's a connection. Without `l2cap` no socket can be made;
    a connect returns `connect` (-1: in progress) and completes `connected` ms after it starts (None: never), refused
    with errno `refused` if given. `bad` descriptors fail select until closed, and the first `errors` selects fail
    outright. Descriptors are `aap` and `input` (a list: one for each open, the last again). usleep and select's
    timeouts move a clock. When `passes` waits find nothing, the link's generation moves on, so the worker ends;
    `drop`, (call, n), moves it on at the nth recv, read or wait for the connect instead, as the UI loop would. A call
    on a descriptor the worker doesn't hold is `misused`."""
    def __init__(self, fw, packets=(), batches=(), device=3, name=b'AirPods Pro (AVRCP)', l2cap=True, connect=0,
                 connected=0, refused=0, passes=8, fcntl=0, errors=0, bad=(), aap=AAP, input=INPUT, drop=None):
        self.fw, self.packets, self.batches, self.device, self.name = fw, list(packets), list(batches), device, name
        self.l2cap, self.connect_result, self.connected, self.refused = l2cap, connect, connected, refused
        self.passes = passes
        self.fcntl_result, self.errors, self.bad, self.drop = fcntl, errors, set(bad), drop
        self.numbers = {'aacp': aap if isinstance(aap, list) else [aap],
                        'input': input if isinstance(input, list) else [input]}
        self.fds, self.clock, self.connect_at, self.nonblocking, self.error_read = {}, 0.0, None, False, False
        self.sent, self.delivered, self.closed, self.opened, self.open_flags = [], 0, [], [], []
        self.sockets, self.recvs, self.events, self.waits, self.slept, self.queued, self.misused = [], [], [], [], [], [], []
        for call in ('socket', 'fcntl', 'connect', 'getsockopt', 'send', 'recv', 'open', 'ioctl', 'read', 'close',
                     'select', 'usleep'):
            fw.mock(f'fw_{call}', getattr(self, call))

    def run(self, airpods=1):
        """The worker of link generation 5, to its end: it may touch only the descriptors it holds, and leaves none
        open."""
        state = hs(self.fw)
        state.airpods, state.running, state.generation = airpods, 1, 5
        state.address[:] = [31, 0, 1, 16, 1, 2, 3, 4, 5, 6, 0, 0, 0, 0]
        assert self.fw.fn('headset__headset_worker', C.c_void_p, C.c_void_p)(5) is None
        assert self.misused == [] and self.fds == {} and state.running == 0
        return state

    def give(self, kind):
        numbers = self.numbers[kind]
        fd = numbers.pop(0) if len(numbers) > 1 else numbers[0]
        while fd in self.fds:  # one the worker still holds: the next free one
            fd += 1
        self.fds[fd] = kind
        return fd

    def holds(self, call, fd, kind):
        if self.fds.get(fd) == kind:
            return True
        self.misused.append((call, fd))
        return False

    def moves_on(self, call):
        if self.drop and self.drop[0] == call:
            self.drop = (call, self.drop[1] - 1)
            if not self.drop[1]:
                hs(self.fw).generation += 1

    def idle(self):
        self.passes -= 1
        if self.passes <= 0:
            hs(self.fw).generation += 1

    def socket(self, domain, kind, protocol, *_):
        self.events.append('socket')
        self.sockets.append((domain, kind, protocol))
        if not self.l2cap or (domain, kind, protocol) != (AF_BLUETOOTH, SOCK_SEQPACKET, BTPROTO_L2CAP):
            return -1  # nothing else here
        self.connect_at, self.nonblocking, self.error_read = None, False, False
        return self.give('aacp')

    def fcntl(self, fd, cmd, arg, *_):
        if fd not in self.fds:
            self.misused.append(('fcntl', fd))
            return -1
        if self.fcntl_result:
            return self.fcntl_result
        if cmd == F_SETFL:
            self.nonblocking = bool(arg & O_NONBLOCK)
        return 0

    def connect(self, fd, address, n, *_):
        if not self.holds('connect', fd, 'aacp'):
            return -1
        self.sent.append(('connect', C.string_at(address, n)))
        if not self.nonblocking:
            self.misused.append(('a connect that blocks', fd))
        self.connect_at = self.clock
        return self.connect_result

    def done(self):
        """Whether the connect has completed, made or refused."""
        if self.connect_at is None:
            return False
        if self.connect_result == 0:
            return True
        return self.connected is not None and self.clock >= self.connect_at + self.connected

    def established(self):
        return self.done() and not self.refused

    def getsockopt(self, fd, level, name, out, size, *_):
        if not self.holds('getsockopt', fd, 'aacp') or (level, name) != (SOL_SOCKET, SO_ERROR):
            return -1
        C.c_int.from_address(out).value = self.refused if self.done() and not self.error_read else 0
        self.error_read |= self.done()  # SO_ERROR reads once
        return 0

    def send(self, fd, data, n, flags, *_):
        if not self.holds('send', fd, 'aacp'):
            return -1
        self.sent.append((C.string_at(data, n), flags))
        if not self.established() or flags & ~MSG_DONTWAIT:
            return -1
        self.delivered += 1
        return n

    def recv(self, fd, buf, n, flags, *_):
        if not self.holds('recv', fd, 'aacp'):
            return -1
        self.recvs.append(flags)
        self.moves_on('recv')
        if flags & ~MSG_DONTWAIT or not self.established() or not self.packets:
            return -1  # EAGAIN: drained; or not connected
        packet = self.packets.pop(0)
        if packet is None:
            return 0  # the socket closed
        packet = packet[:n]  # a longer one is cut to the buffer
        C.memmove(buf, packet, len(packet))
        return len(packet)

    def open(self, path, flags, *_):
        path = C.string_at(path).decode()
        self.opened.append(path)
        self.open_flags.append(flags)
        if path == '/dev/input/event0':
            self.events.append('scan')
        if self.device is None or path != f'/dev/input/event{self.device}':
            return -1
        return self.give('input')

    def ioctl(self, fd, request, out, *_):
        """evdev's EVIOCGNAME(len), whatever the len: str_to_user copies the name and its NUL, cut to len (a longer
        name arrives without its NUL), and returns the bytes copied."""
        if not self.holds('ioctl', fd, 'input') or request & ~IOC_SIZE != EVIOCGNAME(0):
            return -1  # no other request here
        name = (self.name + b'\0')[:(request & IOC_SIZE) >> 16]
        C.memmove(out, name, len(name))
        return len(name)

    def read(self, fd, buf, n, *_):
        if not self.holds('read', fd, 'input'):
            return -1
        self.moves_on('read')
        if not self.batches or n < 16:
            return -1  # EAGAIN, or EINVAL for room for less than an event
        batch = self.batches.pop(0)
        if batch is None:
            return 0  # the device went
        if len(batch) > n // 16:  # as many whole events as fit; the rest wait
            self.batches.insert(0, batch[n // 16:])
            batch = batch[:n // 16]
        data = b''.join(struct.pack('<IIHHi', 0, 0, *event) for event in batch)
        C.memmove(buf, data, len(data))
        return len(data)

    def close(self, fd, *_):
        if self.fds.pop(fd, None) is None:
            self.misused.append(('close', fd))
            return -1
        self.closed.append(fd)
        self.bad.discard(fd)
        return 0

    def readable(self, fd):
        kind = self.fds.get(fd)
        return bool(self.packets) if kind == 'aacp' else bool(self.batches) if kind == 'input' else False

    def writable(self, fd, timeout):
        """A socket is writable once its connect completes, before the wait or within it."""
        if self.fds.get(fd) != 'aacp' or self.connect_at is None:
            return False
        if self.connect_result == 0:
            return True
        if self.connected is None or self.clock + timeout < self.connect_at + self.connected:
            return False
        self.clock = max(self.clock, self.connect_at + self.connected)
        return True

    def select(self, n, r, w, e, tv, *_):
        timeout = C.c_long.from_address(tv).value * 1000 + C.c_long.from_address(tv + 8).value / 1000
        sets = [(C.c_uint * (FD_SETSIZE // 32)).from_address(s) if s else None for s in (r, w)]
        asked = [[fd for fd in range(FD_SETSIZE) if s and s[fd // 32] >> fd % 32 & 1] for s in sets]
        self.waits.append((n, *asked, timeout))
        self.queued.append(len(self.packets))
        if r:
            self.events.append('select')
        else:
            self.moves_on('wait')
        if n > FD_SETSIZE:
            self.misused.append(('select', n))
        self.misused += [('select', fd) for fds in asked for fd in fds if fd < n and fd not in self.fds]
        if self.errors:
            self.errors -= 1
            return -1
        if self.bad & {fd for fds in asked for fd in fds if fd < n}:
            return -1  # EBADF
        ready = [[fd for fd in asked[0] if fd < n and self.readable(fd)],
                 [fd for fd in asked[1] if fd < n and self.writable(fd, timeout)]]
        for s, fds, keep in zip(sets, asked, ready):
            for fd in set(fds) - set(keep):
                if s is not None:
                    s[fd // 32] &= ~(1 << fd % 32)
        if ready[0] or ready[1]:
            return len(ready[0]) + len(ready[1])
        self.clock += timeout
        if r:
            self.idle()
        return 0

    def usleep(self, us, *_):
        self.events.append('sleep')
        self.slept.append(us)
        self.clock += us / 1000
        self.idle()


def test_the_worker_greets_airpods(fw):
    kernel = Kernel(fw)
    kernel.run()
    assert kernel.sockets == [(AF_BLUETOOTH, SOCK_SEQPACKET, BTPROTO_L2CAP)]
    assert kernel.sent[0] == ('connect', bytes([31, 0, 1, 16, 1, 2, 3, 4, 5, 6, 0, 0, 0, 0]))
    hello, features, notify = kernel.sent[1:]
    assert hello[0] == bytes([0, 0, 4, 0, 1, 0, 2, 0]) + bytes(8)
    assert features[0][:7] == bytes([4, 0, 4, 0, 0x4d, 0, 0xd7]) and len(features[0]) == 14
    assert notify[0] == bytes([4, 0, 4, 0, 0xf, 0, 255, 255, 255, 255])
    assert {flags for _, flags in kernel.sent[1:]} == {MSG_DONTWAIT} and kernel.delivered == 3  # nonblocking sends
    assert sorted(kernel.closed) == [AAP, INPUT]


@pytest.mark.parametrize('mode', [1, 2, 3, 4])
def test_the_worker_sends_a_pick_once_on_the_existing_socket(fw, mode):
    class Pick(Kernel):
        def idle(self):
            if self.passes == 2:
                fw.fn('headset_listen', None, C.c_int)(mode)
            super().idle()
    state = hs(fw)
    state.linked, state.worker_generation = 1, 5
    kernel = Pick(fw, packets=[mode_packet(2)], passes=2)
    kernel.run()
    assert kernel.sent[4:] == [(mode_packet(mode), MSG_DONTWAIT)] and state.pods[0] == 2


@pytest.mark.parametrize('linked, airpods, worker', [(0, 1, 5), (1, 0, 5), (1, 1, 4)])
def test_mode_picks_require_a_matching_airpods_worker(fw, linked, airpods, worker):
    state = hs(fw)
    state.generation, state.worker_generation = 5, worker
    state.linked, state.airpods = linked, airpods
    fw.fn('headset_listen', None, C.c_int)(2)
    assert state.request == 0


@pytest.mark.parametrize('invalid', [0, 5])
def test_an_invalid_mode_cannot_replace_the_pick_waiting_for_the_worker(fw, invalid):
    state = hs(fw)
    state.linked, state.worker_generation = 1, 5
    pick = fw.fn('headset_listen', None, C.c_int)
    class Pick(Kernel):
        def idle(self):
            if self.passes == 2:
                pick(3)
                pick(invalid)
            super().idle()
    kernel = Pick(fw, packets=[mode_packet(1)], passes=2)
    kernel.run()
    assert kernel.sent[4:] == [(mode_packet(3), MSG_DONTWAIT)]
    assert state.pods[0] == 1  # sending a pick isn't the headset confirming it


def test_a_partial_airpods_update_preserves_the_last_good_readings(fw):
    state = Kernel(fw, packets=[mode_packet(4), BATTERY]).run()
    assert list(state.pods) == [4, 100, 101, 18]  # left, right and case are level + 1
    assert parse(fw, BATTERY[:6] + b'\x00') == 0  # a header with no readings
    # An unrelated report can have exactly the right length. Neither it nor a bad
    # second record may publish even the first battery in the packet.
    for offset, value in ((4, 3), (6, 12), (8, 1), (9, 1)):
        packet = bytearray(mode_packet(1))
        packet[offset] = value
        assert parse(fw, packet) == 0
        assert state.pods[0] == 4
    for offset, value in ((4, 5), (6, 2), (12, 7), (13, 0), (15, 3)):
        packet = bytearray(BATTERY)
        packet[9] = 20
        packet[offset] = value
        assert parse(fw, packet) == 0
        assert list(state.pods) == [4, 100, 101, 18]
    assert parse(fw, BATTERY[:6] + b'\x04' + BATTERY[7:] + BATTERY[-5:]) == 0
    # Unknown on the right clears just that reading. The next stem report still applies.
    assert parse(fw, bytes.fromhex('04 00 04 00 04 00 01 02 01 32 00 01')) == 1
    assert parse(fw, mode_packet(1)) == 1
    assert list(state.pods) == [1, 100, 0, 18]


def test_a_connect_still_under_way_half_a_second_in_is_waited_for(fw):
    """A slow L2CAP connect, completing well inside the pass's second (docs/internals.md), is used: the first wait
    finding it still under way doesn't give it up."""
    kernel = Kernel(fw, connect=-1, connected=500)
    kernel.run()
    assert len(kernel.sockets) == 1 and kernel.delivered == 3


def test_a_connect_completing_as_the_second_ends_is_still_used(fw):
    kernel = Kernel(fw, connect=-1, connected=1000)
    kernel.run()
    assert len(kernel.sockets) == 1 and kernel.delivered == 3


def test_a_connect_that_never_completes_is_given_up_within_a_second(fw):
    kernel = Kernel(fw, connect=-1, connected=None, passes=4)
    kernel.run()
    assert 0 < sum(timeout for n, r, w, timeout in kernel.waits if w) <= 1000
    assert [s for s in kernel.sent if s[0] != 'connect'] == [] and AAP in kernel.closed


def test_a_link_that_drops_during_the_connect_ends_its_wait(fw):
    kernel = Kernel(fw, connect=-1, connected=None, drop=('wait', 1))
    kernel.run()
    assert len([w for n, r, w, timeout in kernel.waits if w]) == 1 and kernel.sent[1:] == []


def test_a_refused_connect_sends_nothing(fw):
    kernel = Kernel(fw, connect=-1, refused=111)
    kernel.run()
    assert [s for s in kernel.sent if s[0] != 'connect'] == [] and AAP in kernel.closed


def test_a_socket_that_won_t_go_nonblocking_is_closed_unused(fw):
    kernel = Kernel(fw, fcntl=-1)
    kernel.run()
    assert kernel.sent == [] and AAP in kernel.closed


@pytest.mark.parametrize('kernel, wakes', [
    (dict(batches=[[(1, NEXT, 1)]]), True),  # a key press
    (dict(batches=[[(1, NEXT, 0)]]), False),  # its release queues nothing
    (dict(packets=[EAR]), True),  # a new ear report
    (dict(packets=[OTHER]), False)])  # AirPods' other reports
def test_the_worker_ends_the_ui_loops_idle_for_a_key_or_a_new_ear_report(fw, kernel, wakes):
    Kernel(fw, **kernel).run()
    assert C.c_int.in_dll(fw.lib, 'headset__hs_woke').value == wakes
    idles = len(fw.calls('sleep_ms'))
    fw.fn('loop_wait', None, C.c_uint)(25)  # the UI loop's next idle (playback.c)
    assert len(fw.calls('sleep_ms')) - idles == (not wakes)


def test_the_worker_drains_every_report_in_one_pass_and_keeps_the_last_ear_one(fw):
    kernel = Kernel(fw, packets=[OTHER, bytes([4, 0, 4, 0, 6, 0, 1, 0]), OTHER, EAR, OTHER])
    assert kernel.run().report == 4 | 3
    assert kernel.queued[:2] == [5, 0] and set(kernel.recvs) == {MSG_DONTWAIT}  # all read before the next select


def test_a_one_byte_packet_neither_closes_the_socket_nor_ends_the_drain(fw):
    kernel = Kernel(fw, packets=[b'\x04', EAR])
    assert kernel.run().report == 4 | 3
    assert kernel.queued[:2] == [2, 0] and kernel.closed.count(AAP) == 1  # read in one pass; closed at the end


def test_a_pass_reads_64_reports_the_last_included(fw):
    assert Kernel(fw, packets=[OTHER] * 63 + [EAR]).run().report == 4 | 3


def test_a_65th_report_is_left_for_the_next_pass(fw):
    kernel = Kernel(fw, packets=[OTHER] * 64 + [EAR])
    assert kernel.run().report == 4 | 3
    assert kernel.queued[:3] == [65, 1, 0]


@pytest.mark.parametrize('drop_at', [1, 2])
def test_a_stale_worker_publishes_no_more_reports(fw, drop_at):
    """The link drops as the worker drains the socket: what it reads after is no longer the link's."""
    assert Kernel(fw, packets=[OTHER, EAR], drop=('recv', drop_at)).run().report == 0


def test_a_closed_socket_is_closed_and_tried_again(fw):
    kernel = Kernel(fw, packets=[None], passes=12)
    kernel.run()
    assert kernel.closed.count(AAP) >= 2 and len(kernel.sockets) >= 2


def test_airpods_recover_from_eof_after_reports_while_pause_still_works(fw):
    """Only AACP drops. A pick racing the close belongs to the old socket, but AVRCP still controls playback."""
    player, state = Player(fw), hs(fw)
    flags(fw)
    state.linked, state.worker_generation = 1, 5
    listen = fw.fn('headset_listen', None, C.c_int)

    class Reconnect(Kernel):
        picked = False

        def recv(self, *args):
            n = super().recv(*args)
            if n == 0:
                listen(3)
                self.before = list(state.pods), state.request
                self.batches.append([(1, PAUSE, 1)])
            return n

        def idle(self):
            if not self.packets and len(self.sockets) == 1:
                poll(fw, player)
                self.during = list(state.pods), player.status
                self.packets.append(mode_packet(2))  # the new socket reports only the mode
            elif state.pods[0] == 2 and not self.packets and not self.picked:
                listen(1)
                self.picked = True
            super().idle()

    # The new socket can get descriptor zero, which must still accept a fresh pick.
    kernel = Reconnect(fw, packets=[mode_packet(4), BATTERY, None], aap=[AAP, 0])
    kernel.run()
    assert kernel.before == ([4, 100, 101, 18], 3)
    assert kernel.during == ([0, 0, 0, 0], PAUSED) and player.toggles() == 1
    assert kernel.closed.count(INPUT) == 1  # only at shutdown
    assert len(kernel.sockets) == 2 and list(state.pods) == [2, 0, 0, 0]
    assert [p for p, _ in kernel.sent if p[:7] == mode_packet(1)[:7]] == [mode_packet(1)]


def test_airpods_without_an_avrcp_device_still_report_their_ears(fw):
    assert Kernel(fw, device=None, packets=[EAR]).run().report == 4 | 3


def test_the_worker_queues_presses_only(fw):
    press, release, repeat = 1, 0, 2
    kernel = Kernel(fw, batches=[[(1, PLAYPAUSE, press), (1, PLAYPAUSE, release), (1, PLAYPAUSE, repeat),
                                  (4, 4, 0x9000c), (4, 4, 1), (1, NEXT, press)], [(0, 0, 0), (1, PREV, press)]])
    state = kernel.run()
    assert state.head == 3 and list(state.keys[:3]) == [PLAYPAUSE, NEXT, PREV]
    assert kernel.closed == [INPUT, AAP]  # at the end, the AACP socket undisturbed by the keys


def test_each_read_s_events_are_queued_once(fw):
    state = Kernel(fw, batches=[[(1, NEXT, 1), (1, PREV, 1)], [(1, PLAYPAUSE, 1)]]).run()
    assert state.head == 3 and list(state.keys[:3]) == [NEXT, PREV, PLAYPAUSE]


def test_the_worker_s_queue_holds_16(fw):
    assert Kernel(fw, batches=[[(1, NEXT, 1)] * 8, [(1, NEXT, 1)] * 8, [(1, PREV, 1)] * 8]).run().head == 16


def test_the_queue_takes_presses_after_the_ui_has_taken_some(fw):
    state = hs(fw)
    state.head = state.tail = 20  # 20 pressed and dispatched
    Kernel(fw, batches=[[(1, NEXT, 1)]]).run()
    assert state.head == 21 and state.keys[20 % 16] == NEXT


def test_presses_come_out_in_order_round_the_queue_s_end(fw):
    """The worker queues and the UI loop dispatches round the 16 slots."""
    player = Player(fw)
    state = hs(fw)
    state.head = state.tail = 14
    Kernel(fw, batches=[[(1, NEXT, 1), (1, PREV, 1), (1, NEXT, 1), (1, PREV, 1)]]).run(airpods=0)
    flags(fw)
    state.linked, state.running, state.worker_generation = 1, 1, state.generation  # the link and its worker
    poll(fw, player)
    assert [n for n, _ in fw.calls() if n in ('player_next_music', 'player_prev_music')] == \
        ['player_next_music', 'player_prev_music'] * 2


def test_a_stale_worker_queues_no_more_keys(fw):
    assert Kernel(fw, batches=[[(1, NEXT, 1)]], drop=('read', 1)).run().head == 0


def test_the_worker_finds_the_avrcp_device_by_name(fw):
    kernel = Kernel(fw, device=6, batches=[[(1, NEXT, 1)]])
    state = kernel.run()
    assert kernel.opened[:7] == [f'/dev/input/event{i}' for i in range(7)] and state.head == 1
    assert set(kernel.open_flags) == {O_NONBLOCK | O_CLOEXEC}  # read-only (0), nonblocking, not for a child


def test_a_scan_opens_each_node_in_turn_up_to_its_last(fw):
    """The scan's own bound, whatever it is (evdev numbers nodes past event31 too): event0 upwards, each node once,
    and a device at the last node it opens is found."""
    kernel = Kernel(fw, device=None, passes=1)
    kernel.run(airpods=0)
    last = len(kernel.opened) - 1
    assert last > 0 and kernel.opened == [f'/dev/input/event{i}' for i in range(last + 1)]
    assert Kernel(fw, device=last, batches=[[(1, NEXT, 1)]]).run(airpods=0).head == 1


def test_a_device_name_is_read_to_its_63rd_character(fw):
    name = b'x' * 56 + b'(AVRCP)'  # 63 characters, then EVIOCGNAME(64)'s NUL
    assert Kernel(fw, name=name, batches=[[(1, NEXT, 1)]]).run(airpods=0).head == 1


@pytest.mark.parametrize('length', [64, 79])
def test_a_device_name_past_63_characters_still_ends_in_avrcp(fw, length):
    """One character past what a 64-byte read holds with its NUL, and uinput's longest (UINPUT_MAX_NAME_SIZE 80, its
    NUL included)."""
    name = b'x' * (length - 8) + b' (AVRCP)'
    assert Kernel(fw, name=name, batches=[[(1, NEXT, 1)]]).run(airpods=0).head == 1


@pytest.mark.parametrize('device', [3, 31])
def test_a_device_by_another_name_isn_t_it(fw, device):
    kernel = Kernel(fw, device=device, name=b'gpio-keys', batches=[[(1, NEXT, 1)]])
    state = kernel.run(airpods=0)
    assert state.head == 0 and INPUT in kernel.closed


def test_without_airpods_no_socket(fw):
    kernel = Kernel(fw)
    kernel.run(airpods=0)
    assert kernel.sockets == []


def test_without_l2cap_the_keys_still_work_and_aacp_is_tried_again(fw):
    kernel = Kernel(fw, l2cap=False, batches=[[(1, NEXT, 1)]], passes=7)
    assert kernel.run().head == 1 and len(kernel.sockets) == 2  # passes 0 and 5


def test_a_device_that_goes_is_closed_and_found_again(fw):
    kernel = Kernel(fw, batches=[None, [(1, NEXT, 1)]])
    state = kernel.run(airpods=0)
    assert kernel.closed.count(INPUT) >= 2 and state.head == 1


def test_a_failing_select_closes_what_failed_and_finds_them_again(fw):
    kernel = Kernel(fw, errors=3, batches=[[(1, NEXT, 1)]])
    state = kernel.run()
    assert kernel.closed[:2] == [AAP, INPUT]  # each taken alone: both bad
    assert kernel.opened.count('/dev/input/event3') >= 2 and state.head == 1


@pytest.mark.parametrize('fds', [(AAP, INPUT), (0, 1), (1, 0)])
@pytest.mark.parametrize('bad, airpods, device', [('input', 1, 3), ('aap', 1, 3), ('input', 0, 3), ('aap', 1, None)])
def test_a_descriptor_gone_bad_alone_is_the_one_closed_and_found_again(fw, bad, airpods, device, fds):
    """select fails for both when one goes bad: each is taken alone, and only the bad one is closed and opened again,
    though the other has nothing to read."""
    aap, input = fds
    gone = {'aap': aap, 'input': input}[bad]
    kernel = Kernel(fw, bad=[gone], device=device, aap=aap, input=input, passes=10,
                    packets=[EAR] if bad == 'aap' else [], batches=[[(1, NEXT, 1)]] if bad == 'input' else [])
    state = kernel.run(airpods=airpods)
    assert kernel.closed[0] == gone and kernel.closed.count(gone) == 2  # and again at the end
    good = [fd for fd, held in ((aap, airpods), (input, device is not None)) if held and fd != gone]
    assert all(kernel.closed.count(fd) == 1 for fd in good)  # at the end only
    assert state.report == (4 | 3 if bad == 'aap' else 0) and state.head == (1 if bad == 'input' else 0)


@pytest.mark.parametrize('aap, input', [(0, 1), (1, 0), (1023, 1000), (1000, 1023), (0, None), (31, None),
                                        (1000, None), (None, 0), (None, 31), (None, 1000)])
def test_any_descriptor_select_can_watch_works(fw, aap, input):
    """Descriptors 0 (stdin closed) to 1023, select's whole range, both or one alone."""
    kernel = Kernel(fw, connect=-1, connected=100, packets=[EAR], batches=[[(1, NEXT, 1)]],
                    aap=AAP if aap is None else aap, input=INPUT if input is None else input,
                    device=None if input is None else 3)
    state = kernel.run(airpods=int(aap is not None))
    assert state.report == (0 if aap is None else 4 | 3) and state.head == (0 if input is None else 1)


@pytest.mark.parametrize('which', ['aap', 'input'])
def test_a_descriptor_past_select_s_reach_is_closed_and_opened_again(fw, which):
    """select watches descriptors under FD_SETSIZE: one at it is closed, never watched (its bit would land past the
    set), and the next open comes back lower."""
    kernel = Kernel(fw, packets=[EAR], batches=[[(1, NEXT, 1)]], passes=10,
                    **{which: [FD_SETSIZE, {'aap': AAP, 'input': INPUT}[which]]})
    state = kernel.run(airpods=int(which == 'aap'))
    assert FD_SETSIZE in kernel.closed and (state.report if which == 'aap' else state.head)


def test_a_quiet_link_wakes_once_a_second(fw):
    """docs/internals.md: one select over both descriptors, up to 1 s a pass."""
    kernel = Kernel(fw, passes=5)
    kernel.run()
    assert [(r, w, timeout) for n, r, w, timeout in kernel.waits] == [([AAP, INPUT], [], 1000)] * 5
    assert all(max(AAP, INPUT) < n <= FD_SETSIZE for n, *_ in kernel.waits)  # any nfds that covers both


def per_pass(events, end):
    """The worker's events a pass at a time, in no order within a pass: each pass ends at its `end` (its sleep, or its
    select)."""
    passes: list[list[str]] = [[]]
    for event in events:
        if event == end:
            passes.append([])
        else:
            passes[-1].append(event)
    if not passes[-1]:
        passes.pop()  # the last pass ended; anything after it stays, as a pass of its own
    return [sorted(p) for p in passes]


def test_with_nothing_held_a_pass_sleeps_a_second_and_retries_on_schedule(fw):
    """docs/internals.md: the AVRCP input is looked for each pass for the first 10, then every 2nd; AACP every 5th."""
    kernel = Kernel(fw, connect=-1, refused=111, device=None, passes=15)
    kernel.run()
    want = [sorted(['socket'] * (t % 5 == 0) + ['scan'] * (t < 10 or t % 2 == 0)) for t in range(15)]
    assert per_pass(kernel.events, 'sleep') == want and kernel.slept == [1000000] * 15


def test_with_airpods_up_the_input_is_looked_for_on_schedule(fw):
    kernel = Kernel(fw, device=None, passes=15)
    kernel.run()
    want = [sorted(['socket'] * (t == 0) + ['scan'] * (t < 10 or t % 2 == 0)) for t in range(15)]
    assert per_pass(kernel.events, 'select') == want


def test_a_pass_whose_select_fails_counts_towards_the_schedule(fw):
    kernel = Kernel(fw, connect=-1, refused=111, bad=[INPUT], passes=7)
    kernel.run()
    assert len(kernel.sockets) == 2  # passes 0 and 5


def test_a_stale_worker_ends_at_once(fw):
    kernel = Kernel(fw)
    state = hs(fw)
    state.generation, state.running = 6, 1
    assert fw.fn('headset__headset_worker', C.c_void_p, C.c_void_p)(5) is None
    assert state.running == 0 and kernel.opened == [] and kernel.sockets == [] and kernel.misused == []


# The Bluetooth link list.

def links(fw, *items):
    """getBtLinkItem's (status, MAC) by index."""
    fw.mock('getBtLinkSize', lambda *_: len(items))
    def item(i, status, mac, *_):
        C.c_int.from_address(status).value = items[i][0]
        C.memmove(mac, items[i][1].encode() + b'\0', len(items[i][1]) + 1)
        return 0
    fw.mock('getBtLinkItem', item)


@pytest.mark.parametrize('items, paired, result, auto', [
    ([], 1, 1, None), ([(4, '11:22:33:44:55:66')], 1, 1, None), ([], 0, 0, None),
    ([(3, '11:22:33:44:55:66')], 1, 0, None),  # an incoming link is up: auto-link would append after it
    ([(3, '11:22:33:44:55:66'), (5, 'AA:BB:CC:DD:EE:FF')], 1, 0, None),
    ([], 1, 1, '1'), ([], 1, 0, '0'),  # Auto Reconnect off: no auto-link
])
def test_autolink_only_when_nothing_is_connected(fw, items, paired, result, auto):
    Config(fw, **({'BTAUTO': auto} if auto else {}))
    links(fw, *items)
    fw.mock('checkPairDev', lambda *_: paired)
    assert fw.fn('headset_bt_autolink', C.c_int, C.c_char_p)(b'AA:BB:CC:DD:EE:FF') == result


@pytest.mark.parametrize('items, key', [
    ([(3, '1A:2B:3C:4D:5E:6F')], b'BTV1A2B3C4D5E6F'),
    ([(5, 'AA:BB:CC:DD:EE:FF'), (3, '1A:2B:3C:4D:5E:6F')], b'BTV1A2B3C4D5E6F'),  # the connected link among the links,
    ([(3, '1A:2B:3C:4D:5E:6F'), (5, 'AA:BB:CC:DD:EE:FF')], b'BTV1A2B3C4D5E6F'),  # wherever it is in the list
    ([], b''), ([(4, '1A:2B:3C:4D:5E:6F')], b''), ([(5, '1A:2B:3C:4D:5E:6F')], b''),  # none connected
    ([(3, '1A:2B:3C:4D:5E')], b''), ([(3, '1A:2B:3C:4D:5E:6F:')], b''), ([(3, '')], b'')])  # connected, no whole address
def test_a_bluetooth_device_s_volume_key_is_btv_and_its_address_s_twelve_digits(fw, items, key):
    """bt_volume.c keeps a level for each device under this key: BTV, then the connected link's address without its
    colons. No key with none connected or an address that is not 17 characters; fifteen characters and their NUL are
    all it writes."""
    links(fw, *items)
    out = C.create_string_buffer(b'x' * 31)
    fw.fn('headset_volume_key', None, C.c_char_p)(out)
    assert out.value == key and out.raw[len(key) + 1:] == b'x' * (30 - len(key)) + b'\0'


@pytest.mark.parametrize('receive, services', [
    (None, [0, 1, 2, 3]),  # no key: Receive Audio on, stock's answer
    ('1', [0, 1, 2, 3]),
    ('0', [0, 0, 2, 2]),  # sends only: neither; plays and sends: plays, so the Q2 sends
])
def test_receive_audio_off_makes_a_two_way_device_one_the_q2_sends_to(fw, receive, services):
    Config(fw, **({'BTRECEIVE': receive} if receive else {}))
    asked: list[bytes] = []
    fw.mock('getBtService', lambda mac, *_: asked.append(C.string_at(mac)) or len(asked) - 1)
    assert [fw.fn('headset_bt_service', C.c_int, C.c_char_p)(b'AA:BB:CC:DD:EE:FF') for _ in range(4)] == services
    assert asked == [b'AA:BB:CC:DD:EE:FF'] * 4  # getBtService answers 0, 1, 2, 3 in turn


PHONE = 'AA:BB:CC:DD:EE:FF'
RECEIVER = b'bluetoothrecv_page'


@pytest.fixture
def incoming(fw, mcl):
    """Stock has settled on receiving A2DP. The timer opens the page at 1, its init stops playback and sets 2."""
    Config(fw)
    flags(fw, receiving=1)
    links(fw, (3, PHONE))
    mcl.type = 1
    player, opened = Player(fw), []
    flag = fw.var('bt__recv_pageflag', C.c_ubyte)
    def enter(page, *_):
        opened.append(C.string_at(page))
        player.status, flag.value = STOPPED, 2
        return 23
    fw.mock('navigator_to', enter)
    timer = fw.fn('headset_bt_receive', C.c_int, C.c_char_p)
    return player, flag, opened, lambda: timer(RECEIVER)


@pytest.mark.parametrize('kind, answer', [(1, 10), (0xf001, 10), (1, 4), (0xf001, 0), (1, -1)])
def test_only_accept_lets_the_receiver_stop_local_music(fw, mcl, st, incoming, kind, answer):
    player, flag, opened, timer = incoming
    mcl.type = kind
    asked = []
    def confirm(name, prompt, *_):
        asked.append((C.string_at(name), C.string_at(prompt + 8), st('confirm_verb', C.c_char_p).value,
                      flag.value, player.status, list(opened)))
        return answer
    fw.mock('navigator_to_with_context', confirm)
    assert timer() == (23 if answer == 10 else 0)
    if answer != 10:
        assert flag.value == 0
        flag.value = 1  # stock reporting the same link again must not ask twice
    assert timer() == 0
    assert asked == [(b'dialog/confirminfo_dialog', b'Receive Bluetooth audio?', b'Accept', 0, PLAYING, [])]
    assert (opened, player.status, flag.value) == (([RECEIVER], STOPPED, 2) if answer == 10 else ([], PLAYING, 0))
    assert player.toggles() == 0


@pytest.mark.parametrize('status, kind, app', [(PAUSED, 1, False), (STOPPED, 1, False),
                                               (PLAYING, 0xf1, False), (PLAYING, 1, True)])
def test_receiving_without_active_local_music_keeps_the_stock_path(fw, mcl, incoming, status, kind, app):
    player, flag, opened, timer = incoming
    player.status, mcl.type = status, kind
    if app:
        source(fw)
    assert timer() == 23 and opened == [RECEIVER] and flag.value == 2
    assert not fw.calls('navigator_to_with_context')


@pytest.mark.parametrize('state', ['disabled', 'gone', 'incomplete'])
def test_a_stale_request_cannot_interrupt_a_song(fw, incoming, state):
    player, flag, opened, timer = incoming
    if state == 'disabled':
        Config(fw, BTRECEIVE='0')
    elif state == 'gone':
        links(fw, (4, PHONE))
    else:
        links(fw, (3, 'AA:BB'))
    assert timer() == 0 and flag.value == 0 and not fw.calls('navigator_to_with_context')
    assert not opened and player.status == PLAYING


@pytest.mark.parametrize('change', ['disconnect', 'replacement', 'reconnect', 'usb', 'airplay', 'new request'])
def test_accept_is_for_the_link_that_asked(fw, incoming, change):
    player, flag, opened, timer = incoming
    asked = []
    def confirm(*_):
        asked.append(flag.value)
        if change == 'disconnect':
            flags(fw, link=0)
        elif change == 'replacement':
            links(fw, (3, '11:22:33:44:55:66'))
        elif change == 'reconnect':  # even the same MAC, judged afresh
            fw.fn('headset_bt_service', C.c_int, C.c_char_p)(PHONE.encode())
        elif change == 'usb':
            fw.var('g_usblink_status', C.c_ubyte).value = 2
        elif change == 'airplay':
            fw.mock('airplayGetFlag', lambda *_: 2)
        elif len(asked) == 1:
            flag.value = 1
            timer()  # a fresh request in the modal loop waits for its own answer
        return 10
    fw.mock('navigator_to_with_context', confirm)
    assert timer() == 0 and opened == [] and player.status == PLAYING
    assert asked == [0] and flag.value == (change == 'new request')


def test_a_phone_waits_for_an_existing_confirmation(fw, incoming, st):
    player, flag, opened, timer = incoming
    top_window(fw, 'confirminfo_dialog')
    assert timer() == 0 and flag.value == 1 and not fw.calls('navigator_to_with_context')
    top_window(fw, 'volume_dialog')
    st('confirm_verb', C.c_char_p).value = b'Delete'
    assert timer() == 0 and flag.value == 1 and not fw.calls('navigator_to_with_context')
    st('confirm_verb', C.c_char_p).value = None
    top_window(fw, 'playing_page')
    assert timer() == 0 and flag.value == 0 and len(fw.calls('navigator_to_with_context')) == 1
    assert opened == [] and player.status == PLAYING


def test_a_phone_dropping_during_a2dp_setup_is_not_a_headset_disconnect(fw, incoming):
    player, flag, _, _ = incoming
    started = threads(fw)
    direction = fw.var('fw_ctx_bt_a2dp_direction', C.c_int)
    flag.value, direction.value = 0, 2
    poll(fw, player)
    direction.value = 0
    flags(fw, link=0)
    poll(fw, player)
    assert not started and player.toggles() == 0


def test_bluetooth_settings_offer_the_button_test_only_for_a_headset(fw, incoming):
    from test_btmeta import bluetooth_page
    from test_nav_painters import bluetooth_options, click, row, switch
    _, flag, _, timer = incoming
    def rows():
        ui, win, view = bluetooth_page(fw)
        view = bluetooth_options(fw, ui, win, view)
        return ui, view
    fw.mock('navigator_to_with_context', lambda *_: 4)
    assert timer() == 0 and flag.value == 0
    ui, view = rows()
    assert not any(ui.text(c) == 'Headset Button Test' for c in view.walk())
    privacy = row(ui, view, 'Hide Track Info')
    assert switch(privacy) == 'switch_off'
    click(ui, privacy)
    assert switch(privacy) == 'switch_on'
    fw.mock('getBtService', lambda *_: 2)
    assert fw.fn('headset_bt_service', C.c_int, C.c_char_p)(b'11:22:33:44:55:66') == 2
    links(fw, (3, '11:22:33:44:55:66'))
    ui, view = rows()
    assert row(ui, view, 'Headset Button Test') and switch(row(ui, view, 'Hide Track Info')) == 'switch_off'


def test_a_declined_phone_is_not_an_output_for_volume_or_app_handover(fw, incoming, power):
    from test_nav_loop import hand_over
    from test_output_volume import Headset, bt_link
    _, flag, _, timer = incoming
    assert timer() == 0 and flag.value == 0
    bt_link(fw)  # codec ready, output still set to Bluetooth and Control Device Volume on
    headset = Headset(fw, 30)
    headset.btvol(40, 20)
    assert headset.gains == [(40, 20)]
    hand_over(fw)
    assert not fw.calls('fw_fork') and not fw.calls('btctl_transport_get_volume')
    assert not fw.calls('btctl_transport_set_volume') and power('ended').value == 1


def test_declining_a_phone_keeps_the_song_and_the_next_headset_works(fw, incoming):
    player, flag, opened, timer = incoming
    started = threads(fw)
    fw.mock('mclGetOutputWay', lambda *_: BLUETOOTH)
    service = fw.fn('headset_bt_service', C.c_int, C.c_char_p)
    fw.mock('getBtService', lambda *_: 3)
    assert service(PHONE.encode()) == 3  # a two-way device, direction not yet known
    flag.value = 0
    poll(fw, player)
    assert len(started) == 1
    flag.value = 1
    poll(fw, player)
    assert not hs(fw).linked and player.toggles() == 0
    hs(fw).running = 0  # the first worker has retired
    def decline(*_):
        poll(fw, player)
        return 4
    fw.mock('navigator_to_with_context', decline)
    assert timer() == 0 and not opened
    poll(fw, player)
    flags(fw, link=0)
    poll(fw, player)
    assert len(started) == 1 and player.status == PLAYING and player.toggles() == 0
    assert not fw.fn('headset_phone_link', C.c_int)()
    fw.mock('getBtService', lambda *_: 2)
    assert service(b'11:22:33:44:55:66') == 2
    flags(fw)
    poll(fw, player)
    assert len(started) == 2 and hs(fw).linked
    flags(fw, link=0)
    poll(fw, player)
    assert player.toggles() == 1 and player.status == PAUSED


def test_bt_init_registers_the_lists_and_callbacks_first(fw):
    fw.mock('btctl_create_daemon_thread', lambda *_: 23)
    assert fw.fn('headset_bt_init', C.c_int, C.c_void_p)(0x700) == 23
    order = [n for n, _ in fw.calls() if n.startswith(('init', 'btctl'))]
    assert order == ['initBluetoothParam', 'btctl_set_prompt_callback', 'btctl_device_status_callback',
                     'btctl_set_a2dp_callback', 'btctl_create_daemon_thread']
    assert fw.calls('btctl_create_daemon_thread')[0][1][0] == 0x700
    # stock's own prompt callback, and its A2DP one with the context openBluetooth gives it (0x4fe108)
    assert fw.calls('btctl_set_prompt_callback')[0][1][:2] == (0x4fd720, 0)
    a2dp = C.addressof(C.c_char.in_dll(fw.lib, 'btrecvA2dpFunc'))
    assert fw.calls('btctl_set_a2dp_callback')[0][1][:2] == (a2dp, 0x01020304)


def status_callback(fw):
    fw.fn('headset_status_register', None)()
    (fn, _, *_), = [a for _, a in fw.calls('btctl_device_status_callback')]
    return C.CFUNCTYPE(None, C.c_int, C.c_char_p, C.c_void_p, C.c_void_p)(fn)


@pytest.fixture
def stock_status():
    """x86-64 at stock's status callback logging its first three arguments, and BTLINKMAC's bytes; both put
    back after, as conftest's map outlives a load."""
    claim(STOCK_STATUS)
    claim(LINK_MAC)
    saved = C.string_at(STOCK_STATUS, 64), C.string_at(LINK_MAC, 32)
    log = (C.c_long * 3)()
    code = (b'\x48\xb8' + struct.pack('<Q', C.addressof(log)) + bytes.fromhex('488938 48897008 48895010') + b'\xc3')
    C.memmove(STOCK_STATUS, code, len(code))
    yield log
    C.memmove(STOCK_STATUS, saved[0], 64)
    C.memmove(LINK_MAC, saved[1], 32)


def waiting(fw, target='AA:BB:CC:DD:EE:FF', status=5, linked=0, paired=1, thread=1):
    """A link thread running (bt_connectstatus 1) whose last item is target, connecting (5); the link list's
    changes, read as they're made."""
    changes = []
    fw.mock('addBtLinkItem', lambda mac, status, *_: changes.append(('add', C.string_at(mac), status)))
    fw.mock('updateBtLinkStatus', lambda status, mac, *_: changes.append(('update', status, C.string_at(mac))))
    fw.var('fw_ctx_bt_connectstatus', C.c_int).value = thread
    C.memmove(LINK_MAC, target.encode() + b'\0', len(target) + 1)
    links(fw, (status, target))
    fw.mock('getBtLinkStatus', lambda *_: linked)
    fw.mock('checkPairDev', lambda *_: paired)
    return changes


def pair_dialog(fw):
    show = fw.fn('headset_pair_code', None, C.c_char_p, C.c_void_p)
    fw.mock('fw_g_idle_add_alone', lambda fn, data, *_: C.CFUNCTYPE(C.c_int, C.c_void_p)(fn)(data) or 1)

    def choice(page, ctx):
        before = len(fw.calls('fw_btctl_reply'))
        show(page, ctx)
        sent = fw.calls('fw_btctl_reply')[before:]
        if not sent:
            return 0
        (_, (kind, text, *_)), = sent
        assert kind == 5
        return {b'yes': 10, b'no': 4}[C.string_at(text)]

    return choice


@pytest.mark.parametrize('answer', [10, 4])
@pytest.mark.parametrize('event', ['retry', 'disconnect', 'queue failure'])
def test_only_the_current_pairing_request_can_receive_a_queued_choice(fw, stock_status, answer, event):
    status = status_callback(fw)
    car = b'11:22:33:44:55:66'
    status(3, car, None, None)
    publish = fw.fn('headset_pair_prompt', C.c_int, C.c_int, C.c_char_p)
    show = fw.fn('headset_pair_code', None, C.c_char_p, C.c_void_p)
    fw.mock('navigator_to_with_context', lambda *_: answer)
    queue = []
    fw.mock('fw_g_idle_add_alone', lambda fn, data, *_: queue.append((fn, data)) or 1)

    def choose():
        assert publish(5, b'012345') == 1
        fw.var('fw_ctx_promptinfo_bt', C.c_ubyte).value = 0
        show(b'dialog/confirminfo_dialog', 1)

    def dispatch():
        fn, data = queue.pop(0)
        assert C.CFUNCTYPE(C.c_int, C.c_void_p)(fn)(data) == 0

    if event == 'queue failure':
        fw.mock('fw_g_idle_add_alone', lambda *_: 0)
        choose()
        assert not fw.calls('fw_btctl_reply')
        return
    choose()
    assert len(queue) == 1 and not fw.calls('fw_btctl_reply')
    if event == 'disconnect':
        status(4, car, None, None)
        dispatch()
        status(3, car, None, None)
        choose()
    else:
        choose()  # identical digits, and the timer has already consumed the new pending byte
        dispatch()
    assert not fw.calls('fw_btctl_reply')
    dispatch()
    (_, (kind, text, *_)), = fw.calls('fw_btctl_reply')
    assert kind == 5 and C.string_at(text) == (b'yes' if answer == 10 else b'no')


def test_a_pairing_code_still_being_written_is_shown_once_the_request_is_whole(fw, stock_status):
    """The timer took the pending byte while the request was odd, its code still being written: the first call gives
    the byte back and shows nothing; the next, with the request whole, shows the dialog and answers the car."""
    status_callback(fw)(3, b'11:22:33:44:55:66', None, None)
    publish = fw.fn('headset_pair_prompt', C.c_int, C.c_int, C.c_char_p)
    show = fw.fn('headset_pair_code', None, C.c_char_p, C.c_void_p)
    fw.mock('navigator_to_with_context', lambda *_: 10)
    queue = []
    fw.mock('fw_g_idle_add_alone', lambda fn, data, *_: queue.append((fn, data)) or 1)
    request, pending = fw.var('headset__bt_pairing', C.c_uint), fw.var('fw_ctx_promptinfo_bt', C.c_ubyte)
    assert publish(5, b'012345') == 1
    request.value |= 1
    pending.value = 0
    show(b'dialog/confirminfo_dialog', 1)
    assert pending.value == 1 and not fw.calls('navigator_to_with_context') and not queue
    request.value &= ~1
    pending.value = 0
    show(b'dialog/confirminfo_dialog', 1)
    assert len(fw.calls('navigator_to_with_context')) == 1 and len(queue) == 1
    fn, data = queue.pop(0)
    assert C.CFUNCTYPE(C.c_int, C.c_void_p)(fn)(data) == 0
    (_, (kind, text, *_)), = fw.calls('fw_btctl_reply')
    assert kind == 5 and C.string_at(text) == b'yes'


def test_pair_code_cancels_only_its_own_disconnected_dialog_then_allows_a_retry(fw, st, stock_status):
    from test_nav_paint import World, ui_load
    world = World(fw)
    first = world.window('confirminfo_dialog', 'dialog')
    cover = world.window('confirminfo_dialog', 'dialog')
    status = status_callback(fw)
    publish = fw.fn('headset_pair_prompt', C.c_int, C.c_int, C.c_char_p)
    car, other = b'11:22:33:44:55:66', b'AA:BB:CC:DD:55:66'
    show = pair_dialog(fw)
    poll = fw.fn('headset_poll', None)
    pending = fw.var('fw_ctx_promptinfo_bt', C.c_ubyte)
    closed = []
    covered = []
    fw.mock('dialog_quit', lambda win, code, *_: closed.append((win, code)) or 0)

    def code():
        assert publish(5, b'123456') == 1
        assert pending.value == 1
        assert C.string_at(C.addressof(pending) + 4, 11) == struct.pack('<I', 5) + b'123456\0'
        pending.value = 0  # stock timer consumes the prompt before formatting

    def prompt(name, ctx, *_):
        world.top = first
        ui_load(fw, st, C.string_at(name), first)
        if ctx == 6:
            return 4
        if ctx == 5:
            status(4, car, None, None)
            return 10  # user accepts before the next UI poll
        if ctx == 4:
            assert publish(5, b'123456') == 1  # same digits again, without a disconnect
            poll()
            return 10
        if ctx == 2:
            status(4, other, None, None)
            poll()
            return 10
        status(4, other, None, None)
        poll()
        world.top = cover
        ui_load(fw, st, C.string_at(name), cover)
        status(4, car, None, None)
        if ctx == 3:
            status(3, car, None, None)
            publish(5, b'123456')
        poll()
        covered.append(len(closed))
        world.top = first
        poll()
        poll()
        return 4

    fw.mock('navigator_to_with_context', prompt)
    page = b'dialog/confirminfo_dialog'
    code()
    assert show(page, 2) == 10 and not closed  # no known requester
    status(3, car, None, None)
    code()
    status(3, other, None, None)  # another connection between the prompt and the timer
    assert show(page, 1) == 0 and closed == [(first, 4)]
    status(3, car, None, None)
    code()
    status(4, car, None, None)
    assert show(page, 2) == 0 and len(fw.calls('navigator_to_with_context')) == 2
    status(3, car, None, None)
    code()
    assert show(page, 3) == 0 and closed == [(first, 4)] * 2  # no reply to the retry
    assert covered == [0, 1] and pending.value == 1
    pending.value = 0
    assert show(page, 2) == 10 and len(closed) == 2
    code()
    assert show(page, 4) == 0 and closed == [(first, 4)] * 3
    pending.value = 0  # next stock timer pass consumes the new prompt
    assert show(page, 2) == 10 and len(closed) == 3
    code()
    assert show(page, 6) == 4 and len(closed) == 3  # manual Cancel still replies
    code()
    assert show(page, 5) == 0 and len(closed) == 3
    status(3, car, None, None)
    status(3, other, None, None)
    code()  # no way to tell which link requested it
    assert show(page, 2) == 10 and len(closed) == 3


@pytest.mark.parametrize('events,answer', [
    ('ABbB+b', 10),  # B reconnects while A stays. Neither can be inferred.
    ('ABa+b', 0),    # A leaves before the code. Only B remains.
    ('ABb+a', 0),
    ('AA+a', 0),     # duplicate connection
    ('ABaa+b', 0),   # a duplicate disconnect cannot clear B
    ('A+BCa', 0),    # overflow leaves the current owner intact
    ('A+aB', 0),     # reusing a slot cannot revive the previous code
    ('ABCbc+a', 10),  # a third concurrent link makes ownership uncertain
])
def test_pair_code_across_overlapping_links(fw, stock_status, events, answer):
    status = status_callback(fw)
    publish = fw.fn('headset_pair_prompt', C.c_int, C.c_int, C.c_char_p)
    show = pair_dialog(fw)
    fw.mock('navigator_to_with_context', lambda *_: 10)
    for event in events:
        if event == '+':
            assert publish(5, b'012345') == 1
            fw.var('fw_ctx_promptinfo_bt', C.c_ubyte).value = 0
        else:
            address = ':'.join([event.upper() * 2] * 6).encode()
            status(3 if event.isupper() else 4, address, None, None)
    assert show(b'dialog/confirminfo_dialog', 1) == answer
    assert len(fw.calls('navigator_to_with_context')) == int(answer == 10)


def test_a_paired_device_connecting_while_the_target_s_connect_runs_is_adopted(fw, stock_status):
    changes = waiting(fw)
    name = C.create_string_buffer(b'Speaker')
    status_callback(fw)(3, b'11:22:33:44:55:66', C.addressof(name), None)
    assert changes == [('add', b'11:22:33:44:55:66', 3), ('update', 4, b'AA:BB:CC:DD:EE:FF')]  # the wait's, now 4
    assert list(stock_status) == [0, 0, 0]  # stock never saw it
    fw.fn('loop_wait', None, C.c_uint)(1000)
    assert not fw.calls('sleep_ms')


@pytest.mark.parametrize('event, status, linked, paired, thread, target', [
    (2, 5, 0, 1, 1, 'AA:BB:CC:DD:EE:FF'),  # not a connect
    (3, 4, 0, 1, 1, 'AA:BB:CC:DD:EE:FF'),  # the target isn't connecting
    (3, 5, 1, 1, 1, 'AA:BB:CC:DD:EE:FF'),  # already listed
    (3, 5, 0, 0, 1, 'AA:BB:CC:DD:EE:FF'),  # not paired
    (3, 5, 0, 1, 2, 'AA:BB:CC:DD:EE:FF'),  # no link thread waits
    (3, 5, 0, 1, 1, '00:00:00:00:00:01'),  # the wait is for another link than BTLINKMAC
])
def test_any_other_status_is_stock_s(fw, stock_status, event, status, linked, paired, thread, target):
    changes = waiting(fw, status=status, linked=linked, paired=paired, thread=thread)
    if target != 'AA:BB:CC:DD:EE:FF':
        links(fw, (status, target))
    name = C.create_string_buffer(b'Speaker')
    status_callback(fw)(event, b'11:22:33:44:55:66', C.addressof(name), None)
    assert changes == [] and stock_status[0] == event and stock_status[2] == C.addressof(name)
    fw.fn('loop_wait', None, C.c_uint)(1000)
    assert not fw.calls('sleep_ms')


# EQ per Output's key.

def output_key(fw):
    mac = C.create_string_buffer(32)
    p = fw.fn('headset__eq_output_key', C.c_void_p, C.c_char_p)(mac)
    return C.string_at(p).decode() if p else None


@pytest.mark.parametrize('way, output, bal, po, want', [
    (2, 0, 0, 0, 'usb'),
    (0, 1, 1, 0, '4.4mm'), (0, 0, 0, 1, '3.5mm'), (0, 1, 1, 1, '4.4mm'), (0, 0, 1, 1, '3.5mm'),
    (0, 1, 0, 1, None), (0, 0, 1, 0, None),  # the output's jack is out: nothing to hear
])
def test_the_eq_output_is_what_plays(fw, way, output, bal, po, want):
    fw.mock('mclGetOutputWay', lambda *_: way)
    fw.var('g_headset_output', C.c_ubyte).value = output
    fw.var('g_bal_status', C.c_ubyte).value = bal
    fw.var('g_po_status', C.c_ubyte).value = po
    assert output_key(fw) == want


@pytest.mark.parametrize('way, output, bal, po, lineout, want', [
    (BLUETOOTH, 0, 0, 0, 0, 1),                     # Bluetooth: whatever the jacks say
    (USB, 1, 1, 1, 0, 0),                           # the USB DAC: never
    (HEADPHONE, 1, 1, 0, 0, 1), (HEADPHONE, 1, 0, 0, 0, 0),  # 4.4 mm, plugged in or out
    (HEADPHONE, 0, 0, 1, 0, 1), (HEADPHONE, 0, 1, 0, 0, 0),  # 3.5 mm, plugged in or out
    (HEADPHONE, 0, 0, 0, 0, 0),                     # no jack in
    (HEADPHONE, 0, 0, 1, 1, 0), (HEADPHONE, 1, 1, 0, 1, 0),  # Line Out: never
])
def test_crossfeed_follows_headphones_and_bluetooth_only(fw, way, output, bal, po, lineout, want):
    fw.mock('mclGetOutputWay', lambda *_: way)
    fw.var('g_headset_output', C.c_ubyte).value = output
    fw.var('g_bal_status', C.c_ubyte).value = bal
    fw.var('g_po_status', C.c_ubyte).value = po
    fw.var('g_output_way', C.c_ubyte).value = lineout
    assert fw.fn('headset_headphones', C.c_int)() == want


@pytest.mark.parametrize('items, want', [([(3, 'AA:BB:CC:DD:EE:FF')], 'AA:BB:CC:DD:EE:FF'), ([(5, 'AA:BB:CC:DD:EE:FF')], None),
                                         ([(3, 'AA:BB')], None), ([], None)])
def test_bluetooth_s_eq_output_is_its_device(fw, items, want):
    fw.mock('mclGetOutputWay', lambda *_: 1)
    links(fw, *items)
    assert output_key(fw) == want


@pytest.mark.parametrize('first', [True, False])
@pytest.mark.parametrize('other', [1, 2, 4, 5])
def test_the_connected_link_is_found_among_any_other(fw, other, first):
    fw.mock('mclGetOutputWay', lambda *_: 1)
    items = [(3, 'AA:BB:CC:DD:EE:FF'), (other, '11:22:33:44:55:66')]
    links(fw, *(items if first else items[::-1]))
    assert output_key(fw) == 'AA:BB:CC:DD:EE:FF'


def test_eq_poll_looks_each_half_second_with_eq_per_output_on(fw):
    player = Player(fw)
    Config(fw, EQOUTPUT='1')
    looked, start = [], player.now
    fw.mock('mclGetOutputWay', lambda *_: looked.append(player.now - start))
    for step in (500, 100, 399, 1):
        player.now += step
        fw.fn('headset_eq_poll', None)()
    assert looked == [500, 1000]


@pytest.mark.parametrize('way, items, owner', [(2, [], b'usb'), (1, [(3, 'AA:BB:CC:DD:EE:FF')], b'AA:BB:CC:DD:EE:FF')])
def test_eq_poll_hands_the_eq_to_what_plays(fw, way, items, owner):
    player = Player(fw)
    Config(fw, EQOUTPUT='1')
    Files(fw)  # no EQ saved for it yet
    fw.mock('mclGetOutputWay', lambda *_: way)
    links(fw, *items)
    player.now += 500
    fw.fn('headset_eq_poll', None)()
    assert fw.var('peq_ui__eq_owner', C.c_char * 20).value == owner  # peq_ui.c eq_output's: whose EQ plays


def test_eq_poll_with_eq_per_output_off_looks_at_nothing(fw):
    player = Player(fw)
    Config(fw, EQOUTPUT='0')
    player.now += 1000
    fw.fn('headset_eq_poll', None)()
    assert fw.calls('mclGetOutputWay') == []
