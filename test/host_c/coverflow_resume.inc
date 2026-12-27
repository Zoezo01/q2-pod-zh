/* ---- A track's play and its resume after a reboot. ---- */
extern int album_only(void *, void *, int);
static int open_card(const char *name) { /* the card whose tracks list is titled name, left open */
    widget *s = slide();
    for (int i = 0; s && i < s->nkids; ++i) {
        w[s->kids[i]].click(w[s->kids[i]].ctx, 0);
        run();
        if (!strcmp(title(), name)) return 1;
        key(KEY_RETURN);
    }
    return 0;
}
static widget *track_row(int k) { /* the newest row under the page that plays track k */
    for (int i = nw; i > page - w; --i)
        if (!strcmp(w[i].type, "list_item") && under(&w[i], page) && w[i].click && w[i].ctx == (void *)(long)k) return &w[i];
    return 0;
}
/* Stock's resume after a reboot (memeory_startplayer, then playback.c's stock_memory): getMusicByAlbum of the saved
   name, or of NULL with the Unknown flag, the saved track found by its path, then album_only to its album. */
static deque *resumed(const char *path, int *at) {
    getMusicByAlbum(shim_memory[0x60d] ? 0 : (const char *)shim_memory + 0x611);
    deque *d = calloc(1, sizeof *d);
    *d = *(deque *)shim_dir;
    int k = -1;
    for (unsigned i = 0; i < d->n; ++i)
        if (!strcmp(*(char **)((char *)d->at[i] + REC_PATH), path)) k = (int)i;
    assert(k >= 0);
    *at = album_only(d, d->at[k], k);
    return d;
}
static int has(const deque *d, const void *r) {
    for (unsigned i = 0; i < d->n; ++i)
        if (d->at[i] == r) return 1;
    return 0;
}
/* The Unknown Album card (x.flac and y.flac, untagged, in two folders) resumes whole, at the song
   that was playing. */
static void unknown_resume(void) {
    char *loose[2] = { untagged_song, untagged_more };
    static char where[2][600];
    for (int i = 0; i < 2; ++i) {
        char d[500];
        snprintf(d, sizeof d, PEQ_ROOT "/music/Loose %c", 'A' + i);
        mkdir(d, 0755);
        snprintf(where[i], 600, "%s/%c.flac", d, 'x' + i);
        fclose(fopen(where[i], "w"));
        memset(loose[i], 0, 0x60);
        *(int *)(loose[i] + REC_ID) = 60 + i;
        *(char **)(loose[i] + REC_PATH) = where[i];
    }
    unknown_row = unknown_songs = untagged_two = 1;
    rescan();
    open_page();
    assert(open_card("Unknown Album"));
    deque *t = coverflow_tracks(page);
    assert(t->n == 2 && t->at[0] == untagged_song && t->at[1] == untagged_more);
    memset(shim_memory, 0, sizeof shim_memory);
    widget *row = track_row(1);
    assert(row);
    row->click(row->ctx, 0);
    assert(shim_memory[0x60d] == 1 && nav_ctx.cls == 0xff10 && nav_ctx.idx == 1);
    key(KEY_RETURN);
    close_page();
    int at;
    deque *q = resumed(where[1], &at);
    assert(q->n == 2 && has(q, untagged_song) && has(q, untagged_more) && q->at[at] == untagged_more);
    free(q);
    unknown_row = unknown_songs = untagged_two = 0;
    memset(untagged_song, 0, 0x60), memset(untagged_more, 0, 0x60);
    rescan();
}

/* Classic's landing (docs/ipod.md#cover-flow): a song picked on the panel lights its row for land_press, then plays,
   and over Now Playing's window, from its first paint, the panel turns over and lands as its leaning art for land_ms;
   the landed art then stays over Now Playing's own until that is this song's (np_art_ready), land_hold at most.
   The fixture's Classic has none (cf.land_ms 0); these switch on the shipped values. */
int coverflow_landing(void), coverflow_turning(void);
void coverflow_slant(void *, void *, unsigned), coverflow_slant_close(void);
int cf_decode(const char *, unsigned *, int, unsigned);
static int land_canvas[32];
static char land_lcd[0x200];
static void *land_mcl; /* MCL_POS's page, mapped for the queue's position */
static void land_values(int on) {
    cf_style_t *c = &shim_themes[1].cf;
    assert(shipped.land_press == 0 && shipped.land_ms == 600 && shipped.land_hold == 2000 && shipped.land_np_at == 135);
    c->land_press = on ? shipped.land_press : 0, c->land_ms = on ? shipped.land_ms : 0;
    c->land_travel = on ? shipped.land_travel : 0, c->land_out_at = on ? shipped.land_out_at : 0;
    c->land_out_ms = on ? shipped.land_out_ms : 0, c->land_np_at = on ? shipped.land_np_at : 0;
    c->land_np_ms = on ? shipped.land_np_ms : 0, c->land_hold = on ? shipped.land_hold : 0;
}
static void land_setup(int on) { /* on, then off again as it was */
    static int was[8];
    theme_t *t = &shim_themes[1];
    if (on) {
        int now[8] = { t->painter[PAINT_PAGES], t->font[ROLE_TITLE], classic, square_art, offline_ok, moves_ok, (int)pressed, 0 };
        memcpy(was, now, sizeof was);
        t->painter[PAINT_PAGES] = PAGES_CLASSIC_LIGHT, t->font[ROLE_TITLE] = FONT_CLASSIC_LIGHT;
        classic = square_art = offline_ok = moves_ok = 1, pressed = 0;
    } else {
        t->painter[PAINT_PAGES] = was[0], t->font[ROLE_TITLE] = was[1], classic = was[2], square_art = was[3];
        offline_ok = was[4], moves_ok = was[5], pressed = (unsigned)was[6];
    }
    alpha_ok = np_opens = np_ready = on; /* by default the player has answered without a picture */
    land_values(on);
    if (on) {
        for (int i = 0; i < 320 * 375; ++i) offline[i] = 0xff302010u; /* the panel as stock paints it */
        *(void **)((char *)land_canvas + CANVAS_LCD) = land_lcd;
        *(unsigned *)(land_lcd + LCD_FILL_COLOR) = 0x12345678;
        land_mcl = mmap((void *)(MCL_POS & ~4095), 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
        assert(land_mcl != MAP_FAILED);
    } else {
        munmap(land_mcl, 4096);
        shim_queue = 0, top_window = 0, np_win = np_art = 0, nav_ms = 0, np_ready = layout_centred = 0;
        timer_fn = 0; /* the ticks the tests ran by hand returned 0: AWTK's would be gone */
    }
}
/* Cover Flow open on album a (its name), its panel standing: the panel. */
static widget *land_panel(const char *name) {
    open_page();
    widget *s = slide();
    int a = 0;
    while (strcmp(names[a], name)) ++a;
    *(int *)(s->raw + SLIDE_INDEX) = a, *(int *)(s->raw + SLIDE_OFFSET) = 0;
    w[s->kids[a]].click(w[s->kids[a]].ctx, 0);
    int (*f)(const void *) = timer_fn;
    timer_fn = 0, f(0); /* to_tracks: the turn starts */
    f = timer_fn, clock_ms += 270;
    assert(f(0) == 0 && !coverflow_turning() && frames == 1);
    top_window = page;
    widget *panel = panel_of();
    assert(panel && panel->visible && !strcmp(label_in(panel, 0)->text, name));
    return panel;
}
/* After it: nothing of it left, the panel standing. */
static void land_gone_all(widget *panel) {
    assert(!coverflow_landing() && !coverflow_turning() && !land_tex && !land_back && frames == 1 && panel->visible);
}
static int land_paint_now(void) { /* a paint of Now Playing's window: the draws */
    fills = 0;
    int d = draws;
    coverflow_paint(np_win, land_canvas);
    return draws - d;
}
/* The motion's ticks on time, every FLIP_TICK_MS, up to the clock's to: the last one's return. */
static int land_run(int (*tick)(const void *), unsigned to) {
    int r = 0;
    while (clock_ms < to) clock_ms = clock_ms + 16 < to ? clock_ms + 16 : to, r = tick(0);
    return r;
}
static void land_lifecycle(void) {
    land_setup(1);
    widget *panel = land_panel("Folder"), *row = row_under(panel, 0), *view = &w[row->parent];
    unsigned base = mem_asks;
    navs = 0, clock_ms = 1000, lit_row = -1, held_drops = 0;
    /* The click: the row lit (a tap's too), the panel kept standing with its back captured and the art made, nothing
       played yet; the press's timer for land_press (0: the next loop's, 1 ms). Wheel ticks held go (drop_held). */
    row->click(row->ctx, 0);
    int (*press)(const void *) = timer_fn;
    void *tex = land_tex, *back = land_back;
    assert(!navs && coverflow_landing() && coverflow_turning() && press && timer_ms == 1 && mem_asks == base + 1);
    assert(held_drops == 1);
    assert(lit_row == 0 && lit_list == view && panel->visible && frames == 2 && tex && back);
    /* A second click during the press: nothing. (A Return then is ringnav's, land_key's: test/fw.) */
    row->click(row->ctx, 0);
    assert(!navs && timer_fn == press && land_tex == tex && land_back == back && frames == 2);
    /* The press: today's play (by album, 0xff10, the album's queue), the tick at FLIP_TICK_MS. The open took 150 ms:
       the motion's clock starts at the first paint, ms 0 drawn there. */
    clock_ms = 1080, nav_ms = 150;
    timer_fn = 0, press(0);
    int (*tick)(const void *) = timer_fn;
    assert(navs == 1 && !strcmp(nav_to, "playing_page") && nav_ctx.cls == 0xff10 && !nav_ctx.idx);
    assert(nav_ctx.dq == coverflow_tracks(page) && top_window == np_win && tick && timer_ms == 16 && coverflow_turning());
    clock_ms = 1300;
    assert(land_paint_now() == 1 && drawn_opaque && !memcmp(drawn, ((int[]){ 0, 0, 375, 294 }), 16));
    assert(shown[120 * CF_VIEW_W + PANEL_X + 5] == 0xff102030u); /* ms 0: the panel's back where it stood */
    assert(coverflow_turning());
    /* Its coverflow_slant renders nothing under it: Now Playing's art's box is the paper, in the art's own paint, so
       what Now Playing paints after it (the page dots) stays on top; the frame is drawn over it. */
    int was = frames, d0 = draws;
    fills = 0;
    coverflow_slant(np_art, land_canvas, 0);
    assert(frames == was && land_tex == tex && draws == d0 && fills == 1 && fill_color == 0x12345678);
    assert(fill[0].x == 0 && fill[0].y == 0 && fill[0].w == 178 && fill[0].h == 218 && fill[0].color == 0xff000000u);
    fills = 0;
    coverflow_slant(page, land_canvas, 0); /* another image's paint: nothing */
    assert(!fills && draws == d0);
    /* Opaque at first: the whole window each tick; the back goes once the front faces the eye. */
    clock_ms = 1316;
    assert(tick(0) == 8 && invalidated == np_win && invalid_whole && land_back == back);
    /* Veiled (np_at 135 + np_ms 150): the window still; the paper's veil and the face, over Now Playing's children (the
       page dots too): no fill of the art's box there. */
    assert(land_run(tick, 1480) == 8 && invalidated == np_win && invalid_whole && !land_back);
    assert(land_paint_now() == 1 && !drawn_opaque && fills == 1 && fill[0].w == 375 && fill[0].h == 294);
    assert(fill[0].color >> 24 > 0 && fill[0].color >> 24 < 255 && fill_color == 0x12345678);
    /* Then only the face's old and new boxes. */
    assert(land_run(tick, 1590) == 8 && invalid_whole && land_paint_now() == 1);
    int old[4];
    memcpy(old, drawn, sizeof old);
    clock_ms = 1606;
    assert(tick(0) == 8 && invalidated == np_win && !invalid_whole);
    assert(land_paint_now() == 1 && !drawn_opaque && !fills && memcmp(old, drawn, sizeof old));
    for (int *b = old; b; b = b == old ? drawn : 0)
        assert(invalid_rect[0] <= b[0] && invalid_rect[1] <= b[1] && invalid_rect[0] + invalid_rect[2] >= b[0] + b[2] &&
               invalid_rect[1] + invalid_rect[3] >= b[1] + b[3]);
    assert(land_run(tick, 1899) == 8 && coverflow_turning());
    /* At land_ms: the art as slant_render lands it, opaque, drawn by the art's own paint at its place, the window's
       paint over it drawing nothing (the page dots stay); the bar's title follows; the hold's tick. */
    clock_ms = 1900;
    assert(!coverflow_turning() && tick(0) == 0 && timer_fn == tick && timer_ms == 50 && coverflow_landing());
    assert(land_paint_now() == 0 && !fills);
    moves = 0;
    coverflow_slant(np_art, land_canvas, 0);
    assert(moves == 1 && !memcmp(moved[0][0], ((int[]){ 16, 22, 178, 218 }), 16));
    assert(!memcmp(moved[0][1], ((int[]){ 0, 0, 178, 218 }), 16) && fills == 1 && fill[0].w == 178);
    moves = 0;
    /* The player's file changed. Hold until Now Playing has loaded it. */
    np_ready = 0;
    snprintf(shim_lastcover, sizeof shim_lastcover, "%s", paths[1]);
    clock_ms = 1950;
    assert(tick(0) == 8 && coverflow_landing());
    np_ready = 1, clock_ms = 2000;
    assert(tick(0) == 0 && invalidated == np_art);
    land_gone_all(panel);
    assert(navs == 1 && land_paint_now() == 0);
    np_ready = 0;
    /* Nothing arrives. Keep the panel until land_hold from the first paint, then
       release the whole frame without ever enlarging the album thumbnail. */
    row->click(row->ctx, 0);
    press = timer_fn, nav_ms = 0;
    clock_ms = 2000, press(0), tick = timer_fn;
    land_paint_now();
    assert(land_run(tick, 3999) == 8 && land_back && coverflow_turning());
    assert(land_paint_now() == 1 && drawn_opaque && shown[120 * CF_VIEW_W + PANEL_X + 5] == 0xff102030u);
    clock_ms = 4000;
    assert(tick(0) == 0 && invalidated == np_win && invalid_whole);
    land_gone_all(panel);
    np_ready = 1;
    /* Now Playing destroyed mid-motion, and mid-hold: it ends, the covers drawn again; another window's goes by. */
    for (int k = 0; k < 2; ++k) {
        row->click(row->ctx, 0);
        press = timer_fn, clock_ms = 5000, press(0), tick = timer_fn;
        land_paint_now();
        land_run(tick, k ? 5600 : 5100);
        assert(!np_gone(page, 0) && coverflow_landing());
        assert(!np_gone(np_gone_ctx, 0) && invalidated == &w[slide()->parent] && !timer_fn);
        land_gone_all(panel);
    }
    /* Dark: no first paint within LAND_FIRST_PAINT_MS (2000) of Now Playing's open ends it; nor does a hold need a
       paint to end. */
    row->click(row->ctx, 0);
    press = timer_fn, clock_ms = 6000, press(0), tick = timer_fn;
    clock_ms = 7999;
    assert(tick(0) == 8 && coverflow_turning());
    clock_ms = 8000;
    assert(tick(0) == 0 && !coverflow_landing() && !land_tex);
    land_gone_all(panel);
    row->click(row->ctx, 0);
    press = timer_fn, clock_ms = 9000, press(0), tick = timer_fn;
    land_paint_now();
    land_run(tick, 9600);
    clock_ms = 11600;
    assert(tick(0) == 0);
    land_gone_all(panel);
    /* A touch on Now Playing, another window on top or another song: ends it at once, mid-motion or mid-hold, the
       song played once. */
    for (int k = 0; k < 6; ++k) {
        navs = 0;
        row->click(row->ctx, 0);
        press = timer_fn, clock_ms = 12000, press(0), tick = timer_fn;
        land_paint_now();
        if (k & 1) land_run(tick, 12600);
        else clock_ms = 12150;
        static deque other = { 1, { 0 } };
        other.at[0] = records[0];
        if (k < 2) pressed = 1;
        else if (k < 4) top_window = page;
        else if (k == 4) *(volatile int *)MCL_POS = 1; /* past the queue */
        else shim_queue = &other;                    /* another song */
        assert(tick(0) == 0 && invalidated == np_win && invalid_whole && navs == 1);
        land_gone_all(panel);
        pressed = 0, top_window = page, *(volatile int *)MCL_POS = 0;
    }
    /* land.hold 0: the first paint still has LAND_FIRST_PAINT_MS (about 700 ms on the Q2), and the landing shows; the
       hold only bounds the hand-over, at its first tick. */
    shim_themes[1].cf.land_hold = 0;
    row->click(row->ctx, 0);
    press = timer_fn, clock_ms = 13000, press(0), tick = timer_fn;
    assert(land_run(tick, 13700) == 8 && coverflow_turning() && coverflow_landing());
    assert(land_paint_now() == 1 && drawn_opaque);
    assert(land_run(tick, 14300) == 0 && !coverflow_turning() && coverflow_landing());
    clock_ms = 14350;
    assert(tick(0) == 0 && !coverflow_landing() && !land_tex && invalidated == np_art);
    land_gone_all(panel);
    shim_themes[1].cf.land_hold = 2000;
    /* A compilation's track, its artist not the album's (its own record, as the device's album rows are): its cover is
       the panel's album's, so it lands. */
    static char guest[0x60];
    deque *tracks = coverflow_tracks(page);
    void *was_track = tracks->at[0];
    memcpy(guest, was_track, sizeof guest);
    *(const char **)(guest + REC_ARTIST) = "A guest";
    tracks->at[0] = guest;
    row->click(row->ctx, 0);
    assert(coverflow_landing());
    tracks->at[0] = was_track;
    /* Cover Flow closing ends it: during the press its song plays at once, as with no landing; during the motion its
       frame leaves Now Playing, the song played once. */
    navs = 0, played_idx = -1;
    close_page();
    assert(!coverflow_landing() && !land_tex && !land_back && !frames && navs == 1 && !played_idx);
    panel = land_panel("Folder"), row = row_under(panel, 0), navs = 0;
    row->click(row->ctx, 0);
    press = timer_fn, clock_ms = 30000, press(0), tick = timer_fn;
    land_paint_now();
    clock_ms = 30100, tick(0);
    close_page();
    assert(!coverflow_landing() && navs == 1 && invalidated == np_win && invalid_whole && !frames);
    land_setup(0);
}
/* A late tick: more than two ticks after the last frame, it renders one tick on from that frame, the clock's
   t0 slid forward, so a late frame slows the motion rather than skip it; turning and the motion's end follow the slid
   t0, and the hold after it is the hold's own. On time, a tick renders the clock's ms. */
/* The motion ends at at, as coverflow_turning has it (its t0 + land_ms): the clock left as it was. */
static int land_ends_at(unsigned at) {
    unsigned was = clock_ms;
    clock_ms = at - 1;
    int before = coverflow_turning();
    clock_ms = at;
    int after = coverflow_turning();
    clock_ms = was;
    return before && !after;
}
static void land_clock(void) {
    land_setup(1);
    widget *panel = land_panel("Folder"), *row = row_under(panel, 0);
    clock_ms = 40000;
    row->click(row->ctx, 0);
    int (*press)(const void *) = timer_fn;
    press(0);
    int (*tick)(const void *) = timer_fn;
    clock_ms = 40100;
    land_paint_now();
    assert(land_ends_at(40100 + shipped.land_ms));
    clock_ms = 40150; /* the first tick 50 ms after the first paint: ms 16, not 50; t0 40134 */
    assert(tick(0) == 8 && land_ends_at(40134 + shipped.land_ms));
    clock_ms = 40166; /* ms 32 */
    assert(tick(0) == 8 && land_ends_at(40134 + shipped.land_ms));
    clock_ms = 40180; /* on time: its own step, 14 */
    assert(tick(0) == 8 && land_ends_at(40134 + shipped.land_ms));
    clock_ms = 40212; /* two ticks' step, still its own: ms 78 */
    assert(tick(0) == 8 && land_ends_at(40134 + shipped.land_ms));
    clock_ms = 40312; /* a 100 ms stall: 16 on, ms 94; t0 40218 */
    unsigned end = 40218 + shipped.land_ms;
    assert(tick(0) == 8 && land_ends_at(end));
    assert(land_run(tick, end - 1) == 8 && coverflow_turning());
    clock_ms = end;
    assert(!coverflow_turning() && tick(0) == 0 && timer_fn == tick && timer_ms == 50 && coverflow_landing());
    np_ready = 0;
    clock_ms = end + 1999; /* the hold's 50 ms ticks are never slid: land_hold from the end */
    assert(tick(0) == 8 && coverflow_landing());
    clock_ms = end + 2000;
    assert(tick(0) == 0);
    land_gone_all(panel);
    close_page();
    land_setup(0);
}
/* A playlist's panel lands the picked song's album's cover from the cache (as Home's art falls back to it), played as
   a song list from the press on. */
static void land_playlist(void) {
    static char list[0x60];
    land_setup(1);
    memset(list, 0, sizeof list);
    *(int *)(list + REC_ID) = *(int *)(list + REC_DISC) = 40; /* records 0 and 1 */
    *(const char **)(list + REC_TITLE) = "Landing";
    deque *d = _create_deque(0);
    d->at[d->n++] = list;
    page = &w[nw + 1];
    assert(coverflow_playlists(d));
    top_window = page;
    run(); /* the covers come up */
    w[slide()->kids[0]].click(w[slide()->kids[0]].ctx, 0);
    int (*f)(const void *) = timer_fn;
    timer_fn = 0, f(0);
    f = timer_fn, clock_ms += 270, f(0);
    top_window = page;
    widget *panel = 0;
    for (int i = 0; i < page->nkids; ++i)
        if (box(&w[page->kids[i]])[2] == 294) panel = &w[page->kids[i]];
    assert(panel && deque_size(coverflow_tracks(page)));
    widget *view = kid(kid(panel, "list_view"), "scroll_view");
    void *t = deque_at(coverflow_tracks(page), 0);
    char url[620];
    snprintf(url, sizeof url, "file://");
    art_file(url + 7, *(const char **)((char *)t + REC_ALBUM));
    static unsigned want[160 * 160];
    assert(cf_decode(url, want, 1, 0));
    ++playback_loads; /* a queue loaded since */
    decode_ms = 100; /* the art's decode outlasts the press: it plays at the next pass */
    w[view->kids[0]].click(w[view->kids[0]].ctx, 0);
    decode_ms = 0;
    assert(coverflow_landing() && land_tex && !coverflow_playlist_queue() && timer_ms == 1);
    for (int i = 0; i < 160 * 160; ++i) assert(((unsigned *)land_tex)[i] == want[i % 160 * 160 + i / 160]); /* the landing's by rows, a texture by columns */
    int (*press)(const void *) = timer_fn;
    press(0);
    assert(played_cls == 0xf001 && coverflow_playlist_queue() && coverflow_landing());
    close_page();
    assert(!coverflow_landing());
    /* Its album not in the cache: Now Playing at once. */
    const char *album_was = *(const char **)((char *)t + REC_ALBUM);
    *(const char **)((char *)t + REC_ALBUM) = "Uncached";
    page = &w[nw + 1];
    assert(coverflow_playlists(d));
    top_window = page;
    run();
    w[slide()->kids[0]].click(w[slide()->kids[0]].ctx, 0);
    f = timer_fn, timer_fn = 0, f(0);
    f = timer_fn, clock_ms += 270, f(0);
    view = 0;
    for (int i = 0; i < page->nkids; ++i)
        if (box(&w[page->kids[i]])[2] == 294) view = kid(kid(&w[page->kids[i]], "list_view"), "scroll_view");
    navs = 0;
    w[view->kids[0]].click(w[view->kids[0]].ctx, 0);
    assert(navs == 1 && !coverflow_landing() && !land_tex && played_cls == 0xf001);
    close_page();
    *(const char **)((char *)t + REC_ALBUM) = album_was;
    free(d);
    land_setup(0);
}
/* Where it can't run, Now Playing opens as today: at the click, or at the press for the window's cases. */
static void land_fallbacks(void) {
    land_setup(1);
    for (int k = 0; k < 20; ++k) {
        widget *panel = land_panel(k == 3 ? "None" : "Folder"), *row = row_under(panel, 0);
        navs = 0, clock_ms = 20000;
        if (k == 0) layout_centred = 1; /* Centred, but the art not square */
        if (k == 19) layout_centred = card_centred = 1, np_art_box[3] = NP_IPOD_ART; /* a card theme's own Centred */
        if (k == 1) mem_kb = 1000;
        if (k == 2) frame_fail = 1;
        if (k == 4) classic = 0;
        if (k == 5) timer_fail = 1;
        if (k == 6) np_opens = 2;                             /* no img_cover */
        if (k == 7) np_art_box[3] = NP_IPOD_ART;              /* not slanted */
        if (k == 8) np_art_box[2] = 177, np_art_box[3] = 220; /* another side */
        if (k == 9) np_opens = 0;                             /* Require Output: its window closed, Cover Flow on top */
        if (k == 12) np_opens = 3;                            /* another window on top */
        if (k == 13) calloc_fail = 1;
        if (k == 14) offline_ok = 0;                       /* the capture can't paint the panel */
        if (k == 15) np_art_box[1] = 294 - NP_IPOD_ART;   /* its reflection past the frame */
        if (k == 16) np_art_box[0] = -1;                   /* left of the frame */
        if (k == 17) np_art_box[1] = -1;                   /* above it */
        if (k == 18) np_art_box[0] = CF_VIEW_W - NP_IPOD_ART + 1; /* past its right edge */
        row->click(row->ctx, 0);
        calloc_fail = 0;
        if (!k || (k >= 6 && k != 13 && k != 14)) {
            assert(!navs && coverflow_landing());
            int (*press)(const void *) = timer_fn;
            if (k == 10) timer_fail = 1; /* no tick */
            if (k == 11) {               /* no hold's tick */
                press(0);
                int (*tick)(const void *) = timer_fn;
                land_paint_now();
                land_run(tick, clock_ms + shipped.land_ms - 16);
                clock_ms += 16, timer_fail = 1;
                assert(tick(0) == 0);
            } else
                timer_fn = 0, press(0);
        }
        assert(navs == 1 && !strcmp(nav_to, "playing_page") && !coverflow_landing() && !land_tex && !land_back);
        assert(frames == 1 && panel->visible);
        layout_centred = card_centred = 0, mem_kb = ~0u, frame_fail = 0, classic = 1, timer_fail = 0, np_opens = 1, offline_ok = 1;
        np_art_box[0] = SPOT_ART_X, np_art_box[1] = NP_IPOD_ART_Y, np_art_box[2] = NP_IPOD_ART, np_art_box[3] = NP_IPOD_ART + 40;
        close_page();
    }
    /* A row's click during the turn back (a finger held on it through Return: stock's grab outlives the hide): it plays
       at once, the turn's buffers kept, nothing taken for a landing. */
    widget *panel = land_panel("Folder"), *row = row_under(panel, 0);
    key(KEY_RETURN);
    void *back = land_back;
    unsigned asks = mem_asks;
    assert(coverflow_turning() && frames == 2 && back);
    navs = 0;
    row->click(row->ctx, 0);
    assert(navs == 1 && !coverflow_landing() && land_back == back && mem_asks == asks && frames == 2);
    close_page();
    assert(!frames && !land_back);
    /* A cover not square, in Light Mode: its bars are Now Playing's paper, as its own art's, not the shelf's black. */
    light = 1, art_h = 120;
    panel = land_panel("Folder"), row = row_under(panel, 0);
    row->click(row->ctx, 0);
    unsigned *tex = land_tex;
    assert(coverflow_landing() && tex);
    for (int x = 0; x < 160; x += 53) assert(tex[x] == 0xffffffffu && tex[159 * 160 + x] == 0xffffffffu);
    assert(tex[80 * 160 + 80] != 0xffffffffu); /* the cover between them */
    close_page();
    light = 0, art_h = 160;
    land_setup(0);
}

/* Centred Now Playing opened by a pick, full screen or under the status bar: Cover Flow's page 26 rows down, as on the
   Q2, and a square image. */
static void centred_page(int full, int side) {
    layout_centred = 1;
    ((int *)page->raw)[W_Y / 4] = 26;
    memcpy(np_win_box, full ? (int[]){ 0, 0, 375, 320 } : (int[]){ 0, 26, 375, 294 }, 16);
    np_art_box[0] = (375 - side) / 2, np_art_box[1] = full ? 12 : 8, np_art_box[2] = np_art_box[3] = side;
}
static void centred_off(void) {
    layout_centred = card_centred = 0, np_ground_is = 0;
    memcpy(np_win_box, (int[]){ 0, 0, 375, 294 }, 16);
    memcpy(np_art_box, (int[]){ SPOT_ART_X, NP_IPOD_ART_Y, NP_IPOD_ART, NP_IPOD_ART + 40 }, 16);
}
#define GROUND 0xff3c2814u /* a color_t: red 20, green 40, blue 60 */
#define GROUND_BGRA 0xff14283cu

/* Now Playing's window as it paints: its ground, its art's own paint, then the landing over it. */
static void centred_paint(int full) {
    screen_on = 1, screen_at[0] = 0, screen_at[1] = full ? 0 : 26, fills = 0;
    for (int i = 0; i < 375 * 320; ++i) screen[i] = i / 375 >= screen_at[1] ? GROUND_BGRA : 0xff777777u; /* the bar */
    int *a = (int *)W(np_art)->raw;
    screen_at[0] += a[0], screen_at[1] += a[1];
    coverflow_paint(np_art, land_canvas);
    screen_at[0] -= a[0], screen_at[1] -= a[1];
    coverflow_paint(np_win, land_canvas);
    screen_on = 0;
}
static void centred_landing(void) {
    land_setup(1);
    for (int k = 0; k < 4; ++k) { /* full screen or not, the cover square or wide */
        int full = !(k & 1), side = full ? 209 : 187, top = full ? 12 : 26 + 8, left = (375 - side) / 2;
        art_h = k & 2 ? 120 : 160;
        light = k == 3, card_page = light ? GROUND_BGRA & 0xffffffu : 0; /* card paper, no cover colour */
        widget *panel = land_panel("Folder"), *row = row_under(panel, 0);
        centred_page(full, side);
        np_ground_is = 0; /* Now Playing has not read its cover yet: the paper */
        navs = 0, clock_ms = 1000;
        row->click(row->ctx, 0);
        assert(coverflow_landing() && land_tex);
        unsigned *tex = land_tex; /* a wide cover's bars: none, for the ground to show */
        assert(!tex[80] == !!(k & 2) && !tex[159 * 160 + 80] == !!(k & 2) && tex[80 * 160 + 80] >> 24 == 255);
        int (*press)(const void *) = timer_fn;
        press(0);
        int (*tick)(const void *) = timer_fn;
        assert(navs == 1 && coverflow_landing() && frames == 2 && timer_ms == 16);
        /* the first paint: the panel where it stood on the screen, 26 + 9 down, in either window */
        centred_paint(full);
        assert(screen[(35 + 120) * 375 + 45] == 0xff302010u && screen[(35 + 284) * 375 + 40 + 293] == 0xff302010u);
        assert(screen[319 * 375] == (0xff000000u | card_page)); /* the paper, to the screen's last row */
        assert(screen[0] == (full ? 0xff000000u : 0xff777777u)); /* and its first, but under a status bar */
        /* the cover read meanwhile: its colour comes in with Now Playing, in every pixel off the face */
        if (!light) np_ground_is = GROUND;
        assert(land_run(tick, 1200) == 8);
        centred_paint(full);
        if (light) assert(screen[319 * 375] == GROUND_BGRA); /* the paper's veil */
        assert(land_run(tick, 1300) == 8 && coverflow_turning());
        centred_paint(full);
        assert(screen[319 * 375] == GROUND_BGRA && screen[319 * 375 + 374] == GROUND_BGRA);
        /* landed: held at the art's place in its own paint, the ground round it and under its bars */
        assert(land_run(tick, 1600) == 0 && !coverflow_turning() && coverflow_landing());
        centred_paint(full);
        for (int y = 0; y < 320; ++y) for (int x = 0; x < 375; ++x) {
            unsigned p = screen[y * 375 + x];
            int in = x >= left && x < left + side && y >= top && y < top + side;
            int v = in ? (y - top) * 160 / side : 0;
            if (!in) assert(p == (!full && y < 26 ? 0xff777777u : GROUND_BGRA));
            else { /* between the texel there and those beside it, or a wide cover's bar */
                int u = (x - left) * 160 / side, lo[3] = { 255, 255, 255 }, hi[3] = { 0 }, bar = 0;
                for (int dv = -1; dv <= 1; ++dv) for (int du = -1; du <= 1; ++du)
                    if (v + dv >= 0 && v + dv < 160 && u + du >= 0 && u + du < 160) {
                        unsigned t = tex[(v + dv) * 160 + u + du];
                        bar |= !t;
                        for (int c = 0; t && c < 3; ++c) {
                            int b = (int)(t >> 8 * c & 255);
                            lo[c] = b < lo[c] ? b : lo[c], hi[c] = b > hi[c] ? b : hi[c];
                        }
                    }
                for (int c = 0; c < 3 && !(bar && p == GROUND_BGRA); ++c)
                    assert((int)(p >> 8 * c & 255) >= lo[c] && (int)(p >> 8 * c & 255) <= hi[c]);
            }
        }
        assert(screen[(top + side / 2) * 375 + 187] != GROUND_BGRA);
        /* handed over as Left's: to its own art once that is this song's */
        np_ready = 1, clock_ms += 50;
        assert(tick(0) == 0 && invalidated == np_art);
        land_gone_all(panel);
        fills = 0, coverflow_paint(np_art, land_canvas);
        assert(!fills); /* and its paint its own again */
        close_page(), shim_queue = 0; /* the page's own */
        assert(!frames);
        centred_off();
    }
    light = 0, card_page = 0, art_h = 160;
    /* What it can't land on: Now Playing as it opened, nothing left. The art past each edge, no memory for the taller
       frame, a window lower than Cover Flow's page. */
    for (int k = 0; k < 6; ++k) {
        widget *panel = land_panel("Folder"), *row = row_under(panel, 0);
        centred_page(1, 209);
        if (k == 0) np_art_box[0] = -1;
        if (k == 1) np_art_box[1] = -1;
        if (k == 2) np_art_box[0] = 375 - 208;
        if (k == 3) np_art_box[1] = 320 - 208;
        if (k == 5) np_win_box[1] = 40;
        navs = 0, row->click(row->ctx, 0);
        int (*press)(const void *) = timer_fn;
        frame_fail = k == 4;
        press(0);
        frame_fail = 0;
        assert(navs == 1 && !coverflow_landing() && !land_tex && !land_back && frames == 1 && panel->visible);
        centred_off();
        close_page(), shim_queue = 0;
    }
    land_setup(0);
}

/* Return from Centred (back_close): the panel shut at once, and the cover flies from where Centred had it to the shelf.
   Full screen its top 14 rows start over the status bar, drawn there with no step at the seam; the cover's colour gives
   way to the shelf's paper, everywhere at once, over back_at ms; and at the end the screen is the still shelf's. */
int land_key(unsigned), back_frame(void);
static widget *back_bar;
static unsigned bar_px(int x, int y) { return 0xff000000u | (unsigned)(200 - y) * 0x010101u; }
/* A frame as the window manager paints it; bar_last: the bar after the page, the other order. */
static void back_screen(int bar_last) {
    widget *sl = slide(), *covers = &w[sl->parent];
    screen_on = 1, fills = 0;
    for (int pass = 0; pass < 2; ++pass) {
        if (pass == bar_last) {
            for (int i = 0; i < 26 * 375; ++i) screen[i] = bar_px(i % 375, i / 375);
            screen_at[0] = screen_at[1] = 0;
            coverflow_paint(back_bar, land_canvas);
        } else {
            for (int i = 26 * 375; i < 320 * 375; ++i) screen[i] = 0xff000000u; /* the page, its captions left out */
            screen_at[0] = 0, screen_at[1] = 26;
            coverflow_paint(sl, land_canvas);
            coverflow_paint(covers, land_canvas);
            coverflow_paint(page, land_canvas);
        }
    }
    screen_on = 0;
}
/* Centred opened by a pick, its cover landed (or, short of memory, never flown) and the page under it: ready to close. */
static void centred_opened(int full, int side, unsigned ground) {
    widget *panel = land_panel("Folder"), *row = row_under(panel, 0);
    centred_page(full, side);
    ((int *)page->raw)[W_W / 4] = 375, ((int *)page->raw)[W_H / 4] = 294;
    back_bar = placed(make(0, "view"), 0, 0, 375, 26);
    *(void **)system_bar = back_bar;
    np_ground_is = ground, np_ready = 1, clock_ms = 1000;
    row->click(row->ctx, 0);
    if (coverflow_landing()) {
        int (*press)(const void *) = timer_fn;
        press(0);
        int (*tick)(const void *) = timer_fn;
        centred_paint(full);
        land_run(tick, 1600);
        clock_ms += 50;
        assert(tick(0) == 0);
    }
    assert(!coverflow_landing() && np_close && frames == 1);
    timer_fn = 0;
    wm_stack[0] = page, wm_stack[1] = np_win, wm_n = 2;
}
static void centred_closed(void) {
    pressed = 0;
    close_page(), shim_queue = 0;
    assert(!frames);
    wm_n = 0, *(void **)system_bar = 0, np_ready = 0, np_close = 0, timer_fn = 0;
    centred_off();
}
/* Left and both sizes of Centred: the player's image arrives late.
   One-pixel stripes across its middle; the upper right and lower left must not trade places. */
static void player_flights(void) {
    static unsigned left[NP_IPOD_ART * (NP_IPOD_ART + 40)];
    land_setup(1);
    cf_style_t *c = &shim_themes[1].cf;
    c->land_back_ms = shipped.land_back_ms, c->land_back_at = shipped.land_back_at;
    c->land_back_step = shipped.land_back_step, c->land_back_out = shipped.land_back_out;
    for (int k = 0; k < 6; ++k) {
        int flat = k > 0 && k < 4, full = k == 1, fail = k >= 3, n = flat ? (full ? NP_CENT_ART : 187) : NP_IPOD_ART;
        widget *panel = land_panel("Folder"), *row = row_under(panel, 0);
        if (flat) centred_page(full, n);
        back_bar = placed(make(0, "view"), 0, 0, 375, 26);
        *(void **)system_bar = back_bar;
        clock_ms = 1000, player_reads = np_ready = 0;
        row->click(row->ctx, 0);
        int (*press)(const void *) = timer_fn;
        press(0);
        int (*tick)(const void *) = timer_fn;
        player_side = (unsigned)(flat ? n : 2 * n);
        for (unsigned y = 0; y < player_side; ++y) for (unsigned x = 0; x < player_side; ++x)
            player_art[y * player_side + x] = y < player_side / 3 ? 0xff0000ffu :
                                              x < player_side / 3 ? 0xffff0000u : x % 2 ? ~0u : 0xff000000u;
        image_base_set_image(np_art, "player.jpg");
        land_paint_now();
        assert(land_run(tick, 1240) == 8 && land_back && land_tex && !player_reads);
        /* Left needs 647 KiB over the 16 MiB reserve for the frame and its
           temporary texture. A KiB short, don't even load the player's bitmap. */
        int low = k == 5;
        if (!flat) mem_kb = 16384 + 647 - low;
        np_ready = 1, calloc_fail = fail && !low;
        assert(tick(0) == 8 && land_ends_at(1240 + shipped.land_ms));
        assert(land_run(tick, 1490) == 8 && !land_back);
        calloc_fail = 0;
        assert(player_reads == !low && !!player_tex == !fail && !!land_tex == fail);
        if (!fail) {
            /* The last moving frame must already show Now Playing's fine lines.
               Left's slant samples them in perspective and settles a few ticks earlier. */
            if (!flat) slant_render(left, n, n, n + 40, player_art, 2 * n, scheme()->paper & 255);
            const unsigned *still = flat ? player_art : left;
            for (int before = flat ? 8 : 56; before > 0; before -= 16) {
                assert(land_run(tick, 1240 + shipped.land_ms - before) == 8 && land_paint_now() == 1);
                int edge = before > 8; /* partial coverage until the last tick */
                for (int j = 12; j < n - 12; ++j) {
                    const unsigned *row = shown + (np_art_box[1] + j) * 375 + np_art_box[0];
                    assert(!memcmp(row + edge, still + j * n + edge, (n - 2 * edge) * 4));
                }
            }
        }
        assert(land_run(tick, 1240 + shipped.land_ms) == 0);
        clock_ms += 50;
        if (fail) assert(!tick(0)); /* the usual hold with the small picture */
        assert(!coverflow_landing() && !player_tex && !land_tex && player_reads == !low);
        wm_stack[0] = page, wm_stack[1] = np_win, wm_n = 2, timer_fn = 0;
        if (fail && !low) mem_kb = 1;
        np_close(np_close_ctx, 0);
        coverflow_slant_close(); /* np_gone: Return must own the pixels it still needs */
        mem_kb = ~0u, top_window = page;
        assert(timer_fn && !!player_tex == !fail && player_reads == 2u - fail - low);
        back_screen(full);
        if (!fail) {
            int x = np_art_box[0], y = np_art_box[1] + (full ? 0 : 26);
            assert(screen[(y + n / 5) * 375 + x + n / 2] == 0xffff0000u);
            assert(screen[(y + n / 2) * 375 + x + n / 5] == 0xff0000ffu);
            if (flat) for (int i = n / 2; i < n - 4; ++i)
                assert(screen[(y + n / 2) * 375 + x + i] == (i % 2 ? ~0u : 0xff000000u));
            if (!flat) for (int j = 12; j < n - 12; ++j) for (int i = 0; i < n; ++i)
                assert(screen[(y + j) * 375 + x + i] == texel(left[j * n + i]));
            if (full) assert(screen[18 * 375 + 187] == 0xffff0000u);
        }
        clock_ms += 610;
        assert(timer_fn(0) == 8);
        back_screen(!full);
        assert(!land_key(KEY_NEXT) && !player_tex);
        player_side = 0;
        centred_closed();
    }
    c->land_back_ms = c->land_back_at = c->land_back_step = c->land_back_out = 0;
    land_setup(0);
}
static void centred_way_back(void) {
    land_setup(1);
    cf_style_t *c = &shim_themes[1].cf;
    c->land_back_ms = shipped.land_back_ms, c->land_back_at = shipped.land_back_at;
    c->land_back_step = shipped.land_back_step, c->land_back_out = shipped.land_back_out;
    assert(c->land_back_ms == 600 && c->land_back_at == 250);
    static unsigned still[320 * 375], first[320 * 375];
    for (int k = 0; k < 18; ++k) { /* 0, 1: full screen (the bar painted first, then last); 2: under the bar; 3: no colour read;
                                      then what has no flight, and what cuts one short */
        int full = k != 2, side = full ? 209 : 187, top = full ? 12 : 34, left = (375 - side) / 2, last = k == 1;
        centred_opened(full, side, k == 3 ? 0 : GROUND);
        if (k == 4) card_centred = 1;
        if (k == 5) shim_queue = 0;                          /* nothing playing */
        if (k == 6) wm_stack[0] = back_bar;                  /* another page under it */
        if (k == 7) frame_fail = 1;                          /* no memory for the bar's part */
        if (k == 8) ((int *)W(np_art)->raw)[W_H / 4] = 208;  /* not square */
        if (k == 9) *(void **)system_bar = 0;                /* no bar to draw over */
        if (k == 10) ((int *)back_bar->raw)[W_H / 4] = 20;   /* a gap between the bar and the shelf */
        if (k == 11) ((int *)W(np_art)->raw)[W_Y / 4] = 80;  /* past the shelf's foot */
        if (k == 12) reduce_motion = 1;
        if (k == 13) timer_fail = 1;
        int held = frames;
        np_close(np_close_ctx, 0);
        top_window = page;
        if (k >= 4 && k <= 13) {
            int shut = k >= 12; /* no motion, but the shelf all the same */
            assert(!timer_fn && frames == held && slide()->visible == shut);
            frame_fail = timer_fail = reduce_motion = card_centred = 0;
            goto done;
        }
        int (*back)(const void *) = timer_fn;
        assert(back && timer_ms == 16 && slide()->visible && frames == held + full);
        /* the first frame: the cover where Centred had it, whole across the seam, on Centred's colour */
        unsigned ground = k == 3 ? 0xff000000u : GROUND_BGRA, t0 = clock_ms;
        back_screen(last);
        memcpy(first, screen, sizeof first);
        for (int y = 0; y < 320; ++y) for (int x = 0; x < 375; ++x) {
            unsigned p = screen[y * 375 + x];
            int in = x >= left && x < left + side && y >= top && y < top + side;
            if (!in && x > left - 12 && x < left + side + 12) assert(p == (!full && y < 26 ? bar_px(x, y) : ground));
        }
        int rows = 0;
        for (int y = top; y < top + side; ++y) rows += screen[y * 375 + 187] != ground;
        assert(rows > side * 9 / 10);
        /* on: the same frame whichever paints first, the ground one colour above, beside and below the shelf */
        for (int at = 16; at < 900; at += 16) {
            clock_ms = t0 + (unsigned)at;
            invalidated = 0, page_repaints = bar_repaints = 0;
            if (k == 14 && at > 300) top_window = np_win; /* a page over it */
            if (k == 15 && at > 300) pressed = 1;         /* a touch */
            if (k == 16 && at > 300) { /* the wheel: over at once, its own work still to do */
                assert(!land_key(KEY_NEXT) && frames == 1 && !back_frame());
                break;
            }
            if (k == 17 && at > 300) break;               /* Cover Flow closing */
            int more = back(0);
            if (k >= 14 && at > 300) {
                assert(more == 0 && frames == 1);
                break;
            }
            assert(more == (at < 900 ? 8 : 0));
            /* outside the shelf's frame, only what changes: the page as long as the ground fades and once more, the bar
               also under the cover, and nothing once that is clear of it */
            int fading = at < c->land_back_at + 16;
            assert(page_repaints == fading && (!fading || bar_repaints == full));
            if (at == 304) assert(bar_repaints == full);
            if (at > 800) assert(!bar_repaints);
            back_screen(last);
            memcpy(still, screen, sizeof still);
            back_screen(!last);
            if (full) assert(!memcmp(still, screen, sizeof still));
            if (at < 250) {
                unsigned a = screen[319 * 375 + 5], b = screen[(26 + c->view_h - 1) * 375 + left - 40];
                for (int i = 0; i < 24; i += 8) assert(abs((int)(a >> i & 255) - (int)(b >> i & 255)) <= 2);
            } else if (at >= 256 + 16)
                assert(screen[319 * 375 + 5] == 0xff000000u);
            if (at == 304 && full) { /* the cover between the two: over the bar still, its columns unbroken at the seam */
                int over = 0;
                for (int x = 0; x < 375; ++x) over += screen[25 * 375 + x] != bar_px(x, 25);
                assert(over > 170 && over < 209);
            }
        }
        if (k < 14) { /* the end: the shelf at rest, the bar its own, the strip gone */
            clock_ms = t0 + 900;
            assert(back(0) == 0 && frames == 1);
            back_screen(last);
            for (int i = 0; i < 26 * 375; ++i) assert(screen[i] == bar_px(i % 375, i / 375));
            memcpy(still, screen, sizeof still);
            clock_ms += 5000, back_screen(last);
            assert(!memcmp(still, screen, sizeof still) && memcmp(still, first, sizeof still));
        }
    done:
        centred_closed();
    }
    c->land_back_ms = c->land_back_at = c->land_back_step = c->land_back_out = 0;
    land_setup(0);
}
/* A cover not square, Return from Centred: its bars are Centred's ground until the cover leaves, as round it, and the
   shelf's black at the end; the picture between them is never touched, and nor is the slot's texture once a frame is drawn. */
static void centred_way_back_bars(void) {
    land_setup(1);
    cf_style_t *c = &shim_themes[1].cf;
    c->land_back_ms = shipped.land_back_ms, c->land_back_at = shipped.land_back_at;
    c->land_back_step = shipped.land_back_step, c->land_back_out = shipped.land_back_out;
    static unsigned end[320 * 375];
    static const int sizes[][2] = { { 160, 120 }, { 120, 160 }, { 2, 160 }, { 1, 160 }, { 160, 1 } };
    for (unsigned s = 0; s < sizeof sizes / sizeof *sizes; ++s) for (int k = 0; k < 6; ++k) {
        /* Either page in dark or Light Mode on a colour, or in Light Mode on its paper. */
        int full = k & 1, half = k / 2, side = full ? 209 : 187, top = full ? 12 : 34, left = (375 - side) / 2;
        art_w = sizes[s][0], art_h = sizes[s][1];
        int tall = art_w < art_h;
        light = half > 0, card_page = half == 2 && full ? 0xe0c8b0 : 0;
        centred_opened(full, side, half < 2 ? GROUND : 0);
        np_close(np_close_ctx, 0);
        top_window = page;
        int (*back)(const void *) = timer_fn;
        assert(back);
        unsigned t0 = clock_ms, picture = 0;
        /* one bar's middle and the other's */
        int at[2][2] = { { left + (tall ? 14 : side / 2), top + (tall ? side / 2 : 16) },
                         { left + (tall ? side - 15 : side / 2), top + (tall ? side / 2 : side - 17) } };
        for (int ms = 0; ms < 250; ms += 16) {
            clock_ms = t0 + (unsigned)ms;
            if (ms) back(0);
            back_screen(ms / 16 % 2); /* alternate paint order */
            for (int i = 0; i < 2; ++i) {
                unsigned p = screen[at[i][1] * 375 + at[i][0]];
                assert(p == screen[(top + side + 6) * 375 + 187]); /* the shelf, under the cover */
                if (!ms) assert(p == (half < 2 ? GROUND_BGRA : 0xff000000u | (scheme()->paper & 0xffffffu)));
            }
            /* A single row or column lands on texel 79, just short of the centre. */
            unsigned p = screen[(top + side / 2 - 1) * 375 + 186];
            if (!ms) picture = p;
            assert(p == picture && p != 0xff000000u && p != screen[at[0][1] * 375 + at[0][0]]);
        }
        int x = tall ? 187 - 70 : 187, y = 26 + cfs.top + (tall ? 80 : 10);
        clock_ms = t0 + 700, back(0), back_screen(0);
        unsigned bar = screen[y * 375 + x] & 0xffffffu;
        assert(light ? bar && bar < (scheme()->paper & 0xffffffu) : !bar);
        clock_ms = t0 + 900;
        assert(back(0) == 0);
        back_screen(0);
        memcpy(end, screen, sizeof end);
        assert(end[y * 375 + x] == 0xff000000u && end[y * 375 + (tall ? 187 + 70 : 187)] == 0xff000000u);
        clock_ms += 5000, back_screen(0);
        assert(!memcmp(end, screen, sizeof end));
        centred_closed();
    }
    /* Even without a landing the shelf knows which texels are bars. */
    art_w = 160, art_h = 120, light = 0, card_page = 0;
    mem_kb = 1000;
    centred_opened(1, 209, GROUND);
    mem_kb = ~0u;
    np_close(np_close_ctx, 0), top_window = page;
    assert(timer_fn);
    back_screen(0);
    assert(screen[28 * 375 + 187] == GROUND_BGRA && screen[28 * 375 + 78] == GROUND_BGRA);
    centred_closed();
    art_w = art_h = 160;
    c->land_back_ms = c->land_back_at = c->land_back_step = c->land_back_out = 0;
    land_setup(0);
}

/* Reduce Motion: Centre on a cover shows its album's panel at once and Return the covers; a track plays with Now Playing
   open at once, the panel standing as it was. Turned on or off while a turn or a landing runs, what runs ends by itself. */
static void reduced_motion(void) {
    land_setup(1);
    for (int mid = 0; mid < 2; ++mid) { /* on before the page opens; on with the panel turning */
        reduce_motion = !mid;
        open_page();
        int created = frame_asks, captured = offline_asks;
        frame_fail = !mid; /* no room for a turn, still room for the panel */
        laid_out = 0;
        widget *s = slide(), *cv = &w[s->parent];
        int a = 0;
        while (strcmp(names[a], "Folder")) ++a;
        *(int *)(s->raw + SLIDE_INDEX) = a, *(int *)(s->raw + SLIDE_OFFSET) = 0;
        w[s->kids[a]].click(w[s->kids[a]].ctx, 0);
        int (*f)(const void *) = timer_fn;
        timer_fn = 0, f(0);
        if (mid) {
            assert(coverflow_turning() && timer_fn);
            reduce_motion = 1, f = timer_fn, clock_ms += 270;
            assert(f(0) == 0);
            timer_fn = 0;
        }
        widget *panel = panel_of();
        assert(!coverflow_turning() && !timer_fn && panel && panel->visible && frames == 1 && !s->visible);
        assert(laid_out == panel);
        frame_fail = 0;
        static int canvas[32];
        static char lcd[0x200];
        *(void **)((char *)canvas + CANVAS_LCD) = lcd;
        moves = 0;
        coverflow_paint(cv, canvas);
        assert(moves == 2); /* the shelf parted around it, as at rest */
        top_window = page, navs = 0;
        widget *row = row_under(panel, 0);
        unsigned asks = mem_asks;
        row->click(row->ctx, 0);
        assert(navs == 1 && !strcmp(nav_to, "playing_page") && !coverflow_landing() && !land_tex && !land_back);
        assert(frames == 1 && panel->visible && mem_asks == asks && !timer_fn);
        top_window = page;
        key(KEY_RETURN);
        assert(!coverflow_turning() && !timer_fn && s->visible && cv->visible && !cv->numb && frames == 1);
        assert(frame_asks == created + mid && offline_asks == captured + mid); /* only the animated open */
        close_page();
        assert(!frames);
    }
    /* Off again: the turn and the landing. On with the cover in flight: it lands all the same. */
    reduce_motion = 0;
    widget *panel = land_panel("Folder"), *row = row_under(panel, 0);
    row->click(row->ctx, 0);
    int (*press)(const void *) = timer_fn;
    assert(coverflow_landing() && press);
    press(0);
    int (*tick)(const void *) = timer_fn;
    land_paint_now();
    reduce_motion = 1;
    land_run(tick, clock_ms + shipped.land_ms);
    assert(coverflow_landing() && !coverflow_turning());
    np_ready = 1, clock_ms += 50;
    assert(tick(0) == 0);
    np_ready = 0;
    land_gone_all(panel);
    close_page();
    reduce_motion = 0;
    land_setup(0);
}

/* Reduce Motion and the thumb: the covers follow the finger, and the pass that sees it lift lands them on the album they'd
   have come to rest on without it: from part-way, a fast turn, the way into letters, letters held or (Fast Navigation off)
   named as the covers go, and either way round. late: turned on only with the coast or the fold under way. */
static void reduced_thumb(void) {
    const cf_style_t fixture = shim_themes[1].cf;
    shim_themes[1].cf = shipped;
    int seen[5] = { 0 }; /* albums, the entry, letters, Fast Navigation off's, a fold */
    for (int big = 0; big < 2; ++big) {
        big_library = big;
        open_classic();
        widget *s = slide(), *cv = &w[s->parent];
        int *index = (int *)(s->raw + SLIDE_INDEX), *offset = (int *)(s->raw + SLIDE_OFFSET);
        top_window = page;
        th_pass(0, 17);
        for (int rate = 20; rate <= 190; rate += 17)
            for (int ms = 100; ms <= 2600; ms += 230)
                for (int k = 0; k < 8; ++k) { /* on, back, late */
                    static int rest, lit;
                    int on = k & 1, back = k >> 1 & 1, late = k >> 2;
                    reduce_motion = 0, *index = 3, clock_ms += 3000;
                    th_rest();
                    reduce_motion = on && !late;
                    unsigned was = letter_shown;
                    letter_shown = 0;
                    th_down();
                    for (int t = 0, u = 0; t < ms; t += 17) {
                        int to = (int)(rate * 200 / 36.f * (float)(t + 17) / 1000);
                        th_pass(back ? to - u : u - to, 17), u = to;
                    }
                    int jump = th[T_JUMP] != 0, entry = jump && th[T_ENTER] > 0;
                    wheel_held = 0, th_pass(0, 17); /* under contact_ms: still the finger's */
                    if (late) for (int i = 0; i < 400 && th[T_ON] && (jump ? !th[T_FOLD] : i < 4); ++i) th_pass(0, 17);
                    if (!on) {
                        lit = letter_shown != 0, letter_shown = was;
                        th_rest(), rest = *index;
                        continue;
                    }
                    seen[entry ? 1 : jump ? 2 : lit ? 3 : 0] = 1, seen[4] |= th[T_FOLD] != 0;
                    letter_shown = was;
                    reduce_motion = 1;
                    for (int i = 0; i <= shipped.contact_ms / 17; ++i) th_pass(0, 17); /* as th_rest's passes */
                    assert(*offset == -(int)th[T_GOAL] * shipped.stride && th[T_POS] == th[T_GOAL] && !th[T_FOLD] && !th[T_JUMP] && !th[T_VEL] && !th[T_LEAD] && !th[T_ARCH]);
                    char named[64];
                    snprintf(named, sizeof named, "%s", album_caption(cv));
                    th_rest();
                    assert(*index == rest && !strcmp(named, names[rest]) && !strcmp(album_caption(cv), named));
                }
        /* Fast Navigation off: arcs with a short lift each add up to letters, on as off. */
        for (int on = 0; !big && on < 2; ++on) {
            reduce_motion = on, *index = 3, clock_ms += 3000;
            int l0 = letters;
            for (int arc = 0; arc < 6; ++arc) {
                th_down();
                th_spin(100, 725);
                wheel_held = 0;
                for (int i = 0; i < 5; ++i) th_pass(0, 17);
            }
            assert(letters > l0);
            th_rest();
            assert(!*offset);
        }
        /* A tap before the lift registers mustn't open the album named ahead of the moving covers.
           Once landed, the next tap steps one cover even while the count towards letters drains. */
        for (int on = 0; !big && on < 2; ++on) {
            reduce_motion = on, *index = 3, clock_ms += 3000;
            th_down();
            for (int i = 0; i < 24; ++i) th_pass(-9, 17);
            wheel_held = 0;
            th_pass(0, 17);
            assert(th[T_ON] && th[T_POS] != th[T_GOAL]);
            int at = *index, from = *offset, mid = CF_TOP + 80, g = glides;
            touch_at(EVT_POINTER_DOWN, CF_CX, mid, clock_ms);
            assert(*index == at && *offset == from);
            touch_at(EVT_POINTER_UP_BEFORE, CF_CX, mid, clock_ms + 80);
            assert(!timer_fn && glides == g);
            for (int i = 0; i < 4; ++i) th_pass(0, 17);
            assert(th[T_ON]);
            int side = CF_CX + CF_X1 * CF_EYE / (CF_EYE + CF_Z1);
            touch_at(EVT_POINTER_DOWN, side, mid, clock_ms);
            touch_at(EVT_POINTER_UP_BEFORE, side, mid, clock_ms + 80);
            cf_thumb(th);
            assert(on ? !th[T_ON] && glides == g + 1 && glide_goal == -shipped.stride
                      : th[T_ON] && glides == g && *index == at);
            th_rest();
        }
        leave_page();
    }
    for (int i = 0; i < 5; ++i) assert(seen[i]);
    reduce_motion = 0, big_library = 1;
    shim_themes[1].cf = fixture;
}

