/* Display settings' Cover Flow → Sort (coverflow_sort_step): each press takes the next order, saved and
   taken at the next open; ties keep the stock order. */
static const char *album_at(int i) {
    static char got[160];
    widget *s = slide();
    s->kids[i] && (w[s->kids[i]].click(w[s->kids[i]].ctx, 0), 0);
    run();
    snprintf(got, sizeof got, "%s", title());
    key(KEY_RETURN);
    return got;
}
static void order_is(const char *const *want) {
    for (int i = 0; want[i]; ++i) assert(!strcmp(album_at(i), want[i]));
}
static int sort_in(const char *path) { /* a saved Sort's int, -1 with no file */
    int v = -1;
    FILE *f = fopen(path, "rb");
    if (f) assert(fread(&v, sizeof v, 1, f) == 1), fclose(f);
    return v;
}
static int saved_sort(void) { return sort_in(PEQ_ROOT "/mnt/data/ringnav-coversort"); }
extern void coverflow_sort_step(void), coverflow_refresh_art(void);
static void press_sort(void) {
    coverflow_sort_step();
    close_page();
    open_page();
}
extern int coverflow_jump(void *, int, int, unsigned *);

static void sorting(void) {
    mkdir(PEQ_ROOT "/mnt/data", 0755);
    /* Cover Folder Embedded None New A B C Tight; B is The Beatles', Tight Abba's. */
    assert(albums == 9 && !strcmp(names[8], "Tight"));
    *(const char **)(records[6] + REC_ARTIST) = "The Beatles";
    *(const char **)(records[8] + REC_ARTIST) = "Abba";
    rescan();
    open_page();
    widget *s = slide();
    assert(s->nkids == albums);
    order_is((const char *const[]){ "Cover", "Folder", "Embedded", "None", "New", "A", "B", "C", "Tight", 0 });
    int q = queries;
    /* Artist, articles aside (The Beatles under B), then year (the query: None, Folder), then stock. */
    ranked[0] = "none", ranked[1] = "Folder", ranked[2] = 0;
    press_sort();
    assert(saved_sort() == 1 && queries == q + 1); /* only the ranking is queried */
    order_is((const char *const[]){ "Tight", "None", "Folder", "Cover", "Embedded", "New", "A", "C", "B", 0 });
    unsigned letter;
    assert(coverflow_jump(slide(), 0, 1, &letter) == 8 && letter == 'B');
    assert(coverflow_jump(slide(), 1, 1, &letter) == 7 && letter == 'B');
    assert(coverflow_jump(slide(), 8, -1, &letter) == 8 && letter == 'A');
    /* Year: the query's order (newest first, undated last), the rest after. */
    ranked[0] = "New", ranked[1] = "a", ranked[2] = "Cover", ranked[3] = 0;
    rank_year[0] = 2001, rank_year[1] = 1994, rank_year[2] = 70000; /* past 9999: undated */
    press_sort();
    assert(saved_sort() == 6);
    order_is((const char *const[]){ "New", "A", "Cover", "Folder", "Embedded", "None", "B", "C", "Tight", 0 });
    /* its groups are years, the query's year column; the albums it missed are undated, last */
    assert(coverflow_jump(slide(), 0, 1, &letter) == 1 && letter == (CF_YEAR | 1994));
    assert(coverflow_jump(slide(), 1, 1, &letter) == 1 && letter == CF_YEAR);
    assert(coverflow_jump(slide(), 2, -1, &letter) == 1 && letter == (CF_YEAR | 1994));
    assert(coverflow_jump(slide(), 2, 1, &letter) == albums - 2 && !letter);
    rank_year[0] = rank_year[1] = rank_year[2] = 0;
    assert(strstr(rank_sql, ALBUM_DATE " desc"));
    /* Year order: Oldest first: the next open ranks again, ascending (the query's order still). */
    close_page();
    year_old = 1, q = queries;
    open_page();
    assert(queries == q + 1 && strstr(rank_sql, ALBUM_DATE ",album") && !strstr(rank_sql, "desc"));
    order_is((const char *const[]){ "New", "A", "Cover", 0 });
    q = queries;
    close_page();
    open_page();
    assert(queries == q); /* unchanged: kept */
    year_old = 0;
    /* An artist page's albums (coverflow_by_year), in place: the query's order, the rest after. */
    extern void coverflow_by_year(void *);
    void *mine = _create_deque("stSongInfo");
    deque_init(mine);
    char grid[3][REC_SIZE]; /* the grid owns its rows, which move in place */
    for (int i = 0; i < 3; ++i) _deque_push_back(mine, memcpy(grid[i], records[i + 5], REC_SIZE));
    ranked[0] = "C", ranked[1] = "New", ranked[2] = "a", ranked[3] = 0;
    coverflow_by_year(mine);
    assert(deque_size(mine) == 3 && !memcmp(grid[0], records[7], REC_SIZE) && !memcmp(grid[1], records[5], REC_SIZE) &&
           !memcmp(grid[2], records[6], REC_SIZE));
    deque_destroy(mine);
    /* Recently Added: the query's order (a name in another case still matches), the rest after. */
    ranked[0] = "C", ranked[1] = "a", ranked[2] = "New", ranked[3] = "COVER", ranked[4] = "Gone", ranked[5] = 0;
    press_sort();
    order_is((const char *const[]){ "C", "A", "New", "Cover", "Folder", "Embedded", "None", "B", "Tight", 0 });
    assert(coverflow_jump(slide(), 0, 1, &letter) == 1 && !letter);
    /* Most Played: the album's listens, most first, ties and unplayed in stock order. */
    played[4] = 5, played[1] = 2, played[7] = 2;
    q = queries;
    press_sort();
    assert(saved_sort() == 3 && queries == q);
    order_is((const char *const[]){ "New", "Folder", "C", "Cover", "Embedded", "None", "A", "B", "Tight", 0 });
    assert(coverflow_jump(slide(), 0, 1, &letter) == 1 && !letter);
    /* The order outlives the page; Album again is the stock order. */
    close_page();
    open_page();
    order_is((const char *const[]){ "New", "Folder", "C", 0 });
    /* Random: the generator's order, nothing queried. */
    q = queries;
    press_sort();
    assert(saved_sort() == 4 && queries == q);
    order_is((const char *const[]){ "Tight", "C", "B", "A", "New", "None", "Embedded", "Folder", "Cover", 0 });
    assert(coverflow_jump(slide(), 0, 1, &letter) == 1 && !letter);
    press_sort();
    assert(saved_sort() == 0);
    order_is((const char *const[]){ "Cover", "Folder", "Embedded", "None", "New", "A", "B", "C", "Tight", 0 });
    close_page();
    assert(loads == unloads);
    *(const char **)(records[6] + REC_ARTIST) = "Artist";
    *(const char **)(records[8] + REC_ARTIST) = "Artist";
    memset(played, 0, sizeof played);
    rescan();
}

/* Artist albums: Coverflow (navigation.c): an artist's albums alone, in their order, then All
   albums, no Sort or Refresh card; the library's list is back once the page closes. */
static void artist_only(void) {
    rescan();
    open_page();
    int all = slide()->nkids;
    close_page();
    deque *d = _create_deque(0);
    d->at[d->n++] = records[6], d->at[d->n++] = records[8];
    page = &w[nw + 1];
    assert(coverflow_artist(d, 0, 0, 0));
    run();
    assert(slide()->nkids == 3);
    order_is((const char *const[]){ "B", "Tight", 0 });
    /* Past either end an artist's shelf gives, never half a cover (it would wrap to the other end),
       and lifting springs back to the end. */
    widget *s = slide();
    int stride = slide_menu_item_width(s) + *(int *)(s->raw + SLIDE_SPACER);
    for (int dir = -1; dir <= 1; dir += 2) {
        int i0 = *(int *)(s->raw + SLIDE_INDEX), end = (dir > 0 ? i0 : i0 - 2) * stride; /* first or last card */
        touch_at(EVT_POINTER_DOWN, 187, 100, 0);
        for (int k = 1; k <= 40; ++k) touch_at(EVT_POINTER_MOVE_BEFORE, 187 + dir * 20 * k, 100, 10 * k);
        int over = (offset(s) - end) * dir;
        assert(over > 0 && over < stride / 2);
        touch_at(EVT_POINTER_UP_BEFORE, 187 + dir * 800, 100, 405);
        assert(glide_goal == end);
        glide_end(s);
    }
    deque *again = _create_deque(0);
    again->at[again->n++] = records[0];
    page = &w[nw + 1];
    assert(coverflow_artist(again, 0, 0, 0)); /* a scoped page replaces the open one (#73) and owns the list */
    run();
    order_is((const char *const[]){ "Cover", 0 });
    close_page();
    open_page();
    assert(slide()->nkids == all);
    order_is((const char *const[]){ "Cover", "Folder", 0 });
    close_page();
    deque *none = _create_deque(0);
    assert(!coverflow_artist(none, 0, 0, 0));
    free(none);
    assert(loads == unloads);
    artist_view = 2;
    d = _create_deque(0);
    d->at[d->n++] = records[6], d->at[d->n++] = records[8];
    page = &w[nw + 1];
    int before = loads;
    assert(coverflow_artist(d, 0, 0, 0));
    run();
    assert(loads == before); /* text mode never decodes artwork */
    widget *row = 0;
    for (int i = (int)(page - w); i <= nw; ++i)
        if (!strcmp(w[i].type, "list_item") && w[i].click) { row = &w[i]; break; }
    assert(row);
    row->click(row->ctx, 0); run();
    assert(!strcmp(title(), "B"));
    key(KEY_RETURN); /* tracks return to the text list */
    assert(!strcmp(title(), "Albums") && loads == before);
    close_page();
    artist_view = 0;
}

/* The Unknown Album card shows only when Cover Flow's grouping finds an untagged music song:
   getAllAlbum appends it even when every song carries an album tag, and the open runs no query of
   its own for it. It stays last whatever the Sort. */
static void unknown_card(void) {
    unknown_row = 1;
    rescan();
    open_page();
    assert(slide()->nkids == albums && unknown_queries == 0);
    close_page();
    unknown_songs = 1;
    rescan();
    open_page();
    widget *s = slide();
    assert(s->nkids == albums + 1 && unknown_queries == 0 && !strcmp(album_at(albums), "Unknown Album"));
    ranked[0] = "Unknown Album", ranked[1] = "None", ranked[2] = 0; /* Artist, then year */
    press_sort();
    assert(!strcmp(album_at(albums), "Unknown Album") && !strcmp(album_at(0), "None"));
    ranked[0] = 0;
    for (int i = 0; i < 4; ++i) press_sort(); /* to Random */
    assert(!strcmp(album_at(albums), "Unknown Album"));
    press_sort(); /* back to Album */
    close_page();
    assert(loads == unloads);
    unknown_row = unknown_songs = 0;
    rescan();
}

/* Baroness' and Stone Temple Pilots' "Purple": getAllAlbum's one row for the name becomes two cards,
   each with its own art and only its own track. */
static void same_name(void) {
    extern void *coverflow_tracks(void *);
    static const char *const who[2] = { "Baroness", "Stone Temple Pilots" };
    album(who[0], "cover.jpg"), album(who[1], "cover.jpg"); /* their folders */
    for (int i = 0; i < 2; ++i) {
        snprintf(names[albums - 2 + i], 64, "Purple");
        *(const char **)(records[albums - 2 + i] + REC_ARTIST) = who[i];
        *(const char **)(records[albums - 2 + i] + REC_ALBUM_ARTIST) = who[i];
    }
    rescan();
    free_blocks = 1 << 20;
    open_page();
    widget *s = slide();
    assert(s->nkids == albums);
    for (int i = albums - 2; i < albums; ++i) {
        char art[600];
        snprintf(art, sizeof art, PEQ_ROOT "/mnt/mmc/.coverflow/%08x.jpg",
                 fnv(fnv(FNV_SEED, (const unsigned char *)who[i - albums + 2]), (const unsigned char *)"Purple"));
        assert(!access(art, 0));
        w[s->kids[i]].click(w[s->kids[i]].ctx, 0);
        run();
        void *t = coverflow_tracks(page);
        assert(!strcmp(title(), "Purple") && deque_size(t) == 1 && !memcmp(deque_at(t, 0), records[i], REC_SIZE));
        key(KEY_RETURN);
    }
    close_page();
    albums -= 2;
    rescan();
}
/* Spoken-audio folders and M4B files never make covers, including artist and rated views. */
/* ratings.c's rate_kept: every album holds kept_hearts (5, or 0 for none) */
static int kept_hearts = 5;
int rate_kept(int album, unsigned key) { return kept_hearts; }
static void audiobooks(void) {
    extern int coverflow_rated(void);
    int music = albums;
    static const char *const books[] = {
        "/mnt/mmc/Audiobooks/Novel/01.mp3", "/mnt/mmc/aUdIoBoOkS/02.flac",
        "/mnt/mmc/Music/Novel.M4B", "/mnt/mmc/Podcasts/Show/01.mp3",
        "/mnt/mmc/pOdCaStS/02.mp3"
    };
    for (unsigned i = 0; i < sizeof books / sizeof *books; ++i) {
        album("Novel", 0);
        snprintf(paths[albums - 1], 600, "%s", books[i]);
    }
    /* Music, a book and a podcast share album and album-artist tags. */
    memmove(names[music], names[0], sizeof names[0]);
    *(const char **)(records[0] + REC_ALBUM_ARTIST) = "Shared";
    *(const char **)(records[music] + REC_ALBUM_ARTIST) = "Shared";
    memmove(names[music + 3], names[0], sizeof names[0]);
    *(const char **)(records[music + 3] + REC_ALBUM_ARTIST) = "Shared";
    extern void *coverflow_album_tracks(void *);
    deque *tracks = coverflow_album_tracks(records[0]);
    assert(tracks->n == 1 && !memcmp(tracks->at[0], records[0], REC_SIZE));
    free(tracks);

    rescan();
    int before = groupings;
    open_page();
    assert(groupings == before + 1 && slide()->nkids == music);
    close_page();
    deque *artist = _create_deque(0);
    artist->at[artist->n++] = records[music + 1];
    artist->at[artist->n++] = records[music + 4];
    assert(!coverflow_artist(artist, 0, 0, 0) && artist->n == 2);
    free(artist);
    before = groupings;
    assert(coverflow_rated() && groupings == before + 1);
    run();
    assert(slide()->nkids == music + 1);
    close_page();
    *(const char **)(records[0] + REC_ALBUM_ARTIST) = 0;
    albums = music;
    /* An audiobook-only library renders the empty state. */
    char saved[64][600];
    for (int i = 0; i < albums; ++i) {
        strcpy(saved[i], paths[i]);
        snprintf(paths[i], 600, "/mnt/mmc/Audiobooks/%d.mp3", i);
    }
    rescan();
    open_page();
    assert(!slide());
    close_page();
    for (int i = 0; i < albums; ++i) strcpy(paths[i], saved[i]);
    rescan();
}

static void embedded_first(void) {
    /* Embedded art comes before a folder's cover.jpg, and a folder shared with another album gives
       its albums no cover.jpg: with embedded art failing, they keep the placeholder. */
    embedded_fails = 0;
    album("Both", "cover.jpg");
    album("Embedded2", 0);
    rescan();
    open_page();
    assert(size("Both") == 8 && size("Embedded2") == 8 && !tmp_files());
    close_page();
    album("Shared", "cover.jpg");
    album("Mate", 0);
    snprintf(paths[albums - 1], 600, PEQ_ROOT "/music/Shared/02.flac");
    fclose(fopen(paths[albums - 1], "w"));
    embedded_fails = 1;
    rescan();
    open_page();
    assert(size("Shared") == 0 && size("Mate") == 0 && !tmp_files());
    close_page();
}

/* Without album artists: an album's disc folders (CD1, Disc 2) are one card with both tracks,
   and a same-named album in another folder is its own. */
static void disc_folders(void) {
    extern void *coverflow_tracks(void *);
    static const char *const dirs[3] = { "Purple/CD1", "Purple/Disc 2", "Other Purple" }, *const who[3] = { "Baroness", "Baroness", "STP" };
    mkdir(PEQ_ROOT "/music/Purple", 0755);
    for (int i = 0; i < 3; ++i) {
        album(dirs[i], 0);
        snprintf(names[albums - 1], 64, "Purple");
        *(const char **)(records[albums - 1] + REC_ARTIST) = who[i];
    }
    rescan();
    open_page();
    widget *s = slide();
    assert(s->nkids == albums - 1);
    for (int i = 0; i < 2; ++i) {
        w[s->kids[albums - 3 + i]].click(w[s->kids[albums - 3 + i]].ctx, 0);
        run();
        void *t = coverflow_tracks(page);
        assert(deque_size(t) == (unsigned)(2 - i) && !memcmp(deque_at(t, 0), records[albums - 3 + 2 * i], REC_SIZE));
        if (!i) assert(!memcmp(deque_at(t, 1), records[albums - 2], REC_SIZE));
        key(KEY_RETURN);
    }
    close_page();
    albums -= 3;
    rescan();
}

static void ffmpeg_art(void) {
    /* What stock cannot decode goes to ffmpeg (FFMPEG_STUB): a folder's cover.webp, and the
       embedded picture of an album whose track only ffmpeg reads. */
    int before = calls;
    embedded_fails = 1;
    album("Webp", "cover.webp");
    album("Ffok", 0);
    rescan();
    open_page();
    assert(calls == before && size("Webp") == 6 && size("Ffok") == 6 && !tmp_files());
    close_page();
    /* An ffmpeg that never reached its own exit (killed: out of memory, #169) leaves no marker, so
       the album is tried again at the next open, not shown artless until Refresh Cover Flow. */
    album("Fkill", 0);
    rescan();
    for (int i = 0; i < 2; ++i) {
        open_page();
        assert(size("Fkill") == -1 && !tmp_files());
        close_page();
    }
}

static void player_cover(void) {
    /* Now Playing's folder art (coverflow_player_cover): stock's, else ffmpeg alone on a folder image
       (stock already refused it), then on the embedded picture. No stock thumbnailer: its parse lock
       would nest under the player's. */
    const char *dst = PEQ_ROOT "/externpic.jpg";
    char got[16];
    struct { const char *album, *want; int found; } cases[] = {
        { "Webp", "ffmpeg", 0 }, { "Ffok", "ffmpeg", 0 }, { "Cover", 0, 0 }, { "Cover", "extern", 1 } };
    for (unsigned i = 0; i < sizeof(cases) / sizeof(*cases); ++i) {
        char track[600];
        snprintf(track, sizeof track, PEQ_ROOT "/music/%s/01.flac", cases[i].album);
        unlink(dst);
        extern_found = cases[i].found;
        int before = calls, ok = coverflow_player_cover(track, dst, 320, 320);
        FILE *f = fopen(dst, "r");
        size_t n = f ? fread(got, 1, sizeof(got) - 1, f) : 0;
        if (f) fclose(f);
        got[n] = 0;
        assert(ok == !!cases[i].want && calls == before + cases[i].found);
        assert(cases[i].want ? !strcmp(got, cases[i].want) : !f);
    }
    extern_found = 0;
    /* Once the player has parsed the track, an album Coverflow marked empty skips ffmpeg; a
       missing marker, or a real cover, still goes to it. */
    char track[600], marker[600];
    snprintf(track, sizeof track, PEQ_ROOT "/music/Ffok/01.flac");
    snprintf(shim_id3, sizeof(shim_id3), "%s", track);
    snprintf(shim_id3 + ID3_ALBUM, 256, "%s", "Ffok");
    snprintf(shim_id3 + ID3_ARTIST, 256, "%s", "Artist");
    art_file(marker, "Ffok");
    for (int i = 0; i < 3; ++i) {
        FILE *f = i == 1 ? 0 : fopen(marker, "w");
        if (f) fprintf(f, "%s", i ? "ffmpeg" : ""), fclose(f);
        if (i == 1) unlink(marker);
        unlink(dst);
        int ok = coverflow_player_cover(track, dst, 320, 320);
        assert(ok == !!i && access(dst, 0) == (i ? 0 : -1));
    }
    /* The marker skips only the embedded probe: with it, Webp's cover.webp still shows (a shared
       folder, or a disc Coverflow did not look at), and a track the player has not parsed probes. */
    FILE *f = fopen(art_file(marker, "Webp"), "w");
    fclose(f);
    snprintf(track, sizeof track, PEQ_ROOT "/music/Webp/01.flac");
    snprintf(shim_id3, sizeof(shim_id3), "%s", track);
    snprintf(shim_id3 + ID3_ALBUM, 256, "%s", "Webp");
    unlink(dst);
    assert(coverflow_player_cover(track, dst, 320, 320) && !access(dst, 0));
    f = fopen(marker, "w"); /* Webp's art back, as ffmpeg_art left it */
    fputs("ffmpeg", f), fclose(f);
    f = fopen(art_file(marker, "Ffok"), "w");
    fclose(f);
    snprintf(track, sizeof track, PEQ_ROOT "/music/Ffok/01.flac");
    unlink(dst);
    assert(coverflow_player_cover(track, dst, 320, 320) && !access(dst, 0));
    fputs("ffmpeg", f = fopen(marker, "w")), fclose(f);
    memset(shim_id3, 0, sizeof(shim_id3));
}

