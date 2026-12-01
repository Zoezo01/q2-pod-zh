"""The firmware's own calloc, realloc, strdup and free through a shim, for a test that has one of them fail or counts what
the firmware still holds: fw.so relinked from its own objects with ld --wrap, as peak.py links peak_shim.c, so Python's,
pytest's and libc's own allocations never reach it. Of libc's calls that hand back memory to free (test_faults.py
lists them), these four are the ones host.PURE lets the firmware make; any other libc call is a stub a test answers.

A test class opts in by overriding conftest's library, and every fixture built on fw then loads the shim's:

    class TestNoRoom:
        @pytest.fixture(scope='class')
        @classmethod
        def library(cls, library, tmp_path_factory):
            return faults.wrapped(library, tmp_path_factory.mktemp('faults'))

Each of the shim's switches at 0 is libc's own answer. Each test's load of the library is its own copy (host.Fw), so
its counts start from nothing; a test still reads them as differences from where it starts. A test names the call
that fails, or the blocks a step leaves held, as the firmware makes them today: firmware that allocates otherwise
changes the test. The counts see the firmware's frees, not stock's of a block handed to it (none is today)."""
import ctypes as C
import subprocess

import host

ALLOCATORS = ('calloc', 'realloc', 'strdup', 'free')
SHIM = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
void *__real_calloc(size_t, size_t);
void *__real_realloc(void *, size_t);
void __real_free(void *);
char *__real_strdup(const char *);

unsigned long q2f_calloc_from; /* a calloc of this many bytes or more fails */
int q2f_realloc;               /* 1: every realloc fails; 2: one that grows a block this handed out */
char q2f_strdup_of[4096];      /* a strdup of exactly this text fails */
long q2f_held, q2f_failed;     /* the firmware's blocks not yet freed; the calls that failed */

/* The blocks held, by address: open addressing, a freed block's slot emptied and the run after it moved back.
 * shortcut: a fixed table, aborting, as it says, at half full of blocks held; a test's load holds far fewer: grow it if
 * one doesn't */
#define SLOTS (1u << 18)
static struct { void *p; size_t n; } tab[SLOTS];
static unsigned slot_of(void *p) { return (unsigned)(((size_t)p >> 4) * 2654435761u) & (SLOTS - 1); }
static void hold(void *p, size_t n) {
    if (!p) return;
    if (q2f_held >= SLOTS / 2) fputs("faults.py: the shim's table is full\n", stderr), abort();
    unsigned h = slot_of(p);
    while (tab[h].p) h = (h + 1) & (SLOTS - 1);
    tab[h].p = p, tab[h].n = n, ++q2f_held;
}
static unsigned find(void *p) { /* p's slot, or SLOTS for a block this never handed out */
    for (unsigned h = slot_of(p); p && tab[h].p; h = (h + 1) & (SLOTS - 1))
        if (tab[h].p == p) return h;
    return SLOTS;
}
static void let_go(void *p) {
    unsigned h = find(p);
    if (h == SLOTS) return;
    --q2f_held;
    for (unsigned j = h;;) { /* each later block of the run whose own slot isn't between the hole and it moves back */
        tab[h].p = 0;
        do {
            j = (j + 1) & (SLOTS - 1);
            if (!tab[j].p) return;
        } while (((j - slot_of(tab[j].p)) & (SLOTS - 1)) < ((j - h) & (SLOTS - 1)));
        tab[h] = tab[j], h = j;
    }
}
void *__wrap_calloc(size_t n, size_t size) {
    size_t total;
    if (q2f_calloc_from && (__builtin_mul_overflow(n, size, &total) || total >= q2f_calloc_from)) {
        ++q2f_failed;
        return 0;
    }
    void *p = __real_calloc(n, size);
    hold(p, n * size);
    return p;
}
void *__wrap_realloc(void *old, size_t n) {
    unsigned h = find(old);
    if (n && (q2f_realloc == 1 || (q2f_realloc == 2 && h < SLOTS && n > tab[h].n))) { /* a realloc to 0 frees */
        ++q2f_failed;
        return 0; /* the old block stays as it was, as libc leaves it */
    }
    void *p = __real_realloc(old, n);
    if (p || !n) let_go(old); /* moved, or freed by a realloc to 0 */
    hold(p, n);
    return p;
}
void __wrap_free(void *p) {
    let_go(p);
    __real_free(p);
}
char *__wrap_strdup(const char *s) {
    if (q2f_strdup_of[0] && !strcmp(s, q2f_strdup_of)) {
        ++q2f_failed;
        return 0;
    }
    char *p = __real_strdup(s);
    hold(p, strlen(s) + 1);
    return p;
}
'''


def wrapped(library, out):
    """library relinked with SHIM in front of the firmware's allocators, beside the files host.build left with it (a
    fixture reads an object there): under test/cmut/run.py its mutant's object, under its coverage pass gcov's, whose
    counts this library writes as the other does. Linked as host.build links, its objects in the same order; every
    symbol library defines is defined alike, and only the shim's beside them, or it raises."""
    for path in library.parent.iterdir():
        if path.name != 'fw.so':
            (out/path.name).symlink_to(path.resolve())
    shim = out/'shim'
    shim.mkdir()
    (shim/'shim.c').write_text(SHIM)
    subprocess.run(['cc', '-O1', '-fPIC', '-c', str(shim/'shim.c'), '-o', str(shim/'shim.o')], check=True)
    wrap = ','.join(f'--wrap={name}' for name in ALLOCATORS)
    objects = [out/(source.stem + '.o') for source in host.SOURCES] + [out/'fw_stubs.o']
    subprocess.run(['cc', '-shared', *host.flags(), '--coverage', *map(str, objects), str(shim/'shim.o'), '-lm',
                    f'-Wl,{wrap}', '-o', str(out/'fw.so')], check=True)
    symbols = lambda path: {(r[-1], r[2], r[1]) for r in host.nm(path, '-S', '--defined-only') if len(r) == 4}
    had, has = symbols(library), symbols(out/'fw.so')
    if not had <= has or {s[0] for s in has - had} - {s[0] for s in symbols(shim/'shim.o')}:
        raise RuntimeError(f'{out/"fw.so"} is not {library} with the shim beside it')
    return out/'fw.so'


def arm(fw, calloc_from=0, realloc=0, strdup_of=b''):
    """What fails from now: a calloc of calloc_from bytes or more; with realloc 1 every realloc, with 2 one that grows a
    block the shim handed out; a strdup of exactly strdup_of. Nothing, as called with none."""
    fw.var('q2f_calloc_from', C.c_ulong).value = calloc_from
    fw.var('q2f_realloc', C.c_int).value = realloc
    fw.var('q2f_strdup_of', C.c_char * 4096).value = strdup_of


def held(fw):
    """The firmware's blocks the shim handed out and nothing has freed."""
    return fw.var('q2f_held', C.c_long).value


def failed(fw):
    """The calls the shim has failed."""
    return fw.var('q2f_failed', C.c_long).value
