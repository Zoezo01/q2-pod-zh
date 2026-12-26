"""End to end, one Q2 on the headphone jack and two Bluetooth headphones (docs/manual/guide.html, A different EQ for
each output, Mono Audio, Bluetooth): stock moves the output, the user sets the EQ and the volume, and the UI loop's
own passes (ringnav_sleep) give each output its own back. The Q2 is test_e2e_library's; its player hears the EQ that
hciplayer would read when it is told of a change."""
import ctypes as C

from test_e2e_library import SONG, music_card, q2, restart  # noqa: F401 (fixtures)
from test_navigation import A_MAC, B_MAC, bt_device
from test_peq_page import ACTIVE, EQ_3, EqState, state

JACK, BLUETOOTH = 0, 1  # mclGetOutputWay
DISPLAY, MONO = '/tmp/q2-bt/nowplaying', '/tmp/q2mono'  # the song for a car's display (q2mpris); hciplayer's Mono Audio


class Outputs:
    """The outputs of q, with the 3.5 mm jack in, and what is heard on the one that plays."""
    def __init__(self, q):
        self.q, self.fw, self.way, self.eq = q, q.fw, JACK, None
        fw = self.fw
        q.disk.files['/mnt/data/config.ini'] = b''  # there, its values in q.config: with none, a volume isn't saved
        for name, value in dict(g_maxvolume=100, g_volume=int(q.config['VOLUME']), g_po_status=1).items():
            fw.var(name, C.c_ubyte).value = value
        fw.mock('mclGetOutputWay', lambda *_: self.way)
        fw.mock('stock_output_trampoline', lambda way, *_: setattr(self, 'way', way))
        fw.mock('stock_eq_trampoline', lambda *_: setattr(self, 'eq', self.saved()))
        save = fw.fn('ringnav_write_config', C.c_int, C.c_int, C.c_void_p, C.c_void_p)
        fw.mock('write_int_config', lambda v, section, key, *_: save(C.c_int(v).value, section, key))
        fw.mock('stock_write_config_trampoline', lambda v, section, key, *_:
                q.config.__setitem__(C.string_at(key).decode(), str(C.c_int(v).value)))

    def saved(self):
        """The low band's gain of the EQ hciplayer reads; None with the EQ off, as before one is set."""
        s = EqState.from_buffer_copy(self.q.disk.files.get(ACTIVE, bytes(8 + C.sizeof(EqState)))[8:])
        return s.eq3.bands[0].gain if s.mode == EQ_3 else None

    def set(self, gain, volume):
        """The EQ page's Low, and the volume."""
        assert self.fw.fn('peq_ui__eq_commit', C.c_int, C.c_void_p)(C.byref(state(self.fw, EQ_3, gains=(gain, 0, 0))))
        self.fw.var('g_volume', C.c_ubyte).value = volume
        self.fw.fn('write_int_config', C.c_long, C.c_long, C.c_char_p, C.c_char_p)(volume, b'PLAYSET', b'VOLUME')
        self.q.play_for(1)

    def headphones(self, mac):
        """These headphones connect, and stock moves the output to them; or, with none, back to the jack."""
        bt_device(self.fw, mac)
        self.fw.var('g_bluetoothflag', C.c_ubyte).value = bool(mac)
        if self.way != (BLUETOOTH if mac else JACK):
            self.fw.fn('ringnav_output', C.c_int, C.c_int)(BLUETOOTH if mac else JACK)
        self.q.play_for(2)

    def heard(self):
        return self.eq, self.fw.var('g_volume', C.c_ubyte).value

    def shown(self):
        """The status and the title a car's display is sent."""
        record = dict(line.split('=', 1) for line in self.q.disk.files[DISPLAY].decode().splitlines())
        return record['status'], record['title']


def play(q):
    q.update()
    q.albums()
    q.open_album('First', 'Alpha')
    q.pick('Dawn')


def test_the_jack_and_two_headphones_each_get_their_own_eq_and_volume_back(q2, restart):  # noqa: F811
    files, tags = music_card()
    q = q2(files, tags, config={'EQOUTPUT': '1', 'VOLUME': '40'})
    on = Outputs(q)
    play(q)
    on.set(3, 45)

    # New headphones start with the EQ that plays and no louder than the jack, then keep what is set on them
    on.headphones(A_MAC)
    assert on.heard() == (3, 45)
    on.set(-4, 25)
    on.headphones(B_MAC)  # another pair takes over, the output Bluetooth all along
    assert on.heard() == (-4, 45)
    on.set(6, 60)

    on.headphones(A_MAC)
    assert on.heard() == (-4, 25)
    on.headphones('')
    assert on.heard() == (3, 45)

    # Off and on again on the jack, then the second pair
    q.play_for(5)
    on = Outputs(restart(q))
    on.headphones(B_MAC)
    assert on.heard() == (6, 60)
    on.headphones('')
    assert on.heard() == (3, 45)


def test_mono_audio_saved_on_comes_on_with_the_music_and_a_car_s_display_follows_the_songs(q2):  # noqa: F811
    files, tags = music_card()
    q = q2(files, tags, config={'MONO': '1', 'VOLUME': '40'})  # Mono Audio: Both, from before this start
    on = Outputs(q)
    q.play_for(1)
    play(q)
    on.headphones(A_MAC)
    assert q.disk.shared[MONO].value == 1 and on.fw.calls('stock_eq_trampoline')  # hciplayer's filter is in, to mix it
    assert on.shown() == ('Playing', '01 Dawn.flac')
    q.play_for(SONG)
    assert on.shown() == ('Playing', '02 Noon.flac')
    q.call('player_play_pause')
    q.play_for(1)
    assert on.shown() == ('Paused', '02 Noon.flac')
