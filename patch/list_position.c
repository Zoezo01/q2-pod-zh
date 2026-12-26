/* Keep a song at its screen position across insertions. Never keep a record or row pointer:
 * the library loader frees the former, and a virtual table reuses the latter. */
#include "navigation.h"

static unsigned song_key(void *list, int id) {
    void *r = deque_at(list, (unsigned)id);
    const char *path = r && I(r, REC_TYPE) == 8 ? P(r, REC_PATH) : 0;
    return path && *path ? listen_key(r) : 0;
}

/* Only a single local table whose records agree with its logical rows. */
static void *songs(menu_t *m) {
    int kind = contexts[m->ctx].kind;
    if (m->cols != 1 || (kind != CTX_LOCAL && kind != CTX_FOLDER) ||
        !tk_strcmp(contexts[m->ctx].name, "playlist_page"))
        return 0;
    void *list = P(p_deque_showlist, 0);
    return list && deque_size(list) == (unsigned)m->rows ? list : 0;
}

void song_remember(menu_t *m, position_t *p) {
    void *list = songs(m);
    int id = p->id - 1;
    if (!list || id < 0 || id >= m->rows || !(p->song = song_key(list, id))) return;
    p->rows = m->rows;
    p->y = id * m->row - I(m->w, TABLE_TOP);
}

int song_find(void *list, unsigned key, int first, int end) {
    for (int i = first; i < end; ++i)
        if (song_key(list, i) == key) return i;
    return -1;
}

int song_restore(menu_t *m, position_t *p) {
    if (!p->song || m->rows <= p->rows) return 0;
    void *list = songs(m);
    /* With insertions alone a song moves by at most the growth of the table. */
    int old = p->id - 1;
    int id = list ? song_find(list, p->song, old, p->id + (m->rows - p->rows)) : -1;
    if (id < 0) return 0;
    int height = sel_height(m);
    int y = clamp_step(p->y, height - m->row, 0);
    int top = clamp_step(id * m->row - y, m->rows * m->row - height, 0);
    p->id = id + 1;
    p->rows = m->rows;
    p->y = id * m->row - top;
    prop(m->w, SEL, id);
    st.reveal_surface = 0;
    new_above(m->w, id - old, p->y);
    wheel_offset(m, top); /* synchronously rebind even if the old index was outside the pool */
    return 1;
}

/* A short, non-modal count on the opposite edge from the selected song. The expiry only
 * invalidates a live surface, as for the fast-scroll letter. */
static struct {
    widget_t *view;
    unsigned timer;
    int count, y;
} notice __attribute__((section(".scratch")));

static int above_expire(const void *unused) {
    notice.timer = 0;
    widget_t *w = surface(0, 0);
    if (w && w == notice.view) widget_invalidate_force(w, 0);
    return 0;
}

void new_above(widget_t *w, int count, int y) {
    /* Downloads can evict rows above the song on a later save. The rebuilt view repaints. */
    if (count < 0) stop_timer(&notice.timer);
    if (count <= 0) return;
    notice.view = w;
    notice.count = count;
    notice.y = y;
    rearm(&notice.timer, above_expire, 1500);
}

void paint_new_above(widget_t *w, canvas_t *canvas) {
    if (!notice.timer || w != notice.view || !P(canvas, CANVAS_LCD)) return;
    int h = I(w, W_H), width = I(w, W_W);
    if (width < 160 || h < 72) return;
    char text[96];
    unsigned wide[48], fill = (unsigned)I(P(canvas, CANVAS_LCD), LCD_FILL_COLOR);
    tk_snprintf(text, sizeof text, tr("%d new above"), notice.count);
    unsigned n = wide_text(wide, 48, text);
    rect_t box = { (width - 160) / 2, notice.y < h / 2 ? h - 36 : 4, 160, 32 };
    int old[4], clip[4];
    if (!clip_within(canvas, old, clip, I(canvas, CANVAS_X) + box.x, I(canvas, CANVAS_Y) + box.y,
                     box.w, box.h))
        return;
    canvas_set_clip_rect(canvas, clip);
    fill_box(canvas, &box, 0xe0000000u, 8);
    draw_centred(canvas, wide, n, &box, 18, 0xffffffffu);
    stock_canvas_set_fill_color(canvas, fill);
    canvas_set_clip_rect(canvas, old);
}
