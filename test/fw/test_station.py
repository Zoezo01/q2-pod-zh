"""station.c (docs/internals.md#station-player): a source app's URL mode. A card app with q2app source=1 names its own
/tmp/q2-<id>.stations in its .play (addon.c stream_poll); the station player plays the list (stations_play, q2video -r),
reads q2video's state (station_poll) and takes the media keys (station_media); the generic Now Playing (source.c) shows
the station under the app's name (station_now), with a heart whose taps go to the app's fav.log (station_fav)."""
import ctypes as C
import gc

import pytest

import ipod
from conftest import O, Config, Game, heap
from test_addon import S_DONE, S_WAIT, World, ap, execl, sm
from test_headset import Hs
from test_source import TRACK, Source, Ui, minutes, owner

STATIONS = [('Alpha', 'http://a.example/live'), ('Beta', 'https://b.example/128.mp3'), ('Gamma', 'http://c.example/')]
LIST, PLAY, STATE = b'/tmp/q2-a.stations', b'/tmp/q2-a.play', b'/tmp/q2station.state'
FAVLOG = b'/mnt/mmc/.a/fav.log'
Q2VIDEO = b'/usr/bin/q2video'
KEY_PLAY, KEY_BACK_BTN, KEY_FWD_BTN, KEY_RETURN = O['KEY_PLAY'], O['KEY_BACK_BTN'], O['KEY_FWD_BTN'], O['KEY_RETURN']
EVT_DESTROY, EVT_CLICK, EVT_KEY_UP, EVENT_KEY, W_PARENT = (O[k] for k in ('EVT_DESTROY', 'EVT_CLICK', 'EVT_KEY_UP',
                                                                          'EVENT_KEY', 'W_PARENT'))
RET_REPEAT = 8
PLAYING = b'state=playing\ntitle=Air - Highway Song\ncodec=MP3\nbitrate=128\nat=440000\nerror=\n'  # at: 60 s ago


class List(C.Structure):
    _fields_ = [('buf', C.c_void_p), ('n', C.c_int), ('name', C.c_uint * 200), ('url', C.c_uint * 200)]

    def stations(self):
        return [(self.at(self.name[i]), self.at(self.url[i])) for i in range(self.n)]

    def at(self, off):
        return C.string_at((self.buf or 0) + off).decode()


class Stn(C.Structure):
    _fields_ = [('pid', C.c_int), ('sock', C.c_int), ('active', C.c_int), ('at', C.c_int), ('wait', C.c_int),
                ('polled', C.c_uint), ('volume', C.c_uint), ('list', List), ('state', C.c_char * 12),
                ('title', C.c_char * 256), ('codec', C.c_char * 16), ('bitrate', C.c_char * 16), ('error', C.c_char * 64),
                ('since', C.c_ulonglong), ('serial', C.c_uint), ('id', C.c_char * 16), ('name', C.c_char * 32),
                ('fav', C.c_ubyte * 200)]


def stn(fw):
    return fw.var('station__stn', Stn)


def stations(rows, header=b'#Q2STATIONS/1\tstart=1'):
    return header + b'\n' + b''.join(f'{u}\t{n}\n'.encode() for n, u in rows)


def listed(start):
    return stations(STATIONS, header=b'#Q2STATIONS/1\tstart=%d' % start)


class Player:
    """q2video: fork's pid (0 when it can't start) and the keys on its socket; waitpid says whether it ended, and
    reaped which ones it ended for. events: forks and datagrams in order."""
    def __init__(self, fw, pid=4242, ends=True):
        self.fw, self.pid, self.ends, self.started, self.killed, self.sent = fw, pid, ends, [], [], []
        self.reaped, self.events = [], []
        fw.mock('fw_fork', self.fork)
        fw.mock('fw_socket', lambda *_: 9)
        fw.mock('fw_waitpid', self.waitpid)
        fw.mock('chapter_kill', lambda pid, sig, *_: self.killed.append((pid, sig)))
        fw.mock('fw_sendto', self.sendto)

    def fork(self, *_):
        self.started.append(self.pid)
        self.events.append('fork')
        return self.pid or -1

    def waitpid(self, pid, status, flags, *_):
        ended = self.ends or not flags
        if ended:
            self.reaped.append(pid)
        return pid if ended else 0

    def sendto(self, s, data, n, flags, to, *_):
        # the datagram and its address are on the caller's stack: read as sent
        self.sent.append((C.string_at(to + 2), C.string_at(data, n)))
        self.events.append(self.sent[-1])
        return n

    def keys(self):
        return [data for path, data in self.sent if path == b'/tmp/q2station.sock']


class Widgets:
    """AWTK's constructors each a fresh zeroed widget with its parent; labels' text as set, read back. made: each
    widget alive by its constructor, parent and box; names: widget_set_name's; ints: widget_set_prop_int's, read back,
    set: each in order; strs and styles likewise. All read as the call is made: a key or value may be on the caller's
    stack."""
    def __init__(self, fw):
        self.fw, self.blocks, self.text, self.made, self.names = fw, [], {}, {}, {}
        self.ints, self.set, self.strs, self.styles = {}, [], {}, {}
        for name in ('window_create', 'scroll_view_create', 'list_item_create', 'image_create', 'hscroll_label_create',
                     'list_view_create', 'button_create', 'label_create'):
            fw.mock(name, lambda parent, x, y, w, h, *_, kind=name: self.new(parent, kind, (x, y, w, h)))
        fw.mock('widget_factory_create_widget',
                lambda f, kind, parent, x, y, w, *_: self.new(parent, C.string_at(kind).decode(), (x, y, w)))
        fw.mock('widget_set_text_utf8', lambda w, s, *_: self.text.__setitem__(w, C.string_at(s).decode()))
        fw.mock('widget_get_text_utf8', self.get)
        fw.mock('widget_set_name', lambda w, s, *_: self.names.__setitem__(w, C.string_at(s).decode()))
        fw.mock('widget_set_prop_int', self.set_int)
        fw.mock('widget_get_prop_int', lambda w, key, default, *_: self.ints.get((w, C.string_at(key)), default) if w else default)
        fw.mock('widget_set_prop_str', lambda w, key, v, *_: self.strs.__setitem__((w, C.string_at(key)), v and C.string_at(v)))
        fw.mock('widget_use_style', lambda w, s, *_: self.styles.setdefault(w, []).append(C.string_at(s)))

    def set_int(self, w, key, v, *_):
        self.set.append((w, C.string_at(key), C.c_int(v).value))
        self.ints[self.set[-1][:2]] = self.set[-1][2]

    def new(self, parent, kind='', box=()):
        self.blocks.append(C.create_string_buffer(0x200))
        C.c_void_p.from_address(C.addressof(self.blocks[-1]) + W_PARENT).value = parent
        self.made[C.addressof(self.blocks[-1])] = (kind, parent, tuple(C.c_int(v).value for v in box))
        return C.addressof(self.blocks[-1])

    def get(self, w, out, n, *_):
        s = self.text.get(w, '').encode()
        C.memmove(out, s + b'\0', len(s) + 1)
        return 0

    def under(self, parent, kind=''):
        """parent's widgets in the order made, of kind if given."""
        return [w for w, (k, p, _) in self.made.items() if p == parent and kind in ('', k)]


class Url:
    """Apps a (Radio App, q2app source=1 unless said) and b (Other, no source) in addon.c's slots, a's .play asking for
    its station list; World's files and clock, sleep_ms passing it on; stream_poll's passes for an app, each running the
    start it asked the UI loop for; q2video (Player); the timers armed, by id, until removed or run to anything but
    RET_REPEAT; a library scan's window up when the test says."""
    def __init__(self, fw, body=None, play=b'1 /tmp/q2-a.stations\n', source=1, pid=4242):
        self.fw, self.timers, self.dead, self.windows = fw, [], set(), set()
        self.world = World(fw, {PLAY: play}, now=500)
        if body is not None:
            self.world.files[LIST] = body
        fw.mock('timer_add', lambda fn, ctx, ms, *_: self.timers.append((fn, ms)) or len(self.timers))
        fw.mock('timer_remove', lambda t, *_: self.dead.add(t))
        fw.mock('sleep_ms', lambda ms, *_: setattr(self.world, 'ms', self.world.ms + ms))
        fw.mock('navigator_window_is_exist', lambda name, *_: C.string_at(name) in self.windows)
        for slot, (app, name, src) in enumerate(((b'a', b'Radio App', source), (b'b', b'Other', 0))):
            a = ap(fw).a[slot]
            a.id, a.name, a.source = app, name, src
        ap(fw).n = 2
        self.player = Player(fw, pid)
        self.w, self.toasts, self.ui = Widgets(fw), [], fw.var('source__ui', Ui)
        fw.mock('navigator_to_with_context', lambda name, info, *_: self.toasts.append(C.string_at(info + 8).decode()))
        fw.mock('toolsTimeItoa', minutes)

    def fn(self, name):
        return C.cast(getattr(self.fw.lib, name), C.c_void_p).value

    def live(self, name):
        """The ids of name's timers still armed."""
        return [k for k, (f, _) in enumerate(self.timers, 1) if f == self.fn(name) and k not in self.dead]

    def run(self, name):
        """The newest timer running name, as the next loop pass would; there must be one armed."""
        armed = self.live(name)
        assert armed, f'no {name} timer armed'
        result = C.CFUNCTYPE(C.c_int, C.c_void_p)(self.timers[armed[-1] - 1][0])(None)
        if result != RET_REPEAT:
            self.dead.add(armed[-1])
        return result

    def poll(self, slot=0):
        """stream_poll's pass for slot's app, then the UI loop running the start it asked for: whether it did."""
        self.fw.fn('addon__stream_poll', None, C.c_void_p)(C.addressof(ap(self.fw).a[slot]))
        asked = self.live('addon__urls_start')
        for t in asked:
            self.run('addon__urls_start')
        return bool(asked)

    def play(self, body, play=b'2 /tmp/q2-a.stations\n', slot=0):
        """The app's next list and .play, and a pass."""
        self.world.files[LIST] = body
        self.world.files[b'/tmp/q2-%s.play' % ap(self.fw).a[slot].id] = play
        return self.poll(slot)

    def tick(self):
        """The page's timer, the screen on."""
        self.fw.var('g_backlight_status', C.c_ubyte).value = 1
        return self.run('source__tick')

    def shown(self):
        """The page's name, title, artist, album, detail and times, as a station: name, station, artist, song,
        stream."""
        return [self.w.text.get(getattr(self.ui, k), '') for k in ('top', 'title', 'artist', 'album', 'detail',
                                                                   'elapsed', 'remain')]

    def stream(self, raw, ms=500):
        """q2video's q2station.state, and station_poll's read of it ms on; then the page's tick."""
        self.world.files[STATE] = raw
        self.world.ms += ms
        poll(self.fw)
        self.tick()

    def visible(self, w):
        return [a[1] for _, a in self.fw.calls('widget_set_visible') if a[0] == w][-1]

    def images(self, w):
        return [C.string_at(a[1]).decode() for _, a in self.fw.calls('image_base_set_image') if a[0] == w]

    def handler(self, w, event):
        (fn, ctx), = [(fn, ctx) for _, (ww, evt, fn, ctx, *_) in self.fw.calls('widget_on') if ww == w and evt == event][-1:]
        return lambda e=0: C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, e)

    def key(self, page, key=KEY_RETURN):
        event = C.create_string_buffer(0x40)
        C.c_int.from_buffer(event, EVENT_KEY).value = key
        self.handler(page, EVT_KEY_UP)(C.addressof(event))


def url(fw, start=1, pid=4242, ends=True):
    """The app's list playing from start, its page up."""
    u = Url(fw, listed(start), pid=pid)
    u.player.ends = ends
    assert u.poll()
    return u


def media(fw, key):
    return fw.fn('station_media', C.c_int, C.c_uint)(key)


def poll(fw):
    fw.fn('station_poll', None)()


def due(fw):
    """The next station_poll a period on from the last."""
    stn(fw).polled -= 500


# The station plays.

@pytest.mark.parametrize('way, usbvol, mixer, steps, argv', [
    (0, 0, 0, ['player_stop', 'config_outputchannel', 'mclSetPcmMode', 'mclSetMute', 'fork'], [b'plughw:0,0']),
    (1, 0, 0, ['player_stop', 'fork'], [b'plug:bluealsa', b'40']),  # Bluetooth: hciplayer's soft volume, no DAC
    (2, 0, 0, ['player_stop', 'fork'], [b'usb', b'h40']),           # a USB DAC with its own volume
])
def test_the_apps_station_plays_in_q2video_on_the_output_once_the_player_lets_go(fw, way, usbvol, mixer, steps, argv):
    u = Url(fw, stations(STATIONS))
    fw.mock('mclGetOutputWay', lambda *_: way)
    fw.var('g_volume', C.c_ubyte).value = 40
    fw.var('g_usbvol_mode', C.c_ubyte).value = usbvol
    order = []
    for name in ('player_stop', 'config_outputchannel', 'mclSetPcmMode', 'mclSetMute'):
        fw.mock(name, lambda *_, n=name: order.append(n) or 0)
    fw.mock('fw_fork', lambda *_: order.append('fork') or 0)  # the child's side
    exits = []
    fw.mock('child_exit', lambda status, *_: exits.append(status))
    calls = execl(fw)
    assert u.poll()
    assert calls == [[Q2VIDEO, Q2VIDEO, b'-r', argv[0], b'https://b.example/128.mp3', *argv[1:]]] and exits == [127]
    assert order[order.index('player_stop'):] == steps


def test_the_list_plays_on_the_station_player_and_nothing_is_kept_on_the_card(fw):
    """The station started, the list behind it for the side buttons, the app's id and name with it; the media keys are
    the station's. No Radio folder, no .last: the app keeps what it wants kept."""
    u = Url(fw, stations(STATIONS))
    assert u.poll() and sm(fw).state == S_DONE
    s = stn(fw)
    assert u.player.started == [4242] and (s.pid, s.active, s.at) == (4242, 1, 1) and s.list.stations() == STATIONS
    assert (s.id, s.name, s.state, s.serial) == (b'a', b'Radio App', b'connecting', 1)
    assert fw.fn('media_owner', C.c_int)() == 3 and fw.fn('station_status', C.c_int)() == 2
    assert not [p for p in [*u.world.written, *u.world.files] if p.startswith(b'/mnt/mmc/Radio')]


@pytest.mark.parametrize('start, key, then', [(1, KEY_FWD_BTN, 2), (1, KEY_BACK_BTN, 0), (2, KEY_FWD_BTN, 0),
                                             (0, KEY_BACK_BTN, 2)],
                         ids=['next', 'previous', 'next from the last', 'previous from the first'])
def test_the_side_buttons_step_through_the_apps_list_round_its_ends(fw, start, key, then):
    u = url(fw, start)
    assert media(fw, key) == 1 and stn(fw).at == then and u.player.keys() == [b'q'] and len(u.player.started) == 2


def test_play_pause_stops_the_apps_station_and_plays_it_again(fw):
    u = url(fw)
    assert media(fw, KEY_PLAY) == 1 and u.player.keys() == [b'q'] and stn(fw).pid == 0 and stn(fw).state == b'stopped'
    assert stn(fw).active == 1 and [a for a, *_ in u.world.of('unlink')][-1] == STATE
    assert media(fw, KEY_PLAY) == 1 and stn(fw).pid == 4242 and stn(fw).at == 1 and len(u.player.started) == 2


def test_a_station_that_can_t_start_says_so(fw):
    url(fw, pid=0)
    assert stn(fw).pid == 0 and stn(fw).state == b'error' and fw.fn('station_status', C.c_int)() == 3


@pytest.mark.parametrize('key', [218, 172, 173, KEY_RETURN])
def test_other_keys_are_not_the_station_s(fw, key):
    url(fw)
    assert media(fw, key) == 0


def test_once_another_player_took_over_the_keys_are_theirs(fw):
    u = url(fw)
    fw.fn('station_stop', None)()
    assert stn(fw).active == 0 and u.player.keys() == [b'q'] and media(fw, KEY_PLAY) == 0
    assert fw.fn('station_status', C.c_int)() == 0


def test_a_q2video_that_won_t_quit_is_killed_after_1_5_s(fw):
    u = url(fw, ends=False)
    media(fw, KEY_PLAY)
    assert u.player.killed == [(4242, 9)] and stn(fw).pid == 0
    sleeps = [a[0] for _, a in fw.calls('sleep_ms')]
    assert set(sleeps) == {20} and 1500 <= 20 * len(sleeps) <= 1520


@pytest.mark.parametrize('active, pid, playing, then', [(1, 4242, 0, 'q'), (1, 0, 1, 'start'), (1, 4242, 1, None),
                                                        (1, 0, 0, None), (0, 0, 1, None)])
def test_set_playing(fw, active, pid, playing, then):
    u = url(fw)
    if not pid:
        media(fw, KEY_PLAY)
    stn(fw).active = active
    started, keys = len(u.player.started), len(u.player.keys())
    fw.fn('station_set_playing', None, C.c_int)(playing)
    assert (u.player.keys()[keys:], len(u.player.started) - started) == {'q': ([b'q'], 0), 'start': ([], 1), None: ([], 0)}[then]


def test_a_q2video_that_quits_when_asked_is_not_killed(fw):
    u = url(fw)
    media(fw, KEY_PLAY)
    assert u.player.keys() == [b'q'] and u.player.killed == [] and u.player.reaped == [4242]


def test_a_killed_q2video_is_waited_for(fw):
    """kill -9, then a waitpid that waits: no zombie left behind."""
    u = url(fw, ends=False)
    media(fw, KEY_PLAY)
    assert u.player.killed == [(4242, 9)] and u.player.reaped == [4242]


@pytest.mark.parametrize('stall, killed', [(1499, False), (1500, True)])
def test_q2video_has_until_1_5_s_after_the_q(fw, stall, killed):
    """The UI thread stalled after the q: still under STATION_QUIT_MS, q2video gets another look (and has gone by
    then); at 1.5 s it is killed."""
    u = url(fw, ends=False)
    sleeps = []

    def sleep(ms, *_):
        sleeps.append(ms)
        u.world.ms += stall if len(sleeps) == 1 else ms
        u.player.ends = len(sleeps) > 1
    fw.mock('sleep_ms', sleep)
    media(fw, KEY_PLAY)
    assert bool(u.player.killed) == killed and stn(fw).pid == 0


def test_a_station_started_or_stopped_by_hand_is_the_user_s_choice(fw):
    """headset_manual: a headset's resume (a bud back in) is the user's to cancel by any manual command."""
    hs = fw.var('headset__hs', Hs)
    before = hs.epoch
    url(fw)
    started = hs.epoch
    media(fw, KEY_PLAY)
    assert before < started < hs.epoch


def test_q2video_starts_once_the_player_lets_go_of_the_pcm(fw):
    order = []
    for name in ('player_stop', 'mclSetMute', 'fw_fork'):
        fw.mock(name, lambda *_, n=name: order.append(n) or (4321 if n == 'fw_fork' else 0))
    fw.mock('mclGetOutputWay', lambda *_: 0)
    start = fw.fn('station__start', C.c_int, C.c_char_p)
    assert start(b'http://r.example/a') == 4321 and order == ['player_stop', 'mclSetMute', 'fw_fork']
    order.clear()
    fw.mock('mclGetOutputWay', lambda *_: 1)  # Bluetooth: the DAC left alone
    assert start(b'http://r.example/a') == 4321 and order == ['player_stop', 'fw_fork']
    fw.mock('fw_fork', lambda *_: -1)
    assert start(b'http://r.example/a') == 0  # no process


def test_a_login_others_can_read_is_root_s_alone_before_a_station_starts(fw):
    """Its ffmpeg, the card apps' user, reads what a server sends; stock writes a new Tidal login 644."""
    order: list[tuple] = []
    def stat(_, path, info, *__):
        C.c_uint.from_address(info + 20).value = 0o100644  # st_mode
        return -(C.string_at(path) != b'/mnt/data/tidal.conf')
    fw.mock('fw___xstat', stat)
    fw.mock('cf_syscall', lambda nr, path, mode, *_: order.append((nr, C.string_at(path), mode)) or 0)
    fw.mock('fw_execl', lambda path, *_: order.append((C.string_at(path),)) or -1)
    fw.mock('fw_fork', lambda *_: 0)  # the child's side
    fw.mock('child_exit', lambda *_: None)
    fw.fn('station__start', C.c_int, C.c_char_p)(b'http://r.example/a')
    assert order == [(4015, b'/mnt/data/tidal.conf', 0o600), (Q2VIDEO,)]  # chmod


def test_q2video_after_a_queue_s_end_starts_once_hciplayer_closes_the_pcm_it_kept(fw):
    """Stopped, stock's stop sends hciplayer nothing: mcl-orderstop closes the PCM the queue's natural end left open."""
    order = []
    for name in ('player_stop', 'mclOrderStop', 'mclSetMute', 'fw_fork'):
        fw.mock(name, lambda *_, n=name: order.append(n) or (4321 if n == 'fw_fork' else 0))
    fw.mock('mclGetPlayStatus', lambda *_: 1)
    fw.mock('mclGetOutputWay', lambda *_: 0)
    assert fw.fn('station__start', C.c_int, C.c_char_p)(b'http://r.example/a') == 4321
    assert order == ['mclOrderStop', 'mclSetMute', 'fw_fork']


# What an app's list may hold: shell syntax, a path out of its folder, an option's shape.
HOSTILE = ["'; reboot #", '$(reboot)', '`reboot`', '../../etc/passwd', '-r', '--help']


@pytest.mark.hostile('station.c:start')
def test_a_hostile_station_url_is_one_argument_of_q2video_and_no_shell_s(fw):
    """start's exec. A station's URL is http:// or https:// (stations_play), and it is q2video's one argument after -r
    and the device, byte for byte: q2video reads its arguments by place (video.c main) and gives ffmpeg the URL after
    -i, so there it is no option, device or volume. No shell runs for it."""
    urls = [f'http://r.example/{h}' for h in HOSTILE]
    rows = [(f'S{i}', u) for i, u in enumerate(HOSTILE + urls + [f'{h}://r.example/' for h in HOSTILE])]
    u = Url(fw, stations(rows, header=b'#Q2STATIONS/1\tstart=0'))
    fw.mock('fw_fork', lambda *_: 0)  # the child's side
    fw.mock('child_exit', lambda *_: 0)  # where the exec's return ends here
    calls = execl(fw)
    assert u.poll() and stn(fw).list.stations() == [(f'S{i + len(HOSTILE)}', x) for i, x in enumerate(urls)]
    for _ in urls[1:]:
        media(fw, KEY_FWD_BTN)
    assert calls == [[Q2VIDEO, Q2VIDEO, b'-r', b'plughw:0,0', x.encode()] for x in urls]
    assert not [name for name, _ in fw.calls() if name in ('fw_system', 'fw_popen')]


# station_poll.

def test_the_poll_reads_q2video_s_state(fw):
    u = url(fw, ends=False)
    u.world.files[STATE] = b'state=playing\ntitle=Artist - Song\ncodec=MP3\nbitrate=128\nerror=\nat=123456\n'
    due(fw)
    poll(fw)
    s = stn(fw)
    assert (s.state, s.title, s.codec, s.bitrate, s.since) == (b'playing', b'Artist - Song', b'MP3', b'128', 123456)


def test_a_latin_1_title_shows_as_utf_8_and_keeps_its_codec_and_start(fw):
    u = url(fw, ends=False)
    u.world.files[STATE] = b'state=playing\ntitle=Beyonc\xe9 - Halo\ncodec=MP3\nbitrate=128\nerror=\nat=123456\n'
    due(fw)
    poll(fw)
    s = stn(fw)
    assert (s.title, s.codec, s.since) == ('Beyoncé - Halo'.encode(), b'MP3', 123456)


def test_a_long_latin_1_title_does_not_cut_the_fields_after_it(fw):
    u = url(fw, ends=False)
    # 249 high bytes and an ASCII one: GBK-looking bytes would take stock's conversion, which the host lacks
    u.world.files[STATE] = b'state=playing\ntitle=' + b'\xe9' * 249 + b'x\ncodec=MP3\nbitrate=128\nerror=\nat=123456\n'
    due(fw)
    poll(fw)
    s = stn(fw)
    assert (s.codec, s.since) == (b'MP3', 123456)


def test_while_it_plays_standby_and_the_dac_s_countdown_are_held(fw):
    url(fw, ends=False)
    dac = fw.var('fw_ctx_g_dacoff_time', C.c_int)
    dac.value = 30
    due(fw)
    poll(fw)
    assert [a[:3] for _, a in fw.calls('reset_poweroptions_timer')] == [(1, 1, 0)] and dac.value == 0


@pytest.mark.parametrize('was, now', [(-1, -1), (1, 0)], ids=['off stays off', 'about to end is held too'])
def test_the_dac_s_countdown(fw, was, now):
    url(fw, ends=False)
    dac = fw.var('fw_ctx_g_dacoff_time', C.c_int)
    dac.value = was
    due(fw)
    poll(fw)
    assert dac.value == now


def test_the_poll_is_paced_to_half_a_second(fw):
    u = url(fw, ends=False)
    stn(fw).polled = u.world.ms - 499
    poll(fw)
    assert fw.calls('reset_poweroptions_timer') == []
    u.world.ms += 1
    poll(fw)
    poll(fw)  # the next pass, at once: too soon
    assert len(fw.calls('reset_poweroptions_timer')) == 1


@pytest.mark.parametrize('full', [False, True])
def test_a_volume_change_reaches_q2video(fw, full):
    u = url(fw, ends=False)
    fw.var('g_volume', C.c_ubyte).value = 40
    if full:
        fw.mock('fw_sendto', lambda *_: -1)  # no room in the socket while the output is busy
        due(fw)
        poll(fw)
        fw.mock('fw_sendto', u.player.sendto)
    due(fw)
    poll(fw)
    assert u.player.keys()[-1] == b'v\x28'
    due(fw)
    poll(fw)
    assert u.player.keys().count(b'v\x28') == 1  # only on a change


def test_q2video_starts_at_the_volume_so_it_hears_of_no_change(fw):
    fw.var('g_volume', C.c_ubyte).value = 40
    u = url(fw, ends=False)
    due(fw)
    poll(fw)
    assert [k for k in u.player.keys() if k[:1] == b'v'] == []


@pytest.mark.parametrize('was, now', [(b'playing', b'stopped'), (b'error', b'error')])
def test_a_station_that_ended_is_stopped_or_says_its_error(fw, was, now):
    u = url(fw)
    u.world.files[STATE] = b'state=' + was + b'\n'
    due(fw)
    poll(fw)
    assert stn(fw).pid == 0 and stn(fw).state == now and fw.calls('reset_poweroptions_timer') == []


def test_nothing_playing_no_poll(fw):
    World(fw)
    poll(fw)
    assert fw.calls('fw_waitpid') == []


# Whose list, and where.

@pytest.mark.parametrize('slot, play', [
    (0, b'2 /tmp/q2-b.stations\n'),             # another app's
    (0, b'2 /mnt/mmc/Radio/q2-a.stations\n'),   # outside /tmp
    (0, b'2 /tmp/x/../q2-a.stations\n'),        # its own, by a way round
    (1, b'1 /tmp/q2-b.stations\n'),             # its own, from an app without source=1
], ids=['another app s', 'outside tmp', 'dot dot', 'no source'])
def test_a_list_not_the_source_apps_own_is_refused_and_the_station_plays_on(fw, slot, play):
    u = Url(fw, stations(STATIONS))
    u.poll()
    other = stations([('Delta', 'http://d.example/')], header=b'#Q2STATIONS/1')
    for path in (b'/tmp/q2-b.stations', b'/mnt/mmc/Radio/q2-a.stations'):
        u.world.files[path] = other
    u.world.files[b'/tmp/q2-%s.play' % ap(fw).a[slot].id] = play
    assert not u.poll(slot)
    assert u.player.started == [4242] and u.player.keys() == [] and stn(fw).list.stations() == STATIONS
    assert b'/tmp/q2-b.stations' not in u.world.names.values()  # never opened


# The file.

@pytest.mark.parametrize('header, plays', [
    (b'#Q2STATIONS/1', True), (b'#Q2STATIONS/1\tstart=0', True), (b'#Q2STATIONS/1\r', True),  # LF, a tab, CRLF
    (b'', False), (b'#Q2STATIONS/10', False), (b'#Q2RADIO/1', False), (b'\xef\xbb\xbf#Q2STATIONS/1', False),
    (b'#q2stations/1', False), (b'#Q2STATIONS/1 start=0', False), (b'#Q2URLS/1', False), (b'#EXTM3U', False),
], ids=['lf', 'tab', 'crlf', 'missing', 'version 10', 'the old name', 'bom', 'lower case', 'a space', 'a url queue', 'm3u'])
def test_the_header_is_exactly_q2stations_1_then_a_tab_a_line_end_or_the_end(fw, header, plays):
    u = Url(fw, stations(STATIONS, header=header))
    assert u.poll()
    assert (u.player.started == [4242]) == plays and stn(fw).list.stations() == (STATIONS if plays else [])


def test_a_header_alone_is_a_list_of_nothing(fw):
    u = Url(fw, b'#Q2STATIONS/1')
    u.poll()
    assert u.player.started == [] and stn(fw).list.n == 0


@pytest.mark.parametrize('start, at', [(b'', 0), (b'\tstart=2', 2), (b'\tstart=3', 0), (b'\tstart=-1', 0),
                                       (b'\tstart=x', 0), (b'\tstart=99999999999999999999', 0),
                                       (b'\tstart=-99999999999999999999', 0), (b'\tstart=2\r', 2)],
                         ids=['none', 'the last', 'past the end', 'negative', 'no number', 'too big', 'too small', 'crlf'])
def test_start_out_of_the_list_is_its_first(fw, start, at):
    u = Url(fw, stations(STATIONS, header=b'#Q2STATIONS/1' + start))
    u.poll()
    assert stn(fw).at == at and u.player.started == [4242]


def test_start_counts_the_stations_kept(fw):
    rows = [('File', 'file:///mnt/mmc/a.mp3'), ('Card', '/mnt/mmc/Music/a.flac'), *STATIONS]
    u = Url(fw, stations(rows, header=b'#Q2STATIONS/1\tstart=2'))
    u.poll()
    assert stn(fw).list.stations() == STATIONS and stn(fw).at == 2


def test_a_station_s_url_is_http_or_https_under_512_bytes(fw):
    long_url = 'http://x.example/' + 'a' * (512 - 17)  # 512 bytes: one too many
    ok_url = 'https://y.example/' + 'b' * (511 - 18)
    rows = [('File', 'file:///mnt/mmc/a.mp3'), ('Card', '/mnt/mmc/Music/a.flac'), ('Rtsp', 'rtsp://r.example/'),
            ('Ftp', 'ftp://f.example/'), ('Caps', 'HTTP://h.example/'), ('Long', long_url), ('Fine', ok_url),
            ('Bare', 'http:/b.example/'), ('Empty', '')]
    u = Url(fw, stations(rows, header=b'#Q2STATIONS/1'))
    u.poll()
    assert stn(fw).list.stations() == [('Fine', ok_url)]


def test_a_nameless_station_shows_its_url_and_a_long_name_is_cut_on_a_character(fw):
    """A name is cut at 255 bytes, back to a character's start: 300 bytes of é keep 127 of them (254 bytes). The fields
    after the name are passed over; a name with no character's start in it is none."""
    body = (b'#Q2STATIONS/1\r\nhttp://a.example/\r\nhttp://b.example/\t' + 'é'.encode() * 150 + b'\textra\tfields\r\n'
            b'http://c.example/\t\tpast an empty name\n' + b'http://d.example/\t' + b'\x80' * 300 + b'\n'
            b'http://e.example/\t' + b'x' * 255 + b'\n' + b'http://f.example/\t' + b'y' * 256 + b'\n')
    u = Url(fw, body)
    u.poll()
    assert stn(fw).list.stations() == [('http://a.example/', 'http://a.example/'), ('é' * 127, 'http://b.example/'),
                                      ('http://c.example/', 'http://c.example/'), ('http://d.example/', 'http://d.example/'),
                                      ('x' * 255, 'http://e.example/'), ('y' * 255, 'http://f.example/')]


def test_the_first_200_stations_are_kept(fw):
    rows = [(f'S{i}', f'http://s{i}.example/') for i in range(300)]
    u = Url(fw, stations(rows, header=b'#Q2STATIONS/1\tstart=250'))
    u.poll()
    assert stn(fw).list.stations() == rows[:200] and stn(fw).at == 0  # start counts in the list kept


def test_the_file_is_read_to_256_kb_and_the_line_cut_there_dropped(fw):
    """Each line padded past its name to 1,500 bytes: the file runs to 300 KB, the cut falls in a line's padding (so
    it would still parse as a station), and that line goes."""
    rows = [(f'S{i}', f'http://s{i:03}.example/') for i in range(200)]
    lines = [f'{u}\t{n}\t'.encode().ljust(1499, b'p') + b'\n' for n, u in rows]
    body = b'#Q2STATIONS/1\n' + b''.join(lines)
    assert len(body) > 300_000
    whole = (256 * 1024 - len(b'#Q2STATIONS/1\n')) // 1500  # the lines wholly inside 256 KB
    assert (256 * 1024 - len(b'#Q2STATIONS/1\n')) % 1500  # and the cut inside the next
    u = Url(fw, body)
    u.poll()
    assert stn(fw).list.stations() == rows[:whole]


@pytest.mark.parametrize('body', [stations([('File', 'file:///x'), ('Long', 'http://l.example/' + 'l' * 600)]),
                                  b'#Q2STATIONS/1\n', b'', None], ids=['no station playable', 'none', 'empty', 'no file'])
def test_a_list_with_nothing_playable_leaves_the_station_playing(fw, body):
    u = Url(fw, stations(STATIONS))
    u.poll()
    assert u.play(body if body is not None else b'')
    if body is None:  # gone by the time the start runs
        del u.world.files[LIST]
        u.world.files[PLAY] = b'3 /tmp/q2-a.stations\n'
        assert u.poll()
    assert u.player.started == [4242] and u.player.keys() == [] and stn(fw).pid == 4242
    assert stn(fw).list.stations() == STATIONS and stn(fw).at == 1


def test_the_same_play_again_starts_nothing_and_a_new_seq_starts_the_list_again(fw):
    u = Url(fw, stations(STATIONS))
    assert u.poll()
    assert not u.poll() and u.player.started == [4242]
    assert u.play(stations(STATIONS, header=b'#Q2STATIONS/1\tstart=0')) and len(u.player.started) == 2
    assert stn(fw).at == 0 and u.player.keys() == [b'q']  # the one before quit first


@pytest.mark.parametrize('window, game', [(b'updatemusic_page', 0), (b'updatemusic_dialog', 0), (None, 1)],
                         ids=['a scan s page', 'its dialog', 'a card game s sound'])
def test_the_list_waits_out_a_scan_and_a_card_game_s_sound(fw, window, game):
    u = Url(fw, stations(STATIONS))
    gm = fw.var('addon__gm', Game)
    if window:
        u.windows.add(window)
    gm.pid, gm.audio = 77 * game, game
    assert not u.poll() and sm(fw).state == S_WAIT and LIST not in u.world.names.values()
    u.windows.clear()
    gm.pid = gm.audio = 0
    assert u.poll() and u.player.started == [4242]


def test_a_scan_opened_before_the_start_runs_puts_it_off(fw):
    u = Url(fw, stations(STATIONS))
    u.fw.fn('addon__stream_poll', None, C.c_void_p)(C.addressof(ap(fw).a[0]))
    u.windows.add(b'updatemusic_page')  # Update Library opened before the UI loop ran the start
    assert fw.fn('addon__urls_start', C.c_int, C.c_void_p)(None) == 0 and u.player.started == []
    u.windows.clear()
    u.dead.update(range(1, len(u.timers) + 1))  # the start already asked for, run above
    assert u.poll() and u.player.started == [4242]


def test_the_station_plays_on_when_the_app_ends(fw):
    """The firmware owns the playback: the app's loop gone (its pid file), the station, its keys and its hold stay."""
    u = Url(fw, stations(STATIONS))
    u.poll()
    a = ap(fw).a[0]
    a.launched = 1
    fw.fn('addon_poll', None)()  # no pid file: not running
    assert stn(fw).pid == 4242 and fw.fn('station_status', C.c_int)() == 2
    assert media(fw, KEY_FWD_BTN) == 1 and stn(fw).at == 2


# Now Playing: the generic page, the station on it.

def test_the_page_opens_under_the_apps_name_on_its_station(fw):
    u = Url(fw, stations(STATIONS))
    u.player.ends = False
    assert u.poll() and u.ui.page and u.ui.slot == 1 and u.ui.name == b'Radio App'
    assert u.shown() == ['Radio App', 'Beta', '', '', 'Connecting…', '', '']
    u.stream(PLAYING)
    assert u.shown() == ['Radio App', 'Beta', 'Air', 'Highway Song', 'MP3 128 kbps', '1:00', '']
    assert fw.fn('source_name', C.c_char_p)() == b'Radio App'  # Classic's title bar (bar_title_of)


def test_the_page_shows_connecting_the_song_a_reconnect_and_an_error_each_in_turn(fw):
    """q2video's state as it goes: connecting (no at=), the sound (at=), a StreamTitle, ffmpeg's next try (at= 0
    again), the sound back, then giving up (state=error, the process gone): the error's reason, no running time."""
    u = url(fw, ends=False)
    steps = [(b'state=connecting\ntitle=\ncodec=\nbitrate=\nat=0\nerror=\n', ['', '', 'Connecting…', '']),
             (b'state=playing\ntitle=\ncodec=AAC\nbitrate=\nat=440000\nerror=\n', ['', '', 'AAC', '1:00']),
             (PLAYING, ['Air', 'Highway Song', 'MP3 128 kbps', '1:00']),
             (b'state=connecting\ntitle=Air - Highway Song\ncodec=MP3\nbitrate=128\nat=0\nerror=\n',
              ['Air', 'Highway Song', 'Connecting…', '']),
             (PLAYING.replace(b'440000', b'499000').replace(b'Air - Highway Song', b'Station ID'),
              ['', 'Station ID', 'MP3 128 kbps', '0:01'])]
    for raw, want in steps:
        u.stream(raw)
        assert [u.shown()[k] for k in (2, 3, 4, 5)] == want, raw
    u.player.ends = True  # q2video gave up
    u.stream(b'state=error\ntitle=\ncodec=MP3\nbitrate=128\nat=0\nerror=open: Device or resource busy\n')
    assert u.shown()[1:] == ['Beta', '', '', "Can't play: open: Device or resource busy", '', '']
    assert media(fw, KEY_PLAY) == 1 and len(u.player.started) == 2  # Play/Pause: the station again
    u.tick()
    assert u.shown()[4] == 'Connecting…'


def test_the_next_station_shows_nothing_of_the_last_and_its_own_error(fw):
    """The next station's page has none of the last's song or stream; one that can't start, or fails with no reason,
    says only that."""
    u = url(fw, ends=False)
    u.stream(PLAYING)
    media(fw, KEY_FWD_BTN)
    u.tick()
    assert u.shown()[1:6] == ['Gamma', '', '', 'Connecting…', '']
    u.player.pid = 0  # the next can't start
    media(fw, KEY_FWD_BTN)
    u.tick()
    assert u.shown()[4] == "Can't play this station"
    u.player.pid = 4243  # the one after starts, and fails with no reason
    media(fw, KEY_FWD_BTN)
    u.player.ends = True
    u.stream(b'state=error\n')
    assert u.shown()[4] == "Can't play this station"


def test_a_stream_with_no_bitrate_after_one_with_shows_its_codec_alone(fw):
    u = url(fw, ends=False)
    u.stream(PLAYING)
    media(fw, KEY_FWD_BTN)
    u.stream(b'state=playing\ncodec=AAC\nat=495000\n')
    assert u.shown()[4] == 'AAC'


@pytest.mark.parametrize('key, then', [(KEY_FWD_BTN, 2), (KEY_BACK_BTN, 0)])
def test_the_page_follows_the_side_buttons_and_play_pause(fw, key, then):
    u = url(fw)
    media(fw, key)
    u.tick()
    assert u.shown()[1] == STATIONS[then][0]
    media(fw, KEY_PLAY)
    u.tick()
    assert u.shown()[1:5] == [STATIONS[then][0], '', '', 'Stopped']


def test_the_screen_off_leaves_now_playing_alone(fw):
    u = url(fw, ends=False)
    stn(fw).title = b'A - B'
    fw.var('g_backlight_status', C.c_ubyte).value = 0
    assert u.run('source__tick') == RET_REPEAT and u.shown()[3] == ''


@pytest.mark.parametrize('playing, for_s, elapsed', [(1, 0, '0:00'), (1, 3600, '60:00'), (0, 65, ''), (1, None, '')])
def test_the_running_time(fw, playing, for_s, elapsed):
    """Time since q2video's at= while the stream plays, from its first; none while it connects (no at= yet) or once it
    has stopped."""
    u = url(fw, ends=False)
    u.world.now = 10_000  # now_ms's clock, in seconds
    if for_s is not None:
        stn(fw).since = (u.world.now - for_s) * 1000
    if not playing:
        media(fw, KEY_PLAY)
    u.tick()
    assert u.shown()[5] == elapsed


def test_a_refresh_writes_only_the_labels_that_changed(fw):
    """set(): a scrolling label keeps its place unless its text changes."""
    u = url(fw, ends=False)
    u.tick()
    before = len(fw.calls('widget_set_text_utf8'))
    stn(fw).title = b'Air - Alpha'
    u.tick()
    assert {a[0] for _, a in fw.calls('widget_set_text_utf8')[before:]} == {u.ui.artist, u.ui.album}


@pytest.mark.parametrize('theme, art, draw', [('0', 'stream_radio', 'IMAGE_DRAW_SCALE_DOWN'),
                                              ('1', 'default_album_flow', None)])
def test_flat_and_classic_show_the_station_its_icon_and_its_heart(fw, theme, art, draw):
    """The station, the song as artist and title, the stream, and the heart, in either layout; the art Streaming's row
    icon never scaled up (flat) or the page's placeholder in Classic's slanted box."""
    Config(fw, THEME=theme)
    u = url(fw, ends=False)
    u.stream(PLAYING)
    assert u.ui.ipod == int(theme) and u.shown()[1:5] == ['Beta', 'Air', 'Highway Song', 'MP3 128 kbps']
    assert u.images(u.ui.art)[-1] == art and u.visible(u.ui.heart) == 1 and u.images(u.ui.heart) == ['play_unfav']
    types = [a[1] for _, a in fw.calls('image_set_draw_type') if a[0] == u.ui.art]
    assert types[-1] == (O[draw] if draw else 4)  # 4: Cover Flow's


def test_classic_names_the_page_for_the_app(fw):
    Config(fw, THEME='1')
    u = url(fw)
    assert u.w.text[u.ui.top] == 'Radio App' and (u.ui.top, 0) in [a[:2] for _, a in fw.calls('widget_set_visible')]
    assert fw.fn('source_name', C.c_char_p)() == b'Radio App'  # Classic's bar names the page


def look(u, w):
    return u.w.made[w][2]


def test_the_art_and_the_heart_are_local_now_playing_s(fw):
    """The row's icon never scaled up in the art box; local Now Playing's heart (tools/ipod.py's img_fav): a stock
    50 px icon at the icons' row's end, its glyph's foot (NP_ICON_PAD above its box's) level with the art's, its image
    centred, and clickable, as an image isn't by default; the stream's row ends short of it. The page refreshes every
    250 ms."""
    u = url(fw)
    draw = {a[0]: a[1] for _, a in fw.calls('image_set_draw_type')}
    assert draw[u.ui.art] == O['IMAGE_DRAW_SCALE_DOWN'] and draw[u.ui.heart] == O['IMAGE_DRAW_CENTER']
    x, _, w, _ = look(u, u.ui.detail)
    assert x + w <= ipod.NP_ICONS_END - ipod.NP_ICON
    _, art_y, _, art_h = look(u, u.ui.art)
    assert look(u, u.ui.heart) == (ipod.NP_ICONS_END - ipod.NP_ICON, art_y + art_h + ipod.NP_ICON_PAD - ipod.NP_ICON,
                                   ipod.NP_ICON, ipod.NP_ICON)
    assert u.w.strs[(u.ui.heart, b'clickable')] == b'true'
    assert [ms for f, ms in u.timers if f == u.fn('source__tick')] == [250]


@pytest.mark.parametrize('theme_, flat', [('0', False), ('1', False), ('2', True), ('3', True)])
def test_the_heart_is_a_flat_mark_under_the_flat_themes(fw, theme_, flat):
    """Modern and Classic Modern (np_marks.c): the heart's stock image unseen, its state and touch kept, the flat heart
    drawn on the page; Minimal's and Classic's stock's."""
    Config(fw, THEME=theme_)
    opacity = {}
    fw.mock('widget_set_opacity', lambda w, v, *_: opacity.__setitem__(w, v))
    u = url(fw)
    assert opacity.get(u.ui.heart) == (0 if flat else None)


@pytest.mark.parametrize('for_s, box', [(65, 'NP_IPOD_TIME_W2'), (3599, 'NP_IPOD_TIME_W2'), (3600, 'NP_IPOD_TIME_W')])
def test_classic_s_running_time_box(fw, for_s, box):
    """Classic: boxes for "-59:59" (NP_IPOD_TIME_W2) until the stream has played an hour, then for the hours."""
    Config(fw, THEME='1')
    u = url(fw, ends=False)
    u.world.now = 10_000
    stn(fw).since = (u.world.now - for_s) * 1000
    u.tick()
    assert [a[3] for _, a in fw.calls('widget_move_resize') if a[0] == u.ui.elapsed][-1] == O[box]


def test_classic_s_rows_are_the_local_page_s_four(fw):
    """The station, artist, song and stream (the "3 of 12" row) in one column, each wholly under the one before, the
    station in the theme's face for the local page's title (theme_font)."""
    Config(fw, THEME='1')
    u = url(fw)
    moved = {a[0]: a[1:5] for _, a in fw.calls('widget_move_resize')}
    rows = [moved[w] for w in (u.ui.title, u.ui.artist, u.ui.album, u.ui.detail)]
    assert len({x for x, *_ in rows}) == 1
    assert all(y + h <= below for (_, y, _, h), (_, below, *_) in zip(rows, rows[1:]))
    assert u.w.strs.get((u.ui.title, b'style:normal:font_name'))


def test_stock_s_now_playing_keeps_its_own_layout(fw):
    """Nothing moved (stream_ipod's and ipod_times' are Classic's), the app's name shown over the station's icon."""
    u = url(fw, ends=False)
    stn(fw).since = u.world.now * 1000 - 65000
    u.tick()
    under = u.w.under(u.ui.page) + u.w.under(u.ui.info)
    assert not [a for _, a in fw.calls('widget_move_resize') if a[0] in under]
    assert u.w.text[u.ui.top] == 'Radio App' and (u.ui.top, 0) not in [a[:2] for _, a in fw.calls('widget_set_visible')]
    assert u.images(u.ui.art)[-1] == 'stream_radio'


def test_now_playing_s_end_stops_its_timers(fw):
    u = url(fw)
    u.key(u.ui.page)  # Return, still to come
    assert u.live('source__tick') and u.live('source__leave')
    u.handler(u.ui.page, EVT_DESTROY)()
    assert (u.live('source__tick'), u.live('source__leave')) == ([], [])


def test_the_page_goes_by_the_name_the_firmware_knows_it_by(fw):
    """headset.c's media keys: Now Playing (sourcenp_page) on top is a focused streaming page (test_headset.py), and
    any other page is not. The title bar names Now Playing by its window's name."""
    u = url(fw)
    other = u.w.new(0, 'window_create')
    u.w.names[other] = 'playing_page'  # local Now Playing
    top, names = [u.ui.page], {}

    def name(w, key, default, *_):
        if C.string_at(key) != b'name' or w not in u.w.names:
            return default
        return C.addressof(names.setdefault(w, C.create_string_buffer(u.w.names[w].encode())))
    fw.mock('widget_get_prop_str', name)
    fw.mock('window_manager_get_top_window', lambda *_: top[0])

    def focused(window):
        top[0] = window
        return fw.fn('media_focused', C.c_int)()
    assert (focused(other), focused(u.ui.page)) == (0, 1)
    bar_title_of, label = fw.fn('bar_title_of', C.c_char_p, C.c_void_p, C.c_void_p), C.c_void_p()
    assert bar_title_of(u.ui.page, C.byref(label)) == b'Radio App'


def test_the_session_moves_with_each_start_and_heart(fw):
    """headset.c's resume is for the same session: another station, or the heart, is another."""
    url(fw)
    session = fw.fn('station_session', C.c_uint)
    first = session()
    media(fw, KEY_FWD_BTN)
    second = session()
    assert fw.fn('station_fav', C.c_int)() == 1
    assert len({first, second, session()}) == 3


def test_nothing_read_is_kept(fw):
    """Every list read is freed once done with: a round of lists, each 64 KB, adds nothing to the heap after the first.
    The least of three rounds counts, each from a collected Python heap, so no free of another's makes up a leak."""
    big = stations(STATIONS) + b'#' * (64 << 10) + b'\n'
    u = Url(fw, big)
    u.player.ends = False
    seq = [0]

    def round_():
        for body in (big, b'#Q2STATIONS/1\n' + b'#' * (64 << 10), big):  # a list, one with nothing playable, a list
            seq[0] += 1
            u.play(body, play=b'%d /tmp/q2-a.stations\n' % seq[0])
        fw.fn('station_fav', C.c_int)()
        u.tick()
    round_()
    grew = []
    for _ in range(3):
        gc.collect()
        used = heap()
        round_()
        grew.append(heap() - used)
    assert min(grew) < 32 << 10


# The heart: the app's to keep (docs/librespot.md, Hearts).

def hearts(u):
    return u.images(u.ui.heart)


def tap(u):
    u.handler(u.ui.heart, EVT_CLICK)()


def test_a_tap_is_the_station_s_url_in_the_apps_fav_log_and_the_heart_flips(fw):
    """addon_fav, as a URL queue's song: kind item, the station's URL its key; 1 now a favourite, then 0. No toast: the
    heart says it. Nothing else is written: the app keeps its favourites."""
    u = url(fw)
    assert hearts(u) == ['play_unfav']
    tap(u)
    assert u.world.written[FAVLOG] == b'\nitem\t1\thttps://b.example/128.mp3\n' and u.toasts == []
    u.tick()
    u.tick()  # the heart set again only when the session moves
    assert hearts(u) == ['play_unfav', 'play_fav']
    tap(u)
    u.tick()
    assert u.world.written[FAVLOG] == b'\nitem\t1\thttps://b.example/128.mp3\n\nitem\t0\thttps://b.example/128.mp3\n'
    assert hearts(u)[-1] == 'play_unfav' and u.toasts == []
    assert set(u.world.written) == {FAVLOG} and not u.world.of('rename')


def test_each_station_has_its_own_heart_and_a_new_list_starts_them_empty(fw):
    """The firmware knows only the taps since the list came: the app's own favourites are its to show in its list."""
    u = url(fw)
    tap(u)
    media(fw, KEY_FWD_BTN)
    u.tick()
    assert hearts(u)[-1] == 'play_unfav'
    media(fw, KEY_BACK_BTN)
    u.tick()
    assert hearts(u)[-1] == 'play_fav' and fw.fn('station_faved', C.c_int)() == 1
    u.play(listed(1))
    u.tick()
    assert hearts(u)[-1] == 'play_unfav' and fw.fn('station_faved', C.c_int)() == 0


@pytest.mark.parametrize('marked', [False, True])
def test_two_names_for_one_url_share_a_heart_and_one_log_entry_per_tap(fw, marked):
    body = b'#Q2STATIONS/1\nhttp://a/live\tOne\nhttp://a/live\tTwo' + (b'\t1' if marked else b'') + b'\n'
    u = Url(fw, body)
    assert u.poll()
    u.tick()
    assert hearts(u)[-1] == ('play_fav' if marked else 'play_unfav')
    tap(u)
    media(fw, KEY_FWD_BTN)
    u.tick()
    assert hearts(u)[-1] == ('play_unfav' if marked else 'play_fav')
    tap(u)
    assert u.world.written[FAVLOG] == b'\nitem\t%d\thttp://a/live\n\nitem\t%d\thttp://a/live\n' % (not marked, marked)


@pytest.mark.parametrize('removed', ['usb storage', 'card pulled'])
def test_the_station_can_play_on_but_its_heart_cannot_write_to_another_card(fw, removed):
    u = url(fw)
    u.world.files[b'/mnt/mmc/.a/q2app'] = b'source=1\n'
    if removed == 'usb storage':
        fw.fn('card_away', None)()
    else:
        check = fw.fn('ringnav_cardmount', C.c_int)
        status = C.c_int.from_address(O['CARD_STATUS'])
        u.world.files[b'/proc/mounts'] = b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'
        status.value = 1
        check()
        status.value = 0
        check()
    u.world.files[b'/mnt/mmc/.a/q2app'] = b'source=1\nname=Another app\n'
    tap(u)
    assert stn(fw).active and FAVLOG not in u.world.written and u.toasts == ['Favourite not saved']
    assert u.play(listed(1))
    u.tick()
    tap(u)
    assert u.world.written[FAVLOG] == b'\nitem\t1\thttps://b.example/128.mp3\n'


def test_a_station_the_list_marks_a_favourite_starts_with_its_heart_filled(fw):
    """The app's favourites reach the heart through the list: <TAB>1 after the name fills it, anything else there
    or nothing leaves it empty, and a tap goes on from what it showed."""
    u = Url(fw, b'#Q2STATIONS/1\tstart=1\nhttp://a.example/live\tAlpha\t1\nhttps://b.example/128.mp3\tBeta\t1\textra\n'
            b'http://c.example/\tGamma\t0\nhttp://d.example/\tDelta\t11\nhttp://e.example/\tEpsilon\n')
    assert u.poll()
    u.tick()
    assert hearts(u)[-1] == 'play_fav' and fw.fn('station_faved', C.c_int)() == 1
    tap(u)
    u.tick()
    assert u.world.written[FAVLOG] == b'\nitem\t0\thttps://b.example/128.mp3\n' and hearts(u)[-1] == 'play_unfav'
    seen = []
    for key in (KEY_BACK_BTN, KEY_FWD_BTN, KEY_FWD_BTN, KEY_FWD_BTN, KEY_FWD_BTN):
        media(fw, key)
        u.tick()
        seen.append(fw.fn('station_faved', C.c_int)())
    assert seen == [1, 0, 0, 0, 0]  # Alpha 1; Beta tapped off; Gamma 0, Delta 11 and Epsilon none are empty


def test_a_tap_the_card_doesn_t_take_says_so_and_leaves_the_heart(fw):
    u = url(fw)
    u.world.fail_write = lambda name: name == FAVLOG
    serial = stn(fw).serial
    tap(u)
    u.tick()
    assert u.toasts == ['Favourite not saved'] and hearts(u) == ['play_unfav'] and stn(fw).serial == serial
    assert fw.fn('station_faved', C.c_int)() == 0


def test_no_station_no_heart(fw):
    """Before a list, or once another player took the keys: station_fav saves nothing and says nothing."""
    u = Url(fw)
    fav = fw.fn('station_fav', C.c_int)
    assert fav() == -1 and fw.fn('station_faved', C.c_int)() == 0
    u.poll()  # no list in the file
    fw.fn('station_stop', None)()
    assert fav() == -1 and FAVLOG not in u.world.written


def test_the_heart_is_the_station_s_alone(fw):
    """A page showing an app's own sound has no heart."""
    src = Source(fw)
    src.state(b'fm', TRACK)
    src.poll()
    w = Widgets(fw)
    fw.fn('source_open', None, C.c_int, C.c_char_p)(src.slot[b'fm'], b'FM Box')
    ui = fw.var('source__ui', Ui)
    assert [a[1] for _, a in fw.calls('widget_set_visible') if a[0] == ui.heart][-1] == 0 and w.text[ui.title] == 'Song'
    assert fw.fn('station_fav', C.c_int)() == -1


# Who has the keys.

def test_the_page_and_its_keys_work_on_after_the_app_ends(fw):
    u = Url(fw, stations(STATIONS))
    u.player.ends = False
    u.poll()
    ap(fw).a[0].launched = 1
    fw.fn('addon_poll', None)()  # its loop gone
    u.stream(PLAYING)
    assert u.shown()[:5] == ['Radio App', 'Beta', 'Air', 'Highway Song', 'MP3 128 kbps']
    on_top = C.create_string_buffer(b'sourcenp_page')
    fw.mock('window_manager_get_top_window', lambda *_: 1)
    fw.mock('widget_get_prop_str', lambda w, k, default, *_: C.addressof(on_top) if C.string_at(k) == b'name' else default)
    u.player.ends = True  # q2video quits when told
    fw.fn('media_key', None, C.c_uint)(KEY_FWD_BTN)
    assert stn(fw).at == 2 and u.player.keys() == [b'q']


def test_on_the_page_the_keys_are_the_station_s_not_the_app_s_whose_page_it_is(fw):
    """An app both plays its own sound and hands over stations: once its station plays, the page shows the station and
    Play/Pause and the side buttons on it are the station's (station_media), none sent to the app."""
    src = Source(fw)
    src.state(b'fm', TRACK)
    src.poll()
    Widgets(fw)
    fw.fn('source_open', None, C.c_int, C.c_char_p)(src.slot[b'fm'], b'FM Box')
    player = Player(fw, ends=False)
    fw.mock('fw_sendto', src.sendto)
    src.world.files[b'/tmp/q2-fm.stations'] = stations(STATIONS)
    src.world.files[b'/tmp/q2-fm.play'] = b'1 /tmp/q2-fm.stations\n'
    src.poll()
    fw.fn('addon__urls_start', C.c_int, C.c_void_p)(None)
    assert player.started == [4242] and src.to(b'fm') == [b's'] and owner(fw) == 3
    assert fw.fn('source_name', C.c_char_p)() == b'FM Box'
    on_top = C.create_string_buffer(b'sourcenp_page')
    fw.mock('window_manager_get_top_window', lambda *_: 1)
    fw.mock('widget_get_prop_str', lambda w, k, default, *_: C.addressof(on_top) if C.string_at(k) == b'name' else default)
    for k in (KEY_FWD_BTN, KEY_BACK_BTN):
        fw.fn('media_key', None, C.c_uint)(k)
    assert src.to(b'fm') == [b's'] and stn(fw).at == 1 and len(player.started) == 3


def test_one_owner_at_a_time_across_url_mode_an_apps_sound_and_local_music(fw):
    """Each start stops the one before: an app's stations (tuner), another app's own sound (fm) and a local track,
    round and back."""
    src = Source(fw, tuner=b'name=Tuner\nsource=1\n')
    a = ap(fw).a[src.slot[b'tuner']]
    src.world.files[a.pid] = b'1'
    a.launched = 1
    player = Player(fw, ends=False)
    fw.mock('fw_sendto', src.sendto)
    seq = [0]

    def tune():
        seq[0] += 1
        src.world.files[b'/tmp/q2-tuner.stations'] = stations(STATIONS)
        src.world.files[b'/tmp/q2-tuner.play'] = b'%d /tmp/q2-tuner.stations\n' % seq[0]
        src.poll()
        fw.fn('addon__urls_start', C.c_int, C.c_void_p)(None)
        assert stn(fw).active and stn(fw).name == b'Tuner' and owner(fw) == 3

    def quits():
        return [d for p, d, _ in src.sent if p == b'/tmp/q2station.sock'].count(b'q')

    src.state(b'fm', TRACK)
    src.poll()
    assert owner(fw) == 4
    tune()
    assert src.to(b'fm') == [b's'] and len(player.started) == 1  # the app's sound let go first
    src.poll()  # it says paused
    src.state(b'fm', TRACK)  # and plays again
    src.poll()
    assert owner(fw) == 4 and not stn(fw).active and quits() == 1
    tune()
    assert src.to(b'fm') == [b's', b's']
    stops = len(fw.calls('player_stop'))
    fw.fn('ringnav_start_player', C.c_int)()  # a local track
    src.status = 2  # playing
    assert owner(fw) == 1 and not stn(fw).active and quits() == 2
    tune()
    assert len(fw.calls('player_stop')) > stops and len(player.started) == 3


@pytest.mark.parametrize('after', [0, 1, 250, 499])
def test_a_play_written_any_time_forks_q2video_within_one_poll(fw, after):
    """The loop's pass every ADDON_POLL_MS (500) reads .play, and the start it asks for runs on the same UI loop pass:
    from the write to the fork is at most 500 ms, whenever in the poll's period the app writes."""
    u = Url(fw, stations(STATIONS), play=b'')
    a = ap(fw).a[0]
    a.launched = 1
    u.world.files[a.pid] = b'1'
    fw.fn('addon_poll', None)()  # polled, nothing to play
    u.world.ms += after
    u.world.files[b'/tmp/q2-a.play'] = b'1 /tmp/q2-a.stations\n'
    wrote = u.world.ms
    while not u.player.started:
        u.world.ms += 10
        fw.fn('addon_poll', None)()
        for _ in u.live('addon__urls_start'):
            u.run('addon__urls_start')
        assert u.world.ms - wrote <= 500
    assert u.world.ms - wrote == -((after - 500) // 10) * 10  # the first pass a period on, in 10 ms steps
