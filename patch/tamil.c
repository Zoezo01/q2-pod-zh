/* Map Tamil lyric clusters to the pre-shaped glyphs in a v1 Language pack.
 * q2-langs tools/tamil.py generates the same code points. */
#ifndef PEQ_HOST
#include "navigation.h"
#endif

/* Dependent vowels and pulli. Split signs are treated like their NFC equivalents. */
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
