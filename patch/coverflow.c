/* Coverflow (docs/internals.md): the stock Local Music albums on a stock slide_menu, the way
 * PictureFlow reads Rockbox's database. No tag reads: albums and tracks come from the stock library
 * queries, and the only thing Coverflow owns is a thumbnail cache, built on a modal screen by one
 * pthread that touches only files, the two stock art locks and cf's volatile counters. */
#include "coverflow.h"
#include "playlist_art.h"

#define LAST_ALBUM ART_DIR "/album" /* the centre album's key, so a reboot opens on it */
#define ART_NEAR 3 /* real art only this many covers either side, like PictureFlow's cache */
cf_page_t cf __attribute__((section(".scratch")));

static int pick(void *ctx, event_t *event);
static int app_pressed(const void *unused);

/* The album list is kept across opens until songtable changes. Only these three stock functions
 * write it; each moves the generation before and after it runs, so a list queried meanwhile is
 * never kept. The scans run on stock's scan thread, and first walk the card for folder markers. */
volatile unsigned library_gen __attribute__((section(".scratch"))); /* also Most Played's */
static int library_write(int (*stock)(void *, void *), void *a, void *b) {
    ++library_gen;
    int result = stock(a, b);
    ++library_gen;
    return result;
}
/* Stock's songtable has only its primary key, so an album's songs (getMusicByAlbum's like, on the
 * UI thread at each album open), a file's row (deleteMusicFromMusicDb, the folder scan's check and
 * refresh) and Recently Added each read the whole table. A full scan drops the table, and
 * its indexes with it, so a scan ends by adding them: on its own thread and stock's shared handle,
 * while the library still reads as scanning. A library no scan has run on since has none and reads
 * as before. A reader on another connection makes the create fail (after the 500 ms the shared
 * connection waits since playlist art, stock_db_open), until the next scan. time_create is desc:
 * an index keeps equal keys in rowid order, as stock's sort did,
 * so songs of one second (a CUE image's tracks) keep their order newest first (Recently Added,
 * getAllMusic(3)); oldest first (getAllMusic(4)) library_query adds id for it. ponytail: the album
 * groupings (getAllAlbum, ALBUM_SQL) walk songtable_album too, a row lookup each in album order.
 * For a named artist or composer library_query sorts just the matches (docs/internals.md).
 *
 * Stock checks for duplicates once per song added to a playlist or My Fav. Index those checks
 * here too, and playlist rows by cd_num alone for the count and the list in id order. These
 * tables survive a scan, so their indexes are built only once.
 *
 * A full scan (drops): toolsInitDatabase drops songtable and creates it again on the connection
 * the tools* functions share, which waits only 500 ms for a reader (stock_db_open). A count
 * still reading songtable on its own connection made the drop fail, then the create, and stock
 * skipped the update without a word.
 *
 * So the scan's thread waits for the counts first (library_counting), outside SQLite; Back ends
 * the wait and the scan. With no card, which stock doesn't ask, the walk would find nothing to put
 * back in the dropped table, nor any folder's marker (library_scope_scan). */
static int library_scan(int (*stock)(void *, void *), void *a, void *b, int drops) {
    if (drops) {
        while (library_counting() && !toolsGetUserStop()) usleep(100000);
        /* as wait_scan skips a stopped scan: nothing changes */
        if (toolsGetUserStop() || !card_mounted()) return 1;
    }
    library_scope_scan();
    int result = library_write(stock, a, b);
    toolsUpdateDbTable(
        "/mnt/data/database.db",
        "create index if not exists songtable_album on songtable(album collate nocase);"
        "create index if not exists songtable_filename on songtable(filename);"
        "create index if not exists songtable_time_create on songtable(time_create desc);"
        "create index if not exists playlist_filename on playlist(filename,cd_num);"
        "create index if not exists playlist_cd on playlist(cd_num);"
        "create index if not exists myfav_filename on myfav(filename)");
    /* Scan Song Durations' pass after a whole scan: a stopped one leaves part of the library */
    if (!toolsGetUserStop()) durations_scanned(), favourites_scanned();
    return result;
}
int coverflow_scan_all(void *a, void *b) { return library_scan(library_update, a, b, 1); }
/* toolsGetFileCreateTime (0x5d4904) dates a song (time_create, Recently Added's order) by stat's
 * st_ctime, on FAT32 the directory entry's creation time, but by st_atime on exFAT cards, where
 * stat has no creation time; every read moves that, so a full update dated the whole library to
 * its own day (#170, #188). statx reports the creation stamp exFAT keeps (stock's kernel has the
 * mainline driver); the o32 syscall itself, as demo imports no statx. docs/internals.md has the
 * rest. ponytail: a file whose filesystem reports no stamp takes stock's date and drifts as
 * before. */
#ifndef PEQ_HOST
__asm__(".globl ringnav_statx\nringnav_statx:\nli $v0, 4366\nsyscall\njr $ra\nnop\n");
int ringnav_file_created(const char *path) {
    unsigned sx[64]; /* struct statx: stx_mask first, stx_btime.tv_sec at byte 80 */
    if (ringnav_statx(-100, path, 0, 0x800, sx) == 0 && (sx[0] & 0x800) && sx[20])
        return (int)sx[20];
    return stock_file_created_trampoline(path);
}
#endif
int coverflow_scan_folder(void *a, void *b) {
    return library_scan(stock_scan_folder_trampoline, a, b, 0);
}
int coverflow_delete_song(void *a, void *b) {
    favourites_again();
    return library_write(stock_delete_song_trampoline, a, b);
}

/* The queue menu resolves the live track list again after its dialog closes. */
void *coverflow_tracks(widget_t *page) {
    return page == cf.page && cf.screen == TRACKS ? cf.tracks : 0;
}

/* The live cover at the centre, an album's or a playlist's: never a Sort or All Albums card, nor
 * with a screen change due */
static void *centred(widget_t *page, int playlists) {
    if (page != cf.page || !covers_live() || (cf.scoped == PLAYLISTS) != playlists ||
        cf.scoped == APP_COVERS)
        return 0;
    unsigned i = (unsigned)I(cf.slide, SLIDE_INDEX);
    return cf.albums && i < deque_size(cf.albums) ? deque_at(cf.albums, i) : 0;
}
void *coverflow_album(widget_t *page) { return centred(page, 0); }

/* An album's hold menu asks first, then picks. Draw from the other albums in this view,
 * leaving the order alone and the extra cards out of the draw. */
int coverflow_random_album(int pick) {
    unsigned n = cf.albums ? deque_size(cf.albums) : 0;
    if (n < 2 || !covers_live()) return 0;
    if (!pick) return 1;
    if (th.on) coverflow_wheel_land();
    int from = I(cf.slide, SLIDE_INDEX), to = (int)rand_below(n - 1);
    if (to >= from) ++to;
    carousel_glide(cf.slide, (from - to) * stride_of(cf.slide), 0, 0);
    widget_invalidate_force(cf.slide, 0);
    return 1;
}

/* The playlist a hold is on (queue_menu.c), its container record, a copy of the list's */
void *coverflow_playlist(widget_t *page) { return centred(page, 1); }

/* FNV-1a, shared with navigation.c */
unsigned hash_bytes(unsigned h, const unsigned char *s, unsigned n) {
    for (unsigned i = 0; i < n; ++i) h = (h ^ s[i]) * 16777619u;
    return h;
}

unsigned fnv(unsigned h, const unsigned char *s) {
    for (; s && *s; ++s) h = (h ^ *s) * 16777619u; /* hash_bytes' step, with no call a byte */
    return h * 16777619u; /* a separator, so "ab"+"c" and "a"+"bc" differ */
}

unsigned tags_key(const char *artist, const char *album) {
    return fnv(fnv(FNV_SEED, (const unsigned char *)artist), (const unsigned char *)album);
}

unsigned album_key(void *r) { return tags_key(P(r, REC_ARTIST), P(r, REC_ALBUM)); }

/* Playlists and artist Favourites have no album key. After Also Appears On, cf.album can
 * still be the card index just past the last album. */
unsigned coverflow_scope(widget_t *page) {
    return coverflow_tracks(page) && cf.scoped != PLAYLISTS && !cf.faving
               ? album_key(deque_at(cf.albums, (unsigned)cf.album))
               : 0;
}

static unsigned art_counts[2]; /* crash_note's, every 50th album */
static void *worker(void *unused) {
    while (cf.done < cf.total && !cf.cancel) {
        if (!card_space(ART_DIR)) { /* the card filled: build_art would mark each album "no art" */
            cf.done = cf.total;     /* poll's end; the rest build at the next open with room */
            break;
        }
        crash_note(cf.jobs[cf.done].track, "/tmp/q2-art-file", "/tmp/q2-art.log", 50, art_counts);
        art_note(BUILDING, cf.jobs[cf.done].key, cf.jobs[cf.done].track);
        if (cf.cancel) break; /* a clean end since the loop's head: its note goes with the exit */
        build_art(&cf.jobs[cf.done]);
        ++cf.done;
    }
    unlink(BUILDING);
    return 0;
}

/* Cancel stops after the current album; finished thumbnails stay, so the next open resumes. */
static void stop(void) {
    worker_stop(cf.thread, &cf.running, &cf.cancel, &cf.timer);
    for (int i = 0; i < cf.total; ++i) free(cf.jobs[i].track);
    free(cf.jobs);
    cf.jobs = 0;
    cf.total = cf.done = 0;
}

/* A playlist's rows whose file is gone (a moved or renamed file's row, which stock's playlist table
 * keeps), one flag a row of cf.tracks, read once as its songs load (to_tracks): marked Missing and
 * left out of the queue a row plays. 0 for an album's tracks, or with no memory for it. */
static unsigned char *gone __attribute__((section(".scratch")));

static void drop(void) {
    land_drop(); /* its shelf is fx.frame */
    stop();
    fx_close();
    if (cf.tracks) deque_destroy(cf.tracks);
    cf.tracks = 0;
    free(gone), gone = 0;
}

/* Sort, Cover Flow settings' Sort and the rated albums' card
 * (docs/internals.md#coverflow-sort): Album is the stock order;
 * Artist sorts by artist without a leading article, as every library list does (ringnav_sort_key),
 * then year, then album; Year in Playback settings' Year order (year_sql), undated last; Recently
 * Added by the newest song's time_create; Most Played by the album's listens (library_lists.c
 * album_plays); Random by playback.c's rand_below, reshuffled whenever the list is rebuilt. Ties
 * keep the stock order, and the Unknown row stays last. Ranks come from ALBUM_SQL with another
 * ORDER BY (toolsQueryDbTable without its name sort), matched back to the rows by album_cmp. */
#define SORT_FILE PEQ_ROOT "/mnt/data/ringnav-coversort"
/* The rated albums' Sort: most hearts first, Album, Artist, Year, then Most Played. */
#define RATED_SORT_FILE PEQ_ROOT "/mnt/data/ringnav-ratedsort"
static const unsigned char rated_sorts[] = { SORT_RATING, SORT_ALBUM, SORT_ARTIST, SORT_YEAR,
                                             SORT_PLAYED };
/* The library's Sort: Year after Artist; saved values are the enum's. */
static const unsigned char all_sorts[] = { SORT_ALBUM, SORT_ARTIST, SORT_YEAR,
                                           SORT_ADDED, SORT_PLAYED, SORT_RANDOM };
static const char *const sort_names[] = {
    N_("Sort: Album"),       N_("Sort: Artist"), N_("Sort: Recently Added"),
    N_("Sort: Most Played"), N_("Sort: Random"), N_("Sort: Rating"),
    N_("Sort: Year")
};
const char *sort_text(int sort) { return tr(sort_names[sort]); } /* "Sort: Album" */
/* The page's own orders. */
static const unsigned char *page_sorts(unsigned *n) {
    *n = cf.scoped ? sizeof rated_sorts : sizeof all_sorts;
    return cf.scoped ? rated_sorts : all_sorts;
}
/* The order step after cf.sort (dir 1), or cf.sort itself (0), in the page's own orders; an
 * order not among them is the first (Album, or the rated albums' Rating). */
static int sort_next(int dir) {
    unsigned n, i = 0;
    const unsigned char *o = page_sorts(&n);
    while (i < n && o[i] != cf.sort) ++i;
    return i == n ? o[0] : o[(i + (unsigned)dir) % n];
}

widget_t *text(widget_t *parent, int x, int y, int w, int h) {
    widget_t *label = hscroll_label_create(parent, x, y, w, h);
    widget_use_style(label, "s_scrlabel_white20c");
    set_hscroll_label_attribute(label);
    widget_set_prop_int(label, "loop", 1);
    return label;
}

/* A black page named name, with its destroy (given the page) and Return handlers; 0 when none. */
widget_t *page_open(const char *name, int (*closed)(void *, event_t *),
                    int (*keyup)(void *, event_t *)) {
    widget_t *page = window_create(0, 0, 0, 0, 0);
    if (!page) return 0;
    widget_set_name(page, name);
    widget_set_prop_int(page, "style:normal:bg_color", (int)0xff000000u);
    widget_on(page, EVT_DESTROY, closed, page);
    widget_on(page, EVT_KEY_UP, keyup, 0);
    motion_open(page, name);
    return page;
}

#define TITLE_ON_SHOW 0 /* page_title's n when the caller writes the title again */

/* A page's title row, the theme's height. 0: the bar holds the caption, and this hidden label is
 * what it reads, unless the page also needs it as a first line, a row high: with no rows (n 0),
 * when it's all the page says, or when it doesn't fit the bar's box (bar_title_fits). */
widget_t *page_title(widget_t *body, const char *caption, int n) {
    const theme_t *T = theme();
    int x = T->page_x, w = 375 - 2 * x;
    widget_t *title = text(body, x, 0, w, T->page_title_h);
    widget_set_text_utf8(title, caption);
    if (T->page_title_h) return title;
    widget_set_name(title, PAGE_TITLE);
    if (n && bar_title_fits(title)) {
        widget_set_visible(title, 0, 0);
    } else {
        widget_use_style(title, "s_scrlabel_white20l");
        widget_move_resize(title, x, 0, w, T->page_row);
        theme_font(title, ROLE_TITLE, FONT_ROW);
    }
    return title;
}

/* A list view in parent from y, w wide and at most h high, for n item_h rows; its scroll view. */
static widget_t *rows_view(widget_t *parent, int y, int w, int h, int n, int item_h) {
    int rows = n * item_h < h ? n * item_h : h;
    widget_t *lv = list_view_create(parent, 0, y, w, rows);
    widget_set_prop_int(lv, "item_height", item_h);
    /* The theme's default list_view is a light card; stock pages paint theirs black inline. */
    widget_set_prop_int(lv, "style:normal:bg_color",
                        parent == fl.panel && card_theme_glass() ? 0 : (int)0xff000000u);
    widget_set_prop_int(lv, "style:normal:border_color", 0);
    widget_t *view = scroll_view_create(lv, 0, 0, w, rows);
    widget_set_prop_int(view, "yslidable", 1);
    widget_set_prop_int(view, "xslidable", 0);
    widget_set_prop_int(view, "virtual_h", n * item_h);
    return view;
}

/* The peq_ui.c page: a title bar (*title, unless 0: its caller writes it again, so it stays on
 * show) over n item_h rows (page_h) in body, down to the page's bottom (the last row's selection
 * meets the screen's edge) or shrunk so the list's white background never shows below a short
 * list. */
widget_t *page_list(widget_t *page, widget_t *body, widget_t **title, const char *caption, int n,
                    int item_h) {
    int h = widget_get_prop_int(page, "h", client_h());
    item_h = page_h(item_h);
    widget_destroy_children(body);
    widget_set_visible(body, 1, 0);
    widget_t *t = page_title(body, caption, title ? TITLE_ON_SHOW : n);
    if (title) *title = t;
    widget_t *view = rows_view(body, I(t, W_H), 375, h - I(t, W_H), n, item_h);
    if (!theme()->page_title_h) bar_title_sync(page);
    widget_invalidate_force(page, 0);
    return view;
}

/* page_list for a page with a name of its own and a message for no rows (page_empty): the bar still
 * reads the name. */
widget_t *page_list_or(widget_t *page, widget_t *body, const char *name, const char *none, int n,
                       int item_h) {
    widget_t *view = page_list(page, body, 0, n ? name : none, n, item_h);
    if (!n) page_empty(body, name);
    return view;
}

/* The stock page_list heights, 48 a row and 64 a row with a detail, as the theme's. */
int page_h(int h) {
    const theme_t *T = theme();
    return h == 64 ? T->page_detail : h == 48 ? T->page_row : h;
}

/* The theme's page rows' text column. */
int page_x(void) { return theme()->page_x; }

/* A page_list caption written again, and the bar's when it holds it. */
void page_retitle(widget_t *page, widget_t *title, const char *caption) {
    widget_set_text_utf8(title, caption);
    if (!theme()->page_title_h) bar_title_sync(page);
}

static widget_t *list(const char *title, int n) {
    return page_list(cf.page, cf.body, &cf.title, title, n, 48);
}

/* One row of a page_list (48px, the theme's page_h) or, with a detail (library_lists.c's Most
 * Played), a taller one: the caption over the detail in 16px #AAAAAA, stock's s_scrlabel_gray24l
 * grey, in the theme's boxes and fonts. Under a theme's separators an empty detail centres the
 * caption above them, its label kept for whoever writes it. iPod left-aligns them, as every stock
 * list. Returns the row. */
widget_t *page_row_detail(widget_t *view, int index, const char *caption, const char *detail,
                          int (*click)(void *, event_t *)) {
    const theme_t *T = theme();
    int h = page_h(detail ? 64 : 48), x = T->page_x, w = 375 - 2 * x,
        sep = detail && !*detail ? T->sep[0].n : 0;
    widget_t *item = list_item_create(view, 0, index * h, 375, h);
    widget_use_style(item, "s_listitem_black");
    widget_t *label = text(item, x, !detail || sep ? 0 : T->page_cap_y, w,
                           !detail ? h
                           : sep   ? h - sep
                                   : T->page_cap_h);
    widget_use_style(label, "s_scrlabel_white20l");
    widget_set_text_utf8(label, caption);
    theme_font(label, detail ? ROLE_TALL : ROLE_TITLE, FONT_ROW);
    if (detail) {
        if (T->sep[0].n) widget_set_name(item, PAGE_TALL);
        label = text(item, x, T->page_det_y, w, T->page_det_h);
        widget_use_style(label, "s_scrlabel_white20l");
        widget_set_prop_int(label, "style:normal:text_color", (int)0xffaaaaaau);
        widget_set_prop_int(label, "style:normal:font_size", 16);
        widget_set_text_utf8(label, detail);
        theme_font(label, ROLE_META, FONT_ROW);
    }
    widget_on(item, EVT_CLICK, click, (void *)(long)index);
    return item;
}

/* Stock's list_into chevron at the right of a full-width row h high, as the Library's (its glyph
 * at x 322 to 332), the row's labels narrowed to end before it. Shared with peq_ui.c. */
void row_into(widget_t *item, int h) {
    for (unsigned i = 0, n = widget_count_children(item); i < n; ++i) {
        widget_t *label = widget_get_child(item, i);
        widget_move_resize(label, I(label, W_X), I(label, W_Y), 316 - I(label, W_X), I(label, W_H));
    }
    widget_t *into = image_create(item, 302, 0, 50, h);
    image_base_set_image(into, "list_into");
    if (theme()->chevron_sel) widget_set_visible(into, 0, 0); /* the selection's chevron instead */
}

/* A page_row_detail row that opens another page, with row_into's chevron. An empty detail centres
 * the caption in its 64px row, beside the chevron. */
widget_t *page_row_detail_into(widget_t *view, int index, const char *caption, const char *detail,
                               int (*click)(void *, event_t *)) {
    widget_t *item = page_row_detail(view, index, caption, detail, click);
    const theme_t *T = theme();
    int h = page_h(detail ? 64 : 48);
    if (detail && !*detail)
        widget_move_resize(widget_get_child(item, 0), T->page_x, 0, 375 - 2 * T->page_x,
                           h - T->sep[0].n);
    row_into(item, h);
    return item;
}

void page_row_into(widget_t *view, int index, const char *caption,
                   int (*click)(void *, event_t *)) {
    page_row_detail_into(view, index, caption, 0, click);
}

/* clip: the canvas clip, read into old, narrowed to x, y, w, h; false when nothing shows. Shared
 * with navigation.c. */
int clip_within(canvas_t *canvas, int *old, int *clip, int x, int y, int w, int h) {
    canvas_get_clip_rect(canvas, old);
    clip[0] = old[0] > x ? old[0] : x;
    clip[1] = old[1] > y ? old[1] : y;
    clip[2] = (old[0] + old[2] < x + w ? old[0] + old[2] : x + w) - clip[0];
    clip[3] = (old[1] + old[3] < y + h ? old[1] + old[3] : y + h) - clip[1];
    if (clip[2] < 0) clip[2] = 0;
    if (clip[3] < 0) clip[3] = 0;
    return clip[2] && clip[3];
}

/* Stock pattern (album rows, Now Playing): load the file, set it, drop the load's reference, so the
 * next paint decodes the file again rather than a stale cached copy. Returns 0 when the load fails,
 * as for the empty "no art" marker. size, if given, gets the image's width and height (bitmap_t
 * w @0, h @4). Shared with source.c. */
int image_show(widget_t *img, const char *url, unsigned *size) {
    unsigned bitmap[64]; /* bitmap_t */
    if (widget_load_image(img, url, bitmap)) return 0;
    if (size) size[0] = bitmap[0], size[1] = bitmap[1];
    image_base_set_image(img, url);
    widget_unload_image(img, bitmap);
    widget_invalidate_force(img, 0); /* A reused file URL still contains new pixels. */
    return 1;
}

static int floor_div(int a, int b) { /* floor division, b > 0 */ return a / b - (a % b < 0); }

/* The visual position from the slide_menu's index and live offset (the wheel's animator): album c
 * (of n) at the centre and frac past it. Stock completion commits index - offset / stride. */
int visual(widget_t *s, int n, int *c, int *frac) {
    int stride = slide_menu_item_width(s) + I(s, SLIDE_SPACER), d = -I(s, SLIDE_OFFSET);
    if (n <= 0 || stride <= 0) return 0;
    int q = floor_div(2 * d + stride, 2 * stride);
    *frac = (d - q * stride) * CF_ONE / stride;
    *c = ((I(s, SLIDE_INDEX) + q) % n + n) % n;
    return stride;
}

/* An artist's albums and the playlists stop at both ends (home_step bounces there): a ring of one
 * or two would otherwise repeat round the shelf. */
int coverflow_bounded(widget_t *w) {
    return w && w == cf.slide &&
           (cf.scoped == ARTIST_ALBUMS || cf.scoped == PLAYLISTS || cf.scoped == APP_COVERS);
}
int coverflow_slide(widget_t *w) { return w && w == cf.slide; }

/* Touch (docs/internals.md#coverflow-depth). The slide_menu stays insensitive: the covers' view
 * takes the touch and moves the offset itself, so stock's drag and throw never run. A drag follows
 * the finger, CF_DRAG_PX an album; the release glides on at the finger's speed, decelerating,
 * through the wheel's own animator (carousel_glide), to the cover that speed reaches; a tap brings
 * a side cover to the centre or opens the centre one. A touch while the covers move stops them.
 * The press is the covers' view's; the moves and the release are the page's, so a release off the
 * covers still ends the touch, and one never seen ends at the next key (coverflow_lost_touch). */
#define CF_SAMPLES 8

/* EASE_FOLLOW (docs/internals.md#coverflow-step): a step follows its goal, critically damped, so a
 * tick moves the goal and never the speed. Over s time constants from the live offset, d px short
 * of the goal with speed v, what is left is (d + (d - v tau) s) e^-s, and the animator's share is
 * 1 - (1 + a s) e^-s with a = 1 - v tau / d. Run by stock's animator, as a float easing. */
static struct {
    int d, tau;
    float a, span; /* span: the run's length, in time constants */
} ff __attribute__((section(".scratch")));

/* e^-s, s under 256: (e^(-s/256))^256, smooth and falling, about .1% over at s = 7. */
float ff_decay(float s) {
    float x = 1 - s / 256 + s * s / 131072;
    for (int i = 0; i < 8; ++i) x *= x;
    return x;
}
float coverflow_follow(float k) {
    if (k >= 1) return 1;
    float s = k * ff.span;
    return 1 - (1 + ff.a * s) * ff_decay(s);
}
/* A run d px long at time constant tau ms, picking up the speed elapsed ms into the last one (< 0:
 * from rest). Returns its ms: until within half a px of the goal, as stock's update truncates, so
 * the share's jump to 1 is one whole px at most. A goal right ahead of a cover too fast to stop for
 * it (a < 0) gives up the speed it can't use. */
int coverflow_follow_aim(int d, int tau, int elapsed) {
    float a = 1, e = 1, s = 0, size = (float)ABS(d);
    if (elapsed >= 0 && d) {
        s = (float)elapsed / (float)ff.tau;
        float v = (float)ff.d * (1 - ff.a + ff.a * s) * ff_decay(s) / (float)ff.tau;
        a = 1 - v * (float)tau / (float)d;
        if (a < 0) a = 0;
    }
    s = 0;
    do {
        s += .25f;
        e *= .7788008f; /* e^-1/4 */
    } while (size * (1 + a * s) * e > .5f);
    ff.d = d, ff.tau = tau, ff.a = a, ff.span = s;
    return (int)(s * (float)tau);
}
static struct {
    int down, drag, caught, x, y, from, n; /* from: the offset at the press, or the drag's start */
    int sx[CF_SAMPLES];
    unsigned st[CF_SAMPLES];
} tc __attribute__((section(".scratch")));

/* A finger on the covers: they move with it, or are held where it caught them, or follow the
 * position bar's scrub */
int touched(void) { return tc.down || coverflow_position_held(); }

int stride_of(widget_t *s) { return slide_menu_item_width(s) + I(s, SLIDE_SPACER); }
static int round_stride(int off, int stride) {
    return floor_div(2 * off + stride, 2 * stride) * stride;
}

/* An artist's albums give past an end as iOS's rubber band, x * 0.55 / (1 + x * 0.55 / D) with
 * D 2/5 of a stride, so the centre never reaches past half a cover (visual() would wrap there);
 * not rubber: they stop at the end. mode 0 clamps, 1 gives the rubber band, -1 bound's inverse past
 * an end: a touch catching the rubber band (or a wheel bounce) drags on from where it shows, not
 * from a band stretched again. */
static int bound(int off, int stride, int mode) {
    widget_t *s = cf.slide;
    if (!coverflow_bounded(s)) return off;
    int i = I(s, SLIDE_INDEX), hi = i * stride,
        lo = (i + 1 - (int)widget_count_children(s)) * stride;
    int edge = off > hi ? hi : off < lo ? lo : off, x = off - edge, a = ABS(x), d = 2 * stride / 5;
    if (!x || mode == 0) return edge;
    if (mode > 0) {
        a = a * 11 * d / (a * 11 + 20 * d);
        return edge + (x < 0 ? -a : a);
    }
    if (a >= d) return off;
    a = 20 * d * a / (11 * (d - a));
    return edge + (x < 0 ? -a : a);
}

/* px/s over the last 100 ms of moves; 0 if the finger rested CF_STILL_MS before lifting. */
static int velocity(unsigned now) {
    int last = (tc.n - 1) % CF_SAMPLES, first = last;
    if (!tc.n || now - tc.st[last] > CF_STILL_MS) return 0;
    for (int k = 1; k < (tc.n < CF_SAMPLES ? tc.n : CF_SAMPLES); ++k) {
        int j = (tc.n - 1 - k) % CF_SAMPLES;
        if (tc.st[last] - tc.st[j] > 100) break;
        first = j;
    }
    int dt = (int)(tc.st[last] - tc.st[first]),
        v = dt ? (tc.sx[last] - tc.sx[first]) * 1000 / dt : 0;
    return v > CF_VMAX ? CF_VMAX : v < -CF_VMAX ? -CF_VMAX : v; /* a burst of queued moves */
}

static void sample(int x, unsigned t) {
    tc.sx[tc.n % CF_SAMPLES] = x, tc.st[tc.n % CF_SAMPLES] = t;
    ++tc.n;
}

/* When the event was posted: moves queued behind a frame are dispatched together, but keep their
 * own times. 0 (unstamped) takes the dispatch time. */
static unsigned stamp(event_t *event) {
    unsigned t = (unsigned)I(event, EVENT_TIME);
    return t ? t : time_now_ms();
}

/* The covers glide on from the release (v px/s, 0 to settle) to a whole cover: where the speed
 * carries them in CF_PROJECT_MS, never back against a flick, starting at the finger's speed. */
static void release(int v) {
    widget_t *s = cf.slide;
    int stride = stride_of(s), live = I(s, SLIDE_OFFSET);
    if (stride <= 0) return;
    int vo = v * stride / CF_DRAG_PX, goal = round_stride(live + vo * CF_PROJECT_MS / 1000, stride);
    int flick = ABS(v) >= CF_FLICK;
    if (flick && v > 0 && goal < -floor_div(-live, stride) * stride)
        goal = -floor_div(-live, stride) * stride;
    if (flick && v < 0 && goal > floor_div(live, stride) * stride)
        goal = floor_div(live, stride) * stride;
    goal = bound(goal, stride, 0);
    if (goal == live && !live && !P(s, SLIDE_ANIMATOR)) { /* at rest already: the still frame */
        widget_invalidate_force(s, 0);
        return;
    }
    int d = ABS(goal - live), a = ABS(vo), ahead = (goal > live && v > 0) || (goal < live && v < 0);
    unsigned ms = ahead ? (unsigned)(3000 * d / a) : CF_SETTLE_MS; /* cubic out: 3 d / v */
    carousel_glide(s, goal,
                   ms < CF_SETTLE_MS   ? CF_SETTLE_MS
                   : ms > CF_GLIDE_MAX ? CF_GLIDE_MAX
                                       : ms,
                   EASE_CUBIC_OUT);
}

/* A tap at rest: the cover drawn under it comes to the centre, or opens if it is there. */
static void tap(int x, int y) {
    widget_t *s = cf.slide;
    int n = (int)widget_count_children(s), c, frac, xy[2] = { x, y };
    int stride = visual(s, n, &c, &frac);
    if (!stride) return;
    widget_to_local(s, xy);
    int j = fx.frame ? coverflow_hit(frac, xy[0], xy[1])
            : ABS(xy[0] - CF_CX) < ART_SIZE / 2 && xy[1] >= 0 && xy[1] < ART_SIZE
                ? 0
                : CF_MISS; /* the flat fallback: the centre cover only */
    if (j == CF_MISS || (coverflow_bounded(s) && (unsigned)(c + j) >= (unsigned)n)) return;
    if (!j && !frac)
        pick((void *)(long)c, 0);
    else
        carousel_glide(s, round_stride(I(s, SLIDE_OFFSET), stride) - j * stride, CF_TAP_MS,
                       SLIDE_EASING);
}

int covers_live(void) { return cf.slide && cf.screen == COVERS && !cf.timer; }

/* The touch ends at now: a drag glides on (thrown unless aborted), a stopped glide settles, a
 * still touch is a tap. Off the covers (a screen change mid-touch) they still settle on a whole
 * cover. */
static void lift(int aborted, unsigned now) {
    if (!tc.down) return;
    tc.down = 0;
    if (!cf.slide) return;
    if (tc.drag || tc.caught || !covers_live())
        release(tc.drag && !aborted && covers_live() ? velocity(now) : 0);
    else if (!aborted)
        tap(tc.x, tc.y);
}

static int touch(void *ctx, event_t *event) {
    int type = I(event, EVENT_TYPE), x = I(event, EVENT_X), y = I(event, EVENT_Y);
    if (type == EVT_POINTER_DOWN) {
        lift(1, 0); /* a release the input queue dropped */
        coverflow_position_lift();
        /* Only after the lift are the covers still while th_beat's count drains. */
        if (th.on && !th.finger && pod_value(POD_REDUCE_MOTION)) coverflow_wheel_land();
        if (!covers_live() || th.on) return 0;        /* the thumb's covers settle first */
        if (coverflow_position_press(x, y)) return 0; /* the position bar's scrub */
        widget_animator_t *a = P(cf.slide, SLIDE_ANIMATOR);
        if (a) widget_animator_pause(a); /* caught where it is */
        tc = (typeof(tc)){ .down = 1,
                           .caught = a != 0,
                           .x = x,
                           .y = y,
                           .from = bound(I(cf.slide, SLIDE_OFFSET), stride_of(cf.slide), -1) };
        return 0;
    }
    if (coverflow_position_touch(type, x, y)) return 0;
    if (!tc.down) return 0;
    if (type == EVT_POINTER_UP_BEFORE || type == EVT_POINTER_ABORT) {
        lift(type == EVT_POINTER_ABORT, stamp(event));
        return 0;
    }
    if (type != EVT_POINTER_MOVE_BEFORE || !covers_live()) return 0;
    int dx = x - tc.x, dy = y - tc.y;
    if (!tc.drag) {
        if (ABS(dx) < CF_SLOP && ABS(dy) < CF_SLOP) return 0;
        if (ABS(dy) > ABS(dx)) { /* up or down: stock's (the Quick Settings pull-down) */
            lift(1, 0);
            return 0;
        }
        tc.drag = 1, tc.x = x, dx = 0; /* from here, so the covers don't jump the slop */
    }
    sample(x, stamp(event));
    int stride = stride_of(cf.slide);
    I(cf.slide, SLIDE_OFFSET) = bound(tc.from + dx * stride / CF_DRAG_PX, stride, 1);
    widget_invalidate_force(cf.slide, 0);
    return 0;
}

/* ringnav, at a key with no finger down: a touch whose release went unseen ends, so the wheel
 * and Centre act on the cover the covers settle on. */
void coverflow_lost_touch(void) {
    lift(1, 0);
    coverflow_position_lift();
}

static void cover(widget_t *img, unsigned i, int near) {
    char url[600] = "file://";
    near = near && art_url(url, i);
    if (tk_strcmp(widget_get_prop_str(img, "image", ""), near ? url : PLACEHOLDER) &&
        (!near || !image_show(img, url, 0)))
        image_base_set_image(img, PLACEHOLDER);
}

/* Classic's caption: both lines in its face, Now Playing's title's. */
static int caption_bold(void) { return theme()->font[ROLE_TITLE] == FONT_CLASSIC_LIGHT; }

/* A playlist's count, in buf of size: "1 song", "N songs". */
static const char *songs_text(char *buf, unsigned size, unsigned k) {
    tk_snprintf(buf, size, k == 1 ? tr("%u song") : tr("%u songs"), k);
    return buf;
}

/* Keep the last real cover in each view until power-off. Only the library's goes on the card. */
static int last_playlist, have_playlist; /* cd_num can be zero */
static unsigned last_rated;
static struct artist_place {
    unsigned id, album, also;
} recent_artists[16] __attribute__((section(".scratch")));

/* The open artist first, with a separate place in Also Appears On. */
static void select_artist(unsigned id) {
    unsigned i = 0, n = sizeof recent_artists / sizeof *recent_artists;
    while (i < n && recent_artists[i].id != id) ++i;
    struct artist_place place = i < n ? recent_artists[i] : (struct artist_place){ .id = id };
    if (i == n) --i;
    memmove(recent_artists + 1, recent_artists, i * sizeof place);
    recent_artists[0] = place;
}

static unsigned *album_place(void) {
    if (cf.scoped == ARTIST_ALBUMS)
        return cf.appearing ? &recent_artists[0].also : &recent_artists[0].album;
    if (cf.scoped == RATED_ALBUMS) return &last_rated;
    return &cf.saved_album;
}

/* Remember the cover as its caption changes, even mid-spin. At close the slide may be gone. */
void titles(unsigned c) {
    if ((int)c + 1 == cf.titled) return;
    cf.titled = (int)c + 1;
    int app = cf.scoped == APP_COVERS; /* an app's: its row's title and subtitle, no record */
    unsigned n = deque_size(cf.albums);
    void *r = c < n && !app ? deque_at(cf.albums, c) : (void *)0;
    const char *name = r ? P(r, REC_ALBUM) : 0, *by = r ? cover_artist(r) : "";
    if (app) name = addon_cover_text(c, 0), by = addon_cover_text(c, 1);
    char songs[64];
    if (r && cf.scoped == PLAYLISTS) {
        last_playlist = I(r, REC_DISC);
        have_playlist = 1;
        name = P(r, REC_TITLE);
        by = songs_text(songs, sizeof songs, playlist_songs(last_playlist));
    } else if (r)
        *album_place() = cf.scoped ? album_id(r) : album_key(r);
    unsigned k = c - n; /* a card's place among the cards */
    const char *card = k < (unsigned)ALSO_CARD                 ? N_("Also Appears On\xe2\x80\xa6")
                       : k < (unsigned)(ALSO_CARD + FAVS_CARD) ? N_("Favourites")
                                                               : N_("All Albums");
    widget_set_text_utf8(cf.name, r || app                     ? name ?: ""
                                  : cf.scoped == ARTIST_ALBUMS ? tr(card)
                                                               : tr(sort_names[cf.sort]));
    widget_set_text_utf8(cf.artist, by); /* NULL leaves the old one */
    if (caption_bold()) {                /* by its text */
        theme_font(cf.name, ROLE_NP, FONT_ROW);
        theme_font(cf.artist, ROLE_NP, FONT_ROW);
    }
    /* Stock draws even a centred caption at -xoffset: a long one's scroll would shift the next
     * left. */
    widget_set_prop_int(cf.name, "xoffset", 0);
    widget_set_prop_int(cf.artist, "xoffset", 0);
}

static int changed(void *ctx, event_t *event) {
    unsigned n = widget_count_children(cf.slide), c = (unsigned)I(cf.slide, SLIDE_INDEX);
    for (unsigned i = 0; !fx.frame && i < n; ++i) { /* the flat fallback's own images */
        unsigned d = i > c ? i - c : c - i;
        cover(widget_get_child(cf.slide, i), i, d <= ART_NEAR || n - d <= ART_NEAR);
    }
    cf.titled = 0; /* a commit always writes them */
    titles(c);
    return 0;
}

/* The centre cover the frame last drew, named outside the paint. */
int retitle(const void *unused) {
    cf.title_timer = 0;
    if (cf.slide && cf.screen == COVERS && !th.on) titles((unsigned)fx.c);
    return 0;
}

/* A card palette's ink is final. Refit both captions when its half changes. */
void coverflow_inks(void) {
    if (!cf.covers) return;
    text_ink(cf.name, 0xff000000u | flat_page_ink(), 1);
    text_ink(cf.artist, 0xff000000u | flat_quiet[ipod_light()], 1);
}

/* One child per album plus the cards (CARDS), moved by the wheel and by touch on the covers' view
 * (touch); the slide_menu itself takes no touch. With depth it spans the frame, so every step
 * repaints all of it, and its cfs.view_h square items with a negative spacer move one album per
 * the theme's stride in px; the children stay empty under the frame. The flat fallback is the
 * stock images, 160 px, as before. ponytail: one child per album; if large libraries lag,
 * virtualize to a recycled window of children. */
static void covers(int dir) {
    cf.screen = COVERS;
    if (cf.text_albums) {
        unsigned n = deque_size(cf.albums);
        widget_t *view = list(tr("Albums"), (int)n);
        for (unsigned i = 0; i < n; ++i)
            page_row_into(view, (int)i, P(deque_at(cf.albums, i), REC_ALBUM), pick);
        page_push(view, dir);
        return;
    }
    widget_set_visible(cf.body, 0, 0);
    if (!cf.covers) {
        coverflow_position_reset();
        widget_factory_t *f = widget_factory();
        int depth = fx_open();
        cf.covers = widget_factory_create_widget(f, "view", cf.page, 0, 0, 375, client_h());
        cf.slide = widget_factory_create_widget(f, "slide_menu", cf.covers, 0, depth ? 0 : 24, 375,
                                                depth ? cfs.view_h : ART_SIZE);
        if (depth) slide_menu_set_spacer(cf.slide, cfs.stride - cfs.view_h);
        widget_set_sensitive(cf.slide, 0);
        unsigned n = deque_size(cf.albums) + CARDS;
        /* the card to centre is gone: Show Action Covers turned off in Settings over the build */
        if (cf.album >= (int)n) cf.album = (int)n - 1;
        for (unsigned i = 0; i < n; ++i) {
            widget_t *img = image_create(cf.slide, 0, 0, 0, 0);
            image_set_draw_type(img, 4); /* scale_auto, as the stock cover rows */
            if (!depth) image_base_set_image(img, PLACEHOLDER);
            widget_set_prop_int(img, "clickable", 1);
            widget_on(img, EVT_CLICK, pick, (void *)(long)i);
        }
        /* Album over artist under the frame, white and larger, then grey, clear of the rounded
         * glass (docs/ipod.md#cover-flow). */
        cf.name = text(cf.covers, CF_EDGE, cfs.text_y, 375 - 2 * CF_EDGE, CF_NAME_H);
        widget_set_prop_int(cf.name, "style:normal:font_size", cfs.name_px);
        cf.artist =
            text(cf.covers, CF_EDGE, cfs.text_y + cfs.artist_y, 375 - 2 * CF_EDGE, CF_ARTIST_H);
        widget_set_prop_int(cf.artist, "style:normal:font_size", cfs.artist_px);
        if (card_theme_glass())
            coverflow_inks();
        else
            widget_set_prop_int(cf.artist, "style:normal:text_color",
                                !caption_bold() ? (int)CF_GREY
                                : ipod_light()  ? (int)0xffffffffu /* the ink, as the album's */
                                                : (int)CF_GREY_BOLD);
        slide_menu_set_value(cf.slide, cf.album);
        widget_on(cf.slide, EVT_VALUE_CHANGED, changed, 0);
        tc.down = th.on = 0; /* a touch or thumb on the covers these replace */
        changed(0, 0);
        widget_on(cf.covers, EVT_POINTER_DOWN, touch, 0); /* the rest: open_page */
    }
    home_show(cf.covers, 1);
    widget_invalidate_force(cf.page, 0);
}

static int playlists_again(const void *unused);
static unsigned pl_again __attribute__((section(".scratch"))); /* playlists_again's own */
static int to_covers(const void *unused) {
    cf.timer = 0;
    cf.faving = 0;
    stop();
    covers(-1); /* the text list's only way back here is from its tracks */
    if (cf.scoped == PLAYLISTS) rearm(&pl_again, playlists_again, 0); /* edits from the panel */
    return 0;
}

static int cancel_row(void *ctx, event_t *event) {
    rearm(&cf.timer, to_covers, 0);
    return 0;
}
/* USB storage takes the card (ringnav_usbmode, over this page): the build, which writes ART_DIR,
 * ends after the album in hand, and the covers show, as after Cancel. */
void coverflow_card_away(void) {
    if (!cf.running) return;
    stop();
    rearm(&cf.timer, to_covers, 0);
}

static int poll(const void *unused) {
    cf.timer = 0;
    if (cf.done == cf.total) return to_covers(0); /* stop() joins the thread's last steps */
    reset_poweroptions_timer(1, 1, 0);            /* standby, auto power-off: not mid-build */
    char progress[128];
    tk_snprintf(progress, sizeof(progress), tr("Preparing artwork\xe2\x80\xa6 %d/%d"), cf.done,
                cf.total);
    page_retitle(cf.page, cf.title, progress);
    cf.timer = timer_add(poll, 0, 250);
    return 0;
}

/* A cold open's progress (docs/internals.md#watchdog): a line per phase, synced to /mnt/data and
 * removed when load() ends, so one left at boot names the phase a stalled open reached. Only an
 * open that queries the albums or finds albums without art writes it (cf_cold); a warm one, the
 * usual, writes nothing. A few lines per open: flash, never per album. */
#define CF_TRACE PEQ_ROOT "/mnt/data/q2-cf-trace"
static int cf_traced; /* this open is a cold one */
static void cf_trace(unsigned t0, const char *what, unsigned a, unsigned b) {
    if (!cf_traced) return;
    char line[96];
    int n = b ? snprintf(line, sizeof line, "%s%u/%u %u ms\n", what, a, b, time_now_ms() - t0)
              : snprintf(line, sizeof line, "%s%u %u ms\n", what, a, time_now_ms() - t0);
    void *f = fopen(CF_TRACE, "a");
    if (!f) return;
    fwrite(line, 1, n, f);
    fflush(f);
    fsync(fileno(f));
    fclose(f);
}
/* From here this open traces, from a fresh file's "start". */
static void cf_cold(unsigned t0) {
    if (cf_traced) return;
    cf_traced = 1;
    unlink(CF_TRACE);
    cf_trace(t0, "start albums=", cf.stock ? deque_size(cf.stock) : 0, 0);
}

/* On open: the albums, then art for the ones with no cache file (PictureFlow's first-launch build;
 * later opens resume). The albums are queried again only after the library changed (or Refresh
 * Cover Flow): stock's sort converts both names to pinyin on every comparison. */
static void load_albums(unsigned t0);
static void load(void) {
    unsigned t0 = time_now_ms();
    cf_traced = 0;
    load_albums(t0);
    if (cf_traced) unlink(CF_TRACE);
}
/* The queue's song coverflow_tail last saw, and its album's index in albums, or -1. */
static struct {
    void *song;
    int at;
} tail __attribute__((section(".scratch")));
/* Hide Duplicate Albums as cf.stock was built: a change builds it again at the next open. */
static int stock_dups;
/* Home's album count, from cf.stock unless it hides copies (they count on Home), or -1. */
int coverflow_count(unsigned gen) {
    return cf.stock && !cf.scoped && cf.albums_gen == gen && !stock_dups ? (int)deque_size(cf.stock)
                                                                         : -1;
}
static void load_albums(unsigned t0) {
    /* taken whatever this load shows; no card to centre once Show Action Covers is turned off */
    int on_sort = cf.on_sort && CARDS, held = cf.held_id;
    cf.on_sort = cf.held_id = 0;
    if (cf.resort && !cf.scoped) { /* Sort changed: its order read again */
        cf.resort = cf.sort_read = 0;
        if (cf.albums && cf.albums != cf.stock) deque_destroy(cf.albums);
        cf.albums = 0;
    }
    drop();
    coverflow_position_reset();
    widget_destroy_children(cf.page);
    cf.covers = cf.slide = cf.name = cf.artist = 0; /* destroyed with the page's children */
    /* the playlists' read again keep their place, and an app's covers the one they are given */
    if (cf.scoped != PLAYLISTS && cf.scoped != APP_COVERS) cf.album = 0;
    cf.body =
        widget_factory_create_widget(widget_factory(), "view", cf.page, 0, 0, 375, client_h());
    int n = 0;
    unsigned gen = library_gen, failed = library_failed;
    if ((cf.albums_gen != gen || stock_dups != pod_value(POD_CF_DUP_ALBUMS)) && !cf.scoped)
        drop_albums();
    if (cf.scoped)
        n = (int)deque_size(cf.scoped == RATED_ALBUMS ? cf.stock : cf.albums);
    else if (cf.stock)
        n = (int)deque_size(cf.stock);
    else if (!library_scanning()) {
        cf_cold(t0);
        cf.stock = staged(albums, 0, &n);
        cf_trace(t0, "staged albums=", n, 0);
        if (n > 0) {
            cf.stock = album_copies(cover_albums(cf.stock));
            cf_trace(t0, "music_albums albums=", deque_size(cf.stock), 0);
        }
        cf.albums_gen = gen, stock_dups = pod_value(POD_CF_DUP_ALBUMS);
        n = (int)deque_size(cf.stock);
    }
    if (cf.albums && !cf.scoped && (cf.sort == SORT_YEAR || cf.sort == SORT_ARTIST) &&
        (cf.year_old !=
             pod_value(POD_YEAR_OLD) || /* Year order changed, or Artists for its names */
         (cf.sort == SORT_ARTIST && cf.artists != I(artist_type, 0)))) {
        if (cf.albums != cf.stock) deque_destroy(cf.albums);
        cf.albums = 0;
    }
    if (n > 0 && !cf.albums) {
        if (!cf.sort_read) BLOB_IO(SORT_FILE, cf.sort, 0), cf.sort_read = 1;
        cf.sort = sort_next(0);
        cf.albums = sorted();
        cf_trace(t0, "sorted albums=", deque_size(cf.albums), 0);
    }
    /* A failed read can leave part of the list, or of its order: read again at the next open. */
    if (failed != library_failed) cf.albums_gen = ~gen;
    if (n <= 0) {
        drop_albums();      /* only a real list is kept */
        cf.screen = COVERS; /* Return goes Home */
        list(tr("Update Library first"), 0);
        return;
    }
    unsigned count = deque_size(cf.albums);
    if (cf.text_albums || cf.scoped == PLAYLISTS || cf.scoped == APP_COVERS) {
        covers(
            0); /* a text list needs no art; playlist_art.c builds a playlist's, an app its own */
        return;
    }
    if (!cf.scoped && !cf.saved_album) BLOB_IO(LAST_ALBUM, cf.saved_album, 0);
    unsigned saved = *album_place();
    /* The covers open on the queue's song's album, playing or not, when the list has it (#350),
     * else on the album they last centred. ponytail: a song with no album tag (a folder play's
     * records carry none) is never looked for, so those open on the last centre. */
    unsigned at, queued;
    void *now =
        P(mcl_pdeqplaylist, 0) && !on_sort && !held && !cf.scoped ? queue_now(&at, &queued) : 0;
    tail.song = now, tail.at = -1;
    if (now && !(P(now, REC_ALBUM) && *(const char *)P(now, REC_ALBUM))) now = 0;
    int playing = 0;
    art_strike(BUILDING);
    mkdir(ART_DIR, 0755);
    unsigned have, *keys = art_keys(&have); /* 0: nothing is built this open, the next retries */
    cf_trace(t0, "keys=", have, 0);
    cf.jobs = calloc(count, sizeof(job_t));
    unsigned char *shared = 0;
    for (unsigned i = 0; i < count; ++i) {
        if (i && !(i % 1000)) cf_trace(t0, "jobs ", i, count);
        void *r = deque_at(cf.albums, i);
        unsigned key = album_key(r);
        if (held ? I(r, REC_ID) == held : now && !album_cmp(r, now))
            cf.album = (int)i, playing = 1, now = 0;
        else if (saved && !on_sort && !playing && (cf.scoped ? album_id(r) : key) == saved)
            cf.album = (int)i;
        job_t *j = cf.jobs ? &cf.jobs[cf.total] : 0;
        if (j && keys && P(r, REC_PATH) && !has_key(keys, have, key) &&
            (j->track = strdup(P(r, REC_PATH)))) {
            cf_cold(t0);
            /* most opens build no cover, so the folders are found at the first job alone */
            if (!cf.total) shared = folders_shared(cf.albums, count);
            j->key = key;
            j->shared = shared ? shared[i] : 1; /* no memory: no cover.jpg that may be another's */
            ++cf.total;
        }
    }
    free(shared);
    free(keys);
    cf_trace(t0, "done jobs=", cf.total, count);
    if (playing && !held) tail.at = cf.album;
    if (on_sort) cf.album = (int)count; /* the Sort card, pressed again and again */
    cf.done = cf.cancel = 0;
    if (cf.total && card_space(ART_DIR) && !pthread_create(&cf.thread, 0, worker, 0)) {
        cf.running = 1;
        cf.screen = PREPARING;
        page_row_detail(list("", 1), 0, tr("Cancel"), 0, cancel_row);
        poll(0);
    } else
        to_covers(0);
}

/* Every UI pass: the queue's song moved to another album (Next, Previous, a track's end) while
 * the covers rest on its last one, so the covers follow it, a few albums at a tap's glide, farther
 * at once. Covers moved, held or showing another album are left alone, and so are the scoped
 * lists, the panel and the tracks; a song with no album tag is never looked for, as at open. */
void coverflow_tail(void) {
    if (!covers_live() || cf.scoped || fl.panel || th.on || touched() || !cf.albums) return;
    unsigned at, n;
    void *now = P(mcl_pdeqplaylist, 0) ? queue_now(&at, &n) : 0;
    if (now == tail.song) return;
    int was = tail.at, c = I(cf.slide, SLIDE_INDEX);
    tail.song = now, tail.at = -1;
    if (!now || !P(now, REC_ALBUM) || !*(const char *)P(now, REC_ALBUM)) return;
    for (unsigned i = 0, k = deque_size(cf.albums); i < k && tail.at < 0; ++i)
        if (!album_cmp(deque_at(cf.albums, i), now)) tail.at = (int)i;
    if (was < 0 || tail.at < 0 || tail.at == was || c != was || I(cf.slide, SLIDE_OFFSET) ||
        P(cf.slide, SLIDE_ANIMATOR))
        return;
    int d = tail.at - c, near = ABS(d) <= TAIL_GLIDE;
    carousel_glide(cf.slide, -d * stride_of(cf.slide), near ? CF_TAP_MS : 0, SLIDE_EASING);
    if (!near) widget_invalidate_force(cf.slide, 0);
}

/* Album queues use stock's album class (0xff10), never folder class 1: Folder Skip only acts on
 * class 1 and would load the next directory's untagged files. Stock resume rebuilds 0xff10 with
 * getMusicByAlbum from the resume record's album, which player_load_songlist fills for stock lists.
 */
void album_memory(void *r) {
    const char *album = P(r, REC_ALBUM);
    unsigned char *m = (unsigned char *)g_memory_info;
    m[0x60d] = !album || !*album; /* Unknown album */
    tk_snprintf((char *)m + 0x611, 0x100, "%s", album ? album : "");
}

/* Start a queue at idx with its playback class; playing_page copies dq synchronously. */
void play_folder(void *dq, int idx, int cls) {
    if (cls == 0xff10) album_memory(deque_at(dq, (unsigned)idx));
    struct {
        void *dq;
        int idx, cls, mode;
    } context = { dq, idx, cls, 2 };
    navigator_to_with_context("playing_page", &context);
}

static unsigned cover_load __attribute__((section(".scratch"))); /* playback_loads at its play */
/* A track row plays its queue (cf.tracks) from there: a playlist's songs as a song list
 * (0xf001), as 0xff10 would resume the first song's album and its own list's 0xff13 needs stock's
 * playlist set (docs/internals.md, Cover Flow scope), its load marked for Now Playing's More
 * (coverflow_playlist_queue). A playlist's gone rows stay out of it, the row itself aside (its file
 * was there at the press); play_folder's copy is made before the filtered deque goes. */
extern void albumskip_browsed(int, void *, void *); /* albumskip.c */
void coverflow_play(int row) {
    int cls = cf.scoped == PLAYLISTS || cf.faving ? 0xf001 : 0xff10, at = row;
    void *q = gone ? song_list() : cf.tracks;
    for (int i = 0, n = gone ? (int)deque_size(cf.tracks) : 0; i < n; ++i)
        if (gone[i] && i != row)
            at -= i < row;
        else
            _deque_push_back(q, deque_at(cf.tracks, (unsigned)i));
    /* Album Skip's order: the covers' */
    if (cf.scoped != PLAYLISTS && cf.scoped != ALBUM_TRACKS && !cf.faving && cf.albums &&
        (unsigned)cf.album < deque_size(cf.albums))
        albumskip_browsed(0xff10, cf.albums, deque_at(cf.albums, (unsigned)cf.album));
    play_folder(q, at, cls);
    if (q != cf.tracks) deque_destroy(q);
    if (cls == 0xf001) cover_load = playback_loads; /* its load, play_folder's */
    back_arm();
}

/* Minimal's and Modern's album name over its songs (a page_title_h), between two short 1 px rules
 * at the text's mid-line: each at most TITLE_RULE_W long, TITLE_RULE_GAP from the text, inside the
 * title's box. None for a side shorter than TITLE_RULE_MIN, a name that scrolls (wider than its
 * box less hscroll_label's two 2 px margins), or no canvas. White, which the style hook paints as
 * the half's ink, the name's. Placed again whenever cf.title's text changes. Measured in the
 * default face at cfs.name_px, as panel_fit measures. ponytail: the logical string is measured, so
 * a right-to-left name, drawn joined and mostly narrower, gets its rules further out than
 * TITLE_RULE_GAP, or none. */
#define TITLE_RULE_W 75
#define TITLE_RULE_GAP 12
#define TITLE_RULE_MIN 16
static void title_rules(void) {
    if (!theme()->page_title_h) return;
    canvas_t *canvas = widget_get_canvas(cf.title);
    const unsigned *s = widget_get_text(cf.title);
    int box = I(cf.title, W_W), w = 0;
    unsigned n = 0;
    while (s && s[n]) ++n;
    if (canvas && n) {
        canvas_set_font(canvas, (const char *)0, cfs.name_px);
        w = (int)(canvas_measure_text(canvas, s, n) + 0.5f);
    }
    int side = (box - w) / 2 - TITLE_RULE_GAP, len = side < TITLE_RULE_W ? side : TITLE_RULE_W,
        show = w > 0 && w + 4 <= box && len >= TITLE_RULE_MIN, x = I(cf.title, W_X);
    for (int i = 0; i < 2; ++i) {
        const char *name = i ? "title_rule_r" : "title_rule_l";
        widget_t *rule = widget_lookup(cf.body, name, 0);
        if (!rule && !show) continue;
        if (!rule) {
            rule = widget_factory_create_widget(widget_factory(), "view", cf.body, 0, 0, 0, 0);
            widget_set_name(rule, name);
            widget_set_prop_int(rule, "style:normal:bg_color", (int)0xffffffffu);
        }
        widget_set_visible(rule, show, 0);
        if (show)
            widget_move_resize(rule, i ? x + box - side : x + side - len, I(cf.title, W_H) / 2, len,
                               1);
    }
}

static int play(void *ctx, event_t *event) {
    unsigned t0 = (unsigned)time_now_ms();
    if (coverflow_landing()) return 0; /* picked already: its press runs */
    int i = (int)(long)ctx;
    void *t = deque_at(cf.tracks, (unsigned)i);
    if (!t || access(P(t, REC_PATH), 0)) { /* a gone file, or the card */
        page_retitle(cf.page, cf.title,
                     t && !access("/tmp/mmc_add", 0) ? tr("File not found")
                                                     : tr("Storage unavailable"));
        title_rules();
        return 0;
    }
    if (!land_start(t, i, t0)) coverflow_play(i);
    return 0;
}
/* The queue is a playlist's songs played from its cover, no queue loaded since: Now Playing's More
 * drops Delete (onlinematch.c), whose 0xf001 delete takes the song out of the library, not the
 * playlist. ponytail: RAM only, so after a restart the resumed queue's Delete shows and removes
 * from the library, as any song list's; a flag in the queue's snapshot would keep the mark. */
int coverflow_playlist_queue(void) { return cover_load && cover_load == playback_loads; }

/* A label's face at px, in every state the labels style: bold, the theme's (bold itself), by its
 * text as theme_font has it; else stock's regular, as the theme's rows' second lines. */
void panel_font(widget_t *label, int px, int bold) { /* shared with queue_menu.c */
    const char *face = bold ? theme_face(widget_get_text(label), -1, &px) : (const char *)0;
    font_weight_mark(label, bold && !face && caption_bold());
    face_states(label, face ? face : "default", px);
}

static widget_t *panel_label(widget_t *parent, int x, int y, int w, int h, const char *s, int px,
                             int bold) {
    widget_t *label = text(parent, x, y, w, h);
    widget_use_style(label, "s_scrlabel_white20l");
    widget_set_text_utf8(label, s);
    if (bold && track_panel_theme() != theme())
        font_as(label, track_panel_theme()->font[ROLE_TITLE], px, ROLE_TITLE, 0);
    else
        panel_font(label, px, bold);
    return label;
}

/* A row's title runs to its length's own text, not to the box reserved for the widest length: the
 * length is cut to its measured width plus hscroll_label's two 2 px margins (it scrolls a text
 * wider than its width less those), at the right margin, and the title ends PANEL_TIME_GAP before
 * it. No canvas, or a text that doesn't measure or fit the reserve: the reserve stands. ponytail:
 * measured once at the build, in the default face at 20 px, which is the label's. */
#define PANEL_TIME_GAP 8
static void panel_fit(widget_t *title, widget_t *time, unsigned n) {
    canvas_t *canvas = widget_get_canvas(time);
    if (!canvas) return;
    canvas_set_font(canvas, (const char *)0, 20);
    int w = (int)(canvas_measure_text(canvas, widget_get_text(time), n) + 0.5f);
    if (w <= 0 || w + 4 > I(time, W_W)) return;
    w += 4;
    widget_move_resize(time, BACK_W - 12 - w, 0, w, I(time, W_H));
    widget_resize(title, BACK_W - 12 - w - PANEL_TIME_GAP - 12, I(title, W_H));
}

/* The panel as it stands into fl.back, hidden after: painted by stock on an offline canvas of the
 * screen's size and format, at its screen place, as stock's window snapshots are, so the paint
 * hooks' coordinates hold. The screen's lcd is BGRA8888, as the frame. No canvas, or a layout not
 * the screen's: the paper, so the turn still runs; whether it was painted. */
int flip_capture(void) {
    canvas_t *c = canvas_offline_create(CF_VIEW_W, 320, LCD_BGRA8888);
    const unsigned *fb = 0;
    int rows = 0;
    if (c) {
        canvas_offline_begin_draw(c);
        int sy = I(cf.page, W_Y);
        canvas_translate(c, I(cf.page, W_X), sy);
        widget_set_visible(fl.panel, 1, 0);
        widget_layout(fl.panel);
        widget_paint(fl.panel, c);
        canvas_offline_end_draw(c);
        void *lcd = P(c, CANVAS_LCD);
        if (I(lcd, LCD_W) == CF_VIEW_W && I(lcd, LCD_H) == 320 &&
            I(lcd, LCD_LINE_LENGTH) == CF_VIEW_W * 4 && I(lcd, LCD_FORMAT) == LCD_BGRA8888 &&
            sy >= 0 && sy + PANEL_Y < 320 && I(cf.page, W_X) >= -PANEL_X &&
            I(cf.page, W_X) <= CF_VIEW_W - BACK_W - PANEL_X) {
            fb = (const unsigned *)P(lcd, LCD_OFFLINE_FB);
            rows = 320 - sy - PANEL_Y;
        }
        if (fb) fb += (sy + PANEL_Y) * CF_VIEW_W + PANEL_X + I(cf.page, W_X);
    }
    unsigned *o = fl.back, paper = bgra(flip_paper());
    for (int y = 0; y < BACK_H; ++y)
        for (int x = 0; x < BACK_W; ++x)
            *o++ = fb && y < rows ? fb[y * CF_VIEW_W + x] | 0xff000000u : paper;
    if (c) canvas_offline_destroy(c);
    widget_set_visible(fl.panel, 0, 0);
    return fb != 0;
}

static int flip_tick(const void *unused);
static void flip_start(int dir) {
    fl.dir = dir, fl.drawn = -1;
    fl.t0 = (unsigned)time_now_ms();
    if (!(fl.timer = timer_add(flip_tick, 0, FLIP_TICK_MS))) flip_done();
    widget_invalidate_force(cf.covers, 0);
}

static int flip_tick(const void *unused) {
    if ((unsigned)time_now_ms() - fl.t0 < FLIP_MS) {
        widget_invalidate_force(cf.covers, 0);
        return 8; /* RET_REPEAT */
    }
    fl.timer = 0;
    flip_done();
    return 0;
}

/* The turn's buffers go, as each turn ends. */
static void flip_drop(void) {
    if (fl.frame) bitmap_destroy(fl.frame);
    free(fl.back);
    fl.frame = 0, fl.back = 0;
}

/* A turn's buffers, both or neither. */
int flip_alloc(void) {
    fl.frame = opaque_frame(CF_VIEW_W, FLIP_H, LCD_BGRA8888);
    fl.back = fl.frame ? calloc(BACK_W * BACK_H, 4) : 0;
    if (!fl.back) flip_drop();
    return fl.back != 0;
}

/* Everything goes; the widgets are the page's, or flip_done's. */
static void flip_free(void) {
    stop_timer(&fl.timer);
    flip_drop();
    memset(&fl, 0, sizeof fl);
}

/* Captions and the wheel's surface: off for the panel, on again for the shelf. */
static void flip_shelf(int on) {
    widget_set_visible(cf.slide, on, 0);
    widget_set_visible(cf.name, on, 0);
    widget_set_visible(cf.artist, on, 0);
}

/* Row i's length, as duration_text has it, or Missing for a gone row. */
static const char *row_time(char *buf, unsigned size, int i) {
    if (!gone || !gone[i]) return duration_text(buf, size, deque_at(cf.tracks, (unsigned)i));
    tk_snprintf(buf, size, "%s", tr("Missing"));
    return buf;
}

/* The album's panel and its first turn, or 0: not this theme or page, or no room, so the text list.
 * Nothing starts until the panel is built and painted: a slow album waits at the cover. Stock's
 * hit test skips insensitive widgets, and the wheel a hidden slide_menu. A playlist's: its name
 * over its count, and each song's artist under its title, as a playlist mixes artists. */
static int flip_open(void *r, int n) {
    if (fl.panel) return 1; /* Centre before flip_close's timer: the panel stands */
    if (!flip_enabled() || !cf.covers || !fx.frame) return 0;
    const theme_t *panel = track_panel_theme();
    int card = panel->painter[PAINT_PAGES] & PAGES_FLAT;
    int still = pod_value(POD_REDUCE_MOTION);
    if (!still && !flip_alloc()) {
        if (panel == theme()) return 0;
        still = 1;
    }
    widget_factory_t *f = widget_factory();
    fl.panel = widget_factory_create_widget(f, "view", cf.page, PANEL_X, PANEL_Y, BACK_W, BACK_H);
    fl.sheet = widget_factory_create_widget(f, "view", fl.panel, 0, 0, BACK_W, BACK_H);
    /* Font sizes are AWTK's, a face's whole height: 1.43 of its em in the theme's face. */
    int pl = cf.scoped == PLAYLISTS, row = pl ? PANEL_TWO : panel->page_row,
        rows = card ? CARD_ROWS / row * row : BACK_H - PANEL_HEAD;
    fl.card = card ? PANEL_HEAD - 1 + rows + HOLD_FOOT : 0;
    widget_t *view = rows_view(fl.panel, PANEL_HEAD, BACK_W, rows, n, row);
    char name[512];
    int total = 0, timed = n > 0; /* the header's total: only when every song has a length */
    for (int i = 0; i < n; ++i) {
        void *t = deque_at(cf.tracks, (unsigned)i);
        widget_t *item = list_item_create(view, 0, i * row, BACK_W, row);
        widget_use_style(item, "s_listitem_black");
        char duration[24];
        row_time(duration, sizeof duration, i);
        int sec =
            *duration ? duration_seconds(t) : 0; /* empty: switch off, unmeasured or unreadable */
        timed &= sec > 0, total += sec;
        int time_w = strlen(duration) > 5 ? 88 : 66; /* h:mm:ss */
        int end = BACK_W - 12;                       /* a disc caption's (discs.c) */
        widget_t *title = panel_label(item, 12, 0, *duration ? 260 - time_w : 270, pl ? 26 : row,
                                      track_name(name, sizeof name, t), 25, 1);
        if (gone && gone[i])
            widget_set_prop_int(title, "style:normal:text_color", (int)PANEL_MUTED);
        if (*duration) {
            widget_t *label =
                panel_label(item, BACK_W - 12 - time_w, 0, time_w, pl ? 26 : row, duration, 20, 0);
            widget_set_prop_str(label, "style:normal:text_align_h", "right");
            widget_set_prop_int(label, "style:normal:text_color", (int)PANEL_MUTED);
            panel_fit(title, label, (unsigned)strlen(duration));
            end = I(label, W_X) - PANEL_TIME_GAP;
        }
        if (!pl && disc_head(cf.tracks, (unsigned)i)) disc_caption(item, t, end, 0);
        if (pl) {
            const char *by = P(t, REC_ARTIST);
            widget_t *artist = panel_label(item, 12, 25, 270, 20, by ? by : "", 18, 0);
            widget_set_prop_int(artist, "style:normal:text_color", (int)PANEL_MUTED);
        }
        widget_on(item, EVT_CLICK, play, (void *)(long)i);
    }
    /* cf.title: where a row's "File not found" or "Storage unavailable" goes */
    char songs[64], sub[300];
    const char *by = pl ? songs_text(songs, sizeof songs, (unsigned)n) : cover_artist(r);
    if (timed && by) { /* ponytail: a long artist's ellipsis hides the total; a separate label would
                          keep it */
        char time[16];
        toolsTimeItoa(time, total);
        tk_snprintf(sub, sizeof sub, "%s · %s", by, time);
        by = sub;
    }
    cf.title = fl.title =
        panel_label(fl.panel, 12, 1, 270, 33, pl ? P(r, REC_TITLE) : album_name(r), 31, 1);
    fl.artist = panel_label(fl.panel, 12, 30, 270, 20, by, 18, 0);
    panel_ink();
    widget_set_sensitive(cf.covers, 0);
    flip_shelf(0);
    flip_sides();
    if (still) {
        widget_layout(fl.panel); /* normally done by flip_capture */
        fl.dir = 1;
        flip_done();
    } else {
        flip_capture();
        flip_start(1);
    }
    return 1;
}

/* Return on the panel, once a click's handling is over: its selection and scroll as they stand. */
static int flip_close(const void *unused) {
    cf.timer = 0;
    if (pod_value(POD_REDUCE_MOTION) || !flip_alloc()) { /* straight to the covers */
        flip_done();
        return 0;
    }
    flip_capture();
    flip_start(-1);
    return 0;
}

void flip_done(void) {
    int to_panel = fl.dir > 0;
    fl.dir = 0;
    if (to_panel) {
        flip_drop();
        widget_set_visible(fl.panel, 1, 0);
        widget_invalidate_force(cf.page, 0);
        return;
    }
    widget_destroy(fl.panel);
    flip_free();
    cf.title = 0;
    flip_shelf(1);
    to_covers(0);
}

static int playlist_query(void *r) { return getMusicByPlayList(I(r, REC_DISC)); }
extern int music_records(void *list, int discovery); /* library_pages.c: spoken tracks left out */
static widget_t *page_under(void);
/* ponytail: Classic's panel builds every row at once (about 3 KB each), so a longer playlist opens
 * in stock's list. 500, under navigation's MAX_ENTRIES (512) for the wheel to reach every row, as
 * Up Next's; past it ringnav would need rows it doesn't build. */
#define PANEL_ROWS 500
static int to_tracks(const void *unused) {
    cf.timer = 0;
    int n = 0;
    char name[512];
    void *r =
        cf.faving ? 0 : deque_at(cf.albums, (unsigned)cf.album); /* 0: the Favourites card's */
    widget_t *under;
    if (cf.tracks) deque_destroy(cf.tracks), cf.tracks = 0;
    free(gone), gone = 0;
    if (!r) { /* the Favourites card's songs */
        cf.tracks = song_list();
        for (unsigned i = 0; i < deque_size(cf.favs); ++i)
            _deque_push_back(cf.tracks, deque_at(cf.favs, i));
        n = (int)deque_size(cf.tracks);
    } else if (cf.scoped == PLAYLISTS) {
        /* Classic's turn: the songs as the playlist's own list shows them, spoken ones left out.
         * Minimal's and Modern's Centre, or a longer playlist (by its count, or, not read yet, by
         * the songs loaded), opens the playlist's own list over the covers, as its row on the
         * Playlists page under them does: Return comes back to them, as from an album's */
        if (flip_enabled() && playlist_songs(I(r, REC_DISC)) <= PANEL_ROWS) {
            cf.tracks = staged(playlist_query, r, &n);
            n = music_records(cf.tracks, 0);
        }
        if (!cf.tracks || n > PANEL_ROWS) {
            if (cf.tracks) deque_destroy(cf.tracks), cf.tracks = 0;
            if ((under = page_under())) playlist_open(under, I(r, REC_DISC));
            return 0;
        }
        if ((gone = calloc((unsigned)n + 1, 1))) /* an access() a row, here alone */
            for (int i = 0; i < n; ++i)
                gone[i] = !!access(P(deque_at(cf.tracks, (unsigned)i), REC_PATH), 0);
    } else {
        if (!cf.scoped) {
            cf.saved_album = album_key(r);
            BLOB_IO(LAST_ALBUM, cf.saved_album, 1); /* a power-off on the tracks keeps it too */
        }
        cf.tracks = coverflow_cover_tracks(r);
        n = (int)deque_size(cf.tracks);
    }
    cf.screen = TRACKS;
    if (r && flip_open(r, n)) return 0; /* the Favourites card's go straight to their list */
    /* none in the text list; stock's hit test skips insensitive, not hidden, widgets, and the
     * covers' view over the list would take its taps and swipes */
    if (cf.covers) home_show(cf.covers, 0);
    /* Centred lists show each song's artist beside its length. The album artist fills gaps. */
    int centred = theme()->page_title_h;
    const char *aa = centred && r ? P(r, REC_ALBUM_ARTIST) : 0;
    /* one row height a list, as stock's layouter forces item_height on every row: 64 px with a
     * line under each title once any track has a length, an unknown's left empty but for its
     * artist; without lengths the rows stay one line, so a screen holds as many songs */
    int tall = 0;
    for (int i = 0; i < n && !tall; ++i)
        /* NOLINTNEXTLINE(bugprone-signed-char-misuse): only tested for 0, an empty text */
        tall = *row_time(name, sizeof name, i);
    const char *title =
        !r ? tr("Favourites") : P(r, cf.scoped == PLAYLISTS ? REC_TITLE : REC_ALBUM);
    widget_t *view = tall ? page_list(cf.page, cf.body, &cf.title, title, n, 64) : list(title, n);
    if (centred) widget_set_prop_int(cf.title, "style:normal:font_size", cfs.name_px);
    title_rules();
    /* ponytail: every row is built at once, each with a second label once any song has a length; a
     * recycled pool of rows if a long album or the Unknown Album card drags or runs short of
     * memory. */
    for (int i = 0; i < n; ++i) {
        char duration[24], detail[300];
        void *song = deque_at(cf.tracks, (unsigned)i);
        const char *by = centred ? P(song, REC_ARTIST) : 0, *line = duration;
        if (!by || !*by) by = aa;
        row_time(duration, sizeof duration, i);
        if (by && *by && tall) {
            tk_snprintf(detail, sizeof detail, "%s%s%s", by, *duration ? " · " : "", duration);
            line = detail;
        }
        widget_t *row =
            page_row_detail(view, i, track_name(name, sizeof name, song), tall ? line : 0, play);
        if (centred) widget_use_style(widget_get_child(row, 0), "s_scrlabel_white20c");
        if (centred && tall)
            widget_set_prop_str(widget_get_child(row, 1), "style:normal:text_align_h", "center");
        if (r && cf.scoped != PLAYLISTS && disc_head(cf.tracks, (unsigned)i))
            disc_caption(row, song, 355, centred);
    }
    page_push(view, cf.text_albums && cf.scoped == ARTIST_ALBUMS); /* from a list, not the covers */
    return 0;
}

/* The All Albums card: every album's tracks, the covers' order and each album's in album order,
 * from the first with a file on the card, as a library queue (0xff10 would resume one album of
 * the name). ponytail: a query per album; one artist query split back into albums if a large
 * artist drags. */
static int play_all(const void *unused) {
    cf.timer = 0;
    void *all = song_list();
    for (unsigned i = 0; i < deque_size(cf.albums); ++i) {
        void *t = coverflow_cover_tracks(deque_at(cf.albums, i));
        for (unsigned j = 0; j < deque_size(t); ++j) _deque_push_back(all, deque_at(t, j));
        deque_destroy(t);
    }
    unsigned at = first_on_card(all);
    if (at < deque_size(all))
        play_folder(all, (int)at, 0xf001);
    else
        widget_set_text_utf8(cf.name, tr("Storage unavailable"));
    deque_destroy(all);
    return 0;
}

/* The Also Appears On… card and Return from its albums: the albums it appears on (cf.also,
 * coverflow_artist's) and the artist's own trade places, the own centred on the card again. */
static int appears(const void *unused) {
    void *shown = cf.albums;
    cf.timer = 0;
    cf.albums = cf.also, cf.also = shown;
    cf.appearing = !cf.appearing;
    cf.on_sort = !cf.appearing;
    load();
    return 0;
}

/* Display settings' Refresh Cover Flow (settings.c): the art cache emptied and the albums queried
 * again, both at Coverflow's next open (a page open under Settings keeps what it shows). Stock's
 * Library covers (.sldp, made once per album name, which only a settings reset clears) go too,
 * and AWTK's cached bitmaps with them, as the cover thread writes them again at the same names as
 * rows show. The library generation's step is a songtable write's, which Most Played reads
 * again too. */
void coverflow_refresh_art(void) {
    static const char *const dirs[] = { ART_DIR, PEQ_ROOT "/mnt/mmc/.sldp" };
    /* Playlists open under Settings: its build stopped first, or a 2x2 whose cover goes here would
     * fail and mark the playlist as having none */
    playlist_art_stop();
    for (unsigned i = 0; i < 2; ++i) {
        void *dir = opendir(dirs[i]);
        for (struct dirent *e; dir && (e = readdir(dir));) {
            char path[600];
            snprintf(path, sizeof(path), "%s/%s", dirs[i], e->d_name);
            unlink(path); /* "." and ".." fail harmlessly */
        }
        if (dir) closedir(dir);
    }
    image_manager_unload_all(image_manager());
    favourites_again();
    ++library_gen;
}

/* The library's order as SORT_FILE holds it, Album when it holds none of all_sorts. */
static int sort_saved(void) {
    int sort = SORT_ALBUM;
    BLOB_IO(SORT_FILE, sort, 0);
    for (unsigned i = 0; i < sizeof all_sorts; ++i)
        if (all_sorts[i] == sort) return sort;
    return SORT_ALBUM;
}

/* Display always changes the library's order, even over a page of rated albums. */
static int sort_save(int sort, int rated) {
    int ok = rated ? BLOB_IO(RATED_SORT_FILE, sort, 1) : BLOB_IO(SORT_FILE, sort, 1);
    if (!ok) toast(tr("Could not save setting"));
    return ok;
}

/* Cover Flow settings' Sort: its label ("Sort: Album"), and a press's next order, saved,
 * which Coverflow takes at its next open (load). */
const char *coverflow_sort_name(void) { return sort_text(sort_saved()); }
void coverflow_sort_step(void) {
    int sort = sort_saved();
    unsigned i = 0;
    while (all_sorts[i] != sort) ++i;
    sort = all_sorts[(i + 1) % sizeof all_sorts];
    if (sort_save(sort, 0)) cf.resort = 1;
}
/* The covers again in cf.sort. The stock list is kept, so nothing is queried but the order's own
 * ranking. */
static int resorted(const void *unused) {
    cf.timer = 0;
    if (cf.albums != cf.stock) deque_destroy(cf.albums);
    cf.albums = 0;
    load();
    return 0;
}
/* The rated albums' Sort card: the next order, saved, still on the Sort card. */
static int resort(const void *unused) {
    cf.timer = 0;
    int sort = sort_next(1);
    if (!sort_save(sort, 1)) return 0;
    cf.sort = sort;
    cf.on_sort = 1;
    return resorted(0);
}
/* The hold menu's Sort on a cover of the library's or the rated albums (queue_menu.c): the page's n
 * orders and the one it has, the library's as saved (Display may have changed it since); 0 for an
 * artist's covers, which have their own order. */
const unsigned char *coverflow_sorts(unsigned *n, int *now) {
    if (cf.scoped && cf.scoped != RATED_ALBUMS) return 0;
    *now = cf.scoped ? cf.sort : sort_saved();
    return page_sorts(n);
}
/* One of them picked on the cover r, saved: the covers again in it, r still at the centre, by the
 * id the kept list has for it in every order (the Unknown card's is -1). The order shown already
 * is left as it is, but Random, dealt again. */
void coverflow_sort_pick(int sort, void *r) {
    if (sort == cf.sort && (cf.scoped || sort == sort_saved()) && sort != SORT_RANDOM) return;
    if (!sort_save(sort, cf.scoped)) return;
    cf.sort = sort;
    cf.held_id = I(r, REC_ID);
    if (!cf.scoped) cf.resort = 1; /* a page closed before the load reads it at its next open */
    rearm(&cf.timer, resorted, 0);
}

/* Clicks only schedule: a screen change never destroys the widget whose click is running. */
static int pick(void *ctx, event_t *event) {
    if (cf.held_id) return 0; /* a Sort picked loads first, on the same timer */
    int i = (int)(long)ctx, n = (int)deque_size(cf.albums);
    if (cf.scoped == APP_COVERS)
        cf.album = i, rearm(&cf.timer, app_pressed, 0);
    else if (i >= n && cf.scoped == ARTIST_ALBUMS && i - n < ALSO_CARD)
        rearm(&cf.timer, appears, 0);
    else if (i >= n && cf.scoped == ARTIST_ALBUMS && i - n < ALSO_CARD + FAVS_CARD)
        cf.faving = 1, rearm(&cf.timer, to_tracks, 0);
    else if (i >= n && cf.scoped == ARTIST_ALBUMS)
        rearm(&cf.timer, play_all, 0);
    else if (i == n)
        rearm(&cf.timer, resort, 0);
    else {
        cf.album = i;
        rearm(&cf.timer, to_tracks, 0);
    }
    return 0;
}

/* The page right under an artist's covers or the playlists', the artist's or Playlists, which they
 * close with them (keyup, coverflow_artist, coverflow_playlists), or 0. */
static widget_t *page_under(void) {
    widget_t *wm = window_manager(), *under = 0;
    int mine = cf.scoped == ARTIST_ALBUMS || cf.scoped == PLAYLISTS;
    for (unsigned i = 1, n = mine ? widget_count_children(wm) : 0; i < n; ++i)
        if (widget_get_child(wm, i) == cf.page) under = widget_get_child(wm, i - 1);
    if (under && tk_strcmp(widget_get_prop_str(under, "name", ""),
                           cf.scoped == PLAYLISTS ? "playlist_page" : "artistinfo_page"))
        under = 0;
    return under;
}

/* Return: tracks -> covers (the slide_menu kept its album), preparing -> cancel and covers,
 * covers or the message -> Home, or back out of a scoped page (one album's tracks too). A page
 * opened over this one (Now Playing from a pick) takes keys only from its open event, after the
 * pass's input: a Return before then is dropped, not this page's. Under a dialog or a toast, it
 * is this page's, as before. ponytail: so is one under a dialog over such a page (a volume pop-up
 * a landing's wheel tick opens, then a Return, in one pass); the topmost page under the dialogs
 * would cover it. */
static int keyup(void *ctx, event_t *event) {
    if (I(event, EVENT_KEY) != KEY_RETURN) return 0;
    widget_t *top = window_manager_get_top_window(window_manager());
    if (top && top != cf.page && !tk_strcmp(widget_get_type(top), "window"))
        return 11;  /* RET_STOP */
    if (fl.panel) { /* the panel's way back; during a turn, nothing */
        if (!coverflow_turning()) rearm(&cf.timer, flip_close, 0);
        return 11; /* RET_STOP */
    }
    if ((cf.screen == TRACKS && cf.scoped != ALBUM_TRACKS) || cf.screen == PREPARING)
        rearm(&cf.timer, to_covers, 0);
    else if (cf.scoped == APP_COVERS)
        cf.album = -1, rearm(&cf.timer, app_pressed, 0);
    else if (cf.appearing)
        rearm(&cf.timer, appears, 0);
    else if (cf.scoped) {
        /* An artist's covers: the unseen artist page under them closes first, unanimated (its
         * own Return is navigator_back too; its cleanup runs on EVT_WINDOW_CLOSE), so Return
         * lands on the Artists list; the playlists' on Library, with Playlists. */
        widget_t *under = page_under();
        if (under) window_manager_close_window_force(window_manager(), under);
        navigator_back();
    } else
        navigator_back_to_home();
    return 11; /* RET_STOP */
}

/* A playlist's art made, or its songs read again: its covers decode again and the captions name
 * its count again. The rows under them, hidden, ask again as the page comes back to the front. */
static void playlist_ready(int cd_num) {
    if (!cf.slide || cf.scoped != PLAYLISTS) return;
    cf.titled = 0; /* the next frame, or changed below, names the centre's count again */
    for (int i = 0; i < fx_slots(); ++i) {
        void *r = fx.album[i] ? deque_at(cf.albums, (unsigned)fx.album[i] - 1) : 0;
        if (r && I(r, REC_DISC) == cd_num) {
            if (fx.blurred == fx.album[i]) {
                fx.blurred = 0;
                bar_background_changed();
            }
            fx.art[i] = 0, fx.drawn = 0;
        }
    }
    if (!fx.frame) changed(0, 0); /* the flat covers' images, by name */
    widget_invalidate_force(cf.page, 0);
}

static int closed(void *ctx, event_t *event) {
    if (ctx != cf.page) return 0; /* a page scoped_open closed already */
    coverflow_position_reset();
    stop_timer(&cf.title_timer);
    stop_timer(&pl_again);
    tc.down = 0;
    th.on = 0; /* the poll kept the album named (the page may be part-destroyed here) */
    coverflow_letter(0, 0, 0); /* a held letter has no lift left to end it, and its surface goes */
    if (!cf.scoped && cf.saved_album) BLOB_IO(LAST_ALBUM, cf.saved_album, 1);
    flip_free();
    drop();
    cf.held_id = 0; /* a Sort picked whose load the close took (coverflow_sort_pick) */
    cf.page = cf.body = cf.covers = cf.slide = 0;
    if (cf.scoped == RATED_ALBUMS) {
        if (cf.albums != cf.stock) deque_destroy(cf.albums);
        deque_destroy(cf.stock);
        cf.stock = cf.all_stock;
        cf.sort = cf.all_sort;
    } else if (cf.scoped)
        deque_destroy(cf.albums);
    if (cf.also) deque_destroy(cf.also), cf.also = 0;
    if (cf.favs) deque_destroy(cf.favs), cf.favs = 0;
    cf.appearing = cf.faving = 0;
    if (cf.scoped) cf.albums = cf.all_albums;
    if (cf.scoped == PLAYLISTS && playlist_art_ready == playlist_ready) playlist_art_ready = 0;
    cf.scoped = 0;
    cf.text_albums = 0;
    return 0;
}

/* A Coverflow page: the covers' moves and release are taken here (touch). */
extern int library_fill_running(void); /* onlinematch.c：补全封面与歌词正在运行 */
static widget_t *open_page(void) {
    /* 中文版：补全封面与歌词运行时独占资料库共享列表，进 Cover Flow 会画到已释放的记录 */
    if (library_fill_running()) {
        toast(tr("Filling covers & lyrics; wait or stop it first"));
        return 0;
    }
    cf_restyle();
    widget_t *page = page_open("coverflow_page", closed, keyup);
    static const unsigned short kinds[] = { EVT_POINTER_MOVE_BEFORE, EVT_POINTER_UP_BEFORE,
                                            EVT_POINTER_ABORT };
    for (unsigned k = 0; page && k < sizeof kinds / sizeof *kinds; ++k)
        widget_on(page, kinds[k], touch, 0);
    return page;
}

int coverflow_open(void *ctx, event_t *event) {
    if (cf.page || !(cf.page = open_page())) return 0;
    load();
    return 0;
}

/* A scoped page: a Coverflow already open (played from, under Now Playing's Go to Artist, issue
 * #73) closes once the new one is up, with an artist page under it: there is one page's state.
 * ponytail: Return then skips it; stack the state if that is missed. */
static int scoped_open(void) {
    widget_t *old = cf.page, *under = page_under(), *page = open_page();
    if (!page) return 0; /* the old page and its state stay */
    if (old) {
        closed(old, 0);
        window_manager_close_window_force(window_manager(), old);
        if (under) window_manager_close_window_force(window_manager(), under);
    }
    cf.page = page;
    return 1;
}
/* The page's albums become list, scoped to kind; all_albums keeps the library's. */
static void scope_to(int kind, void *list) {
    cf.all_albums = cf.albums, cf.albums = list, cf.scoped = kind;
}

/* An artist's and the playlists' covers open over their page, which opened unseen and shows again
 * under them at once (library_pages.c's cf_veil): an open animation's snapshot of the page
 * underneath would be that page, never seen, not the list they were picked from. So they cut in,
 * and take the theme's hint back once open, for their close. */
static int cut_in_done(void *page, event_t *event) {
    motion_open(page, "coverflow_page");
    return 7; /* RET_REMOVE: once */
}
static void cut_in(void) {
    const char *hint = widget_get_prop_str(cf.page, "anim_hint", (void *)0); /* a window's: 0 */
    if (!hint || !*hint) return;
    widget_set_prop_str(cf.page, "open_anim_hint", "");
    widget_on(cf.page, EVT_WINDOW_OPEN, cut_in_done, cf.page);
}

/* On success the page takes the artist's albums and favourite songs. The caller keeps guests,
 * whose albums make up the Also Appears On… card. */
int coverflow_artist(void *albums, void *guests, void *favs, unsigned artist) {
    if (!deque_size(albums)) return 0;
    void *music = _create_deque("stSongInfo");
    deque_init_copy(music, albums);
    music = album_copies(music_albums(music, 1));
    if (!deque_size(music) || !scoped_open()) {
        deque_destroy(music);
        return 0;
    }
    cf.text_albums = pod_value(POD_ARTIST_CF) == 2;
    if (cf.text_albums) /* List: rows, never the flow, so no split in or out (empties both hints) */
        widget_set_prop_str(cf.page, "anim_hint", "");
    else {
        select_artist(artist);
        cut_in();
    }
    cf.also = appearances(guests, albums);
    cf.favs = favs;
    deque_destroy(albums);
    albums = music;
    scope_to(ARTIST_ALBUMS, albums);
    load();
    return 1;
}

/* Go to Album from a Coverflow song (queue_menu.c's qm_goto) and Era's albums: r's tracks alone, no
 * covers under them, so Return closes the page; 0 when it has none. */
int coverflow_goto_album(void *r) {
    void *t = coverflow_album_tracks(r), *one;
    unsigned n = deque_size(t);
    deque_destroy(t);
    if (!n || !(one = _create_deque("stSongInfo"))) return 0;
    deque_init(one);
    _deque_push_back(one, r);
    if (!scoped_open()) {
        deque_destroy(one);
        return 0;
    }
    /* no covers, so no split in or out: an empty anim_hint is both hints */
    widget_set_prop_str(cf.page, "anim_hint", "");
    scope_to(ALBUM_TRACKS, one);
    cf.covers = cf.slide = cf.name = cf.artist = 0;
    cf.album = 0;
    cf.body =
        widget_factory_create_widget(widget_factory(), "view", cf.page, 0, 0, 375, client_h());
    to_tracks(0);
    return 1;
}

/* The open page shows r's album alone (coverflow_goto_album): Go to Album has nowhere new to go. */
int coverflow_shows_album(void *r) {
    return cf.page && cf.scoped == ALBUM_TRACKS && !album_cmp(deque_at(cf.albums, 0), r);
}

/* Library Ratings' Albums (ratings.c): the albums rate_kept gives 1 to 5 hearts, as covers with the
 * rated Sort card alone; 0 when none is. */
int coverflow_rated(void) {
    int n;
    void *all = staged(albums, 0, &n), *rated = _create_deque("stSongInfo");
    if (n > 0)
        all = cover_albums(all);
    else if (deque_size(all))
        all = music_albums(all, 0); /* A failed stock read left partial rows. */
    deque_init(rated);
    for (unsigned i = 0; i < deque_size(all); ++i)
        if (rate_kept(1, album_id(deque_at(all, i)))) _deque_push_back(rated, deque_at(all, i));
    deque_destroy(all);
    rated = album_copies(rated);
    if (!deque_size(rated) || !scoped_open()) {
        deque_destroy(rated);
        return 0;
    }
    if (!cf.sort_read) BLOB_IO(SORT_FILE, cf.sort, 0), cf.sort_read = 1;
    cf.all_sort = cf.sort, cf.all_stock = cf.stock, cf.all_albums = cf.albums;
    cf.sort = SORT_RATING; /* unless saved */
    BLOB_IO(RATED_SORT_FILE, cf.sort, 0);
    cf.stock = rated, cf.albums = 0;
    cf.scoped = RATED_ALBUMS;
    load();
    return 1;
}

/* A playlist's place in the covers or the live list, or the list's size if it is gone. */
unsigned playlist_index(void *lists, int cd_num) {
    unsigned at = 0, n = lists ? deque_size(lists) : 0;
    while (at < n && I(deque_at(lists, at), REC_DISC) != cd_num) ++at;
    return at;
}

/* The playlists read again (stock's getAllPlayList, the page under them keeping its own list) as
 * the covers come back to the front or from a playlist's songs, as after More's Rename or Delete,
 * Edit Playlist or Add to Playlist made from them: changed, the covers again, the centre on its
 * playlist or, deleted, the one in its place; none left, the covers close for the list. Their
 * songs too, by the art's worker: a changed count or art names and decodes its cover again
 * (playlist_ready). ponytail: a header query and a songs' read per return to the covers; a hook on
 * every playlist write would save them. */
static int all_playlists(void *unused) { return getAllPlayList(); }
static int playlists_again(const void *unused) {
    pl_again = 0;
    if (cf.scoped != PLAYLISTS || !covers_live()) return 0;
    int n;
    void *now = staged(all_playlists, 0, &n), *was = centred(cf.page, 1);
    unsigned k = deque_size(now), c = (unsigned)I(cf.slide, SLIDE_INDEX),
             same = k == deque_size(cf.albums);
    for (unsigned i = 0; same && i < k; ++i) {
        void *a = deque_at(now, i), *b = deque_at(cf.albums, i);
        same = I(a, REC_DISC) == I(b, REC_DISC) && !tk_strcmp(P(a, REC_TITLE), P(b, REC_TITLE));
    }
    if (same || n < 0) {
        deque_destroy(now);
    } else if (!k) {
        deque_destroy(now);
        window_manager_close_window_force(window_manager(), cf.page);
    } else {
        unsigned at = was ? playlist_index(now, I(was, REC_DISC)) : 0;
        cf.album = (int)(at < k ? at : c < k ? c : k - 1);
        deque_destroy(cf.albums);
        cf.albums = now;
        load();
    }
    if (cf.scoped != PLAYLISTS) return 0; /* closed */
    /* covers left on the placeholder by a stop of the art's builds under them (USB Storage,
     * Refresh Cover Flow) ask again: a build, or the known none from playlist_art's table */
    for (int i = 0; fx.tex && i < fx_slots(); ++i)
        if (fx.art[i] == FX_PLACEHOLDER) fx.art[i] = 0, fx.drawn = 0;
    if (!fx.frame) changed(0, 0); /* the flat covers' images, by name */
    widget_invalidate_force(cf.page, 0);
    playlist_art_refresh();
    return 0;
}
static int playlists_front(void *ctx, event_t *event) {
    if (cf.scoped == PLAYLISTS) rearm(&pl_again, playlists_again, 0);
    return 0;
}

/* Playlists, when Playlist View in Library & Folders is Cover Flow (playlists.c opens them over the
 * Playlists page): lists (p_deque_playlist), the containers, as covers, which the page copies;
 * their art playlist_art.c's, each cover filled in as its file is made. 0 when there are none. */
int coverflow_playlists(void *lists) {
    void *mine = lists && deque_size(lists) ? _create_deque("stSongInfo") : 0;
    if (!mine) return 0;
    deque_init_copy(mine, lists);
    if (!scoped_open()) {
        deque_destroy(mine);
        return 0;
    }
    cut_in();
    scope_to(PLAYLISTS, mine);
    unsigned at = have_playlist ? playlist_index(mine, last_playlist) : 0;
    cf.album = at < deque_size(mine) ? (int)at : 0;
    widget_on(cf.page, EVT_WINDOW_FOREGROUND, playlists_front, 0);
    playlist_art_ready = playlist_ready;
    load(); /* the songs' hashes and counts: playlists.c asked for them as the list was built */
    return 1;
}

/* A card app's covers (addon.c, docs/internals.md#card-apps): its list level's n rows over its
 * page, each a cover from the row's picture, title and subtitle (addon_cover_art,
 * addon_cover_text), no cards, centred on row at. The records are empty: only their count is read.
 * Centre on one (cf.album) has the page under do the row's press, or Return (-1) go back
 * (addon_cover_press); they close unless that press keeps them, an action row's. Covers already up
 * are drawn again in place, as the playlists' are read again (playlists_again), so the level's new
 * rows show with no page opened or closed; with no rows they close. */
static int app_pressed(const void *unused) {
    int row = cf.album;
    cf.timer = 0;
    if (!addon_cover_press(row)) window_manager_close_window_force(window_manager(), cf.page);
    return 0;
}
int coverflow_app(int n, int at) {
    static const char none[REC_SIZE];
    void *mine = n > 0 ? song_list() : 0;
    int up = cf.page && cf.scoped == APP_COVERS;
    if (up && n <= 0) window_manager_close_window_force(window_manager(), cf.page); /* no rows */
    for (int i = 0; mine && i < n; ++i) _deque_push_back(mine, (void *)none);
    if (!mine || (!up && !scoped_open())) {
        if (mine) deque_destroy(mine);
        return 0;
    }
    if (up)
        deque_destroy(cf.albums), cf.albums = mine;
    else
        cut_in(), scope_to(APP_COVERS, mine);
    cf.album = at < 0 ? 0 : at < n ? at : n - 1;
    load();
    return 1;
}
/* The centre cover's row while an app's covers are up on w, for its Play/Pause hold; else -1. */
int coverflow_app_at(widget_t *w) {
    return w && w == cf.page && cf.scoped == APP_COVERS && covers_live() ? I(cf.slide, SLIDE_INDEX)
                                                                         : -1;
}
/* The same whatever is over them: its options' menu, still closing as the level's reply comes. */
int coverflow_app_row(void) { return coverflow_app_at(cf.page); }

/* The playlists' covers closed, unanimated, for their hold's New Playlist, Select Playlists… and
 * Import Playlists: the Playlists page under them, or 0 when they aren't up. */
widget_t *coverflow_playlists_close(void) {
    widget_t *under = cf.scoped == PLAYLISTS ? page_under() : 0;
    if (under) window_manager_close_window_force(window_manager(), cf.page);
    return under;
}

/* The queue's playing record, or 0; *pos and *n get its index and the queue length. */
void *queue_now(unsigned *pos, unsigned *n) {
    void *queue = P(mcl_pdeqplaylist, 0);
    *pos = *(volatile unsigned *)MCL_POS;
    *n = queue ? deque_size(queue) : 0;
    return *pos < *n ? deque_at(queue, *pos) : (void *)0;
}
/* 1 while the queue has a song at its place, playing, paused or stopped: what Now Playing shows
 * (np_sync), so Home lists its row (coverflow_home_layout) and the page opens to look
 * (ringnav_playing). A source app and stock's AirPlay receiver have their own pages. */
int queue_loaded(void) {
    unsigned at, n;
    return queue_now(&at, &n) != 0;
}

/* r's REC_ALBUM, REC_ARTIST, REC_ALBUM_ARTIST or REC_TITLE as the player parsed it from the file,
 * once it has parsed r's; else the record's own. Folder plays' records, and those of the next
 * folder, which stock queues when a folder play ends (on_player_autochange), carry no tags (issue
 * #7). */
const char *now_tag(void *r, int field) {
    if (!r) return (void *)0;
    if (!tk_strcmp((const char *)g_play_id3_info, P(r, REC_PATH)))
        return (const char *)g_play_id3_info + (field == REC_ALBUM          ? ID3_ALBUM
                                                : field == REC_TITLE        ? ID3_TITLE
                                                : field == REC_ALBUM_ARTIST ? ID3_ALBUM_ARTIST
                                                                            : ID3_ARTIST);
    return P(r, field);
}

/* w from x+dx to its x over m's ms and easing. Returns 0 without touching w when m->ms is 0 or
 * Reduce Motion is on; returns 0 with w back at its x when no animator can be made; else 1. */
int push_x(widget_t *w, int dx, const motion_t *m) {
    if (!m->ms || pod_value(POD_REDUCE_MOTION)) return 0;
    int x = I(w, W_X);
    widget_move_resize(w, x + dx, I(w, W_Y), I(w, W_W), I(w, W_H));
    widget_animator_t *a = widget_animator_prop_create(w, m->ms, 0, m->easing, "x");
    if (!a) {
        widget_move_resize(w, x, I(w, W_Y), I(w, W_W), I(w, W_H));
        return 0;
    }
    widget_animator_prop_set_params(a, x + dx, x);
    widget_animator_start(a);
    return 1;
}

/* After page_list rebuilt a level: its list (view's list_view parent; the title is the bar's under
 * Classic) slides in from the right (dir 1, deeper) or the left (-1, back) over the theme's
 * inplace motion. No window animates, so keys and the wheel act on the new list at once. 0 for a
 * null view or dir 0, when the theme keeps levels still (push_x touches nothing), or when no
 * animator could be made: the list is at x 0. */
int page_push(widget_t *view, int dir) {
    if (!motion_theme()->motion[MOTION_INPLACE].ms) return 0;
    widget_t *w = view ? P(view, W_PARENT) : (void *)0;
    if (!w || !dir) return 0;
    /* A kept level (a folder's table) still sliding goes to its rest first. */
    if (I(w, W_X)) widget_move_resize(w, 0, I(w, W_Y), I(w, W_W), I(w, W_H));
    return push_x(w, dir * I(w, W_W), &motion_theme()->motion[MOTION_INPLACE]);
}

/* A library scan is running: its thread has started and not finished. Card apps (addon.c) wait for
 * it as Coverflow does, since the scan rewrites the records and directory lists they would read. */
int library_scanning(void) { return *(volatile int *)SCAN_THREAD && !*(volatile int *)SCAN_DONE; }
