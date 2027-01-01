"""patch/card_theme.c: a card theme's whole-file check and its three lines (accent, page colour, battery), the
card-to-flash copy at a mount, the failed-start guard, the accent's and the page's scheme row under the themes that take
them and the battery style in all four, the flip on a page, and the Display rows it sets."""
import ctypes as C
import hashlib
import random
import re

import pytest

import fuzz
import host
from conftest import O, Config, block, pod_value, rgba
from test_coverflow import ART, bgra, decoded, tex_rig
from test_coverflow import bitmap as cover
from test_coverflow import rgba as cover_pixels
from test_language import MB, statfs_free
from test_nav_display_library import Ui, appearance, button_of, readings, row_of, writes
from test_nav_display_library import picks as picker
from test_navigation import clock  # noqa: F401 (fixture)
from test_nav_loop import Clock, toasts
from test_system import Card, Mounts, logo_poll
from test_nav_painters import SETTING, mix
from test_nav_paint import WHITE, Canvas, bitmaps, channels, image_add, paint_bg, px, rgb_of, strings, style_color, system_bar, world  # noqa: F401 (bitmaps, world: fixtures)

SRC, DST = '/mnt/mmc/Q2Pod/theme.txt', '/mnt/data/q2pod-theme'
BAD, TRY, SEEN, PICK = DST + '.bad', DST + '.try', DST + '.seen', DST + '.pick'
THEMES = host.tools_theme.builtins()
INDEX = {t['id']: t['index'] for t in THEMES}
STOCK_RED, CRIMSON, IVORY = O['STOCK_RED'], O['CRIMSON'], O['MINIMAL_ACCENT']
STYLES = ('icon', 'percent', 'both', 'inside')


def theme_file(*lines, head=b'q2theme 1', end=b'end', nl=b'\n'):
    return nl.join([head, *lines, end]) + nl


AUBERGINE = theme_file(b'name Aubergine', b'author Q2 Pod', b'accent #c04a8a', b'color bg #1e1226', b'battery inside')


@pytest.fixture(scope='module')
def ct_fields(library):
    return host.offsets(library.parent/'card_theme.o', 'ct')


@pytest.fixture
def ct(fw, ct_fields):
    base = C.addressof(fw.var('card_theme__ct', C.c_char))
    return lambda name, ctype=C.c_uint: ctype.from_address(base + ct_fields[name])


def parse(fw, data):
    return fw.fn('card_theme__card_theme_parse', C.c_int, C.c_void_p, C.c_uint)(block(fw, data), len(data))


def luminance(c):
    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(c >> 16) + 0.7152 * lin(c >> 8 & 255) + 0.0722 * lin(c & 255)


def on_white(c):
    """WCAG's contrast ratio of white text on c."""
    return 1.05 / (luminance(c) + 0.05)


def tones(c):
    """Q2 Theme Studio's tones of an accent c: top, bottom, light, red, highlight."""
    light = mix(c, 0xffffff, 12, 100)
    neutral = max(light >> s & 255 for s in (0, 8, 16)) - min(light >> s & 255 for s in (0, 8, 16)) <= O['LIGHT_SPREAD']
    return [c, c, light, 0xd8d8d8 if neutral else light, light]


# The whole-file check and the parse
@pytest.mark.parametrize('data', [
    b'',
    b'q2theme 2\naccent #c04a8a\nend\n',  # a newer format
    b'q2theme 1 \naccent #c04a8a\nend\n',  # not the head exactly
    b'Q2theme 1\naccent #c04a8a\nend\n',
    b'q2theme 1\naccent #c04a8a\n',  # cut off before its end
    b'q2theme 1\naccent #c04a8a\nend\nbattery both\n',  # end not last
    b'q2theme 1\naccent #c04a8a\nen',
    b'q2theme 1\naccent #c04a8a\0\nend\n',  # an embedded NUL
    b'\xef\xbb\xbf\xef\xbb\xbfq2theme 1\nend\n',  # one BOM only
    b'q2theme 1end\n',
    AUBERGINE + b'\n \t\n',  # a line of spaces after end isn't an empty one
    AUBERGINE[:-1] + b' \n',
    AUBERGINE[:-1] + b'\r\r\n',
])
def test_a_file_not_whole_is_refused_whole(fw, ct, data):
    assert parse(fw, data) == 0 and ct('accent').value == ct('bg').value == 0 and ct('battery', C.c_int).value == 0


@pytest.mark.parametrize('data', [
    AUBERGINE,
    b'\xef\xbb\xbf' + AUBERGINE,  # a BOM, as a hand-saved file has it
    AUBERGINE.replace(b'\n', b'\r\n'),
    AUBERGINE + b'\n\r\n\n',  # empty lines after end
    AUBERGINE[:-1],  # no line end after end
    AUBERGINE[:-1] + b'\r',
    theme_file(b'accent #C04A8A', b'battery inside'),  # upper-case hex
])
def test_a_whole_file_gives_its_accent_and_battery(fw, ct, data):
    assert parse(fw, data) == 1
    assert ct('accent').value == 1 << 24 | 0xc04a8a and ct('battery', C.c_int).value == 1 + STYLES.index('inside')
    assert ct('bg').value == (1 << 24 | 0x1e1226 if b'color' in data else 0)


@pytest.mark.parametrize('line', [b'accent c04a8a', b'accent xc04a8a', b'accent #c04a8', b'accent #c04a8a0', b'accent #c04g8a',
                                  b'accent #c04a8a x', b'accentx #c04a8a', b'accent#c04a8a', b'accent', b'battery', b'battery Both',
                                  b'battery both inside', b'battery full', b'batteryboth', b'batteries both',
                                  # only as the Studio writes them: no tab, no leading, trailing or second space
                                  b'  accent\t#C04A8A  ', b' accent #c04a8a', b'accent\t#c04a8a', b'accent  #c04a8a',
                                  b'accent #c04a8a ', b'battery   inside', b' battery inside', b'battery\tinside',
                                  b'battery inside ', b'battery inside\t',
                                  b'accent #c04a8a\r\r', b'accent #c04a8a\rx', b'battery inside\r\r',  # a CR not before its LF
                                  b'color  bg #1e1226', b'color bg  #1e1226', b'color fg #1e1226', b'color bg #12345',
                                  b'color bg #1234567', b'color bg #1e1226 ', b'color\tbg #1e1226', b'color bg\t#1e1226',
                                  b' color bg #1e1226', b'color bg 1e1226', b'colour bg #1e1226', b'color bg #1e1226\r\r',
                                  b'color bg', b'color #1e1226'])
def test_a_line_out_of_shape_is_skipped(fw, ct, line):
    assert parse(fw, theme_file(line)) == 1 and ct('accent').value == ct('bg').value == 0 and ct('battery', C.c_int).value == 0


@pytest.mark.parametrize('nl', [b'\n', b'\r\n'])
@pytest.mark.parametrize('line, bg', [(b'color bg #1e1226', 0x1e1226), (b'color bg #1E1226', 0x1e1226), (b'color bg #aBcDeF', 0xabcdef)])
def test_the_page_colour_is_read_as_the_studio_writes_it(fw, ct, nl, line, bg):
    assert parse(fw, theme_file(b'color bg #000000', line, b'color bg #12345', nl=nl)) == 1  # the last whole one
    assert ct('bg').value == 1 << 24 | bg and ct('accent').value == 0


def studio(data):
    """What Q2 Theme Studio's own reader (parse, docs/core.js) takes from a file: its accent, page colour and battery
    style, or None where it refuses the file."""
    text = data.decode('latin-1').removeprefix('\xef\xbb\xbf')
    lines = [line.removesuffix('\r') for line in text.split('\n')]
    while lines and lines[-1] == '': lines.pop()
    if len(lines) < 2 or lines[0] != 'q2theme 1' or lines[-1] != 'end': return None
    accent = bg = battery = 0
    for line in lines[1:-1]:
        word, *rest = line.split(' ')
        if word == 'accent' and len(rest) == 1 and re.fullmatch('#[0-9a-fA-F]{6}', rest[0]): accent = 1 << 24 | int(rest[0][1:], 16)
        if word == 'color' and len(rest) == 2 and rest[0] == 'bg' and re.fullmatch('#[0-9a-fA-F]{6}', rest[1]):
            bg = 1 << 24 | int(rest[1][1:], 16)
        if word == 'battery' and len(rest) == 1 and rest[0] in STYLES: battery = 1 + STYLES.index(rest[0])
    return accent, bg, battery


def test_the_parse_takes_what_the_studios_reader_takes(fw, ct):
    rng = random.Random(1)
    heads = [b'q2theme 1', b'q2theme 1', b'q2theme 1', b'\xef\xbb\xbfq2theme 1', b'q2theme 1 ', b'q2theme 2', b'']
    lines = [b'accent #c04a8a', b'accent #C04A8A', b'accent #c04a8', b'accent #c04a8a0', b'accent  #c04a8a', b'accent #c04a8a ',
             b' accent #c04a8a', b'accent\t#c04a8a', b'accent #c04a8a\rx', b'battery inside', b'battery both', b'battery icon',
             b'battery percent', b'battery bothx', b'battery  both', b'battery both ', b'battery', b'name A', b'color bg #1e1226',
             b'color bg #1E1226', b'color  bg #1e1226', b'color bg  #1e1226', b'color fg #1e1226', b'color bg #12345',
             b'color\tbg #1e1226', b'color bg #1e1226 ', b'end', b'q2theme 1', b'', b' ', b'\xa0accent #c04a8a',
             b'accent #c04a8a\xa0']
    ends = [b'\n', b'\n', b'\n', b'\r\n', b'\r\n', b'\r', b'\r\r\n', b'\n\n', b' \n', b'\t\n', b'']
    tails = [b'end', b'end', b'end', b'end ', b'End', b'', b'end\n ', b'end\n\x0c']
    seen = set()
    for _ in range(12000):
        parts = [rng.choice(heads), *rng.choices(lines, k=rng.randrange(9)), rng.choice(tails)]
        data = b''.join(part + rng.choice(ends) for part in parts)
        want = studio(data)
        seen.add(want)
        got = (ct('accent').value, ct('bg').value, ct('battery', C.c_int).value) if parse(fw, data) else None
        assert got == want, data
    assert len(seen) == 21  # refused, and each of accent or none and page colour or none with a style or none


def test_a_hex_digit_is_one_of_22_bytes(fw, ct):
    for byte in range(1, 256):
        parse(fw, theme_file(b'accent #12345' + bytes([byte])))
        want = int(chr(byte), 16) if chr(byte) in '0123456789abcdefABCDEF' else None
        assert ct('accent').value == (0 if want is None else 1 << 24 | 0x123450 | want), byte


def test_every_other_line_is_skipped_and_the_last_of_each_counts(fw, ct):
    data = theme_file(b'name A very long name', b'author Me', b'accent #112233', b'color bg #ffffff', b'home rows 40',
                      b'homeart 5 jg', b'page playing_page', b'hide btn_x', b'move view 1 2', b'size view 3 4', b'font v 9',
                      b'text v some words here', b'tint v #ffffff', b'future verb', b'battery icon', b'accent #445566',
                      b'battery percent')
    assert parse(fw, data) == 1
    assert ct('accent').value == 1 << 24 | 0x445566 and ct('battery', C.c_int).value == 1 + STYLES.index('percent')
    assert ct('bg').value == 1 << 24 | 0xffffff


def test_fuzz_card_theme(fw, ct):
    """card_theme_parse over damaged files, as card_theme_load hands it the copy: a heap block of exactly its bytes and
    read_all's NUL. It comes back, and what it keeps is one of the four styles, an accent or none and a page colour or
    none."""
    seeds = [AUBERGINE, b'\xef\xbb\xbf' + AUBERGINE.replace(b'\n', b'\r\n'), theme_file(b'battery both', b'accent #FFFFFF'),
             theme_file(), theme_file(b'page playing_page', b'hide img_cover', b'move scrlabel_title -12 99999',
                                      b'size label_ipod_album 100 30', b'font scrlabel_artist 30', b'page saverscreen_page',
                                      b'move img_slide 5 9', b'hide clock_time', b'page home_page', b'hide btn_playing',
                                      'text btn_folder Álbumes'.encode(), b'font btn_settings 24', b'homeart 12 jgj')]
    for data in fuzz.cases('card_theme', seeds):
        assert parse(fw, data) in (0, 1)
        accent, bg, battery = ct('accent').value, ct('bg').value, ct('battery', C.c_int).value
        assert 0 <= battery <= 4 and (accent == 0 or accent >> 24 == 1) and (bg == 0 or bg >> 24 == 1)


# The copy at a card mount (logo_sync's thread)
def sync(fw):
    fw.fn('card_theme_sync', None)()


def said(fw, seen):
    """card_theme_poll's toast, if any."""
    before = len(seen)
    fw.fn('card_theme_poll', None)()
    return seen[before].decode() if len(seen) > before else None


@pytest.fixture
def card(fw):
    Clock(fw)
    return Card(fw, {})


def test_a_whole_file_is_saved_once(fw, card):
    seen = toasts(fw)
    card.files[SRC] = AUBERGINE
    sync(fw)
    assert card.files[DST] == AUBERGINE and DST + '.tmp' not in card.files
    assert said(fw, seen) == 'Theme saved. Restart to apply'
    opened = len(fw.calls('fw_fopen'))
    sync(fw)
    assert [C.string_at(c[1][1]) for c in fw.calls('fw_fopen')[opened:]] == [b'rb', b'rb']  # read both, wrote nothing
    assert said(fw, seen) is None


def test_a_bom_is_kept_in_the_copy(fw, card):
    card.files[SRC] = b'\xef\xbb\xbf' + AUBERGINE
    sync(fw)
    assert card.files[DST] == card.files[SRC]


@pytest.mark.parametrize('there', [(DST, BAD, TRY, SEEN), (DST,), (BAD,)])
def test_no_file_on_a_mounted_card_removes_the_copy_and_its_marks(fw, card, there):
    seen = toasts(fw)
    Mounts(fw, card)
    card.files.update({f: AUBERGINE for f in there})
    sync(fw)
    assert not {DST, BAD, TRY, SEEN} & set(card.files)
    assert said(fw, seen) == 'Theme removed. Restart to finish'
    opened = len(fw.calls('fw_fopen'))
    sync(fw)
    assert said(fw, seen) is None
    assert [C.string_at(c[1][0]) for c in fw.calls('fw_fopen')[opened:]] == [b'/proc/mounts']  # nothing else read


@pytest.mark.parametrize('mounted, eio', [(True, True), (False, False), (False, True)])
def test_a_card_theme_not_seen_keeps_the_copy(fw, card, mounted, eio):
    """Only a mounted card whose file answers ENOENT takes the copy away: not another error, nor a card gone since the
    mount."""
    seen = toasts(fw)
    Mounts(fw, card, mounted)
    card.files.update({DST: AUBERGINE, BAD: AUBERGINE})
    card.fail_open = 5 if eio else 0
    sync(fw)
    assert card.files[DST] == card.files[BAD] == AUBERGINE and said(fw, seen) is None


def test_with_no_card_mounted_nothing_is_touched(fw, card):
    card.files[DST] = AUBERGINE
    Mounts(fw, card, mounted=False)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    logo_poll(fw)
    assert card.files[DST] == AUBERGINE


def test_the_mount_syncs_it_with_the_logo(fw, card):
    card.files[SRC] = AUBERGINE
    Mounts(fw, card)
    fw.var('g_backlight_status', C.c_ubyte).value = 1
    logo_poll(fw)
    assert card.files[DST] == AUBERGINE


def test_a_refused_file_keeps_the_copy_and_is_told_once(fw, card):
    seen = toasts(fw)
    card.files.update({SRC: b'not a theme', DST: AUBERGINE})
    sync(fw)
    assert card.files[DST] == AUBERGINE and said(fw, seen) == "Theme file can't be used"
    sync(fw)
    assert said(fw, seen) is None  # the same file at the next mount
    card.files[SRC] = b'q2theme 1\naccent #000000\n'  # another: another size
    sync(fw)
    assert said(fw, seen) == "Theme file can't be used"
    card.files[SRC] = AUBERGINE  # a good one forgets the refused
    sync(fw)
    assert SEEN not in card.files


def test_the_set_aside_bytes_are_not_copied_back(fw, card):
    seen = toasts(fw)
    card.files.update({SRC: AUBERGINE, BAD: AUBERGINE})
    sync(fw)
    assert DST not in card.files and card.files[BAD] == AUBERGINE and said(fw, seen) is None
    card.files[SRC] = theme_file(b'accent #112233')  # changed bytes: a new try, the marks gone
    card.files[TRY] = b'2'
    sync(fw)
    assert card.files[DST] == card.files[SRC] and BAD not in card.files and TRY not in card.files


def test_over_16_kb_is_refused_at_the_mount_and_at_the_start(fw, card, ct):
    seen = toasts(fw)
    big = b'q2theme 1\naccent #c04a8a\nend'.ljust(16384, b'\n')  # exactly 16 KB: taken
    card.files[SRC] = big
    sync(fw)
    assert card.files[DST] == big and said(fw, seen) == 'Theme saved. Restart to apply'
    card.files[SRC] = big + b'\n'  # over, though only an empty line
    sync(fw)
    assert card.files[DST] == big and said(fw, seen) == "Theme file can't be used"
    card.files[DST] = big + b'\n'
    start(fw)
    assert ct('accent').value == 0 and TRY not in card.files


def test_a_save_that_fails_says_so_and_leaves_no_tmp(fw, card):
    seen = toasts(fw)
    card.files[SRC], card.fail_rename = AUBERGINE, True
    sync(fw)
    assert DST not in card.files and DST + '.tmp' not in card.files and said(fw, seen) == 'Could not save theme'


# The start: the guard and the accent
def start(fw, **config):
    Config(fw, **{k: str(v).encode() for k, v in config.items()})
    return fw.fn('accent', C.c_int)()


def test_the_count_is_written_before_the_theme_is_used_and_cleared_after_15_s(fw, card, ct):
    clock = Clock(fw)
    card.files[DST] = AUBERGINE
    start(fw)
    assert card.files[TRY] == b'1' and ct('accent').value
    clock.now += 14000
    fw.fn('card_theme_poll', None)()
    assert TRY in card.files
    clock.now += 1001  # 15 s from the start's time (made odd: 0 is none)
    fw.fn('card_theme_poll', None)()
    assert TRY not in card.files and ct('try_at').value == 0


def test_the_power_poll_clears_the_count_and_says_the_note(fw, card):
    clock, seen = Clock(fw), toasts(fw)
    card.files[DST] = AUBERGINE
    start(fw)
    card.files[SRC] = b'not a theme'
    sync(fw)  # a note waiting
    clock.now += 15001
    fw.fn('power_poll', None)()
    assert TRY not in card.files and b"Theme file can't be used" in seen


def test_a_clean_end_clears_the_count(fw, card):
    card.files[DST] = AUBERGINE
    start(fw)
    fw.fn('ringnav_clean_end', None)()
    assert TRY not in card.files


def test_a_count_from_one_failed_start_goes_on(fw, card, ct):
    card.files.update({DST: AUBERGINE, TRY: b'1'})
    start(fw)
    assert card.files[TRY] == b'2' and ct('accent').value


def test_the_second_failed_start_sets_the_theme_aside(fw, card, ct):
    seen = toasts(fw)
    card.files.update({DST: AUBERGINE, TRY: b'2'})
    start(fw, BATTERY=0)
    assert card.files[BAD] == AUBERGINE and DST not in card.files and TRY not in card.files
    assert ct('accent').value == 0 and fw.fn('ipod_battery', C.c_int)() == 0
    assert said(fw, seen) == 'Theme turned off after a failed start'


@pytest.mark.parametrize('pick', [False, True])
def test_a_theme_turned_off_after_failed_starts_leaves_no_blur_on(fw, card, pick):
    lines = b'color bg #123456', b'blur on', b'blur dim 40', b'coverflow blur on', b'popup blur on', b'full cover on'
    theme = theme_file(b'name Slate', b'base compact', *lines) if pick else theme_file(*lines)
    keys = 'POD_BLUR', 'POD_CF_BLUR', 'POD_POPUP_BLUR', 'POD_FULL_COVER'
    card.files.update({PICK if pick else DST: theme, TRY: b'2'})
    start(fw, THEME=INDEX['compact'], **({'THEME_ID': 'slate'} if pick else {}))
    assert TRY not in card.files and [pod_value(fw, k) for k in keys] == [0, 0, 0, 0]
    assert fw.fn('card_theme_blur_dim', C.c_int)() == -1


def test_a_start_that_cant_keep_count_runs_without_the_theme(fw, card, ct):
    card.files[DST], card.fail_rename = AUBERGINE, True
    start(fw, BATTERY=0)
    assert ct('accent').value == 0 and fw.fn('ipod_battery', C.c_int)() == 0 and TRY + '.tmp' not in card.files


def test_a_file_with_nothing_to_apply_is_not_counted(fw, card):
    card.files[DST] = theme_file(b'name Only a name')
    start(fw)
    assert TRY not in card.files


def test_a_page_colour_alone_is_counted(fw, card):
    card.files[DST] = theme_file(b'name Only a page', b'color bg #123456')
    start(fw)
    assert card.files[TRY] == b'1'


@pytest.mark.parametrize('line', [b'accent #c04a8a', b'color bg #1e1226'])
@pytest.mark.parametrize('theme', ['classic-light', 'classic-modern'])
@pytest.mark.parametrize('tried', [None, b'2'])  # a first start, or one after two failed ones
def test_under_classic_an_accent_or_a_page_alone_is_not_counted(fw, card, ct, line, theme, tried):
    seen = toasts(fw)
    card.files[DST] = theme_file(line)
    if tried:
        card.files[TRY] = tried
    start(fw, THEME=INDEX[theme])
    assert card.files.get(TRY) == tried and BAD not in card.files and ct('accent').value == ct('bg').value == 0
    assert card.files[DST] == theme_file(line) and said(fw, seen) is None


@pytest.mark.parametrize('theme', ['classic-light', 'classic-modern'])
def test_under_classic_an_accent_with_a_battery_is_counted(fw, card, theme):
    card.files[DST] = theme_file(b'accent #c04a8a', b'battery icon')
    start(fw, THEME=INDEX[theme])
    assert card.files[TRY] == b'1'


def scheme(fw):
    """scheme()'s tones and flags (scheme_t: the tones pointer, then flags) and its fill."""
    s = fw.fn('scheme', C.c_void_p)()
    return list((C.c_uint * 5).from_address(C.c_void_p.from_address(s).value or 0)), C.c_ubyte.from_address(s + 8).value, s


def card_start(fw, card, accent=b'#c04a8a', **config):
    card.files[DST] = theme_file(b'accent ' + accent, b'battery both')
    start(fw, **config)


@pytest.mark.parametrize('theme', ['minimal', 'modern', 'compact'])
@pytest.mark.parametrize('light', [0, 1])
def test_a_card_colour_theme_takes_the_accent_in_either_half(fw, card, st, theme, light):
    card_start(fw, card, THEME=INDEX[theme], LIGHT=light)
    want = tones(0xc04a8a)
    assert scheme(fw)[:2] == (want, 0)
    a = fw.fn('accent', C.c_int)()
    accent_map = fw.fn('accent_map', C.c_uint, C.c_uint, C.c_int, C.c_int)
    assert accent_map(rgba(STOCK_RED), a, 3) == rgba(want[3])
    tone = fw.fn('accent_tone', C.c_uint, C.c_int)
    assert [tone(i) for i in range(5)] == want
    assert fw.fn('navigation__tones_of', C.POINTER(C.c_uint * 5), C.c_int)(a).contents[:] == want


@pytest.mark.parametrize('light', [0, 1])
def test_a_red_accents_own_tone_is_not_mapped_again(fw, card, light):
    card_start(fw, card, b'#e8123f', THEME=INDEX['minimal'], LIGHT=light)
    light_tone = tones(0xe8123f)[2]
    accent_map = fw.fn('accent_map', C.c_uint, C.c_uint, C.c_int, C.c_int)
    assert accent_map(rgba(light_tone), fw.fn('accent', C.c_int)(), 2) == rgba(light_tone)


def test_a_grey_accents_silver_still_flips_in_the_light_half(fw, card):
    card_start(fw, card, b'#8c8c8c', THEME=INDEX['minimal'], LIGHT=1)
    accent_map = fw.fn('accent_map', C.c_uint, C.c_uint, C.c_int, C.c_int)
    got = accent_map(rgba(0xd8d8d8), fw.fn('accent', C.c_int)(), 2)
    assert got == fw.fn('ui_ink', C.c_uint, C.c_uint)(rgba(0xd8d8d8)) != rgba(0xd8d8d8)


@pytest.mark.parametrize('stored', [dict(MINIMAL_ACCENT=IVORY), dict(MINIMAL_ACCENT=CRIMSON), dict(THEME=2, ACCENT=CRIMSON),
                                    dict(THEME=2, ACCENT=O['CUSTOM_ACCENT'], ACCENT_R=255, ACCENT_G=187, ACCENT_B=221)])
def test_ivorys_card_and_crimsons_reds_give_way_to_the_accent(fw, card, stored):
    card_start(fw, card, **stored)
    assert scheme(fw)[1] == 0
    tone = fw.fn('accent_tone', C.c_uint, C.c_int)
    assert tone(2) == tones(0xc04a8a)[2]  # not Ivory's fill
    accent_map = fw.fn('accent_map', C.c_uint, C.c_uint, C.c_int, C.c_int)
    assert accent_map(rgba(STOCK_RED), fw.fn('accent', C.c_int)(), 3) == rgba(tones(0xc04a8a)[3])  # not Crimson's own


@pytest.mark.parametrize('light', [0, 1])
@pytest.mark.parametrize('theme', ['classic-light', 'classic-modern'])
def test_classic_and_classic_modern_keep_their_colours(fw, card, ct, scheme_at, theme, light):
    card.files[DST] = AUBERGINE
    start(fw, THEME=INDEX[theme], LIGHT=light)
    s = fw.fn('scheme', C.c_void_p)()
    assert s != C.addressof(ct('row', C.c_char))  # never the card's copy
    a = fw.fn('accent', C.c_int)()
    t = next(x for x in THEMES if x['id'] == theme)
    assert a == host.tools_theme.accent_default(t)
    assert scheme(fw)[0] != tones(0xc04a8a)
    assert fw.fn('ipod_light', C.c_int)() == light
    paper = C.c_uint.from_address(fw.fn('theme_engine__light_row', C.c_void_p)() + scheme_at['paper']).value
    assert fw.fn('flip', C.c_uint, C.c_uint)(0xff000000) == rgba(paper)  # the theme's own light paper


def own_row(fw, library, scheme_at):
    """The live theme's own dark row for the stored accent: theme_t.schemes[accent()]."""
    at = host.offsets(library.parent/'theme_engine.o', 'theme_t')['schemes']
    return C.c_void_p.from_address(fw.fn('theme', C.c_void_p)() + at).value + \
        fw.fn('accent', C.c_int)() * (scheme_at['label'] + C.sizeof(C.c_void_p))  # label: scheme_t's last field


@pytest.mark.parametrize('theme', ['classic-light', 'classic-modern'])
def test_nothing_but_the_battery_under_a_theme_without_the_flag(fw, library, card, ct, st, ct_fields, scheme_at, theme):
    clock = Clock(fw)
    card.files[DST] = AUBERGINE
    start(fw, THEME=INDEX[theme])
    clock.now += 15001
    fw.fn('card_theme_poll', None)()  # the count off: try_at back to 0
    assert fw.fn('scheme', C.c_void_p)() == own_row(fw, library, scheme_at)
    size = ct_fields['row'] + scheme_at['label'] + C.sizeof(C.c_void_p)  # row, a scheme_t (label last), is ct's last
    raw = bytearray(C.string_at(C.addressof(ct('accent', C.c_char)) - ct_fields['accent'], size))
    battery = ct_fields['battery']
    assert int.from_bytes(raw[battery:battery + 4], 'little') == 1 + STYLES.index('inside')
    raw[battery:battery + 4] = bytes(4)
    assert raw == bytes(size) and st('card_page').value == 0


def test_the_row_follows_a_theme_pick_and_light_mode(fw, card, st):
    def fill():  # scheme_t.fill, after tones, flags and mode: each theme's own row's
        return C.c_uint.from_address(fw.fn('scheme', C.c_void_p)() + 12).value
    card_start(fw, card, THEME=INDEX['minimal'])
    minimal = scheme(fw), fill()
    st('theme').value = INDEX['modern']
    modern = scheme(fw), fill()
    assert modern[0][:2] == minimal[0][:2] == (tones(0xc04a8a), 0)
    assert minimal[1] == O['MINIMAL_FILL'] and modern[1] == 0
    st('light').value = 1
    assert scheme(fw)[:2] == (tones(0xc04a8a), 0)  # a pick into Classic restarts: settings_read again


def top(ct):
    """The accent's first tone, as load built it."""
    return ct('tones').value


def five(ct):
    """The accent's five tones, as load built them."""
    return ct('tones', C.c_uint * 5)[:]


def test_an_accent_white_text_cant_be_read_on_is_darkened_to_3_to_1(fw, card, ct):
    Config(fw)
    load = fw.fn('card_theme_load', None)
    samples = [0xffffff, 0xfefefe, 0xffff00, 0x00ffff, 0xff00ff, 0xd8d8d8, 0x7fff00, 0xff8000, 0x808080, 0x1e90ff]
    samples += [r << 16 | g << 8 | b for r in range(0, 256, 51) for g in range(0, 256, 51) for b in range(0, 256, 51)]
    for rgb in samples:
        card.files[DST] = theme_file(b'accent #%06x' % rgb)
        card.files.pop(TRY, None)
        load()
        got = top(ct)
        assert five(ct) == tones(got), hex(rgb)
        assert on_white(got) >= 3, hex(rgb)
        if on_white(rgb) >= 3.25:  # readable already: as it is
            assert got == rgb, hex(rgb)
        assert all((got >> s & 255) <= (rgb >> s & 255) for s in (0, 8, 16))  # only ever darker


# Q2 Theme Studio's sample themes (studio/themes/*.txt), line for line
SAMPLES = {
    'aubergine': (b'Aubergine', 0xc04a8a, 0x1e1226, 'inside'),
    'deep-sea': (b'Deep Sea', 0x13838d, 0x0c1f2c, 'both'),
    'ember': (b'Ember', 0xc45400, 0x1c1210, 'percent'),
    'forest': (b'Forest', 0x647f34, 0x12241a, 'both'),
    'midnight': (b'Midnight', 0x2a6ad8, 0x101820, 'percent'),
    'paper': (b'Paper', 0x903868, 0xf4efe6, 'percent'),
}


@pytest.mark.parametrize('theme', ['minimal', 'modern', 'compact'])
@pytest.mark.parametrize('name', SAMPLES)
def test_the_studios_samples_are_used_as_they_are(fw, card, ct, scheme_at, theme, name, st):
    """Each sample's accent, page colour, half and ink: the file's own, as the Studio shows it."""
    title, accent, bg, battery = SAMPLES[name]
    card.files[DST] = theme_file(b'name ' + title, b'author Q2 Pod', b'accent #%06x' % accent, b'color bg #%06x' % bg,
                                 b'battery ' + battery.encode())
    start(fw, THEME=INDEX[theme])
    assert top(ct) == accent and ct('battery', C.c_int).value == 1 + STYLES.index(battery)
    light = studio_ink(bg) != 0xffffff
    assert ct('bg').value == 1 << 24 | bg and st('card_page').value == 1 + light
    assert fw.fn('ipod_light', C.c_int)() == light
    assert paper_ink(fw, scheme_at) == (bg, studio_ink(bg)) and scheme(fw)[0] == tones(accent)


# The battery
@pytest.mark.parametrize('style', STYLES)
@pytest.mark.parametrize('theme', ['minimal', 'modern'])
def test_each_style_is_the_battery_in_minimal_and_modern(fw, card, theme, style):
    card.files[DST] = theme_file(b'battery ' + style.encode())
    start(fw, THEME=INDEX[theme], BATTERY=0)
    assert fw.fn('ipod_battery', C.c_int)() == STYLES.index(style)


@pytest.mark.parametrize('theme', ['classic-light', 'classic-modern'])
@pytest.mark.parametrize('style, shown', [('icon', 'icon'), ('percent', 'percent'), ('both', 'inside'), ('inside', 'inside')])
def test_classic_reads_both_as_its_own_default(fw, card, theme, style, shown):
    card.files[DST] = theme_file(b'battery ' + style.encode())
    start(fw, THEME=INDEX[theme], BATTERY=1)
    assert fw.fn('ipod_battery', C.c_int)() == STYLES.index(shown)


# The Display rows
def labels(page, *titles):
    """The rows' readings, title: value, as a theme with values of their own (Classic's set_text) splits them too."""
    return [': '.join(filter(None, row_of(button_of(page.view(), t).labels()[0]))) for t in titles]


@pytest.mark.parametrize('theme', ['minimal', 'modern'])
def test_the_rows_say_the_card_theme_sets_them_and_a_press_changes_nothing(fw, card, theme):
    card.files[DST] = AUBERGINE
    ui = Ui(fw)
    seen = toasts(fw)
    page = appearance(fw, ui, THEME=str(INDEX[theme]).encode(), BATTERY=b'0')
    assert labels(page, 'Accent', 'Light Mode') == ['Accent: Theme', 'Light Mode: Theme']
    for title in ('Accent', 'Light Mode', 'Status Bar', 'Battery'):
        ui.click(button_of(page.view(), title))
        if title != 'Status Bar':
            assert seen[-1] == b'Set by theme'
    assert writes(fw) == [] and not fw.calls('toolsWriteConfig')
    assert labels(page, 'Battery') == ['Battery: Theme']
    assert fw.fn('ipod_battery', C.c_int)() == STYLES.index('inside')


def test_a_card_theme_leaves_the_rows_it_doesn_t_set_to_their_owner(fw, card):
    """docs/internals.md: only Accent, Light Mode and Battery can be the theme's."""
    card.files[DST] = AUBERGINE
    ui, seen = Ui(fw), toasts(fw)
    page = appearance(fw, ui, THEME=str(INDEX['minimal']).encode(), ROUNDED=b'0')
    assert labels(page, 'Rounded Corners') == ['Rounded Corners: Off']
    ui.click(button_of(page.view(), 'Rounded Corners'))
    assert not seen and writes(fw) == [('ROUNDED', 1)] and labels(page, 'Rounded Corners') == ['Rounded Corners: On']


def test_a_card_theme_with_no_battery_line_keeps_the_owner_s_style(fw, card):
    card.files[DST] = theme_file(b'name Plain', b'accent #c04a8a')
    start(fw, BATTERY=STYLES.index('percent'))
    assert fw.fn('card_theme_on', C.c_int)() == 1 and fw.fn('ipod_battery', C.c_int)() == STYLES.index('percent')


@pytest.mark.parametrize('mode, saved, page_name, after_bar', [
    (b'left', 1, b'playing_page', 33),
    (b'centred', 0, b'playing_page_stock', 16),
    (b'left', 2, b'playing_page', 61),  # old Centred 1.x keeps its three switches
])
def test_a_theme_can_lock_only_the_playing_layout(fw, card, mode, saved, page_name, after_bar):
    card.files[DST] = theme_file(b'playing lock ' + mode, b'playing slide 0 0 30 40', nl=b'\r\n')
    ui, seen = Ui(fw), toasts(fw)
    page = appearance(fw, ui, 'Now Playing', THEME=str(INDEX['modern']).encode(), NPCENTRED=str(saved).encode())
    assert card.files[TRY] == b'1' and fw.fn('card_theme_on', C.c_int)() == 1
    assert fw.fn('np_page', C.c_char_p)() == page_name
    assert labels(page, 'Layout') == ['Layout: ' + mode.decode().title()]
    assert button_of(page.view(), 'Fade Buttons').parent.visible == (mode == b'centred')
    ui.click(button_of(page.view(), 'Layout'))
    assert seen[-1] == b'Set by theme' and writes(fw) == []
    ui.click(button_of(page.view(), 'Show Status Bar'))
    assert writes(fw) == [('NPCENTRED', after_bar)]
    assert fw.fn('np_layout', C.c_int)() == (mode == b'centred')
    del card.files[DST]
    fw.fn('card_theme_load', None)()
    assert fw.fn('np_options', C.c_int)() == after_bar


@pytest.mark.parametrize('bar, saved', [('off', 16), ('on', 32)])
def test_a_theme_can_set_the_bar_across_layouts_without_saving_either_bar_choice(fw, card, bar, saved):
    card.files[DST] = theme_file(b'playing bar ' + bar.encode(), nl=b'\r\n')
    ui, seen = Ui(fw), toasts(fw)
    page = appearance(fw, ui, 'Now Playing', THEME=b'%d' % INDEX['modern'], NPCENTRED=b'%d' % saved)
    assert card.files[TRY] == b'1'
    for layout in ('Left', 'Centred'):
        if layout == 'Centred':
            ui.click(button_of(page.view(), 'Layout'))
        rows = readings(page.view())
        assert (rows['Layout'], rows['Show Status Bar']) == (layout, bar.title())
        ui.click(button_of(page.view(), 'Show Status Bar'))
        assert seen[-1] == b'Set by theme'
    assert fw.fn('np_page', C.c_char_p)() == (b'playing_page_bar' if bar == 'on' else b'playing_page_stock')
    ui.click(button_of(page.view(), 'Fade Buttons'))
    assert writes(fw) == [('NPCENTRED', saved | 1), ('NPCENTRED', saved | 5)]
    del card.files[DST]
    fw.fn('card_theme_load', None)()
    assert fw.fn('np_options', C.c_int)() == (saved | 5)


@pytest.mark.parametrize('line', [b'playing left', b'playing lock', b'playing lock  left', b'playing lock left ',
                                  b'playing bar', b'playing bar auto', b'playing bar on ',
                                  b'playing state', b'playing state auto', b'playing state off '])
def test_a_preset_or_incomplete_lock_leaves_the_layout_alone(fw, card, line):
    card.files[DST] = theme_file(line)
    start(fw, THEME=INDEX['minimal'], NPCENTRED=1)
    assert fw.fn('np_layout', C.c_int)() == 1 and TRY not in card.files


@pytest.mark.parametrize('lines, base, want', [
    ((b'playing state off',), 255, 0),
    ((b'playing state on',), 0, 255),
    ((b'playing state off', b'playing state on'), 0, 255),
    ((b'playing state on', b'playing state off'), 255, 0),
    ((b'playing state off', b'playing state on '), 255, 0),
    ((), 255, 255),
    ((), 0, 0),
])
def test_playing_state_overrides_the_themes_art_glyph_opacity(fw, card, lines, base, want):
    card.files[DST] = theme_file(*lines, nl=b'\r\n')
    start(fw, THEME=INDEX['modern'])
    assert fw.fn('card_theme_state_op', C.c_int, C.c_int)(base) == want
    if lines:
        assert card.files[TRY] == b'1' and fw.fn('card_theme_on', C.c_int)() == 1
    else:
        assert TRY not in card.files and fw.fn('card_theme_on', C.c_int)() == 0
    del card.files[DST]
    fw.fn('card_theme_load', None)()
    assert fw.fn('card_theme_state_op', C.c_int, C.c_int)(base) == base


@pytest.mark.parametrize('theme', ['classic-light', 'classic-modern'])
def test_classic_ignores_playing_state(fw, card, theme):
    card.files[DST] = theme_file(b'playing state on')
    start(fw, THEME=INDEX[theme])
    assert fw.fn('card_theme_state_op', C.c_int, C.c_int)(0) == 0 and TRY not in card.files


def test_under_classic_only_the_battery_row_is_the_card_themes(fw, card):
    card.files[DST] = AUBERGINE
    ui = Ui(fw)
    page = appearance(fw, ui, THEME=str(INDEX['classic-light']).encode())
    parent = page.view()
    assert labels(page, 'Accent', 'Light Mode') == ['Accent: Classic Blue', 'Light Mode: Off']
    ui.click(button_of(parent, 'Status Bar'))
    assert labels(page, 'Battery') == ['Battery: Theme']
    ui.click(button_of(parent, 'Accent'))
    ui.click(button_of(page.view(), 'Tidal'))
    assert [k for k, _ in writes(fw)] == ['CLASSIC_LIGHT_ACCENT']  # Accent is Classic's own row still


# No file: exactly as before
@pytest.mark.parametrize('theme', [t['id'] for t in THEMES])
def test_with_no_file_every_answer_is_the_stored_ones(fw, card, ct, scheme_at, theme, st):
    start(fw, THEME=INDEX[theme], BATTERY=2, LIGHT=1)
    s = fw.fn('scheme', C.c_void_p)()
    assert s != C.addressof(ct('row', C.c_char)) and ct('base', C.c_void_p).value is None
    assert st('card_page').value == 0 and fw.fn('ipod_light', C.c_int)() == 1
    assert fw.fn('flip', C.c_uint, C.c_uint)(0xff000000) == rgba(C.c_uint.from_address(s + scheme_at['paper']).value)
    t = next(x for x in THEMES if x['id'] == theme)
    assert fw.fn('ipod_battery', C.c_int)() == (STYLES.index('inside') if theme.startswith('classic') else 2)
    assert fw.fn('accent', C.c_int)() == host.tools_theme.accent_default(t)
    assert [C.string_at(c[1][0]).decode() for c in fw.calls('fw_fopen')] == [PICK, DST]  # a look for each copy, nothing written
    assert TRY not in card.files and not fw.calls('fw_unlink') and not fw.calls('toolsWriteConfig')


# The flip on a page: per channel
@pytest.fixture(scope='module')
def scheme_at(library):
    return host.offsets(library.parent/'theme_engine.o', 'scheme_t')


def studio_ink(bg):
    """Q2 Theme Studio's ink on a page (palette, docs/core.js): #161616 at a luma of 125 or more, else white."""
    return 0x161616 if ((bg >> 16) * 299 + (bg >> 8 & 255) * 587 + (bg & 255) * 114) // 1000 >= 125 else 0xffffff


# Q2 Theme Studio's own flip (docs/core.js flip, run under node) of FLIPPED's colours on each page: the six samples, the
# greys either side of its light threshold and a green, each channel to the page's own
FLIPPED = (0x000000, 0x1c1c1c, 0x2c2c2e, 0x424242, 0x808080, 0xaaaaaa, 0xffffff, 0x101820, 0x1c1210, 0xf4efe6, 0x2a6ad8)
STUDIO_FLIPS = {
    0x101820: '101820 2a3138 393f48 4d5359 878b8f afb2b4 ffffff 1e2d3b 2a282d f4f0e9 2a6ad8',
    0x0c1f2c: '0c1f2c 263743 354552 4a5862 858f95 aeb4b8 ffffff 1b3446 262e39 f4f0ea 2a6ad8',
    0x1c1210: '1c1210 342c2a 433a3b 564f4d 8d8887 b3b0af ffffff 2a282d 34221e f5f0e7 2a6ad8',
    0x12241a: '12241a 2c3c33 3a4943 4f5c55 88918c b0b6b2 ffffff 203836 2c3328 f4f1e8 2a6ad8',
    0x1e1226: '1e1226 362c3d 443a4d 584f5e 8e8892 b4b0b6 ffffff 2c2841 362233 f5f0e9 2a6ad8',
    0xf4efe6: 'f4efe6 dcd8d0 cecac1 bbb7b1 85837e 605f5c 161616 e7dbcc dce0d9 20242b 2a6ad8',
    0x7c7c7c: '7c7c7c 8a8a8a 929293 9d9d9d bdbdbd d3d3d3 ffffff 84888c 8a8584 f9f6f2 2a6ad8',
    0x7d7d7d: '7d7d7d 727272 6c6c6b 636363 4a4a4a 393939 161616 777471 727677 1b1d21 2a6ad8',
    0x00c000: '00c000 1cc61c 2cca2e 42d042 80df80 aaeaaa ffffff 10c520 1cc410 f4fbe6 2a6ad8',
}


@pytest.mark.parametrize('bg', STUDIO_FLIPS)
def test_the_flip_on_a_coloured_paper_is_the_studios(fw, card, ct, st, scheme_at, bg):
    """flip (a color_t) and flip_rgb (a 0xRRGGBB) on the card's row with bg as its paper, each in its own byte order."""
    card_start(fw, card, THEME=INDEX['minimal'], LIGHT=1)
    st('card_page').value = 2  # a page: the flip reads the card's row
    row = C.addressof(ct('row', C.c_char))
    assert fw.fn('scheme', C.c_void_p)() == row
    C.c_uint.from_address(row + scheme_at['paper']).value = bg
    C.c_uint.from_address(row + scheme_at['ink']).value = studio_ink(bg)
    flip, flip_rgb = fw.fn('flip', C.c_uint, C.c_uint), fw.fn('flip_rgb', C.c_uint, C.c_uint)
    want = [int(h, 16) for h in STUDIO_FLIPS[bg].split()]
    assert [flip_rgb(c) for c in FLIPPED] == want
    assert [flip(rgba(c)) for c in FLIPPED] == [rgba(c) for c in want]
    assert fw.fn('flip_if', C.c_uint, C.c_int, C.c_uint)(1, 0x1c1c1c) == want[1]


# What main's code answered before the flip went per channel (ipod_light, accent, scheme()'s and light_row()'s rows,
# then ui_ink, flip, flip_if, accent_map and red_map over RAMP and unflip over 0-255), by theme, Light Mode and stored
# accent (the theme's default, else Crimson, Classic's second): their digest
RAMP = [0, 0xff000000, 0xffffffff, 0x80000000, 0xff808080, 0x80404040, 0xff102010, 0xff1c1c1c, 0xffe9e9ec, 0xff4814ff,
        0xffd8d8d8, 0xff73706e, 0xff9d9898, 0xff161616, 0xfff4f4f4, 0x00123456, rgba(STOCK_RED), rgba(STOCK_RED, 0x80),
        0xff8080ff, 0xff4040c0, 0xffc0c0ff, 0xff202060, 0xffa0a0e0]
BEFORE = {
    ('minimal', 0, 0): 'd3bad567ec077293', ('minimal', 0, 1): 'f9e60fd7c8a00b0c',
    ('minimal', 1, 0): 'e72d7c28e2c68dbd', ('minimal', 1, 1): '4f17d92bfed76a56',
    ('classic-light', 0, 0): '7941c4ffc6eb9bba', ('classic-light', 0, 1): 'f735c056a5c6a45c',
    ('classic-light', 1, 0): '630244df0c2b43d6', ('classic-light', 1, 1): '6f52ebdcd7c806d6',
    ('modern', 0, 0): 'f4bcd79fb1f2f919', ('modern', 0, 1): 'eedaa32b920ddbb0',
    ('modern', 1, 0): '61dc8a8c9a2e8140', ('modern', 1, 1): '8d6f42b6620c23ba',
    ('classic-modern', 0, 0): '7941c4ffc6eb9bba', ('classic-modern', 0, 1): 'f735c056a5c6a45c',
    ('classic-modern', 1, 0): '630244df0c2b43d6', ('classic-modern', 1, 1): '6f52ebdcd7c806d6',
}


@pytest.mark.parametrize('theme, light, other', BEFORE)
def test_with_no_file_the_flip_answers_as_before(fw, card, scheme_at, theme, light, other):
    t = next(x for x in THEMES if x['id'] == theme)
    stored = {t['accent_key']: CRIMSON if t['card_colors'] else 1} if other else {}
    a = start(fw, THEME=INDEX[theme], LIGHT=light, **stored)

    def row(p):
        fields = [C.c_uint.from_address(p + scheme_at[k]).value for k in ('fill', 'chevron', 'muted', 'bar_light', 'paper', 'ink')]
        tones = C.c_void_p.from_address(p + scheme_at['tones']).value or 0
        return [*fields, C.c_ubyte.from_address(p + scheme_at['flags']).value, *(C.c_uint * 5).from_address(tones)]
    out = [fw.fn('ipod_light', C.c_int)(), a, row(fw.fn('scheme', C.c_void_p)()), row(fw.fn('theme_engine__light_row', C.c_void_p)())]
    ui_ink, flip, flip_if = fw.fn('ui_ink', C.c_uint, C.c_uint), fw.fn('flip', C.c_uint, C.c_uint), fw.fn('flip_if', C.c_uint, C.c_int, C.c_uint)
    accent_map = fw.fn('accent_map', C.c_uint, C.c_uint, C.c_int, C.c_int)
    red_map = fw.fn('red_map', C.c_uint, C.c_uint, C.c_uint, C.c_uint, C.c_int)
    for c in RAMP:
        out += [ui_ink(c), flip(c), flip_if(1, c), accent_map(c, a, 2), accent_map(c, a, 3),
                red_map(c, 0x2a6ad8, 0xffffff, 0), red_map(c, 0x2a6ad8, 0xffffff, 1), red_map(c, 0x2a6ad8, 0x1c1c1c, 1)]
    out += [fw.fn('unflip', C.c_uint, C.c_uint)(v) for v in range(256)]
    assert hashlib.sha256(repr(out).encode()).hexdigest()[:16] == BEFORE[theme, light, other]
    flip_rgb = fw.fn('flip_rgb', C.c_uint, C.c_uint)
    assert all(flip_rgb(c) == flip(c) for c in RAMP)  # grey paper: either byte order


# The page: its half, its row, the clamp, and what follows it
MIDNIGHT, PAPER = 0x101820, 0xf4efe6
INK = O['LIGHT_INK'] * 0x010101


def page_start(fw, card, bg, theme='minimal', **config):
    card.files[DST] = theme_file(b'color bg #%06x' % bg)
    strings(fw)
    return start(fw, THEME=INDEX[theme], **config)


def paper_ink(fw, scheme_at):
    s = fw.fn('scheme', C.c_void_p)()
    return C.c_uint.from_address(s + scheme_at['paper']).value, C.c_uint.from_address(s + scheme_at['ink']).value


@pytest.mark.parametrize('theme', ['minimal', 'modern'])
@pytest.mark.parametrize('light', [0, 1, 2])
@pytest.mark.parametrize('bg, half', [(MIDNIGHT, 0), (PAPER, 1)])
def test_a_dark_page_keeps_the_dark_half_and_a_light_one_takes_the_light_half(fw, card, scheme_at, theme, light, bg, half, st):
    page_start(fw, card, bg, theme, LIGHT=light)
    assert fw.fn('ipod_light', C.c_int)() == half
    assert st('card_page').value == 1 + half
    ink = INK if half else 0xffffff
    assert paper_ink(fw, scheme_at) == (bg, ink) and fw.fn('flat_page', C.c_uint)() == bg
    flip = fw.fn('flip', C.c_uint, C.c_uint)
    assert flip(0xff000000) == rgba(bg) and flip(0xffffffff) == rgba(ink)
    assert fw.fn('ui_ink', C.c_uint, C.c_uint)(0xff000000) == rgba(bg)


def test_a_theme_pick_keeps_the_pages_half(fw, card, st, scheme_at):
    page_start(fw, card, MIDNIGHT, 'minimal')
    st('theme').value, st('light').value = INDEX['modern'], 1  # Modern's preset: Light Mode on
    assert fw.fn('ipod_light', C.c_int)() == 0 and paper_ink(fw, scheme_at) == (MIDNIGHT, 0xffffff)


@pytest.mark.parametrize('bg', [MIDNIGHT, PAPER, 0x1e1226])
def test_unflip_on_a_page_comes_back_within_a_step(fw, card, bg):
    """unflip's grey, flipped onto the page: v again in its channels' mean, else the end nearest v."""
    page_start(fw, card, bg)
    unflip, flip_rgb = fw.fn('unflip', C.c_uint, C.c_uint), fw.fn('flip_rgb', C.c_uint, C.c_uint)
    ink = studio_ink(bg) & 255
    lo, hi = sorted((sum(channels(bg)) // 3, ink))
    for v in range(256):
        u = unflip(v)
        if lo <= v <= hi:
            assert abs(sum(channels(flip_rgb(u * 0x010101))) / 3 - v) <= 2, v  # each channel truncated
        else:
            assert u == (255 if (v < lo) == (ink == lo) else 0), v


@pytest.mark.parametrize('theme, stored', [('minimal', dict(MINIMAL_ACCENT=IVORY)), ('minimal', dict(MINIMAL_ACCENT=CRIMSON)),
                                           ('modern', dict(ACCENT=CRIMSON))])
def test_a_page_alone_keeps_the_presets_tones_and_flags(fw, library, card, scheme_at, theme, stored):
    a = page_start(fw, card, MIDNIGHT, theme, **stored)
    own, s = own_row(fw, library, scheme_at), fw.fn('scheme', C.c_void_p)()
    assert s != own and C.c_void_p.from_address(s).value == C.c_void_p.from_address(own).value  # its tones
    assert C.c_ubyte.from_address(s + scheme_at['flags']).value == C.c_ubyte.from_address(own + scheme_at['flags']).value != 0
    if a == CRIMSON:  # half stock red over black: half red over the page, not as it is
        half = mix(STOCK_RED, 0, 1, 2)
        got = style_color(fw, rgba(half), b'bg_color')
        want = mix(fw.fn('accent_tone', C.c_uint, C.c_int)(2), MIDNIGHT, 1, 2)  # Crimson's own tone: stock red
        assert got != rgba(half)
        assert all(abs(g - w) <= 2 for g, w in zip(channels(rgb_of(got)), channels(want))), hex(got)
        to = fw.fn('flip_rgb', C.c_uint, C.c_uint)(fw.fn('accent_tone', C.c_uint, C.c_int)(2))  # the preset's tone, no card
        accent_map, red_map = fw.fn('accent_map', C.c_uint, C.c_uint, C.c_int, C.c_int), fw.fn('red_map', C.c_uint, C.c_uint, C.c_uint, C.c_uint, C.c_int)
        assert accent_map(rgba(to), a, 2) == red_map(rgba(to), to, 0xffffff, 1) != rgba(to)  # mapped, as in Light Mode


def quiet_on(c, quiet):
    """WCAG's contrast of quiet text on c."""
    a, b = sorted((luminance(c), luminance(quiet)))
    return (b + 0.05) / (a + 0.05)


def test_a_page_text_cant_be_read_on_is_clamped(fw, card, ct, st):
    """A dark page deepened, a light one paled, until the half's quiet line (flat_quiet) reads 3:1 on it."""
    Config(fw)
    load = fw.fn('card_theme_load', None)
    samples = [0xffffff, 0xfefefe, 0xffff00, 0x00ffff, 0xff00ff, 0xd8d8d8, 0x7fff00, 0xff8000, 0x808080, 0x1e90ff,
               0x7c7c7c, 0x7d7d7d, 0x00c000, 0x000000, 0x0000ff, 0xff0000, *(s[2] for s in SAMPLES.values())]
    samples += [r << 16 | g << 8 | b for r in range(0, 256, 51) for g in range(0, 256, 51) for b in range(0, 256, 51)]
    for rgb in samples:
        card.files[DST] = theme_file(b'color bg #%06x' % rgb)
        card.files.pop(TRY, None)
        load()
        got, light = ct('bg').value & 0xffffff, studio_ink(rgb) != 0xffffff
        assert ct('bg').value >> 24 == 1 and st('card_page').value == 1 + light, hex(rgb)
        quiet = 0x6e6e73 if light else 0x98989d
        assert quiet_on(got, quiet) >= 3, hex(rgb)
        if quiet_on(rgb, quiet) >= 3.25:  # readable already: as it is
            assert got == rgb, hex(rgb)
        darker = all((got >> s & 255) <= (rgb >> s & 255) for s in (0, 8, 16))
        paler = all((got >> s & 255) >= (rgb >> s & 255) for s in (0, 8, 16))
        assert paler if light else darker, hex(rgb)  # only ever paler, or deeper


@pytest.mark.parametrize('fmt', [1, 2, 3, 4])
def test_a_card_page_flips_a_plated_image_onto_its_colour(fw, card, bitmaps, fmt):
    """On a dark page every colourless image flips, a plate too: its black takes the page, in the bitmap's own byte
    order, and its white stays. A hued image stays as it is."""
    page_start(fw, card, MIDNIGHT, 'modern')
    plate = bitmaps(fw, [[px(0)] * 3 + [WHITE]], fmt=fmt)  # mostly dark: Light Mode keeps it
    image_add(fw, b'list_disc', plate)
    assert plate.rows() == [[px(MIDNIGHT)] * 3 + [WHITE]]
    hued = bitmaps(fw, [[px(0x2080ff), px(0)]], fmt=fmt)
    image_add(fw, b'list_more', hued)
    assert hued.rows() == [[px(0x2080ff), px(0)]]


def test_a_card_page_skips_autos_reload(fw, card):
    page_start(fw, card, MIDNIGHT, LIGHT=2)
    apply = fw.fn('light_apply', None, C.c_void_p)
    for hour in (7, 19, 12, 3):
        tm = (C.c_int * 11)()
        tm[2] = hour
        apply(tm)
    assert not fw.calls('image_manager_unload_all')


def test_modern_s_light_bar_takes_the_card_page(fw, card, world):
    page_start(fw, card, PAPER, 'modern')
    bar = system_bar(fw, world)
    canvas = Canvas(fw)
    paint_bg(fw, bar, canvas)
    assert canvas.fills[0] == (0, 0, 375, 26, rgba(PAPER))


def test_cover_flow_and_home_art_lie_on_the_page(fw, card):
    """A clear cover over the page's colour, each channel its own (Cover Flow's texels the screen's
    BGRA8888, Home's red low)."""
    page_start(fw, card, MIDNIGHT)
    texel = 0xff000000 | 0x10 | 0x18 << 8 | 0x20 << 16
    cover(fw, ART, ART, cover_pixels(ART, ART, lambda x, y: (0, 0, 0, 0)))
    assert decoded(fw)[1][0] == bgra(texel)
    tex, home, _ = tex_rig(fw, 300, 300, cover_pixels(300, 300, lambda x, y: (0, 0, 0, 0)))
    tex(b'x')
    assert (C.c_uint * 8).from_address(home.tex)[5] == texel


# Installed themes (theme_pick.c): the reader, the pick's copy at the start, the mount's sync and the App Store's two calls
STORE = theme_file(b'name Slate', b'version 3', b'author Q2 Pod', b'base compact', b'accent #112233', b'color bg #f4ecd8')
THEME_DIR = '/mnt/mmc/Q2Pod/themes/slate/'
MOUNTED = {'/proc/mounts': b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'}  # the card in (card_mounted)
# The fonts and pictures a theme may have, and each file's copy beside the pick's theme.txt
FILES = ('regular.ttf', 'bold.ttf', 'bar.png', 'select.png', 'playing.png', 'backdrop.png', 'overlay.png', 'mask.png',
         'motion.png', 'select2.png', 'marks.png')
COPY = {'theme.txt': PICK} | {f: f'{PICK}.{f}' for f in FILES}
CAP = 128 << 10  # CT_FILE_MAX, a font's or a picture's; theme.txt's is CT_MAX, 16 KB
SMALL = {'motion.png': 64 << 10, 'select2.png': 64 << 10, 'marks.png': 64 << 10}  # CT_SMALL_MAX


def head(fw, data):
    """card_theme_head: the base, -1 none, and the name's words."""
    name = C.create_string_buffer(28)
    return fw.fn('card_theme_head', C.c_int, C.c_void_p, C.c_uint, C.c_char_p)(block(fw, data), len(data), name), name.value.decode()


def words(fw, data, key, size):
    to = C.create_string_buffer(64)
    got = fw.fn('card_theme_words', C.c_int, C.c_char_p, C.c_char_p, C.c_char_p, C.c_uint)(data, key, to, size)
    return got, to.value


@pytest.mark.parametrize('line, base', [(b'base minimal', 'minimal'), (b'base MODERN', 'modern'), (b'base Compact', 'compact'),
                                        (b'base cOmPaCt', 'compact'), (b'base classic', None), (b'base Classic Modern', None),
                                        (b'base classic-modern', None), (b'base slate', None), (b'base', None),
                                        (b'base  minimal', None), (b'base minimal ', None), (b'base\tminimal', None),
                                        (b'Base minimal', None)])
def test_the_base_is_a_built_in_that_takes_card_colours_in_any_case(fw, line, base):
    assert head(fw, theme_file(b'name Slate', line)) == (INDEX[base] if base else -1, 'Slate')


def test_no_base_or_a_file_not_whole_is_no_theme_to_pick(fw):
    assert head(fw, theme_file(b'name Slate', b'accent #112233')) == (-1, 'Slate')
    assert head(fw, STORE[:-4]) == (-1, '')  # cut short: not read at all
    assert head(fw, b'\xef\xbb\xbf' + STORE.replace(b'\n', b'\r\n')) == (INDEX['compact'], 'Slate')
    assert head(fw, theme_file(b'name Slate', b'base minimal', b'base slate')) == (-1, 'Slate')  # the last base line counts
    assert head(fw, theme_file(b'name Slate', b'base slate', b'base minimal')) == (INDEX['minimal'], 'Slate')
    assert head(fw, theme_file(b'base minimal'))[0] == -1  # no name: no row to list it by


@pytest.mark.parametrize('name, kept', [('Slate', True), ('Ember Glow', True), ('x' * 24, True), ('x' * 25, False),
                                        ('é' * 13 + 'x', True), ('é' * 14, False),  # 27 bytes, and 28
                                        ('Ember  Glow', False), (' Ember', False), ('Ember\tGlow', False)])
def test_a_name_is_24_characters_and_27_bytes_of_studio_words(fw, name, kept):
    assert head(fw, theme_file(b'name ' + name.encode(), b'base minimal')) == ((INDEX['minimal'], name) if kept else (-1, ''))


@pytest.mark.parametrize('data, got', [(b'q2theme 1\nversion 3\nend\n', b'3'), (b'q2theme 1\r\nversion 1.2.3\r\nend', b'1.2.3'),
                                       (b'q2theme 1\nversion 12345678\nend\n', b''),  # 8 bytes
                                       (b'q2theme 1\nversion 1\nversion 2\nend\n', b'2'),
                                       (b'q2theme 1\nversion 2\nversion \nend\n', b''),  # the last one, out of shape
                                       (b'q2theme 1\nversion 2', b''),  # cut short: only whole lines
                                       (b'q2theme 1\nversions 2\nend\n', b''), (b'q2theme 1\nend\n', b'')])
def test_a_lines_words_for_the_update_check(fw, data, got):
    assert words(fw, data, b'version ', 8) == (int(bool(got)), got)


def test_a_pick_on_the_running_base_is_this_starts_theme(fw, card, ct):
    card.files.update({PICK: STORE, DST: AUBERGINE})
    start(fw, THEME=INDEX['compact'], THEME_ID='slate')
    assert ct('accent').value == 1 << 24 | 0x112233 and ct('store', C.c_int).value == 1
    assert fw.fn('card_theme_on', C.c_int)() == 2 and C.string_at(fw.fn('card_theme_name', C.c_void_p)()) == b'Slate'
    assert card.files[TRY] == b'1' and card.files[DST] == AUBERGINE


@pytest.mark.parametrize('data', [STORE, STORE[:-4], theme_file(b'name Slate', b'accent #112233'),
                                  theme_file(b'base minimal', b'accent #112233')])  # no name
def test_a_pick_not_on_the_running_base_or_nameless_goes_and_the_studios_copy_loads(fw, card, ct, data):
    card.files.update({PICK: data, DST: AUBERGINE})
    start(fw, THEME=INDEX['minimal'], THEME_ID='slate')
    assert PICK not in card.files and ct('accent').value == 1 << 24 | 0xc04a8a and ct('store', C.c_int).value == 0
    assert fw.fn('card_theme_on', C.c_int)() == 1 and C.string_at(fw.fn('card_theme_name', C.c_void_p)()) == b'Minimal'


def test_a_pick_without_its_theme_id_goes_and_the_studios_copy_loads(fw, card, ct):
    """A reset empties config.ini: with no THEME_ID naming it, the pick goes, its base what it was."""
    card.files.update({PICK: STORE, DST: AUBERGINE})
    start(fw, THEME=INDEX['compact'])
    assert PICK not in card.files and ct('store', C.c_int).value == 0 and fw.fn('card_theme_on', C.c_int)() == 1


def test_a_missing_theme_id_is_none_whatever_the_buffer_held(fw):
    """Stock's toolsReadConfig leaves the buffer alone when the key is missing and the default is empty."""
    fw.mock('toolsReadConfig', lambda *_: -1)
    held = C.create_string_buffer(b'slate', 256)
    assert fw.fn('theme_id', C.c_int, C.c_void_p)(held) == 0 and held.value == b''


def test_the_tick_is_the_built_in_with_nothing_applied(fw, card):
    card.files[DST] = AUBERGINE
    start(fw, THEME=INDEX['classic-light'])  # Classic takes only its battery style
    assert fw.fn('card_theme_on', C.c_int)() == 0


def test_a_corners_line_alone_is_counted_and_ticked(fw, card):
    card.files[DST] = theme_file(b'corners 8 4 2')
    start(fw, THEME=INDEX['minimal'])
    assert card.files[TRY] == b'1' and fw.fn('card_theme_on', C.c_int)() == 1


def test_a_pick_that_fails_two_starts_goes_and_its_theme_stays_on_the_card(fw, card, ct):
    """Its copy goes, not to the Studio's set-aside .bad, which stays; the next mount with no Studio file says nothing."""
    seen = toasts(fw)
    there = '/mnt/mmc/Q2Pod/themes/slate/theme.txt'
    card.files.update({PICK: STORE, TRY: b'2', BAD: AUBERGINE, there: STORE})
    start(fw, THEME=INDEX['compact'], THEME_ID='slate')
    assert PICK not in card.files and TRY not in card.files and card.files[BAD] == AUBERGINE and card.files[there] == STORE
    assert ct('accent').value == 0 and fw.fn('card_theme_on', C.c_int)() == 0
    assert C.string_at(fw.fn('card_theme_name', C.c_void_p)()) == b'Compact'
    assert said(fw, seen) == 'Theme turned off after a failed start'
    del card.files[BAD]
    Mounts(fw, card)
    sync(fw)
    assert said(fw, seen) is None


@pytest.mark.parametrize('studio', [(), (DST,), (BAD,)])
def test_no_studio_file_keeps_the_count_while_a_pick_is_there(fw, card, studio):
    """The mount's sync runs at every boot: it must not clear a pick's count, or a pick that takes the start down
    would be tried for ever. The Studio's copy goes without a word: the pick runs on after a restart."""
    seen = toasts(fw)
    Mounts(fw, card)
    card.files.update({PICK: STORE, TRY: b'1'} | {f: AUBERGINE for f in studio})
    sync(fw)
    assert card.files[TRY] == b'1' and card.files[PICK] == STORE and not {DST, BAD} & set(card.files)
    assert said(fw, seen) is None
    start(fw, THEME=INDEX['compact'], THEME_ID='slate')
    assert card.files[TRY] == b'2'  # one more failed start and it goes (above)


def test_the_studios_new_file_ends_the_pick_and_the_same_one_doesnt(fw, card):
    card.files.update({SRC: AUBERGINE, DST: AUBERGINE, PICK: STORE})
    sync(fw)
    assert card.files[PICK] == STORE
    card.files[SRC] = theme_file(b'accent #445566')
    sync(fw)
    assert PICK not in card.files and card.files[DST] == card.files[SRC]


@pytest.fixture
def store(fw, card):
    """The card with theme slate, picked: its copy, THEME_ID; room on /mnt/data."""
    card.files.update({'/mnt/mmc/Q2Pod/themes/slate/theme.txt': STORE, PICK: STORE} | MOUNTED)
    Config(fw, THEME_ID=b'slate')
    statfs_free(fw, 64 * MB)
    return card


def test_an_update_of_the_picked_theme_is_copied_again(fw, store):
    newer = STORE.replace(b'version 3', b'version 4')
    store.files.update({'/mnt/mmc/Q2Pod/themes/slate/theme.txt': newer, TRY: b'1'})
    fw.fn('theme_sync', None, C.c_char_p)(b'slate')
    assert store.files[PICK] == newer and TRY not in store.files and PICK + '.tmp' not in store.files


@pytest.mark.parametrize('case', ['another theme', 'no copy', 'not whole', 'no base', 'no name', 'gone'])
def test_an_update_leaves_the_copy_unless_its_the_picks_and_usable(fw, store, case):
    there = '/mnt/mmc/Q2Pod/themes/slate/theme.txt'
    store.files[there] = {'not whole': STORE[:-4], 'no base': theme_file(b'name Slate'),
                          'no name': theme_file(b'base compact')}.get(case, STORE + b'\n')
    if case == 'no copy':
        del store.files[PICK]
    if case == 'gone':  # theme.txt, the one required, isn't skipped as a missing font or picture is
        del store.files[there]
    fw.fn('theme_sync', None, C.c_char_p)(b'ember' if case == 'another theme' else b'slate')
    assert store.files.get(PICK) == (None if case == 'no copy' else STORE)


@pytest.mark.parametrize('theme_id, gone', [(b'slate', True), (b'ember', False)])
def test_removing_the_picked_theme_takes_its_copy_and_count(fw, store, theme_id, gone):
    store.files[TRY] = b'1'
    fw.fn('theme_removing', None, C.c_char_p)(theme_id)
    assert (PICK in store.files, TRY in store.files) == (not gone, not gone)
    assert not fw.calls('toolsWriteConfig')  # config.ini is the UI thread's


# The pick's copies of its theme's fonts and pictures (theme_pick.c pick_copy): theme slate picked over ember
EARLIER = {PICK: theme_file(b'name Ember', b'base modern')} | {COPY[f]: b'ember ' + f.encode() for f in FILES}


def pick_copy(fw, variant=None):
    return fw.fn('theme_pick__pick_copy', C.c_int, C.c_char_p, C.c_char_p, C.c_int)(b'slate', variant, 0)


def copies(card):
    return {path: card.files.get(path) for path in COPY.values()}


def staged(card):
    return [path for path in card.files if path.endswith('.tmp')]


def unlink(card):
    return lambda path, *_: card.files.pop(C.string_at(path).decode(), None) and 0


@pytest.fixture
def picks(fw, card):
    """Room on /mnt/data, ember's copies from the pick before, and slate's theme.txt on the card."""
    statfs_free(fw, 64 * MB)
    card.files.update(EARLIER | {THEME_DIR + 'theme.txt': STORE} | MOUNTED)
    return card


@pytest.mark.parametrize('lacks', FILES)
def test_a_pick_copies_each_file_its_theme_has_and_takes_away_the_copy_of_one_it_hasnt(fw, picks, lacks):
    """No theme runs with another's font or picture. LICENSE.txt is not copied."""
    picks.files.update({THEME_DIR + f: b'slate ' + f.encode() for f in (*FILES, 'LICENSE.txt') if f != lacks})
    assert pick_copy(fw) == INDEX['compact']
    want = {PICK: STORE} | {COPY[f]: b'slate ' + f.encode() for f in FILES if f != lacks}
    assert {p: d for p, d in picks.files.items() if p.startswith('/mnt/data/')} == want


def eio(fw, card, path):
    """path's access() and read open fail with EIO, as on a card's bad sector."""
    def failing(fn, failed):
        def call(p, *a):
            if C.string_at(p).decode() != path:
                return fn(p, *a)
            card.errno()[0] = 5
            return failed
        return call
    fw.mock('fw_access', failing(card.access, -1))
    fw.mock('fw_fopen', failing(card.fopen, 0))


@pytest.mark.parametrize('file', ['theme.txt', *FILES])
@pytest.mark.parametrize('case', ['past its cap', 'empty', 'unreadable'])
@pytest.mark.hostile('theme_pick.c:pick_copy')
def test_a_file_past_its_cap_empty_or_unreadable_refuses_the_pick_and_keeps_every_copy(fw, picks, file, case):
    """One byte past its cap (theme.txt's 16 KB, a font's or a picture's 128 KB, motion.png, select2.png and marks.png at 64 KB;
    each at its cap is picked, below), no byte, or a read that fails, access() too: only ENOENT is a file the theme
    hasn't."""
    picks.files.update({THEME_DIR + f: b'slate ' + f.encode() for f in FILES})
    if case == 'unreadable':
        eio(fw, picks, THEME_DIR + file)
    else:
        past = STORE.ljust(16385, b'\n') if file == 'theme.txt' else bytes(SMALL.get(file, CAP) + 1)
        picks.files[THEME_DIR + file] = past if case == 'past its cap' else b''
    assert pick_copy(fw) == -1
    assert copies(picks) == EARLIER and not staged(picks)


VARIANTS = theme_file(b'name Slate', b'base compact', b'color bg #123456', b'variant rose Rose', b'variant sky Sky Blue')


@pytest.mark.parametrize('overlay', [b'color bg #abcdef', theme_file(b'color bg #abcdef'),
                                     b'\xef\xbb\xbf' + theme_file(b'color bg #abcdef', nl=b'\r\n')])
def test_an_update_keeps_the_chosen_variant_and_falls_back_to_the_root_per_file(fw, store, overlay):
    store.files.update({THEME_DIR + 'theme.txt': VARIANTS, THEME_DIR + 'mask.png': b'shared',
                        THEME_DIR + 'bar.png': b'root', THEME_DIR + 'variants/sky/bar.png': b'blue',
                        THEME_DIR + 'variants/sky/theme.txt': overlay})
    assert pick_copy(fw, b'sky') == INDEX['compact']
    assert store.files[COPY['mask.png']] == b'shared' and store.files[COPY['bar.png']] == b'blue'
    assert store.files[PICK].splitlines() == VARIANTS.splitlines()[:-1] + [b'color bg #abcdef', b'variant-id sky', b'end']
    store.files[THEME_DIR + 'variants/sky/bar.png'] = b'new blue'
    sync_pick = fw.fn('theme_sync', C.c_char_p, C.c_char_p)
    assert sync_pick(b'slate') == b'Theme saved. Restart to apply'
    assert store.files[COPY['bar.png']] == b'new blue'
    store.files[THEME_DIR + 'theme.txt'] = VARIANTS.replace(b'variant sky Sky Blue\n', b'')
    sync_pick(b'slate')
    assert store.files[COPY['bar.png']] == b'root' and store.files[PICK].endswith(b'variant-id rose\nend\n')


def test_a_variant_of_a_collection_with_windows_line_ends_keeps_its_first_line(fw, store):
    store.files.update({THEME_DIR + 'theme.txt': VARIANTS.replace(b'\n', b'\r\n'),
                        THEME_DIR + 'variants/sky/theme.txt': b'accent #445566\ncolor bg #abcdef\n'})
    assert pick_copy(fw, b'sky') == INDEX['compact']
    assert store.files[PICK].splitlines()[-4:] == [b'accent #445566', b'color bg #abcdef', b'variant-id sky', b'end']


@pytest.mark.parametrize('overlay', [None, b'', b'x' * 16384, b'color bg #123456\0', b'q2theme 1\ncut', b'base modern',
                                     b'variant nested Nested', b'pair night',
                                     theme_file(b'color bg #abcdef', head=b'q2theme 2'),
                                     theme_file(b'color bg #abcdef', head=b'q2theme 10')])
def test_an_unusable_variant_keeps_the_previous_pick(fw, picks, overlay):
    path = THEME_DIR + 'variants/rose/theme.txt'
    picks.files[THEME_DIR + 'theme.txt'] = VARIANTS
    if overlay is None:
        eio(fw, picks, path)
    else:
        picks.files[path] = overlay
    assert pick_copy(fw) == -1
    assert copies(picks) == EARLIER and not staged(picks)


@pytest.mark.parametrize('overlay, added', [(b'end\n', b''), (b'author Legend\n', b'author Legend\n')])
def test_only_a_line_of_end_ends_a_variant(fw, picks, overlay, added):
    picks.files.update({THEME_DIR + 'theme.txt': VARIANTS, THEME_DIR + 'variants/sky/theme.txt': overlay})
    assert pick_copy(fw, b'sky') == INDEX['compact']
    assert picks.files[PICK] == VARIANTS[:-4] + added + b'variant-id sky\nend\n'


@pytest.mark.parametrize('lines, wanted, got', [
    ([b'variant v%d Shade %d' % (i, i) for i in range(17)], b'v15', b'v15'),
    ([b'variant v%d Shade %d' % (i, i) for i in range(17)], b'v16', b'v0'),  # sixteen at most
    ([b'variant rose', b'variant sky Sky Blue'], b'rose', b'sky'),  # no name
    ([b'variant rose ' + 'é'.encode() * 14, b'variant sky Sky Blue'], b'rose', b'sky')])  # a name of 28 bytes
def test_a_variant_out_of_shape_or_past_sixteen_is_not_listed(fw, picks, lines, wanted, got):
    root = theme_file(b'name Slate', b'base compact', *lines)
    for text in (root, root[:-1]):  # with and without a line end after its last line
        picks.files[THEME_DIR + 'theme.txt'] = text
        assert pick_copy(fw, wanted) == INDEX['compact']
        assert picks.files[PICK].endswith(b'\nvariant-id ' + got + b'\nend\n')


@pytest.mark.parametrize('root, ok', [(VARIANTS.ljust(16384, b'\n'), 1), (VARIANTS.ljust(16385, b'\n'), 0),
                                      (VARIANTS.replace(b'base compact\n', b''), 0)], ids=['16 KB', 'over', 'no base'])
def test_a_package_over_16_kb_or_with_no_base_is_refused(fw, picks, root, ok):
    picks.files.update({THEME_DIR + 'theme.txt': root, THEME_DIR + 'variants/sky': b''})  # its folder
    assert fw.fn('theme_package_ok', C.c_int, C.c_char_p, C.c_char_p)(THEME_DIR[:-1].encode(), None) == ok


def test_a_write_that_fails_at_the_fourth_file_keeps_every_copy_as_it_was(fw, picks):
    picks.files.update({THEME_DIR + f: b'slate ' + f.encode() for f in FILES})
    written, fwrite = [], picks.fwrite
    def write(data, size, n, f, *_):
        written.append(picks.open[f][0])
        return 0 if picks.open[f][0] == COPY['bar.png'] + '.tmp' else fwrite(data, size, n, f)
    fw.mock('fw_fwrite', write)
    assert pick_copy(fw) == -1
    assert written == [COPY[f] + '.tmp' for f in ('theme.txt', 'regular.ttf', 'bold.ttf', 'bar.png')]
    assert copies(picks) == EARLIER and not staged(picks)


@pytest.mark.parametrize('free', [3 * MB - 4096, 3 * MB])
def test_a_pick_wants_3_mb_free_before_any_write_and_then_copies_every_file_at_its_cap(fw, picks, free):
    """Require a megabyte for staging and two for database.db and config.ini before the first write."""
    statfs_free(fw, free)
    full = {'theme.txt': STORE.ljust(16384, b'\n')} | {f: bytes([k]) * SMALL.get(f, CAP) for k, f in enumerate(FILES)}
    picks.files.update({THEME_DIR + f: data for f, data in full.items()})
    if free < 3 * MB:
        unlinked: list = []
        fw.mock('fw_unlink', lambda path, *_: unlinked.append(C.string_at(path).decode()) or 0)
        assert pick_copy(fw) == -1 and copies(picks) == EARLIER
        partner = [p.replace(PICK, PAIR) for p in COPY.values() if not p.endswith('.ttf')]
        assert not (fw.calls('fw_fopen') or fw.calls('fw_rename'))
        assert unlinked == [p + '.tmp' for p in (*COPY.values(), *partner)]
    else:
        assert pick_copy(fw) == INDEX['compact']
        assert copies(picks) == {COPY[f]: data for f, data in full.items()} and not staged(picks)


def test_the_tmp_files_a_cut_left_go_before_the_room_is_counted(fw, picks):
    """Both modes can leave staged files on /mnt/data. A pick refused for room deletes them too."""
    picks.files.update({THEME_DIR + 'theme.txt': STORE} | {COPY[f] + '.tmp': b'stale' for f in ('theme.txt', *FILES)})
    picks.files[PAIR + '.playing.png.tmp'] = b'stale'
    statfs_free(fw, 3 * MB - 4096)
    assert pick_copy(fw) == -1 and copies(picks) == EARLIER and not staged(picks)


def test_a_card_gone_after_the_reads_keeps_every_copy(fw, picks):
    """Pulled after theme.txt is read, the card's bare mount point answers ENOENT for the rest, as for files the theme
    hasn't: the copies would go and the theme run without its fonts and pictures. Not mounted at the moves: no pick."""
    picks.files.update({THEME_DIR + f: b'slate ' + f.encode() for f in FILES})
    def pulled(path, *_):  # the first ask after theme.txt's read
        for k in [k for k in picks.files if k.startswith('/mnt/mmc/')]:
            del picks.files[k]
        picks.files['/proc/mounts'] = b''
        picks.errno()[0] = 2  # ENOENT
        return -1
    fw.mock('fw_access', pulled)
    assert pick_copy(fw) == -1 and copies(picks) == EARLIER and not staged(picks)


def test_a_failed_last_move_leaves_no_pick(fw, picks):
    """The new theme.txt's rename into place fails, the old one gone first: no pick, and the pick says it failed."""
    picks.files.update({THEME_DIR + f: b'slate ' + f.encode() for f in FILES})
    rename = picks.rename
    fw.mock('fw_rename', lambda old, new, *_: -1 if C.string_at(new).decode() == PICK else rename(old, new))
    assert pick_copy(fw) == -1 and PICK not in picks.files


def test_unpick_takes_every_copy(fw, picks):
    fw.fn('theme_unpick', None)()
    assert copies(picks) == dict.fromkeys(COPY.values())


@pytest.mark.parametrize('case', ['update', 'past its cap', 'no room'])
def test_an_update_of_the_picked_theme_is_copied_again_by_the_picks_rules(fw, store, case):
    """Version 4 drops bold.ttf and brings backdrop.png: that copy goes and this one comes. A file past its cap, or too
    little room, and every copy stays."""
    v3 = {PICK: STORE} | {COPY[f]: b'v3 ' + f.encode() for f in FILES if f != 'backdrop.png'}
    v4 = {'theme.txt': STORE.replace(b'version 3', b'version 4')} | {f: b'v4 ' + f.encode() for f in FILES if f != 'bold.ttf'}
    store.files.update(v3 | {THEME_DIR + f: data for f, data in v4.items()})
    if case == 'past its cap':
        store.files[THEME_DIR + 'select.png'] = bytes(CAP + 1)
    if case == 'no room':
        statfs_free(fw, 3 * MB - 4096)
    fw.fn('theme_sync', None, C.c_char_p)(b'slate')
    assert copies(store) == ({COPY[f]: v4.get(f) for f in COPY} if case == 'update' else v3 | {COPY['backdrop.png']: None})
    assert not staged(store)


@pytest.mark.parametrize('cut', range(4 * len(COPY) + 1))
def test_a_cut_leaves_no_pick_or_one_with_its_own_copies_and_the_next_pick_mends_it(fw, picks, cut):
    """The power cut after the pick's first `cut` renames and unlinks, nothing after it landing: CT_PICK is ember's with
    ember's copies (a cut while staging), none (among the moves), or slate's with slate's alone. Slate has no
    regular.ttf: a .tmp of it a cut left is not moved in."""
    theirs = {'theme.txt': STORE} | {f: b'slate ' + f.encode() for f in FILES[1:]}
    picks.files.update({THEME_DIR + f: data for f, data in theirs.items()} | {COPY['regular.ttf'] + '.tmp': b'stale'})
    ops = []
    def until_cut(fn):
        def call(*a):
            ops.append(a)
            return fn(*a) if len(ops) <= cut else 0
        return call
    fw.mock('fw_rename', until_cut(picks.rename))
    fw.mock('fw_unlink', until_cut(unlink(picks)))
    pick_copy(fw)
    mine = {COPY[f]: theirs.get(f) for f in COPY}
    assert picks.files.get(PICK) is None or copies(picks) == (EARLIER if picks.files[PICK] == EARLIER[PICK] else mine)
    fw.mock('fw_rename', picks.rename)
    fw.mock('fw_unlink', unlink(picks))
    assert pick_copy(fw) == INDEX['compact'] and copies(picks) == mine and not staged(picks)


PAIR = PICK + '.pair'
LIGHT = STORE.replace(b'end\n', b'pair ink\ncolor text #112233\nend\n')
DARK = theme_file(b'name Ink', b'base compact', b'pair slate', b'color bg #121212', b'color text #edeeff',
                  b'color select #004488', b'home mark dot #ff8800', b'icon #ffcc88')
INK_DIR = '/mnt/mmc/Q2Pod/themes/ink/'


BUNDLE = theme_file(b'name Slate', b'version 4', b'base compact', b'bundle slate',
                    b'variant plain Plain', b'variant wine Wine', b'blur on')
MODES = {THEME_DIR + 'theme.txt': BUNDLE,
         THEME_DIR + 'dark/theme.txt': b'color bg #121212\naccent #224488 Blue\naccent #aa3355 Wine\n',
         THEME_DIR + 'light/theme.txt': b'color bg #f4ecd8\naccent #336699 Blue\naccent #883344 Wine\n',
         THEME_DIR + 'variants/wine/theme.txt': b'color select #492536\ncolor select-text #ffb0bb',
         THEME_DIR + 'regular.ttf': b'shared font', THEME_DIR + 'overlay.png': b'shared picture',
         THEME_DIR + 'bar.png': b'fallback', THEME_DIR + 'light/bar.png': b'day',
         THEME_DIR + 'variants/wine/bar.png': b'variant bar'}


@pytest.mark.parametrize('listed', [False, True])
def test_a_saved_variant_is_used_only_while_the_bundle_still_lists_it(fw, picks, scheme_at, listed):
    picks.files.update(MODES)
    if listed:
        picks.files[THEME_DIR + 'variants/wine'] = b''  # its folder
    else:
        picks.files[THEME_DIR + 'theme.txt'] = theme_file(b'name Slate', b'base compact', b'bundle slate')
    check = fw.fn('theme_package_ok', C.c_int, C.c_char_p, C.c_char_p)
    folder = THEME_DIR[:-1].encode()
    assert check(folder, b'slate') and not check(folder, None) and not check(folder, b'other')
    Config(fw, VARIANT_slate=b'wine')
    assert pick_copy(fw) == INDEX['compact']
    for prefix, bar in ((PICK, b'fallback'), (PAIR, b'day')):
        assert picks.files[prefix + '.bar.png'] == (b'variant bar' if listed else bar)
        assert (b'variant-id wine\n' in picks.files[prefix]) == listed
    start(fw, THEME=INDEX['compact'], THEME_ID='slate', LIGHT=1, VARIANT_slate='wine')
    assert paper_ink(fw, scheme_at)[0] == 0xf4ecd8 and not fw.calls('toolsWriteConfig')


@pytest.mark.parametrize('vid', [None, b'wine'])
def test_a_bundle_merges_one_variant_over_both_palettes_and_shares_its_files(fw, picks, st, scheme_at, vid):
    picks.files.update(MODES)
    assert pick_copy(fw, vid) == INDEX['compact']
    assert picks.files[COPY['regular.ttf']] == b'shared font' and PAIR + '.regular.ttf' not in picks.files
    for prefix, bar in ((PICK, b'fallback'), (PAIR, b'day')):
        assert picks.files[prefix + '.overlay.png'] == b'shared picture'
        assert picks.files[prefix + '.bar.png'] == (b'variant bar' if vid else bar)
        assert picks.files[prefix].endswith(b'variant-id ' + (vid or b'plain') + b'\nend\n')
    strings(fw)
    start(fw, THEME=INDEX['compact'], THEME_ID='slate', LIGHT=0, THEME_ACCENT=1)
    assert fw.fn('theme_variant_name', C.c_char_p)() == (b'Wine' if vid else b'Plain')
    picks.files = {p: b for p, b in picks.files.items() if not p.startswith('/mnt/mmc/')}
    for light, paper, swatch in [(0, 0x121212, 0xaa3355), (1, 0xf4ecd8, 0x883344), (0, 0x121212, 0xaa3355)]:
        st('light').value = light
        fw.fn('card_theme_light', None)()
        assert paper_ink(fw, scheme_at)[0] == paper
        assert own(fw)[0][1] == ('Wine', swatch) and own(fw)[1] == 1
        assert scheme(fw)[0][0] == (0x492536 if vid else swatch)
    assert not fw.calls('stock_reboot_trampoline')


def test_a_bundle_switches_the_text_tiles_icons_and_home_mark_without_the_card(fw, picks, st, scheme_at):
    picks.files.update(MODES)
    picks.files[THEME_DIR + 'dark/theme.txt'] += b'color text #edeeff\npanel tile #304050\nicon #ffcc88\nhome mark dot #ff8800\n'
    picks.files[THEME_DIR + 'light/theme.txt'] += b'\r\ncolor text #112233\r\npanel tile #ddeeff\r\nicon #123456\r\nhome mark chevron #654321\r\n'
    assert pick_copy(fw) == INDEX['compact']
    picks.files = {p: b for p, b in picks.files.items() if not p.startswith('/mnt/mmc/')}
    start(fw, THEME=INDEX['compact'], THEME_ID='slate', LIGHT=0)
    for light in (0, 1, 0):
        st('light').value = light
        fw.fn('card_theme_light', None)()
        assert paper_ink(fw, scheme_at)[1] == (0x112233 if light else 0xedeeff)
        assert fw.fn('panel_color', C.c_uint, C.c_int, C.c_uint)(1, 0) == (0xddeeff if light else 0x304050)
        assert fw.fn('card_theme_icon_tint', C.c_uint)() == (0x1123456 if light else 0x1ffcc88)
        assert fw.fn('card_theme_home_mark_color', C.c_uint)() == (0x1654321 if light else 0x1ff8800)


@pytest.mark.parametrize('line', [b'name Other', b'version 5', b'author Other', b'boot light', b'bundle slate',
                                  b'variant-id plain', b'color bg #ffffff', b'color bg #000000'])
def test_a_variant_cannot_change_a_bundles_identity_or_turn_both_modes_into_one(fw, picks, line):
    picks.files.update(MODES)
    picks.files[THEME_DIR + 'variants/wine/theme.txt'] += b'\n' + line
    assert pick_copy(fw, b'wine') == -1 and copies(picks) == EARLIER and not staged(picks)


@pytest.mark.parametrize('extra', [b'bundle slate', b'boot light', b'pair ink'])
def test_a_bundle_has_one_declaration_and_no_separate_partner_or_boot_mode(fw, picks, extra):
    picks.files.update(MODES)
    picks.files[THEME_DIR + 'theme.txt'] = BUNDLE.replace(b'end\n', extra + b'\nend\n')
    assert pick_copy(fw) == -1 and copies(picks) == EARLIER and not staged(picks)


@pytest.mark.parametrize('name, bundle', [(b'slate-and-night', 1), (b'slate-and-nights', -1)])
def test_a_bundle_id_has_at_most_15_characters(fw, name, bundle):
    text = theme_file(b'name Slate', b'bundle ' + name)
    assert fw.fn('theme_bundle', C.c_int, C.c_char_p, C.c_char_p)(text, name) == bundle


@pytest.mark.parametrize('count', [16, 17])
def test_the_last_named_accent_must_fit_in_both_modes(fw, picks, count):
    picks.files.update(MODES)
    for mode, paper, ink in [('dark', b'121212', b'eeeeee'), ('light', b'f4ecd8', b'222222')]:
        choices = b''.join(b'accent #%s Tone %d\n' % (ink, i) for i in range(count))
        picks.files[THEME_DIR + mode + '/theme.txt'] = b'color bg #' + paper + b'\naccent #' + ink + b'\n' + choices
    if count > 16:
        assert pick_copy(fw) == -1 and copies(picks) == EARLIER and not staged(picks)
    else:
        assert pick_copy(fw) == INDEX['compact']
        start(fw, THEME=INDEX['compact'], THEME_ID='slate', LIGHT=1, THEME_ACCENT=15)
        assert own(fw)[0][15] == ('Tone 15', 0x222222) and own(fw)[1] == 15


@pytest.mark.parametrize('target', [None, b'other', b'slate'])
def test_only_the_matching_bundle_keeps_dark_mode_when_the_new_base_defaults_to_light(fw, picks, target):
    start(fw, THEME=INDEX['minimal'], LIGHT=0)
    picks.files.update(MODES)
    assert pick_copy(fw) == INDEX['compact']
    base = INDEX['modern' if target is None else 'compact']
    fw.fn('restart_into', C.c_int, C.c_int, C.c_int, C.c_char_p)(SETTING['SETTING_THEME'], base, target)
    assert dict(writes(fw))['THEME'] == base
    assert [v for k, v in writes(fw) if k == 'LIGHT'] == ([] if target == b'slate' else [1])


DAY = MODES[THEME_DIR + 'light/theme.txt']


@pytest.mark.parametrize('bad', [None, b'', DAY + b'end\n', b'color bg #000000', b'color bg #ffffff\nbase modern',
                                 DAY + b'color bg #eeeeee', DAY + b'controls raised', DAY + b'panel tile #12345',
                                 b'color bg #ffffff\naccent #336699 Blue', DAY + b'accent #335522 Leaf',
                                 b'color bg #ffffff\naccent #336699 Sky\naccent #883344 Wine', b'x' * 16385])
def test_a_bad_second_mode_cannot_publish_the_first(fw, picks, bad):
    picks.files.update(MODES | {PAIR: b'old light', PAIR + '.bar.png': b'old bar'})
    light = THEME_DIR + 'light/theme.txt'
    if bad is None:
        del picks.files[light]
    else:
        picks.files[light] = bad
    assert pick_copy(fw) == -1 and copies(picks) == EARLIER and not staged(picks)
    assert (picks.files[PAIR], picks.files[PAIR + '.bar.png']) == (b'old light', b'old bar')


def test_a_late_picture_failure_in_a_bundle_preserves_both_sets(fw, picks):
    picks.files.update(MODES | {PAIR: b'old light', PAIR + '.bar.png': b'old bar'})
    eio(fw, picks, THEME_DIR + 'light/bar.png')
    assert pick_copy(fw) == -1 and copies(picks) == EARLIER and not staged(picks)
    assert (picks.files[PAIR], picks.files[PAIR + '.bar.png']) == (b'old light', b'old bar')


def test_a_failed_light_mode_publish_leaves_no_mixed_pick_and_the_next_pick_recovers(fw, picks):
    picks.files.update(MODES | {PAIR: b'old light'})
    fw.mock('fw_rename', lambda a, b, *_: -1 if C.string_at(b).decode() == PAIR else picks.rename(a, b))
    assert pick_copy(fw) == -1 and PICK not in picks.files and PAIR not in picks.files
    fw.mock('fw_rename', picks.rename)
    assert pick_copy(fw, b'wine') == INDEX['compact'] and not staged(picks)
    for prefix in (PICK, PAIR):
        assert picks.files[prefix].endswith(b'variant-id wine\nend\n')
        assert picks.files[prefix + '.bar.png'] == b'variant bar'


def test_a_separate_half_updated_to_a_bundle_takes_both_modes_and_remembers_its_variant(fw, store, scheme_at):
    store.files.update(MODES | {PICK: LIGHT, PAIR: DARK, INK_DIR + 'theme.txt': DARK})
    assert fw.fn('theme_sync', C.c_char_p, C.c_char_p)(b'slate') == b'Theme saved. Restart to apply'
    assert b'bundle slate' in store.files[PICK] and store.files[PAIR + '.bar.png'] == b'day'
    assert store.files[INK_DIR + 'theme.txt'] == DARK
    store.files[PICK] = store.files[PICK].replace(b'variant-id plain', b'variant-id wine')
    saved = {}
    fw.mock('toolsWriteConfig', lambda path, section, key, value, *_:
            saved.__setitem__(C.string_at(key), C.string_at(value)) or 0)
    start(fw, THEME=INDEX['compact'], THEME_ID='slate', LIGHT=1)
    assert saved == {b'VARIANT_slate': b'wine'}
    assert paper_ink(fw, scheme_at)[0] == 0x121212  # the light copy still belongs to Plain
    Config(fw, VARIANT_slate=b'wine')
    assert pick_copy(fw) == INDEX['compact'] and store.files[PICK].endswith(b'variant-id wine\nend\n')


def test_a_retired_half_keeps_running_as_it_was_when_the_other_becomes_a_bundle(fw, store):
    """No error for it: its copies still work together, and a new pick of it is that half alone."""
    store.files.update(MODES | {PICK: DARK, PAIR: LIGHT, INK_DIR + 'theme.txt': DARK})
    Config(fw, THEME_ID='ink')
    was = dict(store.files)
    assert fw.fn('theme_sync', C.c_char_p, C.c_char_p)(b'slate') is None and store.files == was
    assert fw.fn('theme_pick__pick_copy', C.c_int, C.c_char_p, C.c_char_p, C.c_int)(b'ink', None, 1) == INDEX['compact']
    assert store.files[PICK] == DARK and PAIR not in store.files


EXTRAS = (b'list mark none', b'backdrop menus', b'switch stock', b'panel tile #98989d', b'fade 120', b'cover spin')
NONE = (0, 0, 0, 0x777777, 0, 0)


@pytest.fixture(scope='module')
def motion_at(library):
    return host.offsets(library.parent/'theme_motion.o', 'tm')['l'], host.offsets(library.parent/'theme_pictures.o', 'tp')['spin']


@pytest.fixture
def extras(fw, motion_at):
    """What EXTRAS set, in their order: the arrows gone, the menus' backdrop, stock's switch, the panel's tile (0x777777
    when the theme gives none), the fade's ms and the cover's turn."""
    fade, spin = motion_at
    def read():
        return (*(fw.fn(f'card_theme_{name}', C.c_int)() for name in ('no_arrows', 'menu_backdrop', 'stock_switch')),
                fw.fn('panel_color', C.c_uint, C.c_int, C.c_uint)(1, 0x777777),
                C.c_ushort.from_address(C.addressof(fw.var('theme_motion__tm', C.c_char)) + fade).value,
                C.c_int.from_address(C.addressof(fw.var('theme_pictures__tp', C.c_char)) + spin).value)
    return read


@pytest.mark.parametrize('failed, left', [(b'1', (1, 1, 1, 0x98989d, 120, 33)), (b'2', NONE)])
def test_a_theme_set_aside_after_two_failed_starts_leaves_nothing_of_itself(fw, card, extras, failed, left):
    card.files.update({DST: theme_file(b'accent #336699', *EXTRAS), TRY: failed})
    start(fw, THEME=INDEX['compact'])
    assert (BAD in card.files) == (failed == b'2') and extras() == left


def test_a_pairs_partner_gives_its_colours_and_none_of_its_layout(fw, card, extras):
    card.files[PICK] = LIGHT
    card.files[PAIR] = DARK.replace(b'end\n', b'\n'.join((*EXTRAS, b'end\n')))
    start(fw, THEME=INDEX['compact'], THEME_ID='slate', LIGHT=1)
    assert fw.fn('card_theme_on', C.c_int)() and extras() == NONE


def test_a_pair_set_aside_stays_away_when_light_mode_changes(fw, card, st, scheme_at):
    """Its partner's colours were read before the start was found to be the third: Light Mode must not bring them back."""
    card.files.update({PICK: LIGHT, PAIR: DARK, TRY: b'2'})
    start(fw, THEME=INDEX['compact'], THEME_ID='slate', LIGHT=1)
    st('light').value = 0
    fw.fn('card_theme_light', None)()
    fw.fn('accent', C.c_int)()
    assert PICK not in card.files and paper_ink(fw, scheme_at) not in ((0x121212, 0xedeeff), (0xf4ecd8, 0x112233))


@pytest.mark.parametrize('line', [b'list mark none', b'album art inset', b'album header', b'playing lock centred', b'icon #ffcc88', b'icon mono', b'home mark dot', b'home mark none'])
def test_a_line_that_shows_makes_the_file_count_its_starts(fw, card, line):
    """Such a file changes what a start draws, so one that never finishes is set aside after two like any other."""
    card.files[DST] = theme_file(line)
    start(fw, THEME=INDEX['compact'])
    assert card.files[TRY] == b'1' and fw.fn('card_theme_on', C.c_int)() == 1


@pytest.mark.parametrize('line, override', [(b'transitions classic', 'motion_theme'), (b'coverflow popup', 'track_panel_theme')])
def test_a_theme_with_only_a_motion_or_track_list_override_loses_it_after_two_failed_starts(fw, card, line, override):
    card.files[DST] = theme_file(line)
    start(fw, THEME=INDEX['compact'])
    base = fw.fn('theme', C.c_void_p)()
    current = fw.fn(override, C.c_void_p)
    assert current() != base and card.files[TRY] == b'1'
    card.files[TRY] = b'2'
    fw.fn('card_theme_load', None)()
    assert current() == base and DST not in card.files and BAD in card.files


@pytest.mark.parametrize('base, line, enabled', [
    ('compact', b'album header', True), ('compact', b'album header extra', False),
    ('compact', b'album art inset', False), ('classic-light', b'album header', False)])
def test_album_header_is_an_independent_compact_option(fw, card, base, line, enabled):
    card.files[DST] = theme_file(line, b'controls raised')
    start(fw, THEME=INDEX[base])
    assert fw.fn('card_theme_album_header', C.c_int)() == enabled


def test_the_play_all_row_under_an_album_heading_lines_up_with_it(fw, world, card):
    from test_nav_paint import action_view
    card.files[DST] = theme_file(b'album header')
    strings(fw)
    start(fw, THEME=INDEX['compact'])
    view, (label, play) = action_view(world, 2)
    world.box(view, 0, 94, 375, 40)  # the album header's height
    fw.fn('navigation__action_row', None, C.c_void_p)(view)
    assert world.at(label)[:3] == (30, 0, 280) and world.at(play)[:3] == (0, 0, 300)
    assert world[label].props['style:normal:font_size'] == 20


@pytest.mark.parametrize('base, line, inset', [
    ('compact', b'album art inset', True), ('compact', b'', False),
    ('compact', b'album art inset 4', False), ('classic-light', b'album art inset', False)])
def test_album_art_inset_sizes_the_cover_and_playing_mark_once(fw, card, world, base, line, inset):
    strings(fw)
    card.files[DST] = theme_file(line, b'corners 11 6 0')
    start(fw, THEME=INDEX[base])
    row = world.add(None, 'row', 'button', (20, 0, 335, 52))
    art = world.add(row, 'img_icon', 'image', (48, 0, 52, 52))
    shade = world.add(art, 'img_gifbg', 'image', (0, 0, 50, 52))
    mark = world.add(shade, 'playing_gif_medium', 'gif', (0, 0, 50, 50))
    text = world.add(row, 'view_info', box=(112, 0, 232, 52))
    place = fw.fn('row_layout__place_art_row', None, C.c_void_p, C.c_void_p, C.c_uint, C.c_void_p)
    for _ in range(2):  # stock reuses the row as the list scrolls
        place(fw.fn('theme', C.c_void_p)(), row, 2, text)
        assert world.at(art) == ((6, 4, 44, 44) if inset else (2, 0, 52, 52))
        assert world.at(shade) == ((0, 0, 44, 44) if inset else (0, 0, 50, 52))
        assert world.at(mark) == ((0, 0, 44, 44) if inset else (0, 0, 50, 50))
        assert world.at(text) == (60, 0, 232, 52) and world.at(row) == (20, 0, 335, 52)
    if inset:
        shape = fw.fn('navigation__sel_shape', C.c_int, C.c_void_p, C.c_void_p)
        assert shape(row, (C.c_int * 4)(0, 0, 375, 52)) == 11


@pytest.mark.parametrize('base', ['minimal', 'modern'])
def test_album_art_inset_is_nothing_without_art_columns(fw, card, world, base):
    """Its start isn't counted, so it is there for a switch to Compact, and the highlight keeps clear of the full-size cover."""
    row = world.add(None, 'row', 'button', (20, 0, 335, 68))
    world.add(row, 'img_icon', 'image', (8, 0, 52, 68))
    shape = fw.fn('navigation__sel_shape', C.c_int, C.c_void_p, C.c_void_p)
    card.files[DST] = theme_file(b'album art inset')
    start(fw, THEME=INDEX[base])
    assert TRY not in card.files and fw.fn('card_theme_on', C.c_int)() == 0
    card.files[DST] = theme_file(b'album art inset', b'corners 11 6 0')
    fw.fn('card_theme_load', None)()
    assert shape(row, (C.c_int * 4)(0, 0, 375, 68)) == 2


@pytest.mark.parametrize('name, size', [(b'default_album_small', 52), (b'file:///mnt/mmc/.sldp/abc0.jpg', 80)])
@pytest.mark.parametrize('rounded', [0, 1])
def test_album_art_inset_has_matching_corners_after_scaling(fw, card, bitmaps, name, size, rounded):
    strings(fw)
    card.files[DST] = theme_file(b'album art inset')
    start(fw, THEME=INDEX['compact'], ROUNDED=rounded)
    rows = [[WHITE] * size for _ in range(size)]
    if size == 52:  # the placeholder already has transparent corners
        rows[0][:3] = [(0, 0, 0, 0)] * 3
    bm = bitmaps(fw, rows)
    image_add(fw, name, bm)
    samples = [i * ((size << 16) // 44) >> 16 for i in range(44)]
    alpha = [[bm.get(x, y)[3] for x in samples] for y in samples]
    assert alpha == alpha[::-1] and all(row == row[::-1] for row in alpha)
    assert alpha[0][0] == (0 if rounded else 255) and alpha[0][3] == 255


@pytest.mark.parametrize('name, size', [(b'default_album_small', 52), (b'file:///mnt/mmc/.sldp/abc0.jpg', 80)])
@pytest.mark.parametrize('rounded', [0, 1])
def test_inset_covers_filter_both_axes_at_the_displayed_pixel_centres(fw, card, bitmaps, name, size, rounded):
    strings(fw)
    card.files[DST] = theme_file(b'album art inset')
    start(fw, THEME=INDEX['compact'], ROUNDED=rounded)
    rows = [[(0, 255 * (y % 2), 255 * (x % 2), 255) for x in range(size)] for y in range(size)]
    bm = bitmaps(fw, rows, fmt=3)
    image_add(fw, name, bm)
    for i in range(44):
        p = (i + .5) * size / 44 - .5
        expected = 255 * (1 - abs(p % 2 - 1))
        x, mid = i * ((size << 16) // 44) >> 16, size // 2 - 1
        assert bm.get(x, mid)[2] == pytest.approx(expected, abs=1)
        assert bm.get(mid, x)[1] == pytest.approx(expected, abs=1)
        assert bm.get(x, mid)[::3] == (0, 255)
    assert bm.padding() == {b'\x5a' * 8}


@pytest.mark.parametrize('reverse', [False, True])
def test_a_pair_follows_the_stored_auto_hours_from_start_and_across_midnight(fw, card, clock, scheme_at, reverse):
    card.files.update({PICK: DARK, PAIR: LIGHT} if reverse else {PICK: LIGHT, PAIR: DARK})
    clock['hour'] = 22
    start(fw, THEME=INDEX['compact'], THEME_ID='ink' if reverse else 'slate', LIGHT=2, LIGHTFROM=2130, LIGHTUNTIL=515)
    apply = fw.fn('light_apply', None, C.c_void_p)
    assert paper_ink(fw, scheme_at) == (0xf4ecd8, 0x112233)
    for h, m, day in [(5, 14, True), (5, 15, False), (21, 29, False), (21, 30, True)]:
        apply((C.c_int * 11)(0, m, h))
        assert fw.fn('ipod_light', C.c_int)() == day
        assert paper_ink(fw, scheme_at) == ((0xf4ecd8, 0x112233) if day else (0x121212, 0xedeeff))
        assert fw.fn('card_theme_home_mark_color', C.c_uint)() == (0 if day else 0x1ff8800)
        assert fw.fn('card_theme_icon_tint', C.c_uint)() == (0 if day else 0x1ffcc88)
        assert scheme(fw)[0][0] == (0x112233 if day else 0x004488)
    assert len(fw.calls('image_manager_unload_all')) == 2 and not writes(fw)


def test_a_pair_leaves_light_mode_open_for_off_on_and_auto(fw, card, clock, scheme_at):
    card.files.update({PICK: LIGHT, PAIR: DARK})
    clock['hour'] = 22
    ui = Ui(fw)
    page = appearance(fw, ui, THEME=str(INDEX['compact']).encode(), THEME_ID=b'slate', LIGHT=b'0')
    assert labels(page, 'Light Mode') == ['Light Mode: Off'] and paper_ink(fw, scheme_at)[0] == 0x121212
    ui.click(button_of(page.view(), 'Light Mode'))
    for mode, bg in [('On', 0xf4ecd8), ('Auto', 0x121212), ('Off', 0x121212)]:
        ui.click(button_of(page.view(), 'Light Mode'))
        assert labels(page, 'Light Mode') == ['Light Mode: ' + mode] and paper_ink(fw, scheme_at)[0] == bg
    assert writes(fw) == [('LIGHT', 1), ('LIGHT', 2), ('LIGHT', 0)]


@pytest.mark.parametrize('paired', [False, True])
def test_centred_glass_labels_follow_auto_from_settings_and_the_clock(fw, card, clock, st, paired):
    strings(fw)
    fw.mock('stock_systemset_trampoline', lambda *_: 0)
    if paired:
        card.files[PICK] = DARK.replace(b'end\n', b'material glass\ncolor muted #b4bbcb\nend\n')
        card.files[PAIR] = LIGHT.replace(b'end\n', b'color muted #45331c\nend\n')
        day, night = 0x45331c, 0xb4bbcb
    else:
        card.files[PICK] = theme_file(b'name Ink', b'base compact', b'material glass')
        day, night = 0x6e6e73, 0x98989d  # the base's quiet colours without a card page
    clock['hour'] = 22
    ui = Ui(fw)
    win = ui.window('playing_page')
    labels = [ui.add('label', win, name=k) for k in ('label_playtime', 'label_ipod_remain', 'scrlabel_artist')]
    page = appearance(fw, ui, THEME=str(INDEX['compact']).encode(), THEME_ID=b'ink', NPCENTRED=b'1', LIGHT=b'1')
    for key, w in zip(('np_win', 'np_elapsed', 'np_remain'), (win, *labels[:2])):
        st(key, C.c_void_p).value = w.addr
    st('np_open_layout').value = 1
    fw.fn('np_centred_open', None, C.c_void_p)(win.addr)
    fw.fn('np_theme', None)()

    def check(ink):
        for label in labels:
            st('paint_w', C.c_void_p).value = label.addr
            for state in ('normal', 'disable'):
                stored = label.props['style:' + state + ':text_color']
                assert style_color(fw, stored, b'text_color') == rgba(ink)
        st('paint_w', C.c_void_p).value = None

    check(day)
    ui.click(button_of(page.view(), 'Light Mode'))
    ui.click(button_of(page.view(), 'Light Mode'))  # On to Auto, already night
    check(night)
    for hour, ink in [(7, day), (19, night)]:
        fw.fn('light_apply', None, C.c_void_p)((C.c_int * 11)(0, 0, hour))
        check(ink)


@pytest.mark.parametrize('partner', [None, DARK[:-5], DARK.replace(b'compact', b'modern'), DARK.replace(b'slate', b'other'),
                                     DARK.replace(b'121212', b'ffffff'), DARK.replace(b'color bg', b'unused')])
def test_a_missing_or_incompatible_partner_leaves_the_pick_fixed(fw, picks, partner, scheme_at):
    picks.files[THEME_DIR + 'theme.txt'] = LIGHT
    if partner:
        picks.files[INK_DIR + 'theme.txt'] = partner
    assert pick_copy(fw) == INDEX['compact'] and PAIR not in picks.files
    if partner:  # a stale or damaged flash copy must be checked again at boot
        picks.files[PAIR] = partner
    start(fw, THEME=INDEX['compact'], THEME_ID='slate', LIGHT=0)
    assert fw.fn('card_theme_sets', C.c_int, C.c_int)(6) and paper_ink(fw, scheme_at)[0] == 0xf4ecd8


def test_picking_or_updating_a_pair_copies_both_sets_of_pictures_but_only_the_picked_fonts(fw, store):
    store.files.update({THEME_DIR + 'theme.txt': LIGHT, INK_DIR + 'theme.txt': DARK, INK_DIR + 'regular.ttf': b'ink',
                        INK_DIR + 'playing.png': b'night', THEME_DIR + 'playing.png': b'day'})
    assert pick_copy(fw) == INDEX['compact']
    assert store.files[PAIR] == DARK and store.files[PAIR + '.playing.png'] == b'night'
    assert store.files[PICK + '.playing.png'] == b'day' and PAIR + '.regular.ttf' not in store.files
    fw.fn('theme_removing', None, C.c_char_p)(b'ink')
    assert store.files[PICK] == LIGHT and not any(p.startswith(PAIR) for p in store.files)
    store.files[INK_DIR + 'playing.png'] = b'new'
    fw.fn('theme_sync', None, C.c_char_p)(b'ink')
    assert store.files[PAIR + '.playing.png'] == b'new'
    fw.fn('theme_unpick', None)()
    assert not any(p.startswith(PICK) for p in store.files)


def test_a_store_job_says_what_it_did_to_the_theme_in_use_and_another_theme_s_does_nothing(fw, store):
    """docs/internals.md: theme_sync and theme_removing answer the toast for the next start, or 0: the job's own."""
    store.files.update({THEME_DIR + 'theme.txt': LIGHT, INK_DIR + 'theme.txt': DARK})
    assert pick_copy(fw) == INDEX['compact'] and store.files[PAIR] == DARK
    sync_pick, remove = (fw.fn(name, C.c_char_p, C.c_char_p) for name in ('theme_sync', 'theme_removing'))
    was = dict(store.files)
    assert sync_pick(b'ember') is None and remove(b'ember') is None and store.files == was
    store.files[INK_DIR + 'theme.txt'] = DARK[:-4]  # its download cut short
    assert sync_pick(b'ink') == b'Could not save theme' and store.files[PAIR] == DARK
    store.files[INK_DIR + 'theme.txt'] = newer = DARK.replace(b'#121212', b'#131313')
    assert sync_pick(b'ink') == b'Theme saved. Restart to apply' and store.files[PAIR] == newer
    assert remove(b'ink') == b'Theme removed. Restart to finish' and PAIR not in store.files and store.files[PICK] == LIGHT
    fw.fn('theme_unpick', None)()  # a built-in theme picked: slate's id stays in config.ini
    was = dict(store.files)
    assert sync_pick(b'slate') is None and remove(b'slate') is None and store.files == was


def test_a_theme_on_minimal_has_its_pair_its_variants_and_its_updates(fw, store):
    """Minimal's number is 0, which is no failure."""
    light, dark = (t.replace(b'base compact', b'base minimal') for t in (LIGHT, DARK))
    store.files.update({THEME_DIR + 'theme.txt': light, INK_DIR + 'theme.txt': dark})
    assert pick_copy(fw) == INDEX['minimal'] == 0 and (store.files[PICK], store.files[PAIR]) == (light, dark)
    sync_pick = fw.fn('theme_sync', C.c_char_p, C.c_char_p)
    assert sync_pick(b'slate') == sync_pick(b'ink') == b'Theme saved. Restart to apply'
    store.files.update({THEME_DIR + 'theme.txt': VARIANTS.replace(b'base compact', b'base minimal'),
                        THEME_DIR + 'variants/sky/theme.txt': b'color bg #abcdef'})
    assert pick_copy(fw, b'sky') == 0 and store.files[PICK].endswith(b'color bg #abcdef\nvariant-id sky\nend\n')
    store.files[THEME_DIR + 'variants/sky'] = b''  # its folder
    assert fw.fn('theme_package_ok', C.c_int, C.c_char_p, C.c_char_p)(THEME_DIR[:-1].encode(), None) == 1


def test_a_pick_without_a_partner_keeps_none_of_the_last_one_s_and_leaves_light_mode(fw, store, st):
    """docs/internals.md: ending a pick removes both sets."""
    ember = '/mnt/mmc/Q2Pod/themes/ember/'
    store.files.update({THEME_DIR + 'theme.txt': LIGHT, INK_DIR + 'theme.txt': DARK, INK_DIR + 'playing.png': b'night',
                        ember + 'theme.txt': STORE.replace(b'Slate', b'Ember')})
    assert pick_copy(fw) == INDEX['compact'] and PAIR + '.playing.png' in store.files
    assert fw.fn('theme_pick__pick_copy', C.c_int, C.c_char_p, C.c_char_p, C.c_int)(b'ember', None, 0) == INDEX['compact']
    assert not any(p.startswith(PAIR) for p in store.files)
    st('light').value = 0
    store.files[PICK] = LIGHT  # names a partner the card hasn't
    fw.fn('theme_pick__pick_lines', None, C.c_int)(-1)
    assert writes(fw) == []


@pytest.mark.parametrize('mode', [0, 1, 2])
def test_picking_a_pair_starts_on_the_picked_half_unless_auto(fw, store, st, mode):
    store.files.update({PICK: LIGHT, PAIR: DARK})
    st('light').value = mode
    fw.fn('theme_pick__pick_lines', None, C.c_int)(-1)
    assert writes(fw) == ([] if mode == 2 else [('LIGHT', 1)])


def test_staging_extra_pictures_must_leave_the_database_reserve(fw, picks):
    free = iter((3 * MB, 2 * MB - 4096))
    def space(path, out, *_):
        C.c_uint.from_address(out + 4).value = 4096
        C.c_uint.from_address(out + 28).value = next(free) // 4096
    fw.mock('fw_statfs', space)
    picks.files.update({THEME_DIR + f: bytes(SMALL.get(f, CAP)) for f in FILES})
    assert pick_copy(fw) == -1 and copies(picks) == EARLIER and not staged(picks)


# A theme's own accents ("accent #rrggbb NAME" lines), which Appearance's Accent picks among
OWN = theme_file(b'name Tones', b'accent #445566', b'accent #336699 Blue', b'accent #c04a8a Rose', b'accent #ffee88 Pale Gold')


def own(fw):
    """The shown half's own accents, (name, swatch) each, and the pick among them."""
    name, rgb = fw.fn('card_theme_accent_name', C.c_char_p, C.c_int), fw.fn('card_theme_accent_rgb', C.c_uint, C.c_int)
    return [(name(i).decode(), rgb(i)) for i in range(fw.fn('card_theme_accents', C.c_int)())], fw.fn('card_theme_accent', C.c_int)()


def listed(ct):
    """ct's list as the parse left it: (name, 1 << 24 | colour) each."""
    names, colours = ct('names', C.c_char * 16 * 16), ct('list', C.c_uint * 16)
    return [(names[i].value.decode(), colours[i]) for i in range(ct('listed', C.c_int).value)]


def test_a_themes_own_accents_are_its_list_and_it_starts_on_the_first(fw, card):
    card.files[DST] = OWN
    start(fw, THEME=INDEX['compact'])
    accents, at = own(fw)
    assert [name for name, _ in accents] == ['Blue', 'Rose', 'Pale Gold'] and at == 0
    assert [c for _, c in accents][:2] == [0x336699, 0xc04a8a]  # white reads on them as they are
    gold = accents[2][1]  # drawn as an accent is: darkened until white reads on it
    assert on_white(gold) >= 3 and all((gold >> k & 255) < (0xffee88 >> k & 255) for k in (0, 8, 16))
    assert scheme(fw)[0] == tones(0x336699)  # over the plain line, which firmware without lists reads
    assert not fw.fn('card_theme_sets', C.c_int, C.c_int)(0)  # Accent is the owner's to pick


@pytest.mark.parametrize('line, taken', [
    (b'accent #336699 Blue', ('Blue', 0x1336699)), (b'accent #33AAff Deep Sky Blue', ('Deep Sky Blue', 0x133aaff)),
    (b'accent #336699 ' + b'x' * 15, ('x' * 15, 0x1336699)), (b'accent #336699 Bl\xc3\xa5', ('Blå', 0x1336699)),
    (b'accent #336699 ' + b'x' * 16, None),  # a name past 15 bytes
    (b'accent #336699  Blue', None), (b'accent #336699 Blue ', None), (b'accent #336699 Deep  Blue', None),
    (b'accent #336699\tBlue', None), (b'accent #336699 ', None), (b'accent #33669 Blue', None),
    (b'accent #3366991 Blue', None), (b'accent  #336699 Blue', None), (b'accent #336699 Bl\x07ue', None),
    (b'Accent #336699 Blue', None), (b'accents #336699 Blue', None)])
@pytest.mark.parametrize('nl', [b'\n', b'\r\n'])
def test_an_accent_line_with_a_name_is_listed_and_one_out_of_shape_is_skipped(fw, ct, line, taken, nl):
    assert parse(fw, theme_file(b'accent #445566', line, b'accent #c04a8a Rose', nl=nl)) == 1
    assert listed(ct) == ([taken] if taken else []) + [('Rose', 0x1c04a8a)]
    assert ct('accent').value == 0x1445566  # the plain line is read as before, whatever follows it


def test_a_list_holds_sixteen_accents_and_a_parse_starts_it_again(fw, ct):
    lines = [b'accent #%06x Tone %d' % (0x101010 * (i % 15 + 1), i) for i in range(18)]
    parse(fw, theme_file(*lines))
    assert listed(ct) == [('Tone %d' % i, 0x1000000 | 0x101010 * (i % 15 + 1)) for i in range(16)]
    parse(fw, theme_file(b'accent #336699 Blue'))
    assert listed(ct) == [('Blue', 0x1336699)]
    parse(fw, theme_file(b'accent #336699'))
    assert listed(ct) == []


@pytest.mark.parametrize('saved, at', [(None, 0), (0, 0), (1, 1), (2, 2), (3, 0), (15, 0), (16, 0)])
def test_the_saved_pick_is_the_starts_accent_and_the_first_when_it_is_past_the_list(fw, card, saved, at):
    card.files[DST] = OWN
    start(fw, THEME=INDEX['compact'], **({} if saved is None else {'THEME_ACCENT': saved}))
    accents, shown = own(fw)
    assert shown == at and scheme(fw)[0] == tones(accents[at][1])


def test_a_theme_without_a_list_is_as_it_was(fw, card):
    """Its plain accent sets Accent, and the saved pick of another theme's list is not read."""
    card.files[DST] = AUBERGINE
    start(fw, THEME=INDEX['compact'], THEME_ACCENT=2)
    assert own(fw) == ([], 0) and scheme(fw)[0] == tones(0xc04a8a)
    assert fw.fn('card_theme_sets', C.c_int, C.c_int)(0)
    assert not [a for _, a in fw.calls('toolsReadConfig') if C.string_at(a[2]) == b'THEME_ACCENT']


def test_a_pick_among_them_is_saved_and_the_scheme_takes_its_tones_at_once(fw, card):
    card.files[DST] = OWN
    start(fw, THEME=INDEX['compact'])
    assert scheme(fw)[0] == tones(0x336699)
    fw.fn('card_theme_accent_pick', None, C.c_int)(1)
    assert writes(fw) == [('THEME_ACCENT', 1)] and own(fw)[1] == 1
    assert scheme(fw)[0] == tones(0xc04a8a)


def test_a_pick_the_flash_refuses_is_not_taken(fw, card):
    card.files[DST] = OWN
    start(fw, THEME=INDEX['compact'])
    fw.mock('write_int_config', lambda *_: -1)
    assert fw.fn('card_theme_accent_pick', C.c_int, C.c_int)(1) == 0
    assert own(fw)[1] == 0 and scheme(fw)[0] == tones(0x336699)


def test_a_pick_fits_the_selected_rows_text_again_from_the_stated_one(fw, card, scheme_at):
    """A stated grey reads on a dark accent as it is, and is darkened to read on a pale one. Back on the dark one it
    is the stated grey again, not the pale one's text fitted a second time."""
    card.files[DST] = theme_file(b'accent #112233 Navy', b'accent #ffee88 Pale Gold', b'color bg #191819', b'color select-text #888888')
    strings(fw)
    start(fw, THEME=INDEX['compact'])
    pick = fw.fn('card_theme_accent_pick', None, C.c_int)
    def text():
        tone, flags, s = scheme(fw)
        return tone[0], flags, C.c_uint.from_address(s + scheme_at['sel_text']).value
    assert text() == (0x112233, 4, 0x888888)  # SCHEME_SEL: a selected row's text of its own
    pick(1)
    gold, flags, on_gold = text()
    assert flags == 4 and (luminance(gold) + .05) / (luminance(on_gold) + .05) >= 3
    pick(0)
    assert text() == (0x112233, 4, 0x888888)


@pytest.mark.parametrize('pick', [0, 1, 2])
def test_a_list_gives_the_selected_row_white_text_and_marks_of_its_own_on_a_page(fw, card, scheme_at, pick):
    """Neither select nor select-text is stated: with a list and a page colour the selected row still takes white, as
    it is (every accent is drawn for white to read on it, the pale one too), so its marks are the text's and the
    picker's checked dot is not the accent on itself. Without a list, or without a page, it is as it was."""
    def text():
        tone, flags, s = scheme(fw)
        return flags, C.c_uint.from_address(s + scheme_at['sel_text']).value
    card.files[DST] = OWN.replace(b'end\n', b'color bg #191819\nend\n')
    strings(fw)
    start(fw, THEME=INDEX['compact'], THEME_ACCENT=pick)
    assert text() == (4, 0xffffff)  # SCHEME_SEL
    for other in (2, 0, 1):  # and after a pick
        fw.fn('card_theme_accent_pick', None, C.c_int)(other)
        assert text() == (4, 0xffffff)


@pytest.mark.parametrize('lines', [(b'accent #c04a8a', b'color bg #191819'), (b'accent #c04a8a Rose',)])
def test_without_a_list_or_without_a_page_the_selected_row_keeps_the_rows_own_text(fw, card, lines):
    card.files[DST] = theme_file(*lines)
    strings(fw)
    start(fw, THEME=INDEX['compact'])
    assert scheme(fw)[:2] == (tones(0xc04a8a), 0)
    if fw.fn('card_theme_accents', C.c_int)():
        fw.fn('card_theme_accent_pick', None, C.c_int)(0)
        assert scheme(fw)[:2] == (tones(0xc04a8a), 0)


PAIRED = (theme_file(b'name Slate', b'base compact', b'pair ink', b'color bg #f4ecd8', b'accent #336699 Blue', b'accent #883344 Wine'),
          theme_file(b'name Ink', b'base compact', b'pair slate', b'color bg #121212', b'accent #224488 Blue', b'accent #aa3355 Wine',
                     b'accent #445566 Steel'))


@pytest.mark.parametrize('saved, light, dark', [(0, 0x336699, 0x224488), (1, 0x883344, 0xaa3355), (2, 0x336699, 0x224488)])
def test_a_pairs_halves_each_take_the_pick_from_their_own_list(fw, card, st, saved, light, dark):
    """One saved pick for both: each half's accent at it. The longer list is cut to the shorter (the dark half's
    third goes), so a pick is in both and Accent's rows, built in one half, hold when Auto shows the other."""
    card.files.update({PICK: PAIRED[0], PAIR: PAIRED[1]})
    strings(fw)
    start(fw, THEME=INDEX['compact'], THEME_ID='slate', LIGHT=0, THEME_ACCENT=saved)
    at = saved if saved < 2 else 0
    assert scheme(fw)[0][0] == dark and [name for name, _ in own(fw)[0]] == ['Blue', 'Wine'] and own(fw)[1] == at
    st('light').value = 1
    fw.fn('card_theme_light', None)()
    assert scheme(fw)[0][0] == light and [name for name, _ in own(fw)[0]] == ['Blue', 'Wine'] and own(fw)[1] == at


@pytest.mark.parametrize('reverse', [False, True])
def test_a_pair_with_a_list_in_one_half_alone_has_none(fw, card, st, reverse):
    """The shorter list is none: the half with a plain accent keeps it and sets Accent there, and the saved pick of
    another theme's list is not read."""
    plain = PAIRED[0].replace(b'accent #336699 Blue\naccent #883344 Wine', b'accent #336699')
    listed_half = PAIRED[1].replace(b'color bg #121212', b'color bg #121212\naccent #445566')
    card.files.update({PICK: listed_half, PAIR: plain} if reverse else {PICK: plain, PAIR: listed_half})
    strings(fw)
    start(fw, THEME=INDEX['compact'], THEME_ID='ink' if reverse else 'slate', LIGHT=0, THEME_ACCENT=1)
    assert own(fw) == ([], 0) and scheme(fw)[0][0] == 0x445566 and fw.fn('card_theme_sets', C.c_int, C.c_int)(0)
    st('light').value = 1
    fw.fn('card_theme_light', None)()
    assert own(fw) == ([], 0) and scheme(fw)[0][0] == 0x336699 and fw.fn('card_theme_sets', C.c_int, C.c_int)(0)
    assert not [a for _, a in fw.calls('toolsReadConfig') if C.string_at(a[2]) == b'THEME_ACCENT']


def test_color_raw_applies_only_to_the_half_that_requests_it(fw, card, st):
    light, dark = PAIRED
    card.files[PICK] = light.replace(b'#336699', b'#ffffff')
    card.files[PAIR] = dark.replace(b'#224488', b'#ffffff').replace(b'end\n', b'color raw\nend\n')
    strings(fw)
    start(fw, THEME=INDEX['compact'], THEME_ID='slate', LIGHT=0)
    swatch = fw.fn('card_theme_accent_rgb', C.c_uint, C.c_int)
    assert scheme(fw)[0][0] == swatch(0) == 0xffffff
    st('light').value = 1
    fw.fn('card_theme_light', None)()
    assert scheme(fw)[0][0] == swatch(0) != 0xffffff
    del card.files[PAIR]
    st('light').value = 0
    fw.fn('card_theme_load', None)()
    assert scheme(fw)[0][0] == swatch(0) != 0xffffff


def test_a_pick_recolours_both_halves_of_a_pair(fw, card, st):
    card.files.update({PICK: PAIRED[0], PAIR: PAIRED[1]})
    strings(fw)
    start(fw, THEME=INDEX['compact'], THEME_ID='slate', LIGHT=0)
    assert scheme(fw)[0][0] == 0x224488
    fw.fn('card_theme_accent_pick', None, C.c_int)(1)
    assert scheme(fw)[0] == tones(0xaa3355) and writes(fw) == [('THEME_ACCENT', 1)]
    st('light').value = 1
    fw.fn('card_theme_light', None)()
    assert scheme(fw)[0] == tones(0x883344)


@pytest.mark.parametrize('stored', [{}, dict(ACCENT=O['CUSTOM_ACCENT'], ACCENT_R=255, ACCENT_G=255, ACCENT_B=255)])
def test_appearances_accent_names_the_pick_and_its_picker_lists_the_themes_own(fw, card, stored):
    card.files[DST] = OWN
    ui = Ui(fw)
    seen = toasts(fw)
    page = appearance(fw, ui, THEME=str(INDEX['compact']).encode(), **stored)
    parent = page.view()
    assert labels(page, 'Accent') == ['Accent: Blue']
    ui.click(button_of(parent, 'Accent'))
    assert page.title() == 'Accent' and not seen  # no "Set by theme"
    assert picker(page.view()) == [('Blue', 'select'), ('Rose', 'unselect'), ('Pale Gold', 'unselect')]
    ui.click(button_of(page.view(), 'Rose'))
    ui.click(button_of(page.view(), 'Rose'))
    assert writes(fw) == [('THEME_ACCENT', 1)]
    assert picker(page.view()) == [('Blue', 'unselect'), ('Rose', 'select'), ('Pale Gold', 'unselect')]
    assert button_of(parent, 'Accent').labels()[0].text == 'Accent: Rose'
    assert scheme(fw)[0] == tones(0xc04a8a)


def test_a_themes_own_accent_the_flash_refuses_keeps_the_old_one_ticked_and_says_so(fw, card):
    card.files[DST] = OWN
    ui, seen = Ui(fw), toasts(fw)
    page = appearance(fw, ui, THEME=str(INDEX['compact']).encode())
    parent = page.view()
    ui.click(button_of(parent, 'Accent'))
    fw.mock('write_int_config', lambda *_: -1)
    ui.click(button_of(page.view(), 'Rose'))
    assert seen == [b'Could not save setting'] and scheme(fw)[0] == tones(0x336699)
    assert picker(page.view()) == [('Blue', 'select'), ('Rose', 'unselect'), ('Pale Gold', 'unselect')]
    assert button_of(parent, 'Accent').labels()[0].text == 'Accent: Blue'
    fw.mock('write_int_config', lambda *_: 0)
    ui.click(button_of(page.view(), 'Rose'))
    assert len(seen) == 1 and scheme(fw)[0] == tones(0xc04a8a)


def test_a_themes_own_accent_leaves_the_base_themes_as_it_was(fw, card):
    """The base's accent is what is remembered for it (theme_memory.c), and what it shows once the theme is off."""
    card.files[DST] = OWN
    ui = Ui(fw)
    page = appearance(fw, ui, THEME=str(INDEX['compact']).encode(), ACCENT=3)
    accent = fw.fn('accent', C.c_int)
    ui.click(button_of(page.view(), 'Accent'))
    ui.click(button_of(page.view(), 'Rose'))
    assert own(fw)[1] == 1 and accent() == 3


def test_the_pickers_swatches_are_the_themes_accents_as_drawn(fw, card):
    card.files[DST] = OWN
    ui = Ui(fw)
    page = appearance(fw, ui, THEME=str(INDEX['compact']).encode())
    ui.click(button_of(page.view(), 'Accent'))
    canvas = Canvas(fw)
    for item, (_, rgb) in zip(page.view().children, own(fw)[0]):
        fw.fn('accent_paint', None, C.c_void_p, C.c_void_p)(item.addr, canvas.p)
        assert canvas.rounded[-1][1:] == (rgba(rgb), 9)
    drawn = len(canvas.rounded)
    item = page.view().children[0]
    item.props['_accent'] = 4  # past the theme's three, though the base has a scheme there
    fw.fn('accent_paint', None, C.c_void_p, C.c_void_p)(item.addr, canvas.p)
    assert len(canvas.rounded) == drawn


@pytest.mark.parametrize('saved, written', [(None, []), (0, []), (2, [('THEME_ACCENT', 0)])])
def test_a_pick_of_a_theme_starts_on_the_first_of_its_accents(fw, store, st, saved, written):
    if saved is not None:
        Config(fw, THEME_ID=b'slate', THEME_ACCENT=str(saved).encode())
    st('light').value = 2  # Auto: the pick writes no half
    fw.fn('theme_pick__pick_lines', None, C.c_int)(-1)
    assert writes(fw) == written


def test_a_pick_never_transfers_blur_from_the_running_theme(fw, store, st):
    store.files[PICK] = theme_file(b'name Slate', b'base compact', b'blur on', b'coverflow blur on', b'popup blur on')
    st('light').value = 2
    fw.fn('theme_pick__pick_lines', None, C.c_int)(-1)
    assert not writes(fw)


def test_raised_controls_are_opt_in(fw):
    raised = fw.fn('card_theme_raised', C.c_int)
    for line, on in [(b'controls raised', 1), (b'controls raised extra', 0), (b'panel modern', 0)]:
        assert parse(fw, theme_file(line)) and raised() == on


@pytest.mark.parametrize('line, want', [
    (b'blur dim 0', 0), (b'blur dim 35', 35), (b'blur dim 90', 90), (b'blur dim 040', 40),
    (b'blur dim 91', -1), (b'blur dim -1', -1), (b'blur dim 35 extra', -1), (b'blur dim 35 ', -1),
    (b'blur dim  35', -1), (b'blur dim 0040', -1), (b'blur dim x', -1), (b'blur dim', -1), (b'blur on', -1),
    (b'blur dim ', -1), (b'blur dim -0', -1), (b'blur dim +1', -1), (b'blur dim 0\r0', -1),
])
def test_blur_dim_takes_zero_to_ninety(fw, line, want):
    assert parse(fw, theme_file(line)) and fw.fn('card_theme_blur_dim', C.c_int)() == want


@pytest.mark.parametrize('lines, dim, on', [
    ((b'blur on', b'blur dim 40'), 40, 1),
    ((b'blur dim 40', b'blur on'), 40, 1),
    ((b'blur dim 40',), 40, 0),
    ((b'blur dim 0',), 0, 0),
    ((b'blur on', b'blur dim 40', b'blur off'), 40, 0),
    ((b'blur on', b'blur dim 0', b'blur dim 40', b'blur dim 91', b'blur dim'), 40, 1),
])
def test_blur_dim_is_a_studio_setting_independent_of_the_blur_switch(fw, card, lines, dim, on):
    card.files[DST] = theme_file(*lines, nl=b'\r\n')
    start(fw)
    assert pod_value(fw, 'POD_BLUR') == on
    assert fw.fn('card_theme_blur_dim', C.c_int)() == dim
    assert fw.fn('card_theme_on', C.c_int)() == 1 and card.files[TRY] == b'1'
    del card.files[DST]
    fw.fn('card_theme_load', None)()
    assert fw.fn('card_theme_blur_dim', C.c_int)() == -1 and not fw.fn('card_theme_on', C.c_int)()


@pytest.mark.parametrize('theme', ['classic-light', 'classic-modern'])
def test_classic_ignores_blur_dim(fw, card, theme):
    card.files[DST] = theme_file(b'blur dim 40')
    start(fw, THEME=INDEX[theme])
    assert fw.fn('card_theme_blur_dim', C.c_int)() == -1 and TRY not in card.files


def test_a_picked_themes_blur_dim_keeps_the_saved_switches(fw, card):
    card.files[PICK] = theme_file(b'name Slate', b'base compact', b'blur on', b'blur dim 40')
    start(fw, THEME=INDEX['compact'], THEME_ID='slate', BLUR_4_slate=2)
    assert not pod_value(fw, 'POD_BLUR') and pod_value(fw, 'POD_CF_BLUR')
    assert fw.fn('card_theme_blur_dim', C.c_int)() == 40 and fw.fn('card_theme_on', C.c_int)() == 2


# A theme's corners line: the selected row's radius and insets under Rounded Corners
def corners(fw, ct):
    x, y = C.c_int(-1), C.c_int(-1)
    return fw.fn('card_theme_round', C.c_int, C.c_void_p, C.c_void_p)(C.byref(x), C.byref(y)), x.value, y.value, list(ct('round', C.c_ubyte * 3))


@pytest.mark.parametrize('line, taken', [
    (b'corners 8 8 2', (8, 8, 2)), (b'corners 2 0 0', (2, 0, 0)), (b'corners 32 32 8', (32, 32, 8)), (b'corners 008 08 2', (8, 8, 2)),
    (b'corners 1 8 2', None), (b'corners 33 8 2', None), (b'corners 8 33 2', None), (b'corners 8 8 9', None),
    (b'corners 8 8', None), (b'corners 8 8 2 1', None), (b'corners 8  8 2', None), (b'corners 8 8 2 ', None),
    (b'corners -8 8 2', None), (b'corners 8 x 2', None), (b'corners 0008 8 2', None), (b'corners', None), (b'corner 8 8 2', None)])
@pytest.mark.parametrize('nl', [b'\n', b'\r\n'])
def test_a_corners_line_is_three_whole_numbers_in_bounds_or_skipped(fw, ct, line, taken, nl):
    assert parse(fw, theme_file(line, nl=nl)) == 1
    assert corners(fw, ct) == ((taken[0], taken[1], taken[2], list(taken)) if taken else (0, -1, -1, [0, 0, 0]))


def test_the_last_whole_corners_line_stands_and_a_parse_starts_again(fw, ct):
    parse(fw, theme_file(b'corners 8 8 2', b'corners 12 6 0', b'corners 40 6 0'))
    assert corners(fw, ct) == (12, 6, 0, [12, 6, 0])
    parse(fw, theme_file(b'accent #336699'))
    assert corners(fw, ct) == (0, -1, -1, [0, 0, 0])


@pytest.mark.parametrize('lines, written', [((b'corners 8 8 2',), [('ROUNDED', 1)]), ((b'corners 8 8 2', b'corners 9 9 9'), []),
                                            ((b'corners 9 9 9', b'corners 12 0 0'), [('ROUNDED', 1)]), ((), []),
                                            ((b'corners 8 8 2 extra words here',), [])])
def test_a_pick_with_a_corners_line_turns_rounded_corners_on(fw, store, st, lines, written):
    """As Home's and the clock's lines: the last one, written at the pick whatever the base's preset left."""
    store.files[PICK] = theme_file(b'name Slate', b'base compact', *lines)
    st('light').value = 2
    fw.fn('theme_pick__pick_lines', None, C.c_int)(-1)
    assert writes(fw) == written
