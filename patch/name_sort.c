/* The library's name comparators, hooked at entry (HOOKS' library_name_cmp*). Keep stock's non-CJK
 * order (including numeric names and leading articles). A CJK-leading name sorts after those
 * names; two CJK names compare their UTF-8 bytes, which have Unicode code-point order (RFC 3629).
 * The rule needs no pinyin conversion, locale tables or per-comparison allocation.
 * ponytail: a name led by CJK punctuation or brackets stays in stock's place, folders keep stock's
 * own comparators, and Han names lose pinyin order (docs/internals.md#sorting). With a Chinese
 * language pack the comparators leave every pair to stock's order, pinyin and all. The pack's flag
 * is read as it stands, 0 (the rule on) before the first text is asked for; the first is asked for
 * when Home is built, and lists open from Home. A language pick reboots, so it holds for a boot. */
#include "navigation.h"

/* What stock's toolsTrimLeft trims: tab, LF, CR and space. */
static inline __attribute__((always_inline)) const char *trimmed(const char *s) {
    if (!s) return "";
    while (*s == ' ' || *s == '\t' || *s == '\n' || *s == '\r') ++s;
    return s;
}

/* SORT_TRIMS and Cover Flow pass writable copies. Skip blanks and the article
 * together so a name moves at most once. */
void ringnav_sort_key(char *s) {
    const char *key = trimmed(s);
    key += article(key);
    if (key != s) memmove(s, key, strlen(key) + 1);
}

/* The first CJK block below starts at U+1100, so only three- and four-byte sequences qualify. */
static unsigned sort_initial(const char *s) {
    const unsigned char *p = (const unsigned char *)s;
    unsigned c = *p++;
    if (c < 0xe0 || c > 0xf4) return 0;
    unsigned n = c < 0xf0 ? 2 : 3;
    unsigned min = n == 2 ? 0x800 : 0x10000;
    c &= (1u << (6 - n)) - 1;
    while (n--) {
        if ((*p & 0xc0) != 0x80) return 0;
        c = (c << 6) | (*p++ & 0x3f);
    }
    return c >= min && c <= 0x10ffff && !(c >= 0xd800 && c <= 0xdfff) ? c : 0;
}

/* Han, kana, Bopomofo and Hangul blocks, including supplementary ideographs and halfwidth
 * kana. The script of the first character is all we know; a Romanized name stays in A-Z. */
static int sort_cjk_initial(const char *s) {
    unsigned c = sort_initial(s);
    return (c >= 0x1100 && c <= 0x11ff) || (c >= 0x2e80 && c <= 0x2fdf) || c == 0x3005 ||
           c == 0x3007 || (c >= 0x3031 && c <= 0x3035) || (c >= 0x3040 && c <= 0x318f) ||
           (c >= 0x31a0 && c <= 0x31bf) || (c >= 0x31f0 && c <= 0x31ff) ||
           (c >= 0x3400 && c <= 0x4dbf) || (c >= 0x4e00 && c <= 0x9fff) ||
           (c >= 0xa960 && c <= 0xa97f) || (c >= 0xac00 && c <= 0xd7ff) ||
           (c >= 0xf900 && c <= 0xfaff) || (c >= 0xff66 && c <= 0xffdc) ||
           (c >= 0x1aff0 && c <= 0x1b16f) || (c >= 0x20000 && c <= 0x2fa1f) ||
           (c >= 0x30000 && c <= 0x3347f);
}

extern void stock_name_cmp_pinyin_trampoline(void *, void *, unsigned *),
    stock_name_cmp_trampoline(void *, void *, unsigned *);

/* A pair is answered here from each name's first NEAR bytes at most: stock compares 1 KB copies,
 * which a name's blanks, its article, these and a number's ten digits all fit in. */
#define NEAR 960
#define DIGIT(c) ((unsigned)(c) - '0' < 10)

/* Where a name sorts by its first byte, in stock's Chinese order (0x5d0808) and its Japanese one
 * (0x5d1120): the byte's range, then that range's place, lowest first. Two names of one place go
 * by strcasecmp, but for BY_STOCK, which reads them through its pinyin or kana tables (the Chinese
 * order sorts letters and Chinese characters as one place), and AS_IS, which the Japanese order
 * leaves as they are: two names that start with a digit. Stock's Chinese order puts a letter and
 * another byte above 0x7e in order by strcasecmp, which in the C locale, the Q2's only one, answers
 * as these places do. */
enum { BY_STOCK = 1, AS_IS = 2 };
#define PLACE(n, how) ((n) << 2 | (how))
/* Index by unsigned byte, then order. Keep the two ranks for each range together. */
static const unsigned char places[256][2] = {
    [0 ... '/'] = { PLACE(9, 0), PLACE(8, 0) },
    ['0' ... '9'] = { PLACE(0, 0), PLACE(4, AS_IS) },
    [':' ... '@'] = { PLACE(8, 0), PLACE(7, 0) },
    ['A' ... 'Z'] = { PLACE(1, 0), PLACE(0, 0) },
    ['[' ... '`'] = { PLACE(7, 0), PLACE(6, 0) },
    ['a' ... 'z'] = { PLACE(1, 0), PLACE(0, 0) },
    ['{' ... '~'] = { PLACE(6, 0), PLACE(5, 0) },
    [0x7f ... 0xdf] = { PLACE(2, 0), PLACE(3, 0) },
    [0xe0] = { PLACE(5, 0), PLACE(10, 0) }, /* Thai */
    [0xe1 ... 0xe2] = { PLACE(2, 0), PLACE(3, 0) },
    [0xe3] = { PLACE(3, 0), PLACE(1, BY_STOCK) },                 /* kana */
    [0xe4 ... 0xe9] = { PLACE(1, BY_STOCK), PLACE(2, BY_STOCK) }, /* Chinese */
    [0xea ... 0xec] = { PLACE(4, 0), PLACE(9, 0) },               /* Korean */
    [0xed ... 0xff] = { PLACE(2, 0), PLACE(3, 0) },
};

/* Both orders use the same trimmed title past its article. A blank title falls back to
 * the file name, as is for stock and trimmed for the CJK check. Stock's body still decides a
 * missing title or one with more than 23 leading blanks if the CJK check leaves it to stock. */
static const unsigned char *name_key(void *row, const char **initial) {
    const char *s = P(row, REC_TITLE), *t = s, *file = 0;
    int valid = 1;
    if (!s || (unsigned char)*s <= ' ') {
        t = trimmed(s);
        valid = s && t - s <= 23;
        if (!*t) {
            file = P(row, REC_NAME);
            t = trimmed(file);
            valid = valid && file;
        }
    }
    *initial = t + article(t);
    return valid ? (const unsigned char *)(file ? file : *initial) : 0;
}

/* Stock passes the first ten digits to the Q2's 32-bit atoi. Only a tenth
 * digit can overflow, so check for saturation once. */
static unsigned name_number(const unsigned char *s) {
    const unsigned limit = 0x7fffffff;
    unsigned v = s[0] - '0'; /* numbers_at checked the first digit */
    for (unsigned i = 1; i < 9; ++i) {
        unsigned digit = s[i] - '0';
        if (digit >= 10) return v;
        v = v * 10 + digit;
    }
    unsigned last = s[9] - '0';
    if (last >= 10) return v;
    if (v > limit / 10 || (v == limit / 10 && last > limit % 10)) return limit;
    return v * 10 + last;
}

/* A number matters only after identical, nonempty text. Stop at the first
 * difference or digit, even when the rest of both names is long. */
static inline __attribute__((always_inline)) unsigned
name_prefix(const unsigned char *a, const unsigned char *b, unsigned limit) {
    static const unsigned char end[256] = { [0] = 1, ['0' ... '9'] = 1 };
    unsigned i = 0;
#pragma GCC unroll 2
    while (i < limit && a[i] == b[i] && !end[a[i]]) ++i;
    return i;
}
static inline __attribute__((always_inline)) int
numbers_at(const unsigned char *a, const unsigned char *b, unsigned i, unsigned *pair) {
    if (!i || !DIGIT(a[i]) || !DIGIT(b[i])) return 0;
    pair[0] = name_number(a + i);
    pair[1] = name_number(b + i);
    return 1;
}

/* The folder and file name orders only read their keys. Borrow the record's
 * string unless V1.39's 1 KB buffer would have truncated it. */
const char *ringnav_sort_file(char *buf, const char *name) {
    if (!name) return "(null)";
    if (strlen(name) < 1024) return name;
    memcpy(buf, name, 1023);
    buf[1023] = 0;
    return buf;
}

/* Titles need writable copies for the trim, and the CUE walk keeps the
 * name after erasing the row. Both use snprintf only for "%s". */
void ringnav_sort_copy(char *dst, unsigned size, const char *format, const char *name) {
    if (!size) return;
    if (!name) name = "(null)";
    unsigned n = strlen(name);
    if (n >= size) n = size - 1;
    memcpy(dst, name, n);
    dst[n] = 0;
}

/* V1.39's six comparators pass their NUL-terminated keys and reuse
 * the digit buffer for the two integers. Stock still breaks a numeric tie. */
int ringnav_sort_numbers(const unsigned char *a, const unsigned char *b, unsigned *pair) {
    return numbers_at(a, b, name_prefix(a, b, 1023), pair);
}

/* Keep the two entries' frames small under stock's 5,832-byte one when handing
 * a pair to stock's body. */
enum { JAPANESE = 1, CJK_LAST = 2 };
__attribute__((noinline)) static void name_less(void *ra, void *rb, unsigned *less, int order) {
    const char *x, *y;
    const unsigned char *a = name_key(ra, &x), *b = name_key(rb, &y);
    if ((order & CJK_LAST) && ((unsigned char)*x >= 0xe0 || (unsigned char)*y >= 0xe0)) {
        int cx = sort_cjk_initial(x), cy = sort_cjk_initial(y);
        if (cx || cy) {
            *less = cx != cy ? cx < cy : strcmp(x, y) < 0;
            return;
        }
    }
    int jp = order & JAPANESE;
    unsigned ta = (unsigned)I(ra, REC_TYPE), tb = (unsigned)I(rb, REC_TYPE);
    if ((ta == 4 && tb == 8) || (ta == 8 && tb == 4)) { /* record types 4 and 8: 4 first */
        *less = ta == 4;
        return;
    }
    if (!a || !b) goto stock;
    /* Two Chinese names (0xe4 to 0xe9), or in the Japanese order two kana ones (0xe3),
     * are stock's to answer whatever follows. Stock tests the original titles here. */
    unsigned ca = *(unsigned char *)P(ra, REC_TITLE) - 0xe3u;
    unsigned cb = *(unsigned char *)P(rb, REC_TITLE) - 0xe3u;
    if (ca < 7 && cb < 7 && (jp ? !ca == !cb : ca && cb)) goto stock;
    unsigned i = name_prefix(a, b, NEAR), pair[2];
    if (i == NEAR) goto stock;
    if (numbers_at(a, b, i, pair)) {
        if (pair[0] != pair[1]) {
            *less = pair[0] < pair[1];
            return;
        }
    } else if (!i || a[0] >= 0x80) {
        /* A shared non-digit ASCII initial always has the same rank and no special tie rule. */
        unsigned pa = places[a[0]][jp], pb = places[b[0]][jp];
        if ((pa ^ pb) >> 2) {
            *less = pa < pb;
            return;
        }
        if ((pa | pb) & BY_STOCK) goto stock;
        if (pa & AS_IS) {
            *less = 0;
            return;
        }
    }
    /* strcasecmp(a, b) < 0, from where the names first differ */
    for (const int *lower = *__ctype_tolower_loc(); i < NEAR; ++i) {
        int left = lower[a[i]], right = lower[b[i]];
        if (left != right || !a[i]) {
            *less = left < right;
            return;
        }
    }
stock:
    (jp ? stock_name_cmp_trampoline : stock_name_cmp_pinyin_trampoline)(ra, rb, less);
}

/* libcstl's bool_t is size_t, a 32-bit word on the Q2. Both stock comparators have this ABI. */
void ringnav_name_cmp_pinyin(void *a, void *b, unsigned *out) {
    name_less(a, b, out, language_zh() ? 0 : CJK_LAST);
}
void ringnav_name_cmp(void *a, void *b, unsigned *out) {
    name_less(a, b, out, JAPANESE | (language_zh() ? 0 : CJK_LAST));
}
