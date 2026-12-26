"""patch/btmeta.c: with Bluetooth on, /tmp/q2-bt/nowplaying holds the record q2mpris sends (patch/mpris.c, whose
test/mpris.py writes the same lines), written whole when the track, the status or the position changes."""
import ctypes as C
import random
import struct

import pytest

from conftest import O, Config, Files
from test_nav_painters import bluetooth_options, row
from test_headset import links, status_callback, stock_status  # noqa: F401
from test_navigation import hostile
from test_onlinematch import Queue, records  # noqa: F401  the play queue and its songs

FILE = '/tmp/q2-bt/nowplaying'
PLAYING, PAUSED = 2, 3  # mclGetPlayStatus
ARTIST = 'Tran' + 'é' * 97  # 'Tran' and 100 é cut at 199 bytes, then back to a whole character


def record(status, position, now, title='Moment s Notice', track=1):
    return (f'status={status}\ntitle={title}\nartist={ARTIST}\nalbum=Blue Train\ngenre=Jazz\n'
            f'duration=200000\ntrack={track}\nposition={position}\nnow={now}\n').encode()


def test_the_record_is_written_whole_on_a_change(fw, mcl, records):
    files, now = Files(fw), {'ms': 10000, 'status': PLAYING, 'sec': 5}
    fw.mock('time_now_ms', lambda *_: now['ms'])
    fw.mock('fw_clock_gettime', lambda which, t, *_: struct.pack_into('<qq', (C.c_char * 16).from_address(t), 0,
                                                                        now['ms'] // 1000, now['ms'] % 1000 * 1000000))
    fw.mock('mclGetPlayStatus', lambda *_: now['status'])
    fw.mock('player_playtime_and_length', lambda s, t, *_: C.memmove(s, struct.pack('<i', now['sec']), 4)
            and C.memmove(t, struct.pack('<i', 200), 4) and 0)
    info = fw.var('fw_ctx_g_play_id3_info', C.c_char * 2716)
    for field, text in ((O['ID3_TITLE'], 'Moment\x02s Notice'), (O['ID3_ARTIST'], 'Tran' + 'é' * 100),
                        (O['ID3_ALBUM'], 'Blue Train'), (0x604, 'Jazz')):
        C.memmove(C.addressof(info) + field, text.encode() + b'\0', len(text.encode()) + 1)
    Queue(fw, mcl, [records.song(b'/mnt/mmc/A/01 Blue Train.flac'), records.song(b'/mnt/mmc/A/02 Moment.flac')])
    bt = fw.var('g_bluetoothflag', C.c_ubyte)
    poll, seek = fw.fn('btmeta_poll', None), fw.fn('btmeta_seek', None, C.c_int)

    def look(ms=250, **change):
        now.update(change)
        now['ms'] += ms
        poll()
        return files.files.pop(FILE, None)

    assert look() is None  # Bluetooth off
    bt.value = 1
    assert look() == record('Playing', 5000, 10500)
    assert look(ms=100) is None  # four a second at most
    assert look(ms=1900, sec=7) is None  # playing on as expected
    assert look(sec=12) == record('Playing', 12000, 12750)  # a seek
    assert look(status=PAUSED) == record('Paused', 12000, 13000)
    assert look(ms=5000) is None  # paused: the position stays
    seek(60)
    assert look() == record('Paused', 60000, 18250)  # stock still reports 12 until Play
    assert look() is None
    assert look(status=PLAYING, sec=60) == record('Playing', 60000, 18750)
    info[O['ID3_TITLE']] = b'\0'
    mcl.pos = 1
    assert look(sec=0) == record('Playing', 0, 19000, title='02 Moment.flac', track=2)  # no title: the file's name
    bt.value = 0
    assert look() is None
    bt.value = 1
    assert look() == record('Playing', 0, 19500, title='02 Moment.flac', track=2)  # written again on Bluetooth's return


def test_a_place_picked_while_paused_is_the_car_s_only_until_the_song_plays_on(fw):
    """btmeta_seek: stock keeps the old second until Play, so the picked one stands in for it, and only till then."""
    receiver, at = Receiver(fw), {'status': PAUSED, 'sec': 12}
    fw.mock('mclGetPlayStatus', lambda *_: at['status'])
    fw.mock('player_playtime_and_length', lambda s, t, *_: C.memmove(s, struct.pack('<i', at['sec']), 4)
            and C.memmove(t, struct.pack('<i', 200), 4) and 0)

    def told(ms=250, **change):
        at.update(change)
        sent = receiver.poll(ms)
        return sent and [line for line in sent.decode().split('\n') if line.startswith(('status=', 'position='))]
    assert told() == ['status=Paused', 'position=12000']
    fw.fn('btmeta_seek', None, C.c_int)(60)
    assert told() == ['status=Paused', 'position=60000']
    assert told(status=PLAYING, sec=60) == ['status=Playing', 'position=60000']
    assert [told(1000, sec=60 + s) for s in range(1, 31)] == [None] * 30  # playing on, as the car counts
    assert told(sec=20) == ['status=Playing', 'position=20000']  # a jump of the player's own


CAR, HOME = '1A:2B:3C:4D:5E:6F', 'AA:BB:CC:DD:EE:FF'


class Receiver:
    """Read the shared record published by the UI for both AVRCP paths."""
    def __init__(self, fw, **config):
        self.fw, self.now = fw, 10000
        self.config, self.files = Config(fw, **config), Files(fw)
        fw.mock('time_now_ms', lambda *_: self.now)
        fw.mock('mclGetPlayStatus', lambda *_: PLAYING)
        fw.mock('player_playtime_and_length', lambda s, t, *_: C.memmove(t, struct.pack('<i', 200), 4) and 0)
        info = fw.var('fw_ctx_g_play_id3_info', C.c_char * 2716)
        for field, text in ((O['ID3_TITLE'], b'Moment s Notice'), (O['ID3_ARTIST'], b'John Coltrane'),
                            (O['ID3_ALBUM'], b'Blue Train'), (0x604, b'Jazz')):
            C.memmove(C.addressof(info) + field, text + b'\0', len(text) + 1)
        fw.var('g_bluetoothflag', C.c_ubyte).value = 1

    def track_starts(self):
        self.fw.fn('btmeta_refresh', None)()
        assert FILE not in self.files.files

    def poll(self, ms=250):
        self.now += ms
        self.fw.fn('btmeta_poll', None)()
        return self.files.files.pop(FILE, None)


@pytest.mark.parametrize('tag, sent', [
    ('タ\u3099ンス'.encode(), 'ダンス'),  # a mark apart from its kana, as macOS writes it: joined (tags.c)
    (b'\xe3\x82\xc0\xe3\x83\xb3\xe3\x82\xb9', 'ンス'),  # the same name as stock joined it
    (b'caf\xe9 noir', 'caf noir'), (b'caf\xc3', 'caf'), (b'\xe3\x82', ''), (b'\xed\xa0\x80\xf5x\x02', 'x '),
    ('夜に駆ける 🎵 é'.encode(), '夜に駆ける 🎵 é'), ('é'.encode() * 99 + 'é'.encode(), 'é' * 99),
    (b'a' + '🎵'.encode() * 50, 'a' + '🎵' * 49)])
@pytest.mark.parametrize('field', ['ID3_TITLE', 'ID3_ARTIST', 'ID3_ALBUM'])
def test_a_tag_that_is_not_utf_8_costs_its_own_bytes_not_the_record(fw, field, tag, sent):
    """q2mpris takes a record whole or not at all (mpris.c, dbus_validate_utf8)."""
    receiver = Receiver(fw)
    info = C.addressof(fw.var('fw_ctx_g_play_id3_info', C.c_char * 2716)) + O[field]
    C.memmove(info, tag + b'\0', len(tag) + 1)
    fw.fn('ringnav_kana', None, C.c_void_p)(info)  # stock's tag read ends with it
    lines = dict(line.split('=', 1) for line in receiver.poll().decode().splitlines())
    want = {'ID3_TITLE': 'Moment s Notice', 'ID3_ARTIST': 'John Coltrane', 'ID3_ALBUM': 'Blue Train', field: sent}
    assert [lines[k] for k in ('title', 'artist', 'album')] == list(want.values())


def test_any_bytes_in_a_tag_leave_a_record_q2mpris_takes(fw):
    receiver, rng = Receiver(fw), random.Random(0xb7)
    info = C.addressof(fw.var('fw_ctx_g_play_id3_info', C.c_char * 2716)) + O['ID3_ARTIST']
    for raw in hostile(rng, ['タ\u3099'.encode(), 'é🎵'.encode() * 40, b'\xed\xa0\x80', b'\xf4\x90\x80\x80'], 2000, limit=250):
        raw = raw.split(b'\0')[0]
        C.memmove(info, raw + b'\0', len(raw) + 1)
        receiver.track_starts()
        record = receiver.poll()
        if record:  # none for the text sent last
            assert record.decode().count('\n') == 9


def named(record):
    return any(word in record for word in (b'Moment', b'Coltrane', b'Blue Train', b'Jazz', b'200000'))


def test_hide_track_info_on_switch_seek_and_skip(fw, mcl, records, stock_status):
    r = Receiver(fw, BTH1A2B3C4D5E6F=1)
    Queue(fw, mcl, [records.song(b'/mnt/mmc/First.flac'), records.song(b'/mnt/mmc/Private.flac')])
    links(fw, (3, HOME))
    assert named(r.poll())
    links(fw, (3, CAR))
    notify = status_callback(fw)
    notify(3, CAR.encode(), None, None)
    hidden = b'status=Playing\ntitle=Q2 Pod\nartist=\nalbum=\ngenre=\nduration=0\ntrack=0\n'
    assert r.poll(ms=1).startswith(hidden)
    fw.fn('btmeta_seek', None, C.c_int)(42)
    assert r.poll().startswith(hidden + b'position=42000\n')
    mcl.pos = 1
    info = fw.var('fw_ctx_g_play_id3_info', C.c_char * 2716)
    C.memmove(C.addressof(info) + O['ID3_TITLE'], b'Private\0', 8)
    r.track_starts()
    r.track_starts()  # coalesced, no write until the next UI pass
    assert r.poll(ms=1).startswith(hidden + b'position=0\n')
    links(fw, (3, HOME))
    notify(3, HOME.encode(), None, None)
    assert b'title=Private\n' in r.poll(ms=1)


def test_a_record_begun_for_the_last_headphones_is_not_written_for_the_ones_that_hide(fw):
    """Bluetooth's own thread asks for a refresh as the link changes, whatever the UI's pass is doing."""
    r = Receiver(fw, BTH1A2B3C4D5E6F=1)
    links(fw, (3, HOME))

    def changes(sec, total, *_):
        C.c_int.from_address(total).value = 200
        links(fw, (3, CAR))
        fw.fn('btmeta_refresh', None)()
        return 0
    fw.mock('player_playtime_and_length', changes)
    assert r.poll() is None
    fw.mock('player_playtime_and_length', lambda sec, total, *_: C.memmove(total, struct.pack('<i', 200), 4) and 0)
    record = r.poll(ms=1)  # the next pass, at once
    assert record.startswith(b'status=Playing\ntitle=Q2 Pod\nartist=\n') and not named(record)


def bluetooth_page(fw):
    from test_nav_painters import MINIMAL, settings_page
    ui, win, view, settings, build = settings_page(fw, MINIMAL, 'bluetooth_page', 'scroll_view_bluetooth', 7)
    fw.mock('stock_btrows_trampoline', build)
    fw.var('bt_linkstatus', C.c_ubyte).value = 1
    return ui, win, view


@pytest.mark.parametrize('hidden', [True, False])
@pytest.mark.parametrize('fail_rename', [False, True])
def test_a_quick_skip_between_two_clicks_uses_the_final_setting(fw, hidden, fail_rename):
    from test_nav_painters import click
    ui, win, view = bluetooth_page(fw)
    r = Receiver(fw, BTH1A2B3C4D5E6F=int(hidden))
    links(fw, (3, CAR))
    r.poll()
    fw.mock('write_int_config', lambda v, section, key, *_: r.config.values.update({C.string_at(key): str(v).encode()}) or 0)
    view = bluetooth_options(fw, ui, win, view)
    item = row(ui, view, 'Hide Track Info')
    # Two seconds into the first song, inside the usual three-second tolerance.
    assert r.poll(ms=2000) is None
    click(ui, item)
    info = fw.var('fw_ctx_g_play_id3_info', C.c_char * 2716)
    C.memmove(C.addressof(info) + O['ID3_TITLE'], b'Second\0', 7)
    r.track_starts()
    click(ui, item)
    r.files.fail_rename = fail_rename
    update = r.poll(ms=1)
    if fail_rename:
        assert update is None
        r.files.fail_rename = False
        assert r.poll(ms=1) is None  # no extra poll on failure
        update = r.poll()
    assert (b'title=Q2 Pod\n' if hidden else b'title=Second\n') in update
    assert b'position=0\n' in update
    assert r.poll() is None


def test_the_row_turns_it_on_and_off_for_the_device_connected(fw):
    from test_nav_painters import click, label_of, switch
    ui, win, view = bluetooth_page(fw)
    r = Receiver(fw)
    write = lambda v, section, key, *_: r.config.values.update({C.string_at(key): str(v).encode()}) or 0  # noqa: E731
    fw.mock('write_int_config', write)
    links(fw, (3, CAR))
    r.poll()
    view = bluetooth_options(fw, ui, win, view)
    item = row(ui, view, 'Hide Track Info')
    assert ui.text(label_of(item)) == 'Hide Track Info' and switch(item) == 'switch_off'
    assert row(ui, view, 'Headset Button Test')
    click(ui, item)
    assert switch(item) == 'switch_on' and r.config.values[b'BTH1A2B3C4D5E6F'] == b'1'
    assert not named(r.poll(ms=1))
    click(ui, item)
    assert switch(item) == 'switch_off' and r.config.values[b'BTH1A2B3C4D5E6F'] == b'0'
    assert named(r.poll(ms=1))
    fw.mock('write_int_config', lambda *_: -1)  # the switch never says more than was saved
    click(ui, item)
    assert switch(item) == 'switch_off' and r.poll() is None
    fw.mock('write_int_config', write)
    links(fw, (3, HOME))  # a different receiver before the next poll
    click(ui, item)
    assert b'BTHAABBCCDDEEFF' not in r.config.values
    refresh = fw.fn('bt_options_poll', None)
    refresh()
    item = row(ui, view, 'Hide Track Info')
    click(ui, item)
    assert switch(item) == 'switch_on' and r.config.values[b'BTHAABBCCDDEEFF'] == b'1'
    assert r.config.values[b'BTH1A2B3C4D5E6F'] == b'0'
    links(fw)  # gone with the page still open
    click(ui, item)
    assert switch(item) == 'switch_on'
    refresh()
    assert not any(ui.text(w) == 'Hide Track Info' for w in view.walk())


@pytest.mark.parametrize('saved', [0, 1])
def test_the_row_opens_as_saved_and_says_when_a_change_can_t_be(fw, saved):
    from test_nav_painters import click, switch
    ui, win, view = bluetooth_page(fw)
    r, said = Receiver(fw, BTH1A2B3C4D5E6F=saved), []
    links(fw, (3, CAR))
    r.poll()
    fw.mock('navigator_to_with_context', lambda page, info, *_: said.append(C.string_at(info + 8)) or 0)
    fw.mock('write_int_config', lambda *_: -1)
    item = row(ui, bluetooth_options(fw, ui, win, view), 'Hide Track Info')
    assert switch(item) == ('switch_on' if saved else 'switch_off') and not said
    click(ui, item)
    assert switch(item) == ('switch_on' if saved else 'switch_off') and said == [b'Could not save setting']


def test_no_row_without_a_connected_device_s_address(fw):
    ui, win, view = bluetooth_page(fw)
    Receiver(fw)
    links(fw, (5, CAR))
    view = bluetooth_options(fw, ui, win, view)
    assert not any(ui.text(w) == 'Hide Track Info' for w in view.walk())


@pytest.fixture
def car(fw, mcl, records):  # noqa: F811
    """A connected car and a queue of two songs: look() is what the next poll wrote for it, as (status, track, position
    in seconds, duration in seconds), None for nothing new; at() is what the player reports from then on."""
    files, now = Files(fw), {'ms': 10000, 'status': PLAYING, 'sec': 0}
    fw.mock('time_now_ms', lambda *_: now['ms'])
    fw.mock('mclGetPlayStatus', lambda *_: now['status'])
    fw.mock('player_playtime_and_length', lambda s, t, *_: C.memmove(s, struct.pack('<i', now['sec']), 4)
            and C.memmove(t, struct.pack('<i', 200), 4) and 0)
    Queue(fw, mcl, [records.song(b'/mnt/mmc/A/01 Blue Train.flac'), records.song(b'/mnt/mmc/A/02 Moment.flac')])
    fw.var('g_bluetoothflag', C.c_ubyte).value = 1
    poll = fw.fn('btmeta_poll', None)

    def look(ms=1000, **change):
        now.update(change)
        now['ms'] += ms
        poll()
        text = files.files.pop(FILE, None)
        if text is None:
            return None
        said = dict(line.split('=', 1) for line in text.decode().splitlines())
        return said['status'], int(said['track']), int(said['position']) // 1000, int(said['duration']) // 1000
    return look


def test_a_jump_back_within_a_song_reaches_the_car_as_one_ahead_does(car):
    """One stock makes by itself, as a phone's over DLNA: the Q2's own seeks tell btmeta (btmeta_seek)."""
    assert car(sec=100) == ('Playing', 1, 100, 200)
    assert car(sec=98) is None  # a second or three either way is the player's own drift
    assert car(sec=60) == ('Playing', 1, 60, 200)
    assert car(sec=61) is None and car(sec=90) == ('Playing', 1, 90, 200)


def test_a_song_chosen_while_paused_after_a_seek_shows_its_own_start(car, fw, mcl):
    assert car(sec=12) == ('Playing', 1, 12, 200) and car(status=PAUSED) == ('Paused', 1, 12, 200)
    fw.fn('btmeta_seek', None, C.c_int)(60)
    assert car() == ('Paused', 1, 60, 200)  # stock says 12 until Play
    mcl.pos = 1
    assert car(sec=0) == ('Paused', 2, 0, 200) and car() is None
    assert car(status=PLAYING, sec=1) == ('Playing', 2, 1, 200)


def test_a_stop_shows_as_stopped_at_no_time_whatever_the_player_still_reports(car, fw):
    assert car(sec=12) == ('Playing', 1, 12, 200)
    assert car(status=1) == ('Stopped', 1, 0, 0) and car() is None
    fw.fn('btmeta_seek', None, C.c_int)(60)  # Now Playing's slider, with nothing playing
    assert car() is None
