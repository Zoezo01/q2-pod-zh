"""AWTK's software drawing (patch/raster.c), with stand-ins for stock's bitmap and lcd calls: a glyph's ink, a picture's
blend and the glyph cache's lookup, against stock's arithmetic a channel at a time. What the hooks don't take reaches
stock's body with its own arguments, nothing drawn. test/scenarios/raster.py runs them against that body itself, with a
stock build."""
import ctypes as C
import random
import struct

import pytest

from conftest import O, block

STOCK, W, H = 0x5a, 40, 30
ALPHAS = (0, 1, 2, 9, 0x80, 0xf4, 0xf5, 0xf8, 0xf9, 0xfa, 0xff)


class Glyph(C.Structure):  # navigation.h's glyph_t
    _fields_ = [('x', C.c_short), ('y', C.c_short), ('w', C.c_ushort), ('h', C.c_ushort), ('advance', C.c_ushort),
                ('format', C.c_ubyte), ('pitch', C.c_ubyte), ('data', C.c_void_p)]


def pixels(rnd, n):
    return b''.join(rnd.randbytes(3) + bytes([rnd.choice(ALPHAS)]) for _ in range(n))


def over(d, s, a):
    """Stock's pixel under s (b, g, r) at an alpha of a, where the one under it is opaque."""
    return bytes((x * a + y * (255 - a)) >> 8 for x, y in zip(s[:3], d)) + b'\xff'


class Raster:
    """A W x H canvas of random pixels. calls: what reached stock's bodies; pixel: each pixel left to its one-pixel blend."""
    def __init__(self, fw):
        self.fw, self.rnd, self.calls, self.pixel = fw, random.Random(1222), [], []
        self.page = pixels(self.rnd, W * H)
        self.fb, self.info = block(fw, size=len(self.page)), block(fw, size=0x60)
        self.flags = 0
        fw.mock('system_info', lambda *_: self.info)
        fw.mock('lcd_mem_get_line_length', lambda *_: W * 4)
        fw.mock('glyph_pixel_bgra8888', lambda p, d, s, *_: self.pixel.append(((p - self.fb) // 4, d & 0xffffffff, s & 0xffffffff)))
        fw.mock('blend_pixel_bgra8888', lambda p, s, a, premul, *_: self.pixel.append(((p - self.fb) // 4, C.string_at(s, 4), a, premul)))
        for name in ('draw_glyph', 'blend_rgba', 'blend_bgra'):
            fw.mock(f'stock_{name}_trampoline', lambda *a, name=name: self.calls.append((name, *a[:4])) or STOCK)

    def run(self, fn, *args):
        self.calls.clear(), self.pixel.clear()
        C.memmove(self.fb, self.page, len(self.page))
        got = fn(*args)
        return got, C.string_at(self.fb, len(self.page))

    def at(self, i, page=None):
        return (page or self.page)[4 * i:4 * i + 4]


@pytest.fixture
def raster(fw):
    return Raster(fw)


def draw(raster, cover, w, h, x=3, y=2, clip=None, color=0xff3c82f6, glob=255, fmt=0, turned=0, shift=0):
    lcd = block(raster.fw, size=0x130)
    C.memmove(lcd + O['LCD_OFFLINE_FB'], struct.pack('<Q', raster.fb + shift), 8)
    C.c_uint.from_address(lcd + O['LCD_TEXT_COLOR']).value = color
    C.c_ubyte.from_address(lcd + O['LCD_GLOBAL_ALPHA']).value = glob
    C.c_int.from_address(raster.info + O['SYSTEM_FLAGS']).value = turned
    g = Glyph(0, 0, w, h, w, fmt, w, block(raster.fw, cover))
    rect = (C.c_int * 4)(*(clip or (0, 0, w, h)))
    fn = raster.fw.fn('ringnav_draw_glyph', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_int, C.c_int)
    return raster.run(fn, lcd, C.addressof(g), C.addressof(rect), x, y)


@pytest.mark.parametrize('color, glob', [(0xff3c82f6, 255), (0x80ff8000, 255), (0xffffffff, 100), (0x00ffffff, 255)])
@pytest.mark.parametrize('clip', [None, (4, 3, 11, 9)])
def test_a_glyph_is_inked_as_stock(raster, color, glob, clip):
    w, h, (x, y) = 20, 16, (3, 2)
    cover = bytes(raster.rnd.choice((0, 1, 2, 77, 200, 249, 252, 255)) for _ in range(w * h))
    got, page = draw(raster, cover, w, h, x, y, clip, color, glob)
    cx, cy, cw, ch = clip or (0, 0, w, h)
    want, left = bytearray(raster.page), []
    alpha, ink = (color >> 24) * glob >> 8, bytes((color >> 16 & 255, color >> 8 & 255, color & 255))
    for j in range(ch):
        for i in range(cw):
            a, at = cover[(cy + j) * w + cx + i] * alpha >> 8, (y + j) * W + x + i
            d = raster.at(at)
            if a >= 0xfa: want[4 * at:4 * at + 4] = ink + b'\xff'
            elif a >= 2 and d[3] >= 0xf5: want[4 * at:4 * at + 4] = over(d, ink, a)
            elif a >= 2: left.append((at, int.from_bytes(d, 'little'), color & 0xffffff | a << 24))
    assert got == 0 and page == bytes(want) and raster.pixel == left and not raster.calls


@pytest.mark.parametrize('kw', [dict(fmt=4), dict(turned=1), dict(shift=2)])  # 4 bits a pixel, a turned lcd, off a word
def test_other_glyphs_are_stocks(raster, kw):
    got, page = draw(raster, bytes([255] * 64), 8, 8, **kw)
    assert got == STOCK and page == raster.page and [c[0] for c in raster.calls] == ['draw_glyph']


def picture(raster, src, size, part, to, fmt=1, alpha=255, flags=0, locks=(True, True), line=None):
    fw, line = raster.fw, line or size[0] * 4
    img, dst = block(fw, size=0x48), block(fw, size=0x48)
    data, held = block(fw, src), []
    for b, form, flag in ((img, fmt, flags), (dst, 3, 0)):
        C.memmove(b + 0xc, struct.pack('<HH', flag, form), 4)
    fw.mock('bitmap_get_physical_width', lambda b, *_: size[0] if b == img else W)
    fw.mock('bitmap_get_physical_height', lambda b, *_: size[1] if b == img else H)
    fw.mock('bitmap_get_physical_line_length', lambda b, *_: line if b == img else W * 4)
    fw.mock('bitmap_lock_buffer_for_read', lambda b, *_: held.append(b) or (data if locks[0] else 0))
    fw.mock('bitmap_lock_buffer_for_write', lambda b, *_: held.append(b) or (raster.fb if locks[1] else 0))
    fw.mock('bitmap_unlock_buffer', lambda b, *_: held.remove(b))
    a, b = (C.c_float * 4)(*to), (C.c_float * 4)(*part)
    fn = fw.fn('ringnav_blend', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p, C.c_int)
    out = raster.run(fn, dst, img, C.addressof(a), C.addressof(b), alpha)
    assert not held  # every lock let go
    return out


@pytest.mark.parametrize('fmt', [1, 3])
@pytest.mark.parametrize('alpha', [255, 0xf9, 0x80])
@pytest.mark.parametrize('part, to', [((0, 0, 24, 20), (5, 4, 24, 20)), ((2, 3, 9, 7), (0, 0, 40, 30)), ((0, 0, 24, 20), (1, 1, 10, 6)),
                                      ((1.5, 2.25, 8, 8), (3, 3, 13, 11)), ((0, 0, 24, 20), (16, 0, 24, 30))])
def test_a_picture_is_blended_as_stock(raster, fmt, alpha, part, to):
    size = (24, 20)
    src = pixels(raster.rnd, size[0] * size[1])
    got, page = picture(raster, src, size, part, to, fmt, alpha)
    (sx, sy, sw, sh), (dx, dy, w, h), a = part, to, 255 if alpha > 0xf8 else alpha
    same = (w, h) == (sw, sh)
    step, down = (256, 256) if same else (int(sw * 256 / w), int(sh * 256 / h))
    left, top = (0, 0) if same else (int((sx - int(sx)) * 256), int((sy - int(sy)) * 256))
    want, kept = bytearray(raster.page), []
    for j in range(h):
        for i in range(w):
            c = raster.at((int(sy) + (top + j * down >> 8)) * size[0] + int(sx) + (left + i * step >> 8), src)
            if fmt == 1: c = bytes((c[2], c[1], c[0], c[3]))
            at, k = (dy + j) * W + dx + i, c[3] if a == 255 else c[3] * a >> 8
            d = raster.at(at)
            if k >= 0xf9: want[4 * at:4 * at + 4] = c
            elif k and d[3] >= 0xf5: want[4 * at:4 * at + 4] = over(d, c, k)
            elif k: kept.append((at, c, a, 0))
    assert got == 0 and page == bytes(want) and raster.pixel == kept and not raster.calls


@pytest.mark.parametrize('kw', [dict(alpha=8), dict(fmt=5), dict(line=98), dict(locks=(False, True)), dict(locks=(True, False)),
                                dict(part=(20, 0, 9, 9)), dict(part=(0, 12, 9, 9)), dict(to=(35, 0, 9, 9)), dict(to=(0, 22, 9, 9)),
                                dict(part=(-1, 0, 9, 9)), dict(part=(0, -1, 9, 9)), dict(to=(-1, 0, 9, 9)), dict(to=(0, -1, 9, 9)),
                                dict(part=(0, 0, 0, 9)), dict(part=(0, 0, 9, 0)), dict(to=(0, 0, 0, 9)), dict(to=(0, 0, 9, 0))])
def test_other_pictures_are_stocks(raster, kw):
    """Too faint, a 16-bit format, lines off a word, a lock that fails, a rectangle off either bitmap or empty."""
    got, page = picture(raster, bytes(24 * 20 * 4), (24, 20), **{'part': (0, 0, 9, 9), 'to': (0, 0, 9, 9)} | kw)
    assert got == STOCK and page == raster.page and [c[0] for c in raster.calls] == ['blend_rgba']


def test_a_premultiplied_picture_leaves_the_mix_to_stocks_pixel_blend(raster):
    src = bytes((32, 24, 16, 128)) * W
    rect = (0, 0, W, 1)
    got, page = picture(raster, src, (W, 1), rect, rect, fmt=3, flags=O['BITMAP_PREMULTI'])
    assert got == 0 and page == raster.page and not raster.calls
    assert raster.pixel == [(i, src[:4], 255, 1) for i in range(W)]


@pytest.mark.parametrize('missing', range(4))
def test_an_incomplete_blend_goes_to_stock_with_its_original_arguments(raster, missing):
    fn = raster.fw.fn('ringnav_blend', C.c_int, C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p, C.c_int)
    args = [block(raster.fw, size=0x48) for _ in range(4)]
    for bitmap in args[:2]:
        C.c_ushort.from_address(bitmap + 0xe).value = 3
    args[missing] = 0
    got, page = raster.run(fn, *args, 255)
    which = 'blend_rgba' if missing == 1 else 'blend_bgra'
    assert got == STOCK and page == raster.page and raster.calls == [(which, *args)]


class Cached(C.Structure):
    _fields_ = [('used', C.c_ulonglong), ('size', C.c_ushort), ('code', C.c_uint), ('glyph', C.c_void_p)]


class Cache(C.Structure):
    _fields_ = [('size', C.c_uint), ('capacity', C.c_uint), ('items', C.c_void_p)]


def test_a_cached_glyph_is_found_by_its_key_and_stamped_as_used(fw):
    glyphs, items = (Glyph * 256)(), (Cached * 256)()
    keys = [(code, size) for size in (14, 18, 24, 30) for code in range(32, 96)]
    added = fw.fn('ringnav_glyph_added', C.c_ulonglong)
    for i, (code, size) in enumerate(keys):
        glyphs[i].x, items[i] = i + 100, Cached(added(), size, code, C.addressof(glyphs[i]))
    cache, out = Cache(255, 256, C.addressof(items)), Glyph()
    look = fw.fn('ringnav_glyph_lookup', C.c_int, C.c_void_p, C.c_uint, C.c_uint, C.c_void_p)
    find = lambda code, size: look(C.addressof(cache), code, size, C.addressof(out)) or out.x - 100
    assert items[0].used > 0  # 0 is an empty place, to stock's glyph_cache_add
    for _ in range(2):  # by the walk, then by its slot or the walk again
        assert [find(*k) for k in keys[1:255]] == [*range(1, 255)]
    assert items[0].used < min(it.used for it in items[1:255]) and find(*keys[0]) == 0
    assert find(*keys[255]) == find(65, 25) == find(65, 24 + 0x10000) == 9  # past the end, and no such key
    cache.size = 1  # its slot now points past the end: not read
    assert find(*keys[200]) == 9 and look(0, 65, 24, C.addressof(out)) == look(C.addressof(cache), 65, 24, 0) == 0x10
