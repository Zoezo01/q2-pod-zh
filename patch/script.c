/* Per-script display: which face draws which characters, what happens where a face lacks them,
 * and the per-character rules other files ask about (peq.h's script.c heading: script_cjk,
 * script_upper). The build's half is tools/build.py's font block: the faces' ranges, and the
 * letters stock's font gains. Not here: sorting, letter groups, lyric search folding and the UI's
 * own language (docs/internals.md#themes, Scripts). */
#include "navigation.h"

#define WEIGHT_PROP "_q2_bold_fallback"

/* Retain a theme's bold intent when its selected face falls back to stock's full Unicode font.
 * Shared by Cover Flow captions, its track panel, themed rows and Now Playing titles. */
void font_weight_mark(widget_t *w, int bold) {
    bold = bold != 0;
    if (w && widget_get_prop_int(w, WEIGHT_PROP, 0) != bold)
        widget_set_prop_int(w, WEIGHT_PROP, bold);
}

/* The existing border hook runs after native self painting. Repeat only marked labels' own
 * foreground one pixel right, keeping their native shaping, marquee, clip and style. Calling
 * the vtable self painter does not dispatch paint events or re-enter border painting. */
void font_weight_paint(widget_t *w, canvas_t *canvas) {
    if (!w || !canvas || !widget_get_prop_int(w, WEIGHT_PROP, 0)) return;
    const unsigned *text = widget_get_text(w);
    if (!text || !*text) return;
    canvas_translate(canvas, 1, 0);
    widget_vtable_on_paint_self(w, canvas);
    canvas_translate(canvas, -1, 0); /* restore even when the native painter returns an error */
}

static const unsigned short bold_ranges[] = BOLD_RANGES,
                            classic_light_ranges[] = CLASSIC_LIGHT_RANGES,
                            glyph_ranges[] = GLYPH_FALLBACK_RANGES;

/* 1 iff c is in one of r's k / 2 first-last pairs. */
static int in_ranges(unsigned c, const unsigned short *r, unsigned k) {
    unsigned i = 0;
    while (i < k && (c < r[i] || c > r[i + 1])) i += 2;
    return i < k;
}

/* 1 iff every character of c (n < 0: up to the NUL; NULL has none) is in face's cmap. */
static int face_has(int face, const unsigned *c, int n) {
    const unsigned short *r = face == FONT_CLASSIC_LIGHT ? classic_light_ranges : bold_ranges;
    unsigned k = face == FONT_CLASSIC_LIGHT
                     ? sizeof classic_light_ranges / sizeof *classic_light_ranges
                     : sizeof bold_ranges / sizeof *bold_ranges;
    if (face == FONT_DEFAULT) return 1;
    if (!c) return 0;
    for (; n < 0 ? *c : n; ++c, --n)
        if (!in_ranges(*c, r, k)) return 0;
    return 1;
}

/* A language pack's font draws the right-to-left scripts, which no face here has (build.py checks
 * stock's maps none), and the shaped Tamil and Devanagari syllables. ringnav_font_glyph answers the
 * zero-width controls itself. language.c copies it to the Q2; it is read at the first such
 * character drawn or measured, the UI thread's. Without it they stay as before: stock's
 * blank .notdef. */
#define GLYPH_FONT PEQ_ROOT "/mnt/data/q2-font.ttf"
#define GLYPH_FONT_BYTES (4u << 20)
/* The shaped Devanagari syllables' codes (devanagari_cluster), past GLYPH_FALLBACK's 16 bits */
#define DEVA_GLYPH 0xf0000
#define DEVA_GLYPH_COUNT 0x4000
static struct {
    int tried;
    font_t *font;
    void *bytes; /* stb reads them as long as the font lives: for good */
} gf;

#define BE16(p) ((unsigned)(p)[0] << 8 | (p)[1])
#define BE32(p) ((unsigned)(p)[0] << 24 | (p)[1] << 16 | (p)[2] << 8 | (p)[3])
/* 1 iff the h bytes at b are an sfnt header of version 0x10000 or true and its whole directory,
 * every table inside a file of n bytes: sfnt_whole's first checks, which language.c makes on a card
 * file's header before it copies the file. */
int sfnt_head(const unsigned char *b, unsigned h, unsigned n) {
    unsigned v, t, i;
    if (h < 12) return 0;
    v = BE32(b);
    if (v != 0x10000 && v != 0x74727565) return 0;
    t = BE16(b + 4);
    if (12 + 16 * t > h) return 0;
    for (i = 0; i < t; ++i) {
        const unsigned char *r = b + 12 + 16 * i;
        unsigned off = BE32(r + 8), len = BE32(r + 12);
        if (len > n || off > n - len) return 0;
    }
    return 1;
}

/* 1 iff the n bytes are a font stb can open without reading outside them: sfnt version 0x10000 or
 * true, a directory that fits, every table inside the file, and what stb's init reads there: cmap,
 * head, hhea, hmtx, loca and glyf present (the first record of a tag counts; offset 0 is "none" to
 * stb), head 54 bytes, hhea 36 and its line 256 units or more, maxp 6 when present, cmap room for
 * its record count. A font with no
 * glyf takes stb's CFF path, which is bound by 512 MB, not the table: so OTTO and CFF fonts are
 * refused outright, as is 'ttcf' (its first font's directory is not at 0, and is not walked here).
 * ponytail: stops a cut or short file and everything init reads; a file made to deceive can still
 * fault at draw time, where stb follows offsets and counts inside the cmap subtables, hmtx, kern,
 * GPOS, loca and glyf. A walk of each table stb reads would lift it. */
int sfnt_whole(const unsigned char *b, unsigned n) {
    static const struct {
        char tag[5];
        unsigned min;
    } need[] = { { "cmap", 4 }, { "head", 54 }, { "hhea", 36 }, { "hmtx", 0 },
                 { "loca", 0 }, { "glyf", 0 },  { "maxp", 6 } };
    unsigned t, i, k;
    if (!sfnt_head(b, n, n)) return 0;
    t = BE16(b + 4);
    for (k = 0; k < sizeof need / sizeof *need; ++k) {
        const unsigned char *r = b + 12;
        for (i = 0; i < t && memcmp(r, need[k].tag, 4); ++i) r += 16;
        if (i == t || !BE32(r + 8)) {
            if (k < 6) return 0; /* maxp may be absent */
            continue;
        }
        if (BE32(r + 12) < need[k].min) return 0;
        if (k == 0 && BE32(r + 12) < 4 + 8u * BE16(b + BE32(r + 8) + 2)) return 0;
        /* stb sizes a glyph's bitmap by px over the line, hhea's ascent less descent: 256 units
         * or more keep each side inside 16 bits at every size the Q2 asks */
        if (k == 2 && (short)BE16(b + BE32(r + 8) + 4) - (short)BE16(b + BE32(r + 8) + 6) < 256)
            return 0;
    }
    return 1;
}

/* 1 iff font (font_t's name heads it) is a face the build cut to a few scripts and lacks chr: a
 * painter or a label that names bold or classic-light outright, not through script_face (Classic's
 * search tabs, the slider's caption, flat titles), shows a translation's letters in stock's face
 * rather than blanks. */
static int subset_lacks(const font_t *font, unsigned chr) {
    const char *name = (const char *)font;
    return !face_has(!strcmp(name, "bold")            ? FONT_BOLD
                     : !strcmp(name, "classic-light") ? FONT_CLASSIC_LIGHT
                                                      : FONT_DEFAULT,
                     &chr, 1);
}

/* AWTK's glyph_t (16 bytes, glyph_clone's copy): the ink's box from the pen, y its top from the
 * baseline (up is negative); canvas_draw_text moves the pen by advance. */
typedef struct {
    short x, y;
    unsigned short w, h, advance;
    unsigned char format, pitch;
    const void *data;
} glyph_t;

/* A combining mark (U+0300-U+036F), as a Mac stores é or й in a file name, has no advance, and
 * stb_truetype reads no GPOS: each face drew it where its outline sits, bold.ttf's centred on the
 * pen (half over the next letter), stock's a fixed 0.28 em back, all at a lowercase letter's
 * height, into a capital (#542). canvas_draw_text and canvas_measure_text ask for a line's glyphs
 * in order, so the glyph before a mark is its letter: the mark is centred over that letter's ink
 * and, a mark above that would run into it, lifted to sit size/16 (each face's own Й and Ё gap)
 * over its top; a second mark stacks over the first. ponytail: the horn (U+031B) keeps its face's
 * place; the UI thread's lines only, as a second thread drawing text could hand a mark another
 * line's letter. */
static struct {
    const font_t *font;
    unsigned size;
    glyph_t g;
} mark_base;

static void mark_place(const font_t *font, unsigned chr, unsigned size, glyph_t *g) {
    glyph_t *b = &mark_base.g;
    if (chr < 0x300 || chr > 0x36f) {
        mark_base.font = font, mark_base.size = size, *b = *g;
        return;
    }
    if (chr == 0x31b || mark_base.font != font || mark_base.size != size) return;
    g->x = (short)(b->x + (b->w - g->w) / 2 - b->advance);
    if (g->y + g->h > 0) return; /* a mark below: centred alone */
    if (g->y + g->h > b->y) g->y = (short)(b->y - ((int)size + 8) / 16 - g->h);
    b->y = g->y;
}

static font_t *pack_font(void) {
    if (!gf.tried) {
        unsigned n = 0;
        gf.tried = 1;
        gf.bytes = read_all(GLYPH_FONT, GLYPH_FONT_BYTES, &n);
        if (gf.bytes && !sfnt_whole(gf.bytes, n)) {
            free(gf.bytes), gf.bytes = 0;
            unlink(GLYPH_FONT);
        }
        gf.font = gf.bytes ? font_stb_create("q2-font", gf.bytes) : (font_t *)0;
    }
    return gf.font;
}

/* The CJK characters default.ttf doesn't keep (build.py CJK_KEEP), as a bitmap: bit c - 0x1100 for
 * U+1100-U+FAFF, LSB first, 1 where the cut lacks the character, in pages of 256 characters, each
 * distinct page once in CJK_DROPPED and CJK_PAGES naming each page's. Nothing at U+10000 and up is
 * kept, so the blocks there are one range. Constant time: every glyph drawn or measured asks. */
static const unsigned char cjk_dropped_bits[][32] = CJK_DROPPED, cjk_pages[] = CJK_PAGES;
static int cjk_dropped(unsigned c) {
    if (c >= 0x10000) return c >= 0x20000 && c <= 0x3ffff;
    unsigned d = c - 0x1100; /* below U+1100 it wraps past the bitmap */
    return d < sizeof cjk_pages * 256 &&
           ((cjk_dropped_bits[cjk_pages[d >> 8]][d >> 3 & 31] >> (d & 7)) & 1);
}

/* Try the user's CJK font first. Only the fallback belongs to language.c and its pack. The face
 * is mapped read-only, so its pages are file-backed and cost no heap, and read at the first such
 * character the default face lacks, then, while there is none, at the first after each copy
 * language.c puts in place (cjk_gen). Mapped, it stays mapped for the run, as stb keeps the bytes
 * it reads. */
#define CJK_CUSTOM PEQ_ROOT "/mnt/data/q2-cjk-custom.ttf"
#define CJK_FONT PEQ_ROOT "/mnt/data/q2-cjk.ttf"
/* path mapped read-only (MAP_PRIVATE), its size in *n; 0 when it can't be opened or mapped, or is
 * empty or past max bytes. The size is the open file's, so a copy renamed over path meanwhile
 * can't leave a map longer than its file. The mapping outlives the descriptor, closed here. */
static void *map_font(const char *path, unsigned max, unsigned *n) {
    void *f = fopen(path, "rb"); /* demo has no lseek: the stream's size is the open file's too */
    long size = f && !fseek(f, 0, 2) ? ftell(f) : -1;
    void *p = 0;
    if (size > 0 && size <= (long)max &&
        (p = mmap(0, (unsigned)size, 1, 2, fileno(f), 0)) != (void *)-1)
        *n = (unsigned)size;
    else
        p = 0;
    if (f) fclose(f);
    return p;
}

/* 1 iff path maps and is a font sfnt_whole takes: language.c checks the copy before it takes the
 * name. */
int sfnt_file(const char *path) {
    unsigned n = 0;
    void *p = map_font(path, CJK_FONT_BYTES, &n);
    int ok = p && sfnt_whole(p, n);
    if (p) munmap(p, n);
    return ok;
}

/* The face stb makes, named name, of path mapped (map_font, max bytes at most) when sfnt_whole
 * takes it; else 0, unmapped (sfnt_whole's refusal, or no memory for stb's face). Mapped, it stays
 * mapped for the run: stb keeps the bytes. */
font_t *face_file(const char *path, const char *name, unsigned max) {
    unsigned n = 0;
    void *p = map_font(path, max, &n);
    font_t *f = p && sfnt_whole(p, n) ? font_stb_create(name, p) : 0;
    if (p && !f) munmap(p, n); /* refused by sfnt_whole, or no memory for stb's face */
    return f;
}

volatile unsigned cjk_gen;
/* ponytail: not synchronised, as pack_font isn't: a second thread drawing text can at worst map
 * the file twice or draw one glyph blank. */
static font_t *cjk_font(void) {
    static struct {
        unsigned tried; /* cjk_gen + 1 at the last read */
        font_t *font;
    } cjk;
    unsigned gen = cjk_gen + 1; /* before the map: a copy put in place meanwhile is read again */
    if (!cjk.font && cjk.tried != gen) {
        cjk.tried = gen;
        cjk.font = face_file(CJK_CUSTOM, "q2-cjk-custom", CJK_FONT_BYTES);
        if (!cjk.font) cjk.font = face_file(CJK_FONT, "q2-cjk", CJK_FONT_BYTES);
    }
    return cjk.font;
}

/* Tamil and Devanagari lyrics (lyrics.c ly_shape): stb_truetype draws a code point a glyph and
 * reads no GSUB or GPOS, so a language pack's font carries each syllable shaped, one glyph at a
 * private-use code, and these give a syllable's code and how many characters it takes (*used, 1 at
 * least); a character with no glyph is its own code. docs/internals.md#tamil-and-hindi-lyrics has
 * the codes and the table. */

/* 1 when the pack's font has the Tamil glyphs: its U+E7FF inks with no advance, where an older
 * font's missing glyph advances. Asked once, as the font is read once. */
int tamil_font_ready(void) {
    static int ready = -1;
    if (ready < 0) {
        font_t *font = pack_font();
        int (*get)(font_t *, unsigned, unsigned, void *) =
            font ? P(font, FONT_GET_GLYPH) : (void *)0;
        glyph_t mark = { 0 };
        ready = get && !get(font, 0xe7ff, 32, &mark) && mark.w && mark.h && !mark.advance;
    }
    return ready;
}

/* A dependent vowel or the pulli after a consonant: its place in the consonant's 16 (1-12), split
 * vowels (ொ ோ ௌ as two signs) as their single sign; 0 and *used 0 for none. */
static unsigned tamil_suffix(const unsigned *s, unsigned n, unsigned *used) {
    *used = 0;
    if (!n) return 0;
    unsigned c = s[0];
    if (n > 1) {
        if ((c == 0xbc6 || c == 0xbc7) && s[1] == 0xbbe) {
            *used = 2;
            return c == 0xbc6 ? 9 : 10;
        }
        if (c == 0xbc6 && s[1] == 0xbd7) {
            *used = 2;
            return 11;
        }
    }
    *used = 1;
    if (c >= 0xbbe && c <= 0xbc2) return c - 0xbbd;
    if (c >= 0xbc6 && c <= 0xbc8) return c - 0xbc0;
    if (c >= 0xbca && c <= 0xbcd) return c - 0xbc1;
    *used = 0;
    return 0;
}

/* A Tamil character at U+E800 + 16 * its place in the block, a consonant's vowels and pulli in the
 * 15 after it; க்ஷ and its vowels from U+E7E0, ஸ்ரீ U+E7F0, ஶ்ரீ U+E7F1. Outside the block, s[0]. */
unsigned tamil_cluster(const unsigned *s, unsigned n, unsigned *used) {
    unsigned c = s[0], suffix = 0;
    *used = 1;
    if (c < 0xb80 || c > 0xbff) return c;
    if (c == 0xb92 && n > 1 && s[1] == 0xbd7) c = 0xb94, *used = 2;
    if (n >= 4 && (c == 0xbb6 || c == 0xbb8) && s[1] == 0xbcd && s[2] == 0xbb0 && s[3] == 0xbc0) {
        *used = 4;
        return c == 0xbb8 ? 0xe7f0 : 0xe7f1;
    }
    unsigned code = 0xe800 + (c - 0xb80) * 16;
    if (c == 0xb95 && n >= 3 && s[1] == 0xbcd && s[2] == 0xbb7) code = 0xe7e0, *used = 3;
    if (c >= 0xb95 && c <= 0xbb9) code += tamil_suffix(s + *used, n - *used, &suffix);
    *used += suffix;
    return code;
}

/* The pack font's q2DV table, v1, big-endian words: 1, the count, count + 1 offsets of the keys
 * (from 0, rising, a key 1-DEVA_KEY_MAX bytes), count glyph indices (each DEVA_GLYPH + it), then
 * the keys, sorted bytewise: each character less U+0900, ZWNJ and ZWJ 128 and 129, decomposed
 * (NFD). */
#define DEVA_KEY_MAX 12
static struct {
    int tried;
    unsigned count;
    const unsigned char *map; /* the offsets; the indices and keys after them */
} dv;

/* dv the table's when the whole of it checks; else none (count 0). */
void devanagari_map(const unsigned char *table, unsigned size) {
    dv.count = 0;
    if (size < 6 || BE16(table) != 1) return;
    unsigned count = BE16(table + 2), header = 6 + 4 * count, end = 0;
    if (header > size || BE16(table + 4)) return;
    for (unsigned i = 0; i < count; ++i) {
        unsigned next = BE16(table + 6 + 2 * i);
        if (next <= end || next - end > DEVA_KEY_MAX || next > size - header ||
            BE16(table + 6 + 2 * (count + i)) >= DEVA_GLYPH_COUNT)
            return;
        end = next;
    }
    dv.map = table + 4;
    dv.count = count;
}

/* The pack font's q2DV table, at the first Devanagari (sfnt_whole checked its directory). */
static void dv_load(void) {
    dv.tried = 1;
    if (!pack_font()) return;
    const unsigned char *b = gf.bytes;
    for (unsigned i = 0, t = BE16(b + 4); i < t; ++i)
        if (!memcmp(b + 12 + 16 * i, "q2DV", 4)) {
            devanagari_map(b + BE32(b + 12 + 16 * i + 8), BE32(b + 12 + 16 * i + 12));
            return;
        }
}

/* The glyph of key's n bytes, 0 for none. */
static unsigned dv_find(const unsigned char *key, unsigned n) {
    const unsigned char *codes = dv.map + 2 * (dv.count + 1), *data = codes + 2 * dv.count;
    unsigned lo = 0, hi = dv.count;
    while (lo < hi) {
        unsigned i = lo + (hi - lo) / 2, start = BE16(dv.map + 2 * i),
                 len = BE16(dv.map + 2 * (i + 1)) - start;
        int order = memcmp(key, data + start, n < len ? n : len);
        if (!order) order = (int)n - (int)len;
        if (!order) return DEVA_GLYPH + BE16(codes + 2 * i);
        if (order < 0)
            hi = i;
        else
            lo = i + 1;
    }
    return 0;
}

/* A nukta letter's consonant (its key is that and the nukta, as NFD), 0 for another character. */
static unsigned nukta_base(unsigned c) {
    static const unsigned char bases[] = { 0x15, 0x16, 0x17, 0x1c, 0x21, 0x22, 0x2b, 0x2f };
    if (c >= 0x58 && c <= 0x5f) return bases[c - 0x58];
    if (c == 0x29 || c == 0x31 || c == 0x34) return c - 1;
    return 0;
}

/* The longest key at text in dv: a syllable's characters go on past a halant, a sign (nukta,
 * vowel, halant, candrabindu, anusvara, visarga) or a ZWNJ/ZWJ (which ends it), DEVA_KEY_MAX bytes
 * at most, and a match never ends inside a nukta letter. Without one, text[0]. */
unsigned devanagari_cluster(const unsigned *text, unsigned n, unsigned *used) {
    unsigned char key[DEVA_KEY_MAX], ends[DEVA_KEY_MAX];
    *used = 1;
    if (!dv.tried) dv_load();
    if (!dv.count) return text[0];
    unsigned k = 0;
    for (unsigned i = 0; i < n && k < DEVA_KEY_MAX; ++i) {
        unsigned c = text[i] - 0x900;
        if (c >= 128) {
            if (text[i] != 0x200c && text[i] != 0x200d) break;
            c = 128 + (text[i] - 0x200c);
        }
        unsigned base = nukta_base(c);
        if (base) {
            if (k + 1 == DEVA_KEY_MAX) break;
            key[k] = (unsigned char)base;
            ends[k++] = 0;
            c = 0x3c;
        }
        key[k] = (unsigned char)c;
        ends[k++] = (unsigned char)(i + 1);
        if (c >= 128) break;
        if (i + 1 >= n || c == 0x4d) continue;
        unsigned next = text[i + 1];
        if (next != 0x93c && !(next >= 0x93e && next <= 0x94d) && !(next >= 0x900 && next <= 0x903))
            break;
    }
    for (; k; --k) {
        unsigned glyph = ends[k - 1] ? dv_find(key, k) : 0;
        if (glyph) {
            *used = ends[k - 1];
            return glyph;
        }
    }
    return text[0];
}

/* 1 for the zero-width controls GLYPH_FALLBACK lists: the Arabic letter mark, ZWSP to RLM, the
 * isolates and U+FEFF, FriBidi's lam-alef filler. stb's get_glyph answers RET_NOT_FOUND for a glyph
 * with no ink but a space's, so the pack's empty glyph for one counted as missing and moved the pen
 * on: a gap in every لا. */
static int zero_width(unsigned c) {
    return c == 0x61c || (c >= 0x200b && c <= 0x200f) || (c >= 0x2066 && c <= 0x2069) ||
           c == 0xfeff;
}

/* font_get_glyph, which the build jumps here from (a leaf: FONT_GLYPH_LEAF), the whole of it: the
 * font's get_glyph, the pack's font's for a character it is for, a picked theme's face's for one
 * it has (picked_face), stock's default.ttf's for one a subset face lacks, the pack's cjk.ttf for a
 * CJK character default.ttf lacks (cjk_dropped), a combining mark placed over its letter
 * (mark_place). A zero-width control is found, with no ink, as stb answers a space, but with no
 * advance, whatever the font (zero_width). Bad params (0x10) as stock's for no font, no get_glyph
 * or no glyph. */
int ringnav_font_glyph(font_t *font, unsigned chr, unsigned size, void *glyph) {
    const font_t *asked = font;
    font_t *own;
    if (font && glyph && zero_width(chr)) {
        *(glyph_t *)glyph = (glyph_t){ 0 };
        return 0;
    }
    if (chr - DEVA_GLYPH < DEVA_GLYPH_COUNT ||
        in_ranges(chr, glyph_ranges, sizeof glyph_ranges / sizeof *glyph_ranges)) {
        font_t *pack = pack_font();
        if (pack) font = pack;
    } else if ((own = picked_face(font, chr))) {
        font = own;
    } else if (font && subset_lacks(font, chr)) {
        font_t *stock = font_manager_get_font(font_manager(), "default", size);
        if (stock) font = stock;
    }
    if (font && !strcmp((const char *)font, "default") && cjk_dropped(chr)) {
        font_t *cjk = cjk_font(); /* no pack, no file: stock's blank, as before */
        if (cjk) font = cjk;
    }
    int (*get)(font_t *, unsigned, unsigned, void *) = font ? P(font, FONT_GET_GLYPH) : (void *)0;
    int r = get && glyph ? get(font, chr, size, glyph) : 0x10;
    if (!r)
        mark_place(asked, chr, size, glyph);
    else
        mark_base.font = 0; /* the pen moves 4 px past a missing glyph: no letter for a mark */
    return r;
}

/* bold.ttf or stock's default.ttf standing in for classic-light.ttf: that much of the px gives the
 * same capitals, their cap heights' ratio (test_ipod; stock's face, cap 183 of 299, comes to 83
 * too), so a CJK name sits a little over the capitals beside it, not a third. Only the fallback
 * takes it: Classic's bold stays at its px. */
#define FACE_FALLBACK_PCT 83

/* The FONT_* to draw s (n as face_has) in for a theme's face: face where it has every character,
 * else bold where it does (classic-light's fallback, at FACE_FALLBACK_PCT of *px unless px is 0),
 * else stock's, which has CJK. bold.ttf falling to stock's keeps its px. */
int script_face(int face, const unsigned *s, int n, int *px) {
    if (face_has(face, s, n)) return face;
    if (face != FONT_CLASSIC_LIGHT) return FONT_DEFAULT; /* CJK */
    if (px) *px = (*px * FACE_FALLBACK_PCT + 50) / 100;
    return face_has(FONT_BOLD, s, n) ? FONT_BOLD : FONT_DEFAULT; /* Cyrillic: still bold */
}

/* Canvas text in the theme's face where it has the characters, else bold.ttf where it has them
 * (still bold), else the system font, either at the fallback's px (draw_centred). A theme without
 * a face of its own draws the system font, as before. */
const char *theme_face(const unsigned *s, int n, int *px) {
    if (theme()->font[ROLE_TITLE] != FONT_CLASSIC_LIGHT) return (const char *)0;
    int face = script_face(FONT_CLASSIC_LIGHT, s, n, px);
    return face == FONT_CLASSIC_LIGHT ? "classic-light"
           : face == FONT_BOLD        ? "bold"
                                      : (const char *)0;
}

/* peq.h: c's capital, for Minimal's small capitals and a card theme's caps lines */
unsigned script_upper(unsigned c) {
    if ((c >= 'a' && c <= 'z') || (c >= 0xe0 && c <= 0xfe && c != 0xf7) ||
        (c >= 0x430 && c <= 0x44f))
        return c - 32;
    if (c >= 0x450 && c <= 0x45f) return c - 80; /* ѐ to џ */
    if (c == 0xff) return 0x178;                 /* ÿ */
    if (c == 0x131) return 'I';                  /* dotless ı */
    if ((c >= 0x100 && c <= 0x137) || (c >= 0x14a && c <= 0x177) || c == 0x1a1 ||
        (c >= 0x460 && c <= 0x481) || (c >= 0x48a && c <= 0x4bf) || (c >= 0x4d0 && c <= 0x52f) ||
        (c >= 0x1ea0 && c <= 0x1ef9))
        return c & ~1u; /* pairs, the capital even */
    if ((c >= 0x139 && c <= 0x148) || (c >= 0x179 && c <= 0x17e) || c == 0x1b0 ||
        (c >= 0x4c1 && c <= 0x4ce))
        return (c - 1) | 1; /* pairs, the capital odd */
    return c == 0x4cf ? 0x4c0 : c;
}
