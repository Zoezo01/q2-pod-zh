/* Letters last until the lift: a slow turn, a still thumb and a turn back keep them, the row leaning
   the way they began, each letter re-centring it on that letter's first album, the letter held. */
static void thumb_letters_held(void) {
    const cf_style_t fixture = shim_themes[1].cf;
    shim_themes[1].cf = shipped;
    open_classic();
    widget *s = slide(), *covers_view = &w[s->parent];
    int n = s->nkids, *index = (int *)(s->raw + SLIDE_INDEX);
    top_window = page;
    th_pass(0, 17);
    /* on its way to a letter's first album, its letter held; there, at rest on it */
    #define GOING() (FIRST(TARGET()) && th[T_GOAL] == roundf(th[T_GOAL]) && letter_shown == (unsigned)initial_of(TARGET()))
    #define LANDED() (th[T_POS] == 0 && th[T_GOAL] == 0 && CAPTION(*index) && FIRST(*index) && \
                      letter_shown == (unsigned)initial_of(*index))
    int end = albums - 1, canvas[16] = { 0 };
    static unsigned wrapped[CF_VIEW_H * CF_VIEW_W];
    while (end && initial_of(end - 1) == initial_of(end)) --end; /* the last letter's first album */
    th_down();
    int was = letters, t = 0;
    while (letters == was && t < 2000) th_spin(150, 17), t += 17;
    /* the first letter: the row going on to its first album from short of it */
    assert(letters > was && th[T_JUMP] && th[T_LEAN] == -1 && letter_held && GOING() && th[T_GOAL] == 0 &&
           th[T_POS] < 0 && FIRST(*index));
    for (t = 0; t < 1000 && TARGET() != end; t += 17) {
        was = letters;
        th_spin(150, 17);
        assert(th[T_JUMP] && th[T_LEAN] == -1 && letter_held && GOING());
    }
    th_arrive();
    /* past the last letter, round to the first's first album, a step like any: a click, its letter */
    assert(*index == end && LANDED());
    int r = 0;
    for (t = 0; t < 1000 && TARGET() == end; t += 17) r |= th_pass(-30, 17);
    assert(TARGET() == 0 && r & 4 /* THUMB_CLICK */ && th[T_JUMP] && th[T_LEAN] == -1 && GOING());
    th_arrive();
    assert(*index == 0 && LANDED());
    /* the held row across the seam: the albums before the first are the last ones, drawn as on any
       landing there (the same frame as a step back onto it, below) */
    for (int f = 0; f < 12; ++f) coverflow_paint(s, canvas);
    memcpy(wrapped, shown, sizeof shown);
    int side[2] = { 0, 0 }; /* drawn either side of the middle: the left, the row's back, about 60% */
    for (int i = 0; i < CF_VIEW_H * CF_VIEW_W; ++i) side[i % CF_VIEW_W >= CF_CX] += shown[i] != shown[0];
    assert(side[1] > 5000 && side[0] * 2 > side[1]); /* blanks past the seam would leave about 12% */
    /* and back from the first, round to the last letter's first album */
    for (r = 0, t = 0; t < 1000 && !TARGET(); t += 17) r |= th_pass(30, 17);
    assert(TARGET() == end && r & 4 && th[T_JUMP] && th[T_LEAN] == -1 && GOING());
    th_arrive();
    assert(*index == end && LANDED());
    /* back: a letter back each jump_ticks, the row still leaning the way letters began */
    int back = 0, last = *index;
    for (t = 0; t < 500; t += 17) {
        was = letters;
        th_spin(-40, 17);
        assert(th[T_JUMP] && th[T_LEAN] == -1 && letter_held);
        if (letters == was) continue;
        assert(GOING() && TARGET() < last);
        ++back, last = TARGET();
    }
    assert(back >= 2);
    /* back to the first letter, a step back onto it: the frame the wrap drew */
    for (t = 0; t < 3000 && TARGET(); t += 17) th_spin(-40, 17);
    th_arrive();
    assert(*index == 0 && LANDED() && th[T_LEAN] == -1);
    for (int f = 0; f < 12; ++f) coverflow_paint(s, canvas);
    assert(!memcmp(wrapped, shown, sizeof shown));
    /* slowly, far under fast_at: on by letters still, one each jump_ticks */
    was = letters;
    th_spin(10, 2000);
    int went = letters - was, want = 2000 * 10 / 1000 / shipped.jump_ticks;
    assert(th[T_JUMP] && th[T_LEAN] == -1 && went >= want - 1 && went <= want + 1 && GOING());
    th_arrive();
    assert(LANDED());
    /* a thumb resting on the wheel, past hold_ms: still letters, the letter still shown */
    was = letters, end = *index;
    for (t = 0; t < shipped.hold_ms + 500; t += 17) th_pass(0, 17);
    assert(th[T_JUMP] && th[T_LEAN] == -1 && letter_held && letters == was && LANDED());
    th_rest();
    assert(*index == end && !letter_held && !th[T_JUMP] && !th[T_LEAN]);
    /* At 200%, a slow turn: never more than a letter a pass. */
    test_wheel_pct = 200;
    th_down();
    for (was = letters, t = 0; letters == was && t < 2000; t += 17) th_spin(150, 17);
    for (t = 0; t < 600; t += 17) {
        was = letters;
        th_spin(-15, 17);
        assert(letters - was <= 1 && th[T_JUMP]);
    }
    th_rest();
    test_wheel_pct = 50;
    /* Every album under one initial: letters, each step on that letter's (the first) album, as the
       wrap comes back round to it. */
    char first[64];
    for (int i = 0; i < albums; ++i) first[i] = names[i][0], names[i][0] = 'M';
    th_down();
    for (was = letters, t = 0; letters == was && t < 2000; t += 17) th_spin(150, 17);
    assert(letters > was && th[T_JUMP]);
    for (t = 0; t < 800; t += 17) th_spin(t < 400 ? 40 : -40, 17), assert(*index == 0 && letter_shown == 'M');
    th_rest();
    for (int i = 0; i < albums; ++i) names[i][0] = first[i];
    #undef LANDED
    #undef GOING
    leave_page();
    shim_themes[1].cf = fixture;
}

/* ---- Each step in letters slides the held row there, through the albums between, on a follower
   slide_ms long: on at once from where it is, never back, never past the letter's first album, the
   caption on the album nearest the middle as it passes, the letter and the one click at the step. A
   step before it arrives goes on from there without stopping; round the seam it goes forward through
   it; a lift lets it arrive, then folds. ---- */
int cf_cover_x(int o, int frac);
static int target_x(int *index, int n, int to) { /* the letter's cover's middle on the screen, 1/16 px */
    int q = (int)floorf(th[T_POS] + .5f), c = ((*index + q) % n + n) % n, o = ((to - c) % n + n + n / 2) % n - n / 2;
    return cf_cover_x(th[T_FOLD] ? 0 : o, (int)((th[T_POS] - (float)q) * ONE));
}
static void letters_slide(void) {
    static unsigned before[CF_VIEW_H * CF_VIEW_W];
    const cf_style_t fixture = shim_themes[1].cf;
    shim_themes[1].cf = shipped;
    float near = (float)shipped.fold_near / 100; /* folding from as far out as it goes: at a speed worth measuring */
    open_classic();
    widget *s = slide(), *covers_view = &w[s->parent];
    int n = s->nkids, *index = (int *)(s->raw + SLIDE_INDEX), canvas[16] = { 0 };
    top_window = page;
    th_pass(0, 17);
    #define WRAP(a) ((((a) % n) + n) % n)
    int tail = albums - 1;
    while (tail && initial_of(tail - 1) == initial_of(tail)) --tail; /* the last letter's first album */
    th_down();
    for (int t = 0; !(th[T_JUMP] && th[T_ENTER] <= 0) && t < 2000; t += 17) th_spin(150, 17);
    /* the first: the row on its way to it from short of it, at the entry's speed */
    assert(th[T_JUMP] && th[T_POS] < 0 && th[T_VEL] > 0 && th[T_GOAL] == 0 && FIRST(*index));
    th_arrive();
    if (*index == tail) th_step(1), th_arrive(); /* not at the seam yet */
    float at = (float)*index, was_at;
    /* (dir, lift): a step on; one back; on to the last letter and round the seam; back round it; a
       step and a lift on the way */
    for (int k = 0; k < 5; ++k) {
        int dir = k == 1 || k == 3 ? -1 : 1;
        if (k == 2) {
            while (TARGET() != tail) th_step(1);
            th_arrive();
            assert(*index == tail);
        }
        int from = *index;
        th_at(index, n, &at);
        int r = th_step(dir), to = TARGET(), passes = 0, clicks = r & 4 ? 1 : 0;
        float goal = at + (float)(dir > 0 ? WRAP(to - from) : -WRAP(from - to)), most = 0;
        assert(r & 4 && FIRST(to) && to != from && letter_held && letter_shown == (unsigned)initial_of(to));
        if (k == 2) assert(to == 0); /* round the seam, forward through it */
        if (k == 3) assert(to == tail);
        float d0 = fabsf(goal - at);
        int xs[3] = { 0, 0, target_x(index, n, to) };
        if (k == 4) wheel_held = 0; /* the lift, on the way */
        while (th[T_JUMP] && passes < 200) {
            was_at = at;
            memcpy(before, shown, sizeof shown);
            clicks += th_pass(0, 17) & 4 ? 1 : 0;
            th_at(index, n, &at);
            float moved = (at - was_at) * (float)dir;
            most = moved > most ? moved : most;
            /* on, never back, never past it, no faster than a follower slide_ms long from rest goes;
               lifted, folding in the pass the row comes within fold_near of it, from there */
            assert(moved >= 0 && (goal - at) * (float)dir >= -1e-4f);
            if (th[T_JUMP]) assert(moved <= d0 * 17 / ((float)shipped.slide_ms * 2.7f) + 1e-3f);
            if (k == 4) assert(th[T_JUMP] ? fabsf(goal - at) > near : fabsf(th[T_FOLD_OFF]) <= near && th[T_FOLD_OFF] != 0);
            xs[0] = xs[1], xs[1] = xs[2], xs[2] = target_x(index, n, to);
            assert(CAPTION(WRAP((int)lroundf(at))) && TARGET() == to);
            if (th[T_POS] == th[T_GOAL] && *index == to) break; /* arrived */
            coverflow_paint(s, canvas);
            if (moved > 1e-3f) assert(memcmp(before, shown, sizeof shown)); /* a frame each pass */
            ++passes;
        }
        assert(clicks == 1 && passes > 3 && most > 0);
        if (k < 4) {
            assert(th[T_JUMP] && *index == to && th[T_POS] == 0 && CAPTION(to) && letter_held);
            continue;
        }
        /* the lift: the fold begins once the row is near, on that letter's first album, and goes on at
           the speed the row had: on the screen the letter's cover moves on as it did, no step */
        assert(th[T_FOLD] && *index == to && !letter_held);
        th_pass(0, 17);
        /* The follower's tail goes at about .63 of its distance a slide_ms (measured, fold_vel against
           the left over), at most fold_near of an album: .63 x .5 x 33 px x 17 ms / 160 ms is about
           1.1 px a pass, so 12/16 px is a speed worth measuring; a fold that stopped would be off by all
           of it, against the 30% and 4/16 px. */
        int was_v = xs[2] - xs[1], v = target_x(index, n, to) - xs[2];
        assert(abs(was_v) > 12 && abs(v - was_v) <= abs(was_v) * 3 / 10 + 4);
        for (int t = 0; t < CF_FOLD_MS + 34 && th[T_ON]; t += 17) th_pass(0, 17);
        assert(!th[T_ON] && *index == to && CAPTION(to) && !*(int *)(s->raw + SLIDE_OFFSET));
    }
    /* A step before the row arrives: on from where it is, at the speed it has, to the letter after the
       one it was going to. */
    th_down();
    for (int t = 0; !(th[T_JUMP] && th[T_ENTER] <= 0) && t < 2000; t += 17) th_spin(150, 17);
    if (*index == tail) th_step(1), th_arrive();
    at = (float)*index;
    th_step(1);
    int first = TARGET();
    for (int i = 0; i < 3; ++i) was_at = at, th_pass(0, 17), th_at(index, n, &at);
    float v0 = th[T_VEL], m0 = at - was_at;
    was_at = at;
    th_step(1);
    th_at(index, n, &at);
    int second = WRAP(first + 1);
    while (!FIRST(second)) second = WRAP(second + 1);
    assert(TARGET() == second && th[T_VEL] * v0 > 0 && at - was_at >= m0 * .9f);
    th_arrive();
    assert(*index == second && th[T_POS] == 0 && CAPTION(second));
    th_rest();
    #undef WRAP
    leave_page();
    shim_themes[1].cf = fixture;
}

/* ---- The lift's hand-off, at fold_near hundredths of an album: the follower goes on till the row is
   within fold_near of the letter's first album, then the fold takes the rest (th.fold_off). Within
   half an album the album nearest the middle, the caption's, is already the letter's, so fold_near
   is at most 50 (a hundredth over folds while the caption still names the album before, and names
   the letter's only from the hand-off); at exactly half an album the two tie. Swept both ways, over
   letters of one album each and of sixty, lifting at every pass of a step's slide: the fold starts
   on the step's letter, its first album, within half an album of it, the caption on it, and lands
   there. In every theme (Classic and Modern take Minimal's by extends) fold_near is the same and at
   most 50, and the sweep reaches a hand-off over a third of an album out. ---- */
static void lift_handoff(void) {
    static char nm[101][32];
    const cf_style_t fixture = shim_themes[1].cf;
    int keep = albums, starts[3] = { keep + 5, keep + 30, keep + 45 }, runs = 0;
    float far = 0;
    for (int t = 0; t < 3; ++t) assert(shipped3[t].fold_near == shipped3[1].fold_near && shipped3[t].fold_near <= 50);
    for (int i = 0; i < 101; ++i) /* 40 letters of one album ('0' to 'W'), one of 60, one of one */
        snprintf(nm[i], 32, "%c lift %03d", i < 40 ? '0' + i : i < 100 ? 'X' : 'Y', i), album(nm[i], 0);
    rescan();
    shim_themes[1].cf = shipped3[1];
    open_classic();
    widget *s = slide(), *covers_view = &w[s->parent];
    int n = s->nkids, *index = (int *)(s->raw + SLIDE_INDEX);
    top_window = page;
    th_pass(0, 17);
    for (int dir = 1; dir >= -1; dir -= 2)
        for (int from = 0; from < 3; ++from)
            for (int lift = 0; lift < 40; ++lift) { /* passes of the slide before the lift */
                slide_menu_set_value(s, starts[from]);
                th_down();
                for (int t = 0; !(th[T_JUMP] && th[T_ENTER] <= 0) && t < 2000; t += 17) th_spin(150 * dir, 17);
                assert(th[T_JUMP] && th[T_ENTER] <= 0);
                th_arrive();
                assert(FIRST(*index));
                th_step(dir);
                int to = TARGET();
                for (int i = 0; i < lift && th[T_POS] != th[T_GOAL]; ++i) th_pass(0, 17);
                wheel_held = 0;
                for (int i = 0; i < 60 && !th[T_FOLD]; ++i) th_pass(0, 17);
                float off = fabsf(th[T_FOLD_OFF]);
                assert(th[T_FOLD] && *index == to && FIRST(to) && CAPTION(to) && off <= .5f);
                far = off > far ? off : far;
                th_rest();
                assert(!th[T_ON] && *index == to && CAPTION(to));
                ++runs;
            }
    assert(runs == 240 && far > 1.f / 3);
    leave_page();
    albums = keep;
    rescan();
    shim_themes[1].cf = fixture;
}

/* ---- Into letters on the wheel, both ways: from the pass letters begin, the row goes on enter_albums
   at the spin's speed (CF_ENTER_SPEED at least), each pass a frame of the entry, no letter yet and
   nothing else moving; the facing point runs on ahead the way the spin goes, the covers behind it
   turned the lean's way, against the spin, and none ahead of it, till the facing cover is off the
   screen. Then, in one pass, the first letter, drawn as the held row, the row going on at the entry's
   speed through its own albums, the rest of the pass's follow on, to the first letter far enough on
   for that follow to land with no overshoot, and none before the one after the caption's album. A
   lift on the way in lets the entry end and the row come near, then folds onto that letter's first
   album. ---- */
static void letters_entry(void) {
    static unsigned before[CF_VIEW_H * CF_VIEW_W];
    const cf_style_t fixture = shim_themes[1].cf;
    shim_themes[1].cf = shipped;
    open_classic();
    widget *s = slide(), *covers_view = &w[s->parent];
    int n = s->nkids, *index = (int *)(s->raw + SLIDE_INDEX), *offset = (int *)(s->raw + SLIDE_OFFSET);
    int canvas[16] = { 0 };
    top_window = page;
    th_pass(0, 17);
    for (int dir = 1; dir >= -1; dir -= 2)
        for (int lift = 0; lift < 2; ++lift) {
            int lean = -dir; /* against the spin: the covers behind the facing cover's turn */
            th_down();
            int was = letters, t = 0, named = -1;
            unsigned letter;
            while (!th[T_JUMP] && t < 2000) th_spin(150 * dir, 17), t += 17;
            for (int a = 0; a < n; ++a) named = CAPTION(a) ? a : named; /* where the wheel had got to */
            float travel = shipped.enter_albums, pos = th[T_POS], lead = th[T_LEAD], speed = fabsf(th[T_VEL]) * 1000, face = 0;
            int q = (int)floorf(pos + .5f), frac = (int)((pos - q) * ONE);
            int face_x = 0;
            float left = 0;
            assert(th[T_JUMP] && th[T_LEAN] == lean && th[T_ENTER] == travel && letters == was && !letter_held);
            speed = speed > CF_ENTER_SPEED ? speed : CF_ENTER_SPEED;
            if (lift) wheel_held = 0;
            coverflow_paint(s, canvas);
            int passes = 0;
            for (; th[T_ENTER] > 0; ++passes) {
                int qd[15][6], centre, k = cf_enter_quads(frac, lead, th[T_ENTER], lean, &centre, qd), x;
                float at = cf_enter_face(frac, lead, th[T_ENTER], lean, &x);
                assert(!passes || ((at - face) * dir > 0 && (x - face_x) * dir >= 0)); /* the facing point runs on */
                face = at, face_x = x;
                for (int i = 0; i < k; ++i) {
                    int a = qd[i][0], d = qd[i][4] - qd[i][3];
                    float u = ((float)a - at) * dir;
                    assert(a > -32 && a < 32);
                    if (quad_cols(qd[i]) && (u < -1e-3f || u > 1e-3f)) /* behind it the lean's turn; ahead, not */
                        assert(u < 0 ? d * lean >= 0 : d * lean <= 0);
                }
                memcpy(before, shown, sizeof shown);
                left = th[T_ENTER];
                int r = lift ? th_pass(0, 17) : (th_spin(150 * dir, 17), 1);
                assert(r & 1);
                if (th[T_ENTER] <= 0) break;
                assert(letters == was && !letter_held && !th[T_FOLD] && th[T_POS] == pos && th[T_LEAD] == lead);
                coverflow_paint(s, canvas); /* a frame each pass, the covers on */
                assert(memcmp(before, shown, sizeof shown));
            }
            /* enter_albums at the spin's speed: at most enter_albums / CF_ENTER_SPEED s, and a pass */
            assert(fabsf(passes * 17 - travel * 1000 / speed) <= 17 && passes * 17 <= travel * 1000 / CF_ENTER_SPEED + 17);
            int out[6], x;
            face = cf_enter_face(frac, lead, 0, lean, &x);
            cf_enter_quad(frac, lead, 0, lean, (int)floorf(face + .5f), out);
            assert(!quad_cols(out) && x * dir > 16 * CF_CX); /* the facing cover is off the screen */
            int at = *index;
            assert(letters == was + 1 && th[T_ENTER] == 0 && (!at || initial_of(at - 1) != initial_of(at)));
            /* the first letter: the row p from its first album (the album at the middle then) at the
               entry's speed, followed for the rest of the pass alone (th_follow's, from p at speed) */
            float rest = 17 - left / (speed / 1000), tau = shipped.slide_ms, e = expf(-rest / tau), v0 = dir * speed / 1000;
            float p = (th[T_POS] / e - v0 * rest) / (1 + rest / tau), b = v0 + p / tau, qf = p + b * rest;
            assert(th[T_JUMP] && th[T_GOAL] == 0 && letter_held && letter_shown == (unsigned)initial_of(at));
            assert(fabsf(th[T_VEL] - (b - qf / tau) * e) < 2e-4f && th[T_VEL] * dir > 0 && th[T_POS] * dir < 0);
            /* far enough on to land with no overshoot; the letter before it too near, or the
               caption's album's own */
            int pf = coverflow_letter_next(s, at, -dir, n, &letter), pr = dir > 0 ? -((at - pf + n) % n) : (pf - at + n) % n;
            assert(-p * dir >= speed * tau / 1000 - 1e-3f && b * dir <= 0);
            assert(named >= 0 && (at == coverflow_letter_next(s, named, dir, n, &letter) || ((float)pr - p) * dir < speed * tau / 1000));
            assert(*offset && CAPTION(((at + (int)floorf(th[T_POS] + .5f)) % n + n) % n));
            if (!lift) { /* the held row drawn */
                coverflow_paint(s, canvas);
                memcpy(before, shown, sizeof shown);
                cf_thumb_lean(0), coverflow_paint(s, canvas), cf_thumb_lean(lean), coverflow_paint(s, canvas);
                assert(!memcmp(before, shown, sizeof shown));
                th_rest();
            } else { /* the row comes near, then folds onto it at the speed it has, then at rest on it */
                for (t = 0; t < 1000 && !th[T_FOLD]; t += 17) th_pass(0, 17);
                assert(th[T_FOLD] && !th[T_JUMP] && th[T_LEAN] == lean && !letter_held && !letter_shown);
                assert(th[T_FOLD_VEL] * dir > 0 && fabsf(th[T_FOLD_OFF]) * 100 <= shipped.fold_near);
                for (t = 0; t < CF_FOLD_MS + 17 && th[T_ON]; t += 17) th_pass(0, 17);
                assert(!th[T_ON] && *index == at && CAPTION(at) && !*offset);
            }
        }
    leave_page();
    shim_themes[1].cf = fixture;
}

/* ---- Into letters on a held spin, both ways, at 100 and 150 ticks a second: from the row at speed
   through the overtake and the first letter to three letter steps on, every frame's covers go on the
   way they went, the median cover's move a pass never back and never under 70% of the row's before
   the entry, nor jumping on as the letter comes; no cover goes back during the entry; as the facing
   point stops running every cover within the row's turn is off the screen. Across the first letter
   every cover stays on its album, moved on by the slide alone, no art changing, to the nearest letter
   whose first album is v slide_ms or more on from the album at the middle (where the follow from the
   entry's speed v lands with no overshoot) and past the caption's own letter, either way. (CF_HANDOVER_LOG
   set: each pass's median move and the row's spacing, px.) ---- */
static void entry_handover(void) {
    static char nm[200][32];
    const cf_style_t fixture = shim_themes[1].cf;
    int keep = albums;
    assert(keep + 200 <= 256);
    for (int i = 0; i < 200; ++i) snprintf(nm[i], 32, "%c handover %03d", 'A' + i / 8, i), album(nm[i], 0);
    rescan();
    shim_themes[1].cf = shipped;
    open_classic();
    widget *s = slide(), *covers_view = &w[s->parent];
    int n = s->nkids, *index = (int *)(s->raw + SLIDE_INDEX);
    #define WRAP(a) ((((a) % n) + n) % n)
    top_window = page;
    th_pass(0, 17);
    for (int rate = 100; rate <= 150; rate += 50)
        for (int dir = 1; dir >= -1; dir -= 2) {
            int lean = -dir, was = letters, last = 0, key[2][15], seen[2][15], checked = 0, named = -1;
            float mx[2][15], row = 0, before = 0;
            th_down();
            for (int pass = 0, cur = 0; pass < 600 && letters < was + 4; ++pass, cur ^= 1) {
                int entering = th[T_JUMP] && th[T_ENTER] > 0;
                float left = th[T_ENTER], vel0 = th[T_VEL];
                th_spin(rate * dir, 17);
                if (th[T_JUMP] && th[T_ENTER] > 0 && named < 0) /* the caption's album as letters began */
                    for (int a = 0; a < n; ++a) named = CAPTION(a) ? a : named;
                if (entering && th[T_ENTER] <= 0) {
                    /* the first letter: p from its first album, the album at the middle as it began
                       (th_follow's from p at the entry's speed, the rest of the pass), as far on as
                       the follow needs, and no letter's first album nearer that is, past the
                       caption's own letter (forward, past its album; back, before its letter's first) */
                    float speed = fabsf(vel0) > CF_ENTER_SPEED / 1000.f ? fabsf(vel0) : CF_ENTER_SPEED / 1000.f;
                    float rest = 17 - left / speed, tau = shipped.slide_ms, e = expf(-rest / tau), v0 = dir * speed;
                    float p = (th[T_POS] / e - v0 * rest) / (1 + rest / tau), need = speed * tau - 1e-3f;
                    int at = *index, bound = (WRAP(named - at) + n / 2) % n - n / 2;
                    while (dir < 0 && !FIRST(WRAP(at + bound))) --bound;
                    assert(named >= 0 && FIRST(at) && -p * dir >= need);
                    for (int r = -dir; (r - p) * dir >= need; r -= dir)
                        if (FIRST(WRAP(at + r)) && (r - bound) * dir > 0) {
                            fprintf(stderr, "entry_handover: %d ticks/s dir %d: the first letter at %d, %.2f from the middle; %d, %.2f, was nearer\n",
                                    rate, dir, at, -p, WRAP(at + r), r - p);
                            assert(0);
                        }
                }
                int q = (int)floorf(th[T_POS] + .5f), frac = (int)((th[T_POS] - q) * ONE), c = *index + q;
                int out[15][6], k = cf_frame_quads(frac, out), x;
                if (th[T_JUMP] && th[T_ENTER] > 0 && !checked) { /* as the facing point stops running */
                    float stop = shipped.enter_albums * (100 - ENTER_RUN) / 100.f;
                    int face[6];
                    float at = cf_enter_face(frac, th[T_LEAD], stop, lean, &x);
                    cf_enter_quad(frac, th[T_LEAD], stop, lean, (int)floorf(at + .5f), face);
                    assert(!quad_cols(face) && !turned_on(frac, th[T_LEAD], stop, lean, at));
                    checked = 1;
                }
                float dx[15];
                int m = 0;
                for (int i = 0; i < k; ++i) {
                    key[cur][i] = ((c + out[i][0]) % n + n) % n;
                    seen[cur][i] = quad_cols(out[i]) > 0, mx[cur][i] = (out[i][1] + out[i][2]) / 32.f;
                    for (int j = 0; j < last && seen[cur][i]; ++j)
                        if (seen[cur ^ 1][j] && key[cur ^ 1][j] == key[cur][i]) dx[m++] = mx[cur][i] - mx[cur ^ 1][j];
                }
                int was_k = last;
                last = k;
                if (!th[T_LEAD] && !th[T_JUMP]) { last = 0; continue; } /* not at speed yet */
                if (!was_k || m < 3) continue;
                for (int i = 0; i < m; ++i) /* sorted, for the median */
                    for (int j = i + 1; j < m; ++j)
                        if (dx[j] < dx[i]) { float t = dx[i]; dx[i] = dx[j], dx[j] = t; }
                float med = -dir * dx[m / 2], gap = 0;
                for (int i = 0; i < k; ++i)
                    for (int j = 0; j < k; ++j)
                        if (seen[cur][i] && seen[cur][j] && key[cur][j] == ((key[cur][i] - dir) % n + n) % n) gap = fabsf(mx[cur][i] - mx[cur][j]);
                if (getenv("CF_HANDOVER_LOG"))
                    fprintf(stderr, "handover %d %d %d %d %d %.2f %.2f\n", rate, dir, pass, entering, letters - was, med, gap);
                if (!th[T_JUMP]) { row = med; continue; } /* the row at speed, the last pass before */
                if (entering)
                    for (int i = 0; i < m; ++i) assert(-dir * dx[i] >= 0); /* no cover goes back */
                /* the pass that ends the entry: the rest of the pass's follow, a pass's worth, not
                   more, and every cover on its album, as far on as the rest */
                if (entering && th[T_ENTER] <= 0) {
                    assert(med <= 1.25f * before && m >= 8);
                    for (int i = 0; i < m; ++i) assert(fabsf(-dir * dx[i] - med) <= 2);
                }
                before = med;
                if (!(row > 0 && med >= .7f * row)) {
                    fprintf(stderr, "entry_handover: %d ticks/s dir %d pass %d (entering %d, letters %d): the median cover %.2f px a pass, the row's %.2f\n",
                            rate, dir, pass, entering, letters - was, med, row);
                    assert(0);
                }
            }
            assert(letters >= was + 4);
            th_rest();
        }
    #undef WRAP
    leave_page();
    albums = keep;
    rescan();
    shim_themes[1].cf = fixture;
}

/* ---- Real spins into letters (test/fixtures/coverflow_spins.json, CF_SPINS as main() writes it: a
   Q2's wheel at its frame times, on that card's initials), Classic, each pass's frame as it is drawn.
   The halt: from the entry to five passes into letters, no cover on the screen moves under 1.25x the
   entry's drift (the row's median) for more than 110 ms, which is what the eye reads as a stop once
   only the row's slivers drift: six passes of 17 ms. The climb: in the first 25 passes of letters
   the median cover's speed never grows more than 1.6x from a pass to the next. Each lands on the
   first album of the letter its letters went to. (CF_SPINS_LOG set: each run's numbers.) ---- */
static void real_spins(void) {
    static char nm[600][32], lib[600], keep_rec[64][0x60], keep_nm[64][64], keep_pa[64][600];
    static float med[600], top[600];
    static int ms_of[600], mode[600];
    const cf_style_t fixture = shim_themes[1].cf;
    FILE *in = fopen(getenv("CF_SPINS"), "r");
    assert(in);
    int got = fscanf(in, "%599s", lib);
    assert(got == 1);
    /* the card's albums alone: the ones here aside till the end */
    int keep = albums, nlib = (int)strlen(lib);
    assert(keep <= 64);
    memcpy(keep_rec, records, sizeof keep_rec), memcpy(keep_nm, names, sizeof keep_nm), memcpy(keep_pa, paths, sizeof keep_pa);
    albums = 0;
    for (int i = 0; i < nlib; ++i) snprintf(nm[i], 32, "%c spin %03d", lib[i] == '#' ? '0' : lib[i], i), album(nm[i], 0);
    rescan();
    shim_themes[1].cf = shipped;
    open_classic();
    widget *s = slide();
    int n = s->nkids, *index = (int *)(s->raw + SLIDE_INDEX);
    assert(n == nlib);
    top_window = page;
    th_pass(0, 17);
    char name[8];
    int start, lands, passes, runs = 0;
    while (fscanf(in, "%7s %d %d %d", name, &start, &lands, &passes) == 4) {
        int key[2][64], kn[2] = { 0, 0 }, e = -1, h = -1;
        float kx[2][64];
        assert(passes <= 600);
        slide_menu_set_value(s, start);
        for (int p = 0, cur = 0; p < passes; ++p, cur ^= 1) {
            int travel, held, read = fscanf(in, "%d %d %d", &ms_of[p], &travel, &held);
            assert(read == 3);
            wheel_held = held;
            th_pass(travel, ms_of[p]);
            int on = th[T_ON] && !th[T_FOLD], q = (int)floorf(th[T_POS] + .5f), out[64][6];
            int k = on ? cf_frame_quads((int)((th[T_POS] - q) * ONE), out) : 0;
            mode[p] = !on || !th[T_JUMP] ? 0 : th[T_ENTER] > 0 ? 4 : 1;
            if (mode[p] == 1) { /* the letter held, going to its first album as the card has them ('#': '0') */
                int to = ((*index + (int)roundf(th[T_GOAL])) % n + n) % n, c = initial_of(to);
                assert(letter_held && FIRST(to) && letter_shown == (unsigned)(c == '0' ? '#' : c));
            }
            if (e < 0 && mode[p] == 4) e = p;
            if (e >= 0 && h < 0 && mode[p] == 1) h = p;
            /* every cover lit here and a pass before, by album: its move, px a ms */
            float dx[64];
            int m = 0;
            kn[cur] = 0;
            for (int i = 0; i < k; ++i) {
                if (out[i][5] <= 0) continue;
                int a = ((*index + q + out[i][0]) % n + n) % n;
                float x = (out[i][1] + out[i][2]) / 32.f;
                key[cur][kn[cur]] = a, kx[cur][kn[cur]++] = x;
                for (int j = 0; j < kn[cur ^ 1] && x > -190 && x < 190; ++j)
                    if (key[cur ^ 1][j] == a) dx[m++] = fabsf(x - kx[cur ^ 1][j]) / ms_of[p];
            }
            for (int i = 0; i < m; ++i)
                for (int j = i + 1; j < m; ++j)
                    if (dx[j] < dx[i]) { float t = dx[i]; dx[i] = dx[j], dx[j] = t; }
            med[p] = m ? (dx[(m - 1) / 2] + dx[m / 2]) / 2 : -1, top[p] = m ? dx[m - 1] : -1;
        }
        assert(e >= 0 && h > e && h + 25 <= passes);
        float d[600], drift, step = 0;
        int nd = 0, halt = 0, run = 0;
        for (int p = e; p < h; ++p)
            if (med[p] > 0) d[nd++] = med[p];
        for (int i = 0; i < nd; ++i)
            for (int j = i + 1; j < nd; ++j)
                if (d[j] < d[i]) { float t = d[i]; d[i] = d[j], d[j] = t; }
        assert(nd);
        drift = (d[(nd - 1) / 2] + d[nd / 2]) / 2;
        for (int p = e; p < h + 6; ++p) {
            run = top[p] >= 0 && top[p] < 1.25f * drift ? run + ms_of[p] : 0;
            halt = run > halt ? run : halt;
        }
        for (int p = h, was = -1; p < h + 25; ++p)
            if (med[p] > 0) {
                if (was >= 0 && med[p] / med[was] > step) step = med[p] / med[was];
                was = p;
            }
        th_rest(); /* the fold, if the lift's is still to come */
        if (getenv("CF_SPINS_LOG"))
            fprintf(stderr, "spin %s: drift %.3f px/ms, halt %d ms, step %.2fx, lands %d\n", name, drift, halt, step, *index);
        if (!(halt <= 110 && step <= 1.6f && *index == lands)) {
            fprintf(stderr, "real_spins: %s: halt %d ms, step %.2fx, lands on %d, not %d\n", name, halt, step, *index, lands);
            assert(0);
        }
        ++runs;
    }
    assert(runs == 7);
    fclose(in);
    leave_page();
    memcpy(records, keep_rec, sizeof keep_rec), memcpy(names, keep_nm, sizeof keep_nm), memcpy(paths, keep_pa, sizeof keep_pa);
    albums = keep;
    rescan();
    shim_themes[1].cf = fixture;
}

/* ---- Turning back in letters, mid-slide, either way, Classic: with letters of 80 albums the step
   back can put the letter far behind the row. Every pass in letters its speed grows at most by
   e^(ms / slide_ms) from the last pass's going the same way, or from CF_ENTER_SPEED turning back, so the
   row never turns round at many times the spin's speed; and the lift lands on the letter the steps
   went to. Swept over where in the slide the turn comes. ---- */
static void letters_turn_back(void) {
    static char nm[184][32];
    const cf_style_t fixture = shim_themes[1].cf;
    int keep = albums, sizes[5] = { 8, 80, 8, 80, 8 }, reversed = 0;
    for (int l = 0, i = 0; l < 5; ++l)
        for (int k = 0; k < sizes[l]; ++k, ++i) snprintf(nm[i], 32, "%c turn %03d", 'A' + l, i), album(nm[i], 0);
    rescan();
    shim_themes[1].cf = shipped;
    open_classic();
    widget *s = slide();
    int n = s->nkids, *index = (int *)(s->raw + SLIDE_INDEX);
    float least = CF_ENTER_SPEED / 1000.f, grow = expf(17.f / shipped.slide_ms) * 1.01f;
    top_window = page;
    th_pass(0, 17);
    for (int dir = 1; dir >= -1; dir -= 2)
        for (int at = 0; at < 60; at += 2) { /* passes into letters before the turn */
            slide_menu_set_value(s, dir > 0 ? keep : keep + 183);
            th_down();
            int in = 0, was_in = 0, k = 0;
            for (int t = 0; t < 4000 && k < at + 40; t += 17) {
                float v0 = th[T_VEL];
                th_spin(150 * (k < at ? dir : -dir), 17);
                in = th[T_JUMP] && th[T_ENTER] <= 0 && !th[T_FOLD];
                if (in && was_in) {
                    float v = th[T_VEL], from = v * v0 > 0 && fabsf(v0) > least ? fabsf(v0) : least;
                    reversed |= v * v0 < 0;
                    if (fabsf(v) > from * grow) {
                        fprintf(stderr, "letters_turn_back: dir %d turn at %d, pass %d: %.2f albums/s from %.2f\n",
                                dir, at, k, v * 1000, v0 * 1000);
                        assert(0);
                    }
                }
                k += in, was_in = in;
            }
            assert(k == at + 40);
            int to = ((*index + (int)roundf(th[T_GOAL])) % n + n) % n;
            th_rest();
            assert(*index == to && FIRST(to));
        }
    assert(reversed);
    leave_page();
    albums = keep;
    rescan();
    shim_themes[1].cf = fixture;
}

/* The lift in letters folds the row back out, CF_FOLD_MS long, onto the letter's first album, the wheel
   steering nothing meanwhile; then the thumb lets go there. Centre, Return, a touch or leaving the
   page, in letters or folding, land at once on the caption's album, with no fold. */
static void fold_flow(void) {
    const cf_style_t fixture = shim_themes[1].cf;
    shim_themes[1].cf = shipped;
    open_classic();
    widget *s = slide(), *covers_view = &w[s->parent];
    int n = s->nkids, *index = (int *)(s->raw + SLIDE_INDEX), *offset = (int *)(s->raw + SLIDE_OFFSET);
    top_window = page;
    th_pass(0, 17);
    #define LETTERS(ticks) do { \
        th_down(); \
        for (int t_ = 0, l_ = letters; letters == l_ && t_ < 2000; t_ += 17) th_spin(ticks, 17); \
        assert(th[T_JUMP] && letter_held); } while (0)
    #define LIFT() do { \
        wheel_held = 0; \
        for (int i_ = 0; i_ < 60 && th[T_JUMP]; ++i_) th_pass(0, 17); } while (0)
    #define LANDED_AT(a) (!th[T_ON] && !th[T_FOLD] && !th[T_JUMP] && !th[T_LEAN] && *index == (a) && \
                          CAPTION(a) && !*offset && !letter_shown && !letter_held)
    for (int last = 0; last < 3; ++last) { /* a letter; past the last, round to the first; a letter back */
        int dir = last == 2 ? -1 : 1, lean = -dir; /* the row leans against the spin */
        LETTERS(150 * dir);
        if (last == 1)
            for (int t = 0; t < 3000 && initial_of(TARGET()) != initial_of(albums - 1); t += 17) th_spin(150, 17);
        if (last == 1)
            for (int i = 0, end = TARGET(); i < 10 && TARGET() == end; ++i) th_pass(-30, 17);
        th_arrive();
        int at = *index;
        assert(last != 1 || at == 0); /* the fold across the seam: the last albums before it */
        assert(!at || initial_of(at - 1) != initial_of(at)); /* a letter's first album */
        LIFT();
        /* at once: folding, the letter gone, the ring still on the letter's first album */
        unsigned from = clock_ms;
        assert(th[T_ON] && th[T_FOLD] && !th[T_JUMP] && th[T_LEAN] == lean && !letter_held && !letter_shown);
        assert(*index == at && CAPTION(at) && !*offset && th[T_POS] == 0 && th[T_GOAL] == 0);
        /* a turn during the fold moves nothing and clicks nothing; every pass asks for the next */
        wheel_held = 1;
        while (clock_ms + 17 - from < (unsigned)CF_FOLD_MS - 60) {
            int r = th_pass(-30, 17);
            assert(r == 1 /* THUMB_MOVED */ && th[T_FOLD] && *index == at && !*offset && th[T_POS] == 0);
        }
        wheel_held = 0;
        while (clock_ms + 17 - from < (unsigned)CF_FOLD_MS) {
            assert(th_pass(0, 17) == 1 && th[T_FOLD] && *index == at);
        }
        th_pass(0, 17);
        assert(LANDED_AT(at));
        th_rest();
        assert(LANDED_AT(at));
    }
    /* the other ways out, in letters (folding 0), folding (1) or on the way in (2): Centre and
       Return (both coverflow_wheel_land), a touch, the page left; on the way in and in letters, the
       row on its way to the letter, at once on the album the caption names */
    for (int folding = 0; folding < 3; ++folding)
        for (int way = 0; way < 3; ++way) {
            if (folding == 2) {
                th_down();
                for (int t_ = 0; !th[T_JUMP] && t_ < 2000; t_ += 17) th_spin(150, 17);
                assert(th[T_JUMP] && th[T_ENTER] > 0 && !letter_shown);
            } else
                LETTERS(150); /* the row on its way to the letter: on the album it passes */
            int at = *index;
            if (folding != 1) { /* the album the caption names: ahead of the covers, or the row's */
                th_pass(0, 17);
                for (int d = 0; d < n; ++d)
                    if (CAPTION((*index + d) % n)) { at = (*index + d) % n; break; }
                assert((folding ? th[T_ENTER] > 0 : th[T_POS] != 0) && CAPTION(at));
            }
            if (folding == 1) {
                LIFT();
                th_pass(0, 17);
                assert(th[T_FOLD]);
            }
            if (way == 0) coverflow_wheel_land(), cf_thumb(th);
            if (way == 1) pressed = 1, th_pass(0, 17);
            if (way == 2) top_window = &w[1], th_pass(0, 17);
            assert(LANDED_AT(at));
            pressed = 0, top_window = page, wheel_held = 0;
            th_pass(0, 17);
            th_rest();
            assert(LANDED_AT(at));
        }
    /* a load or a close dropping the covers mid-fold (th.on 0) leaves the fold behind: the wheel's
       next turn takes the covers afresh */
    LETTERS(150);
    LIFT();
    assert(th[T_FOLD]);
    cf_thumb_lead(-1);
    th_down();
    assert(th_pass(-30, 17) & 2 /* THUMB_TURNED */);
    assert(th[T_ON] && !th[T_FOLD] && th[T_GOAL] != 0);
    th_rest();
    /* ... and in letters, the thumb still down: the next turn takes the covers afresh, the held
       letter gone with its letters */
    LETTERS(150);
    cf_thumb_lead(-1);
    assert(th_pass(-30, 17) & 2 /* THUMB_TURNED */);
    assert(th[T_ON] && !th[T_JUMP] && !th[T_FOLD] && !letter_held && !letter_shown);
    th_rest();
    /* a touch in the fold's last contact_ms is nothing past the landing */
    LETTERS(150);
    int at = *index;
    LIFT();
    unsigned from = clock_ms;
    th_pass(0, CF_FOLD_MS - 25 - (int)(clock_ms - from));
    wheel_held = 1;
    th_pass(-30, 10), th_pass(-30, 10); /* under contact_ms: held over, not yet the thumb's */
    assert(th[T_FOLD]);
    th_pass(0, 10);
    assert(!th[T_ON] && *index == at);
    for (int i = 0; i < 6; ++i) th_pass(0, 17);
    assert(LANDED_AT(at));
    wheel_held = 0;
    th_rest();
    /* but in an ordinary settle's, a touch's first contact_ms of travel still counts: twice the
       same slow turn and lift, the second touched again the pass before it comes to rest */
    int settle = 0;
    for (int again = 0; again < 2; ++again) {
        th_down();
        for (int i = 0; i < 10; ++i) th_pass(-3, 17);
        wheel_held = 0;
        int i = 0;
        for (; th[T_ON] && (!again || i < settle - 1); ++i) th_pass(0, 17);
        if (!again) {
            settle = i;
            continue;
        }
        assert(th[T_ON]);
        wheel_held = 1;
        th_pass(-30, 17); /* the settle's last pass, under contact_ms */
        assert(!th[T_ON]);
        for (int k = 0; k < 4; ++k) th_pass(0, 17);
        assert(th[T_ON] && th[T_GOAL] != 0);
        th_rest();
    }
    #undef LETTERS
    #undef LIFT
    #undef LANDED_AT
    leave_page();
    shim_themes[1].cf = fixture;
}

/* Only the Album and Artist sorts go by letters, and Year by years (lettered): in Recently Added,
   Most Played, Random and the rated albums' orders, Album's among them, a spin at the cap well past jump_ms stays the fast row,
   album by album, with no entry, lean or letter, and a lift lands as it always did, with no fold.
   Album first: the same spin goes by letters there. */
static void at_cap(int by_letters) {
    widget *s = slide(), *covers_view = &w[s->parent];
    int n = s->nkids, *index = (int *)(s->raw + SLIDE_INDEX), *offset = (int *)(s->raw + SLIDE_OFFSET);
    top_window = page;
    th_pass(0, 17);
    th_down();
    int at = *index;
    float pos = th[T_POS], went = 0;
    char named[160];
    for (int t = 0; t < 1500; t += 17) {
        th_spin(150, 17);
        float d = (float)(((*index - at) % n + n + n / 2) % n - n / 2) + th[T_POS] - pos;
        at = *index, pos = th[T_POS], went += d;
        if (by_letters) continue;
        assert(!th[T_JUMP] && !th[T_LEAN] && !th[T_ENTER] && !th[T_FOLD] && !letter_shown && !letter_held);
        assert(d > -.01f && d < .5f); /* on, never past an album in a pass */
    }
    if (by_letters) {
        assert(th[T_JUMP] && letter_held);
        coverflow_wheel_land(), cf_thumb(th);
    } else { /* a stop from speed lands on the album the caption names */
        snprintf(named, sizeof named, "%s", album_caption(covers_view));
        assert(went > 10);
        wheel_held = 0;
        for (int i = 0; i < 3; ++i) th_pass(0, 17), assert(!th[T_FOLD] && !th[T_JUMP] && !letter_shown);
    }
    th_rest();
    assert(!*offset && !letter_shown && !letter_held);
    assert(by_letters ? CAPTION(*index) : !strcmp(album_caption(covers_view), named));
}
static void unlettered_sorts(void) {
    const cf_style_t fixture = shim_themes[1].cf;
    shim_themes[1].cf = shipped;
    open_classic();
    assert(saved_sort() == 0);
    big_library = 0; /* Fast Navigation off: Year at the cap, far past jump_ms, stays albums (Album: letters_176) */
    while (saved_sort() != 6) press_sort();
    at_cap(0);
    while (saved_sort() != 0) press_sort();
    big_library = 1;
    at_cap(1);
    static const int sorts[] = { 2 /* Recently Added */, 3 /* Most Played */, 4 /* Random */ };
    for (unsigned i = 0; i < sizeof sorts / sizeof *sorts; ++i) {
        while (saved_sort() != sorts[i]) press_sort();
        at_cap(0);
    }
    while (saved_sort() != 0) press_sort();
    close_page();
    page = &w[nw + 1];
    assert(coverflow_rated()); /* scoped, in its own order: Rating first */
    run();
    at_cap(0);
    close_page();
    /* scoped alone keeps them off: the rated albums in Album order, a letters order elsewhere */
    FILE *f = fopen(PEQ_ROOT "/mnt/data/ringnav-ratedsort", "wb");
    int album_sort = 0;
    assert(f && fwrite(&album_sort, sizeof album_sort, 1, f) == 1 && !fclose(f));
    page = &w[nw + 1];
    assert(coverflow_rated());
    run();
    at_cap(0);
    close_page();
    unlink(PEQ_ROOT "/mnt/data/ringnav-ratedsort");
    shim_themes[1].cf = fixture;
    classic = 0, square_art = 0, top_window = 0;
}

/* ---- Letters of one or two albums (#276): a fast spin, on and then back, steps to each letter in
   turn, every letter's first album, round from the last to the first and back from the first to the
   last, however far the row has got: each step goes on from the letter the row is going to, not
   from where it is. A spin fast enough to step a letter a pass, and a slow one; then a lift lands on
   the last letter shown. ---- */
static void short_letters(void) {
    static const char lib[] = "ABBCDDEFFGH"; /* 8 letters of one or two albums */
    static char nm[sizeof lib][32], keep_rec[64][0x60], keep_nm[64][64], keep_pa[64][600];
    const cf_style_t fixture = shim_themes[1].cf;
    int keep = albums, nlib = (int)strlen(lib);
    assert(keep <= 64);
    memcpy(keep_rec, records, sizeof keep_rec), memcpy(keep_nm, names, sizeof keep_nm), memcpy(keep_pa, paths, sizeof keep_pa);
    albums = 0;
    for (int i = 0; i < nlib; ++i) snprintf(nm[i], 32, "%c short %02d", lib[i], i), album(nm[i], 0);
    rescan();
    shim_themes[1].cf = shipped;
    open_classic();
    widget *s = slide(), *covers_view = &w[s->parent];
    int n = s->nkids, *index = (int *)(s->raw + SLIDE_INDEX);
    assert(n == nlib);
    top_window = page;
    th_pass(0, 17);
    for (int k = 0; k < 2; ++k) { /* 300 ticks a second, a letter or more a pass; 80, under one */
        float rate = k ? 80 : 300;
        slide_menu_set_value(s, k ? 5 : 0);
        th_down();
        for (int t = 0; !(th[T_JUMP] && th[T_ENTER] <= 0) && t < 2000; t += 17) th_spin(rate, 17);
        assert(th[T_JUMP] && th[T_ENTER] <= 0 && FIRST(TARGET()));
        int at = TARGET(), seen[2][8] = { { 0 } }, rounds[2] = { 0, 0 };
        for (int d = 0; d < 2; ++d) /* on, then back */
            for (int p = 0; p < 200; ++p) {
                int was = letters;
                th_spin(d ? -rate : rate, 17);
                for (int i = was; i < letters; ++i) { /* each step a letter on (back) from the last */
                    int to = at;
                    do to = (to + (d ? -1 : 1) + n) % n; while (lib[to] == lib[at]);
                    while (!FIRST(to)) --to;
                    rounds[d] += d ? to > at : to < at;
                    at = to;
                    seen[d][lib[at] - 'A'] = 1;
                }
                assert(TARGET() == at && letter_held && letter_shown == (unsigned)lib[at]);
            }
        for (int d = 0; d < 2; ++d) {
            for (int l = 0; l < 8; ++l) assert(seen[d][l]);
            assert(rounds[d] >= 2); /* round the ends, and on after them */
        }
        th_rest();
        assert(!th[T_ON] && *index == at && CAPTION(at));
    }
    leave_page();
    memcpy(records, keep_rec, sizeof keep_rec), memcpy(names, keep_nm, sizeof keep_nm), memcpy(paths, keep_pa, sizeof keep_pa);
    albums = keep;
    rescan();
    shim_themes[1].cf = fixture;
}

/* Year goes by years as Album and Artist go by letters, in the Year order either way: the same spin
   enters them, each step lands on the first album of the next year that has albums, its year held
   (CF_YEAR), the undated last as CF_YEAR alone, then round to the first year and back; a lift folds
   onto the year's first album. The query ranks the dated and B (undated); the albums it missed come after. */
static void by_years(int old) {
    static const char *const order[2][10] = {
        { "New", "A", "C", "Tight", "Cover", "B", "Folder", "Embedded", "None", 0 },
        { "Cover", "C", "Tight", "New", "A", "B", "Folder", "Embedded", "None", 0 },
    };
    static const int year[2][9] = { { 2001, 2001, 1994, 1994, 1987 }, { 1987, 1994, 1994, 2001, 2001 } };
    static const int firsts[2][4] = { { 0, 2, 4, 5 }, { 0, 1, 3, 5 } }; /* each year's first album */
    const cf_style_t fixture = shim_themes[1].cf;
    year_old = old;
    for (int i = 0; i < 6; ++i) ranked[i] = order[old][i], rank_year[i] = year[old][i];
    ranked[6] = 0;
    open_page();
    while (saved_sort() != 6) press_sort();
    order_is(order[old]);
    close_page();
    shim_themes[1].cf = shipped;
    open_classic();
    widget *s = slide(), *covers_view = &w[s->parent];
    int *index = (int *)(s->raw + SLIDE_INDEX), *offset = (int *)(s->raw + SLIDE_OFFSET), n = s->nkids;
    #define NAMED(a) (!strcmp(album_caption(covers_view), order[old][a]))
    #define TO_YEAR(a) (letter_held && letter_shown == (CF_YEAR | (unsigned)year[old][a]) && \
                        (!(a) || year[old][(a) - 1] != year[old][a]))
    #define AT_YEAR(a) (NAMED(a) && TO_YEAR(a))
    top_window = page;
    th_pass(0, 17);
    th_down();
    int t = 0, was = letters, prev = -1;
    while (letters == was && t < 2000) th_spin(150, 17), t += 17;
    /* the rate rising to big_jump_at, the entry at CF_ENTER_SPEED or more */
    assert(th[T_JUMP] && t <= shipped.big_jump_ms + 100 + shipped.enter_albums * 1000 / CF_ENTER_SPEED);
    for (int i = 0; i < 60 && TARGET() != firsts[old][3]; ++i, th_spin(150, 17)) /* on: later years, then the undated */
        if (TARGET() != prev) assert(TARGET() > prev && TO_YEAR(TARGET())), prev = TARGET();
    th_arrive();
    assert(*index == firsts[old][3] && AT_YEAR(*index) && letter_shown == CF_YEAR && !*offset);
    int r = 0;
    prev = *index;
    for (t = 0; TARGET() == prev && t < 1000; t += 17) r |= th_pass(-30, 17); /* on past the undated: the first year */
    assert(TARGET() == 0 && r & 4 && TO_YEAR(0));
    th_arrive();
    assert(*index == 0 && AT_YEAR(0));
    for (r = 0, t = 0; !TARGET() && t < 1000; t += 17) r |= th_pass(30, 17); /* and back round: the undated */
    th_arrive();
    assert(*index == firsts[old][3] && r & 4 && AT_YEAR(*index));
    prev = *index;
    for (int k = 2; k >= 0; --k) { /* back: each year before, to the first */
        for (t = 0; TARGET() == prev && t < 2000; t += 17) th_spin(-150, 17);
        th_arrive();
        assert(*index == firsts[old][k] && AT_YEAR(*index) && !*offset);
        prev = *index;
    }
    for (t = 0; !TARGET() && t < 1000; t += 17) th_spin(150, 17); /* on a year, then the lift */
    int at = TARGET();
    assert(at > 0 && TO_YEAR(at));
    wheel_held = 0;
    for (int i = 0; i < 100 && th[T_JUMP]; ++i) th_pass(0, 17); /* the row arrives, then folds */
    assert(th[T_FOLD] && !letter_held && !letter_shown && *index == at);
    th_rest();
    assert(*index == at && !*offset && NAMED(at) && !th[T_FOLD] && !th[T_JUMP]);
    #undef NAMED
    #undef TO_YEAR
    #undef AT_YEAR
    close_page();
    memset(rank_year, 0, sizeof rank_year), ranked[0] = 0, year_old = 0;
    shim_themes[1].cf = fixture;
    classic = 0, square_art = 0, top_window = 0;
}

