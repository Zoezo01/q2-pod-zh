"""smart_wifi.c (docs/internals.md#smart-wi-fi): the radio off once nothing has needed the network for SMART_IDLE_MS
and back for what does, through stock's own switch with its WIFI= write dropped; the wait for its link, and the
presses held for it."""
import ctypes as C

import pytest

import host
from conftest import Config, Files, O
from test_addon import Ap, Pg, card  # each file keeps its own state's mirror
from test_nav_library_pages import Up
from test_nav_painters import Ui, strings  # noqa: F401  the window stack
from test_navigation import Sa
from test_netupdate import JOB_INSTALL, NU_RUNNING, Nu, Sh
from test_onlinematch import Al
from test_station import KEY_PLAY, Player, Stn
from test_streaming import Td

IDLE, POLL, CONNECT = O['SMART_IDLE_MS'], O['SMART_POLL_MS'], O['SMART_CONNECT_MS']
TICK, RET_REPEAT = 500, 8  # the held press's timer; one that answers RET_REPEAT runs again, any other is removed
WAIT, NO_LINK = 'Connecting to Wi-Fi…', 'Connect to Wi-Fi first'
ACTION, TIMER = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p), C.CFUNCTYPE(C.c_int, C.c_void_p)
SAVED_ON, SAVED_OFF = (b'SYSSET', b'WIFI', 1), (b'SYSSET', b'WIFI', 0)


class Q2:
    """Stock's side of Smart Wi-Fi: the clock; wifi_switch, a toggle of g_wififlag that drops the link when it turns
    the radio off and saves through the payload's write_int_config hook, its tail call on the Q2 (saved: the writes
    stock got); the link as the status bar's bars and the monitor thread's status, each its own; the window stack,
    toasts and AWTK's timers. It starts with Power's row on, the user's Wi-Fi on, the module up and Home on top."""
    def __init__(self, fw, st):
        self.fw, self.now, self.bars, self.status, self.sliding, self.queue, self.airplay = fw, 1 << 20, 0, 0, 0, 0, 0
        self.switched: list = []
        self.saved: list = []
        self.toasts: list = []
        self.timers: list = []
        self.ui = Ui(fw)
        strings(fw)
        self.home = self.ui.window('home_page')
        self.row, self.wifi = st('smart_wifi'), fw.var('g_wififlag', C.c_ubyte)
        self.row.value = self.wifi.value = 1
        self.set('NET_TYPE', 2)
        self.poll, self.wake = fw.fn('smart_poll', None), fw.fn('smart_wake', None)
        self.wait, self.off = fw.fn('smart_wifi_wait', C.c_int), fw.fn('smart_wifi_off', C.c_int)
        self.hold = fw.fn('smart_hold', C.c_int, ACTION, C.c_void_p, C.c_char_p)
        self.need = fw.fn('need_link', C.c_int, ACTION, C.c_void_p)
        self.write = fw.fn('ringnav_write_config', C.c_int, C.c_int, C.c_char_p, C.c_char_p)
        m = fw.mock
        m('time_now_ms', lambda *_: self.now & 0xffffffff)
        m('wifi_switch', self.switch)
        m('stock_write_config_trampoline', lambda v, section, key, *_: self.saved.append((C.string_at(section), C.string_at(key), v)))
        m('get_wifisignal', lambda *_: 3 if self.bars else -1)
        m('networkGetConnectStatus', lambda *_: self.status)
        m('mclGetPlayType', lambda *_: self.queue)
        m('airplayGetFlag', lambda *_: self.airplay)
        m('window_manager_is_animating', lambda *_: self.sliding)
        m('navigator_to_with_context', lambda name, info, *_: self.toasts.append(C.string_at(info + 8).decode()))
        m('timer_add', self.timer)

    def set(self, name, value):
        """A stock global: a byte by its symbol, or NET_TYPE's word at its address."""
        (C.c_int.from_address(O[name]) if name in O else self.fw.var(name, C.c_ubyte)).value = value

    def switch(self, toggle=1, *_):
        """Stock's wifi_switch(1); the user's own tap when a test calls it."""
        assert toggle == 1
        self.wifi.value ^= 1
        if not self.wifi.value:
            self.bars = self.status = 0
        self.switched.append('on' if self.wifi.value else 'off')
        self.write(self.wifi.value, b'SYSSET', b'WIFI')

    def timer(self, fn, ctx, ms, *_):
        assert ms == TICK
        self.timers.append(fn)
        return len(self.timers)

    def up(self):
        self.bars = self.status = 1

    def pass_(self, ms):
        """ms of the UI loop: power_poll's smart_poll, each SMART_POLL_MS."""
        assert ms % POLL == 0
        for _ in range(ms // POLL):
            self.now += POLL
            self.poll()

    def idle(self):
        """Nothing has needed the network for SMART_IDLE_MS: Smart Wi-Fi has the radio off."""
        self.pass_(POLL + IDLE)
        assert self.switched == ['off'] and self.off()

    def tick(self, n=1):
        """The timers' next n turns, as AWTK runs them."""
        for _ in range(n):
            self.now += TICK
            due, self.timers = self.timers, []
            self.timers += [t for t in due if TIMER(t)(None) == RET_REPEAT]

    def action(self):
        """An action for smart_hold: (its C callback, the (ctx, event) of each run)."""
        runs: list = []
        fn = ACTION(lambda ctx, event: runs.append((ctx, event)) or 0)
        self.fw.keep.append(fn)
        return fn, runs


class Press:
    """A row's click handler as the payload's are (Upload Scrobbles, Network Update): it asks need_link first,
    with itself, and goes on at 1. runs: the (ctx, event) of each call; went: the ctx of those that went on."""
    def __init__(self, q2):
        self.q2, self.runs, self.went = q2, [], []
        self.fn = ACTION(self.click)

    def click(self, ctx, event):
        self.runs.append((ctx, event))
        if self.q2.need(self.fn, ctx):
            self.went.append(ctx)
        return 0


@pytest.fixture
def q2(fw, st):
    net = C.c_int.from_address(O['NET_TYPE'])  # stock's address, in conftest's map, which outlives the test
    saved = net.value
    yield Q2(fw, st)
    net.value = saved


def flag(name, value):
    return lambda q: q.set(name, value)


def has(**values):
    return lambda q: q.__dict__.update(values)


def pages(*names):
    return lambda q: [q.ui.window(n) for n in names]


def state(symbol, mirror, **fields):
    """Another file's work under way: its state's fields."""
    def use(q):
        s = q.fw.var(symbol, mirror)
        for field, value in fields.items():
            setattr(s, field, value)
    return use


def card_app(q):
    ap = q.fw.var('addon__ap', Ap)
    ap.n, ap.a[0].launched = 1, 1


def offline_app(q, page=False):
    """A card app whose q2app says wifi=0, running, its page open or not."""
    card_app(q)
    q.fw.var('addon__ap', Ap).a[0].nowifi = 1
    if page:
        q.fw.var('addon__pg', Pg).page = q.ui.window('addon_page').addr


def link_app(q, page=False):
    """A card app whose q2app says wifi=1 (addon_wifi.c follows the link with it), running, its page open or not."""
    card_app(q)
    q.fw.var('addon__ap', Ap).a[0].wifi = 1
    if page:
        q.fw.var('addon__pg', Pg).page = q.ui.window('addon_page').addr


def hold_app(q, wifi_hold=1, up=True):
    """A running wifi=1 app asking via .state (wifi_hold=1, caps word wifihold) to hold Smart Wi-Fi, the link up
    or not."""
    link_app(q)
    q.fw.var('addon__ap', Ap).a[0].wifi_hold = wifi_hold
    if up:
        q.up()


def play_app(status, **fields):
    """Music playing (2) or paused (3), and on the card an app whose q2app says wifi=1 and wifiplay=1, not started:
    Smart Wi-Fi's radio off stopped it."""
    def use(q):
        ap = q.fw.var('addon__ap', Ap)
        ap.n = 1
        ap.a[0].wifi = ap.a[0].wifiplay = ap.a[0].present = 1
        for field, value in fields.items():
            setattr(ap.a[0], field, value)
        q.fw.mock('mclGetPlayStatus', lambda *_: status)
    return use


# What needs the network, and what is like it but doesn't.
NEEDS = [('a USB cable in', flag('g_usbdet_value', 1), True),
         ('AirPlay on', flag('g_airplayflag', 1), True),
         ('DLNA on', flag('g_dlnaflag', 1), True),
         ('SyncLink over Wi-Fi', flag('g_synclinkflag', 2), True),
         ('SyncLink over Bluetooth', flag('g_synclinkflag', 1), False),
         ('a SyncLink session', flag('g_syncLink_status', 1), True),
         ('Wi-Fi transfer', flag('g_wifitransport_flag', 1), True),
         ('AirPlay playing', has(airplay=2), True),
         *((f'a stream queue of type {t:#x}', has(queue=t), True) for t in (2, 3, 0xf1, 0xf2)),
         *((f'a local queue of type {t:#x}', has(queue=t), False) for t in (1, 0xf001)),  # a folder's, the library's
         ('a station playing', state('station__stn', Stn, active=1, pid=77), True),
         ('a station stopped', state('station__stn', Stn, active=1), False),
         ('a card app running', card_app, True),
         ('a card app that says wifi=0 running', offline_app, False),
         ('its page open', lambda q: offline_app(q, page=True), False),
         ('its page open over Streaming', lambda q: (q.ui.window('stream_page'), offline_app(q, page=True)), True),
         ('a card app that says wifi=1 running', link_app, False),  # it follows the link; it doesn't hold it
         ('a wifi=1 app holding Wi-Fi via .state', lambda q: hold_app(q, wifi_hold=1), True),
         ('one asking with no link', lambda q: hold_app(q, up=False), False),  # its ask keeps a link, no more
         ('a wifi=1 app whose .state drops wifi_hold', lambda q: hold_app(q, wifi_hold=0), False),
         ('a wifi=0 app whose .state has wifi_hold=1', lambda q: (offline_app(q), setattr(q.fw.var('addon__ap', Ap).a[0], 'wifi_hold', 1), q.up()), False),
         ("a wifi=1 app's page open", lambda q: link_app(q, page=True), True),  # its page uses the network
         ('music playing with a wifiplay=1 app on the card', play_app(2), True),  # there whenever the Q2 is in use
         ('music paused with one', play_app(3), False),
         ('music stopped with one', play_app(1), False),
         ('music playing with one the user stopped', play_app(2, wifi_off=1), False),
         ('music playing with one taken off the card', play_app(2, present=0), False),
         ('music playing with a wifi=1 app that did not ask', play_app(2, wifiplay=0), False),
         ('a scrobble upload', state('scrobble__up', Up, running=1), True),
         ('Network Update downloading', state('netupdate__nu', Nu, state=NU_RUNNING), True),
         ('an Apps job', state('netupdate__sh', Sh, job=JOB_INSTALL), True),
         ('Download Album Lyrics', state('onlinematch__al', Al, running=1), True),
         ('a Tidal download', state('tidal__td', Td, busy=1), True),
         ('a time sync pending on a link', lambda q: (q.set('g_syncnettime_flag', 1), q.up()), True),
         ('a time sync pending with no link', flag('g_syncnettime_flag', 1), False),
         ('a link with nothing to do', Q2.up, False),
         *((f'{name} open', pages(name), True) for name in (
             'stream_page', 'sourcenp_page', 'addon_page', 'qrcode_page', 'apps_page',
             'airplay_page', 'netservice_page', 'synclink_page', 'wifi_page', 'wifitransport_page', 'editwifi_dialog',
             'kbwifiadd_dialog', 'kbwifipass_dialog', 'onlinematching_page', 'tidal_main_page')),
         ('Streaming under Now Playing', pages('stream_page', 'playing_page'), True),
         *((f'{name} open', pages(name), False) for name in ('tidal_downloads', 'streamconf_page', 'playermore_page', 'sysset_page'))]


@pytest.mark.parametrize('link', [0, 1])
def test_the_radio_goes_off_after_five_idle_minutes_associated_or_not_and_unsaved(q2, link):
    assert IDLE == 5 * 60 * 1000  # the changelog's "after 5 minutes"
    q2.bars = q2.status = link
    q2.pass_(POLL)  # the first poll with the row on: the count starts
    q2.pass_(IDLE - POLL)
    assert q2.switched == [] and not q2.off()
    q2.pass_(POLL)
    assert q2.switched == ['off'] and q2.off() and q2.wifi.value == 0
    assert q2.saved == []  # config.ini keeps the user's On: a reboot starts with Wi-Fi
    q2.pass_(2 * IDLE)
    assert q2.switched == ['off']  # once, not a toggle each poll


@pytest.mark.parametrize('station', [False, True])
def test_an_offline_apps_now_playing_needs_the_radio_only_for_a_station(q2, station):
    q2.idle()
    offline_app(q2, page=True)
    q2.fw.var('addon__ap', Ap).a[0].source = 1
    q2.fw.var('station__stn', Stn).active = station
    q2.ui.window('sourcenp_page')
    q2.pass_(POLL)
    assert q2.off() == (not station)


def test_a_station_played_again_waits_for_the_link_of_the_radio_it_wakes(q2, fw):
    """Stopped, a station lets the radio go. Play wakes it, and q2video starts once the link is up; Play again before
    then ends the wait, and the link brings nothing."""
    Config(fw, SMARTWIFI=1)
    Files(fw, {'/tmp/q2-a.stations': b'#Q2STATIONS/1\nhttp://a.example/live\tAlpha\n'})
    q2video = Player(fw)
    fw.mock('fw_waitpid', lambda pid, *_: pid * (q2video.keys().count(b'q') == len(q2video.started)))  # on until a q
    play = fw.fn('media_key', None, C.c_uint)

    def on(ms):
        for _ in range(ms // POLL):
            q2.pass_(POLL)
            fw.fn('station_poll', None)()
        return len(q2video.started)
    q2.up()
    assert fw.fn('stations_play', C.c_int, *[C.c_char_p] * 3)(b'/tmp/q2-a.stations', b'a', b'Radio App') and on(IDLE) == 1
    play(KEY_PLAY)
    on(POLL + IDLE)
    assert q2video.keys() == [b'q'] and q2.switched == ['off']
    play(KEY_PLAY)
    assert on(4 * POLL) == 1 and q2.switched == ['off', 'on']
    q2.up()
    assert on(POLL) == 2

    play(KEY_PLAY)
    on(POLL + IDLE)
    play(KEY_PLAY)
    on(POLL)
    play(KEY_PLAY)
    q2.up()
    assert on(4 * POLL) == 2 and q2.switched == ['off', 'on'] * 2


@pytest.mark.parametrize('link', [False, True])
def test_only_a_connected_sleep_hands_the_channel_to_one_automatic_wake(q2, link):
    joined, first = '/run/q2-wifi-joined', '/run/q2-wifi-first'
    files = Files(q2.fw, {joined: b'last', first: b'stale'}).files
    if link:
        q2.up()
    q2.idle()
    q2.wake()
    assert files == ({first: b'last'} if link else {joined: b'last'})
    q2.pass_(POLL + IDLE)  # even if the supplicant never started
    assert q2.off()
    q2.wake()
    assert first not in files


def test_user_switch_drops_a_pending_short_scan(q2):
    first = '/run/q2-wifi-first'
    files = Files(q2.fw, {'/run/q2-wifi-joined': b'last'}).files
    q2.up()
    q2.idle()
    q2.wake()
    assert first in files
    q2.switch()
    q2.switch()
    assert first not in files


WLAN0, WLAN_OFF = '/sys/class/net/wlan0', O['WLAN_OFF_MS']


def chip(q2, *files):
    """The commands wlan_poll runs, with these files there."""
    q2.files, ran = Files(q2.fw, dict.fromkeys(files, b'')), []
    q2.fw.mock('fw_access', q2.files.access)
    q2.fw.mock('fw_system', lambda cmd, *_: ran.append(C.string_at(cmd).decode()) or 0)
    return ran


@pytest.mark.parametrize('smart', [0, 1])
def test_wifi_and_bluetooth_off_for_thirty_seconds_switch_the_chips_wifi_side_off(q2, smart):
    ran = chip(q2, WLAN0)
    q2.pass_(POLL + WLAN_OFF)
    assert ran == []  # Wi-Fi on
    if not smart: q2.switch()
    while not q2.switched: q2.pass_(POLL)
    q2.pass_(WLAN_OFF - POLL)
    assert ran == []
    q2.pass_(POLL)
    assert ran == ['/usr/bin/q2wlan off &']
    del q2.files.files[WLAN0]
    q2.pass_(4 * WLAN_OFF)
    assert len(ran) == 1
    q2.files.files[WLAN0] = b''  # a Standby's resume loaded the drivers again
    q2.pass_(WLAN_OFF)
    assert len(ran) == 2


@pytest.mark.parametrize('hold', [flag('g_bluetoothflag', 1), flag('g_poweroff_state', 2), flag('wifi_connectstatus', 1)])
def test_the_chip_stays_on_beside_bluetooth_and_while_stock_refuses_its_switch(q2, hold):
    ran = chip(q2, WLAN0)
    q2.switch()
    hold(q2)
    q2.pass_(4 * WLAN_OFF)
    assert ran == []


def test_wifi_off_calls_off_a_start_still_waiting_for_the_chip_and_on_does_not(q2):
    want = host.tools_build.WLAN_WANT
    chip(q2, want)
    q2.switch()
    assert want not in q2.files.files
    q2.files.files[want] = b''
    q2.switch()
    assert want in q2.files.files


def test_with_the_row_off_the_radio_is_never_switched(q2):
    q2.row.value = 0
    q2.pass_(2 * IDLE)
    assert q2.switched == [] and q2.wifi.value == 1


@pytest.mark.parametrize('needed', [0, 1])
def test_the_users_wifi_off_stays_off_whatever_needs_the_network(q2, needed):
    q2.switch()
    assert q2.saved == [SAVED_OFF]
    if needed:
        q2.ui.window('stream_page')
        q2.set('g_usbdet_value', 1)
    q2.pass_(2 * IDLE)
    q2.wake()
    assert q2.wait() == 0 and q2.switched == ['off'] and q2.wifi.value == 0 and not q2.off()


@pytest.mark.parametrize('use,keeps', [n[1:] for n in NEEDS], ids=[n[0] for n in NEEDS])
def test_what_needs_the_network_keeps_the_radio_on_and_nothing_else_does(q2, use, keeps):
    use(q2)
    q2.pass_(POLL + 2 * IDLE)
    assert q2.switched == ([] if keeps else ['off'])


@pytest.mark.parametrize('use,wakes', [(pages('addon_page'), True), (flag('g_usbdet_value', 1), True),
                                       (pages('tidal_downloads'), False), (lambda q: offline_app(q, page=True), False),
                                       (play_app(2), True), (play_app(3), False),
                                       (lambda q: hold_app(q, up=False), False)],
                         ids=['a card app\'s page', 'a cable', 'Tidal Downloads', 'a wifi=0 app\'s page',
                              'music starting with a wifiplay=1 app on the card', 'music paused with one',
                              'an app asking to hold Wi-Fi'])
def test_a_use_brings_the_radio_back_at_the_next_poll_unsaved(q2, use, wakes):
    q2.idle()
    use(q2)
    q2.pass_(POLL)
    assert q2.switched == (['off', 'on'] if wakes else ['off']) and q2.off() == (not wakes) and q2.saved == []


def test_the_five_minutes_count_from_the_last_use(q2):
    q2.set('g_usbdet_value', 1)
    q2.pass_(POLL + IDLE)
    q2.set('g_usbdet_value', 0)  # out after the last poll saw it in
    q2.pass_(IDLE - POLL)
    assert q2.switched == []
    q2.pass_(POLL)
    assert q2.switched == ['off']


def test_a_new_link_counts_as_a_use_so_time_sync_gets_its_five_minutes(q2):
    q2.pass_(IDLE)  # scanning: a poll short of going off
    q2.up()
    q2.pass_(IDLE)
    assert q2.switched == []
    q2.pass_(POLL)
    assert q2.switched == ['off']


def test_a_radio_woken_for_a_page_left_at_once_gets_its_five_minutes(q2):
    q2.idle()
    q2.wake()  # the Wi-Fi page or Streaming's, opened and left before the next poll
    q2.pass_(IDLE - POLL)
    assert q2.switched == ['off', 'on']
    q2.pass_(POLL)
    assert q2.switched == ['off', 'on', 'off']


# An automatic scrobble upload's own wake (scrobble_ui.c scrobble_auto): smart_wifi_auto wakes the radio, and once the
# upload's try is over (smart_wifi_release) the radio goes SMART_RELEASE_MS after its last use, not SMART_IDLE_MS,
# unless anything else has used it since the wake.
RELEASE = O['SMART_RELEASE_MS']


class Auto:
    """scrobble_ui.c's two calls for one automatic upload, with Smart Wi-Fi's radio off: the wake, its link 5 s on,
    the upload on scrobble.c's thread (scrobble_busy) for 3 s from the next poll, and the release at its end, in
    the same pass of the UI loop, before power_poll."""
    def __init__(self, q):
        self.q, self.up = q, q.fw.var('scrobble__up', Up)
        self.wake_fn, self.release = q.fw.fn('smart_wifi_auto', C.c_int), q.fw.fn('smart_wifi_release', None)

    def wake(self):
        assert self.q.off() and self.wake_fn() == 1 and not self.q.off()

    def upload(self, during=lambda q: None):
        self.q.pass_(5 * POLL)
        self.q.up()
        self.q.pass_(POLL)
        self.up.running = 1
        self.q.pass_(POLL)
        during(self.q)
        self.q.pass_(2 * POLL)
        self.up.running = 0
        self.release()


def test_a_radio_woken_for_an_automatic_upload_goes_thirty_seconds_after_it(q2):
    """Nothing else used the radio: it goes SMART_RELEASE_MS after the upload's last poll, unsaved, where it kept
    SMART_IDLE_MS. Its link's arrival was a use too, long over."""
    assert RELEASE == 30 * 1000
    q2.idle()
    auto = Auto(q2)
    auto.wake()
    auto.upload()
    q2.pass_(RELEASE - POLL)
    assert q2.switched == ['off', 'on']
    q2.pass_(POLL)
    assert q2.switched == ['off', 'on', 'off'] and q2.saved == []


def left(name):
    """A page opened for a poll, then left."""
    def use(q):
        page = q.ui.window(name)
        q.pass_(POLL)
        q.ui.wm.children.remove(page)
    return use


def row_again(q):
    q.row.value = 0
    q.pass_(POLL)
    q.row.value = 1


def queue_for_a_poll(q):
    q.queue = 2
    q.pass_(POLL)
    q.queue = 0


@pytest.mark.parametrize('use', [left('stream_page'), lambda q: Press(q).click(None, None), row_again, queue_for_a_poll],
                         ids=['a network page opened and left', 'a press that needs the link',
                              'the Smart Wi-Fi row off and on again', 'a stream queue for a poll'])
def test_anything_else_during_the_upload_keeps_the_five_minutes(q2, use):
    """Any other use between the wake and the upload's end, over by then, makes the radio no longer the upload's
    alone: it goes SMART_IDLE_MS after its last use, as before."""
    q2.idle()
    auto = Auto(q2)
    auto.wake()
    auto.upload(during=use)
    q2.pass_(IDLE - POLL)
    assert q2.switched == ['off', 'on']
    q2.pass_(POLL)
    assert q2.switched == ['off', 'on', 'off']


def test_a_page_opened_after_the_release_gets_its_five_minutes(q2):
    q2.idle()
    auto = Auto(q2)
    auto.wake()
    auto.upload()
    q2.pass_(RELEASE - 2 * POLL)
    left('sourcenp_page')(q2)  # its last poll, a second short of the release's 30 s
    q2.pass_(IDLE - POLL)
    assert q2.switched == ['off', 'on']
    q2.pass_(POLL)
    assert q2.switched == ['off', 'on', 'off']


def test_a_time_sync_pending_at_the_release_keeps_the_radio_and_then_its_thirty_seconds(q2):
    """The link's time sync is the upload's own wake's: still pending when the upload ends, it holds the radio,
    and the 30 s run from its end."""
    q2.idle()
    auto = Auto(q2)
    auto.wake()
    q2.set('g_syncnettime_flag', 1)
    auto.upload()
    q2.pass_(2 * RELEASE)
    assert q2.switched == ['off', 'on']
    q2.set('g_syncnettime_flag', 0)  # cleared after its poll: its last
    q2.pass_(RELEASE - POLL)
    assert q2.switched == ['off', 'on']
    q2.pass_(POLL)
    assert q2.switched == ['off', 'on', 'off']


def test_a_release_for_a_radio_woken_for_something_else_changes_nothing(q2):
    """The automatic upload found the link up, woken by a page left at once: its end leaves SMART_IDLE_MS."""
    q2.idle()
    q2.wake()
    q2.pass_(5 * POLL)
    q2.up()
    q2.pass_(POLL)  # the new link: the last use
    Auto(q2).release()
    q2.pass_(IDLE - POLL)
    assert q2.switched == ['off', 'on']
    q2.pass_(POLL)
    assert q2.switched == ['off', 'on', 'off']


@pytest.mark.parametrize('ending, off_after_s', [('sent', 92), ('failed', 92), ('no link', 60), ('no account', 60)])
def test_each_end_of_the_automatic_upload_s_try_lets_its_radio_go(q2, ending, off_after_s):
    """Through scrobble_auto, from the wake at a due check: the upload sent or failed (3 s, from the next minute's
    check), the wake bringing no link by that check, or a link with no account to send to. The radio goes 30 s
    after its last use; it stayed five minutes (362, 362, 300 and 305 s)."""
    sa, up = q2.fw.var('scrobble_ui__sa', Sa), q2.fw.var('scrobble__up', Up)
    values = {b'AUTO': b'1', **({} if ending == 'no account' else {b'TOKEN': b'abc'})}

    def read(path, section, key, out, default, *_):
        value = values.get(C.string_at(key), b'')
        C.memmove(out, value + b'\0', len(value) + 1)
    q2.fw.mock('toolsReadConfig', read)
    q2.fw.mock('navigator_window_is_exist', lambda *_: 0)
    q2.fw.mock('fw_pthread_create', lambda *_: 0)
    scrobble_auto = q2.fw.fn('scrobble_auto', None)
    q2.idle()
    sa.pending, sa.first_at = 1, (q2.now - 180 * 60000) & 0xffffffff  # due: one listen, three hours old
    woke = q2.now
    scrobble_auto()  # radio off: woken
    assert q2.switched == ['off', 'on']
    while q2.switched == ['off', 'on'] and q2.now - woke < 600000:
        q2.now += POLL  # the UI loop: scrobble_auto, then power_poll's smart_poll
        if ending != 'no link' and q2.now - woke == 5000:
            q2.up()
        if up.running and q2.now - woke == 63000:
            up.done, up.ok, up.sent = 1, int(ending == 'sent'), int(ending == 'sent')
        scrobble_auto()
        q2.poll()
    assert (q2.now - woke) // 1000 == off_after_s and q2.switched == ['off', 'on', 'off']
    assert sa.running == 0 and sa.pending == (0 if ending == 'sent' else 1)


@pytest.mark.parametrize('after_wake', [False, True])
def test_wifi_off_blocks_a_due_upload_even_if_the_signal_bars_linger(q2, fw, after_wake):
    Config(fw, AUTO=1, TOKEN='abc')
    sa = fw.var('scrobble_ui__sa', Sa)
    auto = fw.fn('scrobble_auto', None)
    fw.mock('fw_pthread_create', lambda *_: 0)
    sa.pending, sa.first_at = 1, (q2.now - 180 * 60000) & 0xffffffff
    if after_wake:
        q2.idle()
        auto()
        assert q2.switched == ['off', 'on']
        q2.now += 60000
    q2.switch()  # the user's Off
    q2.bars = 1
    auto()
    assert not fw.calls('fw_pthread_create') and not sa.running and sa.pending == 1
    assert not q2.wifi.value and not q2.off() and q2.saved == [SAVED_OFF]
    q2.switch()
    q2.up()
    q2.now += 60000
    auto()
    assert sa.running and len(fw.calls('fw_pthread_create')) == 1


def test_the_users_own_tap_is_saved_and_the_radio_is_the_users_again(q2):
    q2.idle()
    q2.pass_(IDLE)
    q2.switch()  # Quick Settings shows Off, as the radio is: a tap turns it on
    assert q2.saved == [SAVED_ON] and not q2.off()
    q2.wake()  # Streaming's page: nothing of Smart Wi-Fi's to bring back, and a toggle would turn it off
    assert q2.wait() == 0 and q2.switched == ['off', 'on']
    q2.pass_(IDLE - POLL)  # five minutes from the tap
    assert q2.switched == ['off', 'on']
    q2.pass_(POLL)
    assert q2.switched == ['off', 'on', 'off'] and q2.saved == [SAVED_ON]


def test_only_the_wifi_write_of_smart_wifis_own_toggle_is_dropped(q2):
    q2.idle()
    q2.write(3, b'SYSSET', b'BACKLIGHT')
    q2.write(1, b'Q2POD', b'WIFI')
    assert q2.saved == [(b'SYSSET', b'BACKLIGHT', 3), (b'Q2POD', b'WIFI', 1)]
    assert q2.off()  # and neither is the user's tap: the radio is still Smart Wi-Fi's to bring back


def test_the_row_turned_off_gives_the_radio_back_unsaved_and_leaves_it(q2):
    q2.idle()
    q2.row.value = 0
    q2.pass_(POLL)
    assert q2.switched == ['off', 'on'] and q2.saved == [] and not q2.off()
    q2.pass_(2 * IDLE)
    assert q2.switched == ['off', 'on']


@pytest.mark.parametrize('name,refused,ready', [('NET_TYPE', 1, 2), ('wifi_initstatus', 2, 0), ('wifi_connectstatus', 1, 2),
                                                ('g_testmode_flag', 1, 0), ('g_poweroff_state', 2, 0), ('g_guideflag', 1, 0)])
def test_the_switch_waits_both_ways_while_stock_would_refuse_its_own(q2, name, refused, ready):
    q2.set(name, refused)
    q2.pass_(POLL + 2 * IDLE)
    assert q2.switched == []
    q2.set(name, ready)
    q2.pass_(POLL)
    assert q2.switched == ['off']
    q2.set(name, refused)
    q2.ui.window('stream_page')
    q2.pass_(IDLE)
    q2.wake()
    assert q2.switched == ['off'] and q2.off()
    q2.set(name, ready)
    q2.pass_(POLL)
    assert q2.switched == ['off', 'on']


def test_between_polls_a_pass_of_the_ui_loop_reads_only_the_clock(fw, q2):
    q2.pass_(POLL)
    before = len(fw.calls())
    q2.now += POLL - 1
    q2.poll()
    assert [name for name, _ in fw.calls()[before:]] == ['time_now_ms']
    q2.now += 1
    q2.poll()
    assert 'window_manager' in [name for name, _ in fw.calls()[before:]]  # the window stack, looked through again


def test_the_idle_time_is_counted_across_the_clocks_wrap(q2):
    q2.now = (1 << 32) - IDLE // 2
    q2.pass_(IDLE)
    assert q2.switched == []
    q2.pass_(POLL)
    assert q2.switched == ['off']
    q2.ui.window('stream_page')
    q2.pass_(POLL)
    assert q2.switched == ['off', 'on']


# The Wi-Fi page, and the wait for a woken radio's link.
@pytest.mark.parametrize('radio', ['off for Smart Wi-Fi', 'waking', 'on', 'off by the user'])
def test_the_wifi_page_shows_the_users_setting_the_radio_back_before_stock_reads_it(fw, q2, radio):
    first = '/run/q2-wifi-first'
    files = Files(fw, {'/run/q2-wifi-joined': b'last'}).files
    if radio in ('off for Smart Wi-Fi', 'waking'):
        q2.up()
        q2.idle()
    if radio == 'waking':
        q2.wake()
        assert first in files
    if radio == 'off by the user':
        q2.switch()
    switched, saved, seen = len(q2.switched), list(q2.saved), []
    fw.mock('stock_wifi_page_trampoline', lambda win, ctx, *_: seen.append((win, ctx, q2.wifi.value, first in files)) or 55)
    assert fw.fn('ringnav_wifi_page', C.c_int, C.c_void_p, C.c_void_p)(0x11, 0x22) == 55
    assert seen == [(0x11, 0x22, radio != 'off by the user', False)]  # the network picker needs every channel
    assert q2.switched[switched:] == (['on'] if radio == 'off for Smart Wi-Fi' else []) and q2.saved == saved


@pytest.mark.parametrize('now', [1000, 1 << 20])  # 1000: no wake to count from is not a wake at the clock's 0
def test_with_the_radio_as_the_user_left_it_nothing_waits_for_a_link(q2, now):
    q2.now = now
    assert q2.wait() == 0 and q2.switched == []  # no link, and none coming: the caller says so, as stock's would


def test_the_users_tap_ends_the_wait_for_smart_wifis_wake(q2):
    q2.idle()
    assert q2.wait() == 1
    q2.switch()  # the user's Off while the link was coming
    assert q2.saved == [SAVED_OFF] and q2.wait() == 0 and q2.switched == ['off', 'on', 'off']


@pytest.mark.parametrize('bars,status,waits', [(0, 0, 1), (1, 0, 1), (0, 1, 1), (1, 1, 0)])
def test_the_ask_wakes_the_radio_and_waits_for_both_the_bars_and_the_connect_status(q2, bars, status, waits):
    q2.idle()
    assert q2.wait() == 1 and q2.switched == ['off', 'on'] and q2.saved == []
    q2.now += 3000
    q2.bars, q2.status = bars, status
    assert q2.wait() == waits and q2.switched == ['off', 'on']
    if not waits:
        q2.bars = q2.status = 0
        assert q2.wait() == 0  # that wake's wait is over: a link lost later is the caller's to report


@pytest.mark.parametrize('woken_by', ['the ask', 'a page'])
def test_a_wake_that_brings_no_link_is_waited_for_fifteen_seconds_and_no_longer(q2, woken_by):
    q2.idle()
    if woken_by == 'a page':
        q2.wake()  # Streaming's page opening (ringnav_stream): the row pressed there waits from this wake
    else:
        assert q2.wait() == 1
    q2.now += CONNECT - 1
    assert q2.wait() == 1
    q2.now += 1
    assert q2.wait() == 0 and q2.wait() == 0 and q2.switched == ['off', 'on']


def test_while_stock_refuses_its_switch_the_wait_ends_fifteen_seconds_from_the_ask(q2):
    q2.idle()
    q2.set('wifi_initstatus', 2)
    q2.up()  # the bars and the status as read a second ago, before the radio went off
    assert q2.wait() == 1
    q2.now += CONNECT - 1
    assert q2.wait() == 1
    q2.now += 1
    assert q2.wait() == 0 and q2.switched == ['off'] and q2.off()


# A press that needs the link.
def test_a_press_with_a_link_and_the_radio_as_the_user_left_it_goes_on(q2):
    q2.up()
    press = Press(q2)
    press.click(5, 0x77)
    assert press.went == [5] and q2.toasts == [] and q2.timers == [] and q2.switched == []


def test_a_press_with_no_link_and_none_coming_says_so(q2):
    press = Press(q2)
    press.click(5, 0x77)
    assert press.went == [] and q2.toasts == [NO_LINK] and q2.timers == [] and q2.switched == []


def test_a_press_while_the_radio_comes_back_is_held_and_runs_once_the_link_is_up(q2):
    q2.idle()
    press = Press(q2)
    press.click(5, 0x77)
    assert press.went == [] and q2.toasts == [WAIT] and q2.switched == ['off', 'on'] and q2.saved == []
    q2.tick(4)
    assert press.runs == [(5, 0x77)] and len(q2.timers) == 1
    q2.up()
    q2.tick()
    assert press.runs == [(5, 0x77), (5, None)] and press.went == [5] and q2.toasts == [WAIT] and q2.timers == []
    press.click(6, 0x77)  # nothing is held any more: the next press goes on, and the radio's five minutes run again
    assert press.went == [5, 6] and q2.toasts == [WAIT]
    q2.pass_(2 * IDLE)
    assert q2.switched == ['off', 'on', 'off']


def test_a_press_after_the_next_idle_minutes_is_held_as_the_first_was(q2):
    press = Press(q2)
    for n in 1, 2, 3:
        q2.switched.clear(), q2.toasts.clear()
        q2.idle()
        press.click(n, 0x77)
        assert len(press.went) == n - 1 and q2.toasts == [WAIT]
        q2.up()
        q2.tick()
        assert press.went[-1] == n and q2.toasts == [WAIT] and q2.timers == []


@pytest.mark.parametrize('refused', [0, 1])  # 1: stock would refuse its switch, so the radio is still off at the end
def test_a_press_held_fifteen_seconds_with_no_link_runs_unheld_to_fail_as_it_would_have(q2, refused):
    q2.idle()
    q2.set('wifi_initstatus', 2 * refused)
    press = Press(q2)
    press.click(5, 0x77)
    q2.tick(CONNECT // TICK - 1)
    assert len(press.runs) == 1
    q2.tick()
    assert len(press.runs) == 2 and press.went == [] and q2.toasts == [WAIT, NO_LINK] and q2.timers == []


def test_a_second_press_joins_the_held_one_even_with_the_link_up(q2):
    q2.idle()
    press = Press(q2)
    press.click(5, 0x77)
    q2.up()
    press.click(5, 0x77)  # before the timer's next turn
    assert press.went == [] and q2.toasts == [WAIT, WAIT] and len(q2.timers) == 1
    q2.tick()
    assert press.went == [5] and q2.timers == []


def test_a_press_of_another_row_takes_the_held_ones_place(q2):
    q2.idle()
    first, second = Press(q2), Press(q2)
    first.click(1, 0x77)
    second.click(2, 0x77)
    q2.up()
    q2.tick()
    assert (first.went, second.went) == ([], [2]) and q2.timers == []


def test_a_held_press_is_dropped_once_its_page_is_left(q2):
    q2.idle()
    press = Press(q2)
    press.click(5, 0x77)
    playing = q2.ui.window('playing_page')
    q2.up()
    q2.tick()
    q2.ui.destroy(playing.addr)  # and back: it is not kept for later
    q2.tick()
    assert len(press.runs) == 1 and q2.timers == []


def test_a_toast_and_the_volume_over_the_page_do_not_drop_its_held_press(q2):
    q2.idle()
    press = Press(q2)
    press.click(5, 0x77)
    q2.ui.window('msginfo_dialog')
    q2.ui.window('volume_dialog')
    q2.up()
    q2.tick()
    assert press.went == [5]


@pytest.mark.parametrize('closes', [0, 1])
def test_a_sliding_page_is_looked_at_again_once_the_slide_ends(q2, closes):
    q2.idle()
    apps = q2.ui.window('apps_page')
    press = Press(q2)
    press.click(5, 0x77)
    q2.up()
    q2.sliding = 1  # Return: the page slides out, still the top window
    q2.tick()
    assert len(press.runs) == 1 and len(q2.timers) == 1
    q2.sliding = 0
    if closes:
        q2.ui.destroy(apps.addr)
    q2.tick()
    assert press.went == ([] if closes else [5]) and q2.timers == []


def test_another_page_where_the_closed_one_was_does_not_get_its_press(q2):
    q2.idle()
    apps = q2.ui.window('apps_page')
    press = Press(q2)
    press.click(5, 0x77)
    apps.name = 'sourcenp_page'  # closed, and the next window opened at its address
    q2.up()
    q2.tick()
    assert len(press.runs) == 1 and q2.timers == []


@pytest.mark.parametrize('row, press, held', [(b'streaming', 'addon_open', True), (b'library', 'addon_lib_open', False)])
def test_a_card_app_s_streaming_row_is_held_for_the_link_and_its_library_row_is_not(fw, q2, row, press, held):
    """What a Library app lists is on the card: its row waits for no link (its page: test_addon_page.py)."""
    q2.idle()
    card(fw, foo=b'name=Foo\nrow=%s\n' % row)  # its files; the clock stays the Q2's
    fw.mock('time_now_ms', lambda *_: q2.now & 0xffffffff)
    fw.fn('addon_scan', C.c_int)()
    fw.fn(press, C.c_int, C.c_void_p, C.c_void_p)(0, None)
    assert (q2.toasts, len(q2.timers), q2.switched) == (([WAIT], 1, ['off', 'on']) if held else ([], 0, ['off']))


def test_a_synclink_row_without_a_name_reads_as_an_empty_one(fw):
    made: list = []
    fw.mock('synclink_string', lambda string, text, *_: made.append((string, C.string_at(text))) or 0)
    text = fw.fn('ringnav_text', None, C.c_void_p, C.c_char_p)
    for value in ('周杰倫'.encode(), b'', None): text(0x1234, value)
    assert made == [(0x1234, '周杰倫'.encode()), (0x1234, b''), (0x1234, b'')]


def test_a_row_with_the_radio_as_the_user_left_it_is_not_held(q2):
    fn, runs = q2.action()
    assert q2.hold(fn, 5, None) == 0 and q2.toasts == [] and q2.timers == [] and q2.switched == []


@pytest.mark.parametrize('case', ['another page than its own', 'a page name too long to keep', 'no page', 'no timer'])
def test_a_press_that_cannot_be_held_runs_now_as_without_smart_wifi(fw, q2, case):
    q2.idle()
    if case == 'a page name too long to keep':
        q2.ui.window('p' * 32)
    if case == 'no page':
        q2.ui.destroy(q2.home.addr)
    if case == 'no timer':
        fw.mock('timer_add', lambda *_: 0)
    fn, runs = q2.action()
    assert q2.hold(fn, 5, b'apps_page' if case == 'another page than its own' else None) == 0 and q2.toasts == []
    q2.up()
    q2.tick()
    assert runs == [] and q2.timers == []  # the caller's to run: never a second time from a timer


@pytest.mark.parametrize('name,page', [('apps_page', b'apps_page'), ('p' * 31, None)])
def test_a_press_on_its_own_page_is_held_with_its_argument(q2, name, page):
    q2.idle()
    q2.ui.window(name)
    fn, runs = q2.action()
    assert q2.hold(fn, 5, page) == 1 and q2.toasts == [WAIT] and runs == []
    q2.up()
    q2.tick()
    assert runs == [(5, None)]


# Stock's three actions that check the link once.
def rows(q2, parent, n):
    """n rows as stock builds them: each list_item and its button named by its index."""
    items = [q2.ui.add('list_item', parent, name=str(k)) for k in range(n)]
    return items, [q2.ui.add('button', item, name=str(k)) for k, item in enumerate(items)]


def test_tidals_row_waits_for_the_link_and_is_found_again_in_homes_streaming_list(fw, q2):
    q2.idle()
    rows(q2, q2.ui.add('scroll_view', q2.home, name='scroll_view_library'), 1)  # Home's Split: its Library list first
    items, buttons = rows(q2, q2.ui.add('scroll_view', q2.home, name='scroll_view_streamsset'), 1)
    stock: list = []
    fw.mock('stock_stream_row_trampoline', lambda row, event, *_: stock.append((row, event)) or 9)
    assert fw.fn('ringnav_stream_row', C.c_int, C.c_void_p, C.c_void_p)(buttons[0].addr, 0x77) == 0
    assert stock == [] and q2.toasts == [WAIT] and q2.switched == ['off', 'on']
    q2.tick()
    assert stock == []
    q2.up()
    q2.tick()
    assert stock == [(items[0].addr, 0)] and q2.timers == []


@pytest.mark.parametrize('index,held', [(0, 0), (1, 0), (2, 1)])
def test_network_service_holds_wifi_transfer_alone_dlna_and_airplay_switch_at_once(fw, q2, index, held):
    q2.idle()
    page = q2.ui.window('netservice_page')
    items, buttons = rows(q2, page, 3)
    stock: list = []
    fw.mock('stock_netservice_row_trampoline', lambda row, event, *_: stock.append((row, event)) or 9)
    result = fw.fn('ringnav_netservice_row', C.c_int, C.c_void_p, C.c_void_p)(buttons[index].addr, 0x77)
    assert (result, stock, q2.toasts) == ((0, [], [WAIT]) if held else (9, [(buttons[index].addr, 0x77)], []))
    q2.up()
    q2.tick()
    assert stock == [(items[2].addr, 0) if held else (buttons[index].addr, 0x77)]


@pytest.mark.parametrize('refused', [0, 1])
def test_a_lost_link_stops_the_dlna_receiver_on_a_worker_and_starts_no_other_before_it_ends(fw, refused):
    """docs/internals.md: the worker is tried again at the next poll, and polls are skipped until it returns."""
    stock, stops, workers, lost, rc = [], [], [], [0], [11] * refused
    disconnect, poll = fw.fn('dlna_disconnect', None), fw.fn('ringnav_dmr_poll', C.c_int)

    def stock_poll(*_):
        stock.append(1)
        if lost and not lost.pop():
            disconnect()  # as stock's own poll does on a lost link
        return 7

    fw.mock('stock_dmr_poll_trampoline', stock_poll)
    fw.mock('dmrStopService', lambda *_: stops.append(1))
    fw.mock('fw_pthread_create', lambda t, attr, fn, arg, *_: rc.pop() if rc else workers.append(fn) or 0)
    assert poll() == 7 and len(stock) == 1 and len(workers) == 1 - refused
    for _ in range(3):  # a link is up again
        assert poll() == 0 and len(stock) == 1 and len(workers) == 1 and not stops
    C.CFUNCTYPE(C.c_void_p, C.c_void_p)(workers[0])(None)
    assert stops == [1]
    assert poll() == 7 and len(stock) == 2 and len(workers) == 1 and stops == [1]


@pytest.mark.parametrize('size, start, put', [(0, 0, 1), (3, 0, 1), (3, 3, 1), (3, 4, 0), (0, 100, 0), (3, -1, 0), (3, 2**31 - 1, 0)])
def test_a_qplay_insert_past_the_queue_as_it_is_now_adds_nothing(fw, size, start, put):
    done: list = []
    fw.mock('dmrRenderQplayQueueSize', lambda *_: size)
    fw.mock('dmrRenderQplayQueueInsert', lambda at, *_: done.append(at))
    fw.mock('dmrRenderClearQPlayList', lambda *_: done.append('dropped'))
    fw.fn('ringnav_qplay_insert', None, C.c_int)(start)
    assert done == ([start] if put else ['dropped'])


@pytest.mark.parametrize('size, start, end, taken', [
    (100, 0, 100, (0, 100)), (100, 1, 200, (1, 100)), (100, 5, 6, (5, 6)), (100, -1, 3, (0, 3)), (100, 99, 100, (99, 100)),
    (0, 0, 100, None), (3, 5, 100, None), (3, 3, 4, None), (3, 2, 1, None), (3, 2**31 - 1, -2**31, None), (0, 0, -1, None)])
def test_a_qplay_removal_takes_the_tracks_the_queue_has_now(fw, size, start, end, taken):
    done: list = []
    fw.mock('dmrRenderQplayQueueSize', lambda *_: size)
    fw.mock('dmrRenderQplayQueueRemoveRange', lambda a, b, *_: done.append((a, b)))
    fw.fn('ringnav_qplay_remove', None, C.c_int, C.c_int)(start, end)
    assert done == [taken] * (taken is not None)


@pytest.mark.parametrize('page,pressed,held', [('playermore_page', 'top', 1), ('playermore_page', 'home', 0), ('playing_page', 'top', 0)])
def test_mores_download_cover_and_lyrics_waits_for_the_link_on_more_alone(fw, q2, page, pressed, held):
    q2.idle()
    top = q2.ui.window(page)
    win = top.addr if pressed == 'top' else q2.home.addr
    stock: list = []
    fw.mock('stock_online_match_trampoline', lambda w, *_: stock.append(w) or 9)
    result = fw.fn('ringnav_online_match', C.c_int, C.c_void_p)(win)
    assert (result, stock, q2.toasts) == ((0, [], [WAIT]) if held else (9, [win], []))
    q2.up()
    q2.tick()
    assert stock == [win]


def test_stocks_actions_run_at_once_with_the_radio_as_the_user_left_it(fw, q2):
    stock: list = []
    fw.mock('stock_stream_row_trampoline', lambda row, event, *_: stock.append((row, event)) or 9)
    fw.mock('stock_netservice_row_trampoline', lambda row, event, *_: stock.append((row, event)) or 9)
    fw.mock('stock_online_match_trampoline', lambda win, *_: stock.append(win) or 9)
    tidal = rows(q2, q2.ui.add('scroll_view', q2.ui.window('stream_page'), name='scroll_view_streamsset'), 1)[1][0]
    assert fw.fn('ringnav_stream_row', C.c_int, C.c_void_p, C.c_void_p)(tidal.addr, 0x77) == 9
    transfer = rows(q2, q2.ui.window('netservice_page'), 3)[1][2]
    assert fw.fn('ringnav_netservice_row', C.c_int, C.c_void_p, C.c_void_p)(transfer.addr, 0x77) == 9
    more = q2.ui.window('playermore_page')
    assert fw.fn('ringnav_online_match', C.c_int, C.c_void_p)(more.addr) == 9
    assert stock == [(tidal.addr, 0x77), (transfer.addr, 0x77), more.addr]
    assert q2.toasts == [] and q2.timers == [] and q2.switched == []


# The automatic upload's wakes (scrobble_ui.c scrobble_auto, docs/internals.md#scrobbling).
class Listening:
    """Music playing on with Smart Wi-Fi on and [SCROBBLE] AUTO=1 (a ListenBrainz token on the card): a song heard
    every 4 minutes and the UI loop's scrobble_auto at each poll. network: whether a woken radio finds a link, 5 s
    on; sent: how an upload's thread ends, 3 s after it starts. wakes: when the radio came on; uploads: when each
    upload started."""
    def __init__(self, q, network=False, sent=True):
        self.q, self.network, self.sent, self.wakes, self.uploads, self.link_at = q, network, sent, [], [], None
        self.up = q.fw.var('scrobble__up', Up)
        values = {b'TOKEN': b'abc', b'AUTO': b'1'}
        def read(path, section, key, out, default, *_):
            value = values.get(C.string_at(key), b'')
            C.memmove(out, value + b'\0', len(value) + 1)
        m = q.fw.mock
        m('toolsReadConfig', read)
        m('fw_pthread_create', lambda t, attr, fn, arg, *_: self.uploads.append(q.now) or 0)
        m('navigator_window_is_exist', lambda *_: 0)
        def switch(toggle=1, *_):
            Q2.switch(q, toggle)
            if q.wifi.value:
                self.wakes.append(q.now)
                self.link_at = q.now + 5000 if self.network else None
        m('wifi_switch', switch)
        self.auto, self.listened = q.fw.fn('scrobble_auto', None), q.fw.fn('scrobble_listened', None)
        q.idle()
        self.song = q.now + 240000

    def run(self, minutes):
        q, end = self.q, self.q.now + minutes * 60000
        while q.now < end:
            q.now += POLL
            if self.link_at and q.now >= self.link_at:
                q.up()
                self.link_at = None
            q.poll()
            if q.now >= self.song:
                self.listened()
                self.song += 240000
            if self.up.running and not self.up.done and q.now - self.uploads[-1] >= 3000:
                self.up.done, self.up.ok, self.up.sent = 1, int(self.sent), int(self.sent)
            self.auto()

    def gaps(self, since=0):
        """Whole minutes between the radio's wakes, from wake since on."""
        w = self.wakes[since:]
        return [(b - a) // 60000 for a, b in zip(w, w[1:])]


def test_an_automatic_upload_that_finds_no_link_wakes_the_radio_less_and_less_often(q2):
    """Away from any known network each wake for the automatic upload brings no link, and each kept the radio on for
    Smart Wi-Fi's five minutes: the next wake now comes 30 minutes after the last try, then 60, then every 120. It
    came every half hour at most, sooner while the listens since pulled the retry in."""
    day = Listening(q2)
    day.run(8 * 60)
    assert day.gaps() == [31, 61, 121, 121] and not day.uploads


def test_with_automatic_uploads_off_listening_never_wakes_the_radio(q2):
    day = Listening(q2, network=True)

    def read(path, section, key, out, default, *_):
        value = {b'TOKEN': b'abc', b'AUTO': b'0'}.get(C.string_at(key), b'')
        C.memmove(out, value + b'\0', len(value) + 1)
    q2.fw.mock('toolsReadConfig', read)
    day.run(6 * 60)
    assert not day.wakes and not day.uploads


def test_back_on_a_network_the_upload_goes_and_a_success_starts_the_waits_over(q2):
    """Coming back to a known network, a link up for anything else (here Streaming's page wakes the radio) uploads at
    the next minute's check, however long the next wake would still wait. The upload sent, the count starts over: the
    next try that finds no link is followed by a wake 30 minutes on, not 120."""
    day = Listening(q2)
    day.run(6 * 60)
    assert len(day.wakes) == 4 and not day.uploads  # the next wake would wait 120 minutes
    day.network = True
    page = q2.ui.window('stream_page')
    day.run(2)
    assert len(day.uploads) == 1 and day.up.ok and len(day.wakes) == 5  # the page's wake, its link, the upload
    q2.ui.wm.children.remove(page)
    day.network, woken = False, len(day.wakes)
    day.run(4 * 60)
    assert day.gaps(since=woken)[:2] == [31, 61]  # after the next listens' first miss: 30, then 60 again
