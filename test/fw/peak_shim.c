/* The firmware's libc allocations, counted: linked into the host fw.so with ld --wrap by peak.py
 * and, relinked in front of a library, by faults.py, so only the firmware's own
 * calloc/realloc/free/strdup calls come here (Python's and libc's own do not).
 *
 * Bytes are the bytes asked for, by pointer in a side table: a pointer this never handed out
 * (stock's, the test's) is freed uncounted. Single-threaded, as the host build is. */
#include <stdlib.h>
#include <string.h>

void *__real_calloc(size_t, size_t);
void *__real_realloc(void *, size_t);
void __real_free(void *);
char *__real_strdup(const char *);

long q2m_live, q2m_peak, q2m_calls;

/* faults.py's switches, all 0 in peak.py: the answer is then libc's own. */
unsigned long q2f_calloc_from; /* a calloc of this many bytes or more fails */
int q2f_realloc;           /* 1: every realloc fails; 2: one that grows a block this handed out */
char q2f_strdup_of[4096];  /* a strdup of exactly this text fails */
long q2f_held, q2f_failed; /* blocks handed out and not freed; calls that failed */

/* Also the Python deque model's: a row a deque holds (+n at a push, -n when it goes). */
void q2m_add(long n) {
    q2m_live += n;
    q2m_calls += n > 0;
    if (q2m_live > q2m_peak) q2m_peak = q2m_live;
}

#define SLOTS                                                                                      \
    (1u << 22) /* ponytail: fixed table, aborts past half full; grow it if a path allocates 2M     \
                  blocks */
#define DEAD ((void *)1)
static struct {
    void *p;
    size_t n;
} tab[SLOTS];
static unsigned used;

static unsigned hash(void *p) { return (unsigned)(((size_t)p >> 4) * 2654435761u); }
static void note(void *p, size_t n) {
    if (!p) return;
    if (++used > SLOTS / 2) abort();
    unsigned h = hash(p);
    while (tab[h & (SLOTS - 1)].p && tab[h & (SLOTS - 1)].p != DEAD) ++h;
    tab[h & (SLOTS - 1)].p = p, tab[h & (SLOTS - 1)].n = n;
    ++q2f_held;
    q2m_add((long)n);
}
static size_t *find(void *p) { /* p's size in the table, or 0 for a block this never handed out */
    for (unsigned h = hash(p); p && tab[h & (SLOTS - 1)].p; ++h)
        if (tab[h & (SLOTS - 1)].p == p) return &tab[h & (SLOTS - 1)].n;
    return 0;
}
static void drop(void *p) {
    for (unsigned h = hash(p); p && tab[h & (SLOTS - 1)].p; ++h)
        if (tab[h & (SLOTS - 1)].p == p) {
            q2m_live -= (long)tab[h & (SLOTS - 1)].n;
            tab[h & (SLOTS - 1)].p = DEAD;
            --q2f_held;
            return;
        }
}

void *__wrap_calloc(size_t a, size_t b) {
    size_t total;
    if (q2f_calloc_from && (__builtin_mul_overflow(a, b, &total) || total >= q2f_calloc_from)) {
        ++q2f_failed;
        return 0;
    }
    void *p = __real_calloc(a, b);
    note(p, a * b);
    return p;
}
void *__wrap_realloc(void *old, size_t n) {
    size_t *was = find(old);
    if (n && (q2f_realloc == 1 || (q2f_realloc == 2 && was && n > *was))) {
        ++q2f_failed;
        return 0; /* the old block stays as it was, as libc leaves it */
    }
    void *p = __real_realloc(old, n);
    if (p || !n) drop(old); /* moved, or freed by a realloc to 0 */
    note(p, n);
    return p;
}
void __wrap_free(void *p) {
    drop(p);
    __real_free(p);
}
char *__wrap_strdup(const char *s) {
    if (q2f_strdup_of[0] && !strcmp(s, q2f_strdup_of)) {
        ++q2f_failed;
        return 0;
    }
    char *p = __real_strdup(s);
    note(p, strlen(s) + 1);
    return p;
}
