"""What ends a radio station and the card apps for good: Stop Streaming Services (docs/manual/guide.html, Streaming),
Rockbox taking the Q2 over (docs/boot.md, Apps that take over the device) and a card game with its own sound
(docs/internals.md, A game with the sound).

End to end on test_e2e_network's Q2, run by the firmware's own UI loop (ringnav_sleep): a card app hands its station to
the Q2 while a second app runs, then the user ends them from a row. What is checked is what they would find after it:
the sound free, no app left running, the headset's button on their own music."""
import ctypes as C

import pytest

from test_e2e_network import TIDAL, Reply, Server, TidalQueue, cdn, installed, low, streaming, w  # noqa: F401

LOCAL, STATION = 1, 3  # media_owner's: whose the sound and the media keys are
PLAYPAUSE = 164  # the headset's button
RUNNING = {'/tmp/q2-foo', '/tmp/q2-radio'}  # an app's pid file, there while its loop runs


class Radio:
    """Foo and Radio on the card, and what the firmware forks: q2video playing Radio's station, which ends at the q on
    its socket, and a game (game, its pid), which ends when the test says so."""
    def __init__(self, w):
        installed(w, extra={'.radio/q2-radio': b'b', '.radio/q2app': b'name=Radio\nsource=1\n', '.radio/run': b'',
                            '.rockbox/q2-rockbox': b'b', '.rockbox/q2app': b'name=Rockbox\nrow=library\ntakeover=1\n',
                            '.snake/q2-snake': b'b', '.snake/q2app': b''})
        self.w, self.forked, self.alive, self.game, self.local_presses = w, [], set(), 0, 0
        w.mock('fw_fork', self.fork)
        w.mock('fw_waitpid', lambda pid, *_: 0 if pid in self.alive else pid)
        w.mock('player_stop', lambda *_: setattr(w, 'playing', 1))
        w.mock('player_play_pause', lambda *_: setattr(self, 'local_presses', self.local_presses + 1))
        w.sockets.servers['/tmp/q2station.sock'] = Server(lambda: self.on, datagram=self.key)
        w.ui.wifi = 3
        w.byte('g_backlight_status', 1)
        ui_loop = w.fn('ringnav_sleep', C.c_int, C.c_void_p)
        w.ui.loop.append(lambda: ui_loop(None))

    def fork(self, *_):
        self.forked.append(4242 + len(self.forked))
        self.alive.add(self.forked[-1])
        return self.forked[-1]

    def key(self, data):
        if data == b'q':
            self.alive &= {self.game}

    @property
    def on(self):
        """Whether a station's process, the first or a later one, still plays."""
        return bool(self.alive - {self.game})

    def owner(self):
        return self.w.fn('media_owner', C.c_int)()

    def headset_button(self):
        self.w.fn('headset_command', None, C.c_int)(PLAYPAUSE)

    def click(self, handler, ctx=None):
        """A row's click handler; the page on top after it."""
        self.w.fn(handler, C.c_int, C.c_void_p, C.c_void_p)(ctx, None)
        return self.w.ui.top()

    def open(self, name):
        """name's row in Streaming, and Return from its page a second later."""
        self.click('addon_open', self.w.fn('addon_slot', C.c_int, C.c_int)(streaming(self.w).index(name)))
        self.w.ui.run(1000)
        self.w.ui.back()

    def play(self):
        """Both apps opened, and the station Radio hands over playing."""
        self.open('Foo')
        self.open('Radio')
        self.w.card.put('/tmp/q2-radio.stations', b'#Q2STATIONS/1\nhttp://a.example/live\tAlpha\n')
        self.w.card.put('/tmp/q2-radio.play', b'1 /tmp/q2-radio.stations\n')
        self.w.ui.run(1000)
        assert self.on and self.owner() == STATION and RUNNING <= set(self.w.card.files)

    def starts(self, app):
        return self.w.shell.ran.count(f'Q2_APP_DIR=/mnt/mmc/.{app} /bin/sh /mnt/mmc/.{app}/run')


@pytest.fixture
def radio(w):
    return Radio(w)


def test_stop_streaming_services_ends_the_station_the_apps_and_the_tidal_download_together(w, low, mcl, radio):
    w.mock('networkGetConnectStatus', lambda *_: 1)
    fetching, wanted = w.fw.var('tidalfurlstart', C.c_ubyte), w.fw.var('fw_ctx_tidalsongid', C.c_char * 1024)

    def answer(url, song):
        """Stock's stream thread, with the URL it fetched for song and its reply's file."""
        fetching.value = 0
        w.fn('tidal_play', C.c_int, C.c_char_p, C.c_char_p, C.c_char_p)(url.encode(), song, b'/tmp/tidal_1')

    # Tidal Downloads saves the playing album's first song and asks for the second.
    album = TidalQueue(w, low)
    for song in ('11', '22', '33'):
        album.add(song)
    mcl.type = 0xf1
    w.fw.var('fw_ctx_tidalStreamingLevelNext', C.c_int).value = 2  # TidalQueue's quality, for the next song too
    w.net.route(cdn(1), Reply(200, b'fLaC first'))
    w.ui.press(radio.click('tidal_downloads'), 'Download Playing Songs')
    w.ui.run(1000)
    assert fetching.value and wanted.value == b'11'
    answer(cdn(1), b'11')
    w.ui.run(2000)
    assert w.card.tree(TIDAL) == {'11-2.flac': b'fLaC first'} and fetching.value and wanted.value == b'22'
    w.ui.back()
    radio.play()
    w.ui.toasts.clear()

    w.ui.press(radio.click('stream_config'), 'Stop Streaming Services')
    assert w.ui.toasts == ['Streaming stopped']
    assert not radio.on and radio.owner() == LOCAL and not RUNNING & set(w.card.files)
    answer(cdn(2), b'22')  # the URL it was still fetching: nothing is left to save it for
    w.ui.run(5000)
    assert w.ui.toasts == ['Streaming stopped', 'Downloaded 1 of 3 songs'] and not fetching.value
    assert w.card.tree(TIDAL) == {'11-2.flac': b'fLaC first'} and [u for u in w.net.asked if 'tidal' in u] == [cdn(1)]
    assert len(radio.forked) == radio.starts('foo') == radio.starts('radio') == 1  # nothing came back by itself

    radio.headset_button()
    assert radio.local_presses == 1 and len(radio.forked) == 1  # their own music, not the station
    radio.open('Radio')
    assert radio.starts('radio') == 2 and radio.starts('foo') == 1


def test_rockbox_finds_the_station_and_the_apps_ended_when_it_takes_the_q2_over(w, radio):
    at_the_end = []

    def end(_):  # the hand-over's last command kills demo, and S90play runs the app that the flag names
        at_the_end.append((radio.on, RUNNING & set(w.card.files), w.card.files['/tmp/q2pod-takeover']))

    w.shell.hook(r'kill -9 \$PPID', end)
    radio.play()
    w.ui.press(radio.click('addon_apps'), 'Rockbox')
    assert at_the_end == [(False, set(), b'rockbox')] and not w.ui.toasts


@pytest.mark.parametrize('audio', [1, 2], ids=['owns-the-sound', 'asks-for-it'])
def test_a_game_taking_the_sound_ends_the_station_and_leaves_the_local_player_the_keys(w, radio, audio):
    w.card.put('/mnt/mmc/.snake/q2app', b'name=Snake\ngame=1\naudio=%d\n' % audio, count=False)
    radio.play()
    page = radio.click('games_open')
    w.ui.press(page, 'Snake')
    station, game = radio.forked
    radio.game = game
    if audio == 2:  # it starts without the sound, over the station
        w.ui.run(1000)
        assert radio.on and radio.owner() == STATION
        w.card.put('/tmp/q2-snake.audio', b'game\n')
        w.ui.run(1000)
        assert w.card.files['/tmp/q2-snake.audio'] == b'plughw:0,0\n'  # the output it now has
    assert not radio.on and game in radio.alive
    w.ui.run(1000)
    assert w.fn('addon_game_audio', C.c_int)() and '/tmp/q2-foo' in w.card.files  # an app with no sound runs on

    radio.alive.discard(game)  # its own Quit
    w.ui.run(1000)
    assert not w.fn('addon_game_audio', C.c_int)() and radio.owner() == LOCAL and w.ui.top() == page
    radio.headset_button()
    assert radio.local_presses == 1 and radio.forked == [station, game]


def test_a_station_whose_stream_drops_stays_silent_until_the_headsets_button_starts_it_again(w, radio):
    playing = w.fn('media_playing', C.c_int)
    radio.play()
    assert playing()
    radio.alive.clear()  # q2video gave the stream up
    w.ui.run(5000)
    assert not playing() and radio.owner() == STATION and len(radio.forked) == 1
    radio.headset_button()
    w.ui.run(1000)
    assert playing() and radio.on and len(radio.forked) == 2
    radio.headset_button()  # and ends it, the new process as the first
    w.ui.run(1000)
    assert not playing() and not radio.on and len(radio.forked) == 2 and radio.local_presses == 0
