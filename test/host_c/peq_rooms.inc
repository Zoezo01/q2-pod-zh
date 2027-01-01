/* The player's real filter, including negotiation and the loader.
 * Keep a read in flight across clicks to exercise cancellation. */
#include "peq.h"
#include <assert.h>
#include <errno.h>
#include <fenv.h>
#include <pthread.h>
#include <stdatomic.h>

char *peq_mpctx;
double peq_pts;
float peq_volume = 1;
int peq_next_flag, peq_length = 10, sought;
int peq_open(af_instance *af);
int hci_id(int number) { return 1; }

static _Thread_local int playing;
enum { AT_OPEN = 1, AT_CLEANUP };
static atomic_int hold, waiting, opens, live, fail;
static int fail_start;
static void pause_loader(int at) {
    if (hold == at && !waiting) {
        waiting = 1;
        while (hold) usleep(100);
        waiting = 0;
    }
}
static void wait_for_loader(void) {
    for (int i = 0; i < 1000 && !waiting; ++i) usleep(1000);
    assert(waiting);
}
static int checked_open(const char *path, int flags) {
    assert(!playing);
    ++opens;
    pause_loader(AT_OPEN);
    return open(path, flags);
}
static void *checked_calloc(size_t n, size_t size) {
    assert(!playing);
    if (atomic_exchange(&fail, 0)) return 0;
    void *p = calloc(n, size);
    assert(p);
    ++live;
    return p;
}
static void checked_free(void *p) {
    if (!p) pause_loader(AT_CLEANUP);
    if (p) --live;
    free(p);
}
#define open checked_open
#define calloc checked_calloc
#define free checked_free
#include "surround.c"
#define pthread_create(...) (fail_start ? EAGAIN : pthread_create(__VA_ARGS__))
#include "room_loader.c"
#undef pthread_create
#undef free
#undef calloc
#undef open

static af_instance af;
static stereo_dsp *d;
static int rate;
static volatile int *feed, *mono, *fade;
static float pcm[4096 * 2];

static volatile int *map_words(const char *path, unsigned count) {
    unsigned bytes = count * sizeof(int);
    int fd = open(path, O_RDWR | O_CREAT | O_TRUNC, 0600);
    assert(fd >= 0 && !ftruncate(fd, bytes));
    void *p = mmap(0, bytes, PROT_WRITE | PROT_READ, MAP_SHARED, fd, 0);
    assert(p != MAP_FAILED && !close(fd));
    return p;
}
static volatile int *flag(const char *path) { return map_words(path, 1); }
static int mode(int id) { return FEED_SURROUND | id << ROOM_SHIFT; }
static void track_channels(int hz, int channels, int setting) {
    rate = hz;
    *feed = setting;
    af = (af_instance){0};
    af_data in = {0, 0, hz, channels, 0x1d, 4};
    assert(peq_open(&af) == 1 && af.control(&af, 0x10000100, &in) == 1);
    d = &((player_state *)af.setup)->stereo;
    peq_pts = 0;
}
static void track(int hz, int setting) { track_channels(hz, 2, setting); }
static int play(int frames, float gain) {
    /* Match the positive zeros used by the end-of-track drain. */
    for (int i = 0; i < 2 * frames; ++i) pcm[i] = gain ? gain * ((i * 37 % 257) - 128) / 128 : 0;
    peq_pts += (double)frames / rate;
    af_data data = {pcm, 8 * frames, rate, 2, 0x1d, 4};
    playing = 1;
    assert(af.play(&af, &data) == &data);
    playing = 0;
    assert(data.audio == pcm && data.len % 8 == 0);
    for (int i = 0; i < data.len / 4; ++i) assert(fabsf(pcm[i]) <= 1);
    return data.len / 8;
}
static void quiet(void) {
    assert(play(1023, 0) == 1023);
    for (int i = 0; i < 2046; ++i) assert(pcm[i] == 0);
}
static void stop(void) {
    peq_next_flag = 1;
    af.uninit(&af);
    peq_next_flag = 0;
    for (int i = 0; i < 1000 && live; ++i) usleep(1000);
    assert(!live);
}
static void changing(int id) {
    *feed = mode(id);
    for (int i = 0; i < 1000 && !d->incoming; ++i) {
        assert(play(233, 1) == 233);
        if (d->request) usleep(100);
    }
    assert(d->incoming && d->incoming->key == room_key(rate, id));
    assert(d->hold > 0 && d->dip > 0);
}
static void settled(int id) {
    for (int i = 0; i < 1000; ++i) {
        assert(play(509, 1) == 509);
        if (!d->incoming && !d->request && !d->hold && !d->dip && d->room && d->room->key == room_key(rate, id) &&
            d->room->wet == rate / 50) return;
        if (d->request) usleep(100);
    }
    assert(!"room did not settle");
}

/* Without a worker the room prepared at open still plays and closes.
 * The next track can start the worker and honour a live change. */
static void loader_start(void) {
    fail_start = 1;
    /* The previous track played before the first DSE setting existed.
     * Enabling it while stopped must take effect on the very first read. */
    const char *saved = CROSSFEED_FILE ".saved";
    assert(!rename(CROSSFEED_FILE, saved));
    track(48000, 0);
    assert(play(1024, .25f) == 1024 && pcm[0] == -.25f);
    stop();
    assert(!rename(saved, CROSSFEED_FILE));
    track(48000, mode(ROOM_SPATIAL));
    struct surround *ready = d->room;
    assert(ready && play(1024, .25f) == 1024 && d->room == ready && !d->request);
    for (int i = 0; i < 2048; ++i) assert(pcm[i] == 0);
    *feed = mode(ROOM_STUDIO);
    assert(play(2048, .2f) == 2048 && d->room && d->room->key == room_key(rate, ROOM_SPATIAL));
    assert(!d->incoming && d->request == room_key(rate, ROOM_STUDIO));
    stop();
    /* A failed load must not apply the requested room's mix to what is still playing. */
    for (int i = 0; i < 2; ++i) {
        track(48000, i ? mode(ROOM_STUDIO) : 0);
        quiet();
        struct surround *old = d->room;
        *feed = mode(ROOM_SPATIAL) | WIDTH_SMART | (18 << WIDTH_SHIFT) | (1 << DYNAMICS_SHIFT);
        assert(play(2048, .2f) == 2048 && d->room == old && !d->incoming);
        assert(d->request == room_key(rate, ROOM_SPATIAL));
        assert(!d->history.smart.choice && !d->history.dynamics.choice);
        if (old) assert(!old->spatial->width && !old->spatial->dynamics);
        stop();
    }
    fail_start = 0;
    track(48000, mode(ROOM_SPATIAL));
    quiet();
    changing(ROOM_STUDIO);
    settled(ROOM_STUDIO);
    stop();
}

/* Each word was missing on the preceding track. There is no audio clock
 * while stopped, so the new track must look again on its first read. */
static void new_controls(void) {
    mono = flag(MONO_FILE);
    *mono = 2;
    track(44100, mode(ROOM_DIRECT));
    assert(play(1024, .25f) == 1024 && !d->room);
    assert(pcm[0] == -.25f && pcm[1] == pcm[0]);
    stop();
    *mono = 0;

    /* Replace the mapped DSE word as demo does at startup. Negotiation
     * and playback must now agree that the room is off. */
    assert(!munmap((void *)feed, sizeof *feed));
    feed = map_words(CROSSFEED_FILE ".tmp", FEED_WORDS);
    assert(!rename(CROSSFEED_FILE ".tmp", CROSSFEED_FILE));
    volatile int *swap = flag(SWAP_FILE), *night = flag(NIGHT_LISTENING_FILE);
    *swap = 1;
    *night = 2;
    track(48000, 0);
    assert(play(1024, .01f) == 1024 && !d->room && !d->request);
    /* The full negative left sample is now on the right. By the third
     * repetition of the 257-frame pattern, its level has risen. */
    assert(pcm[0] > pcm[1] && pcm[2*771+1] < -.01f);
    stop();
    *swap = *night = 0;

    fade = flag(XFADE_FILE);
    *fade = 1000;
    track(48000, 0);
    peq_pts = 8;
    assert(play(1024, .25f) == 512);
    *fade = 0;
    sought = 1;
    peq_pts = 0;
    quiet();
    sought = 0;
    stop();
}

/* The control file can appear after format negotiation. A single byte
 * looks like Surround, but cannot select a room on its own. */
static void late_setting(void) {
    const char *saved = CROSSFEED_FILE ".saved";
    assert(!rename(CROSSFEED_FILE, saved));
    for (int short_file = 0; short_file < 2; ++short_file) {
        if (short_file) {
            int fd = open(CROSSFEED_FILE, O_WRONLY | O_CREAT, 0600);
            unsigned char level = FEED_SURROUND;
            assert(fd >= 0 && write(fd, &level, 1) == 1 && !close(fd));
        }
        track(48000, mode(ROOM_STUDIO));
        assert(!d->room && !d->request);
        if (!short_file) stop();
    }
    assert(!rename(saved, CROSSFEED_FILE));
    settled(ROOM_STUDIO);
    stop();
}

/* No dry audio between rooms, even on the way back up. */
static void switch_level(int from, int to, int hz, int pan) {
    int flags = WIDTH_SMART | (18 << WIDTH_SHIFT) | (1 << DYNAMICS_SHIFT);
    track(48000, mode(from) | flags);
    float before = 0, high = 0, low = 0;
    int settled_blocks = 0;
    for (int i = -60; i < 1000; ++i) {
        for (int j = 0; j < 240; ++j) {
            pcm[2*j] = .25f * sin(2 * M_PI * hz * (i * 240 + j) / 48000);
            pcm[2*j+1] = pan * pcm[2*j];
        }
        stereo_run(d, pcm, 240, mode(i < 0 ? from : to) | flags);
        float power = 0;
        for (int j = 0; j < 480; ++j) power += pcm[j] * pcm[j];
        if (i < 0) {
            if (i >= -20 && power > before) before = power;
            continue;
        }
        if (power > high) high = power;
        if (!i || power < low) low = power;
        if (d->request) usleep(100);
        if (d->room->key != room_key(rate, to) || d->room->wet < rate/50) continue;
        if (d->hold || d->dip || ++settled_blocks < 24) continue;
        assert(high < 1.16f * fmaxf(before, power));
        assert(before > 0 && power > 0 && low == 0);
        stop();
        return;
    }
    assert(!"room did not settle");
}

/* Start with just the headroom gain. The Studio menu also enables width and
 * attacks. While its files load, the old room must keep its own controls. */
static void direct_to_studio(void) {
    track(48000, mode(ROOM_DIRECT));
    quiet();
    hold = AT_OPEN;
    *feed = mode(ROOM_STUDIO) | WIDTH_SMART | (18 << WIDTH_SHIFT) | (1 << DYNAMICS_SHIFT);
    assert(play(1024, .2f) == 1024);
    wait_for_loader();
    assert(play(4096, .2f) == 4096);
    assert(d->request && !d->incoming && !d->room->spatial->width && !d->room->spatial->dynamics);
    hold = 0;
    settled(ROOM_STUDIO);
    assert(fabsf(d->room->spatial->width - .15f) < .0001f);
    assert(d->room->spatial->dynamics == 1);
    stop();
}

/* Crossfeed and the room both attenuate low, out-of-phase bass. An
 * intermediate dry signal is much louder than either endpoint. */
static void crossfeed_level(int from, int to) {
    track(48000, from);
    float before = 0, during = 0, after = 0;
    int stable = 0;
    for (int i = -60; i < 1000; ++i) {
        for (int k = 0; k < 240; ++k) {
            pcm[2*k] = .5f * sin(2 * M_PI * 40 * (i * 240 + k) / 48000);
            pcm[2*k+1] = -pcm[2*k];
        }
        stereo_run(d, pcm, 240, i < 0 ? from : to);
        float power = 0;
        for (int k = 0; k < 480; ++k) power += pcm[k] * pcm[k];
        if (i < 0) {
            if (i >= -20) before = fmaxf(before, power);
            continue;
        }
        during = fmaxf(during, power);
        if (d->request) usleep(100);
        if (d->request || d->feed.ramp || (to == 2 ? d->room != NULL : !d->room || d->room->wet < 960))
            continue;
        if (++stable > 40) after = fmaxf(after, power);
        if (stable == 60) {
            assert(before > 0 && after > 0 && during < 1.16f * fmaxf(before, after));
            stop();
            return;
        }
    }
    assert(!"Crossfeed transition did not settle");
}

/* Turning Surround off while waiting for the new direct sound must
 * restore dry level over the next reads, without a step at either end. */
static void interrupt_switch(void) {
    track(48000, mode(ROOM_SPATIAL));
    quiet();
    changing(ROOM_STUDIO);
    assert(play(960, .1f) == 960 && d->hold && !d->incoming);
    for (int i = 0; i < 1920; ++i) pcm[i] = .5f;
    stereo_run(d, pcm, 17, 0);
    stereo_run(d, pcm + 34, 943, 0);
    assert(!d->room && !d->hold && !d->dip);
    assert(pcm[0] == 0 && pcm[1] == 0 && pcm[1918] == .5f && pcm[1919] == .5f);
    /* Compare consecutive frames of each ear, not one ear with the other. */
    for (int i = 2; i < 1920; ++i)
        assert(pcm[i] >= pcm[i-2] && pcm[i] - pcm[i-2] < .002f);
    stop();
}

static void switches(int hz) {
    track(hz, mode(ROOM_SPATIAL));
    assert(d->room && d->room->key == room_key(hz, ROOM_SPATIAL));
    quiet();
    for (int i = 0; i < 2; ++i) {
        changing(ROOM_STUDIO);
        settled(ROOM_STUDIO);
        changing(ROOM_SPATIAL);
        settled(ROOM_SPATIAL);
    }
    /* Crossfeed, Mono Audio and a route change let go of both banks. */
    changing(ROOM_STUDIO);
    *feed = 2;
    for (int i = 0; i < 5; ++i) assert(play(2048, .1f) == 2048);
    assert(!d->room && !d->incoming && d->feed.on);
    *feed = mode(ROOM_SPATIAL);
    settled(ROOM_SPATIAL);
    *mono = 1;
    for (int i = 0; i < 5; ++i) assert(play(2048, .1f) == 2048);
    assert(!d->room && !d->feed.on && pcm[2046] == pcm[2047]);
    *mono = 0;
    settled(ROOM_SPATIAL);
    changing(ROOM_STUDIO);
    sought = 1;
    quiet();
    sought = 0;
    assert(!d->incoming && d->room->key == room_key(hz, ROOM_STUDIO));
    changing(ROOM_SPATIAL);
    *feed = 0;
    for (int i = 0; i < 5; ++i) assert(play(2048, 0) == 2048);
    assert(!d->room && !d->incoming && !d->request);
    quiet();
    stop();
}

/* A seek cuts both tails. The listener may have reversed the switch or
 * turned Surround off since the incoming room started to play. */
static void seek_during_switch(int keep) {
    track(48000, mode(ROOM_SPATIAL));
    quiet();
    struct surround *old = d->room;
    changing(ROOM_STUDIO);
    *feed = keep ? mode(ROOM_SPATIAL) : 0;
    sought = 1;
    quiet();
    sought = 0;
    assert(d->room == (keep ? old : NULL) && !d->incoming && !d->request);
    if (keep) settled(ROOM_SPATIAL);
    stop();
}

static void rapid(int next) {
    track(48000, mode(ROOM_SPATIAL));
    quiet();
    int before = opens;
    hold = AT_OPEN;
    *feed = mode(ROOM_STUDIO);
    play(1024, .2f);
    wait_for_loader();
    for (int i = 0; i < 61 + next; ++i) {
        *feed = mode(i % 2 ? ROOM_STUDIO : ROOM_SPATIAL);
        assert(play(128, .1f) == 128 && d->room->key == room_key(rate, ROOM_SPATIAL));
    }
    hold = 0;
    settled(next ? ROOM_STUDIO : ROOM_SPATIAL);
    /* Cancelling can settle immediately while the worker still has the second file to read. */
    for (int i = 0; i < 1000 && opens < before + 2; ++i) usleep(1000);
    assert(opens == before + 2 * (1 + next));
    changing(next ? ROOM_SPATIAL : ROOM_STUDIO);
    stop();
}

/* A new track can start before the old filter is uninitialized. Its request
 * must survive cancellation of the old filter's outstanding read. */
static void overlap(int hz) {
    track(48000, mode(ROOM_SPATIAL));
    quiet();
    hold = AT_OPEN;
    *feed = mode(ROOM_STUDIO);
    play(1024, .1f);
    wait_for_loader();
    assert(d->request);
    af_instance old = af;
    track(hz, mode(ROOM_SPATIAL));
    quiet();
    *feed = mode(ROOM_STUDIO);
    play(1024, .1f);
    assert(d->request);
    old.uninit(&old);
    hold = 0;
    settled(ROOM_STUDIO);
    stop();
}

/* The old request finished, but its room is still waiting for the audio
 * thread. Keep the loader in cleanup while a different rate takes over. */
static void stale_room(void) {
    track(44100, mode(ROOM_SPATIAL));
    quiet();
    *feed = mode(ROOM_STUDIO);
    assert(play(128, .1f) == 128 && d->request);
    for (int i = 0; i < 1000 && !__atomic_load_n(&ready, __ATOMIC_ACQUIRE); ++i) usleep(1000);
    assert(__atomic_load_n(&ready, __ATOMIC_ACQUIRE));
    hold = AT_CLEANUP;
    *feed = mode(ROOM_SPATIAL);
    assert(play(128, .1f) == 128 && !d->request);
    wait_for_loader();
    af_instance old = af;
    track(48000, 0);
    *feed = mode(ROOM_STUDIO);
    assert(play(1024, .5f) == 1024 && pcm[0] == -.5f);
    assert(!d->room && !d->incoming && d->request == room_key(48000, ROOM_STUDIO));
    old.uninit(&old);
    hold = 0;
    settled(ROOM_STUDIO);
    stop();
}

/* Corrupt one WAVE field at a time in the private copy. The samples and
 * their checksum are intact, so only the header can reject the file. */
static void bad_headers(int id, int part) {
    int fd = open(files[id][part].path, O_RDWR);
    assert(fd >= 0);
    for (int offset = 0; offset < 56; offset += 4) {
        unsigned saved, bad = 0;
        assert(pread(fd, &saved, 4, offset) == 4);
        assert(pwrite(fd, &bad, 4, offset) == 4);
        assert(!room_prepare(room_key(48000, id)) && !live);
        assert(pwrite(fd, &saved, 4, offset) == 4);
    }
    /* A finite but wrong last tap must be rejected even when converting
     * the response to 44.1 kHz, before any resampling can hide the edit. */
    off_t last = lseek(fd, -4, SEEK_END);
    float saved;
    assert(pread(fd, &saved, 4, last) == 4);
    float bad[] = {saved == .5f ? -.5f : .5f, NAN};
    for (int i = 0; i < 2; ++i) {
        assert(pwrite(fd, &bad[i], 4, last) == 4);
        assert(!room_prepare(room_key(48000, id)) && !live);
        assert(!room_prepare(room_key(44100, id)) && !live);
    }
    assert(!ftruncate(fd, last));
    assert(!room_prepare(room_key(48000, id)) && !live);
    assert(pwrite(fd, &saved, 4, last) == 4);
    assert(!close(fd));
}

/* The selected room is missing before playback. A retry can recover while
 * audio is running, or fail again and leave the attenuated path in place. */
static void missing_room(int id, int recover) {
    const char *file = files[id][recover].path, *saved = PEQ_ROOT "/etc/backup";
    assert(!rename(file, saved));
    track(recover ? 44100 : 48000, mode(id));
    hold = AT_OPEN;
    assert(play(1, .5f) == 1 && fabsf(pcm[0] + .199054f) < .00001f);
    wait_for_loader();
    assert(!d->room && d->request && feed[FEED_UNAVAILABLE]);
    if (recover) assert(!rename(saved, file));
    hold = 0;
    for (int i = 0; i < 1000; ++i) {
        assert(play(128, .5f) == 128);
        assert(fabsf(pcm[0] + .199054f) < .00001f);
        if (d->room || __atomic_load_n(&wanted, __ATOMIC_ACQUIRE) == -(d->request | FAILED)) break;
        usleep(1000);
    }
    if (recover) {
        assert(d->room && !feed[FEED_UNAVAILABLE]);
        /* The new room's delay is still filling. No full-scale dry burst. */
        assert(play(1024, .5f) == 1024);
        for (int i = 0; i < 2048; ++i)
            assert(fabsf(pcm[i] - .19905359f * ((i * 37 % 257) - 128) / 128) < .00001f);
        settled(id);
        assert(!ramp_on(&d->fallback));
    } else {
        assert(__atomic_load_n(&wanted, __ATOMIC_ACQUIRE) == -(d->request | FAILED));
        assert(play(1024, .5f) == 1024 && fabsf(pcm[0] + .199054f) < .00001f);
        *feed = 0;
        assert(play(1024, .5f) == 1024 && !feed[FEED_UNAVAILABLE]);
        assert(play(1, .5f) == 1 && pcm[0] == -.5f);
        /* A live request from Off also falls back once retries run out. */
        *feed = mode(id);
        for (int i = 0; i < 1000 && !feed[FEED_UNAVAILABLE]; ++i) {
            assert(play(128, .5f) == 128);
            usleep(1000);
        }
        assert(feed[FEED_UNAVAILABLE] && play(1024, .5f) == 1024);
        assert(play(1, .5f) == 1 && fabsf(pcm[0] + .199054f) < .00001f);
        /* Presets Off can recover while the room file is still missing. */
        int before = opens;
        *feed = mode(ROOM_DIRECT);
        settled(ROOM_DIRECT);
        assert(!feed[FEED_UNAVAILABLE] && !ramp_on(&d->fallback) && opens == before);
        assert(!rename(saved, file));
    }
    stop();
}

static void failures(void) {
    missing_room(ROOM_SPATIAL, 0);
    missing_room(ROOM_STUDIO, 1);
    /* Lose the first allocation in both directions. No further click or new track. */
    for (int id = ROOM_SPATIAL; id < ROOM_LIMIT; ++id) {
        track(48000, mode(id == ROOM_SPATIAL ? ROOM_STUDIO : ROOM_SPATIAL));
        quiet();
        int before = opens;
        fail = 1;
        *feed = mode(id);
        settled(id);
        assert(!fail && opens == before + (id == ROOM_DIRECT ? 0 : 3));
        stop();
    }
    track(48000, mode(ROOM_SPATIAL));
    quiet();
    struct surround *old = d->room;
    const char *file = files[ROOM_STUDIO][1].path, *saved = PEQ_ROOT "/etc/backup";
    for (int i = 1; i < 4; ++i) {
        if (i == 1) assert(!rename(file, saved)); /* missing */
        if (i == 2) { /* truncated */
            int fd = open(file, O_CREAT | O_WRONLY, 0600);
            assert(fd >= 0 && write(fd, "RIFF", 4) == 4 && !close(fd));
        }
        if (i == 3) { /* correct length and format, wrong measurement */
            assert(!unlink(file) && !link(files[ROOM_SPATIAL][1].path, file));
        }
        int before = opens;
        *feed = mode(ROOM_STUDIO);
        if (i == 2) {
            /* A new click while the worker still handles the cancellation
             * below. Both wake-ups see the same key. Only one may claim it. */
            assert(waiting && play(128, .1f) == 128);
            hold = 0;
        }
        for (int k = 0; k < 1000 && (k < 128 || opens < before + 4); ++k) {
            assert(play(1024, .1f) == 1024 && d->room == old && !d->incoming);
            assert(!ramp_on(&d->fallback) && !feed[FEED_UNAVAILABLE]);
            usleep(500);
        }
        assert(opens == before + 4);
        if (i == 3) break;
        if (i == 1) hold = AT_CLEANUP;
        *feed = mode(ROOM_SPATIAL);
        settled(ROOM_SPATIAL);
        if (i == 1) wait_for_loader();
    }
    assert(!unlink(file) && !rename(saved, file));
    /* After a persistent error, the next gapless track gets a fresh attempt. */
    peq_pts = 9;
    play(1024, .1f);
    af.uninit(&af);
    track(48000, mode(ROOM_STUDIO));
    assert(play(1024, 0) == 1024 && d->room == old && pcm[0] != 0);
    settled(ROOM_STUDIO);
    stop();
}

/* Crossfeed and its limiter play on while the loader reads, then blend into the room. */
static void from_crossfeed(int hz) {
    track(hz, 3);
    for (int i = 0; i < 8; ++i) assert(play(4096, .5f) == 4096);
    assert(d->feed.to == 3 && !d->feed.ramp && !d->room);
    hold = AT_OPEN;
    *feed = mode(ROOM_STUDIO);
    for (int i = 0; i < 32; ++i) {
        assert(play(1024, 1.4f) == 1024 && !d->room);
        assert(d->feed.to == 3 && d->feed.mix == 1 && d->feed.peak > 0);
    }
    wait_for_loader();
    hold = 0;
    for (int i = 0; i < 1000 && d->feed.on; ++i) {
        assert(play(509, 1.4f) == 509);
        if (d->request) usleep(100);
    }
    assert(d->room && !d->feed.on);
    settled(ROOM_STUDIO);
    stop();
}

static int finish_format(const void *next, int format) {
    af_data data = {pcm, 0, rate, 2, format, format == 9 ? 2 : format == 0x11 ? 3 : 4};
    playing = 1;
    assert(peq_finish(&af, &data, sizeof pcm, next) == &data);
    playing = 0;
    assert(!data.len || (data.format == 0x1d && data.bps == 4 && !(data.len % 8)));
    return data.len / 8;
}
static int finish(const void *next) { return finish_format(next, 9); }

/* A filter after the room can return its own output block. */
static af_data *take_tail(af_instance *filter, af_data *in) {
    assert(filter->data && !filter->data->len && in->len > 0);
    *filter->data = *in;
    return filter->data;
}

/* A last-frame impulse is still wholly inside the room at EOF. At every
 * rate its last block must match letting the same filter keep playing. */
static void endings(int hz, int id) {
    static float reference[25 * 4096 * 2];
    for (int pass = 0; pass < 2; ++pass) {
        track(hz, mode(id));
        peq_pts = 9;
        pcm[0] = .75f, pcm[1] = 0;
        af_data data = {pcm, 8, hz, 2, 0x1d, 4};
        af.play(&af, &data);
        assert(!pcm[0] && !pcm[1]);
        int frames = (hz / 4 + 4095) / 4096 * 4096;
        if (!pass) {
            for (int i = 0; i < frames; i += 4096) {
                assert(play(4096, 0) == 4096);
                memcpy(reference + 2*i, pcm, sizeof pcm);
            }
        } else {
            peq_next_flag = 1;
            assert(!finish(0));
            peq_next_flag = 0;
            int next[52] = {[0x3c/4] = 48000, [0x44/4] = 2};
            /* No decoder buffer or too little space. Only the downstream
             * filter gets the drain, once, and its output reaches the caller. */
            data.len = 0;
            if (hz == 48000) data.audio = 0;
            int cap = data.audio ? 8 : sizeof pcm;
            af_data out = {0};
            af_instance before = {.play = take_tail, .next = &af}, after = {.play = take_tail, .data = &out};
            af.next = &after;
            assert(peq_finish(&before, &data, cap, hz == 48000 ? 0 : (const char *)next) == &out);
            int n = out.len / 8;
            assert(out.audio && out.audio != pcm && n > 0 && n <= frames);
            if (id == ROOM_DIRECT)
                assert(n < hz / 25 && !memcmp(out.audio, reference, 8 * n));
            else {
                float *tail = out.audio;
                assert(n > hz / 10 && n < hz / 4 && !tail[2*n-1] && !tail[2*n-2]);
                /* Look across quiet gaps for the last audible frame in either ear.
                 * The final 4 ms taper both ears together, down to zero. */
                int last = 0, fade = hz / 250;
                for (int i = 0; i < 2 * frames; ++i)
                    if (fabsf(reference[i]) >= 0x1p-16f) last = i / 2 + 1;
                assert(n == last + fade && !memcmp(tail, reference, 8 * last));
                for (int i = last; i < n; ++i)
                    for (int c = 0; c < 2; ++c) {
                        float want = reference[2*i+c] * ((float)(n-1-i) / fade);
                        assert(fabsf(tail[2*i+c] - want) < 1e-10f);
                    }
                double energy = 0, lost = 0;
                for (int i = 0; i < 2 * frames; ++i) {
                    double e = reference[i] - (i < 2*n ? tail[i] : 0);
                    energy += reference[i] * reference[i];
                    lost += e * e;
                }
                assert(lost < 1e-5 * energy);
            }
            for (int c = 0; c < 2; ++c) {
                int peak = 0;
                for (int i = 1; i < frames; ++i)
                    if (fabsf(reference[2*i+c]) > fabsf(reference[2*peak+c])) peak = i;
                if (id == ROOM_DIRECT && c == 1)
                    assert(fabsf(reference[2*peak+c]) < 1e-6f);
                else
                    assert(peak < n && reference[2*peak+c] != 0);
            }
            assert(!finish(0));
            af.next = 0;
        }
        stop();
    }
    /* Silence that already covered the reflection time adds no new pause. */
    track(hz, mode(id));
    play(4096, .1f);
    for (int i = 0; i < hz / 3; i += 4096) play(4096, 0);
    int n = finish(0);
    assert(n > 0 && n < hz / 25);
    stop();
    if (id != ROOM_DIRECT) {
        track(hz, mode(id));
        for (int i = 0; i < hz / 3; i += 4096) play(4096, 0);
        play(1, .75f);
        assert(finish(0) > hz / 10); /* the last partial block restarts the decay */
        stop();
    }
}

/* Seek and replay with different controls. Muting the reflection bank
 * should change both the mono and stereo halves of the input. */
static void spatial_routing(int hz, int id) {
    int width = WIDTH_SMART | (18 << WIDTH_SHIFT), low = 1 << DYNAMICS_SHIFT;
    int base = mode(id);
    track(hz, base);
    float reference[4][4096 * 2];
    for (int pass = 0; pass < (id == ROOM_DIRECT ? 4 : 5); ++pass) {
        int flags[] = {low, low | width, 0, low, low};
        *feed = base | flags[pass];
        sought = pass != 0;
        if (pass == 4) {
            spatial *x = d->room->spatial;
            memset(x->early.h, 0, x->early.count * SHORT_BINS * sizeof(response));
            memset(x->room.h, 0, x->room.count * BINS * sizeof(response));
        }
        unsigned seed = 74;
        double delta[2] = {0};
        for (int block = 0; block < 4; ++block) {
            for (int i = 0; i < 8192; ++i) {
                seed = 1664525u * seed + 1013904223u;
                /* Mono, then a shared lead with stereo detail to widen.
                 * Independent channels can already be too wide for Smart Width. */
                pcm[i] = (int)seed * 0x1p-34f;
                if (i & 1) pcm[i] = block < 2 ? pcm[i-1] : .5f * pcm[i-1] + .7f * pcm[i];
            }
            af_data data = {pcm, sizeof pcm, hz, 2, 0x1d, 4};
            assert(af.play(&af, &data) == &data && data.len == sizeof pcm);
            sought = 0;
            if (!pass) memcpy(reference[block], pcm, sizeof pcm);
            for (int i = 0; i < 8192; ++i) {
                double diff = pcm[i] - reference[block][i];
                delta[block / 2] += diff * diff;
            }
        }
        if (pass == 1) assert(delta[0] < 1e-10 && delta[1] > 1e-4);
        if (pass == 4) assert(delta[0] > 1e-3 && delta[1] > 1e-3);
        if (pass == 2) assert(delta[0] > 1e-4); /* Dynamics changed the attack */
        if (pass == 3) assert(!delta[0] && !delta[1]); /* seek resets both histories */
    }
    stop();
}

/* The unbounded shelf cascade would overflow a float before the room
 * or Dynamics could measure it. play() checks every output sample. */
static void stacked_shelves(void) {
    peq_preset p;
    peq_default(&p);
    p.bypass = 0;
    p.automatic = 1;
    p.count = 20;
    for (int i = 0; i < p.count; ++i) p.bands[i] = (peq_band){1, 1, 1000, 24, 10};
    assert(peq_save(PEQ_ACTIVE, &p, 1) == 1);
    for (int id = ROOM_SPATIAL; id < ROOM_LIMIT; ++id) {
        track(48000, mode(id) | (1 << DYNAMICS_SHIFT));
        feclearexcept(FE_INVALID | FE_OVERFLOW);
        for (int i = 0; i < 5; ++i) assert(play(4096, .5f) == 4096);
        assert(!fetestexcept(FE_INVALID | FE_OVERFLOW));
        stop();
    }
    assert(!unlink(PEQ_ACTIVE));
}

/* Measure the new attack and a held tone separately in the same output.
 * The two lower tones start together to trigger the shared detector. */
static void spatial_dynamics(int hz, int id) {
    const double step = 2 * 3.141592653589793 / 512;
    double power[2][2];
    for (int low = 0; low <= 1; ++low) {
        int flags = mode(id) | WIDTH_SMART | (18 << WIDTH_SHIFT) | (low << DYNAMICS_SHIFT);
        track(hz, flags);
        for (int block = 0; block < 2; ++block) {
            for (int i = 0; i < 4096; ++i) {
                double t = step * (i % 512);
                float v = .05 * sin(32 * t);
                if (block && i >= 2048) v += .16 * sin(t) + .10 * sin(4 * t);
                pcm[2*i] = pcm[2*i+1] = v;
            }
            stereo_run(d, pcm, 4096, flags);
        }
        unsigned start = 2048 + arrival(d->room, hz) + PEAK_DELAY;
        assert(start + 512 <= 4096);
        for (int held = 0; held <= 1; ++held) {
            double re = 0, im = 0;
            for (int i = 0; i < 512; ++i) {
                double t = step * i;
                double v = pcm[2*(start+i)] * (1 - cos(t));
                re += v * cos((held ? 32 : 4) * t);
                im += v * sin((held ? 32 : 4) * t);
            }
            power[low][held] = re*re + im*im;
        }
        stop();
    }
    assert(power[0][0] > 0 && power[1][0] > 1.12 * power[0][0]);
    assert(fabs(power[1][1] - power[0][1]) < .02 * power[0][1]);
}

/* A panned kick and energy above the taper must neither trigger the
 * detector nor hide a quieter stereo entrance in the middle. */
static void side_onsets(int hz) {
    struct surround *s = room_prepare(room_key(hz, ROOM_DIRECT));
    assert(s);
    spatial *x = s->spatial;
    memset(s->sum, 0, SHORT_BINS * sizeof(pair));
    s->sum[2].l.re[0] = 10;   /* bin 2, below 100 Hz */
    s->sum[64].r.re[2] = 10;  /* bin 448, above 19 kHz */
    s->sum[24].l.re[0] = s->sum[24].r.re[0] = 1;
    spatial_power(x, s->sum);
    assert(studio_side_rise(x) == 0);
    s->sum[24].r.re[0] = .5f;
    spatial_power(x, s->sum);
    assert(studio_side_rise(x) > .9f);
    for (int i = 0; i < 20; ++i) studio_side_rise(x);
    assert(studio_side_rise(x) == 0); /* sustained */
    reset_room(s, hz, 0);
    spatial_power(x, s->sum);
    assert(studio_side_rise(x) > .9f); /* the same entrance after a seek */
    checked_free(s);
}

/* A tone midway across the 6.21 kHz boundary falls on just two lines of the sine window.
 * Compare it with two distinct notes of equal combined power in the same ear. */
static void spatial_auto(int hz, int id) {
    int edge = hz == 44100 ? 145 : 133;
    int flags = mode(id) | WIDTH_SMART | (WIDTH_AUTO << WIDTH_SHIFT) |
                (DYNAMICS_AUTO << DYNAMICS_SHIFT);
    for (int split = 0; split <= 1; ++split) {
        track(hz, flags);
        spatial *x = d->room->spatial;
        for (int block = 0; block < 36; ++block) {
            for (int i = 0; i < 4096; ++i) {
                double t = 2 * M_PI * (i % (2 * WINDOW)) / WINDOW;
                double mid = sin(12.5 * t) + sin(42.5 * t);
                double pan = split ? sin((edge-2.5) * t) + sin((edge+1.5) * t)
                                   : sqrt(2) * sin((edge-.5) * t);
                int frame = (block - 32) * 4096 + i;
                float gain = .05f * (frame < 0 ? 1 : exp(-8.0 * frame / hz));
                pcm[2*i] = gain * (mid + pan);
                pcm[2*i+1] = gain * mid;
            }
            stereo_run(d, pcm, 4096, flags);
            if (block == 31) {
                /* L-R power is a third of L and R power combined. Spatial's
                 * slow meter discounts 70% of one note, only 35% of the pair. */
                float weight = id == ROOM_SPATIAL ? (split ? .65f : .30f) : 1;
                assert(x->automatic && x->dynamics == DYNAMICS_AUTO);
                assert(fabsf(x->stream.meter.share - 1.f / 3) < .001f);
                assert(fabsf(x->stream.meter.average - weight / 3) < .01f);
                assert(x->gain[edge-1][1] == 1 && x->angle[edge-1][0] == 1 && !x->stream.scene.trim);
            }
        }
        /* Both rooms ease the fading treble equally in the direct and reflected
         * paths. Only Spatial also reduces later reflections as the centre fades. */
        float gain = x->gain[edge-1][1];
        assert(fabsf(x->angle[edge-1][0] - gain) < 1e-5f);
        if (id == ROOM_DIRECT)
            assert(gain == 1);
        else
            assert(gain >= .945f && gain < .99f);
        if (id == ROOM_SPATIAL)
            assert(x->stream.scene.trim > 0 && x->stream.scene.trim <= .20f);
        else
            assert(!x->stream.scene.trim);
        stop();
    }
}

/* The same L+R fade in both bands. Only the stereo tail should trim
 * Spatial's late reflections, even when the centre falls just as slowly. */
static void spatial_long_decay(int hz) {
    for (int split = 0; split <= 1; ++split) {
        track(hz, mode(ROOM_SPATIAL));
        float gain = .05f, step = expf(-1.15f / hz);
        for (int n = 0; n < 2 * hz; n += 4096) {
            for (int i = 0; i < 4096; ++i) {
                double t = 2 * M_PI * i / WINDOW;
                float low = gain * sin(12.5 * t), high = gain * sin(42.5 * t);
                pcm[2*i] = split ? 2 * low : low + high;
                pcm[2*i+1] = split ? 2 * high : low + high;
                gain *= step;
            }
            stereo_run(d, pcm, 4096, *feed);
        }
        scene_state *scene = &d->room->spatial->stream.scene;
        assert(scene->recent.fall > 0);
        assert(split ? scene->trim > .15f : scene->trim == 0);
        stop();
    }
}

/* Let one or both channels go silent while the coherence estimates decay. */
static void spatial_tail(int hz, int id) {
    feclearexcept(FE_UNDERFLOW);
    struct surround *s = room_prepare(room_key(hz, id));
    assert(s && !fetestexcept(FE_UNDERFLOW));
    s->spatial->width = .15f;
    s->spatial->dynamics = 1;
    float *in = s->spatial->stream.signal + 2 * DIRECT;
    /* A fading channel still has nonzero samples before digital silence. */
    for (int i = 0; i < WINDOW; ++i) {
        float wave = sinf(.05f * i);
        in[2*i] = .1f * wave;
        in[2*i+1] = 1e-20f * wave;
    }
    feclearexcept(FE_UNDERFLOW);
    float zero = 0;
    assert(delay_score(s->spatial, in, 0, 4, &zero) == 0 && zero == 0); /* startup L/R check */
    assert(!fetestexcept(FE_UNDERFLOW));
    memset(s->sum, 0, SHORT_BINS * sizeof(pair));
    s->sum[1].l.re[0] = 1e-20f;
    s->sum[1].r.im[0] = -1e-20f;
    spatial_power(s->spatial, s->sum);
    assert(!fetestexcept(FE_UNDERFLOW));
    /* Almost mono above the bass band. Squaring this tiny relative
     * difference twice would underflow in the quiet bands. */
    for (int k = 10; k <= FREQ; ++k) {
        double *p = s->spatial->power[k];
        p[0] = p[1] = .5;
        p[2] = .5 - 5e-14;
    }
    studio_split(s->spatial, s->sum, s->past, in, id);
    assert(!fetestexcept(FE_UNDERFLOW));
    spatial_hop(s, 0, 0);
    assert(!fetestexcept(FE_UNDERFLOW));
    for (int keep = 0; keep <= 1; ++keep) {
        for (int i = 0; i < WINDOW; ++i)
            in[2*i] = in[2*i+1] = .1f * sinf(2 * 3.14159265f * i / 48);
        for (int i = 0; i < 20; ++i) spatial_hop(s, 0, 0);
        for (int i = 0; i < WINDOW; ++i) {
            if (!keep) in[2*i] = 0;
            in[2*i+1] = 0;
        }
        feclearexcept(FE_UNDERFLOW);
        for (int i = 0; i < 320; ++i) spatial_hop(s, 0, 0);
        assert(!fetestexcept(FE_UNDERFLOW));
    }
    checked_free(s);
}

/* The long wet bank has its own partial sums, even without extra speakers.
 * Neither the last loader FFT nor the old upper bins can reach silence. */
static void room_silence(int hz, int id) {
    track(hz, mode(id) | WIDTH_SMART | (18 << WIDTH_SHIFT) | (1 << DYNAMICS_SHIFT));
    int blocks = 3 * hz / room_rate(hz);
    for (int pass = 0; pass < 2; ++pass) {
        if (pass) {
            for (int i = 0; i < blocks; ++i) play(4096, .1f);
            sought = 1;
        }
        for (int i = 0; i < blocks; ++i) {
            assert(play(4096, 0) == 4096);
            sought = 0;
            for (int j = 0; j < 8192; ++j) assert(!pcm[j]);
        }
    }
    stop();
}

/* Matching the decoder output keeps the delay for the next track.
 * If it changes, the last pulse must play before the PCM reopens. */
static void preload_format(const void *next, int same, int other) {
    track(48000, mode(ROOM_DIRECT));
    play(1024, .5f);
    assert(!finish_format(next, same));
    int n = finish_format(next, other);
    assert(n > 1428 && fabsf(pcm[2 * (1428 - 1024)]) > .2f);
    assert(!finish(next));
    stop();
}

static void joins(void) {
    track(48000, mode(ROOM_STUDIO));
    peq_pts = 9;
    play(2041, .1f);
    struct surround *a = d->room;
    assert(a->detector.at == 2041 % BATCH);
    /* A FLAC preload has only STREAMINFO, an MP3 has its count in wf. */
    unsigned char info[34] = {[10] = 0x0b, [11] = 0xb8, [12] = 2, [13] = 0xf0};
    int next[52] = {[2] = 0x43614c66, [0xc8/4] = (int)info, [0xcc/4] = sizeof info};
    assert(!finish(next));
    af.uninit(&af);
    track(48000, mode(ROOM_STUDIO));
    assert(play(2048, 0) == 2048 && d->room == a && pcm[0] != 0); /* gapless tail */
    assert(a->detector.at == (2041 + 2048) % BATCH);
    peq_pts = 9;
    play(2048, 5);
    assert(d->feed.peak > 0);
    sought = 1;
    quiet(); /* discard the lookahead and the held gain together */
    sought = 0;
    assert(a->detector.at == 1023 % BATCH && !d->feed.peak);
    play(2048, .1f);
    unsigned short wf[] = {0x55, 2, 48000, 0};
    next[2] = 0x55, next[0x3c/4] = 48000, next[0xc4/4] = (int)wf;
    assert(!finish(next));
    next[2] = wf[0] = 0x161, next[0x3c/4] = 0; /* WMA has both fields in wf */
    assert(!finish_format(next, 0x1d));
    wf[1] = 1;
    assert(finish_format(next, 0x1d) > 0);
    af.uninit(&af);
    track(44100, mode(ROOM_STUDIO));
    quiet(); /* different rate */
    stop();

    /* The preload still says S16 at both depths. Only STREAMINFO tells
     * us that the PCM will reopen and lose the delayed final pulse. */
    next[2] = 0x43614c66;
    next[0xc4/4] = 0;
    for (int wide = 0; wide <= 1; ++wide) {
        info[12] = 2 + wide;
        info[13] = wide ? 0x70 : 0xf0;
        preload_format(next, wide ? 0x19 : 9, wide ? 9 : 0x19);
    }

    /* Packed 24-bit PCM stays packed, while 24-bit ALAC becomes S32. */
    static const struct { int codec; unsigned short bits; int same, other; } formats[] = {
        {1, 24, 0x11, 0x19}, {0x63616c61, 24, 0x19, 0x11}, {0x63616c61, 16, 9, 0x19},
        {0x55, 0, 9, 0x1d}, {0x566f, 0, 0x1d, 9}, /* MP3 and Vorbis */
    };
    for (unsigned i = 0; i < sizeof formats / sizeof *formats; ++i) {
        unsigned short wave[8] = {0, 2, 48000, [7] = formats[i].bits};
        int stream[52] = {[2] = formats[i].codec, [0xc4/4] = (int)wave};
        preload_format(stream, formats[i].same, formats[i].other);
    }

    /* Other decoders carry only when the codec tag matches too. */
    int old[3] = {[2] = 0x1234}, mp[12] = {[0x2c/4] = (int)old};
    int stream[52] = {[2] = old[2], [0x3c/4] = 48000, [0x44/4] = 2};
    track(48000, mode(ROOM_DIRECT));
    play(1024, .5f);
    peq_mpctx = (char *)mp;
    assert(!finish(stream));
    ++stream[2];
    assert(finish(stream) > 0);
    peq_mpctx = 0;
    stop();

    /* Raw AAC has no sh_audio format yet. The 22.05 kHz core in HE-AAC
     * can decode at 44.1, so it cannot establish a same-rate join. */
    unsigned char h[] = {0xff, 0xf1, 0x50, 0x80, 1, 0x1f, 0xfc, 0};
    int packet[11] = {sizeof h, [0x28/4] = (int)h};
    int ds[19] = {[0x48/4] = (int)packet};
    int raw[52] = {(int)ds, 0, 0x4134504d};
    static const struct { unsigned char at, value; } bad[] = {
        {2, 0x5c}, {3, 0x40}, /* 22.05 kHz or mono */
        {0, 0xfe}, {1, 0xf3}, {4, 2}, /* bad sync, layer or packet length */
    };
    for (unsigned i = 0; i < sizeof bad / sizeof *bad; ++i) {
        track(44100, mode(ROOM_STUDIO));
        play(1024, .1f);
        assert(!finish_format(raw, 0x1d));
        unsigned char saved = h[bad[i].at];
        h[bad[i].at] = bad[i].value;
        assert(finish_format(raw, 0x1d) > 0);
        h[bad[i].at] = saved;
        stop();
    }

    *fade = 1000;
    track(48000, mode(ROOM_STUDIO));
    peq_pts = 6;
    int held = 0;
    for (int i = 0; i < 187; ++i) held += 1024 - play(1024, .4f);
    assert(held > 0);
    info[12] = 2, info[13] = 0xf0; /* same-rate S16 preload */
    assert(finish(next) > 0); /* the delayed frames join this track's own fade */
    af.uninit(&af);
    *fade = 0;
    track(48000, mode(ROOM_STUDIO));
    assert(play(1024, 0) == 1024 && pcm[0] != 0); /* the held tail is mixed once */
    changing(ROOM_SPATIAL);
    settled(ROOM_SPATIAL);
    for (int i = 0; i < 90; ++i) assert(play(1024, 0) == 1024);
    quiet();
    stop();
}

/* Change width and Dynamics during a note. Only the active renderer
 * should control them, even on a short read or a return to plain width. */
static void live_controls(int id) {
    int base = mode(id) | (18 << WIDTH_SHIFT);
    track(48000, base | (SPECTRAL_FULL << CONTRAST_SHIFT));
    assert(d->room && d->room->key == room_key(rate, id));
    int flags[] = {0, WIDTH_SMART, WIDTH_SMART | (DYNAMICS_AUTO << DYNAMICS_SHIFT),
                   WIDTH_SMART | (2 << DYNAMICS_SHIFT), DYNAMICS_AUTO << DYNAMICS_SHIFT,
                   1 << DYNAMICS_SHIFT, WIDTH_SMART, 0};
    for (unsigned i = 0; i < sizeof flags / sizeof *flags; ++i) {
        *feed = base | flags[i];
        assert(play(241, .1f) == 241);
        spatial *x = d->room->spatial;
        assert(fabsf(x->width - (flags[i] & WIDTH_SMART ? .15f : 0)) < .0001f);
        assert(x->dynamics == flags[i] >> DYNAMICS_SHIFT);
        assert(!d->history.smart.choice && !d->history.dynamics.choice);
        assert(d->width.choice == (flags[i] & WIDTH_SMART ? 0 : 18));
    }
    /* Bad samples can reach both paths during the slide to dry. */
    pcm[0] = NAN;
    pcm[1] = INFINITY;
    stereo_run(d, pcm, 1, 0);
    assert(isfinite(pcm[0]) && isfinite(pcm[1]));
    /* With width neutral the dry half reaches the room mixer unfiltered. */
    *feed = mode(id);
    assert(play(1024, .1f) == 1024);
    pcm[2*479] = -INFINITY;
    pcm[2*479+1] = NAN;
    stereo_run(d, pcm, 480, 0);
    for (int i = 0; i < 960; ++i) assert(isfinite(pcm[i]));
    stop();
}

/* Moving Auto's reference keeps the same room, detector and control bits.
 * Outside a room the same Auto choice must still start a new 20 ms slide. */
static void live_bias(void) {
    int automatic = WIDTH_SMART | (WIDTH_AUTO << WIDTH_SHIFT);
    for (int id = ROOM_SPATIAL; id < ROOM_LIMIT; ++id) {
        int base = mode(id) | automatic | (DYNAMICS_AUTO << DYNAMICS_SHIFT) |
                   (SPECTRAL_PRESENCE << CONTRAST_SHIFT);
        track(48000, base | (10 << BIAS_SHIFT));
        struct surround *s = d->room;
        assert(s && s->key == room_key(48000, id));
        int ids[] = {10, 20, 0};
        float widths[] = {.50f, .10f, .30f};
        for (int i = 0; i < 3; ++i) {
            *feed = base | (ids[i] << BIAS_SHIFT);
            assert(play(1024, .2f) == 1024 && d->room == s && !d->dip && !d->request);
            spatial *x = s->spatial;
            assert(x->automatic && fabsf(x->width - widths[i]) < 1e-6f);
            assert(x->response == x->presence && x->dynamics == DYNAMICS_AUTO);
        }
        stop();
    }
    track(48000, automatic);
    assert(play(1024, .2f) == 1024);
    *feed = automatic | (10 << BIAS_SHIFT);
    assert(play(480, .2f) == 480 && fabsf(d->history.smart.mix - .40f) < 1e-6f);
    *feed = automatic | (20 << BIAS_SHIFT);
    assert(play(480, .2f) == 480 && fabsf(d->history.smart.mix - .25f) < 1e-6f);
    assert(play(480, .2f) == 480 && fabsf(d->history.smart.mix - .10f) < 1e-6f);
    stop();
}

/* A running room must hear the whole slide from plain width to neutral
 * or Smart Width. Compare with the matrix applied separately upstream. */
static void room_width_slide(int hz, int id, int from, int to) {
    stereo_dsp matrix, ref;
    stereo_reset(&matrix, hz);
    stereo_reset(&ref, hz);
    ref.room = room_prepare(room_key(hz, id));
    assert(ref.room);
    track(hz, mode(id) | from);
    float audio[4096 * 2];
    for (int block = 0; block < 4; ++block) {
        int n = block == 1 ? 317 : 4096;
        for (int i = 0; i < n; ++i) {
            pcm[2*i] = .25f * cos(.03 * i);
            pcm[2*i+1] = .15f * sin(.13 * i);
        }
        memcpy(audio, pcm, 8 * n);
        stereo_run(&matrix, audio, n, block ? 0 : from);
        stereo_run(&ref, audio, n, mode(id) | (block ? to : 0));
        stereo_run(d, pcm, n, mode(id) | (block ? to : from));
        assert(!memcmp(audio, pcm, 8 * n));
    }
    checked_free(ref.room);
    stop();
}

/* Enter with a hot side peak while Smart Width is fading. Leave with
 * a centre attack after the room has retired, still in the same read. */
static void width_reads(void) {
    int width = 11 << WIDTH_SHIFT, room = mode(ROOM_DIRECT) | width;
    static float ref[2][4096 * 2];
    for (int pass = 0; pass < 2; ++pass) {
        int step = pass ? 128 : 4096;
        track(48000, width | WIDTH_SMART);
        for (int i = 0; i < 4096; ++i) {
            float mid = .2f * sin(.11 * i), side = .09f * cos(.29 * i);
            pcm[2*i] = mid + side;
            pcm[2*i+1] = mid - side;
        }
        stereo_run(d, pcm, 4096, *feed);
        d->room = room_prepare(room_key(rate, ROOM_DIRECT));
        assert(d->room);
        reset_room(d->room, rate, 1);
        for (int off = 0; off <= 1; ++off) {
            for (int i = 0; i < 4096; ++i) {
                float mid = off ? (i < 3000 ? .01f : .8f) : .2f * sin(.11 * i);
                float side = off ? 0 : .09f * cos(.29 * i);
                pcm[2*i] = mid + side;
                pcm[2*i+1] = mid - side;
            }
            if (!off) pcm[800] = 1, pcm[801] = -1;
            int setting = off ? width | (2 << DYNAMICS_SHIFT) : room;
            for (int i = 0; i < 4096; i += step) stereo_run(d, pcm + 2*i, step, setting);
            if (!pass) memcpy(ref[off], pcm, sizeof pcm);
            else assert(!memcmp(ref[off], pcm, sizeof pcm));
        }
        stop();
    }
}

/* The room filters survive a seek. Nothing from
 * the preceding recording should survive in their first output. */
static void room_reset(int hz, int id) {
    int base = mode(id) | (18 << WIDTH_SHIFT) | WIDTH_SMART;
    track(hz, base);
    float first[4][4096 * 2];
    for (int i = 0; i < 4; ++i) {
        assert(play(4096, .1f) == 4096);
        memcpy(first[i], pcm, sizeof pcm);
    }
    struct surround *s = d->room;
    if (s->factor > 1) {
        high_rate *h = s->high;
        assert((1u << h->levels) == s->factor);
        /* The dry delay starts after the active filters and fits before the room. */
        assert((char *)h->dry == (char *)(h + 1) + h->levels * sizeof(halfband));
        assert((char *)(h->dry + 2 * (h->delay + HIGH_BLOCK + 2)) <= (char *)s->spatial);
    }
    /* Changing the contrast range must keep the room and its queued audio.
     * A seek with Contrast off must reproduce the original samples. */
    int before = opens;
    unsigned words[] = {SPECTRAL_FULL, SPECTRAL_PRESENCE, SPECTRAL_OFF};
    spatial *x = s->spatial;
    const four *curves[] = {x->contour, x->presence, NULL};
    int errors = FE_INVALID | FE_OVERFLOW | FE_UNDERFLOW;
    feclearexcept(errors);
    for (unsigned i = 0; i < sizeof words / sizeof *words; ++i) {
        *feed = base | (words[i] << CONTRAST_SHIFT);
        assert(play(4093, .1f) == 4093);
        assert(d->room == s && !d->incoming && !d->request && opens == before);
        assert(x->response == curves[i] && s->detector.at == (i+1)*4093 % BATCH);
    }
    assert(!fetestexcept(errors));
    /* Seek partway through the slide from plain width back to Smart Width.
     * The new signal should start with only the room's width applied. */
    *feed = base & ~WIDTH_SMART;
    assert(play(4096, .1f) == 4096);
    *feed = base;
    assert(play(241, .1f) == 241 && d->width.left);
    sought = 1;
    for (int i = 0; i < 4; ++i) {
        assert(play(4096, .1f) == 4096);
        sought = 0;
        assert(!memcmp(first[i], pcm, sizeof pcm));
    }
    assert(d->room == s);
    /* The inverse FFT multiplies even a fading bin by these rotations. */
    for (unsigned n = 1; n < N/4; n *= 4) {
        unsigned j = 2*n;
        assert(s->phase[n + 3*(j/4) + 1].re[j%4] == 0);
    }
    /* An EQ tail can keep feeding tiny samples after a track stops.
     * Odd reads leave partial vectors at both rates of a resampler. */
    feclearexcept(errors);
    for (int block = 0; block < 32; ++block) {
        float level = block < 8 ? .1f : block < 20 ? 3e-15f : 1.6e-32f;
        for (int i = 0; i < 2 * 257; ++i) pcm[i] = i & 2 ? -level : level;
        stereo_run(d, pcm, 257, base);
    }
    assert(!fetestexcept(errors));
    stop();
}

/* Two aligned quarter-rate tones, each .54 at the samples and .76
 * between them. Only the reconstructed overlap exceeds the ceiling.
 * Keep it even if the next track no longer has a room. */
static void crossfade_peak(int id, const float *wave, int dry, float volume) {
    peq_volume = volume;
    *fade = 1000 | (dry ? XF_SMOOTH : 0);
    track(48000, mode(id));
    peq_pts = 10 - 24 * 4096.0 / rate;
    for (int track_no = 0; track_no < 2; ++track_no) {
        for (int n = 0; n < (track_no ? 13 : 24) * 4096; n += 4096) {
            for (int i = 0; i < 4096; ++i) {
                pcm[2*i] = track_no && dry ? (i & 2 ? -.54f : .54f) : .72f * wave[i%4];
                pcm[2*i+1] = 0;
            }
            peq_pts += 4096.0 / rate;
            af_data data = {pcm, sizeof pcm, rate, 2, 0x1d, 4};
            assert(af.play(&af, &data) == &data);
            if (!track_no) continue;
            assert(data.len == sizeof pcm);
            if (n <= 24000 && n + 4096 > 24000) {
                int at = 2 * (24000 - n);
                float peak = hypotf(pcm[at], pcm[at+2]);
                if (volume == 1) assert(peak > .88f && peak <= x_ceiling);
                else assert(fabsf(peak - 1.08f) < .0001f);
            }
            if (n >= 48000) assert(fabsf(pcm[0] - .54f) < .0001f);
        }
        if (!track_no) {
            af.uninit(&af);
            *fade = 0;
            track(48000, dry ? 0 : mode(id));
        }
    }
    stop();
    peq_volume = 1;
}

/* A 32 kHz track cannot load the room. Its 8 kHz tone still adds to
 * the one in the resampled tail, with the crest between samples. */
static void fallback_peak(void) {
    *fade = 1000;
    track(48000, mode(ROOM_DIRECT));
    peq_pts = 10 - 24 * 4096.0 / rate;
    for (int song = 0; song < 2; ++song) {
        for (int n = 0; n < (song ? 8 : 24) * 4096; n += 4096) {
            for (int i = 0; i < 4096; ++i) {
                pcm[2*i] = 1.72 * cos(2*M_PI*8000*(n+i)/rate + M_PI/4);
                pcm[2*i+1] = 0;
            }
            peq_pts += 4096.0 / rate;
            af_data data = {pcm, sizeof pcm, rate, 2, 0x1d, 4};
            assert(af.play(&af, &data) == &data);
            if (song && n <= 16000 && n + 4096 > 16000) {
                int at = 2 * (16000 - n);
                float peak = hypotf(pcm[at], pcm[at+2]);
                assert(d->unavailable && peak > .88f && peak <= x_ceiling);
            }
        }
        if (!song) {
            af.uninit(&af);
            *fade = 0;
            track(32000, mode(ROOM_DIRECT));
        }
    }
    stop();
}

/* A volume rise during the hold exposes a peak between samples before
 * the next track starts. It must stay level as newer renders arrive. */
static void hold_peak(int id, const float *wave) {
    *fade = 1000;
    track(48000, mode(id));
    peq_pts = 6;
    for (int block = 0; block < 44; ++block) {
        peq_volume = block < 15 ? .5f : 1;
        for (int i = 0; i < 4096; ++i) pcm[2*i] = wave[i%4], pcm[2*i+1] = 0;
        peq_pts += 4096.0 / rate;
        af_data data = {pcm, sizeof pcm, rate, 2, 0x1d, 4};
        assert(af.play(&af, &data) == &data);
        if (block == 14) assert(data.len == sizeof pcm / 2);
        if (block < 12) continue;
        for (int i = 0; i < data.len / 4; i += 4) {
            float peak = hypotf(pcm[i], pcm[i+2]);
            if (block < 15) assert(fabsf(peak - .75f * sqrtf(2)) < 1e-5f);
            else assert(peak <= x_ceiling && (block < 21 || peak > .88f));
        }
    }
    *fade = 0;
    sought = 1;
    quiet();
    sought = 0;
    stop();
}

/* A band-limited pulse straddles two decoder reads on the right.
 * Check its interpolated crest and the linked attack on a steady left.
 * First raise the volume on the held track. Then align two pulses in
 * the actual overlap at unchanged volume. */
static void fade_attack(int overlap) {
    *fade = 1000;
    peq_volume = overlap ? 1 : .4f;
    track(48000, mode(ROOM_DIRECT));
    peq_pts = 10 - 24 * 4096.0 / rate;
    float last = 0, step = 0, crest = 0;
    for (int song = 0; song <= overlap; ++song) {
        int at = overlap ? 24576 + (song ? 0 : 24 * 4096 - rate) : 32768;
        int sent = 0;
        for (int n = 0; n < (song ? 13 : 24) * 4096; n += 4096) {
            if (!overlap && n == 12 * 4096) peq_volume = 1;
            for (int i = 0; i < 4096; ++i) {
                float t = n + i + 1428 - at + .5f;
                float u = .8f * M_PI * t;
                pcm[2*i] = .6f;
                pcm[2*i+1] = fabsf(t) < 256 ? (overlap ? 1.6f : 2.4f) * sinf(u)/u : 0;
                /* A sustained note across the first and last mixed
                 * reads must not trigger a cut at either boundary. */
                if (overlap) {
                    int dt = n+i+1428 - (song ? 11*4096 : 24*4096-rate);
                    if (abs(dt) < 4096)
                        pcm[2*i+1] = 1.74f*cos(2*M_PI*19100*dt/rate + M_PI/16);
                }
            }
            peq_pts += 4096.0 / rate;
            af_data data = {pcm, sizeof pcm, rate, 2, 0x1d, 4};
            assert(af.play(&af, &data) == &data);
            if (song != overlap) {
                if (data.len) last = pcm[data.len / 4 - 2];
                continue;
            }
            if (song && (n == 0 || n == 11*4096)) assert(fabsf(pcm[0] - last) < .001f);
            for (int i = 0; i < data.len / 8; ++i, ++sent) {
                int t = sent - at;
                if (t >= -128 && t <= 32)
                    step = fmaxf(step, fabsf(pcm[2*i] - last));
                last = pcm[2*i];
                if (t >= -WING && t < WING)
                    crest += pcm[2*i+1] * half_88[t < 0 ? WING+t : WING-1-t];
            }
        }
        *fade = 0;
        if (song != overlap) {
            af.uninit(&af);
            track(48000, mode(ROOM_DIRECT));
        }
    }
    assert(crest > .87f && crest <= x_ceiling && step < .01f);
    sought = 1;
    quiet();
    sought = 0;
    stop();
}

/* Fade in a quiet track from silence. The limiter previews the room at
 * each read boundary, but only played samples may advance the lift. */
static double night_fade(int frames) {
    *fade = 1000;
    track(48000, mode(ROOM_STUDIO));
    peq_pts = 10 - 24 * 4096.0 / rate;
    int held = 0;
    for (int i = 0; i < 24; ++i) held += 4096 - play(4096, 0);
    assert(held == rate);
    af.uninit(&af);
    *fade = 0;
    track(48000, mode(ROOM_STUDIO));
    double energy = 0;
    /* play() repeats every 257 frames. Both read sizes feed the same PCM. */
    for (int at = 0; at < 200 * 257; at += frames) {
        assert(play(frames, .01f) == frames);
        for (int i = 0; i < 2 * frames; ++i) energy += pcm[i] * pcm[i];
    }
    stop();
    return energy;
}

static void night_preview(void) {
    volatile int *level = flag(NIGHT_LISTENING_FILE);
    double off = night_fade(8 * 257);
    *level = 2;
    double high = night_fade(8 * 257);
    assert(off > 0 && high > off);
    assert(fabs(night_fade(257) - high) < high * 1e-5);
    *level = 0;
    assert(!munmap((void *)level, sizeof *level));
}

/* At one quarter the sample rate the peak is the hypotenuse of two
 * successive samples. Phase the left speaker so both samples fall below
 * the ceiling at the near ear, with an overload between them. */
static void intersample(int id) {
    int setting = mode(id);
    track(48000, setting);
    float wave[4] = {.125f, 0, -.125f, 0};
    for (int pass = 0; pass < 3; ++pass) {
        d->cut = pass == 1 ? .5f : 0; /* following volume gives enough headroom on pass 1 */
        for (int block = 0; block < 12; ++block) {
            for (int i = 0; i < 4096; ++i) {
                pcm[2*i] = wave[i%4];
                pcm[2*i+1] = 0;
            }
            stereo_run(d, pcm, 4096, setting);
        }
        float a = pcm[0], b = pcm[2];
        if (pass == 0) {
            float scale = .75f * wave[0] / (a*a + b*b);
            wave[0] = (a+b)*scale;
            wave[1] = (a-b)*scale;
            wave[2] = -wave[0];
            wave[3] = -wave[1];
        } else if (pass == 1)
            assert(fabsf(a-.75f) < 1e-5f && fabsf(b-.75f) < 1e-5f);
        else {
            float peak = hypotf(a, b);
            assert(peak > .88f && peak <= x_ceiling);
        }
    }
    stop();
    crossfade_peak(id, wave, 0, 1);
    crossfade_peak(id, wave, 1, 1);
    crossfade_peak(id, wave, 0, .5f);
    hold_peak(id, wave);
}

/* A hot transient in the right ear must not step the gain of the
 * steady left ear. Check the full attack with and without software volume. */
static void linked_attack(void) {
    for (int scale = 1; scale <= 4; scale *= 4) {
        true_peak p = {.peaks.goal = x_ceiling};
        stereo_output out = {.cut = 1 - 1.f / scale};
        xfeed_dsp channel;
        xfeed_reset(&channel, 48000);
        float last = 1;
        for (int i = 0; i <= 256 + PEAK_DELAY; ++i) {
            float a[2] = {.125f * scale, i == 256 ? 16.f * scale : 0};
            float preview = anticipate(&p, a, 960, out.cut);
            stereo_limit(&channel, &out, a, 0, 0, 0, x_ceiling, preview);
            if (i < PEAK_DELAY) continue;
            float gain = a[0] * 8 / scale;
            assert(gain <= last && last - gain < .05f);
            last = gain;
            if (i == 256 + PEAK_DELAY) assert(a[1] > .88f * scale && a[1] <= x_ceiling * scale);
        }
    }
}

/* Recompute the bound over the entire queue, including both sides of
 * every batch boundary. The player keeps only the new part of each scan. */
static int quiet_queue(const float *x) {
    for (int ear = 0; ear < 2; ++ear) {
        float peak = 0, curve = 0;
        for (int i = 2 + ear; i < 2 * (PEAK_DELAY + BATCH - 1); i += 2) {
            float v = fabsf(x[i]), bend = fabsf(2*x[i] - x[i-2] - x[i+2]);
            if (v > peak) peak = v;
            if (bend > curve) curve = bend;
        }
        if (peak + .85f*curve >= .89f) return 0;
    }
    return 1;
}

/* Compare the settled path with one call per frame through quiet passages,
 * a held overload, release and software volume changes. */
static void limiter_batches(int hz) {
    struct surround *s = room_prepare(room_key(hz, ROOM_SPATIAL));
    assert(s);
    reset_room(s, hz, 0);
    true_peak one = s->detector;
    xfeed_dsp slow_feed = {0}, fast_feed = {0};
    xfeed_reset(&slow_feed, hz);
    fast_feed = slow_feed;
    float single[2*BATCH], batch[2*BATCH];
    for (int j = 0; j < 1024; ++j) {
        stereo_output out = {.cut = j >= 400 && j < 550 ? .5f : 0};
        int quiet = quiet_queue(one.audio);
        for (int i = 0; i < 2*BATCH; ++i) {
            int k = 2*BATCH*j+i;
            float level = j >= 96 && j < 390 ? 1.5f : .125f;
            if (j < 96 && i == j % (2*BATCH) && j % 7 == 0) level = 2;
            s->samples[i] = level * ((37*k % 257) - 128) / 128;
            single[i] = s->samples[i];
            if (s->factor > 1) {
                s->high->dry[i] = (i%5-2) * .015625f;
                single[i] += s->high->dry[i];
            }
        }
        for (int i = 0; i < 2*BATCH; i += 2) {
            float preview = anticipate(&one, single+i, hz/50, out.cut);
            stereo_limit(&slow_feed, &out, single+i, 0, 0, 0, x_ceiling, preview);
        }
        limit_batch(s, &fast_feed, &out, batch, 0, hz/50);
        assert(s->detector.cold == quiet);
        assert(fast_feed.peak == slow_feed.peak);
        assert(!memcmp(single, batch, sizeof single));
    }
    checked_free(s);
}

/* Room Off delays both channels equally. Sine and cosine reveal the
 * handover gain even at zero crossings. At 187.5 Hz the extra 128-frame
 * delay used to cancel the input, at 1125 Hz the room nearly does. */
static void live_delay(void) {
    int direct = mode(ROOM_DIRECT);
    for (int step = 1; step <= 6; step += 5) {
        track(48000, 0);
        quiet();
        d->room = room_prepare(room_key(rate, ROOM_DIRECT));
        assert(d->room);
        reset_room(d->room, rate, 1);
        for (int off = 0; off <= 1; ++off) {
            for (int i = 0; i < 4096; ++i) {
                double a = 2 * M_PI * step * i / 256;
                pcm[2*i] = .25 * sin(a);
                pcm[2*i+1] = .25 * cos(a);
            }
            stereo_run(d, pcm, 4096, off ? 0 : direct);
            int low = 0;
            for (int i = 0; i < 4096; ++i) {
                float level = hypotf(pcm[2*i], pcm[2*i+1]);
                if (step == 1) assert(level > .0375f);
                if (level < .05f) ++low;
            }
            assert(low < rate / 500); /* under 2 ms below one fifth */
        }
        stop();
    }
    /* Change back before the first room frame. No early cut on Crossfeed
     * or on a signal already over full scale with everything off. */
    for (int from = 0; from <= 2; from += 2) {
        track(48000, from);
        float level = from ? .99f : 1.25f;
        for (int i = 0; i < 8192; ++i) pcm[i] = level;
        stereo_run(d, pcm, 2048, from);
        d->room = room_prepare(room_key(rate, ROOM_DIRECT));
        assert(d->room);
        reset_room(d->room, rate, 1);
        stereo_run(d, pcm + 4096, 1024, direct);
        stereo_run(d, pcm + 6144, 1, from);
        for (int i = 4096; i < 6146; ++i) assert(fabsf(pcm[i] - level) < .0001f);
        stop();
    }
}

/* While the room fills, the old effects must still fade on the dry path.
 * Once fully wet, compare against a room fed the same unshaped input. */
static void clean_handover(int hz, int id, int from, int to) {
    stereo_dsp live, clean, dry;
    stereo_reset(&live, hz);
    stereo_reset(&clean, hz);
    int fade = hz / 50, key = room_key(hz, id);
    for (int i = 0; i < 4096; ++i) {
        float mid = .04f * sin(.11 * i), side = .018f * cos(.29 * i);
        pcm[2*i] = mid + side;
        pcm[2*i+1] = mid - side;
    }
    stereo_run(&live, pcm, 4096, from);
    dry = live;
    clean.started = 1;
    live.room = room_prepare(key);
    clean.room = room_prepare(key);
    assert(live.room && clean.room);
    reset_room(live.room, hz, 1);
    reset_room(clean.room, hz, 1);
    int setting = mode(id) | to, frames = 4 * fade;
    static float audio[2 * 4 * (96000 / 50)], ref[2 * 4 * (96000 / 50)];
    assert(hz <= 96000);
    for (int i = 0; i < frames; ++i) {
        float mid = (i < fade / 2 ? .04f : .25f) * sin(.11 * i);
        float side = .055f * cos(.29 * i);
        audio[2*i] = mid + side;
        audio[2*i+1] = mid - side;
    }
    memcpy(pcm, audio, 8 * fade);
    stereo_run(&dry, pcm, fade, from & ((1 << WIDTH_SHIFT) - 1));
    assert(memcmp(pcm, audio, 8 * fade));
    memcpy(ref, audio, 8 * frames);
    stereo_run(&clean, ref, frames, setting);
    stereo_run(&live, audio, 317, setting);
    stereo_run(&live, audio + 2*317, frames - 317, setting);
    assert(!memcmp(audio, pcm, 8 * fade));
    int wet = arrival(live.room, hz) + hz / 200 + fade;
    assert(!memcmp(audio + 2*wet, ref + 2*wet, 8 * (frames - wet)));
    checked_free(live.room);
    checked_free(clean.room);
}

/* Reverse a slide twice. The very first dry sample must come from the
 * current input, even when the read continues past the end of the slide. */
static void reverse_delay(int hz, int extra) {
    track(hz, mode(ROOM_SPATIAL));
    quiet();
    *feed = 0;
    assert(play(hz/100, 0) == hz/100);
    *feed = mode(ROOM_SPATIAL);
    assert(play(hz/400, 0) == hz/400);
    *feed = 0;
    int left = hz/50 - hz/100 + hz/400;
    while (left > 509) {
        assert(play(509, 0) == 509);
        left -= 509;
    }
    memset(pcm, 0, sizeof pcm);
    float *dry = pcm + 2*(left-1);
    dry[0] = .25f;
    dry[1] = -.125f;
    stereo_run(d, pcm, left + extra, 0);
    assert(!d->room && dry[0] == .25f && dry[1] == -.125f);
    for (int i = 2; i < 2*(extra+1); ++i) assert(!dry[i]);
    stop();
}

/* A click back to the playing room while the dip is in progress
 * must eventually restore the initial room and full level. */
static void reverse_room(int from, int to) {
    track(48000, mode(from));
    quiet();
    changing(to);
    *feed = mode(from);
    assert(play(377, 0) == 377 && d->incoming && d->dip);
    settled(from);
    assert(!d->hold && !d->dip);
    stop();
}

/* A block at another rate passes through. No pre-gap samples may sound
 * when the negotiated rate returns, even without Smart Width or Dynamics. */
static void format_gap(void) {
    for (int id = ROOM_SPATIAL - 1; id < ROOM_LIMIT; ++id) {
        track(44100, id < ROOM_SPATIAL ? 2 : mode(id));
        for (int i = 0; i < 4; ++i) play(4096, .5f);
        if (id == ROOM_SPATIAL) {
            *fade = 1000;
            peq_pts = 9;
            assert(play(4096, .5f) < 4096);
        }
        af_data gap = {pcm, 0, 48000, 2, 0x1d, 4};
        assert(af.play(&af, &gap) == &gap && d->started);
        gap.len = 128 * 8;
        assert(af.play(&af, &gap) == &gap && !d->started);
        *fade = 0;
        for (int i = 0; i < 4; ++i) quiet();
        stop();
    }
}

/* Check both sides of a rate change through the negotiated player filter. */
static double tone_level(int hz, int setting) {
    track(hz, setting);
    int n = hz / 20;
    double energy = 0;
    for (int j = 0; j < 20; ++j) {
        for (int i = 0; i < n; ++i)
            pcm[2*i] = pcm[2*i+1] = .125 * sin(2 * M_PI * 1000 * i / hz);
        af_data data = {pcm, 8*n, hz, 2, 0x1d, 4};
        assert(af.play(&af, &data) == &data && data.len == 8*n);
        if (j >= 10)
            for (int i = 0; i < 2*n; ++i) energy += pcm[i]*pcm[i];
    }
    assert(feed[FEED_UNAVAILABLE] == !room_rate(hz) && *feed == setting);
    stop();
    return 10 * log10(energy / (10*n*.125*.125));
}

static void unsupported_rate(void) {
    int automatic = WIDTH_SMART | (WIDTH_AUTO << WIDTH_SHIFT);
    int spatial = mode(ROOM_SPATIAL) | automatic | (DYNAMICS_AUTO << DYNAMICS_SHIFT) |
                  (SPECTRAL_FULL << CONTRAST_SHIFT);
    int studio = mode(ROOM_STUDIO) | automatic;
    int settings[] = {spatial, studio, mode(ROOM_DIRECT) | automatic};
    for (unsigned i = 0; i < sizeof settings / sizeof *settings; ++i) {
        int setting = settings[i];
        double fallback = tone_level(32000, setting);
        assert(fabs(fallback + (room_id(setting) == ROOM_DIRECT ? 6 : 8)) < .01);
        assert(fabs(fallback - tone_level(48000, setting)) < .5);
    }
    track(32000, mode(ROOM_STUDIO));
    assert(play(1, .5f) == 1 && fabsf(pcm[0] + .199054f) < .00001f);
    assert(!d->room && !d->request);
    *feed = 0;
    assert(play(320, .5f) == 320 && fabsf(pcm[0] + .199054f) < .001f);
    assert(play(321, .5f) == 321 && fabsf(pcm[0] + .35f) < .001f);
    assert(play(1024, .5f) == 1024);
    for (int i = 0; i < 2048; ++i) assert(pcm[i] == .5f * ((i * 37 % 257) - 128) / 128);
    *feed = mode(ROOM_SPATIAL);
    assert(play(640, .5f) == 640 && fabsf(pcm[0] + .5f) < .001f);
    assert(play(1, .5f) == 1 && fabsf(pcm[0] + .199054f) < .00001f);
    stop();
}

/* Native mono has no speaker pair. Keep the level from frame one and
 * slide to the new gain over 20 ms on each live change. */
static void mono_level(void) {
    int direct = mode(ROOM_DIRECT) | WIDTH_SMART | (WIDTH_AUTO << WIDTH_SHIFT) |
                 (2 << DYNAMICS_SHIFT) | (SPECTRAL_PRESENCE << CONTRAST_SHIFT);
    int settings[] = {mode(ROOM_SPATIAL), 0, mode(ROOM_STUDIO), direct, 2, direct, mode(ROOM_LIMIT)};
    float gains[] = {.39810717f, 1, .39810717f, .5012f, 1, .5012f, 1};
    track_channels(48000, 1, settings[0]);
    for (unsigned j = 0; j < sizeof settings / sizeof *settings; ++j) {
        *feed = settings[j];
        float from = gains[j ? j-1 : 0];
        for (int i = 0; i < 1024; ++i) pcm[i] = .5f;
        af_data data = {pcm, 1024*4, 48000, 1, 0x1d, 4};
        assert(af.play(&af, &data) == &data && data.len == 1024*4);
        assert(!d->room && !d->request && feed[FEED_UNAVAILABLE]);
        for (int i = 0; i < 1024; ++i) {
            float t = i < 960 ? (i+1)/960.f : 1;
            assert(fabsf(pcm[i] - .5f*(from + t*(gains[j]-from))) < 1e-6f);
        }
    }
    stop();
}

/* Mono gain belongs to the held samples, including after resampling.
 * The incoming stereo track starts with its own renderer. */
static void mono_join(int id, int fade_rate) {
    *fade = fade_rate ? 1000 : 0;
    track_channels(48000, 1, mode(id));
    peq_pts = 9.99;
    for (int i = 0; i < 1024; ++i) pcm[i] = .5f;
    af_data data = {pcm, 1024*4, rate, 1, 0x1d, 4};
    assert(af.play(&af, &data) == &data && feed[FEED_UNAVAILABLE]);
    assert(data.len == (fade_rate ? 512 : 1024) * 4);
    af.uninit(&af);
    *fade = 0;
    track(fade_rate ? fade_rate : 48000, mode(id));
    assert(play(1024, 0) == 1024 && d->room && !feed[FEED_UNAVAILABLE]);
    int overlap = 512 * fade_rate / 48000;
    float level = id == ROOM_DIRECT ? .2506f : .19905359f;
    for (int i = 0; i < 1024; ++i) {
        float tail = i < overlap ? level * cos((i + .5) * M_PI / (2 * overlap)) : 0;
        assert(fabsf(pcm[2*i] - tail) < 1e-6f && pcm[2*i] == pcm[2*i+1]);
    }
    stop();
}

static void effects(void) {
    peq_preset p;
    peq_default(&p);
    p.bypass = 0;
    p.automatic = 2;
    p.preamp = -6;
    p.bands[0] = (peq_band){1, 0, 1000, 3, 1};
    assert(peq_save(PEQ_ACTIVE, &p, 1) == 1);
    int flags = (10 << WIDTH_SHIFT) | WIDTH_SMART | (2 << DYNAMICS_SHIFT);
    track(44100, mode(ROOM_SPATIAL) | flags);
    for (int id = ROOM_DIRECT; id >= ROOM_SPATIAL; --id) {
        *feed = mode(id) | flags;
        settled(id);
        assert(!((player_state *)af.setup)->dsp.current.bypass);
        assert(!d->feed.on);
        assert(fabsf(d->room->spatial->width - .4f) < .0001f && d->room->spatial->dynamics == 2);
        assert(!d->history.smart.choice && !d->history.dynamics.choice);
        assert(play(4096, 5) == 4096); /* linked overload protection */
        for (int i = 0; i < 8192; ++i) assert(fabsf(pcm[i]) <= x_ceiling);
    }
    stop();
    assert(!unlink(PEQ_ACTIVE));
}

/* Casting without a hold releases the renderer. Match the room's level
 * from the first local frame, even while its filters are loading. */
static void cast_resume(void) {
    cast_tap *t = (cast_tap *)map_words(CAST_FILE, sizeof(cast_tap) / sizeof(int));
    t->magic = CAST_MAGIC;
    t->size = sizeof *t;
    t->volume = -1;
    for (int id = ROOM_SPATIAL; id < ROOM_LIMIT; ++id) {
        track(CAST_RATE, mode(id));
        t->mute = 1;
        for (int i = 0; i < 12; ++i) {
            t->want = CAST_CLOCK(now_ns());
            assert(play(4096, .5f) == 4096);
        }
        assert(!d->room && !pcm[0]);
        t->mute = 0;
        assert(play(1024, .5f) == 1024);
        float gain = id == ROOM_DIRECT ? .5012f : .39810717f;
        assert(fabsf(pcm[0] + .5f * gain) < 1e-6f);
        settled(id);
        assert(!ramp_on(&d->fallback));
        stop();
    }
}

int main(void) {
    feed = flag(CROSSFEED_FILE);
    for (int part = 0; part < 2; ++part) {
        bad_headers(ROOM_SPATIAL, part);
        bad_headers(ROOM_STUDIO, part);
    }
    loader_start();
    new_controls();
    late_setting();
    direct_to_studio();
    crossfeed_level(2, mode(ROOM_STUDIO));
    crossfeed_level(mode(ROOM_STUDIO), 2);
    for (int from = ROOM_SPATIAL; from < ROOM_LIMIT; ++from)
        for (int to = ROOM_SPATIAL; to < ROOM_LIMIT; ++to) {
            if (from == to) continue;
            switch_level(from, to, 1000, 1);
            switch_level(from, to, 885, 1);
            switch_level(from, to, 1600, 0);
            switch_level(from, to, 497, -1);
        }
    interrupt_switch();
    format_gap();
    int rates[] = {44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000};
    for (unsigned i = 0; i < sizeof rates / sizeof *rates; ++i) switches(rates[i]);
    seek_during_switch(0);
    seek_during_switch(1);
    rapid(0);
    rapid(1);
    overlap(44100);
    overlap(48000);
    stale_room();
    from_crossfeed(48000);
    from_crossfeed(192000);
    failures();
    joins();
    for (unsigned i = 0; i < sizeof rates / sizeof *rates; ++i) {
        for (int id = ROOM_SPATIAL; id < ROOM_LIMIT; ++id) endings(rates[i], id);
        for (int id = ROOM_SPATIAL; id < ROOM_LIMIT; ++id) room_silence(rates[i], id);
    }
    for (int i = 0; i < 2; ++i) {
        side_onsets(rates[i]);
        spatial_long_decay(rates[i]);
        for (int id = ROOM_SPATIAL; id < ROOM_LIMIT; ++id) {
            spatial_routing(rates[i], id);
            spatial_dynamics(rates[i], id);
            spatial_auto(rates[i], id);
            spatial_tail(rates[i], id);
        }
    }
    stacked_shelves();
    width_reads();
    live_bias();
    for (int id = ROOM_SPATIAL; id < ROOM_LIMIT; ++id) {
        live_controls(id);
        room_width_slide(44100, id, 1 << WIDTH_SHIFT, 0);
        room_width_slide(96000, id, 11 << WIDTH_SHIFT, WIDTH_SMART | (WIDTH_AUTO << WIDTH_SHIFT));
        for (unsigned i = 0; i < sizeof rates / sizeof *rates; ++i) room_reset(rates[i], id);
        intersample(id);
    }
    live_delay();
    for (int i = 0; i < 4; ++i) {
        int smart = WIDTH_SMART | (WIDTH_AUTO << WIDTH_SHIFT);
        int dynamics = 2 << DYNAMICS_SHIFT;
        clean_handover(rates[i], ROOM_STUDIO, smart, smart);
        clean_handover(rates[i], ROOM_DIRECT, dynamics, dynamics);
        clean_handover(rates[i], ROOM_SPATIAL, smart | dynamics | 2, smart | dynamics);
        clean_handover(rates[i], ROOM_SPATIAL, 9 << WIDTH_SHIFT, smart);
    }
    fade_attack(0);
    fade_attack(1);
    night_preview();
    fallback_peak();
    linked_attack();
    limiter_batches(44100);
    limiter_batches(384000);
    for (unsigned i = 0; i < sizeof rates / sizeof *rates; ++i) {
        reverse_delay(rates[i], 0);
        reverse_delay(rates[i], 521);
    }
    reverse_room(ROOM_SPATIAL, ROOM_STUDIO);
    reverse_room(ROOM_STUDIO, ROOM_SPATIAL);
    for (int id = 0; id < ROOM_SPATIAL; ++id) {
        track(48000, mode(id)); /* old control file */
        quiet();
        assert(d->room && d->room->key == room_key(48000, ROOM_STUDIO));
        stop();
    }
    effects();
    track(48000, mode(ROOM_LIMIT)); /* obsolete room ID */
    quiet();
    assert(!d->room && !d->request);
    stop();
    /* Invalid control words leave the samples untouched. */
    int bad[] = {2 | ROOM_SPATIAL << ROOM_SHIFT, 2 | (1 << CONTRAST_SHIFT),
                 mode(0) | (1 << CONTRAST_SHIFT),
                 mode(ROOM_STUDIO) | (SPECTRAL_MODES << CONTRAST_SHIFT),
                 mode(ROOM_STUDIO) | (1 << BIAS_SHIFT) | WIDTH_SMART | (18 << WIDTH_SHIFT),
                 mode(ROOM_SPATIAL) | (BIAS_STEPS << BIAS_SHIFT) | WIDTH_SMART | (WIDTH_AUTO << WIDTH_SHIFT),
                 mode(ROOM_STUDIO) | (1 << 28)};
    for (unsigned i = 0; i < sizeof bad / sizeof *bad; ++i) {
        track(48000, bad[i]);
        assert(!d->room && play(1024, .5f) == 1024 && !d->feed.on && !d->room && !d->request);
        for (int j = 0; j < 2048; ++j) assert(pcm[j] == .5f * ((j * 37 % 257) - 128) / 128);
        stop();
    }
    unsupported_rate();
    mono_level();
    for (int id = ROOM_SPATIAL; id < ROOM_LIMIT; ++id) {
        mono_join(id, 0);
        mono_join(id, 48000);
        mono_join(id, 44100);
    }
    cast_resume();
    assert(!room_prepare(room_key(48000 * 16, ROOM_SPATIAL))); /* beyond the final half-band stage */
    return 0;
}
