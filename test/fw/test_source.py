"""patch/source.c (docs/internals.md#now-playing-sources): a card app whose q2app says source=1 ("source" in
/tmp/q2-addon.caps) as Now Playing's source: its /tmp/q2-<id>.state as poll_one reads it, p, P, s, n and b on its
/tmp/q2-<id>.sock, its output in /tmp/q2-<id>.out; the output, the timers and the keys taken from local music
and a station and given back to them (media_yield); a crashed one let go; and its Now Playing page, flat and Classic."""
import ctypes as C
import re

import pytest

from conftest import O, ROOT, Config, block, key_event
from test_addon import ap, card, scan
from test_addon_games import CardGame
from test_addon_page import Page
from test_nav_loop import jpeg

class Widgets:
    """AWTK's constructors each a fresh zeroed widget with its parent; labels' text as set, read back; visibility;
    the images made; the rows of the newest list (list_item_create's, since its scroll_view) and the caption it was
    titled with."""
    def __init__(self, fw):
        self.fw, self.blocks, self.text, self.kids, self.shown, self.items = fw, [], {}, {}, {}, []
        self.title, self.last, self.writes, self.images = None, None, [], set()
        for name in ('window_create', 'hscroll_label_create', 'list_view_create', 'label_create'):
            fw.mock(name, lambda parent, *_: self.new(parent))
        fw.mock('image_create', lambda parent, *_: self.image(parent))
        fw.mock('list_item_create', lambda parent, *_: self.items.append(self.new(parent)) or self.items[-1])
        fw.mock('scroll_view_create', self.list)
        fw.mock('widget_factory_create_widget', lambda f, kind, parent, *_: self.new(parent))
        fw.mock('widget_set_text_utf8', self.set)
        fw.mock('widget_get_text_utf8', self.get)
        fw.mock('widget_set_visible', lambda w, on, *_: self.shown.__setitem__(w, C.c_int(on).value))
        fw.mock('widget_get_child', self.child)

    def child(self, w, i, *_):
        kids, i = self.kids.get(w, []), C.c_int(i).value
        return kids[i] if 0 <= i < len(kids) else 0

    def new(self, parent):
        self.blocks.append(C.create_string_buffer(0x200))
        w = C.addressof(self.blocks[-1])
        C.c_void_p.from_address(w + O['W_PARENT']).value = parent
        self.kids.setdefault(parent, []).append(w)
        return w

    def image(self, parent):
        w = self.new(parent)
        self.images.add(w)
        return w

    def list(self, parent, *_):
        self.title, self.items = self.last, []
        return self.new(parent)

    def set(self, w, s, *_):
        self.text[w] = self.last = C.string_at(s).decode()
        self.writes.append(w)

    def get(self, w, out, n, *_):
        s = self.text.get(w, '').encode()
        C.memmove(out, s + b'\0', len(s) + 1)
        return 0

    def rows(self):
        """Each row of the newest list: its labels' text, caption first."""
        return [[self.text[k] for k in self.kids.get(item, []) if k in self.text] for item in self.items]


def width(w, px):
    C.c_int.from_address(w + O['W_W']).value = px


def minutes(t, seconds, *_):
    """Stock's toolsTimeItoa: seconds as m:ss."""
    s = b'%d:%02d' % divmod(C.c_int(seconds).value, 60)
    C.memmove(t, s + b'\0', len(s) + 1)


class Thumbs:
    """Stock's thumbnailer (toolsThumbSpecCover): what it was asked, answering ok."""
    def __init__(self, fw, ok=1):
        self.ok, self.asked = ok, []
        fw.mock('toolsThumbSpecCover', lambda src, dst, w, h, *_: self.asked.append((C.string_at(src), C.string_at(dst), w, h)) or self.ok)


KEY_PLAY, KEY_FWD_BTN, KEY_BACK_BTN = O['KEY_PLAY'], O['KEY_FWD_BTN'], O['KEY_BACK_BTN']
NEXT, PLAYPAUSE, PREV, PAUSE, PLAYCD, PAUSECD = 163, 164, 165, 119, 200, 201  # headset_command's codes
STOPPED, PLAYING, PAUSED = 1, 2, 3  # mclGetPlayStatus
VOLUME = 40
TRACK = b'state=playing\ntitle=Song\nartist=Singer\nalbum=Record\nduration=200000\nposition=5000\nat=1000000\n'
PAUSED_TRACK = TRACK.replace(b'playing', b'paused')
FM, FM_SOCK, SINK = b'/tmp/q2-fm', b'/tmp/q2-fm.sock', b'/tmp/q2sink.sock'
GOOD = jpeg(600, 600)  # a cover stock's thumbnailer reads


class Src(C.Structure):
    _fields_ = [*((n, C.c_int) for n in 'slot sock playing paused local'.split()),
                *((n, C.c_uint) for n in 'alive_at duration position cover'.split()), ('at', C.c_ulonglong),
                ('id', C.c_char * 16), ('track', C.c_char * 64),
                ('title', C.c_char * 256), ('artist', C.c_char * 256), ('album', C.c_char * 256), ('codec', C.c_char * 128),
                ('bitrate', C.c_char * 16)]


class Ui(C.Structure):
    _fields_ = [*((n, C.c_void_p) for n in 'page info msg art bar glyph title artist album elapsed remain note top detail heart'.split()),
                *((n, C.c_uint) for n in 'timer leave shown length bar_drawn playing art_key art_left faved press press_at scrub_at scrub_track'.split()),
                *((n, C.c_int) for n in ('slot', 'ipod', 'seek', 'scrub', 'scrub_ms')), ('name', C.c_char * 32), ('station', C.c_void_p)]


class Source:
    """A card whose fm says source=1 and whose other says what `other` says, both running (their loops' pid files
    there) and any further apps on the card; the local player's status, the output's way, every datagram sent, which
    apps' sockets take a connection, and addon_poll as the UI loop runs it. An app told s pauses pause_after ms later
    (None: it never does), and its sink (q2video -s, on SINK) lets the device go sink_after ms after that (None: no
    sink runs; 0: one that never goes)."""
    def __init__(self, fw, status=STOPPED, way=0, other=b'name=Other\n', pause_after=0, fm=b'name=FM Box\nsource=1\n',
                 sink_after=None, **more):
        self.fw, self.status, self.way, self.sent, self.pause_after = fw, status, way, [], pause_after
        self.alive, self.due, self.sink_after, self.sink_due = {SINK: sink_after is not None}, {}, sink_after, None
        self.world = card(fw, fm=fm, other=other, **more)
        scan(fw)
        self.slot = {a.id: i for i, a in enumerate(ap(fw).a[:ap(fw).n])}
        for app in (b'fm', b'other'):
            a = ap(fw).a[self.slot[app]]
            self.world.files[a.pid] = b'1'
            a.launched = 1
        fw.var('g_volume', C.c_ubyte).value = VOLUME
        fw.mock('mclGetOutputWay', lambda *_: self.way)
        fw.mock('mclGetPlayStatus', lambda *_: self.status)
        fw.mock('fw_socket', lambda *_: 7)
        fw.mock('fw_sendto', self.sendto)
        fw.mock('fw_connect', lambda fd, to, *_: 0 if self.alive.get(C.string_at(to + 2), True) else -1)
        fw.mock('sleep_ms', self.sleep)

    def sendto(self, s, data, n, flags, to, *_):
        path, data = C.string_at(to + 2), C.string_at(data, n)
        self.sent.append((path, data, flags))
        app = re.fullmatch(rb'/tmp/q2-(.+)\.sock', path)
        if app and data == b's' and self.pause_after is not None:
            self.due[app[1]] = self.world.ms + self.pause_after
            if self.sink_after:
                self.sink_due = self.world.ms + self.sink_after
            self.sleep(0)
        return n

    def sleep(self, ms, *_):
        self.world.ms += ms
        if self.sink_due is not None and self.world.ms >= self.sink_due:
            self.alive[SINK], self.sink_due = False, None
        for app, at in list(self.due.items()):
            if self.world.ms >= at:
                del self.due[app]
                raw = self.world.files.get(b'/tmp/q2-%s.state' % app, b'')
                self.state(app, raw.replace(b'state=playing', b'state=paused'))

    def state(self, app, raw):
        self.world.files[b'/tmp/q2-%s.state' % app] = raw

    def poll(self, ms=500):
        self.world.ms += ms
        self.fw.fn('addon_poll', None)()

    def heard(self, app, raw):
        """app's state file, then a poll."""
        self.state(app, raw)
        self.poll()

    def to(self, app):
        return [d for p, d, _ in self.sent if p == b'/tmp/q2-%s.sock' % app]

    def holds(self):
        return [a[:3] for _, a in self.fw.calls('reset_poweroptions_timer')]


def playing(fw, **kw):
    """fm the source, playing TRACK."""
    src = Source(fw, **kw)
    src.heard(b'fm', TRACK)
    return src


def owner(fw):
    return fw.fn('media_owner', C.c_int)()


def key(fw, k):
    fw.fn('media_key', None, C.c_uint)(k)


def on_top(fw, name):
    """name's window on top, as focus() reads it; the buffer kept as long as the test's fw."""
    fw.top = C.create_string_buffer(name)
    fw.mock('window_manager_get_top_window', lambda *_: 1)
    fw.mock('widget_get_prop_str', lambda w, k, default, *_: C.addressof(fw.top) if C.string_at(k) == b'name' else default)


def src_(fw):
    return fw.var('source__src', Src)


def test_the_caps_name_the_feature(fw):
    src = Source(fw)
    assert b'source' in src.world.written[b'/tmp/q2-addon.caps.tmp'].split()


# Taking the output, and giving it back.

def test_an_app_playing_over_local_music_stops_it_readies_the_dac_and_owns_the_keys(fw):
    src = Source(fw, status=PAUSED)
    fw.var('g_headset_output', C.c_ubyte).value = 1
    src.heard(b'fm', TRACK)
    take = [n for n, _ in fw.calls() if n in ('player_stop', 'config_outputchannel', 'mclSetPcmMode', 'mclSetMute')]
    assert take == ['player_stop', 'config_outputchannel', 'mclSetPcmMode', 'mclSetMute']  # hciplayer holds it paused
    assert [a[:2] for _, a in fw.calls('config_outputchannel')] == [(1, 2)] and [a[0] for _, a in fw.calls('mclSetMute')] == [0]
    assert owner(fw) == 4
    src.poll()
    assert len(fw.calls('player_stop')) == len(fw.calls('mclSetPcmMode')) == 1  # once a start, not a poll


def test_stopped_local_music_is_not_stopped_again_and_hciplayer_lets_go_of_the_pcm(fw):
    """A queue's natural end left hciplayer's PCM open: mcl-orderstop closes it before the DAC is readied."""
    playing(fw, status=STOPPED)
    take = [n for n, _ in fw.calls() if n in ('player_stop', 'mclOrderStop', 'mclSetPcmMode')]
    assert take == ['mclOrderStop', 'mclSetPcmMode']


def test_a_local_track_starting_tells_the_source_to_stop_and_waits_till_it_says_paused(fw):
    src = playing(fw, pause_after=100)
    before = src.world.ms
    fw.fn('ringnav_start_player', C.c_int)()
    assert src.to(b'fm') == [b's'] and 100 <= src.world.ms - before < 120  # paused after 100 ms: read every 20
    assert len(fw.calls('stock_start_player_trampoline')) == 1 and owner(fw) == 1
    src.status = PLAYING
    src.poll()
    key(fw, KEY_PLAY)
    assert owner(fw) == 1 and len(fw.calls('player_play_pause')) == 1 and src.to(b'fm') == [b's']


def test_a_local_start_still_pauses_the_owner_that_just_lost_its_pid_file(fw):
    src = playing(fw, sink_after=180)
    del src.world.files[FM]  # between the last poll and the local start
    before = src.world.ms
    fw.fn('ringnav_start_player', C.c_int)()
    assert src.to(b'fm') == [b's'] and not src.alive[SINK]
    assert src.world.ms - before == 180 and owner(fw) == 1
    fw.fn('ringnav_start_player', C.c_int)()
    assert src.to(b'fm') == [b's'] and src.world.ms - before == 180


@pytest.mark.parametrize('partial', [b'', b'hold=1\n', b'state=pa'])
def test_an_incomplete_status_does_not_end_the_wait_for_a_pause(fw, partial):
    src = playing(fw, pause_after=100)
    before = src.world.ms

    def sleep(ms, *_):
        if src.world.ms < before + 100:
            src.state(b'fm', partial if src.world.ms == before else TRACK)
        src.sleep(ms)

    fw.mock('sleep_ms', sleep)
    fw.fn('ringnav_start_player', C.c_int)()
    assert src.world.ms - before == 100 and owner(fw) == 1


def test_a_local_track_waits_for_the_source_s_sink_to_let_the_device_go(fw):
    """An app that says paused before its sink has closed the device (its sink's socket still answers): hciplayer's
    open would find it busy and play nothing, so the start waits for the sink too."""
    src = playing(fw, pause_after=100, sink_after=600)
    before = src.world.ms
    fw.mock('stock_start_player_trampoline', lambda *_: src.alive[SINK])
    assert fw.fn('ringnav_start_player', C.c_int)() == 0  # the sink gone when stock's start runs
    assert 600 <= src.world.ms - before < 620 and src.to(b'fm') == [b's'] and owner(fw) == 1


def test_a_source_just_paused_whose_sink_still_has_the_device_is_waited_on_too(fw):
    """Paused by its own key, a poll since, its sink not yet gone: no s, but the start waits for the device."""
    src = playing(fw, sink_after=0)
    src.heard(b'fm', PAUSED_TRACK)
    src.sink_due = src.world.ms + 300
    before = src.world.ms
    fw.mock('stock_start_player_trampoline', lambda *_: src.alive[SINK])
    assert fw.fn('ringnav_start_player', C.c_int)() == 0
    assert 300 <= src.world.ms - before < 320 and src.to(b'fm') == [] and owner(fw) == 1


def test_another_source_starting_during_the_wait_keeps_its_start(fw):
    """A poll may run while the player's thread waits: the wait is the paused source's, and ends with it."""
    src = playing(fw, other=b'name=Other\nsource=1\n', sink_after=0)
    src.heard(b'fm', PAUSED_TRACK)
    before, slept = src.world.ms, src.sleep

    def sleep(ms, *_):
        slept(ms)
        if src.world.ms - before == 500:
            src.state(b'other', TRACK)
            fw.fn('addon_poll', None)()

    fw.mock('sleep_ms', sleep)
    fw.fn('ringnav_start_player', C.c_int)()
    takes = len(fw.calls('mclSetPcmMode'))
    assert src.world.ms - before == 500 and src_(fw).slot == src.slot[b'other'] + 1 and src_(fw).playing
    src.poll()
    assert len(fw.calls('mclSetPcmMode')) == takes and owner(fw) == 4  # no second start of what already plays


def test_a_source_played_again_during_the_wait_takes_the_output_back(fw):
    """It said paused, its sink still up, then playing again before the wait ended: that stop was heard, so the
    next poll's playing is a start."""
    src = playing(fw, pause_after=100, sink_after=0)
    before, slept = src.world.ms, src.sleep

    def sleep(ms, *_):
        slept(ms)
        if src.world.ms - before == 300:
            src.state(b'fm', TRACK)

    fw.mock('sleep_ms', sleep)
    fw.fn('ringnav_start_player', C.c_int)()
    takes = len(fw.calls('mclSetPcmMode'))
    assert owner(fw) == 1
    src.poll()
    assert len(fw.calls('mclSetPcmMode')) == takes + 1 and owner(fw) == 4


def test_a_sink_that_never_goes_is_waited_on_1_5_s_in_all(fw):
    src = playing(fw, pause_after=100, sink_after=0)
    before = src.world.ms
    fw.fn('ringnav_start_player', C.c_int)()
    waited = src.world.ms - before
    fw.fn('ringnav_start_player', C.c_int)()
    assert 1500 <= waited <= 1520 and src.world.ms - before == waited
    assert len(fw.calls('stock_start_player_trampoline')) == 2 and owner(fw) == 1


def test_a_source_that_ignores_stop_is_waited_on_1_5_s_once_and_not_taken_back(fw):
    """The hand-over's wait on the UI thread: at most SRC_YIELD_MS, once. A second start before the next poll (the
    next track, a game) doesn't wait again, and the app's file still saying playing takes nothing back."""
    src = playing(fw, pause_after=None)
    before = src.world.ms
    fw.fn('ringnav_start_player', C.c_int)()
    waited = src.world.ms - before
    fw.fn('ringnav_start_player', C.c_int)()
    assert 1500 <= waited <= 1520 and src.world.ms - before == waited and src.to(b'fm') == [b's']
    assert len(fw.calls('stock_start_player_trampoline')) == 2 and owner(fw) == 1
    src.status = PLAYING
    holds = len(src.holds())
    src.poll()
    assert owner(fw) == 1 and len(fw.calls('player_stop')) == 0 and len(src.holds()) == holds


def test_no_source_playing_no_wait(fw):
    src = Source(fw)
    src.heard(b'fm', PAUSED_TRACK)
    before = src.world.ms
    fw.fn('ringnav_start_player', C.c_int)()
    assert src.world.ms == before and not fw.calls('sleep_ms') and src.to(b'fm') == []


def test_a_paused_source_gives_up_the_keys_at_once_with_no_wait(fw):
    src = playing(fw)
    src.heard(b'fm', PAUSED_TRACK)
    assert owner(fw) == 4
    before = src.world.ms
    fw.fn('ringnav_start_player', C.c_int)()
    assert src.world.ms == before and not fw.calls('sleep_ms') and src.to(b'fm') == [] and owner(fw) == 1


def test_nobody_reading_the_socket_blocks_nothing(fw):
    """dgram_send never waits for a reader (MSG_DONTWAIT); the one wait is the hand-over's cap."""
    src = playing(fw, pause_after=None)
    fw.mock('fw_sendto', lambda s, data, n, flags, to, *_: src.sent.append((C.string_at(to + 2), C.string_at(data, n), flags)) or -1)
    key(fw, KEY_FWD_BTN)
    before = src.world.ms
    fw.fn('ringnav_start_player', C.c_int)()
    assert src.to(b'fm') == [b'n', b's'] and {f for _, _, f in src.sent} == {0x40} and src.world.ms - before <= 1520


def test_the_source_and_a_station_take_the_output_from_each_other(fw):
    from test_station import Stn  # it imports this file
    src = Source(fw)
    stn = fw.var('station__stn', Stn)
    stn.active = 1  # a station was the last thing played
    src.heard(b'fm', TRACK)
    assert stn.active == 0 and owner(fw) == 4
    src.world.files[b'/tmp/q2-fm.stations'] = b'#Q2STATIONS/1\nhttp://one/a\tOne\n'
    fw.mock('fw_fork', lambda *_: 4242)
    assert fw.fn('stations_play', C.c_int, C.c_char_p, C.c_char_p, C.c_char_p)(b'/tmp/q2-fm.stations', b'fm', b'FM')
    assert src.to(b'fm') == [b's'] and stn.pid == 4242 and owner(fw) == 3


@pytest.mark.parametrize('prior', ['no owner', 'paused', 'second source'])
def test_a_source_started_between_polls_yields_to_the_station_started_after_it(fw, prior):
    src = Source(fw, other=b'name=Other\nsource=1\n', pause_after=100)
    if prior == 'second source':
        src.heard(b'other', TRACK)
    elif prior == 'paused':
        src.heard(b'fm', TRACK)
        src.heard(b'fm', PAUSED_TRACK)
    else:
        src.poll()
    src.state(b'fm', TRACK)
    src.world.files[b'/tmp/q2-fm.stations'] = b'#Q2STATIONS/1\nhttp://one/a\tOne\n'
    fw.mock('fw_fork', lambda *_: 4242)
    before = src.world.ms
    assert fw.fn('stations_play', C.c_int, C.c_char_p, C.c_char_p, C.c_char_p)(b'/tmp/q2-fm.stations', b'fm', b'FM')
    assert src.world.ms - before == 100 and src.to(b'fm') == [b's']
    assert src.to(b'other') == ([b's'] if prior == 'second source' else [])
    src.poll()
    assert owner(fw) == 3


def test_two_unresponsive_sources_share_one_wait_and_cannot_retake_the_output(fw):
    src = playing(fw, other=b'name=Other\nsource=1\n', pause_after=None)
    src.state(b'other', TRACK)
    before = src.world.ms
    for _ in range(2):
        fw.fn('ringnav_start_player', C.c_int)()
    assert src.world.ms - before == 1500 and src.to(b'fm') == src.to(b'other') == [b's']
    src.heard(b'other', b'')
    src.heard(b'other', TRACK)
    assert owner(fw) == 1
    src.heard(b'other', b'state=none\n')
    src.heard(b'other', TRACK)
    assert owner(fw) == 4


def test_a_dead_source_claiming_playback_between_polls_does_not_delay_local_music(fw):
    src = Source(fw)
    src.poll()
    src.state(b'fm', TRACK)
    src.alive[FM_SOCK] = False
    before = src.world.ms
    fw.fn('ringnav_start_player', C.c_int)()
    assert src.world.ms == before and not src.to(b'fm') and owner(fw) == 1
    # The app never got a stop, so its next live report is a start.
    src.alive[FM_SOCK] = True
    src.poll()
    assert owner(fw) == 4 and src_(fw).id == b'fm'


def test_a_second_source_playing_takes_over_and_the_first_s_page_says_nothing_playing(fw):
    src = playing(fw, other=b'name=Other\nsource=1\n', pause_after=None)  # fm keeps saying playing
    np = Np(fw, src)
    src.heard(b'other', TRACK.replace(b'Song', b'Theirs'))
    assert src.to(b'fm') == [b's'] and src_(fw).slot == src.slot[b'other'] + 1 and owner(fw) == 4
    np.tick()
    assert np.w.shown[np.ui.info] == 0 and np.w.text[np.ui.note] == 'Nothing playing'
    src.poll()
    assert src_(fw).slot == src.slot[b'other'] + 1 and src.to(b'other') == []  # told s: no new start of its own
    src.heard(b'fm', PAUSED_TRACK)
    src.heard(b'fm', TRACK)
    assert src_(fw).slot == src.slot[b'fm'] + 1 and src.to(b'other') == [b's']


@pytest.mark.parametrize('game, asks', [(b'name=Snake\ngame=1\naudio=1\n', False), (b'name=Snake\ngame=1\naudio=2\n', True)],
                         ids=['game_start', 'game_sound'])
def test_a_card_game_taking_the_sound_tells_the_source_to_stop(fw, game, asks):
    src = playing(fw, snake=game)
    g = CardGame(fw, world=src.world)
    fw.mock('fw_sendto', src.sendto)
    fw.mock('check_forbid_play_no_headset', lambda *_: 0)
    assert g.start() == 1
    if asks:
        assert src.to(b'fm') == []  # the music plays on under it
        src.world.files[b'/tmp/q2-snake.audio'] = b'game\n'
        src.poll()
    assert src.to(b'fm') == [b's'] and fw.fn('addon_game_audio', C.c_int)() == 1 and owner(fw) == 1


# The keys.

@pytest.mark.parametrize('top', [b'addon_page', b'home_page'])
def test_the_keys_reach_the_source_under_another_page(fw, top):
    src = playing(fw)
    on_top(fw, top)
    for k in (KEY_PLAY, KEY_FWD_BTN, KEY_BACK_BTN):
        key(fw, k)
    assert src.to(b'fm') == [b'p', b'n', b'b'] and not fw.calls('player_play_pause') and not fw.calls('player_next_music')


def test_tidal_s_page_keeps_the_keys_local(fw):
    src = playing(fw)
    on_top(fw, b'tidal_mymusic_page')
    key(fw, KEY_PLAY)
    key(fw, KEY_FWD_BTN)
    assert src.to(b'fm') == [] and len(fw.calls('player_play_pause')) == len(fw.calls('player_next_music')) == 1


def test_on_its_own_page_the_keys_reach_the_source_whoever_owns_them(fw):
    """The focus fix: sourcenp_page is focus 4, so its keys reach the app even when it isn't the owner; off its page
    they are the owner's. (While a station has them, the page is the station's: test_station.py.)"""
    src = playing(fw, pause_after=0)
    np = Np(fw, src)
    fw.fn('ringnav_start_player', C.c_int)()
    src.poll()
    assert owner(fw) == 1
    on_top(fw, b'home_page')
    key(fw, KEY_FWD_BTN)
    on_top(fw, b'sourcenp_page')
    for k in (KEY_PLAY, KEY_FWD_BTN, KEY_BACK_BTN):
        key(fw, k)
    assert src.to(b'fm') == [b's', b'p', b'n', b'b'] and not fw.calls('player_play_pause') and np.ui.page


@pytest.mark.parametrize('code, sent', [(PLAYPAUSE, b'p'), (NEXT, b'n'), (PREV, b'b'), (PAUSE, b's'), (PAUSECD, b's')])
def test_a_headset_s_buttons_reach_the_source(fw, code, sent):
    """A wired headset's and a Bluetooth one's buttons both come as headset_command's codes."""
    src = playing(fw)
    fw.fn('headset_command', None, C.c_int)(code)
    assert src.to(b'fm') == [sent]


@pytest.mark.parametrize('other', [False, True], ids=['paused before first play', 'another app owns playback'])
def test_focused_keys_reach_the_pages_app_even_when_it_is_not_the_source(fw, other):
    src = Source(fw, other=b'name=Other\nsource=1\n')
    src.heard(b'fm', TRACK if other else PAUSED_TRACK)
    np = Np(fw, src)
    if other:
        src.heard(b'other', TRACK)
    np.tick()
    on_top(fw, b'sourcenp_page')
    for k in (KEY_PLAY, KEY_FWD_BTN, KEY_BACK_BTN):
        key(fw, k)
    assert src.to(b'fm')[-3:] == [b'p', b'n', b'b'] and not src.to(b'other')
    assert not fw.calls('player_play_pause')
    on_top(fw, b'home_page')
    key(fw, KEY_PLAY)
    assert src.to(b'other') == ([b'p'] if other else []) and bool(fw.calls('player_play_pause')) != other


@pytest.mark.parametrize('other', [False, True])
def test_a_focused_source_that_stops_answering_leaves_play_to_the_owner(fw, other):
    src = Source(fw, other=b'name=Other\nsource=1\n')
    src.heard(b'fm', PAUSED_TRACK)
    np = Np(fw, src)
    if other:
        src.heard(b'other', TRACK)
    np.tick()
    on_top(fw, b'sourcenp_page')
    src.alive[FM_SOCK] = False
    key(fw, KEY_PLAY)
    assert not src.to(b'fm') and src.to(b'other') == ([b'p'] if other else [])
    assert len(fw.calls('player_play_pause')) == (0 if other else 1)
    src.alive[FM_SOCK] = True
    key(fw, KEY_PLAY)
    assert src.to(b'fm') == [b'p'] and owner(fw) == (4 if other else 1)


def test_a_headset_s_play_plays_a_paused_source(fw):
    src = playing(fw)
    src.heard(b'fm', PAUSED_TRACK)
    fw.fn('headset_command', None, C.c_int)(PLAYCD)
    assert src.to(b'fm') == [b'P'] and owner(fw) == 4


# A crash.

def test_a_source_whose_loop_is_gone_is_let_go_at_the_next_poll(fw):
    """Its file still says playing: within one poll nothing is held, nothing is sent, the keys are local music's and
    the page says so."""
    src = playing(fw)
    np = Np(fw, src)
    holds = len(src.holds())
    del src.world.files[FM]
    src.poll()
    key(fw, KEY_PLAY)
    np.tick()
    assert len(src.holds()) == holds and src.to(b'fm') == [] and owner(fw) == 1 and len(fw.calls('player_play_pause')) == 1
    assert np.w.shown[np.ui.info] == 0 and np.w.text[np.ui.note] == 'Nothing playing'


def test_stop_streaming_services_gives_the_keys_back_from_a_source(fw):
    """docs/manual/guide.html: it stops the card apps, a source among them; the keys are local music's again."""
    src = playing(fw)
    np = Np(fw, src)
    fw.fn('addon_stop', None)()
    src.poll()
    key(fw, KEY_PLAY)
    np.tick()
    assert owner(fw) == 1 and src.to(b'fm') == [] and len(fw.calls('player_play_pause')) == 1
    assert np.w.text[np.ui.note] == 'Nothing playing'


def test_a_source_whose_socket_refuses_is_let_go_at_its_check_and_not_taken_again(fw):
    """Its loop up, the app gone: the socket's check, every SRC_ALIVE_MS while it plays, lets it go; its file saying
    playing takes nothing until it says something else first."""
    src = playing(fw)
    src.alive[FM_SOCK] = False
    src.poll(9000)
    assert owner(fw) == 4  # not checked again yet
    src.poll(1000)
    holds, stops = len(src.holds()), len(fw.calls('mclSetPcmMode'))
    key(fw, KEY_PLAY)
    assert owner(fw) == 1 and src.to(b'fm') == [] and len(fw.calls('player_play_pause')) == 1
    src.alive[FM_SOCK] = True
    src.poll()
    assert owner(fw) == 1 and len(src.holds()) == holds and len(fw.calls('mclSetPcmMode')) == stops
    src.heard(b'fm', b'state=stopped\n')
    src.heard(b'fm', TRACK)
    assert owner(fw) == 4


def restarted(fw, src, app):
    """app's loop ends, a poll sees it gone, and it is started again."""
    a = ap(fw).a[src.slot[app]]
    pid = src.world.files.pop(a.pid)
    src.poll()
    src.world.files[a.pid], a.launched = pid, 1
    src.poll()


def test_an_app_that_never_stopped_when_told_takes_the_output_only_once_started_again(fw):
    src = Source(fw, pause_after=None, other=b'name=Other\nsource=1\n')
    src.heard(b'fm', TRACK)
    src.heard(b'other', TRACK)
    for _ in range(3):
        src.poll()
    assert src_(fw).id == b'other' and src.to(b'fm') == [b's']  # told once; its file says playing still
    restarted(fw, src, b'fm')
    assert src_(fw).id == b'fm' and owner(fw) == 4 and src.to(b'other') == [b's']


def test_an_app_started_again_finds_the_output_written_anew(fw):
    src = Source(fw)
    src.poll()
    out = src.world.files.pop(b'/tmp/q2-fm.out')  # as its loop's end leaves /tmp
    src.poll()
    assert b'/tmp/q2-fm.out' not in src.world.files
    restarted(fw, src, b'fm')
    assert src.world.files[b'/tmp/q2-fm.out'] == out


def test_local_music_resumed_beside_a_paused_app_has_the_keys_from_the_next_poll(fw):
    src = playing(fw)
    src.heard(b'fm', PAUSED_TRACK)
    assert owner(fw) == 4
    src.status = PLAYING  # stock went on by itself: no new start told the app
    src.poll()
    key(fw, KEY_PLAY)
    assert owner(fw) == 1 and src.to(b'fm') == [] and len(fw.calls('player_play_pause')) == 1


def test_failing_to_open_a_probe_socket_is_no_sign_the_source_crashed(fw):
    src = playing(fw)
    src.alive[FM_SOCK] = False
    probes = len(fw.calls('fw_connect'))
    fw.mock('fw_socket', lambda *_: -1)
    src.poll(10000)
    assert owner(fw) == 4 and len(fw.calls('fw_connect')) == probes
    fw.mock('fw_socket', lambda *_: 7)
    src.poll(10000)
    assert owner(fw) != 4 and len(fw.calls('fw_connect')) == probes + 1


def test_only_a_change_of_play_state_is_sent_to_the_owner(fw):
    src = Source(fw)
    play = fw.fn('source_set_playing', None, C.c_int)
    play(1)
    src.heard(b'fm', TRACK)
    play(1)
    assert src.sent == []
    play(0)
    src.poll()
    play(0)
    play(1)
    assert src.to(b'fm') == [b's', b'P']


def test_only_its_own_page_sends_keys_to_a_stopped_source(fw):
    src = playing(fw)
    send = fw.fn('source_media', C.c_int, C.c_uint, C.c_int)
    src.heard(b'fm', b'state=stopped\n')
    assert send(KEY_PLAY, 0) == 0 and not src.to(b'fm')
    np = Np(fw, src)
    assert np.w.shown[np.ui.msg] == 1
    assert send(KEY_PLAY, 0) == 0 and not src.to(b'fm')
    assert send(O['KEY_CENTER'], 1) == 0 and send(KEY_PLAY, 1) == 1 and src.to(b'fm') == [b'p']


def test_a_stale_playing_file_whose_socket_refuses_takes_nothing(fw):
    src = Source(fw, status=PLAYING)
    src.alive[FM_SOCK] = False
    src.heard(b'fm', TRACK)
    assert owner(fw) == 1 and not fw.calls('player_stop') and src.holds() == []


@pytest.mark.parametrize('end', ['its loop is gone', 'its socket refuses'])
def test_another_app_s_leftover_file_leaves_the_source_that_plays_alone(fw, end):
    """docs/internals.md: one source at a time. A second one that ended while its file still says playing is read at
    every poll: the one that plays keeps the keys and the output, and is told nothing."""
    src = playing(fw, other=b'name=Other\nsource=1\n')
    if end == 'its loop is gone':
        del src.world.files[b'/tmp/q2-other']
    else:
        src.alive[b'/tmp/q2-other.sock'] = False
    takes = len(fw.calls('mclSetPcmMode'))
    src.heard(b'other', TRACK)
    src.poll()
    assert owner(fw) == 4 and src_(fw).id == b'fm' and len(fw.calls('mclSetPcmMode')) == takes and src.to(b'fm') == []
    key(fw, KEY_PLAY)
    assert src.to(b'fm') == [b'p'] and src.to(b'other') == [] and not fw.calls('player_play_pause')


def test_a_dead_peer_does_not_postpone_the_playing_apps_socket_check(fw):
    src = playing(fw, other=b'name=Other\nsource=1\n')
    src.alive[FM_SOCK] = src.alive[b'/tmp/q2-other.sock'] = False
    src.state(b'other', TRACK)
    for _ in range(19):
        src.poll()
    assert owner(fw) == 4
    holds = len(src.holds())
    src.poll()
    key(fw, KEY_PLAY)
    assert owner(fw) == 1 and not src.to(b'fm') and len(src.holds()) == holds


def test_a_source_update_that_removes_the_key_releases_playback(fw):
    src = playing(fw)
    app = ap(fw).a[src.slot[b'fm']]
    del src.world.files[app.pid]
    src.world.files[b'/mnt/mmc/.fm/q2app'] = b'name=FM Box\n'
    fw.fn('addon_forget', None, C.c_char_p)(b'.fm')
    fw.fn('addon_where', C.c_char_p, C.c_char_p)(b'fm')
    src.poll()
    key(fw, KEY_PLAY)
    assert not app.source and not app.launched and owner(fw) == 1 and not src.to(b'fm')


def test_two_displaced_apps_cannot_take_turns_reclaiming_the_output(fw):
    src = playing(fw, other=b'name=Other\nsource=1\n', third=b'name=Third\nsource=1\n', pause_after=None)
    third = ap(fw).a[src.slot[b'third']]
    src.world.files[third.pid] = b'1'
    third.launched = 1
    src.heard(b'other', TRACK)
    src.heard(b'third', TRACK)
    for _ in range(3):
        src.poll()
    assert src_(fw).id == b'third' and not src.to(b'third')
    assert src.to(b'other') == src.to(b'fm') == [b's']
    src.heard(b'fm', PAUSED_TRACK)
    src.heard(b'fm', TRACK)
    assert src_(fw).id == b'fm' and src.to(b'third') == [b's']


def test_an_app_told_to_stop_takes_nothing_back_while_a_third_is_off(fw):
    """One told to stop is the source again only once its file has said anything but playing. An app on the card that
    isn't running has no say in that: the two would stop each other at every poll."""
    src = playing(fw, other=b'name=Other\nsource=1\n', third=b'name=Third\nsource=1\n', pause_after=None)
    src.heard(b'other', TRACK)
    src.poll()
    src.poll()
    assert src_(fw).id == b'other' and src.to(b'fm') == [b's'] and src.to(b'other') == []


# Only a source's own files.

def test_an_app_without_the_key_playing_is_never_a_source(fw):
    src = Source(fw)
    src.heard(b'other', TRACK)
    key(fw, KEY_PLAY)
    assert owner(fw) == 1 and not fw.calls('mclSetPcmMode') and src.holds() == [] and src.to(b'other') == []
    assert b'/tmp/q2-other.out' not in src.world.files and b'/tmp/q2-fm.out' in src.world.files


@pytest.mark.parametrize('manifest, opens', [(b'name=Foo\nsource=1\n', 1), (b'name=Foo\n', 0)])
def test_a_nowplaying_row_opens_the_page_only_for_a_source(fw, manifest, opens):
    p = Page(fw, manifest)
    Widgets(fw)
    p.answer(rows=[(b'nowplaying', b'', b'Now Playing', b'', b'', b'')])
    assert fw.fn('addon__opens', C.c_int, C.c_int)(0) == opens  # its chevron
    p.click(0)
    ui = fw.var('source__ui', Ui)
    assert (ui.slot, ui.name) == ((1, b'Foo') if opens else (0, b''))


def test_only_the_source_s_own_files_are_opened_and_its_state_once_a_poll(fw):
    """poll_one reads each running app's file once. The page opens only fm's art. A local start checks
    the other source too in case it started after the poll."""
    src = Source(fw, other=b'name=Other\nsource=1\n', pause_after=0)
    opened = []
    fopen = src.world.fopen
    fw.mock('fw_fopen', lambda p, m, *_: opened.append(C.string_at(p)) or fopen(p, m))
    src.state(b'other', PAUSED_TRACK)
    src.state(b'fm', TRACK + b'cover=1\n')
    src.world.files[b'/tmp/q2-fm.state.jpg'] = GOOD
    src.poll()
    src.poll()
    assert opened.count(b'/tmp/q2-fm.state') == opened.count(b'/tmp/q2-other.state') == 2
    assert [p for p in opened if b'.out' in p] == [b'/tmp/q2-fm.out.tmp', b'/tmp/q2-other.out.tmp']  # each its own, once
    del opened[:]
    Thumbs(fw)
    np = Np(fw, src)
    np.tick()
    assert {p for p in opened if p.startswith(b'/tmp/q2-')} == {b'/tmp/q2-fm.state.jpg'}
    del opened[:]
    fw.fn('ringnav_start_player', C.c_int)()
    assert sorted(p for p in opened if p.startswith(b'/tmp/q2-')) == [b'/tmp/q2-fm.state', b'/tmp/q2-other.state']


# A malformed file.

@pytest.mark.parametrize('raw, plays', [
    (b'title=T\n', False),                                 # no state line
    (b'state=PLAYING\ntitle=T\n', False),                  # its words are lower case
    (b'title=A\0\nstate=playing\n', False),                # a NUL ends the file
    (b'state=playing\ntitle=A\0B\n', True),                # ... the title with it
    (b'state=playing\r\ntitle=T\r\n', False),              # lines end in LF alone
    (b'state=playing', True),                              # no last newline
    (b'state=playing\nduration=-5\nposition=99999999999999999999\nat=-1\ncover=x\n', True),
    (b'', False),                                          # empty
    (None, False),                                         # a directory, or anything else fopen can't read
    (b'\xff\xfe\x00garbage', False),
])
def test_a_malformed_state_file_is_read_safely(fw, raw, plays):
    src = Source(fw)
    if raw is None:
        src.world.dirs[b'/tmp/q2-fm.state'] = []
    else:
        src.state(b'fm', raw)
    src.poll()
    src.poll()
    np = Np(fw, src)
    np.tick()
    assert (owner(fw) == 4) == plays and len(fw.calls('mclSetPcmMode')) == plays
    title = np.w.text.get(np.ui.title, '')
    assert len(title.encode()) < 256


@pytest.mark.parametrize('fields, elapsed, remain', [
    (b'duration=200000\nposition=5000\nat=1000000\n', '0:05', '-3:15'),
    (b'duration=200000\nposition=5000\nat=1000000000\n', '0:05', '-3:15'),     # at in the future: the position as given
    (b'duration=200000\nposition=300000\nat=1000000\n', '3:20', '-0:00'),      # past the end: held there
    (b'position=5000\nat=999000\n', '0:06', ''),                               # live: no end, no time left
    (b'duration=200000\nposition=5000\n', '0:05', '-3:15'),                     # no at: as of the read
])
def test_the_position_is_moved_on_since_at_and_held_to_the_duration(fw, fields, elapsed, remain):
    """now_ms is 1,000,000 here (World's clock_gettime)."""
    src = Source(fw)
    src.heard(b'fm', b'state=playing\ntitle=T\n' + fields)
    np = Np(fw, src)
    assert (np.w.text[np.ui.elapsed], np.w.text[np.ui.remain]) == (elapsed, remain)


def test_an_oversized_state_file_is_read_to_its_cut(fw):
    """poll_one reads 1,534 bytes: a key past them is absent (Q2_FW_SANITIZE=1: nothing past the buffer read)."""
    src = Source(fw)
    src.heard(b'fm', b'state=playing\nartist=Early\npad=' + b'x' * 1600 + b'\ntitle=Late\n')
    assert owner(fw) == 4 and src_(fw).artist == b'Early' and src_(fw).title == b''


def test_a_long_utf8_title_is_cut_on_a_character_at_its_field(fw):
    src = Source(fw)
    src.heard(b'fm', b'state=playing\ntitle=' + 'é'.encode() * 400 + b'\n')
    np = Np(fw, src)
    assert np.w.text[np.ui.title] == 'é' * 127  # 254 bytes: the 255th would split one


# The cover.

class Covers(Thumbs):
    """Stock's thumbnailer reading the file: a picture it decodes (GOOD, or any JPEG with a frame) or nothing.
    ffmpeg, its fallback, never starts."""
    def __init__(self, fw, world):
        super().__init__(fw)
        fw.mock('toolsThumbSpecCover', lambda src, dst, w, h, *_: self.asked.append(C.string_at(src)) or
                int(world.files.get(C.string_at(src), b'').startswith(GOOD[:2])))
        fw.mock('fw_fork', lambda *_: -1)


@pytest.mark.parametrize('cover, shown, stock', [
    (None, False, 1), (b'', False, 1), (b'GIF89a not a picture', False, 1), (GOOD, True, 1),
    (jpeg(3000, 3000) + b'\0' * (5 << 20), False, 0),  # 5 MB over 1024 px: ffmpeg's, never decoded whole in demo
])
def test_the_cover_or_the_placeholder(fw, cover, shown, stock):
    src = Source(fw)
    if cover is not None:
        src.world.files[b'/tmp/q2-fm.state.jpg'] = cover
    src.heard(b'fm', TRACK + b'cover=1\n')
    covers = Covers(fw, src.world)
    np = Np(fw, src, art=166)
    assert np.images()[-1] == ('file:///tmp/q2src.jpg' if shown else 'default_album_flow')
    assert len(covers.asked) == stock and len(fw.calls('fw_fork')) == (cover is not None and not shown)


def test_a_thumbnail_the_page_cannot_load_is_retried_on_a_cover_change(fw):
    src = Source(fw)
    src.world.files[b'/tmp/q2-fm.state.jpg'] = GOOD
    src.heard(b'fm', TRACK + b'cover=1\n')
    covers = Covers(fw, src.world)
    fw.mock('widget_load_image', lambda *_: -1)
    np = Np(fw, src, art=166)
    fw.mock('widget_load_image', lambda *_: 0)
    np.tick()
    assert len(covers.asked) == 1 and np.images()[-1] == 'default_album_flow'
    src.heard(b'fm', TRACK + b'cover=2\n')
    np.tick()
    assert len(covers.asked) == 2 and np.images()[-1] == 'file:///tmp/q2src.jpg'


def test_a_new_cover_is_read_once_a_change(fw):
    src = Source(fw)
    src.world.files[b'/tmp/q2-fm.state.jpg'] = GOOD
    src.heard(b'fm', TRACK)
    covers = Covers(fw, src.world)
    np = Np(fw, src, art=166)
    assert covers.asked == [] and np.images()[-1] == 'default_album_flow'  # no cover= yet
    for raw in (TRACK + b'cover=1\n', TRACK + b'cover=1\n', TRACK + b'cover=2\n', TRACK.replace(b'Song', b'Next') + b'cover=2\n',
                TRACK.replace(b'Song', b'Next') + b'track=7\ncover=2\n'):
        src.heard(b'fm', raw)
        np.tick()
        np.tick()
    assert covers.asked == [b'/tmp/q2-fm.state.jpg'] * 4  # cover=, the title, the track: each a new picture


# The output.

@pytest.mark.parametrize('way, usbvol, level, out', [
    (0, 0, 0, b'plughw:0,0 h40\n'),              # the jack: the DAC applies the volume
    (1, 0, 0, b'plug:bluealsa 40\n'),            # Bluetooth: headset_gain, applied by q2video
    (2, 0, 0, b'usb h40\n'),                     # a USB DAC with its own volume
    (2, 1, -2, b'usb 40\n'),                     # a variable USB volume on one with none: soft
])
def test_the_out_file_names_the_output_whether_it_plays_or_not(fw, mixer, way, usbvol, level, out):
    fw.var('g_usbvol_mode', C.c_ubyte).value = usbvol
    mixer.value = level
    src = Source(fw, way=way)
    src.poll()
    assert src.world.files[b'/tmp/q2-fm.out'] == out and ('rename', b'/tmp/q2-fm.out.tmp', b'/tmp/q2-fm.out') in src.world.log
    assert [s for s in src.sent if s[0] == SINK] == []  # nothing plays: no sink to tell


def test_an_output_change_while_it_plays_rewrites_the_out_file_once_and_tells_the_sink(fw):
    src = playing(fw)
    renames = len(src.world.of('rename'))
    src.way = 1
    gain = fw.fn('headset_gain', C.c_int)()
    src.poll()
    src.poll()
    assert src.world.files[b'/tmp/q2-fm.out'] == b'plug:bluealsa %d\n' % gain
    assert src.world.of('rename')[renames:] == [(b'/tmp/q2-fm.out.tmp', b'/tmp/q2-fm.out')]
    assert [d for p, d, _ in src.sent if p == SINK] == [b'v' + bytes([gain])]


@pytest.mark.parametrize('level, gain', [(0, 100), (128, VOLUME)], ids=['the headset keeps it', 'no absolute volume'])
def test_a_source_on_bluetooth_gets_full_gain_while_the_headset_has_the_volume(fw, level, gain):
    """The app's file (its sink's device and volume) and the sink that plays already: 100, never the volume twice."""
    from test_output_volume import Headset, bt_link
    bt_link(fw)
    src, headset = playing(fw), Headset(fw, level)
    src.way = 1
    headset.btvol(VOLUME, VOLUME)
    src.poll()
    assert src.world.files[b'/tmp/q2-fm.out'] == b'plug:bluealsa %d\n' % gain
    assert [d for p, d, _ in src.sent if p == SINK] == [b'v' + bytes([gain])]


def test_an_out_file_tmp_has_no_room_for_keeps_the_last_one_until_it_can_be_written(fw):
    """An empty file in its place gave the app's q2video no device, and was taken as written, so nothing wrote it again."""
    src = playing(fw)
    out, said = b'/tmp/q2-fm.out', src.world.files[b'/tmp/q2-fm.out']
    src.world.fail_write = lambda name: name == out + b'.tmp'
    src.way = 1
    gain = fw.fn('headset_gain', C.c_int)()
    src.poll()
    src.poll()
    assert src.world.files[out] == said and [d for p, d, _ in src.sent if p == SINK] == []
    src.world.fail_write = lambda name: False
    src.poll()
    assert src.world.files[out] == b'plug:bluealsa %d\n' % gain
    assert [d for p, d, _ in src.sent if p == SINK] == [b'v' + bytes([gain])]


# Power.

@pytest.mark.parametrize('state, held', [(b'playing', True), (b'paused', False), (b'stopped', False)])
def test_standby_and_the_dac_are_held_only_while_it_plays(fw, state, held):
    src = Source(fw)
    dacoff = fw.var('fw_ctx_g_dacoff_time', C.c_int)
    src.heard(b'fm', TRACK)
    src.state(b'fm', TRACK.replace(b'playing', state))
    holds = len(src.holds())
    dacoff.value = 25
    src.poll()
    src.poll()
    assert src.holds()[holds:] == ([(1, 1, 0)] * 2 if held else [])  # never the screen's (its third argument)
    assert dacoff.value == (0 if held else 25)


# Now Playing.

class Np:
    """app's Now Playing (source_open, as its nowplaying row): Widgets' blocks, stock's m:ss, the page's tick."""
    def __init__(self, fw, src, app=b'fm', name=b'FM Box', art=None):
        self.w = Widgets(fw)
        fw.mock('toolsTimeItoa', minutes)
        fw.var('g_backlight_status', C.c_ubyte).value = 1
        self.fw, self.src = fw, src
        self.ui = fw.var('source__ui', Ui)
        if art:
            fw.mock('image_create', lambda parent, *_: self.sized(parent, art))
        fw.fn('source_open', None, C.c_int, C.c_char_p)(src.slot[app], name)

    def sized(self, parent, px):
        w = self.w.image(parent)
        width(w, px)
        return w

    def labels(self):
        return [self.w.text.get(w) for w in (self.top(), self.ui.title, self.ui.artist, self.ui.album, self.ui.detail)]

    def top(self):
        return self.w.kids[self.ui.info][0]

    def images(self):
        return [C.string_at(a[1]).decode() for _, a in self.fw.calls('image_base_set_image') if a[0] == self.ui.art]

    def tick(self):
        self.fw.fn('source__tick', C.c_int, C.c_void_p)(None)


def test_the_flat_page_names_the_app_and_shows_its_track(fw):
    src = Source(fw)
    src.heard(b'fm', TRACK + b'codec=MP3\nbitrate=128\n')
    np = Np(fw, src)
    assert np.ui.ipod == 0 and np.w.shown[np.ui.info] == 1 and np.w.shown[np.ui.msg] == 0
    assert np.labels() == ['FM Box', 'Song', 'Singer', 'Record', 'MP3 128 kbps']
    assert (np.w.text[np.ui.elapsed], np.w.text[np.ui.remain]) == ('0:05', '-3:15')
    src.heard(b'fm', TRACK.replace(b'duration=200000\n', b''))  # live
    np.tick()
    assert np.w.text[np.ui.remain] == '' and np.labels()[4] == ''


def test_the_source_status_glyph_tracks_playback_and_keeps_the_canvas_fill(fw):
    from test_nav_paint import Canvas
    src = playing(fw)
    np = Np(fw, src)
    paint = fw.fn('source_paint', None, C.c_void_p, C.c_void_p)
    bare = Canvas(fw, lcd=False)
    paint(np.ui.glyph, bare.p)
    assert not bare.fills
    canvas = Canvas(fw)
    paint(np.ui.info, canvas.p)
    assert not canvas.fills
    paint(np.ui.glyph, canvas.p)
    assert canvas.fills == [(2 * i, i, 2, 14 - 2 * i, 0xffffffff) for i in range(7)]
    assert canvas.fill == 0xff123456
    src.heard(b'fm', PAUSED_TRACK + b'bitrate=96\n')
    np.tick()
    assert np.labels()[-1] == '96 kbps'
    canvas.fills.clear()
    glyph = np.ui.glyph
    paint(glyph, canvas.p)
    assert canvas.fills == [(x, 0, 4, 14, 0xffffffff) for x in (0, 8)]
    assert canvas.fill == 0xff123456
    fw.fn('source__closed', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    canvas.fills.clear()
    paint(glyph, canvas.p)
    assert not canvas.fills


def test_a_live_source_has_no_elapsed_fill_and_a_short_fill_stays_round(fw):
    from test_nav_paint import Canvas
    src = Source(fw)
    src.heard(b'fm', TRACK.replace(b'duration=200000\n', b''))
    np = Np(fw, src)
    paint = fw.fn('source_paint', None, C.c_void_p, C.c_void_p)
    canvas = Canvas(fw)
    paint(np.ui.bar, canvas.p)
    ((x, y, w, h), track, radius), = canvas.rounded
    assert (x, y, w, radius) == (0, 0, O['SPOT_BAR_W'], h // 2)
    src.heard(b'fm', PAUSED_TRACK.replace(b'position=5000', b'position=1000'))
    np.tick()
    canvas.rounded.clear()
    paint(np.ui.bar, canvas.p)
    assert canvas.rounded[1][0] == (0, 0, h, h) and canvas.rounded[1][1] != track
    assert canvas.fill == 0xff123456


def test_a_classic_source_bar_fits_between_the_times(fw):
    from test_nav_paint import Canvas
    Config(fw, THEME='1')
    src = playing(fw)
    src.heard(b'fm', PAUSED_TRACK.replace(b'position=5000', b'position=100000'))
    np = Np(fw, src)
    width(np.ui.bar, 160)
    canvas = Canvas(fw)
    fw.fn('source_paint', None, C.c_void_p, C.c_void_p)(np.ui.bar, canvas.p)
    assert {x for x, _, w, _, _ in canvas.fills if w == 1} == {0, 159}
    assert max(x + w for x, _, w, _, _ in canvas.fills) == 160
    assert canvas.rows(x=0, w=79) and canvas.rows(x=79, w=81)
    assert not canvas.rounded and canvas.fill == 0xff123456


def test_the_classic_page_takes_the_local_page_s_places_and_its_title_bar_names_the_app(fw):
    Config(fw, THEME='1')
    src = Source(fw)
    src.heard(b'fm', TRACK + b'codec=FLAC\n')
    np = Np(fw, src)
    assert np.ui.ipod == 1 and np.w.shown[np.top()] == 0 and np.w.shown[np.ui.glyph] == 0
    assert np.labels()[1:] == ['Song', 'Singer', 'Record', 'FLAC']
    moved = {a[0] for _, a in fw.calls('widget_move_resize')}
    assert {np.ui.art, np.ui.title, np.ui.artist, np.ui.album, np.ui.detail, np.ui.elapsed, np.ui.remain, np.ui.bar} <= moved
    name = C.create_string_buffer(b'sourcenp_page')
    fw.mock('widget_get_prop_str', lambda *_: C.addressof(name))
    assert fw.fn('bar_title_of', C.c_char_p, C.c_void_p, C.c_void_p)(np.ui.page, None) == b'FM Box'


@pytest.mark.parametrize('close_first', [False, True])
def test_return_leaves_the_page_and_closing_it_forgets_it(fw, close_first):
    np = Np(fw, playing(fw))
    fw.mock('timer_add', lambda *_: 42)
    assert released(fw, 'KEY_RETURN') == 11 and np.ui.leave == 42
    fn, ctx, ms = fw.calls('timer_add')[-1][1][:3]
    assert ms == 0 and not fw.calls('navigator_back')
    if not close_first:
        assert C.CFUNCTYPE(C.c_int, C.c_void_p)(fn)(ctx) == 0 and np.ui.leave == 0
        assert len(fw.calls('navigator_back')) == 1
    fw.fn('source__closed', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert (np.ui.page, np.ui.slot) == (None, 0)
    assert [a[0] for _, a in fw.calls('timer_remove') if a[0] == 42] == ([42] if close_first else [])


# Scrub (q2app seek=1, docs/librespot.md): Centre twice starts it, the wheel moves it 5 s a tick, and a press, Return
# or SCRUB_MS without a tick sends S and the ms to the app; a single press is stock's, the screen off.

def scrubbing(fw, manifest=b'name=FM Box\nsource=1\nseek=1\n'):
    src = Source(fw, fm=manifest)
    src.heard(b'fm', TRACK)
    np = Np(fw, src)
    fw.mock('timer_add', lambda *_: 1)
    press = fw.fn('source_key', C.c_int, C.c_void_p, C.c_uint)
    return src, np, lambda k: press(np.ui.page, k)


@pytest.mark.parametrize('close_first', [False, True])
def test_one_centre_press_on_a_seek_page_turns_off_the_screen_once(fw, close_first):
    src, np, press = scrubbing(fw)
    releases = []
    fw.mock('on_wm_keyup_fun', lambda w, e, *_: releases.append(C.c_uint.from_address(e + O['EVENT_KEY']).value))
    assert press(O['KEY_CENTER']) == 1 and np.ui.press and not releases
    fn, ctx, ms = fw.calls('timer_add')[-1][1][:3]
    assert ms == O['DOUBLE_CLICK_MS']
    if close_first:
        timer = np.ui.press
        fw.fn('source__closed', C.c_int, C.c_void_p, C.c_void_p)(None, None)
        assert timer in [a[0] for _, a in fw.calls('timer_remove')] and not releases
    else:
        assert C.CFUNCTYPE(C.c_int, C.c_void_p)(fn)(ctx) == 0 and releases == [O['KEY_CENTER']]
    assert not np.ui.press and not src.to(b'fm')


def test_a_seek_app_s_page_scrubs_and_sends_s_and_the_ms(fw):
    src, np, press = scrubbing(fw)
    assert np.ui.seek == 1 and press(O['KEY_CENTER']) == 1 and not np.ui.scrub  # a first press waits for a second
    assert press(O['KEY_CENTER']) == 1 and np.ui.scrub
    start = np.ui.scrub_ms
    assert press(O['KEY_NEXT']) == press(O['KEY_NEXT']) == press(O['KEY_PREV']) == 1 and np.ui.scrub_ms == start + 5000
    assert press(O['KEY_CENTER']) == 1 and not np.ui.scrub and src.to(b'fm') == [b'S%d' % (start + 5000)]
    src.world.ms += O['DOUBLE_CLICK_MS'] + 1
    press(O['KEY_CENTER']), press(O['KEY_CENTER'])  # again, then left alone
    assert np.ui.scrub
    src.world.ms += O['SCRUB_MS']
    np.tick()
    assert not np.ui.scrub and src.to(b'fm') == [b'S%d' % (start + 5000), b'S%d' % np.ui.scrub_ms]


def test_the_wheel_moves_the_times_and_the_bar_while_a_source_scrubs(fw):
    from test_peq_page import Canvas
    src, np, press = scrubbing(fw)
    redrawn = []
    fw.mock('widget_invalidate_force', lambda w, *_: redrawn.append(w))
    fw.mock('canvas_fill_rounded_rect', lambda *_: -1)  # no vgcanvas: square corners at the same places
    src.heard(b'fm', PAUSED_TRACK)  # held at 5 s of 200 s
    np.tick()

    def played():
        """The bar's played part as it paints: its colour and width."""
        canvas = Canvas(fw)
        fw.fn('source_paint', None, C.c_void_p, C.c_void_p)(np.ui.bar, canvas.p)
        (_, _, _, bar, _), (color, x, _, w, _) = canvas.rects
        assert bar == O['SPOT_BAR_W'] and x == 0
        return color, w

    def times():
        return np.w.text[np.ui.elapsed], np.w.text[np.ui.remain]
    color, width = played()
    assert times() == ('0:05', '-3:15') and color != 0xffffffff
    press(O['KEY_CENTER'])
    redrawn.clear()
    press(O['KEY_CENTER'])
    assert np.ui.scrub and redrawn == [np.ui.bar] and played() == (0xffffffff, width)  # white at once, in its place
    for _ in range(19):
        press(O['KEY_NEXT'])
    assert times() == ('1:40', '-1:40') and played() == (0xffffffff, O['SPOT_BAR_W'] // 2)
    press(O['KEY_CENTER'])
    assert src.to(b'fm') == [b'S100000'] and played()[0] == color


@pytest.mark.parametrize('end', ['3 s without a tick', 'Return', 'the page closing'])
def test_a_scrub_left_any_other_way_seeks_where_the_wheel_took_it(fw, end):
    src, np, press = scrubbing(fw)
    press(O['KEY_CENTER']), press(O['KEY_CENTER'])
    to = np.ui.scrub_ms + 2 * 5000
    for _ in range(2):
        src.world.ms += O['SCRUB_MS'] - 1
        np.tick()
        press(O['KEY_NEXT'])
    src.world.ms += O['SCRUB_MS'] - 1
    np.tick()
    assert np.ui.scrub and src.to(b'fm') == []  # each tick gave it its whole time again
    if end == 'Return':
        assert released(fw, 'KEY_RETURN') == 11 and not np.ui.leave
    elif end == 'the page closing':
        fw.fn('source__closed', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    else:
        src.world.ms += 1
        np.tick()
    assert not np.ui.scrub and src.to(b'fm') == [b'S%d' % to]


ANOTHER = {'another id': TRACK.replace(b'title=', b'track=2\ntitle='), 'another title': TRACK.replace(b'Song', b'Next'),
           'same title, different artist': TRACK.replace(b'Singer', b'Band'), 'same title, different album': TRACK.replace(b'Record', b'Live')}


@pytest.mark.parametrize('polled', [True, False], ids=['polled', 'not polled yet'])
@pytest.mark.parametrize('end', ['3 s without a tick', 'Centre', 'Return', 'the page closing'])
@pytest.mark.parametrize('track', ANOTHER)
def test_a_scrub_whose_song_is_over_never_seeks_the_next_one(fw, track, end, polled):
    """The song ends while the wheel is on it: the app's next one is left where it is, also when it came after the last poll."""
    src, np, press = scrubbing(fw)
    press(O['KEY_CENTER']), press(O['KEY_CENTER']), press(O['KEY_NEXT'])
    assert np.ui.scrub
    src.state(b'fm', ANOTHER[track])
    if polled:
        src.poll()
    if end == 'Return':
        assert released(fw, 'KEY_RETURN') == 11 and not np.ui.leave
    elif end == 'the page closing':
        fw.fn('source__closed', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    elif end == 'Centre':
        assert press(O['KEY_CENTER']) == 1
    else:
        src.world.ms += O['SCRUB_MS']
        np.tick()
    assert not np.ui.scrub and src.to(b'fm') == []


def test_a_scrub_with_a_track_id_survives_a_tag_update_and_pause(fw):
    src, np, press = scrubbing(fw)
    src.heard(b'fm', ANOTHER['another id'])
    press(O['KEY_CENTER']), press(O['KEY_CENTER']), press(O['KEY_NEXT'])
    src.heard(b'fm', ANOTHER['another id'].replace(b'Record', b'Live').replace(b'playing', b'paused'))
    np.tick()
    assert np.ui.scrub and press(O['KEY_CENTER']) == 1 and src.to(b'fm') == [b'S10000']


def test_the_next_song_shows_its_own_time_at_once_and_can_be_scrubbed(fw):
    src, np, press = scrubbing(fw)
    press(O['KEY_CENTER']), press(O['KEY_CENTER'])
    for _ in range(30):
        press(O['KEY_NEXT'])
    np.tick()
    assert np.w.text[np.ui.elapsed] == '2:35'
    src.heard(b'fm', ANOTHER['another id'].replace(b'duration=200000', b'duration=100000'))
    np.tick()
    assert not np.ui.scrub and (np.w.text[np.ui.elapsed], np.w.text[np.ui.remain]) == ('0:05', '-1:35')
    src.world.ms += O['DOUBLE_CLICK_MS'] + 1
    press(O['KEY_CENTER']), press(O['KEY_CENTER']), press(O['KEY_NEXT']), press(O['KEY_CENTER'])
    assert src.to(b'fm') == [b'S10000']


def test_a_centre_press_as_the_song_ends_the_scrub_leaves_the_screen_on(fw):
    src, np, press = scrubbing(fw)
    press(O['KEY_CENTER']), press(O['KEY_CENTER']), press(O['KEY_NEXT'])
    src.world.ms += O['DOUBLE_CLICK_MS'] + 1
    src.heard(b'fm', ANOTHER['another id'])
    np.tick()
    assert not np.ui.scrub and press(O['KEY_CENTER']) == 1 and not np.ui.press
    src.world.ms += O['DOUBLE_CLICK_MS'] + 1
    assert press(O['KEY_CENTER']) == 1 and np.ui.press  # a later one is a single press again


@pytest.mark.parametrize('end', ['3 s without a tick', 'the page closing'])
def test_a_scrub_never_seeks_another_app_that_took_the_sound(fw, end):
    src = Source(fw, fm=b'name=FM Box\nsource=1\nseek=1\n', other=b'name=Other\nsource=1\nseek=1\n')
    src.heard(b'fm', TRACK)
    np = Np(fw, src)
    fw.mock('timer_add', lambda *_: 1)
    press = fw.fn('source_key', C.c_int, C.c_void_p, C.c_uint)
    press(np.ui.page, O['KEY_CENTER']), press(np.ui.page, O['KEY_CENTER'])
    assert np.ui.scrub
    src.heard(b'other', TRACK)  # the same song by name
    src.sent.clear()
    src.world.ms += O['SCRUB_MS']
    np.tick() if end[0] == '3' else fw.fn('source__closed', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert not np.ui.scrub and src.sent == []


@pytest.mark.parametrize('next_state', [TRACK.replace(b'playing', b'stopped'), TRACK.replace(b'duration=200000', b'duration=0')])
def test_a_scrub_needs_a_track_still_open_for_seeking(fw, next_state):
    src, np, press = scrubbing(fw)
    press(O['KEY_CENTER']), press(O['KEY_CENTER']), press(O['KEY_NEXT'])
    src.state(b'fm', next_state)
    src.world.ms += O['SCRUB_MS']
    np.tick()
    assert not np.ui.scrub and src.to(b'fm') == []


@pytest.mark.parametrize('timeout', [False, True])
@pytest.mark.parametrize('classic', [False, True])
def test_a_station_s_start_drops_the_scrub(fw, timeout, classic):
    from test_station import Stn  # it imports this file
    if classic:
        Config(fw, THEME='1')
    src, np, press = scrubbing(fw)
    press(O['KEY_CENTER']), press(O['KEY_CENTER']), press(O['KEY_NEXT'])
    src.world.files[b'/tmp/q2-fm.stations'] = b'#Q2STATIONS/1\nhttp://one/a\tOne\n'
    fw.mock('fw_fork', lambda *_: 4242)
    assert fw.fn('stations_play', C.c_int, C.c_char_p, C.c_char_p, C.c_char_p)(b'/tmp/q2-fm.stations', b'fm', b'FM')
    if timeout:
        src.world.ms += O['SCRUB_MS']  # the scrub ends before the page has seen the station
    np.tick()
    assert fw.var('station__stn', Stn).pid == 4242 and np.ui.station and not np.ui.scrub
    assert np.w.text[np.ui.elapsed] != '0:10' and src.to(b'fm') == [b's']
    assert press(O['KEY_CENTER']) == 0
    if classic:
        assert np.images()[-1] == 'default_album_flow'


def test_without_seek_1_the_page_s_keys_stay_stock_s(fw):
    src, np, press = scrubbing(fw, b'name=FM Box\nsource=1\n')
    assert np.ui.seek == 0 and press(O['KEY_CENTER']) == press(O['KEY_CENTER']) == press(O['KEY_NEXT']) == 0
    assert not np.ui.scrub and src.to(b'fm') == []


def released(fw, key):
    """The page's key release: 11 when it is the page's."""
    return fw.fn('source__keyup', C.c_int, C.c_void_p, C.c_void_p)(None, key_event(O[key]))


def test_a_seek_app_s_page_only_opened_and_left_sends_nothing(fw):
    """The wheel is stock's volume there, and neither the page's ticks nor leaving it moves the song."""
    src, np, press = scrubbing(fw)
    for _ in range(20):
        src.world.ms += 250
        np.tick()
    assert press(O['KEY_NEXT']) == press(O['KEY_PREV']) == 0 and released(fw, 'KEY_RETURN') == 11
    fw.fn('source__closed', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert src.to(b'fm') == []


@pytest.mark.parametrize('at, turns, sent', [(5000, 'KEY_NEXT', b'S10000'), (5000, 'KEY_PREV', b'S0'), (3000, 'KEY_PREV', b'S0'),
                                             (198000, 'KEY_NEXT', b'S200000')])
def test_a_scrub_starts_where_the_song_is_and_stops_at_its_ends(fw, at, turns, sent):
    src, np, press = scrubbing(fw)
    src.heard(b'fm', PAUSED_TRACK.replace(b'position=5000', b'position=%d' % at))
    press(O['KEY_CENTER']), press(O['KEY_CENTER'])
    np.tick()
    assert np.ui.scrub_ms == at and press(O[turns]) == 1
    assert released(fw, turns) == press(O['KEY_FWD_BTN']) == 0 and src.to(b'fm') == []  # neither seeks nor moves it
    src.world.ms += O['SCRUB_MS']
    np.tick()
    assert src.to(b'fm') == [sent]


@pytest.mark.parametrize('what', ['another page on top', 'another source', 'stopped', 'live'])
def test_the_page_s_keys_seek_only_the_app_it_shows_and_a_song_with_a_length(fw, what):
    src = Source(fw, fm=b'name=FM Box\nsource=1\nseek=1\n', other=b'name=Other\nsource=1\nseek=1\n')
    src.heard(b'fm', TRACK)
    np = Np(fw, src)
    fw.mock('timer_add', lambda *_: 1)
    top = np.ui.page
    if what == 'another page on top':
        top = block(fw)
    elif what == 'another source':
        src.heard(b'other', TRACK)
    else:
        src.heard(b'fm', b'state=stopped\nduration=200000\n' if what == 'stopped' else TRACK.replace(b'duration=200000\n', b''))
    src.sent.clear()
    press = fw.fn('source_key', C.c_int, C.c_void_p, C.c_uint)
    assert [press(top, O[k]) for k in ('KEY_CENTER', 'KEY_CENTER', 'KEY_NEXT', 'KEY_CENTER')] == [0] * 4
    assert src.sent == [] and not np.ui.scrub


# An action's ok reply "nowplaying" (caps word nowplaying) opens a source app's Now Playing over its list, no toast.

@pytest.mark.parametrize('manifest, opens', [(b'name=Foo\nsource=1\n', 1), (b'name=Foo\n', 0)])
def test_a_nowplaying_reply_opens_a_source_s_page_over_its_list(fw, manifest, opens):
    p = Page(fw, manifest)
    Widgets(fw)
    p.answer(rows=[(b'action', b'play', b'Song', b'', b'ctx', b'')])
    p.click(0)
    p.answer(msg=b'nowplaying')
    ui = fw.var('source__ui', Ui)
    assert (ui.slot, ui.name) == ((1, b'Foo') if opens else (0, b''))
    assert p.toasts == ([] if opens else [b'nowplaying']) and p.pg.depth == 1


def test_the_status_bar_and_the_player_file_follow_the_source(fw, mcl):
    src = playing(fw)
    text = block(fw, size=4096)
    fw.fn('addon_player__state_text', C.c_uint, C.c_void_p, C.c_uint)(text, 4096)
    assert fw.fn('bar_status', C.c_int)() == PLAYING and b'\nowner=source\n' in C.string_at(text)
    src.heard(b'fm', PAUSED_TRACK)
    assert fw.fn('bar_status', C.c_int)() == PAUSED


class Trip:
    """Local music and fm's source taking the output from each other, with stock's player as it answers: a stop
    leaves it stopped, a start playing. What each of the four that must agree says: who has the keys, the status
    bar, the player file's owner and status (a companion app's view), and what was done to the sound."""
    def __init__(self, fw, **kw):
        self.fw, self.src = fw, Source(fw, **kw)
        self.src.alive[SINK] = False  # no sink before the source first plays
        self.text = block(fw, size=4096)
        fw.mock('player_stop', lambda *_: setattr(self.src, 'status', STOPPED))
        fw.mock('stock_start_player_trampoline', lambda *_: setattr(self.src, 'status', PLAYING) or 0)
        fw.mock('player_play_pause', lambda *_: setattr(self.src, 'status', PAUSED if self.src.status == PLAYING else PLAYING))

    def says(self):
        """(the keys' owner, the status bar, the player file's owner; with no queue loaded here, local music's
        reads none)."""
        self.fw.fn('addon_player__state_text', C.c_uint, C.c_void_p, C.c_uint)(self.text, 4096)
        said = re.findall(rb'\nowner=(\w+)\n', C.string_at(self.text))
        return owner(self.fw), self.fw.fn('bar_status', C.c_int)(), said[0]

    def count(self, *names):
        return [len(self.fw.calls(n)) for n in names]

    def local(self):
        """A local track starts; the next poll."""
        self.fw.fn('ringnav_start_player', C.c_int)()
        self.src.poll()

    def source(self, raw=TRACK):
        self.src.alive[SINK] = self.src.sink_after is not None and b'state=playing' in raw
        self.src.heard(b'fm', raw)


@pytest.mark.parametrize('laps', (1, 2, 3))
def test_local_music_to_a_source_and_back_agree_on_every_lap(fw, mcl, laps):
    """The round trip, as many times over: the source stops local music once and takes the keys, the bar and the
    player file; a local track tells it to stop once, waits for it, and takes all three back; and the next poll
    changes nothing. Its sink closes the device 600 ms after it is told to stop, later than it says paused."""
    t = Trip(fw, pause_after=100, sink_after=600)
    started = []
    fw.mock('stock_start_player_trampoline', lambda *_: started.append(t.src.alive[SINK]) or setattr(t.src, 'status', PLAYING) or 0)
    t.local()
    assert t.says() == (1, PLAYING, b'none')
    for lap in range(1, laps + 1):
        t.source()
        assert t.says() == (4, PLAYING, b'source') and t.src.status == STOPPED
        assert t.count('player_stop', 'mclSetPcmMode') == [lap, lap]
        key(fw, KEY_PLAY), key(fw, KEY_FWD_BTN), key(fw, KEY_BACK_BTN)
        assert t.src.to(b'fm')[-3:] == [b'p', b'n', b'b'] and not fw.calls('player_play_pause')
        t.src.poll()
        assert t.count('player_stop') == [lap] and t.says() == (4, PLAYING, b'source')
        t.local()
        assert t.says() == (1, PLAYING, b'none') and t.src.to(b'fm').count(b's') == lap
        assert t.count('stock_start_player_trampoline') == [lap + 1]
        holds = len(t.src.holds())
        t.src.poll()
        assert t.says() == (1, PLAYING, b'none') and len(t.src.holds()) == holds and t.count('player_stop') == [lap]
    assert not any(started)  # the source's sink had let the device go at every local start
    key(fw, KEY_PLAY)
    assert len(fw.calls('player_play_pause')) == 1 and t.src.status == PAUSED and t.says() == (1, PAUSED, b'none')


def test_a_source_played_again_before_the_next_poll_takes_the_output_back(fw, mcl):
    """A local track stopped the source and it was played again inside one poll: the poll that finds it playing
    stops local music, so two players never share the output."""
    t = Trip(fw, pause_after=100)
    t.source()
    t.fw.fn('ringnav_start_player', C.c_int)()
    assert b'state=paused' in t.src.world.files[b'/tmp/q2-fm.state'] and t.says() == (1, PLAYING, b'none')
    t.source()
    assert t.says() == (4, PLAYING, b'source') and t.src.status == STOPPED


def test_a_paused_source_leaves_the_keys_to_local_music_once_it_plays(fw, mcl):
    """The source paused from elsewhere (no s from the Q2), then a local track: local music has the keys, and the
    source played again from elsewhere takes them back and stops it."""
    t = Trip(fw)
    t.source()
    t.source(PAUSED_TRACK)
    assert t.says() == (4, PAUSED, b'source')
    t.local()
    assert t.says() == (1, PLAYING, b'none') and t.src.to(b'fm') == []
    t.source()
    assert t.says() == (4, PLAYING, b'source') and t.src.status == STOPPED


@pytest.mark.parametrize('end', (b'state=stopped\n', b'state=none\n', b''))
def test_a_source_whose_queue_ended_gives_the_keys_back_to_local_music(fw, mcl, end):
    """The source's last track over (its file says stopped, none or nothing): Play/Pause is local music's again."""
    t = Trip(fw)
    t.local()
    t.source()
    t.source(end)
    assert t.says()[0] == 1 and t.says()[2] == b'none'
    key(fw, KEY_PLAY)
    assert len(fw.calls('player_play_pause')) == 1 and t.src.to(b'fm') == []


def test_the_code_names_no_card_app():
    """source.c's strings name no app (its files are /tmp/q2-<id>.*, the id the card's), and nothing in patch/ names
    q2-radio."""
    code = (ROOT/'patch'/'source.c').read_text()
    strings = re.findall(r'"((?:[^"\\]|\\.)*)"', re.sub(r'/\*.*?\*/', '', code, flags=re.S))
    assert strings and not [s for s in strings if re.search(r'radio|spotify|librespot|deck|podcast|q2-[a-z]', s, re.I)]
    assert not [p.name for p in ROOT.glob('patch/*') if p.is_file() and 'q2-radio' in p.read_text(errors='replace')]
