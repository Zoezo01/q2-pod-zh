/* AWTK's software drawing where a paint spends its time: finding a character's cached glyph, inking
 * it, and blending a picture (docs/internals.md#drawing). Each leaves the bytes stock's own body
 * does; what it does not take is stock's. */
#include "navigation.h"

extern int stock_draw_glyph_trampoline(void *, const glyph_t *, const int *, int, int),
    stock_blend_rgba_trampoline(void *, void *, const float *, const float *, int),
    stock_blend_bgra_trampoline(void *, void *, const float *, const float *, int);

/* font_stb's glyph_cache_t, 256 glyphs a face, each found by its character and size. */
typedef struct {
    unsigned long long used;
    unsigned short size;
    unsigned code;
    glyph_t *glyph;
} cached_glyph_t;
typedef struct {
    unsigned size, capacity;
    cached_glyph_t *items;
} glyph_cache_t;

static unsigned char
    glyph_slot[256]; /* where a key was last found; an index is checked, not trusted */
static unsigned long long glyph_uses; /* glyphs found or added, in any face */

/* Stock walks the whole cache for each character drawn or measured, then reads the clock and
 * divides it by a million to stamp the hit. The stamp only picks the glyph a full cache drops, the
 * one unused longest, so it counts uses instead, 64 to a step. ponytail: glyph_cache_add compares
 * low words, as it did with milliseconds, so the order is lost once in 2^38 uses, months of
 * drawing. */
#define GLYPH_STAMP ((unsigned)(glyph_uses >> 6))
int ringnav_glyph_lookup(const glyph_cache_t *cache, unsigned code, unsigned size, glyph_t *out) {
    if (!cache || !out) return 0x10; /* RET_BAD_PARAMS */
    unsigned char *slot =
        &glyph_slot[(code + size * 41 + (unsigned)((unsigned long)cache >> 5)) & 255];
    unsigned i = *slot;
    cached_glyph_t *it = cache->items;
    if (i >= cache->size || it[i].code != code || it[i].size != size) {
        for (i = 0; i < cache->size && (it[i].code != code || it[i].size != size);) ++i;
        if (i == cache->size) return 9; /* RET_NOT_FOUND */
        *slot = (unsigned char)i;
    }
    ++glyph_uses;
    it[i].used = GLYPH_STAMP;
    *out = *it[i].glyph;
    return 0;
}
/* glyph_cache_add's stamp, its time_now_ms call. Never 0, which marks an empty place. */
unsigned long long ringnav_glyph_added(void) {
    glyph_uses += 64;
    return GLYPH_STAMP;
}

/* Channels r and b, then g, of s over an opaque d, a of 255: (s * a + d * (255 - a)) >> 8 each, as
 * stock's bytes. Neither product nor sum reaches the next channel. */
#define RB 0xff00ffu
#define G 0xff00u
#define OPAQUE 0xff000000u
#define SOLID 0xf5000000u /* a pixel this opaque counts as opaque under another */
__attribute__((always_inline)) static inline unsigned over(unsigned d, unsigned s, unsigned a) {
    unsigned n = 255 - a;
    return OPAQUE | (((s & RB) * a + (d & RB) * n) >> 8 & RB) |
           (((s & G) * a + (d & G) * n) >> 8 & G);
}
__attribute__((always_inline)) static inline unsigned swap_rb(unsigned c) { /* RGBA8888, BGRA8888 */
    c = __builtin_bswap32(c);
    return c >> 8 | c << 24;
}

/* lcd_mem_draw_glyph: stock blends each edge pixel by two calls, one a 4-byte memcpy. An
 * anti-aliased glyph on a BGRA8888 lcd of whole words; a 4-bit one or a turned lcd is stock's. */
int ringnav_draw_glyph(void *lcd, const glyph_t *g, const int *r, int x, int y) {
    unsigned char *fb = P(lcd, LCD_OFFLINE_FB);
    unsigned line = lcd_mem_get_line_length(lcd);
    if (g->format || I(system_info(), SYSTEM_FLAGS) & 1 || ((unsigned)(unsigned long)fb | line) & 3)
        return stock_draw_glyph_trampoline(lcd, g, r, x, y);
    unsigned color = (unsigned)I(lcd, LCD_TEXT_COLOR), ink = swap_rb(color) | OPAQUE,
             alpha = (color >> 24) * B(lcd, LCD_GLOBAL_ALPHA) >> 8;
    const unsigned char *s = (const unsigned char *)g->data + g->w * r[1] + r[0];
    int w = r[2], next = g->w; /* read once: the pixels written could be theirs, to the compiler */
    fb += line * (unsigned)y + 4 * (unsigned)x;
    for (int j = r[3]; j > 0; --j, s += next, fb += line) {
        unsigned *d = (unsigned *)fb;
        for (int i = 0; i < w; ++i) {
            unsigned a = s[i] * alpha >> 8, c;
            if (a < 2) continue;
            if (a >= 0xfa)
                d[i] = ink;
            else if ((c = d[i]) >= SOLID)
                d[i] = over(c, ink, a);
            else
                glyph_pixel_bgra8888(&d[i], c, (color & ~OPAQUE) | a << 24);
        }
    }
    return 0;
}

/* blend_image_bgra8888_rgba8888 and _bgra8888, one body but for the source's r and b. Opaque
 * BGRA8888 pictures drawn 1:1 can take stock's copy instead. Stock's blend calls a function
 * a pixel and saves up to thirteen registers round it. Both 1:1 and scaled, by stock's own 24.8
 * steps; a rectangle off a bitmap, lines that aren't whole words and a lock that fails are stock's.
 */
int ringnav_blend(void *dst, void *src, const float *dr, const float *sr, int alpha) {
    unsigned a = alpha & 255;
    unsigned char *d0 = 0;
    const unsigned char *s0 = 0;
    unsigned from = src ? *(unsigned short *)((char *)src + 0xe) : 0;
    int rgba = from != LCD_BGRA8888;
    if (!dst || !dr || !sr || a < 9 || *(unsigned short *)((char *)dst + 0xe) != LCD_BGRA8888 ||
        (rgba && from != BITMAP_RGBA8888))
        goto stock;
    int sx = (int)sr[0], sy = (int)sr[1], sw = (int)sr[2], sh = (int)sr[3], dx = (int)dr[0],
        dy = (int)dr[1], w = (int)dr[2], h = (int)dr[3];
    if (sx < 0 || sy < 0 || dx < 0 || dy < 0 || sw <= 0 || sh <= 0 || w <= 0 || h <= 0 ||
        sx + sw > (int)bitmap_get_physical_width(src) ||
        sy + sh > (int)bitmap_get_physical_height(src) ||
        dx + w > (int)bitmap_get_physical_width(dst) ||
        dy + h > (int)bitmap_get_physical_height(dst))
        goto stock;
    unsigned sl = bitmap_get_physical_line_length(src), dl = bitmap_get_physical_line_length(dst);
    s0 = bitmap_lock_buffer_for_read(src), d0 = bitmap_lock_buffer_for_write(dst);
    if (!s0 || !d0 || (sl | dl | (unsigned)(unsigned long)s0 | (unsigned)(unsigned long)d0) & 3) {
        bitmap_unlock_buffer(src), bitmap_unlock_buffer(dst);
        goto stock;
    }
    unsigned step = 256, down = 256, left = 0, fy = 0;
    if (w != sw || h != sh) {
        step = (unsigned)(int)(sr[2] * 256.f / dr[2]),
        down = (unsigned)(int)(sr[3] * 256.f / dr[3]);
        left = (unsigned)(int)((sr[0] - (float)sx) * 256.f),
        fy = (unsigned)(int)((sr[1] - (float)sy) * 256.f);
    }
    if (a > 0xf8) a = 255;
    /* above this a pixel is copied as it is, which under a lower alpha none is */
    unsigned mixed = a == 255 ? 0xf8ffffff : ~0u;
    int premul = (*(unsigned short *)((char *)src + 0xc) & BITMAP_PREMULTI) != 0;
    d0 += (unsigned)dy * dl + 4 * (unsigned)dx, s0 += (unsigned)sy * sl + 4 * (unsigned)sx;
    for (; h > 0; --h, d0 += dl, fy += down) {
        const unsigned *s = (const unsigned *)(s0 + (fy >> 8) * sl);
        unsigned *d = (unsigned *)d0, fx = left;
        int n = w;
        do {
            unsigned c = s[fx >> 8], k, u;
            fx += step;
            if (rgba) c = swap_rb(c);
            if (c > mixed) {
                *d = c;
                continue;
            }
            k = c >> 24;
            if (a != 255) k = k * a >> 8;
            if (!k) continue;
            if ((u = *d) >= SOLID && !premul) {
                *d = over(u, c, k);
            } else {
                unsigned one = c; /* its own, so c stays in a register */
                blend_pixel_bgra8888(d, &one, a, premul);
            }
        } while (++d, --n);
    }
    bitmap_unlock_buffer(src), bitmap_unlock_buffer(dst);
    return 0;
stock:
    return (rgba ? stock_blend_rgba_trampoline : stock_blend_bgra_trampoline)(dst, src, dr, sr,
                                                                              alpha);
}
