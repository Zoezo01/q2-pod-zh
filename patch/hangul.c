/* Two-set Korean input. A syllable has one of 19 leading consonants, one of 21 vowels,
 * and either no final or one of 27 finals, in Unicode order. The keys use compatibility
 * jamo so an unfinished consonant is useful on its own in a search. */
#include "navigation.h"

typedef __WCHAR_TYPE__ letter;
static const letter leading[] = L"ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ",
                    trailing[] = L" ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ";
static const letter compounds[] =
    L"ㄱㅅㄳㄴㅈㄵㄴㅎㄶㄹㄱㄺㄹㅁㄻㄹㅂㄼㄹㅅㄽㄹㅌㄾㄹㅍㄿㄹㅎㅀㅂㅅㅄ"
    L"ㅗㅏㅘㅗㅐㅙㅗㅣㅚㅜㅓㅝㅜㅔㅞㅜㅣㅟㅡㅣㅢ";

static int position(const letter *set, int c) {
    for (int i = 0; set[i]; ++i)
        if (set[i] == c) return i;
    return -1;
}

static int combine(int a, int b) {
    for (const letter *p = compounds; *p; p += 3)
        if (p[0] == a && p[1] == b) return p[2];
    return 0;
}

static const letter *parts(int c) {
    for (const letter *p = compounds; *p; p += 3)
        if (p[2] == c) return p;
    return 0;
}

enum { FIRST = 0xac00, VOWEL = 0x314f, VOWELS = 21, FINALS = 28 };

/* Replace the active character by out[0..n). Zero means to append the key or let
 * stock delete. A vowel after a final moves the last consonant to a new syllable. */
int hangul_step(int prev, int key, int out[2]) {
    int v = key - VOWEL, vowel = v >= 0 && v < VOWELS;
    if (prev < FIRST || prev > 0xd7a3) {
        int start = position(leading, prev);
        if (start >= 0 && vowel)
            out[0] = FIRST + (start * VOWELS + v) * FINALS;
        else if (!key && parts(prev))
            out[0] = parts(prev)[0];
        else if (!vowel || !(out[0] = combine(prev, key)))
            return 0;
        return 1;
    }

    int tail = (prev - FIRST) % FINALS, base = prev - tail;
    int mid = VOWEL + (base - FIRST) / FINALS % VOWELS;
    const letter *pair = parts(tail ? trailing[tail] : mid);
    if (tail && (!key || vowel)) {
        out[0] = base + (pair ? position(trailing, pair[0]) : 0);
        if (!key) return 1;
        int start = position(leading, pair ? pair[1] : trailing[tail]);
        out[1] = FIRST + (start * VOWELS + v) * FINALS;
        return 2;
    }
    if (!key) {
        out[0] =
            pair ? base + (pair[0] - mid) * FINALS : leading[(base - FIRST) / (VOWELS * FINALS)];
    } else if (vowel) {
        int both = combine(mid, key);
        if (!both) return 0;
        out[0] = base + (both - mid) * FINALS;
    } else {
        int end = position(trailing, tail ? combine(trailing[tail], key) : key);
        if (end <= 0) return 0;
        out[0] = base + end;
    }
    return 1;
}
