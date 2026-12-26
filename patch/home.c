/* Home's Library and Streaming: their pages and the lists Home's Split shows. */
#include "navigation.h"

/* A Library row titled text; into: one that opens another list, with stock's own list_into
 * trailing image as the stock Local Music categories place it. Returns the row's list_item. */
widget_t *library_row(widget_t *view, const char *icon, int (*click)(void *, event_t *), void *ctx,
                      const char *text, int into) {
    widget_t *label = list_row_core(view, icon, click, ctx, into ? 210 : 260, into);
    widget_set_text_utf8(label, text);
    return P(P(label, W_PARENT), W_PARENT);
}

/* localmusic_page_init: stock's 11 category rows (0x539028), by index (get_localmusic_showinfo
 * 0x50f9e0): Update Library, All Songs, Album, Artist, Genre, Hi-Res, My Fav, Frequent,
 * Recent, Recently Added, Playlist. */
enum {
    L_UPDATE,
    L_SONGS,
    L_ALBUMS,
    L_ARTISTS,
    L_GENRES,
    L_HIRES,
    L_FAV,
    L_FREQUENT,
    L_RECENT,
    L_ADDED,
    L_PLAYLISTS,
    L_STOCK
};

/* Every Library row, stock's and the added ones: its label takes the list titles' role. In a set
 * without Library icons (Classic) it also drops its icon and starts its label at the set's
 * text inset on screen, its right edge kept. */
static void library_look(widget_t *view) {
    const theme_t *T = theme();
    int bare = !geom_val(V_LIB_ART);
    if (!bare && !T->font[ROLE_TITLE] && !T->font_px[ROLE_TITLE]) return;
    for (unsigned i = 0, n = widget_count_children(view); i < n; ++i) {
        widget_t *row = widget_get_child(view, i);
        widget_t *button = widget_count_children(row) ? widget_get_child(row, 0) : (void *)0;
        for (unsigned j = 0, k = button ? widget_count_children(button) : 0; j < k; ++j) {
            widget_t *c = widget_get_child(button, j);
            if (tk_strcmp(widget_get_type(c), "hscroll_label")) {
                if (bare) widget_set_visible(c, 0, 0);
                continue;
            }
            theme_font(c, ROLE_TITLE, FONT_ROW);
            if (bare) {
                int x = geom_val(V_TEXT_X) - I(button, W_X);
                widget_move_resize(c, x, I(c, W_Y), I(c, W_W) + I(c, W_X) - x, I(c, W_H));
            }
            break;
        }
    }
}

/* The Library: Search, one Shuffle row opening its menu, browsing, the user's own
 * lists, listening history, the card's other media, Apps (the card apps whose q2app says
 * row=library, addon.c addon_apps), Games (the card games, addon_games) and App Store
 * (netupdate.c), then upkeep; Show in Library can hide all but Search, Shuffle, Artists,
 * Albums, Songs, Playlists and Update Library. Apps and Games show while the card
 * has one: addon_apps_sync finds them by name, as the page comes back on top (one handler, should
 * stock build the page twice) or an App Store job ends. The added rows' buttons have no name, so
 * stock's row click (atoi of the name, 0x538c2c) never sees them. */
int ringnav_localmusic(widget_t *win, void *ctx) {
    int result = stock_localmusic_trampoline(win, ctx);
    widget_t *view = win ? widget_lookup(win, "scroll_view_localmusic", 1) : (void *)0;
    if (!view || widget_count_children(view) != L_STOCK) return result;
    widget_t *stock[L_STOCK];
    for (int i = 0; i < L_STOCK; i++) stock[i] = widget_get_child(view, i);
    unsigned n = 0; /* each row moves to n as it comes, so Update Library, left, ends last */
    /* The pull-down's own Search, reachable with Centre in every theme and in Split. */
    const char *glass = geom_val(V_LIB_ART) ? "navbar_search" : 0;
    widget_restack(library_row(view, glass, stock_search, 0, tr("Search"), 1), n++);
    widget_restack(library_row(view, "local_shuffle", shuffle_menu, 0, tr("Shuffle"), 1), n++);
    /* Keep hidden stock rows in place so stock's click keeps its index. */
    static const unsigned char hidden[][2] = { { L_GENRES, POD_HIDE_GENRES },
                                               { L_FAV, POD_HIDE_FAV },
                                               { L_ADDED, POD_HIDE_ADDED },
                                               { L_RECENT, POD_HIDE_RECENT },
                                               { L_HIRES, POD_HIDE_HIRES } };
    for (unsigned i = 0; i < sizeof hidden / sizeof *hidden; i++)
        if (pod_value(hidden[i][1])) widget_set_visible(stock[hidden[i][0]], 0, 0);
    static const unsigned char middle[] = { L_ARTISTS,   L_ALBUMS, L_SONGS, L_GENRES,
                                            L_PLAYLISTS, L_FAV,    L_ADDED, L_RECENT };
    for (unsigned i = 0; i < sizeof middle; i++)
        if (middle[i] == L_GENRES) { /* browsing by a tag, as Genre */
            widget_restack(stock[L_GENRES], n++);
            if (!pod_value(POD_HIDE_ERA))
                widget_restack(library_row(view, "local_era", era_menu, 0, tr("Era"), 1), n++);
        } else if (middle[i] == L_FAV) { /* stock's My Fav opens the same list as Home */
            widget_restack(stock[L_FAV], n++);
            if (!pod_value(POD_HIDE_RATINGS))
                widget_restack(library_row(view, "local_fav", ratings_menu, 0, tr("Ratings"), 1),
                               n++);
        } else if (middle[i] == L_ADDED && pod_value(POD_ADDED_ALBUMS) &&
                   !pod_value(POD_HIDE_ADDED)) {
            widget_set_visible(stock[L_ADDED], 0, 0);
            widget_restack(stock[L_ADDED], n++);
            widget_restack(
                library_row(view, "local_recentadd", added_albums_open, 0, tr("Recently Added"), 1),
                n++);
        } else
            widget_restack(stock[middle[i]], n++);
    if (!pod_value(POD_HIDE_PLAYED))
        widget_restack(
            library_row(view, "local_frequentplay", most_played, 0, tr("Most Played"), 1), n++);
    widget_set_visible(stock[L_FREQUENT], 0, 0); /* Most Played is its list, from every listen */
    widget_restack(stock[L_FREQUENT], n++);
    hires_bind(stock[L_HIRES]);
    widget_restack(stock[L_HIRES], n++);
    if (!pod_value(POD_HIDE_LONG))
        widget_restack(library_row(view, "local_longsongs", long_songs, 0, tr("Long Songs"), 1),
                       n++);
    /* Podcasts and Audiobooks, each only with its folder. */
    static const char *const icons[] = { "local_podcasts", "local_audiobooks" };
    char path[sizeof st.media_root];
    for (int k = 0; k < AUDIOBOOKS; k++)
        if (!pod_value(POD_HIDE_PODCASTS + k) && media_find(k + 1, path))
            widget_restack(
                library_row(view, icons[k], media_click, (void *)(long)(k + 1), tr(MEDIA[k]), 1),
                n++);
    int libs = addon_libs(); /* the card read once, for Apps' and Games' rows */
    if (!pod_value(POD_HIDE_APPS)) {
        widget_t *apps = library_row(view, "local_apps", addon_apps, 0, tr("Apps"), 1);
        widget_set_name(apps, "library_apps");
        widget_set_visible(apps, libs > 0, 0);
        widget_restack(apps, n++);
    }
    if (!pod_value(POD_HIDE_GAMES)) {
        widget_t *games = library_row(view, "local_games", games_open, 0, tr("Games"), 1);
        widget_set_name(games, "library_games");
        widget_set_visible(games, addon_games_last() > 0, 0);
        widget_restack(games, n++);
    }
    widget_off_by_func(win, EVT_WINDOW_FOREGROUND, addon_apps_sync, win);
    widget_on(win, EVT_WINDOW_FOREGROUND, addon_apps_sync, win);
    if (!pod_value(POD_HIDE_STORE))
        widget_restack(library_row(view, "local_store", shelf_open, 0, tr("App Store"), 1), n++);
    /* Link Last.fm is under System → Network Services (netservice.c) */
    int linkable, ready = scrobble_ready(&linkable);
    /* With only Q2 Pod's API pair, start with Link Last.fm in Network Services. */
    if ((ready || linkable == 1) && !pod_value(POD_HIDE_SCROBBLES))
        widget_restack(
            library_row(view, "local_scrobble", upload_scrobbles, 0, tr("Upload Scrobbles"), 0),
            n++);
    library_look(view);
    return result;
}

/* A list's row shown (on) or not, the list's selection kept on its row: the Library's Apps row,
 * Home's Now Playing row (coverflow_home_layout). navigation.c's load drops a live list's selection
 * when its count of shown rows changes, so the index and the count it keeps move with the row; a
 * selection on a row that goes stays on the row that takes its place. */
void list_row_show(widget_t *row, int on) {
    widget_t *view = P(row, W_PARENT);
    if (!widget_get_visible(row) == !on) return;
    int sel = widget_get_prop_int(view, SEL, -1), count = widget_get_prop_int(view, COUNT, -1);
    int at = 0; /* the shown rows before it */
    for (unsigned i = 0; widget_get_child(view, i) != row; ++i)
        at += widget_get_visible(widget_get_child(view, i)) != 0;
    widget_set_visible(row, on, 0);
    widget_layout(view);
    if (count < 0) return;
    prop(view, COUNT, count + (on ? 1 : -1));
    if (sel >= 0 && (on ? at <= sel : at < sel)) prop(view, SEL, sel + (on ? 1 : -1));
}

/* Home's Library list (coverflow_home.c home_library), filled each time it opens, as the page is:
 * the same rows in the same order, whatever card, user or app adds. Stock's constructor takes a
 * window and finds the rows' view by name, so list, which holds one of that name, stands in. What
 * else it sets on the window goes again, list being none: the play gif's timer and its handlers,
 * Apps' among them. */
void library_rows(widget_t *list) {
    ringnav_localmusic(list, (void *)0);
    ((int (*)(void *, event_t *))LOCALMUSIC_BG)(list, (void *)0);
    widget_off_by_ctx(list, list);
}

/* Stock's Streaming rows are identified by their leading image. */
static widget_t *row_image(widget_t *w, const char *name) {
    if (!tk_strcmp(widget_get_prop_str(w, "image", ""), name)) return w;
    for (unsigned i = 0, n = widget_count_children(w); i < n; ++i) {
        widget_t *image = row_image(widget_get_child(w, i), name);
        if (image) return image;
    }
    return 0;
}

/* Home pane's Streaming and Games captions, and the card's free space in tenths of a GB (0: no card
 * mounted, whose dir shares /mnt's device), read with home_counts, never on a wheel move: the
 * Streaming page's rows with the app scan it makes, less Configuration and those hidden; and the
 * Games page's card games. */
void home_pane_read(int *services, int *games, int *free_tenths) {
    char hide[SVC_HIDE];
    unsigned card[36], mnt[36], fs[32];
    int n = 0, total = (st.svc_n = addon_scan()) + SVC_FIXED;
    svc_hidden(hide);
    for (int i = 0; i < total; ++i)
        if (!svc_find(hide, i)) ++n;
    *services = n;
    *games = addon_games_last();
    /* statfs on MIPS o32: f_bsize word 1, f_bavail word 7 (netupdate.c). In binary GB, as About's
     * Remaining: 209715 blocks of 512 B to a tenth, so 32 bits hold a 2 TB card's. */
    *free_tenths = !__xstat(3, "/mnt/mmc", card) && !__xstat(3, "/mnt", mnt) && card[0] != mnt[0] &&
                           !statfs("/mnt/mmc", fs)
                       ? (int)(fs[7] * (fs[1] >> 9) / 209715)
                       : 0;
}

/* A Streaming row tagged as service i (svc), hidden when STREAMHIDE holds it. */
static void svc_row(widget_t *row, int i, char *hide) {
    prop(row, SVC_PROP, i + 1);
    if (svc_find(hide, i)) widget_set_visible(row, 0, 0);
}

/* stream_page_init: stock's rows but Baidu Netdisk (a Chinese cloud drive, signed in to from
 * Baidu's app: its row, the one with list_baidu's icon, removed), then the card apps on the card
 * (addon.c: Deezer, Soulseek, File Browser… as the App Store or the user put them there), Tidal
 * Downloads, AirPlay and Configuration. Their buttons have no name, so stock's row click never sees
 * them. Smart Wi-Fi's radio comes back first. */
int ringnav_stream(widget_t *win, void *ctx) {
    smart_wake();
    int result = stock_stream_trampoline(win, ctx);
    widget_t *view = win ? widget_lookup(win, "scroll_view_streamsset", 1) : (void *)0;
    for (int i = view ? (int)widget_count_children(view) : 0; i-- > 0;)
        if (row_image(widget_get_child(view, (unsigned)i), "list_baidu"))
            widget_destroy(widget_get_child(view, (unsigned)i));
    if (view) {
        char hide[SVC_HIDE];
        int i = 1;
        st.svc_n = addon_scan(); /* at most APPS_MAX */
        svc_hidden(hide);
        for (unsigned c = 0, stock = widget_count_children(view); c < stock; ++c) {
            widget_t *row = widget_get_child(view, c), *image = row_image(row, "list_tidal");
            if (!image) continue;
            image_base_set_image(image, "stream_tidal");
            svc_row(row, 0, hide);
        }
        for (int k = 0; k < st.svc_n; ++k)
            svc_row(library_row(view, addon_icon(k), addon_open, (void *)(long)addon_slot(k),
                                addon_name(k), 1),
                    i++, hide);
        svc_row(library_row(view, "stream_tidal", tidal_downloads, 0, tr("Tidal Downloads"), 1),
                i++, hide);
        /* Streaming's AirPlay row: stock's own receiver (Shairport 1.1.1, AirPlay 1), whose switch
         * is on System settings' Network service page; that page, one press from Streaming. */
        svc_row(library_row(view, "stream_airplay", to_page, (void *)"systemset/netservice_page",
                            "AirPlay", 1),
                i, hide);
        library_row(view, "stream_config", stream_config, 0, tr("Configuration"), 1);
    }
    return result;
}

/* Home's Streaming list (coverflow_home.c home_streaming), filled each time it opens, as the page
 * is. As library_rows: stock's constructor takes a window and finds the rows' view by name, so
 * list, which holds one of that name, stands in; it finds no view_navbar there. What it sets on a
 * window goes again: its play gif's timer and its handlers. */
void stream_rows(widget_t *list) {
    ringnav_stream(list, (void *)0);
    ((int (*)(void *, event_t *))STREAM_BG)(list, (void *)0);
    widget_off_by_ctx(list, list);
    library_look(widget_lookup(list, "scroll_view_streamsset", 1));
}

/* Reuse Split's Streaming list for the two local lists. A switch between lists starts at
 * the top even if the two have the same length. Only Streaming wakes Smart Wi-Fi. */
void home_app_rows(widget_t *list, int target, int previous) {
    widget_t *view = widget_lookup(list, "scroll_view_streamsset", 1);
    if (view && (target || previous)) {
        view_still(view);
        widget_destroy_children(view);
        if (target != previous) {
            prop(view, COUNT, -1);
            prop(view, SEL, -1);
            scroll_view_set_offset(view, 0, 0);
        }
    }
    if (!target)
        stream_rows(list);
    else if (view) {
        addon_home_rows(view, target == PIN_GAMES);
        library_look(view);
    }
}

static int home_image(widget_t *row, const char *name) {
    return !tk_strcmp(widget_get_prop_str(row, "name", ""), name) || widget_lookup(row, name, 1);
}

/* Play/Pause held on the selected Home row or Carousel card. */
int home_hold_row(widget_t *row) {
    if (home_image(row, "img_cover_flow"))
        display_open((void *)DISPLAY_COVERFLOW, 0);
    else if (home_image(row, "img_rockbox"))
        display_open((void *)DISPLAY_SHORTCUT, 0);
    else if (home_image(row, "img_pinned"))
        display_open((void *)DISPLAY_PINNED, 0);
    else if (home_image(row, "img_library") || home_image(row, "img_localmusic"))
        navigator_to("updatemusic_page");
    else
        return 0;
    return 1;
}
