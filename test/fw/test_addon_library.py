"""patch/addon_library.c and library_scope.c: a card app's library requests (scans, imported playlists), the
Home shortcut to a card app, and the database.ignore markers that hide folders from the library."""
import ctypes as C
import struct

import pytest

from conftest import O, Config, Deques, Dirent, Game, block, text
from fuzz import hostile
from test_addon import APPS_MAX, LIB_DIR, LIB_MAX, L_IDLE, L_IMPORT, L_SCAN, L_WAIT, REC_NAME, REC_PATH, RULES, SCOPE_MAX, TOKEN, Libup, Rule, Scope, World, ap, card, scan
from test_addon_page import Page
from test_addon_stream import addon_poll, string_at
from test_nav_loop import Input, stock_bytes, toasts  # noqa: F401 (stock_bytes is a fixture)


def line_end(fw, s):
    buf = block(fw, s)
    next_ = fw.fn('line_end', C.c_void_p, C.c_void_p)(buf)
    return C.string_at(buf), next_ - buf


@pytest.mark.parametrize('s,line,at', [
    (b'a\nb', b'a', 2), (b'a\r\nb', b'a', 3), (b'a', b'a', 1), (b'a\r', b'a', 2), (b'', b'', 0), (b'\n', b'', 1), (b'\r', b'', 1), (b'\r\n', b'', 2),
    (b'a\r\r\nb', b'a\r', 4), (b'a\rb\nc', b'a\rb', 4), (b'\n\nb', b'', 1),
])
def test_a_lines_end(fw, s, line, at):
    assert line_end(fw, s) == (line, at)


def libup(fw):
    return fw.var('addon_library__libup', Libup)


class Requests:
    def __init__(self, fw, *playlists):
        self.fw = fw
        self.world = World(fw, {b'/tmp/mmc_add': b''})
        for name in playlists:
            self.world.files[(LIB_DIR + name).encode()] = b''

    def take(self, raw, app=b'foo'):
        if raw is None:
            self.world.files.pop(b'/tmp/q2-%s.library' % app, None)
        else:
            self.world.files[b'/tmp/q2-%s.library' % app] = raw
        self.fw.fn('addon_library__library_take', None, C.c_char_p)(app)

    def answer(self, app=b'foo'):
        return self.world.files.get(b'/tmp/q2-%s.library.done' % app)

    def files(self):
        out, p = [], libup(self.fw).list
        while C.string_at(p):
            s = C.string_at(p)
            out.append(s)
            p += len(s) + 1
        return out


PL = LIB_DIR + 'a.m3u'


def test_a_scan_is_taken(fw):
    q = Requests(fw)
    q.take(b'7\nscan\n')
    up = libup(fw)
    assert up.seq == b'7' and up.state == L_WAIT and up.scan == 1 and up.done == b'/tmp/q2-foo.library.done'
    assert up.taken[0].id == b'foo' and up.taken[0].seq == b'7' and q.answer() is None


def test_files_move_to_the_list_with_their_ops(fw):
    q = Requests(fw, 'a.m3u', 'b.M3U')
    q.take(f'7\r\nimport {PL}\r\nadd {LIB_DIR}b.M3U\r\n'.encode())
    assert libup(fw).state == L_IMPORT and libup(fw).scan == 0 and q.files() == [b'ia.m3u', b'ab.M3U']


def test_a_scan_with_files_scans_first(fw):
    q = Requests(fw, 'a.m3u')
    q.take(f'7\nimport {PL}\nscan\n'.encode())
    assert libup(fw).state == L_WAIT and q.files() == [b'ia.m3u']


def test_a_seq_alone_is_answered_at_once(fw):
    q = Requests(fw)
    q.take(b'7\n')
    assert q.answer() == b'7 ok\n' and libup(fw).state == L_IDLE


def test_a_seq_with_no_newline(fw):
    q = Requests(fw)
    q.take(b'7')
    assert q.answer() == b'7 ok\n'


@pytest.mark.parametrize('line,why', [
    ('fetch', 'Unknown request: fetch'),
    ('import ', f'Not a playlist in /mnt/mmc/_explaylist_data: '),
    ('import /mnt/mmc/a.m3u', 'Not a playlist in /mnt/mmc/_explaylist_data: /mnt/mmc/a.m3u'),
    (f'import {LIB_DIR}sub/a.m3u', f'Not a playlist in /mnt/mmc/_explaylist_data: {LIB_DIR}sub/a.m3u'),
    (f'add {LIB_DIR}.m3u', f'Not a playlist in /mnt/mmc/_explaylist_data: {LIB_DIR}.m3u'),
    (f'add {LIB_DIR}a.txt', f'Not a playlist in /mnt/mmc/_explaylist_data: {LIB_DIR}a.txt'),
    (f'add {LIB_DIR}../a.m3u', f'Not a playlist in /mnt/mmc/_explaylist_data: {LIB_DIR}../a.m3u'),
    (f'import {LIB_DIR}gone.m3u', f'Not found: {LIB_DIR}gone.m3u'),
])
def test_any_bad_line_is_the_answer_and_nothing_runs(fw, line, why):
    q = Requests(fw, 'a.m3u')
    q.take(f'7\nscan\nimport {PL}\n{line}\n'.encode())
    assert q.answer() == f'7 error {why}\n'.encode() and libup(fw).state == L_IDLE


def test_the_longest_playlist_name_and_one_past_it(fw):
    q = Requests(fw, 'n' * 63 + '.m3u')
    q.take(f'7\nimport {LIB_DIR}{"n" * 63}.m3u\n'.encode())
    assert libup(fw).state == L_IMPORT and q.files() == [b'i' + b'n' * 63 + b'.m3u']
    libup(fw).state = L_IDLE
    q.take(f'8\nimport {LIB_DIR}{"n" * 64}.m3u\n'.encode())
    assert q.answer() == b'8 error Name too long: ' + b'n' * 64 + b'\n'


def test_no_card_is_the_answer(fw):
    q = Requests(fw)
    del q.world.files[b'/tmp/mmc_add']
    q.take(b'7\nscan\n')
    assert q.answer() == b'7 error No memory card\n'


def test_a_request_too_long(fw):
    q = Requests(fw)
    q.take(b'7\n' + b'#' * (LIB_MAX - 4))
    assert q.answer() == b'7 error Request too long\n'


def test_the_longest_request_is_read(fw):
    q = Requests(fw)
    q.take(b'7\nscan' + b'\n' * (LIB_MAX - 9))
    assert libup(fw).state == L_WAIT


def test_a_seq_is_taken_once(fw):
    q = Requests(fw)
    q.take(b'7\n')
    q.world.files.pop(b'/tmp/q2-foo.library.done')
    q.take(b'7\n')
    assert q.answer() is None


def test_a_seq_answered_before_a_restart_is_not_run_again(fw):
    q = Requests(fw)
    q.world.files[b'/tmp/q2-foo.library.done'] = b'7 ok\n'
    q.take(b'7\nscan\n')
    assert libup(fw).state == L_IDLE and libup(fw).taken[0].seq == b'7'


def test_a_longer_seq_is_not_the_one_answered(fw):
    q = Requests(fw)
    q.world.files[b'/tmp/q2-foo.library.done'] = b'77 ok\n'
    q.take(b'7\nscan\n')
    assert libup(fw).state == L_WAIT


def test_the_longest_seq_and_one_past_it(fw):
    q = Requests(fw)
    q.take(b'a' * 23 + b'\nscan\n')
    assert libup(fw).seq == b'a' * 23
    libup(fw).state = L_IDLE
    q.take(b'b' * 24 + b'\nscan\n')
    assert q.answer() == b'b' * 24 + b' error Seq too long\n' and libup(fw).state == L_IDLE


def test_a_refusal_is_written_once(fw):
    q = Requests(fw)
    q.take(b'\nscan\n')
    assert q.answer() == b' error Missing seq\n'
    renames = len(q.world.of('rename'))
    q.take(b'\nscan\n')
    assert len(q.world.of('rename')) == renames


def test_a_long_first_line_is_refused_whole(fw):
    q = Requests(fw)
    q.take(b'x' * 500 + b'\n')
    assert q.answer() == b'x' * 62 + b' error Seq too long\n'  # the head read's 64 bytes, less state_read's two


def test_a_file_replaced_between_the_reads_waits_for_the_next_poll(fw):
    q = Requests(fw)
    world = q.world
    world.files[b'/tmp/q2-foo.library'] = b'7\nscan\n'
    original = world.fread
    reads = []
    def fread(buf, size, n, f, *_):
        reads.append(n)
        if n > 100 and world.names[f] == b'/tmp/q2-foo.library':  # the whole file's read: it has moved on
            world.files[b'/tmp/q2-foo.library'] = b'8\nscan\n'
        return original(buf, size, n, f)
    fw.mock('fw_fread', fread)
    fw.fn('addon_library__library_take', None, C.c_char_p)(b'foo')
    assert libup(fw).state == L_IDLE and libup(fw).taken[0].seq == b'' and q.answer() is None


def test_no_request_no_answer(fw):
    q = Requests(fw)
    q.take(None)
    assert q.answer() is None and libup(fw).done == b''


def test_each_app_keeps_its_own_seq(fw):
    q = Requests(fw)
    q.take(b'7\n', b'one')
    q.take(b'7\n', b'two')
    assert q.answer(b'one') == q.answer(b'two') == b'7 ok\n'
    assert [libup(fw).taken[i].id for i in range(2)] == [b'one', b'two']


def test_more_apps_than_slots_are_left_alone(fw):
    q = Requests(fw)
    for i in range(APPS_MAX):
        q.take(b'7\n', b'a%d' % i)
    q.take(b'7\n', b'late')
    assert q.answer(b'late') is None


def done(fw, why=None):
    fw.fn('addon_library__library_done', None, C.c_char_p)(why)


def listing(fw, q, raw):
    """A request's list as library_parse left it, made by hand; the buffer library_take allocates."""
    up = libup(fw)
    up.list = block(fw, size=LIB_MAX + LIB_MAX + LIB_MAX // 8)
    C.memmove(up.list, raw, len(raw))
    up.seq, up.done, up.state = b'7', b'/tmp/q2-foo.library.done', L_IMPORT


def test_the_answer_names_each_add_left_alone(fw):
    q = Requests(fw)
    listing(fw, q, b'ia.m3u\0eb.m3u\0ec.m3u\0\0')
    done(fw)
    assert q.answer() == f'7 ok\nexists {LIB_DIR}b.m3u\nexists {LIB_DIR}c.m3u\n'.encode() and libup(fw).state == L_IDLE


def test_an_error_has_no_exists_lines_of_its_own_but_keeps_them(fw):
    q = Requests(fw)
    listing(fw, q, b'eb.m3u\0\0')
    done(fw, b'Bad')
    assert q.answer() == f'7 error Bad\nexists {LIB_DIR}b.m3u\n'.encode()


def test_the_largest_answer_fits_its_buffer(fw):
    q = Requests(fw)
    count = LIB_MAX // 36  # each add's line is 36 bytes at least
    listing(fw, q, b'ex.m3u\0' * count + b'\0')
    done(fw)
    assert q.answer().count(b'\n') == count + 1


def test_a_write_that_fails_says_so_alone(fw):
    q = Requests(fw)
    listing(fw, q, b'eb.m3u\0\0')
    writes = []
    def fail_first(name):
        writes.append(name)
        return len(writes) == 1
    q.world.fail_write = fail_first
    done(fw)
    assert q.answer() == b"7 error Couldn't write the answer\n"


def test_no_answer_at_all_cleans_up(fw):
    q = Requests(fw)
    listing(fw, q, b'\0')
    q.world.fail_write = lambda name: True
    done(fw)
    assert q.answer() is None and (b'/tmp/q2-library.tmp',) in q.world.of('unlink') and libup(fw).state == L_IDLE


def test_adds_with_no_playlist_of_their_name_are_imported(fw):
    q = Requests(fw)
    listing(fw, q, b'aa.m3u\0ib.m3u\0\0')
    assert fw.fn('addon_library__library_adds', C.c_int)() == 1 and q.files() == [b'ia.m3u', b'ib.m3u']


def test_nothing_to_import(fw):
    q = Requests(fw)
    listing(fw, q, b'eb.m3u\0\0')
    assert fw.fn('addon_library__library_adds', C.c_int)() == 0


def test_an_imported_file_with_no_playlist_is_named_without_its_extension(fw):
    q = Requests(fw)
    listing(fw, q, b'ea.m3u\0ibig one.m3u\0\0')
    why = block(fw, size=300)
    assert fw.fn('addon_library__library_missing', C.c_char_p, C.c_void_p, C.c_uint)(why, 300) == b"Couldn't import big one"


def test_a_list_with_nothing_imported_misses_nothing(fw):
    q = Requests(fw)
    listing(fw, q, b'ea.m3u\0\0')
    assert fw.fn('addon_library__library_missing', C.c_char_p, C.c_void_p, C.c_uint)(block(fw, size=300), 300) is None


def test_the_import_sees_only_the_files_it_named(fw):
    q = Requests(fw)
    listing(fw, q, b'ia.m3u\0eb.m3u\0\0')
    up = libup(fw)
    up.only = up.list
    named = fw.fn('addon_library__listed', C.c_size_t, C.c_char_p)
    assert named(f'{LIB_DIR}a.m3u'.encode()) == up.list
    assert named(f'{LIB_DIR}b.m3u'.encode()) == 0     # left alone
    assert named(f'{LIB_DIR}c.m3u'.encode()) == 0
    assert named(b'/mnt/mmc/a.m3u') == 0


@pytest.mark.parametrize('result', [0, -1])
def test_an_empty_or_failed_playlist_listing_keeps_stocks_result(fw, result):
    World(fw)
    fw.mock('toolsGetDirectoryM3u8', lambda *_: result)
    assert fw.fn('addon_m3u_dir', C.c_int, C.c_char_p, C.c_void_p)(LIB_DIR.encode(), None) == result


def test_hostile_requests(fw):
    q = Requests(fw, 'a.m3u')
    samples = [f'7\r\nscan\nimport {PL}\nadd {PL}\n'.encode(), f'8\nadd {LIB_DIR}{"n" * 80}.m3u\nimport {LIB_DIR}x/y\n'.encode()]
    for k, raw in enumerate(hostile(46, samples, 800, b'\n\r /.\xff', 120, b'\n')):
        libup(fw).state = L_IDLE
        q.world.names.clear()
        q.take(raw)
        if libup(fw).state != L_IDLE:
            for f in q.files():
                assert f[:1] in (b'a', b'i') and f[1:].lower().endswith(b'.m3u') and b'/' not in f and len(f) <= 1 + 63 + 4
    assert libup(fw).list


class Library:
    """A card app's library request run by addon_poll's passes: its file in /tmp; the windows open (the window
    manager's children, the status bar among them); stock's scan dialog, whose own loop polls while the scan
    runs; the database's playlists, which Playlists' list (p_deque_playlist) holds only once Library → Playlists
    has loaded it (load_localclass_list 0xf00b), empty before; and stock's Import Playlists, whose listing of
    LIB_DIR is addon_m3u_dir's, which replaces or creates a playlist named after each file it imports, stopping
    at a create that fails, and reloads the list."""
    def __init__(self, fw, *exports, playlists=(), windows=(b'home_page',), **apps):
        self.fw, self.keep = fw, []
        self.world = card(fw, **(apps or {'foo': b'name=Foo\n'}))
        self.world.files[b'/tmp/mmc_add'] = b''  # the card is in
        self.exports = [e.encode() for e in exports]
        for name in self.exports:
            self.world.files[LIB_DIR.encode() + name] = b''
        scan(fw)
        self.deques = Deques(fw)
        self.stored = list(playlists)
        self.playlists, self.shown = self.deques.new(), self.deques.new()
        fw.var('fw_ctx_p_deque_playlist', C.c_uint).value = self.playlists
        fw.var('fw_ctx_p_deque_showlist', C.c_uint).value = self.shown
        fw.mock('stock_localclass_trampoline', self.load)
        self.bar = text(b'status_bar')
        fw.var('fw_ctx_system_bar', C.c_void_p).value = C.addressof(self.bar)
        self.show(*windows)
        fw.mock('widget_count_children', lambda *_: len(self.open))
        fw.mock('widget_get_child', lambda wm, i, *_: C.addressof(self.open[i]))
        fw.mock('widget_get_prop_str', lambda w, key, default, *_: w)  # a window here is its name
        self.scans, self.toasts, self.imports, self.scanning = 0, [], [], False
        self.dialog, self.lingers, self.result, self.refused = True, False, 0, set()
        fw.mock('navigator_to_with_context', self.navigate)
        fw.mock('navigator_window_is_exist', lambda name, *_: self.scanning and C.string_at(name) == b'updatemusic_dialog')
        fw.mock('toolsGetDirectoryM3u8', self.listing)
        fw.mock('stock_m3u_parse_trampoline', lambda *_: 0)
        fw.mock('importPlayList', self.import_)

    def record(self, offset, value):
        chars, r = C.create_string_buffer(value), C.create_string_buffer(0x60)
        struct.pack_into('<Q', r, offset, C.addressof(chars))
        self.keep += [chars, r]
        return C.addressof(r)

    def reload(self):
        self.deques[self.playlists][:] = [self.record(REC_NAME, name) for name in self.stored]

    def load(self, cls, *_):
        """Stock's load_localclass_list: Playlists' (0xf00b) reads the database's into p_deque_playlist and
        shows them."""
        if cls != 0xf00b:
            return 0
        self.reload()
        self.deques[self.shown][:] = self.deques[self.playlists]
        return len(self.stored)

    def show(self, *windows):
        self.open = [self.bar, *(text(w) for w in windows)]

    def navigate(self, name, ctx, *_):
        name = C.string_at(name)
        if name == b'dialog/updatemusic_dialog':  # its own loop until the scan is over
            self.scans += 1
            self.scanning = self.dialog
            self.poll()
            self.poll()
            self.scanning = self.dialog and self.lingers
        elif name == b'dialog/msginfo_dialog':  # a toast, whose dialog runs a loop of its own too
            self.toasts.append(C.string_at(ctx + 8))
            self.poll()

    def listing(self, folder, dq, *_):
        assert C.string_at(folder) == LIB_DIR.encode()
        self.deques[dq][:] = [self.record(REC_PATH, LIB_DIR.encode() + e) for e in self.exports]
        return len(self.exports)

    def import_(self, *_):
        listed = self.deques.new()
        n = self.fw.fn('addon_m3u_dir', C.c_int, C.c_char_p, C.c_void_p)(LIB_DIR.encode(), listed)
        names = [string_at(r, REC_PATH)[len(LIB_DIR):] for r in self.deques[listed]]
        assert n == len(names)
        self.imports.append(names)
        read = self.fw.fn('addon_m3u_at', C.c_void_p, C.c_void_p, C.c_uint)
        for i, name in enumerate(names):
            if not read(listed, i):
                continue
            if name in self.refused:  # a failed create stops stock, which returns as if done
                break
            self.stored = [s for s in self.stored if s != name[:-4]] + [name[:-4]]  # a same-named one replaced
        self.reload()
        return self.result

    def request(self, raw, app=b'foo'):
        self.world.files[b'/tmp/q2-%s.library' % app] = raw

    def answer(self, app=b'foo'):
        return self.world.files.get(b'/tmp/q2-%s.library.done' % app)

    def poll(self):
        addon_poll(self.fw, self.world)


def test_an_apps_request_scans_then_imports_what_it_names_and_answers(fw):
    lib = Library(fw, 'mine.m3u', 'a.m3u', 'c.m3u', 'b.m3u', playlists=[b'c'])
    lib.request(f'7\nscan\nimport {LIB_DIR}a.m3u\nadd {LIB_DIR}b.m3u\nadd {LIB_DIR}c.m3u\n'.encode())
    lib.poll()
    assert lib.scans == 1 and lib.imports == [] and lib.answer() is None
    lib.poll()
    # what it named, but not an add whose playlist is there already, nor the user's own export beside them
    assert lib.imports == [[b'a.m3u', b'b.m3u']] and not libup(fw).only
    assert not fw.calls('fw__deque_push_back') and not fw.calls('fw_deque_assign')
    assert lib.answer() == f'7 ok\nexists {LIB_DIR}c.m3u\n'.encode() and lib.toasts == [b'Playlists updated']
    lib.poll()
    assert lib.scans == 1 and len(lib.imports) == 1 and libup(fw).state == L_IDLE  # done once


@pytest.mark.parametrize('row', [b'library', b'games'])
def test_an_app_whose_row_is_not_streaming_s_is_asked_for_its_request_too(fw, row):
    lib = Library(fw, 'a.m3u', gone=b'name=Gone\n', foo=b'name=Foo\nrow=%s\n' % row)
    del lib.world.files[b'/mnt/mmc/.gone/q2-gone']  # a slot before it whose app left the card: passed over
    scan(fw)
    assert ap(fw).cnt[0] == 0
    lib.request(f'7\nimport {LIB_DIR}a.m3u\n'.encode())
    lib.poll()
    assert lib.imports == [[b'a.m3u']] and lib.answer() == b'7 ok\n'


def test_playlists_are_loaded_before_the_adds_are_looked_up(fw):
    lib = Library(fw, 'b.m3u', playlists=[b'b'])  # in the database, but Playlists not opened since the boot
    assert lib.deques[lib.playlists] == []
    lib.request(f'7\nadd {LIB_DIR}b.m3u\n'.encode())
    lib.poll()
    assert lib.imports == [] and lib.answer() == f'7 ok\nexists {LIB_DIR}b.m3u\n'.encode()


@pytest.mark.parametrize('window', [b'localmusic_page', b'unknown_page', b''])
def test_a_window_that_may_hold_library_records_holds_the_request(fw, window):
    lib = Library(fw, 'a.m3u', windows=(b'home_page', window, b'playing_page'))
    lib.request(f'7\nscan\nimport {LIB_DIR}a.m3u\n'.encode())
    lib.poll()
    lib.poll()
    assert lib.scans == 0 and lib.answer() is None and libup(fw).state == L_WAIT
    lib.show(b'home_page', b'playing_page', b'addon_page', b'qrcode_page', b'equalizer_page')
    lib.poll()
    lib.poll()
    assert lib.scans == 1 and lib.answer() == b'7 ok\n'


def test_an_import_waits_for_a_window_too(fw):
    lib = Library(fw, 'a.m3u', windows=(b'localmusic_page',))
    lib.request(f'7\nimport {LIB_DIR}a.m3u\n'.encode())
    lib.poll()
    assert libup(fw).state == L_IMPORT and lib.imports == []
    lib.show(b'stream_page')
    lib.poll()
    assert lib.imports == [[b'a.m3u']]


@pytest.mark.parametrize('status,lit,airplay,receiver,holds', [
    (2, 0, 0, 0, 1),  # the player playing
    (3, 1, 0, 0, 1),  # paused under a lit screen: the scan's dialog would stop it, losing its place
    (3, 0, 0, 0, 0),
    (1, 1, 0, 0, 0),  # stopped
    (1, 0, 2, 0, 1),  # AirPlay
    (1, 0, 0, 2, 1),  # the Bluetooth receiver
])
def test_what_plays_holds_the_scan(fw, status, lit, airplay, receiver, holds):
    lib = Library(fw)
    fw.mock('mclGetPlayStatus', lambda *_: status)
    fw.mock('airplayGetFlag', lambda *_: airplay)
    fw.var('g_backlight_status', C.c_ubyte).value = lit
    fw.var('bt__recv_pageflag', C.c_ubyte).value = receiver
    lib.request(b'7\nscan\n')
    lib.poll()
    assert lib.scans == 1 - holds and libup(fw).state == (L_WAIT if holds else L_SCAN)


def test_a_paused_song_under_a_lit_screen_lets_an_import_run(fw):
    lib = Library(fw, 'a.m3u')
    fw.mock('mclGetPlayStatus', lambda *_: 3)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    lib.request(f'7\nimport {LIB_DIR}a.m3u\n'.encode())
    lib.poll()
    assert lib.imports == [[b'a.m3u']]


def test_the_import_waits_for_the_scan_to_be_over(fw):
    lib = Library(fw, 'a.m3u')
    lib.lingers = True  # its thread still running once the dialog is gone
    lib.request(f'7\nscan\nimport {LIB_DIR}a.m3u\n'.encode())
    lib.poll()
    lib.poll()
    assert lib.imports == [] and libup(fw).state == L_SCAN
    lib.scanning = False
    lib.poll()
    assert lib.imports == [[b'a.m3u']] and lib.answer() == b'7 ok\n'


def test_an_import_reads_its_songs_under_the_watchdog_s_long_span(fw, power):
    from test_nav_library_pages import long_span
    lib, seen = Library(fw, 'a.m3u'), []
    asked, listing = long_span(power), lib.listing
    fw.mock('toolsGetDirectoryM3u8', lambda *a: seen.append(asked()) or listing(*a))
    lib.request(f'7\nimport {LIB_DIR}a.m3u\n'.encode())
    lib.poll()
    assert lib.imports == [[b'a.m3u']] and seen == [1]


def test_a_scan_alone_is_answered_once_it_is_over(fw):
    lib = Library(fw)
    lib.request(b'7\nscan\n')
    lib.poll()
    lib.poll()
    assert lib.answer() == b'7 ok\n' and lib.imports == [] and lib.toasts == []


def test_a_scan_never_seen_is_an_error_not_an_ok(fw):
    lib = Library(fw)
    lib.dialog = False  # its dialog never opened
    lib.request(b'7\nscan\n')
    lib.poll()
    lib.poll()
    assert lib.scans == 1 and lib.answer() == b"7 error Couldn't start the scan\n"


def test_a_scan_over_before_the_next_look_is_ok_and_one_that_never_started_is_not(fw, monkeypatch):
    lib = Library(fw)
    monkeypatch.setattr(lib, 'poll', lambda: None)  # stock's dialog is over before a pass comes
    lib.lingers = True  # the scan still shows as the dialog's call returns
    lib.request(b'7\nscan\n')
    addon_poll(fw, lib.world)
    lib.scanning = False
    addon_poll(fw, lib.world)
    assert lib.scans == 1 and lib.answer() == b'7 ok\n'
    lib.dialog = False
    lib.request(b'8\nscan\n')
    addon_poll(fw, lib.world)
    addon_poll(fw, lib.world)
    assert lib.scans == 2 and lib.answer() == b"8 error Couldn't start the scan\n"


def test_a_playlist_stock_didnt_create_is_the_answer(fw):
    lib = Library(fw, 'a.m3u', 'big one.m3u')
    lib.refused.add(b'big one.m3u')  # the 100 playlists' cap, say
    lib.request(f'7\nimport {LIB_DIR}a.m3u\nimport {LIB_DIR}big one.m3u\n'.encode())
    lib.poll()
    assert lib.answer() == b"7 error Couldn't import big one\n" and lib.toasts == [b"Couldn't import big one"]


def test_the_card_gone_during_the_import_is_the_answer(fw):
    lib = Library(fw, 'a.m3u')
    lib.result = -2
    lib.request(f'7\nimport {LIB_DIR}a.m3u\n'.encode())
    lib.poll()
    assert lib.answer() == b'7 error No memory card\n' and lib.toasts == [b'No memory card']


def test_adds_whose_playlists_are_there_import_nothing(fw):
    lib = Library(fw, 'c.m3u', 'd.m3u', playlists=[b'c', b'd'])
    lib.request(f'7\nadd {LIB_DIR}c.m3u\nadd {LIB_DIR}d.m3u\n'.encode())
    lib.poll()
    assert lib.imports == [] and lib.toasts == []
    assert lib.answer() == f'7 ok\nexists {LIB_DIR}c.m3u\nexists {LIB_DIR}d.m3u\n'.encode()


@pytest.mark.parametrize('there', [b'c.m3u', b'c.m', b'cc', b'', b'd'])
def test_an_add_is_left_alone_only_for_a_playlist_of_its_whole_name(fw, there):
    lib = Library(fw, 'c.m3u', playlists=[there])
    lib.request(f'7\nadd {LIB_DIR}c.m3u\n'.encode())
    lib.poll()
    assert lib.imports == [[b'c.m3u']]


def test_requests_are_looked_at_every_half_second(fw):
    lib = Library(fw)
    poll = fw.fn('addon_poll', None)
    lib.request(b'7\n')
    poll()
    assert lib.answer() == b'7 ok\n'
    lib.request(b'8\n')
    lib.world.ms += 499
    poll()
    assert lib.answer() == b'7 ok\n'
    lib.world.ms += 1
    poll()
    assert lib.answer() == b'8 ok\n'


def player_app(fw):
    """A player=1 app on the card, scanned, its loop running (its pid file there), the player stopped."""
    world = card(fw, foo=b'name=Foo\nplayer=1\n')
    scan(fw)
    fw.mock('mclGetPlayStatus', lambda *_: 1)
    foo = ap(fw).a[0]
    world.files[foo.pid] = b'1'
    return world, foo


def test_addon_poll_asks_a_launched_player_app_and_keeps_the_state_for_it(fw):
    """Each pass asks a launched player=1 app's request (addon_player_ask) and keeps /tmp/q2-player for it."""
    world, foo = player_app(fw)
    foo.launched = 1
    world.files[b'/tmp/q2-foo.player'] = b's1\n'
    live = fw.fn('addon_player_live', C.c_int)
    fw.fn('addon_poll', None)()
    assert world.files.get(b'/tmp/q2-foo.player.done') == b's1 ok\n' and b'/tmp/q2-player' in world.files
    assert live() == 1  # a dark pass mid-track keeps its short idle for the requests (ui_loop.c)
    foo.launched = 0
    world.files.pop(foo.pid)  # stopped: its loop gone
    fw.fn('addon_poll', None)()
    assert live() == 0


def test_addon_poll_keeps_the_state_for_a_restarting_player_app_and_asks_it_nothing(fw):
    """Waiting on Retry (its old loop still there) the app keeps its state, but its request waits until it runs."""
    world, foo = player_app(fw)
    foo.restart = 1
    world.files[b'/tmp/q2-foo.player'] = b's1\n'
    fw.fn('addon_poll', None)()
    assert b'/tmp/q2-foo.player.done' not in world.files and b'/tmp/q2-player' in world.files
    assert fw.fn('addon_player_live', C.c_int)() == 1


def test_addon_poll_runs_the_wifi_follower(fw):
    """addon_wifi_poll is polled once per addon_poll pass (addon_wifi.c): the link up starts a wifi=1 app."""
    world = card(fw, vpn=b'name=Tunnel\nwifi=1\n')
    fw.mock('networkGetConnectStatus', lambda *_: 1)
    fw.mock('get_wifisignal', lambda *_: 0)
    poll = fw.fn('addon_poll', None)
    poll()
    world.ms += 500
    poll()
    assert world.of('system').count((b'Q2_APP_DIR=/mnt/mmc/.vpn /bin/sh /mnt/mmc/.vpn/run',)) == 1


def test_addon_poll_takes_a_crashed_run_s_playing_file_away(fw):
    """addon_playing_poll is looked at from addon_poll: at its first look a crashed run's /tmp/q2-playing goes."""
    world = card(fw)
    fw.mock('mclGetPlayStatus', lambda *_: 1)
    world.files[b'/tmp/q2-playing'] = b'/mnt/mmc/old.flac'
    fw.fn('addon_poll', None)()
    assert b'/tmp/q2-playing' not in world.files


def test_one_request_at_a_time_and_none_from_a_dialogs_own_loop(fw):
    lib = Library(fw, 'a.m3u', foo=b'name=Alpha\n', bar=b'name=Beta\n')
    lib.request(f'7\nscan\nimport {LIB_DIR}a.m3u\n'.encode(), b'foo')
    lib.request(b'5\n', b'bar')
    lib.poll()
    assert lib.scans == 1 and lib.answer(b'bar') is None  # its scan dialog's polls took nothing
    lib.poll()
    # foo's answered before its toast, whose own loop polled with no request running: that took none either
    assert lib.answer(b'foo') == b'7 ok\n' and lib.toasts == [b'Playlists updated'] and lib.answer(b'bar') is None
    lib.poll()
    assert lib.answer(b'bar') == b'5 ok\n' and lib.imports == [[b'a.m3u']]


def test_stocks_own_import_row_still_gets_the_whole_folder(fw):
    lib = Library(fw, 'a.m3u', 'mine.m3u')
    listed = lib.deques.new()
    assert fw.fn('addon_m3u_dir', C.c_int, C.c_char_p, C.c_void_p)(LIB_DIR.encode(), listed) == 2
    assert [string_at(r, REC_PATH) for r in lib.deques[listed]] == [f'{LIB_DIR}a.m3u'.encode(), f'{LIB_DIR}mine.m3u'.encode()]


SAFE = {'Gym.m3u': b'#EXTM3U\n/mnt/mmc/a.flac\n', 'Cleared.m3u': b'#EXTM3U\n', 'B.O.M.m3u': b'\xef\xbb\xbf#EXTM3U\n', '\u4e2d\u6587.M3U8': b'a.mp3'}
BLANK = {'Empty.m3u': b'', 'Nuls.m3u': b'\0' * 4096, 'Gone.m3u': None, 'x.y.m3u8': b'', '\u6b4c\u5355 \U0001f3a7.M3U': b''}


def own_import(fw, files, playlists, read_error=None):
    """What stock's own Import Playlists gets of files ({name: bytes}, None: unreadable) over these playlists.
    For read_error the supplied bytes end in a read error instead of EOF."""
    lib = Library(fw, *files, playlists=[p.encode() for p in playlists])
    lib.reload()
    if read_error:
        failed = f'{LIB_DIR}{read_error}'.encode()
        fw.mock('fw_ferror', lambda f, *_: lib.world.names[f] == failed and lib.world.at[f] == len(lib.world.files[failed]))
    for name, data in files.items():
        path = f'{LIB_DIR}{name}'.encode()
        lib.world.files.pop(path)
        if data is not None:
            lib.world.files[path] = data
    listed = lib.deques.new()
    n = fw.fn('addon_m3u_dir', C.c_int, C.c_char_p, C.c_void_p)(LIB_DIR.encode(), listed)
    assert n == len(lib.deques[listed])
    return [string_at(r, REC_PATH).decode()[len(LIB_DIR):] for r in lib.deques[listed]]


def test_a_file_with_nothing_to_import_leaves_its_playlist_alone(fw):
    """Stock deletes the playlist of the same name before it reads the file. A playlist saved with no songs in it still
    has its header, so it goes on, as does every file with text."""
    files = {k: v for pair in zip(BLANK.items(), [*SAFE.items(), ('Last.m3u', b'a')]) for k, v in pair}
    assert own_import(fw, files, [name.rpartition('.')[0] for name in files]) == [*SAFE, 'Last.m3u']


@pytest.mark.parametrize('encoding', ['utf-8', 'utf-8-sig', 'utf-16-le', 'utf-16-be'])
def test_a_playlist_needs_more_than_a_byte_order_mark_or_blank_lines(fw, encoding):
    mark = '\ufeff' if encoding.startswith('utf-16') else ''
    files = {name: (mark + content).encode(encoding) for name, content in
             [('Mark.m3u', ''), ('Blank.m3u', ' \t\r\n' * 300), ('Songs.m3u', '\r\n' * 300 + '\u6b4c.mp3'), ('Clear.m3u', '#EXTM3U\n')]}
    assert own_import(fw, files, ['Mark', 'Blank', 'Songs', 'Clear']) == ['Songs.m3u', 'Clear.m3u']


def test_one_byte_of_a_utf16_mark_is_still_text_in_a_single_byte_playlist(fw):
    files = {'Thorn.m3u': b'\xfe\n', 'Y.m3u': b'\xff\n'}
    assert own_import(fw, files, ['Thorn', 'Y']) == list(files)


@pytest.mark.parametrize('songs', [0, 32, 100])
def test_a_read_error_after_the_header_leaves_the_playlist_alone(fw, songs):
    data = b'#EXTM3U\n' + b'/mnt/mmc/a.flac\n' * songs
    files = {'Gym.m3u': data, 'Walk.m3u': data}
    assert own_import(fw, files, ['Gym', 'Walk'], read_error='Gym.m3u') == ['Walk.m3u']


def test_a_failed_close_leaves_the_playlist_alone(fw):
    fw.mock('fw_fclose', lambda *_: -1)
    assert own_import(fw, {'Gym.m3u': b'#EXTM3U\n'}, ['Gym']) == []


@pytest.mark.parametrize('fault', ['open', 'reopen', 'probe', 'seek', 'convert', 'read', 'close', None])
def test_a_failure_in_the_parser_after_the_file_passed_the_first_read_skips_only_that_file(fw, fault):
    lib = Library(fw, 'Gym.m3u', 'Walk.m3u', playlists=[b'Gym', b'Walk'])
    lib.reload()
    for name in lib.exports:
        lib.world.files[LIB_DIR.encode() + name] = b'#EXTM3U\n/mnt/mmc/a.flac\n'
    files = lib.deques.new()
    assert fw.fn('addon_m3u_dir', C.c_int, C.c_char_p, C.c_void_p)(LIB_DIR.encode(), files) == 2
    end = fw.fn('addon_m3u_end', C.c_int, C.c_void_p)
    reopen = fw.fn('addon_m3u_open', C.c_void_p, C.c_void_p, C.c_char_p)
    close = fw.fn('addon_m3u_close', None, C.c_void_p)
    seek = fw.fn('addon_m3u_seek', None, C.c_void_p, C.c_long, C.c_int)
    convert = fw.fn('addon_m3u_convert', None, C.c_char_p)
    fw.mock('fw_ferror', lambda f, *_: (f == 1 and fault == 'probe') or (f == 2 and fault == 'read'))
    fw.mock('fw_fclose', lambda f, *_: -1 if f == 2 and fault == 'close' else 0)
    fw.mock('fw_fseek', lambda f, *_: -1 if f == 1 and fault == 'seek' else 0)
    fw.mock('fw_system', lambda *_: 256 if fault == 'convert' else 0)
    fw.mock('fw_feof', lambda f, *_: f == 2 and fault != 'read')
    ended = []

    def parse(path, *_):
        if C.string_at(path).endswith(b'Walk.m3u'):
            return 0  # intentionally empty
        if fault == 'open':
            return -1
        if fault == 'reopen':
            del lib.world.files[C.string_at(path)]
        reopen(path, b'rb')
        seek(1, -1, 1)
        close(1)
        convert(b'iconv')
        ended.append(end(2))
        close(2)
        return 1  # stock can return rows even after a failed read or conversion

    fw.mock('stock_m3u_parse_trampoline', parse)
    read = fw.fn('addon_m3u_at', C.c_void_p, C.c_void_p, C.c_uint)
    assert read(files, 0) == (None if fault else lib.deques[files][0])
    assert ended == ([] if fault == 'open' else [1])
    assert read(files, 1) == lib.deques[files][1]
    assert len(fw.calls('stock_m3u_parse_trampoline')) == 2


def test_a_failed_replacement_cannot_report_an_apps_old_playlist_as_imported(fw):
    lib = Library(fw, 'old.m3u', 'new.m3u', playlists=[b'old'])
    fw.mock('stock_m3u_parse_trampoline', lambda path, *_: -1 if C.string_at(path).endswith(b'old.m3u') else 1)
    lib.request(f'7\nimport {LIB_DIR}old.m3u\nimport {LIB_DIR}new.m3u\n'.encode())
    lib.poll()
    assert lib.answer() == b"7 error Couldn't import old\n"
    assert lib.stored == [b'old', b'new']


@pytest.mark.parametrize('encoding', ['utf-8', 'utf-16-le', 'utf-16-be'])
def test_a_playlist_ending_on_a_block_boundary_is_read_to_the_end(fw, encoding):
    mark = '\ufeff' if encoding.startswith('utf-16') else ''
    data = (mark + '#EXTM3U\n').ljust(512 if mark else 1024).encode(encoding)
    assert own_import(fw, {'Gym.m3u': data}, ['Gym']) == ['Gym.m3u']


def test_a_blank_file_named_as_no_playlist_is_goes_on_to_stock(fw):
    assert own_import(fw, BLANK, ['Empt', 'Empty2', 'nuls', 'x', 'Gone.m3u']) == list(BLANK)


def test_a_card_app_s_blank_file_is_imported_as_it_asked(fw):
    lib = Library(fw, 'a.m3u', playlists=[b'a'])
    lib.request(f'7\nimport {LIB_DIR}a.m3u\n'.encode())
    lib.poll()
    assert lib.imports == [[b'a.m3u']] and lib.answer() == b'7 ok\n'


def scope(fw):
    return fw.var('library_scope__scope', Scope)


def add(fw, path, visible=0):
    fw.fn('library_scope__scope_add', None, C.c_char_p, C.c_int)(path, visible)


def rules(fw):
    out, r = [], scope(fw).rules
    while r:
        out.append((C.string_at(C.addressof(r.contents) + C.sizeof(Rule)), r.contents.length, r.contents.visible))
        r = r.contents.next
    return out


def test_a_rule_is_its_folder_with_a_slash(fw):
    scope(fw).bytes = 32
    add(fw, b'/mnt/mmc/A', 1)
    assert rules(fw) == [(b'/mnt/mmc/A/', 11, 1)] and scope(fw).bytes == 32 + 10 * 2 + 96


def test_descendants_come_before_ancestors(fw):
    scope(fw).bytes = 32
    for path in (b'/a', b'/a/b/c', b'/a/b', b'/z'):
        add(fw, path)
    assert [r[0] for r in rules(fw)] == [b'/a/b/c/', b'/a/b/', b'/z/', b'/a/']


def test_the_budget_is_held_to_the_byte(fw):
    s = scope(fw)
    s.bytes = SCOPE_MAX - (5 * 2 + 96)
    add(fw, b'/abcd')
    assert s.failed == 0 and s.bytes == SCOPE_MAX and len(rules(fw)) == 1
    add(fw, b'')
    assert s.failed == 1 and len(rules(fw)) == 1


def query(fw, sql):
    p = fw.fn('library_scope_query', C.c_void_p, C.c_char_p)(sql)
    return C.string_at(p) if p else None


def predicate(fw):
    return query(fw, TOKEN)


def hidden(fw, path):
    return fw.fn('library_scope_hidden', C.c_int, C.c_char_p)(path)


def test_a_rule_as_sql(fw):
    World(fw, {RULES: b'0/mnt/mmc/A\n'})
    assert predicate(fw) == b"case when substr(fileurl,1,11)='/mnt/mmc/A/' collate nocase then 0 else 1 end"


def test_the_closest_marker_is_asked_first(fw):
    World(fw, {RULES: b'0/mnt/mmc/A\n1/mnt/mmc/A/B\n'})
    assert predicate(fw) == (b"case when substr(fileurl,1,13)='/mnt/mmc/A/B/' collate nocase then 1 "
                             b"when substr(fileurl,1,11)='/mnt/mmc/A/' collate nocase then 0 else 1 end")


def test_a_quote_in_a_folders_name_is_doubled(fw):
    World(fw, {RULES: b"0/mnt/mmc/It's\n"})
    assert predicate(fw) == b"case when substr(fileurl,1,14)='/mnt/mmc/It''s/' collate nocase then 0 else 1 end"


def test_substr_counts_characters_not_bytes(fw):
    World(fw, {RULES: '0/mnt/mmc/é好\n'.encode()})
    assert b'substr(fileurl,1,12)' in predicate(fw)


def test_no_rules_show_everything(fw):
    World(fw)
    assert predicate(fw) == b'1'
    assert query(fw, b'select 1') == b'select 1'


def test_a_query_is_expanded_where_its_token_is(fw):
    World(fw)
    assert query(fw, b'select * from t where ' + TOKEN + b' and x') == b'select * from t where 1 and x'


def test_every_token_in_a_query_is_expanded(fw):
    World(fw, {RULES: b'0/mnt/mmc/A\n'})
    rule = predicate(fw)
    assert query(fw, TOKEN + b' and (' + TOKEN + b')') == rule + b' and (' + rule + b')'


def test_a_scope_token_in_a_quoted_name_stays_in_the_name(fw):
    World(fw, {RULES: b'0/mnt/mmc/A\n'})
    name = b"album='It''s " + TOKEN + b"'"
    assert query(fw, name) == name
    assert query(fw, TOKEN + b' and ' + name + b' and ' + TOKEN) == predicate(fw) + b' and ' + name + b' and ' + predicate(fw)


def test_no_query_no_copy(fw):
    assert fw.fn('library_scope_query', C.c_void_p, C.c_char_p)(None) is None


@pytest.mark.parametrize('raw', [b'x/mnt\n', b'2/mnt\n', b'0mnt\n', b'0\n', b'\n', b'0/mnt/mmc/A', b'0/a\n1', b'0/mnt/mmc/A\0/B\n'])
def test_a_bad_rules_file_ignores_the_markers(fw, raw):
    World(fw, {RULES: raw})
    assert predicate(fw) == b'1' and hidden(fw, b'/mnt/mmc/A/x') == 0


def test_a_read_error_on_a_line_boundary_drops_the_partial_rules(fw):
    World(fw, {RULES: b'0/mnt/mmc/A\n'})
    fw.mock('fw_ferror', lambda *_: 1)
    assert predicate(fw) == b'1' and not hidden(fw, b'/mnt/mmc/A/x')


def test_rules_too_big_for_their_budget_ignore_the_markers(fw):
    line = b'0/mnt/mmc/' + b'a' * 200 + b'\n'  # 514 bytes of budget each, after the first 32
    world = World(fw, {RULES: line * 254})
    assert predicate(fw).count(b'when') == 254
    world.files[RULES] = line * 255
    scope(fw).ready = 0
    assert predicate(fw) == b'1'


def test_the_worst_rules_fit_their_sql(fw):
    line = b"0/mnt/mmc/" + b"'" * 1000 + b'\n'
    World(fw, {RULES: line * 40})
    sql = predicate(fw)
    assert sql.startswith(b'case when') and sql.endswith(b'else 1 end') and sql.count(b'when') == 40


def test_a_file_as_big_as_its_buffer_is_refused(fw):
    World(fw, {RULES: (b'0/a\n' * SCOPE_MAX)[:SCOPE_MAX]})
    assert predicate(fw) == b'1'


@pytest.mark.parametrize('path,yes', [
    (b'/mnt/mmc/A/x.flac', 1), (b'/MNT/MMC/a/x.flac', 1), (b'/mnt/mmc/A/B/x.flac', 0), (b'/mnt/mmc/A/B/C/x', 0), (b'/mnt/mmc/Ab/x', 0),
    (b'/mnt/mmc/A', 0), (b'/mnt/mmc/x.flac', 0), (b'/other/A/x', 0), (b'', 0),
])
def test_a_path_under_the_closest_marker(fw, path, yes):
    World(fw, {RULES: b'0/mnt/mmc/A\n1/mnt/mmc/A/B\n'})
    assert hidden(fw, path) == yes


def test_no_path_is_not_hidden(fw):
    assert hidden(fw, None) == 0


def test_rules_are_read_once_until_a_scan(fw):
    world = World(fw, {RULES: b'0/mnt/mmc/A\n'})
    assert hidden(fw, b'/mnt/mmc/A/x') == 1
    world.files[RULES] = b''
    assert hidden(fw, b'/mnt/mmc/A/x') == 1
    fw.fn('library_scope_scan', None)()
    assert hidden(fw, b'/mnt/mmc/A/x') == 0


def walked(fw, dirs, files=()):
    for path in files:
        folder, name = path.rsplit(b'/', 1)
        if not any(e.d_name == name for e in dirs[folder]):
            dirs[folder].append(d(name, 8))
    world = World(fw, {f: b'' for f in files}, dirs)
    fw.fn('library_scope_scan', None)()
    return world


def d(name, kind=4):
    return Dirent(d_name=name, d_type=kind)


def test_a_scan_saves_each_marker_folder(fw):
    world = walked(fw, {b'/mnt/mmc': [d(b'A'), d(b'B'), d(b'.hidden'), d(b'file', 8)], b'/mnt/mmc/A': [], b'/mnt/mmc/B': [d(b'C')], b'/mnt/mmc/B/C': []},
                   [b'/mnt/mmc/A/database.ignore', b'/mnt/mmc/B/C/.database.unignore'])
    assert world.written[RULES + b'.tmp'] == b'0/mnt/mmc/A\n1/mnt/mmc/B/C\n'
    assert world.of('rename') == [(RULES + b'.tmp', RULES)]
    assert not fw.calls('fw___xstat')


def test_unignore_wins_in_one_folder(fw):
    world = walked(fw, {b'/mnt/mmc': []}, [b'/mnt/mmc/database.ignore', b'/mnt/mmc/database.unignore'])
    assert world.written[RULES + b'.tmp'] == b'1/mnt/mmc\n'


def test_a_folder_of_that_name_is_no_marker(fw):
    world = walked(fw, {b'/mnt/mmc': [d(b'database.ignore')], b'/mnt/mmc/database.ignore': []})
    assert world.written[RULES + b'.tmp'] == b''


def test_only_regular_marker_files_count_even_without_a_directory_entry_type(fw):
    names = [d(b'.DATABASE.IGNORE', 0), d(b'database.unignore', 10), d(b'..database.unignore', 8)]
    world = walked(fw, {b'/mnt/mmc': names}, [b'/mnt/mmc/.DATABASE.IGNORE'])
    assert world.written[RULES + b'.tmp'] == b'0/mnt/mmc\n'
    assert len(fw.calls('fw___xstat')) == 1


def test_an_unknown_entry_is_looked_at(fw):
    world = walked(fw, {b'/mnt/mmc': [d(b'A', 0), d(b'f', 0)], b'/mnt/mmc/A': []}, [b'/mnt/mmc/f', b'/mnt/mmc/A/database.ignore'])
    assert world.written[RULES + b'.tmp'] == b'0/mnt/mmc/A\n'


def failed(world):
    return (RULES + b'.tmp',) in world.of('unlink') and (RULES,) in world.of('unlink') and not world.of('rename')


def test_a_card_too_deep_leaves_no_rules(fw):
    path, dirs = b'/mnt/mmc', {}
    for _ in range(70):
        dirs[path] = [d(b'x')]
        path += b'/x'
    assert failed(walked(fw, dirs))


def test_a_path_too_long_leaves_no_rules(fw):
    name = b'n' * 255
    path, dirs = b'/mnt/mmc', {}
    for _ in range(6):
        dirs[path] = [d(name)]
        path += b'/' + name
    assert failed(walked(fw, dirs))


def test_a_rules_file_that_cant_open_leaves_none(fw):
    world = World(fw, dirs={b'/mnt/mmc': []})
    fw.mock('fw_fopen', lambda *_: 0)
    fw.fn('library_scope_scan', None)()
    assert failed(world)


def test_a_failed_write_leaves_no_rules(fw):
    world = World(fw, {b'/mnt/mmc/database.ignore': b''}, {b'/mnt/mmc': [d(b'database.ignore', 8)]})
    world.fail_write = lambda name: True
    fw.fn('library_scope_scan', None)()
    assert failed(world)


def test_hostile_rules_files(fw):
    world = World(fw)
    samples = [b"0/mnt/mmc/A\n1/mnt/mmc/A/It's\n0/mnt/mmc/\xc3\xa9\n"]
    set_ = scope(fw)
    for raw in hostile(47, samples, 800, b"'\n01/", 120, b'\n'):
        world.files[RULES] = raw
        world.names.clear()
        set_.ready = 0
        sql = predicate(fw)
        assert sql == b'1' or (sql.startswith(b'case ') and sql.endswith(b'else 1 end'))
        hidden(fw, b'/mnt/mmc/A/x')


def shortcut(fw, app, pinned=False):
    """Home's shortcut row or pinned app with id app, clicked."""
    if pinned:
        Config(fw, SHORTCUT=b'0', SHORTCUT_APP=b'other', PINNED_APP=app)
        return fw.fn('home_pinned_open', C.c_int, C.c_void_p, C.c_void_p)
    Config(fw, SHORTCUT=b'0', SHORTCUT_APP=app)
    return fw.fn('home_shortcut_open', C.c_int, C.c_void_p, C.c_void_p)


@pytest.mark.parametrize('pinned', [False, True])
def test_a_card_game_shortcut_starts_it_with_the_sound(fw, pinned):
    card(fw, beats=b'name=Beats\ngame=1\naudio=1\n')
    fw.mock('fw_fork', lambda *_: 77)
    fw.mock('fw_socket', lambda *_: 9)
    seen = toasts(fw)
    assert shortcut(fw, b'beats', pinned)(None, None) == 0 and seen == []
    gm = fw.var('addon__gm', Game)
    assert (gm.pid, gm.audio, gm.sock, gm.path) == (77, 1, 9, b'/tmp/q2-beats.input.sock')
    assert fw.calls('player_stop') and fw.calls('mclSetMute') and fw.calls('device_set_volume')  # the jack readied, dac_take


@pytest.mark.parametrize('folder, said', [({}, b'beats is not on the card'),
                                          ({'beats': b'name=Beats\nhidden=1\n'}, b'Beats is not on the card')])
def test_a_card_app_shortcut_says_when_the_card_has_no_such_app(fw, folder, said):
    """No .beats, or a hidden one: named by its id until a scan has read its name."""
    card(fw, other=b'name=Other\ngame=1\n', **folder)
    fw.mock('fw_fork', lambda *_: 77)
    seen = toasts(fw)
    assert shortcut(fw, b'beats')(None, None) == 0
    assert seen == [said] and not fw.calls('fw_fork')


def test_a_retired_shortcut_never_opens_the_default_player(fw):
    world = card(fw, downpic=b'name=Old\n', rockbox=b'name=Player\ntakeover=1\n')
    seen = toasts(fw)
    open_shortcut = shortcut(fw, b'downpic')
    assert fw.fn('ipod_home_shown', C.c_int)() == 0
    assert fw.fn('shortcut_is_app', C.c_int)() == 0  # no pane.png in a reserved folder
    assert open_shortcut(None, None) == 0
    assert seen == [b'downpic is not on the card'] and not world.of('system')


@pytest.mark.parametrize('pinned', [False, True])
def test_a_card_app_shortcut_opens_its_page(fw, pinned):
    opened = shortcut(fw, b'foo', pinned)  # the settings read before the page's theme() reads them
    fw.fn('accent', C.c_int)()
    p = Page(fw, b'name=Foo\nrow=library\n', opens=False)
    assert opened(None, None) == 0
    assert p.pg.page == p.page and (p.top.op, p.top.title) == (b'menu', b'Foo')


@pytest.mark.parametrize('present', [False, True])
def test_centre_return_launches_its_game_after_both_releases_or_names_the_missing_app(fw, stock_bytes, present):
    keys = Input(fw, stock_bytes)
    card(fw, **({'beats': b'name=Beats\ngame=1\n'} if present else {}))
    Config(fw, SHORTCUT=2, CENTRERETURN=0, CENTRERETURN_APP=b'beats')
    fw.mock('fw_fork', lambda *_: 77)
    fw.mock('fw_socket', lambda *_: 9)
    seen = toasts(fw)
    keys(O['EVT_KEY_DOWN'], O['KEY_CENTER'])
    keys(O['EVT_KEY_DOWN'], O['KEY_RETURN'], 70)
    keys(O['EVT_KEY_UP'], O['KEY_CENTER'], 80)
    assert not seen and not fw.calls('fw_fork')
    keys(O['EVT_KEY_UP'], O['KEY_RETURN'], 30)
    assert fw.var('addon__gm', Game).pid == (77 if present else 0)
    assert seen == ([] if present else [b'beats is not on the card'])


def test_a_card_game_that_can_t_fork_says_so(fw):
    card(fw, beats=b'name=Beats\ngame=1\naudio=1\n')
    fw.mock('fw_fork', lambda *_: -1)
    seen = toasts(fw)
    assert shortcut(fw, b'beats')(None, None) == 0
    assert seen == [b"It couldn't start"] and fw.var('addon__gm', Game).pid == 0 and fw.calls('player_stop')
