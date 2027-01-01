"""scrobble.c (docs/internals.md#scrobbling): the accounts, the UI thread's listens, and an upload from start to
poll on the device path: the log read in complete lines, ListenBrainz's JSON and Last.fm's signed form through
demo's libcurl, then the log rewritten under the lock. test/peq.py runs the same upload on a real pthread."""
import ctypes as C
import hashlib
import json
import urllib.parse

import pytest

from conftest import O

LOG, INI, CA = '/mnt/mmc/.q2/data/scrobbler.log', '/mnt/mmc/.q2/data/scrobble.ini', '/etc/scrobble-ca.pem'
ROOT_LOG, OLD_INI = '/mnt/mmc/.scrobbler.log', '/mnt/mmc/.scrobble.ini'
HEADER = b'#AUDIOSCROBBLER/1.1\n#TZ/UTC\n#CLIENT/Q2 Pod\n'
LB_URL, FM_URL = 'https://api.listenbrainz.org/1/submit-listens', 'https://ws.audioscrobbler.com/2.0/'
BODY_MAX = 384 << 10
ACCOUNT = {('LISTENBRAINZ', 'TOKEN'): 'tok', ('LASTFM', 'USER'): 'u', ('LASTFM', 'PASSWORD'): 'p&w',
           ('LASTFM', 'API_KEY'): 'key', ('LASTFM', 'API_SECRET'): 'sec'}
LB_ONLY = {('LISTENBRAINZ', 'TOKEN'): 'tok'}
PAIR = {('LASTFM', 'API_KEY'): 'key', ('LASTFM', 'API_SECRET'): 'sec'}

libc = C.CDLL(None)
libc.free.argtypes = [C.c_void_p]


def config(fw, values):
    """/mnt/mmc/.q2/data/scrobble.ini by (section, key); stock leaves out alone for a key it hasn't."""
    read = []

    def lookup(path, section, key, out, default, *_):
        read.append(C.string_at(path).decode())
        v = values.get((C.string_at(section).decode(), C.string_at(key).decode()))
        if v is None:
            return -1
        C.memmove(out, v.encode() + b'\0', len(v.encode()) + 1)
        return 1
    fw.mock('toolsReadConfig', lookup)
    return read


class Card:
    """The card's files as a dict: read, write and append, each fopen's mode; fail names what fails ('open:path',
    'lookup:path', 'write:path', 'write+:path' when the output already holds bytes, 'seek', 'sync', 'close',
    'rename', 'short' for a read that stops early, 'readerr' for a read error)."""
    def __init__(self, fw, files=None):
        self.files, self.open, self.fail, self.opened = dict(files or {}), {}, set(), []
        fw.mock('fw_fopen', self.fopen)
        fw.mock('fw_fread', self.fread)
        fw.mock('fw_fseek', self.fseek)
        fw.mock('fw_ftell', lambda f, *_: self.open[f][1])
        fw.mock('fw_fwrite', self.fwrite)
        fw.mock('fw_fclose', self.fclose)
        fw.mock('fw_fileno', lambda f, *_: f)
        fw.mock('fw_fsync', lambda fd, *_: -1 if 'sync' in self.fail else 0)
        fw.mock('fw_fflush', lambda f, *_: 0)
        fw.mock('fw_ferror', lambda f, *_: int('readerr' in self.fail))
        fw.mock('fw_ftruncate', self.ftruncate)
        fw.mock('fw_rename', self.rename)
        fw.mock('fw_unlink', lambda path, *_: self.files.pop(C.string_at(path).decode(), None) and 0)
        self.errno = fw.var('fw_errno', C.c_int)
        fw.mock('fw_access', self.access)

    def access(self, path, *_):
        name = C.string_at(path).decode()
        failed = f'lookup:{name}' in self.fail
        if not failed and name in self.files:
            return 0
        self.errno.value = 5 if failed else 2  # EIO or ENOENT
        return -1

    def fopen(self, path, mode, *_):
        path, mode = C.string_at(path).decode(), C.string_at(mode).decode()
        self.opened.append((path, mode))
        if f'open:{path}' in self.fail or ('r' in mode and path not in self.files):
            return 0
        handle = 0x2000 + len(self.opened)
        start = self.files.get(path, b'') if 'a' in mode else b'' if 'w' in mode else None
        self.open[handle] = [path, 0, start]
        return handle

    def fread(self, out, size, count, f, *_):
        path, at, _ = self.open[f]
        data = self.files[path][at:at + size * count]
        if 'short' in self.fail:
            data = data[:len(data) // 2]
        C.memmove(out, data, len(data))
        self.open[f][1] += len(data)
        return len(data) // size

    def fseek(self, f, offset, whence, *_):
        if 'seek' in self.fail:
            return -1
        state = self.open[f]
        end = len(self.files[state[0]] if state[2] is None else state[2])  # an append's file may be new
        state[1] = C.c_long(offset).value + {0: 0, 1: state[1], 2: end}[whence]
        return 0

    def ftruncate(self, fd, size, *_):
        path = self.open[fd][0]
        self.files[path] = self.files[path][:size]
        return 0

    def fwrite(self, data, size, count, f, *_):
        state = self.open[f]
        if f'write:{state[0]}' in self.fail or (f'write+:{state[0]}' in self.fail and state[2]):
            return 0
        state[2] += C.string_at(data, size * count)
        return count

    def fclose(self, f, *_):
        path, _, written = self.open.pop(f)
        if written is not None:
            self.files[path] = written
        return -1 if 'close' in self.fail else 0

    def rename(self, old, new, *_):
        if 'rename' in self.fail:
            return -1
        self.files[C.string_at(new).decode()] = self.files.pop(C.string_at(old).decode())
        return 0


class Net:
    """demo's libcurl: each request's options, headers and body as sent; the reply handed to the write callback in
    two chunks, with its HTTP code. reply(url, body) -> (code, text), code None for no connection."""
    def __init__(self, fw, reply=None):
        self.requests, self.lists, self.opts = [], {}, {}
        self.reply = reply or self.ok
        fw.mock('fw_curl_easy_init', lambda *_: self.opts.clear() or 0x9000)
        fw.mock('fw_curl_easy_setopt', self.setopt)
        fw.mock('fw_curl_easy_perform', self.perform)
        fw.mock('fw_curl_easy_getinfo', lambda c, what, out, *_: C.c_long.from_address(out).__setattr__('value', self.code))
        fw.mock('fw_curl_slist_append', self.append)
        self.md5 = {}
        fw.mock('fw_MD5_Init', lambda ctx, *_: self.md5.__setitem__(ctx, hashlib.md5()))
        fw.mock('fw_MD5_Update', lambda ctx, data, n, *_: self.md5[ctx].update(C.string_at(data, n)))
        fw.mock('fw_MD5_Final', lambda out, ctx, *_: C.memmove(out, self.md5.pop(ctx).digest(), 16))

    @staticmethod
    def ok(url, body):
        if 'listenbrainz' in url:
            return 200, '{"status":"ok"}'
        if 'auth.getMobileSession' in body:
            return 200, '{"session":{"name":"u","key":"SK123","subscriber":0}}'
        return 200, '{"scrobbles":{"@attr":{"accepted":1,"ignored":0}}}'

    def append(self, head, s, *_):
        handle = head or 0x7000 + len(self.lists)
        self.lists.setdefault(handle, []).append(C.string_at(s).decode())
        return handle

    def setopt(self, c, opt, value, *_):
        self.opts[opt] = C.string_at(value).decode('latin1') if opt in (10002, 10015, 10065) else value
        return 0

    def perform(self, c, *_):
        url, body = self.opts[10002], self.opts[10015]
        self.requests.append((url, self.lists.get(self.opts.get(10023), []), body, dict(self.opts)))
        self.code, text = self.reply(url, body)
        if self.code is None:
            return 7  # CURLE_COULDNT_CONNECT
        write = C.CFUNCTYPE(C.c_uint, C.c_char_p, C.c_uint, C.c_uint, C.c_void_p)(self.opts[20011])
        data = text.encode()
        for part in (data[:7], data[7:]):
            assert write(part, 1, len(part), self.opts[10001]) == len(part)
        return 0

    def to(self, host):
        return [r for r in self.requests if host in r[0]]

    def listens(self):
        """Each ListenBrainz batch's listens: (time, artist, title, album or None)."""
        out = []
        for _, _, body, _ in self.to('listenbrainz'):
            sent = json.loads(body)
            assert sent['listen_type'] == 'import'
            out.append([(x['listened_at'], x['track_metadata']['artist_name'], x['track_metadata']['track_name'],
                         x['track_metadata'].get('release_name')) for x in sent['payload']])
        return out

    def forms(self):
        """Each Last.fm call's parameters in the order sent, less api_sig and format, checked against its signature."""
        out = []
        for _, headers, body, _ in self.to('audioscrobbler'):
            assert not headers
            params = urllib.parse.parse_qsl(body, keep_blank_values=True, strict_parsing=True)
            *signed, (sig, digest), (fmt, json_) = params
            assert (sig, fmt, json_) == ('api_sig', 'format', 'json')
            assert signed == sorted(signed)  # sent in the signature's order
            assert digest == hashlib.md5((''.join(k + v for k, v in signed) + 'sec').encode()).hexdigest()
            out.append(dict(signed))
        return out


def line(artist='Art', title='Song', album='Album', length='200', rating='L', time='1700000000'):
    return f'{artist}\t{album}\t{title}\t1\t{length}\t{rating}\t{time}\t\n'.encode()


class Upload:
    """scrobble_start with its pthread caught, then the thread's worker run whole, then scrobble_poll."""
    def __init__(self, fw):
        self.fw, self.threads = fw, []
        fw.mock('fw_pthread_create', lambda t, attr, fn, arg, *_: self.threads.append(fn) or 0)
        self.start = fw.fn('scrobble_start', C.c_int)
        self.poll = fw.fn('scrobble_poll', C.c_int, C.POINTER(C.c_int))

    def run(self):
        """(start's answer, poll's, the scrobbles sent)."""
        started = self.start()
        if started != 1:
            return started, None, None
        sent = C.c_int(-1)
        assert self.poll(C.byref(sent)) == 0  # running
        C.CFUNCTYPE(C.c_void_p, C.c_void_p)(self.threads[-1])(None)
        result = self.poll(C.byref(sent))
        assert self.poll(C.byref(C.c_int())) == 0  # told once
        return started, result, sent.value


def upload(fw, log, values=ACCOUNT, reply=None, fail=()):
    config(fw, values)
    card = Card(fw, {LOG: log} if log is not None else {})
    card.fail |= set(fail)
    net = Net(fw, reply)
    return Upload(fw).run(), card, net


# The accounts and flags.

@pytest.mark.parametrize('values, want', (({}, 0), (LB_ONLY, 1), ({k: v for k, v in ACCOUNT.items() if k[1] != 'API_SECRET'}, 1),
                                          ({k: v for k, v in ACCOUNT.items() if k[0] == 'LASTFM'}, 2), (ACCOUNT, 3)))
def test_ready_is_listenbrainz_s_token_and_last_fm_s_four(fw, values, want):
    read = config(fw, values)
    assert fw.fn('scrobble_ready', C.c_int, C.POINTER(C.c_int))(None) == want
    assert set(read) == {INI}


def test_a_key_the_file_lacks_reads_empty_not_what_the_stack_held(fw):
    config(fw, ACCOUNT)
    assert fw.fn('scrobble_ready', C.c_int, C.POINTER(C.c_int))(None) == 3
    config(fw, {})
    assert fw.fn('scrobble_ready', C.c_int, C.POINTER(C.c_int))(None) == 0


@pytest.mark.parametrize('value, flag', (('1', 1), ('0', 0), ('2', 0), (None, 0), ('', 0)))
def test_a_flag_is_on_only_at_1(fw, value, flag):
    config(fw, {} if value is None else {('SCROBBLE', 'AUTO'): value})
    assert fw.fn('scrobble_flag', C.c_int, C.c_char_p)(b'AUTO') == flag
    assert fw.fn('scrobble_flag', C.c_int, C.c_char_p)(b'ALBUM_ARTIST') == 0  # another key's own


def test_percent_is_its_number(fw):
    config(fw, {('SCROBBLE', 'PERCENT'): '75'})
    assert fw.fn('scrobble_value', C.c_int, C.c_char_p)(b'PERCENT') == 75
    assert fw.fn('scrobble_value', C.c_int, C.c_char_p)(b'MISSING') == 0


# The UI thread's listens.

def test_a_listen_starts_the_log_with_its_header_once_under_the_lock(fw):
    card = Card(fw)
    append = fw.fn('scrobble_append', C.c_int, C.c_char_p, C.c_uint)
    first, second = line(title='One'), line(title='Two')
    append(first, len(first))
    append(second, len(second))
    assert card.files[LOG] == HEADER + first + second
    names = [n for n, _ in fw.calls() if n in ('fw_pthread_mutex_lock', 'fw_fopen', 'fw_fclose', 'fw_pthread_mutex_unlock')]
    assert names == ['fw_pthread_mutex_lock', 'fw_fopen', 'fw_fclose', 'fw_pthread_mutex_unlock'] * 2
    assert {m for p, m in card.opened} == {'a+b'}


@pytest.mark.parametrize('path', (LOG, ROOT_LOG))
def test_an_empty_log_gets_one_header_when_listening_resumes(fw, path):
    card = Card(fw, {path: b''})
    append = fw.fn('scrobble_append', C.c_int, C.c_char_p, C.c_uint)
    for title in ('One', 'Two'):
        entry = line(title=title)
        assert append(entry, len(entry)) == 1
    assert card.files == {path: HEADER + line(title='One') + line(title='Two')}


@pytest.mark.parametrize('fault', ('close', 'seek'))
def test_a_missed_lookup_and_failed_append_keep_the_queue_for_retry_and_upload(fw, fault):
    config(fw, LB_ONLY)
    first, second = line(title='One'), line(title='Two', time='1700000001')
    card = Card(fw, {LOG: HEADER + first})
    append = fw.fn('scrobble_append', C.c_int, C.c_char_p, C.c_uint)
    card.fail.add(f'lookup:{LOG}')  # the lookup fails but opening the log still works
    card.fail.add(fault)
    assert append(second, len(second)) == 0
    assert card.files == {LOG: HEADER + first} and not card.open
    card.fail.remove(fault)
    assert append(second, len(second)) == 1
    assert card.files[LOG] == HEADER + first + second

    card.fail.clear()
    net = Net(fw)
    assert Upload(fw).run() == (1, 1, 2)
    assert net.listens() == [[(1700000000, 'Art', 'One', 'Album'), (1700000001, 'Art', 'Two', 'Album')]]
    assert card.files == {LOG: HEADER, LOG + '.sent': first + second} and not card.open


def test_a_listen_the_card_can_t_take_still_lets_go_of_the_lock(fw):
    card = Card(fw)
    card.fail.add(f'open:{LOG}')
    append = fw.fn('scrobble_append', C.c_int, C.c_char_p, C.c_uint)
    assert append(line(), len(line())) == 0
    assert LOG not in card.files
    assert len(fw.calls('fw_pthread_mutex_lock')) == len(fw.calls('fw_pthread_mutex_unlock')) == 1


@pytest.mark.parametrize('fail', (f'write:{LOG}', 'close'))
def test_a_listen_the_card_takes_only_part_of_leaves_the_log_as_it_was(fw, fail):
    first, second = line(title='One'), line(title='Two')
    card = Card(fw, {LOG: HEADER + first})
    card.fail.add(fail)
    append = fw.fn('scrobble_append', C.c_int, C.c_char_p, C.c_uint)
    assert append(second, len(second)) == 0
    assert card.files[LOG] == HEADER + first  # no torn line for the next listen to join
    card.fail.clear()
    assert append(second, len(second)) == 1 and card.files[LOG] == HEADER + first + second
    assert len(fw.calls('fw_pthread_mutex_lock')) == len(fw.calls('fw_pthread_mutex_unlock')) == 2


@pytest.mark.parametrize('cut, sent', [(1, 2), (2, 2), (20, 1)], ids=['newline', 'last tab', 'middle'])
def test_a_listen_is_a_line_of_its_own_whatever_the_log_ended_with(fw, cut, sent):
    """A power cut, or an editor on a computer, leaves the last line without its end: it is ended first, so the listen
    after it is read, and one that lacked nothing else still counts."""
    first, second = line(title='One'), line(title='Two')
    log = HEADER + first[:-cut]
    card = Card(fw, {LOG: log})
    append = fw.fn('scrobble_append', C.c_int, C.c_char_p, C.c_uint)
    assert append(second, len(second)) == 1 and card.files[LOG] == log + b'\n' + second and not card.open
    assert append(second, len(second)) == 1 and card.files[LOG] == log + b'\n' + second * 2  # ended once
    result, card, net = upload(fw, log + b'\n' + second, LB_ONLY)
    assert result == (1, 1, sent)


def test_a_log_whose_last_line_can_t_be_ended_is_left_as_it_was(fw):
    first, second = line(title='One'), line(title='Two')
    card = Card(fw, {LOG: HEADER + first[:-1]})
    append = fw.fn('scrobble_append', C.c_int, C.c_char_p, C.c_uint)
    for fault in f'write:{LOG}', 'close':
        card.fail = {fault}
        assert append(second, len(second)) == 0 and card.files[LOG] == HEADER + first[:-1], fault
    card.fail = set()
    fw.mock('fw_fwrite', lambda data, size, n, f, *_: card.fwrite(data, size, n, f) if size * n > 1 else 0)  # its end alone
    assert append(second, len(second)) == 0 and card.files[LOG] == HEADER + first[:-1]
    fw.mock('fw_fwrite', card.fwrite)
    fw.mock('fw_fread', lambda *_: 0)  # its last byte can't be read: taken as whole, as before
    assert append(second, len(second)) == 1 and card.files[LOG] == HEADER + first[:-1] + second


@pytest.mark.parametrize('files', ({}, {LOG: b''}), ids=('missing', 'empty'))
@pytest.mark.parametrize('fault', (f'write:{LOG}', f'write+:{LOG}', 'close'), ids=('header', 'entry', 'close'))
def test_a_first_listen_the_card_can_t_take_leaves_no_log(fw, files, fault):
    card = Card(fw, files)
    card.fail.add(fault)
    append = fw.fn('scrobble_append', C.c_int, C.c_char_p, C.c_uint)
    assert append(line(), len(line())) == 0 and LOG not in card.files
    card.fail.clear()
    assert append(line(), len(line())) == 1 and card.files[LOG] == HEADER + line()


@pytest.mark.parametrize('fault', (f'write:{ROOT_LOG}', f'write+:{ROOT_LOG}', 'close'), ids=('header', 'entry', 'close'))
def test_a_failed_first_listen_keeps_the_desktop_log_in_use(fw, fault):
    other = HEADER + line(title='Other')
    card = Card(fw, {ROOT_LOG: b'', LOG: other})
    card.fail.add(fault)
    append = fw.fn('scrobble_append', C.c_int, C.c_char_p, C.c_uint)
    assert append(line(), len(line())) == 0
    assert card.files == {ROOT_LOG: b'', LOG: other} and not card.open
    card.fail.clear()
    assert append(line(), len(line())) == 1
    assert card.files == {ROOT_LOG: HEADER + line(), LOG: other} and not card.open


# read_all, which navigation.c shares.

def read_all(fw, path, limit):
    size = C.c_uint(99)
    p = fw.fn('read_all', C.c_void_p, C.c_char_p, C.c_uint, C.POINTER(C.c_uint))(path.encode(), limit, C.byref(size))
    data = C.string_at(p, size.value + 1) if p else None
    libc.free(p)
    return data, size.value


def test_read_all_is_the_bytes_and_a_nul(fw):
    Card(fw, {'/f': b'abc', '/empty': b''})
    assert read_all(fw, '/f', 3) == (b'abc\0', 3)
    assert read_all(fw, '/empty', 3) == (b'\0', 0)


@pytest.mark.parametrize('why', ('missing', 'over', 'short'))
def test_read_all_of_what_it_can_t_have_whole_is_nothing(fw, why):
    card = Card(fw, {'/f': b'abcd'})
    if why == 'short':
        card.fail.add('short')  # a card error part-way
    assert read_all(fw, '/g' if why == 'missing' else '/f', 3 if why == 'over' else 9) == (None, 0)
    assert not card.open  # closed whatever happened


# An upload.

def test_no_account_never_starts_and_the_log_stays(fw):
    (started, _, _), card, net = upload(fw, HEADER + line(), values={})
    assert started == -1 and not net.requests and card.files[LOG] == HEADER + line()
    assert not fw.calls('fw_pthread_create')


def test_no_log_is_nothing_to_send(fw):
    (started, result, sent), card, net = upload(fw, None)
    assert (started, result, sent) == (1, 1, 0) and not net.requests and not card.files


def test_both_services_get_each_listen_and_the_log_keeps_only_its_header(fw):
    log = HEADER + line('A', 'One', 'X', time='1700000001') + line('B', 'Two', '', '0', time='1700000002') + \
        line('C', 'Skipped', rating='S') + b'junk\n' + b'# a comment\n'
    (started, result, sent), card, net = upload(fw, log)
    assert (started, result, sent) == (1, 1, 2)
    assert net.listens() == [[(1700000001, 'A', 'One', 'X'), (1700000002, 'B', 'Two', None)]]  # no album, no release_name
    session, scrobble = net.forms()
    assert session == {'method': 'auth.getMobileSession', 'username': 'u', 'password': 'p&w', 'api_key': 'key'}
    assert scrobble == {'method': 'track.scrobble', 'sk': 'SK123', 'api_key': 'key', 'artist[0]': 'A', 'track[0]': 'One',
                        'album[0]': 'X', 'timestamp[0]': '1700000001', 'duration[0]': '200',
                        'artist[1]': 'B', 'track[1]': 'Two', 'timestamp[1]': '1700000002'}  # no length, no duration
    assert card.files[LOG] == HEADER
    assert card.files[LOG + '.sent'] == log[len(HEADER):].replace(b'# a comment\n', b'')  # every line taken but comments


def test_requests_carry_credentials_only_over_verified_tls(fw):
    _, _, net = upload(fw, HEADER + line())
    (url, headers, _, opts), = net.to('listenbrainz')
    assert url == LB_URL and headers == ['Authorization: Token tok', 'Content-Type: application/json']
    assert all(r[0] == FM_URL for r in net.to('audioscrobbler'))
    for _, _, _, opts in net.requests:
        assert (opts[64], opts[81], opts[10065]) == (1, 2, CA) and opts[99] == 1  # verify peer and host; no signals
        assert opts[78] > 0 and opts[13] >= opts[78]  # a connect timeout within the whole one
        assert 20108 not in opts  # no SSL_CTX_FUNCTION: libcurl's mbedTLS checks no dates, so past 2038 the chain still verifies


def test_json_escapes_quotes_backslashes_and_control_bytes(fw):
    _, _, net = upload(fw, HEADER + line('Say "hi" \\ \x01bye', 'T\x1fe', 'A\x7f'), values=LB_ONLY)
    assert net.listens() == [[(1700000000, 'Say "hi" \\  bye', 'T e', 'A\x7f')]]


def test_the_form_escapes_all_but_the_unreserved(fw):
    _, _, net = upload(fw, HEADER + line('A&B=C+D%E é/~-_.', 'T'))
    assert net.forms()[1]['artist[0]'] == 'A&B=C+D%E é/~-_.'
    body = net.to('audioscrobbler')[1][2]
    assert 'artist%5B0%5D=A%26B%3DC%2BD%25E%20%C3%A9%2F~-_.&' in body


def test_listens_go_in_batches_of_50_with_one_session(fw):
    log = HEADER + b''.join(line(f'A{i}', time=str(1700000000 + i)) for i in range(51))
    (_, result, sent), card, net = upload(fw, log)
    assert result == 1 and sent == 51 and [len(b) for b in net.listens()] == [50, 1]
    assert [f['method'] for f in net.forms()] == ['auth.getMobileSession', 'track.scrobble', 'track.scrobble']
    assert [t for b in net.listens() for t, *_ in b] == list(range(1700000000, 1700000051))


# A session key in the file (Link Last.fm saves it).

KEYED = {('LASTFM', 'USER'): 'u', ('LASTFM', 'SESSION_KEY'): 'SK9', ('LASTFM', 'API_KEY'): 'key',
         ('LASTFM', 'API_SECRET'): 'sec'}


@pytest.mark.parametrize('values, want', (
        (KEYED, 2), ({k: v for k, v in KEYED.items() if k[1] != 'USER'}, 2),  # the key needs no user
        ({**ACCOUNT, **KEYED}, 3),
        ({k: v for k, v in KEYED.items() if k[1] != 'API_KEY'}, 0),  # but both of the API pair, which sign each call
        ({k: v for k, v in KEYED.items() if k[1] != 'API_SECRET'}, 0),
        ({k: v for k, v in ACCOUNT.items() if k[0] == 'LASTFM' and k[1] != 'PASSWORD'}, 0)))  # neither: as before
def test_last_fm_is_ready_with_a_session_key_in_the_password_s_place(fw, values, want):
    config(fw, values)
    assert fw.fn('scrobble_ready', C.c_int, C.POINTER(C.c_int))(None) == want


def test_a_session_key_in_the_file_sends_the_batches_and_asks_for_no_session(fw):
    log = HEADER + b''.join(line(f'A{i}', time=str(1700000000 + i)) for i in range(51))
    (_, result, sent), card, net = upload(fw, log, KEYED)
    forms = net.forms()  # each call's signature checked too
    assert result == 1 and sent == 51 and card.files[LOG] == HEADER
    assert [f['method'] for f in forms] == ['track.scrobble', 'track.scrobble'] and all(f['sk'] == 'SK9' for f in forms)
    assert not any('username' in f or 'password' in f for f in forms)


def test_a_session_key_beside_a_password_is_the_one_used_and_the_password_stays_unsent(fw):
    (_, result, sent), _, net = upload(fw, HEADER + line(), {**ACCOUNT, **KEYED})
    assert result == 1 and sent == 1 and [f['method'] for f in net.forms()] == ['track.scrobble']
    assert not any('p%26w' in body for _, _, body, _ in net.requests)


def test_a_session_key_last_fm_refuses_fails_the_upload_and_the_password_is_not_tried_instead(fw):
    """A key the user revoked in Last.fm's settings (its error 9): the listens wait in the log, as after any refusal."""
    def revoked(url, body):
        if 'listenbrainz' in url:
            return 200, '{"status":"ok"}'
        return 403, '{"error":9,"message":"Invalid session key - Please re-authenticate"}'
    log = HEADER + line()
    (_, result, sent), card, net = upload(fw, log, {**ACCOUNT, **KEYED}, reply=revoked)
    assert result == -1 and sent == 0 and card.files[LOG] == log
    assert [f['method'] for f in net.forms()] == ['track.scrobble']


def app_pair(fw, key=b'appkey', secret=b'sec'):
    """Q2 Pod's own API pair, as a build with lastfm_app.h has it: the pad, then each value XORed with it."""
    rows = fw.var('scrobble__fm_app', (C.c_ubyte * 32) * 3)
    pad = hashlib.sha256(b'pad').digest()
    for row, value in zip(rows, (bytes(32), key.ljust(32, b'\0'), secret.ljust(32, b'\0'))):
        row[:] = bytes(a ^ b for a, b in zip(value, pad))


def test_a_card_without_its_own_api_pair_signs_with_q2_pods(fw):
    """A file with a session key and no API pair (Link Last.fm with Q2 Pod's pair saved it): the batches go signed
    with Q2 Pod's pair, which Net.forms checks against the secret 'sec'."""
    app_pair(fw)
    log = HEADER + line()
    (_, result, sent), card, net = upload(fw, log, {('LASTFM', 'SESSION_KEY'): 'SK9'})
    assert (result, sent) == (1, 1) and net.forms() == [dict(net.forms()[0], api_key='appkey', sk='SK9')]


def test_a_card_s_own_api_pair_wins_over_q2_pods(fw):
    app_pair(fw, key=b'other', secret=b'nope')
    (_, result, sent), _, net = upload(fw, HEADER + line(), {**ACCOUNT, **KEYED})
    assert (result, sent) == (1, 1) and [f['api_key'] for f in net.forms()] == ['key']


@pytest.mark.parametrize('values, linkable', [(LB_ONLY, 2), ({**LB_ONLY, **PAIR}, 1),
    ({**LB_ONLY, ('LASTFM', 'USER'): 'u', ('LASTFM', 'PASSWORD'): 'p'}, 2)])  # a password: Q2 Pod's pair signs none
def test_q2_pods_pair_alone_is_no_last_fm(fw, values, linkable):
    """With no session key, Q2 Pod's pair leaves ListenBrainz uploading on its own (the file's pair waits for its
    approval, -2), and only Link Last.fm in Network Services shows for it (linkable 2), not the Library's Upload Scrobbles."""
    app_pair(fw)
    got = C.c_int()
    config(fw, values)
    assert fw.fn('scrobble_ready', C.c_int, C.POINTER(C.c_int))(C.byref(got)) == 1 and got.value == linkable
    (started, result, sent), _, net = upload(fw, HEADER + line(), values)
    if linkable == 2:
        assert (started, result, sent) == (1, 1, 1) and net.to('listenbrainz') and not net.to('audioscrobbler')
    else:
        assert started == -2 and not net.requests


def test_a_line_still_being_written_stays_in_the_log(fw):
    partial = b'Art\tAl\tSo'
    (_, result, sent), card, _ = upload(fw, HEADER + line() + partial)
    assert result == 1 and sent == 1 and card.files[LOG] == HEADER + partial


def test_an_api_pair_awaiting_approval_keeps_the_batch_for_both_services(fw):
    values = {**LB_ONLY, ('LASTFM', 'USER'): 'u', ('LASTFM', 'API_KEY'): 'k', ('LASTFM', 'API_SECRET'): 's'}
    result, card, net = upload(fw, HEADER + line(), values=values)
    assert result == (-2, None, None) and not net.requests and card.files == {LOG: HEADER + line()}
    linkable = C.c_int()
    assert fw.fn('scrobble_ready', C.c_int, C.POINTER(C.c_int))(C.byref(linkable)) == 1 and linkable.value


def test_linking_a_card_without_the_file_writes_its_section_first(fw):
    """Q2 Pod's pair and no .scrobble.ini: save_session makes the file with its [LASTFM] header before stock's writer
    adds the key. With no Automatic Uploads setting the log stays on the card."""
    app_pair(fw, key=b'key', secret=b'sec')
    made = []
    fw.var('fw_errno', C.c_int).value = 2  # ENOENT
    fw.mock('fw_access', lambda path, mode, *_: -1)
    fw.mock('fw_fopen', lambda path, mode, *_: made.append([C.string_at(path), C.string_at(mode), b'']) or 0x6000)
    fw.mock('fw_fwrite', lambda p, size, n, f, *_: made[-1].__setitem__(2, made[-1][2] + C.string_at(p, size * n)) or n)
    fw.mock('fw_fclose', lambda f, *_: 0)
    link = Link(fw, {})
    assert link.poll() == 0 and link.writes == SAVED and link.linked()
    assert made[0] == [b'/mnt/mmc/.q2/data/scrobble.ini', b'wb', b'[LASTFM]\n']


def test_linking_over_a_file_that_cannot_be_looked_up_leaves_it_alone(fw):
    """A card error on the lookup doesn't say the file is missing: it is never opened to be written anew."""
    app_pair(fw, key=b'key', secret=b'sec')
    fw.var('fw_errno', C.c_int).value = 5  # EIO
    fw.mock('fw_access', lambda path, mode, *_: -1)
    link = Link(fw, {}, write='refused')
    assert link.poll() == 0 and link.shown() == REFUSED
    assert not [c for c in fw.calls('fw_fopen') if C.string_at(c[1][1]).startswith(b'w')]


def test_link_signs_both_calls_and_only_the_exchange_sends_the_token(fw):
    net = Net(fw, lambda url, body: (200, '{"token":"abc"}') if 'auth.getToken' in body else
              (403, '{"error":14}'))
    auth = fw.fn('scrobble_auth', C.c_int, C.c_char_p, C.c_char_p, C.c_char_p, C.c_char_p, C.c_uint)
    reply = C.create_string_buffer(1024)
    assert auth(b'key', b'sec', b'', reply, len(reply)) and json.loads(reply.value) == {'token': 'abc'}
    assert not auth(b'key', b'sec', b'abc', reply, len(reply)) and json.loads(reply.value) == {'error': 14}
    assert net.forms() == [{'api_key': 'key', 'method': 'auth.getToken'},
                           {'api_key': 'key', 'method': 'auth.getSession', 'token': 'abc'}]
    assert len(fw.calls('fw_curl_easy_init')) == len(fw.calls('fw_curl_easy_cleanup')) == 2


def test_last_fm_alone_sends_no_json(fw):
    values = {k: v for k, v in ACCOUNT.items() if k[0] == 'LASTFM'}
    (_, result, sent), _, net = upload(fw, HEADER + line(), values=values)
    assert result == 1 and sent == 1 and not net.to('listenbrainz') and len(net.forms()) == 2


def failing(when):
    def reply(url, body):
        code, text = Net.ok(url, body)
        return when(url, body, code, text)
    return reply


@pytest.mark.parametrize('why, reply', (
    ('a 500', failing(lambda url, body, code, text: (500, text) if 'listenbrainz' in url else (code, text))),
    ('an error in a 200', failing(lambda url, body, code, text: (200, '{"error":9,"message":"Invalid session key"}')
                                  if 'track.scrobble' in body else (code, text))),
    ('no session key', failing(lambda url, body, code, text: (200, '{"session":{}}') if 'getMobile' in body else (code, text))),
    ('no connection', failing(lambda url, body, code, text: (None, '')))))
def test_a_batch_a_service_refuses_stays_in_the_log(fw, why, reply):
    log = HEADER + line()
    (_, result, sent), card, _ = upload(fw, log, reply=reply)
    assert (result, sent) == (-1, 0) and card.files[LOG] == log and LOG + '.sent' not in card.files


@pytest.mark.parametrize('answer', [(503, '<html>Service Unavailable</html>'), (None, '')], ids=['a 503 page', 'no connection'])
def test_listens_last_fm_alone_misses_stay_until_it_has_them(fw, answer):
    """docs/internals.md: a batch counts as sent only when every configured service answered 200. The session key is in
    the file, so no sign-in fails first, and the answer holds no "error": to go by."""
    log = HEADER + line() + line('Bob', time='1700000001')
    config(fw, {**LB_ONLY, **KEYED})
    card, net, job = Card(fw, {LOG: log}), Net(fw), Upload(fw)
    net.reply = lambda url, body: answer if 'audioscrobbler' in url else Net.ok(url, body)
    assert job.run() == (1, -1, 0) and card.files == {LOG: log}
    net.reply = Net.ok
    assert job.run() == (1, 1, 2) and card.files[LOG] == HEADER
    assert (net.forms()[-1]['artist[0]'], net.forms()[-1]['artist[1]']) == ('Art', 'Bob')


@pytest.mark.parametrize('bad', [line(''), line(title=''), line(time='17000x0000'), line(time='17000 0000')],
                         ids=['no artist', 'no title', 'a letter in its time', 'a space in its time'])
def test_a_damaged_line_holds_up_no_other_listen(fw, bad):
    """A desktop's or a Rockbox player's log is taken too. Either service refuses a whole batch for a listen without a
    name or a time, so one such line left in would stop every upload after it. It leaves unsent, with the junk."""
    def strict(url, body):
        if 'listenbrainz' in url:
            try:
                listens = [(x['listened_at'], *x['track_metadata'].values()) for x in json.loads(body)['payload']]
            except ValueError:
                return 400, '{"code":400,"error":"Cannot parse JSON document"}'
            if not all(all(names[:2]) for _, *names in listens):
                return 400, '{"code":400,"error":"JSON document is missing a name."}'
        elif not all(v.isdigit() if k.startswith('timestamp') else v
                     for k, v in urllib.parse.parse_qsl(body, keep_blank_values=True) if not k.startswith('album')):
            return 400, '{"error":6,"message":"Invalid parameters"}'
        return Net.ok(url, body)

    log = HEADER + line('One') + bad + line('Two', time='1700000001')
    (_, result, sent), card, net = upload(fw, log, {**LB_ONLY, **KEYED}, reply=strict)
    assert (result, sent) == (1, 2) and [names for _, names, *_ in net.listens()[0]] == ['One', 'Two']
    assert card.files[LOG] == HEADER and bad in card.files[LOG + '.sent']


@pytest.mark.parametrize('code, result', ((4, -2), (26, -2), (8, -1), (11, -1), (16, -1), (29, -1)))
def test_a_password_last_fm_refuses_asks_for_the_link_and_a_passing_error_does_not(fw, code, result):
    """A refused auth.getMobileSession (a wrong password, or Last.fm no longer taking one) is scrobble_poll's -2, for
    Upload Scrobbles to open Link Last.fm; Last.fm busy or offline fails as any other try. Both keep the log, and the
    next upload starts without the refusal."""
    reply = failing(lambda url, body, c, text: (403, f'{{"error":{code},"message":"No"}}') if 'getMobile' in body
                    else (c, text))
    log = HEADER + line()
    (_, got, sent), card, net = upload(fw, log, reply=reply)
    assert (got, sent) == (result, 0) and card.files[LOG] == log and not net.to('listenbrainz')
    net.reply = Net.ok
    assert Upload(fw).run()[1:] == (1, 1)


def test_an_upload_with_no_connection_after_a_refused_login_was_linked_is_only_a_failure(fw):
    log = HEADER + line()
    refused = failing(lambda url, body, code, text: (403, '{"error":4,"message":"No"}') if 'getMobile' in body else (code, text))
    (_, result, _), card, net = upload(fw, log, reply=refused)
    assert result == -2  # Link Last.fm asks for an approval
    config(fw, {**ACCOUNT, ('LASTFM', 'SESSION_KEY'): 'SK9'})  # given
    net.reply = lambda url, body: (None, '')
    assert Upload(fw).run() == (1, -1, 0) and card.files[LOG] == log
    net.reply = Net.ok
    assert Upload(fw).run() == (1, 1, 1)


def utf8_only(url, body):
    """The services reading a body as their servers do: as UTF-8, a 400 when it isn't. ListenBrainz's submit-listens
    decodes the JSON so before reading it; Last.fm's form is %-escaped, and its bytes are read the same way."""
    data = body.encode('latin1')
    if 'audioscrobbler' in url:
        data = urllib.parse.unquote_to_bytes(data.decode('ascii'))
    try:
        data.decode('utf-8')
    except UnicodeDecodeError:
        return 400, '{"code":400,"error":"Cannot parse JSON document"}'
    return Net.ok(url, body)


@pytest.mark.parametrize('time, sent', [('1', 1), ('3600', 1), ('1033430399', 1), ('1033430400', 2), ('01033430400', 1), ('4294967295', 2)])
def test_a_listen_from_before_listenbrainz_s_first_day_holds_up_no_other(fw, time, sent):
    """ListenBrainz refuses a whole batch for one listen before October 2002 (its LISTEN_MINIMUM_TS), as a player logs with
    its clock unset; a refused batch stays, so every upload after stopped at it. The line leaves unsent, with the junk."""
    def dated(url, body):
        if url == LB_URL and any(listen['listened_at'] < 1033430400 for listen in json.loads(body)['payload']):
            return 400, '{"code":400,"error":"Value for key listened_at is too low."}'
        return Net.ok(url, body)

    old, new = line(title='Old', time=time), line(title='New', time='1700000001')
    (_, result, count), card, net = upload(fw, HEADER + old + new, reply=dated)
    assert (result, count) == (1, sent) and card.files[LOG] == HEADER
    assert old in card.files[LOG + '.sent'] and new in card.files[LOG + '.sent']


def test_a_name_cut_inside_a_character_goes_up_without_it(fw):
    """A tag stock kept 255 bytes of, its last character cut: the batch went up as it was, ListenBrainz refused it,
    and a refused batch stays, so every upload after stopped at it. The name goes up whole-charactered now, to both
    services, and Last.fm's signature is over what is sent (forms() checks it)."""
    credit = '、'.join(['高坂穂乃果(CV.新田恵海)'] * 9).encode()[:255]  # inside 乃: not UTF-8
    assert credit.decode('utf-8', 'ignore').encode() != credit
    log = HEADER + credit + b'\tAlbum\tSong\t1\t200\tL\t1700000000\t\n' + line(title='Later')
    (_, result, sent), card, net = upload(fw, log, reply=utf8_only)
    assert (result, sent) == (1, 2) and card.files[LOG] == HEADER
    whole = credit.decode('utf-8', 'ignore')
    assert [x[1].encode('latin1').decode() for x in net.listens()[0]] == [whole, 'Art']
    assert (net.forms()[1]['artist[0]'], net.forms()[1]['track[1]']) == (whole, 'Later')


def echoed(url, body):
    """Last.fm's replies, which echo names: auth.getMobileSession's the account's, track.scrobble's each listen's (a
    one-listen batch's is an object, not a list)."""
    form = dict(urllib.parse.parse_qsl(body))
    if 'auth.getMobileSession' in body:
        return 200, json.dumps({'session': {'name': form['username'], 'key': 'SK123', 'subscriber': 0}}, separators=(',', ':'))
    if 'track.scrobble' not in body:
        return Net.ok(url, body)
    names = [{k: {'corrected': '0', '#text': form.get(f'{k}[{i}]', '')} for k in ('artist', 'album', 'track')} |
             {'ignoredMessage': {'code': '0', '#text': ''}, 'timestamp': form[f'timestamp[{i}]']}
             for i in range(sum(k.startswith('timestamp[') for k in form))]
    reply = {'scrobble': names[0] if len(names) == 1 else names, '@attr': {'accepted': len(names), 'ignored': 0}}
    return 200, json.dumps({'scrobbles': reply}, ensure_ascii=False, separators=(',', ':'))


@pytest.mark.parametrize('names', (('error', 'Song', 'Album'), ('Art', 'error', 'Album'), ('Art', 'Song', 'error'),
                                   ('Say "error": 9', 'Song', 'Album')))  # escaped in the echo, no key
def test_a_listen_named_error_is_sent_and_retired(fw, names):
    """Only Last.fm's "error" key is a refusal: a name it echoes once held every later upload back behind it."""
    artist, title, album = names
    log = HEADER + line(artist, title, album) + line(time='1700000001')
    (_, result, sent), card, net = upload(fw, log, reply=echoed)
    assert (result, sent) == (1, 2) and card.files[LOG] == HEADER and card.files[LOG + '.sent'] == log[len(HEADER):]
    assert net.forms()[1]['artist[0]'] == artist


def test_an_account_named_error_gets_its_session(fw):
    (_, result, sent), _, net = upload(fw, HEADER + line(), {**ACCOUNT, ('LASTFM', 'USER'): 'error'}, reply=echoed)
    assert (result, sent) == (1, 1) and net.forms()[1]['sk'] == 'SK123'


def test_the_second_batch_refused_keeps_it_and_retires_the_first(fw):
    log = HEADER + b''.join(line(f'A{i}', time=str(1700000000 + i)) for i in range(60))
    batches = []

    def reply(url, body):
        if 'listenbrainz' in url:
            batches.append(body)
        return (500, '') if len(batches) == 2 and 'listenbrainz' in url else Net.ok(url, body)
    (_, result, sent), card, _ = upload(fw, log, reply=reply)
    assert (result, sent) == (-1, 50)
    assert card.files[LOG] == HEADER + log[len(HEADER):].split(b'\n', 50)[50]
    assert card.files[LOG + '.sent'].count(b'\n') == 50


def test_a_listen_logged_during_a_refused_batch_follows_it_on_retry(fw):
    config(fw, LB_ONLY)
    first = b''.join(line(f'A{i}', time=str(1700000000 + i)) for i in range(50))
    pending = line('Pending', time='1700000050')
    latest = line('Latest', time='1700000051')
    card = Card(fw, {LOG: HEADER + first + pending})
    append = fw.fn('scrobble_append', C.c_int, C.c_char_p, C.c_uint)

    def reply(url, body):
        if len(net.requests) == 2:  # the next listen arrives while the service considers the last batch
            append(latest, len(latest))
            return 500, ''
        return Net.ok(url, body)

    net = Net(fw, reply)
    job = Upload(fw)
    assert job.run() == (1, -1, 50)
    assert card.files[LOG] == HEADER + pending + latest and card.files[LOG + '.sent'] == first
    assert job.run() == (1, 1, 2)
    assert card.files[LOG] == HEADER and card.files[LOG + '.sent'] == first + pending + latest
    assert job.run() == (1, 1, 0)
    batches = net.listens()
    assert [len(batch) for batch in batches] == [50, 1, 2]
    assert batches[1] == [(1700000050, 'Pending', 'Song', 'Album')]
    assert batches[2] == batches[1] + [(1700000051, 'Latest', 'Song', 'Album')]


@pytest.mark.parametrize('cut', [0, 4096, 'growth'])
def test_a_mismatch_copying_unsent_bytes_leaves_both_logs_alone(fw, cut):
    prefix, previous = HEADER + line(), line('Previous')
    card = Card(fw, {LOG: prefix + b'a' * 4097, LOG + '.sent': previous})

    def read(out, size, count, f, *_):
        path, at, _ = card.open[f]
        if path == LOG and at >= len(prefix):
            if cut == 'growth' and at == len(prefix):
                card.files[LOG] += b'b'
            elif at - len(prefix) == cut:
                return 0  # EOF without ferror, possibly after one full buffer
        return card.fread(out, size, count, f)

    fw.mock('fw_fread', read)
    assert fw.fn('scrobble__retire', C.c_int, C.c_uint)(len(prefix)) == 0
    expected = prefix + b'a' * 4097 + (b'b' if cut == 'growth' else b'')
    assert card.files == {LOG: expected, LOG + '.sent': previous}
    assert (LOG + '.sent', 'ab') not in card.opened and not card.open


def test_short_reads_that_copy_the_whole_unsent_listen_still_retire_the_batch(fw):
    first, pending = line(), line('Pending')
    prefix = HEADER + first
    card = Card(fw, {LOG: prefix + pending})

    def read(out, size, count, f, *_):
        if card.open[f][1] >= len(prefix):
            count = min(count, 7)
        return card.fread(out, size, count, f)

    fw.mock('fw_fread', read)
    assert fw.fn('scrobble__retire', C.c_int, C.c_uint)(len(prefix)) == 1
    assert card.files == {LOG: HEADER + pending, LOG + '.sent': first}


def test_a_listen_added_during_upload_survives_an_early_eof_and_retry(fw):
    config(fw, LB_ONLY)
    first, latest = line('First'), line('Latest', time='1700000001')
    card = Card(fw, {LOG: HEADER + first})
    append = fw.fn('scrobble_append', C.c_int, C.c_char_p, C.c_uint)

    def reply(url, body):
        if len(net.requests) == 1:
            append(latest, len(latest))
        return Net.ok(url, body)

    def read(out, size, count, f, *_):
        if card.open[f][:2] == [LOG, len(HEADER + first)] and card.files[LOG].endswith(latest):
            return 0
        return card.fread(out, size, count, f)

    net, job = Net(fw, reply), Upload(fw)
    fw.mock('fw_fread', read)
    assert job.run() == (1, -1, 1)
    assert card.files == {LOG: HEADER + first + latest}
    fw.mock('fw_fread', card.fread)
    assert job.run() == (1, 1, 2)
    assert net.listens() == [[(1700000000, 'First', 'Song', 'Album')],
                             [(1700000000, 'First', 'Song', 'Album'), (1700000001, 'Latest', 'Song', 'Album')]]
    assert card.files == {LOG: HEADER, LOG + '.sent': first + latest}


@pytest.mark.parametrize('fail', ('eof', 'close'))
def test_a_sent_list_that_fails_midway_keeps_the_whole_log(fw, fail):
    """The log's second read stops short of what was uploaded, or .sent's last write fails: nothing is dropped."""
    log = HEADER + line()
    card = Card(fw, {LOG: log})

    def fread(out, size, count, f, *_):
        return 0 if card.open[f][1] < len(log) and len(fw.calls('fw_fopen')) > 2 else card.fread(out, size, count, f)

    def fclose(f, *_):
        path = card.open[f][0]
        card.fclose(f)
        return -1 if path.endswith('.sent') else 0
    fw.mock(*(('fw_fread', fread) if fail == 'eof' else ('fw_fclose', fclose)))
    assert fw.fn('scrobble__retire', C.c_int, C.c_uint)(len(log)) == 0
    assert card.files == {LOG: log}


@pytest.mark.parametrize('fault', ['read', 'write', 'rename'])
@pytest.mark.parametrize('previous', [None, b'', line('Already sent')])
def test_a_failed_retirement_rolls_back_the_archive_before_retry(fw, fault, previous):
    config(fw, LB_ONLY)
    rows = b''.join(line(f'Artist{i}', 'T' * 80, time=str(1700000000 + i)) for i in range(45))
    log, archive = HEADER + rows, LOG + '.sent'
    before = {LOG: log}
    if previous is not None:
        before[archive] = previous
    card = Card(fw, before)
    Net(fw)
    job = Upload(fw)

    def read(out, size, count, f, *_):
        if card.open[f][:2] == [LOG, 4096] and any(v[0] == archive for v in card.open.values()):
            return 0  # the first piece has already ended partway through a listen
        return card.fread(out, size, count, f)

    if fault == 'read':
        fw.mock('fw_fread', read)
    else:
        card.fail.add('rename' if fault == 'rename' else f'write+:{archive}')
    assert job.run() == (1, -1, 45) and card.files == before and not card.open
    fw.mock('fw_fread', card.fread)
    card.fail.clear()
    assert job.run() == (1, 1, 45)
    assert card.files == {LOG: HEADER, archive: (previous or b'') + rows}


def at_most(size):
    """The artist's length that makes line()'s line size bytes, its newline aside."""
    return size - len(line('')) + 1


@pytest.mark.parametrize('big, sent', (('"' * at_most(2560), 50),  # 2 bytes each escaped, at the 2560-byte cap
                                       ('a' * (BODY_MAX // 50), 0)))  # over the cap: 50 would overrun the JSON body
def test_a_batch_fits_its_json_body_and_a_line_too_big_for_it_is_retired_unsent(fw, big, sent):
    log = HEADER + b''.join(line(big, time=str(1700000000 + i)) for i in range(50))
    (_, result, got), card, net = upload(fw, log, values=LB_ONLY)
    assert (result, got) == (1, sent) and len(net.requests) == (1 if sent else 0)
    assert card.files[LOG] == HEADER and card.files[LOG + '.sent'].count(b'\n') == 50  # gone, not blocking


@pytest.mark.parametrize('one, sent', ((line('&' * 2538, album='&', title='&', length='1', time='1033430400'), 50),  # all sent fields escaped, at the cap
                                       (line('&' * (BODY_MAX // 50 // 3)), 0)))  # over the cap: the form would overrun
def test_a_batch_fits_its_form_and_a_line_too_big_for_it_is_retired_unsent(fw, one, sent):
    log = HEADER + one * 50
    values = {k: v for k, v in ACCOUNT.items() if k[0] == 'LASTFM'}
    (_, result, got), card, net = upload(fw, log, values=values)
    assert (result, got) == (1, sent)
    assert [f['method'] for f in net.forms()] == (['auth.getMobileSession', 'track.scrobble'] if sent else [])
    assert card.files[LOG] == HEADER and card.files[LOG + '.sent'].count(b'\n') == 50


@pytest.mark.parametrize('size, sent', ((2560, 2), (2561, 1)))
def test_a_line_over_2560_bytes_is_retired_unsent(fw, size, sent):
    long = line('a' * at_most(size))
    log = HEADER + long + line(time='1700000001')
    (_, result, got), card, net = upload(fw, log, values=LB_ONLY)
    assert len(long) == size + 1 and (result, got) == (1, sent) and [len(b) for b in net.listens()] == [sent]
    assert card.files[LOG] == HEADER and long in card.files[LOG + '.sent']


def long_lines(n):
    """n listens of about 1 KB, each its own time."""
    return [line('a' * 1000, time=str(1700000000 + i)) for i in range(n)]


def test_one_upload_takes_a_log_of_several_megabytes_a_window_at_a_time(fw):
    lines = long_lines(5 * (1 << 20) // 2 // len(line('a' * 1000)))  # two and a half windows
    (_, result, sent), card, net = upload(fw, HEADER + b''.join(lines), values=LB_ONLY)
    assert (result, sent) == (1, len(lines)) and sum(map(len, net.listens())) == len(lines)
    assert card.files[LOG] == HEADER and card.files[LOG + '.sent'] == b''.join(lines)
    assert [p for p, m in card.opened].count(LOG + '.tmp') == 3  # a rewrite a window


def test_a_window_with_nothing_to_send_does_not_end_the_upload(fw):
    skipped = line(rating='S') * ((1 << 20) // len(line(rating='S')) + 10)  # past the first window
    (_, result, sent), card, _ = upload(fw, HEADER + skipped + line() * 3, values=LB_ONLY)
    assert (result, sent) == (1, 3) and card.files[LOG] == HEADER


def test_a_batch_refused_in_a_later_window_keeps_the_rest_and_the_earlier_windows_stay_sent(fw):
    lines = long_lines(3 * (1 << 20) // 2 // len(line('a' * 1000)))  # a window and a half
    last = lines[-1].split(b'\t')[6].decode()

    def reply(url, body):
        return (500, '') if last in body else Net.ok(url, body)
    (_, result, sent), card, _ = upload(fw, HEADER + b''.join(lines), values=LB_ONLY, reply=reply)
    assert result == -1 and (1 << 20) // len(lines[0]) < sent < len(lines)  # past the first window, short of the end
    assert card.files[LOG] == HEADER + b''.join(lines[sent:]) and card.files[LOG + '.sent'] == b''.join(lines[:sent])


def test_usb_storage_between_two_windows_ends_the_upload_and_the_next_one_goes_on(fw):
    """A computer takes the card (system.c card_away) while a long log goes up: the upload touches it no more and says it
    failed, and with the card back the next one sends the rest."""
    lines = long_lines(3 * (1 << 20) // 2 // len(line('a' * 1000)))  # a window and a half
    config(fw, LB_ONLY)
    card, net, job = Card(fw, {LOG: HEADER + b''.join(lines)}), Net(fw), Upload(fw)
    away = []

    def fsync(f, *_):
        if card.open[f][:3:2] == [LOG, None] and not away:  # the first window's end, the log just replaced
            away.append(len(card.opened))
            fw.fn('scrobble_card_away', None)()
        return 0
    fw.mock('fw_fsync', fsync)
    started, result, sent = job.run()
    assert (started, result) == (1, -1) and 0 < sent < len(lines) and len(card.opened) == away[0]
    assert card.files[LOG] == HEADER + b''.join(lines[sent:])
    assert job.run() == (1, 1, len(lines) - sent) and card.files[LOG] == HEADER
    assert sum(map(len, net.listens())) == len(lines)


def test_a_megabyte_with_no_newline_is_dropped_as_junk(fw):
    log = HEADER + b'x' * (1 << 20) + b'\n' + line()
    (_, result, sent), card, _ = upload(fw, log, values=LB_ONLY)
    assert (result, sent) == (1, 1) and card.files[LOG] == HEADER  # the junk's rest skipped, line() sent


@pytest.mark.parametrize('tail, sent', ((2560, 0), (2561, 1)))
def test_a_full_window_s_cut_line_over_2560_bytes_is_junk(fw, tail, sent):
    fill = (1 << 20) - len(HEADER) - tail
    log = HEADER + b'#' * (fill - 1) + b'\n' + b'x' * tail + line()  # the window ends tail bytes into a line
    (_, result, got), card, net = upload(fw, log, values=LB_ONLY)
    assert (result, got) == (1, sent) and card.files[LOG] == HEADER  # waits, then too long; or its head dropped


@pytest.mark.parametrize('fail', (f'open:{LOG}.tmp', f'write:{LOG}.tmp', f'write+:{LOG}.tmp', 'readerr', 'sync', 'close',
                                  f'open:{LOG}.sent', f'write:{LOG}.sent', 'rename'))
def test_a_log_rewrite_that_fails_keeps_the_listens(fw, fail):
    log = HEADER + line() + b'Art\tAl'  # a line still being written, for the copy-through
    (_, result, sent), card, _ = upload(fw, log, fail=[fail])
    assert (result, sent) == (-1, 1) and card.files[LOG] == log and LOG + '.tmp' not in card.files  # sent, but kept to send again


def test_a_line_with_more_fields_than_the_log_has_is_still_a_listen(fw):
    (_, result, sent), card, net = upload(fw, HEADER + line()[:-1] + b'mbid' + b'\tmore' * 40 + b'\n', values=LB_ONLY)
    assert (result, sent) == (1, 1) and net.listens() == [[(1700000000, 'Art', 'Song', 'Album')]]


@pytest.mark.parametrize('call', ['fw_fflush', 'fw_fsync', 'fw_fclose'])
@pytest.mark.parametrize('file', ['.tmp', '.sent'])
def test_the_log_is_replaced_only_once_both_its_files_are_on_the_card(fw, file, call):
    """docs/internals.md: the rest of the log is written and synced, then .sent, and only then does the rename drop what
    was sent. One of the two that fails at any step keeps the log."""
    config(fw, LB_ONLY)
    log = HEADER + line() + b'Art\tAl'
    card = Card(fw, {LOG: log})
    Net(fw)

    def step(f, *_):
        failed = card.open[f][0] == LOG + file
        if call == 'fw_fclose':
            card.fclose(f)
        return -failed
    fw.mock(call, step)
    assert Upload(fw).run() == (1, -1, 1) and card.files == {LOG: log}


def test_the_rewrite_holds_the_lock_and_writes_the_new_log_before_sent(fw):
    log = HEADER + line()
    upload(fw, log)
    names = [(n, C.string_at(a[0]).decode() if n == 'fw_fopen' else '') for n, a in fw.calls()
             if n in ('fw_pthread_mutex_lock', 'fw_pthread_mutex_unlock', 'fw_fopen', 'fw_rename')]
    assert names[-7:] == [('fw_pthread_mutex_lock', ''), ('fw_fopen', LOG), ('fw_fopen', LOG + '.tmp'), ('fw_fopen', LOG + '.sent'),
                          ('fw_rename', ''), ('fw_fopen', LOG), ('fw_pthread_mutex_unlock', '')]
    syncs = [n for n, _ in fw.calls() if n in ('fw_fsync', 'fw_rename')]
    assert syncs == ['fw_fsync', 'fw_fsync', 'fw_rename', 'fw_fsync']


def test_a_second_start_while_one_runs_is_refused(fw):
    config(fw, ACCOUNT)
    Card(fw)
    Net(fw)
    up = Upload(fw)
    assert up.start() == 1 and up.start() == 0 and len(up.threads) == 1


def test_no_thread_is_no_upload(fw):
    config(fw, ACCOUNT)
    Card(fw)
    fw.mock('fw_pthread_create', lambda *_: 11)  # EAGAIN
    assert fw.fn('scrobble_start', C.c_int)() == -1
    assert fw.fn('scrobble_poll', C.c_int, C.POINTER(C.c_int))(C.byref(C.c_int())) == 0  # nothing to report


class Fm(C.Structure):
    """lastfm_link.c's fm: Link Last.fm's page."""
    _fields_ = [('page', C.c_void_p), ('code', C.c_void_p), ('status', C.c_void_p), ('button', C.c_void_p),
                ('thread', C.c_ulong), ('running', C.c_int), ('finished', C.c_int), ('api', C.c_char * 256),
                ('secret', C.c_char * 256), ('token', C.c_char * 64), ('session', C.c_char * 64),
                ('previous', C.c_char * 256), ('error', C.c_int)]


@pytest.mark.parametrize('made, said', [(1, 'Scan and approve on your phone'), (-1, 'Could not display the code')])
def test_link_last_fm_shows_its_code_once_stock_made_it(fw, made, said):
    """A request token come back: the code is shown once stock's toolsMakeQrcode wrote it, which it says above 0 (-1
    when it couldn't). 1.9.6 took 0 for written, so every code failed and the page offered Retry."""
    fm = fw.var('lastfm_link__fm', Fm)
    fm.page, fm.code, fm.status, fm.button, fm.finished, fm.api, fm.token = 77, 78, 79, 80, 1, b'key', b'tok'
    text = {}
    fw.mock('window_manager_get_top_window', lambda *_: 77)
    fw.mock('fw_open', lambda *_: 5)
    fw.mock('toolsMakeQrcode', lambda *_: made)
    fw.mock('widget_set_text_utf8', lambda w, s, *_: text.__setitem__(w, C.string_at(s).decode()))
    assert fw.fn('lastfm_link__link_poll', C.c_int, C.c_void_p)(None) == 0
    assert text[79] == said and fm.token == (b'tok' if made > 0 else b'')


@pytest.mark.parametrize('failing, answer, made', [
    ('fw_open', -1, 0),  # the name is taken or /tmp is full: stock must not write to a file that isn't ours
    ('fw_close', -1, 0),
    ('widget_load_image', 1, 1),  # the PNG is written, but the page can't load it
], ids=['not created', 'not closed', 'not loaded'])
def test_link_last_fm_offers_retry_when_its_code_file_cannot_be_made_or_loaded(fw, failing, answer, made):
    """The code's PNG is claimed first (an exclusive create, then closed) so stock writes only a file of ours, then
    made and loaded. Whichever step fails, the page says so and offers Retry, and drops the request token it couldn't
    show: Retry asks for a new one."""
    fm = fw.var('lastfm_link__fm', Fm)
    fm.page, fm.code, fm.status, fm.button, fm.finished, fm.api, fm.token = 77, 78, 79, 80, 1, b'key', b'tok'
    text = {}
    fw.mock('window_manager_get_top_window', lambda *_: 77)
    fw.mock('fw_open', lambda *_: 5)
    fw.mock('toolsMakeQrcode', lambda *_: 1)
    fw.mock(failing, lambda *_: answer)
    fw.mock('widget_set_text_utf8', lambda w, s, *_: text.__setitem__(w, C.string_at(s).decode()))
    assert fw.fn('lastfm_link__link_poll', C.c_int, C.c_void_p)(None) == 0
    assert (text[79], text[80], fm.token) == ('Could not display the code', 'Retry', b'')
    assert len(fw.calls('toolsMakeQrcode')) == made


SAVED = [(INI, 'LASTFM', 'SESSION_KEY', 'new')]
REFUSED = ('Could not save to this card', 'Retry')


class Link:
    """Link Last.fm's page on top, its request answered (fm's fields as given, a session key 'new' by default), and
    .scrobble.ini by (section, key) as stock's toolsReadConfig and toolsWriteConfig see it. write: 'saves', 'refused'
    (stock's nonzero) or 'cut' (written short). What followed: the INI writes, the page's status and button texts,
    toasts, navigator_back and the threads started (an upload's)."""
    def __init__(self, fw, ini, write='saves', usb=False, **fields):
        self.fw, self.ini, self.write = fw, dict(ini), write
        self.writes, self.text, self.toasts, self.threads = [], {}, [], []
        self.fm = fw.var('lastfm_link__fm', Fm)
        state = {**dict(page=77, code=78, status=79, button=80, running=1, finished=1, api=b'key', secret=b'sec',
                        token=b'tok', session=b'new'), **fields}
        for name, value in state.items():
            setattr(self.fm, name, value)
        config(fw, self.ini)
        fw.var('g_wififlag', C.c_ubyte).value = 1
        fw.mock('toolsWriteConfig', self.put)
        fw.mock('navigator_window_is_exist', lambda name, *_: usb and C.string_at(name) == b'usbmode_page')
        fw.mock('window_manager_get_top_window', lambda *_: 77)
        fw.mock('widget_set_text_utf8', lambda w, s, *_: self.text.__setitem__(w, C.string_at(s).decode()))
        fw.mock('navigator_to_with_context', lambda path, info, *_: self.toasts.append(C.string_at(info + 8).decode()))
        fw.mock('widget_get_prop_str', lambda w, name, default, *_: default)  # Smart Wi-Fi asks the top page's name
        fw.mock('get_wifisignal', lambda *_: 1)
        fw.mock('fw_pthread_create', lambda t, attr, fn, arg, *_: self.threads.append(fn) or 0)

    def put(self, path, section, key, value, *_):
        self.writes.append(tuple(C.string_at(a).decode() for a in (path, section, key, value)))
        if self.write != 'refused':
            self.ini[self.writes[-1][1:3]] = self.writes[-1][3][:-1 if self.write == 'cut' else None]
        return self.write == 'refused'

    def poll(self):
        return self.fw.fn('lastfm_link__link_poll', C.c_int, C.c_void_p)(None)

    def shown(self):
        return self.text.get(79), self.text.get(80)

    def linked(self, uploading=False):
        """The page left after saving the key, with an upload only when enabled."""
        return len(self.fw.calls('navigator_back')) == 1 and self.shown() == (None, None) and \
            self.toasts == ['Uploading scrobbles' if uploading else 'Done'] and len(self.threads) == int(uploading)


@pytest.mark.parametrize('auto', [None, '0', '1'])
def test_linking_keeps_both_services_listens_for_a_manual_upload_unless_automatic_uploads_are_on(fw, auto):
    log = HEADER + line()
    card, net = Card(fw, {INI: b'', LOG: log}), Net(fw)
    link = Link(fw, {**PAIR, **LB_ONLY})
    if auto is not None:
        link.ini['SCROBBLE', 'AUTO'] = auto
    assert link.poll() == 0 and link.writes == SAVED and link.linked(uploading=auto == '1')
    if auto != '1':
        assert card.files[LOG] == log and not net.requests
        fw.fn('upload_scrobbles', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    worker, = link.threads
    C.CFUNCTYPE(C.c_void_p, C.c_void_p)(worker)(None)
    assert net.listens() == [[(1700000000, 'Art', 'Song', 'Album')]]
    form, = net.forms()
    assert form['method'] == 'track.scrobble' and form['sk'] == 'new' and card.files[LOG] == HEADER


def test_switching_wifi_off_before_last_fm_replies_saves_the_key_without_uploading(fw):
    link = Link(fw, {**PAIR, ('SCROBBLE', 'AUTO'): '1'})
    fw.var('g_wififlag', C.c_ubyte).value = 0  # the signal bars still show
    assert link.poll() == 0 and link.writes == SAVED and link.linked()


@pytest.mark.parametrize('there, used', [((OLD_INI,), OLD_INI), ((OLD_INI, INI), INI), ((INI,), INI)], ids=['root', 'both', 'moved'])
def test_the_accounts_are_read_and_saved_in_the_file_the_card_has(fw, there, used):
    """docs/internals.md, Card layout: one whose move failed is used where it is, and the copy under .q2/ comes first."""
    fw.var('fw_errno', C.c_int).value = 2
    fw.mock('fw_access', lambda path, *_: 0 if C.string_at(path).decode() in there else -1)
    link = Link(fw, PAIR)
    read = config(fw, link.ini)
    assert link.poll() == 0 and link.writes == [(used, 'LASTFM', 'SESSION_KEY', 'new')]
    assert fw.fn('scrobble_ready', C.c_int, C.POINTER(C.c_int))(None) == 2
    assert fw.fn('scrobble_auto_set', C.c_int, C.c_int)(1) == 1 and link.writes[1:] == [(used, 'SCROBBLE', 'AUTO', '1')]
    assert fw.fn('scrobble_flag', C.c_int, C.c_char_p)(b'AUTO') == 1 and {p for p in read if p.endswith('scrobble.ini')} == {used}


@pytest.mark.parametrize('ini, previous, usb, write, writes, linked', [
    ({}, b'', False, 'saves', SAVED, True),  # the first link: written, read back, then the upload
    ({('LASTFM', 'SESSION_KEY'): 'old'}, b'old', False, 'saves', SAVED, True),  # over the key the page opened with
    ({('LASTFM', 'SESSION_KEY'): 'new'}, b'', False, 'saves', [], True),  # already there: nothing written
    ({('LASTFM', 'API_KEY'): 'other'}, b'', False, 'saves', [], False),  # the pair changed since: the key is another's
    ({('LASTFM', 'API_SECRET'): 'other'}, b'', False, 'saves', [], False),
    ({}, b'', True, 'saves', [], False),  # USB storage has the card
    ({('LASTFM', 'SESSION_KEY'): 'theirs'}, b'', False, 'saves', [], False),  # another key saved meanwhile stays
    ({}, b'', False, 'refused', SAVED, False),  # the writer failed
    ({}, b'', False, 'cut', SAVED, False),  # read back, it isn't the key
], ids=['first', 'replaced', 'already saved', 'api key changed', 'secret changed', 'usb storage', 'changed meanwhile',
        'write refused', 'read back differs'])
def test_a_session_key_is_saved_and_uploads_start_only_when_it_reads_back(fw, ini, previous, usb, write, writes,
                                                                          linked):
    """Done's exchange came back with a key. save_session writes it only while the card's API pair is the page's,
    the card isn't USB storage's and the key there is still the one the page opened with (previous), and counts it
    saved once it reads back. With Automatic Uploads on, the upload starts then. Each refusal differs from the first
    row by that one condition."""
    link = Link(fw, {**PAIR, **ini, ('SCROBBLE', 'AUTO'): '1'}, write=write, usb=usb, previous=previous)
    assert link.poll() == 0 and link.writes == writes and link.fm.running == 0
    if linked:
        assert link.linked(uploading=True) and link.ini[('LASTFM', 'SESSION_KEY')] == 'new'
    else:
        assert link.shown() == REFUSED and not fw.calls('navigator_back') and not link.toasts and not link.threads
        if write != 'cut':
            assert link.ini.get(('LASTFM', 'SESSION_KEY')) == ini.get(('LASTFM', 'SESSION_KEY'))
    assert len(fw.calls('fw_pthread_join')) == 1


def test_retry_after_a_failed_save_saves_the_same_key_without_asking_last_fm_again(fw):
    link = Link(fw, PAIR, write='refused')
    assert link.poll() == 0 and link.shown() == REFUSED
    link.write, link.text = 'saves', {}
    assert fw.fn('lastfm_link__proceed', C.c_int, C.c_void_p, C.c_void_p)(None, None) == 0  # Retry's press
    assert link.writes == SAVED * 2 and link.linked()  # no new request


@pytest.mark.parametrize('token, error, said, kept', [
    (b'tok', 4, ('This code is no longer valid', 'New code'), b''),  # refused or expired: a new code
    (b'tok', 15, ('This code is no longer valid', 'New code'), b''),
    (b'tok', 14, ('Approve access on your phone first', 'Done'), b'tok'),  # an early Done keeps the code
    (b'tok', -1, ('Last.fm link failed', 'Done'), b'tok'),  # Done tries the same code again
    (b'', -1, ('Last.fm link failed', 'Retry'), b''),  # no code yet: Retry asks for one
])
def test_a_refused_reply_says_what_to_do_next_and_keeps_the_code_only_while_it_can_still_be_approved(
        fw, token, error, said, kept):
    link = Link(fw, PAIR, token=token, error=error, session=b'')
    assert link.poll() == 0 and link.shown() == said and link.fm.token == kept and link.fm.running == 0
    assert not link.writes and not fw.calls('navigator_back') and not link.threads


def test_the_poll_waits_for_the_reply_and_for_the_page_to_be_on_top(fw):
    link = Link(fw, PAIR, finished=0)
    assert link.poll() == 8 and not fw.calls('fw_pthread_join')  # RET_REPEAT: the request is still out
    link.fm.finished = 1
    fw.mock('window_manager_get_top_window', lambda *_: 99)  # a page over it
    assert link.poll() == 8 and not link.writes and link.shown() == (None, None)
    fw.mock('window_manager_get_top_window', lambda *_: 77)
    assert link.poll() == 0 and link.writes == SAVED and link.linked()


@pytest.mark.parametrize('lit', [1, 0])
def test_centre_asks_only_while_lit_and_dark_goes_on_to_wake_the_screen(fw, lit):
    """Centre's release on the page is Done or Retry with the screen on. Dark, it goes on (0) to stock's
    on_wm_keyup_fun, which wakes the screen: the page stopped every one, so a Q2 that went dark on the code stayed
    dark until a reset."""
    fw.var('g_backlight_status', C.c_ubyte).value = lit
    link = Link(fw, PAIR, running=0, finished=0, session=b'')
    fw.mock('timer_add', lambda *_: 5)
    event = (C.c_uint * 16)()
    event[O['EVENT_KEY'] // 4] = 218  # KEY_CENTER
    assert fw.fn('lastfm_link__link_key', C.c_int, C.c_void_p, C.c_void_p)(None, event) == (11 if lit else 0)
    assert len(link.threads) == link.fm.running == lit  # Checking approval's request, lit only


@pytest.mark.parametrize('key, answer, leaves', [(O['KEY_RETURN'], 11, 1), (O['KEY_NEXT'], 0, 0)],
                         ids=['return', 'wheel'])
def test_return_leaves_the_page_and_the_wheel_is_left_to_stock(fw, key, answer, leaves):
    """With the screen on, Return's release leaves the page (11, STOP) and the wheel's goes on (0) to stock. Neither
    asks Last.fm for anything."""
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    link = Link(fw, PAIR, running=0, finished=0, session=b'')
    fw.mock('navigator_back', lambda *_: 0)
    event = (C.c_uint * 16)()
    event[O['EVENT_KEY'] // 4] = key
    assert fw.fn('lastfm_link__link_key', C.c_int, C.c_void_p, C.c_void_p)(None, event) == answer
    assert len(fw.calls('navigator_back')) == leaves
    assert not link.threads and link.fm.running == 0


@pytest.mark.parametrize('timer, started, removed', [(5, 1, [5]), (0, 0, [])], ids=['no thread', 'no timer'])
def test_a_request_that_cannot_start_offers_retry_and_leaves_no_timer_behind(fw, timer, started, removed):
    """Retry or Done with no thread to ask Last.fm on (pthread_create refused) or no timer to hear its answer
    (timer_add gave 0): the page says it failed and offers Retry, and a poll timer already added is taken off again,
    as no answer is coming. No thread is started without a timer."""
    link = Link(fw, PAIR, running=0, session=b'')
    fw.mock('timer_add', lambda *_: timer)
    fw.mock('fw_pthread_create', lambda *_: 11)  # EAGAIN
    assert fw.fn('lastfm_link__proceed', C.c_int, C.c_void_p, C.c_void_p)(None, None) == 0
    assert link.shown() == ('Last.fm link failed', 'Retry') and link.fm.running == 0
    assert len(fw.calls('fw_pthread_create')) == started
    assert [a[0] for _, a in fw.calls('timer_remove')] == removed


@pytest.mark.parametrize('opening', [True, False], ids=['opening', 'retry'])
def test_link_last_fm_without_a_wifi_signal_says_so_and_starts_nothing(fw, opening):
    """Opening the page, and Retry or Done on it, need the link: with no signal the toast says to connect first, and
    no page opens, no timer is added and no request starts."""
    link = Link(fw, PAIR, page=None if opening else 77, running=0, session=b'')
    fw.mock('get_wifisignal', lambda *_: 0)
    entry = fw.fn('lastfm_link' if opening else 'lastfm_link__proceed', C.c_int, C.c_void_p, C.c_void_p)
    assert entry(None, None) == 0
    assert link.toasts == ['Connect to Wi-Fi first'] and link.shown() == (None, None)
    assert not fw.calls('window_create') and not fw.calls('timer_add') and not link.threads


@pytest.mark.parametrize('running', [1, 0])
def test_leaving_the_page_drops_its_reply_and_its_code(fw, running):
    """The page closed while its request was out: the reply is dropped once it comes, and nothing of the link is
    kept, the QR code's file neither; with no request out, at once."""
    link = Link(fw, PAIR, running=running, finished=1 - running)
    fw.fn('lastfm_link__link_closed', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert [C.string_at(a[0]) for _, a in fw.calls('fw_unlink')] == [b'/tmp/q2-lastfm-link.png']
    if running:
        link.fm.finished = 1
        assert link.poll() == 0
    assert not link.writes and link.shown() == (None, None) and not link.threads
    assert bytes(link.fm) == bytes(C.sizeof(Fm))


@pytest.mark.parametrize('key, valid', [
    (b'a' * 63, 1), (b'a' * 64, 0), (b'', 0), (None, 0),  # whole in the page's 64-byte token and key, NUL and all
    (b'AZaz09-_', 1),
    (b'{key}', 0),  # a placeholder's braces left in the INI file, which are past 'z'
    *((b'ab' + c + b'cd', 0) for c in (b'&', b'=', b'?', b'#', b'%', b';', b' ', b'\n', b'"')),  # URL or INI delimiters
])
def test_a_key_must_fit_whole_with_no_url_or_ini_delimiter(fw, key, valid):
    assert fw.fn('lastfm_link__valid_key', C.c_int, C.c_char_p)(key) == valid


@pytest.mark.parametrize('ini, opened, toasts', [
    ({**PAIR, ('LASTFM', 'SESSION_KEY'): 'old'}, 1, []),
    ({}, 0, ['Check the Last.fm API key and secret']),
    ({('LASTFM', 'API_KEY'): 'key'}, 0, ['Check the Last.fm API key and secret']),
], ids=['pair', 'no pair', 'key without a secret'])
def test_opening_the_page_loads_the_api_pair_and_the_key_it_may_replace(fw, ini, opened, toasts):
    link = Link(fw, ini)
    C.memset(C.addressof(link.fm), 0, C.sizeof(Fm))
    fw.mock('window_create', lambda *_: 77)  # page_open's page
    fw.fn('lastfm_link', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert len(fw.calls('window_create')) == opened and link.toasts[:1] == toasts[:1]
    if opened:
        assert (link.fm.api, link.fm.secret, link.fm.previous) == (b'key', b'sec', b'old')


def test_link_last_fm_opens_with_q2_pods_own_pair_on_a_card_without_one(fw):
    app_pair(fw)
    link = Link(fw, {}, page=None, running=0, token=b'', session=b'', api=b'', secret=b'')
    fw.mock('window_create', lambda *_: 77)
    fw.mock('timer_add', lambda *_: 3)
    fw.fn('lastfm_link', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert link.toasts == [] and len(link.threads) == 1 and link.fm.page == 77  # a code asked for
    assert (link.fm.api, link.fm.secret, link.fm.previous) == (b'appkey', b'sec', b'')


def test_link_last_fm_opened_again_while_its_last_request_ends_waits_for_it(fw):
    link = Link(fw, PAIR, page=None, finished=0)
    fw.mock('window_create', lambda *_: 77)
    opens = fw.fn('lastfm_link', C.c_int, C.c_void_p, C.c_void_p)
    opens(None, None)
    assert link.toasts == ['Finishing Last.fm request'] and not fw.calls('window_create') and not link.threads
    assert (link.fm.running, link.fm.token) == (1, b'tok')  # the request's own fields, still its thread's
    link.fm.finished = 1
    link.poll()
    opens(None, None)
    assert len(fw.calls('window_create')) == 1 and link.fm.page == 77


class Json:
    """stock cJSON over json.loads: an item has its valuestring at byte 16 and valueint at 20, as the Q2's."""
    def __init__(self, fw):
        self.items, self.keep = {}, []
        fw.mock('cJSON_Parse', lambda text, *_: self.item(json.loads(C.string_at(text))))
        fw.mock('cJSON_GetObjectItem', lambda item, key, *_: self.member(item, C.string_at(key).decode()))

    def item(self, value):
        raw = C.create_string_buffer(40)
        if isinstance(value, str):
            self.keep.append(C.create_string_buffer(value.encode()))
            C.c_void_p.from_buffer(raw, 16).value = C.addressof(self.keep[-1])
        elif isinstance(value, int):
            C.c_int.from_buffer(raw, 20).value = value
        self.keep.append(raw)
        self.items[C.addressof(raw)] = value
        return C.addressof(raw)

    def member(self, item, key):
        value = self.items[item]
        return self.item(value[key]) if isinstance(value, dict) and key in value else 0


def test_a_link_form_must_fit_after_url_encoding_or_nothing_is_posted(fw):
    net = Net(fw)
    auth = fw.fn('scrobble_auth', C.c_int, C.c_char_p, C.c_char_p, C.c_char_p, C.c_char_p, C.c_uint)
    reply = C.create_string_buffer(256)
    fields = b'api_key=key&method=auth.getSession&token=&api_sig=' + b'0' * 32 + b'&format=json'
    escaped, plain = divmod(1023 - len(fields), 3)  # each + takes three bytes, %2B
    token = b'+' * escaped + b'x' * plain
    assert auth(b'key', b'sec', token, reply, len(reply)) and reply.value
    assert not auth(b'key', b'sec', token + b'x', reply, len(reply)) and not reply.value
    assert net.forms() == [{'api_key': 'key', 'method': 'auth.getSession', 'token': token.decode()}]


@pytest.mark.parametrize('token, code, reply, error, kept', [
    (b'', 200, '{"token":"abc"}', 0, ('abc', '')),  # auth.getToken: the code to show
    (b'abc', 200, '{"session":{"name":"u","key":"SK1","subscriber":0}}', 0, ('abc', 'SK1')),  # auth.getSession
    (b'abc', 403, '{"error":14,"message":"This token has not been authorized"}', 14, ('abc', '')),
    (b'abc', 403, '{"error":15,"message":"This token has expired"}', 15, ('abc', '')),
    (b'abc', 403, '{"error":4,"message":"Invalid authentication token supplied"}', 4, ('abc', '')),
    (b'abc', 403, '{"error":9,"message":"Invalid session key"}', -1, ('abc', '')),  # any other: a failure
    (b'abc', 200, '{"session":{"name":"u","key":"SK1\\n[LASTFM]"}}', -1, ('abc', '')),  # no key with a delimiter
    (b'', 200, '{"token":"a&b"}', -1, ('', '')),
    (b'', 200, '{"error":11,"token":"abc"}', -1, ('', '')),  # an error beside a code or a key: neither is kept
    (b'abc', 200, '{"error":14,"session":{"name":"u","key":"SK1"}}', 14, ('abc', '')),
    (b'', 200, '{"name":"u"}', -1, ('', '')),  # no code in the reply: a failure, not a link with an empty one
    (b'abc', 200, '{"session":{"name":"u"}}', -1, ('abc', '')),  # no key in it
], ids=['token', 'session', 'not approved', 'expired', 'refused', 'other error', 'key with a newline',
        'token with an ampersand', 'error beside a token', 'error beside a key', 'no token', 'no session key'])
def test_the_request_takes_only_a_well_formed_token_or_session_key_and_its_error_code(fw, token, code, reply, error,
                                                                                      kept):
    """authorize, the page's worker, run in place: a token to show while the page has none, then the session key
    for it, each only whole and without a delimiter; Last.fm's 4, 14 and 15 for the page to act on, -1 for the rest."""
    net = Net(fw, lambda url, body: (code, reply))
    Json(fw)
    fm = fw.var('lastfm_link__fm', Fm)
    fm.api, fm.secret, fm.token = b'key', b'sec', token
    fw.fn('lastfm_link__authorize', C.c_void_p, C.c_void_p)(None)
    assert net.forms() == [{'api_key': 'key', 'method': 'auth.getSession', 'token': 'abc'} if token else
                           {'api_key': 'key', 'method': 'auth.getToken'}]
    assert (fm.error, fm.finished) == (error, 1) and (fm.token.decode(), fm.session.decode()) == kept


@pytest.mark.parametrize('token', [b'', b'abc'], ids=['token', 'session'])
def test_a_reply_that_is_not_json_is_a_failed_request_with_nothing_kept(fw, token):
    """A captive portal's or a proxy's page in Last.fm's place: stock's cJSON parses nothing, so there is no code or
    key and no error code to act on, only the failure (-1). What the page had stays, and no member is looked up in a
    reply that did not parse."""
    net = Net(fw, lambda url, body: (200, '<html>Sign in</html>'))
    fw.mock('cJSON_Parse', lambda *_: 0)  # Json's json.loads would raise on it, and a mock must not
    fm = fw.var('lastfm_link__fm', Fm)
    fm.api, fm.secret, fm.token = b'key', b'sec', token
    fw.fn('lastfm_link__authorize', C.c_void_p, C.c_void_p)(None)
    assert [f['method'] for f in net.forms()] == ['auth.getSession' if token else 'auth.getToken']
    assert (fm.error, fm.finished, fm.token, fm.session) == (-1, 1, token, b'')
    assert not fw.calls('cJSON_GetObjectItem')


def test_linking_goes_from_the_code_to_the_key_one_request_at_a_time(fw):
    """docs/manual/guide.html: the page asks for its code as it opens, the phone opens the code's address and approves,
    and Done fetches the key. Each step waits for its own answer, whatever is pressed meanwhile."""
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    link = Link(fw, PAIR)
    C.memset(C.addressof(link.fm), 0, C.sizeof(Fm))
    replies = ['{"token":"TOK-1"}', '{"session":{"name":"u","key":"SK1"}}']
    net, made = Net(fw, lambda url, body: (200, replies.pop(0))), []
    Json(fw)
    fw.mock('window_create', lambda *_: 77)
    fw.mock('timer_add', lambda *_: 5)
    fw.mock('fw_open', lambda *_: 5)
    fw.mock('toolsMakeQrcode', lambda text, path, *_: made.append((C.string_at(text), C.string_at(path))) or 1)
    event = (C.c_uint * 16)()
    event[O['EVENT_KEY'] // 4] = 218  # KEY_CENTER
    center = fw.fn('lastfm_link__link_key', C.c_int, C.c_void_p, C.c_void_p)
    fw.fn('lastfm_link', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert len(link.threads) == 1
    for step in 1, 2:
        assert center(None, event) == 11 and len(link.threads) == step and link.poll() == 8  # its answer is still out
        C.CFUNCTYPE(C.c_void_p, C.c_void_p)(link.threads[-1])(None)
        assert link.poll() == 0
        if step == 1:
            assert made == [(b'https://www.last.fm/api/auth/?api_key=key&token=TOK-1', b'/tmp/q2-lastfm-link.png')]
            assert 'Scan and approve on your phone' in link.text.values() and not link.writes
            center(None, event)
    assert [f['method'] for f in net.forms()] == ['auth.getToken', 'auth.getSession'] and net.forms()[1]['token'] == 'TOK-1'
    assert link.writes == [(INI, 'LASTFM', 'SESSION_KEY', 'SK1')] and link.toasts == ['Done'] and len(link.threads) == 2


def test_an_upload_keeps_one_handle_and_never_sends_one_host_s_token_to_the_other(fw):
    log = HEADER + b''.join(line(f'A{i}', time=str(1700000000 + i)) for i in range(120))
    result, card, net = upload(fw, log)
    assert result == (1, 1, 120) and len(net.to('listenbrainz')) == 3
    assert all(headers for _, headers, *_ in net.to('listenbrainz'))
    assert all(not headers for _, headers, *_ in net.to('audioscrobbler'))
    assert len(fw.calls('fw_curl_easy_init')) == len(fw.calls('fw_curl_easy_cleanup')) == 1


@pytest.mark.parametrize('pad', [0, 1, 4000, 4095, 4096, 9000])
def test_the_sent_lines_cross_the_rewrite_s_pieces_whole(fw, pad):
    """A comment and real lines across the 4 KB pieces: every line in .sent once, no part of the comment."""
    lines = b''.join(line(f'A{i}', time=str(1700000000 + i)) for i in range(40))
    result, card, net = upload(fw, HEADER + line('First') + b'#' + b'c' * pad + b'\n' + lines + b'torn', LB_ONLY)
    assert result == (1, 1, 41)
    assert card.files[LOG] == HEADER + b'torn' and card.files[LOG + '.sent'] == line('First') + lines


def test_sent_lines_that_end_one_byte_into_a_piece_are_moved_whole(fw):
    """What was sent ends on a 4 KB piece of one byte, the last line's newline: it goes to .sent with the rest."""
    lines = b''.join(line(f'A{i}', time=str(1700000000 + i)) for i in range(40))
    pad = (1 - len(HEADER + line('First') + b'#\n' + lines)) % 4096  # 4096 * k + 1 bytes sent
    result, card, net = upload(fw, HEADER + line('First') + b'#' + b'c' * pad + b'\n' + lines + b'torn', LB_ONLY)
    assert result == (1, 1, 41)
    assert card.files[LOG] == HEADER + b'torn' and card.files[LOG + '.sent'] == line('First') + lines
