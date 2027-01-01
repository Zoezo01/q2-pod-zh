/* Diamond Sound Engine™ (DSE). Copyright (c) 2026 Diamond Bond
 * SPDX-License-Identifier: GPL-3.0-only
 *
 * Additional terms under GPLv3 section 7(b) and 7(c): preserve this notice
 * and the line below in this material and in the Appropriate Legal Notices
 * displayed by works containing it. Mark changed versions as changed, and
 * do not misrepresent their origin.
 *
 * "Contains the Diamond Sound Engine (DSE) by Diamond Bond,
 * https://github.com/DiamondBond/libdse" */

/* Modified to report failed reads after the retry.
 * Only hciplayer's audible filter requests a change.
 * The loader owns no filter pointer, so even a skip during a read is safe. */
#include "peq.h"

#ifdef PEQ_HOST
#include <pthread.h>
#include <sys/syscall.h>
static void hci_futex(int *word, int op, int value, const void *timeout) {
    syscall(SYS_futex, word, op, value, timeout);
}
#else
extern int hci_futex(volatile int *addr, int op, int value, const void *timeout);
#endif

enum { WAIT = 128, WAKE = 129, CHANGE = 1, DISPOSE = 2, FAILED = 1 << 30 };
static int running, work;
/* Zero withdrawn, positive pending, negative claimed. A terminal failure
 * keeps the key so cancellation and a new track can still retry it. */
static int wanted;
static struct surround *ready, *retired[2];

static void post(int flags) {
    if (!__atomic_fetch_or(&work, flags, __ATOMIC_RELEASE)) hci_futex(&work, WAKE, 1, 0);
}

static void dispose(void) {
    for (unsigned i = 0; i < 2; ++i) free(__atomic_exchange_n(retired + i, 0, __ATOMIC_ACQUIRE));
}

static struct surround *take(void) {
    if (!__atomic_load_n(&ready, __ATOMIC_RELAXED)) return 0;
    return __atomic_exchange_n(&ready, 0, __ATOMIC_ACQUIRE);
}

/* One slot rather than a queue. A click supersedes any request still waiting.
 * Even if a read is already in flight, the audio thread checks its key. */
static void *loader(void *arg) {
    for (;;) {
        int flags = __atomic_exchange_n(&work, 0, __ATOMIC_ACQUIRE);
        if (!flags) {
            hci_futex(&work, WAIT, 0, 0);
            continue;
        }
        dispose();
        if (!(flags & CHANGE)) continue;
        int key = __atomic_load_n(&wanted, __ATOMIC_ACQUIRE);
        /* A cancellation can wake us just before the next click. Claim its
         * key once, even if that click's own notification is still pending. */
        if (key < 0) continue;
        free(take());
        if (!key || !__sync_bool_compare_and_swap(&wanted, key, -key)) continue;
        struct surround *s = room_prepare(key);
        if (!s) {
            /* A transient allocation or read failure mustn't strand the switch.
             * Give the old filter time to retire. A new click wakes us early.
             * Retry only once so a damaged file cannot keep the worker busy. */
            static const long delay[] = { 0, 50000000 };
            hci_futex(&work, WAIT, 0, delay);
            dispose();
            if (__atomic_load_n(&wanted, __ATOMIC_ACQUIRE) == -key) s = room_prepare(key);
        }
        if (!s)
            __sync_bool_compare_and_swap(&wanted, -key, -(key | FAILED));
        else if (__atomic_load_n(&wanted, __ATOMIC_ACQUIRE) == -key)
            __atomic_store_n(&ready, s, __ATOMIC_RELEASE);
        else
            free(s);
    }
    return 0;
}

struct surround *room_request(stereo_dsp *d, int wait) {
    int key = d->request;
    int current = __atomic_load_n(&wanted, __ATOMIC_ACQUIRE);
    if (current != key && current != -key) {
        if (current == -(key | FAILED) || __atomic_load_n(&running, __ATOMIC_ACQUIRE) != 2) {
            d->load_failed = !d->room;
            return 0;
        }
        __atomic_store_n(&wanted, key, __ATOMIC_RELEASE);
        post(CHANGE);
    }
    return wait ? 0 : take();
}

/* The old filter can close after the new one starts. Withdraw only its own
 * request. If both wanted the same room the audible one can ask again. */
void room_cancel(stereo_dsp *d) {
    int key = d->request;
    if (key && (__sync_bool_compare_and_swap(&wanted, key, 0) ||
                __sync_bool_compare_and_swap(&wanted, -key, 0) ||
                __sync_bool_compare_and_swap(&wanted, -(key | FAILED), 0)))
        post(CHANGE);
    d->request = 0;
}

/* The usual handover returns one allocation to the loader. A stop during
 * a handover may have two to release. Never block waiting for a free slot. */
void room_retire(struct surround *s) {
    if (!s) return;
    if (__atomic_load_n(&running, __ATOMIC_ACQUIRE) == 2)
        for (unsigned i = 0; i < 2; ++i)
            if (__sync_bool_compare_and_swap(retired + i, 0, s)) {
                post(DISPOSE);
                return;
            }
    free(s);
}

/* Format negotiation is outside play(). Prepare the selected room here so the
 * first frame of a track uses it. A gapless join already has the whole state. */
void room_setup(stereo_dsp *d, int continuing) {
    if (!room_rate(d->feed.rate)) {
        d->unavailable = 1;
        return;
    }
#ifdef __mips__
    if (!__atomic_load_n(&running, __ATOMIC_ACQUIRE) && !have_msa()) {
        d->unavailable = 1;
        return;
    }
#endif
    if (__sync_bool_compare_and_swap(&running, 0, 1)) {
        unsigned long thread;
        int ok = !pthread_create(&thread, 0, loader, 0);
        if (ok) pthread_detach(thread);
        __atomic_store_n(&running, ok ? 2 : 0, __ATOMIC_RELEASE);
    }
    if (continuing) return;
    int fd = open(CROSSFEED_FILE, 0), word;
    if (fd < 0) return;
    int got = read(fd, &word, sizeof word);
    close(fd);
    if (got == sizeof word && (word & ((1 << WIDTH_SHIFT) - 1)) == FEED_SURROUND &&
        room_id(word) < ROOM_LIMIT) {
        d->room = room_prepare(room_key(d->feed.rate, room_id(word)));
        /* Keep the first frame at room level while the worker retries. */
        d->load_failed = !d->room;
    }
}
