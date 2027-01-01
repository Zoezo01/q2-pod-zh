#ifndef Q2_PEQ_H
#define Q2_PEQ_H

#define STR_(x) #x
#define STR(x) STR_(x) /* a macro's value as a string literal */
#include "stock_types.h"

/* libcstl passes iterators by value. The first five words are the element,
 * its block, the block's end, the map slot and the deque. */
typedef struct {
    void *w[7];
} row_it;

#ifdef PEQ_HOST
#ifndef _GNU_SOURCE
#define _GNU_SOURCE /* mmap64 */
#endif
#include <fcntl.h>
#include <sys/mman.h>
#include <time.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <unistd.h>
#include <signal.h>
#define child_exit _exit
#define chapter_kill kill
static inline void media_user(void) {} /* the device's processes only */
static inline void crash_note(const char *path, const char *file, const char *log, unsigned every,
                              unsigned *n) {
    (void)path, (void)file, (void)log, (void)every, (void)n; /* the device's crash log only */
}
#else
#include "peq_platform.h"
#define PEQ_ROOT "" /* host tests pass a scratch directory */
void child_exit(int status) __attribute__((noreturn));
int chapter_kill(int pid, int sig); /* chapters.c: kill(2), which demo does not import */
int chapter_execv(const char *path, char *const *args); /* chapters.c: execve(2), the same */
void child_oom_first(
    void); /* between fork and exec: the OOM killer takes this child, not demo (#169) */
void ringnav_clean_end(
    void); /* a clean end begins: the watchdog stops, the state record goes (system.c) */
void reboot_save(widget_t *win);  /* win: firmware update dialog, 0 for a reboot */
void reboot_record(void *caller); /* a Bluetooth abnormal reboot's q2-crash.log (system.c) */
/* The crash log's record of a long job's current file and demo's memory (tags.c) */
void crash_note(const char *path, const char *file, const char *log, unsigned every, unsigned *n);
/* The o32 syscall nr(a, b, c): its result, or -1 when the kernel reports an error
 * (coverflow_loader.c) */
int cf_syscall(int nr, long a, long b, long c);
/* Card apps without root (app_user.c): the card mounted for APP_UID; the drop, in a forked child;
 * system() as APP_UID */
int app_card(void);
void app_user(void);
void app_secrets(void);
void app_system(const char *cmd);
void app_own(const char *path);
void media_user(void); /* the drop of a child about to run ffmpeg */
#ifdef canvas_set_fill_color
/* Light Mode: every colour the payload draws passes ui_ink (theme_engine.c) on its way to these
 * stock setters, as stock's own colours pass the style and image hooks. stock_* sets a colour read
 * back from the LCD, which has passed already. */
unsigned ui_ink(unsigned rgba);
unsigned ui_ink_raw(unsigned raw);
static inline int stock_canvas_set_fill_color(canvas_t *c, unsigned x) {
    return canvas_set_fill_color(c, x);
}
static inline int stock_canvas_set_text_color(canvas_t *c, unsigned x) {
    return canvas_set_text_color(c, x);
}
static inline int stock_canvas_set_stroke_color(canvas_t *c, unsigned x) {
    return canvas_set_stroke_color(c, x);
}
static inline int ink_canvas_fill_rounded_rect(canvas_t *c, const void *r, const void *g,
                                               const void *color, unsigned radius) {
    unsigned v = ui_ink(*(const unsigned *)color);
    return canvas_fill_rounded_rect(c, r, g, &v, radius);
}
static inline int ink_canvas_stroke_rounded_rect(canvas_t *c, const void *r, const void *g,
                                                 const void *color, unsigned radius, unsigned w) {
    unsigned v = ui_ink(*(const unsigned *)color);
    return canvas_stroke_rounded_rect(c, r, g, &v, radius, w);
}
static inline int ink_vgcanvas_set_fill_color(vgcanvas_t *vg, unsigned x) {
    return vgcanvas_set_fill_color(vg, ui_ink(x));
}
static inline int ink_vgcanvas_set_stroke_color(vgcanvas_t *vg, unsigned x) {
    return vgcanvas_set_stroke_color(vg, ui_ink(x));
}
static inline int ink_vgcanvas_set_fill_linear_gradient(vgcanvas_t *vg, float sx, float sy,
                                                        float ex, float ey, unsigned from,
                                                        unsigned to) {
    return vgcanvas_set_fill_linear_gradient(vg, sx, sy, ex, ey, ui_ink(from), ui_ink(to));
}
#undef canvas_set_fill_color
#undef canvas_set_text_color
#undef canvas_set_stroke_color
#undef canvas_fill_rounded_rect
#undef canvas_stroke_rounded_rect
#undef vgcanvas_set_fill_color
#undef vgcanvas_set_stroke_color
#undef vgcanvas_set_fill_linear_gradient
#define canvas_set_fill_color(c, x) stock_canvas_set_fill_color(c, ui_ink(x))
#define canvas_set_text_color(c, x) stock_canvas_set_text_color(c, ui_ink(x))
#define canvas_set_stroke_color(c, x) stock_canvas_set_stroke_color(c, ui_ink(x))
#define canvas_fill_rounded_rect ink_canvas_fill_rounded_rect
#define canvas_stroke_rounded_rect ink_canvas_stroke_rounded_rect
#define vgcanvas_set_fill_color ink_vgcanvas_set_fill_color
#define vgcanvas_set_stroke_color ink_vgcanvas_set_stroke_color
#define vgcanvas_set_fill_linear_gradient ink_vgcanvas_set_fill_linear_gradient
#endif
#endif
#include "theme.h"

#define PEQ_BANDS 30 /* 10 per side plus 10 shared, as L/R APO files use */
#define PEQ_CHANNELS 8
#define PEQ_FILE_LIMIT 16384
#define PEQ_LINE_LIMIT 512
#define PEQ_ACTIVE PEQ_ROOT "/mnt/data/peq-active"
#define PEQ_SAVED PEQ_ROOT "/mnt/data/peq-presets"
#define PEQ_IMPORT PEQ_ROOT "/mnt/mmc/EQ"
#define EQ_OUTPUTS                                                                                 \
    PEQ_ROOT "/mnt/data/peq-outputs" /* EQ per Output: an eq_state per output, and owner */
#define EQ_DEVICES 32                /* Bluetooth devices remembered at once */

/* Versioned disk representation: fixed-width fields, no pointers or implicit padding.
 * enabled: 0 off, 1 both channels, 2 left only, 3 right only (v1 files hold 0 or 1).
 * balance: dB, above 0 turns the left channel down, below 0 the right (v2 only).
 * automatic: the preamp is 1 Auto (the player cuts each rate's own peak; preamp holds the 48 kHz
 * cut, or an import's own until loaded), 2 picked (a card app's Preamp: line too), 0 never picked
 * (saved before 1.3.6: PEQ_PRESET_V2 bytes, or imported before 1.4.4), which the UI and PEQ
 * playback also take as Auto.
 * Each output choice is 0 for Keep current, otherwise Playback's value plus one. The old
 * little-endian automatic, gain and crossfeed fields had zero high bytes. */
typedef struct {
    int enabled, type;
    double frequency, gain, q;
} peq_band;
typedef struct {
    int count, bypass;
    double preamp;
    peq_band bands[PEQ_BANDS];
    double balance;
    unsigned char automatic, room, width_mode, dynamics;
    unsigned char output_gain, width, crossfeed, surround;
} peq_preset;
#define PEQ_PRESET_V2 __builtin_offsetof(peq_preset, automatic)
typedef struct {
    unsigned line;
    const char *reason;
} peq_error;
typedef struct {
    double b0, b1, b2, a1, a2;
} peq_coeff;
typedef struct {
    peq_coeff c[PEQ_BANDS];
    double z[PEQ_CHANNELS][PEQ_BANDS][2], gain[PEQ_CHANNELS];
    int bypass, used, only[PEQ_BANDS]; /* used: bands past it are identity with zero memory; only: 0
                                          every channel, else channel only-1 */
} peq_engine;
/* The EQ state (docs/internals.md#3eq), PEQ_ACTIVE's Q2PEQ03 record, replaced whole: which EQ plays
 * (mode, EQ_*), the last applied PEQ and the 3EQ, its three fixed bands (eq3_bands) and their
 * headroom preamp. hold: Off, but the 3EQ's preamp kept while its page compares against bypass. */
enum { EQ_OFF, EQ_3, EQ_PEQ };
typedef struct {
    int mode, hold;
    peq_preset peq, eq3;
} eq_state;
typedef struct {
    peq_engine current, next, pending;
    int rate, channels, ramp, ramp_length, waiting, fade_input;
} peq_dsp;

void peq_default(peq_preset *p);
int peq_valid(const peq_preset *p);
int peq_parse(const char *text, unsigned size, peq_preset *out, peq_error *error);
int peq_number(const char *s, double *out);
int peq_import_file(const char *path, peq_preset *out, peq_error *error);
int peq_load(const char *path, peq_preset *out);
int peq_load_active(peq_preset *p); /* the effective preset (eq_effective); 0 if none was read */
int peq_save(const char *path, const peq_preset *p, int replace);
void eq3_bands(peq_preset *p, const double gain[3]);
int eq_load(eq_state *s); /* 0: no readable state, s holds the defaults */
int eq_save(const eq_state *s);
int eq_load_from(const char *path, eq_state *s), eq_save_to(const char *path, const eq_state *s);
int peq_save_file(const char *path, const char *magic, const void *data, unsigned size);
void eq_effective(const eq_state *s, peq_preset *out);
int peq_compile(const peq_preset *p, int rate, peq_engine *out); /* the saved preamp, Auto or not */
void peq_response(const peq_engine *e, int rate, double f, double *l, double *r);
/* Auto's preamp at rate, dB: what the player plays */
double peq_auto(const peq_preset *p, int rate);
void peq_reset(peq_dsp *d, int rate, int channels, const peq_preset *p);
int peq_update(peq_dsp *d, const peq_preset *p);
void peq_process(peq_dsp *d, float *audio, unsigned frames);

/* The visualizer's PCM tap (docs/internals.md#visualizer-ipod): hciplayer's filter writes what
 * plays, its first two channels and above 48 kHz every rate / 44100th frame, to ring[seq %
 * VIS_RING], then sets rate (of the ring), stamp (CLOCK_MONOTONIC ns of that write) and seq, the
 * frames written. demo creates the file, sized, under another name and renames it, so it never maps
 * a short one, and bumps want each frame it shows: a second of audio without a bump and the writer
 * stops copying. */
#define VIS_FILE PEQ_ROOT "/tmp/q2vis"
#define VIS_RING 65536 /* a power of two: 1.5 s at 44.1 kHz, room for VIS_LATENCY_MS */
typedef struct {
    unsigned seq, rate;
    long long stamp;
    unsigned want, pad;
    float ring[VIS_RING][2];
} vis_tap;
long long now_ns(void);
unsigned long long now_ms(void); /* CLOCK_MONOTONIC */
/* now_ms on clock, a clock_gettime id: 7 CLOCK_BOOTTIME counts Standby */
unsigned long long now_ms_on(int clock);
/* Crossfade (docs/internals.md#crossfade): demo writes the next track change's fade, an int in ms,
 * 0 for none; hciplayer's filter maps the file read-only and holds the outgoing track's tail for
 * it. */
#define XFADE_FILE                                                                                 \
    PEQ_ROOT "/tmp/q2xfade" /* the next fade's ms (XF_MS), under demo's count of stops (XF_STOPS)  \
                             */
#define XF_MS 0x3fff
#define XF_SMOOTH 0x4000
#define XF_RESUMED 0x8000 /* demo sought the playing track to its saved place itself */
#define XF_STOPS 16
/* Mono Audio: 0 stereo, 1 mean, 2 left, 3 right in both ears. hciplayer's filter and q2video
 * map it read-only (video.c keeps its own copy of the path). */
#define MONO_FILE PEQ_ROOT "/tmp/q2mono"
#define SWAP_FILE PEQ_ROOT "/tmp/q2swap"
/* The headphone effect in bits 0..2, width ID plus one in 3..7 (zero at 100%, 31 for Auto),
 * Smart widening in bit 8 and Dynamics in 9..10. Only an active room sets
 * the room ID in 11..13 and the Spectral Contrast range in 14..15.
 * Auto alone uses bits 16..20 for its bias. Zero keeps the original word. */
enum { SPECTRAL_OFF, SPECTRAL_FULL, SPECTRAL_PRESENCE, SPECTRAL_MODES };
enum {
    FEED_SURROUND = 4,
    WIDTH_SHIFT = 3,
    WIDTH_MASK = 31,
    WIDTH_AUTO = WIDTH_MASK,
    WIDTH_SMART = 1 << 8,
    DYNAMICS_SHIFT = 9,
    DYNAMICS_AUTO = 3,
    DYNAMICS_LEVELS,
    ROOM_SHIFT = 11,
    ROOM_MASK = 7,
    CONTRAST_SHIFT = 14,
    CONTRAST_MASK = 3,
    BIAS_SHIFT = 16,
    BIAS_MAX = 10,
    BIAS_STEPS = 2 * BIAS_MAX + 1,
    /* Keep DSEXROOM, backup slots and the player word in step. IDs 0–2
     * belong to retired rooms and must never be reused. */
    ROOM_SPATIAL = 3,
    ROOM_STUDIO,
    ROOM_DIRECT,
    ROOM_LIMIT
};
/* 1..10 add points at half scale, 11..20 subtract them. */
static inline int bias_points(int id) { return id > BIAS_MAX ? BIAS_MAX - id : id; }
static inline int bias_id(int points) { return points < 0 ? BIAS_MAX - points : points; }
static inline unsigned room_id(unsigned word) {
    unsigned id = (word >> ROOM_SHIFT) & ROOM_MASK;
    unsigned contrast = (word >> CONTRAST_SHIFT) & CONTRAST_MASK, bias = word >> BIAS_SHIFT;
    if (bias && (bias >= BIAS_STEPS || !(word & WIDTH_SMART) ||
                 ((word >> WIDTH_SHIFT) & WIDTH_MASK) != WIDTH_AUTO))
        return ROOM_LIMIT;
    if (contrast && (id < ROOM_SPATIAL || contrast >= SPECTRAL_MODES)) return ROOM_LIMIT;
    return id;
}
/* The UI owns the selector, the player reports room availability for the DSP Panel. */
enum { FEED_SETTING, FEED_UNAVAILABLE, FEED_WORDS };
#define CROSSFEED_FILE PEQ_ROOT "/tmp/q2crossfeed"
/* Night Listening (night_listening.c, docs/internals.md#night-listening): demo writes an int, the
 * level (0 Off, 1 Low, 2 High); hciplayer's filter maps it read-only. */
#define NIGHT_LISTENING_FILE PEQ_ROOT "/tmp/q2nightlisten"
/* AirPlay (docs/internals.md#airplay-sender): the q2-airplay card app makes CAST_FILE, a cast_tap,
 * whole under another name and renames it, and keeps it. While the app reads (want, its CAST_CLOCK,
 * less than CAST_STALE old) hciplayer's filter puts what plays into ring[seq % CAST_RING] at
 * CAST_RATE, 16-bit, then sets id, pts_ms and stamp, then seq. With mute set the speaker gets
 * the original and the Q2 stays silent, retaining local effects for held frames.
 * A seek or a skip (not a song running into the next) sets jump_seq,
 * then bumps jumps. demo writes its part each pass and the playing song's tags to CAST_TRACK; it
 * reads the app's state and the speaker's place in the song, for the lyrics. The app (q2-airplay's
 * tap.go) mirrors this layout. */
#define CAST_FILE PEQ_ROOT "/tmp/q2cast"
#define CAST_TRACK PEQ_ROOT "/tmp/q2cast.track"
#define CAST_MAGIC 0x31544351u /* "QCT1" */
#define CAST_RATE 44100
#define CAST_RING 262144 /* a power of two: 5.9 s at CAST_RATE */
#define CAST_CLOCK(ns)                                                                             \
    ((unsigned)((unsigned long long)(ns) >> 20)) /* 1.048576 ms ticks: no division */
#define CAST_STALE 1430                          /* 1.5 s of ticks: demo lets go first */
#define CAST_STALE_PLAYER                                                                          \
    1900 /* 2 s: then the filter, its output 500 ms behind in ALSA's buffer                        \
          */
enum { CAST_OFF, CAST_CONNECTING, CAST_ON };
typedef struct {
    unsigned magic, size;
    /* the app's */
    /* clang-format off */
    unsigned want;   /* CAST_CLOCK while it reads */
    int mute;        /* the Q2's own output silent, its EQ skipped */
    int state;       /* CAST_*, for demo */
    int pos_ms;      /* the speaker's place in the song of filter instance pos_id, at pos_at (CAST_CLOCK) */
    unsigned pos_id, pos_at;
    int pos_run;     /* 1 while it plays on from there */
    char speaker[64];
    /* the filter's */
    unsigned seq;    /* frames written */
    unsigned id;     /* the filter instance (one a song) of the frame before seq */
    int pts_ms;      /* that frame's place in its song */
    unsigned jumps, jump_seq;
    int dsd;         /* the song plays through untouched (DSD, DoP): nothing to send */
    int spk;         /* the app's: the speaker's volume (0-100), as it said or the Q2 last set it */
    long long stamp; /* CLOCK_MONOTONIC ns of the last write */
    /* demo's */
    unsigned beat;   /* bumped each pass */
    int status;      /* mclGetPlayStatus: 1 stopped, 2 playing, 3 paused */
    int volume, maxvol; /* volume: the speaker's (0-100) while one plays, else -1 (also the filter's
                         * mute until demo has the earphones' level back) */
    unsigned track;  /* CAST_TRACK's writes */
    unsigned spk_seq; /* the app's: bumped with each spk (0: an app that never says) */
    /* clang-format on */
    short ring[CAST_RING][2];
} cast_tap;
_Static_assert(__builtin_offsetof(cast_tap, stamp) == 128 &&
                   __builtin_offsetof(cast_tap, ring) == 160,
               "q2-airplay's cast_tap layout");
/* The wired outputs' wait (docs/internals.md#wired-start): demo writes now_ms, never 0, at a press
 * that starts a track or seeks, and 0 at a natural change; hciplayer reads it at init's end and
 * seek's unmute. */
#define PRESS_FILE PEQ_ROOT "/tmp/q2press"
extern int
    press_natural; /* crossfade.c: inside a track change nobody pressed for, nothing stamps */
void press_stamp(void), press_forget(void);
/* An unpause goes back to where the fade began (docs/internals.md#unpause): demo writes now_ms,
 * never 0, just before a pause's mute; hciplayer reads it at the resume. */
#define MUTE_FILE PEQ_ROOT "/tmp/q2mute"
void mute_stamp(void);
#define SINK_SOCK "/tmp/q2sink.sock" /* q2video -s's sink off the DAC (video.c's own too) */
double decibels(double power);       /* 10 log10 */

/* Audited against hciplayer 9c3f8c6d… and MPlayer 1.3.0 libaf/af.h: the filter peq_player.c opens.
 */
typedef struct {
    void *audio;
    int len, rate, nch, format, bps;
} af_data;
typedef struct af_instance {
    const void *info;
    int (*control)(struct af_instance *, int, void *);
    void (*uninit)(struct af_instance *);
    af_data *(*play)(struct af_instance *, af_data *);
    void *setup;
    af_data *data;
    struct af_instance *next, *prev;
    double delay, mul;
} af_instance;
af_data *peq_finish(af_instance *af, af_data *data, int capacity, const char *next);
/* Linux o32 auxiliary vector, AT_HWCAP bit HWCAP_MIPS_MSA. Shared by Night Shift and
 * Realistic Surround. An older kernel or an unreadable auxv leaves SIMD off. */
static inline int have_msa(void) {
    unsigned aux[64];
    int fd = open("/proc/self/auxv", 0);
    if (fd < 0) return 0;
    int n = read(fd, aux, sizeof aux);
    close(fd);
    for (int i = 0; i + 1 < n / 4 && aux[i]; i += 2)
        if (aux[i] == 16) return !!(aux[i + 1] & 2);
    return 0;
}

/* Wait through at least half a 20 Hz cycle before releasing a sample peak.
 * Remember the next crest too, so a quieter sustained note can take over
 * without the gain bouncing at a zero crossing. Rooms use a longer hold. */
typedef struct {
    float goal, recent;
    int hold;
} peak_window;
static inline float window_peak(peak_window *p, float top, int duration, int frames) {
    if (top > p->recent) p->recent = top;
    if (top >= p->goal || p->hold <= 0) {
        p->goal = p->recent;
        p->recent = 0;
        p->hold = duration;
    } else
        p->hold -= frames;
    return p->goal;
}

/* One gain for all channels. Catch a sample overload immediately and release
 * over 100 ms. Ease any remaining cut out by the last frame of a mix. A peak near
 * a float's end would take 9 s to let go, and an infinite one never would. */
static inline float peak_gain(float *held, float top, float release, unsigned left, float crest) {
    if (!(top < 1e6f)) {
        /* Bound the release history only. If the required gain itself
         * would be subnormal, silence this frame to avoid a trap. */
        *held = 1e6f - 1;
        float target = 1.0f - 0x1p-23f;
        return top <= target * 0x1p126f ? target / top : 0;
    }
    float over = top > 1 ? top - 1 : 0;
    if (!over && !*held) return 1;
    float next = over >= *held ? over : over + (*held - over) * release;
    if (next > over && left) {
        float end = *held - *held / left;
        if (end < next) next = end > over ? end : over;
    }
    /* Follow a falling mix at its usual speed, but never release below
     * the cut the recent bass peaks still need. */
    if (crest - 1 > next) next = crest - 1;
    *held = next > 1e-7f ? next : 0;
    return *held ? (1.0f - 0x1p-23f) / (1 + *held) : 1;
}

/* Crossfeed's filter (crossfeed.c): bs2b's two one-poles a channel, the coefficients sliding to the
 * level asked. */
typedef struct {
    int rate, to, ramp, on; /* the rate (0: never run); the level asked; frames left in a slide;
                               running */
    double c[5], to_c[5], from_c[5]; /* a0lo, b1lo, a0hi, a1hi, b1hi, including gain */
    double lo[2], hi[2], prev[2]; /* the low-pass and high boost per channel, and the last input */
    float peak, release, mix, from; /* linked peak, release and current and initial wet mix */
    peak_window peaks;
} xfeed_dsp;
void xfeed_reset(xfeed_dsp *d, int rate);
/* A headphone effect returns the number of frames it processed. The last effect
 * on each frame applies one linked gain. Crossfeed under a room mix gets a null
 * output so the gain is applied only after the two paths meet. */
typedef struct {
    float *dry;      /* input peaks still allowed through as Smart Width slides to or from Off */
    int smart, left; /* target on, frames until Off */
    float cut;       /* 1 - the gain of a software volume after the filter, 0 without one */
} stereo_output;
unsigned xfeed_run(xfeed_dsp *d, float *audio, unsigned frames, int want, stereo_output *out);
static inline void stereo_limit(xfeed_dsp *d, stereo_output *out, float *a, float dry, float bypass,
                                int left, float ceiling, float preview) {
    if (out->dry)
        dry = *out->dry++;
    else if (out->smart)
        dry = 0;
    if (out->left) {
        if (left && out->left > left) left = out->left;
        --out->left;
    }
    float x = __builtin_fabsf(a[0]), y = __builtin_fabsf(a[1]), top = x > y ? x : y;
    if (preview > top) top = preview;
    if (top <= ceiling && !d->peak) return;
    float scale = (1 - out->cut) / ceiling; /* account for the volume after the filter */
    top *= scale, dry *= scale;
    /* Fade an overload already on the dry input. Catch any added by the effects at once. */
    if (dry > 1 && bypass > 0 && __builtin_isfinite(dry)) top /= 1 + (dry - 1) * bypass;
    if (out->smart) left = 0;
    float crest = 0;
    if (ceiling == 1 && !left && top < 1e6f) {
        if (!d->peak) d->peaks = (peak_window){ 0 };
        crest = window_peak(&d->peaks, top, d->rate / 40, 1);
    } else
        d->peaks = (peak_window){ 0 };
    float gain = peak_gain(&d->peak, top, d->release, left, crest);
    a[0] *= gain, a[1] *= gain;
}
/* The stereo stage after the EQ and Swap L/R. Only a running Realistic Surround owns a
 * convolution buffer. Move it with the filter state across a gapless join. */
typedef struct {
    int choice, left;
    float mix, to, step;
} stereo_ramp;
typedef struct {
    float share, average;
} width_meter;
typedef struct {
    float peak, mean, recent, drop;
} dynamics_meter;
typedef struct {
    float bass, band;
} stereo_filter;
typedef struct {
    stereo_ramp smart, dynamics;
    stereo_filter shelf, mid, side;
    width_meter meter;
    dynamics_meter crest;
    float auto_lift; /* share of live Auto in the Dynamics slide */
    float mid_power, side_power;
    float ll, rr, lr; /* running stereo power outside the rooms */
    float spread, want_spread, gap;
    float auto_width, auto_spread, auto_want;
    float edge, want_edge, edge_mix;
    /* 5 ms each, at most 1920 frames at 384 kHz. */
    unsigned short measured, silent;
    peak_window peaks[2];
    float reserve[2]; /* independent peak protection for plain and Smart Width */
    float peak, body; /* Dynamics' linked envelopes */
    float hit, wide;  /* highest peaks of this attack before and after Smart Width */
    int wait;         /* frames left before their fast release */
} stereo_history;
typedef struct {
    xfeed_dsp feed;
    struct surround *room;
    struct surround *incoming;
    int selection, request;
    unsigned contrast;
    int hold, dip;           /* room change: frames to release, depth in frames */
    unsigned pending_frames; /* settle the current room before switching again */
    int started, unavailable, load_failed;
    stereo_ramp fallback;     /* room attenuation when the renderer is unavailable */
    stereo_ramp width, cross; /* cut from this channel and signed mix from the other */
    int shared_width;         /* plain width applies to both the room and dry input */
    stereo_history history;
    float shelf, norm, detector, detector_norm;
    float follow, cut; /* cut: stereo_output's */
} stereo_dsp;
static inline int room_rate(int rate) {
    while (rate > 48000 && !(rate & 1)) rate /= 2;
    return rate == 44100 || rate == 48000 ? rate : 0;
}
/* A positive request identifies both the native PCM rate and the room. */
static inline int room_key(int rate, int id) {
    return rate * ROOM_LIMIT + (id < ROOM_SPATIAL ? ROOM_STUDIO : id);
}
void room_setup(stereo_dsp *d, int continuing);
struct surround *room_request(stereo_dsp *d, int wait);
struct surround *room_prepare(int key);
int room_controls(stereo_dsp *d, int on, float width, int automatic, int dynamics);
unsigned room_delay(const stereo_dsp *d, unsigned *tail);
/* Count through the last sample at or above half a 16-bit step in either ear. */
static inline unsigned room_audible(const float *a, unsigned frames) {
    while (frames && __builtin_fabsf(a[2 * frames - 2]) < 0x1p-16f &&
           __builtin_fabsf(a[2 * frames - 1]) < 0x1p-16f)
        --frames;
    return frames;
}
void room_retire(struct surround *s);
void room_cancel(stereo_dsp *d);
static inline void stereo_discard(stereo_dsp *d) {
    room_cancel(d);
    room_retire(d->incoming);
    room_retire(d->room);
}
static inline int ramp_on(const stereo_ramp *r) { return r->choice || r->left; }
void stereo_reset(stereo_dsp *d, int rate);
void mono_run(stereo_dsp *d, float *a, unsigned frames, int setting);
void stereo_run(stereo_dsp *d, float *a, unsigned frames, int setting);
void width_run(stereo_dsp *d, float *a, unsigned frames);
void stereo_shape(stereo_dsp *d, float *a, unsigned frames, const stereo_output *out);
unsigned surround_run(stereo_dsp *d, float *a, unsigned frames, int level, stereo_output *out);
enum { MIX_BATCH = 32, MIX_AHEAD = 4 * MIX_BATCH };
static const float x_ceiling = .89125094f; /* -1 dBTP for a room and its crossfaded output */
float mix_peak(const float *a, unsigned frames, int nch, int start);
int room_preview(const stereo_dsp *d, float *a);
float mix_advance(const float *a, unsigned frames, const float *ahead, float cut, int start,
                  unsigned *batch);
/* Night Listening's filter (night_listening.c): one for every instance, so a track change keeps the
 * lift. */
#define NL_LEVELS 3 /* Off, Low, High */
typedef struct {
    double heard;      /* the level heard, as mean square */
    double lift, room; /* even a one-frame step at 384 kHz must move the gain */
    float gain;        /* gain at the last complete detector step */
    int on;
    double sum;
    float cap;
    unsigned used;
} night_dsp;
void night_run(night_dsp *d, float *audio, unsigned frames, int nch, int rate, int level);
/* A mapped setting belongs to one negotiated track. */
typedef struct {
    volatile int *f;
    unsigned wait, bytes;
} player_setting;
/* id: one per filter instance, for crossfade and the carried filter memory; fresh: negotiated, not
 * yet played; ending: its last block was filtered near the track's end */
typedef struct {
    peq_dsp dsp;
    peq_preset preset;
    stereo_dsp stereo;
    player_setting feed, mono, swap, lift, fade;
    int id, fresh, ending;
    float *drain; /* end-of-track output when the decoder buffer is too small */
} player_state;
/* mp3_filter: the block going through the filters is the first since a seek, by stock's own mark.
 * No position test: WMA and old APE files move the position over half a second at a time. */
extern int sought;

/* The payload's shared helpers: coverflow.c's pages and hashes, navigation.c's. */
widget_t *text(widget_t *parent, int x, int y, int w, int h);
int ringnav_wm_paint(widget_t *wm);
/* discs.c: "Disc N" headings on an album's song rows (coverflow.c's track page and its panel) */
int disc_head(void *list, unsigned i); /* 1 when row i starts a disc */
void disc_caption(widget_t *item, void *r, int right, int centred);
/* coverflow_render.c's flip panel, which dialogs.c's hold menu wears under Classic */
#define PANEL_X 40 /* the panel's first column: Cover Flow's axis less half of it */
#define BACK_W 294 /* its width and its rows' */
void coverflow_panel_paint(canvas_t *canvas, int x, int y, int head, int h, int over);
void *opaque_frame(int w, int h, int format); /* coverflow_render.c */
/* The landing's path (coverflow_land.c): the cubic ease-out, and the face's four corners. */
float land_ease(float x);
void land_quad(const int from[4], const int to[3], int ms, int len, int travel, int flat,
               float q[8], float *deg);
/* Classic's landing, the panel turning into Now Playing's art: what a frame of it is drawn from
 * (coverflow_land.c land_frame). from is the panel's box (x, y, w, h), to the art's (x, y, side),
 * in the frame's coordinates; the ms are the motion's, the covers' fade's and Now Playing's. The
 * pixels are the screen's BGRA: shelf the side covers' frame (CF_VIEW_W wide, or 0), back BACK_W x
 * BACK_H (0 once face up), front the player's square by columns or the fallback thumbnail by
 * rows, a texel of alpha 0 left out. top: the frame's rows above the shelf's, under a full-screen
 * page the status bar's. flat: Centred's art,
 * facing the eye with no reflection, inset its corners (cf_inset), or 0. */
typedef struct {
    int from[4], to[3], len, travel, out_at, out_ms, np_at, np_ms;
    const unsigned *shelf, *back, *front;
    unsigned paper; /* opaque */
    int top, flat;
    const unsigned short *inset;
    int pixels; /* side of the player's texture, 0 for the shelf's ART_SIZE */
} land_t;
int land_frame(unsigned *d, int pitch, int ms, const land_t *L, int box[4], int *veil);
void panel_font(widget_t *label, int px, int bold);
widget_t *page_open(const char *name, int (*closed)(void *, event_t *),
                    int (*keyup)(void *, event_t *));
void motion_open(widget_t *page,
                 const char *name); /* navigation.c: page_open's page takes the theme's hint */
void motion_cut(void);              /* navigation.c: Reduce Motion turned on over open windows */
widget_t *page_title(widget_t *body, const char *caption, int n);
void page_empty(widget_t *body, const char *name);
#define PAGE_TITLE "_page_title" /* the caption the bar reads (status_bar.c page_caption) */
#define PAGE_TALL "_page_tall"   /* a two-line row, its separators' (paint_separators) */
int page_h(int h);
int page_x(void);
void page_retitle(widget_t *page, widget_t *title, const char *caption);
widget_t *page_list(widget_t *page, widget_t *body, widget_t **title, const char *caption, int n,
                    int item_h);
widget_t *page_list_or(widget_t *page, widget_t *body, const char *name, const char *none, int n,
                       int item_h);
int page_push(widget_t *view, int dir);
widget_t *page_row_detail(widget_t *view, int index, const char *caption, const char *detail,
                          int (*click)(void *, event_t *));
widget_t *page_row_detail_into(widget_t *view, int index, const char *caption, const char *detail,
                               int (*click)(void *, event_t *));
void page_row_into(widget_t *view, int index, const char *caption, int (*click)(void *, event_t *));
void row_into(widget_t *item, int h);
void list_toggle(widget_t *label, const char *title, int on); /* settings.c: a row's switch */
/* settings.c: Classic's value */
void list_value(widget_t *label, const char *title, const char *value);
char *csv_find(char *list, const char *item); /* settings.c: comma lists */
int csv_toggle(char *list, unsigned size, const char *item);
int text_differs(widget_t *w, const char *s);
/* library_query.c */
const char *music_where(void);
void *staged_music(int (*query)(void *), void *arg, int *count);
/* coverflow_albums.c; album_only: list down to r's album */
int staged_into(void *into, int (*query)(void *), void *arg),
    album_only(void *list, void *r, int at);
void coverflow_split(void *names, void *out, int artist);
struct album_ref;
struct album_ref *artist_names(void *list);
int artist_album(void *list, struct album_ref *names, void *r);
/* Cover Flow, ratings and tag splits, for navigation.h and coverflow.h (both include this file) */
void *queue_now(unsigned *pos, unsigned *n); /* coverflow.c: the playing record, or 0 */
int queue_loaded(void);
const char *now_tag(void *r, int field);
const char *track_name(char *buf, unsigned size, void *t);
int coverflow_turning(void), land_key(unsigned key);
void coverflow_position_reset(void);
int rate_kept(int k, unsigned key); /* ratings.c: the kept hearts of row key in table k (RATE_*) */
/* tag_split.c: Split Artists is on, and whether a tag names a name (Also Appears On's own test). */
int tag_split_artists(void);
int tag_split_has(const char *tag, const char *name, int artists);
/* coverflow_albums.c: whole stSongInfo moves. The copy is for a spare or a gap.
 * It neither frees nor duplicates strings and must never create a second owner. */
void song_copy_words(void *dst, const void *src);
void song_exchange(void *a, void *b);
/* Exchange distinct rows and return row's new address. */
void *song_swap(void *list, unsigned at, void *row);
#ifdef deque_at
/* Compact a listing in its original order. Only the discarded rows lose their strings. */
static inline unsigned songs_keep(void *list, unsigned n, int (*keep)(void *)) {
    unsigned kept = 0;
    for (unsigned i = 0; i < n; ++i) {
        void *r = deque_at(list, i);
        if (!keep(r)) continue;
        if (kept != i) song_swap(list, kept, r);
        ++kept;
    }
    for (; n > kept; --n) deque_pop_back(list);
    return kept;
}
#endif
void songs_order(void *list, unsigned *to, unsigned n); /* consumes the one-based destinations */
void *song_list(void);            /* coverflow_albums.c: an empty stSongInfo deque */
void *favourites_of(void *songs); /* ratings.c: songs' My Fav ones, 0 for none */
/* A card app's covers (coverflow.c) and the rows they show (addon.c) */
int coverflow_app(int n, int at), coverflow_app_at(widget_t *w), coverflow_app_row(void);
const char *addon_cover_text(unsigned i, int sub);
int addon_cover_art(unsigned i, char *url);
int addon_cover_press(int i);
/* A card app's options as the hold menu (queue_menu.c), their texts and pick addon.c's */
void qm_app(void);
const char *addon_menu_text(int i);
void addon_menu_pick(int i);
long file_size(const char *path);     /* coverflow_art.c: -1 when it can't be opened */
int ff_reap(int pid, unsigned *left); /* coverflow_art.c: a child reaped within *left */
/* theme_pictures.c: colour type of a bounded 8-bit PNG, or zero */
int png_header(const char *path, unsigned limit, unsigned *w, unsigned *h);
int picture_size(const char *path, int *w, int *h);             /* coverflow_art.c */
void *read_all(const char *path, unsigned max, unsigned *size); /* scrobble.c */
int sfnt_whole(const unsigned char *b, unsigned n);             /* script.c */
int sfnt_head(const unsigned char *b, unsigned h, unsigned n);  /* script.c: sfnt_whole's first */
int sfnt_file(const char *path);  /* script.c: the file maps and sfnt_whole takes it */
extern volatile unsigned cjk_gen; /* script.c: one up each q2-cjk.ttf language.c puts in place */
#define CJK_FONT_BYTES (16 << 20) /* q2-cjk.ttf's most, mapped or copied; a pack's is ~9 MB */
int visual(widget_t *s, int n, int *c, int *frac);
int thumb(const char *src, const char *dst, int w, int h);
int thumb_within(const char *src, const char *dst, int w, int h, unsigned *left);
extern volatile unsigned ff_kills; /* coverflow_art.c: ffmpeg runs killed or never started */
int card_space(const char *dir);
int card_room(const char *dir, unsigned mb, unsigned pct);
int card_mounted(void); /* /proc/mounts has the card (system.c) */
unsigned hash_bytes(unsigned h, const unsigned char *s, unsigned n);
unsigned fnv(unsigned h, const unsigned char *s);
void stop_timer(unsigned *timer), rearm(unsigned *timer, int (*fn)(const void *), unsigned ms);
int return_key(event_t *event, unsigned *timer,
               int (*leave)(const void *)); /* a page's keyup: Return */
int center_press(unsigned *timer, unsigned *at, int (*single)(const void *), int scrubbing);
int config_value(const char *section, const char *key, int n,
                 int def); /* theme_engine.c: a config.ini decimal */
int image_show(widget_t *img, const char *url, unsigned *size);
const char *cover_artist(void *r);
int album_cmp(void *a, void *b), folder_cmp(void *a, void *b);
int track_cmp(void *a, void *b, int folder);
int spoken(const char *path);         /* library_pages.c: under Podcasts or Audiobooks, or an M4B */
int podcast(const char *path);        /* library_pages.c: under Podcasts */
void peq_attach(void);                /* peq_ui.c */
void peq_page_replace(widget_t *old); /* peq_ui.c: the open EQ page closed for a new one */
void peq_presets(widget_t *top);      /* Centre + Return straight to Simple's Presets */
void sound_eq_toggle(widget_t *top);
int sound_eq_close(void); /* 0 while Simple's comparison level still needs releasing */
void shortcut_notice(widget_t *page, const char *text);
/* resume.c: 1 for a change to an app's place. Save once after all the lines in addon.c. */
int ringnav_place(const char *path, int sec);
void ringnav_places_save(void);
/* settings.c: the settings rows pod_rows builds (pods and its Q2POD keys); pod_value(i) is
 * one's value (only rows with a pods entry), read once from config.ini. */
enum {
    POD_CHARGE,
    POD_WAKE,
    POD_ARTIST_CF,
    POD_YEAR_OLD,
    POD_ARTISTS,
    POD_RESUME,
    POD_LOCKCLOCK, /* 1 Large, else Standard */
    POD_ARTIST_AZ,
    POD_VOL_GUARD,
    POD_HOLD_HOME,
    POD_STANDBY,
    POD_BT_LINK,
    POD_CF_SORT,    /* Cover Flow's Sort: coverflow.c's SORT_FILE, not config.ini */
    POD_CF_REFRESH, /* and Refresh Cover Flow, an action */
    POD_EQ_OUTPUT,  /* EQ per Output: the value and key; its row is Advanced EQ's (peq_ui.c) */
    POD_KEYTONE, /* Key Tone and In-Vehicle Mode: stock's bytes and SYSSET keys, as its rows did */
    POD_CARMODE,
    POD_SMART_WIFI,
    POD_COVERMODE, /* Enlarged Album Art and Folder Album Cover: stock's bytes and PLAYSET keys, as
                      its rows do */
    POD_FOLDERCOVER,
    POD_BIG_LIB, /* Display's Fast Navigation: Cover Flow's letters and their half copies
                    (coverflow_thumb.c, lettered, coverflow_halves); off unless the key is 1 */
    POD_PL_CF,   /* Library & Folders' Playlist View: List or Cover Flow, as Artist View */
    POD_SCAN_DURATIONS,
    POD_CF_POSITION,
    POD_HIDE_STREAM, /* Home Screen's Show Streaming / Show Folder (coverflow_home_layout) */
    POD_HIDE_FOLDER,
    POD_REMIND_DAILY, /* System Update's Update Notifications (netupdate_poll) */
    POD_ALBUM_GRID,   /* Library & Folders' Album View: stock's value and PLAYSET key
                         (album_view_toggle) */
    POD_HIDE_APPS,    /* Show in Library switches for Apps, Games, App Store and Hi-Res,
                         Library's rows (home.c ringnav_localmusic) */
    POD_HIDE_GAMES,
    POD_HIDE_STORE,
    POD_HIDE_HIRES,
    POD_BT_RECEIVE, /* Bluetooth's Receive Audio (headset_bt_service; the bluealsa2 launcher) */
    POD_CF_ART_LOG, /* Display's Log Failed Artwork: coverflow_art.c build_art */
    /* Display's Hide Duplicate Albums and Hide Duplicate Songs: coverflow_albums.c album_copies and
     * coverflow_cover_tracks */
    POD_CF_DUP_ALBUMS,
    POD_CF_DUP_SONGS,
    POD_CF_CARDS,   /* Display's Show Action Covers: coverflow.h CARDS, on by default */
    POD_LOCKLAYOUT, /* the Lock Screen's Layout: 1 At a Glance (lock_glance.c), else Default */
    POD_LOCKGROUND, /* At a Glance's Background: 0 Cover Colour, 1 Plain, 2 Blurred Cover */
    POD_LOCKSLIDER, /* At a Glance's Style, stored under the original slider key */
    POD_LOCKRETURN, /* the Lock Screen's Return Unlocks: 1 (default) Return unlocks, 0 nothing */
    POD_LOCKWHEEL, /* At a Glance's Wheel Unlocks: 1 the wheel moves the knob, 0 (default) volume */
    POD_SAMPLERATE, /* Status Bar: show the audio output rate when it fits */
    POD_CROSSFEED,  /* Playback: 0 Off, 1 Low, 2 Medium, 3 High; headphones and Bluetooth only */

    /* Tags & Sorting's Split Artists and Split Genres (tag_split.c) */
    POD_SPLIT_ARTISTS,
    POD_SPLIT_GENRES,
    POD_ALBUM_SKIP, /* Resume & Skip's Album Skip: albumskip.c, off by default */
    POD_DISC_HEADS, /* Tags & Sorting's Disc Headings: discs.c disc_head, on by default */
    POD_TIME24H,    /* Date & Time's 24-Hour: stock's g_time24h_flag (SYSSET TIME24H), clock.c */
    POD_BT_AUTO,    /* Bluetooth's Auto Reconnect (headset_bt_autolink), on unless the key is 0 */
    /* Show in Library: Genres through Upload Scrobbles (home.c
     * ringnav_localmusic); Search, Shuffle, Artists, Albums, Songs, Playlists and Update Library
     * always show. Podcasts and Audiobooks in MEDIA's order. */
    POD_HIDE_GENRES,
    POD_HIDE_ERA,
    POD_HIDE_RATINGS,
    POD_HIDE_ADDED,
    POD_HIDE_RECENT,
    POD_HIDE_PLAYED,
    POD_HIDE_LONG,
    POD_HIDE_PODCASTS,
    POD_HIDE_AUDIOBOOKS,
    POD_HIDE_SCROBBLES,
    POD_ADDED_ALBUMS,
    POD_TIDAL_TITLE,
    POD_NP_ANIM,
    POD_FULL_ONCE, /* Battery & Charging: bypass Charge Limit until unplugged, never saved */
    POD_PRIVATE,
    POD_HIDE_FAV,
    POD_NIGHT_LISTENING, /* Playback: 0 Off, 1 Low, 2 High (night_listening.c) */
    POD_REDUCE_MOTION, /* Appearance: nothing moves by itself (docs/internals.md, Reduce Motion) */
    POD_TITLE_ENDS,    /* Appearance: show both ends of long list titles before they scroll */
    POD_KB_RU,         /* first development builds: seed Extra Layout if it hasn't been set */
    POD_KB_FULL,       /* a key to switch between multi-tap and a letter per key */
    POD_KB_WHEEL,      /* select keys with the wheel */
    POD_KB_LAYOUT,     /* Controls, Keyboard: 0 for the original, 1 for Russian, then the rest */
    POD_WIDTH,
    POD_SURROUND,
    POD_WIDTH_MODE,
    POD_DYNAMICS,
    POD_BLUR,
    POD_CF_BLUR,
    POD_POPUP_BLUR,
    POD_FULL_COVER,
    POD_XFADE_SMOOTH,
    POD_ROOM,
    POD_CONTRAST,
    POD_ALBUM_STRIP,  /* 中文版：Library & Folders 的忽略专辑格式后缀开关 */
    POD_LIBRARY_FILL, /* 中文版：补全封面与歌词（动作，无值无 key） */
    POD_COUNT
};
/* The original ten-percent choices keep their IDs in settings, backups and presets.
 * IDs 11..20 fill the gaps. Only the slider and the picker use consecutive 5% steps. */
enum { WIDTH_NORMAL = 5, WIDTH_STEPS = 21, SURROUND_ON = 1, SURROUND_PAUSED = 2 };
enum { SMART_OFF, SMART_ON, SMART_AUTO, SMART_MODES };
/* A saved preset shares width_mode between Smart Width and the optional Auto bias.
 * Old files have zero in the upper five bits (Keep current), even in Auto. */
enum { PRESET_BIAS_SHIFT = 3 };
static inline int preset_smart(const peq_preset *p) {
    return p->width_mode & ((1 << PRESET_BIAS_SHIFT) - 1);
}
static inline int preset_bias(const peq_preset *p) { return p->width_mode >> PRESET_BIAS_SHIFT; }
static inline int preset_auto(const peq_preset *p) {
    int smart = preset_smart(p);
    return smart ? smart == SMART_AUTO + 1
                 : p->room == ROOM_STUDIO + 1 || p->room == ROOM_SPATIAL + 1;
}
enum { ROOM_MIX_COUNT = WIDTH_STEPS * 2 * DYNAMICS_LEVELS };
extern const char *const room_mix_keys[ROOM_LIMIT];
extern const char *const width_bias_keys[ROOM_LIMIT + 1];
static inline int width_step(int id) { return id < 11 ? 2 * id : 2 * (id - 11) + 1; }
static inline int width_id(int step) { return step / 2 + (step % 2 ? 11 : 0); }
static inline int width_percent(int id) { return 50 + 5 * width_step(id); }
/* A paused room remembers that Crossfeed was turned on last. */
static inline int surround_active(int level, int mode) {
    return mode == SURROUND_ON || (mode == SURROUND_PAUSED && !level);
}
int width_bias(void);
void width_preview(int id);
void width_text(char *text, unsigned size);
const char *width_title(void);
int width_save(void);
int width_editing(void); /* crossfade.c: the slider owns the width until it closes */
void show_smooth_crossfade(int on);

int pod_value(int i);
const char *pod_key(unsigned i);
void pod_rows(widget_t *win, const char *view_name, int first, int n, const char *const *icons);
/* Cover Flow's and Albums' orders (coverflow.c): saved values are these. */
enum { SORT_ALBUM, SORT_ARTIST, SORT_ADDED, SORT_PLAYED, SORT_RANDOM, SORT_RATING, SORT_YEAR };

/* EQ per Output (docs/internals.md#eq-per-output): peq_ui.c swaps the EQ when the output named key
 * ("3.5mm", "4.4mm", "usb", a Bluetooth MAC) takes over; forgetting whose it is ends the following.
 */
void eq_output(const char *key), eq_output_forget(void);
int ringnav_eq_output_toggle(void); /* settings.c: its row's click, 0 when it can't be saved */
const char *eq_preset_output(const peq_preset *p); /* settings.c: a preset's Playback choices */
/* and a card app's (addon_eq.c): p playing, as Apply, else mode (EQ_PEQ, EQ_OFF), as the switch */
const char *eq_set(const peq_preset *p, int mode);
void peq_boot(void); /* clear a previous session's Simple EQ comparison before restoring playback */
extern int peq_chained; /* peq_ui.c: peq_stock_eq ran this boot */
void peq_chain(void);   /* crossfade.c: peq_attach once a connect (ringnav_mode), while playing */
int dsd_path(const char *p); /* crossfade.c: a DSD song's file, by its name */
/* crossfade.c: Mono Audio (0) and Swap L/R (1), as set */
int opt_on(int k);
int mono_off(void);
#define NS_WARM 2000 /* nightshift.c: Night Shift's temperatures, K */
#define NS_COOL 5000
#define NS_STEP 100
#define NS_DEFAULT 3400
/* a wheel tick's minutes; the day's last time is NS_DAY - NS_TICK */
#define NS_TICK 5
#define NS_DAY (24 * 60)
int night_on(void), night_kelvin(void); /* night_on: 0 Off, 1 On, 2 Auto */
/* The two Autos' times, a minute of the day each. i: 0 and 1 Night Shift's From and Until, 2 and 3
 * Light Mode's. auto_within: whether minute is in Night Shift's hours, or with light in Light
 * Mode's. */
int auto_time(int i), auto_within(int light, int minute);
void auto_set(int i, int minute);
/* crossfade.c: the settings that share its slider page, by the ctx their rows open xfade_open with;
 * XFADE_AUTO + i is auto_time(i)'s */
enum {
    XFADE_LENGTH,
    XFADE_WHEEL,
    XFADE_RESUME,
    XFADE_NIGHT,
    XFADE_AUTO,
    XFADE_WIDTH = XFADE_AUTO + 4
};
void light_now(void); /* theme_engine.c: Light Mode's Auto asked again */
void night_set(int on, int kelvin), night_save(void), night_paint(canvas_t *canvas),
    night_clock(int dark);
int clock_night(void); /* theme_engine.c: Night Shift's Auto hours now */
/* coverflow_art.c: a running worker cancelled and joined, its poll timer stopped; 1 if one ran */
int worker_stop(unsigned long thread, int *running, volatile int *cancel, unsigned *timer);
void ringnav_select(widget_t *w, int id, int rows), ringnav_light(widget_t *list, int index);
void ringnav_select_kept(widget_t *w, int id, int rows);
void qm_more_row(widget_t *win, widget_t *view, int at);
int qm_blinking(void);              /* queue_menu.c: the hold menu's blink owns the keys */
int qm_local_queue(void);           /* queue_menu.c: this queue has the hold menu */
int library_scanning(void);         /* coverflow.c: a library scan's thread runs */
int library_count(const char *sql); /* library_lists.c: sql's one number, -1 when it can't be had */
int library_update(void *path, void *drop); /* library_scan.c: scanAllMusicFile's body */
int library_counting(void);                 /* coverflow_home.c: a song count reads songtable */
/* coverflow.c: the library's generation, one up each rewrite (Most Played's too) */
extern volatile unsigned library_gen;
extern unsigned library_failed; /* library_query.c: failed library reads, as albums_made's */
/* durations.c: cache-only reads for Cover Flow; no file probes on the UI thread. */
int duration_seconds(void *song);
const char *duration_text(char *text, unsigned size, void *song);
void durations_scanned(void);  /* a library scan's end, on its thread */
void favourites_scanned(void); /* playlist_repair.c: the same, My Fav repaired after it */
void favourites_again(void);   /* its repair, about to be stopped by a write, goes again */
int thread_lower(int idle);    /* coverflow_loader.c: a worker's nice 19 and its I/O class */
/* coverflow.c: the o32 statx syscall, as demo imports none */
int ringnav_statx(int dirfd, const char *path, int flags, unsigned mask, void *buf);
/* coverflow_albums.c: an album row's tracks */
void *album_tracks_in_order(void *tracks, void *album); /* consumes the album name's tracks */
void *coverflow_album_tracks(void *r);
void *coverflow_cover_tracks(void *r); /* as Cover Flow lists them: Hide Duplicate Songs */
/* coverflow_art.c: qsort's order of unsigned keys; whether key is in keys[0..n), sorted so, and the
 * first there not below it (n for none) */
int key_cmp(const void *a, const void *b);
int has_key(const unsigned *keys, unsigned n, unsigned key);
unsigned key_at(const unsigned *keys, unsigned n, unsigned key);
/* coverflow_albums.c: an album's and an artist's ids, and the length of a path's album folder */
unsigned album_ident(const char *album, const char *album_artist, const char *path);
unsigned album_id(void *r), album_dir(const char *p, int disc), artist_id(const char *name);
/* carousel.c: Cover Flow's glide; navigation.c: its letter */
int carousel_glide(widget_t *w, int goal, unsigned ms, int easing);
void coverflow_letter(widget_t *w, unsigned letter, unsigned now);
void coverflow_letter_hold(widget_t *w, unsigned letter);
/* A letter with this bit is the Year sort's year instead, in its low bits, 0 undated. */
#define CF_YEAR 0x80000000u
/* persistence.c: whole files and fixed-size tables. */
int blob_io(const char *path, const char *tmp, void *buf, unsigned size, int write);
int blob_finish(const char *path, const char *tmp, void *f, int ok);
int blob_load(const char *path, void *buf, unsigned size, unsigned *fails);
#define BLOB_IO(file, buf, write) blob_io(file, file ".tmp", &(buf), sizeof(buf), write)
/* card_theme.c: 1 when path holds these n bytes, read at most max */
int file_holds(const char *path, const void *b, unsigned n, unsigned max);
int clip_within(canvas_t *canvas, int *old, int *clip, int x, int y, int w, int h);
void play_folder(void *dq, int idx, int cls);
/* albumskip.c: q's first song with a file, or q's size when none has one */
unsigned first_on_card(void *q);
int app_urls_play(const char *path); /* tidal.c: a card app's Q2URLS/1 queue, played */
int app_lyrics(const char *id, char *out, unsigned size); /* tidal.c: an app track's .lrc path */
int app_fav(void);         /* tidal.c: Now Playing's heart on an app's streamed song, -1 not one */
void app_fav_load(void);   /* tidal.c: a queue loading clears an app song's heart */
int app_urls_at(void);     /* tidal.c: the song playing's n in a now=1 URL queue playing; -1 none */
int directory(void *path); /* playback.c: toolsLoadDirectory, for staged */
void loop_wait(unsigned ms); /* playback.c: the UI loop's idle, ended early by an input */
void loop_wake(
    void); /* playback.c: ends that idle; any thread's, once its input is where a pass finds it */
#define TIDAL_DIR "/mnt/mmc/.tidal" /* tidal.c's cache, Tidal Downloads' list */
extern unsigned tidal_revision;     /* after a completed save and any cache trimming */
void tidal_clear(void);
void tidal_pause_downloads(void);
int tidal_paused(void);
/* Download All (tidal.c): Tidal Downloads' first row's caption, a press starting or ending it; its
 * once-a-second step (ringnav_sleep); its end (Stop Streaming Services); the row written again
 * (library_lists.c); every transfer ended for USB Storage (ringnav_usbmode) */
void tidal_all(int press, char *out, unsigned size), tidal_poll(void), tidal_all_stop(void),
    tidal_all_show(void), tidal_card_away(void);
/* addon.c: card apps, each a folder .<id> or .q2/apps/<id> holding its manifest q2app, its
 * launcher run, its binary q2-<id> and its icons. addon_scan finds them again (how many rows: a
 * slot's index stays its app's), addon_name, addon_id and addon_icon (an image name: file://… or
 * the shared stream_app) are one's while it is on the card (else 0), addon_slot its slot (else -1),
 * and addon_open its Streaming row's click (ctx: that slot, which a later scan's sort leaves on its
 * app). An app whose q2app says row=library is a row on Library's Apps page
 * (addon_apps) instead: addon_libs (how many, a scan), addon_lib_name and addon_lib_open, its click
 * (ctx: its place by name). addon_forget and addon_quit: the App Store replaces or removes the
 * files of the app in folder dir (".<id>"): asked to end and waited for on the App Store's worker,
 * then, once replaced or removed, forgotten on the UI thread. */
/* Card apps on the card at once, independent of the App Store catalogue. ponytail: a fixed table in
 * .scratch, some 820 bytes a slot with the other files' arrays of APPS_MAX, its pages
 * untouched until a slot is used; an app past the last slot gets no row and nothing says so. A heap
 * table that grows, if a card ever holds more. */
#define APPS_MAX 64
int addon_scan(void), addon_open(void *ctx, event_t *event), addon_hold(widget_t *top);
int addon_games_last(void); /* the card's games as the last addon_scan found them */
const char *addon_name(int a), *addon_id(int a), *addon_icon(int a);
int addon_slot(int a);
const char *addon_slot_id(int i); /* slot i's app's id while it has a row anywhere, else 0 */
int addon_libs(void), addon_lib_open(void *ctx, event_t *event);
const char *addon_lib_name(int k);
int addon_apps(void *ctx, event_t *event), addon_apps_sync(void *win, event_t *event);
void addon_home_rows(widget_t *view, int games);
widget_t *library_row(widget_t *view, const char *icon, int (*click)(void *, event_t *), void *ctx,
                      const char *text, int into);
void list_row_show(widget_t *row, int on); /* home.c: the Library's Apps row, Home's Now Playing */
/* addon.c: System → Network Services rows for apps whose q2app says row=network, as the Library's
 * above: addon_network (how many, a scan), addon_network_name, addon_network_icon,
 * addon_network_open (ctx: its place by name). */
int addon_network(void), addon_network_open(void *ctx, event_t *event);
const char *addon_network_name(int k), *addon_network_icon(int k);
/* addon.c: Power's Boot to, the card's takeover apps by name: addon_takeovers (how many, a scan),
 * then one's id and name. */
int addon_takeovers(void);
const char *addon_takeover_id(int k), *addon_takeover_name(int k);
/* addon.c: the wifi=1 apps (bt 0) or the bt=1 apps (bt 1), for addon_wifi.c's followers: each
 * started (but those the user stopped), each stopped, and the user's stops forgotten. */
void addon_follow_start(int bt), addon_follow_stop(int bt), addon_follow_release(int bt);
void addon_wifi_poll(void);    /* addon_wifi.c: once per addon_poll pass */
void addon_wifi_reread(void);  /* addon_wifi.c: USB storage's card, read again once back */
void addon_playing_poll(void); /* addon_playing.c: once per addon_poll pass */
/* addon.c: a running app's status bar icon, the one its status file's bar= names (bar.png for 1,
 * bar-<word>.png for a word; white, which Light Mode turns to the bar's ink), or 0 */
const char *addon_bar_icon(void);
int addon_bar_width(void);       /* addon.c: that icon's width, 0 for none */
int card_path(const char *path); /* on the card, no ".." segment: what an app or server may name */
int addon_is_icon(const char *name);     /* a card app's Streaming icon, by its file:// name */
int addon_is_bar_icon(const char *name); /* and its status bar icon */
void addon_poll(void), addon_stop(void), addon_paint(widget_t *w, canvas_t *canvas),
    addon_card_away(void);
void addon_forget(const char *dir);
int addon_quit(const char *dir); /* 1 once the app has stopped */
/* addon.c's card games (q2app game=1, or any app whose row=games), Games' rows: how
 * many (a scan), one's name, its press (a game's start over the screen, another app's page: 1 when
 * it runs or opened), whether it is in front (addon_game_front: not behind Now Playing), whether
 * chord_gate leaves Centre to it (addon_game_keys), and ringnav_input's events for it */
int addon_games(void), addon_game_start(int k);
int addon_game_front(void), addon_game_keys(void);
int addon_game_dimmed(void);
int addon_game_audio(
    void); /* a card game with audio=1 runs: the sound and the media keys are its */
int addon_open_app(const char *id); /* Home's Shortcut: the app with this id pressed, -1 none */
const char *addon_name_of(const char *id);
int addon_sorted(int game, int *slots);
void ringnav_hand_over(void); /* resume.c: demo ends for a takeover app (addon.c takeover) */
const char *addon_game_name(int k);
/* games.c: the theme's pop-up for a card game (Q2_POPUP's value), 7 + 6 * 7 + 64 * 7 + 1 bytes at
 * most */
#define POPUP_ENV 512
void popup_env(char *out, unsigned size);
int addon_game_input(event_t *e);
/* where app id's row is, as the screen names it ("Library's Apps"), or 0 for a hidden app */
const char *addon_where(const char *id);
void ringnav_wdt_long(void);   /* system.c: the watchdog's long count for a long pass */
int ringnav_smart_awake(void); /* now_playing.c: Smart Awake (IPOD KEEPLIT) is on */
void library_poll(void); /* addon_library.c: an app's library update request, once per addon_poll */
/* addon_library.c: s's first line ended at its "\n" or "\r\n"; the next line's start */
char *line_end(char *s);
void addon_eq_poll(int slot, const char *id); /* addon_eq.c: app id's EQ request, in its poll */
/* addon_player.c, from addon_poll: a running player=1 app's request (every pass, at most every
 * 30 ms an app), then the state files, kept while such an app runs (on) and removed otherwise */
void addon_player_ask(int slot, const char *id);
void addon_player_poll(int on);
void typing_poll(int on);    /* typing.c: a running input app's keys for the open keyboard */
int addon_player_live(void); /* a player=1 app launched or restarting, as the last pass found */
void addon_player_heart_changed(void);
/* q2spot.c: Q2SPOT/1's framing (docs/librespot.md), which the card apps speak */
int spot_escape(const char *s, char *out, unsigned size);
int spot_put(char *out, unsigned size, const char *s); /* "\t" and s escaped appended */
int spot_reply(char *buf, unsigned len, char **f, int max);
int spot_exchange(const char *path, unsigned wait_ms, unsigned max, char *buf, unsigned len,
                  unsigned *n, volatile int *cancel);
enum { SPOT_OK, SPOT_NOSOCK, SPOT_FAIL }; /* spot_exchange's results */
/* secrets.c: a secrets app's copy of Q2 Pod's logins, on a worker thread only. secrets_get 1 the
 * copy in out, 0 none saved, -1 no answer; secrets_put 1 once read back as put. addon.c: the first
 * app on the card whose q2app says secrets=1 and root=1, its id and name copied (scan: the card
 * read first when no scan has run yet), else 0. */
#define SECRETS_MAX 2048 /* a copy's bytes: six logins of 255 and their keys */
int secrets_get(const char *app, char *out, unsigned max);
int secrets_put(const char *app, const char *body, unsigned len);
int addon_secrets(char *id, char *name, int scan); /* id APP_ID bytes, name 32 */
unsigned curl_save(const void *data, unsigned size, unsigned n, void *file); /* netupdate.c */
/* scrobble.c: a libcurl handle for url, verified with the firmware's CA file */
void *tls_easy(const char *url, long connect_s, long timeout_s);
/* library_lists.c: a card folder's songs played from the card (a card app's local row): a
 * folder opens its list, a file plays its folder from it; album, in track order (by name), else
 * newest first. */
int songs_open(const char *path, const char *title, int album);
void *app_album_songs(const char *dir); /* library_lists.c: a folder's songs by name, for addon.c */
int addon_goto(const char *path, const char *title, int album); /* Go to on a card app's song */
int addon_goes(const char *path);      /* addon.c: Go to on path opens a page */
int addon_scrobbles(const char *path); /* addon.c: not when path's app says scrobble=0 */
int addon_more(void); /* addon.c: Now Playing's ⋯ opens the playing queue's app's page */
void addon_open_id(const char *id); /* a card app's page by its id, hidden or not */
/* airplay.c: the q2-airplay app's side (docs/internals.md#airplay-sender) */
void airplay_poll(void), airplay_end(void);
int airplay_more(widget_t *view); /* whether it added its row */
int airplay_on(void), airplay_lyrics(int *ms);
/* addon.c: a heart's press, appended to the app's fav.log for it to send (docs/librespot.md);
 * addon_fav_path's for a song in a card folder an app's q2app names as favdir, else nothing to do.
 * 0 when the card didn't take it. */
int addon_fav(const char *id, const char *kind, const char *key, int on);
int addon_fav_path(const char *path, int on);
/* addon.c: a URL queue's app started, if it isn't running, before the player asks it for a song
 * (tidal.c app_track): whether it started lately; and whether its socket takes a connection yet */
int addon_wake(const char *id), addon_answers(const char *id);
/* addon.c: whether an app that is running lists id in its q2app's needs= */
int addon_needed(const char *id);
extern unsigned auto_nexts; /* playback.c ringnav_next: tracks that ended by themselves */
int stream_cache(void);     /* settings.c: Streaming's Configuration, a cap of 512 << it MB */
void album_memory(void *r);
void draw_centred(canvas_t *canvas, const unsigned *s, unsigned n, const void *r, unsigned px,
                  unsigned color);
/* bidi_text.c: right-to-left text as AWTK's widgets draw it (visual order, Arabic shaped) */
int bidi_rtl(const unsigned *s, unsigned n);
int bidi_visual(const unsigned *s, unsigned n, unsigned *out);
int lrc_shows(const char *t); /* lyrics.c: t, untimed, has a line its loader shows */
int utf8_text(const char *s); /* xiph.c: valid UTF-8, a 4-byte character too */
void utf8_mend(char *s);      /* xiph.c: s valid UTF-8, the bytes of no whole character gone */
int ringnav_cue_text(char *s, const char *to, const char *from); /* tags.c; s: 512 bytes */
/* Lyrics as lyrics.c's loader reads them: each line's start (ms, LRC_FAR unsynced), the order it
 * came in, its UTF-8 text and its word stamps (A2's <mm:ss.xx>), each the ms a word starts and its
 * byte offset in the text. */
#define LRC_FAR 0x7fffffff
typedef struct {
    int ms;
    unsigned at;
} lrc_mark;
typedef struct {
    int time, at;
    const char *text;
    unsigned mark, marks;
} lrc_line;
/* lyrics.c, iPod: Now Playing's lyrics page, three large lines lit word by word (docs/internals.md#
 * word-timed-lyrics). lyrics_publish takes each load's lines; lyrics_rows turns stock's rows of lrc
 * into the page's (whether it is on, as lyrics_on asks), and lyrics_fit lays them out again at
 * lrc's new width; lyrics_now is the playing position in ms,
 * lyrics_sec its whole second (off the page), lyrics_line the playing line there (-1 before the
 * first), repainting it while page shows; lyrics_paint draws a row's line. */
void lyrics_publish(const lrc_line *l, unsigned n, const lrc_mark *m);
int lyrics_at(widget_t *lrc, int x, int y); /* line start in ms, -1 off a synced line */
int lyrics_rows(widget_t *lrc), lyrics_fit(widget_t *lrc), lyrics_on(widget_t *lrc),
    lyrics_now(void), lyrics_sec(void), lyrics_line(widget_t *lrc, int ms, int page);
void lyrics_paint(widget_t *row, canvas_t *canvas), lyrics_gone(void);
unsigned
accent_tone(int tone); /* iPod: the Accent's ACCENTS column (Minimal's own: MINIMAL_FILL) */
unsigned rgba(unsigned rgb, unsigned alpha);
typedef struct {
    int x, y, w, h;
} rect_t;
void screen_off(void); /* now_playing.c: Centre's release replayed to stock, the screen off */
void vol_set(int v);   /* now_playing.c: an open volume dialog's bar to v */
void theme_pictures_page(widget_t *win); /* theme_pictures.c: Now Playing's slide paged */
/* navigation.c: a rounded box in color, or a square one when the canvas declines to round it */
void fill_box(canvas_t *canvas, rect_t *r, unsigned color, unsigned radius);
void frame_box(canvas_t *canvas, const rect_t *r, unsigned color, unsigned radius);
/* flat.c: the hold menu's card, which Cover Flow's flip panel wears under the flat look: HOLD_FOOT
 * of paper under its rows, and its ring no lower than QM_FOOT (the glass hides 38 px of the
 * screen's corners: the ring is at 39) */
#define HOLD_FOOT 10
#define QM_FOOT 308
void hold_card_flat(canvas_t *canvas, const rect_t *card, int head, int over, int blurred);
/* theme_engine.c: from towards to, j parts of n. const: the result rests on the arguments alone, so
 * clang can keep one call for several, as with navigation.h's pure ones, whose results rest on
 * memory too. */
unsigned mix(unsigned from, unsigned to, int j, int n) __attribute__((const));
/* peq_ui.c: UTF-8 s centred in x, y, w, h */
void caption(canvas_t *canvas, const char *s, int x, int y, int w, int h, unsigned px,
             unsigned color);
/* s's characters into to, at most room - 1 and a 0; how many (lyrics.c; a painter's tr() text) */
unsigned wide_text(unsigned *to, unsigned room, const char *s);
void peq_paint(widget_t *w, canvas_t *canvas);
/* q2spot.c's */
void field(const char *raw, const char *key, char *out, unsigned n);
unsigned long long number(const char *raw, const char *key);
unsigned state_read(const char *path, char *raw, unsigned size);
int pid_of(const char *path);
struct unix_addr { /* sockaddr_un */
    unsigned short family;
    char path[108];
};
int dgram_send(int *sock, const char *path, const char *c, unsigned n);
int hex(char c); /* a hex digit's value, -1 for any other character; headset.c's too */
/* source.c's */
widget_t *label(widget_t *parent, int x, int y, int w, int h, const char *style, int px,
                unsigned color);
void station_stop(void);
void headset_volume_reset(void);
void volume_save_flush(void); /* output_volume.c: a held volume save, written now */
int volume_value(const char *section, const char *key, int def); /* pending level or config.ini */
/* bt_volume.c: output way's saved level, in Max Volume; headset.c: the connected Bluetooth
 * device's volume key, 16 bytes */
int output_volume(int way, int def);
void output_volume_save(void);
void headset_volume_key(char *key);
void btmeta_refresh(void); /* btmeta.c: publish on the next UI pass after a link or track change */
int headset_phone_link(void);
void headset_poll(void), headset_eq_poll(void), headset_manual(void);
int headset_button_test(int code);
void bt_options_poll(void);
/* headset.c publishes one word to Bluetooth settings. Zero means unreported, including for
 * levels (left, right, case), stored as percent plus one. */
typedef union {
    unsigned word;
    struct {
        unsigned char mode, level[3];
    };
} airpods_t;
void airpods_update(airpods_t pods), headset_listen(int mode);
int headset_headphones(void); /* headset.c: Crossfeed's output: Bluetooth or a headphone jack */
void crossfeed_sync(void);    /* crossfade.c: the level demo writes to CROSSFEED_FILE */
int room_unavailable(void);
void night_listening_sync(void); /* and to NIGHT_LISTENING_FILE */
/* media_owner: what holds the output; LOCAL is stock's player, Tidal's queue too */
enum { OWNER_LOCAL = 1, OWNER_STATION = 3, OWNER_SOURCE = 4 };
int media_owner(void), media_playing(void), media_focused(void), media_receiving(void);
/* a headset's keys (headset_command): Linux input codes */
enum {
    HK_PAUSE = 119,
    HK_NEXT = 163,
    HK_PLAYPAUSE = 164,
    HK_PREVIOUS = 165,
    HK_STOP = 166,
    HK_PLAYCD = 200,
    HK_PAUSECD = 201,
    HK_PLAY = 207
};
void media_set_playing(int playing), media_key(unsigned key);
int station_media(unsigned key);
int headset_gain(void);
int station_status(void);
unsigned station_session(void);
void station_set_playing(int playing);
/* source.c: a card app with source=1 as Now Playing's source (OWNER_SOURCE); headset.c's
 * media_yield hands the output over from it */
void source_poll(int slot, const char *id, const char *raw);
void source_open(int slot, const char *name), source_yield(void), media_yield(void);
int source_status(void), source_media(unsigned key, int focused);
const char *addon_source(int slot);          /* running source app in this slot, else 0 */
int source_key(widget_t *top, unsigned key); /* its page's Centre scrub (q2app seek=1) */
int addon_seek(int slot);                    /* addon.c: app slot's q2app says seek=1 */
unsigned source_session(void);
void source_set_playing(int playing);
/* station.c: a source app's list of stations (URL mode) played in q2video -r (OWNER_STATION), and
 * for source.c's Now Playing while it has the keys: the station as a source's status file, its art,
 * its heart (to the app's fav.log) and whether that is set */
void station_poll(void);
void station_card_away(void);
int stations_play(const char *path, const char *id, const char *name);
const char *station_now(char *raw, unsigned n, unsigned long long *at), *station_art(void);
int station_fav(void), station_faved(void);
/* peq_ui.c's T9 edit, named EDIT_NAME: navigation.c's search_key cancels it on Return while its
 * keyboard is up. */
#define EDIT_NAME "q2_edit"
widget_t *edit_create(widget_t *item);
void t9_box(widget_t *page, widget_t *edit,
            const char *tips);        /* classic_pages.c: a search box and its hint */
const char *output_device(char *vol); /* output_volume.c */
void dac_take(void);                  /* output_volume.c */
void player_off(void);                /* output_volume.c */
/* theme_fonts.c: the theme's font for role on w, or stock's */
int theme_font(widget_t *w, int role, int was);
void theme_set_text(widget_t *w, const char *s); /* theme_fonts.c: 换文字并按新文字重算主题字体 */
int font_as(widget_t *w, int face, int px, int role, int was);
void face_states(widget_t *w, const char *face,
                 int px);           /* theme_fonts.c: the face in every label state */
#define FONT_ROW (-2)               /* was: cache the answer in w's own "_font" prop */
void marq_restart(widget_t *row);   /* marquee.c: its title changed, its marquee re-armed */
void list_stop_scroll(widget_t *w); /* navigation.c: its scroll animation stopped */
/* script.c: per-script display (docs/internals.md#themes, Scripts) */
/* w keeps the theme's bold intent where its text fell back to stock's face */
void font_weight_mark(widget_t *w, int bold);
void font_weight_paint(widget_t *w,
                       canvas_t *canvas); /* a marked label's foreground again 1 px right */
int script_face(int face, const unsigned *s, int n, int *px); /* the FONT_* that draws s */
/* canvas text's face, 0: the system font; *px, unless 0: the px to draw it at */
const char *theme_face(const unsigned *s, int n, int *px);
/* A Tamil or Devanagari syllable at s as a language pack's shaped glyph (lyrics.c ly_shape): its
 * code and the characters it takes (*used); s[0] and 1 without one. tamil_font_ready: 1 when the
 * pack's font has Tamil's. */
int tamil_font_ready(void);
unsigned tamil_cluster(const unsigned *s, unsigned n, unsigned *used);
unsigned devanagari_cluster(const unsigned *s, unsigned n, unsigned *used);
/* 1 for a character lyrics break a line beside and time as three: CJK ideographs, kana, Hangul
 * and full-width forms. */
static inline int script_cjk(unsigned c) {
    return (c >= 0x2e80 && c < 0xa000) || (c >= 0xac00 && c < 0xd7b0) ||
           (c >= 0xff00 && c < 0xfff0);
}
/* c's capital for Minimal's small capitals: Unicode's simple capital of each letter of ASCII,
 * Latin-1 and Latin Extended-A but µ and ſ, of ơ ư, Cyrillic and Vietnamese's letters with tone
 * marks; anything else (Greek too) is c. ponytail: checked on stock V1.36's font after font_letters
 * (tools/build.py): where it has the small letter it has the capital (of Cyrillic from U+0492 it
 * has neither case); a new base font, or a new range here, needs the same check: a capital the font
 * lacks draws nothing. */
unsigned script_upper(unsigned c);
void bar_title_sync(widget_t *win); /* status_bar.c: Classic's bar title names win */
void bar_title_name(widget_t *win); /* status_bar.c: names win by its name, on top or not */
void np_mark_add(widget_t *const *image, unsigned n); /* np_marks.c: the flat look takes them */
int np_centred(void); /* np_centred.c: the open Now Playing is Centred's */
/* now_playing.c: Classic's sources' Now Playing, laid out as the local page, 0
 * under the other themes; Classic's bar on a canvas (its scrub cue with mark), 0 where none. */
int stream_ipod(widget_t *art, widget_t *const text[4], widget_t *elapsed, widget_t *remain,
                widget_t *bar, widget_t *heart);
/* np_bar.c: Classic's times and bar fitted to a track sec long. Not in a paint. */
void ipod_times(widget_t *elapsed, widget_t *remain, widget_t *bar, int sec);
int ipod_bar(canvas_t *canvas, int x, int y, int bw, int on, int mark, int blur);
/* navigation.c's and clock.c's painters for Classic's info screen (lockscreen.c); colours are
 * final. */
typedef struct {
    unsigned rgb;       /* 0xRRGGBB */
    short r;            /* a disc's radius in tenths of the -50..50 box; 0: pts */
    unsigned char n;    /* pts */
    unsigned char hand; /* 1 the hour's angle, 2 the minute's */
    short pts[5][2];    /* tenths, pointing at 12 */
} clock_part_t;
void paint_clock(widget_t *w, canvas_t *canvas, int x, int y, int size, const char *art, int h,
                 int m, const clock_part_t *parts, int n);
void paint_page(widget_t *w, canvas_t *canvas, int y);
void paint_art(widget_t *w, canvas_t *canvas, const char *name, int x, int y);
void paint_bar(widget_t *w,
               canvas_t *canvas); /* classic_pages.c: the status bar, on a window over it */
int bar_title_x(void);
int bar_title_y(void);
void paint_tray(canvas_t *canvas, int x, int y, int w, int h);
void text_shadow(canvas_t *canvas, const char *face, const unsigned *s, const void *r, unsigned px,
                 unsigned alpha);
void final_text(canvas_t *canvas, const char *face, const unsigned *s, const void *r, unsigned px,
                unsigned color);
unsigned bar_battery_key(void);
int clock_minutes(void), bar_status(void);
void slider_label(widget_t *w, int x, int y, int ww, int h, int px, const char *face);
void text_ink(widget_t *w, unsigned color, int n); /* a label's final 0xAARRGGBB, in either half */
void slider_number(widget_t *label), slider_tray_dirty(widget_t *page),
    slider_centre_hint(widget_t *page, int night);
void switch_row(widget_t *win, widget_t *view); /* the toolbar's, as a row */
void stock_more_speed(widget_t *win);
void stock_more_into(widget_t *win);
/* lockscreen.c: ringnav_input's lock screen events, 1 taken; Layout's row was clicked; a label's
 * face (0 the system font) at px, set again only when it changes; a battery percent's ink at
 * alpha a, the bar's charging colour while charging */
int lockscreen_input(widget_t *wm, event_t *e);
void lockscreen_layout_turned(widget_t *win);
void lock_face(widget_t *w, const char *face, int px);
void lock_battery_ink(widget_t *w, unsigned a);
/* A decoded 32-bit cover: the row holds every pixel and the last row's end fits a
 * signed byte offset on the Q2. Padding after the pixels is fine. */
static inline int cover_rows_fit(unsigned w, unsigned h, unsigned stride, unsigned limit) {
    return w && h && w <= limit && h <= limit && stride >= 4 * w && stride <= 0x7fffffffu / h;
}
static inline int cover_rows(unsigned w, unsigned h, unsigned stride) {
    return cover_rows_fit(w, h, stride, 4096);
}
/* cover_blur.c */
enum { BLUR_LOCK, BLUR_PAGE, BLUR_HOME, BLUR_SHELF, BLUR_POPUP };
#define BLUR_SHELF_H 208 /* first plain row at the foot of the shelf */
void *home_blur(widget_t *win);
widget_t *bar_page(widget_t *top);
void *bar_blur(widget_t *win, widget_t *playing);
void bar_background_changed(void);
void *playing_blur(void);
int blur_circle(canvas_t *canvas, void *image, int x, int y, int size);
unsigned cover_tone(unsigned avg);
/* The panel takes 16-bit pixels (lcd_h0209s.ko sets it up with 3A 55): 5 bits of red and blue, 6 of
 * green. A plain fade shows as stripes there, and a grey one changes tint at each, as the three
 * step at different places. So each pixel is one of the two nearest levels the panel has, in an
 * ordered 4 x 4 pattern: copy such an image pixel for pixel, as stretched, the pattern shows.
 * v is the channel, 0 to 255, in 1/65536. */
static inline unsigned panel_level(unsigned v, int green, int x, int y) {
    static const unsigned char bayer[4][4] = {
        { 0, 8, 2, 10 }, { 12, 4, 14, 6 }, { 3, 11, 1, 9 }, { 15, 7, 13, 5 }
    };
    unsigned q = (v / 255 * (green ? 63 : 31) + (2u * bayer[y & 3][x & 3] + 1) * 2048) >> 16;
    return green ? q << 2 | q >> 4 : q << 3 | q >> 2;
}
/* A plain 0xRRGGBB as the panel shows it. */
static inline unsigned panel_plain(unsigned rgb) {
    return (rgb & 0xf8fcf8) | (rgb >> 5 & 0x070007) | (rgb >> 6 & 0x000300);
}
int cover_blur(void **out, const unsigned char *data, const unsigned char *o, unsigned w,
               unsigned h, unsigned stride, int kind);
void blur_draw(canvas_t *canvas, void *image, int x, int sy, int w, int h);

/* now_playing.c */
unsigned np_art_key(void);    /* the playing track and its cover file, 0 none */
unsigned np_titles_key(void); /* the title and artist the two windows draw */
/* navigation.c: a row lit again after its list was rebuilt */
void ringnav_keep_row(widget_t *row);
/* lock_glance.c: At a Glance's lock window, from lockscreen.c; a wheel tick with Wheel Unlocks on
 */
void glance_init(widget_t *win, widget_t *img, int picture, void *full);
void glance_poll(void), glance_cover(widget_t *cover);
int glance_paint(widget_t *w, canvas_t *canvas);
int lockscreen_touch(widget_t *wm, event_t *e, unsigned type);
int glance_wheel(widget_t *wm, unsigned type, unsigned key);
void info_poll(void);          /* lockscreen.c: the lit lock screen's song lines and timers */
int xfade_page(widget_t *top); /* crossfade.c */
int ipod_battery(void);        /* theme_engine.c: IPOD BATTERY, 0 Icon, else a percentage */
int title_gone(void *w, event_t *event); /* status_bar.c: forgets a title source that went */
int bar_title_fits(widget_t *label);     /* label's text fits the bar's title box */
int ipod_light(void);                    /* theme_engine.c: Light Mode */
/* flat.c: the page's ground and text, 0xRRGGBB, black and white unless the flip is on */
unsigned flat_page(void), flat_page_ink(void);
unsigned unflip(unsigned v); /* theme_engine.c: the grey Light Mode's flip turns into v */
int ipod_square_art(void);   /* navigation.c: Classic, and Modern under Square */
/* card_rules.c: a card theme's rules for a page, on its window as it opens */
enum { CARD_PLAYING, CARD_LOCK, CARD_HOME };
void card_rules_apply(widget_t *win, int page);
unsigned card_lyric_ink(void);
int card_lyric_margin(void);
unsigned card_rules_visualizer(rect_t *r, int h);
/* and Home's, for coverflow_home.c, which reads card_home first (CARD_HOME_ROWS: a Home row's rule,
 * CARD_HOME_ART: homeart names a JPEG) */
enum { CARD_HOME_ROWS = 1, CARD_HOME_ART = 2 };
extern int card_home;
void card_rules_home(widget_t *list);
unsigned card_rules_art(const char **cover, unsigned key);
#define SPOT_GREY 0xffaaaaaau
void toast(const char *text); /* navigation.c */
/* playlists.c: a confirm whose second cell says verb; tray 1 the row action's tray, 0 the page; a
 * newline in text starts its second line */
int confirm_active(void);
int confirm_over(const char *text, const char *verb, int tray);
/* language.c: Q2 Pod's English in the language picked (the same pointer when it has no line; a
 * format keeps its checks), N_ marking a static table's English for the pack's list (translated
 * where it is shown), and the card's languages kept in step */
const char *tr(const char *en) __attribute__((format_arg(1)));
/* language.c: a key's text, as a label's tr_text shows it */
const char *tr_key(const char *key);
#define N_(en) en
void language_sync(void);
int language_pack(const char *dir);
void language_removed(void);
static inline const char *dse_preset_name(int room) {
    return room == ROOM_STUDIO ? "Studio" : room == ROOM_SPATIAL ? "Spatial" : tr("Off");
}
static inline const char *smart_width_name(int mode) {
    return mode == SMART_AUTO ? tr("Auto") : mode == SMART_ON ? tr("On") : tr("Off");
}
static inline const char *dynamics_name(int level) {
    if (level == DYNAMICS_AUTO) return tr("Auto");
    return level ? tr_key(level == 1 ? "gain_low" : "gain_high") : tr("Off");
}
/* Off, Auto, Low, High. Preserve the original numeric IDs.
 * Presets also have Keep current (-1). */
static inline int next_dynamics(int level, int preset) {
    if (level == 0) return DYNAMICS_AUTO;
    if (level == DYNAMICS_AUTO) return 1;
    if (level == 2) return preset ? -1 : 0;
    return level + 1;
}
/* An installed theme, the card's .q2/themes/<id> (theme_pick.c), for the App Store's worker: the
 * pick's copies taken again after id's install or update, and gone after id's remove, while id is
 * the pick, each answering the toast that says so (0 when id isn't the pick); a theme.txt line's
 * words (card_theme.c: "version ", the update check's). THEME_LEVEL: the theme file's lines and
 * files this firmware reads, 1 name, version and base, 2 level 2's colour lines, 3 the fonts
 * (theme_fonts.c), 4 the pictures (theme_pictures.c), 5 collections, 6 bundled modes
 * (theme_pick.c).
 */
#define THEME_LEVEL 6
#define TV_MAX 16 /* variants in a collection, including its default */
int theme_package_ok(const char *folder, const char *bundle);
const char *theme_sync(const char *id);
const char *theme_removing(const char *id);
int card_theme_words(const char *text, const char *key, char *to, unsigned max);
enum { HOME_MARK_DEFAULT, HOME_MARK_DOT, HOME_MARK_CHEVRON, HOME_MARK_NONE, HOME_MARK_PROMPT };
int card_theme_home_mark(void);
int card_theme_raised(void);
int card_theme_glass(void);
/* Compact's glass menus start 10 px below the 26 px bar. Eight whole rows end at y 292. */
enum {
    GLASS_MENU_TOP = 10,
    GLASS_MENU_ROW = 32,
    GLASS_MENU_H = 8 * GLASS_MENU_ROW,
    GLASS_MENU_INSET = 24,
    GLASS_MENU_TEXT = 36
};
static inline int compact_glass(void) {
    return card_theme_glass() && theme()->page_row == GLASS_MENU_ROW;
}
/* glass.c, shared with Split Home */
void glass_art(canvas_t *canvas, void *image, const rect_t *r, int home);
int card_theme_menu_backdrop(void);
/* stock's T9 as it loads: a Chinese pack's starts in pinyin */
void language_keyboard(widget_t *kb);
void kb_cursor(widget_t *kb); /* kb_cursor.c: a held space bar slides the cursor */
/* The firmware's own card folders, .<each>, never a card app's: the App Store lists no app by one
 * (a remove deletes .<id> whole), and a q2app in one is no manifest (valid_id). Then its own files
 * in /tmp, q2-<each>, which an app of that id would take for its pid file (addon.c). */
#define CARD_RESERVED                                                                              \
    "coverflow", "downpic", "q2", "sldp", "tidal", "art-file", "bt", "log", "player", "playing",   \
        "scan-file"
/* addon.c: includes formerly allowed ids, for saved data. */
int app_id_spelling(const char *s);
int valid_id(const char *s); /* addon.c: a card app's id */
#define NEEDS_MAX 4          /* the most apps a card app's q2app needs= may name */
#define QR_RAW 1536          /* an app's status file as far as it is read (addon.c, source.c) */
/* addon.c: raw's needs= ids, how many (16: its APP_ID) */
int needs_ids(const char *raw, char ids[][16]);
/* smart_wifi.c: its radio woken, 1 while its link comes up; its radio off; an action
 * held for that link (fn(ctx, 0) once it is up, if page, or any page when 0, is still in use) */
int smart_wifi_wait(void), smart_wifi_off(void);
int smart_hold(int (*fn)(void *, event_t *), void *ctx, const char *page);
int need_link(int (*fn)(void *, event_t *),
              void *ctx); /* smart_hold, else "Connect to Wi-Fi first" */
/* the work smart_wifi.c keeps the radio on for: scrobble.c's, tidal.c's, addon.c's, netupdate.c's
 * and onlinematch.c's */
int scrobble_busy(void), tidal_busy(void), addon_running(void), netupdate_busy(void),
    album_lyrics_busy(void);
int addon_offline(void);               /* addon.c: the card app's page open is a wifi=0 app's */
int addon_wifiplay(void);              /* addon.c: music playing, a wifiplay=1 app on the card */
int addon_wifi_hold(void);             /* addon.c: launched app holding Wi-Fi via .state */
void netupdate_poll(void);             /* power_poll: a newer release told on Home (netupdate.c) */
const char *coverflow_sort_name(void); /* coverflow.c */
void coverflow_home_layout(void);      /* coverflow_home.c: Home laid out for its HOME and rows */
void ringnav_sort_key(char *s);        /* name_sort.c: a name made to sort without its article */
void coverflow_sort_step(void), coverflow_refresh_art(void), coverflow_inks(void);
void coverflow_card_away(void); /* coverflow.c: USB storage ends its art build */
void coverflow_clean_end(void); /* coverflow_art.c: a clean end mid-build strikes no album */
/* Playlists as Cover Flow: coverflow.c's covers of lists (p_deque_playlist), 0 when it has none,
 * its centred playlist (a cover's hold) and its close of the covers; playlists.c's open of playlist
 * cd_num from its row on the Playlists page win under them, its index in the live list, and New
 * Playlist (edit 0), Select Playlists… (1) or Import Playlists (2) on that page. */
int coverflow_playlists(void *lists);
int coverflow_playlist_queue(void); /* the queue a playlist's cover played, no load since */
void *coverflow_playlist(widget_t *page);
widget_t *coverflow_playlists_close(void);
void playlist_open(widget_t *win, int cd_num);
unsigned playlist_index(void *lists, int cd_num);
void playlists_edit(int edit);
int rockbox_available(void); /* theme_engine.c: a regular Rockbox binary on the card */
/* IPOD SHORTCUT's stored values, in tools/theme.py's order, a new one last. APP: the card app IPOD
 * SHORTCUT_APP names; PLAYLISTS: the default; OLD_APP: an older build's (settings_read); NONE: no
 * Shortcut row on Home; RATED_ARTISTS: Ratings → Artists; SLEEP: Power's Sleep Timer page */
enum {
    SHORTCUT_APP,
    SHORTCUT_ARTISTS,
    SHORTCUT_ALBUMS,
    SHORTCUT_FAVOURITES,
    SHORTCUT_RATED_ALBUMS,
    SHORTCUT_SHUFFLE,
    SHORTCUT_GAMES,
    SHORTCUT_PLAYLISTS,
    SHORTCUT_PODCASTS,
    SHORTCUT_AUDIOBOOKS,
    SHORTCUT_OLD_APP,
    SHORTCUT_NONE,
    SHORTCUT_RATED_ARTISTS,
    SHORTCUT_SLEEP
};
/* Pinned App has its own destinations. Only PIN_APP names a card app. */
enum { PIN_APP, PIN_APPS, PIN_GAMES, PIN_STORE, PIN_NONE };
int pinned_target(void);
const char *pinned_name(int target);
int page_keyup(void *ctx, event_t *event); /* navigation.c: Return leaves a payload page */
int ringnav_localclass(int cls);           /* library_pages.c: load_localclass_list's hook */
int shelf_open(void *ctx, event_t *event); /* netupdate.c: Library's App Store page */
void shelf_tab(int tab); /* netupdate.c: the App Store's open tab, 0 Apps, 1 Games, 2 Themes */
/* app_store.c: the App Store's tabs (Era's too, n of names, 2 or 3) and rows, drawn in
 * ringnav_paint (store_paint); Previous and Next step through the tabs (store_tabs_key) */
#define STORE_ICON 40
#define STORE_COLS 8
widget_t *store_tabs(widget_t *page, widget_t *view, const char *const *names, int n,
                     void (*pick)(int));
int store_tabs_key(widget_t *top, unsigned key);
void store_tabs_set(widget_t *strip, int tab, const int *updates);
void store_state(widget_t *item, int state);
void store_paint(widget_t *w, canvas_t *canvas);
const char *shelf_busy(void);   /* netupdate.c: the app folder a job replaces */
const char *shelf_moving(void); /* netupdate.c: the app folder deleted or moved into */
void album_lyrics_stop(void);   /* onlinematch.c: Download Album Lyrics before USB storage */
/* setup.c: the Language screen follows the pack's install. */
void setup_languages(int failed);
/* netupdate.c: Setup's language pack, started, and its stage while it runs */
const char *shelf_languages(int start, char *s);
/* netupdate.c: path's type bits (st_mode & 0170000), 0 when it is missing */
unsigned file_mode(const char *path);
/* netupdate.c: a restart held while a job writes the card (1, the user told to wait), and a clean
 * end's wait for the job, cancelled */
int shelf_hold_restart(void);
void shelf_settle(void);
void netupdate_card_away(void); /* USB storage pauses the download and keeps the part */

int lib_db_open(void **db, const char *pragmas); /* playlists.c: open the library database */
int ringnav_m3u_parse(const char *path); /* playlists.c: stock's parser with a bounded path */
/* mp3_gapless.c: MPEG tables and a Layer III frame's bytes, shared with peq_player.c's frame checks
 */
extern const unsigned short mp3_rates[3], mp3_kbps[2][15];
unsigned mp3_frame_bytes(unsigned version, unsigned br, unsigned hz, unsigned pad);

/* 2038 (docs/internals.md#2038). glibc 2.28's time() truncates the kernel's 64-bit seconds to 32
 * bits, so read unsigned it is right until 2106; -1 still means it failed. */
static inline long long wall_time(void) {
    long t = time((void *)0);
    return t == -1 ? -1 : (long long)(unsigned long)t;
}
/* A wall time before this (2020-09-13) is a clock never set: scrobbling's test, Battery History's.
 */
#define CLOCK_SET 1600000000u

#endif
