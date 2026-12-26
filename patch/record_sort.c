/* The library and folder sorts (tools/build.py RECORD_SORTS): stock hands each list to libcstl's
 * algo_sort_if, which moves every stSongInfo by the type's copy: each move
 * frees the strings it lands on and duplicates the ones it takes, and each swap allocates and frees
 * a spare row. A row owns its strings and nothing points into it (REC_SIZE), so its 88 bytes moved
 * whole are the same row. This is libcstl 2.2.0's algo_sort_if step for step: the same questions of
 * the same rows in the same order, the same moves, each a copy of the bytes, and nothing allocated
 * or freed. Stock's scans and its insertion sort's walk stop only on the comparator's answers (a
 * pivot not before itself, answers that repeat); here they also stop at the list's ends, which only
 * a comparator that has stock read outside the list reaches. Anything else (another type, a part of
 * a deque) is stock's, untouched. */
#include "navigation.h"

typedef void (*row_less)(const void *, const void *, unsigned *);

enum { BLOCK_ROWS = 16 }; /* libcstl 2.2.0, _deque_iterator_next_n */
struct rows {
    void **blocks;
    row_less less;
    unsigned start, end; /* live range in the block map, including the initial offset */
};

/* Sorting never grows the deque. Index its map directly instead of constructing and advancing a
 * fresh iterator in deque_at for each side of every comparison and move. */
static inline __attribute__((always_inline)) void *row(struct rows *s, unsigned i) {
    return (char *)s->blocks[i / BLOCK_ROWS] + i % BLOCK_ROWS * REC_SIZE;
}

/* i is the destination index. Only a block boundary needs a new map lookup. */
static inline char *next_row(struct rows *s, char *p, unsigned i) {
    return i % BLOCK_ROWS ? p + REC_SIZE : row(s, i);
}
static inline char *prev_row(struct rows *s, char *p, unsigned i) {
    return (i + 1) % BLOCK_ROWS ? p - REC_SIZE : row(s, i);
}

/* Last row of the block ending just before i, a block boundary. */
static inline char *block_last(struct rows *s, unsigned i) {
    return (char *)s->blocks[i / BLOCK_ROWS - 1] + (BLOCK_ROWS - 1) * REC_SIZE;
}

/* Whether row a comes before row b. r is the asking routine's answer word, cleared once on its
 * entry, as libcstl's: a comparator that leaves it alone answers what it last held. */
static int before(struct rows *s, const void *a, const void *b, unsigned *r) {
    s->less(a, b, r);
    return *r != 0;
}

/* Shift [first, last) right one row, returning the gap at first. */
static char *shift(struct rows *s, unsigned first, unsigned last, char *gap) {
    for (;;) {
        unsigned n = last % BLOCK_ROWS;
        if (n > last - first) n = last - first;
        last -= n;
        if (n) {
            gap -= n * REC_SIZE;
            memmove(gap + REC_SIZE, gap, n * REC_SIZE);
        }
        if (last == first) return gap;
        char *prev = block_last(s, last);
        song_copy_words(gap, prev);
        gap = prev;
        --last;
    }
}

/* Scan backwards within each block. A deque can start partway through the first one. */
static unsigned insertion_point(struct rows *s, unsigned at, char *p, const void *cur,
                                unsigned *r) {
    while (at != s->start) {
        unsigned base = (at - 1) / BLOCK_ROWS * BLOCK_ROWS;
        if (base < s->start) base = s->start;
        if (!(at % BLOCK_ROWS)) p = block_last(s, at) + REC_SIZE;
        do {
            p -= REC_SIZE;
            if (!before(s, cur, p, r)) return at;
            --at;
        } while (at != base);
    }
    return at;
}

/* _algo_insertion_sort_if, for 200 rows or fewer */
static void insertion(struct rows *s) {
    unsigned r = 0;
    char *first = row(s, s->start), *cur = first;
    for (unsigned b = s->start + 1; b != s->end; ++b) {
        char *prev = cur;
        cur = next_row(s, cur, b);
        unsigned at = s->start;
        if (!before(s, cur, first, &r)) {
            /* Stock asks both questions even when prev is first. An ordered pair
             * needs no block lookup or copy of the candidate. */
            if (!before(s, cur, prev, &r)) continue;
            at = insertion_point(s, b - 1, prev, cur, &r);
        }
        if (at == b - 1) {
            song_exchange(prev, cur);
            continue;
        }
        unsigned spare[REC_SIZE / 4];
        _Static_assert(sizeof spare == REC_SIZE, "one whole row");
        song_copy_words(spare, cur);
        song_copy_words(shift(s, at, b, cur), spare);
    }
}

/* _algo_median_of_three_if: one of the three */
static void *median(struct rows *s, void *a, void *b, void *c) {
    unsigned r = 0;
    if (before(s, a, b, &r)) return before(s, b, c, &r) ? b : before(s, a, c, &r) ? c : a;
    return before(s, a, c, &r) ? a : before(s, b, c, &r) ? c : b;
}

/* _algo_adjust_heap: the row at i, of the heap of n rows at from, sifts down by swaps */
static void sift(struct rows *s, unsigned from, unsigned n, unsigned i) {
    unsigned r = 0;
    if (i >= n / 2) return;
    void *parent = row(s, from + i);
    for (unsigned l = 2 * i + 1; l < n; l = 2 * i + 1) {
        void *child = row(s, from + l);
        if (l + 1 < n) {
            void *right = next_row(s, child, from + l + 1);
            if (!before(s, right, child, &r)) child = right, ++l;
        }
        if (before(s, child, parent, &r)) return;
        song_exchange(parent, child);
        parent = child;
        i = l;
    }
}
/* algo_partial_sort_if(first, last, last): algo_make_heap_if, then algo_sort_heap_if */
static void heap(struct rows *s, unsigned from, unsigned to) {
    unsigned n = to - from;
    for (unsigned p = n / 2; p--;) sift(s, from, n, p);
    void *root = row(s, from);
    while (n > 1) {
        song_exchange(root, row(s, from + --n));
        sift(s, from, n, 0);
    }
}

/* _algo_intro_sort_if: down to one row, the depth limit's heap sort below it; stock's second call,
 * for the right part, is the loop. A range's size is signed, as iterator_distance's: a scan that
 * passed its range's end (answers that did not repeat) leaves an empty right part, as in stock. */
static void intro(struct rows *s, unsigned first, unsigned last, unsigned depth) {
    while ((int)(last - first) >= 2) {
        unsigned r = 0, b = first, e = last - 1;
        if (!depth) {
            heap(s, first, last);
            return;
        }
        --depth;
        /* The comparators read the row's fields. Follow the pivot through swaps
         * so each scan sees the same record without copying it per partition. */
        char *left = row(s, b), *right = row(s, e);
        void *pivot = median(s, left, row(s, first + (last - first) / 2), right);
        for (;;) {
            while (before(s, left, pivot, &r)) {
                if (++b >= s->end) break;
                left = next_row(s, left, b);
            }
            while (before(s, pivot, right, &r) && e > s->start) right = prev_row(s, right, --e);
            if (b >= e) break;
            song_exchange(left, right);
            if (pivot == left)
                pivot = right;
            else if (pivot == right)
                pivot = left;
            /* b < e, so both steps stay inside the list even for adjacent rows. */
            left = next_row(s, left, ++b);
            right = prev_row(s, right, --e);
        }
        if (b - first > 1) intro(s, first, b, depth);
        first = b;
    }
}

static unsigned lg(unsigned n) { /* _algo_lg: floor(log2 n) */
    unsigned k = 0;
    while (n >>= 1) ++k;
    return k;
}

/* Called as stock's algo_sort_if. */
void ringnav_record_sort(row_it first, row_it last, row_less less) {
    struct rows s;
    row_it b, e;
    const char *type;
    void *deque = first.w[4];
    if (!less || !deque || deque != last.w[4] || !(type = P(deque, DEQUE_TYPE)) ||
        I(type, 0) != REC_SIZE || strcmp(type + 4, "stSongInfo"))
        goto stock;
    deque_begin(&b, deque), deque_end(&e, deque);
    if (first.w[0] != b.w[0] || first.w[3] != b.w[3] || last.w[0] != e.w[0] || last.w[3] != e.w[3])
        goto stock;
    unsigned n = deque_size(deque);
    if (n < 2) return;
    /* deque_init starts at the end of a spare block: offset 16 means row 0 is in the next
     * block. A deque that has lost rows at the front can start inside a block instead. */
    unsigned long offset = (unsigned long)b.w[0] - (unsigned long)b.w[1];
    if (!b.w[3] || (unsigned long)b.w[2] - (unsigned long)b.w[1] != BLOCK_ROWS * REC_SIZE ||
        offset > BLOCK_ROWS * REC_SIZE || offset % REC_SIZE)
        goto stock;
    s.blocks = b.w[3], s.start = offset / REC_SIZE, s.less = less;
    s.end = s.start + n;
    if (n <= 200)
        insertion(&s);
    else
        intro(&s, s.start, s.end, 2 * lg(n));
    return;
stock: /* as stock calls it: nothing has moved */
    algo_sort_if(first.w[0], first.w[1], first.w[2], first.w[3], first.w[4], first.w[5], first.w[6],
                 last.w[0], last.w[1], last.w[2], last.w[3], last.w[4], last.w[5], last.w[6], less);
}
