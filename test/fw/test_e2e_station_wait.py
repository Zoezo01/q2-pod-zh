"""End to end, a station that waits for Wi-Fi (docs/manual/guide.html, Smart Wi-Fi): with the radio put away it is woken, and the
station starts once the link is up, once. Local music chosen meanwhile ends the wait for good, and a player that cannot start says
so. Smart Wi-Fi's side is test_smart_wifi's, q2video test_station's."""
import ctypes as C

import pytest

from conftest import Config, Files
from test_smart_wifi import CONNECT, POLL, q2  # noqa: F401 (q2)
from test_station import Player, stn


@pytest.fixture
def waiting(q2, fw):  # noqa: F811
    """The radio put away after five idle minutes, then a station picked: q2video not started, the radio woken."""
    Config(fw, SMARTWIFI=1)
    Files(fw, {'/tmp/q2-a.stations': b'#Q2STATIONS/1\nhttp://a.example/live\tAlpha\n'})
    q2.up()
    q2.idle()
    q2.q2video = Player(fw, ends=False)
    q2.say = lambda: stn(fw).state

    def on(ms):
        for _ in range(ms // POLL):
            q2.pass_(POLL)
            fw.fn('station_poll', None)()
        return len(q2.q2video.started)
    q2.on = on
    assert fw.fn('stations_play', C.c_int, *[C.c_char_p] * 3)(b'/tmp/q2-a.stations', b'a', b'Radio App')
    assert on(2 * POLL) == 0 and q2.switched == ['off', 'on'] and q2.say() == b'connecting'
    return q2


def test_a_station_starts_once_when_the_link_comes(waiting):
    waiting.up()
    assert waiting.on(10 * POLL) == 1 and not waiting.q2video.sent


def test_local_music_chosen_while_a_station_waits_plays_on_when_the_link_comes(waiting, fw):
    status = fw.fn('station_status', C.c_int)
    assert status() == 2  # it counts as playing while it waits
    fw.fn('ringnav_start_player', C.c_int)()
    assert status() == 0
    waiting.up()
    assert waiting.on(CONNECT + 10 * POLL) == 0 and status() == 0


@pytest.mark.parametrize('link', [True, False])
def test_a_station_whose_player_cannot_start_after_the_wait_says_so_and_tries_no_more(waiting, fw, link):
    waiting.q2video.pid = 0
    if link:
        waiting.up()
    assert waiting.on(CONNECT + 10 * POLL) == 1
    assert waiting.say() == b'error' and fw.fn('station_status', C.c_int)() == 3
    waiting.q2video.pid = 4242
    fw.fn('station_set_playing', None, C.c_int)(1)  # Play tries again, now with a link or a wait of its own
    waiting.up()
    assert waiting.on(10 * POLL) == 2 and waiting.say() == b'connecting'
