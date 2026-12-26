"""AWTK's software drawing (patch/raster.c) against stock's own bodies, byte for byte: a glyph's ink over every kind of
pixel, a picture's blend 1:1 and scaled, and the glyph cache's lookup with stock's glyph_cache_add filling it. Each
runs from stock's entry, its jump to the payload, and from stock's body, with its instructions counted."""
import random
from q2emu import *
from build import GP, got

POOL, POOL_SIZE = 0x6000000, 0x400000
DST, SRC, STRUCTS = POOL + 0x100000, POOL + 0x200000, POOL + 0x300000
GUARD = 64  # bytes either side of what is drawn into, compared too
BODY = {name: int(manifest['patch_symbols'][f'stock_{name}_trampoline'], 16) for name in ('draw_glyph', 'blend_rgba', 'blend_bgra')}
FROM = {0: ('blend_image_bgra8888_bgra8888', 'blend_bgra', 3), 1: ('blend_image_bgra8888_rgba8888', 'blend_rgba', 1)}


class RasterMachine(Machine):
    """Stock's own accessors read each bitmap_t; a lock gives the pixels' address kept at +0x14, as Machine's write lock
    does. Counts instructions from the start, as RotateMachine does, and entries to stock's bodies."""
    def __init__(self):
        super().__init__()
        self.u.mem_map(POOL, POOL_SIZE)
        self.insns = self.stock_runs = self.copies = 0
        self.u.hook_add(UC_HOOK_BLOCK, lambda u, a, size, x: setattr(self, 'insns', self.insns + size // 4))
        for a in BODY.values():
            self.u.hook_add(UC_HOOK_CODE, lambda *x: setattr(self, 'stock_runs', self.stock_runs + 1), begin=a, end=a)
        self.info = STRUCTS + 0x800  # system_info_t: its flags are all these read

    def hook(self, u, address, size, unused):
        name = self.handlers.get(address)
        if address == syms['soft_copy_image']: self.copies += 1
        if name == 'tk_alloc': return self.returns(self.alloc(u.reg_read(REGS[0])), clobber=True)
        if name == 'bitmap_lock_buffer_for_read': return self.returns(self.get(u.reg_read(REGS[0]) + 0x14), clobber=True)
        if name == 'raster:info': return self.returns(self.info, clobber=True)
        return super().hook(u, address, size, unused)

    def bitmap(self, at, w, h, line, pixels, fmt, flags=0):
        self.word(at, w); self.word(at + 4, h); self.word(at + 8, line)
        self.u.mem_write(at + 0xc, struct.pack('<HH', flags, fmt)); self.word(at + 0x14, pixels)
        return at

    def timed(self, entry, args, stack=()):
        n, runs = self.insns, self.stock_runs
        ret = self.call(address=entry, args=args, stack=stack, gap=0, count=60_000_000)
        return ret, self.insns - n, self.stock_runs - runs


m = RasterMachine()
m.handlers.pop(syms['time_now_ms'], None)  # stock's own would run into libc, were glyph_cache_add still to ask it
m.handlers[syms['system_info']] = 'raster:info'
rnd = random.Random(1222)
ALPHAS = (0, 1, 2, 9, 0x7f, 0x80, 0xf4, 0xf5, 0xf8, 0xf9, 0xfa, 0xfe, 0xff)


def pixels(n, alpha):
    """n pixels of any colour, their alphas alpha's: a number, or any of ALPHAS and between."""
    a = [alpha] * n if isinstance(alpha, int) else [rnd.choice(ALPHAS) if rnd.random() < .5 else rnd.randrange(256) for _ in range(n)]
    return b''.join(rnd.randbytes(3) + bytes([x]) for x in a)


def both(entry, body, args, page, stack=()):
    """The entry and stock's body on the same page: results and pages equal. Returns the two counts and whether the
    hook handed the call on."""
    out = []
    for at in (entry, body):
        m.u.mem_write(DST, page)
        ret, n, runs = m.timed(at, args, stack)
        out.append((ret, bytes(m.u.mem_read(DST, len(page))), n, runs))
    (r1, p1, ours, handed), (r2, p2, stock, _) = out
    assert (r1, p1) == (r2, p2), (args, stack, r1, r2, next((i for i in range(len(p1)) if p1[i] != p2[i]), None))
    return ours, stock, handed


# --- A glyph's ink: a 375 x 320 lcd_mem, every coverage over every kind of pixel under it
LCD, GLYPH, RECT = STRUCTS, STRUCTS + 0x400, STRUCTS + 0x440
def ink(w=24, h=30, color=0xffffffff, glob=255, under='any', clip=None, fmt=0, flags=0, x=11, y=7, coverage=None, shift=0):
    m.word(LCD + O['LCD_W'], 375); m.word(LCD + O['LCD_H'], 320); m.word(LCD + O['LCD_LINE_LENGTH'], 1500)
    m.word(LCD + O['LCD_OFFLINE_FB'], DST + GUARD + shift); m.word(LCD + O['LCD_TEXT_COLOR'], color)
    m.byte(LCD + O['LCD_GLOBAL_ALPHA'], glob); m.word(m.info + O['SYSTEM_FLAGS'], flags)
    m.u.mem_write(SRC, coverage or rnd.randbytes(w * h))
    m.u.mem_write(GLYPH, struct.pack('<hhHHHBBI', 0, -h, w, h, w, fmt, (w + 1) // 2 if fmt else w, SRC))
    clip = clip or (0, 0, w, h)
    for i, v in enumerate(clip): m.word(RECT + 4 * i, v)
    page = rnd.randbytes(GUARD) + pixels(375 * 60, under) + rnd.randbytes(GUARD)
    return both(HOOKS['lcd_mem_draw_glyph'][0], BODY['draw_glyph'], (LCD, GLYPH, RECT, x), page, (y,))

every = bytes(range(256)) * 3
for color in (0xffffffff, 0xff000000, 0xff3c82f6, 0x80ff8000, 0x01ffffff, 0x00ffffff):
    for glob in (255, 128, 0):
        for under in (255, 'any'):
            assert not ink(24, 32, color, glob, under, coverage=every)[2]
for _ in range(24):  # any size, clipped to any part, as canvas_draw_glyph clips
    w, h = rnd.randint(1, 40), rnd.randint(1, 40)
    cx, cy = rnd.randrange(w), rnd.randrange(h)
    assert not ink(w, h, rnd.getrandbits(32) | 0xff000000, clip=(cx, cy, rnd.randint(1, w - cx), rnd.randint(1, h - cy)))[2]
for clip in ((0, 0, 0, 9), (0, 0, 9, 0), (0, 0, -3, 9)): assert not ink(clip=clip)[2]
passed()
# Stock's own: four bits a pixel, a format it doesn't draw, an lcd drawn turned, pixels off a word
for kw in (dict(fmt=4), dict(fmt=2), dict(flags=1, x=40, y=40), dict(shift=1)): assert ink(**kw)[2] == 1, kw
passed()
# An "e"'s worth: an outline of edge pixels, solid strokes and empty corners
soft = bytes(max(0, min(255, int((3.5 - abs(math.hypot(i % 16 - 7.5, i // 16 - 9) - 6)) * 160))) for i in range(16 * 20))
ours, stock, _ = ink(16, 20, under=255, coverage=soft)
assert ours * 5 < stock * 3, (ours, stock)  # and stock's memcpy a soft pixel is free here
cost_line('glyph 16x20', ours); passed()


# --- A picture's blend
def blend(kind=1, size=(40, 40), at=(3, 5), src=None, part=None, to=None, alpha=255, over='any', of='any', flags=0,
          line=0, page_size=(64, 64), fmt=None):
    entry, body, form = FROM[kind]
    (w, h), (pw, ph) = size, page_size
    line = line or w * 4
    m.u.mem_write(SRC, src or b''.join(pixels(w, of) + rnd.randbytes(line - w * 4) for _ in range(h)))
    img = m.bitmap(STRUCTS, w, h, line, SRC, form if fmt is None else fmt, flags)
    dst = m.bitmap(STRUCTS + 0x40, pw, ph, pw * 4, DST + GUARD, 3)
    part = part or (0, 0, w, h)
    for i, v in enumerate((*at, *(to or part[2:]))): m.u.mem_write(STRUCTS + 0x80 + 4 * i, struct.pack('<f', v))
    for i, v in enumerate(part): m.u.mem_write(STRUCTS + 0x90 + 4 * i, struct.pack('<f', v))
    page = rnd.randbytes(GUARD) + pixels(pw * ph, over) + rnd.randbytes(GUARD)
    return both(HOOKS[entry][0], BODY[body], (dst, img, STRUCTS + 0x80, STRUCTS + 0x90), page, (alpha,))

for kind in (0, 1):
    for flags in (0, 2, O['BITMAP_PREMULTI']):
        for under in (255, 0, 'any'):
            for alpha in (255, 0xf9, 0xf8, 0x80, 9, 8, 0):
                assert blend(kind, alpha=alpha, over=under, flags=flags)[2] == (alpha < 9), (kind, flags, under, alpha)
    passed()
    for _ in range(24):  # any part of a picture at any size, whole and fractional edges, padded lines
        w, h = rnd.randint(1, 60), rnd.randint(1, 60)
        x, y = rnd.randrange(w), rnd.randrange(h)
        pw, ph = rnd.randint(1, w - x), rnd.randint(1, h - y)
        half = rnd.choice((0, 0, .5, .25)) if x + pw < w and y + ph < h else 0
        to = (rnd.randint(1, 50), rnd.randint(1, 50)) if rnd.random() < .7 else (pw, ph)
        at = (rnd.randrange(65 - int(to[0])), rnd.randrange(65 - int(to[1])))
        assert not blend(kind, (w, h), at, part=(x + half, y + half, pw, ph), to=to, line=w * 4 + rnd.choice((0, 0, 4, 28)),
                         alpha=rnd.choice((255, 255, 200)))[2]
    passed()
    # Stock's own: a rectangle off either bitmap, nothing to draw, lines off a word, another format
    for kw in (dict(at=(30, 30)), dict(at=(-1, 0)), dict(part=(20, 0, 30, 30)), dict(part=(0, -2, 9, 9)), dict(part=(0, 0, 0, 9)),
               dict(to=(0, 9)), dict(line=162), dict(fmt=5)):
        assert blend(kind, **kw)[2] == 1, kw
    passed()
# An opaque RGBA cover and an icon with clear, solid and edge pixels
ours, stock, _ = blend(1, (160, 160), (0, 0), of=255, over=255, page_size=(160, 160))
assert ours * 2 < stock, (ours, stock)
cost_line('cover blend 160x160', ours)
disc = b''.join(b'\x20\x80\xf0' + bytes([max(0, min(255, int((18 - math.hypot(i % 40 - 19.5, i // 40 - 19.5)) * 160)))]) for i in range(1600))
ours, stock, _ = blend(1, src=disc, over=255)
assert ours * 5 < stock * 3, (ours, stock)
cost_line('icon blend 40x40', ours); passed()


# --- The glyph cache: stock's glyph_cache_add fills it, as font_stb does after a miss; 256 places
CACHE, OUT = STRUCTS + 0x1000, STRUCTS + 0xf00
def glyph_at(n): return STRUCTS + 0x8000 + 16 * n
def fresh(places=256):
    m.u.mem_write(CACHE, struct.pack('<4I', 0, places, CACHE + 0x40, 0) + bytes(0x30 + 24 * places))
def add(code, size, n):
    m.u.mem_write(glyph_at(n), struct.pack('<hhHHHBBI', n + 100, -n, code & 0xffff, size, 7, 0, 0, 0x1234 + n))
    assert m.call(address=syms['glyph_cache_add'], args=(CACHE, code, size, glyph_at(n)), gap=0) == 0
def look(code, size, cache=CACHE, out=OUT):  # the glyph's number, or 'none' for stock's RET_NOT_FOUND
    m.u.mem_write(OUT, b'\xaa' * 20)
    ret, n, _ = m.timed(HOOKS['glyph_cache_lookup'][0], (cache, code, size, out))
    got = bytes(m.u.mem_read(OUT, 20)); assert got[16:] == b'\xaa' * 4
    return (struct.unpack_from('<h', got)[0] - 100 if ret == 0 else {9: 'none'}.get(ret, ret)), n

fresh()
assert look(65, 24)[0] == 'none' and look(65, 24, 0)[0] == 0x10 and look(65, 24, CACHE, 0)[0] == 0x10
keys = [(code, size) for size in (14, 18, 24, 30) for code in range(32, 96)]
for n, k in enumerate(keys): add(*k, n)
for n, k in enumerate(keys): assert look(*k)[0] == n
assert [look(*k)[0] for k in ((65, 25), (0x4e2d, 24), (65, 24 + 0x10000))] == ['none'] * 3
passed()
again = [look(*keys[-1])[1] for _ in range(2)][1]
assert again < 80, again  # the last of 256: stock's walk took some 2,800, and then its clock
cost_line('glyph lookup', again)
# A full cache drops the glyph unused longest: every key but the 10th drawn again, one more added, then another
for k in keys[:10] + keys[11:]: look(*k)
add(0x263a, 24, 300)
assert look(*keys[10])[0] == 'none' and look(0x263a, 24)[0] == 300 and all(look(*k)[0] == n for n, k in enumerate(keys) if n != 10)
for k in keys[1:10] + keys[11:]: look(*k)
look(0x263a, 24); add(0x263b, 24, 301)
assert sum(look(*k)[0] == 'none' for k in keys) == 2 and look(0x263a, 24)[0] == 300 and look(0x263b, 24)[0] == 301
passed()


# Opaque JPEG and PNG covers. Run the decoder and LCD, including libc's
# memcpy, so the cost of soft_copy_image includes the 160 rows it copies into a wider canvas.
for name in ('bitmap_lock_buffer_for_read', 'bitmap_lock_buffer_for_write', 'bitmap_unlock_buffer',
             'bitmap_get_line_length', 'lcd_draw_image'):
    del m.handlers[syms[name]]
m.mock('tk_alloc')
m.mock('tk_calloc', 'tk_free', prefix='alloc:')
m.handlers[syms['tk_realloc']] = 'realloc@GLIBC_2.0'
libc = B / 'libc-2.28.so'
elf_loader(libc.read_bytes())(m.u)
m.word(GP + got(B / 'stock-demo', syms)['memcpy'], symbols(libc)['memcpy@@GLIBC_2.0'])
lcd = m.call(address=syms['lcd_mem_bgra8888_create_single_fb'], args=(375, 320, DST, 0), gap=0)
m.byte(lcd + O['LCD_GLOBAL_ALPHA'], 255)
m.u.mem_write(RECT, struct.pack('<4f', 0, 0, 160, 160))


def cover(kind, fmt, copies, rows):
    data = imagemagick('-size', '160x160', '-depth', '8', 'bgra:-', '-strip', '-quality', '100', kind, data=b''.join(rows))
    m.u.mem_write(SRC, data)
    img = m.alloc()
    ret, _, _ = m.timed(syms['stb_load_image'], (2, SRC, len(data), img), (1, 1, 0))
    flags, actual = struct.unpack('<HH', m.u.mem_read(img + 0xc, 4))
    assert ret == 0 and actual == fmt and flags & 1, (ret, actual, flags)
    m.u.mem_write(DST, bytes(375 * 160 * 4))
    m.copies = 0
    ret, n, _ = m.timed(syms['lcd_draw_image'], (lcd, img, RECT, RECT))
    assert ret == 0 and m.copies == copies, (ret, m.copies)
    assert m.u.mem_read(DST, 375 * 160 * 4) == b''.join(row + bytes(215 * 4) for row in rows)
    return n


solid = [b'\xf0\x80\x20\xff' * 160] * 160  # this colour survives JPEG at quality 100
copied = cover('png24:-', O['LCD_BGRA8888'], 1, solid)
blended = cover('png32:-', O['BITMAP_RGBA8888'], 0, solid)
assert copied * 5 < blended, (copied, blended)
cover('jpeg:-', O['LCD_BGRA8888'], 1, solid)
rows = [b''.join(bytes((240, y, x, 255)) for x in range(160)) for y in range(160)]  # BGRA, one colour per pixel
cover('png24:-', O['LCD_BGRA8888'], 1, rows)
cost_line('cover copy 160x160', copied); passed()
