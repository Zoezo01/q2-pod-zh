/* ---- Playlist art (playlist_art.c): the playlist table's rows, as its own SQLite query reads them. ---- */
#include "playlist_art.h"
unsigned tags_key(const char *artist, const char *album);
static struct { int cd, id; const char *url, *album, *artist, *aa; } pl_rows[160];
static char pl_urls[160][600];
static int pl_n, pl_opens, pl_busy, pl_scans, pl_ui_opens, pl_awake;
int reset_poweroptions_timer(int standby, int power_off, int screen) {
    assert(standby && power_off && !screen); /* the screen still times out */
    return ++pl_awake;
}
static pthread_t pl_ui; /* the UI thread, which never opens the database for playlist art */
static int ui_fopens; /* fopens on the UI thread (each file_size is one) */
FILE *__real_fopen(const char *, const char *);
FILE *__wrap_fopen(const char *path, const char *mode) {
    ui_fopens += pthread_equal(pthread_self(), pl_ui);
    return __real_fopen(path, mode);
}
int sqlite3_open(const char *path, void **db) {
    assert(!strcmp(path, "/mnt/data/database.db"));
    *db = (void *)1, ++pl_opens, pl_ui_opens += pthread_equal(pthread_self(), pl_ui);
    return 0;
}
int sqlite3_close(void *db) { return 0; }
int lib_db_open(void **db, const char *pragmas) { return sqlite3_open("/mnt/data/database.db", db) || sqlite3_exec(*db, pragmas, 0, 0, 0); }
/* The messy library, test/fw/messy_playlists.py's shape made here in a loop: cd 1 20,000 untagged
   singles, each in its own folder; cd 2 5,000 songs of 500 albums, 4 KB album tags and 800-byte
   fileurls with non-UTF-8 bytes; cd 3 300 songs, 280 gone from the card, 20 in folders with a
   cover.jpg; cd 0 (Q2 Pod's first playlist) and cd 4 to 100 300 songs each; 50 junk rows (cd_num NULL, -1, 999; fileurl NULL or empty).
   Their ids shuffled across the playlists: id 101 + k is row messy_at[k]. */
enum { MESSY_ROWS = 20000 + 5000 + 300 + 98 * 300 + 50, MESSY_LIVE = 20 };
static int messy, messy_at[MESSY_ROWS], messy_ui_execs, messy_reads; /* reads: a playlist's own */
static int messy_cd(int r, int *null) { /* row r's cd_num; *null: none */
    static const int junk[5] = { 0, -1, 999, 5, 5 };
    *null = r >= MESSY_ROWS - 50 && (r - (MESSY_ROWS - 50)) % 5 == 0;
    return r < 20000 ? 1 : r < 25000 ? 2 : r < 25300 ? 3 : r < MESSY_ROWS - 50 ? (4 + (r - 25300) / 300) % 101 : junk[(r - (MESSY_ROWS - 50)) % 5];
}
/* row r's fileurl, album, songer, albumsonger (in static buffers) */
static void messy_row(int r, char **v) {
    static char url[900], album[4200], tag[4097];
    if (!tag[0]) memset(tag, 'T', 4096);
    v[1] = url, v[2] = album, v[3] = "Artist", v[4] = "";
    if (r < 20000) {
        snprintf(url, sizeof url, PEQ_ROOT "/mnt/mmc/S/%d/t.flac", r);
        v[2] = v[3] = v[4] = 0;
    } else if (r < 25000) {
        int n = snprintf(url, sizeof url, PEQ_ROOT "/mnt/mmc/B/%d/", (r - 20000) % 500);
        while (n < 780) url[n++] = '\xff', url[n++] = '\xfe';
        snprintf(url + n, sizeof url - n, "%d.flac", r);
        snprintf(album, sizeof album, "%s%d", tag, (r - 20000) % 500);
    } else if (r < 25300) {
        snprintf(url, sizeof url, PEQ_ROOT "/mnt/mmc/%s/%d/t.flac", r - 25000 < MESSY_LIVE ? "L" : "Gone", r - 25000);
        snprintf(album, sizeof album, "Album %d", r - 25000);
    } else if (r < MESSY_ROWS - 50) {
        int cd = (4 + (r - 25300) / 300) % 101;
        snprintf(url, sizeof url, PEQ_ROOT "/mnt/mmc/P/%d/%d.flac", cd, (r - 25300) % 300);
        snprintf(album, sizeof album, "Album %d.%d", cd, (r - 25300) % 7);
    } else {
        int j = (r - (MESSY_ROWS - 50)) % 5;
        snprintf(url, sizeof url, j == 4 ? "" : PEQ_ROOT "/mnt/mmc/j.flac");
        v[1] = j == 3 ? 0 : url, v[2] = v[3] = v[4] = 0;
    }
}
static void messy_on(void) {
    unsigned seed = 2026;
    for (int k = 0; k < MESSY_ROWS; ++k) messy_at[k] = k;
    for (int k = MESSY_ROWS; k > 1; --k) {
        seed = seed * 1664525u + 1013904223u;
        int j = (int)((seed >> 8) % (unsigned)k), t = messy_at[k - 1];
        messy_at[k - 1] = messy_at[j], messy_at[j] = t;
    }
    messy = 1;
}
/* the messy table's first 1024 rows past id lo through row, every playlist's: (id, cd_num, fileurl)
   for the refresh, else (id, fileurl, album, songer, albumsonger, cd_num); the rows given */
static int messy_exec(int songs, unsigned lo, int (*row)(void *, int, char **, char **), void *ctx, int *rows) {
    char cds[16], id[16], *v[6];
    if (pthread_equal(pthread_self(), pl_ui)) ++messy_ui_execs;
    messy_reads += songs && lo == 100;
    for (int k = (int)lo - 100, null; k < MESSY_ROWS && *rows < 1024; ++k) {
        int c = messy_cd(messy_at[k], &null);
        snprintf(cds, sizeof cds, "%d", c), snprintf(id, sizeof id, "%d", 101 + k);
        messy_row(messy_at[k], v);
        v[0] = id, v[5] = null ? 0 : cds, ++*rows;
        char *three[3] = { id, v[5], v[1] };
        if (songs ? row(ctx, 6, v, 0) : row(ctx, 3, three, 0)) return 4; /* SQLITE_ABORT */
    }
    return 0;
}
/* The most rows a statement gave (the reads go in pages of rows, a statement each). */
static int pl_page_most;
static int pl_exec(void *db, const char *sql, int (*row)(void *, int, char **, char **), void *ctx, int *rows) {
    unsigned lo;
    char want[200], id[16];
    if (sscanf(sql, "select id,cd_num,fileurl from playlist where id>%u", &lo) == 1) {
        snprintf(want, sizeof want, "select id,cd_num,fileurl from playlist where id>%u order by id limit 1024", lo);
        assert(!strcmp(sql, want) && lo >= 100);
        if (pl_busy) return 5; /* SQLITE_BUSY: stock writes the database */
        pl_scans += lo == 100;
        if (messy) return messy_exec(0, lo, row, ctx, rows);
        for (int last = (int)lo, next; *rows < 1024; last = pl_rows[next].id) { /* every playlist's songs, in id order */
            next = -1;
            for (int i = 0; i < pl_n; ++i)
                if (pl_rows[i].id > last && (next < 0 || pl_rows[i].id < pl_rows[next].id)) next = i;
            if (next < 0) return 0;
            char cds[16];
            snprintf(cds, sizeof cds, "%d", pl_rows[next].cd), snprintf(id, sizeof id, "%d", pl_rows[next].id);
            char *v[3] = { id, cds, (char *)pl_rows[next].url };
            ++*rows;
            if (row(ctx, 3, v, 0)) return 4;
        }
        return 0;
    }
    /* a playlist's own read: every playlist's rows, a page at a time, song_row keeping its own */
    assert(sscanf(sql, "select id,fileurl,album,songer,albumsonger,cd_num from playlist where id>%u", &lo) == 1);
    snprintf(want, sizeof want, "select id,fileurl,album,songer,albumsonger,cd_num from playlist where id>%u order by id limit 1024", lo);
    assert(!strcmp(sql, want) && lo >= 100);
    if (messy) return messy_exec(1, lo, row, ctx, rows);
    for (int i = 0; i < pl_n && *rows < 1024; ++i) { /* kept in id order */
        if (pl_rows[i].id <= (int)lo) continue;
        char cds[16];
        snprintf(id, sizeof id, "%d", pl_rows[i].id), snprintf(cds, sizeof cds, "%d", pl_rows[i].cd);
        char *v[6] = { id, (char *)pl_rows[i].url, (char *)pl_rows[i].album, (char *)pl_rows[i].artist, (char *)pl_rows[i].aa, cds };
        ++*rows;
        if (row(ctx, 6, v, 0)) return 4; /* SQLITE_ABORT */
    }
    return 0;
}
int sqlite3_exec(void *db, const char *sql, int (*row)(void *, int, char **, char **), void *ctx, char **err) {
    int rows = 0, r;
    if (!strcmp(sql, "PRAGMA cache_size=64")) return 0;
    r = pl_exec(db, sql, row, ctx, &rows);
    pl_page_most = rows > pl_page_most ? rows : pl_page_most;
    return r;
}
int shim_xstat(int ver, const char *path, void *out) {
    struct stat s;
    unsigned *o = out;
    if (stat(path, &s)) return -1;
    memset(o, 0, 36 * 4);
    o[5] = s.st_mode, o[12] = (unsigned)s.st_size, o[16] = (unsigned)s.st_mtime;
    return 0;
}
int shim_fxstat(int ver, int fd, void *out) {
    struct stat s;
    unsigned *o = out;
    if (fstat(fd, &s)) return -1;
    memset(o, 0, 36 * 4);
    o[5] = s.st_mode, o[12] = (unsigned)s.st_size, o[16] = (unsigned)s.st_mtime;
    return 0;
}
/* A song of album in playlist cd, its file in music/<album>/. */
static void pl_song(int cd, int id, const char *album) {
    char dir[500];
    snprintf(dir, sizeof dir, PEQ_ROOT "/music/%s", album);
    mkdir(dir, 0755);
    snprintf(pl_urls[pl_n], 600, "%s/%d.flac", dir, id);
    fclose(fopen(pl_urls[pl_n], "w"));
    pl_rows[pl_n].cd = cd, pl_rows[pl_n].id = id, pl_rows[pl_n].url = pl_urls[pl_n];
    pl_rows[pl_n].album = album, pl_rows[pl_n].artist = "Artist", pl_rows[pl_n++].aa = "";
}
/* The art file a playlist's songs name now: FNV-1a over each song's fileurl, in id order. */
static char *pl_file(char *path, const char *kind, int cd, const char *suffix) {
    unsigned h = FNV_SEED;
    for (int i = 0; i < pl_n; ++i)
        if (pl_rows[i].cd == cd) h = fnv(h, (const unsigned char *)pl_rows[i].url);
    snprintf(path, 600, PEQ_ROOT "/mnt/mmc/.coverflow/%s_%d_%08x%s", kind, cd, h, suffix);
    return path;
}
static int pl_ready[16], pl_readies;
static void on_ready(int cd) { pl_ready[pl_readies++ % 16] = cd; }
static int pl_heard[100];
static void heard(int cd) { ++pl_heard[cd]; }
/* The last 2x2's ffmpeg: its four inputs and its filter graph. */
static char ff_in[4][600], ff_graph[600];
static int tile_args(void) {
    char line[600], prev[600] = "";
    int n = 0;
    FILE *f = fopen(ART_FFMPEG ".args", "r");
    while (f && fgets(line, sizeof line, f)) {
        line[strcspn(line, "\n")] = 0;
        if (!strcmp(prev, "-i") && n < 4) snprintf(ff_in[n++], 600, "%s", line);
        if (!strcmp(prev, "-filter_complex")) snprintf(ff_graph, sizeof ff_graph, "%s", line);
        snprintf(prev, sizeof prev, "%s", line);
    }
    if (f) fclose(f);
    unlink(ART_FFMPEG ".args");
    return n;
}
static int content(const char *path, const char *want) {
    char got[600] = "";
    FILE *f = fopen(path, "r");
    size_t n = f ? fread(got, 1, sizeof got - 1, f) : 0;
    if (f) fclose(f);
    got[n] = 0;
    return f && !strcmp(got, want);
}
static void wait_blocked(void) { while (!blocked) usleep(1000); }
/* A playlist's own picture at path, w x h by its JPEG frame header (SOF0), which the ffmpeg stub
   decodes when it holds a "picture" line. */
static void pl_picture(const char *path, int w, int h, int decodes) {
    const unsigned char b[24] = { 0xff, 0xd8, 0xff, 0xc0, 0, 17, 8, h >> 8, h & 255, w >> 8, w & 255, 3 };
    FILE *f = fopen(path, "wb");
    fwrite(b, 1, sizeof b, f), fputs(decodes ? "\npicture\n" : "\n", f), fclose(f);
}
/* playlists.c's refresh, as a Playlists rebuild asks for it, and the worker's read landed (its
   playlists not told: the tests count the builds' readies). */
static void pl_refresh(void) {
    void (*ready)(int) = playlist_art_ready;
    playlist_art_ready = 0;
    playlist_art_refresh();
    run();
    playlist_art_ready = ready;
}
static void playlist_art_files(void) {
    /* each cover filled to 80x80 and cut square: a non-square one is not squashed */
#define FILL(i, o) "[" #i "]scale=80:80:force_original_aspect_ratio=increase,crop=80:80[" #o "];"
    static const char graph[] = FILL(0, a) FILL(1, b) FILL(2, c) FILL(3, d)
        "[a][b]hstack[t];[c][d]hstack[u];[t][u]vstack";
#undef FILL
    char url[700], path[600], old[600], cached[3][600];
    const char *three[] = { "PL A", "PL B", "PL C" };
    playlist_art_ready = on_ready;
    int fails = embedded_fails; /* the albums' tests after these build from cover.jpg */
    embedded_fails = 0, block_at = -1, free_blocks = 1 << 20, calls = 0;
    mkdir(PEQ_ROOT "/mnt/mmc/.coverflow", 0755);
    mkdir(PEQ_ROOT "/mnt/mmc/_explaylist_data", 0755);

    /* Three albums whose Cover Flow art is cached: nothing built but the 2x2, a b / c a of those
       files by one ffmpeg (hstack and vstack: 4.2 has no xstack), named for the songs. */
    pl_song(7, 101, "PL A"), pl_song(7, 102, "PL B"), pl_song(7, 103, "PL B"), pl_song(7, 104, "PL C");
    for (int i = 0; i < 3; ++i) {
        snprintf(cached[i], 600, PEQ_ROOT "/mnt/mmc/.coverflow/%08x.jpg", tags_key("Artist", three[i]));
        FILE *f = fopen(cached[i], "w");
        fputs(three[i], f), fclose(f);
    }
    /* The UI thread never reads the table: the refresh asks the worker. Before its first read
       lands an ask answers none and queues nothing; a read the database refuses (busy) publishes
       nothing and is not tried again per ask; the next rebuild's read fills the table, and the
       playlists it brings are told, so their rows ask again. */
    pl_ui = pthread_self();
    pl_busy = 1;
    playlist_art_refresh();
    assert(timer_fn && !pl_ui_opens);
    run();
    pl_busy = 0;
    int opens = pl_opens;
    for (int i = 0; i < 20; ++i) assert(!playlist_art(7, "Seven", i & 1, url, sizeof url) && !timer_fn);
    assert(pl_opens == opens && !pl_ui_opens && !playlist_songs(7) && !pl_readies);
    playlist_art_refresh();
    run();
    assert(pl_opens == opens + 1 && !pl_ui_opens && playlist_songs(7) == 4 && pl_readies == 1 && pl_ready[0] == 7);
    pl_readies = 0;
    assert(!playlist_art(7, "Seven", 0, url, sizeof url) && timer_fn);
    run();
    assert(pl_readies == 1 && pl_ready[0] == 7);
    assert(tile_args() == 4 && !strcmp(ff_graph, graph) && !strcmp(ff_in[3], ff_in[0]));
    for (int i = 0; i < 3; ++i) {
        int hit = 0;
        for (int k = 0; k < 3; ++k) hit += !strcmp(ff_in[i], cached[k]);
        assert(hit == 1 && strcmp(ff_in[i], ff_in[(i + 1) % 3]));
    }
    assert(content(pl_file(path, "pl", 7, ".jpg"), "tile") && !tmp_files());
    assert(calls == 1 && strstr(made[0], ".tmp.jpg")); /* only the small one, from the 2x2 */
    assert(playlist_art(7, "Seven", 0, url, sizeof url) && !strncmp(url, "file://", 7) && !strcmp(url + 7, path));
    assert(playlist_art(7, "Seven", 1, url, sizeof url) && !strcmp(url + 7, pl_file(path, "pl", 7, "_s.jpg")) && !access(path, 0));
    assert(!timer_fn && pl_readies == 1); /* ready: nothing queued */
    /* Asks read the hashes refresh took: no SQLite on the UI thread, the same answers. */
    opens = pl_opens;
    for (int i = 0; i < 20; ++i)
        assert(playlist_art(7, "Seven", i & 1, url, sizeof url) && !strcmp(url + 7, pl_file(path, "pl", 7, i & 1 ? "_s.jpg" : ".jpg")));
    assert(pl_opens == opens && !timer_fn);
    /* A refresh the database refuses (busy) keeps the hashes it had. */
    pl_busy = 1, pl_refresh(), pl_busy = 0;
    assert(playlist_art(7, "Seven", 0, url, sizeof url) && !strcmp(url + 7, pl_file(path, "pl", 7, ".jpg")));

    /* Its own picture, _explaylist_data/<name>.jpg, wins over the 2x2. */
    FILE *f;
    pl_picture(PEQ_ROOT "/mnt/mmc/_explaylist_data/Seven.jpg", 640, 640, 1);
    assert(!playlist_art(7, "Seven", 0, url, sizeof url));
    run();
    assert(pl_readies == 2 && pl_ready[1] == 7);
    assert(playlist_art(7, "Seven", 0, url, sizeof url) && strstr(url, "/.coverflow/plc_7_") && content(url + 7, "Seven.jpg"));
    assert(playlist_art(7, "Seven", 1, url, sizeof url) && strstr(url, "_s.jpg") && !access(url + 7, 0));
    /* A 63-byte name with characters FAT refuses: its picture under the escaped name. */
    char name[64];
    snprintf(name, sizeof name, "AC/DC: Live?%051d", 0);
    assert(strlen(name) == 63);
    snprintf(path, sizeof path, PEQ_ROOT "/mnt/mmc/_explaylist_data/AC_DC_ Live_%051d.png", 0);
    pl_picture(path, 640, 640, 1);
    assert(!playlist_art(7, name, 0, url, sizeof url));
    run();
    assert(playlist_art(7, name, 0, url, sizeof url) && content(url + 7, strrchr(path, '/') + 1));

    /* A picture whose size its header doesn't tell: marked, and the 2x2 instead, from then on. */
    pl_song(8, 105, "PL A"), pl_song(8, 106, "PL C");
    pl_refresh();
    fputs("junk", f = fopen(PEQ_ROOT "/mnt/mmc/_explaylist_data/Bad one.jpg", "w")), fclose(f);
    assert(!playlist_art(8, "Bad one", 0, url, sizeof url));
    run();
    assert(tile_args() == 4 && !strcmp(ff_in[0], ff_in[3]) && !strcmp(ff_in[1], ff_in[2]) && strcmp(ff_in[0], ff_in[1]));
    assert(playlist_art(8, "Bad one", 0, url, sizeof url) && !strcmp(url + 7, pl_file(path, "pl", 8, ".jpg")));
    assert(!timer_fn && !tmp_files());
    /* A read that lands tells only the playlists whose songs it changed: 8's, not 7's. */
    int told = pl_readies;
    pl_song(8, 150, "PL B");
    playlist_art_refresh();
    run();
    assert(pl_readies == told + 1 && pl_ready[told % 16] == 8 && playlist_songs(8) == 3 && playlist_songs(7) == 4);
    assert(!playlist_art(8, "Bad one", 0, url, sizeof url));
    run();
    assert(playlist_art(8, "Bad one", 0, url, sizeof url) && !strcmp(url + 7, pl_file(path, "pl", 8, ".jpg")));

    /* Songs changed mid-build: the finished art keeps the old songs' name, which is never shown for
       the new ones; the next ask builds theirs. The covers are built here (none cached). */
    pl_song(9, 107, "PL D"), pl_song(9, 108, "PL E");
    pl_refresh();
    pl_file(old, "pl", 9, ".jpg");
    calls = 0, block_at = 0;
    assert(!playlist_art(9, "Nine", 0, url, sizeof url));
    wait_blocked();
    pl_song(9, 109, "PL F");
    playlist_art_refresh(); /* the list rebuilt meanwhile: the old songs' build never names its art */
    blocked = 0, block_at = -1;
    run();
    assert(content(old, "tile") && access(pl_file(path, "pl", 9, ".jpg"), 0) && !tmp_files());
    assert(tile_args() == 4 && strstr(ff_in[0], ".tmp.jpg") && !strcmp(ff_in[0], ff_in[3]) && !strcmp(ff_in[1], ff_in[2]));
    assert(!playlist_art(9, "Nine", 0, url, sizeof url));
    run();
    assert(playlist_art(9, "Nine", 0, url, sizeof url) && !strcmp(url + 7, path) && content(path, "tile"));

    /* A finished build hands the UI the songs it read, their hash and count, with no read of the
       table on the UI thread: songs added after the last refresh show their art and count. */
    pl_song(11, 115, "PL A"), pl_song(11, 116, "PL C");
    pl_refresh();
    pl_song(11, 117, "PL B");
    int scans = pl_scans;
    assert(!playlist_art(11, "Eleven", 0, url, sizeof url));
    run();
    assert(pl_scans == scans && playlist_songs(11) == 3);
    assert(playlist_art(11, "Eleven", 0, url, sizeof url) && !strcmp(url + 7, pl_file(path, "pl", 11, ".jpg")));

    /* The card full, or gone mid-build: nothing named, the worker ends, the next ask builds. */
    pl_song(10, 110, "PL G"), pl_song(10, 111, "PL H");
    pl_refresh();
    int readies = pl_readies;
    free_blocks = 0;
    assert(!playlist_art(10, "Ten", 0, url, sizeof url));
    run();
    free_blocks = 1 << 20;
    assert(access(pl_file(path, "pl", 10, ".jpg"), 0) && pl_readies == readies && !tmp_files());
    calls = 0, block_at = 0;
    assert(!playlist_art(10, "Ten", 0, url, sizeof url));
    wait_blocked();
    assert(!rename(PEQ_ROOT "/mnt/mmc", PEQ_ROOT "/mnt/gone"));
    blocked = 0, block_at = -1;
    run();
    assert(calls == 1 && pl_readies == readies); /* stopped at the card: no second album, no small one */
    assert(!rename(PEQ_ROOT "/mnt/gone", PEQ_ROOT "/mnt/mmc"));
    /* the card pulled in album_art leaves its note, which would strike that album, as Cover Flow's */
    assert(!unlink(PEQ_ROOT "/mnt/mmc/.coverflow/pl-building"));
    assert(access(path, 0) && !tmp_files());
    assert(!playlist_art(10, "Ten", 0, url, sizeof url));
    run();
    assert(playlist_art(10, "Ten", 0, url, sizeof url) && content(path, "tile"));
    /* A refresh after a song change: the new songs' hash, its art still to build. */
    pl_song(10, 112, "PL I");
    assert(playlist_art(10, "Ten", 0, url, sizeof url) && !strcmp(url + 7, path)); /* until a refresh */
    pl_refresh();
    assert(!playlist_art(10, "Ten", 0, url, sizeof url));
    run();
    assert(playlist_art(10, "Ten", 0, url, sizeof url) && !strcmp(url + 7, pl_file(path, "pl", 10, ".jpg")));
    /* Stopped (the page closed) mid-build: back after the one cover being built, nothing named,
       no marker. While it builds, each tick holds off Standby and auto power-off, so the card is
       not unmounted under it. */
    pl_song(12, 113, "PL J"), pl_song(12, 114, "PL K");
    pl_refresh();
    calls = 0, block_at = 0;
    assert(!playlist_art(12, "Twelve", 0, url, sizeof url));
    wait_blocked();
    int awake = pl_awake, (*tick)(const void *) = timer_fn;
    timer_fn = 0, tick(0);
    assert(pl_awake == awake + 1 && timer_fn);
    pthread_t releaser;
    pthread_create(&releaser, 0, release, 0);
    readies = pl_readies;
    playlist_art_stop();
    pthread_join(releaser, 0);
    block_at = -1;
    assert(calls == 1 && pl_readies == readies && !timer_fn);
    assert(access(pl_file(path, "pl", 12, ".jpg"), 0) && !tmp_files());
    playlist_art_stop();

    /* Albums Cover Flow knows have no art (its empty marker) are not tried again, though their
       songs would give some now: twenty of them are no asks, and the playlist is marked. */
    static char albums[20][16];
    for (int i = 0; i < 20; ++i) {
        snprintf(albums[i], 16, "PL R%02d", i);
        pl_song(13, 120 + i, albums[i]);
        snprintf(path, sizeof path, PEQ_ROOT "/mnt/mmc/.coverflow/%08x.jpg", tags_key("Artist", albums[i]));
        fclose(fopen(path, "w"));
    }
    pl_refresh();
    int asks = album_asks;
    assert(!playlist_art(13, "Thirteen", 1, url, sizeof url));
    run();
    assert(album_asks == asks && content(pl_file(path, "pl", 13, ".jpg"), "") && !tmp_files());
    assert(!playlist_art(13, "Thirteen", 1, url, sizeof url) && !timer_fn); /* marked: none, not queued */

    /* A 2x2 whose ffmpeg fails, run to its own exit: marked as none, not built again at every ask. */
    pl_song(66, 140, "PL A"), pl_song(66, 141, "PL C");
    pl_refresh();
    assert(!playlist_art(66, "Sixty-six", 1, url, sizeof url));
    run();
    assert(tile_args() == 4 && content(pl_file(path, "pl", 66, ".jpg"), "") && !tmp_files());
    assert(!playlist_art(66, "Sixty-six", 1, url, sizeof url) && !timer_fn);

    /* A hundred playlists listed at once: every ask answers at once, placeholders
       while one worker builds a job at a time (the first holds its first cover meanwhile, and no
       other cover starts); each playlist queued once however often it is asked (twice each here:
       128 jobs would hold only 64 playlists), and each fills in. */
    pl_n = 0;
    playlist_art_ready = heard;
    for (int cd = 0; cd < 100; ++cd) pl_song(cd, 1000 + cd, "PL Many");
    pl_refresh();
    calls = 0, block_at = 0;
    for (int cd = 0; cd < 100; ++cd)
        for (int twice = 0; twice < 2; ++twice) {
            snprintf(name, sizeof name, "Many %d", cd);
            assert(!playlist_art(cd, name, 1, url, sizeof url));
        }
    wait_blocked();
    usleep(20000);
    assert(calls == 1 && timer_fn);
    for (int cd = 0; cd < 100; ++cd) assert(!pl_heard[cd]);
    blocked = 0, block_at = -1;
    run();
    for (int cd = 0; cd < 100; ++cd) {
        snprintf(name, sizeof name, "Many %d", cd);
        assert(pl_heard[cd] == 1 && playlist_art(cd, name, 1, url, sizeof url) &&
               !strcmp(url + 7, pl_file(path, "pl", cd, "_s.jpg")));
    }
    assert(!timer_fn && !tmp_files());
    playlist_art_ready = 0;
    embedded_fails = fails;
}

/* The 2x2's album builds under a synced note of their own (pl-building), so an album whose cover
   kills or hangs demo is struck at the worker's next start, not tried again at every open. */
#define PL_NOTE PEQ_ROOT "/mnt/mmc/.coverflow/pl-building"
char *art_path(char *out, unsigned key, const char *suffix);
void coverflow_clean_end(void);
static void pl_write_note(unsigned key, const char *track) {
    FILE *f = fopen(PL_NOTE, "wb");
    fwrite(&key, 4, 1, f), fputs(track, f), fclose(f);
}
static void playlist_art_crash(void) {
    char url[700], path[600], note[700], log[4096];
    int fails = embedded_fails, n;
    embedded_fails = 0;
    pl_n = 0;
    pl_song(20, 2001, "PL Crash");
    unsigned key = tags_key("Artist", "PL Crash");
    pl_refresh();
    calls = 0, block_at = 0;
    assert(!playlist_art(20, "Twenty", 0, url, sizeof url));
    wait_blocked(); /* in album_art: the note holds the album's key and track */
    FILE *f = fopen(PL_NOTE, "rb");
    n = f ? (int)fread(note, 1, sizeof note, f) : 0;
    if (f) fclose(f);
    assert(n == 4 + (int)strlen(pl_urls[0]) && !memcmp(note, &key, 4) && !memcmp(note + 4, pl_urls[0], n - 4));
    blocked = 0, block_at = -1;
    run();
    assert(access(PL_NOTE, 0) && !access(pl_file(path, "pl", 20, ".jpg"), 0) && !tmp_files());

    /* A note a build left (demo died in it): the next start strikes its album, Cover Flow's empty
       marker and a crash-log line, and never asks for its art. */
    pl_song(21, 2002, "PL Struck");
    pl_refresh();
    pl_write_note(tags_key("Artist", "PL Struck"), pl_urls[1]);
    unlink(PEQ_ROOT "/mnt/mmc/q2-crash.log");
    int asks = album_asks;
    assert(!playlist_art(21, "Twenty-one", 0, url, sizeof url));
    run();
    snprintf(log, sizeof log, "== cover flow skipped\n%s\n", pl_urls[1]);
    assert(album_asks == asks && access(PL_NOTE, 0) && content(PEQ_ROOT "/mnt/mmc/q2-crash.log", log));
    assert(content(art_path(path, tags_key("Artist", "PL Struck"), ""), ""));
    assert(content(pl_file(path, "pl", 21, ".jpg"), "")); /* its one album known to have none */

    /* A note whose album's art is there leaves the art alone. */
    art_path(path, key, "");
    fputs("art", f = fopen(path, "w")), fclose(f);
    pl_write_note(key, pl_urls[0]);
    pl_song(22, 2003, "PL Crash");
    pl_refresh();
    assert(!playlist_art(22, "Twenty-two", 0, url, sizeof url));
    run();
    assert(content(path, "art") && access(PL_NOTE, 0));

    /* A clean end (power-off) mid-build stops the worker before its next cover: no note of the next
       album's outlives demo for the next start to strike, the one in hand's goes, nothing is named. */
    pl_song(23, 2004, "PL End A"), pl_song(23, 2005, "PL End B");
    pl_refresh();
    calls = 0, block_at = 0, asks = album_asks;
    assert(!playlist_art(23, "Twenty-three", 0, url, sizeof url));
    wait_blocked(); /* in the first album's album_art, under its note */
    coverflow_clean_end();
    assert(access(PL_NOTE, 0));
    blocked = 0, block_at = -1;
    run();
    assert(album_asks == asks + 1 && access(PL_NOTE, 0) && !tmp_files());
    assert(access(pl_file(path, "pl", 23, ".jpg"), 0));

    /* A clean end with no build running is no album's fault either: the note goes. */
    pl_write_note(key, pl_urls[0]);
    coverflow_clean_end();
    assert(access(PL_NOTE, 0) && !pl_ui_opens);
    playlist_art_stop(); /* its cancel dropped, for the tests after */
    embedded_fails = fails;
}

/* Each ffmpeg run so far (the stub counts them). */
static int ff_runs(void) {
    int n = 0;
    FILE *f = fopen(ART_FFMPEG ".runs", "r");
    for (int c; f && (c = fgetc(f)) != EOF;) n += c == '\n';
    if (f) fclose(f);
    return n;
}
/* playlist cd's files of kind, as a glob's count, and whether the last one is empty */
static int pl_files(const char *kind, int cd, int *empty) {
    char want[32], path[600];
    int n = 0;
    snprintf(want, sizeof want, "%s_%d_", kind, cd);
    DIR *d = opendir(PEQ_ROOT "/mnt/mmc/.coverflow");
    for (struct dirent *e; d && (e = readdir(d));) {
        if (strncmp(e->d_name, want, strlen(want)) || strstr(e->d_name, "_s.jpg")) continue;
        snprintf(path, sizeof path, PEQ_ROOT "/mnt/mmc/.coverflow/%s", e->d_name);
        ++n, *empty = content(path, "");
    }
    if (d) closedir(d);
    return n;
}
/* A picture replaced under its own name shows at the playlist's next ask, also after one refused for its size: told apart
 * by its time alone, or by its length alone. */
static void playlist_art_replaced(void) {
    static const struct { int w, h, longer; long time; } put[] = { { 4081, 3072, 0, 1000 }, { 640, 640, 0, 2000 }, { 640, 640, 1, 2000 } };
    const char *path = PEQ_ROOT "/mnt/mmc/_explaylist_data/Swap.jpg";
    char url[700], last[700] = "";
    int fails = embedded_fails;
    embedded_fails = 0;
    pl_n = 0;
    pl_song(134, 2105, "PL A");
    pl_refresh();
    for (int i = 0; i < 3; ++i) {
        pl_picture(path, put[i].w, put[i].h, 1);
        if (put[i].longer) assert(!truncate(path, 40));
        const struct timespec times[2] = { { put[i].time, 0 }, { put[i].time, 0 } };
        assert(!utimensat(AT_FDCWD, path, times, 0) && !playlist_art(134, "Swap", 0, url, sizeof url));
        run();
        assert(playlist_art(134, "Swap", 0, url, sizeof url) && strstr(url, i ? "/plc_" : "/pl_") && strcmp(url, last));
        strcpy(last, url);
    }
    unlink(path);
    embedded_fails = fails;
}
/* The user's own picture is decoded up to 12 MP (PL_PICTURE_PX) by its header: 4080 x 3072 (a Pixel's
   12 MP photo) runs ffmpeg, 4081 x 3072 is marked at once with no run and its 2x2 shows. One ffmpeg won't decode is
   marked too; one whose ffmpeg is killed (Big.png: memory short just then) is tried again at the
   next ask, never marked. */
static void playlist_art_kills(void) {
    char url[700], path[600];
    int empty = 0, runs, fails = embedded_fails;
    embedded_fails = 0;
    pl_n = 0;
    pl_song(120, 2101, "PL A"); /* its Cover Flow art cached: a 2x2 costs no run */
    pl_song(121, 2102, "PL A"), pl_song(122, 2103, "PL A"), pl_song(123, 2104, "PL A");
    pl_refresh();
    static const struct { int cd, w, h, decodes, runs, shown; const char *name; } cap[] = {
        { 121, 4080, 3072, 1, 1, 1, "Edge" }, { 122, 4081, 3072, 1, 0, 0, "Over" }, { 123, 3000, 4000, 0, 1, 0, "Junk" } };
    for (int i = 0; i < 3; ++i) {
        snprintf(path, sizeof path, PEQ_ROOT "/mnt/mmc/_explaylist_data/%s.jpg", cap[i].name);
        pl_picture(path, cap[i].w, cap[i].h, cap[i].decodes);
        runs = ff_runs();
        assert(!playlist_art(cap[i].cd, cap[i].name, 0, url, sizeof url));
        run();
        assert(ff_runs() == runs + cap[i].runs && pl_files("plc", cap[i].cd, &empty) == 1 && empty == !cap[i].shown);
        assert(playlist_art(cap[i].cd, cap[i].name, 0, url, sizeof url) && strstr(url, cap[i].shown ? "/plc_" : "/pl_"));
        unlink(path);
    }
    pl_picture(PEQ_ROOT "/mnt/mmc/_explaylist_data/Big.png", 4000, 3000, 1);
    for (int i = 0; i < 2; ++i) {
        runs = ff_runs();
        assert(!playlist_art(120, "Big", 0, url, sizeof url));
        run();
        assert(ff_runs() == runs + 1 && !pl_files("plc", 120, &empty) && !pl_files("pl", 120, &empty));
    }
    assert(!tmp_files());
    unlink(PEQ_ROOT "/mnt/mmc/_explaylist_data/Big.png");
    embedded_fails = fails;
}

/* The 2x2 is the first four albums with art in song id order, one Cover Flow found none for passed
   over; songs added after those four leave its covers as they were, in a file of the new songs'. */
static void playlist_art_order(void) {
    static const char *const names[] = { "PO A", "PO None", "PO B", "PO C", "PO D", "PO E", "PO F" };
    char url[700], path[600];
    int fails = embedded_fails;
    embedded_fails = 0;
    pl_n = 0;
    for (int i = 0; i < 7; ++i) {
        FILE *f = fopen(art_path(path, tags_key("Artist", names[i]), ""), "w");
        if (i != 1) fputs(names[i], f);
        fclose(f);
    }
    for (int i = 0; i < 6; ++i) pl_song(32, 3200 + i, names[i]);
    pl_refresh();
    for (int pass = 0; pass < 2; ++pass) {
        assert(!playlist_art(32, "Order", 0, url, sizeof url));
        run();
        assert(tile_args() == 4);
        for (int i = 0; i < 4; ++i) assert(!strcmp(ff_in[i], art_path(path, tags_key("Artist", names[i ? i + 1 : 0]), "")));
        assert(playlist_art(32, "Order", 0, url, sizeof url) && !strcmp(url + 7, pl_file(path, "pl", 32, ".jpg")));
        pl_song(32, 3210, names[6]), pl_song(32, 3211, names[3]); /* added after the four */
        pl_refresh();
    }
    embedded_fails = fails;
}

/* The messy library's (messy_on) playlist art: every bound holds, counted, never timed. */
static int runs_of(const char *what) { /* ffmpeg runs whose input names what */
    char line[1000];
    int n = 0;
    FILE *f = fopen(ART_FFMPEG ".runs", "r");
    while (f && fgets(line, sizeof line, f)) n += !!strstr(line, what);
    if (f) fclose(f);
    return n;
}
static const char *messy_name(int cd, const char *l255) { /* the containers' names */
    return cd == 1 ? "Mix" : cd == 2 ? "Road Trip" : cd == 3 ? "\xc3\x9c" "n\xc3\xaf" "c\xc3\xb8" "d\xc3\xa9/"
         : cd == 4 ? l255 : cd == 5 ? "Big" : "Playlist";
}
static void playlist_art_messy(void) {
    static const unsigned char png[24] = { 0x89, 'P', 'N', 'G', '\r', '\n', 0x1a, '\n', 0, 0, 0, 13,
                                           'I', 'H', 'D', 'R', 0, 0, 0x1f, 0x40, 0, 0, 0x1f, 0x40 };
    static const unsigned char sof2[32] = { 0xff, 0xd8, 0xff, 0xc2, 0, 17, 8, 0x0b, 0xb8, 0x0f, 0xa0, 3 };
    char url[700], path[1100], name[300];
    int fails = embedded_fails, empty = 0;
    embedded_fails = 1, free_blocks = 1 << 20; /* no embedded art: a build reaches its folder's cover, then ffmpeg */
    playlist_art_stop(); /* the covers' last worker: the shim's one timer slot lost its poll */
    messy_on();
    /* The card: cd 3's twenty live songs, each beside a cover.jpg; Big.png (8000 x 8000) for cd 5,
       Road Trip.jpg (progressive, 4000 x 3000) for cd 2; ten of cd 2's albums marked by Cover Flow as
       having none, and a hundred with art. No playlist's art yet. */
    for (int i = 0; i < MESSY_LIVE; ++i) {
        snprintf(path, sizeof path, PEQ_ROOT "/mnt/mmc/L/%d", i), mkdir(PEQ_ROOT "/mnt/mmc/L", 0755), mkdir(path, 0755);
        snprintf(path, sizeof path, PEQ_ROOT "/mnt/mmc/L/%d/t.flac", i), fclose(fopen(path, "w"));
        snprintf(path, sizeof path, PEQ_ROOT "/mnt/mmc/L/%d/cover.jpg", i), fclose(fopen(path, "w"));
    }
    FILE *f = fopen(PEQ_ROOT "/mnt/mmc/_explaylist_data/Big.png", "wb");
    fwrite(png, 1, sizeof png, f), fclose(f);
    f = fopen(PEQ_ROOT "/mnt/mmc/_explaylist_data/Road Trip.jpg", "wb");
    fwrite(sof2, 1, sizeof sof2, f), fclose(f);
    static char tag[4200];
    memset(tag, 'T', 4096);
    for (int i = 0; i < 500; i += i == 9 ? 391 : 1) { /* albums 0-9 marked none, 400-499 with art */
        snprintf(tag + 4096, 16, "%d", i);
        art_path(path, tags_key("Artist", tag), "");
        f = fopen(path, "w");
        if (i >= 400) fputs("art", f);
        fclose(f);
    }
    DIR *d = opendir(PEQ_ROOT "/mnt/mmc/.coverflow");
    for (struct dirent *e; d && (e = readdir(d));)
        if (!strncmp(e->d_name, "pl", 2) && strchr(e->d_name, '_'))
            snprintf(path, sizeof path, PEQ_ROOT "/mnt/mmc/.coverflow/%s", e->d_name), unlink(path);
    if (d) closedir(d);
    /* A Playlists rebuild of 101 rows: the refresh asks the worker, each row asks its art. No SQLite
       on the UI thread, at most two files opened per row (file_size), whatever the table holds. */
    int opens = pl_ui_opens, execs = messy_ui_execs, fopens = ui_fopens, runs = ff_runs();
    int gone0 = runs_of("/Gone/"), big0 = runs_of("Big.png"), road0 = runs_of("Road Trip.jpg");
    struct timespec t0, t1;
    playlist_art_ready = 0;
    playlist_art_refresh();
    clock_gettime(CLOCK_MONOTONIC, &t0);
    memset(name, 'L', 255), name[255] = 0; /* cd 4's: 255 characters */
    for (int cd = 0; cd <= 100; ++cd) playlist_art(cd, messy_name(cd, name), 1, url, sizeof url);
    clock_gettime(CLOCK_MONOTONIC, &t1);
    assert(pl_ui_opens == opens && messy_ui_execs == execs && ui_fopens - fopens <= 2 * 101);
    printf("playlist art, messy library: a 101-row rebuild asks %.3f ms a row on the UI thread (%d files opened)\n",
           ((t1.tv_sec - t0.tv_sec) * 1e3 + (t1.tv_nsec - t0.tv_nsec) / 1e6) / 101, ui_fopens - fopens);
    fflush(stdout);
    run(); /* the worker's read, then the first build: 101 jobs */
    assert(pl_page_most == 1024); /* a page of rows a statement: a writer waits for one, never the table */
    assert(playlist_songs(1) == 20000 && playlist_songs(2) == 5000 && playlist_songs(3) == 300 && playlist_songs(5) == 320);
    assert(playlist_songs(0) == 300); /* Q2 Pod's first playlist is cd 0 */
    assert(!playlist_songs(-1) && !playlist_songs(999)); /* junk: no playlist's */
    int forks = ff_runs() - runs;
    printf("playlist art, messy library: %d rows; first build of 101 playlists forked %d ffmpeg runs, %d on files gone\n",
           MESSY_ROWS, forks, runs_of("/Gone/") - gone0);
    fflush(stdout);
    assert(runs_of("/Gone/") == gone0 && runs_of("/mnt/mmc/S/") + runs_of("/mnt/mmc/P/") + runs_of("/mnt/mmc/B/") == 0);
    /* Road Trip's picture (12 MP: Big.png's 64 MP is never run), cd 2's 2x2 (its albums with art)
       and cd 3's (its live songs' covers) */
    assert(runs_of("Big.png") == big0 && runs_of("Road Trip.jpg") == road0 + 1 && forks == 3);
    assert(pl_files("pl", 3, &empty) == 1 && !empty); /* cd 3's twenty live songs: their 2x2, not a marker */
    assert(pl_files("pl", 1, &empty) == 1 && empty);  /* 20,000 albums, every file gone: marked, no run */
    assert(pl_files("pl", 2, &empty) == 1 && !empty && pl_files("plc", 2, &empty) == 1 && empty); /* the picture won't decode */
    assert(pl_files("plc", 5, &empty) == 1 && empty && pl_files("pl", 5, &empty) == 1 && empty); /* over 12 MP: marked */
    assert(!pl_ui_opens && !messy_ui_execs && !tmp_files() && access(PL_NOTE, 0));
    /* The page shown again: every row asks, the art there now answers at once, nothing built again. */
    runs = ff_runs(), fopens = ui_fopens;
    int reads = messy_reads;
    playlist_art_refresh();
    for (int cd = 0; cd <= 100; ++cd) playlist_art(cd, messy_name(cd, name), 1, url, sizeof url);
    assert(ui_fopens - fopens <= 2 * 101);
    run();
    assert(messy_reads == reads && playlist_songs(0) == 300); /* cd 0 kept by the refresh: no build */
    assert(ff_runs() == runs && runs_of("Big.png") == big0);
    assert(!pl_ui_opens && !messy_ui_execs && !tmp_files());
    /* Return mid-build waits for the cover in hand at most: none after it, nothing named or marked. */
    d = opendir(PEQ_ROOT "/mnt/mmc/.coverflow");
    for (struct dirent *e; d && (e = readdir(d));)
        if (!strncmp(e->d_name, "pl_3_", 5)) snprintf(path, sizeof path, PEQ_ROOT "/mnt/mmc/.coverflow/%s", e->d_name), unlink(path);
    if (d) closedir(d);
    calls = 0, block_at = 0, joining = 0;
    assert(!playlist_art(3, "Gone", 1, url, sizeof url));
    wait_blocked();
    pthread_t releaser;
    pthread_create(&releaser, 0, release, 0);
    playlist_art_stop();
    pthread_join(releaser, 0);
    block_at = -1;
    assert(calls == 1 && !pl_files("pl", 3, &empty) && !tmp_files() && access(PL_NOTE, 0));
    messy = 0;
    unlink(PEQ_ROOT "/mnt/mmc/_explaylist_data/Big.png"), unlink(PEQ_ROOT "/mnt/mmc/_explaylist_data/Road Trip.jpg");
    embedded_fails = fails;
}

/* Songs whose files are gone (deleted over USB, a bad m3u line: stock's rescan leaves playlist rows)
   cost no ffmpeg run and none of the 16 tries: forty of them ahead of the one album still there
   still give its art. */
static void playlist_art_gone(void) {
    char url[700], dir[600];
    int empty = 1, fails = embedded_fails, runs = ff_runs();
    embedded_fails = 1; /* no embedded art: each album's build reaches ffmpeg */
    pl_n = 0;
    for (int i = 0; i < 40; ++i) {
        snprintf(pl_urls[pl_n], 600, PEQ_ROOT "/music/Gone %d/1.flac", i);
        pl_rows[pl_n].cd = 121, pl_rows[pl_n].id = 2200 + i, pl_rows[pl_n].url = pl_urls[pl_n];
        pl_rows[pl_n].album = "Gone", pl_rows[pl_n].artist = pl_urls[pl_n], pl_rows[pl_n++].aa = "";
    }
    pl_song(121, 2300, "PL Live");
    snprintf(dir, sizeof dir, PEQ_ROOT "/music/PL Live/cover.jpg");
    fclose(fopen(dir, "w"));
    pl_refresh();
    assert(!playlist_art(121, "Gone", 0, url, sizeof url));
    run();
    assert(ff_runs() == runs && pl_files("pl", 121, &empty) == 1 && !empty && !tmp_files());
    embedded_fails = fails;
}

/* The card fills while a playlist's art is built, so the build fails: neither its own picture nor its 2x2 is
   marked as none, and the next ask with room builds it. */
static void playlist_art_full(void) {
    char url[700];
    int empty = 0, fails = embedded_fails;
    static const char own[] = PEQ_ROOT "/mnt/mmc/_explaylist_data/Full.jpg";
    pl_n = 0;
    pl_song(124, 2401, "PL Full");
    pl_refresh();
    for (int picture = 0; picture < 2; ++picture) {
        if (picture) pl_picture(own, 300, 300, 0);
        embedded_fails = 1, fills_after = statfs_calls + 1; /* after the build's own look */
        assert(!playlist_art(124, "Full", 0, url, sizeof url));
        run();
        assert(free_blocks == 4000 && !pl_files("plc", 124, &empty) && !pl_files("pl", 124, &empty) && !tmp_files());
        free_blocks = 1 << 20, embedded_fails = 0;
        if (picture) pl_picture(own, 300, 300, 1);
        assert(!playlist_art(124, "Full", 0, url, sizeof url));
        run();
        assert(pl_files(picture ? "plc" : "pl", 124, &empty) == 1 && !empty);
        if (!picture) assert(playlist_art(124, "Full", 0, url, sizeof url) && !unlink(url + 7));
    }
    fills_after = 0;
    unlink(own);
    embedded_fails = fails;
}

/* Refresh Cover Flow with Playlists open under Settings, mid-build: the build stops first (a join),
   so the 2x2 whose cached cover Refresh deletes is not tiled from a missing file and marked as
   none: no pl_ file, empty or not, and the next ask builds it. */
static void *release_soon(void *unused) { /* at the join, or after 200 ms when none comes */
    for (int i = 0; i < 200 && !joining; ++i) usleep(1000);
    blocked = 0;
    return 0;
}
static void playlist_art_refresh_cf(void) {
    extern void coverflow_refresh_art(void);
    char url[700], path[600];
    int empty = 0, fails = embedded_fails;
    embedded_fails = 0;
    pl_n = 0;
    pl_song(24, 2401, "PL Kept"), pl_song(24, 2402, "PL Built");
    FILE *f = fopen(art_path(path, tags_key("Artist", "PL Kept"), ""), "w");
    fputs("art", f), fclose(f);
    pl_refresh();
    calls = 0, block_at = 0, joining = 0;
    assert(!playlist_art(24, "Twenty-four", 0, url, sizeof url));
    wait_blocked(); /* "PL Built"'s album_art, "PL Kept"'s cached cover already picked */
    pthread_t releaser;
    pthread_create(&releaser, 0, release_soon, 0);
    coverflow_refresh_art();
    pthread_join(releaser, 0);
    block_at = -1;
    run();
    assert(!pl_files("pl", 24, &empty) && !tmp_files() && !timer_fn);
    assert(!playlist_art(24, "Twenty-four", 0, url, sizeof url));
    run();
    assert(pl_files("pl", 24, &empty) == 1 && !empty);
    embedded_fails = fails;
}

