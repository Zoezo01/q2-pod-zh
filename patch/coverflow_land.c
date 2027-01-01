/* Classic's landing: a song picked on Cover Flow's flip panel turns the panel over and lands it as
 * Now Playing's art, leaning in Left and flat in Centred (docs/internals.md, the flip). The path
 * and the frames, then the lifecycle from the click (coverflow.c play) to the hand-over to Now
 * Playing's own art. */
#include "coverflow.h"

/* LAND_LEAN is the turn at which the flip's own projection gives slant_render's far edge,
 * asin(FLIP_EYE (1 - f) / (1 + f) / (NP_IPOD_ART / 2)) degrees, f = SLANT_FAR / 256; it and its
 * sine and cosine are constants, as the payload has sinf and cosf but no asin. */
#define LAND_LEAN 31.624f
#define LAND_LEAN_SIN .52434457f
#define LAND_LEAN_COS .85150618f

/* Cubic ease-out, x clamped to 0 to 1. */
float land_ease(float x) {
    x = x < 0 ? 0 : x > 1 ? 1 : x;
    return 1 - (1 - x) * (1 - x) * (1 - x);
}

/* A face w x h about centre (cx, cy), turned deg (as sine sn, cosine cs) about its vertical axis,
 * seen from FLIP_EYE: its TL, TR, BR, BL into q, the left edge at -w/2 of the face's own. */
static void land_face(float cx, float cy, float w, float h, float sn, float cs, float q[8]) {
    float xs = cs * w / 2, zs = sn * w / 2, kl = FLIP_EYE / (FLIP_EYE + zs),
          kr = FLIP_EYE / (FLIP_EYE - zs);
    q[0] = cx - xs * kl, q[1] = cy - h / 2 * kl, q[2] = cx + xs * kr, q[3] = cy - h / 2 * kr;
    q[4] = q[2], q[5] = cy + h / 2 * kr, q[6] = q[0], q[7] = cy + h / 2 * kl;
}

static float land_angle(float u, int flat) { return 180 + (flat ? 180 : 180 - LAND_LEAN) * u; }

/* The landing at ms of len: the front face's TL, TR, BR, BL into q, its turn into *deg. from is the
 * panel's box (x, y, w, h), to the art's (x, y, side). The centre travels by travel percent of the
 * time; size and turn ease over all of it, from 180 (the back, as the panel shows it) on the flip
 * open's way round to 360 - LAND_LEAN. The same turn at the art's place and size falls short of
 * slant_render's keystone by a little, so each corner gains that shortfall in step with the turn,
 * and lands on it. flat: on to 360, the art's square itself. test/coverflow.py */
void land_quad(const int from[4], const int to[3], int ms, int len, int travel, int flat,
               float q[8], float *deg) {
    float x = (float)ms / len, m = land_ease(x * 100 / travel), u = land_ease(x), s = to[2],
          i = s * (256 - SLANT_FAR) / 512, end[8], d = land_angle(u, flat);
    float ax = to[0] + s / 2, ay = to[1] + s / 2, px = from[0] + from[2] / 2.f,
          py = from[1] + from[3] / 2.f, rad = d * 3.14159265f / 180;
    const float ks[8] = { to[0],     to[1],         to[0] + s, to[1] + i,
                          to[0] + s, to[1] + s - i, to[0],     to[1] + s };
    land_face(px + (ax - px) * m, py + (ay - py) * m, from[2] + (s - from[2]) * u,
              from[3] + (s - from[3]) * u, sinf(rad), cosf(rad), q);
    *deg = d;
    if (flat) return;
    land_face(ax, ay, s, s, -LAND_LEAN_SIN, LAND_LEAN_COS, end);
    for (int j = 0; j < 8; ++j) q[j] += (ks[j] - end[j]) * u;
}

/* n pixels of the shelf from s at o, kept by keep (of 256), under ink, the paper's share. */
static void land_fade(unsigned *o, const unsigned *s, int n, unsigned ink, unsigned keep) {
    for (; n > 0; --n) *o++ = (shade(*s++, keep) + ink) | 0xff000000u;
}

/* land_frame's ground while it is opaque: the paper, and the shelf parted as the flip leaves it,
 * faded to the paper from out_at over out_ms. */
static void land_shelf(unsigned *d, int pitch, int ms, const land_t *L) {
    int rows = FLIP_H + L->top, side = CF_CX - FLIP_PART, right = CF_CX + FLIP_PART;
    int f = ms <= L->out_at               ? 0
            : ms >= L->out_at + L->out_ms ? 256
                                          : 256 * (ms - L->out_at) / L->out_ms;
    unsigned ink = shade(L->paper, (unsigned)f);
    for (int y = 0; y < rows; ++y, d += pitch) {
        int sy = y - L->top; /* the shelf's row */
        int shown = L->shelf && sy >= 0 && sy < cfs.view_h;
        for (int x = shown ? side : 0, end = shown ? right : CF_VIEW_W; x < end; ++x)
            d[x] = L->paper;
        if (!shown) continue;
        const unsigned *s = L->shelf + sy * CF_VIEW_W;
        land_fade(d, s + FLIP_PART, side, ink, 256 - (unsigned)f);
        land_fade(d + right, s + right - FLIP_PART, CF_VIEW_W - right, ink, 256 - (unsigned)f);
    }
}

/* The landing's frame at ms into d (CF_VIEW_W x (FLIP_H + top)). Before np_at, 1, opaque, all of
 * it: the paper, the shelf parted as the flip leaves it and faded to the paper from out_at over
 * out_ms, the face and its reflection. Then 0: in box only the face and its reflection, over alpha
 * 0 (straight alpha); *veil the paper's alpha over Now Playing as it comes in over np_ms. From len,
 * 2: the face at to, its corners and any clear bars showing the ground. Only Left's fallback
 * thumbnail still needs slant_render here. The face as coverflow_flip_render draws it, a
 * column at a time in 1/256 px: its left and right edges are upright, so each column's top and
 * bottom lie on the lines between them, u by one divide (u h is linear across, h being 1 / depth),
 * the back's nearest texel, the front's blended (texel_line), coverage at the ends and edges. The
 * texture's first column is on the screen's left for either face (the back's left is the front's
 * right). The reflection, the front's only, mirrors each column about its bottom, as
 * slant_render's, its alpha growing with the turn to slant_render's at the lean.
 * test/coverflow.py */
int land_frame(unsigned *d, int pitch, int ms, const land_t *L, int box[4], int *veil) {
    int np = ms - L->np_at, side = L->to[2], rows = FLIP_H + L->top;
    int size = L->pixels > ART_SIZE && L->pixels <= NP_CENT_ART ? L->pixels : ART_SIZE;
    int lean = !L->flat && size == NP_IPOD_ART;
    int landed = ms >= L->len, opaque = np < 0 && !landed;
    *veil = np < 0 ? 255 : np >= L->np_ms ? 0 : 255 - 255 * np / L->np_ms;
    if (landed && !L->flat && !lean) {
        box[0] = L->to[0], box[1] = L->to[1], box[2] = side;
        box[3] = side + (side * SLANT_REFLECT_PCT + 99) / 100;
        slant_render(d + box[1] * pitch + box[0], pitch, side, box[3], L->front, size,
                     L->paper & 255);
        return 2;
    }
    float q[8], deg;
    land_quad(L->from, L->to, ms, L->len, L->travel, L->flat, q, &deg);
    float cs = cosf(deg * 3.14159265f / 180);
    int back = cs < 0, i = back ? 2 : 0, j = 2 - i, aw = back ? BACK_W : size;
    int ah = back ? BACK_H : size,
        ra = cs <= 0 || L->flat ? 0 : (int)(SLANT_REFLECT_A * cs / LAND_LEAN_COS);
    ra = ra > SLANT_REFLECT_A ? SLANT_REFLECT_A : ra;
    /* the screen's left edge (x0, its top t0, bottom b0) and right (x1, t1, b1), 1/256 px */
    int x0 = (int)(q[i] * 256 + .5f), t0 = (int)(q[i + 1] * 256 + .5f),
        b0 = (int)(q[7 - i] * 256 + .5f), x1 = (int)(q[j] * 256 + .5f),
        t1 = (int)(q[j + 1] * 256 + .5f), b1 = (int)(q[7 - j] * 256 + .5f), w = x1 - x0;
    const unsigned *t = back ? L->back : L->front;
    int lo = t0 < t1 ? t0 : t1, hi = b0 + (ra ? (b0 - t0) * SLANT_REFLECT_PCT / 100 : 0),
        hr = b1 + (ra ? (b1 - t1) * SLANT_REFLECT_PCT / 100 : 0);
    hi = hi > hr ? hi : hr;
    box[0] = x0 >> 8, box[1] = lo >> 8, box[2] = (x1 + 255) >> 8, box[3] = (hi + 255) >> 8;
    box[0] = box[0] < 0 ? 0 : box[0] > CF_VIEW_W ? CF_VIEW_W : box[0];
    box[1] = box[1] < 0 ? 0 : box[1] > rows ? rows : box[1];
    box[2] = (box[2] > CF_VIEW_W ? CF_VIEW_W : box[2]) - box[0];
    box[3] = (box[3] > rows ? rows : box[3]) - box[1];
    box[2] = box[2] < 0 ? 0 : box[2], box[3] = box[3] < 0 ? 0 : box[3]; /* off the frame, edge on */
    if (opaque)
        land_shelf(d, pitch, ms, L);
    else
        for (int y = box[1]; y < box[1] + box[3]; ++y)
            memset(d + y * pitch + box[0], 0, (unsigned)box[2] * 4);
    if (w < 16 || !t) return landed ? 2 : opaque; /* edge on */
    /* Once the square is on its own pixel grid, going through s (12 bits across
     * the whole cover) would still mix in a little of the preceding column. */
    int aligned = L->flat && size > ART_SIZE && w == size * 256 && t0 == t1 && b0 == b1;
    for (int x = box[0]; x < box[0] + box[2]; ++x) {
        int a = x << 8 > x0 ? x << 8 : x0, b = (x + 1) << 8 < x1 ? (x + 1) << 8 : x1, cx = b - a;
        int dx = ((a + b) >> 1) - x0, s = dx * 4096 / w; /* across, 12 bits */
        int y0 = t0 + ((t1 - t0) * s >> 12), y1 = b0 + ((b1 - b0) * s >> 12), h = y1 - y0;
        if (cx <= 0 || h < 256) continue;
        int u = s * ((b1 - t1) >> 4) / (h >> 4);
        int col = u * BACK_W >> 12, ht = h;
        int tx = lean && !back ? slant_column((float)dx / w, b0 - t0, b1 - t1, &ht)
                 : aligned     ? dx
                               : u * size >> 4;
        int step = (ah << 20) / (ht >> 4);
        int top = (y0 + y1 - ht) / 2;
        col = col < BACK_W ? col : BACK_W - 1;
        int corner = u * ART_SIZE >> 12;
        int in = L->inset && !back
                     ? h * L->inset[corner < ART_SIZE ? corner : ART_SIZE - 1] / (ART_SIZE * 256)
                     : 0; /* a corner's */
        int fade = h * SLANT_REFLECT_PCT / 100, end = ra ? y1 + fade : y1 - in, a0 = y0 + in;
        int y = a0 >> 8 < 0 ? 0 : a0 >> 8, last = (end - 1) >> 8, a1 = y1 - in;
        unsigned line[NP_CENT_ART];
        /* Fully covered pixels need no blend with the ground. Inside the face texel_row's
         * sum needs no clamp and goes up by 16 steps a row. */
        int solid = a0 < 0 ? 0 : (a0 + 255) >> 8, stop = cx < 256 ? 0 : a1 >> 8;
        if (stop > rows) stop = rows;
        int v = solid < stop ? ((solid * 256 + 128 - top) >> 4) * step : 0;
        if (back) {
            for (int k = solid; k < stop; ++k, v += 16 * step) {
                unsigned c = t[(v >> 20) * BACK_W + col];
                if (c >> 24) d[k * pitch + x] = c | 0xff000000u;
            }
        } else {
            texel_line(line, t, size, size == ART_SIZE, tx, lean);
            for (int k = solid; k < stop; ++k, v += 16 * step) {
                unsigned c = texel_down(line, size, v >> 4, lean);
                if (c >> 24) d[k * pitch + x] = c | 0xff000000u;
            }
        }
        for (; y <= last && y < rows; ++y) {
            if (y == solid && y < stop) { /* drawn above */
                y = stop - 1;
                continue;
            }
            int p = y << 8, f0 = p > a0 ? p : a0, f1 = p + 256 < a1 ? p + 256 : a1;
            int r0 = p > y1 ? p : y1, r1 = p + 256 < end ? p + 256 : end, wf = 0, wr = 0;
            unsigned fc = 0, rc = 0, *o = d + y * pitch + x;
            if (f1 > f0) { /* the face's, its rows a step apart */
                fc = back ? t[texel_row(p, y0, step, ah) * aw + col]
                          : texel_down(line, size, ((p + 128 - top) >> 4) * step >> 4, lean);
                wf = fc >> 24 ? (f1 - f0) * cx >> 8 : 0;
            }
            if (r1 > r0) { /* the reflection's, as far under the bottom as the texel is above it */
                rc = line[ah - 1 - texel_row(p, y1 - (ht - h) / 2, step, ah)];
                wr = (r1 - r0) * (ra * (fade - ((r0 + r1) >> 1) + y1) / fade) >> 8;
                wr = wr * cx >> 8;
            }
            if (opaque)
                *o = (shade(*o, (unsigned)(256 - wf - wr)) + shade(fc, (unsigned)wf) +
                      shade(rc, (unsigned)wr)) |
                     0xff000000u;
            else if (wf + wr) /* straight alpha: the colour, its share */
                *o = ((wr ? wf ? tilt_mix(fc, rc, (unsigned)(wr * 256 / (wf + wr))) : rc : fc) &
                      0xffffffu) |
                     (unsigned)(wf + wr > 255 ? 255 : wf + wr) << 24;
        }
    }
    return landed ? 2 : opaque;
}

/* The landing's state (land_start to land_end): the picked row, then Now Playing's window and
 * art; the frame, the panel's back and the art (the screen's BGRA); top the window under the press,
 * at the time Now Playing opened, t0 the first paint's (reset when the wait for art ends and slid
 * on by a late tick); ms the frame rendered (-1 before the first paint), got and veil land_frame's,
 * box its rect; path the song's (song_key). */
static struct {
    land_t L;
    widget_t *win;
    widget_t *art;
    void *frame;
    widget_t *top;
    unsigned *back, *front;
    unsigned timer, at, t0, path;
    int row, ms, got, veil, box[4], waiting;
} land __attribute__((section(".scratch")));

int coverflow_landing(void) { return land.front != 0; }

/* A song's key: its path's FNV and its CUE start, as a CUE image's tracks share one path. */
static unsigned song_key(void *r) {
    return hash_bytes(fnv(FNV_SEED, P(r, REC_PATH)), (const unsigned char *)r + REC_CUE_START, 4);
}

/* From the click until the motion ends (coverflow_turning). */
int land_turning(void) {
    return land.front && (land.ms < 0 || land.waiting ||
                          (unsigned)time_now_ms() - land.t0 < (unsigned)land.L.len);
}

/* The landing's lifecycle (docs/internals.md, the flip). The click lights the row and keeps the
 * panel standing for land_press ms, its back captured and its art turned to the screen's BGRA; the
 * press opens Now Playing (coverflow_play). Its first paint shows the captured panel. Once this
 * song's picture is ready (np_art_ready) the turn runs for land_ms. A read still pending after
 * land_hold ms skips the turn. Anything else ends it at once, Now Playing then
 * shown as it is: no first paint within LAND_FIRST_PAINT_MS of the open, another window on top,
 * another song, a touch on it, the wheel or Return (ringnav, land_key). */
extern int np_layout(void), np_art_ready(void), card_playing_layout(void);
extern unsigned np_ground(void);
extern void drop_held(void);
#define LAND_HOLD_TICK_MS 50
#define LAND_FIRST_PAINT_MS 2000 /* open to Now Playing's first paint; about 700 ms on the Q2 */

/* The way back (Classic, docs/internals.md, the landing): Now Playing, opened by a pick on the
 * panel, closing onto Cover Flow shuts the panel at once, and over the shelf the centre cover
 * flies from Now Playing's art to its place from back_at ms, while each side cover slides in from
 * back_out % of a cover outwards, back_step ms later an album out, each over back_ms on
 * land_ease. Its state: the window armed, the art's keystone in the shelf's frame (x, y its top
 * left, 1/256 px; side its px), the clock and the frame's ms. A key or a touch ends it, the shelf
 * at rest.
 *
 * flat: Centred's art, a square. Its ground (a color_t: the cover's colour, or the paper) is
 * under the shelf at first and gives way to the paper over the back_at ms the cover waits. A
 * full-screen page (full) had no status bar: the ground fades off the bar too, and the part of the
 * cover (tex) above the shelf's frame is drawn over the bar, through strip, as high as it. over:
 * what the last tick had to draw outside the shelf's frame, BACK_ABOVE and BACK_GROUND. */
enum { BACK_ABOVE = 1, BACK_GROUND = 2 };
static struct {
    widget_t *win;
    int on, ms, x, y;
    unsigned t0, timer;
    int side, flat, full, over;
    unsigned ground;
    const unsigned *tex;
    void *strip;
    unsigned *player;
} bk __attribute__((section(".scratch")));
static void back_end(void);

static void land_end(void) {
    stop_timer(&land.timer);
    if (land.frame) bitmap_destroy(land.frame);
    free(land.back);
    free(land.front);
    memset(&land, 0, sizeof land);
}

/* The frame at ms into land.frame, opaque as land_frame says. */
static void land_render(int ms) {
    unsigned *d = (unsigned *)bitmap_lock_buffer_for_write(land.frame);
    land.L.shelf = (const unsigned *)bitmap_lock_buffer_for_read(fx.frame);
    land.L.back = land.back, land.L.front = land.front;
    land.L.paper = 0xff000000u | flat_page(); /* BGRA8888, as the frame */
    land.got = land_frame(d, (int)(bitmap_get_line_length(land.frame) / 4), ms, &land.L, land.box,
                          &land.veil);
    bitmap_unlock_buffer(fx.frame);
    bitmap_unlock_buffer(land.frame);
    unsigned short *flags = (unsigned short *)((char *)land.frame + 0xc); /* BITMAP_FLAG_OPAQUE */
    int solid = land.got == 1 || (land.got == 2 && !land.L.flat && land.L.pixels <= ART_SIZE);
    *flags = solid ? *flags | 1 : *flags & ~1u;
    land.ms = ms;
}

static void back_paint(widget_t *w, canvas_t *canvas);

/* Over Now Playing's window (ringnav_paint, after its children): the first paint starts the clock.
 * Opaque, the whole frame; else, in the motion, the paper's veil and the face's box. The art's box
 * is land_art's, under the page dots; Centred's, over stock's (Left's has its own paint). */
void land_paint(widget_t *w, canvas_t *canvas) {
    if (bk.on) back_paint(w, canvas);
    if (w && land.L.flat) land_art(w, canvas);
    if (!w || w != land.win) return;
    if (land.ms < 0) {
        land.t0 = (unsigned)time_now_ms();
        land_render(0);
    }
    int all[4] = { 0, 0, CF_VIEW_W, FLIP_H + land.L.top };
    if (land.got == 1) {
        canvas_draw_image(canvas, land.frame, all, all);
        return;
    }
    unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
    if (!land.got && land.veil) {
        unsigned paper = RGBA(flat_page()) & 0xffffffu;
        stock_canvas_set_fill_color(canvas, paper | (unsigned)land.veil << 24);
        canvas_fill_rect(canvas, 0, 0, CF_VIEW_W, FLIP_H + land.L.top);
    }
    if (!land.got) canvas_draw_image(canvas, land.frame, land.box, land.box);
    stock_canvas_set_fill_color(canvas, fill);
}

/* What Now Playing has under its art, a color_t: Centred's (flat) ground, or the paper. */
static unsigned land_ground(int flat) {
    unsigned g = flat ? np_ground() : 0;
    return g ? g : RGBA(flat_page());
}

/* Now Playing's art under the landing (coverflow_slant, its own paint, so what Now Playing paints
 * after it, the page dots, stays on top): the paper, or Centred's ground, so its own art does not
 * show, and once landed the landed frame, at the art's place. */
void land_art(widget_t *w, canvas_t *canvas) {
    if (!w || w != land.art) return;
    unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
    stock_canvas_set_fill_color(canvas, land_ground(land.L.flat));
    canvas_fill_rect(canvas, 0, 0, I(w, W_W), I(w, W_H));
    stock_canvas_set_fill_color(canvas, fill);
    int at[4] = { 0, 0, land.box[2], land.box[3] };
    if (land.got == 2) canvas_draw_image(canvas, land.frame, land.box, at);
}

/* Now Playing's window going: the landing with it, the covers drawn again under it. */
static int land_gone(void *ctx, event_t *event) {
    if (ctx != land.win) return 0;
    land_end();
    widget_invalidate_force(cf.covers, 0);
    return 0;
}

/* Drop the overlay and let Now Playing paint the whole window and name the bar. */
static int land_reveal(void) {
    widget_invalidate_force(*(void *const *)system_bar, 0);
    widget_invalidate_force(land.win, 0);
    land.timer = 0;
    land_end();
    return 0;
}

/* Prepare Left's slant while the panel is still standing. A missing picture
 * or a failed allocation leaves the album thumbnail in place for the turn. */
static int land_picture(void) {
    if (!np_art_ready()) return 0;
    int side = land.L.to[2];
    unsigned *art = cf_player_art(land.art, side, land.L.flat);
    if (art) {
        free(land.front);
        land.front = art;
        land.L.pixels = side;
    }
    return 1;
}

/* Each FLIP_TICK_MS of the motion: the frame at the clock's ms (a tick more than two late renders
 * one on from the last frame and slides t0 with it, so a slow frame slows the motion), the window
 * (while the frame is opaque or veiled, or was) or the face's old and new boxes invalidated; the
 * back freed once the front faces the eye. Then every LAND_HOLD_TICK_MS of the hold. */
static int land_tick(const void *unused) {
    widget_t *wm = window_manager();
    void *r;
    widget_t *top = window_manager_get_top_window(wm);
    unsigned now = (unsigned)time_now_ms(), pos, n;
    /* ponytail: the touch is polled per tick (16 ms, the hold's 50), so a tap shorter than a tick
     * goes to Now Playing; ending it on the pointer's own down event would catch every one */
    if (top != land.win || !(r = queue_now(&pos, &n)) || song_key(r) != land.path ||
        window_manager_get_pointer_pressed(wm)) {
        /* a dialog on top keeps the bar's title: Now Playing's; a page names its own */
        if (top && top != land.win && tk_strcmp(widget_get_type(top), "window"))
            bar_title_name(land.win);
        widget_invalidate_force(land.win, 0);
        land.timer = 0;
        land_end();
        return 0;
    }
    int len = land.L.len, hold = motion_theme()->cf.land_hold, ms = (int)(now - land.t0);
    if (land.ms < 0) {
        /* ponytail: Centre is dropped for up to LAND_FIRST_PAINT_MS + ms if Now Playing never
         * paints; a Now Playing that shows dark sooner would need its own end */
        if (now - land.at < LAND_FIRST_PAINT_MS) return 8; /* RET_REPEAT: no first paint yet */
    } else if (land.waiting) {
        /* Leave the selected row lit while the player reads this track. The song
         * already plays and input still cancels the turn. Never show a stretched
         * thumbnail for a slow read and then replace it in mid-air. */
        if (land_picture()) {
            land.waiting = 0;
            land.t0 = (unsigned)time_now_ms();
            return 8;
        }
        return ms < hold ? 8 : land_reveal();
    } else if (land.ms < len) {
        /* late: one tick on from the last frame, never a skip */
        if (ms - land.ms > 2 * FLIP_TICK_MS)
            ms = land.ms + FLIP_TICK_MS, land.t0 = now - (unsigned)ms;
        /* Once the player can paint the final frame, let it. */
        if (ms >= len && land.L.pixels > ART_SIZE && np_art_ready()) return land_reveal();
        int was = land.got == 1 || land.veil, b[4];
        memcpy(b, land.box, sizeof b);
        if (land.back && land_angle(land_ease((float)ms / len), land.L.flat) > 270)
            free(land.back), land.back = 0;
        land_render(ms);
        if (was || land.got == 1 || land.veil)
            widget_invalidate_force(land.win, 0);
        else {
            int *c = land.box, x = b[0] < c[0] ? b[0] : c[0], y = b[1] < c[1] ? b[1] : c[1];
            int x1 = b[0] + b[2] > c[0] + c[2] ? b[0] + b[2] : c[0] + c[2];
            int y1 = b[1] + b[3] > c[1] + c[3] ? b[1] + b[3] : c[1] + c[3];
            int u[4] = { x, y, x1 - x, y1 - y };
            widget_invalidate_force(land.win, u);
        }
        if (ms < len) return 8;
        widget_invalidate_force(*(void *const *)system_bar, 0); /* its title: Now Playing, now */
        if (!(land.timer = timer_add(land_tick, 0, LAND_HOLD_TICK_MS))) land_end();
        return 0;
    } else if (!np_art_ready() && ms - len < hold)
        return 8; /* ponytail: past hold, Now Playing's art not loaded yet shows as stock's init
                   * left it (the last song's, or the placeholder) until np_art_poll loads it; a
                   * longer hold, or holding on while it reads, would cover it */
    widget_t *art = land.art; /* handed over: Now Playing's own art */
    land.timer = 0;
    land_end();
    widget_invalidate_force(art, 0);
    return 0;
}

/* A card theme can use square artwork on Left too. Keep its actual box. */
static int land_flat(void) { return np_layout() != NP_IPOD || !classic_pages(); }
static int art_fits(widget_t *art, int flat) {
    int w = I(art, W_W), h = I(art, W_H);
    return flat ? w > 0 && w == h && (!card_playing_layout() || !classic_pages())
                : w == NP_IPOD_ART && h > w;
}

/* The press over: the song plays. Its window must be a Now Playing other than the window on top at
 * the press (land.top), whose art leans (its box taller than wide, as paint_cover asks) at
 * NP_IPOD_ART, or under Centred is square, else Now Playing stays as it opened. The panel's box and
 * the art's in that window's canvas; Centred full screen starts above Cover Flow's page, so its
 * frame is that much taller.
 * ponytail: the status bar goes as a full-screen page opens, not with the panel; a copy of it in
 * the frame's first rows would let it fade.
 * ponytail: a card theme that lays out Centred itself has no landing, as its pictures and mask
 * would show only at the hand-over; land_art drawing them too would lift it. */
static int land_open(const void *unused) {
    land.timer = 0;
    coverflow_play(land.row);
    if (!land.front) return 0; /* ended while Now Playing opened */
    widget_t *win = window_manager_get_top_window(window_manager()), *art = 0;
    if (win != land.top && !tk_strcmp(widget_get_prop_str(win, "name", ""), "playing_page"))
        art = widget_lookup(win, "img_cover", 1);
    int side = art ? I(art, W_W) : 0, flat = land_flat();
    if (!art || !art_fits(art, flat) || !(land.timer = timer_add(land_tick, 0, FLIP_TICK_MS))) {
        land_end();
        return 0;
    }
    const cf_style_t *s = &motion_theme()->cf;
    land_t L = { .from = { I(cf.page, W_X) + I(fl.panel, W_X) - I(win, W_X),
                           I(cf.page, W_Y) + I(fl.panel, W_Y) - I(win, W_Y), BACK_W, BACK_H },
                 .to = { 0, 0, side },
                 .len = s->land_ms,
                 .travel = s->land_travel,
                 .out_at = s->land_out_at,
                 .out_ms = s->land_out_ms,
                 .np_at = s->land_np_at,
                 .np_ms = s->land_np_ms,
                 .top = flat ? I(cf.page, W_Y) - I(win, W_Y) : 0,
                 .flat = flat,
                 .inset = flat ? cf_inset : 0 };
    for (widget_t *a = art; a != win; a = P(a, W_PARENT))
        L.to[0] += I(a, W_X), L.to[1] += I(a, W_Y);
    if (L.top > 0) {
        bitmap_destroy(land.frame);
        land.frame = opaque_frame(CF_VIEW_W, FLIP_H + L.top, LCD_BGRA8888);
    }
    if (!land.frame || L.top < 0 || L.to[0] < 0 || L.to[1] < 0 || L.to[0] + side > CF_VIEW_W ||
        L.to[1] + I(art, W_H) > FLIP_H + L.top) { /* outside the frame it lands in */
        land_end();
        return 0;
    }
    land.L = L, land.win = win, land.art = art, land.at = (unsigned)time_now_ms();
    land.waiting = !land_picture() && s->land_hold;
    widget_on(win, EVT_DESTROY, land_gone, win);
    return 0;
}

/* Cover Flow closing or loading again under the landing, or its wheel or Return (land_key): a press
 * not over yet plays its song now, as with no landing; a frame drawn over Now Playing goes with it.
 */
void land_drop(void) {
    back_end(), bk.win = 0;
    if (land.timer && !land.win) coverflow_play(land.row);
    if (land.win) widget_invalidate_force(land.win, 0);
    land_end();
}

/* ringnav's key until the motion's last frame, which names the bar, is drawn (land_turning's clock
 * runs out a tick, or a stall, sooner): the wheel or Return ends the landing, the bar then
 * naming Now Playing (a volume pop-up the tick opens would keep it on Cover Flow's). 1 for a
 * Return Now Playing doesn't take yet (its open event comes after the pass's input): dropped, not
 * replayed after the open event. A second one reaches Cover Flow's page, whose keyup drops it. */
int land_key(unsigned key) {
    back_end(); /* any key: the shelf at rest, the key its own; Now Playing's Return comes first */
    if (!land.front || land.ms >= land.L.len ||
        (key != KEY_PREV && key != KEY_NEXT && key != KEY_RETURN))
        return 0;
    land_drop();
    widget_t *wm = window_manager(), *top = window_manager_get_top_window(wm);
    bar_title_sync(top);
    return key == KEY_RETURN && !*(volatile unsigned char *)RETURN_RELEASE_LATCH &&
           P(wm, W_KEY_TARGET) != top;
}

/* The click on row (t) at t0, or 0: Now Playing then opens at once, as under Minimal. Classic's
 * panel standing, not turning back (a row's click can come during it: the turn's grab), the memory
 * for the frame, the back, the art and the capture's canvas, the art and the capture. The art is
 * the cache's of the album the panel shows, a playlist's song's own album's, as Home falls back to
 * (coverflow_home_art), over Now Playing's paper as its bars, or none on Centred, whose bars are
 * its ground; no cache file, or a "no art" one, is refused. */
int land_start(void *t, int row, unsigned t0) {
    const cf_style_t *s = &motion_theme()->cf;
    unsigned kb = (CF_VIEW_W * (FLIP_H + 320) + BACK_W * BACK_H + CF_TEXELS) / 256 + MP4_SPARE_KB;
    if (!flip_enabled() || !s->land_ms || pod_value(POD_REDUCE_MOTION) || !fl.panel || fl.dir ||
        mem_available_kb() < kb || !(land.front = calloc(CF_TEXELS, 4)))
        return 0;
    /* The cache supplies the front until the player has this song's picture. */
    void *r = cf.scoped == PLAYLISTS ? t : deque_at(cf.albums, (unsigned)cf.album);
    char url[600] = "file://";
    if (r) art_path(url + 7, album_key(r), "");
    unsigned bar = land_flat() ? CF_CLEAR : ipod_light() ? scheme()->paper & 255 : 0;
    if (!r || !cf_decode(url, land.front, 1, bar) || !flip_alloc()) {
        land_end();
        return 0;
    }
    cf_transpose(land.front, ART_SIZE); /* by rows, as land_frame and slant_render read it */
    ringnav_light(widget_get_child(widget_get_child(fl.panel, 1), 0), row); /* lit, tapped too */
    int painted = flip_capture();
    widget_set_visible(fl.panel, 1, 0);
    widget_invalidate_force(fl.panel, 0);
    land.frame = fl.frame, land.back = fl.back, fl.frame = 0, fl.back = 0;
    if (!painted) { /* the flip's paper would turn a blank sheet */
        land_end();
        return 0;
    }
    land.path = song_key(t), land.row = row, land.ms = -1;
    land.top = window_manager_get_top_window(window_manager());
    int wait = s->land_press - (int)((unsigned)time_now_ms() - t0);
    if (!(land.timer = timer_add(land_open, 0, wait < 1 ? 1 : (unsigned)wait))) {
        land_end();
        return 0;
    }
    drop_held(); /* wheel ticks held before a tap's pick */
    return 1;
}

static int back_len(void) {
    const cf_style_t *s = &motion_theme()->cf;
    int far = s->land_back_step * CF_REACH; /* at rest the shelf draws CF_REACH a side */
    return (s->land_back_at > far ? s->land_back_at : far) + s->land_back_ms;
}

/* Centred's ground left over the shelf's paper at the frame's ms, of 256. */
static int back_veil(void) {
    int at = motion_theme()->cf.land_back_at;
    return !bk.flat || bk.ms >= at ? 0 : 256 * (at - bk.ms) / at;
}
/* The shelf's paper (0xRRGGBB) under the way back's frame. */
unsigned back_paper(unsigned paper) {
    return bk.on && bk.flat ? tilt_mix(paper, bgra(bk.ground), (unsigned)back_veil()) : paper;
}

/* What over has back_paint draw outside the shelf's frame: the ground, on the page and, after a
 * full-screen page, the status bar; the cover, on the bar alone. */
static void back_outside(int over) {
    if (over & BACK_GROUND) widget_invalidate_force(cf.page, 0);
    if (over && bk.full) widget_invalidate_force(*(void *const *)system_bar, 0);
}

/* The motion over, the shelf drawn at rest; a Now Playing armed stays armed. */
static void back_end(void) {
    stop_timer(&bk.timer);
    if (bk.on) {
        fx.drawn = 0;
        widget_invalidate_force(cf.covers, 0);
        back_outside(bk.over);
    }
    if (bk.strip) bitmap_destroy(bk.strip);
    free(bk.player), bk.player = 0;
    bk.on = bk.over = 0, bk.strip = 0, bk.tex = 0;
}

static float back_ease(int at) {
    return land_ease((float)(bk.ms - at) / motion_theme()->cf.land_back_ms);
}
/* Round to the nearest subpixel so the last moving frame meets the shelf grid. */
static int back_at(int a, int b, float u) { return a + cf_round((float)(b - a) * u); }

/* The centre cover's line at e of its path in the shelf's frame, as lift.y and *hz: eased from
 * the art's middle to the shelf's, top 256 top + (rest - h) horizon / 100, so at h 0 and its slope.
 */
static int back_line(float e, int *hz) {
    int top = 256 * cfs.top + ART_SIZE * 256 * cfs.horizon / 100, y0 = bk.y + bk.side * 256 / 2;
    float u = 1 - e;
    /* Keep the shelf's percentage. Truncating 64% to 163/256 left the
     * cover half a pixel too low until the first frame at rest. */
    *hz = back_at(256 * cfs.horizon, 256 * 50, u);
    return back_at(top, y0, u);
}
/* Whether the cover still reaches above the shelf's frame. */
static int back_above(void) {
    if (!bk.strip) return 0;
    float e = back_ease(motion_theme()->cf.land_back_at);
    int hz, y = back_line(e, &hz);
    int h = back_at(ART_SIZE * 256, bk.side * 256, 1 - e);
    return y < h * hz / 25600;
}

static int back_tick(const void *unused) {
    bk.ms = (int)((unsigned)time_now_ms() - bk.t0);
    if (bk.ms < back_len() && window_manager_get_top_window(window_manager()) == cf.page &&
        !window_manager_get_pointer_pressed(window_manager())) {
        int over = (back_veil() ? BACK_GROUND : 0) | (back_above() ? BACK_ABOVE : 0);
        widget_invalidate_force(cf.covers, 0);
        back_outside(over | bk.over); /* and once more, clear of it */
        bk.over = over;
        return 8; /* RET_REPEAT */
    }
    bk.timer = 0;
    back_end();
    return 0;
}

/* A widget's place on the screen. */
static void back_abs(widget_t *w, int *x, int *y) {
    for (*x = *y = 0; w && w != window_manager(); w = P(w, W_PARENT))
        *x += I(w, W_X), *y += I(w, W_Y);
}

/* Now Playing closing: onto Cover Flow's page (the window under it), with its art (art_fits) inside
 * the shelf's frame, or a full-screen page's over the status bar above it, the song still the
 * centre album's, the way back starts. */
static int back_close(void *ctx, event_t *event) {
    if (ctx != bk.win) return 0;
    bk.win = 0;
    widget_t *wm = window_manager(), *art = widget_lookup(ctx, "img_cover", 1);
    int i = (int)widget_count_children(wm), ax, ay, fx0, fy0;
    while (--i >= 0 && widget_get_child(wm, i) != ctx) continue;
    unsigned pos, n;
    void *r = queue_now(&pos, &n), *c = deque_at(cf.albums, (unsigned)cf.album);
    if (i < 1 || widget_get_child(wm, i - 1) != cf.page || !fl.panel || fl.dir || !art ||
        !art_fits(art, bk.flat) || !r || !c || album_key(r) != album_key(c))
        return 0;
    back_abs(art, &ax, &ay);
    back_abs(cf.slide, &fx0, &fy0);
    ax -= fx0, ay -= fy0;
    widget_t *bar = *(void *const *)system_bar;
    int side = I(art, W_W), full = bk.flat && I(ctx, W_Y) < I(cf.page, W_Y);
    if (ax < 0 || ax + side > CF_VIEW_W || ay + side > cfs.view_h) return 0;
    if (full && (!bar || fy0 > I(bar, W_H)))
        return 0; /* rows neither the bar nor the shelf draws */
    if (ay < 0 && (!full || ay < -fy0 ||
                   !(bk.strip = bitmap_create_ex(CF_VIEW_W, fy0, CF_VIEW_W * 4, LCD_BGRA8888))))
        return 0;
    bk.ground = land_ground(bk.flat), bk.over = bk.flat ? BACK_GROUND : 0;
    if (bk.strip) bk.over |= BACK_ABOVE;
    bk.side = side, bk.full = full, bk.tex = fl.front;
    flip_done(); /* the panel shut, the shelf at its album */
    bk.x = ax * 256, bk.y = ay * 256, bk.t0 = (unsigned)time_now_ms(), bk.on = 1, bk.ms = 0;
    if (pod_value(POD_REDUCE_MOTION) || !(bk.timer = timer_add(back_tick, 0, FLIP_TICK_MS)))
        back_end();
    else if (np_art_ready())
        bk.player = cf_player_art(art, side, bk.flat);
    widget_invalidate_force(cf.covers, 0);
    return 0;
}

/* coverflow_play's: Now Playing just opened over Classic's panel, its close watched. */
void back_arm(void) {
    widget_t *win = window_manager_get_top_window(window_manager());
    back_end(), bk.win = 0;
    if (!flip_enabled() || !fl.panel || !win || win == cf.page ||
        tk_strcmp(widget_get_prop_str(win, "name", ""), "playing_page"))
        return;
    /* Before the window manager's open idle, leave each direction to its cover motion.
     * A playlist can land too, but has no flight back to the shelf. */
    if (land.front) widget_set_prop_str(win, "open_anim_hint", "");
    if (!motion_theme()->cf.land_back_ms || cf.scoped == PLAYLISTS) return;
    widget_set_prop_str(win, "close_anim_hint", "");
    bk.win = win, bk.flat = land_flat();
    widget_on(win, EVT_WINDOW_CLOSE, back_close, win);
}

/* coverflow_paint's: whether the way back runs, its ms for this frame's covers; after a full-screen
 * page the tick's, as the bar's part of the cover is painted apart from the shelf's. */
int back_frame(void) {
    if (bk.on && !bk.full) bk.ms = (int)((unsigned)time_now_ms() - bk.t0);
    return bk.on;
}

/* The way back's centre cover tex at e of its path into f, down rows lower than the shelf's frame
 * has it. Its edges upright, from the art's place (Left's keystone, slant_render's, its centre line
 * level; Centred's square) to the shelf's front cover, on back_line. Centred showed its ground in a
 * non-square cover's bars, which fade to the shelf's black. */
static void back_cover(shelf_t *f, const unsigned *tex, float e, int down) {
    int side = bk.side * 256, in = bk.flat ? 0 : side * (256 - SLANT_FAR) / 512,
        rest = ART_SIZE * 256;
    short reflect = cfs.reflect;
    float u = 1 - e;
    int x0 = bk.x / 16 - 16 * CF_CX, x1 = (bk.x + side) / 16 - 16 * CF_CX;
    int xl = back_at(-8 * ART_SIZE, x0, u), xr = back_at(8 * ART_SIZE, x1, u);
    int hl = back_at(rest, side, u), hr = back_at(rest, side - 2 * in, u);
    lift_t lift;
    lift.y = back_line(e, &lift.hz) + 256 * down;
    /* Stay sharp until the cover is close to the shelf. Fade onto the album's
     * picture over the remaining eighth of the distance. */
    lift.art = bk.player, lift.size = bk.side;
    lift.lean = bk.player && !bk.flat;
    lift.weight = bk.player ? (u >= .125f ? 256u : (unsigned)(2048 * u)) : 0;
    f->lift = &lift;
    unsigned bar = 0;
    if (bk.flat) {
        cfs.reflect = (short)((float)reflect * e); /* it had none */
        bar = tilt_mix(0, back_paper(flat_page() & 0xffffff), (unsigned)(256 * u));
    }
    draw_quad(f, xl, xr, hl, hr, tex, 256, bar);
    cfs.reflect = reflect;
    f->lift = 0;
}

/* draw_cover's: under the way back, the centre cover (t 0) drawn on its path, 1, until it lands,
 * and a side cover's pose p moved outwards by what its slide has left; 0 to draw p. */
int back_pose(shelf_t *f, int t, pose_t *p, const unsigned *tex) {
    if (!bk.on || !tex) return 0;
    const cf_style_t *s = &motion_theme()->cf;
    int k = (ABS(t) + CF_ONE / 2) >> 16;
    float e = back_ease(k ? s->land_back_step * k : s->land_back_at);
    if (k) {
        int out = 16 * ART_SIZE * s->land_back_out / 100;
        p->xc += (int)((float)out * (1 - e));
        return 0;
    }
    if (e >= 1) return 0;
    bk.tex = tex;
    back_cover(f, tex, e, 0);
    return 1;
}

/* Draw the part of the cover above the shelf. put premultiplies the colours and canvas_draw_image
 * takes straight alpha. */
static void back_strip(canvas_t *canvas) {
    unsigned *d = (unsigned *)bitmap_lock_buffer_for_write(bk.strip);
    if (!d) return;
    int rows = I(bk.strip, 4), all[4] = { 0, 0, CF_VIEW_W, rows }; /* bitmap_t: height @4 */
    int pitch = (int)(bitmap_get_line_length(bk.strip) / 4);
    shelf_t f = { .d = d, .pitch = pitch };
    short view_h = cfs.view_h;
    for (int y = 0; y < rows; ++y) memset(d + y * pitch, 0, CF_VIEW_W * 4);
    cfs.view_h = (short)rows; /* column's last row */
    back_cover(&f, bk.tex, back_ease(motion_theme()->cf.land_back_at), rows);
    cfs.view_h = view_h;
    for (int i = 0; i < rows * pitch; ++i) {
        unsigned p = d[i], a = p >> 24, c = 0;
        if (!a || a == 255) continue;
        for (int s = 0; s < 24; s += 8) {
            unsigned v = (p >> s & 255) * 255 / a;
            c |= (v < 255 ? v : 255) << s;
        }
        d[i] = a << 24 | c;
    }
    bitmap_unlock_buffer(bk.strip);
    canvas_draw_image(canvas, bk.strip, all, all);
}

/* Over Cover Flow's page and the status bar, after their children (land_paint): Centred's ground
 * going, on the page's rows under the shelf's frame, which has its own (back_paper), and on the
 * bar, and there the cover on top. */
static void back_paint(widget_t *w, canvas_t *canvas) {
    widget_t *bar = *(void *const *)system_bar;
    int on_bar = bk.full && w == bar;
    if (!bk.flat || !w || !(on_bar || w == cf.page)) return;
    unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR), a = (unsigned)back_veil();
    int y = on_bar ? 0 : I(cf.slide, W_Y) + cfs.view_h;
    if (a) {
        stock_canvas_set_fill_color(canvas, (bk.ground & 0xffffffu) | (a > 255 ? 255 : a) << 24);
        canvas_fill_rect(canvas, 0, y, I(w, W_W), I(w, W_H) - y);
        stock_canvas_set_fill_color(canvas, fill);
    }
    if (on_bar && bk.tex && (bk.over & BACK_ABOVE)) back_strip(canvas);
}
#ifdef PEQ_HOST /* host build only: the host tests' reach into this file's statics */
/* For test/coverflow.py: the way back running (on) at ms, the art's top left at x, y. */
void cf_back_test(int on, int ms, int x, int y) {
    bk.on = on, bk.ms = ms, bk.x = x * 256, bk.y = y * 256, bk.side = NP_IPOD_ART, bk.flat = 0;
}
/* For test/coverflow.py: a way back started now, its ms left at the last one's end, the frame
 * changed (fx.drawn 0): the first paint after back_close. */
void cf_back_stale(int x, int y) {
    cf_back_test(1, 900, x, y);
    bk.t0 = (unsigned)time_now_ms(), fx.drawn = 0;
}
#endif
