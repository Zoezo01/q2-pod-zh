"""What bluetoothd's added handlers tell a car or a headset of the song and its place (docs/internals.md#bluetooth-track-information):
patch/btposition.c and patch/btitem.c, put into a stand-in daemon as tools/build.py puts them into stock's, and run on a MIPS."""
import gc
import shutil
import struct

import pytest

import build
from test_build import BLUETOOTHD_SHA, bluetooth_daemon, mips

LOAD = 0x7700000  # bluetoothd is loaded anywhere
STOCK = {0x37324: 'play_status', 0x351f0: 'send', 0x38c14: 'register', 0x36f38: 'attributes', 0x3ba14: 'elements', 0x3b90c: 'items'}  # V1.39's own functions
GOT = {0x13749c: 'timeout_add', 0x137604: 'source_remove', 0x1379d0: 'free', 0x137570: 'list_prepend', 0x1378a0: 'list_free'}
ITEM, DISCONNECT, SUBSCRIBE, TICK, CHANGE, ELEMENTS, ITEMS = 0x3bf74, 0x140000, 0x140100, 0x140500, 0x140900, 0x140d00, 0x140f00
SCRATCH = 0x2000000
STUBS, SESSION, PLAYER, LINK, CHANNEL, PDU, DONE, STACK = (SCRATCH + 0x400 * i for i in (0, 1, 2, 3, 4, 5, 6, 60))
LABEL, POSITION = 7, 32  # a request's transaction; EVENT_PLAYBACK_POS_CHANGED, 5, as a bit
NONE = 0xffffffff
STATUS, TRACK, RESET = 1, 2, 5  # change()'s events


@pytest.fixture(scope='module')
def daemon(tmp_path_factory):
    if not all(map(shutil.which, ('clang', 'llvm-objcopy', 'readelf'))): pytest.skip('need clang, llvm-objcopy and readelf')
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(build, 'sha', lambda _: BLUETOOTHD_SHA)
        return build.patch_avrcp(tmp_path_factory.mktemp('avrcp'), bluetooth_daemon())


class Receiver:
    """A receiver's session with the daemon and the one player: at (ms) and status (1 plays, 2 is paused), or no player. Stock's
    functions and GLib's are this class's methods. timers: {id: ms}; sent: each position it was told, with its label."""
    def __init__(self, daemon):
        gc.collect()  # a hooked Unicorn is in a cycle, and holds 1 GB of address space until it's collected
        self.u = mips['machine'](daemon, SCRATCH, LOAD)
        self.at, self.status, self.refuse = 60000, 1, False
        self.timers, self.added, self.sent, self.freed, self.to_stock = {}, 0, [], [], []
        self.tags, self.lists = {}, []
        stubs = {LOAD + at: name for at, name in STOCK.items()}
        for i, (slot, name) in enumerate(GOT.items()):
            stubs[STUBS + 8 * i] = name
            self.word(LOAD + slot, STUBS + 8 * i)  # as the loader fills the GOT

        def answer(address, *args):
            return getattr(self, stubs[address])(*args)
        mips['stub_calls'](self.u, stubs, answer, 7)
        self.word(SESSION + 4, LINK), self.word(SESSION + 12, PLAYER), self.word(PLAYER, PLAYER + 0x40)
        self.word(SESSION + 0x2c, POSITION)  # what it may ask for, and at 0x2e what it has
        self.word(LINK + 0x24, CHANNEL), self.mtu(672)

    def word(self, address, value): mips['word'](self.u, address, value)
    def mtu(self, n): self.u.mem_write(CHANNEL + 0x12, struct.pack('<H', n))
    def call(self, fn, *args): return mips['call'](self.u, LOAD + fn, *args, sp=STACK, done=DONE)
    def packet(self, n): return bytes(self.u.mem_read(PDU, n))

    # stock's and GLib's
    def play_status(self, session, reply, *_):
        self.u.mem_write(reply + 7, struct.pack('>IIB', 200000, self.at, self.status))
        return 12

    def send(self, link, label, code, opcode, body, length, *_):
        assert (link, code, opcode, length) == (LINK, 13, 9, 12)  # CHANGED, including the four position bytes
        if not self.refuse: self.sent.append((label, bytes(self.u.mem_read(body, length))))
        return -1 if self.refuse else 0

    def attributes(self, player, ids, field, size, *_):
        """The control channel's formatter, one attribute at a time: the ids left, if it doesn't fit its 502 bytes."""
        assert player == PLAYER + 0x40
        tag = self.tags.get(ids, b'')
        out = struct.pack('>IHH', ids, 106, len(tag)) + tag  # 106: UTF-8
        self.u.mem_write(field, out[:502])
        self.u.mem_write(size, struct.pack('<H', min(len(out), 502)))
        return ids if len(out) > 502 else 0

    def list_prepend(self, ids, one, *_): return ids or one
    def list_free(self, ids, *_): self.lists.append(ids); return 0
    def register(self, *args): self.to_stock.append(args[:3]); return 99
    def elements(self, *args): self.to_stock.append(args); return 99
    def items(self, *args): self.to_stock.append(args[:4]); return 99
    def timeout_add(self, ms, fn, session, *_):
        assert (fn, session) == (LOAD + TICK, SESSION)
        self.added += 1
        self.timers[self.added] = ms
        return self.added

    def source_remove(self, timer, *_): del self.timers[timer]; return 1
    def free(self, session, *_): self.freed.append((session, dict(self.timers))); return 0

    # the receiver's side
    def subscribe(self, seconds, label=LABEL):
        """RegisterNotification: what it's answered with, and the packet's place in the song."""
        self.u.mem_write(PDU, bytes.fromhex('0019583100000505') + struct.pack('>I', seconds))
        return self.call(SUBSCRIBE, SESSION, PDU, label), int.from_bytes(self.packet(12)[8:], 'big')

    def waits(self): return self.u.mem_read(SESSION + 0x2e, 1)[0] & POSITION != 0

    def wake(self):
        """The one timer ends: how long it was."""
        (timer, ms), = self.timers.items()
        del self.timers[timer]
        assert self.call(TICK, SESSION) == 0  # GLib: not again
        return ms


@pytest.fixture
def receiver(daemon):
    return Receiver(daemon)


def told(at, label=LABEL): return label, bytes.fromhex('0019583100000505') + struct.pack('>I', at)


# The position

def test_a_receiver_is_told_the_position_after_the_interval_it_asked_for(receiver):
    assert receiver.subscribe(10) == (15, 60000) and receiver.waits()  # an interim answer, with the place now
    receiver.at += 10000
    assert receiver.wake() == 10000
    receiver.call(CHANGE, SESSION, TRACK)
    assert receiver.sent == [told(70000)] and not receiver.timers and not receiver.waits()  # once: it asks again


def test_a_timer_before_the_song_got_that_far_waits_for_the_rest(receiver):
    receiver.subscribe(10)
    receiver.at += 9600
    assert receiver.wake() == 10000 and receiver.sent == []
    receiver.at += 400
    assert receiver.wake() == 400 and receiver.sent == [told(70000)]


@pytest.mark.parametrize('seconds, ms', [(4294967, 4294967000), (4294968, NONE), (NONE, NONE)])
def test_an_interval_past_what_a_timer_holds_is_the_longest(receiver, seconds, ms):
    receiver.subscribe(seconds)
    assert list(receiver.timers.values()) == [ms]


def test_a_paused_song_needs_no_timer_until_something_happens(receiver):
    receiver.status = 2
    assert receiver.subscribe(1) == (15, 60000) and not receiver.timers
    receiver.call(CHANGE, SESSION, STATUS)  # Play, or a seek while paused
    assert receiver.wake() == 50 and receiver.sent == [told(60000)]


def test_a_song_paused_before_the_interval_ends_waits_without_a_timer(receiver):
    receiver.subscribe(10)
    receiver.at, receiver.status = 63000, 2
    receiver.wake()
    assert not receiver.timers and receiver.waits() and receiver.sent == []


@pytest.mark.parametrize('event', [STATUS, TRACK, 3, 4])
def test_a_new_song_or_a_seek_is_told_once_the_player_has_it_not_at_the_interval(receiver, event):
    receiver.subscribe(10)
    receiver.call(CHANGE, SESSION, event), receiver.call(CHANGE, SESSION, STATUS)  # both at once: one read
    assert list(receiver.timers.values()) == [50]
    receiver.at = 0
    receiver.wake()
    assert receiver.sent == [told(0)] and not receiver.timers and not receiver.waits()


def test_nothing_is_told_or_timed_for_a_receiver_that_has_not_asked(receiver):
    for event in range(7): receiver.call(CHANGE, SESSION, event)
    assert not receiver.timers and not receiver.added
    receiver.subscribe(10)
    for event in (0, 6): receiver.call(CHANGE, SESSION, event)  # others of stock's
    assert list(receiver.timers.values()) == [10000]


def test_a_new_request_replaces_the_last_one_and_its_timer(receiver):
    receiver.subscribe(10), receiver.call(CHANGE, SESSION, TRACK)
    receiver.at = 5000
    assert receiver.subscribe(20, label=3) == (15, 5000) and list(receiver.timers.values()) == [20000]
    receiver.at = 24999
    assert receiver.wake() == 20000 and receiver.sent == []  # counted from the new request's place
    receiver.at += 1
    assert receiver.wake() == 1 and receiver.sent == [told(25000, label=3)]


def test_a_player_reset_ends_the_request_unanswered(receiver):
    """Stock refuses its label by then, so the next player's place must not go out under it."""
    receiver.subscribe(10), receiver.call(CHANGE, SESSION, RESET)
    assert not receiver.timers
    receiver.call(CHANGE, SESSION, TRACK)
    assert not receiver.timers and receiver.sent == []


def test_a_request_stock_dropped_is_not_answered_when_its_timer_ends(receiver):
    receiver.subscribe(10)
    receiver.word(SESSION + 0x2c, POSITION)  # its bit at 0x2e cleared
    receiver.at += 10000
    receiver.wake()
    assert receiver.sent == [] and not receiver.timers


@pytest.mark.parametrize('event', [None, TRACK])
def test_an_answer_that_could_not_be_sent_goes_with_the_next_event(receiver, event):
    receiver.subscribe(1)
    if event: receiver.call(CHANGE, SESSION, event)
    receiver.at, receiver.refuse = 61000, True
    receiver.wake()
    assert receiver.waits() and not receiver.timers
    receiver.refuse = False
    receiver.call(CHANGE, SESSION, STATUS), receiver.wake()
    assert receiver.sent == [told(61000)]


def test_without_a_player_there_is_no_place_and_no_timer(receiver):
    receiver.word(PLAYER, 0)
    assert receiver.subscribe(1) == (15, NONE) and not receiver.timers and receiver.waits()


def test_an_interval_of_0_is_refused(receiver):
    assert receiver.subscribe(0)[0] == 10 and receiver.packet(8)[5:] == b'\0\1\1'  # rejected: one byte, invalid parameter
    assert not receiver.waits() and not receiver.timers


@pytest.mark.parametrize('event, length', [(1, 5), (2, 5), (13, 5), (5, 4), (5, 6), (5, 0x105)])
def test_any_other_request_is_stocks(receiver, event, length):
    receiver.u.mem_write(PDU, bytes.fromhex('0019583100') + struct.pack('>HBI', length, event, 1))
    before = receiver.packet(12)
    assert receiver.call(SUBSCRIBE, SESSION, PDU, LABEL) == 99 and receiver.to_stock == [(SESSION, PDU, LABEL)]
    assert receiver.packet(12) == before and not receiver.waits()


def test_a_receiver_that_was_not_offered_the_position_is_stocks(receiver):
    receiver.word(SESSION + 0x2c, ~POSITION & 0xffff)
    assert receiver.subscribe(1)[0] == 99 and not receiver.timers


@pytest.mark.parametrize('seconds', [None, 10])
def test_a_disconnect_frees_the_session_with_no_timer_left_on_it(receiver, seconds):
    if seconds: receiver.subscribe(seconds)
    receiver.call(DISCONNECT, SESSION)
    assert receiver.freed == [(SESSION, {})]


# The song's attributes, on the browsing channel

TITLE, ARTIST, ALBUM, NUMBER, COUNT, GENRE, LENGTH = range(1, 8)
SONG = {TITLE: 'Für Elise'.encode(), ARTIST: b'Beethoven', NUMBER: b'3', COUNT: b'12', LENGTH: b'200000'}


def request(*ids, scope=3):
    """GetItemAttributes of the playing item, by its zero UID."""
    body = bytes([scope]) + bytes(10) + bytes([len(ids)]) + b''.join(struct.pack('>I', i) for i in ids)
    return b'\x73' + struct.pack('>H', len(body)) + body


def reply(*fields): return b'\4' + bytes([len(fields)]) + b''.join(struct.pack('>IHH', i, 106, len(tag)) + tag for i, tag in fields)


def asked(receiver, packet):
    receiver.u.mem_write(PDU, packet)
    receiver.call(ITEM, SESSION, PDU, LABEL, len(packet))
    pdu, size = struct.unpack('>BH', receiver.packet(3))
    assert pdu == 0x73
    return receiver.packet(3 + size)[3:]


REFUSED, NO_PLAYER = b'\1', b'\3'


def test_the_attributes_asked_for_are_the_players_and_an_empty_one_is_said_to_be(receiver):
    """So a display clears the artist the last song had."""
    receiver.tags = dict(SONG)
    assert asked(receiver, request(ALBUM, TITLE)) == reply((TITLE, SONG[TITLE]), (ALBUM, b''))
    assert asked(receiver, request(LENGTH)) == reply((LENGTH, b'200000'))


def test_all_the_attributes_are_those_the_song_has(receiver):
    receiver.tags = dict(SONG)
    assert asked(receiver, request()) == reply(*SONG.items())


def test_attributes_avrcp_does_not_have_are_left_out(receiver):
    receiver.tags = dict(SONG)
    assert asked(receiver, request(0, 8, 0x100 + TITLE, ARTIST)) == reply((ARTIST, SONG[ARTIST]))
    assert asked(receiver, request(0, 8, 0x100 + TITLE)) == REFUSED


@pytest.mark.parametrize('packet', [
    request(TITLE)[:14], request(TITLE)[:-1], request(TITLE) + b'\0', request(TITLE, scope=1),
    b'\x73\0\x10' + request()[3:-1] + b'\2' + struct.pack('>I', TITLE), b'\x73\0\x0f' + request(TITLE)[3:]],
                         ids=['short', 'cut', 'long', 'another list', 'two said', 'another length'])
def test_a_request_that_does_not_add_up_is_refused(receiver, packet):
    receiver.tags = dict(SONG)
    assert asked(receiver, packet) == REFUSED


@pytest.mark.parametrize('gone', [SESSION + 4, SESSION + 12, PLAYER, LINK + 0x24])
def test_without_a_player_or_its_channel_there_is_nothing_to_tell(receiver, gone):
    receiver.tags = dict(SONG)
    receiver.word(gone, 0)
    assert asked(receiver, request(TITLE)) == NO_PLAYER


def test_an_attribute_that_does_not_fit_the_channel_is_left_out_whole(receiver):
    """A title past what's left, or past the formatter's own 502 bytes, and the rest after it."""
    receiver.tags = {**SONG, TITLE: b'T' * 60}
    size = 3 + len(reply((TITLE, b'T' * 60)))  # with the header before it
    for mtu, fits in ((size + 3, True), (size + 2, False)):  # a browsing PDU's own 3 bytes go with it
        receiver.mtu(mtu)
        assert asked(receiver, request(TITLE, NUMBER)) == reply(*([(TITLE, b'T' * 60)] if fits else [(NUMBER, b'3')])), mtu
    receiver.mtu(672)
    receiver.tags[TITLE] = b'T' * 495
    assert asked(receiver, request(TITLE, NUMBER)) == reply((NUMBER, b'3')) and receiver.lists == [TITLE]


# What another player says of its song

def answer(receiver, head, fields, count=None, tail=b''):
    """The packet as stock's handler gets it, including any partial header after the last field."""
    body = head + bytes([len(fields) if count is None else count]) + b''.join(struct.pack('>IHH', i, 106, n) + tag for i, n, tag in fields)
    body += tail
    receiver.u.mem_write(PDU, body + b'\x55' * 64)
    receiver.to_stock.clear()
    if len(head) == 7:  # the control channel's header; its size and session are on the stack
        mips['word'](receiver.u, STACK + 16, PDU), mips['word'](receiver.u, STACK + 20, len(body)), mips['word'](receiver.u, STACK + 24, SESSION)
        got = receiver.call(ELEMENTS, LINK, 12, 9, LABEL)
        wanted = [(LINK, 12, 9, LABEL, PDU, len(body), SESSION)]
    else:
        got = receiver.call(ITEMS, LINK, PDU, len(body), SESSION)
        wanted = [(LINK, PDU, len(body), SESSION)]
    assert (got, receiver.to_stock) == (99, wanted)
    assert receiver.packet(len(body) + 64)[len(body):] == b'\x55' * 64
    return receiver.packet(len(body))


CONTROL, BROWSING = bytes.fromhex('00195820000100'), bytes.fromhex('73010004')
WHOLE = [(TITLE, 5, b'title'), (ARTIST, 0, b''), (LENGTH, 6, b'200000')]


@pytest.mark.parametrize('head', [CONTROL, BROWSING], ids=['control', 'browsing'])
def test_a_song_told_whole_is_left_as_it_came(receiver, head):
    for fields in (WHOLE, [], WHOLE * 9, [(TITLE, 480, b'\xe6\xad\x8c' * 160)]):
        assert answer(receiver, head, fields) == head + bytes([len(fields)]) + b''.join(struct.pack('>IHH', i, 106, n) + tag for i, n, tag in fields)


@pytest.mark.parametrize('head', [CONTROL, BROWSING], ids=['control', 'browsing'])
def test_a_song_is_read_no_further_than_its_message(receiver, head):
    at = len(head)
    assert answer(receiver, head, WHOLE, 255)[at] == 3  # more said than there are
    cut = answer(receiver, head, [WHOLE[0], (ARTIST, 0xffff, b'art')], 9)  # the last one longer than what came
    assert cut[at] == 2 and cut[-11:] == struct.pack('>IHH', ARTIST, 106, 3) + b'art'
    for left in range(8):  # and one cut inside its own header
        tail = struct.pack('>IHH', ARTIST, 106, 3)[:left]
        assert answer(receiver, head, [WHOLE[0]], 2, tail)[at] == 1


def test_an_answer_with_no_count_is_none(receiver):
    receiver.u.mem_write(PDU, CONTROL + b'\1')
    mips['word'](receiver.u, STACK + 16, PDU), mips['word'](receiver.u, STACK + 20, 7), mips['word'](receiver.u, STACK + 24, SESSION)
    assert receiver.call(ELEMENTS, LINK, 12, 9, LABEL) == 0 and not receiver.to_stock
    mips['word'](receiver.u, STACK + 16, 0), mips['word'](receiver.u, STACK + 20, 8)
    assert receiver.call(ELEMENTS, LINK, 12, 9, LABEL) == 0 and not receiver.to_stock
    mips['word'](receiver.u, STACK + 20, 0)
    assert receiver.call(ELEMENTS, LINK, 10, 9, LABEL) == 99  # refused, or no answer in time: stock's
    for packet, size in ((PDU, 4), (0, 0)):
        receiver.to_stock.clear()
        assert receiver.call(ITEMS, LINK, packet, size, SESSION) == 99 and receiver.to_stock == [(LINK, 0, size, SESSION)]


@pytest.mark.parametrize('packet', [BROWSING[:3] + b'\x09\2', BROWSING[:3] + b'\0\xff'], ids=['no such item', 'another status'])
def test_an_answer_that_is_an_error_is_stocks(receiver, packet):
    receiver.u.mem_write(PDU, packet)
    assert receiver.call(ITEMS, LINK, PDU, 5, SESSION) == 99 and receiver.packet(5) == packet
