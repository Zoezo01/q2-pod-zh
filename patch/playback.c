/* Grouped queue traversal. Indices identify occurrences, including duplicate/CUE entries.
 * Stock still owns the queue, decoder and gapless handoff. */
#include "playback.h"
#include "card_paths.h"
#include "chapters.h"
#include "offsets.inc"
#include "peq.h"
#include "stock.h"
#define M(a) (*(volatile int *)(a))
#define QUEUE_FILE "/mnt/data/ringnav-queue"
#define CHECKPOINT_FILE QUEUE_FILE "-elapsed"
#define PREVIOUS "/tmp/q2-previous-queue"
#define PREVIOUS_BIG QUEUE_FILE "-previous"
#define QUEUE_LIMIT 65536
#define HISTORY_LIMIT 4096
/* ponytail: Play Next's pending list holds 64 queue indices; a new one past that drops the oldest
 * (the last). Raise it, a fixed array in the struct, if more are wanted. */
#define PEND_LIMIT 64
/* Keep a larger list once the listener adds to it. A batch bounds both the path buffer and
 * songs_by_path's SQL, even for a queue of 1,023-byte paths. */
#define SAVE_BATCH 999
extern int stock_load_trampoline(void *, int, int), stock_next_trampoline(int),
    stock_prev_trampoline(void), stock_mode_trampoline(int), stock_preload_trampoline(void),
    stock_memory_trampoline(void *), stock_savequeue_trampoline(void), stock_change_trampoline(int),
    stock_seek_time_trampoline(int), stock_seek_start_trampoline(void),
    stock_reboot_trampoline(void), stock_checkfw_trampoline(widget_t *, void *),
    stock_speed_trampoline(int), stock_open_preload_trampoline(void),
    stock_start_queue_trampoline(int), stock_player_start_trampoline(void *, int, int, int);
extern void *staged(int (*)(void *), void *, int *);
extern void *songs_by_path(const char *const *, unsigned); /* library_lists.c */
extern void *resume_by_id(const unsigned *, unsigned);
extern unsigned queue_hash(void *); /* navigation.c */
extern int resume_held(void);       /* resume.c */
extern void resume_return(void), resume_restart(void);
extern int albumskip_next(void);           /* albumskip.c */
extern void albumskip_loaded(void *, int); /* albumskip.c */

/* Both keys are zero-based positions, even in a queue of QUEUE_LIMIT songs. */
_Static_assert(QUEUE_LIMIT <= 65536, "group and rank must fit in 16 bits");
typedef struct {
    unsigned index;
    unsigned short group, track; /* scratch for make_order and moving a group */
} entry;
typedef struct {
    void *record;
    unsigned ordinal;
} queue_row;
typedef struct {
    int active, shuffle, repeat, folder;
    /* Preserve the queue while applying a mode and through Home's next load at startup. */
    enum { RESTORE_NONE, RESTORE_APPLYING, RESTORE_HOME_LOAD } restoring;
    enum { QUEUE_CLEAN, QUEUE_CHANGED, PLACE_CHANGED } dirty;
    int grouping;
    unsigned n, cursor, npend, hn, stamp;
    unsigned pend[PEND_LIMIT]; /* Play Next: queue indices, the first plays first */
    int saved_elapsed, save_failed, resume_pending, resume_elapsed, resume_wait;
    unsigned saved_pos, saved_sum;
    unsigned saved_queue; /* plain queue hash, or track count above SAVE_BATCH */
    int next_valid, next_value;
    unsigned next_pos;
    unsigned resume_key, resume_pos;
    entry *order, *cycle;
    unsigned short *groups, *ranks; /* two halves of one allocation, indexed by queue position */
    unsigned char *seen;
    unsigned *history;
    unsigned poll_stamp, snap_at; /* last position poll and last save that starts the skip delay */
    int added;                    /* Play Next or Add to Queue, until another list loads */
    unsigned ahead;               /* history[hn..hn+ahead): the way back to cursor */
} playback;
static playback s __attribute__((section(".scratch")));
/* Each queue entry's identity (its path's hash and CUE start) as the last rebuild took the queue,
 * so follow_queue can tell which entries a stock edit took out; and playback_poll's thread, the
 * UI's. */
static unsigned *ids __attribute__((section(".scratch")));
static unsigned long ui_thread __attribute__((section(".scratch")));
/* Stock Shuffle's Previous plays the last track, but the track it left stays unplayed in the pool,
 * so stock's Next draws a random one instead: ringnav_shuffle returns to it (playback_back).
 * back_to is that index + 1, back_at where Previous landed. */
static int back_to __attribute__((section(".scratch"))),
    back_at __attribute__((section(".scratch")));
/* Shuffle Songs is one-shot: the stock mode it replaced + 1, which the next other queue restores.
 * ponytail: RAM only, so a reboot mid-shuffle keeps Shuffle; a queue-file header field fixes it. */
static int unshuffle __attribute__((section(".scratch")));
unsigned playback_loads __attribute__((section(".scratch")));
/* The Shuffle button's history, oldest first. n includes the playing track. Previous leaves the
 * tracks it backed over just past n, so Next can retrace them without spending another draw. */
#define HEARD_MAX 250
typedef struct {
    unsigned loads, size, count, n; /* the load and queue size seen; the playing song's number */
    unsigned idx[HEARD_MAX];        /* queue indices (a queue may pass 65,535); n 0: not counting */
    unsigned ahead;
    int walking; /* change_music has temporarily set stock's mode to Repeat All */
} shuffle_history;
static shuffle_history heard __attribute__((section(".scratch")));
static void heard_step(void);
/* The wheel's ticks. Stock's encoder thread looks at the wheel once per 80 ms (200 ms after
 * touching) and ticks at most once a look, dropping any travel past its threshold: on the device
 * a tick took 27 units of travel against a threshold of 12, a fast half turn gave a single tick,
 * and a touch's first 200 ms none. Here every WHEEL_TICK_UNITS of travel is a tick and the rest
 * carries; a reversal starts the count again, so turning back is as precise as starting. The
 * encoder's ts_read call (build.py WHEEL_TS_READ) runs through ringnav_ts_read, which posts the
 * ticks as stock does and then hands stock a still finger (the touch-down x), so it posts none. */
static int wh_last __attribute__((section(".scratch")));
static int wh_acc __attribute__((section(".scratch")));
static int wh_anchor __attribute__((section(".scratch"))); /* touch-down x (1-200); 0 lifted */
static int wh_units __attribute__((section(".scratch")));  /* wh_acc's tick, both in 1/16 unit */

/* Wheel sensitivity (System settings -> Controls, crossfade.c's page): 10-200% in tens, Q2POD
 * WHEELSENSITIVITY in config.ini, anything else 50%. The travel per tick is 50% / sensitivity of
 * WHEEL_TICK_UNITS: 50% is today's 28 (a seventh of a turn), 100% 14, 200% 7, 1.0.6's scale and
 * key, so a value saved then means what it did (within the half unit 1.0.6 rounded to). It is kept
 * in sixteenths of a unit (WHEEL_FINE), so every step differs: 150% is 9.3 units, 160% 8.75. Only
 * the travel per tick changes: lockouts, holds and the list ramps count ticks and time. wheel_units
 * is 0 until read, which wheel_sample takes as 50%; one word, so the encoder thread reads it whole.
 */
#define WHEEL_FINE 16
static volatile int wheel_units __attribute__((section(".scratch")));
static int wheel_percent __attribute__((section(".scratch"))),
    wheel_read __attribute__((section(".scratch")));
static void wheel_apply(int pct) {
    wheel_percent = pct;
    wheel_units = (WHEEL_TICK_UNITS * WHEEL_FINE * 50 + pct / 2) / pct;
}
int wheel_pct(void) {
    if (!wheel_read) {
        char v[256] = "", canonical[16];
        toolsReadConfig("/mnt/data/config.ini", "Q2POD", "WHEELSENSITIVITY", v, "");
        int n = atoi(v);
        tk_snprintf(canonical, sizeof canonical, "%d", n);
        wheel_apply(n >= WHEEL_PCT_MIN && n <= 200 && !(n % 10) && !strcmp(v, canonical) ? n : 50);
        wheel_read = 1;
    }
    return wheel_percent;
}
/* The nearest ten within 10-200%, live on the next sample; crossfade.c's xfade_save saves it. */
void wheel_set_pct(int n) {
    n = n < WHEEL_PCT_MIN ? WHEEL_PCT_MIN : n > 200 ? 200 : (n + 5) / 10 * 10;
    if (n != wheel_pct()) wheel_apply(n);
}

/* Volume guard (Power, Q2POD VOLGUARD, off by default; settings.c's pod rows set wheel_guard):
 * screen off, a pocket brush must not move the volume (#46). A touch's travel one way counts in
 * wh_guard (1/16 unit) and ticks nothing; past WHEEL_DARK_GUARD the wheel is open (DARK_OPEN) and
 * ticks as lit, reversals too, across lifts. A reversal or a lift before then, or
 * WHEEL_DARK_IDLE_MS without travel, arms it again; so does the screen on. The guard's travel is
 * dropped, not ticked: it is the dead zone, so a brush past it moves the volume by its excess only.
 */
#define DARK_OPEN (WHEEL_DARK_GUARD * WHEEL_FINE)
int wheel_guard __attribute__((section(".scratch")));
static int wh_guard __attribute__((section(".scratch")));
static unsigned wh_dark_at __attribute__((section(".scratch"))); /* the last dark travel */
void wheel_guard_reset(void) { wh_guard = 0; }
static int dark_held(int *delta) {
    int d = *delta;
    if (g_backlight_status || !wheel_guard) return wh_guard = 0;
    unsigned now = (unsigned)time_now_ms();
    if (now - wh_dark_at >= WHEEL_DARK_IDLE_MS ||
        (d && wh_guard != DARK_OPEN && (d ^ wh_guard) < 0))
        wh_guard = 0;
    if (d) wh_dark_at = now;
    if (wh_guard == DARK_OPEN) return 0;
    wh_acc = 0;
    wh_guard += d;
    if (wh_guard >= DARK_OPEN || wh_guard <= -DARK_OPEN) {
        *delta = wh_guard > 0 ? wh_guard - DARK_OPEN : wh_guard + DARK_OPEN;
        wh_guard = DARK_OPEN;
        return 0;
    }
    return 1;
}

static void wheel_post(char *info, int key) {
    /* Read unlocked: off by one at worst, and the headroom covers it. */
    unsigned short *q = *(unsigned short **)(*(char **)(info + WHEEL_INFO_LOOP) + LOOP_QUEUE);
    int used = q[2] ? q[3] : (q[1] - q[0] + q[3]) % q[3];
    if (q[3] - used < WHEEL_QUEUE_FREE + 2) return;
    for (int type = 0x110; type <= 0x114; type += 4) { /* key down, then up */
        *(int *)(info + WHEEL_INFO_KEY) = key;
        *(int *)(info + WHEEL_INFO_EVENT) = type;
        ((void (*)(void *))WHEEL_POST)(info);
    }
}
/* The wheel's thread and the threads reading it share these, a word each. wheel_frame_at: its last
 * frame with pressure. wh_tick_at, wh_since: its last tick wanted, and how many since Return armed
 * the stop (wh_armed). wheel_mute: the stop, below. */
volatile unsigned wheel_frame_at __attribute__((section(".scratch")));
static volatile unsigned wh_tick_at __attribute__((section(".scratch"))),
    wh_since __attribute__((section(".scratch"))), wh_armed_at __attribute__((section(".scratch")));
static volatile int wh_armed __attribute__((section(".scratch")));
volatile int wheel_mute __attribute__((section(".scratch")));
/* A card app's wheel (addon_player.c): n ticks, clockwise (KEY_NEXT, down a list) for n > 0, each
 * a press and a release posted as SyncLink's keys are (ringnav_post_key, so Buttons Lock passes
 * them), as many as leave WHEEL_QUEUE_FREE slots, wheel_post's guard; each stamps a ring frame, so
 * tick_gate takes it as a finger's. */
void wheel_remote(int n) {
    unsigned char *loop = main_loop();
    unsigned short *q = loop ? *(unsigned short **)(loop + LOOP_QUEUE) : 0;
    int key = n > 0 ? KEY_NEXT : KEY_PREV, k = 0;
    for (n = n < 0 ? -n : n; q && k < n; ++k) {
        int used = q[2] ? q[3] : (q[1] - q[0] + q[3]) % q[3];
        if (q[3] - used < WHEEL_QUEUE_FREE + 2) break;
        wheel_frame_at = (unsigned)time_now_ms();
        ringnav_post_key(loop, 1, key);
        ringnav_post_key(loop, 0, key);
    }
}

/* The UI loop's idle (ui_loop.c ringnav_sleep) ends at an input. loop_woken is a futex word:
 * ringnav_queue_event sets it and wakes the UI thread once a key (a wheel tick is two) or, with the
 * screen on, a touch is in the queue, so the pass that follows dispatches it. Whatever else a
 * thread queues waits the idle out, as it always did, so the loop passes no more often than before
 * unless there is input. An input queued since the last wait finds the word set, and that wait is
 * skipped. demo imports no futex(), so the o32 syscall itself (4238), private to the process as
 * hciplayer's are (peq_player.c): FUTEX_WAIT 128 with a relative {s, ns} on the monotonic clock,
 * FUTEX_WAKE 129. A wait that returns early with the word clear (a signal, a kernel that refuses
 * it) hands the rest to sleep_ms, so an idle is never shorter than it was without input.
 * loop_wake is the set and the wake, headset.c's worker's too: its keys reach the UI through
 * headset_poll, not the queue. ponytail: a thread stopped between the set and the wake for longer
 * than a pass wakes the next idle with the word already clear, and that one idle is sleep_ms's,
 * which no input ends; wait on the futex again there if it ever shows. */
static volatile int loop_woken __attribute__((section(".scratch")));
int loop_futex(volatile int *word, int op, int value, const long *timeout);
#ifndef PEQ_HOST
__asm__(".globl loop_futex\nloop_futex:\nli $v0, 4238\nsyscall\njr $ra\nnop\n");
#else
__attribute__((weak)) int loop_futex(volatile int *word, int op, int value, const long *timeout) {
    return 0; /* the tests': it returns at once, so they see sleep_ms take the idle */
}
#endif
void loop_wake(void) {
    loop_woken = 1;
    loop_futex(&loop_woken, 129, 1, 0);
}
void loop_wait(unsigned ms) {
    if (!loop_woken) {
        const long timeout[2] = { (long)(ms / 1000), (long)(ms % 1000) * 1000000 };
        unsigned at = (unsigned)time_now_ms();
        loop_futex(&loop_woken, 128, 0, timeout);
        unsigned gone = (unsigned)time_now_ms() - at;
        if (!loop_woken && gone < ms) sleep_ms(ms - gone);
    }
    loop_woken = 0;
}

/* main_loop_queue_event (tools/build.py QUEUE_LEAF): the one way into the UI loop's queue, for
 * every input thread, SyncLink's keys and idle requests alike; full, it drops its oldest event. The
 * touch thread (tslib_run, 0x639c00) posts an event of type 0 for every sample with no pressure
 * while it holds no finger down, which the loop hands the window manager as EVT_NONE. Twenty of
 * them would evict a queued release, and the wheel and Centre were dead until a tap (inferred).
 * They mean nothing, so they are not queued; everything else goes to stock's poster.
 *
 * Return's stop. A first Return only does its normal job: a thumb can slide from the ring to Return
 * and back with no lift, and a turn begun on Back carries on. One past WHEEL_ARM_MS after it is a
 * new first.
 *
 * A second one with WHEEL_STOP_TICKS ticks since the first, and ticks and frames still arriving,
 * stops the ticks until a real lift or a WHEEL_FRESH_MS gap in frames (wheel_sample), and tick_gate
 * refuses those queued. So under a ghost the first Return closes the volume bar or goes up, and the
 * second ends it. Here, at the press, so a stalled UI doesn't move it. ponytail: a real turn with
 * two rim presses within WHEEL_ARM_MS in one touch stops until its lift; nothing else ever limits a
 * turn. */
int ringnav_queue_event(void *loop, const unsigned *r) {
    int (*post)(void *, const void *) =
        loop ? *(int (**)(void *, const void *))((char *)loop + LOOP_POST) : 0;
    if (!post || !r) return 0x10; /* RET_BAD_PARAMS, as stock */
    if (r[0] == EVT_KEY_DOWN && r[EVENT_KEY / 4] == KEY_RETURN && wh_anchor && !wheel_mute) {
        unsigned now = (unsigned)time_now_ms();
        if (!wh_armed || (int)(now - wh_armed_at) >= WHEEL_ARM_MS) {
            wh_since = 0;
            wh_armed = 1;
            wh_armed_at = now;
        } else if (wh_since >= WHEEL_STOP_TICKS && (int)(now - wh_tick_at) < WHEEL_ESCAPE_TICK_MS &&
                   (int)(now - wheel_frame_at) < WHEEL_FRESH_MS) {
            wheel_mute = 1;
        }
    }
    int ret = r[0] ? post(loop, r) : 0;
    if (r[0] == EVT_KEY_DOWN || r[0] == EVT_KEY_UP ||
        (g_backlight_status && r[0] >= EVT_POINTER_FIRST && r[0] <= EVT_POINTER_ABORT))
        loop_wake(); /* after the post: the pass this wakes finds the event */
    return ret;
}

volatile int wheel_raw __attribute__((section(".scratch")));
static int wh_raw __attribute__((section(".scratch")));
volatile int wheel_travel __attribute__((section(".scratch")));
volatile int wheel_held __attribute__((section(".scratch"))); /* a finger on the wheel */

/* struct ts_sample {int x, y; unsigned pressure; struct timeval tv;} */
void wheel_sample(int *ts, int ret, char *info) {
    if (ret <= 0) return;
    if (!ts[2]) { /* lifted */
        /* Stock's lift path (0x63ca18) ticks on an x away from its touch-down x, 0 once it has seen
         * this touch's lift, per sample and past wheel_post's guard: it only ever sees that x. */
        ts[0] = wh_anchor;
        wh_anchor = 0;
        wheel_mute = wh_armed = 0;
        if (wh_guard != DARK_OPEN) wh_guard = 0;
        wheel_held = 0;
        return;
    }
    unsigned now = (unsigned)time_now_ms();
    if (now - wheel_frame_at >= WHEEL_FRESH_MS) wheel_mute = wh_armed = 0;
    wheel_frame_at = now;
    if (!wh_anchor) {
        wh_anchor = wh_last = ts[0];
        wh_acc = 0;
        wh_raw = 0;
        wheel_held = 1;
        return;
    }
    int d = ts[0] - wh_last, units = wheel_units ? wheel_units : WHEEL_TICK_UNITS * WHEEL_FINE;
    d = d < -100 ? d + 200 : d > 100 ? d - 200 : d;
    d *= WHEEL_FINE;
    wh_last = ts[0];
    if (wheel_raw) { /* the lyrics and a card game read the travel; nothing is queued for a menu */
        __sync_fetch_and_add(&wheel_travel, d / WHEEL_FINE);
        wh_acc = 0;
        /* Cover Flow's thumb (2): its travel counts as ticks towards Return's stop */
        if (wheel_raw == WHEEL_THUMB)
            for (wh_raw += d < 0 ? -d : d; wh_raw >= units; wh_raw -= units) {
                wh_tick_at = now;
                wh_since++;
            }
        ts[0] = wh_anchor;
        return;
    }
    /* Sensitivity changed mid-turn (its own page takes the wheel): the carry keeps its share of a
     * tick, so it stays under the new travel and fires no burst. */
    if (units != wh_units) {
        wh_acc = wh_units ? wh_acc * units / wh_units : 0;
        wh_units = units;
    }
    if (d && (d ^ wh_acc) < 0) wh_acc = 0; /* reversed */
    wh_acc = dark_held(&d) ? 0 : wh_acc + d;
    while (wh_acc >= units || wh_acc <= -units) {
        int dir = wh_acc > 0 ? 1 : -1;
        wh_acc -= dir * units;
        wh_tick_at = now;
        wh_since++;
        if (!wheel_mute)
            wheel_post(info, dir > 0 ? KEY_PREV : KEY_NEXT); /* x rising is back, as stock */
    }
    ts[0] = wh_anchor;
}

/* $t9 still holds ts_read, which stock loaded for its jalr; $s1 is the thread's info, which stock
 * hands its poster. tslib_thread_run's touch screen reads stay stock. */
__asm__(".set noreorder\n.globl ringnav_ts_read\nringnav_ts_read:\n"
        "addiu $sp, $sp, -32\nsw $ra, 28($sp)\nsw $a1, 20($sp)\n"
        "jalr $t9\nnop\n"
        "sw $v0, 16($sp)\nlw $a0, 20($sp)\nmove $a1, $v0\n"
        "jal wheel_sample\nmove $a2, $s1\n"
        "lw $v0, 16($sp)\nlw $ra, 28($sp)\njr $ra\naddiu $sp, $sp, 32\n.set reorder\n");
static void *queue(void) { return P(mcl_pdeqplaylist, 0); }
static void *rec_at(int at) {
    void *q = queue();
    return q && at >= 0 && (unsigned)at < deque_size(q) ? deque_at(q, (unsigned)at) : 0;
}
static const char *track_path(void *r) { return r && I(r, REC_TYPE) == 8 ? P(r, REC_PATH) : 0; }
static void close_preload(void) {
    if (M(MCL_PRELOAD) == 1 && M(MCL_FD) != -1) send(M(MCL_FD), "{mcl-closegapless\\null}", 23, 0);
    M(MCL_PRELOAD) = 0;
    M(MCL_PREPOS) = -1;
}

/* Full parent paths, not album tags or browsing context: a mixed queue keeps each book's speed.
 * The path stored beside the value also rejects a hash collision or a damaged preference. */
typedef struct {
    char folder[1024];
    unsigned mode;
} folder_speed;

static int speed_folder(const char *p, char folder[1024]) {
    if (!p || *p != '/') return 0;
    const char *end = strrchr(p, '/');
    unsigned n = (unsigned)(end - p) + 1;
    if (n >= 1024 || !end[1]) return 0;
    memcpy(folder, p, n);
    folder[n] = 0;
    return 1;
}

static void speed_file(char path[80], const char *folder) {
    tk_snprintf(path, 80, "/mnt/data/ringnav-speed-%08x",
                fnv(FNV_SEED, (const unsigned char *)folder));
}

static unsigned speed_read(const char *track) {
    char folder[1024], path[80];
    folder_speed saved;
    if (!speed_folder(track, folder)) return 0;
    speed_file(path, folder);
    return blob_io(path, path, &saved, sizeof saved, 0) && saved.folder[1023] == 0 &&
                   !strcmp(saved.folder, folder) && saved.mode < 4
               ? saved.mode
               : 0;
}

void playback_speed_start(void) {
    g_playspeed_mode = (unsigned char)speed_read(track_path(rec_at(M(MCL_POS))));
}
/* A track's start: its folder's speed, sent to the decoder, which keeps the last track's otherwise.
 */
void playback_track_speed(void) {
    playback_speed_start();
    stock_speed_trampoline(g_playspeed_mode);
}

int ringnav_speed(int mode) {
    folder_speed saved = { { 0 }, 0 };
    char path[80], tmp[84];
    /* player_initconfig re-applies speed when hciplayer reconnects after a disconnect; not a user
     * edit. */
    if (__builtin_return_address(0) == (void *)0x521b0c || (unsigned)mode >= 4) {
        playback_speed_start();
        return stock_speed_trampoline(g_playspeed_mode);
    }
    if (!speed_folder(track_path(rec_at(M(MCL_POS))), saved.folder)) { /* stream: this track only */
        g_playspeed_mode = (unsigned char)mode;
        close_preload();
        return stock_speed_trampoline(mode);
    }
    saved.mode = (unsigned)mode;
    speed_file(path, saved.folder);
    tk_snprintf(tmp, sizeof tmp, "%s.tmp", path);
    if (!blob_io(path, tmp, &saved, sizeof saved, 1)) {
        playback_speed_start();
        toast(tr("Could not save folder speed"));
        return stock_speed_trampoline(g_playspeed_mode);
    }
    g_playspeed_mode = (unsigned char)mode;
    close_preload(); /* an already-open decoder still has the previous speed */
    return stock_speed_trampoline(mode);
}

/* mclStartPlayer and mcl_open_preload copy REC_PATH, whatever the record's type, into a 0x600
 * stack buffer, then expand each } to %0x7d in place, unbounded (player_no_room). */
static int no_room(void *r) { return r && player_no_room(P(r, REC_PATH)); }
/* A local track whose MP4 index would not fit in RAM (mp4_fits) is never opened: the decoder
 * would take the whole device down with it, at boot again through Memory Playback. */
static int
    too_long; /* set where mclStartPlayer runs, maybe off the UI thread; toasted by the poll */
/* The file the player holds: the last one started. A start closes it before it opens the next, yet
 * MemAvailable still counts its index here. The same file again (a CUE book's next chapter) would
 * need room for two, so it starts unchecked; another book is checked with that index given back
 * (mp4_start_fits). A preload, which opens beside the playing file, is checked in full.
 * ponytail: RAM taken since that file's start is not counted; a boot's first start always checks.
 */
static char started[1024];
static void *refused; /* the queue record last refused here, until a start fits (next_song) */
static int index_fits(const char *path) {
    return !path || !strcmp(path, started) || mp4_start_fits(path, started);
}
int playback_start_fits(void) {
    void *r = rec_at(M(MCL_POS));
    refused = r;
    if (no_room(r)) return 0;
    const char *path = track_path(r);
    if (!index_fits(path)) {
        too_long = 1;
        return 0;
    }
    refused = 0;
    tk_snprintf(started, sizeof started, "%s", path ? path : ""); /* a stream: the book is closed */
    return 1;
}

int ringnav_open_preload(void) {
    /* A gapless handoff does not run player_initconfig: reopen at a speed boundary. A track too
     * long to open goes through mclStartPlayer, whose hook declines it. */
    void *r = rec_at(M(MCL_PREPOS));
    const char *path = track_path(r);
    if (no_room(r) || speed_read(path) != g_playspeed_mode || (path && !mp4_fits(path))) {
        M(MCL_PRELOAD) = -1; /* stock's failed attempt: do not rescan on every auto-change tick */
        return 1;
    }
    return stock_open_preload_trampoline();
}
static void release_orders(playback *p, unsigned **keys) {
    free(p->order);
    free(p->cycle);
    free(p->groups);
    free(*keys);
    *keys = 0;
    p->order = p->cycle = 0;
    p->groups = p->ranks = 0;
}
static void release_tables(playback *p, unsigned **keys) {
    release_orders(p, keys);
    free(p->seen);
    free(p->history);
    p->seen = 0;
    p->history = 0;
}
static void release(void) {
    up_next_changed();
    s.next_valid = 0;
    release_tables(&s, &ids);
    s.n = s.hn = s.ahead = s.cursor = s.npend = 0;
    s.resume_key = s.resume_pending = s.resume_wait = s.save_failed = 0;
    unlink(QUEUE_FILE);
    unlink(CHECKPOINT_FILE); /* or it would fit the same queue picked again at the same row */
    s.saved_queue = 0;
    s.dirty = QUEUE_CHANGED;
}
/* The hash finds candidate groups. Compare their actual tags or paths to settle collisions.
 * Link just the first row of each group, using one-based indices so zero means an empty chain. */
typedef struct {
    unsigned head, next;
} group_link;
_Static_assert(sizeof(group_link) <= sizeof(entry), "group links fit in the first order");
static unsigned group_index(group_link *links, queue_row *rows, unsigned i, void *r) {
    const char *path = P(r, REC_PATH) ?: "";
    unsigned key = s.folder ? hash_bytes(FNV_SEED, (const unsigned char *)path, album_dir(path, 0))
                            : album_ident(P(r, REC_ALBUM), P(r, REC_ALBUM_ARTIST), path);
    unsigned *head = &links[key % s.n].head;
    for (unsigned k = *head; k; k = links[k - 1].next) {
        void *first = rows[k - 1].record;
        if (!(s.folder ? folder_cmp(r, first) : album_cmp(r, first))) return k - 1;
    }
    links[i].next = *head;
    *head = i + 1;
    return i;
}
/* Groups in first-occurrence order, then tracks within them. Ties keep their queue order. */
static int group_before(const void *pa, const void *pb) {
    const queue_row *a = pa, *b = pb;
    int d = s.groups[a->ordinal] - s.groups[b->ordinal];
    if (!d) d = track_cmp(a->record, b->record, s.folder);
    return d ? d : (a->ordinal > b->ordinal) - (a->ordinal < b->ordinal);
}
/* xorshift32, seeded once from stock's generator and the tick clock: stock's alone repeats
 * itself between shuffles started close together. */
static unsigned rng __attribute__((section(".scratch")));
unsigned rand_below(unsigned n) {
    if (!rng) rng = ((unsigned)toolsRandnum(0x7fffffff) ^ time_now_ms() * 2654435761u) | 1;
    rng ^= rng << 13;
    rng ^= rng >> 17;
    rng ^= rng << 5;
    return rng % n;
}
static void shuffle(entry *v, unsigned n) {
    for (unsigned i = n; i > 1; --i) {
        unsigned j = rand_below(i);
        entry t = v[i - 1];
        v[i - 1] = v[j];
        v[j] = t;
    }
}
static void make_order(entry *v) {
    unsigned n = s.n;
    if (!s.shuffle) {
        for (unsigned i = 0; i < n; ++i) v[s.ranks[i]] = (entry){ .index = i };
        return;
    }
    if (s.shuffle == 2) {
        /* Songs in Album keeps first-occurrence group order. Set the counts to zero
         * in the same pass, before shuffling the tracks. */
        for (unsigned i = 0; i < n; ++i)
            v[i] = (entry){ .group = s.groups[i], .track = (unsigned short)i };
    } else {
        for (unsigned i = 0; i < n; ++i) v[i] = (entry){ .index = i };
        shuffle(v, n);
        if (s.shuffle == 1) return;

        /* Each group's first queue index picks its place in the permutation. Line up the tracks
         * in track order, or give them a separate draw starting with the first permutation. */
        int songs = s.shuffle == 4;
        for (unsigned i = 0; i < n; ++i) {
            unsigned track = songs ? v[i].index : i;
            entry *e = &v[songs ? i : s.ranks[i]];
            e->track = (unsigned short)track;
            e->group = (unsigned short)v[s.groups[track]].index;
        }
        for (unsigned i = 0; i < n; ++i) v[i].index = 0;
    }
    if (s.shuffle == 2 || s.shuffle == 4) shuffle(v, n);

    /* Stable counting sort by group. The permutation's index words are free for the counts,
     * then the start of each group, finally the play order. A count can reach 65,536, but
     * each destination fits in 16 bits. */
    for (unsigned i = 0; i < n; ++i) ++v[v[i].group].index;
    for (unsigned i = 0, start = 0; i < n; ++i) {
        unsigned count = v[i].index;
        v[i].index = start;
        start += count;
    }
    for (unsigned i = 0; i < n; ++i) v[i].group = (unsigned short)v[v[i].group].index++;
    for (unsigned i = 0; i < n; ++i) v[v[i].group].index = v[i].track;
}
static void history(unsigned at) {
    /* ponytail: keep the last 4096 transitions; use an unbounded disk log if more is needed. */
    if (s.hn == HISTORY_LIMIT) {
        s.resume_key = s.resume_pending = 0;
        --s.hn;
        memmove(s.history, s.history + 1, s.hn * sizeof *s.history);
    }
    s.history[s.hn++] = at;
}
static unsigned track_id(const unsigned char *path, const unsigned char *start) {
    return hash_bytes(fnv(FNV_SEED, path), start, 4);
}
static unsigned rec_id(void *r) {
    return track_id(P(r, REC_PATH), (const unsigned char *)r + REC_CUE_START);
}
/* Group repeat plays one album or folder, the only repeat that reads groups (upcoming). */
static int category_repeat(void) { return s.repeat == 1 || s.repeat == 4; }
/* An edit has already resized the played marks and changed s.n. The rank half of
 * the groups block still starts at the old order length. */
static int queue_tables(playback *p, unsigned **keys, unsigned n, int keep, int grouped) {
    if (!*keys || (unsigned)(p->ranks - p->groups) != n) release_orders(p, keys);
    if (!p->seen || n != p->n) {
        unsigned char *seen = calloc(n + 1, sizeof *seen);
        if (!seen) return 0;
        if (keep && p->seen) memcpy(seen, p->seen, (p->n < n ? p->n : n) * sizeof *seen);
        free(p->seen);
        p->seen = seen;
    } else if (!keep)
        memset(p->seen, 0, n * sizeof *p->seen);
    if (!*keys) {
        /* After a swap either order can hold the grouping sort. A queue_row
         * fits in an entry on the Q2, but may be larger on a 64-bit host. */
        unsigned width = sizeof(queue_row) > sizeof(entry) ? sizeof(queue_row) : sizeof(entry);
        p->order = calloc(n + 1, width);
        p->cycle = calloc(n + 1, width);
        p->groups = calloc(n + 1, 2 * sizeof *p->groups);
        *keys = calloc(n + 1, sizeof **keys);
        if (!p->order || !p->cycle || !p->groups || !*keys) return 0;
        p->ranks = p->groups + n;
    } else if (grouped)
        memset(p->order, 0, n * sizeof(group_link));
    if (!p->history) p->history = calloc(HISTORY_LIMIT, sizeof *p->history);
    return p->history != 0;
}
/* Set up the queue tables before drawing the orders or restoring them from a snapshot. */
static int group_queue(void *q, int keep) {
    up_next_changed();
    s.next_valid = 0;
    unsigned n = q ? deque_size(q) : 0;
    int grouped = s.shuffle != 1 || category_repeat();
    if (n > QUEUE_LIMIT || !queue_tables(&s, &ids, n, keep, grouped)) {
        playback_clear(); /* every caller ends advanced play: no older queue's snapshot stays */
        return 0;
    }
    s.n = n;
    if (!keep) s.hn = s.ahead = 0;
    /* Shuffle Songs needs groups only for group repeat. Otherwise borrow both empty orders
     * for the group lookup and the records. Only modes that keep track order need a sort. */
    queue_row *rows = grouped ? (void *)s.cycle : 0;
    for (unsigned i = 0; i < n; ++i) {
        void *r = deque_at(q, i);
        ids[i] = rec_id(r);
        s.groups[i] = (unsigned short)(rows ? group_index((void *)s.order, rows, i, r) : i);
        if (rows) rows[i] = (queue_row){ r, i };
    }
    if (rows && (!s.shuffle || s.shuffle == 3)) {
        /* An album or folder already in play order needs only the adjacent checks. */
        for (unsigned i = 1; i < n; ++i)
            if (group_before(rows + i - 1, rows + i) > 0) {
                qsort(rows, n, sizeof *rows, group_before);
                break;
            }
        for (unsigned i = 0; i < n; ++i) s.ranks[rows[i].ordinal] = (unsigned short)i;
    }
    s.dirty = QUEUE_CHANGED;
    return 1;
}
/* The first order entry from i on that plays queue index x; s.n when none does. */
static unsigned order_find(unsigned i, unsigned x) {
    while (i < s.n && s.order[i].index != x) ++i;
    return i;
}
/* A pick, edit or mode change starts from the song we're hearing. The entries we walked
 * back over are available again in the new order. Do this before edits remap the indices. */
static void leave_history(void) {
    if (!s.ahead) return;
    while (s.ahead) s.seen[s.history[s.hn + --s.ahead]] = 0;
    unsigned at = s.history[s.hn - 1];
    s.seen[at] = 1;
    s.cursor = order_find(0, at);
    s.next_valid = 0;
}
/* Order entry i moves back to place to, the entries from to on one place later. */
static void move_back(unsigned i, unsigned to) {
    if (i <= to) return;
    entry t = s.order[i];
    memmove(s.order + to + 1, s.order + to, (i - to) * sizeof t);
    s.order[to] = t;
}
/* The next draw overwrites the previous order, so exchange buffers without copying it. */
static void swap_orders(void) {
    entry *old = s.order;
    s.order = s.cycle;
    s.cycle = old;
}
static int rebuild(int keep) {
    if (!group_queue(queue(), keep)) return 0;
    entry *order = s.order, *cycle = s.cycle;
    unsigned n = s.n;
    unsigned char *seen = s.seen;
    unsigned short *groups = s.groups;
    make_order(order);
    unsigned at = (unsigned)M(MCL_POS);
    if (at < n) {
        if (!keep) history(at);
        int pin = keep == 2 || (keep && s.shuffle == 1);
        unsigned current = !s.shuffle ? s.ranks[at] : pin && s.shuffle == 1 ? 0 : order_find(0, at);
        if (s.shuffle >= 2) {
            /* make_order leaves each category in one run. Move only that run and the
             * tracks before it to finish the current category first in a group shuffle. */
            unsigned first = current;
            while (first && groups[order[first - 1].index] == groups[at]) --first;
            if (s.shuffle >= 3 && first) {
                unsigned end = current + 1;
                while (end < n && groups[order[end].index] == groups[at]) ++end;
                unsigned count = end - first;
                memcpy(cycle, order + first, count * sizeof *order);
                memmove(order + count, order, first * sizeof *order);
                memcpy(order, cycle, count * sizeof *order);
                current -= first;
                first = 0;
            }
            if (s.shuffle == 2 || s.shuffle == 4) {
                move_back(current, first);
                current = first;
            }
        }
        if (s.shuffle == 1 && !keep) {
            /* A fresh Shuffle Songs has no played entries to partition. */
            move_back(current, 0);
            s.cursor = 0;
        } else if (pin) {
            /* Shuffle All, and an edit's new order (keep 2: Add to Queue, Play Next, a delete),
             * pin the current occurrence between visited and remaining entries, so nothing
             * unplayed is left behind the cursor. */
            unsigned k = 0;
            for (unsigned i = 0; i < n; ++i)
                if (order[i].index != at && seen[order[i].index]) cycle[k++] = order[i];
            s.cursor = k;
            cycle[k++] = (entry){ .index = at };
            for (unsigned i = 0; i < n; ++i)
                /* NOLINTNEXTLINE(clang-analyzer-security.ArrayBound): order permutes 0..n-1 */
                if (order[i].index != at && !seen[order[i].index]) cycle[k++] = order[i];
            swap_orders();
        } else {
            s.cursor = current;
            for (unsigned i = 0; i < current; ++i) seen[order[i].index] = 1;
        }
        seen[at] = 1;
    } else if (s.cursor >= n) /* the playing last row deleted: the cursor stays inside the order */
        s.cursor = n ? n - 1 : 0;
    /* Draw the following cycle on commit, never in the preload/peek path. With Shuffle Off
     * only an edit's pin (keep 2) has changed the order since the draw. */
    if (s.shuffle || keep == 2)
        make_order(s.cycle);
    else
        memcpy(s.cycle, s.order, n * sizeof *s.cycle);
    return 1;
}
/* Stock's own queue edit (View Queue's delete) takes entries out behind advanced play, so its
 * indices name other tracks or none. On the UI thread they follow: the entries left keep their seen
 * marks, history and Play Next places, shifted down as playback_insert shifts them up, and the
 * order is drawn again over them, as an insert's is. Anything but a deletion (or no memory) takes a
 * new order over the queue, as a new load gets, Play Next and the history gone. Off the UI thread
 * (headset keys, a natural change) it returns 1 and the caller takes stock's way this once; the
 * next UI pass follows. Only a size change is seen: a delete always makes one. */
static int follow_removal(unsigned removed) {
    if (!s.active) return 0;
    unsigned m = queue() ? deque_size(queue()) : 0, j = 0, k = 0;
    if (m == s.n) return 0;
    if (pthread_self() != ui_thread) return 1;
    leave_history();
    close_preload();
    /* An app names the exact occurrence, even between identical rows. For stock's
     * unobserved deletes, match the survivors in order. Either rebuild replaces ids. */
    unsigned *map = m < s.n ? ids : 0;
    if (map && m + 1 == s.n && removed < s.n) {
        for (unsigned i = 0; i < s.n; ++i) map[i] = i == removed ? ~0u : j++;
    } else if (map) {
        unsigned key = m ? rec_id(deque_at(queue(), 0)) : 0;
        for (unsigned i = 0; i < s.n; ++i) {
            if (j < m && key == map[i]) {
                map[i] = j++;
                if (j < m) key = rec_id(deque_at(queue(), j));
            } else
                map[i] = ~0u;
        }
    }
    if (!map || j != m) {
        s.npend = 0;
        s.active = rebuild(0);
        return 0;
    }
    /* A deletion only moves survivors towards the front. */
    for (unsigned i = 0; i < s.n; ++i)
        if (map[i] != ~0u) s.seen[map[i]] = s.seen[i];
    for (unsigned i = 0; i < s.hn; ++i)
        if (s.history[i] < s.n && map[s.history[i]] != ~0u) s.history[k++] = map[s.history[i]];
    s.hn = k;
    k = 0;
    for (unsigned i = 0; i < s.npend; ++i)
        if (s.pend[i] < s.n && map[s.pend[i]] != ~0u) s.pend[k++] = map[s.pend[i]];
    s.npend = k;
    s.n = m;
    unsigned at = (unsigned)M(MCL_POS);
    /* the playing entry gone, stock's position names the one after it: Previous comes back here */
    if (at < m && (!s.hn || s.history[s.hn - 1] != at)) history(at);
    s.active = rebuild(2); /* 2: an edit, the played entries stay first */
    return 0;
}
static int follow_queue(void) { return follow_removal(~0u); }
int playback_option(int kind) {
    return kind == 0   ? (s.active ? s.shuffle : 0)
           : kind == 1 ? (s.active ? s.repeat : 2)
                       : s.folder;
}
static int set_option(int kind, int value, int keep_stock) {
    if (kind < 0 || kind > 2 || value < 0 || value >= (kind == 0 ? 5 : kind == 1 ? 6 : 2)) return 0;
    if (s.active && playback_option(kind) == value) return 1;
    leave_history();
    if (!s.active) {
        /* Start with both settings in place. An ordered rebuild before enabling Shuffle
         * would mark every row before the playing one as already played. */
        s.repeat = keep_stock ? playback_shown(1) : 2;
        s.shuffle = keep_stock ? playback_shown(0) : 0;
        s.folder = 0;
    }
    if (kind == 0)
        s.shuffle = value;
    else if (kind == 1)
        s.repeat = value;
    else
        s.folder = value;
    close_preload();
    s.npend = 0;
    s.active = rebuild(s.active);
    playback_save();
    return s.active;
}
int playback_set(int kind, int value) { return set_option(kind, value, 0); }
int playback_set_shown(int kind, int value) { return set_option(kind, value, 1); }
/* Shuffle Albums (folder 0) or Folders over all. Draw directly from the Library's list.
 * Now Playing loads it synchronously, once, at the first track drawn. Until then the tables
 * are inactive: the player still has the previous queue. Return 0 for an empty list or one
 * too large to shuffle. Require Output has its own message. */
int playback_groups(void *all, int folder) {
    unsigned n = deque_size(all);
    if (!n || n > QUEUE_LIMIT) return 0;
    if (check_forbid_play_no_headset(0)) return 1;
    playback_pick_begin();
    playback_clear();
    /* Restoring the mode after Shuffle Songs clears the tables. Do it before the draw. */
    if (unshuffle) config_playmode(playback_unshuffle(), 1);
    s.folder = folder;
    s.shuffle = 3;
    s.repeat = 2;
    if (!group_queue(all, 0)) {
        playback_pick_end();
        return 0;
    }
    make_order(s.order);
    make_order(s.cycle);
    s.grouping = 1;
    play_folder(all, (int)s.order[0].index, 0xf001);
    s.grouping = 0;
    playback_pick_end();
    if (s.active)
        playback_save();
    else if (s.order)
        release(); /* no load: the output disappeared or Now Playing couldn't open */
    return 1;
}
/* The mode Shuffle Songs replaces: the one it already would restore, else the current one. Taken
 * before its own mode change and load, so neither forgets nor restores it. */
int playback_unshuffle(void) {
    int mode = unshuffle ? unshuffle - 1 : M(MCL_MODE);
    unshuffle = 0;
    return mode;
}
/* Shuffle Songs: stock's shuffle draws each next at random, so it has no order for Up Next. Take
 * the loaded queue over as advanced Shuffle Songs, Repeat All, as stock's never ends. */
int playback_shuffle(int mode) {
    unshuffle = mode == 2 ? 0 : mode + 1;
    s.shuffle = 1;
    s.repeat = 5;
    s.folder = 0;
    s.npend = 0;
    close_preload();
    s.active = rebuild(0);
    playback_save();
    return s.active;
}
/* A card app's playnext needs a play order for playback_move. Stock Shuffle drawing each next
 * at random has none, so it becomes Shuffle Songs here (playback_shuffle, the mode to restore
 * kept). ponytail: the new order is fresh, so songs stock's shuffle already played can come round
 * again. Mark those missing from MCL_POOL seen if that matters. */
int playback_listable(void) {
    if (s.active) return s.shuffle != 0;
    return M(MCL_MODE) == 2 && playback_shuffle(playback_unshuffle());
}
/* The pending Play Next list: queue indices, the head plays first. */
static unsigned pend_find(unsigned x) {
    unsigned k = 0;
    while (k < s.npend && s.pend[k] != x) ++k;
    return k;
}
/* x to the front, out of its old place if listed; a full list drops its last entry. */
static void pend_front(unsigned x) {
    unsigned k = pend_find(x);
    if (k == s.npend) {
        if (s.npend == PEND_LIMIT) --s.npend;
        k = s.npend++;
    }
    for (; k > 0; --k) s.pend[k] = s.pend[k - 1];
    s.pend[0] = x;
}
/* Takes x off the list if listed; returns whether it was. */
static int pend_take(unsigned x) {
    unsigned k = pend_find(x);
    if (k == s.npend) return 0;
    for (--s.npend; k < s.npend; ++k) s.pend[k] = s.pend[k + 1];
    return 1;
}
/* The indices that play after this track, in order, ignoring the single-song rules. Peek has no
 * side effects, RNG or history writes. */
static unsigned upcoming(unsigned *out, unsigned max) {
    unsigned at = (unsigned)M(MCL_POS), k = 0;
    if (!s.active || at >= s.n) return 0;
    int category = category_repeat();
    k = s.ahead < max ? s.ahead : max;
    if (k) memcpy(out, s.history + s.hn, k * sizeof *out);
    /* Play Next's list follows the return trip; the order walk below skips its members. */
    for (unsigned j = 0; j < s.npend && k < max; ++j) {
        unsigned x = s.pend[j];
        if (!category || s.groups[x] == s.groups[at]) out[k++] = x;
    }
    for (unsigned i = s.cursor + 1; i < s.n && k < max; ++i) {
        unsigned x = s.order[i].index;
        if (!s.seen[x] && (!category || s.groups[x] == s.groups[at]) && pend_find(x) == s.npend)
            out[k++] = x;
    }
    if (s.repeat < 3) return k;
    /* the next pass after the order runs out: the cycle, wrapped */
    for (unsigned i = 0; i < s.n && k < max; ++i) {
        unsigned x = s.cycle[i].index;
        if (!category || s.groups[x] == s.groups[at]) out[k++] = x;
    }
    return k;
}
/* Up Next: what an automatic next plays after this track. Repeat Song and Play One Song have none,
 * as a natural end has none. */
unsigned playback_upcoming(unsigned *out, unsigned max) {
    return s.repeat == 0 || s.repeat == 3 ? 0 : upcoming(out, max);
}
/* Manual next bypasses single-song rules. */
int playback_successor(int automatic) {
    unsigned at = (unsigned)M(MCL_POS), x;
    if (!automatic) return upcoming(&x, 1) ? (int)x : -1;
    if (!s.next_valid || s.next_pos != at) {
        s.next_value = s.repeat == 0                           ? -1
                       : s.repeat == 3 && s.active && at < s.n ? (int)at
                       : upcoming(&x, 1)                       ? (int)x
                                                               : -1;
        s.next_pos = at;
        s.next_valid = 1;
    }
    return s.next_value;
}
/* A Play Next pick plays now: its order entry moves immediately after the cursor, leaving other
 * order intact, even when the order sorted it before the cursor (already marked seen). */
static void play_now(unsigned next) {
    unsigned i = order_find(0, next);
    if (i < s.cursor) {
        entry t = s.order[i];
        memmove(s.order + i, s.order + i + 1, (s.cursor - i) * sizeof t);
        s.order[s.cursor] = t;
        --s.cursor;
    } else if (i > s.cursor && i < s.n) {
        move_back(i, s.cursor + 1);
    }
    s.seen[next] = 0;
    s.dirty = QUEUE_CHANGED;
}
/* A skip can wait up to five seconds. Never defer a pending queue edit. */
static void place_changed(void) {
    s.next_valid = 0;
    if (s.dirty != QUEUE_CHANGED) s.dirty = PLACE_CHANGED;
}
/* replay: Repeat Song's own replay at a song's end, which stays in its round.
 * ponytail: a manual Next at a round's end may start a new round with the playing song, which plays
 * once more, as under Repeat All; skipping it needs upcoming and the preload to agree */
static void commit(unsigned next, int replay) {
    s.resume_key = s.resume_pending = 0;
    if (s.ahead && s.history[s.hn] == next) {
        ++s.hn;
        --s.ahead;
        place_changed();
        return;
    }
    if (pend_take(next)) {
        /* Previous can land on a song still held to play next: it plays again in this round. */
        replay |= next == (unsigned)M(MCL_POS);
        play_now(next);
    }
    unsigned i = order_find(s.cursor + 1, next), from = s.cursor + 1;
    if ((i == s.n || s.seen[next]) && !replay) {
        swap_orders();
        memset(s.seen, 0, s.n * sizeof *s.seen);
        make_order(s.cycle);
        i = order_find(0, next);
        from = 0; /* a new round: what it draws ahead of the pick was jumped over */
        s.dirty = QUEUE_CHANGED;
    }
    if (i < s.n) {
        /* Shuffle Off / Songs in Album: the entries jumped over stay skipped, so behind the cursor
         * means seen (an edit's rebuild(2) relies on it). A group shuffle's pick leaves them owed:
         * Previous gives them back.
         * ponytail: so an edit later plays a same-album one after the pick. */
        if (s.shuffle == 0 || s.shuffle == 2)
            for (unsigned j = from; j < i; ++j) s.seen[s.order[j].index] = 1;
        s.cursor = i;
    }
    s.seen[next] = 1;
    /* Shuffle can draw the same entry on both sides of a round boundary. As with the
     * Shuffle button, Previous goes to the preceding distinct entry. */
    if (!s.shuffle || s.repeat != 5 || s.n == 1 || !s.hn || s.history[s.hn - 1] != next)
        history(next);
    place_changed();
}
/* player_start_queue: stock's View Queue row (and its queue delete, DLNA and URL plays) start queue
 * index at. In advanced play the pick is committed first: a shuffle's through Play Next's path, so
 * the order carries on after it and it neither plays again later in the pass nor drops the tracks
 * it jumped; an ordered queue's in place, so the tracks after it follow. A pick inside a pending
 * Play Next takes only its entry off the list, the rest stay pending. */
#define VIEW_QUEUE_RET 0x53e818 /* playerqueue_row_on_click: View Queue's row, past its checks */
int ringnav_start_queue(int at) {
    unsigned x = (unsigned)at;
    follow_queue();
    if (__builtin_return_address(0) == (void *)VIEW_QUEUE_RET && x == (unsigned)M(MCL_POS) &&
        playback_keeps(queue(), at)) {
        playback_np();
        return 1;
    }
    if (s.active && x < s.n && x != (unsigned)M(MCL_POS) && queue() && deque_size(queue()) == s.n) {
        close_preload();
        leave_history();
        if (s.shuffle == 1 && pend_find(x) == s.npend) play_now(x);
        commit(x, 0);
    }
    if (playback_stock_shuffle()) {
        heard_step();
        if (x != (unsigned)M(MCL_POS)) back_to = 0;  /* a pick isn't the last Previous again */
        if (at == shuffle_forced()) queue_force(-1); /* Play Next's song, picked by hand */
    }
    return stock_start_queue_trampoline(at);
}
/* playback_groups' own start (s.grouping): Now Playing's load of the queue it has just grouped and
 * ordered, at the order's first track. Its tables stand, started as rebuild(0) would start them
 * there (that track leads its group, which comes first), so the library is not grouped again. Any
 * other queue (an entry's path or CUE start, its id, differs), size or position rebuilds. */
static int keep_drawn(void) {
    unsigned at = (unsigned)M(MCL_POS);
    if (!queue() || deque_size(queue()) != s.n || s.order[0].index != at) return 0;
    for (unsigned i = 0; i < s.n; ++i)
        if (rec_id(deque_at(queue(), i)) != ids[i]) return 0;
    memset(s.seen, 0, s.n * sizeof *s.seen);
    s.seen[at] = 1;
    s.cursor = s.hn = s.ahead = 0;
    history(at);
    s.next_valid = 0;
    s.dirty = QUEUE_CHANGED;
    return 1;
}
/* Home destroys its temporary list after player_start (0x538808). For a large restore, let
 * stock initialise the player and pool with an empty list, then transfer the songs from the
 * back of the temporary list to the front of the queue. Only one row is ever held twice. */
static void *transfer __attribute__((section(".scratch")));
static int load_restore(void *q, int at, int type) {
    void *pool = P(MCL_POOL, 0);
    if (!pool || !queue() || q == queue()) return stock_load_trampoline(q, at, type);
    void *empty = song_list();
    int result = stock_load_trampoline(empty, at, type);
    deque_destroy(empty);
    unsigned n = deque_size(q);
    for (unsigned i = 0; i < n; ++i) {
        _deque_push_front(queue(), deque_at(q, n - 1 - i));
        deque_pop_back(q);
        _deque_push_back(pool, (int)i);
    }
    return result;
}
int ringnav_load(void *q, int at, int type) {
    ++playback_loads;
    app_fav_load(); /* tidal.c: an app song's heart isn't the new queue's */
    int move = s.restoring && transfer && q == transfer;
    transfer = 0;
    if (s.restoring == RESTORE_HOME_LOAD && !move) type = M(MCL_TYPE);
    close_preload();
    /* After Shuffle Songs, before stock loads; ringnav_mode's playback_clear ends its shuffle. */
    if (unshuffle && !s.restoring) config_playmode(playback_unshuffle(), 1);
    int result = move ? load_restore(q, at, type) : stock_load_trampoline(q, at, type);
    albumskip_loaded(queue(), type);
    heard.n = heard.ahead = back_to = 0;
    queue_force(s.restoring == RESTORE_HOME_LOAD && !s.active && s.npend ? (int)s.pend[0] : -1);
    if (s.restoring == RESTORE_HOME_LOAD)
        s.restoring = RESTORE_NONE;
    else if (!s.restoring) {
        press_stamp(); /* a list pick, after stock's load names the queue's type */
        s.added = 0;
        s.resume_key = s.resume_pending = 0;
        s.npend = 0;
        /* Shuffle Albums/Folders end with any other queue; a repeat or Shuffle track mode carries
         * on */
        int drawn = s.grouping && s.order;
        if ((drawn || (s.active && s.shuffle < 3)) && local_class(type))
            s.active = (drawn && keep_drawn()) || rebuild(0);
        else {
            s.active = 0;
            release();
        }
    }
    return result;
}
extern void ringnav_read_artistype(void);
/* config_init applies the saved mode before the Home page can restore the queue; Artists is read
 * here too, as stock reads it only when a Library list or artist page opens, and Night Shift's
 * setting, so no paint reads one (nightshift.c night_paint); and Crossfade's Gapless, saved
 * before config_init loads it (xfade_boot). */
int ringnav_bootmode(int mode, int notify) {
    /* The return slot's mode and pool lasted only for the previous session. Reclaim its
     * flash copy and any unfinished writes, leaving Memory Playback's files alone. */
    unlink(PREVIOUS_BIG);
    unlink(PREVIOUS_BIG ".new");
    unlink(PREVIOUS_BIG ".tmp");
    peq_boot();
    ringnav_read_artistype();
    night_on();
    xfade_boot();
    s.restoring = RESTORE_APPLYING;
    int result = config_playmode(mode, notify);
    s.restoring = RESTORE_NONE;
    return result;
}
void playback_clear(void) {
    /* Stock keeps a preload when selecting List Play; an advanced repeat preload may wrap. */
    if (s.active) close_preload();
    s.active = 0;
    release();
}
int ringnav_mode(int mode) {
    /* player_initconfig re-applies the saved mode when hciplayer reconnects after a disconnect
     * (never on the first connection at boot): not a choice, so advanced play stays. */
    int initconfig = __builtin_return_address(0) == (void *)INITCONFIG_MODE_RET;
    /* A new hciplayer has no filter: peq_chain attaches again. With the EQ on, player_initconfig's
     * own set_equalizer_value (0x521b28, before this call) has put it in already. */
    if (initconfig && !g_equalizer_flag) peq_chained = 0;
    if (s.restoring || initconfig) return stock_mode_trampoline(mode);
    unshuffle = 0; /* a mode choice outlasts Shuffle Songs */
    heard.n = heard.ahead = back_to = 0;
    /* Stock Shuffle (2) on Shuffle Albums/Folders keeps the groups; any other mode ends them. */
    if (!(s.active && s.shuffle >= 3 && mode == 2)) playback_clear();
    return stock_mode_trampoline(mode);
}
/* List Play on a library queue's last track. Stock stops there at a natural end, but its manual
 * Next wraps to the first track (player_change_music, without mclNextSong); both stop instead. */
static int list_end(void) {
    return M(MCL_MODE) == 0 && (M(MCL_TYPE) & 0xf000) == 0xf000 && queue() && M(MCL_POS) >= 0 &&
           (unsigned)M(MCL_POS) + 1 == deque_size(queue());
}
unsigned auto_nexts __attribute__((section(".scratch"))); /* tracks that ended by themselves */
static int heard_play(int next) {
    if (next) {
        ++heard.n;
        ++heard.count;
        --heard.ahead;
    } else {
        if (heard.n < 2) return 1;
        --heard.n;
        --heard.count;
        ++heard.ahead;
    }
    close_preload();
    M(MCL_POS) = back_at = (int)heard.idx[heard.n - 1];
    back_to = heard.ahead ? (int)heard.idx[heard.n] + 1 : 0;
    return mclStartPlayer();
}
static int next_song(int automatic) {
    auto_nexts += automatic != 0;
    /* Repeat One starts its track again at a natural change: one playback_start_fits refused would
     * be tried again at once, and again. From it, the change moves on as Next does. */
    int stuck = automatic && refused && refused == rec_at(M(MCL_POS));
    if (follow_queue() || !s.active) {
        if (playback_stock_shuffle()) {
            heard_step(); /* also count two skips between display updates */
            if (heard.ahead && shuffle_forced() < 0) return heard_play(1);
        }
        if (list_end()) {
            close_preload();
            if (automatic && albumskip_next()) return mclStartPlayer(); /* Album Skip */
            mclStop();
            return -1;
        }
        return stock_next_trampoline(automatic && !(stuck && M(MCL_MODE) == 1));
    }
    if (stuck && s.repeat == 3) automatic = 0;
    int next = playback_successor(automatic);
    if (next < 0) {
        close_preload();
        /* Album Skip, with shuffle and repeat set back to Off: List Play */
        if (automatic && !s.shuffle && s.repeat == 2 && list_end() && albumskip_next())
            return mclStartPlayer();
        mclStop();
        return -1;
    }
    commit((unsigned)next, automatic && s.repeat == 3);
    if (automatic && M(MCL_PRELOAD) == 1 && M(MCL_PREPOS) == next)
        return stock_next_trampoline(automatic); /* stock consumes the preloaded decoder */
    close_preload();
    M(MCL_POS) = next;
    return mclStartPlayer();
}
/* A natural change (mclAutoChange's, its only automatic caller) forgets the last press and stamps
 * nothing: a Folder Skip's rollover loads its next folder in here (on_player_autochange,
 * ringnav_load). */
int ringnav_next(int automatic) {
    if (!automatic) return next_song(0);
    press_forget();
    press_natural = 2; /* 2: start_mute's too, 1 being the other natural starts */
    int result = next_song(1);
    press_natural = 0;
    return result;
}
int playback_back(void) {
    int to = back_to - 1;
    back_to = 0;
    return to >= 0 && M(MCL_POS) == back_at && queue() && (unsigned)to < deque_size(queue()) ? to
                                                                                             : -1;
}
int ringnav_prev(void) {
    if (follow_queue() || !s.active) {
        if (playback_stock_shuffle() && heard.n) {
            heard_step();
            if (heard.size > 1) return heard_play(0);
        }
        int left = M(MCL_POS), result = stock_prev_trampoline();
        back_to = M(MCL_MODE) == 2 && M(MCL_POS) != left ? left + 1 : 0;
        back_at = M(MCL_POS);
        return result;
    }
    /* the playing entry deleted with none after it: back to the one before, which history ends on
     */
    unsigned gone = (unsigned)M(MCL_POS) >= s.n;
    if (s.hn < 2 - gone) return 1;
    s.resume_key = s.resume_pending = 0;
    s.hn -= !gone;
    unsigned at = s.history[s.hn - 1];
    close_preload();
    unsigned left = (unsigned)M(MCL_POS);
    M(MCL_POS) = (int)at;
    if (s.repeat == 5 && !gone) {
        /* Repeat All can visit a row more than once across rounds. Keep both orders at
         * the point we left and walk the history in either direction, as in stock Shuffle. */
        ++s.ahead;
    } else {
        if (!gone) s.seen[left] = 0;
        unsigned i = order_find(0, at);
        /* A change of order can put the previous entry past the track left. */
        if (i < s.n && i > s.cursor) {
            move_back(i, s.cursor);
            i = s.cursor;
            s.dirty = QUEUE_CHANGED;
        }
        if (i < s.n) s.cursor = i;
        s.seen[at] = 1;
    }
    place_changed();
    return mclStartPlayer();
}
/* Would this manual Next/Prev start the playing file again? With more tracks stock moves on, Repeat
 * One too, so outside advanced play a one-track queue does, unless Folder Skip leaves it for a
 * sibling folder (never an M3U's) or List Play's Next stops it. Shuffle's Previous goes back to its
 * last position before any folder, here this track. ponytail: stock Shuffle's pool can also redraw
 * the playing track, and Folder Skip with no sibling wraps; neither can be told before the press.
 */
static int change_restarts(int next) {
    int at = M(MCL_POS);
    if (s.active)
        return next ? playback_successor(0) == at : s.hn >= 2 && (int)s.history[s.hn - 2] == at;
    if (!queue() || deque_size(queue()) != 1 || (next && list_end())) return 0;
    if (M(MCL_TYPE) != 1 || !*(volatile unsigned char *)MCL_JUMPFOLDER || mclGetPlayM3uFlag())
        return 1;
    return !next && M(MCL_MODE) == 2 && !M(MCL_LASTPOS);
}
/* Shuffle (0) or Repeat (1) as a local queue plays: with advanced play off, what stock's Play Mode
 * does (List Play, Repeat One, Shuffle, which never ends, and Repeat All). */
int playback_shown(int kind) {
    if (s.active || !local_class(M(MCL_TYPE))) return playback_option(kind);
    int mode = M(MCL_MODE);
    if (kind == 0) return mode == 2;
    return mode == 1 ? 3 : mode == 2 || mode == 3 ? 5 : 2;
}
/* A press that would restart a track holding a place only asks; a second of the same key within
 * RESTART_ASK_MS goes ahead, and resume_poll forgets the place as for any move to the start.
 * Another key asks again and arms for itself, so Previous can't confirm what a stray Next asked. */
#define RESTART_ASK_MS 3000
static unsigned restart_at;
static int restart_key; /* change_music's next: 0 Previous, 1 Next */
static int restart_ask; /* set here, maybe off the UI thread; toasted by the poll */
int restart_armed(int key) {
    return restart_at && restart_key == key &&
           (unsigned)time_now_ms() - restart_at <= RESTART_ASK_MS;
}
static int restart_refused(int key, int restarts) {
    if (!restarts) return restart_at = 0;
    unsigned now = (unsigned)time_now_ms();
    if (restart_armed(key)) {
        resume_restart();
        return restart_at = 0;
    }
    restart_at = now | !now; /* never 0, no press yet */
    restart_key = key;
    return restart_ask = 1;
}
/* On a podcast, playing or paused, Next goes PODCAST_FWD_S on and Previous PODCAST_BACK_S back
 * within the episode; another episode is a pick from its list, or this one's end. Stock's seek
 * waits for the player's time to move, so quick presses add up, and starts a paused track, as its
 * Previous does. Returns 1 when it skipped. */
#define PODCAST_FWD_S 30
#define PODCAST_BACK_S 15
static int podcast_skip(int next) {
    unsigned pos = (unsigned)M(MCL_POS);
    if (!local_class(M(MCL_TYPE)) || !queue() || pos >= deque_size(queue()) ||
        !podcast(P(deque_at(queue(), pos), REC_PATH)))
        return 0;
    int now = -1, total = 0;
    player_playtime_and_length(&now, &total);
    if (now < 0) return 0; /* stopped */
    int to = now + (next ? PODCAST_FWD_S : -PODCAST_BACK_S);
    if (total > 0 && to >= total) to = total - 1;
    player_seek_time(to < 0 ? 0 : to);
    return 1;
}
/* Manual Next/Prev (player_change_music). List Play stops at a library queue's end, as above. At
 * queue index 0 or n-1 stock wraps or loads a sibling folder itself; in Repeat All without Folder
 * Skip every branch calls mclNextSong(0)/mclPrevSong, so advanced order applies. MCL_MODE is
 * written directly: mclSetPlayMode would end advanced play. */
static int change_music(int next) {
    headset_manual();
    /* Stock's skip past a file it can't play is automatic: it moves on, and never asks. */
    if (!press_natural && podcast_skip(next)) return 0;
    if (!press_natural &&
        restart_refused(next, (local_class(M(MCL_TYPE)) && resume_held()) && change_restarts(next)))
        return 0; /* the caller toasts -1 (no storage) and -5 */
    press_stamp();
    if (playback_stock_shuffle()) {
        heard_step();
        /* With just one track, keep stock's restart and Folder Skip paths. */
        heard.walking = heard.size > 1 && (!next || (heard.ahead && shuffle_forced() < 0));
    }
    if (!s.active && !heard.walking) {
        if (!next || !list_end()) return stock_change_trampoline(next);
        ringnav_next(0); /* stops */
        return 0;        /* the caller toasts -1 (no storage) and -5 */
    }
    volatile unsigned char *skip = (volatile unsigned char *)MCL_JUMPFOLDER;
    int mode = M(MCL_MODE);
    unsigned char was = *skip;
    M(MCL_MODE) = 3;
    *skip = 0;
    int result = stock_change_trampoline(next);
    M(MCL_MODE) = mode;
    *skip = was;
    heard.walking = 0;
    return result;
}
/* on_wm_timer_dialog's skip past a file it can't play (jalr player_next_music, 0x4f555c, which
 * tail-branches here with ra restored) is the only Next nobody pressed; its Folder Skip load stamps
 * nothing either. */
#define UNPLAYABLE_NEXT_RET 0x4f5564
int ringnav_change(int next) {
    press_natural = __builtin_return_address(0) == (void *)UNPLAYABLE_NEXT_RET;
    int result = change_music(next);
    press_natural = 0;
    return result;
}
/* A user's seek stamps: a scrub or chapter (player_seek_time; Resume Songs' jump goes past this
 * hook) and Previous restarting the track. A-B Repeat and a phone call mclSetSeek themselves. */
int ringnav_seek_time(int sec) {
    press_stamp();
    return stock_seek_time_trampoline(sec);
}
/* player_prev_music's first move, its only caller, on anything playing or paused: past 10 s stock
 * seeks to the track's start and returns 1, in any queue and mode, without reaching
 * player_change_music. A refusal and a podcast's skip return 1 too, so they go no further. Under
 * 11 s stock returns 0 and Previous changes track. */
int ringnav_seek_start(void) {
    if (podcast_skip(0)) return 1;
    int restarts = player_playtime() > 10;
    if (restart_refused(0, restarts && (local_class(M(MCL_TYPE)) && resume_held()))) return 1;
    if (restarts) press_stamp();
    return stock_seek_start_trampoline();
}
/* Is q's entry at the file playing or paused, the same CUE track, on a track holding a place? */
int playback_keeps(void *q, int at) {
    unsigned pos = (unsigned)M(MCL_POS);
    if (mclGetPlayStatus() == 1 || !(local_class(M(MCL_TYPE)) && resume_held()) || !q || !queue() ||
        (unsigned)at >= deque_size(q) || pos >= deque_size(queue()))
        return 0;
    void *ra = deque_at(q, (unsigned)at), *rb = deque_at(queue(), pos);
    const char *a = P(ra, REC_PATH), *b = P(rb, REC_PATH);
    return a && b && !strcmp(a, b) && I(ra, REC_CUE_START) == I(rb, REC_CUE_START) &&
           I(ra, REC_CUE_END) == I(rb, REC_CUE_END);
}
/* Now Playing, as on_backplay_click opens it, class 0xff: a pick means play this, so a paused file
 * goes on. Its Play waits for the DAC by itself (dac_resume), so no stamp. */
void playback_np(void) {
    static const int context[4] = { 0, 0, 0xff, 2 };
    navigator_switch_to_with_context("playing_page", context, 0);
    if (mclGetPlayStatus() == 3) player_play_pause();
}
/* Picks of the playing file reach player_start from each of these; none reads its result. */
#define PAGE_PICK_RET 0x542034      /* playing_page_init, which opens Now Playing itself */
#define ALBUM_PLAY_RET 0x4a9930     /* the album page's play (0x4a9830), which stays on its page */
#define ALBUMINFO_PLAY_RET 0x4ac178 /* a song list's Play All (localmusic_songs_play_all) */
/* The same row of the same list: nothing starts. SyncLink's (0x529f84, 0x52a174), off the UI
 * thread, stays silent, the track playing on. From another list stock loads it, and the poll goes
 * back to the place. Not a press: an app's .play (press_natural), Shuffle Albums' load, DLNA and
 * online. An album's Play All then opens Now Playing, as a song's row does. */
int ringnav_player_start(void *q, int at, int cls, int mode) {
    void *from = __builtin_return_address(0);
    if (!press_natural && !s.grouping && local_class(cls) && playback_keeps(q, at)) {
        if (at != M(MCL_POS) || deque_size(q) != deque_size(queue()) || cls != M(MCL_TYPE))
            resume_return();
        else {
            if (from == (void *)ALBUM_PLAY_RET || from == (void *)ALBUMINFO_PLAY_RET)
                playback_np();
            else if (from == (void *)PAGE_PICK_RET && mclGetPlayStatus() == 3)
                player_play_pause();
            return 1;
        }
    }
    int pick = !s.restoring && !press_natural && !s.grouping && local_class(cls) && q &&
               q != queue() && (unsigned)at < deque_size(q);
    if (pick) playback_pick_begin();
    int result = stock_player_start_trampoline(q, at, cls, mode);
    if (pick) playback_pick_end();
    if (from == (void *)ALBUM_PLAY_RET) playback_np();
    return result;
}
int playback_group_skip(int forward) {
    if (!s.active && !playback_set(2, s.folder)) return 0;
    unsigned at = (unsigned)M(MCL_POS), next = s.n;
    if (at >= s.n) return 0;
    unsigned group = s.groups[at];
    if (forward) {
        /* Follow the same route as Next. An album skip with nowhere to go leaves it intact. */
        for (unsigned i = 0; i < s.ahead; ++i) {
            unsigned x = s.history[s.hn + i];
            if (s.groups[x] != group) {
                next = x;
                break;
            }
        }
        for (unsigned i = s.cursor + 1; next == s.n && i < s.n; ++i)
            if (!s.seen[s.order[i].index] && s.groups[s.order[i].index] != group) {
                next = s.order[i].index;
                break;
            }
        /* ponytail: a next round drawn to begin with this group skips it for that round
         * (docs/internals.md) */
        if (next == s.n && s.repeat >= 3)
            for (unsigned i = 0; i < s.n; ++i)
                if (s.groups[s.cycle[i].index] != group) {
                    next = s.cycle[i].index;
                    break;
                }
        if (next == s.n) return 0;
        leave_history();
        for (unsigned i = 0; i < s.n; ++i)
            if (s.groups[i] == group) s.seen[i] = 1;
        if (s.npend) s.dirty = QUEUE_CHANGED;
        s.npend = 0;
        commit(next, 0);
    } else {
        unsigned h = s.hn;
        while (h && s.groups[s.history[h - 1]] == group) --h;
        if (!h) return 0;
        leave_history();
        group = s.groups[s.history[h - 1]];
        unsigned left = s.cursor;
        for (unsigned i = 0; i < s.n; ++i)
            if (s.groups[s.order[i].index] == group) {
                next = s.order[i].index;
                s.cursor = i;
                break;
            }
        if (next >= s.n) return 0;
        /* As Previous: drawn since (a new round, a Shuffle or Repeat change), the group can lie
         * past the track left; it moves in front of it, so the groups between still play. A plain
         * ordered Repeat All round can already wrap from the last group to the first. */
        int wrap = !s.shuffle && s.repeat == 5 && !left &&
                   s.groups[s.order[s.n - 1].index] == group && s.cycle[0].index == at;
        if (s.cursor > left && !wrap) {
            /* A queue edit can split a group. Collect its tracks in the spare half
             * of the order, then the displaced tracks, preserving both orders. */
            unsigned to = left, end = s.cursor;
            for (unsigned i = s.cursor; i < s.n; ++i) {
                unsigned x = s.order[i].index;
                if (s.groups[x] == group) {
                    s.order[to++].track = (unsigned short)x;
                    end = i + 1;
                }
            }
            for (unsigned i = left; i < end; ++i) {
                unsigned x = s.order[i].index;
                if (s.groups[x] != group) s.order[to++].track = (unsigned short)x;
            }
            for (unsigned i = left; i < end; ++i) s.order[i].index = s.order[i].track;
            s.cursor = left;
        }
        for (unsigned i = 0; i < s.n; ++i)
            if (s.groups[i] == group) s.seen[i] = 0;
        s.hn = h;
        history(next);
        s.seen[next] = 1;
        s.npend = s.resume_key = s.resume_pending = 0;
        s.next_valid = 0;
        s.dirty = QUEUE_CHANGED;
    }
    close_preload();
    M(MCL_POS) = (int)next;
    press_stamp();
    mclStartPlayer();
    playback_save();
    return 1;
}
int ringnav_preload(void) {
    if (!s.active) return stock_preload_trampoline();
    if (follow_queue()) return 1;
    int next = playback_successor(1);
    if (next < 0) return 1;
    M(MCL_PREPOS) = next;
    return mcl_open_preload();
}
void playback_added(void) {
    s.added = 1;
    s.dirty = QUEUE_CHANGED;
}
void playback_insert(unsigned at, unsigned n, int next) {
    if (n) playback_added();
    if (!s.active) {
        up_next_changed();
        s.dirty = QUEUE_CHANGED;
        return;
    }
    /* Remap occurrences before grouping is recomputed. */
    leave_history();
    unsigned char *seen = n <= QUEUE_LIMIT - s.n ? calloc(s.n + n + 1, sizeof *seen) : 0;
    if (!seen) {
        playback_clear();
        return;
    }
    close_preload();
    unsigned prefix = at < s.n ? at : s.n;
    memcpy(seen, s.seen, prefix);
    if (prefix < s.n) memcpy(seen + prefix + n, s.seen + prefix, s.n - prefix);
    free(s.seen);
    s.seen = seen;
    s.n += n;
    for (unsigned i = 0; i < s.hn; ++i)
        if (s.history[i] >= at) s.history[i] += n;
    s.active = rebuild(2); /* 2: an edit, the played entries stay first */
    if (!s.active) return;
    /* The inserted indices are all new. Make space and remap the surviving picks in one
     * backward pass. Only the pending list is capped, all n songs stay in the queue. */
    unsigned head = next ? (n < PEND_LIMIT ? n : PEND_LIMIT) : 0;
    unsigned keep = s.npend < PEND_LIMIT - head ? s.npend : PEND_LIMIT - head;
    for (unsigned i = keep; i-- > 0;) {
        unsigned x = s.pend[i];
        s.pend[head + i] = x < at ? x : x + n;
    }
    for (unsigned i = 0; i < head; ++i) s.pend[i] = at + i;
    s.npend = head + keep;
    playback_save();
}
/* Exchange two adjacent runs in place. Save one whole owning row, then fill the gap
 * from the row left positions ahead, wrapping at the end. Each cycle visits one
 * residue class modulo gcd(left, right), so consecutive starts cover every row. */
static void rotate_rows(void *queue, unsigned at, unsigned left, unsigned right) {
    if (!left || !right) return;
    unsigned saved[REC_SIZE / 4];
    unsigned remaining = left + right;
    for (unsigned start = 0; remaining; ++start) {
        unsigned i = start;
        void *gap = deque_at(queue, at + i);
        song_copy_words(saved, gap);
        for (;;) {
            --remaining;
            i = i < right ? i + left : i - right;
            if (i == start) break;
            void *row = deque_at(queue, at + i);
            song_copy_words(gap, row);
            gap = row;
        }
        song_copy_words(gap, saved);
    }
}
/* A playlist's own queue. Now Playing's Delete (delete_playqueue_file, 0x504b50) takes a song out
 * of the playlist its row's REC_DISC names. Only that playlist's rows hold it: a library row has
 * its tag's disc there, 0 or 1 mostly, and those are playlists too. */
#define PLAYLIST_QUEUE 0xff13
/* Play Next or Add: the tracks land at pos+1 (next) or the end, and every queue index moves with
 * them. The stock side (deque, shuffle pool, last pick, previous index, gapless preload) is kept
 * whether or not advanced play is on; the preload closes as mclSetPlayMode @0x5c14c0 does, flag -1,
 * then advanced play's own state follows. Returns the index the first track lands at. */
unsigned playback_queue_insert(void *queue, void *add, int next) {
    unsigned size = deque_size(queue), n = deque_size(add), pos = (unsigned)M(MCL_POS);
    unsigned at = next && pos < size ? pos + 1 : size;
    if (!n) return at;
    void *pool = P(MCL_POOL, 0);
    for (unsigned i = 0; i < n; ++i) {
        _deque_push_back(queue, deque_at(add, i));
        if (M(MCL_TYPE) == PLAYLIST_QUEUE) I(deque_at(queue, size + i), REC_DISC) = -1; /* none */
    }
    /* Play Next turns the new rows, the only copies, from the end to at in place: rebuilding the
     * deque held a library-wide queue twice, and two copies of 47,283 songs got demo OOM-killed. */
    if (at < size) {
        rotate_rows(queue, at, size - at, n);
        /* An append leaves every old index in place, even with a full shuffle pool. */
        for (unsigned i = 0, count = deque_size(pool); i < count; ++i) {
            int *index = deque_at(pool, i);
            if ((unsigned)*index >= at) *index += (int)n;
        }
        if (M(MCL_LASTPOS) != -1 && (unsigned)M(MCL_LASTPOS) >= at) M(MCL_LASTPOS) += (int)n;
        /* back_to is the previous index + 1 (0 none), shifted like the rest */
        if (back_to && (unsigned)back_to - 1 >= at) back_to += (int)n;
        for (unsigned i = 0; i < heard.n + heard.ahead; ++i)
            if (heard.idx[i] >= at) heard.idx[i] += n;
    }
    for (unsigned i = 0; i < n; ++i) _deque_push_back(pool, (int)(at + i));
    heard.size += n;
    /* A preload always targets pos+1 (or the wrap); only an insert there makes it stale. */
    if (M(MCL_PRELOAD) == 1 && at == pos + 1) {
        if (M(MCL_FD) != -1) send(M(MCL_FD), "{mcl-closegapless\\null}", 23, 0);
        M(MCL_PRELOAD) = -1;
    }
    playback_insert(at, n, next);
    return at;
}
/* A card app's remove (addon_player.c): the queue's row at, not the playing one, leaves it. The row
 * is turned to the end and popped, and every index after it moves down, as playback_queue_insert
 * moves them up: the position (with where Previous landed), the shuffle pool (at's own entry out),
 * the last pick and the previous index; the preload closes, as its index may name at or one after
 * it. Advanced play follows as it follows stock's own delete. ponytail: stock's own delete under
 * stock Shuffle moves the position but not where Previous landed, so Next after Previous and such a
 * delete draws anew; hooking stock's delete would carry it. 0 when at is no row or the playing one.
 */
int playback_queue_remove(unsigned at) {
    void *q = queue(), *pool = P(MCL_POOL, 0);
    unsigned size = q ? deque_size(q) : 0, pos = (unsigned)M(MCL_POS), k = 0;
    if (at >= size || at == pos) return 0;
    int forced = shuffle_forced(); /* the Shuffle button's Play Next, which moves with its row */
    close_preload();
    rotate_rows(q, at, 1, size - at - 1);
    deque_pop_back(q);
    unsigned n = pool ? deque_size(pool) : 0;
    for (unsigned i = 0; i < n; ++i) {
        int *slot = deque_at(pool, i);
        unsigned x = (unsigned)*slot;
        if (x == at) continue;
        if (k != i) slot = deque_at(pool, k);
        *slot = (int)(x - (x > at));
        ++k;
    }
    for (; n > k; --n) deque_pop_back(pool);
    if (pos > at && pos < size) {
        M(MCL_POS) = (int)pos - 1;
        if (back_at == (int)pos) back_at--;
    }
    if (M(MCL_LASTPOS) != -1 && (unsigned)M(MCL_LASTPOS) >= at)
        M(MCL_LASTPOS) = (unsigned)M(MCL_LASTPOS) == at ? -1 : M(MCL_LASTPOS) - 1;
    if (back_to && (unsigned)back_to - 1 >= at)
        back_to = (unsigned)back_to - 1 == at ? 0 : back_to - 1;
    if (!s.active) {
        if (forced >= (int)at) queue_force(forced == (int)at ? -1 : forced - 1);
        up_next_changed();
        s.dirty = QUEUE_CHANGED;
        return 1;
    }
    follow_removal(at);
    playback_save();
    return 1;
}
/* Up Next's hold: the queue's track at from plays next, ahead of any pending Play Next. Only the
 * pending list changes: from joins its front (out of its old place there), so the queue, its
 * indices, the order and every album or folder group stay as they were. commit then takes its
 * order entry to the cursor, as a Shuffle Songs pick does. Returns from, -1 when nothing moves.
 * ponytail: a track taken from the next pass's rows (Repeat All) still plays in that pass too. */
int playback_move(unsigned from) {
    void *q = queue();
    unsigned pos = (unsigned)M(MCL_POS);
    if (!s.active || !q || deque_size(q) != s.n || pos >= s.n || from >= s.n || from == pos)
        return -1;
    leave_history();
    close_preload();
    s.next_valid = 0;
    s.dirty = QUEUE_CHANGED;
    pend_front(from);
    up_next_changed();
    playback_save();
    return (int)from;
}

/* Little-endian 32-bit words on the Q2. Version 2 held one Play Next run in the header.
 * From version 3 the pending indices follow the history. Large queues add library row IDs
 * after those indices. A rescan can change the IDs, so the path and CUE times still decide. */
enum {
    SNAP_MAGIC = 0x5132524e,
    SNAP_RUN = 2,
    SNAP_ADVANCED = 3,
    SNAP_PLAIN = 4,
    SNAP_LARGE_ADVANCED = 5,
    SNAP_LARGE_PLAIN = 6
};
typedef struct {
    unsigned magic, version, size, checksum, n, pos, elapsed, shuffle, repeat, folder, cursor, hn,
        npend, type;
} snapshot;
/* Each path follows its header immediately. Its length includes the final NUL. */
typedef struct {
    unsigned len, start, end;
} track_header;
_Static_assert(sizeof(snapshot) == 56 && sizeof(track_header) == 12, "queue snapshot layout");
enum {
    SNAP_PATH_MAX = 1024,
    SNAP_TRACK_MAX = sizeof(track_header) + SNAP_PATH_MAX,
    SNAP_BATCH_MAX = SAVE_BATCH * SNAP_TRACK_MAX,
    SNAP_STREAM_BUFFER = 64 * 1024
};
_Static_assert(SNAP_STREAM_BUFFER >= SNAP_TRACK_MAX, "a streamed batch must fit one track");

/* The paths start after the two orders, played marks, history, pending picks and optional IDs. */
static unsigned snapshot_base(unsigned header, unsigned n, unsigned hn, unsigned npend) {
    unsigned words = 3 * n + hn + npend;
    if (n > SAVE_BATCH) words += n;
    return header + words * sizeof(unsigned);
}

/* The tables stay in memory. If only a smaller path buffer fits, both directions can stream. */
static unsigned char *snapshot_buffer(unsigned base, unsigned *room) {
    unsigned char *buf = calloc(base + *room, 1);
    if (!buf && *room > SNAP_STREAM_BUFFER) {
        *room = SNAP_STREAM_BUFFER;
        buf = calloc(base + *room, 1);
    }
    return buf;
}

/* The snapshot checksum ties a checkpoint to the queue it advances. */
typedef struct {
    unsigned checksum, snapshot, pos, elapsed;
} checkpoint;
/* A large advanced queue keeps its place in both orders without rewriting them or the paths on
 * every track. The history is followed by one played bit per occurrence. */
typedef struct {
    checkpoint place;
    unsigned cursor, hn, history[];
} traversal;
/* Both checkpoint formats start with a checksum of all the bytes after it. */
static unsigned checkpoint_hash(const void *data, unsigned size) {
    unsigned skip = sizeof(unsigned);
    return hash_bytes(FNV_SEED, (const unsigned char *)data + skip, size - skip);
}
/* A queue index fits in 16 bits. During a Repeat All walk, the upper half of cursor
 * counts the history entries ahead of the playing one. The last leads back to the order. */
static unsigned saved_cursor(void) { return s.cursor | (s.ahead << 16); }
static int saved_place(const snapshot *h, const unsigned *order, unsigned pos, unsigned cursor,
                       const unsigned *played, unsigned hn) {
    unsigned i = cursor & 0xffff, ahead = cursor >> 16;
    if (i >= h->n) return 0;
    if (!ahead) return order[i] == pos;
    return (h->version == SNAP_ADVANCED || h->version == SNAP_LARGE_ADVANCED) && h->repeat == 5 &&
           ahead < hn && played[hn - ahead - 1] == pos && played[hn - 1] == order[i];
}
static unsigned traversal_size(unsigned n, unsigned hn) {
    return sizeof(traversal) + sizeof(unsigned) * hn + (n + 7) / 8;
}
static int save_traversal(checkpoint c) {
    unsigned size = traversal_size(s.n, s.hn + s.ahead);
    traversal *t = calloc(size, 1);
    if (!t) return 0;
    t->place = c;
    t->cursor = saved_cursor();
    t->hn = s.hn + s.ahead;
    memcpy(t->history, s.history, t->hn * sizeof *t->history);
    unsigned char *bits = (unsigned char *)(t->history + t->hn);
    for (unsigned i = 0; i < s.n; ++i)
        if (s.seen[i]) bits[i / 8] |= 1u << (i % 8);
    t->place.checksum = checkpoint_hash(t, size);
    int ok = blob_io(CHECKPOINT_FILE, CHECKPOINT_FILE ".tmp", t, size, 1);
    free(t);
    return ok;
}
static void save_elapsed(unsigned pos, int sec) {
    checkpoint c = { 0, s.saved_sum, pos, (unsigned)sec };
    /* Keep the place even on failure: stock can zero the timer before the retry at Standby. */
    s.saved_pos = pos;
    s.saved_elapsed = sec;
    if (s.active && s.n > SAVE_BATCH) {
        s.save_failed = !save_traversal(c);
        return;
    }
    c.checksum = checkpoint_hash(&c, sizeof c);
    s.save_failed = !BLOB_IO(CHECKPOINT_FILE, c, 1);
}
static traversal *read_traversal(snapshot *h, unsigned *indices) {
    void *f = fopen(CHECKPOINT_FILE, "rb");
    if (!f) return 0;
    unsigned room = traversal_size(h->n, HISTORY_LIMIT) + 1;
    traversal *t = calloc(room, 1);
    unsigned size = t ? fread(t, 1, room, f) : 0;
    int ok = !ferror(f);
    if (fclose(f)) ok = 0;
    ok = ok && t && t->hn <= HISTORY_LIMIT && size == traversal_size(h->n, t->hn) &&
         t->place.snapshot == h->checksum && t->place.elapsed <= 0x7fffffff &&
         saved_place(h, indices, t->place.pos, t->cursor, t->history, t->hn) &&
         checkpoint_hash(t, size) == t->place.checksum;
    for (unsigned i = 0; ok && i < t->hn; ++i)
        if (t->history[i] >= h->n) ok = 0;
    if (!ok) {
        free(t);
        return 0;
    }
    h->pos = t->place.pos;
    h->elapsed = t->place.elapsed;
    h->cursor = t->cursor;
    h->hn = t->hn;
    unsigned char *bits = (unsigned char *)(t->history + t->hn);
    for (unsigned i = 0; i < h->n; ++i) indices[2 * h->n + i] = (bits[i / 8] >> (i % 8)) & 1;
    return t;
}
/* Check the space again in case the list changed after sizing. */
static unsigned pack_path(unsigned char *buf, unsigned room, void *r) {
    const char *path = P(r, REC_PATH);
    unsigned len = path ? strlen(path) : 0;
    if (!len || len >= SNAP_PATH_MAX || sizeof(track_header) + len + 1 > room) return 0;
    track_header id = { len + 1, (unsigned)I(r, REC_CUE_START), (unsigned)I(r, REC_CUE_END) };
    memcpy(buf, &id, sizeof id);
    memcpy(buf + sizeof id, path, id.len);
    return sizeof id + id.len;
}
/* Paths too large to keep together: hash them once before writing the header and again
 * while writing the file. Leave space for a maximum-length track between flushes. */
static int stream_paths(unsigned char *buf, unsigned n, unsigned left, unsigned *hash, void *f) {
    unsigned used = 0;
    for (unsigned i = 0; i < n; ++i) {
        unsigned len = pack_path(buf + used, SNAP_STREAM_BUFFER - used, deque_at(queue(), i));
        if (!len || len > left) return 0;
        left -= len;
        used += len;
        if (i + 1 < n && SNAP_STREAM_BUFFER - used >= SNAP_TRACK_MAX) continue;
        *hash = hash_bytes(*hash, buf, used);
        if (f && fwrite(buf, used, 1, f) != 1) return 0;
        used = 0;
    }
    return !left;
}
/* Shuffle's button holds a single Play Next outside advanced playback. Include it in the
 * same table and notice when stock has consumed it, even if the queue itself hasn't changed. */
static void plain_next(void) {
    if (s.active) return;
    int next = playback_stock_shuffle() ? shuffle_forced() : -1;
    if (s.npend != (unsigned)(next >= 0) || (s.npend && s.pend[0] != (unsigned)next))
        s.dirty = QUEUE_CHANGED;
    s.npend = next >= 0;
    if (s.npend) s.pend[0] = (unsigned)next;
}
/* One return trip within this session. Keep ordinary picks off flash. A library-wide queue can
 * be too big for /tmp, so only that one uses a file beside Memory Playback's. The choice and the
 * Shuffle button's unplayed pool live with the pick, never in the startup checkpoint. */
typedef struct {
    const char *file, *draft;
    unsigned checksum, count, pos, elapsed;
    int mode, unshuffle, added, held, forced;
    shuffle_history heard;
    unsigned pool[];
} remembered;
static remembered *previous, *leaving;

/* Keep paths that fit in the reader's batch buffer even for a queue over SAVE_BATCH.
 * Pack each alongside its row id and playlist mark, then save the whole buffer once. */
static int write_snapshot(const char *file, const char *tmp, unsigned n, unsigned type,
                          unsigned pos, int sec, remembered *back) {
    int plain = !s.active, large = n > SAVE_BATCH;
    unsigned hn = plain ? 0 : s.hn + s.ahead, npend = s.npend;
    unsigned base = snapshot_base(sizeof(snapshot), n, hn, npend);
    unsigned size = base;
    for (unsigned i = 0; i < n; ++i) {
        void *r = deque_at(queue(), i);
        const char *path = P(r, REC_PATH);
        /* Store the first playlist number plus one in type's high half. Added songs have none.
         * ponytail: older firmware rejects this type and falls back to stock resume once. */
        if (type == PLAYLIST_QUEUE) type |= ((unsigned)I(r, REC_DISC) + 1) << 16;
        unsigned len = path ? strlen(path) : 0;
        if (!len || len >= SNAP_PATH_MAX) return 0;
        size += sizeof(track_header) + len + 1;
    }
    unsigned path_bytes = size - base;
    unsigned room = path_bytes <= SNAP_BATCH_MAX ? path_bytes : SNAP_STREAM_BUFFER;
    unsigned char *buf = snapshot_buffer(base, &room);
    if (!buf) return 0;
    int whole = room == path_bytes;
    /* Picking another song in the same large list changes only our place. Keep that in
     * memory for a plain return trip so the file, including its checksum, stays identical. */
    if (back && plain && large) {
        back->pos = pos;
        back->elapsed = (unsigned)sec;
        pos = 0;
        sec = 0;
    }
    unsigned version = large ? (plain ? SNAP_LARGE_PLAIN : SNAP_LARGE_ADVANCED)
                             : (plain ? SNAP_PLAIN : SNAP_ADVANCED);
    snapshot h = { SNAP_MAGIC,
                   version,
                   size,
                   0,
                   n,
                   pos,
                   (unsigned)sec,
                   plain ? 0 : (unsigned)s.shuffle,
                   plain ? 2 : (unsigned)s.repeat,
                   plain ? 0 : (unsigned)s.folder,
                   plain ? pos : saved_cursor(),
                   hn,
                   npend,
                   type };
    memcpy(buf, &h, sizeof h);
    /* The three tables have one word per occurrence. A plain queue keeps the zeroed
     * seen table and has no listening history. */
    unsigned *order = (unsigned *)(buf + sizeof h), *cycle = order + n, *seen = cycle + n;
    unsigned char *batch = buf + base;
    unsigned used = 0;
    for (unsigned i = 0; i < n; ++i) {
        void *r = deque_at(queue(), i);
        order[i] = plain ? i : s.order[i].index;
        cycle[i] = plain ? i : s.cycle[i].index;
        if (!plain) seen[i] = s.seen[i];
        /* Bit 1: a row that isn't the playlist's own, as an added song's. ponytail: older firmware
         * rejects it as it does the type above. */
        if (type >> 16 && (unsigned)I(r, REC_DISC) + 1 != type >> 16) seen[i] |= 2;
        if (large) seen[n + hn + npend + i] = (unsigned)I(r, REC_ID);
        if (whole) {
            unsigned len = pack_path(batch + used, path_bytes - used, r);
            if (!len) {
                free(buf);
                return 0;
            }
            used += len;
        }
    }
    if (hn) memcpy(seen + n, s.history, hn * sizeof *s.history);
    if (npend) memcpy(seen + n + hn, s.pend, npend * sizeof *s.pend);
    unsigned prefix = hash_bytes(FNV_SEED, buf, base + used), hash = prefix;
    if (whole ? used != path_bytes : !stream_paths(batch, n, path_bytes, &hash, 0)) {
        free(buf);
        return 0;
    }
    ((snapshot *)buf)->checksum = hash;
    int ok;
    if (large && back && plain && previous && previous->checksum == hash &&
        !strcmp(previous->file, back->file) && !access(back->file, 0)) {
        back->draft = 0; /* keep the file, publish the new place only if the pick succeeds */
        ok = 1;
    } else if (large && !card_room("/mnt/data", 2 + ((size + (1u << 20) - 1) >> 20), 0)) {
        /* Leave 2 MiB free. Stock empties config.ini before it writes it. */
        ok = 0;
    } else if (whole)
        ok = blob_io(file, tmp, buf, size, 1);
    else {
        void *f = fopen(tmp, "wb");
        ok = f && fwrite(buf, base, 1, f) == 1 && stream_paths(batch, n, path_bytes, &prefix, f);
        if (f) ok = blob_finish(file, tmp, f, ok && prefix == hash);
    }
    free(buf);
    if (ok) {
        if (back)
            back->checksum = hash;
        else
            s.saved_sum = hash;
    }
    return ok;
}

static unsigned pick_loads;
static int picking;
int playback_has_previous(void) { return previous != 0; }
/* mclStartPlayer uses the saved second in place of the CUE start (0x5c3cc4, 0x5c3e88).
 * Both kinds of snapshot therefore need the file's time, including the CUE offset. */
static int file_second(unsigned pos) {
    int sec = 0, total = 0;
    mclGetPlayTime(&sec, &total);
    if (!sec && s.resume_wait && s.resume_key && pos == s.resume_pos)
        sec = s.resume_elapsed;
    else if (sec > 0)
        s.resume_wait = 0;
    else if (pos == s.saved_pos && mclGetPlayStatus() == 1)
        sec = s.saved_elapsed; /* stopped: player_stop zeroed the time, the saved second stays */
    return sec > 0 ? sec : 0;
}
/* Shuffle Songs and Shuffle Albums start a pick before changing modes or drawing new orders.
 * player_start is nested inside those picks. A refused pick leaves the last return trip alone. */
void playback_pick_begin(void) {
    if (picking++) return;
    pick_loads = playback_loads;
    if (s.restoring || press_natural || !local_class(M(MCL_TYPE)) || !queue()) return;
    int status = mclGetPlayStatus();
    if ((status != 2 && status != 3) || airplayGetFlag() == 2) return;
    unsigned n = deque_size(queue()), pos = (unsigned)M(MCL_POS);
    if (pos >= n || n > QUEUE_LIMIT || (s.active && s.n != n)) return;
    void *pool = playback_stock_shuffle() ? P(MCL_POOL, 0) : 0;
    unsigned count = pool ? deque_size(pool) : 0;
    if (count > n) return;
    remembered *p = calloc(1, sizeof *p + count * sizeof *p->pool);
    if (!p) return;
    p->mode = M(MCL_MODE);
    p->unshuffle = unshuffle;
    p->added = s.added;
    p->file = n > SAVE_BATCH ? PREVIOUS_BIG : PREVIOUS;
    p->draft = n > SAVE_BATCH ? PREVIOUS_BIG ".new" : PREVIOUS ".new";
    if (pool) {
        heard_step();
        p->heard = heard;
        p->held = playback_held();
        p->forced = shuffle_forced();
        p->count = count;
        for (unsigned i = 0; i < count; ++i) p->pool[i] = *(unsigned *)deque_at(pool, i);
    }
    int sec = file_second(pos);
    if (n > SAVE_BATCH) ringnav_wdt_long();
    plain_next();
    if (write_snapshot(p->draft, n > SAVE_BATCH ? PREVIOUS_BIG ".tmp" : PREVIOUS ".tmp", n,
                       (unsigned)M(MCL_TYPE), pos, sec, p))
        leaving = p;
    else
        free(p);
}
void playback_pick_end(void) {
    if (--picking) return;
    int loaded = pick_loads != playback_loads;
    if (leaving && (!loaded || (leaving->draft && rename(leaving->draft, leaving->file)))) {
        if (leaving->draft) unlink(leaving->draft);
        free(leaving);
        leaving = 0;
    }
    /* Once a new queue loads, a failed save must not offer the queue before last. */
    if (!loaded) return;
    if (previous && (!leaving || strcmp(previous->file, leaving->file))) unlink(previous->file);
    free(previous);
    previous = leaving;
    leaving = 0;
}
static void restore_shuffle(unsigned *map, unsigned n) {
    if (!previous->heard.n) return;
    void *pool = P(MCL_POOL, 0);
    if (pool) {
        deque_clear(pool);
        for (unsigned i = 0; i < previous->count; ++i) {
            unsigned x = previous->pool[i];
            if (x < n && map[x] != ~0u) _deque_push_back(pool, (int)map[x]);
        }
    }
    shuffle_history *old = &previous->heard;
    heard.loads = playback_loads;
    heard.size = deque_size(queue());
    heard.count = old->count;
    heard.n = heard.ahead = 0;
    for (unsigned i = 0; i < old->n + old->ahead; ++i) {
        unsigned x = old->idx[i];
        if (x >= n || map[x] == ~0u) continue;
        heard.idx[heard.n + heard.ahead] = map[x];
        if (i < old->n)
            ++heard.n;
        else
            ++heard.ahead;
    }
    heard_step();
    back_at = M(MCL_POS);
    back_to = heard.ahead ? (int)heard.idx[heard.n] + 1 : 0;
    /* A draw already shown in View Queue goes before any new draw. A walk back has its own
     * return track, unless the listener chose Play Next. */
    unsigned next = (unsigned)previous->held;
    if ((!heard.ahead || previous->forced >= 0) && next < n && map[next] != ~0u)
        queue_force((int)map[next]);
}
void playback_save(void) {
    /* Without advanced play a local queue (folder or library, as Play Next grows) is kept plain,
     * while Memory Playback or car mode would restore it (ringnav_memory reads nothing otherwise).
     */
    int plain = !s.active;
    unsigned type = (unsigned)M(MCL_TYPE), pos = (unsigned)M(MCL_POS);
    if (plain && ((!g_memory_play && !g_carmode) || !queue() || !local_class(type) ||
                  airplayGetFlag() == 2)) {
        s.dirty = QUEUE_CLEAN;
        return;
    }
    unsigned n = plain ? deque_size(queue()) : s.n;
    if (plain && !n) return; /* boot's empty queue, before the snapshot restores */
    if (!n || n > QUEUE_LIMIT || (n > SAVE_BATCH && !s.added)) {
        unlink(QUEUE_FILE);
        s.dirty = QUEUE_CLEAN;
        s.saved_queue = 0;
        return;
    }
    if (pos >= n) return; /* no track: the snapshot keeps the last one */
    plain_next();
    /* A large queue's own edits set dirty, and stock's delete changes its size. Avoid a full
     * queue_hash on each checkpoint. */
    unsigned qsum = !plain ? 0 : n > SAVE_BATCH ? n : queue_hash(queue());
    if (qsum != s.saved_queue) s.dirty = QUEUE_CHANGED;
    int sec = file_second(pos);
    if (!s.dirty && !s.save_failed && sec == s.saved_elapsed && pos == s.saved_pos) return;
    s.stamp = time_now_ms();
    /* A large advanced queue checkpoints its traversal. A small one rewrites the snapshot
     * when the track changes. Plain queues need only the track and elapsed time.
     * ponytail: older firmware ignores a checkpoint on another track, so a downgraded player
     * resumes a plain queue at the track in its last full snapshot. */
    if (s.active && n > SAVE_BATCH && s.dirty != QUEUE_CHANGED) {
        if (s.dirty) s.snap_at = s.stamp;
        s.dirty = QUEUE_CLEAN;
        save_elapsed(pos, sec);
        return;
    }
    if (!s.dirty && (pos == s.saved_pos || (plain && s.saved_queue))) {
        save_elapsed(pos, sec);
        return;
    }
    s.save_failed = 1;
    s.dirty = QUEUE_CHANGED;
    s.snap_at = s.stamp;
    if (write_snapshot(QUEUE_FILE, QUEUE_FILE ".tmp", n, type, pos, sec, 0)) {
        s.saved_queue = qsum;
        s.dirty = QUEUE_CLEAN;
        save_elapsed(pos, sec);
    }
}
/* Search the saved occurrences, at most SAVE_BATCH, once per library or directory row. The two
 * CUE words just before each validated path in the snapshot can be unaligned. */
_Static_assert(REC_CUE_END == REC_CUE_START + 4, "CUE words in snapshot order");
static void resume_rows(void *rows, void *all, const char **paths, unsigned n, group_link *lookup,
                        unsigned *map) {
    unsigned count = deque_size(rows);
    for (unsigned j = 0; j < count; ++j) {
        void *r = deque_at(rows, j);
        if (I(r, REC_TYPE) != 8 || !P(r, REC_PATH)) continue;
        unsigned at = rows == all ? j : ~0u;
        unsigned *link = &lookup[rec_id(r) % n].head;
        while (*link) {
            unsigned i = *link - 1;
            if (memcmp(paths[i] - 8, (const char *)r + REC_CUE_START, 8) ||
                strcmp(paths[i], P(r, REC_PATH))) {
                link = &lookup[i].next;
                continue;
            }
            /* Keep one copy of a folder match before its listing goes away. Unlink every
             * occurrence so the first matching row wins, library before folder. */
            if (at == ~0u) {
                at = deque_size(all);
                _deque_push_back(all, r);
            }
            map[i] = at;
            *link = lookup[i].next;
        }
    }
}
int directory(void *path) { return toolsLoadDirectory(path); }
/* Map each saved occurrence to a row in all, or ~0u when it is gone. A card
 * error defers the entire restore, including any batches already read. */
enum { RESTORE_CARD_ERROR = -2 };
static int resume_lookup(void *all, const char **paths, unsigned n, unsigned *map, int by_id) {
    group_link *lookup = calloc(n, sizeof *lookup), *folders = 0;
    if (!lookup) return 0;
    const char *last = 0;
    int present = 0;
    for (unsigned i = 0; i < n; ++i) {
        map[i] = ~0u;
        /* Consecutive CUE tracks share one card lookup, even for a missing file. */
        if (!last || strcmp(last, paths[i])) {
            last = paths[i];
            present = card_present(last);
            if (present < 0) {
                free(lookup);
                return RESTORE_CARD_ERROR;
            }
        }
        if (!present) {
            paths[i] = 0;
            continue;
        }
        /* rec_id: path and CUE start. resume_rows checks the end as well. */
        const unsigned char *path = (const unsigned char *)paths[i];
        unsigned *head = &lookup[track_id(path, path - 8) % n].head;
        lookup[i].next = *head;
        *head = i + 1;
    }
    resume_rows(all, all, paths, n, lookup, map);
    /* A library rebuild may have assigned a new id. Only scan for paths the fast query missed. */
    unsigned first = 0;
    while (first < n && (!paths[first] || map[first] != ~0u)) ++first;
    if (by_id && first < n) {
        const char **missing = calloc(n - first, sizeof *missing);
        if (!missing) {
            free(lookup);
            return 0;
        }
        unsigned count = 0;
        for (unsigned i = first; i < n; ++i)
            if (paths[i] && map[i] == ~0u) missing[count++] = paths[i];
        void *rows = songs_by_path(missing, count);
        free(missing);
        if (!rows) {
            free(lookup);
            return 0;
        }
        resume_rows(rows, all, paths, n, lookup, map);
        deque_destroy(rows);
    }
    /* A folder is visited once even when the queue interleaves folders or a CUE track
     * no longer appears in its file's listing. */
    for (unsigned i = first; i < n; ++i) {
        const char *path = paths[i];
        if (!path || map[i] != ~0u) continue;
        const char *slash = strrchr(path, '/');
        if (!slash) continue;
        if (!folders) {
            folders = calloc(n, sizeof *folders);
            if (!folders) {
                free(lookup);
                return 0;
            }
        }
        unsigned len = (unsigned)(slash - path);
        unsigned key = hash_bytes(FNV_SEED, (const unsigned char *)path, len);
        unsigned *head = &folders[key % n].head, k = *head;
        for (; k; k = folders[k - 1].next)
            if (album_dir(paths[k - 1], 0) == len && !memcmp(path, paths[k - 1], len)) break;
        if (k) continue;
        folders[i].next = *head;
        *head = i + 1;
        char parent[SNAP_PATH_MAX];
        memcpy(parent, path, len);
        parent[len] = 0;
        int count;
        void *rows = staged(directory, parent, &count);
        resume_rows(rows, all, paths, n, lookup, map);
        deque_destroy(rows);
        if (count < 0) { /* it didn't open: its songs are there (card_present), not deleted */
            free(folders);
            free(lookup);
            return RESTORE_CARD_ERROR;
        }
    }
    free(folders);
    free(lookup);
    return 1;
}
/* Stock resume rebuilds an album queue (0xff10) from every album of its name (getMusicByAlbum):
 * the playing track's album alone. */
static int stock_memory(void *out) {
    int at = stock_memory_trampoline(out);
    return at >= 0 && I(g_memory_info, 0) == 0xff10
               ? album_only(out, deque_at(out, (unsigned)at), at)
               : at;
}
/* Rows fit in one buffer for an ordinary queue. For a large one, reuse that buffer and a
 * fresh query for each batch. The map is global, so a removed file in an earlier batch shifts
 * every later position, including repeats of the same path or CUE track. */
static int restore_rows(snapshot *h, int list, void *q, unsigned *map, const unsigned *seen,
                        const unsigned *rowids, const char **paths, unsigned limit, void *f,
                        unsigned char *p, unsigned left) {
    if (!limit) return 0;
    unsigned kept = 0, available = f ? 0 : left;
    unsigned char *batch = p;
    for (unsigned first = 0; first < h->n; first += limit) {
        unsigned count = h->n - first;
        if (count > limit) count = limit;
        unsigned char *start = p;
        int by_id = 0;
        for (unsigned i = 0; i < count; ++i) {
            track_header id;
            if (left < sizeof id) return 0;
            if (available < SNAP_TRACK_MAX && available < left) {
                /* Keep this batch's paths and any partial record together. A full buffer
                 * holds at least limit records, so this batch needs at most one refill. */
                unsigned used = (unsigned)(p - start);
                unsigned want = limit * SNAP_TRACK_MAX - used;
                if (want > left) want = left;
                memmove(batch, start, used + available);
                for (unsigned j = 0; j < i; ++j) paths[j] -= start - batch;
                p = batch + used;
                if (fread(p + available, want - available, 1, f) != 1) return 0;
                available = want;
            }
            memcpy(&id, p, sizeof id);
            p += sizeof id;
            unsigned len = id.len;
            if (len < 2 || len > SNAP_PATH_MAX || len > left - sizeof id || p[len - 1] ||
                strlen((const char *)p) != len - 1 || id.start > 0x7fffffff || id.end > 0x7fffffff)
                return 0;
            paths[i] = (const char *)p;
            p += len;
            left -= sizeof id + len;
            available -= sizeof id + len;
            if (rowids && (int)rowids[first + i] > 0) by_id = 1;
        }
        if (first + count == h->n && left) return 0;
        void *all = by_id ? resume_by_id(rowids + first, count) : songs_by_path(paths, count);
        if (!all) return 0;
        int ok = resume_lookup(all, paths, count, map + first, by_id);
        for (unsigned i = first; ok > 0 && i < first + count; ++i) {
            if (map[i] == ~0u) continue;
            void *r = deque_at(all, map[i]);
            if (h->type == PLAYLIST_QUEUE) I(r, REC_DISC) = seen[i] & 2 ? -1 : list;
            _deque_push_back(q, r);
            map[i] = kept++;
        }
        deque_destroy(all);
        if (ok <= 0) return ok;
        if (deque_size(q) != kept) return 0;
    }
    return kept != 0;
}
/* Reserve all traversal storage before letting go of the current queue. group_queue can then
 * reuse these tables without another allocation. */
static int prepare_previous(unsigned n) {
    playback fresh = { .n = n, .dirty = QUEUE_CHANGED };
    unsigned *keys = 0;
    if (n && !queue_tables(&fresh, &keys, n, 0, 0)) {
        release_tables(&fresh, &keys);
        return 0;
    }
    playback_clear();
    s = fresh;
    ids = keys;
    return 1;
}
static int restore_snapshot(void *out, remembered *back) {
    void *f = fopen(back ? back->file : QUEUE_FILE, "rb");
    if (!f) return -1;
    /* Keep the original bytes for the checksum. Version 2 ends in forced, force_end, type
     * where later headers end in npend, type. */
    struct {
        snapshot header;
        unsigned type_v2;
    } raw = { 0 };
    unsigned prefix = __builtin_offsetof(snapshot, npend);
    int ok = fread(&raw, prefix, 1, f) == 1 && raw.header.magic == SNAP_MAGIC &&
             raw.header.version >= SNAP_RUN && raw.header.version <= SNAP_LARGE_PLAIN;
    unsigned header_size = raw.header.version == SNAP_RUN ? sizeof raw : sizeof(snapshot);
    ok = ok && fread((unsigned char *)&raw + prefix, header_size - prefix, 1, f) == 1;
    snapshot h = raw.header;
    unsigned run = 0, run_end = 0;
    if (h.version == SNAP_RUN) {
        run = h.npend;
        run_end = h.type;
        h.npend = 0;
        h.type = raw.type_v2;
    }
    int list = (int)(h.type >> 16) - 1; /* a playlist queue's own, -1 none */
    h.type &= 0xffff;
    ok = ok && (list < 0 || h.type == PLAYLIST_QUEUE) && (!back || back->checksum == h.checksum);
    int large = h.version >= SNAP_LARGE_ADVANCED;
    int plain = h.version == SNAP_PLAIN || h.version == SNAP_LARGE_PLAIN;
    ok = ok && local_class(h.type) && h.n && h.n <= QUEUE_LIMIT && large == (h.n > SAVE_BATCH) &&
         h.pos < h.n && (h.cursor & 0xffff) < h.n && h.hn <= HISTORY_LIMIT &&
         (h.version == SNAP_RUN ? run <= h.n && run_end <= h.n && (!run || run <= run_end)
                                : h.npend <= (plain ? 1u : PEND_LIMIT)) &&
         h.shuffle < 5 && h.repeat < 6 && h.folder < 2 && h.elapsed <= 0x7fffffff;
    unsigned base = snapshot_base(header_size, h.n, h.hn, h.npend);
    ok = ok && h.size >= base + h.n * (sizeof(track_header) + 2) &&
         h.size <= base + h.n * SNAP_TRACK_MAX;
    unsigned room = h.size - base;
    if (room > SNAP_BATCH_MAX) room = SNAP_BATCH_MAX;
    unsigned char *buf = ok ? snapshot_buffer(base, &room) : 0;
    if (buf) {
        if (large) ringnav_wdt_long();
        memcpy(buf, &raw, header_size);
        ((snapshot *)buf)->checksum = 0;
        ok = fread(buf + header_size, base + room - header_size, 1, f) == 1;
        unsigned hash = ok ? hash_bytes(FNV_SEED, buf, base + room) : 0;
        for (unsigned at = base + room; ok && at < h.size; at += room) {
            unsigned len = h.size - at;
            if (len > room) len = room;
            ok = fread(buf + base, len, 1, f) == 1;
            if (ok) hash = hash_bytes(hash, buf + base, len);
        }
        unsigned char extra;
        ok = ok && !fread(&extra, 1, 1, f) && !ferror(f) && hash == h.checksum;
    } else
        ok = 0;
    if (ok && base + room < h.size)
        ok = !fseek(f, base, 0);
    else {
        if (fclose(f)) ok = 0;
        f = 0;
    }
    /* Validate the checksum and both permutations before any query. */
    unsigned *indices = buf ? (unsigned *)(buf + header_size) : 0;
    unsigned *map = ok ? calloc(h.n, sizeof *map) : 0;
    /* When rereading the file each batch must fit even if every path is maximum length. */
    unsigned limit = f ? room / SNAP_TRACK_MAX : large ? SAVE_BATCH : h.n;
    const char **paths = ok ? calloc(limit, sizeof *paths) : 0;
    if (!map || !paths) ok = 0;
    for (unsigned i = 0; ok && i < h.n * 3 + h.hn + h.npend; ++i)
        if (i >= h.n * 2 && i < h.n * 3 ? indices[i] > (list < 0 ? 1u : 3u) : indices[i] >= h.n)
            ok = 0;
    for (unsigned cycle = 0; ok && cycle < 2; ++cycle) {
        memset(map, 0, h.n * sizeof *map);
        for (unsigned i = 0; i < h.n; ++i)
            if (map[indices[cycle * h.n + i]]++) ok = 0;
    }
    unsigned *played = ok ? indices + h.n * 3 : 0, *pending = ok ? played + h.hn : 0;
    if (ok && !saved_place(&h, indices, h.pos, h.cursor, played, h.hn)) ok = 0;
    void *q = 0;
    int result = -1;
    if (ok) {
        /* Home passes a new song deque (V1.39, 0x538770). Leave an already populated list
         * alone until the whole restore succeeds. */
        q = deque_size(out) ? song_list() : out;
        int rows = restore_rows(&h, list, q, map, indices + h.n * 2, large ? pending + h.npend : 0,
                                paths, limit, f, buf + base, h.size - base);
        if (rows < 0) result = rows;
        ok = rows > 0;
    }
    free(paths);
    if (f && fclose(f)) ok = 0;
    traversal *t =
        ok && !back && h.version == SNAP_LARGE_ADVANCED ? read_traversal(&h, indices) : 0;
    if (t) played = t->history;
    checkpoint c;
    if (ok && !back && h.version != SNAP_LARGE_ADVANCED && BLOB_IO(CHECKPOINT_FILE, c, 0) &&
        c.snapshot == h.checksum && (c.pos == h.pos || (plain && c.pos < h.n)) &&
        c.elapsed <= 0x7fffffff && checkpoint_hash(&c, sizeof c) == c.checksum) {
        h.elapsed = c.elapsed;
        if (plain) h.pos = h.cursor = c.pos;
    }
    if (ok && back && large && plain) {
        h.pos = h.cursor = back->pos;
        h.elapsed = back->elapsed;
        ok = h.pos < h.n;
    }
    if (ok) {
        unsigned pos = map[h.pos], ahead = h.cursor >> 16;
        h.cursor &= 0xffff;
        if (pos == ~0u) {
            while (ahead && pos == ~0u) pos = map[played[h.hn - ahead--]];
            for (unsigned i = h.cursor; i < h.n && pos == ~0u; ++i) pos = map[indices[i]];
            if (pos == ~0u) pos = 0;
            h.elapsed = 0;
        }
        void *current = deque_at(q, pos);
        if (back && (no_room(current) || !index_fits(track_path(current)) ||
                     !prepare_previous(plain ? 0 : deque_size(q))))
            goto done;
        s.restoring = RESTORE_APPLYING;
        /* A large queue goes straight to Home's player_start, with no preliminary copy. */
        if (!large && !back) mclLoadPlayList(q, (int)pos, (int)h.type);
        s.shuffle = (int)h.shuffle;
        s.repeat = (int)h.repeat;
        s.folder = (int)h.folder;
        s.active = plain ? 0 : group_queue(q, 0);
        if (s.active) {
            unsigned k = 0;
            for (unsigned i = 0; i < h.n; ++i)
                if (map[indices[i]] != ~0u) s.order[k++] = (entry){ .index = map[indices[i]] };
            k = 0;
            for (unsigned i = 0; i < h.n; ++i)
                if (map[indices[h.n + i]] != ~0u)
                    s.cycle[k++] = (entry){ .index = map[indices[h.n + i]] };
            for (unsigned i = 0; i < h.hn - ahead; ++i)
                if (map[played[i]] != ~0u) history(map[played[i]]);
            if (!s.hn || s.history[s.hn - 1] != pos) history(pos);
            for (unsigned i = h.hn - ahead; i < h.hn; ++i)
                if (map[played[i]] != ~0u) s.history[s.hn + s.ahead++] = map[played[i]];
            for (unsigned i = 0; i < h.n; ++i)
                if (map[i] != ~0u) s.seen[map[i]] = indices[h.n * 2 + i] & 1;
            unsigned latest = s.history[s.hn + s.ahead - 1];
            s.seen[latest] = 1;
            unsigned found = order_find(0, latest);
            if (found < s.n) s.cursor = found;
            s.npend = 0;
            if (h.version == SNAP_RUN) {
                /* the run [forced-1, force_end), in order */
                for (unsigned i = run_end; run && i-- > run - 1;)
                    if (map[i] != ~0u) pend_front(map[i]);
            } else
                for (unsigned i = h.npend; i-- > 0;) {
                    unsigned at = map[pending[i]];
                    if (at != ~0u) pend_front(at);
                }
        } else if (plain) {
            s.npend = h.npend && map[pending[0]] != ~0u;
            if (s.npend) s.pend[0] = map[pending[0]];
        }
        if (s.active || plain) {
            s.added = back ? back->added : large;
            if (large && !back) {
                s.saved_pos = pos;
                s.saved_elapsed = (int)h.elapsed;
                s.saved_sum = h.checksum;
                s.saved_queue = plain ? h.n : 0;
                s.dirty = deque_size(q) == h.n ? QUEUE_CLEAN : QUEUE_CHANGED;
            }
            if (q != out) deque_assign(out, q);
            if (large) transfer = out;
            I(g_memory_info, 0) = (int)h.type;
            s.resume_key = fnv(FNV_SEED, P(current, REC_PATH));
            s.resume_pos = pos;
            s.resume_pending = s.resume_wait = 1;
            s.resume_elapsed = back || g_memory_play == 2 || g_carmode ? (int)h.elapsed : 0;
            mclSetStartSeekTime(s.resume_elapsed ? s.resume_elapsed : I(current, REC_CUE_START));
            if (back) {
                unshuffle = back->unshuffle;
                if (M(MCL_MODE) != back->mode) config_playmode(back->mode, 1);
                if (h.type == 0xff10) album_memory(current);
                press_stamp();
                stock_player_start_trampoline(out, (int)pos, (int)h.type, 2);
                restore_shuffle(map, h.n);
            }
            result = (int)pos;
        }
        s.restoring = !back && result >= 0 ? RESTORE_HOME_LOAD : RESTORE_NONE;
    }
done:
    if (q && q != out) deque_destroy(q);
    if (q == out && result < 0) deque_clear(out);
    free(t);
    free(map);
    free(buf);
    return result;
}
int ringnav_memory(void *out) {
    int result = g_memory_play || g_carmode ? restore_snapshot(out, 0) : -1;
    /* Loading stock's list instead would replace the saved queue at the next save. */
    if (result == RESTORE_CARD_ERROR) return -1;
    return result >= 0 ? result : stock_memory(out);
}
int playback_restore_previous(void) {
    if (!previous || picking || airplayGetFlag() == 2 || !local_class(M(MCL_TYPE))) return 0;
    void *out = song_list();
    int pos = restore_snapshot(out, previous);
    deque_destroy(out);
    if (pos < 0) return 0;
    unlink(previous->file);
    free(previous);
    previous = 0;
    playback_save();
    return 1;
}
/* The queue snapshot's startup position takes precedence over per-track long-song resume; one with
 * no time to give (Memory Playback: Track) leaves the track's own place in charge. */
int playback_resumed(void *r) {
    int pending = s.resume_pending;
    s.resume_pending = 0;
    return pending && s.resume_elapsed && (unsigned)M(MCL_POS) == s.resume_pos &&
           fnv(FNV_SEED, P(r, REC_PATH)) == s.resume_key;
}
/* Stock Shuffle's next, drawn ahead so Crossfade can ask about the file. Stock's pick (0x5be2d0)
 * takes the current index out of the pool and sets the position to a random one left there, which
 * stays until it is current: so ringnav_shuffle overrides the position with this draw, a uniform
 * one of the same set. Neither touches the pool. Check the size and load as well as the two
 * addresses: a delete shifts tracks in place and a new queue can reuse the same blocks.
 *
 * ponytail: with under 2 in the pool the pick refills it (or Folder Skip jumps): -2, unknown. */
static struct {
    unsigned at, index, size, loads;
    void *now, *next;
} peek __attribute__((section(".scratch")));
static int peek_holds(unsigned at) {
    void *q = queue();
    unsigned n = q ? deque_size(q) : 0;
    return peek.now && peek.at == at && peek.size == n && peek.loads == playback_loads && at < n &&
           peek.index < n && deque_at(q, at) == peek.now && deque_at(q, peek.index) == peek.next;
}
static int shuffle_peek(unsigned at) {
    if (peek_holds(at)) return (int)peek.index;
    void *pool = P(MCL_POOL, 0);
    unsigned k = pool ? deque_size(pool) : 0, n = deque_size(queue());
    peek.now = 0;
    for (int tries = 0; k >= 2 && tries < 8; ++tries) {
        unsigned x = *(unsigned *)deque_at(pool, rand_below(k));
        if (x != at && x < n) {
            peek.at = at, peek.index = x, peek.size = n, peek.loads = playback_loads;
            peek.now = deque_at(queue(), at), peek.next = deque_at(queue(), x);
            return (int)x;
        }
    }
    return -2;
}
int playback_peek(unsigned at) {
    int to = peek_holds(at) ? (int)peek.index : -1;
    peek.now = 0;
    return to;
}
/* The Shuffle button's play: stock Shuffle (mode 2) on a local queue, advanced play off. */
int playback_stock_shuffle(void) {
    return !s.active && (M(MCL_MODE) == 2 || heard.walking) && local_class(M(MCL_TYPE));
}
/* Count from the song playing as Shuffle goes on or a list loads. A new draw or pick ends any
 * walk back. A delete outside playback_queue_insert's remap keeps only the current index. */
static void heard_step(void) {
    unsigned at = (unsigned)M(MCL_POS);
    unsigned size = playback_stock_shuffle() && queue() ? deque_size(queue()) : 0;
    if (at >= size) {
        heard.n = heard.ahead = 0;
        return;
    }
    if (!heard.n || heard.loads != playback_loads) {
        heard.loads = playback_loads, heard.count = 1;
        heard.n = 1, heard.idx[0] = at, heard.ahead = 0;
    } else if (size != heard.size) {
        heard.n = 1, heard.idx[0] = at, heard.ahead = 0;
    } else if (at != heard.idx[heard.n - 1]) {
        heard.ahead = 0;
        int back = back_to && (unsigned)back_to - 1 == heard.idx[heard.n - 1] && back_at == (int)at;
        if (back && heard.n >= 2 && heard.idx[heard.n - 2] == at) {
            --heard.n;
            --heard.count;
        } else if (back) {
            heard.idx[heard.n - 1] = at;
        } else {
            if (heard.n == HEARD_MAX) { /* the oldest out */
                --heard.n;
                memmove(heard.idx, heard.idx + 1, heard.n * sizeof *heard.idx);
            }
            heard.idx[heard.n++] = at;
            ++heard.count;
        }
    }
    heard.size = size;
}
/* Stock Shuffle's next, in ringnav_shuffle's order: a Play next, back after Previous, then the
 * draw, made here (shuffle_peek, -2 when none can be) only when draw; else the one held, or -1. */
static int shuffle_next(int draw) {
    unsigned at = (unsigned)M(MCL_POS), n = queue() ? deque_size(queue()) : 0;
    if (at >= n || n < 2) return -1;
    int to = shuffle_forced();
    if (to >= 0) return to;
    if (back_to && (int)at == back_at && (unsigned)back_to <= n) return back_to - 1;
    return draw ? shuffle_peek(at) : peek_holds(at) ? (int)peek.index : -1;
}
/* The Shuffle button's next as it stands, read only: the draw stays for ringnav_shuffle. -1 for
 * none (under 2 in the pool, after a Folder Skip jump) or another play. */
int playback_held(void) { return playback_stock_shuffle() ? shuffle_next(0) : -1; }
/* Now Playing's "X of N" (np_bar.c, lock_glance.c, btmeta.c), on the UI thread: the playing track's
 * place in a shuffle's order, so it counts 1, 2, 3 as it plays and starts again with Repeat All's
 * next round; under the Shuffle button heard's count, from 1 again past N; at, its queue index,
 * otherwise. */
unsigned playback_place(unsigned at) {
    if (s.active) {
        if (!s.shuffle || at >= s.n || s.cursor >= s.n) return at;
        if (s.ahead && s.history[s.hn - 1] == at) return (s.cursor + s.n - s.ahead % s.n) % s.n;
        return s.order[s.cursor].index == at ? s.cursor : at;
    }
    heard_step();
    return heard.n && at == heard.idx[heard.n - 1] ? (heard.count - 1) % heard.size : at;
}
/* View Queue's rows before the playing one, the last max, oldest first: under advanced play the
 * tracks Previous would go back through, a song's own replays (Repeat Song) once; under the Shuffle
 * button the songs counted before it. */
unsigned playback_played(unsigned *out, unsigned max) {
    unsigned at = (unsigned)M(MCL_POS), i = s.hn, k = 0, last = at;
    if (!s.active) {
        heard_step();
        k = heard.n ? heard.n - 1 : 0;
        i = k > max ? k - max : 0;
        memcpy(out, heard.idx + i, (k - i) * sizeof *out);
        return k - i;
    }
    if (at >= s.n) return 0;
    if (i && s.history[i - 1] == at) --i; /* the playing track tops the history */
    while (i-- > 0 && k < max)
        if (s.history[i] != last && s.history[i] < s.n) out[k++] = last = s.history[i];
    for (unsigned a = 0, b = k; a + 1 < b; ++a, --b) {
        unsigned t = out[a];
        out[a] = out[b - 1];
        out[b - 1] = t;
    }
    return k;
}
/* The track that plays after this one, or -1: Crossfade's next (crossfade.c). Stock preloads pos+1
 * only in order and repeat-all (mclSetPlayMode's modes 0 and 3), repeat-all's wrapping to 0; stock
 * Shuffle (2) goes back after a Previous, to a Play next, or to the draw above. */
static int playback_next(void) {
    if (s.active) return playback_successor(1);
    int mode = M(MCL_MODE);
    if (mode == 2) return shuffle_next(1);
    if (mode != 0 && mode != 3) return -1;
    unsigned at = (unsigned)M(MCL_POS), n = queue() ? deque_size(queue()) : 0;
    if (mode == 3 && n && at + 1 == n) return 0;
    return at + 1 < n ? (int)at + 1 : -1;
}
void playback_poll(void) {
    btmeta_poll();
    ui_thread = pthread_self();
    wheel_pct(); /* the saved sensitivity from the first UI pass */
    if (too_long) {
        too_long = 0;
        toast(tr("Too long to play on the Q2: split it into parts"));
    }
    if (restart_ask) {
        restart_ask = 0;
        toast(tr("Press again to restart"));
    }
    follow_queue(); /* before Crossfade reads the next track */
    xfade_poll(playback_next(), !s.active && M(MCL_MODE) == 2);
    heard_step();   /* the Shuffle button's count, also while nothing shows it */
    up_next_poll(); /* after the draw above, which the Shuffle button's list shows next */
    mono_sync();
    unsigned now = time_now_ms();
    /* Save edits on the next pass. Group quick skips within 5 s of the last save.
     * Poll the position every 5 s, saving steady playback and retrying failures every 30 s.
     * ponytail: a crash can lose the grouped skips. Saving each one would write a whole
     * small advanced queue per skip. Standby flushes after stock stops the player, so a
     * pending skip then resumes at the start of its song. */
    if (s.dirty == PLACE_CHANGED && now - s.snap_at < 5000) return;
    if (!(s.dirty && !s.save_failed)) {
        if (now - s.stamp < (s.save_failed ? 30000u : 5000u) || now - s.poll_stamp < 5000) return;
        s.poll_stamp = now;
        int sec = 0, total = 0;
        mclGetPlayTime(&sec, &total);
        if (now - s.stamp < 30000 && !s.save_failed && mclGetPlayStatus() == 2 &&
            (unsigned)M(MCL_POS) == s.saved_pos && (unsigned)(sec - s.saved_elapsed) <= 35)
            return;
    }
    playback_save(), s.stamp = now;
}

/* Flush a held snapshot or retry a failed checkpoint before a clean end or Standby's suspend. */
void playback_flush(void) {
    if (s.dirty || s.save_failed) playback_save();
}

int ringnav_savequeue(void) {
    ringnav_clean_end(); /* stock's only call is into_poweroff's */
    playback_save();
    return stock_savequeue_trampoline();
}

int ringnav_reboot(void) {
    reboot_record(__builtin_return_address(0)); /* a Bluetooth abnormal reboot's crash log */
    reboot_save(0);
    return stock_reboot_trampoline();
}
int ringnav_checkfw(widget_t *win, void *ctx) {
    reboot_save(win);
    return stock_checkfw_trampoline(win, ctx);
}

/* Stock's folder listing (toolsLoadDirectory), hooked at its entry, so every caller comes here:
 * Folders, its walk to the next or previous folder, SyncLink and the payload's own. A folder that
 * is missing or 0x400 bytes or longer is refused as stock refuses the folders it hides: the list
 * emptied, 0. After stock, a subfolder it gave no path (folder, '/', name and NUL 0x400 bytes or
 * more, its own test; folder_enter won't open it either) is taken out, so the folder walks' copies
 * and joins of a subfolder's path fit. A listing with none is left as stock made it.
 * ponytail: the folder is bounded; each name in it is listed as stock lists it. */
extern int stock_load_directory_trampoline(const char *dir);
static int reachable(void *r) { return I(r, REC_TYPE) != 4 || P(r, REC_PATH); }
int ringnav_load_directory(const char *dir) {
    if (!dir || strlen(dir) >= 0x400) {
        deque_clear(P(tools_pdeq_directory, 0));
        return 0;
    }
    int got = stock_load_directory_trampoline(dir);
    void *dq = P(tools_pdeq_directory, 0);
    unsigned size = deque_size(dq), kept = songs_keep(dq, size, reachable);
    return kept == size ? got : (int)kept;
}

/* Folder view and the recursive scan both count a slash even when the directory
 * already ends in one. A row keeps its name but no path if the join is too long. */
char *ringnav_listing_path(const char *dir, const char *name, char *buf, unsigned len) {
    unsigned n = strlen(dir);
    if (n + len + 2 >= 0x400) return 0;
    /* NOLINTNEXTLINE(bugprone-not-null-terminated-result): the name below supplies the NUL */
    memcpy(buf, dir, n);
    if (!n || dir[n - 1] != '/') buf[n++] = '/';
    memcpy(buf + n, name, len + 1);
    return buf;
}

/* Only toolsLoadDirectory composes kana. Give it a writable name at sp+1096
 * after the path at sp+72. The scan borrows the dirent name until the push. */
char *ringnav_listing_name(const char *dir, const char *name, char *buf, char **path) {
    unsigned len = strlen(name);
    if (len >= 0x400) return 0;
    char *display = buf + 0x400;
    memcpy(display, name, len + 1);
    *path = ringnav_listing_path(dir, name, buf, len);
    return display;
}

/* V1.39 toolsGetDirectoryM3u8 at sp+24. Its extension check saved the final
 * dot just after the cleared row. Both strings live through the push. */
struct playlist_entry {
    char path[512];
    unsigned row[REC_SIZE / 4];
    const char *dot;
};
_Static_assert(__builtin_offsetof(struct playlist_entry, row) == 536 - 24 &&
                   __builtin_offsetof(struct playlist_entry, dot) == 624 - 24,
               "toolsGetDirectoryM3u8 stack layout");

void ringnav_playlist_row(const char *dir, const char *name, void *list, struct playlist_entry *e) {
    unsigned n = strlen(dir), len = strlen(name);
    if (n + len + 2 > sizeof e->path) return;
    /* NOLINTNEXTLINE(bugprone-not-null-terminated-result): the name below supplies the NUL */
    memcpy(e->path, dir, n);
    e->path[n] = '/'; /* a playlist always gets a slash */
    memcpy(e->path + n + 1, name, len + 1);
    char title[sizeof e->path];
    unsigned stem = (unsigned)(e->dot - name);
    memcpy(title, name, stem);
    title[stem] = 0;
    P(e->row, REC_NAME) = title;
    P(e->row, REC_PATH) = e->path;
    _deque_push_back(list, e->row);
}

/* V1.39 tests the last four bytes unless the last dot starts a five-byte
 * extension. For shorter names its four-byte window starts in the dirent
 * header. Keep that window and borrow it only for the format test. */
const char *ringnav_listing_suffix(const char *entry) {
    const char *name = entry + 11;
    unsigned len = strlen(name);
    const char *tail = name + len - 4;
    if (len >= 5 && tail[-1] == '.' && !strrchr(tail, '.')) --tail;
    return tail;
}

/* V1.39 cuts the last extension after copying up to 1,023 bytes. */
static unsigned cue_stem(const char *name) {
    unsigned i = 0, dot = 1023;
    for (; i < 1023 && name[i]; ++i)
        if (name[i] == '.') dot = i;
    return dot < i ? dot : i;
}

/* Both directory walkers keep a deque of CUE names. Borrow each name only
 * for the comparison. Stock copies the first match before erasing it. */
const char *ringnav_find_cue(void *sheets, const char *name, unsigned count, row_it *it) {
    unsigned len = cue_stem(name);
    deque_begin(it, sheets);
    for (unsigned i = 0; i < count; ++i) {
        if (i) iterator_next(it, *it);
        const char *sheet = iterator_get_pointer(*it);
        if (!sheet) sheet = "(null)"; /* stock's snprintf("%s") */
        if (!strncmp(sheet, name, len) && cue_stem(sheet) == len) return sheet;
    }
    return 0;
}

/* Stock passes its audio extension list and the final dot suffix in folder and scan paths.
 * Keep every existing format; TagLib's FileRef already dispatches M4B to MP4. */
char *ringnav_audio_extension(const char *formats, const char *ext) {
    return !strcasecmp(ext, ".m4b") ? (char *)ext : strstr(formats, ext);
}
