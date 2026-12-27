/* ---- Pages, the scoped pages' cards, Go to Album, the build's Cancel row. ---- */
extern int coverflow_turning(void), coverflow_rated(void), coverflow_goto_album(void *), coverflow_shows_album(void *);
extern void *coverflow_tracks(void *);
extern void coverflow_by_year(void *);
static int under(const widget *x, const widget *a) {
    for (; x->parent; x = &w[x->parent])
        if (&w[x->parent] == a) return 1;
    return 0;
}
static widget *label_in(widget *v, int k) { /* v's k-th label of its own */
    for (int i = 0; i < v->nkids; ++i)
        if (!strcmp(w[v->kids[i]].type, "hscroll_label") && !k--) return &w[v->kids[i]];
    return 0;
}
static widget *panel_of(void) { /* the flip's panel, the page's newest view at its column */
    for (int i = nw; i > page - w; --i)
        if (!strcmp(w[i].type, "view") && w[i].parent == page - w && *(int *)w[i].raw == PANEL_X) return &w[i];
    return 0;
}
static widget *row_under(widget *a, int k) { /* the k-th list_item under a */
    for (int i = (int)(a - w) + 1; i <= nw; ++i)
        if (!strcmp(w[i].type, "list_item") && under(&w[i], a) && !k--) return &w[i];
    return 0;
}

/* Classic's flip (docs/ipod.md#cover-flow): Centre on a cover builds its album's panel, which stock paints off
   screen as the turn's back, then over 270 ms the cover turns into it, the side covers parting each way; at rest
   the panel stands over the parted shelf. A track plays the album from it; Return turns back, a key mid-turn
   does nothing. With no room for a turn's buffers the text list stands in, or Return goes straight back. */
static void flip_turn(void) {
    theme_t *t = &shim_themes[1];
    t->painter[PAINT_PAGES] = PAGES_CLASSIC_LIGHT, t->font[ROLE_TITLE] = FONT_CLASSIC_LIGHT;
    classic = 1, frame_fail = 0, square_art = 1, offline_ok = 1, moves_ok = 1;
    for (int i = 0; i < 320 * 375; ++i) offline[i] = 0xff302010u; /* the panel as stock paints it: BGRA 10 20 30 */
    open_page();
    widget *s = slide(), *cv = &w[s->parent];
    assert(label_in(cv, 1)->fg == (int)CF_GREY_BOLD); /* the artist in Classic's grey, its dark half's */
    static char lcd[0x200];
    int canvas[32] = { 0 }, a = 1, H = t->cf.view_h, y = t->cf.top + 80;
    *(void **)((char *)canvas + CANVAS_LCD) = lcd;
    *(unsigned *)(lcd + LCD_FILL_COLOR) = 0x12345678;
    *(const char **)(records[a] + REC_TITLE) = "Opening";
    *(int *)(s->raw + SLIDE_INDEX) = a, *(int *)(s->raw + SLIDE_OFFSET) = 0;
    clock_ms = 1000;
    w[s->kids[a]].click(w[s->kids[a]].ctx, 0);
    int (*to_tracks)(const void *) = timer_fn;
    timer_fn = 0, to_tracks(0);
    int (*tick)(const void *) = timer_fn;
    widget *panel = panel_of(), *row = panel ? row_under(panel, 0) : 0;
    assert(tick && coverflow_turning() && frames == 2 && panel && !panel->visible && row && !row_under(panel, 1));
    assert(!s->visible && !label_in(cv, 0)->visible && !label_in(cv, 1)->visible && cv->numb); /* the shelf's surface goes */
    assert(!strcmp(label_in(panel, 0)->text, names[a]) && !strcmp(label_in(panel, 1)->text, "Artist"));
    assert(!strcmp(label_in(row, 0)->text, "Opening") && !label_in(row, 1)); /* no length */
    /* The frames: the cover itself at first; at 56 ms, just past the ease-out's half way (55.7), all but edge on, a
       sliver of the back at the axis, the side covers parted (measured against the rest's parting below); at the end
       the panel as captured. */
    static unsigned zero[CF_VIEW_W], half[CF_VIEW_W];
    coverflow_paint(cv, canvas);
    memcpy(zero, shown + y * CF_VIEW_W, sizeof zero);
    clock_ms = 1000 + 56;
    assert(tick(0) == 8);
    coverflow_paint(cv, canvas);
    memcpy(half, shown + y * CF_VIEW_W, sizeof half);
    assert(zero[CF_CX] != 0xff000000u && half[CF_CX] == 0xff102030u && half[CF_CX - 2] == 0xff000000u && half[CF_CX + 1] == 0xff000000u);
    clock_ms = 1000 + 270;
    coverflow_paint(cv, canvas);
    assert(shown[120 * CF_VIEW_W + CF_CX] == 0xff102030u && shown[120 * CF_VIEW_W + PANEL_X + 5] == 0xff102030u);
    assert(tick(0) == 0 && !coverflow_turning() && panel->visible && frames == 1); /* the turn's buffers go */
    /* At rest: the shelf's halves parted, the paper between them and below the shelf, the LCD's fill back. */
    moves = fills = 0;
    coverflow_paint(cv, canvas);
    assert(moves == 2 && fills == 2 && fill_color == 0x12345678);
    int part = moved[0][0][0];
    assert(part > 0 && moved[0][1][0] == 0 && moved[0][0][2] == CF_CX - part && moved[0][1][2] == CF_CX - part);
    /* Half way through the turn (its ease's own middle) the halves had parted half as far, symmetrically. */
    for (int x = 0; x < 80; ++x)
        assert(half[x] == zero[x + part / 2] && half[CF_VIEW_W - 1 - x] == zero[CF_VIEW_W - 1 - part / 2 - x]);
    assert(moved[1][0][0] == CF_CX && moved[1][1][0] == CF_CX + part && moved[1][1][2] == CF_VIEW_W - CF_CX - part);
    assert(moved[0][0][3] == H && moved[1][1][3] == H && fill[0].x == CF_CX - part && fill[0].w == 2 * part && fill[0].h == H);
    assert(fill[1].y == H && fill[1].w == CF_VIEW_W && fill[1].y + fill[1].h == 294 && fill[0].color == 0xff000000u);
    /* The panel's own paint: its sheet the paper and the header's rows, the panel over its rows the header's
       shadow and a border just outside. */
    fills = 0;
    coverflow_paint(&w[panel->kids[0]], canvas);
    assert(fills > 2 && fill[0].x == 0 && fill[0].y == 0 && fill[0].w == BACK_W && fill[1].h == 1 && fill[fills - 1].y == fills - 2);
    fills = 0;
    coverflow_paint(panel, canvas);
    assert(fills == 12 && fill[8].x == -1 && fill[8].y == -1 && fill[8].w == BACK_W + 2 && fill[11].x == BACK_W);
    /* Light Mode: the shelf drawn again over the light paper. */
    int was = locks;
    light = 1, moves = fills = 0;
    coverflow_paint(cv, canvas);
    assert(locks == was + 1 && fill[0].color == 0xffffffffu);
    light = 0, moves = fills = 0;
    coverflow_paint(cv, canvas);
    assert(locks == was + 2 && fill[0].color == 0xff000000u);
    /* A track plays the album from it, by album (0xff10, resumed by name); with the card gone, the title says so. */
    navs = 0;
    row->click(row->ctx, 0);
    assert(navs == 1 && !strcmp(nav_to, "playing_page") && nav_ctx.dq == coverflow_tracks(page) && !nav_ctx.idx);
    assert(nav_ctx.cls == 0xff10 && nav_ctx.mode == 2 && nav_n == 1 && !memcmp(nav_queue[0], records[a], REC_SIZE));
    assert(!shim_memory[0x60d] && !strcmp((char *)shim_memory + 0x611, names[a]));
    char away[620];
    snprintf(away, sizeof away, "%.600s.away", paths[a]);
    rename(paths[a], away);
    row->click(row->ctx, 0);
    assert(navs == 1 && !strcmp(label_in(panel, 0)->text, "Storage unavailable"));
    rename(away, paths[a]);
    /* Centre while it stands: the panel stays. Return turns back; a key mid-turn does nothing. */
    w[s->kids[a]].click(w[s->kids[a]].ctx, 0);
    run();
    assert(panel_of() == panel && !coverflow_turning());
    key(KEY_RETURN);
    assert(coverflow_turning() && frames == 2);
    key(KEY_RETURN);
    assert(coverflow_turning());
    clock_ms += 270;
    assert(tick(0) == 0 && !coverflow_turning() && frames == 1);
    assert(s->visible && label_in(cv, 0)->visible && cv->visible && !cv->numb && !coverflow_tracks(page));
    /* The header's second line adds the songs' total time, when the switch is on and every song has a length. */
    static char sub[160];
    static const struct { int scan, sec; const char *want; } totals[] = {
        { 1, 200, "Artist · 3:20" }, { 1, -1, "Artist" }, { 0, 200, "Artist" }
    };
    for (int i = 0; i < 3; ++i) {
        dur_scan = totals[i].scan, dur_sec = totals[i].sec;
        w[s->kids[a]].click(w[s->kids[a]].ctx, 0);
        to_tracks = timer_fn;
        timer_fn = 0, to_tracks(0);
        clock_ms += 270;
        assert(tick(0) == 0);
        snprintf(sub, sizeof sub, "%s", label_in(panel_of(), 1)->text);
        assert(!strcmp(sub, totals[i].want));
        key(KEY_RETURN);
        clock_ms += 270;
        assert(tick(0) == 0 && !coverflow_turning());
    }
    dur_scan = 0, dur_sec = -1;
    panel = panel_of();
    /* No room for the turn: the text list; none for the turn back: straight to the covers. */
    frame_fail = 1;
    w[s->kids[a]].click(w[s->kids[a]].ctx, 0);
    run();
    widget *caption = 0; /* Classic's page title is named for the bar, which reads it */
    for (int i = nw; !caption && i > page - w; --i)
        if (!strcmp(w[i].type, PAGE_TITLE)) caption = &w[i];
    assert(!coverflow_turning() && panel_of() == panel && caption && !strcmp(caption->text, names[a]) && !cv->visible);
    key(KEY_RETURN);
    assert(cv->visible);
    frame_fail = 0;
    w[s->kids[a]].click(w[s->kids[a]].ctx, 0);
    to_tracks = timer_fn;
    timer_fn = 0, to_tracks(0);
    clock_ms += 270;
    assert(tick(0) == 0 && panel_of() != panel && panel_of()->visible);
    frame_fail = 1;
    key(KEY_RETURN);
    assert(!coverflow_turning() && cv->visible && s->visible && frames == 1);
    frame_fail = 0;
    close_page();
    assert(!frames);
    light = 1;
    open_page();
    assert(label_in(&w[slide()->parent], 1)->fg == (int)0xffffffffu); /* the light half's: the ink, as the album's */
    close_page();
    light = 0;
    t->painter[PAINT_PAGES] = PAGES_STOCK, t->font[ROLE_TITLE] = 0;
    classic = 0, square_art = 0, offline_ok = 0, moves_ok = 0;
    *(const char **)(records[a] + REC_TITLE) = 0;
}

static int rated_sort(void) { return sort_in(PEQ_ROOT "/mnt/data/ringnav-ratedsort"); }
/* An artist's All Albums card plays every album of theirs, in the covers' order, as one library queue; Return closes
   the artist page under the covers too. The rated albums' Sort card steps their own order, saved apart from the
   library's, and stays on the card. Go to Album's page is the album's tracks alone. */
static void scoped_pages(void) {
    rescan();
    deque *d = _create_deque(0);
    d->at[d->n++] = records[6], d->at[d->n++] = records[8];
    page = &w[nw + 1];
    assert(coverflow_artist(d, 0, 0, 0));
    run();
    widget *s = slide(), *cv = &w[s->parent];
    assert(s->nkids == 3);
    navs = 0;
    const char *songs[] = { paths[6], paths[8] };
    char away[2][620];
    for (unsigned i = 0; i < 2; ++i) { /* take each song away in turn: same queue, next start */
        w[s->kids[2]].click(w[s->kids[2]].ctx, 0);
        run();
        assert(navs == i + 1 && !strcmp(nav_to, "playing_page") && nav_ctx.cls == 0xf001 && nav_ctx.idx == (int)i && nav_ctx.mode == 2);
        assert(nav_n == 2 && !memcmp(nav_queue[0], records[6], REC_SIZE) && !memcmp(nav_queue[1], records[8], REC_SIZE));
        snprintf(away[i], sizeof away[i], "%.600s.away", songs[i]);
        assert(!rename(songs[i], away[i]));
    }
    w[s->kids[2]].click(w[s->kids[2]].ctx, 0);
    run();
    assert(navs == 2 && !strcmp(album_caption(cv), "Storage unavailable"));
    for (unsigned i = 0; i < 2; ++i) assert(!rename(away[i], songs[i]));
    widget *artist_page = make(0, "artistinfo_page");
    wm_stack[0] = artist_page, wm_stack[1] = page, wm_n = 2;
    backs = force_closes = 0;
    key(KEY_RETURN);
    assert(force_closes == 1 && force_closed == artist_page && backs == 1);
    snprintf(artist_page->type, sizeof artist_page->type, "home_page"); /* not an artist's: it stays */
    key(KEY_RETURN);
    assert(force_closes == 1 && backs == 2);
    wm_n = 0;
    close_page();
    kept_hearts = 0;
    assert(!coverflow_rated()); /* nothing rated: no page */
    kept_hearts = 5;
    page = &w[nw + 1];
    assert(coverflow_rated());
    run();
    s = slide();
    int n = s->nkids - 1, lib = saved_sort();
    slide_menu_set_value(s, 1);
    changed_fn(0, 0);
    char rated[64];
    snprintf(rated, sizeof rated, "%s", album_caption(&w[s->parent]));
    unlink(PEQ_ROOT "/mnt/data/ringnav-ratedsort");
    static const char *const steps[] = { "Sort: Album", "Sort: Artist" };
    for (int k = 0; k < 2; ++k) {
        w[s->kids[n]].click(w[s->kids[n]].ctx, 0);
        run();
        s = slide();
        assert(rated_sort() == k && saved_sort() == lib && *(int *)(s->raw + SLIDE_INDEX) == n);
        assert(!strcmp(album_caption(&w[s->parent]), steps[k]));
    }
    close_page();
    page = &w[nw + 1];
    assert(coverflow_rated());
    run();
    assert(!strcmp(album_caption(&w[slide()->parent]), rated)); /* the album, even after Sort */
    close_page();
    page = &w[nw + 1];
    assert(coverflow_goto_album(records[0]));
    assert(!strcmp(title(), names[0]) && !slide() && coverflow_shows_album(records[0]) && !coverflow_shows_album(records[1]));
    backs = 0;
    key(KEY_RETURN);
    assert(backs == 1); /* no covers under it: Return closes the page */
    close_page();
    assert(!coverflow_shows_album(records[0]));
    static char gone[0x60];
    *(const char **)(gone + REC_ALBUM) = "Nowhere", *(const char **)(gone + REC_PATH) = "/x";
    assert(!coverflow_goto_album(gone)); /* no tracks: nothing opens */
    window_fail = 1;
    assert(!coverflow_goto_album(records[0]) && !coverflow_rated()); /* no page to open */
    window_fail = 0;
    /* An artist page's albums with no memory to sort them keep their order. */
    void *mine = _create_deque(0);
    char grid[2][REC_SIZE];
    _deque_push_back(mine, memcpy(grid[0], records[5], REC_SIZE));
    _deque_push_back(mine, memcpy(grid[1], records[7], REC_SIZE));
    ranked[0] = "C", ranked[1] = 0;
    calloc_fail = 1;
    coverflow_by_year(mine);
    calloc_fail = 0;
    assert(!memcmp(grid[0], records[5], REC_SIZE) && !memcmp(grid[1], records[7], REC_SIZE));
    coverflow_by_year(mine);
    assert(!memcmp(grid[0], records[7], REC_SIZE) && !memcmp(grid[1], records[5], REC_SIZE));
    ranked[0] = 0;
    free(mine);
}

/* An artist's Also Appears On… card (coverflow_artist's guests, the songs that credit the artist besides): there only
   while a guest is on an album that isn't the artist's, first after the covers. Its press shows those albums, one each,
   with All Albums for two; Return the artist's own, centred on the card, then the Artists list, and All Albums still
   plays the artist's own. A guest on the artist's own album alone, or none, makes no card: All Albums as before. */
static void also_appears(void) {
    rescan();
    deque *d = _create_deque(0), *guests = _create_deque(0);
    d->at[d->n++] = records[6], d->at[d->n++] = records[8];
    guests->at[guests->n++] = records[8], guests->at[guests->n++] = records[0], guests->at[guests->n++] = records[0];
    guests->at[guests->n++] = records[1];
    page = &w[nw + 1];
    assert(coverflow_artist(d, guests, 0, 1));
    free(guests); /* the caller's */
    run();
    widget *s = slide();
    assert(s->nkids == 4);
    slide_menu_set_value(s, 1); /* Tight, independent of the album on Also Appears On */
    changed_fn(0, 0);
    w[s->kids[2]].click(w[s->kids[2]].ctx, 0);
    run();
    s = slide();
    assert(s->nkids == 3);
    order_is((const char *const[]){ "Cover", "Folder", 0 });
    slide_menu_set_value(s, 1);
    changed_fn(0, 0);
    key(KEY_RETURN);
    s = slide();
    assert(s->nkids == 4 && *(int *)(s->raw + SLIDE_INDEX) == 2);
    assert(!strcmp(album_caption(&w[s->parent]), "Also Appears On\xe2\x80\xa6"));
    order_is((const char *const[]){ "B", "Tight", 0 });
    w[s->kids[2]].click(w[s->kids[2]].ctx, 0);
    run();
    s = slide();
    assert(*(int *)(s->raw + SLIDE_INDEX) == 1 && !strcmp(album_caption(&w[s->parent]), "Folder"));
    key(KEY_RETURN);
    s = slide();
    navs = 0;
    w[s->kids[3]].click(w[s->kids[3]].ctx, 0);
    run();
    assert(navs == 1 && nav_n == 2 && !memcmp(nav_queue[0], records[6], REC_SIZE) && !memcmp(nav_queue[1], records[8], REC_SIZE));
    widget *artist_page = make(0, "artistinfo_page");
    wm_stack[0] = artist_page, wm_stack[1] = page, wm_n = 2;
    backs = force_closes = 0;
    key(KEY_RETURN);
    assert(force_closes == 1 && backs == 1);
    wm_n = 0;
    close_page();
    for (int own = 0; own < 2; ++own) {
        d = _create_deque(0), guests = _create_deque(0);
        d->at[d->n++] = records[6], d->at[d->n++] = records[8];
        if (own) guests->at[guests->n++] = records[6];
        page = &w[nw + 1];
        assert(coverflow_artist(d, own ? guests : 0, 0, own ? 1 : 2));
        free(guests);
        run();
        s = slide();
        assert(s->nkids == 3 && *(int *)(s->raw + SLIDE_INDEX) == own); /* another artist, then the first */
        navs = 0;
        w[s->kids[2]].click(w[s->kids[2]].ctx, 0);
        run();
        assert(navs == 1 && nav_n == 2);
        close_page();
    }
    assert(loads == unloads);
}

/* Show Action Covers off: an artist's covers and the rated albums end with their last album. Turned off with a page
   open, Return from Also Appears On… centres a cover, as the card it came from is gone, and so does the Sort card. */
static void action_covers_off(void) {
    rescan();
    for (int late = 0; late < 2; ++late) {
        deque *d = _create_deque(0), *guests = _create_deque(0), *favs = _create_deque(0);
        d->at[d->n++] = records[6], d->at[d->n++] = records[8];
        guests->at[guests->n++] = records[0], favs->at[favs->n++] = records[6];
        cf_cards = late;
        page = &w[nw + 1];
        assert(coverflow_artist(d, guests, favs, 3));
        free(guests);
        run();
        widget *s = slide();
        assert(s->nkids == (late ? 5 : 2));
        slide_menu_set_value(s, 1);
        changed_fn(0, 0);
        assert(!strcmp(album_caption(&w[s->parent]), "Tight"));
        if (late) {
            w[s->kids[2]].click(w[s->kids[2]].ctx, 0);
            run();
            cf_cards = 0;
            key(KEY_RETURN);
            s = slide();
            assert(s->nkids == 2 && *(int *)(s->raw + SLIDE_INDEX) == 1);
            assert(!strcmp(album_caption(&w[s->parent]), "Tight"));
        }
        close_page();
        cf_cards = late;
        page = &w[nw + 1];
        assert(coverflow_rated());
        run();
        s = slide();
        int n = s->nkids;
        if (late) {
            cf_cards = 0;
            w[s->kids[n - 1]].click(w[s->kids[n - 1]].ctx, 0);
            run();
            s = slide();
            assert(s->nkids == n - 1 && *(int *)(s->raw + SLIDE_INDEX) < s->nkids);
        }
        slide_menu_set_value(s, (unsigned)s->nkids - 1);
        changed_fn(0, 0);
        assert(strncmp(album_caption(&w[s->parent]), "Sort: ", 6));
        close_page();
    }
    unlink(PEQ_ROOT "/mnt/data/ringnav-ratedsort");
    cf_cards = 1;
    assert(loads == unloads);
}

/* key(KEY_RETURN) with its timer left to the caller. */
static void press_return(void) { int e[16] = {0}; e[EVENT_KEY / 4] = KEY_RETURN; w[16382].click(0, e); }
/* Show Action Covers turned off in Settings (Shortcut Gesture) over the build of a load that centres a card, Return
   from Also Appears On… or the rated albums' Sort: the page is built without the card, on the last cover. */
static void action_covers_off_mid_build(void) {
    char art[600];
    rescan();
    for (int rated = 0; rated < 2; ++rated) {
        page = &w[nw + 1];
        if (rated)
            assert(coverflow_rated());
        else {
            deque *d = _create_deque(0), *guests = _create_deque(0);
            d->at[d->n++] = records[6], d->at[d->n++] = records[8], guests->at[guests->n++] = records[0];
            assert(coverflow_artist(d, guests, 0, 4));
            free(guests);
        }
        run();
        widget *s = slide();
        int n = s->nkids, card = rated ? n - 1 : 2;
        w[s->kids[card]].click(w[s->kids[card]].ctx, 0);
        if (!rated) run(), press_return();
        unlink(art_file(art, "Tight"));
        block_at = calls;
        int (*f)(const void *) = timer_fn;
        timer_fn = 0, f(0);
        while (!blocked) usleep(1000);
        assert(!strncmp(title(), "Preparing artwork", 17));
        cf_cards = 0, block_at = -1, blocked = 0;
        run();
        s = slide();
        assert(s->nkids == (rated ? n - 1 : 2) && *(int *)(s->raw + SLIDE_INDEX) == s->nkids - 1);
        assert(*album_caption(&w[s->parent]) && strncmp(album_caption(&w[s->parent]), "Sort: ", 6));
        close_page();
        cf_cards = 1;
    }
    unlink(PEQ_ROOT "/mnt/data/ringnav-ratedsort");
    assert(loads == unloads);
}

/* The build's Cancel row, as Return: the album in hand finishes, the rest wait for the next open. */
static void cancel_build(void) {
    album("Hold", "cover.jpg"), album("Back", "cover.jpg");
    rescan();
    block_at = calls;
    widget home;
    memset(&home, 0, sizeof(home));
    coverflow_home(&home, 0);
    page = &w[nw + 1];
    home.click(home.ctx, 0);
    while (!blocked) usleep(1000);
    widget *row = row_under(page, 0);
    assert(!strncmp(title(), "Preparing artwork", 17) && row && !strcmp(label_in(row, 0)->text, "Cancel"));
    row->click(row->ctx, 0);
    pthread_t t;
    joining = 0;
    pthread_create(&t, 0, release, 0);
    run();
    pthread_join(t, 0);
    assert(size("Hold") == 9 && size("Back") == -1 && !tmp_files() && slide() && slide()->visible);
    close_page();
    block_at = -1;
    open_page();
    close_page();
    assert(size("Back") == 9);
    albums -= 2;
    rescan();
}

/* USB storage takes the card mid-build: the album in hand is done by the time stock's page may unmount, no other
   starts, and the covers show, as after Cancel; the next open builds the rest. */
static void usb_storage_mid_build(void) {
    extern void coverflow_card_away(void);
    coverflow_card_away(); /* no build: nothing to stop, no page to change */
    album("Held", "cover.jpg"), album("Left", "cover.jpg");
    rescan();
    block_at = calls;
    widget home;
    memset(&home, 0, sizeof(home));
    coverflow_home(&home, 0);
    page = &w[nw + 1];
    home.click(home.ctx, 0);
    while (!blocked) usleep(1000);
    pthread_t t;
    joining = 0;
    pthread_create(&t, 0, release, 0);
    coverflow_card_away();
    int built = calls;
    assert(!blocked && size("Held") == 9 && size("Left") == -1 && !tmp_files());
    pthread_join(t, 0);
    block_at = -1;
    run();
    usleep(20000);
    assert(calls == built && size("Left") == -1 && slide() && slide()->visible);
    coverflow_card_away(); /* the covers are up: they stay */
    assert(slide() && slide()->visible);
    close_page();
    open_page();
    close_page();
    assert(size("Left") == 9);
    albums -= 2;
    rescan();
}

/* The card fills mid-build: the album in hand finishes and the build ends there, so no album is left
   with a "no art" marker for a picture that only lacked room; the next open with room builds the rest. */
static void card_fills_mid_build(void) {
    album("Fits", "cover.jpg"), album("Later", "cover.jpg");
    rescan();
    block_at = calls;
    widget home;
    memset(&home, 0, sizeof(home));
    coverflow_home(&home, 0);
    page = &w[nw + 1];
    home.click(home.ctx, 0);
    while (!blocked) usleep(1000);
    free_blocks = 4000; /* under 16 MB of 4 KB blocks */
    block_at = -1, blocked = 0;
    run();
    assert(size("Fits") == 9 && size("Later") == -1 && !tmp_files() && slide() && slide()->visible);
    close_page();
    free_blocks = 1 << 20;
    open_page();
    close_page();
    assert(size("Later") == 9);
    albums -= 2;
    rescan();
}

