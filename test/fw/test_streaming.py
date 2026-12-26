"""patch/q2spot.c and tidal.c: Q2SPOT/1, the key=value status files and Tidal's cached names."""
import ctypes as C
import random

import pytest

from conftest import Card, Dirent, SPOT_FAIL, SPOT_NOSOCK, SPOT_OK, block, fake_lists, text
from fuzz import hostile

REPLY_MAX = 64 << 10
SPOT_ROWS = 50


class Td(C.Structure):
    _fields_ = [('lock', C.c_uint * 16), ('busy', C.c_int), ('job', C.c_int), ('gen', C.c_uint), ('want', C.c_uint), ('job_gen', C.c_uint),
                ('cleared', C.c_uint), ('thread', C.c_ulong), ('id', C.c_char * 48), ('url', C.c_char * 2048), ('path', C.c_char * 296),
                ('tags', (C.c_char * 200) * 3), ('cover', C.c_char * 128),
                # Download All: its songs, the one reached, those saved, its idle seconds, tidal_poll's clock, its count to tell
                ('all', C.c_void_p), ('at', C.c_uint), ('saved', C.c_uint), ('idle', C.c_uint), ('polled', C.c_uint), ('told', C.c_uint),
                ('of', C.c_uint), ('job_all', C.c_int), ('tried', C.c_ubyte), ('misses', C.c_ubyte), ('fav', C.c_ubyte),
                ('starting', C.c_ubyte), ('dropped', C.c_ubyte), ('asked', C.c_char * 48),
                ('since', C.c_uint), ('full', C.c_ubyte)]  # the oldest st_mtime of Download All's songs, saved or passed; 0 before; trim kept its songs


def escape(fw, s, size):
    out = block(fw, size=size)
    n = fw.fn('spot_escape', C.c_int, C.c_void_p, C.c_void_p, C.c_uint)(block(fw, s), out, size)
    return n, C.string_at(out) if n >= 0 else None


@pytest.mark.parametrize('s,out', [
    (b'', b''), (b'plain', b'plain'), (b'a%b', b'a%25b'), (b'\t', b'%09'), (b'\n', b'%0A'), (b'\r', b'%0D'),
    (b'%\t\n\r', b'%25%09%0A%0D'), ('é'.encode(), 'é'.encode()), (b'\x01\x7f\xff', b'\x01\x7f\xff'),
])
def test_escape(fw, s, out):
    assert escape(fw, s, 64) == (len(out), out)


@pytest.mark.parametrize('s', [b'abc', b'a%', b'%%%', b'\n'])
def test_escape_fits_to_the_byte(fw, s):
    whole = escape(fw, s, 64)[1]
    assert escape(fw, s, len(whole) + 1) == (len(whole), whole)
    for size in range(1, len(whole) + 1):
        assert escape(fw, s, size) == (-1, None)


def test_nothing_escapes_into_a_buffer_of_nothing(fw):
    assert escape(fw, b'', 1) == (0, b'')
    assert fw.fn('spot_escape', C.c_int, C.c_char_p, C.c_void_p, C.c_uint)(b'', None, 0) == -1


def test_hex_digits(fw):
    hex_ = fw.fn('hex', C.c_int, C.c_char)
    for c in range(256):
        byte = bytes([c])
        expected = int(byte, 16) if byte in b'0123456789abcdefABCDEF' and byte else -1
        assert hex_(byte) == expected, c


def reply(fw, data, rows=SPOT_ROWS):
    """spot_reply's rows on an exact reply and fields table: -1, or (header, rows)."""
    fn = fw.fn('spot_reply', C.c_int, C.c_void_p, C.c_uint, C.c_void_p, C.c_int)
    buf, table = block(fw, data), block(fw, size=(4 + 6 * rows) * C.sizeof(C.c_void_p))
    n = fn(buf, len(data), table, rows)
    if n < 0:
        return -1
    f = C.cast(table, C.POINTER(C.c_char_p))
    return f[:4], [f[4 + 6 * i:10 + 6 * i] for i in range(n)]


HEAD = b'Q2SPOT/1\n1\tok\tm\tc\n'
ROW = b'track\tu\tt\ts\tx\tp\n'


def test_a_reply_and_its_rows(fw):
    assert reply(fw, HEAD + ROW * 2) == ([b'1', b'ok', b'm', b'c'], [[b'track', b'u', b't', b's', b'x', b'p']] * 2)


def test_escapes_come_out_in_place(fw):
    assert reply(fw, b'Q2SPOT/1\n1\t%25%09\ta%0Ab%0dc\t%e2%82%AC\n')[0] == [b'1', b'%\t', b'a\nb\rc', '€'.encode()]


def test_empty_fields(fw):
    assert reply(fw, b'Q2SPOT/1\n\t\t\t\n')[0] == [b'', b'', b'', b'']


def test_the_last_line_needs_no_newline(fw):
    assert reply(fw, b'Q2SPOT/1\n1\tok\t\tc')[0][3] == b'c'
    assert reply(fw, HEAD + ROW[:-1])[1][0][5] == b'p'


def test_high_bytes_pass_through(fw):
    assert reply(fw, b'Q2SPOT/1\n1\t\xc3\xa9\t\xff\t\x01\n')[0][1:] == [b'\xc3\xa9', b'\xff', b'\x01']


@pytest.mark.parametrize('data', [
    b'', b'Q2SPOT/1', b'Q2SPOT/1\n', b'Q2SPOT/2\n1\tok\t\t\n', b'q2spot/1\n1\tok\t\t\n',
    b'Q2SPOT/1\n1\tok\t\n', b'Q2SPOT/1\n1\tok\t\t\t\n', b'Q2SPOT/1\n\n',
    HEAD + b'\n', HEAD + b'a\tb\tc\td\te\n', HEAD + b'a\tb\tc\td\te\tf\tg\n',
    b'Q2SPOT/1\n1\t%\t\t\n', b'Q2SPOT/1\n1\t%2\t\t\n', b'Q2SPOT/1\n1\t%zz\t\t\n', b'Q2SPOT/1\n1\t%00\t\t\n',
    b'Q2SPOT/1\n1\tok\t\t%2', b'Q2SPOT/1\n1\tok\t\t%',
])
def test_malformed_replies(fw, data):
    assert reply(fw, data) == -1


def test_a_nul_in_the_reply_is_malformed(fw):
    fn = fw.fn('spot_reply', C.c_int, C.c_void_p, C.c_uint, C.c_void_p, C.c_int)
    data = HEAD + b'\0' + ROW
    assert fn(block(fw, data), len(data), block(fw, size=64 * 8), 1) == -1


def test_rows_are_held_to_their_max(fw):
    assert len(reply(fw, HEAD + ROW * 2, 2)[1]) == 2
    assert reply(fw, HEAD + ROW * 3, 2) == -1
    assert reply(fw, HEAD, 0)[1] == [] and reply(fw, HEAD + ROW, 0) == -1


def test_a_wide_last_row_never_writes_past_the_table(fw):
    assert reply(fw, HEAD + b'a\tb\tc\td\te\tf\tg\th\ti\n', 1) == -1


def test_what_is_escaped_comes_back(fw):
    r = random.Random(4)
    for _ in range(300):
        fields = [r.randbytes(r.randrange(12)).replace(b'\0', b'%') for _ in range(4)]
        escaped = [escape(fw, f, 80)[1] for f in fields]
        assert reply(fw, b'Q2SPOT/1\n' + b'\t'.join(escaped) + b'\n')[0] == fields


def test_hostile_replies(fw):
    samples = [HEAD + ROW * 3, b'Q2SPOT/1\n7\tlogin\tOpen%20Spotify\t\n', HEAD + b'a%25\t%0A\t%41\t\t\t\n']
    for data in hostile(5, samples, 2000, b'%\t\n0aF', 120):
        data = data if data[:9] == b'Q2SPOT/1\n' else b'Q2SPOT/1\n' + data
        data = data.split(b'\0')[0]
        for rows in (0, 2, SPOT_ROWS):
            out = reply(fw, data, rows)
            if out != -1:
                assert len(out[1]) <= rows and b'\0' not in b''.join(out[0])


def field(fw, raw, key, n=64):
    out = block(fw, size=n)
    fw.fn('field', None, C.c_void_p, C.c_char_p, C.c_void_p, C.c_uint)(block(fw, raw), key, out, n)
    return C.string_at(out)


RAW = '\nstate=playing\ntrack=abc\ntitle=Café\nempty=\nposition=61000\nend=x'.encode()


@pytest.mark.parametrize('key,value', [
    (b'state', b'playing'), (b'title', 'Café'.encode()), (b'end', b'x'), (b'empty', b''), (b'nothing', b''),
    (b'tate', b''), (b'x', b''),   # keys are whole, and start a line
])
def test_a_key_in_the_state_file(fw, key, value):
    assert field(fw, RAW, key) == value


def test_the_first_of_a_repeated_key_counts(fw):
    assert field(fw, b'\na=1\na=2\n', b'a') == b'1'


def test_a_key_needs_its_own_line(fw):
    assert field(fw, b'a=1 b=2\n', b'b') == b''


def test_a_value_is_cut_to_its_buffer_at_a_whole_character(fw):
    assert field(fw, '\nv=abcdef'.encode(), b'v', 4) == b'abc'
    assert field(fw, '\nv=abé'.encode(), b'v', 5) == 'abé'.encode()
    assert field(fw, '\nv=abé'.encode(), b'v', 4) == b'ab'
    assert field(fw, '\nv=a€'.encode(), b'v', 4) == b'a'
    assert field(fw, '\nv=é'.encode(), b'v', 2) == b''
    assert field(fw, b'\nv=a', b'v', 1) == b''


def number(fw, raw, key):
    return fw.fn('number', C.c_ulonglong, C.c_char_p, C.c_char_p)(raw, key)


@pytest.mark.parametrize('raw,value', [
    (b'\nn=61000\n', 61000), (b'\nn=0\n', 0), (b'\nn=\n', 0), (b'\nm=1\n', 0), (b'\nn=12x34\n', 12), (b'\nn=-5\n', 0),
    (b'\nn=18446744073709551615\n', 2**64 - 1),
])
def test_a_number(fw, raw, value):
    assert number(fw, raw, b'n') == value


def test_a_number_too_long_for_its_field_keeps_its_first_digits(fw):
    assert number(fw, b'\nn=' + b'1' * 40 + b'\n', b'n') == int('1' * 23) % 2**64


def state_read(fw, data, size=32, path=b'/tmp/x'):
    Card(fw, {} if data is None else {path.decode(): data}, access=False)
    raw = block(fw, size=size)
    n = fw.fn('state_read', C.c_uint, C.c_char_p, C.c_void_p, C.c_uint)(path, raw, size)
    return n, C.string_at(raw)


def test_a_state_file_reads_behind_a_newline(fw):
    assert state_read(fw, b'a=1\nb=2') == (7, b'\na=1\nb=2')


def test_no_file_reads_as_nothing(fw):
    assert state_read(fw, None) == (0, b'\n')
    assert state_read(fw, b'') == (0, b'\n')


def test_a_state_file_stops_at_its_buffer(fw):
    assert state_read(fw, b'x' * 100, 16) == (14, b'\n' + b'x' * 14)


def test_now_ms_keeps_the_seconds_past_32_bits(fw):
    def clock(which, ts, *_):
        assert which == 1
        t = C.cast(ts, C.POINTER(C.c_long))  # struct { long s, ns; }
        t[0], t[1] = 5000000, 999999999
    fw.mock('fw_clock_gettime', clock)
    assert fw.fn('now_ms', C.c_ulonglong)() == 5000000999


def test_a_datagram_opens_its_socket_once(fw):
    fw.mock('fw_socket', lambda *_: 9)
    sent = []
    def sendto(fd, data, n, flags, to, size):
        sent.append((fd, C.string_at(data, n), flags, C.cast(to, C.POINTER(C.c_ushort))[0], C.string_at(to + 2)))
    fw.mock('fw_sendto', sendto)
    send = fw.fn('dgram_send', None, C.POINTER(C.c_int), C.c_char_p, C.c_char_p, C.c_uint)
    sock = C.c_int(0)
    send(C.byref(sock), b'/tmp/s', b'pq', 2)
    send(C.byref(sock), b'/tmp/s', b'r', 1)
    assert sock.value == 9 and len(fw.calls('fw_socket')) == 1
    assert sent == [(9, b'pq', 0x40, 1, b'/tmp/s'), (9, b'r', 0x40, 1, b'/tmp/s')]


def exchange(fw, script, connect=0):
    """spot_exchange (q2spot.c) over a socket whose recv hands out script, the reply buffer REPLY_MAX: its result,
    the reply's length and the buffer."""
    buf, n, cancel = block(fw, b'Q2SPOT/1\n1\tcaps\n', REPLY_MAX + 2), C.c_uint(0), C.c_int(0)
    script = list(script)
    def recv(fd, into, size, flags, *_):
        piece = script.pop(0) if script else b''
        assert len(piece) <= size and size <= REPLY_MAX + 1 - n.value
        C.memmove(into, piece, len(piece))
        return len(piece) if piece != b'FAIL' else -1
    ms = [0]
    def tick(which, ts, *_):
        ms[0] += 1
        t = C.cast(ts, C.POINTER(C.c_long))  # struct { long s, ns; }
        t[0], t[1] = ms[0], 0
    fw.mock('fw_clock_gettime', tick)
    fw.mock('fw_socket', lambda *_: 5)
    fw.mock('fw_connect', lambda *_: connect)
    fw.mock('fw_select', lambda *_: 1)
    fw.mock('fw_send', lambda fd, data, size, *_: size)
    fw.mock('fw_recv', recv)
    run = fw.fn('spot_exchange', C.c_int, C.c_char_p, C.c_uint, C.c_uint, C.c_void_p, C.c_uint, C.POINTER(C.c_uint),
                C.POINTER(C.c_int))
    return run(b'/tmp/s', 15000, REPLY_MAX, buf, 16, C.byref(n), C.byref(cancel)), n.value, buf


def test_a_reply_read_to_eof(fw):
    fail, n, buf = exchange(fw, [b'Q2SPOT/1\n', b'1\tok\t\t\n'])
    assert fail == SPOT_OK and n == 16 and C.string_at(buf, n) == b'Q2SPOT/1\n1\tok\t\t\n'
    assert len(fw.calls('spot_shut')) == 1 and len(fw.calls('fw_close')) == 1


def test_no_socket_is_its_own_failure(fw):
    assert exchange(fw, [], connect=-1)[0] == SPOT_NOSOCK


def test_a_reply_of_exactly_the_limit_is_whole(fw):
    fail, n, buf = exchange(fw, [b'x' * 32768, b'x' * 32768])
    assert fail == SPOT_OK and n == REPLY_MAX


def test_a_reply_past_the_limit_fails_and_stays_in_its_buffer(fw):
    fail, n, buf = exchange(fw, [b'x' * 32768, b'x' * 32768, b'y'])
    assert fail == SPOT_FAIL and n == REPLY_MAX + 1


def test_a_read_error_fails(fw):
    assert exchange(fw, [b'abc', b'FAIL'])[0] == SPOT_FAIL


def test_put_appends_a_tab_and_the_escaped_field(fw):
    put = fw.fn('spot_put', C.c_int, C.c_void_p, C.c_uint, C.c_char_p)
    out = block(fw, size=16)
    assert put(out, 16, b'a') == 1 and put(out, 16, b'b%') == 1 and C.string_at(out) == b'\ta\tb%25'
    assert put(out, 16, b'') == 1 and C.string_at(out) == b'\ta\tb%25\t'


def test_put_fits_to_the_byte(fw):
    put = fw.fn('spot_put', C.c_int, C.c_void_p, C.c_uint, C.c_char_p)
    assert put(block(fw, size=5), 5, b'abc') == 1
    assert put(block(fw, size=4), 4, b'abc') == 0
    assert put(block(fw, size=1), 1, b'') == 0
    assert put(block(fw, b'x', 2), 2, b'') == 0


def tidal_ext(fw, url, n=8):
    out = block(fw, size=n)
    return fw.fn('tidal_ext', C.c_char_p, C.c_void_p, C.c_void_p, C.c_uint)(block(fw, url), out, n)


@pytest.mark.parametrize('url,ext', [
    (b'https://x/a.flac', b'.flac'), (b'https://x/a.flac?t=1.2', b'.flac'), (b'https://x/0.b.mp4?x', b'.mp4'),
    (b'a.b', b'.b'), (b'', None), (b'.', None), (b'a', None), (b'/', None), (b'?', None), (b'https://x/a', None),
    (b'https://x/a.?q', None), (b'https://x.y/a', None), (b'https://x/a?b.c', None),
    (b'https://x/a.flac#x.tmp', b'.flac'), (b'https://x/a.tmp#x', None), (b'https://x/a#b.c?d', None),
    # ".tmp" alone: a copy named so is taken for a download still being written (tidal.c's unfinished)
    (b'https://x/a.tmp', None), (b'https://x/a.tmp?f=b.flac', None), (b'https://x/a.tmpx', b'.tmpx'), (b'https://x/a.tmp.flac', b'.flac'),
])
def test_tidal_ext(fw, url, ext):
    assert tidal_ext(fw, url) == ext


def test_tidal_ext_fits_to_the_byte(fw):
    assert tidal_ext(fw, b'x/a.flac', 6) == b'.flac' and tidal_ext(fw, b'x/a.flac', 5) is None


def tidal_name(fw, n, artist, title, key=b'42-3', ext=b'.flac'):
    out = block(fw, size=n)
    return fw.fn('tidal_name', C.c_char_p, C.c_void_p, C.c_uint, C.c_char_p, C.c_char_p, C.c_char_p, C.c_char_p)(out, n, key, artist, title, ext)


def test_a_cached_name(fw):
    assert tidal_name(fw, 64, b'Artist', b'Song') == b'42-3 Artist - Song.flac'


def test_every_reserved_and_control_character_becomes_an_underscore(fw):
    for c in [*b'/\\:*?"<>|', *range(1, 32)]:
        assert tidal_name(fw, 64, None, b'a' + bytes([c]) + b'b') == b'42-3 a_b.flac', c


def test_other_characters_stay(fw):
    assert tidal_name(fw, 64, b"O'Neil & co.", 'Café (Live) [x]'.encode()) == "42-3 O'Neil & co. - Café (Live) [x].flac".encode()


def test_the_label_is_left_out_without_a_title(fw):
    assert tidal_name(fw, 64, b'Artist', b'') == b'42-3.flac'
    assert tidal_name(fw, 64, b'Artist', None) == b'42-3.flac'


def test_no_artist_names_the_title_alone(fw):
    assert tidal_name(fw, 64, b'', b'Song') == b'42-3 Song.flac'


def test_room_for_the_key_and_extension_or_nothing(fw):
    assert tidal_name(fw, 9, b'A', b'T') is None
    assert tidal_name(fw, 10, b'A', b'T') == b'42-3.flac'
    assert tidal_name(fw, 11, b'A', b'T') == b'42-3 .flac'


def test_it_is_cut_at_a_whole_character_at_every_size(fw):
    title = 'é€😀ab'.encode()
    whole = b'42-3 ' + title + b'.flac'
    for n in range(10, len(whole) + 3):
        name = tidal_name(fw, n, None, title)
        assert len(name) < n and name.endswith(b'.flac')
        name.decode()  # valid UTF-8 at every cut


def test_hostile_names(fw):
    for s in hostile(7, ['Ærøskøbing / 好'.encode(), b'a:b*c'], 1000, b'\xc3\xa9\xe2/:', 120):
        s = s.split(b'\0')[0]
        for n in (10, 30, 256):
            name = tidal_name(fw, n, s, s)
            assert name.startswith(b'42-3') and name.endswith(b'.flac') and len(name) < n
            assert not set(name) & set(b'/\\:*?"<>|')


def directory(fw, names):
    entries = [Dirent(d_name=n) for n in names]
    left = list(entries)
    fw.mock('fw_opendir', lambda *_: 1)
    fw.mock('fw_readdir', lambda *_: C.addressof(left.pop(0)) if left else 0)
    return entries


def cached(fw, names, key=b'12-5', ext=b'.flac', n=296):
    directory(fw, names)
    path = block(fw, size=n)
    found = fw.fn('tidal__cached', C.c_int, C.c_char_p, C.c_char_p, C.c_void_p, C.c_uint)(key, ext, path, n)
    return C.string_at(path) if found else None


@pytest.mark.parametrize('names,found', [
    ([b'12-5.flac'], b'/mnt/mmc/.tidal/12-5.flac'),
    ([b'12-5 A - T.flac'], b'/mnt/mmc/.tidal/12-5 A - T.flac'),
    ([b'x.flac', b'12-5 B.flac', b'12-5.flac'], b'/mnt/mmc/.tidal/12-5 B.flac'),
    ([b'12-50.flac', b'12-5.m4a', b'12-5.flac.tmp', b'112-5.flac', b'12-5 x.m4a'], None),
    ([], None),
])
def test_finding_a_cached_track(fw, names, found):
    assert cached(fw, names) == found


@pytest.mark.parametrize('names,found', [
    ([b'12-5.flac'], b'/mnt/mmc/.tidal/12-5.flac'),
    ([b'12-5 A - T.m4a'], b'/mnt/mmc/.tidal/12-5 A - T.m4a'),
    ([b'12-5.flac.tmp', b'12-5 A - T.flac.tmp', b'12-50.flac', b'112-5.flac', b'12-5x.flac'], None),
    ([b'12-5 A - T.flac.tmp', b'12-5 A - T.flac'], b'/mnt/mmc/.tidal/12-5 A - T.flac'),
    ([b'12-5 A.tmp - T.flac.tmp.tag.tmp', b'12-5 A.tmp - T.flac'], b'/mnt/mmc/.tidal/12-5 A.tmp - T.flac'),  # ".tmp" in a name
    ([], None),
])
def test_finding_a_cached_track_of_either_kind(fw, names, found):
    """No extension asked for (tidal_poll, before Tidal has said which the song is): a finished copy of either
    kind, never one still downloading."""
    assert cached(fw, names, ext=b'') == found


def test_a_name_too_long_for_the_path_is_not_found(fw):
    assert cached(fw, [b'12-5.flac'], n=len(b'/mnt/mmc/.tidal/12-5.flac')) is None
    assert cached(fw, [b'12-5.flac'], n=len(b'/mnt/mmc/.tidal/12-5.flac') + 1) == b'/mnt/mmc/.tidal/12-5.flac'


def test_save_counts_bytes_for_curl(fw):
    fw.mock('fw_fwrite', lambda data, size, n, f, *_: n)
    assert fw.fn('curl_save', C.c_uint, C.c_char_p, C.c_uint, C.c_uint, C.c_void_p)(b'abcdef', 2, 3, None) == 6


class Stream:
    """tidal__progress's clock and the player's status."""
    def __init__(self, fw):
        self.ms, self.status, self.at = 1000, 2, (C.c_uint * 2)()  # when it stopped; 1 for Download All's
        def clock(which, ts, *_):
            t = C.cast(ts, C.POINTER(C.c_long))  # struct { long s, ns; }
            t[0], t[1] = self.ms // 1000, self.ms % 1000 * 1000000
        fw.mock('fw_clock_gettime', clock)
        fw.mock('mclGetPlayStatus', lambda *_: self.status)
        self.fn = fw.fn('tidal__progress', C.c_int, C.POINTER(C.c_uint), C.c_longlong, C.c_longlong, C.c_longlong, C.c_longlong)
        self.td = fw.var('tidal__td', Td)

    def poll(self, ms=0):
        self.ms += ms
        return self.fn(self.at, 0, 0, 0, 0)


def test_a_playing_transfer_goes_on(fw):
    s = Stream(fw)
    assert s.poll() == 0 and s.at[0] == 0


def test_another_track_stops_the_transfer(fw):
    s = Stream(fw)
    s.td.gen = 1
    assert s.poll() == 1


def test_a_stop_ends_it_after_three_seconds_only(fw):
    s = Stream(fw)
    s.status = 1
    assert s.poll() == 0
    assert s.at[0] & 1  # 0 means not stopped
    assert s.poll(2998) == 0
    assert s.poll(10) == 1


def test_playing_again_forgets_the_stop(fw):
    s = Stream(fw)
    s.status = 1
    s.poll()
    s.status = 2
    assert s.poll(1000) == 0 and s.at[0] == 0
    s.status = 1
    assert s.poll(4000) == 0


def test_download_all_s_transfer_goes_on_through_a_skip_and_a_stop_until_it_ends(fw):
    s = Stream(fw)
    s.at[1], s.td.all, s.td.gen, s.status = 1, 0x1000, 5, 1
    assert s.poll() == 0 and s.poll(60000) == 0 and s.at[0] == 0
    s.td.all = None
    assert s.poll() == 1


@pytest.mark.parametrize('all_', [0, 1])
def test_a_copy_over_a_gigabyte_said_or_so_far_ends_its_transfer_download_all_s_too(fw, all_):
    s = Stream(fw)
    s.at[1], s.td.all = all_, 0x1000 * all_
    gb = 1 << 30
    assert s.fn(s.at, gb, gb, 0, 0) == 0
    assert s.fn(s.at, gb + 1, 0, 0, 0) == 1  # its size as told, before a byte of it
    assert s.fn(s.at, 0, gb + 1, 0, 0) == 1  # no size told: the bytes so far


def test_the_clock_wrapping_32_bits_still_measures_the_stop(fw):
    s = Stream(fw)
    s.ms, s.status = 2**32 - 1000, 1
    assert s.poll() == 0
    assert s.poll(2000) == 0
    assert s.poll(1500) == 1


def test_clear_all_removes_the_paused_list_but_keeps_cache_settings_and_stops_the_download(fw):
    td = fw.var('tidal__td', Td)
    td.job = 1
    directory(fw, [b'.cache-size', b'.paused', b'.paused.tmp', b'a.flac', b'b.flac.tmp'])
    gone = []
    fw.mock('fw_unlink', lambda p, *_: gone.append(C.string_at(p)))
    fw.fn('tidal_clear', None)()
    assert gone == [b'/mnt/mmc/.tidal/' + name for name in (b'.paused', b'.paused.tmp', b'a.flac', b'b.flac.tmp')]
    assert td.cleared == 1 and td.job == 0 and td.gen == 1


class Play:
    """tidal_play's world: nothing cached, a card with room, no queue."""
    def __init__(self, fw):
        self.td, self.played = fw.var('tidal__td', Td), []
        fw.mock('stock_tidal_trampoline', lambda url, *_: self.played.append(C.string_at(url) if url else None))
        fw.mock('fw_statfs', self.statfs)
        directory(fw, [])
        self.fn = fw.fn('tidal_play', C.c_int, C.c_char_p, C.c_char_p)

    @staticmethod
    def statfs(path, buf, *_):
        words = C.cast(buf, C.POINTER(C.c_uint))
        words[1], words[7] = 4096, 1 << 24


URL = b'https://cdn/a/0.flac?token=1'


def test_a_new_track_starts_its_download_and_plays_the_stream(fw):
    p = Play(fw)
    p.fn(URL, b'123')
    assert p.played == [URL] and len(fw.calls('fw_pthread_create')) == 1
    assert p.td.job == 1 and p.td.busy == 1 and p.td.url == URL and p.td.id == b'123'
    assert p.td.path == b'/mnt/mmc/.tidal/123-0.flac'


def test_a_cached_track_plays_from_the_card(fw):
    p = Play(fw)
    directory(fw, [b'123-0 A - T.flac'])
    p.fn(URL, b'123')
    assert p.played == [b'/mnt/mmc/.tidal/123-0 A - T.flac'] and not fw.calls('fw_pthread_create')


def test_an_mp4_is_kept_as_m4a(fw):
    p = Play(fw)
    p.fn(b'https://cdn/a/0.mp4', b'123')
    assert p.td.path == b'/mnt/mmc/.tidal/123-0.m4a'


@pytest.mark.parametrize('url,track_id', [
    (URL, None), (URL, b''), (URL, b'a/b'), (URL, b'x' * 41), (b'https://cdn/a', b'1'),
])
def test_what_cant_be_cached_just_plays(fw, url, track_id):
    p = Play(fw)
    p.fn(url, track_id)
    assert p.played == [url] and not fw.calls('fw_pthread_create')


@pytest.mark.parametrize('url', [None, b''])
def test_an_answer_with_no_url_starts_nothing_as_stock(fw, url):
    """The build has the stream thread call here even when Tidal gave no URL (TIDAL_NO_URL), where stock skipped
    the call: the player isn't started, no download counts as cancelled, and the thread ends as for any song."""
    p = Play(fw)
    gen = p.td.gen
    assert p.fn(url, b'1') == 0 and p.played == [] and p.td.gen == gen and not fw.calls('fw_pthread_create')


def test_the_longest_id_fits(fw):
    p = Play(fw)
    p.fn(URL, b'x' * 40)
    assert p.td.id == b'x' * 40


def test_a_url_too_long_for_the_job_is_not_downloaded(fw):
    p = Play(fw)
    p.fn(b'https://cdn/' + b'a' * 2048 + b'.flac', b'1')
    assert len(p.played) == 1 and not fw.calls('fw_pthread_create')
