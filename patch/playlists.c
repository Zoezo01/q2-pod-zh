/* Playlists: the editor, New, Delete and More, the hold menu's Add to Playlist picker and Classic's
 * page. */
#include "navigation.h"
#include "playlist_art.h"

enum { PLE_LIST, PLE_ADD, PLE_ACTIONS, PLE_REMOVE, PLE_SEARCH }; /* ple.mode: the editor's page */
/* Entry IDs are stock's order. Keep our records separate from browsing and the live queue. */
static struct {
    widget_t *page, *view;
    void *songs, *picker;
    widget_t *edit;
    void **match;
    int dest, mode, selected, pending, nmatch;
    unsigned key, timer, gen; /* gen: library_gen when picker was read */
    char name[128], query[128];
} ple __attribute__((section(".scratch")));

/* One private selection for demo's lifetime, so a covered stock picker keeps its batch intact. */
static void *ple_add_select __attribute__((section(".scratch")));
struct ple_check {
    void *a, *b;
    int seen;
};
static int ple_checked(void *ctx, int n, char **v, char **names) {
    struct ple_check *c = ctx;
    if (n != 4 || !v[0] || !v[1]) return 1;
    int id = atoi(v[0]);
    void *r = id == I(c->a, REC_ID) ? c->a : c->b;
    if (!r || id != I(r, REC_ID) || tk_strcmp(v[1], P(r, REC_PATH)) ||
        (v[2] ? atoi(v[2]) : 0) != I(r, REC_CUE_START) ||
        (v[3] ? atoi(v[3]) : 0) != I(r, REC_CUE_END))
        return 1;
    c->seen++;
    return 0;
}
/* One song into playlist dest (into 0xf00b; 0xf00a, My Fav, for ratings.c's card copy) through
 * stock's add (batch_add_file, 0x502d44), as class cls: in a list of its own, since stock rewrites
 * the added record's ID and cd_num, under ple_add_select. 0 with no memory for the list. Stock's
 * insert fails without a word. */
int pl_add_one(int cls, void *r, int into, int dest) {
    void *one = _create_deque("stSongInfo");
    if (!one) return 0;
    deque_init(one);
    _deque_push_back(one, r);
    if (!ple_add_select && (ple_add_select = _create_vector("int"))) {
        vector_init(ple_add_select);
        _vector_push_back(ple_add_select, 1);
    }
    if (ple_add_select) batch_add_file(cls, into, one, ple_add_select, dest);
    deque_destroy(one);
    return 1;
}
static int ple_changed(void *ctx, int n, char **v, char **names) {
    return n != 1 || !v[0] || atoi(v[0]) != 1;
}
static int ple_number(void *ctx, int n, char **v, char **names) {
    if (n != 1 || !v[0]) return 1;
    *(int *)ctx = atoi(v[0]);
    return 0;
}

/* Stock's shared connection, opened lazily and again after any error (0x5ccb00's jalr
 * sqlite3_open, tools/build.py), and ours (lib_db_open, the same pragma): the same wait, so Import,
 * Add to Playlist and Rename don't fail (stock's writers drop songs silently) while the art worker
 * reads. ponytail: a stock write that meets Home's or the update dialog's count (a read of the
 * whole songtable) now holds the UI up to 500 ms per statement before it fails as before; a shorter
 * timeout is the knob if that shows. */
int stock_db_open(const char *path, void **db) {
    int bad = sqlite3_open(path, db);
    if (!bad) sqlite3_exec(*db, "PRAGMA busy_timeout=500", 0, 0, 0);
    return bad;
}
/* The library database on a connection of the caller's, with its pragmas run (one exec); nonzero
 * when it won't open or a pragma fails. */
int lib_db_open(void **db, const char *pragmas) {
    return sqlite3_open("/mnt/data/database.db", db) || sqlite3_exec(*db, pragmas, 0, 0, 0);
}

/* Revalidate under the write lock; the temporary ID is above every occupied ID. */
static int ple_mutate(int dest, void *a, void *b) {
    void *db = 0;
    int ok = 0, temp = 0;
    char sql[512];
    struct ple_check check = { a, b, 0 };
    if (dest < 0 || dest >= 100 || !a || I(a, REC_ID) <= 100 ||
        (b && (I(b, REC_ID) <= 100 || I(a, REC_ID) == I(b, REC_ID))))
        return 0;
    if (lib_db_open(&db, "PRAGMA busy_timeout=500")) goto done;
    if (sqlite3_exec(db, "begin immediate", 0, 0, 0)) goto done;
    tk_snprintf(sql, sizeof sql,
                "select id,fileurl,time,time_end from playlist where cd_num=%d and id in (%d,%d)",
                dest, I(a, REC_ID), b ? I(b, REC_ID) : I(a, REC_ID));
    if (sqlite3_exec(db, sql, ple_checked, &check, 0) || check.seen != (b ? 2 : 1)) goto rollback;
    if (b) {
        /* No HAVING: the firmware's SQLite (3.19.3) refuses one without GROUP BY. The top id gives
         * NULL, which ple_number refuses. */
        if (sqlite3_exec(db,
                         "select case when ifnull(max(id),100)<2147483647 "
                         "then max(100,ifnull(max(id),100))+1 end from playlist",
                         ple_number, &temp, 0) ||
            temp <= 100)
            goto rollback;
        tk_snprintf(sql, sizeof sql,
                    "update playlist set id=%d where cd_num=%d and id=%d;select changes();"
                    "update playlist set id=%d where cd_num=%d and id=%d;select changes();"
                    "update playlist set id=%d where cd_num=%d and id=%d;select changes()",
                    temp, dest, I(a, REC_ID), I(a, REC_ID), dest, I(b, REC_ID), I(b, REC_ID), dest,
                    temp);
    } else
        tk_snprintf(sql, sizeof sql,
                    "delete from playlist where cd_num=%d and id=%d;select changes()", dest,
                    I(a, REC_ID));
    if (sqlite3_exec(db, sql, ple_changed, 0, 0) || sqlite3_exec(db, "commit", 0, 0, 0))
        goto rollback;
    ok = 1;
    goto done;
rollback:
    sqlite3_exec(db, "rollback", 0, 0, 0);
done:
    if (db) sqlite3_close(db);
    return ok;
}

/* The stored order (stock V1.39's Time added, V1.32's only one), not getMusicByPlayList's: a move
 * swaps two neighbours' ids, which means nothing in a list sorted by name. */
static int ple_query(void *ctx) { return sort_playlist_addtime(ple.dest); }
/* The editor shows the playlist's songs in that order (PLE_LIST), not Add Songs' A to Z. */
int ple_listing(void) { return ple.page && ple.mode == PLE_LIST; }
static void ple_reload(void) {
    int n;
    void *songs = staged(ple_query, 0, &n);
    if (ple.songs) deque_destroy(ple.songs);
    ple.songs = songs;
    int size = (int)deque_size(songs);
    if (ple.selected >= size) ple.selected = size ? size - 1 : 0;
}
/* The Add Songs picker's Search row filters by title, artist or album, ASCII case-insensitively.
 * Keep the displayed matches and one more for the Search for more songs row. The picker keeps
 * every song, so changing the query searches the whole library without re-staging it. */
#define PLE_ROWS 500
static int ple_has(const char *text, const char *query) { return text && strcasestr(text, query); }
static void ple_filter(void) {
    free(ple.match);
    ple.match = 0;
    ple.nmatch = 0;
    int n = ple.picker ? (int)deque_size(ple.picker) : 0;
    unsigned cap = n > PLE_ROWS ? PLE_ROWS + 1 : (unsigned)n;
    if (!n || !(ple.match = calloc(cap, sizeof *ple.match))) return;
    for (int i = 0; i < n && ple.nmatch <= PLE_ROWS; ++i) {
        void *r = deque_at(ple.picker, (unsigned)i);
        char name[512];
        const char *fields[] = { track_name(name, sizeof name, r), P(r, REC_ARTIST),
                                 P(r, REC_ALBUM) };
        for (unsigned f = 0; f < sizeof fields / sizeof *fields; ++f)
            if (ple_has(fields[f], ple.query)) {
                ple.match[ple.nmatch++] = r;
                break;
            }
    }
}
/* Stock's "select" check at the row's end, as the Shuffle and Repeat menus; the caption stops short
 * of it. */
static widget_t *ple_tick(widget_t *item) {
    widget_t *label = item ? widget_get_child(item, 0) : 0;
    if (!label) return 0;
    widget_move_resize(label, I(label, W_X), I(label, W_Y), 330 - I(label, W_X), I(label, W_H));
    widget_t *tick = image_create(item, 340, 0, 24, I(item, W_H));
    image_base_set_image(tick, "select");
    return tick;
}
static void ple_show(void);
static int ple_closed(void *ctx, event_t *event) {
    if (ple.timer) timer_remove(ple.timer);
    if (ple.songs) deque_destroy(ple.songs);
    if (ple.picker) deque_destroy(ple.picker);
    free(ple.match);
    unsigned key = ple.key; /* swallow the release even if the page closed during the press */
    memset(&ple, 0, sizeof ple);
    ple.key = key;
    return 0;
}
static void ple_move(int at, int dir) {
    int n = (int)deque_size(ple.songs), next = at + dir;
    if (at < 0 || at >= n || next < 0 || next >= n) return;
    if (ple_mutate(ple.dest, deque_at(ple.songs, (unsigned)at),
                   deque_at(ple.songs, (unsigned)next))) {
        ple.selected = next;
        ple_reload();
        ple_show();
    } else
        toast(tr("Could not save playlist"));
}
/* phase: press, release, or native delivery/long press. A repeat never moves twice. */
int ple_key(unsigned key, int phase) {
    if (key != KEY_BACK_BTN && key != KEY_FWD_BTN) return 0;
    unsigned bit = key == KEY_FWD_BTN ? 2 : 1;
    int live = ple.page && window_manager_get_top_window(window_manager()) == ple.page;
    if (!ple.page && !(ple.key & bit)) return 0;
    if (phase == 1 && !(ple.key & bit)) {
        ple.key |= bit;
        if (live && ple.mode == PLE_LIST && !ple.timer && usable())
            ple_move(widget_get_prop_int(ple.view, SEL, ple.selected + 2) - 2,
                     key == KEY_FWD_BTN ? 1 : -1);
    }
    if (phase == 2) ple.key &= ~bit;
    return 1;
}
static int ple_run(const void *unused);
static int ple_back(void *ctx, event_t *event) {
    if (I(event, EVENT_KEY) != KEY_RETURN) return 0;
    /* The search box's text is applied by the next loop pass, never under its own key event. */
    if (ple.mode == PLE_SEARCH) {
        if (!ple.timer) ple.timer = timer_add(ple_run, 0, 0);
        return STOP;
    }
    stop_timer(&ple.timer);
    if (ple.mode != PLE_LIST) {
        ple.mode = PLE_LIST;
        ple_reload();
        ple_show();
    } else
        navigator_back();
    return STOP;
}

/* Rebuilds and closes run after click delivery, as the queue menu does. */
static int ple_run(const void *unused) {
    ple.timer = 0;
    if (!ple.page) return 0;
    int action = ple.pending, mode = ple.mode;
    if (mode == PLE_LIST) {
        if (action == 1) {
            navigator_back();
            return 0;
        }
        if (!action) {
            /* A later Add Songs in this edit reuses the picker: the whole-library read and name
             * sort run again only when songtable changed since. The generation is taken before the
             * read, so one a scan moves meanwhile is never current (as cf.albums_gen), and a failed
             * read is retried. */
            unsigned gen = library_gen;
            if (!ple.picker || ple.gen != gen) {
                int n;
                if (ple.picker) deque_destroy(ple.picker);
                ple.picker = staged_music(all_songs, (void *)1, &n);
                ple.gen = n < 0 ? ~gen : gen;
            }
            ple_filter();
            ple.mode = PLE_ADD;
        } else {
            ple.selected = action - 2;
            ple.mode = PLE_ACTIONS;
        }
    } else if (mode == PLE_ADD) {
        if (!action)
            ple.mode = PLE_SEARCH;
        else if ((unsigned)(action - 1) >= (unsigned)ple.nmatch)
            return 0;
        else {
            void *r = ple.match[action - 1];
            if (checkPlayListExist(r, ple.dest))
                toast(tr("Already in playlist"));
            else {
                int before = (int)deque_size(ple.songs);
                if (!pl_add_one(0xf001, r, 0xf00b, ple.dest)) {
                    toast(tr("Could not save playlist"));
                    return 0;
                }
                ple_reload();
                int added = (int)deque_size(ple.songs) > before;
                if (added) ple_tick(widget_get_child(ple.view, (unsigned)action));
                toast(added ? tr("Added to Playlist") : tr("Could not save playlist"));
            }
            return 0; /* picker stays on its selected song */
        }
    } else if (mode == PLE_SEARCH) {
        if (!ple.edit || widget_get_text_utf8(ple.edit, ple.query, sizeof ple.query))
            ple.query[0] = 0;
        ple.mode = PLE_ADD;
        ple_filter();
    } else if (mode == PLE_ACTIONS) {
        if (action == 2)
            ple.mode = PLE_REMOVE;
        else {
            ple.mode = PLE_LIST;
            ple_move(ple.selected, action ? 1 : -1);
        }
    } else { /* PLE_REMOVE */
        if (!action && (unsigned)ple.selected < deque_size(ple.songs)) {
            if (ple_mutate(ple.dest, deque_at(ple.songs, (unsigned)ple.selected), 0))
                ple_reload();
            else
                toast(tr("Could not save playlist"));
        }
        ple.mode = PLE_LIST;
    }
    ple_show();
    return 0;
}
static int ple_pick(void *ctx, event_t *event) {
    if (!ple.timer) {
        ple.pending = (int)(long)ctx;
        ple.timer = timer_add(ple_run, 0, 0);
    }
    return 0;
}
/* ponytail: Add Songs builds every row it lists at once, a list_item and an hscroll_label each, so
 * it lists the first PLE_ROWS matches, under ringnav's MAX_ENTRIES (512) as Up Next's
 * 500, then a row that opens Search for the rest. A table_client page would list every song.
 * An edit's first Add Songs, and the first after library_gen moves, still reads and name-sorts the
 * whole library on the UI thread, and the list is held until the editor closes. */
/* That row opens the Search box, as row 0 does; picked by its own index, as a song's row is, it
 * would add the first match not listed. */
static int ple_more(void *ctx, event_t *event) { return ple_pick(0, event); }
/* The T9 box over the title: page children go so the keyboard has room. Its widget is named
 * search_edit, so navigation.c's search_key closes the keyboard before Return can destroy the edit
 * under it. */
static int ple_searched(void *ctx, event_t *event) {
    widget_set_focused(ple.edit, 0);
    input_method_request(input_method(), 0); /* Detach the keyboard before rebuilding its owner. */
    if (!ple.timer) ple.timer = timer_add(ple_run, 0, 0);
    return 0;
}
static void ple_search_show(void) {
    widget_destroy_children(ple.page);
    ple.view = 0;
    ple.edit = edit_create(ple.page);
    widget_set_name(ple.edit, "search_edit");
    t9_box(ple.page, ple.edit, tr("Search songs"));
    if (*ple.query) widget_set_text_utf8(ple.edit, ple.query);
    widget_on(ple.edit, EVT_IM_ACTION, ple_searched, 0);
    widget_set_focused(ple.edit, 1);
}
static void ple_show(void) {
    int mode = ple.mode;
    if (mode == PLE_SEARCH) {
        ple_search_show();
        return;
    }
    ple.edit = 0;
    int shown = ple.nmatch < PLE_ROWS ? ple.nmatch : PLE_ROWS, rest = ple.nmatch > shown;
    int n = mode == PLE_LIST      ? (int)deque_size(ple.songs) + 2
            : mode == PLE_ADD     ? (ple.nmatch ? shown + 1 + rest : 2)
            : mode == PLE_ACTIONS ? 3
                                  : 2;
    char title[256], name[512];
    tk_snprintf(title, sizeof title,
                mode == PLE_LIST      ? tr("Editing: %s")
                : mode == PLE_ADD     ? tr("Add Songs: %s")
                : mode == PLE_ACTIONS ? tr("Song Actions: %s")
                                      : tr("Remove song?: %s"),
                ple.name);
    /* a bar that holds captions has room for the task's name alone, and no first line for it */
    ple.view = long_list(
        ple.page, mode == PLE_ADD && !theme()->page_title_h ? tr("Add Songs") : title, n, 48);
    static const char *const actions[] = { N_("Move Up"), N_("Move Down"),
                                           N_("Remove from Playlist") };
    if (mode == PLE_ADD) {
        char search[192];
        tk_snprintf(search, sizeof search, tr("Search: %s"), ple.query);
        page_row_detail(ple.view, 0, *ple.query ? search : tr("Search"), 0, ple_pick);
        /* a tick on a song the playlist already holds: same path and CUE segment */
        unsigned mask = 0, *in = ple.nmatch ? rec_index(ple.songs, &mask) : 0;
        if (!ple.nmatch)
            page_row_detail(ple.view, 1, tr("No songs match"), 0, 0);
        else
            for (int i = 0; i < shown; i++) {
                widget_t *row = page_row_detail(
                    ple.view, i + 1, track_name(name, sizeof name, ple.match[i]), 0, ple_pick);
                if (in && rec_find(ple.songs, in, mask, ple.match[i])) ple_tick(row);
            }
        if (rest) page_row_detail(ple.view, shown + 1, tr("Search for more songs"), 0, ple_more);
        free(in);
    } else
        for (int i = 0; i < n; i++) {
            const char *caption =
                mode == PLE_LIST && i < 2 ? (i ? tr("Done") : tr("Add Songs"))
                : mode == PLE_ACTIONS     ? tr(actions[i])
                : mode == PLE_REMOVE
                    ? (i ? tr("Cancel") : tr("Remove from Playlist"))
                    : track_name(name, sizeof name,
                                 deque_at(ple.songs, (unsigned)(i - (mode == PLE_LIST ? 2 : 0))));
            page_row_detail(ple.view, i, caption, 0, ple_pick);
        }
    /* only the selected row's long title moves, as Songs' */
    for (int i = 0; !geom_val(V_TOOLBAR) && i < (int)widget_count_children(ple.view); ++i)
        hscroll_label_set_only_focus(widget_get_child(widget_get_child(ple.view, i), 0), 1);
    /* the song the list was on; Remove song? on its Cancel, as every confirm opens */
    if (n)
        ringnav_select(
            ple.view,
            mode == PLE_LIST ? ple.selected + 2 < n ? ple.selected + 2 : 0 : mode == PLE_REMOVE, n);
}
/* The editor on playlist ctx, its cd_num. */
static int ple_open(void *ctx, event_t *event) {
    if (ple.page) return 0;
    void *lists = P(p_deque_playlist, 0);
    unsigned at = playlist_index(lists, (int)(long)ctx);
    if (!lists || at >= deque_size(lists)) return 0;
    void *r = deque_at(lists, at);
    ple.dest = I(r, REC_DISC);
    if (ple.dest < 0 || ple.dest >= 100) return 0;
    tk_snprintf(ple.name, sizeof ple.name, "%s", P(r, REC_TITLE));
    ple.page = page_open("playlistedit_page", ple_closed, ple_back);
    if (ple.page) {
        ple_reload();
        ple_show();
    }
    return 0;
}
extern int stock_playlistsmore_trampoline(widget_t *, void *);
/* Stock's allocator assumes ID order; Library presents headers in name order. Allocate under
 * the database lock instead, and report a failed insert instead of pretending it succeeded. */
static int playlist_used(void *ctx, int n, char **v, char **names) {
    if (n != 1 || !v[0]) return 1;
    int id = atoi(v[0]);
    if (id >= 0 && id < 100) ((unsigned char *)ctx)[id] = 1;
    return 0;
}
static int pl_free_id(void *db) {
    unsigned char used[100] = { 0 };
    if (sqlite3_exec(db, "select id from playlist where id <= 100", playlist_used, used, 0))
        return -1;
    for (int id = 0; id < 100; ++id)
        if (!used[id]) return id;
    return -1;
}
static int pl_create(void *db, int id, const char *name) {
    char title[64], quoted[2 * sizeof title + 1], sql[512];
    unsigned n = 0;
    if (name && *name)
        tk_snprintf(title, sizeof title, "%s", name);
    else
        tk_snprintf(title, sizeof title, "Playlist%d", id);
    int cut = name && strlen(name) >= sizeof title; /* maybe inside a character */
    if (cut) utf8_mend(title);
    if (!scan_quote(quoted, sizeof quoted, &n, title)) return -1;
    int exists = 0;
    tk_snprintf(sql, sizeof sql, "select count(*) from playlist where id <= 100 and filename=%s",
                quoted);
    /* As stock, the whole name: a cut one matching would make importPlayList file its songs
     * under -2. */
    if (!cut && sqlite3_exec(db, sql, ple_number, &exists, 0)) return -1;
    if (exists) return -2;
    tk_snprintf(sql, sizeof sql,
                "insert into playlist values (%d,%s,'','','','',%s,'','',0,0,%d,0,0,0,0,0,0);"
                "select changes()",
                id, quoted, quoted, id);
    return sqlite3_exec(db, sql, ple_changed, 0, 0) ? -1 : id;
}

int ringnav_playlist_create(void *list, const char *name) {
    void *db = 0;
    int id = -1;
    if (list && !lib_db_open(&db, "PRAGMA busy_timeout=500") &&
        !sqlite3_exec(db, "begin immediate", 0, 0, 0)) {
        id = pl_free_id(db);
        if (id >= 0) id = pl_create(db, id, name);
        if (id >= 0 && sqlite3_exec(db, "commit", 0, 0, 0)) id = -1;
        if (id < 0) sqlite3_exec(db, "rollback", 0, 0, 0);
    }
    if (db) sqlite3_close(db);
    return id;
}

/* Stock's playlist file parser (toolsParseM3u8Format), as Folders, Import Playlists, Memory
 * Playback and SyncLink open one: it copies the path into two 0x400-byte stack buffers and takes
 * its folder up to the last '/'. A path that does not fit, or
 * does not start with '/', fails as a file stock can't open does: its list emptied, -1. So does one
 * not named .m3u or .m3u8: SyncLink's phone names the file, and gets its lines back. */
extern int stock_m3u_parse_trampoline(const char *path);
int ringnav_m3u_parse(const char *path) {
    const char *ext = path ? strrchr(path, '.') : 0;
    if (ext && *path == '/' && strlen(path) < 0x400 &&
        (!strcasecmp(ext, ".m3u") || !strcasecmp(ext, ".m3u8")))
        return stock_m3u_parse_trampoline(path);
    deque_clear(P(tools_pdeq_directory, 0));
    return -1;
}

/* It, the lyrics loader (mcl_parse_lrc_file, out /tmp/templyric) and the CUE parser
 * (tools_parse_cue_file, out /tmp/tempcue.cue) convert a UTF-16 or GB18030 file with an iconv
 * command for system(), the path in its text. Those sprintfs (ICONV_CMD_CALLS) come to the entry
 * named for their cmd's size: stock's command up to its quoted path, the path in single quotes
 * (sh_quoted, as a folder's delete), then >out, emptied before iconv runs. A path with no room, or
 * a format with no quoted path (the build checks stock's), only empties out, so nothing of the
 * last file converted there is read. ponytail: room for a path of 968 bytes at the playlist
 * parser and 459 at the CUE parser, each ' taking three more, where a card path reaches 0x3ff; a
 * longer one's file lists nothing. The lyrics loader's 0x600 bytes hold a path of 0x3ff bytes
 * with up to 154 's; one with more shows no lyrics. */
static int iconv_cmd(char *cmd, unsigned n, const char *fmt, const char *path, const char *out) {
    unsigned at = sh_quoted(cmd, n - 2 - strlen(out), fmt, path);
    return (int)at + snprintf(cmd + at, n - at, " >%s", out);
}

/* The playlist parser's 0x400 bytes. */
int ringnav_iconv_cmd_0x400(char *cmd, const char *fmt, const char *path, const char *out) {
    return iconv_cmd(cmd, 0x400, fmt, path, out);
}

/* The lyrics loader's 0x600 bytes. */
int ringnav_iconv_cmd_0x600(char *cmd, const char *fmt, const char *path, const char *out) {
    return iconv_cmd(cmd, 0x600, fmt, path, out);
}

/* The CUE parser's 0x200 bytes. */
int ringnav_iconv_cmd_0x200(char *cmd, const char *fmt, const char *path, const char *out) {
    return iconv_cmd(cmd, 0x200, fmt, path, out);
}

static int pl_queue_track(void *db, void *r, int id, int dest) {
    const char *path = r ? P(r, REC_PATH) : 0;
    if (!path || I(r, REC_TYPE) != 8 || !tk_str_start_with(path, "/mnt/mmc/") || access(path, 0))
        return 0;
    const char *name = strrchr(path, '/') + 1;
    const char *title = P(r, REC_TITLE);
    const char *const fields[] = { name,
                                   path,
                                   P(r, REC_ALBUM),
                                   P(r, REC_ARTIST),
                                   P(r, REC_GENRE),
                                   title && *title ? title : name,
                                   P(r, 0x20), /* composer, as in the library scanner */
                                   P(r, REC_ALBUM_ARTIST) };
    char sql[8192];
    unsigned n = tk_snprintf(sql, sizeof sql,
                             "insert into playlist(id,filename,fileurl,album,songer,style,name,"
                             "composer,albumsonger,cd_num,track,time,time_end,year,time_create,"
                             "Initial,bitdepth,samprate) values(%d,",
                             id);
    for (unsigned i = 0; i < sizeof fields / sizeof *fields; ++i) {
        if (!scan_quote(sql, sizeof sql, &n, fields[i])) return 0;
        sql[n++] = ',';
    }
    if ((unsigned)tk_snprintf(sql + n, sizeof sql - n, "%d,%d,%d,%d,0,0,0,0,0);select changes()",
                              dest, I(r, REC_TRACK), I(r, REC_CUE_START),
                              I(r, REC_CUE_END)) >= sizeof sql - n)
        return 0;
    return !sqlite3_exec(db, sql, ple_changed, 0, 0);
}

/* One transaction for the header and every occurrence, in queue order. */
void playlist_save_queue(void *queue) {
    unsigned count = deque_size(queue);
    if (count > PL_ADD_MAX) {
        toast(tr("Save up to 500 songs. Queue unchanged."));
        return;
    }
    void *db = 0;
    int dest = -2, last = 0, ok = 0;
    char name[64];
    if (!count || library_scanning() || lib_db_open(&db, "PRAGMA busy_timeout=500")) goto done;
    if (sqlite3_exec(db, "begin immediate", 0, 0, 0)) goto done;
    /* The write lock keeps this slot free across name clashes. At most 100 other headers,
     * including stock's slot 100, can have taken a name. */
    int id = pl_free_id(db);
    if (id < 0) goto rollback;
    for (int i = 1; i <= 101 && dest == -2; ++i) {
        tk_snprintf(name, sizeof name, "Queue %d", i);
        dest = pl_create(db, id, name);
    }
    if (dest < 0 ||
        sqlite3_exec(db,
                     "select case when ifnull(max(id),100)<=2147483647 "
                     "then max(100,ifnull(max(id),100)) end from playlist",
                     ple_number, &last, 0) ||
        last > 2147483647 - (int)count)
        goto rollback;
    ringnav_wdt_long();
    for (unsigned i = 0; i < count; ++i)
        if (!pl_queue_track(db, deque_at(queue, i), ++last, dest)) goto rollback;
    if (sqlite3_exec(db, "commit", 0, 0, 0)) goto rollback;
    ok = 1;
    goto done;
rollback:
    sqlite3_exec(db, "rollback", 0, 0, 0);
done:
    if (db) sqlite3_close(db);
    if (ok) {
        g_delete_flag = 1; /* Reload stock's list if it is still open under Now Playing. */
        char message[128];
        tk_snprintf(message, sizeof message, tr("Saved as %s"), name);
        toast(message);
    } else
        toast(tr("Could not save playlist"));
}

/* A volume window can cover our modal dialog while its UI loop is running. */
int confirm_active(void) {
    if (st.confirm_verb) return 1;
    widget_t *top = window_manager_get_top_window(window_manager());
    return top && !strcmp(widget_get_prop_str(top, "name", ""), "confirminfo_dialog");
}

/* A confirm whose second cell says verb, under a theme that dresses it the tray (a row action's:
 * the prompt's own text isn't read) or the page. A newline in text starts a second line: stock's
 * two-line prompt, kind 2, which reads that line at its context's 0x208. */
int confirm_over(const char *text, const char *verb, int tray) {
    struct {
        int kind, ms;
        char text[0x400];
    } prompt = { 1, 0, "" };
    unsigned cut = 0;
    while (text[cut] && text[cut] != '\n') ++cut;
    tk_snprintf(prompt.text, sizeof prompt.text, "%s", text);
    if (text[cut] && cut < 0x200) {
        prompt.kind = 2;
        prompt.text[cut] = 0;
        tk_snprintf(prompt.text + 0x200, 0x200, "%s", text + cut + 1);
    }
    st.confirm_verb = verb;
    st.confirm_tray = tray;
    int answer = navigator_to_with_context("dialog/confirminfo_dialog", &prompt);
    st.confirm_verb = (const char *)0;
    st.confirm_win = (void *)0;
    return answer;
}
int ringnav_playlist_delete(widget_t *win, event_t *event) {
    void *db = 0;
    int id = widget_get_prop_int(win, "_playlist", -1), ok = 0;
    if (id < 0 || id >= 100) return 0;
    if (confirm_over(tr("Delete Playlist?"), tr("Delete"), 1) != 10) return 0;
    char sql[256];
    if (lib_db_open(&db, "PRAGMA busy_timeout=500")) goto done;
    if (sqlite3_exec(db, "begin immediate", 0, 0, 0)) goto done;
    tk_snprintf(sql, sizeof sql,
                "delete from playlist where id=%d;select changes();"
                "delete from playlist where id>100 and cd_num=%d",
                id, id);
    if (sqlite3_exec(db, sql, ple_changed, 0, 0) || sqlite3_exec(db, "commit", 0, 0, 0)) {
        sqlite3_exec(db, "rollback", 0, 0, 0);
        goto done;
    }
    ok = 1;
done:
    if (db) sqlite3_close(db);
    if (ok) {
        g_delete_flag = 1;
        navigator_back();
    }
    toast(ok ? tr("Playlist deleted") : tr("Could not delete playlist"));
    return 0;
}

/* The More page in front again: the row stock's Rename reads, where its playlist is now.
 * ponytail: a playlist deleted meanwhile has none, and Rename still takes the old row. */
static int more_front(void *win, event_t *event) {
    void *lists = P(p_deque_playlist, 0);
    unsigned at = playlist_index(lists, widget_get_prop_int(win, "_playlist", -1));
    if (lists && at < deque_size(lists)) I(PL_RENAME_ROW, 0) = (int)at;
    return 0;
}
int ringnav_playlistsmore(widget_t *win, void *ctx) {
    int result = stock_playlistsmore_trampoline(win, ctx);
    if (win) {
        /* The playlist itself, not its row: a playlist made while this page is open (Now Playing's
         * Add to Playlist) loads the list again, and the row can then be another's. */
        void *lists = P(p_deque_playlist, 0);
        unsigned at = (unsigned)(long)ctx;
        int id = lists && at < deque_size(lists) ? I(deque_at(lists, at), REC_DISC) : -1;
        widget_set_prop_int(win, "_playlist", id);
        widget_on(win, EVT_WINDOW_FOREGROUND, more_front, win);
        /* Stock's row says Delete Song; this page deletes the whole playlist. Rename only this
         * label, as Now Playing's Delete Song still deletes the song. As its translation key, so a
         * re-translation keeps it (stock's tables lack the key, so it reads as given or as a
         * language pack's line for it). */
        widget_t *del = widget_lookup(win, "label_del", 1);
        if (del) widget_set_tr_text(del, N_("Delete Playlist"));
        /* A row like this page's stock Rename and Delete: a 375 px list_item, the set's pitch high
         * (SET0 72), holding a 335 px s_btn_listitem, its body high (68), its 52px icon at x 10 and
         * its 20px label at x 72. Edit Playlist follows the Delete row at the same spacing. */
        int h = geom(G_PITCH), inner = geom(G_BODY);
        /* (tools/ipod.py: a set without toolbars has them from the top) */
        widget_t *item = list_item_create(win, 0, (geom_val(V_TOOLBAR) ? 10 : 0) + 2 * h, 375, h);
        widget_use_style(item, "s_listitem_black");
        widget_t *button = button_create(item, 20, 0, 335, inner);
        widget_use_style(button, "s_btn_listitem");
        widget_on(button, EVT_CLICK, ple_open, (void *)(long)id);
        widget_t *image = image_create(button, 10, 0, 52, inner);
        image_base_set_image(image, "rename");
        image_set_draw_type(image, IMAGE_DRAW_CENTER);
        widget_t *label = hscroll_label_create(button, 72, 0, 253, inner);
        widget_use_style(label, "s_scrlabel_white20l");
        set_hscroll_label_attribute(label);
        widget_set_text_utf8(label, tr("Edit Playlist"));
        /* A set without settings icons: none here either, the text at its column */
        widget_t *const rows[][2] = { { widget_lookup(win, "img_rename", 1),
                                        widget_lookup(win, "label_rename", 1) },
                                      { widget_lookup(win, "img_del", 1), del },
                                      { image, label } };
        for (unsigned i = 0; !geom_val(V_SET_ICON) && i < 3; ++i) {
            widget_t *c = rows[i][1];
            if (rows[i][0]) widget_set_visible(rows[i][0], 0, 0);
            if (!c) continue;
            /* the row's whole width, so its chevron is the theme's: on all but Delete */
            widget_t *row = P(c, W_PARENT), *row_item = row ? P(row, W_PARENT) : (void *)0;
            int x = geom_val(V_TEXT_X) - SET_STOCK_X;
            if (row_item) {
                widget_move_resize(row, 0, 0, 375, h);
                x = geom_val(V_TEXT_X);
                if (i != 1) widget_set_visible(image_create(row_item, 302, 0, 50, 0), 0, 0);
            }
            widget_move_resize(c, x, I(c, W_Y), I(c, W_W), I(c, W_H));
            theme_font(c, ROLE_TITLE, FONT_ROW);
        }
    }
    return result;
}

/* The row alone selected in the stock batch record, as player_addplayList (0x51b818) does. Never
 * an index outside the record just sized: stock's batch_set_selectitem (0x502ac8) writes there
 * unchecked, and a record of none has no storage (a write through NULL). A cover's hold names no
 * row, so its menu leaves qm_idx and qm_rows as they were: both 0 after boot. */
void qm_select(void) {
    batch_init_selectrecord((int)st.qm_rows);
    if (st.qm_idx < st.qm_rows) batch_set_selectitem((int)st.qm_idx);
}

/* The picker's add of the marked rows (stock's add, 0x4b48c0), called where the row click started
 * a thread for it (tools/build.py PLAYLIST_ADD_THREAD). That thread reads the shown list by index,
 * and writes the song's id and cd_num into its row, while Return can reload the list. One marked
 * song is added here, on the UI thread, as stock adds from Now Playing: no thread comes back, so
 * tk_thread_start starts none, and the page's timer finds the add done at its next tick. Anything
 * else starts stock's thread, as stock did.
 * ponytail: more than a song (the artist page's Grid multi-select, touch only) still races a reload
 * on that thread; a sliced add as pl_add_pass's would end it. */
tk_thread_t *ringnav_playlist_add(void *(*add)(void *), void *arg) {
    void *list = P(p_deque_showlist, 0), *row = 0;
    unsigned marks = 0, n = list ? deque_size(list) : 0;
    for (unsigned i = 0; i < n && marks < 2; ++i)
        if (batch_get_selectitem((int)i)) row = deque_at(list, i), ++marks;
    if (marks != 1 || I(row, REC_TYPE) != 8) return tk_thread_create(add, arg);
    add(arg);
    return 0;
}

/* Stock playlist rows use the queue in add mode 2. Guard their final dispatch as well. */
#define PLAYLIST_PICK ((int (*)(void *, event_t *))0x4b49b0)
static void *pl_record(widget_t *button);
/* A row of songs' own (qm_own_songs, taken as the picker opened: qm_songs) into the picked
 * playlist, in qm_collect's order. The pick starts the add and writes nothing; pl_add_pass adds a
 * slice of the songs a pass of the UI's loop, each as the editor adds one (pl_add_one) as class
 * cls, so the loop paints, takes keys, runs stock's idle tick (0x523418: a song that ends plays
 * the next) and feeds the watchdog between slices. pa is the add under way: its timer (0 none),
 * the next song, the destination, the class and the counts below.
 * The pick is refused, with nothing written, for a row that is no playlist of the list (its index,
 * and a cd_num of 0-99: the table's rows above them are songs), a scan running (it writes on
 * stock's shared connection from its own thread), a count that can't be read, no song to add, or
 * no timer; one while an add is under way does nothing. A song is a record of type 8 whose file
 * is there: stock's add reads a folder file's tags without a look at the file (0x5268f0) and
 * writes a NULL path as text (0x5de844).
 * A pass adds songs until PL_ADD_SLICE_MS is used, one at least, and asks for the next after
 * PL_ADD_GAP_MS; under a scan it adds or checks none and looks again after PL_ADD_WAIT_MS.
 * Closing the picker (qm_playlist_gone) stops the add and keeps what was written. No menu opens
 * while the picker is up (qm_hold), so no other add starts and nothing else frees the songs.
 * The end waits, a look every PL_ADD_WAIT_MS, for the picker on top and still: under a lock
 * screen, another's toast or its own close's slide the toast would nest and the close meet a
 * window that is going. Stock silently skips both duplicates and failed inserts. If the count
 * grew by less than requested, check membership in slices too. A partial add leaves the picker
 * up for a retry. Only a confirmed add frees the songs before the toast, whose loop may close
 * the picker or bring a second pick.
 * ponytail: a longer slice adds sooner and answers the wheel later. Classic's
 * rebuild of the rows (pl_rows, after New Playlist…) writes Playlists over Working… mid-add. */
#define PL_ADD_SLICE_MS 100
#define PL_ADD_GAP_MS 10
#define PL_ADD_WAIT_MS 250
static struct {
    unsigned timer, at;
    int dest, cls, before, requested, present;
    int added; /* -1 while adding, then the count increase while checking */
} pa __attribute__((section(".scratch")));
static int pl_song(void *t) {
    return I(t, REC_TYPE) == 8 && P(t, REC_PATH) && !access(P(t, REC_PATH), 0);
}
static int pl_count(int dest) {
    char sql[80];
    tk_snprintf(sql, sizeof sql, "select count(*) from playlist where id>100 and cd_num=%d", dest);
    return library_count(sql);
}
/* The picker's title, Working… while an add runs, else stock's (0x4b503c): Classic's bar is its
 * navbar's label (bar_title_of), written with it as pl_rows does. */
void pl_title(widget_t *win, int adding) {
    widget_t *title = widget_lookup(win, "scrlabel_title", 1);
    if (adding)
        widget_set_text_utf8(title, tr("Working…"));
    else
        widget_set_tr_text(title, "local_playlist");
    bar_title_sync(win);
}
static int pl_add_pass(const void *unused) {
    void *songs = qm_songs();
    widget_t *wm = window_manager(), *win = st.qm_playlist;
    unsigned start = (unsigned)time_now_ms(), n = songs ? deque_size(songs) : 0;
    if (!songs) return 0; /* the picker went */
    while (!library_scanning() && pa.at < n) {
        void *t = deque_at(songs, pa.at++);
        if (I(t, REC_TYPE) == 8) {
            if (pa.added < 0) {
                pa.requested++;
                if (pl_song(t)) pl_add_one(pa.cls, t, 0xf00b, pa.dest);
            } else if (P(t, REC_PATH) && checkPlayListExist(t, pa.dest) > 0)
                pa.present++;
        }
        if ((unsigned)time_now_ms() - start >= PL_ADD_SLICE_MS) break;
    }
    /* nothing to add this pass: it waits for the scan's end, or the picker on top and still */
    int scan = library_scanning(), wait = scan || pa.at >= n;
    widget_t *top = window_manager_get_top_window(wm);
    int blocked = scan || top != win || window_manager_is_animating(wm);
    if (blocked || pa.at < n) {
        unsigned next = timer_add(pl_add_pass, (void *)0, wait ? PL_ADD_WAIT_MS : PL_ADD_GAP_MS);
        if (next) {
            pa.timer = next;
            return 0;
        }
        return 8; /* RET_REPEAT: this timer can still finish the work */
    }
    if (pa.added < 0) {
        int after = pl_count(pa.dest);
        pa.added = after < 0 ? -1 : after - pa.before;
        if (pa.added >= 0 && pa.added < pa.requested) {
            pa.at = 0;
            return 8; /* verify without inserting again */
        }
        pa.present = pa.added;
    }
    pa.timer = 0;
    char message[128];
    int added = pa.added > 0 && pa.present == pa.requested;
    const char *said;
    if (pa.added < 0 || pa.added > pa.requested || pa.present < pa.added)
        said = tr("Could not verify playlist");
    else if (!pa.present)
        said = tr("Could not save playlist");
    else if (pa.present < pa.requested) {
        tk_snprintf(message, sizeof message, tr("%d of %d songs in playlist"), pa.present,
                    pa.requested);
        said = message;
    } else
        said = added ? tr("Added to Playlist") : tr("Already in playlist");
    if (added)
        qm_songs_free();
    else
        pl_title(win, 0);
    toast(said);
    if (added && st.qm_playlist) window_close(st.qm_playlist);
    return 0;
}
static int pl_add_songs(widget_t *button, int cls) {
    void *songs = qm_songs(), *r = pl_record(button);
    unsigned n = songs ? deque_size(songs) : 0;
    if (!songs || pa.timer) return 0; /* added already, under its toast; or an add under way */
    pa.dest = r ? I(r, REC_DISC) : -1;
    pa.cls = cls;
    pa.at = (unsigned)pa.dest < 100 && !library_scanning() ? 0 : n; /* else no song is looked for */
    while (pa.at < n && !pl_song(deque_at(songs, pa.at))) ++pa.at;
    if (pa.at < n && (pa.before = pl_count(pa.dest)) >= 0 &&
        (pa.timer = timer_add(pl_add_pass, (void *)0, PL_ADD_GAP_MS))) {
        pa.at = 0;
        pa.requested = pa.present = 0;
        pa.added = -1;
        pl_title(st.qm_playlist, 1);
    } else
        toast(tr("Could not save playlist"));
    return 0;
}
int qm_playlist_pick(void *ctx, event_t *event) {
    char click[0x30];
    int cls = qm_own_songs();
    if (cls) return pl_add_songs(ctx, cls);
    if (!qm_record()) {
        toast(tr("Queue unchanged"));
        return 0; /* a STOP would leave the list's scroll_view holding its grab */
    }
    qm_select();
    /* Classic's picker has no dots: a tap at their place picks */
    return PLAYLIST_PICK(
        ctx, geom_val(V_TOOLBAR) ? event : pointer_event_init(click, EVT_CLICK, ctx, 0, 0));
}

int qm_playlist_gone(void *ctx, event_t *event) {
    st.qm_playlist = 0;
    stop_timer(&pa.timer);
    qm_songs_free();
    return 0;
}

/* w's live EVT_CLICK handler item, as its emitter holds it (ctx @0, fn @12): fn 0 takes any
 * handler. A tap target has one. V1.39 widget emitter @0x60; emitter_on_with_tag items are {ctx,
 * id, type @8, handler, tag, working @0x14, pending_remove @0x15, next @0x20}. */
void *click_bound(widget_t *w, const void *fn) {
    void *emitter = w ? P(w, W_EMITTER) : (void *)0;
    for (void *item = emitter ? P(emitter, 0) : 0; item; item = P(item, EMIT_NEXT))
        if (I(item, EMIT_TYPE) == EVT_CLICK && (!fn || P(item, 12) == fn) &&
            !B(item, EMIT_PENDING_REMOVE))
            return item;
    return (void *)0;
}

static int pl_pick(void *ctx, event_t *event);
void qm_playlist_bind(widget_t *w, int depth, int (*pick)(void *, event_t *)) {
    if (!w || depth == 16) return;
    void *item = click_bound(w, (void *)PLAYLIST_PICK) ?: click_bound(w, (void *)pl_pick);
    if (item) {
        void *ctx = P(item, 0), *fn = P(item, 12);
        widget_off_by_func(w, EVT_CLICK, fn, ctx);
        widget_on(w, EVT_CLICK, pick, ctx);
    }
    for (unsigned i = 0, n = widget_count_children(w); i < n; ++i)
        qm_playlist_bind(widget_get_child(w, i), depth + 1, pick);
}

/* Classic's Playlists: under a set without toolbars (toolbar 0) the page is rows, as Songs'. Stock
 * still builds everything: its toolbar, hidden (tools/ipod.py), and its Import and Export tile row,
 * hidden, stay as the click targets; the rows stock can't have are added after each rebuild and
 * click those hidden widgets, so its mode, marks, dialogs and reload stay its own. Stock's own
 * handlers, which the rows' dispatch looks up: */
enum { PL_SELECT_ALL, PL_NEW, PL_EDIT, PL_IMPORT, PL_EXPORT, PL_DELETE, PL_DONE, PL_N };
static const unsigned pl_stock[PL_N] = { 0x4b4814, 0x4b4714, 0x4b4644, 0x4b5f88,
                                         0x4b5de0, 0x4b5c78, 0x4b475c };
/* on_common_keyup: the page's own static key-up until stock V1.34, which binds the shared one */
#define PLAYLIST_KEYUP ((int (*)(void *, event_t *))0x4f2a24)

/* A row's place on the list's two heights: name over second line in the page rows' boxes, which
 * hold their fonts; the dots or a mark at the right edge, centred on the picker's tick's column
 * (x 346), where the selected row's chevron (x 317) shows in their place. The text ends clear of
 * whichever shows. With Row Art its art leads, in an album row's column, the text after it. */
#define PL_MARK_X 333 /* the tick's column, the dots' hit */
void pl_fit(widget_t *button) {
    const theme_t *T = theme();
    widget_t *art = widget_lookup(button, PL_ART, 0);
    int h = I(button, W_H), width = 289, x = T->page_x;
    if (art && widget_get_visible(art)) {
        widget_move_resize(art, T->art_x, (h - geom(G_ART)) / 2, geom(G_ART), geom(G_ART));
        x = T->art_text_x - 2; /* hscroll_label's margin */
    }
    for (unsigned i = 0, n = widget_count_children(button); i < n; ++i) {
        widget_t *c = widget_get_child(button, i);
        const char *name = widget_get_prop_str(c, "name", "");
        if (tk_str_start_with(name, "img_more") && widget_get_visible(c)) {
            widget_move_resize(c, 321, 0, 50, h);
        } else if (tk_str_start_with(name, "img_choice") && widget_get_visible(c)) {
            width = 309;
            widget_move_resize(c, PL_MARK_X, 0, 26, h);
            /* stock's mark is a disc: as a picker's, for paint_radio's tick */
            if (!tk_strcmp(widget_get_prop_str(c, "image", ""), "mulselect"))
                image_base_set_image(c, "select");
        }
    }
    widget_t *info = widget_lookup(button, "view_info", 0);
    if (!info || widget_count_children(info) < 2) return;
    width -= x - T->page_x;
    widget_move_resize(info, x, 0, width, h);
    widget_move_resize(widget_get_child(info, 0), 0, T->page_cap_y, width, T->page_cap_h);
    widget_move_resize(widget_get_child(info, 1), 0, T->page_det_y, width, T->page_det_h);
}

/* Stock's row, as the list's other two-line rows: its art stays under Row Art (not in the
 * picker), its count reads "N Songs". */
static widget_t *pl_art_image(widget_t *button);
static void pl_row(widget_t *item) {
    const theme_t *T = theme();
    char count[64];
    widget_t *button = widget_get_child(item, 0), *info = widget_lookup(button, "view_info", 0);
    widget_t *art = pl_art_image(button);
    int h = T->page_detail, add = widget_get_prop_int(window_of(item), PL_MODE, 0);
    if (!info || widget_count_children(info) < 2) return;
    widget_set_name(item, PAGE_TALL);
    widget_set_prop_int(item, PL_ROW, 1);
    widget_resize(item, I(item, W_W), h);
    widget_move_resize(button, 0, 0, 375, h);
    for (unsigned i = 0, n = widget_count_children(button); i < n; ++i) {
        widget_t *c = widget_get_child(button, i);
        const char *name = widget_get_prop_str(c, "name", "");
        if (tk_str_start_with(name, "img_more")) {
            /* emptied under the theme: paint_radio draws the dots; a picker has none */
            image_base_set_image(c, "unselect");
            if (add) widget_set_visible(c, 0, 0);
        } else if (c == art) {
            widget_set_visible(c, geom(G_ART) && !add, 0);
        } else if (c != info && !tk_str_start_with(name, "img_choice"))
            widget_set_visible(c, 0, 0);
    }
    widget_t *title = widget_get_child(info, 0), *second = widget_get_child(info, 1);
    const unsigned *s = widget_get_text(second);
    unsigned songs = 0;
    while (s && *s && (*s < '0' || *s > '9')) ++s;
    while (s && *s >= '0' && *s <= '9') songs = songs * 10 + (*s++ - '0');
    tk_snprintf(count, sizeof count, songs == 1 ? tr("%u Song") : tr("%u Songs"), songs);
    widget_set_text_utf8(second, count);
    hscroll_label_set_only_focus(title, 1);
    theme_font(title, ROLE_TALL, FONT_ROW);
    row_meta(second);
    pl_fit(button);
}

/* Each row's click runs next pass: stock's handler may rebuild the rows under it (a dialog's close
 * does) and it finds its widget by handler, as nothing stock names. The row is the action, whatever
 * scrolled: no index reaches stock. */
static void pl_rows(widget_t *win);
static widget_t *pl_target(widget_t *parent, unsigned fn) {
    for (unsigned i = 0, n = parent ? widget_count_children(parent) : 0; i < n; ++i)
        if (click_bound(widget_get_child(parent, i), (void *)fn))
            return widget_get_child(parent, i);
    return (void *)0;
}
/* The hidden widget stock binds action's handler to: in its toolbar, or its tile row. */
static widget_t *pl_find(widget_t *win, int action) {
    widget_t *view = widget_lookup(win, "scroll_view", 1);
    return pl_target(widget_lookup(win, "view_navbar", 1), pl_stock[action])
               ?: pl_target(view && widget_count_children(view) ? widget_get_child(view, 0)
                                                                : (void *)0,
                            pl_stock[action]);
}
static unsigned pl_timer
    __attribute__((section(".scratch"))); /* pl_click's pending row, its action the timer's ctx */
static int pl_due(const void *info) {
    widget_t *wm = window_manager(), *win = window_manager_get_top_window(wm);
    int action = (int)(long)P(info, TIMER_CTX);
    char click[0x30];
    pl_timer = 0;
    if (!(win && !tk_strcmp(widget_get_prop_str(win, "name", ""), "playlist_page"))) return 0;
    widget_t *w = pl_find(win, action);
    /* Import writes every song of every list it reads: the art's build steps aside (its reads
     * would make each insert wait), and the rebuild that follows asks again */
    if (w && action == PL_IMPORT) playlist_art_stop();
    if (w) stock_dispatch_trampoline(w, pointer_event_init(click, EVT_CLICK, w, 0, 0));
    /* a dialog's up, or gone: its close rebuilds the rows (Classic's: a toolbar's page has none) */
    if (window_manager_get_top_window(wm) == win && !geom_val(V_TOOLBAR)) pl_rows(win);
    return 0;
}
/* The latest row clicked in a pass is the one that runs. */
static int pl_click(void *action, event_t *event) {
    stop_timer(&pl_timer);
    pl_timer = timer_add(pl_due, action, 0);
    return 0;
}
/* The row goes to index at, or after the rest when at < 0. */
static void pl_action(widget_t *view, const char *caption, int action, int into, int at) {
    int h = geom(G_PITCH);
    widget_t *item = list_item_create(view, 0, 0, 0, h);
    widget_use_style(item, "s_listitem_black");
    widget_t *button = button_create(item, 0, 0, 375, h);
    widget_use_style(button, "s_btn_listitem");
    widget_set_name(button, PL_ACTION);
    widget_set_prop_int(item, PL_ACT, action + 1);
    widget_on(button, EVT_CLICK, pl_click, (void *)(long)action);
    widget_t *label = hscroll_label_create(button, theme()->page_x, 0, 289, h);
    widget_use_style(label, "s_scrlabel_white20l");
    set_hscroll_label_attribute(label);
    hscroll_label_set_only_focus(label, 1);
    widget_set_text_utf8(label, caption);
    theme_font(label, ROLE_TITLE, FONT_ROW);
    if (into) widget_set_visible(image_create(button, 302, 0, 50, 0), 0, 0); /* page_into's */
    if (at >= 0) widget_restack(item, at);
}

/* Which rows the mode shows, their words, the bar's: on every rebuild, and after a click or mark.
 * Moving between normal and select mode the selection stays on its playlist; marks only add rows
 * after it, so the count that load() would reset it on follows. */
static void pl_rows(widget_t *win) {
    widget_t *view = widget_lookup(win, "scroll_view", 1),
             *nav = widget_lookup(win, "view_navbar", 1);
    void *lists = P(p_deque_playlist, 0);
    if (!view) return;
    int add = widget_get_prop_int(win, PL_MODE, 0), marking = !add && g_navbar_status == 1,
        marks = 0, was = widget_get_prop_int(win, PL_MARKING, 0),
        n = lists ? (int)deque_size(lists) : 0, count = (int)widget_count_children(view);
    for (int i = 0; marking && i < n; ++i) marks += batch_get_selectitem(i) == 1;
    char words[96];
    widget_t *row[PL_N] = { 0 };
    int show[PL_N] = { marking, !marking, !marking && n > 0, 1, marks > 0, marks > 0, marking };
    for (int i = 0; i < count; ++i) {
        widget_t *item = widget_get_child(view, i);
        int action = widget_get_prop_int(item, PL_ACT, 0) - 1;
        if (action < 0 || action >= PL_N) continue;
        row[action] = item;
        widget_set_visible(item, show[action], 0);
        if (!show[action]) widget_move_resize(item, 0, 0, 375, geom(G_PITCH));
    }
    /* PAGE_TALL's the separators': every row shown but the list's last, a playlist's or ours */
    for (int i = count - 1, last = 1; i >= 0; --i) {
        widget_t *item = widget_get_child(view, i);
        if (!widget_get_prop_int(item, PL_ACT, 0) && !widget_get_prop_int(item, PL_ROW, 0))
            continue;
        int shown = widget_get_visible(item);
        widget_set_name(item, shown && !last ? PAGE_TALL : "");
        if (shown) last = 0;
    }
    if (row[PL_SELECT_ALL])
        widget_set_text_utf8(widget_get_child(widget_get_child(row[PL_SELECT_ALL], 0), 0),
                             B(G_ALLSELECT_FLAG, 0) ? tr("Deselect All") : tr("Select All"));
    for (int i = PL_EXPORT; marks && i <= PL_DELETE && row[i]; ++i) {
        tk_snprintf(words, sizeof words,
                    i == PL_EXPORT
                        ? marks == 1 ? tr("Export %d Playlist") : tr("Export %d Playlists")
                    : marks == 1 ? tr("Delete %d Playlist\xe2\x80\xa6")
                                 : tr("Delete %d Playlists\xe2\x80\xa6"),
                    marks);
        widget_set_text_utf8(widget_get_child(widget_get_child(row[i], 0), 0), words);
    }
    /* the bar reads the toolbar's first label, which stock writes with the last list opened */
    tk_snprintf(words, sizeof words, tr("%d Selected"), marks);
    if (nav && widget_count_children(nav))
        widget_set_text_utf8(widget_get_child(nav, 0), marks     ? words
                                                       : marking ? tr("Select Playlists")
                                                                 : tr("Playlists"));
    bar_title_sync(win);
    widget_t *none = widget_lookup(win, PL_NONE, 0);
    if (!none && !n) {
        none = text(win, 0, 124, 375, 32);
        widget_set_name(none, PL_NONE);
        widget_set_text_utf8(none, tr("No Playlists"));
        theme_font(none, ROLE_TITLE, FONT_ROW);
        widget_set_prop_int(none, "style:normal:text_color", (int)SPOT_GREY);
    }
    if (none) widget_set_visible(none, !n, 0);
    widget_set_prop_int(win, PL_MARKING, marking);
    if (!marking && marking == was) return;
    /* Stock showed its marks or the dots: the rows go to their places, the list to its new height.
     */
    for (int i = 1; i < count; ++i) {
        widget_t *item = widget_get_child(view, i);
        if (widget_get_prop_int(item, PL_ROW, 0)) pl_fit(widget_get_child(item, 0));
    }
    widget_layout(view);
    if (load_rows(&g_menu, view)) {
        int id = widget_get_prop_int(view, SEL, -1);
        /* select mode's rows: Select All, the playlists, its actions; the list's: New, Edit (with
         * playlists), the playlists, Import. Leaving, Select All goes to the first playlist, an
         * action to Edit (Import on an empty list). */
        if (marking != was)
            id = marking ? (n ? 1 : 0) : id <= 0 ? (n ? 2 : 0) : id <= n ? id + 1 : 1;
        prop(view, COUNT, g_menu.rows);
        prop(view, SEL, id);
        if (marking != was) reveal(&g_menu, id, 1);
    }
    widget_invalidate_force(win, (void *)0);
}
/* With nothing remembered (a first open, or a count changed) Classic's Playlists starts on its
 * first playlist, below New and Edit, as stock's and the iPod's lists of playlists alone do; an
 * empty list on New. */
int pl_first(menu_t *m, int cur) {
    for (int i = cur; i < m->n && widget_get_prop_int(P(m->at[cur], W_PARENT), PL_ACT, 0); ++i)
        if (widget_get_prop_int(P(m->at[i], W_PARENT), PL_ROW, 0)) return i;
    return cur;
}
/* Stock's row click opens More from x 286 outside select mode (0x4b4a18, 0x4b4af8): a picker has
 * no More, so a tap anywhere picks; in the list the dots' column at the edge (PL_MARK_X on) stays
 * More, and a tap left of it, the chevron's column (from x 317) too, opens the playlist. The band's
 * row draws its chevron and no dots, so it opens to the edge; its More is the hold's. A pick or an
 * open is a fresh click at x 0. */
static int pl_pick(void *ctx, event_t *event) {
    char click[0x30];
    widget_t *win = window_of(ctx);
    int lit = st.sel_accent && (ctx == st.sel_accent || P(ctx, W_PARENT) == st.sel_accent);
    int list = !widget_get_prop_int(win, PL_MODE, 0);
    /* select mode: stock marks the row, then the rows count the marks. Here, not in a handler of
     * its own: AWTK runs a widget's newest handler first, which counted before the mark. */
    if (list && g_navbar_status == 1) {
        int result = PLAYLIST_PICK(ctx, event);
        pl_rows(win);
        return result;
    }
    if (list && !lit && I(event, EVENT_X) >= PL_MARK_X) return PLAYLIST_PICK(ctx, event);
    return PLAYLIST_PICK(ctx, pointer_event_init(click, EVT_CLICK, ctx, 0, 0));
}
/* Return in select mode is Done, not the page; without Done's target it is stock's. */
static int pl_keyup(void *win, event_t *event) {
    if (I(event, EVENT_KEY) == KEY_RETURN && g_navbar_status == 1 && pl_find(win, PL_DONE)) {
        pl_click((void *)PL_DONE, event);
        return STOP;
    }
    return PLAYLIST_KEYUP(win, event);
}
/* Each playlist row's art (playlist_art.c): stock's 52 px image, its placeholder till the art's
 * file is made, then that file by name. The page whose rows hear of each one made: */
static widget_t *pl_art_page __attribute__((section(".scratch")));
/* A row's art image: stock's unnamed one, named once found by its placeholder. */
static widget_t *pl_art_image(widget_t *button) {
    widget_t *art = widget_lookup(button, PL_ART, 0);
    for (unsigned i = 0, n = widget_count_children(button); !art && i < n; ++i) {
        widget_t *c = widget_get_child(button, i);
        if (!tk_strcmp(widget_get_prop_str(c, "image", ""), "playlist_default"))
            widget_set_name(art = c, PL_ART);
    }
    return art;
}
/* The row's index in p_deque_playlist: stock names its button by it (our action rows and its
 * tile row by none, -1: AWTK gives an unnamed widget's name as NULL, not the default). */
static int pl_at(widget_t *button) {
    const char *name = widget_get_prop_str(button, "name", "");
    return name && *name >= '0' && *name <= '9' ? atoi(name) : -1;
}
/* The row's playlist */
static void *pl_record(widget_t *button) {
    void *lists = P(p_deque_playlist, 0);
    int at = pl_at(button);
    return lists && at >= 0 && at < (int)deque_size(lists) ? deque_at(lists, (unsigned)at) : 0;
}
/* A shown row's art, when its file is made; else its build is queued. The songs are read again
 * once, by the worker, at the list's first ask: none when no row shows art. */
static void pl_art_row(widget_t *button, int *asked) {
    char url[600];
    widget_t *art = pl_art_image(button);
    void *r = art && widget_get_visible(art) ? pl_record(button) : 0;
    if (!r) return;
    if (!*asked) playlist_art_refresh();
    *asked = 1;
    image_base_set_image(art, playlist_art(I(r, REC_DISC), P(r, REC_TITLE), 1, url, sizeof url)
                                  ? url
                                  : "playlist_default"); /* none, or not made yet: never the last */
}
/* One playlist's art made: its rows alone ask again, as an ask may queue a failed one anew. */
static void pl_art_ready(int cd_num) {
    widget_t *view = pl_art_page ? widget_lookup(pl_art_page, "scroll_view", 1) : 0;
    int asked = 1;
    for (unsigned i = 0, n = view ? widget_count_children(view) : 0; i < n; ++i) {
        widget_t *item = widget_get_child(view, i);
        void *r;
        widget_t *button = widget_count_children(item) ? widget_get_child(item, 0) : 0;
        if (button && pl_art_image(button) && (r = pl_record(button)) && I(r, REC_DISC) == cd_num)
            pl_art_row(button, &asked);
    }
}
/* 1 when a row asked, the songs' read asked for */
static int pl_arts(widget_t *win) {
    widget_t *view = widget_lookup(win, "scroll_view", 1);
    int asked = 0;
    pl_art_page = win;
    playlist_art_ready = pl_art_ready;
    for (unsigned i = 0, n = view ? widget_count_children(view) : 0; i < n; ++i) {
        widget_t *item = widget_get_child(view, i);
        if (widget_count_children(item)) pl_art_row(widget_get_child(item, 0), &asked);
    }
    return asked;
}

/* Library & Folders' Playlist View: Cover Flow: the page, opened unseen, gets the playlists' covers
 * over it on the next pass (coverflow_playlists), then shows under them for their Return
 * (library_pages.c's Artist View, cf_veil). The page pending them: */
static widget_t *pl_cf_win __attribute__((section(".scratch")));
static unsigned pl_cf_timer __attribute__((section(".scratch")));
static int pl_cf_open(const void *unused) {
    widget_t *win = pl_cf_win;
    pl_cf_timer = 0;
    pl_cf_win = 0;
    if (win == window_manager_get_top_window(window_manager()))
        coverflow_playlists(P(p_deque_playlist, 0));
    if (win) cf_veil(win, 0);
    return 0;
}
/* Cover Flow's Centre on playlist cd_num, under Minimal and Modern (and Classic's longer ones):
 * its row's open, a tap at x 0, on this page under the covers, its list opening over them. Stock's
 * click reads its one add mode global, which an Add to Playlist picker over the covers leaves at 1
 * or 2 (it would add to the playlist, not open it): this page's own goes back first, as
 * ringnav_playlist does. Stock finds the row by its place in the live list, in name order, read
 * again by any Playlists page since (the picker's too), and this page's rows are the list as it
 * was built: a playlist whose place is past them (one added since sorts in by name and pushes the
 * last ones past) has no row, and the covers close for the page, which builds its rows again as
 * it comes to the front. */
void playlist_open(widget_t *win, int cd_num) {
    widget_t *view = widget_lookup(win, "scroll_view", 1);
    int at = (int)playlist_index(P(p_deque_playlist, 0), cd_num);
    char click[0x30];
    I(PLAYLIST_ADD_MODE, 0) = widget_get_prop_int(win, PL_MODE, 0);
    for (unsigned i = 0, n = view ? widget_count_children(view) : 0; i < n; ++i) {
        widget_t *item = widget_get_child(view, i);
        widget_t *button = widget_count_children(item) ? widget_get_child(item, 0) : 0;
        if (button && pl_at(button) == at) {
            stock_dispatch_trampoline(button, pointer_event_init(click, EVT_CLICK, button, 0, 0));
            return;
        }
    }
    coverflow_playlists_close();
}

/* A playlist cover's hold: New Playlist (edit 0), Select Playlists… (1, Classic's: its select mode)
 * or Import Playlists (2) on this page, the covers closed over it: stock's own
 * button for it, clicked as Classic's rows click it (pl_click; PL_NEW, PL_EDIT, PL_IMPORT). */
void playlists_edit(int edit) {
    if (coverflow_playlists_close()) pl_click((void *)(long)(PL_NEW + edit), 0);
}

/* Stock leaves its mode set for a page gone in it (held Return, to Home); its art's builds stop. */
static int pl_gone(void *win, event_t *event) {
    if (win == pl_cf_win) {
        stop_timer(&pl_cf_timer);
        pl_cf_win = 0;
    }
    if (widget_get_prop_int(win, PL_MARKING, 0)) g_navbar_status = 0;
    if (win == pl_art_page) {
        playlist_art_stop();
        pl_art_page = 0;
    }
    return 0;
}
static void pl_dress(widget_t *win, int first) {
    widget_t *view = widget_lookup(win, "scroll_view", 1);
    int add = widget_get_prop_int(win, PL_MODE, 0);
    if (!view) return;
    /* the rows' click goes through pl_pick (qm's guarded picker keeps its own), its one handler:
     * ringnav_playlist dresses only after stock's rebuild, whose row button has PLAYLIST_PICK alone
     */
    if (win != st.qm_playlist) qm_playlist_bind(win, 0, pl_pick);
    for (unsigned i = 0, n = widget_count_children(view); i < n; ++i) {
        widget_t *item = widget_get_child(view, i);
        if (!i && !add) {
            widget_set_visible(item, 0, 0);
            continue;
        }
        pl_row(item);
    }
    /* New and Edit head the list, after the hidden tile row (a picker has none); Select All, select
     * mode's first row, sits with them, as the two modes never show both */
    if (add) {
        pl_action(view, tr("New Playlist\xe2\x80\xa6"), PL_NEW, 1, 0);
    } else {
        pl_action(view, tr("Select All"), PL_SELECT_ALL, 0, 1);
        pl_action(view, tr("New Playlist\xe2\x80\xa6"), PL_NEW, 1, 2);
        pl_action(view, tr("Select Playlists\xe2\x80\xa6"), PL_EDIT, 1, 3);
        pl_action(view, tr("Import Playlists"), PL_IMPORT, 0, -1);
        pl_action(view, tr("Export"), PL_EXPORT, 0, -1);
        pl_action(view, tr("Delete"), PL_DELETE, 0, -1);
        pl_action(view, tr("Done"), PL_DONE, 0, -1);
    }
    pl_rows(win);
    if (first && !add) { /* stock binds it with ctx win (0x4b6194) */
        widget_off_by_func(win, EVT_KEY_UP, (void *)PLAYLIST_KEYUP, win);
        widget_on(win, EVT_KEY_UP, pl_keyup, win);
        widget_on(win, EVT_DESTROY, pl_gone, win);
    }
}

/* After stock rebuilds its rows: the guarded Now Playing picker's rebind, Classic's rows, under
 * Row Art (Classic's alone) the rows' art, not the Add to Playlist picker's, a list as it was, and
 * Playlist View's covers. Stock's add mode is one global, left by any picker that closes, which it
 * reads as this page comes back: each page keeps the one it opened with. */
int ringnav_playlist(widget_t *win) {
    int mode = widget_get_prop_int(win, PL_MODE, -1), first = mode < 0;
    if (first)
        widget_set_prop_int(win, PL_MODE, I(PLAYLIST_ADD_MODE, 0));
    else
        I(PLAYLIST_ADD_MODE, 0) = mode;
    int result = stock_playlist_trampoline(win);
    if (win == st.qm_playlist) qm_playlist_bind(win, 0, qm_playlist_pick);
    void *lists = P(p_deque_playlist, 0);
    int list = !widget_get_prop_int(win, PL_MODE, 0), toolbar = geom_val(V_TOOLBAR), read = 0;
    /* Playlist View: Cover Flow, once, as the page opens (from Library, Home's list or its
     * shortcut): coming back to it shows the list; with no playlists the list, New Playlist its way
     * on. The covers are the playlists' art, so they build it in every theme, Row Art or not. */
    int covers = first && list && lists && deque_size(lists) && pod_value(POD_PL_CF);
    if (toolbar && !covers) return result; /* Minimal, Modern: stock's rows, no art built */
    if (toolbar) { /* the rows stay stock's; the covers' builds stop with the page */
        widget_on(win, EVT_DESTROY, pl_gone, win);
        pl_art_page = win, playlist_art_ready = 0;
    } else {
        pl_dress(win, first);
        if (list && (covers || geom(G_ART))) read = pl_arts(win);
    }
    if (!covers) return result;
    if (!read) playlist_art_refresh(); /* the covers' counts and art: the songs read, once */
    cf_veil(win, 1);
    pl_cf_win = win;
    rearm(&pl_cf_timer, pl_cf_open, 0);
    return result;
}
