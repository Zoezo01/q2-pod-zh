"""patch/playback.c: the grouped queue's order, Play Next's list, the wheel's ticks and the queue snapshot."""
import ctypes as C
import errno
import os
import random
import re
import sqlite3
import struct
import subprocess

import pytest

import faults
from conftest import FNV_PRIME, O, Deques, Files, Rows, block, claim, fnv1a, high_halves, in_fork, libc  # noqa: F401

MAGIC = 0x5132524e
HEADER = '<14I'
QUEUE_FILE = '/mnt/data/ringnav-queue'
CHECKPOINT = QUEUE_FILE + '-elapsed'
FOLDER, LIBRARY = 1, 0xf001
ONE_SONG, ONE_GROUP, ONE_PASS, REPEAT_SONG, REPEAT_GROUP, REPEAT_ALL = range(6)
SEEDS = (1, 7, 0x2545f491, 0xdeadbeef, 12345)


class Entry(C.Structure):
    _fields_ = [('index', C.c_uint), ('group', C.c_ushort), ('track', C.c_ushort)]


def fields(names, ctype=C.c_int):
    return [(n, ctype) for n in names.split()]


class State(C.Structure):
    _fields_ = (fields('active shuffle repeat folder restoring dirty grouping') +
                fields('n cursor npend hn stamp', C.c_uint) + [('pend', C.c_uint * 64)] +
                fields('saved_elapsed save_failed resume_pending resume_elapsed resume_wait') +
                fields('saved_pos saved_sum saved_queue', C.c_uint) + fields('next_valid next_value') +
                fields('next_pos resume_key resume_pos', C.c_uint) + fields('order cycle', C.POINTER(Entry)) +
                fields('groups ranks', C.POINTER(C.c_ushort)) + fields('seen', C.POINTER(C.c_ubyte)) +
                fields('history', C.POINTER(C.c_uint)) + fields('poll_stamp snap_at', C.c_uint) + fields('added') +
                fields('ahead', C.c_uint))


class Player:
    """A queue and its player as stock keeps them, for the C to run against."""
    def __init__(self, fw, mcl):
        self.fw, self.mcl = fw, mcl
        self.s = fw.var('playback__s', State)
        self.deques = Deques(fw)
        self.keep = []
        self.handle = self.deques.new()
        fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = self.handle
        self.set = fw.fn('playback_set', C.c_int, C.c_int, C.c_int)
        self.next = fw.fn('ringnav_next', C.c_int, C.c_int)
        self.prev = fw.fn('ringnav_prev', C.c_int)
        self.clear = fw.fn('playback_clear', None)
        self.upcoming = fw.fn('playback_upcoming', C.c_uint, C.POINTER(C.c_uint), C.c_uint)
        self.group_skip = fw.fn('playback_group_skip', C.c_int, C.c_int)
        self.start_queue = fw.fn('ringnav_start_queue', C.c_int, C.c_int)
        self.successor = fw.fn('playback_successor', C.c_int, C.c_int)
        self.ringnav_load = fw.fn('ringnav_load', C.c_int, C.c_void_p, C.c_int, C.c_int)

    def song(self, path, album=b'', artist=b'', disc=0, track=0, cue=(0, 0), kind=8):
        record = C.create_string_buffer(0x60)
        for offset, value in ((O['REC_PATH'], path), (O['REC_ALBUM'], album), (O['REC_ALBUM_ARTIST'], artist)):
            chars = C.create_string_buffer(value)
            self.keep.append(chars)
            struct.pack_into('<Q', record, offset, C.addressof(chars))
        for offset, value in ((O['REC_TYPE'], kind), (O['REC_DISC'], disc), (O['REC_TRACK'], track),
                              (O['REC_CUE_START'], cue[0]), (O['REC_CUE_END'], cue[1])):
            struct.pack_into('<i', record, offset, value)
        self.keep.append(record)
        return C.addressof(record)

    def albums(self, *sizes):
        """Songs of albums "A", "B"... of these sizes, shuffled together: the queue's index gives neither order."""
        rows = [self.song(b'/m/%c/%02d.flac' % (65 + a, t), b'%c' % (65 + a), track=t + 1)
                for a, size in enumerate(sizes) for t in range(size)]
        random.Random(len(rows)).shuffle(rows)
        return rows

    def load(self, rows, pos=0):
        self.deques[self.handle][:] = rows
        self.mcl.pos = pos
        return rows

    def rng(self, seed):
        self.fw.var('playback__rng', C.c_uint).value = seed

    def album(self, i):
        """The album index i's song is in, by its record."""
        return C.string_at(struct.unpack_from('<Q', C.string_at(self.deques[self.handle][i], 0x60), O['REC_ALBUM'])[0])

    def track(self, i):
        return struct.unpack_from('<i', C.string_at(self.deques[self.handle][i], 0x60), O['REC_TRACK'])[0]

    def order(self):
        return [self.s.order[i].index for i in range(self.s.n)]

    def cycle(self):
        return [self.s.cycle[i].index for i in range(self.s.n)]

    def seen(self):
        return {i for i in range(self.s.n) if self.s.seen[i]}

    def pending(self):
        return list(self.s.pend[:self.s.npend])

    def history(self):
        return list(self.s.history[:self.s.hn])

    def up_next(self):
        out = (C.c_uint * 64)()
        return list(out[:self.upcoming(out, 64)])

    def run(self, limit):
        """The tracks automatic nexts play, until the queue stops or limit of them."""
        played = []
        while len(played) < limit and self.next(1) >= 0:
            played.append(self.mcl.pos)
        return played


@pytest.fixture
def player(fw, mcl):
    return Player(fw, mcl)


def plan(player, order, at=None, cursor=0, seen=(), pend=(), groups=None, cycle=None, repeat=ONE_PASS, shuffle=0):
    """Advanced play with this order of queue indices, in tables the size rebuild allocates."""
    fw, s, n = player.fw, player.s, len(order)
    calloc = fw.fn('calloc', C.c_void_p, C.c_size_t, C.c_size_t)
    table = lambda kind, count: C.cast(calloc(count, C.sizeof(kind)), C.POINTER(kind))
    s.order, s.cycle = table(Entry, n + 1), table(Entry, n + 1)
    s.groups = table(C.c_ushort, 2 * (n + 1))
    s.ranks = C.cast(C.byref(s.groups.contents, n * C.sizeof(C.c_ushort)), C.POINTER(C.c_ushort))
    s.seen, s.history = table(C.c_ubyte, n + 1), table(C.c_uint, 4096)
    for i, index in enumerate(order):
        s.order[i].index = index
        s.cycle[i].index = (cycle or order)[i]
        s.groups[i] = groups[i] if groups else 0
        s.ranks[i] = i
    for i in seen:
        s.seen[i] = 1
    s.active, s.repeat, s.shuffle, s.n, s.cursor, s.npend = 1, repeat, shuffle, n, cursor, len(pend)
    s.pend[:len(pend)] = list(pend)
    player.mcl.pos = order[cursor] if at is None else at
    player.deques[player.handle][:] = [0] * n
    return player


# Play Next's pending list.
@pytest.fixture
def pend(fw):
    return (fw.var('playback__s', State), fw.fn('playback__pend_find', C.c_uint, C.c_uint),
            fw.fn('playback__pend_front', None, C.c_uint), fw.fn('playback__pend_take', C.c_int, C.c_uint))


def test_pend_find_gives_the_place_or_the_end(pend):
    s, find, _, _ = pend
    assert find(7) == 0
    s.pend[:3], s.npend = [7, 9, 4], 3
    assert [find(x) for x in (7, 9, 4, 5)] == [0, 1, 2, 3]
    s.npend = 1
    assert find(9) == 1  # a stale entry past npend isn't listed


def test_pend_front_puts_the_newest_first_without_a_duplicate(pend):
    s, _, front, _ = pend
    for x in (1, 2, 3, 1, 1):
        front(x)
    assert list(s.pend[:s.npend]) == [1, 3, 2]


def test_pend_front_of_a_full_list(pend):
    s, _, front, _ = pend
    s.pend[:64], s.npend = list(range(64)), 64
    front(100)
    assert s.npend == 64 and list(s.pend) == [100] + list(range(63))
    front(62)  # already listed: nothing else drops
    assert s.npend == 64 and list(s.pend) == [62, 100] + list(range(62))


def test_pend_take(pend):
    s, _, _, take = pend
    assert take(5) == 0
    s.pend[:4], s.npend = [1, 2, 3, 4], 4
    assert take(2) == 1 and list(s.pend[:s.npend]) == [1, 3, 4]
    assert take(4) == 1 and list(s.pend[:s.npend]) == [1, 3]
    assert take(4) == 0 and s.npend == 2
    assert take(1) == 1 and take(3) == 1 and s.npend == 0


def test_pend_take_the_last_of_a_full_list(pend):
    s, _, _, take = pend
    s.pend[:64], s.npend = list(range(64)), 64
    assert take(63) == 1 and list(s.pend[:s.npend]) == list(range(63))
    assert take(0) == 1 and list(s.pend[:s.npend]) == list(range(1, 63))


def test_pending_list_against_a_model(pend):
    s, find, front, take = pend
    rng, model = random.Random(0x50e4d), []
    for _ in range(3000):
        x = rng.randrange(80)
        if rng.random() < .6:
            front(x)
            model = [x] + [v for v in model if v != x]
            del model[64:]
        else:
            assert take(x) == (x in model)
            model = [v for v in model if v != x]
        assert list(s.pend[:s.npend]) == model and find(x) == (model.index(x) if x in model else len(model))


# What plays next.
def test_nothing_upcoming_without_advanced_play(player):
    plan(player, [0, 1, 2])
    player.s.active = 0
    assert player.up_next() == []


def test_nothing_upcoming_past_the_queue(player):
    plan(player, [0, 1, 2], at=3)
    assert player.up_next() == []


def test_upcoming_walks_the_order_past_the_cursor(player):
    plan(player, [3, 1, 0, 2], cursor=1, seen=(3, 1))
    assert player.up_next() == [0, 2]


def test_upcoming_skips_what_has_played(player):
    plan(player, [3, 1, 0, 2], cursor=1, seen=(3, 1, 0))
    assert player.up_next() == [2]


def test_play_next_comes_first_and_only_once(player):
    plan(player, [0, 1, 2, 3], pend=(3, 0))  # 0 is the playing track's own, played again: a Play Next of it
    assert player.up_next() == [3, 0, 1, 2]


def test_a_pass_ends_with_its_order(player):
    plan(player, [0, 1, 2], cursor=2, seen=(0, 1, 2))
    assert player.up_next() == []


def test_repeat_all_runs_on_into_the_next_pass(player):
    plan(player, [0, 1, 2], cursor=1, seen=(0, 1), cycle=[2, 0, 1], repeat=REPEAT_ALL)
    assert player.up_next() == [2, 2, 0, 1]


@pytest.mark.parametrize('repeat, expected', [(ONE_GROUP, [1]), (REPEAT_GROUP, [1, 1, 0])])
def test_a_group_repeat_keeps_to_the_group(player, repeat, expected):
    plan(player, [0, 1, 2, 3], groups=[0, 0, 2, 2], cycle=[3, 1, 2, 0], pend=(2,), repeat=repeat, seen=(0,))
    assert player.up_next() == expected


@pytest.mark.parametrize('repeat, expected', [(ONE_GROUP, [6, 4]), (REPEAT_GROUP, [6, 4, 6, 4, 2, 0])])
def test_play_next_in_a_group_skips_other_groups_and_counts_its_own_pick_once(player, repeat, expected):
    """6 jumps ahead of 4. The other pending tracks belong to other groups, and 2 has played.
    On the next pass all four tracks in the group are eligible again."""
    plan(player, list(range(7)), groups=[0, 1, 0, 3, 0, 1, 0], seen=(0, 2), pend=(1, 6, 3),
         cycle=list(reversed(range(7))), repeat=repeat)
    assert player.up_next() == expected
    assert player.successor(0) == player.successor(1) == 6
    assert player.pending() == [1, 6, 3]


@pytest.mark.parametrize('repeat', [ONE_SONG, REPEAT_SONG])
def test_up_next_is_empty_where_a_natural_end_has_no_next(player, repeat):
    plan(player, [0, 1, 2], repeat=repeat)
    assert player.up_next() == []


@pytest.mark.parametrize('repeat', [ONE_SONG, REPEAT_SONG])
def test_the_peek_itself_ignores_the_single_song_rules(fw, player, repeat):
    plan(player, [0, 1, 2], repeat=repeat, seen=(0,), pend=(2,))
    out = (C.c_uint * 4)()
    assert fw.fn('playback__upcoming', C.c_uint, C.POINTER(C.c_uint), C.c_uint)(out, 4) >= 2 and out[0] == 2 and out[1] == 1


@pytest.mark.parametrize('limit', range(5))
def test_upcoming_writes_at_most_its_room(fw, player, limit):
    plan(player, [0, 1, 2, 3], pend=(3,), cycle=[1, 2, 3, 0], repeat=REPEAT_ALL, seen=(0,))
    full = [3, 1, 2, 1, 2, 3, 0]
    out = (C.c_uint * 8)(*[99] * 8)
    assert player.upcoming(out, limit) == limit
    assert list(out) == full[:limit] + [99] * (8 - limit)


def test_a_manual_next_skips_the_single_song_rules(fw, player):
    plan(player, [0, 1, 2], repeat=ONE_SONG, seen=(0,))
    assert player.successor(0) == 1 and player.successor(1) == -1
    plan(player, [0, 1, 2], repeat=REPEAT_SONG, seen=(0,))
    player.s.next_valid = 0
    assert player.successor(0) == 1 and player.successor(1) == 0


def test_a_natural_end_at_the_last_track_stops(fw, player):
    plan(player, [2, 0, 1], cursor=2, seen=(2, 0, 1))
    assert player.successor(1) == -1 and player.successor(0) == -1


def test_successor_without_advanced_play(fw, player):
    plan(player, [0, 1, 2], repeat=REPEAT_SONG)
    player.s.active = 0
    assert player.successor(1) == -1 and player.successor(0) == -1


def test_the_automatic_answer_is_kept_until_the_track_changes(fw, player):
    plan(player, [0, 1, 2, 3], seen=(0,))
    assert player.successor(1) == 1
    player.s.order[1].index, player.s.order[2].index = 2, 1
    assert player.successor(1) == 1  # the preload's answer, while this track plays
    player.mcl.pos = 3
    assert player.successor(1) == 2 and player.s.next_pos == 3


def test_peeking_changes_nothing(fw, player):
    plan(player, [2, 0, 3, 1], cursor=1, seen=(2, 0), pend=(1,), repeat=REPEAT_ALL)
    before = player.order(), player.cycle(), player.seen(), player.pending(), player.history(), player.s.cursor
    player.up_next(), player.successor(0), player.successor(1)
    assert (player.order(), player.cycle(), player.seen(), player.pending(), player.history(), player.s.cursor) == before
    assert not fw.calls('toolsRandnum')


@pytest.mark.parametrize('order, cursor, pick, expected, new_cursor', [
    ([0, 1, 2, 3, 4], 1, 4, [0, 1, 4, 2, 3], 1),      # later: right after the cursor
    ([0, 1, 2, 3, 4], 1, 2, [0, 1, 2, 3, 4], 1),      # already next
    ([0, 1, 2, 3, 4], 3, 0, [1, 2, 3, 0, 4], 2),      # earlier: the current stays current
    ([0, 1, 2, 3, 4], 3, 2, [0, 1, 3, 2, 4], 2),
    ([0, 1, 2], 2, 0, [1, 2, 0], 1),                  # from the last place
    ([4, 3, 2, 1, 0], 0, 0, [4, 0, 3, 2, 1], 0),
    ([0, 1, 2], 1, 1, [0, 1, 2], 1),                  # the current itself: nowhere to move
])
def test_play_now_moves_the_pick_right_after_the_cursor(fw, player, order, cursor, pick, expected, new_cursor):
    plan(player, order, cursor=cursor, seen=(pick,))
    fw.fn('playback__play_now', None, C.c_uint)(pick)
    assert player.order() == expected and player.s.cursor == new_cursor and pick not in player.seen()


def test_play_now_keeps_every_track(fw, player):
    rng = random.Random(0xa11)
    play_now = fw.fn('playback__play_now', None, C.c_uint)
    for _ in range(400):
        n = rng.randrange(1, 12)
        order = rng.sample(range(n), n)
        cursor, pick = rng.randrange(n), rng.randrange(n)
        plan(player, order, cursor=cursor)
        current = order[cursor]
        play_now(pick)
        got = player.order()
        assert sorted(got) == list(range(n)) and got[player.s.cursor] == current
        if pick != current:
            assert got[player.s.cursor + 1] == pick
        rest = [x for x in order if x != pick]
        assert [x for x in got if x != pick] == rest


def test_a_track_played_now_is_not_skipped_as_seen(fw, player):
    plan(player, [0, 1, 2, 3], cursor=2, seen=(0, 1, 2))
    fw.fn('playback__play_now', None, C.c_uint)(0)
    assert player.up_next() == [0, 3]


# The order itself.
def rand_below(fw, n, seed=None):
    if seed is not None:
        fw.var('playback__rng', C.c_uint).value = seed
    return fw.fn('rand_below', C.c_uint, C.c_uint)(n)


def xorshift32(x):
    x ^= x << 13 & 0xffffffff
    x ^= x >> 17
    return x ^ x << 5 & 0xffffffff


def test_rand_below_is_xorshift32(fw):
    x = 1
    for _ in range(50):
        x = xorshift32(x)
        assert rand_below(fw, 0xffffffff) == x % 0xffffffff if _ else rand_below(fw, 0xffffffff, 1) == x % 0xffffffff


def test_rand_below_is_seeded_once_and_never_zero(fw):
    fw.mock('toolsRandnum', lambda *_: 0x7ffffffe)
    below = fw.fn('rand_below', C.c_uint, C.c_uint)
    values = [below(1000) for _ in range(200)]
    assert len(fw.calls('toolsRandnum')) == 1
    assert fw.var('playback__rng', C.c_uint).value and all(v < 1000 for v in values) and len(set(values)) > 50
    assert below(1) == 0


def test_groups_are_albums_named_alike_and_their_smallest_index(player):
    rows = player.albums(3, 2, 1)
    player.load(rows)
    assert player.set(1, ONE_PASS) == 1
    for i in range(6):
        same = [j for j in range(6) if player.album(j) == player.album(i)]
        assert player.s.groups[i] == min(same)


@pytest.mark.parametrize('repeat', [ONE_GROUP, REPEAT_GROUP])
def test_a_track_shuffle_groups_nothing_unless_repeat_is_a_group_repeat(player, repeat):
    """Under Shuffle Songs only a group repeat reads groups (the hold menu offers Next/Previous Album only under
    shuffle >= 3), so rebuild leaves each entry its own and doesn't sort the queue into albums; choosing a group
    repeat rebuilds, and the albums are there."""
    player.load(player.albums(3, 2, 1))
    assert player.set(0, 1) == 1 and player.set(1, REPEAT_ALL) == 1
    assert [player.s.groups[i] for i in range(6)] == list(range(6))
    assert player.set(1, repeat) == 1
    for i in range(6):
        assert player.s.groups[i] == min(j for j in range(6) if player.album(j) == player.album(i))


def test_an_album_is_its_name_case_aside_and_its_folder(player):
    rows = [player.song(b'/m/z/1.flac', b'Same'), player.song(b'/m/z/2.flac', b'SAME'), player.song(b'/m/y/3.flac', b'Same')]
    player.load(rows)
    assert player.set(1, ONE_PASS) == 1
    assert [player.s.groups[i] for i in range(3)] == [0, 0, 2]


def test_group_lookup_checks_directories_even_when_their_hashes_match(player):
    a, b = b'/m/049e9bd2', b'/m/87d4148e'
    assert fnv1a(a) == fnv1a(b)
    player.load([player.song(p + b'/song.flac') for p in (a, b, b, a)])
    assert player.set(2, 1) and list(player.s.groups[:4]) == [0, 1, 1, 0]


def test_an_ordered_queue_plays_album_by_album_in_track_order(player):
    player.load(player.albums(3, 2, 2))
    assert player.set(1, ONE_PASS) == 1
    order = player.order()
    assert sorted(order) == list(range(7))
    keys = [(player.s.groups[i], player.track(i)) for i in order]
    assert keys == sorted(keys)


@pytest.mark.parametrize('shuffle', range(5))
def test_grouping_and_both_draws_read_each_queue_row_once(fw, player, shuffle):
    """Grouping and the queue ids share a pass. Both draws use ranks alone."""
    rows = player.load(player.albums(*([10] * 100)))  # unedited and past SAVE_BATCH, so no snapshot reads
    read = []
    fw.mock('fw_deque_at', lambda q, i, *_: read.append(i) or player.deques[q][i])
    assert player.set(0, shuffle) == 1
    assert read == list(range(len(rows)))
    if not shuffle: assert player.cycle() == player.order()
    check_order(player, shuffle, 0)


class TestQueueTables(faults.NoRoom):
    def test_new_modes_and_a_new_queue_of_the_same_size_reuse_the_tables(self, fw, player):
        # Unedited and past SAVE_BATCH so only the queue tables need memory. Shuffle Songs
        # swaps the two orders before Shuffle Albums needs the sort space.
        player.load(player.albums(500, 500))
        assert player.set(1, ONE_PASS)
        faults.arm(fw, calloc_from=1)
        for shuffle in (1, 3, 2, 4, 0):
            assert player.set(0, shuffle)
            check_order(player, shuffle, 0)
        player.s.seen[5] = 1
        player.load([player.song(b'/m/A', b'A')] * 1000)
        player.ringnav_load(player.handle, 0, LIBRARY)
        assert player.s.active and player.seen() == {0}
        assert player.s.groups[:1000] == [0] * 1000
        assert not faults.failed(fw)

    def test_resize_releases_the_old_orders_before_allocating_the_new_ones(self, fw, player):
        live, peak = (fw.var(name, C.c_long) for name in ('q2m_live', 'q2m_peak'))
        before = live.value
        player.load(player.albums(1000))
        assert player.set(0, 1)
        peak.value = live.value
        player.load(player.albums(1001))
        player.ringnav_load(player.handle, 0, LIBRARY)
        assert player.s.active and player.s.n == 1001
        assert peak.value == live.value
        faults.arm(fw, calloc_from=8000)  # fail only the orders, not the smaller tables
        player.load(player.albums(1002))
        player.ringnav_load(player.handle, 0, LIBRARY)
        assert faults.failed(fw) and not player.s.active
        assert live.value == before

    @pytest.mark.parametrize('failure', ['no room for the orders', 'card read error'])
    def test_a_failed_restore_leaves_the_shuffle_playing_and_can_be_tried_again(self, fw, saved, failure):
        """Restore Previous Queue reads the old queue and reserves its memory before letting go of the current one."""
        load = lambda q, at, kind, *_: saved.ringnav_load(q, at, kind)
        state = lambda: (saved.mcl.pos, list(saved.deques[saved.handle]), saved.s.shuffle, saved.s.repeat, saved.order(), saved.cycle(),
                         saved.seen(), saved.history(), saved.pending())
        fw.mock('mclGetPlayStatus', lambda *_: 2)
        fw.mock('stock_load_trampoline', saved.stock_load)
        fw.mock('stock_player_start_trampoline', load)
        back, waits = fw.fn('playback_restore_previous', C.c_int), fw.fn('playback_has_previous', C.c_int)
        rows = full_queue(saved)
        saved.sec = 21
        first = state()
        fw.fn('playback_pick_begin', None)()
        load(saved.deques.new(saved.albums(3, 4)), 2, LIBRARY)
        fw.fn('playback_pick_end', None)()
        assert saved.set(0, 3) == 1
        saved.run(2)
        told = lambda: [fw.calls(n) for n in ('mclStop', 'mclLoadPlayList', 'mclSetStartSeekTime', 'stock_player_start_trampoline')]
        second, held, before = state(), faults.held(fw), told()

        if failure == 'card read error':
            saved.missing(paths(rows)[1], error=errno.EIO)
            assert not back()
            saved.missing()
        else:
            faults.arm(fw, calloc_from=4 * 4096)  # the history, the largest of the tables
            assert not back() and faults.failed(fw) == 1
            faults.arm(fw)
        assert waits() and state() == second and faults.held(fw) == held and told() == before
        assert back() and not waits()
        assert state() == first and fw.calls('mclSetStartSeekTime')[-1][1][0] == 21

    def test_shuffle_albums_with_no_room_leaves_the_queue_playing_and_the_next_try_works(self, fw, saved):
        rows = full_queue(saved)
        pos, held = saved.mcl.pos, faults.held(fw)
        faults.arm(fw, calloc_from=1)
        assert fw.fn('playback_groups', C.c_int, C.c_void_p, C.c_int)(saved.deques.new(saved.albums(3, 3)), 0) == 0
        assert faults.failed(fw) and list(saved.deques[saved.handle]) == rows and saved.mcl.pos == pos
        assert not fw.calls('mclLoadPlayList') and not fw.calls('navigator_to_with_context')
        assert faults.held(fw) <= held and fw.var('playback__picking', C.c_int).value == 0  # no pick left open
        faults.arm(fw)
        shuffle_pick(saved, saved.albums(3, 3), 0)
        assert saved.track(saved.mcl.pos) == 1 and saved.s.shuffle == 3 and saved.s.active == 1


@pytest.mark.parametrize('folder', [0, 1])
def test_shuffle_groups_reuses_track_ranks_across_draws(fw, player, folder):
    player.load([player.song(b'/m/%c/%d' % (a, i), bytes([a]), track=6-i) for i, a in enumerate(b'ABCABC')])
    assert player.set(2, folder) and player.set(0, 3)
    assert list(player.s.groups[:6]) == [0, 1, 2, 0, 1, 2]
    reads = []
    fw.mock('fw_deque_at', lambda q, i, *_: reads.append(i) or player.deques[q][i])
    draw = fw.fn('playback__make_order', None, C.POINTER(Entry))
    for entries in (player.s.order, player.s.cycle):
        player.rng(7)  # group ranks 2, 1, 4: B, A, C
        draw(entries)
        assert not reads
        assert [e.index for e in entries[:6]] == ([1, 4, 0, 3, 2, 5] if folder else [4, 1, 3, 0, 5, 2])


@pytest.mark.parametrize('shuffle', range(5))
@pytest.mark.parametrize('seed', SEEDS)
def test_draw_matches_group_and_track_rank_order(fw, player, shuffle, seed):
    """Compare the whole draw with sorting the original ranks, including the second draw that
    shuffles tracks inside the already shuffled groups."""
    n = len(player.load(player.albums(1, 2, 12, 1, 5, 1, 7)))
    assert player.set(0, shuffle)
    groups = [next(j for j in range(n) if player.album(j) == player.album(i)) for i in range(n)]
    expected = list(range(n))
    rng = seed

    def mix():
        nonlocal rng
        for i in range(n - 1, 0, -1):
            rng = xorshift32(rng)
            j = rng % (i + 1)
            expected[i], expected[j] = expected[j], expected[i]

    if shuffle in (1, 3, 4):
        mix()
    if shuffle != 1:
        keys = [expected[g] for g in groups]
        if shuffle in (2, 4):
            mix()
            expected.sort(key=lambda i: keys[i])
        else:
            expected.sort(key=lambda i: (keys[i], player.track(i)))

    player.rng(seed)
    fw.fn('playback__make_order', None, C.POINTER(Entry))(player.s.order)
    assert player.order() == expected and fw.var('playback__rng', C.c_uint).value == rng

    # Starting on a specific track preserves the draw outside the moved song or group.
    player.clear()
    player.mcl.pos = at = n // 2
    player.rng(seed)
    assert player.set(0, shuffle)
    if shuffle >= 3:
        expected.sort(key=lambda i: groups[i] != groups[at])
    if shuffle in (1, 2, 4):
        first = 0 if shuffle == 1 else next(i for i, x in enumerate(expected) if groups[x] == groups[at])
        expected.remove(at)
        expected.insert(first, at)
    assert player.order() == expected and player.s.cursor == expected.index(at)


@pytest.mark.parametrize('shuffle', [2, 3])
def test_one_group_can_fill_the_queue(player, shuffle):
    player.load([player.song(b'/m/A')] * 65536)
    assert player.set(0, shuffle)
    if shuffle == 3:
        assert player.order() == player.cycle() == list(range(65536))
    else:
        assert sorted(player.order()) == sorted(player.cycle()) == list(range(65536))


@pytest.mark.parametrize('field', ['disc', 'track', 'cue'])
def test_track_order_compares_signed_values_without_wrapping(player, field):
    values = [2**31 - 1, -2**31, 0, 0]
    player.load([player.song(b'/m/same', **{field: (v, 0) if field == 'cue' else v}) for v in values])
    assert player.set(1, ONE_PASS) == 1
    assert player.order() == [1, 2, 3, 0]


def test_a_shuffles_next_pass_is_drawn_anew(player):
    player.load(player.albums(12))
    player.rng(7)
    assert player.set(0, 1) == 1 and player.set(1, REPEAT_ALL) == 1
    assert sorted(player.cycle()) == list(range(12)) and player.cycle() != player.order()


def test_folders_group_as_album_tags_do_not(player):
    rows = [player.song(b'/m/a/1.flac', b'X'), player.song(b'/m/b/1.flac', b'X'), player.song(b'/m/a/2.flac', b'Y')]
    player.load(rows)
    assert player.set(2, 1) == 1
    assert [player.s.groups[i] for i in range(3)] == [0, 1, 0]


def check_order(player, shuffle, pos):
    order, cycle, n = player.order(), player.cycle(), player.s.n
    assert sorted(order) == sorted(cycle) == list(range(n))
    assert order[player.s.cursor] == pos and pos in player.seen()
    assert {order[i] for i in range(player.s.cursor + 1)} <= player.seen() or shuffle == 1
    group = lambda i: player.s.groups[i]
    for pass_order in (order, cycle) if shuffle >= 2 else ():
        runs = [group(pass_order[0])]
        for i in pass_order[1:]:
            if group(i) != runs[-1]:
                runs.append(group(i))
        assert len(runs) == len(set(runs))  # a group's tracks stay together
    for pass_order in (order, cycle) if shuffle == 3 else ():
        for g in set(map(group, order)):
            tracks = [player.track(i) for i in pass_order if group(i) == g]
            assert tracks == sorted(tracks)  # Shuffle Albums keeps each album's own order
    if shuffle >= 3:
        assert group(order[0]) == group(pos)  # the current category finishes first


@pytest.mark.parametrize('shuffle', range(5))
@pytest.mark.parametrize('seed', SEEDS)
def test_every_shuffle_mode_is_a_whole_order_around_the_current_track(player, shuffle, seed):
    player.rng(seed)
    for pos in range(9):
        player.load(player.albums(4, 3, 2), pos)
        player.clear()
        assert player.set(0, shuffle) == 1
        check_order(player, shuffle, pos)


def test_shuffle_songs_really_shuffles(player):
    player.load(player.albums(10, 10, 10))
    orders = set()
    for seed in SEEDS:
        player.rng(seed)
        player.clear()
        assert player.set(0, 1) == 1
        orders.add(tuple(player.order()))
    assert len(orders) == len(SEEDS)


@pytest.mark.parametrize('shuffle', [3, 4])
def test_shuffle_albums_really_shuffles_the_albums(player, shuffle):
    """The albums come in the draw's order, the current one first: not in the queue's for every draw."""
    player.load(player.albums(2, 2, 2, 2, 2))
    orders = set()
    for seed in SEEDS:
        player.rng(seed)
        player.clear()
        assert player.set(0, shuffle) == 1
        orders.add(tuple(dict.fromkeys(player.album(i) for i in player.order())))
    assert len(orders) > 1


@pytest.mark.parametrize('shuffle', [2, 4])  # Songs in Album, Albums and Songs
@pytest.mark.parametrize('sizes', [(5, 5, 5), (6,)])
def test_the_song_shuffles_shuffle_each_album_s_songs(player, shuffle, sizes):
    """docs/manual/guide.html: Songs in Album, "the songs of each shuffled"; Albums and Songs, "Albums shuffled, and
    the songs of each shuffled". Over ten draws some album is out of track order, and every album leads, and ends,
    with more than one of its songs. Each draw is read in its next pass (the cycle), as in this one the playing song
    leads its album."""
    rows = player.albums(*sizes)
    leads, ends, in_order = {}, {}, True
    for seed in range(1, 11):
        player.clear(), player.load(rows, 0), player.rng(seed)
        assert player.set(0, shuffle) == 1
        check_order(player, shuffle, 0)
        for a in set(map(player.album, range(len(rows)))):
            tracks = [player.track(i) for i in player.cycle() if player.album(i) == a]
            leads.setdefault(a, set()).add(tracks[0])
            ends.setdefault(a, set()).add(tracks[-1])
            in_order &= tracks == sorted(tracks)
    assert not in_order and all(len(t) > 1 for t in [*leads.values(), *ends.values()])


@pytest.mark.parametrize('shuffle', range(5))
@pytest.mark.parametrize('seed', SEEDS)
def test_up_next_is_what_then_plays(player, shuffle, seed):
    player.rng(seed)
    player.load(player.albums(3, 3, 3), 4)
    assert player.set(0, shuffle) == 1
    promised = player.up_next()
    assert player.run(20) == promised


@pytest.mark.parametrize('shuffle', range(5))
def test_a_pass_plays_every_track_once(player, shuffle):
    player.load(player.albums(3, 4, 2))
    assert player.set(0, shuffle) == 1
    first = player.mcl.pos = player.order()[0]
    player.clear()
    assert player.set(0, shuffle) == 1 and player.s.cursor == 0
    assert sorted([first] + player.run(100)) == list(range(9))


@pytest.mark.parametrize('shuffle', range(5))
def test_repeat_all_plays_whole_passes_for_ever(player, shuffle):
    player.load(player.albums(2, 3, 2))
    assert player.set(0, shuffle) == 1
    first = player.mcl.pos = player.order()[0]
    player.clear()
    assert player.set(0, shuffle) == 1 and player.set(1, REPEAT_ALL) == 1 and player.s.cursor == 0
    played = [first] + player.run(7 * 4 - 1)
    assert len(played) == 28
    for at in range(0, 28, 7):
        assert sorted(played[at:at + 7]) == list(range(7))


@pytest.mark.parametrize('shuffle', [1, 3])
def test_repeat_all_draws_each_pass_anew(player, shuffle):
    """A pass's end draws the order of the pass after the next: one order played for ever would be no shuffle."""
    same = []
    for seed in SEEDS:
        player.rng(seed)
        player.load(player.albums(2, 2, 2, 2))
        player.clear()
        assert player.set(0, shuffle) == 1
        first = player.mcl.pos = player.order()[0]
        player.clear()
        assert player.set(0, shuffle) == 1 and player.set(1, REPEAT_ALL) == 1 and player.s.cursor == 0
        played = [first] + player.run(8 * 4 - 1)
        same.append(played[8:16] == played[16:24] == played[24:32])
    assert not all(same)


def test_repeat_alls_shuffle_is_no_two_orders_in_turn(player):
    """docs/manual/guide.html: each new cycle has a new shuffle, so the pass after the next is no replay of this one."""
    player.load(player.albums(8))
    for seed in SEEDS:
        player.rng(seed)
        player.clear()
        assert player.set(0, 1) == 1 and player.set(1, REPEAT_ALL) == 1
        player.run(8 - player.s.cursor - 1)  # to the end of the pass
        third, fourth, fifth, sixth = [player.run(8) for _ in range(4)]
        if third != fifth and fourth != sixth:
            return
    raise AssertionError('the same two orders in turn, whatever the seed')


@pytest.mark.parametrize('shuffle', range(5))
def test_repeat_group_stays_in_the_album(player, shuffle):
    player.load(player.albums(3, 4, 2), 2)
    assert player.set(0, shuffle) == 1 and player.set(1, REPEAT_GROUP) == 1
    album = player.album(2)
    size = sum(player.album(i) == album for i in range(9))
    played = player.run(size * 3)
    assert len(played) == size * 3 and all(player.album(i) == album for i in played)
    assert sorted(set(played)) == [i for i in range(9) if player.album(i) == album]


def test_repeat_song_repeats_automatically_and_next_moves_on(player):
    player.load(player.albums(2, 2))
    assert player.set(1, REPEAT_SONG) == 1
    at = player.mcl.pos
    assert player.run(3) == [at] * 3
    assert player.next(0) >= 0 and player.mcl.pos == player.order()[player.s.cursor] != at


def advanced(player, order, history=(), cursor=0):
    """Advanced play as it stands part way through this order, these tracks played before the one playing."""
    plan(player, order, cursor=cursor, shuffle=1)
    for i, index in enumerate(history):
        player.s.history[i] = index
    player.s.hn = len(history)


def behind(player, most=64):
    """View Queue's rows before the playing one (playback_played), the last most of them."""
    out = (C.c_uint * most)()
    return out[:player.fw.fn('playback_played', C.c_uint, C.POINTER(C.c_uint), C.c_uint)(out, most)]


def test_the_rows_behind_the_playing_track_are_the_tracks_previous_goes_back_through_oldest_first(player):
    """A track's own replays once, the playing one not among them when it is the last one played, and none the
    order no longer has."""
    advanced(player, [0, 1, 2, 3, 4, 5], history=[4, 1, 1, 6, 3, 2])
    player.mcl.pos = 2
    assert behind(player) == [4, 1, 3] and behind(player, 2) == [1, 3]
    player.mcl.pos = 0  # not the last one played: that one is a row too
    assert behind(player) == [4, 1, 3, 2]
    player.mcl.pos = 6  # past the order: no row
    assert behind(player) == []


def test_x_of_n_is_the_playing_track_s_place_in_a_shuffle_s_order_and_a_track_s_index_otherwise(player):
    place = player.fw.fn('playback_place', C.c_uint, C.c_uint)
    advanced(player, [3, 1, 0, 2], cursor=2)
    assert place(0) == 2  # the third the shuffle plays
    assert place(1) == 1 and place(3) == 3  # not the one at the cursor: its index
    player.s.shuffle = 0
    assert place(0) == 0  # in order: its index
    player.s.shuffle, player.s.cursor = 1, 4  # the round played out: no track at the cursor
    assert place(0) == 0


def test_repeat_song_next_at_a_rounds_end_moves_on(player):
    """Shuffle Songs and Repeat Song, the round played out and the next one drawn to start with the playing song:
    Next starts that round, so the song plays once more, and the Next after it moves on, as under Repeat All."""
    plan(player, [0, 1, 2], cursor=2, seen=(0, 1, 2), cycle=[2, 0, 1], repeat=REPEAT_SONG, shuffle=1)
    player.s.history[0], player.s.hn = 2, 1
    played = []
    for _ in range(3):
        assert player.next(0) >= 0
        played.append(player.mcl.pos)
    assert played == [2, 0, 1]


@pytest.mark.parametrize('shuffle', range(5))
def test_repeat_songs_own_replays_keep_their_round(player, shuffle):
    """Repeat Song's replay of the song at its end stays in its round: the round's order isn't drawn again."""
    player.load(player.albums(6))
    player.rng(7)
    assert player.set(0, shuffle) == 1 and player.set(1, REPEAT_SONG) == 1
    order, at = player.order(), player.mcl.pos
    assert player.run(3) == [at] * 3 and player.order() == order


def test_play_one_song_stops_after_it(player):
    player.load(player.albums(2, 2))
    assert player.set(1, ONE_SONG) == 1
    assert player.next(1) == -1 and len(player.fw.calls('mclStop')) == 1


# The repeats that stop or go round at a song or an album, under each shuffle: the shuffle orders the round, the
# repeat alone says where a song's natural end goes.
@pytest.mark.parametrize('shuffle', range(5))
def test_play_one_song_stops_after_it_under_every_shuffle(player, shuffle):
    player.load(player.albums(3, 4, 2), 2)
    assert player.set(0, shuffle) == 1 and player.set(1, ONE_SONG) == 1
    assert player.run(4) == [] and len(player.fw.calls('mclStop')) == 1


@pytest.mark.parametrize('shuffle', range(5))
def test_repeat_song_plays_its_song_again_under_every_shuffle(player, shuffle):
    player.load(player.albums(3, 4, 2), 2)
    assert player.set(0, shuffle) == 1 and player.set(1, REPEAT_SONG) == 1
    assert player.run(3) == [2] * 3


@pytest.mark.parametrize('shuffle', range(5))
@pytest.mark.parametrize('track', [1, 2, 4], ids=['first', 'middle', 'last'])
def test_play_one_album_plays_the_rest_of_its_album_once_then_stops(player, shuffle, track):
    """From a song of the 4-song album B: each of B's songs not yet played this round plays once, no other album's,
    then the queue stops. Off and Albums keep the album's track order; under All Songs nothing else of it has
    played yet."""
    player.load(player.albums(3, 4, 2))
    pos = player.mcl.pos = next(i for i in range(9) if player.album(i) == b'B' and player.track(i) == track)
    assert player.set(0, shuffle) == 1 and player.set(1, ONE_GROUP) == 1
    album = {i for i in range(9) if player.album(i) == b'B'}
    before = player.seen() & album  # pos, and what this round's order counts as played before it
    played = player.run(9)
    assert len(played) == len(set(played)) and set(played) | before == album and not set(played) & before
    if shuffle in (0, 3):
        assert [player.track(i) for i in played] == list(range(track + 1, 5))
    if shuffle in (1, 2, 4):
        assert before == {pos}


def test_a_preloaded_next_goes_through_stock(player):
    player.load(player.albums(2, 2))
    assert player.set(0, 0) == 1
    expected = player.up_next()[0]
    player.mcl.prepos, player.mcl.preload = expected, 1
    player.fw.mock('stock_next_trampoline', lambda *_: 5)
    assert player.next(1) == 5
    assert not player.fw.calls('mclStartPlayer')


def test_ringnav_next_without_advanced_play_is_stock(player):
    player.load(player.albums(2, 2), 1)
    player.fw.mock('stock_next_trampoline', lambda automatic, *_: 40 + automatic)
    assert player.next(1) == 41 and player.next(0) == 40


def test_list_play_stops_at_a_library_queues_end(player):
    player.load(player.albums(2, 2), 3)
    player.mcl.type, player.mcl.mode = LIBRARY, 0
    assert player.next(0) == -1 and player.next(1) == -1
    assert len(player.fw.calls('mclStop')) == 2 and not player.fw.calls('stock_next_trampoline')


@pytest.mark.parametrize('kind, mode, pos', [(FOLDER, 0, 3), (LIBRARY, 3, 3), (LIBRARY, 0, 2)])
def test_list_end_is_only_list_plays_last_library_track(player, kind, mode, pos):
    player.load(player.albums(2, 2), pos)
    player.mcl.type, player.mcl.mode = kind, mode
    player.next(0)
    assert not player.fw.calls('mclStop') and len(player.fw.calls('stock_next_trampoline')) == 1


def test_autonexts_count_only_natural_ends(fw, player):
    player.load(player.albums(1, 1))
    player.next(1), player.next(0), player.next(1)
    assert fw.var('auto_nexts', C.c_uint).value == 2


def test_playback_set_refuses_what_is_out_of_range(player):
    player.load(player.albums(2))
    for kind, value in ((-1, 0), (3, 0), (0, -1), (0, 5), (1, 6), (2, 2)):
        assert player.set(kind, value) == 0
    assert player.s.active == 0
    for kind, value in ((0, 4), (1, 5), (2, 1)):
        assert player.set(kind, value) == 1


def test_options_read_as_defaults_without_advanced_play(fw, player):
    option = fw.fn('playback_option', C.c_int, C.c_int)
    assert [option(k) for k in range(3)] == [0, 2, 0]
    player.load(player.albums(2))
    player.set(0, 3), player.set(1, 4), player.set(2, 1)
    assert [option(k) for k in range(3)] == [3, 4, 1]
    player.clear()
    assert [option(k) for k in range(2)] == [0, 2]


def test_setting_the_same_option_rebuilds_nothing(player):
    player.load(player.albums(3, 3))
    player.rng(99)
    assert player.set(0, 1) == 1
    order = player.order()
    assert player.set(0, 1) == 1 and player.order() == order


def test_a_too_long_queue_ends_advanced_play(player):
    player.load([0] * 65537)
    assert player.set(0, 1) == 0 and player.s.active == 0


def test_last_queue_index_fits_as_both_group_and_rank(player):
    first, last = player.song(b'/a/1', b'A'), player.song(b'/z/1', b'Z')
    player.load([first] * 65535 + [last])
    assert player.set(1, ONE_PASS) == 1
    assert player.s.groups[65535] == player.s.ranks[65535] == 65535
    assert player.order() == player.cycle() == list(range(65536))


def test_play_next_past_the_limit_leaves_no_pending_indices(fw, player):
    player.load(player.albums(2))
    assert player.set(0, 1)
    player.load([0] * 65537)
    fw.fn('playback_insert', None, C.c_uint, C.c_uint, C.c_int)(1, 65535, 1)
    assert not player.s.active and not player.pending()


def test_next_after_stocks_own_delete_stays_on_the_queue(player):
    player.load(player.albums(5))
    assert player.set(1, REPEAT_ALL) == 1
    player.deques[player.handle].pop()
    assert all(i < 4 for i in player.run(4))


def test_a_new_setting_drops_the_pending_list_and_the_preload(player):
    player.load(player.albums(3, 3))
    assert player.set(0, 1) == 1
    player.s.pend[0], player.s.npend = 3, 1
    player.mcl.preload, player.mcl.prepos, player.mcl.fd = 1, 4, 9
    assert player.set(1, REPEAT_ALL) == 1
    assert player.s.npend == 0 and player.mcl.preload == 0 and player.mcl.prepos == -1
    assert [c[1][0] for c in player.fw.calls('fw_send')] == [9]


@pytest.mark.parametrize('change', ['play one song', 'repeat song', 'play next'])
def test_a_change_after_the_player_asked_for_its_next_is_what_then_plays(fw, player, change):
    """The player asks ahead for the track after this one (Crossfade's ask each UI pass, the preload's). A change made
    after the ask is what then plays: Play One Song stops after the song (docs/manual/guide.html), Repeat Song plays it
    again, a Play Next song comes next. A and B take turns in the queue, so Shuffle Off's next is not the next row."""
    a, b = album_songs(player, b'A', (1, 2)), album_songs(player, b'B', (1, 2))
    player.load([a[0], b[0], a[1], b[1]], 0)
    assert player.set(0, 0) == 1 and player.set(1, ONE_PASS) == 1
    assert player.successor(1) == 2  # asked: A's second song, the queue's third row
    if change == 'play one song':
        assert player.set(1, ONE_SONG) == 1
        assert player.next(1) == -1 and len(fw.calls('mclStop')) == 1
        return
    if change == 'repeat song':
        assert player.set(1, REPEAT_SONG) == 1
        want = b'/m/A/01.flac'
    else:
        queue_insert(fw, player, album_songs(player, b'Z', (1,)), 1)
        want = b'/m/Z/01.flac'
    assert player.next(1) >= 0 and paths([player.deques[player.handle][player.mcl.pos]]) == [want]


def test_close_preload_sends_only_with_a_preload_and_a_socket(fw, mcl):
    close = fw.fn('playback__close_preload', None)
    mcl.preload, mcl.fd = 0, 5
    close()
    mcl.preload, mcl.fd = 1, -1
    close()
    assert not fw.calls('fw_send') and mcl.prepos == -1 and mcl.preload == 0


def test_previous_goes_back_and_next_returns_to_what_it_left(player):
    player.load(player.albums(5))
    assert player.set(0, 1) == 1
    first = player.mcl.pos
    played = player.run(2)
    assert player.prev() == 0 and player.mcl.pos == played[0] and player.history() == [first, played[0]]
    assert player.up_next()[0] == played[1]
    assert player.run(1) == [played[1]]


def left_behind(player):
    """Unplayed this round but behind the cursor, where neither Next nor a song's end reaches them."""
    seen = player.seen()
    return [x for x in player.order()[:player.s.cursor] if x not in seen and x != player.mcl.pos]


@pytest.mark.parametrize('repeat', [ONE_PASS, REPEAT_ALL])
def test_previous_after_a_shuffle_change_then_next_comes_back(player, repeat):
    """An album's last track, Shuffle All Songs plays another, Shuffle Off redraws the order around it: Previous goes
    back to the last track, and Next comes back to the track it left instead of stopping the queue."""
    player.load([player.song(b'/m/A/%02d.flac' % t, b'A', track=t) for t in (1, 2, 3)], 2)
    for seed in SEEDS:
        player.clear(), player.rng(seed)
        player.mcl.pos = 2
        assert player.set(0, 1) == 1 and player.set(1, repeat) == 1
        left = player.run(1)[0]
        assert player.set(0, 0) == 1 and player.prev() == 0 and player.mcl.pos == 2
        assert player.up_next()[0] == player.successor(1) == left
        assert player.next(0) >= 0 and player.mcl.pos == left
        assert not left_behind(player)


@pytest.mark.parametrize('automatic', [0, 1])
@pytest.mark.parametrize('shuffle', [1, 2, 3])
def test_a_song_held_to_play_next_that_previous_lands_on_plays_again_in_the_same_round(fw, player, shuffle, automatic):
    player.load(player.albums(4, 4, 4))
    assert player.set(0, shuffle) == 1 and player.set(1, ONE_PASS) == 1
    played = player.run(3)
    assert fw.fn('playback_move', C.c_int, C.c_uint)(played[-2]) == played[-2]
    player.prev()
    up = player.up_next()
    assert player.mcl.pos == up[0] == played[-2]
    assert player.next(automatic) >= 0
    assert [player.mcl.pos] + player.run(99) == up


@pytest.mark.parametrize('shuffle', [1, 2, 3])
def test_under_repeat_all_a_held_song_previous_lands_on_still_plays_what_up_next_lists(fw, player, shuffle):
    player.load(player.albums(4, 4, 4))
    assert player.set(0, shuffle) == 1 and player.set(1, REPEAT_ALL) == 1
    played = player.run(3)
    assert fw.fn('playback_move', C.c_int, C.c_uint)(played[-2]) == played[-2]
    player.prev()
    queue_insert(fw, player, [player.song(b'/m/N/1.flac')], 0)
    up = player.up_next()[:8]
    assert player.next(1) >= 0
    assert [player.mcl.pos] + player.run(7) == up


@pytest.mark.parametrize('order, steps, first, back, after', [
    ((1, 3, 0, 2), 2, 0, (3, 1), [3, 0, 2]),        # the last track was heard in this round
    ((2, 0, 1, 3), 4, 0, (3, 1), [3, 0, 1, 2, 3]),  # the last track ended the preceding round
    ((2, 1, 3, 0), 4, 0, (3, 1), [3, 0, 1, 2, 3]),  # the same entry played across the boundary
    ((1, 2, 3, 0), 4, 2, (0, 3), [0, 2])])          # the first song was reached by Previous
def test_previous_twice_after_leaving_shuffle(player, order, steps, first, back, after):
    player.load([player.song(b'/m/A/%d.flac' % i, b'A', track=i + 1) for i in range(4)], order[0])
    assert player.set(0, 1) and player.set(1, REPEAT_ALL)
    for i, x in enumerate(order):
        player.s.order[i].index = x
        player.s.cycle[i].index = (i + first) % 4
    assert player.run(steps)[-1] == first and player.set(0, 0)
    for expected in back:
        assert player.prev() == 0 and player.mcl.pos == expected
    assert player.up_next()[:len(after)] == after
    assert player.run(len(after)) == after


def test_repeat_all_can_retrace_two_visits_to_the_same_rows_across_a_shuffle_change(player):
    player.load([player.song(b'/m/%d.flac' % i, track=i + 1) for i in range(3)])
    assert player.set(0, 1) and player.set(1, REPEAT_ALL)
    for i in range(3):
        player.s.order[i].index = i
        player.s.cycle[i].index = (i + 1) % 3
    assert player.run(4) == [1, 2, 1, 2] and player.set(0, 0)
    upcoming = player.up_next()
    for expected in (1, 2, 1, 0):
        assert player.prev() == 0 and player.mcl.pos == expected
    assert player.up_next() == [1, 2, 1, 2] + upcoming
    assert player.run(4) == [1, 2, 1, 2] and player.up_next() == upcoming


@pytest.mark.parametrize('edit', ['play next', 'moved up in up next', 'picked', 'deleted'])
def test_an_edit_on_the_way_back_through_repeat_all_leaves_the_songs_walked_back_over_to_play(fw, player, edit):
    """The way forward ends at an edit (playback.c leave_history): the songs Previous went back over play again in their
    round, each once, and Previous goes on from the song that was playing."""
    rows = paths(player.load([player.song(b'/m/%d.flac' % i, track=i) for i in range(9)]))
    at = lambda indices: paths(player.deques[player.handle][i] for i in indices)  # an insert moves the rows' contents
    player.mcl.type = LIBRARY
    player.rng(0xbeef)
    assert player.set(0, 1) == 1 and player.set(1, REPEAT_ALL) == 1
    heard = at([player.mcl.pos] + player.run(4))
    assert player.prev() == player.prev() == 0
    owed = set(rows) - set(heard[:3])
    new = next(r for r in rows if r not in heard)  # one not heard yet
    if edit == 'play next':
        new = b'/m/new.flac'
        queue_insert(fw, player, [player.song(new, track=9)], 1)
    elif edit == 'moved up in up next':
        assert fw.fn('playback_move', C.c_int, C.c_uint)(rows.index(new)) >= 0
    elif edit == 'picked':
        fw.mock('stock_start_queue_trampoline', lambda at, *_: setattr(player.mcl, 'pos', at))
        player.start_queue(rows.index(new))
    else:
        owed.remove(new)
        delete(player, rows.index(new))
        fw.fn('playback_poll', None)()
    if edit != 'deleted':
        if edit != 'picked':
            player.next(0)
        assert at([player.mcl.pos]) == [new]
        owed.discard(new)
    coming = at(player.up_next()[:len(owed)])
    assert set(coming) == owed and at(player.run(len(owed))) == coming
    for _ in range(len(owed) + (edit != 'deleted')):
        assert player.prev() == 0
    assert at([player.mcl.pos]) == [heard[2]]
    assert player.prev() == 0 and at([player.mcl.pos]) == [heard[1]]


def test_previous_at_a_rounds_start_leaves_no_song_behind(player):
    """Shuffle Songs and Repeat All draw each round's order at its first song. Previous there goes back to the last
    round's last song; Next comes back to the new round's first, and the rest of the round still follows."""
    rows, tried = player.albums(5), 0
    for seed in range(1, 9):
        player.clear(), player.load(rows), player.rng(seed)
        assert player.set(0, 1) == 1 and player.set(1, REPEAT_ALL) == 1
        played = [player.mcl.pos] + player.run(5)
        if played[5] == played[4]:
            continue  # the new round begins with the song the last one ended on
        tried += 1
        assert player.prev() == 0 and player.mcl.pos == played[4] and not left_behind(player)
        assert player.next(0) >= 0 and player.mcl.pos == played[5] and not left_behind(player)
    assert tried >= 4


def test_previous_at_an_ordered_rounds_start_keeps_the_last_song_for_the_loop(player):
    """Shuffle Off and Repeat All: Previous at the new round's first song goes back to the last, and Next then plays
    the round through, the last song included: last, 0, 1, ..., last."""
    player.load(player.albums(4), 1)  # index 1 is the album's first song in the order
    assert player.set(0, 0) == 1 and player.set(1, REPEAT_ALL) == 1
    round_ = [player.mcl.pos] + player.run(3)
    assert len(set(round_)) == 4 and player.run(1) == round_[:1]
    assert player.prev() == 0 and player.mcl.pos == round_[-1]
    heard = [player.mcl.pos]
    for _ in range(4):
        assert player.next(0) >= 0
        heard.append(player.mcl.pos)
    assert heard == round_[-1:] + round_


def test_a_group_skip_back_at_an_ordered_rounds_start_keeps_the_last_album_for_the_loop(fw, player):
    """Shuffle Off and Repeat All, as Previous: the group skip leaves the round's order as it was."""
    player.load(player.albums(2, 2), 0)
    assert player.set(0, 0) == 1 and player.set(1, REPEAT_ALL) == 1
    round_ = player.order()
    player.mcl.pos = round_[0]
    player.clear()
    assert player.set(0, 0) == 1 and player.set(1, REPEAT_ALL) == 1
    assert player.run(4) == round_[1:] + round_[:1]
    assert player.group_skip(0) == 1 and player.mcl.pos == round_[2]
    heard = []
    for _ in range(5):
        assert player.next(0) >= 0
        heard.append(player.mcl.pos)
    assert heard == round_[3:] + round_


def test_previous_at_the_start_stays(player):
    player.load(player.albums(3), 1)
    assert player.set(0, 1) == 1
    assert player.prev() == 1 and player.mcl.pos == 1 and not player.fw.calls('mclStartPlayer')


def test_history_keeps_the_last_4096(fw, player):
    plan(player, [0, 1])
    history = fw.fn('playback__history', None, C.c_uint)
    player.s.resume_key = 7
    for i in range(4100):
        history(i)
    assert player.s.hn == 4096 and player.history() == list(range(4, 4100)) and player.s.resume_key == 0


def test_a_pick_in_a_shuffle_plays_on_and_comes_no_more(fw, player):
    fw.mock('stock_start_queue_trampoline', lambda at, *_: 20 + at)
    player.load(player.albums(4, 4))
    player.rng(5)
    assert player.set(0, 1) == 1 and player.set(1, ONE_PASS) == 1
    pos, order = player.mcl.pos, player.order()
    pick = order[-2]
    assert player.start_queue(pick) == 20 + pick
    player.mcl.pos = pick
    rest = player.run(20)
    assert sorted([pick, pos] + rest) == list(range(8))
    assert rest == [i for i in order if i not in (pos, pick)]


def test_a_pick_in_an_ordered_queue_goes_on_from_there(fw, player):
    player.load(player.albums(6))
    assert player.set(0, 0) == 1
    order = player.order()
    player.start_queue(order[3])
    player.mcl.pos = order[3]
    assert player.run(9) == order[4:]


def test_a_pick_inside_play_next_takes_only_its_entry(fw, player):
    player.load(player.albums(6))
    assert player.set(0, 1) == 1
    player.mcl.pos = player.order()[player.s.cursor]
    order = player.order()
    player.s.pend[:3], player.s.npend = [order[3], order[4], order[5]], 3
    player.start_queue(order[4])
    assert player.pending() == [order[3], order[5]]


@pytest.mark.parametrize('at', [-1, 6, 3])
def test_stock_picks_it_cannot_follow_change_nothing(fw, player, at):
    player.load(player.albums(6), 3)
    assert player.set(0, 1) == 1
    order, history = player.order(), player.history()
    player.start_queue(at)
    assert player.order() == order and player.history() == history
    assert len(fw.calls('stock_start_queue_trampoline')) == 1


def test_a_pick_after_stocks_delete_plays_on_over_the_queue_left(fw, player):
    player.load(player.albums(6))
    assert player.set(0, 1) == 1 and player.set(1, ONE_PASS) == 1
    player.deques[player.handle].pop()
    player.start_queue(2)
    assert player.s.n == 5 and player.history() == [0, 2]
    player.mcl.pos = 2
    assert sorted(player.run(10)) == [1, 3, 4]


def test_stocks_delete_drops_play_next(player):
    player.load(player.albums(5))
    assert player.set(0, 0) == 1
    player.s.pend[0], player.s.npend = 4, 1
    player.deques[player.handle].pop()
    assert player.next(0) >= 0 and player.mcl.pos < 4 and player.pending() == []


def test_the_poll_follows_stocks_delete_before_crossfade_looks(fw, player):
    player.load(player.albums(5))
    assert player.set(0, 1) == 1
    player.deques[player.handle].pop()
    fw.fn('playback_poll', None)()
    assert player.s.n == 4 and player.s.active == 1


def test_previous_after_stocks_delete_stays_on_the_queue(player):
    player.load(player.albums(5))
    assert player.set(0, 1) == 1 and player.set(1, REPEAT_ALL) == 1
    while player.mcl.pos != 4:
        player.next(0)
    player.next(0)             # Previous would go back to 4
    player.deques[player.handle].pop()
    player.prev()
    assert player.s.n == 4 and player.mcl.pos < 4


def album(player, n):
    """One album's n tracks in queue order, playing in that order; a track's number names it after a delete."""
    player.load([player.song(b'/m/A/%02d.flac' % t, b'A', track=t) for t in range(1, n + 1)])
    assert player.set(0, 0) == 1 and player.set(1, ONE_PASS) == 1


def delete(player, at):
    """Stock's View Queue delete: the row goes; a position past it moves down with it."""
    player.deques[player.handle].pop(at)
    if player.mcl.pos > at:
        player.mcl.pos -= 1


def tracks(player, indices):
    return [player.track(i) for i in indices]


def test_stocks_delete_of_a_middle_row_keeps_play_next_and_previous(fw, player):
    album(player, 6)
    player.run(2)  # 1, 2, 3 played
    player.s.pend[0], player.s.npend = 5, 1  # Play Next: track 6
    delete(player, 1)  # track 2
    fw.fn('playback_poll', None)()
    assert player.s.n == 5 and tracks(player, player.history()) == [1, 3] and tracks(player, player.pending()) == [6]
    assert player.next(0) >= 0 and player.track(player.mcl.pos) == 6
    assert player.prev() == 0 and player.track(player.mcl.pos) == 3
    assert player.prev() == 0 and player.track(player.mcl.pos) == 1


def test_a_played_row_deleted_leaves_the_rest_to_play_once_each(player):
    album(player, 6)
    player.run(2)  # 1, 2, 3, playing 3
    delete(player, 1)  # track 2, before the song playing: every row after it moves up
    assert tracks(player, player.run(9)) == [4, 5, 6]


def test_the_song_opened_ahead_and_then_deleted_does_not_play(fw, player):
    """Gapless has track 2 open when View Queue deletes it: its index names track 3 now, so the decoder left open would
    play the deleted song in track 3's place."""
    album(player, 4)
    player.mcl.preload, player.mcl.prepos, player.mcl.fd = 1, 1, 9
    delete(player, 1)
    assert player.next(1) >= 0 and player.track(player.mcl.pos) == 3
    assert not fw.calls('stock_next_trampoline')  # stock's change plays what is open
    assert player.mcl.preload == 0 and [c[1][0] for c in fw.calls('fw_send')] == [9]


def test_deleting_a_run_reads_each_survivor_once_for_the_map_and_once_for_grouping(fw, player):
    album(player, 12)
    player.run(2)
    seen, history = C.addressof(player.s.seen.contents), C.addressof(player.s.history.contents)
    for _ in range(7):
        delete(player, 3)
    reads = []
    fw.mock('fw_deque_at', lambda q, i, *_: reads.append(i) or player.deques[q][i])
    assert fw.fn('playback__follow_queue', C.c_int)() == 0
    assert reads == list(range(5)) * 2
    assert (C.addressof(player.s.seen.contents), C.addressof(player.s.history.contents)) == (seen, history)
    assert player.history() == [0, 1, 2] and player.seen() == {0, 1, 2}
    assert tracks(player, player.run(5)) == [11, 12]


def test_stocks_delete_of_the_playing_row_goes_back_to_the_one_before(fw, player):
    album(player, 5)
    player.run(2)  # 1, 2, 3, playing 3
    delete(player, 2)  # stock's position now names track 4
    assert player.prev() == 0 and player.track(player.mcl.pos) == 2
    assert tracks(player, player.history()) == [1, 2] and player.run(9) == [2, 3]  # tracks 4 and 5 left


@pytest.mark.parametrize('key', ['prev', 'next'])
def test_stocks_delete_of_the_last_row_while_it_plays(fw, player, key):
    album(player, 4)
    player.run(3)  # playing track 4, the last
    delete(player, 3)
    assert player.mcl.pos == 3 == len(player.deques[player.handle])
    if key == 'prev':  # back to the one before it, not two back
        assert player.prev() == 0 and player.track(player.mcl.pos) == 3 and player.s.n == 3
    else:  # nothing after it: the queue ends, as at its own end
        assert player.next(0) == -1 and fw.calls('mclStop')


def test_a_pick_after_deleting_the_playing_last_row_plays_on(fw, player):
    """The cursor stays inside the order after the playing last row is deleted: Next ends the queue, and a pick
    plays the rows after it."""
    album(player, 4)
    player.start_queue(3)
    player.mcl.pos = 3
    delete(player, 3)
    fw.fn('playback_poll', None)()
    assert player.s.cursor < player.s.n and player.next(0) == -1
    player.start_queue(1)
    player.mcl.pos = 1
    assert tracks(player, player.run(4)) == [3]


def test_deletes_after_the_playing_last_row_keep_the_cursor_inside_the_order(fw, player):
    """Play Next X, then the last row picked and deleted while it plays, then two rows more: the cursor stays
    inside the shrinking order, where a pick of X makes play_now shift its entries (it shifted them up to a cursor
    past the order's end, writing past its allocation)."""
    album(player, 4)
    queue_insert(fw, player, [player.song(b'/m/X/01.flac', b'X', track=1)], 1)
    player.start_queue(4)
    player.mcl.pos = 4
    for row in (4, 3, 2):
        delete(player, row)
        fw.fn('playback_poll', None)()
        assert player.s.cursor < player.s.n
    assert player.pending() == [1]
    player.start_queue(1)
    player.mcl.pos = 1
    assert player.run(4) == []
    assert player.pending() == [] and player.s.cursor == 1


def test_stocks_delete_off_the_ui_thread_waits_for_its_pass(fw, player):
    poll = fw.fn('playback_poll', None)
    album(player, 5)
    poll()  # the UI thread: pthread_self's 0 here
    player.s.pend[0], player.s.npend = 4, 1
    delete(player, 1)
    fw.mock('fw_pthread_self', lambda *_: 7)  # a headset key's thread
    fw.mock('stock_next_trampoline', lambda *_: 33)
    assert player.next(0) == 33 and player.s.n == 5 and player.pending() == [4]  # stock's way, nothing touched
    fw.mock('fw_pthread_self', lambda *_: 0)
    poll()
    assert player.s.n == 4 and player.pending() == [3]


def test_after_stocks_delete_previous_and_the_preload_wait_for_the_ui_thread_too(fw, player):
    """The UI thread is the one that polls, whatever its number (never 0 on the Q2). Until its pass a headset's Previous
    is stock's and the player's thread preloads nothing: the tables still name the rows as they were."""
    poll, thread = fw.fn('playback_poll', None), 7
    fw.mock('fw_pthread_self', lambda *_: thread)
    fw.mock('stock_prev_trampoline', lambda *_: 33)
    album(player, 6)
    player.run(2)  # 1, 2, 3 played
    player.s.pend[0], player.s.npend = 5, 1  # Play Next: track 6
    poll()
    delete(player, 1)  # track 2
    thread = 9
    assert player.prev() == 33 and fw.fn('ringnav_preload', C.c_int)() == 1 and not fw.calls('mcl_open_preload')
    assert player.s.n == 6 and player.history() == [0, 1, 2] and player.pending() == [5]
    thread = 7
    poll()
    assert player.s.n == 5 and tracks(player, player.history()) == [1, 3] and tracks(player, player.pending()) == [6]
    assert player.next(0) >= 0 and player.track(player.mcl.pos) == 6
    assert player.prev() == 0 and player.track(player.mcl.pos) == 3


def test_a_queue_stock_grew_gets_a_new_order(fw, player):
    album(player, 4)
    player.run(1)
    player.s.pend[0], player.s.npend = 3, 1
    player.deques[player.handle].append(player.song(b'/m/A/05.flac', b'A', track=5))
    fw.fn('playback_poll', None)()
    assert player.s.n == 5 and player.pending() == [] and player.history() == [1]


def test_move_makes_a_track_next(fw, player):
    move = fw.fn('playback_move', C.c_int, C.c_uint)
    player.load(player.albums(6))
    assert player.set(0, 1) == 1
    pick = player.up_next()[-1]
    assert move(pick) == pick and player.up_next()[0] == pick and player.pending() == [pick]
    assert len(player.up_next()) == 5


@pytest.mark.parametrize('case', ['inactive', 'current', 'past', 'resized'])
def test_move_refuses(fw, player, case):
    move = fw.fn('playback_move', C.c_int, C.c_uint)
    player.load(player.albums(6), 2)
    assert player.set(0, 1) == 1
    if case == 'inactive':
        player.clear()
    if case == 'resized':
        player.deques[player.handle].pop()
    assert move({'current': 2, 'past': 6}.get(case, 1)) == -1 and player.pending() == []


def test_a_move_is_what_the_player_is_given_next_and_is_saved(saved):
    """The player asks for its next song ahead of time, and the answer is kept: a move forgets it, and writes the
    snapshot, so neither the song after this one nor a restart goes by the list as it was."""
    full_queue(saved)
    saved.s.npend = 0
    saved.checkpoint()
    move = saved.fw.fn('playback_move', C.c_int, C.c_uint)
    was, pick = saved.up_next()[:2]
    assert saved.successor(1) == was
    old = saved.queue_file()
    assert move(pick) == pick and saved.successor(1) == pick
    assert saved.queue_file() != old and snapshot(saved.queue_file())['pending'] == [pick]


def test_an_insert_remaps_every_index(fw, player):
    insert = fw.fn('playback_insert', None, C.c_uint, C.c_uint, C.c_int)
    rows = player.load(player.albums(3, 3))
    assert player.set(0, 1) == 1
    played = player.run(2)
    playing = player.mcl.pos
    pending, seen, history = rows[5], {rows[i] for i in player.seen()}, [rows[i] for i in player.history()]
    player.s.pend[0], player.s.npend = rows.index(pending), 1
    at, new = playing + 1, [player.song(b'/m/N/%d.flac' % i, b'N', track=i + 1) for i in range(2)]
    rows[at:at] = new
    player.load(rows, playing)
    insert(at, 2, 1)
    assert [rows[i] for i in player.pending()] == new + [pending]
    assert {rows[i] for i in player.seen()} >= seen and [rows[i] for i in player.history()] == history
    assert player.up_next()[:3] == [at, at + 1, rows.index(pending)]


@pytest.mark.parametrize('n', [63, 64, 65, 5000])
def test_play_next_keeps_the_first_64_pending_and_the_whole_insert_in_the_queue(fw, player, n):
    rows = player.load(player.albums(3))
    assert player.set(0, 1) == 1 and player.set(1, ONE_PASS) == 1
    player.s.npend = 2
    player.s.pend[:2] = [2, 1]
    rows[1:1] = [player.song(b'/m/N/%d.flac' % i) for i in range(n)]
    player.load(rows)
    fw.fn('playback_insert', None, C.c_uint, C.c_uint, C.c_int)(1, n, 1)
    expected = (list(range(1, n + 1)) + [n + 2, n + 1])[:64]
    assert player.pending() == player.up_next() == expected
    assert sorted(player.order()) == list(range(n + 3))


@pytest.mark.parametrize('next_', [0, 1])
def test_a_batch_keeps_pending_picks_on_both_sides_of_the_insert(fw, player, next_):
    rows = player.load(player.albums(65), pos=32)
    assert player.set(0, 1)
    pending = [i for pair in zip(range(32), range(64, 32, -1)) for i in pair]
    player.s.npend = len(pending)
    player.s.pend[:] = pending
    at = 33 if next_ else len(rows)
    rows[at:at] = player.albums(7)
    player.load(rows, pos=32)
    fw.fn('playback_insert', None, C.c_uint, C.c_uint, C.c_int)(at, 7, next_)
    expected = list(range(at, at + 7)) if next_ else []
    expected.extend(i if i < at else i + 7 for i in pending)
    assert player.pending() == expected[:64]
    assert player.seen() == {32}


def test_an_insert_without_advanced_play_only_marks_the_snapshot_stale(fw, player):
    fw.fn('playback_insert', None, C.c_uint, C.c_uint, C.c_int)(0, 3, 1)
    assert player.s.dirty == 1 and player.s.n == 0 and not fw.calls('fw_send')


def queue_insert(fw, player, add, next_):
    pool = player.deques.new()
    C.c_uint64.from_address(O['MCL_POOL']).value = pool
    return pool, fw.fn('playback_queue_insert', C.c_uint, C.c_void_p, C.c_void_p, C.c_int)(
        player.handle, player.deques.new(add), next_)


def paths(records):
    return [C.string_at(struct.unpack_from('<Q', C.string_at(r, O['REC_SIZE']), O['REC_PATH'])[0]) for r in records]


def album_songs(player, album, tracks):
    return [player.song(b'/m/%s/%02d.flac' % (album, t), album, track=t) for t in tracks]


@pytest.mark.parametrize('shuffle', [0, 3])  # Off, Albums
def test_add_to_queue_of_a_played_albums_song_plays_it(fw, player, shuffle):
    """An album's last song playing in an ordered mode, Add to Queue of its first: the new order sorts the copy
    before the song playing, where only played songs stand, and it plays after it."""
    player.load(album_songs(player, b'A', (1, 2)))
    assert player.set(0, shuffle) == 1 and player.run(1) == [1]
    queue_insert(fw, player, album_songs(player, b'A', (1,)), 0)
    assert player.run(4) == [2]


@pytest.mark.parametrize('second', ['add', 'play next', 'delete'])
@pytest.mark.parametrize('shuffle', [0, 2])  # Off, Songs in Album
def test_an_edit_while_a_play_next_song_plays_keeps_the_album_it_came_into(fw, player, shuffle, second):
    """Album A's first song playing, Play Next of another album's: it plays, then the rest of A. Another edit while
    it plays (Add to Queue, Play Next, View Queue's delete of A3) draws the order again, the rest of A sorted before
    it, and A's rest still plays."""
    player.load(album_songs(player, b'A', (1, 2, 3)))
    assert player.set(0, shuffle) == 1
    queue_insert(fw, player, album_songs(player, b'X', (1,)), 1)
    assert player.run(1) == [1]
    want = {b'/m/A/02.flac', b'/m/A/03.flac'}
    if second == 'delete':
        delete(player, 3)
        fw.fn('playback_poll', None)()
        want.discard(b'/m/A/03.flac')
    else:
        queue_insert(fw, player, album_songs(player, b'Y', (1,)), second == 'play next')
    assert want <= set(paths([player.deques[player.handle][i] for i in player.run(8)]))


@pytest.mark.parametrize('shuffle', [0, 2])  # Off, Songs in Album
def test_an_edit_after_a_queue_jump_leaves_the_songs_it_jumped_over_skipped(fw, player, shuffle):
    """A jump to a later queue row skips the entries between; an edit draws the order again and they stay skipped."""
    fw.mock('stock_start_queue_trampoline', lambda at, *_: 20 + at)
    player.load(album_songs(player, b'A', (1, 2)) + album_songs(player, b'B', (1, 2)) + album_songs(player, b'C', (1, 2)))
    assert player.set(0, shuffle) == 1
    player.start_queue(4)
    player.mcl.pos = 4
    queue_insert(fw, player, album_songs(player, b'Z', (1,)), 0)
    assert not {1, 2, 3} & set(player.up_next())


@pytest.mark.parametrize('next_', [0, 1])
@pytest.mark.parametrize('shuffle', [0, 2])  # Off, Songs in Album
def test_an_edit_after_a_queue_jump_back_does_not_replay_the_songs_before_the_target(fw, player, shuffle, next_):
    """A jump back to an earlier row starts a new round; what the new order draws ahead of the pick stays skipped."""
    fw.mock('stock_start_queue_trampoline', lambda at, *_: 20 + at)
    player.load(album_songs(player, b'A', (1, 2)) + album_songs(player, b'B', (1, 2)) + album_songs(player, b'C', (1, 2)), 4)
    assert player.set(0, shuffle) == 1
    skipped, target = player.cycle()[:2]  # either song can lead album A in the new round
    assert {skipped, target} == {0, 1}
    player.start_queue(target)
    player.mcl.pos = target
    _, at = queue_insert(fw, player, album_songs(player, b'Z', (1,)), next_)
    skipped += skipped >= at
    up = player.up_next()
    assert sorted(up) == sorted(set(range(7)) - {target, skipped})


def test_an_edit_in_shuffle_off_leaves_the_next_pass_sorted(fw, player):
    """Repeat All, album B's first song playing, Add to Queue of a third song of album A: this pass plays it after
    the song playing, where the edit's pin puts it; the next pass is the sort again, A whole and then B."""
    player.load(album_songs(player, b'A', (1, 2)) + album_songs(player, b'B', (1, 2)), 2)
    assert player.set(0, 0) == 1 and player.set(1, REPEAT_ALL) == 1
    queue_insert(fw, player, album_songs(player, b'A', (3,)), 0)
    assert player.order() == [0, 1, 2, 4, 3] and player.cycle() == [0, 1, 4, 2, 3]
    assert player.run(7) == [4, 3, 0, 1, 4, 2, 3]


def test_shuffle_songs_with_repeat_album_leaves_the_other_albums_songs_owed(fw, player):
    """A natural next inside the playing album walks past other albums' songs without playing them; a later Play All
    still has them in Up Next."""
    player.load(player.albums(10, 10))
    player.rng(7)
    assert player.set(0, 1) == 1 and player.set(1, REPEAT_GROUP) == 1  # Shuffle Songs, Repeat Album
    played = {player.mcl.pos} | set(player.run(4))
    album = player.album(player.mcl.pos)
    assert {player.album(i) for i in played} == {album}
    assert player.set(1, ONE_PASS) == 1
    assert {i for i in range(20) if player.album(i) != album} <= set(player.up_next())


def test_an_added_song_of_an_album_already_played_plays_right_after_the_song_playing(fw, player):
    """Off: album B's first song playing, Add to Queue of A's: A sorts before, it plays next, B's rest after it."""
    player.load(album_songs(player, b'A', (1, 2)) + album_songs(player, b'B', (1, 2)), 2)
    assert player.set(0, 0) == 1
    queue_insert(fw, player, album_songs(player, b'A', (3,)), 0)
    assert paths([player.deques[player.handle][i] for i in player.up_next()]) == [b'/m/A/03.flac', b'/m/B/02.flac']


def test_an_edit_under_shuffle_albums_still_plays_the_album_out_first(fw, player):
    """Shuffle Albums draws the albums again at an edit; the rest of the album playing still comes first."""
    rows, tried = player.albums(3, 3, 3), 0
    for seed in range(1, 9):
        player.clear(), player.load(rows), player.rng(seed)
        assert player.set(0, 3) == 1
        before, album = player.up_next(), player.album(player.mcl.pos)
        rest = next((k for k, i in enumerate(before) if player.album(i) != album), len(before))
        tried += rest > 0
        queue_insert(fw, player, album_songs(player, b'Z', (1,)), 0)
        assert player.up_next()[:rest] == before[:rest]
    assert tried >= 4


def test_queue_insert_shifts_the_shuffle_pool_and_last_index(fw, player, mcl):
    rows = player.load(player.albums(5), 1)
    mcl.lastpos = 3
    held = (C.c_int * 3)(0, 2, 4)
    pool = player.deques.new([C.addressof(held) + 4 * i for i in range(3)])
    C.c_uint64.from_address(O['MCL_POOL']).value = pool
    add = [player.song(b'/m/N/1.flac'), player.song(b'/m/N/2.flac')]
    want = paths(rows[:2] + add + rows[2:])
    assert fw.fn('playback_queue_insert', C.c_uint, C.c_void_p, C.c_void_p, C.c_int)(player.handle, player.deques.new(add), 1) == 2
    assert paths(player.deques[player.handle]) == want
    assert list(held) == [0, 4, 6] and player.deques[pool][3:] == [2, 3] and mcl.lastpos == 5


@pytest.mark.parametrize('last', [0, -1], ids=['before the song playing', 'none'])
def test_play_next_leaves_a_last_pick_before_it_alone(fw, player, mcl, last):
    """The Shuffle button's Previous plays the last pick: a song put in after it doesn't move it, and none stays none."""
    player.load(player.albums(5), 1)
    mcl.lastpos = last
    C.c_uint64.from_address(O['MCL_POOL']).value = player.deques.new()
    add = player.deques.new([player.song(b'/m/N/1.flac')])
    assert fw.fn('playback_queue_insert', C.c_uint, C.c_void_p, C.c_void_p, C.c_int)(player.handle, add, 1) == 2
    assert mcl.lastpos == last


def play_next(fw, player, mcl, size, pos, n):
    """Play Next of n songs at pos in a queue of size whose rows libcstl holds: the queue's paths after,
    the index the first lands at and the deques."""
    rows = Rows(fw)
    queue = rows.rows([player.song(b'/q/%d' % i) for i in range(size)])
    C.c_uint64.from_address(O['MCL_POOL']).value = rows.new()
    mcl.pos, rows.peak = pos, rows.live()
    add = rows.new([player.song(b'/n/%d' % i) for i in range(n)])
    at = fw.fn('playback_queue_insert', C.c_uint, C.c_void_p, C.c_void_p, C.c_int)(queue, add, 1)
    return paths(rows[queue]), at, rows


@pytest.mark.parametrize('pos', [0, 3, 5, 6])  # the first of 7, the middle, the one before the last, the last
@pytest.mark.parametrize('n', [0, 1, 2, 6, 9])
def test_play_next_lands_after_the_song_playing(fw, player, mcl, pos, n):
    queue, at, _ = play_next(fw, player, mcl, 7, pos, n)
    old, new = [b'/q/%d' % i for i in range(7)], [b'/n/%d' % i for i in range(n)]
    assert at == pos + 1 and queue == old[:pos + 1] + new + old[pos + 1:]
    if not n: assert not fw.calls('fw_deque_at') and not player.s.dirty


def test_play_next_copies_only_the_new_rows(fw, player, mcl):
    """The queue is never held twice: a library-wide one twice over got demo OOM-killed (staged_into)."""
    queue, _, rows = play_next(fw, player, mcl, 50, 10, 3)
    assert len(queue) == 53 and rows.peak == 53 == rows.live()
    reads = [args[1] for _, args in fw.calls('fw_deque_at')]
    assert reads[:3] == [0, 1, 2] and sorted(reads[3:]) == list(range(11, 53))


def test_remove_moves_whole_rows_once_and_pops_only_the_rejected_song(fw, player):
    queue = player.load(player.albums(50))
    before = [C.string_at(r, O['REC_SIZE']) for r in queue]
    C.c_uint64.from_address(O['MCL_POOL']).value = player.deques.new()
    assert fw.fn('playback_queue_remove', C.c_int, C.c_uint)(7)
    assert [C.string_at(r, O['REC_SIZE']) for r in queue] == before[:7] + before[8:] + [before[7]]
    assert sorted(args[1] for _, args in fw.calls('fw_deque_at')) == list(range(7, 50))
    assert player.deques[player.handle] == queue[:-1]


@pytest.mark.parametrize('removed', [2, 3])
def test_remove_preserves_the_other_copy_s_played_mark_and_history(fw, player, mcl, removed):
    player.load([player.song(b'/m/A/%d.flac' % i, b'A', track=i) for i in (1, 2, 3, 3, 4)])
    mcl.type, mcl.pool = LIBRARY, player.deques.new()
    assert player.set(1, REPEAT_ALL)
    for pick in (2, 4):
        assert fw.fn('playback_move', C.c_int, C.c_uint)(pick) == pick
        assert player.run(1) == [pick]
    assert player.history() == [0, 2, 4]
    assert fw.fn('playback_queue_remove', C.c_int, C.c_uint)(removed)
    expected = [0, 3] if removed == 2 else [0, 2, 3]
    assert mcl.pos == 3 and player.history() == expected and player.seen() == set(expected)


def test_queue_add_goes_to_the_end(fw, player, mcl):
    rows = player.load(player.albums(3), 0)
    mcl.lastpos = -1
    add = [player.song(b'/m/N/1.flac')]
    pool, at = queue_insert(fw, player, add, 0)
    assert at == 3 and player.deques[player.handle] == rows + add and mcl.lastpos == -1
    assert player.deques[pool] == [3]


def test_queue_insert_at_a_position_past_the_queue_appends(fw, player, mcl):
    rows = player.load(player.albums(2), 7)
    add = [player.song(b'/m/N/1.flac')]
    _, at = queue_insert(fw, player, add, 1)
    assert at == 2 and player.deques[player.handle] == rows + add


def test_queue_insert_closes_only_a_preload_it_makes_stale(fw, player, mcl):
    player.load(player.albums(4), 1)
    mcl.preload, mcl.fd = 1, 3
    queue_insert(fw, player, [player.song(b'/m/N/1.flac')], 0)
    assert mcl.preload == 1 and not fw.calls('fw_send')
    queue_insert(fw, player, [player.song(b'/m/N/2.flac')], 1)
    assert mcl.preload == -1 and len(fw.calls('fw_send')) == 1


def test_group_skip_forward_goes_to_the_next_album(fw, player):
    player.load(player.albums(3, 3, 3))
    assert player.set(0, 0) == 1
    order = player.order()
    player.clear(), player.load(player.deques[player.handle], order[0])
    assert player.set(0, 0) == 1
    group = player.s.groups[player.mcl.pos]
    assert player.group_skip(1) == 1 and player.s.groups[player.mcl.pos] != group
    assert player.mcl.pos == order[3] and player.track(player.mcl.pos) == 1


def test_group_skip_forward_at_the_last_album(fw, player):
    rows = player.load(player.albums(2, 2))
    assert player.set(0, 0) == 1
    last = player.order()[-1]
    player.clear(), player.load(rows, last)
    assert player.set(0, 0) == 1
    assert player.group_skip(1) == 0 and player.mcl.pos == last
    assert player.set(1, REPEAT_ALL) == 1
    assert player.group_skip(1) == 1 and player.s.groups[player.mcl.pos] != player.s.groups[last]


def test_group_skip_back_returns_to_the_last_albums_start(fw, player):
    rows = player.load(player.albums(3, 3))
    assert player.set(0, 0) == 1
    order = player.order()
    player.clear(), player.load(rows, order[0])
    assert player.set(0, 0) == 1
    player.run(4)
    assert player.mcl.pos == order[4]
    assert player.group_skip(0) == 1 and player.mcl.pos == order[0] and player.seen() >= {order[0]}
    assert not player.seen() & set(order[1:3]) and player.history()[-1] == order[0]


def test_group_skip_back_with_nothing_before(fw, player):
    player.load(player.albums(3, 3))
    assert player.set(0, 0) == 1
    assert player.group_skip(0) == 0


def test_group_skip_starts_advanced_play_when_off(fw, player):
    player.load(player.albums(2, 2))
    assert player.group_skip(1) == 1 and player.s.active == 1


def test_a_group_skip_forward_plays_where_it_lands(fw, player):
    """A skip is a start, not the place moved alone: the player is told, the song it had preloaded and Play Next's
    list go, and the album left counts as played whole, so the pass doesn't come back to it."""
    player.load(player.albums(3, 3, 3))
    assert player.set(0, 0) == 1
    order = player.order()
    player.clear(), player.load(player.deques[player.handle], order[0])
    assert player.set(0, 0) == 1
    left, started = set(order[:3]), len(fw.calls('mclStartPlayer'))
    player.s.pend[0], player.s.npend = order[8], 1
    player.mcl.preload, player.mcl.prepos, player.mcl.fd = 1, order[1], 9
    assert player.group_skip(1) == 1 and player.mcl.pos == order[3]
    assert len(fw.calls('mclStartPlayer')) == started + 1
    assert player.mcl.preload == 0 and [c[1][0] for c in fw.calls('fw_send')] == [9]
    assert player.pending() == [] and player.seen() == left | {order[3]}
    assert not left & set(player.run(20))


def test_a_group_skip_back_plays_where_it_lands(fw, player):
    """Back to the album before: started too, Play Next's list gone, and the history cut back to where that album
    was left, so a second skip back goes on from there."""
    rows = player.load(player.albums(3, 3))
    assert player.set(0, 0) == 1
    order = player.order()
    player.clear(), player.load(rows, order[0])
    assert player.set(0, 0) == 1
    player.run(4)
    before, started = player.history(), len(fw.calls('mclStartPlayer'))
    player.s.pend[0], player.s.npend = order[5], 1
    player.mcl.preload, player.mcl.prepos, player.mcl.fd = 1, order[5], 9
    assert player.group_skip(0) == 1 and player.mcl.pos == order[0]
    assert len(fw.calls('mclStartPlayer')) == started + 1 and player.mcl.preload == 0
    assert player.pending() == [] and player.history() == before[:before.index(order[3])] + [order[0]]


def test_previous_album_regroups_split_tracks_without_reordering_the_rest(player):
    order = [6, 1, 7, 5, 3, 4, 0, 2]
    cycle = order[::-1]
    plan(player, order, cursor=1, groups=[0, 1, 2, 1, 0, 0, 6, 7], cycle=cycle, shuffle=3)
    player.load(player.albums(8), 1)
    player.s.hn = 2
    player.s.history[0], player.s.history[1] = 4, 1
    assert player.group_skip(0) == 1 and player.mcl.pos == 5 and player.s.cursor == 1
    assert player.order() == [6, 5, 4, 0, 1, 7, 3, 2] and player.cycle() == cycle


def test_a_group_skip_back_at_a_rounds_start_leaves_no_album_behind(fw, player):
    """Shuffle Albums and Repeat All: Previous Album at a new round's first album goes back to the last round's last
    album, which plays on, and the new round's other albums still play after it."""
    rows = player.load(player.albums(2, 2, 2))
    start = next(i for i in range(6) if player.track(i) == 1)
    for seed in range(1, 9):
        player.clear(), player.load(rows, start), player.rng(seed)
        assert player.set(0, 3) == 1 and player.set(1, REPEAT_ALL) == 1
        player.run(6)
        assert player.group_skip(0) == 1 and not left_behind(player)
        landed = player.mcl.pos
        assert player.album(player.run(1)[0]) == player.album(landed)


# Next Album where the hold menu offers it: Shuffle Albums, and Albums and Songs (docs/manual/guide.html).
def next_album_rows(player):
    """Album A at queue rows 0, 4 and 9, the first and the last, its last song first; B, C and D between."""
    a = album_songs(player, b'A', (1, 2, 3))
    return [a[2], *album_songs(player, b'B', (1, 2, 3)), a[0], *album_songs(player, b'C', (1, 2)),
            *album_songs(player, b'D', (1, 2)), a[1]]


@pytest.mark.parametrize('shuffle', [3, 4])
@pytest.mark.parametrize('seed', SEEDS)
@pytest.mark.parametrize('then', ['play on', 'add to queue', 'repeat all'])
def test_next_album_under_the_album_shuffles_lands_on_up_next_s_next_album(fw, player, press, shuffle, seed, then):
    """With no Play Next waiting, Next Album plays the first song Up Next lists that isn't of the album playing, and
    is a press. The album left counts as played whole: the rest of the pass is every other song not yet heard, as Up
    Next then lists it, also after an Add to Queue redraws the order. Under Repeat All it is this pass's next album."""
    player.load(next_album_rows(player), 4)  # A's first song playing
    player.mcl.type = LIBRARY
    player.rng(seed)
    assert player.set(0, shuffle) == 1 and player.set(1, REPEAT_ALL if then == 'repeat all' else ONE_PASS) == 1
    album = {0, 4, 9}
    want = next(i for i in player.up_next() if i not in album)
    assert player.group_skip(1) == 1 and player.mcl.pos == want and press.value == 5001
    if then == 'add to queue':
        queue_insert(fw, player, album_songs(player, b'Z', (1,)), 0)
    rest = set(range(len(player.deques[player.handle]))) - album - {want}
    ahead = player.up_next()
    promised = ahead[:len(rest)]
    assert set(promised) == rest and (then == 'repeat all' or ahead == promised) and player.run(len(rest)) == promised


@pytest.mark.parametrize('shuffle', [3, 4])
@pytest.mark.parametrize('repeat', [ONE_PASS, REPEAT_SONG, REPEAT_ALL])
def test_next_album_at_a_pass_s_last_album(fw, player, shuffle, repeat):
    """Under Play All there is no album after the last, so nothing moves. Under Repeat All it is Up Next's first song
    of another album, in the next pass, whose album then plays on. Under Repeat Song it goes round too (the code's
    s.repeat >= 3, as Next does) to another album, which Next stays in. Some draws start the next pass with the album
    playing, which the skip has to pass over."""
    rows = player.load(player.albums(2, 2, 2))
    start, wrapped = next(i for i in range(6) if player.track(i) == 1), 0
    for seed in range(1, 31):  # about a third of the draws start the next pass with the album playing
        player.clear(), player.load(rows, start), player.rng(seed)
        assert player.set(0, shuffle) == 1 and player.set(1, repeat) == 1 and player.group_skip(1) == 1
        assert player.group_skip(1) == 1  # to the last album, the pass's last
        album, ahead = player.album(player.mcl.pos), player.up_next()
        state = (player.mcl.pos, player.order(), player.seen(), player.history())
        if repeat == ONE_PASS:
            assert player.group_skip(1) == 0 and (player.mcl.pos, player.order(), player.seen(), player.history()) == state
            continue
        wrapped += player.album(player.cycle()[0]) == album
        assert player.group_skip(1) == 1 and player.album(player.mcl.pos) != album
        assert repeat != REPEAT_ALL or player.mcl.pos == next(i for i in ahead if player.album(i) != album)
        landed = player.album(player.mcl.pos)
        assert player.next(0) >= 0 and player.album(player.mcl.pos) == landed
    assert repeat == ONE_PASS or wrapped


@pytest.mark.parametrize('shuffle', [3, 4])
def test_next_album_while_walking_back_follows_the_history_shown_in_up_next(player, shuffle):
    player.load(player.albums(2, 2, 2))
    assert player.set(0, shuffle) and player.set(1, REPEAT_ALL)
    path = player.run(5)
    for _ in range(4):
        assert player.prev() == 0
    assert player.mcl.pos == path[0] and player.up_next()[:4] == path[1:]
    expected = next(x for x in path[1:] if player.album(x) != player.album(path[0]))
    assert player.group_skip(1) == 1 and player.mcl.pos == expected


@pytest.mark.parametrize('shuffle', [2, 3, 4])
@pytest.mark.parametrize('forward', [0, 1])
@pytest.mark.parametrize('back', [2, 3])
def test_an_album_skip_part_way_back_goes_on_from_the_album_it_lands_on(player, shuffle, forward, back):
    """Three albums of two songs heard once, Previous back into the second: the next album's songs, or the first album's
    again and then the ones walked back over. What was heard before that stays heard."""
    player.load(player.albums(2, 2, 2))
    assert player.set(0, shuffle) == 1 and player.set(1, REPEAT_ALL) == 1
    path = [player.mcl.pos] + player.run(5)
    for _ in range(back):
        assert player.prev() == 0
    assert player.group_skip(forward) == 1 and player.mcl.pos == path[4 if forward else 0]
    rest = path[5:] if forward else path[1:2] + path[6 - back:]
    assert player.up_next()[:len(rest)] == rest == player.run(len(rest))


@pytest.mark.parametrize('shuffle', [3, 4])
@pytest.mark.parametrize('back', [False, True])
def test_next_and_previous_album_in_a_one_album_queue_move_nothing(fw, player, shuffle, back):
    player.load(player.albums(3), 0)
    assert player.set(0, shuffle) == 1 and player.set(1, REPEAT_ALL) == 1
    if back:
        player.run(2)
        assert player.prev() == 0
    state = (player.mcl.pos, player.order(), player.seen(), player.history(), player.up_next())
    assert player.group_skip(1) == 0 and player.group_skip(0) == 0
    assert (player.mcl.pos, player.order(), player.seen(), player.history(), player.up_next()) == state


@pytest.mark.parametrize('repeat', [ONE_PASS, REPEAT_ALL])
def test_previous_album_under_shuffle_off_brings_back_the_album_left_after_it(fw, player, repeat):
    """Albums from C's first song, Next Album, then Shuffle Off, then Previous Album. It lands on C's
    first song with nothing left behind: when Off's order puts C after the album left, Previous Album moves C in front
    of the song left (docs/internals.md, Manual skip; only a plain ordered Repeat All round is left as it was). C's
    other song plays next, then the album left's other song, and the song heard there doesn't come again this pass."""
    rows = [r for name in (b'A', b'B', b'C', b'D') for r in album_songs(player, name, (1, 2))]
    tried = 0
    for seed in range(1, 17):
        player.clear(), player.load(rows, 4), player.rng(seed)
        assert player.set(0, 3) == 1 and player.set(1, repeat) == 1 and player.group_skip(1) == 1
        left = player.mcl.pos  # the album left's first song, heard
        tried += left < 6  # A or B, which Off sorts before C: C moves; D after C leaves nothing to move
        assert player.set(0, 0) == 1 and player.group_skip(0) == 1
        assert player.mcl.pos == 4 and not left_behind(player)
        rest = player.run(8)
        assert rest[:2] == [5, left + 1] and (repeat == REPEAT_ALL or left not in rest)
    assert tried >= 3


@pytest.mark.parametrize('first, change', [(3, (0, 4)), (4, (2, 1)), (3, (1, REPEAT_ALL))])
def test_previous_album_after_a_change_plays_that_album_then_the_one_left(fw, player, first, change):
    """A's first song (queue row 0), Next Album, then a Shuffle, Group by or Repeat change that draws the order again
    with the album playing first: Previous Album moves A in front of the song left, a whole order still; A plays on,
    then the album left's other song; the song heard there doesn't come again this pass; and Next Album then plays Up
    Next's first song of another album."""
    rows = [r for name in (b'A', b'B', b'C', b'D') for r in album_songs(player, name, (1, 2))]
    for seed in range(1, 11):
        player.clear(), player.load(rows, 0), player.rng(seed)
        assert player.set(0, first) == 1 and player.set(1, ONE_PASS) == 1 and player.group_skip(1) == 1
        left = player.mcl.pos
        assert player.set(*change) == 1 and player.group_skip(0) == 1
        at = player.mcl.pos
        assert at in (0, 1)
        check_order(player, player.s.shuffle, at)
        ahead = player.up_next()
        assert ahead[:2] == [1 - at, left ^ 1] and left not in ahead[:6]
        assert player.group_skip(1) == 1 and player.mcl.pos == left ^ 1


# A load.
def names(rng, seeds, count=2000):
    """Random names without a NUL, and the seeds cut short and bitten."""
    for _ in range(count):
        if rng.random() < .4:
            yield bytes(rng.randrange(1, 256) for _ in range(rng.randrange(64)))
        else:
            data = bytearray(rng.choice(seeds))
            del data[rng.randrange(len(data) + 1):]
            for _ in range(rng.randrange(3)):
                if data:
                    data[rng.randrange(len(data))] = rng.randrange(1, 256)
            yield bytes(data)


def test_audio_extension_any_name(fw):
    hook = fw.fn('ringnav_audio_extension', C.c_void_p, C.c_char_p, C.c_void_p)
    formats = b'.mp3.flac.wav'
    for name in names(random.Random(0xa7), [b'.m4b', b'.M4b', b'.mp3', b'.flac']):
        ext = C.create_string_buffer(name)
        got = hook(formats, ext)
        if name.lower() == b'.m4b':
            assert got == C.addressof(ext)
        else:
            assert (got is not None) == (name in formats)


def test_speed_folder_any_path(fw):
    folder = C.create_string_buffer(1024)
    get = fw.fn('playback__speed_folder', C.c_int, C.c_char_p, C.c_void_p)
    for name in names(random.Random(0x5f), [b'/a/b.flac', b'/b', b'/' + b'x' * 1022 + b'/f', b'/' + b'y' * 1021 + b'/f']):
        cut = name.rfind(b'/')
        fits = name[:1] == b'/' and cut + 1 < 1024 and cut + 1 < len(name)
        assert get(name, folder) == fits and (not fits or folder.value == name[:cut + 1])


def test_a_speed_file_any_bytes(saved, fw):
    saved.load([saved.song(b'/b/a/1.m4b')], 0)
    name = speed_files(saved, b'/b/a/', 2)
    good = saved.disk.files[name]
    rng, mode = random.Random(0x5fe), fw.var('g_playspeed_mode', C.c_ubyte)
    start = fw.fn('playback_speed_start', None)
    for _ in range(1500):
        data = bytearray(good)
        kind = rng.randrange(4)
        if kind == 0:
            data[rng.randrange(1028):] = b''
        elif kind == 1:
            data[rng.randrange(1028)] = rng.randrange(256)
        elif kind == 2:
            data[1024:] = struct.pack('<I', rng.choice((0, 3, 4, 0xffffffff, rng.getrandbits(32))))
        else:
            data[:] = rng.randbytes(1028)
        saved.disk.files[name] = bytes(data)
        mode.value = 9
        start()
        whole = len(data) == 1028 and data[1023] == 0 and bytes(data).split(b'\0')[0] == b'/b/a/'
        value = struct.unpack_from('<I', data, 1024)[0] if whole else 4
        assert mode.value == (value if value < 4 else 0)


def test_a_load_ends_advanced_play_and_counts(fw, player):
    rows = player.load(player.albums(3))
    assert player.set(0, 3) == 1
    fw.mock('stock_load_trampoline', lambda q, at, kind, *_: 11)
    assert player.ringnav_load(player.handle, 0, 2) == 11
    assert player.s.active == 0 and fw.var('playback_loads', C.c_uint).value == 1


def test_a_library_load_keeps_a_repeat_or_track_shuffle(fw, player):
    """A library pick keeps advanced play's song shuffle (ringnav_load) and drops Play Next. It starts a new pass, as a
    new load does: only the pick counts as played, so the pass then plays each other song once (docs/manual/guide.html:
    a shuffle plays all songs one time)."""
    player.load(player.albums(3))
    assert player.set(0, 1) == 1 and player.set(1, ONE_PASS) == 1 and len(player.run(2)) == 2  # the pass heard
    player.mcl.pos = 0  # the list's first row picked again: the default stock load stub leaves the queue as it is
    player.s.pend[0], player.s.npend = 1, 1
    assert player.ringnav_load(player.handle, 0, LIBRARY) == 0
    assert player.s.active == 1 and player.s.npend == 0 and player.s.shuffle == 1
    assert player.history() == [0] and sorted([0] + player.run(10)) == [0, 1, 2]


@pytest.mark.parametrize('shuffle, grouping, active', [(3, 0, 0), (4, 0, 0), (3, 1, 1)])
def test_shuffle_albums_end_with_another_queue(fw, player, shuffle, grouping, active):
    player.load(player.albums(3))
    assert player.set(0, shuffle) == 1
    player.s.grouping = grouping
    player.ringnav_load(player.handle, 0, FOLDER)
    assert player.s.active == active


def test_a_restored_load_keeps_its_type_and_its_state(fw, player, mcl):
    player.load(player.albums(3))
    assert player.set(0, 1) == 1
    mcl.type, player.s.restoring = 0xf00a, 2
    seen = []
    fw.mock('stock_load_trampoline', lambda q, at, kind, *_: seen.append(kind & 0xffffffff))
    player.ringnav_load(player.handle, 0, 5)
    assert seen == [0xf00a] and player.s.active == 1 and player.s.restoring == 0


def test_the_mode_shuffle_songs_replaced_comes_back_once(fw, player, mcl):
    shuffle = fw.fn('playback_shuffle', C.c_int, C.c_int)
    unshuffle = fw.fn('playback_unshuffle', C.c_int)
    player.load(player.albums(3))
    mcl.mode = 3
    assert unshuffle() == 3
    assert shuffle(0) == 1 and player.s.shuffle == 1 and player.s.repeat == REPEAT_ALL and player.s.folder == 0
    mcl.mode = 2
    assert unshuffle() == 0 and unshuffle() == 2


def test_stock_shuffle_mode_is_not_kept_to_restore(fw, player, mcl):
    player.load(player.albums(3))
    assert fw.fn('playback_shuffle', C.c_int, C.c_int)(2) == 1
    mcl.mode = 1
    assert fw.fn('playback_unshuffle', C.c_int)() == 1


@pytest.mark.parametrize('kind', [FOLDER, LIBRARY, 0xf1, 0xf2])  # 0xf1, 0xf2: a Tidal or an app's album
def test_load_restores_the_mode_shuffle_songs_replaced(fw, player, kind):
    player.load(player.albums(3))
    fw.fn('playback_shuffle', C.c_int, C.c_int)(3)
    fw.fn('ringnav_load', C.c_int, C.c_void_p, C.c_int, C.c_int)(player.handle, 0, kind)
    assert [c[1][:2] for c in fw.calls('config_playmode')] == [(3, 1)]


def test_a_mode_choice_ends_advanced_play_but_stock_shuffle_keeps_groups(fw, player):
    mode = fw.fn('ringnav_mode', C.c_int, C.c_int)
    player.load(player.albums(3))
    assert player.set(0, 3) == 1
    mode(2)
    assert player.s.active == 1
    mode(0)
    assert player.s.active == 0


@pytest.mark.parametrize('shuffle, repeat', [(1, ONE_PASS), (2, ONE_PASS), (0, REPEAT_GROUP)],
                         ids=['shuffle all songs', 'songs in each album', 'repeat album'])
def test_the_shuffle_button_ends_the_menus_shuffle_and_repeat(fw, player, shuffle, repeat):
    """docs/manual/guide.html: a play mode chosen with the button clears these options, but not during Shuffle Albums
    or Folders."""
    player.load(player.albums(3, 3))
    assert player.set(0, shuffle) == 1 and player.set(1, repeat) == 1
    fw.fn('ringnav_mode', C.c_int, C.c_int)(2)
    option = fw.fn('playback_option', C.c_int, C.c_int)
    assert (option(0), option(1)) == (0, ONE_PASS)
    assert [c[1][0] for c in fw.calls('stock_mode_trampoline')] == [2]


def test_listable(fw, player, mcl):
    """A card app's playnext under stock Shuffle takes the queue over as Shuffle Songs (playback_listable):
    Previous after a Next comes back to the song playing (docs/manual/guide.html: Previous follows the songs that you
    played), and the other two songs play next. Shuffle Off ends it."""
    listable = fw.fn('playback_listable', C.c_int)
    player.load(player.albums(3))
    assert listable() == 0
    mcl.mode = 2
    assert listable() == 1 and player.s.shuffle == 1  # stock Shuffle, given an order
    assert player.next(0) >= 0 and player.prev() >= 0 and player.mcl.pos == 0
    assert sorted(player.run(2)) == [1, 2]
    player.set(0, 0)
    assert listable() == 0


@pytest.mark.parametrize('active, mode, pos, n, expected', [
    (0, 2, 0, 3, -2), (0, 2, 0, 1, -1), (0, 2, 3, 3, -1),  # stock Shuffle draws at the change
    (0, 0, 0, 3, 1), (0, 3, 2, 3, 0), (0, 3, 1, 3, 2), (0, 1, 0, 3, -1),  # Repeat All wraps
])
def test_crossfades_next_without_advanced_play(fw, player, active, mode, pos, n, expected):
    player.load([0] * n, pos)
    player.mcl.mode = mode
    assert fw.fn('playback__playback_next', C.c_int)() == expected


def test_crossfades_next_in_advanced_play(fw, player):
    plan(player, [0, 1, 2], seen=(0,))
    assert fw.fn('playback__playback_next', C.c_int)() == 1


# The back of stock Shuffle's Previous.
def test_back_returns_the_track_previous_left_once(fw, player, mcl):
    back = fw.fn('playback_back', C.c_int)
    prev = fw.fn('ringnav_prev', C.c_int)
    player.load([0] * 5, 3)
    mcl.mode = 2
    fw.mock('stock_prev_trampoline', lambda *_: setattr(mcl, 'pos', 1))
    prev()
    assert back() == 3 and back() == -1


def test_back_needs_the_track_previous_landed_on(fw, player, mcl):
    player.load([0] * 5, 3)
    mcl.mode = 2
    fw.mock('stock_prev_trampoline', lambda *_: setattr(mcl, 'pos', 1))
    fw.fn('ringnav_prev', C.c_int)()
    mcl.pos = 2
    assert fw.fn('playback_back', C.c_int)() == -1


def test_back_is_stock_shuffles_only(fw, player, mcl):
    player.load([0] * 5, 3)
    mcl.mode = 0
    fw.mock('stock_prev_trampoline', lambda *_: setattr(mcl, 'pos', 1))
    fw.fn('ringnav_prev', C.c_int)()
    assert fw.fn('playback_back', C.c_int)() == -1


# The file extension hook.
def test_audio_extension(fw):
    keep = C.create_string_buffer(b'.mp3.flac')
    ext = C.create_string_buffer(b'.M4B')
    hook = fw.fn('ringnav_audio_extension', C.c_void_p, C.c_void_p, C.c_void_p)
    assert hook(keep, ext) == C.addressof(ext)
    assert hook(keep, C.create_string_buffer(b'.flac')) == C.addressof(keep) + 4
    assert hook(keep, C.create_string_buffer(b'.mp4')) is None


# Stock's folder listing and scan, where they call ours.
@pytest.mark.parametrize('sheets, song, found', [
    ([b'Live at Leeds.cue', b'Live.cue'], b'Live.flac', 1), ([b'Live.cue', b'Live at Leeds.cue'], b'Live at Leeds.flac', 1),
    ([b'A.cue', b'ab.cue', b'a.b.cue'], b'a.flac', None), ([b'live.cue', b'live.x.CUE'], b'live.x.flac', 1),
    ([b'a.cue', b'a.CUE'], b'a.flac', 0), ([], b'a.flac', None), ([b'01'], b'01', 0)])
def test_a_song_takes_the_first_sheet_of_its_own_whole_name(fw, sheets, song, found):
    """The iterator stays on the match: stock erases that entry next."""
    texts, at = [C.create_string_buffer(s) for s in sheets], [0]
    fw.mock('fw_deque_begin', lambda *_: at.__setitem__(0, 0))
    fw.mock('fw_iterator_next', lambda *_: at.__setitem__(0, at[0] + 1))
    fw.mock('fw_iterator_get_pointer', lambda *_: C.addressof(texts[at[0]]))
    it = (C.c_void_p * 7)()
    got = fw.fn('ringnav_find_cue', C.c_void_p, C.c_void_p, C.c_char_p, C.c_uint, C.c_void_p)(1, song, len(sheets), it)
    assert got == (None if found is None else C.addressof(texts[found])) and (found is None or at[0] == found)


@pytest.mark.parametrize('name, suffix', [
    (b'track.flac', b'.flac'), (b'.m3u8', b'.m3u8'), (b'one..mp3', b'.mp3'), (b'x.a.bc', b'a.bc'),
    (b'file.txtx5', b'xtx5'), (b'none', b'none'), (b'a', b'89Aa'), (b'', b'789A')])
def test_the_listing_checks_four_bytes_unless_the_last_extension_is_five(fw, name, suffix):
    entry = C.create_string_buffer(b'0123456789A' + name)
    at = fw.fn('ringnav_listing_suffix', C.c_void_p, C.c_void_p)(entry)
    assert at == C.addressof(entry) + 11 + len(name) - len(suffix) and C.string_at(at) == suffix


class PlaylistEntry(C.Structure):
    """playback.c's struct playlist_entry: stock's stack at toolsGetDirectoryM3u8."""
    _fields_ = [('path', C.c_char * 512), ('row', C.c_uint * (O['REC_SIZE'] // 4)), ('dot', C.c_void_p)]


def at_low(low, n):
    """The n bytes at each readable address ending in these 32 bits: a record's 4-byte word keeps no more of a pointer here."""
    found = []
    with open('/proc/self/maps') as maps, open('/proc/self/mem', 'rb', 0) as memory:
        for line in maps:
            start, end = (int(x, 16) for x in line.split()[0].split('-'))
            address = start & ~0xffffffff | low
            if start <= address < end - n and line.split()[1][0] == 'r' and '[v' not in line:
                memory.seek(address)
                found.append(memory.read(n))
    return found


FOLDER_M3U = b'/mnt/mmc/_explaylist_data'


@pytest.mark.parametrize('name, title', [
    (b'Vol. 2.m3u', b'Vol. 2'), (b'Road trip.m3u8', b'Road trip'),
    (b'n' * (506 - len(FOLDER_M3U)) + b'.m3u', b'n' * (506 - len(FOLDER_M3U))), (b'n' * (507 - len(FOLDER_M3U)) + b'.m3u', None)])
def test_a_playlist_file_is_listed_by_its_name_up_to_the_last_dot(fw, name, title):
    """Its path with the NUL fits stock's 512 bytes, or it is left out."""
    entry, text, rows = PlaylistEntry(), C.create_string_buffer(name), []
    entry.dot = C.addressof(text) + name.rindex(b'.')
    fw.mock('fw__deque_push_back', lambda q, row, *_: rows.append(
        (q, entry.path, title + b'\0' in at_low(C.c_uint.from_address(row + O['REC_NAME']).value, len(title) + 1))))
    fw.fn('ringnav_playlist_row', None, C.c_char_p, C.c_void_p, C.c_void_p, C.c_void_p)(FOLDER_M3U, text, 5, C.byref(entry))
    assert rows == ([(5, FOLDER_M3U + b'/' + name, True)] if title else [])


@pytest.mark.parametrize('folder, name, path', [
    (b'/mnt/mmc', b'a.flac', b'/mnt/mmc/a.flac'), (b'/mnt/mmc/', b'a.flac', b'/mnt/mmc/a.flac'),
    (b'/' * 1000, b'n' * 21, b'/' * 1000 + b'n' * 21), (b'd' * 1000, b'n' * 21, b'd' * 1000 + b'/' + b'n' * 21),
    (b'd' * 1000, b'n' * 22, None)])
def test_a_listed_file_s_path_has_one_slash_and_fits_1024_bytes(fw, folder, name, path):
    """Its shown name is a copy, as stock composes a kana's marks in it: the path keeps the card's bytes."""
    buf, at = block(fw, size=0x800), C.c_void_p()
    shown = fw.fn('ringnav_listing_name', C.c_void_p, C.c_char_p, C.c_char_p, C.c_void_p, C.c_void_p)(folder, name, buf, C.byref(at))
    assert shown == buf + 0x400 and C.string_at(shown) == name
    C.memmove(shown, b'?', 1)
    assert (C.string_at(at.value) if at.value else None) == path


# The wheel: WHEEL_POST and everything after it is stock's, so a stand-in logs each post.
class Wheel:
    def __init__(self, fw, capacity=64, used=0, full=0):
        self.fw = fw
        self.log = (C.c_int * 4096)()
        claim(O['WHEEL_POST'])
        code = b'\x48\xb8' + struct.pack('<Q', C.addressof(self.log)) + bytes.fromhex('8b08 ff00 8b5738 8954c808 8b5720 8954c80c c3')
        C.memmove(O['WHEEL_POST'], code, len(code))
        self.q = (C.c_ushort * 4)(0, used, full, capacity)
        self.loop = C.create_string_buffer(0x40)
        self.info = C.create_string_buffer(0x40)
        struct.pack_into('<Q', self.loop, O['LOOP_QUEUE'], C.addressof(self.q))
        struct.pack_into('<Q', self.info, O['WHEEL_INFO_LOOP'], C.addressof(self.loop))
        self.sample = fw.fn('wheel_sample', None, C.POINTER(C.c_int), C.c_int, C.c_void_p)
        self.post = fw.fn('playback__wheel_post', None, C.c_void_p, C.c_int)
        self.now = 100000
        fw.mock('time_now_ms', lambda *_: self.now)

    def touch(self, x, pressure=1, ret=1):
        s = (C.c_int * 6)(x, 0, pressure)
        self.sample(s, ret, self.info)
        return s[0]

    def lift(self, x=0):
        return self.touch(x, 0)

    def posts(self):
        return [tuple(self.log[2 + 2 * i:4 + 2 * i]) for i in range(self.log[0])]

    def ticks(self):
        """The keys posted: each a press then a release."""
        posts = self.posts()
        assert [event for _, event in posts] == [0x110, 0x114] * (len(posts) // 2)
        assert all(a[0] == b[0] for a, b in zip(posts[::2], posts[1::2]))
        return ['prev' if key == O['KEY_PREV'] else 'next' for key, _ in posts[::2]]


@in_fork
def test_wheel_post_presses_and_releases_the_key(fw):
    wheel = Wheel(fw)
    wheel.post(wheel.info, 172)
    assert wheel.posts() == [(172, 0x110), (172, 0x114)]


@in_fork
@pytest.mark.parametrize('head, tail, full, capacity, posts', [
    (0, 54, 0, 64, 2),   # 10 free: the headroom and the press and release
    (0, 55, 0, 64, 0),
    (60, 50, 0, 64, 2),  # wrapped: 54 used
    (60, 51, 0, 64, 0),
    (0, 0, 0, 64, 2),    # empty, as a head on its tail is unless the full flag says otherwise
    (5, 5, 1, 64, 0),
])
def test_wheel_post_keeps_the_queues_headroom(fw, head, tail, full, capacity, posts):
    wheel = Wheel(fw)
    wheel.q[:] = [head, tail, full, capacity]
    wheel.post(wheel.info, 173)
    assert len(wheel.posts()) == posts


@in_fork
def test_wheel_tick_after_28_units(fw):
    wheel = Wheel(fw)
    wheel.touch(100)
    assert wheel.touch(127) == 100 and wheel.ticks() == []
    assert wheel.touch(128) == 100 and wheel.ticks() == ['prev']


@in_fork
def test_wheel_falling_x_is_next(fw):
    wheel = Wheel(fw)
    wheel.touch(100), wheel.touch(72)
    assert wheel.ticks() == ['next']


@in_fork
def test_wheel_fast_travel_ticks_each_step_and_carries_the_rest(fw):
    wheel = Wheel(fw)
    wheel.touch(50), wheel.touch(110)
    assert wheel.ticks() == ['prev', 'prev']
    wheel.touch(133)
    assert wheel.ticks() == ['prev', 'prev']
    wheel.touch(134)
    assert wheel.ticks() == ['prev'] * 3


@in_fork
def test_wheel_reversal_starts_the_count_again(fw):
    wheel = Wheel(fw)
    wheel.touch(100), wheel.touch(120), wheel.touch(100)
    assert wheel.ticks() == []
    wheel.touch(93)
    assert wheel.ticks() == []
    wheel.touch(72)
    assert wheel.ticks() == ['next']


@in_fork
def test_wheel_crosses_its_seam(fw):
    wheel = Wheel(fw)
    wheel.touch(190), wheel.touch(18)
    assert wheel.ticks() == ['prev']
    wheel.lift(), wheel.touch(10), wheel.touch(182)
    assert wheel.ticks() == ['prev', 'next']


@in_fork
def test_wheel_lift_ends_the_touch(fw):
    wheel = Wheel(fw)
    held = fw.var('wheel_held', C.c_int)
    assert wheel.touch(100) == 100 and held.value == 1
    wheel.touch(120)
    assert wheel.lift(120) == 100 and held.value == 0
    assert wheel.lift(77) == 0  # lifted already: stock sees 0, as it sees after its own lift
    wheel.touch(140), wheel.touch(160)
    assert wheel.ticks() == []  # the carry went with the touch


@in_fork
def test_wheel_read_failures_change_nothing(fw):
    wheel = Wheel(fw)
    wheel.touch(100)
    assert wheel.touch(170, ret=0) == 170 and wheel.touch(170, ret=-1) == 170
    assert wheel.ticks() == []
    assert wheel.touch(128) == 100 and wheel.ticks() == ['prev']


@in_fork
def test_wheel_raw_counts_travel_and_posts_nothing(fw):
    wheel = Wheel(fw)
    fw.var('wheel_raw', C.c_int).value = 1
    wheel.touch(100)
    assert wheel.touch(130) == 100 and wheel.touch(90) == 100
    assert fw.var('wheel_travel', C.c_int).value == -10 and wheel.ticks() == []


@in_fork
@pytest.mark.parametrize('pct, travel', [(50, 28), (100, 14), (200, 7), (150, 10), (160, 9), (20, 70), (10, 140)])
def test_wheel_sensitivity_is_the_travel_per_tick(fw, pct, travel):
    wheel = Wheel(fw)
    fw.fn('wheel_set_pct', None, C.c_int)(pct)
    for x in range(50, 50 + travel, 50):  # under half a turn a sample: more reads as the other way round
        wheel.touch(x)
    wheel.touch(50 + travel - 1)
    assert wheel.ticks() == []
    wheel.touch(50 + travel)
    assert wheel.ticks() == ['prev']


@in_fork
def test_wheel_sensitivity_changed_mid_turn_keeps_the_carrys_share(fw):
    wheel = Wheel(fw)
    wheel.touch(100), wheel.touch(114)  # half of 28
    fw.fn('wheel_set_pct', None, C.c_int)(100)
    wheel.touch(114)
    assert wheel.ticks() == []  # no burst
    wheel.touch(120)
    assert wheel.ticks() == []
    wheel.touch(121)  # the other half of 14
    assert wheel.ticks() == ['prev']


@pytest.mark.parametrize('value, pct', [
    (b'100', 100), (b'50', 50), (b'200', 200), (b'150', 150), (b'', 50), (b'40', 40), (b'10', 10), (b'0', 50), (b'210', 50), (b'105', 50),
    (b'0100', 50), (b' 100', 50), (b'100 ', 50), (b'+100', 50), (b'abc', 50), (b'-100', 50), (b'4294967396', 50),
])
def test_wheel_sensitivity_config(fw, value, pct):
    fw.mock('toolsReadConfig', lambda path, section, key, out, default, *_: C.memmove(out, value + b'\0', len(value) + 1) and 0)
    assert fw.fn('wheel_pct', C.c_int)() == pct
    assert fw.var('playback__wheel_units', C.c_int).value == (28 * 16 * 50 + pct // 2) // pct


def test_wheel_sensitivity_is_read_once(fw):
    pct = fw.fn('wheel_pct', C.c_int)
    assert pct() == 50 and pct() == 50 and len(fw.calls('toolsReadConfig')) == 1


def test_wheel_sensitivity_any_text(fw):
    rng = random.Random(0xfee1)
    current = {}
    fw.mock('toolsReadConfig', lambda path, section, key, out, default, *_: C.memmove(out, current['v'] + b'\0', len(current['v']) + 1) and 0)
    read = fw.var('playback__wheel_read', C.c_int)
    pct = fw.fn('wheel_pct', C.c_int)
    for value in names(rng, [b'100', b'200', b'50', b'150', b'040'], 1500):
        current['v'] = value
        read.value = 0
        good = re.fullmatch(rb'[1-9]\d*', current['v']) and 10 <= int(current['v']) <= 200 and int(current['v']) % 10 == 0
        assert pct() == (int(current['v']) if good else 50)


@pytest.mark.parametrize('n, pct', [(0, 10), (14, 10), (15, 20), (49, 50), (54, 50), (55, 60), (104, 100), (105, 110), (199, 200), (200, 200), (999, 200), (-5, 10)])
def test_wheel_sensitivity_steps_in_tens(fw, n, pct):
    fw.fn('wheel_set_pct', None, C.c_int)(n)
    assert fw.fn('wheel_pct', C.c_int)() == pct


def test_wheel_units_for_a_saved_scale(fw):
    fw.fn('wheel_set_pct', None, C.c_int)(160)
    assert fw.var('playback__wheel_units', C.c_int).value == 140  # 8.75 units, in sixteenths


# The volume guard, screen off.
def dark(fw):
    fw.var('wheel_guard', C.c_int).value = 1
    wheel = Wheel(fw)
    wheel.touch(100)
    return wheel


def guard(fw):
    return fw.var('playback__wh_guard', C.c_int).value


@in_fork
def test_guard_holds_a_brush(fw):
    wheel = dark(fw)
    wheel.touch(190)
    assert wheel.touch(29) == 100 and wheel.ticks() == []  # 129 units, the seam crossed


@in_fork
def test_guard_passes_one_tick_for_28_units_past_it(fw):
    wheel = dark(fw)
    wheel.touch(190)  # 90
    wheel.touch(68)   # 78 more, the seam crossed: 168, 38 past
    assert wheel.ticks() == ['prev'] and guard(fw) == 2080


@in_fork
def test_guard_open_ticks_as_lit_reversals_and_lifts_too(fw):
    wheel = dark(fw)
    wheel.touch(190), wheel.touch(58)  # 158 units across the seam: 28 past
    assert wheel.ticks() == ['prev']
    wheel.touch(20)  # back: a reversal, 38 units
    assert wheel.ticks() == ['prev', 'next']
    wheel.lift()
    wheel.touch(100), wheel.touch(128)
    assert wheel.ticks() == ['prev', 'next', 'prev']


@in_fork
def test_guard_reversal_arms_it_again(fw):
    wheel = dark(fw)
    wheel.touch(180)  # 80
    wheel.touch(170)  # back 10: starts again, the other way
    assert guard(fw) == -160
    wheel.touch(110), wheel.touch(30)  # 150 down in all, 20 past
    assert guard(fw) == 2080 and wheel.ticks() == []


@in_fork
def test_guard_lift_before_it_opens_arms_it_again(fw):
    wheel = dark(fw)
    wheel.touch(180)
    wheel.lift()
    assert guard(fw) == 0


@in_fork
def test_guard_stillness_arms_it_again(fw):
    wheel = dark(fw)
    wheel.touch(190), wheel.touch(48)
    assert guard(fw) == 2080
    wheel.now += 1499
    wheel.touch(48)
    assert guard(fw) == 2080
    wheel.now += 1500
    wheel.touch(48)
    assert guard(fw) == 0


@in_fork
def test_guard_stays_out_of_a_lit_screen(fw):
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    wheel = dark(fw)
    wheel.touch(128)
    assert wheel.ticks() == ['prev'] and guard(fw) == 0


@in_fork
def test_guard_off_by_default_ticks_dark(fw):
    wheel = Wheel(fw)
    wheel.touch(100), wheel.touch(128)
    assert wheel.ticks() == ['prev']


def test_guard_reset(fw):
    fw.var('playback__wh_guard', C.c_int).value = 77
    fw.fn('wheel_guard_reset', None)()
    assert guard(fw) == 0


@pytest.fixture
def wheel(fw):
    """The wheel outside a fork: the stand-in's bytes at WHEEL_POST go back after the test."""
    claim(O['WHEEL_POST'])
    saved = C.string_at(O['WHEEL_POST'], 64)
    yield Wheel(fw)
    C.memmove(O['WHEEL_POST'], saved, len(saved))


def test_the_screen_lighting_arms_the_guard_again(fw, wheel):
    fw.var('wheel_guard', C.c_int).value = 1
    lit = fw.var('g_backlight_status', C.c_ubyte)
    wheel.touch(100), wheel.touch(190), wheel.touch(58)  # 158 units across the seam: 28 past the guard
    assert wheel.ticks() == ['prev']
    lit.value = 1
    wheel.touch(58)
    lit.value = 0
    wheel.touch(86)  # 28 units dark again: a brush, held
    assert wheel.ticks() == ['prev']


def test_a_pockets_rubbing_back_and_forth_never_opens_the_guard(fw, wheel):
    fw.var('wheel_guard', C.c_int).value = 1
    out = O['WHEEL_DARK_GUARD'] - 10  # each stroke short of the guard, and 10 back between them
    x = 10
    wheel.touch(x)
    for stroke in [out, -10] * 4 + [out]:  # far past the guard one way in all; the clock still, so only
        for part in (stroke // 2, stroke - stroke // 2):  # each reversal arms it again; a sample reads
            x = (x + part - 1) % 200 + 1                  # at most half a turn, so a stroke is two
            wheel.touch(x)
    assert wheel.ticks() == []


# Return's stop (ringnav_queue_event): a second Return while the wheel runs away ends its ticks.
class Loop:
    """The UI loop as ringnav_queue_event reaches it: stock's poster in its slot, here a log of (type, key)."""
    def __init__(self, fw, poster=True):
        self.events = []
        self.poster = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(self.posted)
        self.loop = C.create_string_buffer(0x40)
        if poster:
            struct.pack_into('<Q', self.loop, O['LOOP_POST'], C.cast(self.poster, C.c_void_p).value)
        self.queue = fw.fn('ringnav_queue_event', C.c_int, C.c_void_p, C.c_void_p)

    def posted(self, loop, event):
        e = (C.c_uint * 8).from_address(event)
        self.events.append((e[0], e[O['EVENT_KEY'] // 4]))
        return 0

    def send(self, key=O['KEY_RETURN'], kind=O['EVT_KEY_DOWN']):
        event = (C.c_uint * 8)()
        event[0], event[O['EVENT_KEY'] // 4] = kind, key
        return self.queue(self.loop, event)


STOP_TICKS = O['WHEEL_STOP_TICKS']  # the ticks since the first Return a second one needs to stop the wheel


def runaway(wheel, loop, ticks=STOP_TICKS, armed=True):
    """A finger on the ring, Return pressed, then ticks of travel: x rising 28 units a tick."""
    wheel.touch(20)
    if armed:
        loop.send()
    for i in range(1, ticks + 1):
        wheel.touch(20 + 28 * i)
    return 20 + 28 * ticks


def test_return_twice_in_a_runaway_stops_its_ticks_until_the_lift(fw, wheel):
    loop, mute = Loop(fw), fw.var('wheel_mute', C.c_int)
    x = runaway(wheel, loop)
    assert wheel.ticks() == ['prev'] * STOP_TICKS and mute.value == 0  # a first Return only does its own job
    loop.send()
    assert mute.value == 1 and loop.events == [(O['EVT_KEY_DOWN'], O['KEY_RETURN'])] * 2  # both still reach the UI
    wheel.touch(x + 28), wheel.touch(x + 56)
    assert wheel.ticks() == ['prev'] * STOP_TICKS
    wheel.lift()
    assert mute.value == 0
    wheel.touch(100), wheel.touch(128)
    assert wheel.ticks() == ['prev'] * (STOP_TICKS + 1)


def test_a_gap_in_frames_lets_a_stopped_wheel_go(fw, wheel):
    loop = Loop(fw)
    x = runaway(wheel, loop)
    loop.send()
    wheel.now += O['WHEEL_FRESH_MS']
    wheel.touch(x + 28)
    assert fw.var('wheel_mute', C.c_int).value == 0 and wheel.ticks() == ['prev'] * (STOP_TICKS + 1)


@pytest.mark.parametrize('case', ['too few ticks', 'late', 'paused turn', 'no finger', 'release', 'another key'])
def test_returns_in_a_real_turn_stop_nothing(fw, wheel, case):
    loop = Loop(fw)
    if case == 'no finger':  # a touch just lifted, its frames still fresh: a Return now finds nothing on the ring
        wheel.touch(20), wheel.lift()
        loop.send()
    x = runaway(wheel, loop, STOP_TICKS - 1 if case == 'too few ticks' else STOP_TICKS, armed=case != 'no finger')
    if case == 'late':  # still turning, but the first Return was WHEEL_ARM_MS ago: this one is a new first
        for _ in range(4):
            wheel.now += O['WHEEL_ARM_MS'] // 4
            wheel.touch(x)
        x += 28
        wheel.touch(x)
    if case == 'paused turn':  # the finger rests: frames, no ticks
        wheel.now += O['WHEEL_ESCAPE_TICK_MS']
        wheel.touch(x)
    if case == 'release':
        loop.send(kind=O['EVT_KEY_UP'])  # Return's key-up
    else:
        loop.send(O['KEY_NEXT'] if case == 'another key' else O['KEY_RETURN'])
    ticks = len(wheel.ticks())
    wheel.touch(x + 28)
    assert fw.var('wheel_mute', C.c_int).value == 0 and len(wheel.ticks()) == ticks + 1


# wheel_raw's values, playback.h's enum { WHEEL_TICKS, WHEEL_RAW, WHEEL_THUMB }: Cover Flow's thumb, a game's travel
@pytest.mark.parametrize('raw, stops', [(2, 1), (1, 0)], ids=['WHEEL_THUMB', 'WHEEL_RAW'])
def test_cover_flows_thumb_counts_towards_the_stop_and_a_games_travel_does_not(fw, wheel, raw, stops):
    loop = Loop(fw)
    fw.var('wheel_raw', C.c_int).value = raw
    runaway(wheel, loop)
    loop.send()
    assert fw.var('wheel_mute', C.c_int).value == stops and wheel.ticks() == []


def test_the_touch_threads_empty_events_are_not_queued(fw):
    loop = Loop(fw)
    assert loop.send(0, kind=0) == 0 and loop.events == []
    assert loop.send(O['KEY_NEXT']) == 0 and loop.events == [(O['EVT_KEY_DOWN'], O['KEY_NEXT'])]


# The UI loop's idle (loop_wait) ends at an input: here the futex returns at once, so sleep_ms is the idle.
@pytest.mark.parametrize('kind, lit, wakes', [
    (O['EVT_KEY_DOWN'], 0, True), (O['EVT_KEY_UP'], 0, True),  # a key, the screen off too
    (O['EVT_POINTER_FIRST'], 1, True), (O['EVT_POINTER_ABORT'], 1, True),  # a touch, the screen on
    (O['EVT_POINTER_FIRST'], 0, False),  # a touch on a dark screen
    (0x200, 1, False)])  # what another thread queues for the UI
def test_an_input_ends_the_loops_idle(fw, kind, lit, wakes):
    loop, wait = Loop(fw), fw.fn('loop_wait', None, C.c_uint)
    fw.var('g_backlight_status', C.c_ubyte).value = lit
    idles = lambda: [args[0] for _, args in fw.calls('sleep_ms')]
    wait(25)
    assert idles() == [25]  # nothing queued: the idle runs
    loop.send(O['KEY_NEXT'], kind=kind)
    assert loop.events == [(kind, O['KEY_NEXT'])]  # queued before the wake
    wait(25)
    assert idles() == [25] * (2 - wakes)  # an input since the last wait: no idle
    wait(25)
    assert idles() == [25] * (3 - wakes)  # and the pass after idles again


def test_no_loop_or_poster_is_stocks_bad_params(fw):
    assert Loop(fw, poster=False).send() == 0x10  # RET_BAD_PARAMS
    queue = fw.fn('ringnav_queue_event', C.c_int, C.c_void_p, C.c_void_p)
    assert queue(None, (C.c_uint * 8)()) == 0x10 and queue(Loop(fw).loop, None) == 0x10


# The snapshot.
def snapshot(data):
    head = struct.unpack_from(HEADER, data)
    names = 'magic version size checksum n pos elapsed shuffle repeat folder cursor hn npend type'.split()
    h = dict(zip(names, head))
    words = h['n'] * 3 + h['hn'] + h['npend']
    v = struct.unpack_from(f'<{words}I', data, 56)
    n = h['n']
    h['order'], h['cycle'], h['seen'] = list(v[:n]), list(v[n:2 * n]), list(v[2 * n:3 * n])
    h['history'], h['pending'] = list(v[3 * n:3 * n + h['hn']]), list(v[3 * n + h['hn']:])
    at, h['songs'] = 56 + words * 4, []
    if h['version'] >= 5:
        h['ids'] = list(struct.unpack_from(f'<{n}I', data, at))
        at += n * 4
    for _ in range(n):
        size, start, end = struct.unpack_from('<3I', data, at)
        path = data[at + 12:at + 12 + size]
        assert path[-1] == 0
        h['songs'].append((path[:-1], start, end))
        at += 12 + size
    assert at == len(data) == h['size']
    return h


def sealed(data):
    """data with its checksum right, as a torn write's never is."""
    data = bytearray(data)
    data[12:16] = b'\0' * 4
    data[12:16] = struct.pack('<I', fnv1a(data))
    return bytes(data)


class Saved(Player):
    def __init__(self, fw, mcl):
        super().__init__(fw, mcl)
        self.disk = Files(fw)
        self.save = fw.fn('playback_save', None)
        self.memory = fw.fn('ringnav_memory', C.c_int, C.c_void_p)
        self.sec = 0
        fw.mock('mclGetPlayTime', lambda sec, total, *_: C.c_int.from_address(sec).__setattr__('value', self.sec))
        fw.mock('stock_memory_trampoline', lambda *_: -7)
        fw.mock('mclLoadPlayList', self.stock_load)
        fw.var('g_memory_play', C.c_ubyte).value = 2
        self.library = self.deques.new()  # the library's rows, getAllMusic(3)'s order
        fw.mock('getAllMusic', lambda *_: self.fill(self.library))
        self.free = 16  # MiB on /mnt/data
        fw.mock('fw_statfs', self.space)
        fw.mock('stock_dbquery_trampoline', self.by_path)
        self.out = self.deques.new()

    def space(self, path, fs, *_):
        words = (C.c_uint * 32).from_address(fs)
        words[1], words[7] = 4096, self.free * 256

    def checkpoint(self, sec=None):
        """The state marked changed (at sec, if given) and saved."""
        if sec is not None:
            self.sec = sec
        self.s.dirty = 1
        self.save()

    def by_path(self, db, sql, row, sort, *_):
        """songs_by_path's SQL on stock's toolsQueryDbTable (select * rows, db_song_row_callback, unsorted), run by
        SQLite over the library: the rows it picks, in library order."""
        assert C.string_at(db) == b'/mnt/data/database.db' and (row, sort) == (C.cast(self.fw.lib.db_song_row_callback, C.c_void_p).value, 0)
        text = C.string_at(sql).decode('latin-1')
        assert text.startswith(('select * from songtable not indexed where fileurl in (',
                                'select * from songtable not indexed where id in ('))
        rows, table = self.deques[self.library], sqlite3.connect(':memory:')
        table.execute('create table songtable(id, fileurl, time, time_end, time_create)')
        table.execute('create index songtable_time_create on songtable(time_create desc)')  # as every scan leaves it
        for i, r in enumerate(rows):
            record = C.string_at(r, 0x60)
            path = C.string_at(struct.unpack_from('<Q', record, O['REC_PATH'])[0]).decode('latin-1')
            cue = struct.unpack_from('<i', record, O['REC_CUE_START'])[0], struct.unpack_from('<i', record, O['REC_CUE_END'])[0]
            table.execute('insert into songtable values(?, ?, ?, ?, ?)', (i, path, *cue, -i))
        return self.fill(self.deques.new([rows[i] for i, *_ in table.execute(text)]))

    def fill(self, rows):
        """A stock query's rows into the deque staged() left in tools_pdeq_directory."""
        self.deques.assign(self.fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value, rows)
        return len(self.deques[rows])

    def stock_load(self, q, at, kind, *_):
        self.deques.assign(self.handle, q)
        self.mcl.pos, self.mcl.type = C.c_int(at).value, C.c_int(kind).value

    def queue_file(self):
        return self.disk.files[QUEUE_FILE]

    def missing(self, *lost, error=errno.ENOENT):
        """Only these paths fail access, with the given errno. An empty list restores the card."""
        def access(path, *_):
            if C.string_at(path) not in lost:
                return 0
            self.disk.errno()[0] = error
            return -1

        self.fw.mock('fw_access', access)

    def cue_start(self):
        row = self.deques[self.handle][self.mcl.pos]
        return C.c_int.from_address(row + O['REC_CUE_START']).value

    def forget(self):
        """A reboot: nothing but the files stays."""
        self.clear()
        self.deques[self.handle].clear()
        self.mcl.pos = 0
        self.s.dirty = 0
        self.s.added = 0


@pytest.fixture
def saved(fw, mcl):
    return Saved(fw, mcl)


def full_queue(saved, n=9):
    rows = saved.load([saved.song(b'/m/%c/%02d.flac' % (65 + i % 3, i), b'%c' % (65 + i % 3), track=i, cue=(i, i * 2))
                       for i in range(n)], 4)
    saved.mcl.type = LIBRARY
    saved.deques[saved.library][:] = rows
    saved.rng(0xbeef)
    assert saved.set(0, 1) == 1 and saved.set(1, REPEAT_ALL) == 1
    saved.run(2)
    saved.s.pend[:2], saved.s.npend = saved.up_next()[-2:], 2
    return rows


def test_a_snapshot_holds_the_whole_play_state(saved):
    rows = full_queue(saved)
    saved.sec = 61
    saved.checkpoint()
    h = snapshot(saved.queue_file())
    assert (h['magic'], h['version'], h['n'], h['pos'], h['elapsed']) == (MAGIC, 3, 9, saved.mcl.pos, 61)
    assert (h['shuffle'], h['repeat'], h['folder'], h['cursor'], h['type']) == (1, REPEAT_ALL, 0, saved.s.cursor, LIBRARY)
    assert h['order'] == saved.order() and h['cycle'] == saved.cycle()
    assert {i for i, v in enumerate(h['seen']) if v} == saved.seen()
    assert h['history'] == saved.history() and h['pending'] == saved.pending()
    assert h['songs'] == [(b'/m/%c/%02d.flac' % (65 + i % 3, i), i, i * 2) for i in range(9)]
    assert sealed(saved.queue_file()) == saved.queue_file()


def test_a_resume_not_yet_playing_keeps_its_second(saved):
    full_queue(saved)
    saved.checkpoint(33)
    pos = saved.mcl.pos
    assert restore(saved) == pos
    saved.checkpoint(0)
    assert snapshot(saved.queue_file())['elapsed'] == 33
    saved.checkpoint(4)
    saved.checkpoint(0)
    assert snapshot(saved.queue_file())['elapsed'] == 0  # it played: 0 now means 0


def test_a_snapshots_elapsed_second_goes_to_its_own_file(saved):
    full_queue(saved)
    saved.checkpoint(10)
    body = saved.queue_file()
    saved.sec = 11
    saved.save()
    assert saved.queue_file() == body
    check = struct.unpack('<4I', saved.disk.files[CHECKPOINT])
    assert check[1:] == (struct.unpack_from('<I', body, 12)[0], saved.mcl.pos, 11)
    assert check[0] == fnv1a(saved.disk.files[CHECKPOINT][4:])


def test_nothing_changed_writes_nothing(saved):
    full_queue(saved)
    saved.checkpoint()
    saved.disk.files.clear()
    saved.save()
    assert not saved.disk.files


def test_a_failed_write_stays_due(saved):
    full_queue(saved)
    saved.s.dirty = 1
    saved.disk.fail_rename = True
    saved.save()
    assert saved.s.save_failed == 1 and saved.s.dirty == 1
    assert QUEUE_FILE + '.tmp' not in saved.disk.files
    saved.disk.fail_rename = False
    saved.save()
    assert saved.s.save_failed == 0 and saved.s.dirty == 0 and QUEUE_FILE in saved.disk.files


@pytest.mark.parametrize('changed', [b'', b'/m/a', b'/m/much longer.flac', b'x' * 1024])
def test_a_path_changed_while_saving_keeps_the_previous_snapshot_until_a_retry(fw, saved, changed):
    rows = full_queue(saved)
    saved.checkpoint()
    before = dict(saved.disk.files)
    after = saved.song(changed)
    queue = saved.deques[saved.handle]

    def read(q, i, *_):
        if q == saved.handle and i == len(queue) - 1:  # first track sized, not packed yet
            queue[0] = after
        return saved.deques[q][i]

    fw.mock('fw_deque_at', read)
    saved.checkpoint(32)
    assert saved.s.save_failed and saved.s.dirty and saved.disk.files == before
    fw.mock('fw_deque_at', lambda q, i, *_: saved.deques[q][i])
    queue[0] = rows[0]
    saved.save()
    assert not saved.s.save_failed and not saved.s.dirty
    assert snapshot(saved.queue_file())['elapsed'] == 32


def test_a_queue_past_the_limit_drops_its_snapshot(saved):
    full_queue(saved)
    saved.s.dirty, saved.disk.files[QUEUE_FILE] = 1, b'old'
    saved.s.n = 65537
    saved.save()
    assert QUEUE_FILE not in saved.disk.files and saved.s.dirty == 0
    saved.s.n = 9


@pytest.mark.parametrize('next_', [0, 1], ids=['add', 'play next'])
def test_a_queue_growing_past_999_keeps_the_addition_and_play_order(fw, saved, next_):
    seeks = []
    fw.mock('mclSetStartSeekTime', lambda sec, *_: seeks.append(sec))
    rows = full_queue(saved, 999)
    pos = saved.mcl.pos
    extra = saved.song(b"/m/What's new.flac")
    saved.deques[saved.library].append(extra)
    at = pos + 1 if next_ else len(rows)
    saved.load(rows[:at] + [extra] + rows[at:], pos)
    fw.fn('playback_insert', None, C.c_uint, C.c_uint, C.c_int)(at, 1, next_)
    assert QUEUE_FILE in saved.disk.files
    before = (saved.order(), saved.cycle(), saved.history(), saved.pending(), saved.up_next())
    saved.sec = 42
    saved.save()
    assert restore(saved) == pos
    assert saved.deques[saved.handle] == rows[:at] + [extra] + rows[at:]
    assert (saved.order(), saved.cycle(), saved.history(), saved.pending(), saved.up_next()) == before
    assert seeks == [42]
    assert saved.s.added


def test_a_large_queue_is_saved_only_with_room_left_for_the_settings(fw, saved):
    rows = full_queue(saved, 1050)
    saved.free = 2  # the snapshot takes part of one more
    queue_insert(fw, saved, [rows[7]], 0)
    assert QUEUE_FILE not in saved.disk.files and QUEUE_FILE + '.tmp' not in saved.disk.files
    assert saved.s.save_failed and saved.s.dirty
    saved.free = 3
    saved.save()
    assert snapshot(saved.queue_file())['n'] == 1051 and not saved.s.save_failed


@pytest.mark.parametrize('n', [9, 1000])
def test_restart_part_way_back_through_repeat_all_history(fw, saved, n):
    rows = full_queue(saved, n)
    saved.s.npend = 0
    queue_insert(fw, saved, [rows[7]], 0)
    start = saved.mcl.pos
    path = saved.run(3)
    after = saved.up_next()
    for _ in path:
        assert saved.prev() == 0
    saved.sec = 22
    saved.save()
    assert restore(saved) == start and saved.s.resume_elapsed == 22
    assert saved.s.ahead == len(path) and saved.up_next() == (path + after)[:64]
    assert saved.run(3) == path and saved.up_next() == after


@pytest.mark.parametrize('gone', [0, 1, 2, 3])
def test_a_missing_song_on_the_return_trip_is_skipped_at_restart(saved, gone):
    rows = full_queue(saved)
    saved.s.npend = 0
    heard = [saved.mcl.pos] + saved.run(3)
    for _ in range(3):
        assert saved.prev() == 0
    saved.checkpoint(27)
    route = [rows[i] for i in heard]
    lost = paths([route.pop(gone)])[0]
    saved.missing(lost)
    assert restore(saved) >= 0 and saved.s.resume_elapsed == (27 if gone else 0)
    returned = [saved.mcl.pos] + saved.run(2)
    assert [saved.deques[saved.handle][i] for i in returned] == route


def test_an_edited_library_queue_saves_its_progress_without_rewriting_the_paths(fw, saved):
    rows = full_queue(saved, 1050)
    saved.s.npend = 0
    queue_insert(fw, saved, [rows[7]], 0)
    body, start = saved.queue_file(), saved.mcl.pos
    old = snapshot(body)
    assert old['version'] == 5 and old['n'] == 1051
    saved.run(3)
    saved.sec = 93
    saved.save()
    pos, before = saved.mcl.pos, (saved.seen(), saved.history(), saved.up_next())
    assert pos != start and not saved.s.dirty and saved.queue_file() is body
    check = saved.disk.files[CHECKPOINT]
    assert len(check) == 24 + 4 * len(saved.history()) + (1051 + 7) // 8
    assert restore(saved) == pos and saved.s.resume_elapsed == 93
    assert (saved.seen(), saved.history(), saved.up_next()) == before
    saved.sec = 96
    saved.save()
    assert saved.queue_file() is body and restore(saved) == pos and saved.s.resume_elapsed == 96
    for torn in (check[:-1], check + b'0', check[:4] + bytes(len(check) - 4)):
        saved.disk.files[CHECKPOINT] = torn
        assert restore(saved) == start and saved.history() == old['history']


def large_edited_queue(fw, saved, n=1050):
    """n songs in Shuffle Songs' order and one more added, as the edit's own save left them (version 5)."""
    rows = full_queue(saved, n)
    saved.s.npend = 0
    queue_insert(fw, saved, [rows[7]], 0)
    return rows


def traversal(saved):
    return saved.order(), saved.cycle(), saved.seen(), saved.history(), saved.pending(), saved.up_next()


@pytest.mark.parametrize('n', [1050, 999], ids=['still past 999', 'back to 999'])
def test_a_large_edited_queue_that_lost_a_song_goes_on_from_its_new_place_at_the_next_restart(fw, saved, n):
    """The checkpoint of a skip belongs to the queue it was made in: the one restored without the song, not the longer one
    on the flash, whose own place would come back instead."""
    rows = large_edited_queue(fw, saved, n)
    lost = paths([rows[next(i for i in saved.up_next() if i not in (7, n))]])[0]
    saved.missing(lost)
    assert restore(saved) >= 0 and saved.s.n == n
    saved.run(2)
    saved.sec = 40
    saved.save()
    pos, before = saved.mcl.pos, traversal(saved)
    assert restore(saved) == pos and saved.s.resume_elapsed == 40
    assert traversal(saved) == before


@pytest.mark.parametrize('forward', [1, 0], ids=['next album', 'previous album'])
def test_an_album_skip_in_a_large_edited_queue_drops_play_next_for_the_next_restart_too(fw, saved, forward):
    rows = large_edited_queue(fw, saved)
    assert saved.set(0, 3) == 1  # Shuffle Albums
    if not forward:
        assert saved.group_skip(1) == 1
    queue_insert(fw, saved, [rows[8]], 1)
    assert snapshot(saved.queue_file())['pending'] == saved.pending() == [saved.mcl.pos + 1]
    assert saved.group_skip(forward) == 1
    pos, before = saved.mcl.pos, traversal(saved)
    assert not saved.pending()
    assert restore(saved) == pos and traversal(saved) == before


@pytest.mark.parametrize('end', ['ringnav_standby', 'ringnav_clean_end'])
def test_a_large_edited_queues_refused_checkpoint_is_written_at_the_next_clean_end(fw, saved, end):
    large_edited_queue(fw, saved)
    body = saved.queue_file()
    saved.disk.fail_rename = True
    saved.run(2)
    saved.sec = 40
    saved.save()
    assert saved.s.save_failed
    saved.disk.fail_rename = False
    saved.sec = 0  # stock stops the player, and its time with it
    fw.mock('mclGetPlayStatus', lambda *_: 1)
    fw.fn(end, None)()
    pos, before = saved.mcl.pos, traversal(saved)
    assert not saved.s.save_failed and saved.queue_file() is body  # the place alone, not the paths again
    assert restore(saved) == pos and saved.s.resume_elapsed == 40
    assert traversal(saved) == before


def test_a_large_plain_queue_rechecks_ids_and_keeps_occurrences_across_batches(fw, saved):
    a, b, c = plain_queue(saved)
    C.c_int.from_address(b + O['REC_ID']).value = 1
    C.c_int.from_address(c + O['REC_ID']).value = 2
    rows = saved.load([b, c] * 1000, 1998)
    queue_insert(fw, saved, [a], 0)
    saved.save()
    body = saved.queue_file()
    assert snapshot(body)['version'] == 6
    saved.mcl.pos, saved.sec = 2000, 71
    saved.save()
    assert saved.queue_file() is body
    # The library changed ids and lost a song in every batch. Only path and CUE identify it.
    saved.deques[saved.library][:] = [c, a]
    assert restore(saved) == 1000 and saved.s.resume_elapsed == 71
    assert saved.deques[saved.handle] == [c] * 1000 + [a] and not saved.s.active
    saved.save()
    assert restore(saved) == 1000 and saved.deques[saved.handle] == [c] * 1000 + [a]


def test_home_transfers_a_large_restored_queue_one_owned_row_at_a_time(fw, player, mcl):
    rows = Rows(fw)
    queue = rows.rows()
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = queue
    mcl.pool = rows.new()
    wanted = player.albums(500, 501)
    temporary = rows.rows(wanted)
    fw.var('playback__transfer', C.c_void_p).value = temporary
    player.s.restoring = 2

    def load(q, at, kind, *_):
        rows.assign(queue, q)
        mcl.pos, mcl.type = at, kind

    fw.mock('stock_load_trampoline', load)
    player.ringnav_load(temporary, 501, LIBRARY)
    assert (mcl.pos, mcl.type) == (501, LIBRARY)
    assert rows.peak == 1002 and rows.live() == 1001
    assert not rows[temporary] and paths(rows[queue]) == paths(wanted)
    assert rows[mcl.pool] == list(range(1001))
    rows.free(queue)
    assert not rows.live()


def queue_reads(saved):
    reads = []

    def read(out, size, count, f, *_):
        if saved.disk.open[f][0] == QUEUE_FILE:
            reads.append(size * count)
        return saved.disk.fread(out, size, count, f)

    saved.fw.mock('fw_fread', read)
    return reads


def test_a_snapshot_larger_than_the_path_buffer_is_read_and_written_in_pieces(fw, saved):
    song = saved.song(b'/m/' + b'x' * 1020)
    saved.load([song] * 999, 1)
    saved.mcl.type = LIBRARY
    saved.deques[saved.library][:] = [song]
    queue_insert(fw, saved, [song], 0)
    saved.save()
    body = saved.queue_file()
    assert len(body) > 999 * 1036
    reads = queue_reads(saved)
    assert restore(saved) == 1 and saved.deques[saved.handle] == [song] * 1000
    assert len(reads) <= 7  # two header reads, two passes of two chunks each, one EOF check
    saved.disk.fail_rename = True
    queue_insert(fw, saved, [song], 0)
    saved.save()
    assert saved.queue_file() is body and saved.s.dirty and saved.s.save_failed
    assert QUEUE_FILE + '.tmp' not in saved.disk.files
    saved.disk.files[QUEUE_FILE] = body[:-1] + b'!'
    assert restore(saved) == -7 and not saved.disk.open


def test_a_short_read_after_rewinding_discards_the_first_batch(fw, saved):
    song = saved.song(b'/m/' + b'x' * 1020)
    saved.load([song] * 1000, 1)
    saved.mcl.type, saved.s.added = LIBRARY, 1
    saved.deques[saved.library][:] = [song]
    saved.checkpoint()
    data = saved.queue_file()

    def rewind(f, offset, whence, *_):
        saved.disk.files[QUEUE_FILE] = data[:-1]
        return saved.disk.fseek(f, offset, whence)

    fw.mock('fw_fseek', rewind)
    assert restore(saved) == -7
    assert fw.calls('stock_dbquery_trampoline') and not saved.deques[saved.out] and not saved.disk.open


def test_an_io_error_on_the_queue_eof_check_stops_before_lookup(fw, saved):
    full_queue(saved)
    saved.checkpoint()
    fw.mock('fw_ferror', lambda *_: 1)
    assert restore(saved) == -7
    assert not fw.calls('stock_dbquery_trampoline') and not saved.disk.open


def test_a_streamed_snapshot_checks_the_paths_again_before_replacing_the_file(fw, saved):
    song = saved.song(b'/m/' + b'x' * 1020)
    other = saved.song(b'/m/' + b'y' * 1020)
    saved.load([song] * 1000, 1)
    saved.mcl.type, saved.s.added = LIBRARY, 1
    saved.checkpoint()
    before = dict(saved.disk.files)

    def read(q, i, *_):
        if q == saved.handle and i == 0 and saved.disk.open:
            return other  # same length, different checksum
        return saved.deques[q][i]

    fw.mock('fw_deque_at', read)
    saved.checkpoint(50)
    assert saved.s.save_failed and saved.s.dirty and saved.disk.files == before


def plain_snapshot(paths):
    """A sealed version 4 snapshot of a library queue of these paths, its first playing."""
    n = len(paths)
    songs = b''.join(struct.pack('<3I', len(p) + 1, 0, 0) + p + b'\0' for p in paths)
    body = struct.pack(f'<{3 * n}I', *range(n), *range(n), *[0] * n) + songs
    return sealed(struct.pack(HEADER, MAGIC, 4, 56 + len(body), 0, n, 0, 0, 0, 2, 0, 0, 0, 0, LIBRARY) + body)


@pytest.mark.parametrize('n', [999, 1000])
def test_a_snapshot_restores_only_at_a_size_the_save_keeps(saved, n):
    """So a damaged header asks for no more memory than a real snapshot takes."""
    paths = [b'/m/%04d.flac' % i for i in range(n)]
    rows = saved.load([saved.song(p) for p in paths])
    saved.mcl.type = LIBRARY
    saved.deques[saved.library][:] = rows
    assert saved.set(0, 1) == 1
    saved.checkpoint()
    kept = QUEUE_FILE in saved.disk.files
    saved.disk.files[QUEUE_FILE] = plain_snapshot(paths)
    assert restore(saved) == (0 if kept else -7)


class TestSnapshotMemory(faults.NoRoom):
    @pytest.mark.parametrize('n', [999, 1000])
    def test_the_small_buffer_saves_the_same_bytes_and_restores_every_row(self, fw, saved, n):
        long = plain_song(saved, b'/m/' + b'x' * 1020, 0)
        short = plain_song(saved, b'/m/b', 1)
        rows = saved.load([long] * 63 + [short if i % 2 else long for i in range(63, n)], n - 2)
        saved.mcl.type, saved.s.added = LIBRARY, 1
        saved.checkpoint()
        data = saved.queue_file()
        saved.disk.files.clear()
        held = faults.held(fw)
        faults.arm(fw, calloc_from=84 * 1024)  # tables and a 64 KiB buffer fit
        saved.checkpoint()
        assert saved.queue_file() == data and not saved.s.save_failed
        assert faults.failed(fw) == 1 and faults.held(fw) == held
        saved.deques[saved.library][:] = [short, long]
        reads = queue_reads(saved)
        assert restore(saved) == n - 2 and saved.deques[saved.handle] == rows
        assert len(reads) <= 3 + 9 + 16  # header and EOF, nine checksum chunks, at most one refill per batch
        assert faults.failed(fw) == 2 and not saved.disk.open


class TestResumeLookup(faults.NoRoom):
    def test_matching_ids_need_no_table_for_missing_paths(self, fw, saved):
        path = b'/mnt/mmc/mix.flac'
        rows = saved.deques.new([saved.song(path)])
        record = C.create_string_buffer(identity(path))
        path_at = C.addressof(record) + 12
        paths = (C.c_void_p * 2)(path_at, path_at)
        indices = (C.c_uint * 2)(1, 1)
        lookup = fw.fn('playback__resume_lookup', C.c_int, C.c_void_p, C.c_void_p, C.c_uint, C.c_void_p, C.c_int)
        held = faults.held(fw)
        fw.mock('fw_access', lambda *_: faults.arm(fw, calloc_from=1))
        assert lookup(rows, paths, 2, indices, 1) == 1 and list(indices) == [0, 0]
        assert not faults.failed(fw) and faults.held(fw) == held
        assert not fw.calls('stock_dbquery_trampoline') and not fw.calls('toolsLoadDirectory')

    @pytest.mark.parametrize('fail', ['lookup', 'missing', 'query', 'folders'])
    def test_a_failed_resume_lookup_releases_its_tables_and_can_retry(self, fw, saved, fail):
        path = b'/mnt/mmc/mix.flac'
        song = saved.song(path)
        saved.deques[saved.library][:] = [song]
        rows = saved.deques.new()
        record = C.create_string_buffer(identity(path))
        paths = (C.c_void_p * 1)(C.addressof(record) + 12)
        index = C.c_uint()
        lookup = fw.fn('playback__resume_lookup', C.c_int, C.c_void_p, C.c_void_p, C.c_uint, C.c_void_p, C.c_int)
        held = faults.held(fw)
        if fail == 'lookup':
            faults.arm(fw, calloc_from=1)
        else:
            # The card check follows the first allocation. A query is larger than the one missing path's pointer.
            fw.mock('fw_access', lambda *_: faults.arm(fw, calloc_from=32 if fail == 'query' else 1))
        assert lookup(rows, paths, 1, C.byref(index), fail != 'folders') == 0
        assert faults.failed(fw) == 1 and faults.held(fw) == held
        assert not saved.deques[rows] and not fw.calls('toolsLoadDirectory')
        faults.arm(fw)
        saved.missing()
        assert lookup(rows, paths, 1, C.byref(index), 1) == 1
        assert saved.deques[rows] == [song] and index.value == 0 and faults.held(fw) == held


def test_a_snapshot_whose_paths_hold_quotes_restores_whole(saved):
    """Paths hold apostrophes ("Guns N' Roses", "Don't"): the restore finds the songs by songs_by_path's SQL, which the
    host's SQLite reads here. A snapshot of 30 songs whose paths hold 60 apostrophes restores all 30, in its order."""
    paths = [b"/m/Guns N' Roses/%02d Don't Cry.flac" % i for i in range(30)]
    rows = saved.load([saved.song(p) for p in paths])
    saved.mcl.type = LIBRARY
    saved.deques[saved.library][:] = rows
    saved.disk.files[QUEUE_FILE] = plain_snapshot(paths)
    assert restore(saved) == 0 and saved.deques[saved.out] == rows


def test_a_position_past_the_queue_keeps_the_last_snapshot(saved):
    full_queue(saved)
    saved.s.dirty, saved.disk.files[QUEUE_FILE] = 1, b'old'
    saved.mcl.pos = 9
    saved.save()
    assert saved.disk.files[QUEUE_FILE] == b'old'


@pytest.mark.parametrize('path, kept', [(b'/m/' + b'x' * 1020, True), (b'/m/' + b'x' * 1021, False), (b'', False)])
def test_a_snapshot_path_is_at_most_1023(saved, path, kept):
    rows = full_queue(saved)
    rows[3] = saved.song(path)
    saved.deques[saved.handle][:] = rows
    saved.s.dirty = 1
    saved.disk.files.clear()
    saved.save()
    assert (QUEUE_FILE in saved.disk.files) == kept


PLAIN = high_halves(5)
PLAIN_MAPPED = set()


def plain_song(saved, path, k):
    """queue_hash walks REC_NAME and REC_PATH, a word apart and each read 8 bytes wide here: a path at an
    address whose low half is zero leaves both reads good. Its page, at one of this file's high halves
    (conftest.high_halves), is mapped once and kept for the session."""
    at = PLAIN[k] << 32
    if at not in PLAIN_MAPPED:
        assert libc.mmap(at, 0x1000, 3, 0x100022, -1, 0) == at  # MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE
        PLAIN_MAPPED.add(at)
    C.memmove(at, path + b'\0', len(path) + 1)
    record = saved.song(b'')
    struct.pack_into('<Q', (C.c_char * 0x60).from_address(record), O['REC_PATH'], at)
    return record


def plain_queue(saved):
    rows = saved.load([plain_song(saved, b'/m/%d.flac' % i, i) for i in range(3)], 1)
    saved.mcl.type = FOLDER
    saved.deques[saved.library][:] = rows
    saved.s.dirty = 1
    return rows


def test_a_plain_queue_saves_as_version_4(saved):
    plain_queue(saved)
    saved.save()
    h = snapshot(saved.queue_file())
    assert (h['version'], h['n'], h['pos'], h['cursor'], h['type']) == (4, 3, 1, 1, FOLDER)
    assert (h['shuffle'], h['repeat'], h['folder'], h['hn'], h['npend']) == (0, 2, 0, 0, 0)
    assert h['order'] == h['cycle'] == [0, 1, 2] and h['seen'] == [0, 0, 0]


def test_stocks_own_edit_of_a_plain_queue_is_seen(saved):
    rows = plain_queue(saved)
    saved.save()
    body = saved.queue_file()
    saved.deques[saved.handle][:] = rows[:2]
    saved.save()
    assert saved.queue_file() != body and snapshot(saved.queue_file())['n'] == 2


def test_a_plain_queue_restores_without_advanced_play(saved):
    rows = plain_queue(saved)
    saved.save()
    assert restore(saved) == 1
    assert saved.s.active == 0 and saved.deques[saved.handle] == rows and saved.deques[saved.out] == rows


def test_the_last_battery_warning_checkpoints_before_stock_and_restores_the_queue(fw, saved):
    plain_queue(saved)
    saved.sec = 11
    saved.save()
    saved.mcl.pos, saved.sec = 2, 48  # no playback poll before the warning
    seen = []
    def warning(page, ctx, *_):
        seen.append((C.string_at(page), ctx, struct.unpack('<4I', saved.disk.files[CHECKPOINT])[2:]))
        return 7
    fw.mock('navigator_to_with_context', warning)
    warn = fw.fn('ringnav_low_battery', C.c_int, C.c_char_p, C.c_void_p)
    assert warn(b'dialog/msginfo_dialog', 123) == 7
    assert seen == [(b'dialog/msginfo_dialog', 123, (2, 48))]
    assert restore(saved) == 2 and fw.calls('mclSetStartSeekTime')[-1][1][0] == 48


def test_a_plain_queues_track_change_writes_only_the_checkpoint(saved):
    """The snapshot holds the queue and is written when that changes; a new track is the checkpoint's 16 bytes,
    which the restore takes for the track, while it names one of the queue's, and the second."""
    plain_queue(saved)
    saved.sec = 10
    saved.save()
    body = saved.queue_file()
    saved.mcl.pos, saved.sec = 2, 40
    saved.save()
    check = saved.disk.files[CHECKPOINT]
    assert saved.queue_file() == body and struct.unpack('<4I', check)[2:] == (2, 40)
    assert restore(saved) == 2 and saved.fw.calls('mclSetStartSeekTime')[-1][1][0] == 40
    past = struct.pack('<3I', struct.unpack('<4I', check)[1], 3, 40)  # a track past the queue: the snapshot's own
    saved.disk.files.update({QUEUE_FILE: body, CHECKPOINT: struct.pack('<I', fnv1a(past)) + past})
    assert restore(saved) == 1 and saved.fw.calls('mclSetStartSeekTime')[-1][1][0] == 10


@pytest.mark.parametrize('end', ['ringnav_standby', 'ringnav_clean_end'])
@pytest.mark.parametrize('pos', [1, 2])
def test_a_failed_checkpoint_keeps_its_place_even_after_stock_stops_the_player(fw, saved, end, pos):
    plain_queue(saved)
    saved.checkpoint(10)
    body = saved.queue_file()
    saved.mcl.pos, saved.sec = pos, 40
    saved.disk.fail_rename = True
    saved.save()
    assert saved.s.save_failed and not saved.s.dirty
    assert struct.unpack('<4I', saved.disk.files[CHECKPOINT])[2:] == (1, 10)
    saved.disk.fail_rename = False
    saved.sec = 0
    fw.mock('mclGetPlayStatus', lambda *_: 1)
    fw.fn(end, None)()
    assert not saved.s.save_failed and saved.queue_file() == body
    assert struct.unpack('<4I', saved.disk.files[CHECKPOINT])[2:] == (pos, 40)


def test_advanced_plays_track_change_writes_the_snapshot(saved):
    """Its order's cursor, played marks and history move with the track: the checkpoint's track alone is not enough."""
    full_queue(saved)
    saved.checkpoint(10)
    body, pos = saved.queue_file(), saved.mcl.pos
    assert saved.next(0) >= 0 and saved.mcl.pos != pos
    saved.save()
    now = saved.mcl.pos
    assert saved.queue_file() != body and snapshot(saved.queue_file())['pos'] == now
    check = bytearray(saved.disk.files[CHECKPOINT])
    check[8:12] = struct.pack('<I', pos)  # the checkpoint of another track
    check[0:4] = struct.pack('<I', fnv1a(bytes(check[4:])))
    saved.disk.files[CHECKPOINT] = bytes(check)
    assert restore(saved) == now


@pytest.mark.parametrize('change', ['shuffle', 'repeat', 'group by', 'add to queue', 'its save failed'])
def test_a_change_while_a_song_plays_is_in_the_snapshot_by_the_next_clean_end(fw, saved, change):
    """Queue and traversal changes commit the queue snapshot at the latest at a clean end, which writes a save still
    held (docs/internals.md, Audio writes and the queue checkpoint; playback_flush): after the flush the file's options,
    size, position and order equal the live ones (docs/manual/guide.html: options come back after a restart), after a
    failed write too."""
    full_queue(saved)
    saved.checkpoint(20)  # written; the song plays on at 20 s
    saved.disk.fail_rename = change == 'its save failed'
    if change in ('shuffle', 'its save failed'):
        assert saved.set(0, 3) == 1
    elif change == 'repeat':
        assert saved.set(1, REPEAT_SONG) == 1
    elif change == 'group by':
        assert saved.set(2, 1) == 1
    else:
        queue_insert(fw, saved, [saved.song(b'/m/N/01.flac', b'N', track=1)], 0)
    saved.disk.fail_rename = False
    fw.fn('playback_flush', None)()  # a clean end (ringnav_clean_end) or Standby
    h = snapshot(saved.queue_file())
    assert (h['shuffle'], h['repeat'], h['folder'], h['n'], h['pos'], h['order']) == (
        saved.s.shuffle, saved.s.repeat, saved.s.folder, saved.s.n, saved.mcl.pos, saved.order())


def test_a_snapshot_dropped_while_memory_playback_was_off_is_written_again(saved):
    """Memory Playback off, the queue picked again (a load drops the snapshot), on: the snapshot is written whole,
    not its checkpoint alone."""
    plain_queue(saved)
    saved.save()
    saved.fw.var('g_memory_play', C.c_ubyte).value = 0
    saved.clear()  # as ringnav_load's release()
    saved.save()
    assert QUEUE_FILE not in saved.disk.files
    saved.fw.var('g_memory_play', C.c_ubyte).value = 2
    saved.mcl.pos = 2
    saved.save()
    assert snapshot(saved.queue_file())['pos'] == 2


def test_a_dropped_snapshot_takes_its_checkpoint_with_it(saved):
    """The same queue picked again at the same row saves the same bytes, which a checkpoint of its last play, at a
    later track, would fit."""
    plain_queue(saved)
    saved.save()
    saved.mcl.pos, saved.sec = 2, 40
    saved.save()
    assert CHECKPOINT in saved.disk.files
    saved.clear()  # as ringnav_load's release()
    assert CHECKPOINT not in saved.disk.files and QUEUE_FILE not in saved.disk.files


def test_a_plain_track_change_is_one_checkpoint_then_every_30_s(fw, mcl):
    polled = Polled(fw, mcl)
    polled.clear()
    plain_queue(polled)
    polled.after(1, sec=0)
    body = polled.queue_file()
    writes = []
    rename = polled.disk.rename
    fw.mock('fw_rename', lambda old, new, *_: writes.append(C.string_at(new)) or rename(old, new))
    polled.mcl.pos = 2
    wrote = [polled.after(1000, sec=s) for s in range(1, 13)]  # the new track's first 12 s
    assert polled.queue_file() == body and writes == [CHECKPOINT.encode()], (wrote, writes)
    assert struct.unpack('<4I', polled.disk.files[CHECKPOINT])[2] == 2
    del writes[:]
    wrote = [polled.after(6000) for _ in range(5)]
    assert writes == [CHECKPOINT.encode()], (wrote, writes)


def test_advanced_plays_checkpoint_of_another_track_gives_no_second(saved):
    full_queue(saved)
    saved.checkpoint(10)
    pos = saved.mcl.pos
    other = struct.pack('<3I', struct.unpack_from('<I', saved.queue_file(), 12)[0], (pos + 1) % 9, 77)
    saved.disk.files[CHECKPOINT] = struct.pack('<I', fnv1a(other)) + other
    assert restore(saved) == pos and saved.fw.calls('mclSetStartSeekTime')[-1][1][0] == 10


def test_a_plain_queue_is_kept_only_for_memory_playback(saved):
    plain_queue(saved)
    saved.fw.var('g_memory_play', C.c_ubyte).value = 0
    saved.save()
    assert QUEUE_FILE not in saved.disk.files and saved.s.dirty == 0


def test_a_card_app_stream_is_not_kept(saved):
    plain_queue(saved)
    saved.mcl.type = 2
    saved.save()
    assert QUEUE_FILE not in saved.disk.files


def test_airplay_is_not_kept(saved):
    plain_queue(saved)
    saved.fw.mock('airplayGetFlag', lambda *_: 2)
    saved.save()
    assert QUEUE_FILE not in saved.disk.files


def test_boots_empty_queue_keeps_the_last_snapshot(saved):
    plain_queue(saved)
    saved.deques[saved.handle].clear()
    saved.disk.files[QUEUE_FILE] = b'old'
    saved.save()
    assert saved.disk.files[QUEUE_FILE] == b'old' and saved.s.dirty == 1


def restore(saved):
    data = dict(saved.disk.files)
    saved.forget()
    saved.disk.files.clear()
    saved.disk.files.update(data)
    at = saved.memory(saved.out)
    if at >= 0 and saved.s.added:  # Home starts the queue once, taking the rows as it goes
        n = len(saved.deques[saved.out])
        saved.fw.mock('stock_load_trampoline', saved.stock_load)
        saved.mcl.pool = saved.deques.new()
        saved.ringnav_load(saved.out, at, saved.fw.var('fw_ctx_g_memory_info', C.c_int).value)
        assert not saved.deques[saved.out] and saved.deques[saved.mcl.pool] == list(range(n))
    return at


def test_a_snapshot_restores_what_it_saved(saved):
    rows = full_queue(saved)
    saved.checkpoint(33)
    before = (saved.order(), saved.cycle(), saved.seen(), saved.history(), saved.pending(), saved.s.cursor)
    pos, shuffle, repeat = saved.mcl.pos, saved.s.shuffle, saved.s.repeat
    saved.rng(7)
    assert restore(saved) == pos
    assert saved.fw.calls('mclLoadPlayList')[-1][1][0] == saved.out
    assert saved.fw.var('playback__rng', C.c_uint).value == 7  # both orders were in the snapshot
    assert saved.deques[saved.handle] == rows and saved.deques[saved.out] == rows
    assert (saved.s.active, saved.s.shuffle, saved.s.repeat) == (1, shuffle, repeat)
    assert (saved.order(), saved.cycle(), saved.seen(), saved.history(), saved.pending(), saved.s.cursor) == before
    assert saved.fw.calls('mclSetStartSeekTime')[-1][1][0] == 33


PLAYLIST = 0xff13


@pytest.mark.parametrize('kind', [LIBRARY, PLAYLIST])
def test_a_large_queue_that_fits_in_memory_is_sized_then_packed_once(fw, saved, kind):
    first = saved.song(b'/m/a', disc=-1)
    other = saved.song(b'/m/b', disc=7, cue=(12, 45))
    C.c_int.from_address(other + O['REC_ID']).value = 31
    rows = saved.load([first, other] * 500, 1)
    saved.mcl.type, saved.s.added = kind, 1
    reads = []

    def read(q, i, *_):
        if q == saved.handle:
            reads.append(i)
        return saved.deques[q][i]

    fw.mock('fw_deque_at', read)
    saved.checkpoint()
    data = saved.queue_file()
    h = snapshot(data)
    assert h['version'] == 6 and h['ids'] == [0, 31] * 500
    assert h['type'] == (kind | 8 << 16 if kind == PLAYLIST else kind)
    assert h['seen'] == ([2, 0] if kind == PLAYLIST else [0, 0]) * 500
    assert h['songs'] == [(b'/m/a', 0, 0), (b'/m/b', 12, 45)] * 500
    assert packed(h) == data
    assert reads == list(range(len(rows))) * 2


def disc(record):
    return C.c_int.from_address(record + O['REC_DISC'])


def playlist_queue(saved, number, advanced=True):
    """A playlist's own queue, its rows naming it as getMusicByPlayList's do, the library's their tags' discs."""
    rows = full_queue(saved) if advanced else plain_queue(saved)
    saved.mcl.type = PLAYLIST
    saved.deques[saved.library][:] = [
        saved.song(b'/m/%c/%02d.flac' % (65 + i % 3, i), b'%c' % (65 + i % 3), track=i, cue=(i, i * 2)) if advanced else
        plain_song(saved, b'/m/%d.flac' % i, i) for i in range(len(rows))]
    for i, (row, song) in enumerate(zip(rows, saved.deques[saved.library])):
        disc(row).value, disc(song).value = number, i % 3
    return rows


@pytest.mark.parametrize('advanced', [True, False])
@pytest.mark.parametrize('number', [0, 1, 7, 100])
def test_a_playlist_s_restored_rows_name_that_playlist(saved, number, advanced):
    """Now Playing's Delete puts the row's REC_DISC in its SQL as the playlist's number (toolsDeleteDbTable), and the
    library's rows, which the restore reads, have the tag's disc there: here the song is in playlists 0 to 2 as well."""
    count = len(playlist_queue(saved, number, advanced))
    saved.checkpoint()
    assert snapshot(saved.queue_file())['type'] == PLAYLIST | number + 1 << 16
    for _ in range(2):  # and again after another restart
        pos = restore(saved)
        rows = saved.deques[saved.handle]
        assert pos >= 0 and [disc(r).value for r in rows] == [number] * count and saved.s.active == advanced
        assert saved.mcl.type == PLAYLIST == saved.fw.var('fw_ctx_g_memory_info', C.c_int).value
        saved.checkpoint()
    table = sqlite3.connect(':memory:')
    table.execute('create table playmusic(fileurl, time, time_end, cd_num)')
    song = (paths([rows[pos]])[0].decode(), C.c_int.from_address(rows[pos] + O['REC_CUE_START']).value,
            C.c_int.from_address(rows[pos] + O['REC_CUE_END']).value)
    lists = {0, 1, 2, number}
    table.executemany('insert into playmusic values (?, ?, ?, ?)', [(*song, n) for n in lists])
    table.execute('delete from playmusic where fileurl=? and time=? and time_end=? and cd_num=?', (*song, disc(rows[pos]).value))
    assert {n for n, in table.execute('select cd_num from playmusic')} == lists - {number}


def test_a_playlist_snapshot_without_its_number_names_none(saved):
    """One an earlier build wrote: Delete then takes the song out of the queue and no playlist."""
    playlist_queue(saved, 7)
    saved.checkpoint()
    data = bytearray(saved.queue_file())
    struct.pack_into('<I', data, 13 * 4, PLAYLIST)
    saved.disk.files[QUEUE_FILE] = sealed(data)
    assert restore(saved) >= 0 and {disc(r).value for r in saved.deques[saved.handle]} == {-1}
    saved.checkpoint()
    assert snapshot(saved.queue_file())['type'] == PLAYLIST


@pytest.mark.parametrize('kind', [LIBRARY, 0xff10, FOLDER])
def test_only_a_playlist_s_snapshot_has_a_number(saved, kind):
    """Any other class keeps its rows' discs and the type word it always had; one with a number is refused."""
    playlist_queue(saved, 7)
    saved.mcl.type = kind
    saved.checkpoint()
    data = bytearray(saved.queue_file())
    assert struct.unpack_from('<I', data, 13 * 4) == (kind,)
    assert restore(saved) >= 0 and [disc(r).value for r in saved.deques[saved.handle]] == [0, 1, 2] * 3
    struct.pack_into('<I', data, 13 * 4, kind | 8 << 16)
    saved.disk.files[QUEUE_FILE] = sealed(data)
    assert restore(saved) == -7


@pytest.mark.parametrize('next_', [0, 1])
@pytest.mark.parametrize('kind, want', [(PLAYLIST, -1), (LIBRARY, 1), (FOLDER, 1)])
def test_a_song_added_to_a_playlist_s_queue_names_no_playlist(saved, kind, want, next_):
    """Play Next and Add to Queue put a library row in, whose disc 1 is the second playlist's number. The playlist's own
    rows still give the snapshot its number, wherever the added one lands."""
    playlist_queue(saved, 7)
    saved.mcl.type, saved.mcl.pos = kind, 0
    add = [saved.song(b'/m/N/1.flac', disc=1), saved.song(b'/m/N/2.flac', disc=1)]
    queue_insert(saved.fw, saved, add, next_)
    queue = saved.deques[saved.handle]
    assert len(queue) == 11 and sorted(disc(r).value for r in queue) == sorted([7] * 9 + [want] * 2)
    if kind == PLAYLIST:
        added = [r for r in queue if disc(r).value == -1]
        assert sorted(paths(added)) == [b'/m/N/1.flac', b'/m/N/2.flac']
        saved.deques[saved.handle][:] = [*added, *(r for r in queue if r not in added)]
        saved.checkpoint()
        assert snapshot(saved.queue_file())['type'] == PLAYLIST | 8 << 16


@pytest.mark.parametrize('advanced', [True, False])
def test_a_song_added_to_a_playlist_s_queue_names_none_after_a_restart_either(saved, advanced):
    """docs/internals.md: Delete takes it out of the queue alone. Its mark shares a word with the played one."""
    playlist_queue(saved, 7, advanced)
    add, library = ([plain_song(saved, b'/m/N/%d.flac' % i, 2 + i) for i in (1, 2)] for _ in range(2))
    for row in add + library:
        disc(row).value = 1
    saved.deques[saved.library].extend(library)
    queue_insert(saved.fw, saved, add, 1)
    rows = saved.deques[saved.handle]
    before = [(p, disc(r).value) for p, r in zip(paths(rows), rows)]
    played = saved.s.seen[:saved.s.n] if advanced else []
    assert sorted(p for p, d in before if d == -1) == [b'/m/N/1.flac', b'/m/N/2.flac']
    for _ in range(2):  # the second from the rows the first gave
        saved.checkpoint()
        assert restore(saved) >= 0
        rows = saved.deques[saved.handle]
        assert [(p, disc(r).value) for p, r in zip(paths(rows), rows)] == before
        assert (saved.s.seen[:saved.s.n] if advanced else []) == played


@pytest.mark.parametrize('list_, seen', [(0, 2), (8, 4)])
def test_a_row_mark_the_snapshot_can_t_hold_is_refused(saved, list_, seen):
    playlist_queue(saved, 7)
    saved.checkpoint()
    data = bytearray(saved.queue_file())
    struct.pack_into('<I', data, 13 * 4, PLAYLIST | list_ << 16)
    struct.pack_into('<I', data, 56 + 18 * 4, seen)
    saved.disk.files[QUEUE_FILE] = sealed(data)
    assert restore(saved) == -7


@pytest.mark.parametrize('populated', [False, True])
def test_an_incomplete_restore_leaves_the_callers_list_for_stock(saved, populated):
    rows = full_queue(saved)
    saved.checkpoint()
    before = rows[:2] if populated else []
    saved.deques[saved.out][:] = before
    saved.fw.mock('fw__deque_push_back', lambda q, v, *_: saved.deques[q].append(v) if v != rows[1] else None)
    assert restore(saved) == -7
    assert saved.deques[saved.out] == before and not saved.deques[saved.handle]


def test_restored_play_carries_on_as_it_would_have(saved):
    full_queue(saved)
    saved.checkpoint()
    expected = saved.up_next()
    pos = saved.mcl.pos
    assert restore(saved) == pos
    assert saved.up_next() == expected


@pytest.mark.parametrize('at', [0, 4])  # the restored song the queue's first row, and another
def test_a_boot_restore_and_its_start_keep_the_play_state(fw, saved, press, at):
    """A boot (docs/internals.md, Boot resume): memeory_startplayer (ringnav_memory) rebuilds the saved queue and names
    its track and class, then player_start's load puts it up, both loads through ringnav_load. With the player's
    state zeroed, as at boot, the order, cycle, seen marks, history, Play Next, cursor and the three options come back
    as saved; both snapshot files stay; neither load is a press (ringnav_load stamps one outside a restore);
    playback_resumed names the restored song; and a mode choice then ends advanced play."""
    rows = saved.load(saved.albums(3, 3, 3), at)
    saved.mcl.type = LIBRARY
    saved.deques[saved.library][:] = rows
    saved.rng(0xbeef)
    assert saved.set(0, 3) == 1 and saved.set(1, REPEAT_ALL) == 1 and saved.set(2, 1) == 1
    saved.s.pend[0], saved.s.npend = (at + 1) % 9, 1  # a Play Next song waiting
    saved.checkpoint(30)
    state = lambda: (saved.order(), saved.cycle(), saved.seen(), saved.history(), saved.pending(), saved.s.cursor,
                     saved.s.shuffle, saved.s.repeat, saved.s.folder)
    want, files = state(), dict(saved.disk.files)
    saved.forget()  # its release() unlinks both files; a power-off keeps them
    saved.disk.files.clear(), saved.disk.files.update(files)
    saved.disk.files['/tmp/q2press.tmp'] = b''  # the press fixture's file, so a stamp's rename lands in press
    C.memset(C.addressof(saved.s), 0, C.sizeof(State))  # a boot's RAM: .scratch starts zeroed
    fw.mock('stock_load_trampoline', saved.stock_load)
    fw.mock('mclLoadPlayList', lambda q, i, kind, *_: saved.ringnav_load(q, i, kind))  # stock's load runs through the hook
    info = fw.var('fw_ctx_g_memory_info', C.c_int)
    info.value = 0
    assert saved.memory(saved.out) == at and info.value == LIBRARY
    saved.ringnav_load(saved.out, at, info.value)  # Home's start of it: ringnav_boot's player_start
    assert state() == want and {QUEUE_FILE, CHECKPOINT} <= set(saved.disk.files) and press.value == 0
    assert fw.fn('playback_resumed', C.c_int, C.c_void_p)(saved.deques[saved.handle][at]) == 1
    fw.fn('ringnav_mode', C.c_int, C.c_int)(0)
    assert saved.s.active == 0


@pytest.mark.parametrize('gone', [None, 'a song heard', 'the song playing'])
def test_a_restore_keeps_the_history_previous_walks_back_along(saved, gone):
    """Previous follows the songs played, and the history comes back after a restart without missing files
    (docs/manual/guide.html). The history here is Shuffle Songs', no prefix of the order Shuffle Off then sorts,
    and queue row 0 is among the songs heard, not the one playing."""
    full_queue(saved)  # Shuffle Songs, Repeat All: three songs heard
    if 0 not in saved.seen():
        saved.start_queue(0)
        saved.mcl.pos = 0
        saved.run(1)
    assert saved.set(0, 0) == 1
    assert saved.history() != saved.order()[:saved.s.hn] and 0 in saved.seen() and saved.mcl.pos != 0
    saved.checkpoint(20)
    name = lambda i: paths([saved.deques[saved.handle][i]])[0]
    heard, seen = [name(i) for i in saved.history()], {name(i) for i in saved.seen()}
    lost = {None: None, 'a song heard': heard[1], 'the song playing': heard[-1]}[gone]
    if lost:
        saved.missing(lost)
    restore(saved)
    want = [p for p in heard if p != lost] + ([name(saved.mcl.pos)] if gone == 'the song playing' else [])
    assert [name(i) for i in saved.history()] == want
    assert {name(i) for i in saved.seen()} == (seen - {lost}) | {name(saved.mcl.pos)}
    assert saved.prev() == 0 and name(saved.mcl.pos) == want[-2]


def test_the_checkpoint_elapsed_wins_when_it_matches(saved):
    full_queue(saved)
    saved.checkpoint(10)
    saved.sec = 90
    saved.save()
    restore(saved)
    assert saved.fw.calls('mclSetStartSeekTime')[-1][1][0] == 90


def test_a_stale_checkpoint_is_ignored(saved):
    full_queue(saved)
    saved.checkpoint(10)
    check = bytearray(saved.disk.files[CHECKPOINT])
    check[12:16] = struct.pack('<I', 500)  # elapsed changed, its checksum not
    saved.disk.files[CHECKPOINT] = bytes(check)
    restore(saved)
    assert saved.fw.calls('mclSetStartSeekTime')[-1][1][0] == 10


def test_memory_playback_track_starts_at_the_cue_offset(saved):
    full_queue(saved)
    saved.checkpoint(10)
    saved.fw.var('g_memory_play', C.c_ubyte).value = 1
    restore(saved)
    assert saved.fw.calls('mclSetStartSeekTime')[-1][1][0] == saved.cue_start() > 0


@pytest.mark.parametrize('queue', ['advanced', 'plain'])
def test_in_vehicle_mode_alone_restores_the_queue_at_its_second(fw, saved, queue):
    """Car mode alone, Memory Playback off, resumes an advanced queue and a plain one, which playback_save keeps, at
    the saved second (docs/internals.md, Boot resume: with Memory Playback or car mode, at the saved second with
    Location or in car mode)."""
    fw.var('g_memory_play', C.c_ubyte).value = 0
    fw.var('g_carmode', C.c_ubyte).value = 1
    (full_queue if queue == 'advanced' else plain_queue)(saved)
    saved.checkpoint(33)
    pos = saved.mcl.pos
    assert restore(saved) == pos and fw.calls('mclSetStartSeekTime')[-1][1][0] == 33
    assert fw.fn('playback_resumed', C.c_int, C.c_void_p)(saved.deques[saved.handle][pos]) == 1


def test_no_memory_playback_is_stocks(saved):
    saved.fw.var('g_memory_play', C.c_ubyte).value = 0
    assert saved.memory(saved.out) == -7 and not saved.fw.calls('fw_fopen')


def test_no_snapshot_is_stocks(saved):
    assert saved.memory(saved.out) == -7


def test_stocks_resume_of_an_album_keeps_that_album_alone(saved):
    """Stock's own resume builds an album's queue (0xff10) from every album of its name: the resumed song's album
    stays, the song's place counted in it. Another class's queue is as stock built it."""
    saved.fw.var('g_memory_play', C.c_ubyte).value = 0
    rows = [saved.song(b'/m/X/1.flac', b'Same', track=1), saved.song(b'/m/Y/1.flac', b'Same', track=1),
            saved.song(b'/m/X/2.flac', b'Same', track=2)]
    saved.fw.mock('stock_memory_trampoline', lambda out, *_: saved.deques.assign(out, saved.deques.new(rows)) or 2)
    info = saved.fw.var('fw_ctx_g_memory_info', C.c_int)
    info.value = LIBRARY
    assert saved.memory(saved.out) == 2 and saved.deques[saved.out] == rows
    info.value = 0xff10
    kept = [C.string_at(rows[i], O['REC_SIZE']) for i in (0, 2)]
    assert saved.memory(saved.out) == 1
    assert [C.string_at(r, O['REC_SIZE']) for r in saved.deques[saved.out]] == kept


def test_the_same_song_twice_restores_twice(saved):
    a, b = saved.song(b'/m/a.flac'), saved.song(b'/m/b.flac')
    saved.load([a, b, a], 0)
    saved.mcl.type = LIBRARY
    saved.deques[saved.library][:] = [a, b]
    assert saved.set(1, ONE_PASS) == 1
    saved.checkpoint()
    assert restore(saved) == 0 and saved.deques[saved.handle] == [a, b, a]


def test_cue_tracks_of_one_file_restore_apart(fw, saved):
    path = b"/m/I'm an image.flac"
    rows = [saved.song(path, cue=(i * 60, (i + 1) * 60)) for i in range(3)]
    saved.load(rows, 2)
    saved.mcl.type = LIBRARY
    saved.deques[saved.library][:] = rows[::-1]
    assert saved.set(1, ONE_PASS) == 1
    saved.checkpoint()
    checks, queries = [], []

    def query(db, sql, *args):
        queries.append(C.string_at(sql))
        return saved.by_path(db, sql, *args)

    fw.mock('stock_dbquery_trampoline', query)
    fw.mock('fw_access', lambda p, *_: checks.append(C.string_at(p)) or 0)
    assert restore(saved) == 2 and saved.deques[saved.handle] == rows
    assert checks == [path]
    assert len(queries) == 1 and queries[0].count(b"/m/I''m an image.flac") == 1
    saved.missing(path)
    before = len(fw.calls('fw_access'))
    assert restore(saved) == -7 and saved.deques[saved.out] == rows  # leave the earlier load intact
    assert len(fw.calls('fw_access')) == before + 1


@pytest.mark.parametrize('error', [errno.ENOENT, errno.ENOTDIR])
def test_a_missing_file_drops_its_song_and_the_rest_play(saved, error):
    rows = full_queue(saved)
    saved.checkpoint()
    pos = saved.mcl.pos
    gone = (pos + 1) % 9
    saved.missing(paths(rows)[gone], error=error)
    at = restore(saved)
    assert len(saved.deques[saved.handle]) == 8 and rows[gone] not in saved.deques[saved.handle]
    assert saved.deques[saved.handle][at] == rows[pos] and sorted(saved.order()) == list(range(8))


def test_a_lost_current_track_starts_the_next_from_the_top(saved):
    rows = full_queue(saved)
    saved.checkpoint(44)
    order, cursor, pos = saved.order(), saved.s.cursor, saved.mcl.pos
    saved.missing(paths(rows)[pos])
    at = restore(saved)
    assert saved.deques[saved.handle][at] == rows[order[cursor + 1]]
    assert saved.fw.calls('mclSetStartSeekTime')[-1][1][0] == saved.cue_start()


def test_all_lost_is_stocks(saved):
    full_queue(saved)
    saved.checkpoint()
    saved.fw.mock('fw_access', saved.disk.access)
    assert restore(saved) == -7


@pytest.mark.parametrize('large', [False, True], ids=['current track', 'second batch'])
def test_a_card_read_error_preserves_the_whole_queue_for_the_next_start(fw, saved, large):
    """Even a stock fallback could replace the queue by loading another list at boot."""
    if large:
        large_edited_queue(fw, saved)
    else:
        full_queue(saved)
    saved.checkpoint(44)
    rows, pos = list(saved.deques[saved.handle]), saved.mcl.pos
    before, files = traversal(saved), saved.disk.files.copy()
    saved.missing(paths(rows)[1000 if large else pos], error=errno.EIO)
    assert restore(saved) == -1 and not fw.calls('stock_memory_trampoline')
    assert not saved.deques[saved.handle] and not saved.deques[saved.out]
    saved.save()
    assert saved.disk.files == files
    saved.missing()
    assert restore(saved) == pos and saved.s.resume_elapsed == 44
    assert saved.deques[saved.handle] == rows and traversal(saved) == before


def test_a_song_off_the_library_comes_from_its_folder(saved):
    rows = full_queue(saved)
    saved.checkpoint()
    pos = saved.mcl.pos
    saved.deques[saved.library][:] = rows[:8]
    folder, asked = saved.deques.new(rows), []
    saved.fw.mock('toolsLoadDirectory', lambda path, *_: asked.append(C.string_at(path)) or saved.fill(folder))
    assert restore(saved) == pos
    assert rows[8] in saved.deques[saved.handle] and asked == [b'/m/C']  # /m/C/08.flac's folder


def test_a_folder_that_did_not_open_preserves_the_whole_queue(fw, saved):
    """A song off the library whose folder's listing fails (stock's -1) is on the card all the same: the queue waits for
    the next start whole, as after a read error, and isn't saved over without the folder's songs."""
    rows = full_queue(saved)
    saved.checkpoint(44)
    pos, files = saved.mcl.pos, saved.disk.files.copy()
    saved.deques[saved.library][:] = rows[:8]
    folder = saved.deques.new(rows)
    fw.mock('toolsLoadDirectory', lambda path, *_: -1)
    assert restore(saved) == -1 and not fw.calls('stock_memory_trampoline')
    assert not saved.deques[saved.handle] and not saved.deques[saved.out]
    saved.save()
    assert saved.disk.files == files
    fw.mock('toolsLoadDirectory', lambda path, *_: saved.fill(folder))
    assert restore(saved) == pos and saved.deques[saved.handle] == rows and saved.s.resume_elapsed == 44


def test_a_folder_that_opens_empty_has_lost_its_songs(fw, saved):
    rows = full_queue(saved)
    saved.checkpoint(44)
    saved.deques[saved.library][:] = rows[:8]
    fw.mock('toolsLoadDirectory', lambda path, *_: 0)
    assert restore(saved) >= 0 and saved.deques[saved.handle] == rows[:8]


def test_interleaved_unindexed_tracks_visit_each_folder_once(saved):
    a, b = b'/m/049e9bd2', b'/m/87d4148e'
    assert fnv1a(a) == fnv1a(b)  # both the folders and their image paths collide
    image = lambda folder, end: saved.song(folder + b'/image.flac', cue=(10, end))
    first, other, lost = image(a, 20), image(b, 20), image(a, 30)
    indexed = image(b, 40)
    saved.load([first, other, lost, indexed, first, lost], 4)
    saved.mcl.type = FOLDER
    assert saved.set(1, ONE_PASS) == 1
    saved.checkpoint(29)
    saved.deques[saved.library][:] = [indexed]
    folders = {a: saved.deques.new([saved.song(a + b'/sub', kind=4), first, image(a, 20)]),
               b: saved.deques.new([image(b, 40), other])}
    asked = []

    def listing(path, *_):
        asked.append(C.string_at(path))
        return saved.fill(folders[asked[-1]])

    saved.fw.mock('toolsLoadDirectory', listing)
    assert restore(saved) == 3
    assert saved.deques[saved.out] == [first, other, indexed, first]
    assert asked == [a, b] and saved.fw.calls('mclSetStartSeekTime')[-1][1][0] == 29


def snapshot_words(saved, n=9):
    full_queue(saved, n=n)
    saved.checkpoint()
    return bytearray(saved.queue_file())


@pytest.mark.parametrize('field, value', [
    (0, 0), (1, 1), (1, 5), (4, 0), (4, 65537), (5, 9), (10, 9), (11, 4097), (12, 65), (7, 5), (8, 6), (9, 2), (6, 0x80000000),
    (13, 0), (13, 0x1000), (13, 0x1ffff), (2, 0), (2, 0xffffffff),
])
def test_a_field_out_of_range_is_refused_even_sealed(saved, field, value):
    data = snapshot_words(saved)
    struct.pack_into('<I', data, field * 4, value)
    saved.disk.files[QUEUE_FILE] = sealed(data)
    assert restore(saved) == -7


@pytest.mark.parametrize('at', [100, -2])
def test_a_bad_checksum_is_refused(saved, at):
    """One bit off: in the order, which the index checks refuse too, and in a path's last letter, a snapshot right in
    every other way: there the checksum alone tells."""
    data = snapshot_words(saved)
    data[at] ^= 1
    saved.disk.files[QUEUE_FILE] = bytes(data)
    assert restore(saved) == -7


def test_a_short_file_and_a_long_file_are_refused(saved):
    data = bytes(snapshot_words(saved))
    for body in (data[:-1], data[:55], data[:47], b'', data + b'\0'):
        saved.disk.files[QUEUE_FILE] = body
        assert restore(saved) == -7


@pytest.mark.parametrize('section, where', [('order', 0), ('cycle', 9), ('seen', 18), ('history', 27)])
def test_an_index_out_of_range_is_refused(saved, section, where):
    data = snapshot_words(saved)
    struct.pack_into('<I', data, 56 + where * 4, 2 if section == 'seen' else 9)
    saved.disk.files[QUEUE_FILE] = sealed(data)
    assert restore(saved) == -7


def test_an_order_that_is_no_permutation_is_refused(saved):
    data = snapshot_words(saved)
    struct.pack_into('<I', data, 56 + 4, struct.unpack_from('<I', data, 56)[0])
    saved.disk.files[QUEUE_FILE] = sealed(data)
    assert restore(saved) == -7


def test_a_cursor_off_the_current_track_is_refused(saved):
    data = snapshot_words(saved)
    cursor = struct.unpack_from('<I', data, 10 * 4)[0]
    struct.pack_into('<I', data, 10 * 4, (cursor + 1) % 9)
    saved.disk.files[QUEUE_FILE] = sealed(data)
    assert restore(saved) == -7


# One rule broken in a snapshot right in every other way, its size, counts and checksum agreeing with what it holds:
# a field changed alone above is refused by whichever rule meets it first, as often the size's as its own.

def identity(path, start=0, end=0):
    """A song as the snapshot holds it: its path's size with the NUL, its CUE times, the path."""
    return struct.pack('<3I', len(path) + 1, start, end) + path + b'\0'


def packed(h, songs=None, tail=b''):
    """snapshot()'s inverse, sealed: h's lists, and songs (h's own unless given, each an identity) then tail."""
    words = h['order'] + h['cycle'] + h['seen'] + h['history'] + h['pending'] + h.get('ids', [])
    body = struct.pack(f'<{len(words)}I', *words) + b''.join(songs or [identity(*s) for s in h['songs']]) + tail
    head = [h[k] for k in 'magic version size checksum n pos elapsed shuffle repeat folder cursor hn npend type'.split()]
    head[2], head[11], head[12] = 56 + len(body), len(h['history']), len(h['pending'])
    return sealed(struct.pack(HEADER, *head) + body)


def whole(saved, n=9):
    """A saved snapshot's fields, which packed() makes the same file of."""
    data = bytes(snapshot_words(saved, n))
    h = snapshot(data)
    assert packed(h) == data
    return h


@pytest.mark.parametrize('held, most', [('history', 4096), ('pending', 64)])
def test_a_list_as_long_as_a_save_writes_restores_and_one_longer_is_refused(saved, held, most):
    h = whole(saved, most if held == 'pending' else 9)
    h[held] = list(range(most)) if held == 'pending' else [k % 9 for k in range(most)]  # 64 distinct queue indices
    saved.disk.files[QUEUE_FILE] = packed(h)
    assert restore(saved) == h['pos']
    assert saved.pending() == h['pending'] if held == 'pending' else saved.s.hn == most
    h[held].append(0)
    saved.disk.files[QUEUE_FILE] = packed(h)
    assert restore(saved) == -7


@pytest.mark.parametrize('bad', ['depth', 'playing', 'last'])
def test_a_return_trip_must_match_its_history_and_order(saved, bad):
    full_queue(saved)
    assert saved.prev() == 0
    saved.checkpoint(17)
    h = snapshot(saved.queue_file())
    assert h['cursor'] >> 16 == 1
    if bad == 'depth':
        h['cursor'] |= h['hn'] << 16
    elif bad == 'playing':
        h['pos'] = (h['pos'] + 1) % h['n']
    else:
        h['history'][-1] = (h['history'][-1] + 1) % h['n']
    saved.disk.files[QUEUE_FILE] = packed(h)
    assert restore(saved) == -7


@pytest.mark.parametrize('broken', ['checksum', 'another snapshot', 'second', 'cursor past the queue', 'another song',
                                    'history longer than kept', 'history past the queue', 'a byte short', 'a byte over'])
def test_a_large_queues_checkpoint_with_one_rule_broken_leaves_the_snapshots_own_place(fw, saved, broken):
    """Sealed again, so the rule itself refuses it and not the checksum. A history longer than kept breaks the length too."""
    large_edited_queue(fw, saved)
    saved.sec = 12
    saved.checkpoint()
    start, before = saved.mcl.pos, traversal(saved)
    saved.run(3)
    saved.sec = 93
    saved.save()
    pos, check = saved.mcl.pos, saved.disk.files[CHECKPOINT]
    assert restore(saved) == pos and saved.s.resume_elapsed == 93  # whole, it is read
    word = {'another snapshot': (1, 1), 'second': (3, 0x80000000), 'cursor past the queue': (4, 1051),
            'another song': (2, start), 'history past the queue': (6, 1051)}.get(broken)
    data = bytearray(check)
    if word:
        struct.pack_into('<I', data, word[0] * 4, word[1])
    elif broken == 'history longer than kept':
        n = struct.unpack_from('<I', data, 5 * 4)[0]
        last = data[24 + 4 * (n - 1):24 + 4 * n]
        data[20:24] = struct.pack('<I', 4097)
        data[24 + 4 * n:24 + 4 * n] = last * (4097 - n)
    elif broken == 'a byte short':
        del data[-1]
    elif broken == 'a byte over':
        data.append(0)
    data[:4] = struct.pack('<I', fnv1a(bytes(data[4:])) ^ (broken == 'checksum'))
    saved.disk.files[CHECKPOINT] = bytes(data)
    assert restore(saved) == start and saved.s.resume_elapsed == 12 and traversal(saved) == before


@pytest.mark.parametrize('kind', ['walking back', 'play next', 'plain'])
def test_a_large_queue_2_1_1_saved_still_opens(saved, kind):
    """2.1.1's two files for an edited queue of over 999 songs, put together here from its layout (docs/internals.md, Audio
    writes and the queue checkpoint): the reader and the writer of a later release can't change it together unseen."""
    n = 1000
    songs = [(b'/m/%04d.flac' % i, i, 2 * i) for i in range(n)]
    rows = saved.deques[saved.library][:] = [saved.song(path, cue=(start, end)) for path, start, end in songs]
    ints = lambda *words: struct.pack(f'<{len(words)}I', *words)
    h = dict(magic=MAGIC, size=0, checksum=0, n=n, elapsed=12, folder=0, hn=0, npend=0, type=LIBRARY, songs=songs, ids=list(range(n)))
    if kind == 'plain':  # version 6: a plain queue, its track and second in the 16-byte checkpoint
        h.update(version=6, pos=3, cursor=3, shuffle=0, repeat=2, order=list(range(n)), cycle=list(range(n)),
                 seen=[0] * n, history=[], pending=[])
        pos, place = 987, ints(987, 71)
    else:  # version 5: Shuffle Songs with Repeat All, seven songs into its order
        order, cycle = [i * 7 % n for i in range(n)], [(i * 3 + 1) % n for i in range(n)]
        played, ahead = order[:7], 2 if kind == 'walking back' else 0  # Previous pressed twice since
        h.update(version=5, pos=order[4], cursor=4, shuffle=1, repeat=REPEAT_ALL, order=order, cycle=cycle,
                 seen=[int(i in order[:5]) for i in range(n)], history=order[:5],
                 pending=[] if ahead else [order[30], order[20]])
        pos = played[6 - ahead]
        place = (ints(pos, 71, ahead << 16 | 6, 7, *played) +
                 bytes(sum((8 * i + bit in played) << bit for bit in range(8)) for i in range(n // 8)))
    body = packed(h)
    place = body[12:16] + place  # the snapshot it belongs to
    saved.disk.files.update({QUEUE_FILE: body, CHECKPOINT: ints(fnv1a(place)) + place})
    assert restore(saved) == pos and saved.s.resume_elapsed == 71
    assert saved.deques[saved.handle] == rows and saved.fw.var('fw_ctx_g_memory_info', C.c_int).value == LIBRARY
    if kind == 'plain':
        assert not saved.s.active
        return
    assert (saved.s.active, saved.s.shuffle, saved.s.repeat) == (1, 1, REPEAT_ALL)
    assert (saved.order(), saved.cycle(), saved.seen()) == (order, cycle, set(played))
    assert saved.history() == played[:7 - ahead] and saved.pending() == h['pending']
    assert saved.up_next()[:2] == (played[5:] if ahead else h['pending'])


@pytest.mark.parametrize('mode, last', [('shuffle', 4), ('repeat', 5), ('folder', 1)])
def test_the_last_of_each_mode_a_save_writes_restores(saved, mode, last):
    h = whole(saved)
    h[mode] = last
    saved.disk.files[QUEUE_FILE] = packed(h)
    assert restore(saved) == h['pos'] and getattr(saved.s, mode) == last


@pytest.mark.parametrize('broken', ['a path too long', 'a NUL inside the path', 'a CUE start out of range',
                                    'a CUE end out of range', 'a byte after the last song'])
def test_a_song_that_is_no_identity_refuses_the_whole_snapshot(saved, broken):
    h = whole(saved)
    path, start, end = h['songs'][3]
    songs = [identity(*s) for s in h['songs']]
    songs[3] = {'a path too long': identity(b'/' + b'x' * 1023, start, end),
                'a NUL inside the path': struct.pack('<3I', len(path) + 1, start, end) + path[:4] + b'\0' + path[5:] + b'\0',
                'a CUE start out of range': identity(path, 0x80000000, end),
                'a CUE end out of range': identity(path, start, 0x80000000)}.get(broken, songs[3])
    saved.disk.files[QUEUE_FILE] = packed(h, songs, b'\0' if broken == 'a byte after the last song' else b'')
    assert restore(saved) == -7


def test_a_path_of_the_longest_size_is_no_reason_to_refuse(saved):
    h = whole(saved)
    songs = [identity(*s) for s in h['songs']]
    songs[3] = identity(b'/' + b'x' * 1022)  # 1024 with its NUL; no such file's song is in the library, so it is dropped
    saved.disk.files[QUEUE_FILE] = packed(h, songs)
    assert restore(saved) >= 0 and len(saved.deques[saved.handle]) == 8


@pytest.mark.parametrize('other', ['another snapshot', 'an elapsed out of range'])
def test_a_checkpoint_with_its_own_sum_right_is_still_ignored_when_it_is(saved, other):
    """A cut between the two files' writes leaves the snapshot before's checkpoint beside the new snapshot, its own
    checksum right: it names another snapshot, so the snapshot's own second stands."""
    full_queue(saved)
    saved.checkpoint(10)
    before = saved.disk.files[CHECKPOINT]
    assert saved.set(1, REPEAT_GROUP) == 1  # another snapshot of the same track
    saved.checkpoint(61)
    now = struct.unpack('<4I', saved.disk.files[CHECKPOINT])
    assert struct.unpack('<4I', before)[1] != now[1] and struct.unpack('<4I', before)[2] == now[2]
    past = struct.pack('<3I', now[1], now[2], 0x80000000)
    saved.disk.files[CHECKPOINT] = before if other == 'another snapshot' else struct.pack('<I', fnv1a(past)) + past
    restore(saved)
    assert saved.fw.calls('mclSetStartSeekTime')[-1][1][0] == 61


def test_a_lost_current_track_with_none_left_after_it_starts_the_queue_s_first(saved):
    rows = full_queue(saved)
    saved.checkpoint(44)
    order, cursor = saved.order(), saved.s.cursor
    lost = order[cursor:]  # the current track and every one after it in the order
    assert 0 < cursor
    saved.missing(*paths([rows[i] for i in lost]))
    assert restore(saved) == 0 and len(saved.deques[saved.handle]) == cursor
    assert saved.fw.calls('mclSetStartSeekTime')[-1][1][0] == saved.cue_start()


def version2(data):
    """data's version 3 snapshot as version 2 wrote it: no pending list, its run in the header."""
    h = snapshot(bytes(data))
    words = list(struct.unpack_from('<12I', data))
    n, hn = h['n'], h['hn']
    table = bytes(data[56 + (3 * n + hn + h['npend']) * 4:])
    indices = bytes(data[56:56 + (3 * n + hn) * 4])
    size = 60 + len(indices) + len(table)
    words[1], words[2] = 2, size
    return words, indices, table


def test_version_2_restores_its_run_as_the_pending_list(saved):
    data = snapshot_words(saved)
    rows = list(saved.deques[saved.handle])
    words, indices, table = version2(data)
    head = struct.pack('<12I', *words) + struct.pack('<3I', 2, 4, LIBRARY)
    saved.disk.files[QUEUE_FILE] = sealed(head + indices + table)
    pos = saved.mcl.pos
    assert restore(saved) == pos and saved.pending() == [1, 2, 3] and saved.deques[saved.handle] == rows


@pytest.mark.parametrize('run, end', [(10, 10), (0, 10), (5, 3)])
def test_version_2_run_out_of_range_is_refused(saved, run, end):
    data = snapshot_words(saved)
    words, indices, table = version2(data)
    head = struct.pack('<12I', *words) + struct.pack('<3I', run, end, LIBRARY)
    saved.disk.files[QUEUE_FILE] = sealed(head + indices + table)
    assert restore(saved) == (-7 if run > end or run > 9 or end > 9 else saved.mcl.pos)


def mutated(rng, base):
    data = bytearray(base)
    for _ in range(rng.randrange(1, 5)):
        at = rng.randrange(len(data))
        kind = rng.randrange(4)
        if kind == 0:
            data[at] = rng.randrange(256)
        elif kind == 1 and at + 4 <= len(data):
            struct.pack_into('<I', data, at & ~3, rng.choice((0, 1, 2, 8, 9, 10, 64, 65, 4096, 65536, 0x7fffffff, 0xffffffff)))
        elif kind == 2 and at < 56:
            struct.pack_into('<I', data, at & ~3, rng.randrange(20))
        elif kind == 3:
            del data[at:at + rng.randrange(1, 8)]
    return bytes(data)


def test_a_mangled_sealed_snapshot_never_breaks_the_restore(saved):
    base = bytes(snapshot_words(saved))
    rng = random.Random(0x5a7ed)
    restored = 0
    for i in range(2500):
        data = mutated(rng, base)
        if rng.random() < .85 and len(data) >= 16:
            head = bytearray(data)
            struct.pack_into('<I', head, 8, len(head))
            data = sealed(head) if rng.random() < .5 else sealed(data)
        saved.disk.files.clear()
        saved.disk.files[QUEUE_FILE] = data
        got = restore(saved)
        if got == -7:
            continue
        restored += 1
        n = len(saved.deques[saved.handle])
        assert 0 <= got < n
        if saved.s.active:  # a version 4 has no play state to check
            assert saved.s.n == n and sorted(saved.order()) == sorted(saved.cycle()) == list(range(n))
            assert saved.order()[saved.s.cursor] == got and all(x < n for x in saved.history() + saved.pending())
    assert restored > 50


def test_random_bytes_are_refused(saved):
    rng = random.Random(0xf11e)
    for i in range(1500):
        saved.disk.files.clear()
        saved.disk.files[QUEUE_FILE] = rng.randbytes(rng.randrange(200))
        assert restore(saved) == -7


def test_a_mangled_checkpoint_never_breaks_the_restore(saved):
    base = bytes(snapshot_words(saved))
    rng = random.Random(0xc4ec)
    for i in range(500):
        saved.disk.files[QUEUE_FILE] = base
        saved.disk.files[CHECKPOINT] = rng.randbytes(rng.choice((0, 4, 15, 16, 17)))
        assert restore(saved) >= 0


# The save's schedule, once a UI pass.
class Polled(Saved):
    def __init__(self, fw, mcl, n=9):
        super().__init__(fw, mcl)
        self.now, self.status = 100000, 2
        fw.mock('time_now_ms', lambda *_: self.now)
        fw.mock('mclGetPlayStatus', lambda *_: self.status)
        self.poll = fw.fn('playback_poll', None)
        full_queue(self, n=n)
        self.sec, self.s.dirty = 10, 1
        self.poll()
        self.wrote()

    def wrote(self):
        """Whether a file changed since the last ask."""
        now = dict(self.disk.files)
        changed = now != getattr(self, 'last', None)
        self.last = now
        return changed

    def after(self, ms, sec=None):
        self.now += ms
        self.sec = self.sec + ms // 1000 if sec is None else sec
        self.poll()
        return self.wrote()


@pytest.fixture
def polled(fw, mcl):
    return Polled(fw, mcl)


def test_a_change_saves_on_the_next_pass(polled):
    assert QUEUE_FILE in polled.disk.files
    polled.s.dirty = 1
    assert polled.after(1, sec=11)


def test_a_track_playing_on_saves_every_30_s(polled):
    assert [polled.after(6000) for _ in range(4)] == [False] * 4
    assert polled.after(6000)
    assert not polled.after(6000)


def test_a_seek_goes_within_5_s(polled):
    assert not polled.after(1000, sec=200)
    assert polled.after(5000, sec=205)


def test_a_pause_goes_within_5_s(polled):
    polled.status = 3
    assert polled.after(6000)


def test_a_checkpoint_retry_after_a_skip_restores_the_new_track_and_second(polled):
    polled.clear()
    plain_queue(polled)
    polled.after(1, sec=10)
    body, first = polled.queue_file(), polled.disk.files[CHECKPOINT]
    polled.disk.fail_rename = True
    polled.after(5000, sec=100)  # a seek on the original track
    assert polled.s.save_failed and polled.disk.files[CHECKPOINT] == first

    polled.disk.fail_rename = False
    polled.mcl.pos = 2  # skip while the failed write is backing off
    assert not polled.after(29999, sec=24) and polled.disk.files[CHECKPOINT] == first
    assert polled.after(1, sec=24) and not polled.s.save_failed
    assert polled.queue_file() == body
    assert struct.unpack('<4I', polled.disk.files[CHECKPOINT])[2:] == (2, 24)
    assert restore(polled) == 2 and polled.fw.calls('mclSetStartSeekTime')[-1][1][0] == 24


def test_a_failed_write_retries_after_30_s(polled):
    polled.s.dirty, polled.disk.fail_rename = 1, True
    polled.after(1)
    assert polled.s.save_failed == 1
    polled.disk.fail_rename = False
    assert not polled.after(29000) and polled.s.save_failed == 1
    assert polled.after(1100) and polled.s.save_failed == 0



class Skips(Polled):
    """Advanced play over 40 songs, nothing pending, quiet for a while; writes: each file a save renamed into
    place, with its size, and each fsync (blob_io's, one a write)."""
    def __init__(self, fw, mcl):
        super().__init__(fw, mcl, n=40)
        self.s.npend = 0
        self.after(6000)
        self.writes, self.syncs = [], []
        rename = self.disk.rename
        fw.mock('fw_rename', lambda old, new, *_: self.writes.append(
            (C.string_at(new).decode(), len(self.disk.files.get(C.string_at(old).decode(), b'')))) or rename(old, new))
        fw.mock('fw_fsync', lambda *_: self.syncs.append(1) and 0)

    def snapshots(self):
        return [w for w in self.writes if w[0] == QUEUE_FILE]

    def skip(self, ms=1):
        assert self.next(0) >= 0
        self.after(ms, sec=0)


@pytest.fixture
def skips(fw, mcl):
    return Skips(fw, mcl)


def test_ten_quick_skips_are_a_save_at_once_and_one_when_the_5_s_are_up(skips):
    """The first track change after a quiet time saves on the next pass, as ever; the ones within 5 s of that
    save wait for the 5 s and go as one, the place the last reached."""
    skips.skip()
    assert len(skips.snapshots()) == 1 and snapshot(skips.queue_file())['pos'] == skips.mcl.pos
    for _ in range(9):
        skips.skip(400)  # a Next every 400 ms
    assert len(skips.snapshots()) == 1
    skips.after(5000 - 9 * 400 - 1, sec=0)  # 1 ms short of 5 s since the save
    assert len(skips.snapshots()) == 1
    skips.after(1, sec=0)
    assert len(skips.snapshots()) == 2 and snapshot(skips.queue_file())['pos'] == skips.mcl.pos
    assert [skips.after(1000) for _ in range(4)] == [False] * 4  # nothing more to save


def test_a_lone_skip_after_a_checkpoint_still_saves_at_once(skips):
    """The 5 s count from the last snapshot, not from the elapsed second's checkpoint a moment before."""
    skips.status = 3  # a pause: its checkpoint
    assert skips.after(6000) and not skips.snapshots()
    skips.status = 2
    skips.skip()
    assert len(skips.snapshots()) == 1


@pytest.mark.parametrize('end', ['clean_end', 'standby', 'stopped_reboot'])
def test_a_skip_still_held_is_saved_at_each_clean_end_and_before_standby(fw, skips, end):
    skips.skip()
    skips.skip(400)  # held
    assert len(skips.snapshots()) == 1
    if end == 'standby':
        seen = []
        fw.mock('stock_standby_trampoline', lambda *_: seen.append(len(skips.snapshots())) or 0)
        fw.fn('ringnav_standby', C.c_int)()
        assert seen == [2]  # on the flash before the suspend
    elif end == 'stopped_reboot':  # Restart with the player stopped: stock's save skips it
        skips.status = 1
        fw.fn('ringnav_reboot', C.c_int)()
    else:  # power-off's, Rockbox's, a firmware update's
        fw.fn('ringnav_clean_end', None)()
    assert len(skips.snapshots()) == 2 and snapshot(skips.queue_file())['pos'] == skips.mcl.pos


@pytest.mark.parametrize('change', ['play_next', 'new_round', 'previous_moves_back'])
def test_a_change_of_order_inside_the_5_s_saves_at_once(skips, change):
    """Only the place moving along an order that stays is held: a Play Next pick reaches into the order, a new
    round draws one, a Previous to a song played before that order was drawn moves it back in it."""
    skips.skip()
    if change == 'play_next':
        skips.s.pend[0], skips.s.npend = skips.up_next()[5], 1
    else:
        while skips.s.cursor < skips.s.n - 1:
            skips.skip(50)
        skips.after(1)
    if change == 'previous_moves_back':
        skips.skip()  # the new round, saved at once
        assert skips.set(1, ONE_PASS)  # outside Repeat All, Previous still changes the order
        skips.after(1000)
        order, saved = skips.order(), len(skips.snapshots())
        assert skips.prev() >= 0
        skips.after(1)
        assert skips.order() != order and len(skips.snapshots()) == saved + 1  # moved back: at once
        assert snapshot(skips.queue_file())['pos'] == skips.mcl.pos
        return
    held = len(skips.snapshots())
    assert held == 1
    skips.skip()
    assert len(skips.snapshots()) == 2 and snapshot(skips.queue_file())['pos'] == skips.mcl.pos


def test_nothing_is_written_while_a_skip_is_held_however_the_second_moves(skips):
    """No checkpoint either, the second playing on or paused inside the hold: at its end one snapshot at the new
    place with the paused second, and its checkpoint naming that snapshot."""
    skips.skip()
    skips.skip(400)  # held
    writes = len(skips.writes)
    skips.after(1000, sec=3)
    skips.status = 3  # a pause inside the hold
    for _ in range(3):
        assert not skips.after(1000, sec=7) and len(skips.writes) == writes
    skips.after(1000, sec=7)
    shot = snapshot(skips.queue_file())
    assert [w[0] for w in skips.writes[writes:]] == [QUEUE_FILE, CHECKPOINT]
    assert (shot['pos'], shot['elapsed']) == (skips.mcl.pos, 7)
    check = struct.unpack('<4I', skips.disk.files[CHECKPOINT])
    assert check[1:] == (shot['checksum'], skips.mcl.pos, 7)


def test_a_quick_previous_is_held_with_the_skips(skips):
    """Back along the order, nothing moved in it: the place alone, held as a Next is."""
    skips.skip()
    skips.skip(400)
    order = skips.order()
    assert skips.prev() >= 0
    skips.after(400)
    assert skips.order() == order and len(skips.snapshots()) == 1
    skips.after(5000)
    assert len(skips.snapshots()) == 2 and snapshot(skips.queue_file())['pos'] == skips.mcl.pos


def test_ten_quick_skips_write_counts(skips):
    """The numbers the commit gives: bytes and fsyncs for ten Nexts 400 ms apart, until all is saved."""
    for _ in range(10):
        skips.skip(400)
    skips.after(6000, sec=0)
    # each snapshot is followed by its checkpoint, 16 bytes; before the hold, ten of each (20 fsyncs)
    assert len(skips.snapshots()) == 2 and len(skips.writes) == len(skips.syncs) == 4


# Odds and ends of the player's day.
def test_resumed_is_the_snapshots_track_once(saved):
    resumed = saved.fw.fn('playback_resumed', C.c_int, C.c_void_p)
    full_queue(saved)
    saved.checkpoint(33)  # a place to resume: a song at 0 s just starts
    pos = saved.mcl.pos
    assert restore(saved) == pos
    record = saved.deques[saved.handle][pos]
    assert resumed(record) == 1 and resumed(record) == 0


def test_resumed_refuses_another_track(saved):
    resumed = saved.fw.fn('playback_resumed', C.c_int, C.c_void_p)
    rows = full_queue(saved)
    saved.checkpoint()
    pos = saved.mcl.pos
    assert restore(saved) == pos
    assert resumed(rows[(pos + 1) % 9]) == 0


def test_a_track_with_no_queue_fits(fw, mcl):
    assert fw.fn('playback_start_fits', C.c_int)() == 1


def speed_files(saved, folder, mode):
    record = struct.pack('<1024sI', folder, mode)
    name = '/mnt/data/ringnav-speed-%08x' % (fnv1a(folder) * FNV_PRIME & 0xffffffff)
    saved.disk.files[name] = record
    return name


def test_a_folder_keeps_its_speed(saved, fw):
    saved.load([saved.song(b'/books/a/1.m4b'), saved.song(b'/books/b/1.m4b')], 0)
    mode = fw.var('g_playspeed_mode', C.c_ubyte)
    start = fw.fn('playback_speed_start', None)
    speed_files(saved, b'/books/a/', 2)
    start()
    assert mode.value == 2
    saved.mcl.pos = 1
    start()
    assert mode.value == 0  # another folder's file


@pytest.mark.parametrize('stored, value', [(4, 0), (3, 3)])
def test_a_saved_speed_is_validated(saved, fw, stored, value):
    saved.load([saved.song(b'/books/a/1.m4b')], 0)
    speed_files(saved, b'/books/a/', stored)
    fw.fn('playback_speed_start', None)()
    assert fw.var('g_playspeed_mode', C.c_ubyte).value == value


def test_a_hash_collision_has_another_folder_in_its_file(saved, fw):
    saved.load([saved.song(b'/books/a/1.m4b')], 0)
    name = speed_files(saved, b'/books/a/', 2)
    saved.disk.files[name] = saved.disk.files[name].replace(b'/books/a/', b'/books/z/')
    fw.fn('playback_speed_start', None)()
    assert fw.var('g_playspeed_mode', C.c_ubyte).value == 0


def test_a_speed_choice_saves_and_sends(saved, fw):
    speed = fw.fn('ringnav_speed', C.c_int, C.c_int)
    saved.load([saved.song(b'/books/a/1.m4b')], 0)
    fw.mock('stock_speed_trampoline', lambda mode, *_: 30 + mode)
    assert speed(3) == 33
    assert fw.var('g_playspeed_mode', C.c_ubyte).value == 3 and saved.mcl.prepos == -1
    name = '/mnt/data/ringnav-speed-%08x' % (fnv1a(b'/books/a/') * FNV_PRIME & 0xffffffff)
    assert struct.unpack('<1024sI', saved.disk.files[name])[1] == 3


def test_a_speed_for_a_stream_stays_with_the_track(saved, fw):
    speed = fw.fn('ringnav_speed', C.c_int, C.c_int)
    saved.load([saved.song(b'/books/a/1.m4b', kind=4)], 0)
    fw.mock('stock_speed_trampoline', lambda mode, *_: mode)
    assert speed(2) == 2 and fw.var('g_playspeed_mode', C.c_ubyte).value == 2 and not saved.disk.files


def test_a_failed_save_keeps_the_folders_speed(saved, fw):
    speed = fw.fn('ringnav_speed', C.c_int, C.c_int)
    saved.load([saved.song(b'/books/a/1.m4b')], 0)
    saved.disk.fail_rename = True
    speed(2)
    assert fw.var('g_playspeed_mode', C.c_ubyte).value == 0
    assert fw.calls('stock_speed_trampoline')[-1][1][0] == 0 and not saved.disk.files


@pytest.mark.parametrize('path, ok', [
    (b'/a/b.flac', 1), (b'relative.flac', 0), (b'/a/', 0), (b'/' + b'x' * 1021 + b'/f', 1), (b'/' + b'x' * 1022 + b'/f', 0),
])
def test_speed_folder_bounds(fw, path, ok):
    folder = C.create_string_buffer(1024)
    assert fw.fn('playback__speed_folder', C.c_int, C.c_char_p, C.c_void_p)(path, folder) == ok


@pytest.mark.parametrize('at', [-1, 1])
def test_speed_folder_of_no_track(fw, player, at):
    player.load([player.song(b'/a/b.flac')], at)
    mode = fw.var('g_playspeed_mode', C.c_ubyte)
    mode.value = 2
    fw.fn('playback_speed_start', None)()
    assert mode.value == 0 and not fw.calls('fw_deque_at')


def test_manual_change_in_advanced_play_is_repeat_all_for_stock(fw, player, mcl):
    player.load(player.albums(3))
    assert player.set(0, 1) == 1
    mcl.mode = 1
    seen = []
    fw.mock('stock_change_trampoline', lambda next_, *_: seen.append(mcl.mode) or 6)
    assert fw.fn('ringnav_change', C.c_int, C.c_int)(1) == 6
    assert seen == [3] and mcl.mode == 1


def test_manual_next_at_a_library_lists_end_stops(fw, player, mcl):
    player.load(player.albums(2), 1)
    mcl.type = LIBRARY
    assert fw.fn('ringnav_change', C.c_int, C.c_int)(1) == 0
    assert len(fw.calls('mclStop')) == 1 and not fw.calls('stock_change_trampoline')


def test_boot_restores_with_its_mode_unsaved(fw, player):
    fw.mock('config_playmode', lambda *_: player.s.restoring + 40)
    assert fw.fn('ringnav_bootmode', C.c_int, C.c_int, C.c_int)(3, 0) == 41
    assert player.s.restoring == 0


def test_boot_reclaims_the_large_session_slot_but_keeps_the_resume_queue(fw, saved):
    slot = QUEUE_FILE + '-previous'
    for name in (slot, slot + '.tmp', slot + '.new', QUEUE_FILE, CHECKPOINT):
        saved.disk.files[name] = b'file'
    fw.fn('ringnav_bootmode', C.c_int, C.c_int, C.c_int)(0, 0)
    assert not any(name.startswith(slot) for name in saved.disk.files)
    assert saved.queue_file() == saved.disk.files[CHECKPOINT] == b'file'


def test_preload_in_advanced_play_opens_the_successor(fw, player, mcl):
    plan(player, [0, 1, 2], seen=(0,))
    fw.mock('mcl_open_preload', lambda *_: 4)
    assert fw.fn('ringnav_preload', C.c_int)() == 4 and mcl.prepos == 1


def test_preload_at_the_end_opens_nothing(fw, player, mcl):
    plan(player, [0, 1], cursor=1, seen=(0, 1))
    assert fw.fn('ringnav_preload', C.c_int)() == 1 and not fw.calls('mcl_open_preload')


def mp4(samples):
    stsz = struct.pack('>I4s', 20, b'stsz') + struct.pack('>3I', 0, 0, samples)
    return struct.pack('>I4s', 8 + len(stsz), b'moov') + stsz


def test_a_track_too_long_for_ram_is_refused_and_toasted_once(saved, fw):
    saved.load([saved.song(b'/b/long.m4b')], 0)
    saved.disk.files['/b/long.m4b'] = mp4(1 << 26)
    saved.disk.files['/proc/meminfo'] = b'MemTotal: 60000 kB\nMemAvailable: 40000 kB\n'
    assert fw.fn('playback_start_fits', C.c_int)() == 0
    flag = fw.var('playback__too_long', C.c_int)
    assert flag.value == 1
    fw.fn('playback_poll', None)()
    assert flag.value == 0


def test_restore_checks_the_books_index_before_replacing_the_current_queue(saved, fw):
    book = saved.song(b'/b/book.m4b')
    saved.load([book], 0)
    saved.mcl.type = FOLDER
    saved.deques[saved.library][:] = [book]
    fw.mock('mclGetPlayStatus', lambda *_: 2)
    fw.fn('playback_pick_begin', None)()
    fw.var('playback_loads', C.c_uint).value += 1
    fw.fn('playback_pick_end', None)()
    current = saved.load(saved.albums(2), 1)
    saved.disk.files['/b/book.m4b'] = mp4(1 << 20)
    saved.disk.files['/proc/meminfo'] = b'MemAvailable: 12000 kB\n'
    assert not fw.fn('playback_restore_previous', C.c_int)()
    assert fw.fn('playback_has_previous', C.c_int)()
    assert saved.mcl.pos == 1 and saved.deques[saved.handle] == current
    assert not fw.calls('stock_player_start_trampoline') and not fw.calls('mclSetStartSeekTime')


def test_a_track_that_fits_is_not_refused(saved, fw):
    saved.load([saved.song(b'/b/ok.m4b')], 0)
    saved.disk.files['/b/ok.m4b'] = mp4(100)
    saved.disk.files['/proc/meminfo'] = b'MemAvailable: 40000 kB\n'
    assert fw.fn('playback_start_fits', C.c_int)() == 1


def test_another_book_starts_in_the_room_the_held_book_gives_back(saved, fw):
    saved.load([saved.song(b'/b/a.m4b'), saved.song(b'/b/b.m4b'), saved.song(b'http://x', kind=0)], 0)
    saved.disk.files['/b/a.m4b'] = saved.disk.files['/b/b.m4b'] = mp4(1 << 20)  # 16 MB of index each
    start = fw.fn('playback_start_fits', C.c_int)
    saved.disk.files['/proc/meminfo'] = b'MemAvailable: 40000 kB\n'
    assert start() == 1
    saved.disk.files['/proc/meminfo'] = b'MemAvailable: 12000 kB\n'  # a's index is in use
    saved.mcl.pos = 1
    assert start() == 1
    saved.mcl.pos = 2  # a stream closes the book: nothing comes back for the next
    assert start() == 1
    saved.mcl.pos = 0
    assert start() == 0


def test_a_refused_book_keeps_the_playing_index_until_a_start_fits(saved, fw, mcl):
    """A start releases the old index. A preload has to fit beside the one still playing."""
    saved.load([saved.song(b'/b/a.m4b'), saved.song(b'/b/b.m4b')], 0)
    saved.disk.files['/b/a.m4b'] = mp4(1 << 19)  # 8 MiB
    saved.disk.files['/b/b.m4b'] = mp4(1 << 20)  # 16 MiB
    start = fw.fn('playback_start_fits', C.c_int)
    preload = fw.fn('ringnav_open_preload', C.c_int)
    fw.mock('stock_open_preload_trampoline', lambda *_: 7)

    def available(kb):
        saved.disk.files['/proc/meminfo'] = b'MemAvailable: %d kB\n' % kb

    available(40000)
    assert start() == 1
    mcl.pos = 1
    available(16383)  # B plus 8 MiB spare, less A
    assert start() == 0 and start() == 0  # retrying must not count B as already open
    available(16384)
    assert start() == 1

    mcl.prepos = 0
    available(24575)  # A plus 16 MiB spare, no credit for B
    assert preload() == 1 and mcl.preload == -1 and not fw.calls('stock_open_preload_trampoline')
    available(24576)
    assert preload() == 7 and len(fw.calls('stock_open_preload_trampoline')) == 1


def test_a_preload_too_long_is_not_opened(saved, fw, mcl):
    saved.load([saved.song(b'/b/a.flac'), saved.song(b'/b/long.m4b')], 0)
    saved.disk.files['/b/long.m4b'] = mp4(1 << 26)
    saved.disk.files['/proc/meminfo'] = b'MemAvailable: 40000 kB\n'
    mcl.prepos = 1
    assert fw.fn('ringnav_open_preload', C.c_int)() == 1 and mcl.preload == -1


@pytest.mark.parametrize('kind', [8, 4])
def test_a_path_the_player_has_no_room_for_is_neither_started_nor_preloaded(saved, fw, mcl, kind):
    # stock copies REC_PATH, of any type, into 0x600 bytes and makes each } %0x7d there: 13 + 5n bytes here
    paths = [b'/mnt/mmc/' + b'}' * n + b'.mp3' for n in (202, 203)] + [b'/' + b'a' * 1022, b'/' + b'a' * 1023]
    rows = [saved.song(path, kind=kind) for path in paths + [b'']]
    C.c_uint64.from_address(rows[-1] + O['REC_PATH']).value = 0  # a Tidal row has none
    saved.load(rows, 0)
    start, preload = fw.fn('playback_start_fits', C.c_int), fw.fn('ringnav_open_preload', C.c_int)
    fw.mock('stock_open_preload_trampoline', lambda *_: 7)
    for at, fits in enumerate((1, 0, 1, 0, 1)):
        other = 1 if fits else 0  # the index a hook does not read is on a row with the opposite answer
        mcl.pos, mcl.prepos, mcl.preload = at, other, 0
        assert start() == fits
        mcl.pos, mcl.prepos = other, at
        assert preload() == (7 if fits else 1) and mcl.preload == fits - 1
    assert fw.var('playback__too_long', C.c_int).value == 0  # no toast: nothing to split
    assert len(fw.calls('stock_open_preload_trampoline')) == 3
    assert [args[1] for _, args in fw.calls('fw_deque_at')] == [i for i in range(len(rows)) for _ in range(2)]


def refusing(saved, why):
    """A queue whose middle track the player refuses (no room for its path, or an MP4 too long for RAM), at it."""
    saved.disk.files['/b/long.m4b'] = mp4(1 << 26)
    saved.disk.files['/proc/meminfo'] = b'MemAvailable: 40000 kB\n'
    middle = b'/mnt/mmc/' + b'}' * 203 + b'.mp3' if why == 'room' else b'/b/long.m4b'
    return saved.load([saved.song(b'/a/a.flac'), saved.song(middle), saved.song(b'/z/b.flac')], 1)


@pytest.mark.parametrize('why', ['room', 'ram'])
def test_repeat_one_moves_on_from_a_track_the_player_refused(saved, fw, mcl, why):
    """Stock's Repeat One starts its track again at a natural change: from one playback_start_fits refused, that change
    asks stock for Next, which moves on, rather than the same refusal on every pass. A change from a track that
    started, or in another mode, or after a start since, is passed on as it came."""
    refusing(saved, why)
    start = fw.fn('playback_start_fits', C.c_int)
    asked = []
    fw.mock('stock_next_trampoline', lambda automatic, *_: asked.append(automatic) or 3)
    mcl.mode = 1
    assert start() == 0 and saved.next(1) == 3 and saved.next(0) == 3
    mcl.mode = 0  # List Play: a natural change moves on as it is
    saved.next(1)
    mcl.mode, mcl.pos = 1, 0
    assert start() == 1 and saved.next(1) == 3 and saved.next(0) == 3
    mcl.pos = 1  # back on the refused track, no start since the one that fitted
    saved.next(1)
    assert asked == [0, 0, 1, 1, 0, 1]


def test_repeat_song_moves_on_from_a_track_the_player_refused(saved, fw, mcl):
    """Advanced play's Repeat Song, the same: from a refused track a natural change plays the next; from one that
    started it plays that one again."""
    refusing(saved, 'room')
    start = fw.fn('playback_start_fits', C.c_int)
    assert saved.set(1, REPEAT_SONG) == 1 and mcl.pos == 1
    assert saved.order() == [0, 1, 2]
    assert start() == 0 and saved.next(1) >= 0 and mcl.pos == 2
    assert start() == 1 and saved.next(1) >= 0 and mcl.pos == 2


def tables(saved):
    """Where advanced play's order, groups and ids are: a rebuild takes new ones while the old are held."""
    return (C.cast(saved.s.order, C.c_void_p).value, C.cast(saved.s.groups, C.c_void_p).value,
            saved.fw.var('playback__ids', C.c_void_p).value)


def shuffle_pick(saved, rows, folder):
    """Now Playing copies the library once, at the first track of the prepared order."""
    fw, found = saved.fw, []
    fw.mock('stock_load_trampoline', saved.stock_load)
    loads = fw.var('playback_loads', C.c_uint).value

    def now_playing(name, context, *_):
        q, at, kind = struct.unpack_from('<Qii', C.string_at(context, 16))
        found.append(tables(saved))
        saved.ringnav_load(q, at, kind)
    fw.mock('navigator_to_with_context', now_playing)
    assert fw.fn('playback_groups', C.c_int, C.c_void_p, C.c_int)(saved.deques.new(rows), folder) == 1
    assert not fw.calls('mclLoadPlayList')  # no preliminary load, even over advanced play
    assert fw.var('playback_loads', C.c_uint).value == loads + 1
    return found


def folders(saved, *sizes):
    """Songs of folders /m/A, /m/B... of these sizes whose album tags, X and Y, cross the folders, shuffled together."""
    rows = [saved.song(b'/m/%c/%02d.flac' % (65 + a, t), b'%c' % (88 + t % 2), track=t + 1)
            for a, size in enumerate(sizes) for t in range(size)]
    random.Random(len(rows)).shuffle(rows)
    return rows


def folder_of(saved, i):
    path = struct.unpack_from('<Q', C.string_at(saved.deques[saved.handle][i], 0x60), O['REC_PATH'])[0]
    return C.string_at(path).rsplit(b'/', 1)[0]


@pytest.mark.parametrize('folder', [0, 1])
def test_now_playing_s_load_keeps_the_pick_s_tables(saved, folder):
    """Now Playing's load of the pick's own queue, at the order's first track, keeps the order, groups and ids the
    pick has just drawn, started there as rebuild(0) would start them: the library is not grouped a second time.
    Folders are tested over rows whose album tags cross them, so grouping by album would show."""
    rows = folders(saved, 3, 1, 4, 2) if folder else saved.albums(3, 1, 4, 2)
    saved.rng(7)
    found, at = shuffle_pick(saved, rows, folder), saved.mcl.pos
    rng = 7
    for _ in range(2 * (len(rows) - 1)):  # one draw for this pass and one for the next
        rng = xorshift32(rng)
    assert saved.fw.var('playback__rng', C.c_uint).value == rng
    assert found == [tables(saved)] and saved.s.active == 1 and saved.s.shuffle == 3 and saved.s.grouping == 0
    assert saved.order()[0] == at and saved.s.cursor == 0 and saved.seen() == {at} and saved.history() == [at]
    check_order(saved, 3, at)
    nexts = saved.up_next()
    played = saved.run(len(rows))
    assert played == nexts and sorted([at, *played]) == list(range(len(rows)))  # Up Next plays, each track once
    key = (lambda i: folder_of(saved, i)) if folder else saved.album
    groups = [key(i) for i in [at, *played]]
    assert len([g for i, g in enumerate(groups) if not i or groups[i - 1] != g]) == 4  # each album or folder whole


@pytest.mark.parametrize('shuffle', [0, 1, 2])
def test_a_pick_over_advanced_play_groups_once(saved, shuffle):
    """The old repeat or shuffle must not group the new library or consume an extra draw."""
    rows = saved.load(saved.albums(3, 1, 4, 2))
    assert saved.set(1, REPEAT_ALL) == 1 and saved.set(0, shuffle) == 1 and saved.s.active == 1
    found, at = shuffle_pick(saved, rows, 0), saved.mcl.pos
    assert found == [tables(saved)] and saved.s.active == 1 and saved.s.shuffle == 3 and saved.s.repeat == 2
    assert saved.s.cursor == 0 and saved.seen() == {at} and saved.history() == [at]


@pytest.mark.parametrize('other', ['song', 'track', 'size'])
def test_another_queue_loaded_while_grouping_is_grouped_anew(saved, other):
    """Only the pick's own queue, entry for entry, at the order's first track, keeps its draw. Loaded while
    s.grouping is set (another start landing during the pick), each of these is grouped anew and started where it
    is loaded, as rebuild(0) starts it: the rows with one song changed (an album of its own then), the same rows
    at another track, and the rows with one more song."""
    rows = saved.albums(3, 3)
    shuffle_pick(saved, rows, 0)
    rng = saved.fw.var('playback__rng', C.c_uint)
    before, at, groups = rng.value, saved.mcl.pos, [saved.s.groups[i] for i in range(6)]
    j = max(i for i in range(6) if i != at and groups[i] != i)  # in an album an earlier entry starts
    queue, start = list(rows), at
    if other == 'song':
        queue[j] = saved.song(b'/o/C/01.flac', b'C', track=1)
    elif other == 'track':
        start = j
    else:
        queue.append(saved.song(b'/o/C/01.flac', b'C', track=1))
    saved.s.grouping = 1
    saved.fw.fn('ringnav_load', C.c_int, C.c_void_p, C.c_int, C.c_int)(saved.deques.new(queue), start, 0xf001)
    saved.s.grouping = 0
    assert rng.value != before and saved.s.active == 1 and saved.s.n == len(queue)
    assert saved.order()[saved.s.cursor] == start and saved.history() == [start]
    assert other != 'song' or saved.s.groups[j] == j != groups[j]


def test_shuffle_groups_starts_at_an_albums_first_track(saved):
    shuffle_pick(saved, saved.albums(3, 3), 0)
    assert saved.track(saved.mcl.pos) == 1 and saved.s.shuffle == 3 and saved.s.active == 1


@pytest.mark.parametrize('advanced', [False, True])
def test_cancelled_shuffle_never_installs_the_library_over_the_playing_queue(saved, fw, advanced):
    """Now Playing can still refuse the pick if the output disappears while the groups are being drawn."""
    previous = saved.load(saved.albums(7 if advanced else 3), 2)
    if advanced:
        assert saved.set(0, 1) == 1 and saved.s.active
    fw.mock('stock_next_trampoline', lambda *_: 33)
    all_ = saved.deques.new(saved.albums(4, 2, 1))
    seen = []

    def refuse(name, context, *_):
        seen.append((C.string_at(name), C.c_void_p.from_address(context).value, saved.s.grouping, saved.s.active))
    fw.mock('navigator_to_with_context', refuse)
    assert fw.fn('playback_groups', C.c_int, C.c_void_p, C.c_int)(all_, 0) == 1
    assert seen == [(b'playing_page', all_, 1, 0)] and not fw.calls('mclLoadPlayList')
    assert saved.deques[saved.handle] == previous and saved.mcl.pos == 2
    assert not saved.s.active and not saved.s.grouping and tables(saved) == (None, None, None)
    assert saved.next(0) == 33  # the old queue continues in stock order


def test_shuffle_songs_refused_by_now_playing_does_not_shuffle_the_old_queue(saved, fw):
    previous = saved.load(saved.albums(3), 1)
    saved.mcl.mode = 3
    assert fw.fn('shuffle_play', C.c_int, C.c_void_p)(saved.deques.new(saved.albums(2, 2))) == 4
    assert fw.calls('navigator_to_with_context') and not saved.s.active
    assert saved.deques[saved.handle] == previous and saved.mcl.pos == 1
    assert [c[1][:2] for c in fw.calls('config_playmode')] == [(2, 1), (3, 1)]


def test_a_shuffle_albums_pick_starts_with_a_drawn_album(saved):
    """docs/manual/guide.html, Library: Shuffle Albums plays "All albums one time, in a shuffled sequence": over ten
    draws the first album varies."""
    rows, first = saved.albums(2, 2, 2, 2), set()
    for seed in range(1, 11):
        saved.clear(), saved.rng(seed)
        shuffle_pick(saved, rows, 0)
        first.add(saved.album(saved.mcl.pos))
    assert len(first) > 1


def test_an_empty_list_has_no_groups(fw, player):
    assert fw.fn('playback_groups', C.c_int, C.c_void_p, C.c_int)(player.deques.new(), 0) == 0 and not fw.calls('mclLoadPlayList')


def test_more_songs_than_a_queue_takes_leave_the_queue_as_it_was(saved, fw):
    """A library past QUEUE_LIMIT is refused before the load ("Too many songs to shuffle"): the queue, its position,
    its order and its snapshot stay. The load used to replace the queue, and rebuild's refusal unlinked the snapshot."""
    rows = full_queue(saved)
    saved.save()
    pos, order, snapshot, asked = saved.mcl.pos, saved.order(), saved.queue_file(), []
    fw.mock('check_forbid_play_no_headset', lambda quiet, *_: asked.append(quiet) or 1)
    assert fw.fn('playback_groups', C.c_int, C.c_void_p, C.c_int)(saved.deques.new([0] * 65537), 0) == 0
    assert not asked  # the size first: no message for a pick that could never start
    assert not fw.calls('mclLoadPlayList') and list(saved.deques[saved.handle]) == rows and saved.mcl.pos == pos
    assert saved.s.active == 1 and saved.order() == order and saved.queue_file() == snapshot


def test_a_library_of_exactly_the_queue_limit_still_shuffles(saved):
    a, b = saved.albums(1, 1)
    shuffle_pick(saved, [a] * 65535 + [b], 0)
    assert saved.s.active and sorted(saved.order()) == list(range(65536))


def test_a_start_headphones_required_forbids_leaves_the_queue_as_it_was(saved, fw):
    """Require Output on, nothing connected: stock's gate is asked (0: it shows its message) before the load, and its
    refusal loads, groups and opens nothing, with no toast of ours (1). Now Playing refused only after that load had
    replaced the queue with the whole library."""
    rows = full_queue(saved)
    saved.save()
    pos, order, snapshot, asked = saved.mcl.pos, saved.order(), saved.queue_file(), []
    fw.mock('check_forbid_play_no_headset', lambda quiet, *_: asked.append(quiet) or 1)
    assert fw.fn('playback_groups', C.c_int, C.c_void_p, C.c_int)(saved.deques.new(saved.albums(3, 3)), 0) == 1
    assert asked == [0] and not fw.calls('mclLoadPlayList') and not fw.calls('navigator_to_with_context')
    assert list(saved.deques[saved.handle]) == rows and saved.mcl.pos == pos and saved.s.active == 1
    assert saved.s.shuffle == 1 and saved.order() == order and saved.queue_file() == snapshot


def test_back_shifts_with_an_insert_before_it(fw, player, mcl):
    player.load(player.albums(6), 1)
    C.c_uint64.from_address(O['MCL_POOL']).value = player.deques.new()
    fw.var('playback__back_to', C.c_int).value = 5  # index 4, + 1
    fw.fn('playback_queue_insert', C.c_uint, C.c_void_p, C.c_void_p, C.c_int)(player.handle, player.deques.new([player.song(b'/n')]), 1)
    assert fw.var('playback__back_to', C.c_int).value == 6
    C.c_uint64.from_address(O['MCL_POOL']).value = player.deques.new()
    fw.var('playback__back_to', C.c_int).value = 2  # index 1, before the insert at 2
    fw.fn('playback_queue_insert', C.c_uint, C.c_void_p, C.c_void_p, C.c_int)(player.handle, player.deques.new([player.song(b'/m')]), 1)
    assert fw.var('playback__back_to', C.c_int).value == 2


def test_a_preload_opens_only_at_the_same_speed(saved, fw, mcl):
    preload = fw.fn('ringnav_open_preload', C.c_int)
    saved.load([saved.song(b'/books/a/1.flac'), saved.song(b'/books/b/1.flac')], 0)
    mcl.prepos = 1
    fw.mock('stock_open_preload_trampoline', lambda *_: 7)
    speed_files(saved, b'/books/b/', 2)
    assert preload() == 1 and mcl.preload == -1
    fw.var('g_playspeed_mode', C.c_ubyte).value = 2
    assert preload() == 7


@pytest.mark.parametrize('kind, status, saved_call', [(0, 1, 0), (0, 2, 1), (1, 3, 1)])
def test_a_reboot_saves_unless_stopped(fw, kind, status, saved_call):
    fw.mock('mclGetPlayStatus', lambda *_: status)
    fw.mock('stock_reboot_trampoline', lambda *_: 9)
    fw.mock('stock_checkfw_trampoline', lambda *_: 8)
    if kind:
        assert fw.fn('ringnav_checkfw', C.c_int, C.c_void_p, C.c_void_p)(None, None) == 8
    else:
        assert fw.fn('ringnav_reboot', C.c_int)() == 9
    assert len(fw.calls('save_memoryplay_info')) == saved_call


def test_a_reboot_for_bluetooth_abnormal_leaves_a_crash_log(fw, tmp_path):
    """ringnav_reboot (system.c reboot_record): stock's bt_initstatus -102 writes q2-crash.log through the shell, before
    the clean end; any other status, Restart's, writes nothing. The command then runs here under sh, with stand-ins."""
    cmds: list[bytes] = []
    fw.mock('fw_system', lambda cmd, *_: cmds.append(C.string_at(cmd)))
    fw.mock('stock_reboot_trampoline', lambda *_: 9)
    status = fw.var('fw_ctx_bt_initstatus', C.c_int)
    status.value = -102
    assert fw.fn('ringnav_reboot', C.c_int)() == 9 and len(cmds) == 1
    names = [c[0] for c in fw.calls()]
    assert names.index('fw_system') < names.index('fw_unlink')  # the record, then the clean end
    for value in (0, 1, -1, -101, -103):
        status.value = value
        assert fw.fn('ringnav_reboot', C.c_int)() == 9 and len(cmds) == 1
    cmd = cmds[0].decode()
    head = ('{ echo "== date"; date; echo "== reboot"; '
            'echo "bluetooth abnormal: bt_initstatus -102, $(cut -d\' \' -f1 /proc/uptime) s after boot, from 0x')
    assert cmd.startswith(head)
    caller, rest = cmd[len(head):].split('"', 1)
    assert re.fullmatch(r'[0-9a-f]+', caller)
    assert rest == ('; echo "== dmesg"; dmesg | tail -n 200; '
                    '[ -f /tmp/q2-demo.err ] && { echo "== stderr"; tail -n 60 /tmp/q2-demo.err; }; } 2>&1 '
                    '| sed \'s#://.*#://...#\' > /mnt/data/q2-crash.log.tmp; mv /mnt/data/q2-crash.log.tmp /mnt/data/q2-crash.log; sync')
    # the command under sh: dmesg a stand-in of 250 lines, the paths moved here
    bin, err, uptime, log = tmp_path/'bin', tmp_path/'q2-demo.err', tmp_path/'uptime', tmp_path/'q2-crash.log'
    bin.mkdir()
    (bin/'dmesg').write_text('#!/bin/sh\nn=0; while [ $n -lt 250 ]; do n=$((n+1)); echo "[ $n.000000] line $n"; done\n')
    (bin/'dmesg').chmod(0o755)
    err.write_text(''.join(f'rtk {i}\n' for i in range(69)) + 'Failed to open http://h/stream?u=me&t=SECRET.\n')
    uptime.write_text('41.23 80.11\n')
    shell = cmd.replace('/mnt/data/', f'{tmp_path}/').replace('/tmp/q2-demo.err', str(err)).replace('/proc/uptime', str(uptime))
    env = dict(os.environ, PATH=f'{bin}:' + os.environ['PATH'])
    subprocess.run(['sh', '-c', shell], check=True, env=env)
    out = log.read_text()
    assert out.startswith('== date\n')
    assert f'\n== reboot\nbluetooth abnormal: bt_initstatus -102, 41.23 s after boot, from 0x{caller}\n== dmesg\n' in out
    dmesg, stderr = out.split('== dmesg\n')[1].split('== stderr\n')
    assert dmesg.splitlines() == [f'[ {n}.000000] line {n}' for n in range(51, 251)]
    assert stderr == ''.join(f'rtk {i}\n' for i in range(10, 69)) + 'Failed to open http://...\n' and not (tmp_path/'q2-crash.log.tmp').exists()
    err.unlink()
    subprocess.run(['sh', '-c', shell], check=True, env=env)
    assert '== stderr' not in log.read_text() and log.read_text().endswith('line 250\n')  # no stderr file: no section


def test_power_off_saves_the_second_it_is_at(polled):
    assert not polled.after(1000, sec=14)  # a pass: not yet due
    polled.fw.mock('stock_savequeue_trampoline', lambda *_: 3)
    assert polled.fw.fn('ringnav_savequeue', C.c_int)() == 3 and polled.wrote()
    assert struct.unpack('<4I', polled.disk.files[CHECKPOINT])[3] == 14


@pytest.mark.parametrize('status, sec, moved, resumed', [(1, 0, 0, 14), (3, 0, 0, 0), (1, 20, 0, 20), (1, 0, 1, 0)])
def test_the_power_off_second_outlasts_the_stop_after_it(polled, status, sec, moved, resumed):
    """into_poweroff saves, then player_stop zeroes the time, and the UI passes go on: the charging screen with a cable
    in, a firmware update's dialog. Stopped there, the saved second stays the place. Paused at 0:00, a stop that keeps
    its time (a queue's end) and another track are places of their own."""
    polled.after(1000, sec=14)
    polled.fw.mock('stock_savequeue_trampoline', lambda *_: 3)
    assert polled.fw.fn('ringnav_savequeue', C.c_int)() == 3
    if moved:
        polled.next(1)
    polled.status, at = status, polled.mcl.pos
    for _ in range(10):
        polled.after(6000, sec=sec)
    assert restore(polled) == at and polled.s.resume_elapsed == resumed
    assert polled.fw.calls('mclSetStartSeekTime')[-1][1][0] == (resumed or polled.cue_start())


def snapshot_of(paths, cut=0):
    """A sealed version 3 snapshot of paths in queue order, the first playing, cut bytes short of its table."""
    n = len(paths)
    words = [*range(n), *range(n), 1, *[0] * (n - 1)]
    table = b''.join(struct.pack('<3I', len(p) + 1, 0, 0) + p + b'\0' for p in paths)
    body = struct.pack(f'<{len(words)}I', *words) + table[:len(table) - cut]
    head = struct.pack(HEADER, MAGIC, 3, 56 + len(body), 0, n, 0, 0, 0, ONE_PASS, 0, 0, 0, 0, LIBRARY)
    return sealed(head + body)


def test_a_snapshot_whose_last_entry_is_cut_short_is_refused(saved):
    paths = [b'/m/' + b'x' * 16, b'/m/' + b'y' * 16]
    rows = [saved.song(p) for p in paths]
    saved.deques[saved.library][:] = rows
    saved.disk.files[QUEUE_FILE] = snapshot_of(paths)
    assert restore(saved) == 0 and saved.deques[saved.handle] == rows
    saved.disk.files[QUEUE_FILE] = snapshot_of(paths, cut=12 + 20 - 4)  # 4 bytes of its 12-byte head left
    assert restore(saved) == -7


# A press that would start a track holding its place over (resume.c resume_held) only asks first.
class Held:
    """A long track holding its place, sec into an hour, on a library queue of rows; the clock and the toasts."""
    def __init__(self, fw, mcl, scratch, rows=(), sec=600, total=3600):
        self.fw, self.mcl, self.rows = fw, mcl, list(rows)
        base = C.addressof(fw.var('st', C.c_char))
        self.st = lambda name: C.c_int.from_address(base + scratch[name])
        self.st('rs_long').value, self.st('rs_total').value = 1, total
        self.sec, self.now, self.status, self.toasts = sec, 50000, 2, []
        self.total, self.seeks = total, []
        fw.mock('player_playtime_and_length', lambda sec, total, *_: C.c_int.from_address(sec).__setattr__('value', self.sec))
        fw.mock('player_playtime', lambda *_: self.sec)
        fw.mock('mclGetPlayStatus', lambda *_: self.status)
        fw.mock('time_now_ms', lambda *_: self.now)
        fw.mock('navigator_to_with_context', self.navigate)
        mcl.type, mcl.mode = LIBRARY, 3
        self.change = fw.fn('ringnav_change', C.c_int, C.c_int)
        self.armed = fw.fn('restart_armed', C.c_int, C.c_int)
        self.poll = fw.fn('playback_poll', None)

    def navigate(self, name, context, *_):
        if C.string_at(name) == b'dialog/msginfo_dialog':
            self.toasts.append(C.string_at(context + 8))

    def changes(self):
        """The changes that reached stock: Next 1, Previous 0."""
        return [a[0] for _, a in self.fw.calls('stock_change_trampoline')]


@pytest.fixture
def held(fw, mcl, scratch, player):
    player.load([player.song(b'/m/book.m4b')], 0)
    return Held(fw, mcl, scratch)


@pytest.fixture
def press(fw):
    """PRESS_FILE's word as hciplayer maps it (crossfade.c press_stamp), the clock at 5000 ms."""
    cell = C.c_int(0)
    fw.mock('fw_open', lambda *_: 3)
    fw.mock('fw_write', lambda fd, data, n, *_: n)
    fw.mock('fw_mmap', lambda *_: C.addressof(cell))
    fw.mock('fw_clock_gettime', lambda kind, ts, *_: C.memmove(ts, struct.pack('<qq', 5, 0), 16) and 0)
    return cell


def test_a_next_that_would_restart_a_held_place_asks_first(fw, held, press):
    assert held.change(1) == 0 and held.changes() == [] and press.value == 0  # refused: nothing plays, nothing stamps
    assert held.armed(1) == 1 and held.armed(0) == 0
    held.poll(), held.poll()
    assert len(held.toasts) == 1  # from the UI pass, once
    held.st('rs_stopped').value = 1
    held.now += 3000
    held.change(1)
    assert held.changes() == [1] and held.st('rs_stopped').value == 0 and press.value == 5001 and held.armed(1) == 0


def test_a_late_second_press_asks_again(held):
    held.change(1)
    held.now += 3001
    assert held.change(1) == 0 and held.changes() == [] and held.armed(1) == 1


def test_another_key_asks_for_itself(held):
    held.change(1)
    held.change(0)  # Previous can't confirm what Next asked
    assert held.changes() == [] and held.armed(0) == 1 and held.armed(1) == 0
    held.change(0)
    assert held.changes() == [0]


@pytest.mark.parametrize('sec, kind', [(29, LIBRARY), (3570, LIBRARY), (600, 2), (600, 0xf1)])
def test_no_place_to_keep_never_asks(held, sec, kind):
    held.sec, held.mcl.type = sec, kind  # within RESUME_EDGE_S of an end; a DLNA or online queue
    held.change(1)
    assert held.changes() == [1] and not held.armed(1)


@pytest.mark.parametrize('tracks, kind, mode, skip, m3u, last, key, asks', [
    (1, LIBRARY, 3, 0, 0, -1, 1, True),   # Repeat All round to itself
    (2, LIBRARY, 3, 0, 0, -1, 1, False),  # another track to go to
    (1, LIBRARY, 0, 0, 0, -1, 1, False),  # List Play's Next stops instead
    (1, LIBRARY, 0, 0, 0, -1, 0, True),
    (1, FOLDER, 3, 0, 0, -1, 1, True),
    (1, FOLDER, 3, 1, 0, -1, 1, False),   # Folder Skip leaves for a sibling folder
    (1, FOLDER, 3, 1, 1, -1, 1, True),    # never an M3U's
    (1, FOLDER, 2, 1, 0, 0, 0, True),     # Shuffle's Previous goes back to its last position: this track
    (1, FOLDER, 2, 1, 0, -1, 0, False),
])
def test_what_restarts_outside_advanced_play(fw, held, player, tracks, kind, mode, skip, m3u, last, key, asks):
    player.load([player.song(b'/m/%d.m4b' % i) for i in range(tracks)], 0)
    held.mcl.type, held.mcl.mode, held.mcl.lastpos = kind, mode, last
    C.c_ubyte.from_address(O['MCL_JUMPFOLDER']).value = skip
    fw.mock('mclGetPlayM3uFlag', lambda *_: m3u)
    held.change(key)
    went = held.changes() == [key] or bool(fw.calls('mclStop'))  # stock's change, or List Play's stop
    assert bool(held.armed(key)) == asks and went != asks


def test_previous_in_a_one_song_shuffle_still_uses_stock_s_restart(fw, player, mcl):
    player.load(player.albums(1), 0)
    mcl.type, mcl.mode = FOLDER, 2
    fw.fn('playback__heard_step', None)()
    fw.mock('stock_prev_trampoline', lambda *_: 33)
    assert player.prev() == 33


def test_in_advanced_play_next_asks_when_it_comes_round_to_itself(held, player):
    assert player.set(1, REPEAT_ALL) == 1
    held.change(1)
    assert held.changes() == [] and held.armed(1)


def test_in_advanced_play_previous_asks_after_a_repeat(held, player):
    assert player.set(1, REPEAT_ALL) == 1
    assert player.run(1) == [0] and player.history() == [0, 0]
    held.change(0)
    assert held.changes() == [] and held.armed(0)


def test_previous_past_10_s_asks_before_going_back_to_the_start(fw, held, press):
    seek = fw.fn('ringnav_seek_start', C.c_int)
    fw.mock('stock_seek_start_trampoline', lambda *_: 7)
    assert seek() == 1 and not fw.calls('stock_seek_start_trampoline') and press.value == 0  # 1: no further
    assert seek() == 7 and press.value == 5001


@pytest.mark.parametrize('sec, long_track, stamp', [(10, 1, 0), (11, 1, 5001), (600, 0, 5001)])
def test_previous_that_holds_nothing_goes_to_stock_at_once(fw, held, press, sec, long_track, stamp):
    held.sec = sec  # 11 s: past stock's 10, but no place kept within RESUME_EDGE_S of the start
    held.st('rs_long').value = long_track
    fw.mock('stock_seek_start_trampoline', lambda *_: 0)
    assert fw.fn('ringnav_seek_start', C.c_int)() == 0 and not held.armed(0)
    assert press.value == stamp  # under 11 s nothing seeks: the change that follows stamps


# A podcast (the card's Podcasts folder): Previous and Next skip within it (playback.c podcast_skip).
@pytest.fixture
def podcast(fw, mcl, scratch, player):
    fw.mock('tk_str_start_with', lambda s, p, *_: C.string_at(s).startswith(C.string_at(p)))
    player.load([player.song(b'/mnt/mmc/podcasts/Show/1.mp3'), player.song(b'/mnt/mmc/podcasts/Show/2.mp3')], 0)
    h = Held(fw, mcl, scratch, sec=600, total=3600)
    def times(sec, total, *_):
        C.c_int.from_address(sec).value, C.c_int.from_address(total).value = h.sec, h.total
    fw.mock('player_playtime_and_length', times)
    fw.mock('player_seek_time', lambda sec, *_: h.seeks.append(sec) or 1)
    return h


@pytest.mark.parametrize('key, sec, total, to', [
    (1, 600, 3600, 630), (1, 3590, 3600, 3599), (1, 3599, 3600, 3599), (1, 600, -1, 630), (0, 600, 3600, 585), (0, 5, 3600, 0)])
def test_a_podcasts_next_and_previous_skip_within_it(podcast, key, sec, total, to):
    podcast.sec, podcast.total = sec, total
    assert podcast.change(key) == 0 and podcast.seeks == [to] and podcast.changes() == [] and not podcast.armed(key)


@pytest.mark.parametrize('sec, to', [(600, 585), (5, 0)])  # past stock's 10 s and under it
def test_a_podcasts_previous_never_reaches_stocks_restart(fw, podcast, sec, to):
    podcast.sec = sec
    assert fw.fn('ringnav_seek_start', C.c_int)() == 1 and podcast.seeks == [to]
    assert not fw.calls('stock_seek_start_trampoline') and not podcast.armed(0)


def test_a_stopped_podcast_changes(podcast):
    podcast.sec = -1
    podcast.change(1)
    assert podcast.seeks == [] and podcast.changes() == [1]


def test_stocks_skip_past_an_unplayable_podcast_changes(podcast, stock_call):
    stock_call(UNPLAYABLE_NEXT_RET, 'ringnav_change', C.c_int, C.c_int)(1)
    assert podcast.seeks == [] and podcast.changes() == [1]


def test_a_url_queues_next_changes(mcl, podcast):
    mcl.type = 0xf1
    podcast.change(1)
    assert podcast.seeks == [] and podcast.changes() == [1]


@pytest.mark.parametrize('path', [b'/mnt/mmc/Audiobooks/Book/1.mp3', b'/mnt/mmc/Music/1.mp3', b'/mnt/mmc/PodcastsOld/1.mp3'])
def test_only_the_podcasts_folder_skips(fw, mcl, scratch, player, path):
    fw.mock('tk_str_start_with', lambda s, p, *_: C.string_at(s).startswith(C.string_at(p)))
    player.load([player.song(path), player.song(path + b'2')], 0)
    h = Held(fw, mcl, scratch)
    fw.mock('player_seek_time', lambda *_: pytest.fail('seeked'))
    h.change(1)
    assert h.changes() == [1]


def test_a_users_seek_stamps_before_stock(fw, mcl, press):
    mcl.type = LIBRARY
    fw.mock('stock_seek_time_trampoline', lambda sec, *_: press.value + sec)
    assert fw.fn('ringnav_seek_time', C.c_int, C.c_int)(30) == 5031


# A pick of the file playing, holding its place: the same row starts nothing; another list's goes back to it.
@pytest.fixture
def keeps(fw, mcl, scratch, player):
    keeps = Held(fw, mcl, scratch, player.load([player.song(b'/m/%d.m4b' % i) for i in range(3)], 1))
    keeps.st('rs_key').value = 0x1234
    return keeps


def player_start(fw):
    return fw.fn('ringnav_player_start', C.c_int, C.c_void_p, C.c_int, C.c_int, C.c_int)


def test_the_playing_rows_pick_from_its_own_list_starts_nothing(fw, keeps, player):
    assert player_start(fw)(player.handle, 1, LIBRARY, 0) == 1
    assert not fw.calls('stock_player_start_trampoline') and not fw.calls('navigator_switch_to_with_context')
    assert keeps.st('rs_go').value == 0


@pytest.mark.parametrize('rows, at, kind', [([1, 0, 2], 0, LIBRARY), ([0, 1], 1, LIBRARY), ([0, 1, 2], 1, FOLDER)])
def test_the_playing_file_from_another_list_goes_back_to_its_place(fw, keeps, player, rows, at, kind):
    other = player.deques.new([keeps.rows[i] for i in rows])  # another row, another size or another class
    player_start(fw)(other, at, kind, 0)
    assert [a[:3] for _, a in fw.calls('stock_player_start_trampoline')] == [(other, at, kind)]
    assert (keeps.st('rs_go').value, keeps.st('rs_go_key').value) == (600, 0x1234)


@pytest.mark.parametrize('case', ['another file', 'another cue track', 'stopped', 'dlna', 'natural', 'grouping', 'no place',
                                  'past the list'])
def test_a_pick_that_keeps_nothing_is_stocks(fw, keeps, player, case):
    at, q = {'another file': 2, 'past the list': 3}.get(case, 1), player.handle
    if case == 'another cue track':  # one image's tracks: the same file, another start
        player.deques[player.handle][1] = player.song(b'/m/1.m4b', cue=(60, 120))
        q = player.deques.new([keeps.rows[0], player.song(b'/m/1.m4b', cue=(0, 60)), keeps.rows[2]])
    keeps.status = 1 if case == 'stopped' else 2
    fw.var('press_natural', C.c_int).value = case == 'natural'  # an app's .play
    player.s.grouping = case == 'grouping'  # Shuffle Albums' own load
    keeps.st('rs_long').value = case != 'no place'
    player_start(fw)(q, at, 2 if case == 'dlna' else LIBRARY, 0)
    assert len(fw.calls('stock_player_start_trampoline')) == 1 and keeps.st('rs_go').value == 0


# Calls from stock's own sites, which the C tells by its return address.
VIEW_QUEUE_RET, UNPLAYABLE_NEXT_RET, SPEED_RECONNECT_RET = 0x53e818, 0x4f5564, 0x521b0c
PAGE_PICK_RET, ALBUM_PLAY_RET, ALBUMINFO_PLAY_RET = 0x542034, 0x4a9930, 0x4ac178


@pytest.fixture
def stock_call(fw):
    """A firmware function as called from one of stock's sites: x86-64 whose call returns to ret, so
    __builtin_return_address(0) reads ret, as on the Q2. Its bytes go back after the test."""
    saved = []

    def call(ret, name, restype, *argtypes):
        start = ret - 16
        claim(start)
        saved.append((start, C.string_at(start, 21)))
        target = C.cast(getattr(fw.lib, name), C.c_void_p).value
        # sub rsp, 8; mov rax, target; call rax; add rsp, 8; ret: the callee's stack aligned as the ABI's
        code = bytes.fromhex('4883ec08 48b8') + struct.pack('<Q', target) + bytes.fromhex('ffd0 4883c408 c3')
        C.memmove(start, code, len(code))
        return C.CFUNCTYPE(restype, *argtypes)(start)
    yield call
    for start, data in reversed(saved):
        C.memmove(start, data, len(data))


def now_playing(fw):
    return [C.string_at(a[0]) for _, a in fw.calls('navigator_switch_to_with_context')]


@pytest.mark.parametrize('ret, status, opens, plays', [
    (ALBUM_PLAY_RET, 2, True, False), (ALBUMINFO_PLAY_RET, 3, True, True),  # the album pages stay: Now Playing opens
    (PAGE_PICK_RET, 3, False, True), (PAGE_PICK_RET, 2, False, False),     # Now Playing opens itself
])
def test_a_pick_of_the_playing_file_from_a_page_shows_it_playing(fw, keeps, player, stock_call, ret, status, opens, plays):
    keeps.status = status  # 3 paused: a pick means play this
    start = stock_call(ret, 'ringnav_player_start', C.c_int, C.c_void_p, C.c_int, C.c_int, C.c_int)
    assert start(player.handle, 1, LIBRARY, 0) == 1 and not fw.calls('stock_player_start_trampoline')
    assert now_playing(fw) == ([b'playing_page'] if opens else []) and len(fw.calls('player_play_pause')) == plays


@pytest.mark.parametrize('ret, opens', [(ALBUM_PLAY_RET, True), (ALBUMINFO_PLAY_RET, False), (PAGE_PICK_RET, False)])
def test_an_albums_play_all_opens_now_playing_after_its_start(fw, keeps, player, stock_call, ret, opens):
    """An album page's Play All starts the album, then opens Now Playing, as a song's row does; Songs' Play All stays."""
    album = player.deques.new([player.song(b'/m/a%d.flac' % i) for i in range(2)])
    start = stock_call(ret, 'ringnav_player_start', C.c_int, C.c_void_p, C.c_int, C.c_int, C.c_int)
    fw.mock('stock_player_start_trampoline', lambda *_: 4)
    assert start(album, 0, LIBRARY, 2) == 4
    assert [a[:3] for _, a in fw.calls('stock_player_start_trampoline')] == [(album, 0, LIBRARY)]
    assert now_playing(fw) == ([b'playing_page'] if opens else [])


@pytest.mark.parametrize('site, at, kept', [
    ('view queue', 1, True), ('view queue', 2, False),
    ('elsewhere', 1, False),  # the queue's delete, a DLNA or URL play: stock's start, even on the playing row
])
def test_view_queues_row_of_the_playing_track_opens_now_playing(fw, keeps, player, stock_call, site, at, kept):
    keeps.status = 3
    if site == 'view queue':
        start = stock_call(VIEW_QUEUE_RET, 'ringnav_start_queue', C.c_int, C.c_int)
    else:
        start = fw.fn('ringnav_start_queue', C.c_int, C.c_int)
    fw.mock('stock_start_queue_trampoline', lambda *_: 9)
    assert start(at) == (1 if kept else 9)
    assert [a[0] for _, a in fw.calls('stock_start_queue_trampoline')] == ([] if kept else [at])
    assert now_playing(fw) == ([b'playing_page'] if kept else []) and len(fw.calls('player_play_pause')) == kept


@pytest.mark.parametrize('eq, chained', [(0, 0), (1, 1)])
def test_hciplayers_reconnect_reapplies_the_mode_and_keeps_advanced_play(fw, player, stock_call, eq, chained):
    player.load(player.albums(3))
    assert player.set(0, 1) == 1
    fw.var('peq_chained', C.c_int).value = 1
    fw.var('g_equalizer_flag', C.c_ubyte).value = eq
    fw.mock('stock_mode_trampoline', lambda mode, *_: 40 + mode)
    reconnect = stock_call(O['INITCONFIG_MODE_RET'], 'ringnav_mode', C.c_int, C.c_int)
    assert reconnect(0) == 40 and player.s.active == 1
    assert fw.var('peq_chained', C.c_int).value == chained  # a new hciplayer has no filter: attached again
    fw.fn('ringnav_mode', C.c_int, C.c_int)(0)  # the same mode chosen
    assert player.s.active == 0


def test_stocks_skip_past_an_unplayable_file_neither_asks_nor_stamps(fw, held, press, stock_call):
    skip = stock_call(UNPLAYABLE_NEXT_RET, 'ringnav_change', C.c_int, C.c_int)
    skip(1)
    assert held.changes() == [1] and not held.armed(1) and press.value == 0
    assert fw.var('press_natural', C.c_int).value == 0
    held.change(1)  # the same Next pressed asks
    assert held.changes() == [1] and held.armed(1)


@pytest.mark.parametrize('how', ['reconnect', 'out of range'])
def test_a_speed_nobody_chose_reapplies_the_folders_saved_one(saved, fw, stock_call, how):
    saved.load([saved.song(b'/books/a/1.m4b')], 0)
    speed_files(saved, b'/books/a/', 2)
    files = dict(saved.disk.files)
    fw.mock('stock_speed_trampoline', lambda mode, *_: 30 + mode)
    if how == 'reconnect':
        assert stock_call(SPEED_RECONNECT_RET, 'ringnav_speed', C.c_int, C.c_int)(1) == 32
    else:
        assert fw.fn('ringnav_speed', C.c_int, C.c_int)(4) == 32
    assert fw.var('g_playspeed_mode', C.c_ubyte).value == 2 and saved.disk.files == files  # nothing saved


def test_a_tracks_start_sends_its_folders_speed(saved, fw):
    saved.load([saved.song(b'/books/a/1.m4b'), saved.song(b'/books/b/1.m4b')], 0)
    speed_files(saved, b'/books/a/', 3)
    start = fw.fn('playback_track_speed', None)
    start()
    saved.mcl.pos = 1
    start()
    assert [a[0] for _, a in fw.calls('stock_speed_trampoline')] == [3, 0]  # the decoder keeps the last otherwise
