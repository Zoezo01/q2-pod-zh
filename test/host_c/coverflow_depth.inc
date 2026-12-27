/* ---- Depth: the renderer on its own, then on the page. ---- */
void coverflow_render(unsigned *, int, int, const unsigned *const[7]);
void coverflow_paint(void *, void *);
/* The renderers take textures and draw frames in the screen's BGRA8888 (opaque_frame); the tests
   build their textures and read their frames as RGBA8888 with red low: each texture the ring
   draws (fx_reach's either side) swapped going in, and R and B swapped back in each row the render
   filled (all opaque; the guards and any row below left). bgra_frames and screen_bytes check the
   frames as drawn. */
extern cf_style_t cfs;
void cf_restyle(void);
void cf_back_test(int on, int ms, int x, int y), cf_shelf_still(int still), cf_back_stale(int x, int y);
int fx_base(void);
static void (*const bgra_render)(unsigned *, int, int, const unsigned *const[7]) = coverflow_render;
static void texel_render(unsigned *d, int pitch, int frac, const unsigned *const ring[7]) {
    static unsigned screen[15][160 * 160];
    const unsigned *wide[15] = { 0 };
    if (!cfs.eye) cf_restyle(); /* as coverflow_render, for fx_base's reach */
    for (int j = 3 - (fx_base() - 1) / 2; j <= 3 + (fx_base() - 1) / 2; ++j)
        for (int i = 0; ring[j] && i < 160 * 160; ++i) screen[j + 4][i] = texel(ring[j][i]), wide[j + 4] = screen[j + 4];
    bgra_render(d, pitch, frac, wide + 4);
    for (unsigned *row = d;; row += pitch) {
        int x = 0;
        while (x < CF_VIEW_W && row[x] >> 24 == 255) ++x;
        if (x < CF_VIEW_W) break;
        for (x = 0; x < CF_VIEW_W; ++x) row[x] = texel(row[x]);
    }
}
#define coverflow_render texel_render
#define ONE 65536
#define PITCH (CF_VIEW_W + 5) /* guard columns, and guard rows below, to catch clipping errors */
static unsigned frame[(CF_VIEW_H + 3) * PITCH], flat[7][160 * 160], art[160 * 160], art_tex[160 * 160]; /* art by rows; art_tex the texture of it, by columns */
static const unsigned colours[7] = { 0xff0000ffu, 0xff00ff00u, 0xffff0000u, 0xff00ffffu, 0xffffff00u, 0xffff00ffu, 0xff0080ffu };
/* A thumb theme's ring, wide's fifteen (cover j - 7 at wide[j]): the seven flat colours round and
   round, as a small library repeats; the seven's ring. */
static const unsigned **flat_ring(const unsigned **wide) {
    for (int j = 0; j < 15; ++j) wide[j] = flat[(j + 3) % 7];
    return wide + 4;
}
static void render(int frac, const unsigned *const ring[7]) {
    for (unsigned i = 0; i < sizeof(frame) / 4; ++i) frame[i] = 0x12345678u;
    coverflow_render(frame, PITCH, frac, ring);
    for (int y = 0; y < CF_VIEW_H + 3; ++y)
        for (int x = 0; x < PITCH; ++x)
            assert((y < CF_VIEW_H && x < CF_VIEW_W) == (frame[y * PITCH + x] != 0x12345678u)); /* all of it, and only it */
}
static unsigned px(int x, int y) { return frame[y * PITCH + x]; }
static int ch(unsigned p, int i) { return (int)(p >> 8 * i & 255); }
/* The slot whose flat colour p is a shade of (by channel proportions), or -1. */
static int slot_of(unsigned p) {
    int m = ch(p, 0) > ch(p, 1) ? ch(p, 0) : ch(p, 1);
    m = m > ch(p, 2) ? m : ch(p, 2);
    for (int j = 0; m >= 24 && j < 7; ++j) {
        int ok = 1;
        for (int i = 0; i < 3; ++i) { int want = ch(colours[j], i) * m / 255; ok &= abs(ch(p, i) - want) <= 3 + m / 40; }
        if (ok) return j;
    }
    return -1;
}
static int differ(const unsigned *a, const unsigned *b, int tolerance) {
    int n = 0;
    for (int y = 0; y < CF_VIEW_H; ++y)
        for (int x = 0; x < CF_VIEW_W; ++x)
            for (int i = 0; i < 3; ++i) if (abs(ch(a[y * PITCH + x], i) - ch(b[y * PITCH + x], i)) > tolerance) { ++n; break; }
    return n;
}
static void capture(const char *name) {
    const char *dir = getenv("CF_CAPTURES");
    if (!dir) return;
    char path[600];
    snprintf(path, sizeof(path), "%s/%s.rgba", dir, name);
    FILE *f = fopen(path, "wb");
    fwrite(shown, 4, CF_VIEW_H * CF_VIEW_W, f);
    fclose(f);
}

static void renderer(void) {
    const unsigned *ring[7], *mirror[7];
    for (int j = 0; j < 7; ++j) {
        for (int i = 0; i < 160 * 160; ++i) flat[j][i] = colours[j];
        ring[j] = flat[j];
    }
    for (int i = 0; i < 160 * 160; ++i) art[i] = 0xff000000u | (unsigned)(i * 2654435761u >> 8 & 0xffffff);
    for (int i = 0; i < 160 * 160; ++i) art_tex[i % 160 * 160 + i / 160] = art[i];
    /* At rest the selected cover is the texture itself, 160 px square at CF_TOP, centred, full
       brightness; the neighbours at CF_BRIGHT1, then CF_BRIGHT2, the third out too (CF_THIRD). */
    const unsigned *rest[7] = { flat[0], flat[1], flat[2], art_tex, flat[4], flat[5], flat[6] };
    /* Classic under Square: the corners are the cover too, and a change back rounds them again. */
    square_art = 1;
    render(0, rest);
    for (int y = 0; y < 160; ++y)
        for (int x = 0; x < 160; ++x) assert(px(CF_CX - 80 + x, CF_TOP + y) == art[y * 160 + x]);
    square_art = 0;
    render(0, rest);
    assert(px(CF_CX - 80 + 1, CF_TOP) != art[1]); /* art[0] is black, as the corner's background */
    for (int y = 0; y < 160; ++y)
        for (int x = 0; x < 160; ++x)
            if ((x >= 12 && x < 148) || (y >= 12 && y < 148))
                assert(px(CF_CX - 80 + x, CF_TOP + y) == art[y * 160 + x]);
    assert(px(CF_CX - 81, CF_TOP + 80) != art[80 * 160] && px(CF_CX, CF_TOP - 1) == 0xff000000u);
    /* Each neighbour's visible run on the horizon, sampled in its middle: its colour at its
       brightness, three a side, each run a real slice of cover. */
    for (int j = -3; j <= 3; ++j) {
        if (!j) continue;
        int first = -1, last = -1;
        for (int x = 0; x < CF_VIEW_W; ++x)
            if (slot_of(px(x, CF_TOP + 80)) == j + 3) last = x, first = first < 0 ? x : first;
        assert(last - first >= (abs(j) == 1 ? 40 : abs(j) == 2 ? 18 : 8));
        unsigned p = px((first + last) / 2, CF_TOP + 80), want = colours[j + 3];
        int b = abs(j) == 1 ? CF_BRIGHT1 : CF_BRIGHT2;
        for (int i = 0; i < 3; ++i) assert(abs(ch(p, i) - ch(want, i) * b / 256) <= 1);
    }
    static unsigned without[(CF_VIEW_H + 3) * PITCH];
    memcpy(without, frame, sizeof(frame));
    const unsigned *inner[7] = { 0, flat[1], flat[2], art_tex, flat[4], flat[5], 0 };
    render(0, inner);
    assert(memcmp(without, frame, sizeof(frame))); /* the third out stays at rest, as in the row */
    /* Everything, reflections included, fits the frame with room to spare. */
    for (int x = 0; x < CF_VIEW_W; ++x) assert(!(px(x, 0) & 0xffffff) && !(px(x, CF_VIEW_H - 1) & 0xffffff));
    unsigned centre = px(CF_CX, CF_TOP + 80); /* Light Mode: the same covers over paper */
    light = 1;
    render(0, inner);
    assert(px(0, 0) == (0xff000000u | LIGHT_PAPER * 0x010101u) && px(CF_CX, CF_TOP + 80) == centre);
    light = 0;
    render(0, inner);
    /* The reflection: CF_REFLECT rows under the cover, from CF_REFLECT_TOP of its brightness down
       to black, never brighter going down; nothing after it. */
    render(0, ring);
    int prev = 256, rows = 0;
    for (int y = CF_TOP + 160; y < CF_VIEW_H; ++y) {
        int v = ch(px(CF_CX, y), 0); /* slot 3 is 0xff00ffff: red and green */
        assert(v <= prev);
        if (y == CF_TOP + 160) assert(abs(v - 255 * CF_REFLECT_TOP / 256) <= 3);
        rows += v > 0, prev = v;
    }
    assert(rows >= CF_REFLECT - 1 && rows <= CF_REFLECT);
    /* No seam where a body ends mid-row: down any column from a cover's middle, brightness never
       dips between the body, the row they share and the reflection. */
    const unsigned *alone[7] = { 0, 0, 0, flat[3], 0, 0, 0 };
    render(0, alone);
    assert(px(CF_CX, CF_TOP + 80) == colours[3]);
    assert(px(CF_CX - 80, CF_TOP) == 0xff000000u);
    assert(px(CF_CX - 80, CF_TOP + 160) == 0xff000000u);
    for (int frac = -ONE / 2; frac < ONE / 2; frac += ONE / 16 + 77) {
        render(frac, alone);
        for (int x = 0; x < CF_VIEW_W; ++x) {
            if (slot_of(px(x, CF_TOP + 80)) != 3) continue;
            if (x != CF_CX) continue; /* rounded edges leave a gap before their reflection */
            int body = 256, dipped = 0;
            for (int y = CF_TOP + 80; y < CF_VIEW_H; ++y) {
                int v = ch(px(x, y), 0);
                dipped |= v < body && v < ch(px(x, y + 1 < CF_VIEW_H ? y + 1 : y), 0) - 2;
                body = v;
            }
            assert(!dipped);
        }
    }
    /* Symmetry: a mirror-image ring renders the mirror image, at rest and mid-turn either way. */
    for (int j = 0; j < 7; ++j) mirror[j] = flat[j < 3 ? j : 6 - j];
    render(0, mirror);
    for (int y = 0; y < CF_VIEW_H; ++y)
        for (int x = 0; x < 2 * CF_CX; ++x) assert(px(x, y) == px(2 * CF_CX - 1 - x, y));
    static unsigned left[(CF_VIEW_H + 3) * PITCH];
    const unsigned *swapped[7];
    for (int j = 0; j < 7; ++j) swapped[j] = ring[6 - j];
    for (int frac = ONE / 8; frac < ONE / 2; frac += ONE / 8) {
        render(-frac, swapped);
        memcpy(left, frame, sizeof(frame));
        render(frac, ring);
        for (int y = 0; y < CF_VIEW_H; ++y)
            for (int x = 0; x < 2 * CF_CX; ++x) assert(px(x, y) == left[y * PITCH + 2 * CF_CX - 1 - x]);
    }
    /* Continuity: covers move, turn and fade from one continuous position, so a small step changes
       only a little, including where the centre changes hands (frac -1/2 after c, +1/2 before). */
    static unsigned a[(CF_VIEW_H + 3) * PITCH];
    const unsigned *next[7];
    for (int j = 0; j < 7; ++j) next[j] = ring[(j + 1) % 7];
    render(ONE / 2 - 1, ring);
    memcpy(a, frame, sizeof(frame));
    render(-ONE / 2, next);
    assert(differ(a, frame, 6) < 200);
    int worst = 0;
    for (int f = -ONE / 2; f + ONE / 256 < ONE / 2; f += ONE / 256) {
        render(f, ring);
        memcpy(a, frame, sizeof(frame));
        render(f + ONE / 256, ring);
        int d = differ(a, frame, 24);
        worst = d > worst ? d : worst;
    }
    assert(worst < CF_VIEW_W * CF_VIEW_H / 50);
}

int coverflow_hit(int, int, int);
void coverflow_lost_touch(void);
int coverflow_position_held(void), lettered(void *), cf_fx_has(int);
void coverflow_position_reset(void);
static unsigned batch; /* the dispatch time of moves queued together, else 0 */
static int touch_at(int type, int x, int y, unsigned t) { /* t: when the event was posted */
    int e[16] = {0};
    e[0] = type, e[EVENT_TIME / 4] = t, e[EVENT_X / 4] = x, e[EVENT_Y / 4] = y;
    clock_ms = batch ? batch : t;
    return touch_fn(0, e);
}
/* The glide ends as stock completion would: the index takes the offset, which goes back to 0. */
static void glide_end(widget *s) {
    char *raw = s->raw;
    int n = s->nkids, i = (*(int *)(raw + SLIDE_INDEX) - glide_goal / CF_STRIDE) % n;
    *(int *)(raw + SLIDE_INDEX) = i < 0 ? i + n : i;
    *(int *)(raw + SLIDE_OFFSET) = 0;
    *(void **)(raw + SLIDE_ANIMATOR) = 0;
    changed_fn(0, 0);
}
static int offset(widget *s) { return *(int *)(s->raw + SLIDE_OFFSET); }
static const char *album_caption(widget *covers_view) { /* the first label: the album's */
    for (int i = 0; i < covers_view->nkids; ++i)
        if (!strcmp(w[covers_view->kids[i]].type, "hscroll_label")) return w[covers_view->kids[i]].text;
    return "";
}

/* Touch: the hit test agrees with the drawn covers; taps, drags, flicks, a vertical move, a catch
   and a release never seen. */
static void touches(widget *s, widget *covers_view) {
    const unsigned *ring[7];
    for (int j = 0; j < 7; ++j) ring[j] = flat[j];
    for (int frac = -ONE / 2; frac < ONE / 2; frac += ONE / 8) {
        render(frac, ring);
        for (int y = 1; y < CF_TOP + 160 - 1; ++y) /* the bodies, above the reflections */
            for (int x = 1; x < CF_VIEW_W - 1; ++x) {
                int j = coverflow_hit(frac, x, y), same = 1;
                for (int d = 0; d < 4; ++d) same &= coverflow_hit(frac, x + (d & 1 ? d - 2 : 0), y + (d & 1 ? 0 : d - 1)) == j;
                if (same && j != 99) assert(slot_of(px(x, y)) == j + 3); /* away from the edges */
                if (same && j == 99 && y < CF_TOP + 80) /* black, or a cover too faint to tap; reflections below */
                    for (int i = 0; i < 3; ++i) assert(ch(px(x, y), i) < 64);
            }
    }
    char *raw = s->raw;
    int n = s->nkids, side = CF_CX + CF_X1 * CF_EYE / (CF_EYE + CF_Z1), mid = CF_TOP + 80;
    *(int *)(raw + SLIDE_INDEX) = 3, *(int *)(raw + SLIDE_OFFSET) = 0;
    /* A tap on the right-hand cover glides it to the centre, as the wheel's step; the left-hand one,
       back. A tap on the background does nothing. */
    touch_at(EVT_POINTER_DOWN, side, mid, 0); touch_at(EVT_POINTER_UP_BEFORE, side, mid, 80);
    assert(glides == 1 && glide_goal == -CF_STRIDE && glide_easing == SLIDE_EASING && glide_ms == CF_TAP_MS);
    glide_end(s); assert(*(int *)(raw + SLIDE_INDEX) == 4 && !strcmp(album_caption(covers_view), names[4]));
    touch_at(EVT_POINTER_DOWN, 2 * CF_CX - side, mid, 0); touch_at(EVT_POINTER_UP_BEFORE, 2 * CF_CX - side, mid, 80);
    assert(glides == 2 && glide_goal == CF_STRIDE && paused == 0);
    glide_end(s);
    touch_at(EVT_POINTER_DOWN, 5, 5, 0); touch_at(EVT_POINTER_UP_BEFORE, 5, 5, 80);
    assert(glides == 2 && !timer_fn);
    /* A drag follows the finger, CF_DRAG_PX an album, from where it passed the slop. A flick right glides on, decelerating, to a cover further left in the list. */
    touch_at(EVT_POINTER_DOWN, 100, 100, 0);
    touch_at(EVT_POINTER_MOVE_BEFORE, 100 + CF_SLOP - 1, 100, 10); assert(offset(s) == 0);
    touch_at(EVT_POINTER_MOVE_BEFORE, 110, 102, 20); assert(offset(s) == 0);
    touch_at(EVT_POINTER_MOVE_BEFORE, 110 + CF_DRAG_PX / 2, 102, 40); assert(offset(s) == CF_STRIDE / 2);
    touch_at(EVT_POINTER_MOVE_BEFORE, 110 + CF_DRAG_PX, 102, 60); assert(offset(s) == CF_STRIDE);
    touch_at(EVT_POINTER_UP_BEFORE, 110 + CF_DRAG_PX + 10, 102, 64);
    assert(glides == 3 && glide_easing == EASE_CUBIC_OUT && glide_goal % CF_STRIDE == 0 && glide_goal >= 3 * CF_STRIDE);
    assert(glide_ms > CF_SETTLE_MS && glide_ms <= CF_GLIDE_MAX);
    int albums = glide_goal / CF_STRIDE;
    glide_end(s); assert(*(int *)(raw + SLIDE_INDEX) == ((3 - albums) % n + n) % n);
    /* A drag that rests before it lifts settles on the nearest cover; a third of the way it goes back. */
    *(int *)(raw + SLIDE_INDEX) = 3;
    touch_at(EVT_POINTER_DOWN, 200, 100, 0);
    touch_at(EVT_POINTER_MOVE_BEFORE, 200 - 20, 100, 20);
    touch_at(EVT_POINTER_MOVE_BEFORE, 200 - 20 - CF_DRAG_PX * 2 / 3, 100, 60);
    touch_at(EVT_POINTER_UP_BEFORE, 200 - 20 - CF_DRAG_PX * 2 / 3, 100, 60 + CF_STILL_MS + 40);
    assert(glides == 4 && glide_goal == -CF_STRIDE && glide_ms == CF_SETTLE_MS);
    glide_end(s);
    touch_at(EVT_POINTER_DOWN, 200, 100, 0);
    touch_at(EVT_POINTER_MOVE_BEFORE, 200 - 20, 100, 20);
    touch_at(EVT_POINTER_MOVE_BEFORE, 200 - 20 - CF_DRAG_PX / 3, 100, 60);
    touch_at(EVT_POINTER_UP_BEFORE, 200 - 20 - CF_DRAG_PX / 3, 100, 200);
    assert(glides == 5 && glide_goal == 0);
    glide_end(s); assert(*(int *)(raw + SLIDE_INDEX) == 4);
    /* A drag back to where it began lifts at rest: no glide, and the still frame is asked for (the
       moving one drew the edges' covers). */
    touch_at(EVT_POINTER_DOWN, 200, 100, 0);
    touch_at(EVT_POINTER_MOVE_BEFORE, 200 - 20, 100, 20);
    touch_at(EVT_POINTER_MOVE_BEFORE, 200 - 50, 100, 40); assert(offset(s) != 0);
    touch_at(EVT_POINTER_MOVE_BEFORE, 200 - 20, 100, 60); assert(offset(s) == 0);
    invalidated = 0;
    touch_at(EVT_POINTER_UP_BEFORE, 200 - 20, 100, 60 + CF_STILL_MS + 40);
    assert(glides == 5 && invalidated == s);
    /* A slow flick still moves on at least to the next cover, never back against itself. */
    touch_at(EVT_POINTER_DOWN, 200, 100, 0);
    touch_at(EVT_POINTER_MOVE_BEFORE, 200 - 20, 100, 100);
    touch_at(EVT_POINTER_MOVE_BEFORE, 200 - 33, 100, 150); /* 260 px/s */
    touch_at(EVT_POINTER_UP_BEFORE, 200 - 33, 100, 155);
    assert(glides == 6 && glide_goal == -CF_STRIDE);
    glide_end(s); assert(*(int *)(raw + SLIDE_INDEX) == 5);
    /* Up or down is not the covers': no move, no tap. */
    touch_at(EVT_POINTER_DOWN, 200, 100, 0);
    touch_at(EVT_POINTER_MOVE_BEFORE, 203, 130, 20); touch_at(EVT_POINTER_MOVE_BEFORE, 260, 160, 40);
    touch_at(EVT_POINTER_UP_BEFORE, 260, 160, 60);
    assert(glides == 6 && offset(s) == 0 && !timer_fn);
    /* A touch while they glide stops them where they are; lifting settles, and opens nothing. */
    touch_at(EVT_POINTER_DOWN, side, mid, 0); touch_at(EVT_POINTER_UP_BEFORE, side, mid, 50);
    assert(glides == 7);
    *(int *)(raw + SLIDE_OFFSET) = -CF_STRIDE / 3;
    touch_at(EVT_POINTER_DOWN, CF_CX, mid, 100); assert(paused == 1);
    touch_at(EVT_POINTER_UP_BEFORE, CF_CX, mid, 150);
    assert(glides == 8 && glide_goal == 0 && glide_ms == CF_SETTLE_MS && !timer_fn);
    glide_end(s);
    /* A release that never arrived: the next key lets go, and so does the next touch. */
    touch_at(EVT_POINTER_DOWN, 200, 100, 0); touch_at(EVT_POINTER_MOVE_BEFORE, 180, 100, 20);
    touch_at(EVT_POINTER_MOVE_BEFORE, 130, 100, 40);
    coverflow_lost_touch(); assert(glides == 9);
    glide_end(s);
    /* A flick whose moves and release were queued behind a frame, dispatched at once, is timed by
       when they were posted. */
    batch = 500;
    touch_at(EVT_POINTER_DOWN, 200, 100, 0); touch_at(EVT_POINTER_MOVE_BEFORE, 180, 100, 20);
    touch_at(EVT_POINTER_MOVE_BEFORE, 140, 100, 40); touch_at(EVT_POINTER_UP_BEFORE, 140, 100, 45);
    batch = 0;
    assert(glides == 10 && glide_easing == EASE_CUBIC_OUT && glide_goal <= -2 * CF_STRIDE && glide_ms > CF_SETTLE_MS);
    glide_end(s);
    /* The centre cover opens its album. */
    touch_at(EVT_POINTER_DOWN, CF_CX, mid, 0); touch_at(EVT_POINTER_UP_BEFORE, CF_CX, mid, 80);
    assert(glides == 10 && timer_fn);
    int album = *(int *)(raw + SLIDE_INDEX);
    run(); assert(!strcmp(title(), names[album]) && !covers_view->visible);
    key(KEY_RETURN); assert(covers_view->visible);
    /* The position bar's scrub (coverflow_position.c): with Position Bar on, a press in the footer
       under the captions takes the bar, and the covers go to the album under the finger, a tap's
       glide a few albums on, farther at once; off, the same press is the covers' as before. */
    int *box = (int *)covers_view->raw, (*was)(const void *) = timer_fn; /* W_X, W_Y, W_W, W_H */
    int art = 160, left = box[0] + (box[2] - art) / 2, travel = art - 9, bottom = 0; /* ART_SIZE, the thumb's 9 */
    for (int i = 0; i < covers_view->nkids; ++i) /* the last caption's lower edge */
        if (!strcmp(w[covers_view->kids[i]].type, "hscroll_label")) {
            int *l = (int *)w[covers_view->kids[i]].raw;
            bottom = l[1] + l[3] > bottom ? l[1] + l[3] : bottom;
        }
    int bar = box[1] + (bottom + box[3]) / 2, g = glides, one = (travel + (n - 1) / 2) / (n - 1);
    assert(n > 2 + 4 && bottom && bar < box[1] + box[3]); /* the last album is farther than a glide */
    int kept = *(int *)(raw + SLIDE_INDEX); /* the album the page keeps, put back at the end */
    *(int *)(raw + SLIDE_INDEX) = 0, *(int *)(raw + SLIDE_OFFSET) = 0;
    touch_at(EVT_POINTER_DOWN, left + art - 1, bar, 0);
    assert(!coverflow_position_held());
    touch_at(EVT_POINTER_UP_BEFORE, left + art - 1, bar, 50);
    assert(*(int *)(raw + SLIDE_INDEX) == 0 && glides == g);
    cf_position = 1;
    int before = letters;
    touch_at(EVT_POINTER_DOWN, left + art - 1, bar, 100); /* the right end: the last album */
    assert(coverflow_position_held() && *(int *)(raw + SLIDE_INDEX) == n - 1 && glides == g);
    assert(!lettered(s) || letters == before + 1);
    touch_at(EVT_POINTER_MOVE_BEFORE, left - 12, bar + 40, 120); /* past the left end: the first */
    assert(*(int *)(raw + SLIDE_INDEX) == 0 && !offset(s) && glides == g);
    touch_at(EVT_POINTER_MOVE_BEFORE, left + 4 + one, bar, 140); /* the thumb's centre on album 1 */
    assert(glides == g + 1 && glide_goal == -CF_STRIDE && glide_ms == CF_TAP_MS && glide_easing == SLIDE_EASING);
    touch_at(EVT_POINTER_UP_BEFORE, left + 30, bar, 160); /* the release lets go, nothing more */
    assert(!coverflow_position_held() && glides == g + 1);
    glide_end(s); assert(*(int *)(raw + SLIDE_INDEX) == 1 && !strcmp(album_caption(covers_view), names[1]));
    /* A press on the covers lets go of a scrub whose release never came, and drags them. */
    touch_at(EVT_POINTER_DOWN, left + 80, bar, 200); assert(coverflow_position_held());
    touch_at(EVT_POINTER_DOWN, 200, 100, 220); assert(!coverflow_position_held());
    touch_at(EVT_POINTER_MOVE_BEFORE, 180, 100, 240); touch_at(EVT_POINTER_MOVE_BEFORE, 130, 100, 260);
    assert(offset(s) != 0);
    coverflow_lost_touch(); glide_end(s);
    /* A key with no finger seen lets go too. */
    touch_at(EVT_POINTER_DOWN, left + 80, bar, 300); assert(coverflow_position_held());
    coverflow_lost_touch(); assert(!coverflow_position_held());
    /* Held after a far jump, a frame loads the shelf's covers by the frame's budget (Fast Navigation
       off: FX_DECODES, 2), the rest the placeholder; the lift's frame loads them all. Light Mode's
       flip empties the pool, so the jump's covers are cold. */
    int fast = big_library, canvas[16] = {0}, have = 0;
    big_library = 0, light = !light;
    *(int *)(raw + SLIDE_INDEX) = 0, *(int *)(raw + SLIDE_OFFSET) = 0;
    touch_at(EVT_POINTER_DOWN, left + art - 1, bar, 400);
    assert(coverflow_position_held() && *(int *)(raw + SLIDE_INDEX) == n - 1);
    coverflow_paint(s, canvas);
    for (int j = -3; j <= 3; ++j) have += cf_fx_has((n - 1 + j) % n) != 0; /* CF_REACH either side */
    assert(have <= 2);
    touch_at(EVT_POINTER_UP_BEFORE, left + art - 1, bar, 420);
    coverflow_paint(s, canvas);
    for (int j = -3; j <= 3; ++j) assert(cf_fx_has((n - 1 + j) % n));
    big_library = fast, light = !light;
    coverflow_paint(s, canvas); /* back in the page's own colours */
    cf_position = 0;
    coverflow_position_reset();
    timer_fn = was;
    *(int *)(raw + SLIDE_INDEX) = kept, glide_goal = 0;
    glide_end(s);
}

/* A theme's corner radius takes effect at the next page open (cf_restyle refills cf_inset). */
static void restyle(void) {
    const unsigned *rest[7] = { flat[0], flat[1], flat[2], art_tex, flat[4], flat[5], flat[6] };
    theme_t *t = (theme_t *)theme();
    close_page(); t->cf.radius = 0; open_page();
    render(0, rest);
    for (int y = 0; y < 160; ++y)
        for (int x = 0; x < 160; ++x) assert(px(CF_CX - 80 + x, CF_TOP + y) == art[y * 160 + x]); /* square */
    close_page(); t->cf.radius = NP_ART_RADIUS; open_page();
    render(0, rest);
    assert(px(CF_CX - 80 + 159, CF_TOP) != art[159]); /* rounded again */
    close_page();
}

/* Minimal's frames, dark and light, at rest and mid-turn: the same bytes whatever other themes add. */
static void pinned(void) {
    const unsigned *ring[7];
    for (int j = 0; j < 7; ++j) ring[j] = j == 3 ? art_tex : flat[j];
    unsigned hash = 2166136261u;
    for (light = 0; light < 2; ++light)
        for (int frac = -ONE / 2; frac < ONE / 2; frac += ONE / 5) {
            render(frac, ring);
            for (unsigned i = 0; i < sizeof(frame) / 4; ++i) hash = (hash ^ frame[i]) * 16777619u;
        }
    light = 0;
    assert(hash == PINNED_FRAMES);
}

/* The flip's frames: the quad from its formula at 0, 45, 90, 135 and 180 degrees, the cover to 90 and
   the back after, narrowed to the axis at 90; the back reads right at the end; the eased time; the side
   covers parting over the same ease. */
void coverflow_flip_render(unsigned *, int, int, const unsigned *const[3]);
int coverflow_flip_eased(int, int);
/* As texel_render: the side covers (the shelf's frame), the cover and the back go in as the
   screen's, the frame comes out red low. */
static void (*const bgra_flip)(unsigned *, int, int, const unsigned *const[3]) = coverflow_flip_render;
static void texel_flip(unsigned *d, int pitch, int e, const unsigned *const tex[3]) {
    static unsigned sides[294 * 375], front[160 * 160], back[285 * 294];
    for (int i = 0; i < 294 * 375; ++i) sides[i] = texel(tex[0][i]);
    for (int i = 0; tex[1] && i < 160 * 160; ++i) front[i] = texel(tex[1][i]);
    for (int i = 0; tex[2] && i < 285 * 294; ++i) back[i] = texel(tex[2][i]);
    bgra_flip(d, pitch, e, (const unsigned *[3]){ sides, tex[1] ? front : 0, tex[2] ? back : 0 });
    for (int y = 0; y < 294; ++y)
        for (int x = 0; x < 375; ++x) d[y * pitch + x] = texel(d[y * pitch + x]);
}
#define coverflow_flip_render texel_flip
static void flip_frames(void) {
    static unsigned f[294 * 375], sides[294 * 375], front[160 * 160], back[285 * 294], flatf[160 * 160], flatb[285 * 294];
    const cf_style_t *cs = &shim_themes[1].cf;
    classic = 1, frame_fail = 0, square_art = 1;
    open_page();
    int H = cs->view_h, top = cs->top;
    for (int y = 0; y < H; ++y) for (int x = 0; x < 375; ++x) sides[y * 375 + x] = 0xff000000u | (unsigned)x;
    for (int i = 0; i < 160 * 160; ++i) front[i] = 0xff000000u | (unsigned)(i / 160) << 8 | (unsigned)(i % 160) << 16, flatf[i] = 0xff0000ffu; /* by columns */
    for (int i = 0; i < 285 * 294; ++i) back[i] = 0xff000000u | (unsigned)(i % 294) << 8 | (unsigned)(i / 294) << 16, flatb[i] = 0xff00ff00u;
    static unsigned plain[294 * 375];
    for (int i = 0; i < 294 * 375; ++i) plain[i] = 0xffff0000u;
    const unsigned *flat_tex[3] = { plain, flatf, flatb }, *tex[3] = { sides, front, back };
    for (int deg = 0; deg <= 180; deg += 45) {
        double E = deg / 180.0, S = sin(deg * M_PI / 180), C = cos(deg * M_PI / 180), hw = 80 + 67 * E, t0 = top + (9 - top) * E, b0 = t0 + 160 + 125 * E;
        double kr = 1 / (1 - 147 * S / 700), kl = 1 / (1 + 147 * S / 700); /* the right and left edge of the cover's own */
        double xr = 187 + hw * C * kr, xl = 187 - hw * C * kl;
        coverflow_flip_render(f, 375, deg * 65536 / 180, flat_tex);
        unsigned want = deg < 90 ? 0xff0000ffu : 0xff00ff00u, other = deg < 90 ? 0xff00ff00u : 0xff0000ffu;
        int first = -1, last = -1;
        for (int x = 0; x < 375; ++x)
            for (int y = 0; y < 294; ++y) {
                assert(f[y * 375 + x] != other);
                if (f[y * 375 + x] == want) { if (first < 0) first = x; last = x; }
            }
        if (deg == 90) { assert(first < 0); continue; } /* edge on, on the axis */
        double lo = xl < xr ? xl : xr, hi = xl < xr ? xr : xl, klo = xl < xr ? kl : kr, khi = xl < xr ? kr : kl;
        assert(fabs(first - lo) <= 1 && fabs(last + 1 - hi) <= 1);
        for (int side = 0; side < 2; ++side) {
            int x = side ? last : first, y0 = -1, y1 = -1;
            double k = side ? khi : klo;
            for (int y = 0; y < 294; ++y) if (f[y * 375 + x] == want) { if (y0 < 0) y0 = y; y1 = y; }
            double wt = 147 + (t0 - 147) * k, wb = 147 + (b0 - 147) * k;
            assert(fabs(y0 - (wt < 0 ? 0 : wt)) <= 2 && fabs(y1 + 1 - (wb > 294 ? 294 : wb)) <= 2);
        }
    }
    /* The cover where the shelf has it, 1:1; the back reading right, 1:1 at the panel's place. */
    coverflow_flip_render(f, 375, 0, tex);
    for (int y = 0; y < 160; ++y) for (int x = 0; x < 160; ++x) assert(f[(top + y) * 375 + 107 + x] == front[x * 160 + y]);
    assert((f[(top + 5) * 375 + 106] & 0xffffffu) == 106);
    coverflow_flip_render(f, 375, 65536, tex);
    for (int y = 0; y < 285; ++y) for (int x = 0; x < 294; ++x) assert(f[(9 + y) * 375 + 40 + x] == back[y * 294 + x]);
    /* The eased time: an ease-out either way, so the first 16 ms frame is past twice linear's share, to the panel and back. */
    assert(coverflow_flip_eased(-5, 1) == 0 && coverflow_flip_eased(0, 1) == 0 && coverflow_flip_eased(270, 1) == 65536 && coverflow_flip_eased(300, 1) == 65536);
    assert(coverflow_flip_eased(0, -1) == 65536 && coverflow_flip_eased(270, -1) == 0);
    assert(coverflow_flip_eased(16, 1) > 2 * 16 * 65536 / 270 && coverflow_flip_eased(16, -1) < 65536 - 2 * 16 * 65536 / 270);
    for (int ms = 0; ms <= 270; ++ms) { assert(coverflow_flip_eased(ms + 1, 1) >= coverflow_flip_eased(ms, 1)); }
    assert(coverflow_flip_eased(135, 1) == 57344 && coverflow_flip_eased(135, -1) == 8192);
    /* The sides part over the same ease: none at the start, 12 at half, 24 at the end, the paper between and under the shelf. */
    const unsigned *none[3] = { sides, 0, 0 };
    for (int half = 0; half < 2; ++half) {
        light = half;
        unsigned paper = half ? 0xffffffffu : 0xff000000u;
        static const struct { int e, part; } at[3] = { { 0, 0 }, { 32768, 12 }, { 65536, 24 } };
        for (int i = 0; i < 3; ++i) {
            int p = at[i].part;
            coverflow_flip_render(f, 375, at[i].e, none);
            for (int y = 0; y < 294; ++y)
                for (int x = 0; x < 375; ++x) {
                    unsigned got = f[y * 375 + x], want = y >= H || (x >= 187 - p && x < 187 + p) ? paper : 0xff000000u | (unsigned)(x < 187 ? x + p : x - p);
                    assert(got == want);
                }
        }
    }
    light = 0;
    square_art = 0;
    close_page();
    classic = 0;
    open_page(); /* Minimal's values again */
    close_page();
}

/* The landing's path: the panel's back (180 degrees) at the panel's place, on the flip's own way
   round to Now Playing's keystone at the art's place; the left edge the nearer all the way; the
   travel done by 55% of the time, the size and turn eased over all of it. */
static void land_geometry(void) {
    const int from[4] = { 40, 9, 294, 285 }, to[3] = { 16, 22, 178 };
    const double lean = asin(700 * (1 - 224 / 256.0) / (1 + 224 / 256.0) / 89) * 180 / M_PI, i = 178 * (256 - 224) / 512.0;
    const double ks[8] = { 16, 22, 194, 22 + i, 194, 200 - i, 16, 200 };
    float q[8], deg, was = 0, cx_was = 1e9f;
    assert(land_ease(0) == 0 && land_ease(1) == 1 && land_ease(.5f) == .875f && land_ease(-1) == 0 && land_ease(2) == 1);
    land_quad(from, to, 0, 400, 55, 0, q, &deg);
    assert(deg == 180 && fabsf(q[0] - 334) <= .5f);
    float lo = 1e9f, hi = -1e9f, top = 1e9f, bot = -1e9f;
    for (int j = 0; j < 8; j += 2) lo = fminf(lo, q[j]), hi = fmaxf(hi, q[j]), top = fminf(top, q[j + 1]), bot = fmaxf(bot, q[j + 1]);
    assert(fabsf(lo - 40) <= .5f && fabsf(hi - 334) <= .5f && fabsf(top - 9) <= .5f && fabsf(bot - 294) <= .5f);
    for (int ms = 0; ms <= 420; ++ms) {
        land_quad(from, to, ms, 400, 55, 0, q, &deg);
        float cx = (q[0] + q[2] + q[4] + q[6]) / 4;
        top = 1e9f, bot = -1e9f;
        for (int j = 1; j < 8; j += 2) top = fminf(top, q[j]), bot = fmaxf(bot, q[j]);
        if (ms >= 1 && ms <= 399) assert(q[7] - q[1] >= q[5] - q[3]);
        if (ms <= 400) assert(deg >= was);
        if (ms >= 2 && ms <= 390) assert(deg > was);
        if (ms == 1) assert(deg > 180);
        if (ms <= 190) assert(cx <= cx_was);
        if (ms >= 220) assert(fabsf(cx - 105) <= 2.5f);
        if (ms == 220) assert(bot - top > 178);
        if (ms >= 400) {
            assert(fabs(deg - (360 - lean)) <= .001);
            for (int j = 0; j < 8; ++j) assert(fabs(q[j] - ks[j]) <= .01);
        }
        was = deg, cx_was = cx;
    }
}

/* Centred's: from the same panel, the turn goes on to 360, onto the art's square itself, with no keystone; at the start
   it is Left's to the pixel, and it never turns back. Either size, full screen (the panel 26 rows lower) or not. */
static void land_geometry_flat(void) {
    static const int cases[2][7] = { { 40, 35, 294, 285, 83, 12, 209 }, { 40, 9, 294, 285, 94, 8, 187 } };
    for (int k = 0; k < 2; ++k) {
        const int *from = cases[k], *to = cases[k] + 4;
        float q[8], left[8], deg, was = 0, x = (float)to[0], y = (float)to[1], s = (float)to[2];
        const float want[8] = { x, y, x + s, y, x + s, y + s, x, y + s };
        land_quad(from, to, 0, 600, 55, 1, q, &deg);
        land_quad(from, to, 0, 600, 55, 0, left, &was);
        assert(deg == 180 && was == 180 && !memcmp(q, left, sizeof q));
        for (int ms = 0; ms <= 620; ++ms) {
            land_quad(from, to, ms, 600, 55, 1, q, &deg);
            assert(deg >= was && deg <= 360);
            if (ms && ms < 580) assert(deg > was);
            if (ms >= 600) {
                assert(deg == 360);
                for (int j = 0; j < 8; ++j) assert(fabsf(q[j] - want[j]) < .01f);
            }
            was = deg;
        }
    }
}

/* The landing's frames: before Now Playing comes in, the whole frame, opaque: the paper, the shelf
   parted as the flip leaves it and fading out, the panel's back 1:1 at the start; then only the face
   and its reflection over alpha 0, the veil going; from the end, slant_render's art exactly, on
   either paper. The back reads as the panel did all the while it shows, the front as the art. */
void slant_render(unsigned *, int, int, int, const unsigned *, int, unsigned);
/* A texel that changes fast from one to the next, red across and green down. */
static double wave(double at) { return 128 + 100 * sin(at * .9); }
static unsigned wavy(int x, int y) { return 0xff000000u | (unsigned)wave(x) << 16 | (unsigned)wave(y) << 8; }
/* Whether p is wavy's bilinear stretch to side x side at x, y. */
static int blended(unsigned p, int x, int y, int side) {
    int at[2] = { x, y }, ok = 1;
    for (int i = 0; i < 2; ++i) {
        double u = (at[i] + .5) * 160 / side - .5;
        int a = u < 0 ? 0 : (int)u, b = u < 0 || a > 158 ? a : a + 1;
        double want = (int)wave(a) + ((int)wave(b) - (int)wave(a)) * (u < 0 ? 0 : u - a);
        ok &= fabs((int)(p >> (16 - 8 * i) & 255) - want) <= 6;
    }
    return ok;
}
static void land_frames(void) {
    enum { W = 375, H = 294, S = 178, REFL = (178 * 22 + 99) / 100 };
    static unsigned f[W * H], shelf[W * H], back[285 * 294], front[160 * 160], sback[285 * 294], sfront[160 * 160], want[S * (S + REFL)];
    classic = 1;
    open_page();
    int vh = shim_themes[1].cf.view_h, box[4], veil;
    assert(vh < H);
    for (int i = 0; i < W * H; ++i) shelf[i] = 0xff00ff00u;
    for (int i = 0; i < 285 * 294; ++i) back[i] = 0xff0000ffu, sback[i] = 0xff000000u | (unsigned)(40 + 60 * (i % 294 * 4 / 294));
    for (int i = 0; i < 160 * 160; ++i) front[i] = 0xffff0000u, sfront[i] = 0xff000000u | (unsigned)(40 + 60 * (i % 160 / 40));
    land_t L = { { 40, 9, 294, 285 }, { 16, 22, S }, 400, 55, 0, 110, 90, 100, shelf, back, front, 0xff000000u, 0, 0, 0, 0 };
    float q[8], deg;
#define A(p) ((p) >> 24)
#define R(p) ((p) >> 16 & 255)
#define G(p) ((p) >> 8 & 255)
#define B(p) ((p) & 255)
    /* the start: the panel where it stood, the shelf parted, the paper under it */
    assert(land_frame(f, W, 0, &L, box, &veil) == 1 && veil == 255);
    assert(f[(9 + 142) * W + 40 + 147] == 0xff0000ffu && f[5 * W + PANEL_X - 24 - 1] == 0xff00ff00u && f[(H - 1) * W + 5] == 0xff000000u);
    assert(land_frame(f, W, 60, &L, box, &veil) == 1);
    unsigned p = f[5 * W + PANEL_X - 24 - 1];
    assert(G(p) > 0 && G(p) < 255 && !R(p) && !B(p) && A(p) == 255);
    /* Now Playing coming in: the frame no longer opaque, its veil going */
    assert(land_frame(f, W, 96, &L, box, &veil) == 0 && abs(veil - 240) <= 3);
    /* mid-way: the front, opaque inside, nothing outside it, the box holding it */
    assert(land_frame(f, W, 200, &L, box, &veil) == 0 && veil == 0);
    land_quad(L.from, L.to, 200, 400, 55, 0, q, &deg);
    float lo = 1e9f, hi = -1e9f, top = 1e9f, bot = -1e9f;
    for (int j = 0; j < 8; j += 2) lo = fminf(lo, q[j]), hi = fmaxf(hi, q[j]), top = fminf(top, q[j + 1]), bot = fmaxf(bot, q[j + 1]);
    assert(f[(int)((top + bot) / 2) * W + (int)((lo + hi) / 2)] == 0xffff0000u);
    assert(A(f[box[1] * W + box[0] + box[2] - 1]) == 0);
    assert(box[0] <= (int)lo && box[1] <= (top < 0 ? 0 : (int)top) && box[0] + box[2] >= (int)ceilf(hi) && box[1] + box[3] >= (int)ceilf(bot));
    /* the reflection under the near edge, partly there, red */
    assert(land_frame(f, W, 300, &L, box, &veil) == 0);
    land_quad(L.from, L.to, 300, 400, 55, 0, q, &deg);
    int rx = (int)ceilf(q[6]) + 4, ry = (int)q[7] + 3;
    p = f[ry * W + rx];
    assert(A(p) > 0 && A(p) < 255 && R(p) > G(p) && R(p) > B(p));
    /* column 16 holds only the 3% of the face past x 16.97: its share of the reflection, nothing left of it */
    assert(box[0] == (int)q[6] && A(f[ry * W + (int)q[6]]) * 8 < A(p));
    /* the landing: the reflection steady across it; slant_render's art, exactly, at the art's place */
    assert(land_frame(f, W, 399, &L, box, &veil) == 0);
    p = f[(22 + S + 4) * W + 17];
    int before = (int)(R(p) * A(p) / 255);
    assert(land_frame(f, W, 400, &L, box, &veil) == 2);
    assert(box[0] == 16 && box[1] == 22 && box[2] == S && box[3] == S + REFL);
    assert(abs((int)R(f[(22 + S + 4) * W + 17]) - before) <= 3);
    slant_render(want, S, S, S + REFL, front, 160, 0);
    for (int y = 0; y < S + REFL; ++y) for (int x = 0; x < S; ++x) assert(f[(22 + y) * W + 16 + x] == want[y * S + x]);
    /* any panel, any ms: the box inside the frame, never a negative size (a playlist's panel's edge-on turn once
       cleared a negative width, off the end of the frame) */
    for (int fx = -60; fx <= 120; fx += 20)
        for (int fy = -40; fy <= 60; fy += 20)
            for (int fw = 200; fw <= 300; fw += 47) {
                land_t any = L;
                any.from[0] = fx, any.from[1] = fy, any.from[2] = fw, any.from[3] = fw - 9;
                for (int ms = 0; ms <= 400; ms += 10) {
                    land_frame(f, W, ms, &any, box, &veil);
                    assert(box[0] >= 0 && box[1] >= 0 && box[2] >= 0 && box[3] >= 0);
                    assert(box[0] + box[2] <= W && box[1] + box[3] <= H);
                }
            }
    /* Now Playing late: every frame of the motion opaque */
    land_t late = L;
    late.np_at = 400;
    for (int ms = 0; ms < 400; ++ms) assert(land_frame(f, W, ms, &late, box, &veil) == 1);
    /* stripes: the front left to right as the art; the back as the panel, 1:1 at the start and
       reading the same way round while it shows */
    land_t st = L;
    st.back = sback, st.front = sfront;
    land_frame(f, W, 0, &st, box, &veil);
    for (int y = 0; y < 285; ++y) for (int x = 0; x < 294; ++x) assert(f[(9 + y) * W + 40 + x] == sback[y * 294 + x]);
    for (int ms = 50; ms <= 300; ms += 250) {
        land_frame(f, W, ms, &st, box, &veil);
        land_quad(L.from, L.to, ms, 400, 55, 0, q, &deg);
        int y = (int)((q[1] + q[7] + q[3] + q[5]) / 4), seen = 0, last = -1;
        for (int x = 0; x < W; ++x) {
            unsigned c = f[y * W + x];
            if (A(c) != 255 || R(c) || G(c) || (B(c) - 40) % 60) continue;
            int k = (int)(B(c) - 40) / 60;
            if (k != last) assert(k == seen++), last = k;
        }
        assert(seen == 4);
    }
    /* the reflection's first rows mirror the front's last, never what lies after it in memory */
    static unsigned guarded[161 * 160];
    for (int i = 0; i < 161 * 160; ++i) guarded[i] = i < 160 * 160 ? 0xffff0000u : 0xff00ffffu;
    land_t g = L;
    g.front = guarded;
    for (int ms = 250; ms < 400; ms += 50) {
        assert(land_frame(f, W, ms, &g, box, &veil) == 0);
        for (int y = box[1]; y < box[1] + box[3]; ++y)
            for (int x = box[0]; x < box[0] + box[2]; ++x) assert(!G(f[y * W + x]) && !B(f[y * W + x]));
    }
    /* Light Mode's paper */
    land_t light_paper = L;
    light_paper.paper = 0xfff4f4f4u;
    land_frame(f, W, 0, &light_paper, box, &veil);
    assert(f[(H - 1) * W + 5] == 0xfff4f4f4u);
    assert(land_frame(f, W, 400, &light_paper, box, &veil) == 2);
    slant_render(want, S, S, S + REFL, front, 160, 0xf4);
    for (int y = 0; y < S + REFL; ++y) for (int x = 0; x < S; ++x) assert(f[(22 + y) * W + 16 + x] == want[y * S + x]);
    /* Centred's, full screen: the frame 26 rows taller, the shelf and the panel that much lower, the paper above them */
    enum { T = 26, FS = 209 };
    static unsigned c[W * (H + T) + W], whole[160 * 160];
    static unsigned short inset[160];
    for (int i = 0; i < W; ++i) c[W * (H + T) + i] = 0xdeadbeefu; /* a row past it, never written */
    for (int i = 0; i < 160 * 160; ++i) whole[i] = 0xff000000u | (unsigned)(i % 160) << 16 | (unsigned)(i / 160) << 8;
    land_t C = { { 40, 9 + T, 294, 285 }, { 83, 12, FS }, 400, 55, 0, 110, 90, 100, shelf, back, front, 0xff000000u, T, 1, 0, 0 };
    assert(land_frame(c, W, 0, &C, box, &veil) == 1 && veil == 255);
    assert(land_frame(f, W, 0, &L, box, &veil) == 1);
    for (int i = 0; i < W * T; ++i) assert(c[i] == 0xff000000u);
    assert(!memcmp(c + W * T, f, sizeof f)); /* Left's first frame, lower */
    assert(land_frame(c, W, 200, &C, box, &veil) == 0 && !veil);
    land_quad(C.from, C.to, 200, 400, 55, 1, q, &deg);
    assert(c[(int)((q[1] + q[7]) / 2) * W + (int)((q[0] + q[2]) / 2)] == 0xffff0000u);
    /* no reflection at any ms: under the face's lowest row, nothing */
    for (int ms = 90; ms <= 400; ms += 5) {
        memset(c, 0, sizeof(unsigned) * W * (H + T));
        land_frame(c, W, ms, &C, box, &veil);
        land_quad(C.from, C.to, ms, 400, 55, 1, q, &deg);
        int low = (int)ceilf(fmaxf(q[5], q[7])) + 1;
        for (int i = low * W; i < W * (H + T); ++i) assert(!A(c[i]));
    }
    /* landed: 2, the art's square, the whole cover the right way round, its edges solid, clear outside it */
    C.front = whole;
    memset(c, 0, sizeof(unsigned) * W * (H + T));
    for (int ms = 400; ms <= 900; ms += 500) {
        assert(land_frame(c, W, ms, &C, box, &veil) == 2 && !veil);
        assert(box[0] == 83 && box[1] == 12 && box[2] == FS && box[3] == FS);
        for (int y = 0; y < H + T; ++y) for (int x = 0; x < W; ++x) {
            unsigned v = c[y * W + x];
            int in = x >= 83 && x < 83 + FS && y >= 12 && y < 12 + FS;
            assert(A(v) == (in ? 255u : 0u));
            if (in) assert(abs((int)R(v) - (x - 83) * 160 / FS) <= 1 && abs((int)G(v) - (y - 12) * 160 / FS) <= 1);
        }
    }
    /* the cover, smaller than the art, blended between its texels, not some of them repeated */
    for (int i = 0; i < 160 * 160; ++i) whole[i] = wavy(i % 160, i / 160);
    land_frame(c, W, 400, &C, box, &veil);
    for (int y = 0; y < FS; ++y) for (int x = 0; x < FS; ++x) assert(blended(c[(12 + y) * W + 83 + x], x, y, FS));
    for (int i = 0; i < 160 * 160; ++i) whole[i] = 0xff000000u | (unsigned)(i % 160) << 16 | (unsigned)(i / 160) << 8;
    /* ... even with Now Playing's fade as late as the end */
    land_t end = C;
    end.np_at = 400, end.np_ms = 0;
    assert(land_frame(c, W, 399, &end, box, &veil) == 1 && land_frame(c, W, 400, &end, box, &veil) == 2 && !veil);
    /* the shelf's corners: cut on the front only, all four alike; the back's are square */
    for (int k = 0; k < 11; ++k) inset[k] = inset[159 - k] = (unsigned short)((11 - k) * 256);
    land_t cut = C;
    cut.inset = inset;
    memset(c, 0, sizeof(unsigned) * W * (H + T));
    land_frame(c, W, 400, &cut, box, &veil);
    for (int j = 0; j < 20; ++j) for (int i = 0; i < 20; ++i) {
        unsigned a = A(c[(12 + j) * W + 83 + i]);
        assert(abs((int)a - (int)A(c[(12 + j) * W + 83 + FS - 1 - i])) <= 24);
        assert(abs((int)a - (int)A(c[(12 + FS - 1 - j) * W + 83 + i])) <= 2);
    }
    assert(!A(c[12 * W + 83]) && A(c[12 * W + 83 + 40]) == 255 && A(c[(12 + 40) * W + 83]) == 255);
    land_frame(c, W, 0, &cut, box, &veil);
    for (int i = 0; i < 285 * 294; ++i) assert(c[(9 + T + i / 294) * W + 40 + i % 294] == 0xff0000ffu);
    /* a cover not square: its bars (alpha 0) stay clear, in the motion and landed */
    static unsigned wide[160 * 160];
    for (int i = 0; i < 160 * 160; ++i) wide[i] = i / 160 < 20 || i / 160 >= 140 ? 0 : 0xffff0000u;
    land_t bars = C;
    bars.front = wide;
    for (int ms = 300; ms <= 400; ms += 100) {
        land_frame(c, W, ms, &bars, box, &veil);
        assert(!A(c[(box[1] + 8) * W + box[0] + box[2] / 2]) && !A(c[(box[1] + box[3] - 9) * W + box[0] + box[2] / 2]));
        assert(c[(box[1] + box[3] / 2) * W + box[0] + box[2] / 2] == 0xffff0000u);
    }
    /* any art, any ms: inside the frame */
    for (int side = 1; side <= 294; side += 41)
        for (int x = 0; x + side <= W; x += 60)
            for (int y = 0; y + side <= H + T; y += 60) {
                land_t any = cut;
                any.to[0] = x, any.to[1] = y, any.to[2] = side;
                for (int ms = 0; ms <= 400; ms += 20) {
                    land_frame(c, W, ms, &any, box, &veil);
                    assert(box[0] >= 0 && box[1] >= 0 && box[2] >= 0 && box[3] >= 0);
                    assert(box[0] + box[2] <= W && box[1] + box[3] <= H + T);
                }
            }
    for (int i = 0; i < W; ++i) assert(c[W * (H + T) + i] == 0xdeadbeefu);
#undef A
#undef R
#undef G
#undef B
    close_page();
    classic = 0;
    open_page();
    close_page();
}

/* Classic's shelf: side covers facing the centre, their edges meeting there, on a horizon 63%
   down the cover, each flat colour exact out to the third, reflections under the slanted feet. */
static void classic_light_shelf(void) {
    static unsigned f[300 * PITCH], g[300 * PITCH];
    const cf_style_t *c = &shim_themes[1].cf;
    const unsigned *wide[15], **ring = flat_ring(wide);
    classic = 1, frame_fail = 0, square_art = 1;
    open_page();
    widget *s = slide();
    int *geo = (int *)s->raw, H = c->view_h, canvas[16] = { 0 }, top = c->top, hz = top + 160 * c->horizon / 100;
    /* The page: one frame as tall as the theme says, its stride kept, drawn 1:1; the captions in their boxes. */
    assert(frames == 1 && geo[3] == H && slide_menu_item_width(s) + *(int *)(s->raw + SLIDE_SPACER) == c->stride);
    *(int *)(s->raw + SLIDE_INDEX) = 3; *(int *)(s->raw + SLIDE_OFFSET) = 0;
    coverflow_paint(s, canvas);
    assert(drawn[2] == CF_VIEW_W && drawn[3] == H && drawn_format == 3); /* the screen's, so stock copies it */
#define F(x, y) f[(y) * PITCH + (x)]
    for (unsigned i = 0; i < sizeof(f) / 4; ++i) f[i] = 0x12345678u;
    coverflow_render(f, PITCH, 0, ring);
    for (int y = 0; y < 300; ++y)
        for (int x = 0; x < PITCH; ++x) assert((y < H && x < CF_VIEW_W) == (F(x, y) != 0x12345678u));
    /* The outer edge, its height and where it sits on the horizon, a cover at a time; no shading. */
    static const int out[3] = { 121, 154, 188 }, tall[2] = { 166, 164 };
    int prev = 0, h1 = 0;
    for (int j = 1; j <= 3; ++j) {
        int edge = -1, rows = 0, first = -1;
        for (int x = CF_CX; x < CF_VIEW_W; ++x)
            if (F(x, hz) == colours[3 + j]) edge = x;
        assert(abs(edge + 1 - CF_CX - out[j - 1]) <= 1);
        if (j > 1 && j < 3) assert(abs(edge + 1 - CF_CX - prev - 33) <= 1);
        prev = edge + 1 - CF_CX;
        for (int y = 0; y < H; ++y) /* most of the row: the reflection stays under that */
            if (ch(F(edge, y), 0) + ch(F(edge, y), 1) + ch(F(edge, y), 2) >= 256) first = first < 0 ? y : first, ++rows;
        if (j < 3) assert(abs(rows - tall[j - 1]) <= 2);
        if (j == 1) h1 = rows;
        assert(abs((hz - first) * 100 / rows - 63) <= 2);
        for (int x = 0; x < CF_VIEW_W; ++x) assert(F(x, H - 1) == 0xff000000u); /* no reflection cut */
    }
    assert(h1);
    /* Top and bottom edges of the first cover meet within 3 px of the centre column. */
    int xs[2] = { CF_CX + 84, CF_CX + 118 }, hs[2] = { 0, 0 };
    for (int i = 0; i < 2; ++i)
        for (int y = 0; y < H; ++y) hs[i] += F(xs[i], y) == colours[4];
    assert(hs[1] > hs[0]);
    assert(abs((xs[0] - CF_CX) - hs[0] * (xs[1] - xs[0]) / (hs[1] - hs[0])) <= 3);
    /* The centre cover is square at 58 to 218 on the screen under the 26 px bar. */
    assert(top + 26 == 58 && F(CF_CX, top - 1) == 0xff000000u && F(CF_CX, top) == colours[3] && F(CF_CX, top + 159) == colours[3]);
    /* Its reflection: 46 rows, from 35% of the cover, never brighter going down, all in the frame. */
    int rows = 0, last = 256;
    for (int y = top + 160; y < H; ++y) {
        int v = ch(F(CF_CX, y), 0);
        assert(v <= last);
        if (y == top + 160) assert(abs(v - 255 * 35 / 100) <= 3);
        rows += v > 0, last = v;
    }
    assert(rows >= 45 && rows <= 46);
    /* The side covers' reflections start at their own feet, lower towards the outer edge. */
    int foot[2];
    for (int i = 0; i < 2; ++i) {
        foot[i] = 0;
        for (int y = hz; y < H; ++y) foot[i] = F(xs[i], y) == colours[4] ? y + 1 : foot[i];
        assert(slot_of(F(xs[i], foot[i] + 1)) == 4 && F(xs[i], foot[i] + 1) != colours[4]);
    }
    assert(foot[1] > foot[0]);
    /* The hit test follows the horizon; the third cover is a target. */
    assert(coverflow_hit(0, CF_CX, top - 1) == 99 && coverflow_hit(0, CF_CX, top) == 0);
    assert(coverflow_hit(0, CF_CX, top + 159) == 0 && coverflow_hit(0, CF_CX, top + 160) == 99);
    assert(coverflow_hit(0, CF_CX + 100, hz) == 1 && coverflow_hit(0, CF_CX + 140, hz) == 2 && coverflow_hit(0, 373, hz) == 3);
    assert(coverflow_hit(0, 2 * CF_CX - 1 - 373, hz) == -3);
    /* Mid-turn every step changes only a little, including at the fourth cover's edge of reach and
       where the centre changes hands. */
    const unsigned *next_wide[15], **next = next_wide + 4;
    for (int j = -4; j <= 10; ++j) next[j] = ring[j + 1 <= 10 ? j + 1 : j - 6];
    int worst = 0;
    for (int fr = -ONE / 2; fr + ONE / 256 < ONE / 2; fr += ONE / 256) {
        coverflow_render(f, PITCH, fr, ring);
        coverflow_render(g, PITCH, fr + ONE / 256, ring);
        int d = differ(f, g, 24);
        worst = d > worst ? d : worst;
    }
    assert(worst < CF_VIEW_W * CF_VIEW_H / 50);
    coverflow_render(f, PITCH, ONE / 2 - 1, ring);
    coverflow_render(g, PITCH, -ONE / 2, next);
    assert(differ(f, g, 6) < 200);
    /* The way back from Now Playing (back_pose), the art's keystone at 20, 30: at ms 0 the centre cover stands there,
       its near (left) edge whole from the art's top, the side covers slid out; at its end the still shelf, pixel for
       pixel, as the motion hands over to it. */
    cf_style_t *cb = &shim_themes[1].cf;
    cb->land_back_ms = 600, cb->land_back_at = 250, cb->land_back_step = 100, cb->land_back_out = 143;
    cf_shelf_still(1); /* as coverflow_paint draws it: nothing else moves */
    coverflow_render(f, PITCH, 0, ring);
    cf_back_test(1, 0, 20, 30);
    memcpy(g, f, sizeof g), coverflow_render(g, PITCH, 0, ring); /* f's guard pixels */
#define G(x, y) g[(y) * PITCH + (x)]
    assert(G(21, 31) == colours[3] && G(21, 30 + 176) == colours[3] && G(19, 120) != colours[3]);
    assert(G(196, 120) == colours[3] && G(196, 30 + 8) != colours[3]); /* the far edge shorter: SLANT_FAR */
    /* its texels blended, none repeated, across and down */
    static unsigned waves[160 * 160];
    for (int i = 0; i < 160 * 160; ++i) waves[i] = wavy(i / 160, i % 160);
    const unsigned *centre = ring[3];
    ring[3] = waves;
    coverflow_render(g, PITCH, 0, ring);
    int repeats = 0;
    for (int i = 0; i < 140; ++i) repeats += G(40 + i, 120) == G(41 + i, 120) || G(100, 50 + i) == G(100, 51 + i);
    assert(repeats <= 3);
    /* A tick before the centre stops it is already on the shelf's pixel grid.
       A rounded-down horizon used to blend two rows until draw_posed took over. */
    cf_back_test(1, cb->land_back_at + cb->land_back_ms - 16, 20, 30);
    coverflow_render(g, PITCH, 0, ring);
    for (int y = 0; y < 160; ++y) for (int x = 0; x < 160; ++x)
        assert(G(CF_CX - 80 + x, top + y) == waves[160 * x + y]);
    ring[3] = centre;
    cf_back_test(1, 550, 20, 30);
    memcpy(g, f, sizeof g), coverflow_render(g, PITCH, 0, ring); /* f's guard pixels */
    assert(memcmp(f, g, sizeof f));
    cf_back_test(1, 900, 20, 30); /* back_len: the third cover out, 300 + 600 */
    memcpy(g, f, sizeof g), coverflow_render(g, PITCH, 0, ring); /* f's guard pixels */
    assert(!memcmp(f, g, sizeof f));
    cf_back_test(0, 0, 0, 0), cf_shelf_still(0);
    /* The first paint of a way back after another's end (bk.ms left past its length) and a changed frame: its own ms
       0, the side covers out, never the shelf at rest a frame before the motion. */
    static unsigned rest[CF_VIEW_H * CF_VIEW_W];
    coverflow_paint(s, canvas);
    memcpy(rest, shown, sizeof rest);
    cf_back_stale(20, 30);
    coverflow_paint(s, canvas);
    assert(memcmp(rest, shown, sizeof rest));
    cf_back_test(0, 0, 0, 0);
    coverflow_paint(s, canvas);
    cb->land_back_ms = cb->land_back_at = cb->land_back_step = cb->land_back_out = 0;
#undef G
    /* The light half: the shelf is the scheme's paper, and the reflection fades into it. */
    light = 1;
    coverflow_render(f, PITCH, 0, ring);
    assert(F(0, 0) == 0xffffffffu && F(CF_CX, top) == colours[3]);
    assert(abs(ch(F(CF_CX, top + 160), 2) - 255 * 65 / 100) <= 3 && F(CF_CX, top + 160 + 46) == 0xffffffffu);
    card_page = 0x101820; /* a coloured paper, each channel its own: red low, as the textures */
    coverflow_render(f, PITCH, 0, ring);
    assert(F(0, 0) == 0xff201810u && F(CF_CX, top + 160 + 46) == 0xff201810u);
    card_page = 0, light = 0;
    close_page();
    classic = 0, square_art = 0;
    open_page(); /* Minimal's values again */
    close_page();
#undef F
}

/* Classic's step (coverflow.shelf.swing): at rest, the bytes of its path switched off; mid-way the near edge swells
   to about 173 px (165 at rest) and eases out to 3 px past its rest place, where switched off it reaches about 198 and 48 px. */
static void cf_near_edge(const unsigned *f, int H, int hz, int j, int *reach, int *rows) { /* cover j, on the right */
    int edge = -1, n = 0;
    for (int x = CF_CX; x < CF_VIEW_W; ++x) edge = f[hz * PITCH + x] == colours[j] ? x : edge;
    assert(edge >= CF_CX);
    for (int y = 0; y < H; ++y) { /* most of the row: the reflection stays under that */
        unsigned p = f[y * PITCH + edge];
        n += ch(p, 0) + ch(p, 1) + ch(p, 2) >= 256;
    }
    *reach = edge + 1 - CF_CX, *rows = n;
}
static void cf_step_peak(unsigned *f, int H, int hz, const unsigned *const *ring, int *reach, int *tallest) {
    *reach = *tallest = 0;
    for (int fr = -ONE / 2; fr < ONE / 2; fr += ONE / 128) { /* the cover turning on the right: the centre's, then the next */
        int x, rows;
        coverflow_render(f, PITCH, fr, ring);
        cf_near_edge(f, H, hz, fr < 0 ? 3 : 4, &x, &rows);
        *reach = x > *reach ? x : *reach, *tallest = rows > *tallest ? rows : *tallest;
    }
}
/* The largest change of an edge's speed from one frame to the next (1/16 px), through a follow of 81 ms from rest at
   60 fps: t falling from 1 for the cover moving in, rising from 0 for the one moving out. */
int cf_path_x(int t, int u);
static int cf_step_jerk(int moving_in, int u, int first) { /* from frame first */
    enum { FRAMES = 33 };
    int x[FRAMES + 1], worst = 0;
    for (int i = 0; i <= FRAMES; ++i) {
        double s = i * (1000 / 60.0) / 81;
        int eased = i == FRAMES ? ONE : (int)(ONE * (1 - (1 + s) * exp(-s)));
        x[i] = cf_path_x(moving_in ? ONE - eased : eased, u);
    }
    for (int i = first; i < FRAMES; ++i) {
        int jerk = abs(x[i + 1] - 2 * x[i] + x[i - 1]);
        worst = jerk > worst ? jerk : worst;
    }
    return worst;
}
static void classic_light_step(void) {
    static unsigned f[300 * PITCH], off[300 * PITCH];
    cf_style_t *c = &shim_themes[1].cf;
    const unsigned *wide[15], **ring = flat_ring(wide);
    int H = c->view_h, hz = c->top + 160 * c->horizon / 100, rest, rows, reach, tallest;
    assert(c->swing == 1 && c->lift == 20);
    classic = 1, frame_fail = 0, square_art = 1;
    c->swing = 0;
    open_page();
    for (unsigned i = 0; i < sizeof(off) / 4; ++i) off[i] = f[i] = 0;
    coverflow_render(off, PITCH, 0, ring);
    cf_step_peak(f, H, hz, ring, &reach, &tallest);
    assert(reach > 160 && tallest > 190); /* what the swing takes away */
    close_page();
    c->swing = 1;
    open_page();
    for (unsigned i = 0; i < sizeof(f) / 4; ++i) f[i] = 0;
    coverflow_render(f, PITCH, 0, ring);
    assert(!memcmp(f, off, sizeof(f)));
    cf_near_edge(f, H, hz, 4, &rest, &rows);
    cf_step_peak(f, H, hz, ring, &reach, &tallest);
    assert(reach > rest && reach <= rest + 3);
    assert(abs(tallest - 173) <= 1 && abs(rows - 165) <= 1);
    /* no corner in the path: about 3 px a frame moving in, 6 at most moving out, where the near edge's quick start
       settles without a stop and the far edge's start is steep on any path through this short an eye. The landing,
       the last 300 ms: a px or two moving in, under a px moving out, with no dead stop. */
    enum { NEAR = 16 * 80, FAR = -NEAR };
    assert(cf_step_jerk(1, FAR, 1) <= 56 && cf_step_jerk(1, NEAR, 1) <= 28);
    assert(cf_step_jerk(0, NEAR, 1) <= 78 && cf_step_jerk(0, FAR, 1) <= 96);
    assert(cf_step_jerk(1, FAR, 15) <= 34 && cf_step_jerk(1, NEAR, 15) <= 28);
    assert(cf_step_jerk(0, NEAR, 15) <= 4 && cf_step_jerk(0, FAR, 15) <= 12);
    close_page();
    classic = 0, square_art = 0;
    open_page(); /* Minimal's values again */
    close_page();
}

/* A cover's far edge under the widened eye (coverflow.shelf.eye_turn): the near edge's path and height stay, the far edge's
   is the model's, and every rest pose is the bytes it was. */
static void classic_light_eye(void) {
    static unsigned f[300 * PITCH], off[300 * PITCH];
    cf_style_t *c = &shim_themes[1].cf;
    const unsigned *wide[15], **ring = flat_ring(wide);
    enum { NEAR = 16 * 80, FAR = -NEAR };
    assert(c->eye_turn == 150);
    classic = 1, frame_fail = 0, square_art = 1;
    c->eye_turn = 0;
    open_page();
    coverflow_render(off, PITCH, 0, ring);
    int near0[5], slot0[3][2];
    for (int i = 1; i < 5; ++i) near0[i] = cf_path_x(i * ONE / 5, NEAR);
    for (int i = 0; i < 3; ++i) slot0[i][0] = cf_path_x((i + 1) * ONE, NEAR), slot0[i][1] = cf_path_x((i + 1) * ONE, FAR);
    close_page();
    c->eye_turn = 150;
    open_page();
    coverflow_render(f, PITCH, 0, ring);
    assert(!memcmp(f, off, sizeof(f)));
    for (int i = 0; i < 3; ++i) /* the slots: both edges, as with no widening */
        assert(cf_path_x((i + 1) * ONE, NEAR) == slot0[i][0] && cf_path_x((i + 1) * ONE, FAR) == slot0[i][1]);
    const double T = 89 * M_PI / 180, s1 = sin(T), c1 = cos(T), E0 = 94, HW = 80, Z1 = 77;
    const double PK = (116 + HW * c1) * E0 / (E0 + Z1 - HW * s1) + 3;
    for (int i = 1; i < 5; ++i) {
        double u = i / 5.0, s = sin(T * u), co = cos(T * u), z0 = Z1 * s / s1 - 20 * u * (1 - u), d0 = E0 + z0 - HW * s;
        double O = u < .45 ? PK - (PK - 80) * (.45 - u) * (.45 - u) / (.45 * .45) : PK - 3 * (u - .45) * (u - .45) / (.55 * .55);
        double E = E0 + 150 * (1 - u * u * u * u), xc = O * d0 / E0 - HW * co, zc = E * d0 / E0 - E + HW * s;
        double far = (xc - HW * co) * E / (E + zc + HW * s), near = (xc + HW * co) * E / (E + zc - HW * s);
        assert(fabs(cf_path_x(i * ONE / 5, FAR) / 16.0 - far) < .5);
        assert(fabs(cf_path_x(i * ONE / 5, NEAR) / 16.0 - near) < .5);
        assert(abs(cf_path_x(i * ONE / 5, NEAR) - near0[i]) <= 2);
    }
    /* A tap mid-turn lands on the cover drawn there, under the wider eye. Down to the horizon: every cover's body,
       above any reflection. */
    int hz = c->top + 160 * c->horizon / 100, hits = 0;
    for (int frac = -ONE / 2; frac < ONE / 2; frac += ONE / 8) {
        coverflow_render(f, PITCH, frac, ring);
        for (int y = 1; y <= hz; ++y)
            for (int x = 1; x < CF_VIEW_W - 1; ++x) {
                int j = coverflow_hit(frac, x, y), same = 1;
                for (int d = 0; d < 4; ++d) same &= coverflow_hit(frac, x + (d & 1 ? d - 2 : 0), y + (d & 1 ? 0 : d - 1)) == j;
                if (!same || j == 99) continue;
                assert(slot_of(f[y * PITCH + x]) == (j + 10) % 7); /* the ring's colours go round */
                ++hits;
            }
    }
    assert(hits > 100000);
    close_page();
    classic = 0, square_art = 0;
    open_page();
    close_page();
}

/* Classic's step as a follow: the shares stock's animator gets, as the whole px it writes, against the critically damped
   model, from rest and through ticks that move the goal mid-step, with its speed carried across each. */
float coverflow_follow(float);
int coverflow_follow_aim(int, int, int);
static double follow_x, follow_v; /* the model: px, px/ms */
static void follow_step(double goal, double ms, double tau) {
    double w = 1 / tau, y = follow_x - goal, B = follow_v + w * y, e = exp(-w * ms);
    follow_x = goal + (y + B * ms) * e, follow_v = (B - w * (y + B * ms)) * e;
}
static void classic_light_follow(void) {
    enum { TAU = 81, STRIDE = 110 };
    /* from rest: the share is the model's, starts at no speed, stays inside the goal and ends on it */
    int T = coverflow_follow_aim(-STRIDE, TAU, -1);
    assert(T >= 550 && T <= 650);
    assert(abs((int)(-STRIDE * coverflow_follow((float)(T - 1) / T)) + STRIDE) <= 1); /* the last move: a whole px */
    follow_x = 0, follow_v = 0;
    double last = 0;
    for (int t = 0; t < T; t += 16) {
        double m = (double)t / TAU, want = 1 - (1 + m) * exp(-m), got = coverflow_follow((float)t / T);
        assert(fabs(got - want) < .002 && got >= last && got < 1);
        last = got;
    }
    assert(coverflow_follow(1) == 1);
    /* ticks at these ms after the one before: the whole px against the model, the speed across each */
    static const int gaps[] = { 75, 120, 40, 200, 60 };
    int from = 0, goal = -STRIDE, elapsed = -1;
    follow_x = 0, follow_v = 0;
    T = coverflow_follow_aim(goal - from, TAU, elapsed);
    for (unsigned i = 0; i < sizeof gaps / sizeof *gaps; ++i) {
        double before = 0;
        for (int t = 16; t <= gaps[i]; t += 16) {
            follow_step(goal, 16, TAU);
            int px = (int)(from + (goal - from) * (double)coverflow_follow((float)t / T));
            assert(abs(px - (int)follow_x) <= 1);
            before = (goal - from) * ((double)coverflow_follow((float)t / T) - coverflow_follow((float)(t - 1) / T));
        }
        int at = gaps[i] / 16 * 16;
        from = (int)(from + (goal - from) * (double)coverflow_follow((float)at / T));
        follow_x = from;
        goal -= STRIDE;
        T = coverflow_follow_aim(goal - from, TAU, at);
        double after = (goal - from) * ((double)coverflow_follow(1.0f / T) - coverflow_follow(0));
        assert(fabs(after - before) < .08); /* px a ms: nothing a frame could show */
    }
    /* A reversal carries on a moment, then comes back, with the same speed at the turn. */
    double before = (goal - from) * ((double)coverflow_follow(101.0f / T) - coverflow_follow(100.0f / T));
    assert(before < 0);
    from = (int)(from + (goal - from) * (double)coverflow_follow(100.0f / T)), goal = from + 60;
    T = coverflow_follow_aim(goal - from, TAU, 100);
    assert(fabs((goal - from) * ((double)coverflow_follow(1.0f / T) - coverflow_follow(0)) - before) < .08);
    assert(coverflow_follow(4.0f / T) < 0 && coverflow_follow(1) == 1);
    /* A goal right ahead of a fast cover never overshoots, and a goal where it stands is no division by nothing. */
    T = coverflow_follow_aim(-STRIDE * 8, TAU, -1);
    T = coverflow_follow_aim(-3, TAU, 150);
    for (int t = 0; t < T; t += 8) assert(coverflow_follow((float)t / T) < 1);
    T = coverflow_follow_aim(0, TAU, 100);
    assert(T > 0 && fabs(coverflow_follow(.5f)) < 2);
}

/* The frames as drawn: the screen's BGRA8888, opaque, red at bit 16 (texel_render's, R and B
   swapped) from the screen's textures; at rest the centre cover's middle texel, swapped. */
static void bgra_frames(void) {
    static unsigned raw[(CF_VIEW_H + 3) * PITCH], screen[7][160 * 160];
    const unsigned *ring[7], *drawn[7];
    for (int j = 0; j < 7; ++j) {
        ring[j] = j == 3 ? art_tex : flat[j], drawn[j] = screen[j];
        for (int i = 0; i < 160 * 160; ++i) screen[j][i] = texel(ring[j][i]);
    }
    for (light = 0; light < 2; ++light) {
        bgra_render(raw, PITCH, ONE / 5, drawn);
        render(ONE / 5, ring);
        for (int y = 0; y < CF_VIEW_H; ++y)
            for (int x = 0; x < CF_VIEW_W; ++x) assert(raw[y * PITCH + x] == texel(px(x, y)) && raw[y * PITCH + x] >> 24 == 255);
    }
    light = 0;
    bgra_render(raw, PITCH, 0, drawn);
    unsigned a = art[80 * 160 + 80];
    assert(raw[(CF_TOP + 80) * PITCH + CF_CX] == (0xff000000u | (a & 0xff00u) | (a & 255u) << 16 | (a >> 16 & 255u)));
}

/* column() without its fast path: column_fuzz's reference, on a frame and solid
   span of its own, c and paper as the open page has them. */
#define ART_SIZE 160
static unsigned ref_shade(unsigned p, unsigned b) {
    return ((p & 0xff00ffu) * b >> 8 & 0xff00ffu) | ((p & 0xff00u) * b >> 8 & 0xff00u);
}
static void ref_put(unsigned *px, unsigned colour, unsigned cov) {
    unsigned a = *px >> 24, have = a + (a >> 7), w = cov * (256 - have) >> 8;
    if (!a && cov == 256) {
        *px = colour | 0xff000000u;
        return;
    }
    if (!w) return;
    have += w;
    *px = ((*px & 0xffffffu) + ref_shade(colour, w)) | (have > 255 ? 255u : have) << 24;
}
static void ref_column(const cf_style_t *c, unsigned paper, unsigned *d0, int pitch, short *solid, int col, const unsigned *tex, int h, int bright, int inset) {
    if (h < 16) return;
    unsigned *d = d0 + col;
    int top = 256 * c->top + 40960 * c->horizon / 100 - h * c->horizon / 100, bottom = top + h, step = (ART_SIZE << 20) / (h >> 4);
    int ins = h * inset / (ART_SIZE * 256), clipped_top = top + ins, clipped_bottom = bottom - ins;
    int solid_top = solid[0], solid_bottom = solid[1];
    int y = clipped_top >> 8, end = (clipped_bottom + 255) >> 8, last = end < c->view_h ? end : c->view_h;
    int first = y, final = end - 1;
    int v = ((y * 256 + 128 - top) >> 4) * step >> 4;
    if (y < 0) v -= y * step, y = 0;
    unsigned *px = d + y * pitch, wash = ref_shade(paper, 256u - (unsigned)bright);
    while (y < last) {
        if (y >= solid_top && y < solid_bottom) {
            if (solid_bottom >= last) break;
            int skip = solid_bottom - y;
            v += skip * step, px += skip * pitch, y = solid_bottom;
            continue;
        }
        int run = y < solid_top && solid_top < last ? solid_top : last;
        for (; y < run; ++y, v += step, px += pitch) {
            int row = v < 0 ? 0 : v >> 16 >= ART_SIZE ? ART_SIZE - 1 : v >> 16;
            unsigned cov = 256;
            if (y == first || y == final) {
                int from = y << 8 > clipped_top ? y << 8 : clipped_top, to = (y + 1) << 8 < clipped_bottom ? (y + 1) << 8 : clipped_bottom;
                cov = (unsigned)(to - from);
            }
            ref_put(px, ref_shade(tex[row], (unsigned)bright) + wash, cov);
        }
    }
    int reflect = h * c->reflect / ART_SIZE, stop = (bottom + reflect + 255) >> 8;
    int fade = (256 << 16) / reflect;
    unsigned dim = (unsigned)bright * c->reflect_top >> 8;
    wash = ref_shade(paper, 256u - dim);
    if (stop > c->view_h) stop = c->view_h;
    for (y = (bottom + ins) >> 8, px = d + y * pitch; y < stop; ++y, px += pitch) {
        int from = y << 8 > bottom + ins ? y << 8 : bottom + ins, dist = ((from + ((y + 1) << 8)) >> 1) - bottom;
        if (dist >= reflect) break;
        if (y < 0 || (y >= solid_top && y < solid_bottom)) continue;
        int mirrored = dist * step >> 8 >> 16;
        int row = ART_SIZE - 1 - (mirrored >= ART_SIZE ? ART_SIZE - 1 : mirrored);
        unsigned cov = (unsigned)(((y + 1) << 8) - from) * (256u - (unsigned)(dist * fade >> 16)) >> 8;
        ref_put(px, ref_shade(tex[row], dim) + wash, cov);
    }
    int s0 = (clipped_top + 255) >> 8, s1 = clipped_bottom >> 8;
    s0 = s0 < 0 ? 0 : s0, s1 = s1 > c->view_h ? c->view_h : s1;
    if (s1 <= s0) return;
    if (solid_bottom > solid_top && s0 <= solid_bottom && s1 >= solid_top) {
        s0 = s0 < solid_top ? s0 : solid_top;
        s1 = s1 > solid_bottom ? s1 : solid_bottom;
    } else if (s1 - s0 <= solid_bottom - solid_top)
        return;
    solid[0] = (short)s0, solid[1] = (short)s1;
}
#define PIXEL() (r = r * 1103515245u + 12345u)
#define RND() (PIXEL() >> 8)
void cf_paper_row(unsigned *, unsigned);
/* paper_row() byte for byte put() on every pixel: random rows of runs, each clear, whole, of any alpha or an alpha
   next to an end, 1 to 12 pixels long, so they start and end anywhere in a group of five; the guard columns kept. */
static void paper_fuzz(void) {
    static const unsigned papers[4] = { 0xffffffu, 0xf4f4f4u, 0x000001u, 0x123456u }, near[4] = { 0, 1, 254, 255 };
    unsigned a[PITCH], b[PITCH], r = 777, groups[3] = { 0 };
    for (int n = 0; n < 40000; ++n) {
        for (int x = 0, left = 0, kind = 0; x < PITCH; ++x, --left) {
            if (!left) left = (int)(RND() % 12) + 1, kind = (int)(RND() % 4);
            unsigned c = RND() & 0xffffffu;
            a[x] = b[x] = kind == 0 ? 0u : c | (kind == 1 ? 255u : kind == 2 ? RND() % 256 : near[RND() % 4]) << 24;
        }
        for (int x = 0; x < CF_VIEW_W; x += 5) {
            int whole = 0, clear = 0;
            for (int k = 0; k < 5; ++k) whole += a[x + k] >> 24 == 255, clear += !a[x + k];
            ++groups[whole == 5 ? 0 : clear == 5 ? 1 : 2];
        }
        for (int x = 0; x < CF_VIEW_W; ++x) ref_put(a + x, papers[n % 4], 256);
        cf_paper_row(b, papers[n % 4]);
        assert(!memcmp(a, b, sizeof a));
    }
    assert(groups[0] > 1000 && groups[1] > 1000 && groups[2] > 1000);
}
void cf_column(unsigned *, int, short *, int, const unsigned *, int, int, int);
/* column() byte for byte its reference, over many random columns in Minimal and Classic, dark and
   light: any height to three times the rest's, brightness (whole half the time), corner inset,
   texture column, solid span, and what lies under it (empty, opaque or part covered). */
static void column_fuzz(void) {
    enum { ROWS = 300, N = 40000 };
    static unsigned a[ROWS * PITCH], b[ROWS * PITCH], tex[160 * 160];
    unsigned r = 12345;
    for (int i = 0; i < 160 * 160; ++i) tex[i] = PIXEL();
    for (classic = 0; classic < 2; ++classic) {
        open_page();
        const cf_style_t *c = &theme()->cf;
        /* A one-pixel reflection rounds to zero on a 1/16 px column. The body
           still contributes its full coverage without making any row opaque. */
        short solid[2] = { 0, 0 };
        unsigned tiny[ROWS] = { 0 }, coverage = 0;
        cfs.reflect = 1;
        cf_column(tiny, 1, solid, 0, tex, 16, 256, 0);
        cfs.reflect = c->reflect;
        for (int y = 0; y < ROWS; ++y) coverage += tiny[y] >> 24;
        assert(coverage == 16 && !solid[0] && !solid[1]);
        for (light = 0; light < 2; ++light)
            for (int n = 0; n < N; ++n) {
                int col = (int)(RND() % CF_VIEW_W), h = (int)(RND() % (3 * 40960)), bright = RND() & 1 ? 256 : (int)(RND() % 256) + 1;
                int inset = RND() % 3 ? 0 : (int)(RND() % 4000);
                const unsigned *t = tex + RND() % 160 * 160;
                short sa[2] = { 0, 0 }, sb[2];
                if (RND() % 3) {
                    int s0 = (int)(RND() % (c->view_h + 1)), s1 = (int)(RND() % (c->view_h + 1));
                    sa[0] = (short)(s0 < s1 ? s0 : s1), sa[1] = (short)(s0 < s1 ? s1 : s0);
                }
                sb[0] = sa[0], sb[1] = sa[1];
                if (h >= 16 && !sb[1] && (n & 1)) sb[0] = -1; /* an untouched column */
                for (int y = 0; y < ROWS; ++y) {
                    unsigned k = RND() % 4, p = PIXEL();
                    a[y * PITCH + col] = b[y * PITCH + col] = sb[0] < 0 || k == 0 ? 0 : k == 1 ? p | 0xff000000u : p;
                }
                ref_column(c, light ? scheme()->paper : 0, a, PITCH, sa, col, t, h, bright, inset);
                cf_column(b, PITCH, sb, col, t, h, bright, inset);
                assert(sa[0] == sb[0] && sa[1] == sb[1]);
                for (int y = 0; y < ROWS; ++y) assert(a[y * PITCH + col] == b[y * PITCH + col]);
            }
        close_page();
    }
    classic = 0, light = 0;
}

/* land_frame with every pixel worked out by itself: land_fuzz's reference, over the box land_frame gave. */
static int ref_row(int y, int top, int step, int ah) {
    int v = ((y + 128 - top) >> 4) * step >> 20;
    return v < 0 ? 0 : v < ah ? v : ah - 1;
}
static unsigned ref_mix(unsigned a, unsigned b, unsigned w) {
    if (!(a >> 24) || !(b >> 24)) return w < 128 ? a : b;
    unsigned c = 0xff000000u;
    for (int k = 0; k < 24; k += 8)
        c |= ((((a >> k) & 255) * (256 - w) + ((b >> k) & 255) * w) >> 8) << k;
    return c;
}
/* The front at x, y in 1/256 texels. The reflection takes the centre of a row. */
static unsigned ref_front(const unsigned *t, int x, int y) {
    int last = (ART_SIZE - 1) * 256;
    x = x < 128 ? 0 : x > last + 128 ? last : x - 128;
    y = y < 128 ? 0 : y > last + 128 ? last : y - 128;
    const unsigned *a = t + (y / 256) * ART_SIZE + x / 256, *b = y == last ? a : a + ART_SIZE;
    int next = x < last;
    return ref_mix(ref_mix(*a, a[next], x % 256), ref_mix(*b, b[next], x % 256), y % 256);
}
static void ref_land(unsigned *d, int pitch, int ms, const land_t *L, const int box[4], int opaque) {
    enum { FLIP_H = 294, FLIP_PART = 24, BACK_H = 285 }; /* coverflow.h's */
    float q[8], deg;
    land_quad(L->from, L->to, ms, L->len, L->travel, L->flat, q, &deg);
    float cs = cosf(deg * 3.14159265f / 180);
    int back = cs < 0, i = back ? 2 : 0, j = 2 - i, aw = back ? BACK_W : ART_SIZE, ah = back ? BACK_H : ART_SIZE;
    int ra = cs <= 0 || L->flat ? 0 : (int)fminf(SLANT_REFLECT_A * cs / .85150618f, SLANT_REFLECT_A); /* LAND_LEAN_COS */
    int x0 = (int)(q[i] * 256 + .5f), t0 = (int)(q[i + 1] * 256 + .5f), b0 = (int)(q[7 - i] * 256 + .5f);
    int x1 = (int)(q[j] * 256 + .5f), t1 = (int)(q[j + 1] * 256 + .5f), b1 = (int)(q[7 - j] * 256 + .5f), w = x1 - x0;
    unsigned fade = ms <= L->out_at ? 0 : ms >= L->out_at + L->out_ms ? 256 : (unsigned)(256 * (ms - L->out_at) / L->out_ms);
    const unsigned *t = back ? L->back : L->front;
    for (int y = 0; y < FLIP_H + L->top; ++y)
        for (int x = 0; x < CF_VIEW_W; ++x) {
            unsigned *o = d + y * pitch + x;
            int sy = y - L->top, in = x >= box[0] && x < box[0] + box[2] && y >= box[1] && y < box[1] + box[3];
            if (opaque) {
                *o = L->paper;
                if (L->shelf && sy >= 0 && sy < cfs.view_h && (x < CF_CX - FLIP_PART || x >= CF_CX + FLIP_PART))
                    *o = (ref_shade(L->shelf[sy * CF_VIEW_W + (x < CF_CX ? x + FLIP_PART : x - FLIP_PART)], 256 - fade) + ref_shade(L->paper, fade)) | 0xff000000u;
            } else if (in)
                *o = 0;
            int a = x << 8 > x0 ? x << 8 : x0, b = (x + 1) << 8 < x1 ? (x + 1) << 8 : x1, cx = b - a;
            if (!in || w < 16 || !t || cx <= 0) continue;
            int s = (((a + b) >> 1) - x0) * 4096 / w, y0 = t0 + ((t1 - t0) * s >> 12), y1 = b0 + ((b1 - b0) * s >> 12), h = y1 - y0;
            if (h < 256) continue;
            int u = (s * ((b1 - t1) >> 4) / (h >> 4)) * aw >> 4, col = u >> 8, step = (ah << 20) / (h >> 4);
            col = col < aw ? col : aw - 1;
            int cut = L->inset && !back ? h * L->inset[col] / (ART_SIZE * 256) : 0, a0 = y0 + cut, a1 = y1 - cut;
            int under = h * SLANT_REFLECT_PCT / 100, end = ra ? y1 + under : a1, p = y * 256;
            int f0 = p > a0 ? p : a0, f1 = p + 256 < a1 ? p + 256 : a1, r0 = p > y1 ? p : y1, r1 = p + 256 < end ? p + 256 : end;
            unsigned fc = 0, rc = 0, wf = 0, wr = 0;
            if (f1 > f0) {
                fc = back ? t[ref_row(p, y0, step, ah) * aw + col] : ref_front(t, u, ((p + 128 - y0) >> 4) * step >> 12);
                wf = fc >> 24 ? (unsigned)((f1 - f0) * cx >> 8) : 0;
            }
            if (r1 > r0) {
                rc = ref_front(t, u, (ah - 1 - ref_row(p, y1, step, ah)) * 256 + 128);
                wr = (unsigned)(((r1 - r0) * (ra * (under - ((r0 + r1) >> 1) + y1) / under) >> 8) * cx >> 8);
            }
            if (opaque)
                *o = (ref_shade(*o, 256 - wf - wr) + ref_shade(fc, wf) + ref_shade(rc, wr)) | 0xff000000u;
            else if (wf + wr) {
                unsigned r = wr * 256 / (wf + wr), c = !wr ? fc : !wf ? rc : ref_shade(fc, 256 - r) + ref_shade(rc, r);
                *o = (c & 0xffffffu) | (wf + wr > 255 ? 255 : wf + wr) << 24;
            }
        }
}
/* land_frame byte for byte its reference, over random landings: the panel and the art any size, on the
   screen or off it; any ms, half the time a phase's first or last; either page height; Left's or Centred's;
   the shelf, the back and the corners there or not; texels of any alpha, or a cover's clear bars; fades of
   no length. The whole buffer is compared, so nothing round the frame is written either. */
static void land_fuzz(void) {
    enum { WIDE = CF_VIEW_W + 8, ROWS = 320, PAD = 2, SIZE = WIDE * (ROWS + 2 * PAD), N = 12000 };
    enum { WHOLE, FACE, FADING, BACK, FRONT, EDGE_ON, SIDE_CUT, END_CUT, KINDS };
    static unsigned a[SIZE], b[SIZE], shelf[CF_VIEW_W * 294], back[BACK_W * 285], front[ART_SIZE * ART_SIZE];
    static unsigned short inset[ART_SIZE];
    static const int panel[4] = { 40, 9, 294, 285 };
    unsigned r = 4242;
    int seen[KINDS] = { 0 };
#define IN(lo, hi) ((lo) + (int)(RND() % (unsigned)((hi) - (lo) + 1)))
    classic = 1;
    open_page();
    for (int n = 0; n < N; ++n) {
        if (n % 50 == 0) { /* the textures: opaque, any alpha, clear bars */
            int kind = n / 50 % 3, bar = IN(1, 79), radius = IN(1, 40);
            unsigned solid = kind == 1 ? 0 : 0xff000000u;
            for (int i = 0; i < CF_VIEW_W * 294; ++i) shelf[i] = PIXEL();
            for (int i = 0; i < BACK_W * 285; ++i) back[i] = PIXEL() | solid;
            for (int i = 0; i < ART_SIZE * ART_SIZE; ++i) {
                int y = i / ART_SIZE, clear = kind == 1 ? RND() & 1 : kind == 2 && (y < bar || y >= ART_SIZE - bar);
                front[i] = clear ? RND() & 0xffffffu : PIXEL() | solid;
            }
            for (int k = 0; k < ART_SIZE; ++k) {
                int e = k < ART_SIZE / 2 ? k : ART_SIZE - 1 - k;
                inset[k] = (unsigned short)(e < radius ? (radius - e) * 256 : 0);
            }
        }
        int top = RND() & 1 ? 26 : 0, rows = 294 + top, len = IN(1, 900), out_at = IN(0, len), np_at = IN(0, len);
        land_t L = { .from = { IN(-320, 400), IN(-300, 320), IN(1, 330), IN(1, 330) }, .to = { IN(-60, 360), IN(-60, 310), IN(1, 320) },
                     .len = len, .travel = IN(1, 100), .out_at = out_at, .out_ms = RND() % 4 ? IN(0, len - out_at) : 0, .np_at = np_at,
                     .np_ms = RND() % 4 ? IN(0, len - np_at) : 0, .shelf = RND() % 8 ? shelf : 0, .back = RND() % 8 ? back : 0, .front = front,
                     .paper = RND() | 0xff000000u, .top = top, .flat = RND() & 1, .inset = RND() & 1 ? inset : 0 };
        if (RND() & 1) memcpy(L.from, panel, sizeof panel), L.from[1] += top; /* as Cover Flow's */
        const int marks[] = { 0, 1, out_at, out_at + 1, out_at + L.out_ms - 1, out_at + L.out_ms, np_at - 1, np_at, np_at + L.np_ms, len };
        int ms = RND() & 1 ? marks[RND() % 10] : IN(0, len), last = L.flat ? len : len - 1; /* Left's len is slant_render's */
        ms = ms < 0 ? 0 : ms > last ? last : ms;
        float q[8], deg;
        if (n % 8 == 0) /* edge on, the back giving way to the front */
            for (ms = 0; ms < last && (land_quad(L.from, L.to, ms, len, L.travel, L.flat, q, &deg), deg < 269.5f);) ++ms;
        int pitch = RND() & 1 ? CF_VIEW_W : WIDE, box[4], veil;
        for (int i = 0; i < SIZE; ++i) a[i] = b[i] = PIXEL();
        int got = land_frame(b + PAD * pitch, pitch, ms, &L, box, &veil);
        ref_land(a + PAD * pitch, pitch, ms, &L, box, got == 1);
        for (int i = 0; i < SIZE; ++i)
            if (a[i] != b[i]) {
                fprintf(stderr, "land_fuzz %d, ms %d of %d: %d, %d is %08x, not %08x\n", n, ms, len, i % pitch, i / pitch - PAD, b[i], a[i]);
                abort();
            }
        land_quad(L.from, L.to, ms, len, L.travel, L.flat, q, &deg);
        float lo = fminf(q[0], q[2]), hi = fmaxf(q[0], q[2]), high = fminf(q[1], q[3]), low = fmaxf(q[5], q[7]);
        ++seen[got == 1 ? WHOLE : FACE], ++seen[deg < 270 ? BACK : FRONT];
        seen[FADING] += got == 1 && L.shelf && ms > out_at && ms < out_at + L.out_ms, seen[EDGE_ON] += hi - lo < 1;
        seen[SIDE_CUT] += (lo < 0 && hi > 0) || (lo < CF_VIEW_W && hi > CF_VIEW_W), seen[END_CUT] += (high < 0 && low > 0) || (high < rows && low > rows);
    }
    close_page();
    classic = 0;
    for (int k = 0; k < KINDS; ++k) assert(seen[k] >= 100); /* no kind of frame has dropped out of the draw */
#undef IN
#undef RND
#undef PIXEL
}
#undef ART_SIZE

/* Covers through cf_decode, square, letterboxed and on a grey bar, drawn as the screen gets them
   (the renderers' own bytes, nothing swapped here): the shelf dark, on the grey paper and on a
   coloured one, and the flip's front; hashed, the same bytes whatever order a texture holds. */
int cf_decode(const char *, unsigned *, int, unsigned);
static void screen_bytes(void) {
    static unsigned tex[3][160 * 160], shelf[294 * CF_VIEW_W], f[294 * 375], back[285 * 294];
    char url[600];
    int was[4] = { loads, unloads, reads, next_pixels }; /* the page tests after count their own */
    mkdir(PEQ_ROOT "/screen", 0755);
    for (int i = 0; i < 3; ++i) {
        snprintf(url, sizeof url, "file://" PEQ_ROOT "/screen/%c.jpg", 'a' + i);
        FILE *fp = fopen(url + 7, "w");
        fputs("jpg", fp);
        fclose(fp);
        art_h = i == 1 ? 100 : 160;
        assert(cf_decode(url, tex[i], 1, i == 2 ? 0x30 : 0));
    }
    art_h = 160;
    for (int i = 0; i < 285 * 294; ++i) back[i] = 0xff000000u | (unsigned)(i * 2654435761u >> 8 & 0xffffff);
    const unsigned *ring[7] = { tex[0], tex[1], tex[2], tex[0], tex[1], tex[2], tex[0] };
    unsigned hash = 2166136261u;
    for (int k = 0; k < 3; ++k) {
        light = k > 0, card_page = k == 2 ? 0x101820 : 0;
        for (int frac = -ONE / 2; frac < ONE / 2; frac += ONE / 5) {
            bgra_render(shelf, CF_VIEW_W, frac, ring);
            for (int i = 0; i < 294 * CF_VIEW_W; ++i) hash = (hash ^ shelf[i]) * 16777619u;
        }
        for (int e = 0; e <= ONE; e += ONE / 4) {
            bgra_flip(f, 375, e, (const unsigned *[3]){ shelf, tex[k], back });
            for (int i = 0; i < 294 * 375; ++i) hash = (hash ^ f[i]) * 16777619u;
        }
    }
    light = 0, card_page = 0;
    loads = was[0], unloads = was[1], reads = was[2], next_pixels = was[3];
    assert(hash == 0xb80e4d29u);
}

static void depth(void) {
    renderer();
    pinned();
    bgra_frames();
    screen_bytes();
    paper_fuzz();
    column_fuzz();
    land_fuzz();
    /* On the page: the slide_menu spans the frame, one album per CF_STRIDE px, with empty children
       under the drawn covers; the captions sit under the covers, over the reflections' tail. */
    frame_fail = 0;
    open_page();
    widget *s = slide();
    char *raw = s->raw;
    int *geo = (int *)raw;
    assert(frames == 1 && geo[0] == 0 && geo[1] == 0 && geo[2] == CF_VIEW_W && geo[3] == CF_VIEW_H);
    assert(s == &w[insensitive]); /* the covers' view takes the touch, never stock's slide_menu */
    assert(slide_menu_item_width(s) + *(int *)(raw + SLIDE_SPACER) == CF_STRIDE);
    for (int i = 0; i < s->nkids; ++i) assert(!w[s->kids[i]].image[0]);
    widget *covers_view = &w[s->parent];
    int labels = 0;
    for (int i = 0; i < covers_view->nkids; ++i) {
        widget *l = &w[covers_view->kids[i]];
        if (strcmp(l->type, "hscroll_label")) continue;
        int *g = (int *)l->raw;
        assert(g[0] == CF_EDGE && g[2] == 375 - 2 * CF_EDGE && g[1] == CF_TEXT_Y + labels * CF_NAME_H && g[1] >= CF_TOP + 160);
        ++labels;
    }
    assert(labels == 2);
    /* Paint: the seven covers around the position decoded (each load released at once; albums 2
       and 3, Embedded and None, have only the empty marker and show the placeholder), one render,
       drawn 1:1 at the slide_menu's origin. A repaint in place only draws again. */
    int canvas[16] = { 0 };
    *(int *)(raw + SLIDE_INDEX) = 3; *(int *)(raw + SLIDE_OFFSET) = 0;
    loads = unloads = 0;
    coverflow_paint(s, canvas);
    assert(draws == 1 && locks == 1 && drawn[0] == 0 && drawn[1] == 0 && drawn[2] == CF_VIEW_W && drawn[3] == CF_VIEW_H);
    assert(loads == 5 && unloads == 5 && reads == 5);
    coverflow_paint(s, canvas);
    coverflow_paint(covers_view, canvas); /* other widgets: nothing */
    assert(draws == 2 && locks == 1 && loads == 5);
    capture("rest");
    /* Turning a quarter, a half and three quarters towards the next album draws from the live
       offset without loading; crossing into the next album loads just the one entering reach. */
    static const char *turns[] = { "quarter", "half", "three-quarter" };
    for (int q = 1; q < 4; ++q) {
        *(int *)(raw + SLIDE_OFFSET) = -CF_STRIDE * q / 4;
        coverflow_paint(s, canvas);
        assert(locks == 1 + q && loads == 5 + (q >= 2)); /* past half, album 7 comes into reach */
        capture(turns[q - 1]);
    }
    *(int *)(raw + SLIDE_OFFSET) = 0; *(int *)(raw + SLIDE_INDEX) = 4;
    coverflow_paint(s, canvas);
    assert(loads == 6 && unloads == 6);
    /* The wheel's centre press clicks the centre child, which opens its tracks. */
    *(int *)(raw + SLIDE_INDEX) = 6;
    int (*waiting)(const void *) = timer_fn;
    w[s->kids[6]].click(w[s->kids[6]].ctx, 0);
    assert(timer_fn != waiting);
    run();
    assert(!strcmp(title(), names[6]) && !covers_view->visible && last_album(6)); /* kept for a reboot */
    assert(covers_view->numb); /* stock hit-tests hidden widgets: the list below takes the touch */
    key(KEY_RETURN); /* back to the same album, still drawn */
    assert(covers_view->visible && !covers_view->numb && *(int *)(raw + SLIDE_INDEX) == 6);
    coverflow_paint(s, canvas);
    touches(s, covers_view);
    /* Auto Light Mode refreshes a stationary frame and its composited placeholder in RAM. */
    *(int *)(raw + SLIDE_INDEX) = 3;
    theme_placeholder = 1;
    for (int mode = 1; mode >= 0; --mode) {
        light = mode;
        int before = locks;
        coverflow_paint(s, canvas);
        unsigned paper = 0xff000000u | (mode ? LIGHT_PAPER * 0x010101u : 0);
        assert(shown[0] == paper && shown[(CF_TOP + 80) * CF_VIEW_W + CF_CX] == paper);
        assert(locks == before + 1 && frames == 1);
        before = locks;
        int decoded = loads;
        coverflow_paint(s, canvas);
        assert(locks == before && loads == decoded); /* no work on the next unchanged paint */
    }
    theme_placeholder = 0;
    /* Refresh and close release the frame and every texture. */
    close_page();
    assert(frames == 0 && loads == unloads);
    {   /* Reopened, the covers centre the queue's song's album (#350), not the one last centred; no
           queue, a song with no album tag (a folder play's) or one whose album the list lacks (a
           same-named album in another folder) leaves the last one. A compilation's track, with an artist of its own, still finds its album. */
        void *pos = mmap((void *)(MCL_POS & ~4095), 4096, PROT_READ | PROT_WRITE,
                         MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
        assert(pos != MAP_FAILED);
        deque playing = {0};
        char untagged[sizeof records[0]] = {0}, elsewhere[sizeof records[0]], guest[sizeof records[0]];
        memcpy(elsewhere, records[1], sizeof elsewhere);
        *(char **)(elsewhere + REC_PATH) = "/mnt/mmc/audiobooks/Folder/01.m4b";
        memcpy(guest, records[2], sizeof guest);
        *(char **)(guest + REC_ARTIST) = "A guest";
        int at[5];
        void *songs[5] = { 0, untagged, elsewhere, guest, records[1] };
        for (int k = 0; k < 5; ++k) {
            playing.n = 1; playing.at[0] = songs[k];
            shim_queue = songs[k] ? &playing : 0;
            open_page();
            at[k] = *(int *)(slide()->raw + SLIDE_INDEX);
            close_page();
        }
        assert(at[0] == 6 && at[1] == 6 && at[2] == 6 && at[3] == 2 && at[4] == 1);
        /* A scoped page (an artist's albums) opens where it does with nothing queued, whichever of
           its albums plays. */
        for (int k = 0; k < 2; ++k) {
            deque *theirs = _create_deque(0);
            theirs->at[theirs->n++] = records[6], theirs->at[theirs->n++] = records[8];
            playing.at[0] = records[8];
            shim_queue = k ? &playing : 0;
            page = &w[nw + 1];
            assert(coverflow_artist(theirs, 0, 0, 0));
            run();
            at[k] = *(int *)(slide()->raw + SLIDE_INDEX);
            close_page();
        }
        assert(at[0] == 0 && at[1] == 0); /* B; Tight, the one playing, is 1 */
        shim_queue = 0;
        munmap(pos, 4096);
    }
    /* Small libraries: two albums wrap round the ring (no Sort or Refresh card: Display settings' rows
       now), each album decoded once however often it repeats; missing art shows the placeholder. */
    int keep = albums;
    albums = 2; rescan();
    open_page();
    s = slide(); raw = s->raw;
    loads = unloads = 0;
    coverflow_paint(s, canvas);
    assert(s->nkids == 2 && loads <= 2 && loads == unloads);
    render(0, (const unsigned *const[7]){ 0 }); /* nothing to draw: all black */
    for (int i = 0; i < CF_VIEW_W; ++i) assert(px(i, CF_TOP + 80) == 0xff000000u);
    close_page();
    albums = 1; rescan();
    open_page(); s = slide();
    coverflow_paint(s, canvas);
    assert(s->nkids == 1);
    capture("one-album");
    close_page();
    albums = keep; rescan();
    /* Allocation failure: the flat covers, as before. */
    tex_fail = 1;
    open_page(); s = slide();
    int flat_images = 0;
    for (int i = 0; i < s->nkids; ++i) flat_images += !strncmp(w[s->kids[i]].image, "file://", 7);
    assert(frames == 0 && ((int *)s->raw)[1] == 24 && ((int *)s->raw)[3] == 160 && flat_images > 0);
    for (int i = 0; i < s->nkids; ++i) assert(w[s->kids[i]].image[0]); /* art or the placeholder, as before */
    int before = draws;
    coverflow_paint(s, canvas);
    assert(draws == before);
    close_page();
    assert(loads == unloads);
    tex_fail = 0;
}

