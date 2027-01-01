"""secrets.c and scrobble.c's secrets path (docs/internals.md#scrobbling): a card app whose q2app says secrets=1 keeps
the scrobbling logins, over /tmp/q2-<id>.sock (Q2VAULT/1, one request a connection), and without one the upload is
main's, call for call."""
import ctypes as C

import pytest

from test_addon import Ap
from test_nav_library_pages import PROMPT, Up, call, ui  # noqa: F401 (ui: a fixture)
from test_scrobble import ACCOUNT, HEADER, INI, LB_ONLY, LOG, Card, Net, Upload, config, line

SOCK = b'/tmp/q2-vault.sock'
S_IFSOCK, S_IFLNK = 0o140000, 0o120000
CALL = 'fw_pthread_mutex_lock fw_fopen fw_fseek fw_ftell fw_fseek fw_fread fw_fclose fw_pthread_mutex_unlock'.split()
RETIRE = ('fw_pthread_mutex_lock fw_fopen fw_fseek fw_ftell fw_fseek fw_fopen fw_fwrite fw_fread fw_ferror fw_fflush fw_fileno fw_fsync '
          'fw_fclose fw___errno_location fw_fseek fw_fopen fw_fseek fw_ftell fw_fread fw_fwrite fw_fclose '
          'fw_fflush fw_fileno fw_fsync fw_fclose fw_rename '
          'fw_fopen fw_fileno fw_fsync fw_fclose fw_pthread_mutex_unlock '
          'fw_pthread_join').split()


class App:
    """A secrets app in addon.c's table (id vault) and its socket: stat'd as mode and uid, each connection one request,
    answered from copy (None: none saved). up: False, nothing listens."""
    def __init__(self, fw, copy=None, mode=S_IFSOCK, uid=0, up=True, listed=True):
        self.copy, self.mode, self.uid, self.up, self.requests, self.now = copy, mode, uid, up, [], 0
        if listed:
            ap = fw.var('addon__ap', Ap)
            ap.n, ap.a[0].id, ap.a[0].name, ap.a[0].present, ap.a[0].secrets, ap.a[0].root = 1, b'vault', b'Vault', 1, 1, 1
        self.req = b''
        self.out: bytes | None = b''
        fw.mock('fw___lxstat', self.stat)
        fw.mock('fw_socket', lambda *_: 5)
        fw.mock('fw_connect', self.connect)
        fw.mock('fw_select', lambda *_: 1)
        fw.mock('fw_send', self.send)
        fw.mock('spot_shut', lambda *_: 0)
        fw.mock('fw_recv', self.recv)
        fw.mock('fw_clock_gettime', self.clock)

    def clock(self, which, ts, *_):
        self.now += 1
        t = C.cast(ts, C.POINTER(C.c_long))  # now_ms's timespec: its nanoseconds too, or stack garbage
        t[0], t[1] = self.now, 0

    def stat(self, ver, path, st, *_):
        if C.string_at(path) != SOCK or not self.up:
            return -1
        words = C.cast(st, C.POINTER(C.c_uint))
        words[5], words[7] = self.mode, self.uid
        return 0

    def connect(self, fd, to, n, *_):
        assert C.string_at(to + 2) == SOCK
        self.req, self.out = b'', None
        return 0 if self.up else -1

    def send(self, fd, buf, n, *_):
        self.req += C.string_at(buf, n)
        return n

    def recv(self, fd, buf, n, *_):
        if self.out is None:
            head, op, body = self.req.split(b'\n', 2)
            assert head == b'Q2VAULT/1'
            self.requests.append((op.decode(), body))
            if op == b'put':
                self.copy = body
            self.out = b'Q2VAULT/1\n' + (b'ok\n' + (self.copy if op == b'get' else b'') if op == b'put' or self.copy is not None
                                         else b'none\n')
        piece, self.out = self.out[:n], self.out[n:]
        C.memmove(buf, piece, len(piece))
        return len(piece)


def ini(fw, card):
    """toolsReadConfig as stock's: card.files[path] read again at each call, lines trimmed, section and key in any case."""
    def lookup(path, section, key, out, default, *_):
        where, want = None, (C.string_at(section).decode().lower(), C.string_at(key).decode().lower())
        for raw in card.files.get(C.string_at(path).decode(), b'').decode().splitlines():
            s = raw.strip()
            if s.startswith('[') and s.endswith(']'):
                where = s[1:-1].strip().lower()
            elif '=' in s and (where, s.split('=', 1)[0].strip().lower()) == want:
                v = s.split('=', 1)[1].strip().encode()
                C.memmove(out, v + b'\0', len(v) + 1)
                return 1
        return -1
    fw.mock('toolsReadConfig', lookup)


def run(fw, file, copy=None, log=HEADER + line(), **app):
    card = Card(fw, {INI: file, LOG: log})
    ini(fw, card)
    net = Net(fw)
    vault = App(fw, copy, **app)
    return Upload(fw).run(), card, net, vault


def strip(fw):
    return fw.fn('scrobble_strip', C.c_int)()


FILE = b'[LISTENBRAINZ]\nTOKEN=tok\n\n[LASTFM]\nUSER=u\nPASSWORD=p&w\nAPI_KEY=key\nAPI_SECRET=sec\n[SCROBBLE]\nAUTO=1\n'
COPY = b'TOKEN=tok\nUSER=u\nSESSION_KEY=SK123\n'
STRIPPED = b'[LISTENBRAINZ]\nSECRETS=1\n\n[LASTFM]\nSECRETS=1\nUSER=u\nAPI_KEY=key\nAPI_SECRET=sec\n[SCROBBLE]\nAUTO=1\n'


# Without a secrets app: main's upload.

@pytest.mark.parametrize('values, reads', ((ACCOUNT, 6), (LB_ONLY, 7)))
def test_without_a_secrets_app_the_upload_is_main_s(fw, values, reads):
    """Main's calls in main's order: no socket, no stat, no wake, nothing written but the log's own files. A complete
    file reads what main reads; one without Last.fm reads its SECRETS key too."""
    read = config(fw, values)
    card, net = Card(fw, {LOG: HEADER + line()}), Net(fw)
    assert Upload(fw).run() == (1, 1, 1)
    names = [n for n, _ in fw.calls() if n not in ('tk_snprintf', 'fw_access') and not n.startswith(('fw_curl', 'fw_MD5'))]
    assert names == ['toolsReadConfig'] * reads + ['fw_pthread_create'] + CALL + RETIRE
    assert len(read) == reads and card.opened == [
        (LOG, 'rb'), (LOG, 'rb'), (LOG + '.tmp', 'wb'), (LOG + '.sent', 'ab'), (LOG, 'r')]
    assert len(net.to('listenbrainz')) == 1 and fw.var('scrobble__up', Up).app == b''


def secrets_app(fw, scan_first=True, **apps):
    from test_addon import card, scan
    card(fw, **apps)
    if scan_first:
        scan(fw)
    found = fw.fn('addon_secrets', C.c_int, C.c_char_p, C.c_char_p, C.c_int)
    id, name = C.create_string_buffer(16), C.create_string_buffer(32)
    return found(id, name, 0), id.value, name.value


def test_only_a_root_app_whose_q2app_says_secrets_1_is_one(fw):
    assert secrets_app(fw, plain=b'name=Plain\n', zero=b'secrets=0\nroot=1\n', user=b'secrets=1\n') == (0, b'', b'')


def test_an_app_that_says_secrets_1_is_found(fw):
    assert secrets_app(fw, plain=b'name=Plain\n', user=b'secrets=1\n', vault=b'name=Vault\nsecrets=1\r\nroot=1\n') == (1, b'vault', b'Vault')


def test_no_scan_yet_reads_no_card(fw):
    assert secrets_app(fw, scan_first=False, vault=b'secrets=1\nroot=1\n') == (0, b'', b'')
    assert not fw.calls('fw_opendir')


def test_an_app_without_the_key_is_left_alone(fw):
    """An app on the card that didn't opt in: the upload is main's, no socket, the file as it was."""
    from test_addon import Ap
    ap = fw.var('addon__ap', Ap)
    ap.n, ap.a[0].id, ap.a[0].present = 1, b'other', 1
    result, card, net, vault = run(fw, FILE, listed=False)
    assert result == (1, 1, 1) and not vault.requests and card.files[INI] == FILE and not fw.calls('fw_socket')


def test_a_long_secrets_value_is_read_whole(fw):
    """toolsReadConfig takes no size: the marker's buffer is as big as any value it writes."""
    values = {**LB_ONLY, ('LASTFM', 'SECRETS'): 'x' * 255}
    config(fw, values)
    assert fw.fn('scrobble_ready', C.c_int, C.c_void_p)(None) == 1


# With one.

def test_an_upload_moves_the_working_logins_into_the_app(fw):
    """The sign-in's session key in the password's place, read back as put; the file is left as it was."""
    result, card, net, vault = run(fw, FILE)
    assert result == (1, 1, 1) and vault.copy == COPY
    assert [op for op, _ in vault.requests] == ['get', 'put', 'get']
    assert card.files[INI] == FILE
    assert strip(fw) == 1 and card.files[INI] == STRIPPED


def test_the_same_logins_aren_t_put_again(fw):
    result, card, net, vault = run(fw, FILE.replace(b'PASSWORD=p&w', b'SESSION_KEY=SK123'), copy=COPY)
    assert result == (1, 1, 1) and [op for op, _ in vault.requests] == ['get']


def test_a_marked_file_uploads_from_the_app_s_copy(fw):
    result, card, net, vault = run(fw, STRIPPED, copy=COPY)
    assert result == (1, 1, 1) and net.forms()[-1]['sk'] == 'SK123' and net.listens()
    assert fw.var('scrobble__up', Up).ask == 0 and card.files[INI] == STRIPPED  # nothing of the file's to take off


def test_nothing_to_upload_moves_nothing(fw):
    result, card, net, vault = run(fw, FILE, log=HEADER)
    assert result == (1, 1, 0) and not vault.requests


class Unsure(App):
    """A secrets app whose answers, by op and by what it was last given to keep, are answer's."""
    def __init__(self, fw, answer):
        super().__init__(fw)
        self.answer = answer

    def recv(self, fd, buf, n, *_):
        if self.out is None:
            _, op, body = self.req.split(b'\n', 2)
            self.requests.append((op.decode(), body))
            self.copy = body if op == b'put' else self.copy
            self.out = b'Q2VAULT/1\n' + self.answer(op, self.copy)
        return super().recv(fd, buf, n)


@pytest.mark.parametrize('kept', [lambda copy: copy + b'x', lambda copy: copy[:-2] + b'x\n', lambda copy: copy[:-2]],
                         ids=['longer', 'different', 'cut'])
def test_logins_the_app_does_not_give_back_as_put_stay_on_the_card(fw, kept):
    """docs/internals.md: put in the app and read back. Offered for removal on its word alone, they could be gone from
    both places."""
    card = Card(fw, {INI: FILE, LOG: HEADER + line()})
    ini(fw, card)
    Net(fw)
    vault = Unsure(fw, lambda op, copy: b'ok\n' if op == b'put' else b'none\n' if copy is None else b'ok\n' + kept(copy))
    assert Upload(fw).run() == (1, 1, 1) and [op for op, _ in vault.requests] == ['get', 'put', 'get']
    assert fw.var('scrobble__up', Up).ask == 0 and strip(fw) == 0 and card.files[INI] == FILE


@pytest.mark.parametrize('put, back, ops', [(b'locked\n', lambda copy: b'ok\n' + copy, ['get', 'put']),
                                            (b'ok\n', lambda copy: b'locked\n', ['get', 'put', 'get']),
                                            (b'ok\n', lambda copy: b'none\n', ['get', 'put', 'get'])],
                         ids=['refused', 'locked at the read-back', 'none at the read-back'])
def test_a_put_the_app_does_not_confirm_leaves_the_logins_on_the_card(fw, put, back, ops):
    """A refused put isn't read back; an accepted one counts only once the read-back answers ok."""
    card = Card(fw, {INI: FILE, LOG: HEADER + line()})
    ini(fw, card)
    Net(fw)
    vault = Unsure(fw, lambda op, copy: put if op == b'put' else b'none\n' if copy is None else back(copy))
    assert Upload(fw).run() == (1, 1, 1) and [op for op, _ in vault.requests] == ops
    assert fw.var('scrobble__up', Up).ask == 0 and strip(fw) == 0 and card.files[INI] == FILE


def test_an_app_that_can_t_open_its_copy_yet_is_asked_again_and_sends_nothing(fw):
    """Any status but ok and none is no answer: the copy may well be there, so the user isn't told to type it again."""
    fw.mock('fw_usleep', lambda *_: 0)
    card = Card(fw, {INI: STRIPPED, LOG: HEADER + line()})
    ini(fw, card)
    net, vault = Net(fw), Unsure(fw, lambda op, copy: b'locked\n')
    assert Upload(fw).run() == (1, -1, 0) and not net.requests and card.files[LOG] == HEADER + line()
    assert len(vault.requests) == 60 and fw.fn('scrobble_missing', C.c_int)() == 2


class Raw(App):
    """A secrets app that answers every request with reply's bytes as they are, no head added."""
    def __init__(self, fw, reply):
        super().__init__(fw)
        self.reply = reply

    def recv(self, fd, buf, n, *_):
        if self.out is None:
            _, op, body = self.req.split(b'\n', 2)
            self.requests.append((op.decode(), body))
            self.out = self.reply
        return super().recv(fd, buf, n)


@pytest.mark.parametrize('reply', [b'ok\n' + COPY, b'Q2VAULT/2\nok\n' + COPY, b'Q2VAULT/1\nok', b'Q2VAULT/1\nnone'],
                         ids=['no head', 'another version', 'ok with no newline', 'none with no newline'])
def test_a_malformed_answer_is_no_answer(fw, reply):
    fw.mock('fw_usleep', lambda *_: 0)
    card = Card(fw, {INI: STRIPPED, LOG: HEADER + line()})
    ini(fw, card)
    net, vault = Net(fw), Raw(fw, reply)
    assert Upload(fw).run() == (1, -1, 0) and not net.requests and card.files[LOG] == HEADER + line()
    assert len(vault.requests) == 60 and fw.fn('scrobble_missing', C.c_int)() == 2


def padded(size):
    """COPY and a line that names no key, size bytes in all."""
    return COPY + b'#' * (size - len(COPY) - 1) + b'\n'


def test_a_copy_of_2047_bytes_is_taken(fw):
    """SECRETS_MAX (2048) bytes hold a copy and its NUL."""
    result, card, net, vault = run(fw, STRIPPED, copy=padded(2047))
    assert result == (1, 1, 1) and net.forms()[-1]['sk'] == 'SK123' and net.listens()
    assert [op for op, _ in vault.requests] == ['get', 'get', 'put', 'get'] and vault.copy == COPY  # written anew


def test_a_copy_of_2048_bytes_is_no_answer(fw):
    fw.mock('fw_usleep', lambda *_: 0)
    result, card, net, vault = run(fw, STRIPPED, copy=padded(2048))
    assert result == (1, -1, 0) and not net.requests and card.files[LOG] == HEADER + line()
    assert len(vault.requests) == 60 and fw.fn('scrobble_missing', C.c_int)() == 2


def test_remove_takes_the_logins_off_the_card_and_says_so(fw, ui):  # noqa: F811
    """Upload Scrobbles, its report, the prompt and Remove."""
    card = Card(fw, {INI: FILE, LOG: HEADER + line()})
    ini(fw, card)
    Net(fw), App(fw)
    said, threads = [], []

    def dialog(name, info, *_):
        said.append(C.string_at(info + 8).decode())
        return 10 if said[-1] == PROMPT else 0
    fw.mock('navigator_to_with_context', dialog)
    fw.mock('get_wifisignal', lambda *_: 1)
    fw.mock('fw_pthread_create', lambda t, attr, fn, arg, *_: threads.append(fn) or 0)
    call(fw, 'upload_scrobbles')
    C.CFUNCTYPE(C.c_void_p, C.c_void_p)(threads.pop())(None)
    ui.fire('upload_wait')
    assert said == ['Uploading scrobbles', 'Scrobbles sent: 1', PROMPT, 'Logins removed from the card']
    assert card.files[INI] == STRIPPED


@pytest.mark.parametrize('why', ['no app', 'none saved', 'not answering', "Last.fm's gone", 'another user', 'no API pair'])
def test_a_marked_section_left_without_its_logins_sends_nothing(fw, why):
    """Nothing goes, not even to ListenBrainz with its token in the file, so no listen leaves the log for one service."""
    file = {'another user': STRIPPED.replace(b'USER=u', b'USER=v'), 'no API pair': STRIPPED.replace(b'API_KEY=key\n', b''),
            "Last.fm's gone": STRIPPED.replace(b'[LISTENBRAINZ]\nSECRETS=1', b'[LISTENBRAINZ]\nTOKEN=tok')}.get(why, STRIPPED)
    copy = None if why in ('none saved', "Last.fm's gone") else COPY
    result, card, net, vault = run(fw, file, copy=copy, listed=why != 'no app', up=why != 'not answering')
    assert result[:2] == (1, -1) and not net.requests and card.files[LOG] == HEADER + line()
    assert fw.fn('scrobble_missing', C.c_int)() == (2 if why == 'not answering' else 1)  # 2: Upload Scrobbles says so
    if why == 'no app':
        assert not fw.calls('fw_socket') and not fw.calls('fw___lxstat')


LASTFM_ALONE = b'[LASTFM]\nSECRETS=1\nUSER=u\nAPI_KEY=key\nAPI_SECRET=sec\n'


@pytest.mark.parametrize('copy', [b'USER=u\nSESSION_KEY=SK123\n', COPY], ids=['its own', "an old ListenBrainz token's too"])
def test_last_fm_alone_uploads_from_the_app_and_to_last_fm_alone(fw, copy):
    result, card, net, vault = run(fw, LASTFM_ALONE, copy=copy)
    assert result == (1, 1, 1) and net.forms()[-1]['sk'] == 'SK123' and not net.to('listenbrainz')
    assert fw.fn('scrobble_missing', C.c_int)() == 0


def test_a_copy_without_the_listenbrainz_token_sends_nothing_to_last_fm_either(fw):
    result, card, net, vault = run(fw, STRIPPED, copy=b'USER=u\nSESSION_KEY=SK123\n')
    assert result == (1, -1, 0) and not net.requests and card.files[LOG] == HEADER + line()
    assert fw.fn('scrobble_missing', C.c_int)() == 1


def test_a_session_key_link_last_fm_saved_wins_and_moves_in(fw):
    """Link Last.fm, whose row stays (the API pair stays in the file), writes SESSION_KEY there: the file's key wins over
    the copy's, goes into the app, and comes off the card at Remove."""
    file = STRIPPED.replace(b'API_SECRET=sec\n', b'API_SECRET=sec\nSESSION_KEY=NEW\n')
    result, card, net, vault = run(fw, file, copy=COPY)
    assert result == (1, 1, 1) and net.forms()[-1]['sk'] == 'NEW' and b'SESSION_KEY=NEW' in vault.copy
    assert strip(fw) == 1 and card.files[INI] == STRIPPED


@pytest.mark.parametrize('mode, uid', [(S_IFLNK, 0), (S_IFSOCK, 1000)])
def test_only_a_socket_root_owns_is_asked(fw, mode, uid):
    sleeps = []
    fw.mock('fw_usleep', lambda us, *_: sleeps.append(us) or 0)
    result, card, net, vault = run(fw, STRIPPED, copy=COPY, mode=mode, uid=uid)
    assert result[:2] == (1, -1) and not fw.calls('fw_connect')
    assert len(sleeps) == 59  # 60 tries, 15 s for an app starting, no wait after the last
    assert fw.fn('scrobble_missing', C.c_int)() == 2  # no answer


class Refusing(App):
    """A secrets app whose socket is there but refuses its first refusals connections."""
    def __init__(self, fw, refusals, copy=None):
        super().__init__(fw, copy)
        self.refusals = refusals

    def connect(self, fd, to, n, *_):
        answer = super().connect(fd, to, n)
        self.refusals -= 1
        return -1 if self.refusals >= 0 else answer


def test_a_socket_that_refuses_every_connection_is_no_answer(fw):
    fw.mock('fw_usleep', lambda *_: 0)
    card = Card(fw, {INI: STRIPPED, LOG: HEADER + line()})
    ini(fw, card)
    net, vault = Net(fw), Refusing(fw, 60, copy=COPY)
    assert Upload(fw).run() == (1, -1, 0) and not net.requests and card.files[LOG] == HEADER + line()
    assert len(fw.calls('fw_connect')) == 60 and len(fw.calls('fw_usleep')) == 59 and not vault.requests
    assert fw.fn('scrobble_missing', C.c_int)() == 2


def test_an_app_that_refuses_the_first_connections_is_asked_until_it_answers(fw):
    fw.mock('fw_usleep', lambda *_: 0)
    card = Card(fw, {INI: STRIPPED, LOG: HEADER + line()})
    ini(fw, card)
    net, vault = Net(fw), Refusing(fw, 3, copy=COPY)
    assert Upload(fw).run() == (1, 1, 1) and net.forms()[-1]['sk'] == 'SK123' and net.listens()
    assert [op for op, _ in vault.requests] == ['get', 'get']  # before the upload, and after it: the same, no put
    assert len(fw.calls('fw_connect')) == 5 and len(fw.calls('fw_usleep')) == 3


class Cut(App):
    """A secrets app whose answer ends in a read error where the connection's end should be."""
    def recv(self, fd, buf, n, *_):
        return super().recv(fd, buf, n) or -1


def test_an_answer_cut_by_a_read_error_is_no_answer(fw):
    """The copy came whole, but not the end of the connection: nothing of it is used."""
    fw.mock('fw_usleep', lambda *_: 0)
    card = Card(fw, {INI: STRIPPED, LOG: HEADER + line()})
    ini(fw, card)
    net, vault = Net(fw), Cut(fw, COPY)
    assert Upload(fw).run() == (1, -1, 0) and not net.requests and card.files[LOG] == HEADER + line()
    assert len(vault.requests) == 60 and fw.fn('scrobble_missing', C.c_int)() == 2


# Remove.

@pytest.mark.parametrize('file', [
    b'[listenbrainz]\r\n  token = tok\r\n[ LastFM ]\r\nuser=u\r\nPassword=p&w\r\napi_key=key\r\nApi_Secret = sec\r\n',
    b'  [LISTENBRAINZ]\nTOKEN=tok\n\t[LASTFM]  \nUSER=u\nPASSWORD=p&w\nAPI_KEY=key\nAPI_SECRET=sec'])
def test_remove_takes_every_line_stock_reads_off_the_card(fw, file):
    result, card, net, vault = run(fw, file)
    assert result == (1, 1, 1) and strip(fw) == 1
    assert card.opened[-1][0] == INI
    assert [name for name, _ in fw.calls() if name in ('fw_rename', 'fw_fsync')][-2:] == ['fw_rename', 'fw_fsync']
    left = card.files[INI]
    assert b'tok' not in left and b'p&w' not in left and b'SK123' not in left
    assert b'key' in left and b'sec' in left  # the API pair stays
    assert left.count(b'SECRETS=1') == 2 and b'u' in left


@pytest.mark.parametrize('fail', ['write:/mnt/mmc/.q2/data/scrobble.ini.tmp', 'sync', 'rename'])
def test_a_remove_that_fails_leaves_the_file(fw, fail):
    result, card, net, vault = run(fw, FILE)
    card.fail.add(fail)
    assert strip(fw) == 0 and card.files[INI] == FILE and INI + '.tmp' not in card.files


def test_remove_does_not_confirm_the_rewrite_after_a_failed_final_sync(fw):
    _, card, _, _ = run(fw, FILE)
    fw.mock('fw_fsync', lambda fd, *_: -1 if card.open[fd][0] == INI else 0)
    assert strip(fw) == 0 and INI in card.files and INI + '.tmp' not in card.files
    assert card.files[INI] != FILE  # already renamed, so no claim that the old file survived


def test_remove_fails_when_stock_still_reads_a_login_there(fw):
    """The read-back: a login the rewrite left (here, stock's reader shown one the rewrite can't see) fails it."""
    result, card, net, vault = run(fw, FILE)
    real = card.files

    class Leaky(dict):
        def get(self, path, default=None):
            data = dict.get(self, path, default)
            return data + b'[LISTENBRAINZ]\nTOKEN=tok\n' if path == INI + '.tmp' and data is not None else data
    card.files = Leaky(real)
    ini(fw, card)
    assert strip(fw) == 0 and card.files[INI] == FILE and INI + '.tmp' not in card.files


def test_remove_fails_when_a_section_isn_t_marked(fw):
    result, card, net, vault = run(fw, FILE)
    real = card.files

    class Unmarked(dict):
        def get(self, path, default=None):
            data = dict.get(self, path, default)
            return data.replace(b'SECRETS=1', b'') if path == INI + '.tmp' and data is not None else data
    card.files = Unmarked(real)
    ini(fw, card)
    assert strip(fw) == 0 and card.files[INI] == FILE and INI + '.tmp' not in card.files


def test_remove_with_nothing_to_offer_changes_nothing(fw):
    """An automatic upload that started under the prompt cleared ask."""
    result, card, net, vault = run(fw, FILE)
    fw.var('scrobble__up', Up).ask = 0
    assert strip(fw) == 0 and card.files[INI] == FILE and not [p for p, m in card.opened if 'w' in m and 'scrobble.ini' in p]


def test_the_app_is_woken_on_the_ui_thread(fw):
    """scrobble_start wakes it, before the upload's thread exists; the thread only waits for its socket."""
    card = Card(fw, {INI: STRIPPED, LOG: HEADER + line(), '/mnt/mmc/.vault/q2-vault': b'ELF'})
    ini(fw, card)
    App(fw, COPY)
    ap = fw.var('addon__ap', Ap)
    ap.a[0].bin, ap.a[0].run, ap.a[0].pid = b'/mnt/mmc/.vault/q2-vault', b'Q2_APP_DIR=/mnt/mmc/.vault /bin/sh /mnt/mmc/.vault/run', b'/tmp/q2-vault'
    fw.mock('fw_system', lambda *_: 0)
    assert fw.fn('scrobble_start', C.c_int)() == 1
    names = [n for n, _ in fw.calls() if n in ('fw_system', 'fw_pthread_create')]
    assert names == ['fw_system', 'fw_pthread_create']


def test_only_sections_the_app_keeps_come_off(fw):
    """A Last.fm the upload couldn't use (no secret) stays in the file whole; ListenBrainz's token moves."""
    file = b'[LISTENBRAINZ]\nTOKEN=tok\n[LASTFM]\nUSER=u\nPASSWORD=p&w\nAPI_KEY=key\n'
    result, card, net, vault = run(fw, file)
    assert result == (1, 1, 1) and vault.copy == b'TOKEN=tok\n'
    assert strip(fw) == 1 and card.files[INI] == b'[LISTENBRAINZ]\nSECRETS=1\n[LASTFM]\nUSER=u\nPASSWORD=p&w\nAPI_KEY=key\n'
