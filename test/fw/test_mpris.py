"""patch/mpris.c (q2mpris), whole: the song a car or headset is shown, from test_btmeta.py's record to BlueZ's player
(docs/internals.md, Bluetooth track information). Built as video_host.py builds q2video, on a bus, a BlueZ and a clock made
here of its stubs; test/mpris.py runs it on a real bus."""
import ctypes as C
import json
import re
import struct
import subprocess
from typing import Any

import pytest

import host
from test_btmeta import ARTIST, FILE, record
from test_video import POLLHUP, POLLIN, PollFd
from video_host import declared

PLAYER, ADAPTER, MEDIA = '/q2pod/player', '/org/bluez/hci0', 'org.bluez.Media1'
BUS, OBJECTS = 'org.freedesktop.DBus', 'org.freedesktop.DBus.ObjectManager'
SIGTERM, SIG_BLOCK, EINTR = 15, 0, 4
NOTIFY_FD, BUS_FD, RECORD_FD = 5, 6, 7
# _exit ends the run, as it ends the process; get_args' three strings come among more arguments than a stub takes.
HARNESS = '''
#include <setjmp.h>
static jmp_buf end; int mpris_main(void);
int mpris_run(void) { int s = setjmp(end); return s ? s - 1 : mpris_main(); }
void mpris_exit(int s) { longjmp(end, s + 1); }
int mpris_args(void *m, void *e, int s, char **a, int t, char **b, int u, char **c, int none) {
    return fw_dbus_message_get_args((long)m, (long)a, (long)b, (long)c, s == 's' && t == 's' && u == 's' && !none, 0);
}
'''
RENAMED = {'_exit': 'mpris_exit', 'dbus_message_get_args': 'mpris_args'}


@pytest.fixture(scope='module')
def program(tmp_path_factory):
    out = tmp_path_factory.mktemp('q2mpris')
    obj, aux, library = out/'mpris.o', out/'mpris.aux', out/'q2mpris.so'
    subprocess.run(['cc', '-std=gnu99', *host.FLAGS, *host.flags(), '-aux-info', str(aux), '-c', str(host.ROOT/'patch/mpris.c'), '-o', str(obj)], check=True)
    pure = {*host.PURE, 'strchr', 'memchr', 'sigemptyset', 'sigaddset', '__stack_chk_fail', '_GLOBAL_OFFSET_TABLE_'}
    calls = sorted(r[-1] for r in host.nm(obj) if len(r) == 2 and r[0] == 'U' and r[-1] not in pure and not re.match('__(gcov|[a-z]*san)', r[-1]))
    renames = [f for name in calls for f in ('--redefine-sym', f'{name}={RENAMED.get(name, "fw_" + name)}')]
    subprocess.run(['objcopy', *renames, '--redefine-sym', 'main=mpris_main', str(obj)], check=True)
    (out/'stubs.c').write_text(host.stubs_source([f'fw_{name}' for name in calls], {}) + HARNESS)
    subprocess.run(['cc', '-shared', '-fPIC', '-w', '-Wl,-Bsymbolic', *host.flags(), str(obj), str(out/'stubs.c'), '-o', str(library)], check=True)
    types = declared(aux.read_text())
    (out/'stubs.json').write_text(json.dumps({f'fw_{name}': types.get(name) for name in calls}))
    (out/'sizes.json').write_text('{}')
    return library


def text(p): return C.string_at(p).decode() if p else None


class Message:
    """A message on the bus: what it is and, for one the helper reads, its arguments as (type, value) pairs."""
    def __init__(self, kind, *head, args=(), sender='org.bluez', to=None):
        self.kind, self.head, self.args, self.sender, self.to = kind, head, list(args), sender, to


class Car:
    """The helper beside the UI's record, a bus and BlueZ, whose player is what a receiver is shown: BlueZ takes the
    properties in the order they come, each only as the type it reads, and starts a song's position again when its
    Metadata arrives. Time passes only between a run's steps."""
    READS = {'PlaybackStatus': 's', 'Position': 'x', 'Metadata': 'a{sv}', 'Identity': 's', 'LoopStatus': 's'}
    TAGS = {'mpris:trackid': 'o', 'xesam:title': 's', 'xesam:artist': 'as', 'xesam:album': 's', 'xesam:genre': 'as', 'mpris:length': 'x',
            'xesam:trackNumber': 'i'}
    record: Any; player: Any; handler: Any; masked: Any; filter: Any; vtable: Any

    def __init__(self, fw):
        self.fw, self.ms, self.record, self.fresh, self.up, self.media = fw, 10500, None, 0, True, True
        self.player, self.refuse, self.asked, self.sent, self.changed, self.queue, self.handler, self.masked = None, None, [], [], [], [], None, False
        self.connected, self.made, self.keep, self.full, self.filter, self.vtable = True, [None], [], None, None, None
        self.unclosed, self.held = 0, set()  # containers open in a message being written, and messages the helper has to release
        self.unregister = None
        self.rules, self.folder, self.hung_up, self.ended = [], True, False, False
        self.errno, self.errors = C.c_int.from_address(fw.fn('fw___errno_location', C.c_void_p)()), []
        for stub in fw.stubs:
            mock = getattr(self, stub.removeprefix('fw_').removeprefix('dbus_'), None)
            if callable(mock): fw.mock(stub, self.kept(mock))

    def kept(self, mock):
        """mock, its failure kept for the run's end, as ctypes would drop it; the bus goes, so the helper ends."""
        def call(*a):
            try: return mock(*a)
            except BaseException as e: self.errors.append(e); self.connected = False
        return call

    # the system: the record's folder, the clock and SIGTERM
    def open(self, path, *_):
        assert text(path) == FILE
        return RECORD_FD if self.record is not None else -1

    def read(self, fd, to, n, *_):
        if fd == NOTIFY_FD:
            n, self.fresh = min(self.fresh, 1), 0
            return n or -1
        assert fd == RECORD_FD
        C.memmove(to, self.record, min(n, len(self.record)))
        return min(n, len(self.record))

    def inotify_init1(self, *_): return NOTIFY_FD

    def inotify_add_watch(self, fd, path, what, *_):
        assert (fd, text(path), what) == (NOTIFY_FD, FILE.rpartition('/')[0], 0x80)  # IN_MOVED_TO: a record renamed into place
        return 1 if self.folder else -1

    def clock_gettime(self, which, to, *_):
        assert which == 1
        C.memmove(to, struct.pack('<qq', self.ms // 1000, self.ms % 1000 * 1000000), 16)

    def signal(self, n, handler, *_):
        assert n == SIGTERM
        self.handler = handler

    def sigprocmask(self, how, new, old, *_):
        self.masked = how == SIG_BLOCK and C.c_ulong.from_address(new).value >> SIGTERM - 1 & 1
        C.memset(old, 0, 128)

    def ppoll(self, fds, n, timeout, mask, *_):
        """The helper has nothing left to do: the run's next step, and what that wakes it with; after the last, SIGTERM."""
        assert not self.ended and len(self.seen) < 50, 'it never ends'
        self.seen.append(self.player and dict(self.player))
        assert (n, timeout) == (2, 0), 'it wakes only for a record or the bus'
        poll = (PollFd * 2).from_address(fds)
        assert [(p.fd, p.events) for p in poll] == [(NOTIFY_FD, POLLIN), (BUS_FD, POLLIN)]
        if self.steps:
            self.steps.pop(0)()
        notify, bus = POLLIN if self.fresh else 0, POLLHUP if self.hung_up else POLLIN if self.queue or not self.connected else 0
        if not notify and not bus and not self.steps:
            assert self.masked and not C.c_ulong.from_address(mask).value, 'SIGTERM comes only while it waits'
            self.ended = True
            C.CFUNCTYPE(None, C.c_int)(self.handler)(SIGTERM)
            self.errno.value = EINTR
            return -1
        poll[0].revents, poll[1].revents = notify, bus
        return bool(notify) + bool(bus)

    def run(self, *steps):
        """The helper from its start to its end: BlueZ's player each time it had nothing left to do, before each step and at the end."""
        self.steps, self.seen = list(steps), []
        self.status = self.fw.fn('mpris_run', C.c_int)()
        if self.errors: raise self.errors[0]
        # The last UnregisterPlayer request may be released explicitly or left to process exit.
        assert self.status or self.held <= {self.unregister}, 'a message it never released'
        return self.seen

    # a run's steps
    def play(self, status, position, ms=0, **k):
        """The UI's next record, ms later."""
        def step():
            self.ms += ms
            self.record, self.fresh = record(status, position, now=self.ms, **k), 1
        return step

    def owner(self, name='org.bluez', new=':1.9', sender=BUS, to=None):
        def step():
            if name == 'org.bluez' and sender == BUS:
                self.up, self.player = bool(new), None
            self.queue.append(Message('signal', BUS, 'NameOwnerChanged', args=[('s', name), ('s', ''), ('s', new)], sender=sender, to=to))
        return step

    # the bus
    def bus_get_private(self, bus, *_):
        assert bus == 1  # DBUS_BUS_SYSTEM
        return int(self.connected)

    def bus_add_match(self, conn, rule, *_): self.rules.append(dict(re.findall("(\\w+)='([^']*)'", text(rule))))
    def bus_name_has_owner(self, conn, name, *_): return int(self.up and text(name) == 'org.bluez')
    def connection_register_object_path(self, conn, path, vtable, *_): self.vtable = text(path), vtable; return 1
    def connection_add_filter(self, conn, fn, *_): self.filter = fn; return 1
    def connection_get_unix_fd(self, conn, to, *_): C.c_int.from_address(to).value = BUS_FD; return 1
    def connection_get_dispatch_status(self, *_): return int(not self.queue)  # DBUS_DISPATCH_DATA_REMAINS 0
    def connection_get_is_connected(self, *_): return int(self.connected)
    def error_is_set(self, *_): return 0
    def error_has_name(self, err, name, *_): return int(self.refused == text(name))

    def validate_utf8(self, s, *_):
        try: C.string_at(s).decode()
        except UnicodeDecodeError: return 0
        return 1

    def connection_read_write_dispatch(self, *_):
        while self.queue:
            message = self.queue.pop(0)
            about = {'type': message.kind, 'sender': message.sender, 'interface': message.head[0], 'member': message.head[1],
                     'arg0': message.args and message.args[0][1]}
            if message.kind == 'signal' and not message.to and not any(rule.items() <= about.items() for rule in self.rules):
                continue  # the bus has no one asking for it
            m = self.new(message)
            call = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p, C.c_void_p)
            if call(self.filter)(1, m, None) and self.made[m].kind == 'call':
                call(C.c_size_t.from_address(self.vtable[1] + 8).value)(1, m, None)
            break
        return int(self.connected)

    def new(self, message):
        self.made.append(message)
        return len(self.made) - 1

    def own(self, message):
        self.held.add(len(self.made))
        return self.new(message)

    def message_unref(self, m, *_): self.held.remove(m)  # once
    def message_new_method_call(self, to, path, iface, name, *_): return self.own(Message('call', *map(text, (to, path, iface, name))))
    def message_new_method_return(self, m, *_): return self.own(Message('return', self.made[m]))
    def message_new_signal(self, path, iface, name, *_): return self.own(Message('signal', *map(text, (path, iface, name))))
    def message_is_method_call(self, m, iface, name, *_): return int(self.made[m].kind == 'call' and self.made[m].head == (text(iface), text(name)))
    def message_is_signal(self, m, iface, name, *_): return int(self.made[m].kind == 'signal' and self.made[m].head == (text(iface), text(name)))
    def message_has_sender(self, m, name, *_): return int(self.made[m].sender == text(name))
    def message_get_destination(self, m, *_): return self.string(self.made[m].to) if self.made[m].to else 0

    def string(self, s):
        self.keep.append(C.create_string_buffer(s.encode()))
        return C.addressof(self.keep[-1])

    def message_get_args(self, m, a, b, c, strings, *_):
        assert strings
        for to, (_, value) in zip((a, b, c), self.made[m].args): C.c_void_p.from_address(to).value = self.string(value)
        return 1

    def message_append_args(self, m, kind, value, end, *_):
        assert not end
        self.made[m].args.append((chr(kind), text(C.c_void_p.from_address(value).value)))
        return 1

    # iterators: the list one stands in (kept here) and its place there
    def iter(self, at, items):
        self.keep.append(items)
        C.memmove(at, struct.pack('<QQ', len(self.keep) - 1, 0), 16)
        return 1

    def here(self, at):
        items, i = struct.unpack('<QQ', C.string_at(at, 16))
        return self.keep[items][i:]

    def message_iter_init(self, m, at, *_): return self.iter(at, self.made[m].args)
    def message_iter_init_append(self, m, at, *_): self.iter(at, self.made[m].args)
    def message_iter_get_arg_type(self, at, *_): return ord(self.here(at)[0][0]) if self.here(at) else 0
    def message_iter_get_basic(self, at, to, *_): C.c_void_p.from_address(to).value = self.string(self.here(at)[0][1])
    def message_iter_next(self, at, *_): C.c_ulong.from_address(at + 8).value += 1; return int(bool(self.here(at)))
    def message_iter_recurse(self, at, to, *_): self.iter(to, self.here(at)[0][1])

    def message_iter_open_container(self, at, kind, signature, to, *_):
        if self.full: return 0
        items: list = []
        self.unclosed += 1
        self.keep[struct.unpack('<Q', C.string_at(at, 8))[0]].append((chr(kind), items, text(signature)))
        return self.iter(to, items)

    def message_iter_close_container(self, *_): self.unclosed -= 1; return 1

    def message_iter_append_basic(self, at, kind, value, *_):
        read = {'x': C.c_longlong, 'i': C.c_int}.get(chr(kind))
        self.keep[struct.unpack('<Q', C.string_at(at, 8))[0]].append(
            (chr(kind), read.from_address(value).value if read else text(C.c_void_p.from_address(value).value)))
        return 1

    # BlueZ
    def properties(self, array, reads):
        """An a{sv} as BlueZ's media.c reads one: (name, value) in order, each value of the type it wants."""
        kind, entries, signature = array
        assert (kind, signature) == ('a', '{sv}')
        for entry in entries:
            (key, name), (variant, (value,), signature) = entry[1]
            assert (entry[0], key, variant, signature) == ('e', 's', 'v', reads.get(name)), f'BlueZ reads no such {name}: {signature}'
            if signature == 'as':
                assert (value[0], value[2]) == ('a', 's') and all(t == 's' for t, _ in value[1])
                value = [v for _, v in value[1]]
            elif signature == 'a{sv}': value = dict(self.properties(value, self.TAGS))
            else:
                assert value[0] == signature
                value = value[1]
            yield name, value

    def take(self, array):
        names = []
        for name, value in self.properties(array, self.READS):
            names.append(name)
            if name == 'Metadata': self.player['Position'] = 0
            self.player[name] = value
        return names

    def connection_send(self, conn, m, *_):
        assert not self.unclosed
        m = self.made[m]
        self.sent.append(m)
        if m.kind == 'signal':
            assert m.head == (PLAYER, BUS + '.Properties', 'PropertiesChanged') and m.args[0] == ('s', 'org.mpris.MediaPlayer2.Player')
            assert m.args[2] == ('a', [], 's') and self.player is not None
            self.changed.append(self.take(m.args[1]))
        return 1

    def connection_send_with_reply_and_block(self, conn, at, *_):
        assert not self.unclosed
        m, self.refused = self.made[at], None
        to, path, iface, name = m.head
        assert name in ('RegisterPlayer', 'UnregisterPlayer')
        if name == 'UnregisterPlayer': self.unregister = at
        assert (to, path, iface) == ('org.bluez', ADAPTER, MEDIA) and m.args[0] == ('o', PLAYER)
        self.asked.append(name)
        if not self.up or not self.media: self.refused = BUS + '.Error.UnknownObject'
        elif name == 'UnregisterPlayer': self.player = None
        elif self.player is not None: self.refused = 'org.bluez.Error.AlreadyExists'
        elif self.refuse: self.refused = self.refuse
        else:
            self.player = {}
            self.take(m.args[1])
        return 0 if self.refused else self.own(Message('return', m))


@pytest.fixture
def car(program, tmp_path):
    fw = host.Fw(program, tmp_path)
    yield Car(fw)
    fw.close()


def shown(status='Playing', ms=5000, title='Moment s Notice', track=1):
    """BlueZ's player for test_btmeta.py's song."""
    return {'Identity': 'Q2 Pod', 'PlaybackStatus': status, 'LoopStatus': 'None', 'Position': ms * 1000,
            'Metadata': {'mpris:trackid': '/q2pod/track', 'xesam:title': title, 'xesam:artist': [ARTIST], 'xesam:album': 'Blue Train',
                         'xesam:genre': ['Jazz'], 'mpris:length': 200000000, 'xesam:trackNumber': track}}


def test_the_song_playing_is_the_player_bluez_shows_until_the_helper_ends(car):
    car.record = record('Playing', 5000, car.ms)
    assert car.run() == [shown()]
    assert (car.status, car.asked, car.player) == (0, ['RegisterPlayer', 'UnregisterPlayer'], None)


def test_nothing_is_registered_before_the_first_record(car):
    assert car.run(lambda: None, car.play('Paused', 7000)) == [None, None, shown('Paused', 7000)]


def test_a_seek_a_pause_and_a_new_song_each_reach_the_receiver(car):
    seen = car.run(car.play('Playing', 0), car.play('Playing', 90000, ms=3000), car.play('Paused', 91000, ms=1000),
                   car.play('Playing', 0, title='Lazy Bird', track=2, ms=1000))
    assert seen == [None, shown(ms=0), shown(ms=90000), shown('Paused', 91000), shown(ms=0, title='Lazy Bird', track=2)]
    assert ['Metadata' in names for names in car.changed] == [False, False, True]  # the tags go only with another song


@pytest.mark.parametrize('line, tag, name', [(b'title=Moment s Notice', 'xesam:title', 'title'), (b'artist=' + ARTIST.encode(), 'xesam:artist', 'artist'),
                                             (b'album=Blue Train', 'xesam:album', 'album'), (b'genre=Jazz', 'xesam:genre', 'genre'),
                                             (b'track=1', 'xesam:trackNumber', 'track'), (b'duration=200000', 'mpris:length', 'duration')])
def test_a_song_that_differs_in_one_tag_is_another_song(car, line, tag, name):
    car.record = record('Playing', 5000, car.ms)
    value = 7 if name in ('track', 'duration') else 'Other'

    def step(): car.record, car.fresh = car.record.replace(line, f'{name}={value}'.encode()), 1
    was, now = car.run(step)
    told = {'xesam:artist': ['Other'], 'xesam:genre': ['Other'], 'mpris:length': 7000}.get(tag, value)
    assert now['Metadata'] == {**was['Metadata'], tag: told}


@pytest.mark.parametrize('status, position, later, at', [('Playing', 5000, 60000, 65000), ('Paused', 5000, 60000, 5000), ('Stopped', 0, 60000, 0),
                                                         ('Playing', 5000, 300000, 200000)])
def test_bluetooth_turned_off_and_on_shows_the_song_where_it_is_now(car, status, position, later, at):
    car.record = record(status, position, car.ms)

    def wait(): car.ms += later
    seen = car.run(car.owner(new=''), wait, car.owner())
    assert seen == [shown(status, position), None, None, shown(status, at)]  # the record's age counts while it plays, up to its end


def test_a_song_changed_with_bluetooth_off_is_the_one_shown_once_it_is_on(car):
    car.record = record('Playing', 5000, car.ms)
    seen = car.run(car.owner(new=''), car.play('Paused', 0, title='Lazy Bird', track=2), car.owner())
    assert seen == [shown(), None, None, shown('Paused', 0, title='Lazy Bird', track=2)]
    assert car.asked == ['RegisterPlayer', 'RegisterPlayer', 'UnregisterPlayer'] and not car.sent  # nothing to a BlueZ that isn't there


def test_the_clock_may_wrap_between_the_record_and_its_reader(car):
    car.ms = (1 << 32) + 2000
    car.record = record('Playing', 5000, (1 << 32) - 1000)
    assert car.run() == [shown(ms=8000)]


@pytest.mark.parametrize('bad', [b'title=\xff\n', b'title=' + b'a' * 256 + b'\n', b'status=' + b'a' * 16 + b'\n', b'position=-1\n', b'duration=1e3\n'])
def test_a_record_it_cannot_send_leaves_the_song_as_it_was(car, bad):
    car.record = record('Playing', 5000, car.ms)

    def spoil(): car.record, car.fresh = record('Paused', 9000, car.ms) + bad, 1
    seen = car.run(spoil, car.play('Paused', 9000))
    assert seen == [shown(), shown(), shown('Paused', 9000)]


def test_a_record_without_a_status_is_no_record(car):
    car.record = b'title=Nobody\nposition=0\nnow=0\n'
    assert car.run() == [None] and car.asked == []


def media(car, change, name=MEDIA, path=ADAPTER, to=None):
    """The adapter's objects come (InterfacesAdded) or go, as BlueZ says."""
    def step():
        interfaces = [('s', 'org.bluez.Battery1'), ('s', name)]
        if path == ADAPTER and name == MEDIA and not to: car.media, car.player = change == 'Added', None
        items = [('e', [item, ('a', [])]) for item in interfaces] if change == 'Added' else interfaces
        car.queue.append(Message('signal', OBJECTS, 'Interfaces' + change, args=[('o', path), ('a', items)], to=to))
    return step


def test_the_adapter_going_and_coming_back_registers_again(car):
    car.record = record('Paused', 5000, car.ms)
    seen = car.run(media(car, 'Removed'), car.play('Paused', 6000), media(car, 'Added'))
    assert seen == [shown('Paused'), None, None, shown('Paused', 6000)]


@pytest.mark.parametrize('other', [dict(name='org.bluez.GattManager1'), dict(path='/org/bluez/hci0/dev_1'), dict(to=':1.4')])
def test_other_objects_of_bluez_leave_the_player_alone(car, other):
    car.record = record('Paused', 5000, car.ms)
    assert car.run(media(car, 'Removed', **other), media(car, 'Added', **other)) == [shown('Paused')] * 3
    assert car.asked == ['RegisterPlayer', 'UnregisterPlayer']


@pytest.mark.parametrize('name, sender', [('org.other', BUS), ('org.bluez', ':1.7')])
def test_only_the_bus_s_word_on_bluez_s_name_counts(car, name, sender):
    car.record = record('Paused', 5000, car.ms)
    assert car.run(car.owner(name, '', sender, to=':1.4')) == [shown('Paused')] * 2
    assert car.asked == ['RegisterPlayer', 'UnregisterPlayer']


@pytest.mark.parametrize('message', [
    Message('call', 'org.mpris.MediaPlayer2.Player', 'Pause'),
    Message('signal', OBJECTS, 'InterfacesAdded', args=[('s', ADAPTER)]),
    Message('signal', OBJECTS, 'InterfacesRemoved', args=[('o', ADAPTER)]),
    Message('signal', OBJECTS, 'InterfacesRemoved', args=[('o', ADAPTER), ('s', MEDIA)]),
    Message('signal', OBJECTS, 'InterfacesAdded', args=[('o', ADAPTER), ('a', [('s', MEDIA)])]),
    Message('signal', OBJECTS, 'InterfacesRemoved', args=[('o', ADAPTER), ('a', [('o', MEDIA)])]),
], ids=['other call', 'wrong path type', 'no interfaces', 'no array', 'no dictionary', 'wrong name type'])
def test_an_unrecognised_call_or_malformed_adapter_signal_leaves_the_player_alone(car, message):
    car.record = record('Playing', 5000, car.ms)
    assert car.run(lambda: car.queue.append(message)) == [shown()] * 2
    assert message in car.made and not car.sent and car.asked == ['RegisterPlayer', 'UnregisterPlayer']


def test_a_player_bluez_released_is_registered_again(car):
    car.record = record('Playing', 5000, car.ms)

    def release():
        car.player = None
        car.queue.append(Message('call', 'org.mpris.MediaPlayer2.Player', 'Release'))
    assert car.run(release) == [shown(), shown()]
    assert [m.kind for m in car.sent] == ['return'] and car.asked[:2] == ['RegisterPlayer'] * 2


def test_a_player_bluez_still_has_takes_the_song_of_now(car):
    car.record, car.player = record('Playing', 5000, car.ms), shown('Paused', 1000, title='Lazy Bird')
    assert car.run(car.play('Paused', 6000)) == [shown(), shown('Paused', 6000)]


def test_a_refused_registration_goes_again_with_the_next_record(car):
    car.record, car.refuse = record('Playing', 5000, car.ms), 'org.freedesktop.DBus.Error.NoReply'

    def allow(): car.refuse = None
    assert car.run(allow, car.play('Paused', 6000)) == [None, None, shown('Paused', 6000)]


@pytest.mark.parametrize('how', ['connected', 'hung_up'])
def test_the_end_of_the_bus_ends_the_helper(car, how):
    car.record = record('Playing', 5000, car.ms)
    assert car.run(lambda: setattr(car, how, how == 'hung_up'), lambda: None) == [shown()]
    assert car.status == 0


@pytest.mark.parametrize('without', ['bus', 'folder', 'room'])
def test_a_helper_that_cannot_go_on_fails(car, without):
    car.record = record('Playing', 5000, car.ms)
    if without == 'bus': car.connected = False
    elif without == 'folder': car.folder = False
    else: car.full = True  # no memory for a message
    assert car.run() == [] and car.status == 1
