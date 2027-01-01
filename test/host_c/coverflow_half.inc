/* ---- Half copies for letters (docs/internals.md#coverflow-depth): made once from a decoded cover,
   or by idle passes at rest from the cache, beside its file, whole or not at all; read with no decode
   and spread two by two. Going by letters each frame loads while it has spent under FX_LETTERS_MS:
   first the covers on the screen, then those ahead of the row towards the letter it goes
   to, that letter's, then the next and the previous letters', each window as far from its letter's
   first album as the screen's is from the album at the middle, and full art over the screen's half
   copies once the row is there. Four letters of 40 albums make the windows apart. ---- */
int cf_fx_has(int a), cf_fx_letters(void);
unsigned cf_album_key(int a), album_key(void *r);
void coverflow_halves(void);
int coverflow_letter_next(void *w, int from, int dir, int n, unsigned *letter);
static void cache_file(unsigned key, const char *suffix, char *path) {
    snprintf(path, 600, PEQ_ROOT "/mnt/mmc/.coverflow/%08x.jpg%s", key, suffix);
}
static long size_of(const char *path) { struct stat st; return stat(path, &st) ? -1 : (long)st.st_size; }
static int halves(int remove) { /* the half copies on the card; removed, if asked */
    int k = 0;
    DIR *d = opendir(PEQ_ROOT "/mnt/mmc/.coverflow");
    for (struct dirent *e; d && (e = readdir(d));) {
        size_t l = strlen(e->d_name);
        if (l < 5 || strcmp(e->d_name + l - 5, ".half")) continue;
        char path[600];
        snprintf(path, sizeof path, PEQ_ROOT "/mnt/mmc/.coverflow/%s", e->d_name);
        if (remove) unlink(path);
        ++k;
    }
    if (d) closedir(d);
    return k;
}
static void cover_tex(int a, unsigned *tex) { /* album a's cover of the shim's, by rows (decode() makes its texture by columns) */
    static unsigned char px[160 * 160 * 4];
    char path[600];
    unsigned seed = 0;
    cache_file(cf_album_key(a), "", path);
    for (const char *c = strrchr(path, '/'); *c; ++c) seed = seed * 31 + (unsigned char)*c;
    pattern(px, seed % 1000);
    for (int i = 0; i < 160 * 160; ++i) tex[i] = 0xff000000u | px[4 * i] | px[4 * i + 1] << 8 | px[4 * i + 2] << 16;
}
static int read_half(int a, unsigned *half) { /* album a's half copy, 80 x 80 */
    char path[600];
    cache_file(cf_album_key(a), ".half", path);
    FILE *f = fopen(path, "rb");
    int ok = f && fread(half, 4, 80 * 80, f) == 80 * 80;
    if (f) fclose(f);
    return ok;
}
static void half_art(void) {
    static unsigned tex[160 * 160], half[80 * 80], wide[15][160 * 160], f[300 * PITCH];
    const cf_style_t fixture = shim_themes[1].cf;
    char path[600], name[8];
    shim_themes[1].cf = shipped;
    classic = 1, frame_fail = 0, square_art = 1, pressed = 0, light = 0, decode_ms = 0;
    for (int g = 0; g < 4; ++g)
        for (int i = 0; i < 40; ++i) snprintf(name, sizeof name, "%c%02d", "QRUV"[g], i), album(name, 0);
    mkdir(PEQ_ROOT "/mnt/mmc/.coverflow", 0755);
    for (int i = 0; i < albums; ++i) { /* every album cached: no build */
        cache_file(album_key(records[i]), "", path);
        FILE *fp = fopen(path, "w");
        fputs("jpg", fp);
        fclose(fp);
    }
    rescan();
    halves(1);
    open_page();
    while (saved_sort() != 0) press_sort();
    close_page();
    open_page();
    widget *s = slide();
    int n = s->nkids, *index = (int *)(s->raw + SLIDE_INDEX), canvas[16] = { 0 };
    top_window = page;
    assert(n == albums);
    /* At rest the shelf's seven decode at once and no half copy is written in a frame: the idle
       passes make them, each texel the rounded mean of four, once: a copy there already is kept as
       it is. Done, an idle pass returns before it asks the card for its space. */
    coverflow_paint(s, canvas);
    assert(!halves(0) && tex_slots == 16); /* fx_base's 15 and the placeholder: no slot of the copies' */
    big_library = 0; /* Fast Navigation off: the idle passes make none */
    for (int i = 0; i < 3 * albums; ++i) th_pass(0, 17);
    assert(!halves(0));
    /* Opened with it off and turned on: the copies start at once, no reopen. */
    close_page(), open_page(), s = slide(), index = (int *)(s->raw + SLIDE_INDEX), top_window = page;
    coverflow_paint(s, canvas);
    assert(tex_slots == 16);
    big_library = 1;
    for (int i = 0; i < 3 * albums && !halves(0); ++i) th_pass(0, 17), coverflow_paint(s, canvas);
    assert(halves(0));
    halves(1);
    close_page(), open_page(), s = slide(), index = (int *)(s->raw + SLIDE_INDEX), top_window = page;
    coverflow_paint(s, canvas);
    assert(tex_slots == 16);
    for (int i = 0; i < 80 * 80; ++i) half[i] = 0xff000000u | i;
    cache_file(cf_album_key(*index), ".half", path);
    FILE *fp = fopen(path, "wb");
    fwrite(half, 4, 80 * 80, fp); /* another copy in its place */
    fclose(fp);
    for (int i = 0; i < 20 * albums && halves(0) < albums; ++i) th_pass(0, 17);
    assert(halves(0) == albums && !tmp_files());
    static unsigned kept[80 * 80];
    assert(read_half(*index, kept) && !memcmp(kept, half, sizeof half));
    for (int d = -3; d <= 3; ++d) {
        int a = ((*index + d) % n + n) % n;
        cache_file(cf_album_key(a), ".half", path);
        assert(size_of(path) == 80 * 80 * 4 && read_half(a, half));
        if (!d) continue;
        cover_tex(a, tex);
        for (int y = 0; y < 80; ++y)
            for (int x = 0; x < 80; ++x)
                for (int k = 0; k < 32; k += 8) {
                    const unsigned *p = tex + 2 * y * 160 + 2 * x;
                    unsigned sum = (p[0] >> k & 255) + (p[1] >> k & 255) + (p[160] >> k & 255) + (p[161] >> k & 255);
                    assert((half[y * 80 + x] >> k & 255) == (sum + 2) / 4);
                }
    }
    unsigned asked = statfs_calls;
    for (int i = 0; i < 5; ++i) th_pass(0, 17);
    assert(statfs_calls == asked);
    halves(1);
    /* Idle passes at rest make the missing ones, at most one a pass and one each HALF_GAP_MS; closing
       stops them, the next open goes on, from the first album, till every album has one. */
    close_page(), open_page(), s = slide(), index = (int *)(s->raw + SLIDE_INDEX), top_window = page;
    int made = halves(0), passes = 0;
    for (; passes < 40; ++passes) {
        th_pass(0, 17);
        assert(halves(0) - made <= 1);
        made = halves(0);
    }
    assert(made >= 40 * 17 / HALF_GAP_MS && made <= 40 * 17 / HALF_GAP_MS + 1 && made < albums);
    /* none while a thumb rests on the wheel, and no decode with the card short of MIN_FREE_MB */
    wheel_held = 1;
    for (int i = 0; i < 5; ++i) th_pass(0, 17);
    assert(halves(0) == made);
    wheel_held = 0, free_blocks = 4000;
    int decoded = loads;
    for (int i = 0; i < 5; ++i) th_pass(0, 17);
    assert(halves(0) == made && loads == decoded);
    free_blocks = 1 << 20;
    th_pass(0, 17);
    assert(halves(0) == made + 1);
    made = halves(0);
    /* nor while a touch's glide still runs, past the gap a copy waits */
    static int gliding[64];
    *(void **)(s->raw + SLIDE_ANIMATOR) = gliding;
    for (int i = 0; i < 7; ++i) th_pass(0, 17);
    assert(halves(0) == made);
    *(void **)(s->raw + SLIDE_ANIMATOR) = 0;
    th_pass(0, 17);
    assert(halves(0) == ++made);
    /* the copies leave the larger of 512 MB and 5% of the card free: 512 MB on an 8 GB card, 5% on
       a 64 GB one, to the block */
    unsigned edge[][2] = { { 1 << 21, 131072 }, { 1 << 24, 838861 } };
    for (int e = 0; e < 2; ++e) {
        card_blocks = edge[e][0], free_blocks = edge[e][1] - 1;
        for (int i = 0; i < 7; ++i) th_pass(0, 17);
        assert(halves(0) == made);
        free_blocks = edge[e][1];
        th_pass(0, 17);
        assert(halves(0) == ++made);
    }
    card_blocks = 1 << 21, free_blocks = 1 << 20;
    close_page(), top_window = 0;
    for (int i = 0; i < 10; ++i) th_pass(0, 17);
    assert(halves(0) == made);
    open_page(), s = slide(), index = (int *)(s->raw + SLIDE_INDEX), top_window = page;
    for (int i = 0; i < 20 * albums && halves(0) < albums; ++i) th_pass(0, 17);
    assert(halves(0) == albums && !tmp_files());
    /* Every album with its copy, a decode 9 ms: into letters on a held spin from early in Q, the
       entry reads a copy or two a frame and decodes nothing, and the first letter's frame, the
       entry's row going on, has its covers; a lift mid-slide folds decoding nothing; landed, the
       screen's covers sharpen one a frame, the landing cover first. */
    {
        static int was[256];
        int to = -1, entered = 0;
        close_page(), open_page(), s = slide(), index = (int *)(s->raw + SLIDE_INDEX), top_window = page;
        for (int a = 0; a < n; ++a) *index = strcmp(names[a], "Q04") ? *index : a;
        assert(!strcmp(names[*index], "Q04"));
        th_pass(0, 17);
        for (int i = 0; i < 20; ++i) coverflow_paint(s, canvas);
        decode_ms = 9, half_ms = 1;
        th_down();
        for (int pass = 0, folded = 0; pass < 400 && (th[T_ON] || !folded); ++pass) {
            for (int a = 0; a < n; ++a) was[a] = cf_fx_has(a);
            int l0 = loads, read = 0;
            if (th[T_JUMP] && th[T_ENTER] <= 0 && wheel_held && th[T_POS] != th[T_GOAL] && to < 0)
                wheel_held = 0, to = TARGET(); /* lifted on the way to the first letter */
            if (wheel_held) th_spin(150, 17); else th_pass(0, 17);
            int entering = th[T_JUMP] && th[T_ENTER] > 0;
            folded |= th[T_FOLD] != 0;
            coverflow_paint(s, canvas);
            for (int a = 0; a < n; ++a) read += cf_fx_has(a) == 1 && was[a] != 1;
            if (entering) assert(loads == l0 && read <= 2);
            if (th[T_JUMP] && !entering && !entered++) { /* the first letter's frame: each cover it draws */
                int q = (int)floorf(th[T_POS] + .5f), out[64][6], k = cf_frame_quads((int)((th[T_POS] - q) * ONE), out);
                assert(names[*index][0] == 'R' && k);
                for (int i = 0; i < k; ++i) assert(!quad_cols(out[i]) || was[((*index + q + out[i][0]) % n + n) % n]);
            }
            if (th[T_FOLD]) assert(loads == l0);
        }
        assert(to >= 0 && *index == to);
        for (int f = 0, l0 = loads; f < 15; ++f, l0 = loads) {
            coverflow_paint(s, canvas);
            assert(loads - l0 <= 1 && (f || cf_fx_has(to) == 2));
        }
        for (int a = 0; a < n; ++a)
            if (abs((((a - to) % n) + n + n / 2) % n - n / 2) <= 3) assert(cf_fx_has(a) == 2);
        decode_ms = half_ms = 0;
        th_rest();
        shim_themes[1].cf = shipped;
    }
    /* A copy cut short is none: the cover's own art loads in its place. */
    halves(1);
    close_page(), open_page(), s = slide(), index = (int *)(s->raw + SLIDE_INDEX), top_window = page;
    th_pass(0, 17);
    #define WINDOW(a, c) (abs(((((a) - (c)) % n) + n + n / 2) % n - n / 2) <= 7) /* round the ring */
    #define TO_LETTER(l) do { \
        for (int t_ = 0; t_ < 500 && (TARGET() == *index || names[TARGET()][0] != (l)); ++t_) th_step(1); \
        th_arrive(); } while (0)
    th_down();
    for (int t = 0; !(th[T_JUMP] && th[T_ENTER] <= 0) && t < 2000; t += 17) th_spin(150, 17);
    TO_LETTER('Q');
    int q0 = *index, sh = cf_frame_window(0); /* the window's middle from the letter's first */
    assert(names[q0][0] == 'Q' && FIRST(q0));
    /* Held at a letter: the screen's covers in full art; the next and previous letters' windows
       loaded ahead, so a step finds the letter it goes to there. */
    for (int i = 0; i < 100; ++i) coverflow_paint(s, canvas);
    unsigned letter;
    int next = coverflow_letter_next(s, q0, 1, n, &letter), prev = coverflow_letter_next(s, q0, -1, n, &letter);
    for (int a = 0; a < n; ++a) {
        if (WINDOW(a, q0 + sh)) assert(cf_fx_has(a) == 2);
        if (WINDOW(a, next + sh) || WINDOW(a, prev + sh)) assert(cf_fx_has(a));
    }
    halves(1); /* from here, until the idle passes make them again, every load a decode */
    th_step(1);
    int to = TARGET();
    assert(to == next && names[to][0] == 'R');
    for (int a = 0; a < n; ++a)
        if (WINDOW(a, to + sh)) assert(cf_fx_has(a));
    th_step(1); /* on to U before the row is at R: U's window not loaded yet */
    to = TARGET();
    assert(names[to][0] == 'U' && FIRST(to));
    /* The order, one decode a frame (9 ms, over FX_BUDGET_MS) and the row held where it is: U's,
       nearest first, where the row will stop; the screen's, nearest first; ahead towards U; the
       next letter's (V); the previous one's (R, loaded). */
    decode_ms = 9;
    float pos = th[T_POS];
    int c = *index + (int)floorf(pos + .5f);
    c = (c + cf_frame_window((int)((pos - floorf(pos + .5f)) * ONE))) % n; /* the screen's window */
    int nx = coverflow_letter_next(s, to, 1, n, &letter) + sh, pv = coverflow_letter_next(s, to, -1, n, &letter) + sh;
    to += sh;
    #define AHEAD(a) ((((a) - c) % n + n) % n >= 8 && (((a) - c) % n + n) % n <= 22 && \
                      (((a) - c) % n + n) % n < ((to - c) % n + n) % n - 7)
    #define CAT(a) (WINDOW(a, to) ? 0 : WINDOW(a, c) ? 1 : AHEAD(a) ? 2 : WINDOW(a, nx) ? 3 : WINDOW(a, pv) ? 4 : -1)
    static int had[256];
    for (int a = 0; a < n; ++a) had[a] = cf_fx_has(a);
    int last_cat = 0, last_d = 0, frames = 0, loaded = 0;
    for (; frames < 80; ++frames) {
        int l0 = loads, got = -1;
        coverflow_paint(s, canvas);
        assert(loads - l0 <= 1);
        for (int a = 0; a < n; ++a)
            if (!had[a] && cf_fx_has(a)) assert(got < 0), got = a, had[a] = 1;
        if (got < 0) break;
        ++loaded;
        int cat = CAT(got), d = ((got - c) % n + n) % n;
        d = cat == 1 ? abs((d + n / 2) % n - n / 2) : d;
        if (cat == 0) d = abs((((got - to) % n) + n + n / 2) % n - n / 2); /* to: its window's middle */
        assert(cat >= last_cat && (cat != last_cat || cat > 2 || d >= last_d));
        last_cat = cat, last_d = d;
    }
    assert(loaded >= 14 + 15 + 15 && last_cat >= 3); /* ahead, U's and V's at least */
    for (int a = 0; a < n; ++a)
        if (CAT(a) >= 0 && CAT(a) <= 3) assert(cf_fx_has(a));
    assert(th[T_POS] == pos);
    /* Going by letters a frame's loads stop at FX_LETTERS_MS, or at FX_SLACK_MS in a frame
       FX_LATE_MS or more after the last: at 3 ms a decode, one (the first always starts), and late
       three (0, 3 and 6 ms in; a fourth would end at 12), the pool emptied each time. */
    decode_ms = 3;
    th_step(1);
    int l0 = loads;
    for (int late = 0; late < 2; ++late) {
        light = 1, coverflow_paint(s, canvas), light = 0;
        l0 = loads, clock_ms += late ? FX_LATE_MS : 0;
        coverflow_paint(s, canvas);
        assert(loads - l0 == (late ? 3 : 1));
    }
    /* With the idle passes' half copies: all a frame wants, the loader's LD_SLOTS a frame, no
       decode; the held row drawn from them is drawn as from the copies spread two by two. */
    wheel_held = 0;
    for (int i = 0; i < 200 && th[T_ON]; ++i) th_pass(0, 17);
    close_page(), open_page(), s = slide(), index = (int *)(s->raw + SLIDE_INDEX), top_window = page;
    for (int i = 0; i < 20 * albums && halves(0) < albums; ++i) th_pass(0, 17);
    assert(halves(0) == albums);
    th_down();
    for (int t = 0; !(th[T_JUMP] && th[T_ENTER] <= 0) && t < 2000; t += 17) th_spin(150, 17);
    TO_LETTER('Q');
    for (int i = 0; i < 100; ++i) coverflow_paint(s, canvas);
    th_step(1);
    to = TARGET();
    decode_ms = 9;
    light = 1, coverflow_paint(s, canvas), light = 0; /* the pool emptied */
    l0 = loads;
    int q = (int)floorf(th[T_POS] + .5f), qf = (int)((th[T_POS] - (float)q) * ONE);
    c = (*index + q) % n;
    int w0 = c + cf_frame_window(qf), waited = 0, got = 0; /* the window's middle */
    while (waited < 10 && got < n) {
        coverflow_paint(s, canvas), ++waited, got = 0;
        for (int a = 0; a < n; ++a) got += !(WINDOW(a, w0) || WINDOW(a, to + sh)) || cf_fx_has(a) == 1;
    }
    assert(loads == l0 && got == n && waited >= (30 + LD_SLOTS - 1) / LD_SLOTS);
    const unsigned *ring[15];
    for (int k = 0; k < 15; ++k) {
        assert(read_half(((w0 + k - 7) % n + n) % n, half));
        for (int y = 0; y < 160; ++y)
            for (int x = 0; x < 160; ++x) wide[k][x * 160 + y] = half[y / 2 * 80 + x / 2];
        ring[k] = wide[k];
    }
    coverflow_render(f, PITCH, qf, ring + 4);
    for (int y = 0; y < CF_VIEW_H; ++y) assert(!memcmp(f + y * PITCH, shown + y * CF_VIEW_W, CF_VIEW_W * 4)); /* shown's rows */
    /* a copy cut short: that album's own art instead, decoded, costed as a decode (9 ms) so in a
       frame of its own or the first of one */
    cache_file(cf_album_key(c), ".half", path);
    truncate(path, 100);
    l0 = loads;
    light = 1, coverflow_paint(s, canvas), light = 0;
    decode_ms = 0;
    for (int i = 0; i < 4 && cf_fx_has(c) != 2; ++i) coverflow_paint(s, canvas);
    assert(cf_fx_has(c) == 2 && loads > l0);
    /* There, the screen's covers turn to full art, three a frame at 3 ms, before the fold shows them. */
    decode_ms = 3;
    th_arrive();
    for (int i = 0; i < 20; ++i) {
        l0 = loads;
        coverflow_paint(s, canvas);
        assert(loads - l0 <= 3);
    }
    for (int a = 0; a < n; ++a)
        if (WINDOW(a, *index + sh)) assert(cf_fx_has(a) == 2);
    decode_ms = 0;
    th_rest();
    /* The entry's budget is FX_ENTER_MS: with no copies, one decode a frame at 3 ms a decode, two at
       1 ms (0 and 1 ms in; a third would end at 3), the pool emptied each time, from early in Q
       (every album with art). */
    halves(1);
    close_page(), open_page(), s = slide(), index = (int *)(s->raw + SLIDE_INDEX), top_window = page;
    for (int a = 0; a < n; ++a) *index = strcmp(names[a], "Q04") ? *index : a;
    th_pass(0, 17);
    th_down();
    for (int t = 0; !(th[T_JUMP] && th[T_ENTER] > 0) && t < 2000; t += 17) th_spin(150, 17);
    assert(th[T_JUMP] && th[T_ENTER] > 0);
    for (int b = 0; b < 2; ++b) {
        decode_ms = b ? 1 : 3;
        light = 1, coverflow_paint(s, canvas), light = 0;
        l0 = loads;
        coverflow_paint(s, canvas);
        assert(loads - l0 == b + 1);
    }
    decode_ms = 0;
    wheel_held = 0;
    for (int i = 0; i < 200 && th[T_ON]; ++i) th_pass(0, 17);
    th_rest();
    #undef WINDOW
    #undef TO_LETTER
    #undef AHEAD
    #undef CAT
    leave_page();
    /* Refresh Coverflow empties the cache, the half copies with it. */
    coverflow_refresh_art();
    assert(!halves(0));
    shim_themes[1].cf = fixture;
    classic = 0, square_art = 0;
}

/* ---- The loader: going by letters the half copies are read on a thread of its own, the nearest
   first, at most LD_SLOTS in hand; the UI thread only spreads one that is there into its texture,
   within FX_LETTERS_MS, and never waits on the card. A copy read for a page since closed is
   dropped; closing the page stops the thread after the read in hand,
   and nothing runs while the page is closed. Runs on half_art's library. ---- */
static double wall_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1e3 + t.tv_nsec / 1e6;
}
#define FILL_FRAMES 2 /* the frames after a letter step with a cover drawn waiting, at most */
static void loader_test(void) {
    const cf_style_t fixture = shim_themes[1].cf;
    char path[600];
    int n = albums, canvas[16] = { 0 }, *index;
    widget *s;
    shim_themes[1].cf = shipped;
    int slots = LD_SLOTS, win = 15; /* all it holds; the window of the letter gone to, asked for first */
    classic = 1, frame_fail = 0, square_art = 1, pressed = 0, light = 0, decode_ms = 0, half_ms = 0;
    for (int i = 0; i < n; ++i) { /* every album cached again (half_art ended on Refresh) */
        cache_file(album_key(records[i]), "", path);
        FILE *fp = fopen(path, "w");
        fputs("jpg", fp);
        fclose(fp);
    }
    #define OPEN() (open_page(), s = slide(), index = (int *)(s->raw + SLIDE_INDEX), top_window = page)
    #define SHUT() (wheel_held = 0, close_page(), top_window = 0, th_pass(0, 17))
    #define INTO_LETTERS() do { \
        for (int a = 0; a < n; ++a) *index = strcmp(names[a], "Q04") ? *index : a; \
        th_pass(0, 17), th_down(); \
        for (int t = 0; !(th[T_JUMP] && th[T_ENTER] <= 0) && t < 2000; t += 17) th_spin(150, 17); \
        assert(th[T_JUMP] && th[T_ENTER] <= 0); } while (0)
    #define MIDDLE() ((*index + (int)floorf(th[T_POS] + .5f) + \
                       cf_frame_window((int)((th[T_POS] - floorf(th[T_POS] + .5f)) * ONE))) % n)
    #define GOAL() ((TARGET() + cf_frame_window(0) + n) % n) /* the window of the letter gone to */
    OPEN();
    for (int i = 0; i < 20 * n && halves(0) < n; ++i) th_pass(0, 17);
    assert(halves(0) == n);
    /* At rest no loader: it starts at the first copy asked for. */
    int started = ld_started;
    for (int i = 0; i < 20; ++i) coverflow_paint(s, canvas);
    assert(ld_started == started && !cf_ld(-1));
    /* Its order is fx_window's, the window of the letter gone to first, nearest its middle first,
       and it holds LD_SLOTS at most, however many frames ask. */
    INTO_LETTERS();
    ld_hold = 1;
    light = 1, coverflow_paint(s, canvas), light = 0; /* the pool emptied */
    assert(ld_started == started + 1);
    for (int i = 0; i < 50; ++i) coverflow_paint(s, canvas), assert(cf_ld(-1) == slots);
    #define NEAR(m) (((c + ((m) & 1 ? ((m) + 1) / 2 : -(m) / 2)) % n + n) % n)
    int c = GOAL();
    for (int m = 0; m < win; ++m) assert(cf_fx_has(NEAR(m)) == 0 && cf_ld(NEAR(m)) == 1);
    ++*index; /* the row an album on: the same requests asked for in another order, one swapped */
    coverflow_paint(s, canvas);
    c = GOAL();
    assert(cf_ld(-1) == slots);
    for (int m = 0; m < win; ++m)
        assert(cf_fx_has(NEAR(m)) == 0 && cf_ld(NEAR(m)) == 1 && cf_ld_step() && cf_ld(NEAR(m)) == 3);
    for (int m = win; m < slots; ++m) assert(cf_ld_step());
    assert(!cf_ld_step());
    /* Copies read and not yet taken give up their place to a cover wanted first: a step on, the
       window of the letter gone to is all loaded or in hand in that frame, what was not read yet
       asked for in the places of copies dropped. */
    ld_hold = 1, light = 1, coverflow_paint(s, canvas), light = 0, coverflow_paint(s, canvas);
    while (cf_ld_step()) {
    }
    assert(cf_ld(-1) == slots && cf_ld(NEAR(0)) == 3);
    th_step(1);
    coverflow_paint(s, canvas);
    c = GOAL();
    int asked = 0;
    for (int m = 0; m < win; ++m) {
        assert(cf_fx_has(NEAR(m)) || cf_ld(NEAR(m)) == 1 || cf_ld(NEAR(m)) == 3);
        asked += cf_ld(NEAR(m)) == 1;
    }
    assert(asked); /* every slot held a copy: asking took one */
    ld_hold = 0;
    SHUT();
    for (int i = 0; i < n; ++i) {
        cache_file(album_key(records[i]), "", path);
        FILE *fp = fopen(path, "w");
        fputs("jpg", fp);
        fclose(fp);
    }
    OPEN();
    for (int i = 0; i < 20 * n && halves(0) < n; ++i) th_pass(0, 17);
    assert(halves(0) == n);
    /* The install budget: at 1 ms a copy spread, as many a frame as FX_LETTERS_MS has ms, or as
       FX_SLACK_MS has in a frame two refreshes (FX_LATE_MS) after the last; the frame's ms go on
       the spreads alone, the reads being the loader's. */
    INTO_LETTERS();
    th_arrive(), th_step(1);
    for (int late = 0; late < 2; ++late) {
        int most = late ? FX_SLACK_MS : FX_LETTERS_MS;
        ld_hold = 1, light = 1, coverflow_paint(s, canvas), light = 0, coverflow_paint(s, canvas);
        ld_hold = 0, half_ms = 0; /* the pool emptied, slots asked for and read, the clock still */
        while (cf_ld_step()) {
        }
        half_ms = 1;
        static int was[256];
        int got = 0, l0 = loads;
        for (int a = 0; a < n; ++a) was[a] = cf_fx_has(a);
        clock_ms += late ? FX_LATE_MS : 0;
        unsigned t0 = clock_ms;
        coverflow_paint(s, canvas);
        for (int a = 0; a < n; ++a) got += cf_fx_has(a) == 1 && was[a] != 1;
        assert(got == most && loads == l0 && clock_ms - t0 == (unsigned)most);
    }
    /* A copy asked for and read missing is a full decode (9 ms), timed as one, not as a copy: in
       late frames the copies after it still go at half_ms, one in its frame and FX_SLACK_MS in the
       next. */
    {
        ld_hold = 1, light = 1, coverflow_paint(s, canvas), light = 0, coverflow_paint(s, canvas);
        int miss = GOAL();
        cache_file(cf_album_key(miss), ".half", path);
        assert(!remove(path));
        ld_hold = 0, half_ms = 0;
        while (cf_ld_step()) {
        }
        half_ms = 1, decode_ms = 9;
        for (int f = 0; f < 2; ++f) {
            static int was[256];
            int got = 0;
            for (int a = 0; a < n; ++a) was[a] = cf_fx_has(a);
            clock_ms += FX_LATE_MS;
            coverflow_paint(s, canvas);
            for (int a = 0; a < n; ++a) got += cf_fx_has(a) == 1 && was[a] != 1;
            assert(f ? got == FX_SLACK_MS : cf_fx_has(miss) == 2 && got == 1);
        }
        decode_ms = 0;
    }
    half_ms = 0;
    SHUT();
    /* On a thread of its own, a card that takes 200 ms a copy, then 20: no frame waits for one, and
       the covers come in, the window on the screen first. */
    ld_threads = 1, card(200000), main_thread = pthread_self(), sys_n = 0;
    OPEN();
    INTO_LETTERS();
    double worst = 0;
    int shown = 0;
    c = MIDDLE();
    for (int f = 0; f < 150; ++f) {
        if (f == 30) card(20000);
        double t = wall_ms();
        coverflow_paint(s, canvas);
        t = wall_ms() - t, worst = t > worst ? t : worst;
        usleep(17000);
        shown = 0;
        for (int d = -7; d <= 7; ++d) shown += cf_fx_has(((c + d) % n + n) % n) == 1;
        if (shown == 15) break;
    }
    assert(shown == 15 && worst < 100 && ld_live == 1);
    /* The loader lowered itself first, from its own thread: nice 19 (setpriority, o32 4097, its
       tid from gettid, 4222) and the idle I/O class (ioprio_set, 4314). */
    assert(sys_n == 3 && !sys_main && sys_log[0][0] == 4222 && SYS_IS(1, 4097, 0, 4242, 19) &&
           SYS_IS(2, 4314, 1, 4242, 3 << 13));
    /* Landed, letters' extra slots go, the covers kept in the slots left; the loader, asked for
       nothing more, stays parked with its stage till the page closes, and the next spin by letters
       has it again, the same thread. */
    assert(cf_fx_letters() == 7);
    wheel_held = 0;
    for (int i = 0; i < 400 && th[T_ON]; ++i) th_pass(0, 17);
    for (int i = 0; i < 200 && ((cf_fx_letters() & 1) || cf_ld(-1)); ++i) coverflow_paint(s, canvas), usleep(1000);
    assert(cf_fx_letters() == 6 && ld_live == 1 && !cf_ld(-1)); /* every request dropped, none read */
    for (int d = -7; d <= 7; ++d) assert(cf_fx_has(((*index + d) % n + n) % n));
    started = ld_started;
    INTO_LETTERS();
    for (int f = 0; f < 120 && cf_fx_letters() != 7; ++f) coverflow_paint(s, canvas), usleep(17000);
    assert(cf_fx_letters() == 7 && ld_live == 1 && ld_started == started);
    /* An abrupt landing (Centre, a touch) mid-letters, no fold: the covers loaded round the album
       landed on are kept, wherever in the pool they were, so the shelf at rest decodes none. */
    for (int f = 0; f < 150; ++f) {
        coverflow_paint(s, canvas), usleep(17000);
        int land = (*index + (int)floorf(th[T_POS] + .5f)) % n, had = 0;
        for (int d = -3; d <= 3; ++d) had += cf_fx_has(((land + d) % n + n) % n) == 1;
        if (had == 7) break;
    }
    static int had[256];
    for (int a = 0; a < n; ++a) had[a] = cf_fx_has(a);
    coverflow_wheel_land(), cf_thumb(th);
    assert(!th[T_ON] && cf_fx_letters() == 6);
    for (int d = -7; d <= 7; ++d) {
        int a = ((*index + d) % n + n) % n;
        assert(cf_fx_has(a) == had[a]);
        assert(d < -3 || d > 3 || had[a] == 1);
    }
    INTO_LETTERS();
    for (int f = 0; f < 120 && cf_fx_letters() != 7; ++f) coverflow_paint(s, canvas), usleep(17000);
    assert(cf_fx_letters() == 7 && ld_live == 1 && ld_started == started);
    /* Closing stops it after the read in hand (a slow one here), joined: nothing runs while the
       page is closed, and the next open starts it again only going by letters. */
    #define READING(a) do { \
        for (int i_ = 0; i_ < 2000 && cf_ld(a) != 2; ++i_) usleep(1000); \
        assert(cf_ld(a) == 2); } while (0)
    card(200000);
    usleep(30000); /* the read in hand at 20 ms done: the thread's next are slow */
    light = 1, coverflow_paint(s, canvas), light = 0;
    int reading = 0;
    for (int i = 0; i < 2000 && !reading; ++i, usleep(1000))
        for (int a = 0; a < n; ++a) reading |= cf_ld(a) == 2;
    assert(reading);
    double t = wall_ms();
    SHUT();
    t = wall_ms() - t;
    assert(ld_live == 0 && t >= 100);
    card(20000);
    started = ld_started;
    OPEN();
    for (int i = 0; i < 20; ++i) coverflow_paint(s, canvas);
    assert(ld_live == 0 && ld_started == started);
    /* The idle I/O class refused this time: best effort's lowest level (2 << 13 | 7) instead. */
    idle_fails = 1, sys_n = 0;
    INTO_LETTERS();
    card(100000);
    light = 1, coverflow_paint(s, canvas), light = 0;
    c = GOAL();
    READING(c);
    assert(sys_n == 4 && SYS_IS(2, 4314, 1, 4242, 3 << 13) && SYS_IS(3, 4314, 1, 4242, 2 << 13 | 7));
    /* A window over the covers, that read still in hand: the landing frees the letters' slots, with
       no Cover Flow frame after it, and does not wait for the read: the loader parks after it. */
    top_window = 0;
    t = wall_ms();
    th_pass(0, 17);
    t = wall_ms() - t;
    assert(!th[T_ON] && cf_fx_letters() == 6 && ld_live == 1 && t < 50);
    top_window = page;
    SHUT();
    assert(ld_live == 0);
    ld_threads = 0, card(0), idle_fails = 0;
    /* A spin by letters on a card of 3 ms a read, the frames 33 ms apart (two refreshes, as on the
       device), a spread 1 ms: two letters a frame apart, then the thumb still. While a cover of
       the window drawn or of the window of the letter gone to lacks art, it is asked for, and the
       covers drawn all have art within FILL_FRAMES frames of the last step. */
    for (int i = 0; i < n; ++i) {
        cache_file(album_key(records[i]), "", path);
        FILE *fp = fopen(path, "w");
        fputs("jpg", fp);
        fclose(fp);
    }
    OPEN();
    for (int i = 0; i < 20 * n && halves(0) < n; ++i) th_pass(0, 17);
    assert(halves(0) == n);
    INTO_LETTERS();
    ld_hold = 1, light = 1, coverflow_paint(s, canvas), light = 0; /* the pool emptied */
    assert(cf_ld(-1) == LD_SLOTS); /* all it holds in hand */
    ld_hold = 0;
    th_arrive();
    for (int i = 0; i < 100; ++i) coverflow_paint(s, canvas);
    int last = -1, grey = 0;
    ld_hold = 1, half_ms = 1;
    for (int f = 0; f < 60; ++f) {
        for (int r = 0; r < 11; ++r) cf_ld_step(); /* the loader's 33 ms */
        if (f < 4 && !(f & 1))
            th_step(1), th_pass(0, 16);
        else
            th_pass(0, 33);
        coverflow_paint(s, canvas);
        int miss = 0;
        c = MIDDLE();
        for (int d = -7; d <= 7; ++d) {
            int a = ((c + d) % n + n) % n, b = ((GOAL() + d) % n + n) % n;
            miss += !cf_fx_has(a);
            assert((cf_fx_has(a) || cf_ld(a) > 0) && (cf_fx_has(b) || cf_ld(b) > 0));
        }
        if (miss) last = f, grey += miss;
        if (f > 2 && !miss && th[T_POS] == th[T_GOAL]) break;
    }
    last = last > 2 ? last - 2 : 0; /* the frames after the last step (frame 2) */
    fprintf(stderr, "loader: covers drawn all had art %d frames after the last letter step, %d covers grey in all\n",
            last, grey);
    assert(last <= FILL_FRAMES);
    ld_hold = 0, half_ms = 0;
    SHUT();
    /* No memory for fx.more's slots: going by letters loads the window on the screen alone, in
       the pool's own slots, and every frame draws, mid-slide between letters too, where the screen
       shows covers outside the window of the letter gone to; landed, the pool is as it was. */
    more_fail = 1;
    OPEN();
    INTO_LETTERS();
    more_asks = 0;
    for (int f = 0; f < 40; ++f) {
        int d0 = draws;
        if (f < 20 && !(f & 3)) th_step(1);
        th_pass(0, 17);
        light = 1, coverflow_paint(s, canvas), light = 0;
        assert(draws == d0 + 1 && !(cf_fx_letters() & 9)); /* no fx.more, no slot past the pool */
    }
    assert(more_asks <= 1); /* refused once, not asked again every frame */
    c = MIDDLE();
    for (int d = -7; d <= 7; ++d) assert(cf_fx_has(((c + d) % n + n) % n));
    wheel_held = 0;
    for (int i = 0; i < 400 && th[T_ON]; ++i) th_pass(0, 17);
    for (int i = 0; i < 200 && (cf_fx_letters() & 1); ++i) coverflow_paint(s, canvas), usleep(1000);
    assert(!(cf_fx_letters() & 9));
    more_fail = 0;
    SHUT();
    #undef READING
    #undef OPEN
    #undef SHUT
    #undef INTO_LETTERS
    #undef MIDDLE
    #undef GOAL
    #undef NEAR
    shim_themes[1].cf = fixture;
    classic = 0, square_art = 0;
}

/* fx.more's slots are not asked for with MemAvailable under their 4900 KB and MP4_SPARE_KB's
   16384 more, as the calloc, under overcommit, never fails; refused, fx.no_more lasts till letters
   end: they don't ask again (loader_test), the next letters ask once again, and with the memory
   back they get them. */
static void no_more_reset(void) {
    const cf_style_t fixture = shim_themes[1].cf;
    int n = albums, canvas[16] = { 0 }, *index;
    widget *s;
    shim_themes[1].cf = shipped;
    classic = 1, frame_fail = 0, square_art = 1, pressed = 0, light = 0, decode_ms = 0, half_ms = 0;
    open_page(), s = slide(), index = (int *)(s->raw + SLIDE_INDEX), top_window = page;
    static const unsigned avail[3] = { 4900 + 16384 - 1, 1000, 4900 + 16384 };
    for (int k = 0; k < 3; ++k) {
        mem_kb = avail[k], mem_asks = more_asks = 0;
        for (int a = 0; a < n; ++a) *index = strcmp(names[a], "Q04") ? *index : a;
        th_pass(0, 17), th_down();
        for (int t = 0; !(th[T_JUMP] && th[T_ENTER] <= 0) && t < 2000; t += 17) th_spin(150, 17);
        for (int f = 0; f < 4; ++f) th_pass(0, 17), coverflow_paint(s, canvas);
        assert(mem_asks == 1 && more_asks == (k == 2) && (cf_fx_letters() & 1) == (k == 2));
        wheel_held = 0;
        for (int i = 0; i < 400 && th[T_ON]; ++i) th_pass(0, 17);
        coverflow_paint(s, canvas); /* the frame landed: letters over, fx.no_more with them */
        assert(!(cf_fx_letters() & 9));
    }
    mem_kb = ~0u;
    close_page(), top_window = 0, th_pass(0, 17);
    shim_themes[1].cf = fixture;
    classic = 0, square_art = 0;
}

