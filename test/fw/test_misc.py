"""The smaller patch files on their device path: Night Shift, lyrics' characters, Crossfade's page, the EQ page's
files and rules, and Up Next."""
import ctypes as C
import math
import os
import random
import struct
import subprocess

import pytest
import faults
import host
from conftest import Card as BaseCard, Dirent, block
from test_coverflow import exact
from test_peq_page import Band, E3, EqState, Preset, Ui

pytestmark = pytest.mark.usefixtures('stock_gapless')  # Crossfade's page has stock's Gapless on, as stock's default

CENTER, PREV, NEXT, PLAY = 218, 172, 173, 171
r = C.byref



def config(fw, values=None):
    """config.ini: toolsReadConfig(path, section, key, out, default), and write_int_config's calls."""
    values = dict(values or {})

    def read(path, section, key, out, default, *_):
        v = values.get(C.string_at(key).decode(), C.string_at(default).decode())
        C.memmove(out, str(v).encode() + b'\0', len(str(v)) + 1)
    fw.mock('toolsReadConfig', read)
    written = []
    fw.mock('write_int_config', lambda v, s, k, *_: written.append((C.string_at(k).decode(), C.c_int(v).value)))
    return written


class Card(BaseCard):
    """Names as latin1."""
    def name(self, path):
        return C.string_at(path).decode('latin1')


# Night Shift

class Ns(C.Structure):
    _fields_ = [*((k, C.c_int) for k in 'read on kelvin built dark saved_on saved_kelvin at0 at1 at2 at3 saved0 saved1 saved2 saved3'.split()),
                ('lcd', C.c_void_p), ('end', C.c_void_p), ('g', C.c_ubyte * 256), ('b', C.c_ubyte * 256), ('msa', C.c_int)]


class Lcd:
    """The screen's lcd as far as nightshift.c reads it, its frame buffer w x h in an exact allocation."""
    def __init__(self, w=4, h=3, line=None, rect=None):
        self.raw = C.create_string_buffer(0x200)
        self.w, self.h = w, h
        self.fb = exact(C.c_uint, w * h)
        struct.pack_into('<Q', self.raw, 0x110, C.addressof(self.fb))
        self.ints(0xb0, w, h)
        self.ints(0x124, w * 4 if line is None else line, 3)  # LCD_FORMAT: BGRA8888
        self.dirty(*(rect or (0, 0, w, h)))
        self.p = C.addressof(self.raw)

    def ints(self, off, *values):
        struct.pack_into(f'<{len(values)}i', self.raw, off, *values)

    def dirty(self, *rect):
        self.ints(0xf8, *rect)

    def pixels(self, value):
        self.fb[:] = [value] * (self.w * self.h)

    @property
    def end_frame(self):
        return struct.unpack_from('<Q', self.raw, 0x7c)[0]

    @end_frame.setter
    def end_frame(self, value):
        struct.pack_into('<Q', self.raw, 0x7c, value)


def ns(fw):
    return fw.var('nightshift__ns', Ns)


def warm(fw, lcd, kelvin=3400):
    s = ns(fw)
    s.kelvin = kelvin
    fw.fn('nightshift__warm', None, C.c_void_p)(lcd.p)
    return list(lcd.fb)


def helland(kelvin):
    t = kelvin / 100
    return 99.4708025861 * math.log(t) - 161.1195681661, 138.5177312231 * math.log(t - 10) - 305.0447927307


def test_each_temperature_is_helland_s_black_body_fit(fw):
    lcd = Lcd(1, 1)
    for k in range(2000, 5001, 100):
        lcd.pixels(0xffffffff)
        c = warm(fw, lcd, k)[0]
        green, blue = helland(k)
        assert abs((c >> 8 & 255) - green) <= 1, k
        assert abs((c & 255) - blue) <= 1, k
        assert c >> 16 == 0xf7ff, k  # red stays


def test_cooler_keeps_more_of_green_and_blue(fw):
    lcd = Lcd(1, 1)
    seen = []
    for k in range(2000, 5001, 100):
        lcd.pixels(0xffffffff)
        seen.append(warm(fw, lcd, k)[0])
    assert all((a >> 8 & 255) < (b >> 8 & 255) and (a & 255) < (b & 255) for a, b in zip(seen, seen[1:]))


def test_each_channel_scales_rounded_and_red_is_kept(fw):
    lcd = Lcd(4, 1)
    lcd.fb[:] = [0xff102030, 0xff000000, 0x00808080, 0x7fffffff]
    out = warm(fw, lcd, 2000)
    gs, bs = 137, 14  # NS_WARM's
    for before, after in zip([0xff102030, 0xff000000, 0x00808080, 0x7fffffff], out):
        assert after >> 24 == 0xf7 and after >> 16 & 255 == before >> 16 & 255
        assert after >> 8 & 255 == ((before >> 8 & 255) * gs + 127) // 255
        assert after & 255 == ((before & 255) * bs + 127) // 255


def test_a_warmed_pixel_is_not_warmed_twice_but_one_drawn_again_is(fw):
    lcd = Lcd(2, 1)
    lcd.pixels(0xffffffff)
    once = warm(fw, lcd)
    assert warm(fw, lcd) == once
    lcd.fb[0] = 0xffffffff
    assert warm(fw, lcd) == once


def test_only_the_frame_s_rect_is_touched(fw):
    lcd = Lcd(4, 3, rect=(1, 1, 2, 1))
    lcd.pixels(0xffffffff)
    out = warm(fw, lcd)
    changed = [i for i in range(12) if out[i] != 0xffffffff]
    assert changed == [5, 6]


@pytest.mark.parametrize('rect, want', (
    ((2, 1, 2**31 - 1, 2**31 - 1), [6, 7, 10, 11]), ((-2**31, 1, -1, 1), []),
    ((-2, -1, 3, 2), [0]), ((3, 2, 9, 9), [11]), ((0, 0, 99, 99), list(range(12))), ((3, 2, 1, 1), [11]),
    ((4, 0, 1, 1), []), ((0, 3, 1, 1), []), ((0, 0, 0, 3), []), ((0, 0, 3, 0), []), ((-5, 0, 3, 3), []), ((2, 1, -1, 1), [])))
def test_a_rect_past_the_screen_is_clipped(fw, rect, want):
    lcd = Lcd(4, 3, rect=rect)
    lcd.pixels(0xffffffff)
    out = warm(fw, lcd)
    assert [i for i in range(12) if out[i] != 0xffffffff] == want


@pytest.mark.parametrize('caps, want', [(b'', -1), (struct.pack('<II', 16, 0), -1),
                                        (struct.pack('<III', 6, 4096, 16), -1), (struct.pack('<IIII', 6, 4096, 16, 3), 1)])
def test_wide_paint_checks_linux_msa_support_just_once(fw, caps, want):
    paths: list = []
    fw.mock('fw_open', lambda path, *_: paths.append(C.string_at(path)) or 7)
    fw.mock('fw_read', lambda fd, buf, *_: C.memmove(buf, caps, len(caps)) and len(caps))
    lcd = Lcd(375, 1, rect=(0, 0, 31, 1))
    warm(fw, lcd)
    assert paths == []
    lcd.dirty(0, 0, 375, 1)
    warm(fw, lcd)
    warm(fw, lcd)
    assert ns(fw).msa == want and paths == [b'/proc/self/auxv']


def test_four_pixels_match_the_tables_at_every_temperature_and_row_alignment(fw):
    # A 375-pixel stride rotates the alignment on every row. Mix fresh and marked pixels.
    lcd = Lcd(375, 4)
    rng = random.Random(17)
    pixels = [rng.getrandbits(32) if i % 5 else 0xf7123456 for i in range(375 * 4)]
    s = ns(fw)
    for k in range(2000, 5001, 100):
        for x, width in ((0, 375), (1, 32), (2, 33), (3, 34)):
            lcd.dirty(x, 0, width, 4)
            s.msa = -1
            lcd.fb[:] = pixels
            ref = warm(fw, lcd, k)
            s.msa = 1
            lcd.fb[:] = pixels
            assert warm(fw, lcd, k) == ref
            assert warm(fw, lcd, k) == ref


def test_another_layout_is_left_as_drawn(fw):
    lcd = Lcd(4, 3, line=4 * 4 + 4)
    lcd.pixels(0xffffffff)
    assert warm(fw, lcd) == [0xffffffff] * 12
    assert ns(fw).built == 0


def test_no_frame_buffer_is_nothing(fw):
    lcd = Lcd(1, 1)
    struct.pack_into('<Q', lcd.raw, 0x110, 0)
    warm(fw, lcd)
    assert ns(fw).built == 0


def test_the_scales_are_built_once_a_temperature(fw):
    lcd = Lcd(1, 1)
    s = ns(fw)
    warm(fw, lcd, 3000)
    assert s.built == 3000
    s.g[255] = 1  # a table it won't build again
    lcd.pixels(0xffffffff)
    assert warm(fw, lcd, 3000)[0] >> 8 & 255 == 1
    lcd.pixels(0xffffffff)
    assert warm(fw, lcd, 3100)[0] >> 8 & 255 != 1


def test_night_end_warms_then_runs_stock_s(fw):
    lcd = Lcd(1, 1)
    lcd.pixels(0xffffffff)
    seen = []
    stock = C.CFUNCTYPE(C.c_int, C.c_void_p)(lambda p: (seen.append((p, lcd.fb[0] >> 24)), 42)[1])
    s = ns(fw)
    s.end, s.kelvin = C.cast(stock, C.c_void_p).value, 3000
    assert fw.fn('nightshift__night_end', C.c_int, C.c_void_p)(lcd.p) == 42
    assert seen == [(lcd.p, 0xf7)]


@pytest.mark.parametrize('on, dark, want', ((0, 0, 0), (0, 1, 0), (1, 0, 1), (1, 1, 1), (2, 0, 0), (2, 1, 1)))
def test_lit_is_on_or_auto_in_its_hours(fw, on, dark, want):
    s = ns(fw)
    s.on, s.dark = on, dark
    assert fw.fn('nightshift__lit', C.c_int)() == want


def canvas(lcd):
    raw = C.create_string_buffer(0x40)
    struct.pack_into('<Q', raw, 0x38, lcd.p if lcd else 0)
    return raw


def test_night_paint_takes_the_screen_s_end_frame_once_on(fw):
    paint = fw.fn('night_paint', None, C.c_void_p)
    lcd, stock = Lcd(), 0x123456
    lcd.end_frame = stock
    s = ns(fw)
    paint(canvas(lcd))
    assert lcd.end_frame == stock and s.lcd is None  # off: a flag test
    s.on = 1
    paint(canvas(lcd))
    assert s.lcd == lcd.p and s.end == stock and lcd.end_frame == C.cast(fw.lib.nightshift__night_end, C.c_void_p).value
    hooked = lcd.end_frame
    paint(canvas(lcd))
    assert s.end == stock and lcd.end_frame == hooked  # never its own hook as stock's


@pytest.mark.parametrize('field', ('mode', 'format', 'end', 'lcd'))
def test_night_paint_leaves_what_is_not_the_screen(fw, field):
    lcd = Lcd()
    lcd.end_frame = 0x123456
    if field == 'mode':
        lcd.ints(0xcc, 1)  # a window animation's
    if field == 'format':
        lcd.ints(0x128, 2)
    if field == 'end':
        lcd.end_frame = 0
    s = ns(fw)
    s.on = 1
    fw.fn('night_paint', None, C.c_void_p)(canvas(None if field == 'lcd' else lcd))
    assert s.lcd is None


def test_night_paint_with_no_canvas(fw):
    s = ns(fw)
    s.on = 1
    fw.fn('night_paint', None, C.c_void_p)(None)
    assert s.lcd is None


def night(fw, values=None):
    written = config(fw, values)
    fw.mock('window_manager', lambda *_: 0x9000)
    on, kelvin = fw.fn('night_on', C.c_int), fw.fn('night_kelvin', C.c_int)
    return on, kelvin, fw.fn('night_set', None, C.c_int, C.c_int), written


def test_off_gives_stock_s_end_frame_back(fw):
    _, _, night_set, _ = night(fw, {'NIGHTSHIFT': 1})
    lcd = Lcd()
    lcd.end_frame = 0x123456
    night_set(1, 3000)
    fw.fn('night_paint', None, C.c_void_p)(canvas(lcd))
    assert lcd.end_frame != 0x123456
    night_set(0, 3000)
    assert lcd.end_frame == 0x123456 and ns(fw).lcd is None
    assert fw.calls('widget_invalidate_force')[-1][1][0] == 0x9000


def test_auto_outside_its_hours_is_off_too(fw):
    _, _, night_set, _ = night(fw)
    lcd = Lcd()
    lcd.end_frame = 0x123456
    night_set(1, 3000)
    fw.fn('night_paint', None, C.c_void_p)(canvas(lcd))
    night_set(2, 3000)
    assert lcd.end_frame == 0x123456


@pytest.mark.parametrize('stored, want', (('3000', 3000), ('2000', 2000), ('5000', 5000), ('1900', 3400), ('5100', 3400), ('3050', 3400),
                                          ('x', 3400), ('', 3400), ('0', 3400)))
def test_a_saved_temperature_must_be_a_step_in_range(fw, stored, want):
    _, kelvin, _, _ = night(fw, {'NIGHTK': stored})
    assert kelvin() == want


@pytest.mark.parametrize('stored, want', (('0', 0), ('1', 1), ('2', 2), ('3', 0), ('11', 0), ('', 0)))
def test_a_saved_mode_is_off_on_or_auto(fw, stored, want):
    on, _, _, _ = night(fw, {'NIGHTSHIFT': stored})
    assert on() == want


def test_the_settings_are_read_once(fw):
    on, kelvin, _, _ = night(fw, {'NIGHTSHIFT': 1})
    on(), kelvin(), on()
    assert len(fw.calls('toolsReadConfig')) == 6  # the mode, the temperature and the two Autos' times


def test_the_clock_crossing_auto_s_hours_shows_at_once(fw):
    on, _, _, _ = night(fw, {'NIGHTSHIFT': 2})
    on()
    clock = fw.fn('night_clock', None, C.c_int)
    s = ns(fw)
    s.dark = 0
    before = len(fw.calls('widget_invalidate_force'))
    clock(0)
    assert len(fw.calls('widget_invalidate_force')) == before
    clock(1)
    assert s.dark == 1 and len(fw.calls('widget_invalidate_force')) == before + 1


def test_the_clock_leaves_a_fixed_mode_alone(fw):
    on, _, _, _ = night(fw, {'NIGHTSHIFT': 1})
    on()
    ns(fw).dark = 0
    fw.fn('night_clock', None, C.c_int)(1)
    assert not fw.calls('widget_invalidate_force')


DAY, LATE, SAME = {}, {'NIGHTFROM': '2200', 'NIGHTUNTIL': '600'}, {'NIGHTFROM': '100', 'NIGHTUNTIL': '500'}
HALF = {'NIGHTFROM': '2135', 'NIGHTUNTIL': '645'}


@pytest.mark.parametrize('values, hour, want', [
    (DAY, 19, 1), (DAY, 23, 1), (DAY, 0, 1), (DAY, 6, 1), (DAY, 7, 0), (DAY, 18, 0),  # unset: 19:00 to 7:00, as before
    (LATE, 21, 0), (LATE, 22, 1), (LATE, 5, 1), (LATE, 6, 0),  # over midnight
    (SAME, 0, 0), (SAME, 1, 1), (SAME, 4, 1), (SAME, 5, 0), (SAME, 23, 0),  # within a day
    ({'NIGHTFROM': '800', 'NIGHTUNTIL': '800'}, 8, 0), ({'NIGHTFROM': '800', 'NIGHTUNTIL': '800'}, 20, 0),  # no hours at all
    ({'NIGHTFROM': '0', 'NIGHTUNTIL': '600'}, 0, 1), ({'NIGHTFROM': '0', 'NIGHTUNTIL': '600'}, 23, 0),  # midnight is a time
    ({'NIGHTFROM': '2400'}, 19, 1), ({'NIGHTFROM': '1860'}, 18.5, 0), ({'NIGHTFROM': 'x'}, 18, 0), ({'NIGHTUNTIL': '-1'}, 6, 1),
    ({'NIGHTUNTIL': ''}, 7, 0),  # no time of day: the default
    ({'NIGHTFROM': '19:30'}, 19, 1), ({'NIGHTFROM': '19:30'}, 0.5, 1), ({'NIGHTFROM': '2130x'}, 19, 1),  # not digits alone
    (HALF, 21.5, 0), (HALF, 21 + 35 / 60, 1), (HALF, 6 + 44 / 60, 1), (HALF, 6.75, 0),  # to the minute
    (DAY, -1, 0), (LATE, 24, 0)])  # no time
def test_auto_s_hours_run_from_the_saved_start_to_the_saved_end(fw, values, hour, want):
    night(fw, values)
    assert fw.fn('auto_within', C.c_int, C.c_int, C.c_int)(0, round(hour * 60)) == want


def hour_now(fw, hour, minute=0):
    """The clock at hour and minute, for clock_night."""
    def local(now, out, *_):
        C.c_int.from_address(out + 4).value = minute
        C.c_int.from_address(out + 8).value = hour
        return out
    fw.mock('fw_time', lambda *_: 1700000000)
    fw.mock('fw_localtime_r', local)


@pytest.mark.parametrize('values, hour, want', [
    ({}, 7, 1), ({}, 18.99, 1), ({}, 19, 0), ({}, 6.99, 0),  # unset: light from 7:00 to 19:00, as before
    ({'LIGHTFROM': '630', 'LIGHTUNTIL': '2015'}, 6.5, 1), ({'LIGHTFROM': '630', 'LIGHTUNTIL': '2015'}, 20.25, 0),
    ({'LIGHTFROM': '2200', 'LIGHTUNTIL': '600'}, 23, 1), ({'LIGHTFROM': '2200', 'LIGHTUNTIL': '600'}, 12, 0),
    ({'LIGHTFROM': '900', 'LIGHTUNTIL': '900'}, 9, 0),  # no light hours at all: dark
    ({'NIGHTFROM': '1200', 'NIGHTUNTIL': '1300'}, 12.5, 1), ({'LIGHTFROM': '7:30'}, 7, 1)])  # its own; not digits alone
def test_light_mode_s_auto_has_its_own_hours(fw, values, hour, want):
    night(fw, values)
    assert fw.fn('auto_within', C.c_int, C.c_int, C.c_int)(1, round(hour * 60)) == want


def test_light_mode_s_times_are_saved_under_its_own_keys(fw):
    on, _, _, written = night(fw, {})
    hour_now(fw, 12)
    on()
    put = fw.fn('auto_set', None, C.c_int, C.c_int)
    put(2, 6 * 60 + 30), put(3, 19 * 60)
    fw.fn('night_save', None)()
    assert written == [('LIGHTFROM', 630)] and ns(fw).dark == 0


def set_hours(fw):
    """Night Shift's From and Until, each through auto_set."""
    put = fw.fn('auto_set', None, C.c_int, C.c_int)
    return lambda start, end: (put(0, start), put(1, end))


def test_new_hours_show_at_once_in_auto(fw):
    on, _, _, _ = night(fw, {'NIGHTSHIFT': 2})
    hour_now(fw, 21)
    assert on() == 2 and ns(fw).dark == 1
    hours = set_hours(fw)
    before = len(fw.calls('widget_invalidate_force'))
    hours(21 * 60 + 5, 7 * 60)
    assert ns(fw).dark == 0 and len(fw.calls('widget_invalidate_force')) == before + 1
    hours(22 * 60, 6 * 60)  # still day at 21:00: nothing to draw again
    assert len(fw.calls('widget_invalidate_force')) == before + 1
    hours(21 * 60, 6 * 60)
    assert ns(fw).dark == 1 and len(fw.calls('widget_invalidate_force')) == before + 2
    assert [fw.fn('auto_time', C.c_int, C.c_int)(i) for i in range(4)] == [21 * 60, 6 * 60, 7 * 60, 19 * 60]


def test_new_hours_leave_a_fixed_mode_s_screen_alone(fw):
    on, _, _, _ = night(fw, {'NIGHTSHIFT': 1})
    hour_now(fw, 21)
    on()
    set_hours(fw)(22 * 60, 7 * 60)
    assert ns(fw).dark == 0 and not fw.calls('widget_invalidate_force')


def test_the_save_writes_the_hours_that_changed(fw):
    on, _, _, written = night(fw, {'NIGHTFROM': '2000'})
    hour_now(fw, 12)
    on()
    hours, save = set_hours(fw), fw.fn('night_save', None)
    hours(20 * 60, 7 * 60)
    save()
    assert written == []
    hours(20 * 60, 5 * 60 + 45)
    save()
    assert written == [('NIGHTUNTIL', 545)]  # the clock's digits
    hours(23 * 60 + 5, 5 * 60 + 45)
    save(), save()
    assert written == [('NIGHTUNTIL', 545), ('NIGHTFROM', 2305)]


def test_the_save_writes_only_what_changed(fw):
    _, _, night_set, written = night(fw, {'NIGHTSHIFT': 1, 'NIGHTK': '3000'})
    save = fw.fn('night_save', None)
    save()
    assert written == []
    night_set(2, 3000)
    save()
    assert written == [('NIGHTSHIFT', 2)]
    night_set(2, 2500)
    save()
    assert written == [('NIGHTSHIFT', 2), ('NIGHTK', 2500)]
    save()
    assert len(written) == 2


# Lyrics: a line's characters

def test_utf8_char_is_utf8_else_latin1(fw):
    f = fw.fn('lyrics__utf8_char', C.c_uint, C.c_void_p, C.c_uint, C.c_void_p)

    def chars(data):
        i, out = C.c_uint(0), []
        p = block(fw, data, len(data))
        while i.value < len(data):
            out.append(f(p, len(data), r(i)))
        return out
    assert chars('aé€😀'.encode()) == [ord(c) for c in 'aé€😀']
    assert chars(b'\xe9a') == [0xe9, 0x61]  # Latin-1
    assert chars(b'\xe2\x82') == [0xe2, 0x82]  # cut by the end
    assert chars(b'\xf0\x9f\x98') == [0xf0, 0x9f, 0x98]
    assert chars(b'\xff\xf8') == [0xff, 0xf8]


def test_utf8_char_hostile_sweep(fw):
    rng = random.Random(8)
    f = fw.fn('lyrics__utf8_char', C.c_uint, C.c_void_p, C.c_uint, C.c_void_p)
    for _ in range(2000):
        data = rng.randbytes(rng.randrange(1, 16))
        i = C.c_uint(0)
        p = block(fw, data, len(data))
        while i.value < len(data):
            before = i.value
            assert f(p, len(data), r(i)) <= 0x1fffff and before < i.value <= len(data)


# Crossfade's page

class Xf(C.Structure):
    _fields_ = [*((k, C.c_int) for k in 'read on seconds done'.split()), ('key', C.c_int * 8),
                *((k, C.c_int) for k in 'stops counted ctx'.split()), ('was', C.c_int * 2),
                *((k, C.c_int) for k in 'setting rs_read rs_min'.split()),
                ('opt_read', C.c_int * 2), ('opt', C.c_int * 2),
                ('flag', C.c_void_p), ('opt_flag', C.c_void_p * 2), ('press_file', C.c_void_p), ('mute_file', C.c_void_p),
                ('opt_label', C.c_void_p * 2),
                *((k, C.c_void_p) for k in 'page sw view slider dec add label'.split()),
                ('press', C.c_uint), ('press_at', C.c_uint)]


def xf(fw):
    return fw.var('crossfade__xf', Xf)


@pytest.mark.parametrize('ctx, want', ((0, 1), (1, 0), (2, 0), (3, 1)))
def test_switched_crossfade_and_night_shift_have_the_switch(fw, ctx, want):
    xf(fw).ctx = ctx
    assert fw.fn('crossfade__switched', C.c_int)() == want


@pytest.mark.parametrize('stored, seconds', (('5', 5), ('1', 1), ('15', 15), ('0', 5), ('16', 5), ('x', 5), ('', 5)))
def test_crossfade_seconds_saved_must_be_in_range(fw, stored, seconds):
    config(fw, {'XFADESEC': stored})
    fw.fn('crossfade__settings', None)()
    assert xf(fw).seconds == seconds


@pytest.mark.parametrize('stored, want', (('0', 0), ('20', 20), ('25', 25), ('120', 120), ('19', 30), ('15', 30), ('125', 30), ('33', 30), ('', 30), ('00', 30), ('x', 30)))
def test_resume_minutes_saved(fw, stored, want):
    config(fw, {'RESUMEMIN': stored})
    assert fw.fn('resume_min', C.c_int)() == want


def test_resume_minutes_are_read_once(fw):
    config(fw, {'RESUMEMIN': '60'})
    resume = fw.fn('resume_min', C.c_int)
    resume(), resume()
    assert len(fw.calls('toolsReadConfig')) == 1


def test_a_config_line_of_255_bytes_fits_every_reader(fw):
    """toolsReadConfig takes no size and copies a whole line, up to 255 bytes (its fgets): each reader's
    buffer holds one (a shorter one fails under ASan here)."""
    def line(digits): return digits + ' ' * (255 - len(digits))
    config(fw, {'XFADESEC': line('7'), 'RESUMEMIN': line('45')})
    fw.fn('crossfade__settings', None)()
    assert xf(fw).seconds == 7
    assert fw.fn('resume_min', C.c_int)() == 45
    _, kelvin, _, _ = night(fw, {'NIGHTK': line('3000')})
    assert kelvin() == 3000


def page(fw, ctx, values=None):
    written = config(fw, values)
    fw.mock('window_manager', lambda *_: 0x9000)
    fw.fn('crossfade__settings', None)()
    x = xf(fw)
    x.ctx = ctx
    fw.fn('crossfade__page_values', None, C.c_void_p)(C.addressof(x) + Xf.was.offset)  # as the page opens
    take = fw.fn('crossfade__take', None, C.c_int)
    return x, written, lambda n: take(n)


def closed(fw, x):
    """The page's close (gone): its change written, the keys that changed."""
    x.page = 0x7000
    assert fw.fn('crossfade__gone', C.c_int, C.c_void_p, C.c_void_p)(0x7000, None) == 0
    assert x.page is None and x.ctx == 0


def test_the_crossfade_slider_runs_off_then_1_to_15(fw):
    x, written, set_value = page(fw, 0, {'XFADE': 1, 'XFADESEC': 5})
    set_value(0)
    assert (x.on, x.seconds) == (0, 5) and not written  # Off keeps the length
    set_value(9)
    assert (x.on, x.seconds) == (1, 9)
    set_value(-3)
    assert x.on == 0
    set_value(99)
    assert (x.on, x.seconds) == (1, 15)
    closed(fw, x)
    assert written == [('XFADESEC', 15)]


def test_a_value_it_already_has_saves_nothing(fw):
    x, written, set_value = page(fw, 0, {'XFADE': 1, 'XFADESEC': 5})
    set_value(5)
    closed(fw, x)
    assert written == []


def test_a_drag_s_values_are_written_once_as_the_page_closes(fw):
    x, written, set_value = page(fw, 0, {'XFADE': 1, 'XFADESEC': 5})
    set_value(7)
    set_value(8)
    assert x.seconds == 8 and written == []
    closed(fw, x)
    assert written == [('XFADESEC', 8)]


def test_another_page_s_close_changes_nothing(fw):
    x, _, _ = page(fw, 2)
    x.page = 0x7000
    fw.fn('crossfade__gone', C.c_int, C.c_void_p, C.c_void_p)(0x7001, None)
    assert x.page == 0x7000 and x.ctx == 2


@pytest.mark.parametrize('n, want', ((0, 0), (15, 0), (19, 0), (20, 20), (22, 20), (23, 25), (118, 120), (120, 120), (125, 120), (999, 120)))
def test_the_resume_slider_runs_off_then_fives(fw, n, want):
    x, written, set_value = page(fw, 2, {'RESUMEMIN': '60'})
    set_value(n)
    assert x.rs_min == want and not written
    closed(fw, x)
    assert written == [('RESUMEMIN', want)]


def test_the_resume_slider_on_its_value_is_nothing(fw):
    x, written, set_value = page(fw, 2, {'RESUMEMIN': '60'})
    set_value(60)
    closed(fw, x)
    assert written == []


@pytest.mark.parametrize('ctx, stored, want', ((0, {'XFADE': 0, 'XFADESEC': 7}, 0), (0, {'XFADE': 1, 'XFADESEC': 7}, 7),
                                               (2, {'RESUMEMIN': '0'}, 15), (2, {'RESUMEMIN': '45'}, 45),
                                               (3, {'NIGHTK': '5000'}, 0), (3, {'NIGHTK': '2000'}, 30), (1, {'WHEELSENSITIVITY': '120'}, 120)))
def test_the_slider_s_value_for_each_page(fw, ctx, stored, want):
    page(fw, ctx, stored)
    assert fw.fn('crossfade__value', C.c_int)() == want


def night_page(fw, on=0, kelvin='3400'):
    x, written, set_value = page(fw, 3, {'NIGHTSHIFT': on, 'NIGHTK': kelvin})
    return x, written, set_value, fw.fn('night_on', C.c_int), fw.fn('night_kelvin', C.c_int)


def test_night_shift_a_move_turns_it_on_and_auto_stays(fw):
    x, written, set_value, on, kelvin = night_page(fw, 0)
    set_value(10)
    assert (on(), kelvin()) == (1, 4000) and not written
    closed(fw, x)
    assert written == [('NIGHTSHIFT', 1), ('NIGHTK', 4000)]


def test_night_shift_keeps_auto_through_a_move(fw):
    _, _, set_value, on, kelvin = night_page(fw, 2)
    set_value(5)
    assert (on(), kelvin()) == (2, 4500)


def test_night_shift_the_slider_s_ends(fw):
    _, _, set_value, _, kelvin = night_page(fw, 1)
    set_value(-5)
    assert kelvin() == 5000
    set_value(99)
    assert kelvin() == 2000


def test_the_switch_cycles_night_shift_off_on_auto(fw):
    x, written, _, on, _ = night_page(fw, 0)
    toggle = fw.fn('crossfade__toggle', C.c_int, C.c_void_p, C.c_void_p)
    seen = []
    for _ in range(3):
        toggle(None, None)
        seen.append(on())
    closed(fw, x)
    assert seen == [1, 2, 0] and not written  # Off again: nothing to save


def test_the_switch_turns_crossfade_on_and_off(fw):
    x, written, _ = page(fw, 0, {'XFADE': 0, 'XFADESEC': 9})
    fw.fn('crossfade__toggle', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert x.on == 1 and not written
    closed(fw, x)
    assert written == [('XFADE', 1)]


def test_a_page_with_no_switch_ignores_it(fw):
    x, written, _ = page(fw, 2)
    fw.fn('crossfade__toggle', C.c_int, C.c_void_p, C.c_void_p)(None, None)
    assert not written


@pytest.mark.parametrize('ctx, stored, sign, want', ((0, {'XFADE': 1, 'XFADESEC': 5}, 1, 6), (0, {'XFADE': 1, 'XFADESEC': 5}, -1, 4),
                                                     (2, {'RESUMEMIN': '30'}, 1, 35), (2, {'RESUMEMIN': '20'}, -1, 0)))
def test_plus_and_minus_step_by_the_page_s_tick(fw, ctx, stored, sign, want):
    x, _, _ = page(fw, ctx, stored)
    fw.fn('crossfade__step', C.c_int, C.c_void_p, C.c_void_p)(sign, None)
    assert (x.seconds if ctx == 0 else x.rs_min) == want


def keyed(fw, ctx, stored):
    x, written, _ = page(fw, ctx, stored)
    x.page = 0x7000
    x.slider = x.sw = x.label = 0x7100
    return x, written, fw.fn('xfade_key', C.c_int, C.c_void_p, C.c_uint)


def test_the_wheel_sets_the_length_and_other_keys_are_left(fw):
    x, _, key = keyed(fw, 0, {'XFADE': 1, 'XFADESEC': 5})
    assert key(0x7000, NEXT) == 1 and x.seconds == 6
    assert key(0x7000, PREV) == 1 and x.seconds == 5
    assert key(0x7000, PLAY) == 0
    assert key(0x7001, NEXT) == 0 and x.seconds == 5


def test_centre_on_a_page_with_no_switch_goes_to_stock(fw):
    _, _, key = keyed(fw, 2, {})
    assert key(0x7000, CENTER) == 0


def int_files(fw, fd=4, fail_open=False, fail_write=False, fail_map=False, fail_rename=False):
    flags = {}
    cells = {}
    fw.mock('fw_open', lambda *_: -1 if fail_open else fd)
    fw.mock('fw_write', lambda fd, buf, n, *_: -1 if fail_write else n)  # the int's zero, written whole

    def mapped(*_):
        cells[len(cells)] = C.c_int(0x7f)
        return -1 if fail_map else C.addressof(cells[len(cells) - 1])
    fw.mock('fw_mmap', mapped)
    fw.mock('fw_rename', lambda *_: -1 if fail_rename else 0)
    fw.mock('fw_munmap', lambda *_: flags.__setitem__('unmapped', 1))
    fw.mock('fw_close', lambda *_: flags.__setitem__('closed', 1))
    return flags, cells


def shared(fw):
    return fw.fn('crossfade__shared_int', C.c_void_p, C.c_char_p, C.c_char_p)(b'/tmp/a.tmp', b'/tmp/a')


def test_a_shared_int_is_made_whole_then_renamed(fw):
    """hciplayer maps the same file, so the word reaches it only through a shared, writable map of the file's start,
    which needs the file created and open to read and write (MIPS's flag values, as the Q2 numbers them). A private
    map would be demo's own copy."""
    flags, cells = int_files(fw, fd=7)
    assert shared(fw) == C.addressof(cells[0]) and flags == {'closed': 1}
    (path, how, *_), = [a for _, a in fw.calls('fw_open')]
    assert C.string_at(path) == b'/tmp/a.tmp' and how & 3 == 2 and how & 0x100  # O_RDWR, O_CREAT
    (_, size, prot, kind, fd, offset), = [a[:6] for _, a in fw.calls('fw_mmap')]
    assert size >= 4 and (fd, offset) == (7, 0) and prot & 2 and kind & 0xf == 1 and not kind & 0x800  # the int whole; PROT_WRITE, MAP_SHARED, not MAP_ANONYMOUS
    assert [(C.string_at(a[0]), C.string_at(a[1])) for _, a in fw.calls('fw_rename')] == [(b'/tmp/a.tmp', b'/tmp/a')]


@pytest.mark.parametrize('how', ('fail_open', 'fail_write', 'fail_map', 'fail_rename'))
def test_a_shared_int_that_can_t_be_made_is_tried_again_later(fw, how):
    flags, _ = int_files(fw, **{how: True})
    assert shared(fw) is None
    assert flags.get('closed') == (None if how == 'fail_open' else 1)
    assert flags.get('unmapped') == (1 if how == 'fail_rename' else None)


def test_mono_off_with_no_file_makes_none(fw):
    config(fw)
    fw.fn('mono_sync', None)()
    assert not fw.calls('fw_open')


def test_mono_on_writes_the_flag_the_player_maps(fw):
    config(fw, {'MONO': 1})
    fw.var('g_equalizer_flag', C.c_ubyte).value = 1
    _, cells = int_files(fw)
    fw.fn('mono_sync', None)()
    assert cells[0].value == 1
    x = xf(fw)
    x.opt[0] = 0
    fw.fn('mono_sync', None)()
    assert cells[0].value == 0 and len(cells) == 1  # one file, kept


def test_swap_has_its_own_flag(fw):
    config(fw, {'SWAPLR': 1})
    fw.var('g_equalizer_flag', C.c_ubyte).value = 1
    _, cells = int_files(fw)
    fw.fn('mono_sync', None)()
    assert cells[0].value == 1 and len(cells) == 1


def test_a_mono_click_saves_and_tells_the_player(fw):
    written = config(fw)
    fw.var('g_equalizer_flag', C.c_ubyte).value = 1
    _, cells = int_files(fw)
    label, button = C.create_string_buffer(0x60), C.create_string_buffer(0x60)
    struct.pack_into('<Q', label, 0x48, C.addressof(button))
    fw.mock('widget_lookup', lambda *_: 0x7300)  # its value, made
    fw.fn('mono_row', None, C.c_void_p)(label)
    written.clear()
    click = fw.fn('mono_click', C.c_int, C.c_void_p, C.c_void_p)
    for mode in (1, 2, 3, 0):
        click(None, None)
        assert written[-1] == ('MONO', mode) and cells[0].value == mode


# The EQ page: its files and rules


def ui(fw):
    return fw.var('peq_ui__ui', Ui)


def peak_preset(gain=6.0, frequency=1000.0):
    p = Preset(1, 0, 0.0)
    p.bands[0] = Band(1, 0, frequency, gain, 1.0)
    return p


@pytest.mark.parametrize('automatic, want', ((0, 1), (1, 1), (2, 0)))
def test_on_auto_unless_the_preamp_was_picked(fw, automatic, want):
    ui(fw).draft.automatic = automatic
    assert fw.fn('peq_ui__on_auto', C.c_int)() == want


def test_a_draft_on_auto_saves_its_48k_cut(fw):
    u = ui(fw)
    u.draft = peak_preset(6)
    fw.fn('peq_ui__follow_auto', None)()
    assert u.draft.automatic == 1 and u.draft.preamp == pytest.approx(-6, abs=1e-6)


def test_a_picked_preamp_is_left(fw):
    u = ui(fw)
    u.draft = peak_preset(6)
    u.draft.automatic, u.draft.preamp = 2, -2.5
    fw.fn('peq_ui__follow_auto', None)()
    assert u.draft.automatic == 2 and u.draft.preamp == -2.5


def test_auto_is_kept_until_a_band_changes(fw):
    u = ui(fw)
    autos = fw.fn('peq_ui__autos', C.POINTER(C.c_double))
    u.draft = peak_preset(6)
    assert autos()[1] == pytest.approx(-6, abs=1e-6)
    u.draft.preamp, u.draft.balance, u.draft.bypass, u.draft.automatic = -3, 2, 1, 2  # none of these move it
    assert autos()[1] == pytest.approx(-6, abs=1e-6)
    u.draft.bands[0].gain = 3
    assert autos()[1] == pytest.approx(-3, abs=1e-6)


def test_3eq_s_headroom_covers_every_standard_rate(fw):
    ui(fw)
    headroom = fw.fn('peq_ui__headroom', C.c_double, C.c_void_p)
    p = peak_preset(6)
    assert headroom(r(p)) == pytest.approx(-6, abs=1e-6)
    p = peak_preset(-6)
    assert headroom(r(p)) == 0


def test_3eq_s_headroom_of_a_bad_preset_is_its_preamp(fw):
    ui(fw)
    p = peak_preset(6)
    p.count, p.preamp = 99, -4
    assert fw.fn('peq_ui__headroom', C.c_double, C.c_void_p)(r(p)) == -4


def test_the_graph_s_axes(fw):
    y, x = fw.fn('peq_ui__graph_y', C.c_float, C.c_double), fw.fn('peq_ui__graph_x', C.c_float, C.c_double)
    assert y(0) == 42  # the plot's middle: rows 6 to 78
    assert y(15) == 6 and y(-15) == 78
    assert y(99) == 6 and y(-99) == 78
    assert x(20) == 16 and x(20000) == pytest.approx(16 + 342)
    assert x(math.sqrt(20 * 20000)) == pytest.approx(16 + 171)


def test_the_curve_is_the_draft_s_response(fw):
    u = ui(fw)
    u.draft = peak_preset(6)
    fw.fn('peq_ui__curve', None)()
    left = list(u.curve[0])
    assert min(left) == pytest.approx(42 - 6 * 72 / 30, abs=.02)  # 6 dB up at 1 kHz
    assert left[0] == pytest.approx(42, abs=.05) and left == list(u.curve[1])


def test_a_bad_draft_draws_flat(fw):
    u = ui(fw)
    u.draft = peak_preset(6)
    u.draft.count = 99
    fw.fn('peq_ui__curve', None)()
    assert all(v == 42 for v in u.curve[0])


def files(fw, names, types=None):
    entries = [Dirent(0, 0, 0, types.get(n, 8) if types else 8, n) for n in names]
    it = iter(entries)
    fw.mock('fw_opendir', lambda *_: 0x3000)
    fw.mock('fw_readdir', lambda *_: next((C.addressof(e) for e in it), 0))
    return fw.fn('peq_ui__list_files', None, C.c_char_p, C.c_char_p)


def listed(fw):
    u = ui(fw)
    return [C.string_at(u.names + 256 * k) for k in range(u.count)]


def test_list_files_by_extension_sorted(fw):
    files(fw, [b'b.peq', b'a.peq', b'x.txt', b'.peq', b'c.PEQ', b'peq'])(b'/d', b'.peq')
    assert listed(fw) == [b'a.peq', b'b.peq', b'c.PEQ']
    assert ui(fw).capacity == 128


def test_list_files_only_files(fw):
    files(fw, [b'a.peq', b'b.peq', b'c.peq'], {b'b.peq': 4, b'c.peq': 0})(b'/d', b'.peq')
    assert listed(fw) == [b'a.peq', b'c.peq']


def test_list_files_past_a_page_grows_and_keeps_what_it_has(fw):
    names = [b'%04d.peq' % k for k in range(300)]
    files(fw, names[::-1])(b'/d', b'.peq')
    assert listed(fw) == names and ui(fw).capacity == 512


class TestPresetMemory(faults.NoRoom):
    @pytest.mark.parametrize('page', [1, 2])
    def test_a_failed_preset_listing_shows_no_partial_page_and_can_be_retried(self, fw, page):
        names = [b'%04d.peq' % k for k in range(129)]
        faults.arm(fw, calloc_from=page * 128 * 256)
        files(fw, names)(b'/d', b'.peq')
        assert faults.failed(fw) and listed(fw) == [] and fw.calls('fw_closedir')
        assert ui(fw).status == b'Out of memory; cannot list presets'
        faults.arm(fw)
        files(fw, names[::-1])(b'/d', b'.peq')
        assert listed(fw) == names


def test_list_files_a_name_of_255_is_taken_and_a_longer_can_t_be(fw):
    fine = b'x' * 251 + b'.peq'
    assert len(fine) == 255
    files(fw, [fine])(b'/d', b'.peq')
    assert listed(fw) == [fine]


def test_list_files_says_why_it_is_empty(fw):
    files(fw, [])(b'/d', b'.peq')
    assert ui(fw).status == b'No presets found'
    fw.mock('fw_opendir', lambda *_: 0)
    fw.fn('peq_ui__list_files', None, C.c_char_p, C.c_char_p)(b'/d', b'.peq')
    assert ui(fw).status == b'Folder missing or unavailable' and ui(fw).count == 0


SAVED = '/mnt/data/peq-presets'


def typed(fw, text):
    """The rename edit holding text: its UTF-8 copy and the wide text rename_preset checks for any."""
    wide = (C.c_uint * (len(text) + 1))(*text)
    fw.keep.append(wide)
    fw.mock('widget_get_text', lambda *_: C.addressof(wide))
    fw.mock('widget_get_text_utf8', lambda w, out, n, *_: (C.memmove(out, text + b'\0', min(len(text) + 1, n)), 0)[1])


def renamer(fw, text, old='Rock', others=(), lookup_error=0):
    u = ui(fw)
    u.edit, u.screen = 0x7000, 11
    u.destination = f'{SAVED}/{old}.peq'.encode()
    u.name, u.applied, u.from_file, u.applied_file = old.encode(), b'Other', 1, 1
    card = Card(fw, {f'{SAVED}/{old}.peq': b'p', **{f'{SAVED}/{n}.peq': b'q' for n in others}})
    card.fail_access = lookup_error
    typed(fw, text)
    fw.fn('peq_ui__rename_preset', None)()
    return u, card


def test_a_rename_moves_the_file_and_the_names_that_follow_it(fw):
    u, card = renamer(fw, b'Jazz')
    assert f'{SAVED}/Jazz.peq' in card.files and f'{SAVED}/Rock.peq' not in card.files
    assert u.name == b'Jazz' and u.applied == b'Other' and u.status == b'Renamed to Jazz' and u.screen == 2


def test_a_rename_trims_what_fat_drops(fw):
    _, card = renamer(fw, b'  Jazz. . ')
    assert f'{SAVED}/Jazz.peq' in card.files


def test_an_empty_edit_goes_back_to_the_list(fw):
    u, card = renamer(fw, b'')  # Return's cancel leaves it so
    assert u.screen == RENAMES and u.status == b'' and list(card.files) == [f'{SAVED}/Rock.peq']


@pytest.mark.parametrize('text', (b'   ', b'...', b'.hidden', b'a/b', b'a\\b', b'a:b', b'a*b', b'a?b', b'a"b', b'a<b', b'a>b', b'a|b'))
def test_a_name_fat_can_t_hold_keeps_the_preset(fw, text):
    u, card = renamer(fw, text)
    assert u.status == b'Name not allowed; preset kept' and list(card.files) == [f'{SAVED}/Rock.peq']


def test_a_name_taken_keeps_the_preset(fw):
    u, card = renamer(fw, b'Jazz', others=('Jazz',))
    assert u.status == b'Name taken; preset kept' and card.files[f'{SAVED}/Rock.peq'] == b'p'


@pytest.mark.parametrize('target', [(1, 9), (1, 10), (2, 9), None])
def test_a_case_change_can_only_replace_the_same_file(fw, target):
    def stat(version, path, buf, *_):
        identity = (1, 9) if C.string_at(path).endswith(b'/Rock.peq') else target
        if identity is None:
            return -1
        words = C.cast(buf, C.POINTER(C.c_uint))
        words[0], words[4] = identity
        return 0
    fw.mock('fw___xstat', stat)
    u, card = renamer(fw, b'ROCK', others=('ROCK',))
    if target == (1, 9):  # FAT resolves both spellings to one file
        assert u.status == b'Renamed to ROCK' and u.name == b'ROCK'
    else:
        assert u.status == b'Name taken; preset kept' and u.name == b'Rock'
        assert card.files == {f'{SAVED}/Rock.peq': b'p', f'{SAVED}/ROCK.peq': b'q'}
        assert not fw.calls('fw_rename')


def test_a_failed_lookup_does_not_make_the_new_name_available(fw):
    u, card = renamer(fw, b'Jazz', lookup_error=5)  # EIO
    assert not fw.calls('fw_rename') and u.name == b'Rock'
    assert card.files == {f'{SAVED}/Rock.peq': b'p'}


def test_a_case_change_to_an_unused_spelling_is_allowed(fw):
    u, card = renamer(fw, b'rock')
    assert u.name == b'rock' and card.files == {f'{SAVED}/rock.peq': b'p'}


def test_the_same_name_does_nothing(fw):
    u, card = renamer(fw, b'Rock')
    assert u.status == b'' and card.files == {f'{SAVED}/Rock.peq': b'p'}


def test_a_failed_rename_says_so(fw):
    u = ui(fw)
    u.edit, u.destination = 0x7000, f'{SAVED}/Rock.peq'.encode()
    card = Card(fw, {f'{SAVED}/Rock.peq': b'p'})
    card.fail_rename = True
    card.errno()[0] = 2
    typed(fw, b'Jazz')
    fw.fn('peq_ui__rename_preset', None)()
    assert u.status == b'Rename failed; preset kept'


def test_rename_hostile_sweep(fw):
    rng = random.Random(6)
    for _ in range(500):
        text = bytes(rng.choices(b'ab .\\/:*?"<>| \xc3\xa9', k=rng.randrange(0, 40)))
        u, card = renamer(fw, text)
        names = [n for n in card.files]
        assert len(names) == 1 and not set(names[0][len(SAVED) + 1:]) & set('/\\:*?"<>|')


def test_load_draft_keeps_the_switch_and_follows_auto(fw):
    u = ui(fw)
    u.draft.bypass, u.screen = 1, 2
    p = peak_preset(6)
    p.automatic = 1
    fw.fn('peq_ui__load_draft', None, C.c_void_p, C.c_char_p, C.c_int)(r(p), b'Rock.peq', 1)
    assert u.draft.bypass == 1 and u.draft.preamp == pytest.approx(-6, abs=1e-6)
    assert u.name == b'Rock' and u.screen == 0 and u.dirty == 1 and b'Apply' in u.status


def test_a_preamp_pick_sticks_to_the_saved_preset(fw):
    u = ui(fw)
    p = peak_preset(6)
    p.automatic, p.output_gain, p.crossfeed = 2, 2, 1
    card = Card(fw, {f'{SAVED}/Rock.peq': b'Q2PEQ02\0' + bytes(p)})
    u.name, u.from_file, u.draft.automatic, u.draft.preamp = b'Rock', 1, 2, -9
    fw.fn('peq_ui__remember_preamp', None)()
    saved = Preset.from_buffer_copy(card.files[f'{SAVED}/Rock.peq'], 8)
    assert saved.preamp == -9 and saved.automatic == 2 and saved.bands[0].gain == 6
    assert saved.output_gain == 2 and saved.crossfeed == 1


def test_a_preamp_pick_of_a_stock_preset_writes_nothing(fw):
    u = ui(fw)
    card = Card(fw)
    u.name = b'Jazz'
    fw.fn('peq_ui__remember_preamp', None)()
    assert not card.files


ACTIVE = '/mnt/data/peq-active'


def eq_state(fw, mode=2, hold=0):
    s = EqState(mode, hold)
    fw.fn('peq_default', None, C.c_void_p)(r(s.peq))
    fw.fn('eq3_bands', None, C.c_void_p, C.c_void_p)(r(s.eq3), (C.c_double * 3)(1, 2, 3))
    return s


def saved_state(fw, mode=2, hold=0):
    return b'Q2PEQ03\0' + bytes(eq_state(fw, mode, hold))


def test_boot_clears_the_comparison_a_restart_ended(fw):
    card = Card(fw, {ACTIVE: saved_state(fw, 0, 1)})
    fw.fn('peq_boot', None)()
    assert EqState.from_buffer_copy(card.files[ACTIVE], 8).hold == 0
    assert not fw.calls('stock_eq_trampoline')  # nothing to reach yet


def test_boot_tells_the_filter_if_it_is_in(fw):
    Card(fw, {ACTIVE: saved_state(fw, 0, 1)})
    fw.var('peq_chained', C.c_int).value = 1
    fw.fn('peq_boot', None)()
    assert fw.calls('stock_eq_trampoline')


def test_boot_with_no_hold_writes_nothing(fw):
    data = saved_state(fw, 2, 0)
    card = Card(fw, {ACTIVE: data})
    fw.fn('peq_boot', None)()
    assert card.files[ACTIVE] == data and not fw.calls('fw_fwrite')


def test_peq_stock_eq_chains_the_filter_then_shows_the_real_state(fw):
    Card(fw, {ACTIVE: saved_state(fw, 0)})
    flag = fw.var('g_equalizer_flag', C.c_ubyte)
    seen = []
    fw.mock('stock_eq_trampoline', lambda mode, *_: (seen.append((mode, flag.value)), 5)[1])
    assert fw.fn('peq_stock_eq', C.c_int, C.c_int)(0) == 5
    assert seen == [(1, 1)]  # always instantiated, whatever the mode
    assert flag.value == 0 and fw.var('peq_chained', C.c_int).value == 1


def test_peq_stock_eq_with_an_eq_on_lights_the_icon(fw):
    Card(fw, {ACTIVE: saved_state(fw, 1)})
    fw.fn('peq_stock_eq', C.c_int, C.c_int)(0)
    assert fw.var('g_equalizer_flag', C.c_ubyte).value == 1


def test_attach_turns_a_saved_eq_off_for_the_stock_flag_s_sake(fw):
    card = Card(fw, {ACTIVE: saved_state(fw, 2, 1)})
    fw.fn('peq_attach', None)()
    s = EqState.from_buffer_copy(card.files[ACTIVE], 8)
    assert (s.mode, s.hold) == (0, 0) and fw.calls('stock_eq_trampoline')


def test_attach_with_the_eq_off_saves_nothing(fw):
    data = saved_state(fw, 0)
    card = Card(fw, {ACTIVE: data})
    fw.fn('peq_attach', None)()
    assert card.files[ACTIVE] == data and fw.calls('stock_eq_trampoline')


def test_commit_writes_the_stock_switch_only_when_on_or_off_changes(fw):
    written = config(fw)
    Card(fw, {ACTIVE: saved_state(fw, 0)})
    commit = fw.fn('peq_ui__eq_commit', C.c_int, C.c_void_p)
    flag = fw.var('g_equalizer_flag', C.c_ubyte)
    flag.value = 0
    s = eq_state(fw, 2)
    assert commit(r(s)) == 1 and written == [('EQFLAG', 1)]
    flag.value = 1
    assert commit(r(s)) == 1 and written == [('EQFLAG', 1)]


def test_commit_of_an_unsaveable_state_changes_nothing(fw):
    written = config(fw)
    Card(fw)
    s = eq_state(fw, 9)
    assert fw.fn('peq_ui__eq_commit', C.c_int, C.c_void_p)(r(s)) == 0
    assert not written and not fw.calls('stock_eq_trampoline')


def test_apply_makes_the_draft_play_under_its_name(fw):
    config(fw)
    card = Card(fw, {ACTIVE: saved_state(fw, 1)})
    u = ui(fw)
    u.draft = peak_preset(6)
    u.name, u.dirty = b'Rock', 1
    assert not fw.fn('peq_ui__apply', C.c_char_p, C.c_int)(0)
    s = EqState.from_buffer_copy(card.files[ACTIVE], 8)
    assert s.mode == 2 and s.peq.bands[0].gain == 6 and s.eq3.bands[2].gain == 3  # 3EQ kept for later
    assert u.dirty == 0 and u.applied == b'Rock' and bytes(u.named) == bytes(u.draft)


def test_apply_bypassed_keeps_the_mode(fw):
    config(fw)
    card = Card(fw, {ACTIVE: saved_state(fw, 1)})
    u = ui(fw)
    u.draft = peak_preset(6)
    u.draft.bypass = 1
    fw.fn('peq_ui__apply', C.c_char_p, C.c_int)(0)
    s = EqState.from_buffer_copy(card.files[ACTIVE], 8)
    assert s.mode == 1 and s.peq.bypass == 1
    fw.fn('peq_ui__apply', C.c_char_p, C.c_int)(1)  # on: a preset picked from Simple
    s = EqState.from_buffer_copy(card.files[ACTIVE], 8)
    assert s.mode == 2 and not s.peq.bypass and u.draft.bypass == 0


def test_a_preamp_pick_sticks_to_a_long_named_preset(fw):
    u = ui(fw)
    name = 'Beyerdynamic DT 1990 Pro (250 ohm) (Balanced pads) ParametricEQ v2'
    assert len(name) > 63
    p = peak_preset(6)
    p.automatic = 2
    path = f'{SAVED}/{name}.peq'
    card = Card(fw, {path: b'Q2PEQ02\0' + bytes(p)})
    fw.fn('peq_ui__load_draft', None, C.c_void_p, C.c_char_p, C.c_int)(r(p), (name + '.peq').encode(), 1)
    u.draft.automatic, u.draft.preamp = 2, -9
    fw.fn('peq_ui__remember_preamp', None)()
    assert Preset.from_buffer_copy(card.files[path], 8).preamp == -9


HOME, BAND, PRESETS, IMPORTS, SAVES, CONFIRM, DELETES, PICK, ADJUST, STOCKS, RENAMES, NAMING = range(12)
ACT_BACK, ACT_APPLY, ACT_RESET, ACT_BYPASS, ACT_PER_OUTPUT, ACT_MENU, ACT_IMPORT, ACT_SAVE, ACT_ENABLE, ACT_TYPE, ACT_RAISE, ACT_LOWER, \
    ACT_TYPED, ACT_CHANNEL, ACT_STEP, ACT_YES, ACT_CANCEL, ACT_DELETE, ACT_BALANCE, ACT_PREAMP, ACT_GAIN, ACT_WIDTH, ACT_AUTO_BIAS, \
    ACT_FREQUENCY, ACT_QUALITY, ACT_KEYBOARD, ACT_STOCK, ACT_FILE_PREV, ACT_FILE_NEXT, ACT_RENAME, ACT_NAMED = range(1000, 1031)


def act(fw, *ids):
    action = fw.fn('peq_ui__action', C.c_int, C.c_void_p, C.c_void_p)
    for id_ in ids:
        action(id_, None)


def band_page(fw, automatic=1):
    u = ui(fw)
    u.draft = peak_preset(6)
    u.draft.automatic, u.screen, u.band = automatic, BAND, 0
    return u, u.draft.bands[0]


def test_a_band_s_type_and_channel_cycle(fw):
    u, b = band_page(fw)
    seen = []
    for _ in range(3):
        act(fw, ACT_TYPE)
        seen.append(b.type)
    assert seen == [1, 2, 0]
    seen = []
    for _ in range(3):
        act(fw, ACT_CHANNEL)
        seen.append(b.enabled)
    assert seen == [2, 3, 1]  # both, left, right


def test_a_band_that_is_off_has_no_channel(fw):
    u, b = band_page(fw)
    b.enabled = 0
    act(fw, ACT_CHANNEL)
    assert b.enabled == 0
    act(fw, ACT_ENABLE)
    assert b.enabled == 1


def test_raise_and_lower_step_a_frequency_within_its_range(fw):
    u, b = band_page(fw)
    u.adjust, b.frequency = ACT_FREQUENCY, 1000
    act(fw, ACT_RAISE)
    assert b.frequency == 1001
    act(fw, ACT_STEP, ACT_STEP)  # 1, 10, then 100
    act(fw, ACT_LOWER)
    assert b.frequency == 901
    b.frequency = 25
    act(fw, ACT_LOWER)
    assert b.frequency == 20
    b.frequency = 19950
    act(fw, ACT_RAISE)
    assert b.frequency == 20000
    act(fw, ACT_STEP, ACT_STEP, ACT_STEP)  # wraps to 1 by way of 1000
    assert u.step == 1


def test_q_steps_a_twentieth_within_its_range(fw):
    u, b = band_page(fw)
    u.adjust, b.q = ACT_QUALITY, 1
    act(fw, ACT_RAISE)
    assert b.q == pytest.approx(1.05)
    b.q = .12
    act(fw, ACT_LOWER)
    assert b.q == .1
    b.q = 9.99
    act(fw, ACT_RAISE)
    assert b.q == 10


@pytest.mark.parametrize('typed, want', ((500, 500), (5, 20), (99999, 20000)))
def test_a_typed_frequency_is_clamped(fw, typed, want):
    u, b = band_page(fw)
    u.adjust, u.typed = ACT_FREQUENCY, typed
    act(fw, ACT_TYPED)
    assert b.frequency == want


def test_a_band_edit_keeps_the_preamp_on_auto_only_if_it_was(fw):
    u, b = band_page(fw, automatic=1)
    u.adjust = ACT_FREQUENCY
    act(fw, ACT_RAISE)
    assert u.draft.preamp == pytest.approx(-6, abs=1e-6) and u.dirty == 1
    u, b = band_page(fw, automatic=2)
    u.draft.preamp = -1
    act(fw, ACT_RAISE)
    assert u.draft.preamp == -1


@pytest.mark.parametrize('pick, row, field, want', ((ACT_BALANCE, 0, 'balance', -12), (ACT_BALANCE, 24, 'balance', 0), (ACT_BALANCE, 48, 'balance', 12),
                                                    (ACT_PREAMP, 1, 'preamp', 12), (ACT_PREAMP, 73, 'preamp', -24)))
def test_a_picker_s_rows_are_half_decibels(fw, pick, row, field, want):
    u = ui(fw)
    u.draft = peak_preset(6)
    u.screen, u.pick = PICK, pick
    act(fw, row)
    assert getattr(u.draft, field) == want and u.screen == HOME and u.dirty == 1


def test_the_gain_picker_reaches_24_either_way_and_turns_the_band_on(fw):
    for row, want in ((0, 24), (48, 0), (96, -24)):
        u, b = band_page(fw)
        b.enabled = 0
        u.screen, u.pick = PICK, ACT_GAIN
        act(fw, row)
        assert b.gain == want and b.enabled == 1 and u.screen == BAND


def test_a_row_past_a_picker_s_last_does_nothing(fw):
    u = ui(fw)
    u.screen, u.pick, u.draft.preamp = PICK, ACT_PREAMP, -1
    act(fw, 74)
    assert u.draft.preamp == -1 and u.screen == PICK


def test_preamp_s_first_row_is_auto_and_any_other_a_pick(fw):
    u = ui(fw)
    u.draft = peak_preset(6)
    u.screen, u.pick = PICK, ACT_PREAMP
    act(fw, 3)
    assert u.draft.automatic == 2 and u.draft.preamp == 11
    u.screen, u.pick = PICK, ACT_PREAMP
    act(fw, 0)
    assert u.draft.automatic == 1 and u.draft.preamp == pytest.approx(-6, abs=1e-6)


def test_back_steps_up_one_screen(fw):
    u = ui(fw)
    for screen, pick, want in ((BAND, 0, HOME), (PRESETS, 0, HOME), (IMPORTS, 0, PRESETS), (SAVES, 0, PRESETS), (STOCKS, 0, PRESETS), (ADJUST, 0, BAND),
                               (PICK, ACT_GAIN, BAND), (PICK, ACT_PREAMP, HOME), (PICK, ACT_BALANCE, HOME),
                               (PICK, ACT_WIDTH, SAVES), (PICK, ACT_AUTO_BIAS, SAVES)):
        u.screen, u.pick = screen, pick
        act(fw, ACT_BACK)
        assert u.screen == want, screen
    assert not fw.calls('navigator_back')
    u.screen = HOME
    act(fw, ACT_BACK)
    assert fw.calls('navigator_back')


def test_reset_is_the_default_draft_keeping_the_switch(fw):
    u = ui(fw)
    u.draft = peak_preset(6)
    u.draft.bypass, u.name = 0, b'Rock'
    act(fw, ACT_RESET)
    assert u.draft.bands[0].gain != 0 and u.dirty == 0 and u.name == b'Rock'  # it asks first
    act(fw, ACT_YES)
    assert u.draft.count == 10 and u.draft.bands[0].gain == 0 and u.draft.bypass == 0
    assert u.name == b'' and u.dirty == 1 and u.draft.preamp == 0 and u.draft.automatic == 1


def test_a_stock_preset_loads_into_the_editor_and_plays_nothing_yet(fw):
    card = Card(fw)
    u = ui(fw)
    u.screen = STOCKS
    act(fw, 1)  # Rock
    gains = [u.draft.bands[k].gain for k in range(10)]
    assert gains == [-2, 0, 2, 4, -2, -2, 0, 0, 4, 4]
    assert [u.draft.bands[k].enabled for k in range(10)] == [1, 0, 1, 1, 1, 1, 0, 0, 1, 1]
    assert u.name == b'Rock' and u.screen == HOME and u.draft.preamp < 0 and not card.files


def test_a_row_past_the_stock_presets_does_nothing(fw):
    u = ui(fw)
    u.screen = STOCKS
    act(fw, 8)
    assert u.screen == STOCKS


def test_saving_takes_a_slot_and_asks_before_replacing_it(fw):
    card = Card(fw)
    u = ui(fw)
    u.draft = peak_preset(6)
    act(fw, ACT_SAVE, 0)
    path = f'{SAVED}/Manual 01.peq'
    assert card.files[path][:8] == b'Q2PEQ02\0' and b'saved' in u.status
    first = card.files[path]
    u.draft.bands[0].gain = 3
    act(fw, ACT_SAVE, 0)
    assert u.screen == CONFIRM and u.previous == SAVES and card.files[path] == first
    act(fw, ACT_CANCEL)
    assert u.screen == SAVES and card.files[path] == first
    act(fw, 0, ACT_YES)
    assert u.screen == SAVES and card.files[path] != first


def test_an_import_saves_a_copy_or_says_which_line_failed(fw):
    files(fw, [b'good.txt', b'bad.txt'])(b'/mnt/mmc/EQ', b'.txt')
    card = Card(fw, {'/mnt/mmc/EQ/good.txt': b'Preamp: -3 dB\n', '/mnt/mmc/EQ/bad.txt': b'\nnonsense\n'})
    u = ui(fw)
    u.screen = IMPORTS
    act(fw, 0)  # sorted: bad.txt
    assert u.status == b'Line 2: unsupported command'
    act(fw, 1)
    assert f'{SAVED}/good.peq' in card.files


def test_deleting_asks_first_and_leaves_what_plays(fw):
    files(fw, [b'a.peq'])(b'/d', b'.peq')
    card = Card(fw, {f'{SAVED}/a.peq': b'p', ACTIVE: b'x'})
    u = ui(fw)
    u.screen = DELETES
    act(fw, 0)
    assert u.screen == CONFIRM and f'{SAVED}/a.peq' in card.files
    act(fw, ACT_YES)
    assert f'{SAVED}/a.peq' not in card.files and card.files[ACTIVE] == b'x' and u.status == b'Deleted a.peq; active EQ unchanged'


def test_a_saved_preset_it_can_t_read_changes_nothing(fw):
    files(fw, [b'a.peq'])(b'/d', b'.peq')
    Card(fw, {f'{SAVED}/a.peq': b'junk'})
    u = ui(fw)
    u.draft = peak_preset(6)
    u.screen = PRESETS
    act(fw, 0)
    assert u.draft.bands[0].gain == 6 and u.status == b'Cannot read preset; settings unchanged'


def test_a_file_row_counts_through_its_page(fw):
    names = [b'%03d.peq' % k for k in range(200)]
    files(fw, names)(b'/d', b'.peq')
    Card(fw, {f'{SAVED}/130.peq': b'junk'})
    u = ui(fw)
    u.screen, u.file_page = RENAMES, 1
    act(fw, 2)  # 128 a page
    assert u.screen == NAMING and u.destination == f'{SAVED}/130.peq'.encode()
    assert u.file_page == 0  # a new screen starts on its first page


def test_the_switch_turns_peq_on_over_3eq_and_off(fw):
    config(fw)
    card = Card(fw, {ACTIVE: saved_state(fw, 1)})
    u = ui(fw)
    u.draft.bypass = 1
    act(fw, ACT_BYPASS)
    assert EqState.from_buffer_copy(card.files[ACTIVE], 8).mode == 2 and u.draft.bypass == 0
    act(fw, ACT_BYPASS)
    assert EqState.from_buffer_copy(card.files[ACTIVE], 8).mode == 0 and u.draft.bypass == 1


def test_a_failed_switch_says_so_and_stays(fw):
    config(fw)
    card = Card(fw, {ACTIVE: saved_state(fw, 0)})
    u = ui(fw)
    u.draft.bypass = 1
    fw.mock('fw_fopen', lambda path, mode, *_: card.fopen(path, mode) if C.string_at(mode)[:1] == b'r' else 0)
    act(fw, ACT_BYPASS)
    assert u.draft.bypass == 1 and u.status == b'Switch failed; EQ unchanged'


def test_a_display_only_row_does_nothing(fw):
    u = ui(fw)
    u.screen, u.status = BAND, b'kept'
    act(fw, -1)
    assert u.screen == BAND and u.status == b'kept'


E3_TABS, E3_SWITCH, E3_PRESETS, E3_RESET, E3_LOW, E3_MID, E3_HIGH = range(7)


def simple(fw, state=None):
    u = ui(fw)
    config(fw)
    card = Card(fw, {ACTIVE: state or saved_state(fw, 1)})
    e = fw.var('peq_ui__e3', E3)
    e.h, e.view, u.page, u.draft.bypass = 290, 0x7000, 0x7100, 1
    fw.mock('timer_add', lambda *_: 5)
    return u, e, card


def saved(card):
    return EqState.from_buffer_copy(card.files[ACTIVE], 8)


def test_a_gain_stays_in_6_db_and_arms_one_save(fw):
    _, e, _ = simple(fw)
    set_gain = fw.fn('peq_ui__e3_set', None, C.c_int, C.c_double)
    set_gain(0, 9)
    assert e.gain[0] == 6 and e.dirty == 1 and e.save == 5
    set_gain(1, -9)
    assert e.gain[1] == -6 and len(fw.calls('timer_add')) == 1


def test_the_same_gain_is_no_edit(fw):
    _, e, _ = simple(fw)
    fw.fn('peq_ui__e3_set', None, C.c_int, C.c_double)(0, 0)
    assert e.dirty == 0 and not fw.calls('timer_add')


@pytest.mark.parametrize('gain, y', ((0, 184), (6, 138), (-6, 230), (3, 161)))
def test_a_slider_s_knob_follows_its_gain(fw, gain, y):
    fw.var('peq_ui__e3', E3).h = 290
    assert fw.fn('peq_ui__e3_y', C.c_int, C.c_double)(gain) == y


def test_a_flush_saves_the_gains_with_their_headroom_and_tells_a_playing_3eq(fw):
    _, e, card = simple(fw, saved_state(fw, 1))
    e.gain[0], e.gain[1], e.gain[2], e.dirty = 6, 0, 0, 1
    assert fw.fn('peq_ui__e3_flush', C.c_int)() == 1
    s = saved(card)
    assert s.eq3.bands[0].gain == 6 and s.eq3.preamp == pytest.approx(-6, abs=.01)
    assert e.dirty == 0 and fw.calls('stock_eq_trampoline')


def test_a_flush_while_another_eq_plays_leaves_the_player_alone(fw):
    _, e, card = simple(fw, saved_state(fw, 2))
    e.gain[0], e.dirty = 3, 1
    fw.fn('peq_ui__e3_flush', C.c_int)()
    assert saved(card).eq3.bands[0].gain == 3 and not fw.calls('stock_eq_trampoline')


def test_a_flush_with_nothing_to_save_writes_nothing(fw):
    _, _, card = simple(fw)
    before = card.files[ACTIVE]
    assert fw.fn('peq_ui__e3_flush', C.c_int)() == 1 and card.files[ACTIVE] == before


def test_a_failed_flush_stays_dirty_and_says_so(fw):
    _, e, card = simple(fw)
    e.gain[0], e.dirty = 3, 1
    fw.mock('fw_fopen', lambda path, mode, *_: card.fopen(path, mode) if C.string_at(mode)[:1] == b'r' else 0)
    assert fw.fn('peq_ui__e3_flush', C.c_int)() == 0
    assert e.dirty == 1 and e.status == b'Save failed; EQ unchanged'


def test_turning_3eq_off_holds_its_preamp_for_the_comparison(fw):
    u, e, card = simple(fw, saved_state(fw, 1))
    e.on = 1
    fw.fn('peq_ui__e3_switch', None, C.c_int)(0)
    s = saved(card)
    assert (s.mode, s.hold, e.on) == (0, 1, 0)


def test_turning_a_playing_peq_off_holds_nothing(fw):
    u, e, card = simple(fw, saved_state(fw, 2))
    u.draft.bypass = 0
    fw.fn('peq_ui__e3_switch', None, C.c_int)(0)
    assert (saved(card).mode, saved(card).hold) == (0, 0) and u.draft.bypass == 1


def test_a_slider_taken_over_a_playing_peq_turns_3eq_on_first(fw):
    u, e, card = simple(fw, saved_state(fw, 2))
    u.draft.bypass = 0
    fw.fn('peq_ui__e3_take', None)()
    assert saved(card).mode == 1 and e.adjusting == 1 and e.on == 1


def test_a_slider_stays_put_over_a_peq_the_switch_could_not_stop(fw):
    u, e, card = simple(fw, saved_state(fw, 2))
    u.draft.bypass = 0
    fw.mock('fw_fopen', lambda path, mode, *_: card.fopen(path, mode) if C.string_at(mode)[:1] == b'r' else 0)
    fw.fn('peq_ui__e3_take', None)()
    assert e.adjusting == 0 and e.status == b'Switch failed; EQ unchanged'


def test_a_touched_slider_stays_put_over_a_peq_the_switch_could_not_stop(fw):
    u, e, card = simple(fw, saved_state(fw, 2))
    u.draft.bypass = 0
    fw.mock('fw_fopen', lambda path, mode, *_: card.fopen(path, mode) if C.string_at(mode)[:1] == b'r' else 0)
    fw.fn('peq_ui__e3_touch', C.c_int, C.c_void_p, C.c_void_p)(None, pointer(0x100, 50, 138))
    assert (e.dragging, e.adjusting, e.gain[0], e.dirty) == (0, 0, 0, 0) and e.status == b'Switch failed; EQ unchanged'


def test_reset_is_flat_saved_at_once(fw):
    _, e, card = simple(fw, saved_state(fw, 1))
    e.gain[0], e.gain[1], e.gain[2], e.focus = 1, 2, 3, E3_RESET
    fw.fn('peq_ui__e3_activate', None)()
    assert list(e.gain) == [0, 0, 0] and [saved(card).eq3.bands[k].gain for k in range(3)] == [0, 0, 0]


def test_the_wheel_walks_the_six_and_stops_at_each_end(fw):
    u, e, _ = simple(fw)
    key = fw.fn('eq_key', C.c_int, C.c_void_p, C.c_uint)
    e.focus = E3_LOW
    seen = []
    for k in (NEXT, NEXT, NEXT, PREV):
        assert key(0x7100, k) == 1
        seen.append(e.focus)
    assert seen == [E3_MID, E3_HIGH, E3_HIGH, E3_MID]
    e.focus = E3_TABS
    key(0x7100, PREV)
    assert e.focus == E3_TABS


def test_the_wheel_turns_a_taken_slider_half_a_db_a_tick(fw):
    _, e, _ = simple(fw)
    key = fw.fn('eq_key', C.c_int, C.c_void_p, C.c_uint)
    e.focus, e.adjusting = E3_MID, 1
    key(0x7100, NEXT), key(0x7100, NEXT), key(0x7100, PREV)
    assert e.gain[1] == .5 and e.focus == E3_MID


def test_other_pages_and_keys_are_not_simple_s(fw):
    key = fw.fn('eq_key', C.c_int, C.c_void_p, C.c_uint)
    assert key(0x7100, NEXT) == 0  # no page
    simple(fw)
    assert key(0x7101, NEXT) == 0 and key(0x7100, PLAY) == 0


def pointer(kind, x, y):
    raw = C.create_string_buffer(0x40)
    struct.pack_into('<i', raw, 0, kind)
    struct.pack_into('<ii', raw, 0x18, x, y)
    return raw


@pytest.mark.parametrize('x, y, band, gain', ((50, 184, 0, 0), (200, 138, 1, 6), (300, 230, 2, -6), (50, 110, 0, 6), (50, 400, 0, -6), (50, 180, 0, .5), (50, 188, 0, -.5)))
def test_a_slider_follows_the_finger_by_half_decibels(fw, x, y, band, gain):
    _, e, _ = simple(fw)
    if gain == 0:
        e.gain[band] = 1
    assert fw.fn('peq_ui__e3_touch', C.c_int, C.c_void_p, C.c_void_p)(None, pointer(0x100, x, y)) == 0
    assert e.focus == E3_LOW + band and e.gain[band] == gain and e.dragging == 1


def test_a_lift_ends_the_drag_and_saves(fw):
    _, e, card = simple(fw, saved_state(fw, 1))
    touch = fw.fn('peq_ui__e3_touch', C.c_int, C.c_void_p, C.c_void_p)
    touch(None, pointer(0x100, 50, 138))
    touch(None, pointer(0x104, 50, 138))
    assert (e.dragging, e.adjusting, e.dirty) == (0, 0, 0) and saved(card).eq3.bands[0].gain == 6


def test_a_touch_on_the_tabs_is_not_simple_s(fw):
    _, e, _ = simple(fw)
    fw.fn('peq_ui__e3_touch', C.c_int, C.c_void_p, C.c_void_p)(None, pointer(0x100, 50, 51))
    assert not e.dragging


@pytest.mark.parametrize('x, focus', ((12, E3_SWITCH), (156, E3_SWITCH), (157, E3_PRESETS), (305, E3_PRESETS), (306, E3_RESET)))
def test_a_touch_on_the_buttons_takes_the_nearest(fw, x, focus):
    _, e, _ = simple(fw)
    fw.fn('peq_ui__e3_touch', C.c_int, C.c_void_p, C.c_void_p)(None, pointer(0x100, x, 60))
    assert e.focus == focus


# Up Next

class Un(C.Structure):
    _fields_ = [('page', C.c_void_p), ('idx', C.c_uint * 500), ('view', C.c_void_p), ('n', C.c_uint), ('hash', C.c_uint), ('row', C.c_uint),
                ('timer', C.c_uint), ('now', C.c_uint), ('pos', C.c_uint), ('held', C.c_int), ('stale', C.c_int)]


def un(fw):
    return fw.var('upnext__un', Un)


def test_the_page_closing_forgets_it(fw):
    u = un(fw)
    u.page, u.timer = 0x7000, 17
    assert fw.fn('upnext__un_closed', C.c_int, C.c_void_p, C.c_void_p)(0x7000, None) == 0
    assert u.page is None and u.timer == 0
    assert [a[0] for _, a in fw.calls('timer_remove')] == [17]


def queue_row(fw, at, size):
    u = un(fw)
    u.page, u.n, u.idx[3] = 0x7000, 4, at
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = 0x5000  # a 32-bit pointer's cell, as on the Q2
    fw.mock('fw_deque_size', lambda *_: size)
    record = block(fw, size=0x60)
    fw.mock('fw_deque_at', lambda *_: record)
    u.hash = fw.fn('queue_hash', C.c_uint, C.c_void_p)(0x5000)


@pytest.mark.parametrize('at, size, plays', ((7, 8, True), (8, 8, False), (0, 0, False)))
def test_a_row_plays_its_track_only_while_the_queue_holds_it(fw, at, size, plays):
    queue_row(fw, at, size)
    assert fw.fn('upnext__un_play', C.c_int, C.c_void_p, C.c_void_p)(3, None) == 0
    assert [c[1][0] for c in fw.calls('player_start_queue')] == ([at] if plays else [])
    assert fw.calls('navigator_back')


def test_a_row_starts_nothing_while_headphones_are_required_and_absent(fw):
    """As stock's queue row: its check (it toasts) comes before the start."""
    queue_row(fw, 7, 8)
    fw.mock('check_forbid_play_no_headset', lambda *_: 1)
    fw.fn('upnext__un_play', C.c_int, C.c_void_p, C.c_void_p)(3, None)
    assert fw.calls('check_forbid_play_no_headset') and not fw.calls('player_start_queue') and fw.calls('navigator_back')


def test_a_row_with_no_queue_only_closes(fw):
    u = un(fw)
    u.page, u.n, u.idx[0] = 0x7000, 1, 1
    fw.fn('upnext__un_play', C.c_int, C.c_void_p, C.c_void_p)(0, None)
    assert not fw.calls('player_start_queue') and fw.calls('navigator_back')


def test_up_next_opens_one_page_at_a_time(fw):
    u = un(fw)
    u.page = 0x7000
    fw.fn('up_next', None)()
    assert not fw.calls('window_create') and u.page == 0x7000


def test_a_move_with_the_page_gone_or_a_row_out_of_range_does_nothing(fw):
    u = un(fw)
    move = fw.fn('upnext__un_move', C.c_int, C.c_void_p)
    fw.var('fw_ctx_mcl_pdeqplaylist', C.c_uint).value = 0x5000  # a 32-bit pointer's cell, as on the Q2
    u.n, u.row, u.timer = 2, 0, 1
    move(None)  # no page
    assert u.timer == 0
    u.page, u.row, u.timer = 0x7000, 2, 2
    move(None)  # past the rows
    assert u.timer == 0 and not fw.calls('widget_destroy_children')


def shuffle_songs(fw):
    """Advanced play's Shuffle Songs on (playback.c's s: active, shuffle): Up Next's holds move rows."""
    s = fw.var('playback__s', C.c_int * 2)
    s[0] = s[1] = 1


def test_a_hold_on_a_row_arms_the_move(fw):
    u = un(fw)
    u.page, u.view = 0x7000, 0x7100
    fw.mock('widget_get_prop_int', lambda *_: 4)
    fw.mock('timer_add', lambda *_: 1)
    shuffle_songs(fw)
    hold = fw.fn('un_hold', C.c_int, C.c_void_p)
    assert hold(0x7000) == 1 and u.row == 4 and u.timer == 1
    assert hold(0x7000) == 1 and len(fw.calls('timer_add')) == 1


def test_a_hold_with_no_row_or_on_another_page_is_stock_s(fw):
    u = un(fw)
    u.page, u.view = 0x7000, 0x7100
    fw.mock('timer_add', lambda *_: 1)
    hold = fw.fn('un_hold', C.c_int, C.c_void_p)
    fw.mock('widget_get_prop_int', lambda *_: 4)
    assert hold(0x7001) == 0 and hold(None) == 0
    fw.mock('widget_get_prop_int', lambda *_: -1)
    assert hold(0x7000) == 0


def test_a_hold_that_can_t_arm_its_timer_is_stock_s(fw):
    """Under Shuffle Songs only: the Shuffle button's list (no advanced shuffle) takes a hold and arms nothing."""
    u = un(fw)
    u.page, u.row = 0x7000, 9
    fw.mock('widget_get_prop_int', lambda *_: 4)
    hold = fw.fn('un_hold', C.c_int, C.c_void_p)
    assert hold(0x7000) == 1 and not fw.calls('timer_add')
    u.row = 9
    shuffle_songs(fw)
    assert hold(0x7000) == 0 and u.row == 9


@pytest.mark.hostile('folder_delete.c:ringnav_folder_rm')
def test_a_folder_s_delete_removes_that_folder_alone_whatever_its_name(fw, tmp_path):
    """ringnav_folder_rm as remove_file calls it, its command run by /bin/sh: $, backticks and ' stay the name's."""
    rm = fw.fn('ringnav_folder_rm', C.c_int, C.c_void_p, C.c_uint, C.c_char_p, C.c_char_p)
    for name in ('$NOT', "Guns N' Roses", 'x$(touch p)`touch q`'):
        (tmp_path/'Music'/name/'CD1').mkdir(parents=True)
        (tmp_path/'Music'/'kept').mkdir(exist_ok=True)
        cmd = block(fw, size=0x61b)
        rm(cmd, 0x61b, b'rm -rf "%s"', str(tmp_path/'Music'/name).encode())
        subprocess.run(['sh', '-c', C.string_at(cmd).decode()], cwd=tmp_path, check=True)
        assert sorted(p.name for p in tmp_path.rglob('*')) == ['Music', 'kept']
    cmd = block(fw, size=25)  # exactly the command and its NUL
    assert rm(cmd, 25, b'rm -rf "%s"', b"/mnt/mmc/a'b") == 24 and C.string_at(cmd) == b"rm -rf '/mnt/mmc/a'\\''b'"
    assert rm(cmd, 24, b'rm -rf "%s"', b"/mnt/mmc/a'b") == 1 and C.string_at(cmd) == b':'  # a byte short: removes nothing
    assert rm(cmd, 25, b'rm -rf %s', b'/mnt/mmc/a') == 1 and C.string_at(cmd) == b':'  # no quoted path to put it in


def test_a_playlist_path_the_parser_has_no_room_for_fails_as_an_unreadable_file(fw):
    """ringnav_m3u_parse, on stock's toolsParseM3u8Format: no path, none from the root or one of 0x400 bytes empties the
    directory list and is -1 without stock's copies; any other, $, backticks and quotes too, goes to stock as given."""
    parse = fw.fn('ringnav_m3u_parse', C.c_int, C.c_void_p)
    fw.var('fw_ctx_tools_pdeq_directory', C.c_uint).value = 0x1234
    fw.mock('stock_m3u_parse_trampoline', lambda *_: 7)
    refused = [None, block(fw), block(fw, b'x.m3u'), block(fw, b'/' + b'a' * 0x3fb + b'.m3u')]
    assert [parse(p) for p in refused] == [-1] * 4 and not fw.calls('stock_m3u_parse_trampoline')
    assert [args[0] & 0xffffffff for _, args in fw.calls('fw_deque_clear')] == [0x1234] * 4
    taken = [block(fw, p) for p in (b'/' + b'a' * 0x3fa + b'.m3u', b'/mnt/mmc/A$AP Rocky/x.m3u', b'/mnt/mmc/`x`/"$(y)".m3u8')]
    assert [parse(p) for p in taken] == [7] * 3 and len(fw.calls('fw_deque_clear')) == 4
    assert [args[0] for _, args in fw.calls('stock_m3u_parse_trampoline')] == taken


@pytest.mark.parametrize('path, taken', [
    ('/mnt/mmc/a.m3u', 1), ('/mnt/mmc/a.b.M3U8', 1), ('/mnt/mmc/周杰倫/歌單.M3u', 1), ('/mnt/usb/.m3u8', 1),
    ('/mnt/data/tidal.conf', 0), ('/etc/passwd', 0), ('/mnt/mmc/a.m3u/b', 0), ('/mnt/mmc/a.m3u/../../data/tidal.conf', 0), ('/mnt/mmc/a.m3u8x', 0), ('/mnt/mmc/m3u', 0),
    ('/mnt/mmc/a.m3', 0), ('/mnt/mmc/a.m3u ', 0)])
def test_only_a_playlist_is_read_as_one(fw, path, taken):
    """SyncLink's phone gets back the lines of the file it names."""
    fw.mock('stock_m3u_parse_trampoline', lambda *_: 7)
    assert fw.fn('ringnav_m3u_parse', C.c_int, C.c_char_p)(path.encode()) == (7 if taken else -1)
    assert len(fw.calls('stock_m3u_parse_trampoline')) == taken and len(fw.calls('fw_deque_clear')) == 1 - taken


@pytest.mark.hostile('playlists.c:ringnav_iconv_cmd_0x400', 'playlists.c:ringnav_iconv_cmd_0x600', 'playlists.c:ringnav_iconv_cmd_0x200')
@pytest.mark.parametrize('entry, n', [('ringnav_iconv_cmd_0x400', 0x400), ('ringnav_iconv_cmd_0x600', 0x600), ('ringnav_iconv_cmd_0x200', 0x200)])
def test_a_file_s_conversion_quotes_its_path(fw, tmp_path, entry, n):
    """ringnav_iconv_cmd_0x400 as the playlist parser's sprintfs call it, ringnav_iconv_cmd_0x600 as the lyrics loader's
    and ringnav_iconv_cmd_0x200 as the CUE parser's, each command run by /bin/sh with a stand-in iconv that writes its
    arguments and the file it was given: the file named reaches it whatever the name holds, and nothing in the name
    runs. A format without its quoted path, or a path the entry's n bytes have no room for, converts nothing and empties
    the output; one that fits to the byte converts. Nothing is written at or past n."""
    iconv = fw.fn(entry, C.c_int, C.c_void_p, C.c_char_p, C.c_char_p, C.c_char_p)
    playlist = tmp_path/'A$AP Rocky'/'x`echo>b`"$(echo>c)" it\'s.m3u'
    playlist.parent.mkdir()
    playlist.write_bytes(b'\xff\xfe/\x00a\x00')
    (tmp_path/'bin').mkdir()
    (tmp_path/'bin'/'iconv').write_text('#!/bin/sh\necho "$@" >&2\nfor f; do :; done\nexec cat "$f" 2>/dev/null\n')
    (tmp_path/'bin'/'iconv').chmod(0o755)
    out = tmp_path/'tmploadm3u.txt'
    run = lambda cmd: subprocess.run(['sh', '-c', C.string_at(cmd).decode()], cwd=tmp_path, capture_output=True,
                                     env={'PATH': f'{tmp_path/"bin"}:{os.environ["PATH"]}'}).stderr

    def command(fmt, path):
        cmd = block(fw, b'\xaa' * 2 * n)
        assert iconv(cmd, fmt, path, str(out).encode()) == len(C.string_at(cmd))
        assert C.string_at(cmd + n, n) == b'\xaa' * n
        return cmd
    for fmt in [*host.tools_build.ICONV_FORMATS, b'iconv -f x -t utf-8 %s > %s']:
        out.write_bytes(b'stale')
        cmd = command(fmt, str(playlist).encode())
        quoted = b'"%s"' in fmt
        assert run(cmd) == (fmt[6:fmt.index(b' "')] + b' ' + str(playlist).encode() + b'\n' if quoted else b''), fmt
        assert out.read_bytes() == (b'\xff\xfe/\x00a\x00' if quoted else b''), fmt
        assert sorted(p.name for p in tmp_path.iterdir()) == ['A$AP Rocky', 'bin', 'tmploadm3u.txt']
    room = n - len(b"iconv -f unicodelittle -t utf-8 '' >") - len(str(out)) - 1  # the quoted path's bytes
    fits = b"/'" + b'a' * (room - 5)  # a ' takes four
    for path, size, said in ((fits, n - 1, b'-f unicodelittle -t utf-8 ' + fits + b'\n'),
                             (fits + b'a', len(b' >') + len(str(out)), b'')):
        out.write_bytes(b'stale')
        cmd = command(host.tools_build.ICONV_FORMATS[0], path)
        assert len(C.string_at(cmd)) == size and run(cmd) == said
        assert out.read_bytes() == b''  # no file, or none named: no line of the last file's


@pytest.mark.parametrize('ini, receives', [(None, True), ('[Q2POD]\nBTRECEIVE=1\n', True), ('[Q2POD]\nBTRECEIVE=0\n', False)])
def test_bluealsas_launcher_offers_a_phone_the_q2_unless_receive_audio_is_off(tmp_path, ini, receives):
    """usr/bin/bluealsa2 as tools/build.py edits it, under the host's sh: it reads config.ini at each Bluetooth on."""
    config, daemon = tmp_path/'config.ini', tmp_path/'bluealsa'
    if ini:
        config.write_text(ini)
    daemon.write_text('#!/bin/sh\necho "$@"\n')
    daemon.chmod(0o755)
    launcher = host.tools_build.BT_KEEPALIVE[1].decode().replace('/mnt/data/config.ini', str(config))
    said = subprocess.run(['sh', '-c', launcher], env={'PATH': f'{tmp_path}:{os.environ["PATH"]}'}, capture_output=True, text=True, check=True)
    assert said.stdout.split() == ['--keep-alive=5', *(['-p', 'a2dp-sink'] if receives else []), '-c', 'LDAC']


def test_the_lyrics_loader_s_conversion_takes_a_card_path_of_0x3ff_bytes(fw):
    """ringnav_iconv_cmd_0x600 with stock's /tmp/templyric: a path of 0x3ff bytes, the longest a card path is, goes
    whole into each of stock's commands, with no ' or with as many as the longest command has room for (154)."""
    iconv = fw.fn('ringnav_iconv_cmd_0x600', C.c_int, C.c_void_p, C.c_char_p, C.c_char_p, C.c_char_p)
    most = (0x600 - len(b"iconv -f unicodelittle -t utf-8 '' >/tmp/templyric") - 1 - 0x3ff) // 3  # a ' takes three more
    assert most == 154
    for quotes in (0, most, most + 1):
        path = b'/' + b"'" * quotes + b'a' * (0x3fe - quotes)
        for fmt in host.tools_build.ICONV_FORMATS:
            cmd = block(fw, size=0x600)
            iconv(cmd, fmt, path, b'/tmp/templyric')
            whole = fmt[:fmt.index(b'"')] + b"'" + path.replace(b"'", b"'\\''") + b"' >/tmp/templyric"
            fits = quotes <= most or fmt != host.tools_build.ICONV_FORMATS[0]
            assert C.string_at(cmd) == (whole if fits else b' >/tmp/templyric'), (quotes, fmt)
