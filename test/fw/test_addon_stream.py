"""patch/addon.c's stream sessions and sleep timers: the songs a card app queues (a folder it fills, an m3u playlist,
a URL queue), the song it is told about, its timers that pause playback, and the track ends they wait for."""
import ctypes as C
import struct

import pytest

import faults
from conftest import O, Deques, Game, block, claim, fnv1a, high_halves, libc
from fuzz import hostile
from test_addon import LIBRARY, M3U_MAX, REC_NAME, REC_PATH, REC_TYPE, S_DONE, S_WAIT, App, Sl, Sm, World, ap, card, playing_source, scan, shelf, sm
from test_netupdate import JOB_INSTALL, JOB_REMOVE, SH_CANCELLED, SH_CARD, SH_NET, SH_OK, Sh  # test_netupdate.py keeps netupdate.c's App Store mirror
from test_tidal import Au, Queue, free_stubbed  # test_tidal.py keeps tidal.c's au mirror

LIST = b'/mnt/mmc/.app/q.m3u'
SONG = b'/mnt/mmc/Music/1.flac'


def m3u(fw, raw, world=None, entries=0):
    """m3u_songs over raw from entry `entries`: (sm.next, sm.want, sm.more)."""
    world = world or World(fw)
    world.files[LIST] = raw
    s = sm(fw)
    s.dir, s.next = LIST, entries
    fw.fn('addon__m3u_songs', C.c_void_p)()
    return s.next, s.want, s.more


def test_the_first_song_not_there_is_waited_for(fw):
    assert m3u(fw, b'#EXTM3U\n' + SONG + b'\n/mnt/mmc/Music/2.flac\n') == (0, SONG, 0)


def test_a_playlist_s_songs_go_in_a_list_made_as_stock_s_song_lists_are(fw):
    """m3u_songs makes its list as stock's own song lists are made (coverflow.c's _create_deque calls): libcstl's
    stSongInfo type, each list initialised (deque_init)."""
    deques, made, handles, inited = Deques(fw), [], [], []

    def create(name, *_):
        made.append(C.string_at(name))
        handles.append(deques.new())
        return handles[-1]
    fw.mock('fw__create_deque', create)
    fw.mock('fw_deque_init', lambda q, *_: inited.append(q & 0xffffffff) or 0)
    m3u(fw, SONG + b'\n')
    assert made == [b'stSongInfo'] and inited == handles


@pytest.mark.parametrize('raw,entry', [
    (b'\xef\xbb\xbf' + SONG, 0), (SONG + b'\r\n', 0), (b'\r\n\n#x\n' + SONG + b'\n', 0),
    (b'/tmp/off-card\n' + SONG, 1), (b'relative.flac\n' + SONG, 1), (b'/mnt/mmcx/a\n' + SONG, 1),
    (b'/mnt/mmc/../etc/passwd\n' + SONG, 1), (b'/mnt/mmc/a/..\n' + SONG, 1),
    (b'/mnt/mmc/' + b'a' * 512 + b'\n' + SONG, 1),     # too long to be a path here
])
def test_entries_passed_over_and_counted(fw, raw, entry):
    assert m3u(fw, raw) == (entry, SONG, 0)


def test_the_longest_path_is_still_waited_for(fw):
    long = b'/mnt/mmc/' + b'a' * 502
    assert m3u(fw, long + b'\n')[1] == long
    assert m3u(fw, long + b'a\n') == (1, b'', 0)


def test_counted_entries_are_not_looked_at_again(fw):
    assert m3u(fw, b'/mnt/mmc/one\n#note\n' + SONG, entries=1) == (1, SONG, 0)


def test_an_empty_list_ends(fw):
    assert m3u(fw, b'') == (0, b'', 0) and m3u(fw, b'#only comments\n') == (0, b'', 0)


def test_no_list_ends(fw):
    World(fw)
    sm(fw).dir = b'/mnt/mmc/none.m3u'
    fw.fn('addon__m3u_songs', C.c_void_p)()
    assert sm(fw).next == 0 and sm(fw).want == b''


class TestNoRoom(faults.NoRoom):
    """A playlist with no room for its text, and what its read leaves held: the firmware's calloc, realloc, strdup and
    free through faults.py's shim, failing the call the firmware makes today. m3u_songs reads the list into a buffer it
    frees; without one it has no lines."""
    def test_a_playlist_with_no_room_for_its_text_is_an_empty_one(self, fw):
        world = World(fw)
        failed = faults.failed(fw)
        faults.arm(fw, calloc_from=M3U_MAX // 2)  # the list's own buffer (M3U_MAX) and no other a read asks for
        assert m3u(fw, SONG + b'\n', world) == (0, b'', 0) and faults.failed(fw) == failed + 1
        faults.arm(fw)
        assert m3u(fw, SONG + b'\n', world) == (0, SONG, 0)

    def test_a_playlist_s_read_leaves_nothing_held(self, fw):
        world = World(fw)
        held = faults.held(fw)
        assert m3u(fw, SONG + b'\n', world) == (0, SONG, 0) and faults.held(fw) == held


def test_a_list_past_its_limit_drops_its_cut_last_line(fw):
    head = b'/tmp/x\n' * 100
    raw = head + b'#' * (M3U_MAX - len(head) - 1) + b'\n' + SONG + b'\n'
    assert m3u(fw, raw) == (100, b'', 0)


def test_a_list_past_its_limit_with_no_line_end_is_empty(fw):
    assert m3u(fw, b'/mnt/mmc/' + b'a' * M3U_MAX) == (0, b'', 0)


def test_a_list_of_exactly_the_limit_keeps_its_last_line(fw):
    tail = SONG
    assert m3u(fw, b'#' * (M3U_MAX - len(tail) - 1) + b'\n' + tail)[1] == SONG


def test_hostile_playlists(fw):
    world = World(fw)
    samples = [b'#EXTM3U\n\xef\xbb\xbf' + SONG + b'\r\n/tmp/x\n/mnt/mmc/../y\n#c\n']
    for raw in hostile(42, samples, 800, b'\n\r#/.\xef\xbb\xbf', 120, b'\n'):
        next_, want, _ = m3u(fw, raw, world)
        assert want == b'' or (want.startswith(b'/mnt/mmc/') and b'\n' not in want)
        world.lists.clear(), world.names.clear()


def test_m3u_wakes_for_a_batch_a_rewrite_or_the_song_it_wants(fw):
    world = World(fw, {LIST: b'x'}, now=500)
    world.mtime[LIST] = 100
    ready = fw.fn('addon__m3u_ready', C.c_int)
    s = sm(fw)
    s.dir, s.seen = LIST, 100
    assert ready() == 0
    s.more = 1
    assert ready() == 1
    s.more = 0
    s.want = SONG
    assert ready() == 0
    world.files[SONG] = b''
    assert ready() == 1
    s.want = b''
    world.mtime[LIST] = 101
    assert ready() == 1


class Songs:
    """Stock's song records (stSongInfo) with a name and a path both, as a folder's listing has them. On the Q2
    each is a 4-byte pointer; here P() reads 8, so REC_NAME's high half is REC_PATH's low half. A name below
    4 GB has a zero high half and a path at a multiple of 4 GB a zero low half: the names share a MAP_32BIT
    block, wherever the kernel finds room under 2 GB, each path has a page of its own in AddressSanitizer's high
    memory, at a high half of this file's (conftest.high_halves)."""
    PATHS = high_halves(0x100)

    def __init__(self):
        self.maps, self.records, self.keep, self.used = [], {}, [], 0
        self.names = libc.mmap(0, 0x10000, 3, 0x62, -1, 0)  # MAP_PRIVATE | MAP_ANONYMOUS | MAP_32BIT
        assert self.names and self.names < 1 << 32
        self.maps.append((self.names, 0x10000))

    def map(self, address, size):
        assert libc.mmap(address, size, 3, 0x100022, -1, 0) == address  # MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE
        self.maps.append((address, size))
        return address

    def free(self):
        munmap = libc.munmap
        munmap.argtypes = [C.c_void_p, C.c_size_t]
        for address, size in self.maps:
            munmap(address, size)

    def __call__(self, path):
        """The record of the song at path: the same one at each listing."""
        if path not in self.records:
            name = path.rsplit(b'/', 1)[-1]
            at, high = self.names + self.used, self.PATHS[len(self.records)]
            C.memmove(at, name + b'\0', len(name) + 1)
            self.used += len(name) + 1
            C.memmove(self.map(high << 32, 0x1000), path + b'\0', len(path) + 1)
            r = C.create_string_buffer(0x60)
            struct.pack_into('<Q', r, REC_NAME, at)
            struct.pack_into('<I', r, REC_PATH + 4, high)  # the path's high half; its low half is the name's, 0
            struct.pack_into('<i', r, REC_TYPE, 8)         # a song
            self.keep.append(r)
            self.records[path] = C.addressof(r)
            assert (string_at(self.records[path], REC_NAME), string_at(self.records[path], REC_PATH)) == (name, path)
        return self.records[path]


def string_at(record, offset):
    return C.string_at(C.c_uint64.from_address(record + offset).value)


@pytest.fixture
def songs():
    made = Songs()
    yield made
    made.free()


SESSION = b'/mnt/mmc/.foo/s1'
PLAYLIST = b'/mnt/mmc/.foo/queue.m3u'
M3U_BATCH = 32


def test_an_empty_queue_is_never_the_stream_session_s(fw):
    """stream_queue: a queue with no song is no session's."""
    deques = Deques(fw)
    s = fw.var('addon__sm', Sm)
    s.dir, s.m3u = b'/mnt/mmc/Stream', 0
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = deques.new()
    assert fw.fn('addon__stream_queue', C.c_void_p)() is None


class Stream:
    """Stream mode end to end: card apps whose .play names a folder (or playlist) they fill; stock's listing of a
    folder (toolsLoadDirectory); Now Playing loading into stock's queue what play_folder hands it, which
    playback_loads counts, as playback_groups does; and the UI loop's passes, addon_poll and then its timers."""
    def __init__(self, fw, mcl, songs, left=b'', **apps):
        self.fw, self.mcl, self.songs = fw, mcl, songs
        self.world = card(fw, **(apps or {'foo': b'name=Foo\n'}))
        if left:  # foo's .play, kept in /tmp from before demo started
            self.play(left)
        scan(fw)
        for i in range(ap(fw).n):  # each started, its loop running
            ap(fw).a[i].launched = 1
            self.world.files[ap(fw).a[i].pid] = b'1'
        self.deques = Deques(fw)
        self.queue, self.pool, self.cells = self.deques.new(), self.deques.new(), []
        fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = self.queue
        C.c_uint.from_address(O['MCL_POOL']).value = self.pool  # stock's shuffle pool, which an add grows
        fw.mock('fw__deque_push_back', self.push)
        self.loaded = fw.var('playback_loads', C.c_uint)
        self.listings, self.timers, self.loads, self.windows, self.ids = {}, {}, [], set(), 0
        fw.mock('toolsLoadDirectory', self.listing)
        fw.mock('timer_add', self.timer_add)
        fw.mock('timer_remove', lambda t, *_: self.timers.pop(t, None))
        fw.mock('navigator_to_with_context', self.navigate)
        fw.mock('navigator_window_is_exist', lambda name, *_: C.string_at(name) in self.windows)

    def push(self, q, value, *_):
        if q & 0xffffffff == self.pool:  # a deque of ints: deque_at gives an element's address
            self.cells.append(C.c_int(value))
            value = C.addressof(self.cells[-1])
        self.deques[q].append(value)

    def listing(self, path, *_):
        rows = [self.songs(p) for p in self.listings.get(C.string_at(path), [])]
        self.deques[self.fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value][:] = rows
        return len(rows)

    def timer_add(self, fn, *_):
        self.ids += 1
        self.timers[self.ids] = fn
        return self.ids

    def navigate(self, name, ctx, *_):
        if C.string_at(name) == b'playing_page':  # Now Playing copies the queue it is handed, at once
            self.deques[self.queue][:] = self.deques[C.c_void_p.from_address(ctx).value]
            self.mcl.pos = C.c_int.from_address(ctx + 8).value
            self.loaded.value += 1
            self.loads.append((C.c_int.from_address(ctx + 12).value, self.fw.var('press_natural', C.c_int).value))

    def land(self, *paths):
        """Songs downloaded: on the card, in their folder's listing, its mtime moved on."""
        for path in paths:
            folder, name = path.rsplit(b'/', 1)
            self.world.files[path] = b''
            self.world.dirs.setdefault(folder, []).append(name)
            self.listings.setdefault(folder, []).append(path)
            self.world.mtime[folder] = self.world.mtime.get(folder, 1) + 1

    def play(self, raw, app=b'foo'):
        self.world.files[b'/tmp/q2-%s.play' % app] = raw

    def poll(self):
        self.world.ms += 500
        self.fw.fn('addon_poll', None)()

    def fire(self):
        due, self.timers = self.timers, {}
        for fn in due.values():
            C.CFUNCTYPE(C.c_int, C.c_void_p)(fn)(None)

    def step(self):
        """A UI loop pass: the poll, then the timers it set."""
        self.poll()
        self.fire()

    def queued(self):
        return [string_at(r, REC_PATH) for r in self.deques[self.queue]]

    def playing(self, app=b'foo'):
        return self.world.files.get(b'/tmp/q2-%s.playing' % app)


def started(fw, mcl, songs, first=SESSION + b'/01 - One [1].flac'):
    """A folder session playing its first song."""
    s = Stream(fw, mcl, songs)
    s.land(first)
    s.play(b'1 ' + SESSION + b'\n')
    s.step()
    s.step()
    assert s.queued() == [first]
    return s


def test_a_stream_session_plays_its_folder_as_it_fills(fw, mcl, songs):
    s = Stream(fw, mcl, songs)
    s.world.dirs[SESSION] = []
    s.play(b'1 ' + SESSION + b'\n')
    s.step()
    assert s.loads == [] and s.queued() == []  # its folder empty: it waits
    first = SESSION + b'/01 - One [1].flac'
    s.land(first)
    s.step()
    # played from its first song, Now Playing opening as for a press, but no press stamped (nobody pressed)
    assert s.loads == [(LIBRARY, 1)] and s.queued() == [first] and fw.var('press_natural', C.c_int).value == 0
    s.step()
    assert s.playing() == first + b'\n' and (b'/tmp/q2-stream.tmp', b'/tmp/q2-foo.playing') in s.world.of('rename')
    later = [SESSION + b'/02 - Two [2].flac', SESSION + b'/03 - Three [3].flac']
    s.land(*reversed(later))  # downloaded in any order: they play in their names'
    s.step()
    assert s.queued() == [first, *later] and len(s.loads) == 1  # joined its end, as Add to Queue adds them
    renames = len(s.world.of('rename'))
    s.step()
    assert len(s.world.of('rename')) == renames  # the same song playing: .playing left as it is
    mcl.pos = 1
    s.step()
    assert s.playing() == later[0] + b'\n'
    last = SESSION + b'/04 - Four [4].flac'
    s.land(last)  # a later download: after the rest, once
    s.step()
    assert s.queued() == [first, *later, last]
    renames = len(s.world.of('rename'))
    mcl.pos = 4  # past the queue's last row: nothing more to tell
    s.step()
    assert len(s.world.of('rename')) == renames and s.playing() == later[0] + b'\n' and s.queued() == [first, *later, last]


def test_downloads_in_progress_and_hidden_files_list_nothing(fw, mcl, songs):
    s = started(fw, mcl, songs)
    listed = len(fw.calls('toolsLoadDirectory'))
    for name in (b'02 - Two [2].flac.part', b'02 - Two [2].tmp', b'.nomedia'):
        s.world.dirs[SESSION].append(name)
        s.world.mtime[SESSION] += 1
        s.step()
    assert len(fw.calls('toolsLoadDirectory')) == listed and len(s.queued()) == 1


def test_a_song_landing_after_the_app_deleted_every_one_queued_still_joins(fw, mcl, songs):
    """The app deletes the songs long played (it fetches only a few ahead of .playing): with every song queued so far
    gone from the folder, the next to land is still named after the last one queued, and joins the queue's end."""
    s = started(fw, mcl, songs)
    first, later = SESSION + b'/01 - One [1].flac', SESSION + b'/02 - Two [2].flac'
    del s.world.files[first]
    s.world.dirs[SESSION].remove(b'01 - One [1].flac')
    s.listings[SESSION].remove(first)
    s.land(later)
    s.step()
    assert s.queued() == [first, later]


PLAY_READ = 192 - 2  # stream_poll's raw[192] less state_read's leading newline and NUL: .play's bytes read


@pytest.mark.parametrize('raw', [
    b'1 /tmp/s1\n', b'1 /mnt/mmc/Music\n', b'1 /mnt/mmc/.foo/../Music\n', b'1 /mnt/mmcx/.foo\n', b'1' + SESSION + b'\n',
    b'1 /tmp/queue.m3u\n', b'1 /mnt/mmcx/queue.m3u\n',  # a playlist off the card, and one beside it
    b'1 /mnt/mmc/.foo/' + b'a' * 160 + b'\n',  # longer than the session's folder can hold
    b'1 /mnt/mmc/.foo/' + b'b' * 180 + b'\n',  # longer than its read of .play, and than the folder
    # the read ends exactly where the session's folder name does: whole in sm.dir, but .play names s12
    b'1' * (PLAY_READ - 1 - len(SESSION)) + b' ' + SESSION + b'2\n',
])
def test_a_play_file_naming_no_hidden_card_folder_plays_nothing(fw, mcl, songs, raw):
    s = Stream(fw, mcl, songs)
    named = raw.partition(b' ')[2].rstrip(b'\n') or SESSION
    read = raw[:PLAY_READ].partition(b' ')[2].rstrip(b'\n')  # what the read of .play holds of it
    if named.endswith(b'.m3u'):
        s.world.files[named] = SESSION + b'/01.flac\n'
        s.land(SESSION + b'/01.flac')
    else:
        s.land(*{p + b'/01.flac' for p in (named[:159], read, named) if p})  # nor what a cut path names
    s.play(raw)
    s.step()
    s.step()
    assert s.loads == [] and s.queued() == [] and not fw.calls('toolsLoadDirectory')


def test_a_play_file_one_byte_short_of_its_read_is_whole_and_plays(fw, mcl, songs):
    s = Stream(fw, mcl, songs)
    raw = b'1' * (PLAY_READ - 3 - len(SESSION)) + b' ' + SESSION + b'\n'
    assert len(raw) == PLAY_READ - 1
    s.land(SESSION + b'/01.flac')
    s.play(raw)
    s.step()
    assert s.loads == [(LIBRARY, 1)] and s.queued() == [SESSION + b'/01.flac']


def test_a_folder_named_by_159_bytes_plays(fw, mcl, songs):
    """The session's folder holds 159 bytes and its NUL: a folder named that long plays."""
    s = Stream(fw, mcl, songs)
    folder = b'/mnt/mmc/.foo/' + b'd' * 145
    assert len(folder) == 159
    s.land(folder + b'/01.flac')
    s.play(b'1 ' + folder + b'\n')
    s.step()
    s.step()
    assert s.loads == [(LIBRARY, 1)]


def test_a_session_is_left_once_something_else_plays(fw, mcl, songs):
    s = started(fw, mcl, songs)
    first = s.queued()[0]
    s.step()
    other = SESSION + b'2/x.flac'  # a folder whose name only starts with the session's
    s.deques[s.queue][:] = [songs(other)]
    s.step()
    s.land(SESSION + b'/02.flac')
    s.step()
    assert s.queued() == [other] and s.playing() == first + b'\n'


def test_a_library_scan_puts_the_first_song_off_until_its_window_closes(fw, mcl, songs):
    s = Stream(fw, mcl, songs)
    s.land(SESSION + b'/01.flac')
    s.play(b'1 ' + SESSION + b'\n')
    s.windows.add(b'updatemusic_dialog')  # a scan, whose thread fills the deque a folder's listing does
    s.step()
    s.step()
    assert s.loads == [] and not fw.calls('toolsLoadDirectory') and not fw.calls('timer_add')
    assert not [a for _, a in fw.calls('fw_opendir') if C.string_at(a[0]) == SESSION]  # not even looked at
    s.windows.clear()
    s.step()
    assert len(s.loads) == 1


@pytest.mark.parametrize('window', [b'updatemusic_page', b'updatemusic_dialog'])
def test_a_scan_starting_before_the_first_song_plays_puts_it_off(fw, mcl, songs, window):
    s = Stream(fw, mcl, songs)
    s.land(SESSION + b'/01.flac')
    s.play(b'1 ' + SESSION + b'\n')
    s.poll()  # its song seen: a timer to play it
    s.windows.add(window)
    s.fire()
    assert s.loads == [] and not fw.calls('toolsLoadDirectory')
    s.step()
    assert s.loads == []
    s.windows.clear()
    s.step()
    assert len(s.loads) == 1


def test_a_scan_s_thread_running_with_no_window_up_puts_the_first_song_off_too(fw, mcl, songs):
    """scanning() is stock's scan thread as well as its windows: a scan with no window up yet puts the session off."""
    s = Stream(fw, mcl, songs)
    s.land(SESSION + b'/01.flac')
    s.play(b'1 ' + SESSION + b'\n')
    claim(O['SCAN_THREAD'])
    claim(O['SCAN_DONE'])
    saved = C.string_at(O['SCAN_THREAD'], 4), C.string_at(O['SCAN_DONE'], 4)
    C.c_int.from_address(O['SCAN_THREAD']).value, C.c_int.from_address(O['SCAN_DONE']).value = 1, 0
    try:
        s.step()
        s.step()
        assert s.loads == [] and not fw.calls('toolsLoadDirectory') and not fw.calls('timer_add')
    finally:
        C.memmove(O['SCAN_THREAD'], saved[0], 4)
        C.memmove(O['SCAN_DONE'], saved[1], 4)
    s.step()
    assert len(s.loads) == 1


@pytest.mark.parametrize('kind', ['folder', 'playlist'])
def test_songs_landing_during_a_scan_join_after_it(fw, mcl, songs, kind):
    """No folder is listed while the scan's window is up, for a folder session or a playlist's."""
    if kind == 'folder':
        s, later = started(fw, mcl, songs), SESSION + b'/02.flac'
    else:
        s, later = playlist(fw, mcl, songs, A, B), B
        s.land(A)
        s.play(b'1 ' + PLAYLIST + b'\n')
        s.step()
        s.step()
    listed = len(fw.calls('toolsLoadDirectory'))
    s.windows.add(b'updatemusic_dialog')
    s.land(later)
    s.step()
    assert len(s.queued()) == 1 and len(fw.calls('toolsLoadDirectory')) == listed
    s.windows.clear()
    s.step()
    assert s.queued()[1:] == [later]


@pytest.mark.parametrize('kind', ['folder', 'playlist'])
def test_every_list_a_session_makes_is_destroyed(fw, mcl, songs, kind):
    """Stock's queue copies what it is handed: a folder's listing and the songs to play or add are destroyed in the
    pass that made them, the start's too."""
    s = playlist(fw, mcl, songs, A, B) if kind == 'playlist' else Stream(fw, mcl, songs)
    first, second = (A, B) if kind == 'playlist' else (SESSION + b'/01.flac', SESSION + b'/02.flac')
    s.land(first)
    s.play(b'1 ' + (PLAYLIST if kind == 'playlist' else SESSION) + b'\n')
    lists = len(s.deques.lists)
    s.step()
    s.step()
    assert s.queued() == [first] and len(s.deques.lists) == lists
    s.land(second)
    s.step()
    s.step()
    assert s.queued() == [first, second] and len(s.deques.lists) == lists


def test_every_folder_a_session_lists_is_closed(fw, mcl, songs):
    s = started(fw, mcl, songs)
    s.land(SESSION + b'/02 - Two [2].flac')
    s.step()
    assert len(fw.calls('fw_closedir')) == len(s.world.lists) > 0


def test_a_session_waiting_on_an_empty_folder_lists_and_arms_nothing(fw, mcl, songs):
    """With nothing new in its folder a waiting session sets no timer and lists nothing: it looks again next pass."""
    s = Stream(fw, mcl, songs)
    s.world.dirs[SESSION] = []
    s.play(b'1 ' + SESSION + b'\n')
    for _ in range(3):
        s.step()
    assert not fw.calls('toolsLoadDirectory') and not fw.calls('timer_add')


def test_another_apps_play_file_left_in_tmp_never_takes_the_queue_back(fw, mcl, songs):
    s = Stream(fw, mcl, songs, foo=b'name=Foo\n', bar=b'name=Bar\n')
    one, two = b'/mnt/mmc/.foo/s/01.flac', b'/mnt/mmc/.bar/s/01.flac'
    s.land(one, two)
    s.play(b'1 /mnt/mmc/.foo/s\n', b'foo')
    s.step()
    s.play(b'1 /mnt/mmc/.bar/s\n', b'bar')
    s.step()
    assert s.queued() == [two] and len(s.loads) == 2
    s.land(b'/mnt/mmc/.foo/s/02.flac', b'/mnt/mmc/.bar/s/02.flac')
    s.step()
    s.step()
    assert s.queued() == [two, b'/mnt/mmc/.bar/s/02.flac'] and len(s.loads) == 2
    assert s.playing(b'bar') == two + b'\n' and s.playing(b'foo') == one + b'\n'  # each told its own session's song alone
    s.play(b'2 /mnt/mmc/.foo/s\n', b'foo')  # a new session of its own does
    s.step()
    assert s.queued() == [one, b'/mnt/mmc/.foo/s/02.flac'] and len(s.loads) == 3


def test_a_play_file_left_from_before_q2_pod_started_is_not_played_again(fw, mcl, songs):
    s = Stream(fw, mcl, songs, left=b'1 ' + SESSION + b'\n')  # a crash, or back from Rockbox, /tmp kept
    s.land(SESSION + b'/01.flac')
    s.step()
    s.step()
    assert s.loads == [] and s.queued() == [] and not fw.calls('toolsLoadDirectory')
    scan(fw)  # a rescan (the card mounted, USB storage, the App Store) doesn't make it new
    s.step()
    assert s.loads == [] and s.playing() is None
    s.play(b'2 ' + SESSION + b'\n')  # the app's next session plays
    s.step()
    assert s.loads == [(LIBRARY, 1)] and s.queued() == [SESSION + b'/01.flac']


def test_a_play_file_an_app_leaves_when_it_stops_keeps_its_queue_followed(fw, mcl, songs):
    s = started(fw, mcl, songs)
    app = ap(fw).a[0]
    app.launched = 0  # it stopped, its .play left in place
    del s.world.files[app.pid]
    s.land(SESSION + b'/02.flac')
    s.step()
    scan(fw)
    app.launched = 1  # started again
    s.world.files[app.pid] = b'1'
    s.step()
    s.step()
    assert len(s.loads) == 1 and s.queued() == [SESSION + b'/01 - One [1].flac', SESSION + b'/02.flac']
    mcl.pos = 1
    s.step()
    assert s.playing() == SESSION + b'/02.flac\n'


def test_a_play_file_gone_and_written_again_is_the_same_session(fw, mcl, songs):
    """A session is its .play's text: the file removed and written back the same starts nothing again, and the
    session's songs go on landing in its queue."""
    s = started(fw, mcl, songs)
    first = SESSION + b'/01 - One [1].flac'
    del s.world.files[b'/tmp/q2-foo.play']
    s.step()
    s.play(b'1 ' + SESSION + b'\n')
    s.step()
    s.step()
    assert len(s.loads) == 1 and s.queued() == [first]
    s.land(SESSION + b'/02.flac')
    s.step()
    assert s.queued() == [first, SESSION + b'/02.flac'] and len(s.loads) == 1


def test_a_play_file_whose_bytes_hash_to_zero_is_a_new_session(fw, mcl, songs):
    """A slot keeps its app's .play hashed and ORed with 1, so that 0 is only "none seen": a .play whose bytes, with
    state_read's leading newline, hash to 0 starts a session as any other does."""
    s = Stream(fw, mcl, songs)
    first = SESSION + b'/01 - One [1].flac'
    s.land(first)
    play = b'304131978487 ' + SESSION + b'\n'
    assert fnv1a(b'\n' + play) == 0
    s.play(play)
    s.step()
    assert s.queued() == [first]


def test_a_new_seq_for_the_same_folder_starts_again_and_tells_its_song(fw, mcl, songs):
    """A new seq is a new session, its .playing told again from nothing, though the folder and song are the same."""
    s = started(fw, mcl, songs)
    first = SESSION + b'/01 - One [1].flac'
    s.step()
    assert s.playing() == first + b'\n'
    del s.world.files[b'/tmp/q2-foo.playing']  # the app took it
    s.play(b'2 ' + SESSION + b'\n')
    s.step()
    s.step()
    assert len(s.loads) == 2 and s.playing() == first + b'\n'


def test_a_folder_session_s_first_song_plays_after_a_load_of_the_user_s(fw, mcl, songs):
    """Only a playlist session ends at a queue the user plays before its first song: a folder session's plays."""
    s = Stream(fw, mcl, songs)
    s.world.dirs[SESSION] = []
    s.play(b'1 ' + SESSION + b'\n')
    s.step()
    s.loaded.value += 1  # the user played an album meanwhile
    s.land(SESSION + b'/01.flac')
    s.step()
    assert s.loads == [(LIBRARY, 1)]


def playlist(fw, mcl, songs, *entries):
    s = Stream(fw, mcl, songs)
    s.world.files[PLAYLIST] = b'#EXTM3U\n' + b''.join(e + b'\n' for e in entries)
    return s


A, B, C3 = b'/mnt/mmc/.foo/A/1.flac', b'/mnt/mmc/.foo/B/2.flac', b'/mnt/mmc/.foo/A/3.flac'


def test_a_playlist_session_queues_its_songs_in_its_order_as_they_land(fw, mcl, songs):
    s = playlist(fw, mcl, songs, A, B, C3)
    s.loaded.value = 5  # queues the user played before the app asked: the session counts from its own asking
    s.land(A)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    assert s.queued() == [A] and s.loads == [(LIBRARY, 1)]  # what is there, up to the first song that isn't
    s.step()
    assert s.queued() == [A] and s.playing() == A + b'\n'
    s.land(C3, B)
    s.step()
    assert s.queued() == [A, B, C3] and len(s.loads) == 1  # its order, not the folders'


def test_a_playlist_anywhere_on_the_card_plays_whatever_its_extensions_case(fw, mcl, songs):
    s = Stream(fw, mcl, songs)
    listed = b'/mnt/mmc/Playlists/Mix.M3U'  # not in an app's hidden folder: a playlist may be any card file
    s.world.files[listed] = A + b'\n'
    s.land(A)
    s.play(b'1 ' + listed + b'\n')
    s.step()
    assert s.loads == [(LIBRARY, 1)] and s.queued() == [A]


def test_a_playlist_rewritten_past_its_entries_so_far_adds_the_new_ones(fw, mcl, songs):
    s = playlist(fw, mcl, songs, A)
    s.land(A, B)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    s.world.files[PLAYLIST] += B + b'\n'
    s.world.mtime[PLAYLIST] = 2
    s.step()
    assert s.queued() == [A, B]


def test_a_second_playlist_session_starts_at_its_own_first_entry(fw, mcl, songs):
    s = playlist(fw, mcl, songs, A, B)
    s.land(A, B, C3)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    assert s.queued() == [A, B]
    other = b'/mnt/mmc/.foo/other.m3u'
    s.world.files[other] = C3 + b'\n' + A + b'\n'
    s.play(b'2 ' + other + b'\n')
    s.step()
    s.step()
    assert s.queued() == [C3, A]  # none of the first one's count of entries passed over
    assert s.playing() == C3 + b'\n'


def test_a_playing_playlist_waiting_for_its_next_song_is_not_read_again(fw, mcl, songs):
    """m3u_ready: a playlist already played from is read again only for a batch, a rewrite or the song it waits for."""
    s = playlist(fw, mcl, songs, A, B, C3)
    s.land(A, B)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    s.step()
    assert s.queued() == [A, B]
    opened = list(s.world.names.values()).count(PLAYLIST)
    for _ in range(3):
        s.step()
    assert list(s.world.names.values()).count(PLAYLIST) == opened


def test_a_session_whose_queue_lost_its_first_song_is_left(fw, mcl, songs):
    """A playlist session follows the queue it made while that queue's first song is its own: with it removed in
    place (no load), the session is left and adds nothing more."""
    s = playlist(fw, mcl, songs, A, B, C3)
    s.land(A, B)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    s.step()
    mcl.pos = 1
    s.step()
    s.deques[s.queue][:] = [songs(B)]  # A removed in place: no load
    mcl.pos = 0
    s.step()
    s.land(C3)
    s.step()
    assert s.queued() == [B]


@pytest.mark.parametrize('size, plays', [(511, 1), (512, 0)])
def test_the_longest_path_a_playlist_can_name_is_told_whole(fw, mcl, songs, size, plays):
    """An entry of 512 bytes or more is passed over as too long to be a path here; one of 511 plays, and is told whole."""
    folder = b'/mnt/mmc/.foo/' + b'd' * 200 + b'/' + b'e' * 200
    first = folder + b'/' + b'a' * (size - len(folder) - 6) + b'.flac'
    s = playlist(fw, mcl, songs, first)
    s.land(first)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    s.step()
    assert len(first) == size and s.queued() == [first] * plays and s.playing() == (first + b'\n' if plays else None)


@pytest.mark.parametrize('size, told', [(Sm.playing.size - 1, True), (Sm.playing.size, False)])  # the longest that fits, and a byte more
def test_a_song_in_a_session_s_queue_is_told_only_when_its_path_fits(fw, mcl, songs, size, told):
    """A song the user added from Library may have a longer path than a session's own: long names of three bytes a
    letter. One that fits sm.playing is told whole; a longer one is no use to the app cut, so it is not told and the
    file keeps the song before."""
    s = started(fw, mcl, songs)
    first = s.queued()[0]
    folder = b'/mnt/mmc/Music/' + 'あ'.encode() * 60 + b'/' + 'い'.encode() * 60
    added = folder + b'/' + 'う'.encode() * 40 + b'a' * (size - len(folder) - 126) + b'.flac'
    s.deques[s.queue].append(songs(added))
    mcl.pos = 1
    s.step()
    assert len(added) == size and s.playing() == (added if told else first) + b'\n'


def test_a_long_playlist_lists_a_batch_of_folders_a_pass(fw, mcl, songs):
    paths = [b'/mnt/mmc/.foo/%02d/x.flac' % i for i in range(M3U_BATCH + 8)]
    s = playlist(fw, mcl, songs, *paths)
    s.land(*paths)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    assert s.queued() == paths[:M3U_BATCH] and len(fw.calls('toolsLoadDirectory')) == M3U_BATCH
    s.step()
    assert s.queued() == paths and len(s.loads) == 1


def test_a_playlist_lists_a_folder_once_for_its_entries_in_a_row_and_lets_each_listing_go(fw, mcl, songs):
    """m3u_songs lists each song's folder unless the song before it was in the same one, and destroys a listing as it
    moves to the next folder's."""
    s = playlist(fw, mcl, songs, A, C3, B)  # A's folder twice in a row, then B's
    s.land(A, C3, B)
    lists = len(s.deques.lists)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    s.step()
    assert s.queued() == [A, C3, B] and len(fw.calls('toolsLoadDirectory')) == 2 and len(s.deques.lists) == lists


def test_a_playlist_entry_stock_lists_no_song_of_is_passed_over(fw, mcl, songs):
    notes = b'/mnt/mmc/.foo/C/notes.txt'
    s = playlist(fw, mcl, songs, A, notes, B)
    s.land(A, B)
    s.world.files[notes] = b''  # on the card, no song in its folder's listing
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    assert s.queued() == [A, B]


def test_a_song_missing_from_the_listing_an_earlier_entry_took_is_listed_again(fw, mcl, songs):
    s = playlist(fw, mcl, songs, A, C3)
    s.land(A)
    s.world.files[C3] = b''  # there by its access(), not yet in the listing taken for A
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    assert s.queued() == [A]
    s.listings[b'/mnt/mmc/.foo/A'].append(C3)
    s.step()
    assert s.queued() == [A, C3]


@pytest.mark.parametrize('timer', [0, 1])
def test_a_queue_the_user_plays_before_a_playlists_first_song_ends_its_session(fw, mcl, songs, timer):
    s = playlist(fw, mcl, songs, A)
    s.play(b'1 ' + PLAYLIST + b'\n')
    if timer:  # its first song there, its timer set, and the user's play before it fires
        s.land(A)
        s.poll()
        s.loaded.value += 1
        s.fire()
    else:
        s.step()
        s.loaded.value += 1
        s.step()
        s.land(A)
    s.step()
    s.step()
    assert s.loads == [] and sm(fw).state == S_DONE


def test_the_users_own_play_of_the_same_song_ends_a_playlist_session(fw, mcl, songs):
    s = playlist(fw, mcl, songs, A, B)
    s.land(A)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    s.loaded.value += 1  # the same album played from Library: its queue starts with the same song
    s.land(B)
    s.step()
    assert s.queued() == [A] and sm(fw).state == S_DONE


def test_the_user_s_play_ends_a_waiting_playlist_session_at_the_next_pass(fw, mcl, songs):
    """Not only at the start its first song would ask for: the session ends on the user's play without waiting for
    its first song, and stops looking for it."""
    s = playlist(fw, mcl, songs, A)
    looked, access = [], s.world.access
    fw.mock('fw_access', lambda p, *a: looked.append(C.string_at(p)) or access(p, *a))
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()  # its first song not there yet: it waits, looking for it
    assert A in looked
    s.loaded.value += 1
    s.poll()
    del looked[:]
    s.poll()
    assert sm(fw).state == S_DONE and A not in looked


def test_a_playlist_pass_with_nothing_new_leaves_the_queue_and_its_gapless_preload_alone(fw, mcl, songs):
    """The app names its next song before it has it: nothing to add is no insert, so the track stock has open for
    a gapless change stays open."""
    s = playlist(fw, mcl, songs, A)
    s.land(A)
    s.play(b'1 ' + PLAYLIST + b'\n')
    s.step()
    s.step()
    mcl.preload, mcl.fd = 1, 7  # a track stock has open for a gapless change
    s.world.files[PLAYLIST] += C3 + b'\n'
    s.world.mtime[PLAYLIST] = 2
    s.step()
    assert s.queued() == [A] and mcl.preload == 1


def sl(fw):
    return fw.var('addon__sl', Sl)


class Sleep:
    def __init__(self, fw, now=1000000):
        self.world = World(fw, now=now)
        self.fw = fw
        fw.mock('mclGetPlayStatus', lambda *_: 2)
        for i, name in enumerate((b'foo', b'bar')):
            ap(fw).a[i].id = name
        ap(fw).n = 2
        self.boot = 5000

        def clock(which, ts, *_):
            assert which == 7
            t = C.cast(ts, C.POINTER(C.c_long))
            t[0], t[1] = self.boot, 0
        fw.mock('fw_clock_gettime', clock)

    def read(self, raw, slot=0):
        name = b'/tmp/q2-%s.sleep' % ap(self.fw).a[slot].id
        if raw is None:
            self.world.files.pop(name, None)
        else:
            self.world.files[name] = raw
        self.fw.fn('addon__sleep_read', None, C.POINTER(App))(C.pointer(ap(self.fw).a[slot]))

    def paused(self):
        return len(self.fw.calls('player_play_pause'))


@pytest.mark.parametrize('end', [b'\n', b'\r\n'], ids=['LF', 'CRLF'])
def test_a_timer_runs_on_the_boot_clock(fw, end):
    s = Sleep(fw)
    s.read(b'until %d' % (s.world.now + 600) + end)
    assert sl(fw).at == s.boot + 600 and sl(fw).owner == 1 and s.paused() == 0


def test_the_furthest_timer_allowed_and_one_past_it(fw):
    s = Sleep(fw)
    week = 7 * 24 * 3600
    s.read(b'until %d' % (s.world.now + week))
    assert sl(fw).at == s.boot + week
    s.read(b'until %d' % (s.world.now + week + 1))
    assert sl(fw).at == 0 and sl(fw).owner == 0 and (b'/tmp/q2-foo.sleep',) in s.world.of('unlink')


@pytest.mark.parametrize('raw', [b'until ', b'until x', b'until 12x', b'until 1 2', b'until 123456789012', b'whatever', b'untilx 5',
                                 b'xxxxx 1000600', b'until 18446744073710552216'])
@pytest.mark.parametrize('now', [1000000, 30])
def test_a_request_this_app_cant_mean_is_dropped(fw, raw, now):
    """With the clock at 1000000, 1000600 is ten minutes on, a time until would take: behind another word of its
    length it is none. The last is that time and 2^64: twenty digits, past the eleven a time may have, so it is no
    time, not that time wrapped. With the clock unset, thirty seconds past 1970, a time of 0 would be half a minute
    late, which still pauses: "until" with no time is none there too."""
    s = Sleep(fw, now=now)
    s.read(raw)
    assert sl(fw).at == 0 and sl(fw).owner == 0 and s.paused() == 0
    assert s.world.of('unlink') == [(b'/tmp/q2-foo.sleep',)]


@pytest.mark.parametrize('digits, taken', [(11, 1), (12, 0)])
def test_a_time_s_leading_zeros_count_among_its_eleven_digits(fw, digits, taken):
    """Ten minutes on, padded with zeros: eleven digits are still a time, twelve are more than a time may have, though
    their value is the same."""
    s = Sleep(fw)
    s.read(b'until %0*d' % (digits, s.world.now + 600))
    assert sl(fw).at == (s.boot + 600) * taken and sl(fw).owner == taken


@pytest.mark.parametrize('ago, paused', [(59, 1), (60, 0)], ids=['just_past_pauses_at_once', 'stale_is_let_go'])
def test_a_time_a_minute_back_pauses_only_just_past(fw, ago, paused):
    s = Sleep(fw)
    s.read(b'until %d' % (s.world.now - ago))
    assert s.paused() == paused and sl(fw).owner == 0
    check(fw)  # the pass after: done with, not paused again
    assert s.paused() == paused


def test_the_same_file_read_again_changes_nothing(fw):
    s = Sleep(fw)
    s.read(b'until %d' % (s.world.now + 600))
    s.boot += 300
    s.read(b'until %d' % (s.world.now + 600))
    assert sl(fw).at == 5600


def test_a_request_whose_bytes_hash_to_zero_is_new_each_time(fw):
    """A slot keeps its last read as the request's hash ORed with 1, 0 for no file: a request whose bytes, with
    state_read's leading newline, hash to 0 is taken, and again once its timer has ended."""
    when = 986582905
    raw = b'until 0%d\r\n' % when  # ten minutes on, with a leading zero and a CRLF
    assert fnv1a(b'\n' + raw) == 0
    s = Sleep(fw, now=when - 600)
    s.read(raw)
    assert sl(fw).at == s.boot + 600
    s.boot += 600
    s.world.now += 600
    check(fw)
    assert s.paused() == 1 and sl(fw).owner == 0
    s.read(raw)  # written again, its time come: it pauses at once
    assert s.paused() == 2


def test_removing_the_file_cancels_it(fw):
    s = Sleep(fw)
    s.read(b'until %d' % (s.world.now + 600))
    s.read(None)
    assert sl(fw).at == 0 and sl(fw).owner == 0 and s.world.of('unlink') == []


@pytest.mark.parametrize('slot, removed', [(1, [(b'/tmp/q2-foo.sleep',)]), (0, [])], ids=['another app', 'the same app'])
def test_a_new_timer_replaces_the_old_another_apps_file_removed(fw, slot, removed):
    """One timer, the latest asked. The same app asking again moves it and keeps the file it has just written."""
    s = Sleep(fw)
    s.read(b'until %d' % (s.world.now + 600))
    s.read(b'until %d' % (s.world.now + 900), slot=slot)
    assert sl(fw).owner == slot + 1 and sl(fw).at == s.boot + 900 and s.world.of('unlink') == removed


def test_a_timer_changed_to_the_track_s_end_forgets_its_time(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl, total=2000)
    s.read(b'until %d' % (s.world.now + 600))
    s.read(b'end')
    s.boot += 601
    t.at(900)
    assert s.paused() == 0
    t.ends()
    assert s.paused() == 1


def test_a_timer_set_for_the_track_s_end_counts_no_track_that_ended_before(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl)
    t.ends()
    t.ends()
    s.read(b'end')
    t.at(50)
    t.at(5, pos=9)  # another track picked
    assert s.paused() == 0 and sl(fw).end == 1
    t.ends()
    assert s.paused() == 1


@pytest.mark.parametrize('raw, shift', [(b'until %dx', 1), (b'until %d 2', 1), (b'until %d\r', 1), (b'until %d:', 10)])
def test_a_time_still_to_come_with_anything_after_it_is_dropped(fw, raw, shift):
    """The shift-1 rows (x, space) are ten minutes ahead, so only the trailing character can drop them. The shift-10
    ':' row is a time long past that pins the digit bound: ':' read as a digit would land 10 s ahead and be taken."""
    s = Sleep(fw)  # shift: the time asked is (now + 600) // shift; 10 makes the ':' row's number a tenth of that
    s.read(raw % ((s.world.now + 600) // shift))
    assert sl(fw).at == 0 and sl(fw).owner == 0 and s.paused() == 0
    assert s.world.of('unlink') == [(b'/tmp/q2-foo.sleep',)]


def test_an_app_removing_a_file_that_isnt_the_timer_leaves_it(fw):
    s = Sleep(fw)
    s.read(b'until %d' % (s.world.now + 600), slot=1)
    s.read(None, slot=0)
    assert sl(fw).owner == 2


def test_hostile_sleep_files(fw):
    s = Sleep(fw)
    for raw in hostile(43, [b'until 1000600\n', b'until 99999999999'], 800, b' 0159\n', 120, b'\n'):
        if raw.startswith(b'end'):  # reads the stock queue's position, at its address on the Q2
            continue
        s.read(raw)
        assert sl(fw).at == 0 or sl(fw).at <= s.boot + 7 * 24 * 3600


def check(fw):
    fw.fn('addon__sleep_check', None)()


def test_a_timer_due_pauses_and_ends(fw):
    s = Sleep(fw)
    s.read(b'until %d' % (s.world.now + 600))
    s.boot += 599
    check(fw)
    assert s.paused() == 0 and sl(fw).owner == 1
    s.boot += 1
    check(fw)
    assert s.paused() == 1 and sl(fw).at == 0 and s.world.of('unlink') == [(b'/tmp/q2-foo.sleep',)]


def test_a_timer_slept_through_is_let_go(fw):
    s = Sleep(fw)
    s.read(b'until %d' % (s.world.now + 600))
    s.boot += 660
    check(fw)
    assert s.paused() == 0 and sl(fw).at == 0 and sl(fw).owner == 0


class Track:
    """The local player's track, as sleep's "end" sees it: its place in stock's queue (MCL_POS), its elapsed and
    length (player_playtime_and_length), and auto_nexts, the tracks that ended by themselves (playback.c)."""
    def __init__(self, fw, mcl, total=200):
        self.fw, self.mcl, self.sec, self.total = fw, mcl, 0, total
        mcl.pos = 3
        fw.mock('player_playtime_and_length', self.times)

    def times(self, sec, total, *_):
        C.c_int.from_address(sec).value, C.c_int.from_address(total).value = self.sec, self.total

    def at(self, sec, pos=None):
        """A UI pass with the track at sec, at queue place pos (another track) if given."""
        self.sec = sec
        if pos is not None:
            self.mcl.pos = pos
        check(self.fw)

    def ends(self):
        self.fw.var('auto_nexts', C.c_uint).value += 1
        self.at(0, self.mcl.pos + 1)


def test_end_pauses_once_the_track_ends_by_itself(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end\n')
    assert sl(fw).end == 1 and sl(fw).owner == 1
    t.at(150)
    t.at(190)
    assert s.paused() == 0
    t.ends()
    assert s.paused() == 1 and sl(fw).end == 0 and s.world.of('unlink') == [(b'/tmp/q2-foo.sleep',)]


@pytest.mark.parametrize('last,paused', [(198, 1), (197, 0)])
def test_end_takes_the_next_track_from_its_last_two_seconds_as_its_end(fw, mcl, last, paused):
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end')
    t.at(last)
    t.at(last)  # a further pass in the same track, in its last seconds or not: nothing yet
    assert s.paused() == 0
    t.at(0, pos=4)  # not counted as ended by itself: picked, or the next one's start seen first
    assert s.paused() == paused and sl(fw).end == 1 - paused


def test_end_waits_for_the_end_of_a_track_picked_instead(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end')
    t.at(50)
    t.at(5, pos=7)
    t.at(120)
    assert s.paused() == 0 and sl(fw).pos == 7
    t.ends()
    assert s.paused() == 1


def test_end_waits_again_after_a_seek_back(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end')
    t.at(150)
    t.at(10)
    t.at(11)
    assert s.paused() == 0 and sl(fw).end == 1
    t.at(190)
    t.ends()
    assert s.paused() == 1 and sl(fw).end == 0


def test_end_pauses_a_track_starting_over_under_repeat_one(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end')
    t.at(199)
    t.at(0)
    assert s.paused() == 1


def test_end_asked_and_another_track_picked_before_any_pass_waits_for_that_one(fw, mcl):
    """The track playing when "end" was asked was never seen at any place: a pick straight after is no end of it."""
    s, t = Sleep(fw), Track(fw, mcl, total=0)
    s.read(b'end')
    t.at(0, pos=4)
    assert s.paused() == 0 and sl(fw).end == 1 and sl(fw).pos == 4


@pytest.mark.parametrize('seen', [30, 0])  # the track seen well in, or only at its very start
def test_end_with_no_length_known_takes_any_move_on(fw, mcl, seen):
    s, t = Sleep(fw), Track(fw, mcl, total=0)
    s.read(b'end')
    t.at(seen)
    t.at(0, pos=4)
    assert s.paused() == 1


def test_between_tracks_end_decides_nothing(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end')
    t.at(199)
    t.at(-1, pos=4)
    assert s.paused() == 0 and sl(fw).pos == 3
    t.at(0)
    assert s.paused() == 1


def stopped(fw, *passes):
    """A pass at each (time_now_ms, play status)."""
    s = Sleep(fw)
    status = [2]
    s.read(b'end')
    fw.mock('mclGetPlayStatus', lambda *_: status[0])
    for ms, status[0] in passes:
        s.world.ms = ms
        check(fw)
    return s


def test_the_same_request_written_again_after_its_timer_ended_starts_a_new_one(fw, mcl):
    """Done, the timer's file is removed and its read forgotten: the app's next "end", in the same words, is new."""
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end\n')
    t.at(150)
    t.ends()
    assert s.paused() == 1 and sl(fw).end == 0
    s.read(b'end\n')
    assert sl(fw).end == 1 and sl(fw).owner == 1


def test_a_cancelled_timer_leaves_no_end_to_wait_for(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end\n')
    s.read(None)  # the app cancels it
    t.at(150)
    t.ends()
    assert s.paused() == 0 and sl(fw).end == 0


def test_playback_stopped_three_seconds_lets_end_go(fw, mcl):
    Track(fw, mcl)
    s = stopped(fw, (1001, 1), (4000, 1))
    assert sl(fw).end == 1
    s.world.ms = 4001
    check(fw)
    assert sl(fw).end == 0 and s.paused() == 0 and s.world.of('unlink') == [(b'/tmp/q2-foo.sleep',)]


def test_a_moment_stopped_between_tracks_keeps_end(fw, mcl):
    Track(fw, mcl)
    stopped(fw, (1001, 1), (3001, 2), (3501, 1), (6000, 1))
    assert sl(fw).end == 1


def test_a_new_end_does_not_inherit_the_stopped_time_of_one_let_go(fw, mcl):
    """An "end" let go after three seconds stopped leaves the time it was first seen stopped; one asked later, while
    something plays, starts its own count at its first stopped pass. It guards a status flip within one pass."""
    Track(fw, mcl)
    s = stopped(fw, (1001, 1), (4001, 1))
    assert sl(fw).end == 0
    status = [2]
    fw.mock('mclGetPlayStatus', lambda *_: status[0])
    s.read(b'end\n')
    assert sl(fw).end == 1
    status[0], s.world.ms = 1, 9000  # a moment between tracks, long after the first one's stop
    check(fw)
    assert sl(fw).end == 1


def test_another_player_lets_end_go(fw, mcl):
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end')
    t.at(100)
    playing_source(fw)
    t.at(199)
    t.ends()
    assert sl(fw).end == 0 and s.paused() == 0


def test_another_player_taking_over_as_the_track_ends_is_let_go_unpaused(fw, mcl):
    """The "end" timer waits on the local player's track: with a source app playing by the pass that sees the queue move
    on from the track's last seconds, the timer is let go and the source plays on."""
    s, t = Sleep(fw), Track(fw, mcl)
    s.read(b'end')
    t.at(199)
    src = playing_source(fw)
    t.at(0, pos=4)
    assert sl(fw).end == 0 and s.paused() == 0 and src.playing == 1 and (b'/tmp/q2-foo.sleep',) in s.world.of('unlink')
    assert not fw.calls('fw_sendto')  # nothing told to the source


@pytest.mark.parametrize('status,app,end', [(1, 0, 0), (2, 1, 0), (2, 0, 1), (3, 0, 1)])
def test_end_needs_the_local_player_playing_or_paused(fw, mcl, status, app, end):
    s = Sleep(fw)
    Track(fw, mcl)
    fw.mock('mclGetPlayStatus', lambda *_: status)
    if app:
        playing_source(fw)
    s.read(b'end')
    assert sl(fw).end == end and sl(fw).owner == end and len(s.world.of('unlink')) == 1 - end


def test_a_restart_waits_for_the_loop_to_go(fw):
    world = World(fw, {b'/tmp/q2-foo': b'1234'})
    a = ap(fw).a[0]
    a.pid, a.run, a.id, a.restart, a.restart_at = b'/tmp/q2-foo', b'run', b'foo', 1, 100000
    poll = fw.fn('addon__poll_one', None, C.POINTER(App))
    world.ms = 101000  # restart_at far from 0: the wait is a difference of the two
    poll(C.pointer(a))
    assert a.restart == 1 and a.launched == 0
    del world.files[b'/tmp/q2-foo']
    world.ms = 102000
    poll(C.pointer(a))
    assert a.restart == 0 and a.launched == 1 and world.of('system') == [(b'run',)]


def test_a_restart_gives_up_on_the_old_loop(fw):
    world = World(fw, {b'/tmp/q2-foo': b'1234'})
    a = ap(fw).a[0]
    a.pid, a.run, a.restart, a.restart_at = b'/tmp/q2-foo', b'run', 1, 1000
    world.ms = 21001
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(a))
    assert a.launched == 1


@pytest.mark.parametrize('why', ['restart', 'relaunch'], ids=['restart', 'usb'])
def test_an_app_waiting_to_start_again_has_no_status_file_read(fw, why):
    """Its status file, left in /tmp by the run being stopped, still says hold=1: none of it is read, so it keeps
    neither Standby nor power-off away."""
    world, a = running(fw, b'hold=1\n')
    a.launched = 0
    if why == 'restart':  # Retry's, its old loop still going
        a.restart, a.restart_at = 1, world.ms
    else:  # USB storage, its page still up
        a.relaunch = 1
        del world.files[b'/tmp/q2-foo']
        fw.mock('navigator_window_is_exist', lambda name, *_: C.string_at(name) == b'usbmode_page')
    addon_poll(fw, world)
    assert a.hold == 0 and not fw.calls('reset_poweroptions_timer') and b'/tmp/q2-foo.state' not in world.names.values()
    assert (a.restart, a.relaunch, a.launched) == (why == 'restart', why == 'relaunch', 0) and world.of('system') == []


@pytest.mark.parametrize('usb_page, on_the_card', [(1, 1), (0, 0)], ids=['the USB page still up', 'the card not back yet'])
def test_an_app_stopped_for_usb_starts_when_the_card_is_back(fw, usb_page, on_the_card):
    """Each alone holds it: the USB storage page up with the binary there, or the page gone with the binary not back
    yet. Another page up all the while holds nothing."""
    binary = b'/mnt/mmc/.foo/q2-foo'
    world = World(fw, {binary: b''} if on_the_card else {})
    a = ap(fw).a[0]
    a.bin, a.run, a.relaunch = binary, b'run', 1
    up = {b'updatemusic_page'} | ({b'usbmode_page'} if usb_page else set())
    fw.mock('navigator_window_is_exist', lambda name, *_: C.string_at(name) in up)
    poll = fw.fn('addon__poll_one', None, C.POINTER(App))
    world.ms = 2000
    poll(C.pointer(a))
    assert a.relaunch == 1 and a.launched == 0 and world.of('system') == []
    up.discard(b'usbmode_page')
    world.files[binary], world.ms = b'', 3000
    poll(C.pointer(a))
    assert a.relaunch == 0 and a.launched == 1 and world.of('system') == [(b'run',)]


def test_an_app_with_its_loop_file_runs_however_long_ago_it_started(fw):
    world, a = running(fw, b'hold=1\n')
    world.ms += 60000
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(a))
    assert (a.launched, a.hold) == (1, 1)


def test_a_running_app_s_eq_request_is_answered_in_its_poll(fw):
    world, a = running(fw)
    world.files[b'/tmp/q2-foo.eq'] = b's1\nget\n'
    addon_poll(fw, world)
    assert world.written[b'/tmp/q2-eq.tmp'].startswith(b's1 ok\nmode off\n')  # test_peq_page.py has the rest
    world.files[b'/tmp/q2-foo.eq'] = b's2\ndsp get\n'
    addon_poll(fw, world)
    assert world.written[b'/tmp/q2-eq.tmp'] == b's2 ok\ndsp width=100 smart=off dynamics=off crossfeed=off surround=off\n'


@pytest.mark.parametrize('root', [0, 1])
def test_a_login_made_while_an_app_without_root_runs_is_soon_root_s_alone(fw, root):
    """Stock writes a new Tidal login 644. The app's poll sets it to 600 once, and looks at it alone after that. An app
    with root reads it anyway, so its polls look at nothing."""
    world, a = running(fw)
    a.root = root
    login, modes, made = b'/mnt/data/tidal.conf', {}, []
    was = World.mode
    world.mode = lambda name: modes.get(name) or was(world, name)

    def syscall(nr, path, mode, *_):
        made.append((nr, C.string_at(path), mode))
        modes[C.string_at(path)] = 0o100000 | mode
        return 0
    fw.mock('cf_syscall', syscall)
    addon_poll(fw, world)
    assert not made  # none is there
    world.files[login] = b'token'
    for _ in range(3):
        addon_poll(fw, world)
    assert made == ([] if root else [(4015, login, 0o600)])
    modes.clear()  # a new login, a new file
    addon_poll(fw, world)
    assert len(made) == 2 * (not root)


def test_polls_are_paced(fw):
    world = World(fw)
    a = ap(fw).a[0]
    a.restart, a.polled, a.run = 1, 1000, b'run'
    world.ms = 1499
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(a))
    assert a.launched == 0 and a.polled == 1000


def test_a_stopped_app_is_left_alone(fw):
    world = World(fw)
    world.ms = 5000
    a = ap(fw).a[0]
    fw.fn('addon__poll_one', None, C.POINTER(App))(C.pointer(a))
    assert a.polled == 0


def running(fw, state=None):
    """App foo started by its row and running, its status file state."""
    world = card(fw, foo=b'name=Foo\n')
    scan(fw)
    a = ap(fw).a[0]
    a.launched, a.launch_at = 1, world.ms
    world.files[b'/tmp/q2-foo'] = b'1234'
    if state is not None:
        world.files[b'/tmp/q2-foo.state'] = state
    return world, a


def addon_poll(fw, world, ms=500):
    world.ms += ms
    fw.fn('addon_poll', None)()


def test_an_app_asking_to_hold_keeps_standby_and_power_off_away(fw):
    world, a = running(fw, b'addr=192.168.1.2:8080\nhold=1\n')
    addon_poll(fw, world)
    assert a.hold == 1 and [c[1][:3] for c in fw.calls('reset_poweroptions_timer')] == [(1, 1, 0)]  # not the screen's
    world.files[b'/tmp/q2-foo.state'] = b'hold=0\n'
    addon_poll(fw, world)
    assert a.hold == 0 and len(fw.calls('reset_poweroptions_timer')) == 1


def test_an_app_asking_to_hold_wifi_keeps_smart_wifi_on_until_dropped_or_stopped(fw):
    """A launched app that writes wifi_hold=1 keeps Smart Wi-Fi on until it drops the line, stops,
    or says wifi=0; an app the user stopped earlier and opened again still holds."""
    world, a = running(fw, b'wifi_hold=1\n')
    a.wifi = 1
    wifi_hold = fw.fn('addon_wifi_hold', C.c_int)
    addon_poll(fw, world)
    assert a.wifi_hold == 1 and wifi_hold() == 1
    a.nowifi = 1  # wifi=0 apps never hold Wi-Fi even if .state says wifi_hold=1
    assert wifi_hold() == 0
    a.nowifi = 0
    a.wifi_off = 1  # stopped by the user earlier and opened again: the ask still holds
    assert wifi_hold() == 1
    world.files[b'/tmp/q2-foo.state'] = b'wifi_hold=0\n'
    addon_poll(fw, world)
    assert a.wifi_hold == 0 and wifi_hold() == 0
    world.files[b'/tmp/q2-foo.state'] = b'wifi_hold=1\n'
    addon_poll(fw, world)
    assert a.wifi_hold == 1 and wifi_hold() == 1
    del world.files[b'/tmp/q2-foo']  # loop exits: pid file gone past ADDON_START_MS
    addon_poll(fw, world, ms=11000)
    assert a.launched == 0 and a.wifi_hold == 0 and wifi_hold() == 0


def test_addon_stop_and_forget_clear_wifi_hold(fw):
    """Stopping or forgetting an app ends its ask to hold Smart Wi-Fi."""
    world, a = running(fw, b'wifi_hold=1\n')
    a.wifi = 1
    wifi_hold = fw.fn('addon_wifi_hold', C.c_int)
    addon_poll(fw, world)
    assert a.wifi_hold == 1 and wifi_hold() == 1
    fw.fn('addon_stop', None)()
    assert a.launched == 0 and a.wifi_hold == 0 and wifi_hold() == 0
    a.launched = a.wifi_hold = 1
    fw.fn('addon_forget', None, C.c_char_p)(b'.foo')
    assert a.launched == 0 and a.wifi_hold == 0 and wifi_hold() == 0


@pytest.mark.parametrize('job, result, kept', [(JOB_INSTALL, SH_NET, 1), (JOB_INSTALL, SH_CANCELLED, 1), (JOB_INSTALL, SH_OK, 0), (JOB_REMOVE, SH_OK, 0), (JOB_REMOVE, SH_CARD, 1)])
def test_the_app_store_forgets_a_running_app_only_once_its_job_replaced_it(fw, job, result, kept):
    # an update that fails or is cancelled leaves the app running: still tracked, its hold still honoured
    world, a = running(fw, b'hold=1\n')
    shelf(fw, b'me/foo')
    fw.mock('fw_pthread_create', lambda *_: 0)  # the worker not run: its end set below
    fw.mock('timer_add', lambda *_: 1)
    fw.fn('netupdate__sh_start', None, C.c_int, C.c_int)(job, 0)
    addon_poll(fw, world)
    assert a.launched == 1 and a.hold == 1  # the app runs on until the job stops it
    a.relaunch = 1  # a remove cut off by USB storage: to start again once the card is back
    sh = fw.var('netupdate__sh', Sh)
    sh.running, sh.result = 0, result
    assert fw.fn('netupdate__sh_wait', C.c_int, C.c_void_p)(None) == 0
    assert (a.launched, a.hold, a.relaunch) == (kept, kept, kept)
    a.relaunch = 0
    holds = len(fw.calls('reset_poweroptions_timer'))
    addon_poll(fw, world)
    assert len(fw.calls('reset_poweroptions_timer')) == holds + kept


def test_an_app_that_stopped_by_itself_is_let_go_once_its_start_is_over(fw):
    world, a = running(fw, b'hold=1\n')
    del world.files[b'/tmp/q2-foo']  # its loop gone, or not there yet
    addon_poll(fw, world, 10000)
    assert a.launched == 1
    addon_poll(fw, world)
    assert a.launched == 0 and a.hold == 0
    addon_poll(fw, world)
    assert a.polled == world.ms - 500  # let go: no more polls


def test_an_apps_sleep_timer_pauses_through_the_poll(fw):
    world, a = running(fw)
    fw.mock('mclGetPlayStatus', lambda *_: 2)  # playing
    world.files[b'/tmp/q2-foo.sleep'] = b'until %d\n' % (world.now + 60)
    addon_poll(fw, world)
    world.now += 59
    addon_poll(fw, world)
    assert not fw.calls('player_play_pause')
    world.now += 1
    addon_poll(fw, world)
    assert len(fw.calls('player_play_pause')) == 1 and b'/tmp/q2-foo.sleep' not in world.files


def test_an_apps_places_go_in_the_resume_ring_through_the_poll(fw):
    """Each line of /tmp/q2-foo.places puts its place in the resume ring (resume.c ringnav_place) as if the song had
    played there, newest first; one under RESUME_EDGE_S forgets the song's; then the file goes. A CRLF line is taken.
    Passed over: more than 7 digits, none, anything else before the tab, no tab, a path off the card or with a "..",
    and a last line with no newline after it."""
    world, a = running(fw)
    ring = b'/mnt/data/ringnav-resume'
    key = lambda name: fnv1a(b'/mnt/mmc/Podcasts/' + name) * 16777619 & 0xffffffff  # fnv over FNV_SEED
    world.files[ring] = struct.pack('<Ii', key(b'old.mp3'), 500).ljust(8 * O['RESUME_SLOTS'], b'\0')
    world.files[b'/tmp/q2-foo.places'] = (
        b'600\t/mnt/mmc/Podcasts/a.mp3\n1200\t/mnt/mmc/Podcasts/b.mp3\r\n0\t/mnt/mmc/Podcasts/old.mp3\n'
        b'9999999\t/mnt/mmc/Podcasts/long.mp3\n12345678\t/mnt/mmc/Podcasts/c.mp3\n\t/mnt/mmc/Podcasts/d.mp3\n'
        b'6x0\t/mnt/mmc/Podcasts/e.mp3\n 600\t/mnt/mmc/Podcasts/e.mp3\n600 /mnt/mmc/Podcasts/e.mp3\n'
        b'600\t/tmp/f.mp3\n600\t/mnt/mmc/../etc/g.mp3\n700\t/mnt/mmc/Podcasts/cut.mp3')
    addon_poll(fw, world)
    assert [p for p in struct.iter_unpack('<Ii', world.files[ring]) if p[0]] == \
        [(key(b'long.mp3'), 9999999), (key(b'b.mp3'), 1200), (key(b'a.mp3'), 600)]
    assert world.log.count(('rename', ring + b'.tmp', ring)) == 1
    assert b'/tmp/q2-foo.places' not in world.files


def test_places_apply_in_order_and_a_final_no_op_still_saves_the_earlier_changes(fw):
    world, _ = running(fw)
    ring, places = b'/mnt/data/ringnav-resume', b'/tmp/q2-foo.places'
    world.files[ring] = bytes(8 * O['RESUME_SLOTS'])
    world.files[places] = (b'100\t/mnt/mmc/a.mp3\n200\t/mnt/mmc/b.mp3\n300\t/mnt/mmc/a.mp3\n'
                           b'400\t/mnt/mmc/a.mp3\n0\t/mnt/mmc/b.mp3\n400\t/mnt/mmc/a.mp3\n')
    addon_poll(fw, world)
    key = fnv1a(b'/mnt/mmc/a.mp3') * 16777619 & 0xffffffff
    assert [p for p in struct.iter_unpack('<Ii', world.files[ring]) if p[0]] == [(key, 400)]
    assert world.log.count(('rename', ring + b'.tmp', ring)) == 1
    world.files[places] = b'400\t/mnt/mmc/a.mp3\n0\t/mnt/mmc/b.mp3\n'
    addon_poll(fw, world)
    assert places not in world.files and world.log.count(('rename', ring + b'.tmp', ring)) == 1


def test_places_the_app_writes_during_the_save_wait_for_the_next_poll(fw):
    """The save is a flash write long: a second file the app renames in meanwhile isn't the one that was read."""
    world, _ = running(fw)
    ring, places = b'/mnt/data/ringnav-resume', b'/tmp/q2-foo.places'
    key = lambda name: fnv1a(b'/mnt/mmc/' + name) * 16777619 & 0xffffffff  # fnv over FNV_SEED
    later = [b'200\t/mnt/mmc/b.mp3\n']
    world.files[ring] = bytes(8 * O['RESUME_SLOTS'])

    def saving(name):
        if name == ring + b'.tmp' and later:
            world.files[places] = later.pop()
        return False

    world.fail_write = saving
    world.files[places] = b'100\t/mnt/mmc/a.mp3\n'
    addon_poll(fw, world)
    assert not later and world.files[places] == b'200\t/mnt/mmc/b.mp3\n'
    addon_poll(fw, world)
    kept = lambda: [p for p in struct.iter_unpack('<Ii', world.files[ring]) if p[0]]
    assert kept() == [(key(b'b.mp3'), 200), (key(b'a.mp3'), 100)]
    assert not [f for f in world.files if f.startswith(places)]
    # demo ended in a save, so the file it had taken is still there: read first, the newer one after it
    world.files |= {places + b'.read': b'300\t/mnt/mmc/a.mp3\n', places: b'400\t/mnt/mmc/a.mp3\n'}
    addon_poll(fw, world)
    assert kept()[0] == (key(b'a.mp3'), 300) and world.files[places] == b'400\t/mnt/mmc/a.mp3\n'
    addon_poll(fw, world)
    assert kept()[0] == (key(b'a.mp3'), 400) and not [f for f in world.files if f.startswith(places)]


def test_importing_places_after_two_failed_reads_leaves_the_resume_ring_alone(fw):
    world, _ = running(fw)
    ring = b'/mnt/data/ringnav-resume'
    world.files[ring] = old = struct.pack('<Ii', 123, 456)
    fw.mock('fw_ferror', lambda f, *_: world.names[f] == ring)
    world.files[b'/tmp/q2-foo.places'] = b'100\t/mnt/mmc/a.mp3\n200\t/mnt/mmc/b.mp3\n'
    addon_poll(fw, world)
    assert world.files[ring] == old and ring + b'.tmp' not in world.written


@pytest.mark.parametrize('end', ['ringnav_clean_end', 'ringnav_standby'])
def test_a_failed_places_save_keeps_the_batch_and_retries_before_power_off_or_standby(fw, end):
    world, _ = running(fw)
    ring, places = b'/mnt/data/ringnav-resume', b'/tmp/q2-foo.places'
    world.files[ring] = old = bytes(8 * O['RESUME_SLOTS'])
    world.files[places] = b'100\t/mnt/mmc/a.mp3\n200\t/mnt/mmc/b.mp3\n'
    attempts = []

    def fail(path):
        if path != ring + b'.tmp':
            return False
        attempts.append(path)
        return True

    world.fail_write = fail
    addon_poll(fw, world)
    assert attempts == [ring + b'.tmp'] and world.files[ring] == old and places not in world.files
    spot = fw.fn('spot_at', C.c_int, C.c_uint)
    assert [spot(fnv1a(b'/mnt/mmc/' + name) * 16777619 & 0xffffffff) for name in (b'a.mp3', b'b.mp3')] == [100, 200]
    world.fail_write = lambda name: False
    finish = fw.fn(end, C.c_int if end == 'ringnav_standby' else None)
    finish()
    assert [sec for key, sec in struct.iter_unpack('<Ii', world.files[ring]) if key] == [200, 100]
    finish()
    assert world.log.count(('rename', ring + b'.tmp', ring)) == 1


@pytest.mark.parametrize('how', ['poll', 'timer'])
def test_a_url_queue_waiting_leaves_a_queue_loaded_since(fw, how):
    world = World(fw, {b'/tmp/q2-a.play': b'1 /tmp/q2-a.urls\n', b'/tmp/q2-a.urls': b'#Q2URLS/1\n'}, now=500)
    fw.mock('timer_add', lambda *_: 5)
    app = block(fw, size=C.sizeof(App))  # an app_t, its id first
    C.memmove(app, b'a\0', 2)
    poll = fw.fn('addon__stream_poll', None, C.c_void_p)
    poll(app)
    s = sm(fw)
    assert s.state == S_WAIT and s.urls and s.timer == 5
    fw.var('playback_loads', C.c_uint).value += 1
    if how == 'poll':
        poll(app)
    else:
        fw.fn('addon__urls_start', C.c_int, C.c_void_p)(None)
    assert s.state == S_DONE and b'/tmp/q2-a.urls' not in world.names.values()


def test_a_folder_asked_for_while_a_url_queue_s_start_is_pending_plays_the_folder(fw, mcl, songs):
    """A new request ends the start asked of the UI loop for the one before: its timer is removed, and the new
    session asks for its own."""
    s = Stream(fw, mcl, songs)
    first = SESSION + b'/01 - One [1].flac'
    s.world.files[b'/tmp/q2-foo.urls'] = b'#Q2URLS/1\nhttps://x/a.flac\tA\n'
    s.play(b'1 /tmp/q2-foo.urls\n')
    s.poll()
    assert list(s.timers) == [1]  # the URL queue's start, asked for and not run yet
    s.land(first)
    s.play(b'2 ' + SESSION + b'\n')  # the app asks for its folder instead
    s.poll()
    assert list(s.timers) == [2]  # that start taken back, the folder's own asked for
    s.fire()
    s.step()
    assert s.queued() == [first] and s.playing() == first + b'\n'


class Urls:
    """App a's URL queue asked for in its .play (an empty queue: nothing plays), stream_poll's passes and the starts
    it asks the UI loop for; a library scan's window up, or a card game holding the sound, when the test says."""
    def __init__(self, fw, end=b'\n'):
        self.fw = fw
        self.world = World(fw, {b'/tmp/q2-a.play': b'1 /tmp/q2-a.urls' + end, b'/tmp/q2-a.urls': b'#Q2URLS/1\n'}, now=500)
        self.timers, self.windows = [], set()
        fw.mock('timer_add', lambda fn, *_: self.timers.append(fn) or len(self.timers))
        fw.mock('navigator_window_is_exist', lambda name, *_: C.string_at(name) in self.windows)
        self.app = ap(fw).a[0]
        self.app.id = b'a'

    def poll(self, passes=2):
        for _ in range(passes):
            self.fw.fn('addon__stream_poll', None, C.POINTER(App))(C.pointer(self.app))
        return sm(self.fw)

    def start(self):
        """The UI loop running the start it was asked for."""
        return self.fw.fn('addon__urls_start', C.c_int, C.c_void_p)(None)

    def read(self):
        return b'/tmp/q2-a.urls' in self.world.names.values()


@pytest.mark.parametrize('window, game, end', [(b'updatemusic_page', 0, b'\n'), (b'updatemusic_dialog', 0, b'\r\n'), (None, 1, b'\n')],
                         ids=['the page', 'the dialog, the request ending CRLF', 'a card game with the sound'])
def test_a_url_queue_waits_out_a_scan_s_window_and_a_card_game_s_sound_then_asks_for_one_start(fw, window, game, end):
    """Its start would open Now Playing over the scan's dialog, and play under the game's sound: while either is
    there none is asked for, and once it is gone one is, not one a pass."""
    u = Urls(fw, end)
    gm = fw.var('addon__gm', Game)
    if window:
        u.windows.add(window)
    gm.pid, gm.audio = 77 * game, game
    s = u.poll()
    assert (s.state, s.urls, s.dir) == (S_WAIT, 1, b'/tmp/q2-a.urls') and u.timers == []
    u.windows.clear()
    gm.pid = gm.audio = 0
    assert u.poll().state == S_WAIT and len(u.timers) == 1 and not u.read()


def test_a_scan_opened_before_a_url_queue_s_start_runs_puts_it_off_to_be_asked_for_again(fw):
    u = Urls(fw)
    u.poll()
    assert len(u.timers) == 1
    u.windows.add(b'updatemusic_page')  # the user opened Update Library meanwhile
    assert u.start() == 0 and sm(fw).state == S_WAIT and not u.read()
    u.poll()
    assert len(u.timers) == 1  # nothing asked under the window
    u.windows.clear()
    u.poll()
    assert len(u.timers) == 2 and u.start() == 0 and u.read() and sm(fw).state == S_DONE
    assert u.poll().state == S_DONE and len(u.timers) == 2  # the start run, the session is done: no pass asks for another start


# Now playing (.now) for a URL queue that asks.

class Nw(C.Structure):
    _fields_ = [('owner', C.c_int), ('seq', C.c_char * 24), *((n, C.c_int) for n in ('live', 'n', 'state', 'sec', 'total')),
                ('stopped', C.c_uint), ('polled', C.c_uint), ('swept', C.c_int)]


PLAYING, PAUSED, STOPPED = 2, 3, 1  # mclGetPlayStatus


class Now:
    """A card app's URL queue playing: tidal.c's au (its generation and now=1) and stock's queue of its app:<gen>:<n>
    rows (MCL_TYPE 0xf1, MCL_POS), the player's state and position, and addon_poll's passes, the apps not running."""
    def __init__(self, fw, mcl, rows=('app:7:0', 'app:7:1', 'app:7:2')):
        self.fw, self.mcl, self.world = fw, mcl, World(fw)
        for i, name in enumerate((b'foo', b'bar')):
            ap(fw).a[i].id = name
        ap(fw).n = 2
        self.queue = Queue(fw)
        for r in rows:
            self.queue.row(r)
        self.au = fw.var('tidal__au', Au)
        self.au.gen, self.au.n, self.au.now = 7, len(rows), 1
        mcl.type, mcl.pos = 0xf1, 0
        self.status, self.sec, self.total = PLAYING, 0, 200
        fw.mock('mclGetPlayStatus', lambda *_: self.status)
        fw.mock('player_playtime_and_length', self.times)

    def times(self, sec, total, *_):
        C.c_int.from_address(sec).value, C.c_int.from_address(total).value = self.sec, self.total

    def start(self, slot=0, seq=b'4'):
        """urls_start's: the app's queue started, its .play's seq."""
        sm(self.fw).seq = seq
        self.fw.fn('addon__now_start', None, C.POINTER(App))(C.pointer(ap(self.fw).a[slot]))

    def step(self, sec=None, status=None, pos=None, ms=500):
        """A UI pass ms on: ADDON_POLL_MS unless said."""
        self.sec = self.sec if sec is None else sec
        self.status = self.status if status is None else status
        self.mcl.pos = self.mcl.pos if pos is None else pos
        self.world.ms += ms
        self.fw.fn('addon_poll', None)()

    def now(self, app=b'foo'):
        return self.world.files.get(b'/tmp/q2-%s.now' % app)

    def writes(self):
        return [b for a, b in self.world.of('rename') if b.endswith(b'.now')]


def test_a_url_queue_tells_its_app_which_song_plays_and_how_far_in(fw, mcl):
    n = Now(fw, mcl)
    n.start()
    n.step(sec=10, pos=1)
    assert n.now() == b'4\t1\tplaying\t10\t200\n' and (b'/tmp/q2-now.tmp', b'/tmp/q2-foo.now') in n.world.of('rename')
    n.step(sec=14)
    assert n.now() == b'4\t1\tplaying\t10\t200\n' and len(n.writes()) == 1  # under NOW_STEP_S on: not written
    n.step(sec=15)
    assert n.now() == b'4\t1\tplaying\t15\t200\n'
    n.step(status=PAUSED)
    assert n.now() == b'4\t1\tpaused\t15\t200\n'  # at once
    n.step()
    assert len(n.writes()) == 3  # nothing changed: nothing written
    n.step(sec=40)
    assert n.now() == b'4\t1\tpaused\t40\t200\n'  # a seek while paused, at once
    n.step(sec=42)
    assert n.now() == b'4\t1\tpaused\t42\t200\n'  # under NOW_STEP_S on too, while paused
    n.step(status=PLAYING, sec=41)
    n.step(sec=20)
    assert n.now() == b'4\t1\tplaying\t20\t200\n'  # a seek back, at once
    n.step(sec=0, pos=2)
    assert n.now() == b'4\t2\tplaying\t0\t200\n'  # the next song, at once
    n.total = 230
    n.step()
    assert n.now() == b'4\t2\tplaying\t0\t230\n'  # its length changed, at once
    assert n.now(b'bar') is None


def test_a_stop_between_songs_isnt_told_and_a_real_stop_is_told_once(fw, mcl):
    n = Now(fw, mcl)
    n.start()
    n.step(sec=180)
    for _ in range(5):  # 2.5 s stopped: the next song still starting
        n.step(status=STOPPED, pos=1)
    assert n.now() == b'4\t0\tplaying\t180\t200\n'
    n.step(status=PLAYING, sec=0)
    assert n.now() == b'4\t1\tplaying\t0\t200\n'
    for _ in range(7):  # 3 s on from the first pass that saw it, less the stamp's | 1
        n.step(status=STOPPED)
    assert n.now() == b'4\t1\tplaying\t0\t200\n'
    n.step()  # NOW_STOP_MS stopped
    assert n.now() == b'4\t1\tstopped\t0\t200\n'
    writes = len(n.writes())
    for _ in range(20):
        n.step()
    assert len(n.writes()) == writes
    n.step(status=PLAYING, sec=0)  # played again
    assert n.now() == b'4\t1\tplaying\t0\t200\n'


# A load or a seek: the player has no place yet (-1); and a state outside 1-3, which stock never sets, must not index `names[]`.
@pytest.mark.parametrize('status, sec', [(PLAYING, -1), (PAUSED, -1), (0, 30)])
def test_a_pass_with_no_place_or_state_to_tell_writes_nothing_and_a_later_one_tells(fw, mcl, status, sec):
    n = Now(fw, mcl)
    n.start()
    n.step()
    n.step(status=status, sec=sec, pos=1)
    assert n.now() == b'4\t0\tplaying\t0\t200\n' and len(n.writes()) == 1
    n.step(status=PLAYING, sec=0)
    assert n.now() == b'4\t1\tplaying\t0\t200\n'


@pytest.mark.parametrize('other', ['local', 'tidal', 'older', 'source'])
def test_another_queue_playing_is_told_as_a_stop_at_once(fw, mcl, other):
    n = Now(fw, mcl, rows=('app:7:0', '12345', 'app:6:0'))
    n.start()
    n.step(sec=30)
    if other == 'local':
        mcl.type = 0xf001
    elif other == 'source':
        playing_source(fw)
    else:
        mcl.pos = 1 if other == 'tidal' else 2
    n.step()
    assert n.now() == b'4\t0\tstopped\t30\t200\n'
    writes = len(n.writes())
    n.step(sec=60)
    n.step()
    assert len(n.writes()) == writes


def test_a_queue_that_didnt_ask_tells_nothing(fw, mcl):
    n = Now(fw, mcl)
    n.au.now = 0
    n.start()
    for sec in (0, 10, 20):
        n.step(sec=sec)
    n.step(status=STOPPED)
    assert n.writes() == []


def test_no_song_is_told_before_its_queue_starts(fw, mcl):
    n = Now(fw, mcl)
    for sec in (0, 10, 20):
        n.step(sec=sec, pos=1)
    assert n.writes() == []


def test_a_change_between_two_looks_is_told_at_the_next(fw, mcl):
    """now_poll looks every ADDON_POLL_MS, not every UI pass."""
    n = Now(fw, mcl)
    n.start()
    n.step(sec=10, pos=1)
    n.step(status=PAUSED, ms=100)
    n.step(ms=399)
    assert n.now() == b'4\t1\tplaying\t10\t200\n'
    n.step(ms=1)
    assert n.now() == b'4\t1\tpaused\t10\t200\n'


def test_another_apps_url_queue_stops_the_one_before(fw, mcl):
    n = Now(fw, mcl, rows=('app:7:0', 'app:8:0'))
    n.start()
    n.step(sec=30)
    n.au.gen = 8
    n.start(slot=1, seq=b'9')
    assert n.now() == b'4\t0\tstopped\t30\t200\n'
    n.step(sec=0, pos=1)
    assert n.now(b'bar') == b'9\t0\tplaying\t0\t200\n' and n.now() == b'4\t0\tstopped\t30\t200\n'


def test_the_same_apps_next_queue_stops_the_one_before(fw, mcl):
    n = Now(fw, mcl, rows=('app:7:0', 'app:8:0'))
    n.start()
    n.step(sec=30)
    n.au.gen = 8
    n.start(seq=b'9')
    assert n.now() == b'4\t0\tstopped\t30\t200\n'
    n.step(sec=0, pos=1)
    assert n.now() == b'9\t0\tplaying\t0\t200\n'


def test_stopping_the_apps_tells_a_stop_at_once(fw, mcl):
    """addon_stop: Stop Streaming Services, which stops a URL queue too, and Home's Rockbox row, after which demo is
    killed with /tmp left as it is: the file says stopped before then."""
    n = Now(fw, mcl)
    n.start()
    n.step(sec=30)
    fw.fn('addon_stop', None)()
    assert n.now() == b'4\t0\tstopped\t30\t200\n'
    writes = len(n.writes())
    n.step(status=STOPPED)
    fw.fn('addon_stop', None)()
    assert len(n.writes()) == writes


def full_tmp(n, full=True):
    """/tmp with no room for the .now file, or room again."""
    n.world.fail_write = (lambda name: name == b'/tmp/q2-now.tmp') if full else (lambda name: False)


@pytest.mark.parametrize('change, told', [
    (dict(status=STOPPED), b'4\t0\tstopped\t30\t200\n'), (dict(status=PAUSED), b'4\t0\tpaused\t30\t200\n'),
    (dict(pos=1, sec=0), b'4\t1\tplaying\t0\t200\n'), (dict(pos=1), b'4\t1\tplaying\t30\t200\n'),
    (dict(sec=90), b'4\t0\tplaying\t90\t200\n')])
def test_a_change_tmp_had_no_room_for_is_told_once_it_has(fw, mcl, change, told):
    """The file is all the app sees: a stop, a pause or a song it never got would leave it reporting the old one for
    good."""
    n = Now(fw, mcl)
    n.start()
    n.step(sec=30)
    was = n.now()
    full_tmp(n)
    n.step(**change), n.step(ms=3000), n.step()
    assert n.now() == was == b'4\t0\tplaying\t30\t200\n'
    full_tmp(n, False)
    n.step()
    assert n.now() == told
    writes = len(n.writes())
    n.step()
    assert len(n.writes()) == writes


def test_a_new_queue_says_nothing_of_the_old_one_s_unwritten_stop(fw, mcl):
    """The old queue's stop found no room as the next one started: the new queue's file is not written before it
    plays."""
    n = Now(fw, mcl)
    n.start()
    n.step(sec=30)
    full_tmp(n)
    n.start(seq=b'5')
    full_tmp(n, False)
    n.step(status=STOPPED), n.step(ms=3000), n.step()
    assert n.now() == b'4\t0\tplaying\t30\t200\n'
    n.step(status=PLAYING, sec=2)
    assert n.now() == b'5\t0\tplaying\t2\t200\n'


def test_a_restart_tells_a_stop_for_every_song_left_playing(fw):
    """demo restarted (a crash, the watchdog) with /tmp kept: at its first poll, every /tmp/q2-<id>.now that says
    playing or paused says stopped at its last place, its seq and n kept; anything else is left alone, and so is
    every file after that first poll."""
    files = {b'/tmp/q2-foo.now': b'4\t2\tplaying\t77\t200\n', b'/tmp/q2-bar.now': b'x9\t0\tpaused\t5\t0\n',
             b'/tmp/q2-baz.now': b'3\t1\tstopped\t8\t90\n', b'/tmp/q2-foo.playing': b'4\t2\tplaying\t77\t200\n',
             b'/tmp/q2-Bad!.now': b'4\t2\tplaying\t77\t200\n', b'/tmp/q2-odd.now': b'playing\t1\tplaying\t1\t1\n',
             b'/tmp/q2-.now': b'1\t1\tplaying\t1\t1\n'}
    playing = b'4\t2\tplaying\t77\t200\n'
    edges = [b'/tmp/q2-a.now', b'/tmp/q2-' + b'i' * 15 + b'.now']  # an id's one byte, and its fifteen
    edges.append(b'/tmp/q2-downpic.now')  # a former app id, now reserved
    # left: another prefix or ending, an id with a bad last byte or a sixteenth, and a file with no tab or one
    files.update({**dict.fromkeys(edges, playing), b'/tmp/xx-foo.now': playing, b'/tmp/q2-abc.nox': playing, b'/tmp/q2-ok!.now': playing,
                  b'/tmp/q2-' + b'i' * 16 + b'.now': playing, b'/tmp/q2-nt.now': b'playing', b'/tmp/q2-ot.now': b'4\tplaying'})
    told = (b'/tmp/q2-foo.now', b'/tmp/q2-bar.now', b'/tmp/q2-odd.now', *edges)
    world = World(fw, dict(files), {b'/tmp': [p[5:] for p in files]})
    fw.fn('addon_poll', None)()
    assert world.files[b'/tmp/q2-foo.now'] == b'4\t2\tstopped\t77\t200\n'
    assert world.files[b'/tmp/q2-bar.now'] == b'x9\t0\tstopped\t5\t0\n'
    assert world.files[b'/tmp/q2-odd.now'] == b'playing\t1\tstopped\t1\t1\n'  # the third field is the state
    assert [world.files[p] for p in edges] == [b'4\t2\tstopped\t77\t200\n'] * len(edges)
    assert {p: world.files[p] for p in files if p not in told} == {p: files[p] for p in files if p not in told}
    # each written whole through the one temporary file in /tmp, and the folder closed
    assert [a for a, _ in world.of('rename')] == [b'/tmp/q2-now.tmp'] * len(told) and len(fw.calls('fw_closedir')) == 1
    renames = len(world.of('rename'))
    world.files[b'/tmp/q2-foo.now'] = b'5\t0\tplaying\t1\t200\n'  # this demo's own, from now on
    world.ms += 500
    fw.fn('addon_poll', None)()
    assert len(world.of('rename')) == renames and world.files[b'/tmp/q2-foo.now'] == b'5\t0\tplaying\t1\t200\n'


@pytest.mark.parametrize('play,seq', [(b'42 ', b'42'), (b'1' * 30 + b' ', b'1' * 23), (b'4\t2 ', b'4')])
def test_a_url_queue_started_is_told_under_its_play_seq(fw, play, seq):
    """urls_start hands the session's app and its .play's seq (up to a space or a control, at most 23 bytes) to
    now_start once app_urls_play has played the queue; a queue that didn't play starts nothing."""
    world = World(fw, {b'/tmp/q2-a.play': play + b'/tmp/q2-a.urls\n',
                       b'/tmp/q2-a.urls': b'#Q2URLS/1\tnow=1\nhttps://x/a.flac\tA\n'}, now=500)
    fw.mock('timer_add', lambda *_: 5)
    Deques(fw)
    ap(fw).a[0].id, ap(fw).n = b'a', 1
    fw.fn('addon__stream_poll', None, C.POINTER(App))(C.pointer(ap(fw).a[0]))
    assert sm(fw).seq == seq and sm(fw).state == S_WAIT
    free_stubbed(lambda: fw.fn('addon__urls_start', C.c_int, C.c_void_p)(None))
    nw = fw.var('addon__nw', Nw)
    assert nw.owner == 1 and nw.seq == seq and nw.live == 0 and fw.var('tidal__au', Au).now == 1
    nw.owner = 0
    world.files[b'/tmp/q2-a.urls'] = b'#Q2URLS/1\tnow=1\n'  # no song: nothing plays
    world.files[b'/tmp/q2-a.play'] = b'43 /tmp/q2-a.urls\n'
    fw.fn('addon__stream_poll', None, C.POINTER(App))(C.pointer(ap(fw).a[0]))
    free_stubbed(lambda: fw.fn('addon__urls_start', C.c_int, C.c_void_p)(None))
    assert nw.owner == 0


def test_a_shorter_seq_replaces_a_longer_one_whole(fw):
    world = World(fw, {b'/tmp/q2-a.play': b'4242 /tmp/q2-a.urls\n', b'/tmp/q2-a.urls': b'#Q2URLS/1\tnow=1\nhttps://x/a.flac\tA\n'}, now=500)
    fw.mock('timer_add', lambda *_: 5)
    Deques(fw)
    ap(fw).a[0].id, ap(fw).n = b'a', 1
    poll = fw.fn('addon__stream_poll', None, C.POINTER(App))
    poll(C.pointer(ap(fw).a[0]))
    assert sm(fw).seq == b'4242'
    world.files[b'/tmp/q2-a.play'] = b'7 /tmp/q2-a.urls\n'
    poll(C.pointer(ap(fw).a[0]))
    assert sm(fw).seq == b'7'  # none of the last one's bytes after it


@pytest.mark.parametrize('audio, timers', [(1, 0), (0, 1)])
def test_a_card_apps_first_song_waits_while_a_game_has_the_sound(fw, audio, timers):
    world = World(fw, {b'/tmp/q2-a.play': b'1 /mnt/mmc/.a\n'}, dirs={b'/mnt/mmc/.a': [b'01.flac']}, now=500)
    world.mtime[b'/mnt/mmc/.a'] = 100
    gm = fw.var('addon__gm', Game)
    gm.pid, gm.audio = 77, audio
    fw.mock('timer_add', lambda *_: 5)
    app = block(fw, size=C.sizeof(App))  # an app_t, its id first
    C.memmove(app, b'a\0', 2)
    fw.fn('addon__stream_poll', None, C.c_void_p)(app)
    s = sm(fw)
    assert s.state == S_WAIT and len(fw.calls('timer_add')) == timers and s.timer == (5 if timers else 0)
