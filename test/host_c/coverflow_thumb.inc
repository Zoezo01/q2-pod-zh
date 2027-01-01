/* ---- The thumb: the follower's numbers, as tuned. ---- */
volatile int wheel_raw, wheel_travel, wheel_held;
static int test_wheel_pct = 50;
int wheel_pct(void) { return test_wheel_pct; }
int coverflow_wheel_live(void), coverflow_wheel_poll(int usable, int gated), coverflow_wheel_on(void *);
void coverflow_wheel_land(void), cf_thumb(float *out), cf_thumb_lead(float lead);
enum { T_POS, T_VEL, T_GOAL, T_LEAD, T_RATE, T_ON, T_JUMP, T_LEAN, T_FOLD, T_ENTER, T_FOLD_OFF, T_FOLD_VEL, T_ARCH };
static float th[13];
static int th_pass(int travel, int ms) {
    clock_ms += ms;
    wheel_travel += travel;
    int r = coverflow_wheel_poll(1, 0);
    cf_thumb(th);
    return r;
}
static float spin_carry; /* Passes of one gesture share the fraction of a wheel count. */
/* The wheel turned at ticks a second going forward (x falls), 17 ms a pass. */
static void th_spin(float ticks, int ms) {
    for (int t = 0; t < ms; t += 17) {
        spin_carry += ticks * 200 / 36 * 17 / 1000;
        int u = (int)spin_carry;
        spin_carry -= u;
        th_pass(-u, 17);
    }
}
static void th_down(void) { spin_carry = 0; wheel_held = 1; th_pass(0, 50); th_pass(0, 50); }
static void leave_page(void) { close_page(); top_window = 0; th_pass(0, 17); }
static void th_rest(void) {
    wheel_held = 0;
    for (int i = 0; i < 400 && (i < 8 || th[T_ON]); ++i) th_pass(0, 17);
    assert(!th[T_ON]);
}
/* One cover alone in the frame, a albums from frac 0's centre, at a lead. */
int cf_frame_window(int frac);
static void row_alone(unsigned *f, float lead, int a, const unsigned *art) {
    const unsigned *one[15] = { 0 };
    cf_thumb_lead(lead);
    int sh = cf_frame_window(0); /* the ring goes round the covers the row shows */
    assert(abs(a - sh) <= 7);
    one[a - sh + 7] = art;
    coverflow_render(f, PITCH, 0, one + 4);
}
static int col_top(const unsigned *f, int x) {
    for (int y = 0; y < CF_VIEW_H; ++y)
        if (slot_of(f[y * PITCH + x]) >= 0) return y;
    return -1;
}
static void thumb_wheel(void) {
    const unsigned *wide[15], **ring = wide + 4;
    static unsigned f[300 * PITCH], g2[300 * PITCH], tex[15][160 * 160];
    open_classic();
    widget *s = slide(), *covers_view = &w[s->parent];
    char *raw = s->raw;
    int n = s->nkids, canvas[16] = { 0 }, H = shim_themes[1].cf.view_h;
    int *index = (int *)(raw + SLIDE_INDEX), *offset = (int *)(raw + SLIDE_OFFSET);
    top_window = page;
    #define CAPTION(a) (!strcmp(album_caption(covers_view), names[((a) % n + n) % n]))
    for (int i = 0; i < 15; ++i) {
        wide[i] = tex[i];
        for (int k = 0; k < 160 * 160; ++k) tex[i][k] = colours[i % 7];
    }
    assert(coverflow_wheel_live());
    th_pass(0, 17);
    assert(wheel_raw == 2 && !wheel_travel);

    /* The facing point's lead at steady speeds; none at all while slow. */
    static const struct { int rate; float lead; } steady[] = { { 30, 0 }, { 50, 0 }, { 70, 1.7f }, { 90, 3 }, { 110, 4.8f }, { 130, 5.1f } };
    for (unsigned i = 0; i < sizeof steady / sizeof *steady; ++i) {
        th_down();
        th_spin((float)steady[i].rate, 3000);
        assert(fabsf(th[T_LEAD] - steady[i].lead) < .4f);
        th_rest();
    }

    /* Wheel Sensitivity scales the travel: 100% goes twice as far as 50%. */
    test_wheel_pct = 100;
    th_down();
    for (int i = 0; i < 36; ++i) th_pass(-1, 17); /* slow: a burst would meet the cap */
    assert(fabsf(th[T_GOAL] - 2 * 35 * 36 / 200.f / 13) < .01f);
    test_wheel_pct = 50;
    th_rest();

    /* Slow: about 72 units an album, and a cover part-way stays while the thumb does, frames or none,
       its shake inside the dead band moving nothing. The hold's timeout lands it, Return's way or not. */
    th_down();
    int from = *index, before;
    for (int i = 0; i < 18; ++i) th_pass(-2, 100);
    th_pass(0, 200);
    float held = th[T_POS];
    assert(th[T_ON] && held > .35f && held < .65f && *offset == -(int)floorf(held * 110 + .5f));
    assert(fabsf(th[T_GOAL] - 35 * 36 / 200.f / 13) < .01f && th[T_LEAD] == 0); /* the dead band keeps a unit */
    th_pass(1, 17); th_pass(-1, 17); th_pass(1, 17); th_pass(0, 17);
    for (int i = 0; i < 4 * 60; ++i) th_pass(0, 17);
    assert(fabsf(th[T_POS] - held) < .001f && th[T_ON] && *index == from);
    for (int i = 0; i < 80; ++i) th_pass(0, 17);
    assert(!th[T_ON] && *index == (from + 0) % n + (held >= .5f) && !*offset);
    wheel_held = 0;

    /* One album's worth, slowly, lands on it. */
    th_down();
    from = *index;
    for (int i = 0; i < 37; ++i) th_pass(-2, 60);
    th_rest();
    assert(*index == (from + 1) % n && !*offset && CAPTION(from + 1));

    /* A stop from speed: the caption already names where it lands, and speed only falls, from the
       thumb's last frame to rest; with the thumb still down. */
    th_down();
    from = *index;
    th_spin(110, 2000);
    char last[64];
    #define KEEP(buf) snprintf(buf, sizeof buf, "%s", album_caption(covers_view))
    KEEP(last);
    float was = fabsf(th[T_VEL]);
    assert(th[T_LEAD] > 3);
    before = *index;
    for (int i = 0; i < 200 && th[T_ON]; ++i) {
        th_pass(0, 17);
        assert(fabsf(th[T_VEL]) <= was + .0005f);
        was = fabsf(th[T_VEL]);
        assert(!strcmp(album_caption(covers_view), last));
        /* once the wheel's stopped, the facing point never passes the album the covers land on */
        float left = th[T_GOAL] - th[T_POS];
        assert(i * 17 <= 60 || th[T_LEAD] * left <= 0 || fabsf(th[T_LEAD]) <= fabsf(left) + 1e-5f);
    }
    assert(!th[T_ON] && th[T_LEAD] == 0 && !strcmp(album_caption(covers_view), last) && *index != before);
    assert(CAPTION(*index));
    wheel_held = 0;
    th_rest();

    /* From slow to full speed and back: nothing snaps, in the facing point or the shift. */
    th_down();
    float top = 0;
    for (int r = 20; r <= 130; r += 2) {
        for (int k = 0; k < 6; ++k) {
            float l0 = th[T_LEAD];
            th_spin((float)r, 17);
            assert(fabsf(th[T_LEAD] - l0) < .12f);
            top = th[T_LEAD] > top ? th[T_LEAD] : top;
        }
    }
    assert(top > 4.5f);
    for (int r = 130; r >= 20; r -= 2)
        for (int k = 0; k < 6; ++k) {
            float l0 = th[T_LEAD];
            th_spin((float)r, 17);
            assert(fabsf(th[T_LEAD] - l0) < .15f);
        }
    th_rest();

    /* Elapsed time, not a frame's step: the same spin at 25 ms a pass comes out alike. */
    th_down();
    for (int t = 0; t < 2000; t += 25) th_pass(-14, 25); /* 100 ticks/s, near enough */
    float slower = th[T_LEAD];
    th_rest();
    th_down();
    th_spin(100, 2000);
    assert(fabsf(th[T_LEAD] - slower) < .4f);

    /* Turning back drops what's queued: the goal within half an album of the covers, the rate 0. */
    assert(th[T_GOAL] - th[T_POS] > 1);
    th_pass(+6, 17);
    assert(fabsf(th[T_GOAL] - th[T_POS]) < .55f && th[T_RATE] < 60);
    float rate = th[T_RATE];
    th_pass(+6, 17);
    assert(th[T_RATE] < rate + 60);
    th_rest();

    /* A contact under 40 ms is nothing (a press only anchors, so its travel here is what a stray
       frame could add); a real one's first frames count once it is real. */
    wheel_held = 0;
    th_pass(0, 100);
    int rest_index = *index;
    wheel_held = 1; th_pass(-30, 20);
    wheel_held = 0; th_pass(0, 20);
    th_pass(-30, 20); th_pass(0, 100);
    assert(!th[T_ON] && *index == rest_index && !*offset);
    wheel_held = 1; th_pass(-30, 20); assert(!th[T_ON]);
    th_pass(0, 40); assert(th[T_ON] && th[T_GOAL] > .3f);
    /* A lift that short while moving doesn't settle; a longer one does. */
    th_spin(80, 400);
    float g0 = th[T_GOAL];
    wheel_held = 0; th_pass(0, 17); th_pass(0, 17);
    assert(th[T_GOAL] == g0);
    wheel_held = 1; th_pass(0, 17); th_pass(-6, 17);
    assert(th[T_GOAL] > g0);
    wheel_held = 0; th_pass(0, 17); th_pass(0, 17); th_pass(0, 17); th_pass(0, 17);
    assert(th[T_GOAL] == floorf(th[T_GOAL]));
    th_rest();

    /* Gated travel moves nothing, and is gone. */
    th_down();
    wheel_travel = -300; clock_ms += 17;
    assert(!coverflow_wheel_poll(1, 1) && !wheel_travel);
    cf_thumb(th);
    assert(!th[T_ON]);
    /* A turn answers that it moved, turned and, once an album, clicked. */
    int clicks = 0, turned = 0, moved = 0;
    for (int i = 0; i < 37 * 4; ++i) {
        int r = th_pass(-2, 60);
        clicks += !!(r & 4), turned += !!(r & 2), moved += !!(r & 1);
    }
    assert(clicks == 4 && turned >= 37 * 4 - 2 && moved >= turned);
    th_rest();

    /* A tick queued as the wheel went raw goes nowhere while the thumb holds the covers. */
    assert(!coverflow_wheel_on(s));
    th_down(); th_pass(-30, 17);
    assert(coverflow_wheel_on(s));
    th_rest();

    /* Centre: at once, on the album the caption names. */
    th_down();
    th_spin(110, 1500);
    char shown_album[64];
    KEEP(shown_album);
    coverflow_wheel_land();
    cf_thumb(th);
    assert(!th[T_ON] && !*offset && !strcmp(album_caption(covers_view), shown_album) && CAPTION(*index));
    th_rest();

    /* A touch during a spin settles first: no drag, no tap, the row runs down to the album named.
       At rest again a tap hits what's drawn. */
    th_down();
    th_spin(110, 1500);
    KEEP(shown_album);
    int g = glides, side = CF_CX + 121 - 3, mid = shim_themes[1].cf.top + 106;
    pressed = 1;
    touch_at(EVT_POINTER_DOWN, 200, mid, 0);
    touch_at(EVT_POINTER_MOVE_BEFORE, 280, mid, 20);
    th_pass(0, 17);
    assert(!wheel_raw && th[T_ON]);
    wheel_held = 0;
    float o0 = (float)*offset;
    for (int i = 0; i < 200 && th[T_ON]; ++i) th_pass(0, 17);
    assert(!th[T_ON] && (float)*offset != o0 && !*offset && !strcmp(album_caption(covers_view), shown_album));
    touch_at(EVT_POINTER_UP_BEFORE, 280, mid, 2000);
    assert(glides == g && !timer_fn);
    pressed = 0;
    th_pass(0, 17);
    assert(wheel_raw == 2);
    from = *index;
    for (int j = 0; j <= 3; ++j) assert(coverflow_hit(0, CF_CX + (j ? 121 + 33 * (j - 1) - 3 : 0), mid) == j);
    int still[16] = { 0 };
    coverflow_paint(s, still);
    assert(coverflow_hit(0, 374, mid) == 99); /* the fourth's sliver, only drawn moving: no tap at rest */
    touch_at(EVT_POINTER_DOWN, side, mid, 3000); touch_at(EVT_POINTER_UP_BEFORE, side, mid, 3080);
    assert(glides == g + 1 && glide_goal == -shim_themes[1].cf.stride);
    glide_end(s);
    /* A touch's glide still running when the thumb turns: the covers take over from where it is
       and go on to its goal. */
    *(void **)(raw + SLIDE_ANIMATOR) = 0;
    th_pass(0, 17);
    static int fake_anim[64];
    fake_anim[ANIM_X_TO / 4] = -2 * shim_themes[1].cf.stride;
    *(void **)(raw + SLIDE_ANIMATOR) = fake_anim;
    *offset = -20;
    int gone = animators_gone;
    th_down(); th_pass(-6, 17);
    assert(animators_gone == gone + 1 && !*(void **)(raw + SLIDE_ANIMATOR) && th[T_GOAL] > 2 && th[T_POS] < .5f);
    wheel_held = 0;
    th_rest();
    /* A glide going back, the thumb turning back to take it over: it goes on past the glide's goal,
       the turn that glide's way, so nothing queued is dropped. */
    fake_anim[ANIM_X_TO / 4] = 2 * shim_themes[1].cf.stride;
    *(void **)(raw + SLIDE_ANIMATOR) = fake_anim;
    *offset = 20;
    th_down(); th_pass(6, 17);
    assert(!*(void **)(raw + SLIDE_ANIMATOR) && th[T_GOAL] < -2);
    wheel_held = 0;
    th_rest();

    /* Leaving: another window, a dialog, a window animating, the screen dark or locked (not usable),
       the finger down, each lands the covers and gives the wheel back, dropping travel. */
    for (int exit_kind = 0; exit_kind < 4; ++exit_kind) {
        th_down();
        th_spin(80, 300);
        assert(wheel_raw == 2);
        KEEP(shown_album);
        int use = 1;
        if (exit_kind == 0) top_window = &w[1];
        if (exit_kind == 1) animating = 1;
        if (exit_kind == 2) use = 0;
        if (exit_kind == 3) pressed = 1;
        wheel_travel = -40;
        clock_ms += 17;
        coverflow_wheel_poll(use, 0);
        cf_thumb(th);
        assert(!wheel_raw && !wheel_travel);
        if (exit_kind != 3) assert(!th[T_ON] && !*offset);
        wheel_held = 0;
        top_window = page, animating = 0;
        for (int i = 0; i < 200 && th[T_ON]; ++i) th_pass(0, 17);
        pressed = 0;
        assert(!strcmp(album_caption(covers_view), shown_album));
        th_pass(0, 17);
        assert(wheel_raw == 2);
    }
    /* Left with the wheel already handed to the lyrics: it stays theirs, till the page is back. */
    wheel_raw = 1, top_window = &w[1];
    th_pass(0, 17);
    assert(wheel_raw == 1);
    top_window = page;
    th_pass(0, 17);
    assert(wheel_raw == 2);

    /* The row. At rest and on the path with no lead the frame is the shelf's, byte for byte; a tiny
       lead draws the same covers; a full lead shows more of them, narrower, all in the frame. */
    /* ring round the window's middle, as the page has it: the colours go round */
    #define R(buf, fr) do { int sh_ = cf_frame_window(fr); for (int i_ = 0; i_ < 15; ++i_) { wide[i_] = tex[((i_ + sh_) % 7 + 7) % 7]; } \
                            for (unsigned i_ = 0; i_ < sizeof(buf) / 4; ++i_) { buf[i_] = 0x12345678u; } coverflow_render(buf, PITCH, fr, ring); } while (0)
    for (int frac = -ONE / 2; frac < ONE / 2; frac += ONE / 8) {
        cf_thumb_lead(0);
        R(f, frac);
        cf_thumb_lead(-1);
        R(g2, frac);
        assert(!memcmp(f, g2, sizeof f));
        cf_thumb_lead(1e-4f);
        R(g2, frac);
        int differ = 0;
        for (int y = 0; y < H; ++y)
            for (int x = 0; x < CF_VIEW_W; ++x) differ += abs(ch(f[y * PITCH + x], 1) - ch(g2[y * PITCH + x], 1)) > 40;
        
        assert(differ < H * 8); /* a cover's edge, a row of a px at most, either side */
    }
    /* One mapping of the art across a cover, at rest and in the row: with each texel's column in its
       low byte and its cover in the next, a tiny lead puts the same texel in each column, give or take
       one or two. Alone, cover 1's near half is about 1.22 times as wide as its far half (art_persp),
       where the plane's own would be 2.76; mid-step frames pinned (still ones: rest_pinned). */
    {
        static unsigned idx[15][160 * 160];
        const unsigned *iring[15], *one[15] = { 0 };
        for (int i = 0; i < 15; ++i) {
            iring[i] = idx[i];
            for (int k = 0; k < 160 * 160; ++k) idx[i][k] = 0xff000000u | (unsigned)(i + 1) << 8 | (unsigned)(k / 160); /* its column */
        }
        int hz = shim_themes[1].cf.top + 160 * shim_themes[1].cf.horizon / 100, same = 0, near = 0, far = 0;
        cf_thumb_lead(0);
        coverflow_render(f, PITCH, 0, iring + 4);
        cf_thumb_lead(1e-4f);
        for (int i = 0, sh = cf_frame_window(0); i < 15; ++i) iring[i] = idx[(i + sh + 15) % 15]; /* round its window */
        coverflow_render(g2, PITCH, 0, iring + 4);
        for (int i = 0; i < 15; ++i) iring[i] = idx[i];
        for (int x = 0; x < CF_VIEW_W; ++x) {
            unsigned a = f[hz * PITCH + x], b = g2[hz * PITCH + x];
            if ((a >> 8 & 255) != (b >> 8 & 255) || !(a >> 8 & 255)) continue; /* another cover, by an edge */
            ++same;
            assert(abs((int)(a & 255) - (int)(b & 255)) <= 2);
        }
        assert(same > CF_VIEW_W * 9 / 10);
        one[8] = idx[8];
        cf_thumb_lead(0);
        coverflow_render(f, PITCH, 0, one + 4);
        for (int x = 0; x < CF_VIEW_W; ++x)
            if ((f[hz * PITCH + x] >> 8 & 255) == 9) ++*((f[hz * PITCH + x] & 255) < 80 ? &far : &near);
        assert(far && fabsf((float)near / (float)far - 1.22f) <= .1f);
        unsigned hash = 2166136261u;
        for (int frac = -ONE / 2; frac < ONE / 2; frac += ONE / 5) {
            R(f, frac);
            for (unsigned i = 0; i < sizeof f / 4; ++i) hash = (hash ^ f[i]) * 16777619u;
        }
        assert(hash == 0x40597fadu);
    }
    int spans = 0, prev = -1, rows = shim_themes[1].cf.top + 90;
    cf_thumb_lead(5);
    R(f, 0);
    for (int y = 0; y < 300; ++y)
        for (int x = 0; x < PITCH; ++x) assert((y < H && x < CF_VIEW_W) == (f[y * PITCH + x] != 0x12345678u));
    for (int x = 0; x < CF_VIEW_W; ++x) {
        int j = slot_of(f[rows * PITCH + x]);
        spans += j >= 0 && j != prev;
        prev = j >= 0 ? j : prev;
    }
    
    assert(spans >= 9);
    /* The row's numbers, on one cover at a time so nothing hides its edges. Below the row a cover's
       edges are its pose's, lead * row_shift px on: linear in the lead. */
    const cf_style_t *cs = &shim_themes[1].cf;
    int fr, to;
    #define SPAN() do { fr = to = -1; for (int x = 0; x < CF_VIEW_W; ++x) if (slot_of(f[rows * PITCH + x]) >= 0) to = x, fr = fr < 0 ? x : fr; } while (0)
    #define SMOOTH(v) ((v) >= 1 ? 1.f : (v) * (v) * (3 - 2 * (v)))
    static const float below[] = { .1f, .25f, .4f, .8f };
    for (unsigned i = 0; i < sizeof below / sizeof *below; ++i) {
        float shift = below[i] * cs->row_shift;
        int t = (int)(below[i] * ONE);
        row_alone(f, below[i], 0, tex[7]);
        SPAN();
        assert(fabsf((float)(fr - CF_CX) - (shift - cf_path_x(t, 1280) / 16.f)) <= 2);
        assert(fabsf((float)(to - CF_CX) - (shift - cf_path_x(t, -1280) / 16.f)) <= 2);
    }
    /* The facing cover forms with the lead: shrunk, the shift shrinking with it. */
    for (int a = 1; a <= 3; ++a) {
        float v = (float)(a * 100 - cs->row_from) / (float)(cs->row_full - cs->row_from);
        float sh = 1 - SMOOTH(v) * cs->row_shrink / 100, tall = 0;
        row_alone(f, (float)a, a, tex[a + 7]);
        SPAN();
        for (int y = 0; y < H; ++y) tall += f[y * PITCH + fr + 40] == colours[a];
        assert(fabsf(tall - 160 * sh) <= 2);
        assert(fabsf((float)(fr - CF_CX) - (float)(a * cs->row_shift - 80) * sh) <= 2);
    }
    /* Away from the focus at a full lead: thinner, spaced by row_out past row_flat, and no smaller
       there; a cover's far side keeps (100 - row_key)% of the keystone it has at rest. */
    float sh = 1 - cs->row_shrink / 100.f, shift16 = (float)(3 * cs->row_shift * 16);
    static const int away[] = { 2, 1, -2 };
    int outer[3] = { 0 }, slope = 0;
    for (int i = 0; i < 3; ++i) {
        int t = 3 - away[i], tz = t * 100 > cs->row_flat ? cs->row_flat / 100 : t;
        float v = (float)t * 100 / (float)cs->row_edge, e = SMOOTH(v);
        float near = (float)cf_path_x(tz * ONE, 1280) + (float)((t - tz) * cs->row_out * 16);
        float wide16 = (float)(cf_path_x(tz * ONE, 1280) - cf_path_x(tz * ONE, -1280)) * (1 - e * cs->row_width / 100);
        row_alone(f, 3, away[i], tex[away[i] + 7]);
        SPAN();
        assert(fabsf((float)(fr - CF_CX) - (shift16 - near) * sh / 16) <= 2);
        assert(fabsf((float)(to - CF_CX) - (shift16 - near + wide16) * sh / 16) <= 2);
        outer[i] = col_top(f, fr + 2);
        if (t == 2) slope = col_top(f, to - 2) - outer[i];
    }
    assert(abs(outer[2] - outer[1]) <= 1);
    row_alone(f, 0, 2, tex[9]);
    SPAN();
    assert(fabsf((float)slope - (float)(col_top(f, fr + 2) - col_top(f, to - 2)) * sh * (1 - cs->row_key / 100.f)) <= 2);
    cf_thumb_lead(-1);
    cf_thumb(th);
    th_pass(0, 17);
    assert(wheel_raw == 2);
    coverflow_paint(s, canvas);
    /* Closed mid-spin with no pass between, the album named is the one kept. */
    th_down();
    th_spin(110, 1000);
    KEEP(shown_album);
    int kept = -1;
    for (int i = 0; i < n; ++i) kept = !strcmp(names[i], shown_album) ? i : kept;
    assert(kept >= 0);
    wheel_held = 0;
    close_page();
    assert(last_album(kept));
    top_window = 0;
    th_pass(0, 17);
    assert(!wheel_raw && !coverflow_wheel_live());

    /* An artist's albums stop at their ends: the first push past kicks the covers out by a fifth of
       a stride, once, they spring back, and the thumb never wraps to the other end. */
    deque *d = _create_deque(0);
    d->at[d->n++] = records[6], d->at[d->n++] = records[8];
    page = &w[nw + 1];
    assert(coverflow_artist(d, 0, 0, 0));
    run();
    s = slide(), top_window = page;
    index = (int *)(s->raw + SLIDE_INDEX), n = s->nkids;
    for (int still = 0; still < 2; ++still) for (int dir = 1; dir >= -1; dir -= 2) { /* Reduce Motion: no kick */
        int end = dir > 0 ? n - 1 : 0;
        float past = 0;
        reduce_motion = still;
        wheel_held = 1, wheel_travel = 0;
        th_pass(0, 50); th_pass(0, 50);
        for (int i = 0; i < 300; ++i) {
            th_pass(-dir * 3, 17);
            float e = (float)(end - *index);
            past = (th[T_POS] - e) * (float)dir > past ? (th[T_POS] - e) * (float)dir : past;
            assert(th[T_ON] ? th[T_GOAL] * (float)dir <= e * (float)dir : 1);
        }
        assert(still ? past < 1e-3f : past > .1f && past <= .21f);
        th_rest();
        reduce_motion = 0;
        assert(*index == end && !*(int *)(s->raw + SLIDE_OFFSET));
    }
    leave_page();

    /* Minimal and Modern, as shipped (Minimal's theme.xml): their covers are the thumb's too, and
       give the wheel back as Classic's do. */
    static const cf_style_t shipped0 = CF_SHIPPED0;
    const cf_style_t ticks = shim_themes[0].cf;
    shim_themes[0].cf = shim_themes[2].cf = shipped0;
    for (classic = 0; classic <= 2; classic += 2) {
        open_page();
        s = slide();
        top_window = page;
        assert(coverflow_wheel_live());
        th_pass(0, 17);
        assert(wheel_raw == 2);
        coverflow_paint(s, canvas);
        /* Their row settles onto the shelf with no pop: a tiny lead draws the rest frame's covers,
           the third out included (CF_THIRD). */
        for (int frac = -ONE / 2; frac < ONE / 2; frac += ONE / 8) {
            cf_thumb_lead(-1);
            R(f, frac);
            cf_thumb_lead(1e-4f);
            R(g2, frac);
            int differ = 0;
            for (int y = 0; y < shipped0.view_h; ++y)
                for (int x = 0; x < CF_VIEW_W; ++x) differ += abs(ch(f[y * PITCH + x], 1) - ch(g2[y * PITCH + x], 1)) > 40;
            assert(differ < shipped0.view_h * 8);
        }
        cf_thumb_lead(-1);
        leave_page();
        assert(!wheel_raw);
    }
    shim_themes[0].cf = shim_themes[2].cf = ticks;
    classic = 0;
    pressed = 1, frame_fail = 0, square_art = 0;
}

/* ---- Going by letters the row is held as the entry left it, the fast row going on: in each built-in
   theme, spinning either way, its frame is the entry's last, cover for cover; every cover on the
   screen is as wide, as far from the next and as keystoned (far:near) as the formed row at speed's
   covers away from its facing point, all leaning against the spin, and stays so through an album's
   slide (none turns towards the eye as the albums pass the facing point off the leading edge); the
   covers reach both edges of the screen; half an album on from one cover is half an album back from
   the next, the same frame; leaning left is leaning right in a mirror. ---- */
void cf_thumb_lean(int lean), cf_thumb_arch(float arch);
float cf_thumb_hold(int lean, float lead, int frac);
void cf_thumb_held(float lead, float run, float xrun, float xs, int k);
int cf_frame_window(int frac);
int cf_enter_quads(int frac, float lead, float enter, int lean, int *centre, int (*out)[6]);
void cf_thumb_enter(int lean, float lead, float enter), cf_thumb_speed(float vel, float lead_v);
int cf_frame_quads(int frac, int (*out)[6]);
static int quad_cols(const int *q) { /* whether draw_quad draws any column of q: its middle in [xl, xr) */
    int n = 0;
    for (int x = 0; x < CF_VIEW_W && q[5] > 0; ++x) n += (2 * x + 1 - 2 * CF_CX) * 8 >= q[1] && (2 * x + 1 - 2 * CF_CX) * 8 < q[2];
    return n;
}
static void held_row(void) {
    static unsigned f[300 * PITCH], g[300 * PITCH], art[43][160 * 160];
    const cf_style_t fixture = shim_themes[1].cf;
    #define ART(a) (abs(a) <= 21 ? art[(a) + 21] : 0) /* album a */
    for (int i = 0; i < 43; ++i)
        for (int k = 0; k < 160 * 160; ++k) art[i][k % 160 * 160 + k / 160] = 0xff000000u | ((unsigned)(i * 160 * 160 + k) * 2654435761u >> 8 & 0xffffff);
    square_art = 1, classic = 1;
    for (int ti = 0; ti < 3; ++ti) {
        shim_themes[1].cf = shipped3[ti];
        open_page();
        const cf_style_t *cs = &shim_themes[1].cf;
        int mirror[2][43][6] = { { { 0 } } };
        for (int dir = -1; dir <= 1; dir += 2) {
            int lean = -dir, frac = dir * 13107, q[15][6], lq[15][6], centre;
            float lead = dir * 3.2f; /* formed: the row at speed's covers away from it all alike */
            cf_thumb_speed(dir * .0139f, dir * .0094f);
            /* Replaying a captured row with its album offset restores the frame at speed. */
            int replay[15][6], shift = dir * ONE / 8;
            cf_thumb_held(lead, 0, 0, 0, shift);
            cf_thumb_enter(lean, 0, 0);
            int nr = cf_frame_quads(frac + shift, replay);
            float x0 = cf_thumb_hold(lean, lead, frac);
            int r0 = (int)floorf(x0 + .5f), f0 = (int)((x0 - (float)r0) * ONE);
            /* the entry's last frame (its albums from frac's centre) is the held row's first */
            int n = cf_enter_quads(frac, lead, 0, lean, &centre, q), on = 0;
            cf_thumb_lean(lean);
            int ln = cf_frame_quads(f0, lq);
            for (int i = 0; i < n; ++i) {
                if (!quad_cols(q[i])) continue;
                int j = 0;
                while (j < ln && lq[j][0] + r0 != q[i][0]) ++j;
                assert(j < ln);
                for (int e = 1; e < 6; ++e) assert(abs(lq[j][e] - q[i][e]) <= 1);
                ++on;
            }
            assert(on >= 11);
            /* the formed row at speed: a cover row_flat and row_edge or more from its facing point */
            float turned = (cs->row_flat > cs->row_edge ? cs->row_flat : cs->row_edge) / 100.f;
            int rq[15][6], rn, ref = -1, next = -1;
            cf_thumb_enter(0, lead, 0);
            rn = cf_frame_quads(frac, rq);
            assert(nr == rn && !memcmp(replay, rq, rn * sizeof *rq));
            for (int i = 0; i < rn; ++i) {
                float t = ((float)rq[i][0] - ((float)frac / ONE + lead)) * dir;
                if (t <= -turned - 1 && quad_cols(rq[i])) {
                    for (int j = 0; j < rn; ++j) next = rq[j][0] == rq[i][0] - dir ? j : next;
                    ref = i;
                    break;
                }
            }
            assert(ref >= 0 && next >= 0);
            int width = rq[ref][2] - rq[ref][1], gap = (rq[ref][1] - rq[next][1]) * dir;
            float key = (float)(lean > 0 ? rq[ref][3] : rq[ref][4]) / (float)(lean > 0 ? rq[ref][4] : rq[ref][3]);
            assert(key < .99f && gap > 0);
            /* through an album's slide, every cover on the screen so, leaning against the spin */
            cf_thumb_lean(lean);
            for (int ph = -ONE / 2; ph < ONE / 2; ph += ONE / 16) {
                int fq[15][6], fn = cf_frame_quads(ph, fq), lo = 1 << 30, hi = -(1 << 30), on = 0;
                for (int i = 0; i < fn; ++i) {
                    if (!quad_cols(fq[i])) continue;
                    ++on, lo = fq[i][1] < lo ? fq[i][1] : lo, hi = fq[i][2] > hi ? fq[i][2] : hi;
                    float k = (float)(lean > 0 ? fq[i][3] : fq[i][4]) / (float)(lean > 0 ? fq[i][4] : fq[i][3]);
                    if (abs(fq[i][2] - fq[i][1] - width) > 2 || fabsf(k - key) > .005f || (fq[i][4] - fq[i][3]) * lean <= 0) {
                        fprintf(stderr, "held_row: theme %d dir %d at %d: album %d %d wide, far:near %.3f (the row's %d, %.3f)\n",
                                ti, dir, ph, fq[i][0], fq[i][2] - fq[i][1], k, width, key);
                        assert(0);
                    }
                    for (int j = 0; j < fn; ++j) /* the next one the way the covers came from */
                        if (fq[j][0] == fq[i][0] - dir && quad_cols(fq[j])) assert(abs((fq[i][1] - fq[j][1]) * dir - gap) <= 2);
                }
                /* the screen, edge to edge: a cover within a spacing of each */
                assert(on >= 11 && lo < (1 - 2 * CF_CX) * 8 + gap && hi > (2 * CF_VIEW_W - 1 - 2 * CF_CX) * 8 - gap);
            }
            /* half an album on from one cover is half an album back from the next */
            for (int o = -3; o <= 3; ++o) {
                const unsigned *one[15] = { 0 }, *nx[15] = { 0 };
                int a = cf_frame_window(ONE / 2), b = cf_frame_window(-ONE / 2);
                if (abs(o - a) > 7 || abs(o - 1 - b) > 7) continue;
                one[o - a + 7] = nx[o - 1 - b + 7] = art[o + 21];
                coverflow_render(f, PITCH, ONE / 2, one + 4);
                coverflow_render(g, PITCH, -ONE / 2, nx + 4);
                assert(!memcmp(f, g, sizeof f));
            }
            /* for the mirror: each cover at frac 0 */
            int mq[15][6], mn = cf_frame_quads(0, mq);
            for (int i = 0; i < mn; ++i)
                if (abs(mq[i][0]) <= 21) memcpy(mirror[dir > 0][mq[i][0] + 21], mq[i], sizeof mq[i]);
        }
        /* Leaning left is leaning right in a mirror: cover -a is cover a's, mirrored. */
        for (int a = -21; a <= 21; ++a) {
            const int *l = mirror[0][a + 21], *r = mirror[1][21 - a];
            if (!l[5] || !r[5] || !quad_cols(l)) continue;
            assert(abs(l[1] + r[2]) <= 1 && abs(l[2] + r[1]) <= 1 && abs(l[3] - r[4]) <= 1 && abs(l[4] - r[3]) <= 1 && l[5] == r[5]);
        }
        /* The page's frame follows the mode, the position unchanged: letters, then the shelf again. */
        static unsigned before[CF_VIEW_H * CF_VIEW_W];
        int canvas[16] = { 0 };
        frame_fail = 0, top_window = page;
        cf_thumb_lean(0);
        coverflow_paint(slide(), canvas);
        memcpy(before, shown, sizeof shown);
        cf_thumb_lean(1);
        coverflow_paint(slide(), canvas);
        assert(memcmp(before, shown, sizeof shown));
        cf_thumb_lean(0);
        coverflow_paint(slide(), canvas);
        assert(!memcmp(before, shown, sizeof shown));
        /* Nor need the position move for a new frame: the facing point's lead alone draws one, and the
           arch alone, with the covers wanted loaded already (a load draws one too). */
        cf_thumb_lead(2);
        for (int i = 0; i < 12; ++i) coverflow_paint(slide(), canvas);
        memcpy(before, shown, sizeof shown);
        cf_thumb_lead(2.5f);
        int loaded = loads;
        coverflow_paint(slide(), canvas);
        assert(loads == loaded && memcmp(before, shown, sizeof shown));
        cf_thumb_lead(0), cf_thumb_arch(.5f);
        for (int i = 0; i < 12; ++i) coverflow_paint(slide(), canvas);
        memcpy(before, shown, sizeof shown);
        cf_thumb_arch(1);
        loaded = loads;
        coverflow_paint(slide(), canvas);
        assert(loads == loaded && memcmp(before, shown, sizeof shown));
        cf_thumb_arch(0);
        close_page();
        top_window = 0;
    }
    #undef ART
    shim_themes[1].cf = fixture;
    classic = 0, square_art = 0;
}

/* ---- The lift folds the held row back out onto the shelf: every cover glides from the pose that
   draws it in the held row to its rest pose, and the side that must turn its lean over swings out on
   an arc and turns while out. Seen from above (each cover a segment 160 px wide), no two covers ever
   cross or come within 4% of a cover's width, in each built-in theme, leaning either way. ---- */
int cf_fold_pose(int o, int t16, int lean, int *xc, int *zc, int *c, int *s, int *eye);
int cf_fold_order(int t16, int lean, signed char *order, int (*out)[6]);
static void hold_formed(int lean) { /* the row held as an entry from the formed row at speed leaves it */
    cf_thumb_speed(-lean * .0139f, -lean * .0094f);
    cf_thumb_hold(lean, -lean * 3.2f, 0);
}
void cf_thumb_fold(int lean, unsigned at);
static int orient(const double *p, const double *q, const double *r) {
    double v = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
    return (v > 0) - (v < 0);
}
static int crossing(const double *a, const double *b) { /* touching counts */
    int d1 = orient(b, b + 2, a), d2 = orient(b, b + 2, a + 2), d3 = orient(a, a + 2, b), d4 = orient(a, a + 2, b + 2);
    return d1 * d2 <= 0 && d3 * d4 <= 0 &&
           !(!d1 && !d2 && !d3 && !d4 && (fmax(a[0], a[2]) < fmin(b[0], b[2]) || fmax(b[0], b[2]) < fmin(a[0], a[2])));
}
static double to_seg(const double *p, const double *s) {
    double dx = s[2] - s[0], dy = s[3] - s[1], l = dx * dx + dy * dy, u = l ? ((p[0] - s[0]) * dx + (p[1] - s[1]) * dy) / l : 0;
    u = u < 0 ? 0 : u > 1 ? 1 : u;
    return hypot(p[0] - s[0] - u * dx, p[1] - s[1] - u * dy);
}
static double seg_gap(const double *a, const double *b) {
    if (crossing(a, b)) return 0;
    return fmin(fmin(to_seg(a, b), to_seg(a + 2, b)), fmin(to_seg(b, a), to_seg(b + 2, a)));
}
static int fold_x(int xc, int zc, int c, int s, int eye, int u) { /* project()'s own sums */
    return (xc + (u * c >> 16)) * eye / (eye + zc - (u * s >> 16));
}
static void fold_clearance(void) {
    const cf_style_t fixture = shim_themes[1].cf;
    classic = 1;
    for (int ti = 0; ti < 3; ++ti) {
        shim_themes[1].cf = shipped3[ti];
        const cf_style_t *cs = &shim_themes[1].cf;
        for (int lean = -1; lean <= 1; lean += 2) {
            hold_formed(lean);
            for (int k = 0; k <= 100; ++k) {
                int t16 = k * ONE / 100, n = 0, at[15];
                double seg[15][4];
                for (int o = -7; o <= 7; ++o) {
                    int xc, zc, c, s, eye;
                    if (cf_fold_pose(o, t16, lean, &xc, &zc, &c, &s, &eye) <= 0) continue;
                    double hc = 1280. * c / ONE, hs = 1280. * s / ONE;
                    seg[n][0] = xc - hc, seg[n][1] = zc + hs, seg[n][2] = xc + hc, seg[n][3] = zc - hs;
                    at[n++] = o;
                }
                for (int i = 0; i < n; ++i)
                    for (int j = i + 1; j < n; ++j) {
                        double gap = seg_gap(seg[i], seg[j]);
                        if (gap < 2 * 1280 * 4 / 100.) {
                            fprintf(stderr, "fold_clearance: theme %d lean %d at %d/100: covers %d and %d %.2f px apart\n",
                                    ti, lean, k, at[i], at[j], gap / 16);
                            assert(0);
                        }
                    }
            }
            /* The turning side turns only between FOLD_FROM and FOLD_TO % of the fold. */
            for (int o = -7; o <= 7; ++o) {
                if (o * lean >= 0) continue;
                int xc, zc, c, s, eye, c0, s0, c1, s1;
                cf_fold_pose(o, 0, lean, &xc, &zc, &c0, &s0, &eye);
                cf_fold_pose(o, ONE, lean, &xc, &zc, &c1, &s1, &eye);
                cf_fold_pose(o, FOLD_FROM * ONE / 100, lean, &xc, &zc, &c, &s, &eye);
                assert(c == c0 && s == s0);
                cf_fold_pose(o, (FOLD_TO * ONE + 99) / 100, lean, &xc, &zc, &c, &s, &eye);
                assert(c == c1 && s == s1);
            }
            /* It starts as the held row, each cover the pose that draws its quad there, to a 1/16 px
               (heights to 1/128), and ends as the shelf at rest. The top view above takes every cover
               as seen from one eye; the held row's covers on the screen are seen from eyes within 20%
               of each other (9% at Minimal's numbers, 18% at Classic's: each cover's own turn sets its
               eye), and fold_frames checks the screen itself, every column's cover in front the
               tallest there. */
            int lq[15][6], ln, eye_lo = 1 << 30, eye_hi = 0;
            cf_thumb_lean(lean);
            ln = cf_frame_quads(0, lq);
            cf_thumb_lean(0);
            for (int o = -7; o <= 7; ++o) {
                int xc, zc, c, s, eye, n = abs(o), side = o < 0 ? -1 : 1, j = 0;
                int bright = cf_fold_pose(o, 0, lean, &xc, &zc, &c, &s, &eye);
                while (j < ln && lq[j][0] != o) ++j;
                if (j < ln && quad_cols(lq[j])) {
                    eye_lo = eye < eye_lo ? eye : eye_lo, eye_hi = eye > eye_hi ? eye : eye_hi;
                    double e = eye, dl = e + zc + 1280. * s / ONE, dr = e + zc - 1280. * s / ONE;
                    double xl = (xc - 1280. * c / ONE) * e / dl, xr = (xc + 1280. * c / ONE) * e / dr;
                    if (!(fabs(xl - lq[j][1]) <= 1.5 && fabs(xr - lq[j][2]) <= 1.5 && fabs(40960. * e / dl - lq[j][3]) <= 2 &&
                          fabs(40960. * e / dr - lq[j][4]) <= 2 && bright == lq[j][5])) {
                        fprintf(stderr, "fold_clearance: theme %d lean %d cover %d: %.1f %.1f %.1f %.1f, the held row's %d %d %d %d\n",
                                ti, lean, o, xl, xr, 40960. * e / dl, 40960. * e / dr, lq[j][1], lq[j][2], lq[j][3], lq[j][4]);
                        assert(0);
                    }
                }
                if (o == 7) assert(eye_hi > 0 && eye_hi * 100 <= eye_lo * 120);
                cf_fold_pose(o, ONE, lean, &xc, &zc, &c, &s, &eye);
                if (n) assert(xc == side * 16 * (cs->x1 + cs->xs * (n - 1)) && zc == 16 * (cs->z1 + cs->zs * (n - 1)));
                for (int u = -1280; u <= 1280; u += 1280) /* the pose seen as pose()'s, mirrored on the left */
                    assert(fold_x(side * xc, zc, c, side * s, eye, u) == cf_path_x(n * ONE, u));
            }
        }
    }
    shim_themes[1].cf = fixture;
    classic = 0;
}

/* Its frames: per column the nearest cover, in fold_order's order, which is the nearest there; it
   starts on the held row's frame (each cover's quad to a 1/16 px, and the same pixels drawn but for
   which texel a column takes) and ends on the shelf's at rest; an empty side (the landing album
   first or last of an artist's) draws nothing; and the page draws every frame of it anew. */
void cf_shelf_still(int still);
static void fold_frames(void) {
    static unsigned f[300 * PITCH], g[300 * PITCH], one_f[300 * PITCH], art[15][160 * 160], line[15][CF_VIEW_W];
    const cf_style_t fixture = shim_themes[1].cf;
    const unsigned *ring[15];
    for (int i = 0; i < 15; ++i) {
        ring[i] = art[i];
        for (int k = 0; k < 160 * 160; ++k) art[i][k % 160 * 160 + k / 160] = 0xff000000u | ((unsigned)(i * 160 * 160 + k) * 2654435761u >> 8 & 0xffffff);
    }
    square_art = 1, classic = 1;
    for (int ti = 0; ti < 4; ++ti) {
        shim_themes[1].cf = shipped3[ti % 3];
        if (ti == 3) shim_themes[1].cf.row_key = 95; /* almost parallel edges at the start of the fold */
        open_page();
        const cf_style_t *cs = &shim_themes[1].cf;
        int H = cs->view_h, hz = cs->top + 160 * cs->horizon / 100;
        for (int lean = -1; lean <= 1; lean += 2) {
            hold_formed(lean);
            for (int empty = 0; empty <= 2; ++empty) /* none, the left side, the right side */
                for (int k = 0, steps = empty ? 8 : 50; k <= steps; ++k) { /* whole */
                    int ms = k * CF_FOLD_MS / steps, t16 = ms * ONE / CF_FOLD_MS;
                    const unsigned *have[15];
                    for (int o = -7; o <= 7; ++o) have[o + 7] = (empty == 1 && o < 0) || (empty == 2 && o > 0) ? 0 : ring[o + 7];
                    cf_thumb_fold(lean, clock_ms - ms);
                    signed char order[15];
                    int n = cf_fold_order(t16, lean, order, 0);
                    for (int o = -7; o <= 7; ++o) {
                        const unsigned *one[15] = { 0 };
                        one[o + 7] = have[o + 7];
                        coverflow_render(one_f, PITCH, 0, one + 4);
                        for (int x = 0; x < CF_VIEW_W; ++x) line[o + 7][x] = one_f[hz * PITCH + x];
                    }
                    coverflow_render(f, PITCH, 0, have + 4);
                    for (int x = 0; x < CF_VIEW_W; ++x) {
                        int want = -99;
                        for (int i = 0; i < n && want == -99; ++i)
                            if (line[order[i] + 7][x] != 0xff000000u) want = order[i];
                        assert(f[hz * PITCH + x] == (want == -99 ? 0xff000000u : line[want + 7][x]));
                        if (want == -99) continue;
                        /* no cover showing at x is nearer there than the one in front: taller,
                           each seen from its own eye */
                        double dx = (2 * x + 1 - 2 * CF_CX) * 8, tallest = 0, front = 0;
                        for (int o = -7; o <= 7; ++o) {
                            if (line[o + 7][x] == 0xff000000u) continue;
                            int xc, zc, c, s, eye;
                            cf_fold_pose(o, t16, lean, &xc, &zc, &c, &s, &eye);
                            double cc = (double)c / ONE, ss = (double)s / ONE;
                            double u = (dx * (eye + zc) - (double)xc * eye) / (cc * eye + dx * ss), h = 160. * eye / (eye + zc - u * ss);
                            tallest = h > tallest ? h : tallest;
                            front = o == want ? h : front;
                        }
                        assert(front >= tallest - 1);
                    }
                }
            /* the held row's frame at the start, the shelf's at rest at the end */
            signed char order[15];
            int fq[15][6], lq[15][6], fn = cf_fold_order(0, lean, order, fq), ln, sh, off = 0;
            const unsigned *lring[15] = { 0 };
            cf_thumb_fold(lean, clock_ms);
            coverflow_render(f, PITCH, 0, ring + 4);
            cf_thumb_lean(lean);
            ln = cf_frame_quads(0, lq), sh = cf_frame_window(0);
            for (int j = 0; j < 15; ++j) lring[j] = j + sh >= 0 && j + sh < 15 ? ring[j + sh] : 0;
            coverflow_render(g, PITCH, 0, lring + 4);
            for (int i = 0; i < ln; ++i) {
                int j = 0;
                if (!quad_cols(lq[i])) continue;
                while (j < fn && fq[j][0] != lq[i][0]) ++j;
                assert(j < fn);
                for (int e = 1; e < 6; ++e) assert(abs(fq[j][e] - lq[i][e]) <= 2);
            }
            for (int y = 0; y < H; ++y)
                for (int x = 0; x < CF_VIEW_W; ++x) off += (f[y * PITCH + x] == 0xff000000u) != (g[y * PITCH + x] == 0xff000000u);
            assert(off < H);
            /* the fold's last frame hands over to the still shelf it lands on, with no pop: the
               covers past the third out are gone by then */
            cf_thumb_fold(lean, clock_ms - CF_FOLD_MS);
            coverflow_render(f, PITCH, 0, ring + 4);
            cf_thumb_fold(0, 0);
            cf_shelf_still(1);
            coverflow_render(g, PITCH, 0, ring + 4);
            cf_shelf_still(0);
            int jump = 0;
            for (int i = 0; i < H * PITCH; ++i)
                for (int b = 0; b < 24; b += 8) jump = abs(ch(f[i], b / 8) - ch(g[i], b / 8)) > jump ? abs(ch(f[i], b / 8) - ch(g[i], b / 8)) : jump;
            if (jump > 2) fprintf(stderr, "fold_frames: theme %d lean %d: the landing jumps %d levels\n", ti, lean, jump);
            assert(jump <= 2);
        }
        /* The page: a held row leaning the other way is another frame, and the fold's frames move
           with the clock, the position unchanged. */
        static unsigned before[CF_VIEW_H * CF_VIEW_W];
        int canvas[16] = { 0 };
        frame_fail = 0, top_window = page;
        hold_formed(1), cf_thumb_lean(1);
        for (int i = 0; i < 30; ++i) coverflow_paint(slide(), canvas); /* every texture loaded */
        memcpy(before, shown, sizeof shown);
        hold_formed(-1), cf_thumb_lean(-1);
        coverflow_paint(slide(), canvas);
        assert(memcmp(before, shown, sizeof shown));
        cf_thumb_fold(1, clock_ms);
        coverflow_paint(slide(), canvas);
        memcpy(before, shown, sizeof shown);
        clock_ms += CF_FOLD_MS / 2;
        coverflow_paint(slide(), canvas);
        assert(memcmp(before, shown, sizeof shown));
        cf_thumb_fold(0, 0);
        close_page();
        top_window = 0;
    }
    shim_themes[1].cf = fixture;
    classic = 0, square_art = 0;
}

/* ---- Into letters the facing point overtakes: from the row at speed as it was, the row goes on and
   the facing point runs on ahead of it, the way the spin goes, through the covers ahead, each turning
   as it is passed, till it is so far off the screen's leading edge that no cover on the screen is
   within row_flat or row_edge of it; the covers it has passed lean the way the covers behind a
   facing cover do. Every
   frame of it, in each built-in theme, spinning either way: per column the cover in front is the one
   painted first there and the tallest there (no two pass through each other); every cover behind the
   facing point is turned the lean's way and none ahead of it is; the facing point's x on the screen
   only goes on towards the leading edge, and off it; a cover leaves or joins the window only off the
   screen; it starts on the row's frame and ends on the held row's, every cover leaning, against the
   spin. The facing point sets off at its own speed in the row, and every cover within row_flat and
   row_edge of it is off the screen as it stops running. ---- */
void cf_enter_quad(int frac, float lead, float enter, int lean, int a, int *out);
float cf_enter_face(int frac, float lead, float enter, int lean, int *x);
int coverflow_letter_next(void *w, int from, int dir, int n, unsigned *letter);
static int turned_on(int frac, float lead, float enter, int lean, float at) { /* a cover within the row's turn on the screen */
    const cf_style_t *cs = &shim_themes[1].cf;
    float turned = (cs->row_flat > cs->row_edge ? cs->row_flat : cs->row_edge) / 100.f;
    int out[6], on = 0;
    for (int a = (int)floorf(at - turned); a <= at + turned; ++a)
        if (fabsf(a - at) < turned) cf_enter_quad(frac, lead, enter, lean, a, out), on |= quad_cols(out) > 0;
    return on;
}
static void enter_frames(void) {
    static unsigned f[300 * PITCH], g[300 * PITCH], one_f[300 * PITCH], last_f[300 * PITCH], art[43][160 * 160], line[15][CF_VIEW_W];
    const cf_style_t fixture = shim_themes[1].cf;
    #define ART(a) (abs(a) <= 21 ? art[(a) + 21] : 0) /* album a from frac's centre */
    for (int i = 0; i < 43; ++i)
        for (int k = 0; k < 160 * 160; ++k) art[i][k % 160 * 160 + k / 160] = 0xff000000u | ((unsigned)(i * 160 * 160 + k) * 2654435761u >> 8 & 0xffffff);
    square_art = 1, classic = 1;
    for (int ti = 0; ti < 3; ++ti) {
        shim_themes[1].cf = shipped3[ti];
        open_page(); /* cf_restyle's */
        const cf_style_t *cs = &shim_themes[1].cf;
        int H = cs->view_h, hz = cs->top + 160 * cs->horizon / 100;
        for (int dir = -1; dir <= 1; dir += 2)
            for (int start = 0; start < 2; ++start) { /* at the cap's lead, and a short one */
                int lean = -dir; /* the covers behind the facing cover's turn, against the spin */
                float lead = dir * (start ? .7f : 2.6f);
                float travel = cs->enter_albums;
                int frac = dir * (start ? -19661 : 13107), steps = 100; /* the run ends at a step: k 99 */
                int last_n = 0, last[15][6], face_x = 0;
                float prev_enter = 0, face = 0, ahead = 0, first = 0;
                int last_centre = 0;
                /* the row's speed and the facing point's own as letters began, albums a ms */
                float vel = dir * (start ? .012f : .0139f), lead_v = dir * (start ? .003f : .0094f);
                float v = fabsf(vel) > CF_ENTER_SPEED / 1000.f ? fabsf(vel) : CF_ENTER_SPEED / 1000.f;
                int black0 = 0, black1 = 0, worst = 0, worst_k = 0;
                cf_thumb_speed(vel, lead_v);
                for (int k = 0; k <= steps; ++k) {
                    float enter = k < steps ? travel * (steps - k) / steps : 1e-5f;
                    int q[15][6], centre, n = cf_enter_quads(frac, lead, enter, lean, &centre, q), x;
                    float at = cf_enter_face(frac, lead, enter, lean, &x);
                    const unsigned *have[15];
                    for (int j = -7; j <= 7; ++j) have[j + 7] = ART(centre + j);
                    cf_thumb_enter(lean, lead, enter);
                    for (int i = 0; i < n; ++i) assert(q[i][0] >= centre - 7 && q[i][0] <= centre + 7);
                    /* the facing point runs on, the way the spin goes, on the screen and through the row */
                    if (!k)
                        assert(fabsf(at - ((float)frac / ONE + lead)) < 1e-4f);
                    else if (!((at - face) * dir >= 0 && (x - face_x) * dir >= 0)) {
                        fprintf(stderr, "enter_frames: theme %d dir %d start %d at %d/%d: the facing point at %.3f, x %d, from %.3f, x %d\n", ti, dir, start, k, steps, at, x, face, face_x);
                        assert(0);
                    }
                    /* faster and faster while it runs (ENTER_RUN % of the entry), then with the row */
                    /* (the share gone is to 1/65536, of enter_albums: the row's step jitters by that) */
                    if (k >= 2 && k * 100 <= steps * ENTER_RUN) assert((at - face) * dir >= ahead - 2.f * cs->enter_albums / ONE);
                    if (k == 1) first = (at - face) * dir;
                    /* from its speed in the row as letters began, the row's and the lead's own */
                    if (k == 1) assert(first >= (fabsf(vel) + fabsf(lead_v)) * travel / steps / v * .99f);
                    /* the cube on top of its own speed: at the run's end over 1.5x its first step
                       (the lead's own speed covers most of a run as long as the entry, so it is as
                       little as 1.9x, Classic's; a run with no cube left would end at 1x, and one
                       ending slower than it came stalls the facing cover going off) */
                    if (k * 100 == steps * ENTER_RUN) assert((at - face) * dir > 1.5f * first);
                    /* as it stops running, every cover within the row's turn off the screen, the
                       facing cover too, from the row at any phase, and for an entry of 3 albums too
                       (where it stops between albums otherwise) */
                    for (int ph = -ONE / 2, e = cs->enter_albums; k * 100 == steps * ENTER_RUN && ph < ONE / 2; ph += ONE / 16)
                        for (int albums3 = 0; albums3 < 2; ++albums3) {
                            int out[6], xx;
                            float stop = (albums3 ? 3 : e) * (100 - ENTER_RUN) / 100.f, fa;
                            shim_themes[1].cf.enter_albums = albums3 ? 3 : e;
                            fa = cf_enter_face(ph, lead, stop, lean, &xx);
                            cf_enter_quad(ph, lead, stop, lean, (int)floorf(fa + .5f), out);
                            int on = turned_on(ph, lead, stop, lean, fa);
                            shim_themes[1].cf.enter_albums = e;
                            cf_enter_face(ph, lead, stop, lean, &xx); /* cf_restyle's, the theme's again */
                            if (quad_cols(out) || on) {
                                fprintf(stderr, "enter_frames: theme %d dir %d start %d frac %d (%d albums): the facing cover at %d..%d as the run ends\n",
                                        ti, dir, start, ph, albums3 ? 3 : e, out[1], out[2]);
                                assert(0);
                            }
                        }
                    ahead = (at - face) * dir, face = at, face_x = x;
                    /* per column, every fourth step: the first painted, and the tallest there */
                    for (int i = 0; !(k & 3) && i < n; ++i) {
                        const unsigned *one[15] = { 0 };
                        one[q[i][0] - centre + 7] = have[q[i][0] - centre + 7];
                        coverflow_render(one_f, PITCH, frac, one + 4);
                        for (int x = 0; x < CF_VIEW_W; ++x) line[i][x] = one_f[hz * PITCH + x];
                    }
                    coverflow_render(f, PITCH, frac, have + 4);
                    int black = 0;
                    for (int x = 0; x < CF_VIEW_W; ++x) black += f[hz * PITCH + x] == 0xff000000u;
                    worst = black > worst ? black : worst, worst_k = black == worst ? k : worst_k;
                    if (!k) black0 = black;
                    for (int x = 0; !(k & 3) && x < CF_VIEW_W; ++x) {
                        int want = -1, mx = (2 * x + 1 - 2 * CF_CX) * 8; /* draw_quad's column middle */
                        #define DRAWS(i) (q[i][5] > 0 && mx >= q[i][1] && mx < q[i][2])
                        for (int i = 0; i < n && want < 0; ++i)
                            if (DRAWS(i)) want = i;
                        assert(f[hz * PITCH + x] == (want < 0 ? 0xff000000u : line[want][x]));
                        if (want < 0) continue;
                        double dx = mx, tallest = 0, front = 0;
                        for (int i = 0; i < n; ++i) {
                            if (!DRAWS(i)) continue;
                            double h = q[i][3] + (double)(q[i][4] - q[i][3]) * (dx - q[i][1]) / (q[i][2] - q[i][1]);
                            tallest = h > tallest ? h : tallest;
                            front = i == want ? h : front;
                        }
                        if (front < tallest - 256) {
                            fprintf(stderr, "enter_frames: theme %d dir %d start %d at %d/%d: column %d shows %d, %.1f px under %.1f\n",
                                    ti, dir, start, k, steps, x, q[want][0], front / 256, tallest / 256);
                            assert(0);
                        }
                        #undef DRAWS
                    }
                    /* behind the facing point, turned the lean's way (the near edge, the taller, on
                       the lean's side); ahead of it, not */
                    for (int i = 0; i < n; ++i) {
                        int a = q[i][0], d = q[i][4] - q[i][3];
                        float u = ((float)a - at) * dir;
                        if (!quad_cols(q[i]) || (u > -1e-3f && u < 1e-3f)) continue;
                        if (u < 0 ? d * lean < 0 : d * lean > 0) {
                            fprintf(stderr, "enter_frames: theme %d dir %d start %d at %d/%d: album %d, %.2f from the facing point, edges %d and %d\n",
                                    ti, dir, start, k, steps, a, u, q[i][3], q[i][4]);
                            assert(0);
                        }
                    }
                    /* the window drops a cover only once it shows nothing, and gains one only while
                       it still does: off the screen, or behind nearer covers in the frame with it */
                    for (int pass = 0; k && pass < 2; ++pass) {
                        int (*from)[6] = pass ? q : last, (*to)[6] = pass ? last : q, nf = pass ? n : last_n, nt = pass ? last_n : n;
                        int c0 = pass ? centre : last_centre;
                        for (int i = 0; i < nf; ++i) {
                            int kept = 0;
                            for (int j = 0; j < nt; ++j) kept |= to[j][0] == from[i][0];
                            if (kept) continue;
                            int out[6];
                            cf_enter_quad(frac, lead, pass ? prev_enter : enter, lean, from[i][0], out);
                            if (!quad_cols(out)) continue; /* off the screen in the frame without it */
                            const unsigned *less[15]; /* or adding nothing to the frame with it */
                            for (int j = -7; j <= 7; ++j) less[j + 7] = c0 + j == from[i][0] ? 0 : ART(c0 + j);
                            cf_thumb_enter(lean, lead, pass ? enter : prev_enter);
                            coverflow_render(g, PITCH, frac, less + 4);
                            if (memcmp(pass ? f : last_f, g, H * PITCH * sizeof *f)) {
                                fprintf(stderr, "enter_frames: theme %d dir %d start %d at %d/%d: album %d %s the window showing\n",
                                        ti, dir, start, k, steps, from[i][0], pass ? "joins" : "leaves");
                                assert(0);
                            }
                        }
                    }
                    cf_thumb_enter(lean, lead, enter);
                    memcpy(last, q, sizeof q), last_n = n, last_centre = centre, prev_enter = enter;
                    memcpy(last_f, f, sizeof last_f);
                    if (k == 0) { /* the row at speed's frame, as it was */
                        const unsigned *row[15];
                        cf_thumb_enter(0, lead, 0);
                        for (int j = -7, sh = cf_frame_window(frac); j <= 7; ++j) row[j + 7] = ART(sh + j);
                        coverflow_render(g, PITCH, frac, row + 4);
                        assert(!memcmp(f, g, H * PITCH * sizeof *f));
                        /* and its black as the facing point goes through an album, as the overtake's
                           does, and as the row formed does (the run forms it) */
                        for (int formed = 0; formed < 2; ++formed)
                            for (int ph = -ONE / 2; ph < ONE / 2; ph += ONE / 16) {
                                int b = 0;
                                float l = formed ? dir * 3.2f : lead;
                                cf_thumb_enter(0, l, 0);
                                for (int j = -7, sh = cf_frame_window(ph); j <= 7; ++j) row[j + 7] = ART(sh + j);
                                coverflow_render(g, PITCH, ph, row + 4);
                                for (int x = 0; x < CF_VIEW_W; ++x) b += g[hz * PITCH + x] == 0xff000000u;
                                black0 = b > black0 ? b : black0;
                            }
                    }
                }
                /* the facing cover wholly off the screen's leading edge at the end, and every cover
                   within the row's turn, every cover on it leaning, and the held row's frame there */
                int out[6];
                cf_enter_quad(frac, lead, 1e-5f, lean, (int)floorf(face + .5f), out);
                assert(dir > 0 ? out[1] > (2 * CF_VIEW_W - 1 - 2 * CF_CX) * 8 : out[2] <= (1 - 2 * CF_CX) * 8);
                assert(!turned_on(frac, lead, 1e-5f, lean, face));
                for (int i = 0; i < last_n; ++i)
                    if (quad_cols(last[i]) && !((last[i][4] - last[i][3]) * lean > 0 && (last[i][0] - face) * dir <= -1 + 1e-3f)) {
                        fprintf(stderr, "enter_frames: theme %d dir %d start %d: album %d on the screen at the end, %d..%d, edges %d %d, facing %.2f\n",
                                ti, dir, start, last[i][0], last[i][1], last[i][2], last[i][3], last[i][4], face);
                        assert(0);
                    }
                /* the held row exactly: each cover on the screen where the held row has it, to a
                   1/16 px, its album the same, and the same pixels drawn */
                int lq[15][6], ln, off = 0;
                float x0 = cf_thumb_hold(lean, lead, frac);
                int r0 = (int)floorf(x0 + .5f), f0 = (int)((x0 - (float)r0) * ONE), sh;
                const unsigned *held_ring[15];
                cf_thumb_enter(lean, 0, 0); /* in: the held row */
                ln = cf_frame_quads(f0, lq), sh = cf_frame_window(f0);
                for (int j = -7; j <= 7; ++j) held_ring[j + 7] = ART(r0 + sh + j);
                coverflow_render(g, PITCH, f0, held_ring + 4);
                for (int x = 0; x < CF_VIEW_W; ++x) black1 += g[hz * PITCH + x] == 0xff000000u;
                for (int i = 0; i < last_n; ++i) {
                    int j = 0;
                    if (!quad_cols(last[i])) continue;
                    while (j < ln && lq[j][0] + r0 != last[i][0]) ++j;
                    assert(j < ln && lq[j][5] == last[i][5]);
                    for (int e = 1; e < 5; ++e) assert(abs(lq[j][e] - last[i][e]) <= 1);
                }
                for (int y = 0; y < H; ++y)
                    for (int x = 0; x < CF_VIEW_W; ++x) off += (f[y * PITCH + x] == 0xff000000u) != (g[y * PITCH + x] == 0xff000000u);
                assert(off < H);
                /* no hole opens on the way: never more of the horizon black than the row at speed,
                   as it was or formed, its facing point anywhere through an album, or the held row
                   shows, and 2% of it */
                if (worst > (black0 > black1 ? black0 : black1) + CF_VIEW_W / 50) {
                    fprintf(stderr, "enter_frames: theme %d dir %d start %d at %d/%d: %d px of the horizon black, the row's %d, the held row's %d\n",
                            ti, dir, start, worst_k, steps, worst, black0, black1);
                    assert(0);
                }
            }
        cf_thumb_lean(0);
        close_page();
    }
    #undef ART
    shim_themes[1].cf = fixture;
    classic = 0, square_art = 0;
}

/* ---- Pin each built-in shelf at rest, dark and light, square and rounded art.
   Only moving frames draw the cover coming in at the edge. ---- */
void cf_shelf_still(int still);
static void rest_pinned(void) {
    static const unsigned pinned[3] = { 0x4df84dedu, 0x73df61b1u, 0x4df84dedu };
    static unsigned f[300 * PITCH], art[15][160 * 160];
    const cf_style_t fixture = shim_themes[1].cf;
    for (int i = 0; i < 15; ++i)
        for (int k = 0; k < 160 * 160; ++k) art[i][k % 160 * 160 + k / 160] = 0xff000000u | ((unsigned)(i * 160 * 160 + k) * 2654435761u >> 8 & 0xffffff);
    const unsigned *ring[15];
    for (int j = 0; j < 15; ++j) ring[j] = art[j];
    classic = 1;
    cf_shelf_still(1); /* nothing moving, as coverflow_paint has it */
    for (int ti = 0; ti < 3; ++ti) {
        shim_themes[1].cf = shipped3[ti];
        open_page();
        unsigned hash = 2166136261u;
        for (light = 0; light < 2; ++light)
            for (square_art = 0; square_art < 2; ++square_art) {
                for (unsigned i = 0; i < sizeof f / 4; ++i) f[i] = 0;
                coverflow_render(f, PITCH, 0, ring + 4);
                for (int i = 0; i < shipped3[ti].view_h * PITCH; ++i) hash = (hash ^ f[i]) * 16777619u;
            }
        if (hash != pinned[ti]) fprintf(stderr, "rest_pinned: theme %d 0x%08xu\n", ti, hash);
        assert(hash == pinned[ti]);
        if (ti == 1) { /* the page: a glide's frame on a whole album is a moving one (Classic's fourth
                          sliver drawn), and once it stops the still frame is drawn again */
            static unsigned before[CF_VIEW_H * CF_VIEW_W];
            static int fake_anim[64];
            int canvas[16] = { 0 };
            widget *sl = slide();
            frame_fail = 0, top_window = page, square_art = 1;
            for (int i = 0; i < 30; ++i) coverflow_paint(sl, canvas); /* every texture loaded */
            memcpy(before, shown, sizeof shown);
            *(void **)(sl->raw + SLIDE_ANIMATOR) = fake_anim;
            coverflow_paint(sl, canvas);
            assert(memcmp(before, shown, sizeof shown));
            *(void **)(sl->raw + SLIDE_ANIMATOR) = 0;
            coverflow_paint(sl, canvas);
            assert(!memcmp(before, shown, sizeof shown));
            top_window = 0, square_art = 0;
            cf_shelf_still(1); /* the page's own render leaves it moving */
        }
        close_page();
    }
    light = 0, square_art = 0, classic = 0;
    cf_shelf_still(0);
    shim_themes[1].cf = fixture;
}

/* ---- A cover comes onto the screen already drawn: in each built-in theme, dark and light, square
   and rounded art, at rest, in the row at speed (slow and fast, either way) and in the held row (at
   the theme's row_out, and at the smallest tools/theme.py takes, CF_WIDE covers on the screen),
   every cover any of which is on the screen is at its own brightness (bright2 or more: no fading at
   the screen's edge), and as the covers slide an eighth of an album a frame (a quarter in the other looks), the window drops a
   cover only once it shows nothing in the frame, and gains one only while it still shows nothing:
   none appears or disappears while any of it shows, but in Light Mode, where one the window drops
   at the screen's edge can still move the paper there by up to 2 levels (the dark frame's black
   shows nothing of it). (Into letters, enter_frames checks the same as the entry runs.) ---- */
int cf_pose_bright(int t);
void cf_frame_quad(int frac, int a, int *out);
static unsigned edge_art[64][160 * 160];
/* The frame at frac with the window's middle at album mid, each album its own art, less album gone */
static void edge_frame(unsigned *f, int frac, int mid, int gone) {
    const unsigned *ring[15];
    for (int j = -7; j <= 7; ++j) ring[j + 7] = mid + j == gone ? 0 : edge_art[((mid + j) % 64 + 64) % 64];
    coverflow_render(f, PITCH, frac, ring + 4);
}
static int edge_levels(const unsigned *a, const unsigned *b, int h) { /* the most h rows differ by, a channel */
    int m = 0;
    for (int i = 0; i < h * PITCH; ++i)
        for (int k = 0, d; k < 24; k += 8) d = abs((int)(a[i] >> k & 255) - (int)(b[i] >> k & 255)), m = d > m ? d : m;
    return m;
}
static void edge_drawn(void) {
    static unsigned f[300 * PITCH], last[300 * PITCH], g[300 * PITCH];
    static const float leads[] = { 0, .05f, .3f, 1, 2, 3.2f, 5 };
    static const int row_out_min[3] = CF_ROW_OUT_MIN; /* tools/theme.py's, each theme's */
    const cf_style_t fixture = shim_themes[1].cf;
    for (int i = 0; i < 64; ++i)
        for (int k = 0; k < 160 * 160; ++k) edge_art[i][k % 160 * 160 + k / 160] = 0xff000000u | ((unsigned)(i * 160 * 160 + k) * 2654435761u >> 8 & 0xffffff);
    square_art = 1, classic = 1;
    for (int ti = 0; ti < 3; ++ti) {
        shim_themes[1].cf = shipped3[ti];
        open_page(); /* cf_restyle's */
        const cf_style_t *cs = &shim_themes[1].cf;
        for (int t = 2 * ONE; t <= 15 * ONE / 2; t += ONE / 16) assert(cf_pose_bright(t) == cs->bright2);
        for (int v = 0; v < 2 * 9; ++v) /* each c dark with square art, and by turns dark rounded, light square or light rounded */
            for (int dir = -1, c = v % 9; dir <= 1; dir += 2) { /* c 0: at rest; 1-6: the row at speed at leads[c]; 7, 8: held, 8 at row_out_min */
                int look = v < 9 ? 1 : c % 3 ? 1 + c % 3 : 0; /* light << 1 | square */
                light = look >> 1, square_art = look & 1;
                shim_themes[1].cf.row_out = c == 8 ? row_out_min[ti] : shipped3[ti].row_out;
                if (c < 7) cf_thumb_enter(0, 0, 0), cf_thumb_lead(c ? dir * leads[c] : -1);
                else hold_formed(-dir), cf_thumb_enter(-dir, 0, 0);
                /* half an album on from one cover is half an album back from the next: no cover cut
                   where the window or the shelf's reach ends */
                edge_frame(f, ONE / 2, cf_frame_window(ONE / 2), 1 << 30);
                edge_frame(g, -ONE / 2, 1 + cf_frame_window(-ONE / 2), 1 << 30);
                assert(!memcmp(f, g, cs->view_h * PITCH * sizeof *g));
                int last_at = 0, last_mid = 0, last_frac = 0;
                for (int s = 0; s <= 48; s += look == 1 ? 2 : 4) { /* three albums the spin's way */
                    float p = (float)(dir * s) / 16;
                    int at = (int)floorf(p + .5f), frac = (int)((p - (float)at) * ONE), q[15][6], n = cf_frame_quads(frac, q);
                    int mid = at + cf_frame_window(frac);
                    for (int i = 0; c && i < n; ++i)
                        if (quad_cols(q[i]) && q[i][5] < cs->bright2) {
                            fprintf(stderr, "edge_drawn: theme %d light %d square %d case %d dir %d at %d: album %d on the screen at %d\n",
                                    ti, light, square_art, c, dir, s, q[i][0], q[i][5]);
                            assert(0);
                        }
                    edge_frame(f, frac, mid, 1 << 30);
                    /* a cover joining or leaving the window: off the screen in the frame without it,
                       or adding nothing to the frame with it (behind nearer covers) */
                    for (int pass = 0; s && pass < 2; ++pass)
                        for (int a = (pass ? mid : last_mid) - 7; a <= (pass ? mid : last_mid) + 7; ++a) {
                            int out[6];
                            if (abs(a - (pass ? last_mid : mid)) <= 7) continue;
                            cf_frame_quad(pass ? last_frac : frac, a - (pass ? last_at : at), out);
                            if (!quad_cols(out)) continue;
                            edge_frame(g, pass ? frac : last_frac, pass ? mid : last_mid, a);
                            if (edge_levels(pass ? f : last, g, cs->view_h) > (light ? 2 : 0)) { /* the frame's rows */
                                fprintf(stderr, "edge_drawn: theme %d light %d square %d case %d dir %d at %d: album %d %s the window showing\n",
                                        ti, light, square_art, c, dir, s, a, pass ? "joins" : "leaves");
                                assert(0);
                            }
                        }
                    memcpy(last, f, sizeof last), last_at = at, last_mid = mid, last_frac = frac;
                }
            }
        light = 0, shim_themes[1].cf.row_out = shipped3[ti].row_out;
        /* The shelf moving, a tenth to nine tenths (odd) of a touch glide's or a step's album either way:
           both edges' covers whole, each side shows as many covers in their bodies (reflections out
           of the frame, reflect_top 0; rounded corners) as the other, give or take the one the
           geometry adds; and it draws its whole ring (shelf_draws): every cover any of which is on
           the screen changes the frame. */
        shim_themes[1].cf.reflect_top = 0, square_art = 0;
        cf_thumb_enter(0, 0, 0), cf_thumb_lead(-1);
        for (int dir = -1; dir <= 1; dir += 2)
            for (int s = 1; s <= 9; s += 2) {
                float p = (float)(dir * s) / 10;
                int at = (int)floorf(p + .5f), frac = (int)((p - (float)at) * ONE), side[2] = { 0, 0 };
                edge_frame(f, frac, at, 1 << 30);
                int q[15][6];
                for (int a = at - 7; a <= at + 7; ++a) cf_frame_quad(frac, a - at, q[a - at + 7]);
                for (int a = at - 7; a <= at + 7; ++a) {
                    int shows, bare = 0; /* its columns on the screen that no nearer cover's quad reaches */
                    edge_frame(g, frac, at, a);
                    side[(float)a > p] += shows = memcmp(f, g, cs->view_h * PITCH * sizeof *g) != 0;
                    for (int x = 0, m; x < CF_VIEW_W; ++x) {
                        int in = (m = (2 * x + 1 - 2 * CF_CX) * 8) >= q[a - at + 7][1] && m < q[a - at + 7][2];
                        for (int b = at - 7; in && b <= at + 7; ++b)
                            in = b == a || fabsf(b - p) > fabsf(a - p) || m < q[b - at + 7][1] || m >= q[b - at + 7][2];
                        bare += in;
                    }
                    if (bare && !shows) {
                        fprintf(stderr, "edge_drawn: theme %d dir %d at %d/10: album %d not drawn, %d columns bare\n", ti, dir, s, a, bare);
                        assert(0);
                    }
                }
                if (abs(side[0] - side[1]) > 1 || side[0] < 3 || side[1] < 3) {
                    fprintf(stderr, "edge_drawn: theme %d dir %d at %d/10: %d covers show left, %d right\n", ti, dir, s, side[0], side[1]);
                    assert(0);
                }
            }
        shim_themes[1].cf = shipped3[ti], square_art = 1;
        cf_thumb_enter(0, 0, 0), cf_thumb_lead(-1), cf_thumb_lean(0);
        edge_frame(f, 0, 0, 1 << 30); /* cf_corners' table square again (the flip's frames draw with it) */
        close_page();
    }
    shim_themes[1].cf = fixture;
    classic = 0, square_art = 0;
}

/* ---- Classic's thumb on the shipped numbers (theme.xml's coverflow.shelf): the cap at every
   sensitivity, the letters after the dwell and back, and a long spin's landing. ---- */
static int initial_of(int i) { char c = names[i][0]; return c >= 'a' && c <= 'z' ? c - 32 : c; }
/* Going by letters, where the row is going: the goal's album, a letter's first; the row's place,
   unwrapped from last; the row there, the thumb still; a letter's step. */
#define TARGET() ((((*index + (int)lroundf(th[T_GOAL])) % n) + n) % n)
#define FIRST(a) ((a) == 0 || initial_of(a) != initial_of((a) - 1))
static float th_at(int *index, int n, float *last) { /* the row's place, unwrapped from last */
    float d = (float)*index + th[T_POS] - *last;
    return *last += d - (float)n * floorf(d / (float)n + .5f);
}
static void th_arrive(void) { /* the thumb still, till the row is there */
    for (int i = 0; i < 300 && th[T_POS] != th[T_GOAL]; ++i) th_pass(0, 17);
    assert(th[T_POS] == th[T_GOAL]);
}
static int th_step(int dir) { /* one letter on (1) or back (-1): under one's travel a pass */
    int was = letters, r = 0;
    for (int i = 0; i < 8 && letters == was; ++i) r |= th_pass(-10 * dir, 17);
    assert(letters == was + 1);
    return r;
}
static void thumb_shipped(void) {
    const cf_style_t fixture = shim_themes[1].cf;
    shim_themes[1].cf = shipped;
    shim_themes[1].cf.jump_ticks = 0; /* letters off for the cap: its spin outlasts jump_ms */
    open_classic();
    widget *s = slide(), *covers_view = &w[s->parent];
    int n = s->nkids, *index = (int *)(s->raw + SLIDE_INDEX);
    top_window = page;
    th_pass(0, 17);
    assert(wheel_raw == 2);
    #define AT() ((float)*index + th[T_GOAL]) /* the goal in albums, wherever SLIDE_INDEX is */

    /* The cap: top_speed albums a second at every Wheel Sensitivity, whatever the thumb does past it
       (th_spin's ticks are 50%'s: 100 is 400 ticks/s at 200%, 57 albums/s uncapped). No letters. */
    static const int pcts[] = { 50, 100, 200 };
    for (int k = 0; k < 3; ++k) {
        test_wheel_pct = pcts[k];
        int letters0 = letters;
        th_down();
        th_spin(100, 340);
        float from = AT(), peak = 0;
        for (int i = 0; i < 15; ++i) {
            th_spin(100, 17);
            peak = fabsf(th[T_VEL]) > peak ? fabsf(th[T_VEL]) : peak;
        }
        float moved = AT() - from;
        moved -= (float)n * floorf(moved / (float)n + .5f);
        moved = moved < 0 ? moved + (float)n : moved; /* a small library wraps */
        assert(moved > 20 * .255f * .9f && moved < 20 * .255f * 1.05f);
        assert(peak < .0205f); /* albums a ms */
        assert(letters == letters0);
        th_rest();
    }
    test_wheel_pct = 50;
    /* big_jump_ms 0: letters at big_jump_at at once, and never from a slow turn */
    close_page();
    shim_themes[1].cf = shipped, shim_themes[1].cf.big_jump_ms = 0;
    open_page();
    top_window = page;
    th_pass(0, 17);
    th_down();
    for (int i = 0; i < 40; ++i) th_spin(10, 17);
    assert(!th[T_JUMP]);
    for (int i = 0; i < 40 && !th[T_JUMP]; ++i) th_spin(150, 17);
    assert(th[T_JUMP]);
    th_rest();
    close_page();
    shim_themes[1].cf = shipped;
    open_page();
    s = slide(), covers_view = &w[s->parent], n = s->nkids, index = (int *)(s->raw + SLIDE_INDEX);
    top_window = page;
    th_pass(0, 17);

    /* At big_jump_at for big_jump_ms, letters: the first carries the row on to its letter's first
       album, each after sends it there, its letter shown; on in the album order, one a jump_ticks of
       travel. */
    th_down();
    int letters0 = letters, t = 0, prev = -1, spread = 0, canvas[16] = { 0 }, tail = albums - 1;
    while (tail && initial_of(tail - 1) == initial_of(tail)) --tail; /* the last letter's first album */
    while (letters == letters0 && t < 2000) th_spin(150, 17), t += 17;
    /* the rate rising to big_jump_at, the entry at CF_ENTER_SPEED or more */
    assert(t >= shipped.big_jump_ms && t <= shipped.big_jump_ms + 100 + shipped.enter_albums * 1000 / CF_ENTER_SPEED);
    for (int i = 0; i < 30 && prev != tail; ++i) {
        int was = letters;
        if (i) th_spin(150, 17);
        if (letters == was && i) continue;
        /* the first: the row short of it, going on at the entry's speed, the caption the row's album */
        assert(th[T_LEAD] == 0 && th[T_ON] && (i || (th[T_POS] < 0 && th[T_VEL] > 0 && th[T_GOAL] == 0 &&
                                                     CAPTION(((*index + (int)floorf(th[T_POS] + .5f)) % n + n) % n))));
        assert(FIRST(TARGET()) && letter_shown == (unsigned)initial_of(TARGET()) && letter_held);
        assert(prev < 0 || TARGET() > prev); /* forward, to the last letter */
        prev = TARGET();
        /* a frame's loads end within FX_BUDGET_MS, a decode 6 ms as on the device: one, a second
           would run past it; the poll asks for frames until done */
        int l0 = loads;
        decode_ms = 6;
        for (int f = 0; f < 10; ++f) {
            int l1 = loads;
            coverflow_paint(s, canvas);
            assert(loads - l1 <= 1);
        }
        decode_ms = 0;
        spread += loads - l0 > 2;
    }
    assert(spread);
    assert(letters >= letters0 + 3);
    /* Past the last letter, round to the first, as the albums wrap: its first album, its letter and
       a click, as any step. */
    assert(prev == tail);
    int r = 0, at_last = letters;
    for (int i = 0; i < 20 && TARGET() == prev; ++i) r |= th_pass(-30, 17);
    assert(TARGET() == 0 && r & 4 /* THUMB_CLICK */ && letters == at_last + 1 && letter_held &&
           letter_shown == (unsigned)initial_of(0));
    th_arrive();
    assert(*index == 0 && CAPTION(0));
    /* Once in, letters while the thumb turns from fast_at, back here: a re-grip (a still moment,
       then a slow turn) keeps them, no album moving, and the cap's speed again goes on at once, no
       second dwell. */
    #define LANDED() (FIRST(TARGET()) && th[T_GOAL] == roundf(th[T_GOAL]) && letter_shown == (unsigned)initial_of(TARGET()))
    int was = letters;
    th_spin(0, 34);
    for (int i = 0; i < 8; ++i) th_spin(-50, 17), assert(LANDED());
    assert(letters > was);
    was = letters;
    th_spin(-150, 102);
    assert(letters >= was + 2 && LANDED());
    /* A moderate turn on (40 ticks/s, under half the cap's) reads them: one each jump_ticks, each
       landed on its letter's first album. */
    th_spin(40, 102); /* the rate falls to it in rate_down */
    was = letters;
    for (int i = 0; i < 17; ++i) {
        int before = letters;
        th_spin(40, 17);
        assert(letters - before <= 1 && (letters == before || LANDED()));
    }
    int read = 40 * 17 * 17 / 1000 / shipped.jump_ticks;
    assert(letters >= was + read - 1 && letters <= was + read + 1);
    /* Under fast_at, the thumb still down: letters still, never albums under the thumb. */
    th_spin(15, 102);
    int jumped = letters;
    for (int i = 0; i < 36; ++i) th_spin(15, 17), assert(th[T_JUMP] && LANDED());
    assert(letters > jumped);
    int from = TARGET();
    th_rest();
    assert(*index == from && CAPTION(*index) && !*(int *)(s->raw + SLIDE_OFFSET) && !letter_held);
    jumped = letters;
    /* A lift in letters lands on the letter shown, its first album. */
    th_down();
    for (t = 0; letters == jumped && t < 2000; t += 17) th_spin(-150, 17);
    for (t = 0, was = letters; letters == was && t < 2000; t += 17) th_spin(-150, 17);
    assert(letters != was);
    from = TARGET();
    assert(LANDED() && letter_shown == (unsigned)initial_of(from));
    th_rest();
    assert(*index == from && !*(int *)(s->raw + SLIDE_OFFSET));
    jumped = letters;
    #undef LANDED
    /* A pass a ms after the last moves the goal as one a frame long: the same ticks, as far. */
    float by[2];
    for (int k = 0; k < 2; ++k) {
        th_down();
        for (int i = 0; i < 20; ++i) th_pass(-10, 16);
        float a = AT();
        th_pass(-10, k ? 1 : 16);
        by[k] = AT() - a;
        th_rest();
    }
    assert(by[0] > .1f && fabsf(by[0] - by[1]) < 1e-4f && letters == jumped);

    /* Over 2000 albums with letters off, then a lift: SLIDE_INDEX takes the whole albums, so the
       follower's numbers stay small and it lands exactly, on the album named. */
    shim_themes[1].cf.jump_ticks = 0;
    cf_frame_window(0); /* cf_restyle's */
    th_down();
    float went = 0, last = AT(), most = 0;
    for (int i = 0; i < 7600; ++i) {
        th_spin(70, 17);
        float d = AT() - last;
        went += d - (float)n * floorf(d / (float)n + .5f);
        last = AT();
        most = fabsf(th[T_GOAL]) > most ? fabsf(th[T_GOAL]) : most;
    }
    assert(went > 2000 && most < 70 && letters == jumped);
    char named[64];
    snprintf(named, sizeof named, "%s", album_caption(covers_view));
    th_rest();
    assert(!strcmp(album_caption(covers_view), named) && CAPTION(*index));
    assert(!*(int *)(s->raw + SLIDE_OFFSET) && th[T_POS] == 0 && th[T_GOAL] == 0);
    /* Turned back over 64 albums, the numbers stay small too, and it lands on the album named. */
    th_down();
    went = 0, last = AT(), most = 0;
    for (int i = 0; i < 800; ++i) {
        th_spin(-70, 17);
        float d = AT() - last;
        went += d - (float)n * floorf(d / (float)n + .5f);
        last = AT();
        most = fabsf(th[T_GOAL]) > most ? fabsf(th[T_GOAL]) : most;
    }
    assert(went < -100 && most < 70 && letters == jumped);
    snprintf(named, sizeof named, "%s", album_caption(covers_view));
    th_rest();
    assert(!strcmp(album_caption(covers_view), named) && CAPTION(*index));
    shim_themes[1].cf = shipped;
    cf_frame_window(0);

    /* Under big_jump_at, however long: albums, never letters. That is a spin from jump_at up to
       under big_jump_at, held far past jump_ms: Fast Navigation off, it goes by
       letters (on, a false start costs till the lift, so it takes a faster spin). */
    int l0 = letters;
    const float under[] = { 30, shipped.jump_at + 8, shipped.big_jump_at - 5 };
    for (int k = 0; k < 3; ++k) {
        th_down();
        th_spin(under[k], 2000);
        assert(letters == l0 && !th[T_JUMP]);
        th_rest();
    }
    close_page();
    big_library = 0;
    open_page();
    s = slide(), index = (int *)(s->raw + SLIDE_INDEX);
    top_window = page;
    th_pass(0, 17);
    for (int k = 1; k < 3; ++k) {
        th_down();
        th_spin(under[k], shipped.jump_ms + 600);
        assert(letters > l0 && !th[T_JUMP]);
        th_rest();
        l0 = letters;
    }
    close_page();
    big_library = 1;
    open_page();
    s = slide(), index = (int *)(s->raw + SLIDE_INDEX);
    top_window = page;
    th_pass(0, 17);
    /* At big_jump_at, letters after big_jump_ms, not a pass sooner nor much later. */
    th_down();
    int tl = 0, at = -1;
    while (!th[T_JUMP] && tl < 2000) {
        th_spin(150, 17), tl += 17;
        if (at < 0 && th[T_RATE] >= shipped.big_jump_at) at = tl;
    }
    assert(th[T_JUMP] && at > 0 && tl - at >= shipped.big_jump_ms - 17 && tl - at <= shipped.big_jump_ms + 17);
    th_rest();
    /* A re-grip's dip under big_jump_at, still over fast_at, drains the dwell rather than dropping
       it: letters come before a dwell started again after the dip would bring them. */
    l0 = letters;
    th_down();
    tl = 0;
    th_spin(150, 204), tl += 204;
    th_spin(28, 102), tl += 102; /* the rate falls under big_jump_at in about 50 ms */
    assert(letters == l0 && !th[T_JUMP]);
    while (!th[T_JUMP] && tl < 2000) th_spin(150, 17), tl += 17; /* letters begun: the entry */
    assert(th[T_JUMP] && tl < 204 + 102 + shipped.big_jump_ms);
    th_rest();

    leave_page();
    shim_themes[1].cf = fixture;
    #undef AT
}

/* ---- Fast Navigation off's letters (Classic's shipped
   numbers): after the dwell the covers flow on and each letter is named on the moving row,
   jump_pace apart, shown for LETTER_MS; slowing, turning back or a lift ends them. No held row, no
   entry or fold, no letters' slots or loader. ---- */
int cf_fx_letters(void);
static int first_of_letter(int i) { return i >= 0 && (!i || initial_of(i) != initial_of(i - 1)); }
/* The first album of the letter after (dir 1) or before i's, round the ends. */
static int next_letter(int i, int n, int dir) {
    int j = i;
    do j = (j + dir + n) % n; while (initial_of(j) == initial_of(i));
    while (dir < 0 && !first_of_letter(j)) --j;
    return j;
}
static int named_album(widget *covers_view, int n) {
    int i = 0;
    while (i < n && strcmp(album_caption(covers_view), names[i])) ++i;
    return i < n ? i : -1;
}
static void letters_176(void) {
    const cf_style_t fixture = shim_themes[1].cf;
    shim_themes[1].cf = shipped;
    big_library = 0;
    open_classic();
    widget *s = slide(), *covers_view = &w[s->parent];
    int n = s->nkids, *index = (int *)(s->raw + SLIDE_INDEX);
    top_window = page;
    th_pass(0, 17);
    #define AT() ((float)*index + th[T_GOAL]) /* the goal in albums, wherever SLIDE_INDEX is */
    /* none of Fast Navigation's: no held row, entry or fold, no letters' slots or loader */
    #define PLAIN() (!th[T_JUMP] && !th[T_LEAN] && !th[T_ENTER] && !th[T_FOLD] && !letter_held && !cf_fx_letters())

    /* At jump_at for jump_ms, letters: each names a letter's first album, its letter shown, and no
       geometry moves at one: the goal goes on by this pass's share and the covers keep moving. Each
       letter in turn, however far the covers have gone since the last, one a jump_ticks of travel. */
    th_down();
    int letters0 = letters, t = 0, spread = 0, letter_at = 0, canvas[16] = { 0 }, twos = 0, arched = 0;
    while (letters == letters0 && t < 2000) th_spin(150, 17), t += 17;
    assert(t >= shipped.jump_ms && t <= shipped.jump_ms + 300);
    for (int i = 0; i < 30; ++i) {
        int was = letters;
        float goal = th[T_GOAL];
        if (i) th_spin(150, 17);
        if (letters == was && i) continue;
        float went = th[T_GOAL] - goal;
        assert(th[T_ON] && th[T_VEL] > .005f && (!i || fabsf(went) > 32 || (went > 0 && went < .5f)));
        int at = named_album(covers_view, n);
        assert(first_of_letter(at) || !letter_shown);
        assert(!letter_shown || letter_shown == (unsigned)initial_of(at));
        assert(!i || at == next_letter(letter_at, n, 1));
        letter_at = at;
        /* The loads: FX_DECODES (two) a frame, whatever a decode takes (6 ms here, as on the
           device); the poll asks for frames until done */
        int l0 = loads;
        decode_ms = 6;
        for (int f = 0; f < 10; ++f) {
            int l1 = loads;
            coverflow_paint(s, canvas);
            assert(loads - l1 <= 2 && PLAIN());
            twos += loads - l1 == 2;
        }
        decode_ms = 0;
        /* and the window round the facing cover, the one in the middle: the arch has no facing
           point ahead of the covers, and it stays formed through a letter */
        assert(!th[T_LEAD] && !cf_frame_window(0));
        arched += th[T_ARCH] > .9f;
        spread += loads - l0 > 2;
    }
    assert(spread && twos && arched);
    assert(letters >= letters0 + 3);
    /* However hard the spin, a steady beat: jump_pace apart. */
    int beat = letters;
    th_spin(150, 1700);
    assert(letters - beat >= 1700 / shipped.jump_pace - 2 && letters - beat <= 1700 / shipped.jump_pace);
    /* Once in, letters while the thumb turns on from fast_at: a still moment then a slower turn keep
       them, and the cap's speed again goes on at once, no second dwell. */
    int was = letters;
    th_spin(0, 34);
    th_spin(50, 136);
    assert(letters > was);
    was = letters;
    th_spin(150, 340);
    assert(letters >= was + 2);
    /* A lift shorter than a letter shows keeps them: the next spin goes on from there, no dwell. */
    wheel_held = 0;
    th_spin(0, 170);
    th_down();
    was = letters;
    th_spin(150, 170);
    assert(letters > was);
    /* A moderate turn (30 ticks/s) reads them: one each jump_ticks. */
    th_spin(30, 102); /* the rate falls to it in rate_down */
    was = letters;
    th_spin(30, 1003);
    assert(letters >= was + 30 / shipped.jump_ticks - 2 && letters <= was + 30 / shipped.jump_ticks + 1);
    /* Under fast_at: album by album again under the thumb, with nothing thrown back. */
    th_spin(10, 102);
    int jumped = letters;
    float on = AT();
    th_spin(10, 600);
    on = AT() - on;
    on -= (float)n * floorf(on / (float)n + .5f);
    assert(letters == jumped && on > .3f && on < 3 && PLAIN());
    th_rest();
    assert(CAPTION(*index) && !*(int *)(s->raw + SLIDE_OFFSET));
    /* A lift in letters lands on the letter shown, its first album, however far the covers had
       flowed on from it. */
    th_down();
    for (t = 0; letters == jumped && t < 2000; t += 17) th_spin(150, 17);
    for (was = letters; letters == was;) th_spin(150, 17);
    unsigned shown = letter_shown;
    th_spin(150, 85);
    assert(letters == was + 1 && shown);
    th_rest();
    assert(first_of_letter(*index) && (unsigned)initial_of(*index) == shown && !*(int *)(s->raw + SLIDE_OFFSET));
    assert(PLAIN());

    /* Under jump_at, however long: albums, never letters. */
    th_down();
    int l0 = letters;
    th_spin(28, 2000);
    assert(letters == l0);
    th_rest();
    /* A re-grip's dip under jump_at takes its own ms off the dwell rather than dropping it: letters
       come before a dwell started again after the dip would bring them. */
    th_down();
    int tl = 0;
    th_spin(150, 255), tl += 255;
    th_spin(25, 204), tl += 204;
    assert(letters == l0);
    while (letters == l0 && tl < 2000) th_spin(150, 17), tl += 17;
    assert(letters > l0 && tl < 255 + 204 + shipped.jump_ms);
    th_rest();
    /* A lift just short of the dwell starts no letters: the rate's fall after it isn't a spin. */
    th_down();
    l0 = letters;
    th_spin(150, shipped.jump_ms - 34);
    assert(letters == l0);
    wheel_held = 0;
    th_spin(0, 170);
    assert(letters == l0);
    th_rest();
    /* A letter earned before a lift, waiting on its beat, doesn't fire after it: the lift lands on
       the letter shown. */
    th_down();
    for (was = letters; letters == was;) th_spin(150, 17);
    for (was = letters; letters == was;) th_spin(150, 17);
    th_spin(150, 68);
    was = letters;
    unsigned earned = letter_shown;
    wheel_held = 0;
    th_spin(0, 340);
    assert(letters == was);
    th_rest();
    assert(first_of_letter(*index) && (unsigned)initial_of(*index) == earned);
    /* A creeping thumb on the quick loop of a page not repainting, a unit in twelve 8 ms passes, is a
       slow thumb: albums again, under it. */
    th_down();
    for (was = letters; letters == was;) th_spin(150, 17);
    was = letters;
    th_pass(-1, 8);
    for (int k = 0; k < 11; ++k) th_pass(0, 8);
    th_pass(-1, 8);
    for (int k = 0; k < 11; ++k) th_pass(0, 8);
    float at = AT();
    for (int i = 0; i < 40; ++i) {
        th_pass(-1, 8);
        for (int k = 0; k < 11; ++k) th_pass(0, 8);
    }
    float crept = AT() - at;
    crept -= (float)n * floorf(crept / (float)n + .5f);
    assert(letters == was && crept > .5f);
    th_rest();
    /* A lift with the covers at rest stays where they are: no change of pictures on a still row. */
    th_down();
    for (was = letters; letters == was;) th_spin(150, 17);
    th_spin(30, 1207); /* long enough for the lag of the spin to go */
    for (was = letters; letters == was;) th_spin(30, 17);
    th_spin(30, 153); /* most of an album on from the letter's */
    th_spin(0, 238);
    assert(fabsf(th[T_VEL]) < .004f);
    int still = ((int)floorf(AT() + .5f) % n + n) % n;
    th_rest();
    assert(*index == still);
    /* Nor does a re-grip onto a still row: the letter it had earned waits for the covers to move. */
    th_down();
    for (was = letters; letters == was;) th_spin(150, 17);
    th_spin(40, 1207);
    for (was = letters; letters == was;) th_spin(40, 17);
    th_spin(40, 102);
    wheel_held = 0;
    th_spin(0, 204);
    wheel_held = 1;
    th_spin(0, 51);
    assert(fabsf(th[T_VEL]) < .004f);
    was = letters;
    th_pass(-6, 17);
    assert(letters == was);
    th_rest();

    /* Turned back too: the covers leave a letter's first album at once, going that way. Round the
       start to the last letter. */
    th_down();
    for (was = letters; letters == was;) th_spin(-150, 17);
    letter_at = named_album(covers_view, n);
    for (int i = 0; i < 12; ++i) {
        for (was = letters; letters == was;) th_spin(-150, 17);
        int at = named_album(covers_view, n);
        assert(at == next_letter(letter_at, n, -1) && first_of_letter(at) && letter_shown == (unsigned)initial_of(at));
        letter_at = at;
    }
    th_rest();
    assert(PLAIN());

    /* Every album under one initial, from a letter past the first album on: the next letter names
       that one, and there is no letter after it, so none is named again. The covers flow on round,
       and a lift lands on it. */
    th_down();
    int named = 0;
    for (t = 0; !named && t < 3000; t += 17) {
        was = letters;
        th_spin(150, 17);
        if (letters != was) named = named_album(covers_view, n);
    }
    assert(named > 0);
    char first[sizeof names / sizeof names[0]];
    for (int i = 0; i < n; ++i) first[i] = names[i][0], names[i][0] = 'M';
    for (was = letters, t = 0; letters == was && t < 2000; t += 17) th_spin(150, 17);
    assert(letters == was + 1 && letter_shown == 'M' && !named_album(covers_view, n));
    was = letters;
    th_spin(150, 1700);
    assert(letters == was && th[T_VEL] > .005f);
    th_rest();
    assert(*index == 0 && PLAIN());
    for (int i = 0; i < n; ++i) names[i][0] = first[i];

    leave_page();
    shim_themes[1].cf = fixture;
    big_library = 1;
    #undef PLAIN
    #undef AT
}

/* ---- The arch (#329's), as shipped, Fast Navigation off: at speed the covers within arch_span of
   the middle are at the side covers' depth, none nearer the eye, each turned more the farther out;
   their places across and everything arch_span out are the shelf's; unformed, the shelf's own pose.
   The follower: no arch at a turn a second or from a step of one album, formed at two turns a
   second, gone by the landing, and none with Fast Navigation on, which keeps the row at speed. ---- */
void cf_thumb_arch(float arch), cf_arch_pose(int t, float arch, int *out);
static void arch(void) {
    static unsigned f[300 * PITCH];
    const cf_style_t fixture = shim_themes[1].cf;
    const unsigned *wide[15], **ring = flat_ring(wide);
    classic = 1, frame_fail = 0, square_art = 1, pressed = 0, big_library = 0;
    for (int ti = 0; ti < 3; ++ti) {
        const cf_style_t *cs = &shim_themes[1].cf;
        shim_themes[1].cf = shipped3[ti];
        open_page();
        int span = cs->arch_span * ONE / 100, sine = 0;
        assert(span >= ONE && cs->arch_full > cs->arch_at && cs->arch_tau && cs->swing == 2);
        for (int t = 0; t <= 7 * ONE; t += ONE / 16) {
            int rest[5], half[5], full[5], side = 16 * cs->z1 + (t > ONE ? cs->zs * (t - ONE) >> 12 : 0);
            cf_arch_pose(t, 0, rest), cf_arch_pose(t, .5f, half), cf_arch_pose(t, 1, full);
            assert(rest[1] == cf_path_x(t, 80 * 16) && rest[2] == cf_path_x(t, -80 * 16));
            assert(full[4] == rest[4] && half[4] == rest[4]); /* its place across */
            if (t >= span) { /* out of the arch: the shelf's */
                assert(!memcmp(full, rest, sizeof rest) && !memcmp(half, rest, sizeof rest));
                continue;
            }
            assert(abs(full[0] - side) <= 1 && half[0] >= rest[0] && half[0] <= full[0]); /* back, none forward */
            assert(full[3] >= sine && full[3] <= rest[3] && half[3] >= full[3] && half[3] <= rest[3]);
            assert(t || !full[3]); /* the middle one still faces the eye */
            sine = full[3];
        }
        assert(sine > 60000); /* turning on into the shelf's tilt */
        /* The frame: the middle cover as tall as a side cover's plane makes it, on the horizon. */
        cf_thumb_arch(1);
        coverflow_render(f, PITCH, 0, ring);
        cf_thumb_arch(0);
        int h = 160 * cs->eye / (cs->eye + cs->z1), top = cs->top + (160 - h) * cs->horizon / 100;
        assert(abs(col_top(f, CF_CX) - top) <= 1 && slot_of(f[(top + h / 2) * PITCH + CF_CX]) == 3);
        close_page();
    }
    shim_themes[1].cf = shipped3[1];
    open_page();
    widget *s = slide();
    int *offset = (int *)(s->raw + SLIDE_OFFSET);
    top_window = page;
    th_pass(0, 17);
    th_down();
    for (int i = 0; i < 60; ++i) th_spin(36, 17), assert(!th[T_ARCH] && !th[T_LEAD]); /* a turn a second */
    float peak = 0;
    for (int i = 0; i < 60; ++i) { /* two: no facing point ahead of the covers, they bend where they are */
        th_spin(72, 17);
        assert(!th[T_LEAD] && !cf_frame_window(0));
        peak = th[T_ARCH] > peak ? th[T_ARCH] : peak;
    }
    assert(peak > .8f && th[T_ARCH] > .8f && fabsf(th[T_VEL]) > .016f);
    wheel_held = 0; /* the lift: it only relaxes, and is gone before the covers commit */
    for (int i = 0; i < 400 && (i < 8 || th[T_ON]); ++i) {
        float was = th[T_ARCH];
        th_pass(0, 17);
        assert(th[T_ARCH] <= was);
    }
    assert(!th[T_ON] && !th[T_ARCH] && !*offset);
    th_down(); /* an album's travel in one pass: the goal an album on at most, so no arch */
    th_pass(-39, 17);
    for (int i = 0; i < 30; ++i) th_pass(0, 17), assert(!th[T_ARCH]);
    th_rest();
    /* A slow relax, the covers there before it's done: a pass that only relaxes the arch still says
       it moved, so its frame is drawn. */
    shim_themes[1].cf.arch_out = 600;
    cf_frame_window(0); /* cf_restyle's */
    th_down();
    for (int i = 0; i < 60; ++i) th_spin(72, 17);
    wheel_held = 0;
    int alone = 0;
    for (int i = 0; i < 600 && (i < 8 || th[T_ON]); ++i) {
        float was = th[T_ARCH], at = th[T_POS];
        int r = th_pass(0, 17);
        if (th[T_POS] == at && th[T_ARCH] != was) assert(r & 1), ++alone;
    }
    assert(alone > 20 && !th[T_ON] && !th[T_ARCH]);
    shim_themes[1].cf = shipped3[1];
    cf_frame_window(0);
    big_library = 1; /* Fast Navigation: the row at speed, its facing point ahead, and no arch */
    th_down();
    for (int i = 0; i < 60; ++i) th_spin(72, 17), assert(!th[T_ARCH]);
    assert(th[T_LEAD] > 1);
    th_rest();
    leave_page();
    shim_themes[1].cf = fixture;
}

