"""patch/netupdate.c: GitHub's redirects and release JSON, sources.list, unzip's listing, and installing,
removing and checking apps, with the card and the network stubbed; then System Update's online row and the App
Store's jobs end to end, a press to the toast, on a card whose busybox runs on its files."""
import ctypes as C
import fnmatch
import io
import pathlib
import random
import re
import shlex
import zipfile

import pytest

import host
from conftest import Config, Dirent, O, block, card_fread

# stock.h's Q2POD_TAG: tools/build.py's VERSION (host.py builds as a release, not --dev)
TAG = host.tools_build.VERSION.encode()
# the next single-digit tag (1.6.9 -> 1.7.0), as netupdate's strcmp orders them
_n = int(TAG.replace(b'.', b'')) + 1
NEWER = b'%d.%d.%d' % (_n // 100, _n // 10 % 10, _n % 10)
OLDER = b'0.9.9'

SH_LIST_MAX, SH_CUSTOM_MAX = 128, 16
SH_MAX = SH_LIST_MAX + SH_CUSTOM_MAX
SH_CAP = 1 << 30
SH_OK, SH_NET, SH_SPACE, SH_CARD, SH_MISSING, SH_BAD, SH_CANCELLED, SH_BUSY = range(8)
NU_IDLE, NU_RUNNING, NU_DONE, NU_LATEST, NU_NET, NU_MISSING, NU_CARD, NU_CANCELLED, NU_BUSY, NU_SPACE, NU_BAD = range(11)
JOB_CHECK, JOB_INSTALL, JOB_REMOVE, JOB_LANG = 1, 2, 3, 4
ST_INSTALL, ST_UPDATE, ST_INSTALLED = range(3)
STATES = ['Install', 'Update', 'Installed']
ROW_CHECK, ROW_ALL = SH_MAX, SH_MAX + 1
STAGING = '/mnt/mmc/.q2/store/staging'
JSON_PATH = b'/tmp/q2-shelf.json'
SHELF = pathlib.Path(__file__).resolve().parents[1]/'shelf'
RELEASE = pathlib.Path(__file__).resolve().parents[1]/'fixtures/q2-pod-release.json'  # GitHub's JSON for 1.8.1, its notes cut


class App(C.Structure):
    _fields_ = [('name', C.c_char * 32), ('id', C.c_char * 16), ('repo', C.c_char * 80), ('dir', C.c_char * 17),
                ('bin', C.c_char * 40), ('latest', C.c_char * 32), ('dropped', C.c_char), ('game', C.c_char), ('lang', C.c_char),
                ('keep', C.c_char_p)]


ShelfApps = App * (SH_MAX + 1)  # the listed apps and Setup's private language pack slot


class Sh(C.Structure):
    _fields_ = [('thread', C.c_ulong), *((n, C.c_int) for n in ('running', 'cancel', 'percent', 'stage', 'result', 'job', 'app', 'armed', 'rows', 'n')),
                ('map', C.c_int * (SH_MAX + 2)), ('manual', C.c_int), ('need', C.c_uint), ('checked', C.c_ulonglong),
                ('page', C.c_void_p), ('view', C.c_void_p), ('row', C.c_void_p * (SH_MAX + 2)), ('kept', C.c_char * 16),
                ('kept_at', C.c_int), ('tab', C.c_int), ('strip', C.c_void_p),
                ('clicks', C.c_int), ('queue', C.c_int * 4), ('queued', C.c_int), ('chained', C.c_int), ('needer', C.c_char * 32),
                ('wait', C.c_int * SH_MAX), ('waiting', C.c_int), ('updates', C.c_int), ('note', C.c_char_p),
                ('batch', C.c_ubyte * SH_MAX), ('icons', C.c_ubyte * SH_MAX), ('next', App * SH_MAX)]


class Nu(C.Structure):
    _fields_ = [('thread', C.c_ulong), ('state', C.c_int), ('cancel', C.c_int), ('percent', C.c_int), ('stage', C.c_int),
                ('base', C.c_int), ('need', C.c_uint), ('label', C.c_void_p)]


def hostile(seed, samples, count=2000, alphabet=b'"\\:/ \n{}[],\x00.'):
    """Random bytes, truncations of the samples, and mutations of them."""
    r = random.Random(seed)
    for _ in range(count):
        yield r.randbytes(r.randrange(200))
    for s in samples:
        for k in sorted(r.sample(range(len(s)), min(len(s), 400))):
            yield s[:k]
    for _ in range(count):
        b = bytearray(r.choice(samples))
        for _ in range(r.randrange(1, 6)):
            b[r.randrange(len(b))] = r.choice(alphabet)
        yield bytes(b)


@pytest.mark.parametrize('location,tag', [
    (b'https://github.com/o/r/releases/tag/1.3.4', b'1.3.4'),
    (b'/releases/tag/x', b'x'),
    (b'https://github.com/o/r/releases/tag/v1/rc', b'rc'),      # what follows the last '/'
    (b'https://github.com/o/r/releases/tag/', None),
    (b'https://github.com/o/r/releases', None), (b'', None), (b'tag', None), (b'/', None),
    (b'https://github.com/o/r/releases/latest', None),
])
def test_the_tag_in_a_redirect(fw, location, tag):
    assert fw.fn('netupdate_tag', C.c_char_p, C.c_char_p)(location) == tag


def test_no_redirect_no_tag(fw):
    assert fw.fn('netupdate_tag', C.c_char_p, C.c_char_p)(None) is None


@pytest.mark.parametrize('name,yes', [(b'rockbox', 1), (b'themes', 1), (b'spotify', 0), (b'q2-rockbox', 0), (b'rock', 0), (b'', 0), (b'deezer', 0)])
def test_q2_pods_own_apps(fw, name, yes):
    assert fw.fn('netupdate__special_id', C.c_int, C.c_char_p)(name) == yes


def test_the_bytes_each_kind_allows(fw):
    only = fw.fn('netupdate__only', C.c_int, C.c_char_p, C.c_uint, C.c_int)
    id_ = set(b'abcdefghijklmnopqrstuvwxyz0123456789-')
    owner = id_ | set(b'ABCDEFGHIJKLMNOPQRSTUVWXYZ')
    repo = owner | set(b'._')
    for c in range(1, 256):
        assert only(bytes([c]), 1, 0) == (c in id_), c
        assert only(bytes([c]), 1, 1) == (c in owner), c
        assert only(bytes([c]), 1, 2) == (c in repo), c


def test_only_looks_at_n_bytes_and_none_is_not_enough(fw):
    only = fw.fn('netupdate__only', C.c_int, C.c_char_p, C.c_uint, C.c_int)
    assert only(b'abc!', 3, 0) == 1 and only(b'abc!', 4, 0) == 0 and only(b'abc', 0, 0) == 0


def sources(fw, text, count=SH_MAX):
    """shelf_sources over an exact table of count apps."""
    out = block(fw, size=count * C.sizeof(App))
    n = fw.fn('shelf_sources', C.c_int, C.c_void_p, C.c_void_p, C.c_int)(block(fw, text), out, count)
    table = C.cast(out, C.POINTER(App))
    return [(a.repo, a.name, a.id, a.dir, a.bin, a.keep) for a in table[:n]]


def test_games_follow_their_section_and_any_other_section_is_apps_again(fw):
    out = block(fw, size=4 * C.sizeof(App))
    text = b'me/q2-a\n[Games]\n  me/q2-b B\n-me/q2-c\n[Apps]\nme/q2-d\n[Gamesx]\n'
    n = fw.fn('shelf_sources', C.c_int, C.c_void_p, C.c_void_p, C.c_int)(block(fw, text), out, 4)
    table = C.cast(out, C.POINTER(App))
    assert [(a.id, ord(a.game), ord(a.dropped)) for a in table[:n]] == [(b'a', 0, 0), (b'b', 1, 0), (b'c', 1, 1), (b'd', 0, 0)]


def test_languages_mark_their_section_and_any_other_section_takes_the_mark_away(fw):
    out = block(fw, size=5 * C.sizeof(App))
    text = b'me/q2-a\n[Languages]\nme/q2-b\n[Games]\nme/q2-c\n[Apps]\n[Languages]\nme/q2-d\n[Apps]\nme/q2-e\n'
    n = fw.fn('shelf_sources', C.c_int, C.c_void_p, C.c_void_p, C.c_int)(block(fw, text), out, 5)
    table = C.cast(out, C.POINTER(App))
    assert [(a.id, ord(a.lang), ord(a.game)) for a in table[:n]] == [(b'a', 0, 0), (b'b', 1, 0), (b'c', 0, 1), (b'd', 1, 0),
                                                                     (b'e', 0, 0)]


def test_a_card_app_from_its_line(fw):
    assert sources(fw, b'me/q2-foo Foo Bar\n') == [(b'me/q2-foo', b'Foo Bar', b'foo', b'.foo', b'.foo/q2-foo', b'')]


def test_the_id_is_the_repo_without_its_q2(fw):
    assert sources(fw, b'me/plain\n') == [(b'me/plain', b'plain', b'plain', b'.plain', b'.plain/q2-plain', b'')]


def test_q2_pods_own_repos_by_any_owner(fw):
    table = sources(fw, b'fork/q2-rockbox\nfork/q2-rockbox-themes T\nfork/q2-librespot\n')
    assert [(a[2], a[3], a[4]) for a in table] == [(b'rockbox', b'.rockbox', b'.rockbox/rockbox'), (b'themes', b'.rockbox', b''),
                                                   (b'librespot', b'.librespot', b'.librespot/q2-librespot')]
    assert [a[5] for a in table] == [b'.rockbox/config.cfg', b'.rockbox/config.cfg', b'']  # q2-librespot: a card app


@pytest.mark.parametrize('line', [
    b'', b'   ', b'# comment', b'  # comment', b'#me/q2-foo',
    b'me', b'/q2-x', b'me/', b'/', b'me/q2-x/y', b'm e/q2-x', b'a.b/q2-x', b'me!/q2-x',
    b'me/q2-Foo', b'me/q2-a;b', b"me/q2-a'b", b'me/q2-a$b', b'me/..', b'me/q2-..', b'me/.', b'me/q2-a b\x01c',
    b'me/q2-x bad\x7fname',
    b'a' * 40 + b'/q2-x',                    # GitHub's longest owner is 39
    b'me/q2-' + b'a' * 16,                   # an id is 15 at most
    b'me/' + b'a' * 400,                     # a repo, 79 with its owner
    b'me/q2-x ' + b'n' * 32,                 # a name, 31
    b'me/rockbox', b'me/themes',                           # another repo's "rockbox" isn't Q2 Pod's
    b'me/coverflow', b'me/q2-downpic', b'me/q2', b'me/sldp', b'me/q2-tidal',
    b'me/q2-art-file', b'me/bt', b'me/q2-log', b'me/q2-player', b'me/playing', b'me/q2-scan-file',  # /tmp/q2-<each> is the firmware's
])
def test_a_bad_line_is_passed_over_and_the_next_read(fw, line):
    assert [a[2] for a in sources(fw, line + b'\nme/good\n')] == [b'good']


def test_books_is_an_ordinary_card_app_id(fw):
    # .books is a card app's folder, not one of the firmware's own
    assert sources(fw, b'owner/q2-books Books\n') == [(b'owner/q2-books', b'Books', b'books', b'.books', b'.books/q2-books', b'')]


def test_the_longest_allowed_of_each(fw):
    owner, id_, name = b'a' * 39, b'b' * 15, b'n' * 31
    (repo, shown, got, folder, binary, _), = sources(fw, owner + b'/q2-' + id_ + b' ' + name)
    assert repo == owner + b'/q2-' + id_ and shown == name and got == id_
    assert folder == b'.' + id_ and binary == b'.' + id_ + b'/q2-' + id_


def test_lines_end_and_space_as_they_may(fw):
    table = sources(fw, b'\r\n  \t me/a \t  Name Two \r\nme/b\r\nme/c')
    assert [(a[0], a[1]) for a in table] == [(b'me/a', b'Name Two'), (b'me/b', b'b'), (b'me/c', b'c')]


def test_a_utf8_name_is_kept(fw):
    assert sources(fw, 'me/x Café\n'.encode())[0][1] == 'Café'.encode()


def test_a_repeated_id_keeps_the_first(fw):
    assert [a[0] for a in sources(fw, b'a/q2-x\nb/x\nc/y\n')] == [b'a/q2-x', b'c/y']


def test_two_q2_pod_repos_of_one_id_keep_the_first(fw):
    assert [a[0] for a in sources(fw, b'a/q2-librespot\nb/q2-librespot\n')] == [b'a/q2-librespot']


def test_the_table_is_never_overrun(fw):
    text = b''.join(b'me/app%d\n' % i for i in range(SH_MAX + 8))
    assert len(sources(fw, text)) == SH_MAX and len(sources(fw, text, 3)) == 3


def test_no_list_is_no_apps(fw):
    assert fw.fn('shelf_sources', C.c_int, C.c_void_p, C.c_void_p, C.c_int)(None, None, SH_MAX) == 0
    assert sources(fw, b'') == []


def test_the_repo_ships_a_list_that_parses(fw):
    lines = [x for x in (SHELF.parent.parent/'sources.list').read_bytes().splitlines() if x.strip() and not x.startswith(b'#')]
    sections = sum(x.startswith(b'[') for x in lines)
    assert b'[Games]' in lines and len(sources(fw, b'\n'.join(lines), SH_LIST_MAX)) == len(lines) - sections  # every line an app but the sections'


def test_hostile_sources(fw):
    samples = [(SHELF.parent.parent/'sources.list').read_bytes(), b'me/q2-foo Foo Bar\n# c\nx/q2-librespot\n\n']
    for text in hostile(31, samples, alphabet=b'/ \t\n\r#.-\x01Q'):
        for a in sources(fw, text.split(b'\0')[0]):
            assert 1 <= len(a[2]) <= 15 and set(a[2]) <= set(b'abcdefghijklmnopqrstuvwxyz0123456789-')
            assert a[3][:1] == b'.' and set(a[0]) <= set(b'abcdefghijklmnopqrstuvwxyz0123456789-ABCDEFGHIJKLMNOPQRSTUVWXYZ._/')


def json_at(fw, s, key):
    buf = block(fw, s)
    at = fw.fn('netupdate__json_at', C.c_void_p, C.c_void_p, C.c_char_p)(buf, key)
    return C.string_at(at) if at else None


@pytest.mark.parametrize('s,value', [
    (b'{"k":1}', b'1}'), (b'{"k" : "v"}', b'"v"}'), (b'{"k"   :::  2', b'2'), (b'"k"', b''), (b'{}', None), (b'', None),
])
def test_the_value_after_a_key(fw, s, value):
    assert json_at(fw, s, b'"k"') == value


def test_no_json_no_value(fw):
    assert fw.fn('netupdate__json_at', C.c_char_p, C.c_char_p, C.c_char_p)(None, b'"k"') is None


def json_string(fw, s, n=16):
    out = block(fw, size=n)
    ok = fw.fn('netupdate__json_string', C.c_int, C.c_void_p, C.c_void_p, C.c_uint)(block(fw, s), out, n)
    return C.string_at(out) if ok else None


@pytest.mark.parametrize('s,value', [
    (b'"abc"', b'abc'), (b'"abc",x', b'abc'), (b'""', None), (b'"', None), (b'abc', None), (b'', None), (b'"abc', None),
    (b'"a\\"b"', None),      # GitHub's have no escapes; any is refused
])
def test_a_json_string(fw, s, value):
    assert json_string(fw, s) == value


def test_a_json_string_fits_to_the_byte(fw):
    assert json_string(fw, b'"abcd"', 5) == b'abcd' and json_string(fw, b'"abcd"', 4) is None
    assert fw.fn('netupdate__json_string', C.c_int, C.c_void_p, C.c_void_p, C.c_uint)(None, None, 0) == 0


def release(fw, json, tn=32, un=256, full=False):
    """shelf_release's tag, URL and size; full: and the zip's SHA-256, '' when the release gives it none."""
    tag, url, size, sha256 = block(fw, size=tn), block(fw, size=un), C.c_uint(0), block(fw, b'?' * 64)
    fn = fw.fn('shelf_release', C.c_int, C.c_void_p, C.c_void_p, C.c_uint, C.c_void_p, C.c_uint, C.POINTER(C.c_uint), C.c_void_p)
    ok = fn(block(fw, json), tag, tn, url, un, C.byref(size), sha256)
    out = (C.string_at(tag), C.string_at(url), size.value)
    return (out + (C.string_at(sha256).decode(),) if full else out) if ok else None


def github(tag='1.0', *assets):
    """GitHub's release JSON, trimmed: each asset (name, size[, digest]), the digest as its JSON value."""
    rows = ','.join('{"url":"u","id":1,"name":"%s","label":"","uploader":{"login":"x","id":2},"content_type":"z","size":%s,%s'
                    '"browser_download_url":"https://h/%s"}' % (n, s, ''.join('"digest":%s,' % d for d in digest), n)
                    for n, s, *digest in assets)
    return ('{"url":"x","assets_url":"y","tag_name":"%s","name":"Release","assets":[%s],"body":"notes"}' % (tag, rows)).encode()


@pytest.mark.parametrize('asset,ver', [
    (b'langs-zh-1.zip', '1'), (b'langs-zh-2.zip', '2'), (b'langs-zh-2026.12.zip', '2026.12'),
    (b'langs-zh-1a.zip', '1a'), (b'langs-zh-1.zip.bak', None), (b'langs-zh-.zip', None),
    (b'langs-zh-1.rar', None), (b'langs-zh_1.zip', None), (b'other-1.zip', None), (b'', None),
])
def test_a_language_pack_s_version_comes_from_its_asset_name(fw, asset, ver):
    """中文版：语言包的版本在资产名 langs-zh-<版本>.zip 里（netupdate.c langpack_ver）；不合格式的不当版本。"""
    out = block(fw, size=32)
    fn = fw.fn('langpack_ver', C.c_int, C.c_char_p, C.c_void_p, C.c_uint)
    assert bool(fn(asset, out, 32)) == (ver is not None)
    if ver is not None:
        assert C.string_at(out) == ver.encode()
    assert fn(b'langs-zh-too-long-for-the-buffer.zip', out, 8) == 0


def test_the_first_zip_of_a_release(fw):
    assert release(fw, github('1.0', ('notes.txt', 9), ('a.zip', 5), ('b.zip', 6))) == (b'1.0', b'https://h/a.zip', 5)


def test_the_releases_own_name_is_no_asset(fw):
    assert release(fw, b'{"tag_name":"1","name":"x.zip","assets":[]}') is None


@pytest.mark.parametrize('name', ['.zip', 'a.ZIP', 'a.zip.sig', 'zip', 'azip'])
def test_what_is_no_zip(fw, name):
    assert release(fw, github('1.0', (name, 5))) is None


@pytest.mark.parametrize('json', [
    b'', b'{}', b'{"assets":[]}', b'{"tag_name":"","assets":[]}', github('1.0'), github('a\\"b', ('a.zip', 5)),
    github('1.0', ('a.zip', 0)), github('1.0', ('a.zip', 'x')),
    b'{"tag_name":"1","assets":[{"name":"a.zip","browser_download_url":"https://h"}]}',
    b'{"tag_name":"1","assets":[{"name":"a.zip","size":5}]}',
])
def test_a_release_with_something_missing(fw, json):
    assert release(fw, json) is None


def test_an_asset_name_too_long_is_passed_over(fw):
    assert release(fw, github('1.0', ('a' * 124 + '.zip', 5), ('b.zip', 6)))[1] == b'https://h/b.zip'
    assert release(fw, github('1.0', ('a' * 123 + '.zip', 5), ('b.zip', 6)))[1].endswith(b'a.zip')


def test_tag_and_url_fit_to_the_byte(fw):
    json = github('t' * 31, ('a.zip', 5))
    assert release(fw, json)[0] == b't' * 31
    assert release(fw, json, tn=31) is None
    url = b'https://h/a.zip'
    assert release(fw, github('1', ('a.zip', 5)), un=len(url) + 1)[1] == url
    assert release(fw, github('1', ('a.zip', 5)), un=len(url)) is None


def test_hostile_releases(fw):
    samples = [github('1.0', ('notes', 9), ('a.zip', 5)), *[p.read_bytes()[:3000] for p in sorted(SHELF.glob('*.json'))]]
    for json in hostile(32, samples):
        release(fw, json.split(b'\0')[0])


def test_each_real_release_truncated(fw):
    for path in sorted(SHELF.glob('*.json')):
        data = path.read_bytes()
        for k in range(0, len(data), max(1, len(data) // 200)):
            release(fw, data[:k])


sha = host.tools_build.sha


def digest(data):
    return '"sha256:%s"' % sha(data)


def asset(fw, json, name=b'update.tar'):
    size, out = C.c_uint(0), block(fw, size=65)
    fn = fw.fn('netupdate_asset', C.c_int, C.c_void_p, C.c_char_p, C.POINTER(C.c_uint), C.c_void_p)
    return (size.value, C.string_at(out).decode()) if fn(block(fw, json), name, C.byref(size), out) else None


def test_the_tar_s_size_and_digest_by_its_name(fw):
    json = github('1.0', ('Q2-Pod-User-Guide.pdf', 9, digest(b'guide')), ('update.tar', 5, digest(b'tar')), ('z', 7, digest(b'z')))
    assert asset(fw, json) == (5, sha(b'tar'))
    assert asset(fw, json, b'z') == (7, sha(b'z')) and asset(fw, json, b'update') is None


def test_github_s_own_json_for_a_release(fw):
    assert asset(fw, RELEASE.read_bytes()) == (53964800, 'a58ac483393a733aa3070d5959d888f3eec918dc2daa8571c57585a066d82ac3')


def test_a_zip_s_digest_comes_with_it_never_the_next_asset_s(fw):
    json = github('1.0', ('notes.txt', 9, digest(b'notes')), ('a.zip', 5, digest(b'zip')), ('b.zip', 6, digest(b'other')))
    assert release(fw, json, full=True) == (b'1.0', b'https://h/a.zip', 5, sha(b'zip'))
    assert release(fw, github('1.0', ('a.zip', 5), ('b.zip', 6, digest(b'other'))), full=True) == (b'1.0', b'https://h/a.zip', 5, '')


@pytest.mark.parametrize('value', ['null', '5', '"md5:x"', '"sha256:%s"' % ('a' * 63), '"sha256:%s"' % ('A' * 64), '"sha512:%s"' % ('a' * 64)])
def test_a_digest_that_is_no_sha256_is_none(fw, value):
    assert release(fw, github('1.0', ('a.zip', 5, value)), full=True) == (b'1.0', b'https://h/a.zip', 5, '')


def test_each_real_release_names_its_zip_s_digest(fw):
    for path in sorted(SHELF.glob('*.json')):
        own = re.search(r'"name":\s*"[^"]*\.zip".*?"digest":\s*"sha256:([0-9a-f]{64})"', path.read_text(), re.S)
        assert own and release(fw, path.read_bytes(), full=True)[3] == own[1]


@pytest.mark.parametrize('value', [
    'null', '""', '"sha256:"', '"sha512:%s"' % ('a' * 64), '"sha256:%s"' % ('a' * 63), '"sha256:%s"' % ('a' * 65),
    '"sha256:%s"' % ('A' * 64), '"sha256:%sg"' % ('a' * 63), '"SHA256:%s"' % ('a' * 64), '"%s"' % ('a' * 71), '7',
])
def test_a_digest_that_is_not_64_hex_of_sha256_is_none(fw, value):
    assert asset(fw, github('1.0', ('update.tar', 5, value))) is None


def test_an_asset_without_its_own_digest_or_size_never_takes_the_next_one_s(fw):
    """The first asset's keys end at its browser_download_url: what follows is another file's."""
    other = ('other.bin', 9, digest(b'other'))
    assert asset(fw, github('1.0', ('update.tar', 5), other)) is None
    assert asset(fw, github('1.0', ('update.tar', 5, 'null'), other)) is None
    assert asset(fw, github('1.0', ('update.tar', 5, digest(b'tar')), other).replace(b'"size":5,', b'')) is None


@pytest.mark.parametrize('json', [
    b'', b'{}', b'{"assets":[]}', github('1.0'), github('1.0', ('update.tar', 0, digest(b''))),
    github('1.0', ('update.tar', 'x', digest(b''))), github('1.0', ('Update.tar', 5, digest(b''))),
    github('1.0', ('update.tar.sig', 5, digest(b''))), b'{"name":"update.tar","size":5,"digest":%s}' % digest(b'').encode(),
    b'{"assets":[{"name":"update.tar","size":5,"digest":%s}]}' % digest(b'').encode(),  # cut before its last key
])
def test_a_release_without_the_tar_whole_is_none(fw, json):
    assert asset(fw, json) is None


def test_a_cut_or_hostile_release_is_none_or_the_same_answer(fw):
    whole = RELEASE.read_bytes()
    right = asset(fw, whole)
    for k in range(0, len(whole), 7):
        assert asset(fw, whole[:k]) in (None, right)
    for json in hostile(33, [whole[:3000], github('1.0', ('update.tar', 5, digest(b'tar')))], count=500):
        asset(fw, json.split(b'\0')[0])


SHA_CHUNK = 1 << 14


def sha256(fw, path=b'/mnt/mmc/x'):
    out, size = block(fw, size=65), C.c_uint(7)
    ok = fw.fn('netupdate_sha256', C.c_int, C.c_char_p, C.c_void_p, C.POINTER(C.c_uint))(path, out, C.byref(size))
    return ok, C.string_at(out).decode(), size.value


@pytest.mark.parametrize('n', [0, 1, 3, 55, 56, 57, 63, 64, 65, 119, 120, 128, SHA_CHUNK - 64, SHA_CHUNK - 9, SHA_CHUNK - 8, SHA_CHUNK - 1,
                               SHA_CHUNK, SHA_CHUNK + 1, 2 * SHA_CHUNK, 3 * SHA_CHUNK + 55, 100003])
def test_a_file_s_sha256_at_every_edge_of_its_padding(fw, n):
    data = random.Random(n).randbytes(n)
    Card(fw, {b'/mnt/mmc/x': data})
    assert sha256(fw) == (1, sha(data), n)


def test_the_known_answers(fw):
    Card(fw, {b'/mnt/mmc/x': b'abc', b'/mnt/mmc/y': b'abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq'})
    assert sha256(fw)[1] == 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'  # FIPS 180-4's examples
    assert sha256(fw, b'/mnt/mmc/y')[1] == '248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1'


def test_a_file_that_is_missing_or_fails_to_read_has_no_sha256(fw):
    Card(fw, {b'/mnt/mmc/x': b'abc'})
    assert sha256(fw, b'/mnt/mmc/none')[0] == 0
    fw.mock('fw_ferror', lambda *_: 1)
    assert sha256(fw)[0] == 0


@pytest.mark.parametrize('read_error', [False, True])
def test_a_failed_close_refuses_the_readback_even_after_a_complete_read(fw, read_error):
    data = b'x' * (SHA_CHUNK + 1)
    card = Card(fw, {b'/mnt/mmc/x': data})
    closed = []
    fw.mock('fw_ferror', lambda *_: int(read_error))
    fw.mock('fw_fclose', lambda f, *_: closed.append(card.at[f]) or -1)
    assert sha256(fw)[0] == 0 and closed == [len(data)]


def row(size, name):
    return f'{size:9}  10-06-2026 13:18   {name}\n'.encode()


HEAD = b'  Length      Date    Time    Name\n---------  ---------- -----   ----\n'
FOOT = b'---------                     -------\n 19786468                     3 files\n'


def unpacked(fw, listing, cap=SH_CAP):
    total = C.c_uint(77)
    n = fw.fn('shelf_unpacked', C.c_int, C.c_void_p, C.c_uint, C.POINTER(C.c_uint))(block(fw, listing), cap, C.byref(total))
    return (n, total.value) if n >= 0 else None


def test_entries_and_their_bytes(fw):
    assert unpacked(fw, HEAD + row(100, '.a/b') + row(20, '.a/c d') + row(0, '.a/') + FOOT) == (3, 120)


def test_nothing_listed(fw):
    assert unpacked(fw, b'') == (0, 0) and unpacked(fw, HEAD + FOOT) == (0, 0)


def test_the_last_line_needs_no_newline(fw):
    assert unpacked(fw, row(5, '.a/b').rstrip(b'\n')) == (1, 5)


def test_the_cap_is_a_most_not_a_less_than(fw):
    assert unpacked(fw, row(10, 'a') + row(5, 'b'), 15) == (2, 15)
    assert unpacked(fw, row(10, 'a') + row(6, 'b'), 15) is None


def test_a_huge_entry_is_past_the_cap(fw):
    assert unpacked(fw, row(4000000000, 'a')) is None


@pytest.mark.parametrize('name', [
    '/etc/passwd', '/', '..', '../x', 'a/..', 'a/../b', 'a/b/../../c', '.spotify/..', '.a/./../b',
])
def test_a_name_leaving_the_card_refuses_the_whole_zip(fw, name):
    assert unpacked(fw, HEAD + row(1, '.a/ok') + row(1, name) + FOOT) is None


@pytest.mark.parametrize('name', ['..a', 'a..', '...', 'a/...', 'a/..b/c', 'a/b..', '.', './x', '. .', '.. ', ' ..', 'a b/c d'])
def test_names_that_only_look_it(fw, name):
    assert unpacked(fw, row(1, name)) == (1, 1)


@pytest.mark.parametrize('line', [
    b'garbage\n', b'123\n', b'123  \n', b'123  x 2026\n', b'123   10-06-2026 13:18   a\n',
    b'   100  10-06-2026 13:18   \n',     # no name
])
def test_lines_that_are_no_entry(fw, line):
    assert unpacked(fw, line) == (0, 0)


def test_hostile_listings(fw):
    samples = [HEAD + row(19783496, '.spotify/librespot') + row(2149, '.spotify/../run') + FOOT, row(1, 'a'), row(10, '/x') + row(9, '..')]
    for listing in hostile(33, samples, alphabet=b' 0123./\n\r'):
        got = unpacked(fw, listing.split(b'\0')[0])
        assert got is None or 0 <= got[1] <= SH_CAP


def listed(fw, lines, path, n=None):
    return fw.fn('shelf_listed', C.c_int, C.c_void_p, C.c_uint, C.c_char_p)(block(fw, lines), len(lines) if n is None else n, path)


def test_a_path_in_a_list_of_lines(fw):
    lines = b'.a/b\0.a/c d\0.e\0'
    assert listed(fw, lines, b'.a/b') == 1 and listed(fw, lines, b'.a/c d') == 1 and listed(fw, lines, b'.e') == 1
    assert listed(fw, lines, b'.a') == 0 and listed(fw, lines, b'.a/c') == 0 and listed(fw, lines, b'') == 0
    assert listed(fw, lines, b'.a/B') == 0  # shared-file ownership still requires the exact path


def test_a_last_line_without_its_nul_is_read_to_the_end(fw):
    assert listed(fw, b'.a\0.b', b'.b') == 1  # read_all's NUL ends it


def test_a_blank_line_matches_an_empty_path_only(fw):
    assert listed(fw, b'\0.a\0', b'') == 1 and listed(fw, b'\0.a\0', b'.a') == 1


def test_lines_past_n_are_not_looked_at(fw):
    assert listed(fw, b'.a\0.b\0', b'.b', 3) == 0
    assert listed(fw, b'', b'.a') == 0


def test_no_list_is_no_match(fw):
    assert fw.fn('shelf_listed', C.c_int, C.c_void_p, C.c_uint, C.c_char_p)(None, 0, b'.a') == 0


def apps(fw, *lines):
    """The App Store's list, as shelf_sources filled it."""
    table = fw.var('shelf_apps', ShelfApps)
    n = fw.fn('shelf_sources', C.c_int, C.c_char_p, C.c_void_p, C.c_int)(b'\n'.join(lines), table, SH_MAX)
    fw.var('shelf_n', C.c_int).value = n
    return table


def test_a_staged_path_and_an_app_file(fw):
    Card(fw)
    apps(fw, b'me/foo')
    out = block(fw, size=96)
    fw.fn('netupdate__staged', None, C.c_void_p, C.c_uint, C.c_int, C.c_char_p)(out, 96, 0, b'.part')
    assert C.string_at(out).decode() == STAGING + '/foo.part'
    fw.fn('netupdate__app_file', None, C.c_void_p, C.c_uint, C.c_char_p, C.c_char_p)(out, 96, b'foo', b'.tag')
    assert C.string_at(out) == b'/mnt/mmc/.q2/store/apps/foo.tag'


def test_a_staged_path_is_cut_to_its_buffer(fw):
    apps(fw, b'me/foo')
    out = block(fw, size=8)
    fw.fn('netupdate__staged', None, C.c_void_p, C.c_uint, C.c_int, C.c_char_p)(out, 8, 0, b'')
    assert C.string_at(out) == b'/mnt/mm'


def test_every_card_path_fits_the_longest_id(fw):
    apps(fw, b'me/q2-' + b'a' * 15)
    out = block(fw, size=96)
    fw.fn('netupdate__staged', None, C.c_void_p, C.c_uint, C.c_int, C.c_char_p)(out, 96, 0, b'.files')
    assert C.string_at(out).decode().endswith('a' * 15 + '.files')


def test_progress_is_percent_of_kilobytes(fw):
    progress = fw.fn('netupdate__progress', C.c_int, C.c_void_p, C.c_longlong, C.c_longlong, C.c_longlong, C.c_longlong)
    x = (C.c_int * 2)(0, -1)
    assert progress(x, 1023, 500, 0, 0) == 0 and x[1] == -1      # no length yet
    assert progress(x, 1024, 512, 0, 0) == 0 and x[1] == 0
    assert progress(x, 200 << 20, 50 << 20, 0, 0) == 0 and x[1] == 25
    assert progress(x, 200 << 20, 200 << 20, 0, 0) == 0 and x[1] == 100
    x[0] = 1
    assert progress(x, 0, 0, 0, 0) == 1


def test_leaving_the_page_cancels_its_own_download(fw):
    gone = fw.fn('netupdate__label_gone', C.c_int, C.c_void_p, C.c_void_p)
    nu = fw.var('netupdate__nu', Nu)
    nu.label = 5
    assert gone(6, None) == 0 and nu.label == 5 and nu.cancel == 0
    assert gone(5, None) == 0 and not nu.label and nu.cancel == 2  # not a press's cancel: the part stays
    nu.label, nu.cancel = 5, 1
    assert gone(5, None) == 0 and nu.cancel == 1  # a press cancelled first: its part goes


@pytest.mark.parametrize('pressed', [0, 1])
@pytest.mark.parametrize('ends', [3, None], ids=['ends', 'stalls'])
def test_usb_storage_ends_the_download_and_waits_for_its_worker_10_s_at_most(fw, ends, pressed):
    """The USB page opens over System Update, whose label stays: its hook cancels as leaving the page does (the part kept,
    unless a press cancelled first) and has the worker end before stock takes the card. A stalled one can't hold the UI
    loop past the watchdog."""
    nu, slept, seen = fw.var('netupdate__nu', Nu), [], []
    nu.state, nu.cancel = NU_RUNNING, pressed

    def usleep(us, *_):
        slept.append(us)
        if len(slept) == ends:
            nu.state = NU_CANCELLED
    fw.mock('fw_usleep', usleep)
    fw.mock('stock_usbmode_trampoline', lambda *_: seen.append((nu.state, nu.cancel)) or 0)
    fw.fn('ringnav_usbmode', C.c_int, *[C.c_void_p] * 4)(0, 0, 0, 0)
    assert seen == [(NU_CANCELLED if ends else NU_RUNNING, pressed or 2)] and slept == [100000] * (ends or 100)


def test_an_app_by_id(fw):
    apps(fw, b'me/foo', b'me/bar')
    is_ = fw.fn('netupdate__is', C.c_int, C.c_int, C.c_char_p)
    find = fw.fn('netupdate__sh_find', C.c_int, C.c_char_p)
    assert is_(1, b'bar') == 1 and is_(0, b'bar') == 0 and is_(-1, b'foo') == 0 and is_(2, b'') == 0 and is_(SH_MAX, b'') == 0
    assert find(b'bar') == 1 and find(b'foo') == 0 and find(b'baz') == -1 and find(b'') == -1


def test_the_folder_a_job_is_replacing(fw):
    apps(fw, b'me/foo', b'me/bar')
    sh = fw.var('netupdate__sh', Sh)
    busy = fw.fn('shelf_busy', C.c_char_p)
    assert busy() is None
    sh.running, sh.job, sh.app = 1, JOB_INSTALL, 1
    assert busy() == b'.bar'
    sh.job = JOB_REMOVE
    assert busy() == b'.bar'
    sh.job = JOB_CHECK
    assert busy() is None
    sh.job = JOB_LANG
    sh.next[1].dir = b'.pack'
    assert busy() == b'.pack'  # the pack's pending list, not the Store's row
    sh.app = -1  # before it
    assert busy() is None
    sh.job, sh.running, sh.app = JOB_INSTALL, 0, 1
    assert busy() is None
    moving = fw.fn('shelf_moving', C.c_char_p)  # once its files move: a remove's whole run, an install's stage 3
    for job, stage, folder in ((JOB_INSTALL, 1, None), (JOB_INSTALL, 2, None), (JOB_INSTALL, 3, b'.bar'),
                               (JOB_REMOVE, 4, b'.bar'), (JOB_CHECK, 4, None)):
        sh.running, sh.job, sh.stage = 1, job, stage
        assert moving() == folder
    sh.running = 0
    assert moving() is None


def test_closing_the_page_forgets_its_rows_only(fw):
    sh = fw.var('netupdate__sh', Sh)
    sh.page, sh.rows, sh.armed, sh.job = 9, 3, 2, JOB_INSTALL
    assert fw.fn('netupdate__sh_closed', C.c_int, C.c_void_p, C.c_void_p)(None, None) == 0
    assert not sh.page and sh.rows == 0 and sh.armed == 0 and sh.job == JOB_INSTALL


class Card:
    """fopen, fread, fseek, ftell, fclose, __xstat, mkdir, rename, unlink, rmdir and system over a dict of files."""
    def __init__(self, fw, files=None, dirs=()):
        self.files, self.dirs, self.log, self.at, self.names = dict(files or {}), set(dirs), [], {}, {}
        self.written, self.system = {}, lambda cmd: 0
        def fopen(path, mode, *_):
            name, how = C.string_at(path), C.string_at(mode)
            if how[:1] not in (b'r', b'w', b'a'):  # glibc refuses a mode that names no access (EINVAL)
                return 0
            if b'r' in how and name not in self.files:
                return 0
            f = len(self.names) + 1
            self.names[f], self.at[f] = name, 0
            if b'w' in how:
                self.written[name] = b''
            return f
        fread = lambda *a: card_fread(self, *a)
        def fseek(f, at, whence, *_):
            self.at[f] = len(self.files[self.names[f]]) if whence == 2 else at
        def fwrite(buf, size, n, f, *_):
            self.written[self.names[f]] += C.string_at(buf, size * n)
            return n
        def rename(a, b, *_):
            a, b = C.string_at(a), C.string_at(b)
            self.log.append(('rename', a, b))
            if a in self.written and a not in self.files:
                self.files[a] = self.written[a]
            self.files[b] = self.files.pop(a, b'')
        def unlink(p, *_):
            self.log.append(('unlink', C.string_at(p)))
            self.files.pop(C.string_at(p), None)
        def mkdir(p, mode, *_):
            self.log.append(('mkdir', C.string_at(p)))
        def rmdir(p, *_):
            name = C.string_at(p)
            self.log.append(('rmdir', name))
            if any(f.startswith(name + b'/') for f in self.files):
                return -1
            self.dirs.discard(name)
        def system(cmd, *_):
            self.log.append(('system', C.string_at(cmd)))
            return self.system(C.string_at(cmd))
        def stat(version, path, info, *_):
            name = C.string_at(path)
            if name not in self.files:
                return -1
            st = C.cast(info, C.POINTER(C.c_uint))
            st[5], st[6], st[7] = 0o100644, 1, 0  # regular file, one link, root
        for stub, fn in (('fw_fopen', fopen), ('fw_fread', fread), ('fw_fseek', fseek), ('fw_fwrite', fwrite), ('fw_rename', rename),
                         ('fw_unlink', unlink), ('fw_mkdir', mkdir), ('fw_rmdir', rmdir), ('fw_system', system),
                         ('fw___xstat', stat), ('fw___lxstat', stat)):
            fw.mock(stub, fn)
        fw.mock('fw_ftell', lambda f, *_: self.at[f])
        fw.mock('tk_str_start_with', lambda s, p, *_: C.string_at(s).startswith(C.string_at(p)))  # card_path's
        errno = fw.fn('fw___errno_location', C.POINTER(C.c_int))
        def access(p, *_):
            if C.string_at(p) in self.files or self.folder(C.string_at(p)):
                return 0
            errno()[0] = 2  # ENOENT, as glibc's
            return -1
        fw.mock('fw_access', access)

    def folder(self, name):
        return name in self.dirs

    def of(self, kind):
        return [e[1:] for e in self.log if e[0] == kind]


def test_a_file_of_lines_is_nul_ended_in_place(fw):
    Card(fw, {b'/l': b'a\nb c\n\nd'})
    n = C.c_uint(0)
    p = fw.fn('netupdate__lines', C.c_void_p, C.c_char_p, C.POINTER(C.c_uint))(b'/l', C.byref(n))
    assert n.value == 8 and C.string_at(p, 8) == b'a\0b c\0\0d'


def test_a_missing_file_of_lines_is_none(fw):
    Card(fw)
    n = C.c_uint(9)
    assert fw.fn('netupdate__lines', C.c_void_p, C.c_char_p, C.POINTER(C.c_uint))(b'/l', C.byref(n)) is None and n.value == 0


def test_a_file_of_lines_over_4mb_is_refused(fw):
    Card(fw, {b'/l': b'a' * ((4 << 20) + 1)})
    n = C.c_uint(9)
    assert fw.fn('netupdate__lines', C.c_void_p, C.c_char_p, C.POINTER(C.c_uint))(b'/l', C.byref(n)) is None


def move(fw, rel):
    return fw.fn('netupdate__move', C.c_int, C.c_int, C.c_char_p, C.c_char_p, C.c_void_p)(0, rel, b'/mnt/mmc/.foo', C.byref(C.c_ubyte()))


def test_a_file_moves_with_its_folders_made(fw):
    apps(fw, b'me/foo')
    card = Card(fw, {f'{STAGING}/foo/.foo/a/b.bin'.encode(): b'x'})
    assert move(fw, b'.foo/a/b.bin') == 0
    assert card.log == [('mkdir', b'/mnt/mmc/.foo'), ('mkdir', b'/mnt/mmc/.foo/a'),
                        ('rename', f'{STAGING}/foo/.foo/a/b.bin'.encode(), b'/mnt/mmc/.foo/a/b.bin')]


def test_a_path_too_long_moves_nothing(fw):
    apps(fw, b'me/foo')
    card = Card(fw)
    assert move(fw, b'a' * 600) == 1 and card.log == []


def test_a_staged_path_off_the_card_moves_nothing(fw):
    apps(fw, b'me/foo')
    card = Card(fw)
    assert move(fw, b'../../tmp/x') == 1 and card.log == []


def test_the_longest_path_fits_exactly(fw):
    apps(fw, b'me/foo')
    Card(fw)
    room = 511 - len(f'{STAGING}/foo/')
    assert move(fw, b'.foo/' + b'a' * (room - 5)) == 0 and move(fw, b'.foo/' + b'a' * (room - 4)) == 1


def place(fw):
    return fw.fn('shelf_place', C.c_int, C.c_int)(0)


def staged_list(*names):
    return ''.join(name + '\n' for name in names).encode()


def test_files_are_placed_with_the_binary_last_then_listed(fw):
    apps(fw, b'me/foo')
    card = Card(fw, {f'{STAGING}/foo.files'.encode(): staged_list('.foo/q2-foo', '.foo/a', '.foo/b')})
    assert place(fw) == SH_OK
    moved = [e[0].rsplit(b'/')[-1] for e in card.of('rename')]
    assert moved == [b'a', b'b', b'q2-foo', b'foo.files']
    assert card.of('rename')[-1] == (f'{STAGING}/foo.files'.encode(), b'/mnt/mmc/.q2/store/apps/foo.files')
    assert card.of('system')[-1] == (b'sync',)


@pytest.mark.parametrize('binary', ['.foo/q2-foo', '.foo/Q2-Foo'])
def test_a_failed_move_keeps_the_old_binary(fw, binary):
    apps(fw, b'me/foo')
    card = Card(fw, {f'{STAGING}/foo.files'.encode(): staged_list(binary, '.foo/a')})
    tried = []
    def rename(a, b, *_):
        tried.append(C.string_at(a))
        return -1 if tried[-1].endswith(b'/.foo/a') else 0
    fw.mock('fw_rename', rename)
    assert place(fw) == SH_CARD
    assert tried == [f'{STAGING}/foo/.foo/a'.encode()]


def test_nothing_to_place_is_a_failure(fw):
    apps(fw, b'me/foo')
    card = Card(fw, {f'{STAGING}/foo.files'.encode(): b''})
    assert place(fw) == SH_CARD


def test_a_failed_find_places_nothing(fw):
    apps(fw, b'me/foo')
    card = Card(fw, {f'{STAGING}/foo.files'.encode(): staged_list('.foo/a')})
    card.system = lambda cmd: 1 if b'find' in cmd else 0
    assert place(fw) == SH_CARD and not card.of('rename')


def remove(fw, i):
    fw.fn('shelf_remove', None, C.c_int)(i)


def test_a_card_app_goes_whole_with_its_list_and_tag(fw):
    apps(fw, b'me/foo')
    files = {b'/mnt/mmc/.q2/store/apps/foo.files': b'.foo/q2-foo\n.foo/a\n', b'/mnt/mmc/.foo/q2-foo': b'', b'/mnt/mmc/.foo/a': b'',
             b'/mnt/mmc/.q2/store/apps/foo.tag': b'1.0'}
    card = Card(fw, files)
    remove(fw, 0)
    assert (b"rm -rf '/mnt/mmc/.foo'",) in card.of('system')
    assert card.of('unlink')[0] == (b'/mnt/mmc/.foo/q2-foo',)  # first: a part remove still boots Q2 Pod
    assert (b'/mnt/mmc/.q2/store/apps/foo.files',) in card.of('unlink') and (b'/mnt/mmc/.q2/store/apps/foo.tag',) in card.of('unlink')


@pytest.mark.parametrize('removes, gone', [(b'foo-apply', b'.foo-apply'), (b'foo-apply\r', b'.foo-apply'),
                                           (b'Music', None), (b'bar', None), (b'foo', None), (b'foo-../x', None),
                                           (b'foo-bar', None),  # foo-bar: a listed app's folder
                                           (b"foo-a';touch x;'", None), (b'foo-$(reboot)', None), (b'foo-`reboot`', None),
                                           (b'foo-a b', None), (b'foo-' + b'a' * 12, None),  # a shell's own bytes; 16 long
                                           (b'foobar', None), (b'bar-saves', None)])  # no name of this app's
@pytest.mark.hostile('netupdate.c:remove_extra')
def test_removes_takes_one_folder_of_the_app_s_own_with_it(fw, removes, gone):
    apps(fw, b'me/foo', b'me/foo-bar')
    files = {b'/mnt/mmc/.q2/store/apps/foo.files': b'.foo/q2-foo\n', b'/mnt/mmc/.foo/q2-foo': b'',
             b'/mnt/mmc/.foo/q2app': b'name=Foo\nremoves=' + removes + b'\n'}
    card = Card(fw, files)
    remove(fw, 0)
    rms = [c[0] for c in card.of('system') if c[0].startswith(b'rm')]
    assert rms == ([b"rm -rf '/mnt/mmc/" + gone + b"'"] if gone else []) + [b"rm -rf '/mnt/mmc/.foo'"]


def test_a_file_two_apps_list_stays_and_q2_pods_own_folder_is_never_deleted_whole(fw):
    apps(fw, b'x/q2-rockbox', b'x/q2-rockbox-themes')
    files = {b'/mnt/mmc/.q2/store/apps/rockbox.files': b'.rockbox/rockbox\n.rockbox/fonts/a.fnt\n',
             b'/mnt/mmc/.q2/store/apps/themes.files': b'.rockbox/fonts/a.fnt\n.rockbox/wps/b\n',
             b'/mnt/mmc/.rockbox/fonts/a.fnt': b'', b'/mnt/mmc/.rockbox/wps/b': b'', b'/mnt/mmc/.rockbox/rockbox': b''}
    card = Card(fw, files)
    remove(fw, 1)
    assert (b'/mnt/mmc/.rockbox/wps/b',) in card.of('unlink') and (b'/mnt/mmc/.rockbox/fonts/a.fnt',) not in card.of('unlink')
    assert not [c for c in card.of('system') if c[0].startswith(b'rm')]


@pytest.mark.parametrize('unread', [b'rockbox', b'themes'])
def test_a_list_that_can_t_be_read_removes_no_file_and_keeps_its_row(fw, unread):
    """The app's own list, or that of the app it shares its folder with: which files are whose isn't known."""
    apps(fw, b'x/q2-rockbox', b'x/q2-rockbox-themes')
    files = {b'/mnt/mmc/.q2/store/apps/rockbox.files': b'.rockbox/rockbox\n.rockbox/fonts/a.fnt\n',
             b'/mnt/mmc/.q2/store/apps/themes.files': b'.rockbox/fonts/a.fnt\n', b'/mnt/mmc/.q2/store/apps/rockbox.tag': b'2.0',
             b'/mnt/mmc/.rockbox/fonts/a.fnt': b'font', b'/mnt/mmc/.rockbox/rockbox': b'bin'}
    card = Card(fw, files)
    broken = b'/mnt/mmc/.q2/store/apps/%s.files' % unread
    fw.mock('fw_fread', lambda buf, size, n, f, *_: 0 if card.names[f] == broken else card_fread(card, buf, size, n, f))
    assert fw.fn('shelf_remove', C.c_int, C.c_int)(0) == SH_CARD
    kept = {k: v for k, v in files.items() if k != b'/mnt/mmc/.rockbox/rockbox'}  # the binary goes first, always
    assert {k: card.files.get(k) for k in kept} == kept


def test_empty_folders_go_up_to_the_cards_root_and_no_further(fw):
    apps(fw, b'x/q2-rockbox')
    card = Card(fw, {b'/mnt/mmc/.q2/store/apps/rockbox.files': b'.rockbox/a/b/c\n'})
    remove(fw, 0)
    assert card.of('rmdir') == [(b'/mnt/mmc/.rockbox/a/b',), (b'/mnt/mmc/.rockbox/a',), (b'/mnt/mmc/.rockbox',)]


def test_a_folder_left_with_files_stops_the_climb(fw):
    apps(fw, b'x/q2-rockbox')
    card = Card(fw, {b'/mnt/mmc/.q2/store/apps/rockbox.files': b'.rockbox/a/b/c\n', b'/mnt/mmc/.rockbox/a/keep': b''})
    remove(fw, 0)
    assert card.of('rmdir') == [(b'/mnt/mmc/.rockbox/a/b',), (b'/mnt/mmc/.rockbox/a',)]


def test_a_remove_deletes_nothing_its_list_names_off_the_card(fw):
    # the list is a card file, which an app (uid 1000) can write; the remove runs as root
    apps(fw, b'x/q2-rockbox')
    files = b'../../usr/data/config.ini\n.rockbox/../../../bin/sh\n..\n.rockbox/a/../../../etc/x\n.rockbox/ok\n'
    card = Card(fw, {b'/mnt/mmc/.q2/store/apps/rockbox.files': files})
    remove(fw, 0)
    gone = [p for (p,) in card.of('unlink') + card.of('rmdir')]
    assert b'/mnt/mmc/.rockbox/ok' in gone and b'/mnt/mmc/.rockbox' in gone
    assert not [p for p in gone if b'..' in p], gone


def test_a_remove_with_no_list_still_goes(fw):
    apps(fw, b'me/foo')
    card = Card(fw)
    remove(fw, 0)
    assert (b"rm -rf '/mnt/mmc/.foo'",) in card.of('system')


def test_unzip_is_listed_then_checked(fw):
    apps(fw, b'me/foo')
    listing = f'{STAGING}/foo.list'.encode()
    card = Card(fw, {listing: row(5, '.foo/a') + row(6, '.foo/b')})
    total = C.c_uint(0)
    assert fw.fn('shelf_list', C.c_int, C.c_int, C.POINTER(C.c_uint))(0, C.byref(total)) == SH_OK and total.value == 11
    assert card.of('system') == [(f"busybox unzip -l -qq {STAGING}/foo.part '.foo/*' -x '*/._*'  > {STAGING}/foo.list".encode(),)]
    assert card.of('unlink') == [(listing,)]


@pytest.mark.parametrize('listing', [b'', row(1, '../x'), HEAD + FOOT])
def test_a_zip_with_nothing_safe_is_bad(fw, listing):
    apps(fw, b'me/foo')
    Card(fw, {f'{STAGING}/foo.list'.encode(): listing})
    total = C.c_uint(0)
    assert fw.fn('shelf_list', C.c_int, C.c_int, C.POINTER(C.c_uint))(0, C.byref(total)) == SH_BAD


def test_a_failed_listing_is_bad(fw):
    apps(fw, b'me/foo')
    card = Card(fw)
    card.system = lambda cmd: 1
    total = C.c_uint(0)
    assert fw.fn('shelf_list', C.c_int, C.c_int, C.POINTER(C.c_uint))(0, C.byref(total)) == SH_BAD


def test_unpacking_keeps_a_special_apps_kept_files(fw):
    apps(fw, b'x/q2-rockbox')
    card = Card(fw)
    assert fw.fn('shelf_unpack', C.c_int, C.c_int)(0) == SH_OK
    cmd = card.of('system')[0][0].decode()
    assert cmd == f"busybox unzip -o -qq -d {STAGING}/rockbox {STAGING}/rockbox.part '.rockbox/*' -x '*/._*' .rockbox/config.cfg"


def test_a_failed_unpack_is_a_card_error(fw):
    apps(fw, b'me/foo')
    Card(fw).system = lambda cmd: 1
    assert fw.fn('shelf_unpack', C.c_int, C.c_int)(0) == SH_CARD


class Net:
    """libcurl: each transfer answered by the first of its URL's replies: (result, code, location[, body]), or a list
    of them, one a transfer and the last from then on. One carried on from a byte (RESUME_FROM) gets the body from
    there as a 206, unless the reply's fifth is 'whole': a server that ignores the range. A fifth of 'http' is a
    redirect to a plain http address that has the body: curl's CURLE_UNSUPPORTED_PROTOCOL (1) where the handle
    follows redirects to https alone. A body goes
    through the transfer's own write callback in CHUNKS pieces, its progress callback told after each and during(k)
    run then, as a UI timer might: a short write ends it as curl's CURLE_WRITE_ERROR (23), a progress callback's
    non-zero as CURLE_ABORTED_BY_CALLBACK (42). only: the URLs' start whose transfers run during."""
    def __init__(self, fw, replies, during=None, only=b''):
        self.replies, self.urls, self.opts, self.during, self.only = replies, [], {}, during, only
        self.froms = []  # each transfer's RESUME_FROM, 0 without
        self.location = None
        def setopt(c, opt, value, *_):
            self.opts[opt] = value
        def perform(c, *_):
            url = C.string_at(self.opts[10002])
            self.urls.append(url)
            reply = next(v for k, v in self.replies.items() if url.startswith(k))
            if isinstance(reply, list):
                reply = reply.pop(0) if len(reply) > 1 else reply[0]
            self.result, self.code, location, *body = reply
            self.froms.append(self.opts.get(21, 0))
            if body[1:] == ['http'] and 10319 in self.opts and C.string_at(self.opts[10319]) == b'https':  # REDIR_PROTOCOLS_STR
                self.code = 302
                return 1
            if body and self.froms[-1] and body[1:] != ['whole']:
                body, self.code = [body[0][self.froms[-1]:]], 206 if self.code == 200 else self.code
            self.location = C.create_string_buffer(location) if location else None
            return self.transfer(body[0]) if body and 20011 in self.opts else self.result
        def info(c, what, out, *_):
            if what == 0x200002:
                C.cast(out, C.POINTER(C.c_long))[0] = self.code
            elif what == 0x10001f:
                C.cast(out, C.POINTER(C.c_void_p))[0] = C.addressof(self.location) if self.location else 0
        fw.mock('fw_curl_easy_init', lambda *_: self.opts.clear() or 1)
        fw.mock('fw_curl_easy_setopt', setopt)
        fw.mock('fw_curl_easy_perform', perform)
        fw.mock('fw_curl_easy_getinfo', info)

    def transfer(self, body):
        write = C.CFUNCTYPE(C.c_uint, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)(self.opts[20011])  # WRITEFUNCTION
        progress = C.CFUNCTYPE(C.c_int, C.c_void_p, *[C.c_longlong] * 4)(self.opts[20219]) if 20219 in self.opts else None
        step = max(1, -(-len(body) // CHUNKS))
        for k, at in enumerate(range(0, len(body), step)):
            piece = body[at:at + step]
            if write(C.create_string_buffer(piece, len(piece)), 1, len(piece), self.opts[10001]) != len(piece):
                return 23
            if progress and progress(self.opts[10057], len(body), at + len(piece), 0, 0):
                return 42
            if self.during and self.urls[-1].startswith(self.only):
                self.during(k)
        return self.result


CHUNKS = 4


LATEST = b'https://github.com/owner/repo/releases/latest'
API = b'https://api.github.com/repos/owner/repo/releases/tags/'
GET = b'https://github.com/owner/repo/releases/download/'
ASSET = GET + NEWER + b'/update.tar'
TAG_URL = b'https://github.com/owner/repo/releases/tag/'
TAR = b'/mnt/mmc/update.tar'
PART = TAR + b'.part'
NU_JSON = b'/tmp/q2-update.json'
BODY = bytes(range(256)) * 1024  # 256 KB: CHUNKS pieces of 64 KB, KB-exact so progress reads 25/50/75/100
RESERVE = 64 << 20


def tar_json(tar=BODY, tag=NEWER, size=None):
    """GitHub's record of a release: the guide, then update.tar with its size and digest."""
    return github(tag.decode(), ('Q2-Pod-User-Guide.pdf', 9, digest(b'guide')), ('update.tar', len(tar) if size is None else size, digest(tar)))


def replies(tar=BODY, tag=NEWER, latest=None, api=None, asset=None):
    """An update's three transfers: the redirect that names the tag, that tag's release and its update.tar."""
    return {GET + tag + b'/update.tar': asset or (0, 200, None, tar), API + tag: api or (0, 200, None, tar_json(tar, tag)),
            LATEST: latest or (0, 302, TAG_URL + tag)}


def slot(fw, files=None, free=1 << 30, mounted=True):
    """A Disk as the Q2's card slot: in (card_mounted reads /proc/mounts) unless not mounted, with free bytes on it."""
    card = Disk(fw, {**({b'/proc/mounts': b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'} if mounted else {}), **(files or {})})
    def statfs(path, buf, *_):
        words = C.cast(buf, C.POINTER(C.c_uint))
        words[1], words[7] = 4096, free // 4096
    fw.mock('fw_statfs', statfs)
    return card


def update(fw, card=None, during=None, only=GET, **kind):
    net = Net(fw, replies(**kind), during=during, only=only)
    card = card or slot(fw)
    nu = fw.var('netupdate__nu', Nu)
    fw.fn('netupdate__worker', C.c_void_p, C.c_void_p)(None)
    return nu.state, net, card


def test_a_newer_tag_is_checked_against_its_release_and_renamed_once_whole(fw):
    state, net, card = update(fw, card=slot(fw, {TAR: b'old'}))
    assert state == NU_DONE and net.urls == [LATEST, API + NEWER, ASSET]
    assert card.of('rename') == [(PART, TAR)] and card.files[TAR] == BODY and NU_JSON not in card.files
    assert 13 not in net.opts  # no TIMEOUT, as in test_a_download_follows_redirects_to_its_file_and_verifies


@pytest.mark.parametrize('tag', [TAG, OLDER])
def test_nothing_older_or_equal_is_ever_flashed(fw, tag):
    state, net, _ = update(fw, tag=tag)
    assert state == NU_LATEST and net.urls == [LATEST]


@pytest.mark.parametrize('code,location', [(200, None), (302, b'https://github.com/owner/repo/releases'), (302, b''), (404, None)])
def test_no_tag_is_no_network(fw, code, location):
    assert update(fw, latest=(0, code, location))[0] == NU_NET


def test_a_long_redirect_is_held_to_the_tag_buffer(fw):
    state, net, _ = update(fw, tag=b'9' * 63, latest=(0, 302, TAG_URL + b'9' * 201))
    assert state == NU_DONE and net.urls[1:] == [API + b'9' * 63, GET + b'9' * 63 + b'/update.tar']


@pytest.mark.refusal('update:hash')
def test_one_wrong_byte_is_never_named_update_tar(fw):
    """The tar as the card gives it back isn't the one the release's digest names: it goes, and the old one stays."""
    wrong = BODY[:1000] + b'\xff' + BODY[1001:]
    state, _, card = update(fw, card=slot(fw, {TAR: b'old'}), asset=(0, 200, None, wrong))
    assert state == NU_BAD and card.written[PART] == wrong
    assert card.files[TAR] == b'old' and PART not in card.files and not card.of('rename')


def test_an_update_never_follows_a_redirect_to_plain_http(fw):
    """Not for the release's record, whose digest the tar is checked against, nor for the tar."""
    record = tar_json()
    for kind, said in (({'api': (0, 200, None, record, 'http')}, NU_NET), ({'asset': (0, 200, None, BODY, 'http')}, NU_NET)):
        state, _, card = update(fw, card=slot(fw, {TAR: b'old'}), **kind)
        assert state == said and card.files[TAR] == b'old' and not card.written.get(PART)


@pytest.mark.parametrize('size', [len(BODY) - 1, len(BODY) + 1])
@pytest.mark.refusal('update:changed')
def test_a_tar_of_another_size_than_the_release_says_is_bad(fw, size):
    state, _, card = update(fw, api=(0, 200, None, tar_json(size=size)))
    assert state == NU_BAD and TAR not in card.files and PART not in card.files


@pytest.mark.parametrize('json', [
    github(NEWER.decode()), github(NEWER.decode(), ('update.tar', len(BODY))), github(NEWER.decode(), ('update.tar', len(BODY), 'null')),
    github(NEWER.decode(), ('update.zip', len(BODY), digest(BODY))), b'{}',
])
def test_a_release_that_doesnt_say_what_its_tar_is_downloads_nothing(fw, json):
    state, net, card = update(fw, api=(0, 200, None, json))
    assert state == NU_MISSING and net.urls == [LATEST, API + NEWER] and PART not in card.written


@pytest.mark.parametrize('reply,state', [
    ((0, 403, None, b'{}'), NU_BUSY), ((0, 429, None, b'{}'), NU_BUSY), ((0, 404, None, b'{}'), NU_MISSING),
    ((0, 500, None, b'{}'), NU_NET), ((7, 0, None), NU_NET),
])
def test_githubs_refusals_of_the_release(fw, reply, state):
    got, net, card = update(fw, api=reply)
    assert got == state and net.urls == [LATEST, API + NEWER] and PART not in card.written
    assert card.of('unlink') == [(NU_JSON,)]  # its own temp file, not the App Store's


def test_no_card_downloads_nothing(fw):
    state, net, card = update(fw, card=slot(fw, mounted=False))
    assert state == NU_CARD and net.urls == [LATEST, API + NEWER] and PART not in card.written


def test_room_for_the_tar_and_its_unpacking_or_nothing_is_downloaded(fw):
    need = 2 * len(BODY) + RESERVE
    state, net, card = update(fw, card=slot(fw, free=need - 4096))
    assert state == NU_SPACE and fw.var('netupdate__nu', Nu).need == 1
    assert net.urls == [LATEST, API + NEWER] and PART not in card.written
    assert update(fw, card=slot(fw, free=need))[0] == NU_DONE


def test_a_resumed_press_needs_room_for_the_rest_only(fw):
    """The part's bytes are already out of the card's free room: asking 2 x size again refused a press on cards the first one fit."""
    have = 16 * 4096
    need = 2 * len(BODY) - have + RESERVE
    state, net, _ = update(fw, card=slot(fw, {PART: BODY[:have]}, free=need - 4096))
    assert state == NU_SPACE and fw.var('netupdate__nu', Nu).need == 1 and net.urls == [LATEST, API + NEWER]
    card = slot(fw, {PART: BODY[:have]}, free=need)
    assert update(fw, card=card)[0] == NU_DONE and card.files[TAR] == BODY
    # a part that isn't this release's (longer than the tar) counts for nothing
    assert update(fw, card=slot(fw, {PART: BODY + b'x'}, free=need))[0] == NU_SPACE


HALF = len(BODY) // 2


def test_a_part_left_on_the_card_is_carried_on_from(fw):
    """What a lost connection, a power cut or leaving the page left: only the rest is asked for."""
    card = slot(fw, {TAR: b'old', PART: BODY[:70000]})
    state, net, _ = update(fw, card=card)
    assert state == NU_DONE and net.urls == [LATEST, API + NEWER, ASSET] and net.froms == [0, 0, 70000]
    assert card.files[TAR] == BODY and PART not in card.files


def test_a_part_already_whole_is_only_read_back(fw):
    card = slot(fw, {PART: BODY})
    state, net, _ = update(fw, card=card)
    assert state == NU_DONE and net.urls == [LATEST, API + NEWER] and card.files[TAR] == BODY


def test_a_part_longer_than_the_release_is_started_again(fw):
    card = slot(fw, {PART: BODY + b'more'})
    state, net, _ = update(fw, card=card)
    assert state == NU_DONE and net.froms == [0, 0, 0] and card.files[TAR] == BODY


@pytest.mark.parametrize('held', [0, 70000])
def test_a_tar_that_runs_past_the_release_s_size_stops_there(fw, held):
    """No Content-Length need say so: the bytes the release has are all the card is given. One carried on may not be the
    range asked for, so that starts again once."""
    card = slot(fw, {TAR: b'old', PART: BODY[:held]} if held else {TAR: b'old'})
    state, net, _ = update(fw, card=card, asset=(0, 200, None, BODY * 8), api=(0, 200, None, tar_json()))
    assert state == NU_BAD and net.froms == ([0, 0, held, 0] if held else [0, 0, 0]) and len(card.written[PART]) <= len(BODY)
    assert card.files[TAR] == b'old' and PART not in card.files


@pytest.mark.parametrize('held', [0, 70000])
@pytest.mark.parametrize('more, state', [(0, NU_DONE), (1, NU_BAD)])
def test_the_last_byte_of_a_release_is_taken_and_no_other(fw, more, state, held):
    card = slot(fw, {PART: BODY[:held]} if held else {})
    got, net, _ = update(fw, card=card, asset=(0, 200, None, BODY + b'x' * more), api=(0, 200, None, tar_json()))
    assert got == state and (card.files.get(TAR) == BODY) == (not more)
    assert net.froms[2:] == ([held, 0] if held and more else [held])


def test_a_release_s_record_past_a_megabyte_stops_there(fw):
    card = slot(fw)
    state, net, _ = update(fw, card=card, api=(0, 200, None, tar_json() + b' ' * (4 << 20)))
    assert state == NU_NET and net.urls == [LATEST, API + NEWER] and len(card.written[NU_JSON]) <= 1 << 20
    state, net, _ = update(fw, card=card, api=(0, 200, None, tar_json().ljust((1 << 20) - 1)))
    assert state == NU_DONE


def test_a_part_of_another_release_is_found_damaged_and_the_next_press_starts_again(fw):
    card = slot(fw, {TAR: b'old', PART: b'x' * 70000})
    state, net, _ = update(fw, card=card)
    assert state == NU_BAD and net.froms[-1] == 70000 and card.files[TAR] == b'old' and PART not in card.files
    state, net, _ = update(fw, card=card)
    assert state == NU_DONE and net.froms[-1] == 0 and card.files[TAR] == BODY


def test_a_connection_lost_twice_is_carried_on_each_time(fw):
    slept = []
    fw.mock('fw_usleep', lambda us, *_: slept.append(us))
    asset = [(18, 200, None, BODY[:50000]), (28, 200, None, BODY[:120000]), (0, 200, None, BODY)]
    state, net, card = update(fw, asset=asset)
    assert state == NU_DONE and net.urls[2:] == [ASSET] * 3 and net.froms[2:] == [0, 50000, 120000]
    assert card.files[TAR] == BODY and sum(slept) == 2 * 5_000_000  # 5 s before each new try
    assert [e for e in card.log if e[0] == 'fsync'][:2] == [('fsync', PART)] * 2  # a part cut short is on the card too


def test_tries_that_add_nothing_end_the_press_and_keep_the_part(fw):
    card = slot(fw, {TAR: b'old'})
    state, net, _ = update(fw, card=card, asset=[(18, 200, None, BODY[:50000]), (7, 0, None)])
    assert state == NU_NET and net.urls[2:] == [ASSET] * 4  # the first added bytes, so three more
    assert card.files[PART] == BODY[:50000] and card.files[TAR] == b'old' and not card.of('rename')


def test_an_http_error_on_a_resumed_try_keeps_the_part(fw):
    """curl's 22 (FAILONERROR) writes no body: the part is carried on from after the pause."""
    asset = [(18, 200, None, BODY[:50000]), (22, 503, None), (0, 200, None, BODY)]
    state, net, card = update(fw, asset=asset)
    assert state == NU_DONE and net.froms[2:] == [0, 50000, 50000] and card.files[TAR] == BODY
    assert (PART,) not in card.of('unlink')


@pytest.mark.parametrize('ignored', [(33, 200, None), (0, 200, None, BODY, 'whole'), (0, 416, None, b'')])
def test_a_reply_that_isnt_the_range_asked_for_starts_the_part_again(fw, ignored):
    """curl's own refusal (CURLE_RANGE_ERROR), or a reply that came without it and isn't a 206."""
    state, net, card = update(fw, asset=[(18, 200, None, BODY[:50000]), ignored, (0, 200, None, BODY)])
    assert state == NU_DONE and net.froms[2:] == [0, 50000, 0] and card.files[TAR] == BODY
    assert (PART,) in card.of('unlink')


@pytest.mark.parametrize('code', [403, 429, 503])
def test_an_error_page_at_the_start_is_thrown_away_and_the_next_try_starts_at_byte_0(fw, code):
    state, net, card = update(fw, asset=[(0, code, None, b'<html>Try again later'), (0, 200, None, BODY)])
    assert state == NU_DONE and net.froms[2:] == [0, 0] and card.files[TAR] == BODY and PART not in card.files


@pytest.mark.parametrize('cancel, kept', [(1, False), (2, True)])
def test_a_cancel_between_tries_ends_the_wait(fw, cancel, kept):
    """A press's cancel deletes the part; leaving the page keeps it."""
    nu = fw.var('netupdate__nu', Nu)
    slept = []
    fw.mock('fw_usleep', lambda us, *_: slept.append(us) or setattr(nu, 'cancel', cancel))
    state, net, card = update(fw, asset=(18, 200, None, BODY[:50000]))
    assert state == NU_CANCELLED and len(slept) == 1 and net.urls[2:] == [ASSET]
    assert (PART in card.files) == kept


def test_a_missing_asset_leaves_no_part(fw):
    state, _, card = update(fw, asset=(0, 404, None))
    assert state == NU_MISSING and card.of('unlink') == [(NU_JSON,), (PART,)] and not card.of('rename')


def test_a_failed_transfer_says_network_a_write_error_card(fw):
    assert update(fw, asset=(28, 0, None))[0] == NU_NET
    fw.mock('fw_ferror', lambda *_: 1)
    assert update(fw, asset=(23, 0, None))[0] == NU_CARD


def test_a_card_that_cant_open_the_part(fw):
    card = slot(fw)
    fw.mock('fw_fopen', lambda path, mode, *_: 0 if C.string_at(path) == PART else card.fopen(path, mode))
    state, net, _ = update(fw, card=card)
    assert state == NU_CARD and net.urls == [LATEST, API + NEWER]


def test_a_cancel_during_the_check_downloads_nothing(fw):
    fw.var('netupdate__nu', Nu).cancel = 1
    state, net, _ = update(fw)
    assert state == NU_CANCELLED and net.urls == [LATEST]


def test_a_cancel_while_the_release_is_read_downloads_nothing(fw):
    nu = fw.var('netupdate__nu', Nu)
    state, net, card = update(fw, during=lambda k: setattr(nu, 'cancel', 1), only=API)
    assert state == NU_CANCELLED and net.urls == [LATEST, API + NEWER] and PART not in card.written


@pytest.mark.parametrize('part', [BODY[:1000], BODY + b'older'], ids=['resume', 'restart'])
def test_leaving_during_the_resume_size_check_never_reopens_the_part_for_writing(fw, part):
    card = slot(fw, {TAR: b'old', PART: part})
    nu, checks = fw.var('netupdate__nu', Nu), []

    def tell(f, *_):
        if card.names[f] == PART:
            checks.append(f)
            if len(checks) == 2:  # the first check was for free space
                nu.cancel = 2
        return card.at[f]
    fw.mock('fw_ftell', tell)
    state, net, _ = update(fw, card=card)
    assert state == NU_CANCELLED and net.urls == [LATEST, API + NEWER]
    assert PART not in card.written and card.files[PART] == part and card.files[TAR] == b'old'


def test_a_cancel_while_the_card_takes_the_last_bytes_is_a_cancel(fw):
    """The press lands during the fsync of the whole part, seconds on a slow card with the label at 100%: the part
    goes and the old tar stays, as for any cancel, and the word is Download cancelled."""
    card = slot(fw, {TAR: b'old'})
    nu = fw.var('netupdate__nu', Nu)
    fw.mock('fw_fsync', lambda fd, *_: setattr(nu, 'cancel', 1) or 0)
    state, _, card = update(fw, card=card)
    assert state == NU_CANCELLED and card.files[TAR] == b'old' and PART not in card.files and not card.of('rename')


def read_back(fw, card, then):
    """then() run as the part is opened to be read back (not to be sized, before a try); what it returned, each time."""
    seen, nu = [], fw.var('netupdate__nu', Nu)
    def fopen(path, mode, *_):
        if C.string_at(path) == PART and b'r' in C.string_at(mode) and nu.stage == 2:
            seen.append(then())
        return card.fopen(path, mode)
    fw.mock('fw_fopen', fopen)
    return seen


def test_a_cancel_while_the_part_is_read_back_is_a_cancel(fw):
    card = slot(fw, {TAR: b'old'})
    nu = fw.var('netupdate__nu', Nu)
    seen = read_back(fw, card, lambda: setattr(nu, 'cancel', 1) or nu.stage)
    state, _, card = update(fw, card=card)
    assert state == NU_CANCELLED and seen == [2]
    assert card.files[TAR] == b'old' and PART not in card.files and not card.of('rename')


def test_a_part_the_card_cant_give_back_is_a_card_error(fw):
    card = slot(fw, {TAR: b'old'})
    fw.mock('fw_fopen', lambda path, mode, *_: 0 if C.string_at(path) == PART and b'r' in C.string_at(mode) else card.fopen(path, mode))
    state, _, _ = update(fw, card=card)
    assert state == NU_CARD and card.files[TAR] == b'old' and PART not in card.files and not card.of('rename')


def fetch(fw, url=b'https://x', tag_size=64, file=None, start=0, limit=1 << 20):
    tag, code = block(fw, size=tag_size), C.c_long(0)
    xfer = (C.c_int * 2)()
    fn = fw.fn('netupdate__fetch_on', C.c_int, C.c_void_p, C.c_char_p, C.c_void_p, C.c_void_p, C.c_uint, C.c_long, C.POINTER(C.c_long), C.c_void_p, C.c_long)
    err = fn(None, url, file, tag if not file else None, limit if file else tag_size, 0 if file else 30, C.byref(code), xfer, start)
    return err, C.string_at(tag), code.value


def test_a_header_fetch_sends_no_body_and_keeps_the_tag(fw):
    net = Net(fw, {b'https': (0, 302, b'https://g/releases/tag/1.2.3')})
    assert fetch(fw) == (0, b'1.2.3', 302)
    assert net.opts[44] == 1 and 52 not in net.opts  # NOBODY, no FOLLOWLOCATION
    assert (net.opts[78], net.opts[13]) == (15, 30)  # CONNECTTIMEOUT, TIMEOUT


def test_a_download_follows_redirects_to_its_file_and_verifies(fw):
    net, wrote = Net(fw, {b'https': (0, 200, None, b'eight by')}), []
    fw.mock('fw_fwrite', lambda p, size, n, f, *_: wrote.append((C.string_at(p, size * n), f)) or n)
    assert fetch(fw, file=7, limit=8)[0] == 0 and wrote == [(b'ei', 7), (b'gh', 7), (b't ', 7), (b'by', 7)]
    assert fetch(fw, file=7, limit=7)[0] == 23 and len(wrote) == 7  # the piece that would pass it isn't written
    assert net.opts[52] == 1 and net.opts[64] == 1 and net.opts[81] == 2
    assert net.opts[78] == 15 and 13 not in net.opts  # no TIMEOUT: an update.tar takes as long as it takes
    assert (net.opts[19], net.opts[20]) == (1024, 30)  # LOW_SPEED_LIMIT, LOW_SPEED_TIME: one that stalls ends


def test_a_download_carried_on_asks_from_its_byte_and_a_new_one_asks_for_no_range(fw):
    net = Net(fw, {b'https': (0, 206, None)})
    assert fetch(fw, file=7, start=70000) == (0, b'', 206) and net.opts[21] == 70000  # RESUME_FROM
    assert fetch(fw, file=7)[0] == 0 and 21 not in net.opts


def test_a_resumed_transfer_fails_on_an_http_error_and_a_new_one_does_not(fw):
    net = Net(fw, {b'https': (0, 206, None)})
    fetch(fw, file=7, start=70000)
    assert net.opts[45] == 1  # FAILONERROR: a 403/429/5xx is curl's 22, not an error page in the part
    fetch(fw, file=7)
    assert 45 not in net.opts  # a first try's 404 must stay "No update for this build"


def test_a_failed_transfer_is_curl_s_own_code(fw):
    Net(fw, {b'https': (33, 0, None)})
    assert fetch(fw, file=7, start=5)[0] == 33  # CURLE_RANGE_ERROR, which update() tells from a lost connection


def test_no_curl_handle_is_an_error(fw):
    assert fetch(fw)[0] == 1


def test_a_redirect_with_no_location_clears_the_tag(fw):
    Net(fw, {b'https': (0, 302, None)})
    assert fetch(fw)[:2] == (0, b'')


class Hung:
    """libcurl when no answer comes: a transfer whose URL starts with one of hang's takes its 30 s, its progress
    callback (when on) called once a second, as curl calls it whether connecting or waiting for the reply, until that
    answers non-zero (CURLE_ABORTED_BY_CALLBACK, 42) or the time is up (CURLE_OPERATION_TIMEDOUT, 28); any other URL
    fails at once (CURLE_COULDNT_CONNECT, 7). press(k) runs before second k, as a press on the UI thread lands then.
    calls: the seconds the callback was asked; urls: each transfer's."""
    def __init__(self, fw, hang=(b'https://',), press=None):
        self.opts, self.calls, self.urls, self.hang, self.press = {}, [], [], hang, press
        def setopt(c, opt, value, *_):
            self.opts[opt] = value
        def perform(c, *_):
            url = C.string_at(self.opts[10002])
            self.urls.append(url)
            if not url.startswith(self.hang):
                return 7
            on = self.opts.get(43, 1) == 0 and 20219 in self.opts  # NOPROGRESS off, XFERINFOFUNCTION
            progress = C.CFUNCTYPE(C.c_int, C.c_void_p, *[C.c_longlong] * 4)(self.opts[20219]) if on else None
            for k in range(30):
                if self.press:
                    self.press(k)
                if progress:
                    self.calls.append(k)
                    if progress(self.opts.get(10057), 0, 0, 0, 0):
                        return 42
            return 28
        fw.mock('fw_curl_easy_init', lambda *_: self.opts.clear() or 1)
        fw.mock('fw_curl_easy_setopt', setopt)
        fw.mock('fw_curl_easy_perform', perform)


def head(fw, xfer):
    fn = fw.fn('netupdate__fetch_on', C.c_int, C.c_void_p, C.c_char_p, C.c_void_p, C.c_void_p, C.c_uint, C.c_long, C.POINTER(C.c_long), C.c_void_p, C.c_long)
    return fn(None, b'https://x', None, block(fw, size=64), 64, 30, C.byref(C.c_long(0)), xfer, 0)


def test_a_cancel_ends_a_header_request_that_hangs_at_once(fw):
    """A header-only request given a cancel to read (Network Update's first, a check's) reads it at curl's progress
    calls, as a download does: a press ends one that gets no answer at the next call, not at its 30 s timeout."""
    xfer = (C.c_int * 2)()
    hung = Hung(fw, press=lambda k: k == 2 and xfer.__setitem__(0, 1))
    assert head(fw, xfer) == 42  # CURLE_ABORTED_BY_CALLBACK
    assert hung.calls == [0, 1, 2] and hung.opts[44] == 1  # still headers only
    assert (hung.opts[78], hung.opts[13]) == (15, 30)  # and still its own timeouts


def test_a_header_request_with_no_cancel_to_read_has_no_progress_callback(fw):
    """Home's daily check (nc_worker) gives none, so curl is never handed a null for the callback to write to."""
    hung = Hung(fw)
    assert head(fw, None) == 28 and not hung.calls
    assert 20219 not in hung.opts and 10057 not in hung.opts


@pytest.mark.parametrize('cancel', [1, 2])  # the row pressed again; System Update left
def test_a_cancel_while_network_updates_first_request_hangs_ends_it_at_once(fw, cancel):
    """The cancel ends the request in flight and the press reads Download cancelled, not Can't reach GitHub; the
    part on the card stays, as after any cancel before the download, for the next press to carry on from."""
    nu = fw.var('netupdate__nu', Nu)
    card = slot(fw, {PART: BODY[:1000]})
    hung = Hung(fw, press=lambda k: k == 3 and setattr(nu, 'cancel', cancel))
    fw.fn('netupdate__worker', C.c_void_p, C.c_void_p)(None)
    assert nu.state == NU_CANCELLED and hung.calls == [0, 1, 2, 3] and hung.urls == [LATEST]
    assert card.files[PART] == BODY[:1000]


def test_a_press_that_stops_a_check_ends_its_hung_request_at_once(fw):
    """A row's press stops a check (sh.cancel); the header request in flight ends at the next progress call, so the
    job is over for the next press rather than after the request's 15 or 30 s, and no other app is asked."""
    Card(fw, installed_tags(b'foo', b'bar'))
    apps(fw, b'me/foo', b'me/bar')
    sh = fw.var('netupdate__sh', Sh)
    hung = Hung(fw, hang=(b'https://github.com/',), press=lambda k: k == 1 and setattr(sh, 'cancel', 1))
    assert check(fw) == 0
    assert hung.calls == [0, 1] and hung.urls[1:] == [b'https://github.com/me/foo/releases/latest']


def json_get(fw, card, body, code=200, result=0):
    Net(fw, {b'https://api': (result, code, None)})
    card.files[JSON_PATH] = body
    table = apps(fw, b'me/foo')
    tag, url, size, sha = block(fw, size=32), block(fw, size=256), C.c_uint(0), block(fw, size=65)
    fn = fw.fn('netupdate__release', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.POINTER(C.c_uint), C.c_void_p)
    r = fn(C.byref(table[0]), tag, url, C.byref(size), sha)
    return r, table[0].latest


def test_a_release_read_through_its_temp_file(fw):
    card = Card(fw)
    assert json_get(fw, card, github('2.0', ('a.zip', 5))) == (SH_OK, b'2.0')
    assert (JSON_PATH,) in card.of('unlink')


@pytest.mark.parametrize('code,r', [(404, SH_MISSING), (403, SH_BUSY), (429, SH_BUSY), (500, SH_NET)])
def test_githubs_refusals(fw, code, r):
    assert json_get(fw, Card(fw), b'{}', code) == (r, b'')


def test_a_release_without_a_zip_is_missing(fw):
    assert json_get(fw, Card(fw), github('2.0'))[0] == SH_MISSING


def test_a_failed_transfer_is_no_network(fw):
    assert json_get(fw, Card(fw), b'', result=7)[0] == SH_NET


def test_a_reply_over_a_megabyte_is_refused(fw):
    assert json_get(fw, Card(fw), b' ' * ((1 << 20) + 1))[0] == SH_NET


def room(fw, bytes_, blocks, size=4096, ok=0):
    def statfs(path, buf, *_):
        words = C.cast(buf, C.POINTER(C.c_uint))
        words[1], words[7] = size, blocks
        return ok
    fw.mock('fw_statfs', statfs)
    need = C.c_uint(0)
    return fw.fn('netupdate__room', C.c_int, C.c_ulonglong, C.POINTER(C.c_uint))(bytes_, C.byref(need)), need.value


def test_room_for_the_bytes_and_the_reserve(fw):
    assert room(fw, 4096, (RESERVE + 4096) // 4096)[0] == SH_OK


def test_one_block_short_says_how_many_mb(fw):
    assert room(fw, 8192, (RESERVE + 4096) // 4096) == (SH_SPACE, 1)
    assert room(fw, 100 << 20, 0) == (SH_SPACE, 164)


def test_a_huge_card_doesnt_overflow(fw):
    assert room(fw, 1 << 30, 1 << 31, 32768)[0] == SH_OK


def test_no_statfs_is_a_card_error(fw):
    assert room(fw, 1, 1 << 20, ok=-1)[0] == SH_CARD


def test_more_than_4gb_is_asked_for_whole(fw):
    assert room(fw, 5 << 30, (4 << 30) // 4096) == (SH_SPACE, 1024 + 64)


def install(fw, card, net=None, size=5, blocks=1 << 24):
    net = net or Net(fw, {b'https://api': (0, 200, None), b'https://h': (0, 200, None)})
    card.files[JSON_PATH] = github('2.0', ('a.zip', size))
    table = apps(fw, b'me/foo')
    def statfs(path, buf, *_):
        words = C.cast(buf, C.POINTER(C.c_uint))
        words[1], words[7] = 4096, blocks
    fw.mock('fw_statfs', statfs)
    return fw.fn('netupdate__install', C.c_int, C.c_int)(0), fw.var('netupdate__sh', Sh), table


def installing(fw):
    card = Card(fw, {f'{STAGING}/foo.list'.encode(): row(5, '.foo/q2-foo'), f'{STAGING}/foo.files'.encode(): b'.foo/q2-foo\n',
                     f'{STAGING}/foo/.foo/q2-foo'.encode(): b''})  # as unzip (a mock here) leaves the binary
    return card


def test_a_whole_install(fw):
    card = installing(fw)
    r, sh, table = install(fw, card)
    assert r == SH_OK and sh.stage == 3 and table[0].latest == b'2.0'
    assert b'/mnt/mmc/.foo/q2-foo' in card.files and b'/mnt/mmc/.q2/store/apps/foo.files' in card.files
    assert card.of('rename')[-1] == (b'/mnt/mmc/.q2/store/apps/foo.tag.tmp', b'/mnt/mmc/.q2/store/apps/foo.tag')
    assert card.written[b'/mnt/mmc/.q2/store/apps/foo.tag.tmp'] == b'2.0'
    assert card.of('system')[-1] == (b'rm -rf ' + STAGING.encode(),)


def test_a_cancel_before_moving_leaves_the_app_alone(fw):
    card = installing(fw)
    fw.var('netupdate__sh', Sh).cancel = 1
    assert install(fw, card)[0] == SH_CANCELLED
    assert b'/mnt/mmc/.foo/q2-foo' not in card.files and not card.of('rename')


def test_no_release_stops_it(fw):
    card = installing(fw)
    net = Net(fw, {b'https://api': (0, 404, None)})
    assert install(fw, card, net)[0] == SH_MISSING and not card.of('system')


@pytest.mark.refusal('addon:nobinary')
def test_a_release_without_the_app_s_binary_is_refused_before_the_app_is_stopped(fw):
    """Its folder, a manifest and a q2-foo a level down, but no .foo/q2-foo: nothing is placed or tagged, and the app
    on the card is not asked to stop (addon_quit looks for its pid file first)."""
    staged = {f'{STAGING}/foo/.foo/{name}'.encode(): b'' for name in ('q2app', 'sub/q2-foo')}
    card = Card(fw, {f'{STAGING}/foo.list'.encode(): row(5, '.foo/q2app'), f'{STAGING}/foo.files'.encode(): b'.foo/q2app\n',
                     **staged})
    asked = []
    fw.mock('fw_access', lambda p, *_: asked.append(C.string_at(p)) or (0 if asked[-1] in card.files else -1))
    assert install(fw, card)[0] == SH_BAD
    assert b'/tmp/q2-foo' not in asked and not card.of('rename') and b'/mnt/mmc/.q2/store/apps/foo.tag' not in card.files


@pytest.mark.refusal('addon:traversal')
def test_a_bad_zip_changes_nothing(fw):
    card = Card(fw, {f'{STAGING}/foo.list'.encode(): row(5, '../x')})
    assert install(fw, card)[0] == SH_BAD
    assert b'/mnt/mmc/.foo/q2-foo' not in card.files


def test_no_room_for_the_zip(fw):
    card = installing(fw)
    r, sh, _ = install(fw, card, size=900 << 20, blocks=1)
    assert r == SH_SPACE and sh.need == 964 and not [e for e in card.log if e[0] == 'rename']


def test_a_failed_download_says_why(fw):
    card = installing(fw)
    net = Net(fw, {b'https://api': (0, 200, None), b'https://h': (7, 0, None)})
    assert install(fw, card, net)[0] == SH_NET
    net.replies[b'https://h'] = (0, 404, None)
    assert install(fw, card, net)[0] == SH_MISSING


def state(fw, latest=b'', i=0):
    fw.var('shelf_apps', ShelfApps)[i].latest = latest
    return fw.fn('netupdate__sh_state', C.c_int, C.c_int)(i)


def test_installed_with_a_tag(fw):
    apps(fw, b'me/foo')
    Card(fw, {b'/mnt/mmc/.q2/store/apps/foo.tag': b'2.0'})
    assert state(fw) == ST_INSTALLED and state(fw, b'2.0') == ST_INSTALLED
    assert state(fw, b'2.1') == ST_UPDATE


def test_a_locally_newer_language_pack_is_not_offered_an_update(fw):
    """中文版：语言包按数值比版本，只有仓库里的比卡上新才提示更新。本地先装未发布的 v5、仓库最新
    还是 v4 时不该提示更新（旧逻辑按 tag 是否相同判断，会反向提示装回 v4）。"""
    apps(fw, b'Zoezo01/q2-pod-zh')
    assert fw.var('shelf_apps', ShelfApps)[0].id == b'pod-zh'
    Card(fw, {b'/mnt/mmc/.q2/store/apps/pod-zh.tag': b'5'})
    assert state(fw) == ST_INSTALLED
    assert state(fw, b'4') == ST_INSTALLED
    assert state(fw, b'5') == ST_INSTALLED
    assert state(fw, b'6') == ST_UPDATE


def test_a_language_pack_update_compares_numbers_not_strings(fw):
    apps(fw, b'Zoezo01/q2-pod-zh')
    Card(fw, {b'/mnt/mmc/.q2/store/apps/pod-zh.tag': b'10'})
    assert state(fw, b'9') == ST_INSTALLED
    assert state(fw, b'11') == ST_UPDATE


def test_a_binary_without_a_tag_is_a_manual_install(fw):
    apps(fw, b'me/foo')
    Card(fw, {b'/mnt/mmc/.foo/q2-foo': b''})
    assert state(fw) == ST_UPDATE


def test_a_folder_where_the_binary_should_be_is_not_installed(fw):
    apps(fw, b'me/foo')
    Card(fw, {b'/mnt/mmc/.foo/q2-foo': b''})
    fw.mock('fw___xstat', lambda v, p, info, *_: C.cast(info, C.POINTER(C.c_uint)).__setitem__(5, 0o040755))
    assert state(fw) == ST_INSTALL


def test_nothing_on_the_card(fw):
    apps(fw, b'me/foo', b'x/q2-rockbox-themes')
    Card(fw)
    assert state(fw) == ST_INSTALL and state(fw, i=1) == ST_INSTALL  # the themes have no binary


def test_a_tag_file_too_long_is_held_to_its_buffer(fw):
    apps(fw, b'me/foo')
    Card(fw, {b'/mnt/mmc/.q2/store/apps/foo.tag': b'x' * 500})
    assert state(fw, b'x' * 31) == ST_UPDATE


def test_file_mode_is_its_type_bits(fw):
    mode = fw.fn('file_mode', C.c_uint, C.c_char_p)
    Card(fw, {b'/f': b''})
    assert mode(b'/f') == 0o100000 and mode(b'/missing') == 0


def app_rows(sh):
    """The rows' indexes as the tests count them: Check for Updates, then the apps', past Update All's while it
    shows (ROW_ALL, between them)."""
    return [r for r in range(sh.rows) if sh.map[r] != ROW_ALL]


class Page:
    """The App Store: its rows' text and toasts, with no thread run. Row 0 is Check for Updates, the apps under it
    (app_rows)."""
    def __init__(self, fw, *lines):
        self.fw, self.text, self.toasts, self.props = fw, {}, [], {}
        self.table = apps(fw, *lines)
        self.card = Card(fw)
        self.sh = fw.var('netupdate__sh', Sh)
        self.wifi, self.top, self.now = 1, 77, 3600
        fw.mock('get_wifisignal', lambda *_: self.wifi)
        fw.mock('window_create', lambda *_: 77)
        fw.mock('window_manager_get_top_window', lambda *_: self.top)
        fw.mock('fw_clock_gettime', lambda which, ts, *_: C.cast(ts, C.POINTER(C.c_long)).__setitem__(0, self.now))
        fw.mock('widget_get_child', lambda row, i, *_: row)
        fw.mock('list_item_create', lambda view, x, y, *_: 1000 + y)
        fw.mock('widget_set_text_utf8', lambda w, s, *_: self.text.__setitem__(w, C.string_at(s).decode()))
        fw.mock('widget_set_prop_int', lambda w, k, v, *_: self.props.__setitem__((w, C.string_at(k).decode()), C.c_int(v).value) or 0)
        fw.mock('widget_get_prop_int', lambda w, k, d, *_: self.props.get((w, C.string_at(k).decode()), d))
        fw.mock('navigator_to_with_context', lambda path, info, *_: self.toasts.append(C.string_at(info + 8).decode()))
        self.sh.page = 77
        fw.fn('netupdate__sh_rows', None)()

    def label(self, r):
        """Row r's state (app_store.c draws it at the row's end), or with none its second line."""
        r = app_rows(self.sh)[r]
        state = self.props.get((self.sh.row[r], '_state'), -1) if r else -1
        return STATES[state] if state >= 0 else self.text[self.sh.row[r]]

    def click(self, r=1):
        rows = app_rows(self.sh)
        self.fw.fn('netupdate__sh_click', C.c_int, C.c_void_p, C.c_void_p)(rows[r] if r < len(rows) else r, None)

    def all_label(self):
        """Update All's second line, None with no such row."""
        return next((self.text[self.sh.row[r]] for r in range(self.sh.rows) if self.sh.map[r] == ROW_ALL), None)

    def click_all(self):
        self.fw.fn('netupdate__sh_click', C.c_int, C.c_void_p, C.c_void_p)(list(self.sh.map).index(ROW_ALL), None)

    def checked(self, *latest, manual=0, result=SH_OK):
        """A check that found these latest tags, one an app, ended: sh_wait's toasts."""
        self.sh.next[:] = self.table[:SH_MAX]
        for i, tag in enumerate(latest):
            self.sh.next[i].latest = tag
        self.sh.n, self.sh.job, self.sh.manual, self.sh.result = self.fw.var('shelf_n', C.c_int).value, JOB_CHECK, manual, result
        self.fw.fn('netupdate__sh_wait', C.c_int, C.c_void_p)(None)
        return self.toasts


def test_rows_say_install_under_check_for_updates(fw):
    p = Page(fw, b'me/foo', b'me/bar')
    assert p.sh.rows == 3 and p.sh.map[0] == ROW_CHECK and p.label(0) == ''
    assert p.label(1) == 'Install' and p.label(2) == 'Install'


def test_a_press_installs_at_once(fw):
    p = Page(fw, b'me/foo')
    p.click()
    assert p.sh.job == JOB_INSTALL and p.sh.app == 0 and p.sh.running == 1 and p.label(1) == 'Checking…'


def test_a_press_without_wifi_says_so(fw):
    p = Page(fw, b'me/foo')
    p.wifi = 0
    p.click()
    assert p.sh.job == 0 and p.toasts == ['Connect to Wi-Fi first']


def test_rockbox_installs_on_one_press_as_any_app(fw):
    p = Page(fw, b'x/q2-rockbox')
    p.click()
    assert p.sh.job == JOB_INSTALL


def test_an_installed_app_is_removed_on_a_second_press(fw):
    p = Page(fw, b'me/foo')
    p.card.files[b'/mnt/mmc/.q2/store/apps/foo.tag'] = b'1.0'
    p.click()
    assert p.sh.armed == 2 and p.label(1) == 'Press again to delete app and data'
    p.click()
    assert p.sh.job == JOB_REMOVE and p.sh.stage == 4


def test_a_press_on_the_running_install_cancels_it_until_it_moves(fw):
    p = Page(fw, b'me/foo', b'me/bar')
    p.click(1)
    p.click(0)  # Check for Updates waits for it
    assert p.toasts == ['Wait for the one in progress'] and p.sh.cancel == 0
    p.click(1)
    assert p.sh.cancel == 1 and p.label(1) == 'Cancelling…'
    p.sh.cancel, p.sh.stage = 0, 3
    p.click(1)
    assert p.sh.cancel == 0


def test_download_progress_on_the_row(fw):
    p = Page(fw, b'me/foo')
    p.click()
    p.sh.stage, p.sh.percent = 1, 42
    fw.fn('netupdate__sh_refresh', None)()
    assert p.label(1) == 'Downloading 42%'


def test_with_no_list_check_for_updates_loads_it(fw):
    p = Page(fw)
    assert p.sh.rows == 1 and p.sh.map[0] == ROW_CHECK and p.label(0) == 'Connect to Wi-Fi to load the list'
    p.click(0)
    assert p.sh.job == JOB_CHECK and p.sh.app == 0 and p.sh.manual == 1 and p.label(0) == 'Checking…'


def test_check_for_updates_checks_inside_the_ten_minutes(fw):
    p = Page(fw, b'me/foo')
    p.sh.checked = (p.now - 120) * 1000
    p.click(0)
    assert p.sh.job == JOB_CHECK and p.sh.manual == 1 and not p.toasts


def test_check_for_updates_within_a_minute_says_the_last_count_again(fw):
    p = Page(fw, b'me/foo')
    p.card.files[b'/mnt/mmc/.q2/store/apps/foo.tag'] = b'1.0'
    p.table[0].latest = b'2.0'
    p.sh.checked = (p.now - 30) * 1000
    p.click(0)
    assert p.sh.job == 0 and p.toasts == ['1 app can be updated']
    p.table[0].latest = b'1.0'
    p.click(0)
    assert p.sh.job == 0 and p.toasts[-1] == 'All apps are up to date'


def test_check_for_updates_while_checking_or_busy(fw):
    p = Page(fw, b'me/foo')
    p.sh.job = JOB_CHECK
    p.click(0)
    assert p.sh.cancel == 0 and p.sh.manual == 1 and not p.toasts  # checking already: its end answers
    p.sh.job = JOB_INSTALL
    p.click(0)
    assert p.toasts == ['Wait for the one in progress']
    p.sh.job, p.wifi = 0, 0
    p.click(0)
    assert p.sh.job == 0 and p.toasts[-1] == 'Connect to Wi-Fi first'


def test_netupdate_busy_is_1_through_each_kind_of_job_and_a_network_update_and_0_after(fw):
    """netupdate_busy, which Smart Wi-Fi asks before it lets the radio go: 1 through an install, a remove and a
    check, and while Network Update's state is running; 0 once each has ended and in its every other state."""
    p, busy = Page(fw, b'me/a', b'me/b'), fw.fn('netupdate_busy', C.c_int)
    p.card.files[b'/mnt/mmc/.q2/store/apps/b.tag'] = b'1.0'
    for job, start in ((JOB_INSTALL, lambda: p.click(1)), (JOB_REMOVE, lambda: (p.click(2), p.click(2)))):
        assert busy() == 0
        start()
        assert p.sh.job == job and busy() == 1
        install_ends(p)
        assert p.sh.job == 0
    p.click(0)
    assert p.sh.job == JOB_CHECK and busy() == 1
    p.sh.running = 0  # its worker has returned
    p.checked()
    assert p.sh.job == 0 and busy() == 0
    nu = fw.var('netupdate__nu', Nu)
    for state in range(NU_BAD + 1):
        nu.state = state
        assert busy() == (state == NU_RUNNING)


def test_a_check_says_how_many_rows_offer_update(fw):
    p = Page(fw, b'me/a', b'me/b', b'me/c', b'me/d')
    for app in b'abc':
        p.card.files[b'/mnt/mmc/.q2/store/apps/%c.tag' % app] = b'1.0'
    p.card.files[b'/mnt/mmc/.d/q2-d'] = b''  # a manual install: its row says Update, so it counts
    assert p.checked(b'2.0', b'2.0', b'2.0') == ['4 apps can be updated']
    assert p.label(4) == 'Update'
    p.toasts.clear()
    assert p.checked(b'2.0', b'1.0', b'1.0') == ['2 apps can be updated']


def test_none_to_update_is_said_only_after_check_for_updates(fw):
    p = Page(fw, b'me/foo')
    assert p.checked() == []
    assert p.checked(manual=1) == ['All apps are up to date']


def test_a_failed_check_is_said_only_after_check_for_updates(fw):
    p = Page(fw, b'me/foo')
    assert p.checked(result=SH_BUSY) == []
    assert p.checked(result=SH_BUSY, manual=1) == ['GitHub is busy, try later']
    p.toasts.clear()
    assert p.checked(result=SH_NET, manual=1) == ["Can't reach GitHub"]
    p.card.files[b'/mnt/mmc/.q2/store/apps/foo.tag'] = b'1.0'
    p.toasts.clear()
    assert p.checked(b'2.0', result=SH_BUSY, manual=1) == ['1 app can be updated']  # what it found first


def test_no_toast_when_the_page_is_left_covered_or_the_check_stopped(fw):
    p = Page(fw, b'me/foo')
    p.top = 99
    assert p.checked(manual=1) == []
    p.top, p.sh.cancel = 77, 1
    assert p.checked(manual=1) == []
    p.sh.cancel = 0
    p.fw.fn('netupdate__sh_closed', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert p.checked(manual=1) == []


def test_an_app_pressed_while_another_installs_waits_and_a_second_press_takes_it_out(fw):
    p = Page(fw, b'me/bar', b'me/baz', b'me/foo')
    p.click(1)
    p.click(2)
    p.click(3)
    assert p.toasts == [] and list(p.sh.wait)[:p.sh.waiting] == [1, 2] and p.label(2) == p.label(3) == 'Waiting…'
    p.click(2)  # waiting no more
    assert list(p.sh.wait)[:p.sh.waiting] == [2] and p.label(2) == 'Install' and p.sh.job == JOB_INSTALL


def waiting(p):
    return list(p.sh.wait)[:p.sh.waiting]


def install_ends(p, result=SH_OK):
    """The running install's worker has returned result: sh_wait's end of the job, no thread run."""
    p.sh.running, p.sh.result = 0, result
    p.fw.fn('netupdate__sh_wait', C.c_int, C.c_void_p)(None)


@pytest.mark.parametrize('row', [-1, ROW_CHECK, ROW_ALL])
def test_an_install_cannot_count_a_missing_app_or_an_action_as_a_success(fw, row):
    p = Page(fw, b'me/a')
    p.click(1)
    p.sh.app = row
    install_ends(p)
    assert p.toasts == ['The download is not a usable app'] and not p.sh.job


@pytest.mark.parametrize('out, left', [(2, [2, 3]), (3, [1, 3]), (4, [1, 2])])
def test_a_waiting_app_pressed_again_leaves_the_rest_waiting_in_their_order(fw, out, left):
    """Pressed again, an app stops waiting (docs/internals.md, The queue): from the queue's front, middle or end alike,
    the others keep their places."""
    p = Page(fw, b'me/a', b'me/b', b'me/c', b'me/d')
    for r in range(1, 5):
        p.click(r)  # a installs; b, c and d wait
    assert waiting(p) == [1, 2, 3]
    p.click(out)
    assert waiting(p) == left
    assert [p.label(r) for r in range(2, 5)] == ['Install' if r == out else 'Waiting…' for r in range(2, 5)]


def test_update_all_during_an_update_queues_each_other_update_once_after_those_waiting(fw):
    """Update All while an update installs and another app waits (docs/internals.md, Update All): each other app on either
    tab whose row offers Update joins the queue once, in the list's order, after the one waiting (docs/internals.md,
    Update All, for the order, after-those-waiting and once-only); not the one installing (`sh_all` in
    patch/netupdate.c), nor one up to date or offering Install. Pressed again, it adds nothing."""
    p = Page(fw, b'me/a', b'me/b', b'me/c', b'me/e', b'me/f', b'[Games]', b'me/d')
    for app in b'abcde':
        p.card.files[b'/mnt/mmc/.q2/store/apps/%c.tag' % app] = b'1.0'
    assert p.checked(b'2.0', b'2.0', b'2.0', b'1.0', b'', b'2.0') == ['4 apps can be updated']  # d is the Games tab's
    p.click(1)  # a's update
    p.click(2)  # b waits
    assert p.sh.app == 0 and waiting(p) == [1]
    p.click_all()
    assert p.sh.job == JOB_INSTALL and p.sh.app == 0 and waiting(p) == [1, 2, 5]
    assert [p.label(r) for r in range(2, 6)] == ['Waiting…', 'Waiting…', 'Installed', 'Install']
    p.click_all()
    assert waiting(p) == [1, 2, 5]


@pytest.mark.parametrize('result, toast, goes_on', [(SH_OK, None, True), (SH_MISSING, 'No update for this build', True),
                                             (SH_BAD, 'The download is not a usable app', True), (SH_NET, "Can't reach GitHub", False),
                                             (SH_BUSY, 'GitHub is busy, try later', False)])
def test_when_an_install_ends_the_first_app_waiting_starts_unless_github_cant_be_reached_whatever_else_it_ends_in(fw, result, toast, goes_on):
    """docs/internals.md, The queue: when a job ends the first app waiting starts; "Can't reach GitHub" or "GitHub is
    busy" empties the queue, as the apps waiting would fail the same. (A cancel's end: test_e2e_network.py's
    test_a_second_press_cancels_an_install_and_another_app_waits.)"""
    p = Page(fw, b'me/a', b'me/b', b'me/c')
    for r in range(1, 4):
        p.click(r)  # a installs; b and c wait
    install_ends(p, result)
    assert toast is None or toast in p.toasts
    if goes_on:
        assert p.sh.job == JOB_INSTALL and p.sh.app == 1 and waiting(p) == [2] and p.label(3) == 'Waiting…'
    else:
        assert p.sh.job == 0 and waiting(p) == [] and [p.label(r) for r in (2, 3)] == ['Install', 'Install']


@pytest.mark.parametrize('end', ['usb storage', 'restart', 'power-off', 'firmware update', 'takeover'])
def test_the_apps_waiting_go_with_the_install_that_a_clean_end_or_usb_storage_stops(fw, end):
    """Each would start in its turn with the card gone to the computer, its free space 0, or behind the update's
    dialog."""
    p = Page(fw, b'me/a', b'me/b', b'me/c', b'me/d')
    for r in range(1, 4):
        p.click(r)  # a installs; b and c wait
    p.sh.queued = 1  # d, which an install before needs
    assert waiting(p) == [1, 2]
    def stops(*_):
        p.sh.running = 0
    fw.mock('fw_usleep', stops)
    hook, args, last = ENDS[end]
    fw.mock(last, lambda *_: 0)
    fw.fn(hook, C.c_int, *[C.c_void_p] * len(args))(*args)
    assert p.sh.cancel == 1 and waiting(p) == [] and p.sh.queued == 0
    install_ends(p, SH_CANCELLED)
    assert p.sh.job == 0 and [p.label(r) for r in (1, 2, 3, 4)] == ['Install'] * 4
    assert p.toasts == ['Download cancelled']
    p.click(2)  # and a press after it installs as ever
    assert p.sh.job == JOB_INSTALL and p.sh.app == 1


def test_an_app_installed_while_it_waited_is_skipped_at_its_turn(fw):
    """The first app waiting that still offers Install or Update starts (docs/internals.md, The queue): one installed
    meanwhile, as an app the install before it needs can be, is skipped rather than installed again."""
    p = Page(fw, b'me/a', b'me/b', b'me/c')
    for r in range(1, 4):
        p.click(r)  # a installs; b and c wait
    p.card.files[b'/mnt/mmc/.q2/store/apps/b.tag'] = b'1.0'  # b installed meanwhile
    install_ends(p)
    assert p.sh.job == JOB_INSTALL and p.sh.app == 2 and waiting(p) == []
    assert [p.label(r) for r in (2, 3)] == ['Installed', 'Checking…']


def test_an_installed_app_s_row_pressed_while_a_job_runs_is_told_to_wait_and_queues_nothing(fw):
    """The queue (docs/internals.md): only an Install or Update waits its turn. An installed app's press is Remove's,
    which still says "Wait for the one in progress" while a job runs."""
    p = Page(fw, b'me/a', b'me/b')
    p.card.files[b'/mnt/mmc/.q2/store/apps/b.tag'] = b'1.0'
    p.click(1)
    p.click(2)
    assert p.toasts == ['Wait for the one in progress'] and waiting(p) == [] and p.label(2) == 'Installed'


def test_a_job_that_can_t_start_at_its_turn_takes_the_rest_of_the_queue_with_it(fw):
    """sh_next: with no thread to be had for the first app waiting, the apps after it stop waiting too, told once:
    no row is left saying Waiting… for a turn that will not come."""
    p = Page(fw, b'me/a', b'me/b', b'me/c')
    for r in range(1, 4):
        p.click(r)  # a installs; b and c wait
    fw.mock('fw_pthread_create', lambda *_: 11)  # EAGAIN
    install_ends(p)
    assert p.sh.job == 0 and waiting(p) == [] and p.toasts.count("Can't start the download") == 1
    assert [p.label(r) for r in (2, 3)] == ['Install', 'Install']


def test_a_check_begun_during_an_install_s_toast_ends_the_queue_its_new_list_would_mix_up(fw):
    """The apps waiting are kept by their places in the list, which the check replaces: none starts, or another app than the
    one pressed would be installed."""
    p = Page(fw, b'me/a', b'me/b', b'me/c')
    p.click(1)
    p.click(2)
    assert waiting(p) == [1]

    def toast(path, info, *_):
        p.toasts.append(C.string_at(info + 8).decode())
        if len(p.toasts) == 1:
            p.click(0)  # Check for Updates, in the toast's own loop
    fw.mock('navigator_to_with_context', toast)
    install_ends(p)
    assert p.sh.job == JOB_CHECK and waiting(p) == [1]  # b waits behind the check
    p.sh.next[:] = p.table[:SH_MAX]
    p.sh.next[1], p.sh.next[2] = p.table[2], p.table[1]  # GitHub's list has c before b now
    p.sh.n, p.sh.running, p.sh.result = 3, 0, SH_OK
    fw.fn('netupdate__sh_wait', C.c_int, C.c_void_p)(None)
    assert p.table[1].id == b'c' and waiting(p) == [] and p.sh.job == 0


def test_the_page_closed_during_a_check_is_not_touched_at_its_end(fw):
    view = block(fw, size=0x200)
    fw.mock('scroll_view_create', lambda *_: view)
    s = Store(fw, Disk(fw))
    s.net = store_net(fw)
    assert s.sh.view == view and s.sh.job == JOB_CHECK
    s.close()
    asked = []
    fw.mock('widget_get_prop_int', lambda w, k, d, *_: asked.append(w) or d)
    assert s.run() == 0 and view not in asked and not s.sh.view


def test_the_next_check_isnt_check_for_updates_unless_pressed_again(fw):
    p = Page(fw, b'me/foo')
    p.click(0)
    p.sh.running = 0
    assert p.checked(manual=p.sh.manual) == ['All apps are up to date']
    p.fw.fn('netupdate__sh_start', None, C.c_int, C.c_int)(JOB_CHECK, 0)  # the opening check
    assert p.sh.manual == 0


def test_rockbox_themes_show_only_with_rockbox(fw):
    p = Page(fw, b'x/q2-rockbox', b'x/q2-rockbox-themes')
    assert p.sh.rows == 2
    p.card.files[b'/mnt/mmc/.rockbox/rockbox'] = b''
    fw.fn('netupdate__sh_rows', None)()
    assert p.sh.rows == 4 and p.sh.map[1] == ROW_ALL  # Rockbox put there by hand offers Update: Update All shows too


def test_a_press_while_checking_stops_the_check(fw):
    p = Page(fw, b'me/foo')
    p.sh.job = JOB_CHECK
    p.click(1)
    assert p.sh.cancel == 1 and p.toasts == ['Stopped checking for updates']


def test_the_language_pack_waits_for_a_job_running(fw):
    p = Page(fw, b'me/foo')
    p.sh.job = JOB_INSTALL
    assert fw.fn('shelf_languages', C.c_char_p, C.c_int, C.c_void_p)(1, block(fw, size=96)) is None
    assert p.sh.job == JOB_INSTALL and p.toasts == ['Wait for the one in progress']


def check(fw):
    return fw.fn('netupdate__check', C.c_int)()


def redirect(tag):
    """github.com's releases/latest answer: the latest release's tag in the redirect, as a check reads it."""
    return (0, 302, b'https://github.com/me/x/releases/tag/' + tag)


def installed_tags(*ids):
    return {b'/mnt/mmc/.q2/store/apps/%s.tag' % app: b'0.9' for app in ids}


def test_the_check_takes_a_fresh_list_and_only_the_releases_with_installed_tags(fw):
    card = Card(fw, {**installed_tags(b'bar', b'mine'), CUSTOM: b'you/q2-mine Mine\n',
                     b'/mnt/mmc/.foo/q2-foo': b'manual', b'/mnt/mmc/.q2/store/apps/empty.tag': b''})
    net = Net(fw, {ICONS_URL: (0, 404, None), b'https://raw': (0, 200, None), b'https://github.com/': redirect(b'1.0')})
    card.files[JSON_PATH] = b'me/foo Foo\nme/empty\nme/fresh\n[Games]\nme/bar\n'
    sh = fw.var('netupdate__sh', Sh)
    fw.mock('fw_fopen', fw_fopen_list(card))
    assert check(fw) == 1
    assert [(a.id, a.latest) for a in sh.next[:sh.n]] == [
        (b'foo', b''), (b'empty', b''), (b'fresh', b''), (b'bar', b'1.0'), (b'mine', b'1.0')]
    assert net.urls == [LIST_URL, THEMES_URL, b'https://github.com/me/bar/releases/latest',
                        b'https://github.com/you/q2-mine/releases/latest', ICONS_URL + b'.list']
    assert b'/mnt/mmc/.q2/store/sources.list' in [c[1] for c in card.of('rename')]
    assert card.written[b'/mnt/mmc/.q2/store/sources.list.tmp'] == b'me/foo Foo\nme/empty empty\nme/fresh fresh\n[Games]\nme/bar bar\n'


def curl_calls(fw):
    """libcurl's calls so far, in order: their names, and (name, arguments) pairs."""
    curl = [(n, a) for n, a in fw.calls() if n.startswith('fw_curl_easy_')]
    return [n for n, _ in curl], curl


def test_a_checks_requests_share_one_handle_each_setting_its_url(fw):
    """The apps' requests in a check go on one libcurl handle, so GitHub's connection and TLS session go on to the
    next: each sets its URL again and stays header-only, and the check cleans the handle up at its end."""
    card = Card(fw, installed_tags(b'foo', b'bar', b'baz'))
    net = Net(fw, {ICONS_URL: (0, 404, None), b'https://raw': (0, 200, None), b'https://github.com/': redirect(b'1.0')})
    card.files[JSON_PATH] = b'me/foo Foo\nme/bar\nme/baz\n'
    fw.mock('fw_fopen', fw_fopen_list(card))
    assert check(fw) == 1
    names, curl = curl_calls(fw)
    performs = [k for k, n in enumerate(names) if n == 'fw_curl_easy_perform']
    assert len(performs) == 6 and names.count('fw_curl_easy_init') == 4  # three lists and one handle for all the apps
    for since, at in zip(performs[1:], performs[2:-1]):  # each app's request: its own URL, headers only
        opts = {a[1] for n, a in curl[since:at] if n == 'fw_curl_easy_setopt'}
        assert {10002, 44} <= opts and not opts & {20011, 52}  # no write callback or redirect
    assert net.urls[2:-1] == [b'https://github.com/me/%s/releases/latest' % r for r in (b'foo', b'bar', b'baz')]
    assert names.count('fw_curl_easy_cleanup') == 4 and names[-1] == 'fw_curl_easy_cleanup'


def test_a_stopped_check_cleans_up_its_handle(fw):
    card = Card(fw, installed_tags(b'foo', b'bar'))
    sh = fw.var('netupdate__sh', Sh)
    net = Net(fw, {b'https://raw': (0, 200, None), b'https://github.com/': redirect(b'1.0')})
    card.files[JSON_PATH] = b'me/foo Foo\nme/bar\n'
    fw.mock('fw_fopen', fw_fopen_list(card))

    def info(c, what, out, *_):  # Net's, and a press during the first app's request
        if what == 0x200002:
            C.cast(out, C.POINTER(C.c_long))[0] = net.code
            sh.cancel = net.urls[-1].endswith(b'/foo/releases/latest')
        elif what == 0x10001f:
            C.cast(out, C.POINTER(C.c_void_p))[0] = C.addressof(net.location) if net.location else 0
        return 0
    fw.mock('fw_curl_easy_getinfo', info)
    check(fw)
    names, _ = curl_calls(fw)
    assert net.urls[2:] == [b'https://github.com/me/foo/releases/latest'] and names.count('fw_curl_easy_init') == 3
    assert names.count('fw_curl_easy_cleanup') == 3 and names[-1] == 'fw_curl_easy_cleanup'


def test_a_check_stopped_after_two_unanswered_apps_cleans_up_its_handle(fw):
    """SH_LOST ends the loop with the apps' handle still kept: it is cleaned up there too, after the second app."""
    six(fw)
    net = Net(fw, {b'https://': (28, 0, None)})
    assert check(fw) == 0 and asked(net) == [b'app0', b'app1']
    names, _ = curl_calls(fw)
    assert names.count('fw_curl_easy_init') == 2 and names.count('fw_curl_easy_cleanup') == 2
    assert names[-1] == 'fw_curl_easy_cleanup'


def test_a_press_ends_the_kept_handles_next_request_at_once(fw):
    """The second app's request goes on the first's handle and still reads sh.cancel at curl's progress calls, so a
    press ends it at once; the handle is cleaned up as the check ends."""
    Card(fw, installed_tags(b'foo', b'bar', b'baz'))
    apps(fw, b'me/foo', b'me/bar', b'me/baz')
    sh = fw.var('netupdate__sh', Sh)
    hung = Hung(fw, hang=(b'https://github.com/',))
    hung.press = lambda k: k == 1 and hung.urls[-1].endswith(b'/bar/releases/latest') and setattr(sh, 'cancel', 1)
    assert check(fw) == 0
    assert asked(hung) == [b'foo', b'bar'] and hung.calls == list(range(30)) + [0, 1]
    names, _ = curl_calls(fw)
    assert names.count('fw_curl_easy_init') == 2 and names.count('fw_curl_easy_cleanup') == 2
    assert names[-1] == 'fw_curl_easy_cleanup'


def fw_fopen_list(card):
    """The first read of the temp file is the list; the rest are releases."""
    release_json = github('1.0', ('a.zip', 5))
    reads = [0]
    def fopen(path, mode, *_):
        name, how = C.string_at(path), C.string_at(mode)
        if name == JSON_PATH and b'r' in how:
            reads[0] += 1
            if reads[0] > 1:
                card.files[JSON_PATH] = release_json
        if b'r' in how and name not in card.files:
            return 0
        f = len(card.names) + 1
        card.names[f], card.at[f] = name, 0
        if b'w' in how:
            card.written[name] = b''
        return f
    return fopen


def test_a_check_keeps_why_a_release_failed_but_not_a_missing_one(fw):
    card = Card(fw, installed_tags(b'foo', b'bar'))
    apps(fw, b'me/foo', b'me/bar')
    sh = fw.var('netupdate__sh', Sh)
    net = Net(fw, {b'https://raw': (7, 0, None), b'https://github.com/me/foo': (0, 404, None),
                   b'https://github.com': (0, 429, None)})
    assert check(fw) == 0 and sh.result == SH_BUSY
    sh.result = SH_OK
    net.replies = {b'https://raw': (7, 0, None), b'https://github.com': (6, 0, None)}
    assert check(fw) == 0 and sh.result == SH_NET
    sh.result = SH_OK
    net.replies = {b'https://raw': (7, 0, None), b'https://github.com': (0, 302, b'https://github.com/me/foo/releases')}
    assert check(fw) == 1 and sh.result == SH_OK  # no release yet: checked, the minute's gap holds


def six(fw):
    """The page's list: six apps, me/app0 to me/app5."""
    ids = [b'app%d' % i for i in range(6)]
    Card(fw, installed_tags(*ids))
    return apps(fw, *[b'me/' + app for app in ids])


def asked(net):
    return [u.split(b'/')[4] for u in net.urls if u.startswith(b'https://github.com/')]


def test_a_check_that_cant_reach_github_stops_after_two_apps(fw):
    """Two apps in a row whose request gets no answer at all (here each waits out its connect timeout) end the check:
    on a network that drops packets every request would wait its 15 s, so the apps after them aren't asked."""
    six(fw)
    sh = fw.var('netupdate__sh', Sh)
    net = Net(fw, {b'https://': (28, 0, None)})  # CURLE_OPERATION_TIMEDOUT: no answer
    assert check(fw) == 0 and sh.result == SH_NET
    assert asked(net) == [b'app0', b'app1']


def test_an_answer_of_any_kind_keeps_a_check_going(fw):
    """Only no answer twice in a row stops a check: a 404, a repo with no release, GitHub's 429 or one lost request
    between answers says GitHub is there, so every app is still asked and the one with a release gets it."""
    six(fw)
    sh = fw.var('netupdate__sh', Sh)
    net = Net(fw, {b'https://raw': (7, 0, None), b'https://github.com/me/app0': (28, 0, None),
                   b'https://github.com/me/app1': (0, 404, None), b'https://github.com/me/app2': (7, 0, None),
                   b'https://github.com/me/app3': (0, 429, None), b'https://github.com/me/app4': (6, 0, None),
                   b'https://github.com/me/app5': redirect(b'1.0')})
    assert check(fw) == 0 and sh.result == SH_NET  # the first failure is still the one said
    assert asked(net) == [b'app%d' % i for i in range(6)] and sh.next[5].latest == b'1.0'


def test_apps_after_the_stop_keep_their_update_when_the_list_is_out_of_reach_too(fw):
    """The usual outage takes the list's host too, so the check runs on the page's own list: an app it stops
    before asking keeps the release the page knew, and its row still says UPDATE."""
    table = six(fw)
    table[4].latest = b'2.0'
    sh = fw.var('netupdate__sh', Sh)
    net = Net(fw, {b'https://': (28, 0, None)})
    check(fw)
    assert asked(net) == [b'app0', b'app1'] and sh.n == 6 and sh.next[4].latest == b'2.0'


def test_no_list_anywhere_is_a_failed_check(fw):
    Card(fw)
    fw.var('shelf_n', C.c_int).value = 0
    sh = fw.var('netupdate__sh', Sh)
    Net(fw, {b'https://raw': (7, 0, None)})
    assert check(fw) == 0 and sh.result == SH_NET and sh.n == 0


def test_a_bad_list_never_replaces_the_one_there(fw):
    card = Card(fw)
    apps(fw, b'me/kept')
    Net(fw, {b'https://raw': (0, 200, None), b'https://github.com/': redirect(b'1.0')})
    card.files[JSON_PATH] = b'# nothing\n'
    sh = fw.var('netupdate__sh', Sh)
    check(fw)
    assert sh.n == 1 and sh.next[0].id == b'kept' and b'/mnt/mmc/.q2/store/sources.list.tmp' not in card.written


def test_an_app_dropped_from_the_list_but_installed_stays_removable(fw):
    card = Card(fw, {b'/mnt/mmc/.q2/store/apps/old.tag': b'1'})
    apps(fw, b'me/old', b'me/gone')
    Net(fw, {b'https://raw': (0, 200, None), b'https://github.com/': redirect(b'1.0')})
    fw.mock('fw_fopen', fw_fopen_list(card))
    card.files[JSON_PATH] = b'me/new\n'
    sh = fw.var('netupdate__sh', Sh)
    check(fw)
    assert [sh.next[i].id for i in range(sh.n)] == [b'new', b'old']


def test_a_dropped_app_gets_no_release_and_stays_dropped_on_the_card(fw):
    """Dropping an app from the list is what stops a taken-over repo's releases (GHSA-8wpr-pmqx-538x): its release is
    never asked, an earlier check's tag is let go, and the card's list marks it "-" so a later offline page knows."""
    card = Card(fw, {b'/mnt/mmc/.q2/store/apps/old.tag': b'1'})
    table = apps(fw, b'me/old')
    table[0].latest = b'2.0'
    net = Net(fw, {b'https://raw': (0, 200, None), b'https://github.com/': redirect(b'1.0')})
    fw.mock('fw_fopen', fw_fopen_list(card))
    card.files[JSON_PATH] = b'me/new\n'
    sh = fw.var('netupdate__sh', Sh)
    check(fw)
    assert sh.next[1].dropped == b'\x01' and sh.next[1].latest == b''
    assert not [u for u in net.urls if b'/me/old/' in u]
    assert card.written[b'/mnt/mmc/.q2/store/sources.list.tmp'] == b'me/new new\n-me/old old\n'
    reloaded = apps(fw, b'me/new new', b'-me/old old')
    assert [(a.id, a.dropped) for a in reloaded[:2]] == [(b'new', b'\x00'), (b'old', b'\x01')]
    net.urls.clear()
    assert check(fw) == 0 and net.urls == [LIST_URL]  # the list failed, the mark held


def test_a_dropped_app_never_installs_and_shows_only_while_installed(fw):
    card = installing(fw)
    net = Net(fw, {b'https://api': (0, 200, None), b'https://h': (0, 200, None)})
    apps(fw, b'-me/foo')
    assert fw.fn('netupdate__install', C.c_int, C.c_int)(0) == SH_MISSING and not net.urls
    p = Page(fw, b'me/bar', b'-me/foo')
    assert p.sh.rows == 2  # Check for Updates and bar: foo isn't installed
    p.card.files[b'/mnt/mmc/.q2/store/apps/foo.tag'] = b'1.0'
    fw.fn('netupdate__sh_rows', None)()
    assert p.sh.rows == 3 and p.label(2) == 'Installed'


def test_a_full_list_keeps_the_cards_list_inside_its_buffer(fw):
    card = Card(fw)
    Net(fw, {b'https://raw': (0, 200, None), b'https://github.com/': redirect(b'1.0')})
    lines = b''.join(b'%s/%s%03d %s\n' % (b'o' * 39, b'a' * 12, i, b'n' * 31) for i in range(SH_LIST_MAX))
    card.files[JSON_PATH] = lines
    fw.mock('fw_fopen', fw_fopen_list(card))
    check(fw)
    assert card.written[b'/mnt/mmc/.q2/store/sources.list.tmp'] == lines


def test_the_page_opens_on_the_cards_last_list(fw):
    card = Card(fw, {b'/mnt/mmc/.q2/store/sources.list': b'me/foo Foo\n'})
    fw.mock('window_create', lambda *_: 77)
    fw.mock('get_wifisignal', lambda *_: 0)
    fw.fn('shelf_open', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert fw.var('shelf_n', C.c_int).value == 1 and fw.var('shelf_apps', ShelfApps)[0].id == b'foo'


def test_the_page_opens_with_wifi_and_checks(fw):
    Card(fw)
    fw.mock('window_create', lambda *_: 77)
    fw.mock('get_wifisignal', lambda *_: 1)
    fw.fn('shelf_open', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert fw.var('netupdate__sh', Sh).job == JOB_CHECK


def test_a_hostile_list_on_the_card_opens_the_page_safely(fw):
    for raw in hostile(34, [b'me/foo Foo\nme/q2-bar\n'], 300, b'/ \n\xff'):
        fw.var('shelf_n', C.c_int).value = 0
        fw.var('netupdate__sh', Sh).page = None
        Card(fw, {b'/mnt/mmc/.q2/store/sources.list': raw})
        fw.mock('window_create', lambda *_: 77)
        fw.mock('get_wifisignal', lambda *_: 0)
        fw.fn('shelf_open', C.c_int, C.c_void_p, C.c_void_p)(None, None)


# End to end: a press to the toast, the card's files after.

EVT_CLICK, EVT_DESTROY = O['EVT_CLICK'], O['EVT_DESTROY']
RET_REPEAT = 8
SOURCES = b'/mnt/mmc/.q2/store/sources.list'
MOUNTS = b'/proc/mounts'


class Disk(Card):
    """Card, with what a whole job needs: a file written whole at its fclose, folders that open (the card's root, for
    its fsync), list (addon.c's scan) and rename with their files (a theme's into place), each fsync logged by its
    file's name, and busybox's commands run on the files: unzip's listing and unpacking of the downloaded zip (fnmatch
    without FNM_PATHNAME, as busybox's), find and rm -rf. The rest (kill, sync) is only logged."""
    def __init__(self, fw, files=None):
        super().__init__(fw, files)
        self.writing, self.listing, self.unpack_fails = set(), {}, 0
        self.system = self.shell
        fw.mock('fw_rename', self.rename)
        fw.mock('fw_fopen', self.fopen)
        fw.mock('fw_fclose', self.fclose)
        fw.mock('fw_fileno', lambda f, *_: f + 100)
        fw.mock('fw_fsync', lambda fd, *_: self.log.append(('fsync', self.names[fd - 100])))
        fw.mock('fw_opendir', self.opendir)
        fw.mock('fw_readdir', self.readdir)

    def folder(self, name):
        return any(f.startswith(name + b'/') for f in self.files)

    def rename(self, a, b, *_):
        """Card's, and a folder's files with it."""
        a, b = C.string_at(a), C.string_at(b)
        self.log.append(('rename', a, b))
        if self.folder(a):
            for f in [f for f in self.files if f.startswith(a + b'/')]:
                self.files[b + f[len(a):]] = self.files.pop(f)
            return 0
        if a not in self.files:  # ENOENT
            return -1
        self.files[b] = self.files.pop(a)
        return 0

    def fopen(self, path, mode, *_):
        name, how = C.string_at(path), C.string_at(mode)
        if how[:1] not in (b'r', b'w', b'a'):  # as Card's
            return 0
        if b'r' in how and name not in self.files and not self.folder(name):
            return 0
        f = len(self.names) + 1
        self.names[f], self.at[f] = name, 0
        if b'w' in how or b'a' in how:
            self.written[name] = b'' if b'w' in how else self.files.get(name, b'')
            self.writing.add(f)
        return f

    def fclose(self, f, *_):
        if f in self.writing:
            self.writing.discard(f)
            self.files[self.names[f]] = self.written[self.names[f]]
        return 0

    def opendir(self, path, *_):
        base = C.string_at(path) + b'/'
        names = sorted({f[len(base):].split(b'/')[0] for f in self.files if f.startswith(base)})
        self.listing[len(self.listing) + 0x3000] = iter([(n, 4 if self.folder(base + n) else 8) for n in names])
        return len(self.listing) + 0x2fff

    def readdir(self, d, *_):
        for name, kind in self.listing[d]:
            self.entry = Dirent(0, 0, 0, kind, name)
            return C.addressof(self.entry)
        return 0

    def shell(self, cmd):
        line = cmd.decode()
        if line.startswith('busybox unzip '):
            return self.unzip(shlex.split(line[len('busybox unzip '):]))
        found = re.fullmatch(r'cd (\S+) && find (\S+) -type f > (\S+)', line)
        if found:
            top, folder, out = (g.encode() for g in found.groups())
            names = sorted(f[len(top) + 1:] for f in self.files if f.startswith(top + b'/' + folder + b'/'))
            self.files[out] = b''.join(n + b'\n' for n in names)
        elif line.startswith('rm -rf '):
            for path in shlex.split(line[len('rm -rf '):]):
                for f in [f for f in self.files if f == path.encode() or f.startswith(path.encode() + b'/')]:
                    del self.files[f]
        return 0

    def unzip(self, args):
        out = args[args.index('>') + 1].encode() if '>' in args else None
        args = args[:args.index('>')] if out else args
        part = next(a for a in args if a.endswith('.part'))
        patterns = args[args.index(part) + 1:]
        want, skip = patterns[:patterns.index('-x')], patterns[patterns.index('-x') + 1:]
        with zipfile.ZipFile(io.BytesIO(self.files[part.encode()])) as z:
            entries = [e for e in z.infolist() if any(fnmatch.fnmatchcase(e.filename, p) for p in want)
                       and not any(fnmatch.fnmatchcase(e.filename, p) for p in skip)]
            if '-l' in args:
                self.files[out] = b''.join(row(e.file_size, e.filename) for e in entries)
                return 0
            folder = args[args.index('-d') + 1]
            for e in entries:
                if not e.is_dir():  # unzip -l lists directories, find -type f skips them
                    self.files[f'{folder}/{e.filename}'.encode()] = z.read(e)
        return self.unpack_fails

    def moves(self, into):
        return [e[2] for e in self.log if e[0] == 'rename' and e[2].startswith(into)]

    def commands(self):
        return [e[1] for e in self.log if e[0] == 'system']


@pytest.mark.parametrize('fake', [Card, Disk])
def test_the_card_fakes_open_what_glibc_s_fopen_opens(fw, fake):
    """A mode starts with r, w or a; glibc refuses any other. A fake that opened it would pass a production fopen with
    a broken mode: the card's root, opened "r" to sync the downloaded update's directory entry, would have opened
    here as "X" or "" too."""
    fake(fw, {b'/mnt/mmc/a': b'x'})
    fopen = fw.fn('fw_fopen', C.c_void_p, C.c_char_p, C.c_char_p)
    assert all(fopen(b'/mnt/mmc/a', m) for m in (b'r', b'rb', b'r+b', b'w', b'wb', b'a', b'ab'))
    assert [fopen(b'/mnt/mmc/a', m) for m in (b'', b'X', b'Xb', b'b', b'+r')] == [None] * 5


class UpdateRow:
    """System Update's page as stock lays it out (stand-in handles), hooked by ringnav_fwupdate: its second row's button
    and label, what they show, the toasts, the wait timer, the worker and stock's card update."""
    VIEW, ROW, BUTTON, LABEL = 0x7100, 0x7200, 0x7300, 0x7400

    def __init__(self, fw, wifi=1, children=2, thread=0, win=0x7000, battery=80, cable=0):
        self.fw, self.wifi, self.flashed = fw, wifi, 0
        fw.var('fw_ctx_g_power_capacity', C.c_int).value, fw.var('g_usbdet_value', C.c_ubyte).value = battery, cable
        self.names, self.text, self.tr, self.handlers, self.toasts, self.timers, self.workers = {}, {}, {}, [], [], [], []
        tree = {(self.VIEW, 1): self.ROW, (self.ROW, 0): self.BUTTON, (self.BUTTON, 0): self.LABEL}
        fw.mock('stock_fwupdate_trampoline', lambda *_: 7)
        fw.mock('widget_lookup', lambda w, name, *_: self.VIEW if C.string_at(name) == b'scroll_view_fwupdate' else 0)
        fw.mock('widget_count_children', lambda w, *_: children if w == self.VIEW else 0)
        fw.mock('widget_get_child', lambda w, i, *_: tree.get((w, i), 0))
        fw.mock('widget_set_name', lambda w, s, *_: self.names.__setitem__(w, C.string_at(s)))
        fw.mock('widget_on', lambda w, evt, fn, ctx, *_: self.handlers.append((w, evt, fn, ctx)))
        fw.mock('widget_set_text_utf8', lambda w, s, *_: self.text.__setitem__(w, C.string_at(s).decode()))
        fw.mock('widget_set_tr_text', lambda w, s, *_: self.tr.__setitem__(w, C.string_at(s).decode()))
        fw.mock('navigator_to_with_context', lambda path, info, *_: self.toasts.append(C.string_at(info + 8).decode()))
        fw.mock('get_wifisignal', lambda *_: self.wifi)
        fw.mock('timer_add', lambda fn, ctx, ms, *_: self.timers.append(fn) or len(self.timers))
        fw.mock('fw_pthread_create', lambda t, a, fn, arg, *_: thread or self.workers.append(fn) or 0)
        fw.mock('fwupdate_tf', lambda *_: setattr(self, 'flashed', self.flashed + 1))
        self.nu = fw.var('netupdate__nu', Nu)
        self.result = fw.fn('ringnav_fwupdate', C.c_int, C.c_void_p, C.c_void_p)(win, 0x7001)

    def on(self, w, event):
        return [lambda f=fn, c=ctx: C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(f)(c, None)
                for ww, evt, fn, ctx in self.handlers if ww == w and evt == event]

    def press(self):
        click, = self.on(self.BUTTON, EVT_CLICK)
        assert click() == 0

    def leave(self):
        gone, = self.on(self.LABEL, EVT_DESTROY)
        gone()

    def wait(self):
        """wait_done, as its timer runs it."""
        return C.CFUNCTYPE(C.c_int, C.c_void_p)(self.timers[-1])(None)

    def run(self):
        assert C.CFUNCTYPE(C.c_void_p, C.c_void_p)(self.workers.pop())(None) is None

    def label(self):
        return self.text.get(self.LABEL)


def pressed(fw):
    """An UpdateRow, pressed."""
    row = UpdateRow(fw)
    row.press()
    return row


def test_system_update_s_second_row_becomes_the_online_update(fw):
    row = UpdateRow(fw)
    assert row.result == 7 and row.names == {row.BUTTON: b'2'}  # a name stock's own click ignores
    assert len(row.on(row.BUTTON, EVT_CLICK)) == 1 and len(row.on(row.LABEL, EVT_DESTROY)) == 1 and row.nu.label == row.LABEL
    assert row.label() is None and not row.workers


@pytest.mark.parametrize('children, win', [(1, 0x7000), (3, 0x7000), (2, 0)])
def test_a_page_laid_out_otherwise_stays_stock_s(fw, children, win):
    row = UpdateRow(fw, children=children, win=win)
    assert row.result == 7 and row.names == {} and row.handlers == [] and not row.nu.label


def test_a_press_downloads_a_newer_release_and_hands_it_to_stock_s_card_update(fw):
    card = slot(fw, {TAR: b'old'})
    row = pressed(fw)
    assert row.nu.state == NU_RUNNING and row.label() == 'Checking…' and row.wait() == RET_REPEAT
    seen = []
    Net(fw, replies(), during=lambda k: seen.append((row.wait(), row.label())), only=GET)
    checked = read_back(fw, card, lambda: (row.wait(), row.label()))
    row.run()
    assert seen == [(RET_REPEAT, f'Downloading {p}%') for p in (25, 50, 75, 100)]
    assert checked == [(RET_REPEAT, 'Verifying…')]
    assert {args[:3] for _, args in fw.calls('reset_poweroptions_timer')} == {(1, 1, 0)}  # standby held, not the screen
    assert card.files[TAR] == BODY and PART not in card.files
    assert [e for e in card.log if e[0] in ('rename', 'fsync')] == [
        ('fsync', PART), ('rename', PART, TAR), ('fsync', TAR), ('fsync', b'/mnt/mmc')]
    assert row.wait() == 0 and row.flashed == 1 and row.toasts == [] and row.tr == {row.LABEL: 'update_online'}
    assert row.nu.state == NU_IDLE


def test_the_release_is_read_under_checking_not_a_percentage(fw):
    slot(fw)
    row = pressed(fw)
    seen = []
    Net(fw, replies(api=(0, 200, None, tar_json() + b' ' * 4096)), during=lambda k: seen.append(row.wait() and row.label()), only=API)
    row.run()
    assert seen == ['Checking…'] * CHUNKS and row.nu.percent == 100  # the tar's, the release's own dropped


def test_a_second_press_cancels_mid_download_and_keeps_the_old_tar(fw):
    card = slot(fw, {TAR: b'old'})
    row = pressed(fw)
    seen = []

    def during(k):
        if k == 1:
            row.press()
            seen.append((row.wait(), row.label()))  # the timer says so too, not the percentage
    Net(fw, replies(), during=during, only=GET)
    row.run()
    assert seen == [(RET_REPEAT, 'Cancelling…')] and card.written[PART] == BODY[:2 * len(BODY) // CHUNKS]
    assert row.wait() == 0 and row.toasts == ['Download cancelled'] and not row.flashed
    assert card.files[TAR] == b'old' and PART not in card.files


def test_leaving_the_page_mid_download_cancels_it_and_keeps_the_part(fw):
    card = slot(fw, {TAR: b'old'})
    row = pressed(fw)
    Net(fw, replies(), during=lambda k: k == 1 and row.leave(), only=GET)
    row.run()
    assert row.wait() == 0 and row.toasts == ['Download cancelled'] and row.tr == {} and not row.flashed
    assert card.files[TAR] == b'old' and card.files[PART] == BODY[:2 * len(BODY) // CHUNKS]


def test_a_press_carries_on_from_the_part_and_says_how_far_the_whole_is(fw):
    card = slot(fw, {TAR: b'old', PART: BODY[:HALF]})
    row = pressed(fw)
    seen = []
    net = Net(fw, replies(), during=lambda k: seen.append(row.wait() and row.label()), only=GET)
    row.run()
    base = (HALF >> 10) * 100 // ((len(BODY) >> 10) + 1)  # the half it began with
    assert net.froms[-1] == HALF and seen == [f'Downloading {base + p * (100 - base) // 100}%' for p in (25, 50, 75, 100)]
    assert 48 <= base <= 50 and row.wait() == 0 and row.flashed == 1 and card.files[TAR] == BODY


def test_the_row_says_how_far_it_was_and_then_that_it_is_reconnecting(fw):
    card = slot(fw, {PART: BODY[:HALF]})
    row = pressed(fw)
    seen = []
    fw.mock('fw_usleep', lambda us, *_: seen.append(row.wait() and row.label()))
    Net(fw, replies(asset=[(7, 0, None), (0, 200, None, BODY)]))
    row.run()
    assert set(seen) == {'Reconnecting…'} and len(seen) == 50 and card.files[TAR] == BODY


@pytest.mark.parametrize('how', ['press', 'leave'])
def test_a_cancel_after_the_last_byte_still_keeps_the_old_tar(fw, how):
    card = slot(fw, {TAR: b'old'})
    row = pressed(fw)
    Net(fw, replies(), during=lambda k: k == CHUNKS - 1 and getattr(row, how)(), only=GET)
    row.run()
    assert card.written[PART] == BODY  # no progress call left to end it: the transfer itself came whole
    assert row.wait() == 0 and row.toasts == ['Download cancelled'] and not row.flashed
    assert card.files[TAR] == b'old' and not card.of('rename')
    assert card.files.get(PART) == (BODY if how == 'leave' else None)  # left: there for the next press


def test_a_part_the_card_can_t_sync_never_replaces_the_tar(fw):
    card = slot(fw, {TAR: b'old'})
    fw.mock('fw_fsync', lambda fd, *_: -1 if card.names[fd - 100] == PART else 0)
    row = pressed(fw)
    Net(fw, replies())
    row.run()
    assert row.wait() == 0 and row.toasts == ["Can't write to the card"] and not row.flashed
    assert card.files[TAR] == b'old' and PART not in card.files and not card.of('rename')


def test_the_updater_never_flashes_a_tar_that_failed_its_final_sync(fw):
    card = slot(fw, {TAR: b'old'})
    fw.mock('fw_fsync', lambda fd, *_: -1 if card.names[fd - 100] == TAR else 0)
    row = pressed(fw)
    Net(fw, replies())
    row.run()
    assert row.wait() == 0 and row.toasts == ["Can't write to the card"] and not row.flashed
    assert PART not in card.files and card.files[TAR] == BODY


def test_a_download_finished_off_the_page_waits_for_the_card_update(fw):
    card = slot(fw)
    row = pressed(fw)
    Net(fw, replies())
    row.run()
    row.leave()
    assert row.wait() == 0 and row.toasts == ['Update downloaded: use TF card update'] and not row.flashed
    assert card.files[TAR] == BODY


@pytest.mark.parametrize('answers, said', [
    ({LATEST: (0, 302, TAG_URL + TAG)}, 'Latest firmware installed'),
    ({LATEST: (6, 0, None)}, "Can't reach GitHub"),  # CURLE_COULDNT_RESOLVE_HOST
    ({LATEST: (0, 200, None)}, "Can't reach GitHub"),  # no redirect
    (replies(api=(0, 403, None, b'{}')), 'GitHub is busy, try later'),  # its API's hourly limit
    (replies(api=(0, 200, None, github(NEWER.decode(), ('update.tar', len(BODY))))), 'No update for this build'),  # no digest
    (replies(asset=(0, 404, None, b'Not Found')), 'No update for this build'),
    (replies(asset=(28, 0, None)), "Can't reach GitHub"),  # timed out, each try
    (replies(asset=(0, 503, None, b'')), "Can't reach GitHub"),  # a server error is tried again, not 'no update'
    (replies(asset=[(0, 429, None, b'Too many requests'), (0, 429, None, b'')]), "Can't reach GitHub"),  # its page is no part of the tar
    (replies(asset=(0, 200, None, BODY[:-1] + b'!')), 'The download was damaged, try again'),
])
def test_each_ending_says_why_and_keeps_the_old_tar(fw, answers, said):
    card = slot(fw, {TAR: b'old'})
    row = pressed(fw)
    Net(fw, answers)
    row.run()
    assert row.wait() == 0 and row.toasts == [said] and not row.flashed and row.tr == {row.LABEL: 'update_online'}
    assert card.files[TAR] == b'old' and not card.files.get(PART)


def test_a_card_without_the_room_says_how_much_more(fw):
    card = slot(fw, {TAR: b'old'}, free=RESERVE)
    row = pressed(fw)
    net = Net(fw, replies())
    row.run()
    assert row.wait() == 0 and row.toasts == ['Needs 1 MB more space'] and ASSET not in net.urls  # 2 x 256 KB short
    assert card.files[TAR] == b'old' and PART not in card.written


def test_a_full_card_fails_the_write_and_says_so(fw):
    card = slot(fw, {TAR: b'old'})
    def fwrite(buf, size, n, f, *_):
        if card.names[f] == PART:
            return 0
        card.written[card.names[f]] += C.string_at(buf, size * n)
        return n
    fw.mock('fw_fwrite', fwrite)
    fw.mock('fw_ferror', lambda f, *_: card.names[f] == PART)
    row = pressed(fw)
    net = Net(fw, replies())
    row.run()
    assert net.urls == [LATEST, API + NEWER, ASSET] and row.wait() == 0 and row.toasts == ["Can't write to the card"]
    assert card.files[TAR] == b'old' and PART not in card.files


@pytest.mark.parametrize('battery, cable, starts', [(15, 0, 0), (16, 0, 1), (0, 1, 1), (100, 0, 1)])
def test_a_battery_stock_s_updater_would_refuse_downloads_nothing(fw, battery, cable, starts):
    """Under 16% off a charger stock's own check ends the card update: said before the download, not after it."""
    row = UpdateRow(fw, battery=battery, cable=cable)
    row.press()
    assert len(row.workers) == starts and row.toasts == ([] if starts else ['Charge the battery first'])
    assert row.nu.state == (NU_RUNNING if starts else NU_IDLE)


def test_a_press_without_wifi_or_a_thread_starts_nothing(fw):
    row = UpdateRow(fw, wifi=0)
    row.press()
    assert row.toasts == ['Connect to Wi-Fi first'] and not row.workers and row.nu.state == NU_IDLE
    row = UpdateRow(fw, thread=11)
    row.press()
    assert row.toasts == ["Can't start the download"] and not row.timers and row.nu.state == NU_IDLE
    row.press()  # idle again: a press tries again
    assert row.toasts[-1] == "Can't start the download"


def test_presses_between_the_end_and_the_join_do_nothing(fw):
    Disk(fw)
    row = pressed(fw)
    Net(fw, {LATEST: (0, 302, TAG_URL + TAG)})
    row.run()
    row.press()
    assert not row.workers and row.toasts == [] and row.nu.state == NU_LATEST and len(row.timers) == 1
    assert row.wait() == 0 and row.toasts == ['Latest firmware installed']


def test_system_update_opened_mid_download_says_so(fw):
    fw.var('netupdate__nu', Nu).state = NU_RUNNING
    row = UpdateRow(fw)
    assert row.label() == 'Downloading…'


# The App Store.

def app_zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


FOO = {'.foo/q2-foo': b'\x7fELF foo', '.foo/q2app': b'name=Foo\n', '.foo/lib/x.so': b'lib', '.foo/._q2app': b'macOS',
       'INSTALL.txt': b'read me', '__MACOSX/.foo/._q2-foo': b'macOS'}


def store_net(fw, files=FOO, listed=b'me/q2-foo Foo\n', size=None, **replies):
    """The list, every release's tag for a check and JSON for an install (2.0, its zip of files) and the zip; latest=,
    api= or zip= replace those replies."""
    data = app_zip(files)
    return Net(fw, {b'https://raw': (0, 200, None, listed),
                    b'https://github.com/': replies.get('latest', redirect(b'2.0')),
                    b'https://api': replies.get('api', (0, 200, None, github('2.0', ('app.zip', size or len(data), digest(data))))),
                    b'https://h/': replies.get('zip', (0, 200, None, data))})


class Nc(C.Structure):
    _fields_ = [('at', C.c_uint), ('polled', C.c_uint), ('busy', C.c_int), ('ok', C.c_int), ('read', C.c_int),
                ('tag', C.c_char * 16), ('told', C.c_char * 16)]


TOLD = b'/mnt/data/q2-update.told'
NOTICE = f'Q2 Pod {NEWER.decode()} is out: System Update → Network update'
HOUR, DAY = 60 * 60 * 1000, 24 * 60 * 60 * 1000
NU_POLL = 2000  # netupdate.c's NU_POLL_MS


class Poll:
    """power_poll's netupdate_poll at self.ms: the top window (by name, None for none), the screen, Wi-Fi, the
    check's thread (run by run()) and the toasts stubbed; the told tag on card."""
    def __init__(self, fw, card, top=b'home_page', lit=1, wifi=1):
        self.fw, self.card, self.wifi, self.ms, self.workers, self.toasts = fw, card, wifi, 1000, [], []
        self.top(top)
        self.lit = fw.var('g_backlight_status', C.c_ubyte)
        self.lit.value = lit
        fw.mock('time_now_ms', lambda *_: self.ms)
        fw.mock('window_manager_get_top_window', lambda *_: C.addressof(self.name) if self.name else 0)
        fw.mock('widget_get_prop_str', lambda w, key, default, *_: w if self.name and w == C.addressof(self.name) else default)  # the top window here is its name
        fw.mock('get_wifisignal', lambda *_: self.wifi)
        fw.mock('fw_pthread_create', lambda t, a, fn, arg, *_: self.workers.append(fn) or 0)
        fw.mock('fw_pthread_detach', lambda *_: 0)
        fw.mock('navigator_to_with_context', lambda path, info, *_: self.toasts.append(C.string_at(info + 8).decode()))
        self.nc = fw.var('netupdate__nc', Nc)

    def top(self, name):
        self.name = C.create_string_buffer(name) if name else None

    def poll(self, after=NU_POLL):
        self.ms += after
        self.fw.fn('netupdate_poll', None)()

    def run(self):
        assert C.CFUNCTYPE(C.c_void_p, C.c_void_p)(self.workers.pop())(None) is None


def test_a_newer_release_is_told_once_on_home(fw):
    card = slot(fw)
    p = Poll(fw, card)
    net = Net(fw, {LATEST: (0, 302, TAG_URL + NEWER)})
    p.poll()
    assert len(p.workers) == 1 and p.nc.busy and p.toasts == []
    p.poll()  # while it checks: nothing more
    assert len(p.workers) == 1
    p.run()
    assert net.urls == [LATEST] and net.opts[44] == 1 and 52 not in net.opts  # one header-only request, no API
    assert p.nc.tag == NEWER and p.nc.ok and not p.nc.busy
    p.poll()
    assert p.toasts == [NOTICE] and card.files[TOLD][:len(NEWER) + 1] == NEWER + b'\0'
    for _ in range(3):
        p.poll()
    assert p.toasts == [NOTICE] and not p.workers  # once, and no new check within the day


def remind_daily_off(fw):
    """[Q2POD] REMINDDAILY=0 in config.ini; every read of it counted."""
    reads = []
    def read(path, section, key, out, default, *_):
        reads.append(C.string_at(key))
        if C.string_at(key) == b'REMINDDAILY':
            C.memmove(out, b'0\0', 2)
    fw.mock('toolsReadConfig', read)
    return reads


def test_remind_daily_off_checks_nothing_tells_nothing_and_takes_back_the_tag(fw):
    reads = remind_daily_off(fw)
    card = slot(fw)
    p = Poll(fw, card)
    net = Net(fw, {LATEST: (0, 302, TAG_URL + NEWER)})
    p.nc.tag, p.nc.at = NEWER, 1  # found while it was On
    for _ in range(3):
        p.poll(DAY)
    assert p.workers == [] and net.urls == [] and p.toasts == [] and TOLD not in card.files
    assert p.nc.tag == b'' and not p.nc.busy and not p.nc.polled and not p.nc.at  # On again: checks at once
    assert reads.count(b'REMINDDAILY') == 1  # read once, not at every poll


def test_remind_daily_off_leaves_the_tag_to_a_check_thread_that_owns_it(fw):
    remind_daily_off(fw)
    p = Poll(fw, slot(fw))
    p.nc.tag, p.nc.busy = NEWER, 1
    p.poll()
    assert p.nc.tag == NEWER and p.workers == []
    p.nc.busy = 0
    p.poll()
    assert p.nc.tag == b''


def test_a_release_told_before_a_restart_isn_t_told_again(fw):
    card = slot(fw, {TOLD: NEWER.ljust(16, b'\0')})
    p = Poll(fw, card)
    Net(fw, {LATEST: (0, 302, TAG_URL + NEWER)})
    p.poll()
    p.run()
    p.poll()
    p.poll()
    assert p.toasts == [] and p.nc.tag == NEWER  # still the row's
    # the next release is told
    _n = int(NEWER.replace(b'.', b'')) + 1
    later = b'%d.%d.%d' % (_n // 100, _n // 10 % 10, _n % 10)
    Net(fw, {LATEST: (0, 302, TAG_URL + later)})
    p.poll(DAY)
    p.run()
    p.poll()
    assert p.toasts == [NOTICE.replace(NEWER.decode(), later.decode())] and card.files[TOLD][:len(later)] == later


@pytest.mark.parametrize('tag', [TAG, OLDER])
def test_this_build_s_release_or_an_older_one_is_no_notice(fw, tag):
    p = Poll(fw, slot(fw))
    Net(fw, {LATEST: (0, 302, TAG_URL + tag)})
    p.poll()
    p.run()
    p.poll()
    assert p.nc.tag == b'' and p.nc.ok and p.toasts == []


def test_it_waits_for_home_with_the_screen_on(fw):
    card = slot(fw)
    p = Poll(fw, card, top=b'playing_page')
    Net(fw, {LATEST: (0, 302, TAG_URL + NEWER)})
    p.poll()
    p.run()
    p.poll()
    p.top(None)
    p.poll()
    p.top(b'home_page')
    p.lit.value = 0
    p.poll()
    assert p.toasts == [] and TOLD not in card.files
    p.lit.value = 1
    p.poll()
    assert p.toasts == [NOTICE]


def test_no_check_without_wi_fi_or_while_a_press_downloads(fw):
    p = Poll(fw, slot(fw), wifi=-1)
    p.poll()
    assert not p.workers and p.nc.at == 0  # Smart Wi-Fi's radio isn't woken: checked once Wi-Fi is on
    p.wifi = 2
    nu = fw.var('netupdate__nu', Nu)
    nu.state = NU_RUNNING
    p.poll()
    assert not p.workers
    nu.state = NU_IDLE
    p.poll()
    assert len(p.workers) == 1


def test_a_release_check_that_cannot_start_retries_after_an_hour(fw):
    p = Poll(fw, slot(fw))
    fw.mock('fw_pthread_create', lambda *_: 11)
    p.poll()
    assert not p.nc.busy and not fw.calls('fw_pthread_detach')
    fw.mock('fw_pthread_create', lambda t, a, fn, arg, *_: p.workers.append(fn) or 0)
    p.poll(HOUR - NU_POLL)
    assert not p.workers
    p.poll()
    assert p.nc.busy and len(p.workers) == 1


def test_polls_are_two_seconds_apart(fw):
    p = Poll(fw, slot(fw), wifi=-1)
    p.poll()
    calls = len(fw.calls('get_wifisignal'))
    p.poll(NU_POLL - 1)
    assert len(fw.calls('get_wifisignal')) == calls
    p.wifi = 1
    p.poll(1)
    assert len(fw.calls('get_wifisignal')) == calls + 1 and len(p.workers) == 1


@pytest.mark.parametrize('reply', [(6, 0, None), (0, 200, None), (0, 302, None), (0, 404, None)])
def test_a_check_that_fails_is_tried_an_hour_later_one_that_worked_a_day(fw, reply):
    p = Poll(fw, slot(fw), top=b'playing_page')
    net = Net(fw, {LATEST: reply})
    p.poll()
    p.run()
    assert not p.nc.ok and p.nc.tag == b''
    p.poll(HOUR - NU_POLL - 1)
    assert not p.workers
    p.poll(NU_POLL + 1)
    assert len(p.workers) == 1
    net.replies[LATEST] = (0, 302, TAG_URL + NEWER)
    p.run()
    assert p.nc.ok and p.nc.tag == NEWER
    p.poll(DAY - NU_POLL)  # a day from the check's start
    assert not p.workers
    p.poll(NU_POLL)
    assert len(p.workers) == 1


def test_a_failed_check_keeps_the_release_found_before(fw):
    p = Poll(fw, slot(fw), top=b'playing_page')
    net = Net(fw, {LATEST: (0, 302, TAG_URL + NEWER)})
    p.poll()
    p.run()
    net.replies[LATEST] = (6, 0, None)
    p.poll(DAY)
    p.run()
    assert not p.nc.ok and p.nc.tag == NEWER


def test_system_update_s_row_names_the_newer_release_until_a_press_finds_none(fw):
    p = Poll(fw, slot(fw), top=b'playing_page')
    Net(fw, {LATEST: (0, 302, TAG_URL + NEWER)})
    p.poll()
    p.run()
    row = UpdateRow(fw)
    assert row.label() == f'Update to {NEWER.decode()}'
    Net(fw, {LATEST: (0, 302, TAG_URL + TAG)})
    row.press()
    row.run()
    assert row.wait() == 0 and row.toasts == ['Latest firmware installed']
    assert p.nc.tag == b'' and row.tr[row.LABEL] == 'update_online'


def test_without_a_newer_release_the_row_keeps_its_name(fw):
    row = UpdateRow(fw)
    assert row.label() is None and row.tr == {}  # stock's own, untouched


class Store:
    """The App Store opened for real on a Disk, on top while open: each row's detail, the toasts, the wait timer, the
    worker, the standby holds, the clocks (now_ms, now_ms_on(7)), the card's free bytes (statfs) and the card mounted (/proc/mounts,
    card_mounted). Row 0 is Check for Updates, the list's apps under it (app_rows)."""
    def __init__(self, fw, card, wifi=1, thread=0, free=1 << 30):
        self.fw, self.card, self.wifi, self.free, self.seconds, self.slept = fw, card, wifi, free, 5000, 0
        self.text, self.toasts, self.timers, self.workers, self.held, self.props = {}, [], [], [], [], {}
        self.net = None  # a test's Net, kept so its mocks live
        fw.mock('get_wifisignal', lambda *_: self.wifi)
        fw.mock('window_create', lambda *_: 77)
        fw.mock('window_manager_get_top_window', lambda *_: 77)
        fw.mock('widget_get_child', lambda row, i, *_: row)
        fw.mock('list_item_create', lambda view, x, y, *_: 1000 + y)
        fw.mock('widget_set_text_utf8', lambda w, s, *_: self.text.__setitem__(w, C.string_at(s).decode()))
        fw.mock('widget_set_prop_int', lambda w, k, v, *_: self.props.__setitem__((w, C.string_at(k).decode()), C.c_int(v).value) or 0)
        fw.mock('widget_get_prop_int', lambda w, k, d, *_: self.props.get((w, C.string_at(k).decode()), d))
        fw.mock('navigator_to_with_context', lambda path, info, *_: self.toasts.append(C.string_at(info + 8).decode()))
        fw.mock('timer_add', lambda fn, ctx, ms, *_: self.timers.append(fn) or len(self.timers))
        fw.mock('fw_pthread_create', lambda t, a, fn, arg, *_: thread or self.workers.append(fn) or 0)
        fw.mock('reset_poweroptions_timer', lambda *args: self.held.append(args[:3]))
        fw.mock('fw_clock_gettime', self.clock)
        fw.mock('fw_statfs', self.statfs)
        card.files[MOUNTS] = b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'
        self.sh = fw.var('netupdate__sh', Sh)
        self.open()

    def clock(self, kind, ts, *_):
        """The seconds awake; the boot clock (CLOCK_BOOTTIME, 7) counts the time slept in Standby too."""
        C.c_long.from_address(ts).value = self.seconds + (self.slept if kind == 7 else 0)
        C.c_long.from_address(ts + 8).value = 0

    def statfs(self, path, buf, *_):
        words = C.cast(buf, C.POINTER(C.c_uint))
        words[1], words[7] = 4096, self.free // 4096

    def open(self):
        self.fw.fn('shelf_open', C.c_int, C.c_void_p, C.c_void_p)(None, None)

    def close(self):
        self.fw.fn('netupdate__sh_closed', C.c_int, C.c_void_p, C.c_void_p)(None, None)

    def wait(self):
        """sh_wait, as its timer runs it."""
        return C.CFUNCTYPE(C.c_int, C.c_void_p)(self.timers[-1])(None)

    def run(self):
        """The job's worker to its end, then the wait that joins it."""
        assert C.CFUNCTYPE(C.c_void_p, C.c_void_p)(self.workers.pop())(None) is None
        return self.wait()

    def click(self, r=1):
        rows = app_rows(self.sh)
        self.fw.fn('netupdate__sh_click', C.c_int, C.c_void_p, C.c_void_p)(rows[r] if r < len(rows) else r, None)

    def online_click(self, r=1):
        """Wi-Fi up, then row r's click."""
        self.wifi = 1
        self.click(r)

    def run_click(self):
        """The job run to its end, then row 1's click."""
        self.run()
        self.click(1)

    def click_all(self):
        self.fw.fn('netupdate__sh_click', C.c_int, C.c_void_p, C.c_void_p)(list(self.sh.map).index(ROW_ALL), None)

    def check_label(self):
        return self.text.get(self.sh.row[0])

    def all_label(self):
        """Update All's second line, None with no such row."""
        return next((self.text.get(self.sh.row[r]) for r in range(self.sh.rows) if self.sh.map[r] == ROW_ALL), None)

    def labels(self):
        """The open tab's apps' rows, under Check for Updates: each one's state (app_store.c draws it at the row's
        end), or with none its second line, saying what is happening to it."""
        assert self.sh.map[0] == ROW_CHECK
        return [STATES[self.state(r)] if self.state(r) >= 0 else self.text.get(self.sh.row[r]) for r in app_rows(self.sh)[1:]]

    def state(self, r):
        return self.props.get((self.sh.row[r], '_state'), -1)

    def details(self):
        """The open tab's apps' second lines."""
        return [self.text.get(self.sh.row[r]) for r in app_rows(self.sh)[1:]]


def test_the_store_loads_its_list_then_not_again_for_ten_minutes(fw):
    card = Disk(fw)
    net = store_net(fw)
    net.replies = {ICONS_URL: (0, 404, None, b'none'), **net.replies}
    s = Store(fw, card)
    assert s.sh.job == JOB_CHECK and s.labels() == [] and s.check_label() == 'Checking…'
    s.click(0)  # Check for Updates while the list loads: no second check, the one running answers it
    assert s.toasts == [] and s.sh.cancel == 0 and s.sh.manual == 1 and len(s.workers) == 1
    assert s.wait() == RET_REPEAT and s.held == []  # a check holds no standby
    assert s.run() == 0 and s.sh.job == 0 and s.toasts == ['All apps are up to date']  # none installed has a newer one
    assert s.labels() == ['Install'] and card.files[SOURCES] == b'me/q2-foo Foo\n' and not s.sh.next[0].latest
    assert s.check_label() == 'Checked just now'  # the list loaded
    assert net.urls == [LIST_URL, THEMES_URL, ICONS_URL + b'.list']
    s.close()
    s.seconds += 600
    s.open()
    assert not s.workers and s.sh.job == 0 and s.check_label() == 'Checked 10 min ago'  # not yet
    s.close()
    s.seconds += 1
    s.open()
    assert s.sh.job == JOB_CHECK and len(s.workers) == 1


def test_the_page_opened_again_while_a_job_runs_shows_it_and_starts_no_check(fw):
    """Leaving the page leaves its job running. Opened again, even with the last check long stale, the page starts no
    check beside the job: its row shows it, and its end joins its worker and is told as ever."""
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    store_net(fw)
    s = Store(fw, card)
    assert s.run() == 0 and len(fw.calls('fw_pthread_join')) == 1  # the opening check ended, its worker joined
    s.click(1)
    s.close()
    s.seconds += 3600  # an hour on: an open with no job running would check again
    s.open()
    assert s.sh.job == JOB_INSTALL and len(s.workers) == 1 and s.labels() == ['Checking…']
    assert s.run() == 0 and s.toasts[-1] == 'Foo is ready in Streaming' and s.labels() == ['Installed']
    assert s.sh.job == 0 and len(fw.calls('fw_pthread_join')) == 2


def toast_ends_the_job(fw, s):
    """toast() as its 2 s modal loop runs it: the first one, said inside a press, lets the job's worker end and runs
    sh_wait's timer, as the Q2's UI loop does. The list returned gets what sh_wait returned there and how many times
    the rows were destroyed meanwhile (page_list empties the page before building them again)."""
    seen = []

    def toast(path, info, *_):
        s.toasts.append(C.string_at(info + 8).decode())
        if not seen:
            built = len(fw.calls('widget_destroy_children'))
            seen.append(s.run())
            seen.append(len(fw.calls('widget_destroy_children')) - built)
        return 0
    fw.mock('navigator_to_with_context', toast)
    return seen


def test_a_press_that_stops_the_check_keeps_its_row_until_it_returns(fw):
    """The check's end builds the rows again; inside the press's own toast that would free the pressed row while its
    click still runs (battery.c's Export Log had the same), so the end waits for the press to return."""
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    store_net(fw)
    s = Store(fw, card)
    seen = toast_ends_the_job(fw, s)
    s.click()  # Foo's row while the opening check runs
    assert seen == [RET_REPEAT, 0] and s.sh.job == JOB_CHECK and s.sh.clicks == 0
    built = len(fw.calls('widget_destroy_children'))
    assert s.wait() == 0 and s.sh.job == 0 and len(fw.calls('widget_destroy_children')) == built + 1
    assert s.labels() == ['Install'] and s.toasts == ['Stopped checking for updates']


def test_a_press_while_a_remove_ends_keeps_its_row_until_it_returns(fw):
    """A dropped app's row shows only while it is installed, so its removal's end builds the rows again: the press
    told to wait for it must have returned first."""
    card = Disk(fw, {SOURCES: b'-me/q2-foo Foo\nme/q2-bar Bar\n', b'/mnt/mmc/.q2/store/apps/foo.tag': b'1.0',
                     b'/mnt/mmc/.q2/store/apps/foo.files': b'.foo/q2-foo\n', FOO_APP: b'\x7fELF foo'})
    s = Store(fw, card, wifi=0)
    assert s.labels() == ['Install', 'Installed']  # Bar, Foo: by name
    s.click(2), s.click(2)  # Foo's Remove, pressed twice
    assert s.sh.job == JOB_REMOVE
    seen = toast_ends_the_job(fw, s)
    s.click(0)  # Check for Updates while it runs
    assert seen == [RET_REPEAT, 0] and s.sh.job == JOB_REMOVE and FOO_APP not in card.files
    assert s.wait() == 0 and s.labels() == ['Install']
    assert s.toasts == ['Wait for the one in progress', 'Foo removed']


def test_each_tab_lists_its_apps_by_name_whatever_the_case(fw):
    """The rows go by name, A to Z whatever the case, as Library's Apps and Games do, under Check for Updates; the list
    keeps its own order (the card's copy, Update All's)."""
    card = Disk(fw, {SOURCES: b'me/q2-zed zed\nme/q2-foo Foo\nme/q2-apt apt\n[Games]\nme/q2-tic Tic\nme/q2-two 2048\n'})
    s = Store(fw, card, wifi=0)
    table = fw.var('shelf_apps', ShelfApps)
    names = lambda: [table[i].name.decode() for i in list(s.sh.map)[1:s.sh.rows]]
    assert s.sh.map[0] == ROW_CHECK and names() == ['apt', 'Foo', 'zed'] and table[0].name == b'zed'
    fw.fn('shelf_tab', None, C.c_int)(1)
    assert names() == ['2048', 'Tic']


def test_a_check_stopped_part_way_is_done_again_at_the_next_open(fw):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    net = store_net(fw)
    s = Store(fw, card)
    s.click()  # an app's row
    assert s.sh.cancel == 1 and s.toasts == ['Stopped checking for updates']
    assert s.run() == 0 and net.urls[-1].startswith(b'https://raw')  # the list, then no release
    assert s.toasts == ['Stopped checking for updates']  # and nothing said at its end
    s.close()
    s.seconds += 1
    s.open()
    assert s.sh.job == JOB_CHECK


# A check that doesn't ask for a release again keeps the one the last check found, so a row that offered UPDATE
# still does: it used to say INSTALLED, and pressing it offered to remove the app.
TWO = b'me/q2-foo Foo\nme/q2-bar Bar\n'
FOUR = TWO + b'me/q2-baz Baz\nme/q2-qux Qux\n'


def checked(fw, listed=TWO, first=TWO, **replies):
    """first's apps installed at 1.0, a whole check that found 2.0 for each, and the page reopened over 10 minutes
    later, its opening check running: the App Store, and the Net that check meets (replies as store_net's)."""
    tags = {b'/mnt/mmc/.q2/store/apps/%s.tag' % line.split()[0][6:]: b'1.0' for line in first.splitlines()}
    card = Disk(fw, {SOURCES: first, **tags})
    store_net(fw, listed=first)
    s = Store(fw, card)
    assert s.run() == 0 and s.labels() == ['Update'] * len(tags)
    s.close()
    s.seconds += 601
    net = store_net(fw, listed=listed, **replies)
    s.open()
    assert s.sh.job == JOB_CHECK
    return s, net


def test_a_check_stopped_by_a_press_keeps_the_updates_found_before(fw):
    s, net = checked(fw)
    net.only, net.during = b'https://raw', lambda k: k == CHUNKS - 1 and s.click(2)  # Foo's row, as the list comes in
    assert s.run() == 0 and net.urls[-1].startswith(b'https://raw')  # a fresh list, then no release asked
    assert s.sh.cancel == 1 and s.labels() == ['Update', 'Update']
    s.click(2)  # Foo's, under Bar's
    assert s.sh.job == JOB_INSTALL and s.sh.app == 0 and s.sh.armed == 0  # an update, not Remove's first press


@pytest.mark.parametrize('latest', [(0, 429, None), (0, 403, None), (0, 503, None), (7, 0, None)],
                         ids=['429', '403', '503', "can't connect"])
def test_a_check_github_turns_away_or_cant_be_reached_keeps_the_updates_found_before(fw, latest):
    s, _ = checked(fw, latest=latest)
    assert s.run() == 0 and s.labels() == ['Update', 'Update'] and s.sh.checked == 1000 * 5000
    assert s.toasts == ['2 apps can be updated'] * 2  # the opening check's count, as the first's


def test_apps_after_a_check_stops_unanswered_keep_their_update_with_a_fresh_list(fw):
    """Two apps with no answer end the check there (SH_LOST); the two after them, never asked, keep UPDATE."""
    s, net = checked(fw, listed=FOUR, first=FOUR, latest=(28, 0, None))
    assert s.run() == 0 and asked(net) == [b'q2-foo', b'q2-bar'] and s.labels() == ['Update'] * 4


@pytest.mark.parametrize('listed', [b'other/q2-foo Foo\nme/q2-bar Bar\n', b'-me/q2-foo Foo\nme/q2-bar Bar\n'],
                         ids=['moved to another repo', 'dropped'])
def test_an_app_moved_or_dropped_keeps_no_update_from_before(fw, listed):
    s, _ = checked(fw, listed=listed, latest=(0, 429, None))
    assert s.run() == 0 and s.labels() == ['Update', 'Installed']  # Bar, Foo


@pytest.mark.parametrize('latest', [(0, 404, None), (0, 302, b'https://github.com/me/q2-foo/releases')],
                         ids=['repo gone', 'no release'])
def test_a_release_gone_since_takes_its_update_away(fw, latest):
    s, _ = checked(fw, latest=latest)
    assert s.run() == 0 and s.labels() == ['Installed', 'Installed']


# An install goes by the list as it is now, fetched as the install starts. The page's rows may be the card's
# list of days ago, and a repo dropped since then must not install (GHSA-8wpr-pmqx-538x): on that list its
# release was fetched and unpacked onto the card in each of the three ways below.
LIST_URL = b'https://raw.githubusercontent.com/Zoezo01/q2-pod-zh/main/sources.list'  # 中文版：清单在本仓库
THEMES_URL = b'https://raw.githubusercontent.com/DiamondBond/q2-pod-themes/main/themes.list'
ICONS_URL = b'https://raw.githubusercontent.com/DiamondBond/q2-pod/main/assets/icons/store'
FOO_APP = b'/mnt/mmc/.foo/q2-foo'


def test_an_app_dropped_since_the_cards_list_is_not_installed_with_no_check_run(fw):
    """Opened with no Wi-Fi: no check runs and the rows are the card's list. The link comes up and the row is pressed."""
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    net = store_net(fw, listed=b'me/q2-bar Bar\n')
    s = Store(fw, card, wifi=0)
    assert s.sh.job == 0 and s.labels() == ['Install']
    s.online_click()
    assert s.sh.job == JOB_INSTALL and s.check_label().strip() == '' and s.labels() == ['Checking…']
    assert s.run() == 0 and s.toasts == ['No update for this build']
    assert net.urls == [LIST_URL] and FOO_APP not in card.files and not card.of('mkdir')


def test_an_app_dropped_since_the_cards_list_is_not_installed_after_the_check_is_stopped(fw):
    """A row pressed while the opening check loads the list stops the check; the next press acts on the card's list."""
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    net = store_net(fw, listed=b'me/q2-bar Bar\n')
    s = Store(fw, card)
    s.click()
    assert s.run() == 0 and s.labels() == ['Install']
    s.click()
    assert s.sh.job == JOB_INSTALL and s.run() == 0 and s.toasts[-1] == 'No update for this build'
    assert not [u for u in net.urls if not u.startswith(b'https://raw')] and FOO_APP not in card.files


def test_no_app_installs_while_the_list_cant_be_fetched(fw):
    """The list's host out of reach with the API answering: the check keeps the card's list."""
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    net = store_net(fw)
    net.replies[b'https://raw'] = (7, 0, None)
    s = Store(fw, card)
    s.click(0)  # ask for the opening check's result
    assert s.run() == 0 and s.labels() == ['Install'] and not s.sh.next[0].latest
    assert net.urls == [LIST_URL] and s.toasts == ["Can't reach GitHub"] and not s.sh.checked
    s.click()
    assert s.run() == 0 and s.toasts[-1] == "Can't reach GitHub"
    assert not [u for u in net.urls if u.startswith(b'https://h/')] and FOO_APP not in card.files


@pytest.mark.parametrize('listed', [b'other/q2-foo Foo\n', b'-me/q2-foo Foo\n', b'# me/q2-foo Foo\nme/q2-bar Bar\n'])
@pytest.mark.refusal('addon:changed')
def test_an_app_installs_only_from_the_repo_the_list_names_now(fw, listed):
    """Another owner's repo under the same name, the app marked dropped, and its line commented out."""
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    net = store_net(fw, listed=listed)
    s = Store(fw, card, wifi=0)
    s.online_click()
    assert s.run() == 0 and s.toasts == ['No update for this build']
    assert net.urls == [LIST_URL] and FOO_APP not in card.files


def test_an_install_asks_for_the_list_then_the_release_and_its_zip(fw):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    net = store_net(fw, listed=b'# apps\nme/q2-bar Bar\nme/q2-foo Foo renamed\n')
    s = Store(fw, card, wifi=0)
    s.online_click()
    assert s.run() == 0 and s.toasts == ['Foo is ready in Streaming'] and card.files[FOO_APP] == FOO['.foo/q2-foo']
    assert [u.split(b'/')[2] for u in net.urls] == [b'raw.githubusercontent.com', b'api.github.com', b'h']
    assert 13 not in net.opts  # no TIMEOUT: a zip takes as long as it takes
    assert card.files[SOURCES] == b'me/q2-foo Foo\n' and s.labels() == ['Installed']  # the page's list is the check's to change


def test_an_update_records_the_installed_release_when_the_check_found_an_older_one(fw):
    card = Disk(fw, {FOO_APP: b'old', **installed_tags(b'foo')})
    data = app_zip(FOO)
    now = github('3.0', ('notes.txt', 8), ('new.zip', len(data), digest(data)), ('other.zip', 5, digest(b'other')))
    net = store_net(fw, latest=redirect(b'2.0'), api=(0, 200, None, now), zip=(0, 200, None, data))
    s = Store(fw, card)
    assert s.run() == 0 and s.labels() == ['Update']
    s.click()
    assert s.run() == 0 and s.labels() == ['Installed']
    assert net.urls[-1] == b'https://h/new.zip' and card.files[FOO_APP] == FOO['.foo/q2-foo']
    assert card.files[b'/mnt/mmc/.q2/store/apps/foo.tag'] == b'3.0'


def test_an_app_zip_that_runs_past_its_release_s_size_stops_a_megabyte_over(fw):
    """The megabyte is for GitHub's error pages, which say more than a zip of a few KB: a 404 and a 503 of one still do."""
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    whole = app_zip(FOO)
    net = store_net(fw, zip=(0, 200, None, whole + bytes(8 << 20)))
    s = Store(fw, card, wifi=0)
    s.online_click()
    assert s.run() == 0 and s.toasts == ['The download is not a usable app'] and FOO_APP not in card.files
    part = [k for k in card.written if k.endswith(b'.part')]
    assert len(part) == 1 and len(card.written[part[0]]) <= len(whole) + (1 << 20)
    assert not [k for k in card.files if b'staging' in k]
    for code, said in ((404, 'No update for this build'), (503, 'GitHub is busy, try later')):
        net.replies[b'https://h/'] = (0, code, None, b'<html>' * 50000)
        s.online_click()
        assert s.run() == 0 and s.toasts[-1] == said


@pytest.mark.parametrize('level, sets', [(1, 1), (5, 17)])
def test_a_theme_zip_stops_a_megabyte_past_what_it_may_unpack_to(fw, level, sets):
    """Its list line gives no size, so its limits do: one theme's megabyte, or a collection's 17."""
    s = theme_store(fw, {CHALK: theme_txt(b'1')}, listed=b'chalk  2  %d  Chalk\n' % level, zip_=bytes(sets + 9 << 20))
    s.online_click(1)
    assert s.run() == 0 and s.toasts[-1] == 'The download is not a usable app' and s.labels() == ['Update']
    part, = [k for k in s.card.written if k.endswith(b'.part')]
    assert len(s.card.written[part]) <= sets + 1 << 20 and s.card.files[CHALK] == theme_txt(b'1')


def test_a_theme_as_large_as_one_may_be_still_installs(fw):
    """A picture that doesn't compress, just inside the megabyte a theme may unpack to."""
    bar = random.Random(6).randbytes((1 << 20) - 1000)
    s = theme_store(fw, zip_=theme_zip(files={'Q2Pod/themes/chalk/theme.txt': theme_txt(), 'Q2Pod/themes/chalk/bar.png': bar}))
    s.online_click(1)
    assert s.run() == 0 and s.toasts[-1] == 'Chalk is ready in Appearance'
    assert s.card.files[b'/mnt/mmc/.q2/themes/chalk/bar.png'] == bar


def test_a_list_past_a_megabyte_stops_there_and_the_card_s_stays(fw):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    net = store_net(fw, listed=b'me/q2-bar Bar\n' + b'#' * (4 << 20))
    s = Store(fw, card)
    s.click(0)  # ask for the opening check's result
    assert s.run() == 0 and s.toasts == ["Can't reach GitHub"] and s.labels() == ['Install']
    assert net.urls == [LIST_URL] and card.files[SOURCES] == b'me/q2-foo Foo\n'
    assert all(len(v) <= 1 << 20 for v in card.written.values())


def test_an_install_cancelled_while_it_asks_for_the_list_installs_nothing(fw):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    net = store_net(fw)
    s = Store(fw, card, wifi=0)
    s.online_click()
    s.click()  # the same row again, before the list is in
    assert s.sh.cancel == 1 and s.run() == 0 and s.toasts == ['Download cancelled']
    assert net.urls == [LIST_URL] and FOO_APP not in card.files


@pytest.mark.parametrize('q2app, where', [(b'name=Foo\n', 'Streaming'), (b'name=Foo\ngame=1\n', "Library's Games"),
                                          (b'name=Foo\nrow=library\n', "Library's Apps"),
                                          (b'name=Foo\nhidden=1\nlang=1\n', 'System settings'),  # its Language row
                                          (b'name=Foo\nhidden=1\n', None)])  # no row to name
def test_an_app_installs_into_place_and_removes_without_a_trace(fw, q2app, where):
    card = Disk(fw)
    store_net(fw, {**FOO, '.foo/': b'', '.foo/lib/': b'', '.foo/q2app': q2app})
    s = Store(fw, card)
    s.run()

    def on_card():  # addon.c's scan writes its /tmp caps file: only the card counts
        return {k: v for k, v in card.files.items() if k.startswith(b'/mnt/mmc/')}
    before = on_card()
    looked = []  # the top window searched for Library's Apps row as each job ends (addon_apps_sync)
    fw.mock('widget_lookup', lambda w, name, *_: looked.append((w, C.string_at(name))) and 0)
    s.click()
    assert s.sh.job == JOB_INSTALL and s.labels() == ['Checking…']
    assert s.wait() == RET_REPEAT and s.held == [(1, 1, 0)]  # standby and power-off held through a job
    assert s.run() == 0 and s.toasts == [f'Foo is ready in {where}' if where else 'Foo is ready'] and s.labels() == ['Installed']
    assert looked.count((77, b'library_apps')) == 1
    placed = {k: v for k, v in card.files.items() if k.startswith(b'/mnt/mmc/.foo/')}
    assert placed == {b'/mnt/mmc/.foo/q2-foo': b'\x7fELF foo', b'/mnt/mmc/.foo/q2app': q2app, b'/mnt/mmc/.foo/lib/x.so': b'lib'}
    assert card.files[b'/mnt/mmc/.q2/store/apps/foo.files'] == b''.join(sorted(k[len(b'/mnt/mmc/'):] + b'\n' for k in placed))
    assert card.files[b'/mnt/mmc/.q2/store/apps/foo.tag'] == b'2.0'
    assert card.moves(b'/mnt/mmc/.foo/')[-1] == b'/mnt/mmc/.foo/q2-foo'  # the binary last
    assert not [k for k in card.files if b'staging' in k or b'INSTALL' in k or b'MACOSX' in k]
    s.click()
    assert s.labels() == ['Press again to delete app and data'] and not s.workers
    s.click()
    assert s.labels() == ['Removing…']
    assert s.run() == 0 and s.toasts[-1] == 'Foo removed' and s.labels() == ['Install']
    assert on_card() == before and looked.count((77, b'library_apps')) == 2


@pytest.mark.parametrize('fail', [b'.foo/lib/x.so', b'.foo/q2app', b'.foo/q2-foo',
                                  b'.q2/store/apps/foo.files', b'.q2/store/apps/foo.tag'])
def test_an_update_rolls_back_every_replacement_and_new_file(fw, fail):
    before = {FOO_APP: b'old executable', b'/mnt/mmc/.foo/lib/x.so': b'old library',
              b'/mnt/mmc/.foo/q2app': b'name=Old\n', b'/mnt/mmc/.foo/userdata/login': b'mine',
              b'/mnt/mmc/.q2/store/apps/foo.files': b'.foo/q2-foo\n.foo/q2app\n.foo/lib/x.so\n',
              b'/mnt/mmc/.q2/store/apps/foo.tag': b'1.0'}
    card = Disk(fw, before)
    store_net(fw, {**FOO, '.foo/a-new-file': b'new', '.foo/q2app': b'name=New\n'})
    s = Store(fw, card)
    s.run()
    assert s.labels() == ['Update']
    saved = on_card(card)
    def rename(a, b, *_):
        if C.string_at(b) == b'/mnt/mmc/' + fail:
            return -1
        return card.rename(a, b)
    fw.mock('fw_rename', rename)
    s.click()
    s.run()
    assert s.toasts[-1] == "Can't write to the card" and s.labels() == ['Update']
    assert on_card(card) == saved
    fw.mock('fw_rename', card.rename)
    s.click()
    s.run()
    assert s.labels() == ['Installed'] and card.files[FOO_APP] == FOO['.foo/q2-foo']
    assert card.files[b'/mnt/mmc/.foo/userdata/login'] == b'mine'
    assert not any(b'app-old' in k or b'staging' in k for k in card.files)


@pytest.mark.parametrize('failure', ['open app', 'open backup', 'read', 'write', 'flush', 'sync', 'close app', 'close backup'])
def test_an_update_keeps_the_old_app_if_its_backup_fails(fw, failure):
    card = Disk(fw, {FOO_APP: b'old executable' * 1024, b'/mnt/mmc/.foo/lib/x.so': b'old library' * 1024,
                     b'/mnt/mmc/.q2/store/apps/foo.tag': b'1.0'})
    store_net(fw)
    s = Store(fw, card)
    s.run()
    before = on_card(card)
    backup = b'/mnt/mmc/.q2/store/foo.app-old/.foo/q2-foo'

    def write(buf, size, n, f, *_):
        path = card.names[f]
        if path == backup and card.written[path]:
            return 0
        card.written[path] += C.string_at(buf, size * n)
        return n

    if failure in ('open app', 'open backup'):
        refused = FOO_APP if failure == 'open app' else backup
        fw.mock('fw_fopen', lambda p, mode, *_: 0 if C.string_at(p) == refused else card.fopen(p, mode))
    elif failure == 'read':
        fw.mock('fw_ferror', lambda f, *_: int(card.names[f] == FOO_APP))
    elif failure == 'write':
        fw.mock('fw_fwrite', write)
    elif failure == 'flush':
        fw.mock('fw_fflush', lambda f, *_: -1 if card.names[f] == backup else 0)
    elif failure == 'sync':
        fw.mock('fw_fsync', lambda fd, *_: -1 if card.names[fd - 100] == backup else 0)
    else:
        refused = FOO_APP if failure == 'close app' else backup
        fw.mock('fw_fclose', lambda f, *_: card.fclose(f) or (-1 if card.names[f] == refused else 0))
    s.click()
    s.run()
    assert s.toasts[-1] == "Can't write to the card" and s.labels() == ['Update']
    assert not card.moves(FOO_APP) and on_card(card) == before


def test_a_failed_restore_keeps_the_old_library_out_of_staging(fw):
    card = Disk(fw, {FOO_APP: b'old executable', b'/mnt/mmc/.foo/lib/x.so': b'old library',
                     b'/mnt/mmc/.q2/store/apps/foo.tag': b'1.0'})
    store_net(fw)
    s = Store(fw, card)
    s.run()
    def rename(a, b, *_):
        if C.string_at(b) == FOO_APP or b'foo.app-old/' in C.string_at(a):
            return -1
        return card.rename(a, b)
    fw.mock('fw_rename', rename)
    s.click()
    s.run()
    assert s.toasts[-1] == 'Check backup in .q2/store'
    fw.mock('fw_rename', card.rename)
    s.click()
    s.run()
    assert s.toasts[-1] == 'Check backup in .q2/store'
    assert card.files[b'/mnt/mmc/.q2/store/foo.app-old/.foo/lib/x.so'] == b'old library'
    assert card.files[FOO_APP] == b'old executable' and not any(b'staging' in k for k in card.files)


# An app whose q2app says needs= brings those apps with it, one install after the other.
NEEDS_LIST = b'me/q2-plex Plex\nme/q2-vault Vault\nme/q2-x X\n'


def one_app(name, needs=b''):
    return {f'.{name}/q2-{name}': b'\x7fELF ' + name.encode(), f'.{name}/q2app': b'name=%s\n' % name.capitalize().encode() + needs}


def needing(fw, plex=b'needs=vault\n', vault=b'', x=b'', installed=(), listed=NEEDS_LIST):
    """The App Store over `listed` with the apps in `installed` already on the card, and each install's zip in turn: Plex's,
    then Vault's. Returns the Store, the card."""
    tags = {b'/mnt/mmc/.q2/store/apps/%s.tag' % n: b'2.0' for n in installed}
    bins = {b'/mnt/mmc/.q2/store/apps/%s.files' % n: b'.%s/q2-%s\n' % (n, n) for n in installed}
    bins.update({b'/mnt/mmc/.%s/q2-%s' % (n, n): b'ELF' for n in installed})
    card = Disk(fw, {SOURCES: listed, **tags, **bins})
    zips = [app_zip(one_app('plex', plex)), app_zip(one_app('vault', vault)), app_zip(one_app('x', x))]
    net = store_net(fw, listed=listed,
                    api=[(0, 200, None, github('2.0', ('app.zip', len(z)))) for z in zips],
                    zip=[(0, 200, None, z) for z in zips])
    s = Store(fw, card)
    s.net = net
    return s, card


def test_an_install_brings_what_it_needs(fw):
    s, card = needing(fw)
    s.run_click()
    assert s.run() == 0 and s.toasts[-2:] == ['Plex is ready in Streaming', 'Also installing Vault, which Plex needs']
    assert s.sh.job == JOB_INSTALL and s.sh.app == 1 and s.sh.chained == 1
    assert s.run() == 0 and s.sh.job == 0 and s.toasts[-1] == 'Vault is ready in Streaming'
    assert s.labels() == ['Installed', 'Installed', 'Install'] and b'/mnt/mmc/.vault/q2-vault' in card.files


def test_an_update_brings_the_needs_it_adds(fw):
    s, card = needing(fw, plex=b'needs=vault\n', installed=[b'plex'])
    card.files[b'/mnt/mmc/.plex/q2app'] = b'name=Plex\n'  # the installed Plex needs nothing yet
    card.files[b'/mnt/mmc/.q2/store/apps/plex.tag'] = b'1.0'  # listed at 2.0: an update
    s.run_click()
    assert s.run() == 0 and s.toasts[-2:] == ['Plex is ready in Streaming', 'Also installing Vault, which Plex needs']
    assert s.sh.job == JOB_INSTALL and s.sh.app == 1 and s.sh.chained == 1
    assert s.run() == 0 and s.sh.job == 0 and b'/mnt/mmc/.vault/q2-vault' in card.files


def test_a_needed_app_already_installed_isn_t_installed_again(fw):
    s, card = needing(fw, installed=[b'vault'])
    s.run_click()
    assert s.run() == 0 and s.sh.job == 0 and s.toasts[-1] == 'Plex is ready in Streaming'


def test_a_needed_app_not_listed_is_skipped(fw):
    s, card = needing(fw, plex=b'needs=nothere\n')
    s.run_click()
    assert s.run() == 0 and s.sh.job == 0 and s.toasts[-1] == 'Plex is ready in Streaming'


@pytest.mark.parametrize('how', ['no network', 'cancelled'])
def test_a_failed_or_cancelled_install_brings_nothing(fw, how):
    s, card = needing(fw)
    s.run_click()
    if how == 'cancelled':
        s.click(1)
    else:
        fw.mock('fw_curl_easy_perform', lambda *_: 7)
    s.run()
    assert s.sh.job == 0 and s.sh.queued == 0 and not [t for t in s.toasts if t.startswith('Also')]


def test_a_chained_install_doesn_t_chain_further(fw):
    s, card = needing(fw, vault=b'needs=x\n')
    s.run_click()
    s.run()
    assert s.sh.job == JOB_INSTALL and s.sh.app == 1
    assert s.run() == 0 and s.sh.job == 0 and s.toasts[-1] == 'Vault is ready in Streaming'
    assert s.labels() == ['Installed', 'Installed', 'Install']


def test_an_app_naming_a_need_twice_installs_it_once(fw):
    s, card = needing(fw, plex=b'needs=vault, vault ,vault\n')
    s.run_click()
    s.run()
    assert s.sh.queued == 0 and s.sh.job == JOB_INSTALL
    s.run()
    assert s.sh.job == 0 and len([t for t in s.toasts if t.startswith('Also')]) == 1


def test_a_need_installed_while_the_first_ends_is_skipped(fw):
    s, card = needing(fw, plex=b'needs=vault,x\n')
    s.run_click()
    s.run()
    assert s.sh.app == 1 and s.sh.queued == 1
    card.files[b'/mnt/mmc/.q2/store/apps/x.tag'] = b'2.0'  # Vault's end finds X installed by now
    s.run()
    assert s.sh.job == 0 and s.toasts[-1] == 'Vault is ready in Streaming'


def test_two_apps_needing_one_install_it_once(fw):
    s, card = needing(fw, x=b'needs=vault\n')
    s.run_click()
    s.run()
    s.run()
    assert s.sh.job == 0 and s.labels() == ['Installed', 'Installed', 'Install']
    s.click(3)
    assert s.run() == 0 and s.sh.job == 0 and s.toasts[-1] == 'X is ready in Streaming'
    assert len([t for t in s.toasts if t.startswith('Also')]) == 1
    assert len([u for u in s.net.urls if u.startswith(b'https://h/')]) == 3  # plex, vault, x: no second vault


def test_a_dropped_needed_app_isn_t_brought_along(fw):
    s, card = needing(fw, listed=b'me/q2-plex Plex\n-me/q2-vault Vault\n')
    s.run_click()
    assert s.run() == 0 and s.sh.job == 0 and s.toasts[-1] == 'Plex is ready in Streaming'


def test_cancelling_a_chained_install_stops_the_chain(fw):
    s, card = needing(fw, plex=b'needs=vault,x\n')
    s.run_click()
    s.run()
    assert s.sh.app == 1 and s.sh.chained == 1 and s.sh.queued == 1
    s.click(2)  # Vault's row
    assert s.sh.cancel == 1 and s.sh.queued == 0
    assert s.run() == 0 and s.sh.job == 0 and s.labels()[2] == 'Install'


def test_an_install_that_fails_part_way_brings_nothing(fw):
    s, card = needing(fw, plex=b'needs=vault\n')
    s.run()
    card.unpack_fails = 1
    s.click(1)
    assert s.run() == 0 and s.sh.job == 0 and s.sh.queued == 0
    assert s.toasts[-1] == "Can't write to the card" and not [t for t in s.toasts if t.startswith('Also')]


@pytest.mark.parametrize('url, reply, said', [(b'https://raw', (7, 0, None), "Can't reach GitHub"),
                                              (b'https://api', (0, 403, None, b'{}'), 'GitHub is busy, try later')])
def test_a_chained_install_without_wifi_or_with_github_busy_doesn_t_start_the_next(fw, url, reply, said):
    s, card = needing(fw, plex=b'needs=vault,x\n')
    s.run_click()
    s.run()
    assert s.sh.app == 1 and s.sh.queued == 1
    s.net.replies[url] = reply
    assert s.run() == 0 and s.sh.job == 0 and s.sh.queued == 0
    assert s.toasts[-1] == said


def test_a_press_with_no_job_running_clears_the_queue(fw):
    s, card = needing(fw, installed=[b'plex'])
    s.run()
    s.sh.queued = 2
    s.click(1)  # Plex's row: arms Remove, starts no job
    assert s.sh.queued == 0 and s.sh.job == 0


def test_a_failed_chained_install_is_followed_by_the_next(fw):
    s, card = needing(fw, plex=b'needs=vault,x\n')
    s.run_click()
    s.run()
    assert s.sh.app == 1 and s.sh.queued == 1
    card.unpack_fails = 1
    unzip = card.unzip

    def once(args):  # Vault's unpack fails, X's doesn't
        r = unzip(args)
        card.unpack_fails = card.unpack_fails and '-l' in args
        return r

    card.unzip = once
    assert s.run() == 0 and s.sh.job == JOB_INSTALL and s.sh.app == 2 and s.sh.chained == 1
    assert s.toasts[-1] == 'Also installing X, which Plex needs'
    assert s.run() == 0 and s.sh.job == 0 and b'/mnt/mmc/.x/q2-x' in card.files


def four(fw, **needs):
    """needing() over Plex, Vault, X and a fourth app, Y. Each install takes the next release and zip in turn, so
    Y's are the fourth: a test installs in the order Plex, Vault, X, Y. The opening check has run."""
    s, card = needing(fw, listed=NEEDS_LIST + b'me/q2-y Y\n', **needs)
    y = app_zip(one_app('y'))
    s.net.replies[b'https://api'].append((0, 200, None, github('2.0', ('app.zip', len(y)))))
    s.net.replies[b'https://h/'].append((0, 200, None, y))
    s.run()
    return s, card


def test_the_install_after_a_chain_is_the_user_s_own_again_and_brings_what_it_needs(fw):
    """The queue (docs/internals.md): a chained install brings nothing of its own, but the chain ends with it. The next
    install pressed is the user's, and the app it needs follows it as Vault followed Plex."""
    s, card = four(fw, x=b'needs=y\n')
    s.click(1)
    assert s.run() == 0 and s.sh.app == 1 and s.sh.chained == 1  # Plex is in; Vault, which it needs, installs
    assert s.run() == 0 and s.sh.job == 0
    s.click(3)
    assert s.run() == 0 and s.toasts[-2:] == ['X is ready in Streaming', 'Also installing Y, which X needs']
    assert s.run() == 0 and s.sh.job == 0 and s.labels() == ['Installed'] * 4


def test_an_app_pressed_while_a_chain_runs_waits_and_the_rest_of_the_chain_still_comes(fw):
    """Only a press with no job running drops the apps still to install. One made while a chained install runs
    waits its turn: the chain's last app first, then the app pressed."""
    s, card = four(fw, plex=b'needs=vault,x\n')
    s.click(1)
    assert s.run() == 0 and s.sh.app == 1 and s.sh.queued == 1  # Vault installs; X is still to come
    s.click(4)
    assert s.sh.queued == 1 and list(s.sh.wait)[:s.sh.waiting] == [3] and s.labels()[3] == 'Waiting…'
    assert s.run() == 0 and s.sh.app == 2 and s.toasts[-1] == 'Also installing X, which Plex needs'
    assert s.run() == 0 and s.sh.job == JOB_INSTALL and s.sh.app == 3 and s.sh.waiting == 0
    assert s.run() == 0 and s.sh.job == 0 and s.labels() == ['Installed'] * 4


# A remove leaves no login behind, even from an app that saves it on its TERM, after 3 s too.
@pytest.mark.parametrize('save_ms', [1000, 3500])
def test_a_remove_leaves_nothing_an_app_saves_on_its_way_out(fw, save_ms):
    card = Disk(fw)
    store_net(fw)
    s = Store(fw, card)
    s.run()
    s.click()
    assert s.run() == 0 and s.toasts == ['Foo is ready in Streaming']
    card.files[b'/tmp/q2-foo'] = b'4321'  # its loop's pid: running
    now, term = [s.seconds * 1000], []

    def app_saves():  # its TERM handler: the login written back, then the app and its loop gone
        if term and now[0] - term[0] >= save_ms and b'/tmp/q2-foo' in card.files:
            card.files[b'/mnt/mmc/.foo/login'] = b'token'
            del card.files[b'/tmp/q2-foo']

    def clock(kind, ts, *_):
        C.c_long.from_address(ts).value, C.c_long.from_address(ts + 8).value = now[0] // 1000, now[0] % 1000 * 1000000

    def usleep(us, *_):
        now[0] += us // 1000
        app_saves()

    def system(cmd):
        if cmd.startswith(b'kill 4321 '):
            term.append(now[0])
        return card.shell(cmd)
    card.system = system
    fw.mock('fw_clock_gettime', clock)
    fw.mock('fw_usleep', usleep)
    s.click()
    s.click()
    assert s.labels() == ['Removing…']
    assert s.run() == 0 and s.toasts[-1] == 'Foo removed' and term
    now[0] = term[0] + 60000  # the app's own time runs on after the remove
    app_saves()
    assert not [k for k in card.files if k.startswith(b'/mnt/mmc/.foo')]


@pytest.mark.parametrize('failure', ['binary', 'folder', 'helper', 'list', 'tag', 'unmounted'])
def test_failed_remove_never_announces_success_and_can_be_retried(fw, failure):
    card = Disk(fw)
    store_net(fw, {**FOO, '.foo/q2app': b'name=Foo\nremoves=foo-helper\nlang=1\n'})
    s = Store(fw, card)
    s.run_click()
    s.run()
    tag, files = (b'/mnt/mmc/.q2/store/apps/foo.' + ext for ext in (b'tag', b'files'))
    font = b'/mnt/data/q2-font.ttf'
    card.files[font] = b'font'
    mounts = card.files[MOUNTS]
    def unlink(p, *_):
        path = C.string_at(p)
        if path == {'binary': FOO_APP, 'list': files, 'tag': tag}.get(failure):
            return -1
        card.files.pop(path, None)
        return 0
    def system(cmd):
        if cmd == b"rm -rf '/mnt/mmc/.foo-helper'" and failure == 'helper':
            return 1
        if cmd == b"rm -rf '/mnt/mmc/.foo'":
            if failure == 'folder':
                return 1
            if failure == 'unmounted':
                card.files[MOUNTS] = b''
                return 0
        return card.shell(cmd)
    fw.mock('fw_unlink', unlink)
    card.system = system
    s.click()
    s.click()
    s.run()
    expected = "Can't write to the card" if failure in ('binary', 'helper') else 'Removal incomplete. Try again'
    assert s.toasts[-1] == expected and 'Foo removed' not in s.toasts
    assert card.files[font] == b'font'
    if failure in ('binary', 'helper'):
        assert FOO_APP in card.files
    if failure != 'tag':
        assert files in card.files
    assert tag in card.files
    card.files[MOUNTS] = mounts
    failure = None
    s.click()
    s.click()
    s.run()
    assert s.toasts[-1] == 'Foo removed'
    assert not card.folder(b'/mnt/mmc/.foo') and files not in card.files and tag not in card.files


# USB storage started during a remove's wait for the app: the card is gone, so nothing is removed and it says so, not
# "Foo removed" with the app still there to start again once the card is back.
def test_a_remove_cut_off_by_usb_storage_says_the_card_was_not_written(fw):
    card = Disk(fw)
    store_net(fw)
    s = Store(fw, card)
    s.run()
    s.click()
    assert s.run() == 0 and s.toasts == ['Foo is ready in Streaming']
    card.files[b'/tmp/q2-foo'] = b'4321'  # its loop's pid: running
    installed = {k for k in card.files if k.startswith(b'/mnt/mmc/')}
    card.log.clear()

    def usleep(*_):  # during the wait: USB storage takes the card, and the app ends
        card.files[MOUNTS] = b'/dev/root / squashfs ro 0 0\n'
        card.files.pop(b'/tmp/q2-foo', None)
    fw.mock('fw_usleep', usleep)
    s.click()
    s.click()
    assert s.run() == 0 and s.toasts[-1] == "Can't write to the card" and s.labels() == ['Installed']
    assert installed <= set(card.files) and not card.of('unlink') and not card.of('rmdir')


# The same for Rockbox: its themes go with it only once the card is known to be there.
def test_a_rockbox_remove_cut_off_by_usb_storage_keeps_the_themes(fw):
    card = Disk(fw, {SOURCES: b'x/q2-rockbox Rockbox\nx/q2-rockbox-themes Rockbox Themes\n',
                     b'/mnt/mmc/.rockbox/rockbox': b'bin', b'/mnt/mmc/.rockbox/wps/a.wps': b'wps',
                     b'/mnt/mmc/.q2/store/apps/rockbox.files': b'.rockbox/rockbox\n', b'/mnt/mmc/.q2/store/apps/rockbox.tag': b'2.0',
                     b'/mnt/mmc/.q2/store/apps/themes.files': b'.rockbox/wps/a.wps\n', b'/mnt/mmc/.q2/store/apps/themes.tag': b'2.0'})
    store_net(fw, {'.rockbox/wps/a.wps': b'wps'})
    s = Store(fw, card, wifi=0)
    s.wifi = 1
    card.files[b'/tmp/q2-rockbox'] = b'4321'  # running
    card.log.clear()

    def usleep(*_):  # during the wait: USB storage takes the card, and the app ends
        card.files[MOUNTS] = b'/dev/root / squashfs ro 0 0\n'
        card.files.pop(b'/tmp/q2-rockbox', None)
    fw.mock('fw_usleep', usleep)
    s.click()
    s.click()
    assert s.run() == 0 and s.toasts[-1] == "Can't write to the card"
    assert not card.of('unlink') and b'/mnt/mmc/.rockbox/wps/a.wps' in card.files


def test_a_cancel_during_the_release_request_downloads_nothing(fw):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    net = store_net(fw)
    s = Store(fw, card, wifi=0)
    s.wifi = 1
    net.during = lambda k: net.urls[-1].startswith(b'https://api') and k == CHUNKS - 1 and s.click()  # as it ends
    s.click()
    assert s.run() == 0 and s.toasts == ['Download cancelled'] and s.labels() == ['Install']
    assert not [u for u in net.urls if u.startswith(b'https://h/')] and sorted(card.files) == [SOURCES, MOUNTS]


def test_a_cancel_while_unpacking_installs_nothing(fw):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    store_net(fw)
    s = Store(fw, card, wifi=0)
    s.wifi = 1
    shell, seen = card.shell, []

    def system(cmd):
        if cmd.startswith(b'busybox unzip -l'):  # the download checked: pressed as the row says so
            s.wait()
            seen.append(s.labels())
            s.click()
            seen.append(s.labels())
        return shell(cmd)
    card.system = system
    s.click()
    assert s.run() == 0 and seen == [['Unpacking…'], ['Cancelling…']]
    assert s.toasts == ['Download cancelled'] and s.labels() == ['Install']
    assert not card.moves(b'/mnt/mmc/.foo/') and sorted(card.files) == [SOURCES, MOUNTS]  # nothing placed, no staging left


ROOM = 64 << 20  # left free beyond what a download or an unpack needs


@pytest.mark.parametrize('case, said', [
    (dict(api=(0, 404, None, b'{}')), 'No update for this build'),
    (dict(api=(0, 403, None, b'{}')), 'GitHub is busy, try later'),
    (dict(api=(0, 429, None, b'{}')), 'GitHub is busy, try later'),
    (dict(api=(7, 0, None)), "Can't reach GitHub"),
    (dict(zip=(0, 404, None, b'Not Found')), 'No update for this build'),
    (dict(zip=(28, 200, None, b'PK partial')), "Can't reach GitHub"),
    (dict(zip=(0, 503, None, b'')), 'GitHub is busy, try later'),
    (dict(zip=(0, 429, None, b'')), 'GitHub is busy, try later'),
    (dict(size=1), 'The download is not a usable app'),  # a valid zip with the right digest but the wrong size
    (dict(files={'INSTALL.txt': b'x', 'other/q2-foo': b'y'}), 'The download is not a usable app'),
    (dict(files={**FOO, '.foo/../x': b'up'}), 'The download is not a usable app'),
    (dict(unpack=1), "Can't write to the card"),
    (dict(free=ROOM, size=1), 'Needs 1 MB more space'),  # no room for the zip
    (dict(free=ROOM + (1 << 20), files={'.foo/q2-foo': bytes(8 << 20)}), 'Needs 7 MB more space'),  # nor for what it unpacks to
])
def test_an_install_that_fails_says_why_and_leaves_the_card_alone(fw, case, said):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    card.unpack_fails = case.get('unpack', 0)
    store_net(fw, case.get('files', FOO), **{k: v for k, v in case.items() if k in ('api', 'zip', 'size')})
    s = Store(fw, card, wifi=0, free=case.get('free', 1 << 30))
    s.online_click()
    assert s.run() == 0 and s.toasts == [said] and s.labels() == ['Install']
    assert sorted(card.files) == [SOURCES, MOUNTS]


@pytest.mark.refusal('addon:hash')
def test_a_zip_that_isnt_the_one_the_release_s_digest_names_is_never_unpacked(fw):
    """A sound zip of the release's size, with one other byte in the app: nothing is listed, unpacked or kept."""
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    other = app_zip({**FOO, '.foo/q2-foo': b'\x7fELF fox'})
    assert len(other) == len(app_zip(FOO))
    store_net(fw, zip=(0, 200, None, other))
    s = Store(fw, card, wifi=0)
    s.online_click()
    assert s.run() == 0 and s.toasts == ['The download is not a usable app'] and s.labels() == ['Install']
    assert sorted(card.files) == [SOURCES, MOUNTS] and not [c for c, in card.of('system') if b'unzip' in c]


@pytest.mark.parametrize('failure', ['write', 'close', 'read'])
def test_an_app_zip_io_error_stops_before_unpacking(fw, failure):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    part = f'{STAGING}/foo.part'.encode()
    if failure == 'write':
        fw.mock('fw_ferror', lambda f, *_: int(card.names[f] == part and f in card.writing))
    elif failure == 'close':
        def close(f, *_):
            failed = card.names[f] == part and f in card.writing
            card.fclose(f)
            return -1 if failed else 0
        fw.mock('fw_fclose', close)
    else:
        fw.mock('fw_fopen', lambda path, mode, *_: 0 if C.string_at(path) == part and b'r' in C.string_at(mode) else card.fopen(path, mode))
    store_net(fw)
    s = Store(fw, card, wifi=0)
    s.online_click()
    assert s.run() == 0 and s.toasts == ["Can't write to the card"] and sorted(card.files) == [SOURCES, MOUNTS]
    assert not any(b'unzip' in cmd for cmd in card.commands())


def test_a_release_whose_zip_has_no_digest_installs_as_before(fw):
    """A zip uploaded before GitHub recorded digests."""
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    store_net(fw, api=(0, 200, None, github('2.0', ('app.zip', len(app_zip(FOO))))))
    s = Store(fw, card, wifi=0)
    s.online_click()
    assert s.run() == 0 and s.toasts == ['Foo is ready in Streaming'] and card.files[FOO_APP] == FOO['.foo/q2-foo']


def test_rockbox_installs_keeping_its_config_and_says_where_its_row_is(fw):
    card = Disk(fw, {SOURCES: b'x/q2-rockbox Rockbox\n', b'/mnt/mmc/.rockbox/config.cfg': b'mine'})
    store_net(fw, {'.rockbox/rockbox': b'bin', '.rockbox/config.cfg': b'defaults', '.rockbox/fonts/a.fnt': b'font'},
              listed=b'x/q2-rockbox Rockbox\n')
    s = Store(fw, card, wifi=0)
    s.online_click()
    # its q2app (row=library) isn't in this zip: the generic toast's place is Streaming's, as for any app without one
    assert s.run() == 0 and s.toasts == ['Rockbox is ready in Streaming'] and s.labels() == ['Installed']
    assert card.files[b'/mnt/mmc/.rockbox/config.cfg'] == b'mine' and card.files[b'/mnt/mmc/.rockbox/rockbox'] == b'bin'
    assert card.moves(b'/mnt/mmc/.rockbox/') == [b'/mnt/mmc/.rockbox/fonts/a.fnt', b'/mnt/mmc/.rockbox/rockbox']


def test_failed_shared_file_removal_stops_before_the_parent_app(fw):
    before = {SOURCES: b'x/q2-rockbox Rockbox\nx/q2-rockbox-themes Rockbox Themes\n',
              b'/mnt/mmc/.rockbox/rockbox': b'bin', b'/mnt/mmc/.rockbox/wps/a.wps': b'wps',
              b'/mnt/mmc/.q2/store/apps/rockbox.files': b'.rockbox/rockbox\n', b'/mnt/mmc/.q2/store/apps/rockbox.tag': b'2.0',
              b'/mnt/mmc/.q2/store/apps/themes.files': b'.rockbox/wps/a.wps\n', b'/mnt/mmc/.q2/store/apps/themes.tag': b'2.0'}
    card = Disk(fw, before)
    s = Store(fw, card, wifi=0)
    fw.mock('fw_unlink', lambda *_: -1)
    s.click(1)
    s.click(1)
    s.run()
    assert s.toasts[-1] == "Can't write to the card" and s.labels() == ['Installed', 'Installed']
    assert {k: card.files[k] for k in before} == before


def test_rockbox_stays_while_one_of_its_themes_files_can_t_go(fw):
    """docs/internals.md: removing Rockbox stops if its themes could not be removed first."""
    before = {SOURCES: b'x/q2-rockbox Rockbox\nx/q2-rockbox-themes Rockbox Themes\n',
              b'/mnt/mmc/.rockbox/rockbox': b'bin', b'/mnt/mmc/.rockbox/wps/a.wps': b'wps',
              b'/mnt/mmc/.q2/store/apps/rockbox.files': b'.rockbox/rockbox\n', b'/mnt/mmc/.q2/store/apps/rockbox.tag': b'2.0',
              b'/mnt/mmc/.q2/store/apps/themes.files': b'.rockbox/wps/a.wps\n', b'/mnt/mmc/.q2/store/apps/themes.tag': b'2.0'}
    card = Disk(fw, before)
    s = Store(fw, card, wifi=0)
    fw.mock('fw_unlink', lambda p, *_: -1 if C.string_at(p).endswith(b'.wps') else card.files.pop(C.string_at(p), None) and 0)
    s.click(1)
    s.click(1)
    s.run()
    assert s.toasts[-1] == "Can't write to the card" and s.labels() == ['Installed', 'Installed']
    assert {k: card.files.get(k) for k in before} == before


def test_the_themes_come_with_rockbox_and_go_before_it(fw):
    card = Disk(fw, {SOURCES: b'x/q2-rockbox Rockbox\nx/q2-rockbox-themes Rockbox Themes\n',
                     b'/mnt/mmc/.rockbox/rockbox': b'bin', b'/mnt/mmc/.rockbox/fonts/a.fnt': b'font',
                     b'/mnt/mmc/.q2/store/apps/rockbox.files': b'.rockbox/rockbox\n.rockbox/fonts/a.fnt\n',
                     b'/mnt/mmc/.q2/store/apps/rockbox.tag': b'2.0'})
    store_net(fw, {'.rockbox/wps/a.wps': b'wps', '.rockbox/fonts/a.fnt': b'font'}, listed=card.files[SOURCES])
    s = Store(fw, card, wifi=0)
    assert s.labels() == ['Installed', 'Install']
    s.online_click(2)
    assert s.run() == 0 and s.toasts == ["Rockbox Themes are ready in Rockbox's Theme Settings"]
    assert s.labels() == ['Installed', 'Installed'] and card.files[b'/mnt/mmc/.rockbox/wps/a.wps'] == b'wps'
    s.click(1)
    assert s.labels()[0] == 'Press again to remove'  # the shared folder stays
    s.click(1)
    assert s.run() == 0 and s.toasts[-1] == 'Rockbox removed'
    gone = [e[1] for e in card.log if e[0] == 'unlink']
    assert gone.index(b'/mnt/mmc/.rockbox/wps/a.wps') < gone.index(b'/mnt/mmc/.rockbox/rockbox')  # the themes first
    # both apps' files, lists and tags gone: the card holds its list alone
    assert sorted(k for k in card.files if k.startswith(b'/mnt/mmc/')) == [SOURCES]
    assert s.labels() == ['Install']  # and the themes' row with Rockbox


def test_another_app_s_remove_leaves_rockbox_and_its_themes(fw):
    rockbox = {b'/mnt/mmc/.rockbox/rockbox': b'bin', b'/mnt/mmc/.rockbox/wps/a.wps': b'wps',
               b'/mnt/mmc/.q2/store/apps/rockbox.files': b'.rockbox/rockbox\n', b'/mnt/mmc/.q2/store/apps/rockbox.tag': b'2.0',
               b'/mnt/mmc/.q2/store/apps/themes.files': b'.rockbox/wps/a.wps\n', b'/mnt/mmc/.q2/store/apps/themes.tag': b'2.0'}
    card = Disk(fw, {SOURCES: b'x/q2-rockbox Rockbox\nx/q2-rockbox-themes Rockbox Themes\nme/q2-foo Foo\n', **rockbox,
                     FOO_APP: b'bin', b'/mnt/mmc/.q2/store/apps/foo.files': b'.foo/q2-foo\n', b'/mnt/mmc/.q2/store/apps/foo.tag': b'2.0'})
    s = Store(fw, card, wifi=0)
    assert s.labels() == ['Installed', 'Installed', 'Installed']  # Foo, Rockbox, Rockbox Themes: by name
    s.click(1)
    s.click(1)
    assert s.run() == 0 and s.toasts[-1] == 'Foo removed' and FOO_APP not in card.files
    assert {path: card.files.get(path) for path in rockbox} == rockbox  # the themes go with Rockbox alone
    assert s.labels() == ['Install', 'Installed', 'Installed']


def test_removing_an_ordinary_app_leaves_the_language_in_use(fw):
    """docs/internals.md: only a Remove of an app with lang=1 deletes the copies the menus are drawn from."""
    Config(fw, LANG=b'de')
    copies = {b'/mnt/data/q2-lang-de.tsv': b'#', b'/mnt/data/q2-font.ttf': b'ttf'}
    pack = {b'/mnt/mmc/.german/q2-german': b'bin', b'/mnt/mmc/.german/q2app': b'name=German\nlang=1\n'}
    tags = {b'/mnt/mmc/.q2/store/apps/%s.tag' % a: b'2.0' for a in (b'foo', b'german')}
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\nme/q2-german German\n', FOO_APP: b'bin', **pack, **tags, **copies})
    s = Store(fw, card, wifi=0)
    s.click(1)
    s.click(1)
    assert s.run() == 0 and s.toasts[-1] == 'Foo removed' and FOO_APP not in card.files
    assert {k: card.files.get(k) for k in copies} == copies
    s.click(2)
    s.click(2)
    assert s.run() == 0 and s.toasts[-1] == 'German removed' and not copies.keys() & card.files.keys()


def test_the_themes_pressed_once_rockbox_left_the_card_ask_for_it(fw):
    card = Disk(fw, {SOURCES: b'x/q2-rockbox Rockbox\nx/q2-rockbox-themes Rockbox Themes\n', b'/mnt/mmc/.rockbox/rockbox': b'bin'})
    s = Store(fw, card, wifi=0)
    assert len(s.labels()) == 2  # Rockbox and its themes
    del card.files[b'/mnt/mmc/.rockbox/rockbox']
    s.online_click(2)
    assert s.toasts == ['Install Rockbox first'] and s.sh.job == 0


def test_a_job_that_can_t_start_says_so_and_the_row_stays(fw):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    s = Store(fw, card, wifi=0, thread=11)
    s.online_click()
    assert s.toasts == ["Can't start the download"] and s.sh.job == 0 and not s.sh.running and s.labels() == ['Install']


# No byte a peer chooses is the shell's. Of a list's line only the id reaches a command (1 to 15 of a-z0-9-, there after
# a "/" or its folder's ".", so a leading "-" starts no word); the names in a zip reach none: find's lines are renamed
# and unlinked, never run. Each value as an app's id, its repo's whole name, its owner, the name shown and a file in
# Foo's zip; then each ASCII byte an id may not hold, inside one, a line each.
@pytest.mark.parametrize('put', [
    *(where % value for where in ('me/q2-%s Evil', 'me/%s Evil', '%s/q2-evil Evil', 'me/q2-evil %s', '.foo/%s')
      for value in ("'; reboot #", '$(reboot)', '`reboot`', '.', '..', '../x', '-rf', 'a\nreboot', 'a reboot', 'a"reboot', "a'reboot")),
    '\n'.join(f'me/q2-a{chr(c)}z Evil' for c in range(1, 128) if not re.match('[a-z0-9-]', chr(c)))],
    ids=lambda put: None if len(put) < 40 else 'every other byte')
@pytest.mark.hostile('netupdate.c:unzip', 'netupdate.c:shelf_place', 'netupdate.c:shelf_remove')
def test_only_a_checked_id_reaches_the_shell_from_a_list_or_a_zip(fw, put):
    """The list and the zip as fetched, each app the page then lists installed and removed, and every command read as
    system() got it."""
    entry = put.startswith('.foo/')
    files = {f'.{app}/q2-{app}': b'bin' for app in ('foo', 'evil', 'a', '-rf')}  # a folder for each id a line here comes to
    if entry:
        files[put] = b'x'
    card = Disk(fw)
    store_net(fw, files, listed=(b'' if entry else put.encode() + b'\n') + b'me/q2-foo Foo\n')
    s = Store(fw, card)
    s.run()
    for r in range(1, s.sh.rows):
        s.click(r)
        s.run()
        if s.labels()[r - 1] == 'Installed':
            s.click(r)
            s.click(r)
            s.run()
    shell = [re.escape(c).replace('ID', '([a-z0-9-]{1,15})', 1).replace('ID', r'\1') for c in (
        f'rm -rf {STAGING}', 'sync',
        f"busybox unzip -l -qq {STAGING}/ID.part '.ID/*' -x '*/._*'  > {STAGING}/ID.list",
        f"busybox unzip -o -qq -d {STAGING}/ID {STAGING}/ID.part '.ID/*' -x '*/._*' ",
        f'cd {STAGING}/ID && find .ID -type f > {STAGING}/ID.files', "rm -rf '/mnt/mmc/.ID'")]
    ran = [c.decode() for c in card.commands()]
    assert not [c for c in ran if not any(re.fullmatch(form, c) for form in shell)]
    if entry and '..' in put.split('/'):  # a ".." entry refuses the whole zip (shelf_unpacked): listed, nothing unpacked
        assert s.toasts == ['The download is not a usable app'] and len(ran) == 3 and ran[1].startswith('busybox unzip -l ')
    elif not (entry and '\n' in put):  # a zip's name with a newline (no FAT card holds one) is held to the forms alone; else
        # Foo went in and out, so each call was made; a zip's file with it, moved by its name
        foo = s.toasts.index('Foo is ready in Streaming')  # its row's place is its name's
        assert s.toasts[foo:foo + 2] == ['Foo is ready in Streaming', 'Foo removed']
        assert all(any(re.fullmatch(form, c) for c in ran) for form in shell)
        assert not entry or (b'/mnt/mmc/' + put.encode()) in card.moves(b'/mnt/mmc/.foo/')
    # -rf, the one value that is an id, goes the whole way too
    assert ("rm -rf '/mnt/mmc/.-rf'" in ran) == (put in ('me/q2--rf Evil', 'me/-rf Evil'))


def test_the_tabs_split_the_list_and_previous_and_next_switch_them(fw):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n[Games]\nyou/q2-bar Bar\n'})
    store_net(fw)
    fw.mock('widget_factory_create_widget', lambda *_: 88)  # the strip
    s = Store(fw, card, wifi=0)
    assert s.sh.tab == 0 and s.labels() == ['Install'] and s.details() == ['me'] and s.props[(88, '_tab')] == 0
    key = fw.fn('store_tabs_key', C.c_int, C.c_void_p, C.c_uint)
    assert key(77, O['KEY_FWD_BTN']) == 1 and s.sh.tab == 1 and s.details() == ['you'] and s.props[(88, '_tab')] == 1  # Next: Games
    assert key(77, O['KEY_FWD_BTN']) == 1 and s.sh.tab == 2 and s.details() == [] and s.props[(88, '_tab')] == 2  # Themes
    assert key(77, O['KEY_FWD_BTN']) == 1 and s.sh.tab == 2  # Next again stays
    assert key(66, O['KEY_BACK_BTN']) == 0 and s.sh.tab == 2  # another page's
    assert key(77, O['KEY_CENTER']) == 0  # Centre is the list's
    assert key(77, O['KEY_BACK_BTN']) == 1 and s.sh.tab == 1 and s.details() == ['you']  # Previous: Games
    assert key(77, O['KEY_BACK_BTN']) == 1 and s.sh.tab == 0 and s.details() == ['me']  # Previous: Apps
    assert key(77, O['KEY_BACK_BTN']) == 1 and s.sh.tab == 0  # Previous again stays
    s.close()
    assert key(77, O['KEY_BACK_BTN']) == 0  # closed


def sheet(w=320, h=320, seed=b''):
    """The PNG header through the end of IHDR, then the bytes that distinguish these test sheets."""
    return b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR' + w.to_bytes(4, 'big') + h.to_bytes(4, 'big') + b'\x08\x06\0\0\0' + seed


def icon_list(png, *repos):
    return b''.join(r + b'\n' for r in (*repos, sha(png).encode()))


def row_icons(s):
    return [s.props.get((s.sh.row[r], '_icon')) for r in range(s.sh.rows)]


ICONS = b'/mnt/mmc/.q2/store/icons'
OLD_ICONS = {ICONS + b'.png': sheet(seed=b'old'), ICONS + b'.list': icon_list(sheet(seed=b'old'), b'me/q2-foo')}


def test_store_icons_follow_the_repo_across_sorting_and_tabs(fw):
    card = Disk(fw, {SOURCES: b'me/q2-z Zed\nme/q2-a Alpha\n[Games]\nyou/q2-g Game\n', ICONS + b'.png': sheet(),
                     ICONS + b'.list': icon_list(sheet(), b'you/q2-g', b'me/q2-z', b'other/q2-a')})
    s = Store(fw, card, wifi=0)
    assert row_icons(s) == [None, 0, 2]  # Check for Updates, fallback for a different owner, Zed
    reads = [p for p in card.names.values() if p.startswith(ICONS)]
    fw.fn('shelf_tab', None, C.c_int)(1)
    assert row_icons(s) == [None, 1]
    assert reads and [p for p in card.names.values() if p.startswith(ICONS)] == reads
    assert len(fw.calls('image_manager_unload_bitmap_by_name')) == 1


def test_usb_clears_icon_indexes_on_the_open_page_and_the_other_tab(fw):
    app, game = b'me/q2-foo', b'you/q2-g'
    old, new = sheet(seed=b'old'), sheet(seed=b'new')
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n[Games]\nyou/q2-g Game\n', ICONS + b'.png': old,
                     ICONS + b'.list': icon_list(old, app, game)})
    s = Store(fw, card, wifi=0)
    assert row_icons(s) == [None, 1]
    fw.fn('card_away', None)()
    card.files.update({ICONS + b'.png': new, ICONS + b'.list': icon_list(new, game, app)})
    assert row_icons(s) == [None, -1] and s.labels() == ['Install']
    x = fw.fn('page_x', C.c_int)()
    assert [a[1] for _, a in fw.calls('widget_move_resize') if a[0] == s.sh.row[1]][-2:] == [x, x]
    s.props.clear()  # new widgets on the next tab
    fw.fn('shelf_tab', None, C.c_int)(1)
    assert row_icons(s) == [None, None]
    s.close()
    s.open()
    assert row_icons(s) == [None, 1]
    fw.fn('shelf_tab', None, C.c_int)(0)
    assert row_icons(s) == [None, 2]


@pytest.mark.parametrize('png', [None, b'<html>', sheet(w=2000), sheet(w=280), sheet(h=0), sheet(h=41), sheet(h=1040),
                                 sheet()[:24], sheet().replace(b'PNG', b'PXX'), sheet()[:25] + b'\x03\0\0\0'])
def test_rows_have_no_icon_without_a_sheet_demo_can_draw(fw, png):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n', ICONS + b'.list': icon_list(png or sheet(), b'me/q2-foo'),
                     **({ICONS + b'.png': png} if png else {})})
    assert row_icons(Store(fw, card, wifi=0)) == [None, None]


@pytest.mark.parametrize('replaced', [b'.png', b'.list'])
def test_an_interrupted_refresh_cannot_show_another_sheets_icons_offline(fw, replaced):
    new = sheet(seed=b'new')
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n', **OLD_ICONS})
    card.files[ICONS + replaced] = new if replaced == b'.png' else icon_list(new, b'me/q2-bar', b'me/q2-foo')
    assert row_icons(Store(fw, card, wifi=0)) == [None, None]


@pytest.mark.parametrize('count,cached', [(7, False), (8, False), (7, True), (8, True)])
def test_icon_zero_leaves_seven_places_in_the_first_row(fw, count, cached):
    png = sheet(h=40)
    old = png if cached else sheet(seed=b'old')
    repos = [b'me/q2-%d' % i for i in range(count - 1)] + [b'me/q2-foo']
    listed = icon_list(png, *repos)
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n', ICONS + b'.png': old, ICONS + b'.list': icon_list(old, b'me/q2-foo')})
    net = store_net(fw)
    net.replies = {ICONS_URL + b'.list': (0, 200, None, listed), ICONS_URL + b'.png': (0, 200, None, png), **net.replies}
    s = Store(fw, card)
    s.run()
    assert net.urls.count(ICONS_URL + b'.png') == (0 if cached else 1)
    assert row_icons(s) == [None, 7 if count == 7 else 1]
    assert card.files[ICONS + b'.png'] == (png if count == 7 else old)
    s.close()
    s.wifi = 0
    s.props.clear()
    card.files[ICONS + b'.list'], card.files[ICONS + b'.png'] = listed, png
    s.open()
    assert row_icons(s) == [None, 7 if count == 7 else None]


def test_a_check_hides_icons_on_existing_rows_and_new_tabs_until_it_finishes(fw):
    listed = b'me/q2-foo Foo\n[Games]\nyou/q2-g Game\n'
    old, new = sheet(seed=b'old'), sheet(seed=b'new')
    card = Disk(fw, {SOURCES: listed, ICONS + b'.png': old, ICONS + b'.list': icon_list(old, b'me/q2-foo', b'you/q2-g')})
    net = store_net(fw, listed=listed)
    net.replies = {ICONS_URL + b'.list': (0, 200, None, icon_list(new, b'you/q2-g', b'me/q2-foo').rstrip(b'\n')),
                   ICONS_URL + b'.png': (0, 200, None, new), **net.replies}
    s = Store(fw, card, wifi=0)
    assert row_icons(s) == [None, 1]
    s.online_click(0)
    assert s.sh.job == JOB_CHECK and row_icons(s) == [None, -1]
    x = fw.fn('page_x', C.c_int)()
    assert [a[1] for _, a in fw.calls('widget_move_resize') if a[0] == s.sh.row[1]][-2:] == [x, x]
    s.props.clear()  # new widgets on the next tab
    fw.fn('shelf_tab', None, C.c_int)(1)
    assert row_icons(s) == [None, None]
    s.run()
    assert row_icons(s) == [None, 1] and card.files[ICONS + b'.png'] == new
    assert (ICONS + b'.png',) in card.of('fsync') and (ICONS + b'.list',) in card.of('fsync')
    assert ICONS + b'.list.old' not in card.files


def test_a_check_fetches_the_icons_once_and_again_only_for_a_new_sheet(fw):
    old, new = sheet(seed=b'old'), sheet(seed=b'new')
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    net = store_net(fw)
    replies = net.replies

    def check(png, *repos):
        net.replies = {ICONS_URL + b'.list': (0, 200, None, icon_list(png, *repos)), ICONS_URL + b'.png': (0, 200, None, png), **replies}
        del net.urls[:]
        s.props.clear()
        s.run()
        icons = row_icons(s)
        s.close()
        s.seconds += 601
        s.props.clear()
        opens = list(card.names.values()).count(ICONS + b'.png')
        s.open()
        assert list(card.names.values()).count(ICONS + b'.png') == opens  # the check will read it
        return [u for u in net.urls if u.startswith(ICONS_URL)], icons
    s = Store(fw, card)
    assert row_icons(s) == [None, None]  # none on the card yet
    both = [ICONS_URL + b'.list', ICONS_URL + b'.png']
    assert check(old, b'me/q2-foo') == (both, [None, 1])
    assert s.sh.job == JOB_CHECK and row_icons(s) == [None, None]  # no old sheet loaded just to hide it
    writes = len(card.of('rename'))
    assert check(old, b'me/q2-foo') == (both[:1], [None, 1])  # the card's is the one the list names
    assert not [dst for _, dst in card.of('rename')[writes:] if dst.startswith(ICONS)]
    assert check(old, b'me/q2-bar', b'me/q2-foo') == (both[:1], [None, 2])  # only the mapping changed
    unloads = len(fw.calls('image_manager_unload_bitmap_by_name'))
    assert check(new, b'me/q2-bar', b'me/q2-foo') == (both, [None, 2])
    assert card.files[ICONS + b'.png'] == new and len(fw.calls('image_manager_unload_bitmap_by_name')) > unloads
    assert ICONS + b'.tmp' not in card.files


@pytest.mark.parametrize('ext,limit', [(b'.list', 16 << 10), (b'.png', 1 << 20)])
def test_oversized_artwork_stops_writing_and_the_check_still_finds_updates(fw, ext, limit):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n', **installed_tags(b'foo'), **OLD_ICONS})
    net = store_net(fw)
    png = sheet(seed=b'x' * limit)
    listed = b'x' * (limit + 1) if ext == b'.list' else icon_list(png, b'me/q2-foo')
    net.replies = {ICONS_URL + b'.list': (0, 200, None, listed), ICONS_URL + b'.png': (0, 200, None, png), **net.replies}
    timeouts = []
    net.only, net.during = ICONS_URL + ext, lambda k: timeouts.append(net.opts.get(13))
    s = Store(fw, card)
    s.run()
    assert len(card.written[JSON_PATH if ext == b'.list' else ICONS + b'.tmp']) <= limit
    assert set(timeouts) == {15} and s.sh.checked and s.sh.next[0].latest == b'2.0'
    assert {k: v for k, v in card.files.items() if k.startswith(ICONS)} == OLD_ICONS


@pytest.mark.parametrize('listed,png', [
    ((0, 404, None, b'none'), (0, 200, None, sheet(seed=b'new'))),
    ((0, 200, None, b''), (0, 200, None, sheet(seed=b'new'))),
    ((0, 200, None, icon_list(sheet(w=280), b'me/q2-foo')), (0, 200, None, sheet(w=280))),
    ((0, 200, None, icon_list(sheet()[:24], b'me/q2-foo')), (0, 200, None, sheet()[:24])),
    (None, (0, 404, None, b'404: Not Found')),
    (None, (0, 404, None, sheet(seed=b'new'))),
    (None, (28, 200, None, sheet(seed=b'new'))),
    (None, (28, 200, None, sheet(seed=b'ne'))),           # cut short
    (None, (0, 200, None, sheet(seed=b'other'))),         # not the one the list names: a stale copy of either
])
def test_a_failed_icon_fetch_keeps_the_cards_icons(fw, listed, png):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n', **OLD_ICONS})
    net = store_net(fw)
    net.replies = {ICONS_URL + b'.list': listed or (0, 200, None, icon_list(sheet(seed=b'new'), b'me/q2-bar', b'me/q2-foo')),
                   ICONS_URL + b'.png': png, **net.replies}
    s = Store(fw, card)
    s.props.clear()  # the rows built at the check's end are new widgets
    s.run()
    assert row_icons(s) == [None, 1] and {k: v for k, v in card.files.items() if k.startswith(ICONS)} == OLD_ICONS
    assert s.sh.checked and s.labels() == ['Install']  # the check itself went well


@pytest.mark.parametrize('bad', [
    icon_list(sheet(seed=b'old'), b'me/q2-bar') + b'me/q2-foo\n',
    icon_list(sheet(seed=b'new'), b'me/q2-bar') + b'\n',
    b'me/q2-bar\nextra' + icon_list(sheet(seed=b'new')),
    icon_list(sheet(seed=b'new'), b'me/q2-bar') + b'\0trailing data',
    icon_list(sheet(seed=b'old')) + icon_list(sheet(seed=b'new'), b'me/q2-foo'),
    icon_list(sheet(seed=b'new'), b'', b'me/q2-foo'),
    b'me/q2-bar\n' + b'z' * 64,
    b'me/q2-bar\nme/q2-foo' + sha(sheet(seed=b'new')).encode(),  # no line's end after the last repo
    b'nobody\n' + sha(sheet(seed=b'new')).encode(),
    icon_list(sheet(seed=b'new'), b'me/q2-bar', b'# me/q2-foo'),  # a commented-out line, so a bad owner
    icon_list(sheet(seed=b'new'), b'me/q2-bar', b'me/q2-foo Foo'),  # a display name, so a bad repo
])
def test_only_a_digest_on_its_own_last_line_can_name_a_sheet(fw, bad):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n', **OLD_ICONS})
    net = store_net(fw)
    net.replies = {ICONS_URL + b'.list': (0, 200, None, bad), ICONS_URL + b'.png': (0, 200, None, sheet(seed=b'new')), **net.replies}
    s = Store(fw, card)
    s.run()
    assert ICONS_URL + b'.png' not in net.urls
    assert row_icons(s) == [None, 1] and {k: v for k, v in card.files.items() if k.startswith(ICONS)} == OLD_ICONS


@pytest.mark.parametrize('fail', ['open', 'write', 'flush', 'close', 'sync', 'backup', 'directory', 'sheet', 'restore'])
def test_a_sheet_that_cannot_move_into_place_restores_the_old_list(fw, fail):
    new = sheet(seed=b'new')
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n', **OLD_ICONS})
    net = store_net(fw)
    net.replies = {ICONS_URL + b'.list': (0, 200, None, icon_list(new, b'me/q2-bar', b'me/q2-foo')),
                   ICONS_URL + b'.png': (0, 200, None, new), **net.replies}
    def rename(a, b, *_):
        dest = C.string_at(b)
        if fail == 'backup' and dest == ICONS + b'.list.old':
            return -1
        if fail in ('sheet', 'restore') and dest == ICONS + b'.png':
            assert ICONS + b'.list' not in card.files
            return -1
        if fail == 'restore' and dest == ICONS + b'.list':
            return -1
        return card.rename(a, b)
    fw.mock('fw_rename', rename)
    if fail == 'open':
        fw.mock('fw_fopen', lambda p, mode, *_: 0 if C.string_at(p) == ICONS + b'.tmp' else card.fopen(p, mode))
    elif fail in ('write', 'flush'):
        fw.mock('fw_ferror' if fail == 'write' else 'fw_fflush',
                lambda f, *_: int(f in card.writing and card.names[f] == ICONS + b'.tmp'))
    elif fail == 'close':
        def close(f, *_):
            failed = f in card.writing and card.names[f] == ICONS + b'.tmp'
            card.fclose(f)
            return -1 if failed else 0
        fw.mock('fw_fclose', close)
    elif fail in ('sync', 'directory'):
        path = ICONS + b'.tmp' if fail == 'sync' else b'/mnt/mmc/.q2/store'
        fw.mock('fw_fsync', lambda fd, *_: -1 if card.names[fd - 100] == path else 0)
    s = Store(fw, card)
    s.props.clear()  # the rows built at the check's end are new widgets
    s.run()
    kept = dict(OLD_ICONS)
    if fail == 'restore':
        kept[ICONS + b'.list.old'] = kept.pop(ICONS + b'.list')
    assert row_icons(s) == [None, None if fail == 'restore' else 1]
    assert {k: v for k, v in card.files.items() if k.startswith(ICONS)} == kept


def test_a_failed_icon_list_write_reuses_the_new_sheet_at_the_next_check(fw):
    new = sheet(seed=b'new')
    listed = icon_list(new, b'me/q2-bar', b'me/q2-foo')
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n', **installed_tags(b'foo'), **OLD_ICONS})
    net = store_net(fw)
    net.replies = {ICONS_URL + b'.list': (0, 200, None, listed), ICONS_URL + b'.png': (0, 200, None, new), **net.replies}
    fw.mock('fw_rename', lambda a, b, *_: -1 if C.string_at(b) == ICONS + b'.list' else card.rename(a, b))
    s = Store(fw, card)
    assert s.run() == 0 and s.labels() == ['Update'] and row_icons(s)[-1] is None
    assert {k: v for k, v in card.files.items() if k.startswith(ICONS)} == {ICONS + b'.png': new}
    fw.mock('fw_rename', card.rename)
    s.close()
    s.seconds += 601
    s.open()
    assert s.run() == 0 and s.labels() == ['Update'] and row_icons(s)[-1] == 2
    assert card.files[ICONS + b'.list'] == listed and net.urls.count(ICONS_URL + b'.png') == 1


@pytest.mark.parametrize('corrupt', [False, True])
def test_a_failed_final_sync_publishes_the_list_only_if_the_sheet_still_matches(fw, corrupt):
    new = sheet(seed=b'new')
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n', **OLD_ICONS})
    net = store_net(fw)
    listed = icon_list(new, b'me/q2-bar', b'me/q2-foo')
    net.replies = {ICONS_URL + b'.list': (0, 200, None, listed), ICONS_URL + b'.png': (0, 200, None, new), **net.replies}
    def sync(fd, *_):
        if card.names[fd - 100] == ICONS + b'.png':
            if corrupt:
                card.files[ICONS + b'.png'] = sheet(seed=b'damaged')
            return -1
        return 0
    fw.mock('fw_fsync', sync)
    s = Store(fw, card)
    s.props.clear()
    s.run()
    assert card.files.get(ICONS + b'.list') == (None if corrupt else listed)
    assert row_icons(s) == [None, None if corrupt else 2]


def test_the_repos_icon_list_names_its_sheet(fw):
    """What a Q2 fetches: a square per line after square zero, eight across, then the sheet's SHA-256. A new or
    redrawn icon needs that line changed, or no Q2 takes the sheet."""
    art = host.ROOT/'assets/icons'
    png, data = (art/'store.png').read_bytes(), (art/'store.list').read_bytes()
    *repos, digest = data.removesuffix(b'\n').split(b'\n')
    assert len(data) <= 16 << 10 and digest.decode() == sha(png)
    assert len(set(repos)) == len(repos) and all(re.fullmatch(rb'[^\s/]+/[^\s/]+', r) for r in repos)
    height = 40 * (1 + len(repos)//8)
    assert png.startswith(sheet(320, height)) and height <= 1024 and len(png) <= 1 << 20  # 8-bit RGBA; sheet_squares' limits
    card = Disk(fw, {SOURCES: repos[0] + b' App\n', ICONS + b'.png': png, ICONS + b'.list': data})
    assert row_icons(Store(fw, card, wifi=0)) == [None, 1]


def test_a_tabs_badge_counts_its_own_updates(fw):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n[Games]\nyou/q2-bar Bar\n', b'/mnt/mmc/.q2/store/apps/bar.tag': b'1.0'})
    store_net(fw)
    fw.mock('widget_factory_create_widget', lambda *_: 88)
    s = Store(fw, card, wifi=0)
    fw.var('shelf_apps', ShelfApps)[1].latest = b'2.0'
    fw.fn('netupdate__sh_rows', None)()
    assert (s.props[(88, '_b0')], s.props[(88, '_b1')]) == (0, 1)
    card.files[b'/mnt/mmc/.foo/q2-foo'] = b''  # installed by hand: no tag, its row says Update
    fw.fn('netupdate__sh_rows', None)()
    assert (s.props[(88, '_b0')], s.props[(88, '_b1')]) == (1, 1)  # the count is the rows'


@pytest.mark.parametrize('theme', (b'0', b'1', b'2'))  # Minimal, Classic, Modern
def test_the_tabs_strip_is_a_view_across_the_page_s_top(fw, theme):
    """store_tabs makes the strip a view on the page at its top left, as wide as the screen, as its paper is painted
    (375 px); its height is not asserted."""
    Config(fw, THEME=theme)
    made = []
    fw.mock('widget_factory_create_widget', lambda f, kind, parent, x, y, w, *_: made.append(
        (C.string_at(kind), parent, C.c_int(x).value, C.c_int(y).value, C.c_int(w).value)) or 88)
    view, list_ = block(fw, size=0x200), block(fw, size=0x200)
    C.c_void_p.from_address(view + O['W_PARENT']).value = list_  # Classic moves the list down under it
    names = (C.c_char_p * 2)(b'Apps', b'Games')
    assert fw.fn('store_tabs', C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p, C.c_int, C.c_void_p)(77, view, names, 2, None) == 88
    assert made == [(b'view', 77, 0, 0, 375)]


def test_update_all_counts_both_tabs_and_waits_each_update_its_turn(fw):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\nme/q2-qux Qux\n[Games]\nyou/q2-bar Bar\n',
                     b'/mnt/mmc/.q2/store/apps/foo.tag': b'1.0', b'/mnt/mmc/.q2/store/apps/bar.tag': b'1.0'})
    store_net(fw)
    s = Store(fw, card, wifi=0)
    assert s.all_label() is None  # nothing to update: no row
    table = fw.var('shelf_apps', ShelfApps)
    table[0].latest = table[2].latest = b'2.0'
    fw.fn('netupdate__sh_rows', None)()
    assert s.all_label() == '2 updates' and s.labels() == ['Update', 'Install']  # Bar's is the Games tab's
    s.wifi = 1
    s.click_all()
    assert s.sh.job == JOB_INSTALL and s.sh.app == 0 and list(s.sh.wait)[:s.sh.waiting] == [2]
    s.click(2)  # Qux, pressed meanwhile, waits after Bar
    assert list(s.sh.wait)[:s.sh.waiting] == [2, 1] and s.labels() == ['Checking…', 'Waiting…']


def test_a_running_job_writes_only_the_rows_it_changes(fw):
    """sh_wait twice a second: a row's text repaints it and its state is read from the card, so the others are left."""
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\nme/q2-qux Qux\nme/q2-zed Zed\n', b'/mnt/mmc/.q2/store/apps/qux.tag': b'1.0'})
    store_net(fw)
    s = Store(fw, card, wifi=0)
    fw.var('shelf_apps', ShelfApps)[1].latest = b'2.0'
    fw.fn('netupdate__sh_rows', None)()
    s.online_click()
    assert s.sh.job == JOB_INSTALL and s.labels() == ['Checking…', 'Update', 'Install'] and s.all_label() == '1 update'
    s.text.clear()
    assert s.wait() == RET_REPEAT
    kept = {s.sh.row[r] for r in range(s.sh.rows) if s.sh.map[r] in (0, ROW_ALL, SH_MAX)}
    assert set(s.text) == kept and len(kept) == 3  # Foo, Update All and Check for Updates


def test_update_all_without_wifi_asks_for_it_and_queues_nothing(fw):
    """With no job running Update All needs the link as an Install does: without Wi-Fi it says so, and no app is left
    waiting for an install that would only fail."""
    p = Page(fw, b'me/a', b'me/b')
    for name in (b'a', b'b'):
        p.card.files[b'/mnt/mmc/.q2/store/apps/%s.tag' % name] = b'1.0'
    p.table[0].latest = p.table[1].latest = b'2.0'
    fw.fn('netupdate__sh_rows', None)()
    assert p.all_label() == '2 updates'
    p.wifi = 0
    p.click_all()
    assert p.toasts == ['Connect to Wi-Fi first'] and p.sh.job == 0 and waiting(p) == []
    assert [p.label(r) for r in (1, 2)] == ['Update', 'Update']


def test_update_all_counts_each_update_once_and_excludes_other_installs(fw):
    p = Page(fw, b'me/a', b'me/b', b'me/c', b'[Games]', b'me/d')
    for app in b'abd':
        p.card.files[b'/mnt/mmc/.q2/store/apps/%c.tag' % app] = b'1.0'
    p.checked(b'2.0', b'2.0', b'', b'2.0')
    p.click(1)  # A already updating
    p.click(3)  # C is a fresh install
    p.click_all()
    p.click_all()
    p.click(2)  # take B out
    assert waiting(p) == [2, 3]
    install_ends(p)
    install_ends(p, SH_BAD)
    install_ends(p)
    assert p.toasts[-1] == '2 updated, 0 failed, 1 skipped'


@pytest.mark.parametrize('during_toast', [False, True])
def test_update_all_counts_a_retried_app_once(fw, during_toast):
    p = Page(fw, b'me/a', b'me/b')
    for app in b'ab':
        p.card.files[b'/mnt/mmc/.q2/store/apps/%c.tag' % app] = b'1.0'
    p.checked(b'2.0', b'2.0')
    p.click_all()
    if during_toast:
        fw.mock('navigator_to_with_context', lambda *_: p.click(1) or 0)
    install_ends(p, SH_BAD)
    if during_toast:
        assert p.sh.app == 0 and waiting(p) == [1] and p.all_label() == 'Updating 1/2'
        return
    assert p.sh.app == 1 and p.all_label() == 'Updating 2/2'
    p.click(1)  # retry A after B
    assert waiting(p) == [0] and p.all_label() == 'Updating 1/2'
    install_ends(p)
    assert p.sh.app == 0 and p.all_label() == 'Updating 2/2'
    install_ends(p, SH_CANCELLED)
    assert p.toasts[-1] == '1 updated, 0 failed, 1 skipped'


def test_update_all_reports_a_worker_that_cannot_start_and_the_skipped_tail(fw):
    p = Page(fw, b'me/a', b'me/b')
    for app in b'ab':
        p.card.files[b'/mnt/mmc/.q2/store/apps/%c.tag' % app] = b'1.0'
    p.checked(b'2.0', b'2.0')
    fw.mock('fw_pthread_create', lambda *_: 11)
    p.click_all()
    assert p.toasts[-2:] == ["Can't start the download", '0 updated, 1 failed, 1 skipped']
    assert not p.sh.job and not waiting(p)


def test_a_check_keeps_the_games_section_in_the_cards_list(fw):
    card = Disk(fw)
    store_net(fw, listed=b'me/q2-foo Foo\n[Games]\nme/q2-bar Bar\n')
    s = Store(fw, card)
    s.run()
    assert card.files[SOURCES] == b'me/q2-foo Foo\n[Games]\nme/q2-bar Bar\n' and s.labels() == ['Install']


def test_a_check_keeps_the_language_section_in_the_cards_list(fw):
    card = Disk(fw)
    listed = b'me/q2-foo Foo\n[Languages]\nme/q2-langs Languages\nme/q2-more More\n[Games]\nme/q2-bar Bar\n'
    store_net(fw, listed=listed)
    s = Store(fw, card)
    s.run()
    assert card.files[SOURCES] == listed
    table = (App * 4)()
    assert fw.fn('shelf_sources', C.c_int, C.c_char_p, C.c_void_p, C.c_int)(card.files[SOURCES], table, 4) == 4
    assert [ord(a.lang) for a in table] == [0, 1, 1, 0]


CUSTOM = b'/mnt/mmc/.q2/custom-sources.list'
LISTED = b'me/q2-foo Foo\n[Games]\nme/q2-bar Bar\n'


@pytest.mark.parametrize('mine', [None, b'', b'you/q2-mine Mine\nother/q2-foo Theirs\n[Games]\nme/q2-bar\nyou/q2-play Play\n'])
def test_the_cards_custom_sources_follow_the_list_and_never_reach_its_copy(fw, mine):
    """Custom lines after the list's on their own tab, one whose id the list has skipped (another owner's foo, the
    list's own bar); a missing or empty file changes nothing. An install asks the fetched list with them."""
    card = Disk(fw, {} if mine is None else {CUSTOM: mine})
    store_net(fw, {'.mine/q2-mine': b'\x7fELF', '.mine/q2app': b'name=Mine\n'}, listed=LISTED)
    fw.mock('widget_factory_create_widget', lambda *_: 88)  # the tabs
    s = Store(fw, card)
    assert s.run() == 0 and card.files[SOURCES] == LISTED  # the list's copy alone
    assert [s.sh.next[k].repo for k in range(s.sh.n)] == [b'me/q2-foo', b'me/q2-bar'] + [b'you/q2-mine', b'you/q2-play'] * bool(mine)
    key = fw.fn('store_tabs_key', C.c_int, C.c_void_p, C.c_uint)
    assert s.details() == ['me', 'you'][:1 + bool(mine)]
    key(77, O['KEY_FWD_BTN'])
    assert s.details() == ['me', 'you'][:1 + bool(mine)]  # Games: Bar, Play
    if mine:
        key(77, O['KEY_BACK_BTN'])
        s.click(2)  # Mine
        assert s.run() == 0 and s.toasts[-1] == 'Mine is ready in Streaming' and card.files[CUSTOM] == mine
        assert card.files[SOURCES] == LISTED

@pytest.mark.parametrize('count', [1, SH_LIST_MAX - 1, SH_LIST_MAX + 3])
def test_official_and_custom_lines_have_independent_limits(fw, count):
    """A withdrawn id stays reserved. Duplicates and invalid lines cost no personal slots."""
    official = b'-me/q2-old Old\n[Games]\n' + b''.join(b'me/q2-a%d\n' % i for i in range(count))
    mine = b'you/q2-old\nyou/q2-a0\nbad\n' + b''.join(b'you/q2-b%d\n' % i for i in range(SH_CUSTOM_MAX + 1))
    card = Disk(fw, {CUSTOM: mine, **installed_tags(b'old', b'a0', b'b15')})
    net = store_net(fw, listed=official)
    assert check(fw) == 1
    sh = fw.var('netupdate__sh', Sh)
    own = min(1 + count, SH_LIST_MAX)
    assert sh.n == own + SH_CUSTOM_MAX and sh.next[0].dropped == b'\x01'
    assert [a.id for a in sh.next[own:sh.n]] == [b'b%d' % i for i in range(SH_CUSTOM_MAX)]
    assert sh.next[own].game == b'\x00' and asked(net) == [b'q2-a0', b'q2-b15']
    assert card.files[CUSTOM] == mine and b'you/' not in card.files[SOURCES]
    # The offline page merges the same two files and the last personal row still installs.
    Store(fw, card, wifi=0)
    assert fw.var('shelf_n', C.c_int).value == sh.n
    assert fw.fn('netupdate__listed', C.c_int, C.c_int)(sh.n - 1) == SH_OK
    assert fw.fn('netupdate__listed', C.c_int, C.c_int)(0) == SH_MISSING


@pytest.mark.parametrize('full', [32, 48, 64])
def test_a_list_one_past_an_old_limit_keeps_them_all_and_the_cards_own_lines_after(fw, full):
    """At 32 apps (the list's count in 1.9.1), and at 48 (2.0.0's), a custom line got no slot, and one more listed app
    was cut."""
    Disk(fw, {CUSTOM: b'you/q2-mine Mine\n[Games]\nyou/q2-play Play\n'})
    out, own = (App * SH_MAX)(), C.c_int()
    listed = b''.join(b'me/q2-a%02d\n' % i for i in range(full + 1))
    n = fw.fn('netupdate__custom_sources', C.c_int, C.c_char_p, C.c_void_p, C.POINTER(C.c_int))(listed, out, C.byref(own))
    assert own.value == full + 1 and [a.id for a in out[full:n]] == [b'a%02d' % full, b'mine', b'play'] and out[full + 2].game == b'\x01'


# Setup's More Languages… (shelf_languages): the live list's own entry under [Languages], installed as any app.
LANGS = {'.langs/q2-langs': b'\x7fELF langs', '.langs/q2app': b'name=Languages\nhidden=1\nlang=1\n',
         '.langs/lang/de.tsv': b'# Deutsch\n'}
LANGS_LISTED = b'me/q2-foo Foo\n[Apps]\n[Languages]\nme/q2-langs Languages\n'


def languages(fw, card, listed=LANGS_LISTED):
    """The App Store opened once with no Wi-Fi, then Wi-Fi up: the Store, and Setup's call, which starts the job with
    start and gives the stage's text."""
    s = Store(fw, card, wifi=0)
    s.wifi, s.net = 1, store_net(fw, LANGS, listed=listed)
    call = fw.fn('shelf_languages', C.c_char_p, C.c_int, C.c_void_p)
    return s, lambda start=0: call(start, block(fw, size=96))


def test_the_language_pack_is_the_lists_entry_under_languages_installed_as_an_app(fw):
    card = Disk(fw)
    s, stage = languages(fw, card)
    s.close()
    assert stage(1) == 'Checking…'.encode() and s.sh.job == JOB_LANG and s.sh.app == -1
    assert s.run() == 0 and s.toasts[-1] == 'Languages is ready in System settings' and stage() is None
    # Setup can be the first use of a card. Create each parent before staging the download.
    folders = [row[1] for row in card.log if row[0] == 'mkdir']
    assert folders.index(b'/mnt/mmc/.q2') < folders.index(b'/mnt/mmc/.q2/store') < folders.index(STAGING.encode())
    assert card.files[b'/mnt/mmc/.langs/lang/de.tsv'] == b'# Deutsch\n' and card.files[b'/mnt/mmc/.q2/store/apps/langs.tag'] == b'2.0'
    assert s.net.urls.count(LIST_URL) == 1  # the list fetched once, for the entry and the install
    table = fw.var('shelf_apps', ShelfApps)
    assert [a.id for a in table[:fw.var('shelf_n', C.c_int).value]] == [b'foo', b'langs']


@pytest.mark.parametrize('reply,said', [((0, 200, None, b'me/q2-foo Foo\n'), 'No update for this build'),
                                        ((7, 0, None), "Can't reach GitHub")])
def test_a_languages_section_in_the_users_own_list_is_never_the_language_pack(fw, reply, said):
    card = Disk(fw, {CUSTOM: b'me/q2-bar Bar\n[Languages]\nme/q2-langs Languages\n'})
    s, stage = languages(fw, card)
    s.net.replies[b'https://raw'] = reply
    stage(1)
    assert s.run() == 0 and s.toasts[-1] == said
    assert s.net.urls == [LIST_URL] and b'/mnt/mmc/.langs/q2app' not in card.files


def test_the_app_store_opened_while_the_language_pack_fetches_the_list_loads_none_of_its_own(fw):
    """The job writes the page's table: a page opened meanwhile shows the list the job loads, at its end."""
    card = Disk(fw)
    s, stage = languages(fw, card)
    s.close()
    stage(1)
    card.files[SOURCES] = b'me/q2-bar Bar\n'
    s.open()
    assert fw.var('shelf_n', C.c_int).value == 0 and s.sh.rows == 1
    assert s.run() == 0 and s.labels() == ['Install', 'Installed']  # Foo, and the language pack


def test_the_store_does_not_queue_an_index_the_language_pack_will_replace(fw):
    card = Disk(fw, {SOURCES: b'me/q2-bar Bar\nme/q2-foo Foo\n'})
    s, stage = languages(fw, card)
    stage(1)
    s.click(1)  # Bar, index 0, which the list loaded makes Foo
    assert s.toasts == ['Wait for the one in progress'] and s.sh.waiting == 0
    assert s.labels() == ['Install', 'Install']
    built = len(fw.calls('list_item_create'))
    assert s.run() == 0 and s.sh.waiting == 0 and s.sh.job == 0 and not s.workers
    assert len(fw.calls('list_item_create')) > built and s.labels() == ['Install', 'Installed']


@pytest.mark.parametrize('failed', [False, True])
@pytest.mark.parametrize('first', [False, True], ids=['store open', 'setup first'])
def test_the_language_pack_keeps_a_dropped_app_removable(fw, failed, first):
    old = b'me/q2-old Old\nme/q2-foo Foo\n'
    card = Disk(fw, {b'/mnt/mmc/.q2/store/apps/old.tag': b'1', b'/mnt/mmc/.old/q2-old': b'app'})
    if not first:
        card.files[SOURCES] = old
    s, stage = languages(fw, card)
    if first:
        s.close()
        card.files[SOURCES] = old
    if failed:
        s.free = 0
    stage(1)
    table = fw.var('shelf_apps', ShelfApps)
    assert C.CFUNCTYPE(C.c_void_p, C.c_void_p)(s.workers.pop())(None) is None
    assert table[0].id == b'old'  # the worker hasn't changed the open page's rows
    assert s.wait() == 0 and s.sh.result == (SH_SPACE if failed else SH_OK)
    if not first:
        assert s.labels()[-1] == 'Installed'  # Old
        s.close()
    s.open()
    assert s.run() == 0 and b'-me/q2-old Old\n' in card.files[SOURCES]
    assert s.labels()[-1] == 'Installed'


def test_setup_checks_the_staged_language_manifest_before_placing_any_files(fw):
    card = Disk(fw)
    s, stage = languages(fw, card)
    s.net = store_net(fw, {**LANGS, '.langs/q2app': b'name=Other\n'}, listed=LANGS_LISTED)
    stage(1)
    assert s.run() == 0 and s.sh.result == SH_BAD and b'/mnt/mmc/.langs/q2app' not in card.files


def test_setup_installs_just_the_language_pack_even_if_it_lists_another_app(fw):
    card = Disk(fw)
    s, stage = languages(fw, card)
    s.net = store_net(fw, {**LANGS, '.langs/q2app': LANGS['.langs/q2app'] + b'needs=foo\n'}, listed=LANGS_LISTED)
    stage(1)
    assert s.run() == 0 and not s.workers and s.labels() == ['Install', 'Installed']


@pytest.mark.parametrize('stage,placed', [('downloading', False), ('placing', True)])
def test_power_s_restart_during_the_language_pack_stops_it_before_it_places_or_lets_it_finish(fw, stage, placed):
    """Stock's own restart (ringnav_reboot, a clean end) in the pack's job: during the download the job stops with
    nothing of the pack's on the card; once it moves files into place it finishes, list and tag. The host has one
    thread, so here the clean end's wait runs out before the job goes on."""
    card = Disk(fw)
    s, start = languages(fw, card)
    reboot = fw.fn('ringnav_reboot', C.c_int)
    if stage == 'downloading':
        s.net.during, s.net.only = lambda k: k == 1 and reboot(), b'https://h/'
    else:
        access = lambda p, *_: (C.string_at(p) == b'/tmp/q2-langs' and reboot()) or (0 if C.string_at(p) in card.files else -1)
        fw.mock('fw_access', access)  # addon_quit's, as moving starts
    start(1)
    assert s.run() == 0 and s.sh.cancel == 1 and len(fw.calls('stock_reboot_trampoline')) == 1
    assert (b'/mnt/mmc/.langs/lang/de.tsv' in card.files) == placed and (b'/mnt/mmc/.q2/store/apps/langs.tag' in card.files) == placed
    assert s.toasts[-1] == ('Languages is ready in System settings' if placed else 'Download cancelled')
    assert not [f for f in card.files if f.startswith(STAGING.encode())]


def settling(fw, ends=None):
    """A job's worker running while something ends the process: the clean end's 100 ms waits, the worker ending at the
    ends'th."""
    sh, slept = fw.var('netupdate__sh', Sh), []
    sh.job, sh.running = JOB_INSTALL, 1

    def usleep(us, *_):
        slept.append(us)
        sh.running = len(slept) != ends and sh.running
    fw.mock('fw_usleep', usleep)
    return sh, slept


# Each clean end (system.c ringnav_clean_end): its hook, its arguments, and the stock call that ends it, or the command
# (kill -9 $PPID) that ends demo; and USB storage (navigation.c ringnav_usbmode), which takes the card away
ENDS = {'restart': ('ringnav_reboot', (), 'stock_reboot_trampoline'), 'power-off': ('ringnav_savequeue', (), 'stock_savequeue_trampoline'),
        'firmware update': ('ringnav_checkfw', (0, 0), 'stock_checkfw_trampoline'), 'takeover': ('ringnav_hand_over', (), 'fw_system'),
        'usb storage': ('ringnav_usbmode', (0, 0, 0, 0), 'stock_usbmode_trampoline')}


@pytest.mark.parametrize('end', ENDS)
def test_every_clean_end_cancels_the_job_and_waits_for_its_worker_before_the_end(fw, end):
    hook, args, last = ENDS[end]
    sh, slept = settling(fw, ends=3)
    seen = []
    fw.mock(last, lambda cmd=None, *_: (last != 'fw_system' or b'$PPID' in C.string_at(cmd)) and seen.append(sh.running) or 0)
    fw.fn(hook, C.c_int, *[C.c_void_p] * len(args))(*args)
    assert sh.cancel == 1 and slept == [100000] * 3 and seen and not any(seen)


def test_a_worker_still_running_is_waited_for_30_s_and_no_more(fw):
    sh, slept = settling(fw)
    fw.fn('ringnav_reboot', C.c_int)()
    assert slept == [100000] * 300 and sh.running and len(fw.calls('stock_reboot_trampoline')) == 1


def test_a_clean_end_with_no_job_waits_for_nothing(fw):
    sh, slept = settling(fw, ends=0)
    sh.running = 0
    fw.fn('ringnav_reboot', C.c_int)()
    assert slept == [] and len(fw.calls('stock_reboot_trampoline')) == 1


def test_an_install_started_behind_the_update_s_dialog_is_waited_for_at_its_reboot(fw):
    """The update's dialog is a clean end as it opens; an install sh_wait starts behind it (one waiting) is cancelled and
    waited for at the countdown's reboot, the second clean end."""
    fw.fn('ringnav_checkfw', C.c_int, C.c_void_p, C.c_void_p)(0, 0)
    sh, slept = settling(fw, ends=2)
    sh.cancel = 0  # sh_start's
    fw.fn('ringnav_reboot', C.c_int)()
    assert sh.cancel == 1 and slept == [100000] * 2 and len(fw.calls('stock_reboot_trampoline')) == 1


@pytest.mark.parametrize('theme', (b'0', b'1', b'2', b'3', b'4'))  # Minimal, Classic, Modern, Classic Modern, Compact
@pytest.mark.parametrize('light', (b'0', b'1'))
def test_app_store_paints_a_rows_state_as_a_word(fw, theme, light):
    from test_games import Canvas, ink, rgba, words
    Config(fw, THEME=theme, LIGHT=light)
    props, strs = {}, {}
    fw.mock('widget_set_prop_int', lambda w, k, v, *_: props.__setitem__((w, C.string_at(k)), C.c_int(v).value) or 0)
    fw.mock('widget_get_prop_int', lambda w, k, d, *_: props.get((w, C.string_at(k)), d))
    fw.mock('widget_set_prop_str', lambda w, k, v, *_: strs.__setitem__(w, C.create_string_buffer(C.string_at(v))) or 0)
    fw.mock('widget_get_prop_str', lambda w, k, d, *_: C.addressof(strs[w]) if w in strs else d)
    fw.var('app_store__tabs_page', C.c_void_p).value = 1  # the App Store's tabs open
    fw.var('app_store__tab_names', C.c_void_p).value = C.addressof(fw.var('netupdate__sh_tabs', C.c_void_p * 2))

    def widget(h):
        w = block(fw, size=0x200)
        C.c_int.from_address(w + O['W_H']).value = h
        C.c_void_p.from_address(w + O['W_PARENT']).value = 0x1234  # not the selected list
        return w

    def painted(w):
        canvas = Canvas(fw)
        fw.fn('store_paint', None, C.c_void_p, C.c_void_p)(w, canvas.p)
        return canvas.ops, [t.upper() for t, _, _ in words(canvas.ops)]
    row = widget(fw.fn('page_h', C.c_int, C.c_int)(64))
    fw.fn('store_state', None, C.c_void_p, C.c_int)(row, ST_UPDATE)
    ops, texts = painted(row)
    assert texts == ['UPDATE'] and {o.kind for o in ops} == {'text'}  # the state, a word alone: no tile, no box
    # Classic's face draws smaller at a px than stock's: its sizes take its rows' step, 27 to 20
    assert {o.px for o in ops} == {16 if theme in (b'1', b'3') else 12}
    assert words(ops)[0][1] == ink(fw, WHITE)  # the same colour as the app name
    y, h = words(ops)[0][2][1::2]
    assert 2 * y + h == C.c_int.from_address(row + O['W_H']).value  # centred on the row's middle
    fw.fn('store_state', None, C.c_void_p, C.c_int)(row, ST_INSTALL)
    ops, texts = painted(row)
    muted = words(ops)[0][1]
    assert texts == ['INSTALL'] and muted == ink(fw, rgba(0x8c8c8c))
    fw.fn('store_state', None, C.c_void_p, C.c_int)(row, ST_INSTALLED)
    ops, texts = painted(row)
    assert texts == ['INSTALLED'] and words(ops)[0][1] == muted
    fw.fn('store_state', None, C.c_void_p, C.c_int)(row, -1)
    assert painted(row)[0] == []  # busy: the second line says it
    props[row, b'_icon'] = 9
    draws, loads = [], []
    def load(w, path, bitmap, *_):
        loads.append(C.string_at(path))
        (C.c_uint * 2).from_address(bitmap)[:] = [320, 80]
        return 0
    fw.mock('widget_load_image', load)
    fw.mock('canvas_draw_image', lambda c, bm, src, dst, *_: draws.append(
        [tuple((C.c_int * 4).from_address(p)) for p in (src, dst)]) or 0)
    painted(row)  # busy rows keep their icon
    dst = (20, 6, 40, 40) if theme in (b'1', b'3', b'4') else (36, 12, 40, 40)
    assert loads == [b'file://' + ICONS + b'.png'] and draws == [[(40, 40, 40, 40), dst]]
    props[row, b'_icon'] = 0
    fw.fn('store_state', None, C.c_void_p, C.c_int)(row, ST_INSTALL)
    assert painted(row)[1] == ['INSTALL'] and draws[-1] == [(0, 0, 40, 40), dst]
    props[row, b'_icon'] = 16  # the loaded bitmap ends just before this square
    assert painted(row)[1] == ['INSTALL'] and len(draws) == 2
    props[row, b'_icon'] = 0
    fw.mock('widget_load_image', lambda *_: -1)
    assert painted(row)[1] == ['INSTALL'] and len(draws) == 2
    fw.var('app_store__tabs_page', C.c_void_p).value = 0
    assert painted(row)[0] == []  # the page closed: nothing


BLACK, WHITE, LCD_FILL = 0xff000000, 0xffffffff, 0xff123456  # LCD_FILL: stock's fill colour as a paint finds it


class Strip:
    """The tab strip as store_paint finds it under a theme: the tabs open, n of them (2 as Era's, 3 as the App Store's),
    the widget's props kept (asked: each one read), and what painting it at a tab with the tabs' update counts draws."""
    def __init__(self, fw, theme, n=2, **settings):
        self.fw = fw
        Config(fw, THEME=theme, **settings)
        self.props, self.asked = {}, []
        fw.mock('widget_set_prop_int', lambda w, k, v, *_: self.props.__setitem__((w, C.string_at(k)), C.c_int(v).value) or 0)
        fw.mock('widget_get_prop_int', lambda w, k, d, *_: self.asked.append(C.string_at(k)) or self.props.get((w, C.string_at(k)), d))
        fw.var('app_store__tabs_page', C.c_void_p).value = 1
        fw.var('app_store__tab_n', C.c_int).value = n
        self.names = fw.var('app_store__tab_names', C.c_void_p)
        self.names.value = C.addressof(fw.var('netupdate__sh_tabs', C.c_void_p * 2))
        self.h = fw.fn('app_store__strip_h', C.c_int)()  # the strip's own height: Classic's bar, the others' title row
        self.w = self.widget(self.h)

    def widget(self, h):
        w = block(self.fw, size=0x200)
        C.c_int.from_address(w + O['W_H']).value = h
        return w

    def paint(self, tab, counts, w=None):
        from test_games import Canvas
        self.fw.fn('store_tabs_set', None, C.c_void_p, C.c_int, C.POINTER(C.c_int))(self.w, tab, (C.c_int * len(counts))(*counts))
        canvas = Canvas(self.fw, fill=LCD_FILL)
        self.fw.fn('store_paint', None, C.c_void_p, C.c_void_p)(w or self.w, canvas.p)
        self.fill = canvas.fill
        return canvas.ops


def switch(s, tab, band, rim, paper=BLACK, rule=None):
    """The switch's boxes as (kind, rect, colour), in the order they are laid over one another: the paper, Classic's
    hairline (rule), the rim and its inside a px in, the open half (the two tile the inside, 15 to 186 and 187 to 359)
    and its inner end squared 8 px."""
    y = (s.h - 30) // 2
    halves = [(15, y + 1, 172, 28), (187, y + 1, 173, 28)]
    return [('fill', (0, 0, 375, s.h), paper), *([('fill', (0, s.h - 1, 375, 1), rule)] if rule else []),
            ('round', (14, y, 347, 30), rim), ('round', (15, y + 1, 345, 28), paper), ('round', halves[tab], band),
            ('fill', (187 if tab else 179, y + 1, 8, 28), band)]


def discs(s, counts):
    """Where each tab's count is drawn, None for a tab with nothing to update: a disc ending 10 px inside its half
    (at 177 and 350), 16 px high about the switch's middle, 22 px wide for two digits and 16 for one."""
    y = (s.h - 30) // 2
    return [(right - (22 if n > 9 else 16), y + 7, 22 if n > 9 else 16, 16) if n else None for n, right in zip(counts, (177, 350))]


def name_w(part, n):
    """A name's box in its part: the part, or with a count the part left of its disc (10 px in, 16 or 22 wide)."""
    return part - (10 + (22 if n > 9 else 16) if n else 0)


@pytest.mark.parametrize('counts', [(12, 1), (9, 10), (0, 0)])  # 9 and 10: a badge widens at the first two-digit count
@pytest.mark.parametrize('tab', (0, 1))
@pytest.mark.parametrize('theme', (b'1', b'2'))  # Classic, Modern
def test_the_strip_s_switch_is_drawn_whole(fw, theme, tab, counts):
    """Classic's and Modern's look, pinned: a deliberate restyle updates these numbers. The open half is the selected
    row's colour (Classic Blue's band's middle stop, Modern's bar's); Classic's rim is grey over a hairline, Modern's
    the row's colour. Each name is centred in its half, the open one in the row's ink, the other white (Classic) or
    the row's colour. A tab with updates has their count: a disc in the badge's red with white digits, the open half's
    turned round (the row's ink under digits in the row's colour), and its name centred in the half left of the disc.
    Stock's fill colour is put back."""
    from test_games import rgba, tone, words
    s = Strip(fw, theme)
    classic = theme == b'1'
    band = rgba(0x007dde) if classic else tone(fw, 0)
    ops = s.paint(tab, counts)
    boxes = switch(s, tab, band, rgba(0x717171) if classic else band, rule=rgba(0x2f2f2f) if classic else None)
    places = discs(s, counts)
    drawn = [(o.kind, o.rect, o.color) for o in ops if o.kind != 'text']
    assert drawn[:len(boxes)] == boxes
    assert {r: c for _, r, c in drawn[len(boxes):]} == {r: WHITE if i == tab else rgba(0xe0261b) for i, r in enumerate(places) if r}
    y, other = (s.h - 30) // 2, WHITE if classic else band
    texts = {'Apps': (other if tab else WHITE, (14, y, name_w(173, counts[0]), 30)),
             'Games': (WHITE if tab else other, (187, y, name_w(173, counts[1]), 30))}
    texts.update({str(n): (band if i == tab else WHITE, r) for i, (n, r) in enumerate(zip(counts, places)) if r})
    assert {t: (c, r) for t, c, r in words(ops)} == texts
    # names, then counts: Classic's face draws smaller at a px, so its 17 and 11 take its rows' step, 27 to 20
    assert {o.px for o in ops if o.kind == 'text'} == ({23} if classic else {16}) | (({15} if classic else {11}) if any(counts) else set())
    assert s.fill == LCD_FILL


def three_names(s):
    """Apps, Games and Themes as the strip's names, kept alive with s."""
    s.kept = [C.create_string_buffer(n) for n in (b'Apps', b'Games', b'Themes')]
    s.table = (C.c_void_p * 3)(*map(C.addressof, s.kept))
    s.names.value = C.addressof(s.table)


@pytest.mark.parametrize('tab', (0, 1, 2))
@pytest.mark.parametrize('theme', (b'1', b'2'))  # Classic, Modern
def test_three_tabs_split_the_switch_in_three(fw, theme, tab):
    """The App Store's switch with Themes, pinned: three parts of 115 px in the two tabs' box, the last to its inner end
    at 360; the open one the selected row's colour, each end of it that meets another part squared 8 px; each count's
    disc ending 10 px inside its part, none for none; each name centred in its part, left of its disc when it has one,
    so the disc stays clear of a name up to 89 px (83 beside two digits), Classic's "Themes" 61."""
    from test_games import rgba, tone, words
    s = Strip(fw, theme, n=3)
    three_names(s)
    classic = theme == b'1'
    band = rgba(0x007dde) if classic else tone(fw, 0)
    y = (s.h - 30) // 2
    parts = [(15, y + 1, 114, 28), (129, y + 1, 115, 28), (244, y + 1, 116, 28)]
    ops = s.paint(tab, (3, 0, 12))
    head = [('fill', (0, 0, 375, s.h), BLACK), *([('fill', (0, s.h - 1, 375, 1), rgba(0x2f2f2f))] if classic else []),
            ('round', (14, y, 347, 30), rgba(0x717171) if classic else band), ('round', (15, y + 1, 345, 28), BLACK),
            ('round', parts[tab], band), *(('fill', (x, y + 1, 8, 28), band) for x in ([121], [129, 236], [244])[tab])]
    drawn = [(o.kind, o.rect, o.color) for o in ops if o.kind != 'text']
    assert drawn[:len(head)] == head
    assert [r for _, r, _ in drawn[len(head):]] == [(119 - 16, y + 7, 16, 16), (349 - 22, y + 7, 22, 16)]
    other = WHITE if classic else band
    assert {t: (c, r) for t, c, r in words(ops) if not t.isdigit()} == {
        name: (WHITE if i == tab else other, (14 + 115 * i, y, name_w(115, (3, 0, 12)[i]), 30))
        for i, name in enumerate(('Apps', 'Games', 'Themes'))}
    event, want = block(fw, size=0x40), fw.var('app_store__tab_want', C.c_int)
    for x, picked in ((129, 0), (130, 1), (244, 1), (245, 2)):  # a tap picks the part under it
        C.c_int.from_address(event + O['EVENT_X']).value = x
        fw.fn('app_store__tab_touch', C.c_int, C.c_void_p, C.c_void_p)(s.w, event)
        assert want.value == picked, x


@pytest.mark.parametrize('tab', (0, 1, 2))
def test_minimal_s_three_names_are_24_px_apart_and_its_taps_follow_them(fw, tab):
    """Minimal's three names: from 36 px, each 24 px after the one before ends, wherever that is (not Era's 120); the
    open one dotted; no count of updates. A tap picks a name from 20 px before it."""
    from test_games import words
    s = Strip(fw, b'0', n=3)
    three_names(s)
    ops = s.paint(tab, (1, 2, 3))
    boxes = [r for _, _, r in words(ops)]
    starts = [36] + [r[0] + r[2] - 1 + 24 for r in boxes[:2]]
    assert len(boxes) == 3 and [r[0] for r in boxes] == [x - 1 for x in starts] and starts[1] < 120
    assert [o.rect for o in ops if o.kind == 'round'] == [(starts[tab] - 14, s.h // 2 - 2, 5, 5)]
    event, want = block(fw, size=0x40), fw.var('app_store__tab_want', C.c_int)
    for x, picked in ((starts[1] - 21, 0), (starts[1] - 20, 1), (starts[2] - 21, 1), (starts[2] - 20, 2), (374, 2)):
        C.c_int.from_address(event + O['EVENT_X']).value = x
        fw.fn('app_store__tab_touch', C.c_int, C.c_void_p, C.c_void_p)(s.w, event)
        assert want.value == picked, x


@pytest.mark.parametrize('theme, accent', ((b'1', b'0'), (b'2', b'2')))  # Classic Blue; Modern in Tidal, a coloured accent
def test_light_mode_turns_the_strip_s_paper_and_keeps_the_open_half_s_colours(fw, theme, accent):
    """Light Mode flips what is drawn in the dark half's terms (the paper, Classic's rim and hairline, Classic's other
    name) and leaves the selected row's own colours as they are: the open half, its name and its count, the badge."""
    from test_games import ink, rgba, words
    s = Strip(fw, theme, ACCENT=accent, LIGHT=b'1')
    classic = theme == b'1'
    band = rgba(0x007dde) if classic else rgba(fw.fn('accent_tone', C.c_uint, C.c_int)(0))
    paper = ink(fw, BLACK)
    ops = s.paint(1, (3, 2))
    boxes = switch(s, 1, band, ink(fw, rgba(0x717171)) if classic else band, paper, ink(fw, rgba(0x2f2f2f)) if classic else None)
    drawn = [(o.kind, o.rect, o.color) for o in ops if o.kind != 'text']
    assert paper != BLACK and drawn[:len(boxes)] == boxes
    assert [(r, c) for _, r, c in drawn[len(boxes):]] == list(zip(discs(s, (3, 2)), (rgba(0xe0261b), WHITE)))
    assert {t: c for t, c, _ in words(ops)} == {'Apps': ink(fw, WHITE) if classic else band, 'Games': WHITE, '3': WHITE, '2': band}


def radii(fw, s, tab, counts):
    """The radius each rounded box of the strip at tab with counts asks stock's canvas for, by its rect. Under 3 the
    canvas declines and fill_box squares the box (navigation.c)."""
    from test_games import Canvas
    fw.fn('store_tabs_set', None, C.c_void_p, C.c_int, C.POINTER(C.c_int))(s.w, tab, (C.c_int * len(counts))(*counts))
    canvas, asked = Canvas(fw, fill=LCD_FILL), {}
    fw.mock('canvas_fill_rounded_rect',
            lambda c, r, g, color, k, *_: asked.__setitem__(tuple((C.c_int * 4).from_address(r)), k) or k < 3)
    fw.fn('store_paint', None, C.c_void_p, C.c_void_p)(s.w, canvas.p)
    return asked


@pytest.mark.parametrize('theme', (b'1', b'2'))  # Classic, Modern
def test_a_tab_s_count_is_drawn_on_a_disc(fw, theme):
    """A tab's count sits on a disc, a pill for two digits, on the open half too: its 16 px box asks a radius of half
    its height or more, so both ends are round."""
    s = Strip(fw, theme)
    asked = radii(fw, s, 0, (3, 12))
    assert [asked.get(r, 0) >= 8 for r in discs(s, (3, 12))] == [True, True]


def test_minimal_s_dot_by_the_open_tab_is_round(fw):
    """Minimal's dot by the open tab's name is round: its 5 px box asks a radius of 3 or more, which the canvas
    rounds."""
    s = Strip(fw, b'0')
    assert radii(fw, s, 0, (0, 0)).get((36 - 14, s.h // 2 - 2, 5, 5), 0) >= 3


@pytest.mark.parametrize('tab, counts', [(0, (0, 0)), (1, (0, 0)), (0, (1, 0)), (1, (12, 1))])
def test_minimal_s_two_names_are_the_open_one_dotted_and_no_count(fw, tab, counts):
    """Minimal's two-name strip (Era's), pinned: the paper; the names from 36 and 120 px (text_at's box starts a px
    before and ends one after), the open one white behind a 5 px dot 14 px before it, the other grey; no count of
    updates, whatever the tabs hold; nothing else."""
    from test_games import rgba, words
    s = Strip(fw, b'0')
    ops = s.paint(tab, counts)
    assert [(o.kind, o.rect, o.color) for o in ops if o.kind != 'text'] == [('fill', (0, 0, 375, s.h), BLACK),
                                                                            ('round', (120 - 14 if tab else 36 - 14, s.h // 2 - 2, 5, 5), WHITE)]
    texts, grey = [(t.upper(), c, r) for t, c, r in words(ops)], rgba(0x5c5c5c)
    assert [(t, c, r[0]) for t, c, r in texts] == [('APPS', grey if tab else WHITE, 36 - 1), ('GAMES', WHITE if tab else grey, 120 - 1)]
    assert {2 * r[1] + r[3] for _, _, r in texts} == {s.h}  # each centred on the strip's middle
    assert {o.px for o in ops if o.kind == 'text'} == {17} and s.fill == LCD_FILL


@pytest.mark.parametrize('theme, settings', [(b'1', {'CLASSIC_LIGHT_ACCENT': b'0'}), (b'2', {'ACCENT': b'0'})],
                         ids=['classic graphite', 'modern graphite'])
def test_light_mode_with_a_neutral_accent_flips_the_strip_where_the_selected_row_flips(fw, theme, settings):
    """Graphite's grey is neutral, so Light Mode's flip shows (it keeps a colour as it is). Classic's band is final in
    both halves, as its selected row's (theme.py: a flipped grey band would turn upside down); Modern's grey bar and
    the names on it are the dark half's, flipped with the paper."""
    from test_games import ink, rgba, words
    s = Strip(fw, theme, LIGHT=b'1', **settings)
    g, paper = rgba(0x424242), ink(fw, BLACK)
    ops = s.paint(1, (3, 2))
    drawn = [(o.kind, o.rect, o.color) for o in ops if o.kind != 'text']
    if theme == b'1':
        boxes = switch(s, 1, g, ink(fw, rgba(0x717171)), paper, ink(fw, rgba(0x2f2f2f)))
        disc, texts = [rgba(0xe0261b), WHITE], {'Apps': ink(fw, WHITE), 'Games': WHITE, '3': WHITE, '2': g}
    else:
        boxes = switch(s, 1, ink(fw, g), ink(fw, g), paper)
        disc, texts = [rgba(0xe0261b), ink(fw, WHITE)], {'Apps': ink(fw, g), 'Games': ink(fw, WHITE), '3': WHITE, '2': ink(fw, g)}
    assert ink(fw, g) != g and drawn[:len(boxes)] == boxes
    assert [c for _, _, c in drawn[len(boxes):]] == disc
    assert {t: c for t, c, _ in words(ops)} == texts


ZUNE = (b'color bg #000000', b'accent #ec008c', b'color text #8a8a8a', b'color muted #6e6e6e', b'color select #000000',
        b'color select-text #ffffff')  # q2-pod-themes' Zune and Paper, their colour lines
PAPER = (b'accent #161513', b'color bg #f3efe6', b'color text #161513', b'color muted #47443e', b'color select #161513',
         b'color select-text #f3efe6')


@pytest.mark.parametrize('lines, page, band, ink, muted', [(ZUNE, 0x000000, 0x000000, 0xffffff, 0x6e6e6e),
                                                           (PAPER, 0xf3efe6, 0x161513, 0xf3efe6, 0x47443e),
                                                           ((), 0x000000, None, 0xffffff, None)], ids=['zune', 'paper', 'compact'])
@pytest.mark.parametrize('tab', (0, 1))
def test_a_card_theme_s_strip_is_its_stated_select_and_its_other_name_its_muted(fw, st, lines, page, band, ink, muted, tab):
    """A store theme on Compact: the switch is its stated select as stated, not flipped (Paper's dark part, not one
    near its page), the open name its select-text, and the other name its muted, as a row's second line, which reads
    on the page. Zune's select is its page: no rim or part shows, the open tab told by its brighter name. Compact with
    no card theme keeps Modern's switch, the other name the row's colour. The selected app's word is the select-text
    too, final (Paper's was its select's own #161513)."""
    import test_nav_loop
    import test_system
    from test_card_theme import DST, INDEX, theme_file
    from test_games import rgba, tone, words
    from test_nav_paint import strings
    test_nav_loop.Clock(fw)
    test_system.Card(fw, {DST: theme_file(*lines)} if lines else {})
    strings(fw)
    s = Strip(fw, str(INDEX['compact']).encode())
    ops = s.paint(tab, (0, 0))
    colour = rgba(band) if lines else tone(fw, 0)
    boxes = switch(s, tab, colour, colour, rgba(page))
    assert [(o.kind, o.rect, o.color) for o in ops if o.kind != 'text'] == boxes
    names = ['Apps', 'Games']
    assert {t: c for t, c, _ in words(ops)} == {names[tab]: rgba(ink), names[1 - tab]: rgba(muted) if lines else colour}
    if lines:
        view, row = block(fw, size=0x200), s.widget(fw.fn('page_h', C.c_int, C.c_int)(64))
        C.c_void_p.from_address(row + O['W_PARENT']).value = view
        st('sel_w', C.c_void_p).value, st('sel_row').value = view, 0
        fw.fn('store_state', None, C.c_void_p, C.c_int)(row, ST_INSTALL)
        assert [c for _, c, _ in words(s.paint(tab, (0, 0), row))] == [rgba(ink)]


@pytest.mark.parametrize('lines, muted', [(ZUNE, 0x6e6e6e), (PAPER, 0x47443e)], ids=['zune', 'paper'])
@pytest.mark.parametrize('tab', (0, 1))
def test_a_card_theme_s_other_name_on_minimal_is_its_muted(fw, lines, muted, tab):
    """A store theme on Minimal, whose strip is the names: the other name is its muted too, as the switch's, not
    Minimal's #5c5c5c flipped (Zune's #313131 on black, Paper's #a4a19a on its #f3efe6)."""
    import test_nav_loop
    import test_system
    from test_card_theme import DST, INDEX, theme_file
    from test_games import rgba, words
    from test_nav_paint import strings
    test_nav_loop.Clock(fw)
    test_system.Card(fw, {DST: theme_file(*lines)})
    strings(fw)
    got = {t.lower(): c for t, c, _ in words(Strip(fw, str(INDEX['minimal']).encode()).paint(tab, (0, 0)))}
    assert got[['apps', 'games'][1 - tab]] == rgba(muted)


def test_light_mode_s_flip_is_given_back_after_the_strip_and_after_each_row(fw, st):
    """What the strip or a row draws in its final colours is drawn raw (ui_ink_raw) and the flip is given back after it:
    every later colour on the screen goes through Light Mode again. The selected row's word is final (Classic's ink),
    another row's muted word flipped."""
    from test_games import ink, rgba, words
    s = Strip(fw, b'1', LIGHT=b'1')  # Classic Blue
    flipped = ink(fw, WHITE)
    assert flipped != WHITE
    s.paint(1, (3, 2))
    assert ink(fw, WHITE) == flipped
    h = fw.fn('page_h', C.c_int, C.c_int)(64)
    view, row = block(fw, size=0x200), s.widget(h)
    C.c_void_p.from_address(row + O['W_PARENT']).value = view
    C.c_int.from_address(row + O['W_Y']).value = 2 * h
    st('sel_w', C.c_void_p).value, st('sel_row').value = view, 2
    fw.fn('store_state', None, C.c_void_p, C.c_int)(row, ST_INSTALL)
    assert [c for _, c, _ in words(s.paint(1, (0, 0), row))] == [WHITE]
    assert ink(fw, WHITE) == flipped
    st('sel_row').value = 1
    assert [c for _, c, _ in words(s.paint(1, (0, 0), row))] == [ink(fw, rgba(0x8c8c8c))]  # SUDO_MUTED, through the flip
    assert ink(fw, WHITE) == flipped


@pytest.mark.parametrize('theme', (b'0', b'1', b'2'))  # Minimal, Classic, Modern
def test_a_row_s_state_word_is_drawn_on_the_screen(fw, theme):
    """The word ends 16 px (Minimal's card) or 20 px before the screen's right edge, whatever the row's state; its
    letters' boxes reach a pixel past where it ends, as the strip's count's do."""
    from test_games import Canvas, words
    Config(fw, THEME=theme)
    props = {}
    fw.mock('widget_set_prop_int', lambda w, k, v, *_: props.__setitem__((w, C.string_at(k)), C.c_int(v).value) or 0)
    fw.mock('widget_get_prop_int', lambda w, k, d, *_: props.get((w, C.string_at(k)), d))
    fw.var('app_store__tabs_page', C.c_void_p).value = 1
    fw.var('app_store__tab_names', C.c_void_p).value = C.addressof(fw.var('netupdate__sh_tabs', C.c_void_p * 2))
    row = block(fw, size=0x200)
    C.c_int.from_address(row + O['W_H']).value = fw.fn('page_h', C.c_int, C.c_int)(64)
    C.c_void_p.from_address(row + O['W_PARENT']).value = 0x1234  # not the selected list
    for state in (ST_INSTALL, ST_UPDATE, ST_INSTALLED):
        fw.fn('store_state', None, C.c_void_p, C.c_int)(row, state)
        canvas = Canvas(fw)
        fw.fn('store_paint', None, C.c_void_p, C.c_void_p)(row, canvas.p)
        (_, _, (x, _, w, _)), = words(canvas.ops)
        assert x + w == (375 - 16 if theme == b'0' else 375 - 20) + 1


def test_a_long_first_name_moves_minimal_s_second_name_and_its_taps_with_it(fw):
    """A first name that runs past the second's place puts it 34 px after the name's end (its box ends a px later), and
    a tap picks the second from 20 px before wherever it was painted."""
    from test_games import words
    s = Strip(fw, b'0')
    names = [C.create_string_buffer(n) for n in (b'Applications and more', b'Games')]
    table = (C.c_void_p * 2)(*map(C.addressof, names))
    s.names.value = C.addressof(table)
    first, second = [r for _, _, r in words(s.paint(1, (0, 0)))]
    at = fw.var('app_store__tab_x', C.c_int * 3)[1] + 20
    assert first[0] + first[2] > 120 and at == first[0] + first[2] - 1 + 34 and second[0] == at - 1
    event, want = block(fw, size=0x40), fw.var('app_store__tab_want', C.c_int)
    for x, tab in ((at - 20, 1), (at - 21, 0)):
        C.c_int.from_address(event + O['EVENT_X']).value = x
        fw.fn('app_store__tab_touch', C.c_int, C.c_void_p, C.c_void_p)(s.w, event)
        assert want.value == tab


def test_minimal_s_second_name_starts_34_px_past_a_first_name_that_crowds_it(fw):
    """A first name of 7 letters ends before the second's place (120) by less than the 34 px gap: the second starts 34 px
    after it ends, not at the first's end."""
    from test_games import words
    s = Strip(fw, b'0')
    names = [C.create_string_buffer(n) for n in (b'Library', b'Games')]
    table = (C.c_void_p * 2)(*map(C.addressof, names))
    s.names.value = C.addressof(table)
    one, two = [r for _, _, r in words(s.paint(1, (0, 0)))]
    at = fw.var('app_store__tab_x', C.c_int * 3)[1] + 20
    assert at == one[0] + one[2] - 1 + 34 > 120 and two[0] == at - 1


@pytest.mark.parametrize('theme', (b'0', b'1', b'2'))
def test_only_the_open_app_store_s_strip_and_rows_are_looked_at(fw, theme):
    """store_paint runs after every widget's paint: a widget of neither the strip's height nor a row's costs no prop
    lookup, nor does any once the App Store has closed."""
    s = Strip(fw, theme)
    other = s.widget(30)  # no theme's strip (44, 48) nor row (52, 64)
    s.asked.clear()
    assert s.paint(0, (1, 1), w=other) == [] and s.asked == []
    fw.var('app_store__tabs_page', C.c_void_p).value = 0
    s.asked.clear()
    assert s.paint(0, (1, 1)) == [] and s.asked == []


def test_a_selected_rows_state_takes_the_rows_ink_as_stocks_labels_do(fw, st):
    """Minimal's Ivory selects on a light card: the row's labels turn near-black (ringnav_style_color), the state too."""
    from test_games import Canvas, dark, light
    from test_nav_painters import style_ink
    Config(fw, THEME=b'0', MINIMAL_ACCENT=b'7')
    props = {}
    fw.mock('widget_set_prop_int', lambda w, k, v, *_: props.__setitem__((w, C.string_at(k)), C.c_int(v).value) or 0)
    fw.mock('widget_get_prop_int', lambda w, k, d, *_: props.get((w, C.string_at(k)), d))
    fw.var('app_store__tabs_page', C.c_void_p).value = 1  # the App Store's tabs open
    fw.var('app_store__tab_names', C.c_void_p).value = C.addressof(fw.var('netupdate__sh_tabs', C.c_void_p * 2))
    h = fw.fn('page_h', C.c_int, C.c_int)(64)
    row, view = block(fw, size=0x200), block(fw, size=0x200)
    C.c_int.from_address(row + O['W_Y']).value, C.c_int.from_address(row + O['W_H']).value = 2 * h, h
    C.c_void_p.from_address(row + O['W_PARENT']).value = view
    fw.fn('store_state', None, C.c_void_p, C.c_int)(row, ST_UPDATE)

    def state():
        canvas = Canvas(fw)
        fw.fn('store_paint', None, C.c_void_p, C.c_void_p)(row, canvas.p)
        return [o.color for o in canvas.ops if o.kind == 'text' and o.rect[0] > 200]
    assert state() and all(light(c) for c in state())  # not selected: Update in white
    st('sel_w', C.c_void_p).value, st('sel_row').value = view, 2
    assert state() and all(dark(c) for c in state())  # its row selected, on the light card
    st('sel_widget', C.c_void_p).value, st('paint_w', C.c_void_p).value = row, row
    labels = style_ink(fw)  # what stock's white label takes on that row
    st('sel_widget', C.c_void_p).value, st('paint_w', C.c_void_p).value = 0, 0
    assert set(state()) == {labels}  # the state in the labels' own near-black
    st('sel_row').value = 1
    assert all(light(c) for c in state())  # another row


def painted_strip(fw, s):
    """The open page's strip painted once, at its height and tab, as the screen shows it before any tap: the taps
    pick by where its names or parts were drawn."""
    from test_games import Canvas
    w = block(fw, size=0x200)
    C.c_int.from_address(w + O['W_H']).value = fw.fn('app_store__strip_h', C.c_int)()
    fw.fn('store_tabs_set', None, C.c_void_p, C.c_int, C.POINTER(C.c_int))(w, s.sh.tab, (C.c_int * 3)())
    fw.fn('store_paint', None, C.c_void_p, C.c_void_p)(w, Canvas(fw).p)


@pytest.mark.parametrize('theme, x, tab', ((b'0', 0, 1), (b'0', -1, 0), (b'2', 105, 0), (b'2', 200, 1)))
def test_a_tap_on_the_tabs_switches_after_its_own_event(fw, theme, x, tab):
    """The new rows replace the strip, so the switch waits for a timer; the tap
    goes through the handler the strip binds for its own pointer-down, which lets the event go on (0); the timer runs
    once (0) and the strip is repainted when its tab changes; a tap after the timer has run starts another without
    removing one: the id it held may be another's by then. Minimal's x is from where its Games name takes taps."""
    Config(fw, THEME=theme)
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n[Games]\nyou/q2-bar Bar\n'})
    store_net(fw)
    fw.mock('widget_factory_create_widget', lambda *_: 88)
    s = Store(fw, card, wifi=0)
    painted_strip(fw, s)
    (touch, strip), = [a[2:4] for _, a in fw.calls('widget_on') if a[:2] == (88, O['EVT_POINTER_DOWN'])]
    tap = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(touch)
    event = block(fw, size=0x40)
    C.c_int.from_address(event + O['EVENT_X']).value = x + (fw.var('app_store__tab_x', C.c_int * 3)[1] if theme == b'0' else 0)
    timers = len(s.timers)
    assert tap(strip, event) == 0 and strip == 88
    assert s.sh.tab == 0 and len(s.timers) == timers + 1  # nothing yet: the strip is the event's
    painted = [a[0] for _, a in fw.calls('widget_invalidate_force')].count(88)
    assert C.CFUNCTYPE(C.c_int, C.c_void_p)(s.timers[-1])(None) == 0
    assert s.sh.tab == tab and s.details() == [[b'me', b'you'][tab].decode()]
    assert ([a[0] for _, a in fw.calls('widget_invalidate_force')].count(88) > painted) == bool(tab)
    removed = len(fw.calls('timer_remove'))
    tap(strip, event)
    assert len(s.timers) == timers + 2 and len(fw.calls('timer_remove')) == removed


def test_a_tap_s_timer_left_when_the_page_closes_picks_nothing(fw):
    """Closing the page leaves the strip no pick: the tap's timer, run after it, switches nothing."""
    Config(fw, THEME=b'2')
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n[Games]\nyou/q2-bar Bar\n'})
    store_net(fw)
    fw.mock('widget_factory_create_widget', lambda *_: 88)
    s = Store(fw, card, wifi=0)
    (touch, strip), = [a[2:4] for _, a in fw.calls('widget_on') if a[:2] == (88, O['EVT_POINTER_DOWN'])]
    event = block(fw, size=0x40)
    C.c_int.from_address(event + O['EVENT_X']).value = 300
    C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(touch)(strip, event)
    switch = s.timers[-1]
    s.close()
    assert not fw.var('app_store__tab_pick', C.c_void_p).value
    assert C.CFUNCTYPE(C.c_int, C.c_void_p)(switch)(None) == 0 and s.sh.tab == 0


def test_a_row_s_state_is_laid_out_once_its_detail_to_the_row_s_end_only_with_no_state(fw):
    """store_state under Modern, whose rows start at 36: the name (at 4, 32 high) stops at 267, 8 px before the state
    word's place at 275 (84 px, 16 from the edge); so does the detail under it (at 36, 24 high), unless there is no
    word (-1), when it runs to 359. A row's first state is laid out whatever it is, -1 too; the same one again is not;
    each change repaints the row."""
    Config(fw, THEME=b'2')
    props, moves = {}, []
    fw.mock('widget_get_prop_int', lambda w, k, d, *_: props.get((w, C.string_at(k)), d))
    fw.mock('widget_set_prop_int', lambda w, k, v, *_: props.__setitem__((w, C.string_at(k)), C.c_int(v).value) or 0)
    fw.mock('widget_get_child', lambda w, i, *_: 500 + i)
    fw.mock('widget_move_resize', lambda w, *box: moves.append((w, *(C.c_int(v).value for v in box[:4]))) or 0)
    state = fw.fn('store_state', None, C.c_void_p, C.c_int)
    state(9, -1)
    assert moves == [(500, 36, 4, 231, 32), (501, 36, 36, 323, 24)] and props[(9, b'_state')] == -1
    state(9, -1)
    assert len(moves) == 2 and [a[0] for _, a in fw.calls('widget_invalidate_force')] == [9]
    state(9, 1)
    assert moves[2:] == [(500, 36, 4, 231, 32), (501, 36, 36, 231, 24)] and props[(9, b'_state')] == 1
    assert len(fw.calls('widget_invalidate_force')) == 2


def test_a_checks_age_counts_the_time_slept_in_standby(fw):
    """CLOCK_MONOTONIC stops in Standby's suspend: an overnight sleep must not leave the list "Checked just now"."""
    card = Disk(fw)
    store_net(fw)
    s = Store(fw, card)
    s.run()
    s.close()
    s.slept, s.wifi = 3600, 0  # an hour in Standby, no time awake
    s.open()
    assert s.check_label() == 'Checked 1 h ago'
    s.close()
    s.wifi = 1
    s.open()
    assert s.sh.job == JOB_CHECK  # over SH_STALE_MS old: checked again


@pytest.mark.parametrize('icon', [-1, 0, 9])  # theme, fallback, listed app
def test_an_armed_line_runs_to_the_rows_end_with_no_state_beside_it(fw, icon):
    """The confirmation uses the state's space. Both labels stay clear of the icon."""
    moved = {}
    props = {(9, b'_icon'): icon}
    fw.mock('widget_get_child', lambda item, i, *_: 500 + i)
    fw.mock('widget_move_resize', lambda w, x, y, wd, h, *_: moved.__setitem__(w, (x, wd)) or 0)
    fw.mock('widget_set_prop_int', lambda w, k, v, *_: props.__setitem__((w, C.string_at(k)), C.c_int(v).value) or 0)
    fw.mock('widget_get_prop_int', lambda w, k, d, *_: props.get((w, C.string_at(k)), d))
    state, x = fw.fn('store_state', None, C.c_void_p, C.c_int), fw.fn('page_x', C.c_int)()
    if icon >= 0:
        x += 40 + 12
    state(9, -1)  # armed: no state
    assert moved[501] == (x, 375 - 16 - x) and moved[500] == (x, 375 - 16 - 84 - 8 - x)
    state(9, ST_INSTALL)
    assert moved[501] == (x, 375 - 16 - 84 - 8 - x) and moved[500] == moved[501]  # clear of the state, as the name


class Sw(C.Structure):
    """smart_wifi.c's state: the action held for the link is hold_fn(hold_ctx), on the page named hold_name."""
    _fields_ = [('at', C.c_uint), ('busy_at', C.c_uint), ('woke_at', C.c_uint), ('hold_timer', C.c_uint), ('wlan_at', C.c_uint),
                ('off', C.c_int), ('quiet', C.c_int), ('armed', C.c_int), ('up', C.c_int), ('held', C.c_int),
                ('lone', C.c_int), ('hold_fn', C.c_void_p), ('hold_ctx', C.c_void_p), ('hold_win', C.c_void_p), ('hold_name', C.c_char * 32),
                ('linked_at_sleep', C.c_int)]


def waking(fw):
    """Smart Wi-Fi bringing the radio back with the App Store the page in use: what needs the link is held for it."""
    name = C.create_string_buffer(b'apps_page')
    fw.mock('window_manager', lambda *_: 66)  # its one child, the page (Store's widget_get_child)
    fw.mock('widget_count_children', lambda *_: 1)
    fw.mock('widget_get_prop_str', lambda w, k, d, *_: C.addressof(name))
    fw.mock('tk_strcmp', lambda a, b, *_: C.string_at(a) != C.string_at(b))  # the page in use isn't a toast
    fw.mock('time_now_ms', lambda *_: 2)
    sw = fw.var('smart_wifi__sw', Sw)
    sw.woke_at = 1
    return sw


def test_a_press_held_for_wifi_through_a_real_click_follows_its_app(fw):
    """sh_click's own hold (need_link) keeps sh_held and the app, not sh_click and the row: run after a tab switch,
    the row that now holds another app is never pressed."""
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n[Games]\nyou/q2-bar Bar\n'})
    store_net(fw)
    s = Store(fw, card, wifi=0)
    sw = waking(fw)
    s.click(1)  # Foo's Install
    assert sw.hold_fn and s.sh.job == 0 and s.toasts[-1] == 'Connecting to Wi-Fi…'
    fn, ctx = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(sw.hold_fn), sw.hold_ctx
    key = fw.fn('store_tabs_key', C.c_int, C.c_void_p, C.c_uint)
    key(77, O['KEY_FWD_BTN'])  # Games: Bar is row 1 now
    s.wifi = 3
    fw.mock('networkGetConnectStatus', lambda *_: 1)
    assert C.CFUNCTYPE(C.c_int, C.c_void_p)(s.timers[-1])(None) == 0  # hold_link: the link is up, the press runs
    assert sw.hold_fn is None and s.sh.job == 0 and not s.workers  # Foo's row is gone: nothing, never Bar
    key(77, O['KEY_BACK_BTN'])
    sw.held = 1  # as hold_link runs it
    fn(ctx, None)
    assert s.sh.job == JOB_INSTALL and s.sh.app == 0  # back on Apps: the press kept was Foo's


@pytest.mark.parametrize('wifi, remove, job', [(3, 0, JOB_CHECK), (0, 0, 0), (3, 1, JOB_REMOVE)])
def test_the_opening_check_waits_for_smart_wifis_link(fw, wifi, remove, job):
    """Opened while Smart Wi-Fi brings the radio back, the page shows the card's list and holds its check for the link
    (sh_check): the opening check, not Check for Updates' own. It starts only with a link, and never beside a job
    started meanwhile: a Remove's two presses need no link, so they don't take the held check's place."""
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n', b'/mnt/mmc/.q2/store/apps/foo.tag': b'1.0',
                     b'/mnt/mmc/.q2/store/apps/foo.files': b'.foo/q2-foo\n', FOO_APP: b'\x7fELF foo'})
    store_net(fw)
    sw = waking(fw)
    s = Store(fw, card, wifi=0)
    assert sw.hold_fn and sw.hold_name == b'apps_page' and s.toasts == ['Connecting to Wi-Fi…']
    assert s.sh.job == 0 and not s.workers and s.labels() == ['Installed']  # the card's list meanwhile, no check yet
    held = sw.hold_fn
    if remove:
        s.click(1)
        s.click(1)
    assert sw.hold_fn == held and len(s.workers) == remove
    s.wifi = wifi
    sw.held = 1  # as hold_link runs it, the link up or given up on
    C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(sw.hold_fn)(sw.hold_ctx, None)
    assert s.sh.job == job and len(s.workers) == (job != 0) and s.sh.manual == 0  # one worker at most, the first
    assert (s.check_label() == 'Checking…') == (job == JOB_CHECK) and s.toasts == ['Connecting to Wi-Fi…']


def test_a_delayed_opening_check_clears_the_old_rows_removal_confirmation(fw):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n', b'/mnt/mmc/.q2/store/apps/foo.tag': b'2.0',
                     b'/mnt/mmc/.q2/store/apps/bar.tag': b'2.0'})
    store_net(fw, listed=b'me/q2-bar Bar\n[Games]\nme/q2-foo Foo\n')
    sw = waking(fw)
    s = Store(fw, card, wifi=0)
    s.click(1)  # Foo, before the opening check gets its link
    assert s.labels() == ['Press again to delete app and data']
    s.wifi, sw.held = 3, 1
    C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(sw.hold_fn)(sw.hold_ctx, None)
    s.run()
    assert s.labels() == ['Installed']  # Bar now occupies Foo's row
    s.click(1)
    assert not s.sh.job and s.labels() == ['Press again to delete app and data']


def test_next_through_ringnav_opens_games_before_stocks_skip(fw):
    """ringnav's hook: on the App Store, Next's key-up is the tabs' (STOP), never a track skip."""
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n[Games]\nyou/q2-bar Bar\n'})
    store_net(fw)
    s = Store(fw, card, wifi=0)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    event = C.create_string_buffer(0x40)
    C.c_uint.from_buffer(event, O['EVENT_KEY']).value = O['KEY_FWD_BTN']
    assert fw.fn('ringnav', C.c_int, C.c_void_p, C.c_void_p)(None, event) == 11  # STOP: stock's skip never sees it
    assert s.sh.tab == 1 and s.details() == ['you']


def test_classic_moves_the_list_under_the_tabs_strip(fw):
    """Classic has no title row: the list moves down the strip's 44 px, held to the page's height."""
    Config(fw, THEME=b'1')
    moved = {}
    fw.mock('widget_move_resize', lambda w, x, y, wd, h, *_: moved.__setitem__(w, (x, y, wd, h)) or 0)
    fw.mock('widget_get_prop_int', lambda w, k, d, *_: 400 if C.string_at(k) == b'h' else d)
    page, view, lst = (block(fw, size=0x200) for _ in range(3))
    C.c_void_p.from_address(view + O['W_PARENT']).value = lst
    C.c_int.from_address(lst + O['W_Y']).value, C.c_int.from_address(lst + O['W_H']).value = 10, 390
    tabs = fw.fn('store_tabs', C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p, C.c_int, C.c_void_p)
    tabs(page, view, None, 2, None)
    assert moved[lst] == (0, 54, 375, 346) and moved[view] == (0, 0, 375, 346)
    tabs(0, 0, None, 0, None)  # closed


# The Themes tab: themes.list's themes (shelf_themes_read), each installed from its release's zip into .q2/themes/<id>
# on the card, which is what makes its row INSTALLED (its theme.txt's version line, else UPDATE).
TH_ROW, TH_MAX = SH_MAX + 2, 32
ALL_WAITING = 1  # sh.batch's, an app in Update All not yet done
TH_LIST = b'/mnt/mmc/.q2/store/themes.list'
TH_GET = b'https://github.com/DiamondBond/q2-pod-themes/releases/download/'
CHALK = b'/mnt/mmc/.q2/themes/chalk/theme.txt'
PICK = b'/mnt/data/q2pod-theme.pick'
THEME_LEVEL = int(re.findall(r'#define THEME_LEVEL (\d)', (host.ROOT/'patch/peq.h').read_text())[0])
assert THEME_LEVEL == 6  # FORMAT.md's bundled dark and light modes
LISTED_THEMES = b'# id  version  level  Name\nchalk  2  1  Chalk\nslate  1  1  Slate Night\nabove  1  %d  Above\n' % (THEME_LEVEL + 1)


class Theme(C.Structure):
    _fields_ = [('id', C.c_char * 16), ('version', C.c_char * 8), ('name', C.c_char * 28), ('level', C.c_ubyte)]


def themes_read(fw, text, count=32):
    out = (Theme * count)()
    n = fw.fn('shelf_themes_read', C.c_int, C.c_char_p, C.c_void_p, C.c_int)(text, out, count)
    return [(t.id, t.version, t.name) for t in out[:n]]


@pytest.mark.parametrize('line', [
    b'', b'   ', b'# chalk  2  1  Chalk',
    b'chalk 2 1 Chalk', b'chalk  2 1  Chalk', b'chalk  2  1 Chalk',  # fields one space apart
    b'chalk  2  1', b'chalk  2  1    ', b'chalk\t2  1  Chalk', b'chalk  2\t1  Chalk',
    b'pa/per  2  1  Chalk', b'..  2  1  Chalk', b'../x  2  1  Chalk', b'.  2  1  Chalk', b'Chalk  2  1  Chalk',
    b"pa'per  2  1  Chalk", b'pa$per  2  1  Chalk', b'pa;per  2  1  Chalk', b'a' * 16 + b'  2  1  Chalk',
    b'a' * 64 + b'  2  1  Chalk',
    b'q2  2  1  Chalk', b'coverflow  2  1  Chalk', b'tidal  2  1  Chalk',  # the firmware's own card folders
    b'chalk  12345678  1  Chalk', b'chalk  2/3  1  Chalk', b"chalk  2'  1  Chalk", b'chalk  $(x)  1  Chalk',
    b'chalk  2  0  Chalk', b'chalk  2  %d  Chalk' % (THEME_LEVEL + 1), b'chalk  2  11  Chalk', b'chalk  2  x  Chalk',
    b'chalk  2  -1  Chalk', b'chalk  2  1  ' + b'n' * 28, b'chalk  2  1  Pa\x01per', b'chalk  2  1  Pa\x7fper',
    b'chalk  2  1  Pa\tper', b'chalk  2  1  Pa\rper',
])
@pytest.mark.hostile('netupdate.c:th_move', 'netupdate.c:unzip')
def test_a_themes_line_out_of_shape_is_skipped_whole_and_the_next_read(fw, line):
    """Each id is valid_id's (a card folder's name in a shell command and a URL): no '/', no '..', no upper case, no
    quote, 15 bytes at most, none of the firmware's own folders; the version 7 bytes of a tag's at most; the level one
    this firmware draws whole; the name 27 bytes at most with no control byte; fields two spaces apart or more."""
    assert themes_read(fw, line + b'\nslate  1  1  Slate Night\n') == [(b'slate', b'1', b'Slate Night')]


def test_a_themes_line_at_its_longest_and_as_lines_end(fw):
    text = (b'a' * 15 + b'   1234567  1     ' + b'n' * 27 + b'  \r\n' + b'x-2  .a_Z-9  %d  Caf\xc3\xa9 Two\r\n' % THEME_LEVEL +
            b'last  1  1  Last')
    assert themes_read(fw, text) == [(b'a' * 15, b'1234567', b'n' * 27), (b'x-2', b'.a_Z-9', 'Café Two'.encode()),
                                     (b'last', b'1', b'Last')]
    assert len(themes_read(fw, text, 2)) == 2 and themes_read(fw, None) == []


@pytest.mark.hostile('netupdate.c:th_move', 'netupdate.c:unzip')
def test_hostile_themes_lists(fw):
    ids, tags = set(b'abcdefghijklmnopqrstuvwxyz0123456789-'), set(b'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-')
    for text in hostile(41, [LISTED_THEMES, b'a-1  77  1  Name Two\r\nb  1  1  B\n'], alphabet=b' \t\n\r#.-/\x01Q\x7f19'):
        for id_, version, name in themes_read(fw, text.split(b'\0')[0]):
            assert 1 <= len(id_) <= 15 and set(id_) <= ids and 1 <= len(version) <= 7 and set(version) <= tags
            assert 1 <= len(name) <= 27 and min(name) >= 32 and 127 not in name


def theme_txt(version=b'2', name=b'Chalk', before=b''):
    return b'q2theme 1\nname %s\n%sversion %s\nbase compact\nend\n' % (name, before, version)


def theme_zip(id_='chalk', files=None):
    """A theme's release zip: its folder under Q2Pod/themes, with what its unpack leaves out: macOS's file, another
    theme's folder, an app's and a file at the top."""
    return app_zip(files or {f'Q2Pod/themes/{id_}/theme.txt': theme_txt(), f'Q2Pod/themes/{id_}/LICENSE.txt': b'MIT',
                             f'Q2Pod/themes/{id_}/._theme.txt': b'macOS', 'Q2Pod/themes/slate/theme.txt': b'not this one',
                             f'.{id_}/q2-{id_}': b'\x7fELF', 'README.txt': b'read me'})


def theme_store(fw, files=None, listed=LISTED_THEMES, zip_=None, wifi=0):
    """The App Store opened on a Disk holding listed as its themes.list, then on its Themes tab; a Net with the themes'
    list and the zips ahead of store_net's replies."""
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n', TH_LIST: listed, **(files or {})})
    net = store_net(fw)
    net.replies = {THEMES_URL: (0, 200, None, listed), TH_GET: (0, 200, None, zip_ or theme_zip()), **net.replies}
    fw.mock('widget_factory_create_widget', lambda *_: 88)  # the strip
    s = Store(fw, card, wifi=wifi)
    s.net = net
    fw.fn('shelf_tab', None, C.c_int)(2)
    return s


def theme_rows(fw, s):
    themes = fw.var('shelf_themes', Theme * 32)
    return [themes[s.sh.map[r] - TH_ROW].name.decode() for r in range(s.sh.rows) if s.sh.map[r] >= TH_ROW]


def test_the_themes_tab_lists_the_cards_themes_with_their_states(fw):
    """The card's themes.list as the page opens: its themes of this firmware's level by name, none on the other
    tabs. A theme's detail is blank (the list names no author); its state is its theme.txt's: none INSTALL, its version
    line the list's INSTALLED, another or none in the file's first 510 bytes UPDATE. The Themes tab's badge counts its
    UPDATE rows; Update All, the apps' own, doesn't show for them."""
    listed = LISTED_THEMES + b'late  1  1  Late\nbare  1  1  Bare\n'
    s = theme_store(fw, {CHALK: theme_txt(b'2'), b'/mnt/mmc/.q2/themes/slate/theme.txt': theme_txt(b'0'),
                         b'/mnt/mmc/.q2/themes/late/theme.txt': theme_txt(b'1', before=b'author ' + b'x' * 500 + b'\n'),
                         b'/mnt/mmc/.q2/themes/bare/theme.txt': b'q2theme 1\nname Bare\nend\n'}, listed=listed)
    assert theme_rows(fw, s) == ['Bare', 'Chalk', 'Late', 'Slate Night'] and fw.var('shelf_tn', C.c_int).value == 4
    assert s.labels() == ['Update', 'Installed', 'Update', 'Update'] and set(s.details()) <= {'', ' '}
    assert s.props[(88, '_b2')] == 3 and (s.props[(88, '_b0')], s.props[(88, '_b1')]) == (0, 0) and s.all_label() is None
    fw.fn('shelf_tab', None, C.c_int)(0)
    assert theme_rows(fw, s) == [] and s.labels() == ['Install']  # Apps: Foo


def test_update_all_stays_off_the_themes_tab(fw):
    """Update All updates apps and games: it shows on their tabs while one offers Update, and not over the themes'
    UPDATE rows, which it leaves alone."""
    s = theme_store(fw, {CHALK: theme_txt(b'1'), b'/mnt/mmc/.q2/store/apps/foo.tag': b'1.0'})
    fw.var('shelf_apps', ShelfApps)[0].latest = b'2.0'
    fw.fn('shelf_tab', None, C.c_int)(0)
    assert s.all_label() is not None and s.labels() == ['Update']
    fw.fn('shelf_tab', None, C.c_int)(2)
    assert s.all_label() is None and s.labels() == ['Update', 'Install']


@pytest.mark.parametrize('text, state', [
    (theme_txt(b'2'), 'Installed'), (theme_txt(b'2').replace(b'\n', b'\r\n'), 'Installed'), (b'', 'Install'),
    (theme_txt(b'12345678'), 'Update'), (theme_txt(b'2 2'), 'Update'), (theme_txt(b'2', before=b'x' * 510 + b'\n'), 'Update'),
    (b'version 2', 'Update'), (b'q2theme 1\n\0version 2\n', 'Update'), (b'\xff' * 600 + b'\nversion 2\n', 'Update'),
], ids=['its version', 'CRLF', 'empty', 'too long', 'two words', 'past 510 bytes', 'no line end', 'after a NUL', 'binary'])
@pytest.mark.hostile('netupdate.c:th_move', 'netupdate.c:unzip')
def test_a_theme_txt_reads_installed_only_by_its_whole_version_line(fw, text, state):
    """A theme's state from its card file, whatever is in it: INSTALLED only for a version line in the first 510
    bytes that is the list's, word for word; a file with none (cut short, too long, binary) UPDATE, so its press
    installs it again whole."""
    s = theme_store(fw, {CHALK: text})
    assert s.labels()[0] == state


@pytest.mark.parametrize('reply, kept', [((0, 200, None, LISTED_THEMES), True), ((0, 200, None, b'me/q2-foo Foo\n'), False),
                                         ((0, 404, None, b''), False), ((7, 0, None), False),
                                         ((0, 200, None, LISTED_THEMES + b'#' * (1 << 16)), False)],
                         ids=['a theme', 'none', '404', 'no network', 'over 64 KB'])
def test_a_check_keeps_the_themes_list_only_with_a_theme_in_it(fw, reply, kept):
    """The check fetches themes.list after a list that came and keeps it as fetched for the tab offline, only when a
    line of it is a theme's and it is under 64 KB: else the card's copy stays. It changes neither the check's result
    nor its toast, which counts apps alone (Chalk's UPDATE here is not told)."""
    old = b'slate  1  1  Slate Night\n'
    card = Disk(fw, {TH_LIST: old, CHALK: theme_txt(b'1')})
    net = store_net(fw)
    net.replies = {THEMES_URL: reply, **net.replies}
    s = Store(fw, card)
    assert s.run() == 0 and s.toasts == [] and s.check_label() == 'Checked just now' and THEMES_URL in net.urls
    assert card.files[TH_LIST] == (reply[3] if kept else old) and TH_LIST + b'.tmp' not in card.files
    saves = [e for e in card.log if e[0] in ('fsync', 'rename')]  # each list's own name synced after its rename, as FAT needs
    for name in (SOURCES, *[TH_LIST] * kept):
        at = saves.index(('rename', name + b'.tmp', name))
        assert saves[at + 1] == ('fsync', name)
    fw.fn('shelf_tab', None, C.c_int)(2)
    assert theme_rows(fw, s) == (['Chalk', 'Slate Night'] if kept else ['Slate Night'])


def on_card(card):
    return {k: v for k, v in card.files.items() if k.startswith(b'/mnt/')}


def test_a_theme_installs_into_its_folder_and_removes_without_a_trace(fw):
    """An install asks for the list and its line's zip (no API), unpacks Q2Pod/themes/<id> only, and moves the folder
    into place whole; no app's .files or tag; no app folder is busy meanwhile. The picked theme's copy is taken again
    (theme_sync), a restart applying it. Removed, the folder goes, and the pick's copy with it (theme_removing); an
    app's install then says its own toast."""
    Config(fw, THEME_ID=b'chalk')
    s = theme_store(fw)
    s.card.files[PICK] = theme_txt(b'1')  # after the page's start, which ends a pick of another base
    before = on_card(s.card)
    s.online_click(1)  # Chalk's Install
    assert s.sh.job == JOB_INSTALL and s.sh.app == TH_ROW and fw.fn('shelf_busy', C.c_char_p)() is None
    assert s.run() == 0 and s.toasts[-1] == 'Theme saved. Restart to apply' and s.labels() == ['Installed', 'Install']
    assert s.net.urls == [THEMES_URL, TH_GET + b'chalk-2/chalk.zip']
    added = {k: v for k, v in on_card(s.card).items() if before.get(k) != v}
    assert added == {CHALK: theme_txt(), b'/mnt/mmc/.q2/themes/chalk/LICENSE.txt': b'MIT', PICK: theme_txt()}
    assert not [k for k in s.card.files if b'staging' in k]
    log = s.card.log  # a new card has no .q2/themes: made before the folder's rename into it
    into = next(k for k, e in enumerate(log) if e[0] == 'rename' and e[2].startswith(b'/mnt/mmc/.q2/themes/'))
    assert {('mkdir', b'/mnt/mmc/.q2'), ('mkdir', b'/mnt/mmc/.q2/themes')} <= set(log[:into])
    s.click(1)
    assert s.labels()[0] == 'Press again to remove' and not s.workers
    s.click(1)
    assert s.run() == 0 and s.toasts[-1] == 'Theme removed. Restart to finish' and s.labels() == ['Install', 'Install']
    assert on_card(s.card) == {k: v for k, v in before.items() if k != PICK}
    fw.fn('shelf_tab', None, C.c_int)(0)
    s.click(1)  # Foo's Install: its own toast, not the theme's note (sh_start clears it)
    assert s.run() == 0 and s.toasts[-1].startswith('Foo is ready')


def test_a_failed_theme_removal_keeps_the_active_copy(fw):
    Config(fw, THEME_ID=b'chalk')
    s = theme_store(fw, {CHALK: theme_txt()})
    s.card.files[PICK] = theme_txt()
    s.card.system = lambda cmd: 1 if cmd.startswith(b'rm -rf ') else s.card.shell(cmd)
    s.click(1)
    s.click(1)
    s.run()
    assert s.toasts[-1] == "Can't write to the card" and s.labels()[0] == 'Installed'
    assert s.card.files[PICK] == s.card.files[CHALK] == theme_txt()


def test_an_update_of_the_theme_in_use_whose_copy_fails_says_so(fw):
    """The pick's theme updated to a theme.txt its copy can't take (no base line): the folder is the new one, the
    pick's copy stays as it was, and the toast says the copy failed."""
    Config(fw, THEME_ID=b'chalk')
    no_base = b'q2theme 1\nname Chalk\nversion 2\nend\n'
    s = theme_store(fw, {CHALK: theme_txt(b'1')}, zip_=theme_zip(files={'Q2Pod/themes/chalk/theme.txt': no_base}))
    s.card.files[PICK] = theme_txt(b'1')
    s.online_click(1)
    assert s.run() == 0 and s.toasts[-1] == 'Could not save theme' and s.labels()[0] == 'Installed'
    assert s.card.files[CHALK] == no_base and s.card.files[PICK] == theme_txt(b'1')


@pytest.mark.parametrize('case, said', [('unpack fails', "Can't write to the card"), ('404', 'No update for this build'),
                                        ('no folder', 'The download is not a usable app'),
                                        ('traversal', 'The download is not a usable app'),
                                        ('no theme.txt', 'The download is not a usable app'),
                                        ('not the listed version', 'The download is not a usable app'),
                                        ('over 1 MB', 'The download is not a usable app'),
                                        ('nine files', 'The download is not a usable app')])
@pytest.mark.hostile('netupdate.c:th_move', 'netupdate.c:unzip')
def test_a_theme_update_that_fails_leaves_the_folder_there(fw, case, said):
    """A cut unpack, a missing zip, a zip without the theme's folder or with a '..' entry, a folder without a theme.txt
    or one of another version than the list's, a folder over 1 MB unpacked (FORMAT.md's files come to 835,584 bytes at
    most) or of more than its 8 files (TH_FILES): the installed folder stays as it was (UPDATE, not INSTALLED, and never
    half new) and staging goes."""
    zip_ = {'no folder': theme_zip(files={'Q2Pod/themes/slate/theme.txt': theme_txt()}),
            'traversal': theme_zip(files={'Q2Pod/themes/chalk/theme.txt': theme_txt(), 'Q2Pod/themes/chalk/../../x': b'x'}),
            'no theme.txt': theme_zip(files={'Q2Pod/themes/chalk/LICENSE.txt': b'MIT'}),
            'not the listed version': theme_zip(files={'Q2Pod/themes/chalk/theme.txt': theme_txt(b'1', name=b'New')}),
            'over 1 MB': theme_zip(files={'Q2Pod/themes/chalk/theme.txt': theme_txt(),
                                          'Q2Pod/themes/chalk/backdrop.png': b'\0' * (1 << 20)}),
            'nine files': theme_zip(files={'Q2Pod/themes/chalk/theme.txt': theme_txt(),
                                           **{f'Q2Pod/themes/chalk/{k}.png': b'x' for k in range(8)}})}
    s = theme_store(fw, {CHALK: theme_txt(b'1')}, zip_=zip_.get(case))
    s.card.unpack_fails = case == 'unpack fails'
    if case == '404':
        s.net.replies[TH_GET] = (0, 404, None, b'')
    s.online_click(1)
    assert s.run() == 0 and s.toasts[-1] == said and s.labels()[0] == 'Update' and s.card.files[CHALK] == theme_txt(b'1')
    assert [k for k in s.card.files if k.startswith(b'/mnt/mmc/.q2/themes/')] == [CHALK] and not [k for k in s.card.files if b'staging' in k]


def test_a_theme_update_replaces_its_folder_whole(fw):
    """An update's folder takes the old one's place whole: a file the new version dropped goes with the old folder,
    discarded only after the new one is in place."""
    s = theme_store(fw, {CHALK: theme_txt(b'1'), b'/mnt/mmc/.q2/themes/chalk/bar.png': b'old'})
    s.online_click(1)
    assert s.run() == 0 and s.toasts[-1] == 'Chalk is ready in Appearance' and s.labels()[0] == 'Installed'
    assert {k: v for k, v in s.card.files.items() if b'/.q2/themes/' in k} == {
        CHALK: theme_txt(), b'/mnt/mmc/.q2/themes/chalk/LICENSE.txt': b'MIT'}
    assert not [k for k in s.card.files if b'staging' in k]


def test_a_theme_update_removes_the_old_font_from_card_and_flash(fw):
    Config(fw, THEME_ID=b'chalk')
    font = b'/mnt/mmc/.q2/themes/chalk/regular.ttf'
    s = theme_store(fw, {CHALK: theme_txt(b'1'), font: b'old font'})
    s.card.files[PICK] = s.card.files[CHALK]
    assert fw.fn('theme_sync', C.c_char_p, C.c_char_p)(b'chalk') == b'Theme saved. Restart to apply'
    assert s.card.files[PICK + b'.regular.ttf'] == b'old font'
    s.online_click(1)
    assert s.run() == 0 and s.toasts[-1] == 'Theme saved. Restart to apply'
    assert s.card.files[PICK] == s.card.files[CHALK] == theme_txt()
    assert font not in s.card.files and PICK + b'.regular.ttf' not in s.card.files


@pytest.mark.parametrize('now, said', [((0, 200, None, b'slate  1  1  Slate Night\n'), 'No update for this build'),
                                       ((0, 200, None, b'# chalk  2  1  Chalk\nslate  1  1  Slate\n'), 'No update for this build'),
                                       ((0, 200, None, b'chalk  2  %d  Chalk\nslate  1  1  Slate\n' % (THEME_LEVEL + 1)), 'No update for this build'),
                                       ((0, 200, None, b'# chalk  2  1  Chalk\n'), 'No update for this build'),
                                       ((0, 200, None, b'chalk  2  %d  Chalk\n' % (THEME_LEVEL + 1)), 'No update for this build'),
                                       ((7, 0, None), "Can't reach GitHub"), ((0, 404, None, b'chalk  2  1  Chalk\n'), "Can't reach GitHub")],
                         ids=['gone', 'commented out', 'past this firmware', 'none left', 'none left for this firmware', 'no reply', 'no list'])
@pytest.mark.parametrize('installed', [False, True])
def test_a_theme_withdrawn_since_the_cards_list_is_not_installed(fw, now, said, installed):
    """As an app's: the row is the card's list of days ago, and its zip is still there to be had."""
    s = theme_store(fw, {CHALK: theme_txt(b'1')} if installed else {})
    s.net.replies[THEMES_URL] = now
    before = dict(s.card.files)
    s.online_click(1)
    assert s.run() == 0 and s.toasts[-1] == said and s.net.urls == [THEMES_URL]
    assert s.card.files == before and s.labels()[0] == ('Update' if installed else 'Install')


def test_a_theme_the_list_has_moved_on_from_still_installs(fw):
    """Its line's version and name changed since: the row's own version comes, and reads Update at the next check."""
    s = theme_store(fw)
    s.net.replies[THEMES_URL] = (0, 200, None, b'slate  1  1  Slate Night\nchalk  3  2  Chalk Two\n')
    s.online_click(1)
    assert s.run() == 0 and s.toasts[-1] == 'Chalk is ready in Appearance' and s.card.files[CHALK] == theme_txt()
    assert s.net.urls == [THEMES_URL, TH_GET + b'chalk-2/chalk.zip'] and s.labels()[0] == 'Installed'
    s.seconds += 3600
    s.online_click(0)  # Check for Updates
    assert s.run() == 0 and s.labels()[0] == 'Update'


def test_a_theme_install_cancelled_while_it_asks_for_the_list_installs_nothing(fw):
    s = theme_store(fw)
    s.net.during = lambda k: setattr(s.sh, 'cancel', 1)
    s.online_click(1)
    assert s.run() == 0 and s.net.urls == [THEMES_URL] and CHALK not in s.card.files and s.toasts[-1] == 'Download cancelled'


def test_a_theme_takes_one_update_after_another(fw):
    """docs/internals.md: an install leaves an old folder still in staging alone, so each update clears its own."""
    s = theme_store(fw, {CHALK: theme_txt(b'1')})
    for version in (b'2', b'3'):
        s.net.replies[THEMES_URL] = (0, 200, None, b'chalk  %s  1  Chalk\n' % version)
        s.net.replies[TH_GET] = (0, 200, None, theme_zip(files={'Q2Pod/themes/chalk/theme.txt': theme_txt(version)}))
        s.seconds += 3600
        s.online_click(0)  # Check for Updates
        assert s.run() == 0 and s.labels() == ['Update']
        s.online_click(1)
        assert s.run() == 0 and s.toasts[-1] == 'Chalk is ready in Appearance' and s.labels() == ['Installed']
        assert s.card.files[CHALK] == theme_txt(version) and not [k for k in s.card.files if b'theme-old' in k]


@pytest.mark.parametrize('what', ['app zip', 'theme zip', 'app list', 'theme list'])
def test_the_store_never_follows_a_redirect_to_plain_http(fw, what):
    """A theme's zip has no digest and a list decides what is offered: the site's certificate is their only check."""
    s = theme_store(fw)
    if what.startswith('app'):
        fw.fn('shelf_tab', None, C.c_int)(0)
    url = {'app zip': b'https://h/', 'theme zip': TH_GET, 'app list': b'https://raw', 'theme list': THEMES_URL}[what]
    body = {'app list': b'me/q2-evil Evil\n', 'theme list': b'evil  1  1  Evil\n'}.get(what) or s.net.replies[url][3]
    s.net.replies[url] = (0, 200, None, body, 'http')
    s.seconds += 3600
    before = dict(s.card.files)
    s.online_click(1 if what.endswith('zip') else 0)
    s.run()
    assert [u for u in s.net.urls if u.startswith(url)] and s.card.files == before
    if what.endswith('zip'):
        assert s.toasts[-1] == "Can't reach GitHub"


def test_a_theme_of_formats_eight_files_installs(fw):
    """A zip of all eight of FORMAT.md's files, TH_FILES, installs whole."""
    files = {f'Q2Pod/themes/chalk/{n}': b'x' for n in ('LICENSE.txt', 'regular.ttf', 'bold.ttf', 'bar.png', 'select.png',
                                                       'playing.png', 'backdrop.png')}
    s = theme_store(fw, zip_=theme_zip(files={'Q2Pod/themes/chalk/theme.txt': theme_txt(), **files}))
    s.online_click(1)
    assert s.run() == 0 and s.toasts[-1] == 'Chalk is ready in Appearance' and s.labels()[0] == 'Installed'
    assert {k for k in s.card.files if b'/.q2/themes/' in k} == {CHALK, *(b'/mnt/mmc/.q2/' + k[6:].encode() for k in files)}


def test_one_download_updates_the_whole_collection_and_keeps_the_selected_variant(fw):
    """The default uses the root. Ten other looks push the zip past both single-theme limits."""
    Config(fw, THEME_ID=b'chalk')
    variants = b'variant plain Plain\n' + b''.join(b'variant v%d Colour %d\n' % (i, i) for i in range(10))
    root = theme_txt().replace(b'end\n', variants + b'end\n')
    files = {'Q2Pod/themes/chalk/theme.txt': root, 'Q2Pod/themes/chalk/bar.png': b'shared',
             **{f'Q2Pod/themes/chalk/variants/v{i}/playing.png': bytes([i]) * 120000 for i in range(10)},
             'Q2Pod/themes/chalk/variants/v8/theme.txt': b'color bg #123456\n'}
    old = {CHALK: theme_txt(b'1'), b'/mnt/mmc/.q2/themes/chalk/variants/gone/bar.png': b'old'}
    s = theme_store(fw, old, listed=b'chalk  2  5  Chalk\n', zip_=theme_zip(files=files))
    s.card.files[PICK] = old[CHALK].replace(b'end\n', b'variant-id v8\nend\n')
    assert theme_rows(fw, s) == ['Chalk'] and s.labels() == ['Update']
    s.online_click(1)
    assert s.run() == 0 and s.labels() == ['Installed'] and s.net.urls == [THEMES_URL, TH_GET + b'chalk-2/chalk.zip']
    assert {k: v for k, v in s.card.files.items() if b'/.q2/themes/' in k} == {
        b'/mnt/mmc/.q2/' + k[6:].encode(): v for k, v in files.items()}
    assert s.card.files[PICK].endswith(b'color bg #123456\nvariant-id v8\nend\n')
    assert s.card.files[PICK + b'.playing.png'] == bytes([8]) * 120000 and s.card.files[PICK + b'.bar.png'] == b'shared'
    s.click(1)
    s.click(1)
    assert s.run() == 0 and s.labels() == ['Install']
    assert not [p for p in s.card.files if b'/.q2/themes/' in p or p.startswith(PICK)]


@pytest.mark.parametrize('case', ['good', 'missing mode', 'wrong id', 'wrong half', 'wrong accents', 'bad variant', 'pair',
                                  'whole theme in mode'])
def test_a_level_six_update_checks_both_modes_before_replacing_the_old_folder(fw, case):
    Config(fw, THEME_ID=b'chalk')
    old = theme_txt(b'1').replace(b'end\n', b'pair ink\ncolor bg #17171a\nend\n')
    partner = b'/mnt/mmc/.q2/themes/ink/theme.txt'
    previous = {CHALK: old, partner: theme_txt(b'1')}
    parts = {'theme.txt': theme_txt().replace(b'end\n', b'bundle chalk\nend\n'),
             'dark/theme.txt': b'color bg #121212\n', 'light/theme.txt': b'color bg #ffffff\n',
             'dark/bar.png': b'night', 'light/bar.png': b'day'}
    if case == 'missing mode':
        del parts['dark/theme.txt']
    if case == 'wrong id':
        parts['theme.txt'] = parts['theme.txt'].replace(b'bundle chalk', b'bundle other')
    if case == 'wrong half':
        parts['light/theme.txt'] = parts['dark/theme.txt']
    if case == 'whole theme in mode':
        parts['light/theme.txt'] = b'q2theme 1\ncolor bg #ffffff\nend\n'
    if case == 'wrong accents':
        parts['dark/theme.txt'] += b'accent #2266dd Blue\n'
    if case == 'bad variant':
        parts['theme.txt'] = parts['theme.txt'].replace(b'end\n', b'variant a First\nvariant b Second\nend\n')
        parts['variants/b/theme.txt'] = b'color bg #111111\n'  # the light mode would turn dark
    if case == 'pair':
        parts['theme.txt'] = parts['theme.txt'].replace(b'end\n', b'pair ink\nend\n')
    z = theme_zip(files={'Q2Pod/themes/chalk/' + k: v for k, v in parts.items()})
    s = theme_store(fw, previous, listed=b'chalk  2  6  Chalk\n', zip_=z)
    s.card.files[PICK] = old
    s.online_click(1)
    assert s.run() == 0
    if case != 'good':
        assert s.toasts[-1] == 'The download is not a usable app' and s.labels() == ['Update']
        assert s.card.files[PICK] == old and all(s.card.files[p] == v for p, v in previous.items())
        return
    assert s.labels() == ['Installed'] and s.net.urls == [THEMES_URL, TH_GET + b'chalk-2/chalk.zip']
    assert s.card.files[PICK + b'.bar.png'] == b'night' and s.card.files[PICK + b'.pair.bar.png'] == b'day'
    s.click(1)
    s.click(1)
    assert s.run() == 0 and s.labels() == ['Install']
    assert not any(p.startswith(PICK) for p in s.card.files) and s.card.files[partner] == previous[partner]


@pytest.mark.parametrize('case', ['no variants', 'missing folder', 'bad overlay', 'too many files', 'too large'])
def test_incomplete_or_oversized_collection_keeps_the_installed_theme(fw, case):
    root = theme_txt().replace(b'end\n', b'variant pale Pale\nvariant ink Ink\nend\n')
    files = {'Q2Pod/themes/chalk/theme.txt': theme_txt() if case == 'no variants' else root}
    if case != 'missing folder':
        files['Q2Pod/themes/chalk/variants/ink/theme.txt'] = b'base modern\n' if case == 'bad overlay' else b'color bg #111111\n'
    if case == 'too many files':
        files.update({f'Q2Pod/themes/chalk/variants/ink/{i}': b'x' for i in range(17 * 8 - 1)})
    if case == 'too large':
        files['Q2Pod/themes/chalk/variants/ink/playing.png'] = bytes(17 << 20)
    s = theme_store(fw, {CHALK: theme_txt(b'1')}, listed=b'chalk  2  5  Chalk\n', zip_=theme_zip(files=files))
    s.online_click(1)
    assert s.run() == 0 and s.toasts[-1] == 'The download is not a usable app'
    assert s.labels() == ['Update'] and s.card.files[CHALK] == theme_txt(b'1')
    assert not [k for k in s.card.files if b'staging' in k or b'.theme-old' in k]


@pytest.mark.parametrize('installed', (False, True))
def test_a_theme_that_cant_move_into_place_says_so(fw, installed):
    """A failed publish restores the old folder and leaves the pick's copy alone."""
    Config(fw, THEME_ID=b'chalk')
    old = {CHALK: theme_txt(b'1'), b'/mnt/mmc/.q2/themes/chalk/LICENSE.txt': b'old'} if installed else {}
    s = theme_store(fw, old)
    s.card.files[PICK] = theme_txt(b'1')
    rename = s.card.rename
    fw.mock('fw_rename', lambda a, b, *_: -1 if re.search(rb'/staging/.*/Q2Pod/themes/', C.string_at(a)) else rename(a, b))
    s.online_click(1)
    assert s.run() == 0 and s.toasts[-1] == "Can't write to the card" and s.labels()[0] == ('Update' if installed else 'Install')
    assert s.card.files[PICK] == theme_txt(b'1') and not [k for k in s.card.files if b'staging' in k]
    assert {k: v for k, v in s.card.files.items() if b'/.q2/themes/' in k} == old


@pytest.mark.parametrize('fail', ['backup', 'restore'])
def test_a_theme_survives_a_failed_backup_or_restore(fw, fail):
    Config(fw, THEME_ID=b'chalk')
    live = b'/mnt/mmc/.q2/themes/chalk'
    backup = b'/mnt/mmc/.q2/store/chalk.theme-old'
    old = {b'/theme.txt': theme_txt(b'1'), b'/bar.png': b'old'}
    s = theme_store(fw, {live + p: v for p, v in old.items()})
    s.card.files[PICK] = theme_txt(b'1')
    def rename(a, b, *_):
        if C.string_at(a if fail == 'backup' else b) == live:
            return -1
        return s.card.rename(a, b)
    fw.mock('fw_rename', rename)
    s.online_click(1)
    s.run()
    if fail == 'restore':
        assert s.toasts[-1] == 'Check backup in .q2/store'
        fw.mock('fw_rename', s.card.rename)
        s.click(1)
        s.run()
        assert s.toasts[-1] == 'Check backup in .q2/store' and CHALK not in s.card.files
    else:
        assert s.toasts[-1] == "Can't write to the card"
    kept = live if fail == 'backup' else backup
    assert {p: s.card.files[kept + p] for p in old} == old
    assert s.card.files[PICK] == theme_txt(b'1') and not [k for k in s.card.files if b'staging' in k]


@pytest.mark.hostile('netupdate.c:th_move', 'netupdate.c:unzip')
def test_only_a_checked_theme_id_reaches_the_shell(fw):
    """themes.list as fetched, its lines with values a shell would run, each theme the tab then lists installed and
    removed, and every command read as system() got it: only an id valid_id takes (here chalk and -rf, quoted after a
    path) is in one."""
    evil = ("'; reboot #", '$(reboot)', '`reboot`', '..', '../x', 'a\treboot', 'a reboot', 'a"reboot', "a'reboot", 'A')
    listed = ''.join(f'{e}  1  1  Evil\n' for e in evil).encode() + b'-rf  2  1  Dash\nchalk  2  1  Chalk\n'
    zips = {b'-rf': theme_zip('-rf'), b'chalk': theme_zip()}
    s = theme_store(fw, listed=listed)
    s.net.replies[TH_GET] = [(0, 200, None, zips[b'chalk']), (0, 200, None, zips[b'-rf'])]
    assert theme_rows(fw, s) == ['Chalk', 'Dash']
    s.wifi = 1
    for r in (1, 2):
        s.click(r), s.run()
        s.click(r), s.click(r), s.run()
    assert [t for t in s.toasts if 'ready' in t or 'removed' in t] == ['Chalk is ready in Appearance', 'Chalk removed',
                                                                       'Dash is ready in Appearance', 'Dash removed']
    forms = [re.escape(c).replace('ID', '([a-z0-9-]{1,15})', 1).replace('ID', r'\1') for c in (
        f'rm -rf {STAGING}', 'sync',
        f"busybox unzip -l -qq {STAGING}/ID.part 'Q2Pod/themes/ID/*' -x '*/._*'  > {STAGING}/ID.list",
        f"busybox unzip -o -qq -d {STAGING}/ID {STAGING}/ID.part 'Q2Pod/themes/ID/*' -x '*/._*' ",
        "rm -rf '/mnt/mmc/.q2/themes/ID'")]
    ran = [c.decode() for c in s.card.commands()]
    assert not [c for c in ran if not any(re.fullmatch(f, c) for f in forms)]
    assert "rm -rf '/mnt/mmc/.q2/themes/-rf'" in ran and not [k for k in s.card.files if b'/.q2/themes/' in k]


def test_a_theme_waiting_in_an_update_all_run_is_not_counted(fw):
    """The queue holds theme rows too (TH_ROW on), past sh.batch's end: the last theme waiting behind Update All's
    one app counts for nothing in its count."""
    s = theme_store(fw)
    s.sh.job, s.sh.app, s.sh.batch[0] = JOB_INSTALL, 0, ALL_WAITING
    s.sh.waiting, s.sh.wait[0] = 1, TH_ROW + TH_MAX - 1
    of = C.c_int()
    assert fw.fn('netupdate__sh_updating', C.c_int, C.POINTER(C.c_int))(C.byref(of)) == 1 and of.value == 1


def test_a_theme_pressed_during_a_job_waits_its_turn_inside_the_queue(fw):
    """Pressed while another installs, a theme waits and installs at its turn, as an app does; with the queue full
    (SH_MAX) it is told to wait, as Update All adds nothing more."""
    s = theme_store(fw, listed=LISTED_THEMES + b'quill  1  1  Quill\n')
    s.online_click(1)  # Chalk
    s.click(3)  # Slate Night, meanwhile, under Quill
    assert s.labels() == ['Checking…', 'Install', 'Waiting…'] and list(s.sh.wait)[:s.sh.waiting] == [TH_ROW + 1]
    assert s.run() == 0 and s.sh.job == JOB_INSTALL and s.sh.app == TH_ROW + 1  # Slate's turn
    s.sh.waiting = SH_MAX
    s.sh.wait[:] = [-1] * SH_MAX
    s.click(2)  # Quill, the queue full
    assert s.sh.waiting == SH_MAX and s.toasts[-1] == 'Wait for the one in progress'
    table = fw.var('shelf_apps', ShelfApps)
    table[0].latest = b'2.0'
    s.card.files[b'/mnt/mmc/.q2/store/apps/foo.tag'] = b'1.0'
    fw.fn('netupdate__sh_all', None)()  # Update All, Foo offering Update
    assert s.sh.waiting == SH_MAX and -1 in list(s.sh.wait)


# What a press, a check or the card can meet on a job's less common ways out.

@pytest.mark.parametrize('rel', [b'.foobar/x', b'.foo/', b'.foo/../../tmp/x'])
def test_a_listed_path_that_only_looks_like_the_app_s_moves_nothing(fw, rel):
    apps(fw, b'me/foo')
    card = Card(fw)
    assert move(fw, rel) == 1 and card.log == []


def test_an_app_s_tag_in_the_store_s_folder_goes_before_an_older_one(fw):
    apps(fw, b'me/foo')
    Disk(fw, {b'/mnt/mmc/.q2/apps/foo.tag': b'1.0', b'/mnt/mmc/.q2/store/apps/foo.tag': b'2.0'})
    assert state(fw, b'2.0') == ST_INSTALLED


def test_a_remove_goes_on_past_a_listed_file_that_is_already_gone(fw):
    apps(fw, b'x/q2-rockbox')
    card = Disk(fw, {b'/mnt/mmc/.q2/store/apps/rockbox.files': b'.rockbox/gone\n.rockbox/there\n', b'/mnt/mmc/.rockbox/there': b'x'})
    fw.mock('fw_unlink', lambda p, *_: 0 if card.files.pop(C.string_at(p), None) is not None else -1)
    assert fw.fn('shelf_remove', C.c_int, C.c_int)(0) == SH_OK and not card.files


def test_a_remove_reads_no_list_of_an_app_with_another_folder(fw):
    """Foo's list can't be read, but it shares no folder with Rockbox: nothing of Foo's is at stake."""
    apps(fw, b'x/q2-rockbox', b'me/q2-foo')
    foo = b'/mnt/mmc/.q2/store/apps/foo.files'
    card = Disk(fw, {b'/mnt/mmc/.q2/store/apps/rockbox.files': b'.rockbox/a\n', b'/mnt/mmc/.rockbox/a': b'x', foo: b'.foo/q2-foo\n'})
    fw.mock('fw_fread', lambda buf, size, n, f, *_: 0 if card.names[f] == foo else card_fread(card, buf, size, n, f))
    assert fw.fn('shelf_remove', C.c_int, C.c_int)(0) == SH_OK and b'/mnt/mmc/.rockbox/a' not in card.files


def test_a_remove_passes_over_a_listed_path_too_long_to_be_one(fw):
    apps(fw, b'x/q2-rockbox')
    card = Card(fw, {b'/mnt/mmc/.q2/store/apps/rockbox.files': b'.rockbox/' + b'a' * 600 + b'\n.rockbox/ok\n'})
    remove(fw, 0)
    gone = [p for (p,) in card.of('unlink')]
    assert b'/mnt/mmc/.rockbox/ok' in gone and not [p for p in gone if b'aaa' in p]


def test_rockbox_goes_when_its_themes_are_not_listed(fw):
    card = Disk(fw, {SOURCES: b'x/q2-rockbox Rockbox\n', **installed_tags(b'rockbox'), b'/mnt/mmc/.rockbox/rockbox': b'bin',
                     b'/mnt/mmc/.q2/store/apps/rockbox.files': b'.rockbox/rockbox\n'})
    s = Store(fw, card, wifi=0)
    s.click()
    s.click()
    assert s.run() == 0 and s.toasts[-1] == 'Rockbox removed' and s.labels() == ['Install']


def updating_foo(fw, **more):
    """The Store with Foo installed at 1.0, 2.0 found, and a file of it there already: the Store, its card's files."""
    card = Disk(fw, {FOO_APP: b'old executable', b'/mnt/mmc/.q2/store/apps/foo.tag': b'1.0',
                     b'/mnt/mmc/.q2/store/apps/foo.files': b'.foo/q2-foo\n', **more.get('files', {})})
    store_net(fw)
    s = Store(fw, card)
    s.run()
    assert s.labels() == ['Update']
    return s, on_card(card)


def test_an_update_stops_at_a_folder_where_its_file_goes(fw):
    s, before = updating_foo(fw, files={b'/mnt/mmc/.foo/lib/x.so/mine': b'mine'})
    s.click()
    s.run()
    assert s.toasts[-1] == "Can't write to the card" and s.labels() == ['Update'] and on_card(s.card) == before


def test_an_update_whose_old_file_list_can_t_go_back_keeps_the_backup(fw):
    s, _ = updating_foo(fw)
    files, backup = b'/mnt/mmc/.q2/store/apps/foo.files', b'/mnt/mmc/.q2/store/foo.app-old/foo.files'

    def rename(a, b, *_):
        if C.string_at(b) == b'/mnt/mmc/.q2/store/apps/foo.tag' or C.string_at(a) == backup:
            return -1
        return s.card.rename(a, b)
    fw.mock('fw_rename', rename)
    s.click()
    s.run()
    assert s.toasts[-1] == 'Check backup in .q2/store' and s.card.files[backup] == b'.foo/q2-foo\n'
    assert s.card.files[FOO_APP] == b'old executable' and s.card.files[files] != b'.foo/q2-foo\n'


def test_an_update_whose_backup_can_t_be_deleted_says_so(fw):
    s, _ = updating_foo(fw)
    s.card.system = lambda cmd: 1 if b'app-old' in cmd else s.card.shell(cmd)
    s.click()
    s.run()
    assert s.toasts[-1] == 'Check backup in .q2/store' and s.card.files[FOO_APP] == FOO['.foo/q2-foo']
    assert s.card.folder(b'/mnt/mmc/.q2/store/foo.app-old')


@pytest.mark.parametrize('fail', ['staging', 'part'])
def test_an_install_downloads_nothing_it_has_nowhere_to_put(fw, fail):
    """An earlier download's leftovers that can't be cleared, or a part that can't be opened."""
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    net = store_net(fw)
    s = Store(fw, card, wifi=0)
    if fail == 'staging':
        card.system = lambda cmd: 1 if cmd == b'rm -rf ' + STAGING.encode() else card.shell(cmd)
    else:
        fw.mock('fw_fopen', lambda p, mode, *_: 0 if C.string_at(p).endswith(b'foo.part') else card.fopen(p, mode))
    s.online_click()
    assert s.run() == 0 and s.toasts == ["Can't write to the card"] and s.labels() == ['Install']
    assert not [u for u in net.urls if u.startswith(b'https://h/')] and FOO_APP not in card.files


def test_a_language_pack_without_its_q2app_is_no_language_pack(fw):
    card = Disk(fw)
    s, stage = languages(fw, card)
    s.net = store_net(fw, {k: v for k, v in LANGS.items() if k != '.langs/q2app'}, listed=LANGS_LISTED)
    stage(1)
    assert s.run() == 0 and s.sh.result == SH_BAD and not card.folder(b'/mnt/mmc/.langs')


def test_rockbox_listed_under_languages_is_no_language_pack(fw):
    card = Disk(fw)
    s, stage = languages(fw, card, listed=b'[Languages]\nx/q2-rockbox Rockbox\n')
    stage(1)
    assert s.run() == 0 and s.sh.result == SH_BAD and s.net.urls == [LIST_URL]


def test_a_dropped_app_gets_no_row_past_a_full_list(fw):
    """128 listed and 16 of the card's own fill the table: an installed app the list dropped finds no room in it."""
    card = Disk(fw, {SOURCES: b'me/q2-old Old\n', **installed_tags(b'old'),
                     CUSTOM: b''.join(b'you/q2-b%d\n' % i for i in range(SH_CUSTOM_MAX))})
    s = Store(fw, card, wifi=0)
    store_net(fw, listed=b''.join(b'me/q2-a%d\n' % i for i in range(SH_LIST_MAX)))
    assert check(fw) == 1 and s.sh.n == SH_MAX
    assert b'old' not in [a.id for a in s.sh.next[:s.sh.n]]


OLD_LIST = b'/mnt/mmc/.q2/sources.list'  # where 2.0 kept it


def test_a_list_still_in_its_old_place_opens_the_page_and_takes_the_next_one(fw):
    """card_prepare moves it; a card that refuses the move keeps one copy, not a second beside it."""
    card = Disk(fw, {OLD_LIST: b'me/q2-foo Foo\n'})
    fw.mock('fw_rename', lambda a, b, *_: -1 if C.string_at(a) == OLD_LIST else card.rename(a, b))
    s = Store(fw, card, wifi=0)
    assert s.labels() == ['Install'] and s.details() == ['me']
    s.close()
    s.wifi = 1
    store_net(fw, listed=TWO)
    s.open()
    assert s.run() == 0 and len(s.labels()) == 2
    assert card.files[OLD_LIST] == TWO and SOURCES not in card.files


def test_a_theme_still_in_its_old_folder_updates_there(fw):
    old = b'/mnt/mmc/Q2Pod/themes/chalk/theme.txt'
    blocked = Disk.rename
    s = theme_store(fw)
    s.card.files[old] = theme_txt(b'1')
    del s.card.log[:]
    fw.mock('fw_rename', lambda a, b, *_: -1 if C.string_at(b).startswith(b'/mnt/mmc/.q2/themes') else blocked(s.card, a, b))
    s.online_click(1)
    assert s.run() == 0 and s.toasts[-1] == 'Chalk is ready in Appearance' and s.card.files[old] == theme_txt()
    assert CHALK not in s.card.files and (b'/mnt/mmc/.q2/themes',) not in s.card.of('mkdir')


def test_a_theme_whose_old_folder_can_t_be_thrown_away_is_in_place_and_says_so(fw):
    s = theme_store(fw, {CHALK: theme_txt(b'1')})
    backup = b'/mnt/mmc/.q2/store/chalk.theme-old'
    fw.mock('fw_rename', lambda a, b, *_: -1 if C.string_at(a) == backup else s.card.rename(a, b))
    s.online_click(1)
    s.run()
    assert s.toasts[-1] == 'Check backup in .q2/store' and s.card.files[CHALK] == theme_txt()
    assert s.card.files[backup + b'/theme.txt'] == theme_txt(b'1')


def test_a_list_of_icons_that_names_no_sheet_shows_none(fw):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n', ICONS + b'.png': sheet(), ICONS + b'.list': b'me/q2-foo\n' * 9})
    assert row_icons(Store(fw, card, wifi=0)) == [None, None]


@pytest.mark.parametrize('at', ['list', 'sheet'])
def test_a_check_stopped_while_the_icons_come_in_keeps_the_card_s(fw, at):
    """Stopped as the last of the list arrives, it asks for no sheet; as the sheet is synced, it puts none in place."""
    new = sheet(seed=b'new')
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n', **OLD_ICONS})
    net = store_net(fw)
    net.replies = {ICONS_URL + b'.list': (0, 200, None, icon_list(new, b'me/q2-foo')), ICONS_URL + b'.png': (0, 200, None, new), **net.replies}
    s = Store(fw, card)

    def stop(k):
        if k == CHUNKS - 1:
            s.sh.cancel = 1

    def sync(fd, *_):
        if card.names[fd - 100] == ICONS + b'.tmp':
            s.sh.cancel = 1
        return 0
    if at == 'list':
        net.only, net.during = ICONS_URL + b'.list', stop
    else:
        fw.mock('fw_fsync', sync)
    s.run()
    assert s.sh.job == 0 and (ICONS_URL + b'.png' in net.urls) == (at == 'sheet')
    assert {k: v for k, v in card.files.items() if k.startswith(ICONS)} == OLD_ICONS


def test_the_page_left_mid_download_has_no_row_to_write_to(fw):
    row = pressed(fw)
    assert row.wait() == RET_REPEAT and row.text[row.LABEL] == 'Checking…'
    row.text.clear()
    row.leave()
    assert row.wait() == RET_REPEAT and row.text == {}


def test_a_download_s_row_says_checking_until_its_first_percent(fw):
    row = pressed(fw)
    row.nu.stage = 1
    row.wait()
    assert row.label() == 'Checking…'
    row.nu.percent = 1
    row.wait()
    assert row.label() == 'Downloading 1%'


def test_system_update_reads_no_tag_while_the_daily_check_writes_it(fw):
    """The check's thread owns the tag until it ends: the row keeps its own name, and a press that finds nothing
    newer leaves the tag to the thread."""
    slot(fw)
    nc = fw.var('netupdate__nc', Nc)
    nc.tag, nc.busy = NEWER, 1
    row = pressed(fw)
    assert row.tr[row.LABEL] == 'update_online' and not (row.label() or '').startswith('Update to')
    Net(fw, replies(tag=TAG))
    row.run()
    row.wait()
    assert row.toasts[-1] == 'Latest firmware installed' and nc.tag == NEWER


def test_update_all_s_one_app_that_fails_says_why_and_counts_nothing(fw):
    p = Page(fw, b'me/a')
    p.card.files[b'/mnt/mmc/.q2/store/apps/a.tag'] = b'1.0'
    p.checked(b'2.0')
    del p.toasts[:]
    p.click_all()
    install_ends(p, SH_CARD)
    assert p.toasts == ["Can't write to the card"] and not p.sh.job


def test_a_theme_installing_is_not_the_app_update_all_counts(fw):
    """sh.app is the theme's row, past sh.batch's end: an app of Update All's still waits behind it, so none is updating."""
    s = theme_store(fw)
    s.sh.job, s.sh.app = JOB_INSTALL, TH_ROW
    C.memset(s.sh.icons, ALL_WAITING, SH_MAX)  # what is read past the end
    s.sh.batch[0], s.sh.waiting, s.sh.wait[0] = ALL_WAITING, 1, 0
    of = C.c_int()
    assert fw.fn('netupdate__sh_updating', C.c_int, C.POINTER(C.c_int))(C.byref(of)) == -1


def test_the_themes_waiting_while_rockbox_goes_are_not_installed_without_it(fw):
    card = Disk(fw, {SOURCES: b'x/q2-rockbox Rockbox\nx/q2-rockbox-themes Rockbox Themes\n', **installed_tags(b'rockbox'),
                     b'/mnt/mmc/.rockbox/rockbox': b'bin', b'/mnt/mmc/.q2/store/apps/rockbox.files': b'.rockbox/rockbox\n'})
    s = Store(fw, card, wifi=0)
    s.click(1)
    s.click(1)
    s.online_click(2)
    assert s.labels() == ['Removing…', 'Waiting…']
    assert s.run() == 0 and s.toasts == ['Rockbox removed']
    assert s.sh.job == 0 and s.sh.waiting == 0 and not s.workers and s.labels() == ['Install']


def test_a_press_during_the_toast_about_a_needed_app_goes_before_it(fw):
    s, card = needing(fw)
    s.run()

    def toast(path, info, *_):
        s.toasts.append(C.string_at(info + 8).decode())
        if s.toasts[-1].startswith('Also'):
            s.click(3)  # X, with no job running
        return 0
    fw.mock('navigator_to_with_context', toast)
    s.click(1)
    assert s.run() == 0 and s.sh.job == JOB_INSTALL and s.sh.app == 2 and s.sh.chained == 0 and len(s.workers) == 1


def test_a_needed_app_that_can_t_start_leaves_the_next_install_the_user_s_own(fw):
    s, card = four(fw, x=b'needs=y\n')
    s.click(1)
    fw.mock('fw_pthread_create', lambda *_: 11)
    assert s.run() == 0 and s.sh.job == 0
    assert s.toasts[-2:] == ['Also installing Vault, which Plex needs', "Can't start the download"]
    fw.mock('fw_pthread_create', lambda t, a, fn, arg, *_: s.workers.append(fn) or 0)
    for url in (b'https://api', b'https://h/'):
        del s.net.replies[url][0]  # Vault's, never asked for
    s.click(3)
    assert s.run() == 0 and s.toasts[-1] == 'Also installing Y, which X needs'


def test_a_press_on_an_app_being_removed_doesn_t_queue_its_install(fw):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n', FOO_APP: b'bin', **installed_tags(b'foo')})
    s = Store(fw, card, wifi=0)
    s.click()
    s.click()
    for path in (FOO_APP, b'/mnt/mmc/.q2/store/apps/foo.tag'):
        del card.files[path]  # as far as the worker has come
    s.online_click()
    assert s.toasts == ['Wait for the one in progress'] and s.sh.waiting == 0


def test_removing_the_last_row_selects_the_one_that_is_last_now(fw):
    card = Disk(fw, {SOURCES: b'me/q2-a A\n-me/q2-z Z\n', **installed_tags(b'z')})
    view = block(fw, size=0x200)
    fw.mock('scroll_view_create', lambda *_: view)
    s = Store(fw, card, wifi=0)
    assert s.sh.rows == 3
    s.click(2)
    s.click(2)
    s.props[(view, '_ringnav_index')] = 2  # Z's
    assert s.run() == 0 and s.toasts[-1] == 'Z removed' and s.sh.rows == 2
    assert s.props[(view, '_ringnav_index')] == 1


def test_the_app_store_s_row_pressed_twice_opens_one_page(fw):
    card = Disk(fw, {SOURCES: b'me/q2-foo Foo\n'})
    s = Store(fw, card, wifi=0)
    opened, built = len(fw.calls('window_create')), len(fw.calls('list_item_create'))
    s.open()
    assert opened == 1 and len(fw.calls('window_create')) == 1 and len(fw.calls('list_item_create')) == built


def test_a_page_that_can_t_be_made_starts_no_check(fw):
    s = Store(fw, Disk(fw, {SOURCES: b'me/q2-foo Foo\n'}), wifi=0)
    s.close()
    s.wifi = 1
    fw.mock('window_create', lambda *_: 0)
    s.open()
    assert not s.sh.page and s.sh.rows == 0 and s.sh.job == 0 and not s.workers


def test_the_page_opened_again_during_the_first_check_waits_for_its_list(fw):
    """The check's thread reads the page's table while it has none: the list it just wrote is loaded at its end."""
    card = Disk(fw)
    store_net(fw)
    s = Store(fw, card)
    s.close()
    card.files[SOURCES] = b'me/q2-foo Foo\n'
    s.open()
    assert s.sh.job == JOB_CHECK and fw.var('shelf_n', C.c_int).value == 0 and s.sh.rows == 1
    assert s.run() == 0 and s.labels() == ['Install']


def test_the_page_opened_again_keeps_the_themes_a_running_install_counts_by(fw):
    s = theme_store(fw)
    s.online_click(1)
    s.close()
    s.card.files[TH_LIST] = b'slate  1  1  Slate Night\n'  # another list, as a card changed meanwhile has
    s.open()
    assert theme_rows(fw, s) == ['Chalk', 'Slate Night'] and s.sh.app == TH_ROW and s.labels()[0] == 'Checking…'
    assert s.run() == 0 and s.toasts[-1] == 'Chalk is ready in Appearance'


@pytest.mark.parametrize('theme, blank', [(b'1', ' '), (b'2', '')], ids=['Classic', 'Modern'])
def test_a_row_with_nothing_to_say_keeps_two_lines_under_classic_s_separators(fw, theme, blank):
    Config(fw, THEME=theme)
    lists = block(fw, size=0x200), block(fw, size=0x200)
    C.c_void_p.from_address(lists[1] + O['W_PARENT']).value = lists[0]  # Classic moves the list down under the strip
    fw.mock('list_view_create', lambda *_: lists[0])
    fw.mock('scroll_view_create', lambda *_: lists[1])
    fw.mock('list_item_create', lambda view, x, y, *_: 0x1000 + y)
    p = Page(fw, b'me/foo')
    assert p.text[p.sh.row[0]] == blank
