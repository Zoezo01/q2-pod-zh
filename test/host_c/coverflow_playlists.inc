/* ---- Playlists as Cover Flow (coverflow_playlists, which playlists.c opens over the veiled
   Playlists page): the playlists as covers, no cards, their art playlist_art.c's. ---- */
int coverflow_playlists(void *lists), lettered(void *w), coverflow_bounded(void *w), coverflow_playlist_queue(void);
void *coverflow_album(void *page), *coverflow_tracks(void *page), *coverflow_playlist(void *page);
void *coverflow_playlists_close(void);
unsigned coverflow_scope(void *page);
void coverflow_play(int row);

static void favourites_after_guests(void) {
    rescan();
    deque *d = _create_deque(0), *guests = _create_deque(0), *favs = _create_deque(0);
    d->at[d->n++] = records[6], d->at[d->n++] = records[8];
    guests->at[guests->n++] = records[0];
    favs->at[favs->n++] = records[8];
    page = &w[nw + 1];
    assert(coverflow_artist(d, guests, favs, 1));
    free(guests);
    run();
    widget *s = slide();
    assert(s->nkids == 5);
    w[s->kids[2]].click(w[s->kids[2]].ctx, 0); /* Also Appears On */
    run();
    key(KEY_RETURN);
    s = slide();
    assert(*(int *)(s->raw + SLIDE_INDEX) == 2);
    w[s->kids[3]].click(w[s->kids[3]].ctx, 0); /* Favourites */
    run();
    void *tracks = coverflow_tracks(page);
    assert(tracks && deque_size(tracks) == 1 && deque_at(tracks, 0) == records[8]);
    assert(!coverflow_scope(page));
    navs = 0;
    coverflow_play(0);
    assert(navs == 1 && nav_ctx.cls == 0xf001 && nav_n == 1 && !memcmp(nav_queue[0], records[8], REC_SIZE));
    close_page();
}
static void *list_win;
static int list_cd = -1;
void playlist_open(void *win, int cd_num) { list_win = win, list_cd = cd_num; } /* playlists.c's */
static int pl_staged; /* each getMusicByPlayList */
int getMusicByPlayList(int cd) { /* a playlist's songs: 40's are records 0 and 1, 41's record 2, 42's 3 to 9 */
    deque *d = shim_dir;
    d->n = 0, ++pl_staged;
    if (messy) { /* the messy library's cd 3: 600 songs (cd 1's 20,000 would overflow the deque) */
        for (int i = 0; cd == 3 && i < 600; ++i) d->at[d->n++] = records[i % albums];
        return (int)d->n;
    }
    for (int i = cd == 41 ? 2 : cd == 42 ? 3 : 0; i < (cd == 40 ? 2 : cd == 41 ? 3 : cd == 42 ? 10 : 0); ++i) d->at[d->n++] = records[i];
    return (int)d->n;
}
static const char *second_caption(widget *covers_view) { /* the second label: the album's artist */
    for (int i = 0, k = 0; i < covers_view->nkids; ++i)
        if (!strcmp(w[covers_view->kids[i]].type, "hscroll_label") && k++) return w[covers_view->kids[i]].text;
    return "";
}
static unsigned saved_key(void) { /* the album key kept on the card to reopen on */
    unsigned key = 0;
    FILE *f = fopen(PEQ_ROOT "/mnt/mmc/.coverflow/album", "rb");
    if (f) assert(fread(&key, sizeof key, 1, f) == 1), fclose(f);
    return key;
}
/* Classic's Centre on a playlist turns it over: the header its name and its song count; each song
   two lines of a 45 px row, its title over its artist in grey; five rows
   show where an album's seven do. A pick plays the songs as a song list. */
static widget *kid(widget *x, const char *type) {
    for (int i = 0; i < x->nkids; ++i)
        if (!strcmp(w[x->kids[i]].type, type)) return &w[x->kids[i]];
    return 0;
}
static int *box(widget *x) { return (int *)x->raw; } /* W_X, W_Y, W_W, W_H */
static void flip_playlist(void) {
    static char list[0x60];
    const char *kept[7][2];
    int painter = shim_themes[1].painter[PAINT_PAGES];
    assert(albums >= 10);
    for (int i = 0; i < 7; ++i) {
        char **t = (char **)(records[3 + i] + REC_TITLE), **a = (char **)(records[3 + i] + REC_ARTIST);
        kept[i][0] = *t, kept[i][1] = *a;
        *t = names[3 + i], *a = i == 1 ? "Other" : "Artist";
    }
    memset(list, 0, sizeof list);
    *(int *)(list + REC_ID) = *(int *)(list + REC_DISC) = 42;
    *(const char **)(list + REC_TITLE) = "Mixed";
    deque *d = _create_deque(0);
    d->at[d->n++] = list;
    shim_themes[1].painter[PAINT_PAGES] = PAGES_CLASSIC_LIGHT;
    page = &w[nw + 1];
    assert(coverflow_playlists(d));
    assert(coverflow_bounded(slide())); /* one playlist: one cover, not seven of it */
    top_window = page;
    w[slide()->kids[0]].click(w[slide()->kids[0]].ctx, 0);
    run();
    widget *panel = 0;
    for (int i = 0; i < page->nkids; ++i)
        if (box(&w[page->kids[i]])[2] == 294) panel = &w[page->kids[i]];
    assert(panel && deque_size(coverflow_tracks(page)) == 7);
    const char *head[2] = { 0, 0 };
    for (int i = 0, k = 0; i < panel->nkids; ++i)
        if (!strcmp(w[panel->kids[i]].type, "hscroll_label") && k < 2) head[k++] = w[panel->kids[i]].text;
    assert(head[0] && !strcmp(head[0], "Mixed") && head[1] && !strcmp(head[1], "7 songs"));
    widget *lv = kid(panel, "list_view"), *view = kid(lv, "scroll_view");
    assert(box(lv)[1] == 57 && box(lv)[3] == 228 && box(lv)[3] / 45 == 5 && view->nkids == 7);
    for (int i = 0; i < 7; ++i) {
        widget *row = &w[view->kids[i]];
        assert(box(row)[1] == i * 45 && box(row)[3] == 45 && row->nkids == 2);
        widget *t = &w[row->kids[0]], *a = &w[row->kids[1]];
        assert(!strcmp(t->text, names[3 + i]) && !strcmp(a->text, i == 1 ? "Other" : "Artist"));
        assert(box(t)[1] + box(t)[3] <= box(a)[1] + 1 && box(a)[1] + box(a)[3] <= 45 && box(t)[0] == box(a)[0]);
        assert((unsigned)a->fg == 0xffaaaaaau && !t->fg && box(t)[0] + box(t)[2] == 282);
    }
    played_cls = -1;
    ++playback_loads; /* a queue loaded since the covers' plays above */
    assert(!coverflow_playlist_queue());
    w[view->kids[3]].click(w[view->kids[3]].ctx, 0);
    assert(played_cls == 0xf001 && played_idx == 3);
    /* its queue keeps Now Playing's More from offering Delete (the library's) until another loads */
    assert(coverflow_playlist_queue());
    ++playback_loads; /* any other queue started: stock's load (ringnav_load) counts it */
    assert(!coverflow_playlist_queue());
    close_page();
    /* Every song measured, Scan Song Durations on: the total joins the count; one unmeasured, none. */
    for (int i = 0; i < 2; ++i) {
        dur_scan = 1, dur_sec = 200, dur_skip = i ? records[5] : 0;
        page = &w[nw + 1];
        assert(coverflow_playlists(d));
        top_window = page;
        w[slide()->kids[0]].click(w[slide()->kids[0]].ctx, 0);
        run();
        for (int j = 0; j < page->nkids; ++j)
            if (box(&w[page->kids[j]])[2] == 294) panel = &w[page->kids[j]];
        for (int j = 0, k = 0; j < panel->nkids; ++j)
            if (!strcmp(w[panel->kids[j]].type, "hscroll_label") && k++ == 1) assert(!strcmp(w[panel->kids[j]].text, i ? "7 songs" : "7 songs · 23:20"));
        close_page();
    }
    dur_scan = 0, dur_sec = -1, dur_skip = 0;
    /* a podcast in it is left out of the turned panel and its count, as its own list leaves it out */
    const char **path = (const char **)(records[4] + REC_PATH), *was_path = *path;
    *path = "/mnt/mmc/Podcasts/Show/ep.mp3";
    page = &w[nw + 1];
    assert(coverflow_playlists(d));
    top_window = page;
    w[slide()->kids[0]].click(w[slide()->kids[0]].ctx, 0);
    run();
    panel = 0;
    for (int i = 0; i < page->nkids; ++i)
        if (box(&w[page->kids[i]])[2] == 294) panel = &w[page->kids[i]];
    assert(panel && deque_size(coverflow_tracks(page)) == 6);
    for (unsigned i = 0; i < 6; ++i) assert(deque_at(coverflow_tracks(page), i) != records[4]);
    const char *six = 0;
    for (int i = 0, k = 0; i < panel->nkids; ++i)
        if (!strcmp(w[panel->kids[i]].type, "hscroll_label") && k++ == 1) six = w[panel->kids[i]].text;
    assert(six && !strcmp(six, "6 songs"));
    close_page();
    *path = was_path;
    /* an empty playlist turns over too: its name over "0 songs", no rows */
    *(int *)(list + REC_ID) = *(int *)(list + REC_DISC) = 43;
    *(const char **)(list + REC_TITLE) = "Empty";
    page = &w[nw + 1];
    assert(coverflow_playlists(d));
    top_window = page;
    w[slide()->kids[0]].click(w[slide()->kids[0]].ctx, 0);
    run();
    panel = 0;
    for (int i = 0; i < page->nkids; ++i)
        if (box(&w[page->kids[i]])[2] == 294) panel = &w[page->kids[i]];
    assert(panel && coverflow_tracks(page) && !deque_size(coverflow_tracks(page)));
    head[0] = head[1] = 0;
    for (int i = 0, k = 0; i < panel->nkids; ++i)
        if (!strcmp(w[panel->kids[i]].type, "hscroll_label") && k < 2) head[k++] = w[panel->kids[i]].text;
    assert(head[0] && !strcmp(head[0], "Empty") && head[1] && !strcmp(head[1], "0 songs"));
    assert(!kid(kid(panel, "list_view"), "scroll_view")->nkids);
    close_page();
    top_window = 0;
    free(d);
    shim_themes[1].painter[PAINT_PAGES] = painter;
    for (int i = 0; i < 7; ++i)
        *(const char **)(records[3 + i] + REC_TITLE) = kept[i][0], *(const char **)(records[3 + i] + REC_ARTIST) = kept[i][1];
}
/* Classic's turned panel builds every row at once (about 3 KB each): a playlist over PANEL_ROWS
   (500) opens in stock's list on the Playlists page under the covers instead, as Minimal's Centre
   does: by its count in the table, with no songs loaded, or, the table not read yet (count 0), by the
   songs it loaded. */
static void flip_big_playlist(void) {
    static char list[2][0x60];
    int painter = shim_themes[1].painter[PAINT_PAGES];
    deque *d = _create_deque(0);
    for (int i = 0; i < 2; ++i) {
        memset(list[i], 0, 0x60);
        *(int *)(list[i] + REC_ID) = *(int *)(list[i] + REC_DISC) = i ? 3 : 1;
        *(const char **)(list[i] + REC_TITLE) = i ? "Gone" : "Mix";
        d->at[d->n++] = list[i];
    }
    messy_on();
    assert(!playlist_songs(1) && !playlist_songs(3)); /* the table not read yet */
    shim_themes[1].painter[PAINT_PAGES] = PAGES_CLASSIC_LIGHT;
    page = &w[nw + 1];
    assert(coverflow_playlists(d));
    widget *under = make(0, "playlist_page");
    wm_stack[0] = under, wm_stack[1] = page, wm_n = 2, top_window = page;
    for (int pass = 0; pass < 2; ++pass) {
        int cd = pass ? 1 : 3, staged_before = pl_staged;
        list_win = 0, list_cd = -1;
        slide_menu_set_value(slide(), pass ? 0 : 1);
        changed_fn(0, 0);
        w[slide()->kids[pass ? 0 : 1]].click(w[slide()->kids[pass ? 0 : 1]].ctx, 0);
        run();
        int panels = 0;
        for (int i = 0; i < page->nkids; ++i) panels += box(&w[page->kids[i]])[2] == 294;
        assert(list_win == under && list_cd == cd && !panels && !coverflow_tracks(page) && slide()->visible);
        assert(pl_staged == staged_before + !pass); /* the backstop loaded them; the count needs none */
        if (pass) continue;
        playlist_art_stop(); /* the covers' builds: the shim's one timer slot lost their poll to the Centre's */
        pl_refresh();
        assert(playlist_songs(1) == 20000 && playlist_songs(3) == 300);
    }
    playlist_art_stop();
    close_page();
    wm_n = 0, top_window = 0, messy = 0;
    free(d);
    shim_themes[1].painter[PAINT_PAGES] = painter;
}
static int rows_heard; /* the rows' own playlist_art_ready, under the covers' */
static void rows_hear(int cd_num) { rows_heard = cd_num; }
static void land_playlist(void);
static void playlist_covers(void) {
    static char lists[2][0x60];
    const cf_style_t fixture = shim_themes[1].cf;
    char url[600];
    unsigned kept = saved_key(), was[5] = { classic, frame_fail, square_art, pressed, embedded_fails };
    embedded_fails = 0; /* the playlists' songs' art is their embedded art */
    pl_n = 0;
    pl_song(40, 2001, "PL CF A"), pl_song(40, 2002, "PL CF A"), pl_song(41, 2003, "PL CF B");
    deque *d = _create_deque(0);
    for (int i = 0; i < 2; ++i) {
        memset(lists[i], 0, 0x60);
        *(int *)(lists[i] + REC_ID) = *(int *)(lists[i] + REC_DISC) = 40 + i;
        *(const char **)(lists[i] + REC_TITLE) = i ? "List 1" : "List 0";
        d->at[d->n++] = lists[i];
    }
    /* Flat: two covers, no card; the name over its count; placeholders while the art builds, then
       the art, the page still open. */
    classic = 0, frame_fail = 1, square_art = 1, pressed = 0;
    page = &w[nw + 1];
    playlist_art_refresh(); /* playlists.c's, as it opens them: the worker reads the songs */
    playlist_art_ready = rows_hear, rows_heard = 0; /* the rows', which the covers take over */
    assert(coverflow_playlists(d) && d->n == 2); /* the caller's list stays the caller's */
    widget *s = slide(), *view = &w[s->parent];
    assert(s && s->nkids == 2 && !lettered(s) && coverflow_bounded(s)); /* two covers, not A B A B A */
    assert(!strcmp(album_caption(view), "List 0") && !strcmp(second_caption(view), "0 songs")); /* not read yet */
    assert(!strcmp(w[s->kids[0]].image, PLACEHOLDER) && !strcmp(w[s->kids[1]].image, PLACEHOLDER) && timer_fn);
    run();
    assert(!strcmp(second_caption(view), "2 songs")); /* the read landed: the count named again */
    assert(!rows_heard); /* the hidden rows ask again as their page comes to the front */
    for (int i = 0; i < 2; ++i)
        assert(playlist_art(40 + i, "", 0, url, sizeof url) && !strcmp(w[s->kids[i]].image, url) && !strstr(url, "_s.jpg"));
    slide_menu_set_value(s, 1);
    changed_fn(0, 0);
    assert(!strcmp(album_caption(view), "List 1") && !strcmp(second_caption(view), "1 song"));
    /* a playlist with no name: an empty caption, not the one before */
    *(const char **)(lists[0] + REC_TITLE) = 0;
    slide_menu_set_value(s, 0);
    changed_fn(0, 0);
    assert(!strcmp(album_caption(view), "") && !strcmp(second_caption(view), "2 songs"));
    *(const char **)(lists[0] + REC_TITLE) = "List 0";
    slide_menu_set_value(s, 1);
    changed_fn(0, 0);
    /* No album hold or rating on a playlist; its hold is the playlist's, the record at the centre. */
    assert(!coverflow_album(page) && !coverflow_playlist(0));
    assert(coverflow_playlist(page) && *(int *)((char *)coverflow_playlist(page) + REC_DISC) == 41);
    /* Minimal's Centre: the playlist opens from its row on the page under the covers, by its
       cd_num, and the covers stay, for Return from its list to come back to. */
    widget *under = make(0, "playlist_page");
    wm_stack[0] = under, wm_stack[1] = page, wm_n = 2, force_closes = 0;
    w[s->kids[1]].click(w[s->kids[1]].ctx, 0);
    run();
    assert(!force_closes && list_win == under && list_cd == 41);
    assert(slide() == s && s->visible && !strcmp(album_caption(view), "List 1"));
    /* The hold's New Playlist and Select Playlists…: the covers close, unanimated, for the Playlists
       page under them; with no covers up, nothing. */
    force_closes = 0;
    assert(coverflow_playlists_close() == under && force_closes == 1 && force_closed == page);
    close_page();
    assert(!playlist_art_ready); /* the rows take it again as their page is rebuilt */
    assert(!coverflow_playlists_close() && force_closes == 1 && !coverflow_playlist(page));
    /* Classic's Centre, with no room to turn: the songs as a list, under the name; a pick plays
       them as a song list (0xf001), never an album's resume; no song-row memory. */
    shim_themes[0].painter[PAINT_PAGES] = PAGES_CLASSIC_LIGHT;
    page = &w[nw + 1];
    wm_stack[1] = page;
    assert(coverflow_playlists(d));
    assert(*(int *)(slide()->raw + SLIDE_INDEX) == 1 && !strcmp(album_caption(&w[slide()->parent]), "List 1"));
    slide_menu_set_value(slide(), 0);
    changed_fn(0, 0);
    w[slide()->kids[0]].click(w[slide()->kids[0]].ctx, 0);
    run();
    void *tracks = coverflow_tracks(page);
    assert(!strcmp(title(), "List 0") && deque_size(tracks) == 2 && deque_at(tracks, 1) == records[1]);
    assert(!coverflow_scope(page));
    memset(shim_memory, 0x5a, sizeof shim_memory);
    widget *row = 0;
    for (int i = (int)(page - w); i <= nw; ++i)
        if (!strcmp(w[i].type, "list_item") && w[i].click) row = row ? row : &w[i];
    row->click(row->ctx, 0);
    assert(played_cls == 0xf001 && shim_memory[0x611] == 0x5a);
    key(KEY_RETURN); /* the songs back to the covers */
    assert(slide() && slide()->visible);
    /* Return on the covers: the Playlists page under them closes first, then the covers. */
    force_closes = 0, backs = 0;
    key(KEY_RETURN);
    assert(force_closes == 1 && force_closed == under && backs == 1);
    close_page();
    shim_themes[0].painter[PAINT_PAGES] = PAGES_STOCK;
    wm_n = 0;
    /* Depth: a cover whose art is still building shows the placeholder, and its art once made,
       decoded then, the page still open; a fast spin goes by covers, never letters. */
    pl_song(41, 2004, "PL CF C"); /* 41's songs changed: its art is built again */
    pl_refresh();
    classic = 1, frame_fail = 0;
    shim_themes[1].cf = shipped;
    page = &w[nw + 1];
    assert(coverflow_playlists(d));
    s = slide();
    top_window = page;
    int canvas[16] = { 0 }, before = loads;
    coverflow_paint(s, canvas);
    assert(loads == before + 1 && timer_fn); /* 40's art; 41's the placeholder */
    /* the builds stopped under the covers (USB Storage, Refresh Cover Flow): 41 stays on the
       placeholder, then is asked again as the covers come back to the front */
    playlist_art_stop();
    run();
    coverflow_paint(s, canvas);
    assert(loads == before + 1 && !timer_fn);
    foreground_fn(page, 0);
    run();
    coverflow_paint(s, canvas);
    run();
    coverflow_paint(s, canvas);
    assert(loads == before + 2); /* 41's, as it was made */
    th_pass(0, 17);
    int letters0 = letters;
    th_down();
    for (int t = 0; t < 2500; t += 17) th_spin(150, 17);
    assert(letters == letters0);
    th_rest();
    leave_page();
    shim_themes[1].cf = fixture;
    flip_playlist();
    land_playlist();
    flip_big_playlist();
    assert(saved_key() == kept); /* a playlist is never the album Cover Flow reopens on */
    free(d);
    playlist_art_ready = 0;
    classic = was[0], frame_fail = was[1], square_art = was[2], pressed = was[3], embedded_fails = was[4];
}

/* More's Rename or Delete over the covers (stock's list, getAllPlayList, read again as they come
   back to the front): a deleted playlist's cover goes, a renamed one's caption follows, and the
   centre stays on its playlist; with none left the covers close, for the list under them. Nothing
   changed: the covers stay as they are. */
static char *pl_heads[4];
static int pl_nheads;
int getAllPlayList(void) {
    deque *d = shim_dir;
    d->n = 0;
    for (int i = 0; i < pl_nheads; ++i) d->at[d->n++] = pl_heads[i];
    return pl_nheads;
}
static void playlist_covers_back(void) {
    static char lists[3][0x60], renamed[0x60], made[0x60];
    unsigned was[2] = { classic, frame_fail };
    deque *d = _create_deque(0);
    for (int i = 0; i < 3; ++i) {
        memset(lists[i], 0, 0x60);
        *(int *)(lists[i] + REC_ID) = *(int *)(lists[i] + REC_DISC) = 50 + i;
        *(const char **)(lists[i] + REC_TITLE) = i == 0 ? "Back 0" : i == 1 ? "Back 1" : "Back 2";
        d->at[d->n++] = pl_heads[i] = lists[i];
    }
    pl_nheads = 3;
    classic = 0, frame_fail = 1;
    page = &w[nw + 1];
    foreground_fn = 0;
    assert(coverflow_playlists(d) && foreground_fn);
    widget *s = slide(), *view = &w[s->parent];
    slide_menu_set_value(s, 1);
    changed_fn(0, 0);
    foreground_fn(page, 0);
    run();
    assert(slide() == s && s->nkids == 3 && !strcmp(album_caption(view), "Back 1"));
    /* A song added to Back 1 from its list (Edit Playlist, Add to Playlist): its count follows as
       the covers come back, the art's worker reading the songs again. */
    assert(strcmp(second_caption(view), "1 song"));
    pl_song(51, 2101, "PL Back");
    playlist_art_stop(); /* the shim's one timer slot lost the running worker's poll */
    foreground_fn(page, 0);
    run();
    assert(slide() == s && playlist_songs(51) == 1 && !strcmp(second_caption(view), "1 song"));
    /* A failed read of the headers keeps the covers. */
    pl_nheads = -1, force_closes = 0;
    foreground_fn(page, 0);
    run();
    assert(!force_closes && slide() == s && s->nkids == 3 && !strcmp(album_caption(view), "Back 1"));
    pl_nheads = 3;
    /* A Centre queued as the covers come back after an edit (Back 2 deleted) wins, on its own
       playlist; the covers are read again on its way back. */
    widget *list_page = make(0, "playlist_page");
    wm_stack[0] = list_page, wm_stack[1] = page, wm_n = 2;
    list_win = 0, list_cd = -1, pl_nheads = 2;
    w[s->kids[1]].click(w[s->kids[1]].ctx, 0);
    int (*centre)(const void *) = timer_fn;
    foreground_fn(page, 0); /* the shim's one timer slot: the read's timer runs first */
    run();
    assert(slide() == s && s->nkids == 3);
    centre(0);
    assert(list_win == list_page && list_cd == 51);
    pl_nheads = 3, wm_n = 0;
    /* Classic's songs (a list here: no room to turn): the covers read again as they come back from
       them, not before; a playlist made from a song's hold there gets its cover. */
    int painter = shim_themes[0].painter[PAINT_PAGES];
    shim_themes[0].painter[PAINT_PAGES] = PAGES_CLASSIC_LIGHT;
    w[s->kids[1]].click(w[s->kids[1]].ctx, 0);
    run();
    assert(!strcmp(title(), "Back 1"));
    memset(made, 0, 0x60);
    *(int *)(made + REC_ID) = *(int *)(made + REC_DISC) = 53;
    *(const char **)(made + REC_TITLE) = "Made";
    pl_heads[3] = made, pl_nheads = 4;
    foreground_fn(page, 0); /* back from the picker, over the songs */
    run();
    assert(slide() == s && s->nkids == 3);
    key(KEY_RETURN);
    s = slide(), view = &w[s->parent];
    assert(s->nkids == 4 && !strcmp(album_caption(view), "Back 1"));
    shim_themes[0].painter[PAINT_PAGES] = painter;
    memcpy(renamed, lists[1], 0x60);
    *(const char **)(renamed + REC_TITLE) = "Renamed";
    pl_heads[0] = renamed, pl_heads[1] = lists[2], pl_nheads = 2; /* Back 0 deleted, Back 1 renamed */
    foreground_fn(page, 0);
    run();
    s = slide(), view = &w[s->parent];
    assert(s->nkids == 2 && *(int *)(s->raw + SLIDE_INDEX) == 0 && !strcmp(album_caption(view), "Renamed"));
    assert(*(int *)((char *)coverflow_playlist(page) + REC_DISC) == 51);
    pl_heads[0] = lists[2], pl_nheads = 1; /* the centre's own deleted: the cover at its place */
    foreground_fn(page, 0);
    run();
    s = slide(), view = &w[s->parent];
    assert(s->nkids == 1 && !strcmp(album_caption(view), "Back 2"));
    widget *under = make(0, "playlist_page");
    wm_stack[0] = under, wm_stack[1] = page, wm_n = 2, force_closes = 0;
    pl_nheads = 0;
    foreground_fn(page, 0);
    run();
    assert(force_closes == 1 && force_closed == page);
    close_page();
    wm_n = 0;
    free(d);
    playlist_art_ready = 0;
    classic = was[0], frame_fail = was[1];
}

