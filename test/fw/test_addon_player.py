"""patch/addon_player.c: a card app with q2app's player=1 ("player" in /tmp/q2-addon.caps) reads what the Q2 plays in
/tmp/q2-player and its queue in /tmp/q2-player.queue, kept while such an app runs and gone otherwise, and controls
the player through /tmp/q2-<id>.player, answered in its .done."""
import ctypes as C

import pytest

import faults
import host
from conftest import O, Files, Game, Rows, favdir_card, fnv1a, in_fork, st, stock_stub  # noqa: F401  st: navigation.c's state by field
from test_addon import ap, card, scan
from test_crossfade import PRESS, Shared, clock  # the press file hciplayer maps
from test_headset import source  # a source app the owner
from test_nav_library_pages import EVT_CLICK, FAV_CLICK, Heart, Ui
from test_onlinematch import records  # noqa: F401  the queue's songs

STATE, QUEUE, REQ, DONE, LIST = '/tmp/q2-player', '/tmp/q2-player.queue', '/tmp/q2-foo.player', '/tmp/q2-foo.player.done', '/tmp/q2-foo.list'
STOPPED, PLAYING, PAUSED = 1, 2, 3  # mclGetPlayStatus
A, B, C3, D = b'/mnt/mmc/A/01 One.flac', b'/mnt/mmc/A/02 Two.flac', b'/mnt/mmc/B/03 Three.flac', b'/mnt/mmc/B/04 Four.flac'


class Player:
    """The player as stock keeps it (its queue in a libcstl deque of rows, its shuffle pool, MCL_POS, its status,
    times and output), /tmp as Files, the card's folders as stock lists them (toolsLoadDirectory), and the two
    entry points addon_poll calls."""
    def __init__(self, fw, mcl, records, paths=(A, B, C3), pos=0, kind=0xf001):
        self.fw, self.mcl, self.records = fw, mcl, records
        self.songs = {p: records.song(p, album=b'Album', title=b'Title %d' % k, artist=b'Artist', album_artist=b'AA',
                                      track=k + 1, disc=1, genre=b'Rock') for k, p in enumerate((A, B, C3, D))}
        self.tmp = Files(fw)
        self.now = {'ms': 1000, 'status': PLAYING, 'sec': 12, 'len': 200, 'fav': 0, 'way': 0, 'forbid': 0}
        self.deques, self.cells, self.started = Rows(fw), [], []
        self.queue, self.pool = self.deques.rows([self.songs[p] for p in paths]), self.deques.new()
        fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = self.queue
        C.c_uint.from_address(O['MCL_POOL']).value = self.pool
        for k in range(len(paths)):
            self.push(self.pool, k)
        mcl.pos, mcl.type, mcl.lastpos = pos, kind, -1
        fw.var('g_volume', C.c_ubyte).value, fw.var('g_maxvolume', C.c_ubyte).value = 40, 100
        fw.mock('fw__deque_push_back', self.push)
        fw.mock('fw_deque_pop_back', self.pop)
        fw.mock('time_now_ms', lambda *_: self.now['ms'])
        fw.mock('mclGetPlayStatus', lambda *_: self.now['status'])
        fw.mock('mclGetOutputWay', lambda *_: self.now['way'])
        fw.mock('checkFavExist', lambda *_: self.now['fav'])
        fw.mock('check_forbid_play_no_headset', lambda *_: self.now['forbid'])
        fw.mock('player_playtime_and_length', self.times)
        fw.mock('tk_str_start_with', lambda s, p, *_: C.string_at(s).startswith(C.string_at(p)))
        fw.mock('tk_strcmp', lambda a, b, *_: 0 if a and b and C.string_at(a) == C.string_at(b) else 1)
        fw.mock('toolsLoadDirectory', self.listing)
        fw.mock('fw___xstat', lambda v, path, info, *_: 0 if C.string_at(path) in self.songs else -1)
        fw.mock('player_start', self.start)

    def push(self, q, value, *_):
        if q & 0xffffffff == self.pool:  # a deque of ints: deque_at gives an element's address
            self.cells.append(C.c_int(value))
            value = C.addressof(self.cells[-1])
            self.deques[q].append(value)
        else:
            self.deques.push(q, value)

    def pop(self, q, *_):
        v = self.deques[q].pop()
        if (q & 0xffffffff) in self.deques.held:
            del self.deques.copies[v]

    def times(self, sec, length, *_):
        C.c_int.from_address(sec).value, C.c_int.from_address(length).value = self.now['sec'], self.now['len']

    def listing(self, path, *_):
        folder = C.string_at(path) + b'/'
        into = self.fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value
        for p, r in self.songs.items():
            if p.startswith(folder) and b'/' not in p[len(folder):]:
                self.deques.push(into, r)
        return len(self.deques[into])

    def start(self, q, at, cls, mode, *_):
        self.started.append((self.paths(q), at, cls, mode))

    def paths(self, q=None):
        return [C.string_at(C.c_uint64.from_address(r + O['REC_PATH']).value) for r in self.deques[q or self.queue]]

    def poll(self, on=1, ms=100):
        self.now['ms'] += ms
        self.fw.fn('addon_player_poll', None, C.c_int)(on)
        return self.tmp.files.get(STATE)

    def state(self):
        self.poll()
        return dict(line.split('=', 1) for line in self.tmp.files[STATE].decode().splitlines())

    def ask(self, raw, ms=30):
        self.tmp.files[REQ] = raw
        self.now['ms'] += ms
        self.fw.fn('addon_player_ask', None, C.c_int, C.c_char_p)(0, b'foo')
        return self.tmp.files.get(DONE)

    def hash(self):
        return '%x' % self.fw.fn('queue_hash', C.c_uint, C.c_void_p)(self.queue)


def accent(fw):
    return '%06x' % (fw.fn('accent_tone', C.c_uint, C.c_int)(0) & 0xffffff)


@pytest.fixture
def player(fw, mcl, records):
    return Player(fw, mcl, records)


def test_the_state_says_what_plays(player):
    assert player.poll() == ('status=playing\nowner=player\nkind=f001\npath=/mnt/mmc/A/01 One.flac\ntitle=Title 0\n'
                             'artist=Artist\nalbum=Album\nalbumartist=AA\ngenre=Rock\ntrack=1\ndisc=1\ncuestart=0\ncueend=0\n'
                             'sec=12\nlen=200\nvolume=40\nmaxvolume=100\noutput=jack\nshuffle=0\nrepeat=2\ngroup=0\nheart=0\n'
                             f'pos=0\ncount=3\nqueue={player.hash()}\naccent={accent(player.fw)}\nscreen=off\nupnext=\nplayed=\n').encode()
    assert player.fw.fn('playback_set', C.c_int, C.c_int, C.c_int)(2, 1) == 1  # Group by: Folder
    s = player.state()
    assert (s['group'], s['shuffle']) == ('1', '0')


def test_the_accent_is_the_theme_s_and_a_change_rewrites(fw, player, st):
    player.poll()
    was = player.state()['accent']
    player.tmp.files[STATE] = b'kept'
    st('minimal_accent').value = st('accent').value = 2  # Tidal's, from Minimal's Graphite
    assert accent(fw) != was
    assert b'accent=%s\n' % accent(fw).encode() in player.poll()


@pytest.mark.parametrize('status, word', [(PLAYING, 'playing'), (PAUSED, 'paused'), (STOPPED, 'stopped')])
def test_the_status_is_the_player_s(player, status, word):
    player.now['status'] = status
    assert player.state()['status'] == word


def test_a_value_s_tabs_and_line_ends_are_spaces_and_a_cue_range_is_in_ms(fw, mcl, records):
    p = Player(fw, mcl, records)
    track = records.song(b'/mnt/mmc/A/x.cue.flac', title=b'a\tb\r\nc', cue=(30, 95), genre=b'')
    p.deques[p.queue][0] = track
    s = p.state()
    assert (s['title'], s['cuestart'], s['cueend']) == ('a b  c', '30000', '95000')


def test_a_tag_is_cut_at_1023_bytes_in_both_files_and_what_follows_it_is_whole(fw, mcl, records):
    """FIELD_MAX: the state's five tags and a queue line's four at their longest leave the rest of the text and the
    line's numbers as they are."""
    p = Player(fw, mcl, records)
    long = b'x' * 1500
    p.deques[p.queue][0] = records.song(A, album=long, title=long, artist=long, album_artist=long, track=7, cue=(30, 95), genre=long)
    s = p.state()
    assert [len(s[k]) for k in ('title', 'artist', 'album', 'albumartist', 'genre')] == [1023] * 5
    assert s['path'] == A.decode() and s['upnext'] == '' and s['accent'] == accent(fw)
    line = p.tmp.files[QUEUE].split(b'\n')[1].split(b'\t')
    assert line[0] == A and [len(f) for f in line[1:5]] == [1023] * 4 and line[5:] == [b'7', b'30000', b'95000']


def test_a_song_off_the_card_has_no_path_and_nothing_loaded_is_no_one_s(player):
    player.mcl.pos = 7
    s = player.state()
    assert (s['owner'], s['path'], s['title'], s['sec'], s['len'], s['count']) == ('none', '', '', '-1', '-1', '3')
    url = player.records.song(b'http://127.0.0.1:8096/s?token=t', genre=b'')
    player.deques[player.queue][0] = url
    player.mcl.pos = 0
    assert player.state()['path'] == ''  # an address can carry an app's token


@pytest.mark.parametrize('airplay', [0, 1])  # AirPlay on is the output, whatever the way
@pytest.mark.parametrize('way, word', [(0, 'jack'), (1, 'bluetooth'), (2, 'usb')])
def test_the_output(fw, player, library, way, word, airplay):
    base = C.addressof(fw.var('airplay__air', C.c_char))
    C.c_int.from_address(base + host.offsets(library.parent/'airplay.o', 'air')['on']).value = airplay
    player.now['way'] = way
    assert player.state()['output'] == ('airplay' if airplay else word)


@pytest.mark.parametrize('word, game', [('game', 1), ('source', 0)])
def test_the_owner_is_a_card_game_with_the_sound_then_a_source(fw, player, word, game):
    """Whoever holds the sound (addon_player.c state_text's order: a card game, then a source app), not the Q2's own
    player with its song loaded."""
    gm = fw.var('addon__gm', Game)
    gm.pid, gm.audio = 4321 * game, game
    source(fw)
    assert player.state()['owner'] == word


def test_a_station_is_the_radio_s(fw, player):
    """A source app's station (station.c) holds the sound under the word Internet Radio's had, so a player app that knew
    it still does; before a source app's own sound."""
    from test_station import Stn
    stn = fw.var('station__stn', Stn)
    stn.active, stn.pid = 1, 9
    source(fw)
    assert player.state()['owner'] == 'radio'


def test_leaving_a_song_for_nothing_loaded_clears_its_numbers_and_its_heart(fw, mcl, records):
    p, keys = Player(fw, mcl, records), ('track', 'disc', 'cuestart', 'cueend', 'heart')
    p.deques[p.queue][0] = records.song(b'/mnt/mmc/A/x.cue.flac', title=b'T', cue=(30, 95), track=3, disc=2, genre=b'')
    p.now['fav'] = 1
    s = p.state()
    assert [s[k] for k in keys] == ['3', '2', '30000', '95000', '1']
    p.mcl.pos = 7  # past the queue
    s = p.state()
    assert [s[k] for k in keys] == ['0'] * 5


@pytest.mark.parametrize('kind, disc', [(0xf001, '2'), (1, '2'), (0xff13, '0')])
def test_a_playlist_s_number_is_no_disc(fw, mcl, records, kind, disc):
    """A playlist queue's rows hold the playlist's number where a library row has its disc."""
    p = Player(fw, mcl, records)
    p.deques[p.queue][0] = records.song(b'/mnt/mmc/A/x.flac', title=b'T', track=3, disc=2, genre=b'')
    p.mcl.type = kind
    s = p.state()
    assert s['disc'] == disc and s['track'] == '3'


def test_a_stream_s_song_has_no_heart_whatever_my_favourites_says(player):
    player.now['fav'], player.mcl.type = 1, 0xf1
    assert player.state()['heart'] == '0'


def test_a_song_with_no_title_goes_by_its_file_s_name_in_both_files(fw, mcl, records):
    p = Player(fw, mcl, records)
    p.deques[p.queue][0] = records.song(b'/mnt/mmc/A/09 Nine.flac', title=b'', genre=b'')
    assert p.state()['title'] == '09 Nine.flac'
    assert p.tmp.files[QUEUE].split(b'\n')[1].split(b'\t')[:2] == [b'/mnt/mmc/A/09 Nine.flac', b'09 Nine.flac']


def test_written_only_on_a_change_and_looked_at_every_100_ms(player):
    player.poll()
    player.tmp.files[STATE] = b'kept'
    assert player.poll() == b'kept'  # nothing changed
    player.now['sec'] = 13
    assert player.poll(ms=50) == b'kept'  # 50 ms since the last look
    assert player.poll(ms=49) == b'kept'
    assert b'sec=13\n' in player.poll(ms=1)


def test_the_files_go_when_no_player_app_runs(player):
    player.tmp.files[STATE], player.tmp.files[QUEUE] = b'stale', b'stale'
    assert player.poll(on=0) is None and QUEUE not in player.tmp.files  # a crashed run's, at the first look
    assert player.poll() and QUEUE in player.tmp.files
    assert player.poll(on=0) is None and QUEUE not in player.tmp.files
    player.tmp.files[STATE] = b'not ours'
    assert player.poll(on=0) == b'not ours'  # removed once, not every pass
    assert player.poll() and player.poll(on=0, ms=10) is None  # the app ended 10 ms after a look,
    assert player.poll(ms=10).startswith(b'status=') and QUEUE in player.tmp.files  # and another started 10 ms on: both at once


def test_the_heart_is_asked_once_a_track(fw, player):
    player.now['fav'] = 1
    assert player.state()['heart'] == '1'
    player.now['sec'] = 13
    player.poll()
    assert len(fw.calls('checkFavExist')) == 1
    player.deques.push(player.queue, player.songs[D])  # the queue growing under the same song is no new track
    s = player.state()
    assert (s['count'], s['heart']) == ('4', '1') and len(fw.calls('checkFavExist')) == 1
    player.mcl.pos = 1
    assert player.state()['heart'] == '1' and len(fw.calls('checkFavExist')) == 2


@in_fork
def test_player_apps_see_both_heart_taps_without_a_track_change(fw, player, mcl):
    ui = Ui(fw)
    heart = Heart(fw, ui, lambda path, title: player.songs[path], mcl, path=A)
    player.tmp = heart.files
    log = (C.c_long * 3)()
    stock_stub(FAV_CLICK, 0, log)
    assert player.state()['heart'] == '0'
    for fav in (1, 0):
        heart.fav = fav  # stock's toggle has made it so
        ui.handler(heart.heart, EVT_CLICK)()
        assert player.state()['heart'] == str(fav)


def test_the_queue_file_holds_each_record_s_own_text(player):
    player.poll()
    assert player.tmp.files[QUEUE] == (f'{player.hash()}\n'.encode() +
                                       b'/mnt/mmc/A/01 One.flac\tTitle 0\tArtist\tAlbum\tAA\t1\t0\t0\n'
                                       b'/mnt/mmc/A/02 Two.flac\tTitle 1\tArtist\tAlbum\tAA\t2\t0\t0\n'
                                       b'/mnt/mmc/B/03 Three.flac\tTitle 2\tArtist\tAlbum\tAA\t3\t0\t0\n')


def test_a_record_off_the_card_keeps_its_empty_path_field(fw, mcl, records):
    """A path is the card's alone, empty for a stream's record: its line still starts with the tab that ends it."""
    p = Player(fw, mcl, records)
    p.deques[p.queue][0] = records.song(b'http://127.0.0.1:8096/s?token=t', album=b'Album', title=b'Stream', artist=b'Band',
                                        album_artist=b'AA', track=1, genre=b'')
    p.poll()
    assert p.tmp.files[QUEUE].split(b'\n')[1] == b'\tStream\tBand\tAlbum\tAA\t1\t0\t0'


def test_the_queue_file_gives_a_cue_track_s_range_in_ms(fw, mcl, records):
    p = Player(fw, mcl, records)
    p.deques[p.queue][1] = records.song(b'/mnt/mmc/A/x.cue.flac', title=b'T', cue=(30, 95), genre=b'')
    p.poll()
    assert p.tmp.files[QUEUE].split(b'\n')[2].endswith(b'\t30000\t95000')


def test_a_queue_line_holds_five_texts_of_1023_bytes_and_its_numbers_whole(player, records):
    """FIELD_MAX is a value's most, so a line's tail always fits: five values at it, then the numbers after them."""
    path, texts = b'/mnt/mmc/' + b'p' * 1014, [c * 1023 for c in (b't', b'a', b'b', b'c')]
    r = records.song(path, title=texts[0], artist=texts[1], album=texts[2], album_artist=texts[3], track=99, genre=b'')
    player.deques.free(player.queue)
    player.deques.push(player.queue, r)
    player.poll()
    assert player.tmp.files[QUEUE].split(b'\n')[1] == b'\t'.join([path, *texts, b'99', b'0', b'0'])


def test_a_queue_file_that_can_t_be_put_in_place_leaves_no_tmp_and_is_written_at_the_next_look(player):
    player.tmp.fail_rename = True
    player.poll()
    assert QUEUE not in player.tmp.files and QUEUE + '.tmp' not in player.tmp.files
    player.tmp.fail_rename = False
    player.poll(ms=200)  # the queue is the same one: written all the same, as none was
    assert player.tmp.files[QUEUE].count(b'\n') == 4


def test_a_state_file_that_can_t_be_put_in_place_is_written_at_the_next_look(player):
    player.poll()
    player.now['status'], player.tmp.fail_rename = PAUSED, True
    assert player.poll().startswith(b'status=playing\n')
    player.tmp.fail_rename = False
    assert player.poll().startswith(b'status=paused\n')  # nothing has changed since


@pytest.mark.parametrize('rows, lines, fails', [(3, 1 + 3, 2), (5003, 1 + 5000 + 1, 5002)],
                         ids=['3 rows: the first record', '5003 rows: the "more" line'])
def test_a_queue_file_whose_write_fails_is_not_put_in_place_and_is_written_at_the_next_look(fw, player, rows, lines, fails):
    """A failed write, a record's or the long queue's "more" line, puts no file in place, and the next look writes it."""
    if rows > 3:
        player.deques[player.queue][:] = [player.deques[player.queue][0]] * rows
    fwrite, writes = player.tmp.fwrite, []

    def failing_once(data, size, count, f, *_):
        if player.tmp.open[f][0] == QUEUE + '.tmp':
            writes.append(f)
            if len(writes) == fails:  # the write after the hash line is the first record's
                return 0
        return fwrite(data, size, count, f)
    fw.mock('fw_fwrite', failing_once)
    player.poll()
    assert QUEUE not in player.tmp.files and QUEUE + '.tmp' not in player.tmp.files
    fw.mock('fw_fwrite', fwrite)
    player.poll(ms=200)
    assert player.tmp.files[QUEUE].count(b'\n') == lines


def test_a_queue_file_that_can_t_be_opened_is_written_at_the_next_look(fw, player):
    """No queue file while it can't be opened, and the next look writes it whole."""
    fopen = player.tmp.fopen
    fw.mock('fw_fopen', lambda path, mode, *_: 0 if C.string_at(path) == (QUEUE + '.tmp').encode() else fopen(path, mode))
    player.poll()
    assert QUEUE not in player.tmp.files
    fw.mock('fw_fopen', fopen)
    player.poll(ms=200)
    assert player.tmp.files[QUEUE].count(b'\n') == 4


def test_the_queue_file_is_written_again_only_when_the_queue_changes(player):
    player.poll()
    player.tmp.files[QUEUE] = b'kept'
    player.now['sec'] = 50
    player.poll()
    assert player.tmp.files[QUEUE] == b'kept'
    player.deques[player.queue].pop()
    player.poll()
    assert player.tmp.files[QUEUE].count(b'\n') == 3 and player.state()['queue'] == player.hash()


def test_a_queue_loaded_again_with_as_many_songs_is_hashed_again(fw, player):
    """Stock refills the same deque: another load of as many songs changes neither the deque's handle nor its size, and is seen
    by the count of loads."""
    was = player.state()['queue']
    rows = player.deques[player.queue]
    rows[0], rows[1] = rows[1], rows[0]
    fw.var('playback_loads', C.c_uint).value += 1
    assert player.state()['queue'] == player.hash() != was and player.tmp.files[QUEUE].split(b'\n')[1].startswith(B + b'\t')


@pytest.mark.parametrize('rows, more', [(5003, [b'more\t5003']), (5000, [])])
def test_a_queue_past_5000_ends_with_more(player, rows, more):
    player.deques[player.queue][:] = [player.deques[player.queue][0]] * rows
    player.poll()
    lines = player.tmp.files[QUEUE].split(b'\n')
    assert len(lines) == 1 + 5000 + len(more) + 1 and lines[5001:] == more + [b''] and lines[5000].startswith(A + b'\t')


def test_upnext_is_empty_in_the_queue_s_own_order_and_lists_any_other(fw, mcl, records):
    player = Player(fw, mcl, records, paths=(A, B, C3, D))
    assert player.state()['upnext'] == ''
    assert player.ask(b'a1\nplaynext 2\n') == b'a1 ok\n'
    assert player.state()['upnext'] == '2,1,3'  # listed whole, though its last song is in its own place
    assert player.ask(b'a2\nplaynext 1\n') == b'a2 ok\n'
    assert player.state()['upnext'] == ''  # advanced play still, and the queue's own order again: 1, 2, 3
    assert player.ask(b'a3\nplaynext 3\nplaynext 1\n') == b'a3 ok\n'
    assert player.state()['upnext'] == '1,3,2'  # its first in its own place, the rest not


def test_upnext_under_the_shuffle_button_is_the_one_song_it_plays_next(fw, mcl, records, st):
    """Stock Shuffle has no order past its next draw (playback_held, View Queue's row): that one is listed, even
    where it is the queue's own next, so the songs after it don't read as the order."""
    player = Player(fw, mcl, records, paths=(A, B, C3, D))
    mcl.mode = 2
    assert player.state()['upnext'] == ''  # nothing drawn yet
    st('qm_forced', C.c_uint).value = 1 + 1  # a Play Next of the song after this one
    st('qm_forced_hash', C.c_uint).value = fw.fn('rec_hash', C.c_uint, C.c_void_p)(player.deques[player.queue][1])
    assert player.state()['upnext'] == '1'


def test_played_lists_what_played_before_the_playing_song_oldest_first(fw, mcl, records):
    """played: the songs a shuffle played before this one (playback_played, as View Queue's rows above it)."""
    player = Player(fw, mcl, records, paths=(A, B, C3, D))
    assert fw.fn('playback_set', C.c_int, C.c_int, C.c_int)(0, 1) == 1  # Shuffle Songs
    was = []
    for _ in range(2):
        was.append(mcl.pos)
        assert fw.fn('ringnav_next', C.c_int, C.c_int)(1) >= 0
    assert player.state()['played'] == ','.join(map(str, was)) and mcl.pos not in was


@pytest.mark.parametrize('mode, shuffle, repeat', [(0, '0', '2'), (1, '0', '3'), (2, '1', '5'), (3, '0', '5')])
def test_the_state_says_stock_s_play_mode(player, mode, shuffle, repeat):
    """With advanced play off, what stock's Play Mode (Playback) does: List Play, Repeat One, Shuffle, Repeat All."""
    player.mcl.mode = mode
    s = player.state()
    assert (s['shuffle'], s['repeat']) == (shuffle, repeat)
    player.mcl.type = 0xf1  # an online queue: these commands don't reach it
    s = player.state()
    assert (s['shuffle'], s['repeat']) == ('0', '2')


def test_shuffle_off_from_stock_shuffle_plays_on_in_the_queue_s_order(fw, mcl, records):
    player = Player(fw, mcl, records, paths=(A, B, C3, D))
    mcl.mode = 2
    assert player.state()['shuffle'] == '1'
    assert player.ask(b'x\nshuffle 0\n') == b'x ok\n'
    s = player.state()
    assert (s['shuffle'], s['repeat']) == ('0', '5')  # Repeat stays as the state said
    order = []
    for _ in range(4):
        fw.fn('ringnav_next', C.c_int, C.c_int)(1)
        order.append(mcl.pos)
    assert order == [1, 2, 3, 0]


@pytest.mark.parametrize('mode, cmd, want', [(2, b'repeat 2', ('1', '2')), (2, b'shuffle 1', ('1', '5')),
                                             (1, b'shuffle 1', ('1', '3')), (3, b'shuffle 1', ('1', '5')),
                                             (0, b'shuffle 1', ('1', '2')), (0, b'repeat 5', ('0', '5'))])
def test_shuffle_or_repeat_alone_keeps_the_other_as_stock_had_it(player, mode, cmd, want):
    player.mcl.mode = mode
    assert player.ask(b'x\n' + cmd + b'\n') == b'x ok\n'
    s = player.state()
    assert (s['shuffle'], s['repeat']) == want


@pytest.mark.parametrize('advanced', [False, True])
def test_turning_repeat_off_in_a_shuffle_plays_each_remaining_song_once(fw, mcl, records, advanced):
    player = Player(fw, mcl, records, pos=2)  # the last row can be the first song drawn
    mcl.mode = 2
    next_song = fw.fn('ringnav_next', C.c_int, C.c_int)
    played = [mcl.pos]
    if advanced:
        assert player.ask(b'a\nshuffle 1\n') == b'a ok\n'
        assert next_song(1) >= 0
        played.append(mcl.pos)
    assert player.ask(b'x\nrepeat 2\n') == b'x ok\n'
    while len(played) < 3:
        assert next_song(1) >= 0
        played.append(mcl.pos)
    assert sorted(played) == [0, 1, 2]
    assert next_song(1) == -1


def test_play_next_under_stock_shuffle_turns_advanced_play_on(fw, player):
    """playnext turns stock Shuffle into Shuffle Songs (shuffle 1, repeat 5), the row first in Up Next."""
    player.mcl.mode = 2  # stock Shuffle
    assert player.ask(b'x\nplaynext 2\n') == b'x ok\n'
    s = player.state()
    assert (s['shuffle'], s['repeat']) == ('1', '5') and s['upnext'].split(',')[0] == '2'  # after it, the shuffle's draw


def test_play_next_with_advanced_play_off_keeps_its_group_by_as_next_group_does(fw, player):
    """Advanced play off with its Group by kept (a stock mode choice keeps it): playnext turns it on as Next Group's
    playback_set(2, playback_option(2)) does, so Group by stays and no shuffle comes with it."""
    assert fw.fn('playback_set', C.c_int, C.c_int, C.c_int)(2, 1) == 1
    fw.fn('playback_clear', None)()  # a stock mode choice: advanced play off, Group by kept
    assert player.state()['group'] == '1'
    assert player.ask(b'x\nplaynext 2\n') == b'x ok\n'
    s = player.state()
    assert (s['group'], s['shuffle'], s['upnext']) == ('1', '0', '2,1')


def test_play_next_of_the_first_row_from_the_queue_s_last_song(fw, mcl, records):
    """playback_move answers the row it moved, 0 for the first, once advanced play is on: a move, not a failure. From
    the last song that row is next, which Up Next lists, the queue's own order having ended."""
    p = Player(fw, mcl, records, pos=2)
    assert p.ask(b'x\nplaynext 0\n') == b'x ok\n' and p.state()['upnext'] == '0'


def test_play_next_with_the_position_past_the_queue_s_end_is_refused(fw, player):
    """A position past the queue's end: the move can't be made even with advanced play turned on, so the reply is the
    catch-all."""
    player.mcl.pos = 9
    assert player.ask(b'x\nplaynext 1\n') == b'x error 1: Not a local queue\n' and player.state()['upnext'] == ''


def test_up_next_shows_the_first_50(fw, player):
    """upnext is playback_upcoming's first UPNEXT (50)."""
    rows = player.deques[player.queue]
    rows[:] = [rows[0]] * 52
    assert player.ask(b'x\nplaynext 51\n') == b'x ok\n'
    assert player.state()['upnext'] == ','.join(map(str, [51, *range(1, 50)]))


def test_a_request_is_answered_and_the_state_follows_at_once(fw, player):
    player.poll()
    player.now['status'] = PAUSED
    assert player.ask(b'a1\nplay\n') == b'a1 ok\n' and len(fw.calls('player_play_pause')) == 1
    assert player.poll(ms=0).startswith(b'status=paused\n')  # the stub doesn't play: written at once all the same
    assert player.ask(b'a2\nplay\n', ms=29) == b'a1 ok\n'  # within 30 ms of the last look
    assert player.ask(b'a2\nplay\n', ms=1) == b'a2 ok\n' and len(fw.calls('player_play_pause')) == 2


def test_an_unchanged_queue_is_not_walked_again_at_each_look(fw, player):
    """Hashed again only when the deque, its size or playback_loads changes (docs), so the 100 ms look doesn't walk
    the queue again: far fewer record reads than its rows."""
    player.deques[player.queue][:] = [player.deques[player.queue][0]] * 400
    player.poll()
    n = len(fw.calls('fw_deque_at'))
    assert n >= 400
    player.now['sec'] = 50  # the state changes, the queue doesn't
    player.poll(ms=200)
    assert len(fw.calls('fw_deque_at')) - n < 40


@pytest.mark.parametrize('cmd, status, presses', [
    (b'play', PAUSED, 1), (b'play', PLAYING, 0), (b'pause', PLAYING, 1), (b'pause', PAUSED, 0),
    (b'toggle', PLAYING, 1), (b'toggle', STOPPED, 1),
])
def test_play_pause_and_toggle(fw, player, cmd, status, presses):
    player.now['status'] = status
    assert player.ask(b'x\n' + cmd) == b'x ok\n'
    assert len(fw.calls('player_play_pause')) == presses


def test_a_start_asks_for_an_output_first(fw, player):
    player.now['status'], player.now['forbid'] = PAUSED, 1
    assert player.ask(b'x\nplay\n') == b'x error 1: No output connected\n' and not fw.calls('player_play_pause')
    assert player.ask(b'y\nnext\n') == b'y error 1: No output connected\n' and not fw.calls('player_next_music')
    assert player.ask(b'z\npause\njump 2\n') == b'z error 2: No output connected\n' and not fw.calls('player_start_queue')
    player.now['status'] = PLAYING
    assert player.ask(b'p\npause\n') == b'p ok\n' and len(fw.calls('player_play_pause')) == 1  # a pause needs no output


def test_a_refused_start_lets_stock_show_its_message(fw, player):
    """docs: a start asks check_forbid_play_no_headset(0) first, No output connected with stock's message shown (0: it
    shows it), whichever command starts: play, next, jump or load."""
    asked = []
    fw.mock('check_forbid_play_no_headset', lambda quiet, *_: asked.append(quiet) or 1)
    player.now['status'], player.tmp.files[LIST] = PAUSED, D + b'\n'
    for seq, cmd in ((b'a', b'play'), (b'b', b'next'), (b'c', b'jump 2'), (b'd', b'load 0')):
        assert player.ask(seq + b'\n' + cmd + b'\n') == seq + b' error 1: No output connected\n'
        assert asked == [0], cmd
        asked.clear()


def test_nothing_to_play(fw, player):
    player.mcl.pos, player.now['status'] = 9, STOPPED
    assert player.ask(b'x\nplay\n') == b'x error 1: Nothing is playing\n'
    assert player.ask(b'y\nseek 1000\n') == b'y error 1: Nothing is playing\n'
    assert player.ask(b'z\nheart 1\n') == b'z error 1: Nothing is playing\n'


def test_play_while_playing_is_done_whatever_require_output_says(fw, player):
    """docs: play, pause and toggle do nothing when the player already is so."""
    player.now['status'], player.now['forbid'] = PLAYING, 1
    assert player.ask(b'x\nplay\n') == b'x ok\n' and not fw.calls('player_play_pause')


def test_a_pause_is_never_refused_while_the_player_plays(fw, player):
    """MCL_POS past the queue while stock still plays: no record, but the pause goes through."""
    player.mcl.pos, player.now['status'], player.now['forbid'] = 9, PLAYING, 1
    assert player.ask(b'x\npause\n') == b'x ok\n' and len(fw.calls('player_play_pause')) == 1


@pytest.mark.parametrize('cmd', [b'play', b'next'])
def test_require_output_holds_back_only_the_q2_s_own_player(fw, player, cmd):
    """A source app owns the sound: its start and its skip are its own, whatever Require Output says of the Q2's."""
    player.now['status'], player.now['forbid'] = PAUSED, 1
    source(fw, playing=0)  # paused, so play reaches the Require Output gate
    assert player.ask(b'x\n' + cmd + b'\n') == b'x ok\n'
    assert not fw.calls('player_play_pause') and not fw.calls('player_next_music')


@pytest.mark.parametrize('cmd, stock', [(b'play', 'player_play_pause'), (b'next', 'player_next_music')])
def test_require_output_is_not_asked_while_a_card_game_has_the_sound(fw, player, cmd, stock):
    """Only a start of the Q2's own player with no game holding the sound asks check_forbid_play_no_headset: with a
    card game's sound the press is the game's, with no prompt over it."""
    player.now['status'], player.now['forbid'] = PAUSED, 1
    gm = fw.var('addon__gm', Game)
    gm.pid, gm.audio = 4321, 1
    assert player.ask(b'x\n' + cmd + b'\n') == b'x ok\n'
    assert not fw.calls(stock) and not fw.calls('check_forbid_play_no_headset')


@pytest.mark.parametrize('cmd, pressed, other', [(b'next', 'player_next_music', 'player_prev_music'),
                                                 (b'prev', 'player_prev_music', 'player_next_music')])
def test_next_and_prev_are_the_side_buttons(fw, player, cmd, pressed, other):
    assert player.ask(b'x\n' + cmd + b'\n') == b'x ok\n' and len(fw.calls(pressed)) == 1 and not fw.calls(other)


@pytest.mark.parametrize('cmd', [b'next', b'prev'])
def test_a_skip_with_nothing_loaded_is_refused_unless_another_player_has_the_sound(fw, player, cmd):
    player.mcl.pos = 9  # past the queue: no song is loaded
    assert player.ask(b'x\n' + cmd + b'\n') == b'x error 1: Nothing is playing\n'
    assert not fw.calls('player_next_music') and not fw.calls('player_prev_music')
    source(fw)  # a source app plays: the key is its to take
    assert player.ask(b'y\n' + cmd + b'\n') == b'y ok\n'
    assert not fw.calls('player_next_music') and not fw.calls('player_prev_music')  # the source's, not stock's skip


@pytest.mark.parametrize('status, ms, call, sec', [
    (PLAYING, 61499, 'player_seek_time', 61), (PLAYING, 61500, 'player_seek_time', 62), (PAUSED, 5000, 'mclSetSeek', 5),
    (PLAYING, 999000, 'player_seek_time', 200),  # past the end: to the end
    (PLAYING, 0, 'player_seek_time', 0),         # the start is a place too
])
def test_seek_rounds_to_the_second_and_a_pause_stays(fw, player, status, ms, call, sec):
    player.now['status'] = status
    assert player.ask(b'x\nseek %d\n' % ms) == b'x ok\n'
    assert [a[0] for _, a in fw.calls(call)] == [sec]


def test_seek_in_a_cue_track_is_from_its_start_while_paused(fw, mcl, records):
    p = Player(fw, mcl, records)
    p.deques[p.queue][0] = records.song(b'/mnt/mmc/A/x.flac', cue=(30, 95), genre=b'')
    p.now['status'] = PAUSED
    assert p.ask(b'x\nseek 5000\n') == b'x ok\n' and [a[0] for _, a in fw.calls('mclSetSeek')] == [35]


@pytest.mark.parametrize('pos, status, app', [(0, STOPPED, 0), (9, PLAYING, 0), (9, PAUSED, 0), (0, PLAYING, 1)])
def test_seek_needs_the_q2_s_own_song_playing_or_paused(fw, player, pos, status, app):
    """Each alone refuses it: a song loaded but stopped; no song at the position while the player says it plays or is paused; and
    a song loaded and playing while a source app owns the sound."""
    player.mcl.pos, player.now['status'] = pos, status
    if app:
        source(fw)
    assert player.ask(b'x\nseek 1000\n') == b'x error 1: Nothing is playing\n'
    assert not fw.calls('player_seek_time') and not fw.calls('mclSetSeek')


@pytest.mark.parametrize('length', [0, -1])
def test_seek_in_a_song_whose_length_isn_t_known_goes_where_it_was_asked(fw, player, length):
    player.now['len'] = length
    assert player.ask(b'x\nseek 5000\n') == b'x ok\n' and [a[0] for _, a in fw.calls('player_seek_time')] == [5]


@pytest.mark.parametrize('level, kept', [(55, 55), (0, 0), (100, 80)])
def test_volume_is_held_to_maximum_volume_and_saved(fw, player, level, kept):
    fw.var('g_maxvolume', C.c_ubyte).value = 80
    assert player.ask(b'x\nvolume %d\n' % level) == b'x ok\n'
    assert fw.var('g_volume', C.c_ubyte).value == kept and [a[:2] for _, a in fw.calls('device_set_volume')] == [(kept, 1)]  # level, notify
    assert [(a[0], C.string_at(a[1]), C.string_at(a[2])) for _, a in fw.calls('write_int_config')] == [(kept, b'PLAYSET', b'VOLUME')]


@pytest.mark.parametrize('line', [b'volume 101', b'volume -1', b'volume', b'volume 5x', b'shuffle 5', b'repeat 6', b'heart 2',
                                  b'seek', b'jump x', b'play now', b'insert middle', b'load', b'next 1', b'prev 1',
                                  b'shuffle', b'repeat', b'remove x', b'playnext x', b'insert', b'heart', b'load x'])
def test_a_bad_value(fw, player, line):
    player.tmp.files[LIST] = D + b'\n'  # a list that would load: a bad value starts nothing all the same
    assert player.ask(b'x\n' + line + b'\n') == b'x error 1: Bad value\n'
    assert not fw.calls('device_set_volume') and not player.started and player.paths() == [A, B, C3]


@pytest.mark.parametrize('cmd, answer', [(b'seek 123456789', b'ok'), (b'seek 1234567890', b'error 1: Bad value'),
                                         (b'volume 9', b'ok'), (b'volume 4:', b'error 1: Bad value')])
def test_a_number_is_one_to_nine_digits(player, cmd, answer):
    """arg_number: 1 to 9 of 0-9, and nothing after them."""
    assert player.ask(b'x\n' + cmd + b'\n') == b'x ' + answer + b'\n'


def test_shuffle_and_repeat_on_a_local_queue_only(player):
    assert player.ask(b'x\nshuffle 1\nrepeat 4\n') == b'x ok\n'
    s = player.state()
    assert (s['shuffle'], s['repeat']) == ('1', '4')
    assert player.ask(b'z\nshuffle 4\nrepeat 5\n') == b'z ok\n'  # the last of shuffle's five settings and repeat's six
    s = player.state()
    assert (s['shuffle'], s['repeat']) == ('4', '5')
    player.mcl.type = 0xf1  # an online queue
    assert player.ask(b'y\nrepeat 0\n') == b'y error 1: Not a local queue\n'


@pytest.mark.parametrize('cmd', [b'shuffle 1', b'repeat 1', b'playnext 2', b'remove 2'])
def test_while_airplay_plays_the_queue_is_not_a_local_one(fw, player, cmd):
    """qm_apply's rule: with AirPlay playing (its flag 2) the queue is no local one."""
    fw.mock('airplayGetFlag', lambda *_: 2)
    assert player.ask(b'x\n' + cmd + b'\n') == b'x error 1: Not a local queue\n'


def test_a_folder_s_queue_is_a_local_one(fw, mcl, records):
    p = Player(fw, mcl, records, kind=1)  # MCL_TYPE 1: a folder played
    assert p.ask(b'x\nshuffle 1\n') == b'x ok\n'


def test_heart_in_and_out_of_my_favourites(fw, player):
    assert player.state()['heart'] == '0'
    fw.var('fw_ctx_p_vector_select_record', C.c_uint).value = 0x12345678
    assert player.ask(b'x\nheart 1\n') == b'x ok\n'
    (cls, into, songs, select, last), = [a[:5] for _, a in fw.calls('batch_add_file')]
    assert (cls, into) == (0xf001, 0xf00a) and not fw.calls('deleteMusicFromFav')
    assert select & 0xffffffff == 0x12345678 and last == 0  # stock's own selection, and the fifth argument 0
    player.now['fav'] = 1
    assert player.state()['heart'] == '1'  # asked again after the command
    assert player.ask(b'y\nheart 1\nheart 0\n') == b'y ok\n'
    assert len(fw.calls('batch_add_file')) == 1 and len(fw.calls('deleteMusicFromFav')) == 1


def test_a_heart_given_or_taken_marks_the_ratings_copy_due(fw, player):
    """As the queue menu's Favourites rows do: the card's copy of the ratings follows My Favourites."""
    due = fw.var('ratings__rc_due', C.c_int)
    assert due.value == 0 and player.ask(b'x\nheart 1\n') == b'x ok\n' and due.value == 1
    player.now['fav'], due.value = 1, 0
    assert player.ask(b'y\nheart 0\n') == b'y ok\n' and len(fw.calls('deleteMusicFromFav')) == 1 and due.value == 1


def test_a_heart_on_a_queue_that_isn_t_local_is_refused(fw, player):
    player.mcl.type = 0xf1  # a stream's queue: its songs are not the library's
    assert player.ask(b'x\nheart 1\n') == b'x error 1: Not a local queue\n'
    assert not fw.calls('batch_add_file') and not fw.calls('deleteMusicFromFav')


def test_a_heart_given_adds_the_song_playing_alone_and_marks_now_playing_s_heart_for_a_redraw(fw, player, st):
    """In through batch-select's Add, as the queue menu's Favourites row: a selection of one item, the first, and a
    list of the song playing and no other, from the library's class into My Favourites'."""
    added = []
    fw.mock('batch_add_file', lambda cls, into, songs, *_: added.append((cls, into, player.paths(songs))) or 0)
    player.mcl.pos, st('np_seen').value = 1, 7
    assert player.ask(b'x\nheart 1\n') == b'x ok\n' and added == [(0xf001, 0xf00a, [B])]
    assert [a[0] for _, a in fw.calls('batch_init_selectrecord')] == [1]
    assert [a[0] for _, a in fw.calls('batch_set_selectitem')] == [0] and st('np_seen').value == 0


def test_a_heart_given_leaves_no_list_behind(player):
    """heart_set's one-row list for batch-select's Add is destroyed: no row copy stays held."""
    live = player.deques.live()
    assert player.ask(b'x\nheart 1\n') == b'x ok\n' and player.deques.live() == live


@pytest.mark.parametrize('on', [1, 0])
def test_a_heart_given_or_taken_is_told_to_the_song_s_card_app(fw, mcl, records, on):
    """fav_told, as the hold menu's Favourites rows: a song in a card app's favdir is told to that app's fav.log."""
    p = Player(fw, mcl, records)
    path = b'/mnt/mmc/Jellyfin/1.flac'
    p.deques[p.queue][0] = records.song(path, title=b'One', genre=b'')
    favdir_card(fw, p.tmp.files)
    p.now['fav'] = 1 - on
    assert p.ask(b'x\nheart %d\n' % on) == b'x ok\n'
    assert p.tmp.files.get('/mnt/mmc/.jf/fav.log') == b'\npath\t%d\t%s\n' % (on, path)


def test_a_cue_track_s_heart_is_its_own(fw, mcl, records):
    """Two tracks of one CUE file share its path: the heart is asked again when only the position moves (the fake
    answers per track)."""
    p = Player(fw, mcl, records)
    p.deques[p.queue][:2] = [records.song(b'/mnt/mmc/A/x.flac', title=b'T', cue=c, genre=b'') for c in ((0, 95), (95, 200))]
    fw.mock('checkFavExist', lambda r, *_: int(C.c_int.from_address(r + O['REC_CUE_START']).value == 95))
    assert p.state()['heart'] == '0'
    p.mcl.pos = 1
    assert p.state()['heart'] == '1'


def test_jump_plays_a_queue_row(fw, player):
    assert player.ask(b'x\njump 2\n') == b'x ok\n' and [a[0] for _, a in fw.calls('player_start_queue')] == [2]
    assert player.ask(b'y\njump 3\n') == b'y error 1: No such song in the queue\n'


def test_a_jump_is_a_press(fw, player):
    """A jump stamps the press file odd, as a key's press does (crossfade.c press_stamp): the start it makes is a
    pressed one for the wired start, not a natural change."""
    shared, rename = Shared(fw), player.tmp.rename
    made = lambda old: C.string_at(old).decode() in [path for path, _ in shared.made.values()]
    fw.mock('fw_rename', lambda old, new, *_: shared.rename(old, new) if made(old) else rename(old, new))
    clock(fw, 5000)
    assert player.ask(b'x\njump 1\n') == b'x ok\n' and shared[PRESS] == 5001


@pytest.mark.parametrize('long, status, started, resumes', [(1, PLAYING, [], 0), (1, PAUSED, [], 1), (0, PLAYING, [0], 0)])
def test_a_jump_to_the_song_playing_keeps_one_holding_its_place_and_starts_any_other_over(fw, player, st, long, status, started,
                                                                                         resumes):
    """As an Up Next row on the file that plays (playback_keeps): a long track holding a place isn't started over,
    and a paused one plays on. A track that holds none starts again, as any row does."""
    st('rs_long').value, st('rs_total').value = long, 3600  # ten minutes into an hour: resume_held's, of a long track
    player.now['status'], player.now['sec'] = status, 600
    assert player.ask(b'x\njump 0\n') == b'x ok\n'
    assert [a[0] for _, a in fw.calls('player_start_queue')] == started and len(fw.calls('player_play_pause')) == resumes


@pytest.mark.parametrize('cmd', [b'remove', b'playnext'])
def test_a_row_past_the_queue_s_last_is_no_song(player, cmd):
    assert player.ask(b'x\n' + cmd + b' 3\n') == b'x error 1: No such song in the queue\n'  # three rows: 0 to 2
    assert player.paths() == [A, B, C3] and player.state()['upnext'] == ''


def test_remove_takes_a_row_out_and_every_index_after_it_down(player):
    player.mcl.pos = 1
    assert player.ask(b'x\nremove 0\n') == b'x ok\n'
    assert player.paths() == [B, C3] and player.mcl.pos == 0
    assert [C.c_int.from_address(c).value for c in player.deques[player.pool]] == [0, 1]
    assert player.ask(b'y\nremove 0\n') == b'y error 1: Bad value\n'  # the playing one stays
    assert player.ask(b'z\nremove 2\n') == b'z error 1: No such song in the queue\n'
    player.mcl.type = 0xf1
    assert player.ask(b'w\nremove 1\n') == b'w error 1: Not a local queue\n' and player.paths() == [B, C3]


def test_a_remove_leaves_the_shuffle_the_songs_it_still_has_to_play(fw, mcl, records):
    """The Shuffle button's pool holds what it hasn't played, so not the song playing: each of its songs keeps its row
    as the one removed before them goes, and that one leaves the pool."""
    p = Player(fw, mcl, records, paths=(A, B, C3, D), pos=1)
    p.deques[p.pool].pop(1)  # B plays
    assert p.ask(b'x\nremove 0\n') == b'x ok\n' and p.paths() == [B, C3, D]
    assert [named(p, C.c_int.from_address(c).value) for c in p.deques[p.pool]] == [C3, D]


def test_a_remove_under_advanced_play_keeps_its_play_next(fw, mcl, records):
    p = Player(fw, mcl, records, paths=(A, B, C3, D))
    assert p.ask(b'x\nplaynext 3\n') == b'x ok\n' and p.state()['upnext'] == '3,1,2'
    assert p.ask(b'y\nremove 1\n') == b'y ok\n' and p.paths() == [A, C3, D] and p.state()['upnext'] == '2,1'


@pytest.mark.parametrize('pick, removed', [(2, 2), (2, 3), (3, 2), (3, 3)])
def test_a_remove_keeps_play_next_only_if_its_occurrence_survives(fw, mcl, records, pick, removed):
    p = Player(fw, mcl, records, paths=(A, B, C3, C3, D))
    assert p.ask(b'x\nplaynext %d\n' % pick) == b'x ok\n' and p.state()['upnext'].startswith(f'{pick},')
    assert p.ask(b'y\nremove %d\n' % removed) == b'y ok\n' and p.paths() == [A, B, C3, D]
    assert fw.fn('playback_successor', C.c_int, C.c_int)(0) == (1 if pick == removed else 2)


def named(p, i):
    """The song queue index i names: None for none (-1), its number when no row is there."""
    return None if i == -1 else p.paths()[i] if 0 <= i < len(p.paths()) else i


@pytest.mark.parametrize('last, at, kept', [(3, 0, D), (3, 2, D), (2, 2, None), (3, 3, None), (2, 3, C3), (-1, 0, None)],
                         ids=['before the song playing', 'between', 'the last pick', 'the last pick, the last row',
                              'after it', 'no last pick'])
def test_a_remove_keeps_stocks_last_pick_on_its_song(fw, mcl, records, last, at, kept):
    """Two playing, stock's last pick (what its Shuffle's Previous plays) at last: a row out moves it down past the
    row, so it still names its song; the last pick taken out is none (-1)."""
    p = Player(fw, mcl, records, paths=(A, B, C3, D), pos=1)
    mcl.lastpos = last
    assert p.ask(b'x\nremove %d\n' % at) == b'x ok\n'
    assert named(p, mcl.pos) == B and named(p, mcl.lastpos) == kept


@pytest.mark.parametrize('left, at, back', [(3, 0, D), (3, 2, D), (2, 2, None), (3, 3, None), (2, 3, C3)],
                         ids=['before the song playing', 'before the one previous left', 'the one previous left',
                              'the one previous left, the last row', 'after it'])
def test_a_remove_keeps_playback_back_on_the_one_previous_left(fw, mcl, records, left, at, back):
    """Stock Shuffle's Previous from left to Two: playback_back names left's song whichever row leaves the queue,
    before Two or after it."""
    p = Player(fw, mcl, records, paths=(A, B, C3, D), pos=left)
    mcl.mode = 2
    fw.mock('stock_prev_trampoline', lambda *_: setattr(mcl, 'pos', 1))
    fw.fn('ringnav_prev', C.c_int)()
    assert fw.var('playback__back_to', C.c_int).value == left + 1
    assert p.ask(b'x\nremove %d\n' % at) == b'x ok\n'
    assert named(p, mcl.pos) == B and named(p, fw.fn('playback_back', C.c_int)()) == back


def test_load_plays_the_list_from_its_index(fw, player):
    player.tmp.files[LIST] = b'/mnt/mmc/B/03 Three.flac\r\n\n/mnt/mmc/missing.flac\n/mnt/mmc/A/02 Two.flac\n/mnt/mmc/A/01 One.flac'
    assert player.ask(b'x\nload 2\n') == b'x ok\n'
    assert player.started == [([C3, B, A], 1, 0xf001, 2)] and not fw.calls('navigator_to_with_context')
    assert player.ask(b'y\nload 4\n') == b'y error 1: No such song in the queue\n'


def test_the_longest_path_the_queue_file_tells_loads_back(fw, player):
    """What /tmp/q2-player.queue names, an app can list back: the longest path it tells whole, FIELD_MAX's 1,023
    bytes, is a list line load takes."""
    folder = b'/mnt/mmc/Music/' + 'あ'.encode() * 111 + b'/' + 'い'.encode() * 111
    long = folder + b'/01' + 'う'.encode() * 111 + b'.flac'
    player.songs[long] = player.records.song(long, title=b'Long', genre=b'')
    player.deques.free(player.queue)
    player.deques.push(player.queue, player.songs[long])
    player.poll()
    told = player.tmp.files[QUEUE].split(b'\n')[1].split(b'\t')[0]
    assert told == long  # whole
    player.tmp.files[LIST] = told + b'\n'
    assert player.ask(b'x\nload 0\n') == b'x ok\n'
    assert player.started == [([long], 0, 0xf001, 2)]


def test_a_list_line_with_no_song_from_it_on_is_no_song(fw, player):
    player.tmp.files[LIST] = A + b'\n/mnt/mmc/missing.flac\n'
    assert player.ask(b'x\nload 1\n') == b'x error 1: No such song in the queue\n' and not player.started


def test_a_list_is_read_as_far_as_5000_lines(fw, player):
    player.tmp.files[LIST] = (A + b'\n') * 5001
    assert player.ask(b'x\nload 0\n') == b'x ok\n'
    (paths, at, *_), = player.started
    assert len(paths) == 5000 and at == 0


def test_songs_of_one_folder_in_a_row_list_it_once(fw, player):
    player.tmp.files[LIST] = A + b'\n' + B + b'\n' + C3 + b'\n'
    assert player.ask(b'x\nload 0\n') == b'x ok\n' and len(fw.calls('toolsLoadDirectory')) == 2  # A's for its two songs, then B's


def folder_with_cues(player, size=128):
    """One sorts last by name, first by path. Two's CUE rows share its path, the first starting at 10."""
    player.songs[A] = player.records.song(A, name=b'Z')
    player.songs[B] = player.records.song(B, name=b'First', cue=(10, 20))
    later = player.records.song(B, name=b'Later', cue=(20, 30))

    def listing(path, *_):
        n = player.listing(path)
        if C.string_at(path) != b'/mnt/mmc/A':
            return n
        into = player.fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value
        for i in range(size - n):
            player.deques.push(into, later)
        return size

    player.fw.mock('toolsLoadDirectory', listing)


def test_insert_keeps_the_first_row_for_a_shared_path_and_each_repeat(player):
    folder_with_cues(player)
    paths = [B] + [A] * 16 + [B, A, B]
    player.tmp.files[LIST] = b'\n'.join(paths)
    assert player.ask(b'x\ninsert next\n') == b'x ok\n'
    assert player.paths() == [A, *paths, B, C3]
    added = player.deques[player.queue][1:1 + len(paths)]
    assert [C.c_int.from_address(r + O['REC_CUE_START']).value for r, path in zip(added, paths) if path == B] == [10] * 3


def test_a_song_moved_in_one_request_changes_the_queue_file_too(player):
    """The protocol has no move: an app removes the song and adds it again in one request, which leaves the queue the size
    it was at the last look, in the same deque and with no load since."""
    listed = lambda: [line.split(b'\t')[0] for line in player.tmp.files[QUEUE].split(b'\n')[1:-1]]
    was = player.state()['queue']
    assert listed() == [A, B, C3]
    player.tmp.files[LIST] = B + b'\n'
    assert player.ask(b'x\nremove 1\ninsert end\n') == b'x ok\n' and player.paths() == [A, C3, B]
    now = player.state()['queue']
    assert now == player.hash() != was and listed() == [A, C3, B]


LIST_MAX = 1 << 20


@pytest.mark.parametrize('ends, then, loaded', [(LIST_MAX, b'', [B, A]), (LIST_MAX, b'\n' + D + b'\n', [B, A]), (LIST_MAX, b'x\n', [B]),
                                                (LIST_MAX + 1, b'x\n', [B])])
def test_a_list_is_read_as_far_as_1_mib_and_cut_at_its_last_whole_line(fw, player, ends, then, loaded):
    """ends: the byte One's path ends at, after Two's and some four thousand lines that are no card path; then: what
    follows it. A list of LIST_MAX bytes is read whole. A longer one is read a byte further and cut after the last
    line end read: One is kept when that byte is its own line end, and dropped when its line goes on or it ends a byte
    later, so the first bytes of a longer line are never taken for a song; what follows is not read."""
    head = B + b'\n'
    fill = ends - len(head) - len(A)
    lines = (b'x' * 255 + b'\n') * (fill // 256) + (b'x' * (fill % 256 - 1) + b'\n' if fill % 256 else b'')
    player.tmp.files[LIST] = head + lines + A + then
    assert player.ask(b'x\nload 0\n') == b'x ok\n' and player.started == [(loaded, 0, 0xf001, 2)]


@pytest.mark.parametrize('text, long', [(A + b'\n', 1), (b'', 0)])
def test_a_list_with_anything_in_it_gets_the_watchdog_s_long_span(fw, player, power, text, long):
    """The list is read on the UI thread, so any list with anything in it asks for the long span, and an empty one for
    none. wdt 5: the watchdog open, without which no span is asked."""
    power('wdt').value, power('wdt_long').value, power('ended').value = 5, 0, 0
    player.tmp.files[LIST] = text
    player.ask(b'x\nload 0\n')
    assert power('wdt_long').value == long


@pytest.mark.parametrize('cmd, songs', [(b'load 0', 3), (b'load 9', 3), (b'insert end', 3), (b'insert next', 3), (b'load 0', 0), (b'insert end', 0)])
def test_every_list_made_for_a_request_is_destroyed(fw, player, cmd, songs):
    """The list's songs and each folder's listing, whether the request plays them, adds them or is refused."""
    player.tmp.files[LIST] = (A + b'\n' + C3 + b'\n' + B + b'\n') if songs else b'/mnt/mmc/none.flac\n'
    lists = len(player.deques.lists)
    player.ask(b'x\n' + cmd + b'\n')
    assert len(player.deques.lists) == lists


class TestNoRoom(faults.NoRoom):
    """A list with no room for its text, and what a list's read leaves held: the firmware's calloc, realloc, strdup and
    free through faults.py's shim, failing the call the firmware makes today. list_songs reads the list into a buffer
    it frees; without one it has no lines."""
    def test_a_list_with_no_room_for_its_text_is_answered_as_an_empty_one(self, fw, player):
        player.tmp.files[LIST] = b''
        empty = player.ask(b'w\nload 0\n')  # what a list with nothing in it answers
        player.tmp.files[LIST] = A + b'\n'
        failed = faults.failed(fw)
        faults.arm(fw, calloc_from=1 << 19)  # the list's own buffer (LIST_MAX, 1 MiB) and no other a request asks for
        assert player.ask(b'x\nload 0\n') == b'x' + empty[1:] and not player.started and faults.failed(fw) == failed + 1
        faults.arm(fw)
        assert player.ask(b'y\nload 0\n') == b'y ok\n' and player.started

    def test_a_list_s_read_leaves_nothing_held(self, fw, player):
        player.tmp.files[LIST] = A + b'\n' + B + b'\n'
        held = faults.held(fw)
        assert player.ask(b'x\nload 0\n') == b'x ok\n' and faults.held(fw) == held

    def test_a_long_run_does_not_walk_the_folder_again_for_every_song(self, fw, player):
        folder_with_cues(player)
        run = [A] * 64
        player.tmp.files[LIST] = b'\n'.join(run + [A[:-1], B, A, B + b'x', C3, B] + run)
        held, lists = faults.held(fw), len(player.deques.lists)
        assert player.ask(b'x\nload 64\n') == b'x ok\n'
        assert player.started == [(run + [B, A, C3, B] + run, 64, 0xf001, 2)]
        assert len(fw.calls('toolsLoadDirectory')) == 3  # folder A, folder B, then A again
        assert len(fw.calls('fw_deque_at')) < 24 * 128  # even with both listings, well under 128 walks
        assert faults.held(fw) == held and len(player.deques.lists) == lists

    @pytest.mark.parametrize('size, lines, attempts', [(31, 20, 0), (32, 8, 0), (32, 9, 1), (128, 32, 1)])
    def test_only_a_long_run_in_a_large_folder_tries_an_index_and_without_room_still_plays(self, fw, player, size, lines, attempts):
        folder_with_cues(player, size)
        player.tmp.files[LIST] = (A + b'\n') * lines
        held, failed = faults.held(fw), faults.failed(fw)
        fw.mock('fw___xstat', lambda *_: faults.arm(fw, calloc_from=1))  # after card_songs has its rows
        assert player.ask(b'x\nload 0\n') == b'x ok\n' and player.started == [([A] * lines, 0, 0xf001, 2)]
        assert faults.failed(fw) == failed + attempts and faults.held(fw) == held


def test_load_asks_for_an_output_first_and_starts_nothing(fw, player):
    player.tmp.files[LIST] = D + b'\n'
    player.now['forbid'] = 1
    assert player.ask(b'x\nload 0\n') == b'x error 1: No output connected\n' and not player.started


def test_the_list_s_paths_stay_on_the_card(player):
    for off in (b'/mnt/mmc/A/../A/01 One.flac', b'/tmp/x.flac', b'mnt/mmc/A/01 One.flac'):  # each a song its folder's listing has
        player.songs[off] = player.records.song(off, title=b'Off')
    player.tmp.files[LIST] = b'/mnt/mmc/A/../A/01 One.flac\n/tmp/x.flac\nmnt/mmc/A/01 One.flac\n/mnt/mmc/A/02 Two.flac\n'
    assert player.ask(b'x\nload 0\n') == b'x ok\n' and player.started == [([B], 0, 0xf001, 2)]
    player.tmp.files[LIST] = b'/mnt/mmc/A/../A/01 One.flac\n'
    assert player.ask(b'y\nload 0\n') == b'y error 1: Bad value\n'
    del player.tmp.files[LIST]
    assert player.ask(b'z\ninsert end\n') == b'z error 1: Bad value\n'


@pytest.mark.parametrize('where, order', [(b'next', [A, C3, B]), (b'end', [A, B, C3])])
def test_insert_after_the_playing_song_or_at_the_end(fw, mcl, records, where, order):
    p = Player(fw, mcl, records, paths=(A, B))
    p.tmp.files[LIST] = C3 + b'\n'
    assert p.ask(b'x\ninsert ' + where + b'\n') == b'x ok\n' and p.paths() == order and not p.started


@pytest.mark.parametrize('kind', [0xf001, 0xf1])  # stock's type as a library queue left it, or a stream's
def test_insert_into_no_queue_loads_it_without_playing(fw, mcl, records, kind):
    p = Player(fw, mcl, records, paths=(), kind=kind)
    p.tmp.files[LIST] = A + b'\n' + B + b'\n'
    assert p.ask(b'x\ninsert end\n') == b'x ok\n' and not p.started
    (q, at, cls, *_), = [a for _, a in fw.calls('mclLoadPlayList')]
    assert (at, cls) == (0, 0xf001)


@pytest.mark.parametrize('queue, paths', [('a stream', (A, B, C3)), ('empty, under AirPlay', ())])
def test_insert_into_a_queue_that_isn_t_local_is_refused(fw, mcl, records, queue, paths):
    """qm_apply's rule, as the queue menu's: the list is not put among a stream's songs, and nothing is loaded while
    AirPlay plays, into an empty queue either (which any other time loads the list)."""
    p = Player(fw, mcl, records, paths=paths)
    p.tmp.files[LIST] = D + b'\n'
    if queue == 'a stream':
        p.mcl.type = 0xf1
    else:
        fw.mock('airplayGetFlag', lambda *_: 2)
    assert p.ask(b'x\ninsert end\n') == b'x error 1: Not a local queue\n'
    assert p.paths() == list(paths) and not fw.calls('mclLoadPlayList')


def test_an_error_names_its_line_and_stops_the_rest(fw, player):
    player.now['status'] = PAUSED
    assert player.ask(b'a1\nplay\n\nbogus\nnext\n') == b'a1 error 3: Unknown command\n'
    assert len(fw.calls('player_play_pause')) == 1 and not fw.calls('player_next_music')


def test_more_than_16_commands(fw, player):
    assert player.ask(b'a1\n' + b'pause\n' * 17) == b'a1 error 17: Bad value\n'


@pytest.mark.parametrize('size, read', [(1022, True), (1023, False)])
def test_a_request_is_read_as_far_as_1022_bytes(player, size, read):
    """The whole file up to 1,022 bytes (docs). Empty lines pad it (counted, skipped), so its last byte is a line past
    the 16th: Bad value when it is read, nothing when it lies past the read."""
    head = b'x\nvolume 55\n'
    answer = player.ask(head + b'\n' * (size - len(head) - 1) + b'p')
    assert answer == (b'x error 1011: Bad value\n' if read else b'x ok\n')


def test_a_request_runs_once(fw, player):
    player.now['status'] = PAUSED
    assert player.ask(b'a1\nplay\n') == b'a1 ok\n'
    player.tmp.files[DONE] = b'gone'
    assert player.ask(b'a1\nplay\n') == b'gone'  # the same file, not read again
    player.tmp.files[DONE] = b'a1 ok\n'
    assert player.ask(b'a1\nplay\r\n') == b'a1 ok\n'  # demo restarted: a seq .done answers is done
    assert len(fw.calls('player_play_pause')) == 1
    assert player.ask(b'a2\r\nplay\n') == b'a1 ok\n'


def test_a_seq_that_only_begins_as_the_answered_one_is_another_request(fw, player):
    player.now['status'] = PAUSED
    player.tmp.files[DONE] = b'a10 ok\n'
    assert player.ask(b'a1\nplay\n') == b'a1 ok\n' and len(fw.calls('player_play_pause')) == 1


def test_a_seq_takes_the_first_and_last_of_the_digits_and_of_both_cases(fw, player):
    player.now['status'] = PAUSED
    assert player.ask(b'09AZaz\nplay\n') == b'09AZaz ok\n' and len(fw.calls('player_play_pause')) == 1


def test_a_request_whose_bytes_hash_to_0_is_new_all_the_same(fw, player):
    """A slot that has read nothing holds 0 and a request read is hashed odd (pr.seen), so one whose bytes hash to 0
    (FNV-1a) is read and answered as any other."""
    player.now['status'] = PAUSED
    raw = b'2bl3sw\nplay\n'
    assert fnv1a(raw) == 0
    assert player.ask(raw) == b'2bl3sw ok\n' and len(fw.calls('player_play_pause')) == 1


def test_a_command_s_line_may_end_as_windows_ends_it_and_the_last_needs_no_end(fw, player):
    player.now['status'] = PAUSED
    assert player.ask(b'abcd\nplay\r\nnext\r\nprev') == b'abcd ok\n'
    assert [len(fw.calls(c)) for c in ('player_play_pause', 'player_next_music', 'player_prev_music')] == [1, 1, 1]


def test_the_longest_seq_is_23_bytes(fw, player):
    player.now['status'] = PAUSED
    assert player.ask(b'a' * 23 + b'\nplay\n') == b'a' * 23 + b' ok\n' and len(fw.calls('player_play_pause')) == 1
    assert player.ask(b'a' * 23 + b'\nplay\r\n') == b'a' * 23 + b' ok\n' and len(fw.calls('player_play_pause')) == 1  # answered already: not run again


def test_seqs_of_23_bytes_that_differ_in_the_last_are_two_requests(player):
    """A request is new by its first SEQ (24) bytes, hashed: a seq's last byte is among them."""
    a, b = b'a' * 22 + b'1', b'a' * 22 + b'2'
    assert player.ask(a + b'\nplay\n') == a + b' ok\n'
    assert player.ask(b + b'\nplay\n') == b + b' ok\n'


def test_a_change_past_a_request_s_first_24_bytes_is_not_a_new_request(fw, player):
    """The first SEQ (24) bytes alone are hashed: written again under the same 23-byte seq with another command straight
    after it, a request is not read, though its answer has gone."""
    player.now['status'] = PAUSED
    seq = b'a' * 23
    assert player.ask(seq + b'\nplay\n') == seq + b' ok\n'
    del player.tmp.files[DONE]
    assert player.ask(seq + b'\nnext\n') is None and not fw.calls('player_next_music')


def test_a_23_byte_seq_answered_is_not_run_again_after_another_request(fw, player):
    """A request is new by its first SEQ (24) bytes, hashed per slot: one that is no seq moves the slot on (read, never
    answered), and the 23-byte seq .done answers is done when it comes back."""
    player.now['status'] = PAUSED
    seq = b'a' * 23
    assert player.ask(seq + b'\nplay\n') == seq + b' ok\n'
    assert player.ask(b'-\nplay\n') == seq + b' ok\n'
    assert player.ask(seq + b'\nplay\n') == seq + b' ok\n' and len(fw.calls('player_play_pause')) == 1


def test_a_first_line_of_24_bytes_is_no_seq_and_the_23_byte_seq_after_it_is_new(fw, player):
    player.now['status'] = PAUSED
    seq = b'a' * 23
    assert player.ask(seq + b'b\nplay\n') is None
    assert player.ask(seq + b'\nplay\n') == seq + b' ok\n' and len(fw.calls('player_play_pause')) == 1


def test_a_request_whose_file_went_is_not_new_when_written_back(fw, player):
    """A look that finds no request file leaves the slot as it was: the same request written back is not run again."""
    player.now['status'] = PAUSED
    assert player.ask(b'a1\nplay\n') == b'a1 ok\n'
    del player.tmp.files[REQ], player.tmp.files[DONE]
    player.now['ms'] += 30
    fw.fn('addon_player_ask', None, C.c_int, C.c_char_p)(0, b'foo')  # a look with no file
    assert player.ask(b'a1\nplay\n') is None and len(fw.calls('player_play_pause')) == 1


@pytest.mark.parametrize('raw', [b'\nplay\n', b'a b\nplay\n', b'a-1\nplay\n', b'a' * 24 + b'\nplay\n', b'play',
                                 *(lead + beside + b'\nplay\n' for lead in (b'', b'a') for beside in (b'/', b':', b'@', b'[', b'`', b'{'))])
def test_a_first_line_that_isn_t_a_seq_is_never_answered(fw, player, raw):
    player.now['status'] = PAUSED
    assert player.ask(raw) is None and not fw.calls('player_play_pause')


def test_an_answer_that_can_t_be_put_in_place_leaves_no_tmp(fw, player):
    renamed, rename = [], player.tmp.rename
    fw.mock('fw_rename', lambda old, new, *_: renamed.append((C.string_at(old).decode(), C.string_at(new).decode())) or rename(old, new))
    player.tmp.fail_rename = True
    assert player.ask(b'x\nplay\n') is None
    tmp = [old for old, new in renamed if new == DONE]
    assert tmp and tmp[0] not in player.tmp.files


def test_every_file_the_player_app_writes_is_made_in_tmp_and_renamed(fw, player):
    """Written whole: each is made under another name in /tmp, then renamed, so its reader never sees half of one."""
    opened, fopen, renamed, rename = [], player.tmp.fopen, set(), player.tmp.rename
    fw.mock('fw_fopen', lambda path, mode, *_: opened.append((C.string_at(path).decode(), C.string_at(mode))) or fopen(path, mode))
    fw.mock('fw_rename', lambda old, new, *_: renamed.add(C.string_at(old).decode()) or rename(old, new))
    player.poll()
    assert player.ask(b'x\nplay\n') == b'x ok\n'
    written = {path for path, mode in opened if mode.startswith(b'w')}
    assert written and all(path.startswith('/tmp/') for path in written) and not written & {STATE, QUEUE, DONE}
    assert written <= renamed


def test_an_app_s_q2app_turns_it_on(fw, mcl):
    world = card(fw, foo=b'name=Foo\nplayer=1\n', bar=b'name=Bar\n')
    scan(fw)
    fw.mock('mclGetPlayStatus', lambda *_: STOPPED)
    poll = fw.fn('addon_poll', None)
    foo, bar = sorted(ap(fw).a[:2], key=lambda a: a.id != b'foo')
    for a in foo, bar:
        world.files[a.pid] = b'1'  # its loop running
    bar.launched = 1
    poll()
    assert b'/tmp/q2-player' not in world.files
    foo.restart = 1  # Retry's restart, its old loop not gone yet
    world.ms += 500
    poll()
    assert world.files[b'/tmp/q2-player'].startswith(b'status=stopped\n')
    foo.restart = 0
    poll()
    assert b'/tmp/q2-player' not in world.files


class Loop:
    """The UI loop as these commands reach it: its queue's counters (read, write, full, capacity) at LOOP_QUEUE, its
    poster at LOOP_POST, which keeps what it is handed, and SyncLink's key poster, past ringnav_post_key's stamps."""
    def __init__(self, fw, used=0, size=64):
        self.counters = (C.c_ushort * 4)(0, used, 0, size)
        self.mem = C.create_string_buffer(0x100)
        C.c_void_p.from_address(C.addressof(self.mem) + O['LOOP_QUEUE']).value = C.addressof(self.counters)
        self.queued, self.keys = [], []
        self.post = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(lambda loop, r: self.queued.append(C.string_at(r, 0x28)) or 0)
        C.c_void_p.from_address(C.addressof(self.mem) + O['LOOP_POST']).value = C.cast(self.post, C.c_void_p).value
        fw.mock('main_loop', lambda *_: C.addressof(self.mem))
        fw.mock('stock_post_key_trampoline', lambda loop, pressed, key, *_: self.keys.append((pressed, key)))
        fw.mock('pointer_event_init', self.pointer)

    def pointer(self, r, kind, target, x, y, *_):  # AWTK's: zeroed, its type, size, target, x and y
        for offset, v in ((0, kind), (O['EVENT_X'], x), (O['EVENT_Y'], y)):
            C.c_int.from_address(r + offset).value = v
        return r

    def touches(self):
        return [(C.c_int.from_buffer_copy(r, 0).value, C.c_int.from_buffer_copy(r, O['EVENT_X']).value,
                 C.c_int.from_buffer_copy(r, O['EVENT_Y']).value, r[0x24]) for r in self.queued]


KEYS = {'centre': O['KEY_CENTER'], 'return': O['KEY_RETURN'], 'play': O['KEY_PLAY'], 'next': O['KEY_FWD_BTN'],
        'prev': O['KEY_BACK_BTN']}


@pytest.mark.parametrize('name', KEYS)
def test_a_key_is_a_press_and_a_release_as_synclink_s(fw, player, name):
    loop = Loop(fw)
    assert player.ask(b'x\nkey %s\n' % name.encode()) == b'x ok\n' and loop.keys == [(1, KEYS[name]), (0, KEYS[name])]


def test_a_key_s_halves_span_requests_for_a_hold(fw, player):
    loop = Loop(fw)
    assert player.ask(b'x\nkey centre down\n') == b'x ok\n' and loop.keys == [(1, O['KEY_CENTER'])]
    assert player.ask(b'y\nkey centre up\n') == b'y ok\n' and loop.keys == [(1, O['KEY_CENTER']), (0, O['KEY_CENTER'])]


@pytest.mark.parametrize('line', [b'key', b'key menu', b'key cent', b'key centre sideways', b'key centre down up', b'wheel 0',
                                  b'wheel 51', b'wheel -51', b'wheel x', b'wheel +2', b'touch', b'touch d 1', b'touch x 1 1',
                                  b'touch d 375 0', b'touch d 0 320', b'touch d -1 0', b'touch d 1 2 3', b'wake now',
                                  b'touch dx10 20', b'touch d 0000000010 20',
                                  b'touch d 00000375 0'])  # 375, padded to 8 digits: one more than x's copy takes
def test_a_bad_input_line(fw, player, line):
    loop = Loop(fw)
    assert player.ask(b'x\n' + line + b'\n') == b'x error 1: Bad value\n' and not loop.keys and not loop.queued


def test_the_wheel_ticks_as_the_ring_does_and_leaves_the_queue_room(fw, player):
    loop = Loop(fw)
    fw.var('wheel_frame_at', C.c_uint).value = 0
    assert player.ask(b'x\nwheel 2\nwheel -1\n') == b'x ok\n'
    down, back = O['KEY_NEXT'], O['KEY_PREV']  # clockwise is down a list
    assert loop.keys == [(1, down), (0, down)] * 2 + [(1, back), (0, back)]
    assert fw.var('wheel_frame_at', C.c_uint).value == player.now['ms']  # tick_gate takes them as a finger's
    full = Loop(fw, used=64 - 9)  # WHEEL_QUEUE_FREE and a tick's two left: no more
    assert player.ask(b'y\nwheel 50\n') == b'y ok\n' and not full.keys


def test_the_wheel_passes_buttons_lock_while_dark(fw, player):
    loop = Loop(fw)
    assert player.ask(b'x\nwheel 50\n') == b'x ok\n' and len(loop.keys) == 100
    remote = fw.fn('input_gates__remote_key', C.c_int, C.c_void_p)
    event = (C.c_uint * 16)()
    event[O['EVENT_KEY'] // 4], event[O['EVENT_TIME'] // 4] = O['KEY_NEXT'], player.now['ms']
    assert sum(remote(event) for _ in range(101)) == 100  # each post's stamp kept, spent once


def test_a_touch_is_queued_as_the_panel_s_finger(fw, player):
    loop = Loop(fw)
    assert player.ask(b'x\ntouch d 10 20\ntouch m 374 0\ntouch u 0 319\n') == b'x ok\n'
    first, move, lift = O['EVT_POINTER_DOWN'] - 1, O['EVT_POINTER_MOVE_BEFORE'] - 1, O['EVT_POINTER_UP_BEFORE'] - 1
    assert loop.touches() == [(first, 299, 10, 1), (move, 319, 374, 1), (lift, 0, 0, 0)]  # x 319 less the view's y
    assert {C.c_uint.from_buffer_copy(r, O['EVENT_TIME']).value for r in loop.queued} == {player.now['ms']}  # stamped now


def test_a_touch_s_coordinates_may_be_padded_with_zeros(fw, player):
    """A zero-padded x (the copy takes 7 characters) and y are the touch at 10, 20."""
    loop = Loop(fw)
    assert player.ask(b'x\ntouch d 0000010 0000020\n') == b'x ok\n'
    assert loop.touches() == [(O['EVT_POINTER_DOWN'] - 1, 299, 10, 1)]


@pytest.mark.parametrize('lit', [0, 1])
def test_wake_lights_a_dark_screen_and_restarts_its_timers(fw, player, lit):
    loop = Loop(fw)
    fw.var('g_backlight_status', C.c_ubyte).value = lit
    assert player.state()['screen'] == ('on' if lit else 'off')
    assert player.ask(b'x\nwake\n') == b'x ok\n'
    assert len(fw.calls('awake_screen')) == 1 - lit and not loop.keys and not loop.queued
    assert [c[1][:3] for c in fw.calls('reset_poweroptions_timer')] == [(1, 1, 1)] * (1 - lit)  # the screen's, standby's and power-off's counts
