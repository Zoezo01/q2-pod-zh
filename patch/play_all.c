/* The wheel stop before song zero. Stock owns the action bar, its buttons and their clicks. */
#include "navigation.h"

#define FOCUS "_ringnav_all"
static int token __attribute__((section(".scratch")));

static int live(widget_t *w) {
    return w && I(w, W_W) > 0 && I(w, W_H) > 0 && widget_get_visible(w) &&
           widget_get_prop_bool(w, "enable", 1);
}

/* Stock rebuilds the children even when the bar stays put. In multi-select the
 * image can have no click, and in a partial rebuild the image may be Sort. */
static widget_t *play_button(widget_t *top) {
    if (!top) return 0;
    const char *name = widget_get_prop_str(top, "name", "");
    const void *fn;
    if (!tk_strcmp(name, "albuminfo_page") && one_album())
        fn = (void *)ALBUM_PLAY_ALL;
    else if (!tk_strcmp(name, "allmusic_page") && I(g_class_type, 0) == 0xf001)
        fn = (void *)SONGS_PLAY_ALL;
    else
        return 0;
    widget_t *view = widget_lookup(top, "view_navbar_allplay", 0);
    if (!live(view) || widget_count_children(view) < 2 || !live(widget_get_child(view, 0)))
        return 0;
    widget_t *play = widget_get_child(view, 1);
    return live(play) && P(play, W_PARENT) == view && click_bound(play, fn) ? play : 0;
}

/* Match both live widgets, even if a replacement got the same address. */
widget_t *play_all_target(widget_t *top, widget_t *list) {
    if (!st.play_all) return 0;
    widget_t *play = top == st.wheel_top && list && list == st.wheel_surface ? play_button(top) : 0;
    if (play && P(play, W_PARENT) == st.play_all && widget_get_prop_int(list, FOCUS, 0) == token &&
        widget_get_prop_int(play, FOCUS, 0) == token && widget_get_prop_int(list, SEL, -1) == 0)
        return play;
    st.play_all = 0;
    fx_cancel(); /* The first song must not inherit the missing button's wrap. */
    return 0;
}

/* Only a step crossing the first song or wrapping from the last needs the action bar. */
widget_t *play_all_step(widget_t *top, int id, int delta) {
    if (st.play_all) return play_all_target(top, g_menu.w);
    if (id < 0) return 0;
    if (delta < 0 ? id + delta < 0 : id == g_menu.rows - 1) return play_button(top);
    return 0;
}

/* Only wheel coordinates include the button. The list and its memory keep a song index. */
int play_all_select(widget_t *top, widget_t *list, widget_t *button, int stop) {
    fx_cancel(); /* A quick reversal leaves the bump on the old stop. */
    st.play_all = stop ? 0 : P(button, W_PARENT);
    if (!stop) {
        token = token == 0x7fffffff ? 1 : token + 1;
        prop(list, FOCUS, token);
        prop(button, FOCUS, token);
    }
    widget_invalidate_force(top, 0);
    return stop ? stop - 1 : 0;
}

/* Give the shared selection painter the bar's own box. No list row or offset changes. */
widget_t *play_all_paint(widget_t *top, widget_t *view) {
    widget_t *list = surface(0, 0);
    /* Stock can paint the bar before the list after a reload. Check its count and scope now. */
    if (!play_all_target(top, list) || !load(&g_menu, list, !pointer_down()) || !st.play_all)
        return 0;
    g_menu.w = g_menu.at[0] = view;
    g_menu.kind = g_menu.id[0] = 0;
    g_menu.rows = g_menu.n = 1;
    g_menu.height = I(view, W_H);
    return list;
}
