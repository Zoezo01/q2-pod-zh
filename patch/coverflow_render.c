/* The covers drawn: the depth renderer, its textures, the flip and the paint. */
#include "coverflow.h"
#include "playlist_art.h"

/* Depth (docs/internals.md#coverflow-depth), after PictureFlow's renderer: every cover within reach
 * of the visual position is projected column by column into one frame bitmap, nearest first, with
 * its reflection, then the frame is drawn over the slide_menu, whose own children stay empty. All
 * integer: 16.16 turns and rotations, geometry in 1/16 px, row spans in 1/256 px. */
/* the active theme's Cover Flow values, copied at page open (cf_restyle) */
cf_style_t cfs __attribute__((section(".scratch")));
/* with them, cf_restyle's: a side cover's sine, and its near edge's screen x (1/16 px), at t = 1;
 * the horizon's row (1/256 px) */
static int cf_s1 __attribute__((section(".scratch")));
static int cf_rest16 __attribute__((section(".scratch")));
static int cf_top256 __attribute__((section(".scratch")));
#define CF_SWING_T (CF_ONE * 45 / 100)
/* the horizon every cover shares, and a cover h high (1/256 px)'s top row on it */
#define CF_TOP256(h) (cf_top256 - (h) * cfs.horizon / 100)
int cf_floor(float x) {
    int i = (int)x;
    return i - (x < (float)i);
}
int cf_round(float x) { return cf_floor(x + .5f); }
float cf_smooth(float x) {
    x = x < 0 ? 0 : x > 1 ? 1 : x;
    return x * x * (3 - 2 * x);
}

/* cos and sin of 0 to CF_ANGLE (60) degrees in 16 steps, 16.16 */
static const int cf_cos[17] = { 65536, 65396, 64975, 64277, 63303, 62058, 60547, 58777, 56756,
                                54491, 51993, 49273, 46341, 43211, 39896, 36410, 32768 };
static const int cf_sin[17] = { 0,     4286,  8554,  12785, 16962, 21066, 25080, 28986, 32768,
                                36410, 39896, 43211, 46341, 49273, 51993, 54491, 56756 };
/* the same of 0 to 90 degrees, for a theme's other tilt */
const int cf_cos90[17] = { 65536, 65220, 64277, 62714, 60547, 57798, 54491, 50660, 46341,
                           41576, 36410, 30893, 25080, 19024, 12785, 6424,  0 };
static const int cf_sin90[17] = { 0,     6424,  12785, 19024, 25080, 30893, 36410, 41576, 46341,
                                  50660, 54491, 57798, 60547, 62714, 64277, 65220, 65536 };

/* p's c and s at a (16.16) of the way to CF_ANGLE, or of the way to 90 degrees if other. */
void turn(int a, int other, pose_t *p) {
    const int *cs = other ? cf_cos90 : cf_cos, *sn = other ? cf_sin90 : cf_sin;
    int i = a >> 12, f = a & 4095;
    p->c = cs[i] + (i < 16 ? (cs[i + 1] - cs[i]) * f >> 12 : 0);
    p->s = sn[i] + (i < 16 ? (sn[i + 1] - sn[i]) * f >> 12 : 0);
}

void pose(int t, pose_t *p) {
    int a = t < CF_ONE ? t : CF_ONE, other = cfs.tilt != CF_ANGLE;
    p->eye = CF_EYE16;
    turn(other ? a * cfs.tilt / 90 : a, other, p);
    if (t < CF_ONE) {
        /* xc = A t + B t^2: x1 at t = 1, arriving at the stack's xs slope, and quick at
         * first, so the covers turning in and out mid-step keep clear of each other. */
        int sq = (int)((unsigned)t * (unsigned)t >> 16);
        p->xc = (16 * (2 * cfs.x1 - cfs.xs) * t + 16 * (cfs.xs - cfs.x1) * sq) >> 16;
        p->zc = 16 * cfs.z1 * t >> 16;
        if (cfs.swing == 2) p->xc = 16 * cfs.x1 * t >> 16; /* straight out, as it turns */
        if (cfs.swing == 1) {
            /* Depth follows the turn, less a small swell of lift px mid-way. The near edge's screen
             * x is two parabolas meeting flat at 45% of the way, 3 px past its rest place, and xc
             * follows from it, so the far edge goes on swinging out with no corner in the path.
             * t = 1 lands on the rest pose below. */
            p->zc = 16 * cfs.z1 * (p->s >> 4) / (cf_s1 >> 4) - (16 * cfs.lift * (t - sq) >> 16);
            int den = CF_EYE16 + p->zc - (CF_HALF16 * p->s >> 16);
            int peak = cf_rest16 + 48, rising = t < CF_SWING_T;
            int q =
                ((rising ? CF_SWING_T - t : t - CF_SWING_T) << 12) /
                (rising ? CF_SWING_T : CF_ONE - CF_SWING_T); /* 0 at the peak, 4096 at each end */
            int near = peak - ((rising ? peak - CF_HALF16 : 48) * (q * q >> 12) >> 12);
            p->xc = near * den / CF_EYE16 - (CF_HALF16 * p->c >> 16);
            /* The eye draws back mid-turn, by eye_turn (1 - t^4), so the far edge is less steep.
             * Depth goes with it, which keeps the near edge's place and height; at t = 0 and 1 no
             * pixel moves. */
            p->eye += 16 * cfs.eye_turn * (CF_ONE - (int)((unsigned)sq * (unsigned)sq >> 16)) >> 16;
            p->zc = p->eye * den / CF_EYE16 - p->eye + (CF_HALF16 * p->s >> 16);
        }
        p->bright = 256 - ((256 - cfs.bright1) * t >> 16);
    } else {
        int e = t - CF_ONE;
        p->xc = 16 * cfs.x1 + (cfs.xs * e >> 12);
        p->zc = 16 * cfs.z1 + (cfs.zs * e >> 12);
        if (e < CF_ONE)
            p->bright = cfs.bright1 - ((cfs.bright1 - cfs.bright2) * e >> 16);
        else if (cfs.third) /* whole from the second on; with no thumb, seven covers, gone half a
                             * step past the third, where the ring's reach ends */
            p->bright = cfs.thumb || e < 2 * CF_ONE ? cfs.bright2
                        : e < 5 * CF_ONE / 2        ? cfs.bright2 * (5 * CF_ONE / 2 - e) >> 15
                                                    : 0;
        else
            p->bright = e < 2 * CF_ONE ? cfs.bright2 * (2 * CF_ONE - e) >> 16 : 0;
    }
}

/* Screen x (1/16 px right of the centre line) of the cover point u (1/16 px from its middle). */
int project(const pose_t *p, int u) {
    return (p->xc + (u * p->c >> 16)) * p->eye / (p->eye + p->zc - (u * p->s >> 16));
}
#ifdef PEQ_HOST /* host build only: the host tests' reach into this file's statics */
/* For test/coverflow.py: the follower's state, and a lead (< 0: none) to render at. */
void cf_thumb(float *out) {
    out[0] = th.pos, out[1] = th.vel, out[2] = th.goal, out[3] = th.lead, out[4] = th.rate;
    out[5] = (float)th.on, out[6] = (float)th.jump, out[7] = (float)th.lean;
    out[8] = (float)th.fold, out[9] = th.enter, out[10] = th.fold_off, out[11] = th.fold_vel;
    out[12] = th.arch;
}
void cf_thumb_lead(float lead) { th.on = lead >= 0, th.lead = lead >= 0 ? lead : 0; }
/* For test/coverflow.py: the arch formed so far (0: none), to render at. */
void cf_thumb_arch(float arch) { th.on = arch > 0, th.arch = arch; }
/* For test/coverflow.py: going by letters, the row leaning lean (0: not). */
void cf_thumb_lean(int lean) { th.on = th.jump = lean != 0, th.lean = lean; }
/* For test/coverflow.py: folding out of a row leaning lean since at (0: not). */
void cf_thumb_fold(int lean, unsigned at) {
    th.on = th.fold = lean != 0, th.jump = 0, th.lean = lean, th.fold_at = at;
    th.fold_off = th.fold_vel = 0;
}
/* For test/coverflow.py: a cover's brightness at rest, t (16.16) albums out. */
int cf_pose_bright(int t) {
    pose_t p;
    pose(t, &p);
    return p.bright;
}
/* For test/coverflow.py: an edge's path, finer than a frame's pixels. */
int cf_path_x(int t, int u) {
    pose_t p;
    pose(t, &p);
    return project(&p, u);
}
#endif

/* The cover point under screen x dx (1/16 px right of the centre line), the inverse of project;
 * 0 when the column misses the cover. *h gets the cover's projected height there (1/256 px). */
int unproject(const pose_t *p, int dx, int *u, int *h) {
    int den = (p->eye * p->c + dx * p->s) >> 16;
    if (den <= 0) return 0;
    *u = (dx * (p->eye + p->zc) - p->eye * p->xc) / den;
    if (*u < -CF_HALF16 || *u >= CF_HALF16) return 0;
    *h = ART_SIZE * 256 * p->eye / (p->eye + p->zc - (*u * p->s >> 16));
    return 1;
}

/* colour (alpha ignored) under what is already at px, covering cov (of 256) of the pixel */
HOT void put(unsigned *px, unsigned colour, unsigned cov) {
    unsigned a = *px >> 24, have = a + (a >> 7), w = cov * (256 - have) >> 8;
    if (!a && cov == 256) {
        *px = colour | 0xff000000u;
        return;
    }
    if (!w) return;
    have += w;
    *px = ((*px & 0xffffffu) + shade(colour, w)) | (have > 255 ? 255u : have) << 24;
}

/* What dimming washes towards: black, or Light Mode's paper (set per frame). */
static unsigned cf_paper;

/* The paper under a row of the frame, every pixel's alpha 255 after. Most are in runs whole or
 * clear, so five at a time: only a group with an edge or a reflection in it takes put. */
_Static_assert(CF_VIEW_W % 5 == 0, "paper_row's groups");
static void paper_row(unsigned *p, const unsigned *bg) {
    for (int x = CF_VIEW_W; x; x -= 5, p += 5) {
        if ((p[0] & p[1] & p[2] & p[3] & p[4]) >= 0xff000000u) continue;
        const unsigned *row = bg ? bg + CF_VIEW_W - x : 0;
        if (!(p[0] | p[1] | p[2] | p[3] | p[4])) {
            if (row)
                __builtin_memcpy(p, row, 5 * sizeof *p);
            else
                p[0] = p[1] = p[2] = p[3] = p[4] = cf_paper | 0xff000000u;
        } else
            for (int k = 0; k < 5; ++k) put(p + k, row ? row[k] : cf_paper, 256);
    }
}

/* Adjacent texture columns under a pixel and their shares of the cover's brightness. */
typedef struct {
    const unsigned *tex;
    unsigned w0, w1, w2;
} taps_t;

/* d is the signed distance from the nearest texel's centre, span the distance from the
 * preceding sample, both in sixteenths of a texel. As a pixel takes in 1.75 to 2.25 texels,
 * widen the bilinear sample to a two-texel box. Moving equal weight to either neighbour
 * keeps its centre in place. At full width the middle texel has half the weight. */
enum { WIDEN_FROM = 28, WIDEN_TO = 36 };
static taps_t taps(const unsigned *tex, int k, int d, int span, int bright) {
    int w = (ABS(d) * bright + 8) >> 4, extra = 0;
    if (span > WIDEN_FROM && k && k < ART_SIZE - 1)
        extra = ((8 - ABS(d)) * (span - WIDEN_FROM) * bright + 128) >> 8;
    int l = extra + (d < 0 && k ? w : 0), r = extra + (d > 0 && k < ART_SIZE - 1 ? w : 0);
    /* Always leave two readable columns, including at the last texel. */
    if (l || k == ART_SIZE - 1)
        return (taps_t){ tex - ART_SIZE, (unsigned)l, (unsigned)(bright - l - r), (unsigned)r };
    return (taps_t){ tex, (unsigned)(bright - r), (unsigned)r, 0 };
}

/* Split the first two weights between the rows in parallel: 256 * 255 + 128 fits in
 * each half-word. Like Home's tap4, accumulate red and blue together and subtract
 * them from the weighted pixels to leave green. The weights total at most 256. */
HOT unsigned sample_row(taps_t m, int n, int v) {
    const unsigned *t = m.tex + (v >> 16);
    unsigned y = (unsigned)v >> 8 & 255;
    unsigned down = (m.w0 | (m.w1 << 16)) * y + 0x800080u;
    unsigned d0 = down >> 8 & 255, d1 = down >> 24, u0 = m.w0 - d0, u1 = m.w1 - d1;
    unsigned a = t[0], b = t[n], c = t[1], d = t[n + 1];
    unsigned rb =
        (a & 0xff00ffu) * u0 + (b & 0xff00ffu) * u1 + (c & 0xff00ffu) * d0 + (d & 0xff00ffu) * d1;
    unsigned rgb = a * u0 + b * u1 + c * d0 + d * d1;
    if (m.w2) {
        unsigned e = t[2 * n], f = t[2 * n + 1];
        unsigned d2 = (m.w2 * y + 128) >> 8, u2 = m.w2 - d2;
        rb += (e & 0xff00ffu) * u2 + (f & 0xff00ffu) * d2;
        rgb += e * u2 + f * d2;
    }
    return ((rb >> 8) & 0xff00ffu) | (((rgb - rb) >> 8) & 0xff00u);
}

/* One texture column (its texels adjacent: coverflow.h's CF_TEXELS) h high (1/256 px) on the
 * horizon at frame column col, its partial end rows by coverage, then its reflection fading out
 * below. With a filter, step in 16.16 from the texel centres, keeping the full height's
 * precision. The reflection still reads the nearest column, tex. */
static void column(shelf_t *f, int col, const unsigned *tex, int h, int bright, int inset,
                   const taps_t *filter) {
    if (h < 16) return;
    unsigned *d = f->d + col;
    lift_t *lift = f->lift;
    int size = lift ? lift->rows : ART_SIZE;
    int above = lift ? lift->above : 0, below = lift ? lift->below : 0;
    int top = lift ? lift->y - h * lift->hz / 25600 : CF_TOP256(h), bottom = top + h,
        step = filter ? (int)(((unsigned)ART_SIZE << 24) / (unsigned)h)
                      : (size << 20) / ((h + above + below) >> 4);
    int ins = h * inset / (ART_SIZE * 256), clipped_top = top + ins, clipped_bottom = bottom - ins;
    int solid_top = f->solid_top[col], solid_bottom = f->solid_bottom[col];
    int fresh = solid_top < 0; /* no edge or reflection in front either */
    if (fresh) solid_top = f->solid_top[col] = 0;
    int y = clipped_top >> 8, end = (clipped_bottom + 255) >> 8,
        last = end < cfs.view_h ? end : cfs.view_h;
    int first = y, final = end - 1; /* the rows the edges cross */
    int dy = y * 256 + 128 - top + above, pitch = f->pitch;
    int v = filter ? (int)(((long long)dy * step) >> 8) - 0x8000 : (dy >> 4) * step >> 4;
    if (y < 0) v -= y * step, y = 0;
    unsigned wash = shade(cf_paper, 256u - (unsigned)bright);
    int whole = bright >= 256; /* the texel as it is: shade(t, 256) is its colour, and no wash */
    int limit = (ART_SIZE - 1) << 16;
    while (y < last) {
        if (y >= solid_top && y < solid_bottom) {
            if (solid_bottom >= last) break;
            int skip = solid_bottom - y;
            v += skip * step, y = solid_bottom;
            continue;
        }
        /* The edge rows can coincide. A filter also clamps past the first or last centre. */
        if (y == first || y == final || (filter && (unsigned)v >= (unsigned)limit)) {
            int from = y * 256 > clipped_top ? y * 256 : clipped_top,
                to = (y + 1) * 256 < clipped_bottom ? (y + 1) * 256 : clipped_bottom;
            unsigned c;
            if (filter)
                c = sample_row(*filter, ART_SIZE, v < 0 ? 0 : v >= limit ? limit - 1 : v);
            else {
                int row = v < 0 ? 0 : v >> 16 >= size ? size - 1 : v >> 16;
                c = shade(tex[row], (unsigned)bright);
            }
            put(d + y * pitch, c + wash, (unsigned)(to - from));
            ++y, v += step;
            continue;
        }
        /* Full pixels up to the next edge or opaque span share one brightness. */
        int run = final < last ? final : last;
        if (y < solid_top && solid_top < run) run = solid_top;
        if (filter) {
            if (v + (run - 1 - y) * step >= limit) run = y + 1 + (limit - 1 - v) / step;
            unsigned bg = wash | 0xff000000u;
            taps_t mix = *filter;
            /* Keep the common four-texel loop free of both the third column and put. */
            if (fresh && !mix.w2) {
                for (; y < run; ++y, v += step) d[y * pitch] = sample_row(mix, ART_SIZE, v) + bg;
            } else {
                for (; y < run; ++y, v += step) {
                    unsigned t = sample_row(mix, ART_SIZE, v) + bg;
                    if (fresh)
                        d[y * pitch] = t;
                    else
                        put(d + y * pitch, t, 256);
                }
            }
        } else if (lift) { /* back_cover, always drawn first */
            if (step == 65536 && (v & 65535) == 32768) {
                for (; y < run; ++y, v += step) d[y * pitch] = tex[v >> 16] | 0xff000000u;
            } else {
                for (; y < run; ++y, v += step)
                    d[y * pitch] = texel_down(tex, size, v, lift->lean) | 0xff000000u;
            }
        } else if (whole) {
            for (; y < run; ++y, v += step) put(d + y * pitch, tex[v >> 16], 256);
        } else {
            for (; y < run; ++y, v += step)
                put(d + y * pitch, shade(tex[v >> 16], (unsigned)bright) + wash, 256);
        }
    }
    /* Only the first reflection row can be partial. The rest sample their midpoints,
     * stopping at the first midpoint at or past the end. */
    int reflect = h * cfs.reflect / ART_SIZE, stop = (bottom + reflect + 127) >> 8;
    int fade = reflect ? (256 << 16) / reflect : 0; /* a small reflection can round to zero */
    unsigned dim = (unsigned)bright * cfs.reflect_top >> 8;
    wash = shade(cf_paper, 256u - dim);
    if (stop > cfs.view_h) stop = cfs.view_h;
    y = (bottom + ins) >> 8;
    if (y >= 0 && y < stop && (y < solid_top || y >= solid_bottom)) {
        int from = bottom + ins, dist = ((from + (y + 1) * 256) >> 1) - bottom;
        if (dist < reflect) {
            int row = size - 1 - ((dist + below) * step >> 24);
            unsigned cov =
                (unsigned)((y + 1) * 256 - from) * (256u - (unsigned)(dist * fade >> 16)) >> 8;
            put(d + y * pitch, shade(tex[row], dim) + wash, cov);
        }
    }
    if (++y < 0) y = 0;
    while (y < stop) {
        if (y >= solid_top && y < solid_bottom) {
            y = solid_bottom;
            continue;
        }
        int run = y < solid_top && solid_top < stop ? solid_top : stop;
        int dist = y * 256 + 128 - bottom;
        /* Count back from the bottom texel and full coverage in 16.16. Subtract
         * before rounding down so these give size - 1 - floor(row) and 256 - floor(fade). */
        int row = (size << 16) - 1 - (((dist + below) * step) >> 8);
        int alpha = (257 << 16) - 1 - dist * fade;
        for (; y < run; ++y, row -= step, alpha -= fade * 256) {
            unsigned cov = (unsigned)alpha >> 16;
            unsigned t = shade(tex[row >> 16], dim) + wash;
            if (fresh)
                d[y * pitch] = shade(t, cov) | (cov - (cov >> 8)) << 24;
            else
                put(d + y * pitch, t, cov);
        }
    }
    /* The rows this body covers whole are opaque now: join them to the known span, or keep the
     * longer of the two. */
    int s0 = (clipped_top + 255) >> 8, s1 = clipped_bottom >> 8;
    s0 = s0 < 0 ? 0 : s0, s1 = s1 > cfs.view_h ? cfs.view_h : s1;
    if (s1 <= s0) return;
    if (solid_bottom > solid_top && s0 <= solid_bottom && s1 >= solid_top) {
        s0 = s0 < solid_top ? s0 : solid_top;
        s1 = s1 > solid_bottom ? s1 : solid_bottom;
    } else if (s1 - s0 <= solid_bottom - solid_top)
        return;
    f->solid_top[col] = (short)s0, f->solid_bottom[col] = (short)s1;
}

#ifdef PEQ_HOST /* host build only: the host tests' reach into this file's statics */
/* test/coverflow.py's column_fuzz: column() alone, on the caller's frame and solid span (solid[0]
 * its top, solid[1] its bottom, kept), the open page's values, the light half's paper as the
 * render takes it. */
void cf_column(unsigned *d, int pitch, short *solid, int col, const unsigned *tex, int h,
               int bright, int inset) {
    static shelf_t f;
    cf_paper = flat_page() & 0xffffff;
    f.d = d, f.pitch = pitch, f.solid_top[col] = solid[0], f.solid_bottom[col] = solid[1];
    column(&f, col, tex, h, bright, inset, 0);
    solid[0] = f.solid_top[col], solid[1] = f.solid_bottom[col];
}
/* test/coverflow.py's paper_fuzz: paper_row() alone. */
void cf_paper_row(unsigned *p, unsigned paper) { cf_paper = paper, paper_row(p, 0); }
#endif

unsigned short cf_inset[ART_SIZE] __attribute__((section(".scratch"))); /* 1/256 texel, symmetric */

/* Copy the theme's Cover Flow values to cfs. */
void cf_restyle(void) {
    pose_t rest;
    cfs = theme()->cf;
    pose(CF_ONE, &rest);
    cf_s1 = rest.s, cf_rest16 = project(&rest, CF_HALF16);
    cf_top256 = 256 * cfs.top + ART_SIZE * 256 * cfs.horizon / 100;
}
/* cf_inset follows the theme's radius, or none under square art. */
static void cf_corners(void) {
    static short filled __attribute__((section(".scratch")));
    int radius = ipod_square_art() ? 0 : cfs.radius;
    if (radius == filled) return;
    filled = (short)radius;
    int r = ART_SIZE * radius / NP_ART_RADIUS_AT;
    memset(cf_inset, 0, sizeof cf_inset);
    for (int k = 0; k < r; ++k)
        cf_inset[k] = cf_inset[ART_SIZE - 1 - k] = (unsigned short)(arc_out(r, k) * 16);
}

/* One mapping of the art across a cover, at rest (draw_cover) and in the row (draw_quad): the texel
 * (0 at the far edge) at x of n from the far edge, the near half q (of 256) times as wide as the
 * far half; 256 spaces them evenly. Posed covers keep sixteenths of a texel (width 2560,
 * x under 2560 and q at most 256). The row takes whole texels (width ART_SIZE). */
static int cf_texel(int x, int n, int q, unsigned width) {
    unsigned k = (unsigned)x * (unsigned)q * width / (unsigned)((n - x) * 256 + x * q);
    return (int)(k >= width ? width - 1 : k);
}
/* A cover's q, near and far heights hn and hf: on the screen (per hf), r, from 1 at
 * coverflow.shelf.art_persp 0 to the plane's own hn / hf at 100; over the plane's own spacing
 * (per hn), r / (hn / hf), so 100 leaves it exactly as it is. */
static int cf_art_q(int hn, int hf, int per) {
    return ((hf + (hn - hf) * cfs.art_persp / 100) << 8) / per;
}

/* A right-hand cover's pose p, mirrored to the left when side < 0. Spread (16.16)
 * brings in the wider filter as the row of letters folds back onto the shelf. */
void draw_posed(shelf_t *f, const pose_t *p, int side, const unsigned *tex, int spread) {
    if (p->bright <= 0 || !tex) return;
    int a = project(p, -CF_HALF16), b = project(p, CF_HALF16);
    int lo = (16 * CF_CX + (a < b ? a : b)) >> 4, hi = (16 * CF_CX + (a < b ? b : a)) >> 4;
    /* the edges' depths: far over near is the near edge's height over the far edge's */
    int dn = p->eye + p->zc - (CF_HALF16 * p->s >> 16), df = dn + 2 * (CF_HALF16 * p->s >> 16);
    int q = cf_art_q(df, dn, df), prev = 0, limit = WIDEN_TO * spread >> 16;
    for (int v = lo; v <= hi; ++v) { /* v: the column as if the cover were on the right */
        int col = side > 0 ? v : 2 * CF_CX - 1 - v, u, h;
        if (col < 0 || col >= CF_VIEW_W || !unproject(p, (2 * v + 1 - 2 * CF_CX) * 8, &u, &h))
            continue;
        int x = q == 256 ? u + CF_HALF16 : cf_texel(u + CF_HALF16, 2 * CF_HALF16, q, 2 * CF_HALF16);
        int k = x >> 4, d = (x & 15) - 8;
        if (side < 0) d = -d, k = ART_SIZE - 1 - k;
        if ((unsigned)k >= ART_SIZE) continue;
        const unsigned *t = tex + k * ART_SIZE;
        if (!p->s && !p->zc) /* the centre cover, texel for texel */
            column(f, col, t, h, p->bright, cf_inset[k], 0);
        else {
            int span = x - prev;
            taps_t mix = taps(t, k, d, span < limit ? span : limit, p->bright);
            column(f, col, t, h, p->bright, cf_inset[k], &mix);
        }
        prev = x;
    }
}

/* The cover t (16.16, signed) turns from the visual position, under what is drawn. */
static void draw_cover(shelf_t *f, int t, const unsigned *tex) {
    pose_t p;
    int side = t < 0 ? -1 : 1;
    arch_pose(t * side, &p);
    if (!back_pose(f, t, &p, tex)) draw_posed(f, &p, side, tex, CF_ONE);
}

/* The column at x (1/256 texel) of the square texture. Only the landing's fallback
 * thumbnail is in rows, for slant_render. */
void texel_line(unsigned *line, const unsigned *tex, int size, int rows, int x, int filtered) {
    int across = rows ? 1 : size, down = rows ? size : 1;
    x = x < 128 ? 0 : x > size * 256 - 128 ? (size - 1) * 256 : x - 128;
    const unsigned *a = tex + (x >> 8) * across, *b = x & 255 ? a + across : a;
    unsigned w = (unsigned)x & 255;
    if (filtered) w = w < 64 ? 0 : w > 192 ? 256 : 2 * w - 128; /* as in texel_down */
    if (!rows && !(w & 255))
        memcpy(line, w ? b : a, (unsigned)size * 4);
    else
        for (int y = 0; y < size; ++y) line[y] = texel_mix(a[y * down], b[y * down], w);
}

/* Left's picture already leans. Project its enclosing square: the right edge
 * extends by 256/SLANT_FAR and the height between the two edges is linear.
 * At Now Playing's position both edges are equal, so every pixel maps to itself. */
int slant_column(float p, int left, int right, int *height) {
    float far = right * (256.f / SLANT_FAR);
    float h = left + (far - left) * p;
    *height = (int)(h + .5f);
    return (int)(NP_IPOD_ART * 256 * p * far / h + .5f);
}

/* On Return, h is the visible column and height the player's enclosing square
 * projected there. During the fade, sample both pictures at each screen row
 * before mixing. Scaling one to the other first blurred the column twice.
 * The reflection reads the same finished column. */
static void lift_line(unsigned *line, lift_t *lift, const unsigned *tex, float pos, int x, int h,
                      int height, unsigned bar) {
    int n = lift->size;
    unsigned player[NP_CENT_ART], album[ART_SIZE];
    int mix = lift->weight && lift->weight < 256;
    if (lift->weight) texel_line(mix ? player : line, lift->art, n, 0, x, lift->lean);
    if (lift->weight < 256)
        texel_line(mix ? album : line, tex, ART_SIZE, 0, (int)(pos * (ART_SIZE * 256) + .5f),
                   lift->lean);
    lift->rows = lift->weight ? n : ART_SIZE;
    lift->above = lift->below = lift->weight ? (height - h) / 2 : 0;
    if (mix) {
        /* Include the two partial rows so column reads this line 1:1. In the
         * last eighth of the flight even the 209 px cover is under 167 px tall. */
        int top = lift->y - h * lift->hz / 25600;
        lift->above = top & 255, lift->below = (-(top + h)) & 255;
        lift->rows = (h + lift->above + lift->below) >> 8;
        int ds = (ART_SIZE << 20) / (h >> 4), dp = (n << 20) / (height >> 4);
        int dy = 128 - lift->above;
        int s = (dy >> 4) * ds >> 4, p = ((dy + (height - h) / 2) >> 4) * dp >> 4;
        for (int y = 0; y < lift->rows; ++y, s += ds, p += dp) {
            unsigned a = texel_down(album, ART_SIZE, s, lift->lean),
                     b = texel_down(player, n, p, lift->lean);
            line[y] = tilt_mix(a, b, lift->weight) | (a & 0xff000000u);
        }
    }
    /* Only padding is clear. Tint it for Centred without changing either texture. */
    if (bar)
        for (int y = 0; y < lift->rows; ++y)
            if (!line[y]) line[y] = bar;
}

/* A cover whose near and far edges have left its pose, between xl and xr (1/16 px right of the
 * centre line), its height hl to hr (1/256 px) straight across; the shorter edge is the far one. */
void draw_quad(shelf_t *f, int xl, int xr, int hl, int hr, const unsigned *tex, int bright,
               unsigned bar) {
    int lo = (16 * CF_CX + xl) >> 4, hi = (16 * CF_CX + xr) >> 4;
    int left = hr < hl, hf = left ? hr : hl, q = hf > 0 ? cf_art_q(hl + hr - hf, hf, hf) : 256;
    lo = lo < 0 ? 0 : lo, hi = hi >= CF_VIEW_W ? CF_VIEW_W - 1 : hi;
    for (int col = lo; xr > xl && col <= hi; ++col) {
        int dx = (2 * col + 1 - 2 * CF_CX) * 8 - xl;
        if (dx < 0 || dx >= xr - xl) continue;
        float p = (float)dx / (float)(xr - xl);
        int k = cf_texel(left ? xr - xl - dx : dx, xr - xl, q, ART_SIZE);
        k = left ? ART_SIZE - 1 - k : k;
        const unsigned *t = tex + k * ART_SIZE;
        unsigned line[NP_CENT_ART];
        int h = (int)((float)hl + (float)(hr - hl) * p);
        if (f->lift) {
            lift_t *lift = f->lift;
            if (lift->weight && (lift->size <= ART_SIZE || lift->size > NP_CENT_ART)) return;
            float u = left ? 1 - p : p, s = u * (float)q / (256 * (1 - u) + u * (float)q);
            float pos = left ? 1 - s : s;
            int height = h;
            int x = lift->lean ? slant_column(p, hl, hr, &height)
                               : (int)(pos * (float)(lift->size * 256) + .5f);
            lift_line(line, lift, tex, pos, x, h, height, bar);
            t = line;
        }
        column(f, col, t, h, bright, cf_inset[k], 0);
    }
}

/* Covers decoded either side: more under a thumb theme, whose row shows about 11. */
static int fx_reach(void) { return cfs.thumb ? CF_WIDE_REACH : CF_REACH; }

/* Whether the shelf draws its cover t (16.16) out. Still (nothing moving: cf_still, set only for
 * coverflow_paint's and flip_sides' own renders), the seven it always has. Moving, all of the
 * ring, fx_reach each side: the cover coming in at either edge is whole from its first pixel, its
 * reflection too, and the ring's ends add nothing to the frame. */
static int cf_still, fx_still; /* fx_still: the frame's, drawn */
#ifdef PEQ_HOST                /* host build only: the host tests' reach into this file's statics */
void cf_shelf_still(int still) { cf_still = still; }
#endif
static int shelf_draws(int t) { return !cf_still || ABS(t) <= CF_REACH * CF_ONE; }

/* The ring slot of the k-th nearest pair's nearer (i 0) or farther (i 1) cover at frac: the side
 * the position is moving away from is farther. */
static int slot(int frac, int k, int i) {
    return (i == 0) == (frac < 0) ? CF_REACH - k : CF_REACH + k;
}

/* The shelf at frac (16.16, -CF_ONE/2 to under CF_ONE/2) past its centre cover: ring[j] is the
 * texture of the cover j - CF_REACH from the centre, or 0 to leave it out, j from CF_REACH -
 * fx_reach to CF_REACH + fx_reach. Nearest first; nearer covers and their reflections overlap
 * farther ones. */
void coverflow_render(unsigned *d, int pitch, int frac, const unsigned *const *ring) {
    if (!cfs.eye) cf_restyle(); /* once, for callers which render without opening the page */
    cf_corners();
    cf_paper = back_paper(flat_page() & 0xffffff); /* 0xRRGGBB: the texels' order, the screen's */
    shelf_t f;
    f.d = d, f.pitch = pitch, f.lift = 0;
    for (int x = 0; x < CF_VIEW_W; ++x) f.solid_top[x] = -1, f.solid_bottom[x] = 0;
    for (int y = 0; y < cfs.view_h; ++y) memset(d + y * pitch, 0, CF_VIEW_W * 4);
    if (th.on && th.fold)
        draw_fold(&f, ring, fold_t16(), th.lean < 0 ? -1 : 1, (int)(th.fold_off * CF_ONE));
    else if (th.on && (th.jump || th.lead))
        draw_row(&f, frac, ring);
    else
        for (int k = 0; k <= fx_reach(); ++k)
            for (int i = 0; i < (k ? 2 : 1); ++i) {
                int j = slot(frac, k, i), t = (j - CF_REACH) * CF_ONE - frac;
                if (shelf_draws(t)) draw_cover(&f, t, ring[j]);
            }
    /* Over black, or Light Mode's paper as the page's black flips to it, opaque, as stock copies it
     * (opaque_frame): stock's blends and Night Shift read the alpha it leaves on the screen. The
     * texels are the screen's BGRA8888 already. */
    /* A glass panel keeps the shelf behind it. Classic's turn uses plain paper. */
    const unsigned *bg = fx.blurred && (!fl.panel || card_theme_glass())
                             ? (const unsigned *)bitmap_lock_buffer_for_read(fx.blur)
                             : 0;
    int line = bg ? (int)bitmap_get_line_length(fx.blur) / 4 : 0;
    int bar = bg ? 320 - client_h() : 0;
    for (int y = 0; y < cfs.view_h; ++y) {
        unsigned *p = d + y * pitch;
        if (bg && y + bar < BLUR_SHELF_H) {
            paper_row(p, bg + (y + bar) * line);
        } else if (cf_paper) {
            paper_row(p, 0);
        } else {
            int x = CF_VIEW_W; /* just the alpha byte of each BGRA pixel */
#pragma GCC unroll 15
            do ((unsigned char *)p++)[3] = 255;
            while (--x);
        }
    }
    if (bg) bitmap_unlock_buffer(fx.blur);
}

/* The ring offset of the frontmost cover body (not its reflection) drawn at frame pixel x, y at
 * frac, or CF_MISS; nearest first, in the drawing order, rounded corners (iPod) left out, and only
 * the covers the frame on the screen draws (a still one, at rest, the seven). With no thumb, a
 * cover fading out at the edge, under a quarter bright, is no target. */
int coverflow_hit(int frac, int x, int y) {
    for (int k = 0; k <= (fx_still ? CF_REACH : fx_reach()); ++k)
        for (int i = 0; i < (k ? 2 : 1); ++i) {
            int j = slot(frac, k, i), t = (j - CF_REACH) * CF_ONE - frac, side = t < 0 ? -1 : 1;
            int v = side > 0 ? x : 2 * CF_CX - 1 - x, u, h;
            pose_t p;
            pose(t * side, &p);
            if (p.bright < 64 || !unproject(&p, (2 * v + 1 - 2 * CF_CX) * 8, &u, &h)) continue;
            int ins = h * cf_inset[(u + CF_HALF16) >> 4] / (ART_SIZE * 256), top = CF_TOP256(h);
            if ((y << 8) + 128 >= top + ins &&
                (y << 8) + 128 < top + h - ins) /* column()'s corners */
                return j - CF_REACH;
        }
    return CF_MISS;
}

/* The texture pool: fx_reach's either side (fx_base), then the placeholder; going by letters, up to
 * FX_POOL with fx.more's. */
int fx_base(void) { return 2 * fx_reach() + 1; }
int fx_slots(void) { return fx.more ? FX_POOL : fx_base(); }
cf_depth_t fx __attribute__((section(".scratch")));
unsigned *fx_buf(int i) { /* slot i's texture */
    return i < fx_base() ? fx.tex + i * CF_TEXELS : fx.more + (i - fx_base()) * CF_TEXELS;
}

/* Source positions along one axis of the fitted picture. The shelf samples
 * the padded square. The player starts at the picture's top left and steps
 * in 24.8 as ringnav_blend does. Positions outside the image are bars. */
static void fit_axis(unsigned short *at, unsigned size, unsigned span, unsigned side) {
    if (size == ART_SIZE) {
        for (unsigned i = 0; i < size; ++i)
            at[i] = (unsigned short)(i * side / ART_SIZE - (side - span) / 2);
    } else {
        unsigned n = size * span / side;
        if (!n) n = 1;
        unsigned start = (size - n) / 2, step = span * 256 / n;
        for (unsigned i = 0; i < size; ++i)
            at[i] = i - start < n ? (unsigned short)((i - start) * step >> 8) : 0xffff;
    }
}

#define CF_DISC (~1u) /* use the disc's own grey under its transparent corners */
/* A 32-bit image into a square of screen pixels, by columns. Left's already
 * tilted cover occupies the first square of the frame above its reflection. */
int cf_pixels(unsigned *bitmap, unsigned *out, unsigned size, unsigned bar, int lean) {
    static const unsigned char at[4][4] = BITMAP_RGBA_AT;
    unsigned w = bitmap[0], h = lean ? w : bitmap[1], format = ((unsigned short *)bitmap)[7] - 1u;
    unsigned stride = bitmap_get_line_length(bitmap);
    if (size > NP_CENT_ART || h > bitmap[1] || format >= 4 || !cover_rows(w, h, stride)) return 0;
    const unsigned char *data = bitmap_lock_buffer_for_read(bitmap);
    if (!data) return 0;
    unsigned short sx[NP_CENT_ART], sy[NP_CENT_ART];
    unsigned side = w > h ? w : h;
    unsigned paper = RGBA(flat_page());
    if (bar == CF_DISC) {
        bar = data[4 * (w / 2) + at[format][0]];
        paper = bar * 0x010101u;
    }
    unsigned pad = bar == CF_CLEAR ? 0 : 0xff000000u | bar * 0x010101u;
    fit_axis(sx, size, w, side);
    fit_axis(sy, size, h, side);
    for (unsigned y = 0; y < size; ++y)
        for (unsigned x = 0; x < size; ++x)
            out[x * size + y] =
                sy[y] >= h || sx[x] >= w
                    ? pad
                    : cover_pixel(data + sy[y] * stride + 4 * sx[x], at[format], paper);
    bitmap_unlock_buffer(bitmap);
    return 1;
}

int cf_decode(const char *url, unsigned *out, int unload, unsigned bar) {
    unsigned bitmap[64]; /* bitmap_t */
    if (widget_load_image(cf.page, url, bitmap)) return 0;
    int ok = cf_pixels(bitmap, out, ART_SIZE, bar, 0);
    if (unload) widget_unload_image(cf.page, bitmap);
    return ok;
}

/* The n x n square t turned about its diagonal, in place: rows to columns and back. */
void cf_transpose(unsigned *t, int n) {
    for (int y = 0; y < n; ++y)
        for (int x = y + 1; x < n; ++x) {
            unsigned a = t[y * n + x];
            t[y * n + x] = t[x * n + y], t[x * n + y] = a;
        }
}

void fx_close(void) {
    ld_quit();
    if (fx.blur) bitmap_destroy(fx.blur);
    if (fx.frame) bitmap_destroy(fx.frame);
    free(fx.tex);
    free(fx.more);
    memset(&fx, 0, sizeof(fx));
}

static int shelf_look(void) { return ipod_light() | pod_value(POD_CF_BLUR) << 1; }

static void fx_placeholder(void) {
    unsigned *placeholder = FX_PLACEHOLDER;
    if (!cf_decode(PLACEHOLDER, placeholder, 0, pod_value(POD_CF_BLUR) ? CF_DISC : 0))
        for (int i = 0; i < CF_TEXELS; ++i) placeholder[i] = 0xff3a3a3au;
    fx.style = shelf_look();
}
/* A w x h bitmap of format (1 RGBA8888, or LCD_BGRA8888) the renderers fill whole, so flagged
 * opaque; 0 when out of memory. Stock's draw_image copies an opaque 1:1 image of the screen's own
 * format a row at a time (image_copy, 0x68cec8) and blends any other, at 12 times the cost. */
void *opaque_frame(int w, int h, int format) {
    void *b = bitmap_create_ex(w, h, w * 4, format);
    if (b) *(unsigned short *)((char *)b + 0xc) |= 1; /* BITMAP_FLAG_OPAQUE */
    return b;
}

/* The frame and every texture at once, or neither: the flat covers then stand in. Under a thumb
 * theme 16 slots, 1.6 MB. */
int fx_open(void) {
    fx.frame = opaque_frame(CF_VIEW_W, cfs.view_h, LCD_BGRA8888);
    fx.tex = fx.frame ? calloc((unsigned)(fx_base() + 1), CF_TEXELS * 4) : 0;
    if (!fx.tex) {
        fx_close();
        return 0;
    }
    fx_placeholder();
    return 1;
}

/* Album a's art as a file:// url once its file exists (its cache file, a playlist's from
 * playlist_art.c, which queues a build until then), else 0: a card, or no art yet. */
int art_url(char *url, unsigned a) {
    void *r = a < deque_size(cf.albums) ? deque_at(cf.albums, a) : 0;
    if (!r) return 0;
    if (cf.scoped == APP_COVERS) return addon_cover_art(a, url); /* the app's file */
    if (cf.scoped == PLAYLISTS) return playlist_art(I(r, REC_DISC), P(r, REC_TITLE), 0, url, 600);
    art_path(url + 7, album_key(r), "");
    /* Asks the image cache for a cover only once its file exists, the worker having written it.
     * V1.32's cache kept a failed load until a reboot; V1.39's keeps none, so this only spares the
     * failed loads. url is "file://" + the path. */
    return !access(url + 7, 0);
}

/* Album a's art into pool slot i: its half copy when half will do and it has one (never a
 * playlist's or a card app's: they have none), else its art_url decoded, else the placeholder (no
 * art, or a card). */
void fx_fill(int i, int a, int half) {
    unsigned *buf = fx_buf(i);
    char url[600] = "file://";
    fx.art[i] = FX_PLACEHOLDER, fx.half[i] = 0;
    if ((unsigned)a >= deque_size(cf.albums)) return;
    if (half && cf.scoped != PLAYLISTS && cf.scoped != APP_COVERS &&
        half_read(album_key(deque_at(cf.albums, (unsigned)a)), buf))
        fx.art[i] = buf, fx.half[i] = 1;
    /* The shelf and flip ignore alpha, so clear bars draw black until Return colours them. */
    else if (art_url(url, (unsigned)a) && cf_decode(url, buf, 1, CF_CLEAR))
        fx.art[i] = buf;
}

/* want's k albums + 1 and album a (of n, round the ring) if it isn't one, while the pool has room;
 * fx_around: the window r either side of album c, nearest first. */
static int fx_want(int *want, int k, int a, int n) {
    a = (a % n + n) % n + 1;
    for (int i = 0; i < k; ++i)
        if (want[i] == a) return k;
    if (k < fx_slots()) want[k++] = a;
    return k;
}
static int fx_around(int *want, int k, int c, int n, int r) {
    for (int m = 0; m <= 2 * r; ++m) k = fx_want(want, k, c + (m & 1 ? (m + 1) / 2 : -m / 2), n);
    return k;
}
/* album + 1's pool slot, or a free one taken for it; -1 with none free */
int fx_slot(int album) {
    int i = 0, free = -1;
    for (; i < fx_slots() && fx.album[i] != album; ++i)
        if (!fx.album[i] && free < 0) free = i;
    if (i < fx_slots()) return i;
    if (free >= 0) fx.album[free] = album, fx.art[free] = 0, fx.half[free] = 0;
    return free;
}

/* With Fast Navigation on a frame's loads stop at FX_BUDGET_MS, FX_ENTER_MS in the entry and
 * FX_LETTERS_MS going by letters, or FX_SLACK_MS in a frame FX_LATE_MS or more after the last
 * (docs/internals.md#coverflow-thumb); off, 1.7.6's FX_DECODES a frame. */
#define FX_DECODES 2
#define FX_BUDGET_MS 8
#define FX_ENTER_MS 2   /* the entry's budget */
#define FX_LETTERS_MS 1 /* going by letters' */
#define FX_SLACK_MS 10  /* a late frame's going by letters */
#define FX_LATE_MS 30   /* two refreshes of 16.7 ms, less some jitter */
/* album a within r albums of album c, round the ring of n */
static int fx_near(int a, int c, int n, int r) {
    int d = ((a - c) % n + n) % n;
    return d <= r || n - d <= r;
}
/* Letters over (any landing on album c, painted or not, or a touch): the loader asked for nothing
 * more, so it parks after the read in hand and the UI thread never waits on it; the covers kept
 * away from c are dropped, so c's window, in fx.more's slots or not, takes the base slots, those in
 * fx.more's move to the free ones before it, and fx.more goes. ponytail: the thread and its stage
 * (LD_SLOTS half copies, 0.8 MB) stay until the page closes (fx_close joins it); join here once no
 * request is LD_READ if that memory is wanted back. */
void fx_unletter(int c) {
    if (fx.ld_on > 0)
        ld_ask(0, 0);
    else if (fx.ld_on < 0)
        ld_quit(); /* a start that failed: tried again by the next letters */
    if (!fx.more && !fx.no_more) return;
    int n = cf.albums ? (int)deque_size(cf.albums) : 0;
    for (int i = 0; n && i < FX_POOL; ++i)
        if (fx.album[i] && !fx_near(fx.album[i] - 1, c, n, fx_reach())) fx.album[i] = 0;
    for (int i = fx_base(), j = 0; fx.more && i < FX_POOL; ++i) {
        if (!fx.album[i]) continue;
        while (j < fx_base() && fx.album[j]) ++j;
        if (j < fx_base()) {
            fx.album[j] = fx.album[i], fx.half[j] = fx.half[i], fx.art[j] = fx.art[i];
            if (fx.art[i] == fx_buf(i)) fx.art[j] = memcpy(fx_buf(j), fx_buf(i), CF_TEXELS * 4);
        }
        fx.album[i] = 0;
    }
    free(fx.more);
    fx.more = 0, fx.no_more = 0;
}
/* fx_window's want (albums + 1), in the order it loads, and how many: the window r either side of
 * c; going by letters (lean), the letter's gone to first, then c's, the albums ahead towards it and
 * the letters' either side. */
static int fx_wanted(int *want, int c, int n, int r, int lean) {
    if (!lean) return fx_around(want, 0, c, n, r);
    /* each letter's window sh on from its first album, as it is with the row there */
    int at = I(cf.slide, SLIDE_INDEX), sh = coverflow_window(0), to = at + cf_round(th.goal);
    int k = fx_around(want, 0, to + sh, n, r);
    k = fx_around(want, k, c, n, r);
    int go = cf_round(th.goal) - cf_round(th.pos), dir = go < 0 ? -1 : 1;
    for (int d = r + 1; d < ABS(go) - r && d <= r + CF_WIDE; ++d)
        k = fx_want(want, k, c + dir * d, n);
    to = (to % n + n) % n;
    if (fx.letters_at != to + 1) {
        unsigned letter;
        fx.letters_at = to + 1;
        fx.next = coverflow_letter_next(cf.slide, to, 1, n, &letter);
        fx.prev = coverflow_letter_next(cf.slide, to, -1, n, &letter);
    }
    return fx_around(want, fx_around(want, k, fx.next + sh, n, r), fx.prev + sh, n, r);
}
/* The covers wanted around album c of n stay loaded, others are dropped as movement crosses albums;
 * ring gets each ring slot's texture: ring[j] the cover j - CF_REACH from the centre, so a thumb
 * theme's goes either side of the seven (the callers' wide). A small library repeats albums round
 * the ring, as the slide_menu wraps. Wanted: the window on the screen and, going by letters, the
 * window of the letter gone to, the albums ahead towards it and the letters' either side; half
 * copies from the loader (ld_ask) going by letters, the rest decoded, within a frame's budget, the
 * order and the rules in docs/internals.md#coverflow-thumb. A cover not loaded shows the
 * placeholder until a later frame (fx.todo) loads it. */
static void fx_window(int c, int n, const unsigned **ring) {
    int want[FX_POOL], r = fx_reach();
    unsigned t0 = (unsigned)time_now_ms();
    int lean = th.on && th.jump && th.enter <= 0, late = (int)(t0 - fx.paint_at) >= FX_LATE_MS;
    int half = th.on && (th.jump || th.fold), full = !th.on || (lean && th.pos == th.goal), any = 0;
    fx.paint_at = t0;
    /* With no room for the letters' windows, the screen's alone, which always fits. The calloc is
     * an mmap the kernel's overcommit grants whatever is free, so short of MemAvailable for it and
     * MP4_SPARE_KB more it is not tried: else its pages, filled, would bring the OOM killer. */
    if (half && !fx.more && !fx.no_more) {
        unsigned size = (unsigned)(FX_POOL - fx_base()) * CF_TEXELS * 4;
        fx.no_more = mem_available_kb() < size / 1024 + MP4_SPARE_KB ||
                     !(fx.more = calloc((unsigned)(FX_POOL - fx_base()), CF_TEXELS * 4));
    }
    if (half && !fx.more) lean = 0;
    int k = fx_wanted(want, c, n, r, lean);
    for (int i = 0; i < fx_slots(); ++i) {
        int keep = 0;
        for (int j = 0; j < k; ++j) keep |= fx.album[i] == want[j];
        if (!keep) fx.album[i] = 0;
    }
    int budget = !lean  ? th.on && th.jump ? FX_ENTER_MS : FX_BUDGET_MS
                 : late ? FX_SLACK_MS
                        : FX_LETTERS_MS;
    int big = pod_value(POD_BIG_LIB), decodes = FX_DECODES;
    fx.todo = 0;
    if (half || fx.ld_on > 0) ld_ask(want, half ? k : 0);
    if (!half) fx_unletter(c);
    for (int up = 0; up < 2; ++up)
        for (int m = 0; m < k; ++m) {
            int i = fx_slot(want[m]), h = half && !up,
                s = h && fx.ld_on > 0 ? ld_find(want[m]) : -1;
            int near = fx_near(want[m] - 1, c, n, r);
            if (up ? !(near && full && fx.half[i]) : fx.art[i] != 0) continue;
            if (h && fx.ld_on > 0 && (s < 0 || ld_state(s) != LD_READY)) { /* still on the card */
                fx.todo = 1;
                continue;
            }
            unsigned t = (unsigned)time_now_ms();
            int spent = (int)(t - t0) + (h && (s < 0 || fx.ld[s].ok) ? fx.half_ms : fx.full_ms);
            /* Off the thumb and the scrub, the shelf's covers load at once */
            if ((!th.on && !coverflow_position_held() && !up && m <= 2 * CF_REACH) ||
                (big ? !any || spent <= budget : decodes-- > 0)) {
                if (s >= 0)
                    ld_take(s, i, want[m] - 1);
                else
                    fx_fill(i, want[m] - 1, h);
                if (fx.art[i] != FX_PLACEHOLDER) /* a copy wanted and none there: a decode's */
                    *(fx.half[i] ? &fx.half_ms : &fx.full_ms) = (int)((unsigned)time_now_ms() - t);
                any = 1;
                if (near) fx.drawn = 0;
            } else {
                fx.todo = 1;
            }
        }
    for (int j = -r; j <= r; ++j) {
        int i = fx_slot(((c + j) % n + n) % n + 1);
        ring[j + CF_REACH] = i >= 0 && fx.art[i] ? fx.art[i] : FX_PLACEHOLDER;
    }
}

#ifdef PEQ_HOST /* host build only: the host tests' reach into this file's statics */
/* For test/coverflow.py: album a's art in the pool: 0 none, 1 its half copy, 2 its own, 3 the
 * placeholder. */
int cf_fx_has(int a) {
    for (int i = 0; i < fx_slots(); ++i)
        if (fx.album[i] == a + 1 && fx.art[i])
            return fx.art[i] == FX_PLACEHOLDER ? 3 : fx.half[i] ? 1 : 2;
    return 0;
}
unsigned cf_album_key(int a) { return album_key(deque_at(cf.albums, (unsigned)a)); }
/* What letters hold: 1 fx.more, 2 the loader's stage, 4 its thread; 8 a slot past the pool's end
 * kept, or art in none of its own texture, the placeholder or nothing. */
int cf_fx_letters(void) {
    int bad = 0;
    for (int i = 0; i < FX_POOL; ++i)
        bad |= fx.album[i] && (i >= fx_slots() || (fx.art[i] && fx.art[i] != FX_PLACEHOLDER &&
                                                   fx.art[i] != fx_buf(i)));
    return (fx.more != 0) | (fx.stage != 0) << 1 | (fx.ld_on > 0) << 2 | bad << 3;
}
#endif

/* The covers round album c of n for this frame, in Light Mode's colours. */
static void fx_ring(int c, int n, const unsigned **ring) {
    if (fx.style != shelf_look()) {
        fx_placeholder();
        if (fx.blurred) bar_background_changed();
        fx.blurred = 0;
        memset(fx.album, 0, sizeof fx.album); /* decoded art may have transparent corners too */
        fx.drawn = 0;
    }
    fx_window(c, n, ring);
    if (coverflow_bounded(cf.slide)) /* no wrap: only the artist's real neighbours, never repeats */
        for (int j = -fx_reach(); j <= fx_reach(); ++j)
            if ((unsigned)(c + j) >= (unsigned)n) ring[j + CF_REACH] = 0;
}

/* The flip (docs/ipod.md#cover-flow), under Classic's painter: Centre on a cover turns it
 * about the vertical axis on the centre line, right edge toward the viewer, and it grows into the
 * tracks panel on its back, the side covers parting; Return runs the same path backwards. The
 * shelf's frame, rendered once without the centre cover, holds the side covers. fl.frame and
 * fl.back live only while a turn runs (about 776 KB): at rest the panel stands over the shelf's
 * frame, parted, drawn as it is. */
#define FLIP_EYE_Y 147 /* the row the eye looks along, the frame's middle */
cf_flip_t fl __attribute__((section(".scratch")));

/* The flip's turn, or the landing from its click until its motion ends (coverflow_land.c). */
int coverflow_turning(void) { return fl.dir != 0 || land_turning(); }

/* Where the turn stands (16.16, the cover's 0 to the panel's CF_ONE) at ms of FLIP_MS, dir 1 to
 * the panel and -1 back: the landing's cubic ease-out either way, so it moves from the press. */
int coverflow_flip_eased(int ms, int dir) {
    int e = (int)(land_ease((float)ms / FLIP_MS) * CF_ONE);
    return dir > 0 ? e : CF_ONE - e;
}

/* The frame at e (16.16, the cover's 0 to the panel's CF_ONE), BGRA8888 as the screen, from tex:
 * the side covers (CF_VIEW_W x view_h, the shelf's frame), the cover (a texture), the back. e sets
 * the turn (180 degrees), the parting and, linearly, the quad's size and place. A flat BACK_W wide
 * face seen from FLIP_EYE: the size shrinks x and y but not depth, so u (-1 to 1 across the face,
 * 12 bits) reaches 147 px towards the eye at any size. Each screen column is one texture column,
 * nearest, its slanted ends by row coverage. */
void coverflow_flip_render(unsigned *d, int pitch, int e, const unsigned *const tex[3]) {
    unsigned paper = bgra(flip_paper());
    int blurred = fx.blurred && card_theme_glass();
    int part = FLIP_PART * e >> 16, right = CF_CX + part;
    for (int y = 0; y < FLIP_H; ++y) {
        unsigned *o = d + y * pitch;
        const unsigned *s = tex[0] + y * CF_VIEW_W;
        int shelf = y < cfs.view_h, from = shelf ? CF_CX - part : 0, to = shelf ? right : CF_VIEW_W;
        if (shelf) {
            memcpy(o, s + part, (unsigned)from * 4);
            memcpy(o + right, s + CF_CX, (unsigned)(CF_VIEW_W - right) * 4);
        }
        if (shelf && blurred)
            memcpy(o + from, s + from, (unsigned)(to - from) * 4);
        else
            for (int x = from; x < to; ++x) o[x] = paper;
    }
    /* cos and sin of 180 e from the quarter's table, mirrored past 90 */
    int a = e <= CF_ONE / 2 ? e : CF_ONE - e, pos = a * 32, i = pos >> 16, f = (pos & 65535) >> 4;
    int c = cf_cos90[i] + (i < 16 ? (cf_cos90[i + 1] - cf_cos90[i]) * f >> 12 : 0);
    int sn = cf_sin90[i] + (i < 16 ? (cf_sin90[i + 1] - cf_sin90[i]) * f >> 12 : 0);
    int back = a != e, at = e >> 4; /* at: 12 bits */
    const unsigned *t = tex[back ? 2 : 1];
    if (!c || !t) return; /* edge on */
    int aw = back ? BACK_W : ART_SIZE, ah = back ? BACK_H : ART_SIZE;
    int half = CF_HALF16 + (16 * (BACK_W / 2 - ART_SIZE / 2) * at >> 12); /* half width, 1/16 px */
    int top = 256 * cfs.top + (256 * (PANEL_Y - cfs.top) * at >> 12);     /* 1/256 px */
    int bottom = top + ART_SIZE * 256 + (256 * (BACK_H - ART_SIZE) * at >> 12),
        eye_y = 256 * FLIP_EYE_Y;
    int depth = sn * (BACK_W / 2) / FLIP_EYE, cw = half * (back ? -c : c) >> 12;
    for (int x = 0; x < CF_VIEW_W; ++x) {
        int dx = (2 * x + 1 - 2 * CF_CX) * 8, den = cw + (dx * depth >> 12);
        if (!den) continue;
        int u = dx * 65536 / den;
        if (u < -4096 || u >= 4096) continue;
        int k = (1 << 28) / (65536 - (depth * u >> 12)); /* the eye's scale there, 12 bits */
        int y0 = eye_y + ((top - eye_y) * k >> 12), y1 = eye_y + ((bottom - eye_y) * k >> 12);
        int h = y1 - y0;
        if (h < 16) continue;
        int col = (back ? 4095 - u : u + 4096) * aw >> 13, step = (ah << 20) / (h >> 4);
        int ins = back ? 0 : h * cf_inset[col] / (ART_SIZE * 256), from = y0 + ins, to = y1 - ins;
        int first = from >> 8, last = (to - 1) >> 8, y = first < 0 ? 0 : first;
        unsigned *o = d + y * pitch + x;
        /* the texel column: the back is a capture, by rows; the front a texture, by columns */
        const unsigned *tc = back ? t + col : t + col * ART_SIZE;
        int down = back ? aw : 1;
        for (; y <= last && y < FLIP_H; ++y, o += pitch) {
            unsigned px = tc[texel_row(y << 8, y0, step, ah) * down];
            px |= 0xff000000u; /* both the screen's: the back a capture, the front a texture */
            if (y != first && y != last) {
                *o = px;
                continue;
            }
            int a0 = y << 8 > from ? y << 8 : from, a1 = (y + 1) << 8 < to ? (y + 1) << 8 : to;
            *o = tilt_mix(*o, px, (unsigned)(a1 - a0)) | 0xff000000u;
        }
    }
}

static void shelf_blur(int c, const unsigned *tex) {
    static const unsigned char bgra[] = { 2, 1, 0, 3 };
    int previous = fx.blurred;
    if (!tex || tex == FX_PLACEHOLDER)
        fx.blurred = 0;
    else if (fx.blurred != c + 1)
        fx.blurred = cover_blur(&fx.blur, (const unsigned char *)tex, bgra, ART_SIZE, ART_SIZE,
                                ART_SIZE * 4, BLUR_SHELF)
                         ? c + 1
                         : 0;
    if (fx.blurred != previous) bar_background_changed();
}

/* The side covers round cf.album, in the shelf's frame, which is drawn afresh back on the shelf;
 * the cover is the ring's middle: the no-art cover when it has no texture. */
void flip_sides(void) {
    const unsigned *wide[CF_WIDE], **ring = wide + CF_WIDE_REACH - CF_REACH;
    fx_ring(cf.album, (int)widget_count_children(cf.slide), ring);
    fl.front = ring[CF_REACH];
    if (card_theme_glass() && pod_value(POD_CF_BLUR)) shelf_blur(cf.album, fl.front);
    ring[CF_REACH] = 0;
    unsigned *d = (unsigned *)bitmap_lock_buffer_for_write(fx.frame);
    cf_still = 1; /* the flip turns a cover at rest */
    if (d) {
        coverflow_render(d, (int)(bitmap_get_line_length(fx.frame) / 4), 0, ring);
        bitmap_unlock_buffer(fx.frame);
    }
    cf_still = 0;
    fx.drawn = 0;
    fl.light = ipod_light();
}

/* White on the header in either half: the grey Light Mode turns white. On the card's paper stock's
 * raw white, which Light Mode turns to the ink, as the hold card's title. */
void panel_ink(void) {
    unsigned white = fl.card ? 0xffffffu : unflip(255) * 0x010101u;
    widget_set_prop_int(fl.title, "style:normal:text_color", (int)(0xff000000u | white));
    widget_set_prop_int(fl.artist, "style:normal:text_color", (int)(0xc0000000u | white));
}

/* The panel BACK_W wide from (x, y), h rows, its header head: before its rows (over 0) its paper
 * and the header's fill, after them (over 1) the header's shadow over the rows and a 1 px border
 * just outside it, flat and opaque, so its four sides are one colour whatever lies under them
 * (a translucent ring took Cover Flow's sides under it). Shared with dialogs.c's hold menu. */
void coverflow_panel_paint(canvas_t *canvas, int x, int y, int head, int h, int over) {
    if (!over) {
        stock_canvas_set_fill_color(canvas, (ipod_light() ? scheme()->paper : 0) | 0xff000000u);
        canvas_fill_rect(canvas, x, y, BACK_W, h);
        for (int j = 0; j < head; ++j) {
            unsigned rgb = RGBA(mix(0x6d8db2, 0x8bacd0, j, head - 1)) & 0xffffff;
            stock_canvas_set_fill_color(canvas, rgb | 0xf0000000u);
            canvas_fill_rect(canvas, x, y + j, BACK_W, 1);
        }
        return;
    }
    static const unsigned char shadow[8] = { 0, 28, 54, 50, 41, 27, 14, 0 };
    for (int j = 0; j < 8; ++j) {
        stock_canvas_set_fill_color(canvas, (unsigned)shadow[j] << 24);
        canvas_fill_rect(canvas, x, y + head - 2 + j, BACK_W, 1);
    }
    stock_canvas_set_fill_color(canvas, RGBA(ipod_light() ? 0xb4b9c0 : 0x333333));
    canvas_fill_rect(canvas, x - 1, y - 1, BACK_W + 2, 1);
    canvas_fill_rect(canvas, x - 1, y + h, BACK_W + 2, 1);
    canvas_fill_rect(canvas, x - 1, y, 1, h);
    canvas_fill_rect(canvas, x + BACK_W, y, 1, h);
}

/* The panel's paint (coverflow_panel_paint), or the card's on the shelf's ground (fl.card). */
static void panel_paint(canvas_t *canvas, int over) {
    rect_t card = { 1, 1, BACK_W - 2, fl.card };
    if (!fl.card) {
        coverflow_panel_paint(canvas, 0, 0, PANEL_HEAD, BACK_H, over);
        return;
    }
    if (!over) {
        stock_canvas_set_fill_color(canvas, flip_paper());
        canvas_fill_rect(canvas, 0, 0, BACK_W, BACK_H);
        if (fx.blurred && card_theme_glass()) {
            int y = 320 - client_h() + PANEL_Y;
            int src[4] = { PANEL_X, y, BACK_W, BLUR_SHELF_H - y };
            int dst[4] = { 0, 0, BACK_W, src[3] };
            canvas_draw_image(canvas, fx.blur, src, dst);
        }
    }
    /* Glass draws its border inside the box. Match the flat card's outer ring. */
    int glass = card_theme_glass();
    if (glass && over) card = (rect_t){ 0, 0, BACK_W, fl.card + 2 };
    hold_card_flat(canvas, &card, PANEL_HEAD - 1 + glass, over, 0);
}

/* ringnav_paint over the panel's widgets; 1 when w was the frame's. */
static int flip_paint(widget_t *w, canvas_t *canvas) {
    if (w == fl.sheet || w == fl.panel) /* the sheet first in the panel, the panel last */
        panel_paint(canvas, w == fl.panel);
    if (w != cf.covers) return 0;
    if (fl.light != ipod_light()) {
        flip_sides();
        panel_ink();
        fl.drawn = -1;
    }
    if (!fl.frame) { /* at rest: the turn's last frame where the panel doesn't cover it */
        unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
        int h = cfs.view_h, side = CF_VIEW_W - CF_CX - FLIP_PART;
        int ls[4] = { FLIP_PART, 0, CF_CX - FLIP_PART, h }, ld[4] = { 0, 0, CF_CX - FLIP_PART, h };
        int rs[4] = { CF_CX, 0, side, h }, rd[4] = { CF_CX + FLIP_PART, 0, side, h };
        canvas_draw_image(canvas, fx.frame, ls, ld);
        canvas_draw_image(canvas, fx.frame, rs, rd);
        stock_canvas_set_fill_color(canvas, flip_paper());
        if (fx.blurred && card_theme_glass()) {
            int gap[4] = { CF_CX - FLIP_PART, 0, 2 * FLIP_PART, h };
            canvas_draw_image(canvas, fx.frame, gap, gap);
        } else
            canvas_fill_rect(canvas, CF_CX - FLIP_PART, 0, 2 * FLIP_PART, h);
        canvas_fill_rect(canvas, 0, h, CF_VIEW_W, FLIP_H - h);
        stock_canvas_set_fill_color(canvas, fill);
        return 1;
    }
    int ms = (int)((unsigned)time_now_ms() - fl.t0);
    int e = !fl.dir ? CF_ONE : coverflow_flip_eased(ms, fl.dir);
    if (e != fl.drawn) {
        unsigned *d = (unsigned *)bitmap_lock_buffer_for_write(fl.frame);
        const unsigned *tex[3] = { (const unsigned *)bitmap_lock_buffer_for_read(fx.frame),
                                   fl.front, fl.back };
        if (d && tex[0])
            coverflow_flip_render(d, (int)(bitmap_get_line_length(fl.frame) / 4), e, tex);
        if (tex[0]) bitmap_unlock_buffer(fx.frame);
        if (d) bitmap_unlock_buffer(fl.frame);
        fl.drawn = e;
    }
    int r[4] = { 0, 0, CF_VIEW_W, FLIP_H };
    canvas_draw_image(canvas, fl.frame, r, r);
    return 1;
}

#if Q2POD_DEV
/* --dev builds only (docs/internals.md#coverflow-step): each frame of a run in RAM, a store a
 * frame. They go to /tmp/q2-cf-gaps.log at the first paint after the run, if /tmp/q2-cf-gaps.on
 * exists. */
#define GAP_FRAMES 128
#define GAP_MAX_BYTES 262144
static struct {
    unsigned n, last;
    struct {
        unsigned short gap, decode, render;
        short offset;
    } row[GAP_FRAMES];
} gaps __attribute__((section(".scratch")));
static void gap_note(widget_t *w, unsigned t0, unsigned t1, unsigned t2) {
    unsigned i = gaps.n++ % GAP_FRAMES;
    gaps.row[i].gap = (unsigned short)(t0 - gaps.last);
    gaps.row[i].decode = (unsigned short)(t1 - t0);
    gaps.row[i].render = (unsigned short)(t2 - t1);
    gaps.row[i].offset = (short)I(w, SLIDE_OFFSET);
    gaps.last = t0;
    if (P(w, SLIDE_ANIMATOR) || th.on) return;
    void *on = gaps.n > 1 ? fopen("/tmp/q2-cf-gaps.on", "rb") : 0;
    void *f = on ? fopen("/tmp/q2-cf-gaps.log", "ab") : 0;
    if (on) fclose(on);
    if (f && !fseek(f, 0, 2) && ftell(f) < GAP_MAX_BYTES) {
        char s[64];
        tk_snprintf(s, sizeof s, "== run at %u ms: %u frames\n", t0, gaps.n);
        fputs(s, f);
        for (i = gaps.n > GAP_FRAMES ? gaps.n - GAP_FRAMES : 0; i < gaps.n; ++i) {
            unsigned k = i % GAP_FRAMES;
            tk_snprintf(s, sizeof s, "gap=%u decode=%u render=%u offset=%d\n", gaps.row[k].gap,
                        gaps.row[k].decode, gaps.row[k].render, gaps.row[k].offset);
            fputs(s, f);
        }
    }
    if (f) fclose(f);
    gaps.n = 0;
}
#endif

/* ringnav_paint (the border hook, after stock painted the slide_menu's empty children) calls this
 * for every widget: over Coverflow's slide_menu it draws the frame, rendered again only when the
 * position or a texture has changed. */
void coverflow_paint(widget_t *w, canvas_t *canvas) {
    land_paint(w, canvas);
    coverflow_position_paint(w, canvas);
    int c, frac, n;
    if (fl.panel && w && flip_paint(w, canvas)) return;
    if (!w || w != cf.slide || !fx.frame || cf.screen != COVERS ||
        !visual(w, n = (int)widget_count_children(w), &c, &frac))
        return;
    int lead = (int)(th.lead * CF_ONE), arch = (int)(th.arch * CF_ONE), sh = 0,
        mode = !th.on || (!th.fold && !th.jump) ? FX_SHELF
               : th.fold                        ? FX_FOLD
               : th.enter > 0                   ? FX_ENTRY
               : th.lean < 0                    ? FX_HELD_LEFT
                                                : FX_HELD;
    if (th.on) { /* finer than the offset's whole px */
        int q = cf_round(th.pos);
        frac = (int)((th.pos - (float)q) * CF_ONE);
        c = ((I(w, SLIDE_INDEX) + q) % n + n) % n;
        /* draw_row's: the window round the covers that show; by letters it goes on with the row */
        if (mode != FX_FOLD && (mode || th.lead)) sh = coverflow_window(frac);
    }
    const unsigned *wide[CF_WIDE], **ring = wide + CF_WIDE_REACH - CF_REACH;
#if Q2POD_DEV
    unsigned gap_t0 = (unsigned)time_now_ms();
#endif
    fx_ring(c + sh, n, ring);
#if Q2POD_DEV
    unsigned gap_t1 = (unsigned)time_now_ms();
#endif
    /* the way back's clock read before the test, which a changed frame cuts short */
    int still = !th.on && !P(w, SLIDE_ANIMATOR) && !touched(), back = back_frame();
    if (!fx.drawn || c != fx.c || frac != fx.frac || lead != fx.lead || arch != fx.arch ||
        mode != fx.mode || still != fx_still || mode == FX_FOLD || mode == FX_ENTRY ||
        back) { /* the fold and the way back: the clock, the entry: passes */
        unsigned *d = (unsigned *)bitmap_lock_buffer_for_write(fx.frame);
        if (!d) return;
        cf_still = still;
        /* Hold the last background throughout a gesture. Only sample a settled cover. */
        if (still && pod_value(POD_CF_BLUR)) shelf_blur(c, ring[CF_REACH]);
        coverflow_render(d, (int)(bitmap_get_line_length(fx.frame) / 4), frac, ring);
        cf_still = 0;
        bitmap_unlock_buffer(fx.frame);
        fx.c = c, fx.frac = frac, fx.lead = lead, fx.arch = arch, fx.mode = mode, fx.drawn = 1,
        fx_still = still;
    }
#if Q2POD_DEV
    gap_note(w, gap_t0, gap_t1, (unsigned)time_now_ms());
#endif
    if (!th.on && c + 1 != cf.titled && !cf.title_timer) cf.title_timer = timer_add(retitle, 0, 0);
    int r[4] = { 0, 0, CF_VIEW_W, cfs.view_h };
    canvas_draw_image(canvas, fx.frame, r, r);
}
