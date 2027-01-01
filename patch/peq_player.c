#include "peq.h"

_Static_assert(sizeof(af_data) == 24, "audio ABI");
_Static_assert(__builtin_offsetof(af_instance, setup) == 16, "setup ABI");
_Static_assert(__builtin_offsetof(af_instance, mul) == 40, "multiplier ABI");

/* DSD (the vendor's dsdiff driver: dsf, dff, SACD iso; or FFmpeg's ffdsd*) reaches the chain as
 * integer PCM, possibly DoP, whose bits must arrive unchanged: pass it through. Never detach (2):
 * the insert's af_add (0x44d588) returns the filter its reinit just freed, and the caller
 * (0x42920c) then calls into it.
 *
 * Codec lookup: docs/internals.md. */
#ifdef PEQ_HOST
extern char *peq_mpctx;
#define MPCTX peq_mpctx
#else
#define MPCTX (*(char *volatile *)0xafb270u)
#endif
static int dsd(void) {
    char *mp = MPCTX, *sh = mp ? *(char **)(mp + 0x2c) : 0, *codec = sh ? *(char **)(sh + 4) : 0;
    if (!codec) return 0;
    const char *name = *(char **)(codec + 0x3d0), *drv = *(char **)(codec + 0x3e0);
    return (drv && !strcmp(drv, "dsdiff")) ||
           (name && strlen(name) >= 5 && !memcmp(name, "ffdsd", 5));
}

/* Filter memory across a track change (#137): the player negotiates a new instance (or this one
 * again) for each file, and a cascade starting from zero memory under a continuous signal clicks at
 * a gapless change. The instance that played last leaves its settled filter here when it goes,
 * if it was filtered to within XF_LEAD_S of its length (crossfade's position and
 * length); the next one adopts it on its first block at the same rate, channels and preset. A skip
 * or stop, or a pause, starts the next from zero.
 * ponytail: a new instance that plays before the old one is freed starts from zero, as before. */
#define CARRY_STALE_NS 3000000000LL /* as XF_STALE_NS: older (a pause) would ring into the next */
static struct {
    double z[PEQ_CHANNELS][PEQ_BANDS][2];
    peq_preset p;
    int rate, channels, id;
} carry;
static int last_id;       /* the instance that played the last block, filtered or passed through */
static long long last_at; /* now_ns of the last block filtered near its track's end */
/* The stereo stage also runs with EQ off. Only the last played instance can leave its
 * history behind. Move the convolution buffer, never copy it on the audio thread. */
static stereo_dsp feed_carry;
static int feed_carry_id;
static int shaping(const stereo_dsp *d) {
    return ramp_on(&d->history.smart) || ramp_on(&d->history.dynamics);
}
static int stereo_on(const stereo_dsp *d) {
    if (d->request || d->dip || ramp_on(&d->fallback)) return 1;
    return d->feed.on || d->room || ramp_on(&d->width) || shaping(d);
}
static void feed_leave(player_state *s) {
    if (s->dsp.channels == 2 && s->id == last_id && !s->fresh && s->ending &&
        stereo_on(&s->stereo)) {
        feed_carry = s->stereo;
        feed_carry_id = s->id;
    } else
        stereo_discard(&s->stereo);
    s->stereo = (stereo_dsp){ 0 };
}
static int feed_continues(const player_state *s) {
    return feed_carry_id && feed_carry_id == last_id && s->dsp.channels == 2 &&
           feed_carry.feed.rate == s->dsp.rate && now_ns() - last_at < CARRY_STALE_NS;
}
static void feed_adopt(player_state *s) {
    if (!feed_carry_id) return;
    if (feed_continues(s)) {
        stereo_discard(&s->stereo);
        s->stereo = feed_carry;
        /* Keep the working room and its tail. Give an unfulfilled switch a
         * fresh attempt on this track, even after a gapless join. */
        if (s->stereo.request) room_cancel(&s->stereo);
    } else
        stereo_discard(&feed_carry);
    feed_carry_id = 0;
}
static void unwatch(player_setting *w) {
    if (w->f) munmap((void *)w->f, w->bytes);
    *w = (player_setting){ 0 };
}
static void leave(player_state *s) {
    /* Demo may have replaced a file between tracks. Retire the mappings
     * outside play(), including on reinit of the same instance. */
    unwatch(&s->feed);
    unwatch(&s->mono);
    unwatch(&s->swap);
    unwatch(&s->lift);
    unwatch(&s->fade);
    feed_leave(s);
    if (s->id != last_id || s->fresh) return;
    carry.id = 0;
    if (!s->ending || s->dsp.ramp || s->dsp.waiting || s->dsp.current.bypass || !s->dsp.channels)
        return;
    memcpy(carry.z, s->dsp.current.z, sizeof carry.z), carry.p = s->preset;
    carry.rate = s->dsp.rate, carry.channels = s->dsp.channels, carry.id = s->id;
}
static int preset_matches(const peq_preset *a, const peq_preset *b) {
    /* NOLINTNEXTLINE(bugprone-suspicious-memory-comparison): the saved preset has no padding */
    return !memcmp(a, b, sizeof *a);
}
static void adopt(player_state *s) {
    feed_adopt(s);
    int id = carry.id;
    s->fresh = 0, carry.id = 0; /* one track takes it */
    if (id && id == last_id && carry.rate == s->dsp.rate && carry.channels == s->dsp.channels &&
        preset_matches(&carry.p, &s->preset) && now_ns() - last_at < CARRY_STALE_NS)
        memcpy(s->dsp.current.z, carry.z, sizeof carry.z);
}

#define AF_CONTROL_REINIT 0x10000100
#define AF_CONTROL_COMMAND_LINE 0x20000300
#define AF_CONTROL_EQUALIZER_GAIN 0x40001d00 /* set; | 1 gets */
#define AF_FORMAT_FLOAT_LE 0x1d
extern int hci_id(int number);
static int control(af_instance *af, int command, void *arg) {
    player_state *s = af->setup;
    if (command == AF_CONTROL_REINIT) {
        af_data *in = arg;
        if (!in || in->nch < 1 || in->nch > PEQ_CHANNELS) return -2;
        /* The command thread (gettid != getpid) adds or takes out stock's volume filter mid-song
         * and asks every filter again, while the main thread may be inside play: in the format
         * already playing there is nothing to reset, and the room it uses isn't freed. */
        int same =
            hci_id(4222) != hci_id(4020) && in->rate == s->dsp.rate && in->nch == s->dsp.channels;
        /* Stock asks a filter that has played again on the main thread only inside a seek
         * (0x42b244: at full volume Bluetooth's mute adds the volume filter). Nothing carries. */
        if (!same) s->ending = 0, leave(s);
        *af->data = *in;
        if (!same) stereo_reset(&s->stereo, in->rate);
        if (in->rate < 8000 || in->rate > 384000 || (in->format & ~63) || dsd()) {
            s->dsp.channels = 0; /* play leaves every block alone */
            return 1;
        }
        if (!same) {
            peq_load_active(&s->preset);
            peq_reset(&s->dsp, in->rate, in->nch, &s->preset);
            if (in->nch == 2) room_setup(&s->stereo, feed_continues(s));
#ifdef __mips__
            /* Mono fades can also use the convolver's SIMD peak meter.
             * Check the CPU at negotiation, outside the audio callback. */
            if (in->nch == 1) s->stereo.unavailable = !have_msa();
#endif
            s->fresh = 1;
        }
        af->data->format = AF_FORMAT_FLOAT_LE;
        af->data->bps = 4;
        if (in->format != AF_FORMAT_FLOAT_LE || in->bps != 4) {
            *in = *af->data;
            return 0;
        }
        return 1;
    }
    if ((command & ~1) == AF_CONTROL_EQUALIZER_GAIN) {
        struct {
            float *gain;
            int channel;
        } *ext = arg;
        if (!ext || !ext->gain || ext->channel < 0 || ext->channel >= PEQ_CHANNELS) return -2;
        if (command & 1) {
            memset(ext->gain, 0, 10 * sizeof(float)); /* stock's ten graphic bands */
        } else if (!ext->channel) {
            peq_preset p;
            /* Control executes on the playback loop, outside the PCM callback. */
            if (peq_load_active(&p) && !preset_matches(&p, &s->preset) && peq_update(&s->dsp, &p))
                s->preset = p;
        }
        return 1; /* Stock graphic gains never reach the replacement DSP. */
    }
    if (command == AF_CONTROL_COMMAND_LINE) return 1;
    return -1;
}

/* n bytes of a file another program made, mapped shared to read (prot 1) or to write too (3); 0
 * unless it has them all: touching a page past a short file's end is a SIGBUS, which would end the
 * player. ponytail: so would one cut short once mapped; their makers rename whole files in. */
static void *map_whole(int fd, unsigned n, int prot) {
    if (lseek64(fd, 0, 2) < (long long)n) return 0;
    void *p = mmap64(0, n, prot, 1, fd, 0); /* MAP_SHARED */
    return p == (void *)-1 ? 0 : p;
}

/* The visualizer's tap (peq.h): what plays, after the filter, while the visualizer shows. The file
 * appears when it first opens; until then it is looked for once a second of audio. Counting frames,
 * not time, keeps an idle tap to a compare per block. */
static void tap(const float *a, unsigned frames, int nch, int rate) {
    static vis_tap *t;
    static unsigned wait = ~0u, seen, idle;
    if (!t) {
        if (wait < (unsigned)rate) {
            wait += frames;
            return;
        }
        wait = 0;
        int fd = open(VIS_FILE, 2); /* O_RDWR */
        if (fd >= 0) {
            t = map_whole(fd, sizeof(vis_tap), 3);
            close(fd);
        }
    }
    if (!t) return;
    if (t->want != seen) { /* watched again after a pause: no stale audio half a second back */
        if (idle > (unsigned)rate) memset(t->ring, 0, sizeof t->ring);
        seen = t->want, idle = 0;
    } else if (idle > (unsigned)rate || frames > (unsigned)rate - idle) {
        idle = (unsigned)rate + 1;
        return;
    } else
        idle += frames; /* nobody watching */
    long long now = now_ns();
    unsigned step = rate > 48000 ? (unsigned)rate / 44100 : 1, seq = t->seq;
    for (unsigned i = 0; i < frames; i += step, ++seq) {
        t->ring[seq % VIS_RING][0] = a[i * nch];
        t->ring[seq % VIS_RING][1] = a[i * nch + (nch > 1)];
    }
    t->rate = (unsigned)rate / step;
    t->stamp = now;
    __asm__ volatile("" ::: "memory"); /* the frames before seq; the reader tolerates a torn one */
    t->seq = seq;
}

/* Crossfade (docs/internals.md#crossfade). Near a track's end the filter holds its last seconds
 * back, putting out half of what comes in until the hold is full, so the decoder runs ahead at
 * twice real time and no gap opens. The next track's filter (a new instance: the player re-adds it
 * at each file) then mixes the held tail under its own start, equal power, at its own rate. The
 * ring outlives both instances: calloc'ed at a hold's first block, freed at the first block that
 * finds nothing held. */
/* clang-format off */
#define XF_FLOATS (6u << 18) /* ponytail: 6 MB; 15 s at 48 kHz stereo, 7.5 s at 96, 3.75 s at 192 */
#define XF_SLACK (1u << 17)  /* room for one block past the held tail */
#define XF_LEAD_S 2.0        /* the hold starts this much early, for the length's whole seconds */
#define XF_STALE_NS 3000000000LL /* a tail cut short, or a mix, not taken on this soon is dropped */
#define XF_COLD_NS 30000000000LL /* the same for a tail its file's end left: a cold start */
#define XF_OVER_S 1.5        /* from this near the end to this near the start: another track */
/* clang-format on */
#ifdef PEQ_HOST
extern double peq_pts;
extern int peq_length, peq_next_flag;
extern float peq_volume;
static float volume_after(const af_instance *af) { return peq_volume; }
static double decoded(void) { return peq_pts; }
#define LENGTH peq_length
#define NEXT_FLAG peq_next_flag
#define STOP_FLAG peq_next_flag
#define SEEK_PENDING 0
#define KEEP_GAPLESS 1
#else
/* written_audio_pts (0x44690c, a leaf): seconds decoded so far, NOPTS (-2^63) without a stream;
 * the length is {media-info}'s whole seconds (0xb122c4, demo's mclGetPlayTime). */
static double decoded(void) {
    char *mp = MPCTX, *sh = mp ? *(char **)(mp + 0x2c) : 0, *ds = mp ? *(char **)(mp + 0x34) : 0;
    return sh && ds ? ((double (*)(void *, void *))0x44690cu)(sh, ds) : -1;
}
#define LENGTH (*(volatile int *)0xb122c4u)
#define KEEP_GAPLESS (*(volatile int *)0xb12298u)
#define NEXT_FLAG (*(volatile int *)0xb122acu)
#define STOP_FLAG (*(volatile int *)0xb122b0u)
#define SEEK_PENDING                                                                               \
    (*(volatile int *)0xb12080u) /* mcl-seek's, set before the mcl-play demo sends after it */
static float volume_after(const af_instance *af); /* a software volume's gain after it, else 1 */
#endif
static struct {
    float *ring, *local;  /* original samples and, only with effects, the local render */
    unsigned cap;         /* frames per version, sharing the allocation for short fades */
    unsigned head, len;   /* frames held from head */
    unsigned rendered;    /* through the last frame of a room still in the local hold */
    float cut;            /* software attenuation allowed for in the held room */
    unsigned total, left; /* the mix: its frames at the next track's rate, and those still to go */
    double pos, step;     /* its read position in the held frames, and held frames per frame out */
    int out, mixer;       /* the mix's output rate, and the instance that mixed last */
    int resumed;          /* the instance whose automatic Resume jump we already saw */
    int rate, nch, owner, length; /* the holder's format, instance and length when it began */
    int stops;      /* demo's stop count then: a stop since drops the tail (XF_STOPS) */
    int ended;      /* the holder's file ended by itself: no press up at its uninit */
    int smooth;     /* keep the curve chosen when the hold began through the whole mix */
    int over;       /* EQ or software volume could leave held frames above full scale */
    int first_peak; /* restart on a rate or lookahead change */
    int peak_mode;  /* ordinary mix, room, or room with queued audio */
    long long last; /* now_ns of the last block held or mixed */
    double pts;     /* the last block's position, holding or mixing */
    float *kernel;  /* a cross-rate mix only */
    int half, phases;
} xf;
static int xf_ids;

/* Look on the first eligible block, then once a second of audio until the
 * setting appears. A later block may be the first to need a fade or pair. */
static int watch_setting(player_setting *w, const char *path, int rate, unsigned frames,
                         int report_room) {
    if (!w->f && w->wait) {
        w->wait = frames < w->wait ? w->wait - frames : 0;
    } else if (!w->f) {
        w->wait = rate;
        int fd = open(path, report_room ? 2 : 0); /* O_RDWR for the room status */
        if (fd < 0 && report_room) {
            report_room = 0;
            fd = open(path, 0);
        }
        if (fd >= 0) {
            if (report_room) {
                w->bytes = FEED_WORDS * sizeof *w->f;
                w->f = map_whole(fd, w->bytes, 3);
            }
            if (!w->f) { /* also accept an older, single-word selector */
                w->bytes = sizeof *w->f;
                w->f = map_whole(fd, w->bytes, 1);
            }
            close(fd);
        }
    }
    return w->f && *w->f > 0 ? *w->f : 0;
}
static int watch(player_setting *w, const char *path, int rate, unsigned frames) {
    return watch_setting(w, path, rate, frames, 0);
}

/* A sample past any sound (a damaged float file, or other data named one)
 * could overflow a mix or hold down later audio in a filter's memory. */
static void clean_pcm(float *a, unsigned frames, int nch) {
    unsigned n = frames * nch;
    for (; n >= 4; n -= 4, a += 4) {
        if (!(__builtin_fabsf(a[0]) < 1e6f)) a[0] = 0;
        if (!(__builtin_fabsf(a[1]) < 1e6f)) a[1] = 0;
        if (!(__builtin_fabsf(a[2]) < 1e6f)) a[2] = 0;
        if (!(__builtin_fabsf(a[3]) < 1e6f)) a[3] = 0;
    }
    for (; n; --n, ++a)
        if (!(__builtin_fabsf(*a) < 1e6f)) *a = 0;
}

/* n frames between a and the ring's frame at (of cap), into the ring if put: two spans where it
 * wraps. */
static void ring_copy(float *ring, float *a, unsigned at, unsigned n, unsigned cap, int nch,
                      int put) {
    unsigned m = n < cap - at ? n : cap - at;
    float *r = ring + at * nch;
    if (put)
        memcpy(r, a, 4 * m * nch), memcpy(ring, a + m * nch, 4 * (n - m) * nch);
    else
        memcpy(a, r, 4 * m * nch), memcpy(a + m * nch, ring, 4 * (n - m) * nch);
}

static void mono_audio(float *a, unsigned frames, int mode) {
    for (float *end = a + 2 * frames; a < end; a += 2)
        a[0] = a[1] = mode == 2 ? a[0] : mode == 3 ? a[1] : (a[0] + a[1]) * .5f;
}

static void swap_pair(float *a, unsigned frames) {
    for (float *end = a + 2 * frames; a < end; a += 2) {
        float left = a[0];
        a[0] = a[1];
        a[1] = left;
    }
}

/* One coefficient per ear is the share of the original right channel.
 * Read the same 5 ms slide for both tracks of a crossfade. Only frames
 * actually put out advance it, even while the hold fills. */
typedef struct {
    float l, r;
} shares;
typedef struct {
    shares from, to;
    int mode, rate;
    unsigned left;
} channel_route;
static channel_route route, hold_route;

static shares route_at(const channel_route *r, unsigned i) {
    if (i >= r->left) return r->to;
    int length = r->rate / 200;
    float t = 1 - (float)(r->left - i) / length;
    t *= t * (3 - 2 * t);
    return (shares){ r->from.l + (r->to.l - r->from.l) * t, r->from.r + (r->to.r - r->from.r) * t };
}

static void route_to(channel_route *r, int rate, int mono, int flipped) {
    int mode = mono ? mono : -flipped;
    if (rate == r->rate && mode == r->mode) return;
    r->from = route_at(r, 0);
    r->left = rate == r->rate ? rate / 200 : 0;
    r->rate = rate;
    r->mode = mode;
    float mix = mono == 2 ? 0 : mono == 3 ? 1 : .5f;
    r->to = mono ? (shares){ mix, mix } : (shares){ flipped, 1 - flipped };
}

static void route_pair(const channel_route *r, float *a, unsigned i) {
    shares mix = route_at(r, i);
    float l = a[0], side = a[1] - l;
    a[0] = l + side * mix.l;
    a[1] = l + side * mix.r;
}

static void route_audio(const channel_route *r, float *a, unsigned frames, unsigned start) {
    for (unsigned i = start + 1; i < r->left && frames; ++i, a += 2, --frames) route_pair(r, a, i);
    if (r->mode > 0) mono_audio(a, frames, r->mode);
    if (r->mode < 0) swap_pair(a, frames);
}

/* The AirPlay tap and a held tail both need a low-pass at the lower
 * rate's Nyquist. Table the positive half of a Blackman-windowed sinc. */
#define RS_ZEROS 12
static float *sinc_kernel(int from, int to, int phases, int *half, float *k) {
    float ratio = from > to ? (float)to / from : 1.0f, fc = 0.46f * ratio, pi = 3.14159265f;
    *half = (int)(RS_ZEROS / (2 * fc)) + 1;
    if (!k) k = calloc((unsigned)*half * phases + 1, sizeof(float));
    for (int j = 0; k && j <= *half * phases; ++j) {
        float x = (float)j / phases, a = 2 * pi * fc * x, w = x / *half;
        k[j] = 2 * fc * (j ? sinf(a) / a : 1.0f) *
               (0.42f + 0.5f * cosf(pi * w) + 0.08f * cosf(2 * pi * w));
    }
    return k;
}

static inline float tail_weight(int k, float f) {
    float a = xf.kernel[__builtin_abs(k)], b = xf.kernel[__builtin_abs(k + 1)];
    return a + f * (b - a);
}

/* The entire tail is available, so a centred filter adds no delay.
 * Extend the endpoints and normalise each phase to preserve DC. */
static void resample_tail(const float *ring, float *out, unsigned cap, unsigned pos) {
    int at = (int)xf.pos, hn = xf.nch;
    double phase = (xf.pos - at) * xf.phases;
    int j = (int)phase;
    float f = (float)(phase - j);
    int k = j + (xf.half - 1) * xf.phases;
    double sum = 0;
    /* Keep the sums in registers for a contiguous mono or stereo window. */
    if (hn <= 2 && at >= xf.half - 1 && at + xf.half < (int)xf.len &&
        pos >= (unsigned)xf.half - 1 && pos + xf.half < cap) {
        const float *p = ring + hn * (pos + 1 - xf.half);
        double l = 0, r = 0;
        /* k is nonnegative for the first half, then negative. Walk each
         * half in order without taking two absolute values per tap. */
#ifdef __clang__
#pragma clang loop unroll(full)
#endif
        for (int side = 1; side >= -1; side -= 2) {
            for (int i = 0; i < xf.half; ++i, k -= xf.phases, p += hn) {
                const float *q = xf.kernel + side * k;
                double c = q[0] + f * (q[side] - q[0]);
                sum += c;
                l += p[0] * c;
                if (hn == 2) r += p[1] * c;
            }
        }
        out[0] = (float)(l / sum);
        if (hn == 2) out[1] = (float)(r / sum);
        return;
    }
    double v[PEQ_CHANNELS] = { 0 };
    for (int d = 1 - xf.half; d <= xf.half; ++d, k -= xf.phases) {
        int n = at + d;
        unsigned i = n < 0 ? 0 : (unsigned)n < xf.len ? (unsigned)n : xf.len - 1;
        if ((i += xf.head) >= cap) i -= cap;
        const float *p = ring + i * hn;
        float c = tail_weight(k, f);
        sum += c;
        for (int ch = 0; ch < hn; ++ch) v[ch] += (double)p[ch] * c;
    }
    for (int ch = 0; ch < hn; ++ch) out[ch] = (float)(v[ch] / sum);
}

/* Decide before routing whether this block goes into the hold. */
static unsigned prepare_fade(player_state *s, unsigned frames, int nch, int rate, int said) {
    int ms = said & XF_MS, stopped = said >> XF_STOPS != xf.stops;
    if (!ms && !xf.len) return 0; /* no fade or held tail: skip clock and position queries */
    unsigned cap = XF_FLOATS / (unsigned)nch;
    long long now = now_ns();
    double pts = decoded();
    /* The next track: another instance, or this one starting over from the end (should the player
     * keep the chain across a gapless change). The two windows overlap on
     * tracks under three seconds, so the position must actually go back. */
    int moved = sought;
    int mine = xf.len && xf.owner == s->id;
    int restart = mine && !sought && pts < xf.pts && xf.pts >= xf.length - XF_OVER_S && pts >= 0 &&
                  pts < XF_OVER_S;
    if (xf.len && (xf.total || !mine || restart)) {
        /* The mix begins on the first block after the hold, unless demo saw a stop since it began.
         * A tail whose file ended by itself waits XF_COLD_NS for a cold start, one cut short
         * XF_STALE_NS. Mid-mix, its track's pause only waits. A stop, a seek but
         * Resume's own, or a track more than XF_STALE_NS on, drops what is left. A
         * track shorter than the fade hands the rest to the next, retimed at another rate.
         * ponytail: limits in docs/internals.md. */
        /* Demo leaves the mark up until the next track. Only the first jump is Resume's. */
        if (xf.total && s->id == xf.mixer && moved && (said & XF_RESUMED) && xf.resumed != s->id)
            xf.resumed = s->id, moved = 0;
        if (xf.total && (stopped || (s->id == xf.mixer ? moved : now - xf.last > XF_STALE_NS)))
            xf.len = xf.total = 0;
        else if (!xf.total && (stopped || now - xf.last > (xf.ended ? XF_COLD_NS : XF_STALE_NS)))
            xf.len = 0;
        else if (!xf.total || rate != xf.out) {
            xf.first_peak = 1;
            double step = (double)xf.rate / rate;
            if (!xf.total) xf.pos = 0;
            xf.left = (unsigned)((xf.len - xf.pos) / step);
            xf.total = xf.total ? (unsigned)(xf.total * xf.step / step) : xf.left;
            xf.step = step, xf.out = rate;
            xf.kernel = 0;
            if (!xf.left || !xf.total)
                xf.len = xf.total = 0;
            else if (rate != xf.rate || xf.pos != (unsigned)xf.pos) {
                /* The hold leaves XF_SLACK floats free. The table needs at most
                 * 14 * 128 + 1 even at 384 -> 8 kHz. Use the gap after the last
                 * held frame, or its start at zero if that gap wraps too soon. */
                unsigned end = (xf.head + xf.len) % xf.cap * xf.nch;
                if (end + XF_SLACK / 2 > xf.cap * xf.nch) end = 0;
                xf.phases = rate < xf.rate ? 128 * rate / xf.rate : 128;
                xf.kernel = sinc_kernel(xf.rate, rate, xf.phases, &xf.half, xf.ring + end);
            }
        }
        if (xf.total) {
            xf.last = now, xf.mixer = s->id, xf.pts = pts;
            return 0;
        }
    }
    int length = mine ? xf.length : LENGTH;
    unsigned want = (unsigned)ms * (unsigned)(rate / 10) / 100; /* 32-bit: no __divdi3 here */
    if (want > cap - XF_SLACK / (unsigned)nch) want = cap - XF_SLACK / (unsigned)nch;
    int ending = want && length > 0 && pts >= 0 && pts > length - 2.0 * want / rate - XF_LEAD_S;
    mine = xf.len && xf.owner == s->id;
    if (mine && (moved || xf.len + frames > cap))
        xf.len = mine = 0; /* a seek: the held audio was left behind */
    /* A hold once begun is finished, whatever demo says now: no fade any more only stops it
     * growing, and the next track mixes what is held. Chosen over playing it out: no block runs
     * after the file's end to carry the rest. */
    if (mine && !ms) want = xf.len;
    if (!mine && (!ending || frames > cap - want ||
                  (!xf.ring && !(xf.ring = calloc(XF_FLOATS, sizeof(float))))))
        return 0;
    if (!xf.len) {
        if (xf.local == xf.ring + XF_FLOATS / 2) xf.local = 0;
        xf.cap = cap;
        xf.head = 0, xf.owner = s->id, xf.rate = rate, xf.nch = nch, xf.length = length;
        xf.stops = said >> XF_STOPS, xf.ended = xf.over = xf.rendered = 0;
        xf.smooth = said & XF_SMOOTH;
    }
    xf.last = now, xf.pts = pts;
    return want;
}

/* A speaker can take over after the hold has filled, even during a mix.
 * Save the source before EQ. Both versions share the read position, channel
 * order and fade curve. A plain hold needs only the source. */
static unsigned hold_source(float *a, unsigned frames, int nch, int effects, unsigned want) {
    unsigned cap = XF_FLOATS / (unsigned)nch, slack = XF_SLACK / (unsigned)nch;
    if (!xf.len && effects && !xf.local && want + slack <= cap / 2 && frames <= cap / 2 - want) {
        xf.cap = cap / 2;
        xf.local = xf.ring + XF_FLOATS / 2;
    }
    /* A longer fade or an effect enabled after a plain hold began. Only
     * these live edits can require moving samples already in the ring. */
    int grow = xf.local && xf.cap < cap && (want + slack > xf.cap || xf.len + frames > xf.cap);
    if (grow || (effects && !xf.local)) {
        float *local = calloc(XF_FLOATS, sizeof(float));
        if (local) {
            /* Unwrap into the new allocation. While growing, the second
             * half is scratch for the source. Otherwise both copies agree. */
            float *source = local;
            if (grow) {
                ring_copy(xf.local, local, xf.head, xf.len, xf.cap, nch, 0);
                source += XF_FLOATS / 2;
            }
            if (xf.len) {
                ring_copy(xf.ring, source, xf.head, xf.len, xf.cap, nch, 0);
                memcpy(xf.ring, source, xf.len * nch * sizeof(float));
                xf.head = 0;
            }
            xf.local = local;
            xf.cap = cap;
        } else if (!xf.len || xf.len + frames > xf.cap) {
            /* Don't start a fade without room for both versions. */
            xf.len = 0;
            return 0;
        } else if (grow)
            want = xf.cap - slack;
    }
    clean_pcm(a, frames, nch);
    ring_copy(xf.ring, a, (xf.head + xf.len) % xf.cap, frames, xf.cap, nch, 1);
    return want;
}

/* Frames of a put out in place: all of them, or fewer while the hold fills. */
static unsigned crossfade(float *ring, float *a, unsigned frames, int nch, int over, unsigned want,
                          unsigned *mix_left, float *more) {
    if (!want) {
        if (xf.total) {
            int hn = xf.nch; /* the ring holds the holder's channels */
            unsigned hcap = xf.cap;
            unsigned n = frames < xf.left ? frames : xf.left;
            clean_pcm(a, n, nch);
            *mix_left = xf.left;
            float filtered[PEQ_CHANNELS] = { 0 };
            /* The gains turn by a fixed angle a frame: exact at each block's start, rotated after,
             * in double (and cos d as 1 - 2 sin^2 d/2) or a long fade's rounding drifts to 1e-4. */
            float d = 1.5707963f / xf.total, p = (xf.total - xf.left + 0.5f) * d, h = sinf(d / 2);
            double in = sinf(p), out = cosf(p), sd = sinf(d), cd = 1 - 2.0 * h * h;
            /* Preview the next part of the same curve without consuming it. */
            unsigned extra = more ? xf.left - n : 0;
            if (extra > MIX_AHEAD) extra = MIX_AHEAD;
            double resume = 0;
            for (unsigned i = 0; i < n + extra; ++i, xf.pos += xf.step, a += nch) {
                if (i == n) resume = xf.pos, a = more;
                float fi = (float)in, fo = (float)out;
                if (xf.smooth) {
                    /* Smoothstep each track's power. The two powers still add to one. */
                    fi *= fi, fo *= fo;
                    fi *= __builtin_sqrtf(3 - 2 * fi);
                    fo *= __builtin_sqrtf(3 - 2 * fo);
                }
                unsigned at = (unsigned)xf.pos + xf.head;
                if (at >= hcap) at -= hcap;
                const float *tail = ring + at * hn;
                if (xf.kernel) {
                    resample_tail(ring, filtered, hcap, at);
                    tail = filtered;
                }
                float pair[2];
                if (hn == 2 && (route.mode || route.left)) {
                    pair[0] = tail[0], pair[1] = tail[1];
                    route_audio(&route, pair, 1, i);
                    tail = pair;
                }
                for (int c = 0; c < nch; ++c) {
                    /* Stereo under mono is its mean. Mono fills both sides. */
                    float x = hn == nch  ? tail[c]
                              : hn > nch ? (tail[0] + tail[1]) * .5f
                                         : tail[c % hn];
                    a[c] = a[c] * fi + x * fo;
                }
                double t = in * cd + out * sd;
                out = out * cd - in * sd, in = t;
            }
            if (extra) xf.pos = resume;
            if (!(xf.left -= n)) xf.len = xf.total = 0;
        }
        return frames;
    }
    if (over) xf.over = 1;
    unsigned cap = xf.cap;
    if (xf.local) {
        clean_pcm(a, frames, nch);
        /* Keep one channel order in the ring across any number of Swap changes. */
        if (hold_route.mode < 0 && nch == 2) swap_pair(a, frames);
        ring_copy(xf.local, a, (xf.head + xf.len) % cap, frames, cap, nch, 1);
    }
    xf.len += frames;
    unsigned k = (frames + 1) / 2;
    if (xf.len > want && xf.len - want > k) k = xf.len - want;
    if (k > frames) k = frames;
    ring_copy(ring, a, xf.head, k, cap, nch, 0);
    if (nch == 2) route_audio(&route, a, k, 0);
    xf.head = (xf.head + k) % cap;
    xf.len -= k;
    xf.rendered = xf.rendered > k ? xf.rendered - k : 0;
    return k;
}

/* AirPlay's tap (peq.h): what plays, at CAST_RATE, 16-bit, while the q2-airplay app reads. Another
 * rate goes through a windowed sinc (Blackman, RS_ZEROS zero crossings a side at the lower rate's
 * cutoff), its kernel tabled at RS_PHASES points an input frame, read between the nearest two.
 * Dither (TPDF, 1 LSB) only where a sample isn't 16-bit already. */
#define RS_PHASES 512
#define CAST_END_S 2.5 /* a song left this close to its end runs into the next: no skip */
static struct {
    cast_tap *t;
    unsigned look;      /* frames since the file or, idle, its beat was last looked at */
    int live;           /* the app beat at the last look: looked at every block */
    int rate, half;     /* the kernel's input rate, its taps a side */
    float *kernel;      /* half * RS_PHASES + 1 points, from the centre out */
    float *buf;         /* stereo history, then the block */
    unsigned cap, held; /* buf's frames, those held from earlier blocks */
    double pos;         /* the next output frame's place in buf */
    unsigned noise, id; /* the dither's LCG; the last block's filter instance */
    double pts;         /* its end's place in its song, s */
    int len, muted, in; /* its song's length, s; the last block muted; its rate */
    int skipped;        /* the preceding block skipped the local render */
} cs;

static cast_tap *cast_live(int rate, unsigned frames) {
    if (!cs.live &&
        cs.look < (unsigned)rate) { /* idle: looked at once a second of audio, no clock read */
        cs.look += frames;
        return 0;
    }
    cs.look = 0;
    if (!cs.t) {
        unsigned head[2] = { 0, 0 };
        int fd = open(CAST_FILE, 2); /* O_RDWR */
        if (fd < 0) return 0;
        if (read(fd, head, sizeof head) == sizeof head && head[0] == CAST_MAGIC &&
            head[1] == sizeof(cast_tap))
            cs.t = map_whole(fd, sizeof(cast_tap), 3);
        close(fd);
        if (!cs.t) return 0;
    }
    /* signed: a beat may land after the clock is read, one tick ahead of it */
    cs.live = (int)(CAST_CLOCK(now_ns()) - cs.t->want) < CAST_STALE_PLAYER;
    return cs.live ? cs.t : 0;
}

static void rs_reset(void) {
    cs.held = (unsigned)cs.half; /* a silent run-in, so the first output frame has its history */
    cs.pos = cs.half;
    if (cs.buf) memset(cs.buf, 0, 8 * cs.held);
}

static void rs_kernel(int rate) {
    free(cs.kernel);
    free(cs.buf);
    cs.buf = 0, cs.cap = 0;
    cs.kernel = sinc_kernel(rate, CAST_RATE, RS_PHASES, &cs.half, 0);
    cs.rate = cs.kernel ? rate : 0;
}

/* x in 16-bit steps, dithered unless it is a whole step already. */
static float dithered(float x) {
    float v = x * 32768.0f;
    /* A float at 2^23 or above has no fractional bits and may not fit in an int. */
    if (__builtin_fabsf(v) < 0x1p23f && v != (float)(int)v) { /* TPDF dither */
        cs.noise = cs.noise * 1664525u + 1013904223u;
        v += (float)((int)(cs.noise >> 16 & 255) - (int)(cs.noise >> 24)) * (1.0f / 256);
    }
    return v;
}

/* Also the rounding in stock's float to 16-bit converter (tools/peq.py PCM16), after any software
 * volume: rounding alone distorts what is quiet. */
short s16(float x) {
    if (!__builtin_isfinite(x)) return 0;
    float v = dithered(x);
    return v >= 32767.0f ? 32767 : v <= -32768.0f ? -32768 : (short)(v + (v >= 0 ? 0.5f : -0.5f));
}

static inline __attribute__((always_inline)) void cast_put(cast_tap *t, unsigned seq, float l,
                                                           float r) {
    short *o = t->ring[seq & (CAST_RING - 1)];
    o[0] = s16(l), o[1] = s16(r);
}

/* frames of a (interleaved, nch) at rate into the ring; the new seq. */
static unsigned cast_copy(cast_tap *t, const float *a, unsigned frames, int nch, int rate) {
    unsigned seq = t->seq, r = nch > 1;
    if (rate == CAST_RATE) {
        for (unsigned i = 0; i < frames; ++i, a += nch) cast_put(t, seq++, a[0], a[r]);
        cs.in = rate;
        return seq;
    }
    if (rate != cs.in) { /* another rate: the resampler's history starts again */
        if (rate != cs.rate) rs_kernel(rate);
        rs_reset();
    }
    cs.in = rate;
    if (!cs.kernel) return seq;
    unsigned n = cs.held + frames;
    if (n > cs.cap) { /* room for the block after the history */
        float *b = calloc(2 * (n + 4096), sizeof(float));
        if (!b) return seq;
        if (cs.buf) memcpy(b, cs.buf, 8 * cs.held);
        free(cs.buf);
        cs.buf = b, cs.cap = n + 4096;
    }
    for (unsigned i = 0; i < frames; ++i, a += nch)
        cs.buf[2 * (cs.held + i)] = a[0], cs.buf[2 * (cs.held + i) + 1] = a[r];
    double step = (double)rate / CAST_RATE;
    const float *k = cs.kernel;
    int half = cs.half;
    while (cs.pos + half < n) {
        int i = (int)cs.pos;
        /* in double: a fraction just under 1 that (float) rounded up to 1 made jf RS_PHASES, so the
         * taps read a point past the kernel's end and one before its start */
        double x = (cs.pos - i) * RS_PHASES;
        int jf = (int)x;
        float ff = (float)(x - jf);
        const float *p = cs.buf + 2 * (i - half + 1), *q;
        float l = 0, rr = 0;
#ifdef __clang__
#pragma clang loop unroll_count(4)
#endif
        for (int d = half - 1; d >= 0; --d, p += 2) { /* frames at and before the point */
            q = k + d * RS_PHASES + jf;
            float c = q[0] + ff * (q[1] - q[0]);
            l += p[0] * c, rr += p[1] * c;
        }
#ifdef __clang__
#pragma clang loop unroll_count(4)
#endif
        for (int d = 1; d <= half; ++d, p += 2) { /* after it */
            q = k + d * RS_PHASES - jf - 1;
            float c = q[0] + (1 - ff) * (q[1] - q[0]);
            l += p[0] * c, rr += p[1] * c;
        }
        cast_put(t, seq++, l, rr);
        cs.pos += step;
    }
    unsigned drop = (unsigned)((int)cs.pos - half + 1); /* frames no output needs again */
    if (drop > n) drop = n;
    for (unsigned i = 0; i < 2 * (n - drop); ++i) cs.buf[i] = cs.buf[2 * drop + i];
    cs.held = n - drop, cs.pos -= drop;
    return seq;
}

/* A block about to play (before a fade holds any back): a seek, or a skip (a new song
 * while the last wasn't near its end), marks jump_seq, and the resampler starts afresh there. */
static void cast_jump(cast_tap *t, player_state *s) {
    int jump = cs.id &&
               ((unsigned)s->id != cs.id ? !(cs.len > 0 && cs.pts >= cs.len - CAST_END_S) : sought);
    if (jump) {
        t->jump_seq = t->seq;
        __asm__ volatile("" ::: "memory");
        ++t->jumps;
        if (cs.rate) rs_reset();
    }
    cs.id = (unsigned)s->id, cs.pts = decoded(), cs.len = LENGTH;
}

static void cast_tap_block(cast_tap *t, player_state *s, const float *a, unsigned frames, int nch,
                           int rate) {
    unsigned seq = cast_copy(t, a, frames, nch, rate);
    double pts = decoded();
    t->id = (unsigned)s->id;
    t->pts_ms = pts >= 0 ? (int)(pts * 1000) : 0;
    t->dsd = 0;
    t->stamp = now_ns();
    __asm__ volatile("" ::: "memory"); /* the frames before seq */
    t->seq = seq;
}

/* Both envelopes span a continuous output. Neither advances while the player is idle. */
static night_dsp night;
static float eq_over;
static peak_window eq_peaks;
static int peak_rate;
static void reset_levels(void) {
    route.rate = 0, route.left = 0;
    night.on = 0;
    eq_over = 0;
    eq_peaks = (peak_window){ 0 };
}

/* An EQ's peaks over full scale, which the output's converter would clip. A cut makes them too: it
 * shifts the phases that kept a loud song's peaks down. room is the gain of a software volume after
 * this, which may bring them under. Limit the overlap here too, once, with
 * the same gain history. With EQ off, release the cut by the end of the mix. */
static void eq_limit(float *a, unsigned frames, int nch, int rate, float room, unsigned enabled,
                     unsigned mix_left, int preview, int dse, const float *more) {
    if (!enabled && !eq_over && !mix_left) return;
    if (rate != peak_rate) {
        eq_peaks = (peak_window){ 0 };
        peak_rate = rate;
    }
    /* With no cut to release, scan pairs of samples until the first
     * overload or both EQ and Crossfade detection end. Resume at the
     * start of the affected frame even for an odd channel count. */
    preview = preview && mix_left && nch <= 2;
    if (!eq_over && !preview && !dse) {
        unsigned active = enabled > mix_left ? enabled : mix_left;
        unsigned samples = (active < frames ? active : frames) * nch, i = 0;
        while (i + 1 < samples && __builtin_fabsf(a[i]) * room <= 1 &&
               __builtin_fabsf(a[i + 1]) * room <= 1)
            i += 2;
        if (i == samples || (i + 1 == samples && __builtin_fabsf(a[i]) * room <= 1)) return;
        unsigned done = i / nch;
        enabled = enabled > done ? enabled - done : 0;
        mix_left = mix_left > done ? mix_left - done : 0;
        a += done * nch;
        frames -= done;
    }
    /* Apply the room ceiling to both the sample and reconstructed peaks
     * of the sum. A decoder read can continue past the last mixed frame. */
    float mix_scale = dse ? room / x_ceiling : room;
    float release = 1 - 10.0f / rate;
    float demand = 0;
    unsigned batch = 0;
    for (float *end = a + frames * nch; a < end; a += nch) {
        float top = 0, scale = mix_left ? mix_scale : room;
        /* The two tracks were limited separately. Their sum can cross
         * full scale between samples. Use one gain for the mixed pair. */
        if (preview && mix_left) {
            if (!batch) {
                if (dse && nch == 2) {
                    unsigned n = (end - a) / 2;
                    demand = mix_advance(a, n, more, 1 - room, xf.first_peak, &batch);
                } else {
                    unsigned n = (end - a) / nch;
                    demand = mix_peak(a, n < mix_left ? n : mix_left, nch, xf.first_peak);
                    batch = MIX_BATCH;
                }
                xf.first_peak = 0;
                demand *= scale;
                /* Leave a small allowance for rounding and the gain ramp. */
                if (demand > 1) demand *= 1.0005f;
            }
            --batch;
            top = demand;
        }
        int on = enabled != 0;
        if (on) --enabled;
        unsigned left = mix_left;
        if (mix_left) --mix_left;
        if (on || left) {
            if (nch == 2) {
                float l = __builtin_fabsf(a[0]) * scale, r = __builtin_fabsf(a[1]) * scale;
                if (l > top) top = l;
                if (r > top) top = r;
            } else {
                for (int c = 0; c < nch; ++c) {
                    float v = __builtin_fabsf(a[c]) * scale;
                    if (v > top) top = v;
                }
            }
        } else if (!eq_over) {
            return;
        }
        if (top <= 1 && !eq_over) continue;
        /* Leave the last 50 ms of a mix free to return to unity. */
        float crest = 0;
        if ((on || left > (unsigned)rate / 20) && top < 1e6f)
            crest = window_peak(&eq_peaks, top, rate / 40, 1);
        else
            eq_peaks = (peak_window){ 0 };
        float gain = peak_gain(&eq_over, top, release, on ? 0 : left, crest);
        if (nch == 2)
            a[0] *= gain, a[1] *= gain;
        else
            for (int c = 0; c < nch; ++c) a[c] *= gain;
    }
}

/* Keep the EQ slide and the loaded room. Drop the old signal from both
 * sides of the slide and restart the headphone effects on the next block. */
static void drop_history(player_state *s) {
    memset(s->dsp.current.z, 0, sizeof s->dsp.current.z);
    if (s->dsp.ramp) memset(s->dsp.next.z, 0, sizeof s->dsp.next.z);
    if (s->stereo.feed.on) xfeed_reset(&s->stereo.feed, s->dsp.rate);
    s->stereo.started = 0;
    s->ending = 0;
}

/* Casting can start before a hold. Keep its room ready so the first held
 * frames don't play dry during a reload. Clearing started makes room_controls
 * reset the delay lines before the next render. */
static void pause_stereo(stereo_dsp *d, int rate, int keep_room) {
    struct surround *ready = keep_room ? d->room : 0;
    if (ready && !d->started && !d->request && !d->incoming) return;
    if (ready) d->room = 0;
    stereo_discard(d);
    int unavailable = d->unavailable, load_failed = d->load_failed;
    stereo_reset(d, rate);
    d->room = ready;
    d->unavailable = unavailable;
    d->load_failed = load_failed;
}

static af_data *play(af_instance *af, af_data *data) {
    player_state *s = af->setup;
    if (!data || !data->audio || data->len <= 0 || data->nch < 1) return data;
    if (data->format == AF_FORMAT_FLOAT_LE && data->bps == 4 && data->nch == s->dsp.channels &&
        data->rate == s->dsp.rate && !(data->len % (4 * data->nch))) {
        unsigned frames = (unsigned)data->len / (4 * data->nch);
        int fresh = s->fresh;
        if (sought || !last_id) reset_levels();
        if (fresh) adopt(s);
        int level = watch_setting(&s->feed, CROSSFEED_FILE, data->rate, frames, 1);
        int filtering = !s->dsp.current.bypass || s->dsp.ramp || s->dsp.waiting || level ||
                        stereo_on(&s->stereo);
        if (filtering) {
            double pts = decoded();
            if (sought || (fresh && xf.len)) drop_history(s);
            s->ending = LENGTH > 0 && pts >= 0 && pts > LENGTH - XF_LEAD_S;
            if (s->ending) last_at = now_ns();
        }
        /* AirPlay: the EQ is for the Q2's own output, so a speaker gets the song without it */
        cast_tap *cast = cast_live(data->rate, frames);
        /* silent while the app mutes, and until demo has the earphones' volume back (volume -1) */
        int mute = (cast && cast->mute) || (cs.t && cs.t->volume >= 0);
        if (cast)
            cast_jump(cast, s);
        else if (cs.id) /* the app is quiet and hears no seek: its return is a jump */
            cs.id = ~0u, cs.len = 0;
        if (mute != cs.muted) {
            cs.muted = mute;
            eq_over = 0;
            eq_peaks = (peak_window){ 0 };
            if (cs.rate) rs_reset();
        }
        /* A stereo tail can still be playing under a mono track. */
        int stereo = data->nch == 2, pair = stereo || (xf.len && xf.nch == 2);
        int surround = (level & ((1 << WIDTH_SHIFT) - 1)) == FEED_SURROUND;
        int mixed = pair ? watch(&s->mono, MONO_FILE, data->rate, frames) : 0;
        int flipped = stereo && watch(&s->swap, SWAP_FILE, data->rate, frames);
        if (!pair || (fresh && (last_id == s->id || (!xf.len && !route.left))))
            route.rate = 0, route.left = 0;
        if (pair) route_to(&route, data->rate, mixed, flipped);
        int quiet = watch(&s->lift, NIGHT_LISTENING_FILE, data->rate, frames);
        /* Start storing in a stable channel order. An active hold continues
         * through edits, but a new one can wait out a slide in its lead. */
        int moving = stereo && ((mixed && stereo_on(&s->stereo)) ||
                                (route.left && (quiet || night.on || stereo_on(&s->stereo))));
        int fade = watch(&s->fade, XFADE_FILE, data->rate, frames);
        unsigned want =
            moving && !xf.len ? 0 : prepare_fade(s, frames, data->nch, data->rate, fade);
        /* A held frame may reach the headphones after casting ends. Keep
         * rendering it locally while the sender reads the original ring. */
        if (cs.skipped && (!mute || want)) peq_reset(&s->dsp, data->rate, data->nch, &s->preset);
        int eq = !s->dsp.current.bypass || s->dsp.ramp || s->dsp.waiting;
        if (want) {
            int effects = eq || quiet || night.on || stereo_on(&s->stereo) || (stereo && level) ||
                          (data->nch == 1 && surround);
            want = hold_source(data->audio, frames, data->nch, effects, want);
        }
        /* A successful hold already cleaned the source before copying it. */
        if (filtering && !want) clean_pcm(data->audio, frames, data->nch);
        int skip = mute && !want;
        /* A mute without a hold can release the room. Resume at its
         * fallback level until the replacement's delay has filled. */
        if (cs.skipped && !skip && stereo && !mixed && surround && !s->stereo.room) {
            s->stereo.started = 0;
            s->stereo.fallback.choice = 1;
        }
        cs.skipped = skip;
        if (skip) quiet = night.on = 0;
        unsigned enabled = !mute && eq ? frames : 0;
        /* The bypass can land partway through a read. Only the actual
         * slide can add new EQ peaks, even on a large decoder block. */
        if (enabled && (s->dsp.waiting ? s->dsp.pending.bypass : s->dsp.ramp && s->dsp.next.bypass))
            enabled = s->dsp.ramp + (s->dsp.waiting ? s->dsp.ramp_length : 0);
        if (eq && !skip) peq_process(&s->dsp, data->audio, frames);
        if (stereo && want) {
            /* Keep the room's input order fixed during the hold. Preserve
             * Night's mono detector if already selected. A change reopens
             * that pair once, then all edits act only at the delayed read. */
            if (!xf.len) {
                hold_route = (channel_route){ 0 };
                route_to(&hold_route, data->rate, quiet || night.on ? mixed : 0, flipped);
            } else if (hold_route.mode > 0 && mixed != hold_route.mode)
                route_to(&hold_route, data->rate, 0, 0);
            route_audio(&hold_route, data->audio, frames, 0);
            hold_route.left = frames < hold_route.left ? hold_route.left - frames : 0;
        } else if (stereo)
            route_audio(&route, data->audio, frames, 0);
        /* Process each track once, before crossfade. Don't let the side filter
         * put a stereo tail back into Mono Audio. */
        if ((mixed || !s->stereo.started) && shaping(&s->stereo))
            s->stereo.history = (stereo_history){ 0 };
        if (skip && stereo_on(&s->stereo))
            pause_stereo(&s->stereo, data->rate, (fade & XF_MS) && !mixed && surround);
        /* What may play over full scale here, as the volume after this brings it under. AirPlay's
         * tap comes before that volume. */
        float room = cast ? 1 : volume_after(af);
        s->stereo.cut = 1 - room;
        /* A volume rise can expose peaks between the held samples.
         * Catch the added gain at readout. Keep the room rendering to
         * the old ceiling so the same rise never gets limited twice. */
        int louder = want && xf.rendered && s->stereo.cut < xf.cut;
        if (louder && surround && !mixed) s->stereo.cut = xf.cut;
        if (stereo && !skip) stereo_run(&s->stereo, data->audio, frames, mixed ? 0 : level);
        if (data->nch == 1 && !skip) mono_run(&s->stereo, data->audio, frames, level);
        /* A retry can restore the room without a change of track or format. */
        if (s->feed.f && s->feed.bytes == FEED_WORDS * sizeof *s->feed.f) {
            int bypass = data->nch == 1 || s->stereo.unavailable || s->stereo.load_failed;
            if (s->feed.f[FEED_UNAVAILABLE] != bypass) s->feed.f[FEED_UNAVAILABLE] = bypass;
        }
        /* Night Listening (night_listening.c), last of what shapes a track's own sound, so a held
         * tail isn't lifted twice. One lift for every instance: a gapless join carries on.
         * ponytail: as Crossfeed, a station and a source app (q2video) get none, nor do DSD and
         * DoP; their loud parts play no louder than a filtered song's. */
        if (quiet || night.on) night_run(&night, data->audio, frames, data->nch, data->rate, quiet);
        unsigned mix_left = 0;
        float *ring = mute || !xf.local ? xf.ring : xf.local;
        /* A room in the tail can outlive the setting. The speaker uses
         * the original ring and never inherits the headphone ceiling. */
        if (want && xf.local && s->stereo.room) {
            xf.rendered = xf.len + frames;
            if (!louder) xf.cut = s->stereo.cut;
        }
        unsigned recheck = louder && !mute ? xf.rendered : 0;
        if (want && !recheck) xf.first_peak = 1;
        int dse = !mute && (s->stereo.room || (xf.total && xf.pos < xf.rendered));
        /* Both the local hold and a settled incoming room have enough
         * future audio to measure a crest across a decoder boundary. */
        float ahead[2 * MIX_AHEAD], *more = 0;
        if (dse && stereo && xf.total && room_preview(&s->stereo, ahead)) {
            if (quiet || night.on) {
                night_dsp copy = night;
                night_run(&copy, ahead, MIX_AHEAD, 2, data->rate, quiet);
            }
            more = ahead;
        }
        frames = crossfade(ring, data->audio, frames, data->nch, eq || s->stereo.cut > 0, want,
                           &mix_left, more);
        if (recheck && stereo && xf.rendered >= MIX_AHEAD) {
            ring_copy(xf.local, ahead, xf.head, MIX_AHEAD, xf.cap, 2, 0);
            route_audio(&route, ahead, MIX_AHEAD, frames);
            more = ahead;
        }
        route.left = frames < route.left ? route.left - frames : 0;
        data->len = (int)(frames * 4 * data->nch);
        /* EQ may be off or volume higher by the time a held frame plays. */
        if (!mute && !mix_left && xf.len && xf.over) enabled = frames;
        if (recheck) mix_left = recheck, dse = 1;
        if (mix_left) {
            int mode = more ? 2 : dse && stereo;
            if (xf.peak_mode != mode) xf.first_peak = 1;
            xf.peak_mode = mode;
        }
        /* A rendered room in the hold already proves the SIMD meter
         * can run, even if the incoming rate cannot load a room. */
        eq_limit(data->audio, frames, data->nch, data->rate, room, enabled, mix_left,
                 dse || !s->stereo.unavailable, mix_left && dse, more);
        if (cast) cast_tap_block(cast, s, data->audio, frames, data->nch, data->rate);
        tap(data->audio, frames, data->nch, data->rate);
        if (mute) memset(data->audio, 0, (unsigned)data->len);
    } else if (!s->dsp.channels) {
        reset_levels();
        if (feed_carry_id) feed_adopt(s); /* discard any pending stereo history across DSD */
        xf.len = xf.total =
            0; /* DSD or the like plays between: the tail has nothing to mix under */
        cast_tap *cast = cast_live(data->rate, 4096);
        if (cast) cast->dsd = 1; /* played untouched: the app says so */
    } else {
        /* Audio outside the negotiated format played unfiltered between blocks. */
        drop_history(s);
        reset_levels();
        xf.len = xf.total = 0;
    }
    /* Nothing held (a mix done, a tail dropped, DSD between): the ring goes back, and the next hold
     * callocs it again. ponytail: freed at the first block that finds nothing held, so a tail no
     * block drops (a stop in the hold with nothing played after it, a hold whose next track was
     * taken away) keeps the ring until the next track plays; each fade faults its pages in again.
     * Keeping the buffers would lift the second at the cost of up to 12 MB between fades. */
    if (!xf.len && xf.ring) {
        if (xf.local != xf.ring + XF_FLOATS / 2) free(xf.local);
        free(xf.ring);
        xf.local = xf.ring = xf.kernel = 0;
    }
    last_id = s->id;
    return data;
}

/* The ready preload's sh_audio, before decoder init. FLAC's format is in
 * STREAMINFO, MP3's channel count and WMA's rate and count in WAVEFORMATEX. */
static int stereo_rate(const char *sh, int format) {
    int rate = *(const int *)(sh + 0x3c), channels = *(const int *)(sh + 0x44);
    const unsigned char *info = *(const unsigned char *const *)(sh + 0xc8);
    int codec = *(const int *)(sh + 8);
    const char *wf = *(const char *const *)(sh + 0xc4);
    /* A preload still reports the default S16 before decoder init. Compare the
     * decoder's actual output format at EOF with what the header will select.
     * A change makes ao_init reopen and discard any undrained room. */
    if (codec == 0x43614c66) {
        if (!info || *(const int *)(sh + 0xcc) != 34) return 0;
        int bits = 1 + ((info[12] & 1) << 4) + (info[13] >> 4);
        if (format != (bits > 16 ? 0x19 : 9)) return 0; /* FLAC: S32 or S16 */
        rate = (info[10] << 12) | (info[11] << 4) | (info[12] >> 4);
        channels = 1 + ((info[12] >> 1) & 7);
    } else if (codec == 1 || codec == 0x63616c61) { /* PCM or ALAC */
        if (!wf) return 0;
        int bits = *(const unsigned short *)(wf + 14);
        if (codec == 0x63616c61) bits = bits > 16 ? 32 : 16;
        if (format != bits - 7) return 0; /* 16, 24, 32 bits: 9, 17, 25 */
    } else if (codec == 0x55) {
        if (format != 9) return 0; /* libmad */
    } else if (codec == 0x4134504d || codec == 0x566f || codec == 0x161) {
        if (format != AF_FORMAT_FLOAT_LE) return 0; /* AAC, Vorbis, WMA */
    } else {
        char *mp = MPCTX, *old = mp ? *(char **)(mp + 0x2c) : 0;
        if (!old || *(const int *)(old + 8) != codec) return 0;
    }
    if (wf) {
        if (!channels) channels = *(const unsigned short *)(wf + 2);
        if (!rate) rate = *(const int *)(wf + 4);
    }
    if (!rate && codec == 0x4134504d) {
        /* A raw AAC preload queues the first ADTS packet. Only the four
         * rates shared with the room can carry a stereo track. */
        const char *ds = *(const char *const *)sh;
        const char *packet = ds ? *(const char *const *)(ds + 0x48) : 0;
        int len = packet ? *(const int *)packet : 0;
        const unsigned char *h = len >= 7 ? *(const unsigned char *const *)(packet + 0x28) : 0;
        if (h && h[0] == 0xff && (h[1] & 0xf6) == 0xf0 &&
            (((h[3] & 3) << 11) | (h[4] << 3) | (h[5] >> 5)) == len) {
            static const int rates[16] = { 96000, 88200, 0, 48000, 44100 };
            rate = rates[(h[2] >> 2) & 15];
            channels = ((h[2] & 1) << 2) | (h[3] >> 6);
        }
    }
    return channels == 2 ? rate : 0;
}

/* A quiet gap can precede a late reflection. Find the last sample above
 * half a 16-bit step in either ear, then fade both ears together for 4 ms.
 * Keep the direct arrival even if the track ends in digital silence. */
static void finish_reflections(af_data *data, unsigned direct) {
    float *a = data->audio;
    unsigned frames = data->len / 8, fade = data->rate / 250;
    unsigned end = direct + room_audible(a + 2 * direct, frames - direct);
    if (end > direct) {
        end = end + fade < frames ? end + fade : frames;
        if (fade > end - direct) fade = end - direct;
        for (unsigned i = 0; i < fade; ++i) {
            float gain = (float)i / fade;
            a[2 * (end - i) - 2] *= gain;
            a[2 * (end - i) - 1] *= gain;
        }
    }
    data->len = 8 * end;
}

af_data *peq_finish(af_instance *af, af_data *data, int capacity, const char *next) {
    while (af && af->play != play) af = af->next;
    if (!af || !af->setup || NEXT_FLAG || STOP_FLAG || SEEK_PENDING) return data;
    player_state *s = af->setup;
    if (s->id != last_id || !s->stereo.started || !s->stereo.room || s->dsp.channels != 2)
        return data;
    if (!xf.len && next && KEEP_GAPLESS && stereo_rate(next, data->format) == s->dsp.rate) {
        s->ending = 1; /* carry even if the file's reported duration was wrong */
        last_at = now_ns();
        return data;
    }
    unsigned tail, direct = room_delay(&s->stereo, &tail);
    /* The hold and the unprocessed AirPlay stream keep their own timing. */
    if (xf.len || (s->fade.f && (*s->fade.f & XF_MS)) || cs.live) tail = 0;
    int len = 8 * (direct + tail);
    /* af_play stops at zero bytes. Restart at the float filter, including
     * Crossfade's hold, then run the remaining volume and format filters. */
    /* Keep the result alive through the last downstream filter. If memory
     * is tight, retry with just the delay through the direct arrival. */
    for (;;) {
        if (data->audio && len <= capacity) {
            memset(data->audio, 0, len);
            break;
        }
        free(s->drain);
        s->drain = calloc(1, len);
        if (s->drain) {
            data->audio = s->drain;
            break;
        }
        if (!tail) return data;
        tail = 0;
        len = 8 * direct;
    }
    *data = (af_data){ data->audio, len, s->dsp.rate, 2, AF_FORMAT_FLOAT_LE, 4 };
    sought = 0;
    data = play(af, data);
    if (tail && data->len == len && !xf.len) finish_reflections(data, direct);
    s->ending = s->stereo.started = 0; /* once only, with no carry into the next track */
    for (af = af->next; af && data && data->len > 0; af = af->next) data = af->play(af, data);
    return data;
}

static void uninit(af_instance *af) {
    if (af->setup) {
        player_state *s = af->setup;
        /* Before the idle loop clears them (0x42da70): a skip or stop has one up here, a file's end
         * neither. */
        int ended = !NEXT_FLAG && !STOP_FLAG;
        if (!ended) {
            s->ending = 0;
            if (s->id == last_id) reset_levels();
        }
        leave(s);
        free(s->drain);
        if (xf.len && xf.owner == s->id) xf.ended = ended;
    }
    free(af->data);
    free(af->setup);
    af->data = 0;
    af->setup = 0;
}

int peq_open(af_instance *af) {
    af->control = control;
    af->uninit = uninit;
    af->play = play;
    af->mul = 1;
    af->delay = 0;
    af->data = calloc(1, sizeof(af_data));
    af->setup = calloc(1, sizeof(player_state));
    if (!af->data || !af->setup) return -2; /* af_create calls uninit on failure. */
    ((player_state *)af->setup)->id = ++xf_ids;
    return 1;
}

#ifndef PEQ_HOST
/* The software side of mixer_setvolume (0x428820). Stock removes every format filter when the
 * two ends match, even with ReplayGain still expecting floats between them. Volume passes its
 * format through, so removing just that filter leaves the others negotiated. Reinitializing
 * the whole chain on each wheel step would reset the EQ. */
typedef struct {
    af_instance *first, *last;
    af_data input, output;
} af_stream;
/* V1.39's af_info descriptors. Only one volume filter can be installed. */
#define AF_VOLUME ((const void *)0x899960u)
#define AF_FORMAT ((const void *)0x8954a0u)
#define AF_DUMMY ((const void *)0x8951a0u)
#define AF_REMOVE ((void (*)(af_stream *, af_instance *))0x44c604u)

static void mixer_full(af_stream *s) {
    af_instance *volume = 0, *dummy = 0;
    int filtered = 0;
    for (af_instance *f = s->first; f; f = f->next) {
        if (f->info == AF_VOLUME)
            volume = f;
        else if (f->info == AF_DUMMY)
            dummy = f;
        else if (f->info != AF_FORMAT)
            filtered = 1;
    }
    if (!volume) return;
    AF_REMOVE(s, volume);
    /* A resampler can need the leading S16 conversion even at full volume. Keep stock's
     * whole conversion path whenever the two ends differ. */
    if (s->input.rate != s->output.rate || s->input.nch != s->output.nch ||
        s->input.format != s->output.format || s->input.bps != s->output.bps)
        return;
    af_instance *first = s->first;
    if (!filtered && dummy) {
        /* A 24-bit file through volume alone went down to S16 and back. */
        for (af_instance *f = first, *next; f; f = next) {
            next = f->next; /* af_remove frees f */
            if (f->info == AF_FORMAT) AF_REMOVE(s, f);
        }
        *dummy->data = s->input;
    } else if (first && first->info == AF_FORMAT && first->next && first->next->info == AF_FORMAT) {
        /* Volume installed before ReplayGain can leave S32 -> S16 -> float. Ask only the
         * second converter to take the original input, and drop the first if it can. */
        af_instance *second = first->next;
        af_data in = s->input;
        if (second->control(second, AF_CONTROL_REINIT, &in) == 1) AF_REMOVE(s, first);
    }
}

static float soft_gain; /* the volume filter's, on its louder side */
static float volume_after(const af_instance *af) {
    for (const af_instance *f = af->next; f; f = f->next)
        if (f->info == AF_VOLUME) return soft_gain;
    return 1;
}

int mixer_volume(af_stream *s, const float *level, float *gain) {
    if (level[0] == 100 && level[1] == 100) {
        mixer_full(s);
        return 0;
    }
    /* Either channel alone at 100 still needs Balance. Apply stock's curve to each side.
     * Choosing both slopes by the left level can give the right a negative gain before log10. */
    double low = *(const float *)0xafaf44u * 0.0001;
    for (int i = 0; i < 2; i++)
        gain[i] = level[i] < 50 ? level[i] * low : 0.1 + (level[i] - 50) * 0.018;
    for (int i = 2; i < 8; i++)
        gain[i] = level[0] < 50 ? (level[0] + level[1]) * low * 0.5 : gain[0];
    soft_gain = gain[0] > gain[1] ? gain[0] : gain[1];
    return 1;
}

/* Bluetooth's resampler across a gapless change (docs/internals.md#bluetooth-resampler). ALSA runs
 * at 48 kHz there, so for any other rate the player appends lavcresample (af_info at 0x8a5b30), a
 * new instance each file. Its SwrContext holds the last half filter of input back until more comes:
 * freed with the instance (0x4ad884), that never plays, and the next file arrives about 10 frames
 * early, a click. An instance freed after a block within XF_LEAD_S of its track's end (read here,
 * as the PEQ filter is not in the chain with the EQ off from boot) keeps its context here; the next
 * one swaps it for its own fresh one on its first block, if both were set up alike (ctx_*, what
 * stock's reinit compares, and channels) and under CARRY_STALE_NS later. Stock's seek empties the
 * player's buffers but not this one, so the first block after it starts the context afresh. */
typedef struct {
    void *swr, *in, *tmp;
    int alloc[2], length, linear, phase;
    double cutoff;
    char ctx[32]; /* ctx_out_rate, ctx_in_rate, filter size, phase shift, linear (+pad), ctx_cutoff
                   */
} lavc_resample;
_Static_assert(sizeof(lavc_resample) == 0x48 && __builtin_offsetof(lavc_resample, ctx) == 0x28,
               "lavcresample ABI");
#define SWR_INIT ((int (*)(void *))0x41e38cu) /* drops what is held, keeps the filter's table */
#define SWR_FREE ((void (*)(void **))0x41e330u)
static struct {
    void *swr;
    char ctx[32];
    int nch;
    long long at;
} rs;
static lavc_resample *rs_last; /* the instance that resampled the last block */
static long long rs_end;       /* now_ns of that block if near its track's end, else 0 */
static af_data *rs_play(af_instance *af, af_data *data) {
    lavc_resample *s = af->setup;
    if (s != rs_last) {
        void *swr = rs.swr;
        rs.swr = 0, rs_last = s;
        if (swr && rs.nch == af->data->nch && !memcmp(rs.ctx, s->ctx, sizeof rs.ctx) &&
            now_ns() - rs.at < CARRY_STALE_NS) {
            void *fresh = s->swr;
            s->swr = swr, swr = fresh;
        }
        SWR_FREE(&swr);
    } else if (sought)
        SWR_INIT(s->swr);
    double pts = decoded();
    rs_end = LENGTH > 0 && pts >= 0 && pts > LENGTH - XF_LEAD_S ? now_ns() : 0;
    return ((af_data * (*)(af_instance *, af_data *))0x4ad6acu)(af, data);
}
static void rs_uninit(af_instance *af) {
    lavc_resample *s = af->setup;
    if (s && s == rs_last) {
        rs_last = 0;
        if (rs_end && !NEXT_FLAG && !STOP_FLAG && now_ns() - rs_end < CARRY_STALE_NS) {
            SWR_FREE(&rs.swr);
            rs.swr = s->swr, s->swr = 0, rs.nch = af->data->nch, rs.at = now_ns();
            memcpy(rs.ctx, s->ctx, sizeof rs.ctx);
        }
    }
    ((void (*)(af_instance *))0x4ad884u)(af);
}
/* Stock's 16 taps at 0.8 of the lower rate's half take 3 dB off 18 kHz and 9 off 20 on the way from
 * 44.1 to 48 kHz. These take 0.1 off 19 and 1 off 20. */
int rs_open(af_instance *af) {
    int r = ((int (*)(af_instance *))0x4ad610u)(af);
    lavc_resample *s = af->setup;
    if (s) s->length = 32, s->cutoff = 0.9;
    af->play = rs_play, af->uninit = rs_uninit;
    return r;
}

/* Bluetooth and a USB DAC across a gapless change (docs/internals.md#usb-output-buffer). ao_alsa's
 * init (0x4389b8, the descriptor's slot 0x890b1c) keeps the PCM open when the file's rate, channels
 * and format equal what the last call asked, but it saves the negotiated rate and format as that
 * (0x4393e8, 0x43937c). The player asks Bluetooth for 48 kHz whatever the file (0x42f024) and
 * bluealsa's ioplug offers the transport's one rate (LDAC 96 kHz; 48 kHz for AAC and SBC, so those
 * matched), and it runs a USB DAC whose top rate is 48 kHz at 48 kHz for any file (0x4399cc), so at
 * any other answer every change drained or lost the buffer, closed and reopened the PCM. The same
 * request asks for what it got last time instead: the compare matches and ao_data keeps the
 * negotiated values, so the chain resamples as before. The pair moves as one, on a fresh open
 * (another DAC or transport may have come), when the request was changed, or when the request it
 * holds was taken as asked (a reopen found a new answer); another request taken as asked leaves it,
 * so a 44.1 and 48 kHz mix stays matched. Another request, a closed PCM (a stop; stock's own init
 * calls at 0x439b8c, the hw_params retry, and 0x439d44, reset's, bypass the slot) or the headphone
 * jack negotiate as stock, and a pair that changes nothing (AAC, SBC, a DAC that takes the file's
 * format) isn't even looked at. A transport gone under an open PCM (reconnect, codec change) leaves
 * the ioplug disconnected or, when it had underrun first, in XRUN with its dead FIFO, and stock's
 * play and reset only prepare it, so only a PCM still running or prepared is kept. The ioplug's
 * state op only reads (libasound 0x904d0): the plugin's pointer callback moves it, and that runs
 * from snd_pcm_status, hence stock's get_space (0x43818c) first. Every other state, and another
 * output way (the pair is that way's), negotiates as stock. ponytail: one request remembered, so a
 * queue that changes bit depth or channels reopens at each change, as AAC does; a next track later
 * than the buffer underruns, so it reopens, as stock did at every change; on a USB DAC or the jack
 * a dry PCM is caught below: at init it reopens, and by the first write ao_write moves past it; a
 * server that closed the FIFO under a PCM with nothing yet underrun stays the hole stock AAC has:
 * the first write finds it (docs/internals.md#usb-output-buffer). */
#define OUTPUT_WAY (*(volatile int *)0xb12294u)
#define ALSA_PCM (*(void *volatile *)0xb22980u)
#define AO_RATE (*(volatile int *)0xafb5e0u)
#define AO_FORMAT (*(volatile int *)0xafb5e8u)
#define PCM_STATE ((int (*)(void *))0xadcdb0u)
#define PCM_PREPARED 2 /* SND_PCM_STATE_* */
#define PCM_RUNNING 3
static int ao_asked[2], ao_got[2],
    ao_way;         /* the last request the output changed, what it got, and on which way */
static int ao_free; /* get_space's last answer, in bytes */
static int ao_playing(void) {
    ao_free = ((int (*)(void))0x43818cu)(); /* stock's get_space: snd_pcm_status brings the ioplug's
                                               state up to date */
    int state = PCM_STATE(ALSA_PCM);
    return state == PCM_RUNNING || state == PCM_PREPARED;
}
/* The old track's end at a natural change that reopens the PCM
 * (docs/internals.md#usb-output-buffer). Init's reopen mutes the DAC (0x43960c) before it drains
 * (0x438d34), and on USB closes without draining (0x438d2c), so up to the buffer (500 ms at 44.1
 * kHz, 85 ms at 192) of a track played to its end went unheard. So a change nobody pressed for
 * drains first, then stock's mute, drain (bad state, returning at once in libasound, its answer
 * unread), close and open run.
 *
 * What says nobody pressed: every file's end reaches the uninit slot (0x890b20), whose immed is 0
 * only when the loop ended it naturally (eof 1); a skip (set-nexturl, the next flag 0xb122ac) and a
 * stop (mcl-stop, the stop flag 0xb122b0) make eof 4, immed 1. A next flag up then, or a next or
 * stop flag set by a command before the drain (hci_command, and init's own look), means a press and
 * stock's mute-first order. A stop flag up at the slot closes the PCM there, so init finds nothing
 * to drain. The arm is that way's, so it can't drain across outputs. A press during the drain,
 * which stock's handler only notes, must silence: hci_command mutes the jack (0x43b774: its flag is
 * what stock's unmute reads) and drops USB, whose mute wouldn't reach the DAC. snd_pcm_drain holds
 * no lock (libasound 0x3ff44, hw 0x4f784) and plug forwards it, and a kernel DROP ends a blocked
 * DRAIN. A rise of the play flag is a press here too: set-songurl (demo's not-playing path, whose
 * mute a hardware-type word and its output way decide, 0x5c33f8) sets no other word, and the flag
 * was cleared on the way to this init (0x42da5c). ao_draining keeps the PCM open while the other
 * thread uses it: 1 draining, 2 being cut. The triple can't say: a cold natural change (Gapless
 * off, stock Shuffle, Repeat One, a track under 3 s) resets it just as a skip does. Same-format
 * gapless changes match stock's compare, so nothing is called. DSD (0xb1229c, at either end) keeps
 * its mute, which may guard an end pop. Bluetooth drains unmuted in stock's own code. A stop flag
 * with immed 0 (a stop within one loop of the natural end) stays stock's.
 *
 * The drain runs on the player's main thread, as stock's muted one did, for the same time; on USB
 * it adds what was lost, the buffer's rest.
 *
 * ponytail: a press from demo's not-playing state before the drain starts (within a UI pass of the
 * end) can't be told from the cold route's own set-songurl and hears the tail play out, up to the
 * buffer's rest; demo's press word would close that. Demo's mute on the cold route (0x5c33f8, 100
 * ms before set-songurl) is skipped by start_mute for a natural start from a local queue, and marks
 * PRESS_FILE even: then a same format with Gapless on matches stock's compare, so the PCM never
 * closes and nothing mutes, and any real reopen is drain, stock's mute, close, open, unmute, wait,
 * frames (dac_ioctl). No mark means demo may have muted: stock's timing, no wait. Only the jacks
 * have that mute, so Bluetooth and USB keep a same format with no mark. ponytail: so any
 * not-playing press on them, any time before the buffer runs dry, is taken for the cold route's own
 * set-songurl and hears the buffer's rest first; the word's odd stamp would close that.
 *
 * mcl-orderstop's close on the command thread during the drain races it as it races stock's own
 * drain. ponytail: a USB stream hung during this drain runs to the kernel's 10 s, past the
 * heartbeat's 6 ticks (0x42d9bc), and hciplayer exits; stock's 0x438798 has the same exposure. A
 * close always stays under stock's mute, and the PCM only stops unmuted once drained. */
#define DSD_FILE (*(volatile int *)0xb1229cu)
#define PREV_FORMAT                                                                                \
    (*(volatile int *)0xafb5a4u) /* stock's triple, compared at 0x438cf0, 0x4395c8, 0x43975c */
#define PREV_RATE (*(volatile int *)0xafb5a8u)
#define PREV_CHANNELS (*(volatile int *)0xafb5acu)
#define AO_CHANNELS (*(volatile int *)0xafb5e4u)
#define AO_OUTBURST (*(volatile unsigned *)0xafb5f0u)
#define AO_BUFFERSIZE (*(volatile unsigned *)0xafb5f4u) /* the ring, in bytes */
#define AO_BYTES (*(volatile unsigned *)0xb22970u)
#define PCM_DROP ((int (*)(void *))0xadc680u)
#define PCM_STATUS ((int (*)(void *, void *))0xadc2e0u)
#define DAC_HELPER                                                                                 \
    ((void (*)(int))0x43b774u) /* stock's: checks the way and the fd, clears the flag */
static volatile int ao_natural, ao_draining; /* ao_natural: the way a natural end was on, plus 1 */
static int ao_wait;   /* the reopen under way is a natural one, by ao_init's branch or a DSD end in
                         ao_uninit: dac_ioctl waits for the line */
static int dac_seek;  /* Play released the DAC before a pending seek resets the PCM */
static int ao_stayed; /* a natural change kept the PCM open: ao_write looks at every write off
                         Bluetooth; this marks a kept PCM's first */
static int ao_pcm[3]; /* what the open PCM is: reinit_audio_chain overwrites ao_data with the
                         request before init */
static int dac_word(int pressed);
/* Frames free, hw_ptr past appl_ptr making it more than the ring. Not stock's get_space, which caps
 * MQA's below it. ~0u if the status fails: ao_init takes that as dry, and reopens; ao_write
 * forwards nothing. */
static unsigned ao_avail(void *pcm) {
    char status[256] __attribute__((aligned(8)));
    if (PCM_STATUS(pcm, status) < 0) return ~0u;
    return ((unsigned (*)(void *))0xadcf00u)(status);
}
void ao_uninit(int immed) {
    dac_seek = 0;
    ao_natural = !immed && !NEXT_FLAG && !DSD_FILE ? OUTPUT_WAY + 1 : 0;
    if (ao_natural) ao_pcm[0] = AO_RATE, ao_pcm[1] = AO_CHANNELS, ao_pcm[2] = AO_FORMAT;
    ao_wait = !immed && !NEXT_FLAG && DSD_FILE;
    ((void (*)(int))0x4386bcu)(immed);
}
/* Bluetooth's cold route keeps the PCM only with this much of the ring still to play. A kept PCM
 * gets no Drain, so bluealsa's silence fill (tools/bt_silence.S) doesn't start: a first write later
 * than the ring sends no packet for the whole stall and the headset's buffer can run dry. With less
 * left, stock's reopen and its Drain run.
 *
 * ponytail: a stall starting after ao_init has no fill, as a late preload already hasn't. A failed
 * status reads as a full ring, leaving it to the ioplug's state. MQA's get_space counts 6 bytes a
 * frame (0x438304), not the ring's, so it isn't comparable and MQA reopens. */
#define BT_STAY_MS                                                                                 \
    200 /* derived, not measured: the fill's 100 ms poll twice over, under the ~440 ms a natural   \
           end leaves */
static int bt_margin(int rate) {
    if (OUTPUT_WAY != 1) return 1;
    if (*(volatile int *)0xb1209cu == 2 && *(volatile int *)0xb11fb4u == 0x18) return 0;
    return AO_BUFFERSIZE - ao_free >= (unsigned)rate * BT_STAY_MS / 1000 * AO_BYTES;
}
/* ao_data already holds the next request at entry. Keep the last negotiated USB
 * rate separately: ao_got caches a mismatched request across other opens. */
#define USB_LEAD_MS 150
static int pcm_lead(void *pcm, unsigned ms, unsigned *lead);
int ao_init(int rate, int channels, int format, int flags) {
    static int usb_rate;
    int asked[2] = { rate, format }, was_open = ALSA_PCM != 0;
    int held = OUTPUT_WAY == ao_way && rate == ao_asked[0] && format == ao_asked[1];
    if (OUTPUT_WAY && was_open && held && (rate != ao_got[0] || format != ao_got[1]) &&
        ao_playing())
        rate = ao_got[0], format = ao_got[1];
    int natural = ao_natural, reopens = 1;
    ao_natural = 0;
    ao_stayed = 0;
    if (natural == OUTPUT_WAY + 1 && was_open && !DSD_FILE) {
        int preloaded = PREV_RATE != -1;
        int told = !preloaded &&
                   (OUTPUT_WAY || dac_word(0)); /* only the jacks have demo's mute (start_mute) */
        if (told && channels == ao_pcm[1] && rate == ao_pcm[0] && format == ao_pcm[2] &&
            ao_playing() && bt_margin(rate))
            PREV_CHANNELS = channels, PREV_RATE = rate,
            PREV_FORMAT = format; /* nothing to reopen for */
        reopens = !KEEP_GAPLESS || channels != PREV_CHANNELS || rate != PREV_RATE ||
                  format != PREV_FORMAT;
        if (OUTPUT_WAY !=
            1) { /* Bluetooth's stock drains unmuted, and its plugin stops at its own underrun */
            /* Ran dry: stop_threshold and silence_size are the boundary (0x43950c, 0x439520, every
             * way), so the PCM still runs, on silence, with hw_ptr past appl_ptr, and the new
             * track's first frames would land behind it. */
            if (!reopens && ao_avail(ALSA_PCM) >= AO_BUFFERSIZE / AO_BYTES)
                reopens = 1, PREV_RATE = -1;
            ao_stayed = !reopens;
            if (reopens) {
                int was;
                __atomic_store_n(
                    &ao_draining, 1,
                    __ATOMIC_SEQ_CST); /* before the flags: hci_command sets them, then looks */
                if (!NEXT_FLAG && !STOP_FLAG)
                    ((int (*)(void *))0xadcde0u)(
                        ALSA_PCM); /* snd_pcm_drain; an error leaves it to stock's own */
                while ((was = __sync_val_compare_and_swap(&ao_draining, 1, 0)) == 2) usleep(1000);
                ao_wait = was == 1 && !NEXT_FLAG && !STOP_FLAG && (told || preloaded);
            }
        }
    }
    /* A natural end can still leave silence between tracks, even at the same rate.
     * Only a continuous PCM can carry the EQ, stereo history and resampler tail. Bluetooth's stays
     * open though it ran dry, when a preload was asked for too late to finish. */
    if (reopens || (OUTPUT_WAY == 1 && !ao_playing())) {
        last_id = 0;
        SWR_FREE(&rs.swr);
    }
    int r = ((int (*)(int, int, int, int))0x4389b8u)(rate, channels, format, flags);
    ao_wait = 0;
    int before = usb_rate;
    usb_rate = 0;
    if (r > 0 && ALSA_PCM) {
        int got[2] = { AO_RATE, AO_FORMAT };
        if (OUTPUT_WAY == 2 && !DSD_FILE && !dsd()) {
            usb_rate = got[0];
            if (was_open && before && before != usb_rate) {
                unsigned lead = 0;
                pcm_lead(ALSA_PCM, USB_LEAD_MS, &lead);
            }
        }
        if (!was_open || held || OUTPUT_WAY != ao_way || asked[0] != got[0] || asked[1] != got[1])
            ao_asked[0] = asked[0], ao_asked[1] = asked[1], ao_got[0] = got[0], ao_got[1] = got[1],
            ao_way = OUTPUT_WAY;
    }
    return r;
}
static void ao_cut(void) { /* a press during ao_init's drain, on the command thread */
    if (__sync_val_compare_and_swap(&ao_draining, 1, 2) != 1) return;
    void *pcm = ALSA_PCM; /* mcl-orderstop's close may have run */
    if (OUTPUT_WAY != 2)
        DAC_HELPER(1);
    else if (pcm)
        PCM_DROP(pcm);
    __atomic_store_n(&ao_draining, 0, __ATOMIC_SEQ_CST);
}

/* Wired start (docs/internals.md#wired-start). user_mute(0) schedules the line's release in
 * 100 ms, but the X2000 starts I2S playback only on the PCM trigger. A sleep even of 400 ms
 * still lost the attack (#402). Run the output on silence first, outside play's music clock.
 * Stock's mute flag gates each release. A gapless change keeping the PCM never releases it.
 *
 * ponytail: a rapid double Next can spend its stamp on the first init. A stamp per file would
 * also stop an unused press giving a natural reopen a gap. */
/* clang-format off */
#define DAC_OPEN_MS 400    /* new songs in #402's last build */
#define DAC_SEEK_MS 250    /* shortest sweep length with both attacks whole */
#define DAC_RELEASE_MS 130 /* resume, and the old sleep where we can't write silence */
#define DAC_PRESS_MS 5000  /* demo's mute, its sleep and a slow card's open, from the press to init's end */
/* clang-format on */
#define DAC_FD (*(volatile int *)0xb22964u)
#define DAC_MUTED (*(volatile int *)0xb12954u)
static void dac_preroll(void *pcm, unsigned ms);
static int stamp_read(const char *path) { /* demo's word in a /tmp file; 0 without one */
    int at = 0, fd = open(path, 0);       /* O_RDONLY */
    if (fd < 0) return 0;
    read(fd, &at, sizeof at);
    close(fd);
    return at;
}
/* Whether PRESS_FILE holds a fresh stamp, each used once, so a short track's natural change after
 * the press's own start doesn't wait. Stale, from the future, 0 or no file: no. Read only at these
 * sites, never per block. */
static int dac_word(int pressed) { /* odd: a press's stamp; even: start_mute's mark */
    static int seen;
    int at = stamp_read(PRESS_FILE);
    if (!at || (at & 1) != pressed || at == seen ||
        (unsigned)now_ms() - (unsigned)at >= DAC_PRESS_MS)
        return 0;
    seen = at;
    return 1;
}
/* The end of init (0x4391e0), past stock's checks of the way and the fd: the ioctl is stock's own.
 * A mark still unread is a natural start ao_init's branch didn't take (DSD at either end, no PCM
 * open, the arm dropped): demo skipped its mute and sleep for it, so this is what stands in for
 * them. dac_word answers each word once, so a mark ao_init read can't wait here too. Every natural
 * end out of DSD waits, mark or not, through ao_uninit's ao_wait; ao_init's line after stock's init
 * clears it. DSD_FILE also reads 1 at a PCM track's end into a preloaded DSD one, so that waits
 * too.
 *
 * ponytail: a start offset passes this site and dac_unmute reads only a press's, so a natural
 * start with an offset that reopens keeps the cut, as it has since start_mute. */
int dac_ioctl(int fd, unsigned request, void *arg) {
    int r = ioctl(fd, request, arg);
    if (dac_word(1) || dac_word(0) || ao_wait) dac_preroll(ALSA_PCM, DAC_OPEN_MS);
    return r;
}
/* seek (0x42b1c4), a start offset's or an mcl-seek's: demo stamps a user's, not A-B Repeat's loop.
 */
void dac_unmute(int value) {
    int wait = !OUTPUT_WAY && DAC_FD > 0 && dac_word(1);
    DAC_HELPER(value);
    if (wait) dac_preroll(ALSA_PCM, DAC_SEEK_MS);
}
/* An unpause on the headphone DAC (docs/internals.md#unpause). soc_aic.ko restarts the DMA at the
 * ring's base on PAUSE_RELEASE and the pointer jumps to the next wrap, so what the ring held past
 * the pause never played; and demo's mute(2) fades the volume and closes the line well before the
 * pause, so the music under it went unheard. The last frames written are kept here. A resume drops
 * and prepares the PCM, still muted, then writes them again from the fade's second step, by demo's
 * stamp in MUTE_FILE against the pause's own trigger time. A prepare zeroes hw_ptr, so hw_ptr
 * bounds how far back is this stream's: a seek, a reopen or an earlier unpause can't leak frames
 * in, with no hook on any of them. Only way 0's writes are kept, one memcpy per write, and no byte
 * a natural change writes differs. */
/* clang-format off */
#define PS_BYTES (1u << 21) /* touched only as far as a format's cap: 176 KB at 44.1 kHz S16, 899 KB at 192 kHz S32 */
#define PS_HOLD_MS 500      /* frames kept beyond the ring: the fade and the sleep after it, with room to spare */
#define PS_FRESH_MS 1000    /* a stamp older than this at the pause is not this pause's, so nothing goes back */
#define PS_TRIM_MS (-29)    /* the stamp to mute(2)'s second volume write: the join (docs/internals.md#unpause) */
#define PS_FADE_MS 4        /* the first frames rise from 0: the line is open, and they'd step from silence */
/* clang-format on */
#define PCM_WRITEI ((long (*)(void *, const void *, unsigned long))0xadc960u)
#define PCM_PAUSE ((int (*)(void *, int))0xadc410u)
#define PCM_PREPARE ((int (*)(void *))0xadc9f0u)
#define PCM_PAUSED 6
/* snd_pcm_status_t, 0x6c bytes (snd_pcm_status_sizeof): the library's getters read these same
 * words. */
typedef struct {
    int state, trigger_s, trigger_ns, tstamp[2];
    unsigned appl, hw;
    int rest[20];
} pcm_status;
_Static_assert(sizeof(pcm_status) == 0x6c, "snd_pcm_status_t ABI");
static char ps_ring[PS_BYTES] __attribute__((aligned(8)));
static struct {
    unsigned at, fill, cap, frame, lead;
    int rate;
} ps; /* at: the next byte's place; fill: bytes held; lead: silent frames before them */

/* Only a freshly prepared PCM. Advance by what ALSA took. A stall or failure
 * leaves recovery to stock's next write. */
static int pcm_lead(void *pcm, unsigned ms, unsigned *lead) {
    static unsigned char silence[4096] __attribute__((aligned(8)));
    unsigned frame = AO_BYTES, rate = AO_RATE, fmt = AO_FORMAT, w = (fmt >> 3 & 3) + 1;
    if (!pcm || PCM_STATE(pcm) != PCM_PREPARED || !frame || frame > sizeof silence || frame % w ||
        rate < 8000 || rate > 768000 || (fmt & ~63u) || DSD_FILE || dsd())
        return 0;
    memset(silence, 0, sizeof silence);
    if (fmt & 2) /* unsigned PCM has its midpoint's high bit set */
        for (unsigned b = fmt & 1 ? w - 1 : 0; b < sizeof silence; b += w) silence[b] = 0x80;
    unsigned step = sizeof silence / frame, total = rate * ms / 1000;
    while (*lead < total) {
        unsigned n = total - *lead;
        if (n > step) n = step;
        long r = PCM_WRITEI(pcm, silence, n);
        if (r <= 0 || (unsigned)r > n) return 0;
        *lead += (unsigned)r;
    }
    return 1;
}

/* The jacks also need time for the mute line to open if the write failed. */
static void dac_preroll(void *pcm, unsigned ms) {
    dac_seek = 0;
    ps.fill = ps.lead = 0;
    if (!pcm_lead(pcm, ms, &ps.lead)) usleep(DAC_RELEASE_MS * 1000);
}

/* ao_alsa's play (0x43b47c), its one writei. A kept PCM can still run dry while the new track's
 * first block decodes (nearly a whole buffer, 0x42f42c), and what it then writes lands behind
 * hw_ptr and is lost. The ring there is silence (silence_size), so appl_ptr moves up to a period
 * past hw_ptr first: a short gap, not a cut. The kernel limits the forward to avail, which is more
 * than asked for here. hciplayer doesn't import snd_pcm_forward. The frames kept below lead up to
 * that gap, not across it, so they go: a resume goes back no further than the new track, and with
 * the gap itself still to play it holds too little and is stock's.
 *
 * After stock's write, what the DAC took is kept, and a write anywhere else forgets it, so a PCM
 * paused on Bluetooth or USB when the way turns to 0 finds nothing to take for its own. (Not by the
 * PCM's handle: a reopen's snd_pcm_t can land on the old one's address.) A write is at most the
 * ring (get_space), and the cap is never less. */
long ao_write(void *pcm, const char *data, unsigned long frames) {
    /* A paused scrub resets after resume cleared the mute flag, bypassing dac_unmute. */
    if (dac_seek) {
        dac_seek = 0;
        if (!OUTPUT_WAY && DAC_FD > 0) dac_preroll(pcm, DAC_SEEK_MS);
    }
    /* Every write on the jacks and USB looks, not only a kept PCM's first: a stream that stalls
     * mid-song (Wi-Fi gone for 20 s) runs the PCM dry the same way, and the music that comes back
     * was written behind hw_ptr and lost until appl_ptr caught up, heard as jumps ahead. Forwarded,
     * it carries on where it stopped, after the gap. Bluetooth's plugin stops at its own underrun
     * and stock's play prepares it. One status read a write.
     *
     * ponytail: no threshold, so any underrun on the jacks or USB takes the forward: a short one
     * costs one period of silence (1378 frames, about 31 ms at 44.1 kHz) and skips nothing. */
    if (ao_stayed || OUTPUT_WAY != 1) {
        unsigned avail = ao_avail(pcm), ring = AO_BUFFERSIZE / AO_BYTES;
        ao_stayed = 0;
        if (avail > ring && avail != ~0u) {
            long (*forward)(void *, unsigned long) = dlsym(0, "snd_pcm_forward"); /* RTLD_DEFAULT */
            if (forward) forward(pcm, avail - ring + AO_OUTBURST / AO_BYTES);
            ps.fill = ps.lead = 0;
        }
    }
    long r = PCM_WRITEI(pcm, data, frames);
    if (r <= 0) return r;
    /* A track has played without using the previous resampler. Its old
     * tail must never cross that track, however short the track is. */
    if (rs.swr) SWR_FREE(&rs.swr);
    if (OUTPUT_WAY) {
        ps.fill = ps.lead = 0;
        return r;
    }
    unsigned frame = AO_BYTES, n = (unsigned)r * frame;
    if (frame != ps.frame || AO_RATE != ps.rate) {
        ps.frame = frame, ps.rate = AO_RATE, ps.at = ps.fill = 0;
        ps.cap = AO_BUFFERSIZE + (unsigned)AO_RATE * frame / 1000 * PS_HOLD_MS;
        if (ps.cap > PS_BYTES) ps.cap = PS_BYTES;
        ps.cap -= ps.cap % frame;
    }
    unsigned m = n < ps.cap - ps.at ? n : ps.cap - ps.at;
    memcpy(ps_ring + ps.at, data, m);
    memcpy(ps_ring, data + m, n - m);
    ps.at = ps.at + n >= ps.cap ? ps.at + n - ps.cap : ps.at + n;
    ps.fill = n > ps.cap - ps.fill ? ps.cap : ps.fill + n;
    return r;
}

/* Frames back from the pause to the fade's start, within what is held and this stream played. */
static unsigned ps_back(const pcm_status *st, unsigned left) {
    int at = stamp_read(MUTE_FILE);
    if (!at) return 0;
    unsigned age =
        (unsigned)st->trigger_s * 1000u + (unsigned)st->trigger_ns / 1000000u - (unsigned)at;
    int ms = (int)age + PS_TRIM_MS;
    if (age >= PS_FRESH_MS || ms <= 0)
        return 0; /* no stamp reads as 0, an age of the whole uptime */
    unsigned back = (unsigned)ms * (unsigned)ps.rate / 1000, room = ps.fill / ps.frame - left;
    if (back > st->hw) back = st->hw;
    return back < room ? back : room;
}

/* One sample times gain in place, by MPlayer's af_format bits: 1 little-endian, 2 unsigned, 4
 * float; bits 3-4 its bytes less one. */
static void ps_scale(unsigned char *p, unsigned w, int format, double gain) {
    unsigned v = 0;
    for (unsigned i = 0; i < w; ++i) v |= (unsigned)p[format & 1 ? i : w - 1 - i] << (i * 8);
    if (format & 4) {
        float f;
        memcpy(&f, &v, 4);
        f = (float)(f * gain);
        memcpy(&v, &f, 4);
    } else {
        unsigned shift = 32 - w * 8;
        v <<= shift;
        if (format & 2) v ^= 0x80000000u;
        v = (unsigned)(int)((int)v * gain);
        if (format & 2) v ^= 0x80000000u;
        v >>= shift;
    }
    for (unsigned i = 0; i < w; ++i) p[format & 1 ? i : w - 1 - i] = (unsigned char)(v >> (i * 8));
}

/* The held frames from n before the newest to the newest, into a prepared PCM: its start threshold
 * starts it, and what doesn't fit the ring waits for room, at most the back's length, on a thread
 * that has nothing else to do.
 *
 * The first PS_FADE_MS rise from silence, whatever the format; only DSD is left bit-exact. In
 * place: a second pause could only reach them again by going back as far, and then they fade again.
 */
static void ps_write(void *pcm, unsigned n) {
    unsigned frame = ps.frame;
    if (!frame) return;
    unsigned left = n * frame, at = ps.at >= left ? ps.at - left : ps.at + ps.cap - left;
    if (!dsd()) {
        unsigned fade = (unsigned)ps.rate / 1000 * PS_FADE_MS, w = (AO_FORMAT >> 3 & 3) + 1;
        if (fade > n) fade = n;
        for (unsigned i = 0, p = at; i < fade;
             ++i, p = p + frame >= ps.cap ? p + frame - ps.cap : p + frame)
            for (unsigned b = 0; b + w <= frame; b += w)
                ps_scale((unsigned char *)ps_ring + p + b, w, AO_FORMAT, (double)i / fade);
    }
    while (left) {
        unsigned m = left < ps.cap - at ? left : ps.cap - at;
        long r = PCM_WRITEI(pcm, ps_ring + at, m / frame);
        if (r == -4) continue; /* EINTR, as stock's play loop */
        if (r <= 0) {
            ps.fill = 0; /* a partial replay no longer ends at ps.at */
            return;
        }
        at = at + (unsigned)r * frame >= ps.cap ? 0 : at + (unsigned)r * frame;
        left -= (unsigned)r * frame;
    }
}

/* Resume (0x43884c) calls snd_pcm_pause(pcm, 0) before its unmute (0x4389a8): that one goes first
 * now, and with the flag clear, stock's check after the call (0x438874) passes it over. On way 0
 * the PCM is dropped and prepared under the mute, then silence precedes the replay. A pending
 * seek resets next, so leave the silence to ao_write and replay nothing.
 * Anything but a paused PCM whose ring is all held (a pause that failed, Bluetooth, USB; hw_ptr
 * past appl_ptr reads as more than is held) is stock's. */
int dac_resume(void *pcm) {
    pcm_status st;
    int redo = 0, seek = SEEK_PENDING;
    unsigned n = 0;
    if (!OUTPUT_WAY && pcm && PCM_STATUS(pcm, &st) >= 0 && st.state == PCM_PAUSED) {
        unsigned left = st.appl - st.hw;
        if (seek)
            redo = 1;
        else if (ps.frame && ps.frame == AO_BYTES && ps.rate == AO_RATE) {
            unsigned held = ps.fill / ps.frame;
            /* Paused inside the lead. Only the music needs replaying, from its first frame. */
            if (st.hw < ps.lead && st.appl == ps.lead + held) left = held;
            if (left <= held) {
                n = left + ps_back(&st, left);
                redo = 1;
            }
        }
    }
    if (redo && (PCM_DROP(pcm) < 0 || PCM_PREPARE(pcm) < 0)) redo = 0;
    if (DAC_MUTED == 1) {
        DAC_HELPER(0);
        if (!OUTPUT_WAY && DAC_FD > 0) {
            if (!redo)
                usleep(DAC_RELEASE_MS * 1000);
            else if (seek)
                dac_seek = 1;
            else
                dac_preroll(pcm, DAC_RELEASE_MS);
        }
    }
    if (!redo) return PCM_PAUSE(pcm, 0);
    ps.fill = n * ps.frame;
    if (n) ps_write(pcm, n);
    return 0;
}
#endif

/* Exact VBR MP3 seeking (docs/internals.md#large-mp3s). A Xing header in the first frame h (n
 * bytes) gives the track length and a 100-point table of how far into the file each 1% of it
 * starts. For second t, *frac gets that place as a fraction of the file after the frame, read off
 * the table and interpolated between its points (t within 0..length); 0 without a VBR header that
 * has both. */
int mp3_toc(const unsigned char *h, unsigned n, double t, double *frac, double *length) {
    static const int rates[3] = { 44100, 48000, 32000 };
    if (n < 4 || !__builtin_isfinite(t)) return 0;
    unsigned head = (unsigned)h[0] << 24 | h[1] << 16 | h[2] << 8 | h[3];
    unsigned version = head >> 19 & 3, rate = head >> 10 & 3, mono = (head >> 6 & 3) == 3;
    if (head >> 21 != 0x7ff || version == 1 || (head >> 17 & 3) != 1 || rate == 3) return 0;
    unsigned at = 4 + (version == 3 ? (mono ? 17 : 32) : (mono ? 9 : 17));
    /* A CRC frame: LAME keeps the header at the same place, other encoders put it past the CRC's
     * two bytes. Both, as mp3_gapless.c's mp3_tag takes them. */
    if (!(head & 0x10000) && n >= at + 4 && memcmp(h + at, "Xing", 4)) at += 2;
    if (n < at + 8 + 4 + 4 + 100 || memcmp(h + at, "Xing", 4))
        return 0; /* "Info": CBR, already exact */
    const unsigned char *p = h + at + 4;
    unsigned flags = p[3];
    if ((flags & 5) != 5) return 0;
    p += 4;
    unsigned frames = (unsigned)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3];
    p += 4 + (flags & 2 ? 4 : 0);
    if (!frames) return 0;
    *length = frames * (version == 3 ? 1152.0 : 576.0) /
              (rates[rate] >> (version == 3   ? 0
                               : version == 2 ? 1
                                              : 2));
    if (t < 0) t = 0;
    if (t > *length) t = *length;
    double pct = t * 100 / *length;
    int i = pct >= 100 ? 99 : (int)pct;
    double a = p[i], b = i < 99 ? p[i + 1] : 256;
    *frac = (a + (b - a) * (pct - i)) / 256;
    return 1;
}

/* An ID3v2 TXXX frame's body f (n bytes) as "description\0value" in out (cap bytes, ASCII; other
 * characters become '?'). Latin-1, UTF-8 and UTF-16 with or without a BOM. Returns the characters
 * written, the description's NUL included. */
unsigned id3_txxx(const unsigned char *f, unsigned n, char *out, unsigned cap) {
    if (!n || f[0] > 3 || !cap) return 0;
    unsigned w = f[0] == 1 || f[0] == 2 ? 2 : 1, be = f[0] == 2, k = 0;
    for (unsigned i = 1; i + w <= n && k + 1 < cap; i += w) {
        unsigned c = w == 1 ? f[i]
                     : be   ? (unsigned)f[i] << 8 | f[i + 1]
                            : (unsigned)f[i + 1] << 8 | f[i];
        if (c == 0xfeff) continue;
        if (c == 0xfffe) {
            be = !be;
            continue;
        } /* a BOM the other way round */
        out[k++] = c < 0x80 ? (char)c : '?';
    }
    out[k] = 0;
    return k;
}

#ifndef PEQ_HOST
/* MP3 ReplayGain (docs/internals.md#mp3-replaygain). demux_audio_open hands the stream, just past a
 * leading ID3v2 header, to the vendor's frame walker (0x48f260), which stops after 2 KB of frames,
 * reads ID3v2.4's syncsafe sizes as plain ones and keeps a UTF-8 frame's encoding byte in its
 * description, so cover art, a long frame or a UTF-8 TXXX (most 2.4 taggers) hides the gains. This
 * runs it, then walks the whole tag again through the stream's fd, as mp3_seek reads, puts each
 * TXXX into a dictionary and gives it to stock's ff_replaygain_export, as the walker does. That
 * stores the gains only when it finds one, for the replaygain filter's next setup. */
#define STOCK_ID3 ((void (*)(void *, int))0x48f260u)
#define AV_DICT_SET ((int (*)(void **, const char *, const char *, int))0x6eba94u)
#define AV_DICT_FREE ((void (*)(void **))0x6ebf4cu)
#define RG_EXPORT ((int (*)(void *, void *))0x539ab4u)
#define AT(p, o, type) (*(type *)((char *)(p) + (o)))
unsigned id3_int(const unsigned char *p, int syncsafe) {
    return syncsafe ? (p[0] & 127u) << 21 | (p[1] & 127u) << 14 | (p[2] & 127u) << 7 | (p[3] & 127u)
                    : (unsigned)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3];
}
void id3_gain(void *s, int size) {
    long long at =
        AT(s, 0x30, long long) + AT(s, 0x28, int) - AT(s, 0x2c, int) - 10; /* stream_tell */
    STOCK_ID3(s, size);
    int fd = AT(s, 0x14, int);
    long long back = lseek64(fd, 0, 1);
    unsigned char h[10], f[256];
    char t[256];
    void *dict = 0;
    if (back >= 0 && lseek64(fd, at, 0) == at && read(fd, h, 10) == 10 && !memcmp(h, "ID3", 3) &&
        (h[3] == 3 || h[3] == 4)) {
        int v4 = h[3] == 4;
        long long end = at + 10 + id3_int(h + 6, 1);
        at += 10;
        if (h[5] & 0x40 && read(fd, h, 4) == 4)
            at += v4 ? id3_int(h, 1) : 4 + id3_int(h, 0); /* extended header */
        while (at + 10 <= end && lseek64(fd, at, 0) == at && read(fd, h, 10) == 10 && h[0]) {
            unsigned n = id3_int(h + 4, v4), k, key;
            if (!memcmp(h, "TXXX", 4) && n <= sizeof f && read(fd, f, n) == (int)n &&
                (k = id3_txxx(f, n, t, sizeof t)) &&
                k > (key = strlen(t)) + 1) /* t is written, then read */
                AV_DICT_SET(&dict, t, t + key + 1, 0);
            at += 10LL + n; /* 32-bit, 0xfffffff6 + 10 = 0: the same frame for ever */
            /* ponytail: stock's own walker (runs first, 2 KB of frames) still hangs on such a
             * frame; only a hand-made file has one */
        }
        RG_EXPORT(0, dict);
        AV_DICT_FREE(&dict);
    }
    if (back >= 0) lseek64(fd, back, 0);
}

/* demux_audio_open's FLAC comment block (tools/peq.py FLAC_COMMENTS): how many of the comments it
 * gives lie whole between p and end. Stock copies that many to the stack, each by its own length.
 */
static unsigned flac_u32(const unsigned char *p) {
    return p[0] | p[1] << 8 | p[2] << 16 | (unsigned)p[3] << 24;
}
unsigned flac_comments(const unsigned char *p, const unsigned char *end) {
    unsigned n, count, k;
    if (end - p < 8 || (n = flac_u32(p)) > (unsigned)(end - p) - 8)
        return 0; /* the maker, the count */
    count = flac_u32(p + 4 + n);
    p += 8 + n;
    for (k = 0; k < count; k++, p += 4 + n)
        if (end - p < 4 || (n = flac_u32(p)) > (unsigned)(end - p) - 4) break;
    return k;
}

/* demux_audio_seek (0x48dd5c, the audio demuxer's seek slot). For an MP3 (priv->frmt 1, priv at
 * demuxer+0xc70) without hr_mp3_seek, stock lands at movi_start + seconds * average bytes per
 * second and sets priv->next_pts (a double at +8) from that place. With a Xing table this seeks to
 * the table's place for the second instead, as a fraction of movi_start..movi_end (stock's
 * SEEK_ABSOLUTE | SEEK_FACTOR), then sets next_pts to the second itself. Each seek reads the
 * first frame through the stream's fd (stream_t +0x14) and puts its offset back, since stock's
 * stream_seek may reuse its buffer without seeking. STOCK_SEEK is SEEK_SLOT's pinned stock value
 * in tools/peq.py. */
#define STOCK_SEEK ((void (*)(void *, float, float, int))0x48dd5cu)
#define HR_MP3_SEEK (*(volatile int *)0xb26698u)
void mp3_gapless_seek(void *demuxer, int at_start);
void mp3_seek(void *demuxer, float rel, float delay, int flags) {
    unsigned char h[192];
    void *priv = AT(demuxer, 0xc70, void *), *s = AT(demuxer, 0x20, void *);
    long long movi_start = AT(demuxer, 0x10, long long), movi_end = AT(demuxer, 0x18, long long);
    double frac, length;
    if (priv && AT(priv, 0, int) == 1 && !HR_MP3_SEEK && !(flags & 2) && s &&
        movi_end > movi_start) {
        int fd = AT(s, 0x14, int), got = 0;
        long long back = lseek64(fd, 0, 1);
        if (back >= 0) {
            if (lseek64(fd, movi_start, 0) == movi_start) got = read(fd, h, sizeof h);
            lseek64(fd, back, 0);
        }
        double t = flags & 1 ? rel : AT(priv, 8, double) + rel;
        if (t < 0) t = 0;
        if (got > 0 && mp3_toc(h, (unsigned)got, t, &frac, &length)) {
            if (t > length) t = length;
            STOCK_SEEK(demuxer, (float)frac, delay, 3);
            AT(priv, 8, double) = t;
            mp3_gapless_seek(demuxer, t <= 0);
            return;
        }
    }
    STOCK_SEEK(demuxer, rel, delay, flags);
    if (priv && AT(priv, 0, int) == 1) mp3_gapless_seek(demuxer, AT(priv, 8, double) <= 0);
}

/* The eof stock forces once the whole-second position passes the header's length by more than a
 * second (0x42331c).
 *
 * Only an MP3's Xing or Info frame count is trusted: past it, libmad finding false syncs in
 * whatever follows the audio (a big APE tag's cover, junk) is noise, up to full scale, about 0.6 s
 * per MB. But a stale count, or files joined with cat, has real audio there, so it stores only if
 * frames_follow finds no chain of frames. Every other length (WMA's preroll, a VBR MP3 with no
 * header, a FLAC's understated STREAMINFO) is only an estimate and cut real audio. Whole seconds
 * and no doubles: the main loop's registers are live here (forced_eof saves them), and it's only
 * past the length, so one read per pass of a track that's over. docs/internals.md#forced-eof.
 *
 * ponytail: the real ceiling is noise. A no-header MP3 followed by junk still plays it, to full
 * scale, as stock: only a header says where the audio ends. Elapsed runs ahead of the total
 * meanwhile. A count over 27 hours isn't trusted.
 *
 * A joined file's own big tag, or a sample rate change, past the count + 1 s ends it there, as
 * stock. Junk after a joined file can end it a little early: the chain is read ahead of what's
 * playing. */
#define AUDIO_DEMUXER 0x8a1230u
/* Two frames in a row at the cursor, the second's header where the first's length says and both of
 * the first frame's kind: an MP3's longest frame is 1441 bytes, so one starts in the first 1441.
 * False syncs don't chain. With under a buffer left, it's the file's end: a tag's or the last
 * frames, and what's left is too little to be noise. */
static int frames_follow(int fd, unsigned head, unsigned hz) {
    static unsigned char b[4096];
    int got = read(fd, b, sizeof b), one = head >> 19 & 3;
    if (got < (int)sizeof b) return 1;
    for (int i = 0; i < 1441; i++) {
        int at = i, n = 0;
        for (; n < 2; n++) {
            unsigned w = (unsigned)b[at] << 24 | b[at + 1] << 16 | b[at + 2] << 8 | b[at + 3],
                     br = w >> 12 & 15;
            if ((w ^ head) & 0xfffe0c00u || !br || br == 15) break;
            at += mp3_frame_bytes(one, br, hz, w >> 9 & 1);
        }
        if (n == 2) return 1;
    }
    return 0;
}
int forced_eof_c(char *mp, int pos) {
    unsigned char h[64];
    if (DSD_FILE == 1)
        return 1; /* stock's 0x42332c mutes it from length - 1, and this store is what ends that */
    void *d = AT(mp, 0x28, void *), *priv = d ? AT(d, 0xc70, void *) : 0,
         *s = d ? AT(d, 0x20, void *) : 0;
    if (!s || AT(d, 0, unsigned) != AUDIO_DEMUXER || !priv || AT(priv, 0, int) != 1) return 0;
    int fd = AT(s, 0x14, int), got = 0;
    long long at = AT(d, 0x10, long long), back = lseek64(fd, 0, 1);
    if (back < 0) return 0;
    if (lseek64(fd, at, 0) == at) got = read(fd, h, sizeof h);
    lseek64(fd, back, 0);
    if (got < 4 + 2 + 32 + 12) return 0;
    unsigned head = (unsigned)h[0] << 24 | h[1] << 16 | h[2] << 8 | h[3];
    unsigned version = head >> 19 & 3, rate = head >> 10 & 3, mono = (head >> 6 & 3) == 3;
    if (head >> 21 != 0x7ff || version == 1 || (head >> 17 & 3) != 1 || rate == 3) return 0;
    unsigned side = 4 + (version == 3 ? (mono ? 17 : 32) : (mono ? 9 : 17));
    for (unsigned crc = 0; crc <= 2;
         crc += 2) { /* LAME keeps the fixed offset on a CRC frame, too */
        const unsigned char *x = h + side + crc;
        if (memcmp(x, "Xing", 4) && memcmp(x, "Info", 4)) continue;
        if (!(x[7] & 1)) return 0;
        unsigned frames = (unsigned)x[8] << 24 | x[9] << 16 | x[10] << 8 | x[11],
                 spf = version == 3 ? 1152 : 576;
        if (!frames || frames > 0xffffffffu / spf) return 0;
        unsigned hz = mp3_rates[rate] >> (version == 3 ? 0 : version == 2 ? 1 : 2);
        if (pos <= (int)(frames * spf / hz) + 1) return 0;
        int follow = frames_follow(fd, head, hz);
        lseek64(fd, back, 0);
        return !follow;
    }
    return 0;
}
/* From 0x42331c, $a0 mpctx, $s0 position: stock's store if that says so; every register else as it
 * was. */
/* clang-format off */
__asm__(".set push\n.set noreorder\n.set noat\n.globl forced_eof\nforced_eof:\naddiu $sp, $sp, -88\n"
        "sw $ra, 84($sp)\nsw $v0, 16($sp)\nsw $v1, 20($sp)\nsw $a0, 24($sp)\nsw $a2, 28($sp)\nsw $a3, 32($sp)\n"
        "sw $t0, 36($sp)\nsw $t1, 40($sp)\nsw $t2, 44($sp)\nsw $t3, 48($sp)\nsw $t4, 52($sp)\nsw $t5, 56($sp)\n"
        "sw $t6, 60($sp)\nsw $t7, 64($sp)\nsw $t8, 68($sp)\nsw $t9, 72($sp)\nsw $a1, 76($sp)\n"
        "jal forced_eof_c\nmove $a1, $s0\nlw $a0, 24($sp)\nli $a1, 1\n"
        "beqz $v0, 1f\nnop\nsw $a1, 0x14($a0)\n1:\n"
        "lw $ra, 84($sp)\nlw $v0, 16($sp)\nlw $v1, 20($sp)\nlw $a2, 28($sp)\nlw $a3, 32($sp)\n"
        "lw $t0, 36($sp)\nlw $t1, 40($sp)\nlw $t2, 44($sp)\nlw $t3, 48($sp)\nlw $t4, 52($sp)\nlw $t5, 56($sp)\n"
        "lw $t6, 60($sp)\nlw $t7, 64($sp)\nlw $t8, 68($sp)\nlw $t9, 72($sp)\nlw $a1, 76($sp)\n"
        "jr $ra\naddiu $sp, $sp, 88\n.set pop\n");
/* clang-format on */
#endif

/* Stopped, the main thread's idle loop (0x42d9f4) polled the play flag (PLAY_FLAG) with
 * usleep(10000), and paused, MPlayer's loop (0x430028) checked for a command and slept
 * usec_sleep(20000): 100 or 50 wakeups a second, more than everything else on a dark, idle Q2
 * together. IDLE_WAIT and PAUSE_WAIT make both sleeps futex waits: the stopped loop's on the flag,
 * the paused loop's on cmd_gen. Every command reaches the player through the command thread's
 * handler (0x42be80), which CMD_DONE wraps: when the handler changed the flag (set-songurl,
 * set-nexturl) it wakes the stopped loop, and when it changed anything the paused loop reacts to
 * (cmd_words, and the MPlayer context's state, which mcl-play and mcl-pause set) it moves cmd_gen
 * and wakes that. demo's status queries, several a second, change none and wake nothing. A cmd_gen
 * that moved since the last wait (a command handled while the loop checked) returns at once. Both
 * loops still run their bodies after a wait, so the command thread's heartbeat (0xb122a8) is set
 * again within WAIT_S: that thread clears it each second and exits hciplayer after 6 checks find it
 * clear (0x42d9bc). docs/internals.md#battery. ponytail: anything else the loops watch waits for
 * WAIT_S. */
#ifndef PEQ_HOST
#define PLAY_FLAG 0xb12274u
#define MPCTX_STATE 4 /* mpctx's word: 1 playing (the pause loop returns), 2 paused */
#define WAIT_S 1
_Static_assert(WAIT_S <= 2, "stock watchdog: exit after 6 s without 0xb122a8");
extern int hci_futex(volatile int *addr, int op, int value, const void *timeout);
__asm__(".globl hci_futex\nhci_futex:\nli $v0, 4238\nsyscall\njr $ra\nnop\n");
static const long wait_s[2] = { WAIT_S, 0 };
int hci_idle_wait(unsigned us) {
    hci_futex((volatile int *)PLAY_FLAG, 128, 0, wait_s); /* FUTEX_WAIT_PRIVATE while 0 */
    return 0;
}
static volatile int cmd_gen;
static int cmd_seen;
int hci_pause_wait(unsigned us) {
    int g = __atomic_load_n(&cmd_gen, __ATOMIC_ACQUIRE);
    if (g == cmd_seen) {
        hci_futex(&cmd_gen, 128, g, wait_s); /* FUTEX_WAIT_PRIVATE while unchanged */
        g = cmd_gen;
    }
    cmd_seen = g;
    return 0;
}
/* What the two loops read that a command sets: the play flag (first: hci_command wakes the stopped
 * loop on it), the next and stop flags; then the context's state. The context (MPCTX) is always the
 * static 0xafb278. */
static const unsigned cmd_words[] = { PLAY_FLAG, (unsigned)&NEXT_FLAG, (unsigned)&STOP_FLAG };
#define CMD_WORDS (sizeof cmd_words / sizeof *cmd_words)
static void cmd_state(int *v) {
    for (unsigned i = 0; i < CMD_WORDS; ++i) v[i] = *(volatile int *)cmd_words[i];
    v[CMD_WORDS] = *(volatile int *)((char *)MPCTX + MPCTX_STATE);
}
void hci_command(void *buf) {
    int before[CMD_WORDS + 1], after[CMD_WORDS + 1], changed = 0;
    cmd_state(before);
    ((void (*)(void *))0x42be80u)(buf);
    cmd_state(after);
    for (unsigned i = 0; i < CMD_WORDS + 1; ++i) changed |= before[i] != after[i];
    if (!changed) return;
    if (after[1] == 1 || after[2] == 1)
        ao_natural = 0; /* a skip or stop before init: not natural (ao_uninit) */
    if (after[1] == 1 || after[2] == 1 || (!before[0] && after[0])) ao_cut();
    /* A Pause undone before the main thread reached it, a double tap or both inside dac_resume's
     * write: no PCM pause, so no resume will release demo's mute(2). hciplayer's own mute sets the
     * flag first, so a flag still clear says so; if the main thread is just getting there, it mutes
     * after this and its resume releases as ever. A DAC not muted takes this as a no-op:
     * user_mute(0) sets the volume it has. */
    if (before[CMD_WORDS] == 2 && after[CMD_WORDS] == 1 && !DAC_MUTED) DAC_HELPER(0);
    __atomic_add_fetch(&cmd_gen, 1, __ATOMIC_SEQ_CST);
    hci_futex(&cmd_gen, 129, 1, 0); /* FUTEX_WAKE_PRIVATE */
    if (before[0] != after[0]) hci_futex((volatile int *)PLAY_FLAG, 129, 1, 0);
}

/* After an HTTP seek the next read can wait ten seconds, longer than the command
 * thread gives the player (six missed heartbeats). Keep the read and retry limits.
 * Only the main thread can report progress, never a preload. Stop or Next abandons
 * the old stream. A second seek still needs it, so leave that one to the decoder.
 * This covers the socket reads only. Connection setup can still block. */
static int stream_stopping(void) {
    return (NEXT_FLAG || STOP_FLAG) && hci_id(4222) == hci_id(4020);
}
static int stream_ready(unsigned fd, unsigned *fds, int seconds) {
    while (seconds-- > 0 && !stream_stopping()) {
        long slice[2] = { 1, 0 };
        fds[fd / 32] = 1u << (fd % 32); /* select clears the single socket on timeout */
        int ret = select(fd + 1, fds, 0, 0, slice);
        /* Even a run of short reads can keep the decoder here for six seconds.
         * Stock's heartbeat takes its own lock. gettid == getpid on the main thread. */
        if (ret >= 0 && hci_id(4222) == hci_id(4020)) ((int (*)(void))0x42b688u)();
        if (ret) return ret;
    }
    return 0;
}
int hci_stream_wait(int n, unsigned *fds, void *w, void *e, long *timeout) {
    if (n < 1 || n > 1024) return select(n, fds, w, e, timeout);
    return stream_ready(n - 1, fds, timeout[0]);
}
/* The response header, including on a retry, uses recv with a six-second timeout. */
int hci_stream_header(int fd, void *buf, unsigned count, int flags) {
    unsigned fds[32] = { 0 };
    if ((unsigned)fd < 1024 && stream_ready(fd, fds, 6) <= 0) return -1;
    return recv(fd, buf, count, flags);
}
/* A short read normally reconnects. Keep stock's stop_play check on every try. */
int hci_stream_end(int type) {
    return *(volatile int *)(MPCTX + 0x14) || (type == 2 && stream_stopping());
}

/* The DSD readers' calls (tools/peq.py DSD_LENGTHS). The converter asserts on an empty packet and
 * on one that isn't whole samples of every channel: a file cut short, and a DFF of 3, 5, 6 or 7
 * channels, whose packets are 4096 bytes. Null is the end of the file to all three callers. */
void *dsd_convert(void *state, const unsigned char *in, const void *from, unsigned size, void *out,
                  unsigned *len) {
    unsigned channels = in ? in[5] : 0;
    if (!from || !channels || channels > 8 || (channels & (channels - 1))) return 0;
    size &= -channels;
    if (!size) return 0;
    return ((void *(*)(void *, const unsigned char *, const void *, unsigned, void *,
                       unsigned *))0x4668c4u)(state, in, from, size, out, len);
}
/* The DFF check goes from chunk to chunk by their sizes, and one under 0 led it back to where it
 * had been, for ever. 0 is a bad file. */
int dff_skip(void *demuxer, long long to) {
    const char *s = AT(demuxer, 0x20, const char *);
    long long now =
        AT(s, 0x30, long long) - AT(s, 0x2c, unsigned) + AT(s, 0x28, unsigned); /* stream_tell */
    return to >= now && ((int (*)(void *, long long))0x4642f0u)(demuxer, to);
}
/* libavformat's reader gets what that check refuses, and steps by the same sizes, inside a chunk by
 * that one's: none is more than what's left of the file. */
unsigned long long iff_size(void *io) {
    unsigned long long n = ((unsigned long long (*)(void *))0x4e403cu)(io);       /* avio_rb64 */
    long long size = ((long long (*)(void *))0x4dfcdcu)(io);                      /* avio_size */
    long long pos = ((long long (*)(void *, long long, int))0x4df8ccu)(io, 0, 1); /* avio_tell */
    if (pos < 0) return 0;
    if (size < 0) /* unknown length: the next position must still fit */
        return n <= (unsigned long long)(0x7fffffffffffffffLL - pos) ? n : 0;
    if (pos >= size) return 0;
    unsigned long long left = (unsigned long long)(size - pos);
    return n < left ? n : left;
}

/* A bad DSD file: the DSF and DFF checks (0x47ca34, 0x47a69c), past their magic, and the SACD ISO
 * check (0x478934) store the global stop, code 2, and the probe loop (0x4864e4) stops on it. On
 * the preload thread (0x42b930) that stops the song still playing, about 5 s before its end. There
 * the checks now store nothing; the loop still stops, as it reads the flag through $18, which
 * probe_stop or stop_base (below) points at a word of our own. Called by the forced path, a
 * check returns to more probing, which reaches the loop. Saving and restoring the flag around the
 * thread's open would lose a real stop landing in it, and the main thread and the FLAC check
 * (flac_sync.c) could read it between. docs/internals.md#a-bad-file-next.
 *
 * ponytail: stores deep in the decoders (0x4ef96c, 0x5096c0, 0x5308d4, 0x5b75b0) aren't covered; a
 * preload thread's decode of a next file reaching one still stops the song. */
#define PROBE_LOOP_RA                                                                              \
    0x486554u /* after the unsafe pass's jalr; the forced path comes back elsewhere */
__asm__(".globl hci_id\nhci_id:\nmove $v0, $a0\nsyscall\njr $ra\nnop\n");
/* The stop flag's low half: the probe loop reads it through $18 (lw $2, 0x22b0($18)). */
#define STOP_LOW ((unsigned)&STOP_FLAG & 0xffff)
static const int probe_stopped = 1;
void *probe_stop_c(unsigned ra) {
    if (hci_id(4222) != hci_id(4020)) /* gettid != getpid: not the main thread */
        return ra == PROBE_LOOP_RA ? (char *)&probe_stopped - STOP_LOW : 0;
    *(volatile int *)0xb122b4u = 2;
    STOP_FLAG = 1;
    return 0;
}
/* clang-format off */
__asm__(".set push\n.set noreorder\n"
        ".globl probe_stop_iso\nprobe_stop_iso:\nlw $s1, 0x3c($sp)\naddiu $sp, $sp, 0x60\n"
        "probe_stop:\naddiu $sp, $sp, -24\nsw $ra, 20($sp)\nmove $a0, $ra\njal probe_stop_c\nnop\n"
        "lw $ra, 20($sp)\nbeqz $v0, 1f\naddiu $sp, $sp, 24\nmove $s2, $v0\n"
        "1:\njr $ra\nmove $v0, $zero\n.set pop\n");
/* clang-format on */

/* The same store in the checks' other shapes. A SACD ISO's TOC with no tracks (0x47904c), an AAC
 * scan that found no frame (0x480d3c) and an ASF with no streams (0x48326c, in its open, after its
 * check took the file) each store the stop and return. stop_base gives a store's base: stock's on
 * the main thread, on any other a word of our own, with the saved $18 of the frame the probe loop's
 * call made pointed at probe_stopped so the loop still gives up.
 *
 * The DSF and DFF checks store it mid-function, then seek the stream back and return 0: each at a
 * bad header or an unsupported rate (0x47cb6c, 0x47b47c) and at DSD512 with 0xb122a4 clear
 * (0x47d32c, 0x47b7c8). Branches enter past the first lui with it in their delay slot, so
 * STOP_STORE takes the place of the first store, `sw $3, 0x22b4($2)`, whose delay slot is the
 * second lui: it stores the 2 at stop_base's base and returns the base for stock's store of the 1.
 * It keeps $a2, which each site loads before the store and reads after.
 *
 * The ISO's fill (0x46c674, no track data after its retries) has no loop to stop if the thread's
 * first read of the image lands there. 0x42a4dc is exit_sighandler, the process's own crash: left.
 */
#define PROBE_OPEN_RA 0x4865a0u
static int stop_sink[2];
char *stop_base(unsigned ra, void **saved18) {
    if (hci_id(4222) == hci_id(4020)) return (char *)0xb10000u;
    if (ra == PROBE_LOOP_RA || ra == PROBE_OPEN_RA) *saved18 = (char *)&probe_stopped - STOP_LOW;
    return (char *)stop_sink - STOP_LOW;
}
/* ra, s2: the slots of the return address and $18 the probe loop's call saved, from this function's
 * $sp. */
/* clang-format off */
#define STOP_SITE(name, ra, s2) \
    ".globl " name "\n" name ":\naddiu $sp, $sp, -24\nsw $ra, 20($sp)\nlw $a0, " #ra " + 24($sp)\n" \
    "addiu $a1, $sp, " #s2 " + 24\njal stop_base\nnop\nlw $ra, 20($sp)\naddiu $sp, $sp, 24\njr $ra\nli $v1, 2\n"
#define STOP_STORE(name, ra, s2) \
    ".globl " name "\n" name ":\naddiu $sp, $sp, -24\nsw $ra, 20($sp)\nsw $a2, 16($sp)\nlw $a0, " #ra " + 24($sp)\n" \
    "addiu $a1, $sp, " #s2 " + 24\njal stop_base\nnop\nli $v1, 2\nsw $v1, %lo(0xb122b4)($v0)\nlw $a2, 16($sp)\n" \
    "lw $ra, 20($sp)\njr $ra\naddiu $sp, $sp, 24\n"
__asm__(".set push\n.set noreorder\n"
        STOP_SITE("stop_iso", 0x5c, 0x40)
        STOP_SITE("stop_aac", 0x78 + 0x6c, 0x78 + 0x50)
        STOP_SITE("stop_asf", 0xb0 + 0x2c, 0xb0 + 0x28)
        STOP_STORE("stop_dsf", 0xac, 0x90)
        STOP_STORE("stop_dff", 0xc4, 0xa8)
        /* From 0x46c674 by j, $v1 2, epilogue done but for the $sp in the jr's delay slot. */
        ".globl stop_fill\nstop_fill:\nli $v0, 4222\nsyscall\nmove $t0, $v0\nli $v0, 4020\nsyscall\nbne $v0, $t0, 1f\nnop\n"
        "lui $v0, %hi(0xb122b4)\nli $t0, 2\nsw $t0, %lo(0xb122b4)($v0)\nli $t0, 1\nsw $t0, %lo(0xb122b0)($v0)\n"
        "1:\nmove $v0, $zero\njr $ra\naddiu $sp, $sp, 0x50\n.set pop\n");
/* clang-format on */

/* The SACD reader's open of an image (tools/peq.py SACD_OPEN): the library's handle, or null when
 * it has no tracks to play. Each area's contents pointer is at +0x68 + index * 0x37f0, with the
 * area count at +0x58. Byte 0x45 holds the track count. The reader plays the stereo area (its
 * number at +0x50), or the multichannel one (+0x54) of a disc without, and takes the count from the
 * first.
 */
#define SACD_TRACKS 32 /* what the reader's tables hold */
void *iso_open(void *demuxer, int parent) {
    char *h = ((char *(*)(void *, int))0x46a500u)(demuxer, parent);
    if (!h) return 0;
    int i = AT(h, 0x50, int), tracks = 0;
    if (i < 0) i = AT(h, 0x54, int);
    if (i >= 0 && i < 2 && i < AT(h, 0x58, int)) {
        unsigned char *first = AT(h, 0x68, unsigned char *),
                      *area = AT(h, 0x68 + i * 0x37f0, unsigned char *);
        if (first && area) {
            tracks = first[0x45] < area[0x45] ? first[0x45] : area[0x45];
            if (tracks > SACD_TRACKS) tracks = SACD_TRACKS;
            first[0x45] = area[0x45] = (unsigned char)tracks;
        }
    }
    if (tracks) return h;
    ((void (*)(void *))0x46a380u)(h); /* the library's close */
    return 0;
}

/* demo learns of a track's end only from the newest player-status it reads (0x5be838, 0x5be038):
 * one value, cleared by a read of exit and overwritten by any later reply. An exit moves it on at
 * its next UI pass (0xa55c6d, mclAutoChange). So a second exit within a pass of the first, from a
 * next file that ends as it starts, is lost; hciplayer then idles answering ready, demo keeps
 * asking, and with no length to pass the queue sits on that file until a key. exit_hold sends an
 * exit no sooner than EXIT_HOLD_MS after the last: requests are answered on the command thread, so
 * nothing queues behind this one. A UI pass runs up to 222 ms with the screen dark, so a track of
 * EXIT_HOLD_MS or more never waits. docs/internals.md#a-bad-file-next.
 *
 * ponytail: a shorter track's end is late by the rest of EXIT_HOLD_MS, with the ring still playing
 * out. */
#define EXIT_HOLD_MS 300
extern int hci_call(int number, long a, void *b);
/* clang-format off */
__asm__(".globl hci_call\nhci_call:\nmove $v0, $a0\nmove $a0, $a1\nmove $a1, $a2\nsyscall\njr $ra\nnop\n");
/* clang-format on */
void exit_hold_c(void) {
    static long long last;
    long t[2], w[2];
    hci_call(4263, 1, t); /* clock_gettime, CLOCK_MONOTONIC */
    long long now = t[0] * 1000ll + t[1] / 1000000;
    if (last && now - last < EXIT_HOLD_MS) {
        int left = EXIT_HOLD_MS - (int)(now - last);
        w[0] = 0;
        w[1] = left * 1000000;
        hci_call(4166, (long)w, 0); /* nanosleep */
        now += left;
    }
    last = now;
}
/* From 0x422734, in the main loop's exit send: every register as it was, $a0 stock's lui. */
/* clang-format off */
__asm__(".set push\n.set noreorder\n.set noat\n.globl exit_hold\nexit_hold:\naddiu $sp, $sp, -80\n"
        "sw $ra, 76($sp)\nsw $v0, 16($sp)\nsw $v1, 20($sp)\nsw $a1, 24($sp)\nsw $a2, 28($sp)\nsw $a3, 32($sp)\n"
        "sw $t0, 36($sp)\nsw $t1, 40($sp)\nsw $t2, 44($sp)\nsw $t3, 48($sp)\nsw $t4, 52($sp)\nsw $t5, 56($sp)\n"
        "sw $t6, 60($sp)\nsw $t7, 64($sp)\nsw $t8, 68($sp)\njal exit_hold_c\nsw $t9, 72($sp)\n"
        "lw $ra, 76($sp)\nlw $v0, 16($sp)\nlw $v1, 20($sp)\nlw $a1, 24($sp)\nlw $a2, 28($sp)\nlw $a3, 32($sp)\n"
        "lw $t0, 36($sp)\nlw $t1, 40($sp)\nlw $t2, 44($sp)\nlw $t3, 48($sp)\nlw $t4, 52($sp)\nlw $t5, 56($sp)\n"
        "lw $t6, 60($sp)\nlw $t7, 64($sp)\nlw $t8, 68($sp)\nlw $t9, 72($sp)\nlui $a0, 0x89\n"
        "jr $ra\naddiu $sp, $sp, 80\n.set pop\n");
/* clang-format on */

/* A preload the song outran: the main thread reached its EOF first, cleared 0xb12228 (0 none, 1
 * thread running, 2 ready, -1 failed) and cold-started that file. The thread then stored 2
 * regardless, so the next set-gapless found it non-zero and started nothing, and the song after
 * played the stale context: the same song again under the next title. Now the cold path's clear
 * (cold_clear) leaves 3 while a thread runs, the thread publishes only over a 1, and a thread that
 * finds 3 frees its context with stock's 0x42aa0c and clears it to 0. While it's 3 no new thread
 * starts (0x4235ec wants 0), so two never share the context; a next set-gapless waits for that.
 * ll/sc, since the main thread's store can land between a load and a store. A preload that wins the
 * race keeps every stock store after this one. docs/internals.md#a-preload-too-late. ponytail: a
 * thread that publishes just before the cold path's clear leaves its context unfreed till the next
 * preload zeroes it, as stock's mcl-closegapless does (a file handle); under MQA decode (0xb1209c
 * == 2) a stale thread's decoder isn't uninitialised either. */
void preload_stale(void) {
    int three = 3;
    ((void (*)(void))0x42aa0cu)();
    __atomic_compare_exchange_n((volatile int *)0xb12228u, &three, 0, 0, __ATOMIC_SEQ_CST,
                                __ATOMIC_SEQ_CST);
}
/* The failure exits' store of -1, moved after the context is freed; returns the thread's 0. */
int preload_failed(void) {
    int one = 1, three = 3;
    if (!__atomic_compare_exchange_n((volatile int *)0xb12228u, &one, -1, 0, __ATOMIC_SEQ_CST,
                                     __ATOMIC_SEQ_CST))
        __atomic_compare_exchange_n((volatile int *)0xb12228u, &three, 0, 0, __ATOMIC_SEQ_CST,
                                    __ATOMIC_SEQ_CST);
    return 0;
}
/* clang-format off */
__asm__(".set push\n.set noreorder\n.set noat\n"
        /* From 0x42bb78: $v0 0xb10000, $v1 the thread's 0xb271d0, $a0 2, its saved registers restored. */
        ".globl preload_publish\npreload_publish:\nli $a2, 1\n"
        "1:\nll $a1, %lo(0xb12228)($v0)\nbne $a1, $a2, 2f\nmove $a1, $a0\nsc $a1, %lo(0xb12228)($v0)\nbeqz $a1, 1b\nnop\n"
        "j 0x42bb7c\nnop\n"
        "2:\njal preload_stale\nnop\nlw $ra, 0x65c($sp)\njr $ra\naddiu $sp, $sp, 0x660\n"
        /* From 0x421a9c, in the main loop, between stock's uses of $v0 and $v1: touches only $t8, $t9. */
        ".globl cold_clear\ncold_clear:\n"
        "1:\nll $t8, %lo(0xb12228)($v1)\naddiu $t8, $t8, -1\nins $t8, $zero, 1, 1\nli $t9, 3\nmovn $t9, $zero, $t8\n"
        "sc $t9, %lo(0xb12228)($v1)\nbeqz $t9, 1b\nnop\njr $ra\nnop\n"
        /* mcl-closegapless and the direct stop, from the stock li $v1, 2 before their read of the word ($v0 0xb10000):
         * a running thread is stale now, so 1 becomes 3. $a0 is the value stock's next instruction tests, not 2 for a 1. */
        ".globl preload_close\npreload_close:\nli $v1, 2\n"
        "1:\nll $a0, %lo(0xb12228)($v0)\nli $at, 1\nbne $a0, $at, 2f\nli $at, 3\nsc $at, %lo(0xb12228)($v0)\nbeqz $at, 1b\nnop\n"
        "2:\nj 0x42c2cc\nnop\n"
        ".globl preload_stop\npreload_stop:\nli $v1, 2\n"
        "1:\nll $a0, %lo(0xb12228)($v0)\nli $at, 1\nbne $a0, $at, 2f\nli $at, 3\nsc $at, %lo(0xb12228)($v0)\nbeqz $at, 1b\nnop\n"
        "2:\nj 0x42c9fc\nnop\n.set pop\n");
/* clang-format on */

/* A FLAC seek (demux_audio 0x48dd5c) ends with a gate in the decoder (0x5b7dfc): a frame whose time
 * is before the target (0xb26690, until the file closes) failed, unplayed. Two things went wrong
 * with that.
 *
 * The time is frame number x this frame's own block size, so a short last frame's is far too early:
 * for a target past last frame x its size / rate (a 40 s track's 3497-sample last frame: 34.1 s; a
 * 20 s file's 2137: 10.4 s) it failed, and the file's end was lost with a step at the seam.
 * flac_last lets a frame through when it's shorter than STREAMINFO's maximum, frame number x
 * maximum + its size, over rate, isn't before the target, and, with a total in STREAMINFO, the
 * total less this frame divides evenly into frames at least as long as it: that's a last frame, not
 * a stream of blocks below the maximum, whose every frame is short. Variable block sizes have a
 * sample number, so stay gated.
 *
 * And a failure is a failure: ad_ffmpeg stops (0x4ae410) and, if the demuxer has already read to
 * EOF, the main loop ends the track with the rest of the frames still queued: one block, or
 * nothing, then silence until the next track.
 *
 * Now a gated frame is consumed with no samples (its whole size returned, got_frame still 0), and
 * decoding goes on.
 *
 * Comes only from a gated frame, so a track not sought runs no new instruction.
 *
 * Near the end the seek went forward blind: within 64 KB of the end its probe loop (0x48dfc8) left
 * at the unprobed next position, and a probe past the target (0x48e3bc) stepped on instead of back.
 * A 40 s track at this bitrate lost 2 s (37 landed at 39), or everything, when that next position
 * held the last frame or nothing: no audio, the demuxer ended, then the next song cold-started.
 * tools/peq.py now keeps the probed position, and the gate plays from the target.
 *
 * The scan (0x48e168) still starts from a seek with no probe, an estimate within 64 KB of the end;
 * with no sync in what's left of the file, it landed on the last bytes. seek_nosync steps that back
 * 64 KB instead. docs/internals.md#a-flac-seek-near-the-end. ponytail: that estimate isn't checked
 * against the target, so on a file of very uneven bitrate a seek into the last 64 KB can start
 * after it, by however far the estimate is off; a total of zero leaves only the maximum's test, so
 * a stream of blocks below its maximum can land early. Nothing past the landing is lost. */
int flac_last(const char *c, const char *st) {
    int own = AT(st, 0xac, int), max = AT(c, 0x14, int), rate = AT(st, 0xa0, int);
    long long frame = AT(st, 0xb8, long long), total = AT(c, 0x20, long long);
    if (own >= max || rate <= 0) return 0;
    if (frame >> 31) return 1; /* no real file's, and 32-bit keeps this out of libgcc */
    int f = (int)frame;
    if ((float)(f * max + own) / rate < *(volatile float *)0xb26690u) return 0;
    long long rest = total - own;
    if (!total || !f || rest <= 0 || rest >> 31) return 1;
    return (int)rest % f == 0 && (int)rest / f >= own;
}
/* clang-format off */
__asm__(".set push\n.set noreorder\n.set noat\n"
        /* From 0x5b9114, the gate's failure, with $v1 stock's; the frame's fields are on stock's stack. */
        ".globl flac_gate\nflac_gate:\nlw $a1, 0xc0($sp)\nbnez $a1, 1f\nnop\naddiu $sp, $sp, -24\nsw $v1, 16($sp)\n"
        "move $a0, $s0\njal flac_last\naddiu $a1, $sp, 24\nlw $v1, 16($sp)\naddiu $sp, $sp, 24\n"
        "beqz $v0, 1f\nnop\nj 0x5b7e08\nnop\n"
        /* $s4 is still the packet's size: stock's epilogue returns it. */
        "1:\nj 0x5b8478\nnop\n"
        /* At 0x48c3e0 the FLAC probe needs two sync bytes. Cancelling an HTTP read can leave
         * ds_get_packet's pointer ($a0, delay slot) null or its length ($v0) zero or negative.
         * Stock's bad-header exit returns -1.0f with $v0 set by 0x48c494. */
        ".globl seek_packet\nseek_packet:\nbeqz $a0, 1f\nslti $v1, $v0, 2\n"
        "bnez $v1, 1f\nori $a2, $zero, 0xfff8\nj 0x48c3e8\nnop\n"
        "1:\nj 0x48c4cc\nlui $v0, 0x88\n"
        /* From 0x48e19c: $a0 at $a3 is the scan's end, no sync found; a found one is below it. */
        ".globl seek_nosync\nseek_nosync:\nlw $v0, 0x30($sp)\nbne $a0, $a3, 1f\nnop\n"
        "lui $a1, 1\naddiu $a1, $a1, -1\nsubu $a0, $v0, $a1\n"
        "1:\nj 0x48e1a4\nsubu $a0, $a0, $v0\n.set pop\n");
/* clang-format on */
#endif
