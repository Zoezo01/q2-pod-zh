/* Card apps: programs that run from the card beside Q2 Pod, installed by Library's
 * App Store from their own GitHub releases (netupdate.c) or unzipped to the card by hand. Q2 Pod
 * knows none of them by name, except its own builds in
 * netupdate.c's special[]: each is a card folder .<id> or .q2/apps/<id> holding
 *   q2app    its manifest, key=value lines: name (its Streaming row's), search (the search box's
 *            hint), qr (1: its row turns it on and shows its QR code once it answers), scrobble
 *            (0: its songs stay out of the scrobble log, addon_scrobbles), stop (0: its page has no
 *            Stop row, and an error page's second row is Cancel) more (an op, then a space and
 *            a title: Now Playing's ⋯ opens its page there while its queue plays, addon_more),
 *            favdir (a card folder whose songs' hearts it is told of, addon_fav_path), hidden
 *            (1: no row, its page opened by id: addon_open_id, as AirPlay's is), row (where
 *            its row is: library, games, network or streaming; without it, Games for a game and
 *            Streaming for any other), wifi (0: it never uses the network, so Smart Wi-Fi keeps
 *            no radio on for it: addon_running, addon_offline; 1: it follows the Wi-Fi link,
 *            addon_wifi.c), wifiplay (1, on a wifi=1 app: Smart Wi-Fi keeps the radio on while
 *            music plays: addon_wifiplay), bt (1: it runs while Bluetooth is on, hidden or not:
 *            addon_wifi.c),
 *            root (1: it runs as root; without it, as APP_UID, app_user.c) and takeover (1: its
 *            row ends demo and S90play runs q2-<id> as root in its place, demo starting again when
 *            it exits: takeover), player (1: it reads what the Q2 plays and controls it,
 *            docs/internals.md#card-apps-1), lang (1: a language pack,
 *            docs/internals.md#languages), needs (the ids of the apps it needs,
 *            docs/internals.md#card-apps-1), secrets (1: it keeps the scrobbling logins,
 *            docs/internals.md#scrobbling), source (1: Now Playing's source while it plays,
 *            source.c), seek (1: that Now Playing scrubs), relocatable (1: it may run from
 *            .q2/apps/<id>, netupdate.c) and removes (a helper folder that the App Store's
 *            Remove deletes too, netupdate.c);
 *   run      its launcher, which copies the app to /tmp and runs it there in a restart loop, so
 *            the card is never kept busy, leaving the loop's pid in /tmp/q2-<id>;
 *   q2-<id>  the app;
 *   icon-40.png, icon.png
 *            its Streaming row's icon, 40 px (SET_ICON), drawn 1:1, else 52 px, scaled to fit;
 *            one over ART_MAX px either way counts as none; without them, the shared stream_app;
 *   pane.png Home's pane on the Shortcut row while the app is the Shortcut (coverflow_home.c
 * pane_app). Streaming lists those on the card (home.c ringnav_stream), but the ones whose row says
 * the Library (Library's Apps page, addon_apps), Games or network. A row starts its app and opens
 * addon_page, a list the app draws over Q2SPOT/1 (docs/librespot.md) on /tmp/q2-<id>.browse.sock:
 * each row's kind says what a press does (a local row plays a song or folder from the card,
 * library_lists.c's songs_open). Its status file /tmp/q2-<id>.state says whether to hold standby
 * off (hold=1: files moving, a phone using its page) and carries its web page's QR code, address
 * and PIN, which qr_open's page draws. A TERM to the loop's pid asks it to end. An app that plays
 * as well (q2-deezer's Stream mode) names a card folder of songs in /tmp/q2-<id>.play, which
 * stream_poll plays as it fills, or an .m3u of card paths, which it plays in order, waiting for
 * each, or its Q2URLS/1 queue of stream URLs, /tmp/q2-<id>.urls, which stock's Tidal player plays
 * (tidal.c app_urls_play), telling it in /tmp/q2-<id>.now which of them plays when the queue asks
 * (now_poll), and starting it again for a song it serves itself (addon_wake). It asks for Update
 * Library and its playlists' import in /tmp/q2-<id>.library (addon_library.c), the result in
 * .library.done. A list reply whose message is "pages" and that has a cursor is followed by its
 * next pages, appended to the same list (page_next), up to ADDON_PAGES.
 *
 * Go to Album and Go to Artist on a song in an app's folder open the app's own page for them when
 * its q2app says goto=1 (addon_goto), and every song an app queues plays with its file's tags
 * (tags.c card_tags).
 *
 * An app's /tmp/q2-<id>.sleep asks for a sleep timer: playback pauses at a time, or as the track
 * playing ends (sleep_read, sleep_check). Its /tmp/q2-<id>.eq reads or sets the EQ and DSP
 * (addon_eq.c), the answer in .eq.done. Its /tmp/q2-<id>.places puts places in songs on the card
 * in the resume ring, as if they had played there, so each starts there (places_read: a place
 * moved on another device). Each opening of its page is noted in /tmp/q2-<id>.open (page_opened).
 *
 * A card game (q2app game=1, then no run) is a row in Library's Games instead, unless its row
 * says where: it runs over the whole screen until it exits (game_start).
 * Where a row is and what its press does are apart (press): a game's row starts it from the
 * Library or Streaming too, and any other app's row in Games opens its page. One
 * with audio=1 as well owns the sound: the player is stopped and the headphone output readied
 * before it starts, it gets the output device (and a soft output's volume) as
 * its arguments, Play/Pause and the side buttons reach it, and the idle quit is its own.
 * A row of kind screen on an app's page runs the app's binary the same way, the row's uri and
 * context in its environment, and the page's level is asked again when it ends (screen_back).
 *
 * An app's first page may be sections (sec_take): one shows at a time, and a sideways swipe moves
 * to the next or the previous (swipe).
 *
 * Covers ("art" in the caps): a row's cover is a JPEG the app leaves at /tmp/q2-<id>.art/<key>.jpg,
 * key the row's URI, a tab and its context, hashed FNV-1a 32 (hash_bytes from FNV_SEED) and written
 * as 8 lowercase hex digits. A list with a cover for any of its rows is drawn as stock Tidal's
 * lists are (art_row): ART_ROW_H rows, the cover at the left, the title and subtitle beside it; a
 * row without one keeps the cover's room empty when a row of its uri has one (a song whose cover
 * is missing), else is a plain row's height, its text in the same column (art_tall). The app sizes
 * the covers: one over ART_MAX px either way counts as none. The protocol is unchanged, so an app
 * without covers, or firmware without "art", shows the plain rows.
 *
 * The card-app features this firmware has are words in /tmp/q2-addon.caps (ADDON_CAPS), written at
 * every Streaming scan. */
#include "card_paths.h"
#include "offsets.inc"
#include "peq.h"
#include "playback.h"
#include "stock.h"

#define ADDON_POLL_MS 500
#define ADDON_START_MS 10000 /* no socket this long after the start: it isn't running */
#define ADDON_LIVE_MS 2000   /* a level whose reply says "refresh" is asked again this often */
#define ADDON_WAIT_MS 15000  /* a request's deadline */
#define ADDON_DEPTH 6
#define ADDON_ROWS 50
#define PROGRESS_H 8            /* a progress row's bar: a flat strip under its text */
#define PROGRESS_GLOSS 17       /* ... or, under the scrubber's rows, all of their gloss */
#define PROGRESS_TRACK 0x3a3a3a /* its unfilled part, dim against the black row */
/* ponytail: replies a level appends (page_next), 500 rows, under ringnav's MAX_ENTRIES (512), which
 * walks every row per wheel event; 2,000 needs MAX_ENTRIES 2048 after measuring, or a table_client
 * page. */
#define ADDON_PAGES 10
#define REPLY_MAX (64 << 10) /* Q2SPOT/1's limits */
#define REQ_MAX (8 << 10)
#define AWAY_MS 3000     /* USB storage waits at most this long for an app to let the card go */
#define SLOW_MS 3000     /* a page loading or starting this long offers to stop the app */
#define BUSY_MS 400      /* an action unanswered this long shows Working… on its row */
#define RESTART_MS 20000 /* Retry's restart starts the app by then, its old loop gone or not */
#define QUIT_MS 20000    /* the App Store's worker waits at most this long for an app to end */
#define APP_ID 16        /* an id's bytes, its NUL included */
#define QR_PX 186        /* the code's white plate: 5 px modules up to a 33-module code */
#define QR_COL 214       /* the text beside it */
#define QR_LIGHT_PX 166  /* Classic's plate: 5 px modules up to 29, 4 up to 37 */
#define PLACES_MAX 4096  /* an app's .places read this far: some dozen songs' places */
#define CARD "/mnt/mmc"
#define CAPS_FILE "/tmp/q2-addon.caps"
#define SEEN_FILE "/tmp/q2-addon.seen" /* any app's: the user is using it (game_poll) */
/* This firmware's card-app features, space-separated; a feature adds its word. */
#define ADDON_CAPS                                                                                 \
    "playlist progress pages library goto sleep game audio sections art window urls sort field "   \
    "more fav now fieldtext wake audio2 dim gameview eq screen volume wifi network bar switch "    \
    "playkept playing takeover player input needs bt seen secrets places wifiplay wifihold "       \
    "source nowplaying "                                                                           \
    "covers cjkcustom coverat options playernow typing dsp"
#define ADDON_SECTIONS 8  /* sections an app's first page may have */
#define SWIPE_CLAIM_PX 24 /* a sideways move this far, twice as far as up or down, is a swipe's */
#define SWIPE_PX 60       /* and this far at the lift, more than up or down, changes section */
#define ART_ROW_H 78      /* a row with a cover: stock Tidal's list_view default_item_height */
#define ART_PX 64         /* its cover, square, centred in the row's height */
#define ART_MAX 128   /* the most a cover's or an icon's file may be, either way; larger is none */
#define COVER_MAX 160 /* and a picture in a level shown as covers (addon_cover_art) */
#define ART_KEEP 24   /* the rows' covers kept decoded around the list's scroll position */
#define ART_URIS 8    /* a cover list's uris with a cover told apart (art_tall); more: all tall */
#define ART_URL (APP_ID + 32) /* art_file's file:// URL, its NUL included */
#define BAR_ICON_W 40 /* the most an app's status bar icon may be: wider or higher is none */
#define BAR_ICON_H 20

/* An app found on the card, kept for the life of demo in its slot. present: on the card at the
 * last scan; relaunch: stopped for USB storage, to start again; restart: stopped by Retry (its
 * socket gone), to start again once its loop is gone. */
typedef struct {
    char id[APP_ID], name[32], tips[32], bin[56], run[96], pid[32], state[40], browse[48], icon[72];
    char more[48]; /* q2app's more: an op, a space and a title (addon_more) */
    int qr, game, audio, view, hidden, present, launched, hold, relaunch, restart;
    int nostop;   /* q2app's stop=0: no Stop row on its page */
    int nowifi;   /* q2app's wifi=0: it never uses the network */
    int row;      /* where its row is: a ROW_ */
    int wifi;     /* q2app's wifi=1: started with the Wi-Fi link, stopped once it is gone */
    int wifi_off; /* a wifi (or bt) app the user stopped (or that ended itself): not started again
                   * until Wi-Fi is back after being gone 10 s or more (or Bluetooth is turned on
                   * again: addon_follow_release) */
    unsigned polled, launch_at, restart_at, play; /* play: its .play as read last (play_read) */
    /* its status file's bar= (bar_read): the word as read last, and file:// of the icon it names
     * (bar.png for 1, bar-<word>.png else) if one fits BAR_ICON_W x BAR_ICON_H; else "" */
    char baricon[64], barword[12];
    int barw;     /* the icon's width, for its slot in the bar */
    int root;     /* q2app's root=1: it runs as root, not as APP_UID (app_user.c) */
    int takeover; /* q2app's takeover=1: it runs in demo's place (takeover) */
    int player;   /* q2app's player=1: the player's state and requests (addon_player.c) */
    int lang;     /* q2app's lang=1: a language pack, picked in System settings' Language row */
    char needs[NEEDS_MAX][APP_ID]; /* q2app's needs: the ids of the apps it needs (needs_ids) */
    int nneeds;
    int bt;      /* q2app's bt=1: started while Bluetooth is on, stopped when it goes off */
    int secrets; /* q2app's secrets=1: it keeps Q2 Pod's scrobbling logins (secrets.c) */
    /* q2app's wifiplay=1 on a wifi=1 app: Smart Wi-Fi keeps the radio on while music plays */
    int wifiplay;
    int wifi_hold; /* .state's wifi_hold=1: hold Smart Wi-Fi on while running */
    int source;    /* q2app's source=1: Now Playing's source when it plays (source.c) */
    int seek;      /* q2app's seek=1: its Now Playing scrubs, sending S and the ms (source.c) */
    int typing;    /* q2app's typing=1: keys for the open keyboard (typing.c) */
} app_t;
enum { ROW_STREAMING, ROW_GAMES, ROW_LIBRARY, ROW_NETWORK }; /* as addon_scan's rows[] names them */

static struct {
    app_t a[APPS_MAX];
    int n, cnt[4],
        rows[4][APPS_MAX];     /* by ROW_*: how many rows, and their slots on the card by name */
    int boots, boot[APPS_MAX]; /* the takeover apps' slots by name (addon_takeovers) */
} ap __attribute__((section(".scratch")));

/* Old shortcuts and playback files can still name an id the firmware has since reserved. */
int app_id_spelling(const char *s) {
    unsigned k = 0;
    for (; s[k]; ++k)
        if (k + 1 >= APP_ID ||
            !((s[k] >= 'a' && s[k] <= 'z') || (s[k] >= '0' && s[k] <= '9') || s[k] == '-'))
            return 0;
    return k > 0;
}
/* An id goes into shell commands: lowercase letters, digits and '-' only. None of the firmware's
 * own card folders is an app's: the lyrics save puts a streamed song's lyrics in .downpic under its
 * title, with no extension, so a file there called q2app, run or q2-downpic is a title's, not an
 * app's. */
int valid_id(const char *s) {
    static const char *const reserved[] = { CARD_RESERVED };
    if (!app_id_spelling(s)) return 0;
    for (unsigned i = 0; i < sizeof reserved / sizeof *reserved; ++i)
        if (!strcmp(s, reserved[i])) return 0;
    return 1;
}

/* raw's needs= into ids: comma-separated, spaces trimmed, a bad id skipped, NEEDS_MAX kept; how
 * many. */
int needs_ids(const char *raw, char ids[][APP_ID]) {
    char list[96];
    int n = 0;
    field(raw, "needs", list, sizeof list);
    for (char *p = list; *p && n < NEEDS_MAX;) {
        char *e = p;
        while (*e && *e != ',') ++e;
        char *next = *e ? e + 1 : e;
        *e = 0;
        while (*p == ' ') ++p;
        while (e > p && (e[-1] == ' ' || e[-1] == '\r')) *--e = 0;
        if (valid_id(p)) tk_snprintf(ids[n++], APP_ID, "%s", p);
        p = next;
    }
    return n;
}

#define PLAY_RAW 192 /* an app's .play as far as it is read */
/* An app's .play into raw, PLAY_RAW bytes: the bytes read, and *h their hash | 1 (0: none). */
static unsigned play_read(const char *id, char *raw, unsigned *h) {
    char path[48];
    tk_snprintf(path, sizeof path, "/tmp/q2-%s.play", id);
    unsigned got = state_read(path, raw, PLAY_RAW);
    *h = got ? hash_bytes(FNV_SEED, (const unsigned char *)raw, strlen(raw)) | 1 : 0;
    return got;
}

/* The slot of app id, if it has one. */
static app_t *found(const char *id) {
    for (int i = 0; i < ap.n; ++i)
        if (!strcmp(ap.a[i].id, id)) return &ap.a[i];
    return 0;
}

/* A slot's id survives an upgrade or a different card. Refresh its paths on each scan. */
static void app_paths(app_t *a, const char *dir) {
    tk_snprintf(a->bin, sizeof a->bin, "%s/q2-%s", dir, a->id);
    tk_snprintf(a->run, sizeof a->run, "Q2_APP_DIR=%s /bin/sh %s/run", dir, dir);
}

static app_t *slot(const char *id) {
    app_t *had = found(id);
    if (had) return had;
    if (ap.n == APPS_MAX) return 0;
    app_t *a = &ap.a[ap.n++];
    tk_snprintf(a->id, sizeof a->id, "%s", id);
    /* A .play /tmp kept from before demo started (a crash, a round trip to an app that took over)
     * is taken as seen, not played again: the slot is made before this demo can start its app, and
     * kept for demo's life, so a .play the app writes later is a new session (stream_poll).
     * ponytail: an app that outlived demo and writes a new .play before this first scan has it
     * taken as seen too; telling them apart needs the file's mtime against demo's start. */
    char raw[PLAY_RAW];
    play_read(id, raw, &a->play);
    char dir[APP_DIR_SIZE];
    card_app_dir(dir, id);
    app_paths(a, dir);
    tk_snprintf(a->pid, sizeof a->pid, "/tmp/q2-%s", id);
    tk_snprintf(a->state, sizeof a->state, "/tmp/q2-%s.state", id);
    tk_snprintf(a->browse, sizeof a->browse, "/tmp/q2-%s.browse.sock", id);
    return a;
}

/* The card's apps found again, their names read. A slot keeps its app (and its running state) from
 * scan to scan. */
static void slots_read(void) {
    char path[72];
    card_prepare();
    card_apps it = { 0 };
    for (int i = 0; i < ap.n; ++i) ap.a[i].present = 0;
    while (card_app_next(&it)) {
        app_t *a = slot(it.id);
        if (!a) continue;
        app_paths(a, it.dir);
        const char *raw = it.raw;
        field(raw, "name", a->name, sizeof a->name);
        if (!a->name[0]) tk_snprintf(a->name, sizeof a->name, "%s", a->id);
        field(raw, "search", a->tips, sizeof a->tips);
        if (!a->tips[0]) tk_snprintf(a->tips, sizeof a->tips, "%s", tr("Search"));
        a->qr = number(raw, "qr") == 1;
        a->game = number(raw, "game") == 1;
        unsigned long long sound = number(raw, "audio"); /* 2: the game's or the music's */
        a->audio = sound <= 2 ? (int)sound : 0;
        a->view = number(raw, "gameview") == 1;
        a->hidden = number(raw, "hidden") == 1;
        a->root = number(raw, "root") == 1;
        a->typing = a->root && number(raw, "typing") == 1;
        a->takeover = number(raw, "takeover") == 1;
        a->player = number(raw, "player") == 1;
        int source = number(raw, "source") == 1;
        if (a->source && !source) source_poll((int)(a - ap.a), a->id, 0);
        a->source = source;
        a->seek = number(raw, "seek") == 1;
        a->lang = number(raw, "lang") == 1;
        a->nneeds = needs_ids(raw, a->needs);
        a->bt = number(raw, "bt") == 1;
        a->secrets = number(raw, "secrets") == 1;
        /* its row where row says, else as firmware without the key lists it: Games for a game,
         * Streaming for any other */
        static const char *const rows[] = { "streaming", "games", "library", "network" };
        char row[12];
        field(raw, "row", row, sizeof row);
        unsigned r = strlen(row);
        if (r && row[r - 1] == '\r') row[r - 1] = 0; /* a Windows editor's line end */
        a->row = a->game ? ROW_GAMES : ROW_STREAMING;
        for (int i = 0; i < 4; ++i)
            if (!strcmp(row, rows[i])) a->row = i;
        char stop[4]; /* as text, as scrobble: number() is 0 for a missing key too */
        field(raw, "stop", stop, sizeof stop);
        a->nostop = !strcmp(stop, "0") || !strcmp(stop, "0\r");
        char wifi[4]; /* as text too: 0 never uses the network, 1 follows the link */
        field(raw, "wifi", wifi, sizeof wifi);
        a->nowifi = !strcmp(wifi, "0") || !strcmp(wifi, "0\r");
        a->wifi = !strcmp(wifi, "1") || !strcmp(wifi, "1\r");
        a->wifiplay = a->wifi && number(raw, "wifiplay") == 1;
        field(raw, "more", a->more, sizeof a->more);
        unsigned k = strlen(a->more);
        if (k && a->more[k - 1] == '\r') a->more[k - 1] = 0; /* a Windows editor's line end */
        a->present = !access(a->bin, 0);
        /* the row's size first (40 px, a Network row's 52), the other scaled to fit on Streaming
         * (row_layout.c set_child; a Network row draws it 1:1, so one over 52 px shows its middle),
         * else stream_app (one over ART_MAX px either way, or whose size can't be read, counts as
         * none: demo decodes it whole) */
        /* An icon-<theme>.png or icon-40-<theme>.png (theme()->name in lower case, a space a dash:
         * minimal, modern, classic, classic-modern) comes before the plain ones under that theme,
         * for an app drawn to match it; read at each scan, so a theme change shows at the next. The
         * last good one tried is taken. */
        static const char *const icons[2] = { "icon-40", "icon" };
        char look[16];
        unsigned n = 0;
        for (const char *c = theme()->name; c && *c && n < sizeof look - 1; ++c)
            look[n++] = (char)(*c >= 'A' && *c <= 'Z' ? *c + 32 : *c == ' ' ? '-' : *c);
        look[n] = 0;
        tk_snprintf(a->icon, sizeof a->icon, "stream_app");
        for (int t = 0; t < 2; ++t)
            for (int i = 1; i >= 0; --i) {
                int w = 0, h = 0;
                tk_snprintf(path, sizeof path, "%s/%s%s%s.png", it.dir,
                            icons[a->row == ROW_NETWORK ? 1 - i : i], t ? "-" : "", t ? look : "");
                if ((!t || n) && picture_size(path, &w, &h) && w && h && w <= ART_MAX &&
                    h <= ART_MAX)
                    tk_snprintf(a->icon, sizeof a->icon, "file://%s", path);
            }
    }
}

/* App i put into order's first k slots by name: an insertion, APPS_MAX at most. */
static void by_name(int *order, int k, int i) {
    for (; k && strcasecmp(ap.a[order[k - 1]].name, ap.a[i].name) > 0; --k) order[k] = order[k - 1];
    order[k] = i;
}

/* Streaming's page (home.c ringnav_stream): the slots read again; how many apps there are, by name
 * for addon_name. */
int addon_scan(void) {
    slots_read();
    memset(ap.cnt, 0, sizeof ap.cnt);
    for (int i = 0; i < ap.n; ++i) { /* by name */
        if (!ap.a[i].present || ap.a[i].hidden) continue;
        int row = ap.a[i].row;
        by_name(ap.rows[row], ap.cnt[row]++, i);
    }
    blob_io(CAPS_FILE, CAPS_FILE ".tmp", ADDON_CAPS "\n", sizeof(ADDON_CAPS "\n") - 1, 1);
    return ap.cnt[ROW_STREAMING];
}

/* The first present app with secrets=1 and root=1 (a uid 1000 app can't shadow it), for
 * scrobble.c's scrobble_start, on the UI thread: the slots as the last scan left them, so no card
 * read unless scan and none has run (an automatic upload before Home's first). */
int addon_secrets(char *id, char *name, int scan) {
    if (scan && !ap.n) slots_read();
    for (int i = 0; i < ap.n; ++i)
        if (ap.a[i].present && ap.a[i].secrets && ap.a[i].root) {
            tk_snprintf(id, APP_ID, "%s", ap.a[i].id);
            tk_snprintf(name, 32, "%s", ap.a[i].name);
            return 1;
        }
    return 0;
}

/* An app row's accessor: row k's app's field, 0 past the row's end (Streaming's, the Library's,
 * Network Services and Games rows). */
#define ROW_FIELD(fn, row, field)                                                                  \
    const char *fn(int k) { return k >= 0 && k < ap.cnt[row] ? ap.a[ap.rows[row][k]].field : 0; }
ROW_FIELD(addon_name, ROW_STREAMING, name)
ROW_FIELD(addon_id, ROW_STREAMING, id)
ROW_FIELD(addon_icon, ROW_STREAMING, icon)
/* Streaming's row k, as the last scan sorted them: its app's slot, which stays that app's, or -1
 * (home.c ringnav_stream gives it to the row). */
int addon_slot(int k) {
    return k >= 0 && k < ap.cnt[ROW_STREAMING] ? ap.rows[ROW_STREAMING][k] : -1;
}
/* Slot i's id while its app is on the card with a row, wherever the row is, else 0
 * (addon_library.c's requests: an app's row in the Library or Games asks as one on Streaming). */
const char *addon_slot_id(int i) {
    return i >= 0 && i < ap.n && ap.a[i].present && !ap.a[i].hidden ? ap.a[i].id : 0;
}
/* Library's Apps rows (addon_apps): how many, the card read again, then one's name. */
int addon_libs(void) { return addon_scan(), ap.cnt[ROW_LIBRARY]; }
ROW_FIELD(addon_lib_name, ROW_LIBRARY, name)
/* System → Network Services card rows (netservice.c ringnav_netservice, row=network): how many,
 * the card read again, then one's name and icon. */
int addon_network(void) { return addon_scan(), ap.cnt[ROW_NETWORK]; }
ROW_FIELD(addon_network_name, ROW_NETWORK, name)
ROW_FIELD(addon_network_icon, ROW_NETWORK, icon)

/* Power's Boot to (settings.c boot_row): how many takeover apps the card has, read again, by name
 * as the rows are, hidden ones too; then one's id and name, 0 past them. */
int addon_takeovers(void) {
    addon_scan();
    ap.boots = 0;
    for (int i = 0; i < ap.n; ++i) {
        if (!ap.a[i].present || !ap.a[i].takeover) continue;
        by_name(ap.boot, ap.boots++, i);
    }
    return ap.boots;
}
const char *addon_takeover_id(int k) { return k >= 0 && k < ap.boots ? ap.a[ap.boot[k]].id : 0; }
const char *addon_takeover_name(int k) {
    return k >= 0 && k < ap.boots ? ap.a[ap.boot[k]].name : 0;
}

/* Whether an image's name is a card app's Streaming icon, icon.png or icon-40.png in its folder
 * (theme_images.c ringnav_image_add: Minimal greys it as Streaming's own icons, and leaves an
 * icon-<theme>.png its colours). */
int addon_is_icon(const char *name) {
    return name && tk_str_start_with(name, "file://" CARD "/.") &&
           (tk_str_end_with(name, "/icon.png") || tk_str_end_with(name, "/icon-40.png"));
}

/* Whether an image's name is a card app's status bar icon, a bar*.png in its folder.
 * Light Mode gives it the same ink as the bar's own glyphs (theme_images.c ringnav_image_add). */
int addon_is_bar_icon(const char *name) {
    const char *f = name ? strrchr(name, '/') : (void *)0;
    return f && tk_str_start_with(name, "file://" CARD "/.") && tk_str_start_with(f, "/bar") &&
           tk_str_end_with(f, ".png");
}

/* The id starts after the installation root, in either card layout. */
static const char *card_id_start(const char *path) {
    if (!path || !tk_str_start_with(path, CARD "/.")) return 0;
    if (!strncmp(path, SD_APPS "/", sizeof SD_APPS)) return path + sizeof SD_APPS;
    return path + sizeof CARD "/." - 1;
}

/* app_paths sets Q2_APP_DIR on the launcher. A different app's directory rules out this pid.
 * ponytail: a launcher can clear the variable, or it can fall beyond the first 4 KiB. With no
 * complete, recognised entry the owner check still lets older launchers stop as before. */
static int other_app(int p, const char *id) {
    char path[32], buf[4096];
    snprintf(path, sizeof path, "/proc/%d/environ", p);
    void *f = fopen(path, "rb");
    if (!f) return 0;
    unsigned n = fread(buf, 1, sizeof buf, f);
    fclose(f);
    for (unsigned start = 0, i = 0; i < n; ++i) {
        if (buf[i]) continue;
        const char *s = buf + start;
        start = i + 1;
        if (strncmp(s, "Q2_APP_DIR=", sizeof "Q2_APP_DIR=" - 1)) continue;
        const char *app = card_id_start(s + sizeof "Q2_APP_DIR=" - 1);
        if (app && valid_id(app) && strcmp(app, id)) return 1;
    }
    return 0;
}

/* Only a regular pid file owned by root with a single name can stop a root=1 app.
 * For all other files, including links, check the process owner. */
static int may_stop(const char *file, int p) {
    unsigned st[36] = { 0 }; /* o32 struct stat: mode, link count and uid are words 5 to 7 */
    char proc[24];
    if (!__lxstat(3, file, st) && (st[5] & 0170000) == 0100000 && st[6] == 1 && !st[7]) return 1;
    snprintf(proc, sizeof proc, "/proc/%d", p);
    if (__xstat(3, proc, st) || st[7] != APP_UID) return 0;
    return !other_app(p, file + sizeof "/tmp/q2-" - 1);
}

/* A pid file whose loop is gone (crashed, or killed) is removed, so no wait spends its limit on it.
 * The file is the app's (a non-root user's): only its one decimal pid above 1 reaches kill
 * (pid_of), as an int, never the file's words (-9 -1, 1, 0 would signal everything), and only if
 * may_stop; else it is removed. ponytail: a reused pid without a different app's marker, or one
 * reused between the check and the signal, can still stop the wrong process. */
static void stop_cmd(const char *pid, char *cmd, unsigned n) {
    int p = pid_of(pid);
    if (p && may_stop(pid, p))
        snprintf(cmd, n, "kill %d 2>/dev/null || rm -f %s", p, pid);
    else
        snprintf(cmd, n, "rm -f %s", pid);
}

static void launch_one(app_t *a) {
    const char *busy = shelf_busy();
    if (busy && !strcmp(busy + 1, a->id)) return; /* the App Store is replacing its files */
    a->launched = 1;
    a->launch_at = time_now_ms();
    if (a->root) /* exits at once when the app runs already */
        system(a->run);
    else
        app_system(a->run);
}

/* No pid file, and not started in the last ADDON_START_MS (its pid file is not written yet): not
 * running, as addon_wake and launch take it. */
static int idle(const app_t *a) {
    return access(a->pid, 0) && (!a->launched || time_now_ms() - a->launch_at >= ADDON_START_MS);
}

/* The apps a's q2app needs start first, those on the card and not running (one level: a needed
 * app's own needs are not followed), then a. */
static void launch(app_t *a) {
    const char *busy = shelf_busy();
    if (busy && !strcmp(busy + 1, a->id)) return; /* being replaced: neither it nor what it needs */
    for (int i = 0; i < a->nneeds; ++i) {
        if (!strcmp(a->needs[i], a->id)) continue;
        app_t *n = found(a->needs[i]);
        /* one marked to start again (USB storage's relaunch, Retry's restart) is its own
         * poll_one's: started here as well, it would start twice before its pid file is there.
         * ponytail: a wifi=1 one started with Wi-Fi down runs until its next stop event */
        if (n && !n->relaunch && !n->restart && !access(n->bin, 0) && idle(n)) launch_one(n);
    }
    launch_one(a);
}

/* Whether an app that was started and still runs (its pid file) lists id in its needs: one that
 * came after it (the App Store's chained install) is for addon_wake to start. */
int addon_needed(const char *id) {
    for (int i = 0; i < ap.n; ++i) {
        const app_t *a = &ap.a[i];
        if (!a->nneeds || !a->launched || access(a->pid, 0) || !strcmp(a->id, id)) continue;
        for (int k = 0; k < a->nneeds; ++k)
            if (!strcmp(a->needs[k], id)) return 1;
    }
    return 0;
}

/* On the card and not running: its page starts it (page_at), and once more when it ended itself
 * under the page (revive). */
static int startable(const app_t *a) {
    return !access(a->bin, 0) && (!a->launched || access(a->pid, 0));
}

/* A song of an app's URL queue served by the app itself is about to play (tidal.c app_track, on
 * the thread that starts the player, nearly always the UI's): an app that isn't running (its
 * loop's pid file gone: it ended idle, or was stopped) starts as its page starts it (page_at).
 * Whether it started in the last ADDON_START_MS, so the player waits for it (addon_answers).
 * A pid file a dead loop left reads as running: nothing starts, and the song fails as before.
 * ponytail: page_at launches whenever the pid file is missing, without the ADDON_START_MS here, so
 * the page opened while a wake's start is under way (its loop's pid file not written yet) launches
 * it again, and so can a jack or Bluetooth restart's wake (player_save_start's thread) beside the
 * UI thread's page_at (launched isn't set under a lock): two launcher loops, the second takes the
 * browse socket, the first keeps the relay port, and the pid file names only one. page_at taking
 * the same window, or a lock in the app's run, would close both. */
int addon_wake(const char *id) {
    app_t *a = found(id);
    if (!a) return 0;
    /* a Retry's restart or USB storage's relaunch pending: poll_one starts it, the song waits */
    int pending = (a->restart || a->relaunch) && !access(a->bin, 0);
    if (!pending && idle(a) && !access(a->bin, 0)) launch(a);
    return pending || (a->launched && time_now_ms() - a->launch_at < ADDON_START_MS);
}

/* Whether app id's socket takes a connection (nothing sent; the app answers it as a bad request):
 * it is up. spot_exchange's non-blocking connect, so a full listen queue reads as not yet. On
 * tidal.c's start thread. */
int addon_answers(const char *id) {
    char path[48], none = 0;
    unsigned n = 0;
    volatile int cancel = 0;
    tk_snprintf(path, sizeof path, "/tmp/q2-%s.browse.sock", id);
    return spot_exchange(path, 0, 0, &none, 0, &n, &cancel) != SPOT_NOSOCK;
}

/* Stream mode (q2-deezer's stream.go): an app's /tmp/q2-<id>.play holds "<seq> <folder>", a hidden
 * card folder it fills with a list's songs, named in play order ("01 - Title [id].flac"), as they
 * download. A new one is played from its first song once one is there (the folder's songs in name
 * order, as a local row's album is: songs_open), Now Playing opening as for a press. While the
 * queue is still that folder's, songs that come later (named after the last one queued) join its
 * end, as Add to Queue adds them (playback_queue_insert); the path of the one playing is left in
 * /tmp/q2-<id>.playing, so the app fetches only a few ahead and deletes the ones long played. Or
 * .play names an .m3u on the card (q2-subsonic's queue), one card path a line: its songs are queued
 * in its order, each waited for until it is there (m3u_songs). */
#define M3U_MAX (256 << 10) /* a playlist file read this far: about 2,000 card paths */
#define M3U_BATCH 32        /* folders listed a poll at most, so a long list doesn't stall the UI */
static struct {
    app_t *app;        /* whose .play it is */
    char dir[160];     /* its folder */
    char last[192];    /* the name of the last of its songs queued */
    char playing[512]; /* the .playing path written last */
    int state;       /* S_WAIT for its first song, S_PLAY its queue playing, S_DONE another queue */
    unsigned timer;  /* the first song's start, on a timer (a window opens) */
    long seen;       /* the folder's mtime at the last scan that came well after it */
    int m3u;         /* sm.dir is a playlist file */
    int urls;        /* sm.dir is the app's URL queue (tidal.c app_urls_play) */
    int stations;    /* sm.dir is a source app's station list (station.c stations_play) */
    int next;        /* its entries passed so far */
    int more;        /* a batch filled, so the next poll goes on */
    char first[512]; /* the session's first song */
    char want[512];  /* the entry waited for */
    unsigned loads;  /* playback_loads at its start, then once its queue was loaded */
    char seq[24];    /* its .play's seq, as far as the first space (now_start) */
} sm __attribute__((section(".scratch")));
enum { S_WAIT, S_PLAY, S_DONE };
/* The app whose .play started the queue playing, and playback_loads after that queue's load: the
 * queue is still the app's while no other has loaded since (addon_more). */
static struct {
    app_t *app;
    unsigned loads;
} qa;

/* Whether path changed since the last look that came well after its change.
 * ponytail: only once it changes (o32 stat, st_mtime word 16), not a scan every poll; a scan in the
 * second of a change is not trusted, as a file could land later in that second. */
static int changed(const char *path) {
    unsigned st[36];
    if (__xstat(3, path, st)) return 0;
    if ((long)st[16] == sm.seen) return 0;
    if ((long)st[16] < time((void *)0) - 1) sm.seen = (long)st[16];
    return 1;
}

/* A file in dir named after last ("": any), not a hidden one or a download's .part or .tmp; whether
 * it is a song, stock's listing says (app_album_songs). */
static int stream_newer(const char *dir, const char *last) {
    if (!changed(dir)) return 0;
    void *d = opendir(dir);
    int found = 0;
    for (struct dirent *e; d && !found && (e = readdir(d));) {
        const char *n = e->d_name, *dot = strrchr(n, '.');
        found = n[0] != '.' && !(dot && (!strcasecmp(dot, ".part") || !strcasecmp(dot, ".tmp"))) &&
                strcmp(n, last) > 0;
    }
    if (d) closedir(d);
    return found;
}

/* Whether path has a ".." segment: all of it, or one between slashes or at either end. A name with
 * an ellipsis ("Hello... (Live).flac") has none. */
static int dotdot(const char *path) {
    for (const char *s = path;; ++s) {
        if (s[0] == '.' && s[1] == '.' && (!s[2] || s[2] == '/')) return 1;
        if (!(s = strstr(s, "/"))) return 0;
    }
}
/* A path an app or its server names: on the card, with no ".." segment. */
int card_path(const char *path) { return tk_str_start_with(path, CARD "/") && !dotdot(path); }

/* The playlist's songs from entry sm.next on, in its order, a deque the caller destroys: up to the
 * first one not there yet (sm.want), its folders' listings M3U_BATCH at most (each song's folder
 * is listed unless the song before it was in the same one). An entry off the card, or there but
 * not a song in its folder's listing, is passed over, as is one too long to be a path here; one
 * missing from a listing taken for an earlier entry may have landed since, so the next poll lists
 * its folder again before it is passed over. Entries are counted, so the app may rewrite the lines
 * from sm.next on (the one waited for, say). A file longer than M3U_MAX is read that far, its cut
 * last line dropped, so it is never waited for.
 * ponytail: the file is read whole each time it changes or a waited song lands; fine to M3U_MAX. */
static void *m3u_songs(void) {
    void *out = _create_deque("stSongInfo"), *songs = 0;
    /* state_read's leading newline and nul, and a byte past M3U_MAX that says the file goes on */
    char *raw = calloc(1, M3U_MAX + 3), dir[sizeof sm.want] = "", *line, *end;
    deque_init(out);
    if (raw && state_read(sm.dir, raw, M3U_MAX + 3) > M3U_MAX) strrchr(raw, '\n')[1] = 0;
    sm.want[0] = 0, sm.more = 0; /* at its end, unless a missing song or a full batch stops it */
    int entry = 0, lists = 0;
    for (line = raw ? raw + 1 : 0; line && *line; line = end) {
        end = line_end(line);
        if (tk_str_start_with(line, "\xEF\xBB\xBF")) line += 3; /* a BOM */
        unsigned k = strlen(line);
        if (!k || line[0] == '#' || entry++ < sm.next) continue;
        if (!card_path(line) || k >= sizeof sm.want) {
            ++sm.next;
            continue;
        }
        if (access(line, 0)) {
            tk_snprintf(sm.want, sizeof sm.want, "%s", line);
            break;
        }
        char *slash = strrchr(line, '/');
        *slash = 0;
        int fresh = !songs || strcmp(line, dir); /* its folder listed after its access() */
        if (fresh) {
            if (lists++ == M3U_BATCH) { /* this entry first on the next poll */
                sm.more = 1;
                break;
            }
            if (songs) deque_destroy(songs);
            tk_snprintf(dir, sizeof dir, "%s", line);
            songs = app_album_songs(dir);
        }
        *slash = '/';
        int found = 0;
        for (unsigned i = 0, n = deque_size(songs); !found && i < n; ++i) {
            void *r = deque_at(songs, i);
            const char *p = P(r, REC_PATH);
            if ((found = p && !strcmp(p, line))) _deque_push_back(out, r);
        }
        if (!found && !fresh) { /* landed since the listing an earlier entry took: listed again */
            sm.more = 1;
            break;
        }
        ++sm.next;
    }
    free(raw);
    if (songs) deque_destroy(songs);
    return out;
}

/* m3u mode's wake: a batch to go on with, the file rewritten, or the song waited for there. */
static int m3u_ready(void) {
    return sm.more || changed(sm.dir) || (sm.want[0] && !access(sm.want, 0));
}

/* A scan running, or its window still open: the user's own Update Library page
 * (updatemusic_page), whose OK starts one, or its dialog (updatemusic_dialog), which a library
 * request opens without the page and which stays up after the scan is done. */
static int scanning(void) {
    return library_scanning() || navigator_window_is_exist("updatemusic_page") ||
           navigator_window_is_exist("updatemusic_dialog");
}

static int stream_start(const void *unused) {
    sm.timer = 0;
    if (sm.m3u && playback_loads != sm.loads) sm.state = S_DONE; /* the user played a queue since */
    if (sm.state != S_WAIT) return 0;
    if (scanning()) { /* no listing during a scan, no play over its dialog: looked at again after */
        sm.seen = 0;
        return 0;
    }
    void *songs = sm.m3u ? m3u_songs() : app_album_songs(sm.dir);
    unsigned n = deque_size(songs);
    if (n) {
        if (sm.m3u)
            tk_snprintf(sm.first, sizeof sm.first, "%s",
                        (const char *)P(deque_at(songs, 0), REC_PATH));
        else
            tk_snprintf(sm.last, sizeof sm.last, "%s",
                        (const char *)P(deque_at(songs, n - 1), REC_NAME));
        sm.state = S_PLAY;
        press_natural = 1;             /* the app's .play, from its poll: nobody here pressed */
        play_folder(songs, 0, 0xf001); /* playing_page copies the queue at once */
        press_natural = 0;
        sm.loads = playback_loads; /* its load, which play_folder has done (playback_groups) */
        qa.app = sm.app, qa.loads = playback_loads;
    }
    deque_destroy(songs);
    return 0;
}

/* Now playing ("now" in the caps; docs/librespot.md): while the queue playing is a card app's
 * latest URL queue and its header said now=1 (tidal.c app_urls_at), /tmp/q2-<id>.now says which
 * of its songs plays and how: "<seq>\t<n>\t<playing|paused|stopped>\t<sec>\t<length>\n", seq its
 * .play's, n the song's place among the songs kept (as start= counts it). Written whole (blob_io,
 * tmpfs: cheap here on the UI thread) only when it changes: another song or state at once, the
 * position at once while paused or after a seek back, else once it moved NOW_STEP_S on. Never
 * the URL, which carries the app's token. Kept whether the app runs or not, so it reads the file
 * when it next does. Marked stopped, once, when another queue or player takes over, the player
 * stays stopped NOW_STOP_MS (not between tracks), another URL queue starts (any app's), or the apps
 * are stopped (addon_stop: a takeover, Stop Streaming Services); then nothing until the queue plays
 * again. A restarted demo marks its last run's stopped (now_sweep). Nothing is written for a queue
 * before it first plays. */
#define NOW_STEP_S 5
#define NOW_STOP_MS 3000
static struct {
    int owner;                /* the slot + 1 of the app whose URL queue started last; 0 none */
    char seq[24];             /* that queue's seq */
    int live;                 /* the file says playing or paused */
    int n, state, sec, total; /* as written last: state mclGetPlayStatus's, 1 stopped */
    unsigned stopped, polled; /* time_now_ms() the player was seen stopped since (0 not); paced */
    int swept;                /* now_sweep has run: this demo's .now files are its own */
} nw __attribute__((section(".scratch")));

/* 0 when /tmp had no room: nothing is noted as written, so a later pass writes it. */
static int now_write(int state, int sec, int total) {
    static const char *const names[] = { "stopped", "playing", "paused" }; /* status 1, 2, 3 */
    char path[48], line[96];
    int k = tk_snprintf(line, sizeof line, "%s\t%d\t%s\t%d\t%d\n", nw.seq, nw.n, names[state - 1],
                        sec, total);
    tk_snprintf(path, sizeof path, "/tmp/q2-%s.now", ap.a[nw.owner - 1].id);
    if (!blob_io(path, "/tmp/q2-now.tmp", line, (unsigned)k, 1)) return 0;
    nw.state = state, nw.sec = sec, nw.total = total, nw.live = state != 1;
    return 1;
}

/* a's URL queue started: the queue before it, if its file says it plays, stopped */
static void now_start(app_t *a) {
    if (nw.live) now_write(1, nw.sec, nw.total);
    nw.owner = (int)(a - ap.a) + 1, nw.n = -1, nw.stopped = nw.live = 0;
    tk_snprintf(nw.seq, sizeof nw.seq, "%s", sm.seq);
}

/* demo started again with /tmp kept (a crash, the watchdog): a .now its last run left saying
 * playing or paused says stopped, at its last place, so an app never sees a play that never ends.
 * Once, at the first poll; the third field is the state. */
static void now_sweep(void) {
    nw.swept = 1;
    void *d = opendir("/tmp");
    for (struct dirent *e; d && (e = readdir(d));) {
        unsigned k = strlen(e->d_name);
        char id[APP_ID], path[48], raw[128], line[128];
        if (k < 8 || k - 7 >= APP_ID || !tk_str_start_with(e->d_name, "q2-") ||
            strcmp(e->d_name + k - 4, ".now"))
            continue;
        tk_snprintf(id, k - 6, "%s", e->d_name + 3); /* q2-<id>.now */
        if (!app_id_spelling(id)) continue;
        tk_snprintf(path, sizeof path, "/tmp/%s", e->d_name);
        state_read(path, raw, sizeof raw); /* raw[0] is its newline */
        char *t = strstr(raw + 1, "\t"), *st = t ? strstr(t + 1, "\t") : 0;
        if (!st) continue;
        const char *rest = tk_str_start_with(st + 1, "playing\t")  ? st + 8
                           : tk_str_start_with(st + 1, "paused\t") ? st + 7
                                                                   : 0;
        if (!rest) continue;
        int n = tk_snprintf(line, sizeof line, "%.*sstopped%s", (int)(st - raw), raw + 1, rest);
        if (n > 0 && n < (int)sizeof line) blob_io(path, "/tmp/q2-now.tmp", line, (unsigned)n, 1);
    }
    if (d) closedir(d);
}

/* addon_poll's, every ADDON_POLL_MS: what plays, as sleep_check reads it */
static void now_poll(void) {
    unsigned ms = time_now_ms();
    if (!nw.owner || ms - nw.polled < ADDON_POLL_MS) return;
    nw.polled = ms;
    int n = media_owner() == OWNER_LOCAL ? app_urls_at() : -1,
        status = n < 0 ? 1 : mclGetPlayStatus();
    if (n < 0) { /* another queue or player */
        nw.stopped = 0;
        if (nw.live) now_write(1, nw.sec, nw.total);
        return;
    }
    if (status == 1) { /* stopped, or between tracks for a moment */
        if (!nw.stopped) nw.stopped = ms | 1;
        if (nw.live && (int)(ms - nw.stopped) >= NOW_STOP_MS) now_write(1, nw.sec, nw.total);
        return;
    }
    nw.stopped = 0;
    int sec = -1, total = 0;
    player_playtime_and_length(&sec, &total);
    if ((status != 2 && status != 3) || sec < 0) return; /* between tracks: a later pass decides */
    if (!nw.live || n != nw.n || status != nw.state || total != nw.total ||
        (sec != nw.sec && (status == 3 || sec < nw.sec || sec >= nw.sec + NOW_STEP_S))) {
        int was = nw.n;
        nw.n = n;
        if (!now_write(status, sec, total)) nw.n = was;
    }
}

/* A URL queue's start, on a timer as stream_start's (a window opens); then the session is done:
 * the queue is stock's, and the app hears back only through its .now (now_start). */
static int urls_start(const void *unused) {
    sm.timer = 0;
    if (playback_loads != sm.loads) sm.state = S_DONE; /* the user played a queue since */
    if (sm.state != S_WAIT || scanning()) return 0;    /* looked at again after the scan */
    if (sm.stations) { /* URL mode: station.c's player, no queue of stock's, nothing for qa or .now
                        */
        if (stations_play(sm.dir, sm.app->id, sm.app->name))
            source_open((int)(sm.app - ap.a), sm.app->name);
        sm.state = S_DONE;
        return 0;
    }
    press_natural = 1;
    if (app_urls_play(sm.dir)) {
        qa.app = sm.app, qa.loads = playback_loads;
        now_start(sm.app);
    }
    press_natural = 0;
    sm.state = S_DONE;
    return 0;
}

/* Whether the queue playing is the session's: its first song in its folder; or a playlist's first
 * song, and no queue loaded since its own (a Library play of the same album is the user's). */
static void *stream_queue(void) {
    void *q = P(mcl_pdeqplaylist, 0);
    const char *p = q && deque_size(q) ? P(deque_at(q, 0), REC_PATH) : 0;
    return p && (sm.m3u ? playback_loads == sm.loads && !strcmp(p, sm.first)
                        : tk_str_start_with(p, sm.dir) && p[strlen(sm.dir)] == '/')
               ? q
               : 0;
}

static void stream_poll(app_t *a) {
    char path[48], raw[PLAY_RAW];
    unsigned h, got = play_read(a->id, raw, &h);
    if (!got) return;
    /* a new session: this app's .play changed. Another app's, left in /tmp while it runs, never
     * takes the queue back. */
    if (h != a->play) {
        char *dir = strstr(raw, " ");
        a->play = h, sm.app = a;
        for (char *c = dir; c && *c; ++c)
            if (*c == '\n' || *c == '\r') *c = 0;
        tk_snprintf(sm.dir, sizeof sm.dir, "%s", dir ? dir + 1 : "");
        unsigned s = 0; /* raw[0] is state_read's newline; a seq is cut at 23 bytes or a control */
        for (; s + 1 < sizeof sm.seq && (unsigned char)raw[1 + s] > ' '; ++s)
            sm.seq[s] = raw[1 + s];
        sm.seq[s] = 0;
        sm.last[0] = sm.playing[0] = 0;
        sm.seen = 0;
        unsigned k = strlen(sm.dir);
        sm.m3u = k > 4 && !strcasecmp(sm.dir + k - 4, ".m3u");
        char own[40];
        tk_snprintf(own, sizeof own, "/tmp/q2-%s.urls", a->id);
        sm.urls = !strcmp(sm.dir, own); /* the app's own alone, in /tmp */
        tk_snprintf(own, sizeof own, "/tmp/q2-%s.stations", a->id);
        sm.stations = a->source && !strcmp(sm.dir, own); /* a source app's own alone */
        sm.next = sm.more = 0, sm.first[0] = sm.want[0] = 0;
        sm.loads = playback_loads;
        /* a playlist on the card, or a hidden folder of it, as the app's own are, its URL queue or
         * its station list; whole in raw and in sm.dir, as a cut path names another */
        sm.state = got < sizeof raw - 2 && dir && !dir[1 + k] && !dotdot(sm.dir) &&
                           (sm.urls || sm.stations ||
                            tk_str_start_with(sm.dir, sm.m3u ? CARD "/" : CARD "/."))
                       ? S_WAIT
                       : S_DONE;
        stop_timer(&sm.timer);
    }
    if (sm.app != a) return;
    /* A song's folder listing (toolsLoadDirectory) refills tools_pdeq_directory, which a library
     * scan's thread fills too: none while one runs, the scan dialog's own loop included; and
     * play_folder would open Now Playing over the dialog, so nothing until it closes. */
    int scan = scanning();
    if (sm.state == S_WAIT && (sm.urls || sm.stations)) { /* whole at once: stock's Tidal player,
                                                           * or station.c's */
        if (playback_loads != sm.loads)
            sm.state = S_DONE; /* the user played a queue before it started */
        else if (!sm.timer && !scan && !addon_game_audio()) /* not under a card game's sound */
            sm.timer = timer_add(urls_start, 0, 0);
        return;
    }
    if (sm.state == S_WAIT) {
        if (sm.m3u && playback_loads != sm.loads)
            sm.state = S_DONE; /* the user played a queue before its first song came */
        else if (!sm.timer && !scan && !addon_game_audio() && /* the game's sound: the song waits */
                 (sm.m3u ? m3u_ready() : stream_newer(sm.dir, "")))
            sm.timer = timer_add(stream_start, 0, 0);
        return;
    }
    void *q = sm.state == S_PLAY ? stream_queue() : 0;
    if (!q) {
        sm.state = S_DONE; /* something else plays now: the session is left */
        return;
    }
    if (!scan && sm.m3u) {
        if (m3u_ready()) {
            void *add = m3u_songs();
            if (deque_size(add)) playback_queue_insert(q, add, 0);
            deque_destroy(add);
        }
    } else if (!scan && stream_newer(sm.dir, sm.last)) {
        void *songs = app_album_songs(sm.dir), *add = song_list();
        for (unsigned i = 0, n = deque_size(songs); i < n; ++i) {
            void *r = deque_at(songs, i);
            if (strcmp(P(r, REC_NAME), sm.last) > 0) _deque_push_back(add, r);
        }
        if (deque_size(add)) {
            void *r = deque_at(add, deque_size(add) - 1);
            tk_snprintf(sm.last, sizeof sm.last, "%s", (const char *)P(r, REC_NAME));
            playback_queue_insert(q, add, 0);
        }
        deque_destroy(add);
        deque_destroy(songs);
    }
    unsigned pos = (unsigned)I(MCL_POS, 0);
    const char *now = pos < deque_size(q) ? P(deque_at(q, pos), REC_PATH) : 0;
    /* a path sm.playing can't hold is no use to the app cut, and tk_snprintf's count would pass
     * line's end */
    if (now && strlen(now) < sizeof sm.playing && strcmp(now, sm.playing)) {
        char line[sizeof sm.playing + 1];
        int n = tk_snprintf(line, sizeof line, "%s\n", now);
        tk_snprintf(sm.playing, sizeof sm.playing, "%s", now);
        tk_snprintf(path, sizeof path, "/tmp/q2-%s.playing", a->id);
        blob_io(path, "/tmp/q2-stream.tmp", line, (unsigned)n, 1);
    }
}

/* Sleep timers (q2-podcasts' Sleep Timer): an app's /tmp/q2-<id>.sleep holds "until <time>"
 * (seconds since the epoch, at most SLEEP_MAX_S away) or "end" (the track playing now ends). Q2 Pod
 * keeps the timer itself, so it pauses whatever plays (media_set_playing) once the app has stopped
 * too. A time is kept as the time left on the boot clock (boot_s), which counts Standby and doesn't
 * move when Wi-Fi sets the clock; one the Q2 slept through by more than SLEEP_LATE_S is let go.
 * "end" pauses when the track ends by itself (playback.c auto_nexts) or leaves its last SLEEP_END_S
 * seconds for the next one, which then waits at its start, or starts over (repeat one); another
 * track picked, or a seek back, waits for that one's end instead (stock refills the same queue, so
 * a new queue looks the same), and playback stopped for SLEEP_STOP_MS (not between tracks) or
 * another player lets it go. Done or let go, the file is removed: the app's sign that no timer
 * runs. The app removes it to cancel. One timer: the latest asked, any app's. */
#define SLEEP_MAX_S (7 * 24 * 3600)
#define SLEEP_LATE_S 60
#define SLEEP_END_S 2
#define SLEEP_STOP_MS 3000
static struct {
    unsigned seen[APPS_MAX]; /* each app's .sleep as read last, hashed; 0 none */
    long at;                 /* boot_s() to pause at; 0 none */
    int end, owner;          /* end: pause when the local track ends; owner: the app's slot + 1 */
    unsigned pos, nexts;     /* the track "end" waits on, by its place in the queue; auto_nexts */
    int sec, total;          /* its elapsed and length as last seen, seconds; total 0 unknown */
    unsigned stopped;        /* time_now_ms() playback was seen stopped since; 0 not stopped */
} sl __attribute__((section(".scratch")));

static void sleep_path(char *out, unsigned size, int slot) {
    tk_snprintf(out, size, "/tmp/q2-%s.sleep", ap.a[slot].id);
}

static void sleep_done(void) {
    char path[48];
    if (sl.owner)
        sleep_path(path, sizeof path, sl.owner - 1), unlink(path), sl.seen[sl.owner - 1] = 0;
    sl.at = 0, sl.end = 0, sl.owner = 0;
}

/* Seconds since boot, Standby included. */
static long boot_s(void) {
    struct {
        long s, ns;
    } t = { 0 };                  /* struct timespec */
    clock_gettime(7, (void *)&t); /* CLOCK_BOOTTIME */
    return t.s;
}

/* An app's .sleep, read while it runs: a new request replaces the timer, its removal cancels it. */
static void sleep_read(app_t *a) {
    char path[48], raw[48];
    int slot = (int)(a - ap.a);
    sleep_path(path, sizeof path, slot);
    int have = state_read(path, raw, sizeof raw);
    unsigned h = have ? hash_bytes(FNV_SEED, (const unsigned char *)raw, strlen(raw)) | 1 : 0;
    if (h == sl.seen[slot]) return;
    sl.seen[slot] = h;
    if (!have) { /* the app cancelled its own */
        if (sl.owner == slot + 1) sl.at = 0, sl.end = 0, sl.owner = 0;
        return;
    }
    if (sl.owner != slot + 1) sleep_done(); /* another app's timer gives way, its file removed */
    sl.owner = slot + 1, sl.at = 0, sl.end = 0; /* and this app's earlier one */
    const char *req = raw + 1;                  /* state_read puts a newline first, for field() */
    if (tk_str_start_with(req, "end")) {
        sl.end = media_owner() == OWNER_LOCAL &&
                 mclGetPlayStatus() != 1; /* the local player, playing or paused */
        sl.pos = (unsigned)I(MCL_POS, 0), sl.nexts = auto_nexts, sl.sec = -1, sl.total = 0;
        sl.stopped = 0;
        if (!sl.end) sleep_done();
    } else if (tk_str_start_with(req, "until ")) {
        long long at = 0, now = time((void *)0);
        const char *c = req + 6;
        for (; *c >= '0' && *c <= '9' && c < req + 6 + 11; ++c) at = at * 10 + (*c - '0');
        if (c == req + 6 || (*c && *c != '\n' && (*c != '\r' || c[1] != '\n')) ||
            at - now > SLEEP_MAX_S) {
            sleep_done(); /* no time, or none this app could mean: dropped, nothing paused */
            return;
        }
        if (at <= now) { /* due; past by SLEEP_LATE_S (a stale file): let go, as sleep_check does */
            if (now - at < SLEEP_LATE_S) media_set_playing(0);
            sleep_done();
            return;
        }
        sl.at = boot_s() + (long)(at - now);
    } else
        sleep_done();
}

/* Every UI pass: a timer due, or the track "end" waited for over, pauses. */
static void sleep_check(void) {
    if (sl.at) {
        long late = boot_s() - sl.at;
        if (late >= SLEEP_LATE_S)
            sleep_done(); /* the Q2 slept through it */
        else if (late >= 0)
            media_set_playing(0), sleep_done();
    } else if (sl.end) {
        unsigned now = time_now_ms(), pos = (unsigned)I(MCL_POS, 0);
        if (mclGetPlayStatus() == 1) { /* stopped, or between tracks for a moment */
            if (!sl.stopped) sl.stopped = now | 1;
            if ((int)(now - sl.stopped) >= SLEEP_STOP_MS) sleep_done(); /* | 1: maybe now + 1 */
            return;
        }
        sl.stopped = 0;
        if (media_owner() != OWNER_LOCAL) {
            sleep_done(); /* another player: nothing to wait for */
            return;
        }
        int sec = -1, total = 0;
        player_playtime_and_length(&sec, &total);
        if (sec < 0) return; /* between tracks: a later pass decides */
        /* ended by itself, or at its end when last seen; a length unknown, any move on counts */
        int ended = auto_nexts != sl.nexts ||
                    (sl.sec >= 0 && (sl.total <= 0 || sl.sec >= sl.total - SLEEP_END_S));
        if (pos != sl.pos || sec + SLEEP_END_S < sl.sec) { /* moved on, or back */
            if (ended) {
                media_set_playing(0), sleep_done();
                return;
            }
            sl.pos = pos, sl.nexts = auto_nexts; /* another track picked, or a seek back */
        }
        sl.sec = sec, sl.total = total;
    }
}

/* An app's .places: "<seconds>\t<card path>" lines, each put in the resume ring (resume.c
 * ringnav_place), then the file removed. A line with no newline after it (a file cut at
 * PLACES_MAX), no digits before its tab or more than 7, or a path card_path refuses is passed
 * over; a CR before the newline is dropped. Apply in file order, then sync the ring once. */
static void places_read(app_t *a) {
    char path[48], taken[56];
    tk_snprintf(path, sizeof path, "/tmp/q2-%s.places", a->id);
    /* Taken by another name first: one the app puts there during the save below stays for the next
     * poll, not removed unread. One still there was taken before a crash, and goes first. */
    tk_snprintf(taken, sizeof taken, "%s.read", path);
    if (access(taken, 0) && (access(path, 0) || rename(path, taken))) return;
    char *raw = calloc(1, PLACES_MAX + 2); /* state_read's leading newline, and its nul */
    if (!raw) return;
    int changed = 0;
    if (state_read(taken, raw, PLACES_MAX + 2))
        for (char *line = raw + 1, *end; (end = strstr(line, "\n")); line = end + 1) {
            *end = 0;
            if (end > line && end[-1] == '\r') end[-1] = 0;
            char *tab = strstr(line, "\t");
            int sec = 0, k = 0;
            for (; tab && line + k < tab && k < 7 && line[k] >= '0' && line[k] <= '9'; ++k)
                sec = sec * 10 + (line[k] - '0');
            if (tab && k && line + k == tab && card_path(tab + 1))
                changed |= ringnav_place(tab + 1, sec);
        }
    free(raw);
    if (changed) ringnav_places_save();
    unlink(taken);
}

/* An app's status bar icon from its status file's bar=: 1 is bar.png, a word of 1 to 8 of a-z0-9
 * bar-<word>.png (a VPN's bar=on and bar=off: connected, greyed), anything else none. Looked up
 * when the word changes, not every poll. */
static void bar_read(app_t *a, const char *raw) {
    char word[sizeof a->barword], path[64];
    field(raw, "bar", word, sizeof word);
    unsigned n = strlen(word);
    if (n && word[n - 1] == '\r') word[--n] = 0; /* a Windows editor's line end */
    if (!strcmp(word, a->barword)) return;
    tk_snprintf(a->barword, sizeof a->barword, "%s", word);
    a->baricon[0] = 0;
    a->barw = 0;
    int ok = n && n <= 8;
    for (unsigned i = 0; ok && i < n; ++i)
        ok = (word[i] >= 'a' && word[i] <= 'z') || (word[i] >= '0' && word[i] <= '9');
    if (!ok || !strcmp(word, "0")) return;
    char dir[APP_DIR_SIZE];
    card_app_dir(dir, a->id);
    if (!strcmp(word, "1"))
        tk_snprintf(path, sizeof path, "%s/bar.png", dir);
    else
        tk_snprintf(path, sizeof path, "%s/bar-%s.png", dir, word);
    int w = 0, h = 0;
    if (picture_size(path, &w, &h) && w && h && w <= BAR_ICON_W && h <= BAR_ICON_H) {
        tk_snprintf(a->baricon, sizeof a->baricon, "file://%s", path);
        a->barw = w;
    }
}

/* ringnav_sleep, every UI loop pass, paced to ADDON_POLL_MS once its row started it: standby and
 * auto power-off held while the app asks (hold=1), as a source's poll does while it plays; the
 * screen still turns off. An app that stopped by itself (idle, or from the phone) is let go, and
 * one stopped for USB storage starts again once the card is back. */
static void poll_one(app_t *a) {
    unsigned now = time_now_ms();
    if (a->source && !a->launched) source_poll((int)(a - ap.a), a->id, 0); /* no source */
    if ((!a->launched && !a->relaunch && !a->restart) || now - a->polled < ADDON_POLL_MS) return;
    a->polled = now;
    if (a->restart) { /* its loop gone (the launcher kills a frozen app 15 s after its TERM) */
        if (access(a->pid, 0) || now - a->restart_at > RESTART_MS) a->restart = 0, launch(a);
        return;
    }
    if (a->relaunch) {
        if (!navigator_window_is_exist("usbmode_page") && !access(a->bin, 0))
            a->relaunch = 0, launch(a);
        return;
    }
    /* hold= may come anywhere, after the long qr= too. ponytail: only the first QR_RAW - 2 bytes
     * (1,534) are read, so a hold= further on reads as 0; the largest code the QR page draws
     * (49 modules, QR_HEX) takes about 640. A longer file needs a larger buffer here. */
    char raw[QR_RAW];
    state_read(a->state, raw, sizeof raw);
    a->hold = number(raw, "hold") == 1;
    a->wifi_hold = number(raw, "wifi_hold") == 1;
    bar_read(a, raw);
    if (a->source) /* running while its loop's pid file is there */
        source_poll((int)(a - ap.a), a->id, access(a->pid, 0) ? 0 : raw);
    if (a->hold) reset_poweroptions_timer(1, 1, 0); /* standby, auto power-off; not the screen's */
    /* a login made while it runs */
    if (!a->root) app_secrets();
    stream_poll(a);
    sleep_read(a);
    places_read(a);
    addon_eq_poll((int)(a - ap.a), a->id);
    if (access(a->pid, 0) && now - a->launch_at > ADDON_START_MS) {
        if (a->launched) a->wifi_off = a->wifi | a->bt; /* ended by itself: held off (wifi_off) */
        a->launched = a->hold = a->wifi_hold = 0;
    }
}

/* Card games: Library's Games lists them (games.c); a row runs the game's binary
 * from its folder, with no launcher, over the whole screen while demo goes on without painting
 * (navigation.c ringnav_wm_paint) or input (input_gates.c ringnav_input). Each input
 * event reaches the game instead as a text datagram on /tmp/q2-<id>.input.sock:
 *   "t d X Y", "t m X Y", "t u X Y"   touch down, move, up (an abort too), in the landscape
 *                                     view's pixels (375 x 320), turned from the panel's
 *   "k d CODE", "k u CODE"            a key down, up (AWTK's codes: Return 170, Centre 218)
 *   "w N"                             the wheel's raw travel since the last (wheel_raw: 200 a turn,
 *                                     rising anticlockwise), sent once a UI loop pass
 *   "v LEVEL", "v LEVEL ARG"          the volume, 0 to 100, to a game with the sound (game_volume)
 * Play/Pause and the side buttons stay the music's, as stock has them under the Games page, unless
 * the game's q2app says audio=1: the sound is then the game's (player_off and dac_take before it
 * starts; the output device and, on Bluetooth or USB, the volume as its arguments, as q2video
 * gets them, and opened as q2video opens them, video.c sound_open; g_dacoff_time held
 * while it runs), those keys reach it as "k d|u 171", 222 and 223, a headset's buttons do nothing
 * (headset.c media_key, media_set_playing), and the idle quit below is left to the game, which
 * alone knows whether it is playing. Music stays stopped when it ends. The game
 * ends itself (from its Return menu); Return held GAME_HOLD_MS ends it (TERM, and its release is
 * dropped so stock's Games stays), as does GAME_IDLE_MS without input unless Smart Awake is on
 * (any app's SEEN_FILE touched counts as input, caps word seen);
 * one still there GAME_KILL_MS after a TERM is KILLed. demo repaints when it has gone. Stock makes
 * a held key's long press after this hook, so the hold is timed here, from the game's key-down.
 * ponytail: the screen stays on while it is in front, and the idle quit is what
 * lets it sleep without Smart Awake; a game that wants to sleep on screen needs the wake path to
 * reach stock under it.
 *
 * audio=2: the game starts as one without the sound, the music left playing, and asks for it in
 * /tmp/q2-<id>.audio (game_sound), caps word audio2. Any game's /tmp/q2-<id>.dim turns the panel
 * down (game_files), caps word dim. gameview=1 (caps word gameview): the game has all five buttons
 * in front, ends on Return and Centre held GAME_CHORD_MS together unless its /tmp/q2-<id>.quit is
 * there when that time is up, and can give the screen to stock's Now Playing (game_view).
 * ponytail: with .quit there a hung gameview game has no exit on the device but the 15-second
 * hardware Centre hold: Return alone is its input, Centre never reaches stock's Shut Down hold,
 * and the idle quit is skipped while it has the sound or with Smart Awake.
 *
 * A row of kind screen on a card app's page (go, caps word screen) runs that app's binary as a
 * game's row runs a game, all of the above its q2app's too: audio=1 there gives its screen rows
 * the sound. The child also gets the row's uri and context as Q2_URI and Q2_CONTEXT, and when it
 * ends its page's top level is asked again (screen_back). A game with the sound sets the Q2's
 * volume, or asks for it, in /tmp/q2-<id>.volume, and is told it as "v" datagrams (game_volume),
 * caps word volume. */
#define GAME_IDLE_MS 120000
#define GAME_HOLD_MS 700 /* input_gates.c's KEY_HOLD_MS, Return's hold elsewhere */
#define GAME_CHORD_MS 1200
#define GAME_KILL_MS 3000
enum { GAME_RETURN = 1, GAME_CENTER = 2, GAME_CHORD = GAME_RETURN | GAME_CENTER };
static struct {
    int pid, sock, eat;  /* eat: GAME_ bits whose repeats and release are dropped */
    int audio;           /* the running game's audio=1: the keys and the DAC are its */
    unsigned seen;       /* time_now_ms of the last input */
    unsigned held, term; /* when Return or the chord went down, when TERM went (0: neither) */
    char path[48];       /* the game's socket */
    int swap;            /* audio=2 */
    int back, seek;      /* what played before the take, and where (mclGetPlayTime) */
    int dim;             /* .dim acted on */
    unsigned polled;     /* when game_files last looked */
    char id[APP_ID];
    int view;   /* gameview=1 */
    int down;   /* GAME_ bits held */
    int native; /* Now Playing has the screen and the keys */
    int stock;  /* GAME_ bits pressed on Now Playing: stock's to their release */
    int screen; /* a screen row's run: its app's slot + 1 (screen_back) */
    int out;    /* g_headset_output as game_poll last saw it */
    int status; /* its end, from whichever wait saw it: game_poll's or addon_card_away's */
    /* .volume as acted on last, and the "v" datagram sent last */
    char vreq[8], vsent[16];
} gm __attribute__((section(".scratch")));

int addon_games(void) { return addon_scan(), ap.cnt[ROW_GAMES]; }
int addon_games_last(void) { return ap.cnt[ROW_GAMES]; }
ROW_FIELD(addon_game_name, ROW_GAMES, name)
int addon_game_front(void) { return gm.pid && !gm.native; }
int addon_game_dimmed(void) { return gm.pid && gm.dim; }
/* chord_gate's Centre drop skipped: a gameview game in front, or an eaten Centre, whose repeats and
 * release it would otherwise drop within CHORD_MS of an edge press, leaving the eat bit set */
int addon_game_keys(void) { return (gm.view && addon_game_front()) || (gm.eat & GAME_CENTER); }
int addon_game_audio(void) { return gm.pid && gm.audio; }

static void game_end(void) {
    if (gm.term) return; /* game_poll KILLs it GAME_KILL_MS on */
    gm.term = (unsigned)time_now_ms() | 1;
    chapter_kill(gm.pid, 15);
}

/* netupdate.c's toast once app id is installed: where its row is, as the screen names it (a
 * language pack's place System settings, whose Language row lists it), or 0 for a hidden app,
 * which has no row to name; Streaming for one with no q2app. The
 * slots are read again, not the lists' order: the toast comes over whatever page is open, and the
 * Apps page's and Games' rows hold their places by name, so a new app sorted in would move each
 * after it on a row. */
const char *addon_where(const char *id) {
    static const char *const where[] = { N_("Streaming"), N_("Library's Games"),
                                         N_("Library's Apps"), N_("Network Services") };
    slots_read();
    app_t *a = found(id);
    if (!a || !a->present) return tr(where[ROW_STREAMING]);
    if (a->lang) return tr("System settings");
    return a->hidden ? 0 : tr(where[a->row]);
}

static void game_file(char *out, const char *ext) {
    tk_snprintf(out, 32, "/tmp/q2-%s.%s", gm.id, ext);
}
static void game_unlink(const char *ext) {
    char f[32];
    game_file(f, ext);
    unlink(f);
}

/* The game in front again: Now Playing closed if it is on top (a cancel, the game's end). */
static void game_view_back(void) {
    widget_t *top = window_manager_get_top_window(window_manager());
    if (top && !tk_strcmp(widget_get_prop_str(top, "name", ""), "playing_page")) navigator_back();
    gm.native = 0;
    gm.seen = time_now_ms();
    __sync_lock_test_and_set(&wheel_travel, 0); /* Now Playing's raw travel is no game's */
    game_unlink("view");
}

/* Open the player's page over the app without starting or resuming anything. */
static void show_player(void) {
    static const int context[4] = { 0, 0, 0xff, 2 };
    navigator_switch_to_with_context("playing_page", context, 0);
}

/* A gameview game's /tmp/q2-<id>.view, read every ADDON_POLL_MS: "now" (a line end allowed), once
 * the game has paused its draw and given back the sound, is answered "open" and Now Playing gets
 * the screen and every key until it closes (game_poll) or the game removes the file. */
static void game_view(void) {
    char path[32], tmp[36], req[12];
    game_file(path, "view");
    if (gm.native) {
        /* the game cancelled its request; only lit, as in front a dark screen has no wake: stock
         * lights it on a key-up the game takes */
        if (access(path, 0) && g_backlight_status) game_view_back();
        return;
    }
    unsigned n = state_read(path, req, sizeof req);
    while (n && (req[n] == '\n' || req[n] == '\r')) req[n--] = 0;
    if (strcmp(req + 1, "now") || gm.audio) return;
    tk_snprintf(tmp, sizeof tmp, "%s.tmp", path);
    char open[] = "open";
    if (!blob_io(path, tmp, open, sizeof open - 1, 1)) return;
    app_own(path); /* the game removes it to cancel */
    widget_t *wm = window_manager();
    gm.native = 1;
    /* a key held into the open: its repeats and release are no page's */
    gm.eat |= gm.down, gm.down = 0;
    gm.held = 0;
    wheel_raw = 0;
    __sync_lock_test_and_set(&wheel_travel, 0);
    show_player();
    widget_invalidate_force(wm, 0);
}

/* An audio=2 game's sound given back: what played before its take plays on from where it was (or
 * stays paused there), through stock's own restart after a Bluetooth link (player_save_start, as
 * ringnav_bt_connect_start), which pauses it itself when Headphones Required finds no output. The
 * status and place kept at the take are put back first: a jack, USB or Bluetooth change under the
 * game ran stock's player_save_stop and player_save_start on the stopped player, the start refused
 * (ringnav_start_player), and that start's mclSetSavePlayStatus(1) would make this one return at
 * once. No player_stop before it: its mclClearSeekTime would drop the place. */
static void sound_back(void) {
    int back = gm.back;
    gm.audio = gm.back = 0;
    if (back == 2 || back == 3) {
        mclSetSavePlayStatus(back);
        mclSetStartSeekTime(gm.seek);
        player_save_start(back == 3);
    } else if (mclGetPlayStatus() == 3) /* game_poll's pause stuck on nothing */
        player_stop();
}

/* An audio=2 game's /tmp/q2-<id>.audio, read every ADDON_POLL_MS: "game" takes the sound as an
 * audio=1 game's start does, the local queue stopped with its place kept (player_save_stop, stock's
 * own stop for a Bluetooth drop) or, stopped already, hciplayer off the PCM (player_off), and the
 * file then holds the game's q2video arguments as one line
 * ("plughw:0,0", "plug:bluealsa 40", "usb h40"); "music", once the game has closed its PCM, gives
 * the sound back (sound_back) and the file is removed. Anything else, the answer too, is left. */
static void game_sound(void) {
    char f[32], tmp[36], raw[16], vol[5], line[32];
    game_file(f, "audio");
    unsigned n = state_read(f, raw, sizeof raw);
    while (n && (raw[n] == '\n' || raw[n] == '\r')) raw[n--] = 0;
    if (!strcmp(raw + 1, "music")) {
        if (gm.audio) sound_back();
        unlink(f);
        return;
    }
    if (strcmp(raw + 1, "game")) return;
    int take = !gm.audio, len = 0;
    gm.audio = 1; /* first: a Bluetooth link coming up during the take starts nothing */
    if (take) {
        gm.back = media_owner() == OWNER_LOCAL ? mclGetPlayStatus() : 0;
        headset_manual();
        media_yield();
        station_stop();
        if (gm.back == 2 || gm.back == 3) /* the place, as player_save_stop reads it */
            mclGetPlayTime(&gm.seek, &len), player_save_stop();
        else
            player_off();
    }
    const char *dev = output_device(vol);
    if (take && !dev) dac_take();
    tk_snprintf(line, sizeof line, "%s%s%s\n", dev ? dev : "plughw:0,0", dev ? " " : "",
                dev ? vol : "");
    tk_snprintf(tmp, sizeof tmp, "%s.tmp", f);
    if (blob_io(f, tmp, line, strlen(line), 1)) app_own(f); /* the game's "music" replaces it */
}

/* game_poll's, every ADDON_POLL_MS and every pass while dimmed: the game's /tmp/q2-<id>.dim there
 * turns the panel to its lowest lit level, 1, and its removal back to the user's, g_lightness + 1,
 * as stock's Brightness page sets it (config_lightness, 0x502430: g_lightness, 0 to 100, saved and
 * the panel given one more through toolSetBackLight). The setting is never written. With the
 * screen off the file is removed, the game's sign the dim is over: stock lights the panel again at
 * the user's level (screen_action, 0x505964). */
static void game_files(unsigned now) {
    char f[32];
    int due = now - gm.polled >= ADDON_POLL_MS;
    if (due) gm.polled = now;
    game_file(f, "dim");
    int want = !access(f, 0);
    if (!g_backlight_status) {
        if (want) unlink(f);
        gm.dim = 0;
    } else if (want != gm.dim) {
        gm.dim = want;
        toolSetBackLight(want ? 1 : g_lightness + 1);
    }
    if (gm.swap && due && !gm.native) game_sound();
    if (gm.view && due) game_view();
}

/* Game a started over the screen: 1 when it runs. uri and ctx: a screen row's (go), the child's
 * Q2_URI and Q2_CONTEXT, else 0.
 * ponytail: the uri goes into the environment whole, REPLY_MAX at most, which fits the 128 KB
 * Linux takes for one exec string with 4 KB pages (its own limit, not read from the Q2's kernel);
 * a cut here, if a reply is ever allowed to be longer. */
static int game_start(app_t *a, const char *uri, const char *ctx) {
    if (gm.pid) return 0;
    const char *busy = shelf_busy();
    if (busy && !strcmp(busy + 1, a->id)) return toast(tr("Wait until the App Store finishes")), 0;
    if (access(a->bin, 0)) return toast(tr("It isn't on the card")), 0;
    char vol[5], pop[POPUP_ENV];
    const char *dev = 0;
    popup_env(pop, sizeof pop); /* the theme's pop-up, for its own menus */
    tk_snprintf(gm.id, sizeof gm.id, "%s", a->id);
    game_unlink("dim"); /* an earlier run's */
    game_unlink("volume");
    if (a->audio == 2) game_unlink("audio");
    if (a->view) game_unlink("view"), game_unlink("quit");
    /* the sound is its: hciplayer off the PCM, the jack readied */
    if (a->audio == 1) {
        headset_manual();
        media_yield();
        station_stop();
        player_off();
        dev = output_device(vol);
        if (!dev) dac_take();
    }
    char dir[APP_DIR_SIZE];
    const char *slash = strrchr(a->bin, '/');
    snprintf(dir, sizeof dir, "%.*s", slash ? (int)(slash - a->bin) : 0, a->bin);
    int user = !a->root && app_card(), pid = fork();
    if (!pid) {
        child_oom_first();
        for (int fd = 3; fd < 1024; ++fd) close(fd); /* demo's: the watchdog, the screen, sockets */
        if (user) app_user();
        /* the child's alone: demo's environment stays as it was. ponytail: a fork while another
         * thread holds libc's environment lock (stock's toolsSetTimeZone) hangs the child here;
         * Return's hold ends it */
        setenv("Q2_APP_DIR", dir, 1);
        setenv("Q2_POPUP", pop, 1);
        if (uri) setenv("Q2_URI", uri, 1), setenv("Q2_CONTEXT", ctx, 1);
        if (a->audio == 1) /* q2video's arguments: the device, then a soft output's volume */
            execl(a->bin, a->bin, dev ? dev : "plughw:0,0", dev ? vol : (char *)0, (char *)0);
        else
            execl(a->bin, a->bin, (char *)0);
        child_exit(127);
    }
    if (pid < 0) return toast(tr("It couldn't start")), 0;
    gm.pid = pid;
    gm.audio = a->audio == 1;
    gm.swap = a->audio == 2;
    gm.back = gm.dim = gm.status = 0;
    gm.view = a->view;
    gm.native = gm.down = gm.stock = 0;
    gm.screen = uri ? (int)(a - ap.a) + 1 : 0;
    gm.out = g_headset_output;
    gm.vreq[0] = gm.vsent[0] = 0;
    gm.polled = time_now_ms();
    gm.sock = socket(1, 1, 0); /* AF_UNIX, SOCK_DGRAM (MIPS numbering) */
    gm.seen = time_now_ms();
    gm.held = gm.term = gm.eat = 0;
    tk_snprintf(gm.path, sizeof gm.path, "/tmp/q2-%s.input.sock", a->id);
    __sync_lock_test_and_set(&wheel_travel, 0);
    wheel_raw = 1;
    return 1;
}

/* ringnav_input, every event: 1 when it is the game's (sent as its datagram) or a key it eats (the
 * hold that ended it, a key held into Now Playing's open); 0 for stock's: a music key of a game
 * without the sound or gameview=1, every event while Now Playing is over the game, and a key
 * pressed there to its release */
int addon_game_input(event_t *e) {
    if (!e) return addon_game_front();
    unsigned type = (unsigned)I(e, EVENT_TYPE), key = (unsigned)I(e, EVENT_KEY);
    int keyish = type == EVT_KEY_DOWN || type == EVT_KEY_UP || type == EVT_KEY_LONG;
    int button = key == KEY_RETURN ? GAME_RETURN : key == KEY_CENTER ? GAME_CENTER : 0;
    if (keyish && (gm.eat & button)) { /* an eaten key's repeats and release */
        if (type == EVT_KEY_UP) gm.eat &= ~button, gm.down &= ~button;
        return 1;
    }
    if (!gm.pid) return 0;
    /* Now Playing's, and a press there to its release */
    if (gm.native || (keyish && (gm.stock & button))) {
        if (type == EVT_KEY_DOWN) gm.stock |= button;
        if (type == EVT_KEY_UP) gm.stock &= ~button;
        return 0;
    }
    if (!gm.view && !gm.audio && keyish &&
        (key == KEY_PLAY || key == KEY_BACK_BTN || key == KEY_FWD_BTN))
        return 0;
    if (keyish && button) { /* every run's: one still down at its end is eaten (game_poll) */
        /* ponytail: a lost release leaves its bit set (gm.down, gm.stock): that button alone arms
         * the chord, or its next press is dropped at an open or a run's end or stays stock's,
         * until its next release */
        if (type == EVT_KEY_DOWN) gm.down |= button;
        if (type == EVT_KEY_UP) gm.down &= ~button;
    }
    if (gm.view && keyish && button) {
        if (gm.down != GAME_CHORD)
            gm.held = 0;
        else if (!gm.held && type == EVT_KEY_DOWN)
            gm.held = (unsigned)time_now_ms() | 1;
    } else if (keyish && key == KEY_RETURN) {
        if (type == EVT_KEY_UP)
            gm.held = 0;
        else if (!gm.held && type == EVT_KEY_DOWN) /* not a repeat's */
            gm.held = (unsigned)time_now_ms() | 1;
    }
    char m[32];
    m[0] = 0;
    if (type == EVT_KEY_DOWN || type == EVT_KEY_UP)
        tk_snprintf(m, sizeof m, "k %s %u", type == EVT_KEY_UP ? "u" : "d", key);
    else if ((type >= EVT_POINTER_DOWN - 1 && type <= EVT_POINTER_UP_BEFORE) ||
             type == EVT_POINTER_ABORT) {
        const char *what = type == EVT_POINTER_ABORT || type >= EVT_POINTER_UP_BEFORE - 1 ? "u"
                           : type >= EVT_POINTER_MOVE_BEFORE - 1                          ? "m"
                                                                                          : "d";
        /* here, before the window manager turns it, a touch is the portrait panel's: the view
         * (375 x 320) is the panel turned anticlockwise, so its x is the panel's y */
        tk_snprintf(m, sizeof m, "t %s %d %d", what, I(e, EVENT_Y), 319 - I(e, EVENT_X));
    }
    gm.seen = time_now_ms();
    if (m[0]) dgram_send(&gm.sock, gm.path, m, strlen(m));
    return 1;
}

/* game_poll's, every pass while the game has the sound: its /tmp/q2-<id>.volume, written whole, is
 * the level it wants, 0 to 100, or "?" to ask (a line end allowed). A level, at most 100 and the
 * Maximum volume, becomes the Q2's own (g_volume, device_set_volume) and is saved (PLAYSET
 * VOLUME), and either is answered on its socket: "v LEVEL", then on Bluetooth or a USB DAC a space
 * and what its second argument would be now (output_device: "v 41", "v 41 100", "v 41 h41"). The
 * file's text is acted on once (gm.vreq); any other text is ignored. Every ADDON_POLL_MS (due) the
 * same datagram is built again and goes when it differs from the last sent (gm.vsent): the level
 * or the output changed by other means (a headset's keys), and the request standing in the file
 * is removed, so the game can ask for that level again.
 * ponytail: a failed open, or one small read of a tmpfs file, every pass while a game has the
 * sound; a request renamed into place between a pass's read and that removal goes unread, which a
 * seq in the file would close. */
static void game_volume(int due) {
    char f[32], raw[8], arg[5], m[16];
    game_file(f, "volume");
    unsigned n = state_read(f, raw, sizeof raw);
    while (n && (raw[n] == '\n' || raw[n] == '\r')) raw[n--] = 0;
    const char *c = raw + 1;
    int v = 0, asked = strcmp(c, gm.vreq) != 0;
    if (asked) tk_snprintf(gm.vreq, sizeof gm.vreq, "%s", c);
    for (; *c >= '0' && *c <= '9'; ++c) v = v * 10 + (*c - '0');
    if (asked && c > raw + 1 && !*c) {
        if (v > 100) v = 100;
        if (v > g_maxvolume) v = g_maxvolume;
        g_volume = (unsigned char)v;
        device_set_volume(v, 1);
        write_int_config(v, "PLAYSET", "VOLUME");
    } else if (strcmp(raw + 1, "?"))
        asked = 0; /* nothing new, or nothing it could mean */
    if (!asked && !due && gm.vsent[0]) return;
    const char *dev = output_device(arg);
    tk_snprintf(m, sizeof m, "v %u%s%s", (unsigned)g_volume, dev ? " " : "", dev ? arg : "");
    int moved = gm.vsent[0] && strcmp(m, gm.vsent); /* gm.vsent empty: the level it started at */
    if (!asked && moved) game_unlink("volume"), gm.vreq[0] = 0;
    if (asked || moved) dgram_send(&gm.sock, gm.path, m, strlen(m));
    tk_snprintf(gm.vsent, sizeof gm.vsent, "%s", m);
}

static void screen_back(int slot);

/* every UI loop pass: the wheel's travel, the screen held in front, standby held, the idle quit,
 * its end */
static void game_poll(void) {
    if (!gm.pid) return;
    if (waitpid(gm.pid, &gm.status, 1)) { /* WNOHANG: it has ended */
        close(gm.sock);
        /* a jack or USB change meanwhile ran stock's player_save_start(1): its start failed
         * (ringnav_start_player) but its pause stuck on nothing, so Play would do nothing */
        if (gm.swap && gm.audio) sound_back(); /* a crash too */
        if (gm.audio && mclGetPlayStatus() == 3) player_stop();
        gm.pid = gm.audio = 0;
        /* it left on a press: the key's repeats and release are not the page's under it */
        gm.eat |= gm.down, gm.down = 0;
        if (gm.native) game_view_back();
        if (gm.view) game_unlink("view"), game_unlink("quit");
        if (gm.dim && g_backlight_status) toolSetBackLight(g_lightness + 1);
        if (gm.dim) game_unlink("dim");
        game_unlink("volume");
        wheel_raw = 0;
        /* a finger down since before the end: its moves are stock's now, whose pull-down
         * (on_wm_tsmove_fun) asks for no press and goes by the last one it saw, not the game's.
         * ponytail: read in stock's code (a move is dispatched with no pointer pressed, 0x6b7300),
         * not traced in a running demo */
        if (I(g_pressdown_y, 0) < QS_PULL_Y) I(g_pressdown_y, 0) = QS_PULL_Y;
        widget_invalidate_force(window_manager(), 0);
        if (gm.screen) screen_back(gm.screen - 1);
        if (gm.status == 127 << 8) toast(tr("It couldn't start")); /* the child's execl failed */
        return;
    }
    unsigned now = (unsigned)time_now_ms();
    /* With the player stopped, stock leaves the DAC off on a return from Bluetooth or USB
     * and can still report USB after unplug. Ready the jack before game_volume or game_sound
     * asks for the output. Between jacks the game's PCM may already be open. */
    int out = g_headset_output;
    if (gm.audio && gm.out >= 2 && out < 2) dac_take();
    gm.out = out;
    if (gm.audio) game_volume(now - gm.polled >= ADDON_POLL_MS); /* before game_files stamps it */
    if (gm.dim || now - gm.polled >= ADDON_POLL_MS) game_files(now);
    /* Back, Hold Return: Home, or it never opened; lit, as game_view's cancel */
    if (gm.native && g_backlight_status && !navigator_window_is_exist("playing_page"))
        game_view_back();
    /* signed: a stamp can be just after now (| 1 rounds up, game_end reads the clock again) */
    if (gm.held && (int)(now - gm.held) >= (gm.view ? GAME_CHORD_MS : GAME_HOLD_MS)) {
        char quit[32];
        game_file(quit, "quit");
        gm.held = 0;
        if (!gm.view || access(quit, 0)) gm.eat = gm.view ? GAME_CHORD : GAME_RETURN, game_end();
    }
    if (gm.term && (int)(now - gm.term) >= GAME_KILL_MS) gm.term = now | 1, chapter_kill(gm.pid, 9);
    /* decided afresh each pass: lyric_poll may have handed it back */
    if (!gm.native) wheel_raw = 1;
    int travel = gm.native ? 0 : __sync_lock_test_and_set(&wheel_travel, 0);
    if (travel) {
        char m[16];
        tk_snprintf(m, sizeof m, "w %d", travel);
        dgram_send(&gm.sock, gm.path, m, strlen(m));
        gm.seen = time_now_ms();
    }
    /* behind Now Playing the screen sleeps and Auto power-off counts on their timers; standby,
     * which unmounts the card, waits while the game runs from it */
    reset_poweroptions_timer(1, !gm.native, !gm.native);
    if (gm.audio) { /* the DAC kept on, as source_poll; the idle quit is the game's own */
        if (I(g_dacoff_time, 0) > 0) I(g_dacoff_time, 0) = 0;
        return;
    }
    if (gm.native || time_now_ms() - gm.seen < GAME_IDLE_MS) return;
    /* an app's input demo can't see (a controller it reads): SEEN_FILE touched under
     * GAME_IDLE_MS ago, by the clock (o32 stat, st_mtime word 16), counts as input; one stat each
     * GAME_IDLE_MS. The count restarts from the touch, so the quit comes GAME_IDLE_MS after
     * the last such input. ponytail: a stamp ahead of a clock set back counts for none, and a clock
     * stepped on over GAME_IDLE_MS since the touch reads it as old. */
    unsigned st[36];
    if (!__xstat(3, SEEN_FILE, st)) {
        unsigned long age = (unsigned long)(time((void *)0) - (long)st[16]);
        if (age < GAME_IDLE_MS / 1000) {
            gm.seen = time_now_ms() - (unsigned)age * 1000; /* from the touch */
            return;
        }
    }
    if (!ringnav_smart_awake()) game_end();
    gm.seen = time_now_ms(); /* Smart Awake: asked again GAME_IDLE_MS on */
}

/* The status bar's card app icon (status_bar.c bar_sync): the icon bar= names (bar_read) of the
 * first app by name that runs, such as a VPN's while it is connected; 0 for none. */
static const app_t *bar_app(void) {
    const app_t *best = 0;
    for (int i = 0; i < ap.n; ++i) {
        const app_t *a = &ap.a[i];
        if (a->launched && a->baricon[0] && (!best || strcasecmp(a->name, best->name) < 0))
            best = a;
    }
    return best;
}
const char *addon_bar_icon(void) {
    const app_t *a = bar_app();
    return a ? a->baricon : 0;
}
/* ... and its width in pixels, 0 for none */
int addon_bar_width(void) {
    const app_t *a = bar_app();
    return a ? a->barw : 0;
}

/* Smart Wi-Fi (smart_wifi.c smart_needed): an app started, or restarting after Retry, keeps the
 * radio on until it stops (by itself, Stop Streaming Services or a takeover). One stopped for USB
 * storage counts once it starts again: the cable holds the radio meanwhile, and an app deleted from
 * the computer, which never starts again, holds nothing. One whose q2app says wifi=0 never uses the
 * network and never counts, nor does its page (addon_offline); a wifi=1 app follows the link, it
 * doesn't hold it, nor does a bt=1 app, which follows Bluetooth. */
int addon_running(void) {
    for (int i = 0; i < ap.n; ++i)
        if ((ap.a[i].launched || ap.a[i].restart) && !ap.a[i].nowifi && !ap.a[i].wifi &&
            !ap.a[i].bt)
            return 1;
    return 0;
}

/* Smart Wi-Fi (smart_wifi.c smart_needed): music plays, and an app on the card that follows the
 * link asked for the radio then (q2app wifiplay=1): a remote for one, there whenever the Q2 is in
 * use, which the radio off would stop (addon_wifi.c) with no way for a phone to bring it back. Not
 * for one the link doesn't start: a hidden one, a bt=1 one, or one the user stopped (wifi_off).
 * The card as it is now, as addon_follow_start reads it: one deleted over USB storage keeps present
 * until a scan, which nothing runs while there is no link and Bluetooth is off. */
int addon_wifiplay(void) {
    if (mclGetPlayStatus() != 2) return 0;
    for (int i = 0; i < ap.n; ++i) {
        const app_t *a = &ap.a[i];
        if (a->wifiplay && a->present && !a->hidden && !a->bt && !a->wifi_off && !access(a->bin, 0))
            return 1;
    }
    return 0;
}

/* Smart Wi-Fi (smart_wifi.c smart_needed): a launched app that doesn't refuse Wi-Fi (wifi=0)
 * asked in /tmp/q2-<id>.state for the radio to stay on (wifi_hold=1, caps word "wifihold").
 * Every stop and exit clears launched and the ask, so launched alone ends it. Smart Wi-Fi counts
 * it only while the link is up.
 * ponytail: a loop killed with its pid file left keeps its last ask, as it keeps hold=1, until
 * the app is stopped or the link goes; loop_alive here if that bites. */
int addon_wifi_hold(void) {
    for (int i = 0; i < ap.n; ++i) {
        const app_t *a = &ap.a[i];
        if (a->launched && a->wifi_hold && !a->nowifi) return 1;
    }
    return 0;
}

int addon_busy(const char *id) {
    char pid[32];
    snprintf(pid, sizeof pid, "/tmp/q2-%s", id);
    app_t *a = found(id);
    return !access(pid, 0) || (a && a->launched) || (gm.pid && !strcmp(id, gm.id));
}

static int reread __attribute__((section(".scratch")));
static unsigned check_at __attribute__((section(".scratch")));
void addon_poll(void) {
    if (reread && g_usblink_status != 2 && !navigator_window_is_exist("usbmode_page") &&
        (!check_at || (unsigned)time_now_ms() - check_at >= 1000)) {
        check_at = (unsigned)time_now_ms() | 1;
        if (card_ready()) {
            reread = 0;
            addon_scan(); /* before poll_one sees any of the old paths */
            for (int i = 0; i < ap.n; ++i)
                if (!ap.a[i].present) ap.a[i].relaunch = 0;
        }
    }
    if (!nw.swept) now_sweep();
    game_poll();
    for (int i = 0; i < ap.n; ++i)
        if (!reread || !ap.a[i].relaunch) poll_one(&ap.a[i]);
    sleep_check();
    now_poll();
    library_poll();
    addon_wifi_poll();
    addon_playing_poll();
    int player = 0; /* an app with player=1 launched or restarting: the state is kept */
    int typing = 0;
    for (int i = 0; i < ap.n; ++i) {
        if (ap.a[i].typing && ap.a[i].launched) typing = 1;
        if (ap.a[i].player && (ap.a[i].launched || ap.a[i].restart)) {
            player = 1;
            if (ap.a[i].launched) addon_player_ask(i, ap.a[i].id);
        }
    }
    typing_poll(typing);
    addon_player_poll(player);
    /* the status bar picks its icon as it paints (bar_sync): an app starting, stopping or changing
     * its bar= repaints nothing else, so the bar is repainted when the icon changes */
    static char bar_was[sizeof ap.a[0].baricon] __attribute__((section(".scratch")));
    const char *bar = addon_bar_icon(); /* compared by its text: bar_read rewrites it in place */
    if (strcmp(bar ? bar : "", bar_was)) {
        tk_snprintf(bar_was, sizeof bar_was, "%s", bar ? bar : "");
        widget_invalidate_force(*(void *const *)system_bar, (void *)0);
    }
}

/* An app asked to end through its loop, not its socket, so a frozen one stops too; restart: started
 * again once its loop is gone (poll_one). */
static void app_stop(app_t *a, int restart) {
    char cmd[96];
    stop_cmd(a->pid, cmd, sizeof cmd), system(cmd);
    a->launched = a->hold = a->wifi_hold = a->relaunch = 0;
    a->restart = restart, a->restart_at = time_now_ms();
}

/* Streaming's Stop Streaming Services, and a takeover app's row: each asked to end (its downloads
 * or queue saved). */
void addon_stop(void) {
    char cmd[96];
    for (int i = 0; i < ap.n; ++i) {
        app_t *a = &ap.a[i];
        if (a->launched || !access(a->pid, 0)) stop_cmd(a->pid, cmd, sizeof cmd), system(cmd);
        a->launched = a->hold = a->wifi_hold = a->relaunch = a->restart = 0;
        a->wifi_off = a->wifi | a->bt;
    }
    /* a takeover kills demo next, /tmp kept; Stop Streaming Services stops a URL queue too */
    if (nw.live) now_write(1, nw.sec, nw.total);
}

/* An app's loop runs: its pid file names a process that is there (/proc/<pid>; demo imports no
 * kill()). A pid file alone may be a dead loop's, kept in /tmp across a restart of demo. */
static int loop_alive(const app_t *a) {
    char proc[24];
    int pid = pid_of(a->pid);
    tk_snprintf(proc, sizeof proc, "/proc/%d", pid);
    return pid > 0 && !access(proc, 0);
}
/* The wifi=1 apps (bt 0) or the bt=1 apps (bt 1), which addon_wifi.c follows the link or Bluetooth
 * for: each on the card started that isn't running, held off or about to start again (a hidden one
 * only for Bluetooth), each running one (or one waiting to start again after USB storage) stopped,
 * and the user's stops forgotten for a new link or Bluetooth on. */
static int follows(const app_t *a, int bt) { return bt ? a->bt : a->wifi && !a->bt; } /* bt wins */
void addon_follow_start(int bt) {
    for (int i = 0; i < ap.n; ++i) {
        app_t *a = &ap.a[i];
        /* its loop still running: a stop not yet done (run would exit at once, and the loop's end
         * then read as the app ending itself); started once it is gone */
        if (follows(a, bt) && a->present && (bt || !a->hidden) && !a->wifi_off && !a->launched &&
            !a->relaunch && !a->restart && !loop_alive(a)) {
            /* the card as it is now: an App Store remove, or a link before the card mounts, can
             * leave present from an older scan */
            if (access(a->bin, 0))
                a->present = 0;
            else
                launch(a);
        }
    }
}
void addon_follow_stop(int bt) {
    for (int i = 0; i < ap.n; ++i)
        if (follows(&ap.a[i], bt) && (ap.a[i].launched || ap.a[i].restart || ap.a[i].relaunch))
            app_stop(&ap.a[i], 0);
}
void addon_follow_release(int bt) {
    for (int i = 0; i < ap.n; ++i)
        if (follows(&ap.a[i], bt)) ap.a[i].wifi_off = 0;
}

/* usbmode_page_init's hook (navigation.c), before stock unmounts the card for USB storage: every
 * app asked to end at once, then up to AWAY_MS in all for their loops to be gone (each removes its
 * pid file once the app has exited), so nothing of them holds the card; each starts again after
 * (addon_poll). A card game or screen row ends with them, KILLed if AWAY_MS runs out: it runs from
 * the card and saves there. game_poll cleans up after it.
 * On the UI thread, so it must stay short; addon_quit is the App Store's worker's.
 * ponytail: an app still saving on its TERM after AWAY_MS can write to the card as USB takes it;
 * the real fix defers stock's USB-mode call until the apps are gone, without sleeping. */
static int apps_stale __attribute__((section(".scratch"))); /* addon_apps_sync scans again */
void addon_card_away(void) {
    char cmd[96];
    card_away();
    check_at = 0;
    reread = apps_stale = 1; /* what the card holds after USB storage */
    addon_wifi_reread();
    int left = 0, game = gm.pid && g_usbmode != 1; /* USB DAC keeps the card */
    /* no way back to the song its audio=2 stopped: that would open the card again */
    if (game) gm.back = 0, game_end(), left = 1;
    for (int i = 0; i < ap.n; ++i) {
        app_t *a = &ap.a[i];
        int running = a->launched || a->restart || !access(a->pid, 0);
        if (!access(a->pid, 0)) stop_cmd(a->pid, cmd, sizeof cmd), system(cmd), left = 1;
        a->launched = a->hold = a->wifi_hold = a->restart = 0;
        a->barword[0] = a->baricon[0] = 0;
        a->relaunch |= running; /* one still waiting from the last USB storage stays marked */
    }
    for (unsigned start = time_now_ms(); left && time_now_ms() - start < AWAY_MS;) {
        sleep_ms(50);
        left = 0;
        for (int i = 0; i < ap.n; ++i) left |= !access(ap.a[i].pid, 0);
        if (game && waitpid(gm.pid, &gm.status, 1)) game = 0; /* WNOHANG: it has ended */
        left |= game;
    }
    if (game) chapter_kill(gm.pid, 9);
}

/* The App Store (netupdate.c) replaces or removes the files in dir (".<id>"): the app there, if
 * one, asked to end and waited for on the App Store's worker, so its files are closed before they
 * move (up to QUIT_MS: an app still saving on its TERM after 3 s, a login, would write it back
 * into a folder just removed); then, once they moved or went, forgotten on the UI thread, so its
 * row starts the new one (or none). An update that failed or was cancelled before it stopped the
 * app leaves it running and tracked. */
void addon_forget(const char *dir) {
    app_t *a = dir && dir[0] == '.' ? found(dir + 1) : 0;
    /* wifi_off too: the App Store's stop isn't the user's, nor the app ending itself */
    if (a) {
        if (a->source) source_poll((int)(a - ap.a), a->id, 0);
        char path[APP_DIR_SIZE];
        card_app_dir(path, a->id);
        app_paths(a, path);
        a->barword[0] = a->baricon[0] = 0;
        a->launched = a->hold = a->wifi_hold = a->relaunch = a->restart = a->wifi_off = 0;
    }
}
int addon_quit(const char *dir) { /* addon_card_away's wait, libc's clock and sleep, one app */
    char pid[32], cmd[96];
    if (!dir || dir[0] != '.' || !valid_id(dir + 1)) return 0;
    snprintf(pid, sizeof pid, "/tmp/q2-%s", dir + 1);
    if (access(pid, 0)) return 1;
    stop_cmd(pid, cmd, sizeof cmd);
    system(cmd);
    for (unsigned long long end = now_ms() + QUIT_MS; !access(pid, 0) && now_ms() < end;)
        usleep(50000);
    return access(pid, 0) != 0;
}

/* A Q2SPOT/1 request in flight on its pthread: written from buf, the reply then read into it, one
 * connection a request. */
static struct {
    unsigned long thread;
    int running, fail; /* fail: SPOT_* */
    volatile int cancel, done;
    unsigned id, n, len; /* id: the latest request's, never reused */
    char *buf;
    const char *path; /* the app's browse socket */
    int field; /* it sends a field row's text (field_sent): no answer is an error, not a wait */
} req __attribute__((section(".scratch")));

/* q2spot.c's spot_exchange to the app's socket, within ADDON_WAIT_MS. */
static void *worker(void *unused) {
    req.fail =
        spot_exchange(req.path, ADDON_WAIT_MS, REPLY_MAX, req.buf, req.len, &req.n, &req.cancel);
    /* the request's bytes past the reply: none kept, a field row's text being one (field_sent) */
    if (req.n < req.len) memset(req.buf + req.n, 0, req.len - req.n);
    if (req.n <= REPLY_MAX) req.buf[req.n] = 0;
    req.done = 1;
    return 0;
}

/* The request in flight dropped: its pthread joined (within 100 ms) and its buffer freed. */
static void req_cancel(void) {
    unsigned none = 0;
    worker_stop(req.thread, &req.running, &req.cancel, &none);
    free(req.buf);
    req.buf = 0;
    req.done = 0;
}

/* op and tail (its arguments: "\t" and escaped each) to the app at path, under a new id; the one
 * before is dropped. When it can't start, req.done is set at once, so the tick reports it. Once
 * the thread runs, done is the worker's alone: it may have finished already. */
static void req_send(const char *path, const char *op, const char *tail) {
    req_cancel();
    ++req.id;
    req.cancel = 0;
    req.n = 0;
    req.fail = SPOT_FAIL;
    req.path = path;
    int n = (req.buf = calloc(REPLY_MAX + 2, 1))
                ? tk_snprintf(req.buf, REQ_MAX, "Q2SPOT/1\n%u\t%s%s\n", req.id, op, tail)
                : 0;
    req.len = n > 0 && n < REQ_MAX ? (unsigned)n : 0;
    req.field = 0;
    req.running = req.len && !pthread_create(&req.thread, 0, worker, 0);
    /* no worker to clear what it held (a field's text): cleared here, a cut one's REQ_MAX too */
    if (!req.running && req.buf) memset(req.buf, 0, REQ_MAX);
    if (!req.running) req.done = 1;
}

/* A finished request's thread joined: 1 when its reply (or failure) is ready to take. */
static int req_done(void) {
    if (!req.done) return 0;
    if (req.running) pthread_join(req.thread, 0);
    req.running = req.done = 0;
    return 1;
}

/* The page: addon_page, for app slot pg.a, one page_list rebuilt per level.
 * A level is an op and its arguments; only the top one keeps its reply, cut in place by spot_reply
 * into the header's 4 fields and 6 a row; Back asks again for the one below. A row's kind: list
 * opens the level uri (its context the argument), action sends uri with the context and toasts the
 * reply's message, search opens the T9 box (OK opens "search" for the text; a list's first one is
 * the title bar's search icon instead, take_find), sort opens as list does (caps word "sort"; one
 * just after a taken search is the title bar's sort icon instead, take_sort), remote opens the QR
 * code, local plays from the card (uri: a song, or a folder to list; context "album": in track
 * order), field opens the T9 box too (its position the text it opens with, caps word fieldtext),
 * whose text goes to its uri, after its context, the reply
 * taking the level's place with no level pushed and nothing titled with the text (field_sent),
 * info does nothing; its position, when set, is the op a held Play/Pause sends. progress
 * (progress_row) draws a bar of its position, permille, under its title and subtitle; a press or a
 * held Play/Pause does nothing. page (caps word "window") shows the level's own list from the
 * cursor in its context, in the level's place rather than over it (page_to): uri "prev" slides it
 * in from the left and selects its last row, any other from the right, selecting its row after the
 * first (the app's Previous page row).
 * screen (caps word "screen") runs the app's own binary over the whole screen, as a card game's row
 * runs a game (game_start), the row's uri and context in its environment; when it ends, the level
 * is asked again (screen_back).
 * A reply whose message is "refresh" is asked again every ADDON_LIVE_MS while its level is on top,
 * no game or screen row's run in front of it (tick),
 * and at once after an action on it (the level stays shown, no Loading…), and redrawn only when it
 * changed or its covers' count did (got), its selected row kept;
 * one with the same rows (same_rows) is written in place (relabel)
 * instead of rebuilt. One whose message is "pages" and that has a cursor
 * is followed by its next pages (page_next), appended to its list (append) under a Loading… row;
 * any other keeps More….
 * The first level's reply whose message is "sections" names the app's sections instead (sec_take):
 * each list row one, its uri the op that fills it, its title the page's, its context the op's
 * argument. The page shows one section at a time as its first level, the first to begin with, and
 * a sideways swipe on it (swipe) opens the next or the previous, its list sliding in from that
 * side; none past the ends. Only the first level swipes: a level opened from a section is a level
 * as any other, and Back returns to the section. The wheel never changes section. */
enum { K_LOAD, K_READY, K_ERROR, K_WAIT }; /* K_WAIT: no socket yet, the app starting */
enum { G_ROW, G_SHOW, G_SEARCH, G_SECTION, G_FIND, G_SORT, G_FIELD };

/* A level's page that can't show the app's rows (an error, or a load or start taking SLOW_MS) has a
 * Stop row whenever the app may be running, so a frozen one can always be ended; unless its q2app
 * says stop=0, when the error page's second row is Cancel (Return's) and a slow load has none. */
typedef struct {
    int state, n, sel, live, retry;
    int nosock, slow;  /* nosock: the error is no socket; slow: the wait's Stop row shown */
    int art;           /* its rows are drawn with covers (art_row): how many have one, 0 none */
    int find;          /* its first row, a search, is the title bar's search icon (take_find) */
    int sort;          /* and its next, a sort, the sort icon left of it (take_sort) */
    int covers;        /* its reply said "covers": shown as Cover Flow over the list (covers_up) */
    unsigned since;    /* when it began loading or waiting, 0 once done */
    unsigned base;     /* args' bytes before a More…'s cursor: the list's own */
    unsigned id, hash; /* id: the fetch whose reply this level takes; hash: its rows' bytes */
    unsigned key;      /* the selected row's (row_key) at keep_sel, 0 none: find_sel's */
    char title[128], note[128], op[16], args[400]; /* args: "\t" and escaped each */
} lv_t;

static struct {
    widget_t *page, *view, *edit;
    unsigned timer, go, leave, again; /* again: when a waiting or live level asks again */
    int depth, act, next, arg, a,
        code; /* act: what the request in flight is for, 1 an action; a: the app's slot; code: its
                 QR code to show at the first answer */
    int arow, busy; /* the action's row, and whether it says Working… (busy_row) */
    unsigned acted; /* when the action was sent */
    char term[64], aop[16];
    lv_t *lv; /* ADDON_DEPTH of them, calloc'd */
    /* The shown reply, the top level's (no other keeps one): pages replies, each realloc'd to its
     * size, their fields in f (calloc'd with lv), every page's rows in turn; paging: a next page in
     * flight (page_next). */
    char *buf[ADDON_PAGES], **f;
    int pages, paging;
    signed char moved; /* the depth's change the next rows or error push in: 1 deeper, -1 back */
    lv_t *sec; /* the first page's sections, each the level it opens, calloc'd; nsec of them */
    signed char nsec, cur; /* cur: the one showing */
    /* a touch on the page: where it went down, and whether a sideways swipe has taken it (swipe) */
    int sx, sy;
    char sdown, sclaim;
    int art_lo, art_hi; /* the rows whose covers may be decoded, half open (art_window) */
    char *sort[6];      /* the sort icon's row (take_sort), its fields in the shown reply */
    int field;          /* the box open is field row field - 1's; 0, a search's */
    int up;             /* the app has answered this page since its last start (got, revive) */
    /* a cover list's rows with a cover's room (art_tall), a bit each, the rest plain rows; and the
     * uris with a cover, hashed: art_uris of them, -1 past ART_URIS */
    unsigned tall[(ADDON_PAGES * ADDON_ROWS + 31) / 32], art_uri[ART_URIS];
    int art_uris;
} pg __attribute__((section(".scratch")));

static void qr_open(const char *state, const char *title);
static app_t *app(void) { return &ap.a[pg.a]; }
static lv_t *top(void) { return &pg.lv[pg.depth - 1]; }
static const char *cell(int i, int k) { return pg.f[4 + 6 * i + k]; }

static void fetch(lv_t *l) {
    pg.act = 0;
    pg.paging = 0;
    req_send(app()->browse, l->op, l->args);
    l->id = req.id;
}

/* Row i's action op sent with its context, the one in flight dropped (its row's own text back).
 * go() sends none while one is in flight: the app has usually done it, and a second would drop its
 * reply, so a toggle pressed twice undid itself. */
static void busy_row(int on);
static void action(int i, const char *op, const char *ctx) {
    char a[sizeof top()->args] = "";
    if (ctx[0] && !spot_put(a, sizeof a, ctx)) return;
    busy_row(0);
    tk_snprintf(pg.aop, sizeof pg.aop, "%s", op);
    req_send(app()->browse, op, a);
    pg.act = 1, pg.arow = i, pg.busy = 0, pg.acted = time_now_ms();
}

static int clicked(void *ctx, event_t *event);

/* Whether row i opens a page (go()): a list (a sort row left as a row is one), the phone remote's
 * QR page, a folder on the card or a source's Now Playing. Its row has a chevron. */
static int opens(int i) {
    const char *kind = cell(i, 0), *uri = cell(i, 1);
    return !strcmp(kind, "list") || !strcmp(kind, "sort") || !strcmp(kind, "remote") ||
           (!strcmp(kind, "local") && *uri && uri[strlen(uri) - 1] == '/') ||
           (!strcmp(kind, "nowplaying") && app()->source);
}

/* Whether the app may be running, so a Stop row can end it; never for one whose q2app says stop=0,
 * whose error page ends in Cancel instead. */
static int stoppable(void) {
    return !app()->nostop && (app()->launched || app()->restart || !access(app()->pid, 0));
}

static void stop_row(int i) {
    char t[128];
    tk_snprintf(t, sizeof t, tr("Stop %s"), app()->name);
    page_row_detail(pg.view, i, t, 0, clicked);
}

static int progress_h(void) {
    return theme()->painter[PAINT_SCRUB] == SCRUB_ROWS ? PROGRESS_GLOSS : PROGRESS_H;
}

/* A progress row's bar's permille, clamped to 0 to 1000 for addon_paint. */
static void set_pml(widget_t *bar, long permille) {
    widget_set_prop_int(bar, "_pml", permille < 0 ? 0 : permille > 1000 ? 1000 : (int)permille);
}

/* A progress row: page_row_detail's item re-dressed, its title and subtitle in the caption's box
 * (the theme's: an empty detail has moved the label), left and right on one line, over a bar
 * centred in the detail's, which addon_paint fills from the left: its _pml prop, permille, clamped
 * to 0 to 1000 (set_pml); strtol saturates what overflows, which atoi leaves undefined. */
static void progress_row(widget_t *item, long permille) {
    const theme_t *T = theme();
    widget_t *t = widget_get_child(item, 0), *s = widget_get_child(item, 1);
    int x = I(t, W_X), w = I(t, W_W), h = T->page_cap_h;
    int y = T->page_cap_y + (I(item, W_H) - page_h(64)) / 2; /* a cover list's rows are taller */
    int dx = I(s, W_X), dy = I(s, W_Y), dw = I(s, W_W), dh = I(s, W_H);
    widget_move_resize(t, x, y, w * 3 / 5, h);
    widget_use_style(s, "s_scrlabel_white20r"); /* the style drops the detail's size and grey */
    widget_set_prop_int(s, "style:normal:font_size", 16);
    widget_set_prop_int(s, "style:normal:text_color", (int)SPOT_GREY);
    widget_set_prop_int(s, "_font", -1); /* and its face */
    theme_font(s, ROLE_META, FONT_ROW);
    widget_move_resize(s, x + w * 3 / 5, y, w - w * 3 / 5, h);
    int bh = progress_h();
    widget_t *bar = widget_factory_create_widget(widget_factory(), "view", item, dx,
                                                 dy + (dh - bh) / 2, dw, bh);
    set_pml(bar, permille);
}

static unsigned uri_hash(int i) {
    return hash_bytes(FNV_SEED, (const unsigned char *)cell(i, 1), strlen(cell(i, 1)));
}

/* Row i's cover's file:// URL written to out (ART_URL bytes); no file is touched. */
static void art_url(int i, char *out) {
    unsigned key = hash_bytes(uri_hash(i), (const unsigned char *)"\t", 1);
    key = hash_bytes(key, (const unsigned char *)cell(i, 4), strlen(cell(i, 4)));
    tk_snprintf(out, ART_URL, "file:///tmp/q2-%s.art/%08x.jpg", app()->id, key);
}

/* Row i's cover, its URL in out (art_url); whether the file is there, with a known size of no more
 * than ART_MAX px either way. */
static int art_file(int i, char *out) {
    int w = 0, h = 0;
    art_url(i, out);
    return picture_size(out + 7, &w, &h) && w && h && w <= ART_MAX && h <= ART_MAX;
}

/* Rows from.. to's covers, decoded or not, let go of the image manager. */
static void art_unload(int from, int to) {
    char url[ART_URL];
    for (; from < to; ++from) {
        art_url(from, url);
        image_manager_unload_bitmap_by_name(image_manager(), url);
    }
}

/* The range (art_window) unloaded and emptied; pg.f still names its rows. */
static void art_forget(void) {
    art_unload(pg.art_lo, pg.art_hi);
    pg.art_lo = pg.art_hi = 0;
}

/* The shown reply let go, and any page it waits for; its covers leave the image manager while
 * pg.f still names their rows, whether or not the files are still there. The rows painted since
 * the last tick count too. */
static void art_window(void);
static void drop(void) {
    art_window();
    art_forget();
    while (pg.pages) free(pg.buf[--pg.pages]);
    pg.paging = 0;
}

/* The list's own arguments in a (n bytes), and cursor c as Q2SPOT/1's last, none for an empty c (a
 * page row's for the list's start); 0 when they don't fit. */
static int cursor_args(const lv_t *l, char *a, unsigned n, const char *c) {
    tk_snprintf(a, n, "%.*s", (int)l->base, l->args);
    return !c[0] || spot_put(a, n, c);
}

/* The level's next page asked for, as More… would, its reply appended by got(). */
static void page_next(lv_t *l) {
    char a[sizeof l->args] = "";
    pg.act = 0;
    if ((pg.paging = cursor_args(l, a, sizeof a, pg.f[3])))
        req_send(app()->browse, l->op, a), l->id = req.id;
}

static int is_tall(int i) { return i < ADDON_PAGES * ADDON_ROWS && pg.tall[i / 32] >> i % 32 & 1; }

/* One bit per row for this build only: layout and drawing use the same header read. A live
 * refresh counts afresh. A progress row forces a plain list unless already appending to one
 * drawn with covers. */
typedef unsigned covers_t[(ADDON_PAGES * ADDON_ROWS + 31) / 32];
static int art_rows(int from, int count, unsigned *covers) {
    char url[ART_URL];
    int art = 0;
    for (int i = from; i < count; ++i) {
        if (!from && !strcmp(cell(i, 0), "progress")) return 0;
        if (!art_file(i, url)) continue;
        if (covers) covers[i / 32] |= 1u << i % 32;
        ++art;
    }
    return art;
}

/* Which rows from from to count of a cover list have a cover's room (pg.tall): a row with a cover,
 * and one without whose uri a row with a cover has, so a song whose cover is missing lines up with
 * the rest; from 0 starts the list again, a later page (append) adds its rows. Past ART_URIS such
 * uris, every row from there. */
static void art_tall(int from, int count, const unsigned *covers) {
    if (count > ADDON_PAGES * ADDON_ROWS) count = ADDON_PAGES * ADDON_ROWS;
    if (!from) memset(pg.tall, 0, sizeof pg.tall), pg.art_uris = 0;
    for (int i = from; i < count && pg.art_uris >= 0; ++i) {
        if (!(covers[i / 32] >> i % 32 & 1)) continue;
        unsigned h = uri_hash(i);
        int k = 0;
        while (k < pg.art_uris && pg.art_uri[k] != h) ++k;
        if (k == pg.art_uris) pg.art_uris = k < ART_URIS ? (pg.art_uri[k] = h, k + 1) : -1;
    }
    for (int i = from; i < count; ++i) {
        unsigned h = uri_hash(i);
        int tall = pg.art_uris < 0;
        for (int k = 0; k < pg.art_uris && !tall; ++k) tall = pg.art_uri[k] == h;
        if (tall) pg.tall[i / 32] |= 1u << i % 32;
    }
}

/* Row i's top in the list, its rows before it each a plain row's height or, tall, ART_ROW_H. */
static int row_top(int i) {
    int tall = 0;
    for (int k = 0; k < i; ++k) tall += is_tall(k);
    return i * page_h(64) + tall * (ART_ROW_H - page_h(64));
}

/* The row under y, the list's content from its top, of n rows: clamped to 0 to n - 1. */
static int row_at(int y, int n) {
    int lo = 0, hi = n - 1;
    while (lo < hi) {
        int mid = (lo + hi + 1) / 2;
        if (row_top(mid) <= y)
            lo = mid;
        else
            hi = mid - 1;
    }
    return lo > 0 ? lo : 0;
}

/* A cover list's n rows each its own height: the list_view's item_height, which stock's layout
 * forces on every row, cleared, and a short list shrunk to its rows, as page_list shrinks one. */
static void rows_fit(int n) {
    int h = row_top(n);
    widget_set_prop_int(P(pg.view, W_PARENT), "item_height", 0);
    if (h < I(pg.view, W_H)) {
        widget_resize(P(pg.view, W_PARENT), I(pg.view, W_W), h);
        widget_resize(pg.view, I(pg.view, W_W), h);
    }
    widget_set_prop_int(pg.view, "virtual_h", h);
}

/* A stock Tidal list row, page_row_detail's item moved over: the cover (url, or room for one when
 * tall) at the theme's left, the theme's label boxes beside it, centred in the row, an empty detail
 * centring the caption, and the chevron when it opens a page; not tall (art_tall), a plain row's
 * height, its text in the covers' column. The image goes before row_into, whose chevron stays the
 * last child (navigation.c into_mark), and is sized after it. */
static widget_t *art_row(int index, const char *caption, const char *detail, const char *url,
                         int into) {
    int x = page_x(), tx = x + ART_PX + 12, w = 375 - x - tx;
    int h = is_tall(index) ? ART_ROW_H : page_h(64), dy = (h - page_h(64)) / 2, y = row_top(index);
    widget_t *item = page_row_detail(pg.view, index, caption, detail, clicked), *img = 0;
    widget_t *t = widget_get_child(item, 0), *s = widget_get_child(item, 1);
    widget_move_resize(item, 0, y, 375, h);
    widget_move_resize(t, tx, *detail ? I(t, W_Y) + dy : 0, w, *detail ? I(t, W_H) : h);
    widget_move_resize(s, tx, I(s, W_Y) + dy, w, I(s, W_H));
    if (url) {
        img = image_create(item, x, (h - ART_PX) / 2, ART_PX, ART_PX);
        image_set_draw_type(img, 4); /* scaled to fit, as Cover Flow's covers */
        image_manager_unload_bitmap_by_name(image_manager(), url); /* a file written since */
        image_base_set_image(img, url);
    }
    if (into) row_into(item, h);
    if (img) widget_move_resize(img, x, (h - ART_PX) / 2, ART_PX, ART_PX);
    return item;
}

/* Row i of the level's list; i == l->n: the trailing row, Loading… while a page is on its way (a
 * press does nothing), else More…. */
static void row(lv_t *l, int i, const unsigned *covers) {
    if (i == l->n) {
        if (l->art)
            art_row(i, pg.paging ? tr("Loading…") : tr("More…"), "", 0, 0);
        else
            page_row_detail(pg.view, i, pg.paging ? tr("Loading…") : tr("More…"), "", clicked);
        return;
    }
    widget_t *item;
    if (l->art) {
        char url[ART_URL];
        int has = covers[i / 32] >> i % 32 & 1;
        if (has) art_url(i, url);
        item = art_row(i, cell(i, 2), cell(i, 3), has ? url : 0, opens(i));
    } else if (!strcmp(cell(i, 0), "switch")) { /* its title and the settings rows' switch */
        item = page_row_detail(pg.view, i, cell(i, 2), "", clicked);
        list_toggle(widget_get_child(item, 0), cell(i, 2), !strcmp(cell(i, 3), "on"));
    } else
        item = (opens(i) ? page_row_detail_into : page_row_detail)(pg.view, i, cell(i, 2),
                                                                   cell(i, 3), clicked);
    if (!strcmp(cell(i, 0), "progress")) progress_row(item, strtol(cell(i, 5), 0, 10));
}

/* Stock never lets a row's decoded cover go (nothing calls image_manager_unload_unused), so one a
 * user scrolled past would stay until the list closes: at most ART_KEEP rows' stay decoded around
 * the list's real scroll position (its yoffset, so wheel, touch and fling alike), others unloaded
 * here, from show(), drop() and the tick; [pg.art_lo, pg.art_hi) names the rows that may be
 * decoded, first widened to all a move crossed since the last tick, so none is left behind, and the
 * cost is the rows crossing, not the list's length. An image draws by name and keeps no bitmap
 * between paints (internals.md Covers), so a row scrolled back loads again and nothing dangles.
 * ponytail: at most ART_KEEP covers (about 1.5 MB at ART_MAX px) plus what a fling paints in one
 * 250 ms tick; a cover scrolled back decodes again on the UI thread, a decode thread if a long
 * fling ever shows its fill-in. */
static void art_window(void) {
    const lv_t *l = top();
    if (!pg.view || !l->art || l->state != K_READY) return;
    int y = widget_get_prop_int(pg.view, "yoffset", 0);
    if (y < 0)
        y = 0; /* a drag past the top: stock's rubber band reads to minus the view's height */
    /* a row either side of the view, which stock paints when it's within 4 px of the edge */
    int first = row_at(y, l->n), last = row_at(y + I(pg.view, W_H) - 1, l->n) + 2;
    if (first) --first;
    if (last > l->n) last = l->n;
    if (first > last) first = last;
    int lo = (first + last - ART_KEEP) / 2;
    if (lo > l->n - ART_KEEP) lo = l->n - ART_KEEP;
    if (lo < 0) lo = 0;
    int hi = lo + ART_KEEP < l->n ? lo + ART_KEEP : l->n;
    int a = pg.art_lo < pg.art_hi && pg.art_lo < first ? pg.art_lo : first;
    int b = pg.art_lo < pg.art_hi && pg.art_hi > last ? pg.art_hi : last;
    art_unload(a, b < lo ? b : lo);
    art_unload(a > hi ? a : hi, b);
    pg.art_lo = a > lo ? a : lo;
    pg.art_hi = b < hi ? b : hi;
}

static void show(void);

/* The first of reply f's *n rows out, the rest up one, if it is of this kind and not the sole row.
 */
static int take_row(char **f, int *n, const char *kind) {
    if (*n < 2 || strcmp(f[4], kind)) return 0;
    for (int i = 4; i < 4 + 6 * (*n - 1); ++i) f[i] = f[i + 6];
    --*n;
    return 1;
}

/* A first row of kind search leaves the list for a search icon at the title bar's right, as
 * Tidal's navbar has (s_img_search), where the theme has a title bar; under one without (the name
 * in the status bar) the row stays, as does a sole row, which would leave an empty list. The row's
 * title and subtitle aren't shown: the box's tips are the app's. Whether it did, from reply f's *n
 * rows. */
static int take_find(char **f, int *n) { return theme()->page_title_h && take_row(f, n, "search"); }

/* After a taken search, a first row of kind sort leaves the list too, for a sort icon left of the
 * search icon, its fields kept (pg.sort) for the tap, which opens it as a list row's press does.
 * A sole row stays, as a sole search. Whether it did, from reply f's *n rows. */
static int take_sort(char **f, int *n) {
    memcpy(pg.sort, f + 4, sizeof pg.sort); /* read only where l->sort says it was taken */
    return take_row(f, n, "sort");
}

static int bar_tapped(void *ctx, event_t *event);

/* A 50 px image at x in the title bar, h high from y, in stock style s: clickable (an image sends
 * no click unless it is, as Tidal's img_search), a tap queueing code. */
static void bar_icon(int x, int y, int h, const char *s, int code) {
    widget_t *icon = image_create(pg.page, x, y, 50, h);
    widget_use_style(icon, s);
    widget_set_prop_int(icon, "clickable", 1);
    widget_on(icon, EVT_CLICK, bar_tapped, (void *)(long)code);
}

/* The search icon at the title bar's right, and the sort icon left of it when the level has one,
 * both in the same place on every such page. The title stays centred on the screen, in a box that
 * ends where the first icon's ink starts (the glass's box alone, 73 to 302, as before), so a longer
 * one scrolls clear of them.
 * ponytail: taps only, so the wheel and buttons don't reach search or sort on such a list; a key
 * bound to G_FIND or G_SORT if that is ever asked for. */
#define FIND_X                                                                                     \
    302 /* the rows' list_into chevron's box (row_into), so the icon lines up with them */
/* The sort icon's box: midway, by ink, between a centred 150 px title (a section's "Newly Added
 * 1/5" at 20 px, which ends at 262) and the glass. Stock's 50 px images (V1.39 images/xx, alpha
 * > 0): navbar_search's ink is columns 15 to 35, so 317 to 337 at FIND_X; song_order's
 * (s_img_order_navbar, the Sort of stock's Songs page) is columns 15 to 34, so 280 to 299 here:
 * 17 px after such a title's end and 17 px before the glass. */
#define SORT_X 265
#define TITLE_END (SORT_X + 15) /* 280: the sort's ink */
static void find_icon(int sort) {
    widget_t *title = widget_get_child(pg.page, 0);
    int h = I(title, W_H), end = sort ? TITLE_END : FIND_X;
    widget_move_resize(title, 375 - end, 0, 2 * end - 375,
                       h); /* centred: 95 to 280, or 73 to 302 */
    /* stock's sort style draws its image from the box's top left (draw type 0), where the glass's
     * centres it: a 50 px box centred on the title puts both at the same height. Made first: its
     * box overlaps the glass's (302 to 315), and a tap goes to the last child made, so the glass
     * keeps all of its own */
    if (sort) bar_icon(SORT_X, (h - 50) / 2, 50, "s_img_order_navbar", G_SORT);
    bar_icon(FIND_X, 0, h, "s_img_search", G_FIND);
}

/* Rows from.. added to the shown list in place of its trailing row, the rest left as they are;
 * ringnav_select gives ringnav the new count, so it keeps the selection and the scroll. A reload's
 * row (l->sel) is selected once its page is there, unless the user moved off the trailing row; once
 * reached or left it is the selection, so no later page moves it.
 * ponytail: the new count makes ringnav drop a spin's speed-up and big letter (load) at each page;
 * a ringnav call that grows a list in place would keep them while pages arrive. */
static void append(lv_t *l, int from) {
    if (!pg.view) return; /* the search box over it: show() draws them all when it closes */
    int cur = widget_get_prop_int(pg.view, "_ringnav_index", 0), n = l->n + (pg.f[3][0] != 0);
    if (cur == from && l->sel > from) cur = l->sel;
    if (n && cur >= n) cur = n - 1; /* past an empty last page: its last row */
    if (cur < n - 1 || !pg.paging || l->sel < cur) l->sel = cur; /* unless still on its way */
    if (row_top(from + 1) <= I(pg.view, W_H)) { /* page_list shrank a short first page: rebuilt */
        show();
        return;
    }
    widget_destroy(widget_get_child(pg.view, (unsigned)from));
    covers_t covers = { 0 };
    if (l->art) {
        art_rows(from, l->n, covers);
        art_tall(from, l->n, covers);
    }
    for (int i = from; i < n; ++i) row(l, i, covers);
    widget_set_prop_int(pg.view, "virtual_h", row_top(n));
    ringnav_select(pg.view, cur, n);
}

/* A live level's new reply g (n rows) has the shown list's rows: as many, on one page, each of the
 * same kind, uri and context (so a press queued on one still does what it did) and with a detail
 * where it had one, More… shown or not as before, and as many covers. The shown reply's kinds, uris
 * and contexts are the new one's by then, so art_rows' answer is the new one's.
 * ponytail: covers are counted, not compared, so a cover swapped for another in one reply stays
 * until the next rebuild; a key per row if apps do that. */
static int same_rows(const lv_t *l, char **g, int n) {
    if (!pg.view || n != l->n || pg.pages != 1 || !g[3][0] != !pg.f[3][0]) return 0;
    for (int i = 0; i < n; ++i) {
        char **r = g + 4 + 6 * i;
        if (strcmp(r[0], cell(i, 0)) || strcmp(r[1], cell(i, 1)) || strcmp(r[4], cell(i, 4)) ||
            !r[3][0] != !cell(i, 3)[0])
            return 0;
    }
    return art_rows(0, n, 0) == l->art;
}

/* Row item's label w, its title (k 2) or detail (3), says s, from its left in the face it needs;
 * a new title's marquee starts again at the next paint. */
static void retext(widget_t *item, widget_t *w, unsigned k, const char *s) {
    widget_set_text_utf8(w, s);
    theme_font(w, k == 2 ? ROLE_TALL : ROLE_META, FONT_ROW);
    widget_set_prop_int(w, "xoffset", 0);
    if (k == 2) marq_restart(item);
}

/* The shown rows' texts and progress bars written from the level's reply in place: a refresh that
 * only moves a percentage leaves the other rows, the selection and a long title's marquee as they
 * are, where a rebuild would start them over. A row's labels are its title then its detail, in
 * row()'s roles however it was dressed; one is set only when its text changed, read as UTF-8 (its
 * "text" prop is a wide string, which widget_get_prop_str doesn't return). A changed text starts
 * from its left, in the face it needs, and the selected row's new title has its marquee again at
 * the next paint (paint_selection), for its own width; a changed detail leaves the title's alone.
 */
static void relabel(const lv_t *l) {
    for (int i = 0; i < l->n; ++i) {
        widget_t *item = widget_get_child(pg.view, (unsigned)i);
        if (!strcmp(cell(i, 0), "switch")) { /* its state is the switch's, never text (row()) */
            void *t = widget_get_child(item, 0);
            if (text_differs(t, cell(i, 2))) retext(item, t, 2, cell(i, 2));
            list_toggle(t, cell(i, 2), !strcmp(cell(i, 3), "on"));
            continue;
        }
        for (unsigned c = 0, k = 2, m = widget_count_children(item); c < m; ++c) {
            widget_t *w = widget_get_child(item, c);
            if (!tk_strcmp(widget_get_type(w), "hscroll_label")) {
                if (text_differs(w, cell(i, k))) retext(item, w, k, cell(i, k));
                ++k;
            } else if (widget_get_prop_int(w, "_pml", -1) >= 0) { /* a progress row's bar */
                set_pml(w, strtol(cell(i, 5), 0, 10));
                widget_invalidate_force(w, 0);
            }
        }
    }
}

/* The action's row says Working… (on) or its own text again, as the App Store's rows say
 * Installing…: its detail, or its title when it has none (an empty detail's label is under the
 * centred title). Its first two children are its labels (page_row_detail, art_row). */
static void busy_row(int on) {
    lv_t *l = top();
    int i = pg.arow;
    if (on == pg.busy || !pg.view || l->state != K_READY || i >= l->n) return;
    int k = 2 + (!!cell(i, 3)[0] && strcmp(cell(i, 0), "switch")); /* a switch's is its state */
    widget_t *item = widget_get_child(pg.view, (unsigned)i);
    retext(item, widget_get_child(item, (unsigned)k - 2), (unsigned)k,
           on ? tr("Working…") : cell(i, k));
    pg.busy = on;
}

/* The top level: its rows, or what it waits for. */
static void show(void) {
    lv_t *l = top();
    int n = 0;
    /* a queued click names a row of the old list, so any rebuild drops it. ponytail: a short first
     * page that append() rebuilds drops it too, row kept or not; match the row by identity in go()
     * if that is ever pressed for. */
    if (pg.next == G_ROW) stop_timer(&pg.go);
    pg.view = pg.edit = 0;
    pg.busy = 0; /* new rows, their own texts: the tick says Working… again */
    if (l->state == K_LOAD && !((req.running || req.done) && !pg.act && req.id == l->id)) fetch(l);
    if (l->state == K_LOAD || l->state == K_WAIT) {
        char t[128];
        tk_snprintf(t, sizeof t, tr("Starting %s…"), app()->name);
        if (!l->since) l->since = time_now_ms() | 1;
        l->slow = (int)(time_now_ms() - l->since) >= SLOW_MS && stoppable(); /* since: now + 1 */
        widget_t *v = page_list(pg.page, pg.page, 0, l->state == K_WAIT ? t : tr("Loading…"),
                                n = l->slow, 48);
        if (n) pg.view = v, stop_row(0);
    } else if (l->state == K_ERROR) {
        n = 1 + (app()->nostop || stoppable());
        pg.view = page_list(pg.page, pg.page, 0, l->note, n, 48);
        page_row_detail(pg.view, 0,
                        l->retry ? tr("Retry") : tr("Install it again in Library → App Store"), 0,
                        clicked);
        if (app()->nostop)
            page_row_detail(pg.view, 1, tr("Cancel"), 0, clicked);
        else if (n > 1)
            stop_row(1);
        page_push(pg.view, pg.moved), pg.moved = 0;
    } else {
        /* ponytail: the first page decides, as pages appended later (append) keep this drawing's
         * choice and Back or an action reloads from the first page; a list rebuilt whole with all
         * its pages there (a short first page, the search box closing) counts them */
        art_forget(); /* the rows are built anew: nothing of theirs decoded yet */
        covers_t covers = { 0 };
        l->art = art_rows(0, l->n, covers);
        art_tall(0, l->art ? l->n : 0, covers);
        pg.view = page_list(pg.page, pg.page, 0, l->title, n = l->n + (pg.f[3][0] != 0),
                            l->art ? ART_ROW_H : 64);
        for (int i = 0; i < n; ++i) row(l, i, covers);
        if (l->art) rows_fit(n);
        if (l->find) find_icon(l->sort);
        page_push(pg.view, pg.moved), pg.moved = 0;
    }
    if (n) ringnav_select(pg.view, l->state == K_ERROR ? 0 : l->sel < n ? l->sel : n - 1, n);
    art_window();
}

/* What a row is, whatever it says: FNV-1a over its kind, uri and context, each with its end. */
static unsigned row_key(int i) {
    unsigned key = hash_bytes(FNV_SEED, (const unsigned char *)cell(i, 0), strlen(cell(i, 0)) + 1);
    key = hash_bytes(key, (const unsigned char *)cell(i, 1), strlen(cell(i, 1)) + 1);
    return hash_bytes(key, (const unsigned char *)cell(i, 4), strlen(cell(i, 4)) + 1);
}

/* The selected row kept, from a page showing the level's own rows (not an error or a wait's), or
 * from its covers' centre while they are up over it: its index, and what it is while the shown
 * reply still says (the trailing row is nothing). */
static void keep_sel(void) {
    lv_t *l = top();
    int c = coverflow_app_row();
    if (!pg.view || l->state != K_READY) return;
    l->sel = c >= 0 ? c : widget_get_prop_int(pg.view, "_ringnav_index", 0);
    l->key = (unsigned)l->sel < (unsigned)l->n ? row_key(l->sel) : 0;
}

/* got's, a reply's rows in the place of the level's: the row keep_sel kept is selected where it is
 * now. Its index stays when the row there is still that one (so of two equal rows, the one that
 * was selected); else it is the first row equal to it, and with none the index as it was. An index
 * past this page of a list with more to come is left to append.
 * ponytail: a hash, so one row in four thousand million is taken for another's. */
static void find_sel(lv_t *l) {
    if (!l->key || (l->sel < l->n ? row_key(l->sel) == l->key : pg.f[3][0] != 0)) return;
    for (int i = 0; i < l->n; ++i)
        if (row_key(i) == l->key) {
            l->sel = i;
            return;
        }
}

/* A screen row's run has ended (game_poll), slot its app's: that app's page, if it is the one open,
 * has its top level asked again, so the app can show what the run changed: a live level in place,
 * as after an action's reply (got), any other reloaded from its first page, its selected row kept.
 * An action the run outlasted gives way, its row's own text back, as for action(). A live level is
 * not asked while the run is in front (tick), so this is its ask. */
static void screen_back(int slot) {
    if (!pg.page || pg.a != slot) return;
    lv_t *l = top();
    busy_row(0);
    keep_sel();
    if (l->state == K_READY && l->live)
        fetch(l);
    else /* a next page on its way is not the level's first */
        req_cancel(), l->state = K_LOAD, show();
}

/* A level over the top one, which lets its reply go (Back asks for it again); base: args' bytes
 * that name its list, before a More…'s cursor. */
static void push(const char *op, const char *args, unsigned base, const char *title) {
    lv_t next = { 0 };
    tk_snprintf(next.op, sizeof next.op, "%s", op);
    tk_snprintf(next.args, sizeof next.args, "%s", args);
    tk_snprintf(next.title, sizeof next.title, "%s", title);
    next.base = base < sizeof next.args ? base : 0;
    keep_sel();
    if (pg.depth == ADDON_DEPTH) { /* the oldest past the base forgotten */
        for (int i = 1; i < ADDON_DEPTH - 1; ++i) pg.lv[i] = pg.lv[i + 1];
        --pg.depth;
    }
    lv_t *l = top();
    drop();
    l->n = 0, l->state = K_LOAD;
    pg.lv[pg.depth++] = next;
    pg.moved = 1;
    show();
}

/* ponytail: Back pages the level below again from its first page, where keeping a paged level's
 * replies under a pushed one would spare it. */
static void pop(void) {
    req_cancel();
    drop();
    --pg.depth;
    top()->state = K_LOAD;
    pg.moved = -1;
    show();
}

/* Section i shown as the first level: its op asked, its list sliding in from dir's side (1 from the
 * right, as the next; -1 from the left; 0 in place), the one it replaces keeping its selected row.
 * With two or more the title has the position, Albums 2/3. */
static void sec_open(int i, int dir) {
    lv_t *l = &pg.lv[0];
    req_cancel();
    keep_sel();
    pg.sec[pg.cur].sel = l->sel;
    drop();
    pg.cur = (signed char)i;
    *l = pg.sec[i]; /* K_LOAD */
    if (pg.nsec > 1)
        tk_snprintf(l->title, sizeof l->title, "%s %d/%d", pg.sec[i].title, i + 1, pg.nsec);
    pg.moved = (signed char)dir;
    show();
}

/* A page row's press: the top level's list from cursor c, in the level's place, so Back leaves the
 * list instead of stepping back through its pages; dir: 1 a later page, -1 an earlier one. */
static void page_to(lv_t *l, const char *c, int dir) {
    char a[sizeof l->args] = "";
    if (!cursor_args(l, a, sizeof a, c)) return;
    /* the first content row: past Previous page, and past a Search and a Sort row kept as rows */
    int first = !strcmp(cell(0, 0), "search");
    first += first < l->n && !strcmp(cell(first, 0), "sort");
    ++first;
    req_cancel();
    drop();
    memcpy(l->args, a, sizeof a);
    l->n = 0, l->state = K_LOAD;
    l->key = 0;                         /* its own choice of row, not the one kept */
    l->sel = dir > 0 ? first : 1 << 20; /* show() clamps it to the last row */
    pg.moved = (signed char)dir;
    show();
}

/* The first level's reply saying "sections": its list rows (n of g's) become the sections, and the
 * first opens. 0 when it has none to take. */
static int sec_take(char **g, int n) {
    if (!pg.sec && !(pg.sec = calloc(ADDON_SECTIONS, sizeof *pg.sec))) return 0;
    int k = 0;
    for (int i = 0; i < n && k < ADDON_SECTIONS; ++i) {
        char **c = g + 4 + 6 * i;
        if (strcmp(c[0], "list") || !c[1][0]) continue;
        lv_t *s = &pg.sec[k];
        tk_snprintf(s->op, sizeof s->op, "%s", c[1]);
        tk_snprintf(s->title, sizeof s->title, "%s", c[2]);
        s->args[0] = 0;
        if (c[4][0] && !spot_put(s->args, sizeof s->args, c[4])) continue; /* too long: left out */
        s->base = strlen(s->args);
        ++k;
    }
    if (!k) return 0;
    pg.nsec = (signed char)k;
    sec_open(0, 0);
    return 1;
}

/* got's: a level's request found no socket, long after the app's start. An app that has answered
 * this page and has since ended itself (idle: its loop gone) starts again as page_at starts it; 1
 * when it did, and the level waits as for that start. Once: only a reply sets pg.up again, so an
 * app that doesn't come up shows its error page, as does one that never answered, one whose loop
 * still runs (Retry's restart), one USB storage starts again (relaunch) and one the App Store has
 * (launch refuses).
 * ponytail: a pid file a dead loop left reads as running, as for addon_wake: the error page, and
 * Retry restarts it; a look at the pid's process would tell.
 * ponytail: why the app ended isn't known, so any end but one this page's stop op asked for reads
 * as an idle one (its web page's stop, an action whose op has another name), and the open page's
 * next level starts it again; a file the app leaves when it was told to end would tell. */
static int revive(void) {
    app_t *a = app();
    int up = pg.up;
    pg.up = 0;
    if (!up || a->relaunch || !startable(a)) return 0;
    launch(a);
    return time_now_ms() - a->launch_at < ADDON_START_MS;
}

static void covers_up(lv_t *l);

/* An action's ok reply "options" (caps word options): its action rows, up to MENU_ROWS, as the hold
 * menu over the page (qm_app, queue_menu.c), titled as the row the action was on; a pick sends that
 * row's uri and context as an action of the same row, so its level is asked again after it. A row
 * of another kind, or whose uri or context doesn't fit, is left out. */
#define MENU_ROWS 6 /* the hold menu's rows with no scrolling (QM_ROWS) */
static struct {
    int n, row; /* its rows, and the level's row they are for */
    char title[128], text[MENU_ROWS][64], op[MENU_ROWS][16], ctx[MENU_ROWS][160];
} mn __attribute__((section(".scratch")));
static void options_open(char **g, int n) {
    mn.n = 0, mn.row = pg.arow;
    tk_snprintf(mn.title, sizeof mn.title, "%s", pg.arow < top()->n ? cell(pg.arow, 2) : "");
    for (int i = 0; i < n && mn.n < MENU_ROWS; ++i) {
        char **r = g + 4 + 6 * i;
        if (strcmp(r[0], "action") || strlen(r[1]) >= sizeof *mn.op ||
            strlen(r[4]) >= sizeof *mn.ctx)
            continue;
        tk_snprintf(mn.text[mn.n], sizeof *mn.text, "%s", r[2]);
        tk_snprintf(mn.op[mn.n], sizeof *mn.op, "%s", r[1]);
        tk_snprintf(mn.ctx[mn.n++], sizeof *mn.ctx, "%s", r[4]);
    }
    if (mn.n) qm_app();
}
/* The menu's row i, 0 past its last; -1 its title. */
const char *addon_menu_text(int i) { return i < 0 ? mn.title : i < mn.n ? mn.text[i] : 0; }
void addon_menu_pick(int i) {
    if (pg.page && i >= 0 && i < mn.n && !pg.act && top()->state == K_READY)
        action(mn.row, mn.op[i], mn.ctx[i]);
}

/* The finished request: an action's toast, or the top level's rows. */
static void got(void) {
    lv_t *l = top();
    char id[12], *g[4 + 6 * ADDON_ROWS], *reply = req.buf, *fit;
    /* its own size, before spot_reply points into it: a full list keeps ADDON_PAGES of them */
    if (req.fail == SPOT_OK && (fit = realloc(reply, req.n + 1))) reply = fit;
    /* The reply's bytes past its id, before spot_reply cuts them: the same as shown, nothing
     * redrawn but a live list whose covers' count moved. */
    unsigned skip = 9, hash = 0;
    while (req.fail == SPOT_OK && skip < req.n && reply[skip] != '\t') ++skip;
    if (req.fail == SPOT_OK && skip < req.n)
        hash = hash_bytes(FNV_SEED, (const unsigned char *)reply + skip, req.n - skip);
    /* an action's reply holds rows only as its options (options_open): malformed otherwise */
    int act = pg.act, n = req.fail == SPOT_OK ? spot_reply(reply, req.n, g, ADDON_ROWS) : -1;
    char **f = g;
    if (act && n > 0 && strcmp(f[2], "options")) n = -1;
    req.buf = 0;
    tk_snprintf(id, sizeof id, "%u", req.id);
    if (n >= 0 && strcmp(f[0], id)) n = -1;
    if (n >= 0) pg.up = 1;
    int ok = n >= 0 && !strcmp(f[1], "ok");
    unsigned now = time_now_ms();
    char why[160];
    tk_snprintf(why, sizeof why,
                req.fail == SPOT_NOSOCK ? tr("%s isn't running") : tr("%s didn't answer"),
                app()->name);
    if (act) busy_row(0); /* before the toast, whose loop can pop the level */
    pg.act = 0;
    if (act && ok && n > 0 && !strcmp(f[2], "options")) { /* a menu of them: nothing changed yet */
        options_open(g, n);
        if (pg.paging) page_next(l); /* the action dropped its request */
        free(reply);
        return;
    }
    /* A source's own Now Playing, or the Q2's for a player app. */
    int np = act && ok && app()->source && !strcmp(f[2], "nowplaying");
    int player = act && ok && app()->player && !strcmp(f[2], "playernow");
    if (act) {
        if (n >= 0 && f[2][0] && !np && !player)
            toast(f[2]);
        else if (!ok)
            toast(why);
        if (!strcmp(pg.aop, "stop"))
            pg.up = 0; /* asked to end: its level's reload starts nothing */
        if (ok && !strcmp(pg.aop, "stop")) {
            app()->launched = app()->hold = app()->wifi_hold = 0;
            app()->wifi_off = app()->wifi | app()->bt;
            navigator_back();
        } else if (pg.edit && !np && !player) { /* the box stays over its rows, asked again after */
            l->live = 1, l->hash = 0, pg.again = now;
        } else if (ok && l == top() && l->state == K_READY && l->live)
            keep_sel(), fetch(l); /* a live level stays shown, asked again now: no Loading… page */
        else
            keep_sel(), l->state = K_LOAD, show(); /* the level as the action left it */
        if (np) source_open((int)(app() - ap.a), app()->name);
        if (player && pg.up && !pg.leave && queue_loaded()) {
            widget_t *front = window_manager_get_top_window(window_manager());
            if (front == pg.page || coverflow_app_at(front) >= 0) {
                /* The play can move a paged list's start. Take the new covers reply's centre. */
                if (l->covers) l->key = 0;
                show_player();
            }
        }
        /* NOLINTNEXTLINE(bugprone-branch-clone): empty as sections' is: a stale reply is dropped */
    } else if (l->id != req.id) {
    } else if (pg.paging) { /* a next page appended, or the list ends at More… (rows kept) */
        int from = l->n;
        pg.paging = 0;
        if (ok) {
            pg.buf[pg.pages++] = reply, reply = 0;
            memcpy(pg.f + 4 + 6 * from, g + 4, 6 * (unsigned)n * sizeof *g);
            pg.f[3] = g[3], l->n += n;
            if ((!strcmp(g[2], "pages") || l->covers) && g[3][0] && pg.pages < ADDON_PAGES)
                page_next(l);
        }
        append(l, from);
        covers_up(l);
    } else if (req.fail == SPOT_NOSOCK &&
               !req.field && /* a field's text: its error, never resent */
               (app()->restart || now - app()->launch_at < ADDON_START_MS || revive())) {
        if (l->state != K_WAIT && l->state != K_READY) l->state = K_WAIT, show();
        pg.again = now + 500;
    } else if (ok && pg.depth == 1 && !pg.nsec && !strcmp(f[2], "sections") && sec_take(g, n)) {
        /* sections: the first asked for (sec_open); this reply's rows were their names. Taken once:
         * a section that answers "sections" too is a plain list, not asked for again and again */
    } else if (!ok) {
        l->state = K_ERROR;
        l->retry = 1;
        l->nosock = req.fail == SPOT_NOSOCK;
        l->since = l->slow = 0;
        tk_snprintf(l->note, sizeof l->note, "%s",
                    req.fail != SPOT_NOSOCK && n >= 0 && f[2][0] ? f[2] : why);
        show();
        covers_up(l); /* covers over it close for the error */
    } else {
        l->since = l->slow = 0;
        l->live = !strcmp(f[2], "refresh");
        /* "covers <row>" (caps word coverat) chooses the first centre, even when a live
         * list was waiting for the covers. Later replies keep the selected cover. */
        int was_covers = l->covers;
        l->covers = !strncmp(f[2], "covers", 6) && (!f[2][6] || f[2][6] == ' ');
        int at = l->covers && f[2][6] ? (int)strtol(f[2] + 7, 0, 10) : -1;
        pg.again = now + ADDON_LIVE_MS;
        if (l->state != K_READY || hash != l->hash) {
            int find = take_find(g, &n), sort = find && take_sort(g, &n);
            int same = l->state == K_READY && l->live && find == l->find && sort == l->sort &&
                       same_rows(l, g, n);
            keep_sel();
            if (at >= 0 && (!was_covers || !l->key)) l->key = 0, l->sel = at;
            if (same)
                free(pg.buf[0]); /* same_rows: its one page, and the covers stay drawn */
            else
                drop();
            pg.buf[0] = reply, pg.pages = 1, reply = 0;
            memcpy(pg.f, f, sizeof g); /* pg.f holds ADDON_PAGES replies' rows, g one's */
            l->n = n;
            l->find = find;
            l->sort = sort;
            l->hash = hash;
            l->state = K_READY;
            /* an app opts in; older ones' lists keep More… */
            if ((!strcmp(f[2], "pages") || l->covers) && f[3][0]) page_next(l);
            if (same)
                relabel(l); /* only texts and bars moved: the rows stay */
            else
                find_sel(l), show(), covers_up(l);
        } else if (l->live && pg.view && pg.pages == 1 && art_rows(0, l->n, 0) != l->art)
            /* the shown reply again, and a cover's file came or went since the list was drawn (an
             * app that fetches art after it answers): drawn again, its row kept.
             * ponytail: a header read, or a failed open, per row every ADDON_LIVE_MS a live list
             * is on show; and one with More…'s pages is not counted (l->art is its first page's),
             * so a cover that comes late there waits for the next rebuild: count at append if
             * apps page live lists. */
            keep_sel(), show();
        if (pg.code) /* turned on by its row: its address at once, the menu behind it */
            pg.code = 0, qr_open(app()->state, app()->name);
    }
    free(reply);
}

static int go(const void *unused);
static int leave(const void *unused);

static void later(int next, int arg) {
    pg.next = next, pg.arg = arg;
    if (pg.page) rearm(&pg.go, go, 0); /* not once closed: the box's blur can come after */
}

/* A level whose reply said "covers" (caps word covers), once all its pages are in: Cover Flow over
 * the list (coverflow_app), each row a cover, centred on the level's selected row. Covers already
 * up over the page, after an action from them, are drawn again with the new rows, on the row
 * keep_sel kept; a level that no longer says covers, or no longer shows its rows, closes them.
 * Centre there is the row's press, Return the page's (addon_cover_press); the Play/Pause hold the
 * row's (addon_hold). */
static void covers_up(lv_t *l) {
    int up = coverflow_app_row() >= 0; /* whatever is over them: its options' menu closing */
    if (l != top() || pg.paging ||
        (!up && window_manager_get_top_window(window_manager()) != pg.page))
        return;
    coverflow_app(l->covers && l->state == K_READY ? l->n : 0, l->sel);
}
const char *addon_cover_text(unsigned i, int sub) {
    return pg.page && pg.f && i < (unsigned)top()->n ? cell((int)i, sub ? 3 : 2) : "";
}
/* Row i's picture for its cover: art_url's file, at most COVER_MAX px either way (Cover Flow's
 * own size; a cover that isn't square is fitted in, keeping its shape). */
int addon_cover_art(unsigned i, char *url) {
    int w = 0, h = 0;
    if (!pg.page || !pg.f || i >= (unsigned)top()->n) return 0;
    art_url((int)i, url);
    return picture_size(url + 7, &w, &h) && w && h && w <= COVER_MAX && h <= COVER_MAX;
}
/* Centre on the covers' row i (coverflow.c app_pressed), as the row's click, or Return (-1), the
 * page's. An action row's press keeps the covers up, its level asked again drawing them anew
 * (covers_up): 1. On a quick Return from Now Playing the old covers can still be up while their
 * new rows load. Ignore presses on them. Other rows and Return close the covers: 0, as with no
 * page under them. */
int addon_cover_press(int i) {
    if (!pg.page) return 0;
    lv_t *l = top();
    if (i < 0)
        rearm(&pg.leave, leave, 0);
    else if (pg.paging || (l->state == K_LOAD && !l->slow))
        return 1;
    else if (l->state == K_READY) {
        later(G_ROW, i);
        return i < l->n && !strcmp(cell(i, 0), "action");
    }
    return 0;
}

static int clicked(void *ctx, event_t *event) {
    /* Loading… does nothing: dropped here, as by go() its page may have put a row at its index */
    if (pg.paging && (int)(long)ctx == top()->n) return 0;
    later(G_ROW, (int)(long)ctx);
    return 0;
}

/* The box's text: one that doesn't fit pg.term whole is let go, cleared, and nothing is sent. Done
 * sends this twice (EVT_IM_ACTION and, for a changed text, EVT_VALUE_CHANGED), so pg.field stays
 * set here (field_sent and search_box clear it) and the toast waits for no pending go: the second
 * call must not toast again or send the cut text.
 *
 * ponytail: stock's widget_get_text_utf8 writes nothing for a text over 255 bytes, which closes
 * silently. */
static int searched(void *ctx, event_t *event) {
    char t[256] = "";
    if (widget_get_text_utf8(pg.edit, t, sizeof t)) t[0] = 0;
    if (strlen(t) >= sizeof pg.term) { /* none of it goes: the box closes, the level stays */
        memset(t, 0, sizeof t);
        if (!pg.go) /* its loop would run the go the first call armed, under this handler */
            toast(pg.field ? tr("Too long") : tr("Search is too long"));
    }
    tk_snprintf(pg.term, sizeof pg.term, "%s", t);
    memset(t, 0, sizeof t);
    later(!pg.term[0] ? G_SHOW : pg.field ? G_FIELD : G_SEARCH, 0);
    return 0;
}

static int search_left(void *ctx, event_t *event) {
    if (!pg.go) later(G_SHOW, 0);
    return 0;
}

/* The page's touches (page_at binds them, before its children see them): a sideways swipe on the
 * first level of an app with sections moves to the next or the previous one, as Pull to search's
 * pull (navigation.c pull_event): once the move is a swipe's, the rows it pressed are told the
 * touch is gone, so the lift clicks nothing, and the moves and the lift are kept from the list. Up
 * and down stay the list's.
 * ponytail: touch only. The wheel moves the selection, as on every list, so the sections past the
 * first are reached by a swipe alone; bind a key here if that is ever asked for. */
static int swipe(void *ctx, event_t *event) {
    int type = I(event, EVENT_TYPE);
    if (type == EVT_POINTER_ABORT || pg.nsec < 2 || pg.depth != 1 || pg.edit) {
        pg.sdown = pg.sclaim = 0;
        return 0;
    }
    int x = I(event, EVENT_X), y = I(event, EVENT_Y);
    if (type == EVT_POINTER_DOWN) {
        pg.sdown = 1, pg.sclaim = 0, pg.sx = x, pg.sy = y;
        return 0;
    }
    if (!pg.sdown) return 0;
    int dx = x - pg.sx, dy = y - pg.sy, ax = dx < 0 ? -dx : dx, ay = dy < 0 ? -dy : dy;
    if (type == EVT_POINTER_UP_BEFORE) {
        /* NOLINTNEXTLINE(bugprone-signed-char-misuse): sclaim is a 0/1 flag */
        int claimed = pg.sclaim;
        pg.sdown = pg.sclaim = 0;
        if (!claimed) return 0;
        if (ax >= SWIPE_PX && ax > ay)
            later(G_SECTION, dx < 0 ? 1 : -1); /* a swipe to the left: the next */
        return 11;                             /* RET_STOP */
    }
    if (type != EVT_POINTER_MOVE_BEFORE) return 0;
    if (!pg.sclaim) {
        if (ay >= SWIPE_CLAIM_PX) { /* the list's: it scrolls */
            pg.sdown = 0;
            return 0;
        }
        if (ax < SWIPE_CLAIM_PX || ax < 2 * ay) return 0;
        unsigned abort_event[12];
        pointer_event_init(abort_event, EVT_POINTER_ABORT, pg.page, pg.sx, pg.sy);
        widget_dispatch_event_to_target_recursive(pg.page, (event_t *)abort_event);
        pg.sdown = pg.sclaim = 1; /* after: the abort comes back here and clears them */
        if (pg.view) list_stop_scroll(pg.view); /* as pull_event: a fling under the claim ends */
    }
    return 11; /* RET_STOP */
}

/* peq_ui.c's T9 edit over the title, its keyboard open: a Search row's press, or its icon's tap
 * (field 0); or field row field - 1's press, its title the box's hint and its position, when set,
 * the text it opens with (caps word fieldtext: a value to edit, such as an address). The text goes
 * in before the handlers, as stock's setter sends EVT_VALUE_CHANGED at once (0x62aff4), and stays
 * unselected, the caret at its end (0x62afd8): stock's focus selects it all (an idle, 0x6263a0),
 * so a key would replace it. */
static void search_box(int field) {
    keep_sel();
    if (!pg.act && !pg.paging) req_cancel(); /* a live level's: its rows would take the box down */
    pg.field = field;
    widget_destroy_children(pg.page), pg.view = 0; /* the box alone */
    pg.edit = edit_create(pg.page);
    /* a field is a sign-in's name, password or address: letters with a Chinese pack (language.c) */
    if (field) widget_set_prop_int(pg.edit, "_ringnav_letters", 1);
    t9_box(pg.page, pg.edit, field ? cell(field - 1, 2) : app()->tips);
    if (field && cell(field - 1, 5)[0]) widget_set_text_utf8(pg.edit, cell(field - 1, 5));
    widget_on(pg.edit, EVT_VALUE_CHANGED, searched, 0);
    widget_on(pg.edit, EVT_IM_ACTION, searched, 0);
    widget_on(pg.edit, EVT_BLUR, search_left, 0);
    widget_set_prop_int(pg.edit, "select_none_when_focused", 1);
    widget_set_focused(pg.edit, 1);
}

/* A title bar icon's tap, ctx its G_ code, on a timer as a row's: what it opens replaces the page
 * the icon is in. */
static int bar_tapped(void *ctx, event_t *event) {
    later((int)(long)ctx, 0);
    return 0;
}

/* A list row's press, or the sort icon's tap: level uri over the top one, its context the
 * argument, titled title. */
static void open_list(const char *uri, const char *ctx, const char *title) {
    char a[sizeof top()->args] = "";
    if (!ctx[0] || spot_put(a, sizeof a, ctx)) push(uri, a, strlen(a), title);
}

/* A field row's text, typed in its box: sent to the row's uri after its context, and the reply
 * taken as the level's own (got), in its place: no level pushed, nothing titled with the text, the
 * level's Loading… page meanwhile and its selected row kept. A failure is the level's error page,
 * whose Retry asks for the level's own op, so the text is never sent again. The text is cleared
 * once it is in the request, which the worker clears once it is sent: a password goes to no title,
 * log or cache. A row no longer a field (a reply landed under the box) sends nothing. */
static void field_sent(lv_t *l) {
    char a[sizeof l->args] = "";
    int i = pg.field - 1;
    pg.field = 0;
    if (l->state == K_READY && i >= 0 && i < l->n && !strcmp(cell(i, 0), "field") &&
        cell(i, 1)[0] && (!cell(i, 4)[0] || spot_put(a, sizeof a, cell(i, 4))) &&
        spot_put(a, sizeof a, pg.term)) {
        req_send(app()->browse, cell(i, 1), a);
        req.field = 1;
        pg.act = 0;
        l->id = req.id;
        drop(); /* after: the uri was the shown reply's */
        l->n = 0, l->state = K_LOAD;
    }
    memset(pg.term, 0, sizeof pg.term);
    memset(a, 0, sizeof a);
    show();
}

/* A row's choice, on a timer: a row's click may not rebuild the list it is in. */
static int go(const void *unused) {
    lv_t *l = top();
    int i = pg.arg;
    char a[sizeof l->args] = "";
    pg.go = 0;
    if (pg.next == G_SHOW)
        show();
    else if (pg.next == G_SECTION) { /* a swipe: the next or previous section, none past the ends */
        int to = pg.cur + i;
        if (pg.depth == 1 && to >= 0 && to < pg.nsec) sec_open(to, i);
    } else if (pg.next == G_FIND) {
        if (l->state == K_READY && l->find) search_box(0);
    } else if (pg.next == G_SORT) { /* the sort icon, opening as its row would */
        if (l->state == K_READY && l->sort) open_list(pg.sort[1], pg.sort[4], pg.sort[2]);
    } else if (pg.next == G_SEARCH) {
        if (spot_put(a, sizeof a, pg.term)) push("search", a, strlen(a), pg.term);
    } else if (pg.next == G_FIELD)
        field_sent(l);
    else if (l->state == K_ERROR && i == 1 && app()->nostop) { /* Cancel, as Return */
        leave(0);
    } else if (l->state == K_ERROR ? i == 1 : l->state != K_READY && l->slow) { /* Stop <name> */
        char t[128];
        tk_snprintf(t, sizeof t, tr("%s stopped"), app()->name);
        app_stop(app(), 0);
        app()->wifi_off = app()->wifi | app()->bt;
        toast(t);
        navigator_back();
    } else if (l->state == K_ERROR) {
        if (l->retry) {
            if (l->nosock && !access(app()->pid, 0)) /* running, its socket gone: started again */
                app_stop(app(), 1);
            else if (!app()->launched || access(app()->pid, 0))
                launch(app());
            l->state = K_LOAD, show();
        }
    } else if (l->state != K_READY) {
    } else if (i == l->n) { /* More…, as a level of its own; Loading… does nothing */
        if (!pg.paging && cursor_args(l, a, sizeof a, pg.f[3]))
            push(l->op, a, l->base, pg.depth == 1 && pg.nsec ? pg.sec[pg.cur].title : l->title);
    } else {
        const char *kind = cell(i, 0), *uri = cell(i, 1), *ctx = cell(i, 4);
        if (!strcmp(kind, "list") || !strcmp(kind, "sort")) /* with remote and a folder: opens() */
            open_list(uri, ctx, cell(i, 2));
        else if (!strcmp(kind, "page"))
            page_to(l, ctx, strcmp(uri, "prev") ? 1 : -1);
        else if ((!strcmp(kind, "action") || !strcmp(kind, "switch")) &&
                 !pg.act) /* one in flight: this press does nothing */
            action(i, uri, ctx);
        else if (!strcmp(kind, "remote"))
            qr_open(app()->state, app()->name);
        else if (!strcmp(kind, "screen")) /* its binary over the whole screen, as a game's row */
            game_start(app(), uri, ctx);
        else if (!strcmp(kind, "nowplaying") && app()->source)
            source_open((int)(app() - ap.a), app()->name);
        else if (!strcmp(kind, "local")) { /* a song, or a folder of them, on the card alone */
            if (card_path(uri)) songs_open(uri, cell(i, 2), !strcmp(ctx, "album"));
        } else if (!strcmp(kind, "search"))
            search_box(0);
        else if (!strcmp(kind, "field"))
            search_box(i + 1);
    }
    return 0;
}

/* The page's timer: a finished request taken; a starting app, or a live level on top, asked
 * again. */
static int tick(const void *unused) {
    lv_t *l = top();
    unsigned now = time_now_ms();
    if (req_done())
        got();
    else if (pg.act && (int)(now - pg.acted) >= BUSY_MS)
        busy_row(1);
    else if ((l->state == K_LOAD || l->state == K_WAIT) && !l->slow && l->since &&
             (int)(now - l->since) >= SLOW_MS && stoppable())
        show();
    else if (!req.running && (int)(now - pg.again) >= 0 && !pg.edit &&
             (l->state == K_WAIT || (l->state == K_READY && l->live && g_backlight_status &&
                                     !addon_game_front() && /* nobody sees it under a run */
                                     window_manager_get_top_window(window_manager()) == pg.page)))
        fetch(l);
    art_window();
    return 8; /* RET_REPEAT */
}

static int leave(const void *unused) {
    pg.leave = 0;
    if (pg.edit) /* the search box emptied, so no search; its blur shuts the keyboard, then the box
                  */
        widget_set_text_utf8(pg.edit, ""), widget_set_focused(pg.edit, 0);
    else if (pg.depth > 1)
        pop();
    else
        navigator_back();
    return 0;
}

static int keyup(void *ctx, event_t *event) { return return_key(event, &pg.leave, leave); }

static int closed(void *ctx, event_t *event) {
    if (ctx != pg.page) return 0; /* a page addon_goto replaced, its state gone already */
    req_cancel();
    stop_timer(&pg.timer);
    stop_timer(&pg.go);
    stop_timer(&pg.leave);
    drop();
    free(pg.lv);
    free(pg.f);
    free(pg.sec);
    memset(&pg, 0, sizeof pg);
    return 0;
}

/* smart_wifi.c's net_page_open: the app page open is one whose q2app says wifi=0, so it is no page
 * that uses the network.
 * ponytail: Streaming's page still wakes the radio and a Streaming row still waits for the link
 * (addon_open), so such an app's row belongs in Library's Apps or Games (row=); a test of nowifi
 * before smart_hold there, if one ever sits on Streaming. */
int addon_offline(void) { return pg.page && app()->nowifi; }

/* An app's page opening, noted in /tmp/q2-<id>.open each time ("<ms>\n", time_now_ms's), so the
 * app can tell an opening from a later request. */
static void page_opened(const app_t *a) {
    char path[48], line[16];
    int n = tk_snprintf(line, sizeof line, "%u\n", (unsigned)time_now_ms());
    tk_snprintf(path, sizeof path, "/tmp/q2-%s.open", a->id);
    if (n > 0 && n < (int)sizeof line)
        blob_io(path, "/tmp/q2-addon.open.tmp", line, (unsigned)n, 1);
}

/* Slot k's page, its first level op (args: "\t" and escaped each) titled title: the app started if
 * it isn't (its QR code shown at the first answer when qr); gone from the card, the page says so.
 * 1 when it opened or said why not. A page already open is closed first when replace. */
static int page_at(int k, const char *op, const char *args, const char *title, int qr,
                   int replace) {
    widget_t *old = pg.page;
    if (replace && old) {
        coverflow_app(0, 0); /* its covers, under Now Playing: they read this page's level */
        closed(old, 0), window_manager_close_window_force(window_manager(), old);
    }
    const char *busy = shelf_busy(); /* a job on this app's folder */
    app_t *b = &ap.a[k];
    /* A page is refused when the folder is being deleted or moved into, and while an update
     * downloads for an app that is not running: launch() would be refused too, a dead page. */
    if (busy && !strcmp(busy + 1, b->id) && (shelf_moving() || !b->launched || access(b->pid, 0)))
        return toast(tr("Wait until the App Store finishes")), 1;
    if (pg.page || !(pg.lv = calloc(ADDON_DEPTH, sizeof *pg.lv))) return 0;
    if (!(pg.f = calloc(4 + 6 * ADDON_ROWS * ADDON_PAGES, sizeof *pg.f)) ||
        !(pg.page = page_open("addon_page", closed, keyup)))
        return free(pg.lv), free(pg.f), pg.lv = 0, pg.f = 0, 0;
    pg.a = k;
    app_t *a = app();
    page_opened(a);
    int missing = access(a->bin, 0);
    if (startable(a)) launch(a), pg.code = qr && a->qr;
    pg.depth = 1;
    static const unsigned short touches[] = { EVT_POINTER_DOWN, EVT_POINTER_MOVE_BEFORE,
                                              EVT_POINTER_UP_BEFORE, EVT_POINTER_ABORT };
    for (unsigned t = 0; t < sizeof touches / sizeof *touches; ++t)
        widget_on(pg.page, touches[t], swipe, 0);
    lv_t *l = top();
    tk_snprintf(l->op, sizeof l->op, "%s", op);
    tk_snprintf(l->args, sizeof l->args, "%s", args);
    l->base = strlen(l->args);
    tk_snprintf(l->title, sizeof l->title, "%s", title);
    if (missing) {
        l->state = K_ERROR;
        tk_snprintf(l->note, sizeof l->note, tr("%s isn't on the card"), a->name);
    }
    pg.timer = timer_add(tick, 0, 250);
    show();
    return 1;
}

/* A takeover app's row (docs/boot.md#apps-that-take-over-the-device): demo leaves its id in
 * S90play's flag and ends (ringnav_hand_over), and S90play runs its q2-<id>. */
static int takeover(app_t *a) {
    if (access(a->bin, 0) ||
        !blob_io(TAKEOVER_FLAG, TAKEOVER_FLAG ".tmp", a->id, strlen(a->id), 1)) {
        toast(tr("It isn't on the card"));
        return 0;
    }
    ringnav_hand_over();
    return 1;
}

/* A row's press, wherever the row is: a takeover app ends demo for itself, a game runs over the
 * whole screen (1 when it runs), any other app opens its page (1 when it opened, or said why not).
 */
static int press(int slot) {
    app_t *a = &ap.a[slot];
    return a->takeover ? takeover(a)
           : a->game   ? game_start(a, 0, 0)
                       : page_at(slot, "menu", "", a->name, 1, 0);
}

/* An app's Streaming row (home.c ringnav_stream; ctx: its app's slot, addon_slot): a read that
 * sorts the apps again while the row is open (an App Store job's end, Home's pane, the AirPlay row)
 * leaves it on its app, and a removed app's row says it isn't on the card. */
int addon_open(void *ctx, event_t *event) {
    int i = (int)(long)ctx;
    if (smart_hold(addon_open, ctx, 0)) return 0; /* the app starts once Smart Wi-Fi's link is up */
    if (i >= 0 && i < ap.n) press(i);
    return 0;
}
/* Games' card row k (games.c pick_card_game): 1 when its game runs, or its page opened. */
int addon_game_start(int k) {
    return k >= 0 && k < ap.cnt[ROW_GAMES] ? press(ap.rows[ROW_GAMES][k]) : 0;
}
/* A card row's press (ctx: its place by name at the last scan): the app in that row, if any. */
static int row_press(int row, void *ctx) {
    int k = (int)(long)ctx;
    if (k >= 0 && k < ap.cnt[row]) press(ap.rows[row][k]);
    return 0;
}
/* An app's row on Library's Apps page (addon_apps; ctx: its place by name at the last scan). It
 * opens at once, with no wait for Smart Wi-Fi's link, as a Games row does: what such an app lists
 * is on the card, and the radio comes back for an app with a page once it runs (addon_running).
 * ponytail: a request it makes over the network in its first seconds can fail for want of the
 * link; holding the row as Streaming's (smart_hold) would cost every open up to SMART_CONNECT_MS
 * wherever there is no network. A q2app key for the wait, if an app ever needs the link first. */
int addon_lib_open(void *ctx, event_t *event) { return row_press(ROW_LIBRARY, ctx); }

/* Home's left list can survive a scan that reorders the card. Keep each click on the same
 * slot, as Streaming does, but launch immediately as on the Library's Apps and Games pages; a
 * removed app's says it isn't on the card. */
static int home_press(void *ctx, event_t *event) {
    press((int)(long)ctx);
    return 0;
}
void addon_home_rows(widget_t *view, int games) {
    int row = games ? ROW_GAMES : ROW_LIBRARY;
    int n = games ? addon_games() : addon_libs();
    if (!n) library_row(view, "stream_app", 0, 0, games ? tr("No games") : tr("No apps"), 0);
    for (int k = 0; k < n; ++k) {
        int slot = ap.rows[row][k];
        app_t *a = &ap.a[slot];
        library_row(view, a->icon, home_press, (void *)(long)slot, a->name, 0);
    }
}

/* Library's Apps page: its apps' rows by name, Games' chooser's (games.c), "No apps" with none. Its
 * rows are built again when their count changes (addon_apps_sync). ponytail: a count, not the
 * names: one app swapped for another while the page is open shows at its next open. */
static struct {
    widget_t *page;
    int n; /* the rows built, -1: none yet */
} la __attribute__((section(".scratch")));
static int apps_closed(void *ctx, event_t *event) {
    la.page = 0;
    return 0;
}
static void apps_rows(int n) {
    if (n == la.n) return;
    widget_t *view = page_list_or(la.page, la.page, tr("Apps"), tr("No apps"), la.n = n, 48);
    for (int k = 0; k < n; ++k) page_row_into(view, k, addon_lib_name(k), addon_lib_open);
}
int addon_apps(void *ctx, event_t *event) {
    if (la.page || !(la.page = page_open("cardapps_page", apps_closed, page_keyup))) return 0;
    widget_on(la.page, EVT_WINDOW_FOREGROUND, addon_apps_sync, la.page);
    la.n = -1;
    apps_rows(addon_libs());
    return 0;
}
/* win back on top (the Library's, Home's or the Apps page), or 0: an App Store install's or
 * remove's end, for the top window. The Library's Apps row there (home.c list_row_show) shown
 * while the card has an app for it, its Games row while the card has a game, the Apps page's rows
 * built again. The card is read again only after such a job or USB storage: a return from Artists
 * takes the last scan's count. */
int addon_apps_sync(void *win, event_t *event) {
    if (!win) apps_stale = 1, win = window_manager_get_top_window(window_manager());
    widget_t *row = win ? widget_lookup(win, "library_apps", 1) : (void *)0;
    widget_t *games = win ? widget_lookup(win, "library_games", 1) : (void *)0;
    if (!row && !games && (!win || win != la.page)) return 0;
    int n = apps_stale ? addon_libs() : ap.cnt[ROW_LIBRARY]; /* a scan counts every row */
    apps_stale = 0;
    if (row) list_row_show(row, n > 0);
    if (games) list_row_show(games, ap.cnt[ROW_GAMES] > 0);
    if (win == la.page) apps_rows(n);
    return 0;
}
/* An app's Network row (ctx: its place by name at the last scan): as a Library row's. */
int addon_network_open(void *ctx, event_t *event) { return row_press(ROW_NETWORK, ctx); }

/* The page of the app with this id, hidden or not, found on the card again first, over any app's
 * page left open under Now Playing, as addon_more's. */
void addon_open_id(const char *id) {
    addon_scan();
    app_t *a = found(id);
    if (a && a->present) page_at((int)(a - ap.a), "menu", "", a->name, 1, 1);
}

/* Home's Shortcut (theme_engine.c): addon_open_app presses the row of the present, unhidden app
 * with this id, the card read again (a Streaming row's waiting for Smart Wi-Fi's link, as
 * addon_open does): -1 with none. addon_name_of names it as the last read found it (the card read
 * once when nothing has read it yet: it is asked as Home paints), its id with none. addon_sorted
 * puts the games' (game 1) or the other apps' slots in slots by name, for the Shortcut picker
 * (shortcut_pick.c): how many. */
int addon_open_app(const char *id) {
    addon_scan();
    app_t *a = found(id);
    if (a && a->present && !a->hidden) {
        int i = (int)(a - ap.a);
        if (a->row == ROW_STREAMING)
            addon_open((void *)(long)i, 0);
        else
            press(i);
        return 0;
    }
    return -1;
}
const char *addon_name_of(const char *id) {
    if (!ap.n) slots_read();
    app_t *a = found(id);
    return a && a->name[0] ? a->name : id;
}
int addon_sorted(int game, int *slots) {
    int n = 0;
    addon_scan();
    for (int i = 0; i < ap.n; ++i) { /* by name: an insertion, as addon_scan's */
        if (!ap.a[i].present || ap.a[i].hidden || ap.a[i].game != game) continue;
        by_name(slots, n++, i);
    }
    return n;
}

/* Copy the folder name under either installation root and return the directory path's length. */
static int app_folder(const char *path, char *id) {
    const char *p = card_id_start(path);
    unsigned k = 0;
    while (p && p[k] && p[k] != '/' && k < APP_ID - 1) ++k; /* an id fits id with its NUL */
    if (!p || p[k] != '/') return 0;
    tk_snprintf(id, k + 1, "%s", p);
    return (int)(p + k - path);
}
static int card_id(const char *path, char *id) { return app_folder(path, id) && valid_id(id); }
/* The app whose folder holds path, when its q2app says goto=1; 0 for any other. */
static app_t *goto_app(const char *path) {
    char id[APP_ID], raw[512], file[64];
    if (!card_id(path, id)) return 0;
    char dir[APP_DIR_SIZE];
    card_app_dir(dir, id);
    tk_snprintf(file, sizeof file, "%s/q2app", dir);
    if (!state_read(file, raw, sizeof raw) || number(raw, "goto") != 1) return 0;
    app_t *a = slot(id);
    if (a && !a->name[0]) addon_scan(); /* not listed by Streaming since boot: its name read */
    return a && a->present ? a : 0;
}
/* The hold menu's: whether Go to on path opens a page, its app's (goto=1) or, outside an app's
 * folder, stock's. An app's folder is hidden, so the Library never holds its songs. */
int addon_goes(const char *path) {
    char id[APP_ID];
    return !card_id(path, id) || goto_app(path);
}
/* Whether a listen of path goes in the scrobble log (resume.c scrobble): not when it is in an
 * app's folder and its q2app says scrobble=0, a line a Windows editor may end in \r. Compared as
 * text: number() is 0 for a missing key or a word too.
 * ponytail: by folder, not by who queued it: a song an app's .m3u or local row names outside its
 * own folder still logs. Knowing the app means keeping it per queue, if one ever needs that. */
int addon_scrobbles(const char *path) {
    char id[APP_ID], raw[512], file[64], v[4];
    int n = app_folder(path, id);
    if (!n) return 1;
    if (!valid_id(id)) {
        if (!app_id_spelling(id)) return 1;
        /* A retired app may have opted out. Keep its songs private while q2app is there,
         * without reading a file in a reserved folder as a manifest. */
        tk_snprintf(file, sizeof file, "%.*s/q2app", n, path);
        return access(file, 0) != 0;
    }
    char dir[APP_DIR_SIZE];
    card_app_dir(dir, id);
    tk_snprintf(file, sizeof file, "%s/q2app", dir);
    state_read(file, raw, sizeof raw);
    field(raw, "scrobble", v, sizeof v);
    return strcmp(v, "0") && strcmp(v, "0\r");
}

/* Hearts (docs/librespot.md): a press on an app's song goes to fav.log in its folder as a line
 * "\n<kind>\t<0|1>\t<key>\n" appended, which the app takes and sends to its server, whether it runs
 * now or starts later: kind "item" for a streamed song (tidal.c app_fav, key its queue line's
 * item), "path" for a song in its favdir (key its path). The LF before it ends a line a cut write
 * left, so that never joins the next press; the app drops empty lines. One fwrite, no fsync, as
 * scrobble_append's listen: on the UI thread, and only ever appended to. 1 when the card took it.
 */
int addon_fav(const char *id, const char *kind, const char *key, int on) {
    char path[64], line[600];
    unsigned n = (unsigned)tk_snprintf(line, sizeof line, "\n%s\t%d\t%s\n", kind, on != 0, key);
    if (!valid_id(id) || n >= sizeof line) return 0; /* cut, it would name another song */
    char dir[APP_DIR_SIZE];
    card_app_dir(dir, id);
    tk_snprintf(path, sizeof path, "%s/fav.log", dir);
    void *f = fopen(path, "ab");
    int ok = f && fwrite(line, n, 1, f) == 1;
    if (f && fclose(f)) ok = 0;
    return ok;
}

/* A song's favourite changed (ratings.c): told to the card app whose q2app's favdir names the card
 * folder path is in, CARD/<favdir>/…, such as q2-jellyfin's synced Jellyfin. favdir is one folder
 * name, its line maybe ending in a Windows editor's \r. Every app's q2app is read at each change,
 * so no scan is needed first: a press is rare. 0 when that app's card didn't take it. */
int addon_fav_path(const char *path, int on) {
    if (!path || !card_path(path)) return 1;
    char dir[64];
    int ok = 1;
    card_apps it = { 0 };
    while (card_app_next(&it)) {
        field(it.raw, "favdir", dir, sizeof dir);
        unsigned k = strlen(dir);
        if (k && dir[k - 1] == '\r') dir[--k] = 0;
        if (k && !strstr(dir, "/") && strcmp(dir, ".") && strcmp(dir, "..") &&
            !strncmp(path + sizeof CARD, dir, k) && path[sizeof CARD + k] == '/') {
            ok = addon_fav(it.id, "path", path, on);
            closedir(it.folder);
            break;
        }
    }
    return ok;
}

/* Go to Album (album) or Go to Artist on a song in a card app's folder
 * (queue_menu.c qm_goto): when its manifest says goto=1, its page opens at op "goto" ("album" or
 * "artist", then the song's path), the level the app answers with, titled title; Back leaves it
 * for the page under it. Its page already open (the song played from it) is closed first, as
 * Coverflow's scoped page is: one page's state. 1 when it opened. */
int addon_goto(const char *path, const char *title, int album) {
    char args[sizeof pg.lv->args] = "";
    app_t *a = goto_app(path);
    if (!a || !spot_put(args, sizeof args, album ? "album" : "artist") ||
        !spot_put(args, sizeof args, path))
        return 0;
    return page_at((int)(a - ap.a), "goto", args, title && *title ? title : a->name, 0, 1);
}

/* Now Playing's ⋯ (navigation.c's img_more click, and queue_menu.c's More… in the hold menu) while
 * the queue playing is the one an app's .play started (no queue loaded since) and its q2app says
 * more=<op> <title>: the app's page opens at op, with no arguments, titled title (the app's name
 * without one), instead of stock's ⋯ page, whose rows (Playlists, Quality Choice) mean nothing for
 * an app's queue. Its page already open is closed first, as for Go to. 1 when it opened. ponytail:
 * a stock reload of the same queue (a pick that loads it again) counts as another queue, so ⋯ is
 * stock's until the app plays a queue again; it errs toward stock's page. */
int addon_more(void) {
    app_t *a = qa.app;
    char op[sizeof pg.lv->op];
    if (!a || playback_loads != qa.loads || !a->more[0] || access(a->bin, 0)) return 0;
    const char *title = strstr(a->more, " ");
    unsigned k = title ? (unsigned)(title - a->more) : strlen(a->more);
    if (!k || k >= sizeof op) return 0; /* no op, or one too long for a level */
    tk_snprintf(op, k + 1, "%s", a->more);
    return page_at((int)(a - ap.a), op, "", title && title[1] ? title + 1 : a->name, 0, 1);
}

const char *addon_source(int slot) {
    if ((unsigned)slot >= (unsigned)ap.n) return 0;
    const app_t *a = &ap.a[slot];
    return a->source && a->launched && !access(a->pid, 0) ? a->id : 0;
}

/* source.c's: app slot's q2app says seek=1, so its Now Playing scrubs. */
int addon_seek(int slot) { return (unsigned)slot < APPS_MAX && ap.a[slot].seek; }

/* ringnav_keylong: Play/Pause held on a row with a hold op (a list: all of it downloaded) sends it;
 * 1 when it was one. A progress row's position is its bar, a field row's its box's text. */
int addon_hold(widget_t *w) {
    int c = coverflow_app_at(w); /* its covers over the page: the centre's row */
    lv_t *l = pg.page && (w == pg.page || c >= 0) ? top() : 0;
    int i = c >= 0 ? c
            : l && l->state == K_READY && pg.view
                ? widget_get_prop_int(pg.view, "_ringnav_index", -1)
                : -1;
    if (c >= 0 && (!l || l->state != K_READY || pg.paging)) return 0;
    if (i < 0 || i >= l->n || !cell(i, 5)[0] || !strcmp(cell(i, 0), "progress") ||
        !strcmp(cell(i, 0), "field"))
        return 0;
    action(i, cell(i, 5), cell(i, 4));
    return 1;
}

/* The QR code page (qrcode_page): an app's status file's qr (qrsize rows of hex, the leftmost
 * module the high bit), drawn on a white plate, beside its address (addr), PIN (pin) and note,
 * read again every second. Without an address (no Wi-Fi) or a file (not running), it says so. */
#define QR_HEX 640
static struct {
    widget_t *page, *qr, *col, *msg, *addr, *pin, *note, *say, *sub;
    unsigned timer, leave, seen; /* seen: the state file as last read, hashed */
    const char *state;
    int size;
    char *hex;  /* the code's rows, QR_HEX bytes calloc'd with the page */
    void *pinl; /* the PIN's caption, hidden with no PIN: a sign-in approved elsewhere has none */
} qp __attribute__((section(".scratch")));

/* Classic's QR page: its layout, and a label in the info role's face for the text it holds now,
 * at the label's own size.
 * ponytail: a font-only theme_font role would save the size rewrite. */
static int qr_light(void) { return classic_pages(); }
static widget_t *qr_face(widget_t *l, int px) {
    if (qr_light()) {
        theme_font(l, ROLE_INFO, FONT_ROW);
        widget_set_prop_int(l, "style:normal:font_size", px);
    }
    return l;
}
/* qr_refresh's text for a label whose px is its own: the text, and qr_face's face for the text it
 * now holds (the face for an empty label is not the one its Chinese needs). */
static void qr_set(widget_t *w, int px, const char *s) {
    if (!w || !text_differs(w, s)) return;
    widget_set_text_utf8(w, s);
    qr_face(w, px);
}

static void qr_refresh(void) {
    char raw[QR_RAW], addr[64], pin[16], note[128], spaced[16];
    int n = (int)state_read(qp.state, raw, sizeof raw);
    unsigned h = hash_bytes(FNV_SEED, (const unsigned char *)raw, (unsigned)n + 1);
    if (h == qp.seen) return;
    qp.seen = h;
    field(raw, "addr", addr, sizeof addr);
    field(raw, "pin", pin, sizeof pin);
    field(raw, "note", note, sizeof note);
    field(raw, "qr", qp.hex, QR_HEX);
    qp.size = (int)number(raw, "qrsize");
    int w = (qp.size + 3) / 4,
        code = addr[0] && qp.size >= 21 && qp.size <= 177 && (int)strlen(qp.hex) == w * qp.size;
    widget_set_visible(qp.qr, code, 0);
    widget_set_visible(qp.col, code, 0);
    widget_set_visible(qp.msg, !code, 0);
    if (!code) {
        qr_set(qp.say, 20,
               !n        ? tr("Not running")
               : addr[0] ? tr("No code yet")
                         : tr("Connect the Q2 to Wi-Fi"));
        qr_set(qp.sub, 16,
               !n        ? tr("Open it again")
               : addr[0] ? tr("Wait a moment")
                         : tr("Then come back here"));
        return;
    }
    if (strlen(pin) == 6) /* 548 001 */
        memcpy(spaced, pin, 3), spaced[3] = ' ', memcpy(spaced + 4, pin + 3, 4);
    int addr_px = qr_light() ? 19 : strlen(addr) > 17 ? 14 : 16; /* 192.168.100.200:8080 */
    qr_set(qp.addr, addr_px, addr);
    qr_set(qp.pin, 24, strlen(pin) == 6 ? spaced : pin);
    widget_set_visible(qp.pinl, pin[0] != 0, 0);
    qr_set(qp.note, qr_light() ? 16 : 14, note);
    widget_invalidate_force(qp.qr, 0);
}

static int qr_tick(const void *unused) {
    if (g_backlight_status) qr_refresh();
    return 8; /* RET_REPEAT */
}

static int qr_leave(const void *unused) {
    qp.leave = 0;
    navigator_back();
    return 0;
}

static int qr_keyup(void *ctx, event_t *event) { return return_key(event, &qp.leave, qr_leave); }

static int qr_closed(void *ctx, event_t *event) {
    stop_timer(&qp.timer);
    stop_timer(&qp.leave);
    free(qp.hex);
    memset(&qp, 0, sizeof qp);
    return 0;
}

static widget_t *qr_label(widget_t *parent, int x, int y, int w, int h, const char *style, int px,
                          unsigned color) {
    return qr_face(label(parent, x, y, w, h, style, px, color), px);
}
/* A fixed-word label of the page, its face for its text once that text is set. */
static widget_t *qr_words(widget_t *parent, int x, int y, int w, int h, const char *style, int px,
                          unsigned color, const char *s) {
    widget_t *l = qr_label(parent, x, y, w, h, style, px, color);
    widget_set_text_utf8(l, s);
    return qr_face(l, px);
}

static void qr_open(const char *state, const char *title) {
    if (qp.page || !(qp.hex = calloc(QR_HEX, 1))) return;
    if (!(qp.page = page_open("qrcode_page", qr_closed, qr_keyup))) {
        free(qp.hex), qp.hex = 0;
        return;
    }
    widget_factory_t *f = widget_factory();
    widget_t *page = qp.page;
    int h = widget_get_prop_int(page, "h", client_h()), cl = qr_light();
    /* the two text lines, or open, the address, PIN, its value, the note: y, height, px */
    static const short rows[2][7][3] = {
        { { 2, 22, 18 },
          { 24, 22, 18 },
          { 60, 18, 14 },
          { 78, 22, 16 },
          { 112, 18, 14 },
          { 130, 28, 24 },
          { 172, 20, 14 } },
        { { 17, 23, 19 },
          { 38, 23, 19 },
          { 71, 20, 16 },
          { 88, 23, 19 },
          { 119, 20, 16 },
          { 133, 28, 24 },
          { 213, 20, 16 } },
    };
    const short (*r)[3] = rows[cl];
    /* Classic's column has the page, as its note runs under the plate; its name is the bar's
     */
    int x = cl ? 200 : 0, w = cl ? 163 : 375 - QR_COL - 12, short_w = cl ? 163 : 140;
    qp.state = state;
    widget_t *name = qr_label(page, 16, 12, 240, 16, "s_scrlabel_white20l", 16, SPOT_GREY);
    widget_set_text_utf8(name, title);
    qr_face(name, 16);
    if (cl) {
        widget_set_name(name, PAGE_TITLE);
        widget_set_visible(name, 0, 0);
    }
    qp.qr = cl ? widget_factory_create_widget(f, "view", page, 22, 18, QR_LIGHT_PX, QR_LIGHT_PX)
               : widget_factory_create_widget(f, "view", page, 16, 40, QR_PX, QR_PX);
    qp.col = cl ? widget_factory_create_widget(f, "view", page, 0, 0, 375, h)
                : widget_factory_create_widget(f, "view", page, QR_COL, 40, w, QR_PX);
    qr_words(qp.col, x, r[0][0], short_w, r[0][1], "s_scrlabel_white20l", r[0][2], 0xffffffffu,
             cl ? tr("Scan with your phone's") : tr("Scan with your"));
    qr_words(qp.col, x, r[1][0], short_w, r[1][1], "s_scrlabel_white20l", r[1][2], 0xffffffffu,
             cl ? tr("camera") : tr("phone's camera"));
    qr_words(qp.col, x, r[2][0], short_w, r[2][1], "s_scrlabel_white20l", r[2][2], SPOT_GREY,
             tr("or open"));
    qp.addr = qr_label(qp.col, x, r[3][0], w, r[3][1], "s_scrlabel_white20l", r[3][2], 0xffffffffu);
    qp.pinl = qr_words(qp.col, x, r[4][0], short_w, r[4][1], "s_scrlabel_white20l", r[4][2],
                       SPOT_GREY, tr("PIN"));
    qp.pin =
        qr_label(qp.col, x, r[5][0], short_w, r[5][1], "s_scrlabel_white20l", r[5][2], 0xffffffffu);
    qp.note = qr_label(qp.col, cl ? 24 : 0, r[6][0], cl ? 330 : w, r[6][1], "s_scrlabel_white20l",
                       r[6][2], SPOT_GREY);
    widget_t *scroll[] = { qp.addr, qp.note };
    for (unsigned i = 0; i < 2; ++i)
        hscroll_label_set_only_focus(scroll[i], 0), hscroll_label_set_ellipses(scroll[i], 0);
    qp.msg = widget_factory_create_widget(f, "view", page, 0, 0, 375, h);
    qp.say = qr_label(qp.msg, CF_EDGE, 100, 375 - 2 * CF_EDGE, 30, "s_scrlabel_white20c", 20,
                      0xffffffffu);
    qp.sub =
        qr_label(qp.msg, CF_EDGE, 134, 375 - 2 * CF_EDGE, 24, "s_scrlabel_white20c", 16, SPOT_GREY);
    qp.seen = 0; /* nothing read yet: no read hashes to 0 but by chance, and then only once */
    qr_refresh();
    qp.timer = timer_add(qr_tick, 0, 1000);
}

/* ringnav_paint, every widget after stock painted it: a progress row's bar, a flat rectangle filled
 * position/1000 of its width from the left, square, with no knob (the accent's light tone, as
 * a source's bar, over a dim track; the scrubber's rows under a theme that has them); and the code,
 * dark modules on the white plate, a row's run of them one rectangle, inside a quiet zone of two
 * modules. */
void addon_paint(widget_t *w, canvas_t *canvas) {
    /* the height first: no prop lookup for the page's other widgets */
    int pml = pg.page && I(w, W_H) == progress_h() && P(canvas, CANVAS_LCD)
                  ? widget_get_prop_int(w, "_pml", -1)
                  : -1;
    if (pml >= 0) {
        unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
        int bw = I(w, W_W), h = I(w, W_H), x = bw * pml / 1000;
        if (theme()->painter[PAINT_SCRUB] == SCRUB_ROWS) {
            paint_rows_bar(canvas, 0, 0, bw, h, x);
            return;
        }
        canvas_set_fill_color(canvas, rgba(PROGRESS_TRACK, 255));
        canvas_fill_rect(canvas, 0, 0, bw, h);
        canvas_set_fill_color(canvas, rgba(accent_tone(2), 255));
        if (x) canvas_fill_rect(canvas, 0, 0, x, h);
        stock_canvas_set_fill_color(canvas, fill);
        return;
    }
    if (!qp.page || w != qp.qr || !P(canvas, CANVAS_LCD) || qp.size < 21) return;
    unsigned fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
    int side = qr_light() ? QR_LIGHT_PX : QR_PX;
    int n = qp.size, m = side / (n + 4), o = (side - m * n) / 2, digits = (n + 3) / 4;
    unsigned raw = ui_ink_raw(qr_light()); /* Classic's code reads dark on white in either half */
    if (qr_light()) fill_box(canvas, &(rect_t){ -1, -1, side + 2, side + 2 }, 0x22000000u, 9);
    fill_box(canvas, &(rect_t){ 0, 0, side, side }, 0xffffffffu, qr_light() ? 8 : 10);
    canvas_set_fill_color(canvas, rgba(0x000000, 255));
    for (int y = 0; y < n; ++y)
        for (int x = 0; x < n;) {
            int run = 0;
            for (; x + run < n; ++run) {
                int d = hex(qp.hex[y * digits + (x + run) / 4]);
                if (d < 0 || !(d >> (3 - (x + run) % 4) & 1)) break;
            }
            if (run) canvas_fill_rect(canvas, o + x * m, o + y * m, run * m, m);
            x += run ? run : 1;
        }
    ui_ink_raw(raw);
    stock_canvas_set_fill_color(canvas, fill);
}
