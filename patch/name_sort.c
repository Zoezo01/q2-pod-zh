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
static const char *trimmed(const char *s) {
    if (!s) return "";
    while (*s == ' ' || *s == '\t' || *s == '\n' || *s == '\r') ++s;
    return s;
}

static unsigned sort_initial(const char *s) {
    const unsigned char *p = (const unsigned char *)s;
    unsigned c = *p++;
    if (c < 0x80) return c;
    if (c < 0xc2 || c > 0xf4) return 0;
    unsigned n = c < 0xe0 ? 1 : c < 0xf0 ? 2 : 3;
    unsigned min = n == 1 ? 0x80 : n == 2 ? 0x800 : 0x10000;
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
/* one past each range: below '0', digits, : to @, A to Z, [ to `, a to z, { to ~, 0x7f to 0xdf,
 * 0xe0 (Thai), 0xe1 and 0xe2, 0xe3 (kana), 0xe4-0xe9 (Chinese), 0xea-0xec (Korean), the rest */
static const unsigned char RANGE_END[] = { '0',  ':',  'A',  '[',  'a',  '{', 0x7f,
                                           0xe0, 0xe1, 0xe3, 0xe4, 0xea, 0xed };
static const unsigned char PLACES[2][sizeof RANGE_END + 1] = {
    { PLACE(9, 0), PLACE(0, 0), PLACE(8, 0), PLACE(1, 0), PLACE(7, 0), PLACE(1, 0), PLACE(6, 0),
      PLACE(2, 0), PLACE(5, 0), PLACE(2, 0), PLACE(3, 0), PLACE(1, BY_STOCK), PLACE(4, 0),
      PLACE(2, 0) },
    { PLACE(8, 0), PLACE(4, AS_IS), PLACE(7, 0), PLACE(0, 0), PLACE(6, 0), PLACE(0, 0), PLACE(5, 0),
      PLACE(3, 0), PLACE(10, 0), PLACE(3, 0), PLACE(1, BY_STOCK), PLACE(2, BY_STOCK), PLACE(9, 0),
      PLACE(3, 0) },
};
static unsigned place(unsigned c, int jp) {
    if ((c | 32) - 'a' < 26) return PLACES[jp][3]; /* A-Z and a-z have the same place */
    unsigned k = 0;
    while (k < sizeof RANGE_END && c >= RANGE_END[k]) ++k;
    return PLACES[jp][k];
}

/* Both orders use the same trimmed title past its article. A blank title falls back to
 * the file name, as is for stock and trimmed for the CJK check. Stock's body still decides a
 * missing title or one with more than 23 leading blanks if the CJK check leaves it to stock. */
static const unsigned char *name_key(void *row, const char **initial) {
    const char *s = P(row, REC_TITLE), *t = trimmed(s);
    int valid = s && t - s <= 23;
    if (*t) {
        *initial = t + article(t);
        return valid ? (const unsigned char *)*initial : 0;
    }
    const char *file = P(row, REC_NAME);
    t = trimmed(file);
    *initial = t + article(t);
    return valid ? (const unsigned char *)file : 0;
}

/* Stock passes the first ten digits to the Q2's 32-bit atoi, saturating at INT_MAX. */
static unsigned name_number(const unsigned char *s) {
    const unsigned limit = 0x7fffffff;
    unsigned v = 0;
    for (unsigned i = 0; i < 10 && DIGIT(s[i]); ++i) {
        unsigned digit = s[i] - '0';
        if (v > limit / 10 || (v == limit / 10 && digit > limit % 10)) return limit;
        v = v * 10 + digit;
    }
    return v;
}

/* Stock copies both names into cleared 1 KB buffers and looks for a number with a strlen for
 * every byte. Read the records' strings up to the first difference instead. Keep the two entries'
 * frames small under stock's 5,832-byte one when handing a pair to stock's body. */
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
    unsigned i = 0;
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
    while (i < NEAR && a[i] == b[i] && a[i] && !DIGIT(a[i])) ++i;
    if (i == NEAR) goto stock;
    if (i && DIGIT(a[i]) && DIGIT(b[i])) {
        /* the same text up to a number in each: by the numbers, "Track 2" before "Track 10" */
        unsigned na = name_number(a + i), nb = name_number(b + i);
        if (na != nb) {
            *less = na < nb;
            return;
        }
    } else {
        unsigned pa = place(a[0], jp), pb = place(b[0], jp);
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
