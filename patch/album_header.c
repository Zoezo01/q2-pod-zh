/* Compact's optional heading on a single album. Stock still owns Play All and the song list. */
#include "navigation.h"

static void album_line(widget_t *win, int y, const char *s, int title) {
    widget_t *w = text(win, 116, y, 232, 24);
    widget_use_style(w, "s_scrlabel_white20l");
    widget_set_text_utf8(w, s);
    hscroll_label_set_only_focus(w, 1);
    if (!title) widget_set_prop_int(w, "style:normal:text_color", (int)SPOT_GREY);
    font_as(w, title ? FONT_BOLD : FONT_DEFAULT, title ? 20 : 17, title ? ROLE_TITLE : ROLE_META,
            -1);
}

/* Stock may still be writing the cover: looked for once a second for half a minute, as an album
 * without one never gets it. The image owns this timer until it loads or closes. */
static int album_art_ready(const void *info) {
    widget_t *art = P(info, TIMER_CTX);
    const char *url = widget_get_prop_str(art, "_cover", "");
    int looks = widget_get_prop_int(art, "_looks", 0);
    if (!*url || looks == 30) return 7; /* RET_REMOVE */
    widget_set_prop_int(art, "_looks", looks + 1);
    long size = file_size(url + 7);
    if (size <= 0 || size == widget_get_prop_int(art, "_tried", 0)) return 8; /* RET_REPEAT */
    if (image_show(art, url, 0)) return 7;
    widget_set_prop_int(art, "_tried", size); /* wait for more bytes before decoding again */
    return 8;
}

int album_header(widget_t *win, widget_t *action) {
    if (tk_strcmp(widget_get_prop_str(win, "name", ""), "albuminfo_page") || !one_album()) return 0;
    if (I(action, W_Y) == ALBUM_HEADER_H) return 1; /* coming back from Now Playing */
    void *songs = P(p_deque_showlist, 0);
    unsigned n = songs ? deque_size(songs) : 0;
    void *r = n ? deque_at(songs, 0) : 0;
    const char *album = r ? P(r, REC_ALBUM) : 0;
    widget_t *list = widget_lookup(win, "list_view", 0);
    if (!list || !album || !*album) return 0;

    int y = ALBUM_HEADER_H + I(action, W_H);
    if (I(win, W_H) <= y) return 0;
    widget_move_resize(action, 0, ALBUM_HEADER_H, I(action, W_W), I(action, W_H));
    widget_move_resize(list, 0, y, I(list, W_W), I(win, W_H) - y);
    widget_layout(list);

    /* Stock's large image, including the album-artist suffix for duplicate titles. */
    char buf[256], key[64] = { 0 }, count[80];
    ringnav_art_header(buf, sizeof buf, "%s", album);
    toolsMd5String(buf, key, 16);
    tk_snprintf(buf, sizeof buf, "file:///mnt/mmc/.sldp/%s1.jpg", key);
    widget_t *art = image_create(win, 32, 14, 72, 72);
    image_set_draw_type(art, IMAGE_DRAW_FILL);
    if (!image_show(art, buf, 0)) {
        image_base_set_image(art, "default_album_big");
        widget_set_prop_str(art, "_cover", buf);
        widget_add_timer(art, album_art_ready, 1000);
    }

    const char *by = cover_artist(r);
    album_line(win, 14, album, 1);
    if (by && *by) album_line(win, 38, by, 0);
    tk_snprintf(buf, sizeof buf, "select " SONG_YEAR " from songtable where id=%d", I(r, REC_ID));
    int year = library_count(buf);
    tk_snprintf(count, sizeof count, n == 1 ? tr("%u song") : tr("%u songs"), n);
    if (year > 0) tk_snprintf(buf, sizeof buf, "%d · %s", year, count);
    album_line(win, 62, year > 0 ? buf : count, 0);
    return 1;
}

/* Use the artist label Compact normally hides. Leave stock's title and disc caption intact. */
void album_number(widget_t *button, void *r, unsigned i) {
    const char *album = P(r, REC_ALBUM);
    if (!album || !*album) return;
    widget_t *info = widget_lookup(button, "view_info", 0);
    if (!info || widget_count_children(info) < 2) return;
    widget_t *title = widget_get_child(info, 0), *number = widget_get_child(info, 1);
    int track = I(r, REC_TRACK);
    char s[16];
    tk_snprintf(s, sizeof s, "%u", track > 0 && track < 1000 ? (unsigned)track : i + 1);
    widget_set_text_utf8(number, s);
    widget_set_name(number, "album_number");
    widget_move_resize(number, 4, 0, 32, I(button, W_H));
    widget_set_visible(number, 1, 0);
    widget_move_resize(title, 36, I(title, W_Y), I(title, W_W), I(title, W_H));
}
