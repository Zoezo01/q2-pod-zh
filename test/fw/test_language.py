"""language.c: the copy's lines and their English fallbacks, the card's language packs, Remove and sync."""
import ctypes as C
import random
import struct

import pytest

from conftest import O, Config, Files, block
import host
import langpack
from test_e2e_system import Screen

COPY = '/mnt/data/q2-lang-de.tsv'


TABLES = [('cmap', 12), ('head', 54), ('hhea', 36), ('hmtx', 4), ('loca', 4), ('glyf', 4), ('maxp', 32)]


def sfnt(version=b'\0\1\0\0', tables=TABLES, n=None, count=1, line=(800, -200)):
    """A font the check takes, as small as it goes: a directory of (tag, length) tables laid one after the other,
    or (tag, offset, length) where given; the first cmap says count records and the first hhea line's ascent and
    descent; n pads or cuts the bytes."""
    at = 12 + 16 * len(tables)
    recs = []
    for t in tables:
        if len(t) == 2:
            t = (t[0], at, t[1])
            at += t[2]
        recs.append(t)
    d = bytearray(version + struct.pack('>H', len(recs)) + b'\0' * 6)
    for tag, off, ln in recs:
        d += tag.encode().ljust(4) + b'\0' * 4 + struct.pack('>II', off, ln)
    end = max([o + ln for _, o, ln in recs] + [0])
    d += b'\0' * ((end if n is None else min(end, n)) - len(d))  # never past n: a table can claim 4 GB
    for tag, off, ln in recs:
        if tag == 'cmap' and off + 4 <= len(d):
            d[off + 2:off + 4] = struct.pack('>H', count)
            break
    for tag, off, ln in recs:
        if tag == 'hhea' and ln >= 8 and off + 8 <= len(d):
            d[off + 4:off + 8] = struct.pack('>hh', *line)
            break
    return bytes(d) if n is None else bytes(d[:n]) + b'\0' * max(0, n - len(d))


def lines(*rows, name='Deutsch'):
    return ('# ' + name + '\n' + ''.join('\t'.join(r) + '\n' for r in rows)).encode()


@pytest.fixture
def lang(fw):
    """The copy and the card as files; stock's table as en (key -> English, the key itself when absent)."""
    class Lang:
        files = {}
        en = {}
        dirs = {}
        written = []

        def tr(self, s):
            return C.string_at(fw.fn('tr', C.c_void_p, C.c_char_p)(s.encode())).decode()

        def stock(self, key):
            return C.string_at(fw.fn('ringnav_locale_tr', C.c_void_p, C.c_void_p, C.c_char_p)(0, key.encode())).decode()

        def pack(self, app='langs', tables=None, q2app='name=Languages\nhidden=1\nlang=1\n'):
            self.files[f'/mnt/mmc/.{app}/q2app'] = q2app.encode()
            self.dirs.setdefault('/mnt/mmc', []).append(f'.{app}')
            self.dirs[f'/mnt/mmc/.{app}/lang'] = []
            for code, data in (tables or {}).items():
                self.files[f'/mnt/mmc/.{app}/lang/{code}.tsv'] = data
                self.dirs[f'/mnt/mmc/.{app}/lang'].append(f'{code}.tsv')
    s = Lang()
    s.files, s.en, s.dirs, s.written = {}, {}, {}, []
    Files(fw, s.files)
    keep, open_dirs = [], {}
    strings = {}

    def stock(info, key, *_):
        k = C.string_at(key).decode()
        if k not in s.en:
            return key
        return C.addressof(strings.setdefault(k, C.create_string_buffer(s.en[k].encode())))

    def opendir(path, *_):
        names = s.dirs.get(C.string_at(path).decode())
        if names is None:
            return 0
        handle = 0x500 + len(open_dirs)
        open_dirs[handle] = list(names)
        return handle

    def readdir(d, *_):
        if not open_dirs.get(d):
            return 0
        ent = C.create_string_buffer(268)
        name = open_dirs[d].pop(0).encode()
        C.memmove(C.addressof(ent) + 11, name, len(name))
        keep.append(ent)
        return C.addressof(ent)
    fw.mock('stock_locale_tr_trampoline', stock)
    fw.mock('fw_opendir', opendir)
    fw.mock('fw_readdir', readdir)
    fw.mock('fw_access', lambda path, *_: 0 if C.string_at(path).decode() in s.files else -1)
    fw.mock('toolsWriteConfig', lambda p, sec, key, v, *_: s.written.append(
        (C.string_at(key).decode(), C.string_at(v).decode())))
    return s


def test_english_without_a_copy(fw, lang):
    Config(fw)
    p = fw.fn('tr', C.c_void_p, C.c_void_p)
    s = C.create_string_buffer(b'Shuffle Songs')
    assert p(C.addressof(s)) == C.addressof(s)  # the same pointer: English draws as before
    lang.en['local_genre'] = 'Genres'
    assert lang.stock('local_genre') == 'Genres'


def test_lines_and_their_fallbacks(fw, lang):
    Config(fw, LANG='de')
    lang.en |= {'local_genre': 'Genres', 'playset_noplay': 'Require Output', 'album': 'Album'}
    lang.files[COPY] = lines(
        ('Shuffle Songs', 'Shuffle Songs', 'Titel mischen'),
        ('local_genre', 'Genres', 'Genres DE'),
        ('playset_noplay', 'Headphones Required', 'Kopfhörer nötig'),  # written for an English since relabelled
        ('%d songs', '%d songs', '%s Titel'),  # another conversion: a crash
        ('Empty', 'Empty', ''),
        ('Two\\nlines', 'Two\\nlines', 'Zwei\\nZeilen\\tTab \\\\ \\x'),
        ('album', 'Album', 'Album DE'),
        ('Albums of %s (%d%%)', 'Albums of %s (%d%%)', 'Alben von %s (%d%%)'),
        ('short',),
    )
    assert lang.tr('Shuffle Songs') == 'Titel mischen'
    assert lang.stock('local_genre') == 'Genres DE'
    assert lang.stock('playset_noplay') == 'Require Output'
    assert (b'playset_noplay', b'Headphones required for playback', b'Require Output') in host.tools_build.LABELS
    assert lang.tr('%d songs') == '%d songs'
    assert lang.tr('Empty') == 'Empty'
    assert lang.tr('Two\nlines') == 'Zwei\nZeilen\tTab \\ \\x'
    assert lang.stock('album') == 'Album DE'
    assert lang.tr('Albums of %s (%d%%)') == 'Alben von %s (%d%%)'
    assert lang.tr('Not in the pack') == 'Not in the pack'
    assert lang.stock('no_such_key') == 'no_such_key'  # an asset's English tr_text, untranslated
    assert lang.tr('# Deutsch') == '# Deutsch'


def test_a_duplicate_key_takes_the_line_for_stocks_english(fw, lang):
    Config(fw, LANG='de')
    lang.en['msg_delfile'] = 'Delete File?'
    lang.files[COPY] = lines(('msg_delfile', 'Are you sure you want to delete this file?', 'Wirklich löschen?'),
                             ('msg_delfile', 'Delete File?', 'Datei löschen?'))
    assert lang.stock('msg_delfile') == 'Datei löschen?'


def test_tr_key_reads_a_key_as_a_labels_tr_text_does_with_the_locale_stock_last_passed(fw, lang):
    """Stock's locale_info_tr answers the key itself without a locale, as before its first page."""
    Config(fw, LANG='de')
    lang.files[COPY] = lines(('system_powermanager', 'Power', 'Energie'), ('30min', '30min', '30 Min.'))
    power = C.create_string_buffer(b'Power')
    fw.mock('stock_locale_tr_trampoline',
            lambda info, key, *_: C.addressof(power) if info and C.string_at(key) == b'system_powermanager' else key)
    tr_key = fw.fn('tr_key', C.c_char_p, C.c_char_p)
    hook = fw.fn('ringnav_locale_tr', C.c_void_p, C.c_void_p, C.c_char_p)
    assert tr_key(b'system_powermanager') == b'system_powermanager'
    hook(0x5a5a0, b'local_genre')  # a page's tr_text
    hook(0, b'local_genre')  # a call without a locale keeps the last one
    assert tr_key(b'system_powermanager').decode() == 'Energie'
    assert tr_key(b'30min').decode() == '30 Min.'  # Q2 Pod's English, as the Standby page's later times


ROWS = (('Saved', 'Saved', 'Gespeichert'), ('local_genre', 'Genres', 'Genres DE'), ('OK', 'OK', 'Ja'))  # each a line
LF = lines(*ROWS)
CRLF = LF.replace(b'\n', b'\r\n')
LINE_ENDS = {'lf': LF, 'crlf': CRLF, 'no final newline': LF[:-1],
             'crlf, no final newline': CRLF[:-2], 'a blank first line': b'\n' + LF,
             'no name line, no final newline': LF.split(b'\n', 1)[1][:-1]}


@pytest.mark.parametrize('table', LINE_ENDS.values(), ids=list(LINE_ENDS))
def test_a_tables_line_ends_change_none_of_its_texts(fw, lang, table):
    """A table saved on Windows (CRLF), without a newline at its end, after a blank line or without its name line holds
    the same rows to tools/langpack.py's reader, so the Q2 shows the same texts."""
    assert langpack.read_lines(table.decode()) == langpack.read_lines(LF.decode())  # one table, six spellings
    Config(fw, LANG='de')
    lang.en['local_genre'] = 'Genres'
    lang.files[COPY] = table
    assert lang.tr('Saved') == 'Gespeichert' and lang.stock('local_genre') == 'Genres DE' and lang.tr('OK') == 'Ja'


CONVERSIONS = [
    ('%d of %d', '%d von %d'), ('%s', '%d'), ('%d', ''), ('', '%d'), ('%5.1f dB', '%5.1f dB'), ('%5.1f dB', '%.1f dB'),
    ('100%%', '100 %%'), ('%lu', '%lu'), ('%', '%'), ('%s %d', '%d %s'), ('音量 50%（最大）', '50%'), ('%02x', '%02x'),
    ('%lld', '%ld'), ('%hhd', '%hhd'), ('%.f', ''), ('%*d', '%*d'), ('%d%%', '%d %%'), ('%%%d', '%d'), ('%q', ''),
    ('%d%%', '%d% Stufe'), ('%d', '%d %1$s'), ('', "%'d"), ('%1$s', '%1$s'), ('%d', '%Id'), ('%.d', '%.d'),
    ('%d', '%Zd'), ('%s', '%S'), ('%m', '%m'), ('%m', ''), ('%5%%d', '%d'), ('%5%%d', '%5%%d'), ('%*1$d', '%*d'),
    ('%d', '%٣d %d'), ('%d', '%1٣$d %d'), ('%d', '%.３d %d'), ('%*音', '%*香'), ('%1$音', '%1$香'), ('%*ä', '%*å'),
    ('50%', '%50'), ('50', '50%'), ('', '%5'), ('%d', '%d%'), ('音量 50%（最大）', '50%'), ('', '%99999999999d'),
    ('%lld', ''), ('%d 50%', '%d %5'), ('%0$d', ''), ('%01$d', '')]


@pytest.mark.parametrize('a, b', CONVERSIONS)
def test_conversions_as_langpack_counts_them(fw, a, b):
    """The Q2 skips exactly the lines langpack.py's check refuses for their conversions."""
    f = fw.fn('language__same_conversions', C.c_int, C.c_char_p, C.c_char_p)

    assert bool(f(a.encode(), b.encode())) == (langpack.conversions(a) == langpack.conversions(b))


def test_conversions(fw):
    f = fw.fn('language__same_conversions', C.c_int, C.c_char_p, C.c_char_p)
    assert f(b'%d of %d', b'%d von %d') and not f(b'%s', b'%d') and not f('音量 50%（最大）'.encode(), b'50%')
    assert f('音量 50%（最大）'.encode(), '50%（最大）'.encode()) and f(b'50%', b'%50') and not f(b'50', b'50%')
    assert not f(b'Wheel Sensitivity: %d%%', b'Rad: %d% Stufe') and not f(b'%d', b'%d %1$s') and not f(b'', b"%'d")


def test_conversions_as_glibc_counts_them(fw):
    """Whenever the Q2 says two formats hold the same conversions, glibc's parse_printf_format reads the
    same arguments from both, and langpack.py answers as the Q2 does. The alphabet holds only what glibc 2.28
    reads as the host's newer one does (the host's own additions, as %b and the w lengths, are left out).
    ponytail: strings of up to nine pieces, positions and widths of one digit."""
    import random
    libc = C.CDLL(None)
    if not hasattr(libc, 'parse_printf_format'):
        pytest.skip('this libc has no parse_printf_format')
    f = fw.fn('language__same_conversions', C.c_int, C.c_char_p, C.c_char_p)

    def args(fmt):
        t = (C.c_int * 32)()
        n = libc.parse_printf_format(fmt, len(fmt), t)
        return list(t[:min(n, 32)])
    rnd = random.Random(2828)
    parts = list('%%%%  -+#0\'I123$**..hhllLqjzZt') + list('diouxXeEfFgGaAcspnCSm%') + ['ab', '音', 'k ']
    parts += list('٣３香ä')  # non-ASCII digits and letters are no digits or letters to glibc
    texts = [''.join(rnd.choice(parts) for _ in range(rnd.randint(0, 9))).encode() for _ in range(3000)]
    texts += [b'%d', b'%d%%', b'%s', b'%1$s %2$d', b'%*d', b'%.d', b'%d %S', b'%m', b'%5%%d', b'%d%% %d']
    pairs = [(rnd.choice(texts), rnd.choice(texts)) for _ in range(9000)] + [(t, t + b' %d') for t in texts[:500]]
    same = 0
    for a, b in pairs:
        c = f(a, b)
        assert bool(c) == (langpack.conversions(a.decode()) == langpack.conversions(b.decode())), (a, b)
        if c:
            same += 1
            if b'' not in langpack.conversions(a.decode()):  # glibc fails a cut-short spec's whole call
                assert args(a) == args(b), (a, b)
    assert same > 200


def test_a_long_run_of_digits_is_read_at_once():
    import time
    t = time.time()
    for text in ('%' + '1' * 60000 + 'x', '%' + '0' * 60000 + 'd', '%1' + '0' * 60000, '%.' + '9' * 60000 + '$'):
        langpack.conversions(text)
    assert time.time() - t < 1


def picks(fw):
    """How many tables the last scan found: lg's int after loaded, n and two pointers."""
    return struct.unpack_from('<i', bytes(fw.var('language__lg', C.c_char * 28)), 24)[0]


def test_a_reset_or_a_bad_lang_is_english(fw, lang):
    lang.files[COPY] = lines(('Saved', 'Saved', 'Gespeichert'))
    lang.files['/mnt/data/q2-lang-..tsv'] = lines(('Saved', 'Saved', 'x'))
    Config(fw)  # config.ini replaced: no LANG
    assert lang.tr('Saved') == 'Saved'


def test_a_missing_lang_ignores_a_previous_code_even_if_its_copy_remains(fw, lang):
    lang.files[COPY] = lines(('Saved', 'Saved', 'Gespeichert'))
    fw.mock('toolsReadConfig', lambda *_: -1)  # an empty default leaves the buffer alone
    code, path = C.create_string_buffer(b'de', 256), C.create_string_buffer(96)
    active = fw.fn('language__active', C.c_int, C.c_void_p, C.c_void_p, C.c_uint)
    assert active(code, path, len(path)) == 0 and code.value == b''


@pytest.mark.parametrize('value', ['', '..', 'de/../x', 'd', 'abcdefghijkl', 'fr'])
def test_lang_names_only_a_code_with_its_copy(fw, lang, value):
    lang.files[COPY] = lines(('Saved', 'Saved', 'Gespeichert'))
    lang.files['/mnt/data/q2-lang-.tsv'] = lines(('Saved', 'Saved', 'x'))  # what LANG= would name
    Config(fw, LANG=value)
    assert lang.tr('Saved') == 'Saved'


def test_the_row_needs_a_pack_with_a_table(fw, lang):
    offered = fw.fn('language_offered', C.c_int)
    Config(fw)
    assert offered() == 0
    lang.pack('other', {'zh_CN': lines()}, q2app='name=Other\n')
    lang.pack('Bad', {'zh_CN': lines()})  # not an id
    assert offered() == 0
    lang.pack('empty')
    assert offered() == 0
    lang.pack('langs', {'de': lines(), 'zh_CN': lines(name='简体中文'), 'x': b'', 'notes': None or b'# no\n'})
    lang.dirs['/mnt/mmc/.langs/lang'] += ['README.md', 'de.tsv.bak']
    assert offered() == 1 and picks(fw) == 1  # 中文版：只有 zh_CN.tsv 收（别的语言表一律不要）


@pytest.mark.parametrize('name, listed', [
    ('zh_CN.tsv', 1), ('de.tsv', 0), ('es_AR.tsv', 0), ('en_ZA.tsv', 0), ('ab.tsv', 0), ('zh_CN.tsv.bak', 0),
    ('zh-cn.tsv', 0), ('zh_CNs.tsv', 0), ('.tsv', 0)])
def test_a_table_is_named_by_a_code_of_2_to_11_letters_and_underscores(fw, lang, name, listed):
    """中文版：语言列表只保留 English 与简体中文——只有 lang/zh_CN.tsv 一张表被收，别的名字（不管合不合
    docs/internals.md 的 code 规则）都不列。"""
    Config(fw)
    lang.pack('langs')
    lang.files['/mnt/mmc/.langs/lang/' + name] = lines(('Saved', 'Saved', 'Gespeichert'))
    lang.dirs['/mnt/mmc/.langs/lang'].append(name)
    assert fw.fn('language_offered', C.c_int)() == listed and picks(fw) == listed


def test_every_table_of_a_big_pack_is_listed(fw, lang):
    Config(fw)
    tables = {'l' + chr(97 + i // 26) + chr(97 + i % 26): lines() for i in range(40)}
    tables['zh_CN'] = lines(name='简体中文')  # 中文版：大包里也只列我们的 zh_CN 表
    lang.pack('langs', tables)
    assert fw.fn('language_offered', C.c_int)() == 1 and picks(fw) == 1

def test_the_page_reads_names(fw, lang):
    Config(fw)
    lang.pack('langs', {'de': lines(), 'zh_CN': lines(name='简体中文') + b'x' * 5000, 'fr': b'# Fran\xc3\xa7ais\r\nk\te\tt\n'})
    lang.pack('more', {'de': lines(name='Deutsch (2)'), 'it': lines(name='Italiano')})
    assert fw.fn('language_offered', C.c_int)() == 1 and picks(fw) == 1  # 中文版：只有 zh_CN
    raw = bytes(fw.var('language__lg', C.c_char * 3000))
    assert '简体中文'.encode() + b'\0' in raw
    assert b'Deutsch' not in raw and b'Fran\xc3\xa7ais' not in raw and b'Italiano' not in raw


def test_remove_takes_the_copy(fw, lang):
    pack = fw.fn('language_pack', C.c_int, C.c_char_p)
    Config(fw, LANG='de')
    lang.pack('langs', {'de': lines()})
    lang.pack('other', {}, q2app='name=Other\n')
    lang.files[COPY] = lines(('a', 'a', 'b'))
    lang.files['/mnt/data/q2-lang-fr.tsv'] = b'#'
    lang.files['/mnt/data/config.ini'] = b'x'
    others = ['q2-lang-de.txt', 'my-lang-de.tsv']  # a copy's start with another end, and its end with another start
    lang.files.update({'/mnt/data/' + name: b'x' for name in others})
    lang.dirs['/mnt/data'] = ['config.ini', 'q2-lang-de.tsv', 'q2-lang-fr.tsv', 'q2-lang-.tsv', 'q2-lang-de.tsv.new', *others]
    assert not pack(b'.other') and pack(b'.langs')
    fw.fn('language_removed', None)()
    assert COPY not in lang.files and '/mnt/data/q2-lang-fr.tsv' not in lang.files
    assert '/mnt/data/config.ini' in lang.files and all('/mnt/data/' + name in lang.files for name in others)
    assert lang.written == []  # config.ini is the UI thread's


def test_sync_copies_a_changed_table(fw, lang):
    """A changed table on the card is copied whole, no .new left; the texts the run has read stay the copy's of the
    start (docs/internals.md: kept for the run, a pack's update shows from the next start); a card without the table
    leaves the copy."""
    sync = fw.fn('language_sync', None)
    Config(fw, LANG='de')
    new = lines(('a', 'a', 'neu'))
    lang.pack('langs', {'de': new, 'fr': lines(name='Français')})
    lang.files[COPY] = lines(('a', 'a', 'alt'))
    assert lang.tr('a') == 'alt' and lang.stock('a') == 'alt'
    sync()
    assert lang.files[COPY] == new and COPY + '.new' not in lang.files
    assert lang.tr('a') == 'alt' and lang.stock('a') == 'alt'
    del lang.files['/mnt/mmc/.langs/lang/de.tsv']
    lang.dirs['/mnt/mmc/.langs/lang'].remove('de.tsv')
    sync()
    assert lang.files[COPY] == new  # a card without it: the copy is the Q2's


def test_sync_takes_the_table_from_the_first_app_that_has_it(fw, lang):
    """Two packs hold the table in use: the sync copies the first app's in the card's order (language.c: the first
    lang folder's), passing over an app before it without the table."""
    Config(fw, LANG='de')
    first = lines(('a', 'a', 'neu'))
    lang.pack('fonts', {})
    lang.pack('langs', {'de': first})
    lang.pack('more', {'de': lines(('a', 'a', 'andere'))})
    lang.files[COPY] = lines(('a', 'a', 'alt'))
    fw.fn('language_sync', None)()
    assert lang.files[COPY] == first


def test_sync_leaves_english(fw, lang):
    Config(fw, LANG='de')  # LANG without its copy (Remove) is English
    lang.pack('langs', {'de': lines()})
    fw.fn('language_sync', None)()
    assert COPY not in lang.files


def test_sync_writes_the_flash_only_for_a_change_and_only_whole(fw, lang):
    """language_sync runs at every card mount: a pack whose table and font the flash already holds writes nothing; a
    changed table whose write the flash doesn't confirm (fsync fails) leaves the old copy and no .new; once the write
    goes through, the update is in place."""
    Config(fw, LANG='de')
    table = lines(('a', 'a', 'neu'))
    lang.pack('langs', {'de': table})
    lang.files['/mnt/mmc/.langs/lang/font.ttf'] = sfnt()
    lang.dirs['/mnt/mmc/.langs/lang'].append('font.ttf')
    lang.files[COPY], lang.files['/mnt/data/q2-font.ttf'] = table, sfnt()
    sync = fw.fn('language_sync', None)
    sync()
    assert not fw.calls('fw_rename')  # the same bytes: nothing written, boot after boot
    old = lang.files[COPY] = lines(('a', 'a', 'alt'))
    fw.mock('fw_fsync', lambda *_: -1)
    sync()
    assert lang.files[COPY] == old and COPY + '.new' not in lang.files
    fw.mock('fw_fsync', lambda *_: 0)
    sync()
    assert lang.files[COPY] == table


@pytest.fixture
def picking(fw, lang):
    """The page's tables read, the confirm answered yes, the restart counted."""
    lang.pack('langs', {'zh_CN': lines(('Saved', 'Saved', 'Gespeichert'), name='简体中文')})  # 中文版：只有 zh_CN 表
    answer = [10]
    fw.mock('navigator_to_with_context', lambda *_: answer[0])
    lang.answer = answer
    return lang


def pick(fw, i):
    fw.fn('language_offered', C.c_int)()
    return fw.fn('language__lang_pick', C.c_int, C.c_long, C.c_void_p)(i, None)


def test_a_pick_copies_then_names_then_restarts(fw, picking):
    Config(fw)
    pick(fw, 0)
    assert picking.files['/mnt/data/q2-lang-zh_CN.tsv'] == picking.files['/mnt/mmc/.langs/lang/zh_CN.tsv'] and picking.written == [('LANG', 'zh_CN')]


def test_a_pick_replaces_the_copy_in_use(fw, picking):
    Config(fw, LANG='de')
    picking.files['/mnt/data/q2-lang-de.tsv'] = b'# Deutsch\n'
    pick(fw, 0)
    assert '/mnt/data/q2-lang-zh_CN.tsv' in picking.files and '/mnt/data/q2-lang-de.tsv' not in picking.files
    assert picking.written == [('LANG', 'zh_CN')]


def test_an_empty_table_is_copied_empty(fw, picking):
    Config(fw)
    fw.fn('language_offered', C.c_int)()
    picking.files['/mnt/mmc/.langs/lang/zh_CN.tsv'] = b''  # emptied since the page was built
    fw.fn('language__lang_pick', C.c_int, C.c_long, C.c_void_p)(0, None)
    assert picking.files['/mnt/data/q2-lang-zh_CN.tsv'] == b'' and picking.written == [('LANG', 'zh_CN')]


def test_english_takes_the_copy_away(fw, picking):
    Config(fw, LANG='de')
    picking.files[COPY] = b'# Deutsch\n'
    pick(fw, -1)
    assert COPY not in picking.files and picking.written == [('LANG', '')]


def test_the_language_in_use_or_a_no_is_no_change(fw, picking):
    zh = '/mnt/data/q2-lang-zh_CN.tsv'
    Config(fw, LANG='zh_CN')
    picking.files[zh] = b'# \xe7\xae\x80\xe4\xbd\x93\xe4\xb8\xad\xe6\x96\x87\n'
    pick(fw, 0)  # the table in use: no change
    picking.answer[0] = 0
    pick(fw, -1)  # English, answered no
    pick(fw, 5)  # past the tables
    assert picking.written == [] and zh in picking.files


def picked(fw, picking, i):
    """A pick of row i of the page as it last listed the tables: the toasts it shows, and how often it restarts."""
    toasts = []

    def to(path, info, *_):
        if C.string_at(path) == b'dialog/msginfo_dialog':
            toasts.append(C.string_at(info + 8).decode())
        return picking.answer[0]
    fw.mock('navigator_to_with_context', to)
    fw.fn('language__lang_pick', C.c_int, C.c_long, C.c_void_p)(i, None)
    return toasts, len(fw.calls('stock_reboot_trampoline'))


def test_a_failed_copy_says_so_and_keeps_the_language(fw, picking):
    Config(fw, LANG='de')
    picking.files['/mnt/data/q2-lang-de.tsv'] = b'# Deutsch\n'
    fw.fn('language_offered', C.c_int)()  # the page lists zh_CN
    del picking.files['/mnt/mmc/.langs/lang/zh_CN.tsv']  # gone since: the card out, or its pack removed
    assert picked(fw, picking, 0) == (["Couldn't copy the language"], 0)
    assert picking.written == [] and picking.files['/mnt/data/q2-lang-de.tsv'] == b'# Deutsch\n' and '/mnt/data/q2-lang-zh_CN.tsv' not in picking.files
    assert picked(fw, picking, 1) == ([], 0) and picking.written == []  # one past the tables, the confirm yes


@pytest.mark.parametrize('job,held', [(2, 1), (3, 1), (4, 1), (5, 1), (1, 0)], ids=['install', 'remove', 'erase', 'language pack', 'check'])
def test_a_pick_while_an_app_store_job_writes_the_card_says_to_wait_asks_nothing_and_writes_nothing(fw, picking, job, held):
    """A restart would cancel the job (netupdate.c shelf_settle): any but a check holds it. The language in use, which
    restarts nothing, is no change."""
    from test_netupdate import Sh
    Config(fw)
    fw.fn('language_offered', C.c_int)()
    sh = fw.var('netupdate__sh', Sh)
    sh.job = job
    assert picked(fw, picking, -1) == ([], 0)  # English, in use
    assert picked(fw, picking, 0) == ((['Wait until the App Store finishes'], 0) if held else ([], 1))
    assert len(fw.calls('navigator_to_with_context')) == 1  # the toast, or Restart to apply?
    assert (picking.written == []) == held and ('/mnt/data/q2-lang-zh_CN.tsv' in picking.files) != held and sh.cancel != held


def test_a_copy_flash_refuses_says_so_and_leaves_no_half_of_it(fw, picking):
    Config(fw, LANG='de')
    picking.files['/mnt/data/q2-lang-de.tsv'] = b'# Deutsch\n'
    picking.files['/mnt/data/q2-lang-zh_CN.tsv'] = b'# Old\n'  # a copy already in place
    fw.fn('language_offered', C.c_int)()
    Files(fw, picking.files).fail_rename = True  # the copy's .new can't be put in its place
    assert picked(fw, picking, 0) == (["Couldn't copy the language"], 0)
    assert picking.written == [] and picking.files['/mnt/data/q2-lang-de.tsv'] == b'# Deutsch\n'
    assert picking.files['/mnt/data/q2-lang-zh_CN.tsv'] == b'# Old\n' and '/mnt/data/q2-lang-zh_CN.tsv.new' not in picking.files


@pytest.mark.parametrize('i', [0, -1], ids=['zh_CN table', 'English'])
def test_a_pick_whose_setting_isnt_saved_keeps_the_language_and_its_copy(fw, picking, i):
    """config.ini can't be written, as on a full /mnt/data: LANG still names de, so its copy stays, the new one gives its
    flash back and nothing restarts. The same pick goes through once the setting can be saved."""
    Config(fw, LANG='de')
    picking.files['/mnt/data/q2-lang-de.tsv'] = b'# Deutsch\n'
    fw.fn('language_offered', C.c_int)()
    before = dict(picking.files)
    fw.mock('toolsWriteConfig', lambda *_: -1)
    assert picked(fw, picking, i) == (['Could not save setting'], 0)
    assert picking.files == before
    fw.mock('toolsWriteConfig', lambda *_: 0)
    assert picked(fw, picking, i) == ([], 1)
    assert '/mnt/data/q2-lang-de.tsv' not in picking.files and ('/mnt/data/q2-lang-zh_CN.tsv' in picking.files) == (i == 0)


def test_a_pick_puts_its_copy_in_place_names_it_then_drops_the_old_copy_and_restarts_last(fw, picking):
    """language.c's order, so that a cut at any point keeps the old language, or English: LANG never names a table that
    isn't on flash yet, and the copy in use goes only once LANG names another."""
    Config(fw, LANG='de')
    picking.files['/mnt/data/q2-lang-de.tsv'] = b'# Deutsch\n'
    fw.fn('language_offered', C.c_int)()
    files, steps = Files(fw, picking.files), []

    def step(what, path=None):  # the copies' own steps: the restart's save of the queue is playback.c's
        if path is None or C.string_at(path).startswith(b'/mnt/data/q2-lang-'):
            steps.append(what if path is None else (what, C.string_at(path).decode()))
    fw.mock('fw_rename', lambda old, new, *_: step('in place', new) or files.rename(old, new))
    fw.mock('fw_unlink', lambda path, *_: step('gone', path) or picking.files.pop(C.string_at(path).decode(), None) and 0)
    fw.mock('toolsWriteConfig', lambda path, section, key, value, *_: step(
        tuple(C.string_at(s).decode() for s in (path, section, key, value))))
    fw.mock('stock_reboot_trampoline', lambda *_: step('restart'))
    picked(fw, picking, 0)
    assert steps == [('in place', '/mnt/data/q2-lang-zh_CN.tsv'), ('/mnt/data/config.ini', 'Q2POD', 'LANG', 'zh_CN'),
                     ('gone', '/mnt/data/q2-lang-de.tsv'), 'restart']


def test_sync_copies_a_packs_font_in_any_language(fw, lang):
    Config(fw)  # English: right-to-left titles want it all the same
    lang.pack('langs', {})
    lang.files['/mnt/mmc/.langs/lang/font.ttf'] = sfnt() + b'2'
    lang.dirs['/mnt/mmc/.langs/lang'].append('font.ttf')
    lang.files['/mnt/data/q2-font.ttf'] = sfnt() + b'1'
    statfs_free(fw, 64 * MB)
    fw.fn('language_sync', None)()
    assert lang.files['/mnt/data/q2-font.ttf'] == sfnt() + b'2' and lang.dirs['/mnt/mmc/.langs/lang'] == ['font.ttf']
    lang.dirs['/mnt/data'] = []
    fw.fn('language_removed', None)()
    assert '/mnt/data/q2-font.ttf' not in lang.files


def test_a_font_copy_that_would_leave_too_little_on_data_is_skipped_and_the_old_one_stays(fw, lang):
    """The copy's 1 MB, rounded up, and FONT_ROOM_MB's 2 MB free after it: 3 MB in all. The table, a few KB, still goes."""
    Config(fw, LANG='de')
    lang.pack('langs', {'de': b'# Deutsch\nnew\tneu\n'})
    lang.files['/mnt/mmc/.langs/lang/font.ttf'] = sfnt() + b'2'
    lang.dirs['/mnt/mmc/.langs/lang'].append('font.ttf')
    lang.files['/mnt/data/q2-font.ttf'] = sfnt() + b'1'
    lang.files[COPY] = b'# Deutsch\n'
    asked: list[bytes] = []
    statfs_free(fw, 3 * MB - 4096, asked)
    fw.fn('language_sync', None)()
    assert asked == [b'/mnt/data'] and lang.files['/mnt/data/q2-font.ttf'] == sfnt() + b'1'
    assert lang.files[COPY] == b'# Deutsch\nnew\tneu\n' and '/mnt/data/q2-font.ttf.new' not in lang.files
    statfs_free(fw, 3 * MB)
    fw.fn('language_sync', None)()
    assert lang.files['/mnt/data/q2-font.ttf'] == sfnt() + b'2'


GLYPH = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)


KEPT: list = []  # the callbacks the fake fonts point at, alive for the run


def font(got, tag):
    """A font_t named tag (its name heads it) whose get_glyph (+0x24) records (tag, character, size)."""
    f = C.create_string_buffer(tag.encode(), 0x40)
    KEPT.append(GLYPH(lambda _f, c, size, _g: got.append((tag, c, size)) or 0))
    C.c_void_p.from_buffer(f, 0x24).value = C.cast(KEPT[-1], C.c_void_p).value
    return f


@pytest.mark.parametrize('copied', [True, False])
def test_a_packs_font_draws_what_no_face_has(fw, lang, copied):
    """script.c ringnav_font_glyph: GLYPH_FALLBACK's characters from /mnt/data/q2-font.ttf, read once."""
    got, made = [], []
    stock, pack = font(got, 'stock'), font(got, 'pack')
    if copied:
        lang.files['/mnt/data/q2-font.ttf'] = sfnt()
    fw.mock('font_stb_create', lambda name, b, *_: made.append((C.string_at(name), C.string_at(b, 4))) or C.addressof(pack))
    glyph = fw.fn('ringnav_font_glyph', C.c_int, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)
    g = C.create_string_buffer(32)
    assert glyph(C.addressof(stock), ord('A'), 20, g) == 0 and made == []  # Latin: the font's, nothing read
    for c, size in ((0x627, 20), (0xfefb, 18), (0x5d0, 20)):
        assert glyph(C.addressof(stock), c, size, g) == 0
    to = 'pack' if copied else 'stock'
    assert got == [('stock', 65, 20), (to, 0x627, 20), (to, 0xfefb, 18), (to, 0x5d0, 20)]
    assert made == ([(b'q2-font', b'\0\1\0\0')] if copied else [])  # read at the first, once
    assert glyph(None, 65, 20, g) == glyph(C.addressof(stock), 65, 20, None) == 0x10  # stock's bad params


def test_a_zero_width_control_is_found_with_no_advance(fw, lang):
    """script.c ringnav_font_glyph: FriBidi's lam-alef filler and the other zero-width controls are found,
    with no ink, as stb answers a space, but with no advance, and ask no font (zero_width says why)."""
    got: list = []
    stock, pack = font(got, 'stock'), font(got, 'pack')
    lang.files['/mnt/data/q2-font.ttf'] = sfnt()
    fw.mock('font_stb_create', lambda *_: C.addressof(pack))
    glyph = fw.fn('ringnav_font_glyph', C.c_int, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)
    for c in (*range(0x200b, 0x2010), *range(0x2066, 0x206a), 0x61c, 0xfeff):
        g = C.create_string_buffer(b'\xff' * 32)  # glyph_t is 24 bytes on the host (its data pointer is 8)
        assert glyph(C.addressof(stock), c, 20, g) == 0 and g.raw[:24] == bytes(24)
    assert got == []
    # not zero-width, still asked: the pack for U+061B and U+061D (in its range), stock for the rest
    asked = [(0x61b, 'pack'), (0x61d, 'pack'), (0x200a, 'stock'), (0x206a, 'stock'), (0x2070, 'stock')]
    for c, _ in asked:
        assert glyph(C.addressof(stock), c, 20, C.create_string_buffer(32)) == 0
    assert got == [(name, c, 20) for c, name in asked]
    assert glyph(C.addressof(stock), 0xfeff, 20, None) == 0x10  # stock's bad params: no glyph to fill


def marked(marker=True):
    """A font_t whose get_glyph gives U+E7FF ink and no advance (a font with the Tamil glyphs), else the advance
    an older font's missing glyph has. Width and height at +4/+6, advance at +8."""
    pack = C.create_string_buffer(b'pack', 0x40)

    def get(_font, code, _size, glyph):
        C.memmove(glyph + 4, b'\x05\0\x09\0' + (b'\0\0' if marker and code == 0xE7FF else b'\x04\0'), 6)
        return 0
    KEPT.append(GLYPH(get))
    C.c_void_p.from_buffer(pack, 0x24).value = C.cast(KEPT[-1], C.c_void_p).value
    return pack


def with_q2dv(table):
    """A pack's font file: sfnt()'s tables and a q2DV table at its end."""
    return sfnt(tables=TABLES + [('q2DV', len(table))])[:-len(table)] + table


def q2dv(keys):
    """A q2DV v1 table of these keys (bytes, sorted), glyph indices 0 up."""
    offsets = [0]
    for k in keys:
        offsets.append(offsets[-1] + len(k))
    codes = list(range(len(keys)))
    return struct.pack(f'>{2 + len(offsets) + len(codes)}H', 1, len(keys), *offsets, *codes) + b''.join(keys)


def cluster_fn(fw, name):
    fn = fw.fn(name, C.c_uint, C.POINTER(C.c_uint), C.c_uint, C.POINTER(C.c_uint))

    def run(text):
        buf, n = (C.c_uint * max(len(text), 1))(*map(ord, text)), C.c_uint()
        return fn(buf, len(text), C.byref(n)), n.value
    return run


@pytest.mark.parametrize('marker', [False, True])
def test_tamil_lyrics_need_the_marker_in_the_packs_font(fw, lang, marker):
    lang.files['/mnt/data/q2-font.ttf'] = sfnt()
    pack = marked(marker)
    fw.mock('font_stb_create', lambda *_: C.addressof(pack))
    assert fw.fn('tamil_font_ready', C.c_int)() == marker


def test_no_packs_font_no_tamil(fw, lang):
    assert fw.fn('tamil_font_ready', C.c_int)() == 0


@pytest.mark.parametrize('text, code, consumed', [
    ('A', ord('A'), 1), ('漢', ord('漢'), 1), ('ش', ord('ش'), 1), (' ', 32, 1),
    ('அ', 0xE850, 1), ('க', 0xE950, 1), ('கி', 0xE952, 2), ('கீ', 0xE953, 2),
    ('கு', 0xE954, 2), ('கூ', 0xE955, 2), ('கெ', 0xE956, 2), ('கே', 0xE957, 2),
    ('கை', 0xE958, 2), ('கொ', 0xE959, 2), ('கோ', 0xE95A, 2), ('கௌ', 0xE95B, 2),
    ('க்', 0xE95C, 2), ('கொ', 0xE959, 3), ('கோ', 0xE95A, 3), ('கௌ', 0xE95B, 3),
    ('ஔ', 0xE940, 2), ('ஔ', 0xE940, 1), ('க்ஷோ', 0xE7EA, 4),
    ('ஸ்ரீ', 0xE7F0, 4), ('ஶ்ரீ', 0xE7F1, 4), ('க் க', 0xE95C, 2),
])
def test_a_tamil_syllable_is_one_shaped_glyph(fw, text, code, consumed):
    assert cluster_fn(fw, 'tamil_cluster')(text) == (code, consumed)


@pytest.mark.parametrize('valid', [True, False])
def test_devanagari_lyrics_read_the_packs_q2dv_table(fw, lang, valid):
    # q, q + nukta, q + halant, and kshi in sorted Devanagari order; a table whose last key runs past it is none.
    table = bytearray(q2dv([bytes.fromhex(s) for s in ('15', '153c', '154d', '154d3740')]))
    if not valid:
        table[12:14] = struct.pack('>H', 99)
    lang.files['/mnt/data/q2-font.ttf'] = with_q2dv(bytes(table))
    got = []
    pack = font(got, 'pack')
    fw.mock('font_stb_create', lambda *_: C.addressof(pack))
    cluster = cluster_fn(fw, 'devanagari_cluster')
    for text, expected, consumed in [
        ('क़', 0xf0001, 2), ('क़', 0xf0001, 1), ('क्षी', 0xf0003, 4), ('क्च', 0xf0002, 2),
        ('क क', 0xf0000, 1), ('ख', ord('ख'), 1),
    ]:
        assert cluster(text) == ((expected, consumed) if valid else (ord(text[0]), 1))
    if valid:
        draw = fw.fn('ringnav_font_glyph', C.c_int, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)
        assert draw(C.addressof(pack), 0xf0003, 20, C.create_string_buffer(32)) == 0
        assert got == [('pack', 0xf0003, 20)]


def test_a_packs_font_without_q2dv_leaves_devanagari_as_it_is(fw, lang):
    lang.files['/mnt/data/q2-font.ttf'] = sfnt()
    pack = font([], 'pack')
    fw.mock('font_stb_create', lambda *_: C.addressof(pack))
    assert cluster_fn(fw, 'devanagari_cluster')('कि') == (ord('क'), 1)


DV_KEYS = sorted(bytes.fromhex(s) for s in ('15', '153c', '153f', '153c3f', '154d', '154d81', '154d37', '154d3740', '2f', '3e',
                                            '303f02', '304d15', '304d153f', '65'))
DV_TEXTS = ['क़ि', 'क़ि', 'क्‍', 'क्षी', 'र्कि', 'रि',
            'य़', 'क‌ि', 'ािं', '॥', 'क्', 'क्ष्', '‍क', 'x']


def test_a_hostile_q2dv_table_reads_nothing_outside_it(fw, lang):
    """Every cut and random changes of a table, each in a heap block of its own size (ASan sees a byte past it):
    devanagari_map takes it whole or not at all, and a syllable is a code it holds or its first character."""
    good = q2dv(DV_KEYS)
    put = fw.fn('devanagari_map', None, C.c_void_p, C.c_uint)
    free = fw.fn('free', None, C.c_void_p)
    cluster = cluster_fn(fw, 'devanagari_cluster')
    r = random.Random(7)
    tables = [good[:k] for k in range(len(good) + 1)] + [r.randbytes(r.randrange(80)) for _ in range(300)]
    for _ in range(1500):
        b = bytearray(good)
        for _ in range(r.randrange(1, 5)):
            b[r.randrange(len(b))] = r.randrange(256)
        tables.append(bytes(b[:r.randrange(len(b) + 1)] if r.random() < 0.3 else b))
    for raw in tables:
        p = block(fw, raw, len(raw))
        put(p, len(raw))
        for text in DV_TEXTS:
            code, used = cluster(text)
            assert 1 <= used <= len(text)
            assert code == ord(text[0]) and used == 1 or 0xf0000 <= code < 0xf4000
        put(None, 0)
        free(p)
    put(good, len(good))
    assert [cluster(t) for t in DV_TEXTS[:5]] == [(0xf0002, 2), (0xf0002, 3), (0xf0007, 3), (0xf0006, 4), (0xf000b, 4)]


INDIC = ([*range(0x900, 0x980)] + [*range(0xb80, 0xc00)] + [0x200c, 0x200d] * 8 + [0x20, 0x61, 0x627, 0x4f60, 0xe950, 0xf0001]
         + [ord(c) for c in 'कक़्षिीरं்கொோஸரீ'] * 6)


def test_hostile_indic_lyrics_shape_in_place(fw, lang):
    """lyrics.c ly_shape on random lines of both scripts with word stamps, in tables sized exactly (ly_alloc): the
    line only shrinks, its stamps stay in order within it, shaping again changes nothing, and a line with neither
    script is left as it was."""
    from test_lyrics import LyLine, Tab, state
    lang.files['/mnt/data/q2-font.ttf'] = with_q2dv(q2dv(DV_KEYS))
    pack = marked()
    fw.mock('font_stb_create', lambda *_: C.addressof(pack))
    alloc = fw.fn('lyrics__ly_alloc', C.POINTER(Tab), C.c_uint, C.c_uint, C.c_uint)
    shape = fw.fn('lyrics__ly_shape', None, C.POINTER(LyLine))
    free = fw.fn('free', None, C.c_void_p)
    ly, r, made = state(fw), random.Random(11), set()
    for _ in range(3000):
        chars = [r.choice(INDIC) for _ in range(r.randrange(41))]
        plain = not any(0x900 <= c < 0x980 or 0xb80 <= c < 0xc00 for c in chars)
        ats = sorted(r.randrange(len(chars) + 1) for _ in range(r.randrange(9)))
        t = alloc(1, len(ats), len(chars))
        line = t.contents.line[0]
        line.n, line.marks = len(chars), len(ats)
        for k, c in enumerate(chars):
            t.contents.text[k] = c
        for k, at in enumerate(ats):
            t.contents.mark[k].ms, t.contents.mark[k].at = 1000 * k, at
        ly.tab = t
        seen = []
        for _ in range(2):
            shape(C.pointer(line))
            seen.append(([t.contents.text[k] for k in range(line.n)], [t.contents.mark[k].at for k in range(len(ats))]))
        text, marks = seen[0]
        assert seen[1] == seen[0] and len(text) <= len(chars)
        assert marks == sorted(marks) and all(m <= len(text) for m in marks)
        assert not plain or (text, marks) == (chars, ats)
        made |= {c >> 16 or c >> 12 for c in set(text) - set(chars)}
        ly.tab = None
        free(t)
    assert made == {14, 15}  # both scripts' glyphs: U+E7E0-EFFF and U+F0000 up


SHORT = b'\0\1\0\0\0\x05' + b'\0' * 6
BAD_FONTS = [
    b'', SHORT, sfnt()[:20], sfnt()[:14], sfnt(b'ttcf'), sfnt(b'abcd'),
    sfnt(tables=[('cmap', 0xfffffff0, 0x20)] + TABLES[1:], n=len(sfnt())),  # offset + length wraps to inside the file
    sfnt(tables=[('cmap', 0, 28), ('head', 0, 0)])[:43],  # only the directory's own bound refuses it
    sfnt(tables=[(t, 108, 0) for t, _ in TABLES[:6]], n=108),  # each at the end, empty
    sfnt(tables=[('cmap', 4)] + TABLES[1:], count=0xffff),
    sfnt(tables=[('cmap', 12)] + TABLES[1:], count=2),
    sfnt(b'OTTO', tables=TABLES + [('CFF ', 4)]), sfnt(tables=[t for t in TABLES if t[0] != 'glyf'] + [('CFF ', 4)]),
    sfnt(tables=[('glyf', 0, 4)] + [t for t in TABLES if t[0] != 'glyf'] + [('CFF ', 4)]),
    sfnt(tables=[('head', 53)] + TABLES[:1] + TABLES[2:]), sfnt(tables=TABLES[:2] + [('hhea', 35)] + TABLES[3:]),
    sfnt(tables=TABLES[:6] + [('maxp', 5)]), sfnt(tables=[('cmap', 3)] + TABLES[1:]),
    sfnt(line=(255, 0)), sfnt(line=(0, 0)), sfnt(line=(-200, 800)), sfnt(line=(128, -127)),  # a line under 256 units
] + [sfnt(tables=[t for t in TABLES if t[0] != tag]) for tag in ('cmap', 'head', 'hhea', 'hmtx', 'loca', 'glyf')]


@pytest.mark.parametrize('bad', BAD_FONTS, ids=range(len(BAD_FONTS)))
def test_a_flash_font_that_is_cut_short_never_reaches_the_loader_and_goes(fw, lang, bad):
    made = []
    lang.files['/mnt/data/q2-font.ttf'] = bad
    fw.mock('font_stb_create', lambda name, b, *_: made.append(name) or 0)
    stock = font([], 'stock')
    g = C.create_string_buffer(32)
    fw.fn('ringnav_font_glyph', C.c_int, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)(C.addressof(stock), 0x5d0, 20, g)
    assert made == [] and '/mnt/data/q2-font.ttf' not in lang.files


@pytest.mark.parametrize('line', [(256, 0), (0, -256), (800, -200)])
@pytest.mark.parametrize('tables', [TABLES, TABLES[:-1]], ids=['with maxp', 'without maxp'])
def test_a_flash_font_with_a_line_of_256_units_reaches_the_loader(fw, lang, line, tables):
    made = []
    lang.files['/mnt/data/q2-font.ttf'] = sfnt(line=line, tables=tables)
    fw.mock('font_stb_create', lambda name, b, *_: made.append(name) or 0)
    stock = font([], 'stock')
    g = C.create_string_buffer(32)
    fw.fn('ringnav_font_glyph', C.c_int, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)(C.addressof(stock), 0x5d0, 20, g)
    assert len(made) == 1


@pytest.mark.parametrize('bad', BAD_FONTS, ids=range(len(BAD_FONTS)))
def test_sync_never_copies_a_font_that_is_cut_short(fw, lang, bad):
    Config(fw)
    lang.pack('langs', {})
    lang.files['/mnt/mmc/.langs/lang/font.ttf'] = bad
    lang.dirs['/mnt/mmc/.langs/lang'].append('font.ttf')
    fw.fn('language_sync', None)()
    assert '/mnt/data/q2-font.ttf' not in lang.files
    lang.files['/mnt/data/q2-font.ttf'] = sfnt() + b'1'  # the flash copy stays
    fw.fn('language_sync', None)()
    assert lang.files['/mnt/data/q2-font.ttf'] == sfnt() + b'1'


def test_a_cut_face_takes_a_letter_it_lacks_from_stock_s(fw):
    """script.c ringnav_font_glyph: bold.ttf's and classic-light.ttf's missing characters come from
    default.ttf; what they have, and other faces, stay theirs."""
    got, asked = [], []
    bold, light, default, other = (font(got, n) for n in ('bold', 'classic-light', 'default', 'other'))
    fw.mock('font_manager', lambda *_: 0x1234)
    fw.mock('font_manager_get_font', lambda m, name, size, *_: asked.append((m, C.string_at(name), size))
            or C.addressof(default))
    glyph = fw.fn('ringnav_font_glyph', C.c_int, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)
    g = C.create_string_buffer(32)
    for f, c, size in ((bold, 65, 20), (bold, 0x4e2d, 20), (light, 0x416, 24), (light, 65, 24), (other, 0x4e2d, 20)):
        assert glyph(C.addressof(f), c, size, g) == 0
    assert got == [('bold', 65, 20), ('default', 0x4e2d, 20), ('default', 0x416, 24), ('classic-light', 65, 24),
                   ('other', 0x4e2d, 20)]  # Zhe: bold has Cyrillic, classic-light none
    assert asked == [(0x1234, b'default', 20), (0x1234, b'default', 24)]


def test_a_combining_mark_sits_over_its_letter(fw):
    """script.c mark_place (#542): a Mac name's и + U+0306 draws the breve centred over the и, over И lifted
    size/16 clear of it, a second mark stacked over the first; a mark below is centred alone, and the pen's
    advance stays each glyph's own."""
    boxes = {0x438: (1, -11, 10, 11, 13), 0x418: (1, -14, 12, 14, 15), 0x63: (1, -11, 9, 11, 11),
             0x306: (-4, -15, 7, 4, 0), 0x308: (-4, -14, 6, 3, 0), 0x327: (-3, 0, 4, 4, 0)}
    KEPT.append(GLYPH(lambda _f, c, _s, g: struct.pack_into('<hhHHH', (C.c_char * 10).from_address(g), 0,
                                                            *boxes[c]) or 0))
    f = C.create_string_buffer(b'other', 0x40)
    C.c_void_p.from_buffer(f, 0x24).value = C.cast(KEPT[-1], C.c_void_p).value
    glyph = fw.fn('ringnav_font_glyph', C.c_int, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)
    g = C.create_string_buffer(32)

    def drawn(*chars):
        out = []
        for c in chars:
            assert glyph(C.addressof(f), c, 20, g) == 0
            out.append(struct.unpack_from('<hhHHH', g))
        return out[1:]
    assert drawn(0x438, 0x306) == [(-11, -15, 7, 4, 0)]  # й: centred, the face's own height
    assert drawn(0x418, 0x306, 0x308) == [(-12, -19, 7, 4, 0), (-11, -23, 6, 3, 0)]
    assert drawn(0x63, 0x327) == [(-8, 0, 4, 4, 0)]  # ç


def test_an_era_and_a_playlist_s_delete_button_say_the_language_s_words(fw, lang):
    """library_lists.c era_name's formats through tr(); playlists.c's tr_text a line of Q2 Pod's own."""
    lang.files[COPY] = lines(('%02ds', '%02ds', '%02der'), ('%ds', '%ds', '%der'),
                             ('Delete Playlist', 'Delete Playlist', 'Playlist löschen'))
    Config(fw, LANG='de')
    out = C.create_string_buffer(8)
    era = fw.fn('library_lists__era_name', C.c_char_p, C.c_void_p, C.c_uint, C.c_int)
    assert era(out, 8, 1960) == b'60er' and era(out, 8, 2010) == b'2010er'
    assert lang.stock('Delete Playlist') == 'Playlist löschen'



class Keyboard:
    """Stock's kb_default_t9 as language_keyboard looks it up (its strip, its panel of two pages of build.py's four
    rows, the capitals' page and its arrow), and the input method's box, of input_type kind, in a window named window,
    marked to keep the letters or not."""
    W = {'kb': 0x10, 'upper': 0x12, 'page:lower': 0x13, 'candidates': 0x14}
    WM = 0x99
    ROWS = ((0, 375), (0, 375), (0, 375), (55, 266))  # x and width: three full rows over the inset one

    def __init__(self, fw, name=b'kb_default_t9', kind=0, window=b'search_dialog', letters=0):
        self.fw, self.renamed, self.text = fw, {}, {}
        self.win, self.box, self.im, self.panel = (C.create_string_buffer(0x100) for _ in range(4))
        self.W = {**self.W, 'panel': C.addressof(self.panel)}
        self.rows = [[C.create_string_buffer(0x100) for _ in self.ROWS] for _ in range(2)]
        for page in self.rows:
            for (x, w), row in zip(self.ROWS, page):
                struct.pack_into('<4i', row, O['W_X'], x, 0, w, 60)
        struct.pack_into('<4i', self.panel, O['W_X'], 0, 0, 375, 260)
        children = {C.addressof(self.panel): [0x20, 0x21], **{p: [C.addressof(r) for r in rows]
                                                             for p, rows in zip((0x20, 0x21), self.rows)}}
        fw.mock('widget_count_children', lambda w, *_: len(children.get(w, [])))
        fw.mock('widget_get_child', lambda w, i, *_: children[w][i])
        for child, parent in ((self.box, C.addressof(self.win)), (self.win, self.WM)):
            C.c_void_p.from_address(C.addressof(child) + O['W_PARENT']).value = parent
        C.c_void_p.from_address(C.addressof(self.im) + O['IM_WIDGET']).value = C.addressof(self.box)
        names = {self.W['kb']: C.create_string_buffer(name), C.addressof(self.win): C.create_string_buffer(window)}
        found = {(self.W['kb'], b'panel'): self.W['panel'], (self.W['kb'], b'upper'): self.W['upper'],
                 (self.W['upper'], b'page:lower'): self.W['page:lower'],
                 (self.W['kb'], b'candidates'): self.W['candidates']}
        fw.mock('widget_get_prop_str', lambda w, key, default, *_: C.addressof(names[w])
                if w in names and C.string_at(key) == b'name' else default)
        ints = {b'input_type': kind, b'_ringnav_letters': letters}
        fw.mock('widget_get_prop_int', lambda w, key, default, *_: ints.get(C.string_at(key), default)
                if w == C.addressof(self.box) else default)
        fw.mock('window_manager', lambda *_: self.WM)
        fw.mock('widget_lookup', lambda w, name, *_: found.get((w, C.string_at(name)), 0))
        fw.mock('widget_set_name', lambda w, s, *_: self.renamed.__setitem__(w, C.string_at(s).decode()))
        fw.mock('widget_set_text_utf8', lambda w, s, *_: self.text.__setitem__(w, C.string_at(s).decode()))
        fw.mock('input_method', lambda *_: C.addressof(self.im))
        self.props = set()  # read as it's set: style_key's buffer is the caller's stack
        fw.mock('widget_set_prop_str', lambda w, k, v, *_: self.props.add(
            (w, C.string_at(k).decode(), C.string_at(v).decode())))

    def open(self):
        self.fw.fn('language_keyboard', None, C.c_void_p)(self.W['kb'])
        return ([(a[0], C.string_at(a[1]).decode()) for _, a in self.fw.calls('pages_set_active_by_name')],
                [(a[0], C.string_at(a[1]).decode()) for _, a in self.fw.calls('input_method_set_lang')])

    def strip(self):
        """What came back for pinyin's strip: what was shown, the panel's self_layout and where each widget moved, and
        the props set (the 中 key's pictures)."""
        moved = {a[0]: tuple(C.c_int(v).value for v in a[1:5]) for _, a in self.fw.calls('widget_move_resize')}
        return ([a[:2] for _, a in self.fw.calls('widget_set_visible')],
                [(a[0], *(C.string_at(v).decode() for v in a[1:5]))
                 for _, a in self.fw.calls('widget_set_self_layout_params')],
                moved, self.props)


def chinese(fw, lang, code='zh_CN'):
    lang.files[f'/mnt/data/q2-lang-{code}.tsv'] = lines(('OK', 'OK', '确定'), name='中文')
    Config(fw, LANG=code)


def japanese(fw, lang, code='ja'):
    lang.files[f'/mnt/data/q2-lang-{code}.tsv'] = lines(('space', 'space', 'スペース'), name='日本語')
    Config(fw, LANG=code)


@pytest.mark.parametrize('code', ['zh_CN', 'zh_HK'])
def test_a_chinese_packs_keyboard_starts_in_pinyin_and_its_case_key_leads_there(fw, lang, code):
    chinese(fw, lang, code)
    kb = Keyboard(fw)
    assert kb.open() == ([(kb.W['panel'], 'chinese')], [(C.addressof(kb.im), 'zh_cn')])  # stock's own key's two calls
    assert kb.renamed == {kb.W['page:lower']: 'page:chinese'} and kb.text == {kb.W['page:lower']: '中'}
    assert fw.fn('language_zh', C.c_int)() == 1


@pytest.mark.parametrize('code', ['ja', 'ja_JP'])
def test_a_japanese_packs_keyboard_starts_on_kana_and_its_case_key_leads_there(fw, lang, code):
    """The capitals' arrow becomes page:kana labelled かな and the keyboard starts there: no strip, no engine
    language, Chinese off."""
    japanese(fw, lang, code)
    kb = Keyboard(fw)
    assert kb.open() == ([(kb.W['panel'], 'kana')], [])
    assert kb.renamed == {kb.W['page:lower']: 'page:kana'} and kb.text == {kb.W['page:lower']: 'かな'}
    shown, layout, moved, props = kb.strip()
    assert (shown, layout, moved) == ([], [], {})
    assert props == {(kb.W['page:lower'], f'style:{state}:bg_image', '')
                     for state in ('normal', 'pressed', 'over', 'disable', 'focused')}
    assert fw.fn('language_zh', C.c_int)() == 0


@pytest.mark.parametrize('code, asset', [('', 'kb_default_t9'), ('de', 'kb_default_t9'), ('zh_CN', 'kb_default_t9'),
                                         ('ja', 'kb_kana'), ('ja_JP', 'kb_kana'), ('da', 'kb_default_t9'), ('jv', 'kb_default_t9')])
def test_a_japanese_pack_alone_opens_the_keyboard_with_the_kana_pages(fw, lang, code, asset):
    """The load hook opens build.py's kb_kana (kb_default_t9 with the kana pages) in kb_default_t9's place with a
    Japanese pack, reading its table first; with none, or any other, every text box's keyboard is kb_default_t9, its
    pages T9_PAGES' alone. Other windows keep their names."""
    if code[:2] in ('ja', 'zh'):
        (japanese if code[:2] == 'ja' else chinese)(fw, lang, code)
    elif code:
        lang.files[f'/mnt/data/q2-lang-{code}.tsv'] = lines(('OK', 'OK', 'OK'))
        Config(fw, LANG=code)
    else:
        Config(fw)
    asked = []
    fw.mock('stock_ui_load_trampoline', lambda n, p, *_: asked.append(C.string_at(n).decode()))
    load = fw.fn('ringnav_ui_load', C.c_void_p, C.c_char_p, C.c_void_p)
    assert not load(b'kb_default_t9', 0x4000) and not load(b'search_dialog', 0x4000)
    assert asked == [asset, 'search_dialog']
    assert fw.fn('language_ja', C.c_int)() == (asset == 'kb_kana')


@pytest.mark.parametrize('code', ['', 'ru', 'zh_CN', 'ja_JP'])
@pytest.mark.parametrize('ru, full, name', [(1, 0, 'kb_ru'), (0, 1, 'kb_full'), (1, 1, 'kb_ru_full'), (2, 2, '')])
def test_keyboard_choices_are_independent_of_language_and_wheel_typing(fw, lang, code, ru, full, name):
    if code:
        lang.files[f'/mnt/data/q2-lang-{code}.tsv'] = lines(('OK', 'OK', 'OK'))
    Config(fw, LANG=code, KBRUSSIAN=ru, KBFULL=full, KBWHEEL=1)
    asked = []
    fw.mock('stock_ui_load_trampoline', lambda n, *_: asked.append(C.string_at(n).decode()))
    load = fw.fn('ringnav_ui_load', C.c_void_p, C.c_char_p, C.c_void_p)
    load(b'kb_default_t9', 0x4000)
    load(b'search_dialog', 0x4000)
    expected = (name or 'kb') + '_kana' if code == 'ja_JP' and ru != 1 else name or 'kb_default_t9'
    assert asked == [expected, 'search_dialog']


@pytest.mark.parametrize('full', [0, 1])
def test_every_extra_layout_names_a_built_keyboard(fw, full):
    Config(fw, KBFULL=full, KBLAYOUT=0, KBRUSSIAN=1)
    name = fw.fn('keyboard_name', C.c_char_p)
    assert name() == (b'kb_full' if full else b'kb_default_t9')  # Off overrides the old switch
    pick = fw.fn('settings__keyboard_pick', C.c_int, C.c_void_p, C.c_void_p)
    found = []
    for i in range(1, fw.fn('keyboard_count', C.c_int)()):
        pick(i, None)
        found.append(name().decode() + '.bin')
    assert set(found) == {key for key, (_, code, wide) in host.tools_build.KEYBOARDS.items() if code and wide == full}
    # KBLAYOUT is a saved index. New keyboards follow the ones in 2.0.8.
    codes = 'ru ar be bs bg ca zh cm cs da nl dv fi fr de el hu is it ja ko lt no fa pl pt ro sk sl es sv th tr uk vi'.split()
    suffix = '_full.bin' if full else '.bin'
    assert found[:len(codes)] == [f'kb_{code}{suffix}' for code in codes]


def test_keyboard_fonts_reports_installed_only_with_both_copies(fw, lang):
    seen = []
    fw.mock('navigator_to_with_context', lambda name, info, *_: seen.append(C.string_at(info + 8)))
    check = fw.fn('keyboard_fonts', C.c_int, C.c_void_p, C.c_void_p)
    check(None, None)
    lang.files['/mnt/data/q2-font.ttf'] = b'font'
    check(None, None)
    lang.files[CJK_COPY] = b'cjk'
    check(None, None)
    assert seen == [b'Install Languages from the App Store'] * 2 + [b'Language fonts installed']


@pytest.mark.parametrize('choice, asset', [(2, b'kb_ar'), (24, b'kb_fa')])
def test_an_alphabet_missing_from_the_builtin_font_waits_for_the_pack(fw, lang, choice, asset):
    Config(fw, KBLAYOUT=1)
    name = fw.fn('keyboard_name', C.c_char_p)
    pick = fw.fn('settings__keyboard_pick', C.c_int, C.c_void_p, C.c_void_p)
    pick(choice, None)
    assert name() == b'kb_ru' and not fw.calls('write_int_config')
    lang.files['/mnt/data/q2-font.ttf'] = b'font'
    pick(choice, None)
    assert name() == asset and [a[0] for _, a in fw.calls('write_int_config')] == [choice]
    del lang.files['/mnt/data/q2-font.ttf']
    assert name() == b'kb_default_t9'  # the user removed the pack
    lang.files['/mnt/data/q2-font.ttf'] = b'font'
    assert name() == asset


@pytest.mark.parametrize('choice, strip', [(1, False), (7, True), (20, False), (21, False)])
@pytest.mark.parametrize('field', [0, 1])
def test_an_explicit_choice_starts_in_english_with_a_switch_even_in_a_card_field(fw, lang, choice, strip, field):
    lang.files['/mnt/data/q2-lang-ja.tsv'] = lines(('OK', 'OK', 'OK'))
    Config(fw, LANG='ja', KBLAYOUT=choice)
    kb = Keyboard(fw, letters=field)
    assert kb.open() == ([], []) and not kb.renamed
    assert kb.strip()[0] == ([(kb.W['candidates'], 1)] if strip else [])


def test_a_chinese_packs_keyboard_gets_stocks_strip_back_and_its_case_key_loses_the_arrow(fw, lang):
    """build.py's t9_layout hides the candidate strip and lays 60 px rows over it: pinyin's candidates need it, so the
    panel goes back under it and every row to stock's y 4, 58, 112 and 166, 50 px high, keeping its x and width; 中 is
    a label."""
    chinese(fw, lang)
    kb = Keyboard(fw)
    kb.open()
    shown, layout, moved, props = kb.strip()
    assert shown == [(kb.W['candidates'], 1)] and layout == [(kb.W['panel'], '0', '40', '100%', '221')]
    rows = {C.addressof(r): (x, 4 + 54 * i, w, 50)
            for page in kb.rows for i, ((x, w), r) in enumerate(zip(kb.ROWS, page))}
    assert moved == {kb.W['panel']: (0, 40, 375, 221), **rows}
    assert props == {(kb.W['page:lower'], f'style:{state}:bg_image', '')
                     for state in ('normal', 'pressed', 'over', 'disable', 'focused')}


@pytest.mark.parametrize('code, copy', [('', None), ('de', COPY), ('th', '/mnt/data/q2-lang-th.tsv'),
                                        ('zu', '/mnt/data/q2-lang-zu.tsv'), ('zh_CN', None)])
def test_any_other_keyboard_stays_letters(fw, lang, code, copy):
    """No pack, a German, Thai or Zulu one, or a Chinese LANG whose copy is gone (English): nothing called, nothing
    renamed, and the language is not Chinese (language_zh)."""
    if copy:
        lang.files[copy] = lines(('OK', 'OK', 'OK DE'))
    Config(fw, LANG=code)
    kb = Keyboard(fw)
    assert kb.open() == ([], []) and not kb.renamed and not kb.text
    assert kb.strip() == ([], [], {}, set())  # build.py's rows over the strip, as they load
    assert fw.fn('language_zh', C.c_int)() == 0


@pytest.mark.parametrize('kind, window', [(7, b'kbwifipass_dialog'), (7, b'searchbox_dialog'), (6, b'search_dialog'),
                                          (0, b'editwifi_dialog')])
@pytest.mark.parametrize('pack', [chinese, japanese])
def test_a_password_box_keeps_the_letters(fw, lang, kind, window, pack):
    """Stock's password boxes that name kb_default_t9, an email box, and Wi-Fi's text box for a name or password."""
    pack(fw, lang)
    kb = Keyboard(fw, kind=kind, window=window)
    assert kb.open() == ([], []) and not kb.renamed and not kb.text and kb.strip() == ([], [], {}, set())


@pytest.mark.parametrize('pack', [chinese, japanese])
def test_a_card_apps_field_keeps_the_letters(fw, lang, pack):
    """addon.c marks a field (a sign-in's name, password or address) _ringnav_letters; its Search isn't."""
    pack(fw, lang)
    kb = Keyboard(fw, letters=1)
    assert kb.open() == ([], []) and not kb.renamed and not kb.text


def test_another_keyboard_is_not_touched(fw, lang):
    chinese(fw, lang)
    kb = Keyboard(fw, b'kb_ascii_t9')
    assert kb.open() == ([], []) and not kb.renamed and not kb.text


# System settings' Language page (ringnav_language), stock's page with its rows replaced.
def language_page(fw, screen):
    """Stock's Language page as systemset_language_page_init leaves it, its thirteen rows, then the hook: each row's
    text and icon, from the top."""
    win = screen.window('language_page', 'scroll_view_language')
    view = screen.lookup(win, 'scroll_view_language')
    for i in range(13):
        screen.texts[screen.new(view, 'hscroll_label', 0, 70 * i, 260, 70)] = 'stock %d' % i
    fw.mock('stock_language_trampoline', lambda *_: 7)
    assert fw.fn('ringnav_language', C.c_int, C.c_void_p, C.c_void_p)(win, None) == 7  # stock's answer
    return [(text, screen.icon(text)) for text in screen.rows()]


@pytest.mark.parametrize('lang_value, copy, ticked', [('', 0, 'English'), ('zh_CN', 1, '简体中文'), ('zh_CN', 0, 'English')])
def test_the_language_page_lists_english_then_each_table_by_its_name_the_one_in_use_ticked(fw, lang, lang_value,
                                                                                            copy, ticked):
    """中文版：stock's rows give way to English, then only our zh_CN table by its own name (its first line after
    "# "), the one in use ticked as Theme's rows are; LANG naming a table whose copy is gone is English."""
    Config(fw, LANG=lang_value)
    if copy:
        lang.files['/mnt/data/q2-lang-zh_CN.tsv'] = lines(name='简体中文')
    lang.pack('langs', {'de': lines(), 'zh_CN': lines(name='简体中文'), 'it': b'# Italiano', 'nl': b'k\te\tt\n',
                        'pt': b'# \n', 'sv': b'#Svenska\n'})
    rows = language_page(fw, Screen(fw))
    assert rows[0][0] == 'English' and sorted(name for name, _ in rows[1:]) == ['简体中文']
    assert [name for name, icon in rows if icon == 'select'] == [ticked]
    assert {icon for name, icon in rows if name != ticked} == {'unselect'}


def test_a_language_row_picks_its_table_and_the_next_page_ticks_it(fw, lang):
    """A row's pick, Restart to apply? answered yes, copies its table and names it in LANG; the page built after reads
    LANG back and ticks that table. One store answers config.ini by file, section and key, so the writer and the
    reader have to agree on all three."""
    store = {}

    def read(path, section, key, out, default, *_):
        value = store.get((C.string_at(path), C.string_at(section), C.string_at(key)), C.string_at(default))
        C.memmove(out, value + b'\0', len(value) + 1)
    fw.mock('toolsReadConfig', read)
    fw.mock('toolsWriteConfig', lambda path, section, key, value, *_: store.__setitem__(
        (C.string_at(path), C.string_at(section), C.string_at(key)), C.string_at(value)))
    lang.pack('langs', {'de': lines(), 'zh_CN': lines(('Saved', 'Saved', 'Gespeichert'), name='简体中文')})
    screen = Screen(fw)
    assert [name for name, icon in language_page(fw, screen) if icon == 'select'] == ['English']
    fw.mock('navigator_to_with_context', lambda *_: 10)  # Restart to apply? yes
    screen.click('简体中文')
    assert lang.files['/mnt/data/q2-lang-zh_CN.tsv'] == lang.files['/mnt/mmc/.langs/lang/zh_CN.tsv']
    assert len(fw.calls('stock_reboot_trampoline')) == 1
    assert [name for name, icon in language_page(fw, screen) if icon == 'select'] == ['简体中文']


MB = 1 << 20
CJK_CARD = '/mnt/mmc/.langs/lang/cjk.ttf'
CJK_COPY = '/mnt/data/q2-cjk.ttf'
CJK_CUSTOM = '/mnt/data/q2-cjk-custom.ttf'


class Maps:
    """The calls the CJK copy and font make to map a file: fopen (Files) opens a stream on a file of files, fseek and
    ftell give its size, fileno the stream as its descriptor, and mmap its bytes as they are, each map kept as (path,
    prot, flags) in maps and its length in lengths."""
    def __init__(self, fw, files):
        self.files, self.maps, self.lengths, self.keep = files, [], [], []
        self.io = Files(fw, files)
        self.fopen = self.io.fopen
        fw.mock('fw_fileno', lambda f, *_: f)
        fw.mock('fw_mmap', self.map)

    def map(self, at, n, prot, flags, fd, *_):
        name = self.io.open[fd][0]
        self.maps.append((name, prot, flags))
        self.lengths.append(n)
        self.keep.append(C.create_string_buffer(bytes(self.files[name]), len(self.files[name])))
        return C.addressof(self.keep[-1])


def statfs_free(fw, free, asked=None):
    """statfs answers 4 KB blocks, with free bytes of them free; each path it is asked for goes on the list asked,
    so what follows is the copy's own streams."""
    def statfs(path, out, *_):
        if asked is not None:
            asked.append(C.string_at(path))
        C.c_uint.from_address(out + 4).value, C.c_uint.from_address(out + 28).value = 4096, free // 4096
        return 0
    fw.mock('fw_statfs', statfs)


@pytest.fixture
def cjk(fw, lang):
    """The card's and flash's files, with maps, and room on /mnt/data."""
    lang.maps = Maps(fw, lang.files)
    statfs_free(fw, 64 * MB)
    return lang


def cjk_pack(lang, data):
    lang.pack('langs', {})
    lang.files[CJK_CARD] = data
    lang.dirs['/mnt/mmc/.langs/lang'].append('cjk.ttf')


def test_sync_copies_a_packs_cjk_font_whole_and_maps_it_read_only(fw, cjk):
    Config(fw)  # English: the CJK font is for any language, as the pack's font is
    font = sfnt() + b'c'
    cjk_pack(cjk, font)
    fw.fn('language_sync', None)()
    assert cjk.files[CJK_COPY] == font and CJK_COPY + '.tmp' not in cjk.files
    assert cjk.maps.maps == [(CJK_COPY + '.tmp', 1, 2)]  # checked through a PROT_READ, MAP_PRIVATE map of the .tmp, never the card's


def test_a_cjk_copy_with_the_cards_size_and_directory_is_not_written_again(fw, cjk):
    """The identity is the size and the sfnt header and table directory, not a byte compare of the whole file."""
    Config(fw)
    cjk_pack(cjk, sfnt() + b'1')
    cjk.files[CJK_COPY] = sfnt() + b'2'  # the same size and directory: taken as the same font
    fw.fn('language_sync', None)()
    assert not fw.calls('fw_rename') and cjk.files[CJK_COPY] == sfnt() + b'2'


def test_a_changed_cjk_font_replaces_the_copy_by_a_rename(fw, cjk):
    Config(fw)
    cjk_pack(cjk, sfnt() + b'22')
    cjk.files[CJK_COPY] = sfnt()
    fw.fn('language_sync', None)()
    assert cjk.files[CJK_COPY] == sfnt() + b'22' and CJK_COPY + '.tmp' not in cjk.files
    assert fw.calls('fw_rename')  # never written in place: the old copy's pages may be mapped


def test_a_cjk_copy_the_flash_refuses_leaves_the_old_copy_and_no_tmp(fw, cjk):
    Config(fw)
    cjk_pack(cjk, sfnt() + b'22')
    old = cjk.files[CJK_COPY] = sfnt() + b'1'
    fw.mock('fw_fsync', lambda *_: -1)
    fw.fn('language_sync', None)()
    assert cjk.files[CJK_COPY] == old and CJK_COPY + '.tmp' not in cjk.files


@pytest.mark.parametrize('bad', BAD_FONTS, ids=range(len(BAD_FONTS)))
def test_a_cjk_font_sfnt_refuses_is_never_copied(fw, cjk, bad):
    Config(fw)
    cjk_pack(cjk, bad)
    fw.fn('language_sync', None)()
    assert CJK_COPY not in cjk.files and CJK_COPY + '.tmp' not in cjk.files


@pytest.mark.parametrize('bad', [sfnt(b'OTTO', tables=TABLES + [('CFF ', 4)]), sfnt(b'ttcf'), sfnt()[:-1]],
                         ids=['otto', 'ttcf', 'cut'])
def test_a_cjk_font_whose_header_sfnt_refuses_is_never_streamed(fw, cjk, bad):
    """A CFF font, a collection or a file cut short shows in the header cjk_head reads: no .tmp is written."""
    Config(fw)
    cjk_pack(cjk, bad)
    fw.fn('language_sync', None)()
    assert not fw.calls('fw_fwrite') and CJK_COPY not in cjk.files


def test_a_sync_takes_the_copies_a_power_loss_left_with_no_font_on_the_card(fw, cjk):
    Config(fw)
    cjk.pack('langs', {})
    cjk.files[CJK_COPY + '.tmp'] = b'x' * 4096
    cjk.files['/mnt/data/q2-font.ttf.new'] = b'x'
    fw.fn('language_sync', None)()
    assert CJK_COPY + '.tmp' not in cjk.files and '/mnt/data/q2-font.ttf.new' not in cjk.files


def test_a_cjk_font_past_16_MB_is_never_copied(fw, cjk):
    """map_font maps none past 16 MB, so such a file is not streamed to the flash at all."""
    Config(fw)
    cjk_pack(cjk, sfnt(n=16 * MB + 1))
    fw.fn('language_sync', None)()
    assert not fw.calls('fw_fwrite') and CJK_COPY not in cjk.files


@pytest.mark.parametrize('count, copied', [(64, True), (65, False)])
def test_a_cjk_font_with_more_than_64_tables_is_never_copied(fw, cjk, count, copied):
    """cjk_head reads the directory into CJK_HEAD bytes: 12 and 16 a table."""
    Config(fw)
    cjk_pack(cjk, sfnt(tables=TABLES + [(f'x{i:03d}', 4) for i in range(count - len(TABLES))]))
    fw.fn('language_sync', None)()
    assert (CJK_COPY in cjk.files) == copied


def test_a_cjk_copy_that_would_leave_less_than_16_MB_on_data_is_skipped(fw, cjk):
    """The copy's 1 MB, rounded up, and CJK_ROOM_MB's 16 MB free after it: 17 MB in all."""
    Config(fw)
    cjk_pack(cjk, sfnt())
    statfs_free(fw, 17 * MB - 4096)
    fw.fn('language_sync', None)()
    assert CJK_COPY not in cjk.files
    statfs_free(fw, 17 * MB)
    fw.fn('language_sync', None)()
    assert cjk.files[CJK_COPY] == sfnt()


def test_a_cjk_copy_is_told_by_its_header_and_directory_and_no_byte_after_them(fw, cjk):
    Config(fw)
    font = sfnt() + b'1'
    cjk_pack(cjk, font)
    other = bytearray(font)
    other[12 + 16 * len(TABLES)] ^= 0xff  # the first table's first byte
    cjk.files[CJK_COPY] = bytes(other)
    fw.fn('language_sync', None)()
    assert not fw.calls('fw_rename') and cjk.files[CJK_COPY] == bytes(other)
    other = bytearray(font)
    other[12 + 4] ^= 0xff  # the first table's checksum, in the directory
    cjk.files[CJK_COPY] = bytes(other)
    fw.fn('language_sync', None)()
    assert fw.calls('fw_rename') and cjk.files[CJK_COPY] == font


def test_an_apple_true_cjk_font_is_copied_and_each_copy_put_in_place_counted_once(fw, cjk):
    Config(fw)
    font = sfnt(b'true') + b'c'
    cjk_pack(cjk, font)
    gen = fw.var('cjk_gen', C.c_uint)
    was = gen.value
    fw.fn('language_sync', None)()
    assert cjk.files[CJK_COPY] == font and gen.value == was + 1
    fw.fn('language_sync', None)()  # the same font: none put in place
    assert gen.value == was + 1


@pytest.mark.parametrize('size, free', [(16 * MB, 64 * MB), (MB, 17 * MB), ((1 << 16) + 1, 64 * MB)],
                         ids=['16 MB to the byte', '1 MB to the byte with 17 MB free', 'a byte past a 64 KB piece'])
def test_a_cjk_font_at_each_limit_is_copied_whole(fw, cjk, size, free):
    Config(fw)
    font = sfnt(n=size)
    cjk_pack(cjk, font)
    statfs_free(fw, free)
    fw.fn('language_sync', None)()
    assert cjk.files.get(CJK_COPY) == font


def test_a_short_read_ends_a_cjk_copy_at_that_piece(fw, cjk):
    Config(fw)
    cjk_pack(cjk, sfnt(n=3 << 16))
    old = cjk.files[CJK_COPY] = sfnt() + b'1'
    asked, read, pieces = [], cjk.maps.io.fread, []
    statfs_free(fw, 64 * MB, asked)

    def fread(out, size, count, f, *_):
        got = read(out, size, count, f)
        if not asked:
            return got
        pieces.append(count)
        return got - 1  # the card gone part way
    fw.mock('fw_fread', fread)
    fw.fn('language_sync', None)()
    assert pieces == [1 << 16] and not fw.calls('fw_fwrite')
    assert cjk.files[CJK_COPY] == old and CJK_COPY + '.tmp' not in cjk.files


@pytest.mark.parametrize('failing', ['fw_fflush', 'fw_fclose'])
def test_a_cjk_copy_the_flash_fails_to_flush_or_close_leaves_the_old_copy_and_no_tmp(fw, cjk, failing):
    Config(fw)
    cjk_pack(cjk, sfnt() + b'22')
    old = cjk.files[CJK_COPY] = sfnt() + b'1'
    closed = cjk.maps.io.fclose

    def fclose(f, *_):
        tmp = cjk.maps.io.open[f][0].endswith('.tmp')
        closed(f)
        return -1 if tmp else 0  # the .tmp's alone: its last bytes never reached the flash
    fw.mock(failing, fclose if failing == 'fw_fclose' else lambda *_: -1)
    fw.fn('language_sync', None)()
    assert cjk.files[CJK_COPY] == old and CJK_COPY + '.tmp' not in cjk.files and not fw.calls('fw_rename')


@pytest.mark.parametrize('refused', [None, CJK_CARD, CJK_COPY + '.tmp'], ids=['copied', 'no card stream', 'no .tmp'])
def test_each_stream_a_cjk_copy_opens_is_closed_and_one_it_could_not_open_is_never_used(fw, cjk, refused):
    Config(fw)
    cjk_pack(cjk, sfnt() + b'c')
    asked, opened = [], cjk.maps.io.fopen
    statfs_free(fw, 64 * MB, asked)
    fw.mock('fw_fopen', lambda name, mode, *_: 0 if asked and C.string_at(name).decode() == refused else opened(name, mode))
    fw.fn('language_sync', None)()
    assert (CJK_COPY in cjk.files) == (refused is None) and CJK_COPY + '.tmp' not in cjk.files
    assert cjk.maps.io.open == {}
    assert all(args[0] for name in ('fw_fclose', 'fw_fflush', 'fw_fileno') for _, args in fw.calls(name))


def test_an_app_without_a_cjk_font_leaves_the_copy_alone(fw, cjk):
    Config(fw)
    cjk.pack('langs', {})
    cjk.files[CJK_COPY] = sfnt()
    fw.fn('language_sync', None)()
    assert cjk.files[CJK_COPY] == sfnt()


def test_sync_and_remove_leave_the_custom_cjk_font_alone(fw, cjk):
    Config(fw)
    cjk_pack(cjk, sfnt())
    custom = cjk.files[CJK_CUSTOM] = sfnt() + b'custom'
    fw.fn('language_sync', None)()
    assert cjk.files[CJK_CUSTOM] == custom and cjk.files[CJK_COPY] == sfnt()
    fw.fn('language_removed', None)()
    assert cjk.files[CJK_CUSTOM] == custom and CJK_COPY not in cjk.files


def test_remove_takes_the_cjk_copy_and_its_tmp(fw, cjk):
    cjk.pack('langs', {})
    cjk.files[CJK_COPY] = sfnt()
    cjk.files[CJK_COPY + '.tmp'] = b'x'
    fw.fn('language_removed', None)()
    assert CJK_COPY not in cjk.files and CJK_COPY + '.tmp' not in cjk.files


def test_a_sync_and_a_remove_each_hold_one_lock_across_their_files(fw, cjk):
    """The logo thread's sync and the App Store worker's can run at once: each writes or deletes only under the lock."""
    Config(fw)
    cjk_pack(cjk, sfnt())
    fw.fn('language_sync', None)()
    fw.fn('language_removed', None)()
    marks = {'fw_pthread_mutex_lock': '(', 'fw_pthread_mutex_unlock': ')', 'fw_rename': 'r', 'fw_unlink': 'u'}
    assert ''.join(marks.get(name, '') for name, _ in fw.calls()) == '(uur)(uuu)'
    assert len({args[0] for _, args in fw.calls('fw_pthread_mutex_lock')}) == 1


def cjk_font_in_use(fw, lang, copy=True):
    """script.c ringnav_font_glyph's CJK fallback: default's, bold's and classic-light's CJK characters from the pack's
    font, once, read at the first; the other faces keep their own. Returns (got, made, the pack's font name list)."""
    got, made = [], []
    stock, bold, light, other = (font(got, n) for n in ('default', 'bold', 'classic-light', 'other'))
    pack = font(got, 'cjk')
    fw.mock('font_manager', lambda *_: 0x1234)
    fw.mock('font_manager_get_font', lambda m, name, size, *_: C.addressof(stock))
    fw.mock('font_stb_create', lambda name, b, *_: made.append(C.string_at(name)) or C.addressof(pack))
    if copy:
        lang.files[CJK_COPY] = sfnt(n=(128 << 10) + 1)  # past a theme font's cap: CJK_FONT_BYTES holds
    Maps(fw, lang.files)
    return got, made, (stock, bold, light, other)


def test_a_cjk_character_default_lacks_is_drawn_from_the_packs_cjk_font(fw, lang):
    statfs_free(fw, 64 * MB)
    got, made, (stock, bold, light, other) = cjk_font_in_use(fw, lang)
    glyph = fw.fn('ringnav_font_glyph', C.c_int, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)
    g = C.create_string_buffer(32)
    for f, c, size in ((stock, 0x4e2d, 20), (bold, 0x4e2d, 20), (light, 0x4e2d, 24), (stock, 65, 20),
                       (other, 0x4e2d, 20), (stock, 0x416, 24)):
        assert glyph(C.addressof(f), c, size, g) == 0
    assert got == [('cjk', 0x4e2d, 20), ('cjk', 0x4e2d, 20), ('cjk', 0x4e2d, 24), ('default', 65, 20),
                   ('other', 0x4e2d, 20), ('default', 0x416, 24)]  # bold and classic-light hop to default, then the pack
    assert made == [b'q2-cjk']  # read at the first such character, once


@pytest.mark.parametrize('valid, pack', [(True, True), (True, False), (False, True)])
def test_a_valid_custom_cjk_font_takes_priority_over_the_pack(fw, lang, valid, pack):
    got, made, (stock, *_) = cjk_font_in_use(fw, lang, copy=pack)
    lang.files[CJK_CUSTOM] = sfnt() if valid else BAD_FONTS[2]
    glyph = fw.fn('ringnav_font_glyph', C.c_int, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)
    for _ in range(2):
        assert glyph(C.addressof(stock), 0x4e2d, 20, C.create_string_buffer(32)) == 0
    assert got == [('cjk', 0x4e2d, 20)] * 2
    assert made == [b'q2-cjk-custom' if valid else b'q2-cjk']


def test_without_the_packs_cjk_font_a_cjk_character_is_as_before(fw, lang):
    statfs_free(fw, 64 * MB)
    got, made, (stock, bold, light, other) = cjk_font_in_use(fw, lang, copy=False)
    glyph = fw.fn('ringnav_font_glyph', C.c_int, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)
    g = C.create_string_buffer(32)
    assert glyph(C.addressof(bold), 0x4e2d, 20, g) == 0 and glyph(C.addressof(stock), 0x4e2d, 20, g) == 0
    assert got == [('default', 0x4e2d, 20), ('default', 0x4e2d, 20)] and made == []


def test_a_cjk_font_copied_after_a_miss_is_read_at_the_next_character(fw, lang):
    """A miss is read once, not at each character; a copy language_sync puts in place is read at the next."""
    statfs_free(fw, 64 * MB)
    got, made, (stock, *_) = cjk_font_in_use(fw, lang, copy=False)
    glyph = fw.fn('ringnav_font_glyph', C.c_int, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)
    g = C.create_string_buffer(32)
    assert glyph(C.addressof(stock), 0x4e2d, 20, g) == 0 and glyph(C.addressof(stock), 0x4e2d, 20, g) == 0
    assert [C.string_at(c[1][0]) for c in fw.calls('fw_fopen')].count(CJK_COPY.encode()) == 1  # map_font's, the first only
    Config(fw)
    cjk_pack(lang, sfnt(n=(128 << 10) + 1))
    fw.fn('language_sync', None)()
    assert glyph(C.addressof(stock), 0x4e2d, 20, g) == 0 and glyph(C.addressof(stock), 0x4e2d, 20, g) == 0
    assert got == [('default', 0x4e2d, 20)] * 2 + [('cjk', 0x4e2d, 20)] * 2 and made == [b'q2-cjk']


def test_a_copy_put_in_place_while_the_miss_reads_is_read_at_the_next_character(fw, lang):
    """cjk_font takes cjk_gen before map_font: a copy cjk_sync renames in and counts while the miss looks is read next."""
    statfs_free(fw, 64 * MB)
    got, made, (stock, *_) = cjk_font_in_use(fw, lang, copy=False)
    maps, gen = Maps(fw, lang.files), C.c_uint.in_dll(fw.lib, 'cjk_gen')

    def copied_meanwhile(path, *a):
        if C.string_at(path) != CJK_COPY.encode() or CJK_COPY in lang.files:
            return maps.fopen(path, *a)
        lang.files[CJK_COPY] = sfnt()
        gen.value += 1
        return 0
    fw.mock('fw_fopen', copied_meanwhile)
    glyph = fw.fn('ringnav_font_glyph', C.c_int, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)
    g = C.create_string_buffer(32)
    assert glyph(C.addressof(stock), 0x4e2d, 20, g) == 0 and glyph(C.addressof(stock), 0x4e2d, 20, g) == 0
    assert got == [('default', 0x4e2d, 20), ('cjk', 0x4e2d, 20)] and made == [b'q2-cjk']


def test_the_cjk_font_is_mapped_at_the_length_of_the_file_it_opened(fw, lang):
    """A shorter copy renamed over the name just before the open is mapped at its own length, never the old one's."""
    statfs_free(fw, 64 * MB)
    got, made, (stock, *_) = cjk_font_in_use(fw, lang, copy=False)
    lang.files[CJK_COPY] = sfnt() + bytes(4096)
    maps = Maps(fw, lang.files)

    def renamed_then_opened(path, *a):
        lang.files[CJK_COPY] = sfnt()
        return maps.fopen(path, *a)
    fw.mock('fw_fopen', renamed_then_opened)
    glyph = fw.fn('ringnav_font_glyph', C.c_int, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)
    assert glyph(C.addressof(stock), 0x4e2d, 20, C.create_string_buffer(32)) == 0
    assert maps.lengths == [len(sfnt())] and got == [('cjk', 0x4e2d, 20)]


def test_a_sfnt_refused_cjk_font_is_never_drawn_from(fw, lang):
    statfs_free(fw, 64 * MB)
    got, made, (stock, *_) = cjk_font_in_use(fw, lang, copy=False)
    lang.files[CJK_COPY] = BAD_FONTS[2]
    glyph = fw.fn('ringnav_font_glyph', C.c_int, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)
    g = C.create_string_buffer(32)
    assert glyph(C.addressof(stock), 0x4e2d, 20, g) == 0
    assert got == [('default', 0x4e2d, 20)] and made == []


@pytest.mark.parametrize('c', [0x10ff, 0x1100, 0x11ff, 0x1200, 0x2e7f, 0x2e80, 0xfaff, 0xfb00, 0xffff, 0x10000,
                               0x1ffff, 0x20000, 0x3ffff, 0x40000, 0x4e2d, 0x4e2e, 65, 0x416])
def test_the_cjk_bitmap_is_read_at_each_code_point(fw, lang, c):
    """The host's CJK_DROPPED drops every third character of the blocks (host.py HOST_DROPPED): each code point in
    the bitmap's span, the blocks above it, and the ends either side, reads as its bit says."""
    statfs_free(fw, 64 * MB)
    got, made, (stock, *_) = cjk_font_in_use(fw, lang)
    glyph = fw.fn('ringnav_font_glyph', C.c_int, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)
    g = C.create_string_buffer(32)
    assert glyph(C.addressof(stock), c, 20, g) == 0
    assert got == [('cjk' if host.HOST_DROPPED(c) else 'default', c, 20)]
