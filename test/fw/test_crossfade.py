"""patch/crossfade.c: what the next track change asks of hciplayer's fade (xfade_poll, from playback_poll),
Crossfade's page and the pages and rows that share it, and the words demo leaves the player: Swap L/R and
the wired start's stamps. What each should do is docs/internals.md's (Crossfade, Wired start) and the code's comments."""
import ctypes as C
import re
import struct

import pytest

import host
from conftest import O, POD, Deques, libc
from test_misc import xf  # test_misc.py keeps the mirror
from test_nav_painters import MINIMAL, click, playset, row, settings_page, switch

XFADE, PRESS, MUTE, SWAP, MONO = '/tmp/q2xfade', '/tmp/q2press', '/tmp/q2mute', '/tmp/q2swap', '/tmp/q2mono'
XF_STOPS = 16  # peq.h: the fade's ms in the low bits, the count of stops above, as the filter reads them
LOCAL, LIBRARY, DLNA, ONLINE = 1, 0xf001, 2, 0xf1
PAGE, BELOW, WM = 0x7000, 0x6000, 0x9000
CAPTION = PAGE + 0x300  # slider_open's caption, under a theme with its own slider pages, and what it says first
FINISHED = host.tools_build.need(re.search(r'slider_caption\(c, tr\("([^"]+)"\)\);', (host.ROOT/'patch/setting_edit.c').read_text()),
                                 'No slider_open caption')[1]
CLICK, CHANGING, CHANGED, DESTROY = O['EVT_CLICK'], O['EVT_VALUE_CHANGING'], O['EVT_VALUE_CHANGED'], O['EVT_DESTROY']
CENTER, NEXT, PREV = O['KEY_CENTER'], O['KEY_NEXT'], O['KEY_PREV']
HANDLER = C.CFUNCTYPE(C.c_int, C.c_long, C.c_long)  # an AWTK event handler: (ctx, event)
pytestmark = pytest.mark.usefixtures('stock_gapless')  # Crossfade has stock's Gapless on, as stock's default


class Config:
    """config.ini: toolsReadConfig answers from values, else with the caller's default; what was asked, and
    write_int_config's (key, value)s."""
    def __init__(self, fw, values=None):
        self.values = {k: str(v) for k, v in (values or {}).items()}
        self.asked, self.written = [], []
        fw.mock('toolsReadConfig', self.read)
        fw.mock('write_int_config', lambda v, section, key, *_: self.written.append((C.string_at(key).decode(), C.c_int(v).value)))

    def read(self, path, section, key, out, default, *_):
        key = C.string_at(key).decode()
        self.asked.append(key)
        v = self.values.get(key, C.string_at(default).decode()).encode()
        C.memmove(out, v + b'\0', len(v) + 1)


class Feed(C.Structure):
    _fields_ = [('value', C.c_int), ('unavailable', C.c_int)]


class Shared:
    """The ints in tmpfs demo shares with hciplayer: made under `.tmp`, written whole, mapped and renamed
    into place. files: each renamed path's mapped cell, which reads as the file's zero until written; renamed:
    each rename's (old, new)."""
    def __init__(self, fw):
        self.made, self.files, self.full, self.renamed = {}, {}, False, []
        fw.mock('fw_open', self.open)
        fw.mock('fw_write', lambda fd, data, n, *_: -1 if self.full else n)
        fw.mock('fw_mmap', lambda at, n, prot, flags, fd, *_: C.addressof(self.made[fd][1]))
        fw.mock('fw_rename', self.rename)
        fw.mock('fw_unlink', lambda path, *_: 0 if self.files.pop(C.string_at(path).decode(), None) else -1)

    def open(self, path, *_):
        fd = 10 + len(self.made)
        name = C.string_at(path).decode()
        self.made[fd] = (name, Feed() if name == '/tmp/q2crossfeed.tmp' else C.c_int(0))
        return fd

    def rename(self, old, new, *_):
        old, new = C.string_at(old).decode(), C.string_at(new).decode()
        self.renamed.append((old, new))
        self.files[new] = [cell for path, cell in self.made.values() if path == old][-1]

    def apart(self, path):
        """path was renamed onto from another name in its own folder, so a reader never maps it cut short."""
        return any(n == path and o != n and o.rpartition('/')[0] == n.rpartition('/')[0] for o, n in self.renamed)

    def __getitem__(self, path):
        """The word as its reader sees it: no file reads as 0."""
        return self.files[path].value if path in self.files else 0


def clock(fw, ms):
    """CLOCK_MONOTONIC at ms (now_ms, the clock both sides of the press stamp read)."""
    fw.mock('fw_clock_gettime', lambda kind, ts, *_: C.memmove(ts, struct.pack('<qq', ms // 1000, ms % 1000 * 1000000), 16) and 0)


@pytest.fixture
def low():
    """Records below 2 GB, as every pointer is on the Q2: xfade_poll keeps the two it compares in its key's ints."""
    at, size = 0x30000000, 0x40000
    assert libc.mmap(at, size, 3, 0x100022, -1, 0) == at  # MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE
    yield [at]
    libc.munmap(at, size)


class Fade:
    """A queue playing, Crossfade on at 7 s and stock's Gapless on: the word playback_poll leaves the filter."""
    def __init__(self, fw, mcl, low, values):
        self.fw, self.mcl, self.low, self.keep = fw, mcl, low, []
        self.config = Config(fw, values)
        self.shared = Shared(fw)
        self.deques = Deques(fw)
        self.queue = self.deques.new()
        fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = self.queue
        self.missing, self.empty = {'/tmp/notfile', '/tmp/notsupport'}, set()
        self.status, self.toast = 2, 0  # playing, no modal toast up
        fw.mock('fw_access', self.access)
        fw.mock('fw___xstat', self.stat)
        fw.mock('mclGetPlayStatus', lambda *_: self.status)
        fw.mock('navigator_window_is_exist', lambda name, *_: self.toast and C.string_at(name) == b'msginfo_dialog')
        self.gapless(1)
        self.poll = fw.fn('playback_poll', None)

    def access(self, path, mode, *_):
        """access() as a Q2 answers it: a missing file fails any mode, a mode past R_OK|W_OK|X_OK is EINVAL, and X_OK
        fails on /tmp's files (stock's markers are plain 0644 files, as World's /tmp in test_addon.py; nothing here asks
        it of a folder, which would pass)."""
        name, mode = C.string_at(path).decode(), C.c_int(mode).value  # an int: the register's upper half is no part of it
        if mode & ~7 or name in self.missing:
            return -1
        return -1 if mode & 1 and name.startswith('/tmp/') else 0

    def stat(self, version, path, info, *_):
        """o32's stat: st_size at word 12."""
        C.c_uint.from_address(info + 48).value = 0 if C.string_at(path).decode() in self.empty else 4096
        return 0

    def gapless(self, on):
        C.c_ubyte.from_address(O['MCL_GAPLESS']).value = on

    def song(self, path, album):
        r = self.low[0]
        self.low[0] += 0x60
        for offset, value in ((O['REC_PATH'], path), (O['REC_ALBUM'], album)):
            chars = C.create_string_buffer(value)
            self.keep.append(chars)
            C.c_uint64.from_address(r + offset).value = C.addressof(chars)
        C.c_int.from_address(r + O['REC_TYPE']).value = 8
        return r

    def load(self, *albums, pos=0, paths=None):
        """A track of each album named, its file /m/<album>/<n>.flac unless paths names it."""
        paths = paths or {}
        rows = [self.song(paths.get(i, b'/m/%s/%d.flac' % (a.encode(), i)), a.encode()) for i, a in enumerate(albums)]
        self.deques[self.queue][:] = rows
        self.mcl.pos = pos
        return rows

    def fade(self, pos=None):
        if pos is not None:
            self.mcl.pos = pos
        self.poll()
        return self.shared[XFADE]


@pytest.fixture
def fade(fw, mcl, low):
    return Fade(fw, mcl, low, {'XFADE': 1, 'XFADESEC': 7})


# The policy: a fade only into another album's track, Crossfade and stock's Gapless on.
def test_nothing_playing_on_reads_no_setting_and_makes_no_file(fade):
    fade.load('A')
    fade.poll()
    assert not {'XFADE', 'XFADESEC'} & set(fade.config.asked) and not fade.shared.made


def test_another_albums_next_fades_by_the_saved_seconds_in_ms(fade):
    fade.load('A', 'A', 'B')
    assert fade.fade(0) == 0 and not fade.shared.made  # an album stays gapless, and no file is made for it
    assert fade.fade(1) == 7000 and fade.shared.apart(XFADE)
    assert fade.fade(0) == 0  # written back to none, the file kept


def test_smooth_only_changes_the_curve_of_an_eligible_fade(fw, mcl, low):
    fade = Fade(fw, mcl, low, {'XFADE': 1, 'XFADESEC': 15, 'XFADESMOOTH': 1})
    fade.load('A', 'A', 'B')
    assert fade.fade(0) == 0 and not fade.shared.made
    assert fade.fade(1) == 15000 | 0x4000  # XF_SMOOTH
    fw.fn('pod_click', C.c_int, C.c_void_p, C.c_void_p)(POD['POD_XFADE_SMOOTH'], None)
    assert fade.fade(1) == 15000


def test_switching_crossfade_off_hides_the_curve_but_keeps_its_choice_and_counts_stops(fw, fade):
    fade.load('A', 'B')
    ui, win, view, settings, _ = settings_page(fw, MINIMAL, 'playset_page', 'scroll_view_playset',
                                              XFADE=b'1', XFADESEC=b'7')
    playset(fw, ui, view)
    fw.fn('ringnav_audioset', C.c_int, C.c_void_p, C.c_void_p)(win.addr, None)
    smooth = row(ui, view, 'Smooth Crossfade')
    click(ui, smooth)
    assert settings.written == [('XFADESMOOTH', 1)] and fade.fade() == 7000 | 0x4000
    toggle = fw.fn('crossfade__toggle', C.c_int, C.c_void_p, C.c_void_p)
    toggle(None, None)
    assert not smooth.visible and fade.fade() == 0
    fade.status = 1
    assert fade.fade() == 1 << XF_STOPS
    fade.status = 2
    toggle(None, None)
    assert smooth.visible and switch(smooth) == 'switch_on'
    assert fade.fade() == (1 << XF_STOPS) | 7000 | 0x4000
    assert len(fade.shared.renamed) == 1


def test_the_fade_s_word_is_made_once_however_many_fades_follow(fade):
    """hciplayer maps the file once: made again under its name, a rename would put another inode in its place, and the
    player would read its old one. The word changes in the one file it has."""
    fade.load('A', 'B', 'B', 'C')
    assert [fade.fade(pos) for pos in range(3)] == [7000, 0, 7000]  # another album, the same, another
    assert len(fade.shared.renamed) == 1


def test_a_fade_an_earlier_demo_left_is_gone_before_the_player_can_map_it(fw, fade):
    """Rockbox and back: demo and hciplayer are new, /tmp is not. The player mapped the old word and kept it, fading
    inside an album and cutting a queue's last song short, with Crossfade off too."""
    fade.shared.files[XFADE] = C.c_int(7000)
    fw.fn('xfade_boot', None)()
    assert XFADE not in fade.shared.files
    fade.load('A', 'A', 'B')
    assert fade.fade(0) == 0 and XFADE not in fade.shared.files  # an album stays gapless
    assert fade.fade(1) == 7000 and len(fade.shared.renamed) == 1  # this demo's, the one the player will map


@pytest.mark.parametrize('path', [MONO, SWAP, '/tmp/q2crossfeed', '/tmp/q2nightlisten'])
def test_old_effect_settings_are_gone_before_the_player_can_map_them(fw, fade, path):
    """The player keeps the first file it maps until the next track."""
    fade.shared.files[path] = C.c_int(1)
    fw.fn('xfade_boot', None)()
    assert path not in fade.shared.files


def test_a_fade_s_word_that_cannot_be_mapped_is_never_put_in_place(fw, fade):
    """shared_int renames a word's file into place only once it is mapped: one whose mmap fails is not published (a
    second made later would put another inode under hciplayer's mapping), and the next pass makes it."""
    fade.load('A', 'B')
    fw.mock('fw_mmap', lambda *_: -1)  # MAP_FAILED
    assert fade.fade() == 0 and XFADE not in fade.shared.files and not fade.shared.renamed
    fw.mock('fw_mmap', lambda at, n, prot, flags, fd, *_: C.addressof(fade.shared.made[fd][1]))
    assert fade.fade() == 7000 and len(fade.shared.renamed) == 1


def test_gapless_off_asks_no_fade(fade):
    fade.load('A', 'B')
    assert fade.fade() == 7000
    fade.gapless(0)
    assert fade.fade() == 0
    fade.gapless(1)
    assert fade.fade() == 7000


def test_crossfade_off_makes_no_file(fw, mcl, low):
    fade = Fade(fw, mcl, low, {'XFADE': 0, 'XFADESEC': 7})
    fade.load('A', 'B')
    assert fade.fade() == 0 and not fade.shared.made and not fw.calls('stock_eq_trampoline')


@pytest.mark.parametrize('on', [0, 1])
def test_crossfade_looks_up_each_row_once_when_on_and_neither_when_off(fw, mcl, low, on):
    fade = Fade(fw, mcl, low, {'XFADE': on, 'XFADESEC': 7})
    fade.load('A', 'B')
    poll = fw.fn('xfade_poll', None, C.c_int, C.c_int)
    poll(1, 0)
    poll(1, 0)
    assert [a[1] for _, a in fw.calls('fw_deque_at')] == [0, 1, 0, 1] * on
    assert fade.shared[XFADE] == 7000 * on
    if not on:
        assert not fw.calls('mclGetPlayStatus')


def test_crossfade_off_looks_at_no_file(fw, mcl, low):
    """Off, its default, Crossfade asks nothing of the card or of the player's files: not whether the next song is there
    to fade into, nor at a stop whether a file's error stopped it (the count of stops moves only beside a fade)."""
    fade = Fade(fw, mcl, low, {'XFADE': 0, 'XFADESEC': 7})
    fade.load('A', 'B')
    assert fade.fade() == 0
    fade.status = 1  # stopped
    assert fade.fade() == 0
    looked = {C.string_at(a[0]) for _, a in fw.calls('fw_access')}
    assert not looked & {b'/m/B/1.flac', b'/tmp/notfile', b'/tmp/notsupport'}


def test_the_queues_end_has_no_next_but_repeat_all_wraps(fade):
    fade.load('A', 'B', 'A')
    assert fade.fade(0) == 7000
    assert fade.fade(2) == 0  # List Play's last track: nothing after it
    fade.mcl.mode = 3  # Repeat All: stock preloads position 0
    assert fade.fade(2) == 0  # back to the same album
    fade.load('B', 'A', 'A', pos=2)
    assert fade.fade() == 7000


@pytest.mark.parametrize('name', [b'x.dsf', b'x.DFF', b'x.iso'])
def test_a_dsd_next_never_fades_but_one_going_out_does(fade, name):
    fade.load('A', 'B', 'C', paths={1: b'/m/B/' + name})
    assert fade.fade(1) == 7000  # out of DSD: the filter's to pass through, the next mixes the tail
    assert fade.fade(0) == 0  # into DSD: no filter under it to mix the tail


def test_a_missing_or_empty_next_never_fades(fade):
    fade.load('A', 'B', 'C', 'D', paths={3: b'http://host/d.flac'})
    fade.missing |= {'/m/B/1.flac', 'http://host/d.flac'}
    fade.empty.add('/m/C/2.flac')
    assert fade.fade(2) == 7000  # a URL isn't looked for on the card
    assert fade.fade(0) == 0  # a missing file never plays: that song ends whole
    assert fade.fade(1) == 0  # nor does an empty one


def test_a_next_song_whose_path_has_no_dot_fades(fade):
    """fades_into looks at an extension only when the path has one: an app's URL song has no path at all."""
    fade.load('A', 'B', paths={1: b''})
    assert fade.fade(0) == 7000


def test_a_file_too_big_for_o32s_stat_still_fades(fade):
    fade.load('A', 'B')
    fade.fw.mock('fw___xstat', lambda version, path, info, *_: C.memset(info + 48, 0, 4) and -1)  # EOVERFLOW
    assert fade.fade() == 7000


def test_the_card_is_looked_at_only_when_the_next_track_changes(fw, fade):
    fade.load('A', 'B', 'C')
    looks = lambda: [C.string_at(a[0]) for _, a in fw.calls('fw_access')].count(b'/m/B/1.flac')
    assert fade.fade() == fade.fade() == fade.fade() == 7000 and looks() == 1
    fade.missing.add('/m/B/1.flac')  # gone mid-track: seen at the next change of inputs, not each pass
    assert fade.fade() == 7000 and looks() == 1
    assert fade.fade(1) == 7000 and fade.fade(0) == 0 and looks() == 2


def test_each_stop_moves_the_count_above_the_fade_once(fade):
    fade.load('A', 'B')
    assert fade.fade() == 7000
    fade.status = 1  # stopped
    assert fade.fade() == fade.fade() == 7000 | 1 << XF_STOPS
    fade.status = 2
    assert fade.fade() == 7000 | 1 << XF_STOPS
    fade.status = 3  # paused is no stop
    assert fade.fade() == 7000 | 1 << XF_STOPS
    fade.status = 1
    assert fade.fade() == 7000 | 2 << XF_STOPS


def test_a_file_errors_status_is_no_stop(fade):
    fade.load('A', 'B')
    assert fade.fade() == 7000
    fade.status = 1
    for missing, toast in (({'/tmp/notsupport'}, 0), ({'/tmp/notfile'}, 0), ({'/tmp/notfile', '/tmp/notsupport'}, 1)):
        fade.missing, fade.toast = missing, toast  # the error's file, then stock's modal toast in its place
        assert fade.fade() == 7000
    fade.toast, fade.status = 0, 2  # the next track plays
    assert fade.fade() == 7000
    fade.status = 1  # a real stop after it
    assert fade.fade() == 7000 | 1 << XF_STOPS


def test_a_fade_puts_the_filter_in_the_chain_once_something_plays(fw, fade):
    fade.load('A', 'B')
    chained = fw.var('peq_chained', C.c_int)
    assert fade.fade() == 7000
    fade.status = 1  # stopped: an attach might not stick
    fade.poll()
    assert not fw.calls('stock_eq_trampoline') and chained.value == 0
    fade.status = 2
    fade.poll()
    assert len(fw.calls('stock_eq_trampoline')) == 1 and chained.value == 1


def test_the_count_alone_puts_no_filter_in(fw, fade):
    fade.load('A', 'B')
    chained = fw.var('peq_chained', C.c_int)
    fade.fade()
    fade.status = 1
    fade.fade()
    fade.status = 2
    fade.gapless(0)
    assert fade.fade() == 1 << XF_STOPS
    chained.value = 0  # a new hciplayer, with no filter
    assert fade.fade() == fade.fade() == 1 << XF_STOPS and len(fw.calls('stock_eq_trampoline')) == 1 and chained.value == 0


def test_a_play_next_changes_the_answer_mid_track(fade):
    rows = fade.load('A', 'A', 'A')
    other = fade.song(b'/m/B/9.flac', b'B')
    assert fade.fade(0) == 0
    fade.deques[fade.queue][1:1] = [other]
    assert fade.fade() == 7000
    fade.deques[fade.queue][:] = rows
    assert fade.fade() == 0


def test_a_play_next_that_rewrites_the_next_row_in_place_changes_the_answer(fade):
    """Play Next moves rows' bytes: the next row's address the same, another album's song in it."""
    rows = fade.load('A', 'A')
    assert fade.fade(0) == 0
    for offset, value in ((O['REC_PATH'], b'/m/B/9.flac'), (O['REC_ALBUM'], b'B')):
        chars = C.create_string_buffer(value)
        fade.keep.append(chars)
        C.c_uint64.from_address(rows[1] + offset).value = C.addressof(chars)
    assert fade.fade() == 7000


@pytest.mark.parametrize('next_, shuffled', [(0, 0), (1, 0), (-2, 1)], ids=['a row', 'past the end', 'no draw found'])
def test_a_position_past_the_queue_s_last_row_asks_no_fade(fw, fade, next_, shuffled):
    """xfade_poll's own guards for a position past the queue's end (the player's playback_next gives -1 there): no
    pair of songs, so no fade, whichever next it is handed (-2: shuffle_peek found none)."""
    fade.load('A', 'B')
    assert fade.fade() == 7000
    fade.load('C', pos=1)  # one song now, the position still 1
    fw.fn('xfade_poll', None, C.c_int, C.c_int)(next_, shuffled)
    assert fade.shared[XFADE] == 0


def test_a_file_that_cannot_be_made_is_tried_next_pass(fade):
    fade.load('A', 'B')
    fade.shared.full = True  # a full tmpfs: nothing mapped, nothing stored
    assert fade.fade() == 0 and XFADE not in fade.shared.files
    fade.shared.full = False
    assert fade.fade() == 7000


def test_a_fade_that_cannot_be_made_after_a_pass_that_asked_none_is_tried_next_pass(fade):
    fade.load('A', 'A', 'B')
    assert fade.fade(0) == 0  # an album's next: nothing to make
    fade.shared.full = True
    assert fade.fade(1) == 0 and XFADE not in fade.shared.files
    fade.shared.full = False
    assert fade.fade() == 7000


# Stock Shuffle: its next drawn ahead, counted as another album's.
def shuffled(fade, pool, albums):
    rows = fade.load(*albums)
    fade.mcl.mode = 2
    fade.cells = (C.c_int * len(pool))(*pool)
    C.c_uint64.from_address(O['MCL_POOL']).value = fade.deques.new([C.addressof(fade.cells) + 4 * i for i in range(len(pool))])
    return rows


def test_stock_shuffles_next_fades_whatever_its_album(fade):
    shuffled(fade, range(4), 'AAAA')
    assert fade.fade() == 7000


def test_stock_shuffle_with_nothing_next_asks_no_fade(fade):
    shuffled(fade, range(2), 'AB')
    assert fade.fade() == 7000
    fade.load('A')  # a one-song queue, still stock Shuffle: playback_next has nothing to draw
    assert fade.fade() == 0


def test_stock_shuffle_plays_the_draw_crossfade_asked_about(fw, fade):
    shuffled(fade, range(7), 'AAAAAAA')
    peek = fw.fn('playback_peek', C.c_int, C.c_uint)
    looks = lambda: sum(C.string_at(a[0]).startswith(b'/m/') for _, a in fw.calls('fw_access'))
    drawn = []
    for _ in range(80):
        fade.fade()
        before = looks()
        fade.fade()
        assert looks() == before  # a pass with the same queue keeps its draw: no other next to look for on the card
        drawn.append(peek(0))
        assert peek(0) == -1  # taken once
    assert set(drawn) == set(range(1, 7))  # any of the pool but the playing one


def test_a_draw_on_a_queue_that_changed_is_not_forced(fw, fade):
    rows = shuffled(fade, range(3), 'AAA')
    fade.fade()
    fade.deques[fade.queue][:] = [rows[0], rows[2], rows[1]]
    assert fw.fn('playback_peek', C.c_int, C.c_uint)(0) == -1


def test_a_dsd_draw_asks_no_fade(fw, fade):
    shuffled(fade, [0, 1], 'AB')
    assert fade.fade() == 7000 and fw.fn('playback_peek', C.c_int, C.c_uint)(0) == 1  # the one other track
    fade.deques[fade.queue][1] = fade.song(b'/m/B/x.dsf', b'B')
    assert fade.fade() == 0


def test_under_two_in_the_pool_the_draw_is_unknown_and_still_fades(fw, fade):
    shuffled(fade, [0], 'AA')
    assert fade.fade() == 7000 and fw.fn('playback_peek', C.c_int, C.c_uint)(0) == -1


INI = b'/mnt/data/config.ini'


class Ini:
    """config.ini by file, section and key: a value is found only where it was saved, and a write says where it goes
    (written: value, section, key). Config above answers by key alone."""
    def __init__(self, fw, values):
        self.values, self.written = {k: str(v).encode() for k, v in values.items()}, []
        fw.mock('toolsReadConfig', self.read)
        fw.mock('write_int_config', lambda v, section, key, *_: self.written.append((C.c_int(v).value, C.string_at(section), C.string_at(key))))

    def read(self, path, section, key, out, default, *_):
        v = self.values.get((C.string_at(path), C.string_at(section), C.string_at(key)), C.string_at(default))
        C.memmove(out, v + b'\0', len(v) + 1)


def q2pod(**values):
    return {(INI, b'Q2POD', k.encode()): v for k, v in values.items()}


def test_crossfade_and_its_length_are_read_from_q2pod(fw, mcl, low):
    fade = Fade(fw, mcl, low, {})
    Ini(fw, q2pod(XFADE=1, XFADESEC=7))
    fade.load('A', 'B')
    assert fade.fade(0) == 7000


@pytest.mark.parametrize('section, minutes', [(b'Q2POD', 45), (b'PLAYSET', 30)])
def test_resume_s_minutes_are_read_from_q2pod(fw, section, minutes):
    """45 saved under Q2POD is 45; saved under another section it is not found, and Resume has its half hour."""
    Ini(fw, {(INI, section, b'RESUMEMIN'): 45})
    assert fw.fn('resume_min', C.c_int)() == minutes


@pytest.mark.parametrize('gapless, saved', [(1, []), (0, [(1, b'PLAYSET', b'GAPLESS')])])
def test_boot_reads_and_saves_stock_s_gapless_under_playset(fw, gapless, saved):
    """Stock's own key in stock's own section: one of that name under Q2POD, saying the opposite, is not it."""
    ini = Ini(fw, {**q2pod(XFADE=1, GAPLESS=1 - gapless), (INI, b'PLAYSET', b'GAPLESS'): gapless})
    loaded = []
    fw.mock('config_playmode', lambda *_: loaded.append(list(ini.written)) or 0)
    fw.fn('ringnav_bootmode', C.c_int, C.c_int, C.c_int)(0, 0)
    assert loaded[0] == saved  # before stock loads it


def test_the_page_saves_under_q2pod(fw):
    page = opened(fw, 0, {'XFADE': 1, 'XFADESEC': 5})
    ini = Ini(fw, {})
    page.fire('img_add', CLICK)
    page.fire('img_bootswitch', CLICK)
    page.fire('page', DESTROY)
    assert sorted(ini.written) == [(0, b'Q2POD', b'XFADE'), (6, b'Q2POD', b'XFADESEC')]


# The settings rows: each names its label, so a change on the page shows on it.
def digits(text):
    return ''.join(ch for ch in text if ch.isdigit())


@pytest.mark.parametrize('values, shown', [({'XFADE': 1, 'XFADESEC': 9}, '9'), ({'XFADE': 1, 'XFADESEC': 99}, '5'),
                                           ({'XFADE': 0, 'XFADESEC': 9}, ''), ({}, '')])
def test_the_crossfade_row_shows_its_length_or_off(fw, values, shown):
    assert digits(Page(fw, values).row_text('xfade_row')) == shown


@pytest.mark.parametrize('values, shown', [({}, '30'), ({'RESUMEMIN': '45'}, '45'), ({'RESUMEMIN': '0'}, ''), ({'RESUMEMIN': '5'}, '30')])
def test_the_resume_row_shows_its_minutes_or_off(fw, values, shown):
    assert digits(Page(fw, values).row_text('resume_row')) == shown  # unset, or not 0 and not 20-120 in fives: the default half hour


def test_the_night_shift_row_shows_off_its_temperature_or_auto(fw):
    page = Page(fw, {'NIGHTK': 2700})
    texts = []
    for on in (0, 1, 2):
        fw.fn('night_set', None, C.c_int, C.c_int)(on, 2700)
        texts.append(page.row_text('night_row'))
    assert len(set(texts)) == 3 and [digits(t) for t in texts] == ['', '2700', '']


def test_the_wheel_row_shows_its_sensitivity(fw):
    page = Page(fw, {})
    assert digits(page.row_text('wheel_row')) == '50'  # unset: 50%
    fw.fn('wheel_set_pct', None, C.c_int)(120)
    assert digits(page.row_text('wheel_row')) == '120'


# The page: stock's Boot volume page, re-dressed.
class Page:
    """Stock's Boot volume page as xfade_open finds it once navigator_to has it on top, and the settings rows
    on the window manager. shows: the value stock's slider reads. Laid out as stock's (test/q2emu.py bootvol):
    view_navbar holds the title and img_bootswitch, view_bootvol the slider, +/- and label_vol, and is loaded
    hidden and disabled."""
    NAMES = 'view_navbar img_bootswitch view_bootvol slider_bootvol img_dec img_add label_vol'.split()
    NESTED = {'img_bootswitch', 'slider_bootvol', 'img_dec', 'img_add', 'label_vol'}  # in one of the two views

    def __init__(self, fw, values=None, name=b'bootvol_page', missing=(), opens=True, own=None):
        """own: conftest's st, for a theme with its own slider pages: as stock's navigator loads the page, before it
        returns, setting_edit.c's slider_open, from the loader hook, takes the window (st.slider_win) and makes its caption
        (FINISHED); crossfade.c's open then finds both."""
        self.fw, self.config = fw, Config(fw, values)
        self.top, self.opens, self.own, self.caption = BELOW, opens, own, []
        self.widgets = {n: PAGE + 0x100 + 0x10 * i for i, n in enumerate(self.NAMES) if n not in missing}
        self.title = PAGE + 0x200
        self.rows, self.text, self.images, self.hidden, self.enabled, self.bound = {}, {}, {}, set(), set(), []
        self.hidden.update(w for n, w in self.widgets.items() if n == 'view_bootvol')
        self.shows, self.moved = 0, []
        self.name = C.create_string_buffer(name)
        fw.mock('window_manager', lambda *_: WM)
        fw.mock('window_manager_get_top_window', lambda *_: self.top)
        fw.mock('navigator_to', self.to)
        fw.mock('widget_set_text', lambda w, text, *_: w == CAPTION and self.caption.append(C.wstring_at(text)))
        fw.mock('widget_lookup', self.lookup)
        fw.mock('widget_get_child', lambda w, i, *_: self.title if w == self.widgets.get('view_navbar') and i == 0 else 0)
        fw.mock('widget_get_prop_str', lambda w, key, default, *_:
                C.addressof(self.name) if w == PAGE and C.string_at(key) == b'name' else default)
        fw.mock('widget_get_prop_int', lambda w, key, default, *_:
                self.shows if w == self.widgets.get('slider_bootvol') and C.string_at(key) == b'value' else default)
        fw.mock('widget_set_text_utf8', lambda w, t, *_: self.text.__setitem__(w, C.string_at(t).decode()))
        fw.mock('image_base_set_image', lambda w, image, *_: self.images.__setitem__(w, C.string_at(image).decode()))
        fw.mock('widget_set_visible', lambda w, visible, *_: (self.hidden.discard if visible else self.hidden.add)(w))
        fw.mock('widget_set_enable', lambda w, on, *_: (self.enabled.add if on else self.enabled.discard)(w))
        fw.mock('widget_on', lambda w, event, f, ctx, *_: self.bound.append((w, event, f, ctx)) or len(self.bound))
        fw.mock('widget_set_name', lambda w, row, *_: self.rows.__setitem__(C.string_at(row).decode(), w))
        fw.mock('slider_set_value', lambda w, *_: self.moved.append(w))  # its value is a double, out of the mock's reach

    def to(self, name, *_):
        """Stock's navigator opens the page by its name, nothing for another."""
        if self.opens and C.string_at(name) == b'playset/bootvol_page':
            self.top = PAGE
            if self.own:
                self.own('slider_win', C.c_void_p).value = PAGE
                self.caption.append(FINISHED)

    def lookup(self, parent, name, deep, *_):
        """AWTK's: a name among parent's children, or anywhere under it when deep. A row is in a window, never one
        of the window manager's own children."""
        name = C.string_at(name).decode()
        if parent == PAGE and deep and name == 'caption' and self.own:
            return CAPTION
        if parent == PAGE:
            return self.widgets.get(name, 0) if deep or name not in self.NESTED else 0
        return self.rows.get(name, 0) if parent == WM and deep else 0

    def row_text(self, maker, label=0x7400):
        """A row's maker by name, or auto_row and which of the Autos' four times it is for."""
        if isinstance(maker, tuple):
            self.fw.fn(maker[0], None, C.c_void_p, C.c_int)(label, maker[1])
        else:
            self.fw.fn(maker, None, C.c_void_p)(label)
        return self.text[label]

    def open(self, mode=0):
        return self.fw.fn('xfade_open', C.c_int, C.c_void_p, C.c_void_p)(mode, None)

    def fire(self, widget, event):
        """The handler xfade_open bound for widget's event, as AWTK calls it: with the context it was bound with."""
        w = PAGE if widget == 'page' else self.widgets[widget]
        f, ctx = [(f, ctx) for w_, e, f, ctx in self.bound if (w_, e) == (w, event)][-1]
        return HANDLER(f)(ctx, 0)

    def label(self):
        return self.text[self.widgets['label_vol']]

    def switch(self):
        return self.images.get(self.widgets['img_bootswitch'])

    def key(self, key, top=PAGE):
        return self.fw.fn('xfade_key', C.c_int, C.c_void_p, C.c_uint)(top, key)


def opened(fw, mode=0, values=None):
    page = Page(fw, values)
    assert page.open(mode) == 0 and xf(fw).page == PAGE
    return page


def test_the_page_swaps_stock_boot_volumes_handlers_for_its_own(fw):
    page = opened(fw, 0, {'XFADE': 1, 'XFADESEC': 5})
    w = page.widgets
    stock = {(w['img_bootswitch'], CLICK, O['BOOTVOL_SWITCH']), (w['img_dec'], CLICK, O['BOOTVOL_DEC']),
             (w['img_add'], CLICK, O['BOOTVOL_ADD']), (w['slider_bootvol'], CHANGING, O['BOOTVOL_CHANGING']),
             (w['slider_bootvol'], CHANGED, O['BOOTVOL_CHANGED'])}
    assert {(a[0], a[1], a[2]) for _, a in fw.calls('widget_off_by_func')} == stock
    assert all(a[3] == PAGE for _, a in fw.calls('widget_off_by_func'))  # stock bound each with the window
    assert {(b[0], b[1]) for b in page.bound} == {(x, e) for x, e, _ in stock} | {(PAGE, DESTROY)}
    assert not {b[2] for b in page.bound} & {f for _, _, f in stock}
    assert w['view_bootvol'] in page.enabled and w['view_bootvol'] not in page.hidden  # touch reaches the slider (#140)
    is_page = fw.fn('xfade_page', C.c_int, C.c_void_p)
    assert is_page(PAGE) == 1 and is_page(BELOW) == 0 and is_page(0) == 0


# Each row's words and the page it opens, its title, value and switch, as docs/internals.md and the emulator's run of
# these pages (test/scenarios/settings_rows.py) have them.
ROWS = [(0, 'xfade_row', {'XFADE': 1, 'XFADESEC': 5}, 'Crossfade: 5 s', 'Crossfade', '5 s', 'switch_on'),
        (0, 'xfade_row', {'XFADE': 0, 'XFADESEC': 5}, 'Crossfade: Off', 'Crossfade', 'Off', 'switch_off'),
        (1, 'wheel_row', {}, 'Wheel Sensitivity: 50%', 'Wheel Sensitivity', '50%', None),
        (2, 'resume_row', {}, 'Resume Songs: 30 min', 'Resume Songs', '30 min', None),
        (2, 'resume_row', {'RESUMEMIN': '0'}, 'Resume Songs: Off', 'Resume Songs', 'Off', None),
        (3, 'night_row', {'NIGHTSHIFT': 0}, 'Night Shift: Off', 'Night Shift', 'Off', 'switch_off'),
        (3, 'night_row', {'NIGHTSHIFT': 1}, 'Night Shift: 3400K', 'Night Shift', '3400K', 'switch_on'),
        (3, 'night_row', {'NIGHTSHIFT': 2}, 'Night Shift: Auto', 'Night Shift', 'Auto', 'switch_on'),
        (4, ('auto_row', 0), {}, 'Auto From: 7:00 PM', 'Auto From', '7:00 PM', None),
        (4, ('auto_row', 0), {'NIGHTFROM': 0}, 'Auto From: 12:00 AM', 'Auto From', '12:00 AM', None),
        (5, ('auto_row', 1), {}, 'Auto Until: 7:00 AM', 'Auto Until', '7:00 AM', None),
        (5, ('auto_row', 1), {'NIGHTUNTIL': 1235}, 'Auto Until: 12:35 PM', 'Auto Until', '12:35 PM', None),
        (6, ('auto_row', 2), {}, 'Auto From: 7:00 AM', 'Auto From', '7:00 AM', None),
        (7, ('auto_row', 3), {'LIGHTUNTIL': 2015}, 'Auto Until: 8:15 PM', 'Auto Until', '8:15 PM', None)]


@pytest.mark.parametrize('mode, maker, values, row, title, value, switch', ROWS)
def test_each_row_opens_the_page_under_its_own_name(fw, mode, maker, values, row, title, value, switch):
    page = Page(fw, values)
    assert page.row_text(maker) == row
    assert page.open(mode) == 0 and (page.text[page.title], page.label()) == (title, value)
    assert (page.widgets['img_bootswitch'] in page.hidden) == (switch is None) and switch in (None, page.switch())


def test_under_classic_the_page_shows_its_value_where_boot_volume_s_number_is_hidden(fw):
    """Classic's slider pages hide stock's number on all but Balance (slider_open's hide list): the page shows it
    again for its own value."""
    page = Page(fw, {'THEME': 1, 'XFADE': 1, 'XFADESEC': 5})
    page.hidden.add(page.widgets['label_vol'])  # as slider_open leaves it under Classic
    assert page.open(0) == 0
    assert page.widgets['label_vol'] not in page.hidden and page.label() == '5 s'


@pytest.mark.parametrize('how', ['name', *Page.NAMES])
def test_a_page_that_is_not_boot_volume_is_closed(fw, how):
    page = Page(fw, {}, name=b'other_page' if how == 'name' else b'bootvol_page', missing=() if how == 'name' else (how,))
    assert page.open() == 0
    assert [a[0] for _, a in fw.calls('window_close')] == [PAGE] and not page.bound
    assert fw.fn('xfade_page', C.c_int, C.c_void_p)(PAGE) == 0


def test_a_page_that_never_opened_is_left_alone(fw):
    page = Page(fw, {}, opens=False)
    assert page.open() == 0 and not fw.calls('window_close') and not page.bound and xf(fw).page is None


def test_an_open_page_is_not_opened_again(fw):
    page = opened(fw)
    assert page.open(2) == 0 and len(fw.calls('navigator_to')) == 1 and xf(fw).ctx == 0


@pytest.mark.parametrize('mode, hint', [(0, 'Press Centre to Turn On or Off'), (3, 'Press Centre to Change Mode'), (1, None), (2, None)],
                         ids=['crossfade', 'night shift', 'wheel sensitivity', 'resume songs'])
def test_a_page_with_a_switch_says_what_centre_does_where_the_theme_has_its_own_slider_pages(fw, st, mode, hint):
    """Crossfade's and Night Shift's Centre stays on the page and switches: their caption says so. Wheel Sensitivity
    and Resume Songs have no switch: their Centre goes back, as slider_open's caption says."""
    page = Page(fw, {'THEME': 1, 'XFADE': 1, 'XFADESEC': 5}, own=st)  # Classic: its own slider pages
    assert page.open(mode) == 0
    assert page.caption[-1:] == [hint or FINISHED]


@pytest.mark.parametrize('mode', [0, 3], ids=['crossfade', 'night shift'])
def test_a_change_on_a_switched_page_repaints_its_tray(fw, st, mode):
    """The value and the switch are drawn on the page's tray: a change repaints it, once (slider_tray_dirty, today an
    invalidate of the page, which this holds)."""
    page = Page(fw, {'THEME': 1, 'XFADE': 1, 'XFADESEC': 5}, own=st)
    page.open(mode)
    repaints = lambda: [a for _, a in fw.calls('widget_invalidate_force') if a[0] == PAGE]
    before = len(repaints())
    assert page.key(NEXT) == 1 and len(repaints()) == before + 1


@pytest.mark.parametrize('mode', [1, 2], ids=['wheel sensitivity', 'resume songs'])
def test_a_change_on_a_page_without_a_switch_repaints_no_tray(fw, st, mode):
    """The tray is the switch's: slider_tray_dirty repaints it for a hidden switch whose image change repaints nothing
    (setting_edit.c), and the page's painter draws the switch there only while it shows (classic_pages.c). Wheel
    Sensitivity's and Resume Songs' pages have none, so nothing is drawn there and a change repaints no tray."""
    page = Page(fw, {'THEME': 1, 'XFADE': 1, 'XFADESEC': 5}, own=st)
    page.open(mode)
    repaints = lambda: [a for _, a in fw.calls('widget_invalidate_force') if a[0] == PAGE]
    before = len(repaints())
    assert page.key(NEXT) == 1 and len(repaints()) == before


@pytest.mark.parametrize('mode, values', [(0, {'XFADE': 1, 'XFADESEC': 15}), (3, {'NIGHTSHIFT': 1, 'NIGHTK': 2000})],
                         ids=['crossfade at its longest', 'night shift at its warmest'])
def test_a_tick_past_the_slider_s_end_changes_nothing_and_repaints_nothing(fw, st, mode, values):
    """A tick the slider can't follow past its end is no change: nothing is repainted, neither the tray (a change's,
    slider_tray_dirty) nor, for Night Shift, the whole screen (night_set: every change repaints it)."""
    page = Page(fw, {'THEME': 1, **values}, own=st)
    page.open(mode)
    before = len(fw.calls('widget_invalidate_force'))
    assert page.key(NEXT) == 1 and len(fw.calls('widget_invalidate_force')) == before


def test_plus_and_minus_play_each_step_and_the_close_saves_the_last(fw):
    page = opened(fw, 0, {'XFADE': 1, 'XFADESEC': 5})
    page.fire('img_add', CLICK)
    assert xf(fw).seconds == 6 and not page.config.written and '6' in page.label()
    page.fire('img_dec', CLICK), page.fire('img_dec', CLICK)
    assert xf(fw).seconds == 4 and not page.config.written and '4' in page.label()
    page.fire('page', DESTROY)
    assert page.config.written == [('XFADESEC', 4)]  # XFADE didn't change: not written


def test_the_switch_turns_it_on_and_off_and_keeps_the_length(fw):
    page = opened(fw, 0, {'XFADE': 0, 'XFADESEC': 8})
    assert (page.label(), page.switch()) == ('Off', 'switch_off')
    page.fire('img_bootswitch', CLICK)
    assert xf(fw).on == 1 and (page.label(), page.switch()) == ('8 s', 'switch_on')
    page.fire('img_bootswitch', CLICK)
    assert (page.label(), page.switch()) == ('Off', 'switch_off')
    page.fire('page', DESTROY)
    assert not page.config.written  # back where it began: nothing to save


def test_a_drag_plays_each_value_and_saves_once_the_page_closes(fw):
    page = opened(fw, 0, {'XFADE': 1, 'XFADESEC': 5})
    for value in (9, 11):
        page.shows = value
        page.fire('slider_bootvol', CHANGING)
        assert xf(fw).seconds == value and str(value) in page.label()
    page.fire('slider_bootvol', CHANGED)
    assert not page.config.written
    page.fire('page', DESTROY)
    assert page.config.written == [('XFADESEC', 11)]


def test_width_previews_the_wheel_and_touch_and_only_saves_on_close(fw):
    shared = Shared(fw)
    page = opened(fw, 8)
    assert page.text[page.title] == 'Stereo Width' and page.label() == '100%'
    assert [fw.doubles(f'slider_set_{k}')[-1] for k in ('min', 'max', 'step', 'value')] == [0, 20, 1, 10]
    before = len(fw.calls('widget_lookup'))
    page.key(NEXT)
    rows = {C.string_at(args[1]) for _, args in fw.calls('widget_lookup')[before:]}
    assert rows == {b'label_xfade', b'label_wheel', b'label_resumemin'}
    assert page.label() == '105%' and shared['/tmp/q2crossfeed'] == 17 << 3
    for pos in (*range(21), 15):
        page.shows = pos
        page.fire('slider_bootvol', CHANGING)
        saved = pos // 2 + (11 if pos % 2 else 0)
        assert page.label() == f'{50 + 5 * pos}%' and shared['/tmp/q2crossfeed'] == (0 if pos == 10 else (saved + 1) << 3)
    assert not page.config.written
    page.fire('page', DESTROY)
    assert page.config.written == [('STEREOWIDTH', 18)]


@pytest.mark.parametrize('power, room, key', [
    (1, 3, 'DSEFBIAS'), (1, 4, 'DSESTBIAS'), (1, 7, 'DSEDIRBIAS'), (0, 3, 'WIDTHBIAS'), (2, 4, 'WIDTHBIAS'),
])
def test_auto_bias_previews_every_step_and_saves_only_the_active_mix(fw, power, room, key):
    from test_headset import BLUETOOTH
    shared = Shared(fw)
    fw.mock('mclGetOutputWay', lambda *_: BLUETOOTH)
    page = opened(fw, 8, dict(SURROUND=power, DSEXROOM=room, CROSSFEED=2, WIDTHMODE=2, STEREOWIDTH=9, **{key: 21}))
    assert page.text[page.title] == 'Auto Width Bias' and page.label() == '0'
    base = (31 << 3) | 256
    if power == 1:
        base |= 4 | (1 << 9) | ((5 if room == 7 else room) << 11) | (1 << 14)
    else:
        base |= 2
    for pos in range(-1, 22):
        page.shows = pos
        page.fire('slider_bootvol', CHANGING)
        points = max(-10, min(10, pos - 10))
        assert page.label() == (f'+{points}' if points > 0 else str(points))
        assert shared['/tmp/q2crossfeed'] == base | ((points if points >= 0 else 10 - points) << 16)
    assert page.key(NEXT) and page.label() == '+10' and not page.config.written
    assert page.key(PREV) and page.label() == '+9'
    assert fw.fn('pod_value', C.c_int, C.c_int)(POD['POD_WIDTH']) == 9
    fw.fn('xfade_save', None)()
    page.fire('page', DESTROY)
    assert page.config.written == [(key, 9)]


def test_failed_bias_save_restores_the_preview_without_changing_manual_width(fw):
    shared = Shared(fw)
    page = opened(fw, 8, dict(WIDTHMODE=2, WIDTHBIAS=11, STEREOWIDTH=3))
    assert page.label() == '-1' and page.key(NEXT) and page.label() == '0'
    auto = (31 << 3) | 256
    assert shared['/tmp/q2crossfeed'] == auto
    fw.mock('write_int_config', lambda *_: -1)
    page.fire('page', DESTROY)
    assert shared['/tmp/q2crossfeed'] == auto | (11 << 16)
    assert fw.fn('pod_value', C.c_int, C.c_int)(POD['POD_WIDTH']) == 3


@pytest.mark.parametrize('fail', [False, True])
def test_room_width_saves_the_shared_setting_and_rolls_back_on_error(fw, fail):
    shared = Shared(fw)
    page = opened(fw, 8, {'SURROUND': 1, 'DSESTDSP': 69, 'STEREOWIDTH': 17})
    assert page.label() == '115%'
    page.key(NEXT)
    assert page.label() == '120%' and not page.config.written
    if fail:
        fw.mock('write_int_config', lambda *_: -1)
    page.fire('page', DESTROY)
    assert page.config.written == ([] if fail else [('STEREOWIDTH', 7)])
    assert shared['/tmp/q2crossfeed'] == ((18 if fail else 8) << 3) | 256 | 512


@pytest.mark.parametrize('before, mode, word', [(5, 0, 0), (18, 0, 19 << 3), (5, 1, 0), (18, 1, 256 | (19 << 3))])
def test_a_width_the_flash_refuses_goes_back_to_the_saved_one_and_says_so(fw, before, mode, word):
    shared, toasts = Shared(fw), []
    page = opened(fw, 8, {'STEREOWIDTH': before, 'WIDTHMODE': mode})
    fw.mock('navigator_to_with_context', lambda name, info, *_: toasts.append(C.string_at(info + 8)) and 0)
    fw.mock('write_int_config', lambda *_: -1)
    page.key(NEXT)
    assert shared['/tmp/q2crossfeed'] not in (word, 0)
    assert shared['/tmp/q2crossfeed'] & 256 == mode << 8
    page.fire('page', DESTROY)
    assert toasts == [b'Could not save setting']
    assert shared['/tmp/q2crossfeed'] == word  # heard at once, not after the next start


def test_a_drag_to_off_keeps_the_length_for_the_switch(fw):
    page = opened(fw, 0, {'XFADE': 1, 'XFADESEC': 6})
    page.shows = 0
    page.fire('slider_bootvol', CHANGING), page.fire('slider_bootvol', CHANGED)
    assert xf(fw).on == 0
    page.fire('img_bootswitch', CLICK)
    assert (xf(fw).on, xf(fw).seconds) == (1, 6)
    page.fire('page', DESTROY)
    assert not page.config.written


def test_a_drag_whose_release_never_came_saves_as_the_page_closes(fw):
    page = opened(fw, 0, {'XFADE': 1, 'XFADESEC': 5})
    page.shows = 9
    page.fire('slider_bootvol', CHANGING)
    page.fire('img_bootswitch', CLICK)
    assert not page.config.written
    page.fire('page', DESTROY)
    assert page.config.written == [('XFADE', 0), ('XFADESEC', 9)]


def test_closing_the_page_mid_drag_saves_and_lets_it_go(fw):
    page = opened(fw, 0, {'XFADE': 1, 'XFADESEC': 5})
    page.shows = 12
    page.fire('slider_bootvol', CHANGING)
    page.fire('page', DESTROY)
    assert page.config.written == [('XFADESEC', 12)]
    assert fw.fn('xfade_page', C.c_int, C.c_void_p)(PAGE) == 0 and page.key(NEXT) == 0
    page.top = BELOW  # the page gone, Playback is on top again
    assert page.open(1) == 0 and xf(fw).ctx == 1  # opens again, for another row


# Each guise: its row, its values in config.ini, where 30 ticks start (each one a change: up 10, down 10, up 10)
# and the keys a close then writes, only those that changed.
GUISES = [(0, {'XFADE': 1, 'XFADESEC': 5}, [('XFADESEC', 15)]),
          (1, {'WHEELSENSITIVITY': '100'}, [('WHEELSENSITIVITY', 200)]),
          (2, {'RESUMEMIN': '30'}, [('RESUMEMIN', 80)]),
          (3, {'NIGHTSHIFT': 1, 'NIGHTK': 4000}, [('NIGHTK', 3000)])]


def thirty_ticks(page):
    """Up 10, down 10, up 10, by the wheel: each tick a new value, played or shown at once."""
    live = []
    for key in [NEXT] * 10 + [PREV] * 10 + [NEXT] * 10:
        assert page.key(key) == 1
        live.append(page.label())
    assert len(set(live[:10])) == 10  # each tick shown, and played: the page's value is the one in use
    return live


@pytest.mark.parametrize('mode, values, saved', GUISES)
def test_thirty_ticks_write_nothing_until_the_page_closes_then_only_what_changed(fw, mode, values, saved):
    page = opened(fw, mode, values)
    thirty_ticks(page)
    assert not page.config.written and not fw.calls('write_int_config')
    page.fire('page', DESTROY)
    assert page.config.written == saved


@pytest.mark.parametrize('mode, values, saved', GUISES)
def test_a_turn_that_ends_where_it_began_writes_nothing(fw, mode, values, saved):
    page = opened(fw, mode, values)
    for key in [NEXT] * 10 + [PREV] * 10:
        page.key(key)
    page.fire('page', DESTROY)
    assert not page.config.written


@pytest.mark.parametrize('end', ['clean_end', 'standby'])
@pytest.mark.parametrize('mode, values, saved', GUISES)
def test_a_value_set_with_the_page_open_is_saved_at_an_end_and_before_standby(fw, mode, values, saved, end):
    """Power held with the page open (power-off, Restart, a firmware update: ringnav_clean_end), or Standby."""
    page = opened(fw, mode, values)
    thirty_ticks(page)
    if end == 'standby':
        fw.mock('stock_standby_trampoline', lambda *_: page.config.written.append('suspend') and 0)
        fw.fn('ringnav_standby', C.c_int)()
        assert page.config.written == saved + ['suspend']
    else:
        fw.fn('ringnav_clean_end', None)()
        assert page.config.written == saved
    page.fire('page', DESTROY)  # closed later: saved already
    assert page.config.written[-1] in ('suspend', saved[-1]) and len(page.config.written) == len(saved) + (end == 'standby')


@pytest.mark.parametrize('mode, values, keys', [
    (0, {'XFADE': 0, 'XFADESEC': 5}, ['XFADE', 'XFADESEC']),
    (3, {'NIGHTSHIFT': 0, 'NIGHTK': 3000}, ['NIGHTSHIFT', 'NIGHTK'])])
@pytest.mark.parametrize('failed', [0, 1])
def test_closing_the_editor_retries_only_the_key_standby_could_not_save(fw, mode, values, keys, failed):
    page = opened(fw, mode, values)
    page.key(NEXT)
    attempts = []

    def write(value, group, name, *_):
        attempts.append((C.string_at(name).decode(), value))
        return -1 if len(attempts) == failed + 1 else 0

    fw.mock('write_int_config', write)
    fw.fn('ringnav_standby', C.c_int)()
    assert [key for key, _ in attempts] == keys
    page.fire('page', DESTROY)
    assert attempts[2:] == [attempts[failed]]


def test_a_change_left_on_the_page_after_reset_settings_removed_config_ini_is_dropped(fw):
    """Reset Settings Only removes config.ini before its reboot: stock's writer would make a file of that one key,
    every other setting at its default from the next start."""
    page = opened(fw, 0, {'XFADE': 1, 'XFADESEC': 5})
    page.key(NEXT)
    fw.mock('fw_access', lambda path, *_: -(C.string_at(path) == b'/mnt/data/config.ini'))
    fw.fn('ringnav_clean_end', None)()  # the reboot's
    assert not page.config.written


@pytest.mark.parametrize('key, invalid', [('MONO', 4), ('SWAPLR', 2)])
def test_mono_or_swap_out_of_range_is_off(fw, key, invalid):
    Config(fw, {key: invalid})
    assert fw.fn('opt_on', C.c_int, C.c_int)(key == 'SWAPLR') == 0


def test_crossfade_set_past_1_is_off(fw):
    opened(fw, 0, {'XFADE': 2, 'XFADESEC': 5})
    assert xf(fw).on == 0


def test_with_no_page_open_an_end_writes_nothing_of_it(fw):
    page = opened(fw, 0, {'XFADE': 1, 'XFADESEC': 5})
    page.key(NEXT)
    page.fire('page', DESTROY)
    fw.fn('ringnav_clean_end', None)()
    assert page.config.written == [('XFADESEC', 6)]


@pytest.mark.parametrize('mode', [1, 2, 3], ids=['wheel sensitivity', 'resume songs', 'night shift'])
def test_with_no_page_open_an_end_writes_nothing_of_any_page(fw, mode):
    """xfade_save saves a page's choice at its close, or at an end with it open: once it has closed, an end writes
    nothing more, whichever page it was."""
    page = opened(fw, mode, {'XFADE': 1, 'XFADESEC': 5, 'NIGHTSHIFT': 1, 'NIGHTK': 3000})
    page.fire('page', DESTROY)
    written = list(page.config.written)
    fw.fn('ringnav_clean_end', None)()
    assert page.config.written == written


def test_the_slider_moves_only_to_a_new_value_and_its_own_move_is_no_release(fw):
    page = Page(fw, {'XFADE': 1, 'XFADESEC': 5})
    page.shows = 5
    assert page.open() == 0 and not page.moved
    page.shows = 2  # stale: it still shows a value the page left

    def set_value(w, *_):  # AWTK's slider sends value-changed for a set too
        page.moved.append(w)
        page.fire('slider_bootvol', CHANGED)
    fw.mock('slider_set_value', set_value)
    page.fire('img_add', CLICK)
    # moved once, to the new length; its own value-changed (the stale 2) taken for no release
    assert len(page.moved) == 1 and xf(fw).seconds == 6 and not page.config.written


@pytest.mark.parametrize('mode, shown', [(0, 'Crossfade: 6 s'), (1, 'Wheel Sensitivity: 60%'), (2, 'Resume Songs: 35 min'),
                                         (3, 'Night Shift: 2900K'), (4, 'Auto From: 7:05 PM'),
                                         (5, 'Auto Until: 7:05 AM'), (6, 'Auto From: 7:05 AM'),
                                         (7, 'Auto Until: 7:05 PM')])
def test_the_rows_follow_the_page(fw, mode, shown):
    """Plus on each guise's page shows at once on its own row, and on no other."""
    page = Page(fw, {'XFADE': 1, 'XFADESEC': 5, 'NIGHTSHIFT': 1, 'NIGHTK': 3000})
    makers = ('xfade_row', 'wheel_row', 'resume_row', 'night_row', *(('auto_row', i) for i in range(4)))
    rows = {maker: 0x7300 + 0x10 * i for i, maker in enumerate(makers)}
    for maker, label in rows.items():
        page.row_text(maker, label)
    menu = page.row_text('night_menu_row', 0x7400)  # Display's Night Shift row, under its page: it reads as that page's
    before = {maker: page.text[label] for maker, label in rows.items()}
    assert page.open(mode) == 0
    page.fire('img_add', CLICK)
    after = {maker: page.text[label] for maker, label in rows.items()}
    assert menu == before['night_row'] and page.text[0x7400] == after['night_row']
    assert after.pop(makers[mode]) == shown and before.pop(makers[mode]) != shown and after == before


def test_the_wheel_sets_the_sensitivity_a_ten_a_tick(fw):
    page = opened(fw, 1, {'WHEELSENSITIVITY': '190'})
    pct = fw.fn('wheel_pct', C.c_int)
    assert page.key(NEXT) == 1 and pct() == 200 and '200' in page.label()
    assert page.key(NEXT) == 1 and pct() == 200  # its top
    assert page.key(PREV) == 1 and page.key(PREV) == 1 and pct() == 180 and not page.config.written
    assert page.key(CENTER) == 0  # no switch: Centre is stock's, which goes back
    page.fire('page', DESTROY)
    assert page.config.written == [('WHEELSENSITIVITY', 180)]


def test_resume_songs_steps_in_fives_down_to_off(fw):
    page = opened(fw, 2, {'RESUMEMIN': '25'})
    page.fire('img_add', CLICK)
    assert xf(fw).rs_min == 30 and '30' in page.label()
    page.key(PREV), page.key(PREV)
    assert xf(fw).rs_min == 20
    page.key(PREV)
    assert xf(fw).rs_min == 0 and not any(c.isdigit() for c in page.label()) and not page.config.written
    page.fire('page', DESTROY)
    assert page.config.written == [('RESUMEMIN', 0)]


def test_night_shifts_switch_cycles_off_on_and_auto(fw):
    page = opened(fw, 3, {'NIGHTSHIFT': 0, 'NIGHTK': 3000})
    seen = [(page.label(), page.switch())]
    for _ in range(3):
        page.fire('img_bootswitch', CLICK)
        seen.append((page.label(), page.switch()))
    page.fire('page', DESTROY)
    assert not page.config.written  # Off again, as it opened: nothing to save
    assert seen == [('Off', 'switch_off'), ('3000K', 'switch_on'), ('Auto', 'switch_on'), ('Off', 'switch_off')]


def test_night_shifts_wheel_warms_a_step_a_tick_and_turns_it_on(fw):
    page = opened(fw, 3, {'NIGHTSHIFT': 0, 'NIGHTK': 3000})
    kelvin = fw.fn('night_kelvin', C.c_int)
    assert page.key(NEXT) == 1
    one = kelvin()
    assert one < 3000 and fw.fn('night_on', C.c_int)() == 1 and str(one) in page.label()
    assert page.key(NEXT) == 1 and 3000 - kelvin() == 2 * (3000 - one) and str(kelvin()) in page.label()


@pytest.mark.parametrize('mode, key, other', [(4, 'NIGHTFROM', 1), (5, 'NIGHTUNTIL', 0), (6, 'LIGHTFROM', 3),
                                              (7, 'LIGHTUNTIL', 2)])
def test_night_shift_s_times_step_five_minutes_a_tick_and_stop_at_the_day_s_ends(fw, mode, key, other):
    page = opened(fw, mode, {key: 2345})
    at = fw.fn('auto_time', C.c_int, C.c_int)
    time, kept = (lambda: at(mode - 4)), at(other)
    assert page.key(NEXT) == 1 and time() == 23 * 60 + 50 and page.label() == '11:50 PM'
    page.fire('img_add', CLICK)
    assert time() == 23 * 60 + 55  # the day's last
    assert page.key(NEXT) == 1 and time() == 23 * 60 + 55
    page.fire('img_dec', CLICK), page.key(PREV)
    assert time() == 23 * 60 + 45 and at(other) == kept and not page.config.written
    assert page.key(CENTER) == 0  # no switch: Centre is stock's, which goes back
    page.fire('page', DESTROY)
    assert page.config.written == []  # 23:45 again, as it opened
    page = opened(fw, mode, {key: 2345})
    page.shows = 0
    page.fire('slider_bootvol', CHANGING)
    assert time() == 0 and page.key(PREV) == 1 and time() == 0 and page.label() == '12:00 AM'
    for _ in range(19):
        page.key(NEXT)
    page.fire('page', DESTROY)
    assert page.config.written == [(key, 135)]  # 1:35, the clock's digits


@pytest.mark.parametrize('mode, section, key', [(4, 'Q2POD', 'NIGHTFROM'), (5, 'Q2POD', 'NIGHTUNTIL'),
                                               (6, 'IPOD', 'LIGHTFROM'), (7, 'IPOD', 'LIGHTUNTIL')])
def test_closing_the_editor_retries_an_auto_time_that_failed_to_save_at_standby(fw, mode, section, key):
    page = opened(fw, mode, {key: 700})
    attempts = []
    def write(value, group, name, *_):
        attempts.append((C.string_at(group).decode(), C.string_at(name).decode(), value))
        return -1 if len(attempts) == 1 else 0
    fw.mock('write_int_config', write)
    for _ in range(6):
        page.key(PREV)
    fw.fn('ringnav_standby', C.c_int)()
    assert attempts == [(section, key, 630)]
    page.fire('page', DESTROY)
    assert attempts == [(section, key, 630)] * 2
    fw.fn('night_save', None)()
    assert attempts == [(section, key, 630)] * 2


def test_a_tick_past_the_day_s_end_keeps_a_later_time_that_was_saved(fw):
    page = opened(fw, 4, {'NIGHTFROM': 2359})
    assert page.key(NEXT) == 1 and fw.fn('auto_time', C.c_int, C.c_int)(0) == 23 * 60 + 59
    page.fire('page', DESTROY)
    assert page.config.written == []


@pytest.mark.parametrize('at, lands', [(1293, '9:30 PM'), (1298, '9:45 PM'), (3, '12:00 AM'), (1435, '11:45 PM')])
def test_a_drag_on_night_shift_s_times_lands_on_a_quarter_hour(fw, at, lands):
    page = opened(fw, 4, {})
    page.shows = at
    page.fire('slider_bootvol', CHANGING)
    assert page.label() == lands


def test_night_shift_s_hours_read_as_the_clock_does_in_24_hour_time(fw):
    fw.var('g_time24h_flag', C.c_ubyte).value = 1
    page = Page(fw, {'NIGHTUNTIL': 700})
    assert page.row_text(('auto_row', 0)) == 'Auto From: 19:00'
    assert page.row_text(('auto_row', 1)) == 'Auto Until: 07:00'
    assert page.open(5) == 0 and page.label() == '07:00'


@pytest.mark.parametrize('kelvin, tick', [(2000, NEXT), (5000, PREV)], ids=['warmest', 'coolest'])
def test_a_wheel_tick_past_night_shift_s_end_still_turns_it_on(fw, kelvin, tick):
    """A move turns Night Shift on (crossfade.c take): one that can't go past its end too, its temperature kept."""
    page = opened(fw, 3, {'NIGHTSHIFT': 0, 'NIGHTK': kelvin})
    assert page.key(tick) == 1
    assert fw.fn('night_on', C.c_int)() == 1 and fw.fn('night_kelvin', C.c_int)() == kelvin


# The slider in each guise: its range, its step and the value it is put at, stock's setters' doubles (Fw.doubles).
# docs/internals.md: Crossfade 1-15 s, 0 its Off; Wheel Sensitivity 10-200% in tens; Resume Songs 20-120 min in fives
# and Off below, its notch crossfade.c's RS_MIN - 5; Night Shift 5000K at the left to 2000K at the right, 100K a
# step, the slider's 0 to 30 as test/scenarios/settings_rows.py moves it.
@pytest.mark.parametrize('mode, low, high, step, at, ends', [(0, 0, 15, 1, 5, ('Off', '15 s')),
                                                           (1, 10, 200, 10, 50, ('10%', '200%')),
                                                           (2, 15, 120, 5, 30, ('Off', '120 min')),
                                                           (3, 0, 30, 1, 26, ('5000K', '2000K')),
                                                           (4, 0, 1435, 5, 1140, ('12:00 AM', '11:45 PM')),
                                                           (5, 0, 1435, 5, 420, ('12:00 AM', '11:45 PM')),
                                                           (6, 0, 1435, 5, 420, ('12:00 AM', '11:45 PM')),
                                                           (7, 0, 1435, 5, 1140, ('12:00 AM', '11:45 PM'))])
def test_the_slider_spans_its_guise_s_values(fw, mode, low, high, step, at, ends):
    page = Page(fw, {'XFADE': 1, 'XFADESEC': 5, 'NIGHTSHIFT': 1, 'NIGHTK': 2400})
    page.shows = -1
    assert page.open(mode) == 0
    setters = ('slider_set_min', 'slider_set_max', 'slider_set_step', 'slider_set_value')
    assert [fw.doubles(f) for f in setters] == [[low], [high], [step], [at]]
    assert {a[0] for f in setters for _, a in fw.calls(f)} == {page.widgets['slider_bootvol']}
    for value, word in zip((low, high), ends):
        page.shows = value
        page.fire('slider_bootvol', CHANGING)
        assert page.label() == word


# Crossfade fades only with stock's Gapless on: turning it on turns Gapless on, as Gapless's row does, and while it
# is on Gapless's row stays on.
@pytest.fixture
def gapless(fw, stock_gapless):
    """Stock's Gapless byte, off; mclSetGaplessMode, its setter, stores it."""
    stock_gapless.value = 0
    fw.mock('mclSetGaplessMode', lambda on, *_: setattr(stock_gapless, 'value', on) or 1)
    return stock_gapless


GAPLESS_SW = 0x7500


def turned_on(page, fw, route):
    if route == 'switch':
        page.fire('img_bootswitch', CLICK)
    elif route == 'plus':
        page.fire('img_add', CLICK)
    elif route == 'wheel':
        assert page.key(NEXT) == 1
    elif route == 'drag':  # held: the fade plays at once, its value saved as the page closes
        page.shows = 4
        page.fire('slider_bootvol', CHANGING)
    else:
        centre = Centre(fw)
        page.key(CENTER)
        centre.fire()


@pytest.mark.parametrize('route', ['switch', 'centre', 'plus', 'wheel', 'drag'])
def test_turning_crossfade_on_any_way_turns_stocks_gapless_on_as_its_row_does(fw, gapless, route):
    page = opened(fw, 0, {'XFADE': 0, 'XFADESEC': 5})
    page.rows['img_gapless7'] = GAPLESS_SW
    turned_on(page, fw, route)
    assert xf(fw).on == 1 and gapless.value == 1 and page.images[GAPLESS_SW] == 'switch_on'
    assert [a[0] for _, a in fw.calls('mclSetGaplessMode')] == [1]
    saved = [(C.string_at(a[1]), C.string_at(a[2]), a[0]) for _, a in fw.calls('write_int_config')]
    assert (b'PLAYSET', b'GAPLESS', 1) in saved  # stock's key, as its row saves it
    page.fire('img_add', CLICK)  # on already: nothing more
    assert len(fw.calls('mclSetGaplessMode')) == 1 and [k for k, _ in page.config.written].count('GAPLESS') == 1


def test_turning_crossfade_off_leaves_gapless_on(fw, gapless):
    gapless.value = 1
    page = opened(fw, 0, {'XFADE': 1, 'XFADESEC': 5})
    page.fire('img_bootswitch', CLICK)
    assert xf(fw).on == 0 and gapless.value == 1 and not fw.calls('mclSetGaplessMode')
    assert 'GAPLESS' not in {k for k, _ in page.config.written}


@pytest.mark.parametrize('mode, turned_on', [(0, 1), (1, 0), (2, 0), (3, 0)],
                         ids=['crossfade', 'wheel sensitivity', 'resume songs', 'night shift'])
def test_with_gapless_left_off_only_crossfade_s_page_turns_it_on(fw, gapless, mode, turned_on):
    """Crossfade on and Gapless off, as a save that failed at start leaves them: opening Crossfade's page turns Gapless
    on, as its row's click would (docs/internals.md, Gapless). The pages that share it set their own value alone:
    there Gapless stays as it was, unsaved, and its row's switch untouched."""
    page = Page(fw, {'XFADE': 1, 'XFADESEC': 5, 'NIGHTSHIFT': 1, 'NIGHTK': 3000})
    page.rows['img_gapless7'] = GAPLESS_SW
    assert page.open(mode) == 0
    page.key(NEXT)
    page.fire('page', DESTROY)
    assert gapless.value == turned_on and len(fw.calls('mclSetGaplessMode')) == turned_on
    assert (GAPLESS_SW in page.images) == turned_on and [k for k, _ in page.config.written].count('GAPLESS') == turned_on


VIEW = 0x7700


class GaplessRow:
    """Stock's Gapless row on Playback: its switch, img_gapless7, in the row's button, which stock's click is bound to.
    press: what AWTK runs first on a click, the handler bound last; toasts: the short messages it showed."""
    def __init__(self, fw, values):
        self.fw, self.config = fw, Config(fw, values)
        self.image, self.button, self.bound, self.toasts = C.create_string_buffer(0x60), 0x7610, [], []
        struct.pack_into('<Q', self.image, O['W_PARENT'], self.button)
        fw.mock('widget_lookup', lambda w, name, *_: C.addressof(self.image) if (w, C.string_at(name)) == (VIEW, b'img_gapless7') else 0)
        fw.mock('widget_on', lambda w, event, f, ctx, *_: self.bound.append((w, event, f, ctx)) or 1)
        fw.mock('navigator_to_with_context', lambda page, info, *_: self.toasts.append(C.string_at(info + 8).decode()) or 0)
        fw.fn('xfade_gapless_row', None, C.c_void_p)(VIEW)

    def press(self):
        (w, event, f, ctx), = self.bound
        assert (w, event) == (self.button, CLICK)
        return HANDLER(f)(ctx, 0)


def test_gapless_row_stays_on_while_crossfade_is_on_and_says_why(fw, gapless):
    gapless.value = 1
    row = GaplessRow(fw, {'XFADE': 1})
    assert row.press() == 11  # RET_STOP: stock's click never runs
    assert row.toasts == ['Crossfade needs Gapless'] and gapless.value == 1 and not row.config.written
    xf(fw).on = 0  # Crossfade's page turned it off: Gapless is the user's again
    assert row.press() == 0 and len(row.toasts) == 1


@pytest.mark.parametrize('values, on', [({'XFADE': 0}, 1), ({'XFADE': 1}, 0)])
def test_gapless_row_is_stocks_with_crossfade_off_or_gapless_off(fw, gapless, values, on):
    gapless.value = on  # Gapless off with Crossfade on: stock's click turns it on
    row = GaplessRow(fw, values)
    assert row.press() == 0 and not row.toasts


def test_a_playback_page_without_stocks_gapless_row_binds_nothing(fw):
    fw.mock('widget_lookup', lambda *_: 0)
    fw.fn('xfade_gapless_row', None, C.c_void_p)(VIEW)
    assert not fw.calls('widget_on')


@pytest.mark.parametrize('values, saved', [({'XFADE': 1, 'GAPLESS': 0}, [('GAPLESS', 1)]), ({'XFADE': 1}, [('GAPLESS', 1)]),
                                           ({'XFADE': 1, 'GAPLESS': 1}, []), ({'XFADE': 0, 'GAPLESS': 0}, [])])
def test_boot_saves_gapless_on_before_stock_loads_it_while_crossfade_is_on(fw, values, saved):
    config = Config(fw, values)
    loaded = []
    fw.mock('config_playmode', lambda *_: loaded.append(list(config.written)) or 0)
    fw.fn('ringnav_bootmode', C.c_int, C.c_int, C.c_int)(0, 0)
    assert [w for w in loaded[0] if w[0] == 'GAPLESS'] == saved  # config_init reads it after this call


class Centre:
    """A centre press's clock and AWTK's timers, which belong to no window: the one that tells a single press
    from a double, pending until it is removed or AWTK runs it."""
    def __init__(self, fw):
        self.now, self.timers, self.ids = 10000, {}, iter(range(77, 1 << 16))
        fw.mock('time_now_ms', lambda *_: self.now)
        fw.mock('timer_add', self.add)
        fw.mock('timer_remove', lambda timer, *_: self.timers.pop(timer, None) and 0)

    def add(self, f, ctx, ms, *_):
        timer = next(self.ids)
        self.timers[timer] = (f, ms)
        return timer

    def fire(self):
        """The pending timers run, as AWTK's loop runs each once it is due."""
        for timer in list(self.timers):
            f, _ = self.timers.pop(timer)
            C.CFUNCTYPE(C.c_int, C.c_void_p)(f)(None)


def test_centre_switches_once_a_double_press_can_no_longer_come(fw):
    page = opened(fw, 0, {'XFADE': 0, 'XFADESEC': 5})
    centre = Centre(fw)
    assert page.key(CENTER) == 1 and xf(fw).on == 0 and [ms for _, ms in centre.timers.values()] == [O['DOUBLE_CLICK_MS']]
    centre.fire()
    assert xf(fw).on == 1 and not page.config.written
    page.fire('page', DESTROY)
    assert page.config.written == [('XFADE', 1)]


def test_a_centre_press_on_night_shift_closed_at_once_switches_no_crossfade(fw):
    page = opened(fw, 3, {'XFADE': 0, 'XFADESEC': 5, 'NIGHTSHIFT': 0, 'NIGHTK': 3000})
    centre = Centre(fw)
    assert page.key(CENTER) == 1
    page.fire('page', DESTROY)  # Back within DOUBLE_CLICK_MS: the page goes; AWTK's timer does not go with it
    centre.fire()
    assert xf(fw).on == 0 and not {'XFADE', 'XFADESEC'} & {k for k, _ in page.config.written}


@pytest.mark.parametrize('lit', [0, 1])
def test_a_double_centre_press_turns_a_lit_screen_off_and_switches_nothing(fw, lit):
    page = opened(fw, 0, {'XFADE': 0, 'XFADESEC': 5})
    fw.var('g_backlight_status', C.c_ubyte).value = lit
    centre = Centre(fw)
    page.key(CENTER)
    centre.now += O['DOUBLE_CLICK_MS'] - 1
    assert page.key(CENTER) == 2 and xf(fw).on == 0 and [a[0] for _, a in fw.calls('timer_remove')] == [77]
    assert not centre.timers  # no single press left to come
    replays = fw.calls('on_wm_keyup_fun')
    assert len(replays) == lit and all(C.c_uint.from_address(a[1] + O['EVENT_KEY']).value == CENTER for _, a in replays)


def test_a_press_after_an_overdue_first_switches_at_once(fw):
    page = opened(fw, 0, {'XFADE': 0, 'XFADESEC': 5})
    centre = Centre(fw)
    page.key(CENTER)
    centre.now += O['DOUBLE_CLICK_MS']
    assert page.key(CENTER) == 0 and xf(fw).on == 1


def test_a_single_centre_press_leaves_the_screen_on_and_a_later_one_waits_for_its_double_again(fw):
    """Centre toggles, and only a double press turns the screen off: a single press, once it has switched, leaves no
    press pending, so a press seconds later waits for its own double again before it switches back."""
    page = opened(fw, 0, {'XFADE': 0, 'XFADESEC': 5})
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    centre = Centre(fw)
    assert page.key(CENTER) == 1 and not fw.calls('on_wm_keyup_fun')  # no screen off for a single press
    centre.fire()
    assert xf(fw).on == 1
    centre.now += 10 * O['DOUBLE_CLICK_MS']
    assert page.key(CENTER) == 1 and xf(fw).on == 1 and len(centre.timers) == 1 and not fw.calls('timer_remove')
    centre.fire()
    assert xf(fw).on == 0 and not fw.calls('on_wm_keyup_fun')


# Swap L/R's row.
class Row:
    """A settings row's label in its button, its switch (or, for a set_text theme, its value) found: what it shows."""
    def __init__(self, fw, maker):
        self.label, self.button, self.shown = C.create_string_buffer(0x60), C.create_string_buffer(0x60), {}
        struct.pack_into('<Q', self.label, O['W_PARENT'], C.addressof(self.button))
        fw.mock('widget_lookup', lambda *_: 0x7300)
        fw.mock('image_base_set_image', lambda w, image, *_: self.shown.__setitem__('image', C.string_at(image)))
        fw.mock('widget_set_text_utf8', lambda w, t, *_: w == 0x7300 and self.shown.__setitem__('value', C.string_at(t)))
        fw.fn(maker, None, C.c_void_p)(self.label)

    def state(self):
        return dict(self.shown)


@pytest.mark.parametrize('theme', ('0', '1'))  # Minimal, Classic
@pytest.mark.parametrize('maker, title', [('mono_row', b'Mono Audio'), ('swap_row', b'Swap L/R')])
def test_mono_and_swap_rows_are_titled(fw, theme, maker, title):
    """The rows' titles are their tr() English, the keys a language pack translates, written to the row's label."""
    Config(fw, {'THEME': theme})
    label, button = C.create_string_buffer(0x60), C.create_string_buffer(0x60)
    struct.pack_into('<Q', label, O['W_PARENT'], C.addressof(button))
    texts = []
    fw.mock('widget_lookup', lambda *_: 0x7300)
    fw.mock('widget_set_text_utf8', lambda w, t, *_: texts.append((w, C.string_at(t))))
    fw.fn(maker, None, C.c_void_p)(label)
    assert (C.addressof(label), title) in texts


@pytest.mark.parametrize('kind, word, key', [('swap', SWAP, 'SWAPLR'), ('mono', MONO, 'MONO')])
def test_swap_click_saves_and_tells_the_player(fw, kind, word, key):
    config, shared = Config(fw), Shared(fw)
    fw.var('g_equalizer_flag', C.c_ubyte).value = 1
    row = Row(fw, kind + '_row')
    off = row.state()
    click = fw.fn(kind + '_click', C.c_int, C.c_void_p, C.c_void_p)
    click(None, None)
    assert config.written == [(key, 1)] and shared[word] == 1 and shared.apart(word) and row.state() != off
    if kind == 'mono':
        assert row.state()['value'] == b'Both'
        for mode, label in [(2, b'Left'), (3, b'Right')]:
            click(None, None)
            assert config.written[-1] == (key, mode) and shared[word] == mode
            assert row.state()['value'] == label
    click(None, None)
    assert config.written[-1] == (key, 0) and shared[word] == 0 and row.state() == off and len(shared.made) == 1


@pytest.mark.parametrize('kind, word', [('swap', SWAP), ('mono', MONO)])
def test_a_mono_or_swap_the_storage_refuses_changes_nothing_and_says_so(fw, kind, word):
    Config(fw)
    shared, toasts = Shared(fw), []
    row = Row(fw, kind + '_row')
    off = row.state()
    fw.mock('write_int_config', lambda *_: -1)
    fw.mock('navigator_to_with_context', lambda name, info, *_: toasts.append(C.string_at(info + 8)) and 0)
    fw.fn(kind + '_click', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert row.state() == off and shared[word] == 0 and not shared.made
    assert toasts == [b'Could not save setting']


@pytest.mark.parametrize('k, key, kind', [(0, b'MONO', 'mono'), (1, b'SWAPLR', 'swap')])
def test_mono_and_swap_are_read_and_saved_under_q2pod(fw, k, key, kind):
    """Q2POD MONO and SWAPLR: read from Q2POD whatever another section holds under the key, and saved there."""
    ini = Ini(fw, {(INI, b'Q2POD', key): 1, (INI, b'PLAYSET', key): 0})
    Shared(fw)
    Row(fw, kind + '_row')
    assert fw.fn('opt_on', C.c_int, C.c_int)(k) == 1
    fw.fn(kind + '_click', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert ini.written == [(2 if kind == 'mono' else 0, b'Q2POD', key)]


@pytest.mark.parametrize('maker, click, key', [('mono_row', 'mono_click', 'MONO'), ('swap_row', 'swap_click', 'SWAPLR')])
def test_mono_or_swap_alone_puts_the_filter_in_the_chain(fw, maker, click, key):
    """The filter mixes them (peq_chain): with stock's EQ off and something playing, either alone puts it in, and only
    while it is out (peq_chained), so a sync after it attaches nothing more."""
    config = Config(fw)
    Shared(fw)
    fw.var('g_equalizer_flag', C.c_ubyte).value = 0
    fw.mock('mclGetPlayStatus', lambda *_: 2)
    Row(fw, maker)
    fw.fn(click, C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert config.written == [(key, 1)] and fw.var('peq_chained', C.c_int).value == 1
    fw.fn('mono_sync', None)()
    fw.fn('mono_sync', None)()
    assert len(fw.calls('stock_eq_trampoline')) == 1


@pytest.mark.parametrize('maker, click', [('mono_row', 'mono_click'), ('swap_row', 'swap_click')])
def test_with_stock_s_eq_on_mono_or_swap_puts_no_filter_in(fw, maker, click):
    """With the EQ on, stock's own peq_stock_eq has put the filter in: Mono or Swap attaches nothing of its own."""
    Config(fw)
    Shared(fw)
    fw.var('g_equalizer_flag', C.c_ubyte).value = 1
    fw.mock('mclGetPlayStatus', lambda *_: 2)
    Row(fw, maker)
    fw.fn(click, C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert not fw.calls('stock_eq_trampoline')


def test_mono_turned_off_puts_no_filter_in_for_a_new_player(fw):
    """Mono's own call for the filter is made only while Mono is on: off, a new hciplayer (the filter out) gets none."""
    Config(fw, {'MONO': 3})
    Shared(fw)
    fw.var('g_equalizer_flag', C.c_ubyte).value = 0
    fw.mock('mclGetPlayStatus', lambda *_: 2)
    assert Row(fw, 'mono_row').state()['value'] == b'Right'
    click = fw.fn('mono_click', C.c_int, C.c_void_p, C.c_void_p)
    fw.fn('mono_sync', None)()
    click(None, None)  # right to off
    fw.var('peq_chained', C.c_int).value = 0  # a new hciplayer: no filter
    fw.fn('mono_sync', None)()
    assert len(fw.calls('stock_eq_trampoline')) == 1


def test_swap_s_file_is_made_once_so_hciplayer_sees_it_turned_off(fw):
    """hciplayer maps the file it finds: one made again under it would never be seen. Swap on through two syncs,
    then off: the first file says off."""
    config, shared = Config(fw, {'SWAPLR': 1}), Shared(fw)
    fw.var('g_equalizer_flag', C.c_ubyte).value = 1
    fw.fn('mono_sync', None)()
    seen = shared.files[SWAP]  # what hciplayer mapped
    fw.fn('mono_sync', None)()
    Row(fw, 'swap_row')
    fw.fn('swap_click', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert config.written == [('SWAPLR', 0)] and seen.value == 0


# The wired start: a press stamps PRESS_FILE odd; a natural start skips stock's mute and sleep and leaves an
# even mark for ao_init.
class Wired:
    def __init__(self, fw, mcl, kind=LOCAL, ms=5000):
        self.fw, self.mcl, self.shared = fw, mcl, Shared(fw)
        mcl.type = kind
        clock(fw, ms)
        self.starts = []
        self.natural = fw.var('press_natural', C.c_int)
        self.mute = fw.fn('start_mute', C.c_int, C.c_int)
        self.sleep = fw.fn('start_sleep', C.c_int, C.c_uint)

    def stock_start(self, *_):
        """mclStartPlayer's mute and sleep, the calls the build sends to start_mute and start_sleep."""
        self.starts.append((self.mute(1), self.sleep(150000), self.shared[PRESS]))
        return 0


@pytest.fixture
def wired(fw, mcl):
    return Wired(fw, mcl)


@pytest.mark.parametrize('kind, stamps', [(LOCAL, True), (LIBRARY, True), (0xff10, True), (DLNA, False), (3, False),
                                          (ONLINE, False), (0xf2, False)])
def test_a_press_stamps_only_a_local_queue(fw, mcl, kind, stamps):
    wired = Wired(fw, mcl, kind)
    fw.fn('press_stamp', None)()
    assert wired.shared.apart(PRESS) == stamps and wired.shared[PRESS] == (5001 if stamps else 0)


def test_a_press_stamp_is_the_clocks_low_32_bits_made_odd(fw, mcl):
    wired = Wired(fw, mcl, ms=(1 << 32) + 1002)
    fw.fn('press_stamp', None)()
    assert wired.shared[PRESS] == 1003


def test_a_second_press_and_a_second_mute_go_into_the_files_made_once(fw, mcl):
    """press_word and mute_stamp make each file once: a second stamp is the path's word, and no page is mapped for it."""
    shared = Shared(fw)
    mcl.type = LOCAL
    clock(fw, 5000)
    fw.fn('press_stamp', None)()
    fw.fn('mute_stamp', None)()
    clock(fw, 7000)
    fw.fn('press_stamp', None)()
    fw.fn('mute_stamp', None)()
    assert len(shared.made) == 2 and shared[PRESS] == shared[MUTE] == 7001


def test_nothing_stamps_inside_a_natural_change(wired):
    wired.natural.value = 1
    wired.fw.fn('press_stamp', None)()
    assert not wired.shared.made


def test_a_natural_next_skips_the_mute_and_sleep_and_leaves_an_even_mark(fw, wired):
    fw.mock('stock_next_trampoline', wired.stock_start)
    fw.fn('ringnav_next', C.c_int, C.c_int)(1)
    assert wired.starts == [(0, 0, 5000)] and not fw.calls('mclSetMute') and not fw.calls('fw_usleep')
    assert wired.natural.value == 0


def test_a_pressed_next_mutes_and_sleeps_and_keeps_its_stamp(fw, wired):
    fw.mock('stock_change_trampoline', lambda *_: wired.stock_start())
    fw.fn('ringnav_change', C.c_int, C.c_int)(1)
    assert wired.starts == [(0, 0, 5001)]
    assert [a[0] for _, a in fw.calls('mclSetMute')] == [1] and [a[0] for _, a in fw.calls('fw_usleep')] == [150000]


@pytest.mark.parametrize('ms, mark', [(0, 2), (1, 2), (7, 6), ((1 << 32) + 9, 8)])
def test_a_natural_mark_is_the_clock_made_even_and_never_0(fw, mcl, ms, mark):
    wired = Wired(fw, mcl, ms=ms)
    wired.natural.value = 2
    assert wired.mute(1) == 0 and wired.shared[PRESS] == mark


def test_a_natural_marks_quiet_start_is_spent_once(fw, wired):
    wired.natural.value = 2
    assert wired.mute(1) == 0 and wired.sleep(100) == 0
    assert wired.sleep(100) == 0 and [a[0] for _, a in fw.calls('fw_usleep')] == [100]


def test_a_start_nobody_pressed_for_drops_an_unspent_mark(fw, wired):
    fw.mock('stock_next_trampoline', wired.stock_start)
    fw.fn('ringnav_next', C.c_int, C.c_int)(1)
    assert wired.shared[PRESS] == 5000
    wired.stock_start()  # an output's change starts the track again: mclStartPlayer, no press
    assert wired.starts[-1] == (0, 0, 0) and len(fw.calls('mclSetMute')) == 1


def test_a_natural_start_with_no_word_keeps_stocks_mute(fw, wired):
    wired.shared.full = True  # tmpfs full: no word to leave a mark in
    fw.mock('stock_next_trampoline', wired.stock_start)
    fw.fn('ringnav_next', C.c_int, C.c_int)(1)
    assert len(fw.calls('mclSetMute')) == 1 and len(fw.calls('fw_usleep')) == 1


def test_a_natural_next_forgets_the_last_press(fw, wired):
    fw.fn('ringnav_change', C.c_int, C.c_int)(1)
    assert wired.shared[PRESS] == 5001
    fw.fn('ringnav_next', C.c_int, C.c_int)(1)
    assert wired.shared[PRESS] == 0


@pytest.mark.parametrize('status, word', [(1, PRESS), (2, MUTE), (3, None)])
def test_play_from_a_stop_stamps_the_press_and_pause_the_mute(fw, wired, status, word):
    fw.mock('mclGetPlayStatus', lambda *_: status)
    fw.fn('ringnav_play_pause', C.c_int)()
    assert set(wired.shared.files) == ({word} if word else set()) and (not word or wired.shared[word] == 5001)
    assert not word or wired.shared.apart(word)
    assert len(fw.calls('stock_pause_trampoline')) == 1
