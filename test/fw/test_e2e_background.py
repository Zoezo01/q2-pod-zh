"""End to end, what the Q2 does on the network by itself, with no key pressed (docs/manual/guide.html, Automatic
Uploads, Smart Wi-Fi and Update Notifications): the UI loop's own passes (ringnav_sleep) start it, tell of it and put
the radio away. The Q2 and its music are test_e2e_library's, its card and network test_e2e_network's."""
import ctypes as C
import json
from types import SimpleNamespace

import pytest

from conftest import O, POD
from test_e2e_library import ALPHA, STOPPED, music_card, q2, restart  # noqa: F401 (fixtures)
from test_e2e_network import LATEST, NEWER, Card, Net, Reply
from test_scrobble import HEADER, INI, LB_URL, LOG

THREADS = 'scrobble__worker', 'netupdate__nc_worker'  # the upload, and the look for a newer release
LOCAL = 'system__stall_watch', 'system__logo_sync'  # the UI loop's first passes start them; neither uses the network


@pytest.fixture
def online():
    """Wi-Fi for a Q2: stock's switch, with a link 5 s after the radio comes on, and what answers beyond it. radio: each
    turn of the switch; sent: the artists and titles each upload brought ListenBrainz; others: the threads
    started that are neither THREADS nor LOCAL."""
    net = C.c_int.from_address(O['NET_TYPE'])  # stock's address, in conftest's map, which outlives the test
    was, net.value = net.value, 2  # the network module is up for Wi-Fi

    class Online:
        def __init__(self, q):
            self.q, self.link_at, self.radio, self.sent, self.threads, self.others = q, q.ms, [], [], [], []
            fw = q.fw
            self.wifi, self.page = fw.var('g_wififlag', C.c_ubyte), 'home_page'
            self.wifi.value = fw.var('g_backlight_status', C.c_ubyte).value = 1
            world = SimpleNamespace(fw=fw, mock=fw.mock, log=[])
            self.net, card = Net(world), Card(world)
            for path, data in {'/mnt/data/config.ini': b'', **q.disk.files}.items():  # its values in q.config
                card.put(path, data)
            q.disk.files = card.files
            self.net.route(LB_URL, self.listens)
            workers, local = ([C.cast(getattr(fw.lib, name), C.c_void_p).value for name in known] for known in (THREADS, LOCAL))
            window, names = q.widget(0, 'window'), {}
            for name, fn in {
                    'wifi_switch': self.switch, 'get_wifisignal': lambda *_: 3 if self.up() else -1,
                    'networkGetConnectStatus': lambda *_: int(self.up()),
                    'stock_write_config_trampoline': lambda v, section, key, *_:
                        q.config.__setitem__(C.string_at(key).decode(), str(C.c_int(v).value)),
                    'fw_pthread_create': lambda t, attr, fn, arg, *_: self.threads.append(fn) if fn in workers else fn in local or self.others.append(fn),
                    'window_manager_get_top_window': lambda *_: window,
                    'widget_get_prop_str': lambda w, key, default, *_: C.addressof(names.setdefault(
                        self.page, C.create_string_buffer(self.page.encode()))) if w == window else default}.items():
                fw.mock(name, fn)

        def up(self):
            return bool(self.wifi.value) and self.q.ms >= self.link_at

        def switch(self, *_):
            self.wifi.value ^= 1
            self.radio.append(bool(self.wifi.value))
            self.link_at = self.q.ms + 5000
            self.q.fw.fn('ringnav_write_config', C.c_int, C.c_int, C.c_char_p, C.c_char_p)(self.wifi.value, b'SYSSET', b'WIFI')

        def listens(self, url):
            (handle,) = self.net.handles.values()
            payload = json.loads(C.string_at(handle.opts[10015]))['payload']  # POSTFIELDS
            tracks = [listen['track_metadata'] for listen in payload]
            self.sent.append([(track['artist_name'], track['track_name']) for track in tracks])
            return Reply(body=b'{"status":"ok"}')

        def wait(self, minutes):
            """The Q2 left alone: a pass every 10 s, and each thread to its end between two."""
            for _ in range(minutes * 6):
                self.q.ms += 10_000
                self.q.ui_pass()
                while self.threads:
                    C.CFUNCTYPE(C.c_void_p, C.c_void_p)(self.threads.pop())(None)
    yield Online
    net.value = was


def test_an_albums_listens_go_up_by_themselves_on_a_radio_woken_for_them_alone(q2, online):  # noqa: F811
    files, tags = music_card()
    for path in tags:
        tags[path]['seconds'] = 200
    tags[ALPHA + '02 Noon.flac']['artist'] = 'Alpha feat. Guest'  # on Alpha's album; the listen is this artist's
    files[INI] = b''  # there, its values in q.config
    q = q2(files, tags, config={'SMARTWIFI': '1', 'TOKEN': 'tok', 'AUTO': '1'})
    wifi = online(q)
    q.update()
    q.albums()
    q.open_album('First', 'Alpha')
    q.pick('Dawn')
    q.play_for(3 * 200)
    assert q.status == STOPPED and wifi.radio == [False]  # nothing used Wi-Fi for five minutes

    # The three listens wait on the card, and go within three hours of the first
    log = q.disk.files[LOG]
    assert log.startswith(HEADER) and len(log.splitlines()) == 3 + 3 and not wifi.sent
    wifi.wait(3 * 60)
    assert wifi.sent == [[('Alpha', 'Dawn'), ('Alpha feat. Guest', 'Noon'), ('Alpha', 'Dusk')]] and q.disk.files[LOG] == HEADER
    assert wifi.radio == [False, True, False] and 'WIFI' not in q.config  # and the Wi-Fi setting as the user left it


def test_home_tells_of_a_new_release_once_and_again_only_of_the_next(q2, restart, online):  # noqa: F811
    def look(q, tag, page):
        """The Q2 on for ten minutes on page, then on Home, with tag the latest release: what it says."""
        wifi = online(q)
        wifi.net.route(LATEST, Reply(302, location=LATEST.replace('latest', f'tag/{tag}')))
        wifi.page = page
        wifi.wait(10)
        assert q.toasts == []  # only on Home
        wifi.page = 'home_page'
        wifi.wait(10)
        return q.toasts

    def notice(tag):
        return f'Q2 Pod {tag} is out: System Update → Network update'

    q = q2(*music_card())
    assert look(q, NEWER, 'playing_page') == [notice(NEWER)]
    q = restart(q)
    assert look(q, NEWER, 'playing_page') == []
    q = restart(q)
    assert look(q, '9.9.9', 'playing_page') == [notice('9.9.9')]


@pytest.mark.parametrize('config,private,asked', [
    ({}, False, [LATEST] * 2),  # as it comes: the look for a newer release, at once and a day later
    ({'REMINDDAILY': '0'}, False, []),  # Update Notifications Off
    ({'TOKEN': 'tok'}, False, [LATEST] * 2),  # an account alone sends no listen
    ({'TOKEN': 'tok', 'AUTO': '1'}, True, [LATEST] * 2),  # Automatic Uploads, in a Private Session
    ({'TOKEN': 'tok', 'AUTO': '1'}, False, [LATEST, LB_URL, LATEST])])  # and out of one: the album goes up
def test_a_q2_left_alone_for_a_day_asks_for_nothing_else(q2, online, config, private, asked):  # noqa: F811
    """An album played, then 26 hours on Wi-Fi with no key pressed: every request Q2 Pod's code makes."""
    files, tags = music_card()
    for path in tags:
        tags[path]['seconds'] = 200
    files[INI] = b''  # there, its values in q.config
    q = q2(files, tags, config=config)
    wifi = online(q)
    wifi.net.route(LATEST, Reply(302, location=LATEST.replace('latest', f'tag/{NEWER}')))
    q.update()
    q.albums()
    q.open_album('First', 'Alpha')
    if private:
        q.fw.fn('pod_click', C.c_int, C.c_void_p, C.c_void_p)(POD['POD_PRIVATE'], None)
    q.pick('Dawn')
    q.play_for(3 * 200)
    wifi.wait(26 * 60)
    assert wifi.net.asked == asked and not wifi.others
    assert q.status == STOPPED
