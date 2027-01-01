/* iPod Now Playing's fourth page (docs/ipod.md#visualizer): the music as heard, read from
 * hciplayer's tap (peq.h), in one of six styles after Rockbox's FFT, Oscilloscope and VU Meter
 * plugins, Apple's radial spectrum, pulsr's ridge and a contour map; a tap moves to the next
 * style. */
#include "peq.h"
#include "offsets.inc"

/* clang-format off */
#define VIS_N 1024           /* frames each frame analyses */
#define VIS_HALO 64          /* log-spaced bands, 40 Hz to 16 kHz: the Halo's bars, pairs the spectrum's */
#define VIS_X 16             /* tools/ipod.py NP_MARGIN */
#define VIS_W (375 - 2 * VIS_X) /* the widest page's drawing, its buffers' size */
#define PAGE_W (vz.w - 2 * VIS_X) /* drawing width inside the slide's margins */
#define VIS_H 186            /* tools/ipod.py NP_SLIDE_H, the page's height, from the lyrics' top */
#define VIS_ROWS 20          /* the Pulsar's lines, a tick each */
#define VIS_REST_MS 1500     /* after the last sound, until all is at rest; a style's name shows as long */
#define SCOPE_MAX 100        /* the Oscilloscope takes a sample this big as silence: a loud song peaks near 1 */
#define CONTOUR_LINES 18     /* the contour's ridgelines */
#define CONTOUR_STEP 10      /* px between a ridgeline's points */
#define CONTOUR_N ((VIS_W - 1) / CONTOUR_STEP + 2) /* its points: every step and the right edge */
/* clang-format on */
#define TAU 6.2831853f
/* The Pulsar's lines rise over the 24 dB under a running peak, as pulsr's do: the peak jumps to the
 * loudest band, falls 6 dB a second and never under 40 dB below a full-scale sine, and full height
 * is 2 dB over it, so a quiet recording rises as a loud one does. */
#define RIDGE_SPAN (24.0f / VIS_FLOOR_DB)
#define RIDGE_ROOM (2.0f / VIS_FLOOR_DB)
#define RIDGE_FALL (6.0f / VIS_FLOOR_DB)       /* a second */
#define RIDGE_LOW (1 - 40.0f / VIS_FLOOR_DB)   /* the peak's least */
#define RIDGE_TILT (2 * 0.135f / VIS_FLOOR_DB) /* 2 dB an octave, 0.135 a band */
enum { SPECTRUM, SCOPE, METERS, HALO, PULSAR, CONTOUR, STYLES };

static struct {
    float re[VIS_N], im[VIS_N], pcm[VIS_N][2], hann[VIS_N]; /* hann[VIS_N / 2] is 0 until filled */
    float level[VIS_HALO], peak[VIS_BARS], fall[VIS_BARS], wave[2][VIS_W], vu[2], spin, bass,
        top; /* top: the Pulsar's running peak */
    unsigned held[VIS_BARS], lit[2], bin_rate;
    int w;                 /* the page's width (visualizer_attach) */
    int bin[VIS_HALO + 1]; /* each band's first FFT bin at bin_rate */
    float ridge[VIS_ROWS][VIS_HALO];
    int row; /* the newest line in ridge */
#ifndef PEQ_HOST
    widget_t *win, *slide, *page, *art, *cover;
    vis_tap *tap;
    unsigned timer, last, named, heard; /* heard: the last tick with audio */
    unsigned retry;                     /* a paint missed while not settled looks again (look) */
    int ox, oy,
        page_x; /* the slide area in the window; the page's canvas x there as last painted */
    int inset;  /* the drawing's, independent of the slide's origin while swiping */
    unsigned ink;
    int style;
    int quiet; /* at rest (not playing, nothing heard), the style's name gone, as last ticked: the
                * track's name shows, and its change repaints */
#endif
} vz __attribute__((section(".scratch")));

/* The contour's kick: the bass's last three levels, and the lift its rises give, which falls away
 * in a quarter second; then its frame: each point's y and its height's shade, 0 to 5. */
static struct {
    float last[3], kick;
    float ridge[CONTOUR_LINES][CONTOUR_N];
    unsigned char shade[CONTOUR_LINES][CONTOUR_N];
} cz __attribute__((section(".scratch")));

/* In-place radix-2 FFT of n complex values, n a power of two. */
static void fft(float *re, float *im, int n) {
    for (int i = 1, j = 0; i < n; ++i) {
        int bit = n >> 1;
        for (; j & bit; bit >>= 1) j ^= bit;
        j ^= bit;
        if (i < j) {
            float t = re[i];
            re[i] = re[j];
            re[j] = t;
            t = im[i];
            im[i] = im[j];
            im[j] = t;
        }
    }
    for (int len = 2; len <= n; len <<= 1) {
        float wr = cosf(TAU / len), wi = -sinf(TAU / len);
        for (int i = 0; i < n; i += len) {
            float cr = 1, ci = 0;
            for (int k = i; k < i + len / 2; ++k) {
                float tr = re[k + len / 2] * cr - im[k + len / 2] * ci,
                      ti = re[k + len / 2] * ci + im[k + len / 2] * cr;
                re[k + len / 2] = re[k] - tr;
                im[k + len / 2] = im[k] - ti;
                re[k] += tr;
                im[k] += ti;
                float t = cr * wr - ci * wi;
                ci = cr * wi + ci * wr;
                cr = t;
            }
        }
    }
}

/* level[VIS_HALO]: each band's loudest bin of the Hann-windowed mono mix of VIS_N frames at rate, 0
 * at VIS_FLOOR_DB below a full-scale sine to 1 at it. */
void vis_bands(const float (*pcm)[2], unsigned rate, float *level) {
    if (!vz.hann[VIS_N / 2]) /* the window, once */
        for (int i = 0; i < VIS_N; ++i)
            vz.hann[i] = 0.25f - 0.25f * cosf(TAU * i / (VIS_N - 1)); /* with the mono mix's 1/2 */
    for (int i = 0; i < VIS_N; ++i) {
        vz.re[i] = (pcm[i][0] + pcm[i][1]) * vz.hann[i];
        vz.im[i] = 0;
    }
    fft(vz.re, vz.im, VIS_N);
    if (vz.bin_rate != rate) {
        for (int b = 0; b <= VIS_HALO; ++b)
            vz.bin[b] = (int)(40 * pow(400, (double)b / VIS_HALO) * VIS_N / rate + 0.5);
        vz.bin_rate = rate;
    }
    for (int b = 0; b < VIS_HALO; ++b) {
        int lo = vz.bin[b], hi = vz.bin[b + 1];
        float m = 0;
        for (int k = lo; k < (hi > lo ? hi : lo + 1) && k < VIS_N / 2; ++k) {
            float p = vz.re[k] * vz.re[k] + vz.im[k] * vz.im[k];
            if (p > m) m = p;
        }
        /* A full-scale sine peaks at N / 4 under the Hann window. */
        float v = m > 0 ? 1 + (float)decibels(m * 16 / ((float)VIS_N * VIS_N)) / VIS_FLOOR_DB : 0;
        level[b] = v < 0 ? 0 : v > 1 ? 1 : v;
    }
}

static float bar(int i) { return (vz.level[2 * i] + vz.level[2 * i + 1]) / 2; }

/* Where the Pulsar draws band b, 0 to 1 across: pulsr's axis, the bass and mids given more room. */
static float axis(int b) { return (float)pow((double)b / (VIS_HALO - 1), 0.75); }

/* VU position 0 to 1 of a level in VU (dB): proportional to voltage, +3 at the end, as the meter's
 * scale. */
static float vu_at(float vu) { return (float)pow(10, (vu - 3) / 20); }

void vis_reset(void) {
    /* An inactive style has no fresh history; start it at rest, including while paused. */
    memset(vz.level, 0, sizeof vz.level);
    memset(vz.peak, 0, sizeof vz.peak);
    memset(vz.wave, 0, sizeof vz.wave);
    memset(vz.vu, 0, sizeof vz.vu);
    memset(vz.lit, 0, sizeof vz.lit);
    memset(vz.ridge, 0, sizeof vz.ridge);
    vz.bass = vz.top = 0;
    cz.last[0] = cz.last[1] = cz.last[2] = 1;
    cz.kick = 0;
}

static void spectrum_caps(float dt, unsigned now) {
    for (int i = 0; i < VIS_BARS; ++i) {
        if (bar(i) >= vz.peak[i]) {
            vz.peak[i] = bar(i);
            vz.fall[i] = 0;
            vz.held[i] = now + VIS_HOLD_MS;
        } else if ((int)(now - vz.held[i]) > 0) {
            vz.fall[i] += VIS_GRAVITY * dt;
            vz.peak[i] -= vz.fall[i] * dt;
            if (vz.peak[i] < bar(i)) vz.peak[i] = bar(i);
        }
    }
}

/* A new line: the bands, tilted to the treble, over the RIDGE_SPAN under the running peak and
 * squared, tapered to flat over each end's 22% by a raised cosine. A silent band stays flat. */
static void pulsar_line(float dt) {
    float *line = vz.ridge[vz.row = (vz.row + 1) % VIS_ROWS], top = vz.top - RIDGE_FALL * dt;
    for (int b = 0; b < VIS_HALO; ++b)
        if (vz.level[b] + RIDGE_TILT * (b - 31.5f) > top)
            top = vz.level[b] + RIDGE_TILT * (b - 31.5f);
    vz.top = top = top < RIDGE_LOW ? RIDGE_LOW : top;
    float low = top + RIDGE_ROOM - RIDGE_SPAN;
    for (int b = 0; b < VIS_HALO; ++b) {
        float x = axis(b), edge = (x < 1 - x ? x : 1 - x) / 0.22f,
              v = vz.level[b] ? (vz.level[b] + RIDGE_TILT * (b - 31.5f) - low) / RIDGE_SPAN : 0;
        v = v < 0 ? 0 : v > 1 ? 1 : v;
        line[b] = v * v * (edge < 1 ? 0.5f - 0.5f * cosf(TAU / 2 * edge) : 1);
    }
}

/* A kick is the bass's rise, unsmoothed, 40 to 120 Hz, over the lowest of its last three
 * frames, so an attack two or three frames share counts whole: 8.5 dB is a full lift
 * (levels span VIS_FLOOR_DB). Under -15 dB it fades out, so quiet music kicks less, and a
 * held bassline lifts nothing. It lifts at once and falls away in about a quarter second. */
static void contour_kick(const float *target, float dt) {
    float raw = 0;
    for (int b = 0; b < 12; ++b) raw += target[b] / 12;
    float floor = cz.last[0];
    for (int i = 1; i < 3; ++i)
        if (cz.last[i] < floor) floor = cz.last[i];
    float gate = (raw - 0.35f) / 0.4f, hit = (raw - floor) * VIS_FLOOR_DB / 8.5f,
          fall = cz.kick * (1 - dt * 5) - dt * 1.5f;
    hit *= gate < 0 ? 0 : gate > 1 ? 1 : gate;
    hit = hit > 1 ? 1 : hit;
    cz.last[2] = cz.last[1];
    cz.last[1] = cz.last[0];
    cz.last[0] = raw;
    cz.kick = hit > fall ? hit : fall;
    if (cz.kick < 0) cz.kick = 0;
}

/* Only the visible style consumes analysis work; scope and meters do not need an FFT. */
void vis_analyze(int style, unsigned rate, float dt, unsigned now) {
    float target[VIS_HALO] = { 0 };
    if (style == SPECTRUM || style == HALO || style == PULSAR || style == CONTOUR) {
        if (rate) vis_bands(vz.pcm, rate, target);
        for (int b = 0; b < VIS_HALO; ++b) {
            float fall = vz.level[b] - VIS_DECAY * dt;
            vz.level[b] = target[b] > vz.level[b] ? vz.level[b] + (target[b] - vz.level[b]) * 0.6f
                          : target[b] > fall      ? target[b]
                                                  : fall;
        }
    }
    if (style == SPECTRUM) spectrum_caps(dt, now);
    if (style == SCOPE) {
        int at = 0;
        for (int i = 1; rate && i < VIS_N - VIS_W && !at; ++i)
            if (vz.pcm[i - 1][0] + vz.pcm[i - 1][1] < 0 && vz.pcm[i][0] + vz.pcm[i][1] >= 0) at = i;
        for (int ch = 0; ch < 2; ++ch)
            for (int i = 0; i < VIS_W; ++i) {
                /* A damaged float file's samples can be any size, or no number. Those are silence:
                 * stock's vgcanvas would make room for a line all the way to one far off the page.
                 */
                float v = vz.pcm[at + i][ch];
                vz.wave[ch][i] = !rate                            ? vz.wave[ch][i] * 0.8f
                                 : __builtin_fabsf(v) < SCOPE_MAX ? v
                                                                  : 0;
            }
    }
    if (style == METERS)
        for (int ch = 0; ch < 2; ++ch) {
            float sum = 0, peak = 0;
            for (int i = 0; rate && i < VIS_N; ++i) {
                float v = vz.pcm[i][ch];
                sum += v * v;
                if (__builtin_fabsf(v) > peak) peak = __builtin_fabsf(v);
            }
            float to = sum > 0 ? vu_at((float)decibels(sum / VIS_N) - VIS_VU_REF_DB) : 0;
            vz.vu[ch] += ((to > 1 ? 1 : to) - vz.vu[ch]) * dt / (dt + 0.065f);
            if (peak >= (float)pow(10, VIS_LED_DB / 20.0)) vz.lit[ch] = now + VIS_HOLD_MS;
        }
    if (style == HALO || style == CONTOUR) {
        float bass = (vz.level[0] + vz.level[2] + vz.level[4] + vz.level[6]) / 4;
        vz.bass += (bass - vz.bass) * 0.5f;
    }
    if (style == PULSAR) pulsar_line(dt);
    if (style == CONTOUR) contour_kick(target, dt);
}

#ifndef PEQ_HOST
/* The accent's palette: its light tone, a dark shade of it and a bright tint, never washed to
 * white. */
#define DARK(tone) mix(tone, 0, 55, 100)
#define BRIGHT(tone) mix(tone, 0xffffff, 30, 100)

/* The slide_view is on this page. */
static int on_page(void) {
    return vz.page &&
           widget_get_prop_int(vz.slide, "value", 0) == (int)widget_count_children(vz.slide) - 1;
}

/* Now Playing is on top, on this page, with the screen on. */
static int showing(void) {
    return on_page() && g_backlight_status &&
           window_manager_get_top_window(window_manager()) == vz.win;
}

/* Showing and still: no window sliding, and the page last painted at the slide area's left edge, so
 * not dragged or mid-slide (value only changes once a slide ends); a tap leaves it there. */
static int settled(void) {
    return showing() && !window_manager_is_animating(window_manager()) && !vz.page_x;
}

/* The Halo's centre shows Now Playing's own art, in the same image, so stock's reload of the cover
 * reaches both; it shows only while the Halo draws round it. */
static void halo_art(int on) {
    if (!vz.art) return;
    on = on && vz.style == HALO;
    if (widget_get_visible(vz.art) != on) widget_set_visible(vz.art, on, 0);
    const char *src = vz.cover ? widget_get_prop_str(vz.cover, "image", "") : "";
    if (on && tk_strcmp(src, widget_get_prop_str(vz.art, "image", ""))) {
        image_set_draw_type(vz.art,
                            widget_get_prop_int(vz.cover, "draw_type", IMAGE_DRAW_SCALE_DOWN));
        image_base_set_image(vz.art, src);
    }
}

/* The tap, mapped to read and write (capture raises want); demo makes the file whole under another
 * name first (peq.h). Written, not ftruncate'd, as shared_int's: on a full tmpfs the first store in
 * demo or hciplayer would SIGBUS. One that can't be made is tried again after a second. */
static vis_tap *tap(void) {
    if (vz.tap) return vz.tap;
    int fd = open(VIS_FILE, 2); /* O_RDWR */
    if (fd < 0) {
        static unsigned failed __attribute__((section(".scratch"))); /* when; odd, so never 0 */
        unsigned now = time_now_ms();
        if (failed && now - failed < 1000) return 0;
        fd = open(VIS_FILE ".tmp", 0x302, 0644); /* O_RDWR | O_CREAT | O_TRUNC (MIPS) */
        void *zero = fd < 0 ? 0 : calloc(1, sizeof(vis_tap));
        int made = zero && write(fd, zero, sizeof(vis_tap)) == sizeof(vis_tap) &&
                   !rename(VIS_FILE ".tmp", VIS_FILE);
        free(zero);
        if (!made) {
            failed = (now - 1) | 1;
            if (fd >= 0) close(fd), unlink(VIS_FILE ".tmp"); /* what fitted goes back to /tmp */
            return 0;
        }
    }
    void *p = mmap(0, sizeof(vis_tap), 3, 1, fd, 0); /* PROT_READ | PROT_WRITE (want), MAP_SHARED */
    close(fd);
    return vz.tap = p == (void *)-1 ? 0 : p;
}

/* The VIS_N frames heard now, into vz.pcm: VIS_LATENCY_MS behind the tap's last write, moved on by
 * the time since it. Their rate, or 0 when nothing plays. */
static unsigned capture(void) {
    vis_tap *t = tap();
    if (!t || mclGetPlayStatus() != 2) return 0;
    ++t->want; /* keep the writer copying */
    unsigned seq = t->seq, rate = t->rate;
    long long age = now_ns() - t->stamp;
    /* nothing written lately (DSD, or the filter is off), or a stamp read torn mid-write: one frame
     * at rest */
    if (!rate || age < 0 || age > 1000000000LL) return 0;
    int lag = (int)(rate * (VIS_LATENCY_MS / 1000.0f - (int)age * 1e-9f));
    lag = lag < 0 ? 0 : lag > VIS_RING / 2 ? VIS_RING / 2 : lag; /* well clear of the next write */
    for (unsigned i = 0, at = seq - (unsigned)lag - VIS_N; i < VIS_N; ++i) {
        vz.pcm[i][0] = t->ring[(at + i) % VIS_RING][0];
        vz.pcm[i][1] = t->ring[(at + i) % VIS_RING][1];
    }
    return rate;
}

/* The timer repaints: audio in the last 1.5 s or a style name still fading. ringnav_sleep keeps
 * stock's pace while it does. */
int visualizer_live(void) {
    if (!vz.timer) return 0;
    unsigned now = time_now_ms();
    return now - vz.heard <= VIS_REST_MS || now - vz.named <= VIS_REST_MS;
}

/* Each 1000 / VIS_FPS ms while showing: the levels rise fast and fall at VIS_DECAY a second, a cap
 * holds VIS_HOLD_MS over each spectrum bar's peak, then falls under VIS_GRAVITY; the scope starts
 * on a rising zero crossing so the wave stands still; the VU needles integrate over 300 ms. With
 * nothing playing every one comes to rest. */
static int tick(const void *unused) {
    if (!showing()) {
        halo_art(0);
        vz.timer = 0;
        return 7; /* RET_REMOVE */
    }
    /* The tap lives in hciplayer's PEQ filter, which boot leaves out of the chain when PEQ is off:
     * the first tick (outside the paint) while playing puts it in, in bypass, as the editor's
     * switch does. */
    peq_chain();
    unsigned now = time_now_ms(), rate = capture();
    float dt = (now - vz.last) / 1000.0f;
    vz.last = now;
    if (dt > 0.1f) dt = 0.1f;
    if (rate || now - vz.heard <= VIS_REST_MS) vis_analyze(vz.style, rate, dt, now);
    /* 1.5 s after the audio stops everything has come to rest (a cap's hold and fall, the wave's
     * fade) and the style's name has faded: one repaint puts the track's name under it, then none
     * until it plays again. */
    if (rate) vz.heard = now;
    /* A finger resting on the page pauses nothing: under it the page drew only when something else
     * repainted, a frame a second (#303). A drag is the page off its place, which settled() sees.
     */
    int still = settled();
    halo_art(still);
    if (still && vz.quiet != (now - vz.heard > VIS_REST_MS && now - vz.named > VIS_REST_MS &&
                              mclGetPlayStatus() != 2)) {
        vz.quiet = !vz.quiet; /* at rest, the style's name gone: the track's name, or back */
        widget_invalidate_force(vz.slide, 0);
    }
    if (!visualizer_live() || !still) return 8; /* RET_REPEAT */
    vz.spin += dt * 0.2f;                       /* radians a second */
    /* The slide_view: the page's own rect does not map to the screen inside it. */
    widget_invalidate_force(vz.slide, 0);
    return 8; /* RET_REPEAT */
}

static void arm(void) {
    if (vz.timer || !showing()) return;
    vz.last = time_now_ms();
    if (vz.last - vz.heard > VIS_REST_MS) vis_reset();
    vz.timer = timer_add(tick, 0, 1000 / VIS_FPS);
}

static void line(vgcanvas_t *vg, float x0, float y0, float x1, float y1) {
    vgcanvas_begin_path(vg);
    vgcanvas_move_to(vg, x0, y0);
    vgcanvas_line_to(vg, x1, y1);
    vgcanvas_stroke(vg);
}

/* A rounded rectangle as a sub-path of the current path. Stock vgcanvas_rounded_rect begins a new
 * path itself, so in one path of 32 bars only the last survived; its arcs and lines do not. */
static void capsule(vgcanvas_t *vg, float x, float y, float w, float h, float r) {
    if (r > h / 2) r = h / 2;
    vgcanvas_move_to(vg, x, y + r);
    vgcanvas_arc(vg, x + r, y + r, r, TAU / 2, TAU * 3 / 4, 0);
    vgcanvas_arc(vg, x + w - r, y + r, r, TAU * 3 / 4, TAU, 0);
    vgcanvas_arc(vg, x + w - r, y + h - r, r, 0, TAU / 4, 0);
    vgcanvas_arc(vg, x + r, y + h - r, r, TAU / 4, TAU / 2, 0);
    vgcanvas_close_path(vg);
}

static void disc(vgcanvas_t *vg, float x, float y, float r, unsigned color) {
    vgcanvas_begin_path(vg);
    vgcanvas_arc(vg, x, y, r, 0, TAU, 0);
    vgcanvas_set_fill_color(vg, color);
    vgcanvas_fill(vg);
}

/* Rockbox FFT's log bars, Apple's finish: capsules in a gradient from the accent's dark shade to
 * its bright tint at full height, a cap on each peak, and a faint reflection under the baseline. */
#define BASE 142
#define TALL 126
static void spectrum(vgcanvas_t *vg, unsigned tone) {
    float pitch = (float)PAGE_W / VIS_BARS, w = pitch * 0.66f;
    /* Three fills for all the bars: the bars (one gradient, in page coordinates, serves them all),
     * their reflections and their caps. A fill each costs a frame. */
    for (int k = 0; k < 3; ++k) {
        vgcanvas_begin_path(vg);
        for (int i = 0; i < VIS_BARS; ++i) {
            float x = VIS_X + i * pitch + (pitch - w) / 2, h = 3 + bar(i) * (TALL - 3);
            if (!k)
                capsule(vg, x, BASE - h, w, h, w / 2);
            else if (k == 1)
                capsule(vg, x, BASE + 4, w, h * 0.3f, w / 2);
            else
                capsule(vg, x, BASE - 3 - vz.peak[i] * (TALL - 3) - 4, w, 3, 1.5f);
        }
        if (!k)
            vgcanvas_set_fill_linear_gradient(vg, 0, BASE, 0, BASE - TALL, rgba(DARK(tone), 255),
                                              rgba(BRIGHT(tone), 255));
        else
            vgcanvas_set_fill_color(vg, rgba(k == 1 ? tone : BRIGHT(tone), k == 1 ? 0x24 : 255));
        vgcanvas_fill(vg);
    }
}

/* Rockbox's oscilloscope: the right channel a faint accent line, the left over it with a glow, a
 * wide faint stroke under a fine bright one; a point every 2 px, which the anti-aliasing hides. */
static void scope(vgcanvas_t *vg, unsigned tone) {
    static const struct {
        float width;
        unsigned alpha;
    } pass[] = { { 1.5f, 0x50 }, { 5, 0x40 }, { 1.5f, 0xff } };
    for (int k = 0; k < 3; ++k) {
        const float *w = vz.wave[!k ? 1 : 0];
        vgcanvas_begin_path(vg);
        for (int x = 0; x < PAGE_W; x += 2) {
            /* NOLINTNEXTLINE(bugprone-integer-division): VIS_H is 186, so VIS_H / 2 is whole */
            float y = VIS_H / 2 + (k ? 0 : 3) - w[x] * (VIS_H / 2 - 16);
            if (x)
                vgcanvas_line_to(vg, VIS_X + x, y);
            else
                vgcanvas_move_to(vg, VIS_X, y);
        }
        vgcanvas_set_line_width(vg, pass[k].width);
        vgcanvas_set_stroke_color(vg, rgba(k == 2 ? BRIGHT(tone) : tone, pass[k].alpha));
        vgcanvas_stroke(vg);
    }
}

/* Rockbox's analog VU meters, left and right, in the accent's palette: an arc from -20 to +3 VU,
 * heavier and brighter past 0, ticks and labels, the needle on its pivot and a peak LED. */
static void meters(vgcanvas_t *vg, canvas_t *canvas, unsigned tone, unsigned now) {
    static const signed char marks[] = { -20, -10, -7, -5, -3, -2, -1, 0, 1, 2, 3 };
    static const char *const labels[] = { "-20", "-10", "", "-5", "-3", "", "", "0", "", "", "+3" };
    /* 80 degrees of arc: the end labels of the two meters stay apart, and the face centres on the
     * page. */
    const float r = 94.0f * PAGE_W / VIS_W, py = 150, spread = 1.4f; /* narrower, smaller */
    for (int ch = 0; ch < 2; ++ch) {
        float cx = VIS_X + (PAGE_W / 4.0f) * (1 + 2 * ch), zero = -TAU / 4 - spread / 2;
        vgcanvas_set_line_width(vg, 2);
        vgcanvas_begin_path(vg);
        vgcanvas_arc(vg, cx, py, r, zero, zero + spread * vu_at(0), 0);
        vgcanvas_set_stroke_color(vg, rgba(tone, 255));
        vgcanvas_stroke(vg);
        vgcanvas_set_line_width(vg, 3);
        vgcanvas_begin_path(vg);
        vgcanvas_arc(vg, cx, py, r, zero + spread * vu_at(0), zero + spread, 0);
        vgcanvas_set_stroke_color(vg, rgba(BRIGHT(tone), 255));
        vgcanvas_stroke(vg);
        vgcanvas_set_line_width(vg, 1.5f);
        for (int over = 0; over < 2;
             ++over) { /* the ticks up to 0 VU, then past it: a stroke each */
            vgcanvas_begin_path(vg);
            for (unsigned i = 0; i < sizeof marks; ++i) {
                float a = zero + spread * vu_at(marks[i]), c = cosf(a), s = sinf(a),
                      out = labels[i][0] ? 8 : 5;
                if ((marks[i] > 0) != over) continue;
                vgcanvas_move_to(vg, cx + c * r, py + s * r);
                vgcanvas_line_to(vg, cx + c * (r + out), py + s * (r + out));
            }
            vgcanvas_set_stroke_color(vg, rgba(over ? BRIGHT(tone) : tone, 255));
            vgcanvas_stroke(vg);
        }
        unsigned raw = vz.ink ? ui_ink_raw(1) : 0;
        for (unsigned i = 0; i < sizeof marks;
             ++i) { /* text after the strokes: it may reset the path */
            float a = zero + spread * vu_at(marks[i]);
            if (labels[i][0])
                caption(canvas, labels[i], (int)(cx + cosf(a) * (r + 16)) - 14,
                        (int)(py + sinf(a) * (r + 16)) - 8, 28, 16, 12, vz.ink ? vz.ink : CF_GREY);
        }
        caption(canvas, ch ? "R" : "L", (int)cx - 48, (int)py - 20, 24, 20, 14,
                vz.ink ? vz.ink : CF_GREY); /* clear of the needle */
        if (vz.ink) ui_ink_raw(raw);
        float a = zero + spread * vz.vu[ch];
        vgcanvas_set_line_width(vg, 2);
        vgcanvas_set_stroke_color(vg, rgba(BRIGHT(tone), 255));
        line(vg, cx, py, cx + cosf(a) * (r + 4), py + sinf(a) * (r + 4));
        disc(vg, cx, py, 7, rgba(tone, 255));
        disc(vg, cx, py, 5, rgba(DARK(tone), 255));
        disc(vg, cx + r * 0.62f, py - r * 0.62f - 8, 4,
             rgba((int)(vz.lit[ch] - now) > 0 ? BRIGHT(tone) : DARK(DARK(tone)), 255));
    }
}

/* Keep the cover and its mask together. The larger ring leaves the caption's 22 px clear. */
static rect_t halo_box(void) {
    int large = card_theme_raised(), size = large ? 120 : 88;
    return (rect_t){ (vz.w - size) / 2, (VIS_H - (large ? 22 : 0) - size) / 2, size, size };
}

/* Apple's radial spectrum: VIS_HALO bars, mirrored left and right, radiating from Now Playing's art
 * in a circle, turning slowly, with the bass pulsing the ring. */
static void halo(vgcanvas_t *vg, canvas_t *canvas, unsigned tone) {
    rect_t box = halo_box();
    int large = box.w == 120;
    float art = box.w / 2.0f, cx = vz.w / 2.0f, cy = box.y + art;
    /* Leave room for the spectrum even at full bass with the larger cover. */
    float r0 = art + 7 + (large ? 2 : 5) * vz.bass;
    if (!blur_circle(canvas, playing_blur(), box.x, box.y, box.w)) {
        vgcanvas_set_line_width(vg, art * 0.42f + 2); /* round the art: black over its corners */
        vgcanvas_begin_path(vg);
        vgcanvas_arc(vg, cx, cy, art * 1.21f + 1, 0, TAU, 0);
        vgcanvas_set_stroke_color(vg, rgba(0, 255));
        vgcanvas_stroke(vg);
    }
    vgcanvas_set_line_width(vg, 2);
    vgcanvas_begin_path(vg);
    vgcanvas_arc(vg, cx, cy, art + 3, 0, TAU, 0);
    if (large) tone = ipod_light() ? 0x17181c : 0xffffff;
    int glass = card_theme_glass();
    if (glass) tone = mix(scheme()->tones[0], flat_page_ink(), 2, 3);
    float spin = glass && pod_value(POD_REDUCE_MOTION) ? 0 : vz.spin;
    vgcanvas_set_stroke_color(vg, rgba(tone, large ? 0x99 : 0x50 + (unsigned)(0xaf * vz.bass)));
    vgcanvas_stroke(vg);
    vgcanvas_set_line_cap(vg, "round");
    vgcanvas_set_line_width(vg, 3);
    for (int level = 0; level < 6; ++level) { /* a stroke per shade, its bars all in one path */
        vgcanvas_begin_path(vg);
        for (int i = 0; i < VIS_HALO; ++i) {
            float v = bar(i < VIS_HALO / 2 ? i : VIS_HALO - 1 - i), a = spin + TAU * i / VIS_HALO;
            if ((v >= 1 ? 5 : (int)(v * 6)) != level) continue;
            float c = cosf(a), s = sinf(a);
            float len = 3 + v * (cy - r0 - 6);
            vgcanvas_move_to(vg, cx + c * r0, cy + s * r0);
            vgcanvas_line_to(vg, cx + c * (r0 + len), cy + s * (r0 + len));
        }
        unsigned ink =
            large ? rgba(tone, 170 + 14 * level)
                  : rgba(mix(DARK(tone), BRIGHT(tone), 35 + 65 * (2 * level + 1) / 12, 100), 255);
        vgcanvas_set_stroke_color(vg, ink);
        vgcanvas_stroke(vg);
    }
    vgcanvas_set_line_cap(vg, "butt");
}

/* pulsr's ridge (github.com/1337raspberry/pulsr): the last VIS_ROWS lines stacked back up the page,
 * the newest in front, each further back higher, flatter and darker. A line hides where one in
 * front stands over it, 2 px clear (a floating horizon), so nothing is filled. */
static void pulsar(vgcanvas_t *vg, unsigned tone) {
    float hor[VIS_HALO], at[VIS_HALO];
    for (int i = 0; i < VIS_HALO; ++i) hor[i] = VIS_H, at[i] = VIS_X + PAGE_W * axis(i);
    vgcanvas_set_line_width(vg, 1.5f);
    for (int r = 0; r < VIS_ROWS; ++r) { /* front to back, 4 lines a shade */
        const float *v = vz.ridge[(vz.row + VIS_ROWS - r) % VIS_ROWS];
        float d = (float)r / (VIS_ROWS - 1), base = 150 - 110 * d, rise = 100 - 60 * d, x0 = at[0],
              y0 = base - v[0] * rise;
        int pen = y0 <= hor[0];
        if (r % 4 == 0) vgcanvas_begin_path(vg);
        if (pen) vgcanvas_move_to(vg, x0, y0);
        for (int i = 1; i < VIS_HALO; ++i) {
            float x1 = at[i], y1 = base - v[i] * rise, d0 = y0 - hor[i - 1], d1 = y1 - hor[i];
            if ((d1 <= 0) != pen) { /* over the horizon or under it, where it crosses */
                float t = d0 / (d0 - d1), x = x0 + t * (x1 - x0), y = y0 + t * (y1 - y0);
                if (pen)
                    vgcanvas_line_to(vg, x, y);
                else
                    vgcanvas_move_to(vg, x, y);
                pen = !pen;
            }
            if (pen) vgcanvas_line_to(vg, x1, y1);
            if (y0 - 2 < hor[i - 1]) hor[i - 1] = y0 - 2;
            x0 = x1, y0 = y1;
        }
        if (y0 - 2 < hor[VIS_HALO - 1]) hor[VIS_HALO - 1] = y0 - 2;
        if (r % 4 == 3) {
            vgcanvas_set_stroke_color(vg, rgba(mix(tone, 0, 20 * (r / 4), 100), 255));
            vgcanvas_stroke(vg);
        }
    }
}

/* The levels' mean over bands [from, to). */
static float bands_mean(int from, int to) {
    float sum = 0;
    for (int b = from; b < to; ++b) sum += vz.level[b];
    return sum / (to - from);
}

/* A bell 1 at z = 0, about exp(-z * z / w) near it: stock imports no expf. */
static float bell(float z, float w) {
    float s = 1 + z * z / (2 * w);
    return 1 / (s * s);
}

/* A contour map of the music: CONTOUR_LINES ridgelines across the page over a height field, a
 * mound the bass and its kicks lift, a second the mids lift, and ripples the mids and highs stir,
 * all drifting with time. Each line stays above the name's row, and its segments take one of six
 * shades by height, the accent's dark shade low to its bright tint high, a stroke a shade (as the
 * Halo's). The field is separable, so each point is a few multiply-adds on tables of x and of
 * line. */
static void contour(vgcanvas_t *vg, unsigned tone) {
    static const unsigned alpha[6] = { 0x90, 0xb0, 0xd0, 0xe8, 0xff, 0xff };
    int n = (PAGE_W - 1) / CONTOUR_STEP + 2;
    float t = vz.spin * 6, mid = bands_mean(16, 40), high = bands_mean(40, VIS_HALO),
          lift = 0.15f + 0.6f * vz.bass + 0.9f * cz.kick, px = 0.56f + 0.12f * sinf(t * 0.3f),
          qx = 0.3f + 0.12f * sinf(t * 0.21f + 1);
    /* along x: the two mounds, and the three ripples' sines and cosines (sin(ku + p) is
     * sin ku cos p + cos ku sin p, p a line's) */
    float gx[CONTOUR_N], bx[CONTOUR_N], wave[3][2][CONTOUR_N];
    static const float freq[3] = { 11, 19, 5 };
    for (int i = 0; i < n; ++i) {
        float u = i < n - 1 ? (float)(i * CONTOUR_STEP) / PAGE_W : 1;
        gx[i] = bell(u - px, 0.045f);
        bx[i] = bell(u - qx, 0.025f);
        for (int r = 0; r < 3; ++r)
            wave[r][0][i] = sinf(freq[r] * u), wave[r][1][i] = cosf(freq[r] * u);
    }
    for (int l = 0; l < CONTOUR_LINES; ++l) {
        float d = (float)l / (CONTOUR_LINES - 1), base = 30 + d * (VIS_H - 62),
              gy = lift * bell(d - 0.55f, 0.06f), by = 0.9f * mid * bell(d - 0.35f, 0.03f),
              phase[3] = { t + 14 * d, 23 * d - 1.6f * t, 0.6f * t - 9 * d },
              amp[3] = { 0.45f + 0.6f * mid, 0.15f + 0.5f * high, 0.5f }, sp[3], cp[3];
        for (int r = 0; r < 3; ++r)
            sp[r] = sinf(phase[r]) * amp[r], cp[r] = cosf(phase[r]) * amp[r];
        for (int i = 0; i < n; ++i) {
            float x = gx[i] * gy + bx[i] * by, h = x * 1.4f / (x + 0.6f), ripple = 0;
            for (int r = 0; r < 3; ++r) ripple += wave[r][0][i] * cp[r] + wave[r][1][i] * sp[r];
            if (h > 0.98f) h = 0.98f; /* soft to here */
            float y = base - (64 + 16 * cz.kick) * h - 8 * ripple * (0.45f + h);
            int shade = (int)(h * 6);
            cz.ridge[l][i] = y < 2 ? 2 : y > VIS_H - 26 ? VIS_H - 26 : y; /* the name's row below */
            cz.shade[l][i] = (unsigned char)(shade > 5 ? 5 : shade);
        }
    }
    vgcanvas_set_line_cap(vg, "round");
    vgcanvas_set_line_width(vg, 1.25f);
    /* shades 0 to 5, a stroke each */
    for (int k = 0; k < 6; ++k) {
        vgcanvas_begin_path(vg);
        for (int l = 0; l < CONTOUR_LINES; ++l)
            for (int i = 0, on = 0; i < n - 1; ++i) {
                if (cz.shade[l][i] != k) {
                    on = 0;
                    continue;
                }
                float x0 = VIS_X + (float)(i * CONTOUR_STEP),
                      x1 = i + 1 < n - 1 ? x0 + CONTOUR_STEP : VIS_X + PAGE_W;
                if (!on) vgcanvas_move_to(vg, x0, cz.ridge[l][i]);
                vgcanvas_line_to(vg, x1, cz.ridge[l][i + 1]);
                on = 1;
            }
        vgcanvas_set_stroke_color(vg, rgba(mix(DARK(tone), BRIGHT(tone), 20 * k, 100), alpha[k]));
        vgcanvas_stroke(vg);
    }
    vgcanvas_set_line_cap(vg, "butt");
}

/* A paint missed while not settled: once settled, the page paints again. */
static int look(const void *unused) {
    if (on_page() && !settled()) return 8; /* RET_REPEAT: an overlay can outlast one retry. */
    vz.retry = 0;
    if (settled()) widget_invalidate_force(vz.slide, 0);
    return 0; /* a one-shot */
}

/* ringnav_paint, after stock, on Now Playing's window (after all its children): the current style
 * over the slide area, and for 1.5 s after a change the style's name, fading over its last half
 * second. Drawing on the window, clipped to the slide area, not on the page: the slide_view clips
 * the page it was given at run time to a sliver. Painting starts the timer. */
void visualizer_paint(widget_t *w, canvas_t *canvas) {
    static const char *const names[] = { N_("Spectrum"), N_("Oscilloscope"), N_("VU Meters"),
                                         N_("Halo"),     N_("Pulsar"),       N_("Contour") };
    if (!w) return;
    if (w == vz.page) { /* the page paints first, its canvas x 0 only when still */
        vz.page_x = I(canvas, CANVAS_X) - vz.ox;
        if (vz.page_x)
            halo_art(0); /* the art is the window's, painted after the page: off this frame */
        return;
    }
    if (w != vz.win || !P(canvas, CANVAS_LCD) || !on_page()) return;
    arm();
    if (!settled()) { /* under a closing window (the lock screen), sliding or dragged: paused,
                       * nothing else would paint it once that ends */
        if (!vz.retry) vz.retry = timer_add(look, 0, VIS_RETRY_MS);
        return;
    }
    int x = vz.ox + vz.inset, y = vz.oy, old[4], clip[4];
    if (!clip_within(canvas, old, clip, I(canvas, CANVAS_X) + x, I(canvas, CANVAS_Y) + y, vz.w,
                     VIS_H))
        return;
    canvas_set_clip_rect(canvas, clip);
    I(canvas, CANVAS_X) +=
        x; /* the slide area's origin, for the vector drawing and the text alike */
    I(canvas, CANVAS_Y) += y;
    vgcanvas_t *vg = canvas_get_vgcanvas(canvas);
    unsigned tone = accent_tone(2), now = time_now_ms(); /* 2: TONE_LIGHT (navigation.h) */
    if (vg) {
        vgcanvas_save(vg);
        vgcanvas_translate(vg, (float)I(canvas, CANVAS_X), (float)I(canvas, CANVAS_Y));
        if (vz.style == SPECTRUM)
            spectrum(vg, tone);
        else if (vz.style == SCOPE)
            scope(vg, tone);
        else if (vz.style == METERS)
            meters(vg, canvas, tone, now);
        else if (vz.style == HALO)
            halo(vg, canvas, tone);
        else if (vz.style == PULSAR)
            pulsar(vg, tone);
        else
            contour(vg, tone);
        vgcanvas_restore(vg);
    }
    unsigned shown = now - vz.named;
    unsigned raw = vz.ink ? ui_ink_raw(1) : 0, ink = vz.ink ? vz.ink : CF_GREY;
    if (vz.named && shown < VIS_REST_MS)
        caption(canvas, tr(names[vz.style]), 0, VIS_H - 22, vz.w, 20, 14,
                (ink & 0xffffff) |
                    (shown < VIS_REST_MS - 500 ? 255u : 255 * (VIS_REST_MS - shown) / 500) << 24);
    else if (vz.quiet) { /* the track: title · artist, or the title alone, trimmed to fit */
        widget_t *tl = widget_lookup(vz.win, "scrlabel_title", 1),
                 *al = widget_lookup(vz.win, "scrlabel_artist", 1);
        const unsigned *t = tl ? widget_get_text(tl) : 0, *a = al ? widget_get_text(al) : 0;
        unsigned text[160], n = 0, title;
        while (t && *t && n < 100) text[n++] = *t++;
        title = n;
        if (n && a && *a) text[n++] = ' ', text[n++] = 0xb7, text[n++] = ' ';
        while (a && *a && n < sizeof text / sizeof *text) text[n++] = *a++;
        canvas_set_font(canvas, (void *)0, 14); /* draw_centred's */
        if (title && canvas_measure_text(canvas, text, n) > PAGE_W) n = title;
        while (n > 1 && canvas_measure_text(canvas, text, n) > PAGE_W)
            text[--n - 1] = 0x2026; /* … */
        int r[4] = { VIS_X, VIS_H - 22, PAGE_W, 20 };
        if (n) draw_centred(canvas, text, n, r, 14, ink);
    }
    if (vz.ink) ui_ink_raw(raw);
    I(canvas, CANVAS_X) -= x;
    I(canvas, CANVAS_Y) -= y;
    canvas_set_clip_rect(canvas, old);
}

static int next_style(void *ctx, event_t *event) {
    vz.style = (vz.style + 1) % STYLES;
    vis_reset();
    vz.named = time_now_ms() | 1; /* never 0, which is none */
    write_int_config(vz.style, "IPOD", "VIS");
    widget_invalidate_force(vz.slide, 0);
    return 0;
}

static int slid(void *ctx, event_t *event) {
    arm();
    theme_pictures_page(vz.win); /* a pick's playing.png: the art page's only */
    return 0;
}

static int gone(void *win, event_t *event) {
    if (win == vz.win) {
        stop_timer(&vz.timer);
        stop_timer(&vz.retry);
        vz.win = vz.slide = vz.page = vz.art = vz.cover = 0;
    }
    return 0;
}

/* ringnav_playing: the page joins the slide_view's art, lyrics and info pages, and its dots. */
void visualizer_attach(widget_t *win) {
    widget_t *slide = widget_lookup(win, "slide_view", 1),
             *dots = widget_lookup(win, "slide_indicator1", 1);
    if (vz.win) gone(vz.win, 0);
    if (!slide) return;
    vz.style = config_value("IPOD", "VIS", STYLES, card_theme_raised() ? HALO : SPECTRUM);
    vz.win = win;
    vz.slide = slide;
    vz.cover = widget_lookup(win, "img_cover", 1);
    int width = I(slide, W_W) > 0 && I(slide, W_W) <= 375 ? I(slide, W_W) : 375;
    /* Classic's slide starts higher, its lyrics down it as far (tools/ipod.py NP_IPOD_LIFT): the
     * page starts where they do, so it stays where the others have it on screen */
    widget_t *lrc = widget_lookup(slide, "view_lrc", 1);
    int top = lrc ? I(lrc, W_Y) : 0;
    rect_t box = { 0, top, width, VIS_H };
    unsigned ink = card_rules_visualizer(&box, I(slide, W_H));
    vz.ink = ink ? rgba(ink & 0xffffff, 255) : 0;
    vz.ox = 0, vz.oy = box.y, vz.w = box.w, vz.inset = box.x;
    for (widget_t *p = slide; p && p != win; p = P(p, W_PARENT))
        vz.ox += I(p, W_X), vz.oy += I(p, W_Y);
    vz.page_x = 0;
    /* Returning to an earlier Now Playing reuses its fourth page and Halo image. */
    vz.page = widget_lookup(slide, "vis_page", 0);
    if (vz.page) {
        vz.art = widget_lookup(win, "vis_art", 0);
        return;
    }
    vz.page = list_item_create(slide, 0, top, width, VIS_H);
    widget_set_name(vz.page, "vis_page");
    widget_use_style(vz.page, "s_listitem_black");
    if (np_centred()) /* the cover's ground through it */
        for (unsigned i = 0; i < 2; ++i)
            widget_set_prop_str(vz.page, i ? "style:pressed:bg_color" : "style:normal:bg_color",
                                "#00000000");
    widget_on(vz.page, EVT_CLICK, next_style, 0);
    /* The art is the window's child, over the slide area's centre, for the same reason as the
     * drawing. */
    rect_t art = halo_box();
    vz.art = image_create(win, vz.ox + vz.inset + art.x, vz.oy + art.y, art.w, art.h);
    widget_set_name(vz.art, "vis_art");
    widget_set_sensitive(vz.art, 0);
    widget_set_visible(vz.art, 0, 0);
    if (dots && card_theme_glass()) {
        widget_set_prop_int(dots, "size", 5);
        widget_set_prop_int(dots, "spacing", 12);
    }
    if (dots) widget_set_prop_int(dots, "max", (int)widget_count_children(slide));
    widget_on(slide, EVT_VALUE_CHANGED, slid, 0);
    widget_on(win, EVT_DESTROY, gone, win);
}
#endif
