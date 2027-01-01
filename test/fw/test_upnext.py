"""upnext.c on its device path: View Queue's rows over a shuffled queue as playback.c orders it (the played,
the playing one marked, then the next), Now Playing's count in that order, a row's tap, a Play/Pause hold's
move, the page following the playing track, a queue changed under the page, and the Shuffle button's count and list."""
import ctypes as C
import itertools
import mmap
import struct

import pytest

from conftest import O, Deques, key_event, libc

PAGE = 0x7000
EVT_CLICK, EVT_DESTROY, SEL, COUNT = O['EVT_CLICK'], O['EVT_DESTROY'], b'_ringnav_index', b'_ringnav_count'
MAP_32BIT = 0x40
NAMES = [b'%02d Song.flac' % k for k in range(8)]
MARK = '\u25b6 '  # the playing row's, before its title


class Low:
    """Memory under 4 GB for the queue's records, laid out as the Q2's: a pointer there is a 4-byte cell, and P()
    here reads 8, so a field reads whole only with an empty cell after it. A record keeps its file name (REC_NAME;
    REC_PATH's cell after it stays empty, so track_name shows the name, as for an untagged file) and its artist."""
    def __init__(self, size=1 << 16):
        self.base = libc.mmap(None, size, 3, mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS | MAP_32BIT, -1, 0)
        assert self.base and self.base + size < 1 << 32
        self.at, self.size = self.base, size

    def take(self, data):
        p = self.at
        C.memmove(p, data, len(data))
        self.at += len(data) + 15 & ~15
        assert self.at <= self.base + self.size
        return p

    def record(self, name, artist=None, cue=0):
        rec = bytearray(0x60)
        struct.pack_into('<I', rec, O['REC_NAME'], self.take(name + b'\0'))
        if artist is not None:
            struct.pack_into('<I', rec, O['REC_ARTIST'], self.take(artist + b'\0'))
        struct.pack_into('<ii', rec, O['REC_TYPE'], 8, 0)
        struct.pack_into('<ii', rec, O['REC_CUE_START'], cue, cue + 60)  # a queue's identity is in these too
        return self.take(bytes(rec))

    def close(self):
        libc.munmap.argtypes = [C.c_void_p, C.c_size_t]
        libc.munmap(self.base, self.size)


@pytest.fixture
def low():
    memory = Low()
    yield memory
    memory.close()


class Queue:
    """The playing queue in stock's deque, its player's globals, and Advanced Play's Shuffle Songs over it
    (playback.c). The odd tracks' artists go in after the order is drawn: its album grouping reads REC_ALBUM's cell
    with the artist's as its high half here."""
    def __init__(self, fw, mcl, low, names=NAMES, pos=2, seed=0x2545f491):
        self.fw, self.mcl, self.low, self.deques = fw, mcl, low, Deques(fw)
        self.records = [low.record(n, cue=k) for k, n in enumerate(names)]
        self.handle = self.deques.new(self.records)
        fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = self.handle  # a 32-bit pointer's cell, as on the Q2
        mcl.pos = pos
        fw.var('playback__rng', C.c_uint).value = seed
        assert fw.fn('playback_set', C.c_int, C.c_int, C.c_int)(0, 1) == 1
        for k in range(1, len(names), 2):
            C.c_uint.from_address(self.records[k] + O['REC_ARTIST']).value = low.take(b'Artist %d\0' % k)

    def name(self, at):
        return C.string_at(C.c_uint.from_address(self.deques[self.handle][at] + O['REC_NAME']).value).decode()

    def played(self, n):
        """The tracks the next n natural changes play, by name."""
        out = []
        for _ in range(n):
            assert self.fw.fn('ringnav_next', C.c_int, C.c_int)(1) >= 0
            out.append(self.name(self.mcl.pos))
        return out

    def back(self):
        """Previous: the track it plays, by name."""
        self.fw.fn('ringnav_prev', C.c_int)()
        return self.name(self.mcl.pos)

    def count(self):
        """Now Playing's and the lock screen's X of its "X of N"."""
        return self.fw.fn('playback_place', C.c_uint, C.c_uint)(self.mcl.pos) + 1


class Page:
    """Up Next's page on stubs: its labels by parent, their texts, the list's rows, the timers and the toasts."""
    def __init__(self, fw):
        self.fw, self.texts, self.children, self.items, self.timers, self.toasts = fw, {}, {}, [], [], []
        self.props = {}
        self.view = C.create_string_buffer(0x400)  # ringnav_select reads the list's fields
        self.labels = []
        fw.mock('window_create', lambda *_: PAGE)
        fw.mock('scroll_view_create', lambda *_: self.items.clear() or C.addressof(self.view))
        ids = itertools.count(0x7100)
        fw.mock('list_item_create', lambda *_: self.items.append(next(ids)) or self.items[-1])
        fw.mock('hscroll_label_create', self.label)
        fw.mock('widget_set_text_utf8', lambda w, s, *_: self.texts.__setitem__(w, C.string_at(s).decode()))
        fw.mock('widget_get_text_utf8', self.get_text)
        fw.mock('widget_get_child', lambda w, i, *_: (self.children.get(w, []) + [0] * (i + 1))[i])
        fw.mock('widget_destroy_children', lambda w, *_: self.children.pop(w, None) and 0)
        fw.mock('widget_get_prop_int', self.prop)
        fw.mock('widget_set_prop_int', lambda w, key, v, *_: self.props.__setitem__((w, C.string_at(key)), C.c_int(v).value))
        fw.mock('timer_add', lambda fn, ctx, ms, *_: self.timers.append(fn) or len(self.timers))
        fw.mock('navigator_to_with_context', lambda page, info, *_: self.toasts.append(C.string_at(info + 8).decode()))

    def label(self, parent, *_):
        self.labels.append(C.create_string_buffer(0x400))
        p = C.addressof(self.labels[-1])
        self.children.setdefault(parent, []).append(p)
        return p

    def get_text(self, w, out, size, *_):
        data = self.texts.get(w, '').encode()[:size - 1] + b'\0'
        C.memmove(out, data, len(data))
        return 0

    def prop(self, w, key, default, *_):
        name = C.string_at(key)
        return 290 if name == b'h' else self.props.get((w, name), C.c_int(default).value)

    def open(self):
        self.fw.fn('up_next', None)()

    def close(self):
        """The page destroyed: the destroy handler page_open hooked on it, upnext.c's own close."""
        *_, (fn, ctx) = [(a[2], a[3]) for _, a in self.fw.calls('widget_on') if a[0] == PAGE and a[1] == EVT_DESTROY]
        assert C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, None) == 0

    @property
    def rows(self):
        """Each row's caption and detail."""
        return [tuple(self.texts.get(label) for label in self.children.get(item, [])) for item in self.items]

    @property
    def captions(self):
        return [row[0] for row in self.rows]

    @property
    def names(self):
        """The rows' titles without the playing one's mark; and that row."""
        return [c.removeprefix(MARK) for c in self.captions]

    @property
    def playing(self):
        return [k for k, c in enumerate(self.captions) if c.startswith(MARK)]

    @property
    def said(self):
        """What the page's own labels say (its title, or an empty list's message)."""
        return [self.texts.get(label) for label in self.children.get(PAGE, [])]

    def tap(self, row):
        (fn, ctx), = [(a[2], a[3]) for _, a in self.fw.calls('widget_on') if a[0] == self.items[row] and a[1] == EVT_CLICK]
        return C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(fn)(ctx, None)

    def un_hold(self, top=PAGE):
        """navigation.c's ringnav_keylong handing a Play/Pause hold to Up Next, top the page on top: 1 when taken."""
        return self.fw.fn('un_hold', C.c_int, C.c_void_p)(top)

    def run(self):
        """The timer last added, run from the next loop pass."""
        return C.CFUNCTYPE(C.c_int, C.c_void_p)(self.timers[-1])(None)

    def follow(self):
        """A UI pass's look at the playing track (playback_poll's up_next_poll)."""
        self.fw.fn('up_next_poll', None)()

    def hold(self, row):
        """Play/Pause held on a row, and the move it defers, run from the next loop pass."""
        self.props[C.addressof(self.view), SEL] = row
        before = len(self.timers)
        assert self.un_hold() == 1 and len(self.timers) == before + 1
        return self.run()

    def selected(self):
        """The list's selected row and its row count, as ringnav_select left them."""
        return self.props.get((C.addressof(self.view), SEL)), self.props.get((C.addressof(self.view), COUNT))


@pytest.fixture
def up(fw, mcl, low):
    queue = Queue(fw, mcl, low)
    return queue, Page(fw)


def test_view_queue_lists_the_played_the_playing_marked_and_selected_then_the_next(fw, up):
    queue, page = up
    first = queue.name(queue.mcl.pos)
    played = queue.played(3)
    page.open()
    assert 'View Queue' in page.said and len(page.rows) == len(NAMES)
    assert page.captions[:4] == [first, *played[:2], MARK + played[2]] and page.selected() == (3, len(NAMES))
    assert all(row[1] == ('Artist %d' % int(name[:2]) if int(name[:2]) % 2 else '')  # '' untagged
               for row, name in zip(page.rows, page.names))
    assert queue.count() == 4  # "4 of 8": the playing row's place
    assert page.names[4:] == queue.played(4)  # then the rows below, in order


def test_a_shuffle_counts_from_1_in_the_order_it_plays(fw, up):
    queue, _ = up
    assert queue.count() == 1  # the playing track starts the order
    for k in range(2, len(NAMES) + 1):
        queue.played(1)
        assert queue.count() == k


def test_previous_plays_the_row_above_the_playing_one_and_next_the_row_below(fw, up):
    queue, page = up
    queue.played(3)
    page.open()
    names = page.names
    assert queue.back() == names[2] and queue.count() == 3
    assert queue.played(2) == names[3:5] and queue.count() == 5


@pytest.mark.parametrize('already_open', [False, True])
def test_an_edit_keeps_the_played_rows_in_the_order_they_played(fw, up, low, already_open):
    queue, page = up
    first = queue.name(queue.mcl.pos)
    played = queue.played(3)
    if already_open:
        page.open()
    C.c_uint64.from_address(O['MCL_POOL']).value = queue.deques.new()  # stock's shuffle pool, which follows too
    add = queue.deques.new([low.record(b'New.flac', cue=50)])
    fw.fn('playback_queue_insert', C.c_uint, C.c_void_p, C.c_void_p, C.c_int)(queue.handle, add, 0)  # Add to Queue
    if already_open:
        page.follow()
    else:
        page.open()
    assert page.captions[:4] == [first, *played[:2], MARK + played[2]] and 'New.flac' in page.names[4:]
    assert queue.count() == 4 and queue.played(len(NAMES) - 3) == page.names[4:]


def test_an_apps_play_next_updates_the_open_list_once(fw, up):
    queue, page = up
    page.open()
    before = page.names
    at = NAMES.index(before[-1].encode())
    assert fw.fn('playback_move', C.c_int, C.c_uint)(at) == at
    page.follow()
    assert page.names == [before[0], before[-1], *before[1:-1]] and page.selected() == (0, len(before))
    page.follow()
    assert len(fw.calls('scroll_view_create')) == 2 and queue.played(1) == [before[-1]]


def test_a_song_repeat_song_played_again_lists_once(fw, up):
    queue, page = up
    first = queue.name(queue.mcl.pos)
    assert fw.fn('playback_set', C.c_int, C.c_int, C.c_int)(1, 3) == 1  # Repeat Song
    assert queue.played(2) == [first, first]  # its own replays
    assert fw.fn('ringnav_next', C.c_int, C.c_int)(0) >= 0  # Next moves on
    page.open()
    assert page.captions == [first, MARK + queue.name(queue.mcl.pos)]  # nothing after it plays by itself


def test_repeat_all_s_next_round_counts_from_1_again(fw, up):
    queue, _ = up
    assert fw.fn('playback_set', C.c_int, C.c_int, C.c_int)(1, 5) == 1  # Repeat All
    queue.played(len(NAMES) - 1)
    assert queue.count() == len(NAMES)
    queue.played(1)
    assert queue.count() == 1


def test_repeat_all_counts_back_with_previous_and_into_the_round_before(fw, up):
    queue, _ = up
    assert fw.fn('playback_set', C.c_int, C.c_int, C.c_int)(1, 5) == 1  # Repeat All
    queue.played(3)
    counted = []
    for step in 'back', 'back', 'on':
        queue.back() if step == 'back' else queue.played(1)
        counted.append(queue.count())
    assert counted == [3, 2, 3]
    queue.played(len(NAMES) - 2)  # the rest of the round and the next one's first
    assert queue.count() == 1
    queue.back()
    assert queue.count() == len(NAMES)
    queue.played(1)
    assert queue.count() == 1


def test_view_queue_takes_500_rows_around_the_playing_one_of_a_longer_queue(fw, mcl):
    low = Low(1 << 18)
    queue, page = Queue(fw, mcl, low, names=[b'%03d Song.flac' % k for k in range(600)]), Page(fw)
    played = queue.played(300)
    page.open()
    assert len(page.rows) == 500 and page.playing == [250] and page.selected() == (250, 500)
    assert page.names[:251] == played[-251:]  # the last 250 before it, oldest first
    assert page.names[251:] == queue.played(249)
    low.close()


def test_a_tapped_row_plays_its_own_track_and_the_page_closes(fw, up):
    queue, page = up
    page.open()
    name = page.names[3]
    assert page.tap(3) == 0
    (at, *_), = [a for _, a in fw.calls('player_start_queue')]
    assert queue.name(at) == name and fw.calls('navigator_back')


def test_a_tap_after_the_queue_changed_neither_starts_nor_reorders_a_track(fw, up, low):
    queue, page = up
    queue.played(3)
    page.open()
    names = page.names
    at = NAMES.index(names[1].encode())  # a played row would move to the front of Play Next
    queue.deques[queue.handle][at] = low.record(b'Other.flac', cue=99)
    page.follow()  # same queue size and playing position
    assert page.tap(1) == 0
    assert not fw.calls('player_start_queue') and page.toasts == ['Queue changed']
    assert fw.calls('navigator_back') and queue.played(1) == [names[4]]


def test_a_tapped_played_row_plays_again_and_the_next_rows_still_follow(fw, up):
    queue, page = up
    queue.played(3)
    page.open()
    names = page.names
    assert page.tap(1) == 0
    (at, *_), = [a for _, a in fw.calls('player_start_queue')]
    assert queue.name(at) == names[1]
    assert fw.fn('playback_successor', C.c_int, C.c_int)(0) == at  # player_start_queue's hook commits it next
    fw.fn('ringnav_start_queue', C.c_int, C.c_int)(at)
    queue.mcl.pos = at  # stock's start (mclSetPlayPos)
    assert queue.played(4) == names[4:]


def test_a_hold_makes_its_row_s_track_play_next_and_takes_the_rows_again_with_it_after_the_playing_one(fw, up):
    queue, page = up
    page.open()
    before = page.names
    assert page.hold(5) == 0
    assert page.names == before[:1] + [before[5]] + before[1:5] + before[6:] and page.selected() == (1, len(before))
    assert page.toasts == [] and queue.played(2) == [before[5], before[1]]  # the order then plays it


def test_a_hold_on_a_played_row_plays_it_next(fw, up):
    queue, page = up
    queue.played(3)
    page.open()
    names = page.names
    page.hold(1)
    assert page.toasts == [] and page.selected() == (4, len(page.rows)) and page.names[4] == names[1]
    assert queue.played(2) == [names[1], names[4]]


def test_a_hold_on_a_played_row_plays_it_next_though_no_row_follows_the_playing_one(fw, up):
    queue, page = up
    queue.played(len(NAMES) - 1)  # all played, Repeat Off: the playing row is the last
    page.open()
    names = page.names
    assert page.playing == [len(NAMES) - 1] and len(names) == len(NAMES)
    page.hold(1)
    assert page.toasts == [] and page.names == [*names, names[1]] and page.selected() == (len(NAMES), len(NAMES) + 1)
    assert queue.played(1) == [names[1]]


@pytest.mark.parametrize('row', [0, 1])  # the playing row, the one already next
def test_a_hold_on_the_playing_row_or_the_next_keeps_the_order(fw, up, row):
    queue, page = up
    page.open()
    before = page.captions
    page.hold(row)
    assert page.captions == before and page.toasts == [] and page.selected() == (row, len(before))
    assert queue.played(len(before) - 1) == page.names[1:]


def test_a_hold_after_the_queue_changed_under_the_page_says_so_and_moves_nothing(fw, up, low):
    queue, page = up
    page.open()
    before = page.names
    last = NAMES.index(before[-1].encode())
    queue.deques[queue.handle][last] = low.record(b'Other.flac', cue=99)  # the queue replaced under the page
    page.hold(3)
    assert page.toasts == ['Queue changed'] and page.selected()[0] == 0  # the playing row
    assert queue.played(1) == [before[1]]  # not the held row's


def test_a_hold_on_a_row_no_longer_listed_says_the_queue_changed(fw, up, low):
    queue, page = up
    page.open()
    before = page.names
    page.props[C.addressof(page.view), SEL] = len(before)  # a row past the snapshot's
    assert page.un_hold() == 1 and page.run() == 0 and page.toasts == []  # out of range: nothing
    page.props[C.addressof(page.view), SEL] = 3
    assert page.un_hold() == 1
    queue.deques[queue.handle].append(low.record(b'Late.flac', cue=77))  # stock's own add: the order follows it
    fw.fn('playback_poll', None)()
    assert page.names == before  # defer the refresh until the hold checks its snapshot
    assert page.run() == 0 and page.toasts == ['Queue changed'] and 'Late.flac' in page.names


def test_a_hold_on_a_row_the_window_drops_before_the_move_says_the_queue_changed(fw, mcl):
    low = Low(1 << 18)
    queue, page = Queue(fw, mcl, low, names=[b'%03d Song.flac' % k for k in range(600)]), Page(fw)
    queue.played(300)
    page.open()  # 250 played rows: the next change drops the oldest, row 0
    held, after_next = page.names[0], page.names[252]
    page.props[C.addressof(page.view), SEL] = 0
    assert page.un_hold() == 1
    queue.played(1)  # the song changes in the pass before the move
    page.follow()
    assert page.run() == 0 and page.toasts == ['Queue changed']  # the same queue, the track no longer listed
    assert held not in page.names and page.selected() == (250, 500) and queue.played(1) == [after_next]
    low.close()


def test_play_pause_held_on_a_row_moves_it_and_plays_or_pauses_nothing(fw, up):
    """docs/internals.md, un_hold: the button's own hold (ringnav_keylong) on the shuffle's list is Play Next."""
    queue, page = up
    page.open()
    before = page.names
    page.props[C.addressof(page.view), SEL] = 5
    fw.mock('window_manager_get_top_window', lambda *_: PAGE)
    held = fw.fn('ringnav_keylong', C.c_int, C.c_void_p, C.c_void_p)
    assert held(None, key_event(O['KEY_PLAY'])) == 11 and page.run() == 0  # RET_STOP
    assert queue.played(1) == [before[5]] and not fw.calls('stock_keylong_trampoline')


def test_the_page_follows_the_playing_track(fw, up):
    queue, page = up
    page.open()
    names, made = page.names, len(fw.calls('scroll_view_create'))
    page.follow()
    assert len(fw.calls('scroll_view_create')) == made  # nothing changed: the rows stay
    queue.played(1)
    page.follow()
    assert page.names == names and page.playing == [1] and page.selected() == (1, len(names))
    page.props[C.addressof(page.view), SEL] = 5  # the wheel moved off it: the selection stays there
    queue.played(1)
    page.follow()
    assert page.playing == [2] and page.selected() == (5, len(names))
    page.close()
    made = len(fw.calls('scroll_view_create'))
    queue.played(1)
    page.follow()
    assert len(fw.calls('scroll_view_create')) == made  # the page gone: nothing taken


def test_an_apps_remove_leaves_a_selection_past_the_new_end_on_the_last_row(fw, up):
    _, page = up
    page.open()
    last = page.names[-1]
    page.props[C.addressof(page.view), SEL] = len(NAMES) - 1  # the wheel at the end
    assert fw.fn('playback_queue_remove', C.c_int, C.c_uint)(NAMES.index(last.encode())) == 1
    page.follow()
    assert len(page.rows) == len(NAMES) - 1 and last not in page.names
    assert page.selected() == (len(NAMES) - 2, len(NAMES) - 1)


def test_a_hold_up_next_doesn_t_take_stays_stock_s_and_moves_nothing(fw, up):
    """Another page on top, no row selected, or no timer for the move: un_hold leaves the hold to stock."""
    queue, page = up
    page.open()
    before, timers = page.names, len(page.timers)
    page.props[C.addressof(page.view), SEL] = 4
    assert page.un_hold(0x7f00) == 0 and page.un_hold(None) == 0  # another page on top, or none
    del page.props[C.addressof(page.view), SEL]
    assert page.un_hold() == 0  # Up Next on top, no row selected
    page.props[C.addressof(page.view), SEL] = 4
    fw.mock('timer_add', lambda *_: 0)
    assert page.un_hold() == 0  # nowhere to defer the move to
    assert len(page.timers) == timers and page.toasts == [] and queue.played(len(before) - 1) == before[1:]


def test_a_hold_moves_its_own_track_though_the_song_changes_before_the_move(fw, mcl):
    low = Low(1 << 18)
    queue, page = Queue(fw, mcl, low, names=[b'%03d Song.flac' % k for k in range(600)]), Page(fw)
    queue.played(300)
    page.open()  # 250 played rows: at each change the oldest goes, and every row moves up one
    held = page.names[260]
    page.props[C.addressof(page.view), SEL] = 260
    assert page.un_hold() == 1
    queue.played(1)  # the song changes in the pass before the move
    page.follow()  # that pass's look keeps the rows the hold was on
    page.run()
    assert page.toasts == [] and queue.played(1) == [held]
    low.close()


@pytest.mark.parametrize('reopen', [False, True])
def test_a_hold_whose_page_closed_before_the_next_pass_moves_nothing(fw, up, reopen):
    queue, page = up
    page.open()
    before = page.names
    page.props[C.addressof(page.view), SEL] = 4
    assert page.un_hold() == 1
    timer = len(page.timers)
    page.close()
    if reopen:
        page.open()
    page.run()
    assert page.toasts == [] and queue.played(len(before) - 1) == before[1:]
    assert any(a[0] == timer for _, a in fw.calls('timer_remove'))


def test_a_song_alone_lists_itself_and_no_song_says_nothing_to_play_next(fw, mcl, low):
    queue = Queue(fw, mcl, low, names=NAMES[:1], pos=0)
    page = Page(fw)
    page.open()
    assert page.captions == [MARK + '00 Song.flac'] and page.selected() == (0, 1)
    page.close()
    mcl.pos = 1  # past the queue: nothing playing
    page.open()
    assert page.rows == [] and 'Nothing to play next' in page.said


def test_a_closed_page_lets_view_queue_open_a_new_one(fw, up):
    _, page = up
    page.open()
    page.open()  # one at a time
    assert len(fw.calls('window_create')) == 1
    page.close()
    page.open()
    assert len(fw.calls('window_create')) == 2 and len(page.rows) == len(NAMES)


class Peek(C.Structure):  # playback.c's peek: stock Shuffle's next, drawn ahead and held
    _fields_ = [('at', C.c_uint), ('index', C.c_uint), ('size', C.c_uint), ('loads', C.c_uint),
                ('now', C.c_void_p), ('next', C.c_void_p)]


def stock(fw, mcl, low, n=8, pos=2):
    """The Shuffle button's play: a library queue under stock Shuffle (MCL_MODE 2), advanced play off, its pool
    (stock's unplayed indices, each a pointer to an int) all but the playing one, and a look that finds it on:
    the playing song is 1. The deques and the pool."""
    deques = Deques(fw)
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = deques.new([low.record(m, cue=k) for k, m in enumerate(NAMES[:n])])
    mcl.pos, mcl.mode, mcl.type = pos, 2, 0xf001
    cells = low.take(struct.pack('<%di' % n, *range(n)))
    pool = deques.new([cells + 4 * k for k in range(n) if k != pos])
    C.c_uint64.from_address(O['MCL_POOL']).value = pool
    fw.var('playback__rng', C.c_uint).value = 0x2545f491  # rand_below's state, as Queue seeds it
    fw.fn('playback_place', C.c_uint, C.c_uint)(pos)
    return deques, pool


def count(fw, mcl):
    return fw.fn('playback_place', C.c_uint, C.c_uint)(mcl.pos) + 1


def previous(fw, mcl, to):
    """Stock Shuffle's Previous as ringnav_prev leaves it: back_to the song it left + 1, back_at where it landed."""
    fw.var('playback__back_to', C.c_int).value = mcl.pos + 1
    fw.var('playback__back_at', C.c_int).value = to
    mcl.pos = to


def name(k):
    return NAMES[k].decode()


def test_the_shuffle_button_counts_songs_as_they_play(fw, mcl, low):
    stock(fw, mcl, low)
    assert count(fw, mcl) == 1  # the song playing as Shuffle goes on
    for k, pos in enumerate((6, 0, 4, 1, 7, 3, 5), 2):  # stock's draws
        mcl.pos = pos
        assert count(fw, mcl) == k
    mcl.pos = 2
    assert count(fw, mcl) == 1  # the 9th of 8: from 1 again
    mcl.pos = 6
    assert count(fw, mcl) == 2
    fw.var('playback_loads', C.c_uint).value += 1  # a list loads: a pick, a restart's restore, the next folder
    assert count(fw, mcl) == 1
    mcl.pos = 0
    assert count(fw, mcl) == 2
    mcl.mode = 3
    assert count(fw, mcl) == 1  # Repeat All: the queue index, 0 + 1
    mcl.mode, mcl.pos = 2, 4
    assert count(fw, mcl) == 1  # Shuffle on again: its song is 1
    mcl.type = 0xf1
    assert count(fw, mcl) == 5  # an online queue: its index, as before


def test_previous_under_the_shuffle_button_counts_back_one(fw, mcl, low):
    stock(fw, mcl, low)
    previous(fw, mcl, 7)  # from the first song counted: the song before Shuffle, in its place
    assert count(fw, mcl) == 1
    for k, pos in ((2, 6), (3, 0)):
        mcl.pos = pos
        assert count(fw, mcl) == k
    previous(fw, mcl, 6)
    assert count(fw, mcl) == 2
    previous(fw, mcl, 5)  # a second Previous in a row: stock's random song, in its place
    assert count(fw, mcl) == 2
    fw.var('playback__back_to', C.c_int).value = 0  # Next returns to the song Previous left (ringnav_shuffle)
    mcl.pos = 6
    assert count(fw, mcl) == 3


def test_a_pick_of_the_song_previous_landed_on_is_no_second_previous(fw, mcl, low):
    stock(fw, mcl, low)
    pick = fw.fn('ringnav_start_queue', C.c_int, C.c_int)
    mcl.pos = 6
    count(fw, mcl)
    previous(fw, mcl, 2)
    for k, pos in ((2, 6), (3, 2)):  # View Queue's rows
        pick(pos)
        mcl.pos = pos
        assert count(fw, mcl) == k
    assert played(fw) == [2, 6]


def test_play_next_s_song_picked_by_hand_is_not_played_again(fw, mcl, low):
    stock(fw, mcl, low)
    force, forced = fw.fn('queue_force', None, C.c_int), fw.fn('shuffle_forced', C.c_int)
    pick = fw.fn('ringnav_start_queue', C.c_int, C.c_int)
    force(3)
    pick(5)
    assert forced() == 3  # another song's pick leaves it next
    pick(3)
    assert forced() == -1


def played(fw, most=300):
    """View Queue's rows before the playing one under the Shuffle button: the songs counted before it, oldest first."""
    out = (C.c_uint * most)()
    return out[:fw.fn('playback_played', C.c_uint, C.POINTER(C.c_uint), C.c_uint)(out, most)]


def test_the_shuffle_button_counts_on_past_250_songs_and_keeps_the_last_250(fw, mcl, low):
    deques, _ = stock(fw, mcl, low, pos=0)
    deques[fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value].extend(
        low.record(b'%03d More.flac' % k, cue=k) for k in range(8, 300))
    for pos in range(260):  # the playing song is still 1
        mcl.pos = pos
        assert count(fw, mcl) == pos + 1
    assert played(fw) == list(range(10, 259)) and played(fw, 3) == [256, 257, 258]


def test_a_queue_whose_size_changes_under_the_shuffle_button_keeps_the_count_and_the_playing_song_alone(fw, mcl, low):
    deques, _ = stock(fw, mcl, low)
    for k, pos in ((2, 6), (3, 0)):
        mcl.pos = pos
        assert count(fw, mcl) == k
    del deques[fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value][7]  # stock's View Queue delete, of a later row
    assert count(fw, mcl) == 3 and played(fw) == []
    mcl.pos = 4
    assert count(fw, mcl) == 4 and played(fw) == [0]


def test_a_position_past_the_queue_is_no_song_to_count(fw, mcl, low):
    stock(fw, mcl, low)
    mcl.pos = 6
    assert count(fw, mcl) == 2
    mcl.pos = 8  # the queue's size
    assert count(fw, mcl) == 9 and played(fw) == []  # its index as it is, and nothing counted
    mcl.pos = 6
    assert count(fw, mcl) == 1  # from 1 again


def test_only_previous_from_the_song_last_counted_to_where_it_landed_counts_back(fw, mcl, low):
    back_to, back_at = fw.var('playback__back_to', C.c_int), fw.var('playback__back_at', C.c_int)
    stock(fw, mcl, low)
    mcl.pos = 6
    assert count(fw, mcl) == 2
    mcl.pos = 2  # a draw of the song before, not Previous back to it
    assert count(fw, mcl) == 3 and played(fw) == [2, 6]
    mcl.pos = 0
    previous(fw, mcl, 4)  # Previous from a song no pass counted: a song like any other
    assert count(fw, mcl) == 4
    back_to.value, back_at.value, mcl.pos = 4 + 1, 1, 3  # Previous from the counted song landed on 1: this is a later change
    assert count(fw, mcl) == 5


def test_play_next_landing_on_a_counted_song_s_index_moves_it_on_with_the_rest(fw, mcl, low):
    deques, _ = stock(fw, mcl, low)
    for k, pos in ((2, 1), (3, 0)):
        mcl.pos = pos
        assert count(fw, mcl) == k
    queue = fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value
    add = deques.new([low.record(b'New.flac', cue=50)])
    fw.fn('playback_queue_insert', C.c_uint, C.c_void_p, C.c_void_p, C.c_int)(queue, add, 1)  # lands at 1
    assert played(fw) == [3, 2] and count(fw, mcl) == 3


def test_the_shuffle_button_s_next_as_it_stands(fw, mcl, low, st):
    """playback_held: a Play Next first, then Previous's way back, only from where it landed and to a song the queue
    still has; none for a lone song, a position past the queue or advanced play, and no draw of its own."""
    deques, _ = stock(fw, mcl, low, pos=7)
    queue = deques[fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value]
    held, rng, active = fw.fn('playback_held', C.c_int), fw.var('playback__rng', C.c_uint), fw.var('playback__s', C.c_int)
    seed = rng.value
    assert held() == -1 and rng.value == seed  # nothing drawn yet, and it draws nothing
    previous(fw, mcl, 3)  # from the last song
    assert held() == 7
    for forced in (0, 2):  # queue_menu.c's Play Next
        st('qm_forced', C.c_uint).value = forced + 1
        st('qm_forced_hash', C.c_uint).value = fw.fn('rec_hash', C.c_uint, C.c_void_p)(queue[forced])
        assert held() == forced
    st('qm_forced', C.c_uint).value = 0
    active.value = 1  # advanced play's own order
    assert held() == -1
    active.value = 0
    mcl.pos = 5  # moved on from where Previous landed
    assert held() == -1
    del queue[5:]
    mcl.pos = 3
    assert held() == -1  # the song Previous left has gone
    mcl.pos = 1
    previous(fw, mcl, 5)  # past the queue
    assert held() == -1
    del queue[2:]
    mcl.pos = 0
    previous(fw, mcl, 1)
    assert held() == 0  # two songs: the other one
    del queue[1:]
    mcl.pos = 0
    previous(fw, mcl, 0)
    assert held() == -1  # a lone song has no next


@pytest.mark.parametrize('edit', ['remove', 'reload'])
def test_a_shuffle_draw_expires_when_the_queue_reuses_its_rows(fw, mcl, low, edit):
    deques, pool = stock(fw, mcl, low, pos=0)
    queue = deques[fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value]
    deques[pool][:] = deques[pool][:2]  # draw 1 or 2, with a song after either
    fw.fn('playback_poll', None)()
    held = fw.fn('playback_held', C.c_int)
    at = held()
    assert at in (1, 2)
    if edit == 'remove':
        fw.mock('fw_deque_pop_back', lambda q, *_: deques[q].pop() and 0)
        assert fw.fn('playback_queue_remove', C.c_int, C.c_uint)(at) == 1
    else:
        fw.var('playback_loads', C.c_uint).value += 1
        C.memmove(queue[at], queue[at + 1], O['REC_SIZE'])
    assert held() == -1 and fw.fn('playback_peek', C.c_int, C.c_uint)(0) == -1


@pytest.mark.parametrize('removed, want, duplicate', [(2, 4, False), (7, 5, False), (5, -1, False), (5, -1, True)])
def test_a_remove_keeps_the_shuffle_button_s_play_next_on_its_song(fw, mcl, low, removed, want, duplicate):
    deques, _ = stock(fw, mcl, low, pos=0)
    if duplicate:
        queue = deques[fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value]
        C.memmove(queue[6], queue[5], O['REC_SIZE'])
    fw.mock('fw_deque_pop_back', lambda q, *_: deques[q].pop() and 0)
    fw.fn('queue_force', None, C.c_int)(5)
    assert fw.fn('playback_queue_remove', C.c_int, C.c_uint)(removed) == 1
    assert fw.fn('shuffle_forced', C.c_int)() == fw.fn('playback_held', C.c_int)() == want


def test_up_next_under_the_shuffle_button_lists_the_counted_the_playing_and_the_next_and_switches_nothing(fw, mcl, low):
    deques, pool = stock(fw, mcl, low)
    page, poll = Page(fw), fw.fn('playback_poll', None)
    for pos in (6, 0):
        mcl.pos = pos
        poll()  # each pass counts the change and draws the next for Crossfade
    held = fw.var('playback__peek', Peek)
    state = lambda: (mcl.mode, fw.var('playback__s', C.c_int).value, list(deques[pool]),
                     C.string_at(C.addressof(held), C.sizeof(Peek)), fw.var('playback__rng', C.c_uint).value)
    before = state()
    page.open()
    assert page.captions == [name(2), name(6), MARK + name(0), name(held.index)] and page.selected() == (2, 4)
    poll()  # and a pass after it
    assert state() == before and before[:2] == (2, 0)  # 89ae80dd's revert: Shuffle, no advanced play, pool, draw
    mcl.pos = 4  # the next change: one pass counts it, draws its next, then takes the rows (P4's order)
    poll()
    assert held.at == 4 and page.captions[-2:] == [MARK + name(4), name(held.index)]


def test_the_shuffle_button_s_open_list_gains_the_next_once_a_pass_draws_it(fw, mcl, low):
    stock(fw, mcl, low)
    page = Page(fw)
    mcl.pos = 6
    page.open()
    assert page.captions == [name(2), MARK + name(6)]  # nothing drawn ahead yet
    fw.fn('playback_poll', None)()  # the pass draws it, the song and the queue as they were
    held = fw.var('playback__peek', Peek)
    assert page.captions == [name(2), MARK + name(6), name(held.index)] and page.selected() == (1, 3)


def test_the_shuffle_button_s_list_plays_a_row_as_stock_s_page_does_and_a_hold_moves_nothing(fw, mcl, low):
    stock(fw, mcl, low)
    page = Page(fw)
    mcl.pos = 6
    fw.fn('playback_poll', None)()
    page.open()
    assert page.names[:2] == [name(2), name(6)]
    page.props[C.addressof(page.view), SEL] = 0
    timers = len(page.timers)
    assert page.un_hold() == 1 and len(page.timers) == timers and page.toasts == []  # taken: nothing plays next
    assert page.tap(0) == 0
    (at, *_), = [a for _, a in fw.calls('player_start_queue')]
    assert at == 2 and mcl.mode == 2 and fw.fn('playback_option', C.c_int, C.c_int)(0) == 0


def test_the_shuffle_button_s_list_shows_previous_s_way_back_next_and_none_without_one(fw, mcl, low):
    deques, _ = stock(fw, mcl, low)
    page = Page(fw)
    mcl.pos = 6
    assert count(fw, mcl) == 2
    previous(fw, mcl, 2)
    page.open()
    assert page.captions == [MARK + name(2), name(6)]  # Next goes back to the song Previous left
    page.close()
    fw.var('playback__back_to', C.c_int).value = 0  # that Next taken
    C.c_uint64.from_address(O['MCL_POOL']).value = deques.new()  # under 2 in the pool: stock refills it at the change
    fw.fn('playback_poll', None)()  # so the pass draws nothing ahead
    page.open()
    assert page.captions == [MARK + name(2)]


def test_play_next_under_the_shuffle_button_keeps_the_counted_rows_and_the_count(fw, mcl, low):
    deques, _ = stock(fw, mcl, low)
    for k, pos in ((2, 6), (3, 0)):
        mcl.pos = pos
        assert count(fw, mcl) == k
    add = deques.new([low.record(b'New.flac', cue=50)])
    queue = fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value
    fw.fn('playback_queue_insert', C.c_uint, C.c_void_p, C.c_void_p, C.c_int)(queue, add, 1)  # lands at 1
    page = Page(fw)
    page.open()
    assert page.names[:3] == [name(2), name(6), name(0)] and count(fw, mcl) == 3
