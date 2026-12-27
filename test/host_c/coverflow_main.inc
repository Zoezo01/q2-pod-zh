int main(void) {
    big_library = 1; /* every test of letters, years and half copies; off: unlettered_sorts, half_art */
    /* Titles come from tags, unchanged; missing tags retain filename/CUE fallbacks. */
    char track[0x60] = {0}, name[512];
    *(const char **)(track + REC_NAME) = "01 - File.flac";
    *(const char **)(track + REC_PATH) = "/music/01 - File.flac";
    *(const char **)(track + REC_TITLE) = "Tagged title.flac";
    assert(!strcmp(track_name(name, sizeof name, track), "Tagged title.flac"));
    *(const char **)(track + REC_TITLE) = "";
    assert(!strcmp(track_name(name, sizeof name, track), "01 - File"));
    *(const char **)(track + REC_TITLE) = 0;
    assert(!strcmp(track_name(name, sizeof name, track), "01 - File"));
    *(const char **)(track + REC_NAME) = "CUE title";
    assert(!strcmp(track_name(name, sizeof name, track), "CUE title"));
    /* The stock scan flags are raw addresses in the device ABI; map them here. */
    assert(mmap((void *)(SCAN_THREAD & ~4095), 4096, PROT_READ | PROT_WRITE,
                MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0) != MAP_FAILED);
    deque staging = {0};
    shim_dir = &staging;
    frame_fail = 1; /* the flat fallback first: stock images on the slide_menu */
    mkdir(PEQ_ROOT, 0755); mkdir(PEQ_ROOT "/mnt", 0755); mkdir(PEQ_ROOT "/mnt/mmc", 0755); mkdir(PEQ_ROOT "/music", 0755);

    /* An empty library, or one being scanned, shows the message and builds nothing. */
    open_page();
    assert(!strcmp(title(), "Update Library first") && !slide() && queries == 1);
    /* Every list (message, progress, tracks) comes from list(): iPod rows are transparent, so its
       list_view paints black itself rather than the theme's light card. */
    int lists = 0;
    for (int i = nw; i > page - w; --i) if (!strcmp(w[i].type, "list_view")) { assert((unsigned)w[i].bg == 0xff000000u); ++lists; }
    assert(lists == 1);
    key(KEY_RETURN); close_page();
    album("Cover", "cover.jpg");
    *(volatile int *)SCAN_THREAD = 1;
    open_page();
    assert(!strcmp(title(), "Update Library first") && queries == 1 && !calls);
    close_page();
    *(volatile int *)SCAN_DONE = 1;

    /* With embedded art failing, cover.jpg beats folder.jpg; with no art an empty marker makes the
       placeholder show. Folder art takes only the parse lock. */
    char both[600];
    snprintf(both, sizeof(both), PEQ_ROOT "/music/Cover/folder.jpg");
    fclose(fopen(both, "w"));
    album("Folder", "folder.jpg");
    album("Embedded", 0);
    embedded_fails = 1;
    rescan();
    open_page();
    assert(calls == 2 && !strcmp(made[0], "cover.jpg") && !strcmp(made[1], "folder.jpg"));
    assert(size("Cover") == 9 && size("Folder") == 10 && size("Embedded") == 0 && !tmp_files());
    widget *s = slide();
    assert(s && s->nkids == 3 && !strncmp(w[s->kids[0]].image, "file://", 7));
    close_page();
    album("None", 0);
    rescan();
    open_page();
    assert(calls == 2 && size("None") == 0 && !tmp_files());
    s = slide(); /* Cover and Folder have art; Embedded and None the placeholder; nothing after them */
    int with_art = 0, bare = 0;
    for (int i = 0; i < 4; ++i) {
        if (!strncmp(w[s->kids[i]].image, "file://", 7)) ++with_art;
        else if (!strcmp(w[s->kids[i]].image, PLACEHOLDER)) ++bare;
    }
    assert(with_art == 2 && bare == 2 && s->nkids == 4);
    close_page();

    /* A later open builds only the albums with no cache file; the marker is not retried. */
    album("New", "cover.jpg");
    rescan();
    open_page();
    assert(calls == 3 && !strcmp(made[2], "cover.jpg") && size("New") == 9);
    close_page();
    /* Only a cold open (the albums queried, or art to build) touches /mnt/data/q2-cf-trace, and
       removes it when it ends; a warm one leaves even a stale one alone. */
    mkdir(PEQ_ROOT "/mnt/data", 0755);
    fclose(fopen(PEQ_ROOT "/mnt/data/q2-cf-trace", "w"));
    open_page();
    assert(calls == 3 && !access(PEQ_ROOT "/mnt/data/q2-cf-trace", 0));
    close_page();
    rescan();
    open_page();
    assert(calls == 3 && access(PEQ_ROOT "/mnt/data/q2-cf-trace", 0));
    close_page();

    /* Cancel mid-build (Return on the progress screen) keeps the finished thumbnails, leaves no
       .tmp, and shows the covers; the next open resumes with the rest. */
    album("A", "cover.jpg"); album("B", "cover.jpg"); album("C", "cover.jpg");
    rescan();
    block_at = calls + 1;
    widget home;
    memset(&home, 0, sizeof(home));
    coverflow_home(&home, 0);
    page = &w[nw + 1];
    home.click(home.ctx, 0);
    while (!blocked) usleep(1000);
    assert(!strncmp(title(), "Preparing artwork", 17));
    int e[16] = {0}; e[EVENT_KEY / 4] = KEY_RETURN;
    w[16382].click(0, e);
    pthread_t t;
    joining = 0;
    pthread_create(&t, 0, release, 0); /* finish the album in hand once the cancel is set */
    run();
    pthread_join(t, 0);
    assert(size("A") == 9 && size("B") == 9 && size("C") == -1 && !tmp_files() && slide() && slide()->visible);
    close_page();
    block_at = -1;
    open_page();
    assert(size("C") == 9 && !strcmp(made[calls - 1], "cover.jpg"));

    /* Display settings' Refresh Cover Flow (coverflow_refresh_art) clears the cache and, at the next
       open, queries the albums again and rebuilds every one. Stock's Library covers go too, with
       AWTK's cached bitmaps, as the same names are written again. */
    int before = calls, q = queries, d = drops;
    close_page();
    mkdir(PEQ_ROOT "/mnt/mmc/.sldp", 0755);
    fclose(fopen(PEQ_ROOT "/mnt/mmc/.sldp/x0.jpg", "w"));
    coverflow_refresh_art();
    assert(size("Cover") == -1 && size("None") == -1);
    assert(access(PEQ_ROOT "/mnt/mmc/.sldp/x0.jpg", F_OK) && drops == d + 1);
    open_page();
    run();
    assert(calls == before + albums - 2 && size("None") == 0 && size("Embedded") == 0 && size("Cover") == 9);
    assert(queries == q + 1); /* Refresh always queries again */
    close_page();

    /* The album list outlives the page: reopening queries nothing until a songtable writer runs,
       and a list queried while one runs is not kept. */
    q = queries;
    open_page(); assert(queries == q && slide()); close_page();
    rescan(); /* each writer's hook is checked on the MIPS build (test/patch.py) */
    open_page(); assert(queries == ++q && slide()); close_page();
    open_page(); assert(queries == q); close_page();
    during_write = mid_write; rescan(); during_write = 0;
    assert(queries == ++q);
    open_page(); assert(queries == ++q); close_page();

    /* Low free space on the card skips the build: placeholders, no thread. */
    album("Tight", "cover.jpg");
    rescan();
    free_blocks = 4000; /* under 16 MB of 4 KB blocks */
    before = calls;
    open_page();
    assert(calls == before && size("Tight") == -1 && slide() && !strcmp(w[slide()->kids[albums - 1]].image, PLACEHOLDER));
    close_page();
    assert(loads == unloads);
    depth();
    restyle();
    classic_light_shelf();
    classic_light_step();
    classic_light_eye();
    classic_light_follow();
    rest_pinned();
    thumb_wheel();
    thumb_shipped();
    letters_176();
    arch();
    thumb_letters_held();
    letters_slide();
    lift_handoff();
    fold_flow();
    letters_entry();
    entry_handover();
    real_spins();
    letters_turn_back();
    short_letters();
    held_row();
    fold_clearance();
    fold_frames();
    enter_frames();
    edge_drawn();
    flip_frames();
    land_geometry();
    land_geometry_flat();
    land_frames();
    sorting();
    unlettered_sorts();
    by_years(0);
    by_years(1);
    open_page();
    while (saved_sort() != 0) press_sort();
    close_page();
    artist_only();
    unknown_card();
    same_name();
    disc_folders();
    audiobooks();
    ffmpeg_art();
    player_cover();
    flip_turn();
    land_lifecycle();
    land_clock();
    land_fallbacks();
    centred_landing();
    player_flights();
    centred_way_back();
    centred_way_back_bars();
    reduced_motion();
    scoped_pages();
    also_appears();
    action_covers_off();
    action_covers_off_mid_build();
    favourites_after_guests();
    cancel_build();
    usb_storage_mid_build();
    card_fills_mid_build();
    unknown_resume();
    playlist_art_files();
    playlist_art_crash();
    playlist_art_kills();
    playlist_art_replaced();
    playlist_art_order();
    playlist_art_gone();
    playlist_art_full();
    playlist_covers();
    playlist_covers_back();
    playlist_art_messy();
    /* Home: the player's cover for its type, once the player has parsed the current track
       (g_lastcover_url is its path), else the track album's Coverflow thumbnail, else the
       placeholder; reloaded only when the track or the usable cover changes, and only while Home
       is the painted top window. Both themes split the screen, the art itself in the right panel. */
    extern void coverflow_home_art(void *);
    /* The pan's texture is sharpened once, [-1,6,-1]/4 a side (home_sharpen), against its cubic
       B-spline's softness: rounded and clamped a channel, the ends their own neighbours; flat
       colour stays. */
    extern void home_sharpen(unsigned *, int, int);
    unsigned line[5] = { 0xff000000u, 0xffffffffu, 0xff000000u, 0xff515151u, 0xff204080u };
    home_sharpen(line, 5, 1);
    assert(line[0] == 0xff000000u && line[1] == 0xffffffffu && line[2] == 0xff000000u &&
           line[3] == 0xff726a5au && line[4] == 0xff143c8cu);
    unsigned flat[3] = { 0xff123456u, 0xff123456u, 0xff123456u };
    home_sharpen(flat, 3, 1); assert(flat[0] == 0xff123456u && flat[1] == 0xff123456u && flat[2] == 0xff123456u);
    /* Classic's slanted art (slant_render), a cover blue over red on white paper: the near edge the
       side high, unflipped; the far edge SLANT_FAR/256 of it, centred, its top row by coverage; under
       the near edge the mirror, red at about SLANT_REFLECT_A/256, fading to the paper by
       SLANT_REFLECT_PCT of the height. */
    extern void slant_render(unsigned *, int, int, int, const unsigned *, int, unsigned);
    {
        enum { S = 40, R = 50, T = 2 * S };
        static unsigned tex[T * T], fr[S * R];
        for (int i = 0; i < T * T; ++i) tex[i] = i < T * T / 2 ? 0xffff0000u : 0xff0000ffu;
        slant_render(fr, S, S, R, tex, T, 255);
#define CH(p, s) ((p) >> (s) & 255)
        assert(CH(fr[0], 16) == 255 && CH(fr[0], 0) < 16 && CH(fr[39 * S], 0) == 255 && CH(fr[39 * S], 16) < 16);
        assert(fr[S - 1] == 0xffffffffu && CH(fr[2 * S + S - 1], 0) > 100 && CH(fr[2 * S + S - 1], 0) < 140 &&
               fr[3 * S + S - 1] == 0xffff0000u && fr[30 * S + S - 1] == 0xff0000ffu);
        assert(CH(fr[40 * S], 8) > 170 && CH(fr[40 * S], 8) < 182 && CH(fr[44 * S], 8) > CH(fr[40 * S], 8) &&
               fr[49 * S] == 0xffffffffu);
#undef CH
    }
    /* Its one frame (coverflow_slant) serves local Now Playing and Classic's source page: keyed by
       the cover's url and pixels, so local, source, local each show their own, drawn
       again at each change of page and not while one stays; a new size closes it. */
    extern void coverflow_slant(void *, void *, unsigned), coverflow_slant_close(void);
    {
        enum { S = 40, R = 50 };
        static unsigned seen[3][S * R];
        static const char *const files[] = { PEQ_ROOT "/tmp/coverpic.jpg", PEQ_ROOT "/tmp/q2src.jpg" };
        void *art[2];
        mkdir(PEQ_ROOT "/tmp", 0755);
        for (int i = 0; i < 2; ++i) {
            FILE *f = fopen(files[i], "w"); fputs("jpg", f); fclose(f);
            art[i] = placed(make(0, "image"), 0, 0, S, R);
            snprintf(W(art[i])->image, sizeof W(art[i])->image, "file://%s", files[i]);
        }
        static const int order[] = { 0, 0, 1, 0 }; /* local, again, source, local */
        int before = frames, loaded = loads; /* coverflow_slant keeps stock's copy loaded: no unload to match */
        for (int k = 0, was = locks, drew = draws; k < 4; ++k) {
            coverflow_slant(art[order[k]], (void *)1, 255);
            assert(locks == was + (k != 1) && draws == drew + 1 && frames == before + 1);
            was = locks, drew = draws;
            unsigned *into = seen[k < 2 ? 0 : k - 1];
            for (int y = 0; y < R; ++y) memcpy(into + y * S, shown + y * CF_VIEW_W, S * 4);
        }
        assert(memcmp(seen[0], seen[1], sizeof seen[0]) && !memcmp(seen[0], seen[2], sizeof seen[0]));
        placed(art[0], 0, 0, S + 2, R + 2);
        coverflow_slant(art[0], (void *)1, 255);
        coverflow_slant_close();
        assert(frames == before);
        loads = loaded;
    }
    assert(mmap((void *)(MCL_POS & ~4095), 4096, PROT_READ | PROT_WRITE,
                MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0) != MAP_FAILED);
    deque queue = {0};
    shim_queue = &queue;
    home_art = make(0, "image");
    frame_fail = 1; /* no pan frame: covers show still (as a 16-bit or too long one), the image named */
    int *geo = (int *)W(home_art)->raw, asset[4] = { 0, 0, 375, 290 }, /* W_X, W_Y, W_W, W_H */
        split[4] = { HOME_SPLIT_W, 0, 375 - HOME_SPLIT_W, 290 };
    memcpy(geo, asset, sizeof asset);
    widget *win = make(0, "window");
    const char *art = W(home_art)->image, *player = "file://" PEQ_ROOT "/tmp/coverpic.jpg";
    mkdir(PEQ_ROOT "/tmp", 0755);
    FILE *f = fopen(PEQ_ROOT "/tmp/coverpic.jpg", "w"); fputs("jpg", f); fclose(f);
    coverflow_home(win, 0);
    assert(&w[insensitive] == W(home_art)); /* taps under a fitted cover still find the list */
    coverflow_home_art(page);
    assert(!*art);
    coverflow_home_art(win);
    assert(!strcmp(art, "default_album_home") && !memcmp(geo, split, sizeof split)); /* no size: the panel */
    queue.n = 2; queue.at[0] = records[0]; queue.at[1] = records[3]; /* "Cover" is cached, "None" is not */
    *(volatile int *)MCL_POS = 0;
    shim_covertype = 1;
    coverflow_home_art(win); /* the cover is still the previous track's */
    assert(strstr(art, "/mnt/mmc/.coverflow/") && size("Cover") > 0);
    snprintf(shim_lastcover, sizeof(shim_lastcover), "%s", paths[0]);
    timer_fn = 0;
    coverflow_home_art(win);
    assert(!strcmp(art, player));
    /* the player reuses the file for each track: its cached bitmap is dropped, not the last track's shown */
    assert(!strcmp(dropped, player));
    /* a paint drops its own invalidations: the whole screen repaints after it */
    assert(!wm_repaints && timer_fn && (timer_fn(0), wm_repaints == 1));
    /* Square, portrait and landscape still covers keep their proportions, just cover the panel and
       centre on it. */
    static const int covers[][4] = { { 160, 160, 290, 290 }, { 206, 290, 206, 290 },
                                     { 300, 200, 435, 290 }, { 100, 400, 188, 752 } };
    for (unsigned i = 0; i < 4; ++i) {
        art_w = covers[i][0], art_h = covers[i][1];
        *(volatile int *)MCL_POS = 1; coverflow_home_art(win); *(volatile int *)MCL_POS = 0; coverflow_home_art(win);
        int want[4] = { HOME_SPLIT_W + (375 - HOME_SPLIT_W - covers[i][2]) / 2, (290 - covers[i][3]) / 2,
                        covers[i][2], covers[i][3] };
        for (int k = 0; k < 4; ++k) assert(geo[k] == want[k]);
    }
    art_w = art_h = 160;
    /* The art's paint is clipped to the panel on screen (canvas origin at the art, window at y 30)
       from the background hook to the border hook; other widgets keep the clip. */
    extern void coverflow_home_clip(void *, void *, int);
    static char lcd[0x100]; /* the canvas's LCD: the pane saves and restores its fill */
    int canvas[32] = { geo[0], 30 + geo[1] }, full[4] = { 0, 0, 375, 320 }, want[4] = { HOME_SPLIT_W, 30, 375 - HOME_SPLIT_W, 290 };
    *(void **)((char *)canvas + CANVAS_LCD) = lcd;
    coverflow_home_clip(home_art, canvas, 1);
    assert(!memcmp(clip_rect, want, sizeof want));
    coverflow_home_clip(win, canvas, 0);
    assert(!memcmp(clip_rect, want, sizeof want));
    coverflow_home_clip(home_art, canvas, 0);
    assert(!memcmp(clip_rect, full, sizeof full));
    coverflow_home_clip(win, canvas, 1);
    assert(!memcmp(clip_rect, full, sizeof full));
    before = loads;
    coverflow_home_art(win);
    assert(loads == before);
    shim_covertype = 2; /* a folder image the player has not written: the cached thumbnail */
    coverflow_home_art(win);
    assert(strstr(art, "/mnt/mmc/.coverflow/"));
    *(volatile int *)MCL_POS = 1; shim_covertype = 1; /* next track, the old cover still in place */
    coverflow_home_art(win);
    assert(!strcmp(art, "default_album_home"));
    snprintf(shim_lastcover, sizeof(shim_lastcover), "%s", paths[3]);
    coverflow_home_art(win);
    assert(!strcmp(art, player) && loads == unloads);
    /* Issue #7: the next folder stock queues after a folder play carries no tags; with no player
       cover the art is the placeholder until the player's parsed tags name the cached album. */
    static char next[0x60];
    *(const char **)(next + REC_PATH) = "/mnt/mmc/Next/01.flac";
    queue.n = 3; queue.at[2] = next;
    *(volatile int *)MCL_POS = 2; shim_covertype = 3;
    snprintf(shim_lastcover, sizeof(shim_lastcover), "%s", "/mnt/mmc/Next/01.flac");
    coverflow_home_art(win);
    assert(!strcmp(art, "default_album_home"));
    snprintf(shim_id3, sizeof(shim_id3), "%s", "/mnt/mmc/Next/01.flac");
    snprintf(shim_id3 + ID3_ALBUM, 256, "%s", "Cover");
    snprintf(shim_id3 + ID3_ARTIST, 256, "%s", "Artist");
    coverflow_home_art(win);
    assert(strstr(art, "/mnt/mmc/.coverflow/") && loads == unloads);
    memset(shim_id3, 0, sizeof(shim_id3));
    queue.n = 2; *(volatile int *)MCL_POS = 1; shim_covertype = 1;
    snprintf(shim_lastcover, sizeof(shim_lastcover), "%s", paths[3]);
    coverflow_home_art(win);
    assert(!strcmp(art, player) && loads == unloads);
    /* Home layout from the asset's full-width list: Split narrows the list, its rows and their tap
       targets to HOME_SPLIT_W and shows the art; Full widens them (rows to HOME_FULL_ROW in Minimal,
       HOME_MODERN_ROW in Modern, labels ending before the chevron) and hides the art. Minimal's labels
       start after the dot, Modern's at HOME_MODERN_TEXT_X. */
    extern void coverflow_home_layout(void);
    home_list = make(0, "list_view");
    widget *sv = make(home_list, "scroll_view"), *row = make(sv, "view"), *label = make(row, "hscroll_label"),
           *tap = make(row, "image"), *all[] = { home_list, sv, row, tap };
    for (int i = 0; i < 4; ++i) *(int *)(all[i]->raw + W_W) = 375;
    int dot_x = HOME_DOT_X + HOME_DOT + HOME_DOT_GAP;
    *(int *)(label->raw + W_X) = dot_x;
    home_mode = 1;
    coverflow_home(win, 0);
    for (int i = 0; i < 4; ++i) assert(*(int *)(all[i]->raw + W_W) == (i < 2 ? 375 : HOME_FULL_ROW));
    assert(*(int *)(label->raw + W_W) == HOME_FULL_ROW - dot_x - HOME_LABEL_END && !W(home_art)->visible);
    before = loads;
    coverflow_home_art(win); /* hidden: nothing loads */
    assert(loads == before);
    home_mode = 0;
    coverflow_home_layout();
    for (int i = 0; i < 4; ++i) assert(*(int *)(all[i]->raw + W_W) == HOME_SPLIT_W);
    assert(*(int *)(label->raw + W_W) == HOME_SPLIT_W - dot_x - HOME_SPLIT_LABEL_END && W(home_art)->visible);
    coverflow_home_art(win);
    assert(loads == before + 2 && !strcmp(art, player)); /* home_tex tries it, then the still fill */
    classic = 2; /* Modern halves the screen: the 160px cover fills 290px from 187 + (188 - 290) / 2 */
    coverflow_home_layout();
    for (int i = 0; i < 4; ++i) assert(*(int *)(all[i]->raw + W_W) == HOME_SPLIT_W);
    assert(*(int *)(label->raw + W_X) == HOME_MODERN_TEXT_X &&
           *(int *)(label->raw + W_W) == HOME_SPLIT_W - HOME_MODERN_TEXT_X - HOME_MODERN_LABEL_END);
    coverflow_home_art(win);
    static const int modern_geo[4] = { 136, 0, 290, 290 };
    assert(loads == before + 4 && !strcmp(art, player) && !memcmp(geo, modern_geo, sizeof modern_geo));
    home_mode = 1;
    coverflow_home_layout();
    for (int i = 0; i < 4; ++i) assert(*(int *)(all[i]->raw + W_W) == (i < 2 ? 375 : HOME_MODERN_ROW));
    assert(*(int *)(label->raw + W_W) == HOME_MODERN_ROW - HOME_MODERN_TEXT_X - HOME_MODERN_LABEL_END && !W(home_art)->visible);
    classic = 0; home_mode = 0;
    coverflow_home_layout();
    assert(*(int *)(label->raw + W_X) == dot_x && !memcmp(geo, split, sizeof split) && loads == unloads);
    /* A 26 px bar: the art panel takes the 294 px client height (client_h). */
    stub_bar_h = 26;
    coverflow_home_layout();
    static const int tall[4] = { HOME_SPLIT_W, 0, 375 - HOME_SPLIT_W, 294 };
    assert(!memcmp(geo, tall, sizeof tall));
    stub_bar_h = 30;
    coverflow_home_layout();
    assert(!memcmp(geo, split, sizeof split));
    /* The pane's counts: asked once, off the UI thread, published by the timer; 0 is an answer, a failure
     * is asked again at the next Home; Full and Carousel ask nothing. */
    classic = 1; home_mode = 1; shim_themes[1].pane_icon_x = 43; coverflow_home(win, 0);
    int (*counts)(const void *) = timer_fn;
    timer_fn = 0; count_calls = 0;
    assert(!counts(0) && !count_calls);
    home_mode = 0;
    #define COUNTS_DONE() do { int r; while ((r = counts(0)) == 8) usleep(1000); assert(!r); } while (0)
    ++library_gen; COUNTS_DONE();
    int asked = count_calls; /* the songs and the albums */
    assert(asked == 2 && !pthread_equal(count_thread_seen, pthread_self()));
    COUNTS_DONE(); assert(count_calls == asked);
    ++library_gen; count_answer = -1; COUNTS_DONE(); assert(count_calls == asked + 2);
    COUNTS_DONE(); assert(count_calls == asked + 4);
    count_answer = 0; COUNTS_DONE(); assert(count_calls == asked + 6);
    COUNTS_DONE(); assert(count_calls == asked + 6);
    count_answer = 704; ++library_gen; COUNTS_DONE(); assert(count_calls == asked + 8);
    classic = 0; timer_fn = 0; shim_themes[1].pane_icon_x = 0;
    /* Classic (shim_themes[1]): no cover shows the pane instead of default_album_home. The art spans the
     * panel and paints the pane's stops over all of it, its light (white, alpha 40 at the left, 0 at the
     * right edge, a band per alpha), the shadow down its left edge (black, the theme's alpha per column),
     * the note (its image, the theme's place) and the queue's count, "12 Songs", at 27 px, centred on its
     * 24 px line box at the theme's place. Classic's own pane is flat (light and shadow 0): here they
     * are on, as a theme may state them. */
    shim_themes[1].pane_light_a = 40; shim_themes[1].pane_shadow_w = 25;
    unsigned queued = queue.n;
    classic = 1; home_mode = 0; stub_bar_h = 26; coverflow_home_layout();
    queue.n = 12; *(volatile int *)MCL_POS = 0; cover_fail = 1; coverflow_home_art(win);
    static const int pane[4] = { HOME_SPLIT_W, 0, 375 - HOME_SPLIT_W, 294 };
    assert(!*art && !memcmp(geo, pane, sizeof pane));
    *(unsigned *)(lcd + LCD_FILL_COLOR) = 0x12345678;
    fills = 0; stops_calls = 0; memset(note_drawn, 0, sizeof note_drawn); coverflow_home_clip(home_art, canvas, 0);
    assert(stops_calls == 1 && !memcmp(stops_rect, (int[]){ 0, 0, 375 - HOME_SPLIT_W, 294 }, 16) &&
           stops_arg == &shim_themes[1].home_pane[0]); /* the dark half's (light 0) */
    for (int i = 0, x = 0; i < 40; x += fill[i++].w) {
        assert(fill[i].x == x && fill[i].h == 294 && fill[i].color >> 24 == 40u - i && (fill[i].color & 0xffffff) == 0xffffff);
        assert(fill[i].w == 4 || fill[i].w == 5);
        if (i == 39) assert(x + fill[i].w == 375 - HOME_SPLIT_W);
    }
    for (int i = 0; i < 25; ++i) {
        const typeof(*fill) *f = &fill[40 + i];
        assert(f->x == i && f->w == 1 && f->h == 294 && (int)(f->color >> 24) == SHADOW_A(i) && !(f->color & 0xffffff));
    }
    assert(fills == 65 && !strcmp(centred_text, "12 Songs"));
    assert(!memcmp(note_drawn, (int[]){ 40, 57, 100, 115 }, 16));
    assert(!memcmp(centred_box, (int[]){ 0, 185, 182, 24 }, 16) && centred_px == 27);
    assert((centred_color & 0xffffff) == 0xffffff); /* light 0, the dark half: the count white, raw */
    assert(fill_color == 0x12345678); /* the LCD's fill back */
    light = 1; fills = 0; coverflow_home_clip(home_art, canvas, 0);
    assert(!(centred_color & 0xffffff)); /* the light half: black, which ui_ink draws as the white paper */
    assert(stops_arg == &shim_themes[1].home_pane[1]); /* and its own pane */
    light = 0;
    note_fail = 1; fills = 0; coverflow_home_clip(home_art, canvas, 0); note_fail = 0;
    assert(fills == 65 && !strcmp(centred_text, "12 Songs")); /* a missing image: the rest still draws */
    *centred_text = 0; queue.n = 0; coverflow_home_art(win); fills = 0; coverflow_home_clip(home_art, canvas, 0);
    assert(!*centred_text && fills); /* no queue: the note alone */
    /* A panning cover or a still one: no pane. */
    cover_fail = 0; queue.n = queued; coverflow_home_layout(); coverflow_home_art(win);
    stops_calls = 0; fills = 0; *(unsigned *)(lcd + LCD_FILL_COLOR) = 0x12345678; coverflow_home_clip(home_art, canvas, 0);
    assert(!stops_calls && *art);
    /* Where the left column meets the cover: the pane's own shadow over it, from the panel's edge, whatever the art's
     * own size and place, all the client's rows; the fill back */
    assert(fills == 25 && fill_color == 0x12345678); /* the shadow alone: the light is the pane's */
    for (int i = 0; i < 25; ++i)
        assert(fill[i].x == HOME_SPLIT_W - geo[0] + i && fill[i].y == -geo[1] && fill[i].w == 1 && fill[i].h == 294 &&
               (int)(fill[i].color >> 24) == SHADOW_A(i) && !(fill[i].color & 0xffffff));
    shim_themes[1].pane_light_a = shim_themes[1].pane_shadow_w = 0; /* Classic's own: flat */
    fills = 0; coverflow_home_clip(home_art, canvas, 0);
    assert(!fills);
    classic = 0; stub_bar_h = 30; coverflow_home_layout();
    fills = 0; coverflow_home_clip(home_art, canvas, 0);
    assert(!fills); /* Minimal has no pane shadow to draw */
    assert(!memcmp(geo, split, sizeof split));
    /* A cover that pans: the art's image is empty and fills the panel, the pan's frame drawn over it. */
    frame_fail = 0;
    *(volatile int *)MCL_POS = 0;
    coverflow_home_art(win);
    assert(!*art && !memcmp(geo, split, sizeof split) && loads == unloads);
    int drew = draws;
    coverflow_home_clip(home_art, canvas, 0);
    assert(draws == drew + 1);
    /* A transparent cover pans over the half's paper: the theme's own, else Light Mode's, else black. */
    clear_cover = 1;
    static const struct { int classic, light; unsigned paper; } papers[] = {
        { 1, 1, 0xffffffffu }, { 0, 1, 0xff000000u | LIGHT_PAPER * 0x010101u }, { 0, 0, 0xff000000u } };
    for (int i = 0; i < 3; ++i) {
        classic = papers[i].classic, light = papers[i].light;
        coverflow_home_layout();
        coverflow_home_art(win);
        coverflow_home_clip(home_art, canvas, 0);
        assert(shown[0] == papers[i].paper && shown[100 * CF_VIEW_W + 90] == papers[i].paper);
    }
    clear_cover = 0;

    embedded_first();
    half_art();
    loader_test();
    no_more_reset();
    playlist_art_refresh_cf(); /* last: Refresh empties the cache the tests above share */
    reduced_thumb();
    return 0;
}
